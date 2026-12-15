import {api, state, pathFor, seg, esc, btn, field, select, displayName, modal, register, refresh, heading, empty, editAllowed} from './app.js';

const choices = rows => Object.fromEntries(rows.map(row => [row.id, row.name]));

export async function timelinePage(characterId = '') {
  const events = await api(pathFor('/timeline'));
  const visible = events.filter(e=>(!characterId || e.character_ids.includes(characterId)) && (!state.timelineBranch || (e.branch || 'main')===state.timelineBranch));
  const actions = editAllowed() ? btn('新增事件', 'timeline-new', characterId, 'primary') + btn('AI 分析事件', 'timeline-analyze', characterId) : '';
  const selector=select('timelineBranch','世界线',{'':'全部','main':'主线',...Object.fromEntries(events.filter(e=>e.branch).map(e=>[e.branch,e.branch]))},state.timelineBranch).replace('<select ','<select data-onchange="timelineBranch" ');
  const tools=selector+actions;
  const header = characterId ? '<div class="bar"><h2>个人时间线</h2><div class="actions timeline-tools">'+tools+'</div></div>' :
    heading('世界时间线',tools);
  if (!visible.length) return header + empty('尚无时间线事件', characterId ? '关联此角色的事件会出现在这里。' : '可手动添加事件，或从剧情中提取。');
  const characters = new Map(state.chars.map(c => [c.id, displayName(c)]));
  const stories = new Map(state.stories.map(s => [s.id, s.name]));
  return header + `<ol class="world-events">${visible.map(e => `<li class="panel"><div class="event-body"><small>${esc(e.branch || "主线")} · ${esc(e.moment || '时间未定')} · 顺序 ${esc(e.sort_order)}</small><h3>${esc(e.title)}</h3>${e.description ? `<p>${esc(e.description)}</p>` : ''}<div class="actions">${e.character_ids.map(id => btn(characters.get(id) || '角色', 'char', id)).join('')}${e.story_id ? btn('剧情 · ' + stories.get(e.story_id), 'story', e.story_id) : ''}</div></div>${editAllowed() ? `<div class="actions event-actions">${btn('编辑', 'timeline-edit', e.id)}${btn('删除', 'timeline-delete', e.id)}</div>` : ''}</li>`).join('')}</ol>`;
}

async function openEditor(id, characterId, analyze = false) {
  const path = pathFor('/timeline');
  const rows = await api(path);
  const e = id ? rows.find(row => row.id === id) : {character_ids: characterId ? [characterId] : [], sort_order:(rows.at(-1)?.sort_order || 0) + 1};
  if (!e) throw Error('事件已删除，请刷新');
  const sources = choices(state.stories);
  const aiFields = analyze ? '<fieldset><legend>分析来源</legend>' + select('source','选择剧情',sources) + '<button type="button" id="extract-events">提取候选事件</button><div id="candidate-events" aria-live="polite"></div></fieldset>' : '';
  modal(id ? '编辑时间线事件' : analyze ? '从剧情提取事件' : '新增时间线事件', aiFields + '<div class="form-grid">'+field('title','事件名称',e.title,'text','required maxlength="120"') + field('branch','世界线（留空为主线）',e.branch) + field('moment','世界内时间（可填纪年、日期或相对时间）',e.moment,'text','maxlength="120"') + field('sort_order','排列顺序（从小到大）',e.sort_order,'number','required step="1" min="-2147483647" max="2147483647"') + '</div>'+field('description','事件经过',e.description,'textarea','maxlength="4000"') + select('story_id','关联剧情',{'':e.hidden_story?'保留回收站中的剧情关联':'无',...(e.hidden_story?{unlink:'解除隐藏的剧情关联'}:{}),...choices(state.stories)},e.story_id || '') + `<fieldset><legend>关联角色</legend><div class="checks">${state.chars.map(c => `<label><input type="checkbox" name="cast" value="${esc(c.id)}" ${e.character_ids.includes(c.id)?'checked':''}> ${esc(displayName(c))}</label>`).join('')}</div></fieldset>`, async f => {
    await api(id ? path+'/'+seg(id) : path,id?'PATCH':'POST',{title:f.get('title'),branch:f.get('branch'),moment:f.get('moment'),description:f.get('description'),sort_order:Number(f.get('sort_order')),story_id:f.get('story_id')==='unlink'?'':f.get('story_id'),unlink_hidden_story:f.get('story_id')==='unlink',character_ids:f.getAll('cast'),revision:e.revision});
    await refresh();
  });
  if (!analyze) return;
  const form = document.querySelector('#editor-form');
  const extract = form.querySelector('#extract-events'), results = form.querySelector('#candidate-events');
  extract.disabled = !Object.keys(sources).length;
  if (extract.disabled) results.textContent = '请先添加剧情，再分析时间线事件。';
  extract.onclick = async () => {
    const source = form.elements.source;
    const key = source.value;
    extract.disabled = source.disabled = true;
    results.textContent = '正在分析…';
    try {
      const drafts = await api(path+'/analyze','POST',{story_id:key});
      if (!results.isConnected) return;
      results.textContent = drafts.length ? '选择一项填入下方，可修改后保存。' : '这份资料中没有可提取的事件。';
      if (!drafts.length) return;
      const choices = document.createElement('div');
      choices.className = 'actions';
      for (const draft of drafts) {
        const button = document.createElement('button');
        button.type = 'button'; button.textContent = draft.title;
        button.onclick = () => {
          for (const name of ['title','moment','description']) form.elements[name].value = draft[name];
          form.elements.story_id.value = key;
          const cast = new Set([...draft.character_ids, characterId]);
          form.querySelectorAll('[name=cast]').forEach(input => {input.checked = cast.has(input.value);});
        };
        choices.append(button);
      }
      results.append(choices);
    } catch (err) { results.textContent = err.message; }
    finally { source.disabled = extract.disabled = false; }
  };
  form.elements.source.onchange = () => {results.textContent = '';};
}

export function bindTimeline() {
  register('timeline-new', cid => openEditor('', cid));
  register('timeline-edit', id => openEditor(id,''));
  register('timeline-analyze', cid => openEditor('',cid,true));
  register('timeline-delete', async id => {
    const path = pathFor('/timeline');
    const event = (await api(path)).find(e => e.id === id);
    if (!event) throw Error('事件已删除，请刷新');
    modal('删除时间线事件',`<p>从世界时间线和所有关联角色的时间线删除《${esc(event.title)}》？可从项目回收站恢复。</p>`,async () => {
      await api(path+'/'+seg(id),'DELETE',{revision:event.revision}); await refresh();
    },'删除');
  });
}
