"""Refresh national accounts detail from public SDMX tables and US releases.

Each series has one definition, frequency and unit. A failed or truncated
response cannot replace an earlier complete history. No interpolation.
"""
import csv
import io
import json
import math
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

OUTPUT = Path(__file__).with_name("gdp_official.json")
COUNTRIES = {
    "ARG": "AR", "AUS": "AU", "BRA": "BR", "CAN": "CA", "CHN": "CN",
    "DEU": "DE", "FRA": "FR", "GBR": "GB", "IDN": "ID", "IND": "IN",
    "ITA": "IT", "JPN": "JP", "KOR": "KR", "MEX": "MX", "SAU": "SA",
    "TUR": "TR", "USA": "US", "ZAF": "ZA", "EU": "EU",
}
# EU is the EU aggregate, not the euro area. Russia's OECD quarterly
# history ends in 2021 and should not override newer annual releases.
AREAS = "+".join(area for area in COUNTRIES if area != "USA")
OECD = "https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.NAD,DSD_NAMAIN"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/namq_10_gdp/"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
CONTRIB = "gdp_growth_contribution_"
COMPONENTS = {
    "P31_S14_S15": ("consumer_spending", "Household & NPISH Consumption"),
    "P3_S13": ("government", "Government Consumption"),
    "P51G": ("investment", "Gross Fixed Capital Formation"),
    "P6": ("exports", "Exports"),
    "P7": ("imports", "Imports"),
}
INDUSTRIES = {
    "A": ("agriculture", "Agriculture, Forestry & Fishing"),
    "B": ("mining", "Mining & Quarrying"),
    "C": ("manufacturing", "Manufacturing"),
    "D": ("utilities", "Electricity, Gas, Steam & Air Conditioning"),
    "F": ("construction", "Construction"),
    "GTU": ("services", "Services"),
    "H": ("transport", "Transport & Storage"),
    "O": ("public_administration", "Public Administration, Defence & Social Security"),
}
# FRED silently truncates large multi-series requests. Keep each group under
# twelve series, and verify all requested identifiers in the response.
US_GROWTH = {
    "A190RL1Q225SBEA": ("gdp_sales_qoq", "Real Final Sales of Domestic Product (QoQ, Annualized)", "%"),
    "DPCERL1Q225SBEA": ("real_consumer_spending", "Real Consumer Spending (QoQ, Annualized)", "%"),
    "DPCERY2Q224SBEA": (CONTRIB + "consumer_spending", "GDP Contribution · Consumer Spending", "pp"),
    "A006RY2Q224SBEA": (CONTRIB + "investment", "GDP Contribution · Gross Private Domestic Investment", "pp"),
    "A020RY2Q224SBEA": (CONTRIB + "exports", "GDP Contribution · Exports", "pp"),
    "A021RY2Q224SBEA": (CONTRIB + "imports", "GDP Contribution · Imports", "pp"),
    "A822RY2Q224SBEA": (CONTRIB + "government", "GDP Contribution · Government Consumption & Investment", "pp"),
}
US_INDUSTRY = {
    "VAAFH": ("gdp_from_agriculture", "Agriculture, Forestry, Fishing & Hunting", "B USD"),
    "VAM": ("gdp_from_mining", "Mining", "B USD"),
    "VAU": ("gdp_from_utilities", "Utilities", "B USD"),
    "VAC": ("gdp_from_construction", "Construction", "B USD"),
    "VAMA": ("gdp_from_manufacturing", "Manufacturing", "B USD"),
    "VAT": ("gdp_from_transport", "Transportation & Warehousing", "B USD"),
    "VASPI": ("gdp_from_services", "Private Services", "B USD"),
}
US_WEEKLY = {"WEI": ("weekly_economic_index", "Weekly Economic Index", "Index")}


def fred(rows, specs):
    if not specs.keys() <= set(rows.fieldnames or []):
        raise ValueError("Missing FRED series")
    for row in rows:
        day = date.fromisoformat(row["observation_date"])
        if specs == US_WEEKLY:
            if day.weekday() != 5:
                raise ValueError("Expected Saturday week ending")
            period = day.isoformat()
            source = "Lewis, Mertens & Stock via FRED"
        else:
            if day.day != 1 or day.month not in (1, 4, 7, 10):
                raise ValueError("Expected quarter start")
            period = f"{day.year}-Q{day.month // 3 + 1}"
            source = "BEA via FRED · Seasonally adjusted annual rate"
        for code, (key, label, unit) in specs.items():
            if row[code] in ("", "."):
                continue
            if specs == US_INDUSTRY:
                label = "Value Added · " + label
            yield ("US", key, period, row[code], label, unit, source,
                   "https://fred.stlouisfed.org/series/" + code)


