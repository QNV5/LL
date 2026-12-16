"""Project, character, story, search and immutable revision storage for the archive."""

import json
import unicodedata
import uuid
from datetime import datetime, timezone

from archive_app.common import Error


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id():
    return str(uuid.uuid4())


CHAR = {
    "name": "", "custom_fields": {}, "cover_asset_id": "", "aliases": [], "tags": [], "wardrobe": [], "disambiguation": "", "gender": "",
    "age": "", "birthday": "", "species": "", "occupation": "", "faction": "",
    "role_kind": "undetermined", "story_status": "unknown", "appearance": "",
    "personality": "", "abilities": "", "background": "", "arc": "", "plot": "", "notes": "",
}
STORY = {"name": "", "volume": "", "branch": "", "fork_id": "", "kind": "event", "summary": "", "content": "", "sort_order": 0}
FIELDS = {"characters": CHAR, "stories": STORY}
RELATION_TYPES = {'friend':'朋友', 'relative':'亲属', 'enemy':'敌对', 'romantic_partner':'恋人',
         'ally':'同伴', 'rival':'竞争', 'mentor_of':'指导', 'protects':'守护',
         'crush_on':'暗恋', 'commands':'指挥', 'employs':'雇佣', 'trusts':'信任'}
SYMMETRIC_RELATIONS = frozenset({'friend', 'relative', 'enemy', 'romantic_partner', 'ally', 'rival'})
OPTION_LABELS = {
    'relation_type': RELATION_TYPES,
    'role_kind': {'undetermined':'未定', 'protagonist':'主要角色', 'supporting':'配角', 'antagonist':'反派'},
    'story_status': {'unknown':'未定', 'active':'活跃', 'exited':'已退场'},
}
ENUMS = {
    "ai_mode": {"off", "offline", "openai"},
    "role_kind": {"protagonist", "supporting", "antagonist", "undetermined"},
    "story_status": {"active", "exited", "unknown"},
    "kind": {"chapter", "event", "note"},
}
WORLDVIEW_LIMIT = 12000
LONG_FIELDS = {"description", "appearance", "personality", "abilities", "background", "arc", "plot", "notes", "summary", "content"}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def init(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
            ai_mode TEXT NOT NULL DEFAULT 'offline' CHECK(ai_mode IN ('off','offline','openai')),
            diff_ai_enabled INTEGER NOT NULL DEFAULT 0 CHECK(diff_ai_enabled IN (0,1)),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
        );
    """)
    if 'worldview' not in {row[1] for row in db.execute('PRAGMA table_info(projects)')}:
        db.execute("ALTER TABLE projects ADD COLUMN worldview TEXT NOT NULL DEFAULT ''")
    if 'diff_ai_enabled' not in {row[1] for row in db.execute('PRAGMA table_info(projects)')}:
        db.execute('ALTER TABLE projects ADD COLUMN diff_ai_enabled INTEGER NOT NULL DEFAULT 0 CHECK(diff_ai_enabled IN (0,1))')
    if 'custom_options' not in {row[1] for row in db.execute('PRAGMA table_info(projects)')}:
        db.execute("ALTER TABLE projects ADD COLUMN custom_options TEXT NOT NULL DEFAULT '{}'")
    if 'symmetric_types' not in {row[1] for row in db.execute('PRAGMA table_info(projects)')}:
        db.execute("ALTER TABLE projects ADD COLUMN symmetric_types TEXT NOT NULL DEFAULT '[]'")
    for column,kind in [('cover_asset_id',"TEXT NOT NULL DEFAULT ''"),('daily_tokens','INTEGER NOT NULL DEFAULT 0')]:
        if column not in {r[1] for r in db.execute('PRAGMA table_info(projects)')}:
            db.execute(f'ALTER TABLE projects ADD COLUMN {column} {kind}')
    for table, fields in FIELDS.items():
        columns = []
        for column, default in fields.items():
            storage_type = "INTEGER" if isinstance(default, int) else "TEXT"
            columns.append(f"{column} {storage_type} NOT NULL")
        db.execute(f"""CREATE TABLE IF NOT EXISTS {table} (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
            {', '.join(columns)}, revision INTEGER NOT NULL CHECK(revision > 0),
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT, UNIQUE(project_id,id))""")
        db.execute(f"CREATE INDEX IF NOT EXISTS {table}_visible ON {table}(project_id,deleted_at,updated_at DESC,id)")
        db.execute(f"""CREATE TABLE IF NOT EXISTS {table}_revisions (
            project_id TEXT NOT NULL, entity_id TEXT NOT NULL, revision INTEGER NOT NULL,
            snapshot TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(project_id,entity_id,revision),
            FOREIGN KEY(project_id,entity_id) REFERENCES {table}(project_id,id))""")
    for table,columns in [('characters',['custom_fields']),('stories',['volume','branch','fork_id'])]:
        for col in columns:
            if col not in {r[1] for r in db.execute(f'PRAGMA table_info({table})')}:
                default = '{}' if col=='custom_fields' else ''
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT NOT NULL DEFAULT '{default}'")
    if 'analysis_revision' not in {row[1] for row in db.execute('PRAGMA table_info(stories)')}:
        db.execute('ALTER TABLE stories ADD COLUMN analysis_revision INTEGER NOT NULL DEFAULT 1')
        # Older revisions do not contain cast membership, so only trust the current baseline.
        db.execute('UPDATE stories SET analysis_revision=revision')
    if 'wardrobe' not in {row[1] for row in db.execute('PRAGMA table_info(characters)')}:
        db.execute("ALTER TABLE characters ADD COLUMN wardrobe TEXT NOT NULL DEFAULT '[]'")
    if 'cover_asset_id' not in {row[1] for row in db.execute('PRAGMA table_info(characters)')}:
        db.execute("ALTER TABLE characters ADD COLUMN cover_asset_id TEXT NOT NULL DEFAULT ''")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS worldview_revisions (
            project_id TEXT NOT NULL REFERENCES projects(id), revision INTEGER NOT NULL,
            content TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(project_id,revision));
        INSERT OR IGNORE INTO worldview_revisions SELECT id,1,worldview,updated_at FROM projects;
        CREATE TABLE IF NOT EXISTS story_characters (
            project_id TEXT NOT NULL, story_id TEXT NOT NULL, character_id TEXT NOT NULL,
            PRIMARY KEY (project_id,story_id,character_id),
            FOREIGN KEY(project_id,story_id) REFERENCES stories(project_id,id),
            FOREIGN KEY(project_id,character_id) REFERENCES characters(project_id,id));
        CREATE INDEX IF NOT EXISTS story_characters_by_character ON story_characters(project_id,character_id);
    """)


    if 'participation' not in {r[1] for r in db.execute('PRAGMA table_info(story_characters)')}:
        db.execute("ALTER TABLE story_characters ADD COLUMN participation TEXT NOT NULL DEFAULT ''")


