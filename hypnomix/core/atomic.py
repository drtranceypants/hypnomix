"""Files that are never left half written, and the one place caches live.

A scan folder holds the person's decisions: a crash in the middle of a plain `write_text` leaves a cut-off
decisions.json, and the song then disappears from the app. These helpers write the new text to a temporary file
in the same folder, flush it to disk, and only then swap it in (`os.replace` is all-or-nothing). The version that
was there before is kept next to it as "<name>.bak".

    replace(src, dst)               os.replace that tries again for a moment on Windows when another program holds dst open
    write_json(path, data)          decisions.json, findings.json, scan.json
    write_text(path, text)          any other small file
    append_text(path, text)         a log (fix-log.md): the old text plus the new, swapped in whole
    load_json(path, default)        reads it; if the file is cut off, falls back to the .bak with a warning
    decisions_lock(folder)          one writer of a scan folder's decisions.json at a time, across programs
                                    (every read-then-write of that file happens inside it; it can be nested)
    file_lock(path, timeout)        the same for any other small file, with a time-out instead of waiting for ever

    cache_root()                    where caches live: <HypnoMix home>/cache (HYPNOMIX_HOME decides the home)
"""
import contextlib
import errno
import json
import os
import re
import shutil
import stat
import sys
import threading
import time
from pathlib import Path

BAK = ".bak"
RETRIES = 9                 # Windows only: about two and a half seconds in all (0.01 s, doubling). A virus scanner
                            # (Windows Defender) reading a file that was just written often holds it for longer than
                            # the third of a second this used to wait, and the save then failed for no real reason.
_BUSY = (5, 32, 33, 1224)   # Windows error numbers for "another program has it": access denied, sharing violation,
                            # lock violation, and "a mapped section is open" (which is not a PermissionError in Python)


def _windows():
    return sys.platform == "win32"


def replace(src, dst):
    """`os.replace`, and on Windows a few quick tries again when the target is held open for a moment by another program (a
    reader, a virus scanner, a search indexer). Still refused after that: PermissionError whose text says what to do."""
    delay = 0.01
    for n in range(RETRIES):
        try:
            os.replace(src, dst)
            return
        except OSError as e:
            if not _windows() or not (isinstance(e, PermissionError) or getattr(e, "winerror", None) in _BUSY):
                raise
            if n == RETRIES - 1:
                raise PermissionError(errno.EACCES, "it is open in another program; close it and try again", str(dst)) from e
            time.sleep(delay)
            delay *= 2


