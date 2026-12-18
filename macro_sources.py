"""Free public time series. Keep annual WDI data distinct from short-term releases."""
import csv
import io
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def get(url, **kwargs):
    with requests.Session() as session:
        session.mount('https://', HTTPAdapter(max_retries=Retry(
            total=2, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])))
        response = session.get(url, timeout=65, **kwargs)
        response.raise_for_status()
        return response


def economies():
    response = get('https://api.worldbank.org/v2/country?format=json&per_page=500').json()
    if response[0]['pages'] != 1:
        raise ValueError('Incomplete World Bank economy list')
    countries = [
        dict(code=r['iso2Code'], name=r['name'], iso3=r['id'])
        for r in response[1] if r['region']['value'] != 'Aggregates' or r['id'] == 'EUU'
    ]
    if len(countries) < 200 or len({c['code'] for c in countries}) != len(countries):
        raise ValueError('Invalid economy list')
    return sorted(countries, key=lambda c: c['name'])


# key -> (WDI series ID, title, category, unit, decimals)
WORLD_BANK = {
    'annual_inflation': ('FP.CPI.TOTL.ZG', 'CPI Inflation (Annual Average)', 'prices', '%', 2),
    'annual_unemployment': ('SL.UEM.TOTL.ZS', 'Unemployment (ILO Modelled, Annual)', 'labor', '%', 2),
    'annual_current_account': ('BN.CAB.XOKA.GD.ZS', 'Current Account to GDP (Annual)', 'trade', '%', 2),
    'annual_trade': ('NE.RSB.GNFS.CD', 'Goods & Services Balance (Annual)', 'trade', 'USD', 0),
    'central_debt': ('GC.DOD.TOTL.GD.ZS', 'Central Government Debt to GDP (Annual)', 'government', '%', 2),
    'population': ('SP.POP.TOTL', 'Population', 'labor', 'people', 0),
    'labor_force': ('SL.TLF.TOTL.IN', 'Labor Force', 'labor', 'people', 0),
    'labor_participation': ('SL.TLF.CACT.ZS', 'Labor Force Participation (15+, ILO Modelled)', 'labor', '%', 2),
    'employment_rate': ('SL.EMP.TOTL.SP.ZS', 'Employment to Population (15+, ILO Modelled)', 'labor', '%', 2),
    'youth_unemployment': ('SL.UEM.1524.ZS', 'Youth Unemployment (15–24, ILO Modelled)', 'labor', '%', 2),
    'productivity': ('SL.GDP.PCAP.EM.KD', 'GDP per Worker (PPP, 2021)', 'labor', 'Int. $', 0),
    'fiscal_balance': ('GC.NLD.TOTL.GD.ZS', 'Government Net Lending to GDP', 'government', '%', 2),
    'government_expense': ('GC.XPN.TOTL.GD.ZS', 'Government Expense to GDP', 'government', '%', 2),
    'government_revenue': ('GC.REV.XGRT.GD.ZS', 'Revenue Excluding Grants to GDP', 'government', '%', 2),
    'government_spending': ('NE.CON.GOVT.ZS', 'Government Consumption to GDP', 'government', '%', 2),
    'defense': ('MS.MIL.XPND.GD.ZS', 'Military Spending to GDP', 'government', '%', 2),
    'tax_revenue': ('GC.TAX.TOTL.GD.ZS', 'Tax Revenue to GDP', 'taxes', '%', 2),
    'income_taxes': ('GC.TAX.YPKG.RV.ZS', 'Income & Capital Gains Taxes / Revenue', 'taxes', '%', 2),
    'sales_taxes': ('GC.TAX.GSRV.RV.ZS', 'Goods & Services Taxes / Revenue', 'taxes', '%', 2),
    'deflator': ('NY.GDP.DEFL.KD.ZG', 'GDP Deflator (Annual Change)', 'prices', '%', 2),
    'broad_money': ('FM.LBL.BMNY.GD.ZS', 'Broad Money to GDP', 'money', '%', 2),
    'broad_money_growth': ('FM.LBL.BMNY.ZG', 'Broad Money Growth (Annual)', 'money', '%', 2),
    'reserves': ('FI.RES.TOTL.CD', 'Total Reserves Including Gold', 'money', 'USD', 0),
    'private_credit': ('FS.AST.PRVT.GD.ZS', 'Private Sector Credit to GDP', 'money', '%', 2),
    'lending_rate': ('FR.INR.LEND', 'Bank Lending Rate (Annual)', 'money', '%', 2),
    'deposit_rate': ('FR.INR.DPST', 'Bank Deposit Rate (Annual)', 'money', '%', 2),
    'fdi': ('BX.KLT.DINV.WD.GD.ZS', 'Net FDI Inflows to GDP', 'trade', '%', 2),
    'current_account_usd': ('BN.CAB.XOKA.CD', 'Current Account Balance (Annual)', 'trade', 'USD', 0),
    'exports_annual': ('NE.EXP.GNFS.CD', 'Goods & Services Exports (Annual)', 'trade', 'USD', 0),
    'imports_annual': ('NE.IMP.GNFS.CD', 'Goods & Services Imports (Annual)', 'trade', 'USD', 0),
    'external_debt': ('DT.DOD.DECT.CD', 'External Debt Stock', 'trade', 'USD', 0),
    'tourists': ('ST.INT.ARVL', 'International Tourist Arrivals', 'trade', 'arrivals', 0),
    'industrial_growth': ('NV.IND.TOTL.KD.ZG', 'Industrial Value Added (Annual Change)', 'business', '%', 2),
    'capital_formation': ('NE.GDI.TOTL.ZS', 'Gross Capital Formation to GDP', 'business', '%', 2),
    'market_cap': ('CM.MKT.LCAP.GD.ZS', 'Listed Companies Market Cap to GDP', 'business', '%', 2),
    'listed_companies': ('CM.MKT.LDOM.NO', 'Domestic Listed Companies', 'business', 'companies', 0),
    'electricity': ('EG.USE.ELEC.KH.PC', 'Electricity Consumption per Capita', 'energy', 'kWh', 1),
    'energy_use': ('EG.USE.PCAP.KG.OE', 'Energy Use per Capita', 'energy', 'kg oil equiv.', 1),
    'renewables': ('EG.FEC.RNEW.ZS', 'Renewables in Final Energy Use', 'energy', '%', 2),
    'net_energy_imports': ('EG.IMP.CONS.ZS', 'Net Energy Imports / Energy Use', 'energy', '%', 2),
    'consumption': ('NE.CON.PRVT.CD', 'Household & NPISH Consumption', 'consumer', 'USD', 0),
    'consumption_growth': ('NE.CON.PRVT.KD.ZG', 'Real Household & NPISH Consumption Growth', 'consumer', '%', 2),
    'savings': ('NY.GNS.ICTR.ZS', 'Gross Savings to GDP', 'consumer', '%', 2),
    'co2': ('EN.GHG.CO2.MT.CE.AR5', 'CO₂ Emissions Excluding Land Use', 'climate', 'Mt CO₂e', 2),
    'co2_per_capita': ('EN.GHG.CO2.PC.CE.AR5', 'CO₂ per Capita Excluding Land Use', 'climate', 't CO₂e', 2),
    'forest': ('AG.LND.FRST.ZS', 'Forest Area / Land Area', 'climate', '%', 2),
    'life_expectancy': ('SP.DYN.LE00.IN', 'Life Expectancy at Birth', 'health', 'years', 2),
    'health_spending': ('SH.XPD.CHEX.GD.ZS', 'Health Spending to GDP', 'health', '%', 2),
    'hospital_beds': ('SH.MED.BEDS.ZS', 'Hospital Beds per 1,000 People', 'health', 'beds', 2),
    'physicians': ('SH.MED.PHYS.ZS', 'Physicians per 1,000 People', 'health', 'physicians', 2),
}


