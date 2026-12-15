"""HypnoMix Studio · 1-Click In-Timeline AI Stem Separation backend.

Provides HTTP handlers for ``POST /api/daw/separate-stems`` and
``GET /api/daw/separate-stems/status?job_id=...`` so an audio clip on the
timeline can be split into non-destructive WAV stems (4-stem, 6-stem, or
Vocals/Instrumental) without ever modifying or overwriting the source audio.
"""
from __future__ import annotations

import importlib.util
import re
import secrets
import threading
import time
import wave
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

import numpy as np

# Canonical stem modes, roles, model identifiers, and UI labels.
STEM_MODES: dict[str, dict[str, Any]] = {
    "4stem": {
        "id": "4stem",
        "model": "htdemucs",
        "label": "4-Stem (Drums / Bass / Vocals / Other)",
        "roles": ("drums", "bass", "vocals", "other"),
    },
    "6stem": {
        "id": "6stem",
        "model": "htdemucs_6s",
        "label": "6-Stem (+Guitar / Piano)",
        "roles": ("drums", "bass", "vocals", "guitar", "piano", "other"),
    },
    "vocals": {
        "id": "vocals",
        "model": "bs_roformer",
        "label": "Vocals / Instrumental",
        "roles": ("vocals", "instrumental"),
    },
}

STEM_COLORS: dict[str, str] = {
    "drums": "#e05a54",
    "bass": "#56a6cf",
    "vocals": "#cf72b2",
    "guitar": "#de9b52",
    "piano": "#8578de",
    "other": "#56b986",
    "instrumental": "#4fb3a9",
}

ROLE_LABELS: dict[str, str] = {
    "drums": "Drums",
    "bass": "Bass",
    "vocals": "Vocals",
    "guitar": "Guitar",
    "piano": "Piano",
    "other": "Other",
    "instrumental": "Instrumental",
}

_ROLE_ALIASES: dict[str, str] = {
    "drum": "drums",
    "drums": "drums",
    "bass": "bass",
    "vocal": "vocals",
    "vocals": "vocals",
    "voice": "vocals",
    "guitar": "guitar",
    "piano": "piano",
    "keys": "piano",
    "other": "other",
    "instrumental": "instrumental",
    "inst": "instrumental",
    "accompaniment": "instrumental",
    "no_vocals": "instrumental",
    "no vocals": "instrumental",
    "novocals": "instrumental",
}

AUDIO_EXTENSIONS: frozenset[str] = frozenset({
    ".wav", ".wave", ".bwf",
    ".aif", ".aiff", ".aifc",
    ".flac", ".mp3", ".ogg", ".oga",
    ".m4a", ".opus", ".caf", ".w64", ".rf64",
})

MAX_PATH_LEN = 4096
MAX_JOBS = 64

_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()


class PathValidationError(ValueError):
    """Raised when a caller supplies an invalid or unsafe path (HTTP 400)."""


class AudioNotFoundError(FileNotFoundError):
    """Raised when a requested audio clip cannot be located on disk (HTTP 404)."""


def _has_traversal(raw: str) -> bool:
    """Return True if raw contains any ``..`` path segment or NUL byte."""
    if "\x00" in raw:
        return True
    parts = re.split(r"[/\\]", raw)
    return any(part == ".." for part in parts)


def _is_within(child: Path, parent: Path) -> bool:
    """Python 3.9+ safe containment check after resolving symlinks."""
    try:
        c_res = child.resolve()
        p_res = parent.resolve()
        return c_res == p_res or p_res in c_res.parents
    except OSError:
        return False


def _clean_text(val: Any, field: str, required: bool = True) -> str | None:
    if val is None or val == "":
        if required:
            raise PathValidationError(f"missing required field '{field}'")
        return None
    if not isinstance(val, str):
        raise PathValidationError(f"field '{field}' must be text")
    s = val.strip()
    if not s:
        if required:
            raise PathValidationError(f"missing required field '{field}'")
        return None
    if len(s) > MAX_PATH_LEN or "\x00" in s:
        raise PathValidationError(f"invalid value for '{field}'")
    return s


