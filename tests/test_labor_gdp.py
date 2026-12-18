import gzip
import unittest
from datetime import date

import labor_gdp as data


class LaborGdpTest(unittest.TestCase):
    def test_exact_quarter_joins_and_seasonality(self):
        levels = {"2023-Q4": 100, "2024-Q1": 105, "2024-Q3": 140, "2024-Q4": 120}
        self.assertEqual(data.growth(levels, 1), {"2024-Q1": 5, "2024-Q4": -14.28571})
        self.assertEqual(data.growth(levels, 4), {"2024-Q4": 20})
        candidates = list(data.series("QNEA", {("IN", "NSA", "Q"): levels}))
        self.assertEqual([r[1] for r in candidates], ["gdp_annual_growth"])

    def test_cross_base_year_jump_not_published(self):
        levels = {f"{y}-Q{q}": 100 if y == 2014 else value
                  for y in (2014, 2015) for q, value in enumerate((152, 140, 143, 128), 1)}
        self.assertEqual(data.growth(levels, 4), {})
        self.assertEqual(data.growth({"2020-Q2": 100, "2021-Q2": 141}, 4), {"2021-Q2": 41})

    def test_ilo_separate_surveys_and_population(self):
        text = ("ref_area,source,indicator,sex,classif1,time,obs_value,obs_status\n"
                "IND,BA:101,UNE_DEAP_SEX_AGE_RT,SEX_T,AGE_YTHADULT_YGE15,2024Q1,5,\n"
                "IND,BA:102,UNE_DEAP_SEX_AGE_RT,SEX_T,AGE_YTHADULT_YGE15,2024Q1,6,\n"
                "IND,BA:101,UNE_DEAP_SEX_AGE_RT,SEX_T,AGE_YTHADULT_YGE25,2024Q1,2,\n"
                "IND,BA:101,UNE_DEAP_SEX_AGE_RT,SEX_F,AGE_YTHADULT_YGE15,2024Q1,3,\n"
                "IND,BA:101,UNE_DEAP_SEX_AGE_RT,SEX_T,AGE_YTHADULT_YGE15,2024Q2,1,U\n")
        records = data.parse_rows("ILO-Q", gzip.compress(text.encode()), {"IND": "IN"})
        self.assertEqual(records, {("IN", "BA:101", "Q"): {"2024-Q1": 5},
                                   ("IN", "BA:102", "Q"): {"2024-Q1": 6}})
        with self.assertRaises(ValueError):
            data.parse_rows("ILO-Q", text.replace(",5,", ",101,").encode(), {"IND": "IN"})

    def test_newest_frequency_and_preservation(self):
        y = date.today().year - 1
        monthly = ("IN", "unemployment", "Rate", "Monthly Source", "url",
                   {f"{y}-09": 4, f"{y}-10": 5}, 1)
        quarterly = ("IN", "unemployment", "Rate", "Quarterly Source", "url",
                     {f"{y}-Q2": 2, f"{y}-Q3": 3}, 2)
        result, count = data.choose({}, [monthly, quarterly])
        self.assertEqual(count, 1)
        self.assertEqual(result["IN"]["unemployment"]["frequency"], "Monthly")
        self.assertEqual(data.choose(result, [quarterly]), (result, 0))
        self.assertEqual(data.choose(result, []), (result, 0))

    def test_nbs_excludes_average_and_local_rates(self):
        url = data.NBS + "202612/t20261215_1966084.html"
        text = ("1—11月份，全国城镇调查失业率平均值为5.2%。"
                "11<span>月份</span>，全国城镇调查失业率为5.1%。"
                "本地户籍劳动力调查失业率为5.2%。")
        self.assertEqual(data.chinese_release(url, text), ("2026-11", 5.1))
        with self.assertRaises(ValueError):
            data.chinese_release(url, "1—11月份，全国城镇调查失业率为5.2%。")
        with self.assertRaises(ValueError):
            data.chinese_release(url, text + "11月份，全国城镇调查失业率为6%。")
        self.assertEqual(data.chinese_release(
            data.NBS + "202701/t20270116_123.html", "12月份，全国城镇调查失业率为5.0%。"),
            ("2026-12", 5))


if __name__ == "__main__":
    unittest.main()