def wdi_csv(countries, indicator):
    """Read the provider's CSV directly, including revisions to prior years."""
    url = f'https://api.worldbank.org/v2/en/indicator/{indicator}?downloadformat=csv'
    with zipfile.ZipFile(io.BytesIO(requests.get(url, timeout=(8, 25)).content)) as archive:
        filename, = [n for n in archive.namelist() if n.startswith('API_') and n.endswith('.csv')]
        data = archive.read(filename).decode('utf-8-sig')
    rows = csv.DictReader(io.StringIO(data[data.index('"Country Name","Country Code"'):]))
    result = {}
    for row in rows:
        if row['Indicator Code'] != indicator:
            raise ValueError('Mismatched World Bank indicator')
        code = countries.get(row['Country Code'])
        if code:
            values = {year: float(v) for year, v in row.items()
                      if year and year.isdigit() and int(year) < date.today().year and v}
            if values:
                result[code] = values
    if not result:
        raise ValueError(f'No observations for {indicator}')
    return result


def wdi_series(countries, indicator):
    try:
        return wdi_csv(countries, indicator)
    except (requests.RequestException, zipfile.BadZipFile, ValueError, KeyError) as exc:
        print(f'Retrying WDI {indicator} as JSON: {exc}')
    url = f'https://api.worldbank.org/v2/country/all/indicator/{indicator}?format=json&per_page=20000'
    info, rows = get(url).json()
    if info['pages'] != 1 or not rows:
        raise ValueError('Incomplete WDI response')
    result = defaultdict(dict)
    for row in rows:
        code = countries.get(row['countryiso3code'])
        if code and row['value'] is not None and int(row['date']) < date.today().year:
            result[code][row['date']] = float(row['value'])
    return dict(result)


