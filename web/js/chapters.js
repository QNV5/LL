import {btn, editAllowed, esc, modal, notify, pathFor, projectAPI, refresh, register, select, state} from './app.js';

export function branches() {
  return {main:'主线',...Object.fromEntries(state.stories.filter(r=>r.branch).map(s=>[s.branch,s.branch]))};
}
export function chapterDirectory() {
  const rows=state.stories.filter(s=>!state.branch || state.branch===(s.branch||'main'));
  const allow=editAllowed() && !state.branch;
  let volume;
  const clues=state.library.records.filter(r=>r.kind==='clue' && !r.data.complete);
  return '<details class="panel" id="chapter-directory"><summary>卷章目录 · '+rows.length+' 篇</summary>'+
    (allow?'<p>拖动标题到目标章节前，或拖到卷名后加入该卷。拖动后自动保存全书顺序。</p>':'')+
    rows.map(s=>{
      const header=s.volume===volume?'':'<h3 data-volume="'+esc(s.volume)+'">'+esc(s.volume||'未分卷')+'</h3>';
      volume=s.volume;
      const fork=state.stories.find(t=>t.id===s.fork_id);
      const reminders=clues.filter(r=>r.data.expected===s.id).map(r=>r.name);
      return header+`<div class="row chapter-line" draggable="${allow}" data-story="${esc(s.id)}">
        ${btn(s.name,'story',s.id,'link-btn')}<small>${reminders.length?'待回收 · '+esc(reminders.join('、'))+' / ':''}${esc(s.branch || '主线')}${fork?' · 分叉自 '+esc(fork.name):''}</small></div>`;
    }).join('')+'</details>';
}
export function wireDirectory() {
  const list=document.querySelector('#chapter-directory');
  if (!list || !editAllowed() || state.branch) return;
  let moving;
  list.ondragstart=e=>{
    moving=e.target.closest('[data-story]')?.dataset.story;
    if (moving) e.dataTransfer.setData('text/plain',moving);
  };
  list.ondragover=e=>{if (moving) e.preventDefault();};
  list.ondragend=()=>{moving=null;};
  list.ondrop=async e=>{
    e.preventDefault();
    const target=e.target.closest('[data-story],[data-volume]');
    if (!target || !moving || target.dataset.story===moving) return;
    const rows=state.stories.map(({id,revision,volume})=>({id,revision,volume}));
    const row=rows.splice(rows.findIndex(s=>s.id===moving),1)[0];
    const index=target.hasAttribute('data-volume') ? rows.findLastIndex(s=>s.volume===target.dataset.volume)+1 :
      rows.findIndex(s=>s.id===target.dataset.story);
    row.volume=target.dataset.volume ?? rows[index].volume;
    rows.splice(index,0,row);
    moving=null;
    try {
      await projectAPI('/reorder','POST',{stories:rows});
      await refresh();
      const directory=document.querySelector('#chapter-directory');
      if (directory) directory.open=true;
      notify('目录与创作顺序已更新');
    } catch (err) { notify(err.message); }
  };
}
export function bindChapters() {
  register('book-export',()=>{
    modal('全书导出',select('format','文件格式',{md:'Markdown',txt:'TXT',docx:'Word'})+
      select('branch','世界线',{'':'全部',...branches()},state.branch)+
      '<label><input type="checkbox" name="summary" value="1"> 包含章节摘要</label><p>按当前目录顺序导出剧情、事件和笔记。正文中的 Markdown 标记按原文保留。</p>',
      f=>{location.href='/api'+pathFor('/book?')+new URLSearchParams(f);},'下载');
  });
}
