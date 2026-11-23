const byId = id => document.getElementById(id);
const report = message => { byId('feedback').textContent = message; };
let verified;
async function call(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || '操作失败');
  return data;
}
try {
  const projects = await call('/api/projects');
  for (const project of projects) byId('projects').add(new Option(project.name, project.id));
  byId('download').disabled = !projects.length;
} catch (error) { report(error.message); }
byId('download').onclick = () => { location.href = '/api/projects/' + encodeURIComponent(byId('projects').value) + '/export'; };
byId('file').onchange = () => { verified = null; byId('commit').disabled = true; byId('summary').textContent = ''; report(''); };
byId('preview').onclick = async () => {
  const file = byId('file').files[0]; if (!file) return report('请选择 ZIP 资料包');
  byId('commit').disabled = true; verified = null; report('正在读取清单…');
  try {
    const m = await call('/api/import/preview', {method:'POST', body:file});
    if (byId('file').files[0] !== file) return;
    byId('summary').textContent = `${m.name} · ${m.characters} 个角色、${m.stories} 条剧情、${m.assets} 项媒体、${m.relations} 条正式关系`;
    verified = file; byId('commit').disabled = false; report('');
  } catch (error) { report(error.message); }
};
byId('commit').onclick = async () => {
  if (!verified) return;
  byId('commit').disabled = true; report('正在导入…');
  try {
    const p = await call('/api/import/commit', {method:'POST', body:verified});
    byId('projects').add(new Option(p.name, p.id)); byId('download').disabled = false; verified = null;
    report(`已创建项目「${p.name}」，返回工作区即可浏览。`);
  } catch (error) { report(error.message); byId('commit').disabled = false; }
};