def collect(tasks, workers=3):
    result = {}
    with ThreadPoolExecutor(workers) as pool:
        pending = {key: pool.submit(fetch) for key, fetch in tasks.items()}
        for key, task in pending.items():
            try:
                result[key] = task.result()
            except Exception as exc:
                print(f'::warning::Failed to update {key}: {exc}')
    if not result:
        raise RuntimeError('No sources succeeded')
    return result


def annual(countries, specs):
    by_iso = {c['iso3']: c['code'] for c in countries}
    tasks = {key: partial(wdi_series, by_iso, spec[0]) for key, spec in specs.items()}
    return collect(tasks)

# Select exact SDMX dimensions, including adjustment and growth transformation.
OECD = {
    'gdp_growth': ('Q.B1GQ_Q.GR._T.Y.G1', 'Real GDP Growth (QoQ, SA)', 'gdp', '%'),
    'gdp_annual_growth': ('Q.B1GQ_Q.GR._T.Y.GY', 'Real GDP Growth (YoY, SA)', 'gdp', '%'),
    'current_account': ('Q.CA_GDP.PT_B1GQ._T.Y._Z', 'Current Account to GDP (SA)', 'trade', '%'),
    'unemployment': ('M.UNEMP.PT_LF._T.Y._Z', 'Unemployment Rate (SA)', 'labor', '%'),
    'employment': ('M.EMP.PS._T.Y._Z', 'Employed Persons (SA)', 'labor', 'thousand'),
    'employment_change': ('M.EMP.GR._T.Y.G1', 'Employment Change (MoM, SA)', 'labor', '%'),
    'hourly_earnings': ('M.H_EARN.GR.C.Y.GY', 'Manufacturing Hourly Earnings (YoY, SA)', 'labor', '%'),
    'inflation': ('M.CP.GR._Z._Z.GY', 'CPI Inflation (YoY)', 'prices', '%'),
    'inflation_mom': ('M.CP.GR._Z._Z.G1', 'CPI Inflation (MoM)', 'prices', '%'),
    'exports': ('M.EX.USD._T.Y._Z', 'Merchandise Exports (SA)', 'trade', 'B USD'),
    'imports': ('M.IM.USD._T.Y._Z', 'Merchandise Imports (SA)', 'trade', 'B USD'),
    'industrial_production': ('M.PRVM.GR.BTE.Y.GY', 'Industrial Production (YoY, SA)', 'business', '%'),
    'industrial_production_mom': ('M.PRVM.GR.BTE.Y.G1', 'Industrial Production (MoM, SA)', 'business', '%'),
    'manufacturing': ('M.PRVM.GR.C.Y.GY', 'Manufacturing Output (YoY, SA)', 'business', '%'),
    'construction': ('M.PRVM.GR.F.Y.GY', 'Construction Output (YoY, SA)', 'business', '%'),
    'building_permits': ('M.NODW.GR.F41.Y.GY', 'Dwelling Permits (YoY, SA)', 'housing', '%'),
    'car_registrations': ('M.TOCAPA.GR.G45.Y.GY', 'Passenger Car Registrations (YoY, SA)', 'consumer', '%'),
    'retail_sales': ('M.TOVM.GR.G47.Y.G1', 'Retail Sales Volume (MoM, SA)', 'consumer', '%'),
    'retail_sales_yoy': ('M.TOVM.GR.G47.Y.GY', 'Retail Sales Volume (YoY, SA)', 'consumer', '%'),
    'business_confidence': ('M.BCICP.PB.C.Y._Z', 'Manufacturing Confidence (SA)', 'business', 'balance'),
    'consumer_confidence': ('M.CCICP.PB._Z.Y._Z', 'Consumer Confidence (SA)', 'consumer', 'balance'),
    'money_m1': ('M.MANM.GR._Z.Y.G1', 'M1 Growth (MoM, SA)', 'money', '%'),
    'money_m3': ('M.MABM.GR._Z.Y.GY', 'M3 Growth (YoY, SA)', 'money', '%'),
    'long_rate': ('M.IRLT.PA._Z._Z._Z', 'Long-Term Interest Rate', 'money', '%'),
    'interbank': ('M.IR3TIB.PA._Z._Z._Z', 'Short-Term Interbank Rate', 'money', '%'),
    'leading_index': ('M.LI.IX._T.AA._Z', 'Composite Leading Indicator', 'business', 'Index'),
}
IMF = {
    'inflation': ('CPI/.CPI._T.YOY_PCH_PA_PT.M', 'CPI Inflation (YoY)', 'prices', '%'),
    'inflation_mom': ('CPI/.CPI._T.POP_PCH_PA_PT.M', 'CPI Inflation (MoM)', 'prices', '%'),
    'cpi': ('CPI/.CPI._T.IX.M', 'Consumer Price Index', 'prices', 'Index'),
    'food_inflation': ('CPI/.CPI.CP01.IX.M', 'Food & Non-Alcoholic Beverages (YoY)', 'prices', '%'),
    'housing_inflation': ('CPI/.CPI.CP04.IX.M', 'Housing & Utilities (YoY)', 'prices', '%'),
    'ppi': ('PPI/.PPI.YOY_PCH_PT.M', 'Producer Prices (YoY)', 'prices', '%'),
    'ppi_mom': ('PPI/.PPI.POP_PCH_PT.M', 'Producer Prices (MoM)', 'prices', '%'),
    'industrial_production': ('PI/.IND.SA_YOY_PCH_PT.M', 'Industrial Production (YoY, SA)', 'business', '%'),
    'mining': ('PI/.B.YOY_PCH_PT.M', 'Mining Output (YoY)', 'business', '%'),
    'exports': ('ITG/.XG.FOB_USD.M', 'Merchandise Exports (FOB)', 'trade', 'B USD'),
    'imports': ('ITG/.MG.CIF_USD.M', 'Merchandise Imports (CIF)', 'trade', 'B USD'),
}
FRED = {
    'nonfarm_payrolls': ('PAYEMS', 'Nonfarm Payroll Change (MoM, SA)', 'labor', 'thousand', 'BLS', 'change'),
    'jobless_claims': ('ICSA', 'Initial Jobless Claims (SA)', 'labor', 'claims', 'DOL', 'weekly'),
    'continuing_claims': ('CCSA', 'Continuing Jobless Claims (SA)', 'labor', 'claims', 'DOL', 'weekly'),
    'job_openings': ('JTSJOL', 'Job Openings (JOLTS, SA)', 'labor', 'thousand', 'BLS', ''),
    'participation_rate': ('CIVPART', 'Labor Force Participation (SA)', 'labor', '%', 'BLS', ''),
    'avg_earnings': ('CES0500000003', 'Private Hourly Earnings (MoM, SA)', 'labor', '%', 'BLS', 'mom'),
    'core_inflation': ('CPILFENS', 'Core CPI Inflation (YoY, NSA)', 'prices', '%', 'BLS', 'yoy'),
    'inflation_mom': ('CPIAUCSL', 'CPI Inflation (MoM, SA)', 'prices', '%', 'BLS', 'mom'),
    'core_inflation_mom': ('CPILFESL', 'Core CPI Inflation (MoM, SA)', 'prices', '%', 'BLS', 'mom'),
    'pce': ('PCEPI', 'PCE Price Index (YoY)', 'prices', '%', 'BEA', 'yoy'),
    'core_pce': ('PCEPILFE', 'Core PCE Price Index (YoY)', 'prices', '%', 'BEA', 'yoy'),
    'pce_mom': ('PCEPI', 'PCE Price Index (MoM)', 'prices', '%', 'BEA', 'mom'),
    'core_pce_mom': ('PCEPILFE', 'Core PCE Price Index (MoM)', 'prices', '%', 'BEA', 'mom'),
    'housing_starts': ('HOUST', 'Housing Starts (SAAR)', 'housing', 'thousand', 'Census / HUD', ''),
    'new_home_sales': ('HSN1F', 'New Single-Family Home Sales (SAAR)', 'housing', 'thousand', 'Census / HUD', ''),
    'permits_us': ('PERMIT', 'Building Permits (SAAR)', 'housing', 'thousand', 'Census / HUD', ''),
    'durable_orders': ('DGORDER', 'Durable Goods Orders (MoM, SA)', 'business', '%', 'Census', 'mom'),
    'utilization': ('TCU', 'Capacity Utilization', 'business', '%', 'Federal Reserve', ''),
    'industrial_production_mom': ('INDPRO', 'Industrial Production (MoM, SA)', 'business', '%', 'Federal Reserve', 'mom'),
    'retail_us': ('RSAFS', 'Advance Retail & Food Services Sales (MoM, SA)', 'consumer', '%', 'Census', 'mom'),
    'income': ('PI', 'Personal Income (MoM, SA)', 'consumer', '%', 'BEA', 'mom'),
    'spending': ('PCE', 'Personal Spending (MoM, SA)', 'consumer', '%', 'BEA', 'mom'),
    'personal_saving': ('PSAVERT', 'Personal Saving Rate', 'consumer', '%', 'BEA', ''),
    'm2': ('M2SL', 'M2 (SA)', 'money', 'B USD', 'Federal Reserve', ''),
}
KEI = 'https://sdmx.oecd.org/public/rest/v1/data/OECD.SDD.STES,DSD_KEI@DF_KEI/'
IMF_URL = 'https://api.imf.org/external/sdmx/2.1/data/IMF.STA,'
HICP = 'https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?coicop18=TOTAL&unit=RCH_A'


