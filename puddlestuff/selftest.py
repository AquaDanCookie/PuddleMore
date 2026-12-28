"""PuddleMore --self-test: open the real window on generated files, write and
read tags with mutagen and the Rust helper, and rename files and folders.

Settings and files live in a temporary folder that is removed afterwards.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import wave
from importlib import import_module

PLUGINS = ['dupe_fields', 'extended_tags', 'id3_tools', 'modified_time',
           'save_tags', 'view_all_fields']
SOURCES = ['acoust_id', 'discogs', 'freedb', 'musicbrainz']
ARTIST = 'AC/DC'
TITLE = 'Größe: <東京>?'
root = None


class Failure(Exception):
    pass


def isolate():
    """Point the settings at a temporary folder, with every plugin enabled."""
    global root
    root = os.path.realpath(tempfile.mkdtemp(prefix='puddlemore-self-test-'))
    settings = os.path.join(root, 'settings')
    for name in ('APPDATA', 'XDG_CONFIG_HOME', 'XDG_DATA_HOME'):
        os.environ[name] = settings
    from .platforms import WINDOWS, config_dirs
    # The AcoustID tag source only loads when it finds this program.
    tools = os.path.join(root, 'tools')
    os.makedirs(tools)
    fpcalc = os.path.join(tools, 'fpcalc.exe' if WINDOWS else 'fpcalc')
    os.close(os.open(fpcalc, os.O_CREAT, 0o755))
    os.environ['PATH'] = tools + os.pathsep + os.environ.get('PATH', '')
    config = config_dirs()[0]
    os.makedirs(config)
    with open(os.path.join(config, 'puddletag.conf'), 'w', encoding='utf-8') as fo:
        json.dump({'plugins': {'to_load': PLUGINS}}, fo)


def _write_wav(path):
    with wave.open(path, 'wb') as fo:
        fo.setnchannels(1)
        fo.setsampwidth(2)
        fo.setframerate(8000)
        fo.writeframes(b'\0\0' * 8000)


def _write_mp3(path):
    # Silent MPEG-1 layer 3 frames: 128 kb/s, 44.1 kHz, 417 bytes each.
    with open(path, 'wb') as fo:
        fo.write((b'\xff\xfb\x90\x00' + bytes(413)) * 40)


def _write_mka(path):
    def element(ident, data):
        return bytes.fromhex(ident) + (len(data) | 1 << 56).to_bytes(8, 'big') + data

    track = b''.join((element('d7', b'\1'), element('73c5', b'\1'), element('83', b'\2'),
                      element('86', b'A_PCM/INT/LIT'), element('e1', element('9f', b'\1'))))
    info = element('2ad7b1', (1000000).to_bytes(3, 'big')) + element('4d80', b'test')
    segment = element('1549a966', info) + element('1654ae6b', element('ae', track))
    with open(path, 'wb') as fo:
        fo.write(element('1a45dfa3', element('4282', b'matroska')))
        fo.write(element('18538067', segment))


FILES = {'one.wav': _write_wav, 'two.mp3': _write_mp3, 'three.mka': _write_mka}


def _helper_tags(path):
    from .audioinfo import rustbridge
    from .platforms import hidden_console
    output = subprocess.run([rustbridge.binary(), '--print', '--json', path], check=True,
                            capture_output=True, encoding='utf-8', **hidden_console())
    return json.loads(output.stdout)[0]['tags']


def _check(condition, message):
    if not condition:
        raise Failure(message)


class _Run:
    def __init__(self, app, win, report):
        from PyQt6.QtCore import QTimer
        from .puddletag import status
        self.app, self.win, self.report = app, win, report
        self.status = status
        self.dialogs = []
        self.timer = QTimer()
        self.timer.timeout.connect(self._close_dialogs)
        self.timer.start(200)

    def _close_dialogs(self):
        from PyQt6.QtWidgets import QMessageBox
        for widget in self.app.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                self.dialogs.append(widget.text())
                widget.reject()

    def wait(self, condition, what, timeout=30):
        end = time.monotonic() + timeout
        while not condition():
            _check(not self.dialogs, 'error dialog while waiting for %s: %s' % (what, self.dialogs))
            _check(time.monotonic() < end, 'timed out waiting for ' + what)
            self.app.processEvents()
            time.sleep(0.02)

    def idle(self, seconds):
        end = time.monotonic() + seconds
        self.wait(lambda: time.monotonic() > end, 'the window')

    def paths(self):
        return sorted(tag.filepath for tag in self.status['alltags'])

    def pattern(self, text):
        from .puddleobjects import PuddleDock
        PuddleDock._controls['patterncombo'].setEditText(text)
        self.wait(lambda: self.status['patterntext'] == text, 'the pattern')

    def select_all(self):
        self.win._table.selectAll()
        self.wait(lambda: len(self.status['selectedfiles']) == len(FILES), 'the selection')

    def run(self):
        from .mainwin import funcs
        from . import musiclib, tagsources, theme
        from .platforms import WINDOWS

        folder = os.path.join(root, 'music', 'Old Folder é')
        os.makedirs(folder)
        for name, create in FILES.items():
            create(os.path.join(folder, name))

        from .puddletag import plugins
        loaded = [name for name in PLUGINS if 'puddlestuff.plugins.' + name in sys.modules]
        _check(loaded == PLUGINS, 'plugins loaded: %s' % loaded)
        for name in SOURCES:
            # Raises what tagsources only logs.
            source = import_module('puddlestuff.tagsources.' + name).info
            _check(source in tagsources.tagsources, 'tag source %s is missing' % name)
        self.report('plugins and tag sources loaded')

        # Through Qt's own / paths, as the folder dialog and tree give them.
        self.win.openDir(folder.replace(os.sep, '/'))
        expected = sorted(os.path.join(folder, name) for name in FILES)
        self.wait(lambda: self.paths() == expected, 'the files to load')
        self.report('opened a folder')

        self.select_all()
        lyrics = 'a line of lyrics\n' * 2500
        funcs.emit('writeselected', iter([
            {'artist': ARTIST, 'title': '%s %s' % (TITLE, tag.ext), 'album': 'Ünï', 'lyrics': lyrics}
            for tag in self.status['selectedfiles']]))
        self.wait(lambda: all(tag.get('album') == ['Ünï'] for tag in self.status['alltags']), 'the tags to save')
        self.idle(0.5)
        import mutagen
        for path in expected:
            tags = _helper_tags(path)
            title = '%s %s' % (TITLE, path.rsplit('.', 1)[1])
            _check((tags['artist'], tags['title']) == (ARTIST, title), '%s: helper read %r' % (path, tags))
            _check(tags['lyrics'].strip() == lyrics.strip(), path + ': the lyrics changed')
            if path.endswith('.mp3'):
                tags = mutagen.File(path)
                _check(str(tags['TIT2']) == title, 'mutagen read %r' % tags['TIT2'])
        self.report('wrote and read tags with mutagen and the Rust helper')

        self.pattern('../Renamed/%artist%. - $lower(%__ext%)')
        self.select_all()
        funcs.tag_to_file()
        base = os.path.join(root, 'music', 'Renamed')
        expected = sorted(os.path.join(base, 'ACDC. - %s.%s' % (ext, ext)) for ext in ('wav', 'mp3', 'mka'))
        self.wait(lambda: self.paths() == expected, 'the files to be renamed')
        _check(sorted(os.listdir(base)) == [os.path.basename(p) for p in expected], 'files: %s' % os.listdir(base))

        self.pattern('$upper(%title%)')
        self.select_all()
        funcs.tag_to_file()
        name = 'GRÖSSE 東京 ' if WINDOWS else 'GRÖSSE <東京> '
        expected = sorted(os.path.join(base, '%s%s.%s' % (name, e.upper(), e)) for e in ('wav', 'mp3', 'mka'))
        self.wait(lambda: self.paths() == expected, 'names with special characters')
        self.pattern('$lower(%title%)')
        self.select_all()
        funcs.tag_to_file()
        name = 'größe 東京 ' if WINDOWS else 'größe <東京> '
        expected = sorted(os.path.join(base, '%s%s.%s' % (name, e, e)) for e in ('wav', 'mp3', 'mka'))
        self.wait(lambda: self.paths() == expected, 'the names in lower case')
        self.report('renamed files from their tags')

        self.win.openDir(base)
        self.idle(1.5)
        self.pattern('renamed')
        self.select_all()
        funcs.rename_dirs()
        base = os.path.join(root, 'music', 'renamed')
        expected = sorted(os.path.join(base, os.path.basename(p)) for p in expected)
        self.wait(lambda: self.paths() == expected, 'the folder to be renamed')
        _check('renamed' in os.listdir(os.path.dirname(base)), 'the folder kept its name')
        self.report('renamed a folder that is open in the file tree')

        for choice in (theme.LIGHT, theme.DARK, theme.SYSTEM):
            theme.apply_theme(self.app, choice)
            self.idle(0.3)
        if WINDOWS:
            _check(not musiclib.libraries.__all__, 'music libraries are offered')
        self.idle(1)
        self.report('switched themes')


def main(create_window, args):
    folder = os.path.abspath(args[0]) if args else None
    lines = []

    def report(text):
        lines.append(text)
        if sys.stdout:
            print(text, flush=True)

    failed = True
    try:
        app, win = create_window()
        win.resize(1280, 720)
        run = _Run(app, win, lambda text: report('ok: ' + text))
        try:
            run.run()
        finally:
            if folder:
                os.makedirs(folder, exist_ok=True)
                win.grab().save(os.path.join(folder, 'window.png'))
        win.close()
        failed = False
        report('PuddleMore self-test passed')
    except Exception as error:
        report('PuddleMore self-test failed: %s' % error)
        if not isinstance(error, Failure):
            report(traceback.format_exc())
    if folder:
        from .constants import LOG_FILENAME
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'report.txt'), 'w', encoding='utf-8') as fo:
            fo.write('\n'.join(lines) + '\n')
        if failed and os.path.exists(LOG_FILENAME):
            shutil.copy(LOG_FILENAME, folder)
    shutil.rmtree(root, ignore_errors=True)
    return int(failed)