def _project_record(row):
    return {**dict(row), 'symmetric_types': json.loads(row['symmetric_types']), 'custom_options': json.loads(row['custom_options']), 'diff_ai_enabled': bool(row['diff_ai_enabled'])}


def get_project(db, project_id, write=False, deleted=False):
    row = db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    if not row or (row["deleted_at"] and not deleted):
        raise Error(404, "项目不存在或已移入回收站")
    if write and row["archived"]:
        raise Error(409, "请先取消归档，再修改项目资料")
    return _project_record(row)


def add_project_option(db, p, category, name, symmetric=False):
    options = get_project(db, p, write=True)['custom_options']
    if not isinstance(category, str) or category not in OPTION_LABELS:
        raise Error(400, '无效的选项类别')
    name = _text(name, '选项名称', 60, True)
    entries = options.setdefault(category, {})
    existing = [*OPTION_LABELS[category].values(), *entries.values()]
    if any(label.casefold() == name.casefold() for label in existing):
        raise Error(409, '该类别已存在同名选项')
    entries['custom:' + name] = name
    if category == 'relation_type' and symmetric is True:
        kinds = get_project(db,p)['symmetric_types'] + ['custom:' + name]
        db.execute('UPDATE projects SET symmetric_types=? WHERE id=?',(_json(kinds),p))
    db.execute('UPDATE projects SET custom_options=?,updated_at=? WHERE id=?', (_json(options), now(), p))
    return options


