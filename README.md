<p align="center">
  <img src="PuddleMore.png?v=1" width="112" alt="PuddleMore icon">
</p>

<h1 align="center">PuddleMore</h1>

<p align="center">
  A spreadsheet-style audio and video metadata editor for Linux and Windows. It
  is a puddletag fork that keeps the original PyQt6 layout and adds a high-contrast
  dark theme, extra container support and a Rust metadata engine for formats
  mutagen does not cover. A light theme and a follow-system option are in
  Preferences.
</p>

<p align="center">
  <img alt="Python" src="https://emblem.xdan.cc/badge.svg?label=python&amp;message=3.10%2B&amp;look=connected&amp;labelColor=%233D3D3D&amp;color=%2399AAFF&amp;icon=python">
  <img alt="Rust" src="https://emblem.xdan.cc/badge.svg?label=rust&amp;message=stable&amp;look=connected&amp;labelColor=%233D3D3D&amp;color=%2399AAFF&amp;icon=rust">
  <img alt="Platform: Linux and Windows" src="https://emblem.xdan.cc/badge.svg?label=platform&amp;message=Linux%20%7C%20Windows&amp;look=connected&amp;labelColor=%233D3D3D&amp;color=%2399AAFF&amp;icon=linux">
  <img alt="License" src="https://emblem.xdan.cc/badge.svg?label=license&amp;message=GPL-3.0-or-later&amp;look=connected&amp;labelColor=%233D3D3D&amp;color=%2399AAFF&amp;icon=material-symbols:license">
</p>

<p align="center">
  <img src="screenshots/PuddleMore-dark.png?v=2" alt="PuddleMore main window with the dark theme">
</p>

---

## Features

- Original puddletag spreadsheet UI with the Tag Panel, Artwork, Filesystem,
  Filter, Logs, Stored Tags, Actions, Functions, Preview Mode and Extended Tags.
- A high-contrast dark theme. Light and System themes are under
  Preferences → Appearance.
- Smooth mouse-wheel scrolling in lists, tables and dialogs. You can turn it
  off under Preferences → Appearance.
- On fractionally scaled screens the file list reuses drawn rows while you
  scroll or drag its scroll bar, so it keeps up with the movement.
- Matroska/WebM/MKA support for Segment Info `Title`, global and targeted tags,
  attachments and cover art.
- TTA APEv2, native AIFF/AIFC text chunks, WAV/WAVE, MP1/MP2, M4B, OGA and
  WMA/ASF extension routing.
- Playlists, tag export, tag tools, file renaming and the original puddletag
  workflows.
- Rust CLI for scripting and native metadata work.

## Requirements

Windows:

- 64-bit Windows 10 or 11. The download includes everything else.

Linux:

- An X11 or Wayland session
- Python 3.10 or newer
- Python packages from `requirements.txt`

