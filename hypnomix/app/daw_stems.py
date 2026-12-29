"""HypnoDAW · 1-Click In-Timeline AI Stem Separation backend.

Provides HTTP handlers for ``POST /api/daw/separate-stems`` and
``GET /api/daw/separate-stems/status?job_id=...`` so an audio clip on the
timeline can be split into non-destructive WAV stems (4-stem, 6-stem, or
Vocals/Instrumental) without ever modifying or overwriting the source audio.

A running split can be stopped with ``POST /api/daw/separate-stems/cancel``
(also ``POST /api/daw/stems/cancel``) and ``{"job_id": ...}``, and every split
has a safety time limit (``HYPNOMIX_STEMS_TIMEOUT_S``, default 45 minutes), so
a model that hangs (an older Intel Mac, a stuck download) never leaves the user
waiting forever. The job is finished as an error at once; the model's thread is
told to stop and removes whatever it wrote when it next gets a say.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import math
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

# numpy is imported inside the WAV helpers below: only the vocals fallback
# mixes stems, so importing this module (and polling job status) stays light.

# Canonical stem modes, roles, model identifiers, and UI labels.
STEM_MODES: dict[str, dict[str, Any]] = {
    "4stem": {
        "id": "4stem",
        "model": "htdemucs",
        "label": "4-Stem (Drums / Bass / Vocals / Other)",
        "roles": ("drums", "bass", "vocals", "other"),
        "stage": 1,
        "cascade_from": None,
        "stage1_role": None,
    },
    "6stem": {
        "id": "6stem",
        "model": "htdemucs_6s",
        "label": "6-Stem (+Guitar / Piano)",
        "roles": ("drums", "bass", "vocals", "guitar", "piano", "other"),
        "stage": 1,
        "cascade_from": None,
        "stage1_role": None,
    },
    "vocals": {
        "id": "vocals",
        "model": "bs_roformer",
        "label": "Vocals / Instrumental",
        "roles": ("vocals", "instrumental"),
        "stage": 1,
        "cascade_from": None,
        "stage1_role": None,
    },
    "drum_explode": {
        "id": "drum_explode",
        "model": "MDX23C-DrumSep",
        "checkpoint": "MDX23C-DrumSep-aufr33-jarredou.ckpt",
        "label": "Explode Drums (Kick / Snare / Toms / Hi-Hat / Crash / Ride)",
        "roles": ("kick", "snare", "toms", "hihat", "crash", "ride"),
        "stage": 2,
        "cascade_from": "4stem",
        "stage1_role": "drums",
    },
    "vocal_split": {
        "id": "vocal_split",
        "model": "Mel-Band-Roformer Karaoke",
        "checkpoint": "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt",
        "label": "Split Vocals (Lead Vocal / Backing Vocals)",
        "roles": ("lead_vocal", "backing_vocals"),
        "stage": 2,
        "cascade_from": "vocals",
        "stage1_role": "vocals",
    },
    "de_reverb": {
        "id": "de_reverb",
        "model": "UVR De-Reverb",
        "checkpoint": "Reverb_HQ_By_FoxJoy.onnx",
        "label": "Remove Room Reverb (Dry Vocal / Room)",
        "roles": ("dry_vocal", "room"),
        "stage": 2,
        "cascade_from": "vocals",
        "stage1_role": "vocals",
    },
    "fission_fast": {
        "id": "fission_fast",
        "model": "stem-fission-v1-Small",
        "label": "Stem Fission Fast — 4 Stems, MIT",
        "roles": ("drums", "bass", "vocals", "other"),
        "stage": 1,
        "cascade_from": None,
        "stage1_role": None,
        "backend": "stem-fission",
    },
    "fission_studio": {
        "id": "fission_studio",
        "model": "stem-fission-v1-Large",
        "label": "Stem Fission Studio — 4 Stems, MIT",
        "roles": ("drums", "bass", "vocals", "other"),
        "stage": 1,
        "cascade_from": None,
        "stage1_role": None,
        "backend": "stem-fission",
    },
    "fission_dereverb": {
        "id": "fission_dereverb",
        "model": "stem-fission-dereverb-v1-Large",
        "checkpoint": "dereverb-v1-Large",
        "label": "Vocal De-Reverb (Stem Fission, MIT)",
        "roles": ("dry_vocal", "room"),
        "stage": 2,
        "cascade_from": "vocals",
        "stage1_role": "vocals",
        "backend": "stem-fission",
    },
}

_STEM_FISSION_MODES: frozenset[str] = frozenset({"fission_fast", "fission_studio", "fission_dereverb"})
_FISSION_DOWNLOAD: dict[str, str] = {
    "fission_fast": "v1-Small (~1.8 GB, 4 GB VRAM)",
    "fission_studio": "v1-Large (~4.1 GB, 7 GB VRAM)",
    "fission_dereverb": "dereverb-v1-Large (~3.6 GB)",
}

STAGE2_CHECKPOINTS: dict[str, str] = {
    k: str(v["checkpoint"]) for k, v in STEM_MODES.items() if v.get("checkpoint")
}

STEM_COLORS: dict[str, str] = {
    "drums": "#e05a54",
    "bass": "#56a6cf",
    "vocals": "#cf72b2",
    "guitar": "#de9b52",
    "piano": "#8578de",
    "other": "#56b986",
    "instrumental": "#4fb3a9",
    "kick": "#d94841",
    "snare": "#ea7a47",
    "toms": "#d99f41",
    "hihat": "#e8c547",
    "crash": "#f0a360",
    "ride": "#c9884f",
    "lead_vocal": "#cf72b2",
    "backing_vocals": "#a678de",
    "dry_vocal": "#cf72b2",
    "room": "#6b8fa8",
}

ROLE_LABELS: dict[str, str] = {
    "drums": "Drums",
    "bass": "Bass",
    "vocals": "Vocals",
    "guitar": "Guitar",
    "piano": "Piano",
    "other": "Other",
    "instrumental": "Instrumental",
    "kick": "Kick",
    "snare": "Snare",
    "toms": "Toms",
    "hihat": "Hi-Hat",
    "crash": "Crash",
    "ride": "Ride",
    "lead_vocal": "Lead Vocal",
    "backing_vocals": "Backing Vocals",
    "dry_vocal": "Dry Vocal",
    "room": "Room",
}

_ROLE_ALIASES: dict[str, str] = {
    "drum": "drums",
    "drums": "drums",
    "bass": "bass",
    "lead vocal": "lead_vocal",
    "lead_vocal": "lead_vocal",
    "lead vocals": "lead_vocal",
    "lead": "lead_vocal",
    "backing vocal": "backing_vocals",
    "backing vocals": "backing_vocals",
    "backing_vocals": "backing_vocals",
    "backing": "backing_vocals",
    "karaoke": "backing_vocals",
    "harmonies": "backing_vocals",
    "harmony": "backing_vocals",
    "dry vocal": "dry_vocal",
    "dry_vocal": "dry_vocal",
    "no reverb": "dry_vocal",
    "no_reverb": "dry_vocal",
    "noreverb": "dry_vocal",
    "no echo": "dry_vocal",
    "no_echo": "dry_vocal",
    "dry": "dry_vocal",
    "reverb": "room",
    "room": "room",
    "echo": "room",
    "wet": "room",
    "kick": "kick",
    "bd": "kick",
    "snare": "snare",
    "sd": "snare",
    "toms": "toms",
    "tom": "toms",
    "hi hat": "hihat",
    "hi-hat": "hihat",
    "hihat": "hihat",
    "hh": "hihat",
    "crash": "crash",
    "ride": "ride",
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

_SORTED_ROLE_ALIASES: tuple[tuple[str, str], ...] = tuple(
    sorted(_ROLE_ALIASES.items(), key=lambda kv: -len(kv[0]))
)

AUDIO_EXTENSIONS: frozenset[str] = frozenset({
    ".wav", ".wave", ".bwf",
    ".aif", ".aiff", ".aifc",
    ".flac", ".mp3", ".ogg", ".oga",
    ".m4a", ".opus", ".caf", ".w64", ".rf64",
})

MAX_PATH_LEN = 4096
MAX_JOBS = 64

# Safety time limit for one split (seconds). Demucs on an older Intel Mac takes
# a few minutes per song; 45 minutes means something is stuck.
DEFAULT_TIMEOUT_S = 45 * 60.0
MIN_TIMEOUT_S = 1.0
MAX_TIMEOUT_S = 6 * 3600.0
CANCELLED_MESSAGE = "Stem separation was cancelled."

_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
# job id -> the stop signal its worker checks between steps (never in a snapshot)
_CANCEL_EVENTS: dict[str, threading.Event] = {}


def separation_timeout_s(raw: Any = None) -> float:
    """The time limit for one split: `raw` if given, else HYPNOMIX_STEMS_TIMEOUT_S, else the default; clamped."""
    if raw is None:
        raw = os.environ.get("HYPNOMIX_STEMS_TIMEOUT_S")
    try:
        val = float(raw) if raw not in (None, "") else DEFAULT_TIMEOUT_S
    except (TypeError, ValueError):
        val = DEFAULT_TIMEOUT_S
    if val != val or val <= 0:  # NaN or nonsense: the default
        val = DEFAULT_TIMEOUT_S
    return max(MIN_TIMEOUT_S, min(MAX_TIMEOUT_S, val))


def _timeout_message(timeout_s: float) -> str:
    if timeout_s >= 60:
        mins = int(round(timeout_s / 60.0))
        span = f"{mins} minute{'s' if mins != 1 else ''}"
    else:
        span = f"{int(round(timeout_s))} seconds"
    return (f"Stem separation took longer than {span} and was stopped. "
            "Try a shorter clip or the Vocals / Instrumental mode.")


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


def _expand(raw: str, field: str) -> Path:
    """`raw` as a Path with `~` expanded; "~name" for a user this computer
    does not have is a bad request (400), not a server error."""
    try:
        return Path(raw).expanduser()
    except RuntimeError as exc:
        raise PathValidationError(f"invalid {field}: {exc}") from None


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
    p = _expand(raw_str, "session_dir")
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
    expanded = _expand(raw_str, "path")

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
            return _expand(ob_str, "output_base").resolve()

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


# What says that a file is a separated stem: a note the split itself writes next to its files, not a guess from words in a
# path. A folder from before the note existed is still known by the shape build_output_dir gives it.
STEM_MARKER = ".separated_stem.json"
SOURCE_COPY_PREFIX = "_source_original"            # the person's own recording, kept next to its stems
_STEM_FOLDER_RE = re.compile(
    r"_(?:" + "|".join(sorted(map(re.escape, STEM_MODES), key=len, reverse=True))
    + r"|drums|htdemucs(?:_ft|_6s)?)_[0-9a-f]{8}(?:[0-9a-f]{8})?$", re.I)
# Folders the separation tools make themselves (Demucs writes separated/<model>/<song>/). Whole names only.
SEPARATOR_FOLDERS = frozenset({
    "separated", "demucs", "htdemucs", "htdemucs_ft", "htdemucs_6s", "hdemucs_mmi", "mdx", "mdx_q", "mdx_extra",
    "mdx_extra_q", "spleeter", "deep_stems", "separated_stems", "stem_split", "stems_split", "stems_out",
})


# In a stem folder only while it is being written, with the number of the program that writes it. A folder that still has it
# when that program is gone (the power went, the app was closed by force) holds half files, and is removed at the next look.
UNFINISHED_MARKER = ".hypnomix-unfinished"


def sweep_unfinished(stems_root: Path) -> int:
    """Remove the stem folders in `stems_root` that a program which is gone was still writing. Returns how many."""
    from hypnomix.app.guided_hooks import pid_alive

    gone = 0
    try:
        folders = [d for d in stems_root.iterdir() if _STEM_FOLDER_RE.search(d.name) and not d.is_symlink()]
    except OSError:
        return 0
    for d in folders:
        note = d / UNFINISHED_MARKER
        if not note.is_file() or (d / STEM_MARKER).exists():
            continue
        try:
            pid = note.read_text(encoding="utf-8").strip()
            if not pid or pid_alive(pid):
                continue
        except (OSError, ValueError):
            continue
        _cleanup_failed_dir(d, True)
        gone += not d.exists()
    return gone


def stop_all(wait_s: float = 5.0) -> None:
    """The app is closing: stop every split and give each a moment to remove its half files."""
    with _JOBS_LOCK:
        ids = list(_CANCEL_EVENTS)
    for jid in ids:
        cancel_job(jid)
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        with _JOBS_LOCK:
            if not any(jid in _CANCEL_EVENTS for jid in ids):
                return
        time.sleep(0.05)


def write_stem_marker(out_dir: Path, mode: str, model: str, stems: list[dict[str, Any]]) -> None:
    """Note in the stem folder which of its files are separated stems. The split stands even if this cannot be written."""
    doc = {"format": "hypnomix-separated-stem", "version": 1, "mode": mode, "model": model,
           "files": [Path(str(st["path"])).name for st in stems if st.get("path")]}
    try:
        (Path(out_dir) / STEM_MARKER).write_text(json.dumps(doc, indent=1), encoding="utf-8")
    except OSError:
        pass


def _marked_files(folder: Path) -> list[str]:
    """The file names a stem folder's note lists ([] without a readable note)."""
    try:
        doc = json.loads((folder / STEM_MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    files = doc.get("files") if isinstance(doc, dict) else None
    return [f for f in files if isinstance(f, str)] if isinstance(files, list) else []


def _wav_shape(path: Path) -> tuple[float, int] | None:
    try:
        import soundfile as sf
        info = sf.info(str(path))
        return (info.frames / info.samplerate, int(info.samplerate)) if info.samplerate else None
    except Exception:
        return None


def _imported_copy_of(path: Path) -> str:
    """The stem that this file inside a session's interchange/ folder is the engine's copy of, or "". The engine copies
    what it imports, so the copy has the stem's name (with "-1" or "%L" behind it) and its length, but not its folder."""
    low = [part.lower() for part in path.parts]
    if "interchange" not in low[1:]:
        return ""
    stems_root = Path(*path.parts[:low.index("interchange", 1)]) / "stems"
    base = re.sub(r"(?:%[a-z0-9]+|-\d+)+$", "", path.stem, flags=re.I).casefold()
    shape = None
    try:
        folders = [d for d in stems_root.iterdir() if d.is_dir()]
    except OSError:
        return ""
    for folder in folders:
        for name in _marked_files(folder):
            if Path(name).stem.casefold() != base:
                continue
            shape = shape or _wav_shape(path)
            stem = _wav_shape(folder / Path(name).name)
            if shape and stem and abs(shape[0] - stem[0]) < 0.05:
                return name
    return ""


def separated_stem_reason(path: str | Path) -> str:
    """Why this file is a separated stem, or "" when nothing says so."""
    given = Path(str(path)).expanduser()
    try:
        real = given.resolve()
    except (OSError, RuntimeError):
        real = given
    for p in dict.fromkeys((given, real)):
        if p.name in _marked_files(p.parent):
            return "HypnoMix separated it from a song (its stem folder says so)"
        if p.name.startswith(SOURCE_COPY_PREFIX):
            continue
        if p.parent.parent.name.lower() == "stems" and _STEM_FOLDER_RE.search(p.parent.name):
            return "it is in a folder of stems that HypnoMix separated"
        for part in p.parts[:-1]:
            if re.sub(r"[ -]+", "_", part.lower()) in SEPARATOR_FOLDERS:
                return f"the path is inside a separated-stems folder ('{part}')"
    name = _imported_copy_of(real)
    return f"it is the session's copy of the separated stem '{name}'" if name else ""


def cow_copy_audio(src: str | Path, dst: str | Path) -> str:
    """Copy an audio file using zero-byte CoW clone (APFS/reflink) when available, else copy2."""
    src_p = Path(src)
    dst_p = Path(dst)
    try:
        from hypnomix.core.cow import clone_or_copy
        return clone_or_copy(src_p, dst_p)
    except Exception:
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src_p), str(dst_p))
        return "copied"


