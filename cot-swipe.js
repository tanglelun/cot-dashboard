(() => {
  const chart = document.getElementById('chart');
  if (!chart) return;
  let start = null;
  chart.style.touchAction = 'pan-y pinch-zoom';
  chart.addEventListener('touchstart', event => {
    start = window.matchMedia('(max-width:900px)').matches && event.touches.length === 1
      ? {x:event.touches[0].clientX, y:event.touches[0].clientY, time:Date.now()} : null;
  }, {passive:true});
  chart.addEventListener('touchmove', event => {
    if (!start) return;
    if (event.touches.length !== 1) { start = null; return; }
    const dx = event.touches[0].clientX - start.x;
    const dy = event.touches[0].clientY - start.y;
    if (Math.abs(dy) > 16 && Math.abs(dy) > Math.abs(dx)) { start = null; return; }
    if (Math.abs(dx) > 16 && Math.abs(dx) > Math.abs(dy) * 1.5 && event.cancelable) event.preventDefault();
  }, {passive:false});
  chart.addEventListener('touchend', event => {
    const origin = start; start = null;
    if (!origin || !event.changedTouches.length || event.touches.length) return;
    const dx = event.changedTouches[0].clientX - origin.x;
    const dy = event.changedTouches[0].clientY - origin.y;
    if (Date.now()-origin.time > 1200 || Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy)*1.5) return;
    const links = [...document.querySelectorAll('.commodity-sidebar .commodity-link')];
    const current = links.findIndex(link => link.getAttribute('aria-current') === 'page');
    if (current < 0 || links.length < 2) return;
    const next = (current + (dx < 0 ? 1 : -1) + links.length) % links.length;
    window.location.assign(links[next].href);
  }, {passive:true});
  chart.addEventListener('touchcancel', () => { start = null; }, {passive:true});
})();
