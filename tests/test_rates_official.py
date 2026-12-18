import json
import unittest
from datetime import date
from unittest.mock import Mock, patch

import rates_official as rates


TODAY = date(2026, 12, 18)


class RatesOfficialTest(unittest.TestCase):
    def test_real_dates_only(self):
        data = {"2026-10-31": "-0.1", "2026-12-01": 1.25, "2026-12-23": 2.75, "2026-12-18": 2.5}
        self.assertEqual(rates.observations(data, "interest_rate", TODAY), {"2026-10-31": -0.1, "2026-12-18": 2.5})
        self.assertEqual(rates.observations({"2026-Q3": "64.9", "2026-Q4": "65"}, "government_debt", TODAY),
                         {"2026-Q3": 64.9})
        for invalid in ("NaN", "inf", "-15"):
            with self.assertRaises(ValueError):
                rates.observations({"2026-Q2": invalid}, "government_debt", TODAY)

    def test_bis_filters_valuation_unit_and_sector(self):
        csv = ("FREQ,BORROWERS_CTY,TC_BORROWERS,TC_LENDERS,VALUATION,UNIT_TYPE,TC_ADJUST,TIME_PERIOD,OBS_VALUE\n"
               "Q,GB,G,A,N,770,A,2025-Q2,10\n"
               "Q,GB,G,A,N,USD,A,2025-Q2,11\n"
               "Q,GB,G,A,M,770,A,2025-Q2,12\n"
               "Q,GB,P,A,N,770,A,2025-Q2,13\n"
               "Q,KR,G,A,M,770,A,2025-Q2,14\n")
        with patch.object(rates, "get", return_value=Mock(content=csv.encode())):
            self.assertEqual(rates.bis_data("debt"), {"GB": {"2025-Q2": "10"}, "KR": {"2025-Q2": "14"}})

    def test_rbi_can_supersede_delayed_bis(self):
        index = Mock(text="<a href=NotificationUser.aspx?Id=123&Mode=0 >Liquidity Adjustment Facility- Change in rates</a>")
        notice = Mock(text="Monetary Policy Statement dated December 04, 2026, increase the policy repo rate "
                           "from 5.50 per cent to 6.00 per cent with immediate effect.")
        with patch.object(rates, "get", side_effect=[index, notice]):
            feeds = {"rates": {"IN": {"2026-09-30": 5.5, "2026-10-19": 5.5}}, "IN": rates.india()}
        item = rates.build("IN", "interest_rate", feeds, TODAY)
        self.assertEqual(item["dates"][-1], "2026-12-04")
        self.assertEqual(item["series"]["IN"], [5.5, 5.5, 6.0])
        self.assertIn("Reserve Bank of India", item["source"])

    @patch("builtins.print")
    def test_stale_or_failed_rate_does_not_block_debt_revision(self, _):
        feeds = {"AR": {"2026-11-27": 27, "2026-12-16": 25},
                 "debt": {"AR": {"2026-Q1": 70, "2026-Q2": 71}}}
        old = rates.refresh({}, feeds, TODAY)
        feeds["AR"] = {"2026-11-27": 27, "2026-12-02": 24}
        feeds["debt"]["AR"]["2026-Q2"] = 72
        revised = rates.refresh(old, feeds, TODAY)
        self.assertEqual(rates.refresh(revised, {}, TODAY), revised)
        self.assertEqual(revised["AR"]["interest_rate"], old["AR"]["interest_rate"])
        self.assertEqual(revised["AR"]["government_debt"]["series"]["AR"][-1], 72)

    @patch("builtins.print")
    def test_direct_release_survives_same_day_bis_lag(self, _):
        rows = {"2026-11-30": 6, "2026-12-16": 6}
        feeds = {"rates": {"ID": rows}}
        with patch.object(rates, "get", return_value=Mock(text="<td>16 December 2026</td><td>6.25 %</td>")):
            feeds["ID"] = rates.indonesia()
        latest = rates.refresh({}, feeds, TODAY)
        self.assertEqual(latest["ID"]["interest_rate"]["series"]["ID"][-1], 6.25)
        del feeds["ID"]
        self.assertEqual(rates.refresh(latest, feeds, TODAY), latest)
        rows["2026-12-17"] = 6.25
        self.assertEqual(rates.refresh(latest, feeds, TODAY)["ID"]["interest_rate"]["dates"][-1], "2026-12-17")

    def test_house_prices_accept_negative_yoy_and_filter_indexes(self):
        csv = ("FREQ,REF_AREA,VALUE,UNIT_MEASURE,TIME_PERIOD,OBS_VALUE\n"
               "Q,US,N,771,2025-Q1,-3.5\nQ,US,N,771,2025-Q2,1.5\n"
               "Q,US,N,628,2025-Q2,123.45\nQ,US,R,771,2025-Q2,7.2\n"
               "Q,XM,N,771,2025-Q2,2.4\nQ,XW,N,771,2025-Q2,3.1\n")
        with patch.object(rates, "get", return_value=Mock(content=csv.encode())):
            prices = rates.bis_data("prices")
        self.assertEqual(list(prices), ["US"])
        item = rates.build("US", "house_prices", {"prices": prices}, TODAY)
        self.assertEqual(item["series"]["US"], [-3.5, 1.5])

    def test_early_ecb_rates_are_not_applied_before_euro_adoption(self):
        feeds = {"rates": {"XM": {"2022-12-30": 2, "2023-01-31": 2.5, "2023-02-28": 3}}}
        item = rates.build("HR", "interest_rate", feeds, TODAY)
        self.assertEqual(item["dates"][0], "2023-01-31")

    def test_eurostat_uses_eu27_not_changing_membership(self):
        indices = {"freq": ["Q"], "unit": ["RCH_A"], "purchase": ["TOTAL"],
                   "geo": ["EU", "EU27_2020"], "time": ["2026-Q1", "2026-Q2"]}
        data = {"id": list(indices), "source": "ESTAT", "value": {"0": 1, "2": 2, "3": -1},
                "dimension": {k: {"category": {"index": {v: i for i, v in enumerate(values)}}}
                              for k, values in indices.items()}}
        with patch.object(rates, "get") as mock:
            mock.return_value.json.return_value = data
            self.assertEqual(rates.eurostat(True), {"EU": {"2026-Q1": 2, "2026-Q2": -1}})

    def test_snapshot_coverage(self):
        snapshot = json.loads(rates.OUTPUT.read_text(encoding="utf-8"))
        self.assertEqual(set(snapshot["US"]), {"house_prices"})
        for key in ("interest_rate", "government_debt", "house_prices"):
            self.assertGreaterEqual(sum(key in group for group in snapshot.values()), 50)
        self.assertFalse({"XW", "XM", "5A", "4T"} & set(snapshot))
        for country, pair in snapshot.items():
            for series in pair.values():
                self.assertEqual(series["dates"], sorted(set(series["dates"])))
                self.assertEqual(len(series["dates"]), len(series["series"][country]))
                self.assertTrue(series["sourceUrl"].startswith("https://"))
        self.assertIn("Euro Area", snapshot["EU"]["interest_rate"]["label"])
        self.assertIn("EU27", snapshot["EU"]["government_debt"]["source"])
        self.assertIn("TAMAR", snapshot["AR"]["interest_rate"]["label"])


if __name__ == "__main__":
    unittest.main()