Building the Rust helper yourself also needs Rust, Cargo and TagLib 2.x. See
[Rust helper](#rust-helper).

## Install

Download the file for your system from the
[latest release](https://github.com/AquaDanCookie/PuddleMore/releases/latest).

### Windows

1. Unpack `PuddleMore-v<version>-x86_64-windows.zip` where you want to keep it.
2. Start `PuddleMore.exe` in the unpacked folder. It needs the other files
   there, so move the whole folder if you move it.

The program is not signed, so SmartScreen may warn on the first start. Choose
**More info**, then **Run anyway**.

### Linux

Unpack `PuddleMore-v<version>-x86_64-linux.tar.gz`, open a terminal in the
folder, and install the Python dependencies in a virtual environment:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The Rust helper in the download has TagLib built in. It needs glibc 2.35 or
newer.

## Run

On Windows, start `PuddleMore.exe`, or drop files and folders on it to open them.

On Linux:

```sh
./PuddleMore
```

Pass files or folders to open them directly:

```sh
./PuddleMore song.mkv Album/
```

`--self-test` checks an installation: it writes and reads tags on temporary
files, renames them and exits.

The Linux launcher uses `.venv/bin/python` when it exists and falls back to
`python3`. If the Rust helper is missing, it builds
`rust/target/release/puddlemore` on first use when Cargo is available.

The desktop entry `PuddleMore.desktop` expects the `PuddleMore` launcher to be
on `PATH` and an installed icon named `PuddleMore`.

## Windows notes

- Settings are in `%APPDATA%\PuddleMore`, and actions, plugins and translations
  in its `data` folder. Error details go to `puddletag.log` there.
- Names made from tags leave out `/ \ * ? " | : < >`. A name Windows reserves,
  such as `CON`, gets a leading underscore.
- Patterns can start with a drive and use `/` or `\` between folders, as in
  `D:\Music\%artist%\%title%`.
- The Play command uses the default Windows player until you set a program in
  Preferences.
- Import Music Library is not in the menu, because the Quod Libet and Rhythmbox
  libraries it reads are Linux programs' files.
- The System theme follows the Windows app mode while PuddleMore is open.
- AcoustID lookups need `fpcalc.exe` from
  [Chromaprint](https://acoustid.org/chromaprint). Put it next to
  `PuddleMore.exe` or on `PATH`.

## Formats

| Container | Extensions |
| --- | --- |
| ID3v1/ID3v2 | `.mp1`, `.mp2`, `.mp3`, `.wav`, `.wave`, `.aif`, `.aifc`, `.aiff`, `.tta` |
| MP4 atoms | `.mp4`, `.m4a`, `.m4b`, `.m4v` |
| Vorbis comments | `.ogg`, `.oga`, `.opus`, `.spx`, `.flac` |
| APEv2 | `.ape`, `.wv`, `.mpc`, `.tta`, `.tak`, `.ofr` |
| Windows Media | `.wma`, `.wmv`, `.asf` |
| Matroska | `.mka`, `.mkv`, `.webm` |

## Rust helper

The Rust application in `rust/` is the metadata adapter for Matroska, TTA/APEv2,
native AIFF and WAV. It also provides a standalone CLI and egui interface. In the
Windows download it is `puddlemore-cli.exe`.

Building it on Linux needs the TagLib 2.x development headers. On Debian and
Ubuntu releases that ship TagLib 2 that is `sudo apt install libtagc0-dev`, on
Fedora `sudo dnf install taglib-devel`. Then:

```sh
cd rust
cargo build --release
```

[rust/README.md](rust/README.md) has the steps for Windows and for building
TagLib in.

The Python bridge uses `rust/target/release/puddlemore`. Set `PUDDLEMORE_BIN` to
point it at another binary.

```sh
rust/target/release/puddlemore --print song.mkv
rust/target/release/puddlemore --print --json Album/
rust/target/release/puddlemore --set 'title=New title' --set year=2026 song.mkv
```

See [rust/README.md](rust/README.md) for the engine details.

## Development

```sh
.venv/bin/python -m compileall -q puddlestuff puddlemore_main.py
.venv/bin/python -m unittest discover -s tests
./PuddleMore --self-test
cd rust
cargo fmt --check
cargo test
cargo build --release
```

The Rust tests cover column labels, JSON escaping, APEv2 keys and footers, AIFF
chunk mapping, actions, pattern rendering, filename parsing, playlists, export,
ID3 removal and the metadata engines.

To build the Windows folder, build the Rust helper, then run these on Windows.
Copy `rust\target\release\puddlemore.exe` to
`dist\PuddleMore\puddlemore-cli.exe` afterwards.

```powershell
pip install -r requirements.txt pyinstaller
python -m PyInstaller packaging/PuddleMore.spec
```

GitHub Actions runs the tests and the self-test on Linux and Windows for every
push, and starts both packaged builds before a release.

## Project layout

```text
PuddleMore/
├── PuddleMore                  Linux launcher
├── PuddleMore.desktop          desktop entry
├── PuddleMore.png              application icon
├── puddlemore_main.py          PyQt6 entry point
├── puddlestuff/                puddletag UI and metadata layer
│   ├── platforms.py            Windows and Linux differences
│   ├── selftest.py             the --self-test check
│   ├── theme.py                System, Light and Dark palettes
│   ├── smoothscroll.py         mouse-wheel scrolling animation
│   └── audioinfo/rustbridge.py Rust format adapter
├── rust/                       Rust engine, CLI and standalone egui UI
├── packaging/                  PyInstaller spec for Windows
├── tests/                      Python tests
├── requirements.txt
├── screenshots/
├── CHANGELOG.md
├── LICENSE, copyright, THANKS
└── README.md
```

## Known limits

- Matroska cover art and targeted tags are preserved by the Rust engine, but
  cover art is not exposed through the bridge's Artwork panel yet.
- Matroska saves rebuild the segment instead of streaming unchanged clusters.
- WMA/WMV/ASF use mutagen through puddletag. Arbitrary ASF attributes that
  mutagen does not expose are not editable.
- Raw AC3 and DTS bitstreams are not scanned.
- On Windows, paths longer than 260 characters only work when long paths are
  enabled in Windows.
- The Windows build is tested on GitHub's Windows runner. It has not been tried
  on a desktop PC yet.

## Documentation

- [PuddleMore_PROJECT_SUMMARY.md](PuddleMore_PROJECT_SUMMARY.md) covers the
  architecture, verification and known limits.
- [rust/README.md](rust/README.md) covers the Rust engine, CLI and tests.

## License

PuddleMore is based on puddletag by concentricpuddle and is distributed under
the GNU General Public License, version 3 or later. See [LICENSE](LICENSE) and
[copyright](copyright). The application icons come from the Oxygen Project and
are licensed under the GPLv3. The Rust helper in the downloads includes TagLib
(LGPL 2.1 or MPL 1.1) and zlib. The Windows download also includes Python, Qt and
PyQt6. Additional credits are in [THANKS](THANKS).
