"""Share current public project records and media as a portable ZIP."""
import hashlib
import io
import json
import re
from datetime import datetime, timezone, timedelta
import tempfile
import zipfile
from contextlib import contextmanager

from archive_app.domain import core, organizer
from archive_app.storage import canvas_storage, media
from archive_app.domain import timeline
from archive_app.domain import relations
from archive_app.common import Error

MAX_PACKAGE = 512 * media.MIB


def export_filename(name):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', name).strip(' .')[:120] or '项目'
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d_%H%M%S')
    return f'{safe}_{stamp}.zip'


@contextmanager
def export_project(db, project_id):
    if not db.in_transaction:
        db.execute('BEGIN')
    project = core.get_project(db, project_id)
    manifest = {'schema_version': 1, 'project': {k: project[k] for k in ('name', 'description', 'type', 'worldview', 'custom_options', 'symmetric_types', 'cover_asset_id')}}
    manifest['fields'] = organizer.listing(db,project_id,'field')
    for table, fields in core.FIELDS.items():
        records = []
        for row in db.execute(f'SELECT id FROM {table} WHERE project_id=? AND deleted_at IS NULL', (project_id,)):
            item = core._with_links(db, table, core.entity(db, table, project_id, row[0]))
            records.append({k: item[k] for k in ('id', *fields, 'character_ids','participation') if k in item and k != 'notes'})
        manifest[table] = records
    manifest['relations'] = relations.handle(db,'GET',['projects',project_id,'relationships'],{})
    if not isinstance(manifest['relations'],list): raise Error(500,'无法导出关系')
    manifest['relations']=[{k:r[k] for k in ('source_id','target_id','type','description','strength','temporal_status','story_id') if k in r} for r in manifest['relations'] if not r.get('story_id') or any(s['id']==r['story_id'] for s in manifest['stories'])]
    manifest['timeline'] = timeline.listing(db,project_id)
    manifest['assets'] = []
    with tempfile.TemporaryFile() as output:
        with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_STORED) as bundle:
            written=set()
            for row in db.execute('SELECT a.*,f.hash FROM assets a JOIN asset_files f ON f.id=a.file_id WHERE a.project_id=? AND a.deleted_at IS NULL',(project_id,)):
                asset=media.describe(db,row)
                manifest['assets'].append({k:asset[k] for k in ('id','name','title','category','hash','size','character_ids','story_ids','outfit','source','copyright','description','tags','character_links','story_links')})
                if row['hash'] in written: continue
                if output.tell()+row['size']>MAX_PACKAGE: raise Error(413,'分享包过大，请使用完整数据库备份')
                with db.blobopen('asset_files','content',row['file_id'],readonly=True) as blob, bundle.open('files/'+row['hash'],'w') as target:
                    while chunk:=blob.read(media.MIB): target.write(chunk)
                written.add(row['hash'])
            available = {a['id'] for a in manifest['assets']}
            for character in manifest['characters']:
                if character.get('cover_asset_id') not in available: character['cover_asset_id'] = ''
            canvases, resources = canvas_storage.export_project_canvases(db, project_id, bundle, output, MAX_PACKAGE)
            if canvases:
                manifest.update(canvases=canvases, canvas_resources=resources)
            raw=json.dumps(manifest,ensure_ascii=False).encode('utf-8')
            if len(raw)>16*media.MIB: raise Error(413,'清单过大，请使用完整数据库备份')
            bundle.writestr('manifest.json',raw)
        if output.tell()>MAX_PACKAGE: raise Error(413,'分享包过大，请使用完整数据库备份')
        output.seek(0);yield output


