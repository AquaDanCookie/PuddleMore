import html
import math
import os
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
from copy import copy, deepcopy
from operator import itemgetter
from os import path
from subprocess import Popen
from typing import Dict
from send2trash import send2trash

from PyQt6.QtCore import QAbstractTableModel, QEvent, QItemSelection, QItemSelectionModel, QItemSelectionRange, \
    QMetaObject, QMimeData, QModelIndex, QObject, QPoint, QPointF, QRect, QTimer, QUrl, Qt, pyqtSignal, pyqtSlot, Q_ARG
from PyQt6.QtGui import QAction, QColor, QFont, QDrag, QImage, QPainter, QPaintEvent, QPalette, QRegion, QTransform
from PyQt6.QtWidgets import QAbstractItemDelegate, QAbstractItemView, QApplication, QDialog, QGridLayout, QGroupBox, \
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QStyledItemDelegate, \
    QStyleOptionViewItem, QTableView, QVBoxLayout

from . import audioinfo
from .audioinfo import (PATH, FILENAME, DIRPATH, FILETAGS, READONLY, INFOTAGS, DIRNAME,
                        EXTENSION, FILENAME_NO_EXT, PARENT_DIR, CaselessDict, encode_fn, decode_fn, get_filename_tags)
from .puddleobjects import (unique, partial, natural_sort_key, gettag,
                            HeaderSetting, getfiles, progress, PuddleConfig, singleerror, winsettings, issubfolder,
                            fnmatch)

from collections import defaultdict
from .util import write, to_string
from .constants import SELECTIONCHANGED, SEPARATOR, BLANK
from . import confirmations
import logging
from .translations import translate
from .util import rename_error_msg
from .platforms import WINDOWS, native_path, split_command
from .audio_filter import parse as filter_audio

the_break = False

status = {}

LIBRARY = '__library'
HIGHLIGHTCOLOR = Qt.GlobalColor.green
SHIFT_RETURN = 2
RETURN_ONLY = 1


def _default_audio_player():
    if sys.platform.startswith("linux"):
        return 'xdg-open'
    elif sys.platform == "darwin":
        return 'open -a iTunes'
    elif WINDOWS:
        return ''  # whatever Windows opens the file with
    return "clementine -p"


def commontag(tag, tags):
    x = defaultdict(lambda: [])
    for audio in tags:
        if tag in audio:
            x[audio[tag][0]].append(audio)
        else:
            x[''].append(audio)
    return x


def not_in_dirs(files, dirs):
    if not dirs:
        return files
    prefixes = tuple(os.path.join(encode_fn(d), '') for d in dirs)
    return [z for z in files if not z.startswith(prefixes)]


def loadsettings(filepath=None):
    settings = PuddleConfig()
    if filepath:
        settings.filename = filepath
    titles = settings.get('tableheader', 'titles', [
        translate('Fields', 'Filename'), translate('Fields', 'Artist'),
        translate('Fields', 'Title'), translate('Fields', 'Album'),
        translate('Fields', 'Track'), translate('Fields', 'Length'),
        translate('Fields', 'Year'), translate('Fields', 'Bitrate'),
        translate('Fields', 'Genre'), translate('Fields', 'Comment'),
        translate('Fields', 'Dirpath')])
    tags = settings.get('tableheader', 'tags',
                        ['__filename', 'artist', 'title', 'album', 'track',
                         '__length', 'year', '__bitrate', 'genre', 'comment', '__dirpath'])
    # checked = settings.get('tableheader', 'enabled', range(len(tags)), True)
    # checked = []
    fontsize = settings.get('table', 'fontsize', 0, True)
    rowsize = settings.get('table', 'rowsize', -1, True)
    v1_option = settings.get('id3tags', 'v1_option', 2)
    v2_option = settings.get('id3tags', 'v2_option', 4)
    audioinfo.id3.v1_option = v1_option
    audioinfo.id3.v2_option = v2_option
    filespec = ';'.join(settings.get('table', 'filespec', []))

    return (list(zip(titles, tags)), fontsize, rowsize, filespec)


def caseless(tag, audio):
    if tag in audio:
        return tag
    smalltag = tag.lower()
    try:
        return [z for z in audio if isinstance(z, str) and z.lower() == smalltag][0]
    except IndexError:
        return tag


def has_previews(tags=None, parent=None, msg=None):
    """Disables preview mode. Returns True if disable successful, else False.

    Displays a confirmation to the user (message box) asking if they want
    to exit Preview Mode if any files contain previews. If the user selects
    that they want to exit, then True is returned. Preview Mode is not
    changed.

    If not previews in tags, then True is returned.

    tags is a list of audioinfo.Tag object with the preview attribute.
        If preview not empty, the file will be considered to have a preview.
        If not specified status['alltags'] is used.
    parent => A window to have as the parent for the message box.
    msg => Message to show in message box.
    """

    if msg is None:
        msg = translate("Previews", 'Do you want to exit Preview Mode? Unsaved changes will be discarded')

    if tags is None:
        tags = status['alltags']

    previews = False
    for z in tags:
        if z.preview:
            previews = True
            break

    if previews and confirmations.should_show('preview_mode'):
        ret = QMessageBox.question(parent, 'puddletag', msg)
        if ret != QMessageBox.StandardButton.Yes:
            return True
    return False


def tag_in_file(tag, audio):
    if tag in audio:
        return tag
    smalltag = tag.lower()
    try:
        return [z for z in audio if z.lower() == smalltag][0]
    except IndexError:
        return None


def model_tag(model, base=audioinfo.AbstractTag):
    class ModelTag(base):
        def __init__(self, *args, **kwargs):
            self.preview = CaselessDict()
            self.edited = None
            super(ModelTag, self).__init__(*args, **kwargs)

        @property
        def images(self):
            if not self.IMAGETAGS:
                return []
            if model.previewMode and '__image' in self.preview:
                return self.preview['__image']
            else:
                return base.images.fget(self)

        @images.setter
        def images(self, value):
            if not self.IMAGETAGS:
                return
            if model.previewMode:
                self.preview['__image'] = value
            else:
                base.images.fset(self, value)

        def __contains__(self, key):
            if model.previewMode:
                if key in self.preview:
                    return True
            return base.__contains__(self, key)

        def stored(self, key):
            """Whether the file itself has key, whatever the previews hold."""
            return base.__contains__(self, key)

        def clear(self):
            self.preview.clear()
            super(ModelTag, self).clear()

        def clean(self):
            for k, v in self.preview.items():
                real = self.realvalue(k, '')
                if not isinstance(real, str):
                    real = ''.join(real)

                if not isinstance(v, str):
                    v = ''.join(v)

                if real == v:
                    del (self.preview[k])

        def __delitem__(self, key):
            if key in INFOTAGS:
                return
            if model.previewMode and key in self.preview:
                del (self.preview[key])
            else:
                super(ModelTag, self).__delitem__(key)

        def delete(self, tag=None):
            if model.previewMode:
                return
            try:
                base.delete(self, tag)
            except TypeError:
                base.delete(self)

        def equal_fields(self):
            if not (model.previewMode and self.preview):
                return []
            ret = []
            for k, v in self.preview.items():
                if k == '__image':
                    continue
                real = self.realvalue(k, '')
                if not isinstance(real, str):
                    real = ''.join(real)

                if not isinstance(v, str):
                    v = ''.join(v)

                if real == v:
                    ret.append(k)
            return ret

        def __getitem__(self, key):
            if model.previewMode and key in self.preview:
                return self.preview[key]
            else:
                return super(ModelTag, self).__getitem__(key)

        def keys(self):
            keys = list(super(ModelTag, self).keys())
            if model.previewMode and self.preview:
                [keys.append(key) for key in self.preview
                 if key not in keys]
            return keys

        def __len__(self):
            return len(list(self.keys()))

        def realvalue(self, key, default=None):
            try:
                return base.__getitem__(self, key)
            except KeyError:
                if default is not None:
                    return default
                raise

        def __setitem__(self, key, value):
            if model.previewMode:
                if key in FILETAGS:
                    value = to_string(value)

                if key not in READONLY:
                    if not value and key in self.preview:
                        del (self.preview[key])
                    else:
                        self.preview[key] = value
                    if key in FILETAGS:
                        self.update_file_fields_in_preview(key)
            else:
                super(ModelTag, self).__setitem__(key, value)

        def update_file_fields_in_preview(self, changed_key):
            """ Reimplements the setter-logic of the matching properties in MockTag, but for the preview."""
            if not changed_key or changed_key == PATH:
                filepath = self[PATH]
            elif changed_key in (DIRPATH, FILENAME):
                filepath = path.join(self[DIRPATH], self[FILENAME])
            elif changed_key in (FILENAME_NO_EXT, EXTENSION):
                filepath = path.join(self[DIRPATH], self[FILENAME_NO_EXT])
                if self[EXTENSION]:
                    filepath += os.path.extsep + self[EXTENSION]
            elif changed_key == DIRNAME:
                filepath = path.join(path.dirname(self[DIRPATH]), self[DIRNAME], self[FILENAME])
            else:
                return

            # clear all file fields from the preview
            for k in FILETAGS:
                if k in self.preview:
                    del self.preview[k]
            # and then write only those that actually are different
            for k, v in get_filename_tags(filepath).items():
                if self[k] != v:
                    self.preview[k] = v

        def update(self, dictionary=None):
            if not dictionary:
                return
            if model.previewMode:
                for k, v in dictionary.items():
                    self[k] = v
            else:
                super().update(dictionary)

    return ModelTag


def _Tag(model):
    wrapped = dict((Kind[0], model_tag(model, Kind[1])) for Kind in audioinfo.options)

    def ReplacementTag(filename):
        try:
            return audioinfo.open_tag(filename, lambda Kind: wrapped[Kind[0]])
        except IOError:
            logging.info("Can't open file %s", filename)
            return None

    return ReplacementTag


class Properties(QDialog):
    def __init__(self, info, parent=None):
        """Shows a window with the properties in info.

        info should be a list of 2-entry tuples. These tuples should consists
        of a string in the 0-th index to be used as the title of a group.
        The first index (the properties) should also be a list length 2 tuples.
        Both indexes containing strings. Where the 0-th is used as the description
        and the other as the value.

        .e.g
        [('File', [('Filename', '/Hip Hop Songs/Nas-These Are Our Heroes .mp3'),
                  ('Size', '6151 kB'),
                  ('Path', 'Nas - These Are Our Heroes .mp3'),
                  ('Modified', '2009-07-28 14:04:05'),
                  ('ID3 Version', 'ID3v2.4')]),
        ('Version', [('Version', 'MPEG 1 Layer 3'),
                    ('Bitrate', '192 kb/s'),
                    ('Frequency', '44.1 kHz'),
                    ('Mode', 'Stereo'),
                    ('Length', '4:22')])]
        """
        QDialog.__init__(self, parent)
        winsettings('fileinfo', self)
        self.setWindowTitle(translate("Shortcut Settings", 'File Properties'))
        self._load(info)

    def _load(self, info):
        vbox = QVBoxLayout()
        interaction = Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        for title, items in info:
            frame = QGroupBox(title)
            framegrid = QGridLayout()
            framegrid.setColumnStretch(1, 1)
            for row, value in enumerate(items):
                prop = QLabel(value[0] + ':')
                prop.setTextInteractionFlags(interaction)
                framegrid.addWidget(prop, row, 0)
                propvalue = QLabel('<b>%s</b>' % html.escape(value[1]))

                propvalue.setTextInteractionFlags(interaction)
                framegrid.addWidget(propvalue, row, 1)
            frame.setLayout(framegrid)
            vbox.addWidget(frame)
        close = QPushButton('Close')
        close.clicked.connect(self.close)
        hbox = QHBoxLayout()
        hbox.addStretch()
        hbox.addWidget(close)
        vbox.addLayout(hbox)
        self.setLayout(vbox)


