"""Tag adapter backed by the Rust PuddleMore engine.

The puddletag UI can read and write formats that mutagen does not cover
(Matroska, APEv2-only TrueAudio and native AIFF chunks) by delegating to the
Rust binary. The adapter keeps the normal puddletag Tag API, so the rest of
the UI is unchanged.
"""
import errno
import json
import os
import shutil
import subprocess
import sys

from ..platforms import WINDOWS, hidden_console
from .util import (MockTag, CaselessDict, fn_hash, isempty, usertags,
                   cover_info, getinfo, get_filename_tags)

FORMATS = {
    'mkv': 'Matroska Video',
    'mka': 'Matroska Audio',
    'webm': 'WebM',
    'tta': 'TrueAudio',
    'aif': 'AIFF',
    'aiff': 'AIFF',
    'aifc': 'AIFF',
    'wav': 'WAV',
    'wave': 'WAV',
}

BINARY_NAME = 'puddlemore.exe' if WINDOWS else 'puddlemore'
# On Windows, "puddlemore" on PATH could be PuddleMore.exe, the app itself.
PACKAGED_NAME = 'puddlemore-cli.exe' if WINDOWS else 'puddlemore'
BINARY_CANDIDATES = (
    os.path.join(os.path.dirname(__file__), '..', '..', 'rust', 'target',
                 'release', BINARY_NAME),
    os.path.join(os.path.dirname(__file__), '..', '..', 'rust', 'target',
                 'debug', BINARY_NAME),
)
if getattr(sys, 'frozen', False):
    BINARY_CANDIDATES = (os.path.join(os.path.dirname(sys.executable),
                                      PACKAGED_NAME),)


def binary():
    override = os.environ.get('PUDDLEMORE_BIN')
    if override and os.path.isfile(override):
        return override
    for candidate in BINARY_CANDIDATES:
        candidate = os.path.abspath(candidate)
        if os.path.isfile(candidate):
            return candidate
    return shutil.which(PACKAGED_NAME)


def _read(path):
    exe = binary()
    if not exe:
        raise OSError(errno.ENOENT, 'PuddleMore Rust engine not found', path)
    result = subprocess.run([exe, '--print', '--json', path],
                            capture_output=True, encoding='utf-8',
                            errors='replace', **hidden_console())
    try:
        rows = json.loads(result.stdout) if result.stdout.strip() else []
    except ValueError:
        rows = []
    if not rows or rows[0].get('error'):
        message = (rows[0].get('error') if rows else '') or result.stderr.strip()
        raise OSError(errno.EIO, message or 'no metadata returned', path)
    return rows[0].get('tags', {})


def _split(value):
    if isinstance(value, list):
        return [str(v) for v in value]
    return str(value).split('\\\\')


class RustTag(MockTag):
    mapping = {}
    revmapping = {}
    IMAGETAGS = ()
    # Tag Tools removals that mean "this file's tag" for each format.
    TAG_KINDS = {
        'WAV': ('ID3', 'ID3v2'),
        'AIFF': ('ID3', 'ID3v2'),
        'TrueAudio': ('APEv2',),
    }

    def __init__(self, filename=None):
        self.__tags = CaselessDict()
        self.__images = []
        self.__original = {}
        ext = os.path.splitext(str(filename))[1][1:].lower() if filename else ''
        self.filetype = FORMATS.get(ext, 'Audio')
        MockTag.__init__(self, filename)

    @staticmethod
    def score(filename, fileobj, header):
        # The engine picks its reader by extension, so content sniffing
        # (open_tag's fallback for unknown extensions) must never choose it.
        return 0

    @property
    def filepath(self):
        return MockTag.get_filepath(self)

    @filepath.setter
    def filepath(self, val):
        self.__tags.update(MockTag.set_filepath(self, val))

    @property
    def images(self):
        return self.__images

    @images.setter
    def images(self, images):
        self.__images = images or []
        cover_info(images, self.__tags)

    def __contains__(self, key):
        if key == '__image':
            return bool(self.__images)
        if key.startswith('__'):
            return key in self.__tags
        return key in self.__tags

    def __getitem__(self, key):
        if key == '__image':
            return self.__images
        value = self.__tags[key]
        if key.startswith('__') and isinstance(value, list):
            return value[0] if value else ''
        return value

    def __setitem__(self, key, value):
        if key == '__image':
            self.images = value
            return
        if key.startswith('__'):
            if key in fn_hash:
                setattr(self, fn_hash[key], value)
            return
        if isempty(value):
            if key in self.__tags:
                del self.__tags[key]
            return
        if isinstance(value, str):
            value = [value]
        self.__tags[key] = [str(v) for v in value]

    def __delitem__(self, key):
        if key == '__image':
            self.images = []
        elif key in self.__tags:
            del self.__tags[key]

    def keys(self):
        return list(self.__tags.keys())

    def link(self, filename):
        self.filepath = filename
        fields = _read(filename)
        self.__tags = CaselessDict()
        self.__tags.update(get_filename_tags(self.filepath))
        self.__tags.update(getinfo(filename))
        for key, value in fields.items():
            if key == '__image':
                continue
            values = _split(value)
            if values:
                self.__tags[key] = values
        self.__original = {k: list(v) for k, v in usertags(self.__tags).items()}
        self.__tags['__tag_read'] = self.filetype
        self.set_attrs(('frequency', 'length', 'bitrate', 'size', 'channels',
                        'bitspersample'))
        self.update_tag_list()
        return self

    def save(self):
        exe = binary()
        if not exe:
            raise OSError(errno.ENOENT, 'PuddleMore Rust engine not found',
                          self.filepath)
        fields = usertags(self.__tags)
        if not fields and not self.__original:
            return True
        ext = os.path.splitext(self.filepath)[1][1:].lower()
        if ext not in FORMATS:
            # The engine picks its reader from the extension alone.
            raise OSError(errno.EINVAL, '%s files keep their tags only with '
                          'their own extension' % self.filetype, self.filepath)
        changes = {key: '\\\\'.join(str(v) for v in values)
                   for key, values in fields.items()}
        for key in self.__original:
            if key not in fields:
                changes[key] = ''
        args = [exe]
        stdin = None
        if WINDOWS:
            # Lyrics alone can pass Windows' 32767 character command line.
            args.append('--set-stdin')
            stdin = json.dumps(changes).encode('utf-8')
        else:
            for key, value in changes.items():
                args.extend(['--set', '%s=%s' % (key, value)])
        args.append(self.filepath)
        result = subprocess.run(args, input=stdin, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, **hidden_console())
        if result.returncode:
            message = result.stderr.decode('utf-8', 'replace').strip()
            raise OSError(0, message or 'tag write failed', self.filepath)
        self.link(self.filepath)
        return True

    def delete(self):
        self.clear()
        self.images = []
        self.save()

    def update_tag_list(self):
        self.__tags['__tag'] = self.filetype

    @property
    def info(self):
        return [('File', [('Path', self.filepath),
                          ('Size', self.__tags.get('__file_size', [''])[0]),
                          ('Filename', self.filename),
                          ('Modified', self.__tags.get('__modified', [''])[0])]),
                (self.filetype, [('Codec', self.__tags.get('__codec', ['-'])[0]),
                                 ('Frequency', self.__tags.get('__frequency', ['-'])[0]),
                                 ('Channels', self.__tags.get('__channels', ['-'])[0]),
                                 ('Length', self.__tags.get('__length', ['-'])[0])])]


def register():
    from . import extensions, options
    for ext, label in FORMATS.items():
        entry = [RustTag, RustTag, label]
        extensions[ext] = entry
        if entry not in options:
            options.append(entry)
