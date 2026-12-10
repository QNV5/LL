"""Persistence for canvas documents and their resources in the archive database."""
import json
import re
import tempfile
from uuid import uuid4

from archive_app.common import Error
from archive_app.storage.media import MIB


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS canvas_storage (
        collection TEXT NOT NULL, key TEXT NOT NULL, owner TEXT,
        project_id TEXT, content BLOB, mime TEXT,
        PRIMARY KEY (collection, key))""")
    db.execute("""CREATE INDEX IF NOT EXISTS canvas_storage_scope
        ON canvas_storage(collection, owner, project_id)""")


def binary_collection(collection):
    return collection in ('images', 'media') or bool(re.fullmatch(r'plugin-files:[a-zA-Z0-9_.-]{1,120}', collection))


def canvas_resources(document):
    for node in document['nodes']:
        metadata = node.get('metadata') or {}
        kind = node.get('type')
        if kind not in ('image', 'video', 'audio'):
            kind = metadata.get('mediaKind')
        if kind in ('image', 'video', 'audio') and metadata.get('storageKey'):
            yield ('images' if kind == 'image' else 'media'), metadata['storageKey']
        for attachment in metadata.get('attachments', []):
            if attachment.get('storageKey'):
                yield 'media', attachment['storageKey']
        for image in metadata.get('images', []):
            if image.get('storageKey'):
                yield 'images', image['storageKey']
        for ref in metadata.get('references', []):
            if ref.get('storageKey'):
                yield ('images' if ref.get('kind') == 'image' else 'media'), ref['storageKey']
    for domain in document.get('pluginDomains', []):
        for resource in domain['resources']:
            yield 'plugin-files:' + resource['owner'], resource['key']


def export_project_canvases(db, project, bundle, output, limit, *, owner='project'):
    documents = [json.loads(row[0]) for row in db.execute(
        "SELECT content FROM canvas_storage WHERE collection='projects' AND owner=? AND project_id=? AND content IS NOT NULL",
        (owner, project))]
    resources = []
    for index, (collection, key) in enumerate(sorted({ref for document in documents for ref in canvas_resources(document)})):
        row = db.execute('SELECT rowid,mime,length(content) FROM canvas_storage WHERE collection=? AND key=? AND content IS NOT NULL', (collection,key)).fetchone()
        if not row:
            raise Error(422, '画布引用的原件缺失，无法导出完整项目')
        rowid, mime, size = row
        if output.tell() + size > limit:
            raise Error(413, '分享包过大，请使用完整数据库备份')
        path = f'canvas-files/{index}'
        with db.blobopen('canvas_storage','content',rowid,readonly=True) as blob, bundle.open(path,'w') as target:
            while chunk := blob.read(MIB):
                target.write(chunk)
        resources.append({'collection':collection, 'key':key, 'path':path, 'mime':mime})
    return documents, resources


def validate_package_canvases(manifest, allowed, bundle):
    canvases = manifest.get('canvases', [])
    resources = manifest.get('canvas_resources', [])
    if not isinstance(canvases, list) or not isinstance(resources, list):
        raise Error(422, '画布清单无效')
    refs = set()
    for document in canvases:
        if not isinstance(document, dict) or document.get('schemaVersion') != 1 or not isinstance(document.get('title'), str) or not isinstance(document.get('nodes'), list) or not isinstance(document.get('connections'), list):
            raise Error(422, '画布文档无效')
        refs.update(canvas_resources(document))
    seen = set()
    for resource in resources:
        collection, key, path, mime = (resource[field] for field in ('collection', 'key', 'path', 'mime'))
        if not binary_collection(collection) or not isinstance(key, str) or not key or len(key) > 512 or not key.isprintable() or not re.fullmatch(r'canvas-files/[0-9]+', path) or path in allowed or not re.fullmatch(r'[a-zA-Z0-9!#$&^_.+-]+/[a-zA-Z0-9!#$&^_.+-]+', mime):
            raise Error(422, '画布原件清单无效')
        if (collection, key) in seen or bundle.getinfo(path).file_size > 500 * MIB:
            raise Error(422, '画布原件重复或过大')
        seen.add((collection,key))
        allowed.add(path)
    if seen != refs:
        raise Error(422, '画布原件引用不完整')


def import_project_canvases(db, project, manifest, bundle, *, owner='project'):
    for resource in manifest.get('canvas_resources', []):
        collection, key, path, mime = (resource[field] for field in ('collection', 'key', 'path', 'mime'))
        size = bundle.getinfo(path).file_size
        row = db.execute('SELECT rowid,length(content) FROM canvas_storage WHERE collection=? AND key=?', (collection,key)).fetchone()
        if row is not None and row[1] is not None and row[1] != size:
            raise Error(409, '画布原件与本机同编号文件冲突')
        new = row is None or row[1] is None
        if new:
            db.execute('INSERT INTO canvas_storage(collection,key,content,mime) VALUES (?,?,zeroblob(?),?) ON CONFLICT(collection,key) DO UPDATE SET content=excluded.content,mime=excluded.mime',
                       (collection,key,size,mime))
            row = db.execute('SELECT rowid FROM canvas_storage WHERE collection=? AND key=?', (collection,key)).fetchone()
        with bundle.open(path) as source, db.blobopen('canvas_storage','content',row[0],readonly=not new) as target:
            while chunk := source.read(MIB):
                if new:
                    target.write(chunk)
                elif target.read(len(chunk)) != chunk:
                    raise Error(409, '画布原件与本机同编号文件冲突')
    for document in manifest.get('canvases', []):
        key = str(uuid4())
        document = {**document, 'id':key, 'archiveOwner':{'kind':owner, 'id':project}}
        db.execute("INSERT INTO canvas_storage(collection,key,owner,project_id,content) VALUES ('projects',?,?,?,?)",
                   (key,owner,project,encode(document)))


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode()


def dispatch(handler, db, method, parts, query):
    if len(parts) not in (2, 3):
        raise Error(404, '画布存储路径无效')
    collection = parts[1]
    key = parts[2] if len(parts) == 3 else None
    binary = binary_collection(collection)
    if collection not in ('projects', 'chats', 'migration', 'video-proofs', 'images', 'media') and not re.fullmatch(r'plugin-files:[a-zA-Z0-9_.-]{1,120}', collection):
        raise Error(404, '画布存储集合不存在')
    if key is not None and (not key or len(key) > 512 or not key.isprintable()):
        raise Error(400, '画布存储编号无效')
    if method == 'GET':
        if key is None:
            fields = 'key' if binary else 'key, content'
            rows = db.execute(f'SELECT {fields} FROM canvas_storage WHERE collection=? AND content IS NOT NULL', (collection,))
            return handler.payload(200, [row['key'] if binary else [row['key'], json.loads(row['content'])] for row in rows])
        if not binary:
            row = db.execute('SELECT content FROM canvas_storage WHERE collection=? AND key=?', (collection, key)).fetchone()
            return handler.payload(200, json.loads(row[0]) if row and row[0] is not None else None)
        row = db.execute('SELECT rowid,mime,length(content) FROM canvas_storage WHERE collection=? AND key=? AND content IS NOT NULL',
                         (collection, key)).fetchone()
        if not row:
            raise Error(404, '画布文件不存在')
        with db.blobopen('canvas_storage', 'content', row[0], readonly=True) as blob:
            handler.send_response(200)
            handler.send_header('Content-Type', row[1] or 'application/octet-stream')
            handler.send_header('Content-Disposition', 'attachment')
            handler.send_header('Content-Length', str(row[2]))
            handler.end_headers()
            if handler.command != 'HEAD':
                while chunk := blob.read(MIB):
                    handler.wfile.write(chunk)
        return
    if key is None or method not in ('POST', 'DELETE'):
        raise Error(405, '请求方法无效')
    if method == 'DELETE':
        if collection in ('projects', 'chats'):
            db.execute('BEGIN IMMEDIATE')
            document = key
            if collection == 'chats':
                chat = db.execute("SELECT project_id FROM canvas_storage WHERE collection='chats' AND key=?", (key,)).fetchone()
                document = chat['project_id'] if chat else None
            archived = db.execute("""SELECT 1 FROM canvas_storage c JOIN work_groups g ON g.id=c.project_id
                WHERE c.collection='projects' AND c.key=? AND c.owner='group' AND g.archived=1""", (document,)).fetchone()
            if archived:
                raise Error(409, '请先取消归档，再修改项目组画布')
        db.execute("""INSERT INTO canvas_storage(collection,key) VALUES (?,?)
            ON CONFLICT(collection,key) DO UPDATE SET content=NULL,mime=NULL""", (collection,key))
        db.commit()
        return handler.payload(200, True)

    migrate = query.get('migrate') == '1'
    if binary:
        save_file(handler, db, collection, key, migrate)
        db.commit()
        return handler.payload(200, True)
    length = handler.length(32 * MIB)
    raw = handler.rfile.read(length)
    if len(raw) != length:
        raise Error(400, '画布保存中断')
    owner = project = None
    value = json.loads(raw)
    if collection == 'projects':
        if (not isinstance(value, dict) or value.get('id') != key or value.get('schemaVersion') != 1
                or not isinstance(value.get('nodes'), list) or not isinstance(value.get('connections'), list)):
            raise Error(422, '画布文档无效')
        scope = value.get('archiveOwner')
        if scope is not None:
            if not isinstance(scope, dict) or scope.get('kind') not in ('project','group') or not isinstance(scope.get('id'), str):
                raise Error(422, '画布归属无效')
            owner, project = scope['kind'], scope['id']
            if owner == 'project':
                present = db.execute('SELECT 1 FROM projects WHERE id=?', (project,)).fetchone()
            else:
                db.execute('BEGIN IMMEDIATE')
                present = db.execute('SELECT archived FROM work_groups WHERE id=? AND deleted_at IS NULL', (project,)).fetchone()
                if not present:
                    raise Error(404, '项目组画布暂不可编辑')
                if present['archived']:
                    raise Error(409, '请先取消归档，再修改项目组画布')
            if not present and query.get('migrate') != '1':
                raise Error(404, '画布归属已不存在')
    elif collection == 'chats':
        if not isinstance(value, dict) or value.get('id') != key or not isinstance(value.get('projectId'), str):
            raise Error(422, '画布对话无效')
        project = value['projectId']
        db.execute('BEGIN IMMEDIATE')
        removed = db.execute("""SELECT 1 FROM canvas_storage c
            LEFT JOIN work_groups g ON g.id=c.project_id
            WHERE c.collection='projects' AND c.key=? AND c.owner='group'
              AND (c.content IS NULL OR g.id IS NULL OR g.deleted_at IS NOT NULL OR g.archived=1)""", (project,)).fetchone()
        if removed:
            raise Error(404, '项目组画布暂不可编辑')
    values = collection, key, owner, project, raw, None
    if migrate:
        db.execute('INSERT OR IGNORE INTO canvas_storage VALUES (?,?,?,?,?,?)', values)
    else:
        result = db.execute("""INSERT INTO canvas_storage VALUES (?,?,?,?,?,?)
            ON CONFLICT(collection,key) DO UPDATE SET owner=excluded.owner,project_id=excluded.project_id,
                content=excluded.content WHERE canvas_storage.content IS NOT NULL""", values)
        if not result.rowcount:
            raise Error(409, '该画布记录已删除')
    db.commit()
    return handler.payload(200, True)



def save_file(handler, db, collection, key, migrate):
    size = handler.length(500 * MIB)
    with tempfile.TemporaryFile() as source:
        remaining = size
        while remaining:
            chunk = handler.rfile.read(min(MIB, remaining))
            if not chunk:
                raise Error(400, '画布原件上传中断')
            source.write(chunk)
            remaining -= len(chunk)
        mime = handler.headers.get_content_type()
        created = db.execute('INSERT OR IGNORE INTO canvas_storage(collection,key,content,mime) VALUES (?,?,zeroblob(?),?)',
                             (collection, key, size, mime)).rowcount
        if not created and migrate:
            return
        row = db.execute('SELECT rowid,length(content) FROM canvas_storage WHERE collection=? AND key=?',
                         (collection, key)).fetchone()
        if row[1] != size:
            raise Error(409, '画布文件编号已被使用')
        source.seek(0)
        with db.blobopen('canvas_storage', 'content', row[0], readonly=not created) as blob:
            while chunk := source.read(MIB):
                if created:
                    blob.write(chunk)
                elif blob.read(len(chunk)) != chunk:
                    raise Error(409, '画布文件编号已被使用')