def _read_manifest(bundle):
    files=bundle.infolist()
    if len(files)>10002 or sum(f.file_size for f in files)>MAX_PACKAGE or len({f.filename for f in files})!=len(files): raise Error(422,'数据包超出限制或包含重名文件')
    if 'manifest.json' not in bundle.namelist() or bundle.getinfo('manifest.json').file_size>16*media.MIB: raise Error(422,'数据包清单缺失或过大')
    m=json.loads(bundle.read('manifest.json'))
    if not isinstance(m,dict) or m.get('schema_version')!=1 or not isinstance(m.get('project'),dict): raise Error(422,'无法识别数据包版本')
    for key in ('characters','stories','relations','assets'):
        if not isinstance(m.get(key),list) or len(m[key])>10000 or any(not isinstance(r,dict) for r in m[key]): raise Error(422,'清单列表无效')
    custom = m['project'].get('custom_options', {})
    if not isinstance(custom, dict) or any(category not in core.OPTION_LABELS or not isinstance(entries, dict)
            or any(not isinstance(name, str) or code != 'custom:' + name for code, name in entries.items())
            for category, entries in custom.items()):
        raise Error(422, '项目自定义选项格式无效')
    ids={r['id'] for r in m['characters']}
    if len(ids)!=len(m['characters']) or not all(isinstance(i,str) for i in ids): raise Error(422,'角色编号重复或无效')
    story_ids = {r['id'] for r in m['stories']}
    if len(story_ids) != len(m['stories']) or any(not set(a.get('story_ids', [])).issubset(story_ids) for a in m['assets']):
        raise Error(422, '剧情引用无效')
    events=m.get('timeline',[])
    if not isinstance(events,list) or len(events)>10000 or any(not isinstance(e,dict) or
            (e.get('story_id') and e['story_id'] not in story_ids) or
            not set(e.get('character_ids',[])).issubset(ids) for e in events):
        raise Error(422,'时间线引用无效')
    asset_ids = [a['id'] for a in m['assets'] if 'id' in a]
    if any(not isinstance(aid,str) for aid in asset_ids) or len(set(asset_ids))!=len(asset_ids):
        raise Error(422,'媒体编号无效或重复')
    if any(c.get('cover_asset_id') and c['cover_asset_id'] not in asset_ids for c in m['characters']):
        raise Error(422,'角色封面引用缺失')
    allowed={'manifest.json'}
    for r in m['assets']:
        key=r['hash']; member='files/'+key
        if len(key)!=64 or any(i not in '0123456789abcdef' for i in key) or member not in bundle.namelist(): raise Error(422,'媒体引用无效')
        if bundle.getinfo(member).file_size!=r['size']: raise Error(422,'媒体大小不匹配')
        allowed.add(member)
    canvas_storage.validate_package_canvases(m, allowed, bundle)
    if allowed!=set(bundle.namelist()): raise Error(422,'数据包含未声明的文件')
    for row in [*m['stories'],*m['assets']]:
        if not set(row.get('character_ids',[])).issubset(ids): raise Error(422,'绑定角色缺失')
    if m['project'].get('cover_asset_id') and m['project']['cover_asset_id'] not in asset_ids:
        raise Error(422,'项目封面引用缺失')
    for row in m['relations']:
        if row.get('story_id') and row['story_id'] not in story_ids: raise Error(422,'关系剧情缺失')
        if not {row['source_id'],row['target_id']}.issubset(ids): raise Error(422,'关系端点缺失')
    return m


def receive(db, stream, size, commit):
    if not size or size>MAX_PACKAGE: raise Error(413,'数据包大小无效')
    try:
        with tempfile.TemporaryFile() as temp:
            remaining=size
            while remaining:
                chunk=stream.read(min(remaining,media.MIB))
                if not chunk: raise Error(400,'上传中断')
                temp.write(chunk); remaining-=len(chunk)
            with zipfile.ZipFile(temp) as bundle:
                m=_read_manifest(bundle)
                if not commit:
                    return {'name':m['project']['name'],**{k:len(m.get(k,[])) for k in ('characters','stories','assets','relations','timeline','canvases')}}
                db.execute('BEGIN IMMEDIATE')
                return import_project(db, m, bundle)[0]
    except (AttributeError,KeyError,TypeError,ValueError,zipfile.BadZipFile,NotImplementedError,RuntimeError) as exc:
        raise Error(422,'数据包无效或损坏') from exc