def _text(value, label, maximum=500, required=False):
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        raise Error(400, f"{label} 必须为不超过 {maximum} 字的文本")
    value = value.strip()
    if required and not value:
        raise Error(400, "请填写名称")
    return value


def _list(value, key):
    if not isinstance(value, list) or len(value) > 100:
        raise Error(400, f"{key} 必须是不超过 100 项的列表")
    unique = {}
    for item in value:
        item = _text(item, key, 120)
        if item:
            unique.setdefault(unicodedata.normalize("NFKC", item).casefold(), item)
    return list(unique.values())


def _fields(body, defaults, custom=None):
    result = {}
    for key, default in defaults.items():
        if key not in body:
            continue
        value = body[key]
        if key == 'worldview':
            value = _text(value, '世界观', WORLDVIEW_LIMIT)
        elif key=='custom_fields':
            if not isinstance(value,dict) or len(value)>200 or any(
                not isinstance(k,str) or len(k)>100 or type(v) not in (str,int,float,bool)
                or len(str(v))>4000 for k,v in value.items()):
                raise Error(422,'自定义字段格式错误')
        elif isinstance(default, list):
            value = _list(value, key)
        elif type(default) is bool:
            if type(value) is not bool:
                raise Error(400, f"{key} 必须为布尔值")
        elif type(default) is int:
            if type(value) is not int or abs(value) > 2**31-1:
                raise Error(400, f"{key} 必须为 32 位整数")
        else:
            value = _text(value, key, 120 if key == "name" else 200000 if key in LONG_FIELDS else 500, key == "name")
            if key in ENUMS and value not in ENUMS[key] and value not in (custom or {}).get(key, {}):
                raise Error(400, f"{key} 取值无效")
        result[key] = value
    return result


def _stored(values):
    return {k: _json(v) if isinstance(v, (dict,list)) else v for k, v in values.items()}


def _record(row):
    result = dict(row)
    for key in ("aliases", "tags", "wardrobe", "custom_fields"):
        if key in result and isinstance(result[key], str):
            result[key] = json.loads(result[key])
    return result


def _insert(db, table, fields):
    db.execute(f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})", tuple(fields.values()))


def _update(db, table, fields, where, args):
    return db.execute(f"UPDATE {table} SET {','.join(key+'=?' for key in fields)} WHERE {where}", (*fields.values(), *args)).rowcount


def entity(db, table, p, key, deleted=False):
    if table not in FIELDS:
        raise ValueError(table)
    row = db.execute(f"SELECT * FROM {table} WHERE project_id=? AND id=?", (p,key)).fetchone()
    if not row or (row["deleted_at"] and not deleted):
        raise Error(404, "此项目中没有这条记录")
    return _record(row)


def _require_revision(body, current):
    revision = body.get("revision", body.get("base_revision"))
    if type(revision) is not int:
        raise Error(400, "请提交打开档案时的 revision 版本号")
    if revision != current:
        raise Error(409, "档案已被更新，请刷新并比较后重新保存")


def _enqueue(db, p, ids):
    from archive_app.domain.relations import enqueue
    for char_id in dict.fromkeys(ids):
        enqueue(db, p, char_id)


def _story_members(db, p, sid, active=False):
    active_clause = "AND c.deleted_at IS NULL" if active else ""
    return [r[0] for r in db.execute(f"""SELECT s.character_id FROM story_characters s
        JOIN characters c ON c.project_id=s.project_id AND c.id=s.character_id
        WHERE s.project_id=? AND s.story_id=? {active_clause} ORDER BY s.character_id""", (p,sid))]


