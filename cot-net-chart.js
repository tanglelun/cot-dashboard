(() => {
  const canvas = document.getElementById('cotNetChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const readout = document.getElementById('cotNetValues');
  const series = [
    ['commercial', 'Commercial', '#ff3348'],
    ['value', 'Non-commercial', '#009b42'],
    ['nonreportable', 'Non-reportable', '#6554d9']
  ];
  let rows = [], geometry, hoverY = null;
  const valid = value => typeof value === 'number' && Number.isFinite(value);
  const format = value => valid(value) ? value.toLocaleString('en-US') : '—';
  function show(row) {
    readout.innerHTML = row ? `<strong style="color:#ddd">COT</strong>${series.map(([key, label, color]) => `<span style="color:${color}">${label} <b>${format(row[key])}</b></span>`).join('')}` : 'No CFTC data available';
  }
  window.drawCotNet = (data, hover = -1, pad = null) => {
    rows = data;
    const w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, w, h);
    const left = pad?.left ?? (w <= 640 ? 64 : 76), right = pad?.right ?? (w <= 640 ? 48 : 76);
    const top = 15, bottom = h - 32, width = Math.max(1, w - left - right);
    const values = rows.flatMap(row => series.map(([key]) => row[key])).filter(valid);
    let min = Math.min(0, ...values), max = Math.max(0, ...values);
    const extra = (max - min || 1) * .08; min -= extra; max += extra;
    const x = i => left + (i + .5) * width / Math.max(1, rows.length);
    const y = v => top + (max - v) / (max - min) * (bottom - top);
    geometry = {left, width, top, bottom};
    ctx.font = '11px Geist, Arial, sans-serif';
    for (let i = 0; i <= 2; i++) {
      const value = min + (max - min) * i / 2, yy = y(value);
      ctx.strokeStyle = '#242424'; ctx.beginPath(); ctx.moveTo(left, yy); ctx.lineTo(w - right, yy); ctx.stroke();
      ctx.fillStyle = '#888'; ctx.textAlign = 'left'; ctx.fillText(Math.round(value).toLocaleString('en-US'), w - right + 5, yy + 4);
    }
    ctx.strokeStyle = '#666'; ctx.beginPath(); ctx.moveTo(left, y(0)); ctx.lineTo(w - right, y(0)); ctx.stroke();
    for (const [key, , color] of series) {
      ctx.strokeStyle = color; ctx.lineWidth = 1.6; ctx.beginPath(); let previous = null;
      rows.forEach((row, i) => {
        if (!valid(row[key])) { previous = null; return; }
        const xx = x(i), yy = y(row[key]);
        if (previous && Date.parse(row.date) - Date.parse(previous.date) <= 8 * 86400000) {
          ctx.lineTo(xx, y(previous[key])); ctx.lineTo(xx, yy);
        } else ctx.moveTo(xx, yy);
        previous = row;
      }); ctx.stroke();
    }
    const latest = rows.at(-1);
    let lastLabelY = -Infinity;
    const labels = series.filter(([key]) => valid(latest?.[key])).map(([key, label, color]) => ({value:latest[key], color, yy:y(latest[key])})).sort((a,b) => a.yy-b.yy);
    for (const label of labels) {
      const yy = Math.max(label.yy, lastLabelY + 20); lastLabelY = yy;
      const text = format(label.value), boxWidth = ctx.measureText(text).width + 10;
      ctx.fillStyle = label.color; ctx.fillRect(w-right+2, yy-9, boxWidth, 18);
      ctx.fillStyle = '#fff'; ctx.textAlign = 'left'; ctx.fillText(text, w-right+7, yy+4);
    }
    ctx.lineWidth = 1; ctx.fillStyle = '#888';
    if (hover >= 0 && rows[hover]) {
      if (hoverY !== null) {
        ctx.strokeStyle = "#888"; ctx.lineWidth = 1; ctx.setLineDash([3, 3]); ctx.beginPath();
        ctx.moveTo(left, hoverY); ctx.lineTo(w-right, hoverY); ctx.stroke(); ctx.setLineDash([]);
      }
      for (const [key, , color] of series) {
        if (!valid(rows[hover][key])) continue;
        ctx.fillStyle = color; ctx.beginPath(); ctx.arc(x(hover), y(rows[hover][key]), 3, 0, Math.PI * 2); ctx.fill();
      }
    }
    show(rows[hover] || rows.at(-1));
  };
  canvas.addEventListener('pointermove', event => {
    if (!geometry || !rows.length) return;
    const index = Math.max(0, Math.min(rows.length - 1, Math.floor((event.clientX - canvas.getBoundingClientRect().left - geometry.left) / geometry.width * rows.length)));
    hoverY = Math.max(geometry.top, Math.min(geometry.bottom, event.clientY - canvas.getBoundingClientRect().top));
    window.setCotHover?.(index);
  });
  canvas.addEventListener('pointerleave', () => { hoverY = null; window.setCotHover?.(-1); });
})();