def _normalize_role(raw_name: str, mode: str | None = None) -> str:
    key = re.sub(r"[^a-z0-9_ ]+", " ", str(raw_name or "").strip().lower()).strip()
    key = re.sub(r"\s+", " ", key)
    # Mode-aware disambiguation for Stage 2 UVR models (which often output Vocals / Instrumental)
    if mode == "vocal_split":
        if key in ("vocals", "vocal", "lead", "lead vocal", "lead_vocal", "lead vocals"):
            return "lead_vocal"
        if key in ("instrumental", "inst", "no vocals", "no_vocals", "backing", "backing vocals", "backing_vocals", "karaoke"):
            return "backing_vocals"
    elif mode in ("de_reverb", "fission_dereverb"):
        if key in ("no reverb", "no_reverb", "noreverb", "dry", "dry vocal", "dry_vocal", "vocals", "vocal"):
            return "dry_vocal"
        if key in ("reverb", "room", "wet", "echo", "instrumental"):
            return "room"
    if key in _ROLE_ALIASES:
        return _ROLE_ALIASES[key]
    for alias, canon in _SORTED_ROLE_ALIASES:
        if alias in key:
            return canon
    return key.replace(" ", "_") or "other"


# What the second step downloads the first time it runs (MODELS in hypnomix.ears.separate)
_STAGE2_DOWNLOAD = {"drum_explode": "440 MB", "vocal_split": "910 MB", "de_reverb": "70 MB"}


