import { api, editAllowed, heading, notify, pathFor, state } from './app.js';
import { renderMarkdown } from './markdown.js';

const limit = 12000;
const drafts = new Map();

export function leaveWorldview() {
  document.getElementById('worldview-dialog')?.close();
}

export function worldviewPage() {
  if (!editAllowed()) {
    return heading('世界观') + `<article class="panel chat-markdown rich-reading">${renderMarkdown(state.project.worldview || '尚未设置世界观。')}</article>`;
  }
  return heading('世界观', '<button class="primary" id="worldview-extract">提取世界观</button>') + `
    <section class="panel worldview-editor">
      <ll-rich-editor id="worldview-text"><textarea aria-label="作品世界观" placeholder="写下作品设定，或点击「提取世界观」从全部文章中整理。"></textarea></ll-rich-editor>
      <div class="bar"><small id="worldview-count"></small><span role="status" id="worldview-status"></span></div>
      <div class="actions"><button class="primary" id="worldview-save">保存世界观</button><button id="worldview-reset">恢复已保存内容</button></div>
      <p class="muted">保存后，AI 会将这些设定作为本作品的长期记忆。清空并保存可移除设定。</p>
    </section>
    <p class="muted worldview-note">提取时会将本作品的全部文章和已保存的世界观发送至文本接口。长篇可能产生多次费用。世界观也会用于画布生成和相关的项目组分析，请勿填写私密信息。</p>
    <dialog id="worldview-dialog" aria-labelledby="worldview-dialog-title">
      <header><h2 id="worldview-dialog-title">提取世界观</h2><button id="worldview-close" aria-label="关闭">×</button></header>
      <div class="worldview-dialog-body">
        <p id="worldview-progress" role="status"></p>
        <progress id="worldview-loading" aria-label="正在提取世界观"></progress>
        <ll-rich-editor id="worldview-preview" hidden><textarea aria-label="提取的世界观"></textarea></ll-rich-editor>
      </div>
      <footer>
        <button id="worldview-stop">停止提取</button>
        <button id="worldview-retry" hidden>重试</button>
        <button id="worldview-append" hidden>追加到文末</button>
        <button id="worldview-replace" class="primary" hidden>采用设定</button>
      </footer>
    </dialog>`;
}

export function wireWorldview() {
  const project = state.project;
  const get = key => document.getElementById('worldview-' + key);
  if (!editAllowed()) return;
  const editor = get('text');
  const path = pathFor();
  const save = get('save'), reset = get('reset'), status = get('status'), extract = get('extract');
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
  editor.source.oninput = update;
  reset.onclick = () => {
    if (!confirm('放弃当前修改，恢复已保存的世界观？')) return;
    editor.value = original = project.worldview;
    update();
  };
  save.onclick = async () => {
    if (original && !editor.value.trim() && !confirm('清空这部作品的世界观？后续 AI 请求将不再附带这些设定。')) return;
    save.disabled = reset.disabled = extract.disabled = editor.inert = true;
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
      extract.disabled = editor.inert = false;
    }
  };

  const dialog = get('dialog'), progress = get('progress'), preview = get('preview');
  const stop = get('stop'), retry = get('retry'), loading = get('loading');
  const append = get('append'), replace = get('replace');
  let active;
  dialog.onclose = () => {
    if (dialog.open) return;
    active?.abort();
    active = null;
  };
  get('close').onclick = () => dialog.close();
  stop.onclick = () => {
    dialog.close();
    notify('已停止提取，已发送的请求仍可能计费。');
  };
  extract.onclick = retry.onclick = async () => {
    active?.abort();
    const controller = active = new AbortController();
    preview.hidden = append.hidden = replace.hidden = retry.hidden = true;
    loading.hidden = stop.hidden = false;
    progress.textContent = '正在按剧情顺序扫描全部章节、事件和笔记，整理世界观设定…';
    if (!dialog.open) dialog.showModal();
    try {
      const data = await api(path + '/worldview/extract', 'POST', {}, controller.signal);
      if (!dialog.open || active !== controller) return;
      preview.value = data.worldview;
      append.disabled = replace.disabled = false;
      progress.textContent = `已扫描 ${data.article_count} 篇文章，调用模型 ${data.calls} 次。可直接修改提取结果，采用并保存后生效。`;
      append.hidden = !editor.value.trim();
      replace.textContent = append.hidden ? '采用设定' : '替换编辑区';
      preview.hidden = replace.hidden = false;
    } catch (error) {
      if (controller.signal.aborted) return;
      progress.textContent = error.message;
      retry.hidden = false;
    } finally {
      if (active === controller) {
        active = null;
        loading.hidden = stop.hidden = true;
      }
    }
  };
  preview.source.oninput = () => {
    append.disabled = replace.disabled = !preview.value.trim();
  };
  function apply(extend) {
    const current = editor.value.trimEnd();
    if (!extend && current && !confirm('用提取结果替换编辑区中的全部内容？保存前可以恢复已保存的版本。')) return;
    const markdown = preview.value;
    const extra = extend && /^# 世界观\s*$/m.test(current) ? markdown.replace(/^# 世界观\s*\n/, '') : markdown;
    editor.value = extend ? current + '\n\n' + extra : markdown;
    dialog.close();
    update();
    editor.focus();
  }
  append.onclick = () => apply(true);
  replace.onclick = () => apply(false);
}
