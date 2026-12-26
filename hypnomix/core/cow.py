"""Copy-on-write (APFS clonefile / Linux reflink) file cloning and non-destructive audio deduplication.

Allows HypnoDAW project packaging, imports, and Disk Care to share physical disk blocks for
byte-identical audio files (0 extra disk space until a file is edited) without ever deleting,
renaming, or breaking DAW session references.
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional

AUDIO_EXTS = frozenset({".wav", ".aif", ".aiff", ".flac"})

_LIBC = None
_CLONEFILE_READY: Optional[bool] = None


def _get_clonefile():
    """Return macOS libc.clonefile callable or None if unavailable."""
    global _LIBC, _CLONEFILE_READY
    if _CLONEFILE_READY is False:
        return None
    if sys.platform != "darwin":
        _CLONEFILE_READY = False
        return None
    if _LIBC is None:
        try:
            lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
            fn = lib.clonefile
            fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
            fn.restype = ctypes.c_int
            _LIBC = fn
            _CLONEFILE_READY = True
        except Exception:
            _CLONEFILE_READY = False
            return None
    return _LIBC


def _keep_metadata(of: Path, on: Path) -> bool:
    """Give the clone `on` everything but the audio of the file it is about to replace: permissions, dates, Finder tags."""
    try:
        if sys.platform == "darwin":
            lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
            fn = lib.copyfile
            fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
            fn.restype = ctypes.c_int
            acl, stat_, xattr = 1, 2, 4                      # COPYFILE_METADATA; it also takes away what `on` had of its own
            return fn(os.fsencode(str(of)), os.fsencode(str(on)), None, acl | stat_ | xattr) == 0
        for name in os.listxattr(on):
            os.removexattr(on, name)
        shutil.copystat(str(of), str(on))                    # on Linux with the extended attributes
        return True
    except (OSError, AttributeError):
        return False


def share_the_same_space(a: Path, b: Path) -> bool:
    """True when the disk says that both files already sit on the same blocks (macOS; elsewhere it is not known: False)."""
    if sys.platform != "darwin":
        return False
    import fcntl
    import struct
    get, layout = 65, "=Iqq"                                 # F_LOG2PHYS_EXT, struct log2phys

    def where(p: Path) -> List[int]:
        size = p.stat().st_size
        with open(p, "rb") as fh:
            return [struct.unpack(layout, fcntl.fcntl(fh.fileno(), get, struct.pack(layout, 0, 1, at)))[2]
                    for at in (0, size // 2, max(0, size - 1))]
    try:
        return where(a) == where(b)
    except (OSError, ValueError, struct.error):
        return False


def _state(p: Path):
    st = os.stat(p, follow_symlinks=False)
    return st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _in_the_cloud(st: os.stat_result) -> bool:
    """True for a file iCloud Drive (or another cloud folder) keeps only online: reading it would download it."""
    return bool(getattr(st, "st_flags", 0) & 0x40000000)     # SF_DATALESS


def try_clone_file(src: Path | str, dst: Path | str, keep_metadata: bool = False, unchanged=None) -> bool:
    """Atomically copy-on-write clone `src` to `dst` (0 extra disk blocks on APFS/reflink).

    Returns True iff a true CoW clone succeeded; returns False without modifying `dst` if the
    OS/filesystem does not support CoW cloning or the paths are on different volumes.
    keep_metadata: an existing `dst` keeps its own permissions, dates and Finder tags; if that cannot be done, it stays as it is.
    unchanged: asked last, just before the clone takes the place of `dst`; when it says False nothing is replaced.
    """
    src_p = Path(src)
    dst_p = Path(dst)
    if not src_p.is_file() or src_p.is_symlink():
        return False
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_p.with_name(f".{dst_p.name[:40]}.cow_{os.getpid()}_{time.time_ns() % 1_000_000}.tmp")
    try:
        if tmp.exists() or tmp.is_symlink():
            tmp.unlink()
        cloned = False
        if sys.platform == "darwin":
            fn = _get_clonefile()
            if fn is not None:
                rc = fn(os.fsencode(str(src_p)), os.fsencode(str(tmp)), 0)
                cloned = rc == 0
            if not cloned:
                res = subprocess.run(
                    ["cp", "-c", "-p", str(src_p), str(tmp)],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                cloned = res.returncode == 0
        elif sys.platform.startswith("linux"):
            res = subprocess.run(
                ["cp", "--reflink=always", "-p", str(src_p), str(tmp)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            cloned = res.returncode == 0

        if not cloned or not tmp.exists():
            return False
        if tmp.stat().st_size != src_p.stat().st_size:
            return False
        if keep_metadata and not _keep_metadata(dst_p, tmp):
            return False
        if unchanged is not None and not unchanged():
            return False
        os.replace(str(tmp), str(dst_p))
        return True
    except OSError:
        return False
    finally:
        if tmp.exists() or tmp.is_symlink():
            try:
                tmp.unlink()
            except OSError:
                pass


def clone_or_copy(src: Path | str, dst: Path | str) -> str:
    """Copy `src` -> `dst`, preferring zero-byte CoW clone on APFS/reflink, else shutil.copy2. Whole or not at all: a full
    disk or a crash in the middle never leaves half a file called `dst`.

    Returns "cloned" or "copied".
    """
    src_p = Path(src)
    dst_p = Path(dst)
    if try_clone_file(src_p, dst_p):
        return "cloned"
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_p.with_name(f".{dst_p.name[:40]}.{os.getpid()}_{time.time_ns() % 1_000_000}.part")
    try:
        shutil.copy2(str(src_p), str(tmp))
        os.replace(str(tmp), str(dst_p))
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return "copied"


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cow_supported() -> bool:
    """Return True on platforms that may support copy-on-write cloning (macOS APFS / Linux reflink)."""
    return sys.platform == "darwin" or sys.platform.startswith("linux")


def dedup_audio_tree(
    root: Path | str,
    *,
    apply: bool = False,
    min_bytes: int = 100_000,
    active_s: float = 3600.0,
    exts: Iterable[str] = AUDIO_EXTS,
    stop=lambda: False,
) -> Dict[str, object]:
    """Non-destructively deduplicate exact SHA-256 identical audio files via CoW clones.

    Every file keeps its exact path, filename, permissions, and timestamps so DAW sessions
    (.ardour, .als, .rpp) remain 100% intact. Skips symlinks, files modified within `active_s` and files that are only in the cloud.
    A file that was written to since it was compared is left alone. `stop` is asked before each file: True ends the work there.
    """
    root_p = Path(root).expanduser().resolve()
    if not root_p.is_dir():
        return {
            "ok": False,
            "supported": cow_supported(),
            "target": str(root_p),
            "audio_scanned": 0,
            "duplicate_groups": 0,
            "duplicate_files": 0,
            "cloned_files": 0,
            "logical_bytes": 0,
            "reclaimed_bytes": 0,
            "errors": 0,
        }
    if not cow_supported():
        return {
            "ok": True,
            "supported": False,
            "target": str(root_p),
            "audio_scanned": 0,
            "duplicate_groups": 0,
            "duplicate_files": 0,
            "cloned_files": 0,
            "logical_bytes": 0,
            "reclaimed_bytes": 0,
            "errors": 0,
        }

    ext_set = {e.lower() for e in exts}
    now = time.time()
    try:
        before_free = shutil.disk_usage(str(root_p)).free
    except OSError:
        before_free = 0

    by_size: Dict[int, List[Path]] = defaultdict(list)
    total_audio = 0
    for r, dirnames, fs in os.walk(root_p):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for f in fs:
            if os.path.splitext(f)[1].lower() not in ext_set:
                continue
            fp = Path(r) / f
            if fp.is_symlink():
                continue
            try:
                st = fp.stat()
            except OSError:
                continue
            total_audio += 1
            if st.st_size < min_bytes:
                continue
            if active_s > 0 and (now - st.st_mtime) < active_s or _in_the_cloud(st):
                continue
            by_size[st.st_size].append(fp)

    dupe_groups = 0
    dupe_files = 0
    logical_bytes = 0
    cloned_files = 0
    errors = 0

    for sz, paths in sorted(by_size.items(), key=lambda kv: -kv[0]):
        if len(paths) < 2:
            continue
        by_hash: Dict[str, List[Path]] = defaultdict(list)
        was: Dict[Path, tuple] = {}
        for p in sorted(paths):
            if stop():
                break
            try:
                was[p] = _state(p)                           # before the read: a write from here on is seen below
                by_hash[_sha256_file(p)].append(p)
            except OSError:
                errors += 1

        for hpaths in by_hash.values():
            if len(hpaths) < 2:
                continue
            dupe_groups += 1
            canon = hpaths[0]
            for dup in hpaths[1:]:
                if stop():
                    break
                if share_the_same_space(canon, dup):         # done by an earlier clean: nothing to gain, nothing to touch
                    continue
                dupe_files += 1
                logical_bytes += sz
                if not apply:
                    continue
                try:
                    orig_st = dup.stat()
                    if _state(dup) != was[dup] or _state(canon)[:3] != was[canon][:3]:
                        continue                             # one of them changed while the others were read
                    if try_clone_file(canon, dup, keep_metadata=True, unchanged=lambda: _state(dup) == was[dup]):
                        os.utime(dup, ns=(orig_st.st_atime_ns, orig_st.st_mtime_ns))
                        cloned_files += 1
                    elif _state(dup)[:3] != was[dup][:3]:
                        continue                             # written to at the last moment
                    elif cloned_files:                       # this disk can do it: only this file cannot be replaced (locked, say)
                        errors += 1
                    else:
                        # Filesystem does not support CoW (e.g. ext4/FAT); stop cleanly without error spam
                        return {
                            "ok": True,
                            "supported": False,
                            "target": str(root_p),
                            "audio_scanned": total_audio,
                            "duplicate_groups": dupe_groups,
                            "duplicate_files": dupe_files,
                            "cloned_files": cloned_files,
                            "logical_bytes": logical_bytes,
                            "reclaimed_bytes": 0,
                            "errors": errors,
                        }
                except OSError:
                    errors += 1

    try:
        after_free = shutil.disk_usage(str(root_p)).free
    except OSError:
        after_free = before_free

    return {
        "ok": True,
        "supported": True,
        "target": str(root_p),
        "audio_scanned": total_audio,
        "duplicate_groups": dupe_groups,
        "duplicate_files": dupe_files,
        "cloned_files": cloned_files,
        "logical_bytes": logical_bytes,
        "reclaimed_bytes": max(0, after_free - before_free),
        "errors": errors,
    }
