import { projectCard, escapeCardText as esc, showCardCovers } from './project-card.js';

const $ = selector => document.querySelector(selector);
let projects = [], editing;
async function api(path, method = 'GET', body) {
  const response = await fetch('/api' + path, {method, ...(body ? {headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {})});
  const data = await response.json();
  if (!response.ok) throw Error(data.message || data.error || '操作失败');
  return data;
}
function render() {
  const term = $('#project-search').value.trim().toLocaleLowerCase();
  const rows = projects.filter(p => [p.name,p.description,p.type].join(' ').toLocaleLowerCase().includes(term));
  const cards = $('#project-cards');
  cards.innerHTML = rows.map(p => {
    const href = `/archive.html#${encodeURIComponent(p.id)}/characters`;
    return projectCard({
      name: p.name, cover: p.cover_url, description: p.description || '尚未填写项目简介', href,
      metadata: `<div class="actions"><span class="muted">${esc(p.type || '其他')}</span>${p.archived ? '<small>已归档</small>' : ''}</div>`,
      summary: `${p.character_count} 个角色 · ${p.story_count} 条剧情`,
      actions: `<a class="button primary" href="${href}">打开项目</a>${!p.archived ? `<button data-edit="${esc(p.id)}">编辑名称与简介</button>` : ''}`,
    });
  }).join('') || '<div class="empty"><h2>暂无项目</h2><p>新建项目开始创作，或导入已有资料包。</p></div>';
  showCardCovers(cards);
}
async function load() { projects = await api('/projects'); render(); }
function edit(project) {
  editing = project;
  const form = $('#project-form'); form.reset();
  for (const key of ['name','type','description']) form.elements[key].value = project?.[key] || '';
  $('#project-error').textContent = '';
  $('#project-editor-title').textContent = project ? '编辑项目名称与简介' : '新建项目';
  $('#project-editor').showModal();
}
$('#new-project').onclick = () => edit(null);
$('#cancel-project').onclick = () => $('#project-editor').close();
$('#project-search').oninput = render;
$('#project-cards').onclick = e => { const id = e.target.closest('[data-edit]')?.dataset.edit; if (id) edit(projects.find(p => p.id === id)); };
$('#project-form').onsubmit = async e => {
  e.preventDefault(); const button = $('#save-project'); if (button.disabled) return; button.disabled = true;
  try {
    const data = Object.fromEntries(new FormData(e.target));
    await api('/projects' + (editing ? '/' + encodeURIComponent(editing.id) : ''),editing ? 'PATCH' : 'POST',data);
    await load(); $('#project-editor').close();
  } catch (err) { $('#project-error').textContent = err.message; }
  finally { button.disabled = false; }
};
try { await load(); } catch (err) { $('#feedback').textContent = err.message; }