def _with_links(db, table, row):
    result = dict(row)
    if table == "stories":
        result["character_ids"] = _story_members(db, row["project_id"], row["id"], True)
    elif table == "characters":
        result["story_ids"] = [r[0] for r in db.execute("""SELECT sc.story_id FROM story_characters sc
            JOIN stories s ON s.project_id=sc.project_id AND s.id=sc.story_id
            WHERE sc.project_id=? AND sc.character_id=? AND s.deleted_at IS NULL ORDER BY s.sort_order,s.name,s.id""",
            (row["project_id"],row["id"]))]
    if table=='stories':
        result['participation']={r[0]:r[1] for r in db.execute(
            'SELECT character_id,participation FROM story_characters WHERE project_id=? AND story_id=?',
            (row['project_id'],row['id'])) if r[0] in result['character_ids'] and r[1]}
    return result


def _member_ids(db,p,values):
    if not isinstance(values,list) or len(values)>1000 or any(not isinstance(v,str) or len(v)>100 for v in values):
        raise Error(400, "character_ids 必须是角色 ID 列表（最多 1000 项）")
    result = sorted(set(values))
    for key in result:
        if not db.execute("SELECT 1 FROM characters WHERE project_id=? AND id=? AND deleted_at IS NULL",(p,key)).fetchone():
            raise Error(400, "只能关联本项目内未删除的角色")
    return result


def _save(db, table, p, body, key=None, restore_snapshot=False):
    defaults = FIELDS[table]
    old = entity(db,table,p,key) if key else None
    if old:
        _require_revision(body, old["revision"])
    changes = _fields(body, defaults, get_project(db, p)['custom_options'])
    values = {**({k:old[k] for k in defaults} if old else defaults), **changes}
    if not values["name"]:
        raise Error(400, "请填写名称")
    if table == 'characters' and restore_snapshot:
        cover = db.execute("""SELECT id FROM assets WHERE project_id=? AND id=?
            AND deleted_at IS NULL AND mime LIKE 'image/%'""", (p, old['cover_asset_id'])).fetchone()
        values['cover_asset_id'] = cover[0] if cover else ''
    elif table == 'characters' and changes.get('cover_asset_id'):
        cover = db.execute("SELECT mime FROM assets WHERE project_id=? AND id=? AND deleted_at IS NULL", (p,changes['cover_asset_id'])).fetchone()
        if not cover or not cover['mime'].startswith('image/'):
            raise Error(422, '封面须选择当前项目中未删除的媒体图片')
    key = key or new_id()
    old_members = _story_members(db,p,key,True) if table == "stories" and old else []
    members = _member_ids(db,p,body["character_ids"]) if table == "stories" and "character_ids" in body else old_members
    if table=='characters' and ('custom_fields' in changes or restore_snapshot):
        from archive_app.domain.organizer import validate_values
        values['custom_fields']=validate_values(db,p,changes.get('custom_fields',{}),old,restore=restore_snapshot)
    if table=='stories' and changes.get('fork_id'):
        if changes['fork_id']==key: raise Error(422,'不能从当前章节分叉')
        if not old or changes['fork_id']!=old['fork_id']:
            entity(db,'stories',p,changes['fork_id'])
    participation = body.get('participation',{}) if table=='stories' else {}
    if not isinstance(participation,dict) or not set(participation).issubset(members):
        raise Error(422,'参与说明必须对应已选角色')
    old_roles = dict(db.execute('SELECT character_id,participation FROM story_characters WHERE project_id=? AND story_id=?',(p,key))) if table=='stories' else {}
    roles = {cid:_text(text,'参与说明',2000) for cid,text in participation.items()}
    role_changed = any(text!=old_roles.get(cid,'') for cid,text in roles.items())
    changed = {k for k in defaults if not old or old[k] != values[k]}
    if old and not changed and not role_changed and old_members == members and not restore_snapshot:
        return _with_links(db,table,old)
    stamp = now()
    rev = old["revision"] + 1 if old else 1
    data = {**_stored(values),"revision":rev,"updated_at":stamp}
    analyze_story = table == 'stories' and (not old or bool(changed & {'content','summary'}) or old_members != members)
    if analyze_story:
        data['analysis_revision']=rev
    if old:
        if not _update(db,table,data,"project_id=? AND id=? AND revision=? AND deleted_at IS NULL",(p,key,old["revision"])):
            raise Error(409,"档案已被更新，请刷新后再保存")
    else:
        _insert(db,table,{**data,"id":key,"project_id":p,"created_at":stamp})
    if table == "stories" and old_members != members:
        # Retain hidden bindings to independently trashed characters on ordinary edits.
        db.executemany("DELETE FROM story_characters WHERE project_id=? AND story_id=? AND character_id=?",[(p,key,c) for c in set(old_members)-set(members)])
        db.executemany("INSERT INTO story_characters(project_id,story_id,character_id) VALUES (?,?,?)", [(p,key,c) for c in set(members)-set(old_members)])
    if roles:
        db.executemany('UPDATE story_characters SET participation=? WHERE project_id=? AND story_id=? AND character_id=?',
                       [(text,p,key,cid) for cid,text in roles.items()])
    _insert(db,table+"_revisions",{"project_id":p,"entity_id":key,"revision":rev,"snapshot":_json(values),"created_at":stamp})
    db.execute("UPDATE projects SET updated_at=? WHERE id=?",(stamp,p))
    if table == "characters" and (not old or changed-{"notes", "cover_asset_id", "custom_fields"}):
        _enqueue(db,p,[key])
    if analyze_story:
        from archive_app.domain.relations import enqueue_story
        enqueue_story(db,p,key)
    return _with_links(db,table,entity(db,table,p,key))


