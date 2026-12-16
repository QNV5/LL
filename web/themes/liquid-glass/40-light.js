/* skill-liquid-glass 的按压高光与阻尼反馈的 Web 适配。
 * 事件委托只更新主题变量，不阻止原生点击、键盘激活或触屏滚动。
 */
(() => {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  const transparency = matchMedia('(prefers-reduced-transparency: reduce)');
  const colors = matchMedia('(forced-colors: active)');
  const selector = 'button:not(:disabled, .text-btn, .title-btn), a.button';
  const variables = ['--liquid-scale-x', '--liquid-scale-y', '--liquid-drag-x', '--liquid-drag-y'];
  let frame = 0, lastMove = null, pressed = null;
  const allowed = () => !motion.matches && !transparency.matches && !colors.matches;
  const control = target => target instanceof Element ? target.closest(selector) : null;
  const release = () => {
    if (!pressed) return;
    pressed.element.removeAttribute('data-liquid-pressed');
    for (const variable of variables) pressed.element.style.removeProperty(variable);
    pressed = null;
  };
  const press = (element, pointerId, x, y) => {
    if (!element || !allowed() || pressed || element.closest('[inert]')) return;
    const rect = element.getBoundingClientRect();
    // 每个方向只增长约 2px，长按钮不会随高度比例被横向放大。
    const scaleX = 1 + Math.min(.035, 2 / Math.max(1, rect.width));
    const scaleY = 1 + Math.min(.045, 2 / Math.max(1, rect.height));
    element.style.setProperty('--liquid-scale-x', scaleX);
    element.style.setProperty('--liquid-scale-y', scaleY);
    element.setAttribute('data-liquid-pressed', 'true');
    pressed = {element, pointerId, x, y, rect, scaleX, scaleY};
  };
  const move = event => {
    if (!allowed()) return;
    const surface = event.target instanceof Element ? event.target.closest('#side, .site-head') : null;
    const button = control(event.target);
    for (const element of new Set([surface, button])) {
      if (!element || !element.isConnected || event.pointerType !== 'mouse') continue;
      const rect = element.getBoundingClientRect();
      element.style.setProperty('--liquid-x', `${event.clientX - rect.left}px`);
      element.style.setProperty('--liquid-y', `${event.clientY - rect.top}px`);
    }
    if (!pressed || pressed.pointerId !== event.pointerId) return;
    if (!pressed.element.isConnected || (event.pointerType === 'touch' && Math.hypot(event.clientX - pressed.x, event.clientY - pressed.y) > 10)) {
      release();
      return;
    }
    const {element, rect, scaleX, scaleY} = pressed;
    // tanh 限制位移；随方向轻微拉伸，松开后由 CSS 阻尼曲线回弹。
    const dx = Math.tanh((event.clientX - pressed.x) / Math.max(1, rect.width / 3));
    const dy = Math.tanh((event.clientY - pressed.y) / Math.max(1, rect.height / 3));
    element.style.setProperty('--liquid-drag-x', `${dx * 2}px`);
    element.style.setProperty('--liquid-drag-y', `${dy * 2}px`);
    element.style.setProperty('--liquid-scale-x', scaleX + Math.abs(dx) * Math.min(.01, 1 / Math.max(1, rect.width)));
    element.style.setProperty('--liquid-scale-y', scaleY + Math.abs(dy) * Math.min(.01, 1 / Math.max(1, rect.height)));
  };
  document.addEventListener('pointermove', event => {
    if (!allowed()) return;
    if (!pressed && !(event.target instanceof Element && event.target.closest('#side, .site-head, ' + selector))) return;
    lastMove = event;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      move(lastMove);
      lastMove = null;
    });
  }, {passive: true});
  document.addEventListener('pointerdown', event => {
    if (event.button !== 0 || !event.isPrimary) return;
    press(control(event.target), event.pointerId, event.clientX, event.clientY);
  }, {passive: true});
  for (const type of ['pointerup', 'pointercancel']) document.addEventListener(type, event => {
    if (pressed?.pointerId === event.pointerId) release();
  }, {passive: true});
  document.addEventListener('keydown', event => {
    if (!event.repeat && [' ', 'Enter'].includes(event.key)) press(control(event.target), null, 0, 0);
  });
  document.addEventListener('keyup', event => {
    if (pressed?.pointerId === null && [' ', 'Enter'].includes(event.key)) release();
  });
  // 失焦、滚动取消、切换辅助偏好或弹窗关闭时清理，避免高光与变形残留。
  window.addEventListener('blur', release);
  window.addEventListener('pagehide', release);
  document.addEventListener('scroll', release, {capture: true, passive: true});
  document.addEventListener('close', release, true);
  document.addEventListener('focusout', event => {
    if (pressed?.element === event.target) release();
  });
  document.addEventListener('pointerout', event => {
    if (!event.relatedTarget && pressed?.pointerId === event.pointerId) release();
  }, {passive: true});
  document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
  for (const preference of [motion, transparency, colors]) preference.addEventListener('change', release);
})();
