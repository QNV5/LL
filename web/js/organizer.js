import {api, btn, displayName, editAllowed, esc, field, formObject, heading, modal, pathFor, projectAPI, refresh, register, seg, select, state} from './app.js';

const labels={place:'地点',item:'道具',organization:'组织与阵营',clue:'伏笔',field:'自定义字段',template:'角色模板'};
const fieldTypes={text:'文本',number:'数字',boolean:'布尔',enum:'枚举'};
const entries=kind=>(state.library?.records || []).filter(r=>r.kind===kind);
const names=rows=>Object.fromEntries(rows.map(r=>[r.id,displayName(r)]));
const byId=id=>state.library.records.find(r=>r.id===id);
const split=value=>value.split(/[,，、\n]/).map(s=>s.trim()).filter(Boolean);
const write=(kind,name,data,id)=>projectAPI('/organizer'+(id?'/'+seg(id):''),id?'PATCH':'POST',{kind,name,data,revision:id?byId(id).revision:undefined});
const remove=row=>projectAPI('/organizer/'+seg(row.id),'DELETE',{revision:row.revision});
const charName=id=>displayName(state.chars.find(c=>c.id===id));
const chapter=id=>state.stories.find(s=>s.id===id)?.name || '剧情已移除';
const choices=(items,blank)=>({'':blank,...names(items)});

export function customFields(c) {
  return entries('field').filter(r=>!r.removed).map(r=>{
    const value=c.custom_fields?.[r.id] ?? '', key='custom.'+r.id;
    const kind=r.data.type;
    if (kind==='boolean') return select(key,r.name,{'':'未填写',true:'是',false:'否'},String(value));
    if (kind==='enum') return select(key,r.name,{'':'未填写',...Object.fromEntries(r.data.choices.map(v=>[v,v]))},value);
    return field(key,r.name,value,kind,'step="any"');
  }).join('');
}
export function customValues(f) {
  return Object.fromEntries(entries('field').filter(r=>!r.removed).map(r=>{
    const raw=f.get('custom.'+r.id);
    return [r.id,!raw?'':r.data.type==='boolean'?raw==='true':r.data.type==='number'?Number(raw):raw];
  }));
}
export function customDetails(c) {
  return entries('field').filter(r=>Object.hasOwn(c.custom_fields || {},r.id)).map(r=>{
    const v=c.custom_fields[r.id];
    return '<div><dt>'+esc(r.name)+(r.removed?'（已停用）':'')+'</dt><dd>'+esc(typeof v==='boolean'?(v?'是':'否'):v)+'</dd></div>';
  }).join('');
}

