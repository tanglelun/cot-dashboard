(() => {
  'use strict';

  const byId = id => document.getElementById(id);
  const country = byId('country'), category = byId('category'), level = byId('impact');
  const zone = byId('zone'), search = byId('search'), start = byId('from'), end = byId('through');
  const buttons = [...document.querySelectorAll('.calendar-dates button')];
  const localZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const params = new URLSearchParams(location.search);
  const oneDay = 86400000;
  const importance = ['','Low','Medium','High'];
  let range = 'This Week', data;
  let filterKey = params.get('indicator'), widgetLoaded = false;
  let events = [], lastZone = '';

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function link(text, href) {
    const a = element('a', text);
    if (href?.startsWith('https://')) {
      a.href = href;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
    }
    return a;
  }

  function switchSource(market) {
    byId('officialPanel').hidden = market;
    byId('marketPanel').hidden = !market;
    for (const [name, active] of [['marketTab', market], ['officialTab', !market]]) {
      byId(name).classList.toggle('active', active);
      byId(name).setAttribute('aria-pressed', active);
    }
    if (market && !widgetLoaded) {
      const script = document.createElement('script');
      script.type = 'module';
      script.src = 'https://widgets.tradingview-widget.com/w/en/tv-economic-calendar.js';
      script.onerror = () => {
        byId('marketPanel').querySelector('.tradingview-calendar').textContent = 'Market calendar unavailable.';
      };
      document.body.append(script);
      widgetLoaded = true;
    }
  }
  byId('marketTab').onclick = () => switchSource(true);
  byId('officialTab').onclick = () => switchSource(false);

  const zones = Intl.supportedValuesOf?.('timeZone') || ['America/New_York','Europe/London','Europe/Paris','Asia/Shanghai','Asia/Tokyo','Australia/Sydney'];
  for (const name of new Set([localZone, 'UTC', ...zones])) {
    zone.add(new Option(name, name));
  }

  function calendarDay(stamp, formatter) {
    if (typeof stamp === 'string' && stamp.length === 10) return stamp;
    const parts = formatter.formatToParts(new Date(stamp));
    const part = kind => parts.find(p => p.type === kind).value;
    return part('year') + '-' + part('month') + '-' + part('day');
  }

  function dateRange(today) {
    const base = new Date(today + 'T00:00:00Z');
    const day = n => new Date(base.getTime() + n * oneDay).toISOString().slice(0, 10);
    const monday = -((base.getUTCDay() + 6) % 7);
    const month = (n, d) => new Date(Date.UTC(base.getUTCFullYear(), base.getUTCMonth()+n, d)).toISOString().slice(0, 10);
    switch (range) {
      case 'Recent': return [day(-6), today];
      case 'Today': return [today, today];
      case 'Tomorrow': return [day(1), day(1)];
      case 'This Week': return [day(monday), day(monday + 6)];
      case 'Next Week': return [day(monday + 7), day(monday + 13)];
      case 'This Month': return [month(0, 1), month(1, 0)];
      case 'Next Month': return [month(1, 1), month(2, 0)];
      default: return [start.value, end.value];
    }
  }

  function values(row) {
    const meta = row.observation;
    if (!meta) return row;
    const due = row.date.length === 10 ? row.date <= new Date().toISOString().slice(0,10) : Date.parse(row.date) <= Date.now();
    const fmt = n => Number.isFinite(n) ? n.toLocaleString('en-US', { maximumFractionDigits: meta.decimals }) +
      (meta.unit === '%' ? '%' : ' ' + meta.unit) : null;
    return {...row, meta, actual: due ? fmt(meta.actual) : null, previous: fmt(meta.previous),
      previousPeriod: meta.previousPeriod, revision: due ? fmt(meta.actualBeforeRevision) : null,
      priorRevision: fmt(meta.previousBeforeRevision)};
  }

  function displayRow(original) {
    const row = values(original);
    const tr = document.createElement('tr');
    const time = element('td', row.time || '—', 'when');
    time.append(element('small', importance[row.impact], 'impact-' + row.impact));
    const economy = element('td', data.countries[row.country] || row.country);
    const event = element('td', null, 'event');
    event.append(element('div', row.title, 'event-name'));
    event.append(element('small', row.category + (row.provisional ? ' · Provisional' : '')));
    if (row.meta) event.append(element('small', row.meta.label));
    if (row.summary || row.revisions) {
      const details = element('details');
      details.append(element('summary', 'Release details'), element('small', row.summary));
      for (const change of row.revisions || []) {
        details.append(element('small', 'Before ' + change.observedAt + ' · ' + change.actual + ' / ' + (change.previous || '—')));
      }
      event.append(details);
    }
    const period = element('td', row.period || '—', 'period');
    period.dataset.label = 'Reference period';
    const actual = element('td', row.actual || '—', 'num value');
    actual.dataset.label = 'Actual';
    const previous = element('td', row.previous || '—', 'num');
    previous.dataset.label = 'Previous';
    if (row.previous && row.previousPeriod) previous.append(element('small', row.previousPeriod));
    if (row.revised && row.previous && !row.priorRevision) previous.append(element('small', 'Revised'));
    for (const [cell, revision] of [[actual,row.revision], [previous,row.priorRevision]]) {
      if (revision && cell.firstChild.textContent !== '—') cell.append(element('small', 'Revised from ' + revision));
    }
    const src = data.sources[row.source];
    const source = element('td', null, 'calendar-source');
    source.append(link(row.source.replace(/Plus/, '+').replace(/ \d+$/, ''), row.url || src.url));
    if (src.cached) source.append(element('small','Cached'));
    if (row.periodSource) source.append(element('small','Period via IMF'));
    if (row.meta && (row.actual || row.previous)) {
      const owner = element('small');
      owner.append(link(row.meta.source, row.meta.sourceUrl));
      source.append(owner);
    }
    if (row.history) {
      const history = element('a','History');
      history.href = 'economy.html?' + new URLSearchParams({country:row.country, indicator:row.indicator});
      const wrap = element('small');
      wrap.append(history);
      source.append(wrap);
    }
    tr.append(time, economy, event, period, actual, previous, source);
    return tr;
  }

  function render() {
    if (!data) return;
    const timeZone = zone.value;
    const dayFormatter = new Intl.DateTimeFormat('en-CA', {timeZone, year:'numeric', month:'2-digit', day:'2-digit'});
    if (lastZone !== timeZone) {
      lastZone = timeZone;
      const clock = new Intl.DateTimeFormat('en-GB', {timeZone,hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
      events = data.events.map(row => ({...row, day:calendarDay(row.date, dayFormatter),
        time:row.date.length > 10 ? clock.format(new Date(row.date)) : ''}));
      events.sort((a,b) => a.day.localeCompare(b.day) || (a.time||'25').localeCompare(b.time||'25') ||
        b.impact-a.impact || a.country.localeCompare(b.country));
    }
    const today = calendarDay(Date.now(), dayFormatter);
    const [from, through] = dateRange(today);
    const custom = range === 'Custom';
    start.parentElement.hidden = end.parentElement.hidden = !custom;
    if (!custom) { start.value = from; end.value = through; }
    for (const button of buttons) {
      const active = range === button.textContent;
      button.classList.toggle('active', active);
      button.setAttribute('aria-pressed', active);
    }
    const needle = search.value.trim().toLowerCase();
    let rows = events.filter(row => row.day >= from && row.day <= through &&
      (!level.value || String(row.impact) === level.value) &&
      (!category.value || row.category === category.value) &&
      (!country.value || row.country === country.value) &&
      (!filterKey || filterKey === row.indicator) &&
      (!needle || [row.title,row.source,row.period,row.indicator,data.countries[row.country]].join(' ').toLowerCase().includes(needle)) &&
      (range !== 'Recent' || !row.time || Date.parse(row.date) <= Date.now()));
    if (range === 'Recent') rows.reverse();
    const summary = byId('summary');
    const info = filterKey ? ' · ' + filterKey.replaceAll('_', ' ') : '';
    summary.textContent = !from || !through || from > through ? 'Choose a valid date range.' :
      from + (through === from ? '' : ' – ' + through) + ' · ' + zone.value + info + ' · ' +
      (rows.length ? rows.length.toLocaleString('en-US') + ' releases' : 'No matching releases. Try a wider date range.');
    if (country.value && !events.some(row => row.country === country.value)) {
      summary.textContent = 'No published calendar is available for this economy. Choose another economy or reset the filters.';
    } else if (params.get('indicator') && !filterKey && country.value && country.value === params.get('country') && !needle) {
      summary.append(' · Showing all events for this economy.');
    }
    const fragment = document.createDocumentFragment();
    let day = '';
    for (const row of rows) {
      if (day !== row.day) {
        day = row.day;
        const tr = element('tr', '', 'day-row');
        const label = new Date(day + 'T00:00:00Z').toLocaleDateString('en-US', {weekday:'long', year:'numeric', month:'long', day:'numeric', timeZone:'UTC'});
        const th = element('th', label + (today === day ? ' · Today' : ''));
        th.colSpan = 7;
        th.scope = 'rowgroup';
        tr.append(th);
        fragment.append(tr);
      }
      fragment.append(displayRow(row));
    }
    byId('releases').replaceChildren(fragment);
  }

  for (const button of buttons) button.onclick = () => { range = button.textContent; render(); };
  for (const field of [country, category, level, zone, start, end, search]) {
    field.oninput = () => {
      if ([country, search, category].includes(field)) filterKey = null;
      render();
    };
  }
  byId('reset').onclick = () => {
    category.value = country.value = level.value = search.value = '';
    zone.value = localZone;
    filterKey = null;
    range = 'This Week';
    render();
  };

  async function getJson(url) {
    const reply = await fetch(url, {cache:'no-cache'});
    if (!reply.ok) throw new Error(String(reply.status));
    return reply.json();
  }

  async function load() {
    data = await getJson('calendar_data.json');
    if (data.schema !== 2 || !data.events.length) throw new Error('No calendar');
    const countries = [...new Set(data.events.map(row => row.country))];
    countries.sort((a,b) => data.countries[a].localeCompare(data.countries[b]));
    for (const code of countries) country.add(new Option(data.countries[code], code));
    for (const name of [...new Set(data.events.map(row => row.category))].sort()) category.add(new Option(name,name));
    for (const [name, src] of Object.entries(data.sources)) {
      const li = element('li');
      li.append(link(name, src.url), ' · ' + (src.checked || 'Unavailable') + (src.cached && src.checked ? ' · Cached' : ''));
      byId('sources').append(li);
    }
    const requested = params.get('country');
    if (requested && !countries.includes(requested) && /^[A-Z]{2,3}$/.test(requested)) {
      const name = new Intl.DisplayNames(['en'], {type:'region'}).of(requested.slice(0,2));
      country.add(new Option(name || requested, requested));
    }
    if (requested) country.value = requested;
    if (filterKey || country.value) {
      const subset = data.events.filter(row => !country.value || country.value === row.country);
      const matches = subset.filter(row => filterKey === row.indicator);
      if (!matches.length) filterKey = null;
      const relevant = matches.length ? matches : subset;
      if (relevant.length) {
        range = 'Custom';
        start.value = relevant[0].date.slice(0,10);
        end.value = relevant.at(-1).date.slice(0,10);
      }
    }
    const status = byId('status');
    const failures = Object.values(data.sources).filter(src => src.cached);
    const latest = Object.values(data.sources).map(src => src.checked || '').sort().at(-1);
    status.textContent = 'Last calendar check ' + latest + ' UTC · ' + countries.length + ' economies' +
      (failures.length ? ' · Some sources are unavailable. See source coverage below.' : '');
    render();
  }
  load().catch(() => { byId('summary').textContent = 'Official calendar unavailable. Please retry later.'; });
})();
