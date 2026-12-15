import { api, btn, esc, field, modal, notify, register, seg, state } from './app.js';

export function skillPanel(project) {
  return `<section class="panel skill-panel">
    <h2>Skill 模板</h2>
    <p>为「${esc(project.name)}」单独设置 AI 的使用场景和指令。解压 ZIP 后，将包含 SKILL.md 的整个文件夹导入支持 Skill 的程序。</p>
    <form action="/api/projects/${seg(project.id)}/skill/export" method="get">
      <label class="skill-include"><input type="checkbox" name="knowledge" value="1" aria-describedby="skill-scope"> 附带项目知识库</label>
      <p class="muted" id="skill-scope">默认只导出模板，可配合 MCP 使用。勾选后会附带项目简介、世界观、角色、剧情全文、正式关系和时间线，排除角色私密备注。资料更新后需重新导出。</p>
      <div class="actions">${btn(project.archived ? '查看模板' : '编辑模板', 'edit-skill', project.id)}
        <button type="submit" class="primary">导出 Skill</button></div>
    </form>
    <h3>外部 Skill</h3>
    <p>导入其他程序的 SKILL.md 或 ZIP，供本项目的对话使用。</p>
    ${btn(project.archived ? '查看外部 Skill' : '导入与管理 Skill', 'external-skills')}
  </section>`;
}

export function bindSkill() {
  register('edit-skill', async id => {
    const endpoint = `/projects/${seg(id)}/skill`;
    const skill = await api(endpoint);
    const project = state.project;
    if (project?.id !== id || state.area !== 'settings') return;
    const mode = project.archived ? 'readonly' : 'required';
    const save = async form => {
      await api(endpoint, 'PATCH', { revision: skill.revision, ...Object.fromEntries(form) });
      notify('已保存本项目的 Skill 模板');
    };
    modal('Skill 模板', `<div class="skill-editor">
      <p><strong>${esc(project.name)}</strong> · <span id="skill-status">${skill.customized ? '自定义模板' : '默认模板'}</span></p>
      ${field('description', '使用场景 · 何时调用这个 Skill', skill.description, 'textarea', `rows="3" maxlength="1024" ${mode}`)}
      ${field('instructions', '项目指令 · Markdown', skill.instructions, 'textarea', `rows="10" maxlength="32000" ${mode}`)}
      <p class="muted">导出时会自动添加资料查阅方法。以上内容会完整写入 SKILL.md，请勿填写密钥等敏感信息。</p>
      ${project.archived ? '' : '<button type="button" id="skill-defaults">恢复默认模板</button>'}
    </div>`, project.archived ? null : save, '保存模板');
    if (project.archived) return;
    const editor = document.querySelector('.skill-editor');
    const status = editor.querySelector('#skill-status');
    editor.oninput = () => { status.textContent = '修改后请保存'; };
    editor.querySelector('#skill-defaults').onclick = () => {
      for (const [name, text] of Object.entries(skill.defaults)) {
        editor.querySelector(`[name="${name}"]`).value = text;
      }
      status.textContent = '默认模板（保存后生效）';
    };
  });
}
