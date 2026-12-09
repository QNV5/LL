import { showCanvasFrame } from './canvas-frame.js';
import { wireCharacterFilters, addTextFilter } from './character-filter.js';
import { mountGroupGraph } from './group-graph.js';

const reportMarkdown = window.markdownit({html: false, breaks: true});
reportMarkdown.disable('image');
reportMarkdown.renderer.rules.table_open = () => '<div class="report-table"><table>';
reportMarkdown.renderer.rules.table_close = () => '</table></div>';

function renderReport(text) {
  const content = text.trim();
  // Some providers wrap the entire document as a Markdown code sample.
  const wrapper = /^(`{3,}|~{3,})(?:markdown|md)[ \t]*\r?\n([\s\S]*)\r?\n\1$/i.exec(content);
  return reportMarkdown.render(wrapper ? wrapper[2] : content);
}

const $ = selector => document.querySelector(selector);
const esc = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
const option = (value, name) => `<option value="${esc(value)}">${esc(name)}</option>`;
const check = (name, value, text) => `<label><input type="checkbox" name="${name}" value="${esc(value)}"> ${esc(text)}</label>`;
const kindLabel = kind => kind === 'characters' ? '角色' : '剧情';
let projects = [], request = 0;
async function api(path, body) {
  const res = await fetch('/api/' + path, body === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) throw new Error(data.message || '读取失败');
  return data;
}
function message(text) { $('#status').textContent = text; }
function bind(form, action) {
  if (!form) return;
  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector('button');
    if (button.disabled) return;
    button.disabled = true;
    try { await action(new FormData(form)); }
    catch (error) { message(error.message); }
    finally { button.disabled = false; }
  };
}
async function list(selected) {
  const groups = await api('groups');
  $('#group').innerHTML = groups.map(g => option(g.id,g.name)).join('');
  if (selected && groups.some(g => g.id === selected)) $('#group').value = selected;
  $('#creation').open = !groups.length;
  await show();
}
function sourceCatalog(works, sources) {
  const groups = new Map(Object.keys(works).map(id => [id, {characters: [], stories: []}]));
  sources.forEach((source, i) => {
    groups.get(source.project_id)[source.kind].push(`<li>${check('source', i, source.name)}</li>`);
  });
  const projects = Object.entries(works).map(([id, title]) => {
    const lists = Object.entries(groups.get(id)).map(([kind, rows]) => `
      <section data-kind="${kind}"><h4>${kindLabel(kind)}</h4>
        ${rows.length ? `<ul>${rows.join('')}</ul>` : `<small>暂无${kindLabel(kind)}</small>`}
      </section>`).join('');
    return `<fieldset data-work="${esc(id)}"><legend>${esc(title)}</legend><div class="source-columns">${lists}</div></fieldset>`;
  });
  return `<section class="panel"><h2>组内角色与剧情</h2>
    <div class="toolbar"><label>搜索名称 <input type="search" id="source-query" placeholder="角色名或剧情名"></label>
      <label>作品 <select id="source-work">${option('', '全部作品')}${Object.entries(works).map(([id, title]) => option(id, title)).join('')}</select></label>
      <label>类型 <select id="source-kind">${option('', '全部类型')}${option('characters', '角色')}${option('stories', '剧情')}</select></label></div>
    <p id="source-count" role="status"></p><form id="analysis">${projects.join('')}
      <h3>AI 关联分析</h3><p>选中的角色公开资料、组内登场记录和剧情原文将发送到已配置的 AI 接口。报告保存在当前项目组。</p>
      <button class="primary" ${sources.length ? '' : 'disabled'}>分析所选资料</button><span role="status" id="progress"></span>
    </form></section>`;
}

function wireSourceCatalog(form) {
  const query = $('#source-query'), work = $('#source-work'), kind = $('#source-kind');
  function update() {
    const term = query.value.trim().toLocaleLowerCase();
    let matches = 0;
    for (const project of form.querySelectorAll('[data-work]')) {
      const workMatches = !work.value || project.dataset.work === work.value;
      let shownSections = 0;
      for (const section of project.querySelectorAll('[data-kind]')) {
        const eligible = workMatches && (!kind.value || kind.value === section.dataset.kind);
        let shownRows = 0;
        for (const row of section.querySelectorAll('li')) {
          row.hidden = !row.textContent.toLocaleLowerCase().includes(term);
          if (!row.hidden) shownRows++;
        }
        section.hidden = !eligible || (!!term && !shownRows);
        if (!section.hidden) { shownSections++; matches += shownRows; }
      }
      project.hidden = !shownSections;
    }
    const selected = form.querySelectorAll('[name="source"]:checked').length;
    $('#source-count').textContent = `${matches ? `显示 ${matches} 项` : '没有符合条件的资料'} · 已选 ${selected} 项`;
  }
  query.oninput = work.onchange = kind.onchange = form.onchange = update;
  update();
}

async function show() {
  const ticket = ++request, group = $('#group').value, out = $('#detail');
  message('');
  const canvasOpen = location.hash === '#canvas' && Boolean(group);
  $('#group-canvas').disabled = !group;
  for (const [button, active] of [[$('#group-overview'), !canvasOpen], [$('#group-canvas'), canvasOpen]]) {
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  showCanvasFrame(out, $('#canvas-workspace'), 'group', canvasOpen ? group : undefined);
  if (canvasOpen) return;
  out.replaceChildren();
  if (!group) { message('创建项目组后即可登记跨作品登场和分析关联。'); return; }
  const base = 'groups/' + encodeURIComponent(group);
  const {works,sources,appearances,reports} = await api(base);
  if (ticket !== request) return;
  const extra = projects.filter(p => !(p.id in works));
  const chars = sources.filter(s => s.kind === 'characters');
  out.innerHTML = `<section class="panel"><h2>成员作品</h2><div class="chips">${Object.values(works).map(n => `<span class="chip">${esc(n)}</span>`).join('')}</div>${extra.length ? `<form id="member" class="actions"><select aria-label="待加入的作品" name="project_id">${extra.map(p=>option(p.id,p.name)).join('')}</select><button>加入作品</button></form>` : ''}</section>
  ${sourceCatalog(works, sources)}
  <section class="panel"><h2>跨作品登场</h2>${appearances.length ? `<ul class="appearance-list">${appearances.map(a=>`<li>${esc(a.name)}（${esc(works[a.source])}）登场于《${esc(works[a.target])}》</li>`).join('')}</ul>` : '<p>暂无登场记录。</p>'}
  ${chars.length && Object.keys(works).length>1 ? `<form id="appearance" class="actions"><label>原作角色 <select name="character">${chars.map((s,i)=>option(i,works[s.project_id]+' · '+s.name)).join('')}</select></label><label>登场作品 <select name="target"></select></label><button>登记登场</button></form>` : '<p>登记需要两部可用作品及至少一个角色。</p>'}</section>
  <section class="panel"><h2>组内角色图谱</h2><div id="group-graph">正在读取成员作品的关系…</div></section>

  <section class="panel"><h2>组内分析报告</h2>${reports.map(r=>`<article><small>${esc(r.created_at)}</small><div class="report-body">${renderReport(r.summary)}</div><details><summary>查看来源（${r.sources.length}）</summary><ul>${r.sources.map(s=>`<li>${esc(s.project)} · ${kindLabel(s.kind)} · ${esc(s.name)}（版本 ${esc(s.revision)}）</li>`).join('')}</ul></details></article>`).join('') || '<p>暂无报告。</p>'}</section>`;
  wireCharacterFilters(out);
  wireSourceCatalog($('#analysis'));
  const guests = out.querySelector('.appearance-list');
  if (guests) addTextFilter(guests, [...guests.children], '筛选登场角色');
  const graph = $('#group-graph');
  Promise.all(Object.keys(works).map(id => api('projects/' + encodeURIComponent(id) + '/relationships')))
    .then(lists => { if (ticket === request) mountGroupGraph(graph, works, chars, appearances, lists.flat()); })
    .catch(error => { graph.textContent = '读取关系失败：' + error.message; });
  async function save(path, data) { await api(base+'/'+path,data); if (group === $('#group').value) await show(); }
  bind($('#member'), f => save('members',Object.fromEntries(f)));
  const form = $('#appearance');
  if (form) {
    const update = () => { form.elements.target.innerHTML = Object.entries(works).filter(([id]) => id !== chars[form.elements.character.value].project_id).map(([id,name])=>option(id,name)).join(''); };
    form.elements.character.onchange = update; update();
    bind(form, f => {const char=chars[f.get('character')]; return save('appearances',{source:char.project_id,character_id:char.id,target:f.get('target')});});
  }
  bind($('#analysis'), async f => {
    const refs=f.getAll('source').map(i=>sources[i]);
    if (!refs.length || refs.length>40) throw new Error('请选择 1 至 40 项角色或剧情');
    const progress=$('#progress'); progress.textContent=' 正在分析…';
    try { await save('analyze',{sources:refs.map(({id,kind,project_id})=>({id,kind,project_id}))}); }
    finally { progress.textContent=''; }
  });
}
async function start() {
  projects=await api('projects');
  $('#projects').innerHTML=projects.map(p=>check('project',p.id,p.name)).join('') || '请先在档案库创建作品';
  bind($('#create'),async f=>{const group=await api('groups',{name:f.get('name'),projects:f.getAll('project')}); $('#create').reset(); await list(group.id);});
  const refresh = () => show().catch(error => message(error.message));
  $('#group-overview').onclick = () => { location.hash = ''; };
  $('#group-canvas').onclick = () => { location.hash = 'canvas'; };
  $('#group').onchange = () => {
    const url = new URL(location.href);
    url.searchParams.set('group', $('#group').value);
    history.replaceState(null, '', url);
    refresh();
  };
  window.addEventListener('hashchange', refresh);
  await list(new URLSearchParams(location.search).get("group"));
}
start().catch(e=>message(e.message));