export function templateSelect() {
  return select('template','从模板预填',choices(entries('template'),'空白角色'));
}
export function wireTemplates() {
  const input=document.querySelector('#editor [name=template]');
  if (!input) return;
  input.onchange=()=>{
    const row=byId(input.value);
    if (!row) return;
    const {custom_fields,...data}=row.data;
    for (const [k,v] of Object.entries(custom_fields || {})) data['custom.'+k]=v;
    for (const [k,v] of Object.entries(data)) {
      const el=input.form.elements.namedItem(k);
      if (!el || (el.value && el.tagName!=='SELECT')) continue;
      (el.closest('ll-rich-editor') || el).value=Array.isArray(v)?v.join(k==='wardrobe'?'\n':'，'):String(v);
    }
    input.dispatchEvent(new Event('input',{bubbles:true}));
  };
}
export function favorite(table,id) {
  const saved=entries('favorite').find(r=>r.data.table===table && r.data.target===id);
  return editAllowed()?btn(saved?'取消收藏':'收藏','favorite',table+'/'+id):'';
}
export function filterTools() {
  const saved=entries('filter').filter(r=>r.data.area===state.area);
  const favorites=entries('favorite').filter(r=>r.data.table===state.area);
  const links=favorites.map(r=>{
    const row=(state.area==='characters'?state.chars:state.stories).find(c=>c.id===r.data.target);
    return row?btn('★ '+displayName(row),state.area==='characters'?'char':'story',row.id):'';
  }).join('');
  const filters=saved.map(r=>'<span class="saved-filter">'+btn(r.name,'use-filter',r.id)+
    (editAllowed()?btn('移除','remove-entry',r.id):'')+'</span>').join('');
  return (filters?'<div class="actions saved-views"><small>常用筛选</small>'+filters+'</div>':'')+
    (links?'<div class="actions saved-views"><small>收藏</small>'+links+'</div>':'');
}
function member(kind,detail={}) {
  return '<div class="form-grid">'+select('member',kind==='item'?'经手人':'成员',choices(state.chars,'不记录'),detail.character)+
    field('role',kind==='item'?'流转说明':'职务',detail.role)+field('start',kind==='item'?'取得时间':'加入时间',detail.start)+
    field('end',kind==='item'?'转交时间':'退出时间',detail.end)+'</div>';
}
function entryEditor(kind,row={}) {
  const d=row.data || {},t=kind==='item',clue=kind==='clue';
  let html=field('name','名称',row.name,'text','required maxlength="120"');
  if (kind==='field') html+=select('type','数据类型',fieldTypes)+field('choices','枚举项（逗号分隔）');
  else if (kind==='template') html+=select('source','复制公开字段及自定义字段，不含姓名、封面与私密备注',names(state.chars));
  else {
    if (kind==='place') html+=field('aliases','别名（逗号分隔）',(d.aliases || []).join('，'));
    if (t) html+=select('holder','当前持有人',choices(state.chars,'无'),d.holder)+field('purpose','用途',d.purpose);
    if (t||clue) html+=select('first',clue?'埋设章节':'首次出现',choices(state.stories,'未指定'),d.first);
    if (clue) html+=select('expected','预计回收章节',choices(state.stories,'未指定'),d.expected)+'<label><input name="complete" type="checkbox" '+(d.complete?'checked':'')+'> 已回收</label>';
    html+=field('description','说明',d.description,'textarea');
    if (t || kind==='organization') html+='<h3>'+(t?'流转历史':'成员及任职记录')+'</h3><div id="entry-members">'+(d.entries || []).map(e=>member(kind,e)).join('')+member(kind)+'</div><button type="button" id="more-members">增加记录</button>';
    html+='<h3>关联章节</h3><div class="checks">'+state.stories.map(s=>`<label><input type="checkbox" name="stories" value="${esc(s.id)}" ${d.stories?.includes(s.id)?'checked':''}> ${esc(s.name)}</label>`).join('')+'</div>';
  }
  modal((row.id?'编辑':'新增')+labels[kind],html,async f=>{
    const {name,...data}=formObject(f);
    if (kind==='template') {
      const c=state.chars.find(c=>c.id===data.source);
      if (!c) throw Error('请先建立一个角色');
      const {notes,cover_asset_id,name:unused,...publicData}=c;
      await write(kind,name,publicData);
    } else {
      if (kind==='field') data.choices=split(data.choices);
      if (kind==='place') data.aliases=split(data.aliases);
      data.stories=f.getAll('stories');
      data.complete=f.has('complete');
      data.entries=f.getAll('member').map((character,i)=>({character,role:f.getAll('role')[i],start:f.getAll('start')[i],end:f.getAll('end')[i]}));
      await write(kind,name,data,row.id);
    }
    await refresh();
  });
  const more=document.querySelector('#more-members');
  if (more) more.onclick=()=>document.querySelector('#entry-members').insertAdjacentHTML('beforeend',member(kind));
}

