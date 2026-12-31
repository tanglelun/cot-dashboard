import pandas as pd
import os
import json
from html import escape
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

df = pd.read_csv(BASE_DIR / 'cot_noncommercial_history.csv')
if (BASE_DIR / 'price_history.csv').exists():
    df_prices = pd.read_csv(BASE_DIR / 'price_history.csv')
else:
    df_prices = pd.DataFrame(columns=['Date', 'Commodity', 'Price'])

categories = {
    'Softs': ['Coffee', 'Sugar', 'Cocoa', 'Cotton', 'Orange Juice'],
    'Grains': ['Corn', 'Soybeans', 'Soybean Meal', 'Soybean Oil', 'Wheat',
               'Hard Red Winter Wheat', 'Spring Wheat Mpls', 'Rough Rice', 'Canola', 'Oats'],
    'Energies': ['Crude Oil', 'Natural Gas'],
    'Metals': ['Gold', 'Silver', 'Copper', 'Platinum', 'Palladium', 'Aluminum'],
    'Livestock': ['Live Cattle', 'Lean Hogs', 'Feeder Cattle'],
    'Currencies': ['Euro FX', 'British Pound', 'Japanese Yen', 'Swiss Franc', 
                 'Australian Dollar', 'Canadian Dollar', 'Mexican Peso', 'U.S. Dollar Index'],
    'Indices': ['S&P 500', 'S&P 500 Micro', 'Nasdaq 100', 'Dow Jones', 'Russell 2000'],
    'Treasuries': ['10-Year T-Note', '5-Year T-Note', '2-Year T-Note', '30-Year T-Bond']
}

code_map = {
    'Corn': 'ZC', 'Soybeans': 'ZS', 'Soybean Meal': 'ZM', 'Soybean Oil': 'ZL',
    'Wheat': 'ZW', 'Hard Red Winter Wheat': 'KE', 'Spring Wheat Mpls': 'MWE',
    'Rough Rice': 'ZR', 'Canola': 'RS', 'Oats': 'ZO',
    'Crude Oil': 'CL', 'Natural Gas': 'NG', 'Gold': 'GC', 'Silver': 'SI',
    'Copper': 'HG', 'Platinum': 'PL', 'Palladium': 'PA', 'Aluminum': 'ALI', 'Coffee': 'KC', 'Sugar': 'SB',
    'Cocoa': 'CC', 'Cotton': 'CT', 'Orange Juice': 'OJ', 'Live Cattle': 'LE', 
    'Lean Hogs': 'HE', 'Feeder Cattle': 'GF', 'Euro FX': 'EC', 'British Pound': 'BP',
    'Japanese Yen': 'JY', 'Swiss Franc': 'SF', 'Australian Dollar': 'AD', 
    'Canadian Dollar': 'CD', 'Mexican Peso': 'MP', 'U.S. Dollar Index': 'DX',
    'S&P 500': 'ES', 'S&P 500 Micro': 'MES', 'Nasdaq 100': 'NQ', 'Dow Jones': 'YM',
    'Russell 2000': 'RTY', '10-Year T-Note': 'TY', '5-Year T-Note': 'FV',
    '2-Year T-Note': 'TU', '30-Year T-Bond': 'US'
}

def get_commodity_data(comm):
    return df[df['Commodity'] == comm].sort_values(by='Date')

chart_items = [
    {"code": code_map[comm], "name": comm}
    for comms in categories.values()
    for comm in comms
    if comm in code_map and not get_commodity_data(comm).empty
]

os.makedirs('charts', exist_ok=True)

def get_futures_index_data(comm, chart_dates):
    price_data = df_prices[df_prices['Commodity'] == comm].copy()
    if price_data.empty:
        return [None] * len(chart_dates)

    price_data['Date'] = pd.to_datetime(price_data['Date'])
    price_data['Price'] = pd.to_numeric(price_data['Price'], errors='coerce')
    price_data = price_data.dropna(subset=['Date', 'Price']).sort_values('Date')
    if price_data.empty:
        return [None] * len(chart_dates)

    cot_dates = pd.DataFrame({'Date': pd.to_datetime(chart_dates)})
    aligned = pd.merge_asof(
        cot_dates.sort_values('Date'),
        price_data[['Date', 'Price']],
        on='Date',
        direction='backward',
        tolerance=pd.Timedelta(days=7),
    )

    first_price = aligned['Price'].dropna()
    if first_price.empty or first_price.iloc[0] == 0:
        return [None] * len(chart_dates)

    base_price = first_price.iloc[0]
    index_values = (aligned['Price'] / base_price * 100).round(2)
    values = [None if pd.isna(value) else float(value) for value in index_values]
    return clean_isolated_index_spikes(values)

def clean_isolated_index_spikes(values):
    cleaned = list(values)
    for idx in range(1, len(values) - 1):
        prev_value = values[idx - 1]
        value = values[idx]
        next_value = values[idx + 1]
        if prev_value is None or value is None or next_value is None:
            continue
        if prev_value <= 0 or value <= 0 or next_value <= 0:
            continue

        neighbor_gap = abs(next_value - prev_value) / max(min(prev_value, next_value), 1e-9)
        is_high_spike = value > max(prev_value, next_value) * 1.55
        is_low_spike = value < min(prev_value, next_value) * 0.45
        if neighbor_gap <= 0.35 and (is_high_spike or is_low_spike):
            cleaned[idx] = round((prev_value + next_value) / 2, 2)
    return cleaned

def build_commodity_sidebar(current_comm):
    groups = []
    for category, comms in categories.items():
        links = []
        for item in comms:
            code = code_map.get(item)
            if not code or get_commodity_data(item).empty:
                continue
            active = item == current_comm
            class_name = 'commodity-link active' if active else 'commodity-link'
            aria_current = ' aria-current="page"' if active else ''
            links.append(
                f'<a class="{class_name}" href="{code}.html"{aria_current}>'
                f'<span class="commodity-name">{escape(item)}</span>'
                f'<span class="commodity-code">{escape(code)}</span>'
                '</a>'
            )
        if links:
            groups.append(
                '<div class="commodity-group">'
                f'<div class="commodity-group-title">{escape(category)}</div>'
                f'{"".join(links)}'
                '</div>'
            )
    return ''.join(groups)

