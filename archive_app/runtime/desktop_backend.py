"""Lifecycle for the server embedded in the desktop process (no reload subprocess)."""
import threading
import logging
import copy
import json
from pathlib import Path
from urllib.parse import urlsplit

from archive_app import server
from archive_app.storage import backups

ASSETS = server.ROOT / 'desktop_assets'


def desktop_releases():
    return json.loads((ASSETS / 'releases.json').read_text(encoding='utf-8'))


class DesktopTheme:
    def __init__(self, theme):
        self.theme = copy.copy(theme)
        self.theme.files = [file for file in theme.files
                            if file.name not in ('30-effects.js', '40-click-wave.js')]

    def html(self, data):
        data = self.theme.html(data)
        data = data.replace(b'<html ', b'<html data-desktop="true" ', 1)
        return data.replace(b'</head>', b'<link rel="stylesheet" href="/desktop-assets/desktop.css"></head>')


class DesktopHandler(server.Handler):
    def dispatch(self):
        path = urlsplit(self.path).path
        if path in ('/releases.json', '/desktop-assets/desktop.css') and self.command in ('GET', 'HEAD'):
            allowed = {f'{host}:{self.server.server_port}' for host in ('localhost', '127.0.0.1')}
            if self.headers.get('Host', '').lower() not in allowed:
                raise server.Error(403, '仅接受本机访问')
            if path == '/releases.json':
                shared = json.loads((server.WEB / 'releases.json').read_text(encoding='utf-8'))
                return self.payload(200, shared[:1] + desktop_releases() + shared[1:])
            data = (ASSETS / 'desktop.css').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/css; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)
            return
        return super().dispatch()

    def payload(self, status, value):
        if status == 200 and urlsplit(self.path).path == '/api/status':
            value = {**value, 'edition': 'desktop', 'core_version': value['version']}
        return super().payload(status, value)

    def log_message(self, format, *args):
        # A windowed executable has no stderr.
        logging.info('%s %s', self.address_string(), format % args)


class DesktopBackend:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.original_db = self.directory / 'archive.sqlite3'
        self.database = self.original_db
        self.app = None
        self.threads = []

    def start(self):
        self.database = backups.selected_path(self.original_db)
        server.initialize(self.database)
        # Let Windows select a free loopback port, even if the web edition runs.
        self.app = server.ArchiveServer(('127.0.0.1', 0), DesktopHandler)
        self.app.theme = DesktopTheme(self.app.theme)
        self.app.original_db = self.original_db
        self.app.db_path = self.database
        self.app.update_stop = threading.Event()
        self.app.ui_version = server.frontend_versions()
        for target, args, name in (
            (self.app.serve_forever, (), 'desktop-http'),
            (server.background, (self.database, self.app.update_stop), 'desktop-analysis'),
            (backups.scheduler, (self.database, self.app.update_stop), 'desktop-backup'),
        ):
            thread = threading.Thread(target=target, args=args, name=name, daemon=True)
            thread.start()
            self.threads.append(thread)
        return f'http://127.0.0.1:{self.app.server_port}'

    def stop(self):
        if self.app is None:
            return
        self.app.update_stop.set()
        self.app.shutdown()
        # Finish requests, analysis and backups before releasing the data lock.
        self.app.server_close()
        for thread in self.threads:
            thread.join()
        self.app = None
