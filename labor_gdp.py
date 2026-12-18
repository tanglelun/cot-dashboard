"""Supplement published GDP rates and unemployment data with IMF, ILO and Eurostat series."""
import csv
import gzip
import html
import io
import json
import math
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from time import monotonic

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

OUTPUT = Path(__file__).with_name("labor_gdp.json")
COUNTRIES = "https://api.worldbank.org/v2/country?format=json&per_page=400"
IMF = "https://api.imf.org/external/sdmx/2.1/data/IMF.STA,"
ILO = "https://rplumber.ilo.org/data/indicator/?id=UNE_DEAP_SEX_AGE_RT_"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/"
FEEDS = {
    "WB": COUNTRIES,
    "QNEA": IMF + "QNEA/.B1GQ.Q..XDC.Q?startPeriod=1995-Q1&detail=dataonly",
    "LS": IMF + "LS/.U.PT.M+Q?startPeriod=1995&detail=dataonly",
    "ILO-M": ILO + "M&format=csv.gz",
    "ILO-Q": ILO + "Q&format=csv.gz",
    "Eurostat": EUROSTAT + "une_rt_m/M.SA.TOTAL.PC_ACT.T.?format=SDMX-CSV&compressed=false&startPeriod=2010-01",
}


NBS = "https://www.stats.gov.cn/sj/zxfb/"
NBS_SOURCE = "National Bureau of Statistics of China"


def chinese_release(url, document):
    # The release month is one month after the observation. Exclude YTD
    # averages, migrant workers and the separate 31-city unemployment series.
    match = re.search(r"/t(\d{4})(\d{2})\d{2}_\d+\.html$", url)
    year, month = map(int, match.groups())
    if month == 1:
        year -= 1
        month = 13
    month -= 1
    text = re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", document)))
    rates = set(re.findall(
        rf"(?<![\d—至-]){month}月份?[，,]全国城镇调查失业率为(\d+(?:\.\d+)?)[%％]", text))
    if len(rates) != 1:
        raise ValueError("No unambiguous nationwide monthly unemployment rate")
    rate = float(rates.pop())
    if not 0 <= rate <= 100:
        raise ValueError("Invalid unemployment rate")
    return f"{year:04d}-{month:02d}", rate


def nbs_unemployment(previous, fetch):
    old = previous.get("CN", {}).get("unemployment", {})
    points, source_url = {}, NBS
    if old.get("source") == NBS_SOURCE:
        points = dict(zip(old["dates"], old["series"]["CN"]))
        source_url = old["sourceUrl"]
    links = set()
    for page in range(1 if len(points) >= 3 else 4):
        url = NBS + (f"index_{page}.html" if page else "")
        listing = fetch(url)
        links.update(re.findall(
            r"""href=["']\./(\d{6}/t\d{8}_\d+\.html)["'][^>]*title=["'][^"']*(?:经济运行|国民经济)""",
            listing))
    fresh = {}
    for link in sorted(links):
        url = NBS + link
        try:
            period, value = chinese_release(url, fetch(url))
        except (ValueError, requests.RequestException):
            continue
        if period <= date.today().strftime("%Y-%m"):
            fresh[period] = value, url
    if not fresh:
        raise ValueError("No verified NBS release")
    if not points or max(fresh) >= max(points):
        source_url = fresh[max(fresh)][1]
    points.update({period: record[0] for period, record in fresh.items()})
    return ("CN", "unemployment", "Surveyed Urban Unemployment Rate", NBS_SOURCE,
            source_url, points, 4)


def fetch_nbs(url):
    response = requests.get(url, timeout=(6, 12))
    response.raise_for_status()
    return response.content.decode("utf-8-sig")


def download(name):
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=1, backoff_factor=1, status_forcelist=[500, 502, 503, 504])))
        if name in ("LS", "QNEA"):
            session.headers["Accept"] = "application/vnd.sdmx.data+csv;version=2.0.0"
        started = monotonic()
        content = bytearray()
        with session.get(FEEDS[name], timeout=(10, 40), stream=True) as response:
            response.raise_for_status()
            for block in response.iter_content(8192):
                if monotonic() - started > 120:
                    raise requests.Timeout(f"{name} exceeded two minutes")
                content.extend(block)
        return bytes(content)


