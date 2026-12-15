import { renderMarkdown } from './markdown.js';
import { bindAddons, manageMcp } from './chat-addons.js';
import { api, displayName, editStory, options, btn, esc, go, heading, modal, notify, pathFor, refresh, register, seg, state, field } from './app.js';

const sessions = new Map();
const names = { characters: '角色', stories: '剧情', relationships: '关系', timeline: '时间线' };
const routes = { characters: 'char', stories: 'story', relationships: 'nav', timeline: 'nav' };

const modes = { ask: '档案问答', simulate: '剧情模拟', write: '剧情创作' };

// Count only visible lines. Automatic prompts and interrupted replies never take a floor.
function nextFloor(turn) {
  if (!turn) return 1;
  const replies = turn.turns?.length ?? (turn.reply ? 1 : 0);
  return turn.firstFloor + (turn.automatic ? 0 : 1) + replies;
}

function session(project, mode, record) {
  if (mode !== 'ask') project += ':' + mode;
  if (!sessions.has(project)) {
    const key = `archive-agent:${project}`;
    let turns = [], summaries = new Map(), palette;
    try {
      const saved = record?.transcript ?? JSON.parse(sessionStorage.getItem(key));
      if (Array.isArray(saved)) turns = saved; // Original, pre-compression session format.
      else if (Array.isArray(saved?.turns)) {
        summaries = new Map(saved.summaries);
        turns = saved.turns;
        if (mode === 'simulate' && Array.isArray(saved.palette)) palette = saved.palette;
      }
    } catch {}
    if (mode === 'simulate') {
      // Keep color assignments even after the first appearance of a character scrolls out.
      palette ??= [...new Set(turns.flatMap(t => t.setup?.character_ids || []))];
      // Backfill older sessions without renumbering turns retained after compression.
      let floor = 1;
      for (const turn of turns) {
        if (!Number.isSafeInteger(turn.firstFloor) || turn.firstFloor < floor) turn.firstFloor = floor;
        floor = nextFloor(turn);
      }
    }
    sessions.set(project, { key, record, mode, turns, summaries, palette, skills: [], draft: '', pending: null, error: '', setup: { ...turns.at(-1)?.setup } });
  }
  return sessions.get(project);
}

