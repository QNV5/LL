import './relationship-canvas.js';
import { makeSearchable, wireCharacterFilters } from './character-filter.js';
import { escapeCardText as esc } from './project-card.js';

const times = {current: '当前', past: '过去', future: '未来', unknown: '未定'};
const states = {pending: '待审核', accepted: '已确认', rejected: '已拒绝', superseded: '已失效'};

function choices(items, current) {
  return Object.entries(items).map(([value, label]) =>
    `<option value="${esc(value)}"${value === current ? ' selected' : ''}>${esc(label)}</option>`
  ).join('');
}

export function mountCrossWorkAnalysis(container, works, sources, data, api, refreshGraph) {
  const characters = sources.filter(source => source.kind === 'characters');
  if (new Set(characters.map(character => character.project_id)).size < 2) {
    container.innerHTML = '<h2>图谱分析</h2><p class="muted">至少需要两部作品各有一位角色。</p>';
    return;
  }
  const storyRows = sources.filter(source => source.kind === 'stories');
  const names = items => Object.fromEntries(items.map(item => [item.id, works[item.project_id] + ' · ' + item.name]));
  const people = names(characters);
  container.innerHTML = `<h2>图谱分析</h2>
    <form class="cross-work-analysis-form">
      <label class="field">角色<select name="characters" multiple>${choices(people)}</select></label>
      ${storyRows.length ? `<label class="field">剧情（可选）<select name="stories" multiple>${choices(names(storyRows))}</select></label>` : ''}
      <label class="field graph-analysis-mode">分析方式<select name="mode">
        <option value="offline">离线规则</option><option value="cloud">已配置的 AI 接口</option>
      </select></label>
      <button type="submit" class="primary">开始分析</button>
    </form>
    <p class="muted">请选择来自至少两部作品的角色。使用 AI 接口时会发送所选角色的公开档案和所选剧情。</p>
    <p role="status" class="cross-work-status"></p>
    <label class="field">建议状态<select class="cross-work-filter">${choices({'': '全部', ...states}, 'pending')}</select></label>
    <div class="row-list cross-work-suggestions"></div>`;
  const form = container.querySelector('form');
  const status = container.querySelector('[role="status"]');
  const filter = container.querySelector('.cross-work-filter');
  const list = container.querySelector('.cross-work-suggestions');
  for (const select of form.querySelectorAll('select[multiple]')) makeSearchable(select);
  const worksByPerson = new Map(characters.map(character => [character.id, character.project_id]));
  let busy = false;
  async function run(button, action) {
    if (busy) return;
    busy = button.disabled = true;
    try {
      await action();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = button.disabled = false;
    }
  }
  async function reload() {
    data = await api();
    draw();
    refreshGraph(data.edges);
  }
  form.onsubmit = event => {
    event.preventDefault();
    void run(event.submitter || form.querySelector('button[type="submit"]'), async () => {
      const values = new FormData(form);
      const selected = values.getAll('characters');
      if (new Set(selected.map(id => worksByPerson.get(id))).size < 2) {
        throw new Error('请选择来自至少两部作品的角色');
      }
      status.textContent = '正在分析跨作品关系…';
      const {count} = await api('/analyze', {
        characters: selected, stories: values.getAll('stories'), mode: values.get('mode'),
      });
      filter.value = 'pending';
      await reload();
      status.textContent = count ? `新增 ${count} 条待审核建议。` : '没有新的关系建议。';
    });
  };
  function draw() {
    const matches = data.suggestions.filter(row => !filter.value || row.status === filter.value);
    list.innerHTML = matches.map(row => `<article class="panel">
      <div class="bar"><h3>${esc(people[row.source_id])} ${row.symmetric ? '↔' : '→'} ${esc(people[row.target_id])}</h3>
        <span class="chip">${states[row.status]}</span></div>
      <p class="muted">${esc(row.type_label)} · ${times[row.temporal_status]} · 强度 ${row.strength} / 5</p>
      <p class="prose">${esc(row.description)}</p>
      <blockquote class="prose">${esc(row.evidence.quote)}</blockquote>
      <small class="muted">${esc(row.evidence.work)} · ${esc(row.evidence.name)}（版本 ${row.evidence.revision}）</small>
      ${row.status === 'pending' ? `<form class="cross-work-review" data-suggestion="${esc(row.id)}">
        <label class="field">关系类型<select name="type">${choices(data.types, row.type)}</select></label>
        <label class="field">时间状态<select name="temporal_status">${choices(times, row.temporal_status)}</select></label>
        <label class="field">强度（1–5）<input name="strength" type="number" min="1" max="5" required value="${row.strength}"></label>
        <label class="field cross-work-description">关系描述<textarea name="description" maxlength="4000">${esc(row.description)}</textarea></label>
        <div class="actions"><button type="submit" class="primary">审核并确认</button><button type="button" data-reject>拒绝建议</button></div>
      </form>` : ''}
    </article>`).join('') || '<p class="muted">暂无符合条件的关系建议。</p>';
    for (const review of list.querySelectorAll('form')) {
      const path = '/' + encodeURIComponent(review.dataset.suggestion);
      review.onsubmit = event => {
        event.preventDefault();
        const values = Object.fromEntries(new FormData(review));
        values.strength = Number(values.strength);
        void run(event.submitter || review.querySelector('button[type="submit"]'), async () => {
          await api(path + '/accept', values);
          await reload();
          status.textContent = '关系已确认并加入图谱。';
        });
      };
      const reject = review.querySelector('[data-reject]');
      reject.onclick = () => run(reject, async () => {
        await api(path + '/reject', {});
        await reload();
        status.textContent = '已拒绝建议。';
      });
    }
  }
  filter.onchange = draw;
  draw();
}