def country_codes(content):
    countries = {c["id"]: c["iso2Code"] for c in json.loads(content)[1]
                 if c["region"]["value"] != "Aggregates"}
    if len(countries) < 200:
        raise ValueError("Incomplete World Bank economy list")
    return countries


def month_end(period):
    """Period comparison key. A quarter is compared with its final month."""
    if re.fullmatch(r"\d{4}-Q[1-4]", period):
        return f"{period[:4]}-{3 * int(period[-1]):02d}"
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError(f"Unexpected period {period}")
    return period


def growth(levels, lag):
    """Use exact prior quarters. Never compute sequential growth from NSA levels."""
    result = {}
    for period, value in levels.items():
        year, q = int(period[:4]), int(period[-1])
        previous_year, quarter = divmod(year * 4 + q - 1 - lag, 4)
        prior = levels.get(f"{previous_year}-Q{quarter + 1}")
        if prior is None:
            continue
        change = 100 * (value / prior - 1)
        result[period] = round(change, 5)
    # IMF level series can change base without per-observation flags. Comparing
    # across such a boundary produced e.g. +5,686% in El Salvador (2005).
    # Suppress the discontinuity rather than rescale or interpolate GDP.
    if lag == 4:
        years = defaultdict(list)
        for period, value in result.items():
            years[period[:4]].append(value)
        breaks = {y for y, values in years.items()
                  if len(values) == 4 and min(values) > 20 and sum(values) / 4 > 35}
        result = {p: v for p, v in result.items() if p[:4] not in breaks}
    return {p: v for p, v in result.items() if abs(v) < 50}


def parse_rows(name, content, countries):
    """Keep adjustments, frequencies and national surveys separate."""
    if content.startswith(b"\x1f\x8b"):
        content = gzip.decompress(content)
    rows = csv.DictReader(io.TextIOWrapper(io.BytesIO(content), encoding="utf-8-sig"))
    grouped = defaultdict(dict)
    latest_month = date.today().strftime("%Y-%m")
    for row in rows:
        if name.startswith("ILO"):
            if (row["indicator"], row["sex"], row["classif1"]) != (
                    "UNE_DEAP_SEX_AGE_RT", "SEX_T", "AGE_YTHADULT_YGE15"):
                continue
            if row["obs_status"] in ("U", "M", "F") or not row["obs_value"]:
                continue
            code = countries.get(row["ref_area"])
            survey = row["source"]
            if not re.fullmatch(r"[A-Z]+:[0-9]+", survey):
                continue
            frequency = name[-1]
            if row["time"][4] != frequency:
                raise ValueError("Wrong ILO frequency")
            period = row["time"][:4] + "-" + row["time"][4:].lstrip("M")
            raw = row["obs_value"]
        else:
            if not row["OBS_VALUE"]:
                continue
            raw = row["OBS_VALUE"]
            period = row["TIME_PERIOD"].replace("-M", "-")
            if name == "Eurostat":
                if (row["s_adj"], row["age"], row["unit"], row["sex"], row["freq"]) != (
                        "SA", "TOTAL", "PC_ACT", "T", "M"):
                    raise ValueError("Wrong Eurostat unemployment definition")
                code = {"EU27_2020": "EU", "EL": "GR", "UK": "GB"}.get(row["geo"], row["geo"])
                if code not in countries.values():
                    continue
                frequency, survey = "M", "SA"
            else:
                code = countries.get(row["COUNTRY"])
                frequency = row["FREQUENCY"]
                if name == "QNEA":
                    if (row["INDICATOR"], row["PRICE_TYPE"], row["TYPE_OF_TRANSFORMATION"],
                            frequency) != ("B1GQ", "Q", "XDC", "Q"):
                        raise ValueError("Wrong IMF real GDP definition")
                    survey = row["S_ADJUSTMENT"]
                    # Chinese QNEA levels cross reference bases. Use NBS/OECD
                    # published growth instead of taking ratios of these levels.
                    if survey not in ("SA", "NSA") or code == "CN":
                        continue
                else:
                    if (row["INDICATOR"], row["TYPE_OF_TRANSFORMATION"]) != ("U", "PT"):
                        raise ValueError("Wrong IMF unemployment definition")
                    survey = "LS"
        if not code or code == "US" or month_end(period) > latest_month:
            continue
        if frequency != ("Q" if "-Q" in period else "M"):
            raise ValueError(f"Frequency mismatch {period}")
        value = float(raw)
        if not math.isfinite(value) or (value <= 0 if name == "QNEA" else not 0 <= value <= 100):
            raise ValueError(f"Invalid observation for {code} {period}")
        points = grouped[code, survey, frequency]
        if period in points:
            raise ValueError(f"Duplicate period for {code} {survey} {period}")
        points[period] = value
    if not grouped:
        raise ValueError("No observations returned")
    return grouped


