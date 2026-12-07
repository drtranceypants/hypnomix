"""Where numba keeps librosa's compiled code, and one writer at a time.

librosa compiles some of its maths the first time it runs (15 s or more); numba keeps the result on disk so
later commands load it. Two things went wrong with that, and a scan hit both:

* The folder was shared by every HypnoMix and every numba/numpy that ever ran, so one upgrade could leave code
  built by another version to be loaded. It now has the versions of Python, numba, llvmlite and numpy in its
  name: an upgrade starts a clean folder.
* A scan runs several commands at once. A gufunc (librosa's pitch tracking) is cached in two files that belong
  together; two commands compiling it at once each wrote both, the files of one could end up beside the files of the
  other, and every later command that loaded them crashed (exit 139, a segfault in `_pi_wrapper`), until the
  folder was replaced. This was reproduced with three parallel tunings, and with a full scan. A command now keeps
  what it compiled in memory and writes it all at once when it ends, under a lock, and never over an entry another
  command wrote first.

`setup()` runs when `hypnomix` is imported, before numba is: it sets NUMBA_CACHE_DIR (unless you set it yourself)
and changes numba's cache writer as numba loads it.
"""
import atexit
import contextlib
import importlib.abc
import importlib.machinery
import os
import sys
import threading
from pathlib import Path

PARTS = ("numba", "llvmlite", "numpy")


def _version(name):
    try:
        from importlib import metadata
        return metadata.version(name)
    except Exception:
        return "none"


def tag():
    """Folder name for this combination of Python and libraries, e.g. py311-nb0.68.1-ll0.47.0-np2.4.6."""
    short = {"numba": "nb", "llvmlite": "ll", "numpy": "np"}
    return "-".join([f"py{sys.version_info[0]}{sys.version_info[1]}"] + [f"{short[p]}{_version(p)}" for p in PARTS])


def root():
    """<HypnoMix home>/numba, which holds one folder per tag."""
    return Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser() / "numba"


def cache_dir():
    return root() / tag()


def setup():
    """Set NUMBA_CACHE_DIR to this version's folder unless it is already set (your setting wins), and install the
    save lock. Never raises: a failure here must not stop HypnoMix from starting."""
    try:
        if not os.environ.get("NUMBA_CACHE_DIR"):
            os.environ["NUMBA_CACHE_DIR"] = str(cache_dir())
        _install_lock_hook()
    except Exception:
        pass


@contextlib.contextmanager
def file_lock(path):
    """An exclusive lock on `path` (created when missing) shared by every process; never fails the caller: when the
    folder cannot hold a lock file the work goes ahead without it, as numba did before."""
    fh = None
    try:
        fh = open(path, "a+b")
        try:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX)
        except ImportError:                       # Windows
            import errno
            import msvcrt
            fh.seek(0)
            for attempt in range(3):
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError as e:
                    if e.errno == errno.EDEADLK and attempt < 2:
                        continue
                    raise
    except OSError:
        if fh is not None:
            fh.close()
        fh = None
    try:
        yield
    finally:
        if fh is not None:
            fh.close()                            # closing the file releases the lock


def lock_saves(caching):
    """Change when and how numba's IndexDataCacheFile.save writes, so that processes running together cannot
    leave a mixed cache behind. `caching` is the module numba.core.caching.

    A gufunc is cached in two files that belong together (the wrapper and the function it calls). Two commands
    compiling it at once each wrote both, and the files of one command could end up beside the files of the other;
    the next command to load them crashed. So a command now keeps what it compiled in memory and writes it all
    at once when it ends, under a lock, and an entry another command has already written is left as it is."""
    cls = getattr(caching, "IndexDataCacheFile", None)
    if cls is None or getattr(cls.save, "_hypnomix_locked", False):
        return
    original = cls.save
    pending = []
    guard = threading.Lock()
    armed = []

    def flush():
        with guard:
            todo, pending[:] = list(pending), []
        by_folder = {}
        for cache_file, key, data in todo:
            by_folder.setdefault(cache_file._cache_path, []).append((cache_file, key, data))
        for folder, items in by_folder.items():
            try:
                with file_lock(os.path.join(folder, ".hypnomix-save.lock")):
                    for cache_file, key, data in items:
                        try:
                            if key in cache_file._load_index():
                                continue                      # written by another command first: keep it
                            original(cache_file, key, data)
                        except Exception:
                            pass
            except Exception:
                pass

    def save(self, *args, **kwargs):
        if len(args) != 2 or kwargs:                  # another numba with a different save(): leave it as it is
            return original(self, *args, **kwargs)
        key, data = args
        with guard:
            pending.append((self, key, data))
            if not armed:
                armed.append(True)
                atexit.register(flush)

    save._hypnomix_locked = True
    save._hypnomix_flush = flush
    cls.save = save


class _Hook(importlib.abc.MetaPathFinder):
    """Runs lock_saves() once numba.core.caching has been imported, by whoever imports numba."""
    name = "numba.core.caching"

    def find_spec(self, fullname, path, target=None):
        if fullname != self.name:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        loader = getattr(spec, "loader", None)
        if loader is None or not hasattr(loader, "exec_module"):
            return None
        inner = loader.exec_module

        def exec_module(module):
            inner(module)
            try:
                lock_saves(module)
            except Exception:
                pass

        loader.exec_module = exec_module
        return spec


def _install_lock_hook():
    if "numba.core.caching" in sys.modules:
        lock_saves(sys.modules["numba.core.caching"])
    elif not any(isinstance(f, _Hook) for f in sys.meta_path):
        sys.meta_path.insert(0, _Hook())
