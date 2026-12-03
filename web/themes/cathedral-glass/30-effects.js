/* 主题脚本示例：鼠标悬停时，侧栏显示柔和光斑；不支持或报错不影响页面操作。 */
(() => {
  // 尊重系统减少动态效果设置；触摸设备无需模拟鼠标光效。
  if (matchMedia('(prefers-reduced-motion: reduce), (pointer: coarse)').matches) return;
  // 侧栏由应用异步创建，使用事件委托，避免依赖页面初始化先后顺序。
  document.addEventListener('pointermove', event => {
    const sidebar = event.target.closest?.('#side');
    if (!sidebar) {
      document.querySelector('#side')?.removeAttribute('data-glow');
      return;
    }
    const rect = sidebar.getBoundingClientRect();
    sidebar.style.setProperty('--glow-x', `${event.clientX - rect.left}px`);
    sidebar.style.setProperty('--glow-y', `${event.clientY - rect.top}px`);
    sidebar.dataset.glow = 'on';
  }, {passive: true});
})();
