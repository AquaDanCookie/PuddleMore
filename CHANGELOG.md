# Changelog

## [0.4.0] (2026-12-28)

### Added

- A Windows build. Unpack the zip and start `PuddleMore.exe`. Python, TagLib and
  the Rust helper are included.
- On Windows, names made from tags leave out the characters Windows forbids, and
  names such as `CON` get a leading underscore. Patterns can start with a drive
  (`D:/Music/%artist%`) and use `\` or `/` between folders.
- `puddlemore --set-stdin` reads the fields to set as JSON from standard input.
- `PuddleMore --self-test` writes tags to temporary files and renames them, to
  check that an installation works.

### Changed

- The Rust helper in the Linux download has TagLib built in, so the TagLib
  runtime package is no longer needed to run it.
- Settings text files, playlists and tag exports are always written as UTF-8.

### Fixed

- Opening a file that does not state its length, such as some Matroska files, no
  longer closes PuddleMore.
- A Matroska, AIFF or TTA save that cannot replace the original file no longer
  leaves its temporary file behind.

## [0.3.0] (2026-12-04)

### Added

- Smooth mouse-wheel scrolling in lists, tables and dialogs. You can turn it off
  under Preferences → Appearance.
- Tag Tools can remove ID3 tags from WAV and AIFF files and APEv2 tags from TTA
  files, with Undo.

### Changed

- On fractionally scaled screens, the file list reuses drawn rows while you
  scroll or drag its scroll bar.
- Highlighted rows have more contrast behind white text.
- Help → GitHub project and Report a problem open this repository, and tag source
  requests identify as PuddleMore.
- `LICENSE` holds the full GPL-3.0 text.
- The Rust command line tool reports the same version as the app.

### Fixed

- Remove Tag no longer crashes on WAV and the other formats the Rust engine
  handles.
- Copy Selection, File → Tag, Tag → File, Sort By and the Tag Panel no longer
  crash after a field has been removed from those files.
- Playing several selected files works with the default `xdg-open` player, and a
  quoted player path may contain spaces.
- Opening a file with an unrecognised extension no longer fails while PuddleMore
  works out its type.

## [0.2.0] (2026-11-04)

### Added

- System, Light and Dark themes in the puddletag interface.
- Matroska, TTA/APEv2, AIFF/AIFC and WAV support through the Rust metadata
  engine.
- A Linux download that includes the Rust helper.

### Changed

- PuddleMore uses the puddletag PyQt6 interface again instead of the egui one.
  Python 3.10 or newer and the packages in `requirements.txt` are required.
- The project lives at the root of the repository.

## [0.1.0] (2026-11-04)

### Added

- First version: a tag editor written in Rust with egui, with an editable table,
  filtering, undo, actions, file renaming, artwork, playlists and tag export.
- Native Matroska, AIFF and APEv2 engines, and TagLib for the other formats.
- A command line mode that prints and edits tags without opening the window.