def missing_extra_message(mode: str) -> str:
    """Which free extra a split needs, by the name it has in Setup, and how big it is."""
    from hypnomix import extras

    if mode in _STEM_FISSION_MODES:
        model_note = _FISSION_DOWNLOAD[mode]
        if sys.version_info < (3, 11):
            return (
                f"This split needs Meta Stem Fission ({model_note}), which requires Python 3.11 or newer. "
                "You find it in Setup → Extras → Stem Fission in the HypnoDAW / HypnoMix installer. "
                "Your song was not changed."
            )
        return (
            f"This split needs a free extra: “{extras.EXTRAS['stem_fission']['title']}” "
            f"(Python 3.11+; downloads {model_note} on first use). "
            "You find it in Setup → Extras → Stem Fission. Your song was not changed."
        )

    deep = mode in _STAGE2_DOWNLOAD
    name = "ml" if deep or not extras._extra_support("stems_native")[0] else "stems_native"
    size = extras.EXTRAS[name]["size"].split(" (")[0].split(",")[0]
    first = f", plus a {_STAGE2_DOWNLOAD[mode]} model the first time" if deep else ""
    return (f"This split needs a free extra: “{extras.EXTRAS[name]['title']}” ({size}{first}). "
            "You find it in Setup → Extras. Your song was not changed.")


# The Studio page asks which splitter is installed on every status poll. The answer is kept for
# BACKEND_CACHE_S at most, and dropped at once when anything that could change it does: a setting,
# or a folder where the splitter, its models or Python packages are installed.
BACKEND_CACHE_S = 2.0
_BACKEND_ENV = (
    "HYPNOMIX_STEMS_BIN", "HYPNOMIX_STEMS_MODELS_DIR", "HYPNOMIX_STEMS_BACKEND",
    "HYPNOMIX_STEM_FISSION_MODELS_DIR", "HYPNOMIX_STEM_FISSION_BIN", "HYPNOMIX_HOME", "HOME", "PATH",
)
_backend_cache: dict[str | None, tuple[float, tuple[Any, ...], str]] = {}


def _mtime_ns(path: Any) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except (OSError, ValueError, TypeError):
        return 0


def _backend_signature(ears_separate: Any) -> tuple[Any, ...]:
    """Everything the installed splitter depends on, cheap enough to compare on every poll."""
    try:
        models, home = ears_separate.native_models_dir(), ears_separate._hypnomix_home()
        folders = (_mtime_ns(models), _mtime_ns(home / "bin"), _mtime_ns(os.environ.get("HYPNOMIX_STEMS_BIN") or home))
    except Exception:
        folders = ()
    return (
        tuple(map(os.environ.get, _BACKEND_ENV)),
        folders,
        tuple(map(_mtime_ns, sys.path)),
        # The functions themselves, so a replaced one is never answered from the old one's result
        getattr(ears_separate, "native_available", None),
        getattr(ears_separate, "stem_fission_available", None),
        importlib.util.find_spec,
    )


def clear_backend_cache() -> None:
    """Forget which splitter was found (after an install, or in tests)."""
    _backend_cache.clear()