function save(chat) {
  const transcript = { turns: chat.turns, summaries: [...chat.summaries], palette: chat.palette };
  if (chat.record) {
    const path = chat.path + '/' + chat.record.id;
    const snapshot = structuredClone(transcript);
    const recovery = 'll-chat-recovery:'+chat.record.id;
    const cached = JSON.stringify(snapshot);
    try { localStorage.setItem(recovery,cached); } catch { /* The database write still runs. */ }
    chat.writing = (chat.writing || Promise.resolve()).then(async () => {
      chat.record = await api(path, 'PATCH', {transcript:snapshot,revision:chat.record.revision});
      chat.unsaved=false;
      try { if (localStorage.getItem(recovery)===cached) localStorage.removeItem(recovery); } catch {}
    }).catch(error => {
      chat.unsaved = true;

      notify('对话保存失败，请保留页面并核对。' + error.message);
    });
    return;
  }
  try {
    if (chat.turns.length) sessionStorage.setItem(chat.key, JSON.stringify({ turns: chat.turns, summaries: [...chat.summaries], palette: chat.palette }));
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
      <p class="muted">仅授权此项目的简介、世界观、角色、剧情、正式关系和时间线。工具只读，排除私密备注和回收站。客户端可能将结果发送给它的模型，请只连接可信客户端。</p>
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
  return `<details class="scene-options" ${setup.collapsed ? '' : 'open'}>
    <summary><strong>${sim ? '模拟选项' : '创作选项'}</strong><small></small></summary>
    <div class="scene-fields">
    <label class="field">${sim ? '出场角色 · 必选' : '重点角色'}<select multiple data-character-select name="character_ids">${cast}</select></label>
    <label class="field">${sim ? '场景剧情' : '目标剧情'}<select name="story_id" data-character-select>
      ${options({ '': sim ? '自由场景' : '不选剧情 · 续写', ...story }, setup.story_id)}</select></label>
    ${sim ? `<label class="field">玩家代入<select name="player_id"></select></label>
      <label class="field">输入身份<select name="voice"></select></label>` :
      `<label class="field">创作方式<select name="operation"></select></label>
       <label class="field">章节目标字数<input name="target_words" type="number" min="100" max="30000" step="1"
         value="${esc(setup.target_words || '')}" list="chapter-lengths" placeholder="留空不限" title="请输入 100 到 30000 之间的整数"></label>
       <datalist id="chapter-lengths">${[500, 1000, 2000, 3000, 5000, 8000, 10000, 15000, 20000, 25000, 30000].map(n => `<option value="${n}"></option>`).join('')}</datalist>`}
    <small class="scene-hint"></small></div></details>`;
}

function skillChoices(skills, active = []) {
  return skills.map(s => `<label title="${esc(s.description)}"><input type="checkbox" name="skills" value="${esc(s.id)}" ${active.includes(s.id) ? 'checked' : ''}> ${esc(s.name)}</label>`).join('');
}

export async function agentPage() {
  const project = state.project;
  const kind = state.tab;
  const mode = Object.hasOwn(modes, kind) ? kind : 'ask';
  const path = pathFor('/conversations');
  const sessionKey = project.id + (mode === 'ask' ? '' : ':' + mode);
  const current = sessions.get(sessionKey);
  await current?.writing;
  const records = await api(path + '?mode=' + mode);
  if (project !== state.project) return '';
  let record = records.find(r=>r.id === current?.record?.id) || records[0];
  if (!record && !project.archived) {
    const legacy = session(project.id,mode);
    record = await api(path, 'POST', {mode,name:'默认会话',transcript:{turns:legacy.turns,summaries:[...legacy.summaries],palette:legacy.palette}});
    records.push(record);
    try { sessionStorage.removeItem(legacy.key); } catch {}
  }
  if (record && !project.archived && !current?.writing) {
    const recovery='ll-chat-recovery:'+record.id;
    let local;
    try { local=JSON.parse(localStorage.getItem(recovery)); } catch {}
    if (local && confirm('检测到未同步的本地对话。另存为独立会话并打开？')) {
      record=await api(path,'POST',{mode,name:'恢复的会话',transcript:local});
      records.unshift(record);
      try { localStorage.removeItem(recovery); } catch {}
    }
  }
  if (record && !current?.unsaved && (current?.record?.id !== record.id || current?.record?.revision !== record.revision)) {
    const loaded = record.transcript ? record : await api(path + '/' + record.id);
    if (project !== state.project) return '';
    sessions.delete(sessionKey);
    const restored = session(project.id,mode,loaded);
    if (current && !current.record) Object.assign(restored.setup,current.setup);
  }
  const chat = session(project.id, mode);
  Object.assign(chat,{path,records,sessionKey});
  const focused = state.id && ['characters', 'stories'].includes(kind);
  const query = focused ? `?kind=${kind}&id=${seg(state.id)}` : '';
  const data = await api(pathFor('/agent' + query));
  if (!data.context_window) return heading('对话') + '<p>请重启莲怜档案以加载新版对话功能。</p>';
  const { configured, model, focus } = data;
  chat.data = data;
  const missing = focused && !focus;
  const tabs = Object.entries(modes).map(([id, title]) => btn(title, 'agent-mode', id, mode === id ? 'selected' : '')).join('');
  const controls = '<select id="chat-select" aria-label="重开会话">' + options(Object.fromEntries(records.map(r=>[r.id,r.name])),chat.record?.id) + '</select>' +
    (project.archived ? '' : '<button id="chat-new">新建会话</button><button id="chat-rename">重命名</button><button id="chat-delete">删除会话</button>' +
    (mode === 'simulate' ? '<button id="chat-story">转为剧情</button>' : ''));
  return heading('对话', controls + btn('对外提供 MCP', 'agent-mcp') + '<button id="clear-agent" type="button">清空对话</button>') + `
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
        <div class="scene-direction" hidden></div>
        <textarea aria-label="提问" name="message" maxlength="4000" rows="3" ${mode === 'ask' ? 'required' : ''}></textarea>
        <p class="agent-error" role="alert"></p>
        <div class="scene-status" role="status"></div>
        <div class="agent-bar"><small>对话上下文 ${data.context_window.toLocaleString()} tokens · ${data.compress_at}% 自动远程压缩。模型会收到历史、本轮资料和选中的扩展。</small>
          <div class="actions"><button type="button" id="stop-scene" hidden>${mode === 'simulate' ? '停止模拟' : '停止生成'}</button>
            <button class="primary" type="submit">发送</button></div></div>
      </div>
    </form>`;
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
  const details = form.querySelector('.scene-options');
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
      setup.target_words = f.target_words.valueAsNumber || null;
      const index = stories.findIndex(s => s.id === story);
      const refs = story ? stories.slice(Math.max(0, index - 2), index + 3) : stories.slice(-3);
      const context = refs.length ? '自动参考 · ' + refs.map(s => s.name).join(' / ') : '还没有剧情，将从开篇写起';
      hint.textContent = `${context}。章节目标可填 100 到 30000 字。`;
    } else {
      const roles = Object.fromEntries(cast.map(c => [c.id, displayName(c)]));
      f.player_id.innerHTML = options({ '': '旁观 / 导演', ...roles }, setup.player_id);
      const player = setup.player_id = f.player_id.value || null;
      f.voice.innerHTML = options({ ...(player ? { player: '代入角色发言' } : {}), director: '干预整个场景',
        ...Object.fromEntries(cast.map(c => [c.id, '干预 · ' + displayName(c)])) }, setup.voice);
      setup.voice = f.voice.value;
      hint.textContent = cast.length ? '主模型负责旁白、动作和场景变化，适合接话时才调用对应的角色子代理。子代理只说台词，可连发 2～3 条。每个角色有自己的气泡颜色。' : '请选择 1 至 6 个角色，可选一段剧情作为场景。';
    }
    const scene = stories.find(s => s.id === story)?.name || (mode === 'simulate' ? '自由场景' : '续写');
    const detail = mode === 'simulate' ? [cast.length + ' 位角色', f.voice.selectedOptions[0]?.textContent] :
      [story && f.operation.selectedOptions[0]?.textContent, setup.target_words ? `约 ${setup.target_words} 字` : '字数不限'];
    details.querySelector('summary small').textContent = [scene, ...detail].filter(Boolean).join(' · ');
  }
  if (mode !== 'ask') {
    update();
    details.ontoggle = () => { setup.collapsed = !details.open; };
    if (mode === 'write') {
      f.target_words.oninvalid = () => { details.open = true; };
      f.target_words.oninput = update;
    }
    form.querySelector('.scene-fields').onchange = event => {
      const field = event.target;
      if (field === f.player_id) setup.voice = field.value ? 'player' : 'director';
      if (['player_id', 'voice'].includes(field.name)) setup[field.name] = field.value;
      update();
      form.dispatchEvent(new Event('scene-change'));
    };
  }
}

