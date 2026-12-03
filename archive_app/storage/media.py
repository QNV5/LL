"""Transactional project media and range streaming from SQLite blobs."""
import hashlib
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from archive_app.common import Error

MIB = 1024 * 1024
LIMIT = {'image': 20*MIB, 'audio': 100*MIB, 'video': 500*MIB}
CATEGORIES = {'portrait': 'image', 'expression': 'image', 'cg': 'image', 'voice': 'audio', 'animation': 'video', 'reference': None}


def init(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS asset_files(id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE, content BLOB NOT NULL);
      CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
        file_id INTEGER NOT NULL REFERENCES asset_files(id), name TEXT NOT NULL,title TEXT NOT NULL,
        category TEXT NOT NULL,mime TEXT NOT NULL,size INTEGER NOT NULL,created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        deleted_at TEXT, UNIQUE(project_id,id));
      CREATE INDEX IF NOT EXISTS asset_project ON assets(project_id,deleted_at);
      CREATE UNIQUE INDEX IF NOT EXISTS media_character_key ON characters(project_id,id);
      CREATE TABLE IF NOT EXISTS asset_links(project_id TEXT NOT NULL,asset_id TEXT NOT NULL,character_id TEXT NOT NULL,
        PRIMARY KEY(asset_id,character_id), FOREIGN KEY(project_id,asset_id) REFERENCES assets(project_id,id),
        FOREIGN KEY(project_id,character_id) REFERENCES characters(project_id,id));
      CREATE UNIQUE INDEX IF NOT EXISTS media_story_key ON stories(project_id,id);
      CREATE TABLE IF NOT EXISTS asset_stories(project_id TEXT NOT NULL,asset_id TEXT NOT NULL,story_id TEXT NOT NULL,
        PRIMARY KEY(asset_id,story_id), FOREIGN KEY(project_id,asset_id) REFERENCES assets(project_id,id),
        FOREIGN KEY(project_id,story_id) REFERENCES stories(project_id,id));
    ''')
    if 'outfit' not in {row[1] for row in db.execute('PRAGMA table_info(assets)')}:
        db.execute("ALTER TABLE assets ADD COLUMN outfit TEXT NOT NULL DEFAULT ''")


def detect(data, name):
    if data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR': return 'image/png'
    if data.startswith(b'\xff\xd8\xff'): return 'image/jpeg'
    if data.startswith((b'GIF87a', b'GIF89a')): return 'image/gif'
    if data[:4] == b'RIFF':
        if data[8:12] == b'WEBP': return 'image/webp'
        if data[8:12] == b'WAVE': return 'audio/wav'
    if data.startswith(b'OggS'): return 'audio/ogg'
    if data.startswith(b'ID3') or (len(data)>1 and data[0]==255 and data[1]&224==224): return 'audio/mpeg'
    if data[4:8] == b'ftyp':
        if data[8:12] in (b'M4A ', b'M4B ') or Path(name).suffix.lower()=='.m4a': return 'audio/mp4'
        return 'video/quicktime' if data[8:12]==b'qt  ' else 'video/mp4'
    if data.startswith(b'\x1a\x45\xdf\xa3') and b'webm' in data[:512]: return 'video/webm'
    raise Error(415,'无法识别媒体格式，请选择支持的图片、音频或视频。')


def project(db,p,write=False):
    record=db.execute('SELECT archived FROM projects WHERE id=? AND deleted_at IS NULL',(p,)).fetchone()
    if not record: raise Error(404,'项目不存在')
    if write and record['archived']: raise Error(409,'请先取消项目归档')


def category_for(value,mime):
    if value not in CATEGORIES or CATEGORIES[value] not in (None,mime.split('/')[0]):
        raise Error(422,'媒体分类与文件类型不匹配')
    return value


def set_links(db,p,aid,ids):
    if not isinstance(ids,list) or len(ids)>500 or not all(isinstance(i,str) for i in ids): raise Error(422,'角色绑定无效')
    ids=set(ids)
    for cid in ids:
        if not db.execute('SELECT 1 FROM characters WHERE project_id=? AND id=? AND deleted_at IS NULL',(p,cid)).fetchone(): raise Error(422,'绑定角色不属于当前项目或已删除')
    db.execute('DELETE FROM asset_links WHERE asset_id=?',(aid,))
    db.executemany('INSERT INTO asset_links VALUES(?,?,?)',[(p,aid,c) for c in ids])


def set_stories(db,p,aid,ids):
    if not isinstance(ids,list) or len(ids)>1000 or not all(isinstance(i,str) for i in ids):
        raise Error(422,'剧情关联无效')
    for sid in set(ids):
        if not db.execute('SELECT 1 FROM stories WHERE project_id=? AND id=? AND deleted_at IS NULL',(p,sid)).fetchone():
            raise Error(422,'关联剧情不存在')
    db.execute('DELETE FROM asset_stories WHERE asset_id=?',(aid,))
    db.executemany('INSERT INTO asset_stories VALUES(?,?,?)',[(p,aid,sid) for sid in set(ids)])


def describe(db,row):
    obj=dict(row); obj.pop('file_id',None)
    obj['url']=f"/api/projects/{row['project_id']}/assets/{row['id']}/content"
    obj['character_ids']=[r[0] for r in db.execute('SELECT l.character_id FROM asset_links l JOIN characters c ON c.id=l.character_id WHERE l.asset_id=? AND c.deleted_at IS NULL',(row['id'],))]
    obj['story_ids']=[r[0] for r in db.execute('SELECT l.story_id FROM asset_stories l JOIN stories s ON s.id=l.story_id WHERE l.asset_id=? AND s.deleted_at IS NULL',(row['id'],))]
    return obj


def upload(db,p,query,stream,length):
    project(db,p,True)
    if not 0<length<=LIMIT['video']: raise Error(413,'文件大小超出范围')
    name=query.get('name','').replace('\\','/').split('/')[-1][:250]
    title=query.get('title') or name
    if not name or not isinstance(title,str) or len(title)>250: raise Error(422,'请提供有效的文件名和标题')
    outfit = query.get('outfit', '')
    if not isinstance(outfit, str) or len(outfit) > 120:
        raise Error(422, '服装标记最多 120 字')
    with tempfile.TemporaryFile() as tmp:
        head=stream.read(min(length,512)); mime=detect(head,name)
        if length>LIMIT[mime.split('/')[0]]: raise Error(413,'文件超出该类型大小限制')
        kind=category_for(query.get('category','reference'),mime)
        digest=hashlib.sha256(head); tmp.write(head); left=length-len(head)
        while left:
            chunk=stream.read(min(left,MIB))
            if not chunk: raise Error(400,'上传中断')
            tmp.write(chunk); digest.update(chunk); left-=len(chunk)
        project(db,p,True)
        cursor=db.execute('INSERT OR IGNORE INTO asset_files(hash,content) VALUES(?,zeroblob(?))',(digest.hexdigest(),length))
        fileid=db.execute('SELECT id FROM asset_files WHERE hash=?',(digest.hexdigest(),)).fetchone()[0]
        if cursor.rowcount:
            tmp.seek(0)
            with db.blobopen('asset_files','content',fileid) as blob:
                while chunk:=tmp.read(MIB): blob.write(chunk)
        aid=str(uuid4()); db.execute('INSERT INTO assets(id,project_id,file_id,name,title,category,mime,size,outfit) VALUES(?,?,?,?,?,?,?,?,?)',(aid,p,fileid,name,title,kind,mime,length,outfit))
        if query.get('story_id'): set_stories(db,p,aid,[query['story_id']])
        if query.get('character_id'): set_links(db,p,aid,[query['character_id']])
    return describe(db,db.execute('SELECT * FROM assets WHERE id=?',(aid,)).fetchone())


def handle(db,method,parts,body):
    if len(parts)<3 or parts[0]!='projects' or parts[2]!='assets': return NotImplemented
    p=parts[1]; project(db,p,method!='GET')
    if len(parts)==3 and method=='GET':
        return [describe(db,r) for r in db.execute('SELECT * FROM assets WHERE project_id=? AND deleted_at IS NULL ORDER BY created_at DESC,id',(p,))]
    if len(parts)<4: return NotImplemented
    aid=parts[3]; row=db.execute('SELECT * FROM assets WHERE project_id=? AND id=?',(p,aid)).fetchone()
    if not row: raise Error(404,'资源不存在')
    if parts[4:]==['restore'] and method=='POST': db.execute('UPDATE assets SET deleted_at=NULL WHERE id=?',(aid,))
    elif row['deleted_at']: raise Error(404,'资源已删除')
    elif len(parts)==4 and method=='PATCH':
        title=body.get('title',row['title']); kind=category_for(body.get('category',row['category']),row['mime'])
        if not isinstance(title,str) or not title.strip() or len(title)>250: raise Error(422,'标题无效')
        if 'story_ids' in body: set_stories(db,p,aid,body['story_ids'])
        if 'character_ids' in body: set_links(db,p,aid,body['character_ids'])
        db.execute('UPDATE assets SET title=?,category=? WHERE id=?',(title,kind,aid))
    elif len(parts)==4 and method=='DELETE': db.execute('UPDATE assets SET deleted_at=CURRENT_TIMESTAMP WHERE id=?',(aid,))
    elif len(parts)!=4 or method!='GET': return NotImplemented
    return describe(db,db.execute('SELECT * FROM assets WHERE id=?',(aid,)).fetchone())


def serve_content(handler,db,p,aid):
    project(db,p); row=db.execute('SELECT * FROM assets WHERE project_id=? AND id=? AND deleted_at IS NULL',(p,aid)).fetchone()
    if not row: raise Error(404,'资源不存在')
    size=row['size']; start,end=0,size-1; requested=handler.headers.get('Range')
    if requested:
        m=re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})',requested)
        if m and any(m.groups()):
            lo,hi=m.groups(); start=int(lo) if lo else max(0,size-int(hi)); end=min(int(hi),end) if lo and hi else end
        else: start=size
        if start>end:
            handler.send_response(416); handler.send_header('Content-Range',f'bytes */{size}');handler.end_headers();return
    handler.send_response(206 if requested else 200); handler.send_header('Content-Type',row['mime']); handler.send_header('Accept-Ranges','bytes'); handler.send_header('Content-Length',str(end-start+1))
    if requested: handler.send_header('Content-Range',f'bytes {start}-{end}/{size}')
    handler.end_headers()
    if handler.command=='HEAD': return
    with db.blobopen('asset_files','content',row['file_id'],readonly=True) as blob:
        blob.seek(start); remaining=end-start+1
        while remaining:
            data=blob.read(min(MIB,remaining)); handler.wfile.write(data);remaining-=len(data)
