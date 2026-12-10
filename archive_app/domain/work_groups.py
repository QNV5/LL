"""Cross-work references and reports owned by the group."""
import json

from archive_app.domain import core
from archive_app.common import Error


def init(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS work_groups(
            id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS group_members(
            group_id TEXT REFERENCES work_groups(id), project_id TEXT REFERENCES projects(id),
            active INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(group_id,project_id));
        CREATE TABLE IF NOT EXISTS group_appearances(
            group_id TEXT NOT NULL, source TEXT NOT NULL, character_id TEXT NOT NULL, target TEXT NOT NULL,
            PRIMARY KEY(group_id,character_id,target), CHECK(source<>target),
            FOREIGN KEY(group_id,source) REFERENCES group_members(group_id,project_id),
            FOREIGN KEY(group_id,target) REFERENCES group_members(group_id,project_id),
            FOREIGN KEY(source,character_id) REFERENCES characters(project_id,id));
        CREATE TABLE IF NOT EXISTS group_reports(
            id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES work_groups(id),
            created_at TEXT NOT NULL, sources TEXT NOT NULL, summary TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS group_appearance_details(
            group_id TEXT NOT NULL, character_id TEXT NOT NULL, target TEXT NOT NULL,
            story_id TEXT NOT NULL, story_name TEXT NOT NULL, timing TEXT NOT NULL,
            mode TEXT NOT NULL, evidence TEXT NOT NULL,
            PRIMARY KEY(group_id,character_id,target,story_id,timing,mode,evidence),
            FOREIGN KEY(group_id,character_id,target)
                REFERENCES group_appearances(group_id,character_id,target) ON DELETE CASCADE);
    ''')
    columns = {row[1] for row in db.execute('PRAGMA table_info(work_groups)')}
    if 'description' not in columns:
        db.execute("ALTER TABLE work_groups ADD COLUMN description TEXT NOT NULL DEFAULT ''")
    if 'archived' not in columns:
        db.execute("ALTER TABLE work_groups ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
    for column in ('deleted_at', 'purge_at'):
        if column not in columns:
            db.execute(f'ALTER TABLE work_groups ADD COLUMN {column} TEXT')
    db.execute('DROP INDEX IF EXISTS group_purge_date')
    if 'active' not in {row[1] for row in db.execute('PRAGMA table_info(group_members)')}:
        db.execute("ALTER TABLE group_members ADD COLUMN active INTEGER NOT NULL DEFAULT 1")


def get_group(db, group, *, write=False):
    row = db.execute('SELECT * FROM work_groups WHERE id=? AND deleted_at IS NULL', (group,)).fetchone()
    if not row:
        raise Error(404,'项目组不存在')
    if write and row['archived']:
        raise Error(409, '请先取消归档，再修改项目组')
    return dict(row)


def members(db, group):
    get_group(db, group)
    return {r['id']:r['name'] for r in db.execute('''SELECT p.id,p.name FROM group_members m
        JOIN projects p ON p.id=m.project_id WHERE m.group_id=? AND m.active=1 AND p.deleted_at IS NULL ORDER BY p.name,p.id''',(group,))}


def catalog(db, group):
    works = members(db, group)
    sources = []
    for table in core.FIELDS:
        rows = db.execute(f'''SELECT e.id,e.name,e.project_id,e.revision FROM {table} e
            JOIN group_members m ON m.project_id=e.project_id JOIN projects p ON p.id=e.project_id
            WHERE m.group_id=? AND m.active=1 AND p.deleted_at IS NULL AND e.deleted_at IS NULL ORDER BY e.name,e.id''',(group,))
        sources.extend(dict(r, kind=table) for r in rows)
    appearances = [dict(r) for r in db.execute('''SELECT a.source,a.character_id,a.target,c.name
        FROM group_appearances a JOIN characters c ON c.id=a.character_id WHERE a.group_id=? AND c.deleted_at IS NULL''',(group,))
        if r['target'] in works and r['source'] in works]
    details = {}
    for row in db.execute('''SELECT character_id,target,story_id,story_name,timing,mode,evidence
                             FROM group_appearance_details WHERE group_id=? ORDER BY rowid''', (group,)):
        detail = dict(row)
        key = (detail.pop('character_id'), detail.pop('target'))
        details.setdefault(key, []).append(detail)
    for appearance in appearances:
        appearance['details'] = details.get((appearance['character_id'], appearance['target']), [])
    reports = [dict(r, sources=json.loads(r['sources'])) for r in db.execute(
        'SELECT * FROM group_reports WHERE group_id=? ORDER BY created_at DESC,rowid DESC',(group,))]
    return dict(works=works,sources=sources,appearances=appearances,reports=reports,
                archived=bool(get_group(db, group)['archived']))


def prepare(db, group, body):
    works = members(db, group)
    refs = body.get('sources')
    if not isinstance(refs,list) or not 1 <= len(refs) <= 40:
        raise Error(400,'请选择 1 至 40 项资料')
    labels, records = [], []
    for ref in refs:
        if not isinstance(ref,dict) or not all(isinstance(ref.get(k),str) for k in ('project_id','kind','id')):
            raise Error(400,'资料引用无效')
        project, kind = ref['project_id'], ref['kind']
        if project not in works or kind not in core.FIELDS:
            raise Error(400,'请选择本组作品中的资料')
        row = core.entity(db,kind,project,ref['id'])
        label = dict(project=works[project], project_id=project, kind=kind, id=row['id'], name=row['name'], revision=row['revision'])
        record = {k:row[k] for k in core.FIELDS[kind] if k!='notes' and row[k]}
        if kind=='characters':
            record['appearances'] = [works[r[0]] for r in db.execute('SELECT target FROM group_appearances WHERE group_id=? AND character_id=?',(group,row['id'])) if r[0] in works]
        labels.append(label)
        records.append(dict(source=label, data=record))
    text = json.dumps(records,ensure_ascii=False)
    if len(text)>96000:
        raise Error(413,'所选资料过长，请减少选取范围')
    return labels,text


def validated_projects(db, projects):
    if not isinstance(projects, list) or not all(isinstance(project, str) for project in projects):
        raise Error(400, '请选择至少两部作品')
    ids = set(projects)
    if len(ids) < 2:
        raise Error(400, '请选择至少两部作品')
    for project in ids:
        core.get_project(db, project)
    return ids


def prepare_appearance(db, group, body):
    works = members(db, group)
    origin, destination = (
        core._text(body.get(field), field, 80, True)
        for field in ('source_project_id', 'story_project_id')
    )
    if origin == destination or origin not in works or destination not in works:
        raise Error(400, '请选择组内不同作品的角色和剧情')
    character = core.entity(db, 'characters', origin,
                            core._text(body.get('character_id'), '角色', 80, True))
    story = core.entity(db, 'stories', destination,
                        core._text(body.get('story_id'), '剧情', 80, True))
    if not (story['content'].strip() or story['summary'].strip()):
        raise Error(422, '所选剧情没有正文或摘要')
    text = json.dumps({
        'character': {'work': works[origin], **{
            key: character[key] for key in core.CHAR
            if key not in ('notes', 'cover_asset_id') and character[key]
        }},
        'story': {'work': works[destination], 'name': story['name'],
                  'summary': story['summary'], 'content': story['content']},
    }, ensure_ascii=False)
    if len(text) > 240000:
        raise Error(413, '角色和剧情资料过长，请选择较短的剧情')
    return text, story


def appearance_analysis(summary, story):
    try:
        content = summary.strip()
        if content.startswith('```') and content.endswith('```'):
            content = content.split('\n', 1)[1][:-3]
        result = json.loads(content)
        if not isinstance(result, dict) or type(result.get('appears')) is not bool:
            raise ValueError
        fields = {}
        for key, limit in (('timing', 240), ('mode', 240), ('evidence', 1000), ('summary', 4000)):
            value = result.get(key, '')
            if not isinstance(value, str) or len(value) > limit or '\x00' in value:
                raise ValueError
            fields[key] = value.strip()
        if not fields['summary']:
            raise ValueError
    except (ValueError, IndexError):
        raise Error(502, 'AI 返回的分析格式无效，请重试') from None
    evidence = fields['evidence']
    if result['appears'] and fields['mode'] and evidence and (
        evidence in story['content'] or evidence in story['summary']
    ):
        return {**fields, 'appears': True, 'story_revision': story['revision']}
    return {'appears': False, 'summary': fields['summary']}


def save_appearance(db, group, works, body):
    source, target, character_id = [core._text(body.get(key), key, 80, True)
                                    for key in ('source', 'target', 'character_id')]
    if source == target or source not in works or target not in works:
        raise Error(400, '请选择组内另一部作品')
    core.entity(db, 'characters', source, character_id)
    mode = core._text(body.get('mode', ''), '出场方式', 240)
    timing = core._text(body.get('timing', ''), '出场时机', 240)
    evidence = core._text(body.get('evidence', ''), '出场依据', 1000)
    story_id = core._text(body.get('story_id', ''), '登场剧情', 80)
    story_name = ''
    if story_id:
        story = core.entity(db, 'stories', target, story_id)
        story_name = story['name']
        if 'story_revision' in body:
            core._require_revision({'revision': body['story_revision']}, story['revision'])
        if evidence and evidence not in story['content'] and evidence not in story['summary']:
            raise Error(409, '出场依据与当前剧情不一致，请重新分析')
    elif evidence or 'story_revision' in body:
        raise Error(400, '请选择出场依据对应的剧情')
    db.execute('INSERT OR IGNORE INTO group_appearances VALUES(?,?,?,?)',
               (group, source, character_id, target))
    if story_id or timing or mode:
        db.execute('''INSERT INTO group_appearance_details VALUES(?,?,?,?,?,?,?,?)
                      ON CONFLICT DO NOTHING''',
                   (group, character_id, target, story_id, story_name, timing, mode, evidence))
    return {'ok': True}


def add_members(db, group, projects):
    db.executemany('''INSERT INTO group_members(group_id,project_id) VALUES(?,?)
        ON CONFLICT(group_id,project_id) DO UPDATE SET active=1''',
        [(group, project) for project in projects])


def handle(db, method, parts, body):
    if parts[0]!='groups': return NotImplemented
    if not isinstance(body, dict):
        raise Error(400, '请求参数须为对象')
    if parts == ['groups', 'trash'] and method == 'GET':
        return [dict(row) for row in db.execute('''
            SELECT id,name,description,deleted_at,purge_at FROM work_groups
            WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC,id''')]
    if len(parts)==1 and method=='GET':
        return [dict(r) for r in db.execute("""SELECT g.*,
            (SELECT '/api/projects/' || a.project_id || '/assets/' || a.id || '/content'
             FROM group_members m JOIN projects p ON p.id=m.project_id
             JOIN characters c ON c.project_id=p.id
             JOIN assets a ON a.id=c.cover_asset_id AND a.project_id=p.id
             WHERE m.group_id=g.id AND m.active=1 AND p.deleted_at IS NULL AND c.deleted_at IS NULL
               AND a.deleted_at IS NULL AND a.mime LIKE 'image/%'
             ORDER BY p.name,p.id,c.name,c.id LIMIT 1) AS cover_url
            FROM work_groups g WHERE g.deleted_at IS NULL ORDER BY g.name,g.id""")]
    if len(parts)==1 and method=='POST':
        group = core.new_id()
        name = core._text(body.get('name'),'组名',120,True)
        description = core._text(body.get('description', ''), '项目组简介', 200000)
        projects = validated_projects(db, body.get('projects'))
        db.execute('INSERT INTO work_groups(id,name,description) VALUES(?,?,?)',(group,name,description))
        add_members(db, group, projects)
        return {'id':group}
    if len(parts)==2 and method=='GET': return catalog(db,parts[1])
    if len(parts)==2 and method=='DELETE':
        group = parts[1]
        result = db.execute('UPDATE work_groups SET deleted_at=?,purge_at=NULL WHERE id=? AND deleted_at IS NULL',
                            (core.now(), group))
        if not result.rowcount and not db.execute('SELECT 1 FROM work_groups WHERE id=?', (group,)).fetchone():
            raise Error(404, '项目组不存在')
        return {'id': group}
    if len(parts)==2 and method=='PATCH':
        group = parts[1]
        current = get_group(db, group, write=True)
        name = core._text(body.get('name', current['name']), '组名', 120, True)
        description = core._text(body.get('description', current['description']), '项目组简介', 200000)
        if 'projects' in body:
            projects = validated_projects(db, body['projects'])
            removed = members(db, group).keys() - projects
            # Keep memberships referenced by existing cross-work appearances for rejoining.
            db.executemany('UPDATE group_members SET active=0 WHERE group_id=? AND project_id=?',
                           [(group, project) for project in removed])
            add_members(db, group, projects)
        db.execute('UPDATE work_groups SET name=?,description=? WHERE id=?',(name,description,group))
        return {'id':group, 'name':name, 'description':description}
    if len(parts)==3 and parts[2]=='restore' and method=='POST':
        result = db.execute('UPDATE work_groups SET deleted_at=NULL,purge_at=NULL WHERE id=? AND deleted_at IS NOT NULL', (parts[1],))
        if not result.rowcount:
            raise Error(404, '找不到可恢复的项目组')
        return {'id': parts[1]}
    if len(parts)==3 and method=='POST':
        group, action = parts[1:]
        if action in ('archive', 'unarchive'):
            get_group(db, group)
            archived = action == 'archive'
            db.execute('UPDATE work_groups SET archived=? WHERE id=?', (archived, group))
            return {'id': group, 'archived': archived}
        get_group(db, group, write=True)
        works = members(db,group)
        if action=='members':
            project = core._text(body.get('project_id'),'作品',80,True)
            core.get_project(db,project)
            add_members(db, group, [project])
            return {'ok':True}
        if action=='appearances':
            return save_appearance(db, group, works, body)
    raise Error(404,'项目组接口不存在')
