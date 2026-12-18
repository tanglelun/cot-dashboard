"""Refresh policy rates, government debt and nominal house price growth from official releases."""

import csv
import io
import json
import math
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path

import requests


OUTPUT = Path(__file__).with_name("rates_official.json")
# The ECB rate is shown as a euro-area benchmark for EU, and for member
# countries only from their euro adoption date. National pre-euro series differ.
EURO_START = {
    **dict.fromkeys("AT BE DE ES FI FR IE IT LU NL PT EU".split(), 1999),
    "GR": 2001, "SI": 2007, "CY": 2008, "MT": 2008, "SK": 2009, "EE": 2011,
    "LV": 2014, "LT": 2015, "HR": 2023, "BG": 2026,
}
EUROSTAT_DEBT = set("BG CY EE EU HR LT LV MT RO SI SK".split())
BIS_API = "https://stats.bis.org/api/v1/data/"
BIS_PORTAL = "https://data.bis.org/topics/"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
BIND = "https://www.bi.go.id/en/statistik/indikator/bi-rate.aspx"
BCRA = "https://api.bcra.gob.ar/estadisticas/v4.0/Monetarias/44"
ECB = "https://data-api.ecb.europa.eu/service/data/FM/D.U2.EUR.4F.KR.DFR.LEV"
BOC = "https://www.bankofcanada.ca/valet/observations/V39079/json"
BCB = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.432/dados"
RBI = "https://www.rbi.org.in/scripts/NotificationUser.aspx"


def get(url, **params):
    response = requests.get(url, params=params, timeout=(10, 45))
    response.raise_for_status()
    return response


def bis_data(indicator):
    key = {"rates": "WS_CBPOL/D.", "debt": "WS_TC/Q..G.A..770.A", "prices": "WS_SPP/Q..N.771"}[indicator]
    data = get(BIS_API + key, format="csv", detail="dataonly")
    result = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(data.content.decode("utf-8-sig"))):
        if indicator == "debt":
            # All lenders, general government, nominal value, % GDP, adjusted for breaks.
            # Korea publishes the market valuation only.
            area = row["BORROWERS_CTY"]
            dims = ("FREQ", "TC_BORROWERS", "TC_LENDERS", "VALUATION", "UNIT_TYPE", "TC_ADJUST")
            valuation = "M" if area == "KR" else "N"
            if [row[d] for d in dims] != ["Q", "G", "A", valuation, "770", "A"]:
                continue
        else:
            area = row["REF_AREA"]
            if indicator == "prices" and (row["FREQ"], row["VALUE"], row["UNIT_MEASURE"]) != ("Q", "N", "771"):
                continue
            if indicator == "rates" and row["FREQ"] != "D":
                continue
        # Exclude BIS aggregates (4T, 5R, G2, XW, XM) and keep the existing US
        # rate and debt feeds. XM is needed only as the ECB reference rate.
        if not re.fullmatch("[A-Z]{2}", area) or area == "XW":
            continue
        if (area == "XM" and indicator != "rates") or (area == "US" and indicator != "prices"):
            continue
        if row["OBS_VALUE"] not in ("", "NaN"):
            result[area][row["TIME_PERIOD"]] = row["OBS_VALUE"]
    return result


def eurostat(prices=False):
    dataset = "prc_hpi_q" if prices else "gov_10q_ggdebt"
    params = dict(freq="Q", unit="RCH_A", purchase="TOTAL") if prices else dict(
        freq="Q", unit="PC_GDP", sector="S13", na_item="GD")
    data = get(EUROSTAT + dataset, lang="en", **params).json()
    dim = data["dimension"]
    if data["source"] != "ESTAT" or data["id"][-2:] != ["geo", "time"] or any(
        dim[k]["category"]["index"] != {v: 0} for k, v in params.items()
    ) or set(dim) != set(params) | {"geo", "time"}:
        raise ValueError("Unexpected Eurostat dimensions")
    times = dim["time"]["category"]["index"]
    result = {}
    for geo, idx in dim["geo"]["category"]["index"].items():
        country = "EU" if geo == "EU27_2020" else geo
        if geo == "EU" or country not in ({"EU"} if prices else EUROSTAT_DEBT):
            continue
        result[country] = {t: data["value"][str(idx * len(times) + i)] for t, i in times.items()
                           if str(idx * len(times) + i) in data["value"]}
    return result


def argentina():
    # BCRA no longer announces a policy rate. Series 44 is private-bank TAMAR, nominal.
    series, = get(BCRA, desde="2024-10-01", limit=3000).json()["results"]
    if series["idVariable"] != 44:
        raise ValueError("Unexpected BCRA series")
    return {row["fecha"]: row["valor"] for row in series["detalle"]}