def import_project(db, m, bundle):
    project=core.handle(db,'POST',['projects'],{**{k:m['project'].get(k,'') for k in ('name','description','type','worldview')},'ai_mode':'off'})
    p=project['id']; ids={}; story_ids={}; asset_ids={}
    for category, entries in m['project'].get('custom_options', {}).items():
        for name in entries.values():
            core.add_project_option(db,p,category,name,'custom:'+name in m['project'].get('symmetric_types',[]))
    for definition in m.get('fields',[]):
        field_id=core._text(definition['id'],'字段编号',100,True)
        config=organizer.validate(db,p,'field',definition['data'])
        db.execute("INSERT INTO organizer VALUES(?,?,'field',?,?,1,?)",
                   (p,field_id,core._text(definition['name'],'字段名',120,True),core._json(config),int(bool(definition.get('removed')))))
    for row in m['characters']:
        data={k:row[k] for k in core.CHAR if k in row and k not in ('notes','cover_asset_id')}
        ids[row['id']]=core.handle(db,'POST',['projects',p,'characters'],data)['id']
    for row in m['stories']:
        data={k:row[k] for k in core.STORY if k in row and k!='fork_id'}
        data['participation']={ids[cid]:value for cid,value in row.get('participation',{}).items()}
        data['character_ids']=[ids[i] for i in row.get('character_ids',[])]
        story_ids[row['id']] = core.handle(db,'POST',['projects',p,'stories'],data)['id']
    for row in m['stories']:
        if row.get('fork_id') in story_ids:
            core._save(db,'stories',p,{'fork_id':story_ids[row['fork_id']],'revision':1},story_ids[row['id']])
    for event in m.get('timeline',[]):
        timeline.handle(db,'POST',['projects',p,'timeline'],{**event,
            'story_id': story_ids.get(event.get('story_id')),
            'character_ids':[ids[c] for c in event.get('character_ids',[])]})
    for row in m['assets']:
        with bundle.open('files/'+row['hash']) as stream:
            asset=media.upload(db,p,row,stream,row['size'])
        if 'id' in row: asset_ids[row['id']] = asset['id']
        actual=db.execute('SELECT f.hash FROM asset_files f JOIN assets a ON a.file_id=f.id WHERE a.id=?',(asset['id'],)).fetchone()[0]
        if actual!=row['hash']: raise Error(422,'媒体校验失败')
        media.set_stories(db,p,asset['id'],[story_ids[i] for i in row.get('story_ids',[])])
        media.set_links(db,p,asset['id'],[ids[i] for i in row['character_ids']])
        media.metadata(db,p,asset['id'],{**row,
            'story_links':{story_ids[i]:v for i,v in row.get('story_links',{}).items()},
            'character_links':{ids[i]:v for i,v in row.get('character_links',{}).items()}})
    if m['project'].get('cover_asset_id'):
        project=core.handle(db,'PATCH',['projects',p],{'cover_asset_id':asset_ids[m['project']['cover_asset_id']]})
    for row in m['characters']:
        if row.get('cover_asset_id'):
            core.handle(db,'PATCH',['projects',p,'characters',ids[row['id']]],
                {'revision':1,'cover_asset_id':asset_ids[row['cover_asset_id']]})
    for row in m['relations']:
        data={**row,'story_id':story_ids.get(row.get('story_id')),'source_id':ids[row['source_id']],'target_id':ids[row['target_id']]}
        relations.handle(db,'POST',['projects',p,'relationships'],data)
    canvas_storage.import_project_canvases(db, p, m, bundle)
    counts={key:db.execute(f'SELECT count(*) FROM {table} WHERE project_id=?',(p,)).fetchone()[0]
            for key,table in [('characters','characters'),('stories','stories'),('relations','relationships'),
                              ('timeline','timeline_events'),('assets','assets')]}
    counts['canvases']=db.execute("SELECT count(*) FROM canvas_storage WHERE owner='project' AND project_id=? AND collection='projects' AND content IS NOT NULL",(p,)).fetchone()[0]
    if any(count!=len(m.get(key,[])) for key,count in counts.items()): raise Error(422,'导入数量与预览不符')
    return {**project,'counts':counts}, ids, story_ids
