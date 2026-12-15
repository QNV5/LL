import { api, btn, editAllowed, esc, heading, notify, pathFor, state } from './app.js';

const limit = 12000;
const drafts = new Map();
let extraction;

export function leaveWorldview() {
  extraction?.abort();
}

export function worldviewPage() {
  const project = state.project;
  if (!editAllowed()) {
    return heading('世界观') + `<section class="panel"><p class="prose">${esc(project.worldview || '尚未设置世界观。')}</p></section>`;
  }
  const source = project.story_count ? `
    <p>AI 会按剧情顺序扫描本作品已保存的全部章节、事件和笔记。</p>
    <p class="muted">将文章正文和已保存的世界观发送至文本接口。没有正文时使用摘要，跳过空白文章和回收站内容。长篇会分段处理，可能产生多次费用。</p>
    <div class="actions"><button id="worldview-extract">一键提取世界观</button><button id="worldview-stop" hidden>停止提取</button></div>
    <p role="status" id="worldview-progress"></p>` :
    `<p class="muted">还没有可提取的文章。请先在「剧情」中添加章节、事件或笔记。</p>${btn('前往剧情', 'nav', 'stories')}`;
  return heading('世界观') + `<div class="worldview-layout">
    <section class="panel worldview-editor">
      <h2><label for="worldview-text">作品设定</label></h2>
      <p class="muted">保存后，AI 每次处理本作品时都会参考这些设定。清空并保存即可移除长期记忆。</p>
      <textarea id="worldview-text" placeholder="可以从时代背景、地理环境、势力关系、能力与限制写起…" aria-describedby="worldview-count"></textarea>
      <div class="bar"><small id="worldview-count"></small><span role="status" id="worldview-status"></span></div>
      <div class="actions"><button class="primary" id="worldview-save">保存世界观</button><button id="worldview-reset">恢复已保存内容</button></div>
      <p class="muted">世界观会随请求发送给所用的模型服务，包括画布渠道和相关的项目组分析。请勿填写私密信息。</p>
    </section>
    <section class="panel worldview-source"><h2>AI 扫描全部文章</h2>${source}
      <div id="worldview-preview" hidden>
        <h3>提取预览</h3><p class="prose"></p>
        <div class="actions"><button id="worldview-append">追加到文末</button><button id="worldview-replace">替换编辑区</button></div>
        <small>采用后仍可修改，保存后才会生效。</small>
      </div>
    </section>
  </div>`;
}

export function wireWorldview() {
  if (!editAllowed()) return;
  const project = state.project;
  const path = pathFor();
  const get = key => document.getElementById('worldview-' + key);
  const editor = get('text'), save = get('save'), reset = get('reset'), status = get('status');
  const draft = drafts.get(project.id);
  let original = draft?.original ?? project.worldview;
  editor.value = draft?.value ?? original;

  function update() {
    const count = Array.from(editor.value).length;
    const dirty = editor.value !== original;
    if (dirty) drafts.set(project.id, { original, value: editor.value });
    else drafts.delete(project.id);
    get('count').textContent = `${count.toLocaleString()} / ${limit.toLocaleString()} 字`;
    status.textContent = count > limit ? '内容过长，请精简后再保存' :
      original !== project.worldview ? '已保存的版本有更新，请核对后再编辑' : dirty ? '未保存' : original ? '已保存' : '尚未设置';
    save.disabled = !dirty || count > limit || original !== project.worldview;
    reset.disabled = !dirty && original === project.worldview;
  }
  update();
  editor.oninput = update;
  reset.onclick = () => {
    if (!confirm('放弃当前修改，恢复已保存的世界观？')) return;
    editor.value = original = project.worldview;
    update();
  };
  save.onclick = async () => {
    if (original && !editor.value.trim() && !confirm('清空这部作品的世界观？后续 AI 请求将不再附带这些设定。')) return;
    save.disabled = reset.disabled = editor.readOnly = true;
    status.textContent = '保存中…';
    try {
      const result = await api(path, 'PATCH', { worldview: editor.value, previous_worldview: original });
      drafts.delete(project.id);
      if (!editor.isConnected) return;
      project.worldview = original = editor.value = result.worldview;
      update();
      notify(original ? '世界观已保存' : '世界观已清空');
    } catch (error) {
      if (!editor.isConnected) return;
      update();
      status.textContent = error.message;
    } finally {
      editor.readOnly = false;
    }
  };

  const extract = get('extract'), stop = get('stop'), progress = get('progress'), preview = get('preview');
  if (!extract) return;
  const result = preview.querySelector('p');
  extract.onclick = async () => {
    const controller = extraction = new AbortController();
    stop.hidden = false;
    extract.disabled = true;
    progress.textContent = '正在扫描全部文章，完成后可预览…';
    try {
      const data = await api(path + '/worldview/extract', 'POST', {}, controller.signal);
      if (!editor.isConnected) return;
      result.textContent = data.worldview;
      preview.hidden = false;
      progress.textContent = `已扫描 ${data.article_count} 篇有效文章，共调用 ${data.calls} 次模型。`;
    } catch (error) {
      progress.textContent = controller.signal.aborted ? '已停止，已发送的请求仍可能计费。' : error.message;
    } finally {
      if (extraction === controller) extraction = null;
      stop.hidden = true;
      extract.disabled = false;
    }
  };
  stop.onclick = leaveWorldview;
  function apply(append) {
    if (editor.readOnly) return;
    if (!append && editor.value.trim() && !confirm('用提取结果替换编辑区中的全部内容？保存前可以恢复已保存的版本。')) return;
    editor.value = (append && editor.value.trim() ? editor.value.trimEnd() + '\n\n' : '') + result.textContent;
    update();
    editor.focus();
    editor.setSelectionRange(editor.value.length, editor.value.length);
    preview.hidden = true;
  }
  get('append').onclick = () => apply(true);
  get('replace').onclick = () => apply(false);
}
