import { api, esc, notify, state } from './app.js';
import { textDiff } from './text-diff.js';

let active;
const form = () => document.querySelector('#editor-form');
const values = () => [...new FormData(form()).entries()];

export function readDraft(key) {
  try { return JSON.parse(localStorage.getItem(key)); } catch { return null; }
}
export function storeDraft(key, value) {
  try {
    if (value) localStorage.setItem(key, JSON.stringify(value));
    else localStorage.removeItem(key);
  } catch { notify('浏览器存储空间不足，草稿未写入，请保留窗口。'); }
}

export function protectForm(project, kind, id, record, generated = false) {
  const key = 'll-draft:' + [project,kind,id || 'new'].join(':');
  const original = JSON.stringify(values());
  const saved = readDraft(key);
  const draft = active = {key, project, revision: record.revision, dirty: generated, owner:crypto.randomUUID()};
  if (saved && confirm('发现未提交的本地草稿，恢复到编辑区？取消将保留当前内容。')) {
    const fields = new URLSearchParams(saved.values);
    draft.revision = saved.revision;
    draft.owner = saved.owner || draft.owner;
    for (const input of form().elements) {
      if (!input.name) continue;
      const editor = input.closest('ll-rich-editor');
      if (input.type === 'checkbox') input.checked = fields.getAll(input.name).includes(input.value);
      else if (fields.has(input.name)) (editor || input).value = fields.get(input.name);
    }
  }
  const save = () => {
    const entries = values();
    draft.dirty = generated || JSON.stringify(entries) !== original;
    if (draft.dirty) storeDraft(key,{values:entries,revision:draft.revision,owner:draft.owner});
    else if (readDraft(key)?.owner===draft.owner) storeDraft(key,null);
  };
  form().oninput = form().onchange = save;
  save();
}
export function finishDraft(submitted = false) {
  if (!active) return true;
  if (active.dirty && !submitted && !confirm('尚有未保存的修改。关闭后保留本地草稿，下次打开时可恢复。')) return false;
  if (submitted && readDraft(active.key)?.owner===active.owner) storeDraft(active.key, null);
  active = null;
  form().oninput = form().onchange = null;
  return true;
}
window.addEventListener('beforeunload', e => {
  if (!active?.dirty) return;
  e.preventDefault();
  e.returnValue = true;
});

export function diffMarkup(before, after) {
  return textDiff(before, after).parts.map(({type,text}) => {
    const tag = {add:'ins',remove:'del'}[type];
    return tag ? `<${tag}>${esc(text)}</${tag}>` : esc(text);
  }).join('');
}
export async function submitEntity(path, id, data, labels) {
  const draft = active;
  if (draft.project !== state.project?.id) throw Error('项目已切换，请重新打开编辑器');
  const url = '/projects/' + encodeURIComponent(draft.project) + path;
  const conflict = form().querySelector('#conflict');
  if (conflict && !conflict.querySelector('input').checked) throw Error('请先核对差异并确认覆盖。');
  if (id) data.revision = conflict ? draft.retryRevision : draft.revision;
  try {
    return await api(url, id ? 'PATCH' : 'POST', data);
  } catch (error) {
    if (!id || error.status !== 409) throw error;
    const latest = await api(url);
    if (active !== draft || latest.revision === data.revision) throw error;
    draft.retryRevision = latest.revision;
    const display = value => typeof value === 'object' ? JSON.stringify(value,null,2) : String(value ?? '');
    const changes = Object.keys(data).filter(k => k !== 'revision' && display(data[k]) !== display(latest[k]));
    conflict?.remove();
    const panel = document.createElement('section');
    panel.id = 'conflict';
    panel.className = 'panel story-diff';
    panel.innerHTML = '<h3>已保存版本 ' + latest.revision + ' 与本地草稿</h3><p>删除线为已保存内容，下划线为草稿。可继续编辑下方表单。</p>' +
      changes.map(k => '<h4>' + esc(labels[k] || k) + '</h4><div class="prose">' + diffMarkup(display(latest[k]),display(data[k])) + '</div>').join('') +
      '<label><input type="checkbox"> 已核对，允许用当前草稿覆盖上述版本</label>';
    document.querySelector('#editor-fields').prepend(panel);
    panel.scrollIntoView();
    throw Error('档案已更新，本地输入已保留。请比较后再保存。');
  }
}