def india():
    # BIS can lag RBI repo changes. Only use dated notifications with immediate effect.
    index = get(RBI).text
    match = re.search(r'NotificationUser\.aspx\?Id=(\d+)[^>]*>\s*Liquidity Adjustment Facility\s*[-–]\s*Change in rates', index, re.I)
    if not match:
        return {}
    notice = " ".join(re.sub("<[^>]*>", " ", get(RBI, Id=match[1]).text).split())
    change = re.search(
        r"Monetary Policy Statement dated (\w+ \d{1,2}, \d{4}).{0,180}?policy repo rate"
        r".{0,160}?to (\d+(?:\.\d+)?) per cent with immediate effect", notice, re.I)
    if not change:
        raise ValueError("Unknown RBI rate notification format")
    day = datetime.strptime(change[1], "%B %d, %Y").date().isoformat()
    return {day: change[2]}


def indonesia():
    text = " ".join(re.sub(r"<[^>]*>|&nbsp;", " ", get(BIND).text).split())
    rows = re.findall(r"(\d{1,2} [A-Za-z]+ \d{4}) (\d+(?:\.\d+)?)\s*%", text)
    if not rows:
        raise ValueError("No BI-rate observations")
    return {datetime.strptime(day, "%d %B %Y").date().isoformat(): value for day, value in rows}


def euro_area():
    rows = csv.DictReader(io.StringIO(get(ECB, format="csvdata", lastNObservations=30).text))
    return {r["TIME_PERIOD"]: r["OBS_VALUE"] for r in rows
            if r["KEY"] == "FM.D.U2.EUR.4F.KR.DFR.LEV" and r["OBS_VALUE"]}


def canada():
    return {r["d"]: r["V39079"]["v"] for r in get(BOC, recent=30).json()["observations"]}


def brazil():
    today = datetime.now(timezone.utc).date()
    start = (today - timedelta(days=30)).strftime("%d/%m/%Y")
    rows = get(BCB, formato="json", dataInicial=start, dataFinal=today.strftime("%d/%m/%Y")).json()
    return {datetime.strptime(r["data"], "%d/%m/%Y").date().isoformat(): r["valor"] for r in rows}


SUPPLEMENTS = {
    "ID": (indonesia, "Bank Indonesia", BIND),
    "IN": (india, "Reserve Bank of India", RBI),
    "XM": (euro_area, "ECB", "https://data.ecb.europa.eu/data/datasets/FM/FM.D.U2.EUR.4F.KR.DFR.LEV"),
    "BR": (brazil, "Central Bank of Brazil", "https://www.bcb.gov.br/en/monetarypolicy/interestrates"),
    "CA": (canada, "Bank of Canada", BOC + "?recent=30"),
}