def write_chart_html(comm, code, chart_dates, net_values, filename):
    safe_title = escape(f"{comm} ({code})")
    sidebar_html = build_commodity_sidebar(comm)
    index_values = get_futures_index_data(comm, chart_dates)
    chart_points = []
    position_rows = get_commodity_data(comm).set_index("Date")
    for date, value, index_value in zip(chart_dates, net_values, index_values):
        try:
            numeric_value = int(value)
        except (TypeError, ValueError):
            continue
        chart_points.append({
            "date": str(date),
            "value": numeric_value,
            "index": index_value,
            "commercial": None if pd.isna(position_rows.loc[date].get("Comm Net")) else int(position_rows.loc[date]["Comm Net"]),
            "nonreportable": None if pd.isna(position_rows.loc[date].get("NonReport Net")) else int(position_rows.loc[date]["NonReport Net"]),
        })

    html = f'''---
---
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{safe_title}</title>
    <link rel="preload" href="../assets/fonts/Geist-500.ttf" as="font" type="font/ttf" crossorigin>
{{% include navigation-styles.html prefix="../" %}}
    <style>
        :root {{
            --tv-bg: #000;
            --tv-panel: #020607;
            --tv-panel-2: #090d12;
            --tv-border: #263746;
            --tv-border-soft: #111820;
            --tv-text: #d1d4dc;
            --tv-muted: #787b86;
            --tv-faint: #5d606b;
            --tv-blue: #2962ff;
            --tv-green: #00d109;
            --tv-red: #ff4d00;
            --tv-hover: #101820;
            --tv-accent: #00d109;
        }}
        * {{ box-sizing: border-box; }}
        html, body {{ height: 100%; }}
        body {{ margin: 0; background: var(--tv-bg); color: var(--tv-text); font-family: Geist, Arial, sans-serif; }}
        .site-nav {{ min-height: 64px; display: flex; align-items: center; gap: 28px; padding: 0 24px; background: #000; border-bottom: 1px solid #1b1f2a; position: relative; z-index: 30; }}
        .site-brand {{ display: inline-flex; align-items: center; gap: 10px; color: #fff; text-decoration: none; font-size: 25px; font-weight: 800; letter-spacing: 0; white-space: nowrap; }}
        .brand-mark {{ position: relative; width: 22px; height: 26px; display: inline-block; }}
        .brand-mark::before {{ content: ""; position: absolute; left: 7px; top: 1px; width: 10px; height: 24px; background: #fff; border-radius: 10px 10px 10px 1px; transform: skew(-18deg) rotate(22deg); transform-origin: center; }}
        .brand-mark::after {{ content: ""; position: absolute; left: 2px; bottom: 2px; width: 13px; height: 3px; background: #fff; border-radius: 999px; transform: rotate(-34deg); }}
        .nav-check {{ position: absolute; opacity: 0; pointer-events: none; }}
        .nav-toggle {{ display: none; width: 38px; height: 38px; border: 1px solid #2a2e39; border-radius: 999px; align-items: center; justify-content: center; flex-direction: column; gap: 4px; cursor: pointer; margin-left: auto; }}
        .nav-toggle span {{ width: 16px; height: 2px; background: #fff; border-radius: 999px; }}
        .nav-links {{ display: flex; align-items: center; gap: 28px; flex: 0 1 auto; }}
        .nav-link {{ position: relative; color: #f3f4f6; text-decoration: none; font-size: 15px; font-weight: 650; white-space: nowrap; }}
        .nav-link:hover {{ color: #b8ff00; }}
        .nav-link.active {{ color: #b8ff00; }}
        .nav-link.active::after {{ display: none; }}
        .nav-search {{ position: relative; flex: 0 1 360px; min-width: 220px; margin-left: auto; }}
        .nav-search input {{ width: 100%; height: 42px; border: 1px solid #2a2e39; border-radius: 999px; background: #090c12; color: #fff; padding: 0 16px 0 42px; font-size: 15px; font-weight: 650; outline: none; }}
        .nav-search input::placeholder {{ color: #787b86; }}
        .nav-search input:focus {{ border-color: #b8ff00; box-shadow: 0 0 0 1px rgba(184,255,0,.24); }}
        .nav-search-mark {{ position: absolute; left: 16px; top: 50%; width: 13px; height: 13px; border: 2px solid #b8ff00; border-radius: 50%; transform: translateY(-50%); pointer-events: none; }}
        .nav-search-mark::after {{ content: ""; position: absolute; width: 7px; height: 2px; background: #b8ff00; border-radius: 999px; right: -6px; bottom: -4px; transform: rotate(45deg); }}
        .page {{ max-width: 1960px; height: calc(100vh - 84px); margin: 10px auto 0; width: calc(100% - 20px); display: grid; grid-template-columns: clamp(360px, 22vw, 430px) minmax(0, 1fr); gap: 8px; }}
        .commodity-sidebar {{ min-height: 0; background: #020607; border: 1px solid #263746; border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }}
        .commodity-sidebar-head {{ min-height: 92px; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 0 24px; border-bottom: 1px solid #162330; }}
        .commodity-sidebar-title {{ color: #fff; font-size: 21px; font-weight: 900; letter-spacing: 0; }}
        .commodity-sidebar-count {{ color: #8b909c; font-size: 16px; font-weight: 850; }}
        .commodity-list {{ overflow: auto; padding: 28px 16px 18px; scrollbar-color: #3a5063 transparent; scrollbar-width: thin; }}
        .commodity-list::-webkit-scrollbar {{ width: 8px; height: 8px; }}
        .commodity-list::-webkit-scrollbar-track {{ background: transparent; }}
        .commodity-list::-webkit-scrollbar-thumb {{ background: #3a5063; border-radius: 999px; }}
        .commodity-list::-webkit-scrollbar-thumb:hover {{ background: #52687a; }}
        .commodity-group {{ padding: 0 0 28px; }}
        .commodity-group-title {{ color: #8b909c; font-size: 13px; font-weight: 900; letter-spacing: 0.1em; text-transform: uppercase; padding: 0 16px 10px; }}
        .commodity-link {{ display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 14px; min-height: 48px; padding: 0 16px; border-radius: 7px; color: #d7dae2; text-decoration: none; font-size: 14px; font-weight: 900; margin: 0 0 8px; }}
        .commodity-link:hover {{ background: #0d171f; color: #fff; }}
        .commodity-link.active {{ background: #162b0c; color: #9bff00; }}
        .commodity-name {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
        .commodity-code {{ color: #8b909c; font-size: 14px; font-weight: 900; }}
        .commodity-link.active .commodity-code {{ color: #9bff00; }}
        .chart-panel {{ min-width: 0; min-height: 0; display: flex; flex-direction: column; gap: 8px; position: relative; }}
        .toolbar {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; min-height: 58px; padding: 8px 12px; background: var(--tv-panel); border: 1px solid var(--tv-border); border-radius: 8px; }}
        .toolbar-main {{ min-width: 0; }}
        h1 {{ margin: 0; font-size: 20px; font-weight: 800; color: #fff; letter-spacing: 0; }}
        .legend-inline {{ display: flex; align-items: center; gap: 14px; margin-top: 4px; color: var(--tv-muted); font-size: 12px; }}
        .legend-item {{ display: inline-flex; align-items: center; gap: 6px; }}
        .legend-swatch {{ width: 18px; height: 3px; border-radius: 999px; display: inline-block; }}
        .legend-bar {{ background: var(--tv-green); }}
        .legend-line {{ background: #fff; }}
        .commodity-switcher {{ display: none; gap: 8px; }}
        .commodity-switcher button {{ min-height: 44px; flex: 1; padding: 8px 12px; border: 0; border-radius: 6px; background: rgba(255, 255, 255, 0.07); color: #fff; font: inherit; cursor: pointer; }}
        .commodity-switcher button:focus-visible {{ outline: 2px solid #fff; outline-offset: 2px; }}
        .commodity-switcher button:active {{ background: var(--tv-hover); }}
        .chart-wrap {{ position: relative; flex: 1; min-height: 420px; }}
        canvas {{ display: block; width: 100%; height: 100%; background: var(--tv-panel); border: 0; border-radius: 0; }}
        .tooltip {{ position: fixed; pointer-events: none; display: none; background: #181818; color: var(--tv-text); padding: 8px 10px; border-radius: 4px; border: 0; font-size: 12px; line-height: 1.35; box-shadow: 0 12px 30px rgba(0, 0, 0, 0.35); }}
        .value-pos {{ color: var(--tv-green); }}
        .value-neg {{ color: var(--tv-red); }}
        .dragging {{ cursor: grabbing; }}
        @media (max-width: 900px) {{
            .page {{ display: flex; flex-direction: column; }}
            .commodity-sidebar {{ display: none; }}
            .commodity-switcher {{ display: flex; }}
        }}
        @media (max-width: 640px) {{
            .site-nav {{ min-height: 58px; padding: 10px 14px; gap: 10px; flex-wrap: wrap; }}
            .site-brand {{ font-size: 21px; }}
            .brand-mark {{ width: 20px; height: 24px; }}
            .nav-toggle {{ display: flex; }}
            .nav-links, .nav-search {{ display: none; flex: 0 0 100%; width: 100%; }}
            .nav-check:checked ~ .nav-links {{ display: flex; }}
            .nav-check:checked ~ .nav-search {{ display: block; }}
            .nav-links {{ order: 3; flex-direction: column; align-items: stretch; gap: 4px; padding-top: 8px; }}
            .nav-link {{ height: 40px; display: flex; align-items: center; padding: 0 4px; font-size: 14px; }}
            .nav-link.active::after {{ display: none; }}
            .nav-search {{ order: 4; min-width: 0; margin-left: 0; padding-top: 8px; }}
            .nav-search input {{ height: 40px; font-size: 14px; }}
            .toolbar {{ align-items: stretch; flex-direction: column; gap: 8px; }}
            .page {{ height: calc(100dvh - 78px); width: 100%; }}
            .toolbar, .commodity-switcher {{ margin-inline: 10px; }}
            .chart-wrap {{ min-height: 360px; }}
        }}
    </style>
<link rel="stylesheet" href="../ui.css?v=mobile-range-2">
<script src="../ui.js?v=search-24" defer></script>
</head>
<body>
    {{% include navigation.html prefix="../" active="Commercial" %}}
    <main class="page">
        <aside class="commodity-sidebar" aria-label="Commodity charts">
            <div class="commodity-sidebar-head">
                <div class="commodity-sidebar-title">Commodities</div>
            </div>
            <nav class="commodity-list">
                {sidebar_html}
            </nav>
        </aside>
        <section class="chart-panel">
            <div class="toolbar">
                <div class="toolbar-main">
                    <h1>{safe_title}</h1>
                    <div class="legend-inline">
                        <span class="legend-item"><span class="legend-swatch legend-bar"></span>Non-Commercial Net</span>
                        <span class="legend-item"><span class="legend-swatch legend-line"></span>Futures Index (base=100)</span>
                    </div>
                </div>
            </div>
            <div class="chart-wrap">
                <canvas id="chart"></canvas>
                <div id="tooltip" class="tooltip"></div>
            </div>
            <section id="cotNetPanel" style="background:#000;padding:4px 0;min-width:0;flex-shrink:0" aria-label="CFTC Net positions by trader type">
                <div id="cotNetValues" style="display:flex;gap:14px;align-items:center;flex-wrap:wrap;font-size:13px;margin:0 16px;min-height:24px" title="CFTC Legacy Futures Only; Net positions=Long−Short; missing values left blank" aria-live="polite"></div>
                <canvas id="cotNetChart" style="display:block;width:100%;height:120px" aria-label="Net positions of commercial, non-commercial and non-reportable traders"></canvas>
            </section>
            <canvas id="rangeChart" style="display:block;width:100%;height:62px;flex-shrink:0;touch-action:none" aria-label="Adjust the date range for the price and net position charts"></canvas>
            <div id="cotCrosshair" style="display:none;position:absolute;width:0;border-left:1px dashed #888;pointer-events:none;z-index:5"></div>
            <script src="../cot-net-chart.js?v=english-1"></script>
            <script src="../cot-swipe.js?v=1" defer></script>
        </section>
    </main>
    <script>
        const points = {json.dumps(chart_points, ensure_ascii=True)};
        const currentCode = {json.dumps(code)};
        const chartItems = {json.dumps(chart_items, ensure_ascii=True)};
        const canvas = document.getElementById('chart');
        const tooltip = document.getElementById('tooltip');
        const ctx = canvas.getContext('2d');
        const rangeCanvas = document.getElementById('rangeChart');
        const rangeCtx = rangeCanvas.getContext('2d');
        const crosshair = document.getElementById('cotCrosshair');
        window.setCotHover = index => {{ state.hoverIndex = index; state.hoverY = null; tooltip.style.display = 'none'; draw(); }};
        function setupNavSearch() {{
            const form = document.querySelector('.nav-search');
            if (!form) return;
            const input = form.querySelector('input[name="q"]');
            const runSearch = async () => {{
                const query = (input.value || '').trim();
                if (!query) return;
                const root = form.dataset.root || '';
                let target = {{ symbol: query.toUpperCase(), name: query }};
                try {{
                    const response = await fetch(root + 'market_data/index.json', {{ cache: 'no-store' }});
                    if (response.ok) {{
                        const index = await response.json();
                        const groups = index.groups || {{}};
                        const rows = Object.keys(groups).length
                            ? Object.values(groups).flatMap(group => group.stocks || [])
                            : (index.stocks || []);
                        const normalized = query.toLowerCase();
                        const match = rows.find(row => String(row.symbol || '').toLowerCase() === normalized)
                            || rows.find(row => String(row.name || '').toLowerCase().includes(normalized));
                        if (match) target = {{ symbol: match.symbol, name: match.name || match.symbol }};
                    }}
                }} catch (error) {{}}
                const params = new URLSearchParams();
                params.set('symbol', target.symbol);
                params.set('name', target.name);
                window.location.href = root + 'stock_chart.html?' + params.toString();
            }};
            form.addEventListener('submit', event => {{
                event.preventDefault();
                runSearch();
            }});
            input.addEventListener('keydown', event => {{
                if (event.key !== 'Enter') return;
                event.preventDefault();
                runSearch();
            }});
        }}
        // Mobile starts with two calendar years; desktop keeps five.
        const rangeCutoff = new Date((points.at(-1)?.date || '1970-01-01') + 'T00:00:00Z');
        rangeCutoff.setUTCFullYear(rangeCutoff.getUTCFullYear() - (window.matchMedia('(max-width:900px)').matches ? 2 : 5));
        const cutoffDate = rangeCutoff.toISOString().slice(0, 10);
        const defaultStart = Math.max(0, points.findIndex(point => point.date >= cutoffDate));
        const state = {{
            hoverIndex: -1,
            start: defaultStart,
            end: Math.max(0, points.length - 1),
            dragMode: null,
            dragStartX: 0,
            dragStartRange: null
        }};

        const formatNumber = value => value.toLocaleString('en-US');
        const getColor = value => value >= 0 ? '#00d109' : '#ff4d00';
        const clamp = (value, min, max) => Math.max(min, Math.min(max, value));
        const minWindow = Math.min(4, points.length);
        let layout = null;

        function commodityIndex() {{
            return chartItems.findIndex(item => item.code === currentCode);
        }}

        function switchCommodity(offset) {{
            if (!chartItems.length) return;
            const current = commodityIndex();
            const base = current < 0 ? 0 : current;
            const next = (base + offset + chartItems.length) % chartItems.length;
            window.location.href = `${{chartItems[next].code}}.html`;
        }}

        function setupCommoditySwitching() {{
            window.addEventListener('keydown', event => {{
                if (event.target.closest('input, textarea, select, [contenteditable="true"]')) return;
                if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
                const direction = ({{ ArrowLeft:-1, ArrowUp:-1, ArrowRight:1, ArrowDown:1 }})[event.key];
                if (!direction) return;
                event.preventDefault();
                switchCommodity(direction);
            }});
        }}

        function setRange(start, end) {{
            if (!points.length) return;
            let nextStart = clamp(Math.round(start), 0, points.length - 1);
            let nextEnd = clamp(Math.round(end), 0, points.length - 1);
            if (nextEnd < nextStart) [nextStart, nextEnd] = [nextEnd, nextStart];
            if (nextEnd - nextStart + 1 < minWindow) {{
                if (state.dragMode === 'start') {{
                    nextStart = Math.max(0, nextEnd - minWindow + 1);
                }} else {{
                    nextEnd = Math.min(points.length - 1, nextStart + minWindow - 1);
                }}
            }}
            state.start = nextStart;
            state.end = nextEnd;
            state.hoverIndex = -1;
            draw();
        }}

        function resizeCanvas() {{
            const ratio = window.devicePixelRatio || 1;
            const rect = canvas.getBoundingClientRect();
            canvas.width = Math.max(1, Math.round(rect.width * ratio));
            canvas.height = Math.max(1, Math.round(rect.height * ratio));
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
            draw();
        }}

        function draw() {{
            const width = canvas.clientWidth;
            const height = canvas.clientHeight;
            ctx.clearRect(0, 0, width, height);

            if (!points.length) {{
                ctx.fillStyle = '#787b86';
                ctx.font = '14px Geist, Arial, sans-serif';
                ctx.fillText('No chart data available', 28, 38);
                return;
            }}

            const hasIndex = points.some(point => point.index !== null);
            const compact = width <= 640;
            const pad = {{ left: compact ? 64 : 76, right: hasIndex ? (compact ? 48 : 76) : 24, top: 28, bottom: 58 }};
            const plotW = width - pad.left - pad.right;
            const plotH = height - pad.top - pad.bottom;
            const slider = {{
                left: pad.left,
                right: width - pad.right,
                top: compact ? 6 : 8,
                height: compact ? 26 : 34,
                bottom: compact ? 32 : 42
            }};
            layout = {{ pad, plotW, plotH, slider }};

            const visiblePoints = points.slice(state.start, state.end + 1);
            const values = visiblePoints.map(point => point.value);
            const indexValues = visiblePoints.map(point => point.index).filter(value => value !== null);
            const maxAbs = Math.max(1, ...values.map(value => Math.abs(value)));
            const minValue = Math.min(...values, 0);
            const maxValue = Math.max(...values, 0);
            const yMin = Math.min(minValue, -maxAbs * 0.08);
            const yMax = Math.max(maxValue, maxAbs * 0.08);
            const yRange = yMax - yMin || 1;
            const yFor = value => pad.top + (yMax - value) / yRange * plotH;
            const zeroY = yFor(0);
            const indexMin = indexValues.length ? Math.min(...indexValues) : null;
            const indexMax = indexValues.length ? Math.max(...indexValues) : null;
            const indexPadding = indexValues.length ? Math.max(2, (indexMax - indexMin) * 0.12) : 0;
            const indexYMin = indexValues.length ? indexMin - indexPadding : 0;
            const indexYMax = indexValues.length ? indexMax + indexPadding : 1;
            const indexRange = indexYMax - indexYMin || 1;
            const indexYFor = value => pad.top + (indexYMax - value) / indexRange * plotH;
            const visibleCount = visiblePoints.length;
            const step = plotW / visibleCount;
            const barW = Math.max(2, Math.min(22, step * 0.72));

            ctx.fillStyle = getComputedStyle(document.body).getPropertyValue('--cot-surface').trim() || '#020607';
            ctx.fillRect(0, 0, width, height);

            ctx.strokeStyle = '#2a2e39';
            ctx.lineWidth = 1;
            ctx.fillStyle = '#787b86';
            ctx.font = '12px Geist, Arial, sans-serif';
            ctx.textAlign = 'right';
            ctx.textBaseline = 'middle';
            for (let tick = 0; tick <= 4; tick++) {{
                const value = yMin + (yRange * tick / 4);
                const y = yFor(value);
                ctx.beginPath();
                ctx.moveTo(pad.left, y);
                ctx.lineTo(width - pad.right, y);
                ctx.stroke();
                ctx.fillText(formatNumber(Math.round(value)), pad.left - 10, y);
            }}

            if (indexValues.length) {{
                ctx.fillStyle = '#fff';
                ctx.textAlign = 'left';
                ctx.textBaseline = 'middle';
                for (let tick = 0; tick <= 4; tick++) {{
                    const value = indexYMin + (indexRange * tick / 4);
                    const y = indexYFor(value);
                    ctx.fillText(value.toFixed(1), width - pad.right + 10, y);
                }}
                ctx.fillText('Index', width - pad.right + 10, pad.top - 10);
            }}

            ctx.strokeStyle = '#5d606b';
            ctx.beginPath();
            ctx.moveTo(pad.left, zeroY);
            ctx.lineTo(width - pad.right, zeroY);
            ctx.stroke();

            visiblePoints.forEach((point, index) => {{
                const x = pad.left + index * step + step / 2;
                const y = yFor(point.value);
                const barTop = Math.min(y, zeroY);
                const barH = Math.max(1, Math.abs(zeroY - y));
                ctx.fillStyle = getColor(point.value);
                ctx.globalAlpha = index === state.hoverIndex ? 1 : 0.86;
                ctx.fillRect(x - barW / 2, barTop, barW, barH);
            }});
            ctx.globalAlpha = 1;

            const linePoints = visiblePoints
                .map((point, index) => ({{
                    x: pad.left + index * step + step / 2,
                    y: point.index === null ? null : indexYFor(point.index),
                    value: point.index
                }}))
                .filter(point => point.y !== null);
            if (linePoints.length > 1) {{
                ctx.strokeStyle = '#fff';
                ctx.lineWidth = 2.5;
                ctx.beginPath();
                linePoints.forEach((point, index) => {{
                    if (index === 0) ctx.moveTo(point.x, point.y);
                    else ctx.lineTo(point.x, point.y);
                }});
                ctx.stroke();

                if (state.hoverIndex >= 0) {{
                    const point = visiblePoints[state.hoverIndex];
                    if (point.index !== null) {{
                        const x = pad.left + state.hoverIndex * step + step / 2;
                        const y = indexYFor(point.index);
                        ctx.fillStyle = '#131722';
                        ctx.strokeStyle = '#fff';
                        ctx.lineWidth = 2;
                        ctx.beginPath();
                        ctx.arc(x, y, 4, 0, Math.PI * 2);
                        ctx.fill();
                        ctx.stroke();
                    }}
                }}
            }}

            ctx.fillStyle = '#787b86';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'top';
            const labelEvery = Math.max(1, Math.ceil(visibleCount / Math.max(4, Math.floor(plotW / 82))));
            visiblePoints.forEach((point, index) => {{
                if (index % labelEvery !== 0 && index !== visiblePoints.length - 1) return;
                const x = pad.left + index * step + step / 2;
                ctx.save();
                ctx.translate(x, height - pad.bottom + 26);
                ctx.rotate(-Math.PI / 4);
                ctx.fillText(point.date.slice(5), 0, 0);
                ctx.restore();
            }});

            if (state.hoverIndex >= 0) {{
                const x = pad.left + state.hoverIndex * step + step / 2;
                ctx.strokeStyle = '#888';
                ctx.globalAlpha = 1;
                ctx.lineWidth = 1;
                ctx.setLineDash([3, 3]);
                ctx.beginPath();
                if (Number.isFinite(state.hoverY)) {{
                    ctx.moveTo(pad.left, state.hoverY);
                    ctx.lineTo(width - pad.right, state.hoverY);
                }}
                ctx.stroke();
                ctx.setLineDash([]);
                ctx.globalAlpha = 1;
            }}

            window.drawCotNet?.(visiblePoints, state.hoverIndex, pad);
            const ratio = window.devicePixelRatio || 1;
            rangeCanvas.width = Math.round(rangeCanvas.clientWidth * ratio);
            rangeCanvas.height = Math.round(rangeCanvas.clientHeight * ratio);
            rangeCtx.setTransform(ratio, 0, 0, ratio, 0, 0);
            drawSlider(slider, rangeCtx);
            const mainRect = canvas.getBoundingClientRect();
            const panelRect = crosshair.parentElement.getBoundingClientRect();
            const subRect = document.getElementById('cotNetChart').getBoundingClientRect();
            crosshair.style.display = state.hoverIndex >= 0 ? 'block' : 'none';
            crosshair.style.left = `${{mainRect.left - panelRect.left + pad.left + (state.hoverIndex + .5) * step}}px`;
            crosshair.style.top = `${{mainRect.top - panelRect.top + pad.top}}px`;
            crosshair.style.height = `${{subRect.bottom - mainRect.top - pad.top - 32}}px`;
        }}

        function drawSlider(slider, ctx) {{
            const trackW = slider.right - slider.left;
            const yMid = slider.top + slider.height / 2;
            const allValues = points.map(point => point.value);
            const maxAbs = Math.max(1, ...allValues.map(value => Math.abs(value)));
            const miniH = 24;
            const miniTop = slider.top + 5;
            const miniZero = miniTop + miniH / 2;
            const miniStep = trackW / points.length;
            const miniBarW = Math.max(1, miniStep * 0.72);
            const xForIndex = index => slider.left + index / Math.max(1, points.length - 1) * trackW;
            const startX = xForIndex(state.start);
            const endX = xForIndex(state.end);

            ctx.fillStyle = '#0f131d';
            ctx.fillRect(slider.left, slider.top, trackW, slider.height);
            ctx.strokeStyle = '#2a2e39';
            ctx.strokeRect(slider.left, slider.top, trackW, slider.height);

            points.forEach((point, index) => {{
                const x = slider.left + index * miniStep + miniStep / 2;
                const barH = Math.max(1, Math.abs(point.value) / maxAbs * miniH / 2);
                ctx.fillStyle = getColor(point.value);
                ctx.globalAlpha = 0.34;
                if (point.value >= 0) {{
                    ctx.fillRect(x - miniBarW / 2, miniZero - barH, miniBarW, barH);
                }} else {{
                    ctx.fillRect(x - miniBarW / 2, miniZero, miniBarW, barH);
                }}
            }});
            ctx.globalAlpha = 1;

            ctx.fillStyle = 'rgba(11, 15, 25, 0.58)';
            ctx.fillRect(slider.left, slider.top, Math.max(0, startX - slider.left), slider.height);
            ctx.fillRect(endX, slider.top, Math.max(0, slider.right - endX), slider.height);

            ctx.fillStyle = 'rgba(41, 98, 255, 0.18)';
            ctx.fillRect(startX, slider.top, Math.max(2, endX - startX), slider.height);
            ctx.strokeStyle = '#2962ff';
            ctx.lineWidth = 2;
            ctx.strokeRect(startX, slider.top, Math.max(2, endX - startX), slider.height);

            [startX, endX].forEach(x => {{
                ctx.fillStyle = '#131722';
                ctx.strokeStyle = '#2962ff';
                ctx.lineWidth = 2;
                ctx.beginPath();
                ctx.roundRect(x - 6, slider.top - 4, 12, slider.height + 8, 5);
                ctx.fill();
                ctx.stroke();
                ctx.strokeStyle = '#787b86';
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(x - 2, yMid - 7);
                ctx.lineTo(x - 2, yMid + 7);
                ctx.moveTo(x + 2, yMid - 7);
                ctx.lineTo(x + 2, yMid + 7);
                ctx.stroke();
            }});

            ctx.fillStyle = '#787b86';
            ctx.font = '12px Geist, Arial, sans-serif';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'top';
            ctx.fillText(points[state.start].date, slider.left, slider.bottom + 8);
            ctx.textAlign = 'right';
            ctx.fillText(points[state.end].date, slider.right, slider.bottom + 8);
        }}

        function updateHover(event) {{
            if (state.dragMode || plotDrag) return;
            const rect = canvas.getBoundingClientRect();
            const width = canvas.clientWidth;
            if (!layout) return;
            const {{ pad, plotW, slider }} = layout;
            const x = event.clientX - rect.left;
            const y = event.clientY - rect.top;
            const visibleCount = state.end - state.start + 1;
            const step = plotW / visibleCount;
            const index = Math.round((x - pad.left - step / 2) / step);

            if (y < pad.top || y >= canvas.clientHeight - pad.bottom || index < 0 || index >= visibleCount) {{
                state.hoverIndex = -1;
                tooltip.style.display = 'none';
                draw();
                return;
            }}

            state.hoverIndex = index;
            state.hoverY = y;
            const point = points[state.start + index];
            const indexLine = point.index === null ? '' : `<br><span style="color:#fff">Futures Index: ${{point.index.toFixed(2)}}</span>`;
            tooltip.innerHTML = `<strong>${{point.date}}</strong><br><span class="${{point.value >= 0 ? 'value-pos' : 'value-neg'}}">Net: ${{formatNumber(point.value)}}</span>${{indexLine}}`;
            tooltip.style.display = 'block';
            tooltip.style.left = `${{Math.min(event.clientX + 12, window.innerWidth - tooltip.offsetWidth - 12)}}px`;
            tooltip.style.top = `${{Math.min(event.clientY + 12, window.innerHeight - tooltip.offsetHeight - 12)}}px`;
            draw();
        }}

        function getSliderHit(x, y) {{
            if (!layout || !points.length) return null;
            const {{ slider }} = layout;
            if (y < slider.top - 12 || y > slider.bottom + 12 || x < slider.left - 12 || x > slider.right + 12) return null;
            const trackW = slider.right - slider.left;
            const xForIndex = index => slider.left + index / Math.max(1, points.length - 1) * trackW;
            const startX = xForIndex(state.start);
            const endX = xForIndex(state.end);
            if (Math.abs(x - startX) <= 12) return 'start';
            if (Math.abs(x - endX) <= 12) return 'end';
            if (x > startX && x < endX) return 'window';
            return null;
        }}

        function pointerToIndex(x) {{
            const {{ slider }} = layout;
            const pct = clamp((x - slider.left) / (slider.right - slider.left), 0, 1);
            return Math.round(pct * (points.length - 1));
        }}

        function startDrag(event) {{
            const rect = rangeCanvas.getBoundingClientRect();
            const x = event.clientX - rect.left;
            const y = event.clientY - rect.top;
            const hit = getSliderHit(x, y);
            if (!hit) return;
            state.dragMode = hit;
            state.dragStartX = x;
            state.dragStartRange = {{ start: state.start, end: state.end }};
            rangeCanvas.classList.add('dragging');
            rangeCanvas.setPointerCapture(event.pointerId);
            tooltip.style.display = 'none';
            event.preventDefault();
        }}

        function moveDrag(event) {{
            const rect = rangeCanvas.getBoundingClientRect();
            const x = event.clientX - rect.left;
            if (!state.dragMode) {{
                const y = event.clientY - rect.top;
                const hit = getSliderHit(x, y);
                rangeCanvas.style.cursor = hit === 'start' || hit === 'end' ? 'ew-resize' : hit === 'window' ? 'grab' : 'default';
                return;
            }}

            if (state.dragMode === 'start') {{
                setRange(pointerToIndex(x), state.end);
            }} else if (state.dragMode === 'end') {{
                setRange(state.start, pointerToIndex(x));
            }} else if (state.dragMode === 'window') {{
                const deltaIndex = pointerToIndex(x) - pointerToIndex(state.dragStartX);
                const width = state.dragStartRange.end - state.dragStartRange.start;
                let nextStart = clamp(state.dragStartRange.start + deltaIndex, 0, points.length - width - 1);
                setRange(nextStart, nextStart + width);
            }}
            event.preventDefault();
        }}

        function endDrag(event) {{
            if (!state.dragMode) return;
            state.dragMode = null;
            state.dragStartRange = null;
            rangeCanvas.classList.remove('dragging');
            rangeCanvas.releasePointerCapture(event.pointerId);
            event.preventDefault();
        }}

        let plotDrag = null;

        canvas.addEventListener('pointerdown', event => {{
            if (event.pointerType !== 'mouse' || event.button !== 0 || state.dragMode || !layout) return;
            const {{ pad, plotW, plotH }} = layout;
            const rect = canvas.getBoundingClientRect();
            const x = event.clientX - rect.left - pad.left;
            const y = event.clientY - rect.top - pad.top;
            const span = state.end - state.start;
            const maxStart = points.length - span - 1;
            if (maxStart <= 0 || plotW <= 0 || x < 0 || x > plotW || y < 0 || y > plotH) return;

            plotDrag = {{ pointerId: event.pointerId, x: event.clientX, start: state.start, span, maxStart, plotW }};
            canvas.setPointerCapture(event.pointerId);
            canvas.style.cursor = 'grabbing';
            state.hoverIndex = -1;
            tooltip.style.display = 'none';
            draw();
            event.preventDefault();
        }});

        canvas.addEventListener('pointermove', event => {{
            if (!plotDrag || event.pointerId !== plotDrag.pointerId) return;
            const steps = Math.round((plotDrag.x - event.clientX) * (plotDrag.span + 1) / plotDrag.plotW);
            const start = clamp(plotDrag.start + steps, 0, plotDrag.maxStart);
            if (start !== state.start) setRange(start, start + plotDrag.span);
        }});

        canvas.addEventListener('lostpointercapture', event => {{
            if (!plotDrag || event.pointerId !== plotDrag.pointerId) return;
            plotDrag = null;
            canvas.style.cursor = '';
        }});

        canvas.addEventListener('mousemove', updateHover);
        canvas.addEventListener('mouseleave', () => {{
            state.hoverIndex = -1;
            tooltip.style.display = 'none';
            draw();
        }});
        rangeCanvas.addEventListener('pointerdown', startDrag);
        rangeCanvas.addEventListener('pointermove', moveDrag);
        rangeCanvas.addEventListener('pointerup', endDrag);
        rangeCanvas.addEventListener('pointercancel', endDrag);
        window.addEventListener('resize', resizeCanvas);
        setupCommoditySwitching();
        setupNavSearch();
        resizeCanvas();
    </script>
</body>
</html>'''

    with open(BASE_DIR / filename, 'w', encoding='utf-8') as f:
        f.write(html)

