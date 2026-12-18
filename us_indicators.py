"""US releases via the Federal Reserve Bank of St. Louis, with exact-period joins."""
import csv
import io
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# key, label, agency, frequency, unit, series IDs, scaling
SPECS = [
    ('gdp_growth', 'Real GDP Growth (QoQ, Annualized)', 'BEA', 'Quarterly', '%', ['A191RL1Q225SBEA'], 1),
    ('interest_rate', 'Fed Funds Target (Upper Bound)', 'Federal Reserve', 'Daily', '%', ['DFEDTARU'], 1),
    ('inflation', 'CPI Inflation (YoY, NSA)', 'BLS', 'Monthly', '%', ['CPIAUCNS'], 1),
    ('unemployment', 'Unemployment Rate (SA)', 'BLS', 'Monthly', '%', ['UNRATE'], 1),
    ('government_debt', 'Federal Debt to GDP', 'St. Louis Fed', 'Quarterly', '%', ['GFDEGDQ188S'], 1),
    ('balance_trade', 'Goods & Services Trade Balance', 'BEA / Census', 'Monthly', 'B USD', ['BOPGSTB'], .001),
    ('current_account', 'Current Account to GDP', 'BEA', 'Quarterly', '%', ['IEABC', 'GDP'], 1),
    ('gdp_annual_growth', 'Real GDP Growth (YoY)', 'BEA', 'Quarterly', '%', ['GDPC1'], 1),
    ('gdp', 'Nominal GDP (Annual Rate)', 'BEA', 'Quarterly', 'B USD', ['GDP'], 1),
]


def download(code):
    with requests.Session() as session:
        session.mount('https://', HTTPAdapter(max_retries=Retry(
            total=2, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])))
        response = session.get('https://fred.stlouisfed.org/graph/fredgraph.csv',
                               params={'id': code}, timeout=40)
        response.raise_for_status()
        rows = csv.DictReader(io.StringIO(response.content.decode('utf-8-sig')))
        values = {date.fromisoformat(row['observation_date']): float(row[code])
                  for row in rows if row[code] not in ('', '.')}
        if len(values) < 12 or not all(map(math.isfinite, values.values())):
            raise ValueError(f'Invalid history for {code}')
        return values


def calculate(key, data, codes, scale):
    values = data[codes[0]]
    if key in ('inflation', 'gdp_annual_growth'):
        return {d: (v / values[prior] - 1) * 100 for d, v in values.items()
                if (prior := d.replace(year=d.year - 1)) in values}
    if key == 'current_account':
        # Quarterly millions divided by annualized billions, expressed as percent.
        return {d: v * .4 / data['GDP'][d] for d, v in values.items() if d in data['GDP']}
    return {d: v * scale for d, v in values.items()}


def period(d, frequency):
    if frequency == 'Quarterly':
        return f'{d.year}-Q{(d.month - 1) // 3 + 1}'
    return d.strftime('%Y-%m') if frequency == 'Monthly' else d.isoformat()


def refresh(previous):
    result = previous.copy()
    failures = []
    with ThreadPoolExecutor(4) as pool:
        tasks = {code: pool.submit(download, code) for code in sorted({c for spec in SPECS for c in spec[5]})}
        for key, label, source, frequency, unit, codes, scale in SPECS:
            try:
                data = {code: tasks[code].result() for code in codes}
                values = calculate(key, data, codes, scale)
                dates = sorted(values)
                periods = [period(d, frequency) for d in dates]
                if key in previous and (periods[-1] < previous[key]['dates'][-1] or
                                        periods[0] > previous[key]['dates'][0]):
                    raise ValueError('Official history regressed')
                if len(set(periods)) != len(periods) or dates[-1] > date.today():
                    raise ValueError('Invalid observation dates')
                result[key] = dict(label=label, source=source, frequency=frequency, unit=unit,
                                   decimals=2, codes=codes, dates=periods,
                                   series={'US': [round(values[d], 2) for d in dates]})
                print(key, periods[-1], result[key]['series']['US'][-1])
            except Exception as exc:
                print(f'::warning::{key} refresh failed: {exc}')
                failures.append(key)
    if len(failures) == len(SPECS) or len(result) < len(SPECS):
        raise RuntimeError(f'Incomplete US data: {failures}')
    return result, failures
