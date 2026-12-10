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
    // 用独立裁剪层限定动画范围，避免波纹扩大文档或弹窗的滚动区域。
    const host = target.closest('dialog[open]') || document.body;
    const layer = document.createElement('span');
    layer.className = 'cathedral-click-wave-layer';
    layer.setAttribute('aria-hidden', 'true');
    const layers = document.querySelectorAll('.cathedral-click-wave-layer');
    if (layers.length >= 12) layers[0].remove();
    host.append(layer);
    const bounds = layer.getBoundingClientRect();

    const ring = document.createElement('span');
    ring.className = 'cathedral-click-wave';
    ring.style.left = `${x - bounds.left}px`;
    ring.style.top = `${y - bounds.top}px`;
    layer.append(ring);
    ring.addEventListener('animationend', () => layer.remove(), {once: true});
    // 样式加载失败或动画中断时也清理节点。
    setTimeout(() => layer.remove(), 1100);
  }, {capture: true});
})();