def _project_list(db, deleted=False):
    condition = 'IS NOT NULL' if deleted else 'IS NULL'
    cover = """(SELECT '/api/projects/' || a.project_id || '/assets/' || a.id || '/content'
                 FROM characters c JOIN assets a ON a.id=c.cover_asset_id AND a.project_id=c.project_id
                 WHERE c.project_id=p.id AND c.deleted_at IS NULL AND a.deleted_at IS NULL
                   AND a.mime LIKE 'image/%' ORDER BY c.name,c.id LIMIT 1)""" if _assets_exist(db) else 'NULL'
    if _assets_exist(db):
        cover = f"""coalesce((SELECT '/api/projects/'||a.project_id||'/assets/'||a.id||'/content'
            FROM assets a WHERE a.id=p.cover_asset_id AND a.project_id=p.id AND a.deleted_at IS NULL
            AND a.mime LIKE 'image/%'),{cover})"""
    return [_project_record(row) for row in db.execute(f"""SELECT p.*,
        {cover} AS cover_url,
        (SELECT count(*) FROM characters c WHERE c.project_id=p.id AND c.deleted_at IS NULL) AS character_count,
        (SELECT count(*) FROM stories s WHERE s.project_id=p.id AND s.deleted_at IS NULL) AS story_count
        FROM projects p WHERE p.deleted_at {condition} ORDER BY p.updated_at DESC,p.id""")]


def _page(query, default=None):
    try:
        offset = int(query.get('offset',0))
        limit = int(query.get('limit',default)) if default or 'limit' in query else None
    except (TypeError,ValueError):
        raise Error(400,'无效的分页参数') from None
    if offset < 0 or (limit is not None and not 1 <= limit <= 100):
        raise Error(400,'offset 不能为负数，limit 须为 1–100')
    return offset, limit


def _match(values, term):
    term = term.casefold()
    for key, value in values:
        if isinstance(value,dict): value=[str(v) for v in value.values()]
        for text in value if isinstance(value,list) else [value]:
            if isinstance(text,str) and term in text.casefold():
                return key, text
    return None


