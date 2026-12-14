import { api, btn, esc, go, heading, modal, notify, pathFor, register, seg, state } from './app.js';

const sessions = new Map();
const names = { characters: '角色', stories: '剧情', relationships: '关系', timeline: '时间线' };
const routes = { characters: 'char', stories: 'story', relationships: 'nav', timeline: 'nav' };

function session(project) {
  if (!sessions.has(project)) {
    const key = `archive-agent:${project}`;
    let turns = [];
    try {
      const saved = JSON.parse(sessionStorage.getItem(key));
      if (Array.isArray(saved)) turns = saved;
    } catch {}
    sessions.set(project, { key, turns, draft: '', pending: '', error: '' });
  }
  return sessions.get(project);
}

function save(chat) {
  chat.turns = chat.turns.slice(-30);
  try {
    if (chat.turns.length) sessionStorage.setItem(chat.key, JSON.stringify(chat.turns));
    else sessionStorage.removeItem(chat.key);
  } catch { notify('浏览器无法保存对话，刷新后可能丢失记录'); }
}

export function bindAgent() {
  register('agent-character', id => go('agent', id, 'characters'));
  register('agent-story', id => go('agent', id, 'stories'));
  register('agent-mcp', async () => {
    const project = state.project;
    const { mcp } = await api(pathFor('/agent'));
    if (project !== state.project) return;
    modal('连接外部 AI · MCP', `
      <p>将下面的配置合并到同机 MCP 客户端的配置文件，重启连接后即可检索「${esc(project.name)}」。</p>
      <p class="muted">仅授权此项目的简介、角色、剧情、正式关系和时间线。工具只读，排除私密备注和回收站。客户端可能将结果发送给它的模型，请只连接可信客户端。</p>
      <label class="field">stdio 配置<textarea id="agent-config" rows="12" readonly>${esc(JSON.stringify(mcp, null, 2))}</textarea></label>
      <div class="actions"><button type="button" id="copy-agent-config">复制配置</button><small>移除配置并断开连接可停止共享。</small></div>`);
    const config = document.querySelector('#agent-config');
    document.querySelector('#copy-agent-config').onclick = async event => {
      const button = event.currentTarget;
      try {
        await navigator.clipboard.writeText(config.value);
        button.textContent = '已复制';
      } catch {
        config.select();
        button.textContent = '已选中，请手动复制';
      }
    };
  });
}

export async function agentPage() {
  const project = state.project;
  const kind = state.tab;
  const focused = state.id && ['characters', 'stories'].includes(kind);
  const query = focused ? `?kind=${kind}&id=${seg(state.id)}` : '';
  const { configured, model, focus } = await api(pathFor('/agent' + query));
  const missing = focused && !focus;
  return heading('Agent 对话', btn('MCP 接入', 'agent-mcp') + '<button id="clear-agent" type="button">清空对话</button>') + `
    <section class="panel agent-panel" aria-label="项目对话">
      <div class="agent-bar"><strong>${esc(project.name)} · 项目知识库</strong>
        ${configured ? `<small>${esc(model)}</small>` : btn('配置文本接口', 'ai-settings', '', 'primary')}</div>
      <div class="agent-log" role="log" aria-label="对话记录" aria-live="polite" tabindex="0"></div>
      <form class="agent-composer" data-configured="${configured && !missing}">
        ${focused ? `<div class="actions agent-focus">${missing ? '所选资料已不可用，请移除后再提问。' : `优先参考${names[kind]} · ${esc(focus)}`} ${btn('移除', 'nav', 'agent')}</div>` : ''}
        <textarea aria-label="提问" name="message" maxlength="4000" rows="3" required placeholder="${configured ? '向当前项目提问，Ctrl / ⌘ + Enter 发送' : '请先配置文本接口，再开始对话'}"></textarea>
        <p class="agent-error" role="alert"></p>
        <div class="agent-bar"><small>发送时，文本模型将收到问题、最近最多 6 轮对话、项目简介和检索片段。记录仅保留在当前标签页。</small>
          <button class="primary" type="submit">发送</button></div>
      </form>
    </section>`;
}