def active_backend(mode: str | None = None, *, fresh: bool = False) -> str:
    """Return the active stem separation backend: 'stems.cpp', 'audio-separator', 'stem-fission', or 'none'.

    ``fresh=True`` looks again instead of using the answer kept from the last couple of seconds.
    """
    try:
        from hypnomix.ears import separate as ears_separate
    except Exception:
        return _detect_backend(mode)
    now = time.monotonic()
    signature = _backend_signature(ears_separate)
    kept = _backend_cache.get(mode)
    if kept is not None:
        if not fresh and now - kept[0] < BACKEND_CACHE_S and kept[1] == signature:
            return kept[2]
        if kept[1] != signature:
            importlib.invalidate_caches()   # a package installed a moment ago must be seen now
    found = _detect_backend(mode)
    _backend_cache[mode] = (now, signature, found)
    return found


def _detect_backend(mode: str | None = None) -> str:
    try:
        from hypnomix.ears import separate as ears_separate
        if mode in _STEM_FISSION_MODES:
            if callable(getattr(ears_separate, "stem_fission_available", None)) and ears_separate.stem_fission_available():
                return "stem-fission"
            return "none"
        if callable(getattr(ears_separate, "native_available", None)) and ears_separate.native_available(mode):
            return "stems.cpp"
    except Exception:
        pass
    try:
        if (
            importlib.util.find_spec("audio_separator") is not None
            or importlib.util.find_spec("demucs") is not None
        ):
            return "audio-separator"
    except Exception:
        pass
    if mode is None:
        try:
            from hypnomix.ears import separate as ears_separate
            if callable(getattr(ears_separate, "stem_fission_available", None)) and ears_separate.stem_fission_available():
                return "stem-fission"
        except Exception:
            pass
    return "none"


def ml_available() -> bool:
    """Return True if native stems.cpp or Python audio_separator/demucs is available."""
    return active_backend() != "none"


def _read_wav_float(path: Path) -> tuple[np.ndarray, int, int, int]:
    """Read PCM WAV as float64 array shaped (frames, channels) in [-1, 1]."""
    import numpy as np

    try:
        with wave.open(str(path), "rb") as wf:
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())
    except (wave.Error, EOFError):
        # Separation models often write 32-bit float WAVs, which the wave
        # module cannot read; soundfile (installed with the ML extra) can.
        import soundfile as sf

        data, sr = sf.read(str(path), dtype="float64", always_2d=True)
        data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
        return data, int(sr), int(data.shape[1]), 4
    nch = max(1, int(nch))
    frame_bytes = max(1, sw) * nch
    if len(raw) % frame_bytes:
        raw = raw[: len(raw) - (len(raw) % frame_bytes)]  # truncated file: drop the partial frame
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
    import numpy as np

    arr = np.clip(np.nan_to_num(np.asarray(data, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0), -1.0, 1.0)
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
    import numpy as np

    arrays: list[np.ndarray] = []
    sr_ref = 44100
    nch_ref = 1
    sw_ref = 2
    for idx, wp in enumerate(wav_paths):
        arr, sr, nch, sw = _read_wav_float(wp)
        if idx == 0:
            sr_ref, nch_ref, sw_ref = sr, nch, sw
        if arr.shape[1] < nch_ref:
            # Pad with copies of the first channel up to the reference count
            # (np.repeat would give 2 x 2 = 4 channels for a stereo stem).
            arr = np.concatenate([arr] + [arr[:, :1]] * (nch_ref - arr.shape[1]), axis=1)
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
    companion_outputs: dict[str, str | Path] | None = None,
) -> list[dict[str, Any]]:
    """Normalize backend stem outputs into ordered UI/API stem entries."""
    by_role: dict[str, Path] = {}
    for raw_key, raw_p in (raw_outputs or {}).items():
        p = Path(raw_p)
        if not p.is_file():
            continue
        role = _normalize_role(raw_key or p.stem, mode=mode)
        if role not in by_role:
            by_role[role] = p.resolve()
    for comp_role, comp_p in (companion_outputs or {}).items():
        p = Path(comp_p)
        if not p.is_file():
            continue
        role = _normalize_role(comp_role, mode=None)
        if role not in by_role:
            by_role[role] = p.resolve()

    ordered_roles = list(STEM_MODES[mode]["roles"])
    extra_roles = sorted(r for r in by_role if r not in ordered_roles)

    stems: list[dict[str, Any]] = []
    for role in ordered_roles + extra_roles:
        p = by_role.get(role)
        if p is None:
            continue
        role_label = ROLE_LABELS.get(role, role.replace("_", " ").title())
        stems.append({
            "role": role,
            "label": role_label,
            "name": f"{clip_label} · {role_label}" if clip_label else role_label,
            "path": str(p),
            "color": STEM_COLORS.get(role, "#56b986"),
        })
    return stems


def _call_separate_to(
    src_str: str,
    dest_str: str,
    target_mode: str,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
    stems: list[str] | None = None,
) -> dict[str, Any]:
    """Run one model through hypnomix.ears.separate, which picks the native, Stem Fission, or Python runner."""
    from hypnomix.ears import separate as ears_separate

    kwargs: dict[str, Any] = {
        "model": target_mode,
        "cancel_event": cancel_event,
        "progress_cb": progress_cb,
    }
    if stems is not None:
        kwargs["stems"] = stems
    try:
        return ears_separate.separate_to(src_str, dest_str, **kwargs)
    except TypeError as exc:
        # Only for older callables taking (src, dest, model=...): a TypeError from inside a model is a
        # real failure and must not start the whole split again.
        if "unexpected keyword argument" not in str(exc):
            raise
        return ears_separate.separate_to(src_str, dest_str, model=target_mode)


def _stage2_unavailable_reason(mode: str) -> str | None:
    """Why the second-step model for `mode` cannot run on this computer, or None when it can.

    A quick look-up only (no model is loaded or downloaded), so a two-step split that could never
    finish is refused at once instead of after minutes of first-step work.
    """
    from hypnomix.ears import separate as ears_separate

    if ears_separate.runner_available(mode):
        return None
    if mode in _STEM_FISSION_MODES:
        return missing_extra_message(mode)
    if ears_separate.python_runner_installed():
        return (
            f"{STEM_MODES[mode]['label']} is switched off on this computer: a setting (HYPNOMIX_STEMS_BACKEND) allows "
            "only the built-in splitter. Remove that setting, or set it to auto, and try again — no files were changed."
        )
    return missing_extra_message(mode)


