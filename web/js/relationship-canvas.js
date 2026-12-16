// Score candidate curves in the coordinate system of their shared chord.
function preferredBend(a, b, nodes) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const length = Math.hypot(dx, dy) || 1;
  const ux = dx / length, uy = dy / length;
  const base = Math.min(90, Math.max(24, length * 0.22));
  const obstacles = [];
  for (const node of nodes) {
    if (node === a || node === b) continue;
    const x = node.x - a.x, y = node.y - a.y;
    const t = (x * ux + y * uy) / length;
    if (t <= 0 || t >= 1) continue;
    obstacles.push({weight: 2 * t * (1 - t), offset: y * ux - x * uy});
  }
  // With equal clearance, bow away from the layout center.
  const outward = (a.y + b.y) * ux - (a.x + b.x) * uy;
  const side = outward === 0 ? (ux > 0 || (ux === 0 && uy > 0) ? -1 : 1) : Math.sign(outward);
  let best = side * base, lowest = Infinity;
  for (const direction of [side, -side]) {
    for (const extra of [0, 40, 80, 120]) {
      const bend = direction * (base + extra);
      let cost = extra * 0.1;
      for (const {weight, offset} of obstacles) {
        const gap = Math.abs(offset - weight * bend);
        cost += Math.max(0, 40 - gap) ** 2;
      }
      if (cost < lowest) { lowest = cost; best = bend; }
    }
  }
  return best;
}

