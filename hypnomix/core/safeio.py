"""Writing a Live set so a crash or a full disk never leaves half a file under the real name.

The new set is written to a temporary file in the same folder, flushed to disk, read back and parsed, and only then
swapped in with `os.replace`. If the name is already taken, the old file is kept as "<name>.prev" (one generation,
replaced each time), so no earlier output is silently lost. The set the person gave as input is never written over.

    write_set(path, data, source=None, keep_prev=True)   gzip the XML bytes `data` and write them as `path`
    copy_set(src, dst, source=None, keep_prev=True)      the same for a finished file (a copy)
    refuse_same(path, source)                            exits with one sentence if both name the same file
"""
import gzip
import os
import shutil
import sys
import threading
from pathlib import Path

from hypnomix.core import atomic
from hypnomix.core.gz import CHUNK, iter_gz

PREV = ".prev"


def same_file(a, b):
    """Do the two names mean one file? Asked of the disk first: on a Mac or Windows disk "Song.als" and "song.als" are
    the same file, as are two hard links and two spellings of an accented name, and comparing the names alone let a
    set be written over the one it was made from. The names are compared when one of them does not exist yet."""
    try:
        if os.path.samefile(a, b):
            return True
    except (OSError, ValueError):
        pass
    try:
        return Path(a).resolve() == Path(b).resolve()
    except (OSError, RuntimeError):
        return False


def refuse_same(path, source):
    if source is not None and same_file(path, source):
        sys.exit(f"refusing to overwrite the set you gave ({Path(path).name}); give a new file name")


def _tmp(path):
    # the thread too: two threads of one program (the app) writing the same set never share a temporary file
    return path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.part")


def _parses(tmp):
    with open(tmp, "rb") as f:
        head = f.read(8).lstrip()
    if head[:2] != b"\x1f\x8b" and head[:1] != b"<":
        if tmp.stat().st_size == 0:
            raise ValueError("empty file")
        return                              # a text project (REAPER .rpp): only its size is checked
    # Well-formed XML with a root element, read as a stream. (It used to be unpacked whole and built as a tree just to
    # be looked at: more than a gigabyte of memory for a big set, on every save.)
    import xml.parsers.expat
    par = xml.parsers.expat.ParserCreate()
    root = []

    def first(name, attrs):
        root.append(name)
        par.StartElementHandler = None      # only the first element is of interest: the rest is parsed without calls

    par.StartElementHandler = first
    if head[:2] == b"\x1f\x8b":
        for chunk in iter_gz(tmp):
            par.Parse(chunk, False)
    else:
        with open(tmp, "rb") as f:
            for chunk in iter(lambda: f.read(CHUNK), b""):
                par.Parse(chunk, False)
    par.Parse(b"", True)
    if not root or not root[0]:
        raise ValueError("empty project")


def _keep_prev(path):
    prev = path.with_name(path.name + PREV)
    part = path.with_name(f".{prev.name}.{os.getpid()}.{threading.get_ident()}.part")
    try:
        atomic.clear(part)
        with open(path, "rb") as r, open(part, "xb") as w:
            shutil.copyfileobj(r, w, CHUNK)
        try:
            shutil.copystat(path, part)     # the date the kept copy was made stays the date of that version
        except OSError:
            pass
        atomic.replace(part, prev)
    finally:
        part.unlink(missing_ok=True)


def _land(path, fill, source, keep_prev):
    path = Path(path)
    refuse_same(path, source)
    tmp = _tmp(path)
    try:
        atomic.clear(tmp)
        with open(tmp, "xb") as f:
            fill(f)
            f.flush()
            os.fsync(f.fileno())
        try:
            _parses(tmp)
        except Exception as e:
            raise ValueError(f"{path.name} was not written: what was produced does not read back as a project ({e})") from e
        if keep_prev and path.exists():
            _keep_prev(path)
        atomic.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_set(path, data, source=None, keep_prev=True):
    def fill(f):
        # The last line of defence: every writer checks the Live version itself first (with the parsed set), and this
        # repeats the check on the header of what is about to be written, so a new writer cannot forget it.
        from hypnomix.session import liveversion as LV
        LV.check_text(bytes(data[:8192]).decode("utf-8", "replace"))
        with gzip.GzipFile(fileobj=f, mode="wb", filename="") as g:
            g.write(data)
    _land(path, fill, source, keep_prev)


def copy_set(src, dst, source=None, keep_prev=True):
    def fill(f):
        with open(src, "rb") as r:
            shutil.copyfileobj(r, f)
    _land(dst, fill, source, keep_prev)