def _run_stage2_audio_separator(
    src_str: str,
    dest_str: str,
    target_mode: str,
    cancel_event: threading.Event | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
) -> dict[str, Path]:
    """Run a second-step model (registered in hypnomix.ears.separate.STAGE2_MODELS) and give its files
    readable names (Kick.wav, Lead_Vocal.wav, ...). Returns {role: path}.

    Stops with a RuntimeError when `cancel_event` is set before, during or after the model runs.
    """
    if target_mode not in STAGE2_CHECKPOINTS:
        raise ValueError(f"{target_mode!r} is not a second-step stem mode")

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError(CANCELLED_MESSAGE)

    _check_cancel()
    raw = _call_separate_to(src_str, dest_str, target_mode, cancel_event=cancel_event, progress_cb=progress_cb)
    _check_cancel()

    dest = Path(dest_str)
    out: dict[str, Path] = {}
    for raw_tag, raw_path in (raw or {}).items():
        p = Path(raw_path)
        role = _normalize_role(raw_tag, mode=target_mode)
        if role in out or not p.is_file():
            continue
        nice_name = ROLE_LABELS.get(role, str(raw_tag).capitalize()).replace(" ", "_")
        target = dest / f"{nice_name}{p.suffix or '.wav'}"
        if target != p and (not target.exists() or os.path.samefile(p, target)):
            p.replace(target)
            p = target
        out[role] = p
    return out


def _number_field(val: Any, field: str) -> float | None:
    """A time in seconds from a request, or None when it was not given."""
    if val is None or val == "":
        return None
    try:
        num = float(val) if not isinstance(val, bool) else float("nan")
    except (TypeError, ValueError):
        num = float("nan")
    if not math.isfinite(num) or num < 0:
        raise PathValidationError(f"{field} must be a number of seconds, 0 or more")
    return num


def _write_clip_excerpt(
    sources: list[Path],
    offset_s: float,
    length_s: float | None,
    folder: Path,
) -> Path | None:
    """Copy only the part of the file a clip plays into `folder`, so the stems line up with a trimmed clip.

    `sources` is one file, or the two mono files of an imported stereo clip (written as one stereo file).
    Returns None when the clip plays its whole file: that file is then read as it is.
    """
    import numpy as np
    import soundfile as sf

    try:
        infos = [sf.info(str(p)) for p in sources]
    except Exception:
        if len(sources) == 1 and offset_s <= 0.001:
            return None                       # a format only the splitter itself can read: it gets the whole file
        raise RuntimeError(f"the clip's audio file could not be read ({sources[0].name})") from None
    if len(sources) > 1 and (len({i.samplerate for i in infos}) > 1 or any(i.channels != 1 for i in infos)):
        sources, infos = sources[:1], infos[:1]          # not a left and right pair after all
    sr = infos[0].samplerate
    total = min(i.frames for i in infos)
    start = int(round(offset_s * sr))
    if start >= total:
        raise RuntimeError("the clip starts after the end of its audio file")
    frames = total - start if length_s is None else min(total - start, int(round(length_s * sr)))
    if frames <= 0:
        raise RuntimeError("the clip has no length")
    if len(sources) == 1 and start <= 0.001 * sr and total - start - frames <= 0.05 * sr:
        return None

    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{sources[0].stem}.wav"
    subtype = infos[0].subtype if infos[0].subtype in ("PCM_16", "PCM_24", "FLOAT") else "FLOAT"
    readers = []
    try:
        for p in sources:                     # opened one by one inside the try: a second file that fails to open
            readers.append(sf.SoundFile(str(p)))   # never leaves the first one open (and locked, on Windows)
        channels = len(readers) if len(readers) > 1 else infos[0].channels
        with sf.SoundFile(str(dest), "w", samplerate=sr, channels=channels, subtype=subtype, format="WAV") as out:
            for r in readers:
                r.seek(start)
            left = frames
            while left > 0:
                blocks = [r.read(min(left, 1 << 18), dtype="float32", always_2d=True) for r in readers]
                got = min(len(b) for b in blocks)
                if got == 0:
                    break
                out.write(np.concatenate([b[:got] for b in blocks], axis=1))
                left -= got
    finally:
        for r in readers:
            r.close()
    return dest


