import { bindAddons, manageMcp } from './chat-addons.js';
import { api, displayName, editStory, options, btn, esc, go, heading, modal, notify, pathFor, register, seg, state } from './app.js';

const sessions = new Map();
const names = { characters: '角色', stories: '剧情', relationships: '关系', timeline: '时间线' };
const routes = { characters: 'char', stories: 'story', relationships: 'nav', timeline: 'nav' };

const modes = { ask: '档案问答', simulate: '剧情模拟', write: '剧情创作' };
const markdown = window.markdownit({ html: false, breaks: true }).disable('image');
markdown.validateLink = url => /^https?:\/\//i.test(url);
markdown.renderer.rules.table_open = () => '<div class="chat-table"><table>';
markdown.renderer.rules.table_close = () => '</table></div>';
markdown.renderer.rules.link_open = (tokens, index, opts, env, self) => {
  tokens[index].attrSet('target', '_blank');
  tokens[index].attrSet('rel', 'noopener noreferrer');
  return self.renderToken(tokens, index, opts);
};
function render(text) {
  const wrapper = /^(`{3,}|~{3,})(?:markdown|md)[ \t]*\r?\n([\s\S]*)\r?\n\1$/i.exec(text.trim());
  return markdown.render(wrapper ? wrapper[2] : text);
}

function session(project, mode) {
  if (mode !== 'ask') project += ':' + mode;
  if (!sessions.has(project)) {
    const key = `archive-agent:${project}`;
    let turns = [], summaries = new Map();
    try {
      const saved = JSON.parse(sessionStorage.getItem(key));
      if (Array.isArray(saved)) turns = saved; // Original, pre-compression session format.
      else if (Array.isArray(saved?.turns)) {
        summaries = new Map(saved.summaries);
        turns = saved.turns;
      }
    } catch {}
    sessions.set(project, { key, turns, summaries, skills: [], draft: '', pending: null, error: '', setup: { ...turns.at(-1)?.setup } });
  }
  return sessions.get(project);
}

function save(chat) {
  // Keep the last 30 originals for display, plus any older turns still needed by the model.
  chat.turns = chat.turns.filter((t, index) => !t.covered || index >= chat.turns.length - 30);
  try {
    if (chat.turns.length) sessionStorage.setItem(chat.key, JSON.stringify({ turns: chat.turns, summaries: [...chat.summaries] }));
    else sessionStorage.removeItem(chat.key);
  } catch { notify('浏览器无法保存对话，刷新后可能丢失记录'); }
}

export function bindAgent() {
  bindAddons();
  register('agent-mode', mode => {
    if (mode !== 'ask' && state.id && ['characters', 'stories'].includes(state.tab)) {
      const setup = session(state.project.id, mode).setup;
      if (state.tab === 'stories') setup.story_id = state.id;
      else setup.character_ids = [state.id];
    }
    go('agent', '', mode);
  });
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

function sceneFields(mode, data, setup) {
  if (mode === 'ask') return '';
  const sim = mode === 'simulate';
  const story = Object.fromEntries(data.stories.map(s => [s.id, `${s.sort_order} · ${s.name}`]));
  const cast = data.characters.map(c => `<option value="${esc(c.id)}" ${setup.character_ids?.includes(c.id) ? 'selected' : ''}>${esc(displayName(c))}</option>`).join('');
  return `<div class="scene-fields">
    <label class="field">${sim ? '出场角色 · 必选' : '重点角色'}<select multiple data-character-select name="character_ids">${cast}</select></label>
    <label class="field">${sim ? '场景剧情' : '目标剧情'}<select name="story_id" data-character-select>
      ${options({ '': sim ? '自由场景' : '不选剧情 · 续写', ...story }, setup.story_id)}</select></label>
    ${sim ? `<label class="field">玩家代入<select name="player_id"></select></label>
      <label class="field">本轮输入<select name="voice"></select></label>
      <label class="field">下一步<select name="speaker_id"></select></label>` :
      '<label class="field">创作方式<select name="operation"></select></label>'}
    <small class="scene-hint"></small></div>`;
}

function skillChoices(skills, active = []) {
  return skills.map(s => `<label title="${esc(s.description)}"><input type="checkbox" name="skills" value="${esc(s.id)}" ${active.includes(s.id) ? 'checked' : ''}> ${esc(s.name)}</label>`).join('');
}

export async function agentPage() {
  const project = state.project;
  const kind = state.tab;
  const mode = Object.hasOwn(modes, kind) ? kind : 'ask';
  const chat = session(project.id, mode);
  const focused = state.id && ['characters', 'stories'].includes(kind);
  const query = focused ? `?kind=${kind}&id=${seg(state.id)}` : '';
  const data = await api(pathFor('/agent' + query));
  if (!data.context_window) return heading('对话') + '<p>请重启莲怜档案以加载新版对话功能。</p>';
  const { configured, model, focus } = data;
  chat.data = data;
  const missing = focused && !focus;
  const tabs = Object.entries(modes).map(([id, title]) => btn(title, 'agent-mode', id, mode === id ? 'selected' : '')).join('');
  return heading('对话', btn('对外提供 MCP', 'agent-mcp') + '<button id="clear-agent" type="button">清空对话</button>') + `
    <form class="panel agent-panel" data-mode="${mode}" data-ready="${configured && !missing}">
      <div class="agent-bar"><div class="tabs" aria-label="对话方式">${tabs}</div>
        ${configured ? `<small>${esc(model)}</small>` : btn('配置文本接口', 'ai-settings', '', 'primary')}</div>
      ${sceneFields(mode, data, chat.setup)}
      <div class="agent-log" role="log" aria-label="对话记录" aria-live="polite" tabindex="0"></div>
      <div class="agent-composer">
        ${focused ? `<div class="actions agent-focus">${missing ? '所选资料已不可用，请移除后再提问。' : `优先参考${names[kind]} · ${esc(focus)}`} ${btn('移除', 'nav', 'agent')}</div>` : ''}
        <div class="actions agent-tools">
          <input type="file" name="document" accept=".md,.markdown,.txt" hidden>
          <button type="button" id="chat-document">添加文档</button><button type="button" id="chat-mcp">MCP 工具</button>
          ${btn('管理 Skill', 'external-skills')}<div class="actions chat-skills">${skillChoices(data.skills, chat.skills)}</div></div>
        <div class="actions chat-attachments"></div>
        <textarea aria-label="提问" name="message" maxlength="4000" rows="3" ${mode === 'ask' ? 'required' : ''}></textarea>
        <p class="agent-error" role="alert"></p>
        <div class="agent-bar"><small>对话上下文 ${data.context_window.toLocaleString()} tokens · ${data.compress_at}% 自动远程压缩。模型会收到历史、本轮资料和选中的扩展。</small>
          <button type="button" id="pause-round" hidden>本次发言后暂停</button><button class="primary" type="submit">发送</button></div>
      </div>
    </form>`;
}

function message(author, content, mine = false) {
  return `<div class="agent-message ${mine ? 'mine' : ''}"><strong>${esc(author)}</strong><div class="chat-markdown">${render(content)}</div></div>`;
}

function references(sources) {
  if (!sources.length) return '';
  return `<div class="agent-sources actions"><small>本轮参考</small>${sources.map((source, index) => {
    const action = routes[source.kind];
    const id = action === 'nav' ? (source.kind === 'timeline' ? 'timeline' : 'relations') : source.id;
    return btn(`[${index + 1}] ${names[source.kind]} · ${source.title} · v${source.revision}`, action, id);
  }).join('')}</div>`;
}

function sceneSetup(form, chat, mode) {
  const f = form.elements;
  const { characters, stories } = chat.data;
  const hint = form.querySelector('.scene-hint');
  const setup = chat.setup;
  function update() {
    const selected = new Set(Array.from(f.character_ids.selectedOptions, o => o.value));
    const cast = characters.filter(c => selected.has(c.id));
    const story = f.story_id.value;
    setup.character_ids = cast.map(c => c.id);
    setup.story_id = story || null;
    if (mode === 'write') {
      f.operation.innerHTML = options(story ? { expand: '扩写', rewrite: '重写' } : { continue: '续写' }, f.operation.value || setup.operation);
      f.operation.disabled = !story;
      setup.operation = f.operation.value;
      const index = stories.findIndex(s => s.id === story);
      const refs = story ? stories.slice(Math.max(0, index - 2), index + 3) : stories.slice(-3);
      hint.textContent = refs.length ? '自动参考 · ' + refs.map(s => s.name).join(' / ') : '还没有剧情，将从开篇写起。';
    } else {
      const roles = Object.fromEntries(cast.map(c => [c.id, displayName(c)]));
      f.player_id.innerHTML = options({ '': '旁观 / 导演', ...roles }, setup.player_id);
      const player = setup.player_id = f.player_id.value || null;
      f.voice.innerHTML = options({ ...(player ? { player: '代入角色发言' } : {}), director: '干预整个场景',
        ...Object.fromEntries(cast.map(c => [c.id, '干预 · ' + displayName(c)])) }, setup.voice);
      delete roles[player];
      f.speaker_id.innerHTML = options({ '': player && cast.length === 1 ? '旁白回应' : '依次回应一轮', ...roles }, setup.speaker_id);
      setup.speaker_id = f.speaker_id.value || null;
      setup.voice = f.voice.value;
      hint.textContent = cast.length ? '每位 AI 角色独立回应。可随时切换代入或干预，留空发送可继续剧情。' : '请选择 1 至 6 个角色，可选一段剧情作为场景。';
    }
  }
  if (mode !== 'ask') {
    update();
    form.querySelector('.scene-fields').onchange = event => {
      const field = event.target;
      if (field === f.player_id) setup.voice = field.value ? 'player' : 'director';
      if (['player_id', 'voice', 'speaker_id'].includes(field.name)) setup[field.name] = field.value;
      update();
      form.dispatchEvent(new Event('scene-change'));
    };
  }
}

function welcome(mode, focus) {
  const [title, help, examples] = mode === 'simulate' ? ['这场戏从哪里开始？', '选好出场角色后，写下场景、台词或希望发生的变化。',
    ['从两人重逢的那一刻开始', '突然传来敲门声', '让角色继续回应']] : mode === 'write' ?
    ['接下来写什么？', '指定剧情可重写或扩写。留空则从最后一篇续写，草稿需确认后才会保存。',
      ['保留原有视角，增加环境细节', '强化人物动机和对话', '在结尾留下悬念']] :
    ['想了解哪段故事？', '可以直接提到角色名、地点或剧情标题，回答下方会列出参考资料。',
      focus ? ['概括这份资料的关键设定', '有哪些值得继续展开的线索？'] : ['整理项目中的主要角色', '梳理已有的角色关系', '概括时间线中的关键事件']];
  return `<div class="agent-welcome"><h2>${title}</h2><p class="muted">${help}</p>
    <div class="actions">${examples.map(text => `<button type="button">${text}</button>`).join('')}</div></div>`;
}

function turnView(turn, index, mode) {
  const { question, reply, sources, turns, setup } = turn;
  const draft = mode === 'write' && !state.project.archived && reply;
  return `<article>${message(turn.author || '我', question, true)}
    ${turn.extras ? `<small>${esc(turn.extras)}</small>` : ''}
    ${turn.compressed ? `<p class="muted">已远程压缩 ${esc(turn.compressed)} 轮较早对话。</p>` : ''}
    ${turns ? turns.map(t => message(t.name, t.content)).join('') : reply ? message(mode === 'write' ? '剧情草稿' : '档案助手', reply) : ''}
    ${draft ? `<div class="actions"><button type="button" data-new="${index}">另存为新剧情</button>
      ${setup.story_id ? `<button type="button" data-update="${index}">编辑并更新原剧情</button>` : ''}</div>` : ''}
    ${mode === 'ask' && sources?.length === 0 ? '<small>本轮未检索到相关档案条目</small>' : sources ? references(sources) : ''}
    ${turn.usage ? `<small class="muted">本次请求估算输入 ${esc(turn.usage.input_tokens.toLocaleString())} / ${esc(turn.usage.window.toLocaleString())} tokens</small>` : ''}</article>`;
}

async function requestTurn(endpoint, payload, chat, current) {
  const scene = current.setup.story_id || '';
  const active = chat.turns.filter(t => !t.covered && (t.setup?.story_id || '') === scene);
  const history = active.flatMap(t => [
    { role: 'user', content: (t.author && t.author !== '我' ? `${t.author}：${t.question}` : t.question).slice(0, 4000) },
    { role: 'assistant', content: t.reply },
  ]);
  const { context, ...answer } = await api(endpoint, 'POST', { ...payload, history, summary: chat.summaries.get(scene) });
  // Only advance the summary once both the compression and the answer have succeeded.
  if (context.summary) {
    chat.summaries.set(scene, context.summary);
    for (const t of active.slice(0, context.compressed_rounds)) t.covered = true;
    current.compressed = (current.compressed || 0) + context.compressed_rounds;
  }
  current.usage = { input_tokens: context.input_tokens, window: context.window };
  return answer;
}

export function wireAgent() {
  const form = document.querySelector('form.agent-panel');
  if (!form) return;
  const projectId = state.project.id;
  const mode = form.dataset.mode;
  const chat = session(projectId, mode);
  const endpoint = pathFor('/agent');
  const skillsEndpoint = pathFor('/skills');
  const focus = form.querySelector('.agent-focus') ? { kind: state.tab, id: state.id } : null;
  const log = form.querySelector('.agent-log');
  const clear = document.querySelector('#clear-agent');
  const input = form.elements.message;
  const send = form.querySelector('[type=submit]');
  const pause = form.querySelector('#pause-round');
  const sim = mode === 'simulate';
  const setup = chat.setup;
  const roleName = id => displayName(chat.data.characters.find(c => c.id === id));
  sceneSetup(form, chat, mode);

  function draw() {
    if (!form.isConnected) return;
    const start = Math.max(0, chat.turns.length - 30);
    log.innerHTML = chat.turns.slice(start).map((turn, i) => turnView(turn, start + i, mode)).join('') + (chat.pending ?
      `${turnView(chat.pending, -1, mode)}<p class="muted">${esc(chat.progress || '正在查阅档案并生成回答…')}</p>` : '');
    if (!log.children.length) log.innerHTML = welcome(mode, focus);
    log.scrollTop = log.scrollHeight;
    input.value = chat.draft;
    input.disabled = !!chat.pending;
    input.placeholder = form.dataset.ready !== 'true' ? '请先配置文本接口或移除失效资料' :
      { ask: '向当前项目提问，Ctrl / ⌘ + Enter 发送', simulate: setup.voice === 'player' ? '写下你的台词和动作…' : '补充情景、角色动作或导演指令…',
        write: '描述写作要求、视角和篇幅，或直接生成草稿…' }[mode];
    clear.disabled = !!chat.pending || !chat.turns.length;
    pause.hidden = !chat.canPause;
    pause.disabled = !!chat.paused;
    send.disabled = !!chat.pending || form.dataset.ready !== 'true' || (sim && !setup.character_ids.length);
    send.textContent = chat.pending ? '生成中…' : mode === 'write' ? '生成草稿' : sim ? '推进剧情' : '发送';
    form.querySelector('.agent-error').textContent = chat.error;
    form.querySelector('.chat-attachments').innerHTML = ['attachment', 'tool_result'].filter(key => chat[key]).map(key =>
      `<button type="button" title="预览" data-preview="${key}">${esc(chat[key].name)}</button><button type="button" data-drop="${key}">移除</button>`).join('');
    form.querySelectorAll('.agent-tools button,.chat-attachments button,.agent-tools input').forEach(b => { b.disabled = !!chat.pending; });
  }
  form.addEventListener('agent-update', draw);
  form.addEventListener('scene-change', () => { if (chat.pending) chat.paused = true; draw(); });
  form.querySelector('.chat-skills').onchange = () => { chat.skills = new FormData(form).getAll('skills'); };
  form.addEventListener('skills-update', async () => {
    try {
      const skills = await api(skillsEndpoint);
      if (!form.isConnected) return;
      chat.skills = chat.skills.filter(id => skills.some(s => s.id === id));
      form.querySelector('.chat-skills').innerHTML = skillChoices(skills, chat.skills);
      chat.data.skills = skills;
    } catch (error) { notify(error.message); }
  });
  form.querySelector('#chat-document').onclick = () => form.elements.document.click();
  form.elements.document.onchange = async event => {
    const file = event.target.files[0];
    event.target.value = '';
    if (!file) return;
    try {
      if (file.size > 96000 || !/\.(md|markdown|txt)$/i.test(file.name)) throw new Error('请选择最多 24000 字的 Markdown 或 TXT 文档');
      const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
      if (!text.trim() || text.length > 24000 || text.includes('\0')) throw new Error('文档内容应为 1 到 24000 字');
      chat.attachment = { name: file.name, text };
      draw();
    } catch (error) { notify(error instanceof TypeError ? '请使用 UTF-8 编码的文档' : error.message); }
  };
  form.querySelector('#chat-mcp').onclick = () => manageMcp(result => {
    chat.tool_result = result;
    draw();
  }).catch(error => notify(error.message));
  form.querySelector('.chat-attachments').onclick = event => {
    const { preview, drop } = event.target.dataset;
    if (preview) modal(chat[preview].name, `<div class="chat-markdown">${render(chat[preview].text)}</div>`);
    if (drop) { delete chat[drop]; draw(); }
  };
  draw();
  input.oninput = () => { chat.draft = input.value; };
  input.onkeydown = event => {
    if (!event.isComposing && (event.ctrlKey || event.metaKey) && event.key === 'Enter' && !send.disabled) {
      event.preventDefault();
      form.requestSubmit();
    }
  };
  log.onclick = async event => {
    if (event.target.matches('.agent-welcome button')) {
      chat.draft = input.value = event.target.textContent;
      input.focus();
    }
    const { new: create, update } = event.target.dataset;
    if (create === undefined && update === undefined) return;
    const turn = chat.turns[create ?? update];
    const id = update === undefined ? '' : turn.setup.story_id;
    const last = chat.data.stories.at(-1);
    try {
      await editStory(id, { content: turn.reply, cast: turn.setup.character_ids, characters: chat.data.characters,
        order: last ? Math.min(last.sort_order + 1, 2147483647) : 0,
        revision: turn.sources.find(s => s.id === id && s.kind === 'stories')?.revision });
    } catch (error) { notify(error.message); }
  };
  clear.onclick = () => {
    if (!confirm('清空当前标签页中本项目的本模式对话？')) return;
    chat.turns = [];
    chat.summaries.clear();
    chat.error = '';
    save(chat);
    draw();
  };
  pause.onclick = () => { chat.paused = true; pause.disabled = true; };
  function redraw() {
    if (form.isConnected) draw();
    else if (state.project?.id === projectId) document.querySelector('.agent-panel')?.dispatchEvent(new Event('agent-update'));
  }
  form.onsubmit = async event => {
    event.preventDefault();
    if (send.disabled) return;
    const question = input.value.trim() || (sim ? '继续推进当前场景。' : mode === 'write' ? '根据选定的剧情和角色创作正文。' : '');
    if (!question) return;
    const skills = new FormData(form).getAll('skills');
    const { character_ids, story_id, operation, player_id, speaker_id, voice } = setup;
    if (skills.length > 3 || character_ids?.length > 6) return notify('每轮最多选择 3 个 Skill 和 6 个角色');
    const payload = { message: question, mode, skills, tool_result: chat.tool_result?.text, attachment: chat.attachment?.text };
    if (mode === 'ask') payload.focus = focus;
    else Object.assign(payload, { character_ids, story_id });
    if (mode === 'write') payload.operation = operation;
    if (sim) Object.assign(payload, { player_id, director: voice !== 'player', target_id: character_ids.includes(voice) ? voice : null });
    const author = !sim ? '我' : voice === 'player' ? roleName(player_id) + ' · 我' : payload.target_id ? '干预 · ' + roleName(voice) : '导演';
    const extras = [chat.attachment?.name, chat.tool_result?.name, ...chat.data.skills.filter(s => skills.includes(s.id)).map(s => s.name)].filter(Boolean).join(' · ');
    const turn = chat.pending = { question, author, extras, setup: { ...setup } };
    chat.error = chat.draft = chat.progress = '';
    chat.paused = false;
    const speakers = sim && !speaker_id ? character_ids.filter(id => id !== player_id) : [speaker_id];
    if (!speakers.length) speakers.push(null);
    try {
      for (const [i, speaker] of speakers.entries()) {
        chat.canPause = i + 1 < speakers.length;
        if (sim) {
          payload.speaker_id = speaker;
          payload.earlier = (turn.turns || []).map((line, n) => ({ character_id: speakers[n], content: line.content }));
          chat.progress = `${speaker ? roleName(speaker) : '旁白'} 正在回应 · ${i + 1} / ${speakers.length}`;
        }
        redraw();
        const result = await requestTurn(endpoint, payload, chat, turn);
        if (sim) {
          turn.turns = [...(turn.turns || []), ...result.turns];
          turn.reply = turn.turns.map(t => `${t.name}：${t.content}`).join('\n\n');
          turn.sources = result.sources;
        } else Object.assign(turn, result);
        if (chat.paused || !form.isConnected) break;
      }
    } catch (error) {
      chat.error = error.message;
      if (!turn.reply) chat.draft = question;
    } finally {
      if (turn.reply) {
        chat.turns.push(turn);
        save(chat);
        delete chat.attachment;
        delete chat.tool_result;
      }
      chat.pending = null;
      chat.canPause = false;
      redraw();
      if (form.isConnected) input.focus();
    }
  };
}
