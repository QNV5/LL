import { api, btn, esc, field, modal, notify, pathFor, register, seg, state } from './app.js';

export function bindAddons() {
  register('external-skills', () => manageSkills());
  register('external-mcp', () => manageMcp());
}

function report(error) {
  document.querySelector('#form-error').textContent = error.message;
}

async function manageSkills() {
  const project = state.project;
  const endpoint = pathFor('/skills');
  const list = await api(endpoint);
  if (project !== state.project) return;
  modal('导入与管理 Skill', `<p>仅在「${esc(project.name)}」中使用。导入后，在对话输入框上方勾选需要的 Skill。</p>
    ${list.map(s => `<section class="addon-item"><strong>${esc(s.name)}</strong><p>${esc(s.description)}</p>
      <div class="actions"><small>${s.files} 份参考文件</small><button type="button" data-read="${esc(s.id)}">查看指令</button>
      ${project.archived ? '' : `<button type="button" class="danger" data-remove="${esc(s.id)}">移除</button>`}</div></section>`).join('') || '<p class="muted">尚未导入 Skill。</p>'}
    ${project.archived ? '' : `<label class="field">SKILL.md 或 ZIP · 最多 8 MiB<input required type="file" name="skill" accept=".md,.zip"></label>
      <small>从可信来源导入。仅读取 UTF-8 指令和 references/ 下的文本，不执行脚本。选用时会向模型发送指令和参考片段。</small>`}`,
    project.archived ? null : async form => {
      const file = form.get('skill');
      if (!file.size || file.size > 8 * 1024 * 1024) throw new Error('文件应为 1 字节至 8 MiB');
      const added = await api(endpoint, 'POST', file);
      notify(`已导入 ${added.name}，包含 ${added.files} 份参考文件`);
      if (project === state.project) document.querySelector('.agent-composer')?.dispatchEvent(new Event('skills-update'));
    }, '导入 Skill');
  const editor = document.querySelector('#editor-fields');
  editor.querySelectorAll('[data-read]').forEach(button => {
    button.onclick = async () => {
      try {
        const item = await api(`${endpoint}/${seg(button.dataset.read)}`);
        if (!button.isConnected) return;
        modal(item.name, `<p>${esc(item.description)}</p><pre class="addon-preview">${esc(item.instructions)}</pre>
          ${item.files ? `<details><summary>参考文件 · ${item.files}</summary><pre class="addon-preview">${esc(item.documents.join('\n'))}</pre></details>` : ''}
          ${btn('返回列表', 'external-skills')}`);
      } catch (error) { report(error); }
    };
  });
  wireRemove(endpoint, 'Skill', async () => {
    document.querySelector('.agent-composer')?.dispatchEvent(new Event('skills-update'));
    await manageSkills();
  });
}

function wireRemove(endpoint, title, reload) {
  document.querySelectorAll('#editor-fields [data-remove]').forEach(button => {
    button.onclick = async () => {
      if (!confirm(`从本项目移除这个${title}？`)) return;
      try {
        await api(`${endpoint}/${seg(button.dataset.remove)}`, 'DELETE');
        if (button.isConnected) await reload();
      } catch (error) { report(error); }
    };
  });
}

export async function manageMcp(attach) {
  const project = state.project;
  const endpoint = pathFor('/mcp');
  const servers = await api(endpoint);
  if (project !== state.project) return;
  modal('外部 MCP 服务', `<p>选择可信的 Streamable HTTP 服务。仅发送手动填写的工具参数，不会自动传送档案或对话。</p>
    ${servers.map((s, n) => `<section class="addon-item"><strong>${esc(s.name)}</strong><p>${esc(s.url)}</p>
      <div class="actions"><button type="button" data-connect="${n}">${attach ? '选择工具' : '查看工具'}</button>
      ${project.archived ? '' : `<button type="button" class="danger" data-remove="${esc(s.id)}">移除</button>`}</div></section>`).join('') || '<p class="muted">尚未添加服务。</p>'}
    ${project.archived ? '' : `<h3>添加服务</h3>${field('name', '名称', '', 'text', 'required maxlength="80"')}
      ${field('url', '服务地址 · 远程使用 HTTPS，本机可用 HTTP', '', 'url', 'required placeholder="https://example.org/mcp"')}`}`,
    project.archived ? null : async form => {
      await api(endpoint, 'POST', Object.fromEntries(form));
      notify('已添加服务');
      if (attach && project === state.project) setTimeout(() => manageMcp(attach).catch(notifyError), 0);
    }, '添加服务');
  wireRemove(endpoint, '服务', () => manageMcp(attach));
  document.querySelectorAll('#editor-fields [data-connect]').forEach(button => {
    button.onclick = () => connect(servers[button.dataset.connect], endpoint, attach);
  });
}