def national_accounts(rows, dataset, url):
    for row in rows:
        value = row["OBS_VALUE"]
        if value in ("", "."):
            continue
        period = row["TIME_PERIOD"]
        if dataset == "Eurostat":
            if (row["freq"], row["unit"], row["s_adj"]) != ("Q", "CON_PPCH_PRE", "SCA"):
                raise ValueError("Unexpected Eurostat contribution basis")
            country = "EU" if row["geo"] == "EU27_2020" else row["geo"]
            component = row["na_item"]
        else:
            country = COUNTRIES[row["REF_AREA"]]
            if row["OBS_STATUS"] in ("F", "M"):
                continue  # Forecast or missing, not a released observation.
            if dataset in ("Annual", "Quarterly"):
                if (row["TRANSACTION"], row["UNIT_MEASURE"], row["UNIT_MULT"],
                        row["PRICE_BASE"], row["TRANSFORMATION"]) != ("B1G", "XDC", "6", "V", "N"):
                    raise ValueError("Unexpected value-added basis")
                if not re.fullmatch("[A-Z]{3}", row["CURRENCY"]):
                    raise ValueError("Missing currency")
                code = row["ACTIVITY"]
                if dataset == "Annual":
                    # BEA's government sector is broader than ISIC O. Only use
                    # OECD's specific industry here. Other US industries use BEA.
                    if country == "US" and code != "O":
                        continue
                    if code == "F" and country not in ("CA", "AU"):
                        continue
                    source = "OECD · Current prices"
                else:
                    if row["ADJUSTMENT"] != "N":
                        raise ValueError("Expected unadjusted value added")
                    source = "OECD · Current prices, NSA"
                short, industry = INDUSTRIES[code]
                key, label, unit = "gdp_from_" + short, "Value Added · " + industry, "M " + row["CURRENCY"]
            else:
                if (row["ADJUSTMENT"], row["PRICE_BASE"], row["UNIT_MULT"]) != ("Y", "L", "0"):
                    raise ValueError("Unexpected real growth basis")
                if dataset == "Spending":
                    if (row["TRANSACTION"], row["SECTOR"], row["TRANSFORMATION"],
                            row["UNIT_MEASURE"]) != ("P3", "S1M", "G1", "PC"):
                        raise ValueError("Unexpected household consumption series")
                    key, label, unit = "real_consumer_spending", "Real Household & NPISH Consumption (QoQ)", "%"
                    source = "OECD · Seasonally adjusted"
                else:
                    if (row["UNIT_MEASURE"], row["TRANSFORMATION"]) != ("PD", "GO1"):
                        raise ValueError("Expected percentage point contribution")
                    component = row["TRANSACTION"]
                    if component == "P3":
                        component = {"S13": "P3_S13", "S1M": "P31_S14_S15"}[row["SECTOR"]]
        if dataset in ("Eurostat", "Contributions"):
            # The source already applies the sign of the imports contribution.
            short, name = COMPONENTS[component]
            key, label, unit = CONTRIB + short, "GDP Contribution · " + name, "pp"
            source = ("Eurostat" if dataset == "Eurostat" else "OECD") + " · QoQ, seasonally adjusted"
        yield country, key, period, value, label, unit, source, url