function welcome(mode, focus) {
  const [title, help, examples] = mode === 'simulate' ? ['这场戏从哪里开始？', '主模型描写场景并安排谁接话，角色子代理按各自的人设说台词。你可以随时插话或停止。',
    ['从两人重逢的那一刻开始', '突然传来敲门声', '让角色继续回应']] : mode === 'write' ?
    ['接下来写什么？', '指定剧情可重写或扩写，不选则续写。遇到关键分歧会停下来等你选择。',
      ['保留原有视角，增加环境细节', '强化人物动机和对话', '在结尾留下悬念']] :
    ['想了解哪段故事？', '可以直接提到角色名、地点或剧情标题，回答下方会列出参考资料。',
      focus ? ['概括这份资料的关键设定', '有哪些值得继续展开的线索？'] : ['整理项目中的主要角色', '梳理已有的角色关系', '概括时间线中的关键事件']];
  return `<div class="agent-welcome"><h2>${title}</h2><p class="muted">${help}</p>
    <div class="actions">${examples.map(text => `<button type="button">${text}</button>`).join('')}</div></div>`;
}

function turnView(turn, index, mode, palette) {
  const { question, reply, turns, setup } = turn;
  let floor = turn.firstFloor;
  function message(author, content, mine = false, characterId) {
    let classes = 'agent-message' + (mine ? ' mine' : '');
    let color = '', badge = '';
    if (mode === 'simulate') {
      classes += ' scene-message';
      badge = `<span class="scene-floor">${floor++} 楼</span>`;
      if (characterId) {
        // Space successive roles around the hue circle, independent of floor or cast order.
        const hue = (210 + palette.indexOf(characterId) * 137.508) % 360;
        classes += ' scene-character';
        color = ` style="--role-color:hsl(${hue.toFixed(2)} 72% 51%)"`;
      } else if (!mine) classes += ' scene-narration';
    }
    return `<div class="${classes}"${color}><strong>${esc(author)}</strong>${badge}<div class="chat-markdown">${renderMarkdown(content)}</div></div>`;
  }

  function sceneLine(line) {
    // Older sessions only recorded names. An explicit null is always the director's narration.
    const id = line.character_id === undefined ?
      turn.sources?.find(s => s.kind === 'characters' && s.title === line.name)?.id : line.character_id;
    return message(line.name, line.content, false, id);
  }

  const player = setup?.voice === 'player' ? setup.player_id : null;
  const draft = mode === 'write' && index >= 0 && !state.project.archived && reply;
  const decisions = (turn.decisions || []).map(d => `<small>${esc(d.question)} · ${esc(d.choice)}</small>`).join('<br>');
  return `<article${index < 0 ? ' data-pending' : ''}>${turn.automatic ? '' : message(turn.author || '我', question, true, player)}
    ${decisions ? `<div class="scene-decisions">${decisions}</div>` : ''}
    ${turn.extras ? `<small>${esc(turn.extras)}</small>` : ''}
    ${turn.compressed ? `<p class="muted">已远程压缩 ${esc(turn.compressed)} 轮较早对话。</p>` : ''}
    ${turns ? turns.map(sceneLine).join('') : reply ? message(mode === 'write' ? '剧情草稿' : '档案助手', reply) : ''}
    ${turn.word_count ? `<small>已写 ${turn.word_count} 字${setup.target_words ? ` · 目标约 ${esc(setup.target_words)} 字` : ''}</small>` : ''}
    ${draft ? `<div class="actions"><button type="button" data-new="${index}">另存为新剧情</button>
      ${setup.story_id ? `<button type="button" data-update="${index}">编辑并更新原剧情</button>` : ''}</div>` : ''}
    ${turns && index < 0 ? '' : turnReferences(turn, mode)}</article>`;
}

