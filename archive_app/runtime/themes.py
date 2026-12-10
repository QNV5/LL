"""读取和保存外观设置，以普通文件引用覆盖基础样式。"""
import json
import logging
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import quote

from archive_app.common import Error


class Theme:
    def __init__(self, root):
        self.config_path = Path(root) / 'config.json'
        self.parent = (Path(root) / 'web' / 'themes').resolve()
        self.lock = Lock()

    def read_config(self):
        try:
            config = json.loads(self.config_path.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            return {}
        if not isinstance(config, dict):
            raise ValueError('配置文件必须包含 JSON 对象')
        return config

    def available(self):
        names = ['default']
        if self.parent.is_dir():
            names.extend(sorted(entry.name for entry in self.parent.iterdir()
                                if entry.name != 'default'
                                and re.fullmatch(r'[a-zA-Z0-9_-]+', entry.name)
                                and entry.is_dir() and entry.resolve() == entry))
        return names

    def current(self, names):
        try:
            name = self.read_config().get('theme')
            if name is None or (isinstance(name, str) and not name.strip()):
                return 'default'
            if isinstance(name, str) and name.strip() in names:
                return name.strip()
            logging.warning('主题名称无效或目录不存在，使用基础样式')
        except (OSError, ValueError):
            logging.warning('主题配置不可用，使用基础样式', exc_info=True)
        return 'default'

    def settings(self):
        names = self.available()
        return {'theme': self.current(names), 'themes': names}

    def update(self, body):
        name = body.get('theme') if isinstance(body, dict) else None
        with self.lock:
            names = self.available()
            if not isinstance(name, str) or name not in names:
                raise Error(400, '请选择列表中的主题')
            tmp_path = None
            try:
                config = self.read_config()
                if config.get('theme') != name:
                    config['theme'] = name
                    with NamedTemporaryFile(mode='w', encoding='utf-8',
                                            dir=self.config_path.parent, delete=False) as tmp:
                        tmp_path = Path(tmp.name)
                        json.dump(config, tmp, ensure_ascii=False, indent=2)
                        tmp.write('\n')
                    os.replace(tmp_path, self.config_path)
                    tmp_path = None
            except ValueError as exc:
                raise Error(409, '配置文件不是有效的 JSON 对象，请修复 config.json 后重试') from exc
            except OSError as exc:
                raise Error(500, '无法保存主题，请检查 config.json 的访问权限后重试') from exc
            finally:
                if tmp_path is not None:
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        logging.warning('无法删除主题配置临时文件', exc_info=True)
            return {'theme': name, 'themes': names}

    def references(self):
        name = self.current(self.available())
        if name == 'default':
            return ''
        directory = self.parent / name
        tags = []
        for file in sorted(directory.rglob('*')):
            if file.suffix.lower() not in ('.css', '.js') or not file.is_file() or not file.resolve().is_relative_to(directory):
                continue
            try:
                version = file.stat().st_mtime_ns
            except OSError:
                continue
            url = '/themes/' + quote(file.relative_to(self.parent).as_posix(), safe='/')
            url += '?v=' + str(version)
            if file.suffix.lower() == '.css':
                tags.append(f'<link rel="stylesheet" data-theme-file href="{url}">')
            else:
                tags.append(f'<script defer data-theme-file src="{url}"></script>')
        return '\n'.join(tags)

    def html(self, data):
        # 标准外链位于基础样式之后，按文件名顺序覆盖；不创建动态 style 标签。
        return data.replace(b'</head>', (self.references() + '</head>').encode('utf-8'))
