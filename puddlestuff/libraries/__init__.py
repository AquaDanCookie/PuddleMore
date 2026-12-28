from fnmatch import fnmatch
from os import listdir
from os.path import dirname

from ..platforms import WINDOWS

dirpath = dirname(__file__)
__all__ = [f[:-3] for f in listdir(dirpath) if fnmatch(f, '*.py') and
           f != '__init__.py']
if WINDOWS:
    # Neither Quod Libet's nor Rhythmbox's library exists there.
    __all__ = []
