(() => {
  const root = document.getElementById('patternSection');
  if (!root) return;
  const list = document.getElementById('patternList');
  const definitions = {bottom:'Inverse head and shoulders: three distinct lows after a decline, with the middle low deepest. The two rebound highs form the neckline.',top:'Head and shoulders: three distinct highs after a rise, with the middle high highest. The two pullback lows form the neckline.'};
  const meta = document.getElementById('patternMeta');
  let data, kind = 'bottom';
  const money = value => Number(value).toLocaleString('en-US', {maximumFractionDigits:2, minimumFractionDigits:2});
  function el(tag, text, cls) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  }
  function miniChart(row) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 180 66'); svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', `${row.symbol} ${kind === 'top' ? 'Head & Shoulders' : 'Inverse H&S'}: Colored dots mark the shoulders and head; yellow dots mark neckline pivots`);
    const values = row.chart.map(p => p.close).concat(row.points.map(p => p.price), [row.neck_start, row.neck_end]);
    const lo = Math.min(...values), hi = Math.max(...values);
    const x = i => 6 + i * 168 / Math.max(1, row.chart.length - 1);
    const y = v => 58 - (v-lo)*48 / Math.max(.0001,hi-lo);
    function shape(tag, attrs) {
      const node = document.createElementNS(ns, tag);
      Object.entries(attrs).forEach(([k,v]) => node.setAttribute(k,v)); svg.append(node); return node;
    }
    shape('polyline', {points:row.chart.map((p,i)=>`${x(i)},${y(p.close)}`).join(' '), fill:'none', stroke:'#9ba8b8', 'stroke-width':1.4});
    const [n1,n2]=[row.points[1],row.points[3]];
    shape('line', {x1:x(n1.offset),y1:y(n1.price),x2:x(n2.offset),y2:y(n2.price),stroke:'#e4b85b','stroke-width':1.4});
    shape('line', {x1:x(n2.offset),y1:y(n2.price),x2:174,y2:y(row.neck_end),stroke:'#e4b85b','stroke-width':1,'stroke-dasharray':'4 3'});
    [n1,n2].forEach((p,i)=>{
      const dot=shape('circle',{cx:x(p.offset),cy:y(p.price),r:2.4,fill:'#e4b85b'});
      const title=document.createElementNS(ns,'title');title.textContent=`Neckline pivot ${i+1} · ${p.date} · ${money(p.price)}`;dot.append(title);
    });
    [0,2,4].forEach((index,j)=>{
      const p=row.points[index];
      const dot=shape('circle',{cx:x(p.offset),cy:y(p.price),r:2.8,fill:kind==='top'?'#ff7859':'#45d6ae'});
      const title=document.createElementNS(ns,'title');title.textContent=`${['Left shoulder','Head','Right shoulder'][j]} · ${p.date} · ${money(p.price)}`;dot.append(title);
    });
    return svg;
  }
  function render() {
    if (!data) return;
    document.getElementById('patternDefinition').textContent=definitions[kind];
    const tier=document.getElementById('patternStructure').value;
    const rows=data.patterns.filter(r=>r.kind===kind && (tier==='all' || r.structure===tier) && (!document.getElementById('patternsConfirmed').checked || r.has_breakout));
    list.replaceChildren();
    if (!rows.length) {list.append(el('div','No matching patterns. Both tiers exclude rounded bottoms and patterns without distinct shoulders.','pattern-empty'));return;}
    rows.forEach(row=>{
      const card=el('a',null,'pattern-row');
      card.href='stock_chart.html?symbol='+encodeURIComponent(row.symbol)+'&universe=home-patterns&sort=rank&dir=asc&list=patterns&kind='+kind+'&structure='+encodeURIComponent(tier)+'&breakout='+String(document.getElementById('patternsConfirmed').checked)+'&name='+encodeURIComponent(row.name);
      const identity=el('div'); identity.append(el('strong',row.symbol),el('span',row.name,'pattern-name'),el('small',row.indexes.join(' · '),'pattern-index'));
      const chart=el('div',null,'pattern-mini');chart.append(miniChart(row));
      const price=el('div',null,'pattern-price');price.append(el('strong','$'+money(row.price)),el('small','Neckline $'+money(row.neckline)),el('small','Distance to neckline '+(row.distance_pct>0?'+':'')+row.distance_pct.toFixed(2)+'%'));
      const status=el('div',null,'pattern-state');
      const badges=el('div',null,'pattern-badges');
      badges.append(el('span',row.structure==='clear'?'Clear structure':'Potential structure','pattern-badge '+(row.structure==='clear'?'structure-clear':'structure-potential')));
      badges.append(el('span',row.has_breakout?'Neckline: Broken out':'Neckline: Not broken','pattern-badge'));
      const volumeLabels={expanded:'Breakout volume: Expanded volume',not_expanded:'Breakout volume: Normal volume',unavailable:'Breakout volume: Insufficient data',not_applicable:'Breakout volume: Awaiting breakout'};
      badges.append(el('span',volumeLabels[row.volume_state] || 'Breakout volume: Insufficient data','pattern-badge '+(row.volume_state==='expanded'?'confirmed':'')));
      status.append(badges);
      const reasons={time_asymmetry:'Asymmetric shoulder timing',leg_asymmetry:'Uneven leg durations',shoulder_asymmetry:'Unequal shoulder heights',sloping_neckline:'Steep neckline',weaker_rebound:'Weak rebound/pullback'};
      if(row.structure==='potential') status.append(el('small','Review: '+row.structure_notes.map(k=>reasons[k] || k).join(', ')));
      status.append(el('small','Right shoulder '+row.right_shoulder),el('small',row.has_breakout?'Breakout detected '+row.price_breakout_on:'Detected '+row.detected_on));
      if(row.has_breakout && row.volume_ratio!=null) status.append(el('small','Breakout volume ratio '+row.volume_ratio.toFixed(2)+'× (previous 20-day average)'));
      card.append(identity,chart,price,status);list.append(card);
    });
  }
  root.querySelectorAll('[data-pattern]').forEach(button=>button.addEventListener('click',()=>{
    kind=button.dataset.pattern;
    root.querySelectorAll('[data-pattern]').forEach(b=>{b.classList.toggle('active',b===button);b.setAttribute('aria-pressed',String(b===button));});
    render();
  }));
  document.getElementById('patternsConfirmed').addEventListener('change',render);
  document.getElementById('patternStructure').addEventListener('change',render);
  async function load() {
    meta.textContent='Loading pattern scan results…';
    try {
      const response=await fetch('patterns_data.json',{cache:'no-store'});
      if(!response.ok) throw new Error('unavailable');
      data=EnglishLabels.data(await response.json());
      if(!Array.isArray(data.patterns) || !data.as_of) throw new Error('invalid');
      meta.textContent=`Daily data as of ${data.as_of} · Scanned ${data.scanned}/${data.universe_count}  unique symbols`;
      root.querySelectorAll('[data-pattern]').forEach(button=>{const k=button.dataset.pattern;button.textContent=(k==='top'?'Head & Shoulders':'Inverse H&S')+' ('+data.patterns.filter(r=>r.kind===k).length+')';});
      const coverage=document.getElementById('patternCoverage');
      coverage.textContent=data.skipped.length?`${data.skipped.length}  symbols excluded due to missing, stale or invalid quotes: ${data.skipped.map(r=>r.symbol).join(', ')}`:'All constituents scanned; no missing quotes.';
      const members=document.getElementById('patternMembership');
      members.textContent=Object.entries(data.constituents).map(([k,v])=>`${v.label || ({sp500:'S&P 500',nasdaq100:'Nasdaq 100',russell2000:'Russell 2000 (IWM proxy)'})[k]}: ${v.scanned ?? v.count}/${v.count}  symbols eligible; membership checked ${v.date}${v.source_as_of ? ', Holdings as of '+v.source_as_of : ''}${v.excluded_equity_holdings ? '; Also excluded '+v.excluded_equity_holdings+'  unlisted holdings or holdings without valid symbols' : ''}`).join('; ');
      render();
    } catch(error) {
      data=null;meta.textContent='Pattern data unavailable';list.replaceChildren(el('div','Please retry later. Quote pages remain available.','pattern-empty'));
      const retry=el('button','Reload','cross-tab');retry.type='button';retry.addEventListener('click',load);list.append(retry);
    }
  }
  load();
})();