function notifyError(error) { notify(error.message); }

function connect(server, endpoint, attach) {
  const url = `${endpoint}/${seg(server.id)}`;
  modal(`连接 · ${server.name}`, `<p class="prose">${esc(server.url)}</p>
    ${field('token', 'Bearer 令牌（可选，仅本次连接使用）', '', 'password', 'autocomplete="off" maxlength="4096"')}
    <button type="button" id="discover-tools">读取工具列表</button><div id="mcp-picker"></div>`);
  const discover = document.querySelector('#discover-tools');
  const picker = document.querySelector('#mcp-picker');
  const tokenField = document.querySelector('#editor-fields [name=token]');
  const dialog = document.querySelector('#editor');
  dialog.addEventListener('close', () => {
    tokenField.value = '';
    picker.replaceChildren();
    discover.onclick = null;
  }, { once: true });
  const clear = () => { document.querySelector('#form-error').textContent = ''; picker.replaceChildren(); };
  tokenField.oninput = clear;
  discover.onclick = async () => {
    const token = tokenField.value.trim();
    clear();
    discover.disabled = tokenField.disabled = true;
    try {
      const { tools } = await api(url + '/tools', 'POST', { token });
      if (!picker.isConnected || !dialog.open) return;
      if (!tools.length) throw new Error('该服务未提供工具');
      picker.innerHTML = `<label class="field">工具<select>${tools.map((t, n) => `<option value="${n}">${esc(t.name)}</option>`).join('')}</select></label>
        <p class="prose"></p><details><summary>参数格式</summary><pre class="addon-preview"></pre></details><div class="tool-params"></div>`;
      const select = picker.querySelector('select');
      select.onchange = () => {
        const tool = tools[select.value];
        picker.querySelector('p').textContent = tool.description || '';
        picker.querySelector('pre').textContent = JSON.stringify(tool.inputSchema, null, 2);
        if (attach) toolForm(picker, url, token, server.name, tool, attach);
      };
      select.onchange();
    } catch (error) { if (picker.isConnected) report(error); }
    finally { discover.disabled = tokenField.disabled = false; }
  };
}

function toolForm(picker, url, token, server, tool, attach) {
  const target = picker.querySelector('.tool-params');
  const initial = Object.fromEntries((tool.inputSchema?.required instanceof Array ? tool.inputSchema.required : [])
    .map(key => [key, tool.inputSchema.properties?.[key]?.default ?? '']));
  target.innerHTML = `${field('arguments', '工具参数 · JSON 对象', JSON.stringify(initial, null, 2), 'textarea', 'rows="4"')}
    <p class="muted">工具可能修改外部数据。核对参数后再执行，结果预览通过后可带入本轮。</p>
    <button type="button" id="run-tool">确认调用</button><div class="tool-result"></div>`;
  const run = target.querySelector('#run-tool');
  const result = target.querySelector('.tool-result');
  run.onclick = async () => {
    run.disabled = true;
    result.replaceChildren();
    document.querySelector('#form-error').textContent = '';
    try {
      const args = JSON.parse(target.querySelector('textarea').value);
      const response = await api(url + '/call', 'POST', { token, name: tool.name, arguments: args });
      if (!run.isConnected) return;
      result.innerHTML = `<pre class="addon-preview">${esc(response.text)}</pre>${response.truncated ? '<p>仅保留前 12000 字。</p>' : ''}
        <button type="button" class="primary">加入本轮对话</button>`;
      result.querySelector('button').onclick = () => {
        attach({ name: `${server} · ${tool.name}`, text: response.text });
        document.querySelector('#editor').close();
      };
    } catch (error) { if (run.isConnected) report(error instanceof SyntaxError ? new Error('请检查 JSON 参数格式') : error); }
    finally { run.disabled = false; }
  };
}