for category, comms in categories.items():
    for comm in comms:
        cot_data = get_commodity_data(comm)
        if cot_data.empty:
            continue
        
        dates = cot_data['Date'].tolist()
        net_values = cot_data['NonComm Net'].tolist()

        filename = f"charts/{code_map.get(comm, comm)}.html"
        write_chart_html(comm, code_map.get(comm, ''), dates, net_values, filename)

print(f"Generated {len(os.listdir('charts'))} chart files")

# Keep the overview intentionally compact. Rendering ten years twice (Net and
# All) creates an 8+ MB document and tens of thousands of table cells, which is
# especially expensive for mobile Safari. Full history remains in each
# commodity's chart page.
OVERVIEW_REPORTS = 52
# Keep one earlier report to compare the oldest visible column, too.
report_dates = sorted(df['Date'].unique(), reverse=True)[:OVERVIEW_REPORTS + 1]
dates = report_dates[:OVERVIEW_REPORTS]
previous_dates = dict(zip(dates, report_dates[1:]))

def get_commodity(comm):
    return df[df['Commodity'] == comm]

def position_value(value):
    try:
        return f'{int(value):,}'
    except (ValueError, TypeError, OverflowError):
        return '-'

def position_change_html(current, previous, previous_date, *, latest_net=False):
    try:
        current, previous = int(current), int(previous)
    except (TypeError, ValueError, OverflowError):
        return ''
    if previous == 0:
        return ''

    # A shrinking net short is an increase in the signed position.
    change = (current - previous) / abs(previous) * 100
    label = f'{change:+.2f}%' if change else '0.00%'
    direction = ''
    if change:
        direction = ' data-direction="up"' if change > 0 else ' data-direction="down"'
    if not latest_net:
        return f'<small title="vs {previous_date}"{direction}>{label}</small>'
    return (f'<small class="net-change" title="Net change vs {previous_date} '
            f'as a percentage of the prior position’s absolute value"{direction}>{label}</small>')

