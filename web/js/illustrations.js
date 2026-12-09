import { bindModelPicker, modelPickerFields } from './ai-model-picker.js';
import {api, state, esc, seg, btn, field, select, displayName, modal, register, notify, go, refresh} from './app.js';

const formats = {openai: 'OpenAI Images 兼容', gemini: 'Gemini generateContent', sd: '本地 Stable Diffusion WebUI'};
const defaults = {
  openai: ['https://api.openai.com/v1', 'gpt-image-1'],
  gemini: ['https://generativelanguage.googleapis.com/v1beta', 'gemini-2.5-flash-image'],
  sd: ['http://127.0.0.1:7860', 'auto'],
};

function imageSettings(config) {
  modal('生图接口设置', select('format', '接口格式', formats, config.format) +
    field('base_url', '服务基础地址', config.base_url, 'url', 'required') +
    field('model', '模型名称（WebUI 可用 auto）', config.model, 'text', 'required list="ai-model-options"') + modelPickerFields +
    field('api_key', '密钥（留空保留，本机可免密）', '', 'password', 'autocomplete="new-password"') +
    '<label><input type="checkbox" name="clear_key">清除已保存的生图密钥</label>', async form => {
      await api('/image-settings', 'PATCH', {...Object.fromEntries(form), clear_key: form.has('clear_key')});
      notify('生图接口已保存'); await refresh();
    });
  const fields = document.querySelector('#editor-form').elements;
  fields.format.onchange = () => {
    const [base, model] = defaults[fields.format.value];
    fields.base_url.value = base; fields.model.value = model;
    fields.api_key.value = ''; fields.clear_key.checked = config.key_source === 'local';
  };
  fields.api_key.oninput = () => { if (fields.api_key.value) fields.clear_key.checked = false; };
  bindModelPicker(api, '/image-settings');
}

function compose(story, characters) {
  const profiles = characters.map(c => [displayName(c), ...[['身份',c.occupation],['种族',c.species],['年龄',c.age],['外貌',c.appearance],['性格',c.personality],['能力',c.abilities],['背景',c.background]].filter(([,v]) => v).map(([k,v]) => `${k}：${v.slice(0,500)}`)].join('；'));
  if (!story) return ['根据以下人设绘制角色插画。', ...profiles,
    '用姿态、表情和构图体现角色性格，保留可辨认的外貌与服饰。画面不加文字。'].join('\n\n');
  const passages = (story.content || '').split(/\n+|(?<=[。！？])\s*/u).filter(Boolean);
  const names = characters.flatMap(c => [c.name, ...(c.aliases || [])]).filter(Boolean);
  const focus = passages.findIndex(p => names.some(n => p.includes(n)));
  const scene = passages.slice(Math.max(0,focus-1)).join('').slice(0,2400);
  return [`为《${story.name}》绘制一幅叙事插画，捕捉一个明确的剧情瞬间。`, ...profiles,
    story.summary && `剧情摘要：${story.summary.slice(0,1200)}`, scene && `场景原文：${scene}`,
    !characters.length ? '根据章节描绘场景，突出原文中的环境、时间和氛围。画面不加文字。' : '让人物动作、神态和彼此位置体现此刻的剧情。根据原文安排环境、光线与构图，保留角色可辨认的外貌和服饰。选用的角色图用于保持人物一致，场景图用于还原空间。画面不加文字。'].filter(Boolean).join('\n\n').slice(0,32000);
}

