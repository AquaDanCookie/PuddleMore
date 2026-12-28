#!/usr/bin/env python3
"""PuddleMore entry point.

Runs the puddletag PyQt6 interface with PuddleMore's extra format support.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

if '--self-test' in sys.argv[1:]:
    # The settings folder is fixed as soon as the modules below load.
    from puddlestuff import selftest
    selftest.isolate()

import puddlestuff.resource  # noqa: F401,E402
import puddlestuff.constants  # noqa: F401,E402
from puddlestuff.platforms import WINDOWS, attach_console, log_to_file  # noqa: E402


def show_error(kind, error, trace):
    """Report an unhandled error instead of letting Qt end the program."""
    import traceback
    from PyQt6.QtCore import QThread
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from puddlestuff.constants import LOG_FILENAME

    traceback.print_exception(kind, error, trace)
    app = QApplication.instance()
    if app is not None and QThread.currentThread() == app.thread():
        QMessageBox.critical(
            None, 'PuddleMore',
            'Something went wrong: %s\n\nThe details are in %s' % (error, LOG_FILENAME))


def create_window():
    from PyQt6.QtWidgets import QApplication

    from puddlestuff.constants import CONFIGDIR, LOG_FILENAME, SAVEDIR
    for directory in (CONFIGDIR, SAVEDIR):
        os.makedirs(directory, exist_ok=True)
    if WINDOWS:
        log_to_file(LOG_FILENAME)
        sys.excepthook = show_error
        # A folder can't be renamed while it is a program's current one.
        os.chdir(os.path.expanduser('~'))

    app = QApplication(sys.argv)
    app.setOrganizationName("Puddle Inc.")
    app.setApplicationName("PuddleMore")
    app.setDesktopFileName("PuddleMore")
    from PyQt6.QtGui import QIcon
    icon_path = os.path.join(HERE, "PuddleMore.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    try:
        from puddlestuff import theme
        theme.apply_theme(app)
        if WINDOWS:
            theme.follow_system(app)
    except Exception:
        pass

    from puddlestuff import smoothscroll
    smoothscroll.install(app)

    from puddlestuff.puddletag import MainWin

    win = MainWin()
    if os.path.exists(icon_path):
        win.setWindowIcon(QIcon(icon_path))
    win.setVisible(True)
    app.processEvents()
    return app, win


def main():
    args = sys.argv[1:]
    if WINDOWS and {'-v', '--version', '-h', '--help', '--self-test'} & set(args):
        attach_console()
    if '-v' in args or '--version' in args:
        from puddlestuff import version_string, changeset
        print('PuddleMore Version: %s%s' % (
            version_string,
            ', Changeset: %s' % changeset if changeset else ''))
        return
    if '-h' in args or '--help' in args:
        print('Usage: PuddleMore [options] [files or folders]\n'
              '  -v, --version   show version\n'
              '  -h, --help      show this help\n'
              '  --self-test     check tagging and renaming on temporary files')
        return
    if '--self-test' in args:
        sys.exit(selftest.main(create_window, args[args.index('--self-test') + 1:]))

    # create_window changes the current folder on Windows.
    paths = [os.path.abspath(path) for path in args if os.path.exists(path)]
    app, win = create_window()

    from puddlestuff.puddlesettings import load_gen_settings
    if paths:
        win.openFiles(paths, False)
    elif load_gen_settings([("&Load last folder at startup", False)])[0][1]:
        if win._lastdir and os.path.exists(win._lastdir[0]):
            win.openDir(win._lastdir[0], False)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