def observations(raw, key, today):
    """Use actual observation dates. Some central banks include future scheduled rates."""
    quarterly = key != "interest_rate"
    latest = {}
    for day, raw_value in raw.items():
        if quarterly:
            if not re.fullmatch(r"\d{4}-Q[1-4]", day):
                raise ValueError("Invalid quarter")
            if (int(day[:4]), int(day[-1])) >= (today.year, (today.month - 1) // 3 + 1):
                continue
        elif date.fromisoformat(day) > today:
            continue
        value = float(raw_value)
        if not math.isfinite(value) or (key == "government_debt" and value < 0):
            raise ValueError("Invalid observation")
        # Keep only the last reported day of each month, including the partial month.
        bucket = day if quarterly else day[:7]
        if bucket not in latest or day > latest[bucket][0]:
            latest[bucket] = (day, value)
    return dict(sorted(latest.values()))


def build(country, key, feeds, today):
    if key == "house_prices":
        label = "Nominal House Prices (YoY)"
        source = "BIS · Selected residential property prices"
        url = BIS_PORTAL + f"RPP/BIS%2CWS_SPP%2C1.0/Q.{country}.N.771"
        raw = feeds.get("prices", {}).get(country, {})
        if country == "EU":
            source = "Eurostat · EU27 house price index"
            url = "https://ec.europa.eu/eurostat/databrowser/view/prc_hpi_q/default/table?lang=en"
            raw = feeds.get("eu_prices", {}).get(country, {})
    elif key == "government_debt":
        label = "General Government Core Debt to GDP"
        valuation = "M" if country == "KR" else "N"
        source = "BIS · " + ("Market" if valuation == "M" else "Nominal") + " value, adjusted for breaks"
        url = BIS_PORTAL + f"TOTAL_CREDIT/BIS%2CWS_TC%2C2.0/Q.{country}.G.A.{valuation}.770.A"
        raw = feeds.get("debt", {}).get(country, {})
        if country in EUROSTAT_DEBT:
            label = "General Government Gross Debt to GDP"
            source = "Eurostat · EU27 Maastricht debt" if country == "EU" else "Eurostat · Maastricht debt"
            url = "https://ec.europa.eu/eurostat/databrowser/view/gov_10q_ggdebt/default/table?lang=en"
            raw = feeds.get("eu_debt", {}).get(country, {})
    elif country == "AR":
        label = "TAMAR Deposit Rate"
        source = "BCRA · Private banks, nominal annual rate"
        url = "https://www.bcra.gob.ar/en/statistics-indicators/"
        raw = feeds.get("AR", {})
    else:
        area = "XM" if country in EURO_START else country
        label = {"XM": "ECB Policy Rate (Euro Area)", "CN": "One-Year Lending Rate (LPR since 2019)"}.get(area, "Policy Rate")
        source = "BIS · Central bank policy rates"
        url = BIS_PORTAL + f"CBPOL/BIS%2CWS_CBPOL%2C1.0/D.{area}"
        raw = feeds.get("rates", {}).get(area, {})
        if area == "XM":
            raw = {day: value for day, value in raw.items() if day >= f"{EURO_START[country]}-01-01"}
        if raw and area in SUPPLEMENTS and feeds.get(area):
            extra = observations(feeds[area], key, today)
            if extra and max(extra) >= max(raw):
                _, bank, url = SUPPLEMENTS[area]
                source = bank + " · BIS history"
                raw = {**raw, **extra}
    values = observations(raw, key, today)
    if len(values) < 2:
        raise ValueError("Missing history")
    return {
        "label": label, "source": source, "sourceUrl": url,
        "frequency": "Quarterly" if key != "interest_rate" else "Month-end and latest daily observation",
        "unit": "%", "decimals": 1 if key == "government_debt" else 4 if country == "AR" else 2,
        "dates": list(values), "series": {country: list(values.values())},
    }


def refresh(previous, feeds, today):
    result = {}
    candidates = {
        "interest_rate": (set(feeds.get("rates", {})) - {"XM"}) | set(EURO_START) | {"AR"},
        "government_debt": set(feeds.get("debt", {})) | EUROSTAT_DEBT,
        "house_prices": set(feeds.get("prices", {})) | {"EU"},
    }
    for country in sorted(set(previous).union(*candidates.values())):
        result[country] = {}
        for key, areas in candidates.items():
            if country not in areas and key not in previous.get(country, {}):
                continue
            old = previous.get(country, {}).get(key)
            try:
                item = build(country, key, feeds, today)
                # A directly verified decision can precede the new level in the
                # same day's BIS observation. Keep it until BIS has a later date.
                if (old and key == "interest_rate" and old["source"].endswith("· BIS history")
                        and item["source"].startswith("BIS") and old["dates"][-1] == item["dates"][-1]):
                    item = old
                if old and (old["dates"][-1] > item["dates"][-1] or
                            len(item["dates"]) < len(old["dates"]) * 0.95):
                    raise ValueError("Stale or truncated response")
            except (ValueError, TypeError, KeyError) as error:
                if not old:
                    print(f"::warning::No usable {country} {key}: {error}")
                    continue
                print(f"::warning::Keeping {country} {key} through {old['dates'][-1]}: {error}")
                item = old
            result[country][key] = item
        if not result[country]:
            del result[country]
    return result


def main():
    previous = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else {}
    jobs = {name: partial(bis_data, name) for name in ("rates", "debt", "prices")}
    jobs.update({"eu_debt": eurostat, "eu_prices": lambda: eurostat(True), "AR": argentina})
    jobs.update({area: spec[0] for area, spec in SUPPLEMENTS.items()})
    feeds = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        pending = {pool.submit(fetch): name for name, fetch in jobs.items()}
        for future in as_completed(pending):
            name = pending[future]
            try:
                feeds[name] = future.result()
            except (requests.RequestException, csv.Error, KeyError, TypeError, ValueError) as error:
                print(f"::warning::Failed to fetch {name}: {error}")
    result = refresh(previous, feeds, datetime.now(timezone.utc).date())
    for key in ("interest_rate", "government_debt", "house_prices"):
        if sum(key in group for group in result.values()) < 40:
            raise ValueError(f"Insufficient coverage for {key}")
    if result != previous:
        temp = OUTPUT.with_suffix(".json.tmp")
        temp.write_text(json.dumps(result, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        temp.replace(OUTPUT)
    print(f"Rates, government debt and house prices: {len(result)} economies")


if __name__ == "__main__":
    main()