function openGenerator(kind, id, config) {
  if (!config.configured) { imageSettings(config); notify('请先保存生图接口，再从角色或剧情页生成'); return; }
  const fromChar = kind === 'char';
  const initial = fromChar ? null : state.stories.find(s => s.id === id);
  const character = fromChar ? state.chars.find(c => c.id === id) : null;
  const wardrobe = character?.wardrobe || [];
  const clothing = wardrobe.length ? select('outfit', '服装（可选）', {
    '': '不指定服装', ...Object.fromEntries(wardrobe.map(item => [item, item])),
  }) : '';
  const people = fromChar ? `<p>角色 · ${esc(displayName(character))}</p>` :
    `<fieldset><legend>出场角色（可选）</legend><div class="checks">${state.chars.map(c=>`<label><input type="checkbox" name="cast" value="${esc(c.id)}"> ${esc(displayName(c))}</label>`).join('')}</div></fieldset>`;
  const path = '/projects/' + seg(state.project.id);
  modal(fromChar ? 'AI 角色插画' : 'AI 剧情插画', (fromChar ? select('chapter','参考剧情（可选）',{'':'仅使用角色人设', ...Object.fromEntries(state.stories.map(s=>[s.id,s.name]))}) : `<p>剧情 · ${esc(initial.name)}</p>`) + people + clothing +
    '<fieldset><legend>参考图（可选）</legend><div id="illustration-refs" class="image-references"></div></fieldset>' +
    field('prompt','生图提示词','','textarea','required maxlength="32000" rows="8"') +
    '<button type="button" id="refine-prompt">用文本 AI 润色提示词</button>' +
    (config.format === 'sd' ? '<p class="muted">WebUI 支持一张初始参考图。</p>' : ''), async form => {
      const cast = fromChar ? [id] : form.getAll('cast');
      if (cast.length>12) throw Error('最多可选 12 位角色');
      const result = await api(path+'/illustrations','POST',{characters:cast,story:fromChar?(form.get('chapter') || null):id,outfit:form.get('outfit') || '',references:form.getAll('ref'),prompt:form.get('prompt')});
      notify('插画已保存至媒体库'); go('assets',result.id);
    }, '生成并保存插画');
  const form = document.querySelector('#editor-form');
  const refs = form.querySelector('#illustration-refs');
  const prompt = form.elements.prompt;
  const refine = form.querySelector('#refine-prompt');
  let revision = 0;
  function update() {
    revision++;
    const cast = fromChar ? [id] : new FormData(form).getAll('cast');
    const story = fromChar ? state.stories.find(s=>s.id===form.elements.chapter.value) : initial;
    const keep = new Set(new FormData(form).getAll('ref'));
    const assets = state.assets.filter(a=>['image/png','image/jpeg','image/webp'].includes(a.mime) && (a.story_ids?.includes(story?.id)||a.character_ids.some(c=>cast.includes(c))));
    refs.innerHTML = assets.map(a=>`<label><input type="checkbox" name="ref" value="${esc(a.id)}" ${keep.has(a.id)?'checked':''}><img loading="lazy" src="/api${path}/assets/${seg(a.id)}/content" alt=""><span>${esc(a.title)} · ${a.story_ids?.includes(story?.id)?'场景':'角色'}</span></label>`).join('') || '<small>当前选择暂无关联图片。可在媒体库编辑素材关联。</small>';
    const outfit = form.elements.outfit?.value;
    const draft = compose(story,state.chars.filter(c=>cast.includes(c.id)));
    prompt.value = outfit ? `指定服装：${outfit}\n\n${draft}`.slice(0,32000) : draft;
  }
  form.querySelectorAll('[name=cast],[name=chapter],[name=outfit]').forEach(el=>el.onchange=update);
  refine.onclick = async () => {
    const current = revision, original = prompt.value;
    const generate = form.querySelector('#submit-dialog');
    if (generate.disabled) return;
    const error = form.querySelector('#form-error');
    error.textContent = '';
    generate.disabled = true;
    refine.disabled = true;
    refine.textContent = '正在优化提示词…';
    try {
      const result = await api(path+'/illustration-prompt','POST',{prompt:original});
      if (current===revision && original===prompt.value) prompt.value=result.summary;
    } catch (err) {
      if (refine.isConnected) error.textContent = `提示词优化失败：${err.message}`;
    } finally {
      if (refine.isConnected) {
        refine.disabled = false;
        refine.textContent = '用文本 AI 润色提示词';
        generate.disabled = false;
      }
    }
  };
  update();
}

export function bindIllustrations() {
  register('image-settings', async () => imageSettings(await api('/image-settings')));
  for (const kind of ['char','story']) register('illustrate-'+kind, async id=>openGenerator(kind,id,await api('/image-settings')));
}
