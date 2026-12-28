"""What differs between Windows and the other systems PuddleMore runs on."""
import os
import re
import subprocess
import sys

WINDOWS = sys.platform == 'win32'

# What safe_name drops from text that becomes part of a file name.
UNSAFE_CHARS = r'/\*?"|:'
EMPTY_NAME = '""'
if WINDOWS:
    UNSAFE_CHARS += '<>' + ''.join(map(chr, range(32)))
    EMPTY_NAME = '_'

_DEVICE_NAME = re.compile(r'(con|prn|aux|nul|com[1-9]|lpt[1-9])\s*(\.|$)', re.I)
_DRIVE_PATTERN = re.compile(r'([A-Za-z]:|//[^/%$]+/[^/%$]+)(?=/)')


def config_dirs():
    """The folders for settings and for actions, plugins and other data."""
    if WINDOWS:
        base = os.path.join(os.environ.get('APPDATA') or os.path.expanduser(r'~\AppData\Roaming'),
                            'PuddleMore')
        return base, os.path.join(base, 'data')
    home = os.path.expanduser('~')
    config = os.environ.get('XDG_CONFIG_HOME', os.path.join(home, '.config'))
    data = os.environ.get('XDG_DATA_HOME', os.path.join(home, '.local/share'))
    return os.path.join(config, 'puddletag'), os.path.join(data, 'puddletag')


def native_path(path):
    """The path with Windows' own separator. Qt hands out paths with /, and
    loaded files are compared by their path text."""
    return path.replace('/', '\\') if WINDOWS else path


def same_file_name(old, new):
    """Whether Windows sees two paths as one, so exists(new) says nothing."""
    return WINDOWS and old.lower() == new.lower()


def windows_component(name, last=False):
    """One part of a path, changed where Windows would refuse or alter it.
    An extension still follows a last part, so that may end in a dot."""
    if name in ('.', '..'):
        return name
    if not last:
        name = name.rstrip('. ') or '_'
    return '_' + name if _DEVICE_NAME.match(name) else name


def path_component(name, last=False):
    return windows_component(name, last) if WINDOWS else name


def windows_separators(pattern):
    """Turn \\ into the / that patterns separate folders with, except inside
    a function's brackets, where \\ escapes the next character."""
    ret = []
    depth = 0
    for i, char in enumerate(pattern):
        if char == '(' and (depth or re.search(r'\$\w+$', pattern[:i])):
            depth += 1
        elif char == ')' and depth:
            depth -= 1
        ret.append('/' if char == '\\' and not depth else char)
    return ''.join(ret)


def pattern_separators(pattern):
    return windows_separators(pattern) if WINDOWS else pattern


def split_drive(pattern):
    """(drive or share, rest) of a pattern like D:/Music/%artist%."""
    match = _DRIVE_PATTERN.match(pattern)
    return (match[0], pattern[match.end():]) if match else ('', pattern)


def is_network_drive(path):
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    if drive.startswith('\\\\'):
        return True
    import ctypes
    DRIVE_REMOTE = 4
    return ctypes.windll.kernel32.GetDriveTypeW(drive + '\\') == DRIVE_REMOTE


def read_text(path):
    """The text of a file another program may have written. Windows programs
    still save in the system's own code page, or UTF-8 with a BOM."""
    if not WINDOWS:
        with open(path, 'r') as fo:
            return fo.read()
    with open(path, 'rb') as fo:
        data = fo.read()
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = data.decode('mbcs')
    return text.replace('\r\n', '\n')


def hidden_console():
    """Popen arguments that keep a command line tool from opening a window."""
    return {'creationflags': subprocess.CREATE_NO_WINDOW} if WINDOWS else {}


class QuietSubprocess:
    """Stands in for the subprocess module in a library that starts tools."""

    def __getattr__(self, name):
        return getattr(subprocess, name)

    @staticmethod
    def Popen(*args, **kwargs):
        return subprocess.Popen(*args, **{**hidden_console(), **kwargs})


def split_command(text):
    """Split a player command into arguments, leaving the \\ in paths alone."""
    import shlex
    if not WINDOWS:
        return shlex.split(text)
    text = text.strip()
    if os.path.isfile(text):
        return [text]
    return [part[1:-1] if len(part) > 1 and part[0] == part[-1] == '"' else part
            for part in shlex.split(text, posix=False)]


def attach_console():
    """Print to the terminal PuddleMore.exe was started from, if any."""
    import ctypes
    ATTACH_PARENT_PROCESS = -1
    if sys.stdout is None and ctypes.windll.kernel32.AttachConsole(ATTACH_PARENT_PROCESS):
        sys.stdout = sys.stderr = open('CONOUT$', 'w', encoding='utf-8')


def log_to_file(filename):
    """Without a console, keep messages and errors in filename."""
    if sys.stderr is None:
        try:
            sys.stderr = open(filename, 'w', encoding='utf-8', errors='replace', buffering=1)
        except OSError:
            return
        sys.stdout = sys.stdout or sys.stderr