def _listing(db,p,table,body):
    offset,limit = _page(body)
    q = _text(body.get('q',''),'搜索词',250)
    order = 'sort_order,updated_at DESC,id' if table=='stories' else 'updated_at DESC,id'
    rows = db.execute(f'SELECT * FROM {table} WHERE project_id=? AND deleted_at IS NULL ORDER BY {order}',(p,))
    result=[]
    for row in rows:
        obj=_record(row)
        if table=='characters':
            if any(body.get(k) and body[k]!=obj[k] for k in ('faction','role_kind','story_status')):
                continue
            if body.get('tag') and body['tag'].casefold() not in [v.casefold() for v in obj['tags']]:
                continue
        if q and not _match(((k,obj[k]) for k in FIELDS[table] if k!='notes'),q):
            continue
        if offset:
            offset-=1
            continue
        result.append(_with_links(db,table,obj))
        if limit and len(result)>=limit:
            break
    return result


def _assets_exist(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='assets'").fetchone())


def search_scope(db,p,body):
    scope=body.get('scope','')
    if not scope: return _search(db,p,body)
    if not isinstance(scope,str) or not isinstance(body.get('q',''),str): raise Error(422,'检索范围或检索词无效')
    ids=[r[0] for r in db.execute('SELECT id FROM projects WHERE deleted_at IS NULL ORDER BY name,id')] if scope=='all' else scope.split(',')
    offset,limit=_page(body,100)
    matches=[]
    for key in dict.fromkeys(ids):
        project=get_project(db,key)
        hits=_search(db,key,body,all_rows=True)
        if offset>=len(hits):
            offset-=len(hits)
            continue
        rows=hits[offset:offset+limit-len(matches)]
        matches.extend(dict(r,project_name=project['name']) for r in rows)
        if len(matches)>=limit: break
        offset=0
    return matches


def _search(db,p,body,all_rows=False):
    term=_text(body.get('q',''),'搜索词',250)
    offset,limit=_page(body,100)
    if not term:
        return []
    matches=[]
    shape={'characters':(['name','aliases'],['tags','occupation','faction'],[k for k in CHAR if k not in ('notes','cover_asset_id','name','aliases','tags','faction','occupation')]),
           'stories':(['name'],[],['summary','content'])}
    if _assets_exist(db):
        shape['assets']=(['title','name'],['category','tags'],['description','source','copyright'])
    for table,groups in shape.items():
        for row in db.execute(f'SELECT * FROM {table} WHERE project_id=? AND deleted_at IS NULL',(p,)):
            obj=_record(row)
            for rank,keys in enumerate(groups):
                hit=_match(((k,obj[k]) for k in keys),term)
                if hit:
                    key,value=hit
                    score = -1 if rank==0 and value.casefold()==term.casefold() else rank
                    index=value.casefold().find(term.casefold()); start=max(0,index-30)
                    matches.append((score,obj.get('updated_at') or obj['created_at'],{
                        'type':table,'id':obj['id'],'name':obj.get('title') or obj['name'],
                        'field':key,'snippet':value[start:start+120],'project_id':p}))
                    break
    matches.sort(key=lambda m:m[2]['id'])
    matches.sort(key=lambda m:m[1], reverse=True)
    matches.sort(key=lambda m:m[0])
    return [m[2] for m in (matches if all_rows else matches[offset:offset+limit])]


def _trash(db,p):
    tables=['characters','stories']+(['assets'] if _assets_exist(db) else [])
    result=[]
    for table in tables:
        result.extend({**dict(r),'type':table} for r in db.execute(
            f'SELECT id,name,project_id,deleted_at FROM {table} WHERE project_id=? AND deleted_at IS NOT NULL',(p,)))
    result.extend(dict(r,type='relationships') for r in db.execute("""SELECT r.id,r.deleted_at,
        a.name || ' · ' || r.type || ' · ' || b.name AS name FROM relationships r
        JOIN characters a ON a.id=r.source_id JOIN characters b ON b.id=r.target_id
        WHERE r.project_id=? AND r.deleted_at IS NOT NULL""",(p,)))
    result.extend(dict(r,type='timeline') for r in db.execute("SELECT id,title AS name,deleted_at FROM timeline_events WHERE project_id=? AND deleted_at IS NOT NULL",(p,)))
    return sorted(result,key=lambda r:r['deleted_at'],reverse=True)


def _world_revision(db,p,content):
    db.execute("""INSERT INTO worldview_revisions SELECT ?,coalesce(max(revision),0)+1,?,?
        FROM worldview_revisions WHERE project_id=?""",(p,content,now(),p))


def _projects(db, method, parts, body):
    defaults={'name':'','cover_asset_id':'','daily_tokens':0,'type':'其他','description':'','worldview':'','ai_mode':'offline','archived':False,'diff_ai_enabled':False}
    if len(parts)==1:
        if method=='GET':
            return _project_list(db, body.get('trash') in ('1','true',True))
        if method=='POST':
            data={**defaults,**_fields(body,defaults)}
            if data['cover_asset_id'] or data['daily_tokens']<0: raise Error(422,'项目封面或额度无效')
            if not data['name']:
                raise Error(400,'请填写项目名称')
            stamp=now(); key=new_id()
            _insert(db,'projects',{**data,'created_at':stamp,'updated_at':stamp,'id':key})
            _world_revision(db,key,data['worldview'])
            return get_project(db,key)
        return NotImplemented
    p=parts[1]
    if p=='trash' and len(parts)==2 and method=='GET':
        return _project_list(db,True)
    if len(parts)==3 and parts[2]=='restore' and method=='POST':
        get_project(db,p,deleted=True)
        db.execute('UPDATE projects SET deleted_at=NULL, updated_at=? WHERE id=? AND deleted_at IS NOT NULL',(now(),p))
        return get_project(db,p)
    if len(parts)==3 and parts[2] in ('archive','unarchive') and method=='POST':
        get_project(db,p)
        db.execute('UPDATE projects SET archived=?,updated_at=? WHERE id=?',(parts[2]=='archive',now(),p))
        return get_project(db,p)
    if len(parts)!=2:
        return NotImplemented
    row=get_project(db,p)
    if method=='GET':
        return row
    if method=='DELETE':
        db.execute('UPDATE projects SET deleted_at=?,updated_at=? WHERE id=?',(now(),now(),p))
        return {'id':p,'deleted':True}
    if method=='PATCH':
        changes=_fields(body,defaults)
        if row['archived'] and changes!={'archived':False}:
            raise Error(409,'请先取消项目归档')
        if changes.get('daily_tokens',0)<0: raise Error(422,'每日额度不能为负数')
        if changes.get('cover_asset_id') and not db.execute("""SELECT 1 FROM assets WHERE project_id=? AND id=?
                AND deleted_at IS NULL AND mime LIKE 'image/%'""",(p,changes['cover_asset_id'])).fetchone():
            raise Error(422,'请从本项目选择封面图片')
        if 'worldview' in changes and body.get('previous_worldview', row['worldview']) != row['worldview']:
            raise Error(409, '世界观已在其他页面更新，请先复制当前草稿，再刷新核对')
        if 'worldview' in changes and changes['worldview'] != row['worldview']:
            _world_revision(db,p,changes['worldview'])
        if changes:
            _update(db,'projects',{**changes,'updated_at':now()},'id=?',(p,))
        return get_project(db,p)
    return NotImplemented


def handle(db, method, parts, body):
    if not parts or parts[0]!='projects':
        return NotImplemented
    if not isinstance(body,dict):
        raise Error(400,'请求参数须为对象')
    if len(parts)<=2 or (len(parts)==3 and parts[2] in ('archive','unarchive','restore')):
        return _projects(db,method,parts,body)
    p,table=parts[1:3]
    if parts[2:4] == ['worldview','revisions']:
        current = get_project(db,p,write=method!='GET')
        if len(parts)==4 and method=='GET':
            return [dict(r) for r in db.execute('SELECT * FROM worldview_revisions WHERE project_id=? ORDER BY revision DESC',(p,))]
        if len(parts)==6 and parts[5]=='restore' and method=='POST':
            old=db.execute('SELECT content FROM worldview_revisions WHERE project_id=? AND revision=?',(p,parts[4])).fetchone()
            if not old: raise Error(404,'版本不存在')
            if current['worldview'] != body.get('previous_worldview'): raise Error(409,'世界观已更新，请重新比较')
            _world_revision(db,p,old[0])
            db.execute('UPDATE projects SET worldview=?,updated_at=? WHERE id=?',(old[0],now(),p))
            return get_project(db,p)
    if table == 'options' and len(parts) == 3:
        if method == 'GET':
            return get_project(db, p)['custom_options']
        if method == 'POST':
            return add_project_option(db, p, body.get('category'), body.get('name'), body.get('symmetric'))
        raise Error(405, '项目自定义选项支持读取和添加')
    if table not in (*FIELDS,'search','trash'):
        return NotImplemented
    get_project(db,p,write=method!='GET')
    if table in ('search','trash'):
        if len(parts)!=3 or method!='GET':
            return NotImplemented
        return search_scope(db,p,body) if table=='search' else _trash(db,p)
    if len(parts)==3:
        if method=='GET':
            return _listing(db,p,table,body)
        if method=='POST':
            return _save(db,table,p,body)
        return NotImplemented
    key=parts[3]
    tail=parts[4:]
    if tail==['restore'] and method=='POST':
        row=entity(db,table,p,key,True)
        if row['deleted_at']:
            db.execute(f'UPDATE {table} SET deleted_at=NULL,updated_at=? WHERE project_id=? AND id=?',(now(),p,key))
            if table=='characters':
                _enqueue(db,p,[key])
            else:
                from archive_app.domain.relations import enqueue_story
                enqueue_story(db,p,key)
        return _with_links(db,table,entity(db,table,p,key))
    row=entity(db,table,p,key)
    if not tail:
        if method=='GET':
            return _with_links(db,table,row)
        if method=='PATCH':
            return _save(db,table,p,body,key)
        if method=='DELETE':
            if 'revision' in body:
                _require_revision(body,row['revision'])
            db.execute(f'UPDATE {table} SET deleted_at=?,updated_at=? WHERE project_id=? AND id=?',(now(),now(),p,key))
            return {'id':key,'deleted':True}
    if tail==['revisions'] and method=='GET':
        return [{**dict(r),'snapshot':json.loads(r['snapshot'])} for r in db.execute(
            f'SELECT revision,snapshot,created_at FROM {table}_revisions WHERE project_id=? AND entity_id=? ORDER BY revision DESC',(p,key))]
    if len(tail)==3 and tail[0]=='revisions' and tail[2]=='restore' and method=='POST':
        previous=db.execute(f'SELECT snapshot FROM {table}_revisions WHERE project_id=? AND entity_id=? AND revision=?',(p,key,tail[1])).fetchone()
        if not previous:
            raise Error(404,'此版本不存在')
        _require_revision(body,row['revision'])
        snapshot=json.loads(previous[0])
        if table=='stories' and snapshot.get('fork_id'):
            origin=entity(db,'stories',p,snapshot['fork_id'],deleted=True)
            if origin['deleted_at']:
                action=body.get('fork_action')
                if action=='restore':
                    handle(db,'POST',['projects',p,'stories',origin['id'],'restore'],{})
                elif action=='skip':
                    snapshot['fork_id']=''
                else:
                    raise Error(409,'分叉来源已移入回收站，请先恢复来源或选择仅还原可用内容',
                                details={'trashed_fork':origin['name']})
        return _save(db,table,p,{**snapshot,'revision':row['revision']},key,True)
    return NotImplemented