function message(author, content) {
  return `<div class="agent-message ${author === '我' ? 'mine' : ''}"><strong>${author}</strong><p class="prose">${esc(content)}</p></div>`;
}

function references(sources) {
  if (!sources.length) return '<small>本轮未检索到相关资料</small>';
  return `<div class="agent-sources actions"><small>本轮参考</small>${sources.map((source, index) => {
    const action = routes[source.kind];
    const id = action === 'nav' ? (source.kind === 'timeline' ? 'timeline' : 'relations') : source.id;
    return btn(`[${index + 1}] ${names[source.kind]} · ${source.title} · v${source.revision}`, action, id);
  }).join('')}</div>`;
}

export function wireAgent() {
  const form = document.querySelector('.agent-composer');
  if (!form) return;
  const projectId = state.project.id;
  const chat = session(projectId);
  const endpoint = pathFor('/agent');
  const focus = form.querySelector('.agent-focus') ? { kind: state.tab, id: state.id } : null;
  const log = document.querySelector('.agent-log');
  const clear = document.querySelector('#clear-agent');
  const input = form.elements.message;
  const send = form.querySelector('[type=submit]');
  const examples = focus ? ['概括这份资料的关键设定', '有哪些值得继续展开的线索？'] :
    ['整理项目中的主要角色', '梳理已有的角色关系', '概括时间线中的关键事件'];

  function draw() {
    if (!form.isConnected) return;
    log.innerHTML = chat.turns.map(turn => `<article>${message('我', turn.question)}${message('Agent', turn.reply)}${references(turn.sources)}</article>`).join('') +
      (chat.pending ? `${message('我', chat.pending)}<p class="muted">正在查阅档案并生成回答…</p>` : '');
    if (!log.children.length) {
      log.innerHTML = `<div class="agent-welcome"><h2>想了解哪段故事？</h2><p class="muted">可以直接提到角色名、地点或剧情标题，回答下方会列出参考资料。</p>
        <div class="actions">${examples.map(text => `<button type="button">${text}</button>`).join('')}</div></div>`;
    }
    log.scrollTop = log.scrollHeight;
    input.value = chat.draft;
    input.disabled = !!chat.pending;
    clear.disabled = !!chat.pending || !chat.turns.length;
    send.disabled = !!chat.pending || form.dataset.configured !== 'true';
    send.textContent = chat.pending ? '生成中…' : '发送';
    form.querySelector('.agent-error').textContent = chat.error;
  }
  form.addEventListener('agent-update', draw);
  draw();
  input.oninput = () => { chat.draft = input.value; };
  input.onkeydown = event => {
    if (!event.isComposing && (event.ctrlKey || event.metaKey) && event.key === 'Enter' && !send.disabled) {
      event.preventDefault();
      form.requestSubmit();
    }
  };
  log.onclick = event => {
    if (!event.target.matches('.agent-welcome button')) return;
    chat.draft = input.value = event.target.textContent;
    input.focus();
  };
  clear.onclick = () => {
    if (!confirm('清空当前标签页中本项目的对话记录？')) return;
    chat.turns = [];
    chat.error = '';
    save(chat);
    draw();
  };
  form.onsubmit = async event => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || send.disabled) return;
    const history = chat.turns.slice(-6).flatMap(turn => [
      { role: 'user', content: turn.question }, { role: 'assistant', content: turn.reply },
    ]);
    chat.pending = question;
    chat.error = chat.draft = '';
    draw();
    try {
      const result = await api(endpoint, 'POST', { message: question, history, focus });
      chat.turns.push({ question, ...result });
      save(chat);
    } catch (error) {
      chat.error = error.message;
      chat.draft = question;
    } finally {
      chat.pending = '';
      if (form.isConnected) {
        draw();
        input.focus();
      } else if (state.project?.id === projectId) {
        document.querySelector('.agent-composer')?.dispatchEvent(new Event('agent-update'));
      }
    }
  };
}