def feeds():
    for specs in (US_WEEKLY, US_GROWTH, US_INDUSTRY):
        yield FRED + ",".join(specs), specs
    yield EUROSTAT + "Q.CON_PPCH_PRE.SCA." + "+".join(COMPONENTS) + ".EU27_2020+IT+FR+DE?format=SDMX-CSV&compressed=false", "Eurostat"
    for dataset, query in (
        ("Contributions", "1@DF_QNA_EXPENDITURE_CONTRIB,/Q.Y.CAN+GBR+JPN..S1.P3+P6+P7+P51G._Z...PD.L.GO1.T0102"),
        ("Spending", f"1@DF_QNA_EXPENDITURE_GROWTH_G20,/Q.Y.{AREAS}.S1M.S1.P3._Z._Z._T.PC.L.G1.T0102"),
        ("Quarterly", f"1@DF_QNA_BY_ACTIVITY_OUTPUT,/Q.N.{AREAS}.S1.S1.B1G._Z.A+C+F+GTU._Z.XDC.V.N.T0101"),
        ("Annual", "10@DF_TABLE6,/A.AUS+CAN+DEU+FRA+GBR+ITA+JPN+KOR+MEX+SAU+TUR+USA.S1.S1.B1G._Z.B+D+F+H+O._Z.XDC.V.N.T0301"),
    ):
        yield OECD + query + "?startPeriod=1990&format=csvfile", dataset


def build_history(country, points, previous=None):
    dates = sorted(points)
    if not dates:
        raise ValueError("Empty series")
    label, unit, source, url = points[dates[-1]][1:]
    if "-" not in dates[-1]:
        frequency, pattern = "Annual", r"\d{4}"
    elif "-Q" in dates[-1]:
        frequency, pattern = "Quarterly", r"\d{4}-Q[1-4]"
    else:
        frequency, pattern = "Weekly", r"\d{4}-\d{2}-\d{2}"
    today = date.today()
    latest = {"Annual": str(today.year), "Quarterly": f"{today.year}-Q{(today.month-1)//3+1}",
              "Weekly": today.isoformat()}[frequency]
    if len(dates) < 4 or dates[-1] > latest or not all(re.fullmatch(pattern, d) for d in dates):
        raise ValueError("Short history, invalid or future period")
    if previous and (previous["unit"] != unit or previous["frequency"] != frequency
                     or not points.keys() >= set(previous["dates"])):
        raise ValueError("Unit/frequency change or lost historical observations")
    values = []
    for period in dates:
        value, *metadata = points[period]
        if metadata != [label, unit, source, url] or not math.isfinite(float(value)):
            raise ValueError("Mixed definitions or invalid number")
        values.append(float(value))
    return {"label": label, "source": source, "sourceUrl": url,
            "frequency": frequency, "unit": unit, "decimals": 2,
            "dates": dates, "series": {country: values}}


def refresh(previous, download):
    result = {country: indicators.copy() for country, indicators in previous.items()}
    updated, warnings = set(), []
    for url, dataset in feeds():
        try:
            rows = csv.DictReader(io.StringIO(download(url)))
            records = fred(rows, dataset) if isinstance(dataset, dict) else national_accounts(rows, dataset, url)
            groups = defaultdict(dict)
            for country, key, period, *point in records:
                series = groups[country, key]
                if country not in COUNTRIES.values() or period in series or (country, key) in updated:
                    raise ValueError(f"Unexpected or duplicate series {country} {key} {period}")
                series[period] = point
            if not groups:
                raise ValueError("No observations")
        except (requests.RequestException, csv.Error, KeyError, TypeError, ValueError) as exc:
            warnings.append(f"{url.split('?')[0]}: {exc}")
            continue
        for (country, key), points in groups.items():
            try:
                history = build_history(country, points, previous.get(country, {}).get(key))
                result.setdefault(country, {})[key] = history
                updated.add((country, key))
            except (TypeError, ValueError) as exc:
                warnings.append(f"{country} {key}: {exc}")
    missing = {f"{c}/{k}" for c in previous for k in previous[c] if (c, k) not in updated}
    if missing:
        warnings.append("Kept previous observations for " + ", ".join(sorted(missing)))
    return result, len(updated), warnings


def main():
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}
    with requests.Session() as session:
        session.mount("https://", HTTPAdapter(max_retries=Retry(
            total=2, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])))

        def download(url):
            response = session.get(url, timeout=45)
            response.raise_for_status()
            return response.content.decode("utf-8-sig")

        result, count, warnings = refresh(previous, download)
    for message in warnings:
        print(f"::warning::{message}")
    if not count:
        raise SystemExit("No GDP detail feeds refreshed")
    if result != previous:
        temp = OUTPUT.with_suffix(".tmp")
        temp.write_text(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                    separators=(",", ":")) + "\n", encoding="utf-8")
        temp.replace(OUTPUT)
    print(f"Checked {count} GDP detail series across {len(result)} economies")


if __name__ == "__main__":
    main()