def _normalize_session_dir(session_dir: str | Path | None = None, engine: Any = None) -> Path | None:
    """Resolve an optional session folder from explicit input or an engine handle."""
    raw: str | Path | None = session_dir
    if raw is None and engine is not None:
        if isinstance(engine, (str, Path)):
            raw = engine
        else:
            sess = getattr(engine, "session", None)
            if sess:
                raw = sess
            else:
                new_ref = getattr(engine, "new", None)
                if isinstance(new_ref, (list, tuple)) and len(new_ref) >= 2 and new_ref[0] and new_ref[1]:
                    raw = Path(str(new_ref[0])) / str(new_ref[1])
                else:
                    fn = getattr(engine, "session_dir", None)
                    if callable(fn):
                        try:
                            raw = fn()
                        except Exception:
                            raw = None
    if raw is None:
        return None
    raw_str = str(raw).strip()
    if not raw_str:
        return None
    if _has_traversal(raw_str):
        raise PathValidationError("invalid session_dir: directory traversal ('..') is not allowed")
    p = Path(raw_str).expanduser()
    if p.is_file():
        p = p.parent
    return p


def _validate_audio_file(p: Path) -> Path:
    if p.is_dir():
        raise PathValidationError(f"path must be an audio file, not a directory: {p.name}")
    if not p.is_file():
        raise AudioNotFoundError(f"audio file not found: {p.name}")
    if p.suffix and p.suffix.lower() not in AUDIO_EXTENSIONS:
        raise PathValidationError(f"unsupported audio format: {p.suffix}")
    return p.resolve()


def resolve_audio_path(
    raw_path: str | Path,
    session_dir: str | Path | None = None,
    engine: Any = None,
) -> Path:
    """Resolve an absolute audio path or bare filename safely within a session folder.

    Raises:
        PathValidationError: for empty paths, ``..`` traversal, directories, or non-audio files (HTTP 400).
        AudioNotFoundError: when the file does not exist (HTTP 404).
    """
    raw_str = _clean_text(str(raw_path) if isinstance(raw_path, Path) else raw_path, "path", required=True)
    assert raw_str is not None
    if _has_traversal(raw_str):
        raise PathValidationError("invalid path: directory traversal ('..') is not allowed")

    sdir = _normalize_session_dir(session_dir=session_dir, engine=engine)
    expanded = Path(raw_str).expanduser()

    if expanded.is_absolute():
        if not expanded.exists():
            raise AudioNotFoundError(f"audio file not found: {expanded.name}")
        return _validate_audio_file(expanded)

    if sdir is None or not sdir.is_dir():
        raise AudioNotFoundError(f"audio file not found (no session folder available for '{raw_str}')")

    sdir_res = sdir.resolve()
    candidates: list[Path] = []

    # 1. Direct relative path under session_dir
    direct = sdir_res / expanded
    if _is_within(direct, sdir_res):
        candidates.append(direct)

    # 2. Search session interchange/*/audiofiles/, audio/, audiofiles/, and session root
    fname = expanded.name
    search_dirs: list[Path] = []
    inter = sdir_res / "interchange"
    if inter.is_dir():
        for sub in sorted(inter.iterdir()):
            af = sub / "audiofiles"
            if af.is_dir() and _is_within(af, sdir_res):
                search_dirs.append(af)
    for subname in ("audio", "audiofiles", "Audio", "samples"):
        cand_dir = sdir_res / subname
        if cand_dir.is_dir() and _is_within(cand_dir, sdir_res):
            search_dirs.append(cand_dir)
    search_dirs.append(sdir_res)

    for folder in search_dirs:
        p = folder / fname
        if _is_within(p, sdir_res):
            candidates.append(p)
        if not Path(fname).suffix:
            for ext in (".wav", ".flac", ".aif", ".aiff", ".mp3", ".ogg", ".m4a"):
                p_ext = folder / f"{fname}{ext}"
                if _is_within(p_ext, sdir_res):
                    candidates.append(p_ext)

    seen: set[Path] = set()
    for cand in candidates:
        if cand in seen:
            continue
        seen.add(cand)
        if cand.exists():
            return _validate_audio_file(cand)

    raise AudioNotFoundError(f"audio file not found in session folder: {raw_str}")


