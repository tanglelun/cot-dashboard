(() => {
  const nav = document.querySelector('.site-nav, nav.nav');
  if (!nav) return;
  nav.classList.add('scroll-aware-nav');
  const positions = new WeakMap();
  let distance = 0, direction = 0, lastTarget = null;
  function show() { nav.classList.remove('nav-scroll-hidden'); }
  document.addEventListener('scroll', event => {
    const target = event.target === document ? document.scrollingElement : event.target;
    if (!(target instanceof Element) || nav.contains(target)) return;
    const y = Math.max(0, target.scrollTop);
    const previous = positions.get(target) ?? 0;
    positions.set(target, y);
    const delta = y - previous;
    if (!delta) return;
    if (lastTarget !== target || Math.sign(delta) !== direction) distance = 0;
    lastTarget = target; direction = Math.sign(delta); distance += delta;
    if (y < 8 || nav.contains(document.activeElement) || nav.querySelector('.ui-open, .nav-check:checked')) {
      show(); distance = 0; return;
    }
    if (Math.abs(distance) < 12) return;
    nav.classList.toggle('nav-scroll-hidden', direction > 0 && y > nav.offsetHeight);
    distance = 0;
  }, {capture:true, passive:true});
  nav.addEventListener('focusin', show);
})();