def previous_period(period, lag):
    month = int(period[:4]) * 12 + int(period[5:]) - 1 - lag
    return f'{month // 12}-{month % 12 + 1:02}'


def transform(rows, method):
    if method not in ('mom', 'yoy', 'change'):
        return rows
    out = {}
    for period, value in rows.items():
        old = rows.get(previous_period(period, 12 if method == 'yoy' else 1))
        if old is not None and (method == 'change' or old):
            out[period] = value - old if method == 'change' else 100 * (value / old - 1)
    return out


def imf_series(countries, key, path, since):
    import xml.etree.ElementTree as ET
    xml = get(f'{IMF_URL}{path}?startPeriod={since}').content
    data = {}
    for series in ET.fromstring(xml).iter('Series'):
        code = countries.get(series.get('COUNTRY'))
        if not code or series.get('FREQUENCY') != 'M':
            continue
        rows = {r.get('TIME_PERIOD').replace('-M', '-'): float(r.get('OBS_VALUE'))
                for r in series.findall('Obs') if r.get('OBS_VALUE') and r.get('OBS_STATUS') != 'F'}
        if key in ('exports', 'imports'):
            rows = {p: v / 1e9 for p, v in rows.items()}
        if key in ('food_inflation', 'housing_inflation'):
            rows = transform(rows, 'yoy')
        if rows:
            data[code] = rows
    if not data:
        raise ValueError(f'Empty IMF response for {path}')
    return data