def series(name, groups):
    for (country, survey, frequency), points in groups.items():
        if name == "QNEA":
            for lag, key, basis in ((1, "gdp_growth", "QoQ"), (4, "gdp_annual_growth", "YoY")):
                if lag == 1 and survey != "SA":
                    continue
                yield (country, key, f"Real GDP Growth ({basis}, {survey}, Calculated)",
                       "IMF", "https://data.imf.org/Datasets/QNEA",
                       growth(points, lag), int(survey == "SA"))
        else:
            if name == "Eurostat":
                source, url, preference = "Eurostat · Seasonally adjusted", "https://ec.europa.eu/eurostat/databrowser/view/une_rt_m/default/table?lang=en", 3
            elif name.startswith("ILO"):
                source, url, preference = f"ILOSTAT · Age 15+, both sexes · {survey}", "https://ilostat.ilo.org/data/bulk/", 2
            else:
                source, url, preference = "IMF", "https://data.imf.org/Datasets/LS", 1
            yield country, "unemployment", "Unemployment Rate", source, url, points, preference


def choose(previous, candidates):
    result = {code: group.copy() for code, group in previous.items()}
    ranks = {}
    for code, key, label, source, url, points, preference in candidates:
        if len(points) < 2:
            continue
        dates = sorted(points)
        frequency = "Quarterly" if "-Q" in dates[-1] else "Monthly"
        last = month_end(dates[-1])
        if int(last[:4]) < date.today().year - 1:
            continue  # Avoid replacing active annual series with discontinued surveys.
        rank = (last, preference, frequency == "Monthly", len(dates))
        if rank <= ranks.get((code, key), ()):
            continue
        old = previous.get(code, {}).get(key)
        if old:
            if last < month_end(old["dates"][-1]):
                continue
            if old["source"] == source and old["frequency"] == frequency and old["label"] == label:
                if not set(dates).issuperset(old["dates"]):
                    print(f"::warning::Kept {code} {key} after loss of observations from {source}")
                    continue
        ranks[code, key] = rank
        result.setdefault(code, {})[key] = {
            "label": label, "source": source, "sourceUrl": url, "frequency": frequency,
            "unit": "%", "decimals": 2, "dates": dates,
            "series": {code: [points[d] for d in dates]},
        }
    return result, len(ranks)


def main():
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}
    candidates = []
    # Reuse the complete World Bank ISO registry included in the site snapshot.
    site = OUTPUT.with_name("economic_data.json")
    rows = json.loads(site.read_text()).get("countries", []) if site.exists() else []
    countries = {r["iso3"]: r["code"] for r in rows if r.get("iso3")}
    if len(countries) < 200:
        countries = country_codes(download("WB"))
    countries.update({"KOS": "XK", "WBG": "PS", "EUU": "EU"})
    with ThreadPoolExecutor(4) as pool:
        china = pool.submit(nbs_unemployment, previous, fetch_nbs)
        futures = {name: pool.submit(download, name) for name in FEEDS if name != "WB"}
        for name, task in futures.items():
            try:
                grouped = parse_rows(name, task.result(), countries)
                candidates.extend(series(name, grouped))
                print(f"{name}: {len(grouped)} raw series")
            except (requests.RequestException, OSError, EOFError, csv.Error, KeyError, TypeError, ValueError) as exc:
                print(f"::warning::{name} unavailable: {exc}")
        try:
            candidates.append(china.result())
        except (ValueError, requests.RequestException) as exc:
            print(f"::warning::NBS unavailable: {exc}")
    result, checked = choose(previous, candidates)
    if not checked:
        raise SystemExit("No labor or GDP series refreshed")
    if result != previous:
        temp = OUTPUT.with_suffix(".tmp")
        temp.write_text(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False,
                                    separators=(",", ":")) + "\n", encoding="utf-8")
        temp.replace(OUTPUT)
    print(f"Checked {checked} labor and GDP series across {len(result)} economies")


if __name__ == "__main__":
    main()