export function libraryPage() {
  const kind=state.libraryKind || 'place';
  const rows=entries(kind).filter(r=>!r.removed);
  const extracted=kind==='place'?Object.entries(state.library.places).map(([name,ids])=>
    '<p>'+esc(name)+' · '+ids.map(id=>btn(chapter(id),'story',id)).join('')+(editAllowed()?btn('收录','collect-place',name):'')+'</p>').join(''):'';
  const cards=rows.map(r=>{
    const d=r.data;
    const due=state.stories.findIndex(s=>s.id===d.expected);
    return `<article class="panel"><div class="bar"><h3>${esc(r.name)}</h3><div class="actions">${editAllowed()?(!['field','template'].includes(kind)?btn('编辑','edit-entry',r.id):'')+btn('删除','remove-entry',r.id):''}</div></div>
      <p>${esc([...(d.aliases || []),fieldTypes[d.type],d.choices?.join('、'),d.holder && '持有人 '+charName(d.holder),d.purpose,d.description].filter(Boolean).join(' · '))}</p>
      ${kind==='clue'?'<strong>'+(d.complete?'已回收':due>=0?'待回收 · '+esc(chapter(d.expected)):'待安排回收')+'</strong>':''}
      ${(d.entries || []).map(e=>'<p>'+esc([charName(e.character),e.role,e.start,e.end].filter(Boolean).join(' · '))+'</p>').join('')}
      <div class="actions">${d.first?btn((kind==='clue'?'埋设 · ':'首次出现 · ')+chapter(d.first),'story',d.first):''}
      ${(d.stories || []).filter(id=>state.stories.some(s=>s.id===id)).map(id=>btn(chapter(id),'story',id)).join('')}</div></article>`;
  }).join('');
  return heading('设定与模板',editAllowed()?btn('新增'+labels[kind],'add-entry',kind,'primary'):'')+
    '<div class="tabs">'+Object.entries(labels).map(([k,v])=>btn(v,'library-tab',k,k===kind?'selected':'')).join('')+'</div>'+
    (extracted?'<section class="panel"><h3>来自当前剧情版本的地点</h3>'+extracted+'</section>':'')+
    '<div class="row-list">'+(cards||'<p>尚未添加'+labels[kind]+'。</p>')+'</div>';
}

export function bindOrganizer() {
  register('library-tab',kind=>{state.libraryKind=kind;refresh();});
  register('add-entry',kind=>entryEditor(kind));
  register('edit-entry',id=>entryEditor(byId(id).kind,byId(id)));
  register('collect-place',name=>entryEditor('place',{name,data:{stories:state.library.places[name]}}));
  register('remove-entry',async id=>{
    const row=byId(id);
    if (!confirm('移除「'+row.name+'」？已有角色的自定义值将保留。')) return;
    await remove(row);await refresh();
  });
  register('favorite',async key=>{
    const [table,target]=key.split('/');
    const row=entries('favorite').find(r=>r.data.table===table && r.data.target===target);
    if(row) await remove(row); else await write('favorite','收藏',{table,target});
    await refresh();
  });
  register('save-filter',()=>{
    const filters={area:state.area,...formObject(new FormData(document.querySelector('#filters')))};
    modal('保存筛选',field('name','筛选名称','','text','required'),async f=>{await write('filter',f.get('name'),filters);await refresh();});
  });
  register('use-filter',id=>{Object.assign(state,byId(id).data,{page:1});refresh();});
  register('tag-batch',()=>{
    const rows=state.matches;
    const path=pathFor('/characters/');
    modal('批量标签',field('tags','标签（逗号分隔）','','text','required')+select('op','操作',{add:'增加',remove:'移除'})+
      '<p>作用于当前筛选的 '+rows.length+' 位角色，含其他页。提交前将确认实际影响数。</p>',async f=>{
      const tags=split(f.get('tags')),add=f.get('op')==='add';
      const affected=rows.map(c=>({c,tags:add?[...new Set([...c.tags,...tags])]:c.tags.filter(t=>!tags.includes(t))})).filter(x=>x.tags.length!==x.c.tags.length);
      if (!affected.length || !confirm('将修改 '+affected.length+' 位角色的标签，继续？')) throw Error('未修改标签');
      const results=[];
      for (const {c,tags:next} of affected) {
        try { await api(path+seg(c.id),'PATCH',{revision:c.revision,tags:next});results.push(esc(c.name)+' · 成功'); }
        catch(e) {results.push(esc(c.name)+' · '+esc(e.message)+btn('重试','tag-retry',c.id));}
      }
      await refresh();
      setTimeout(()=>{
        modal('批量结果',results.map(r=>'<p>'+r+'</p>').join(''));
        register('tag-retry',async (id,button)=>{
          const c=await api(path+seg(id));
          const values=add?[...new Set([...c.tags,...tags])]:c.tags.filter(t=>!tags.includes(t));
          await api(path+seg(id),'PATCH',{revision:c.revision,tags:values});
          button.parentElement.textContent=c.name+' · 重试成功';await refresh();
        });
      },0);
    },'预览影响');
  });
}
