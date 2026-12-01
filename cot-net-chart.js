(() => {
  const canvas = document.getElementById('cotNetChart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const readout = document.getElementById('cotNetValues');
  const series = [
    ['commercial', '商业', '#ff3348'],
    ['value', '非商业', '#00cc44'],
    ['nonreportable', '非报告', '#9180ff']
  ];
  let rows = [], geometry;
  const valid = value => typeof value === 'number' && Number.isFinite(value);
  const format = value => valid(value) ? value.toLocaleString('en-US') : '—';
  function show(row) {
    readout.textContent = row ? `${row.date}  ·  ${series.map(([key, label]) => `${label} ${format(row[key])}`).join('  /  ')}` : '暂无 CFTC 数据';
  }
  window.drawCotNet = data => {
    rows = data;
    const w = canvas.clientWidth, h = canvas.clientHeight, dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#000'; ctx.fillRect(0, 0, w, h);
    const left = w <= 640 ? 64 : 76, right = w <= 640 ? 48 : 76;
    const top = 15, bottom = h - 32, width = Math.max(1, w - left - right);
    const values = rows.flatMap(row => series.map(([key]) => row[key])).filter(valid);
    let min = Math.min(0, ...values), max = Math.max(0, ...values);
    const extra = (max - min || 1) * .08; min -= extra; max += extra;
    const x = i => left + (i + .5) * width / Math.max(1, rows.length);
    const y = v => top + (max - v) / (max - min) * (bottom - top);
    geometry = {left, width};
    ctx.font = '11px Geist, Arial, sans-serif';
    for (let i = 0; i <= 4; i++) {
      const value = min + (max - min) * i / 4, yy = y(value);
      ctx.strokeStyle = '#242424'; ctx.beginPath(); ctx.moveTo(left, yy); ctx.lineTo(w - right, yy); ctx.stroke();
      ctx.fillStyle = '#888'; ctx.textAlign = 'right'; ctx.fillText(Math.round(value).toLocaleString('en-US'), left - 8, yy + 4);
    }
    ctx.strokeStyle = '#666'; ctx.beginPath(); ctx.moveTo(left, y(0)); ctx.lineTo(w - right, y(0)); ctx.stroke();
    for (const [key, , color] of series) {
      ctx.strokeStyle = color; ctx.lineWidth = 1.7; ctx.beginPath(); let previous = null;
      rows.forEach((row, i) => {
        if (!valid(row[key])) { previous = null; return; }
        const xx = x(i), yy = y(row[key]);
        if (previous && Date.parse(row.date) - Date.parse(previous.date) <= 8 * 86400000) {
          ctx.lineTo(xx, y(previous[key])); ctx.lineTo(xx, yy);
        } else ctx.moveTo(xx, yy);
        previous = row;
      }); ctx.stroke();
    }
    ctx.lineWidth = 1; ctx.fillStyle = '#888';
    if (rows.length) {
      ctx.textAlign = 'left'; ctx.fillText(rows[0].date, left, h - 8);
      ctx.textAlign = 'right'; ctx.fillText(rows.at(-1).date, w - right, h - 8);
    }
    show(rows.at(-1));
  };
  canvas.addEventListener('pointermove', event => {
    if (!geometry || !rows.length) return;
    const index = Math.max(0, Math.min(rows.length - 1, Math.floor((event.clientX - canvas.getBoundingClientRect().left - geometry.left) / geometry.width * rows.length)));
    show(rows[index]);
  });
  canvas.addEventListener('pointerleave', () => show(rows.at(-1)));
})();
