"""HypnoDAW Amp & Tone Studio Backend — Human-First Neural Amp Modeler & Cab IR Engine.

Celebrates human pick dynamics, touch sensitivity, and organic tube/cabinet feel.
Cross-platform (macOS, Windows, Linux) with explicit UTF-8 text I/O everywhere.

Previews run through the compiled HypnoAmp engine when it is installed (see `_native_library`).
Without it, the NumPy renderer in this file follows the same signal path, stage by stage.

REST Routes (prefix `/api/daw/amp-modeler`):
    GET  /api/daw/amp-modeler/library      -> built-in rigs, built-in cabs, scanned .nam & .wav IRs
    POST /api/daw/amp-modeler/scan         -> rescan local ~/.hypnomix/amps & Tone3000 folders
    POST /api/daw/amp-modeler/import-nam   -> validate & import a dropped .nam JSON file
    POST /api/daw/amp-modeler/import-ir    -> validate & import a dropped .wav cab IR
    POST /api/daw/amp-modeler/tone-match   -> analyze reference clip & recommend rig + gentle post-EQ
    POST /api/daw/amp-modeler/preview      -> render offline wet/dry A/B preview audio (WAV base64) of the
                                              selected clip (`audio_path`) or the built-in test riff
    POST /api/daw/amp-modeler/apply        -> print a whole clip through the rig into a new WAV in the song's folder

Over REST, captures and cab IRs are chosen by library id (`nam_id`, `ir_id`) or by the `~/…` path the
library reported. Anything outside the library is refused. A clip's audio (`audio_path`) is only read from
inside the open song's folder. No reply contains an absolute home path, except `import_path` of `/apply`:
the engine needs the printed file's real place to put it on a track.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import json
import math
import os
import re
import stat
import struct
import sys
import tempfile
import threading
import unicodedata
import wave
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple

import numpy as np

ROOT = "/api/daw/amp-modeler"
TONE3000_URL = "https://www.tone3000.com"
SUPPORTED_NAM_ARCHS = ("WaveNet", "LSTM", "ConvNet", "Linear")

MB = 1024 * 1024
MAX_NAM_BYTES = 25 * MB     # one .nam capture
MAX_IR_BYTES = 10 * MB      # one cabinet IR
MAX_AUDIO_BYTES = 50 * MB   # preview input or tone-match reference
MAX_SCAN_FILES = 500
MAX_WALK_ENTRIES = 20000
MAX_PREVIEW_SEC = 15.0
MAX_TONE_MATCH_SEC = 60.0   # of a song's clip, for tone-match
MAX_PRINT_SEC = 600.0      # one printed clip
PRINTS_FOLDER = "amp-prints"
MIN_SAMPLE_RATE = 8000
MAX_SAMPLE_RATE = 192000
MAX_FILE_SAMPLE_RATE = 384000
MAX_JSON_DEPTH = 32
MAX_POST_EQ_BANDS = 16


NOT_A_NAM_FILE = "This file isn't a valid Neural Amp (.nam) file."


class AmpError(ValueError):
    """A problem with the request or file. The message is safe to show to the user."""


# 5-band spectral edges (Hz) used by Tone Match from Reference
TONE_BANDS: Tuple[Tuple[str, float, float, float], ...] = (
    ("low", 40.0, 160.0, 95.0),
    ("low_mid", 160.0, 500.0, 300.0),
    ("mid", 500.0, 2000.0, 1000.0),
    ("presence", 2000.0, 5500.0, 3400.0),
    ("air", 5500.0, 14000.0, 8500.0),
)

# ------------------------------------------------------------------ Built-in Cab IRs
BUILTIN_CABS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "cab-off",
        "c_index": 0,
        "name": "Direct / Cab Off",
        "category": "direct",
        "description": "Bypass cabinet filtering for DI, line-level synths, or external cab IR chains.",
        "hpf_hz": 20.0, "lpf_hz": 20000.0,
        "res1_hz": 120.0, "res1_db": 0.0,
        "res2_hz": 2500.0, "res2_db": 0.0,
        "notch_hz": 800.0, "notch_db": 0.0,
    },
    {
        "id": "cab-1x12-open",
        "c_index": 1,
        "name": "1x12 Open Back",
        "category": "guitar",
        "description": "Airy, touch-responsive single-12 combo speaker with organic woody midrange.",
        "hpf_hz": 92.0, "lpf_hz": 5200.0,
        "res1_hz": 148.0, "res1_db": 3.5,
        "res2_hz": 2350.0, "res2_db": 2.6,
        "notch_hz": 860.0, "notch_db": -1.8,
        "room_ms": 1.6, "room_gain": 0.08,
    },
    {
        "id": "cab-2x12-vintage",
        "c_index": 2,
        "name": "2x12 Vintage Open",
        "category": "guitar",
        "description": "Wide, bell-like clean chime and shimmering upper presence.",
        "hpf_hz": 78.0, "lpf_hz": 5900.0,
        "res1_hz": 122.0, "res1_db": 3.0,
        "res2_hz": 2850.0, "res2_db": 3.2,
        "notch_hz": 720.0, "notch_db": -2.4,
        "room_ms": 1.8, "room_gain": 0.07,
    },
    {
        "id": "cab-4x12-greenback",
        "c_index": 3,
        "name": "4x12 Greenback",
        "category": "guitar",
        "description": "Classic British closed-back punch with warm upper-mid grit and smooth top roll-off.",
        "hpf_hz": 82.0, "lpf_hz": 4500.0,
        "res1_hz": 115.0, "res1_db": 4.2,
        "res2_hz": 1850.0, "res2_db": 3.6,
        "notch_hz": 3400.0, "notch_db": -3.0,
        "room_ms": 1.2, "room_gain": 0.05,
    },
    {
        "id": "cab-4x12-modern",
        "c_index": 4,
        "name": "4x12 Modern V30",
        "category": "guitar",
        "description": "Tight low-end thump and focused upper-mid cut that stays articulate under high gain.",
        "hpf_hz": 88.0, "lpf_hz": 5100.0,
        "res1_hz": 108.0, "res1_db": 4.0,
        "res2_hz": 2650.0, "res2_db": 4.2,
        "notch_hz": 580.0, "notch_db": -2.8,
        "room_ms": 1.1, "room_gain": 0.04,
    },
    {
        "id": "cab-1x15-bass",
        "c_index": 5,
        "name": "1x15 Warm Bass",
        "category": "bass",
        "description": "Deep, round low-end foundation with gentle vintage cabinet bloom.",
        "hpf_hz": 38.0, "lpf_hz": 3400.0,
        "res1_hz": 78.0, "res1_db": 4.5,
        "res2_hz": 1100.0, "res2_db": 1.8,
        "notch_hz": 360.0, "notch_db": -2.2,
        "room_ms": 1.9, "room_gain": 0.05,
    },
    {
        "id": "cab-acoustic-mic",
        "c_index": 6,
        "name": "Acoustic Studio Mic",
        "category": "acoustic",
        "description": "Natural studio condenser body modeling that turns piezo pickups into wooden air.",
        "hpf_hz": 65.0, "lpf_hz": 12500.0,
        "res1_hz": 195.0, "res1_db": 2.2,
        "res2_hz": 5200.0, "res2_db": 2.4,
        "notch_hz": 420.0, "notch_db": -1.6,
        "res1_q": 2.4, "res2_q": 1.1, "notch_q": 1.8,
        "room_ms": 2.1, "room_gain": 0.09,
    },
)

# ------------------------------------------------------------------ Curated Rig Presets
BUILTIN_RIGS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "clean-twin",
        "c_index": 0,
        "name": "Clean Twin",
        "category": "clean",
        "tagline": "Glassy headroom & sparkling chime",
        "description": "Classic American clean combo with lush headroom, bell-like highs, and gentle touch compression.",
        "cab_id": "cab-2x12-vintage",
        "params": {
            "gain": 0.26, "bass": 0.52, "mid": 0.45, "treble": 0.62,
            "presence": 0.56, "master": 0.72, "sag": 0.25, "cab_mix": 1.0,
            "input_trim_db": 0.0, "bypass": False,
        },
        "voicing": {
            "drive_mult": 1.9, "asym": 0.08, "hpf_hz": 68.0, "lpf_hz": 8200.0,
            "mid_hz": 550.0, "bright_db": 2.5, "output_comp": 1.05,
        },
        "target_profile": {
            "low": -8.0, "low_mid": -4.0, "mid": -5.5, "presence": -5.0, "air": -10.0,
            "crest_db": 14.5,
        },
    },
    {
        "id": "edge-tweed",
        "c_index": 1,
        "name": "Edge-of-Breakup Tweed",
        "category": "crunch",
        "tagline": "Cleans up softly, blooms when you dig in",
        "description": "Touch-sensitive vintage tweed circuit celebrating pick dynamics and warm, chewy power-amp sag.",
        "cab_id": "cab-1x12-open",
        "params": {
            "gain": 0.46, "bass": 0.54, "mid": 0.58, "treble": 0.56,
            "presence": 0.50, "master": 0.70, "sag": 0.62, "cab_mix": 1.0,
            "input_trim_db": 0.0, "bypass": False,
        },
        "voicing": {
            "drive_mult": 4.2, "asym": 0.22, "hpf_hz": 75.0, "lpf_hz": 6800.0,
            "mid_hz": 680.0, "bright_db": 1.5, "output_comp": 0.92,
        },
        "target_profile": {
            "low": -7.5, "low_mid": -3.0, "mid": -2.5, "presence": -6.0, "air": -14.0,
            "crest_db": 11.5,
        },
    },
    {
        "id": "british-crunch",
        "c_index": 2,
        "name": "British Crunch",
        "category": "crunch",
        "tagline": "Punchy midrange bark & classic grind",
        "description": "EL34-voiced British stack with rich upper-mid harmonics and responsive palm-mute punch.",
        "cab_id": "cab-4x12-greenback",
        "params": {
            "gain": 0.64, "bass": 0.52, "mid": 0.64, "treble": 0.60,
            "presence": 0.62, "master": 0.68, "sag": 0.48, "cab_mix": 1.0,
            "input_trim_db": 0.0, "bypass": False,
        },
        "voicing": {
            "drive_mult": 8.5, "asym": 0.28, "hpf_hz": 92.0, "lpf_hz": 6200.0,
            "mid_hz": 820.0, "bright_db": 2.0, "output_comp": 0.82,
        },
        "target_profile": {
            "low": -9.0, "low_mid": -3.5, "mid": -1.5, "presence": -3.5, "air": -15.5,
            "crest_db": 8.5,
        },
    },
    {
        "id": "modern-high-gain",
        "c_index": 3,
        "name": "Modern High-Gain",
        "category": "high-gain",
        "tagline": "Tight lows & articulate saturation",
        "description": "Cascaded high-gain preamp with tight low-end control and focused presence that keeps notes clear.",
        "cab_id": "cab-4x12-modern",
        "params": {
            "gain": 0.82, "bass": 0.54, "mid": 0.52, "treble": 0.64,
            "presence": 0.66, "master": 0.65, "sag": 0.30, "cab_mix": 1.0,
            "input_trim_db": 0.0, "bypass": False,
        },
        "voicing": {
            "drive_mult": 16.0, "asym": 0.18, "hpf_hz": 118.0, "lpf_hz": 5800.0,
            "mid_hz": 740.0, "bright_db": 3.0, "output_comp": 0.74,
        },
        "target_profile": {
            "low": -6.5, "low_mid": -5.5, "mid": -2.5, "presence": -2.0, "air": -12.5,
            "crest_db": 5.8,
        },
    },
    {
        "id": "warm-bass-di",
        "c_index": 4,
        "name": "Warm Bass DI",
        "category": "bass",
        "tagline": "Deep tube foundation & fingerstyle punch",
        "description": "Classic tube bass DI blended with a warm 1x15 cab for weight, growl, and solid pocket.",
        "cab_id": "cab-1x15-bass",
        "params": {
            "gain": 0.34, "bass": 0.62, "mid": 0.48, "treble": 0.48,
            "presence": 0.42, "master": 0.74, "sag": 0.38, "cab_mix": 0.65,
            "input_trim_db": 0.0, "bypass": False,
        },
        "voicing": {
            "drive_mult": 2.6, "asym": 0.14, "hpf_hz": 30.0, "lpf_hz": 5200.0,
            "mid_hz": 420.0, "bright_db": 0.0, "output_comp": 1.00,
        },
        "target_profile": {
            "low": -1.5, "low_mid": -4.0, "mid": -9.5, "presence": -15.0, "air": -22.0,
            "crest_db": 10.5,
        },
    },
    {
        "id": "acoustic-mic",
        "c_index": 5,
        "name": "Acoustic Mic",
        "category": "acoustic",
        "tagline": "Natural studio mic air & wood warmth",
        "description": "Transparent preamp warmth paired with studio condenser body modeling for acoustic instruments.",
        "cab_id": "cab-acoustic-mic",
        "params": {
            "gain": 0.18, "bass": 0.48, "mid": 0.46, "treble": 0.56,
            "presence": 0.60, "master": 0.78, "sag": 0.15, "cab_mix": 0.80,
            "input_trim_db": 0.0, "bypass": False,
        },
        "voicing": {
            "drive_mult": 1.25, "asym": 0.04, "hpf_hz": 72.0, "lpf_hz": 13500.0,
            "mid_hz": 600.0, "bright_db": 1.8, "output_comp": 1.08,
        },
        "target_profile": {
            "low": -10.5, "low_mid": -6.0, "mid": -4.5, "presence": -4.0, "air": -5.5,
            "crest_db": 16.0,
        },
    },
)

_RIG_BY_ID = {r["id"]: r for r in BUILTIN_RIGS}
_CAB_BY_ID = {c["id"]: c for c in BUILTIN_CABS}


# ------------------------------------------------------------------ Request value checks
def _number(value: Any, name: str, default: Optional[float] = None) -> float:
    """A finite number. Booleans, text and lists are refused; None means `default`."""
    if value is None and default is not None:
        return float(default)
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)):
        raise AmpError(f"{name} must be a number")
    try:
        out = float(value)
    except OverflowError:
        out = math.inf
    if not math.isfinite(out):
        raise AmpError(f"{name} must be a normal, finite number")
    return out


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _sample_rate(value: Any) -> int:
    sr = _number(value, "sample_rate", 48000)
    if not MIN_SAMPLE_RATE <= sr <= MAX_SAMPLE_RATE:
        raise AmpError(f"sample_rate must be between {MIN_SAMPLE_RATE} and {MAX_SAMPLE_RATE} Hz")
    return int(round(sr))


def _flag(value: Any, name: str) -> bool:
    if value is None:
        return False
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    raise AmpError(f"{name} must be true or false")


def _text(value: Any, name: str) -> Optional[str]:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise AmpError(f"{name} must be text")
    return value


def _samples(value: Any) -> np.ndarray:
    """Audio as float32 [frames, channels] from a flat list, [left, right] frames, or an array."""
    if not isinstance(value, (list, tuple, np.ndarray)):
        raise AmpError("samples must be a list of numbers")
    try:
        arr = np.asarray(value)
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise AmpError("samples must be a list of numbers") from None
    if arr.dtype.kind not in "iuf" or arr.size == 0:
        raise AmpError("samples must be a non-empty list of numbers")
    if arr.ndim == 1:
        arr = arr[:, None]
    if arr.ndim != 2 or arr.shape[1] not in (1, 2):
        raise AmpError("samples must be mono or stereo frames")
    return _clean_audio(arr)


def _clean_audio(arr: np.ndarray) -> np.ndarray:
    """Finite float32 within +24 dBFS, the engine's own input limit."""
    with np.errstate(over="ignore", invalid="ignore"):
        out = np.nan_to_num(np.asarray(arr, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    return np.clip(out, -16.0, 16.0).astype(np.float32)


def _decode_base64(value: Any, name: str, max_bytes: int) -> bytes:
    if not isinstance(value, str) or not value.strip():
        raise AmpError(f"{name} is required")
    if len(value) > max_bytes // 3 * 4 + 1024:
        raise AmpError(f"{name} is larger than {max_bytes // MB} MB")
    try:
        return base64.b64decode("".join(value.split()), validate=True)
    except ValueError:
        raise AmpError(f"{name} is not valid base64") from None


# ------------------------------------------------------------------ Folders & display paths
def _hypnomix_home() -> Path:
    """HYPNOMIX_HOME, else ~/.hypnomix. Read each time, so a test or a second copy of the app keeps to its own."""
    return Path(os.path.expanduser(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix"))


def amps_root(override: Optional[Path] = None) -> Path:
    if override is not None:
        return Path(os.path.expanduser(override))
    env = os.environ.get("HYPNOMIX_AMPS_DIR")
    return Path(os.path.expanduser(env)) if env else _hypnomix_home() / "amps"


def tone3000_drop_dir(override: Optional[Path] = None, root_override: Optional[Path] = None) -> Path:
    if override is not None:
        return Path(os.path.expanduser(override))
    env = os.environ.get("HYPNOMIX_TONE3000_DIR")
    if env:
        return Path(os.path.expanduser(env))
    return amps_root(root_override) / "tone3000"


def _previews_dir() -> Path:
    # Beside the library, not inside it: a saved preview must never show up as a cab IR
    return amps_root().parent / "amp-previews"


def display_path(path: Any, root: Optional[Path] = None) -> str:
    """A path that is safe to show: `~/…` under home, otherwise relative to the library folder."""
    raw = Path(os.path.expanduser(path))
    root = root or amps_root()
    for base, label in ((Path(os.path.expanduser("~")), "~"), (root, root.name)):
        for p in (raw, Path(os.path.realpath(raw))):
            for b in (base, Path(os.path.realpath(base))):
                try:
                    rel = p.relative_to(b).as_posix()
                except ValueError:
                    continue
                return label if rel == "." else f"{label}/{rel}"
    return raw.name


# ------------------------------------------------------------------ Reading & writing files
def _read_file(path: Any, max_bytes: int, what: str) -> bytes:
    """Read a regular file, never more than `max_bytes`."""
    p = os.path.expanduser(os.fspath(path))
    # Checked before opening: opening a named pipe would wait forever
    if not stat.S_ISREG(os.stat(p).st_mode):
        raise AmpError(f"{what} is not a regular file")
    with open(p, "rb") as f:
        data = f.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise AmpError(f"{what} is larger than {max_bytes // MB} MB")
    return data


def _write_new(path: Path, data: bytes) -> None:
    """Create `path` with `data`. Raises FileExistsError rather than replacing anything."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".hx_amp_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o644)
        try:
            os.link(tmp, path)  # atomic, and fails when the name is taken
            return
        except FileExistsError:
            raise
        except (OSError, NotImplementedError, AttributeError):
            pass  # exFAT, some network drives
        with open(path, "xb") as f:
            try:
                f.write(data)
            except BaseException:
                f.close()
                os.unlink(path)
                raise
    finally:
        os.unlink(tmp)


def _write_unique(folder: Path, filename: str, data: bytes) -> Path:
    """Save under `filename`, or `name_2`, `name_3`… when that name is taken."""
    stem, ext = os.path.splitext(filename)
    for n in range(1, 10000):
        path = folder / (filename if n == 1 else f"{stem}_{n}{ext}")
        try:
            _write_new(path, data)
            return path
        except FileExistsError:
            continue
    raise AmpError("too many files share this name; rename the file and try again")


def _same_file(a: str, b: str) -> bool:
    """True when both names mean one file, including names that differ only by letter case."""
    try:
        if os.path.samefile(a, b):
            return True
    except (OSError, ValueError):
        pass
    fold_a, fold_b = (unicodedata.normalize("NFC", os.path.realpath(p)).casefold() for p in (a, b))
    return fold_a == fold_b


def _guard_output(output_path: Any, sources: List[Any]) -> Path:
    out = os.path.abspath(os.path.expanduser(os.fspath(output_path)))
    for src in sources:
        if src and _same_file(out, os.path.abspath(os.path.expanduser(os.fspath(src)))):
            raise AmpError("refusing to overwrite a source file (non-destructive policy)")
    if os.path.lexists(out):
        raise AmpError("refusing to overwrite an existing file (non-destructive policy)")
    return Path(out)


_WINDOWS_RESERVED = frozenset(
    ["CON", "PRN", "AUX", "NUL"] + [f"{dev}{i}" for dev in ("COM", "LPT") for i in range(1, 10)]
)


def _clip_utf8(text: str, max_bytes: int) -> str:
    """Shorten to `max_bytes` of UTF-8 without cutting a character in half."""
    return text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")


def _sanitize_filename(name: Any, expected_ext: str) -> str:
    """A file name that is valid on macOS, Windows and Linux, keeping letters of any alphabet."""
    ext = "." + expected_ext.lstrip(".").lower()
    raw = _clean_text(name) if isinstance(name, str) else ""
    base = unicodedata.normalize("NFC", re.split(r"[\\/]", raw)[-1]).strip()
    if not base or base in (".", ".."):
        raise AmpError("filename is required")
    stem = base[: -len(ext)] if base.lower().endswith(ext) else base
    stem = "".join(c if c in "._ -()+&'" or unicodedata.category(c)[0] in "LMN" else "_" for c in stem)
    stem = _clip_utf8(stem, 120).strip("._ ")
    if not stem:
        stem = "imported-" + hashlib.sha256(base.encode("utf-8")).hexdigest()[:8]
    # Windows treats CON, CON.txt and even COM¹ as devices
    device = unicodedata.normalize("NFKC", stem.split(".")[0]).strip().upper()
    if device in _WINDOWS_RESERVED:
        stem = "amp_" + stem
    return stem + ext


def _stable_id(prefix: str, path: Path) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")[:36] or "item"
    digest = hashlib.sha256(os.fsencode(str(path))).hexdigest()[:8]
    return f"{prefix}-{slug}-{digest}"


# ------------------------------------------------------------------ .nam JSON Parser
# These rules match hx_nam_parse_json() in the C engine one for one; tests compare the two.
MAX_ABS_WEIGHT = 1.0e6
MAX_NEURAL_WEIGHTS = 16384
MODE_NEURAL = "neural"
MODE_TONE_PROFILE = "tone_profile"

_MSG_LAYOUT = "This capture uses a network layout HypnoAmp cannot play yet"
_MSG_COUNT = "The number of weights does not match the described network"
_MSG_SIZE = "This capture is too large to play in real time"
_MSG_RATE = "The capture's sample rate is too far from the project's sample rate"

_ACTIVATIONS = ("Tanh", "Hardtanh", "Fasttanh", "ReLU", "LeakyReLU", "Sigmoid")
_JSON_NESTING_RE = re.compile(r'"(?:[^"\\]+|\\.)*"?|[\[\]{}]', re.DOTALL)


class _Obj(list):
    """A JSON object as ordered (key, value) pairs, so repeated keys resolve like the C parser."""


class NamModel(NamedTuple):
    info: Dict[str, Any]
    config: Dict[str, Any]
    weights: np.ndarray


def _clean_text(value: Any) -> str:
    """Text without NULs or stray surrogates, which cannot be saved as UTF-8."""
    if not isinstance(value, str):
        return ""
    return re.sub("[\x00\ud800-\udfff]", "�", value)


def _json_number(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise AmpError("invalid .nam file: a number is out of range")
    return value


def _json_int(raw: str) -> Any:
    return int(raw) if len(raw) <= 18 else _json_number(raw)


def _json_constant(raw: str) -> Any:
    raise AmpError(f"invalid .nam file: {raw} is not a valid number")


def _check_json_depth(text: str) -> None:
    depth = 0
    for match in _JSON_NESTING_RE.finditer(text):
        c = match.group()[0]
        if c in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise AmpError(f"JSON is nested too deeply (limit is {MAX_JSON_DEPTH} levels)")
        elif c in "]}":
            depth -= 1


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _read_config(value: Any) -> Dict[str, Any]:
    """The network description. `ok` turns False when a setting could change the sound unnoticed."""
    cfg: Dict[str, Any] = {
        "ok": True, "arrays": [], "num_layers": 0, "hidden_size": 0, "channels": 0,
        "kernel_size": 0, "input_size": 1, "receptive_field": 0, "bias": False,
    }

    def count(v: Any) -> int:
        if not _is_num(v):
            cfg["ok"] = False
            return 0
        if not 0 <= v <= 65536 or v != int(v):
            raise AmpError("Model size in config must be a whole number from 0 to 65536")
        return int(v)

    def flag(v: Any) -> bool:
        cfg["ok"] = cfg["ok"] and isinstance(v, bool)
        return v is True

    def layer_array(pairs: Any) -> Dict[str, Any]:
        arr: Dict[str, Any] = {
            "input_size": 0, "condition_size": 0, "head_size": 0, "channels": 0, "kernel_size": 0,
            "dilations": [], "activation": "", "gated": False, "head_bias": False,
        }
        if not isinstance(pairs, _Obj):
            cfg["ok"] = False
            return arr
        for key, v in pairs:
            if key in ("input_size", "condition_size", "head_size", "channels", "kernel_size"):
                arr[key] = count(v)
            elif key in ("gated", "head_bias"):
                arr[key] = flag(v)
            elif key == "activation":
                arr[key] = v if v in _ACTIVATIONS else ""
            elif key == "dilations":
                is_list = isinstance(v, list) and not isinstance(v, _Obj)
                arr[key] = [count(d) for d in v] if is_list else []
                cfg["ok"] = cfg["ok"] and is_list and len(v) <= 32
            elif v is not None:
                cfg["ok"] = False
        return arr

    if not isinstance(value, _Obj):
        cfg["ok"] = value is None
        return cfg
    for key, v in value:
        if key == "layers":
            cfg["arrays"], cfg["num_layers"] = [], 0
            if not isinstance(v, list) or isinstance(v, _Obj):
                cfg["ok"] = False
                continue
            cfg["arrays"] = [layer_array(a) for a in v]
            cfg["num_layers"] = len(v)
            if v:
                cfg["channels"] = cfg["arrays"][0]["channels"]
                cfg["kernel_size"] = cfg["arrays"][0]["kernel_size"]
        elif key in ("hidden_size", "num_layers", "channels", "kernel_size", "input_size", "receptive_field"):
            cfg[key] = count(v)
        elif key == "bias":
            cfg[key] = flag(v)
        elif key == "head_scale":
            cfg["ok"] = cfg["ok"] and _is_num(v)  # the last weight holds the value in use
        elif v is not None:
            cfg["ok"] = False
    return cfg


def _check_wavenet(cfg: Dict[str, Any], total: int) -> str:
    n = cfg["num_layers"]
    arrays = cfg["arrays"]
    if not 0 < n <= 4 or n > len(arrays):
        return _MSG_LAYOUT
    weights, state = 1, 0
    for i in range(n):
        a = arrays[i]
        want_in = 1 if i == 0 else arrays[i - 1]["channels"]
        want_head = arrays[i + 1]["channels"] if i + 1 < n else 1
        if a["input_size"] != want_in or a["condition_size"] != 1 or a["head_size"] != want_head:
            return _MSG_LAYOUT
        if not 0 < a["channels"] <= 32 or a["head_size"] > 32 or not 0 < a["kernel_size"] <= 16:
            return _MSG_LAYOUT
        if not a["activation"] or not a["dilations"] or not all(0 < d <= 4096 for d in a["dilations"]):
            return _MSG_LAYOUT
        c, k, z = a["channels"], a["kernel_size"], a["channels"] * (2 if a["gated"] else 1)
        state += sum(((k - 1) * d + 1) * c for d in a["dilations"])
        weights += a["input_size"] * c + len(a["dilations"]) * (c * z * k + 2 * z + c * c + c)
        weights += c * a["head_size"] + (a["head_size"] if a["head_bias"] else 0)
    if state > 1024 * 1024:
        return _MSG_SIZE
    return "" if weights == total else _MSG_COUNT


def _check_lstm(cfg: Dict[str, Any], total: int) -> str:
    h, n = cfg["hidden_size"], cfg["num_layers"]
    if cfg["input_size"] != 1 or not 0 < h <= 64 or not 0 < n <= 8:
        return _MSG_LAYOUT
    weights = h + 1 + sum(4 * h * ((1 if i == 0 else h) + h) + 6 * h for i in range(n))
    return "" if weights == total else _MSG_COUNT


def _why_not_neural(arch: str, cfg: Dict[str, Any], total: int) -> str:
    """Empty when the real network can run; otherwise the reason, in words for the UI."""
    if arch == "ConvNet":
        return "ConvNet captures cannot be played exactly yet"
    if total > MAX_NEURAL_WEIGHTS:
        return _MSG_SIZE
    if not cfg["ok"]:
        return _MSG_LAYOUT
    if arch == "WaveNet":
        return _check_wavenet(cfg, total)
    if arch == "LSTM":
        return _check_lstm(cfg, total)
    bias = 1 if cfg["bias"] else 0
    taps = cfg["receptive_field"] or total - bias
    return "" if taps > 0 and taps + bias == total else _MSG_COUNT


def _parse_nam(text: Any, source_name: str) -> NamModel:
    if not isinstance(text, str) or not text.strip():
        raise AmpError("empty .nam file")
    text = text[1:] if text.startswith("﻿") else text
    if len(text) > MAX_NAM_BYTES:
        raise AmpError(f".nam file is larger than {MAX_NAM_BYTES // MB} MB")
    if re.search("[\ud800-\udfff]", text):
        raise AmpError("invalid .nam file: not valid UTF-8 text")
    _check_json_depth(text)
    try:
        doc = json.loads(text, object_pairs_hook=_Obj, parse_float=_json_number,
                         parse_int=_json_int, parse_constant=_json_constant)
    except (json.JSONDecodeError, RecursionError):
        raise AmpError(NOT_A_NAM_FILE) from None
    if not isinstance(doc, _Obj):
        raise AmpError(NOT_A_NAM_FILE)

    version = architecture = None
    weights = np.zeros(0)
    sample_rate = 48000.0
    meta: Dict[str, Any] = {}
    cfg = _read_config(None)
    for key, value in doc:
        if key == "version":
            if not isinstance(value, str):
                raise AmpError("version must be text")
            version = _clip_utf8(_clean_text(value), 31)
            if not any(c > " " for c in version):
                raise AmpError("missing required .nam 'version' field")
        elif key == "architecture":
            if not isinstance(value, str):
                raise AmpError("architecture must be text")
            architecture = value
        elif key == "sample_rate":
            sample_rate = 48000.0 if value is None else value
            if not _is_num(sample_rate) or not 8000 <= sample_rate <= MAX_FILE_SAMPLE_RATE:
                raise AmpError(f"sample_rate must be a number from 8000 to {MAX_FILE_SAMPLE_RATE}")
        elif key == "metadata":
            meta = dict(value) if isinstance(value, _Obj) else {}
        elif key == "config":
            cfg = _read_config(value)
        elif key == "weights":
            if not isinstance(value, list) or isinstance(value, _Obj) or not set(map(type, value)) <= {int, float}:
                raise AmpError("weights must be a flat list of numbers")
            if not value:
                raise AmpError("missing or empty .nam 'weights' array")
            weights = np.asarray(value, dtype=np.float64)
            if np.max(np.abs(weights)) > MAX_ABS_WEIGHT:
                raise AmpError("a weight is far outside the normal range")
    if version is None or architecture is None or weights.size == 0:
        raise AmpError("missing required .nam fields (version, architecture, weights)")
    if architecture not in SUPPORTED_NAM_ARCHS:
        raise AmpError(f"unsupported .nam architecture '{_clip_utf8(_clean_text(architecture), 40)}'")

    def words(key: str, cap: int) -> str:
        return _clip_utf8(_clean_text(meta.get(key)), cap - 1).strip()

    def level(key: str, default: float, lo: float, hi: float) -> float:
        v = meta.get(key)
        return _clamp(float(v), lo, hi) if _is_num(v) else default

    make, gear = words("gear_make", 96), words("gear_model", 96)
    reason = _why_not_neural(architecture, cfg, weights.size)
    rms = float(np.sqrt(np.mean(weights * weights)))
    info = {
        "name": words("name", 96) or f"{make} {gear}".strip() or _clean_text(Path(source_name).stem),
        "version": version.strip(),
        "architecture": architecture,
        "sample_rate": round(float(sample_rate), 1),
        "modeled_by": words("modeled_by", 96),
        "gear_make": make,
        "gear_model": gear,
        "gear_type": words("gear_type", 32) or "amp",
        "tone_type": words("tone_type", 32),
        "input_level_dbu": round(level("input_level_dbu", 12.0, -60.0, 60.0), 2),
        "output_level_dbu": round(level("output_level_dbu", 12.0, -60.0, 60.0), 2),
        "loudness_db": round(level("loudness", -18.0, -60.0, 60.0), 2),
        "has_loudness": _is_num(meta.get("loudness")),
        "meta_gain": round(level("gain", 0.5, 0.0, 1.0), 3),
        "num_layers": cfg["num_layers"],
        "weight_count": int(weights.size),
        "weight_rms": round(rms, 5),
        "weight_bias": round(float(np.mean(weights)), 5),
        # The UI badge follows this: only "neural" means the capture's real weights run
        "inference_mode": MODE_TONE_PROFILE if reason else MODE_NEURAL,
        "mode_reason": reason,
    }
    return NamModel(info, cfg, weights)


def parse_nam_json_text(text: str, source_name: str = "model.nam") -> Dict[str, Any]:
    """Validate and summarize a standard open Neural Amp Modeler (.nam) JSON string."""
    return _parse_nam(text, source_name).info


def _read_nam_text(path: Any) -> str:
    try:
        return _read_file(path, MAX_NAM_BYTES, ".nam file").decode("utf-8-sig")
    except UnicodeDecodeError:
        raise AmpError("invalid .nam file: not valid UTF-8 text") from None


def _file_entry(prefix: str, path: Path) -> Dict[str, Any]:
    p = Path(os.path.realpath(path))
    return {
        "id": _stable_id(prefix, p),
        "path": str(p),
        "filename": p.name,
        "source": "tone3000" if "tone3000" in str(p).lower() else "local",
    }


def parse_nam_file(path: Path) -> Dict[str, Any]:
    p = Path(os.path.expanduser(path))
    return {**parse_nam_json_text(_read_nam_text(p), source_name=p.name), **_file_entry("nam", p)}


# ------------------------------------------------------------------ WAV Reader / Writer
def decode_wav_bytes(data: bytes) -> Tuple[np.ndarray, int]:
    """Decode 16/24/32-bit PCM or 32-bit IEEE float WAV bytes -> (float32 array [frames, ch], sample_rate)."""
    if not isinstance(data, (bytes, bytearray)) or len(data) < 44:
        raise AmpError("WAV data is too small")
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise AmpError("not a valid RIFF/WAVE file")

    pos = 12
    fmt_tag = channels = sample_rate = bits = 0
    pcm = b""
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        pos += 8
        chunk = data[pos:pos + size]
        if cid == b"fmt " and len(chunk) >= 16:
            fmt_tag, channels, sample_rate, _, _, bits = struct.unpack_from("<HHIIHH", chunk, 0)
            if fmt_tag == 0xFFFE and len(chunk) >= 26:
                fmt_tag = struct.unpack_from("<H", chunk, 24)[0]
        elif cid == b"data":
            pcm = chunk
        pos += size + (size & 1)

    if not pcm or channels not in (1, 2):
        raise AmpError("WAV missing valid fmt or data chunk (mono/stereo required)")
    if not MIN_SAMPLE_RATE <= sample_rate <= MAX_FILE_SAMPLE_RATE:
        raise AmpError("unsupported WAV sample rate (expected 8 kHz to 384 kHz)")
    if (fmt_tag, bits) not in ((1, 16), (1, 24), (1, 32), (3, 32)):
        raise AmpError(f"unsupported WAV encoding (format={fmt_tag}, bits={bits})")

    frame = channels * bits // 8
    pcm = bytes(pcm[: len(pcm) // frame * frame])
    if not pcm:
        raise AmpError("WAV contains zero audio frames")
    if fmt_tag == 3:
        samples = np.frombuffer(pcm, dtype="<f4").astype(np.float32)
        if not np.all(np.isfinite(samples)):
            raise AmpError("WAV contains NaN or Inf samples")
    elif bits == 16:
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    elif bits == 24:
        raw = np.frombuffer(pcm, dtype=np.uint8).reshape(-1, 3)
        wide = np.zeros((raw.shape[0], 4), dtype=np.uint8)
        wide[:, 1:] = raw
        samples = (wide.reshape(-1).view("<i4").astype(np.float64) / 2147483648.0).astype(np.float32)
    else:
        samples = (np.frombuffer(pcm, dtype="<i4").astype(np.float64) / 2147483648.0).astype(np.float32)
    return samples.reshape(-1, channels), int(sample_rate)


def encode_wav_pcm16(audio: np.ndarray, sample_rate: int) -> bytes:
    """Encode float32 mono or stereo array to 16-bit PCM WAV bytes."""
    arr = np.nan_to_num(np.asarray(audio, dtype=np.float32), nan=0.0, posinf=1.0, neginf=-1.0)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1 if arr.ndim == 1 else arr.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(np.round(np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes())
    return buf.getvalue()


def inspect_wav_ir(path: Path) -> Dict[str, Any]:
    p = Path(os.path.expanduser(path))
    samples, sr = decode_wav_bytes(_read_file(p, MAX_IR_BYTES, "cab IR"))
    frames, channels = samples.shape
    return {
        "name": _clean_text(p.stem)[:80],
        "sample_rate": sr,
        "channels": channels,
        "frames": int(frames),
        "duration_ms": round(1000.0 * frames / float(sr), 2),
        **_file_entry("ir", p),
    }


# ------------------------------------------------------------------ Library Scanner & Importers
_scan_cache: Dict[str, Tuple[Tuple[int, int], Any]] = {}
_scan_lock = threading.Lock()


def _library_files(amps_dir: Optional[Path] = None, tone3000_dir: Optional[Path] = None) -> Iterator[Path]:
    """Every .nam and .wav in the library folders, once each, real paths."""
    folders = [amps_root(amps_dir), tone3000_drop_dir(tone3000_dir, root_override=amps_dir)]
    if amps_dir is None and tone3000_dir is None and not os.environ.get("HYPNOMIX_AMPS_DIR"):
        folders.append(Path(os.path.expanduser("~/Downloads/Tone3000")))
    seen: set[str] = set()
    walked = 0
    for folder in folders:
        for base, dirs, names in os.walk(folder):
            dirs.sort()
            walked += len(names) + len(dirs)
            for name in sorted(names):
                if os.path.splitext(name)[1].lower() not in (".nam", ".wav"):
                    continue
                real = os.path.realpath(os.path.join(base, name))
                if real in seen:
                    continue
                seen.add(real)
                yield Path(real)
                if len(seen) >= MAX_SCAN_FILES:
                    return
            if walked > MAX_WALK_ENTRIES:
                return


def _inspect_cached(path: Path) -> Any:
    """Summary dict or error text for one library file; parsed again only when the file changes."""
    is_nam = path.suffix.lower() == ".nam"
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size)
        with _scan_lock:
            hit = _scan_cache.get(str(path))
        if hit and hit[0] == stamp:
            return hit[1]
        result: Any = parse_nam_file(path) if is_nam else inspect_wav_ir(path)
    except AmpError as exc:
        result = str(exc)
    except OSError as exc:
        return exc.strerror or "could not be read"
    with _scan_lock:
        if len(_scan_cache) > 4 * MAX_SCAN_FILES:
            _scan_cache.clear()
        _scan_cache[str(path)] = (stamp, result)
    return result


def scan_library(
    amps_dir: Optional[Path] = None,
    tone3000_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Scan local ~/.hypnomix/amps/ and Tone3000 community drop folders for .nam & .wav IRs."""
    root = amps_root(amps_dir)
    nam_models: List[Dict[str, Any]] = []
    user_irs: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    for path in _library_files(amps_dir, tone3000_dir):
        found = _inspect_cached(path)
        if isinstance(found, str):
            errors.append({"file": _clean_text(path.name), "error": found})
        else:
            (nam_models if path.suffix.lower() == ".nam" else user_irs).append(dict(found))
    nam_models.sort(key=lambda m: m["name"].lower())
    user_irs.sort(key=lambda r: r["name"].lower())

    preset_keys = ("id", "name", "category", "tagline", "description", "cab_id")
    return {
        "ok": True,
        "presets": [{**{k: r[k] for k in preset_keys}, "params": dict(r["params"])} for r in BUILTIN_RIGS],
        "cabs": [
            {**{k: c[k] for k in ("id", "name", "category", "description")}, "builtin": True}
            for c in BUILTIN_CABS
        ],
        "nam_models": nam_models,
        "user_irs": user_irs,
        "errors": errors[:25],
        "directories": {  # labels for the UI, never absolute home paths
            "amps_dir": display_path(root, root),
            "tone3000_dir": display_path(tone3000_drop_dir(tone3000_dir, root_override=amps_dir), root),
        },
        "tone3000_url": TONE3000_URL,
    }


def import_nam(
    filename: str,
    content_text: str,
    amps_dir: Optional[Path] = None,
    tone3000_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate and save a dropped .nam capture into the drop folder. Existing files are kept."""
    safe_name = _sanitize_filename(filename, ".nam")
    parse_nam_json_text(content_text, source_name=safe_name)
    data = content_text.encode("utf-8")
    if len(data) > MAX_NAM_BYTES:
        raise AmpError(f".nam file is larger than {MAX_NAM_BYTES // MB} MB")
    folder = tone3000_drop_dir(tone3000_dir, root_override=amps_dir)
    return parse_nam_file(_write_unique(folder, safe_name, data))


def import_ir(
    filename: str,
    wav_bytes: bytes,
    amps_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Validate and save a dropped .wav cab IR into the library. Existing files are kept."""
    if not isinstance(wav_bytes, (bytes, bytearray)) or len(wav_bytes) > MAX_IR_BYTES:
        raise AmpError(f"cab IR is empty or larger than {MAX_IR_BYTES // MB} MB")
    safe_name = _sanitize_filename(filename, ".wav")
    decode_wav_bytes(bytes(wav_bytes))
    return inspect_wav_ir(_write_unique(amps_root(amps_dir) / "irs", safe_name, bytes(wav_bytes)))


# ------------------------------------------------------------------ Tone Match from Reference
def analyze_reference_audio(samples: np.ndarray, sample_rate: int) -> Dict[str, Any]:
    """Analyze 5-band spectral energy profile + crest factor using pure Python/NumPy."""
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim == 2:
        mono = np.mean(arr, axis=1)
    else:
        mono = arr.reshape(-1)

    mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)
    if mono.size < 64:
        raise AmpError("reference audio clip is too short to analyze")

    # Trim silence at edges and cap at 20 seconds for responsive analysis
    max_samples = int(min(mono.size, sample_rate * 20))
    mono = mono[:max_samples]
    mono = mono - float(np.mean(mono))

    rms = float(np.sqrt(np.mean(mono * mono)))
    peak = float(np.max(np.abs(mono)))
    peak_995 = float(np.percentile(np.abs(mono), 99.5))
    if rms < 1e-7:
        raise AmpError("reference audio clip is silent")

    rms_dbfs = 20.0 * math.log10(max(rms, 1e-9))
    peak_dbfs = 20.0 * math.log10(max(peak, 1e-9))
    crest_db = 20.0 * math.log10(max(peak_995, rms) / max(rms, 1e-9))

    # Welch-style averaged power spectrum (4096-pt Hann windows, 50% overlap)
    nfft = 4096 if mono.size >= 4096 else int(2 ** max(8, math.floor(math.log2(mono.size))))
    hop = max(1, nfft // 2)
    win = np.hanning(nfft)
    win_norm = float(np.sum(win * win))

    psd = np.zeros(nfft // 2 + 1, dtype=np.float64)
    n_frames = 0
    if mono.size <= nfft:
        padded = np.zeros(nfft, dtype=np.float64)
        padded[: mono.size] = mono
        spec = np.fft.rfft(padded * win)
        psd += (spec.real ** 2 + spec.imag ** 2) / max(win_norm, 1e-12)
        n_frames = 1
    else:
        for start in range(0, mono.size - nfft + 1, hop):
            seg = mono[start : start + nfft] * win
            spec = np.fft.rfft(seg)
            psd += (spec.real ** 2 + spec.imag ** 2) / max(win_norm, 1e-12)
            n_frames += 1
        psd /= max(1, n_frames)

    freqs = np.fft.rfftfreq(nfft, d=1.0 / float(sample_rate))
    total_power = float(np.sum(psd[(freqs >= 35.0) & (freqs <= 16000.0)])) + 1e-18

    bands_db: Dict[str, float] = {}
    for band_name, f_lo, f_hi, _ in TONE_BANDS:
        mask = (freqs >= f_lo) & (freqs < f_hi)
        if np.any(mask):
            bp = float(np.sum(psd[mask]))
            bands_db[band_name] = round(10.0 * math.log10(max(bp / total_power, 1e-6)), 2)
        else:
            bands_db[band_name] = -30.0

    # Spectral centroid (Hz)
    mag = np.sqrt(np.maximum(psd, 0.0))
    centroid_hz = float(np.sum(freqs * mag) / (np.sum(mag) + 1e-12))

    if crest_db >= 14.0:
        dynamic_class = "very-dynamic"
    elif crest_db >= 10.0:
        dynamic_class = "expressive"
    elif crest_db >= 7.0:
        dynamic_class = "saturated"
    else:
        dynamic_class = "dense"

    return {
        "sample_rate": int(sample_rate),
        "duration_sec": round(mono.size / float(sample_rate), 3),
        "rms_dbfs": round(rms_dbfs, 2),
        "peak_dbfs": round(peak_dbfs, 2),
        "crest_db": round(crest_db, 2),
        "spectral_centroid_hz": round(centroid_hz, 1),
        "dynamic_class": dynamic_class,
        "bands_db": bands_db,
    }


def _infer_nam_profile(model: Dict[str, Any]) -> Dict[str, float]:
    """Map a local .nam model's metadata to an approximate spectral + crest signature."""
    tone = f"{model.get('tone_type', '')} {model.get('gear_type', '')} {model.get('name', '')}".lower()
    if "bass" in tone:
        base = dict(_RIG_BY_ID["warm-bass-di"]["target_profile"])
    elif "acoustic" in tone:
        base = dict(_RIG_BY_ID["acoustic-mic"]["target_profile"])
    elif any(k in tone for k in ("high", "metal", "lead", "djent", "5150", "recto")):
        base = dict(_RIG_BY_ID["modern-high-gain"]["target_profile"])
    elif any(k in tone for k in ("crunch", "marshall", "plexi", "jcm", "brit")):
        base = dict(_RIG_BY_ID["british-crunch"]["target_profile"])
    elif any(k in tone for k in ("clean", "twin", "jazz", "jc")):
        base = dict(_RIG_BY_ID["clean-twin"]["target_profile"])
    else:
        base = dict(_RIG_BY_ID["edge-tweed"]["target_profile"])

    meta_gain = float(model.get("meta_gain", 0.5))
    base["crest_db"] = max(5.5, min(15.5, 15.0 - 9.0 * meta_gain))
    return base


def _profile_distance(measured: Dict[str, Any], target: Dict[str, float]) -> float:
    b_meas = measured["bands_db"]
    # Band-weighted L2 distance + crest factor distance
    band_weights = {"low": 1.35, "low_mid": 1.0, "mid": 1.15, "presence": 1.1, "air": 1.15}
    dist_sq = 0.0
    for name, w in band_weights.items():
        diff = float(b_meas[name]) - float(target[name])
        dist_sq += w * (diff * diff)
    crest_diff = float(measured["crest_db"]) - float(target["crest_db"])
    dist_sq += 2.2 * (crest_diff * crest_diff)
    return math.sqrt(dist_sq / 7.95)


def tone_match_reference(
    audio_path: Optional[str] = None,
    wav_bytes: Optional[bytes] = None,
    samples: Optional[np.ndarray] = None,
    sample_rate: int = 48000,
    amps_dir: Optional[Path] = None,
    tone3000_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Match a reference clip to the closest built-in or local .nam rig + gentle dynamic-safe post-EQ."""
    loaded = _load_audio(audio_path, wav_bytes, samples, sample_rate)
    if loaded is None:
        raise AmpError("choose a reference clip to match")
    arr, sr = loaded

    analysis = analyze_reference_audio(arr, sr)
    candidates: List[Dict[str, Any]] = []

    for rig in BUILTIN_RIGS:
        dist = _profile_distance(analysis, rig["target_profile"])
        conf = round(math.exp(-dist / 10.5), 3)
        candidates.append({
            "kind": "builtin",
            "id": rig["id"],
            "name": rig["name"],
            "category": rig["category"],
            "cab_id": rig["cab_id"],
            "distance": round(dist, 3),
            "confidence": conf,
            "target_profile": rig["target_profile"],
            "base_params": dict(rig["params"]),
        })

    lib = scan_library(amps_dir=amps_dir, tone3000_dir=tone3000_dir)
    for model in lib["nam_models"]:
        prof = _infer_nam_profile(model)
        dist = _profile_distance(analysis, prof)
        conf = round(math.exp(-dist / 10.5), 3)
        candidates.append({
            "kind": "nam",
            "id": model["id"],
            "name": model["name"],
            "category": model.get("tone_type") or model.get("gear_type") or "nam",
            "cab_id": "cab-1x12-open" if "bass" not in (model.get("gear_type", "").lower()) else "cab-1x15-bass",
            "distance": round(dist, 3),
            "confidence": conf,
            "target_profile": prof,
            "base_params": {
                "gain": model.get("meta_gain", 0.5),
                "bass": 0.52, "mid": 0.52, "treble": 0.54, "presence": 0.52,
                "master": 0.70, "sag": 0.45, "cab_mix": 1.0,
                "input_trim_db": 0.0, "bypass": False,
            },
        })

    candidates.sort(key=lambda c: c["distance"])
    best = candidates[0]
    runners = candidates[1:4]

    # Gentle post-EQ curve (damped 0.55x and clamped to +/-4.5 dB to keep tone organic & phase-safe)
    post_eq: List[Dict[str, Any]] = []
    eq_by_band: Dict[str, float] = {}
    for band_name, f_lo, f_hi, center_hz in TONE_BANDS:
        delta = (float(analysis["bands_db"][band_name]) - float(best["target_profile"][band_name])) * 0.55
        gain_db = round(max(-4.5, min(4.5, delta)), 2)
        eq_by_band[band_name] = gain_db
        post_eq.append({
            "band": band_name,
            "freq_hz": center_hz,
            "range_hz": [f_lo, f_hi],
            "gain_db": gain_db,
        })

    # Tune suggested amp knobs while explicitly protecting human pick dynamics
    params = dict(best["base_params"])
    crest = float(analysis["crest_db"])
    # Adjust amp EQ gently toward reference tilt
    params["bass"] = round(max(0.20, min(0.85, params["bass"] + eq_by_band["low"] * 0.025)), 3)
    params["mid"] = round(max(0.20, min(0.85, params["mid"] + eq_by_band["mid"] * 0.025)), 3)
    params["treble"] = round(max(0.20, min(0.85, params["treble"] + eq_by_band["presence"] * 0.025)), 3)
    params["presence"] = round(max(0.20, min(0.85, params["presence"] + eq_by_band["air"] * 0.020)), 3)

    # Human-dynamics guard: never squash expressive playing!
    if crest >= 12.0:
        params["gain"] = round(min(params["gain"], 0.52), 3)
        params["sag"] = round(max(0.25, min(0.58, params["sag"])), 3)
        dynamics_note = (
            f"Reference has open human dynamics ({crest:.1f} dB crest). "
            "Kept preamp gain restrained and Human Touch responsive so soft picking stays clean and expressive."
        )
    elif crest >= 8.0:
        params["sag"] = round(max(0.35, min(0.68, params["sag"])), 3)
        dynamics_note = (
            f"Reference has musical touch-driven saturation ({crest:.1f} dB crest). "
            "Balanced Human Touch / Sag to preserve pick attack while matching harmonic bloom."
        )
    else:
        params["sag"] = round(max(0.25, min(0.45, params["sag"])), 3)
        dynamics_note = (
            f"Reference is densely saturated ({crest:.1f} dB crest). "
            "Matched drive & cab voicing while capping sag so your human pick articulation still cuts through."
        )

    def _public_cand(c: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "kind": c["kind"],
            "id": c["id"],
            "name": c["name"],
            "category": c["category"],
            "cab_id": c["cab_id"],
            "confidence": c["confidence"],
            "distance": c["distance"],
        }

    return {
        "ok": True,
        "analysis": analysis,
        "recommended_rig": _public_cand(best),
        "runner_up_rigs": [_public_cand(r) for r in runners],
        "post_eq": post_eq,
        "suggested_params": params,
        "human_dynamics_note": dynamics_note,
    }


# ------------------------------------------------------------------ Compiled HypnoAmp engine
NATIVE_ABI = 2
_METER_BLOCK = 512  # both engines report touch & sag from the same instants


class _NativeParams(ctypes.Structure):
    _fields_ = [(k, ctypes.c_float) for k in (
        "gain", "bass", "mid", "treble", "presence", "master", "sag", "cab_mix", "input_trim_db",
    )] + [("bypass", ctypes.c_int)]


class _NativeNamInfo(ctypes.Structure):  # leading fields of hx_nam_info_t
    _fields_ = [
        ("valid", ctypes.c_int), ("architecture", ctypes.c_int), ("mode", ctypes.c_int),
        ("mode_reason", ctypes.c_char * 96),
    ]


_native_cache: Dict[str, Optional[ctypes.CDLL]] = {}


def _native_candidates() -> List[str]:
    env = os.environ.get("HYPNOMIX_HYPNOAMP_LIB")
    if env:
        return [os.path.expanduser(env)]
    name = {"win32": "hypnoamp.dll", "darwin": "libhypnoamp.dylib"}.get(sys.platform, "libhypnoamp.so")
    return [str(Path(__file__).with_name("native") / name), str(_hypnomix_home() / "lib" / name)]


def _bind_native(path: str) -> Optional[ctypes.CDLL]:
    fp, sz, u32 = ctypes.POINTER(ctypes.c_float), ctypes.c_size_t, ctypes.c_uint32
    vp, ci, cs = ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p
    try:
        lib = ctypes.CDLL(path)
        if lib.hx_amp_abi_version() != NATIVE_ABI:
            return None
        for fn, res, args in (
            ("hx_amp_create", vp, [ctypes.c_float]),
            ("hx_amp_free", None, [vp]),
            ("hx_amp_prime", None, [vp]),
            ("hx_amp_set_rig", None, [vp, ci, ci]),
            ("hx_amp_set_params", None, [vp, ctypes.POINTER(_NativeParams)]),
            ("hx_amp_load_builtin_cab", ci, [vp, ci]),
            ("hx_amp_load_ir", ci, [vp, fp, fp, u32, ctypes.c_float, ci]),
            ("hx_amp_load_nam_json", ci, [vp, cs, sz, cs, sz]),
            ("hx_amp_get_nam_info", ctypes.POINTER(_NativeNamInfo), [vp]),
            ("hx_nam_describe", ci, [cs, sz, cs, sz]),
            ("hx_amp_get_latency", u32, [vp]),
            ("hx_amp_get_meters", None, [vp, fp, fp]),
            ("hx_amp_process_mono", None, [vp, fp, fp, u32]),
            ("hx_amp_process_stereo", None, [vp, fp, fp, fp, fp, u32]),
        ):
            getattr(lib, fn).restype = res
            getattr(lib, fn).argtypes = args
        return lib
    except (OSError, AttributeError):
        return None


def _native_library() -> Optional[ctypes.CDLL]:
    """The compiled engine from $HYPNOMIX_HYPNOAMP_LIB, app/native/ or <HypnoMix home>/lib, if installed."""
    for path in _native_candidates():
        if path not in _native_cache and os.path.isfile(path):
            _native_cache[path] = _bind_native(path)
        if _native_cache.get(path) is not None:
            return _native_cache[path]
    return None


class Render(NamedTuple):
    audio: np.ndarray           # [frames, channels]
    sag_db: float               # deepest power-amp sag
    touch_clean: float          # average touch cleanup, 1 = none
    nam_mode: Optional[str]     # how the capture was really played
    nam_reason: str


def _render_native(lib: ctypes.CDLL, dry: np.ndarray, sr: int, rig: Dict[str, Any], p: Dict[str, float],
                   cab_index: int, ir: Optional[Tuple[np.ndarray, int]], nam_text: Optional[str]) -> Render:
    fp = ctypes.POINTER(ctypes.c_float)
    amp = lib.hx_amp_create(float(sr))
    if not amp:
        raise AmpError("the amp engine could not start at this sample rate")
    try:
        lib.hx_amp_set_rig(amp, rig["c_index"], 0)
        lib.hx_amp_set_params(amp, ctypes.byref(_NativeParams(**p, bypass=0)))
        if ir is None:
            rc = lib.hx_amp_load_builtin_cab(amp, cab_index)
        else:
            chans = [np.ascontiguousarray(ir[0][:, c], dtype=np.float32) for c in range(ir[0].shape[1])]
            ptrs = [c.ctypes.data_as(fp) for c in chans]
            rc = lib.hx_amp_load_ir(amp, ptrs[0], ptrs[1] if len(ptrs) == 2 else None,
                                    len(chans[0]), float(ir[1]), 1)
        if rc != 0:
            raise AmpError("this cab IR is silent or cannot be used")
        mode, reason = None, ""
        if nam_text is not None:
            raw = nam_text.encode("utf-8")
            err = ctypes.create_string_buffer(128)
            if lib.hx_amp_load_nam_json(amp, raw, len(raw), err, len(err)) != 0:
                raise AmpError(err.value.decode("utf-8", "replace") or "this capture cannot be used")
            info = lib.hx_amp_get_nam_info(amp).contents
            mode = MODE_NEURAL if info.mode == 1 else MODE_TONE_PROFILE
            reason = info.mode_reason.decode("utf-8", "replace")
        lib.hx_amp_prime(amp)

        late = lib.hx_amp_get_latency(amp)  # run on for this long, then cut it off the front
        padded = np.concatenate([dry, np.zeros((late, dry.shape[1]), dtype=dry.dtype)])
        src = [np.ascontiguousarray(padded[:, c], dtype=np.float32) for c in range(dry.shape[1])]
        out = [np.zeros_like(c) for c in src]
        sag, touch = ctypes.c_float(), ctypes.c_float()
        meters = []
        for i in range(0, len(src[0]), _METER_BLOCK):
            bufs = [a[i:i + _METER_BLOCK].ctypes.data_as(fp) for a in (*src, *out)]
            run = lib.hx_amp_process_mono if len(src) == 1 else lib.hx_amp_process_stereo
            run(amp, *bufs, min(_METER_BLOCK, len(src[0]) - i))
            lib.hx_amp_get_meters(amp, ctypes.byref(sag), ctypes.byref(touch))
            meters.append((sag.value, touch.value))
        m = np.asarray(meters)
        return Render(np.stack(out, axis=1)[late:], float(m[:, 0].min()), float(m[:, 1].mean()), mode, reason)
    finally:
        lib.hx_amp_free(amp)


# ------------------------------------------------------------------ Pure-NumPy renderer: filters
Response = Callable[[np.ndarray], np.ndarray]  # frequency response, given z^-1 on the unit circle


def _biquad_coeffs(kind: str, sr: float, freq: float, q: float, gain_db: float = 0.0) -> Tuple[float, float, float, float, float]:
    freq = _clamp(float(freq), 18.0, 0.45 * sr)
    q = _clamp(float(q), 0.25, 12.0)
    gain_db = _clamp(float(gain_db), -24.0, 24.0)
    w0 = 2.0 * math.pi * freq / sr
    cw = math.cos(w0)
    al = math.sin(w0) / (2.0 * q)
    A = 10.0 ** (gain_db / 40.0)

    if kind in ("lp", "hp"):
        s = -1.0 if kind == "lp" else 1.0
        b0, b1, b2 = (1.0 + s * cw) * 0.5, -s * (1.0 + s * cw), (1.0 + s * cw) * 0.5
        a0, a1, a2 = 1.0 + al, -2.0 * cw, 1.0 - al
    elif kind == "peak":
        b0, b1, b2 = 1.0 + al * A, -2.0 * cw, 1.0 - al * A
        a0, a1, a2 = 1.0 + al / A, -2.0 * cw, 1.0 - al / A
    elif kind in ("loshelf", "hishelf"):
        s = 1.0 if kind == "loshelf" else -1.0
        beta = 2.0 * math.sqrt(A) * al
        b0 = A * ((A + 1.0) - s * (A - 1.0) * cw + beta)
        b1 = s * 2.0 * A * ((A - 1.0) - s * (A + 1.0) * cw)
        b2 = A * ((A + 1.0) - s * (A - 1.0) * cw - beta)
        a0 = (A + 1.0) + s * (A - 1.0) * cw + beta
        a1 = -s * 2.0 * ((A - 1.0) + s * (A + 1.0) * cw)
        a2 = (A + 1.0) + s * (A - 1.0) * cw - beta
    else:
        raise ValueError(f"unknown filter type: {kind}")
    return (b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0)


def _biquad(kind: str, sr: float, freq: float, q: float, gain_db: float = 0.0) -> Response:
    b0, b1, b2, a1, a2 = _biquad_coeffs(kind, sr, freq, q, gain_db)
    return lambda z: (b0 + z * (b1 + z * b2)) / (1.0 + z * (a1 + z * a2))


def _allpass(*coefs: float) -> Response:
    def response(z: np.ndarray) -> np.ndarray:
        out = np.ones_like(z)
        for c in coefs:
            out *= (c + z) / (1.0 + c * z)
        return out
    return response


def _dc_blocker(sr: float) -> Response:
    pole = (1.0 - 0.0010) ** (48000.0 / sr)
    return lambda z: (1.0 - z) / (1.0 - pole * z)


def _fft_size(n: int) -> int:
    return 1 << (max(n, 256) - 1).bit_length()


def _filter(x: np.ndarray, ring: int, *responses: Response) -> np.ndarray:
    """Causal filtering of [frames, channels]. `ring` samples of padding hold the filters' decay."""
    n = x.shape[0]
    size = _fft_size(n + ring)
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(size))
    H = np.ones_like(z)
    for response in responses:
        H *= response(z)
    return np.fft.irfft(np.fft.rfft(x, n=size, axis=0) * H[:, None], n=size, axis=0)[:n]


def _fir(x: np.ndarray, taps: np.ndarray) -> np.ndarray:
    """Causal convolution of [frames, channels] with [taps, channels]."""
    n = x.shape[0]
    size = _fft_size(n + taps.shape[0])
    X = np.fft.rfft(x, n=size, axis=0) * np.fft.rfft(taps, n=size, axis=0)
    return np.fft.irfft(X, n=size, axis=0)[:n]


# ------------------------------------------------------------------ 4x oversampled tube stages
# The engine's polyphase half-band filters, and its averaging shaper: each 4x output is the mean of
# the curve over the straight line between neighbouring 4x inputs, which cancels aliasing.
_HA0 = _allpass(0.0575171854, 0.3922044347, 0.7139114284, 0.9042701537)
_HA1 = _allpass(0.2059330315, 0.5693387833, 0.8229583565, 0.9694581539)
_HB0 = _allpass(0.06701349065, 0.4991291267)
_HB1 = _allpass(0.2468767582, 0.8095984264)
_OS_RING = 2048
_SUB_POINTS = np.array([0.125, 0.375, 0.625, 0.875])


def _interleave(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.stack([a, b], axis=1).reshape(2 * a.shape[0], a.shape[1])


def _shape_4x(x: np.ndarray, curve: Callable[[np.ndarray, slice], np.ndarray]) -> np.ndarray:
    """Run `curve(points, frames)` at 4x. `points` is [frames, 16, channels]."""
    n, ch = x.shape
    s = _interleave(_filter(x, _OS_RING, _HA0), _filter(x, _OS_RING, _HA1))
    s = _interleave(_filter(s, _OS_RING, _HB0), _filter(s, _OS_RING, _HB1))
    prev = np.concatenate([np.zeros((1, ch)), s[:-1]])
    out = np.empty_like(s)
    for i in range(0, n, 1 << 15):
        frames = slice(i, min(n, i + (1 << 15)))
        fine = slice(4 * frames.start, 4 * frames.stop)
        a, b = prev[fine][:, None, :], s[fine][:, None, :]
        points = a + _SUB_POINTS[None, :, None] * (b - a)
        shaped = curve(points.reshape(-1, 16, ch), frames)
        out[fine] = shaped.reshape(-1, 4, ch).mean(axis=1)
    s = 0.5 * (_filter(out[1::2], _OS_RING, _HB0) + _filter(out[0::2], _OS_RING, _HB1))
    return 0.5 * (_filter(s[1::2], _OS_RING, _HA0) + _filter(s[0::2], _OS_RING, _HA1))


def _soft_clip(x: np.ndarray, gain: np.ndarray, limit: float) -> np.ndarray:
    return limit * _shape_4x(x, lambda v, frames: np.tanh(v * (gain[frames, None, None] / limit)))


# ------------------------------------------------------------------ Touch & sag envelopes
def _touch_and_sag(level: np.ndarray, sr: float, sag: float, gain: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per-sample touch cleanup, power-amp gain and sag gain, from the engine's causal followers."""
    def coef(at_48k: float) -> float:
        return 1.0 - (1.0 - at_48k) ** (48000.0 / sr)

    fast_up, fast_down, slow_up, slow_down = coef(0.014), coef(0.00085), coef(0.0012), coef(0.00012)
    depth = sag * 1.45 * (0.5 + gain)
    fast = slow = 0.0
    rail = 1.0
    fasts, slows, rails = [], [], []
    for v in level.tolist():
        fast += (fast_up if v > fast else fast_down) * (v - fast)
        slow += (slow_up if v > slow else slow_down) * (v - slow)
        rail += slow_up * (1.0 / (1.0 + depth * slow) - rail)
        fasts.append(fast)
        slows.append(slow)
        rails.append(rail)
    f, s, r = np.asarray(fasts), np.asarray(slows), np.asarray(rails)
    touch = 1.0 - sag * 0.52 * (1.0 - np.minimum(f * 3.8, 1.0))
    lift = 1.0 + sag * 0.35 * np.clip((f - s) * 2.5, 0.0, 0.65)
    return touch, r * lift, r


# ------------------------------------------------------------------ Cabinet IRs
def _builtin_cab_ir(cab: Dict[str, Any]) -> np.ndarray:
    """A built-in cab as [128, 2] taps at 48 kHz, where all of them are voiced."""
    sr, n = 48000.0, 128
    imp = np.zeros((n, 2))
    imp[0] = 1.0
    imp[int(_clamp(cab["room_ms"] * 0.001 * sr, 8, n - 16)), 0] += cab["room_gain"]
    imp[int(_clamp((cab["room_ms"] + 0.35) * 0.001 * sr, 10, n - 12)), 1] -= cab["room_gain"] * 0.85
    y = _filter(
        imp, 24000,
        _biquad("hp", sr, cab["hpf_hz"], 0.72),
        _biquad("lp", sr, cab["lpf_hz"], 0.78),
        _biquad("peak", sr, cab["res1_hz"], cab.get("res1_q", 1.6), cab["res1_db"]),
        _biquad("peak", sr, cab["res2_hz"], cab.get("res2_q", 1.8), cab["res2_db"]),
        _biquad("peak", sr, cab["notch_hz"], cab.get("notch_q", 2.0), cab["notch_db"]),
    )
    y[-16:] *= 0.5 * (1.0 + np.cos(np.pi * np.arange(16) / 16.0))[:, None]
    return y


def _fade_tail(taps: np.ndarray, n: int) -> None:
    taps[-n:] *= 0.5 * (1.0 + np.cos(np.pi * np.arange(1, n + 1) / n))[:, None]


def _prepare_ir(ir: np.ndarray, ir_sr: int, sr: int) -> Tuple[np.ndarray, int]:
    """Level an IR and resample it to the project rate. Returns taps and the lead-in in samples."""
    keep = math.ceil(2048 * ir_sr / 48000)
    src = np.asarray(ir[:keep], dtype=np.float64).copy()
    if len(ir) > keep > 64:
        _fade_tail(src, int(_clamp(int(32 * ir_sr / 48000), 8, keep // 2)))
    # Levels are measured as if at 48 kHz, so an IR is equally loud at any sample rate
    to_ref = ir_sr / 48000.0
    energy = float(np.mean(np.sum(src * src, axis=0))) * to_ref
    peak = float(np.max(np.abs(src))) * to_ref
    norm = 1.0
    if energy > 1e-12:
        norm = 1.0 / math.sqrt(energy)
        if peak * norm > 3.5:
            norm = 3.5 / peak
        norm = _clamp(norm, 0.05, 12.0)

    cap = min(8192, math.ceil(2048 * sr / 48000))
    if sr == ir_sr:
        return src[:cap] * norm, 0
    ratio = sr / ir_sr
    lead = math.ceil(12 * max(1.0, ratio))
    length = min(cap, math.ceil((len(src) - 1) * ratio) + 2 * lead + 1)
    fc = min(1.0, ratio)
    half = 12.0 / fc
    t = (np.arange(length) - lead) / ratio
    k = np.ceil(t - half).astype(int)[:, None] + np.arange(int(2 * half) + 1)
    u = t[:, None] - k
    kernel = fc * np.sinc(fc * u) * np.i0(8.0 * np.sqrt(np.clip(1.0 - (u / half) ** 2, 0.0, None))) / np.i0(8.0)
    kernel[(np.abs(u) >= half) | (k < 0) | (k >= len(src))] = 0.0
    taps = np.einsum("ij,ijc->ic", kernel, src[np.clip(k, 0, len(src) - 1)]) * (norm / ratio)
    if length == cap and length > 64:
        _fade_tail(taps, 32)
    return taps, lead


# ------------------------------------------------------------------ Neural capture inference
_CURVES: Dict[str, Callable[[np.ndarray], np.ndarray]] = {
    "Tanh": np.tanh,
    "Hardtanh": lambda x: np.clip(x, -1.0, 1.0),
    "Fasttanh": lambda x: (
        x * (2.45550750702956 + 2.45550750702956 * np.abs(x)
             + (0.893229853513558 + 0.821226666969744 * np.abs(x)) * x * x)
        / (2.44506634652299 + (2.44506634652299 + x * x) * np.abs(x + 0.814642734961073 * x * np.abs(x)))
    ),
    "ReLU": lambda x: np.maximum(x, 0.0),
    "LeakyReLU": lambda x: np.where(x > 0.0, x, 0.01 * x),
    "Sigmoid": lambda x: _sigmoid(x),
}


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 0.5 + 0.5 * np.tanh(0.5 * x)


class _Weights:
    def __init__(self, flat: np.ndarray):
        self.flat, self.pos = flat, 0

    def take(self, *shape: int) -> np.ndarray:
        n = math.prod(shape)
        self.pos += n
        return self.flat[self.pos - n:self.pos].reshape(shape)


def _run_wavenet(nam: NamModel, x: np.ndarray) -> np.ndarray:
    """All samples of one channel, layer by layer. x[0] must be silence: it sets the starting state."""
    w = _Weights(nam.weights.astype(np.float32))
    cond = x.astype(np.float32)[:, None]
    cur, head = cond, None
    for a in nam.config["arrays"][: nam.config["num_layers"]]:
        c, k = a["channels"], a["kernel_size"]
        z_n = 2 * c if a["gated"] else c
        cur = cur @ w.take(c, a["input_size"]).T
        acc = np.zeros_like(cur) if head is None else head
        curve = _CURVES[a["activation"]]
        for d in a["dilations"]:
            conv = w.take(z_n, c, k)
            z = w.take(z_n) + cond @ w.take(z_n, 1).T
            past = np.concatenate([np.repeat(cur[:1], (k - 1) * d, axis=0), cur])
            for tap in range(k):
                z += past[tap * d: tap * d + len(cur)] @ conv[:, :, tap].T
            out = curve(z[:, :c])
            if a["gated"]:
                out = out * _sigmoid(z[:, c:])
            acc = acc + out
            cur = cur + out @ w.take(c, c).T + w.take(c)
        head = acc @ w.take(a["head_size"], c).T
        if a["head_bias"]:
            head = head + w.take(a["head_size"])
    return float(w.take(1)[0]) * head[:, 0].astype(np.float64)


def _run_lstm(nam: NamModel, x: np.ndarray, sr: int) -> np.ndarray:
    """One channel, sample by sample, after half a second of silence has settled the network."""
    h = nam.config["hidden_size"]
    w = _Weights(nam.weights)
    # One tanh call per step covers all three gates (sigmoid(g) = 0.5 + 0.5 tanh(g / 2)) and the input
    scale = np.full(4 * h, 0.5)
    scale[2 * h:3 * h] = 1.0
    cells = []
    for i in range(nam.config["num_layers"]):
        n_in = 1 if i == 0 else h
        mat, bias = w.take(4 * h, n_in + h) * scale[:, None], w.take(4 * h) * scale
        state = np.zeros(n_in + h)  # this layer's input, then its own previous output
        state[n_in:] = w.take(h)
        cells.append((mat, bias, state, n_in, w.take(h).copy()))
    head_w, head_b = w.take(h), float(w.take(1)[0])
    warm = sr // 2
    out = np.empty(len(x))
    tanh, dot = np.tanh, np.dot
    for i, inp in enumerate([0.0] * warm + x.tolist()):
        for mat, bias, state, n_in, cs in cells:
            state[:n_in] = inp
            g = tanh(dot(mat, state) + bias)
            cs *= 0.5 + 0.5 * g[h:2 * h]
            cs += (0.5 + 0.5 * g[:h]) * g[2 * h:3 * h]
            inp = state[n_in:] = (0.5 + 0.5 * g[3 * h:]) * tanh(cs)
        if i >= warm:
            out[i - warm] = dot(head_w, inp)
    return out + head_b


def _run_linear(nam: NamModel, x: np.ndarray) -> np.ndarray:
    taps = nam.weights[:-1] if nam.config["bias"] else nam.weights
    bias = float(nam.weights[-1]) if nam.config["bias"] else 0.0
    return bias + _fir(x[:, None], taps[:, None])[:, 0]


def _resample_audio(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Band-limited conversion of one channel (offline, no added delay)."""
    g = math.gcd(sr_in, sr_out)
    step_in, step_out = sr_in // g, sr_out // g
    blocks = -(-(len(x) + 4096) // step_in)
    n_in, n_out = blocks * step_in, blocks * step_out
    spec = np.fft.rfft(x, n=n_in)
    bins = min(n_in, n_out) // 2 + 1
    full = np.zeros(n_out // 2 + 1, dtype=complex)
    full[:bins] = spec[:bins]
    return np.fft.irfft(full, n=n_out)[: -(-len(x) * sr_out // sr_in)] * (n_out / n_in)


def _neural_preamp(nam: NamModel, x: np.ndarray, sr: int) -> np.ndarray:
    model_sr = int(nam.info["sample_rate"] + 0.5)
    level = 1.0
    if nam.info["has_loudness"]:  # captures sit at the same level as the built-in rigs
        level = 10.0 ** (_clamp(-12.0 - nam.info["loudness_db"], -24.0, 24.0) / 20.0)
    out = np.empty_like(x)
    for ch in range(x.shape[1]):
        v = x[:, ch] if sr == model_sr else _resample_audio(x[:, ch], sr, model_sr)
        v = np.concatenate([[0.0], v])  # one silent sample first, to know the resting output
        with np.errstate(over="ignore", invalid="ignore"):
            if nam.info["architecture"] == "WaveNet":
                y = _run_wavenet(nam, v)
            elif nam.info["architecture"] == "LSTM":
                y = _run_lstm(nam, v, model_sr)
            else:
                y = _run_linear(nam, v)
        bad = np.flatnonzero(~np.isfinite(y))
        if bad.size:
            y[bad[0]:] = 0.0  # a network that blew up stays silent, as in the engine
        y = np.clip(y, -16.0, 16.0)
        y = y[1:] - y[0]
        out[:, ch] = (y if sr == model_sr else _resample_audio(y, model_sr, sr))[: len(x)]
    return _filter(out * level, sr // 2, _dc_blocker(sr))


def _render_numpy(dry: np.ndarray, sr: int, rig: Dict[str, Any], p: Dict[str, float],
                  cab_index: int, ir: Optional[Tuple[np.ndarray, int]], nam_text: Optional[str]) -> Render:
    v = rig["voicing"]
    ring = sr // 2
    x = np.clip(dry.astype(np.float64) * 10.0 ** (p["input_trim_db"] / 20.0), -16.0, 16.0)
    touch, power, rail = _touch_and_sag(np.max(np.abs(x), axis=1), sr, p["sag"], p["gain"])

    nam = mode = None
    reason, prof_drive, prof_asym, prof_out = "", 1.0, 0.0, 1.0
    if nam_text is not None:
        nam = _parse_nam(nam_text, "capture.nam")
        info = nam.info
        mode, reason = info["inference_mode"], info["mode_reason"]
        if mode == MODE_NEURAL and not 0.1249 <= sr / info["sample_rate"] <= 8.001:
            mode, reason = MODE_TONE_PROFILE, _MSG_RATE
        rms = float(np.sqrt(np.mean(nam.weights ** 2)))
        prof_drive = _clamp(0.8 + 2.2 * rms, 0.5, 4.5)
        prof_drive *= 10.0 ** (_clamp((12.0 - info["input_level_dbu"]) * 0.25, -6.0, 6.0) / 20.0)
        prof_asym = _clamp(float(np.mean(nam.weights)) * 0.4, -0.45, 0.45)
        prof_out = 10.0 ** (_clamp((info["output_level_dbu"] - 12.0) * 0.25, -6.0, 6.0) / 20.0)

    # 1. Preamp: the capture itself, or the asymmetric two-stage tube model
    if mode == MODE_NEURAL:
        s = _neural_preamp(nam, x * 10.0 ** ((p["gain"] - 0.5) * 24.0 / 20.0), sr)
    else:
        g = p["gain"]
        drive = v["drive_mult"] * (0.35 + 2.65 * g * g + 0.65 * g) * touch * prof_drive
        even = _clamp(v["asym"] + prof_asym, -0.45, 0.45) * 0.18 * drive
        second = 0.85 + 0.35 * np.minimum(drive, 6.0) / 6.0

        def tubes(u: np.ndarray, frames: slice) -> np.ndarray:
            d = u * drive[frames, None, None]
            first = np.tanh(d + even[frames, None, None] * u * u / (1.0 + np.abs(d)))
            return np.tanh(second[frames, None, None] * first)

        s = _filter(x, ring, _biquad("hp", sr, v["hpf_hz"], 0.707),
                    _biquad("hishelf", sr, 2600.0, 0.707, v["bright_db"] * (1.0 - 0.65 * g)))
        s = prof_out * _filter(_shape_4x(s, tubes), ring, _dc_blocker(sr),
                               _biquad("hp", sr, v["hpf_hz"] * 0.75, 0.65),
                               _biquad("lp", sr, v["lpf_hz"], 0.707))

    # 2. 3-band tone stack + presence
    s = _filter(s, ring,
                _biquad("loshelf", sr, 120.0, 0.707, (p["bass"] - 0.5) * 16.0),
                _biquad("peak", sr, v["mid_hz"], 0.95, (p["mid"] - 0.5) * 14.0),
                _biquad("hishelf", sr, 3200.0, 0.707, (p["treble"] - 0.5) * 16.0),
                _biquad("peak", sr, 4600.0, 0.85, (p["presence"] - 0.5) * 12.0))

    # 3. Power amp. A capture already contains its own power-amp saturation.
    s = s * power[:, None] if mode == MODE_NEURAL else _soft_clip(s, power * v["output_comp"], 1.0)

    # 4. Cabinet
    if ir is not None or cab_index != 0:
        raw, raw_sr = ir if ir is not None else (_builtin_cab_ir(BUILTIN_CABS[cab_index]), 48000)
        taps, lead = _prepare_ir(raw, raw_sr, sr)
        if not np.any(taps):
            raise AmpError("this cab IR is silent or cannot be used")
        if taps.shape[1] < s.shape[1]:
            taps = np.repeat(taps, 2, axis=1)
        direct = np.concatenate([np.zeros((lead, s.shape[1])), s])[: len(s)]
        s = direct + p["cab_mix"] * (_fir(s, taps[:, : s.shape[1]]) - direct)

    # 5. Master volume into the speaker-safe soft clip
    out = np.clip(_soft_clip(s, np.full(len(s), p["master"] * 1.45), 1.35), -2.0, 2.0)
    at = np.minimum(np.arange(_METER_BLOCK - 1, len(s) + _METER_BLOCK - 1, _METER_BLOCK), len(s) - 1)
    sag_db = 20.0 * math.log10(max(float(rail[at].min()), 0.1))
    return Render(out.astype(np.float32), sag_db, float(touch[at].mean()), mode, reason)


# ------------------------------------------------------------------ Offline preview
def _synthesize_di_test_riff(rig_id: str, sr: int = 48000, duration_sec: float = 2.4) -> np.ndarray:
    """Generate a touch-dynamic dry DI test phrase (soft picking -> hard strum) for instant A/B auditioning."""
    n = int(max(0.5, min(MAX_PREVIEW_SEC, duration_sec)) * sr)
    t = np.arange(n, dtype=np.float64) / float(sr)
    out = np.zeros(n, dtype=np.float64)

    if rig_id == "warm-bass-di":
        notes = [(0.0, 82.41, 0.25), (0.55, 98.00, 0.45), (1.10, 110.00, 0.65), (1.65, 82.41, 0.85)]
    else:
        # Soft fingerpicked note -> medium -> full dynamic chord
        notes = [
            (0.00, 196.00, 0.14),
            (0.35, 246.94, 0.18),
            (0.70, 293.66, 0.34),
            (1.15, 196.00, 0.68),
            (1.15, 293.66, 0.56),
            (1.15, 392.00, 0.48),
        ]

    for onset, freq, amp in notes:
        i0 = int(onset * sr)
        if i0 >= n:
            continue
        tn = t[i0:] - onset
        env = (1.0 - np.exp(-tn / 0.004)) * np.exp(-tn / 0.65)
        # Plucked string harmonics (brighter on harder pick)
        harm = (
            1.00 * np.sin(2.0 * np.pi * freq * tn)
            + (0.45 + 0.25 * amp) * np.sin(2.0 * np.pi * 2.0 * freq * tn)
            + (0.20 + 0.20 * amp) * np.sin(2.0 * np.pi * 3.0 * freq * tn)
            + 0.10 * np.sin(2.0 * np.pi * 4.0 * freq * tn)
        )
        out[i0:] += amp * env * harm * 0.45

    return np.clip(out, -0.95, 0.95).astype(np.float32)


def _load_audio(path: Any, wav_bytes: Optional[bytes], samples: Any, sample_rate: Any) -> Optional[Tuple[np.ndarray, int]]:
    """Audio from whichever source was given, as clean [frames, channels]; None when there is none."""
    if samples is not None:
        return _samples(samples), _sample_rate(sample_rate)
    if wav_bytes is not None:
        if len(wav_bytes) > MAX_AUDIO_BYTES:
            raise AmpError(f"audio is larger than {MAX_AUDIO_BYTES // MB} MB")
        audio, sr = decode_wav_bytes(wav_bytes)
    elif path:
        if os.path.splitext(os.fspath(path))[1].lower() != ".wav":
            raise AmpError("audio must be a .wav file")
        audio, sr = decode_wav_bytes(_read_file(path, MAX_AUDIO_BYTES, "audio file"))
    else:
        return None
    return _clean_audio(audio), _sample_rate(sr)


def _preview_params(rig: Dict[str, Any], params: Any) -> Dict[str, float]:
    if params is not None and not isinstance(params, dict):
        raise AmpError("params must be an object of knob values")
    given = params or {}
    p = {
        k: _clamp(_number(given.get(k), k, rig["params"][k]), 0.0, 1.0)
        for k in ("gain", "bass", "mid", "treble", "presence", "master", "sag", "cab_mix")
    }
    p["input_trim_db"] = _clamp(_number(given.get("input_trim_db"), "input_trim_db", 0.0), -18.0, 18.0)
    return p


def _post_eq_filters(post_eq: Any, sr: int) -> List[Response]:
    if post_eq is None:
        return []
    if not isinstance(post_eq, (list, tuple)) or len(post_eq) > MAX_POST_EQ_BANDS:
        raise AmpError(f"post_eq must be a list of up to {MAX_POST_EQ_BANDS} bands")
    filters = []
    for band in post_eq:
        if not isinstance(band, dict):
            raise AmpError("each post_eq band must be an object")
        gain_db = _clamp(_number(band.get("gain_db"), "post_eq gain_db"), -4.5, 4.5)
        freq = _clamp(_number(band.get("freq_hz"), "post_eq freq_hz", 1000.0), 20.0, 20000.0)
        if abs(gain_db) >= 0.15:
            filters.append(_biquad("peak", sr, freq, 0.9, gain_db))
    return filters


def _pick_tone(rig_id: Any, params: Any, cab_id: Any, ir_path: Optional[str]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], Dict[str, float]]:
    """(rig, cab, knob values), checked. The cab is None when only a cab IR was chosen."""
    rig = _RIG_BY_ID.get(rig_id) if isinstance(rig_id, str) else None
    if rig is None:
        raise AmpError("unknown amp rig")
    cab = _CAB_BY_ID.get(cab_id or rig["cab_id"]) if isinstance(cab_id, (str, type(None))) else None
    if cab is None and not ir_path:
        raise AmpError("unknown cabinet")
    return rig, cab, _preview_params(rig, params)


def _in_blocks(x: np.ndarray, sr: int, render: Callable[[np.ndarray], Render]) -> Render:
    """`render(x)`, in blocks of 20 s for long audio, so a whole take never needs gigabytes of memory.

    Each block starts 2 s early: by its own first sample the filters, the sag and a capture's memory have
    settled where one long pass would be. A 10 ms crossfade joins the blocks."""
    step, lead, fade = 20 * sr, 2 * sr, sr // 100
    if len(x) <= step + step // 2:
        return render(x)
    out = np.zeros(x.shape, dtype=np.float32)
    parts = []
    for at in range(0, len(x), step):
        early = min(at, lead)
        part = render(x[at - early: at + step + fade])
        new = part.audio[early:]
        k = min(fade, len(new)) if at else 0
        ramp = (np.arange(k, dtype=np.float32)[:, None] + 0.5) / max(k, 1)
        out[at: at + k] = out[at: at + k] * (1.0 - ramp) + new[:k] * ramp
        out[at + k: at + len(new)] = new[k:]
        parts.append(part)
    return Render(out, min(r.sag_db for r in parts), sum(r.touch_clean for r in parts) / len(parts),
                  parts[0].nam_mode, parts[0].nam_reason)


def _render_tone(dry: np.ndarray, sr: int, rig: Dict[str, Any], cab: Optional[Dict[str, Any]], p: Dict[str, float],
                 ir_path: Optional[str], nam_path: Optional[str], eq: List[Response]) -> Tuple[str, Render]:
    """The whole signal path: capture or rig, tone stack, power amp, cab, post-EQ. Used by Audition and by Print."""
    ir = decode_wav_bytes(_read_file(ir_path, MAX_IR_BYTES, "cab IR")) if ir_path else None
    nam_text = _read_nam_text(nam_path) if nam_path else None
    cab_index = cab["c_index"] if cab else 0

    def with_eq(r: Render) -> Render:
        return r._replace(audio=_filter(r.audio.astype(np.float64), sr // 2, *eq)) if eq else r

    lib = _native_library()
    if lib:
        whole = _render_native(lib, dry, sr, rig, p, cab_index, ir, nam_text)
        return "hypnoamp-native", _in_blocks(whole.audio, sr, lambda x: with_eq(whole._replace(audio=x)))
    return "hypnoamp-numpy", _in_blocks(
        dry, sr, lambda x: with_eq(_render_numpy(x, sr, rig, p, cab_index, ir, nam_text)))


def _below_full_scale(wet: np.ndarray) -> Tuple[np.ndarray, float]:
    """A WAV holds up to 0 dBFS: turn hotter audio down as a whole instead of clipping it."""
    loudest = float(np.max(np.abs(wet)))
    trim = 0.999 / loudest if loudest > 1.0 else 1.0
    return wet * trim, trim


def _as_loud_as(wet: np.ndarray, dry: np.ndarray, sr: int) -> Tuple[np.ndarray, float]:
    """`wet` turned up or down as a whole until it is as loud as `dry`, and by how many dB. It never clips."""
    from hypnomix.app.daw_render import measure_lufs

    loudest = float(np.max(np.abs(wet)))
    was, now = measure_lufs(dry, sr), measure_lufs(wet, sr)
    gain = 10.0 ** ((was - now) / 20.0) if was > -70.0 and now > -70.0 else 1.0
    if loudest * gain > 0.999:
        gain = 0.999 / loudest
    return wet * gain, 20.0 * math.log10(gain)


def render_preview(
    rig_id: str = "edge-tweed",
    params: Optional[Dict[str, Any]] = None,
    cab_id: Optional[str] = None,
    ir_path: Optional[str] = None,
    nam_path: Optional[str] = None,
    post_eq: Optional[List[Dict[str, Any]]] = None,
    bypass: bool = False,
    input_path: Optional[str] = None,
    wav_bytes: Optional[bytes] = None,
    samples: Optional[np.ndarray] = None,
    sample_rate: int = 48000,
    duration_sec: float = 2.4,
    output_path: Optional[str] = None,
    save: bool = False,
) -> Dict[str, Any]:
    """Render an offline wet/dry preview through the HypnoAmp engine (non-destructive).

    With `output_path` the preview is also written there; an existing file is never replaced.
    With `save=True` and no path it gets a fresh name in the previews folder.
    """
    rig, cab, p = _pick_tone(rig_id, params, cab_id, ir_path)
    if isinstance(params, dict) and "bypass" in params:
        bypass = _flag(params["bypass"], "bypass")
    duration = _clamp(_number(duration_sec, "duration_sec", 2.4), 0.5, MAX_PREVIEW_SEC)
    out_file = _guard_output(output_path, [input_path, ir_path, nam_path]) if output_path else None

    loaded = _load_audio(input_path, wav_bytes, samples, sample_rate)
    if loaded is None:
        sr = _sample_rate(sample_rate)
        loaded = _synthesize_di_test_riff(rig["id"], sr=sr, duration_sec=duration)[:, None], sr
    dry, sr = loaded
    dry = dry[: int(MAX_PREVIEW_SEC * sr)]
    eq = _post_eq_filters(post_eq, sr)

    if bypass:
        engine, result = "bypass", Render(dry, 0.0, 1.0, None, "")
    else:
        engine, result = _render_tone(dry, sr, rig, cab, p, ir_path, nam_path, eq)

    wet, trim = _below_full_scale(result.audio)
    wav_out = encode_wav_pcm16(wet, sr)

    if out_file is not None:
        try:
            _write_new(out_file, wav_out)
        except FileExistsError:
            raise AmpError("refusing to overwrite an existing file (non-destructive policy)") from None
    elif save:
        out_file = _write_unique(_previews_dir(), f"amp-preview-{rig['id']}.wav", wav_out)

    rms = float(np.sqrt(np.mean(np.square(wet, dtype=np.float64))))
    peak = float(np.max(np.abs(wet)))
    res: Dict[str, Any] = {
        "ok": True,
        "rig_id": rig["id"],
        "cab_id": "custom-ir" if ir_path else cab["id"],
        "bypass": bool(bypass),
        "sample_rate": sr,
        "duration_sec": round(wet.shape[0] / float(sr), 3),
        "peak_dbfs": round(20.0 * math.log10(max(peak, 1e-9)), 2),
        "rms_dbfs": round(20.0 * math.log10(max(rms, 1e-9)), 2),
        "crest_db": round(20.0 * math.log10(peak / rms), 2) if rms > 1e-9 else 0.0,
        "preview_trim_db": round(20.0 * math.log10(trim), 2),
        "sag_db": round(result.sag_db, 2),
        "touch_clean": round(result.touch_clean, 3),
        "engine": engine,
        "nam_mode": result.nam_mode,
        "nam_mode_reason": result.nam_reason,
        "wav_base64": base64.b64encode(wav_out).decode("ascii"),
    }
    if out_file is not None:
        res["wav_path"] = os.path.realpath(out_file)
    return res


# ------------------------------------------------------------------ REST Route Handler
_AUDIO_REF_ERROR = f"That audio file can't be used. Choose a .wav file up to {MAX_AUDIO_BYTES // MB} MB."


def _request_audio(payload: Dict[str, Any], path_key: str) -> Dict[str, Any]:
    """Audio keyword arguments from a request. Every path problem gets one identical answer."""
    if payload.get("wav_base64") is not None:
        return {"wav_bytes": _decode_base64(payload["wav_base64"], "wav_base64", MAX_AUDIO_BYTES)}
    rate = payload.get("sample_rate")
    if payload.get("samples") is not None:
        return {"samples": _samples(payload["samples"]), "sample_rate": _sample_rate(rate)}
    path = _text(payload.get(path_key), path_key)
    if path is None:
        return {"sample_rate": _sample_rate(rate)}
    try:
        audio, sr = _load_audio(path, None, None, None)
    except (OSError, ValueError):
        raise AmpError(_AUDIO_REF_ERROR) from None
    return {"samples": audio, "sample_rate": sr}


_CLIP_REF_ERROR = ("That clip's audio file can't be used here. It has to be inside the open song's folder: "
                   "consolidate the clip, which writes a copy there, then try again.")


def _open_session_dir() -> Optional[Path]:
    """The folder of the song that is open in the app (never one a request names), or None."""
    from hypnomix.app import daw

    folder = daw.ENGINE._session_dir()
    return Path(os.path.realpath(folder)) if folder and os.path.isdir(folder) else None


class Clip(NamedTuple):
    audio: np.ndarray           # [frames, 1 or 2], the clip's own gain applied
    sample_rate: int
    session: Path               # the open song's folder


def _session_clip(payload: Dict[str, Any], limit_sec: float) -> Clip:
    """The part of its file the selected clip plays, at most `limit_sec` of it.

    `audio_path` is the clip's file; `audio_paths` its two mono files when a stereo import was kept that way.
    Only audio inside the open song's folder is read, and every other path gets one identical answer.
    """
    import soundfile as sf

    from hypnomix.app import daw_stems

    folder = _open_session_dir()
    if folder is None:
        raise AmpError("Open a song and select an audio clip first.")
    wanted = payload.get("audio_paths") or [payload.get("audio_path") or payload.get("input_path")]
    if not isinstance(wanted, list) or len(wanted) > 2:
        raise AmpError("audio_paths must list one or two files")
    offset = _clamp(_number(payload.get("offset_sec"), "offset_sec", 0.0), 0.0, 1e6)
    length = _clamp(_number(payload.get("length_sec"), "length_sec", limit_sec), 0.0, limit_sec)
    gain = 10.0 ** (_clamp(_number(payload.get("gain_db"), "gain_db", 0.0), -60.0, 36.0) / 20.0)

    channels, sr = [], 0
    try:
        for raw in wanted:
            path = os.path.realpath(daw_stems.resolve_audio_path(raw, session_dir=folder))
            if not Path(path).is_relative_to(folder) or not stat.S_ISREG(os.stat(path).st_mode):
                raise AmpError(_CLIP_REF_ERROR)
            with sf.SoundFile(path) as f:
                if channels and f.samplerate != sr:
                    raise AmpError(_CLIP_REF_ERROR)
                sr = f.samplerate
                _sample_rate(sr)                         # an unusable rate is refused before any audio is read
                f.seek(min(f.frames, int(round(offset * sr))))
                channels.append(f.read(int(round(length * sr)), dtype="float32", always_2d=True))
    except (OSError, ValueError, RuntimeError):         # soundfile's own errors are RuntimeErrors
        raise AmpError(_CLIP_REF_ERROR) from None
    if len(channels) == 2:
        n = min(len(c) for c in channels)
        audio = np.concatenate([c[:n, :1] for c in channels], axis=1)
    else:
        audio = channels[0][:, :2]
    if not len(audio):
        raise AmpError("The selected clip has no audio in it.")
    return Clip(_clean_audio(audio * gain), _sample_rate(sr), folder)


def print_clip(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Print the whole selected clip through the rig into a new 24-bit WAV in the song's folder.

    The clip's own file is only read, and an existing print is never replaced (a second one is named `…_2.wav`).
    """
    params = payload.get("params")
    if _flag(payload.get("bypass"), "bypass") or (isinstance(params, dict) and _flag(params.get("bypass"), "bypass")):
        raise AmpError("A/B Bypass is on, so there is no amp tone to print. Turn it off first.")
    length = _number(payload.get("length_sec"), "length_sec", MAX_PRINT_SEC)
    if length > MAX_PRINT_SEC:
        raise AmpError(f"This clip is longer than {MAX_PRINT_SEC / 60:.0f} minutes. Split it and print each part.")
    ir_path = _library_path(payload, "ir", ".wav", "cab IR")
    nam_path = _library_path(payload, "nam", ".nam", "amp capture")
    rig, cab, p = _pick_tone(_text(payload.get("rig_id"), "rig_id") or "edge-tweed", params,
                             None if ir_path else _text(payload.get("cab_id"), "cab_id"), ir_path)
    clip = _session_clip(payload, MAX_PRINT_SEC)
    folder = clip.session / PRINTS_FOLDER
    if os.path.realpath(folder) != str(folder):         # a link would write outside the song
        raise AmpError(f"The song's {PRINTS_FOLDER} folder is a link to another place. Rename it, then print again.")
    track = _text(payload.get("track_name"), "track_name") or "Track"
    tone = _text(payload.get("tone_name"), "tone_name") or rig["name"]
    filename = _sanitize_filename(re.sub(r"[\\/]", "-", f"{track[:60]} - {tone[:60]}"), "wav")

    engine, result = _render_tone(clip.audio, clip.sample_rate, rig, cab, p, ir_path, nam_path,
                                  _post_eq_filters(payload.get("post_eq"), clip.sample_rate))
    wet, level_db = _as_loud_as(result.audio, clip.audio, clip.sample_rate)     # a louder print would upset the mix
    out_file = _write_unique(folder, filename, _encode_wav_pcm24(wet, clip.sample_rate))
    return {
        "ok": True,
        "import_path": str(out_file),
        "filename": out_file.name,
        "folder": PRINTS_FOLDER,
        "sample_rate": clip.sample_rate,
        "duration_sec": round(len(wet) / float(clip.sample_rate), 3),
        "level_db": round(level_db, 2),
        "engine": engine,
        "nam_mode": result.nam_mode,
        "nam_mode_reason": result.nam_reason,
    }


def _encode_wav_pcm24(audio: np.ndarray, sample_rate: int) -> bytes:
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, np.nan_to_num(np.asarray(audio, dtype=np.float32)), int(sample_rate), format="WAV", subtype="PCM_24")
    return buf.getvalue()


def _library_path(payload: Dict[str, Any], kind: str, ext: str, what: str) -> Optional[str]:
    """Resolve `<kind>_id` or `<kind>_path` to a library file. Nothing else can be opened."""
    wanted_id = _text(payload.get(f"{kind}_id"), f"{kind}_id")
    wanted_path = _text(payload.get(f"{kind}_path"), f"{kind}_path")
    if wanted_id is None and wanted_path is None:
        return None
    for path in _library_files():
        if path.suffix.lower() != ext:
            continue
        if wanted_id is not None:
            if _stable_id(kind, path) == wanted_id:
                return str(path)
        elif wanted_path in (str(path), display_path(path)):
            return str(path)
    raise AmpError(f"That {what} is not in your library. Import it first.")


def _public(value: Any) -> Any:
    """A reply with every file path shortened to its display form."""
    if isinstance(value, dict):
        return {
            k: display_path(v) if k in ("path", "wav_path") and isinstance(v, str) else _public(v)
            for k, v in value.items()
        }
    return [_public(v) for v in value] if isinstance(value, list) else value


def _route(route: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if route in ("GET ", "GET /library", "POST /scan"):
        return scan_library()
    if route == "POST /import-nam":
        content = payload.get("content")
        if not isinstance(content, str):
            raise AmpError("content must be the text of a .nam file")
        return {"ok": True, "model": import_nam(payload.get("filename"), content)}
    if route == "POST /import-ir":
        raw = _decode_base64(payload.get("wav_base64"), "wav_base64", MAX_IR_BYTES)
        return {"ok": True, "ir": import_ir(payload.get("filename"), raw)}
    if route == "POST /tone-match":
        if any(payload.get(k) for k in ("audio_path", "audio_paths")) and payload.get("wav_base64") is None \
                and payload.get("samples") is None:
            # a clip's file is read only from inside the open song's folder, as for /preview: before, any .wav on the
            # computer could be read and its level and spectrum sent back
            clip = _session_clip(payload, MAX_TONE_MATCH_SEC)
            return tone_match_reference(samples=clip.audio, sample_rate=clip.sample_rate)
        return tone_match_reference(**_request_audio(payload, "audio_path"))
    if route == "POST /apply":
        return print_clip(payload)
    if route == "POST /preview":
        inline = payload.get("wav_base64") is not None or payload.get("samples") is not None
        if not inline and any(payload.get(k) for k in ("audio_path", "audio_paths", "input_path")):
            clip = _session_clip(payload, MAX_PREVIEW_SEC)
            source = {"samples": clip.audio, "sample_rate": clip.sample_rate}
        else:                                                   # sound sent with the request, or the test riff
            source = _request_audio(payload, "input_path")
        cab_id = _text(payload.get("cab_id"), "cab_id")
        ir_path = _library_path(payload, "ir", ".wav", "cab IR")
        return render_preview(
            rig_id=_text(payload.get("rig_id"), "rig_id") or "edge-tweed",
            params=payload.get("params"),
            cab_id=None if ir_path else cab_id,
            ir_path=ir_path,
            nam_path=_library_path(payload, "nam", ".nam", "amp capture"),
            post_eq=payload.get("post_eq"),
            bypass=_flag(payload.get("bypass"), "bypass"),
            duration_sec=payload.get("duration_sec"),
            save=_flag(payload.get("save"), "save"),
            **source,
        )
    return None


def handle(method: str, path: str, body: Any) -> Optional[Tuple[int, Dict[str, Any]]]:
    """REST router for `/api/daw/amp-modeler[...]`. Returns `(status, dict)` or `None` if unmatched."""
    path = str(path or "")
    if path != ROOT and not path.startswith(ROOT + "/"):
        return None
    try:
        reply = _route(f"{str(method or '').upper()} {path[len(ROOT):]}", body if isinstance(body, dict) else {})
    except AmpError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        return 400, {"ok": False, "error": "That request could not be read."}
    except OSError as exc:
        return 500, {"ok": False, "error": f"The file could not be read or saved ({exc.strerror or 'disk error'})."}
    if reply is None:
        return 404, {"ok": False, "error": "amp-modeler endpoint not found"}
    return 200, _public(reply)
