/* 点击光波：验证主题 JS 可以独立加载并驱动页面特效。 */
(() => {
  const motion = matchMedia('(prefers-reduced-motion: reduce)');
  // 用捕获阶段监听点击：按钮正常工作，不阻止默认行为和事件传播。
  document.addEventListener('click', event => {
    if (motion.matches || !event.isTrusted) return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target || target.closest(':disabled')) return;
    // 键盘触发点击时，让光波从控件中心开始。
    const box = target.getBoundingClientRect();
    const x = event.detail ? event.clientX : box.left + box.width / 2;
    const y = event.detail ? event.clientY : box.top + box.height / 2;
    const ring = document.createElement('span');
    ring.className = 'cathedral-click-wave';
    ring.setAttribute('aria-hidden', 'true');
    ring.style.left = `${x}px`;
    ring.style.top = `${y}px`;
    // 弹窗属于顶层，特效放入对应弹窗，避免被弹窗遮住。
    const host = target.closest('dialog[open]') || document.body;
    const waves = document.querySelectorAll('.cathedral-click-wave');
    if (waves.length >= 12) waves[0].remove();
    host.append(ring);
    ring.addEventListener('animationend', () => ring.remove(), {once: true});
    // 样式加载失败或动画中断时也清理节点。
    setTimeout(() => ring.remove(), 1100);
  }, {capture: true});
})();
