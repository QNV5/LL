"""Cross-work references and reports owned by the group."""
import json

from archive_app.domain import core
from archive_app.common import Error


def init(db):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS work_groups(id TEXT PRIMARY KEY, name TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS group_members(
            group_id TEXT REFERENCES work_groups(id), project_id TEXT REFERENCES projects(id),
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
    ''')


def members(db, group):
    if not db.execute('SELECT 1 FROM work_groups WHERE id=?',(group,)).fetchone():
        raise Error(404,'项目组不存在')
    return {r['id']:r['name'] for r in db.execute('''SELECT p.id,p.name FROM group_members m
        JOIN projects p ON p.id=m.project_id WHERE m.group_id=? AND p.deleted_at IS NULL ORDER BY p.name,p.id''',(group,))}


def catalog(db, group):
    works = members(db, group)
    sources = []
    for table in core.FIELDS:
        rows = db.execute(f'''SELECT e.id,e.name,e.project_id,e.revision FROM {table} e
            JOIN group_members m ON m.project_id=e.project_id JOIN projects p ON p.id=e.project_id
            WHERE m.group_id=? AND p.deleted_at IS NULL AND e.deleted_at IS NULL ORDER BY e.name,e.id''',(group,))
        sources.extend(dict(r, kind=table) for r in rows)
    appearances = [dict(r) for r in db.execute('''SELECT a.source,a.character_id,a.target,c.name
        FROM group_appearances a JOIN characters c ON c.id=a.character_id WHERE a.group_id=? AND c.deleted_at IS NULL''',(group,))
        if r['target'] in works and r['source'] in works]
    reports = [dict(r, sources=json.loads(r['sources'])) for r in db.execute(
        'SELECT * FROM group_reports WHERE group_id=? ORDER BY created_at DESC,rowid DESC',(group,))]
    return dict(works=works,sources=sources,appearances=appearances,reports=reports)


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


def handle(db, method, parts, body):
    if parts[0]!='groups': return NotImplemented
    if len(parts)==1 and method=='GET':
        return [dict(r) for r in db.execute('SELECT * FROM work_groups ORDER BY name,id')]
    if len(parts)==1 and method=='POST':
        group = core.new_id()
        name = core._text(body.get('name'),'组名',120,True)
        projects = body.get('projects')
        if not isinstance(projects,list) or not all(isinstance(p,str) for p in projects) or len(set(projects))<2:
            raise Error(400,'请选择至少两部作品')
        for p in set(projects): core.get_project(db,p)
        db.execute('INSERT INTO work_groups VALUES(?,?)',(group,name))
        db.executemany('INSERT INTO group_members VALUES(?,?)',[(group,p) for p in set(projects)])
        return {'id':group}
    if len(parts)==2 and method=='GET': return catalog(db,parts[1])
    if len(parts)==3 and method=='POST':
        group, action = parts[1:]; works = members(db,group)
        if action=='members':
            project = core._text(body.get('project_id'),'作品',80,True)
            core.get_project(db,project)
            db.execute('INSERT OR IGNORE INTO group_members VALUES(?,?)',(group,project))
            return {'ok':True}
        if action=='appearances':
            source, target, char = [core._text(body.get(k),k,80,True) for k in ('source','target','character_id')]
            if source==target or source not in works or target not in works:
                raise Error(400,'请选择组内另一部作品')
            core.entity(db,'characters',source,char)
            db.execute('INSERT OR IGNORE INTO group_appearances VALUES(?,?,?,?)',(group,source,char,target))
            return {'ok':True}
    raise Error(404,'项目组接口不存在')