def oecd_series(countries, keys, since):
    lookup = {OECD[key][0]: key for key in keys}
    measures = sorted({s.split('.')[1] for s in lookup})
    freq = next(iter(lookup))[0]
    url = f"{KEI}.{freq}.{'+'.join(measures)}....?format=csvfile&startPeriod={since}"
    result = defaultdict(lambda: defaultdict(dict))
    fields = ('FREQ', 'MEASURE', 'UNIT_MEASURE', 'ACTIVITY', 'ADJUSTMENT', 'TRANSFORMATION')
    for row in csv.DictReader(io.StringIO(get(url).content.decode('utf-8-sig'))):
        code = countries.get(row['REF_AREA'])
        key = lookup.get('.'.join(row[f] for f in fields))
        if not code or not key or not row['OBS_VALUE'] or row['OBS_STATUS'] == 'F':
            continue
        target = 9 if key in ('exports', 'imports') else 3 if key == 'employment' else 0
        result[key][code][row['TIME_PERIOD']] = float(row['OBS_VALUE']) * 10**(int(row['UNIT_MULT']) - target)
    if not result:
        raise ValueError(f'Empty OECD response for {keys}')
    return {k: dict(v) for k, v in result.items()}


def inflation_bis():
    url = 'https://stats.bis.org/api/v1/data/WS_LONG_CPI/M..771?format=csv'
    result = defaultdict(dict)
    for row in csv.DictReader(io.StringIO(get(url).content.decode('utf-8-sig'))):
        if row['OBS_VALUE']:
            result[row['REF_AREA']][row['TIME_PERIOD']] = float(row['OBS_VALUE'])
    return dict(result)