// Both archive views use world coordinates for layout and CSS pixels for input.
class RelationshipCanvas extends HTMLElement {
  connectedCallback() {
    const {nodes, edges, groupByWork} = JSON.parse(this.dataset.graph);
    if (!nodes.length) { this.textContent = '暂无符合条件的角色。'; return; }
    this.innerHTML = `<div class="actions"><button type="button" data-zoom="0.8">缩小</button><output></output><button type="button" data-zoom="1.25">放大</button><button type="button" class="reset-view">重置视图</button></div><canvas aria-label="角色图谱"></canvas><small>拖动角色调整位置，拖动空白处移动视图。点击角色或关系查看详情。</small><p class="canvas-detail" role="status"></p><details><summary>角色与关系列表</summary><div class="actions"></div></details>`;
    const canvas = this.querySelector('canvas'), ctx = canvas.getContext('2d');
    const detail = this.querySelector('.canvas-detail'), output = this.querySelector('output');
    const byId = new Map(nodes.map(n => [n.id, n]));
    const links = edges.filter(e => byId.has(e.source_id) && byId.has(e.target_id));
    const pairs = new Map();
    for (const e of links) {
      const key = [e.source_id,e.target_id].sort().join('/');
      if (!pairs.has(key)) pairs.set(key, []);
      pairs.get(key).push(e);
    }
    let width, height, scale, cx, cy, selected, paths = [], drag;
    const radius = Math.max(105, nodes.length * 17);
    const pointers = new Map();
    const personText = n => [n.name, n.work, n.guest].filter(Boolean).join(' · ');
    const edgeText = e => `${byId.get(e.source_id).name} ${e.symmetric ? '↔' : '→'} ${byId.get(e.target_id).name} · ${e.type_label}`;
    function pick(item) {
      if (!item) return;
      selected = item;
      if (byId.get(item.id) === item) {
        const link = document.createElement('a');
        link.href = '/archive.html#' + encodeURIComponent(item.project_id) + '/characters/' + encodeURIComponent(item.id);
        link.textContent = '打开角色';
        detail.replaceChildren(personText(item) + '　', link);
      } else detail.textContent = [edgeText(item), item.work, item.description].filter(Boolean).join(' · ');
      paint();
    }
    const list = this.querySelector('details .actions');
    for (const item of [...nodes,...links]) {
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = byId.get(item.id) === item ? personText(item) : edgeText(item);
      button.onclick = () => pick(item); list.append(button);
    }
    const workGroups = new Map();
    if (groupByWork) {
      for (const node of nodes) {
        if (!workGroups.has(node.project_id)) {
          workGroups.set(node.project_id, {title: node.work, members: []});
        }
        workGroups.get(node.project_id).members.push(node);
      }
    }
    function layoutWorks() {
      const groups = [...workGroups.values()];
      for (const group of groups) {
        const count = group.members.length;
        group.orbit = count === 1 ? 0 : Math.max(56, count * 20);
        group.radius = group.orbit + 84;
      }
      const cell = 2 * Math.max(...groups.map(group => group.radius)) + 28;
      const cols = Math.min(groups.length, Math.max(1, Math.round(Math.sqrt(groups.length * width / height))));
      const rows = Math.ceil(groups.length / cols);
      groups.forEach((group, index) => {
        const row = Math.floor(index / cols);
        const rowSize = Math.min(cols, groups.length - row * cols);
        group.x = (index % cols - (rowSize - 1) / 2) * cell;
        group.y = (row - (rows - 1) / 2) * cell;
        group.members.forEach((node, i) => {
          const angle = 2 * Math.PI * i / group.members.length - Math.PI / 2;
          node.x = group.x + group.orbit * Math.cos(angle);
          node.y = group.y + group.orbit * Math.sin(angle);
        });
      });
      return Math.min(1.35, width / (cols * cell), height / (rows * cell));
    }
    function reset() {
      if (groupByWork) {
        scale = layoutWorks();
      } else {
        nodes.forEach((n,i) => {
          const angle = 2*Math.PI*i/nodes.length - Math.PI/2;
          n.x = nodes.length===1 ? 0 : radius*Math.cos(angle);
          n.y = nodes.length===1 ? 0 : radius*Math.sin(angle);
        });
        scale = Math.min(1.35,(width-20)/(radius*2+110),(height-20)/(radius*2+80));
      }
      cx = width/2; cy = height/2;
      paint();
    }
    const host = this;
    function paint() {
      if (width === undefined) return;
      // Canvas 不会自动继承 CSS 颜色，绘制时读取主题变量；未配置时沿用浅色配色。
      const style = getComputedStyle(host);
      const color = (key, fallback) => style.getPropertyValue('--graph-' + key).trim() || fallback;

      ctx.setTransform(canvas.width/width,0,0,canvas.height/height,0,0);
      ctx.clearRect(0,0,width,height); ctx.translate(cx,cy); ctx.scale(scale,scale);
      ctx.font='13px system-ui'; ctx.textAlign='center'; ctx.textBaseline='middle';
      ctx.save();
      ctx.setLineDash([8, 5]);
      for (const group of workGroups.values()) {
        ctx.beginPath();
        ctx.arc(group.x, group.y, group.radius, 0, 2 * Math.PI);
        ctx.fillStyle = color('group-fill', 'rgba(241, 246, 242, 0.45)');
        ctx.fill();
        ctx.strokeStyle = color('group-border', '#91a99a');
        ctx.lineWidth = 2;
        ctx.stroke();
        ctx.fillStyle = color('label', '#315549');
        ctx.font = 'bold 15px system-ui';
        ctx.fillText(group.title, group.x, group.y - group.radius + 24, group.radius);
      }
      ctx.restore();
      paths=[];
      for (const siblings of pairs.values()) {
        const first = siblings[0];
        const preferred = preferredBend(byId.get(first.source_id), byId.get(first.target_id), nodes);
        siblings.forEach((edge,i) => {
          const a=byId.get(edge.source_id), b=byId.get(edge.target_id);
          const dx=b.x-a.x, dy=b.y-a.y, len=Math.hypot(dx,dy)||1;
          const orientation = edge.source_id === first.source_id ? 1 : -1;
          const lane = (i % 2 === 0 ? 1 : -1) * (Math.abs(preferred) + 60 * Math.floor(i / 2));
          const bend = orientation * Math.sign(preferred) * lane;
          const controlX = (a.x + b.x) / 2 - dy / len * bend;
          const controlY = (a.y + b.y) / 2 + dx / len * bend;
          const mid = {x: (a.x + 2 * controlX + b.x) / 4, y: (a.y + 2 * controlY + b.y) / 4};
          const path = new Path2D();
          path.moveTo(a.x, a.y);
          path.quadraticCurveTo(controlX, controlY, b.x, b.y);
          ctx.setLineDash(edge.pending?[7,5]:[]);
          ctx.strokeStyle=edge===selected?color('selected', '#a44921'):color('edge', '#658677'); ctx.lineWidth=edge===selected?3.5:2.5; ctx.stroke(path); ctx.setLineDash([]);
          if (!edge.symmetric) {
            const angle=Math.atan2(b.y - controlY, b.x - controlX);
            ctx.save(); ctx.translate(b.x-19*Math.cos(angle),b.y-19*Math.sin(angle)); ctx.rotate(angle);
            ctx.beginPath(); ctx.moveTo(0,0); ctx.lineTo(-10,-5); ctx.lineTo(-10,5); ctx.closePath(); ctx.fillStyle=ctx.strokeStyle; ctx.fill(); ctx.restore();
          }
          const labelWidth=ctx.measureText(edge.type_label).width+8;
          ctx.fillStyle=color('label-bg', '#fffefa');ctx.fillRect(mid.x-labelWidth/2,mid.y-9,labelWidth,18);
          ctx.fillStyle=color('label', '#315549');ctx.fillText(edge.type_label,mid.x,mid.y);
          paths.push({edge,path,mid,labelWidth});
        });
      }
      for(const n of nodes) {
        ctx.beginPath(); ctx.arc(n.x,n.y,18,0,2*Math.PI);ctx.fillStyle=n===selected?color('selected', '#a44921'):color('node', '#245d49');ctx.fill();ctx.strokeStyle=color('node-border', '#245d49');ctx.lineWidth=1.5;ctx.stroke();
        const nodeText = color('node-text', 'white');
        ctx.fillStyle=n===selected?color('selected-node-text', nodeText):nodeText;
        ctx.fillText(Array.from(n.name)[0]||'·',n.x,n.y);
        ctx.fillStyle=color('text', '#233e32');ctx.fillText(n.name,n.x,n.y+30,110);
        if(n.work && !groupByWork) {ctx.fillStyle=color('muted', '#566b62');ctx.fillText(n.work,n.x,n.y+46,125);}
      }
      output.value=Math.round(scale*100)+'%';
    }
    function resize() {
      const w=canvas.clientWidth,h=canvas.clientHeight;
      if(!w || !h) return;
      const ratio=window.devicePixelRatio||1;
      canvas.width=Math.round(w*ratio); canvas.height=Math.round(h*ratio);
      if(width === undefined) {width=w;height=h;reset();}
      else {cx+=(w-width)/2;cy+=(h-height)/2;width=w;height=h;paint();}
    }
    function zoom(factor,x,y) {
      const next=Math.max(Math.min(scale,0.12),Math.min(5,scale*factor));
      cx=x-(x-cx)*next/scale; cy=y-(y-cy)*next/scale;scale=next; paint();
    }
    function point(event) {const r=canvas.getBoundingClientRect();return {x:event.clientX-r.left,y:event.clientY-r.top};}
    function hit(p) {
      const x=(p.x-cx)/scale,y=(p.y-cy)/scale;
      const n=nodes.findLast(n=>Math.hypot(n.x-x,n.y-y)<=21 || (Math.abs(n.x-x)<=Math.min(55,ctx.measureText(n.name).width/2+2) && Math.abs(n.y+30-y)<9));
      if(n) return n;
      ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.lineWidth=12/scale;
      const match=paths.findLast(({path,mid,labelWidth})=>(Math.abs(mid.x-x)<=labelWidth/2 && Math.abs(mid.y-y)<=9) || ctx.isPointInStroke(path,x,y));
      ctx.restore();return match?.edge;
    }
    canvas.onwheel=e=>{ e.preventDefault();const p=point(e);zoom(Math.exp(-Math.sign(e.deltaY)*0.14),p.x,p.y); };
    for(const button of this.querySelectorAll('[data-zoom]')) button.onclick=()=>zoom(Number(button.dataset.zoom),width/2,height/2);
    this.querySelector('.reset-view').onclick=reset;
    canvas.onpointerdown=e=>{
      if(e.button!==0) return;
      const p=point(e);canvas.setPointerCapture(e.pointerId);pointers.set(e.pointerId,p);
      drag=pointers.size===1 ? {start:p,item:hit(p),moved:false} : null;
    };
    canvas.onpointermove=e=>{
      if(!pointers.has(e.pointerId)) return;
      const prev=pointers.get(e.pointerId), p=point(e);pointers.set(e.pointerId,p);
      if(pointers.size===2) {
        const other=[...pointers.entries()].find(([id])=>id!==e.pointerId)[1];
        const dist=q=>Math.hypot(q.x-other.x,q.y-other.y);
        cx+=(p.x-prev.x)/2;cy+=(p.y-prev.y)/2;
        zoom(dist(p)/Math.max(1,dist(prev)),(p.x+other.x)/2,(p.y+other.y)/2);return;
      }
      if(!drag) return;
      if(!drag.moved && Math.hypot(p.x-drag.start.x,p.y-drag.start.y)<4) return;
      const origin=drag.moved?prev:drag.start;drag.moved=true;
      const dx=p.x-origin.x,dy=p.y-origin.y;
      if(drag.item && byId.get(drag.item.id)===drag.item) {
        const node = drag.item;
        node.x += dx / scale;
        node.y += dy / scale;
      }
      else {cx+=dx;cy+=dy;} paint();
    };
    canvas.onpointerup=e=>{if(drag && !drag.moved)pick(drag.item);pointers.delete(e.pointerId);drag=null;};
    canvas.onpointercancel=e=>{pointers.delete(e.pointerId);drag=null;};
    // 样式热更新完成后重绘，避免仍显示上一套配色。
    this.themeLoaded = event => { if (event.target.matches?.('link[rel="stylesheet"]')) paint(); };
    document.addEventListener('load', this.themeLoaded, true);
    this.systemColorScheme = window.matchMedia('(prefers-color-scheme: dark)');
    this.repaintForColorScheme = paint;
    this.systemColorScheme.addEventListener('change', this.repaintForColorScheme);
    this.observer=new ResizeObserver(resize); this.observer.observe(canvas);resize();
  }
  disconnectedCallback() {
    this.observer?.disconnect();
    document.removeEventListener('load', this.themeLoaded, true);
    this.systemColorScheme?.removeEventListener('change', this.repaintForColorScheme);
  }
}
customElements.define('relationship-canvas', RelationshipCanvas);
