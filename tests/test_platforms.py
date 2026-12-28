import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import puddlestuff.resource  # noqa: F401,E402
import puddlestuff.puddleobjects  # noqa: F401,E402
from puddlestuff import findfunc, functions, m3u, platforms, util  # noqa: E402
from puddlestuff.audioinfo.util import MockTag  # noqa: E402

windows_only = unittest.skipUnless(platforms.WINDOWS, 'Windows paths')


class Tag(MockTag):
    def __init__(self, path, **fields):
        MockTag.__init__(self)
        self.filepath = path
        self.fields = {'__ext': self.ext, **fields}

    def __getitem__(self, key):
        return self.fields[key]

    def keys(self):
        return list(self.fields)


class Names(unittest.TestCase):
    def test_component(self):
        for name, expected in (('R.E.M.', 'R.E.M'), ('con', '_con'), ('Aux.mp3', '_Aux.mp3'),
                               ('Console', 'Console'), ('COM1', '_COM1'), ('...', '_'), ('..', '..')):
            self.assertEqual(platforms.windows_component(name), expected)
        self.assertEqual(platforms.windows_component('R.E.M.', last=True), 'R.E.M.')

    def test_separators(self):
        convert = platforms.windows_separators
        self.assertEqual(convert(r'D:\Music\%artist%'), 'D:/Music/%artist%')
        self.assertEqual(convert(r'$replace(%a%, \,, x)\%b%'), r'$replace(%a%, \,, x)/%b%')

    def test_drive(self):
        self.assertEqual(platforms.split_drive('D:/a/%b%'), ('D:', '/a/%b%'))
        self.assertEqual(platforms.split_drive('//nas/music/%b%'), ('//nas/music', '/%b%'))
        self.assertEqual(platforms.split_drive('%a%: %b%'), ('', '%a%: %b%'))


@windows_only
class WindowsPaths(unittest.TestCase):
    def rename(self, pattern, is_dir=False, **fields):
        tag = Tag('C:/Music/Old/a.mp3', **fields)
        return functions.tag_to_filename(pattern, tag, tag, not is_dir, None, is_dir)

    def test_tag_to_filename(self):
        for pattern, expected in (
                ('%artist%', r'C:\Music\Old\R.E.M..mp3'),
                ('%artist%/%title%', r'C:\Music\R.E.M\Why.mp3'),
                (r'%artist%\%title%', r'C:\Music\R.E.M\Why.mp3'),
                ('./%artist%/%title%', r'C:\Music\Old\R.E.M\Why.mp3'),
                ('../%title%', r'C:\Music\Why.mp3'),
                ('/New/%title%', r'C:\New\Why.mp3'),
                (r'D:\New\%title%', r'D:\New\Why.mp3'),
                ('//nas/music/%title%', r'\\nas\music\Why.mp3')):
            self.assertEqual(self.rename(pattern, artist='R.E.M.', title='Why?'), expected, pattern)

    def test_tag_to_folder(self):
        self.assertEqual(self.rename('%artist%', True, artist='AUX'), r'C:\Music\_AUX')
        self.assertEqual(self.rename('%artist%/%title%', True, artist='A', title='B.'), r'C:\A\B')

    def test_filename_to_tag(self):
        self.assertEqual(findfunc.filenametotag('%artist%/%title%', r'C:\Music\A\B.mp3', True),
                         {'artist': 'A', 'title': 'B'})

    def test_case_only_rename(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new = os.path.join(folder, 'song.mp3'), os.path.join(folder, 'Song.mp3')
            open(old, 'w').close()
            self.assertTrue(util.rename(old, new))
            self.assertEqual(os.listdir(folder), ['Song.mp3'])
            open(os.path.join(folder, 'other.mp3'), 'w').close()
            with self.assertRaises(util.RenameError):
                util.rename(new, os.path.join(folder, 'other.mp3'))

    def test_locked_file_is_not_copied(self):
        with tempfile.TemporaryDirectory() as folder:
            old = os.path.join(folder, 'song.mp3')
            with open(old, 'w'):
                with self.assertRaises(util.RenameError):
                    util.rename(old, os.path.join(folder, 'new.mp3'))
            self.assertEqual(os.listdir(folder), ['song.mp3'])

    def test_player_command(self):
        self.assertEqual(platforms.split_command(r'"C:\Program Files\VLC\vlc.exe" --one-instance'),
                         [r'C:\Program Files\VLC\vlc.exe', '--one-instance'])
        self.assertEqual(platforms.split_command(sys.executable), [sys.executable])

    def test_trash(self):
        from send2trash import send2trash
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'größe.mp3')
            open(path, 'w').close()
            send2trash(path)
            self.assertFalse(os.path.exists(path))


class Playlists(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = os.path.realpath(folder)
            songs = [os.path.join(folder, 'Größe', '東京.mp3'), os.path.join(folder, 'B, c.mp3')]
            tags = [Tag(song) for song in songs]
            for relative in (False, True):
                playlist = os.path.join(folder, 'list.m3u')
                m3u.exportm3u(tags, playlist, None, relative)
                self.assertEqual(m3u.readm3u(playlist), songs)

    @windows_only
    def test_code_page(self):
        with tempfile.TemporaryDirectory() as folder:
            playlist = os.path.join(folder, 'list.m3u')
            with open(playlist, 'wb') as fo:
                fo.write('C:\\Größe.mp3\r\n'.encode('mbcs'))
            self.assertEqual(m3u.readm3u(playlist), ['C:\\Größe.mp3'])


if __name__ == '__main__':
    unittest.main()
