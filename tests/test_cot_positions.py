import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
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

class CotOverviewTest(unittest.TestCase):
    def render(self, records):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            generator = Path(__file__).resolve().parents[1] / 'generate_history_html.py'
            shutil.copy(generator, path)
            pd.DataFrame(records, columns=['Date', 'Commodity', 'NonComm Long', 'NonComm Short', 'NonComm Net']).to_csv(
                path / 'cot_noncommercial_history.csv', index=False)
            subprocess.run([sys.executable, generator.name], cwd=path, check=True, stdout=subprocess.DEVNULL)
            return (path / 'cot_noncommercial_history.html').read_text(encoding='utf-8')

    def test_latest_net_change_in_both_views(self):
        # Different gaps between reports, with zero and missing prior positions.
        rows = [
            ('Coffee', 100, 125), ('Sugar', 100, 90), ('Cocoa', -100, -60),
            ('Corn', -100, -110), ('Cotton', -100, 20), ('Wheat', 50, 50),
            ('Copper', 0, 10), ('Gold', None, 20), ('Silver', 10, None),
        ]
        records = []
        for name, previous, latest in rows:
            for date, net in [('2026-12-08', 5), ('2026-12-14', previous), ('2026-12-16', latest)]:
                if net is not None:
                    records.append([date, name, max(net, 0), max(-net, 0), net])
        html = self.render(records)
        self.assertIn('id="show-changes" type="checkbox" role="switch"', html)

        for table, net_index in zip(re.findall(r'<tbody>(.*?)</tbody>', html, re.S), (1, 3), strict=True):
            # Check the change's own sign, including historical and long/short cells.
            for attrs, label in re.findall(r'<small([^>]*)>([^<]+)</small>', table):
                if label == '0.00%':
                    self.assertNotIn('data-direction', attrs)
                else:
                    direction = 'up' if label.startswith('+') else 'down'
                    self.assertIn(f'data-direction="{direction}"', attrs, label)
            changes = {}
            for row in table.splitlines():
                cells = re.findall(r'<td[^>]*>(.*?)</td>', row)
                for index, cell in enumerate(cells):
                    if 'class="net-change"' in cell:
                        self.assertEqual(index, net_index)
                        self.assertIn('2026-12-14', cell)
                        code = re.search(r'charts/(\w+)\.html', cells[0]).group(1)
                        changes[code] = re.search(r'>([^<]+)</small>', cell).group(1)
            self.assertEqual(changes, {'KC': '+25.00%', 'SB': '-10.00%', 'CC': '+40.00%',
                                       'ZC': '-10.00%', 'CT': '+120.00%', 'ZW': '0.00%'})

    def test_changes_use_adjacent_reports_for_each_position_type(self):
        dates = pd.date_range('2025-01-01', periods=53, freq='7D').strftime('%Y-%m-%d')
        records = [[date, 'Coffee', 100, 200, -100] for date in dates]
        records[1][2:] = [120, 180, -60]
        records[-2][2:] = [50, 250, -200]
        html = self.render(records)
        net, all_positions = [
            re.findall(r'<small[^>]*>([^<]+)</small>', row)
            for row in html.splitlines() if 'charts/KC.html' in row
        ]
        self.assertEqual(len(net), 52)
        self.assertEqual(len(all_positions), 52 * 3)
        self.assertEqual(net, all_positions[2::3])
        self.assertEqual(all_positions[:6], ['+100.00%', '-20.00%', '+50.00%', '-50.00%', '+25.00%', '-100.00%'])
        self.assertEqual(all_positions[-3:], ['+20.00%', '-10.00%', '+40.00%'])
        self.assertIn(f'title="vs {dates[0]}"', html)

if __name__=='__main__': unittest.main()
