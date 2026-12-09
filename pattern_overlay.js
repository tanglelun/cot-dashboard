// Full-history recognition runs off the UI thread, once per loaded price series.
window.patternOverlay = (() => {
  const cache=new WeakMap();
  function load(){return Promise.resolve();}
  function history(bars,refresh){
    if(cache.has(bars))return cache.get(bars);
    const entry={rows:null,error:false};cache.set(bars,entry);
    try{
      const worker=new Worker('pattern_worker.js?v=2');
      worker.onmessage=event=>{entry.rows=event.data.rows;entry.error=!!event.data.error;worker.terminate();refresh();};
      worker.onerror=()=>{entry.error=true;worker.terminate();refresh();};
      worker.postMessage(bars.map(({time,open,high,low,close,volume})=>({time,open,high,low,close,volume})));
    }catch(error){entry.error=true;}
    return entry;
  }
  function draw(ctx, symbol, candles, xFor, yFor, bounds, notice, allBars, refresh){
    const entry=history(allBars,refresh);
    if(!entry.rows){notice.textContent=entry.error?'Unable to detect historical patterns. Refresh to retry.':'Scanning full pattern history…';return;}
    const first=candles[0].time,last=candles.at(-1).time;
    const rows=entry.rows.filter(r=>r.points[4].date>=first&&r.points[0].date<=last);
    notice.title=rows.map(r=>`${r.points[2].date} ${r.kind==='bottom'?'Inverse H&S':'Head & Shoulders'} · ${r.structure==='clear'?'Clear':'Potential'} · ${r.historical?'Historical, not a current signal':'Currently active'} · ${r.has_breakout?'Broken out':'Not broken'} · ${{expanded:'Expanded volume',not_expanded:'Normal volume',unavailable:'Volume unavailable',not_applicable:'Awaiting breakout'}[r.volume_state]} · First detected ${r.first_seen} / Last active ${r.last_seen}${r.range_adjusted?' · Inconsistent raw high/low prices; review as a potential structure':''}`).join('\n');
    const adjusted=allBars.filter(b=>b.low>Math.min(b.open,b.close)||b.high<Math.max(b.open,b.close)).length;
    const count=rows.filter(r=>r.historical).length;
    notice.textContent=`Head & Shoulders · Scanned all ${allBars.length}  bars · Current window ${rows.length}  patterns (Historical ${count} / Currently active ${rows.length-count})· Historical markers are not current signals${adjusted?` · ${adjusted}  bars have inconsistent high/low prices; affected patterns marked potential`:""}`;
    const offset=allBars.findIndex(c=>c.time===first);
    const indices=new Map(allBars.map((c,i)=>[c.time,i-offset]));
    let visible=false;
    ctx.save();ctx.beginPath();ctx.rect(bounds.left,bounds.top,bounds.right-bounds.left,bounds.bottom-bounds.top);ctx.clip();
    for(const row of rows){
      const points=row.points.map(p=>({...p,index:indices.get(p.date)}));
      // Use actual global bar positions; canvas clipping handles partial structures.
      if(points.some(p=>p.index===undefined))continue;
      visible=true;
      ctx.globalAlpha=row.historical?.55:1;
      const color=row.kind==='bottom'?'#45d6ae':'#ff7859';
      ctx.strokeStyle=color;ctx.lineWidth=1.5;ctx.setLineDash([3,3]);ctx.beginPath();
      points.forEach((p,i)=>{const x=xFor(p.index),y=yFor(p.price);if(i)ctx.lineTo(x,y);else ctx.moveTo(x,y);});ctx.stroke();ctx.setLineDash([]);
      [0,2,4].forEach((n,j)=>{const p=points[n],x=xFor(p.index),y=yFor(p.price);ctx.fillStyle=color;ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fill();ctx.font='bold 12px Arial';ctx.textAlign='center';const ty=Math.max(bounds.top+14,Math.min(bounds.bottom-5,y+(row.kind==='bottom'?18:-12)));ctx.strokeStyle='#000';ctx.lineWidth=3;const label=['Left shoulder',(row.historical?'Historical':'')+'Head'+(row.structure==='potential'?'?':''),'Right shoulder'][j];ctx.strokeText(label,x,ty);ctx.fillText(label,x,ty);});
      const a=points[1],b=points[3];ctx.strokeStyle='#e4b85b';ctx.lineWidth=1.5;ctx.beginPath();ctx.moveTo(xFor(a.index),yFor(a.price));ctx.lineTo(xFor(b.index),yFor(b.price));ctx.stroke();
      ctx.fillStyle='#e4b85b';ctx.textAlign='center';ctx.fillText('Neckline',(xFor(a.index)+xFor(b.index))/2,Math.max(bounds.top+14,yFor((a.price+b.price)/2)-8));
    }
    ctx.restore();
    if(rows.length&&!visible)notice.textContent+=' · No drawable patterns in this window';
  }
  return {load,draw};
})();