def _tmp(p):
    return p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def _sync_dir(folder):
    try:                                    # make the rename itself survive a power cut (POSIX; ignored elsewhere)
        fd = os.open(str(folder), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _drop(p):
    try:                                    # no exists() first: that follows a link, and a link to nothing would stay
        os.unlink(p)
    except OSError:
        pass


def clear(p):
    """Make sure nothing is called `p` before a temporary file is made there with an exclusive open ("x"): a leftover
    of a run that crashed, or a link someone put in the folder. The link itself goes, never what it points to, and the
    exclusive open that follows cannot write through one (if the name could not be cleared, that open says why)."""
    _drop(p)


_OURS = re.compile(r"\..+\.\d+\.\d+\.tmp")       # what _tmp() makes: .name.process.thread.tmp
DAY = 86400.0


def settled(p, age=DAY):
    """Has nothing changed about this file for longer than `age`? Both clocks: a copy keeps the old time of its source."""
    st = os.lstat(p)
    return time.time() - max(st.st_mtime, st.st_ctime) > age


def tidy(folder, age=DAY):
    """Remove the temporary files write_text left in this folder when the program was killed in the middle of a write:
    only names of its own pattern, only plain files, only when they are older than a day. -> how many."""
    n = 0
    try:
        names = [x for x in os.listdir(folder) if _OURS.fullmatch(x)]
    except OSError:
        return 0
    for x in names:
        p = Path(folder) / x
        try:
            if stat.S_ISREG(os.lstat(p).st_mode) and settled(p, age):
                os.unlink(p)
                n += 1
        except OSError:
            pass
    return n


def keep_damaged(path):
    """Before a settings file is written anew: when the one on disk is damaged (it read as "no settings"), a copy of it
    is kept as "<name>.corrupt", so what was in it can still be looked up."""
    p = Path(path)
    try:
        if not p.stat().st_size or isinstance(json.loads(p.read_text(encoding="utf-8-sig")), dict):
            return
    except OSError:
        return
    except (ValueError, RecursionError):
        pass
    try:
        shutil.copy(p, p.with_name(p.name + ".corrupt"))
    except OSError:
        pass


def _parses(p):
    try:
        json.loads(Path(p).read_text(encoding="utf-8-sig"))
        return True
    except (OSError, ValueError, RecursionError):
        return False


def write_text(path, text, backup=True, only_if_json=False):
    """Write `text` to `path` whole or not at all. The file that was there is kept as "<name>.bak" (when
    `only_if_json`, only if it still parses as JSON, so a cut-off file never replaces a good backup)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp(p)
    try:
        clear(tmp)
        with open(tmp, "x", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if backup and p.is_file() and p.stat().st_size and (not only_if_json or _parses(p)):
            bak = p.with_name(p.name + BAK)
            btmp = _tmp(bak)
            try:
                clear(btmp)
                with open(p, "rb") as r, open(btmp, "xb") as w:
                    shutil.copyfileobj(r, w)
                replace(btmp, bak)
            finally:
                _drop(btmp)
        replace(tmp, p)
        _sync_dir(p.parent)
    finally:
        _drop(tmp)
    return p


def write_json(path, data, indent=1, **kw):
    """`json.dumps` into `write_text`, keeping the last good version as "<name>.bak"."""
    return write_text(path, json.dumps(data, indent=indent, **kw), only_if_json=True)


def append_text(path, text):
    """Add `text` to the end of a log: the old text plus the new is swapped in whole (nothing is cut off)."""
    p = Path(path)
    old = p.read_text(encoding="utf-8") if p.is_file() else ""
    return write_text(p, old + text, backup=False)


def load_json(path, default=None, warn=True):
    """The parsed file; `default` if there is none. A file that cannot be read (cut off by a crash) falls back to
    its "<name>.bak" with a warning on stderr; with no usable backup the bad file is kept as "<name>.corrupt",
    a warning says so, and `default` is returned so the tool can still run.

    Read as "utf-8-sig": a file saved by hand in Notepad or written by Windows PowerShell starts with a byte-order
    mark, which plain UTF-8 JSON reading refuses, and a good file was then treated as a broken one."""
    p = Path(path)
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as e:
        why = f"{p.name} could not be read ({e.__class__.__name__})"
    bak = p.with_name(p.name + BAK)
    try:
        d = json.loads(bak.read_text(encoding="utf-8-sig"))
        if warn:
            print(f"warning: {why}; using the previous copy {bak.name}", file=sys.stderr)
        return d
    except (OSError, ValueError, RecursionError):
        pass
    try:
        shutil.copyfile(p, p.with_name(p.name + ".corrupt"))
    except OSError:
        pass
    if warn:
        print(f"warning: {why} and there is no usable backup; the broken file is kept as {p.name}.corrupt",
              file=sys.stderr)
    return default


_DEC_GUARD = threading.Lock()
_DEC_LOCKS = {}             # folder -> (RLock, [depth]): a thread that holds the lock may take it again


@contextlib.contextmanager
def decisions_lock(sd, name="decisions.json.lock"):
    """One writer of a scan folder's decisions.json at a time: the app's threads, `hypnomix fix --decide` in another
    program, an agent beside the review page. Every read-then-write of that file (and the whole-file writes of a
    re-scan or a restore) happens inside it. It can be taken again by the thread that holds it (the app's record
    functions call each other). If the folder cannot hold the lock file, the threads of this program are still kept
    in line and the write itself says what is wrong with the folder. `name`: the lock file of a folder that holds
    something else (remix_desk.py)."""
    folder = Path(sd)
    key = str(folder.resolve())             # one lock for every spelling of the folder (a link, a relative path)
    with _DEC_GUARD:
        lock, depth = _DEC_LOCKS.setdefault(key, (threading.RLock(), [0]))
    with lock:
        if depth[0]:
            depth[0] += 1
            try:
                yield
            finally:
                depth[0] -= 1
            return
        fh = None
        try:
            fh = open(folder / name, "a+", encoding="utf-8")
            try:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX)
            except ImportError:                       # Windows
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        except OSError:
            if fh is not None:
                fh.close()
            fh = None
        depth[0] = 1
        try:
            yield
        finally:
            depth[0] = 0
            if fh is not None:
                fh.close()                            # closing the file releases the lock


_FILE_LOCKS = {}            # lock file -> (RLock, [depth])


def _try_lock(fh):
    """Take the operating system's lock on an open file without waiting: True, or False when another program holds it.
    Any other error (a disk that knows no locks) is raised."""
    try:
        import fcntl
    except ImportError:                               # Windows
        import msvcrt
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)):
                return False
            raise
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            return False
        raise


@contextlib.contextmanager
def file_lock(path, timeout=5.0):
    """One writer at a time, across threads and programs (the app, the command line, `hypnomix mcp`). `path` is the lock
    file itself: it stays empty and is never deleted. The operating system holds the lock, so a program that dies lets go
    of it. The thread that holds it may take it again. Not free within `timeout` seconds: TimeoutError (an OSError).
    On a disk that knows no locks the threads of this program are still kept in line."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    key = str(p.parent.resolve() / p.name)
    with _DEC_GUARD:
        lock, depth = _FILE_LOCKS.setdefault(key, (threading.RLock(), [0]))
    busy = f"{p.parent} is being written by another program; try again in a moment"
    end = time.monotonic() + timeout
    if not lock.acquire(timeout=max(0.0, timeout)):
        raise TimeoutError(errno.ETIMEDOUT, busy)
    try:
        if depth[0]:
            depth[0] += 1
            try:
                yield
            finally:
                depth[0] -= 1
            return
        fh = open(p, "a+", encoding="utf-8")
        try:
            delay = 0.005
            while True:
                try:
                    if _try_lock(fh):
                        break
                except OSError:                       # no locks on this disk
                    break
                if time.monotonic() >= end:
                    raise TimeoutError(errno.ETIMEDOUT, busy)
                time.sleep(delay)
                delay = min(delay * 1.5, 0.05)
            depth[0] = 1
            try:
                yield
            finally:
                depth[0] = 0
        finally:
            fh.close()                                # closing the file releases the lock
    finally:
        lock.release()


def cache_root():
    """<HypnoMix home>/cache. The home is HYPNOMIX_HOME when it is set (read now, so a test or a second
    instance can set it after import), else the same default as hypnomix.core.paths."""
    env = os.environ.get("HYPNOMIX_HOME")
    if env:
        home = Path(env).expanduser()
    else:
        from hypnomix.core import paths
        home = paths.HOME
    return home / "cache"
