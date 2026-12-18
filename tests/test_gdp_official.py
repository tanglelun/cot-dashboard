import csv
import io
import unittest
from unittest.mock import patch

import requests

import gdp_official as gdp


class GdpOfficialTest(unittest.TestCase):
    def test_contributions_preserve_import_sign_and_eu_scope(self):
        rows = [
            dict(freq="Q", unit="CON_PPCH_PRE", s_adj="SCA", na_item="P7",
                 geo="EU27_2020", TIME_PERIOD="2024-Q3", OBS_VALUE="-0.26")
        ]
        row, = gdp.national_accounts(rows, "Eurostat", "url")
        self.assertEqual(row[:4], ("EU", "gdp_growth_contribution_imports", "2024-Q3", "-0.26"))
        self.assertEqual(row[5], "pp")
        rows[0]["unit"] = "CLV_PCH_PRE"
        with self.assertRaises(ValueError):
            list(gdp.national_accounts(rows, "Eurostat", "url"))

    def test_government_consumption_and_household_consumption_are_distinct(self):
        row = dict(OBS_VALUE="1", TIME_PERIOD="2024-Q1", REF_AREA="CAN", OBS_STATUS="A",
                   ADJUSTMENT="Y", PRICE_BASE="L", UNIT_MULT="0", UNIT_MEASURE="PD",
                   TRANSFORMATION="GO1", TRANSACTION="P3")
        rows = [dict(row, SECTOR=sector) for sector in ("S13", "S1M")]
        records = list(gdp.national_accounts(rows, "Contributions", "url"))
        self.assertEqual([r[1] for r in records],
                         [gdp.CONTRIB + "government", gdp.CONTRIB + "consumer_spending"])

    def test_industry_units_and_adjustments(self):
        row = dict(OBS_VALUE="0", TIME_PERIOD="2024-Q1", REF_AREA="JPN", OBS_STATUS="P",
                   ADJUSTMENT="N", PRICE_BASE="V", UNIT_MULT="6", UNIT_MEASURE="XDC",
                   TRANSFORMATION="N", TRANSACTION="B1G", ACTIVITY="F", CURRENCY="JPY")
        record, = gdp.national_accounts([row], "Quarterly", "url")
        self.assertEqual(record[5], "M JPY")
        self.assertEqual(record[1], "gdp_from_construction")
        row["PRICE_BASE"] = "L"
        with self.assertRaises(ValueError):
            list(gdp.national_accounts([row], "Quarterly", "url"))

    def test_fred_batch_must_include_all_series(self):
        rows = csv.DictReader(io.StringIO("observation_date,VAT\n2024-01-01,23.1\n"))
        with self.assertRaises(ValueError):
            list(gdp.fred(rows, gdp.US_INDUSTRY))

    @patch("gdp_official.feeds", return_value=[("url", gdp.US_WEEKLY)])
    def test_revisions_and_recovery(self, _):
        sample = ("observation_date,WEI\n2024-01-06,1\n2024-01-13,0\n2024-01-20,3\n"
                  "2024-01-27,4\n2024-02-03,2\n")
        previous, count, warnings = gdp.refresh({}, lambda _: sample)
        self.assertEqual((count, warnings), (1, []))
        result, _, _ = gdp.refresh(previous, lambda _: sample.replace(",4", ",5"))
        key = "weekly_economic_index"
        self.assertEqual(result["US"][key]["series"]["US"], [1, 0, 3, 5, 2])
        self.assertEqual(previous["US"][key]["series"]["US"], [1, 0, 3, 4, 2])
        for invalid in [sample.replace(",4", ",."), sample.replace(",4", ",inf"),
                        sample + "2024-02-03,3\n", sample + "2200-01-04,3\n", "<html>"]:
            result, count, warnings = gdp.refresh(previous, lambda _: invalid)
            self.assertEqual((result, count), (previous, 0))
            self.assertTrue(warnings)

        def timeout(_):
            raise requests.Timeout()

        result, count, _ = gdp.refresh(previous, timeout)
        self.assertEqual((result, count), (previous, 0))


if __name__ == "__main__":
    unittest.main()
