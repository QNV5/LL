/* Web 透镜：参考 skill-liquid-glass 的效果顺序与 12/24 参数，独立实现圆角距离场。
 * https://github.com/JUEMING-006/skill-liquid-glass
 * 无 Compose 依赖；仅为两块导航材质生成 SVG 位移图，不为列表卡片创建滤镜。
 */
(() => {
  if (!window.ResizeObserver || !CSS.supports('backdrop-filter', 'url("#liquid-support")')) return;
  const svgNS = 'http://www.w3.org/2000/svg';
  const transparency = matchMedia('(prefers-reduced-transparency: reduce)');
  const colors = matchMedia('(forced-colors: active)');
  const surfaces = [...document.querySelectorAll('.site-head, #side')];
  const cache = new Map();
  const pending = new Set();
  let frame = 0;
  const node = (tag, attributes = {}) => {
    const element = document.createElementNS(svgNS, tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    return element;
  };
  const svg = node('svg', {class: 'liquid-filter-definitions', 'aria-hidden': 'true', focusable: 'false'});
  const defs = node('defs');
  svg.append(defs);
  document.body.append(svg);
  const enabled = () => !transparency.matches && !colors.matches && !document.hidden;

  const displacement = (width, height, radius, edge) => {
    // 位移图最长边最多 768px，等比采样；仅尺寸改变时计算，缓存上限 8 张。
    const key = [width, height, radius, edge].join(':');
    if (cache.has(key)) return cache.get(key);
    const ratio = Math.min(1, 768 / Math.max(width, height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(width * ratio));
    canvas.height = Math.max(1, Math.round(height * ratio));
    const context = canvas.getContext('2d');
    if (!context) return null;
    const image = context.createImageData(canvas.width, canvas.height);
    for (let y = 0; y < canvas.height; y++) {
      for (let x = 0; x < canvas.width; x++) {
        const px = (x + .5) * width / canvas.width - width / 2;
        const py = (y + .5) * height / canvas.height - height / 2;
        const qx = Math.abs(px) - (width / 2 - radius);
        const qy = Math.abs(py) - (height / 2 - radius);
        const dx = Math.max(qx, 0), dy = Math.max(qy, 0);
        const length = Math.hypot(dx, dy);
        const depth = -(length + Math.min(Math.max(qx, qy), 0) - radius);
        // 圆角距离场的法线决定折射方向，中心保持中性；边带平滑过渡。
        const profile = Math.pow(Math.max(0, 1 - Math.max(0, depth) / edge), 2);
        const nx = (length ? dx / length : qx > qy ? 1 : 0) * Math.sign(px);
        const ny = (length ? dy / length : qx > qy ? 0 : 1) * Math.sign(py);
        const offset = (y * canvas.width + x) * 4;
        image.data[offset] = Math.round(127.5 + nx * profile * 127.5);
        image.data[offset + 1] = Math.round(127.5 + ny * profile * 127.5);
        image.data[offset + 2] = 128;
        image.data[offset + 3] = 255;
      }
    }
    context.putImageData(image, 0, 0);
    const url = canvas.toDataURL('image/png');
    if (cache.size >= 8) cache.delete(cache.keys().next().value);
    cache.set(key, url);
    return url;
  };

  const filters = new Map();
  const update = surface => {
    if (!enabled()) {
      surface.removeAttribute('data-liquid-refraction');
      surface.style.removeProperty('--liquid-lens');
      return;
    }
    const {width: rawWidth, height: rawHeight} = surface.getBoundingClientRect();
    if (rawWidth < 2 || rawHeight < 2) return;
    const width = Math.round(rawWidth), height = Math.round(rawHeight);
    const style = getComputedStyle(surface);
    const radius = Math.max(0, Math.min(parseFloat(style.borderTopLeftRadius) || 0, width / 2, height / 2));
    const parameter = (name, fallback) => {
      const value = parseFloat(style.getPropertyValue(name));
      return Number.isFinite(value) ? Math.max(0, value) : fallback;
    };
    const edge = Math.min(radius, parameter('--liquid-refraction-height', 12));
    const amount = Math.min(width, height, parameter('--liquid-refraction-amount', 24));
    const dispersion = Math.min(amount / 4, parameter('--liquid-dispersion', 1.5));
    const blur = parameter('--liquid-blur', 2);
    if (!edge || !amount) {
      surface.removeAttribute('data-liquid-refraction');
      surface.style.removeProperty('--liquid-lens');
      return;
    }
    const signature = [width, height, radius, edge, amount, dispersion, blur].join(':');
    let filter = filters.get(surface);
    if (!filter || filter.dataset.geometry !== signature) {
      const map = displacement(width, height, radius, edge);
      if (!map) return;
      const id = filter?.id || `liquid-lens-${filters.size}`;
      const replacement = node('filter', {id, x: 0, y: 0, width, height,
        filterUnits: 'userSpaceOnUse', 'color-interpolation-filters': 'sRGB', 'data-geometry': signature});
      replacement.append(node('feColorMatrix', {in: 'SourceGraphic', type: 'saturate', values: 1.5, result: 'vibrant'}));
      replacement.append(node('feGaussianBlur', {in: 'vibrant', stdDeviation: blur, edgeMode: 'duplicate', result: 'soft'}));
      replacement.append(node('feImage', {href: map, x: 0, y: 0, width, height, preserveAspectRatio: 'none', result: 'map'}));
      // 三个通道略微错位；先分离颜色，再以 screen 合并，保留前景之外的背景细节。
      for (let channel = 0; channel < 3; channel++) {
        replacement.append(node('feDisplacementMap', {in: 'soft', in2: 'map',
          scale: Math.min(width, height, amount + (1 - channel) * dispersion),
          xChannelSelector: 'R', yChannelSelector: 'G', result: `lens-${channel}`}));
        const matrix = Array(20).fill(0);
        matrix[channel * 6] = 1;
        matrix[18] = 1;
        replacement.append(node('feColorMatrix', {in: `lens-${channel}`, type: 'matrix', values: matrix.join(' '), result: `rgb-${channel}`}));
      }
      replacement.append(node('feBlend', {in: 'rgb-0', in2: 'rgb-1', mode: 'screen', result: 'rg'}));
      replacement.append(node('feBlend', {in: 'rg', in2: 'rgb-2', mode: 'screen'}));
      if (filter) filter.replaceWith(replacement);
      else defs.append(replacement);
      filter = replacement;
      filters.set(surface, filter);
    }
    surface.style.setProperty('--liquid-lens', `url("#${filter.id}")`);
    surface.setAttribute('data-liquid-refraction', 'ready');
  };
  const schedule = targets => {
    for (const surface of targets) pending.add(surface);
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      for (const surface of pending) update(surface);
      pending.clear();
    });
  };
  const observer = new ResizeObserver(entries => schedule(entries.map(entry => entry.target)));
  for (const surface of surfaces) observer.observe(surface);
  for (const preference of [transparency, colors]) preference.addEventListener('change', () => schedule(surfaces));
  document.addEventListener('visibilitychange', () => schedule(surfaces));
  // bfcache 恢复时重新确认尺寸；页面隐藏时不维护连续绘制循环。
  window.addEventListener('pageshow', () => schedule(surfaces));
  schedule(surfaces);
})();