class ColumnSettings(HeaderSetting):
    """A dialog that allows you to edit the header of a TagTable widget."""
    title = translate("Column Settings", 'Columns')

    def __init__(self, parent=None, showok=False, status=None, table=None):

        self.tags, fontsize, rowsize, filespec = loadsettings()

        checked = []

        if table is None and status is not None:
            table = status['table']

        if table is not None:
            tags = table.model().headerdata
            hd = table.horizontalHeader()

            tags = ([hd.visualIndex(i), z, hd.isSectionHidden(i)] for i, z in
                    enumerate(tags))
            tags = sorted(tags)
            checked = [i for i, t in enumerate(tags) if not t[2]]
            tags = [tuple(z[1]) for z in tags]
            [tags.append(z) for z in self.tags if z not in tags]
            self.tags = tags

        HeaderSetting.__init__(self, self.tags, parent, showok, True)

        if showok:
            winsettings('columnsettings', self)

        self.setWindowFlags(Qt.WindowType.Widget)
        label = QLabel(translate("Column Settings", 'Adjust visibility of columns.'))
        self.grid.addWidget(label, 0, 0)
        items = [self.listbox.item(z) for z in range(self.listbox.count())]

        if not checked:
            checked = list(range(len(tags)))
        [z.setCheckState(Qt.CheckState.Checked) if i in checked
         else z.setCheckState(Qt.CheckState.Unchecked) for i, z in enumerate(items)]

    def applySettings(self, control=None):
        row = self.listbox.currentRow()
        if row > -1:
            self.tags[row][0] = str(self.textname.text())
            self.tags[row][1] = str(self.tag.currentText())
        checked = [z for z in range(self.listbox.count()) if
                   self.listbox.item(z).checkState() == Qt.CheckState.Checked]
        titles = [z[0] for z in self.tags]
        tags = [z[1] for z in self.tags]
        cparser = PuddleConfig()
        cparser.set('tableheader', 'titles', titles)
        cparser.set('tableheader', 'tags', tags)

        hidden = [i for i, z in enumerate(self.tags) if i not in checked]

        if control:
            control.horizontalHeader().reset()
            control.setHeaderTags(self.tags, hidden)
            control.restoreSelection()
            control.horizontalHeader().reset()
        else:
            self.headerChanged.emit(self.tags, hidden)

    def add(self):
        HeaderSetting.add(self)
        self.listbox.currentItem().setCheckState(Qt.CheckState.Checked)

    def duplicate(self):
        item = self.listbox.currentItem()
        checked = item.checkState()
        HeaderSetting.duplicate(self)
        self.listbox.currentItem().setCheckState(checked)

    def okClicked(self):
        self.applySettings()
        self.close()


