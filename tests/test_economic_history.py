import unittest
from datetime import date

from economic_history import accept, pack, revisions, unpack
from macro_sources import short_term, transform


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 6, 4)
        self.key = ('inflation', 'FR')
        self.meta = dict(label='CPI (YoY)', frequency='Monthly', decimals=2,
                         unit='%', source='IMF', sourceUrl='https://data.imf.org/')
        self.prior = {self.key: (self.meta, {'2026-03': 2.4, '2026-04': 2.1})}

    def offer(self, values, **overrides):
        current = self.prior.copy()
        accept(current, (*self.key, dict(self.meta, **overrides), values), self.today)
        return current

    def test_exact_period_transforms_and_zero(self):
        self.assertEqual(transform({'2025-11': 9, '2026-01': 10}, 'mom'), {})
        self.assertEqual(transform({'2025-12': 10, '2026-01': 0}, 'change'), {'2026-01': -10})
        self.assertEqual(transform({'2025-01': 9, '2026-01': 9}, 'yoy'), {'2026-01': 0})

    def test_keep_old_and_log_revisions_once(self):
        current = self.offer({'2026-04': 2.25, '2026-05': 0})
        self.assertEqual(current[self.key][1]['2026-03'], 2.4)
        changes = list(revisions(self.prior, current, 't'))
        self.assertEqual([(x['kind'], x['old'], x['value']) for x in changes],
                         [('revision', 2.1, 2.25), ('observation', None, 0)])
        self.assertFalse(list(revisions(current, current, 't')))

    def test_stale_invalid_and_future_inputs(self):
        for raw in [{}, {'2026-05': float('nan')}, {'2026-03': 0}, {'2026-06': 1.5}]:
            self.assertEqual(self.offer(raw), self.prior)
        current = {}
        accept(current, ('central_debt', 'SO', self.meta, {'2024': 345062.79}), self.today)
        self.assertEqual(current, {})

    def test_source_switch_does_not_splice_incompatible_data(self):
        values = {'2026-04': 3, '2026-05': 4}
        current = self.offer(values, source='OECD')
        self.assertEqual(current[self.key][1], values)
        change, = revisions(self.prior, current, 't')
        self.assertEqual(change['kind'], 'series-change')
        self.assertEqual(change['previousHistory'], self.prior[self.key][1])

    def test_country_specific_dates_and_precision_survive_round_trip(self):
        current = dict(self.prior)
        current['inflation', 'DE'] = (self.meta, {'2026-05': 0})
        payload = pack({'inflation': ('CPI', 'prices', '%', 2)}, current, [])
        self.assertEqual(unpack(payload), current)
        self.assertEqual(payload['indicators'][0]['latest']['DE']['value'], 0)

    def test_order_when_reporting_periods_share_an_end_date(self):
        current = {('gdp', 'FR'): (self.meta, {'2025': 1}),
                   ('gdp', 'US'): (self.meta, {'2025-Q4': 2})}
        item, = pack({'gdp': ('GDP', 'gdp', 'USD', 0)}, current, [])['indicators']
        self.assertEqual(item['dates'], ['2025', '2025-Q4'])
        self.assertEqual(item['series']['US'], [None, 2])

    def test_trade_uses_same_provider_and_period(self):
        rows = list(short_term({'IMF:exports': {'FR': {'2026-03': 14, '2026-04': 18}},
                                'IMF:imports': {'FR': {'2026-03': 15}},
                                'OECD:M5': {'imports': {'FR': {'2026-04': 10}}}}))
        self.assertEqual([points for key, _, _, points in rows if key == 'balance_trade'], [{'2026-03': -1}])
