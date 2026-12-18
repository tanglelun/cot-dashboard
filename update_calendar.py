"""Official release calendars. Never extrapolate dates from observation periods."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import argparse
import json
from pathlib import Path
from fractions import Fraction
import re
from urllib.parse import urljoin
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

OUTPUT = Path(__file__).with_name("calendar_data.json")
UTC = timezone.utc
NY = ZoneInfo("America/New_York")
IMF = "https://dsbb.imf.org/api/customquery/"
BEA = "https://www.bea.gov/news/schedule"
BLS = "https://www.bls.gov/schedule/news_release/"
CENSUS = "https://www.census.gov/economic-indicators/"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
ONS = "https://www.ons.gov.uk/releasecalendar"
CANADA = "https://www150.statcan.gc.ca/n1/dai-quo/"
ABS = "https://www.abs.gov.au/release-calendar/future-releases-calendar"
EUROSTAT = "https://ec.europa.eu/eurostat/"
NBS = "https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/"

# Numeric impact levels are site classifications, not an agency rating.
TOPICS = {
    "NAG00": ("National accounts", "Growth", 3, "gdp_growth"),
    "IND00": ("Production index", "Industry", 2, "industrial_production"),
    "FLI00": ("Forward-looking indicators", "Business", 2, None),
    "EMP00": ("Employment", "Labor", 3, "employment"),
    "UEM00": ("Unemployment", "Labor", 3, "unemployment"),
    "WOE00": ("Wages and earnings", "Labor", 2, None),
    "CPI00": ("Consumer Price Index", "Prices", 3, "inflation"),
    "PPI00": ("Producer Price Index", "Prices", 2, "ppi"),
    "GGD00": ("General government gross debt", "Government", 2, "government_debt"),
    "CGO00": ("Central government operations", "Government", 1, None),
    "CGD00": ("Central government debt", "Government", 1, None),
    "AAB00": ("Depository corporations survey", "Money", 1, None),
    "AAC00": ("Central bank survey", "Money", 1, None),
    "INR00": ("Interest rates", "Money", 2, "interest_rate"),
    "FSI07": ("Residential property prices", "Housing", 2, None),
    "BOP00": ("Balance of payments", "Trade", 2, "current_account"),
    "ILV01": ("Official reserve assets", "Money", 2, None),
    "MET00": ("Merchandise trade", "Trade", 2, None),
    "IIP00": ("International investment position", "Trade", 1, None),
    "EXD00": ("External debt", "Government", 1, None),
    "POP00": ("Population", "Population", 1, None),
}
ISO2 = dict(pair.split(":") for pair in """
AUT:AT BEL:BE BRA:BR BGR:BG CAN:CA CHL:CL CZE:CZ DNK:DK EST:EE FIN:FI FRA:FR DEU:DE HUN:HU
ISR:IL ITA:IT JPN:JP LVA:LV LTU:LT LUX:LU MLT:MT MUS:MU NLD:NL MKD:MK PRT:PT ROU:RO SVK:SK
SVN:SI ESP:ES SWE:SE CHE:CH GBR:GB USA:US ARG:AR ARM:AM AUS:AU BLR:BY BIH:BA HKG:HK CHN:CN
COL:CO CRI:CR HRV:HR CYP:CY ECU:EC EGY:EG SLV:SV EMU:EA GEO:GE GRC:GR ISL:IS IND:IN IDN:ID
IRL:IE JOR:JO KAZ:KZ KOR:KR KGZ:KG MYS:MY MEX:MX MDA:MD MNG:MN MAR:MA NAM:NA NOR:NO PRY:PY
PER:PE PHL:PH POL:PL RUS:RU SAU:SA SEN:SN SYC:SC SGP:SG ZAF:ZA LKA:LK THA:TH TUN:TN TUR:TR
UKR:UA URY:UY WBG:PS
""".split())


def fetch(url, **params):
    response = requests.get(url, params=params, timeout=(10, 310 if url.endswith("getARCReportList") else 35))
    response.raise_for_status()
    return response.content.decode("utf-8-sig")


def html(url, **params):
    return BeautifulSoup(fetch(url, **params), "html.parser")


def clean(text):
    return " ".join((text or "").split())


def period_code(text):
    text = clean(text)
    for fmt in ("%b/%y", "%B %Y", "%b %Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m")
        except ValueError:
            pass
    match = re.fullmatch(r"Q([1-4])/(\d\d)", text, re.I)
    if match:
        return f"20{match[2]}-Q{match[1]}"
    match = re.fullmatch(r"([1-4])(?:st|nd|rd|th) (?:Qtr|Quarter)(?: and Year)? (\d{4})", text, re.I)
    if match:
        return f"{match[2]}-Q{match[1]}"
    return text


def event(day, country, title, period="", category="Business", impact=1, *,
          key=None, topic=None, url=None, provisional=False):
    if isinstance(day, datetime):
        if not day.tzinfo:
            raise ValueError("Release time needs an explicit time zone")
        day = day.astimezone(UTC).isoformat().replace("+00:00", "Z")
    else:
        day = day.isoformat()
    if topic:
        name, category, impact, key = TOPICS[topic]
        title = title or name
    item = dict(date=day, country=country, title=clean(title), category=category, impact=impact)
    for field, value in dict(period=period_code(period), indicator=key, topic=topic,
                             url=url, provisional=provisional).items():
        if value:
            item[field] = value
    return item


def imf_rows(rows, months):
    for row in rows:
        code = ISO2.get(row["CountryCode"], row["CountryCode"])
        for month, year in months.items():
            record = row["MonthValues"][month]
            if not record:
                continue
            days = record["Day"].split(",")
            periods = (record.get("Period") or "").split(",")
            for pos, day in enumerate(days):
                # NLT (no later than), ranges and other deadlines are not release dates.
                if not re.fullmatch(r"\d{1,2}", day.strip()):
                    continue
                try:
                    when = date(year, month, int(day))
                except ValueError:
                    continue
                period = periods[pos] if len(periods) == len(days) else ""
                if row["CategoryCode"] in TOPICS:
                    yield event(when, code, "", period, topic=row["CategoryCode"])
                else:
                    # Some jurisdictions return country-specific subcategories.
                    title = row["CategoryDesc"]
                    yield event(when, code, title, period, *classify(title))


def imf_batch(countries, months, topics):
    rows = json.loads(fetch(IMF + "getARCReportList", Countries=countries,
                            Categories=topics, OutputFormat="Country"))
    if not rows or not isinstance(rows, list):
        raise ValueError("Empty IMF report")
    return list(imf_rows(rows, months))


def ical(text):
    # Only timed releases with a published time zone are used.
    for block in re.findall("BEGIN:VEVENT(.*?)END:VEVENT", re.sub(r"\r?\n[ \t]", "", text), re.S):
        fields = {}
        for line in block.strip().splitlines():
            head, _, value = line.partition(":")
            name = head.partition(";")[0]
            fields[name] = re.sub(r"\\([,;])", r"\1", value).strip()
            if name == "DTSTART":
                zone = re.search(r"TZID=([^;]+)", head)
                if zone or value.endswith("Z"):
                    tz = ZoneInfo(zone[1].strip('"')) if zone else UTC
                    when = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
                    fields["when"] = when.replace(tzinfo=tz)
        if "when" in fields and fields.get("STATUS", "").lower() not in ("cancelled", "postponed"):
            yield fields


def bea():
    for entry in ical(fetch(BEA + "/ics/online-calendar-subscription.ics")):
        title = entry["SUMMARY"]
        match = re.search(r", ((?:\d(?:st|nd|rd|th) Quarter(?: and Year)?|[A-Za-z]+(?: and Annual)?) 20\d\d|20\d\d)\b", title)
        period = match[1].replace(" and Annual", "") if match else ""
        if match:
            title = title[:match.start()] + title[match.end():]
        if re.match(r"GDP \(|Gross Domestic Product(?! by)", title):
            yield event(entry["when"], "US", title, period, topic="NAG00")
        elif title.startswith("U.S. International Trade in Goods and Services"):
            yield event(entry["when"], "US", title, period, "Trade", 2, key="balance_trade")
        elif "Personal Income and Outlays" in title:
            yield event(entry["when"], "US", title, period, "Consumer", 3)
        else:
            yield event(entry["when"], "US", title, period, "Trade" if "International" in title else "Growth")


def fed_range(text):
    """Only use the committee decision, never a dissent or a move size."""
    number = r"(?:\d+-)?\d+/\d+|\d+(?:\.\d+)?"
    match = re.search(
        r"the Committee decided to (?:raise|lower|maintain|keep) the target range for the federal funds rate "
        r"(?:by [^.,]{1,36} )?(?:at|to) (" + number + ") to (" + number + ") percent",
        clean(text), re.I)
    if not match:
        return None
    lower, upper = [sum(float(Fraction(part)) for part in value.split('-')) for value in match.groups()]
    if 0 <= lower < upper <= 30:
        return f"{lower:g}–{upper:g}%"


def attach_fed_decisions(events, today):
    # The linked statement is published on the decision date. Cache it after success.
    for row in events:
        if row['source'] != 'Federal Reserve' or row.get('actual') or row['date'][:10] > today.isoformat():
            continue
        expected = 'https://www.federalreserve.gov/newsevents/pressreleases/monetary' + row['date'][:10].replace('-', '') + 'a.htm'
        if row.get('url') != expected:
            continue
        try:
            value = fed_range(html(expected).get_text(' ', strip=True))
            if value:
                row['actual'] = value
                row['summary'] = 'Federal funds target range announced in the FOMC statement.'
        except (requests.RequestException, ValueError, ZeroDivisionError) as exc:
            print(f"::warning::Fed statement unavailable for {row['date']}: {exc}")


def fed():
    for row in html(FED).select(".fomc-meeting"):
        heading = row.find_previous("h4").get_text(strip=True)
        year = re.fullmatch(r"(20\d\d) FOMC Meetings", heading)
        month = row.select_one(".fomc-meeting__month").get_text(strip=True).split("/")[-1]
        day = re.fullmatch(r"(?:\d+-)?(\d+)\*?", row.select_one(".fomc-meeting__date").get_text(strip=True))
        if not year or not day:
            continue
        when = datetime.strptime(f"{month[:3]} {day[1]} {year[1]}", "%b %d %Y").date()
        link = row.select_one('a[href$="a.htm"]')
        yield event(when, "US", "FOMC meeting concludes", "", "Money", 3,
                    key="interest_rate", url=urljoin(FED, link["href"]) if link else None)


def bls():
    topics = {"Employment Situation": "UEM00", "Consumer Price Index": "CPI00",
              "Producer Price Index": "PPI00", "Real Earnings": "WOE00"}
    for item in ical(fetch(BLS + "bls.ics")):
        title, _, period = item["SUMMARY"].partition(" for ")
        if not period:
            _, _, period = item.get("DESCRIPTION", "").partition(" for ")
        yield event(item["when"], "US", title, period, "Labor", 2, topic=topics.get(title))


def census_schedule(url):
    for row in html(url).select("tr"):
        fields = [clean(td.get_text()) for td in row.select("td:not(.hiden)")]
        if len(fields) != 4:
            continue
        title, day, when, period = fields
        try:
            dt = datetime.strptime(day + " " + when, "%B %d, %Y %I:%M %p").replace(tzinfo=NY)
        except ValueError:
            continue
        if "International Trade in Goods and Services" not in title:  # Joint BEA release
            yield event(dt, "US", title, period, *census_group(title), url=url)


def census_group(title):
    if re.search(r"Residential|Construction|Housing|Home Sales|Vacancy", title):
        return "Housing", 2
    if re.search(r"Retail and Food", title):
        return "Consumer", 3
    if re.search(r"Trade|Wholesale|Imports", title):
        return "Trade", 2
    return "Industry", 2


def census_results():
    root = ElementTree.fromstring(fetch(CENSUS + "indicator.xml"))
    for item in root.findall("channel/item"):
        dt = parsedate_to_datetime(item.findtext("pubDate"))
        title = item.findtext("title")
        # Retain the agency's exact units, qualifiers and revision flags.
        desc = item.findtext("description") or ""
        lines = [clean(t) for t in BeautifulSoup(desc, "html.parser").stripped_strings]
        values = [s.split(": ", 1) for s in lines if re.match(r"^[^:]{2,35}20\d\d(?: \(r\))?: ", s)]
        if not values:
            continue
        row = event(dt, "US", title, values[0][0], *census_group(title), url=item.findtext("link"))
        row.update(actual=values[0][1], summary=lines[0], series=item.findtext("guid"))
        if len(values) > 1:
            ref, value = values[1]
            row.update(previous=value, previousPeriod=period_code(ref.replace(" (r)", "")), revised="(r)" in ref)
        yield row


def topic_for(title):
    patterns = {
        "CPI00": r"^consumer price (?:index|inflation)",
        "PPI00": r"^(?:producer price|industrial product and raw materials price)",
        "UEM00": r"^labour force( survey|, australia)$",
        "NAG00": r"^(?:gdp quarterly national accounts|gdp first quarterly estimate|australian national accounts: national income|gross domestic product, income)",
        "IND00": r"^index of production",
        "BOP00": r"^balance of payments",
        "MET00": r"^(?:international trade in goods$|canadian international merchandise trade)",
    }
    return next((key for key, pattern in patterns.items() if re.search(pattern, title, re.I)), None)


def classify(title):
    for pattern, category, impact in (
        (r"unemployment|gdp|inflation|gross domestic product|labour market|purchasing managers", "Growth", 3),
        (r"price|cost", "Prices", 2),
        (r"labour|labor|earnings|vacanc|employ|jobs", "Labor", 2),
        (r"housing|dwelling|rent|building|real estate", "Housing", 2),
        (r"retail|household|consumer", "Consumer", 2),
        (r"trade|exports|imports", "Trade", 2),
        (r"public sector|government|fiscal", "Government", 2),
        (r"production|industr|manufactur|construction|energy", "Industry", 2),
        (r"population|migration", "Population", 1),
    ):
        if re.search(pattern, title, re.I):
            if re.search("unemployment|labour market", title, re.I):
                category = "Labor"
            elif "inflation" in title.lower():
                category = "Prices"
            return category, impact
    return "Business", 1


def ons():
    for entry in ical(fetch("https://www.ons.gov.uk/calendar/releasecalendar")):
        title = entry["SUMMARY"]
        if not re.search(r"gdp|econom|trade|price|investment|labour|retail|consum|job|construction|public sector|balance|production|services|earning|vacanc|business", title, re.I):
            continue
        if re.search(r"time ?series|development plan|research and development", title, re.I):
            continue
        name, _, period = title.partition(": ")
        yield event(entry["when"], "GB", name, period, *classify(name), topic=topic_for(name),
                    url=urljoin(ONS, entry["UID"]), provisional=entry.get("STATUS") == "Provisional")


def statcan(since):
    # The key-indicators feed encodes display order in seconds. The Daily
    # specifies 8:30 Eastern for the issue at https://www150.statcan.gc.ca/n1/dai-quo/cal2-eng.htm.
    for row in json.loads(fetch(CANADA + "ssi/homepage/schedule-key_indicators-eng.json")):
        day = date.fromisoformat(row["date"][:10])
        if day < since:
            continue
        dt = datetime(day.year, day.month, day.day, 8, 30, tzinfo=NY)
        name = clean(row["title"])
        yield event(dt, "CA", name, row["description"], *classify(name), topic=topic_for(name),
                    url=urljoin("https://www150.statcan.gc.ca/n1/", row["url"].lstrip("/")) if row["url"] else None)


def abs_events(today):
    month = today.replace(day=1)
    for _ in range(3):
        url = ABS + month.strftime("/%Y%m")
        for row in html(url).select(".exportable-element:has(.event-name):has(time)"):
            name = clean(row.select_one(".event-name").get_text())
            if re.search("microdata|methodolog", name, re.I):
                continue
            topic = topic_for(name)
            category, impact = classify(name)
            if not topic and impact < 2 and not re.search("business|investment|profits|accounts", name, re.I):
                continue
            ref = row.select_one(".reference-period-value")
            dt = datetime.fromisoformat(row.time["datetime"].replace("Z", "+00:00"))
            yield event(dt, "AU", name, ref.get_text() if ref else "", category, impact, topic=topic, url=url)
        month = (month + timedelta(days=32)).replace(day=1)


def eurostat(today):
    params = dict(start=(today - timedelta(days=40)).isoformat() + "T00:00:00Z",
                  end=(today + timedelta(days=90)).isoformat() + "T00:00:00Z")
    for row in json.loads(fetch(EUROSTAT + "o/calendars/eventsJson", **params)):
        if not any(t["label"] in ("Data release", "Euro indicators release") for t in row["types"]):
            continue
        day = date.fromisoformat(row["start"][:10]) if row.get("allDay") else datetime.fromisoformat(row["start"].replace("Z", "+00:00"))
        title = row["title"]
        codes = (row.get("datasetCodes") or "").split(",")
        url = EUROSTAT + "databrowser/view/" + codes[0] + "/default/table?lang=en" if codes[0] else None
        code = "EA" if "euro area" in title.lower() else "EU"
        yield event(day, code, title, row.get("period", ""), *classify(title), url=url,
                    provisional=bool(row.get("preliminary")))


def nbs(today):
    for link in html(NBS).select("a[title*='Release Calendar of NBS']"):
        year = int(link["title"][-4:])
        if year not in (today.year, today.year + 1):
            continue
        url = urljoin(NBS, link["href"])
        for row in html(url).select("tr"):
            cells = row.find_all("td")
            if len(cells) != 14 or not cells[0].get_text(strip=True).isdigit():
                continue
            title = clean(cells[1].get_text()).replace("onIndustrial", "on Industrial")
            times = iter(row.find_next_sibling("tr").select("td"))
            for month, cell in enumerate(cells[2:], 1):
                if cell.get("rowspan") == "2":
                    continue
                tm = next(times, None)
                day = re.fullmatch(r"(\d{1,2})/[A-Za-z]+", clean(cell.get_text()))
                if not day or not tm:
                    continue
                dt = datetime.strptime(f"{year}-{month}-{day[1]} {clean(tm.get_text())}", "%Y-%m-%d %H:%M")
                topic = "CPI00" if "(CPI)" in title else "PPI00" if "Producer Price" in title else None
                yield event(dt.replace(tzinfo=ZoneInfo("Asia/Shanghai")), "CN", title, "", *classify(title),
                            topic=topic, url=url)


def reports(today, countries):
    """Each provider can fail independently without dropping the other feeds."""
    sources = {
        "BEA": (BEA, bea),
        "BLS": (BLS + "current_year.asp", bls),
        "Federal Reserve": (FED, fed),
        "Census": (CENSUS + "calendar-listview.html", lambda: list(census_schedule(CENSUS + "calendar-listview.html"))),
        "Census updates": (CENSUS + "indicator.xml", census_results),
        "ONS": (ONS, ons),
        "Statistics Canada": (CANADA + "cal1-eng.htm", lambda: statcan(today - timedelta(days=120))),
        "ABS": (ABS, lambda: abs_events(today)),
        "Eurostat": (EUROSTAT + "news/release-calendar", lambda: eurostat(today)),
        "NBS": (NBS, lambda: nbs(today)),
    }
    if today.month == 12:
        url = CENSUS + f"calendar-listview-{today.year}.html"
        sources["Census year-end"] = (url, lambda: census_schedule(url))
    for standard in ("SDDSPlus", "SDDS"):
        link = "https://dsbb.imf.org/" + ("sdds-plus" if standard == "SDDSPlus" else "sdds") + "/query-advance-release-calendar"
        try:
            release_months = json.loads(fetch(IMF + "getAdvanceMonths", countryType=standard))
            start = release_months[0]["MonthNum"]
            # The report indexes months by number, with no year in the calendar cells.
            # Refuse to guess the year at a month boundary if the feed has not rolled over.
            if start != today.month:
                raise ValueError("Calendar base month differs from source date")
            months = {x["MonthNum"]: today.year + int(x["MonthNum"] < start) for x in release_months}
            info = json.loads(fetch(IMF + "getQARCSOOBasedData", countryType=standard))
            selected = []
            for entry in info["Countries"]:
                code = entry["CountryCode"]
                countries[ISO2.get(code, code)] = entry["CountryName"]
                # The ARC API rejects EMU and WBG with HTTP 400. Eurostat
                # publishes a separate calendar for the euro area.
                if code not in ("EMU", "WBG"):
                    selected.append(code)
            if not selected:
                raise ValueError("No countries in IMF response")
            # The SDDS service includes country-specific notes for each cell.
            # Keep requests small enough for the public server to process.
            size = 16 if standard == "SDDSPlus" else 10
            fields = list(TOPICS) if standard == "SDDSPlus" else [
                "NAG00", "IND00", "FLI00", "EMP00", "UEM00", "WOE00", "CPI00", "PPI00"
            ]
            for i in range(0, len(selected), size):
                batch = selected[i:i + size]
                name = f"IMF {standard} {i // size + 1}"
                sources[name] = (link, lambda batch=batch, months=months, fields=fields: imf_batch(batch, months, fields))
        except Exception as exc:
            print(f"::warning::IMF {standard} directory unavailable ({exc})")
    countries.update(GB="United Kingdom", US="United States", AU="Australia", CA="Canada",
                     CN="China", EU="European Union", EA="Euro area", KR="South Korea")
    return sources


def collect(feed, task):
    rows = list(task())
    if not rows:
        raise ValueError("No matching releases")
    for row in rows:
        row["source"] = feed
    return rows


def identity(row):
    return (row["country"], row["date"], row.get("series", row["title"]), row.get("period", ""))


def combine(old, new, active, today):
    # Current calendar replaces upcoming schedules only. Keep completed releases
    # indefinitely, including months that have rolled out of the IMF feed.
    output = {}
    for row in old:
        if row["source"] not in active or row["date"][:10] < today.isoformat() or row.get("actual"):
            output[identity(row)] = row
    for row in new:
        key = identity(row)
        prior = output.get(key)
        if prior and prior.get("actual") and not row.get("actual"):
            continue
        if prior and prior.get("actual"):
            revisions = prior.get("revisions", []).copy()
            before = {k: prior.get(k) for k in ("actual", "previous")}
            if any(row.get(k) != v for k, v in before.items()):
                revisions.append(dict(before, observedAt=today.isoformat()))
            if revisions:
                row["revisions"] = revisions
        output[key] = row

    # Direct timed schedules have priority over matching IMF date-only entries.
    by_topic = {}
    for row in output.values():
        if not row.get("topic") or row["source"].startswith("IMF"):
            continue
        dt = datetime.fromisoformat(row["date"].replace("Z", "+00:00"))
        if dt.tzinfo:
            zone = {"US": NY, "CA": NY, "AU": ZoneInfo("Australia/Sydney"),
                    "CN": ZoneInfo("Asia/Shanghai"), "GB": ZoneInfo("Europe/London")}
            dt = dt.astimezone(zone.get(row["country"], UTC))
        by_topic[row["country"], dt.date().isoformat(), row["topic"]] = row
    rows = []
    result_dates = {(r["date"], census_match(r)) for r in output.values() if r.get("actual")}
    for row in output.values():
        if row["source"].startswith("IMF"):
            direct = by_topic.get((row["country"], row["date"], row.get("topic")))
            if direct:
                if not direct.get("period") and row.get("period"):
                    direct["period"] = row["period"]
                    direct["periodSource"] = row["source"]
                continue
        if row["source"].startswith("Census") and not row.get("actual") and (row["date"], census_match(row)) in result_dates:
            continue
        rows.append(row)
    return sorted(rows, key=lambda r: (r["date"], r["country"], r["title"], r.get("period", "")))


def census_match(row):
    title = row["title"].lower()
    for term, group in [
        ("residential sales", "home_sales"), ("residential construction", "housing_starts"),
        ("construction spending", "construction_value"), ("monthly wholesale", "wholesale"),
        ("manufacturing and trade", "business_sales"), ("retail and food", "retail_sales"),
        ("durable goods", "durable_goods"), ("business formation", "bfs"),
        ("advance economic", "adv_mwts"), ("quarterly services", "esbr075"),
        ("housing vacancies", "homeownership"), ("full report", "mfg_orders"),
        ("financial report--retail", "qfr_retail"), ("financial report--manufacturing", "qfr_trade"),
    ]:
        if term in title:
            return group
    return row.get("series", title)



def previous_period(period):
    if re.fullmatch(r"\d{4}-Q[1-4]", period):
        year, quarter = int(period[:4]), int(period[-1])
        return f"{year}-Q{quarter-1}" if quarter > 1 else f"{year-1}-Q4"
    if re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period):
        return (date.fromisoformat(period + "-01") - timedelta(days=1)).strftime("%Y-%m")
    return None


def assign_indicator(row):
    """Use release-specific measures. Merchandise excludes services."""
    title = row["title"]
    topic = row.get("topic")
    if row.get("source") == "BEA" and title.startswith("Personal Income and Outlays"):
        row["indicator"] = "pce"
    if row.get("source") == "BEA" and title.startswith("U.S. International Transactions"):
        row["indicator"] = "current_account"
    if topic == "MET00" and row["country"] != "US":
        row["indicator"] = "balance_trade"
    if topic == "EMP00" and row["country"] == "US":
        row["indicator"] = "nonfarm_payrolls"
    if topic == "FSI07":
        row["indicator"] = "house_prices"
    if topic == "IND00" and row["country"] == "US":
        row["indicator"] = "industrial_production_mom"
    if row.get("source") == "ONS" and title.startswith("Retail sales, Great Britain"):
        row["indicator"] = "retail_sales"
    if row.get("source", "").startswith("Census"):
        if row.get("series") == "intl_trade":
            row["title"] = "U.S. trade balance – percentage change"
        if not row.get("actual"):
            key = {"housing_starts": "housing_starts", "home_sales": "new_home_sales",
                   "durable_goods": "durable_orders"}.get(census_match(row))
            if key:
                row["indicator"] = key


def is_due(row, now):
    if len(row["date"]) == 10:
        return row["date"] <= now.date().isoformat()
    return datetime.fromisoformat(row["date"].replace("Z", "+00:00")) <= now


def attach_values(events, root, now=None):
    """Join only monthly / quarterly observations with an explicit reference period.

    Values are the latest available vintage, not necessarily first releases.
    The separate economic revisions log preserves every previously observed figure.
    """
    now = now or datetime.now(UTC)
    revisions = {}
    path = root / "economic_revisions.jsonl"
    if path.exists():
        with path.open(encoding="utf8") as log:
            for line in log:
                record = json.loads(line)
                if record.get("kind") == "revision":
                    revisions[tuple(record[k] for k in ("country", "indicator", "period", "source", "label"))] = record
    grouped = {}
    for row in events:
        assign_indicator(row)
        if row.get("indicator"):
            grouped.setdefault(row["country"], []).append(row)
    for code, items in grouped.items():
        if not re.fullmatch("[A-Z]{2,3}", code):
            continue
        path = root / "economic_series" / f"{code}.json"
        if not path.exists():
            continue
        indicators = {}
        for ind in json.loads(path.read_text(encoding="utf8"))["indicators"]:
            meta = ind.get("metadata", {}).get(code)
            if meta:
                indicators[ind["key"]] = meta, dict(zip(ind["dates"], ind["series"][code]))
        for row in items:
            key = row["indicator"]
            row.pop("observation", None)
            row.pop("history", None)
            if key not in indicators:
                continue
            meta, readings = indicators[key]
            row["history"] = True
            period = row.get("period", "")
            prev = previous_period(period)
            if not prev or row.get("actual") or row.get("provisional"):
                continue
            if key not in ("inflation", "unemployment", "ppi", "industrial_production",
                           "gdp_growth", "balance_trade", "employment", "current_account", "pce",
                           "industrial_production_mom", "retail_sales", "housing_starts",
                           "new_home_sales", "durable_orders", "nonfarm_payrolls", "house_prices"):
                continue
            if row.get("topic") == "MET00" and "merchandise" not in meta["label"].lower():
                continue
            if (meta["frequency"] == "Quarterly") != ("-Q" in period):
                continue
            values = {field: meta[field] for field in ("source", "label", "sourceUrl", "unit", "decimals")}
            for field, ref in (("actual", period), ("previous", prev)):
                if field == "actual" and not is_due(row, now):
                    continue
                val = readings.get(ref)
                if val is None:
                    continue
                values[field] = val
                if field == "previous":
                    values["previousPeriod"] = ref
                change = revisions.get((code, key, ref, meta["source"], meta["label"]))
                if change and change.get("value") == val:
                    values[field + "BeforeRevision"] = change["old"]
            if "actual" in values or "previous" in values:
                row["observation"] = values


def save(payload):
    # One event per line so that extending the archive doesn't rewrite older records in git.
    header = {key: val for key, val in payload.items() if key != "events"}
    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    path = OUTPUT.with_suffix(".tmp")
    with path.open("w", encoding="utf8") as fp:
        fp.write(encode(header)[:-1] + ',\n"events":[\n')
        fp.write(",\n".join(encode(item) for item in payload["events"]))
        fp.write("\n]}\n")
    path.replace(OUTPUT)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--observations-only", action="store_true")
    args = parser.parse_args()
    today = datetime.now(UTC).date()
    old = json.loads(OUTPUT.read_text(encoding="utf8")) if OUTPUT.exists() else {}
    if old.get("schema") != 2:
        old = {}
    if args.observations_only and old:
        attach_values(old["events"], Path(__file__).parent)
        save(old)
        return
    meta = old.get("sources", {})
    countries = old.get("countries", {})
    sources = reports(today, countries)
    active, rows = set(), []
    with ThreadPoolExecutor(max_workers=7) as pool:
        futures = {pool.submit(collect, name, task): name for name, (_, task) in sources.items()}
        for task in as_completed(futures):
            name = futures[task]
            meta.setdefault(name, {})["url"] = sources[name][0]
            try:
                fresh = task.result()
                active.add(name)
                rows.extend(fresh)
                meta[name]["checked"] = today.isoformat()
                print(f"{name}: {len(fresh)} events", flush=True)
            except Exception as exc:
                print(f"::warning::{name} unavailable ({str(exc)[:160]})", flush=True)
    if not active:
        raise RuntimeError("All calendar sources failed. Retaining prior file.")
    for name in meta:
        meta[name]["cached"] = name not in active and not (name == "Census year-end" and today.month != 12)
    events = combine(old.get("events", []), rows, active, today)
    attach_fed_decisions(events, today)
    attach_values(events, Path(__file__).parent)
    save(dict(schema=2, sources=meta, countries=countries, events=events))
    print(f"{len(events)} releases, {len({r['country'] for r in events})} economies")
    if not any(name.startswith("IMF") for name in active):
        print("::warning::All IMF calendar requests failed. Previous releases retained.")


if __name__ == "__main__":
    main()
