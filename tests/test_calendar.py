"""Offline tests for official release dates, history retention and value joins."""
from datetime import date, datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import update_calendar as calendar


class CalendarTest(unittest.TestCase):
    def test_target_range_uses_the_decision(self):
        text = ("The Committee decided to raise the target range for the federal funds rate "
                "by 1/4 percentage point to 4 to 4-1/4 percent.")
        self.assertEqual(calendar.fed_range(text), "4–4.25%")
        self.assertIsNone(calendar.fed_range("One member preferred a range of 4 to 4-1/2 percent."))


    def test_ics_unfolding_and_time_zone(self):
        items = list(calendar.ical("""BEGIN:VCALENDAR
BEGIN:VEVENT
SUMMARY:Consumer Price Index\\,
 December 2026
DTSTART;TZID=America/New_York:20270113T083000
END:VEVENT
BEGIN:VEVENT
STATUS:Postponed
DTSTART:20270114T133000Z
END:VEVENT
END:VCALENDAR"""))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["SUMMARY"], "Consumer Price Index,December 2026")
        event = calendar.event(items[0]["when"], "US", "CPI")
        self.assertEqual(event["date"], "2027-01-13T13:30:00Z")

    def test_imf_explicit_dates_only(self):
        values = [None] * 13
        values[12] = {"Day": "NLT 31", "Period": "Nov/26"}
        values[1] = {"Day": "5, 29", "Period": "Nov/26, Dec/26"}
        values[2] = {"Day": "30", "Period": "Jan/27"}
        row = dict(CountryCode="DEU", CategoryCode="CPI00", MonthValues=values)
        releases = list(calendar.imf_rows([row], {12: 2026, 1: 2027, 2: 2027}))
        self.assertEqual([(r["date"], r["period"]) for r in releases],
                         [("2027-01-05", "2026-11"), ("2027-01-29", "2026-12")])

    @patch("update_calendar.fetch")
    def test_census_reports_revised_values_and_units(self, fetch):
        fetch.return_value = """<rss><channel><item><title>New Home Sales</title>
        <description><![CDATA[New home sales.<p><br>November 2026: +2.2 % Change<br>
        October 2026 (r): -1.0 % Change<br></p>]]></description>
        <guid>home_sales</guid><pubDate>Thu, 17 Dec 2026 08:30:00 -0500</pubDate>
        </item></channel></rss>"""
        row, = calendar.census_results()
        self.assertEqual(row["actual"], "+2.2 % Change")
        self.assertEqual(row["previous"], "-1.0 % Change")
        self.assertEqual(row["previousPeriod"], "2026-10")
        self.assertTrue(row["revised"])

    def test_revisions_and_cached_schedules_survive(self):
        old = dict(date="2026-11-19", country="US", title="Sales", source="Census", actual="4%")
        changed = dict(old, actual="3%")
        retained = dict(date="2026-11-18", country="US", title="Other", source="Census")
        future = dict(date="2026-12-19", country="US", title="Future", source="Census")
        cached = dict(future, source="BEA", title="Cached")
        result = calendar.combine([old, retained, cached, future], [changed], {"Census"}, date(2026, 12, 18))
        self.assertEqual([row["title"] for row in result], ["Other", "Sales", "Cached"])
        self.assertEqual(result[1]["revisions"][0]["actual"], "4%")

    def test_observations_are_period_specific(self):
        rows = [calendar.event(date(2026, 12, 10), "US", "CPI", p, topic="CPI00")
                for p in ("2026-11", "2026-12", "2026", "2026-Q3")]
        meta = dict(label="CPI inflation", frequency="Monthly", unit="%", decimals=1, source="BLS", sourceUrl="https://www.bls.gov")
        series = dict(key="inflation", dates=["2026", "2026-10", "2026-11"],
                      metadata={"US": meta}, series={"US": [1, 0, 2.8]})
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "economic_series").mkdir()
            (root / "economic_series" / "US.json").write_text(json.dumps(dict(indicators=[series])))
            change = dict(country="US", indicator="inflation", period="2026-11", kind="revision",
                          old=2.7, value=2.8, **meta)
            (root / "economic_revisions.jsonl").write_text(json.dumps(change))
            calendar.attach_values(rows, root, datetime(2026, 12, 11, tzinfo=timezone.utc))
        self.assertEqual(rows[0]["observation"]["actual"], 2.8)
        self.assertEqual(rows[0]["observation"]["actualBeforeRevision"], 2.7)
        self.assertEqual(rows[0]["observation"]["previous"], 0)
        self.assertNotIn("actual", rows[1]["observation"])
        self.assertNotIn("observation", rows[2])
        self.assertNotIn("observation", rows[3])
        self.assertEqual(calendar.previous_period("2026-Q1"), "2025-Q4")