export function mountGroupGraph(container, works, characters, appearances, edges) {
  const people = new Map(characters.map(person => [person.id, person]));
  const guestWorks = new Map();
  for (const appearance of appearances) {
    const titles = guestWorks.get(appearance.character_id) || [];
    titles.push(works[appearance.target]);
    guestWorks.set(appearance.character_id, titles);
  }
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  let validEdges = [];
  const selector = element('select');
  selector.append(new Option('全部角色', ''));
  for (const person of characters) selector.append(new Option(person.name + ' · ' + works[person.project_id], person.id));
  const label = element('label', '聚焦角色 ');
  label.append(selector);
  const plot = element('div', '', 'group-network');
  function draw() {
    const edges = validEdges.filter(e => (!selector.value || [e.source_id,e.target_id].includes(selector.value)) &&
      (!types.value || e.type === types.value) && (!time.value || e.temporal_status === time.value));
    const ids = new Set([selector.value, ...edges.flatMap(e => [e.source_id,e.target_id])]);
    const nodes = characters.filter(n => !selector.value || ids.has(n.id)).map(n => ({
      ...n, work: works[n.project_id], guest: (guestWorks.get(n.id) || []).map(title => `登场于《${title}》`).join('、')
    }));
    const view = document.createElement('relationship-canvas');
    view.dataset.graph = JSON.stringify({groupByWork: true, nodes, edges: edges.map(e => ({...e, work: works[e.project_id]}))});
    plot.replaceChildren(view);
  }
  const types = element('select'), time = element('select');
  const typeLabel = element('label', '关系类型 ');
  const timeLabel = element('label', '时间状态 ');
  typeLabel.append(types);
  timeLabel.append(time);
  time.innerHTML = choices({'': '全部状态', ...times});
  const toolbar = element('div', '', 'toolbar');
  toolbar.append(label, typeLabel, timeLabel);
  container.replaceChildren(toolbar, plot);
  selector.dataset.characterSelect = '';
  wireCharacterFilters(container);
  selector.onchange = types.onchange = time.onchange = draw;
  function update(newEdges) {
    validEdges = newEdges.filter(edge => people.has(edge.source_id) && people.has(edge.target_id));
    const labels = Object.fromEntries(validEdges.map(edge => [edge.type, edge.type_label]));
    types.innerHTML = choices({'': '全部类型', ...labels}, types.value);
    draw();
  }
  update(edges);
  return update;
}
