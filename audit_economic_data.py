"""Verify the canonical data and the country files served to all economic views."""
from collections import Counter
from datetime import date, timedelta
import json
import math
from pathlib import Path

from economic_history import period_end

ROOT = Path(__file__).resolve().parent


def audit(payload, root=ROOT):
    countries = {c['code'] for c in payload['countries']}
    if len(countries) != len(payload['countries']):
        raise ValueError('Duplicate country code')
    items = {i['key']: i for i in payload['indicators']}
    if len(items) != len(payload['indicators']):
        raise ValueError('Duplicate indicator key')
    frequencies = Counter()
    lines = []
    total = 0
    today = date.today()
    for code in sorted(countries):
        file = root / 'economic_series' / f'{code}.json'
        compact = {i['key']: i for i in json.loads(file.read_text())['indicators']}
        if not compact or set(compact) != {k for k, i in items.items() if code in i['series']}:
            raise ValueError(f'Country coverage mismatch {code}')
        for key, series in compact.items():
            original = items[key]
            meta = series['metadata'][code]
            if meta != original['metadata'][code] or not meta['source'] or not meta['sourceUrl'].startswith('https://'):
                raise ValueError(f'Invalid source {key} {code}')
            freq = meta['frequency']
            dates = series['dates']
            values = series['series'][code]
            expected = [(p, v) for p, v in zip(original['dates'], original['series'][code]) if v is not None]
            latest = original['latest'][code]
            if (len(original['dates']) != len(original['series'][code]) or len(dates) != len(values)
                    or not dates or sorted(set(dates)) != dates or expected != list(zip(dates, values))
                    or latest['date'] != dates[-1] or latest['value'] != values[-1]
                    or period_end(dates[-1]) > today or not all(map(math.isfinite, values))):
                raise ValueError(f'Invalid history {key} {code}')
            lengths = {'Annual': 4, 'Quarterly': 7, 'Monthly': 7}
            if any(len(p) != lengths.get(freq, 10) or ('-Q' in p) != (freq == 'Quarterly') for p in dates):
                raise ValueError(f'Inconsistent periods {key} {code}')
            total += len(values)
            frequencies[freq] += 1
    for key, item in items.items():
        if not set(item['series']) == set(item['latest']) == set(item['metadata']) <= countries:
            raise ValueError(f'Missing series metadata: {key}')
        older = []
        for code, latest in item['latest'].items():
            freq = item['metadata'][code]['frequency']
            limit = {'Annual': 730, 'Quarterly': 240, 'Monthly': 120}.get(freq, 45)
            if period_end(latest['date']) < today - timedelta(days=limit):
                older.append(f"{code} ({latest['date']})")
        lines.append(f"{key} | {len(item['series'])} economies | older observations: {', '.join(sorted(older)) or 'none'}")
    overview = [
        f"Dataset updated {payload['updated']}",
        f"{len(items)} indicators across {len(countries)} economies",
        f"{sum(frequencies.values())} series, {total} observations",
        *[f'{key}: {count}' for key, count in sorted(frequencies.items())],
        'Review thresholds in days: annual 730, quarterly 240, monthly 120, other 45.',
        'Older dates can reflect publication lags or discontinued series.',
    ]
    return '\n'.join(overview + [''] + lines) + '\n'


if __name__ == '__main__':
    result = audit(json.loads((ROOT / 'economic_data.json').read_text()))
    (ROOT / 'economic_data_audit.txt').write_text(result)
    print('\n'.join(result.splitlines()[:3]))
