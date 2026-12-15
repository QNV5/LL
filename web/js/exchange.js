const byId = id => document.getElementById(id);
const report = message => { byId('feedback').textContent = message; };
const group = new URLSearchParams(location.search).get('group');
const collection = group === null ? 'projects' : 'groups';
const importPath = group === null ? '/api/import/' : '/api/groups/import/';
if (group !== null) {
  document.title = '项目组资料包导入导出 · 莲怜档案';
  document.querySelector('h1').textContent = '项目组资料包导入导出';
  document.querySelector('.exchange-intro').textContent = '导出项目组及成员作品，或从资料包创建独立副本。';
  const headings = document.querySelectorAll('.exchange-cards h2');
  headings[0].textContent = '打包项目组';
  headings[1].textContent = '从资料包创建项目组';
  headings[0].nextElementSibling.textContent = '包含成员作品、跨作品登场记录、分析报告、已确认关系与画布。';
  headings[1].nextElementSibling.textContent = '预览后确认导入，项目组和成员作品将创建为独立副本。';
  const back = document.querySelector('.head-action');
  back.href = group ? '/groups.html?group=' + encodeURIComponent(group) + '#settings' : '/groups.html';
  back.textContent = group ? '返回项目组设置' : '返回项目组';
  document.querySelector('label[for="projects"]').firstChild.textContent = '选择项目组';
}
let verified;
async function call(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '操作失败');
  return data;
}
try {
  const projects = await call('/api/' + collection);
  for (const project of projects) byId('projects').add(new Option(project.name, project.id));
  if (projects.some(project => project.id === group)) byId('projects').value = group;
  byId('download').disabled = !projects.length;
} catch (error) { report(error.message); }
byId('download').onclick = () => { location.href = '/api/' + collection + '/' + encodeURIComponent(byId('projects').value) + '/export'; };
byId('file').onchange = () => { verified = null; byId('commit').disabled = true; byId('summary').textContent = ''; report(''); };
byId('preview').onclick = async () => {
  const file = byId('file').files[0]; if (!file) return report('请选择 ZIP 资料包');
  byId('commit').disabled = true; verified = null; report('正在读取清单…');
  try {
    const m = await call(importPath + 'preview', {method:'POST', body:file});
    if (byId('file').files[0] !== file) return;
    byId('summary').textContent = group === null
      ? `${m.name} · ${m.characters} 个角色、${m.stories} 条剧情、${m.assets} 项媒体、${m.relations} 条正式关系、${m.timeline} 个事件、${m.canvases} 个画布`
      : `${m.name} · ${m.works} 部作品、${m.appearances} 条登场记录、${m.reports} 份报告、${m.relations} 条跨作品关系、组内画布 ${m.canvases.length} 个 ${m.canvases.join("、")}`;
    verified = file; byId('commit').disabled = false; report('');
  } catch (error) { report(error.message); }
};
byId('commit').onclick = async () => {
  if (!verified) return;
  byId('commit').disabled = true; report('正在导入…');
  try {
    const p = await call(importPath + 'commit', {method:'POST', body:verified});
    byId('projects').add(new Option(p.name, p.id)); byId('download').disabled = false; verified = null;
    report(group === null ? `已创建项目「${p.name}」，返回工作区即可浏览。` : `已创建项目组「${p.name}」。`);
    byId('feedback').append(' 已核对 ' + p.counts.canvases + ' 个画布' + (group===null?'、'+p.counts.timeline+' 个事件。':'。'));
    if (group !== null) {
      const open = document.createElement('a');
      open.href = '/groups.html?group=' + encodeURIComponent(p.id);
      open.textContent = '打开新项目组';
      byId('feedback').append(' ', open);
    }
  } catch (error) { report(error.message); byId('commit').disabled = false; }
};
