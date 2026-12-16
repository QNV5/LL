"""Named conversations are private to one project and interaction mode."""
import json

from archive_app.common import Error
from archive_app.domain import core


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,project_id TEXT NOT NULL REFERENCES projects(id),
        mode TEXT NOT NULL,name TEXT NOT NULL,transcript TEXT NOT NULL,
        revision INTEGER NOT NULL,updated_at TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS session_order ON conversations(project_id,mode,updated_at)")


def transcript(body):
    value = body.get('transcript', {})
    if not isinstance(value,dict) or any(not isinstance(value.get(k,[]),list) for k in ('turns','palette','summaries')):
        raise Error(422,'对话数据无效')
    if any(not isinstance(t,dict) for t in value.get('turns',[])):
        raise Error(422,'对话记录无效')
    return core._json(value)


def handle(db,method,parts,body):
    if len(parts) not in (3,4) or parts[0]!='projects' or parts[2]!='conversations':
        return NotImplemented
    p=parts[1]
    core.get_project(db,p,write=method!='GET')
    if len(parts)==3:
        mode=body.get('mode','ask')
        if mode not in ('ask','simulate','write'):
            raise Error(422,'未知对话方式')
        if method=='GET':
            return [dict(row) for row in db.execute("""SELECT id,name,revision,updated_at FROM conversations
                WHERE project_id=? AND mode=? ORDER BY updated_at DESC""",(p,mode))]
        if method!='POST': return NotImplemented
        key=core.new_id()
        db.execute('INSERT INTO conversations VALUES(?,?,?,?,?,1,?)',
            (key,p,mode,core._text(body.get('name','新对话'),'会话名',120,True),transcript(body),core.now()))
    else:
        key=parts[3]
        row=db.execute('SELECT * FROM conversations WHERE project_id=? AND id=?',(p,key)).fetchone()
        if not row: raise Error(404,'会话已删除')
        if method!='GET':
            core._require_revision(body,row['revision'])
            if method=='DELETE':
                db.execute('DELETE FROM conversations WHERE id=?',(key,))
                return {'id':key}
            if method!='PATCH': return NotImplemented
            db.execute('UPDATE conversations SET name=?,transcript=?,revision=revision+1,updated_at=? WHERE id=?',
                (core._text(body.get('name',row['name']),'会话名',120,True),
                 transcript(body) if 'transcript' in body else row['transcript'],core.now(),key))
    result=dict(db.execute('SELECT * FROM conversations WHERE id=?',(key,)).fetchone())
    result['transcript']=json.loads(result['transcript'])
    return result