function turnReferences({ sources, turns, usage }, mode) {
  const refs = mode === 'ask' && sources?.length === 0 ? '<small>本轮未检索到相关档案条目</small>' : sources ? references(sources) : '';
  const cost = usage ? `<small class="muted">${turns ? '本轮最后一次调用' : '本次请求'}估算输入 ${esc(usage.input_tokens.toLocaleString())} / ${esc(usage.window.toLocaleString())} tokens</small>` : '';
  return turns ? `<details class="scene-references"><summary>发言参考与上下文</summary>${refs}${cost}</details>` : refs + cost;
}

function historyInput(turn) {
  const author = turn.author && turn.author !== '我' ? `${turn.author}：` : '';
  const choices = (turn.decisions || []).map(d => `${d.question} → ${d.choice}`);
  return Array.from([author + turn.question, ...choices].join('\n')).slice(0, 4000).join('');
}

async function requestTurn(endpoint, payload, chat, current, signal) {
  const scene = current.setup.story_id || '';
  const active = chat.turns.filter(t => !t.covered && (t.setup?.story_id || '') === scene);
  const history = active.flatMap(t => [
    { role: 'user', content: historyInput(t) },
    { role: 'assistant', content: t.reply },
  ]);
  const { context, ...answer } = await api(endpoint, 'POST', { ...payload, history, summary: chat.summaries.get(scene) }, signal);
  signal.throwIfAborted();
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
  const switchTo = async id => {
    finish();
    await chat.writing;
    if (chat.unsaved) throw Error('有尚未保存的对话，请先核对。');
    const next = await api(chat.path + '/' + id);
    if (state.project?.id !== projectId) return;
    sessions.delete(chat.sessionKey);
    session(projectId,mode,next);
    await refresh();
  };
  document.querySelector('#chat-select').onchange = e => switchTo(e.target.value).catch(err=>notify(err.message));
  if (!state.project.archived) {
    for (const action of ['new','rename']) document.querySelector('#chat-' + action).onclick = () => {
      finish();
      const create = action === 'new';
      modal(create ? '新建会话' : '重命名会话',field('title','会话名称',create ? '' : chat.record.name,'text','required maxlength="120"'), async f => {
        await chat.writing;
        const name = f.get('title');
        const saved = create ? await api(chat.path,'POST',{mode,name}) :
          await api(chat.path + '/' + chat.record.id,'PATCH',{name,revision:chat.record.revision});
        await switchTo(saved.id);
      });
    };
    document.querySelector('#chat-delete').onclick = () => {
      finish();
      modal('删除会话','<p>永久删除「' + esc(chat.record.name) + '」的全部对话记录？</p>',async () => {
        await chat.writing;
        await api(chat.path + '/' + chat.record.id,'DELETE',{revision:chat.record.revision});
        sessions.delete(chat.sessionKey);
        await refresh();
      },'删除');
    };
    if (mode === 'simulate') document.querySelector('#chat-story').onclick = () => {
      finish();
      const lines = chat.turns.flatMap(t => {
        let floor=t.firstFloor;
        return [...(t.automatic ? [] : [{name:t.author || '我',content:t.question,character_id:t.setup?.voice==='player' ? t.setup.player_id : undefined}]),
          ...(t.turns || [])].map(line=>({...line,floor:floor++}));
      });
      if (!lines.length) return notify('尚无可转换的模拟记录。');
      modal('选择模拟楼层',field('start','起始楼层',lines[0].floor,'number','required min="1"') +
        field('end','结束楼层',lines.at(-1).floor,'number','required min="1"'), async f=>{
        const items=lines.filter(l=>l.floor>=Number(f.get('start')) && l.floor<=Number(f.get('end')));
        if (!items.length) throw Error('所选范围没有记录。');
        const cast=[...new Set(items.map(l=>l.character_id).filter(id=>chat.data.characters.some(c=>c.id===id)))];
        setTimeout(()=>editStory('',{cast,characters:chat.data.characters,order:(chat.data.stories.at(-1)?.sort_order || 0)+1,
          content:items.map(l=>(l.character_id===null ? '旁白' : l.name) + '：' + l.content).join('\n\n')}).catch(err=>notify(err.message)),0);
      },'预览并编辑');
    };
  }
  const endpoint = pathFor('/agent');
  const skillsEndpoint = pathFor('/skills');
  const focus = form.querySelector('.agent-focus') ? { kind: state.tab, id: state.id } : null;
  const log = form.querySelector('.agent-log');
  const clear = document.querySelector('#clear-agent');
  const input = form.elements.message;
  const send = form.querySelector('[type=submit]');
  const stop = form.querySelector('#stop-scene');
  const direction = form.querySelector('.scene-direction');
  const status = form.querySelector('.scene-status');
  const writing = mode === 'write';
  let run = null;
  const sim = mode === 'simulate';
  const setup = chat.setup;
  const roleName = id => displayName(chat.data.characters.find(c => c.id === id));
  sceneSetup(form, chat, mode);

  let displayed = [];
  function drawLog() {
    const start = 0;
    const recent = chat.turns.slice(start);
    const follow = !sim || !log.children.length || log.scrollHeight - log.clientHeight - log.scrollTop < 60;
    // During autoplay keep existing articles in place so reading, focus and expanded sources survive.
    if (sim) {
      log.querySelector('[data-pending], .agent-welcome')?.remove();
      while (displayed.length && displayed[0] !== recent[0]) {
        log.firstElementChild.remove();
        displayed.shift();
      }
    } else log.replaceChildren();
    for (let i = displayed.length; i < recent.length; i++) {
      log.insertAdjacentHTML('beforeend', turnView(recent[i], start + i, mode, chat.palette));
    }
    if (sim) displayed = [...recent];
    if (chat.pending) log.insertAdjacentHTML('beforeend', turnView(chat.pending, -1, mode, chat.palette));
    if (!log.children.length) log.innerHTML = welcome(mode, focus);
    if (follow) log.scrollTop = log.scrollHeight;
  }

  function draw() {
    if (!form.isConnected) return;
    drawLog();
    if (input.value !== chat.draft) input.value = chat.draft;
    input.disabled = !!run && !run.direction && !sim;
    input.placeholder = form.dataset.ready !== 'true' ? '请先配置文本接口或移除失效资料' :
      { ask: '向当前项目提问，Ctrl / ⌘ + Enter 发送', simulate: setup.voice === 'player' ? '写下你的台词和动作…' : '补充情景、角色动作或导演指令…',
        write: '描述写作要求、视角和篇幅，或直接生成草稿…' }[mode];
    if (run?.direction) input.placeholder = '也可以在这里填写自己的方向…';
    clear.disabled = state.project.archived || !!run || !chat.turns.length;
    stop.hidden = !run || mode === 'ask';
    send.disabled = state.project.archived || form.dataset.ready !== 'true' || (sim && !setup.character_ids.length) ||
      (!!run && (sim ? !!run.queued : !run.direction && !run.retry));
    send.textContent = sim ? (run ? '插话' : '开始模拟') : run?.direction ? '按输入继续' : run?.retry || (
      run ? '生成中…' : writing ? '生成草稿' : '发送');
    status.textContent = run?.queued ? `已排队 · ${run.queued.turn.author}将在当前发言后插话` : run?.status ||
      (sim ? '每轮调用主模型一次，有台词时再调用对应角色一次，历史压缩另计。模拟会持续产生请求，可能收费，可随时停止。' :
       writing ? '长章节会分段生成，可能多次调用模型。确认保存前不会写入档案。' : '');
    direction.hidden = !run?.direction;
    direction.innerHTML = run?.direction ? `<strong>${esc(run.direction.question)}</strong><div class="actions">${run.direction.options.map((o, i) =>
      `<button type="button" data-choice="${i}">${esc(o)}</button>`).join('')}</div>` : '';
    form.querySelectorAll('.scene-fields select, .scene-fields input, .scene-fields button').forEach(field => {
      if (sim && (field.name === 'voice' || (field.name === 'player_id' && !chat.pending))) {
        field.disabled = false;
        return;
      }
      field.disabled = !!run || (field.name === 'operation' && !setup.story_id);
    });
    form.querySelector('.agent-error').textContent = chat.error;
    form.querySelector('.chat-attachments').innerHTML = ['attachment', 'tool_result'].filter(key => chat[key]).map(key =>
      `<button type="button" title="预览" data-preview="${key}">${esc(chat[key].name)}</button><button type="button" data-drop="${key}">移除</button>`).join('');
    form.querySelectorAll('.agent-tools button,.chat-attachments button,.agent-tools input').forEach(b => { b.disabled = !!run; });
  }
  form.addEventListener('scene-change', draw);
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
    if (preview) modal(chat[preview].name, `<div class="chat-markdown">${renderMarkdown(chat[preview].text)}</div>`);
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
    if (!confirm('清空当前会话的全部记录？')) return;
    chat.turns = [];
    if (sim) chat.palette = [];
    chat.summaries.clear();
    chat.error = '';
    save(chat);
    draw();
  };

  function makeTurn(text, extras = '') {
    const automatic = sim && !text;
    const question = text || (sim ? '承接上文，自然推进场景。' : '根据选定的剧情和角色创作正文。');
    const { character_ids, story_id, operation, target_words, player_id, voice } = setup;
    const payload = { message: question, mode, skills: run.skills };
    if (mode === 'ask') payload.focus = focus;
    else Object.assign(payload, { character_ids, story_id });
    if (writing) {
      Object.assign(payload, { operation, interactive: true });
      if (target_words) payload.target_words = target_words;
    }
    if (sim) Object.assign(payload, { autoplay: true, player_id, director: automatic || voice !== 'player',
      target_id: !automatic && character_ids.includes(voice) ? voice : null });
    const author = !sim ? '我' : !payload.director ? roleName(player_id) + ' · 我' :
      payload.target_id ? '干预 · ' + roleName(voice) : '导演';
    return { payload, turn: { question, automatic, author, extras, setup: { ...setup } } };
  }

  function commit(turn) {
    chat.turns.push(turn);
    save(chat);
    delete chat.attachment;
    delete chat.tool_result;
    chat.pending = null;
  }

  function finish() {
    if (!run) return;
    clearTimeout(run.timer);
    run.controller.abort();
    if (chat.pending?.reply) commit(chat.pending);
    const unsent = [chat.pending, run.queued?.turn].filter(t => t && !t.automatic).map(t => t.question);
    chat.draft = [...unsent, chat.draft].filter(Boolean).join('\n');
    if (chat.draft.length > input.maxLength) chat.error = '已保留未发送的输入，合计超过 4000 字，请分开发送。';
    run = chat.pending = null;
    draw();
  }
  stop.onclick = finish;
  form.addEventListener('agent-leave', finish);

  // Keep unrevealed messages out of the transcript, including on interruption or page exit.
  function playMessages(current, turn, messages, shown = 1) {
    turn.turns = messages.slice(0, shown);
    turn.reply = turn.turns.map(t => `${t.name}：${t.content}`).join('\n\n');
    const last = turn.turns.at(-1);
    const more = shown < messages.length && !current.queued;
    if (!more) commit(turn);
    if (current.queued) {
      const next = current.queued;
      current.queued = null;
      return perform(next);
    }
    current.status = more ? `${messages[shown].name} 正在输入… · 可以插话或停止` : '模拟中 · 随时可以插话或停止';
    draw();
    const delay = more ? Math.min(3200, 1200 + messages[shown].content.length * 32) : Math.min(6500, 1500 + last.content.length * 28);
    current.timer = setTimeout(() => {
      if (current !== run) return;
      if (!form.isConnected) return finish();
      current.timer = null;
      if (more) playMessages(current, turn, messages, shown + 1);
      else perform(makeTurn(''));
    }, delay);
  }

  // Serial requests give the director the latest completed line and any new player input.
  async function perform(job) {
    const current = run;
    const { turn, payload } = job;
    if (sim) {
      turn.firstFloor = nextFloor(chat.turns.at(-1));
      for (const id of turn.setup.character_ids) {
        if (!chat.palette.includes(id)) chat.palette.push(id);
      }
    }
    chat.pending = turn;
    chat.error = '';
    current.retry = false;
    current.status = sim ? '模拟中 · 主模型正在推进场景…' : writing ?
      (turn.word_count ? `正在接写 · 已写 ${turn.word_count} 字` : '正在生成章节…') : '正在查阅档案并生成回答…';
    draw();
    try {
      const result = await requestTurn(endpoint, payload, chat, turn, current.controller.signal);
      if (run !== current) return;
      const { direction: choice, more, sources, ...answer } = result;
      // Keep the original revision for conflict checks, even across several writing requests.
      turn.sources ??= sources;
      if (sim) return playMessages(current, turn, answer.turns);
      const previousCount = turn.word_count || 0;
      Object.assign(turn, answer);
      if (writing && choice) {
        current.segments = 0;
        current.short = false;
        current.direction = choice;
        current.status = '已暂停，选择一个方向或输入自己的想法。';
        draw();
        return;
      }
      if (writing && more) {
        payload.draft = turn.reply;
        const short = turn.word_count - previousCount < 50;
        const segmentLimit = Math.max(8, Math.ceil(payload.target_words / 1250));
        const pause = ++current.segments >= segmentLimit || (short && current.short);
        current.short = short;
        if (!pause) return perform(job);
        current.segments = 0;
        current.short = false;
        current.retry = '继续生成';
        current.status = '已暂停自动接写。可以继续生成以接近目标字数，或停止并保留草稿。';
        draw();
        return;
      }
      commit(turn);
      finish();
    } catch (error) {
      if (run !== current) return;
      chat.error = error.message;
      if (writing && (turn.reply || turn.decisions?.length)) {
        current.retry = '重试生成';
        current.status = '已保留当前进度。可重试或停止生成。';
        draw();
      } else finish();
    }
  }

  function chooseDirection(text) {
    if (!run?.direction || !text) return notify('请选择或输入创作方向');
    const { turn, payload } = run.job;
    turn.decisions ??= [];
    turn.decisions.push({ question: run.direction.question, choice: text });
    payload.decisions = turn.decisions.slice(-12);
    if (turn.reply) payload.draft = turn.reply;
    run.direction = null;
    chat.draft = '';
    perform(run.job);
  }
  direction.onclick = event => {
    const index = event.target.dataset.choice;
    if (index !== undefined && run?.direction) chooseDirection(run.direction.options[index]);
  };
  form.onsubmit = event => {
    event.preventDefault();
    if (send.disabled) return;
    const text = input.value.trim();
    if (text.length > input.maxLength) return notify('每次最多发送 4000 字，请分开发送');
    if (run?.direction) return chooseDirection(text);
    if (run?.retry) return perform(run.job);
    if (run && sim) {
      if (!text) return notify('请先输入台词或干预内容');
      const job = makeTurn(text);
      chat.draft = '';
      if (run.timer) {
        clearTimeout(run.timer);
        run.timer = null;
        if (chat.pending?.reply) commit(chat.pending);
        return perform(job);
      }
      run.queued = job;
      draw();
      return;
    }
    if (run || (!text && mode === 'ask')) return;
    const skills = new FormData(form).getAll('skills');
    if (skills.length > 3 || setup.character_ids?.length > 6) return notify('每轮最多选择 3 个 Skill 和 6 个角色');
    run = { controller: new AbortController(), skills, segments: 0 };
    const extras = [chat.attachment?.name, chat.tool_result?.name, ...chat.data.skills.filter(s => skills.includes(s.id)).map(s => s.name)].filter(Boolean).join(' · ');
    const job = makeTurn(text, extras);
    Object.assign(job.payload, { tool_result: chat.tool_result?.text, attachment: chat.attachment?.text });
    if (writing) run.job = job;
    chat.draft = '';
    perform(job);
  };
}
