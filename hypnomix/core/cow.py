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


def try_clone_file(src: Path | str, dst: Path | str) -> bool:
    """Atomically copy-on-write clone `src` to `dst` (0 extra disk blocks on APFS/reflink).

    Returns True iff a true CoW clone succeeded; returns False without modifying `dst` if the
    OS/filesystem does not support CoW cloning or the paths are on different volumes.
    """
    src_p = Path(src)
    dst_p = Path(dst)
    if not src_p.is_file() or src_p.is_symlink():
        return False
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_p.with_name(f".{dst_p.name}.cow_{os.getpid()}_{time.time_ns() % 1_000_000}.tmp")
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
    """Copy `src` -> `dst`, preferring zero-byte CoW clone on APFS/reflink, else shutil.copy2.

    Returns "cloned" or "copied".
    """
    src_p = Path(src)
    dst_p = Path(dst)
    if try_clone_file(src_p, dst_p):
        return "cloned"
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(src_p), str(dst_p))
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
) -> Dict[str, object]:
    """Non-destructively deduplicate exact SHA-256 identical audio files via CoW clones.

    Every file keeps its exact path, filename, permissions, and timestamps so DAW sessions
    (.ardour, .als, .rpp) remain 100% intact. Skips symlinks and files modified within `active_s`.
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
            if active_s > 0 and (now - st.st_mtime) < active_s:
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
        for p in sorted(paths):
            try:
                by_hash[_sha256_file(p)].append(p)
            except OSError:
                errors += 1

        for hpaths in by_hash.values():
            if len(hpaths) < 2:
                continue
            dupe_groups += 1
            canon = hpaths[0]
            for dup in hpaths[1:]:
                dupe_files += 1
                logical_bytes += sz
                if not apply:
                    continue
                try:
                    orig_st = dup.stat()
                    if try_clone_file(canon, dup):
                        os.utime(dup, ns=(orig_st.st_atime_ns, orig_st.st_mtime_ns))
                        cloned_files += 1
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