def _safe_clip_stem(name: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "")).strip("_")
    return stem[:48] or "clip"


def _infer_output_base(
    src_path: Path,
    session_dir: Path | None = None,
    output_base: str | Path | None = None,
) -> Path:
    """Choose a safe output base directory that never writes inside ``interchange/``."""
    if output_base is not None:
        ob_str = _clean_text(str(output_base), "output_base", required=False)
        if ob_str:
            if _has_traversal(ob_str):
                raise PathValidationError("invalid output_base: directory traversal ('..') is not allowed")
            return Path(ob_str).expanduser().resolve()

    if session_dir is not None and session_dir.is_dir():
        return session_dir.resolve()

    # Keep session interchange directories untainted if src_path lives in <session>/interchange/<name>/audiofiles/
    src_res = src_path.resolve()
    parts_low = [part.lower() for part in src_res.parts]
    if "interchange" in parts_low:
        idx = parts_low.index("interchange")
        if idx > 0:
            return Path(*src_res.parts[:idx])

    return src_res.parent


def build_output_dir(
    src_path: Path,
    mode: str,
    session_dir: Path | None = None,
    output_base: str | Path | None = None,
    clip_name: str | None = None,
) -> Path:
    """Allocate a fresh non-destructive stem folder ``<output_base>/stems/<safe_stem>_<mode>_<shortid>/``."""
    base = _infer_output_base(src_path, session_dir=session_dir, output_base=output_base)
    stems_root = base / "stems"
    safe_stem = _safe_clip_stem(clip_name or src_path.stem)
    for _ in range(16):
        short_id = secrets.token_hex(4)
        cand = stems_root / f"{safe_stem}_{mode}_{short_id}"
        if not cand.exists():
            return cand
    return stems_root / f"{safe_stem}_{mode}_{secrets.token_hex(8)}"


def _normalize_role(raw_name: str) -> str:
    key = re.sub(r"[^a-z0-9_ ]+", " ", str(raw_name or "").strip().lower()).strip()
    key = re.sub(r"\s+", " ", key)
    if key in _ROLE_ALIASES:
        return _ROLE_ALIASES[key]
    for alias, canon in _ROLE_ALIASES.items():
        if alias in key:
            return canon
    return key.replace(" ", "_") or "other"


def _ml_install_hint() -> str:
    try:
        from hypnomix.extras import hint
        return (
            f"AI stem separation is unavailable because the ML audio extra is not installed "
            f"({hint('ml')}; installs audio-separator / demucs models)."
        )
    except Exception:
        return (
            "AI stem separation requires the optional ML extra. "
            "Install it with: pip install -e '.[ml]' (or open Setup -> Extras in HypnoMix)."
        )


def ml_available() -> bool:
    """Return True if either audio_separator or demucs is importable in this Python."""
    try:
        return (
            importlib.util.find_spec("audio_separator") is not None
            or importlib.util.find_spec("demucs") is not None
        )
    except Exception:
        return False


def _read_wav_float(path: Path) -> tuple[np.ndarray, int, int, int]:
    """Read PCM WAV as float64 array shaped (frames, channels) in [-1, 1]."""
    with wave.open(str(path), "rb") as wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw == 1:
        arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif sw == 2:
        arr = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
        vals = (
            b[:, 0].astype(np.int32)
            | (b[:, 1].astype(np.int32) << 8)
            | (b[:, 2].astype(np.int32) << 16)
        )
        vals = np.where(vals & 0x800000, vals - 0x1000000, vals)
        arr = vals.astype(np.float64) / 8388608.0
    elif sw == 4:
        arr = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"unsupported WAV sample width: {sw} bytes")
    if nch > 1:
        arr = arr.reshape(-1, nch)
    else:
        arr = arr.reshape(-1, 1)
    return arr, sr, nch, sw