html_rows_net = ''
html_rows_all = ''

for category, comms in categories.items():
    html_rows_net += f'<tr class="group-head"><th>{category}</th>'
    for d in dates:
        html_rows_net += f'<th>{d[5:]}</th>'
    html_rows_net += '</tr>\n'
    
    html_rows_all += f'<tr class="group-head"><th>{category}</th>'
    for d in dates:
        html_rows_all += f'<th colspan="3">{d[5:]}</th>'
    html_rows_all += '</tr>\n'
    html_rows_all += '<tr><th></th>'
    for d in dates:
        html_rows_all += '<th>L</th><th>S</th><th>N</th>'
    html_rows_all += '</tr>\n'
    
    for comm in comms:
        code = code_map.get(comm, '')
        data = get_commodity(comm).set_index('Date')
        chart_href = f'charts/{code}.html'
        comm_link = f'<a href="{chart_href}">{comm} ({code})</a>'
        
        html_rows_net += f'<tr><td class="comm">{comm_link}</td>'
        html_rows_all += f'<tr><td class="comm">{comm_link}</td>'
        
        for d in dates:
            net_change = long_change = short_change = ''
            if d in data.index:
                row = data.loc[d]
                net = row['NonComm Net']
                long_val = row['NonComm Long']
                short_val = row['NonComm Short']
                previous_date = previous_dates.get(d)
                if previous_date in data.index:
                    prior = data.loc[previous_date]
                    net_change = position_change_html(net, prior['NonComm Net'], previous_date, latest_net=d == dates[0])
                    long_change = position_change_html(long_val, prior['NonComm Long'], previous_date)
                    short_change = position_change_html(short_val, prior['NonComm Short'], previous_date)
                
                try:
                    net_num = int(net)
                    if net_num > 0:
                        cls = 'pos'
                        val = f'+{net:,}'
                    elif net_num < 0:
                        cls = 'neg'
                        val = f'{net:,}'
                    else:
                        cls = 'neu'
                        val = '0'
                except:
                    cls = 'neu'
                    val = '-'
            else:
                cls = 'neu'
                val = '-'
                long_val = short_val = '-'
            
            net_cell = f'<td class="{cls}">{val}{net_change}</td>'
            html_rows_net += net_cell
            html_rows_all += f'<td class="pos">{position_value(long_val)}{long_change}</td>'
            html_rows_all += f'<td class="neg">{position_value(short_val)}{short_change}</td>'
            html_rows_all += net_cell
        
        html_rows_net += '</tr>\n'
        html_rows_all += '</tr>\n'

