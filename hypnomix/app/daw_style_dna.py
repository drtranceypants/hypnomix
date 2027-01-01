"""Producer Style-DNA routes of HypnoDAW: scan a folder of projects, and keep the resulting MUSIC.md as a profile.

    POST /api/daw/style-dna/scan          {folder, max_files?, producer_name?} -> {ok, report, music_md}
    POST /api/daw/style-dna/save-profile  {folder | music_md, producer_name?, max_files?} -> {ok, path, bytes, slug}

The scan only reads (session/style_dna.py). The only file ever written is HYPNOMIX_HOME/profiles/<slug>_MUSIC.md: the
name is reduced to a safe slug, a name with a path in it is refused, and the result must land inside that folder.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from hypnomix.core import paths
from hypnomix.session import style_dna as SD

MAX_MUSIC_MD_BYTES = 256 * 1024
HARD_MAX_FILES = 5000
SCAN_BUDGET_SEC = 30.0
MAX_NAME_CHARS = 80
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def _bad(code, msg, **extra):
    return code, dict({"ok": False, "error": msg}, **extra)


def _max_files(body):
    raw = body.get("max_files", SD.DEFAULT_MAX_FILES)
    if isinstance(raw, bool):
        raise ValueError("max_files must be a number")
    try:
        n = int(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("max_files must be a number") from None
    return max(1, min(n, HARD_MAX_FILES))


def _producer(body):
    raw = body.get("producer_name", body.get("producer", ""))
    return SD._clean(raw, MAX_NAME_CHARS) if isinstance(raw, str) else ""


def validate_folder(raw):
    """(resolved Path, None) for a folder that may be scanned, else (None, (code, payload)). Refused: no path, a relative
    path, '..' in it, a path that does not exist, a file, a symbolic link or reparse point, and a drive root."""
    if not isinstance(raw, str) or not raw.strip():
        return None, _bad(400, "folder is required")
    raw = raw.strip()
    if "\x00" in raw or len(raw) > 4096:
        return None, _bad(400, "folder is not a valid path")
    p = Path(raw).expanduser()
    if not p.is_absolute():
        return None, _bad(400, "folder must be an absolute path")
    if ".." in p.parts:
        return None, _bad(400, "folder may not contain '..'")
    try:
        st = os.lstat(p)
    except FileNotFoundError:
        return None, _bad(404, "folder does not exist")
    except OSError as e:
        return None, _bad(400, f"folder cannot be read: {e.strerror or e}")
    if SD._is_link_or_reparse(st):
        return None, _bad(400, "folder may not be a symbolic link")
    if not stat.S_ISDIR(st.st_mode):
        return None, _bad(400, "folder is not a folder")
    try:
        resolved = p.resolve(strict=True)
    except OSError as e:
        return None, _bad(400, f"folder cannot be read: {e.strerror or e}")
    if resolved.parent == resolved or str(resolved) == resolved.anchor:
        return None, _bad(400, "refusing to scan a whole drive; choose your projects folder")
    return resolved, None


def _scan(body):
    folder, err = validate_folder(body.get("folder"))
    if err:
        return None, err
    try:
        max_files = _max_files(body)
    except ValueError as e:
        return None, _bad(400, str(e))
    try:
        rep = SD.analyze_folder(folder, max_files=max_files, budget_sec=SCAN_BUDGET_SEC)
    except (FileNotFoundError, NotADirectoryError) as e:
        return None, _bad(404, str(e))
    except OSError as e:
        return None, _bad(500, f"scan failed: {e.strerror or e}")
    return rep, None


def handle_scan(body):
    """POST /api/daw/style-dna/scan."""
    if not isinstance(body, dict):
        return _bad(400, "expected a JSON object")
    rep, err = _scan(body)
    if err:
        return err
    return 200, {"ok": True, "report": SD.report_to_dict(rep), "music_md": SD.render_music_md(rep, _producer(body))}


def safe_slug(name):
    """A file-name-safe slug of `name`, or None when the name tries to reach another folder (a separator, '..', NUL)."""
    if not isinstance(name, str):
        return "producer"
    name = name.strip()
    if any(c in name for c in ("/", "\\", "\x00")) or ".." in name or (len(name) > 1 and name[1] == ":"):
        return None
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-_")[:48].strip("-_").lower()
    if not slug:
        slug = "producer"
    if slug in _WINDOWS_RESERVED:
        slug = f"producer-{slug}"
    return slug


def profiles_dir():
    """HYPNOMIX_HOME/profiles, made if missing; a profiles folder that is a link (or not a folder) is refused."""
    d = Path(paths.HOME) / "profiles"
    d.mkdir(parents=True, exist_ok=True)
    st = os.lstat(d)
    if SD._is_link_or_reparse(st) or not stat.S_ISDIR(st.st_mode):
        raise PermissionError(f"{d} is not a plain folder")
    return d


def handle_save_profile(body):
    """POST /api/daw/style-dna/save-profile: write <slug>_MUSIC.md into HYPNOMIX_HOME/profiles, nowhere else."""
    if not isinstance(body, dict):
        return _bad(400, "expected a JSON object")
    producer = _producer(body)
    raw_name = body.get("producer_name", body.get("producer", body.get("name", "")))
    slug = safe_slug(raw_name if isinstance(raw_name, str) else "")
    if slug is None:
        return _bad(400, "producer_name may not contain a path")

    text = body.get("music_md")
    if text is not None and text != "":
        if not isinstance(text, str):
            return _bad(400, "music_md must be text")
        if len(text.encode("utf-8", errors="replace")) > MAX_MUSIC_MD_BYTES:
            return _bad(413, f"music_md is larger than {MAX_MUSIC_MD_BYTES // 1024} KB")
        text = text.replace("\x00", "")
    elif body.get("folder"):
        rep, err = _scan(body)
        if err:
            return err
        text = SD.render_music_md(rep, producer)
    else:
        return _bad(400, "give a folder to scan or the music_md text to keep")

    try:
        base = profiles_dir()
        out = base / f"{slug}_MUSIC.md"
        if out.resolve().parent != base.resolve():             # belt and braces: never outside the profiles folder
            return _bad(400, "profile path escapes the profiles folder")
        SD.save_music_md(text, out)
    except (PermissionError, ValueError, IsADirectoryError) as e:
        return _bad(403, f"cannot save the profile: {e}")
    except OSError as e:
        return _bad(500, f"cannot save the profile: {e.strerror or e}")
    return 200, {"ok": True, "path": str(out), "bytes": len(text.encode("utf-8")), "slug": slug}