def eurostat():
    response = get(HICP).json()
    if response['id'] != ['freq', 'unit', 'coicop18', 'geo', 'time'] or response['size'][:3] != [1, 1, 1]:
        raise ValueError('Unexpected Eurostat dimensions')
    countries, periods = [response['dimension'][i]['category']['index'] for i in ('geo', 'time')]
    result = defaultdict(dict)
    for geo, index in countries.items():
        code = {'EU27_2020': 'EU', 'EL': 'GR'}.get(geo, geo)
        for period, offset in periods.items():
            value = response['value'].get(str(index * len(periods) + offset))
            if value is not None:
                result[code][period] = value
    return dict(result)


def fred_tasks():
    from us_indicators import download
    return {f'FRED:{s[0]}': partial(download, s[0]) for s in FRED.values()}


def fetch_short_term(countries, since='1990'):
    by_iso = {c['iso3']: c['code'] for c in countries}
    tasks = {f'IMF:{key}': partial(imf_series, by_iso, key, spec[0], since) for key, spec in IMF.items()}
    tasks.update(BIS=inflation_bis, Eurostat=eurostat)
    tasks.update(fred_tasks())
    for freq in ['M', 'Q']:
        keys = [key for key, spec in OECD.items() if spec[0].startswith(freq)]
        for n in range(0, len(keys), 5):
            # OECD calls the EU aggregate EU, separate from the euro area (EA).
            tasks[f'OECD:{freq}{n}'] = partial(oecd_series, {**by_iso, 'EU': 'EU'}, keys[n:n+5], since)
    return collect(tasks, workers=4)

def short_term(sources):
    """Yield complete candidates. Never join periods from different providers."""
    def offer(key, label, source, url, unit, rows, frequency='Monthly', decimals=2):
        meta = dict(label=label, source=source, sourceUrl=url, frequency=frequency, unit=unit, decimals=decimals)
        for code, points in rows.items():
            yield key, code, meta, points

    for provider, specs in [('IMF', IMF), ('OECD', OECD)]:
        inputs = {}
        for name, rows in sources.items():
            if name.startswith(provider + ':'):
                if provider == 'OECD':
                    inputs.update(rows)
                else:
                    inputs[name.split(':')[1]] = rows
        for key, (path, title, _, unit) in specs.items():
            if key not in inputs:
                continue
            url = IMF_URL + path if provider == 'IMF' else KEI + '.' + path + '?format=csvfile'
            freq = 'Quarterly' if path.startswith('Q.') else 'Monthly'
            yield from offer(key, title, provider, url, unit, inputs[key], freq, 3 if unit == 'B USD' else 2)
        exports, imports = inputs.get('exports', {}), inputs.get('imports', {})
        for code in exports.keys() & imports.keys():
            ex, im = exports[code], imports[code]
            values = {p: ex[p] - im[p] for p in ex.keys() & im.keys()}
            basis = 'SA' if provider == 'OECD' else 'FOB − CIF'
            url = (KEI + '.M.EX+IM.USD._T.Y._Z?format=csvfile' if provider == 'OECD'
                   else 'https://data.imf.org/en/datasets/IMF.STA:ITG')
            yield from offer('balance_trade', f'Merchandise Trade Balance ({basis})', provider,
                             url, 'B USD', {code: values}, decimals=3)
    yield from offer('inflation', 'CPI Inflation (YoY)', 'BIS', 'https://data.bis.org/topics/CPI',
                     '%', sources.get('BIS', {}))
    yield from offer('hicp', 'Harmonised Inflation (YoY)', 'Eurostat', HICP,
                     '%', sources.get('Eurostat', {}))
    if 'EU' in sources.get('Eurostat', {}):
        yield from offer('inflation', 'EU Harmonised Inflation (YoY)', 'Eurostat', HICP,
                         '%', {'EU': sources['Eurostat']['EU']})
    for key, (code, title, _, unit, agency, method) in FRED.items():
        freq = 'Weekly' if method == 'weekly' else 'Monthly'
        data = sources.get('FRED:' + code, {})
        raw = {d.isoformat() if freq == 'Weekly' else d.strftime('%Y-%m'): v for d, v in data.items()}
        yield from offer(key, title, agency + ' via FRED', 'https://fred.stlouisfed.org/series/' + code,
                         unit, {'US': transform(raw, method)}, freq, 2 if unit == '%' else 1)
