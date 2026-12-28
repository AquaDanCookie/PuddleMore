# Build the Windows folder: pyinstaller packaging/PuddleMore.spec
import os
import re

from PyInstaller.utils.hooks import copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

ROOT = os.path.dirname(SPECPATH)
PACKAGE = os.path.join(ROOT, 'puddlestuff')
# These need Quod Libet, which isn't available for Windows.
SKIPPED = ('puddlestuff.libraries.', 'puddlestuff.duplicates')

with open(os.path.join(PACKAGE, '__init__.py'), encoding='utf-8') as fo:
    version = re.search(r"^version_string = '([\d.]+)'", fo.read(), re.M)[1]
numbers = tuple(map(int, version.split('.'))) + (0,)

# Tag sources, plugins and actions are imported by name while running.
modules = []
data = [(os.path.join(ROOT, 'PuddleMore.png'), '.')]
for folder, _, names in os.walk(PACKAGE):
    relative = os.path.relpath(folder, ROOT)
    for name in names:
        if name.endswith('.py'):
            module = relative.replace(os.sep, '.')
            if name != '__init__.py':
                module += '.' + name[:-3]
            if not module.startswith(SKIPPED):
                modules.append(module)
        elif not name.endswith(('.pyc', '.ts')):
            data.append((os.path.join(folder, name), relative))

# The About window lists these versions.
for package in ('pyparsing', 'configobj', 'unidecode', 'pyacoustid', 'levenshtein', 'send2trash'):
    data += copy_metadata(package)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable('040904B0', [
            StringStruct('FileDescription', 'PuddleMore'),
            StringStruct('FileVersion', version),
            StringStruct('InternalName', 'PuddleMore'),
            StringStruct('LegalCopyright', 'Copyright (C) 2008-2012 concentricpuddle. GPLv3.'),
            StringStruct('OriginalFilename', 'PuddleMore.exe'),
            StringStruct('ProductName', 'PuddleMore'),
            StringStruct('ProductVersion', version),
        ])]),
        VarFileInfo([VarStruct('Translation', [0x0409, 1200])]),
    ])

analysis = Analysis(
    [os.path.join(ROOT, 'puddlemore_main.py')],
    pathex=[ROOT],
    datas=data,
    hiddenimports=modules,
    excludes=['quodlibet', 'tkinter'],
    optimize=1,
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    [('X utf8', None, 'OPTION')],
    exclude_binaries=True,
    name='PuddleMore',
    icon=os.path.join(ROOT, 'rust', 'assets', 'PuddleMore.ico'),
    version=version_info,
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name='PuddleMore', upx=False)
