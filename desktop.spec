# Build from the repository root: python -m PyInstaller --clean --noconfirm desktop.spec
from pathlib import Path
import os
import sys

root = Path(SPECPATH)
# Do not collect unrelated DLLs from tools on the build host's PATH. In
# particular Poppler's ICU has versioned exports incompatible with Qt's use
# of the Windows ICU API. Windows supplies its own system libraries.
os.environ['PATH'] = os.pathsep.join([
    str(Path(sys.executable).parent),
    str(Path(sys.base_prefix)),
    str(Path(os.environ['SystemRoot']) / 'System32'),
    os.environ['SystemRoot'],
])
datas = [(str(root / name), name) for name in ('web', 'schemas', 'desktop_assets')]
datas.append((str(root / 'config.json'), '.'))
a = Analysis(
    [str(root / 'desktop.py')],
    pathex=[str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['tkinter'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='RoleArchive',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(root / 'web' / 'favicon.ico'),
)
