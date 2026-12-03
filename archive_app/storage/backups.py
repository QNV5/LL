"""Library-wide snapshots, daily scheduling and optional WebDAV delivery."""
import base64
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
                 'remote': '', 'last_day': '', 'last': None}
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
    if not isinstance(data, dict) or set(data) != {'enabled', 'time', 'directory', 'remote'}:
        raise Error(400, '备份配置字段不完整')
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


def snapshot(path, directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = f"archive-{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:10]}.zip"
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
            package = snapshot(path, Path(config['directory']))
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
