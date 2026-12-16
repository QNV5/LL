"""读取和保存外观设置，以普通文件引用覆盖基础样式。"""
import base64
import binascii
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
    MAX_BACKGROUND = 4 * 1024 * 1024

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

    def metadata(self, name):
        if name == 'default':
            return {'label': '基础样式', 'allow_custom_background': True}
        try:
            data = json.loads((self.parent / name / 'theme.json').read_text(encoding='utf-8-sig'))
            if isinstance(data, dict):
                return {'label': data.get('label', name) if isinstance(data.get('label', name), str) else name,
                        'allow_custom_background': data.get('allow_custom_background') is True}
        except (OSError, ValueError):
            pass
        return {'label': name, 'allow_custom_background': False}

    @classmethod
    def validate_background(cls, value):
        if value is None:
            return None
        if not isinstance(value, str) or len(value) > (cls.MAX_BACKGROUND + 2) // 3 * 4 + 64:
            raise Error(400, '背景图片不能超过 4 MiB')
        match = re.fullmatch(r'data:image/(png|jpeg|webp|gif);base64,([A-Za-z0-9+/=]+)', value)
        if not match:
            raise Error(400, '请选择 PNG、JPEG、WebP 或 GIF 图片')
        try:
            raw = base64.b64decode(match[2], validate=True)
        except (ValueError, binascii.Error) as exc:
            raise Error(400, '背景图片编码无效') from exc
        valid = {'png': raw.startswith(b'\x89PNG\r\n\x1a\n'),
                 'jpeg': raw.startswith(b'\xff\xd8\xff'),
                 'webp': raw.startswith(b'RIFF') and raw[8:12] == b'WEBP',
                 'gif': raw.startswith((b'GIF87a', b'GIF89a'))}
        if not raw or len(raw) > cls.MAX_BACKGROUND or not valid[match[1]]:
            raise Error(400, '背景图片格式或大小无效（最大 4 MiB）')
        return value

    def settings(self):
        names = self.available()
        try:
            config = self.read_config()
        except (OSError, ValueError):
            config = {}
        return {'theme': self.current(names), 'themes': names,
                'theme_details': {name: self.metadata(name) for name in names},
                'allow_theme_changes': config.get('allow_theme_changes', True) is not False,
                'has_background': bool(config.get('theme_background'))}

    def background_css(self):
        try:
            config = self.read_config()
            name = self.current(self.available())
            if not self.metadata(name)['allow_custom_background']:
                return b''
            image = self.validate_background(config.get('theme_background'))
        except (OSError, ValueError, Error):
            return b''
        if not image:
            return b''
        return ("body { isolation: isolate; background: transparent; min-height: 100dvh; }\n"
                "body::before { content: ''; position: fixed; inset: 0; z-index: -1; pointer-events: none; "
                "background: linear-gradient(var(--custom-background-overlay, #10182826), "
                "var(--custom-background-overlay, #10182826)), url('" + image + "') center / cover no-repeat; }").encode('utf-8')

    def update(self, body):
        name = body.get('theme') if isinstance(body, dict) else None
        with self.lock:
            names = self.available()
            tmp_path = None
            try:
                config = self.read_config()
                if config.get('allow_theme_changes', True) is False:
                    raise Error(403, '外观修改已锁定，请在 config.json 中允许修改后重试')
                if name is None and isinstance(body, dict):
                    name = self.current(names)
                if not isinstance(name, str) or name not in names:
                    raise Error(400, '请选择列表中的主题')
                updated = dict(config, theme=name)
                if 'background' in body:
                    background = self.validate_background(body['background'])
                    if background is not None and not self.metadata(name)['allow_custom_background']:
                        raise Error(403, '当前主题不允许修改背景图片')
                    updated['theme_background'] = background
                if updated != config:
                    config = updated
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
            return self.settings()

    def references(self):
        name = self.current(self.available())
        directory = self.parent / name
        tags = []
        for file in sorted(directory.rglob('*')) if name != 'default' else []:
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
        if self.background_css():
            tags.append('<link rel="stylesheet" data-theme-background href="/api/theme/background.css">')
        return '\n'.join(tags)

    def html(self, data):
        # 标准外链位于基础样式之后，按文件名顺序覆盖；不创建动态 style 标签。
        return data.replace(b'</head>', (self.references() + '</head>').encode('utf-8'))
