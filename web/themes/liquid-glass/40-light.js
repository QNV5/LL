/* 仅为导航材质移动高光，不阻止业务事件，不启动持续动画。 */
(() => {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const transparency = matchMedia('(prefers-reduced-transparency: reduce)');
  let frame = 0;
  document.addEventListener('pointermove', event => {
    if (motion.matches || transparency.matches || event.pointerType !== 'mouse') return;
    const surface = event.target instanceof Element ? event.target.closest('#side, .site-head') : null;
    if (!surface || frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      if (!surface.isConnected) return;
      const rect = surface.getBoundingClientRect();
      surface.style.setProperty('--liquid-x', `${event.clientX - rect.left}px`);
      surface.style.setProperty('--liquid-y', `${event.clientY - rect.top}px`);
    });
  }, {passive: true});
})();