def _write_wav_float(path: Path, data: np.ndarray, sr: int, sw: int = 2) -> None:
    """Write float64 array shaped (frames, channels) to PCM WAV (16-bit default)."""
    arr = np.clip(data, -1.0, 1.0)
    if arr.ndim == 1:
        arr = arr.reshape(-1, 1)
    nch = arr.shape[1]
    out_sw = 2 if sw not in (2, 4) else sw
    if out_sw == 4:
        pcm = np.round(arr * 2147483647.0).astype("<i4")
    else:
        out_sw = 2
        pcm = np.round(arr * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(out_sw)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _mix_wav_stems(wav_paths: list[Path], dest: Path) -> Path:
    """Sum multiple WAV stems sample-accurately into a single instrumental WAV."""
    arrays: list[np.ndarray] = []
    sr_ref = 44100
    nch_ref = 1
    sw_ref = 2
    for idx, wp in enumerate(wav_paths):
        arr, sr, nch, sw = _read_wav_float(wp)
        if idx == 0:
            sr_ref, nch_ref, sw_ref = sr, nch, sw
        if arr.shape[1] < nch_ref:
            arr = np.repeat(arr, nch_ref, axis=1)
        elif arr.shape[1] > nch_ref:
            arr = arr[:, :nch_ref]
        arrays.append(arr)
    max_len = max((a.shape[0] for a in arrays), default=0)
    mixed = np.zeros((max_len, nch_ref), dtype=np.float64)
    for a in arrays:
        mixed[: a.shape[0], :] += a
    peak = float(np.max(np.abs(mixed))) if mixed.size else 0.0
    if peak > 0.99:
        mixed = mixed * (0.99 / peak)
    _write_wav_float(dest, mixed, sr_ref, sw=sw_ref)
    return dest


def _package_stems(
    raw_outputs: dict[str, str | Path],
    mode: str,
    clip_label: str,
) -> list[dict[str, Any]]:
    """Normalize backend stem outputs into ordered UI/API stem entries."""
    by_role: dict[str, Path] = {}
    for raw_key, raw_p in (raw_outputs or {}).items():
        p = Path(raw_p)
        if not p.is_file():
            continue
        role = _normalize_role(raw_key or p.stem)
        if role not in by_role:
            by_role[role] = p.resolve()

    ordered_roles = list(STEM_MODES[mode]["roles"])
    extra_roles = sorted(r for r in by_role if r not in ordered_roles)

    stems: list[dict[str, Any]] = []
    for role in ordered_roles + extra_roles:
        p = by_role.get(role)
        if p is None:
            continue
        role_label = ROLE_LABELS.get(role, role.capitalize())
        stems.append({
            "role": role,
            "label": role_label,
            "name": f"{clip_label} · {role_label}" if clip_label else role_label,
            "path": str(p),
            "color": STEM_COLORS.get(role, "#56b986"),
        })
    return stems


def run_separation(
    src_path: str | Path,
    mode: str = "4stem",
    session_dir: str | Path | None = None,
    output_base: str | Path | None = None,
    clip_name: str | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Synchronously run AI stem separation into a new non-destructive folder.

    Never raises for missing ML extras or runtime model failures; instead returns
    a clean dict with ``status == "error"`` and a plain-English ``error`` message.
    """
    if mode not in STEM_MODES:
        raise ValueError(f"unsupported stem mode {mode!r}; expected one of {tuple(STEM_MODES)}")

    sdir = _normalize_session_dir(session_dir=session_dir)
    resolved_src = resolve_audio_path(src_path, session_dir=sdir)
    clip_label = (clip_name or resolved_src.stem).strip() or resolved_src.stem
    out_dir = build_output_dir(
        resolved_src,
        mode=mode,
        session_dir=sdir,
        output_base=output_base,
        clip_name=clip_label,
    )

    def _report(val: float, state: str = "running") -> None:
        if progress_cb is not None:
            try:
                progress_cb(max(0.0, min(1.0, float(val))), state)
            except Exception:
                pass

    model_used = STEM_MODES[mode]["model"]
    fallback_used = False
    _report(0.15, "running")

    try:
        from hypnomix.ears import separate as ears_separate
    except ImportError:
        return {
            "ok": False,
            "status": "error",
            "progress": 0.15,
            "mode": mode,
            "model": model_used,
            "source_path": str(resolved_src),
            "output_dir": str(out_dir),
            "stems": [],
            "error": _ml_install_hint(),
            "missing_ml": True,
        }

    out_dir.mkdir(parents=True, exist_ok=True)
    _report(0.3, "running")

    raw_out: dict[str, Any] = {}
    try:
        raw_out = ears_separate.separate_to(str(resolved_src), str(out_dir), model=mode)
    except ImportError as exc:
        _cleanup_empty_dir(out_dir)
        hint_msg = str(exc).strip() or _ml_install_hint()
        if "install" not in hint_msg.lower() and "extra" not in hint_msg.lower():
            hint_msg = f"{hint_msg}. {_ml_install_hint()}"
        return {
            "ok": False,
            "status": "error",
            "progress": 0.3,
            "mode": mode,
            "model": model_used,
            "source_path": str(resolved_src),
            "output_dir": str(out_dir),
            "stems": [],
            "error": hint_msg,
            "missing_ml": True,
        }
    except Exception as exc:
        # 2-stem fallback for vocals mode if bs_roformer is unavailable.
        if mode == "vocals":
            try:
                _report(0.45, "running")
                four_out = ears_separate.separate_to(str(resolved_src), str(out_dir), model="4stem")
                norm_map = {_normalize_role(k): Path(v) for k, v in (four_out or {}).items() if Path(v).is_file()}
                vocal_wav = norm_map.get("vocals")
                inst_wav = norm_map.get("instrumental")
                non_vocals = [p for role, p in norm_map.items() if role != "vocals"]
                if inst_wav is None and non_vocals:
                    inst_wav = _mix_wav_stems(non_vocals, out_dir / "Instrumental.wav")
                raw_out = {}
                if vocal_wav is not None:
                    raw_out["Vocals"] = vocal_wav
                if inst_wav is not None:
                    raw_out["Instrumental"] = inst_wav
                if not raw_out:
                    raise RuntimeError("2-stem fallback produced no audio stems")
                model_used = "htdemucs_2stem_fallback"
                fallback_used = True
            except ImportError as fb_imp:
                _cleanup_empty_dir(out_dir)
                return {
                    "ok": False,
                    "status": "error",
                    "progress": 0.3,
                    "mode": mode,
                    "model": model_used,
                    "source_path": str(resolved_src),
                    "output_dir": str(out_dir),
                    "stems": [],
                    "error": str(fb_imp).strip() or _ml_install_hint(),
                    "missing_ml": True,
                }
            except Exception as fb_exc:
                _cleanup_empty_dir(out_dir)
                return {
                    "ok": False,
                    "status": "error",
                    "progress": 0.3,
                    "mode": mode,
                    "model": model_used,
                    "source_path": str(resolved_src),
                    "output_dir": str(out_dir),
                    "stems": [],
                    "error": f"Stem separation failed ({exc}; 2-stem fallback failed: {fb_exc})",
                    "missing_ml": False,
                }
        else:
            _cleanup_empty_dir(out_dir)
            return {
                "ok": False,
                "status": "error",
                "progress": 0.3,
                "mode": mode,
                "model": model_used,
                "source_path": str(resolved_src),
                "output_dir": str(out_dir),
                "stems": [],
                "error": f"Stem separation failed: {exc}",
                "missing_ml": False,
            }

    _report(0.85, "running")
    stems = _package_stems(raw_out, mode=mode, clip_label=clip_label)
    if not stems:
        _cleanup_empty_dir(out_dir)
        return {
            "ok": False,
            "status": "error",
            "progress": 0.85,
            "mode": mode,
            "model": model_used,
            "source_path": str(resolved_src),
            "output_dir": str(out_dir),
            "stems": [],
            "error": "Stem separation finished without writing any WAV files.",
            "missing_ml": False,
        }

    _report(1.0, "done")
    result: dict[str, Any] = {
        "ok": True,
        "status": "done",
        "progress": 1.0,
        "mode": mode,
        "model": model_used,
        "source_path": str(resolved_src),
        "output_dir": str(out_dir),
        "stems": stems,
        "error": None,
        "missing_ml": False,
    }
    if fallback_used:
        result["fallback"] = True
    return result


def _cleanup_empty_dir(path: Path) -> None:
    try:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        pass


def _job_snapshot(job: dict[str, Any]) -> dict[str, Any]:
    snap = dict(job)
    snap["stems"] = [dict(s) for s in job.get("stems") or []]
    return snap


def _prune_old_jobs_locked() -> None:
    if len(_JOBS) <= MAX_JOBS:
        return
    finished = [
        (j.get("started_at", 0.0), jid)
        for jid, j in _JOBS.items()
        if j.get("status") in ("done", "error")
    ]
    finished.sort()
    for _, jid in finished[: max(0, len(_JOBS) - MAX_JOBS)]:
        _JOBS.pop(jid, None)


def start_separation_job(
    src_path: str | Path,
    mode: str = "4stem",
    session_dir: str | Path | None = None,
    output_base: str | Path | None = None,
    clip_name: str | None = None,
    sync: bool = False,
) -> dict[str, Any]:
    """Create and run (async background thread or sync) a stem separation job."""
    if mode not in STEM_MODES:
        raise PathValidationError(f"unsupported mode {mode!r}; expected one of {', '.join(STEM_MODES)}")

    sdir = _normalize_session_dir(session_dir=session_dir)
    resolved_src = resolve_audio_path(src_path, session_dir=sdir)
    job_id = secrets.token_hex(8)
    now = time.time()

    job_record: dict[str, Any] = {
        "ok": True,
        "job_id": job_id,
        "status": "queued",
        "progress": 0.0,
        "mode": mode,
        "model": STEM_MODES[mode]["model"],
        "source_path": str(resolved_src),
        "output_dir": None,
        "stems": [],
        "error": None,
        "missing_ml": False,
        "started_at": now,
        "finished_at": None,
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job_record
        _prune_old_jobs_locked()

    def _progress(val: float, state: str) -> None:
        with _JOBS_LOCK:
            cur = _JOBS.get(job_id)
            if cur is not None and cur.get("status") not in ("done", "error"):
                cur["progress"] = val
                cur["status"] = state

    def _worker() -> None:
        with _JOBS_LOCK:
            cur = _JOBS.get(job_id)
            if cur is not None:
                cur["status"] = "running"
                cur["progress"] = max(float(cur.get("progress") or 0.0), 0.1)
        try:
            res = run_separation(
                resolved_src,
                mode=mode,
                session_dir=sdir,
                output_base=output_base,
                clip_name=clip_name,
                progress_cb=_progress,
            )
            with _JOBS_LOCK:
                cur = _JOBS.get(job_id)
                if cur is not None:
                    cur.update(res)
                    cur["job_id"] = job_id
                    cur["finished_at"] = time.time()
        except (Exception, SystemExit) as exc:
            with _JOBS_LOCK:
                cur = _JOBS.get(job_id)
                if cur is not None:
                    cur["ok"] = False
                    cur["status"] = "error"
                    cur["error"] = f"Stem separation error: {exc}"
                    cur["finished_at"] = time.time()

    if sync:
        _worker()
        with _JOBS_LOCK:
            return _job_snapshot(_JOBS[job_id])

    t = threading.Thread(target=_worker, name=f"hypnomix-stems-{job_id[:8]}", daemon=True)
    t.start()
    with _JOBS_LOCK:
        return _job_snapshot(_JOBS[job_id])


def get_job_status(job_id: str) -> dict[str, Any] | None:
    """Return a thread-safe snapshot of a separation job, or None if unknown."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        return _job_snapshot(job) if job is not None else None


def _extract_query_param(path: str, query: dict[str, Any] | None, key: str) -> str:
    val: Any = None
    if isinstance(query, dict) and key in query:
        val = query.get(key)
    elif "?" in path:
        parsed = parse_qs(urlsplit(path).query)
        val = parsed.get(key)
    if isinstance(val, (list, tuple)):
        val = val[0] if val else None
    return str(val).strip() if val is not None else ""


def handle_get(path: str, query: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]] | None:
    """Handle ``GET /api/daw/separate-stems/status?job_id=...`` (and mode metadata)."""
    clean_path = urlsplit(str(path or "")).path

    if clean_path == "/api/daw/separate-stems/status":
        job_id = _extract_query_param(path, query, "job_id") or _extract_query_param(path, query, "job")
        if not job_id:
            return 400, {"ok": False, "error": "missing required query parameter 'job_id'"}
        snap = get_job_status(job_id)
        if snap is None:
            return 404, {"ok": False, "error": f"unknown stem separation job: {job_id}"}
        return 200, snap

    if clean_path == "/api/daw/separate-stems":
        job_id = _extract_query_param(path, query, "job_id") or _extract_query_param(path, query, "job")
        if job_id:
            snap = get_job_status(job_id)
            if snap is None:
                return 404, {"ok": False, "error": f"unknown stem separation job: {job_id}"}
            return 200, snap
        return 200, {
            "ok": True,
            "ml_available": ml_available(),
            "modes": {
                k: {"id": v["id"], "model": v["model"], "label": v["label"], "roles": list(v["roles"])}
                for k, v in STEM_MODES.items()
            },
        }

    return None


def handle_post(
    path: str,
    body: dict[str, Any] | None,
    engine: Any = None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle ``POST /api/daw/separate-stems``."""
    clean_path = urlsplit(str(path or "")).path
    if clean_path != "/api/daw/separate-stems":
        return None

    if body is not None and not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}
    payload = body or {}

    mode_raw = payload.get("mode")
    mode = "4stem" if mode_raw in (None, "") else str(mode_raw).strip().lower()
    if mode not in STEM_MODES:
        return 400, {
            "ok": False,
            "error": f"invalid mode {mode!r}; expected one of: {', '.join(STEM_MODES)}",
        }

    raw_path = payload.get("path")
    session_dir_raw = payload.get("session_dir")
    output_base_raw = payload.get("output_dir") or payload.get("output_base")
    clip_name = payload.get("clip_name")
    sync = bool(payload.get("sync", False))

    try:
        sdir = _normalize_session_dir(session_dir=session_dir_raw, engine=engine)
        resolved_src = resolve_audio_path(raw_path, session_dir=sdir, engine=engine)
        # Validate output_base up front so traversal returns HTTP 400 cleanly.
        if output_base_raw is not None:
            _infer_output_base(resolved_src, session_dir=sdir, output_base=output_base_raw)
    except PathValidationError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except AudioNotFoundError as exc:
        return 404, {"ok": False, "error": str(exc)}
    except OSError as exc:
        return 400, {"ok": False, "error": str(exc)}

    try:
        job = start_separation_job(
            resolved_src,
            mode=mode,
            session_dir=sdir,
            output_base=output_base_raw,
            clip_name=str(clip_name).strip() if isinstance(clip_name, str) and clip_name.strip() else None,
            sync=sync,
        )
        return 200, job
    except PathValidationError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except AudioNotFoundError as exc:
        return 404, {"ok": False, "error": str(exc)}
    except Exception as exc:
        # Never leak an unhandled 500 for separation failures.
        return 200, {
            "ok": False,
            "status": "error",
            "progress": 0.0,
            "mode": mode,
            "stems": [],
            "error": f"Stem separation could not start: {exc}",
        }
