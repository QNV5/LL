import {readDraft, storeDraft, diffMarkup} from './drafts.js';
import { api, editAllowed, heading, notify, pathFor, state, esc, modal, select } from './app.js';
import { renderMarkdown } from './markdown.js';

const limit = 12000;
const historyButton = '<button id="worldview-history">版本历史</button>';

export function leaveWorldview() {
  document.getElementById('worldview-dialog')?.close();
}

export function worldviewPage() {
  if (!editAllowed()) {
    return heading('世界观',historyButton) + `<article class="panel chat-markdown rich-reading">${renderMarkdown(state.project.worldview || '尚未设置世界观。')}</article>`;
  }
  return heading('世界观', historyButton + '<button class="primary" id="worldview-extract">提取世界观</button>') + `
    <section class="panel worldview-editor">
      <div class="actions worldview-categories"><label class="field">设定分类 <select id="worldview-category"></select></label>
        <button id="worldview-section">编辑分类</button><button id="worldview-new">新建分类</button></div>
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
  const key = 'll-worldview:' + project.id;
  get('history').onclick = async () => {
    const rows = await api(pathFor('/worldview/revisions'));
    if (state.project !== project || !rows.length) return;
    const labels = Object.fromEntries(rows.map(r => [r.revision, '版本 ' + r.revision + ' · ' + r.created_at]));
    modal('世界观版本历史', select('version','查看版本',labels,rows[1]?.revision || rows[0].revision) +
      '<section class="panel story-diff" id="world-compare"></section>', editAllowed() ? async f => {
      if (!confirm('还原选中版本并生成新修订？当前未提交的草稿会被替换。')) throw Error('已取消还原');
      const result = await api(path + '/worldview/revisions/' + f.get('version') + '/restore','POST',{previous_worldview:project.worldview});
      project.worldview = editor.value = original = result.worldview;
      update();
    } : null,'还原此版');
    const input = document.querySelector('[name=version]');
    input.onchange = () => {
      const old = rows.find(r => r.revision === Number(input.value));
      document.querySelector('#world-compare').innerHTML = '<h3>历史原文</h3><div class="prose">' + esc(old.content) +
        '</div><h3>与当前已保存内容对比</h3><div class="prose">' + diffMarkup(old.content,project.worldview) + '</div>';
    };
    input.onchange();
  };
  if (!editAllowed()) return;
  const editor = get('text');
  const path = pathFor();
  const save = get('save'), reset = get('reset'), status = get('status'), extract = get('extract');
  const draft = readDraft(key);
  let original = draft?.original ?? project.worldview;
  editor.value = draft?.value ?? original;

  function update() {
    const count = Array.from(editor.value).length;
    const dirty = editor.value !== original;
    storeDraft(key, dirty ? { original, value: editor.value } : null);
    const category = get('category');
    const names = [...new Set(['国家','势力','种族','规则', ...sections().map(s=>s.name)])];
    const selected = category.value;
    category.replaceChildren(...names.map(name=>new Option(name,name,false,name===selected)));
    get('count').textContent = `${count.toLocaleString()} / ${limit.toLocaleString()} 字`;
    status.textContent = count > limit ? '内容过长，请精简后再保存' :
      original !== project.worldview ? '已保存的版本有更新，请核对后再编辑' : dirty ? '未保存' : original ? '已保存' : '尚未设置';
    save.disabled = !dirty || count > limit || original !== project.worldview;
    reset.disabled = !dirty && original === project.worldview;
  }
  function sections() {
    const headings = [...editor.value.matchAll(/^##[ \t]+(.+)$/gm)];
    return headings.map((h,i) => ({name:h[1].trim(), start:h.index, end:headings[i+1]?.index ?? editor.value.length}));
  }
  function sectionForm(name) {
    const matches = sections().filter(s => s.name === name);
    if (matches.length > 1) return notify('同名二级标题有多个，请先在正文中区分名称。');
    const current = matches[0], text = editor.value;
    modal('编辑世界观分类', '<label class="field">名称<input name="title" maxlength="80" required value="' + esc(name) + '"></label>' +
      '<label class="field">设定内容<textarea name="body" rows="12">' + esc(current ? text.slice(current.start,current.end).split('\n').slice(1).join('\n').trim() : '') +
      '</textarea></label><p>每个分类对应一个二级标题，清空内容可移除该分类。应用后请保存世界观。</p>', f => {
      const title=f.get('title').trim(), body=f.get('body').trim();
      if (!title || sections().some(s=>s.name===title && s.start!==current?.start)) throw Error('请使用唯一的分类名称');
      const block = body ? '## ' + title + '\n' + body + '\n\n' : '';
      editor.value = current ? text.slice(0,current.start) + block + text.slice(current.end) : (text.trimEnd() + '\n\n' + block).trim();
      update();
      get('category').value=title;
    }, '应用到草稿');
  }
  get('new').onclick = () => sectionForm('');
  get('section').onclick = () => sectionForm(get('category').value);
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
      storeDraft(key,null);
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