class TagModel(QAbstractTableModel):
    """The model used in TableShit
    Methods you shoud take not of are(read docstrings for more):

    setData -> As per the usual model, can only write one tag at a time.
    setRowData -> Writes a row's tags at once.
    undo -> undo's changes
    setTestData and unSetTestData -> Used to display temporary values in the table.
    """
    fileChanged = pyqtSignal(name='fileChanged')
    aboutToSort = pyqtSignal(name='aboutToSort')
    sorted = pyqtSignal(name='sorted')
    previewModeChanged = pyqtSignal(bool, name='previewModeChanged')
    dirsmoved = pyqtSignal(list, name='dirsmoved')
    libfilesedited = pyqtSignal(list, name='libfilesedited')
    setDataError = pyqtSignal(str, name='setDataError')
    enableUndo = pyqtSignal(bool, name='enableUndo')

    def __init__(self, headerdata, taginfo=None):
        """Load tags.

        headerdata must be a list of tuples
        where the first item is the displayrole and the second
        the tag to be used as in [("Artist", "artist"), ("Title", title")].

        taginfo is a list of audioinfo.Tag objects."""

        QAbstractTableModel.__init__(self)
        self.alternateAlbumColors = True
        self._headerData = []
        self.headerdata = headerdata
        self.colorRows = []
        self.sortOrder = (0, Qt.SortOrder.AscendingOrder)
        self.saveModification = True
        self._filtered = []
        self._filterPattern = None
        self._previewMode = False
        self._prevhighlight = []
        self._permah = []
        self.permaColor = QColor(Qt.GlobalColor.green)
        self._colored = []
        audioinfo.Tag = _Tag(self)
        audioinfo.model_tag = partial(model_tag, self)
        self.showToolTip = True
        status['previewmode'] = False
        self._previewBackground = None
        self._selectionBackground = None
        self._undo = defaultdict(lambda: {})
        self._previewUndo = defaultdict(lambda: {})
        self.sortFields = []
        self.reverseSort = True
        self._savedundolevel = None

        with self.reset_context():
            if taginfo is not None:
                self.taginfo = unique(taginfo)
                self.sortByFields(self.sortFields, reverse=self.reverseSort)
            else:
                self.taginfo = []
            for z in self.taginfo:
                z.preview = {}
                z.previewundo = {}
                z.undo = {}
                z.color = None
                z._temp = {}
                if not hasattr(z, 'library'):
                    z.library = None
        self.undolevel = 0
        self._fontSize = QFont().pointSize()

    @property
    def fontSize(self):
        return self._fontSize

    @fontSize.setter
    def fontSize(self, size):
        self._fontSize = size
        top = self.index(0, 0)
        bottom = self.index(self.rowCount() - 1, self.columnCount() - 1)
        self.dataChanged.emit(top, bottom)

    @property
    def headerdata(self):
        return self._headerData

    @headerdata.setter
    def headerdata(self, tags):

        new_tags = []
        indexes = {}

        for i, t in enumerate(tags):
            t = tuple(t)
            if t not in indexes:
                indexes[t] = i
                new_tags.append(t)

        self._headerData = new_tags

    @property
    def columns(self) -> Dict[int, str]:
        """Return a mapping from column index to tag field of that column."""
        return {idx: field for idx, (title, field) in enumerate(self.headerdata)}

    @property
    def previewBackground(self):
        return self._previewBackground

    @previewBackground.setter
    def previewBackground(self, val):
        self._previewBackground = val
        rows = [i for i, z in enumerate(self.taginfo) if z.preview]
        if rows:
            top = self.index(min(rows), 0)
            bottom = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(top, bottom)

    @property
    def previewMode(self):
        return self._previewMode

    @previewMode.setter
    def previewMode(self, value):
        if not value and self._previewMode:
            rows = []
            for row, audio in enumerate(self.taginfo):
                if audio.preview:
                    audio.preview = {}
                    rows.append(row)
            if rows:
                top = self.index(min(rows), 0)
                bottom = self.index(max(rows), self.columnCount() - 1)
                self.dataChanged.emit(top, bottom)

            self.undolevel = self._savedundolevel
            self._previewUndo.clear()
        else:
            self._savedundolevel = self.undolevel
        self._previewMode = value
        status['previewmode'] = value
        self.previewModeChanged.emit(value)

    @property
    def selectionBackground(self):
        return self._selectionBackground

    @selectionBackground.setter
    def selectionBackground(self, val):
        self._selectionBackground = val
        rows = [i for i, z in enumerate(self.taginfo) if z.color]
        if rows:
            top = self.index(min(rows), 0)
            bottom = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(top, bottom)

    @property
    def undolevel(self):
        return self._undolevel

    @undolevel.setter
    def undolevel(self, value):
        if value == 0:
            self.enableUndo.emit(False)
            if self.previewMode:
                self._previewUndo.clear()
            else:
                self._undo.clear()
        else:
            self.enableUndo.emit(True)
        self._undolevel = value

    def _addUndo(self, audio, undo):
        if self.previewMode:
            self._previewUndo[self.undolevel][audio] = undo
        else:
            self._undo[self.undolevel][audio] = undo

    def _splitFiltered(self, audios):
        """Returns the audios the applied filter shows, and the ones it hides."""
        if not self._filterPattern:
            return audios, []
        results = [(filter_audio(a, self._filterPattern), a) for a in audios]
        return [a for shown, a in results if shown], [a for shown, a in results if not shown]

    def applyFilter(self, pattern=None, matchcase=True):
        self._filterPattern = pattern
        with self.reset_context():
            self.taginfo = self.taginfo + self._filtered
            if self._filtered:
                for field in self.sortFields:
                    self.taginfo.sort(key=lambda a: natural_sort_key(a.get(field, '')), reverse=self.reverseSort)
            taginfo = self.taginfo
            if (not pattern) and (not self._filtered):
                return
            elif not pattern:
                self._filtered = []
                return

            filtered = [(filter_audio(a, pattern), a) for a in self.taginfo]
            self._filtered = [z[1] for z in filtered if not z[0]]
            self.taginfo = [z[1] for z in filtered if z[0]]

    def changeFolder(self, olddir, newdir):
        """Used for changing the directory of all the files in olddir to newdir.
        i.e. All children of olddir will now become children of newdir

        No actual moving is done though."""

        olddir = encode_fn(olddir)

        folder = itemgetter(DIRPATH)
        tags = [(i, z) for i, z in enumerate(self.taginfo)
                if z.dirpath.startswith(olddir)]
        libtags = []
        for i, audio in tags:
            if audio.dirpath == olddir:
                audio.dirpath = newdir
            elif issubfolder(olddir, audio.dirpath):  # Newdir is a parent
                audio.dirpath = os.path.join(newdir, audio.dirname)
            if audio.library:
                audio.save(True)
        rows = [z[0] for z in tags]
        if rows:
            self.dataChanged.emit(
                self.index(min(rows), 0), self.index(max(rows),
                                                     self.columnCount() - 1))

    def columnCount(self, index=QModelIndex()):
        return len(self.headerdata)

    def _toString(self, val):
        if isinstance(val, str):
            return val.replace('\n', ' ')
        else:
            try:
                return '\\\\'.join(val).replace('\n', ' ')
            except TypeError:
                return str(val)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = index.row()
        if not index.isValid() or not (0 <= row < len(self.taginfo)):
            return None

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.EditRole):
            try:
                audio = self.taginfo[row]
                tag = self.headerdata[index.column()][1]
                val = self._toString(audio[tag])
            except (KeyError, IndexError):
                return None

            if role == Qt.ItemDataRole.ToolTipRole:
                if not self.showToolTip:
                    return None
                if self.previewMode and \
                        audio.preview and tag in audio.preview:
                    try:
                        real = self._toString(audio.realvalue(tag))
                        if not real:
                            real = BLANK
                    except KeyError:
                        real = BLANK
                    if real != val:
                        tooltip = translate('Table', "Preview: {}\nReal: {}").format(val, self._toString(real))
                    else:
                        tooltip = val
                else:
                    tooltip = val
                return tooltip
            return val
        elif role == Qt.ItemDataRole.BackgroundRole:
            return self._background(self.taginfo[row])
        elif role == Qt.ItemDataRole.FontRole:

            field = self.headerdata[index.column()][1]
            f = QFont()
            if f.pointSize() != self.fontSize:
                f.setPointSize(self.fontSize)
            style = self._previewStyle(self.taginfo[row], field)
            if style == 'bold':
                f.setBold(True)
            elif style == 'italic':
                f.setItalic(True)
            return f
        return None

    def _background(self, audio):
        if audio.color:
            return audio.color
        if self.previewMode and audio.preview:
            return self.previewBackground
        return None

    def _previewStyle(self, audio, field):
        """'bold' for a preview that changes the field, 'italic' for one that doesn't."""
        if field not in audio.preview:
            return None
        real = audio.realvalue(field, '')
        return 'bold' if self._toString(audio[field]) != self._toString(real) else 'italic'

    def cellAppearance(self, row, column):
        """Everything data() contributes to how a cell is drawn, as a hashable value."""
        audio = self.taginfo[row]
        field = self.headerdata[column][1]
        try:
            text = self._toString(audio[field])
        except (KeyError, IndexError):
            text = None
        background = self._background(audio)
        if background is not None:
            background = QColor(background).rgba()
        return text, background, self._previewStyle(audio, field), self.fontSize

    def deleteTag(self, row=None, audio=None, delete=True):
        if row is not None:
            audio = self.taginfo[row]
        tags = audio.usertags
        try:
            tags['__image'] = audio['__image']
        except KeyError:
            pass
        if delete:
            audio.delete()
        self._addUndo(audio, tags)

    def deleteTags(self, rows):
        [self.deleteTag(row) for row in rows]
        self.undolevel += 1

    def dropMimeData(self, data, action, row, column, parent=QModelIndex()):
        return True

    # Built once: combining enum flags in Python on every call showed up in paint time.
    CELL_FLAGS = (Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled |
                  Qt.ItemFlag.ItemNeverHasChildren | Qt.ItemFlag.ItemIsEditable |
                  Qt.ItemFlag.ItemIsDropEnabled)

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsEnabled
        return self.CELL_FLAGS

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if orientation == Qt.Orientation.Horizontal:
                return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            try:
                return str(self.headerdata[section][0])
            except IndexError:
                return None
        return int(section + 1)

    def highlight(self, rows):
        rows = rows[::]
        hcolor = self.selectionBackground
        nolight = set(self._prevhighlight).difference(rows)
        self._prevhighlight = rows[::]
        rows.extend(nolight)
        taginfo = self.taginfo

        def set_color(row):
            if row < len(taginfo):
                if row in nolight:
                    if taginfo[row] in self._colored:
                        taginfo[row].color = self.permaColor
                    else:
                        taginfo[row].color = None
                else:
                    taginfo[row].color = hcolor

        [set_color(row) for row in rows]
        if rows:
            top = self.index(min(rows), 0)
            bottom = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(top, bottom)

    def insertColumns(self, column, count, parent=QModelIndex(), data=None):
        self.beginInsertColumns(parent, column, column + count)
        if data:
            self.headerdata.extend(data)
        else:
            self.headerdata += [("", "") for z in range(count - column + 1)]
        self.endInsertColumns()
        return True

    def reloadTags(self, tags):
        for z in tags:
            z.preview = {}
            z.undo = {}
            z.previewundo = {}
            z.color = None
            z._temp = {}
            if not hasattr(z, 'library'):
                z.library = None

        fns = dict((f.filepath, i) for i, f in enumerate(self.taginfo))

        to_append = []

        num_rows_to_insert = 0

        first = self.rowCount()
        for t in tags:
            if t.filepath in fns:
                self.taginfo[fns[t.filepath]] = t
            else:
                self.taginfo.append(t)
                num_rows_to_insert = 1

        self.beginInsertRows(QModelIndex(), first, len(self.taginfo) - 1)
        self.endInsertRows()

    def load(self, taginfo, headerdata=None, append=False):
        """Loads tags as in __init__.
        If append is true, then the tags are just appended."""
        if headerdata is not None:
            self.headerdata = headerdata

        for z in taginfo:
            z.preview = {}
            z.undo = {}
            z.previewundo = {}
            z.color = None
            z._temp = {}
            if not hasattr(z, 'library'):
                z.library = None

        if append:
            for field in self.sortFields:
                getter = lambda audio: audio.get(field, '')
                taginfo.sort(key=lambda a: natural_sort_key(a.get(field, '')), reverse=self.reverseSort)

            loaded_filenames = set(z.filepath for z in self.taginfo + self._filtered)
            new_tags = [z for z in taginfo if z.filepath not in loaded_filenames]
            new_tags, hidden = self._splitFiltered(new_tags)
            self._filtered.extend(hidden)

            if not new_tags:
                return

            first = self.rowCount()
            self.beginInsertRows(QModelIndex(), first, first + len(new_tags) - 1)
            self.taginfo.extend(new_tags)
            self.endInsertRows()

            top = self.index(first, 0)
            bottom = self.index(self.rowCount() - 1, self.columnCount() - 1)
            self.dataChanged.emit(top, bottom)
        else:
            with self.reset_context():
                self.taginfo, self._filtered = self._splitFiltered(taginfo)
            self.sortByFields(self.sortFields, reverse=self.reverseSort)
            [setattr(z, 'color', None) for z in self.taginfo if z.color]
            self.undolevel = 0

    def moveRows(self, rows, row):

        taginfo = self.taginfo
        rows = sorted(rows)

        tags = [taginfo[i] for i in rows]

        num_moved = len(rows)

        first = min(rows)
        first = first if first < row else row

        last = max(rows)
        last = last if last > row else row

        top = self.index(first, 0)
        bottom = self.index(last, self.columnCount() - 1)

        while rows:
            del (taginfo[rows[0]])
            rows = [i - 1 for i in rows[1:]]

        if row >= len(taginfo):
            row = row - num_moved
            taginfo.extend(tags)

        [taginfo.insert(row, z) for z in reversed(tags)]

        self.dataChanged.emit(top, bottom)

    def permaHighlight(self, rows):
        rows = rows[::]
        hcolor = self.permaColor
        nolight = set(self._permah).difference(rows)
        self._permah = rows[::]
        rows.extend(nolight)
        taginfo = self.taginfo

        def set_color(row):
            if row < len(taginfo):
                if row in nolight:
                    taginfo[row].color = None
                else:
                    taginfo[row].color = hcolor

        [set_color(row) for row in rows]
        if rows:
            top = self.index(min(rows), 0)
            bottom = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(top, bottom)

    def setColors(self, tags):
        for f in self._colored:
            f.color = None
        for tag in tags:
            tag.color = self.permaColor
        index = self.taginfo.index

        def row_index(tag):
            try:
                return index(tag)
            except ValueError:
                return len(self.taginfo)

        rows = list(map(row_index, tags + self._colored))
        if rows:
            top = self.index(min(rows), 0)
            bottom = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(top, bottom)
        self._colored = tags

    def removeColumns(self, column, count, parent=QModelIndex()):
        self.beginRemoveColumns(QModelIndex(), column, column + count - 1)
        del (self.headerdata[column: column + count])
        self.endRemoveColumns()
        return True

    def removeFolders(self, folders, v=True):
        if v:
            f = [i for i, tag in enumerate(self.taginfo) if tag.dirpath
                 not in folders and not tag.library]
        else:
            f = [i for i, tag in enumerate(self.taginfo) if tag.dirpath
                 in folders and not tag.library]
        while f:
            try:
                self.removeRows(f[0])
                del (f[0])
                f = [z - 1 for z in f]
            except IndexError:
                break

    @pyqtSlot(int, result=bool)
    def removeRows(self, position, rows=1, index=QModelIndex()):
        """Please, only use this function to remove one row at a time. For some reason, it doesn't work
        too well on debian if more than one row is removed at a time."""
        self.beginRemoveRows(QModelIndex(), position,
                             position + rows - 1)
        del (self.taginfo[position])
        self.endRemoveRows()
        return True

    @contextmanager
    def reset_context(self):
        self.beginResetModel()
        try:
            yield None
        finally:
            self.endResetModel()

    def rowColors(self, rows=None, clear=False):
        """Changes the background of rows to green.

        If rows is None, then the background of all the rows in the table
        are returned to normal."""
        taginfo = self.taginfo
        if rows:
            if clear:
                for row in rows:
                    if hasattr(taginfo[row], "color"):
                        del (taginfo[row].color)
            else:
                for row in rows:
                    taginfo[row].color = HIGHLIGHTCOLOR
                for i, z in enumerate(taginfo):
                    if i not in rows and hasattr(taginfo[row], "color"):
                        del (taginfo[row].color)
        else:
            rows = []
            for i, tag in enumerate(self.taginfo):
                if hasattr(tag, 'color'):
                    del (tag.color)
                    rows.append(i)
        if rows:
            firstindex = self.index(min(rows), 0)
            lastindex = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(firstindex, lastindex)

    def rowCount(self, index=QModelIndex()):
        return len(self.taginfo)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole, dontwrite=False):
        """Sets the data of the currently edited cell as expected.
        Also writes tags and increases the undolevel."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        if index.isValid() and 0 <= index.row() < len(self.taginfo):
            column = index.column()
            tag = self.headerdata[column][1]
            currentfile = self.taginfo[index.row()]
            newvalue = str(value)
            realtag = currentfile.mapping.get(tag, tag)
            if realtag in FILETAGS and tag not in [FILENAME, EXTENSION, DIRNAME]:
                QApplication.restoreOverrideCursor()
                return False

            if tag not in FILETAGS:
                newvalue = [_f for _f in newvalue.split(SEPARATOR) if _f]
            if newvalue == currentfile.get(tag, '') and not dontwrite:
                QApplication.restoreOverrideCursor()
                return False
            if dontwrite:
                QApplication.restoreOverrideCursor()
                return {tag: newvalue}, index.row()
            try:
                ret = self.setRowData(index.row(), {tag: newvalue}, undo=True)
            except Exception:
                QApplication.restoreOverrideCursor()
                raise
            if not self.previewMode and currentfile.library:
                self.libfilesedited.emit([ret])
            self.undolevel += 1
            self.fileChanged.emit()
            QApplication.restoreOverrideCursor()
            return True
        return False

    def setHeaderData(self, section, orientation, value, role=Qt.ItemDataRole.EditRole):
        if (orientation == Qt.Orientation.Horizontal) and (role == Qt.ItemDataRole.DisplayRole):
            self.headerdata[section] = value

        self.headerdata = self.headerdata  # make sure columns are set

        self.headerDataChanged.emit(orientation, section, section)

    def setHeader(self, tags):
        with self.reset_context():
            self.headerdata = tags
            self.headerDataChanged.emit(
                Qt.Orientation.Horizontal, 0, len(self.headerdata))

    def setRowData(self, row, tags, undo=False, justrename=False, temp=False, audio=None):
        """A function to update one row.
        row is the row, tags is a dictionary of tags.

        If undo`is True, then an undo level is created for this file.
        If justrename is True, then (if tags contain a PATH or EXTENSION key)
        the file is just renamed i.e not tags are written.
        audio is the file to update instead of row's, for a file without a
        row (one the Filter hides).
        """
        if audio is None:
            audio = self.taginfo[row]

        temporary = temp
        ret = None
        oldpath = audio.dirpath

        if self.previewMode:
            if temporary:
                for field in tags:
                    if field not in audio._temp:
                        audio._temp[field] = audio.get(field, '')
            preview = audio.preview
            undo_val = dict([(tag, copy(audio[tag])) if tag in audio
                             else (tag, []) for tag in tags])
            audio.update(tags)
            if undo:
                if audio._temp:
                    undo_val.update(audio._temp)
                    audio._temp = {}
                self._addUndo(audio, undo_val)
            return
        else:
            artist = audio.get('artist', '')
            try:
                undo_val = write(audio, tags, self.saveModification, justrename)
            except PermissionError as e:
                raise e
            if undo and undo_val:
                self._addUndo(audio, undo_val)

            if DIRNAME in tags or DIRPATH in tags:
                self.changeFolder(oldpath, audio.dirpath)
                self.dirsmoved.emit([[oldpath, audio.dirpath]])
            if justrename and audio.library:
                audio.save(True)
            ret = (artist, tags)

        return ret

    def setTestData(self, rows, previews=None):
        """A method that allows you to change the visible data of
        the model without writing tags.

        rows is the rows that you want to change
        previews -> is the tags that are to be shown."""
        taginfo = self.taginfo
        if rows and (not previews):
            index = taginfo.index
            tags = rows
            previews = []
            rows = []
            for audio, preview in tags.items():
                rows.append(index(audio))
                previews.append(preview)
        if not rows:
            return
        if not self.previewMode:
            return
        unsetrows = rows[len(previews):]

        if unsetrows:
            self.unSetTestData(rows=unsetrows)
        for row, preview in zip(rows, previews):
            taginfo[row].preview.clear()
            taginfo[row].update(preview)
        firstindex = self.index(min(rows), 0)
        lastindex = self.index(max(rows), self.columnCount() - 1)
        self.dataChanged.emit(firstindex, lastindex)
        self.fileChanged.emit()

    def sibling(self, row, column, index=QModelIndex()):
        if row < (self.rowCount()) and row >= 0:
            return self.index(row, column)
        return QModelIndex()

    def sort(self, column, order=Qt.SortOrder.DescendingOrder):
        try:
            field = self.headerdata[column][1]
        except IndexError:
            if len(self.headerdata) >= 1:
                field = self.headerdata[0][1]
            else:
                return
        if order == Qt.SortOrder.DescendingOrder:
            self.sortByFields([field], reverse=True)
        else:
            self.sortByFields([field], reverse=False)

    def sortByFields(self, fields, files=None, rows=None, reverse=None):

        self.aboutToSort.emit()

        if reverse is None and fields == self.sortFields:
            reverse = not self.reverseSort
        elif reverse is None:
            reverse = False

        with self.reset_context():
            if files and rows:
                for field in fields:
                    files.sort(key=lambda a: natural_sort_key(a.get(field, '')), reverse=reverse)
                for index, row in enumerate(rows):
                    self.taginfo[row] = files[index]
            else:
                for field in fields:
                    self.taginfo.sort(key=lambda a: natural_sort_key(a.get(field, '')), reverse=reverse)

            self.reverseSort = reverse
            self.sortFields = fields

        self.sorted.emit()

    def supportedDropActions(self):
        return Qt.DropAction.CopyAction

    def undo(self):
        """Undos the last action.

        Basically, if a tag has a key which is = self.undolevel - 1,
        then the tag is updated with the dictionary in that key.

        setRowData does not modify the undoleve unless you explicitely tell
        it, but setData does modify the undolevel.

        It is recommended that you use consecutive indexes for self.undolevel."""
        if self.undolevel <= 0:
            self.undolevel = 0
            return
        level = self.undolevel - 1
        oldfiles = []
        newfiles = []
        rows = []
        edited = []
        if self.previewMode:
            undo = self._previewUndo
        else:
            undo = self._undo
        if level not in undo:
            return

        # The edit's files may have left the table since: hidden by the
        # Filter, loaded again by Refresh Selected (as new objects for the
        # same paths), deleted or unloaded. Those still loaded are restored,
        # hidden or not; the others are skipped.
        loaded = {audio.filepath: audio for audio in self.taginfo + self._filtered}
        row_of = {id(audio): row for row, audio in enumerate(self.taginfo)}

        for audio, undo_tags in undo[level].items():
            audio = loaded.get(audio.filepath)
            if audio is None:
                continue
            row = row_of.get(id(audio))
            if row is not None:
                rows.append(row)
            if self.previewMode:
                audio.update(undo_tags)
                for k, v in undo_tags.items():
                    if v == [] and k in audio.preview:
                        del (audio.preview[k])
            else:
                if audio.library:
                    oldfiles.append(deepcopy(audio.tags))
                edited.append(self.setRowData(row, undo_tags, False, audio=audio))

        del (undo[level])
        if rows:
            self.updateTable(rows)
            if edited:
                self.libfilesedited.emit(edited)
        if self.undolevel > 0:
            self.undolevel -= 1

    def removeFromUndo(self, files):
        """Forgets the undo steps of deleted files.

        Steps must stay numbered 0..n-1: undo() stops at a missing level, and
        a step whose files are all gone would undo nothing yet keep Undo on."""
        paths = {audio.filepath for audio in files}

        def compact(undo):
            steps = [{audio: tags for audio, tags in undo[level].items()
                      if audio.filepath not in paths}
                     for level in sorted(undo)]
            steps = [step for step in steps if step]
            undo.clear()
            for level, step in enumerate(steps):
                undo[level] = step
            return len(steps)

        if self.previewMode:
            self.undolevel = compact(self._previewUndo)
            self._savedundolevel = compact(self._undo)
        else:
            self.undolevel = compact(self._undo)

    def unSetTestData(self, rows=None):
        taginfo = self.taginfo
        if not rows:
            rows = [i for i, z in enumerate(taginfo) if z.preview]
            if not rows:
                return
        for row in rows:
            taginfo[row].preview = {}

        if rows:
            firstindex = self.index(min(rows), 0)
            lastindex = self.index(max(rows), self.columnCount() - 1)
            self.dataChanged.emit(firstindex, lastindex)

    def updateTable(self, rows):
        firstindex = self.index(min(rows), 0)
        lastindex = self.index(max(rows), self.columnCount() - 1)
        self.dataChanged.emit(firstindex, lastindex)


class TagDelegate(QStyledItemDelegate):
    # Cell images kept for gliding, about three screens of a large window.
    CACHED_CELLS = 1500

    def __init__(self, parent=None):
        QStyledItemDelegate.__init__(self, parent)
        self.gliding = False
        self._font = ''
        self._cells = OrderedDict()

    def startGliding(self, font):
        # The table font is read once here: QFont.key() on every cell is slow.
        self._font = font.key()
        self.gliding = True

    def paint(self, painter, option, index):
        if self.gliding:
            self._paintCached(painter, option, index)
        else:
            QStyledItemDelegate.paint(self, painter, option, index)

    def _paintCached(self, painter, option, index):
        """Copies a stored image of the cell.

        A fractionally scaled screen redraws the whole table on every scroll
        step, and laying out each cell's text again is too slow for that.
        """
        rect = option.rect
        device = painter.deviceTransform()
        scale = device.m11()
        key = (index.model().cellAppearance(index.row(), index.column()),
               rect.width(), rect.height(), scale, option.state.value,
               option.features.value, self._font, option.palette.cacheKey())
        image = self._cells.get(key)
        if image is None:
            image = QImage(math.ceil(rect.width() * scale), math.ceil(rect.height() * scale),
                           QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(scale)
            image.fill(Qt.GlobalColor.transparent)
            cell = QStyleOptionViewItem(option)
            cell.rect = QRect(0, 0, rect.width(), rect.height())
            target = QPainter(image)
            QStyledItemDelegate.paint(self, target, cell, index)
            target.end()
            self._cells[key] = image
            if len(self._cells) > self.CACHED_CELLS:
                self._cells.popitem(last=False)
        # Land on whole device pixels so the image is copied, not resampled.
        x = (round(rect.x() * scale + device.dx()) - device.dx()) / scale
        y = (round(rect.y() * scale + device.dy()) - device.dy()) / scale
        painter.drawImage(QPointF(x, y), image)

    def createEditor(self, parent, option, index):
        # logging.debug('Creating editor')
        editor = QLineEdit(parent)
        editor.returnPressed = False
        editor.writeError = False
        editor.setFrame(False)
        font = editor.font()
        font.setPointSize(index.model().fontSize)
        editor.setFont(font)

        # logging.debug('Closing editor.')
        return editor

    def eventFilter(self, editor, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if event.key() == Qt.Key.Key_Return:
                    shift_pressed = event.modifiers() == Qt.KeyboardModifier.ShiftModifier
                else:
                    shift_pressed = event.modifiers() == Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.KeypadModifier
                if shift_pressed:
                    editor.returnPressed = SHIFT_RETURN
                else:
                    editor.returnPressed = RETURN_ONLY
        return QStyledItemDelegate.eventFilter(self, editor, event)

    def setModelData(self, editor, model, index):
        try:
            model.setData(index, editor.text())
        except EnvironmentError as e:
            editor.writeError = e


class TableHeader(QHeaderView):
    """A headerview put here simply to enable the contextMenuEvent
    so that I can show the edit columns menu.

    Call it with tags in the usual form, to set the top header."""
    saveSelection = pyqtSignal(name='saveSelection')
    headerChanged = pyqtSignal([list, list], name='headerChanged')

    def __init__(self, orientation, parent=None):
        QHeaderView.__init__(self, orientation, parent)
        self.setVisible(True)
        self.setSectionsClickable(True)
        self.setHighlightSections(True)
        self.setSectionsMovable(True)
        self.setSortIndicatorShown(True)
        self.setSortIndicator(0, Qt.SortOrder.AscendingOrder)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        settings = menu.addAction(
            translate("Column Settings", "&Select Columns"))
        settings.triggered.connect(self.setTitles)

        menu.exec(event.globalPos())

    def mousePressEvent(self, event):
        if event.button == Qt.MouseButton.RightButton:
            self.contextMenuEvent(event)
            return
        QHeaderView.mousePressEvent(self, event)

    def setTitles(self):
        self.win = ColumnSettings(showok=True, table=self.parent())
        self.win.setModal(True)
        self.win.show()
        self.win.headerChanged.connect(self.headerChanged)


class RowImages(QObject):
    """Row images a gliding table copies instead of redrawing every cell.

    A fractionally scaled screen can't shift the last frame, so Qt redraws it all.
    """

    def __init__(self, viewport, header, offset):
        """header lays out the rows; offset() returns the sideways scroll."""
        QObject.__init__(self, viewport)
        self.viewport = viewport
        self.header = header
        self.offset = offset
        self.rendering = False
        self.live = False
        # Set for the full repaint that ends a glide, which changes nothing.
        self.settling = False
        self.images = OrderedDict()
        self.key = None
        # Hover highlights change without a signal, so start over on them.
        viewport.installEventFilter(self)

    def close(self):
        self.viewport.removeEventFilter(self)
        self.images.clear()
        self.setParent(None)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.HoverMove, QEvent.Type.HoverEnter,
                            QEvent.Type.HoverLeave, QEvent.Type.Leave):
            self.images.clear()
        return False

    def clear(self, *args):
        self.images.clear()

    def forget(self, region):
        """Drops the images of rows that region touches."""
        if not self.images:
            return
        header, width = self.header, self.viewport.width()
        for row in list(self.images):
            rect = QRect(0, header.sectionViewportPosition(row), width, header.sectionSize(row))
            if region.intersects(rect):
                del self.images[row]

    def paintNative(self, event, native):
        """Paints with Qt and forgets the rows it repaints, which changed."""
        native(event)
        if self.rendering:
            return
        if self.settling:
            self.settling = False
        else:
            self.forget(event.region())

    def _key(self):
        # What changes how rows look without a model or selection signal.
        viewport = self.viewport
        view = viewport.parentWidget()
        table = (view.showGrid(), view.gridStyle(), view.alternatingRowColors()) \
            if isinstance(view, QTableView) else None
        return (viewport.width(), viewport.devicePixelRatioF(), self.offset(),
                viewport.mapTo(viewport.window(), QPoint(0, 0)), viewport.palette().cacheKey(),
                viewport.font().key(), view.isActiveWindow(), view.hasFocus(), table)

    def sync(self):
        """Forgets every image if the view's look or place changed since."""
        key = self._key()
        if key != self.key:
            self.images.clear()
            self.key = key
        return self.viewport.isVisible()

    def missing(self, rows):
        return [row for row in rows if row not in self.images]

    def capture(self, rows):
        """Renders adjacent rows, in view with a pixel to spare, in one pass.

        Images share a grid laid over the whole list, so they tile at any offset.
        """
        viewport, header = self.viewport, self.header
        scale = viewport.devicePixelRatioF()
        width = viewport.width()
        start = header.sectionPosition(rows[0])
        end = header.sectionPosition(rows[-1]) + header.sectionSize(rows[-1])
        top = round(start * scale)
        if round(end * scale) <= top:
            return
        # Rows are opaque, so drawing one is a plain copy, not a blend.
        block = QImage(math.ceil(width * scale), round(end * scale) - top, QImage.Format.Format_RGB32)
        block.setDevicePixelRatio(scale)
        corner = viewport.mapTo(viewport.window(), QPoint(0, 0))
        # A pixel to spare on each side, except past the ends of the list.
        shown = header.sectionViewportPosition(rows[0])
        area = QRect(0, shown - 1, width, end - start + 2).intersected(viewport.rect())
        painter = QPainter(block)
        # render() puts the area's corner at the origin; shift the rows onto the grid.
        painter.translate((corner.x() * scale - round(corner.x() * scale)) / scale,
                          (start * scale - top) / scale - (shown - area.top()))
        self.rendering = True
        try:
            viewport.render(painter, QPoint(0, 0), QRegion(area))
        finally:
            self.rendering = False
            painter.end()
        # Drawn later in device pixels, one image pixel to one screen pixel.
        block.setDevicePixelRatio(1.0)
        for row in rows:
            position = header.sectionPosition(row)
            row_top = round(position * scale)
            row_height = round((position + header.sectionSize(row)) * scale) - row_top
            if row_height > 0:
                self.images[row] = block.copy(0, row_top - top, block.width(), row_height)

    def trim(self, keep):
        """Drops the oldest images beyond keep."""
        while len(self.images) > keep:
            self.images.popitem(last=False)

    def paint(self, event, native):
        """Draws event's region from row images, and the rest with native(event)."""
        if self.rendering or self._key() != self.key:
            native(event)
            return
        viewport, header, images = self.viewport, self.header, self.images
        region = event.region()
        # Scrolling repaints the whole view, so a partial repaint means a change.
        if not (QRegion(viewport.rect()) - region).isEmpty():
            self.forget(region)
        rest = QRegion(region)
        painter = QPainter(viewport)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        device = painter.deviceTransform()
        scale = viewport.devicePixelRatioF()
        # Whole device pixels only: a fractional transform makes Qt resample.
        origin_x, origin_y = round(device.dx()), round(device.dy())
        painter.setWorldTransform(QTransform(1 / scale, 0, 0, 1 / scale,
                                             (origin_x - device.dx()) / scale,
                                             (origin_y - device.dy()) / scale))
        list_top = round(device.dy() - header.offset() * scale) - origin_y
        height = viewport.height()
        visual = max(header.visualIndexAt(0), 0)
        count = header.count()
        while visual < count:
            row = header.logicalIndex(visual)
            visual += 1
            if header.isSectionHidden(row):
                continue
            top = header.sectionViewportPosition(row)
            if top >= height:
                break
            image = images.get(row)
            if image is None:
                continue
            images.move_to_end(row)
            painter.drawImage(QPoint(0, list_top + round(header.sectionPosition(row) * scale)), image)
            rest -= QRegion(0, top, viewport.width(), header.sectionSize(row))
        painter.end()
        if not rest.isEmpty():
            native(QPaintEvent(rest))


class VerticalHeader(QHeaderView):
    def __init__(self, orientation, parent=None):
        QHeaderView.__init__(self, orientation, parent)
        self.setDefaultSectionSize(self.minimumSectionSize() + 3)
        self.setMinimumSectionSize(1)
        self.rowImages = None

        self.sectionResized.connect(self._resize)

    def _resize(self, row, oldsize, newsize):
        self.setDefaultSectionSize(newsize)

    def paintEvent(self, event):
        if self.rowImages is None:
            QHeaderView.paintEvent(self, event)
        elif not self.rowImages.live:
            self.rowImages.paintNative(event, partial(QHeaderView.paintEvent, self))
        else:
            self.rowImages.paint(event, partial(QHeaderView.paintEvent, self))


class TagTable(QTableView):
    """I need a more descriptive name for this.

    This table is the table that handles all my tags for me.
    The main functions and properties are:

    rowTags(row) -> Returns the tags from a row.
    updateRow(row, tags) - > Updates a row with the tags specified
    selectedRows -> A list of currently selected rows
    remRows() -> Removes the selected rows.
    playcommand -> Command to run to play files.
    """
    dirschanged = pyqtSignal(list, name='dirschanged')
    tagselectionchanged = pyqtSignal(name='tagselectionchanged')
    filesloaded = pyqtSignal(bool, name='filesloaded')
    viewfilled = pyqtSignal(bool, name='viewfilled')
    filesselected = pyqtSignal(bool, name='filesselected')
    enableUndo = pyqtSignal(bool, name='enableUndo')
    playlistchanged = pyqtSignal(str, name='playlistchanged')
    deletedfromlib = pyqtSignal(list, name='deletedfromlib')
    libfilesedited = pyqtSignal(list, name='libfilesedited')
    previewModeChanged = pyqtSignal(bool, name='previewModeChanged')
    onetomany = pyqtSignal(dict, name='onetomany')
    setDataError = pyqtSignal(str, name='setDataError')
    dirsmoved = pyqtSignal(list, name='dirsmoved')
    itemSelectionChanged = pyqtSignal(name='itemSelectionChanged')

    def __init__(self, headerdata=None, parent=None):
        QTableView.__init__(self, parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.settingsdialog = ColumnSettings
        if not headerdata:
            headerdata = []
        header = TableHeader(Qt.Orientation.Horizontal, self)
        self.setSortingEnabled(True)
        self._savedSelection = False

        self.setVerticalHeader(VerticalHeader(Qt.Orientation.Vertical))
        self.setHorizontalHeader(header)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.showmsg = True
        self._currentcol = {}
        self._currentrow = {}
        self._currenttags = []
        self.dirs = []
        self._resize = False
        self._restore = False
        self._selectedRows = []
        self._selectedColumns = []
        self._select = True
        self._playlist = False
        self.filespec = ''
        self.contextMenu = None
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

        model = TagModel(headerdata)
        self.setModel(model)

        def emitundo(val):
            self.enableUndo.emit(val)
            self.selectionChanged()

        model.enableUndo.connect(emitundo)
        model.libfilesedited.connect(self.libfilesedited)
        self.undo = model.undo

        self.closeEditor = self._closeEditor
        delegate = TagDelegate(self)
        self.setItemDelegate(delegate)
        self._glideEnd = QTimer(self)
        self._glideEnd.setSingleShot(True)
        # Longer than the gap between wheel notches.
        self._glideEnd.setInterval(250)
        self._glideEnd.timeout.connect(self._endGlide)
        # Row images reused while a wheel glide moves the table, and kept a
        # little after it so the next wheel turn starts without a render.
        self._rowImages = []
        self._rowWatch = []
        self._rowImagesExpire = QTimer(self)
        self._rowImagesExpire.setSingleShot(True)
        self._rowImagesExpire.setInterval(5000)
        self._rowImagesExpire.timeout.connect(self._stopRowImages)
        # Dragging the scroll bar handle redraws as often as wheel scrolling.
        self.verticalScrollBar().sliderPressed.connect(lambda: self.setGliding(True))
        self.verticalScrollBar().sliderReleased.connect(lambda: self.setGliding(False))

        self.subFolders = False

        def sep():
            separator = QAction(self)
            separator.setSeparator(True)
            return separator

        self.emits = ['dirschanged', SELECTIONCHANGED, 'filesloaded',
                      'viewfilled', 'filesselected', 'enableUndo',
                      'playlistchanged', 'deletedfromlib', 'libfilesedited',
                      'previewModeChanged', 'onetomany']
        self.receives = [
            ('loadFiles', self.loadFiles),
            ('removeFolders', self.removeFolders),
            ('filter', self.applyFilter),
            ('setpreview', self.setTestData),
            ('loadtags', self.load_tags),
            ('highlight', self.highlight),
            ('enable_preview_mode', partial(self.previewMode, True)),
            ('disable_preview_mode', partial(self.previewMode, False)),
        ]

        self.gensettings = [
            ('Su&bfolders', True),
            ('Show &gridlines', True),
            ('Show tooltips in file-view:', True),
            ('Show &row numbers', True),
            ('Automatically resize columns to contents', False),
            ('&Preserve file modification times (if supported)', False),
            ('Program to &play files with:', _default_audio_player())
        ]

        status['selectedrows'] = lambda: self.selectedRows
        status['selectedfiles'] = lambda: self.selectedTags
        status['firstselection'] = self._firstSelection
        status['selectedcolumns'] = lambda: self.selectedColumns
        status['selectedtags'] = self._getSelectedTags
        status['alltags'] = lambda: self.model().taginfo
        status['allfiles'] = lambda: self.model().taginfo
        status['table'] = self

    @property
    def fontSize(self):
        return self.model().fontSize

    @fontSize.setter
    def fontSize(self, size):
        self.model().fontSize = size

    def increaseFont(self):
        self.fontSize += 1

    def decreaseFont(self):
        self.fontSize = max(self.fontSize - 1, 1)

    @property
    def autoresize(self):
        return self._resize

    @autoresize.setter
    def autoresize(self, value):
        self._resize = value
        if value:
            self.resizeColumnsToContents()
            self.model().modelReset.connect(self.resizeColumnsToContents)
        else:
            try:
                self.model().modelReset.disconnect(self.resizeColumnsToContents)
            except TypeError:
                logging.debug("Tried to disconnect un-connected Resize-Slot")

    def _getSelectedTags(self):
        columns = self.model().columns
        rows = self.currentRowSelection()
        audios = self.selectedTags

        def get_selected(f, row):
            selected = (columns[column] for column in rows[row])

            return ((field, f.get(field, '')) for field in selected)

        return list(map(dict, (get_selected(*z) for z in zip(audios, sorted(rows)))))

    def _firstSelection(self):
        if not self.selectedRows:
            raise IndexError

        get_index = self.model().index
        isselected = self.selectionModel().isSelected

        field_mapping = self.model().columns
        row = min(self.selectedRows)
        fields = [field_mapping[c] for c in range(self.columnCount())
                  if isselected(get_index(row, c))]

        audio = self.model().taginfo[row]

        return audio, dict((field, audio.get(field, '')) for field in fields)

    def applyGenSettings(self, d, startlevel=None):
        self.saveSelection()
        if not startlevel:
            self.subFolders = d['Su&bfolders']
            self.setShowGrid(d['Show &gridlines'])
            self.verticalHeader().setVisible(d['Show &row numbers'])
            self.autoresize = d['Automatically resize columns to contents']
            self.model().saveModification = d[
                '&Preserve file modification times (if supported)']
            try:
                self.playcommand = split_command(d['Program to &play files with:'])
            except ValueError:
                self.playcommand = d['Program to &play files with:'].split()
            self.model().showToolTip = d['Show tooltips in file-view:']

    def applyFilter(self, pattern=None, matchcase=True):
        self.saveSelection()
        self.clearSelection()
        self.model().applyFilter(pattern, matchcase)
        self.restoreSelection()

    def changeFolder(self, olddir, newdir, updatemodel=True):
        try:
            for i, d in enumerate(self.dirs[::]):
                if d == olddir:
                    self.dirs[i] = newdir
                elif d.startswith(olddir):
                    self.dirs[i] = newdir + d[len(olddir):]
        except IndexError:
            pass
        if updatemodel:
            self.model().changeFolder(olddir, newdir)

    def clearAll(self):
        msg = translate('Previews', 'Some files have uncommited previews. '
                                    'Changes will be lost once you unload them. <br />'
                                    'Do you still want to unload everything?<br />')
        if has_previews(parent=self, msg=msg):
            return
        with self.model().reset_context():
            self.model().taginfo = []
            self.model()._filtered = []
        self.model().undolevel = 0
        self.dirs = []
        self.dirschanged.emit([])
        self.filesloaded.emit(False)
        self.viewfilled.emit(False)

    def _closeEditor(self, editor, hint=QAbstractItemDelegate.EndEditHint.NoHint):
        if editor.writeError:
            model = self.model()
            currentfile = model.taginfo[self.currentIndex().row()]
            QTableView.closeEditor(self, editor, QAbstractItemDelegate.EndEditHint.NoHint)
            model.setDataError.emit(
                rename_error_msg(editor.writeError, currentfile.filepath))
            return

        if len(self.selectedRows) > 1:
            QTableView.closeEditor(self, editor, QAbstractItemDelegate.EndEditHint.NoHint)
        elif not editor.returnPressed:
            QTableView.closeEditor(self, editor, hint)
        else:
            index = self.currentIndex()
            newindex = None

            if editor.returnPressed == RETURN_ONLY:
                if index.row() < self.rowCount() - 1:
                    newindex = self.model().index(index.row() + 1,
                                                  index.column())
            elif editor.returnPressed == SHIFT_RETURN:
                if index.row() > 0:
                    newindex = self.model().index(index.row() - 1,
                                                  index.column())

            if newindex:
                QTableView.closeEditor(self, editor, QAbstractItemDelegate.EndEditHint.NoHint)
                self.setCurrentIndex(newindex)
                self.edit(newindex)
            else:
                QTableView.closeEditor(self, editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def removeTags(self):
        if self.model().previewMode:
            QMessageBox.information(self, 'puddletag',
                                    translate("Table", 'Disable Preview Mode first to enable tag deletion.'))
            return
        deltag = self.model().deleteTag

        def func():
            for row in self.selectedRows:
                try:
                    deltag(row)
                    yield None
                except (OSError, IOError) as e:
                    msg = translate('Table',
                                    "An error occurred while deleting the tag of {}: <b>{}</b>"
                                    ).format(e.filename, e.strerror)
                    yield msg, len(self.selectedRows)
                except NotImplementedError as e:
                    f = self.model().taginfo[row]
                    filename = f[PATH]
                    ext = f[EXTENSION]
                    rowlen = len(self.selectedRows)
                    yield translate("Table", "There was an error deleting the "
                                             "tag of {}: <b>Tag deletion isn't supported "
                                             "for {} files.</b>").format(filename, ext), rowlen

        def fin():
            self.selectionChanged()
            self.model().undolevel += 1

        f = progress(func, translate("Table", 'Deleting tag... '),
                     len(self.selectedRows), fin)
        f(self)

    def columnCount(self):
        return self.model().columnCount()

    def rowCount(self):
        return self.model().rowCount()

    def contextMenuEvent(self, event):
        if self.contextMenu:
            self.contextMenu.exec(event.globalPos())

    @property
    def isempty(self):
        if self.model().rowCount() <= 0:
            return True
        return False

    def unloadSelected(self):
        selected = self.selectedTags
        selectedRows = self.selectedRows
        curindex = self.currentIndex()
        last = max(selectedRows) - len(selectedRows) + 1, curindex.column()
        for row in sorted(selectedRows, reverse=True):
            self.model().removeRows(row)
        self.model().removeFromUndo(selected)
        index = self.model().index(*last)
        if index.isValid():
            self.setCurrentIndex(index)
        else:
            self.selectionChanged()
        self.filesloaded.emit(bool(self.model().taginfo))

    def trashSelected(self, delfiles=True, ifgone=False, showmsg=None):
        if showmsg is None:
            showmsg = True
            showmsg = confirmations.should_show('trash_files')

        if delfiles and showmsg:
            result = QMessageBox.question(self, "puddletag",
                                          translate("Table", "Are you sure you want to move the selected files to the trash?"))
        else:
            result = QMessageBox.StandardButton.Yes
        if result != QMessageBox.StandardButton.Yes:
            return
        selected = self.selectedTags
        selectedRows = self.selectedRows
        curindex = self.currentIndex()
        last = max(selectedRows) - len(selectedRows) + 1, curindex.column()
        libtags = []
        deleted = []

        def func():
            temprows = sorted(selectedRows[::])
            for ((i, row), audio) in zip(enumerate(selectedRows), selected):
                try:
                    filename = audio.filepath
                    send2trash(filename)
                    deleted.append(audio)
                    if audio.library:
                        audio.remove()
                        libtags.append(audio)
                    # Cross-thread call
                    QMetaObject.invokeMethod(self.model(), 'removeRows',
                                             Q_ARG(int, temprows[i]),
                                             )
                    temprows = [z - 1 for z in temprows]
                    yield None
                except (OSError, IOError) as detail:
                    msg = translate("Table", "I couldn't move <b>{}</b> to the trash ({})").format(
                        filename, detail.strerror or str(detail))
                    if row == temprows[-1]:
                        yield msg, 1
                    else:
                        yield msg, len(selectedRows)

        def fin():
            if deleted:
                self.model().removeFromUndo(deleted)
            index = self.model().index(*last)
            if libtags:
                self.deletedfromlib.emit(libtags)
            if index.isValid():
                self.setCurrentIndex(index)
            else:
                self.selectionChanged()
            self.filesloaded.emit(bool(self.model().taginfo))

        s = progress(func, translate("Table", 'Moving to the trash '), len(selectedRows), fin)
        if self.parentWidget():
            s(self.parentWidget())
        else:
            s(self)

    def dragEnterEvent(self, event):
        event.accept()
        event.acceptProposedAction()

    def dropEvent(self, event):
        mime = event.mimeData()
        if event.source() == self and \
                hasattr(mime, 'draggedRows') and mime.draggedRows:

            row = self.rowAt(event.position().toPoint().y())
            if row == -1:
                row = self.rowCount() - 1
            self.saveSelection()
            self.model().moveRows(mime.draggedRows, row)
            self.restoreSelection()
        else:
            filenames = [native_path(z.toLocalFile()) if WINDOWS else z.path() for z
                         in event.mimeData().urls()]

            dirs = []
            files = []

            for f in filenames:
                if not f:
                    continue
                if os.path.isdir(f):
                    dirs.append(f)
                else:
                    files.append(f)

            if not dirs and not files:
                return

            self.loadFiles(files, dirs, append=True)

    def dragMoveEvent(self, event):
        mime = event.mimeData()
        if event.source() == self:
            if hasattr(mime, 'draggedRows') and mime.draggedRows:
                event.accept()
            else:
                event.ignore()
            return

        if mime.hasUrls():
            event.accept()
        else:
            event.ignore()

    def mouseMoveEvent(self, event):

        if event.buttons() != Qt.MouseButton.LeftButton:
            return
        mimeData = QMimeData()
        plainText = ""
        tags = []
        if hasattr(self, "selectedRows"):
            selectedRows = self.selectedRows[::]
        else:
            return
        try:
            pnt = QPoint(*self.StartPosition)
        except AttributeError:
            return
        if (event.pos() - pnt).manhattanLength() < QApplication.startDragDistance():
            return
        filenames = [z.filepath for z in self.selectedTags]
        urls = list(map(QUrl.fromLocalFile, list(map(decode_fn, filenames))))
        mimeData = QMimeData()
        mimeData.setUrls(urls)
        if event.modifiers() == Qt.KeyboardModifier.MetaModifier:
            mimeData.draggedRows = self.selectedRows[::]
        else:
            mimeData.draggedRows = None

        drag = QDrag(self)
        drag.setMimeData(mimeData)
        drag.setHotSpot(event.pos() - self.rect().topLeft())
        dropaction = drag.exec()
        if dropaction == Qt.DropAction.MoveAction:
            if not os.path.exists(filenames[0]):
                self.trashSelected(False, False, False)

    def mousePressEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton:
            self.StartPosition = [event.pos().x(), event.pos().y()]
        QTableView.mousePressEvent(self, event)

    def fillTable(self, tags, append=False):
        """Clears the table and fills it with metadata in tags.

        tags are a list of audioinfo.Tag objects.
        If append is True then the tags are just appended.
        """
        self.selectedRows = []
        self.selectedColumns = []
        if append is None:
            self.model().reloadTags(tags)
        else:
            self.model().load(tags, append=append)

        QApplication.processEvents()
        if append or append is None:
            self.restoreSelection()
        else:
            self.selectCorner()

        if self.autoresize:
            self.resizeColumnsToContents()
        if self.model().taginfo:
            self.viewfilled.emit(True)
        else:
            self.viewfilled.emit(False)

    def highlight(self, rows):
        self.model().setColors(rows)

    def invertSelection(self):
        model = self.model()
        topLeft = model.index(0, 0)
        bottomRight = model.index(model.rowCount() - 1, model.columnCount() - 1)

        selection = QItemSelection(topLeft, bottomRight)
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.Toggle)

    def selectionCommand(self, index, event=None):
        # Qt moves the current cell on Ctrl+Shift+Home/End without selecting
        # (Ctrl alone means "move, don't select"); select as Shift alone does.
        if (event is not None and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Home, Qt.Key.Key_End)
                and event.modifiers() == Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return QItemSelectionModel.SelectionFlag.SelectCurrent
        return QTableView.selectionCommand(self, index, event)

    def keyPressEvent(self, event):
        event.accept()
        # You might think that this is redundant since a delete
        # action is defined in contextMenuEvent, but if this isn't
        # done then the delegate is entered.

        has_modifier = event.modifiers() in [Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier]
        if event.key() == Qt.Key.Key_Delete and self.selectedRows:
            self.trashSelected()
            return
        # This is so that an item isn't edited when the user's holding the shift or
        # control key.
        elif event.key() == Qt.Key.Key_Space and (has_modifier):
            trigger = self.editTriggers()
            self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            ret = QTableView.keyPressEvent(self, event)
            self.setEditTriggers(trigger)
            return ret
        return QTableView.keyPressEvent(self, event)

    def loadFiles(self, files=None, dirs=None, append=False, subfolders=None,
                  filepath=None, post_process=None):
        assert files or dirs, 'Either files or dirs (or both) must be specified.'

        if subfolders is None:
            subfolders = self.subFolders

        if not files:
            files = []
        if not dirs:
            dirs = []
        elif isinstance(dirs, str):
            dirs = [dirs]

        dirs = [native_path(encode_fn(d)) for d in dirs]
        files = [native_path(f) for f in files]

        files = not_in_dirs(files, dirs)
        if append:
            files = not_in_dirs(files, self.dirs)

        if subfolders:
            new_dirs = []
            for i, d in enumerate(dirs):
                if not [z for z in dirs if issubfolder(z, d, None)]:
                    new_dirs.append(d)

            dirs = new_dirs

        if append:
            self.saveSelection()
            if subfolders:
                # Remove all subfolders if the parent's already loaded.
                for d in self.dirs:
                    dirs = [z for z in dirs if z != d and not issubfolder(d, z, None)]
                toremove = set()
                for d in dirs:
                    toremove = toremove.union([z for z in self.dirs if issubfolder(d, z, None)])
                self.removeFolders(toremove, False)
            else:
                self.removeFolders([z for z in dirs if z in self.dirs], False)
            self.dirs.extend(dirs)
        else:
            self.dirs = dirs

        if not files and not dirs:
            return

        tags = []
        if len(dirs) == 1:
            reading_dir = translate('Defaults', "Reading Directory: {}").format(dirs[0])
        elif dirs:
            reading_dir = translate('Defaults', "Reading Directory: {} + others").format(dirs[0])
        else:
            reading_dir = translate('Defaults', "Reading Dir")

        cancel_event = threading.Event()

        def load_dir():
            if files:
                filenames = files
            else:
                filenames = []
            for fname in getfiles(dirs, subfolders):
                if cancel_event.is_set():
                    break
                filenames.append(fname)
                yield reading_dir

            if cancel_event.is_set():
                return

            if self.filespec and self.filespec.strip():
                filenames = fnmatch(self.filespec, filenames)

            num_files = len(filenames)
            yield num_files

            if num_files <= 1:
                for fname in filenames:
                    if cancel_event.is_set():
                        break
                    tag = gettag(fname)
                    if tag is not None:
                        tags.append(tag)
                    yield None
            else:
                max_workers = min(16, max(4, (os.cpu_count() or 2) * 2))
                window_size = max_workers * 2

                executor = ThreadPoolExecutor(max_workers=max_workers)
                item_iter = iter(enumerate(filenames))
                pending = {}
                loaded_tags = [None] * num_files

                def _read_tag(filename):
                    if cancel_event.is_set():
                        return None
                    return gettag(filename)

                try:
                    for _ in range(min(window_size, num_files)):
                        idx, fname = next(item_iter)
                        pending[executor.submit(_read_tag, fname)] = idx

                    while pending and not cancel_event.is_set():
                        done, _ = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
                        for fut in done:
                            idx = pending.pop(fut)
                            try:
                                tag = fut.result()
                                if tag is not None:
                                    loaded_tags[idx] = tag
                            except Exception:
                                logging.exception('Error loading file %s', filenames[idx])

                            if not cancel_event.is_set():
                                try:
                                    next_idx, next_fname = next(item_iter)
                                    pending[executor.submit(_read_tag, next_fname)] = next_idx
                                except StopIteration:
                                    pass

                            yield None
                finally:
                    for fut in pending:
                        fut.cancel()
                    executor.shutdown(wait=False, cancel_futures=True)
                    tags.extend([t for t in loaded_tags if t is not None])

        if post_process:
            s = progress(load_dir, translate("Defaults", 'Loading '), 20,
                         lambda: post_process(tags, append, filepath),
                         on_cancel=cancel_event.set)
        else:
            s = progress(load_dir, translate("Defaults", 'Loading '), 20,
                         lambda: self._loadFilesDone(tags, append, filepath),
                         on_cancel=cancel_event.set)
        s(self.parentWidget())

    def _loadFilesDone(self, tags, append, filepath):
        self.fillTable(tags, append)
        if not filepath:
            self.dirschanged.emit(self.dirs[::])
        else:
            self.playlistchanged.emit(filepath)
            self.dirschanged.emit([])
        self.filesloaded.emit(True)
        if self._restore:
            self.restoreSelection(self._restore)

        model = self.model()
        start_index = model.index(0, 0)
        end_index = model.index(model.rowCount() - 1, model.columnCount() - 1)
        model.dataChanged.emit(start_index, end_index)
        self.selectionChanged()

    def load_tags(self, tags):
        self.fillTable(tags, False)
        self.dirs = []
        self.dirschanged.emit(self.dirs[::])
        self.filesloaded.emit(True)
        sortcolumn = self.horizontalHeader().sortIndicatorSection()
        QTableView.sortByColumn(self, sortcolumn, Qt.SortOrder.AscendingOrder)

    def loadSettings(self):
        (tags, fontsize, rowsize, self.filespec) = loadsettings()
        self.setHeaderTags(tags)
        if fontsize:
            self.fontSize = fontsize
        if rowsize > -1:
            self.verticalHeader().setDefaultSectionSize(rowsize)

        cparser = PuddleConfig()
        preview_color = cparser.get('table', 'preview_color', [192, 255, 192], True)
        default = QPalette().color(QPalette.ColorRole.Mid).getRgb()[:-1]
        selection_color = cparser.get('table', 'selected_color', default, True)

        model = self.model()

        model.previewBackground = QColor.fromRgb(*preview_color)
        model.selectionBackground = QColor.fromRgb(*selection_color)

        sort_fields = cparser.get('table', 'sort_fields', [])
        reverse = cparser.get('table', 'sort_reverse', False, True)

        # print sort_fields, model.sortFields

        if sort_fields:
            model.sortByFields(sort_fields, reverse=reverse)
        else:
            h = self.horizontalHeader()
            model.sort(h.sortIndicatorSection(), h.sortIndicatorOrder())

    def moveDown(self, rows=None):
        if rows is None:
            rows = self.selectedRows[::]
        if not rows:
            return
        elif max(rows) >= self.rowCount() - 1:
            return

        taginfo = self.model().taginfo

        self.saveSelection()
        self._select = False

        for row in reversed(rows):
            if row >= self.rowCount() - 1:
                continue
            old = taginfo[row]
            new = taginfo[row + 1]
            taginfo[row + 1] = old
            taginfo[row] = new

        getindex = self.model().index
        self.model().dataChanged.emit(getindex(min(rows), 0), getindex(max(rows) + 1, self.columnCount() - 1))

        self.restoreSelection()
        self._select = True

    def moveUp(self, rows=None):
        if rows is None:
            rows = self.selectedRows[::]

        if not rows:
            return
        elif min(rows) <= 0:
            return

        taginfo = self.model().taginfo

        self.saveSelection()
        self._select = False

        for i, row in enumerate(rows):
            if row <= 0:
                continue
            old = taginfo[row]
            new = taginfo[row - 1]
            taginfo[row] = new
            taginfo[row - 1] = old

        getindex = self.model().index
        self.model().dataChanged.emit(getindex(min(rows) - 1, 0), getindex(max(rows), self.columnCount() - 1))

        self.restoreSelection()
        self._select = True

    @staticmethod
    def _writePlayQueue(files):
        from .constants import SAVEDIR
        os.makedirs(SAVEDIR, exist_ok=True)
        queue = path.join(SAVEDIR, 'play-queue.m3u')
        encoding = 'utf-8'
        if WINDOWS:
            # Players there read .m3u in the system's code page.
            try:
                ''.join(files).encode('mbcs', 'strict')
                encoding = 'mbcs'
            except UnicodeEncodeError:
                encoding = 'utf-8-sig'
        with open(queue, 'w', encoding=encoding) as fo:
            fo.write('#EXTM3U\n')
            fo.writelines(f + '\n' for f in files)
        return queue

    def _playWithDefault(self, files):
        """Open the files with the program Windows has set for them."""
        target = files[0] if len(files) == 1 else self._writePlayQueue(files)
        try:
            os.startfile(target)
        except OSError as detail:
            QMessageBox.critical(self, translate('Defaults', "Error"),
                                 translate('Table', "Windows couldn't open <b>{}</b>: {}"
                                           ).format(target, detail.strerror))

    def playFiles(self):
        """Play the selected files using the player specified in self.playcommand"""
        if not self.selectedRows: return
        if hasattr(self, "playcommand"):

            li = list(map(encode_fn, self.playcommand))
            files = [z.filepath for z in self.selectedTags]

            if WINDOWS and not li:
                self._playWithDefault(files)
                return

            # xdg-open takes exactly one target, so hand it a playlist.
            if len(files) > 1 and li and path.basename(li[0]) == 'xdg-open':
                files = [self._writePlayQueue(files)]
            li.extend(files)

            try:
                Popen(li)
            except (OSError) as detail:
                if detail.errno != 2:
                    QMessageBox.critical(self, translate('Defaults', "Error"),
                                         translate('Table',
                                                   "An error occurred while trying to play the selected files: "
                                                   "<b>{}</b><br />Does the music player you defined (<b>{}</b>) "
                                                   "exist?").format(detail.strerror, " ".join(self.playcommand)))
                else:
                    QMessageBox.critical(self, translate('Defaults', "Error"),
                                         translate('Table',
                                                   "It wasn't possible to play the selected files, because the music "
                                                   "player you defined (<b>{}</b>) does not exist."
                                                   ).format(" ".join(self.playcommand)))

    def previewMode(self, value):
        if not value:
            if has_previews(self.model().taginfo, self):
                return False
        self.model().previewMode = value
        return value

    def reloadSelected(self, files=None):
        self._restore = self.saveSelection()

        loaded_dirs = list(map(encode_fn, self.dirs))
        if files is None:
            files = self.model().taginfo

        taginfo = self.model().taginfo
        dirs = set([taginfo[i].dirpath for i in self.selectedRows])

        is_sub = lambda fn: [_f for _f in [issubfolder(z, fn) for z in dirs] if _f]

        sub_files = []
        for f in files:
            if f.dirpath in dirs or is_sub(f.dirpath):
                sub_files.append(f)

        msg = translate('Previews', 'There are unsaved changes pending. Do you want to discard and reload?')
        if has_previews(sub_files, self, msg):
            return

        kept_dirs = self.dirs[::]
        self.loadFiles(None, dirs, False, self.subFolders,
                       self._playlist,
                       lambda t, a, f: self.__processReload(t, a, f, sub_files, kept_dirs))

    def __processReload(self, tags, append, filepath, sub_files, kept_dirs):
        self.dirs = kept_dirs
        new_fns = set(z.filepath for z in tags)
        to_remove = set(z for z in sub_files
                        if z.filepath not in new_fns)
        with self.model().reset_context():
            self.model().taginfo = [z for z in self.model().taginfo if
                                    z not in to_remove]
            self.fillTable(tags, None)

        self.filesloaded.emit(True)
        if self._restore:
            self.restoreSelection(self._restore)

        self.selectionChanged()

    def reloadFiles(self, files=None):
        msg = translate('Previews', 'There are unsaved changes pending. Do you want to discard and reload?')
        if has_previews(self.model().taginfo, self, msg):
            return

        self._restore = self.saveSelection()
        dirs = list(map(encode_fn, self.dirs))
        files = [z.filepath for z in self.model().taginfo if z.dirpath
                 not in dirs]
        libfiles = [z for z in self.model().taginfo if '__library' in z]
        if self._playlist:
            self.loadFiles(files, dirs, False, self.subFolders)
        else:
            self.loadFiles(files, dirs, False, self.subFolders,
                           self._playlist)
        self.model().load(libfiles, append=True)

    def rowTags(self, row, stringtags=False):
        """Returns all the tags pertinent to the file at row."""
        if stringtags:
            return self.model().taginfo[row].stringtags()
        return self.model().taginfo[row]

    def selectCurrentColumn(self):
        if self.selectedIndexes():
            col = self.currentIndex().column()
            model = self.model()
            topLeft = model.index(0, col)
            bottomRight = model.index(model.rowCount() - 1, col)

            selection = QItemSelection(topLeft, bottomRight)
            self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.Select)

    def selectCorner(self):
        topLeft = self.model().index(0, 0)
        selection = QItemSelection(topLeft, topLeft)
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.Select)
        self.setCurrentIndex(topLeft)

    def setModel(self, model):
        QTableView.setModel(self, model)
        self.updateRow = model.setRowData
        model.modelReset.connect(self.selectionChanged)
        model.setDataError.connect(self.writeError)
        model.fileChanged.connect(self.selectionChanged)
        model.aboutToSort.connect(self.saveBeforeReset)
        model.sorted.connect(self.restoreSort)
        model.previewModeChanged.connect(self.previewModeChanged)
        model.dirsmoved.connect(self.dirsmoved)
        set_data = model.setData

        def modded_setData(index, value, role=Qt.ItemDataRole.EditRole):
            if len(self.selectedRows) == 1:
                return set_data(index, value, role)
            ret = set_data(index, value, role, True)

            if ret:
                self.onetomany.emit(ret[0])
            return False

        model.setData = modded_setData

    def currentRowSelection(self):
        """Returns a dictionary with the currently selected rows as keys.
        Each key contains a list with the selected columns of that row.

        {} is returned if nothing is selected."""
        x = {}
        for z in self.selectedIndexes():
            try:
                x[z.row()].append(z.column())
            except KeyError:
                x[z.row()] = [z.column()]
        return x

    def currentColumnSelection(self):
        x = {}
        for z in self.selectedIndexes():
            try:
                x[z.column()].append(z.row())
            except KeyError:
                x[z.column()] = [z.row()]
        return x

    @property
    def selectedTags(self):
        rowTags = self.rowTags
        return [rowTags(row) for row in self.selectedRows]

    @property
    def selectedRows(self):
        return self._selectedRows

    @selectedRows.setter
    def selectedRows(self, val):
        self._selectedRows = val

    @property
    def selectedColumns(self):
        return self._selectedColumns

    @selectedColumns.setter
    def selectedColumns(self, val):
        self._selectedColumns = val

    def selectionChanged(self, selected=None, deselected=None):
        """Pretty important. This updates self.selectedRows, which is used
        everywhere.

        I've set selected an deselected as None, because I sometimes
        want self.selectedRows updated without hassle."""
        t = time.time()
        if selected is not None and deselected is not None:
            QTableView.selectionChanged(self, selected, deselected)
        taginfo = self.model().taginfo
        model = self.model()

        selectedRows = set()
        selectedColumns = set()

        for z in self.selectedIndexes():
            selectedRows.add(z.row())
            selectedColumns.add(z.column())
        self.selectedRows = sorted(list(selectedRows))
        self.selectedColumns = sorted(list(selectedColumns))

        if self._select:
            self.itemSelectionChanged.emit()
            if self.selectedRows:
                self.filesselected.emit(True)
            else:
                self.filesselected.emit(False)
            model.highlight(self.selectedRows)
            self.tagselectionchanged.emit()

    def saveBeforeReset(self):
        self.setCursor(Qt.CursorShape.BusyCursor)
        self._savedSelection = self.saveSelection()

    def restoreSort(self):
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if self._savedSelection:
            self.restoreSelection(self._savedSelection)
            self._savedSelection = None
            return

    def saveSelection(self):
        taginfo = self.model().taginfo
        fields = [field for title, field in self.model().headerdata]
        filenames = defaultdict(lambda: set())
        selection = self.currentRowSelection()
        for row, columns in self.currentRowSelection().items():
            filenames[taginfo[row].filepath] = set(fields[c] for c in columns)
        self.__savedSelection = filenames
        return filenames

    def restoreReloadSelection(self, currentrow, currentcol, tags):
        if not tags:
            return

        def getGroups(rows):
            groups = []
            try:
                last = [rows[0]]
            except IndexError:
                return []
            for row in rows[1:]:
                if row - 1 == last[-1]:
                    last.append(row)
                else:
                    groups.append(last)
                    last = [row]
            groups.append(last)
            return groups

        modelindex = self.model().index
        filenames = [z.filepath for z in self.model().taginfo]
        getrow = lambda x: filenames.index(x.filepath)
        selection = QItemSelection()
        select = lambda top, low, col: selection.append(
            QItemSelectionRange(modelindex(top, col),
                                modelindex(low, col)))

        newindexes = {}
        while True:
            try:
                tag = tags[0]
            except IndexError:
                break
            try:
                newindexes[tag[0]] = getrow(tag[1])
            except ValueError:
                pass
            del (tags[0])

        groups = {}
        for col, rows in currentcol.items():
            groups[col] = getGroups(sorted([newindexes[row] for row in rows if row in newindexes]))

        for col, rows in groups.items():
            [select(min(row), max(row), col) for row in rows]
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.Select)

    def restoreSelection(self, data=None):
        if data is None:
            data = self.__savedSelection

        get_index = self.model().index
        selection = QItemSelection()

        def select_index(row, col):
            model_index = get_index(row, col)
            selection.select(model_index, model_index)

        columns = dict((field[1], i) for i, field in
                       enumerate(self.model().headerdata))

        for row, fn in enumerate(z.filepath for z in self.model().taginfo):
            selected_fields = data.get(fn)
            if not selected_fields:
                continue

            for field in selected_fields:
                column = columns.get(field)
                if column is not None:
                    select_index(row, column)

        self.selectionModel().clear()
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.SelectCurrent)
        self.model().highlight(self.selectedRows)

    def removeFolders(self, dirs, valid=True):
        if dirs:
            if self.subFolders and not valid:
                # Loaded subfolders aren't in self.dirs: find them in the rows.
                loaded = {tag.dirpath for tag in self.model().taginfo}
                dirs = set(dirs).union(z for z in loaded if any(issubfolder(d, z, None) for d in dirs))
            self.dirs = list(set(self.dirs).difference(dirs))
            self.model().removeFolders(dirs, valid)

    def setHeaderTags(self, tags, hidden=None):

        self.saveSelection()
        old_column_sizes = {val[0]: self.horizontalHeader().sectionSize(idx)
            for idx,val in enumerate(self.model().headerdata)
            if self.horizontalHeader().sectionSize(idx) > 0}

        self.model().setHeader(tags)

        hd = TableHeader(Qt.Orientation.Horizontal, self)
        self.setHorizontalHeader(hd)
        if not self.autoresize:
            for idx, val in enumerate(self.model().headerdata):
                if val[0] in old_column_sizes:
                    hd.resizeSection(idx, old_column_sizes[val[0]])
        if hidden is not None:
            for c in hidden:
                hd.hideSection(c)

        self.restoreSelection()

    def setHorizontalHeader(self, header):
        header.setModel(self.model())
        QTableView.setHorizontalHeader(self, header)
        header.headerChanged.connect(self.setHeaderTags)
        header.saveSelection.connect(self.saveSelection)

    def writeError(self, text):
        """Shows a tooltip when an error occors.

        Actually, a tooltip is never shown, because the table
        is updated as soon as it tries to show it. So a setDataError
        signal is emitted with the text that can be used to show
        text in the status bar or something."""
        singleerror(self.parentWidget(), text)
        self.setDataError.emit(text)

    def saveSettings(self):
        cparser = PuddleConfig()
        cparser.set('table', 'fontsize', self.fontSize)
        rowsize = self.verticalHeader().defaultSectionSize()
        cparser.set('table', 'rowsize', rowsize)
        cparser.set('table', 'sort_fields', self.model().sortFields)
        cparser.set('table', 'sort_reverse', self.model().reverseSort)

    def nextDir(self, dirpaths, previous=False):
        taginfo = self.model().taginfo
        row = self.currentIndex().row()
        column = self.currentIndex().column()
        d = taginfo[row].dirpath
        step = -1 if previous else 1
        for offset in range(1, len(taginfo)):
            new_dir = taginfo[(row + step * offset) % len(taginfo)].dirpath
            if d != new_dir:
                break
        else:
            return

        return dict((row, column) for row in dirpaths[new_dir])

    def selectPrevDir(self):
        return self.selectDir(True)

    def selectRow(self, row):
        selection = QItemSelection()
        get_index = self.model().index
        columns = self.selectedColumns
        for column in columns:
            index = get_index(row, column)
            selection.merge(QItemSelection(index, index),
                            QItemSelectionModel.SelectionFlag.Select)
        self.selectionModel().select(selection,
                                     QItemSelectionModel.SelectionFlag.ClearAndSelect)

        self.scrollTo(get_index(row, min(columns)), QAbstractItemView.ScrollHint.EnsureVisible)

    def selectDir(self, previous=False):
        model = self.model()
        modelindex = model.index
        selection = QItemSelection()
        merge = selection.merge
        taginfo = model.taginfo

        selected = defaultdict(lambda: [])
        selected_rows = set()

        for index in self.selectedIndexes():
            if index.row() not in selected_rows:
                selected[taginfo[index.row()].dirpath].append(index.column())
                selected_rows.add(index.row())

        dirpaths = defaultdict(lambda: set())

        dirs_sorted = []

        for row, f in enumerate(taginfo):
            dirpaths[f.dirpath].add(row)
            dirs_sorted.append(f.dirpath)

        to_select = {}

        for d, columns in selected.items():
            if len(columns) == len(dirpaths[d]) and len(selected) == 1:
                to_select = self.nextDir(dirpaths, previous)
                if to_select:
                    self.selectionModel().clearSelection()
                    self.setCurrentIndex(
                        modelindex(min(to_select), min(to_select.values())))
                else:
                    return
            else:
                for row in dirpaths[d]:
                    to_select[row] = columns[-1]

        for row, column in to_select.items():
            index = modelindex(row, column)
            merge(QItemSelection(index, index), QItemSelectionModel.SelectionFlag.Select)

        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.Select)

    def showProperties(self):
        f = self.selectedTags[0]
        win = Properties(f.info, self.parentWidget())
        win.show()

    def setPlayCommand(self, command):
        self.playcommand = command

    def setTestData(self, data):
        if hasattr(data, 'items'):
            self.model().setTestData(data)
        else:
            self.model().setTestData(self.selectedRows, data)

    def sortByColumn(self, column, order):
        """Guess"""
        QTableView.sortByColumn(self, column, order)
        self.restoreSelection()

    def setGliding(self, gliding):
        """Called as a wheel glide or a scroll bar drag starts and stops."""
        if gliding:
            self._glideEnd.stop()
            # At whole-number scales Qt shifts the old frame, so nothing needs caching.
            if not self.viewport().devicePixelRatioF().is_integer():
                self.itemDelegate().startGliding(self.font())
                self._rowImagesExpire.stop()
                if not self._rowImages:
                    self._startRowImages()
                for images in self._rowImages:
                    images.live = True
                    images.settling = False
                self._captureRows()
        else:
            self._glideEnd.start()

    def _endGlide(self):
        if self.verticalScrollBar().isSliderDown():
            # A wheel glide ended under a drag; the release ends this instead.
            return
        if self.itemDelegate().gliding:
            self.itemDelegate().gliding = False
            # Back to Qt's exact drawing; the images wait for the next wheel turn.
            for images in self._rowImages:
                images.live = False
                images.settling = True
                images.viewport.update()
            self._rowImagesExpire.start()

    def _startRowImages(self):
        self._rowImages = [RowImages(self.viewport(), self.verticalHeader(),
                                     self.horizontalScrollBar().value)]
        header = self.verticalHeader()
        if isinstance(header, VerticalHeader) and header.isVisible():
            header.rowImages = RowImages(header.viewport(), header, lambda: 0)
            self._rowImages.append(header.rowImages)
        # Anything that changes how a row looks makes the stored images stale.
        model, selection, columns = self.model(), self.selectionModel(), self.horizontalHeader()
        for signal in (model.dataChanged, model.layoutChanged, model.modelReset,
                       model.rowsInserted, model.rowsRemoved, model.rowsMoved,
                       model.columnsInserted, model.columnsRemoved, model.headerDataChanged,
                       model.fileChanged, model.sorted, model.previewModeChanged,
                       model.enableUndo, model.dirsmoved,
                       selection.selectionChanged, selection.currentChanged,
                       columns.sectionResized, columns.sectionMoved,
                       self.verticalHeader().sectionResized):
            self._rowWatch.append((signal, signal.connect(self._dropRowImages)))

    def _stopRowImages(self):
        self._rowImagesExpire.stop()
        for signal, connection in self._rowWatch:
            try:
                signal.disconnect(connection)
            except TypeError:
                pass
        self._rowWatch = []
        for images in self._rowImages:
            images.close()
        self._rowImages = []
        header = self.verticalHeader()
        if isinstance(header, VerticalHeader):
            header.rowImages = None
            header.viewport().update()

    def _dropRowImages(self, *args):
        for images in self._rowImages:
            images.clear()

    # Rows stored beyond each edge, so a row is ready before it scrolls in.
    ROWS_AHEAD = 3

    def _captureRows(self):
        """Stores images of the rows in view and a few beyond each edge."""
        helpers = [images for images in self._rowImages if images.sync()]
        if not helpers:
            return
        header = self.verticalHeader()
        height = self.viewport().height()
        first = header.visualIndexAt(0)
        if first < 0:
            return
        last = header.visualIndexAt(height - 1)
        if last < 0:
            last = header.count() - 1
        rows = [header.logicalIndex(v) for v in
                range(max(first - self.ROWS_AHEAD, 0), min(last + self.ROWS_AHEAD, header.count() - 1) + 1)]
        rows = [row for row in rows if not header.isSectionHidden(row)]
        wanted = set(row for images in helpers for row in images.missing(rows))
        # Rows past an edge are rendered by shifting the list for a moment;
        # nothing reaches the screen meanwhile.
        runs, run = [], []
        for row in rows:
            if row in wanted:
                end = header.sectionPosition(row) + header.sectionSize(row)
                if run and end - header.sectionPosition(run[0]) + 2 > height:
                    runs.append(run)
                    run = []
                if header.sectionSize(row) + 2 <= height:
                    run.append(row)
            elif run:
                runs.append(run)
                run = []
        if run:
            runs.append(run)
        if runs:
            offset = header.offset()
            try:
                for run in runs:
                    start = header.sectionPosition(run[0])
                    end = header.sectionPosition(run[-1]) + header.sectionSize(run[-1])
                    shown = header.offset()
                    if start - shown < 1:
                        shown = start - 1
                    elif end - shown > height - 1:
                        shown = end + 1 - height
                    # Past either end of the list Qt draws nothing at all.
                    shown = max(0, min(shown, header.length() - height))
                    if start < shown or end > shown + height:
                        continue
                    if shown != header.offset():
                        header.setOffset(shown)
                    for images in helpers:
                        images.capture(run)
            finally:
                if header.offset() != offset:
                    header.setOffset(offset)
        for images in helpers:
            images.trim(2 * len(rows) + 8)

    def scrollContentsBy(self, dx, dy):
        QTableView.scrollContentsBy(self, dx, dy)
        if self._rowImages and self._rowImages[0].live and dy:
            self._captureRows()

    def paintEvent(self, event):
        if not self._rowImages:
            QTableView.paintEvent(self, event)
        elif self._rowImages[0].live:
            self._rowImages[0].paint(event, partial(QTableView.paintEvent, self))
        else:
            self._rowImages[0].paintNative(event, partial(QTableView.paintEvent, self))

    def wheelEvent(self, e):
        h = self.horizontalScrollBar()
        if not self.verticalScrollBar().isVisible() and h.isVisible():
            numsteps = e.angleDelta().y() // 5
            h.setValue(h.value() - numsteps)
            e.accept()
        else:
            QTableView.wheelEvent(self, e)
