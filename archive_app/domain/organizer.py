"""Project-specific definitions, references and saved views."""
import json
import math
from archive_app.common import Error
from archive_app.domain import core


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS organizer(
        project_id TEXT NOT NULL REFERENCES projects(id), id TEXT NOT NULL, kind TEXT NOT NULL,
        name TEXT NOT NULL,data TEXT NOT NULL,revision INTEGER NOT NULL,removed INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(project_id,id))""")


def listing(db,p,kind=None):
    return [dict(r,data=json.loads(r['data'])) for r in db.execute(
        'SELECT * FROM organizer WHERE project_id=? ORDER BY rowid',(p,))
        if (not kind or r['kind']==kind) and (not r['removed'] or r['kind']=='field')]


def validate_values(db,p,values,old,*,restore=False):
    result=dict(old['custom_fields'] if old else {})
    definitions={r['id']:r for r in listing(db,p,'field')}
    if restore:
        # Active fields belong to the snapshot. Retired values remain accessible in the archive.
        result={k:v for k,v in result.items() if k not in definitions or definitions[k]['removed']}
    for key,value in values.items():
        item=definitions.get(key)
        if not item: raise Error(422,'自定义字段不存在')
        if item['removed'] and old: continue
        config=item['data']
        kind=config['type']
        if value=='':
            result.pop(key,None)
            continue
        if not ((kind=='text' and isinstance(value,str)) or
                (kind=='number' and type(value) in (int,float) and math.isfinite(value)) or
                (kind=='boolean' and type(value) is bool) or
                (kind=='enum' and value in config['choices'])):
            raise Error(422,'请检查字段类型 · '+item['name'])
        result[key]=value
    return result


def validate(db,p,kind,data):
    if not isinstance(data,dict) or len(core._json(data))>400000: raise Error(422,'条目内容无效')
    if kind=='field':
        if data.get('type') not in ('text','number','boolean','enum'): raise Error(422,'字段类型无效')
        choices=core._list(data.get('choices',[]),'枚举项')
        if data['type']=='enum' and not choices: raise Error(422,'请填写枚举项')
        return {'type':data['type'],'choices':choices}
    if kind=='template':
        fields=core._fields(data,{k:v for k,v in core.CHAR.items() if k not in ('name','notes','cover_asset_id')},core.get_project(db,p)['custom_options'])
        if 'custom_fields' in fields: validate_values(db,p,fields['custom_fields'],None)
        return fields
    if kind=='favorite':
        if data.get('table') not in core.FIELDS: raise Error(422,'收藏类型无效')
        core.entity(db,data['table'],p,core._text(data.get('target'),'编号',100))
        return {'table':data['table'],'target':data['target']}
    if kind=='filter':
        return core._fields(data,dict.fromkeys(('area','query','role','tag','faction','storyStatus','storyKind','storyMember','mediaKind','mediaMember','branch'),''))
    if kind not in ('place','item','organization','clue'): raise Error(422,'未知资料类型')
    values=core._fields(data,dict(aliases=[],description='',holder='',purpose='',first='',expected='',complete=False))
    if values.get('holder'): core.entity(db,'characters',p,values['holder'])
    for field in ('first','expected'):
        if values.get(field): core.entity(db,'stories',p,values[field])
    stories=data.get('stories',[])
    if not isinstance(stories,list) or len(stories)>1000: raise Error(422,'关联剧情无效')
    for sid in stories: core.entity(db,'stories',p,core._text(sid,'剧情',100))
    values['stories']=stories
    entries=data.get('entries',[])
    if not isinstance(entries,list) or len(entries)>1000: raise Error(422,'明细无效')
    values['entries']=[]
    for line in entries:
        if not isinstance(line,dict): raise Error(422,'明细格式无效')
        record=core._fields(line,dict(character='',role='',start='',end=''))
        if record.get('character'):
            core.entity(db,'characters',p,record['character'])
            values['entries'].append(record)
    return values


def handle(db,method,parts,body):
    if len(parts)<3 or parts[0]!='projects' or parts[2] not in ('organizer','reorder'): return NotImplemented
    p=parts[1]
    core.get_project(db,p,write=method!='GET')
    if parts[2]=='reorder':
        if method!='POST': return NotImplemented
        rows=body.get('stories')
        live={r[0]:r[1] for r in db.execute('SELECT id,revision FROM stories WHERE project_id=? AND deleted_at IS NULL',(p,))}
        if not isinstance(rows,list) or any(not isinstance(r,dict) or not isinstance(r.get('id'),str) for r in rows) or len(rows)!=len(live) or {r['id'] for r in rows}!=live.keys():
            raise Error(409,'章节目录已变化，请刷新')
        for i,r in enumerate(rows):
            core._require_revision(r,live[r['id']])
            core._save(db,'stories',p,dict(sort_order=i+1,volume=r.get('volume',''),revision=r['revision']),r['id'])
        return {'count':len(rows)}
    if len(parts)==3 and method=='GET':
        result=listing(db,p)
        places={}
        for sid,locations in db.execute("""SELECT s.id,l.locations FROM story_locations l JOIN stories s
                ON s.id=l.story_id AND s.revision=l.revision WHERE s.project_id=? AND s.deleted_at IS NULL""",(p,)):
            for place in json.loads(locations): places.setdefault(place['name'],[]).append(sid)
        return {'records':result,'places':places}
    key=core.new_id()
    if len(parts)==4:
        key=parts[3]
        row=db.execute('SELECT * FROM organizer WHERE project_id=? AND id=? AND removed=0',(p,key)).fetchone()
        if not row: raise Error(404,'条目已删除')
        core._require_revision(body,row['revision'])
        if method=='DELETE':
            db.execute('UPDATE organizer SET removed=1,revision=revision+1 WHERE project_id=? AND id=?',(p,key))
            return {'id':key}
        if method!='PATCH' or row['kind']=='field': raise Error(405,'无法修改该条目')
        kind=row['kind']
    elif len(parts)==3 and method=='POST': kind=body.get('kind')
    else: return NotImplemented
    name=core._text(body.get('name'),'名称',120,True)
    data=validate(db,p,kind,body.get('data',{}))
    db.execute("""INSERT INTO organizer(project_id,id,kind,name,data,revision) VALUES(?,?,?,?,?,1)
        ON CONFLICT(project_id,id) DO UPDATE SET name=excluded.name,data=excluded.data,revision=revision+1""",
        (p,key,kind,name,core._json(data)))
    return {'id':key}
