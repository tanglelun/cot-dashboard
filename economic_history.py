"""Canonical country/indicator history used by Indicators, Compare and Calendar."""
import json
from calendar import monthrange
from functools import lru_cache
import math
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from macro_sources import FRED, IMF, OECD, WORLD_BANK, annual, collect, economies, fetch_short_term, fred_tasks, short_term

ROOT = Path(__file__).resolve().parent


@lru_cache(maxsize=None)
def period_end(period):
    if re.fullmatch(r'\d{4}', period):
        return date(int(period), 12, 31)
    if re.fullmatch(r'\d{4}-Q[1-4]', period):
        month = int(period[-1]) * 3
    elif re.fullmatch(r'\d{4}-\d{2}', period):
        month = int(period[5:])
    else:
        return date.fromisoformat(period)
    return date(int(period[:4]), month, monthrange(int(period[:4]), month)[1])


def specs(gdp):
    annual_specs = {i['key']: (i['world_bank'], i['label'], i['category'], i['unit'], i['decimals'])
                    for i in gdp if i.get('world_bank') and i['key'] != 'gdp_annual_growth'}
    return {**annual_specs, **WORLD_BANK}


def catalog(config):
    result = {i['key']: (i['label'], i['category'], i['unit'], i['decimals']) for i in config}
    for records in [WORLD_BANK, OECD, IMF, FRED]:
        for key, item in records.items():
            result.setdefault(key, (*item[1:4], item[4] if records is WORLD_BANK else 2))
    result['hicp'] = ('Harmonised Inflation (YoY)', 'prices', '%', 2)
    result['house_prices'] = ('Nominal House Prices (YoY)', 'housing', '%', 2)
    return result


def unpack(previous):
    entries = {}
    for item in previous.get('indicators', []):
        for code, meta in item.get('metadata', {}).items():
            values = dict(zip(item['dates'], item['series'][code]))
            entries[item['key'], code] = (meta, {p: v for p, v in values.items() if v is not None})
    return entries


def snapshot_rows(snapshots):
    for code, items in snapshots.items():
        for key, item in items.items():
            dates, values = item['dates'], item['series'][code]
            if len(dates) != len(values) or len(set(dates)) != len(dates):
                raise ValueError(f'Mismatched history: {code} {key}')
            meta = {k: v for k, v in item.items() if k not in ('series', 'dates')}
            if 'codes' in meta:
                meta['source'] += ' via FRED'
                meta['sourceUrl'] = 'https://fred.stlouisfed.org/series/' + meta['codes'][0]
            yield key, code, meta, dict(zip(dates, values))


def annual_rows(sources, configs):
    for key, rows in sources.items():
        wdi, label, _, unit, decimals = configs[key]
        meta = dict(label=label, frequency='Annual', unit=unit, decimals=decimals,
                    source='World Bank · WDI', sourceUrl='https://data.worldbank.org/indicator/' + wdi)
        for code, points in rows.items():
            yield key, code, meta, points


def rank(key, meta, rows):
    # Prefer the most recent period. Use national releases ahead of aggregators on ties.
    source = meta['source'].split(' · ')[0]
    priority = {'World Bank': 0, 'BIS': 1, 'IMF': 2, 'ILOSTAT': 2, 'OECD': 3}.get(source, 4)
    return (period_end(max(rows)), priority)


def identity(meta):
    return tuple(meta.get(k) for k in ('label', 'unit', 'frequency', 'source'))


def plausible(key, value):
    # Quarantine apparent scale errors. Do not infer a correction or cap inflation.
    if key in {'unemployment', 'employment_rate', 'labor_participation', 'youth_unemployment'}:
        return 0 <= value <= 100
    if key in {'central_debt', 'government_debt', 'government_revenue', 'government_expense',
               'tax_revenue', 'broad_money', 'private_credit'}:
        return 0 <= value <= 1000
    if key == 'fiscal_balance':
        return abs(value) <= 1000
    return True


