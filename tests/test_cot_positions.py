import unittest
import pandas as pd
from cot_historical import parse_legacy_year, parse_position

class CotPositionsTest(unittest.TestCase):
    def row(self):
        return {'As of Date in Form YYYY-MM-DD':'2026-11-24','Market and Exchange Names':'CORN',
                'Noncommercial Positions-Long (All)':100,'Noncommercial Positions-Short (All)':70,
                'Commercial Positions-Long (All)':40,'Commercial Positions-Short (All)':80,
                'Nonreportable Positions-Long (All)':30,'Nonreportable Positions-Short (All)':20}
    def parse(self, row):
        return parse_legacy_year(pd.DataFrame([row]), [('Corn','CORN')],pd.Timestamp('2020-01-01'))[0]
    def test_real_fields(self):
        record=self.parse(self.row())
        self.assertEqual([record[k] for k in ['Comm Net','NonComm Net','NonReport Net']],[-40,30,10])
    def test_missing_not_inferred(self):
        row=self.row(); row['Commercial Positions-Long (All)']=None
        record=self.parse(row)
        self.assertIsNone(record['Comm Net'])
        self.assertEqual(record['NonReport Net'],10)
        self.assertIsNone(parse_position('invalid'))
        self.assertEqual(parse_position('0'),0)

if __name__=='__main__': unittest.main()
