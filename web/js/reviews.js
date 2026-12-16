import {select, btn, editAllowed, esc, field, formObject, heading, modal, notify, projectAPI, refresh, register, seg, state} from './app.js';

const fieldNames = {gender:'性别',age:'年龄',appearance:'外貌',occupation:'职业',species:'种族',faction:'阵营',personality:'性格与动机',background:'背景',abilities:'能力',arc:'角色弧光',plot:'涉及剧情'};
export async function reviewsPage() {
  const rows=await projectAPI('/reviews');
  const visible=rows.filter(r=>(!state.reviewStory || r.story_id===state.reviewStory) && (state.reviewAll || r.status==='pending'));
  const groups={};
  for (const row of visible) (groups[row.story_id] ??= []).push(row);
  return heading('作品校对',editAllowed() ? btn('全书校对','review-scan','all','primary') : '') +
    '<p>对照世界观、人物、时间线、地点和前文摘要，逐章检查设定与行为、提取角色变化和伏笔。需调用已配置的文本模型，结果供作者复核。</p>' +
    '<div class="actions">' + btn(state.reviewAll?'只看待审核':'包括已处理','review-all') + btn('所有章节','review-focus') +
    state.stories.map(s=>btn(s.name,'review-focus',s.id,state.reviewStory===s.id?'selected':'')).join('') +
    (editAllowed() && state.reviewStory ? btn('校对本章','review-scan',state.reviewStory) : '') + '</div><p role="status" id="review-progress"></p>' +
    Object.values(groups).map(group=>'<h2>'+esc(group[0].name)+'</h2>'+group.map(r=>{
      const v=r.finding, stale=r.current!==r.revision;
      return `<article class="panel"><div class="bar"><h3>${esc(v.kind)} · ${esc(v.name)}</h3>${btn('查看原文 · 版本 '+r.revision,'story',r.story_id)}</div>
        <blockquote>${esc(v.quote)}</blockquote>${v.basis ? '<p>对照原文 · '+esc(v.basis)+'</p>':''}<p>${esc(v.reason)}</p>
        ${v.kind==='人设变化'?'<p>'+esc(fieldNames[v.field])+' · '+esc(v.previous)+' → '+esc(v.value)+'</p>':''}
        <div class="actions">${stale?'原文已更新，请重新校对。':''}${r.status!=='pending' ? (r.status==='confirmed'?'已确认':'已忽略') : editAllowed() ?
          (stale?'':btn('复核并确认','review-accept',r.id))+btn('忽略','review-reject',r.id):''}</div></article>`;
    }).join('')).join('') + (visible.length?'':'<p>当前范围暂无校对项。</p>');
}

export function bindReviews() {
  register('review-focus',id=>{state.reviewStory=id;refresh();});
  register('review-all',()=>{state.reviewAll=!state.reviewAll;refresh();});
  register('review-scan',async (id,button)=>{
    const rows=state.stories.filter(s=>id==='all'||s.id===id);
    if (!rows.length || !confirm('将逐篇发送 '+rows.length+' 篇原文、前文摘要、世界观及公开资料至文本模型。长篇会分段计费，继续？')) return;
    const progress=document.querySelector('#review-progress');
    button.disabled=true;
    const failures=[];
    let count=0;
    for (const [i,s] of rows.entries()) {
      if (!button.isConnected) return;
      progress.textContent='正在校对 '+(i+1)+' / '+rows.length+' · '+s.name;
      try { count+=(await projectAPI('/stories/'+seg(s.id)+'/review','POST',{})).count; }
      catch (error) { failures.push(s.name+' · '+error.message); }
    }
    if (!button.isConnected) return;
    await refresh();
    const output=document.querySelector('#review-progress');
    if (output) output.textContent='完成 '+(rows.length-failures.length)+' 篇，发现 '+count+' 项。'+failures.join(' / ');
  });
  register('review-reject',async id=>{await projectAPI('/reviews/'+seg(id),'POST',{status:'rejected'});await refresh();});
  register('review-accept',async id=>{
    const row=(await projectAPI('/reviews')).find(r=>r.id===id);
    if (!row) throw Error('建议已过期');
    const v=row.finding;
    let fields='<blockquote>'+esc(v.quote)+'</blockquote><p>'+esc(v.reason)+'</p>';
    if (v.kind==='新增角色') fields+=field('name','姓名',v.name)+field('value','背景',v.quote,'textarea');
    else if (v.kind==='回收线索') fields+=select('clue_id','关联并标记为已回收',{'':'仅确认校对结果',...Object.fromEntries(state.library.records.filter(r=>r.kind==='clue' && !r.data.complete).map(r=>[r.id,r.name]))});
    else if (v.kind==='伏笔') fields+=field('name','伏笔名称',v.quote.slice(0,60))+
      select('expected','预计回收章节',{'':'待安排',...Object.fromEntries(state.stories.map(s=>[s.id,s.name]))});
    else if (v.kind==='人设变化') fields+='<p>原内容 · '+esc(v.previous)+'</p>'+field('value',fieldNames[v.field],v.value,'textarea');
    else fields+='<p>仅记录复核状态，正文保持原样。</p>';
    modal('复核 · '+v.kind,fields,async f=>{
      await projectAPI('/reviews/'+seg(id),'POST',{...formObject(f),clue_revision:state.library.records.find(r=>r.id===f.get('clue_id'))?.revision,status:'confirmed'});
      notify('已确认');await refresh();
    },'确认');
  });
}
