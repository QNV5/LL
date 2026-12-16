(() => {
  const header = document.querySelector('.site-head');
  if (header) {
    const updateScrollEdge = () => header.toggleAttribute('data-liquid-scrolled', window.scrollY > 8);
    window.addEventListener('scroll', updateScrollEdge, {passive: true});
    window.addEventListener('pageshow', updateScrollEdge);
    updateScrollEdge();
  }

  const sidebar = document.querySelector('#side');
  if (sidebar) {
    // The app replaces its navigation on route changes. Keep the capsule on the persistent sidebar.
    let frame;
    const updateSelection = () => {
      frame = undefined;
      const active = sidebar.querySelector('.nav-btn[aria-current="page"]');
      if (!active?.getClientRects().length) {
        sidebar.removeAttribute('data-liquid-selection');
        return;
      }
      const container = sidebar.getBoundingClientRect();
      const item = active.getBoundingClientRect();
      sidebar.style.setProperty('--liquid-selection-x', `${item.left - container.left - sidebar.clientLeft + sidebar.scrollLeft}px`);
      sidebar.style.setProperty('--liquid-selection-y', `${item.top - container.top - sidebar.clientTop + sidebar.scrollTop}px`);
      sidebar.style.setProperty('--liquid-selection-width', `${item.width}px`);
      sidebar.style.setProperty('--liquid-selection-height', `${item.height}px`);
      sidebar.setAttribute('data-liquid-selection', '');
    };
    const scheduleSelection = () => {
      if (frame === undefined) frame = requestAnimationFrame(updateSelection);
    };
    // Routing replaces the children. The mobile disclosure changes aria-expanded in place.
    new MutationObserver(scheduleSelection).observe(sidebar, {
      subtree: true, childList: true, attributes: true, attributeFilter: ['aria-current', 'aria-expanded'],
    });
    if (window.ResizeObserver) new ResizeObserver(scheduleSelection).observe(sidebar);
    window.addEventListener('resize', scheduleSelection);
    document.fonts?.ready.then(scheduleSelection);
    scheduleSelection();
  }

  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const transparency = matchMedia('(prefers-reduced-transparency: reduce)');
  const contrast = matchMedia('(prefers-contrast: more), (forced-colors: active)');
  const controls = '.site-head button, .site-head .button, .nav-toggle, .nav-btn, .primary';
  let highlighted;
  let frame;
  let point;
  const clearHighlight = () => {
    highlighted?.removeAttribute('data-liquid-highlight');
    highlighted = undefined;
    if (frame !== undefined) cancelAnimationFrame(frame);
    frame = undefined;
  };
  document.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse' || motion.matches || transparency.matches || contrast.matches) return;
    const target = event.target instanceof Element ? event.target.closest(controls) : null;
    if (target !== highlighted) clearHighlight();
    if (!target || target.matches(':disabled')) return;
    highlighted = target;
    point = {x: event.clientX, y: event.clientY};
    if (frame !== undefined) return;
    frame = requestAnimationFrame(() => {
      frame = undefined;
      if (!highlighted.isConnected) return;
      const rect = highlighted.getBoundingClientRect();
      highlighted.style.setProperty('--liquid-light-x', `${point.x - rect.left}px`);
      highlighted.style.setProperty('--liquid-light-y', `${point.y - rect.top}px`);
      highlighted.setAttribute('data-liquid-highlight', '');
    });
  }, {passive: true});
  document.addEventListener('pointerout', event => {
    if (highlighted?.contains(event.target) && !highlighted.contains(event.relatedTarget)) clearHighlight();
  }, {passive: true});
  for (const preference of [motion, transparency, contrast]) preference.addEventListener('change', clearHighlight);
  window.addEventListener('blur', clearHighlight);
})();
