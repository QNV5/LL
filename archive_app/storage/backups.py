"""Library-wide snapshots, daily scheduling and optional WebDAV delivery."""
import base64
import hashlib
import shutil
import http.client
import json
import logging
import os
import re
import sqlite3
import tempfile
import threading
import uuid
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from archive_app.common import Error

_state_lock = threading.RLock()
_job_lock = threading.Lock()
from archive_app.paths import WEB


def settings(path):
    with _state_lock:
        state = {'enabled': False, 'time': '03:00', 'directory': str(path.resolve().parent / 'backups'),
                 'remote': '', 'last_day': '', 'last': None, 'retain_count': 0}
        file = Path(str(path) + '.backup.json')
        if file.exists():
            state.update(json.loads(file.read_text(encoding='utf-8')))
        return state


def save(path, changes):
    with _state_lock:
        state = {**settings(path), **changes}
        with tempfile.NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8', delete=False) as tmp:
            json.dump(state, tmp, ensure_ascii=False)
        try:
            os.replace(tmp.name, str(path) + '.backup.json')
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return state


def configure(path, data):
    if not isinstance(data, dict) or set(data)-{'retain_count'} != {'enabled', 'time', 'directory', 'remote'}:
        raise Error(400, '备份配置字段不完整')
    if type(data.get('retain_count',0)) is not int or not 0 <= data.get('retain_count',0) <= 10000:
        raise Error(400,'保留份数须为 0 至 10000 的整数')
    if type(data['enabled']) is not bool or not isinstance(data['time'], str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', data['time'], re.ASCII):
        raise Error(400, '请选择有效的每日备份时间')
    if not isinstance(data['directory'], str) or not Path(data['directory']).is_absolute():
        raise Error(400, '请填写备份目录的绝对路径')
    directory = Path(data['directory']).resolve()
    if directory.is_relative_to(WEB) or (directory.exists() and not directory.is_dir()):
        raise Error(400, '请选择网页目录以外的备份文件夹')
    remote = data['remote']
    if not isinstance(remote, str):
        raise Error(400, '上传地址格式无效')
    if remote:
        url = urlsplit(remote)
        if (url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in ('127.0.0.1', 'localhost', '::1'))) or not url.hostname or url.username is not None or '?' in remote or '#' in remote or '\\' in remote or any(ord(c) < 33 for c in remote):
            raise Error(400, '请填写 HTTPS 目录地址，凭据由服务环境变量提供')
        _ = url.port  # Validate port before saving.
    return save(path, {**data, 'directory': str(directory), 'remote': remote.rstrip('/')})


def snapshot(path, directory, scheduled=False):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefix = automatic_prefix(path) if scheduled else 'archive-'
    name = f"{prefix}{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:10]}.zip"
    with tempfile.TemporaryDirectory(dir=directory) as work:
        db = Path(work) / 'archive.sqlite3'
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as src, closing(sqlite3.connect(db)) as dest:
            src.backup(dest)
        package = Path(work) / name
        with zipfile.ZipFile(package, 'w', zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
            archive.write(db, db.name)
            for suffix in ('.ai.json', '.image.json'):
                config_path = Path(str(path) + suffix)
                if config_path.is_file():
                    config = json.loads(config_path.read_text(encoding='utf-8'))
                    public = {k: config[k] for k in ('model', 'base_url', 'format') if k in config}
                    archive.writestr('archive.sqlite3' + suffix, json.dumps(public))
        package.chmod(0o600)
        package.replace(directory / name)
    return directory / name


def upload(remote, package):
    url = urlsplit(remote)
    client = http.client.HTTPSConnection if url.scheme == 'https' else http.client.HTTPConnection
    headers = {'Content-Type': 'application/zip', 'Content-Length': str(package.stat().st_size)}
    if remote == os.environ.get('ARCHIVE_BACKUP_URL', '').rstrip('/') and os.environ.get('ARCHIVE_BACKUP_USER'):
        credentials = os.environ['ARCHIVE_BACKUP_USER'] + ':' + os.environ.get('ARCHIVE_BACKUP_PASSWORD', '')
        headers['Authorization'] = 'Basic ' + base64.b64encode(credentials.encode()).decode()
    target = quote(url.path.rstrip('/') + '/' + package.name, safe='/%')
    with closing(client(url.hostname, url.port, timeout=60)) as conn, package.open('rb') as stream:
        conn.request('PUT', target, body=stream, headers=headers)
        response = conn.getresponse()
        if not 200 <= response.status < 300:
            raise OSError(f'HTTP {response.status}')


def run(path, scheduled=False, now=None):
    if not _job_lock.acquire(blocking=False):
        if scheduled:
            return
        raise Error(409, '已有备份正在执行')
    try:
        config = settings(path)
        now = now or datetime.now().astimezone()
        day = now.date().isoformat()
        if scheduled and (not config['enabled'] or config['last_day'] == day or now.strftime('%H:%M') < config['time']):
            return
        result = {'at': now.isoformat(timespec='seconds'), 'file': '', 'message': '', 'ok': False}
        try:
            package = snapshot(path, Path(config['directory']), scheduled)
            if scheduled and config['retain_count']:
                prune(path,package,config['retain_count'])
            result['file'] = str(package)
            if config['remote']:
                upload(config['remote'], package)
            result.update(ok=True, message='已备份并上传' if config['remote'] else '已备份到本地')
        except (OSError, sqlite3.Error, ValueError, http.client.HTTPException, zipfile.LargeZipFile) as exc:
            result['message'] = ('上传失败，本地备份已保留' if result['file'] else '备份失败') + f'（{exc}）'
        save(path, {'last': result, **({'last_day': day} if scheduled else {})})
        return result
    finally:
        _job_lock.release()


def scheduler(path, stop):
    while not stop.is_set():
        try:
            run(path, scheduled=True)
        except Exception:
            logging.exception('Backup scheduler failed')
        stop.wait(30)


def automatic_prefix(path):
    return 'archive-auto-' + hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16] + '-'


