import { showCanvasFrame } from './canvas-frame.js';
import { wireCharacterFilters, addTextFilter, makeSearchable } from './character-filter.js';
import { mountCrossWorkAnalysis, mountGroupGraph } from './group-graph.js';
import { cardCover, projectCard, showCardCovers } from './project-card.js';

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
const kindLabel = kind => kind === 'characters' ? '角色' : '剧情';
let projects = [], currentGroup, request = 0;
async function api(path, body, method = 'POST') {
  const res = await fetch('/api/' + path, body === undefined ? {} : {method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const data = await res.json();
  if (!res.ok) throw new Error(data.message || '读取失败');
  return data;
}
function message(text) {
  const status = $('.group-shell').hidden ? '#group-feedback' : '#status';
  $(status).textContent = text;
}
function bind(form, action, onError = message) {
  if (!form) return;
  form.onsubmit = async event => {
    event.preventDefault();
    const button = form.querySelector('button[type="submit"], button:not([type])');
    if (button.disabled) return;
    button.disabled = true;
    try { await action(new FormData(form)); }
    catch (error) { onError(error.message); }
    finally { button.disabled = false; }
  };
}
const groupId = () => new URLSearchParams(location.search).get('group') || '';
const groupUrl = id => '/groups.html?' + new URLSearchParams({group: id});

function renderGroupCards(groups) {
  const term = $('#group-search').value.trim().toLocaleLowerCase();
  const matches = groups.filter(group => [group.name, group.description].join(' ').toLocaleLowerCase().includes(term));
  const cards = $('#group-cards');
  cards.innerHTML = matches.map(group => {
    const href = groupUrl(group.id);
    return projectCard({
      name: group.name, cover: group.cover_url, description: group.description || '尚未填写项目组简介', href,
      className: 'group-card',
      metadata: group.archived ? '<small class="muted">已归档</small>' : '',
      actions: `<a class="button primary" href="${esc(href)}">打开项目组</a>
        ${group.archived ? '' : `<button type="button" data-edit-group="${esc(group.id)}">编辑简介</button>`}`,
    });
  }).join('') || `<p class="empty">${term ? '没有匹配的项目组。' : '暂无项目组。'}</p>`;
  showCardCovers(cards);
}
function sourceCatalog(works, sources) {
  const grouped = new Map(Object.keys(works).map(id => [id, {characters: [], stories: []}]));
  sources.forEach((source, index) => {
    grouped.get(source.project_id)[source.kind].push(
      `<li data-source-index="${index}"><label><input type="checkbox"><span>${esc(source.name)}</span></label></li>`
    );
  });
  function groups(includeRows) {
    let groupIndex = 0;
    return Array.from(grouped, ([id, kinds]) => {
      const sections = Object.entries(kinds).filter(([, rows]) => rows.length).map(([kind, rows]) =>
        `<section class="source-kind" hidden><h5>${kindLabel(kind)}</h5><ul data-source-group="${groupIndex++}">${includeRows ? rows.join('') : ''}</ul></section>`
      ).join('');
      return sections ? `<section class="source-work" hidden><h4>${esc(works[id])}</h4>${sections}</section>` : '';
    }).join('');
  }
  return `<section class="panel"><h2>选择分析资料</h2>
    <div class="toolbar"><label>搜索名称 <input type="search" id="source-query" placeholder="角色名或剧情名"></label>
      <label>作品 <select id="source-work">${option('', '全部作品')}${Object.entries(works).map(([id, title]) => option(id, title)).join('')}</select></label>
      <label>类型 <select id="source-kind">${option('', '全部类型')}${option('characters', '角色')}${option('stories', '剧情')}</select></label></div>
    <form id="analysis">
      <p id="source-count" role="status"></p>
      <div class="source-transfer">
        <section class="source-transfer-pane" aria-labelledby="source-available-title">
          <h3 id="source-available-title">可选资料</h3>
          <div id="source-available" class="source-transfer-list">${groups(true)}</div>
          <p id="source-available-empty" class="muted" hidden>没有符合条件的资料</p>
        </section>
        <div class="source-transfer-actions">
          <button id="source-add" type="button" disabled>加入已选</button>
          <button id="source-remove" type="button" disabled>移回可选</button>
        </div>
        <section class="source-transfer-pane" aria-labelledby="source-selected-title">
          <h3 id="source-selected-title">已选资料</h3>
          <div id="source-selected" class="source-transfer-list">${groups(false)}</div>
          <p id="source-selected-empty" class="muted">尚未选择资料</p>
        </section>
      </div>
      <div class="actions">
        <button type="submit" class="primary" ${sources.length ? '' : 'disabled'}>分析所选资料</button><span role="status" id="progress"></span>
      </div>
    </form></section>`;
}

function wireSourceCatalog(form, sources) {
  const query = $('#source-query'), work = $('#source-work'), kind = $('#source-kind');
  const available = $('#source-available'), selected = $('#source-selected');
  const availableEmpty = $('#source-available-empty'), selectedEmpty = $('#source-selected-empty');
  const add = $('#source-add'), remove = $('#source-remove'), count = $('#source-count');
  const marked = list => [...list.querySelectorAll('li:not([hidden]) input:checked')];

  function updateButtons() {
    add.disabled = !marked(available).length;
    remove.disabled = !marked(selected).length;
  }

  function update() {
    const term = query.value.trim().toLocaleLowerCase();
    let matches = 0;
    for (const row of available.querySelectorAll('li')) {
      const source = sources[row.dataset.sourceIndex];
      const visible = (!work.value || source.project_id === work.value) &&
        (!kind.value || source.kind === kind.value) &&
        source.name.toLocaleLowerCase().includes(term);
      row.hidden = !visible;
      if (visible) matches++;
      else row.querySelector('input').checked = false;
    }
    for (const pane of [available, selected]) {
      for (const kindGroup of pane.querySelectorAll('.source-kind')) {
        kindGroup.hidden = !kindGroup.querySelector('li:not([hidden])');
      }
      for (const workGroup of pane.children) {
        workGroup.hidden = !workGroup.querySelector('.source-kind:not([hidden])');
      }
    }
    const total = selected.querySelectorAll('li').length;
    availableEmpty.hidden = matches > 0;
    selectedEmpty.hidden = total > 0;
    count.textContent = `可选 ${matches} 项 · 已选 ${total} / 40 项`;
    updateButtons();
  }

  function transfer(from, to) {
    const inputs = marked(from);
    for (const input of inputs) {
      input.checked = false;
      const row = input.closest('li');
      const list = to.querySelector(`[data-source-group="${row.parentElement.dataset.sourceGroup}"]`);
      row.hidden = false;
      const next = Array.from(list.children).find(item => Number(item.dataset.sourceIndex) > Number(row.dataset.sourceIndex));
      list.insertBefore(row, next ?? null);
    }
    update();
    const next = from.querySelector('li:not([hidden]) input') ||
      to.querySelector('li:not([hidden]) input') || query;
    next.focus();
  }

  add.onclick = () => transfer(available, selected);
  remove.onclick = () => transfer(selected, available);
  query.oninput = work.onchange = kind.onchange = update;
  form.onchange = updateButtons;
  update();
  return () => Array.from(selected.querySelectorAll('li'), row => sources[row.dataset.sourceIndex]);
}

function appearanceDetails(detail) {
  const fields = [
    ['登场剧情', detail.story_name], ['出场时机', detail.timing],
    ['出场方式', detail.mode], ['原文依据', detail.evidence],
  ].filter(([, value]) => value);
  return fields.length ? `<dl class="appearance-details settings-details">${fields.map(([label, value]) =>
    `<dt>${label}</dt><dd>${esc(value)}</dd>`).join('')}</dl>` : '';
}

function appearanceList(works, appearances) {
  if (!appearances.length) return '<p class="muted">暂无登场记录。</p>';

  const characters = new Map();
  for (const {source, character_id, name, target, details = []} of appearances) {
    const key = JSON.stringify([source, character_id]);
    if (!characters.has(key)) {
      characters.set(key, {name, origin: works[source], destinations: []});
    }
    characters.get(key).destinations.push({title: works[target], details});
  }

  const rows = Array.from(characters.values(), ({name, origin, destinations}) => `
    <li class="appearance-entry">
      <div class="appearance-character">
        <strong>${esc(name)}</strong>
        <small class="muted">原作 <span>${esc(origin)}</span></small>
      </div>
      <div class="appearance-destinations">
        <small class="muted">登场作品</small>
        ${destinations.map(({title, details}) => `<div class="appearance-destination">
          <span class="chip">${esc(title)}</span>${details.map(appearanceDetails).join('')}
        </div>`).join('')}
      </div>
    </li>`).join('');
  return `<ul class="appearance-list" aria-label="跨作品登场记录">${rows}</ul>`;
}

const reportDateFormat = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

function reportTime(value) {
  const date = new Date(value);
  if (!value || Number.isNaN(date.getTime())) return '生成时间未知';
  const {year, month, day, hour, minute} = Object.fromEntries(
    reportDateFormat.formatToParts(date).map(({type, value}) => [type, value])
  );
  return `<time datetime="${date.toISOString()}">${year}年${month}月${day}日 ${hour}:${minute}</time>`;
}

async function showTrash() {
  $('#group-picker').hidden = true;
  $('#group-trash').hidden = false;
  const status = $('#group-trash-status');
  const list = $('#group-trash-list');
  try {
    const groups = await api('groups/trash');
    list.innerHTML = groups.map(group => `<article class="panel group-trash-entry">
      <h2>${esc(group.name)}</h2>
      <div class="actions"><button type="button" data-restore-group="${esc(group.id)}">恢复</button></div>
    </article>`).join('') || '<p class="empty">没有可恢复的项目组。</p>';
    list.onclick = async event => {
      const button = event.target.closest('[data-restore-group]');
      if (!button || button.disabled) return;
      button.disabled = true;
      status.textContent = '';
      try {
        await api('groups/' + encodeURIComponent(button.dataset.restoreGroup) + '/restore', {});
        await showTrash();
      } catch (error) {
        status.textContent = error.message;
        button.disabled = false;
      }
    };
  } catch (error) {
    status.textContent = error.message;
  }
}

function reportContent(report) {
  const sources = report.sources.map(source =>
    `<li>${esc(source.project)} · ${kindLabel(source.kind)} · ${esc(source.name)}（版本 ${esc(source.revision)}）</li>`
  ).join('');
  return `<div class="report-body">${renderReport(report.summary)}</div>
    <details class="group-report-sources"><summary>查看来源（${report.sources.length}）</summary><ul>${sources}</ul></details>`;
}

function groupReports(reports) {
  const [latest, ...older] = reports;
  if (!latest) return '<p class="muted">暂无报告。</p>';
  const history = older.map(report => `
    <details class="older-group-report"><summary>生成于 ${reportTime(report.created_at)}</summary>
      ${reportContent(report)}</details>`).join('');
  return `<article><small class="muted">最新报告 · 生成于 ${reportTime(latest.created_at)}</small>${reportContent(latest)}</article>
    ${history ? `<details class="group-report-history"><summary>历史报告（${older.length} 份）</summary>${history}</details>` : ''}`;
}

const groupViews = {
  overview: ['#group-overview', '概述'],
  analysis: ['#group-analysis', '分析'],
  appearances: ['#group-appearances', '跨作品登场'],
  graph: ['#group-graph-nav', '图谱'],
  canvas: ['#group-canvas', '画布'],
  settings: ['#group-settings', '设置'],
};

function groupView() {
  const view = location.hash.slice(1);
  if (view === 'sources' || view === 'reports') return 'analysis';
  return Object.hasOwn(groupViews, view) ? view : 'overview';
}

function updateGroupHeading(view) {
  $('#group-current').textContent = currentGroup.name;
  $('#group-overline').textContent = currentGroup.name;
  $('#group-overline').hidden = false;
  $('#group-title').textContent = groupViews[view][1];
}

function memberSelect(works = {}) {
  if (!projects.length) return '<p class="muted">请先创建作品。</p>';
  return `<label class="field">选择作品<select name="project" multiple aria-label="作品">
    ${projects.map(project => `<option value="${esc(project.id)}"${Object.hasOwn(works, project.id) ? ' selected' : ''}>${esc(project.name)}</option>`).join('')}
  </select></label>`;
}

function closeOnBackdrop(dialog) {
  let startedOutside = false;
  function outside(event) {
    const rect = dialog.getBoundingClientRect();
    return event.target === dialog && (event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom);
  }
  dialog.onpointerdown = event => { startedOutside = outside(event); };
  dialog.onclick = event => {
    if (startedOutside && outside(event)) dialog.close();
    startedOutside = false;
  };
}

function openMembersEditor(works, base, onSaved) {
  const dialog = $('#group-members-editor');
  const form = dialog.querySelector('form');
  if (form.querySelector('[type="submit"]').disabled) return;
  const available = form.querySelector('[data-members="available"]');
  const selected = form.querySelector('[data-members="selected"]');
  const add = form.querySelector('[data-move="add"]');
  const remove = form.querySelector('[data-move="remove"]');
  const search = form.elements.query;
  const error = form.querySelector('[role="alert"]');
  const names = new Map(projects.map(project => [project.id, project.name]));
  for (const [id, name] of Object.entries(works)) names.set(id, name);
  const draft = new Set(Object.keys(works));

  function renderList(list, items, emptyText) {
    list.innerHTML = items.map(([id, name]) => `<li><label>
      <input type="checkbox" value="${esc(id)}"><span>${esc(name)}</span>
    </label></li>`).join('') || `<li class="group-members-empty muted">${emptyText}</li>`;
  }
  function draw() {
    const term = search.value.trim().toLocaleLowerCase();
    const all = Array.from(names);
    renderList(available, all.filter(([id, name]) => !draft.has(id) && name.toLocaleLowerCase().includes(term)),
      '没有可选作品');
    renderList(selected, all.filter(([id]) => draft.has(id)), '尚未选择成员作品');
    add.disabled = remove.disabled = true;
  }
  function move(list, adding) {
    for (const input of list.querySelectorAll('input:checked')) {
      if (adding) draft.add(input.value);
      else draft.delete(input.value);
    }
    draw();
    (list.querySelector('input') || search).focus();
  }
  search.value = '';
  error.textContent = '';
  search.oninput = draw;
  search.onkeydown = event => {
    if (event.key === 'Enter' && !event.isComposing) event.preventDefault();
  };
  available.onchange = () => { add.disabled = !available.querySelector('input:checked'); };
  selected.onchange = () => {
    const checked = selected.querySelectorAll('input:checked').length;
    remove.disabled = !checked || draft.size - checked < 2;
  };
  add.onclick = () => move(available, true);
  remove.onclick = () => move(selected, false);
  form.querySelector('[data-close-members]').onclick = () => dialog.close();
  bind(form, async () => {
    error.textContent = '';
    if (draft.size < 2) throw new Error('请选择至少两部作品');
    const ids = Array.from(draft);
    await api(base, {projects: ids}, 'PATCH');
    dialog.close();
    onSaved(Object.fromEntries(ids.map(id => [id, names.get(id)])));
  }, text => { error.textContent = text; });
  draw();
  dialog.showModal();
}

function showSettings(out, works, base) {
  const archived = currentGroup.archived;
  out.innerHTML = `<div class="settings-modules" id="group-settings">
    <section class="settings-group" aria-labelledby="group-settings-heading">
      <header class="settings-group-head"><h2 id="group-settings-heading">项目组设置</h2></header>
      <section class="panel"><h2>项目组概览</h2>
        <dl class="settings-details">
          <dt>项目组名称</dt><dd data-group-overview-name>${esc(currentGroup.name)}</dd>
          <dt>项目组状态</dt><dd>${archived ? '已归档' : '可编辑'}</dd>
        </dl>
        <p class="prose" data-group-overview-description${currentGroup.description ? '' : ' hidden'}>${esc(currentGroup.description || '')}</p>
        ${archived ? '' : '<button type="button" class="primary" data-edit-group-overview>编辑项目组</button>'}
      </section>
    </section>
    <section class="settings-group" aria-labelledby="group-management-heading">
      <header class="settings-group-head"><h2 id="group-management-heading">项目组管理</h2></header>
      <section class="panel"><h2>成员作品</h2>
        <ul class="chips group-settings-members" aria-label="已选成员作品"></ul>
        <p class="muted group-settings-members-empty" hidden>尚未选择成员作品。</p>
        ${archived ? '' : '<button type="button" class="primary" data-edit-members>编辑成员作品</button>'}
      </section>
      <section class="panel"><h2>管理</h2>
        ${archived ? '<p class="readonly">项目组已归档。取消归档后可继续编辑。</p>' : ''}
        <div class="actions">
          <a class="button" href="/exchange.html?group=${encodeURIComponent(currentGroup.id)}">资料包导入导出</a>
          <button type="button" data-archive-group>${archived ? '取消归档' : '归档项目组'}</button>
        </div>
        <div class="settings-row settings-delete">
          <div><h3>删除项目组</h3><p class="muted">将项目组移至回收站，可从项目组列表恢复。</p></div>
          <button type="button" class="danger" data-delete-group>删除项目组</button>
        </div>
      </section>
    </section>
  </div>`;
  const settings = out.querySelector('#group-settings');
  const members = settings.querySelector('.group-settings-members');
  const empty = settings.querySelector('.group-settings-members-empty');
  function showSelectedMembers() {
    const names = Object.values(works);
    members.replaceChildren(...names.map(name => {
      const item = document.createElement('li');
      item.className = 'chip';
      item.textContent = name;
      return item;
    }));
    members.hidden = !names.length;
    empty.hidden = Boolean(names.length);
  }
  showSelectedMembers();
  const editMembers = settings.querySelector('[data-edit-members]');
  if (editMembers) editMembers.onclick = () => openMembersEditor(works, base, saved => {
    works = saved;
    if (!settings.isConnected) return;
    showSelectedMembers();
    message('成员作品已保存。');
  });
  const remove = settings.querySelector('[data-delete-group]');
  remove.onclick = async () => {
    if (!confirm(`将「${currentGroup.name}」移至项目组回收站？`)) return;
    remove.disabled = true;
    try {
      await api(base, {}, 'DELETE');
      location.assign('/groups.html?view=trash');
    } catch (error) {
      message(error.message);
      remove.disabled = false;
    }
  };
  const archive = settings.querySelector('[data-archive-group]');
  archive.onclick = async () => {
    if (!archived && !confirm(`归档「${currentGroup.name}」？`)) return;
    archive.disabled = true;
    try {
      Object.assign(currentGroup, await api(base + (archived ? '/unarchive' : '/archive'), {}));
      if (settings.isConnected) await show();
    } catch (error) {
      message(error.message);
    } finally {
      archive.disabled = false;
    }
  };
}

function showOverview(out, works, save) {
  const extra = projects.filter(project => !Object.hasOwn(works, project.id));
  const members = Object.entries(works).map(([id, name]) => {
    const project = projects.find(item => item.id === id);
    return `<article class="panel project-card">
      ${cardCover(name, project?.cover_url)}
      <h3><a href="/archive.html#${encodeURIComponent(id)}/characters">${esc(name)}</a></h3>
      <p class="project-description">${esc(project?.description || '尚未填写项目简介')}</p>
    </article>`;
  });
  out.innerHTML = `<section class="panel"><h2>项目组简介</h2>
      <p class="project-description">${esc(currentGroup.description || '尚未填写项目组简介')}</p></section>
    <section class="panel"><h2>成员作品</h2>
      ${members.length ? `<div class="project-cards">${members.join('')}</div>` : '<p class="muted">暂无成员作品。</p>'}
      ${extra.length && !currentGroup.archived ? `<form id="member" class="actions"><select aria-label="待加入的作品" name="project_id">${extra.map(p => option(p.id, p.name)).join('')}</select><button>加入作品</button></form>` : ''}
    </section>`;
  showCardCovers(out);
  bind(out.querySelector('#member'), fields => save('members', Object.fromEntries(fields)));
}

function showAnalysis(out, works, sources, reports, analyze) {
  out.innerHTML = `${currentGroup.archived ? '' : sourceCatalog(works, sources)}
    <section class="panel" id="group-report-section" tabindex="-1"><h2>分析报告</h2>
      <div class="group-report-content">${groupReports(reports)}</div></section>`;
  const reportSection = out.querySelector('#group-report-section');
  if (location.hash === '#reports') reportSection.focus();
  const form = out.querySelector('#analysis');
  if (!form) return;
  const selectedSources = wireSourceCatalog(form, sources);
  bind(form, async () => {
    const refs = selectedSources();
    if (!refs.length || refs.length > 40) throw new Error('请选择 1 至 40 项资料');
    const progress = form.querySelector('#progress');
    progress.textContent = ' 正在分析…';
    try {
      const updated = await analyze(refs.map(({id, kind, project_id}) => ({id, kind, project_id})));
      if (updated && reportSection.isConnected) {
        reportSection.querySelector('.group-report-content').innerHTML = groupReports(updated);
        reportSection.focus();
      }
    } finally {
      progress.textContent = '';
    }
  });
}

function showAppearances(out, works, sources, appearances, save, analyze) {
  const chars = sources.filter(source => source.kind === 'characters');
  const stories = sources.filter(source => source.kind === 'stories');
  const characterOptions = chars.map((char, index) =>
    option(index, works[char.project_id] + ' · ' + char.name)).join('');
  const canAnalyze = chars.some(char => stories.some(story => story.project_id !== char.project_id));
  out.innerHTML = `${currentGroup.archived ? '' : `<section class="panel"><h2>手动登记</h2>
    ${chars.length && Object.keys(works).length > 1 ? `<form id="appearance" class="actions">
      <label>原作角色 <select name="character">${characterOptions}</select></label>
      <label>登场作品 <select name="target"></select></label>
      <label class="appearance-mode">出场方式 <input name="mode" maxlength="240" placeholder="例如亲自出场、回忆或转述"></label>
      <button>登记登场</button>
    </form>` : '<p>登记需要两部可用作品及至少一个角色。</p>'}</section>
    <section class="panel"><h2>AI 分析出场</h2>
      ${canAnalyze ? `<form id="appearance-analysis" class="actions">
        <label>原作角色 <select name="character">${characterOptions}</select></label>
        <label>登场剧情 <select name="story" data-character-select></select></label>
        <button type="submit" class="primary">开始分析</button>
      </form><p class="muted" id="appearance-analysis-status" role="status"></p>
      <div class="report-body" id="appearance-analysis-result"></div>` : '<p>请选择包含角色和另一部作品剧情的项目组。</p>'}
    </section>`}
    <section class="panel"><h2>登场记录</h2>${appearanceList(works, appearances)}</section>`;
  const aiForm = out.querySelector('#appearance-analysis');
  if (aiForm) bindAppearanceAnalysis(aiForm, works, chars, stories, analyze, details => save('appearances', details));
  wireCharacterFilters(out);
  const guests = out.querySelector('.appearance-list');
  if (guests) addTextFilter(guests, [...guests.children], '搜索登场记录');
  const form = out.querySelector('#appearance');
  if (!form) return;
  const update = () => {
    const original = chars[form.elements.character.value].project_id;
    form.elements.target.innerHTML = Object.entries(works)
      .filter(([id]) => id !== original).map(([id, name]) => option(id, name)).join('');
  };
  form.elements.character.onchange = update;
  update();
  bind(form, fields => {
    const char = chars[fields.get('character')];
    return save('appearances', {
      source: char.project_id, character_id: char.id, target: fields.get('target'), mode: fields.get('mode'),
    });
  });
}

function bindAppearanceAnalysis(form, works, chars, stories, analyze, save) {
  const {character, story} = form.elements;
  const button = form.querySelector('[type="submit"]');
  const status = form.parentElement.querySelector('[role="status"]');
  const result = form.parentElement.querySelector('.report-body');
  let pending = false;
  let selection = 0;

  function updateStoryOptions() {
    const origin = chars[character.value].project_id;
    const choices = stories.flatMap((item, index) => item.project_id === origin ? [] :
      [option(index, works[item.project_id] + ' · ' + item.name)]);
    story.innerHTML = choices.join('') || option('', '没有可选的跨作品剧情');
    story.disabled = !choices.length;
    story.dispatchEvent(new Event('change', {bubbles: true}));
  }

  story.onchange = () => {
    selection++;
    button.disabled = pending || !story.value;
    status.textContent = pending ? '正在等待上一次分析完成…' : '';
    result.replaceChildren();
  };
  character.onchange = updateStoryOptions;
  updateStoryOptions();
  form.onsubmit = async event => {
    event.preventDefault();
    if (pending || !story.value) return;
    const chosenCharacter = chars[character.value];
    const chosenStory = stories[story.value];
    const currentSelection = selection;
    pending = button.disabled = true;
    status.textContent = '正在分析出场时机和方式…';
    result.replaceChildren();
    try {
      const analysis = await analyze({
        source_project_id: chosenCharacter.project_id, character_id: chosenCharacter.id,
        story_project_id: chosenStory.project_id, story_id: chosenStory.id,
      });
      if (selection !== currentSelection || !form.isConnected) return;
      result.innerHTML = renderReport(analysis.summary);
      if (analysis.appears) {
        result.insertAdjacentHTML('beforeend', `<section class="appearance-confirm">
          <h3>确认登场信息</h3>
          <p>${esc(chosenCharacter.name)} · ${esc(works[chosenStory.project_id])}</p>
          ${appearanceDetails({...analysis, story_name: chosenStory.name})}
          <button type="button" class="primary" data-confirm-appearance>确认并登记</button>
        </section>`);
        const confirm = result.querySelector('[data-confirm-appearance]');
        confirm.onclick = async () => {
          if (pending || selection !== currentSelection) return;
          pending = confirm.disabled = button.disabled = true;
          status.textContent = '正在保存登场记录…';
          try {
            await save({
              source: chosenCharacter.project_id, character_id: chosenCharacter.id,
              target: chosenStory.project_id, story_id: chosenStory.id, story_revision: analysis.story_revision,
              timing: analysis.timing, mode: analysis.mode, evidence: analysis.evidence,
            });
          } catch (error) {
            status.textContent = error.message;
            confirm.disabled = false;
          } finally {
            pending = false;
            button.disabled = !story.value;
          }
        };
      } else {
        status.textContent = '未确认有可登记的出场。';
        return;
      }
      status.textContent = '';
    } catch (error) {
      status.textContent = selection === currentSelection ? error.message : '';
    } finally {
      pending = false;
      button.disabled = !story.value;
    }
  };
}

async function show() {
  const ticket = ++request;
  const view = groupView();
  const out = $('#detail');
  message('');
  updateGroupHeading(view);
  for (const [key, [selector]] of Object.entries(groupViews)) {
    const button = $(selector);
    button.classList.toggle('active', key === view);
    if (key === view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  showCanvasFrame(out, $('#canvas-workspace'), 'group', view === 'canvas' ? groupId() : undefined);
  if (view === 'canvas') return;
  out.replaceChildren();
  const base = 'groups/' + encodeURIComponent(groupId());
  const [catalog, currentProjects] = await Promise.all([
    api(base), view === 'settings' ? api('projects') : projects,
  ]);
  if (ticket !== request) return;
  projects = currentProjects;
  const {works, sources, appearances, reports} = catalog;
  currentGroup.archived = catalog.archived ?? currentGroup.archived;
  async function save(path, data) {
    await api(base + '/' + path, data);
    if (ticket === request) await show();
  }

  switch (view) {
    case 'overview':
      showOverview(out, works, save);
      break;
    case 'settings':
      showSettings(out, works, base);
      break;
    case 'analysis':
      showAnalysis(out, works, sources, reports, async refs => {
        await api(base + '/analyze', {sources: refs});
        if (ticket === request) return (await api(base)).reports;
        if (groupView() === 'analysis') await show();
        else message('分析已完成，可在分析页查看报告。');
      });
      break;
    case 'appearances':
      showAppearances(out, works, sources, appearances, save, refs => api(base + '/analyze-appearance', refs));
      break;
    case 'graph': {
      out.innerHTML = `<div class="group-graph-layout">
        <section class="panel" id="cross-work-analysis" hidden></section>
        <section class="panel"><div id="group-graph">正在读取成员作品的关系…</div></section>
      </div>`;
      const graph = out.querySelector('#group-graph');
      const analysis = out.querySelector('#cross-work-analysis');
      const groupAPI = (suffix = '', body) => api(base + '/relationships' + suffix, body);
      try {
        const [data, ...lists] = await Promise.all([
          groupAPI(), ...Object.keys(works).map(id => api('projects/' + encodeURIComponent(id) + '/relationships')),
        ]);
        if (ticket === request) {
          const chars = sources.filter(source => source.kind === 'characters');
          const memberEdges = lists.flat();
          const updateGraph = mountGroupGraph(graph, works, chars, appearances, [...memberEdges, ...data.edges]);
          if (!currentGroup.archived) {
            mountCrossWorkAnalysis(analysis, works, sources, data, groupAPI, edges => updateGraph([...memberEdges, ...edges]));
            analysis.hidden = false;
          }
        }
      } catch (error) {
        if (ticket === request) {
          graph.textContent = '读取关系失败：' + error.message;
          analysis.hidden = true;
        }
      }
      break;
    }
  }
}
async function start() {
  if (new URLSearchParams(location.search).get('view') === 'trash') {
    await showTrash();
    return;
  }
  const [groups, availableProjects] = await Promise.all([api('groups'), api('projects')]);
  projects = availableProjects;
  const id = groupId();
  const group = groups.find(item => item.id === id);
  const editor = $('#group-editor'), form = $('#create'), error = $('#group-error');
  closeOnBackdrop(editor);
  closeOnBackdrop($('#group-members-editor'));
  let editing, editOverview;

  function openEditor(item, overview = false) {
    editing = item;
    editOverview = overview;
    form.reset();
    form.elements.name.value = item?.name || '';
    form.elements.name.readOnly = Boolean(item) && !overview;
    form.elements.description.value = item?.description || '';
    $('#group-members').hidden = Boolean(item);
    if (!item) {
      $('#projects').innerHTML = memberSelect();
      if (form.elements.project) makeSearchable(form.elements.project);
    }
    $('#group-editor-title').textContent = overview ? '编辑项目组' : item ? '编辑项目组简介' : '新建项目组';
    form.querySelector('[type="submit"]').textContent = item ? '保存' : '创建项目组';
    error.textContent = '';
    editor.showModal();
  }
  $('#cancel-group').onclick = () => editor.close();
  bind(form, async fields => {
    error.textContent = '';
    const name = fields.get('name');
    const description = fields.get('description');
    const memberIds = fields.getAll('project');
    if (!editing && memberIds.length < 2) {
      throw new Error('请选择至少两部作品');
    }
    if (!editing) {
      const saved = await api('groups', {name, description, projects: memberIds});
      location.assign(groupUrl(saved.id));
      return;
    }
    const changes = editOverview ? {name, description} : {description};
    const saved = await api('groups/' + encodeURIComponent(editing.id), changes, 'PATCH');
    Object.assign(editing, saved);
    editor.close();
    if (editOverview) {
      updateGroupHeading(groupView());
      const overviewName = $('[data-group-overview-name]');
      const overviewDescription = $('[data-group-overview-description]');
      if (overviewName && overviewDescription) {
        overviewName.textContent = editing.name;
        overviewDescription.textContent = editing.description;
        overviewDescription.hidden = !editing.description;
      }
      message('项目组概览已保存。');
    } else {
      renderGroupCards(groups);
    }
  }, text => { error.textContent = text; });

  if (group) {
    currentGroup = group;
    $('#group-picker').hidden = true;
    $('.group-shell').hidden = false;
    $('#group-list-back').hidden = false;
    const toggle = $('.nav-toggle');
    toggle.onclick = () => toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'));
    for (const [view, [selector]] of Object.entries(groupViews)) {
      $(selector).onclick = () => { location.hash = view === 'overview' ? '' : view; };
    }
    $('#detail').addEventListener('click', event => {
      if (event.target.closest('[data-edit-group-overview]')) openEditor(currentGroup, true);
    });
    window.addEventListener('hashchange', () => show().catch(error => message(error.message)));
    await show();
    return;
  }
  if (id) {
    history.replaceState(null, '', '/groups.html');
    message('该项目组不存在。');
  }
  renderGroupCards(groups);
  $('#group-search').oninput = () => renderGroupCards(groups);
  api('groups/trash').then(recoverable => {
    $('#recover-groups').hidden = !recoverable.length;
  }).catch(err => message(err.message));
  const create = $('#new-group');
  create.disabled = false;
  create.onclick = () => openEditor(null);
  $('#group-cards').onclick = event => {
    const id = event.target.closest('[data-edit-group]')?.dataset.editGroup;
    if (id) openEditor(groups.find(group => group.id === id));
  };
}
start().catch(e=>message(e.message));