def run_separation(
    src_path: str | Path,
    mode: str = "4stem",
    session_dir: str | Path | None = None,
    output_base: str | Path | None = None,
    clip_name: str | None = None,
    progress_cb: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    skip_stage1: bool = False,
    include_companion_stems: bool = False,
    preserve_source_copy: bool = False,
    clip_part: dict[str, Any] | None = None,
    stems: list[str] | None = None,
) -> dict[str, Any]:
    """Synchronously run AI stem separation (single-stage or 2-stage cascade) into a new non-destructive folder.

    Never overwrites or modifies the original human audio file. Never raises for missing ML extras
    or runtime model failures; instead returns a clean dict with ``status == "error"`` and a
    plain-English ``error`` message. When `cancel_event` is set (the user cancelled, or the time
    limit ran out) the run stops at its next step, removes the folder it made and returns a
    ``cancelled`` error.

    `clip_part` names the part of the file to split, for a trimmed clip or one kept as two mono files:
    ``{"paths": [Path, ...], "offset_s": float, "length_s": float | None}``.
    """
    if mode not in STEM_MODES:
        raise ValueError(f"unsupported stem mode {mode!r}; expected one of {tuple(STEM_MODES)}")

    mode_spec = STEM_MODES[mode]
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

    model_used = mode_spec["model"]
    fallback_used = False
    cascade_from: str | None = mode_spec.get("cascade_from")
    stage1_role: str | None = mode_spec.get("stage1_role")
    is_cascade = bool(cascade_from and stage1_role and not skip_stage1)
    stages_run: list[str] = []

    new_parents: list[Path] = []               # the folders above out_dir (``stems/``) that this run makes

    def _stopped() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    def _cancelled(progress: float, created: bool) -> dict[str, Any]:
        if created:
            _cleanup_failed_dir(out_dir, True, new_parents)
        return {
            "ok": False,
            "status": "error",
            "progress": progress,
            "mode": mode,
            "model": model_used,
            "source_path": str(resolved_src),
            "output_dir": str(out_dir),
            "stems": [],
            "error": CANCELLED_MESSAGE,
            "missing_ml": False,
            "cancelled": True,
        }

    if _stopped():
        return _cancelled(0.0, False)
    _report(0.15, "running")

    try:
        from hypnomix.ears import separate as _ears_separate  # noqa: F401  (is it there at all?)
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
            "error": missing_extra_message(mode),
            "missing_ml": True,
        }

    if _stopped():
        return _cancelled(0.15, False)

    # A two-step split is only started when its second step can run.
    if mode_spec.get("stage") == 2:
        unavailable = _stage2_unavailable_reason(mode)
        if unavailable:
            return {
                "ok": False,
                "status": "error",
                "progress": 0.15,
                "mode": mode,
                "model": model_used,
                "source_path": str(resolved_src),
                "output_dir": str(out_dir),
                "stems": [],
                "error": unavailable,
                "missing_ml": True,
            }

    # Only a folder this call created may be removed again after a failure.
    created_here = not out_dir.exists()
    new_parents.extend(p for p in out_dir.parents if not p.exists())
    sweep_unfinished(out_dir.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    unfinished = out_dir / UNFINISHED_MARKER
    if created_here:
        try:
            unfinished.write_text(str(os.getpid()), encoding="utf-8")
        except OSError:
            pass
    _report(0.3, "running")

    def _within(lo: float, hi: float) -> Callable[[float, str], None]:
        """Show a runner's own 0.30-0.85 progress as lo-hi, so the bar never jumps back between the two steps."""
        def _cb(val: float, state: str = "running") -> None:
            frac = max(0.0, min(1.0, (float(val) - 0.30) / 0.55))
            _report(lo + (hi - lo) * frac, state)
        return _cb

    stage1_progress = _within(0.32, 0.58) if is_cascade else _report
    stage2_progress = _within(0.58, 0.85) if is_cascade else _report

    def _call_separate(
        src_str: str,
        dest_str: str,
        target_mode: str,
        target_stems: list[str] | None = None,
    ) -> dict[str, Any]:
        if target_mode in STAGE2_CHECKPOINTS:
            return _run_stage2_audio_separator(
                src_str, dest_str, target_mode, cancel_event=cancel_event, progress_cb=stage2_progress)
        return _call_separate_to(
            src_str,
            dest_str,
            target_mode,
            cancel_event=cancel_event,
            progress_cb=stage1_progress,
            stems=target_stems,
        )

    def _run_vocals_with_fallback(src_str: str, dest_dir: Path) -> tuple[dict[str, Any], bool]:
        """Run vocals separation with automatic 4-stem + mixdown fallback."""
        try:
            return _call_separate(src_str, str(dest_dir), "vocals"), False
        except ImportError:
            raise
        except Exception as exc:
            if _stopped():
                raise
            _report(0.45, "running")
            if created_here:                   # never clear a folder that was there before this run
                _clear_dir_files(dest_dir)
            four_out = _call_separate(src_str, str(dest_dir), "4stem")
            norm_map = {_normalize_role(k): Path(v) for k, v in (four_out or {}).items() if Path(v).is_file()}
            vocal_wav = norm_map.get("vocals")
            inst_wav = norm_map.get("instrumental")
            non_vocals = [p for role, p in norm_map.items() if role != "vocals"]
            if inst_wav is None and non_vocals:
                inst_wav = _mix_wav_stems(non_vocals, dest_dir / "Instrumental.wav")
            fb_out: dict[str, Any] = {}
            if vocal_wav is not None:
                fb_out["Vocals"] = vocal_wav
            if inst_wav is not None:
                fb_out["Instrumental"] = inst_wav
            if not fb_out:
                raise RuntimeError(f"2-stem fallback produced no audio stems (after: {exc})") from exc
            return fb_out, True

    backend_used = active_backend(mode if not is_cascade else cascade_from, fresh=True)
    if mode in _STEM_FISSION_MODES:
        backend_used = "stem-fission"
    elif backend_used == "stems.cpp" and mode == "vocals":
        model_used = "mel_band_roformer_kim"

    raw_out: dict[str, Any] = {}
    stage1_dir: Path | None = None
    excerpt_dir: Path | None = None
    split_src = resolved_src
    companion_outputs: dict[str, Path] = {}
    cow_ops: list[str] = []

    try:
        if clip_part:
            excerpt_dir = Path(tempfile.mkdtemp(prefix="hypnomix-work-", dir=str(out_dir)))
            split_src = _write_clip_excerpt(
                list(clip_part.get("paths") or [resolved_src]),
                float(clip_part.get("offset_s") or 0.0),
                clip_part.get("length_s"),
                excerpt_dir,
            ) or resolved_src
        if is_cascade and cascade_from and stage1_role:
            # Stage 1: isolate the parent stem (e.g. Drums or Vocals) in a temp subfolder
            stage1_dir = Path(tempfile.mkdtemp(prefix="hypnomix-work-", dir=str(out_dir)))
            _report(0.32, "running")
            if mode == "fission_dereverb" and not _ears_separate.runner_available(cascade_from) and _ears_separate.stem_fission_available():
                stages_run.append("fission_studio")
                s1_raw = _call_separate(str(split_src), str(stage1_dir), "fission_studio", target_stems=["vocals"])
            elif cascade_from == "vocals":
                stages_run.append(cascade_from)
                s1_raw, s1_fb = _run_vocals_with_fallback(str(split_src), stage1_dir)
                if s1_fb:
                    fallback_used = True
            else:
                stages_run.append(cascade_from)
                s1_raw = _call_separate(str(split_src), str(stage1_dir), cascade_from)

            if _stopped():
                return _cancelled(0.55, created_here)

            s1_norm = {
                _normalize_role(k, mode=cascade_from): Path(v)
                for k, v in (s1_raw or {}).items()
                if Path(v).is_file()
            }
            stage2_input = s1_norm.get(stage1_role)
            if stage2_input is None or not stage2_input.is_file():
                raise RuntimeError(
                    f"Stage 1 ({cascade_from}) did not produce the expected '{stage1_role}' stem for {mode}"
                )

            _report(0.58, "running")
            stages_run.append(mode)
            raw_out = _call_separate(str(stage2_input), str(out_dir), mode)

            # Optionally preserve companion stems from Stage 1 via zero-byte CoW copy
            # (copied AFTER Stage 2 so raw filenames like Instrumental.wav never collide!)
            if include_companion_stems:
                for comp_role, comp_path in s1_norm.items():
                    if comp_role == stage1_role:
                        continue
                    comp_label = ROLE_LABELS.get(comp_role, comp_role.capitalize()).replace(" ", "_")
                    dest_comp = out_dir / f"{comp_label}{comp_path.suffix or '.wav'}"
                    if dest_comp.exists():
                        dest_comp = out_dir / f"Stage1_{comp_label}{comp_path.suffix or '.wav'}"
                    cow_ops.append(cow_copy_audio(comp_path, dest_comp))
                    companion_outputs[comp_role] = dest_comp
        else:
            stages_run.append(mode)
            if mode == "vocals":
                raw_out, fallback_used = _run_vocals_with_fallback(str(split_src), out_dir)
                if fallback_used:
                    model_used = "htdemucs_2stem_fallback"
            else:
                raw_out = _call_separate(str(split_src), str(out_dir), mode, target_stems=stems)
    except ImportError:
        # The runner's own text is written for the command line (pip commands, --stems DIR): not shown here.
        _cleanup_failed_dir(out_dir, created_here, new_parents)
        return {
            "ok": False,
            "status": "error",
            "progress": 0.3,
            "mode": mode,
            "model": model_used,
            "source_path": str(resolved_src),
            "output_dir": str(out_dir),
            "stems": [],
            "error": missing_extra_message(mode),
            "missing_ml": True,
        }
    except Exception as exc:
        if _stopped():
            return _cancelled(0.3, created_here)
        _cleanup_failed_dir(out_dir, created_here, new_parents)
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
    finally:
        for work_dir in (stage1_dir, excerpt_dir):
            if work_dir is not None and work_dir.is_dir():
                shutil.rmtree(work_dir, ignore_errors=True)

    if _stopped():
        # The model came back after the job was cancelled or timed out: its
        # stems are not wanted, so nothing is left behind.
        return _cancelled(0.85, created_here)

    if preserve_source_copy:
        src_ref = out_dir / f"_source_original{resolved_src.suffix or '.wav'}"
        cow_ops.append(cow_copy_audio(resolved_src, src_ref))

    _report(0.85, "running")
    stems = _package_stems(raw_out, mode=mode, clip_label=clip_label, companion_outputs=companion_outputs)
    if not stems:
        _cleanup_failed_dir(out_dir, created_here, new_parents)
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

    write_stem_marker(out_dir, mode, str(model_used or ""), stems)
    try:
        unfinished.unlink()
    except OSError:
        pass

    # The finished result is returned below; the caller attaches the stem list
    # and the "done" status together, so no "done" is reported from here.
    _report(0.95, "running")
    result: dict[str, Any] = {
        "ok": True,
        "status": "done",
        "progress": 1.0,
        "mode": mode,
        "model": model_used,
        "backend": backend_used,
        "source_path": str(resolved_src),
        "output_dir": str(out_dir),
        "stems": stems,
        "error": None,
        "missing_ml": False,
        "non_destructive": True,
        "parent_action": "mute_and_group",
        "cascade_stages": stages_run,
        "skip_stage1": bool(skip_stage1),
    }
    if cow_ops:
        result["cow_copies"] = cow_ops
    if fallback_used:
        result["fallback"] = True
    return result


def _clear_dir_files(path: Path) -> None:
    """Delete the plain files directly inside `path` (never folders or links)."""
    try:
        entries = list(path.iterdir())
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_file() and not entry.is_symlink() and entry.name != UNFINISHED_MARKER:
                entry.unlink()
        except OSError:
            pass


def _cleanup_failed_dir(path: Path, created_here: bool, new_parents: list[Path] | None = None) -> None:
    """Remove what a failed separation left behind.

    A folder this run created holds only its own partial files, so the whole
    folder goes (half-written stems can be hundreds of MB). A folder that
    already existed is left alone. `new_parents` are the folders above it that
    this run made too (nearest first): each goes when it is empty, so a failed
    split leaves no empty ``stems/`` folder in the song.
    """
    if not created_here:
        return
    try:
        for wait in (0.0, 0.1, 0.2, 0.4, 0.8):
            time.sleep(wait)
            if not path.is_dir() or path.is_symlink():
                break
            # Windows refuses while a program that was just stopped (or a virus scanner) still has a file open
            shutil.rmtree(path, ignore_errors=True)
        for parent in new_parents or []:
            parent.rmdir()                     # refuses, and stops here, when anything else is inside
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
        _CANCEL_EVENTS.pop(jid, None)


def start_separation_job(
    src_path: str | Path,
    mode: str = "4stem",
    session_dir: str | Path | None = None,
    output_base: str | Path | None = None,
    clip_name: str | None = None,
    sync: bool = False,
    timeout_s: float | None = None,
    skip_stage1: bool = False,
    include_companion_stems: bool = False,
    preserve_source_copy: bool = False,
    clip_part: dict[str, Any] | None = None,
    stems: list[str] | None = None,
) -> dict[str, Any]:
    """Create and run (async background thread or sync) a stem separation job.

    The job can be stopped with :func:`cancel_job`; past its time limit
    (`timeout_s`, see :func:`separation_timeout_s`) it is finished as an error
    on its own, so a hung model never blocks the user.
    """
    if mode not in STEM_MODES:
        raise PathValidationError(f"unsupported mode {mode!r}; expected one of {', '.join(STEM_MODES)}")

    sdir = _normalize_session_dir(session_dir=session_dir)
    resolved_src = resolve_audio_path(src_path, session_dir=sdir)
    job_id = secrets.token_hex(8)
    now = time.time()
    limit_s = separation_timeout_s(timeout_s)
    cancel_event = threading.Event()
    requested_stems = list(stems) if stems else None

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
        "cancelled": False,
        "timed_out": False,
        "timeout_s": limit_s,
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job_record
        _CANCEL_EVENTS[job_id] = cancel_event
        _prune_old_jobs_locked()

    def _expire() -> None:
        # The safety limit: finish the job as an error now and tell the model's
        # thread to stop (it removes its files when it next gets a say).
        _stop_job(job_record, cancel_event, timed_out=True)

    watchdog = threading.Timer(limit_s, _expire)
    watchdog.daemon = True

    def _progress(val: float, state: str) -> None:
        # Progress reports never finish a job. Only the worker below marks it
        # "done" or "error", in the same locked step that attaches the stem
        # list, so a client polling the status can never read "done" with no
        # stems.
        try:
            frac = float(val)
        except (TypeError, ValueError):
            return
        if frac != frac:  # NaN
            return
        frac = max(0.0, min(0.99, frac))
        with _JOBS_LOCK:
            cur = _JOBS.get(job_id)
            if cur is not None and cur.get("status") not in ("done", "error"):
                cur["progress"] = max(float(cur.get("progress") or 0.0), frac)
                cur["status"] = "running"

    def _worker() -> None:
        with _JOBS_LOCK:
            if job_record.get("status") == "queued":
                job_record["status"] = "running"
                job_record["progress"] = max(float(job_record.get("progress") or 0.0), 0.1)
        try:
            watchdog.start()
        except RuntimeError:
            pass  # no thread for the timer: the job still runs, only without the limit
        try:
            res = run_separation(
                resolved_src,
                mode=mode,
                session_dir=sdir,
                output_base=output_base,
                clip_name=clip_name,
                progress_cb=_progress,
                cancel_event=cancel_event,
                skip_stage1=skip_stage1,
                include_companion_stems=include_companion_stems,
                preserve_source_copy=preserve_source_copy,
                **({"clip_part": clip_part} if clip_part else {}),
                **({"stems": requested_stems} if requested_stems else {}),
            )
            res = dict(res) if isinstance(res, dict) else {}
            out_stems = [dict(s) for s in (res.get("stems") or []) if isinstance(s, dict)]
            res["stems"] = out_stems
            if res.get("status") == "done" and not out_stems:
                # Never publish a finished job that has nothing to import.
                res["ok"] = False
                res["status"] = "error"
                res["error"] = res.get("error") or "Stem separation finished without writing any WAV files."
            elif res.get("status") not in ("done", "error"):
                res["ok"] = False
                res["status"] = "error"
                res["error"] = res.get("error") or "Stem separation stopped before it finished."
            with _JOBS_LOCK:
                # One locked update: the stem list and the final status land
                # together. A job already cancelled or timed out keeps that
                # answer: a late result never brings it back.
                if not (job_record.get("cancelled") or job_record.get("timed_out")):
                    job_record.update(res)
                    job_record["job_id"] = job_id
                    job_record["finished_at"] = time.time()
        except (Exception, SystemExit) as exc:
            with _JOBS_LOCK:
                if not (job_record.get("cancelled") or job_record.get("timed_out")):
                    job_record["ok"] = False
                    job_record["status"] = "error"
                    job_record["stems"] = []
                    job_record["error"] = f"Stem separation error: {exc}"
                    job_record["finished_at"] = time.time()
        finally:
            watchdog.cancel()
            with _JOBS_LOCK:
                if _CANCEL_EVENTS.get(job_id) is cancel_event:
                    _CANCEL_EVENTS.pop(job_id, None)

    # Snapshots read job_record directly: it stays valid even if the job has
    # already been dropped from the recent-jobs list.
    if sync:
        _worker()
        with _JOBS_LOCK:
            return _job_snapshot(job_record)

    t = threading.Thread(target=_worker, name=f"hypnomix-stems-{job_id[:8]}", daemon=True)
    try:
        t.start()
    except RuntimeError as exc:
        # The system refused a new thread: fail this job instead of leaving
        # it "queued" forever.
        with _JOBS_LOCK:
            job_record["ok"] = False
            job_record["status"] = "error"
            job_record["error"] = f"Stem separation could not start: {exc}"
            job_record["finished_at"] = time.time()
            _CANCEL_EVENTS.pop(job_id, None)
    with _JOBS_LOCK:
        return _job_snapshot(job_record)


def _stop_job(job: dict[str, Any], event: threading.Event | None, *, timed_out: bool = False) -> bool:
    """Finish a queued/running job as a cancelled (or timed-out) error and signal its worker. True if it was
    still going; a job already done or failed is left as it is."""
    with _JOBS_LOCK:
        if job.get("status") not in ("queued", "running"):
            return False
        job["ok"] = False
        job["status"] = "error"
        job["stems"] = []
        job["finished_at"] = time.time()
        if timed_out:
            job["timed_out"] = True
            job["error"] = _timeout_message(float(job.get("timeout_s") or DEFAULT_TIMEOUT_S))
        else:
            job["cancelled"] = True
            job["error"] = CANCELLED_MESSAGE
    if event is not None:
        event.set()
    return True


def cancel_job(job_id: str) -> dict[str, Any] | None:
    """Stop a stem separation job. Returns its snapshot (with ``cancel_applied`` telling whether it was still
    going), or None for an unknown job. Safe to call more than once."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        event = _CANCEL_EVENTS.get(job_id)
    if job is None:
        return None
    applied = _stop_job(job, event)
    with _JOBS_LOCK:
        snap = _job_snapshot(job)
    snap["cancel_applied"] = applied
    return snap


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
    if clean_path == "/api/daw/separate-stems/batch":
        from hypnomix.app import daw_stem_batch
        return daw_stem_batch.handle_get(_extract_query_param(path, query, "id"))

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
        backend = active_backend()
        sf_avail = active_backend("fission_fast") == "stem-fission"
        return 200, {
            "ok": True,
            "ml_available": backend != "none",
            "backend": backend,
            "stem_fission_available": sf_avail,
            "modes": {
                k: {
                    "id": v["id"],
                    "model": v["model"],
                    "label": v["label"],
                    "roles": list(v["roles"]),
                    "stage": v.get("stage", 1),
                    "cascade_from": v.get("cascade_from"),
                    "stage1_role": v.get("stage1_role"),
                    **({"backend": v["backend"]} if v.get("backend") else {}),
                }
                for k, v in STEM_MODES.items()
            },
        }

    return None


def _requested_clip_part(
    payload: dict[str, Any], src: Path, sdir: Path | None, engine: Any
) -> dict[str, Any] | None:
    """The part of its file the clip plays, when the request says so (`source_offset_s`, `length_s`, `paths`)."""
    offset_s = _number_field(payload.get("source_offset_s"), "source_offset_s")
    length_s = _number_field(payload.get("length_s"), "length_s")
    raw_paths = payload.get("paths")
    if raw_paths is not None and (not isinstance(raw_paths, list) or not 1 <= len(raw_paths) <= 2):
        raise PathValidationError("paths must list one or two audio files")
    paths = [resolve_audio_path(p, session_dir=sdir, engine=engine) for p in raw_paths] if raw_paths else [src]
    if not offset_s and not length_s and len(paths) == 1:
        return None
    return {"paths": paths, "offset_s": offset_s or 0.0, "length_s": length_s or None}


def handle_post(
    path: str,
    body: dict[str, Any] | None,
    engine: Any = None,
) -> tuple[int, dict[str, Any]] | None:
    """Handle ``POST /api/daw/separate-stems`` and ``POST /api/daw/separate-stems/cancel``
    (alias ``/api/daw/stems/cancel``)."""
    clean_path = urlsplit(str(path or "")).path
    if clean_path == "/api/daw/separate-stems/batch" or clean_path.startswith("/api/daw/separate-stems/batch/"):
        from hypnomix.app import daw_stem_batch
        return daw_stem_batch.handle_post(clean_path, body, engine)
    if clean_path not in ("/api/daw/separate-stems", "/api/daw/separate-stems/cancel", "/api/daw/stems/cancel"):
        return None

    if body is not None and not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}
    payload = body or {}

    if clean_path != "/api/daw/separate-stems":
        raw_id = payload.get("job_id") or payload.get("job") or _extract_query_param(path, None, "job_id")
        job_id = str(raw_id).strip() if isinstance(raw_id, (str, int)) else ""
        if not job_id:
            return 400, {"ok": False, "error": "missing required field 'job_id'"}
        snap = cancel_job(job_id)
        if snap is None:
            return 404, {"ok": False, "error": f"unknown stem separation job: {job_id}"}
        return 200, snap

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
    # The first split is skipped only when the user asked for that, or when the clip carries the exact stem
    # role an earlier split gave it. Never from words in a name: "Lead Guitar" is not a vocal stem.
    clip_role = str(payload.get("clip_role") or "").strip().lower()
    stage1_role = STEM_MODES[mode].get("stage1_role")
    skip_stage1 = payload.get("skip_stage1") in (True, "true", "1") or (
        bool(stage1_role) and clip_role == stage1_role
    )
    include_companion_stems = bool(payload.get("include_companion_stems", False))
    preserve_source_copy = bool(payload.get("preserve_source_copy", False))
    raw_stems = payload.get("stems")
    req_stems: list[str] | None = None
    if raw_stems is not None:
        if not isinstance(raw_stems, list) or not all(isinstance(s, str) and s.strip() for s in raw_stems):
            return 400, {"ok": False, "error": "stems must be a list of stem names"}
        req_stems = [s.strip().lower() for s in raw_stems]

    try:
        sdir = _normalize_session_dir(session_dir=session_dir_raw, engine=engine)
        resolved_src = resolve_audio_path(raw_path, session_dir=sdir, engine=engine)
        # Validate output_base up front so traversal returns HTTP 400 cleanly.
        if output_base_raw is not None:
            _infer_output_base(resolved_src, session_dir=sdir, output_base=output_base_raw)
        clip_part = _requested_clip_part(payload, resolved_src, sdir, engine)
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
            skip_stage1=skip_stage1,
            include_companion_stems=include_companion_stems,
            preserve_source_copy=preserve_source_copy,
            **({"clip_part": clip_part} if clip_part else {}),
            **({"stems": req_stems} if req_stems else {}),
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