def verify(path):
    from archive_app.storage.canvas_storage import canvas_resources
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
            raise Error(422,'数据库或外键校验失败')
        count=0
        for file_id,expected in db.execute('SELECT id,hash FROM asset_files'):
            with db.blobopen('asset_files','content',file_id,readonly=True) as blob:
                digest=hashlib.sha256()
                while chunk:=blob.read(1024*1024):
                    digest.update(chunk)
            if digest.hexdigest()!=expected: raise Error(422,'原始媒体哈希不一致')
            count+=1
        if db.execute("""SELECT 1 FROM assets a LEFT JOIN asset_files f ON a.file_id=f.id
                         WHERE f.id IS NULL OR a.size<>length(f.content) LIMIT 1""").fetchone():
            raise Error(422,'媒体引用或长度不符')
        for table,owner in [('characters','c.project_id'),('projects','c.id')]:
            if 'cover_asset_id' in {r[1] for r in db.execute(f'PRAGMA table_info({table})')}:
                if db.execute(f"""SELECT 1 FROM {table} c WHERE c.cover_asset_id<>'' AND NOT EXISTS
                        (SELECT 1 FROM assets a WHERE a.id=c.cover_asset_id AND a.project_id={owner} AND a.mime LIKE 'image/%')""").fetchone():
                    raise Error(422,'封面引用缺失')
        canvases=0
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='canvas_storage'").fetchone():
            for key,owner,p,raw in db.execute("SELECT key,owner,project_id,content FROM canvas_storage WHERE collection='projects' AND content IS NOT NULL"):
                doc=json.loads(raw)
                table='projects' if owner=='project' else 'work_groups'
                if doc['id']!=key or (owner and not db.execute(f'SELECT 1 FROM {table} WHERE id=?',(p,)).fetchone()):
                    raise Error(422,'画布引用无效')
                for ref in canvas_resources(doc):
                    if not db.execute('SELECT 1 FROM canvas_storage WHERE collection=? AND key=? AND content IS NOT NULL',ref).fetchone():
                        raise Error(422,'画布资源缺失')
                canvases+=1
        return dict(files=count,canvases=canvases,projects=db.execute('SELECT count(*) FROM projects').fetchone()[0])


def unpack(package,output):
    with zipfile.ZipFile(package) as bundle:
        files=[f for f in bundle.infolist() if f.filename=='archive.sqlite3']
        if len(files)!=1 or files[0].file_size>16*1024**3: raise Error(422,'整库备份缺失或超过 16 GiB')
        with bundle.open(files[0]) as src,output.open('xb') as dest:
            shutil.copyfileobj(src,dest,1024*1024)
    return verify(output)


def prune(path,package,count):
    prefix=automatic_prefix(path)
    old=sorted((p for p in package.parent.glob(prefix+'*.zip') if p!=package and not p.is_symlink()
        and re.fullmatch(prefix+r'\d{8}-\d{6}-[0-9a-f]{10}\.zip',p.name)),reverse=True)
    if len(old)<count: return
    try:
        with tempfile.TemporaryDirectory(dir=package.parent) as tmp:
            unpack(package,Path(tmp)/'verify.db')
    except (Error,ValueError,KeyError,zipfile.BadZipFile,sqlite3.Error,OSError) as exc:
        raise OSError('新包校验失败，未清理历史备份') from exc
    for file in old[count-1:]:
        file.unlink()


def restore_copy(path,stream,size):
    name='restored-'+uuid.uuid4().hex+'.sqlite3'
    target=path.parent/name
    try:
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            with tempfile.TemporaryFile(dir=tmp) as package:
                while size:
                    chunk=stream.read(min(size,1024*1024))
                    if not chunk: raise Error(400,'上传中断')
                    package.write(chunk)
                    size-=len(chunk)
                copy=Path(tmp)/name
                result=unpack(package,copy)
            copy.chmod(0o600)
            copy.rename(target)
        return dict(result,copy=name,path=str(target.resolve()))
    except (ValueError,KeyError,TypeError,AttributeError,zipfile.BadZipFile,sqlite3.Error,OSError,RuntimeError) as exc:
        raise Error(422,'无法读取备份或数据库校验失败') from exc


def selected_path(original):
    name=settings(original).get('selected_copy')
    if not name: return original
    if not re.fullmatch(r'restored-[a-f0-9]{32}\.sqlite3',name): raise Error(422,'副本名称无效')
    path=original.parent/name
    if not path.is_file() or path.is_symlink(): raise Error(404,'已选择的数据库副本不可用')
    return path


def select_copy(original,name):
    if name!='':
        if not isinstance(name,str) or not re.fullmatch(r'restored-[a-f0-9]{32}\.sqlite3',name):
            raise Error(422,'副本名称无效')
        path=original.parent/name
        if not path.is_file() or path.is_symlink(): raise Error(404,'找不到副本')
        verify(path)
    save(original,{'selected_copy':name})
    return {'restart':True}