def accept(current, candidate, today):
    key, code, meta, raw = candidate
    # A new provider must supply its own history; never splice series with different definitions.
    points = {p: round(v, meta['decimals']) if meta['decimals'] else round(v)
              for p, v in raw.items() if v is not None and math.isfinite(v) and period_end(p) <= today}
    suspect = [p for p, value in points.items() if not plausible(key, value)]
    if suspect:
        print(f'::warning::{code} {key}: withheld {len(suspect)} suspect values through {max(suspect)}')
        for p in suspect:
            del points[p]
    if not points:
        return
    prior = current.get((key, code))
    if prior:
        old_meta, old = prior
        if rank(key, meta, points) < rank(key, old_meta, old):
            return
        if identity(meta) == identity(old_meta):
            points = {**old, **points}
        elif len(points) < min(len(old), 8):
            return
    current[key, code] = meta, points


def revisions(prior, current, timestamp):
    """Keep a baseline in economic_data.json and append observed changes after it."""
    if not prior:
        return
    for key, code in sorted(current):
        meta, values = current[key, code]
        old_meta, old = prior.get((key, code), ({}, {}))
        if not old:
            continue
        common = dict(country=code, indicator=key, observedAt=timestamp, source=meta['source'],
                      label=meta['label'], unit=meta['unit'])
        if identity(old_meta) != identity(meta):
            yield dict(**common, kind='series-change', previousMetadata=old_meta,
                       previousHistory=old, period=max(values), value=values[max(values)], old=None)
            continue
        for period in sorted(values):
            if values[period] != old.get(period):
                yield dict(**common, period=period, old=old.get(period), value=values[period],
                           kind='revision' if period in old else 'observation')


def pack(config, current, countries):
    indicators = []
    grouped = defaultdict(dict)
    for (key, code), entry in current.items():
        grouped[key][code] = entry
    for key, (title, category, unit, decimals) in config.items():
        group = grouped[key]
        if not group:
            continue
        # A month, quarter and year can end on the same date. Break ties
        # deterministically so unchanged snapshots do not redeploy the site.
        periods = {p for _, values in group.values() for p in values}
        dates = sorted(periods, key=lambda p: (period_end(p), p))
        series, metadata, latest = {}, {}, {}
        for code in sorted(group):
            meta, rows = group[code]
            metadata[code] = meta
            series[code] = [rows.get(period) for period in dates]
            period = max(rows)
            latest[code] = dict(date=period, year=period, value=rows[period])
        indicators.append(dict(key=key, label=title, short=title, category=category,
                               unit=unit, decimals=decimals, dates=dates, series=series,
                               metadata=metadata, latest=latest))
    return dict(countries=countries, indicators=indicators)


def build(previous, config, us, mode='full', inputs=None):
    old = unpack(previous)
    current = old.copy()
    now = datetime.now(timezone.utc)
    today = now.date()
    configs = specs(config)
    countries = previous.get('countries', [])
    if inputs is not None:
        countries, yearly, regular = inputs
    elif mode == 'full':
        try:
            countries = economies()
            yearly = annual(countries, configs)
        except Exception as exc:
            if not old:
                raise
            print(f'::warning::Retaining World Bank history: {exc}')
            countries, yearly = previous['countries'], {}
        regular = fetch_short_term(countries)
    elif mode == 'releases':
        yearly, regular = {}, fetch_short_term(countries)
    elif mode == 'us':
        yearly, regular = {}, collect(fred_tasks())
    else:
        yearly, regular = {}, {}
    allowed = {c['code'] for c in countries}
    if old and not {code for _, code in old} <= allowed:
        raise ValueError('Economy list regressed')
    sources = [annual_rows(yearly, configs), short_term(regular)]
    for filename in ['gdp_official.json', 'rates_official.json', 'labor_gdp.json']:
        path = ROOT / filename
        if path.exists():
            sources.append(snapshot_rows(json.loads(path.read_text())))
    sources.append(snapshot_rows({'US': us}))
    for rows in sources:
        for candidate in rows:
            if candidate[1] in allowed:
                accept(current, candidate, today)
    result = pack(catalog(config), current, countries)
    if current.keys() - {(item['key'], c) for item in result['indicators'] for c in item['series']}:
        raise ValueError('Unregistered series in the combined dataset')
    if len(result['indicators']) < 90 or len(current) < 7000:
        raise ValueError('Insufficient coverage, preserving the published dataset')
    result['usOfficial'] = us
    result['updated'] = previous.get('updated') if old == current else now.strftime('%Y-%m-%d %H:%M UTC')
    return result, list(revisions(old, current, now.strftime('%Y-%m-%dT%H:%M:%SZ')))
