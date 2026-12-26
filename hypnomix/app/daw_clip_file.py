"""One audio file that holds what a clip on the timeline plays.

A clip is a window on a recording: it may start inside its file, stop before the end, and an imported stereo recording is
kept by the engine as two mono files. A tool that reads "the file of the clip" would hear the whole recording, or only its
left side. `POST /api/daw/clip-file` gives such a tool the right audio:

    {"paths": ["…%L.wav", "…%R.wav"], "offset_s": 10.0, "length_s": 30.0, "session_dir": "…"}
    -> {"ok": true, "path": "…", "whole": false, "seconds": 30.0, "separated": "", "folder": "…/clip_files"}

A clip that plays its one file from start to end gets that file itself ("whole"). Any other clip gets a new WAV in the
song's folder (`clip_files/`), at the recording's own rate and depth. The same clip asked for again gets the same file.
The recording is only read, never changed.
"""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from hypnomix.app import daw_stems as DSTM

ROUTE = "/api/daw/clip-file"
FOLDER = "clip_files"
SEPARATED_FOLDER = "separated_stems"     # a part of a separated stem stays one: the human-first guards know this folder name
MAX_SECONDS = 3600.0
_lock = threading.Lock()


class TooLongError(ValueError):
    """The clip is longer than a copy may be."""


def _root(session_dir: Path | None) -> Path:
    if session_dir is not None and session_dir.is_dir():
        return session_dir / FOLDER
    home = os.environ.get("HYPNOMIX_APP_HOME")
    return (Path(home).expanduser() if home else Path(tempfile.gettempdir()) / "hypnodaw") / FOLDER


def _stem(p: Path) -> str:
    name = re.sub(r"%[LR]$", "", p.stem, flags=re.I)           # "Vocal%L": the left half of a stereo recording
    return re.sub(r"[^\w .()-]+", "-", name).strip(" .")[:80] or "clip"


def _key(paths: list[Path], offset_s: float, length_s: float | None) -> str:
    parts = [f"{offset_s:.4f}", "" if length_s is None else f"{length_s:.4f}"]
    for p in paths:
        st = p.stat()
        parts.append(f"{p}|{st.st_size}|{st.st_mtime_ns}")
    return hashlib.sha256("\n".join(parts).encode("utf-8", "surrogatepass")).hexdigest()[:10]


def clip_file(paths: list[Path], offset_s: float = 0.0, length_s: float | None = None,
              session_dir: Path | None = None) -> dict[str, Any]:
    """The file for the part of `paths` (one file, or a left and a right one) that a clip plays."""
    import soundfile as sf

    why = next((w for w in (DSTM.separated_stem_reason(p) for p in paths) if w), "")
    try:
        info = sf.info(str(paths[0]))
        full = info.frames / info.samplerate
    except Exception:                              # a format only ffmpeg reads: usable as it is when nothing is cut off
        full = None
    if full is not None:
        seconds = max(0.0, full - offset_s) if length_s is None else min(length_s, max(0.0, full - offset_s))
        if seconds > MAX_SECONDS:
            raise TooLongError(f"this clip is longer than {int(MAX_SECONDS // 60)} minutes: select a shorter part of it first")
    else:
        seconds = length_s or 0.0

    folder = _root(session_dir)
    if why:
        folder = folder / SEPARATED_FOLDER
    dest = folder / f"{_stem(paths[0])} {_key(paths, offset_s, length_s)}.wav"
    with _lock:
        if not dest.is_file():
            folder.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="hypnomix-clip-", dir=folder.parent) as tmp:
                made = DSTM._write_clip_excerpt(paths, offset_s, length_s, Path(tmp))
                if made is None:
                    return {"path": str(paths[0]), "whole": True, "seconds": round(seconds, 4), "separated": why}
                folder.mkdir(parents=True, exist_ok=True)
                os.replace(made, dest)
    return {"path": str(dest), "whole": False, "seconds": round(sf.info(str(dest)).duration, 4), "separated": why}


def handle_post(path: str, body: dict[str, Any] | None, engine: Any = None) -> tuple[int, dict[str, Any]] | None:
    if path != ROUTE:
        return None
    b = body if isinstance(body, dict) else {}
    raw = b.get("paths") if b.get("paths") is not None else [b.get("path")]
    if not isinstance(raw, list) or not 1 <= len(raw) <= 2:
        return 400, {"ok": False, "error": "paths must list one or two audio files"}
    try:
        offset_s = DSTM._number_field(b.get("offset_s"), "offset_s") or 0.0
        length_s = DSTM._number_field(b.get("length_s"), "length_s") or None
        sdir = DSTM._normalize_session_dir(engine=engine)          # where a copy may go: the open song's folder, never one from the request
        look_in = sdir or DSTM._normalize_session_dir(session_dir=b.get("session_dir") or None)
        paths = [DSTM.resolve_audio_path(p, session_dir=look_in, engine=engine) for p in raw]
        return 200, {"ok": True, "folder": str(_root(sdir)), **clip_file(paths, offset_s, length_s, sdir)}
    except DSTM.AudioNotFoundError as e:
        return 404, {"ok": False, "error": str(e)}
    except (DSTM.PathValidationError, TooLongError) as e:
        return 400, {"ok": False, "error": str(e)}
    except (OSError, RuntimeError) as e:
        return 409, {"ok": False, "error": str(e)}
