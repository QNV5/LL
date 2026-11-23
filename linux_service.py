#!/usr/bin/env python3
"""Manage the archive as a Linux systemd user service."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parent
SERVICE = 'role-archive.service'


def unit_arg(value):
    text = str(value)
    if any(ord(char) < 32 or ord(char) == 127 for char in text):
        raise ValueError('Control characters are unsupported in service paths')
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def install(args):
    if not 1 <= args.port <= 65535:
        raise ValueError('Port must be between 1 and 65535')
    command = ' '.join(map(unit_arg, [':' + sys.executable, '-u', ROOT / 'server.py',
                                      '--db', args.db.expanduser().resolve(), '--port', args.port]))
    unit = f'''[Unit]
Description=Role Archive
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=exec
Environment=ARCHIVE_RELOAD_WORKER=1
ExecStart={command}
Restart=always
RestartSec=3
KillSignal=SIGINT
UMask=0077

[Install]
WantedBy=default.target
'''
    config = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    directory = config / 'systemd' / 'user'
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, delete=False) as tmp:
        tmp.write(unit)
    os.replace(tmp.name, directory / SERVICE)
    ctl('daemon-reload')
    ctl('enable', SERVICE)
    ctl('restart', SERVICE)


def ctl(*args):
    subprocess.run(['systemctl', '--user', *args], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    setup = actions.add_parser('install', help='install, enable and start the service')
    setup.add_argument('--db', type=Path, default=ROOT / 'data' / 'archive.sqlite3')
    setup.add_argument('--port', type=int, default=8765)
    for action in ('start', 'stop', 'restart', 'status', 'logs'):
        actions.add_parser(action)
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('This script requires Linux with a systemd user session')
    try:
        if args.action == 'install':
            install(args)
        elif args.action == 'logs':
            subprocess.run(['journalctl', '--user', '-u', SERVICE, '-n', '80', '-f'], check=True)
        else:
            ctl(args.action, SERVICE)
    except subprocess.CalledProcessError as exc:
        return exc.returncode
    except (OSError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    sys.exit(main())
