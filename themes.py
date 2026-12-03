"""启动时读取主题配置，以普通文件引用覆盖基础样式。"""
import json
import logging
import re
from pathlib import Path
from urllib.parse import quote


class Theme:
    def __init__(self, root):
        self.root = Path(root)
        self.directory = None
        self.files = []
        try:
            config = json.loads((self.root / 'config.json').read_text(encoding='utf-8-sig'))
            name = config.get('theme', 'default')
            if name == 'default':
                return
            if not isinstance(name, str) or not re.fullmatch(r'[a-zA-Z0-9_-]+', name):
                raise ValueError('主题名称仅允许字母、数字、下划线和短横线')
            parent = (self.root / 'web' / 'themes').resolve()
            directory = (parent / name).resolve()
            if not directory.is_relative_to(parent) or not directory.is_dir():
                raise ValueError('主题文件夹不存在')
            self.directory = directory
            for file in sorted(directory.rglob('*')):
                if file.is_file() and file.resolve().is_relative_to(directory):
                    self.files.append(file)
            logging.info('加载主题 %s，共 %s 个资源文件', name, len(self.files))
        except (OSError, ValueError, TypeError, AttributeError):
            logging.warning('主题配置不可用，使用基础样式', exc_info=True)

    def references(self):
        tags = []
        for file in self.files:
            if file.suffix.lower() not in ('.css', '.js'):
                continue
            try:
                version = file.stat().st_mtime_ns
            except OSError:
                continue
            url = '/themes/' + quote(file.relative_to(self.root / 'web' / 'themes').as_posix(), safe='/')
            url += '?v=' + str(version)
            if file.suffix.lower() == '.css':
                tags.append(f'<link rel="stylesheet" data-theme-file href="{url}">')
            else:
                tags.append(f'<script defer data-theme-file src="{url}"></script>')
        return '\n'.join(tags)

    def html(self, data):
        # 标准外链位于基础样式之后，按文件名顺序覆盖；不创建动态 style 标签。
        return data.replace(b'</head>', (self.references() + '</head>').encode('utf-8'))
