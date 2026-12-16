# Build from the repository root: python -m PyInstaller --clean --noconfirm desktop.spec
from pathlib import Path
import json
import os
import sys

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

root = Path(SPECPATH)
version = json.loads((root / 'web' / 'releases.json').read_text(encoding='utf-8'))[0]['version']
version_tuple = tuple(map(int, version.split('.'))) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_tuple, prodvers=version_tuple),
    kids=[
        StringFileInfo([StringTable('080404B0', [
            StringStruct('FileDescription', '莲怜档案'),
            StringStruct('FileVersion', version),
            StringStruct('ProductName', '莲怜档案'),
            StringStruct('ProductVersion', version),
            StringStruct('OriginalFilename', 'RoleArchive.exe'),
        ])]),
        VarFileInfo([VarStruct('Translation', [2052, 1200])]),
    ],
)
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
    version=version_info,
    icon=str(root / 'web' / 'favicon.ico'),
)
