"""Desktop directory preferences, validation and non-destructive archive copying."""
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from contextlib import closing


DATABASE = 'archive.sqlite3'
SIDECARS = ('.ai.json', '.image.json', '.backup.json')


class DesktopPreferences:
    def __init__(self, home):
        self.home = Path(home).resolve()
        self.file = self.home / 'desktop-settings.json'

    def selected(self, explicit=None):
        if explicit is not None:
            return Path(explicit).resolve()
        if not self.file.exists():
            return self.home
        config = json.loads(self.file.read_text(encoding='utf-8'))
        value = config.get('data_directory')
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise ValueError('已保存的数据目录配置无效，请使用 --data-dir 指定档案目录。')
        directory = Path(value).resolve()
        if not directory.is_dir():
            raise ValueError(f'已保存的数据目录不可用：{directory}。请连接对应磁盘后重试，或用 --data-dir 指定目录。')
        return directory

    def save(self, directory):
        self.home.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.desktop-settings-', dir=self.home)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump({'data_directory': str(Path(directory).resolve())}, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.file)
        finally:
            Path(temporary).unlink(missing_ok=True)


def validate_directory(directory):
    """Return True for a valid existing archive, False for a fresh location."""
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    database = directory / DATABASE
    if database.exists():
        try:
            with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
                result = db.execute('PRAGMA quick_check').fetchone()
                tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if result != ('ok',) or not {'projects', 'characters', 'stories'}.issubset(tables):
                    raise ValueError('所选目录中的数据库不是有效的角色档案库，已保留原数据。')
        except sqlite3.Error as exc:
            raise ValueError('无法读取所选目录中的档案数据库，文件可能损坏或被占用。') from exc
        existing = True
    else:
        remnants = [p for p in directory.iterdir() if p.suffix.lower() in ('.db', '.sqlite', '.sqlite3')
                    or p.name.startswith(DATABASE + '.') or p.name.startswith(DATABASE + '-')]
        if remnants:
            raise ValueError('目录含有数据库或档案配置，但缺少 archive.sqlite3。请选择完整档案所在目录，或选择空目录。')
        existing = False
    # Fail before stopping the current server if the chosen folder is read-only.
    with tempfile.TemporaryFile(dir=directory):
        pass
    return existing


def copy_archive(source, target):
    """Copy a stopped archive to a fresh directory, preserving the source."""
    source, target = Path(source).resolve(), Path(target).resolve()
    if validate_directory(target):
        return False  # The user explicitly chose to load the archive already there.
    created = []
    fd, temporary = tempfile.mkstemp(prefix='.archive-copy-', suffix='.sqlite3', dir=target)
    os.close(fd)
    temporary = Path(temporary)
    try:
        with closing(sqlite3.connect((source / DATABASE).as_uri() + '?mode=ro', uri=True)) as src:
            with closing(sqlite3.connect(temporary)) as dest:
                src.backup(dest)
        with (target / DATABASE).open('xb') as stream:
            created.append(target / DATABASE)
            with temporary.open('rb') as original:
                shutil.copyfileobj(original, stream)
        for suffix in SIDECARS:
            original = source / (DATABASE + suffix)
            if not original.is_file():
                continue
            data = original.read_bytes()
            if suffix == '.backup.json':
                config = json.loads(data)
                if config.get('directory') and Path(config['directory']).resolve() == source / 'backups':
                    config['directory'] = str(target / 'backups')
                data = json.dumps(config, ensure_ascii=False).encode('utf-8')
            destination = target / original.name
            with destination.open('xb') as stream:
                created.append(destination)
                stream.write(data)
        validate_directory(target)
        return True
    except Exception:
        for file in reversed(created):
            file.unlink(missing_ok=True)
        raise
    finally:
        temporary.unlink(missing_ok=True)