html = f'''---
---
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>CFTC Non-Commercial Positions</title>
    <link rel="preload" href="assets/fonts/Geist-500.ttf" as="font" type="font/ttf" crossorigin>
{{% include navigation-styles.html %}}
    <style>
        :root {{
            --tv-bg: #000;
            --tv-panel: #050709;
            --tv-panel-2: #090d12;
            --tv-border: #202932;
            --tv-border-soft: #111820;
            --tv-text: #d1d4dc;
            --tv-muted: #787b86;
            --tv-faint: #5d606b;
            --tv-blue: #2962ff;
            --tv-green: #00d109;
            --tv-red: #ff4d00;
            --tv-hover: #101820;
            --tv-accent: #00d109;
        }}
        * {{ box-sizing: border-box; }}
        html, body {{ max-width: 100%; overflow-x: hidden; }}
        body {{ font-family: Geist, Arial, sans-serif; background: var(--tv-bg); color: var(--tv-text); padding: 0; margin: 0; }}
        .site-nav {{ min-height: 64px; display: flex; align-items: center; gap: 28px; padding: 0 24px; background: #000; border-bottom: 1px solid #1b1f2a; position: relative; z-index: 30; }}
        .site-brand {{ display: inline-flex; align-items: center; gap: 10px; color: #fff; text-decoration: none; font-size: 25px; font-weight: 800; letter-spacing: 0; white-space: nowrap; }}
        .brand-mark {{ position: relative; width: 22px; height: 26px; display: inline-block; }}
        .brand-mark::before {{ content: ""; position: absolute; left: 7px; top: 1px; width: 10px; height: 24px; background: #fff; border-radius: 10px 10px 10px 1px; transform: skew(-18deg) rotate(22deg); transform-origin: center; }}
        .brand-mark::after {{ content: ""; position: absolute; left: 2px; bottom: 2px; width: 13px; height: 3px; background: #fff; border-radius: 999px; transform: rotate(-34deg); }}
        .nav-check {{ position: absolute; opacity: 0; pointer-events: none; }}
        .nav-toggle {{ display: none; width: 38px; height: 38px; border: 1px solid #2a2e39; border-radius: 999px; align-items: center; justify-content: center; flex-direction: column; gap: 4px; cursor: pointer; margin-left: auto; }}
        .nav-toggle span {{ width: 16px; height: 2px; background: #fff; border-radius: 999px; }}
        .nav-links {{ display: flex; align-items: center; gap: 28px; flex: 0 1 auto; }}
        .nav-link {{ position: relative; color: #f3f4f6; text-decoration: none; font-size: 15px; font-weight: 650; white-space: nowrap; }}
        .nav-link:hover {{ color: #b8ff00; }}
        .nav-link.active {{ color: #b8ff00; }}
        .nav-link.active::after {{ display: none; }}
        .nav-search {{ position: relative; flex: 0 1 360px; min-width: 220px; margin-left: auto; }}
        .nav-search input {{ width: 100%; height: 42px; border: 1px solid #2a2e39; border-radius: 999px; background: #090c12; color: #fff; padding: 0 16px 0 42px; font-size: 15px; font-weight: 650; outline: none; }}
        .nav-search input::placeholder {{ color: #787b86; }}
        .nav-search input:focus {{ border-color: #b8ff00; box-shadow: 0 0 0 1px rgba(184,255,0,.24); }}
        .nav-search-mark {{ position: absolute; left: 16px; top: 50%; width: 13px; height: 13px; border: 2px solid #b8ff00; border-radius: 50%; transform: translateY(-50%); pointer-events: none; }}
        .nav-search-mark::after {{ content: ""; position: absolute; width: 7px; height: 2px; background: #b8ff00; border-radius: 999px; right: -6px; bottom: -4px; transform: rotate(45deg); }}
        .container {{ width: 100%; max-width: 100%; margin: 0; background: #000; border: none; border-radius: 0; padding: 10px clamp(10px,1vw,24px); overflow: hidden; }}
        .page-head {{ position: relative; z-index: 2; background: #000; display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 24px; }}
        .overview-controls {{ margin-left: auto; display: flex; align-items: center; gap: 20px; flex-wrap: wrap; }}
        .change-toggle {{ display: flex; align-items: center; gap: 10px; min-height: 44px; font-size: 14px; cursor: pointer; }}
        #show-changes {{ appearance: none; width: 36px; height: 20px; flex: none; margin: 0; padding: 3px; border: 0; border-radius: 12px; background: #414146; cursor: pointer; }}
        #show-changes::before {{ content: ""; display: block; width: 14px; height: 14px; border-radius: 50%; background: #f5f5f5; }}
        #show-changes:checked {{ background: var(--tv-accent); }}
        #show-changes:checked::before {{ transform: translateX(16px); background: #111; }}
        #show-changes:focus-visible {{ outline: 2px solid #f5f5f5; outline-offset: 3px; }}
        .page-head .tabs {{ margin: 0 0 0 auto !important; width: auto; flex: 0 0 auto; }}
        h1 {{ color: #fff; margin: 0 0 4px 0; font-size: 22px; font-weight: 800; letter-spacing: 0; }}
        .subtitle {{ color: var(--tv-muted); margin-bottom: 12px; font-size: 13px; }}
        
        .tabs {{ display: flex; gap: 4px; margin-bottom: 10px; border: 1px solid var(--tv-border); background: var(--tv-panel-2); border-radius: 6px; padding: 5px; width: fit-content; }}
        .tab {{ height: 30px; padding: 0 14px; cursor: pointer; background: transparent; border: none; border-radius: 4px; color: var(--tv-muted); font-size: 13px; font-weight: 700; transition: 0.15s; }}
        .tab:hover {{ color: var(--tv-text); background: var(--tv-hover); }}
        .tab.active {{ color: #001b03; background: var(--tv-accent); }}
        
        .tab-content {{ display: none; }}
        .tab-content.active {{ display: block; }}
        
        .table-scroll {{ width: 100%; max-width: 100%; overflow-x: auto; overflow-y: visible; overscroll-behavior-x: contain; border: 1px solid var(--tv-border); background: #000; }}
        table {{ width: max-content; min-width: 100%; border: 0; border-collapse: separate; border-spacing: 0; border-radius: 0; font-size: 12px; background: #000; }}
        th {{ background: var(--tv-panel-2); color: var(--tv-muted); padding: 6px; text-align: center; font-weight: 800; position: sticky; top: 0; border-bottom: 1px solid var(--tv-border); }}
        .group-head th {{ height: 40px; padding-top: 10px; padding-bottom: 10px; vertical-align: middle; }}
        th:first-child {{ text-align: left; position: sticky; left: 0; min-width: 150px; max-width: 210px; background: var(--tv-panel-2); z-index: 10; white-space: normal; }}
        td {{ padding: 6px; text-align: center; border-top: 1px solid var(--tv-border-soft); font-family: Geist, Arial, sans-serif; font-size: 11px; }}
        td:first-child {{ text-align: left; position: sticky; left: 0; min-width: 150px; max-width: 210px; background: #000; font-weight: 800; z-index: 5; white-space: normal; }}
        tr.category {{ background: rgba(255,255,255,.10) !important; }}
        tr.category th {{ background: rgba(255,255,255,.10); color: #fff; text-align: left; padding: 9px 10px; font-size: 13px; min-width: auto; max-width: none; }}
        .comm, .comm a {{ color: var(--tv-text) !important; font-weight: 800; }}
        .comm a {{ text-decoration: none; }}
        .comm a:hover {{ color: #fff; text-decoration: underline; }}
        .pos, .legend .pos {{ color: var(--tv-green) !important; }}
        .neg, .legend .neg {{ color: var(--tv-red) !important; }}
        .neu {{ color: var(--tv-faint); }}
        td:has(.net-change), .page-head:has(#show-changes:checked) ~ .tab-content td:has(small) {{ text-align: right; white-space: nowrap; }}
        td small {{ display: none; min-width: 8ch; margin-left: 8px; text-align: left; color: #9599a3; font-size: 11px; line-height: 14px; }}
        td small[data-direction="up"] {{ color: #73a987; }}
        td small[data-direction="down"] {{ color: #ce827f; }}
        td .net-change, .page-head:has(#show-changes:checked) ~ .tab-content td small {{ display: inline-block; }}
        tr:hover td {{ background: var(--tv-hover); }}
        tr:hover td:first-child {{ background: var(--tv-hover); }}
        .legend {{ margin-top: 12px; padding: 10px 12px; background: var(--tv-panel-2); border: 1px solid var(--tv-border); border-radius: 6px; color: var(--tv-muted); font-size: 12px; }}
        .legend span {{ margin-right: 18px; white-space: nowrap; }}
        .legend .pos, .legend .neg {{ font-weight: bold; }}
        @media (max-width: 768px) {{
            .site-nav {{ min-height: 58px; padding: 10px 14px; gap: 10px; flex-wrap: wrap; }}
            .site-brand {{ font-size: 21px; }}
            .brand-mark {{ width: 20px; height: 24px; }}
            .nav-toggle {{ display: flex; }}
            .nav-links, .nav-search {{ display: none; flex: 0 0 100%; width: 100%; }}
            .nav-check:checked ~ .nav-links {{ display: flex; }}
            .nav-check:checked ~ .nav-search {{ display: block; }}
            .nav-links {{ order: 3; flex-direction: column; align-items: stretch; gap: 4px; padding-top: 8px; }}
            .nav-link {{ height: 40px; display: flex; align-items: center; padding: 0 4px; font-size: 14px; }}
            .nav-link.active::after {{ display: none; }}
            .nav-search {{ order: 4; min-width: 0; margin-left: 0; padding-top: 8px; }}
            .nav-search input {{ height: 40px; font-size: 14px; }}
            .container {{ padding: 8px; max-width: 100%; overflow: hidden; }}
            .overview-controls {{ width: 100%; gap: 8px; }}
            h1 {{ font-size: 19px; }}
            .tabs {{ width: 100%; }}
            .tab {{ flex: 1; }}
            .table-scroll {{ width: 100%; max-width: 100%; overflow-x: auto; overflow-y: visible; border: 0; }}
            table {{ width: max-content; min-width: max-content; border: 0; border-collapse: separate; border-spacing: 0; }}
            th, td {{ border: 0; }}
            th:first-child, td:first-child {{ width: 132px; min-width: 132px; max-width: 132px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
            th:not(:first-child), td:not(:first-child) {{ width: 74px; min-width: 74px; max-width: 74px; white-space: nowrap; overflow: hidden; text-overflow: clip; }}
            table td:has(.net-change), .page-head:has(#show-changes:checked) ~ .tab-content td:has(small) {{ width: auto; max-width: none; padding-inline: 8px !important; }}
            tr.category th:first-child {{ width: auto; min-width: auto; max-width: none; white-space: normal; }}
        }}
        @media (max-width: 440px) {{
            /* Leave room for adjacent values when the comparison columns expand. */
            #all :is(th,td):first-child,
            .page-head:has(#show-changes:checked) ~ .tab-content :is(th,td):first-child {{
                width: 104px; min-width: 104px; max-width: 104px; padding-inline: 6px !important;
            }}
            #all :is(th,td):not(:first-child),
            .page-head:has(#show-changes:checked) ~ .tab-content :is(th,td):not(:first-child) {{
                width: auto; min-width: 60px; max-width: none; padding-inline: 4px !important; font-size: 13px !important;
            }}
            #all td small, .page-head:has(#show-changes:checked) ~ .tab-content td small {{ min-width: 7ch; }}
        }}
    </style>
<link rel="stylesheet" href="ui.css?v=mobile-range-2">
<script src="ui.js?v=search-24" defer></script>
</head>
<body>
    {{% include navigation.html active="Commercial" %}}
    <div class="container">
        <div class="page-head">
            <h1>CFTC Non-Commercial Positions</h1>
            <p class="subtitle">Legacy COT Report | Latest {OVERVIEW_REPORTS} Reports · Select a commodity for full history</p>
            
            <div class="overview-controls">
                <label class="change-toggle" title="Compare each value with the previous report">
                    Show all % changes
                    <input id="show-changes" type="checkbox" role="switch" aria-controls="net all">
                </label>
                <div class="tabs">
                    <button class="tab active" onclick="showTab('net')">Net</button>
                    <button class="tab" onclick="showTab('all')">All</button>
                </div>
            </div>
        </div>
        
        <div id="net" class="tab-content active">
            <div class="table-scroll">
            <table>
                <tbody>
{html_rows_net}                </tbody>
            </table>
            </div>
        </div>
        
        <div id="all" class="tab-content">
            <div class="table-scroll">
            <table>
                <tbody>
{html_rows_all}                </tbody>
            </table>
            </div>
        </div>
        
        <div class="legend">
            <span><span class="pos">+</span> Net Long</span>
            <span><span class="neg">-</span> Net Short</span>
            <span><span class="neu">-</span> No Data</span>
            <span>L = Long, S = Short, N = Net</span>
        </div>
    </div>
    
    <script>
        function setupNavSearch() {{
            const form = document.querySelector('.nav-search');
            if (!form) return;
            const input = form.querySelector('input[name="q"]');
            const runSearch = async () => {{
                const query = (input.value || '').trim();
                if (!query) return;
                const root = form.dataset.root || '';
                let target = {{ symbol: query.toUpperCase(), name: query }};
                try {{
                    const response = await fetch(root + 'market_data/index.json', {{ cache: 'no-store' }});
                    if (response.ok) {{
                        const index = await response.json();
                        const groups = index.groups || {{}};
                        const rows = Object.keys(groups).length
                            ? Object.values(groups).flatMap(group => group.stocks || [])
                            : (index.stocks || []);
                        const normalized = query.toLowerCase();
                        const match = rows.find(row => String(row.symbol || '').toLowerCase() === normalized)
                            || rows.find(row => String(row.name || '').toLowerCase().includes(normalized));
                        if (match) target = {{ symbol: match.symbol, name: match.name || match.symbol }};
                    }}
                }} catch (error) {{}}
                const params = new URLSearchParams();
                params.set('symbol', target.symbol);
                params.set('name', target.name);
                window.location.href = root + 'stock_chart.html?' + params.toString();
            }};
            form.addEventListener('submit', event => {{
                event.preventDefault();
                runSearch();
            }});
            input.addEventListener('keydown', event => {{
                if (event.key !== 'Enter') return;
                event.preventDefault();
                runSearch();
            }});
        }}
        function showTab(tabName) {{
            document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
            document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'));
            document.querySelectorAll('.tab')[tabName === 'net' ? 0 : 1].classList.add('active');
            document.getElementById(tabName).classList.add('active');
        }}
        setupNavSearch();
    </script>
</body>
</html>'''

with open(BASE_DIR / 'cot_noncommercial_history.html', 'w', encoding='utf-8') as f:
    f.write(html)

print("✓ Generated: cot_noncommercial_history.html with Net and All tabs")
