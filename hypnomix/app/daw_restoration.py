"""One restoration pass for a clip: measure what is wrong, then write a new take.

The repairs are the ones HypnoMix already uses on a stem. Flat digital tops are rebuilt
with ``studio.prep.declip``, isolated ticks with ``prep.declick``, vocal thumps with
``prep.deplosive``, and steady hiss with ``studio.dehiss.spectral``. Level spikes are
counted with ``session.smooth`` (the same curve it uses on a song). Nothing here replaces
the original file. The new WAV lands in the session's ``restored/`` folder so the DAW can
swap it in one undo step.

Routes, for a two-line hook in the DAW server:

    GET  /api/daw/restoration/status
    POST /api/daw/restoration/analyze     {"path", "session_dir"?}
    POST /api/daw/restoration/apply       {"path", "operations", "intensity", "preview", "session_dir"?}
    POST /api/daw/restoration/swap-live   {"restored_path", "session_dir"?, "original_path"?, "track_id"?,
                                           "region_id"?, "start_beat"?, "length_beats"?}

swap-live puts an applied take into the running engine without touching the original. The take covers the whole
source file, so the engine is asked which part of it the clip plays and where (``region_get_info``): the take is
imported onto the clip's track (``session_import_audio``), trimmed to that same part, given the clip's gain and fades,
and the original region is muted (``region_mute``). When no engine is connected, or it lacks those tools, or the clip
cannot be matched exactly (warped, clip effects, a gain line, already muted), it answers ``swapped_live: False`` and says why; the page keeps its own clip swap (one undo step) either way.
"""
from __future__ import annotations

import json
import math
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

MAX_BYTES = 256 * 1024 * 1024
# Decoded samples (frames x channels) one clip may expand to: 30 minutes of stereo at 48 kHz.
# A tiny compressed FLAC of silence can describe far more than this; it is refused before decoding.
MAX_DECODED_SAMPLES = 48_000 * 2 * 900
MAX_CHANNELS = 32
MIN_SR = 8000
MAX_SR = 384000
_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT (Windows junctions and symlinks)
# Folders that are never a song folder: the filesystem root and the system's own trees.
_SYSTEM_DIRS = (
    "/", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64", "/opt", "/proc", "/root", "/run",
    "/sbin", "/srv", "/sys", "/tmp", "/usr", "/var", "/private", "/private/etc", "/private/tmp",
    "/private/var", "/System", "/Library", "/Applications", "/Users", "/Volumes", "/home", "/cores",
)
OPS = ("clip_fix", "declick", "dehiss", "deplosive", "dereverb")
INTENSITIES = ("subtle", "standard", "strong")
MODEL_NAME = "dereverb-v1-Large"
_AUDIO = {".wav", ".wave", ".aif", ".aiff", ".flac", ".ogg"}
_LEVEL = {
    "subtle": {"dehiss_db": 6.0, "deplosive": 0.25, "declick": 12.0, "tail": 0.25},
    "standard": {"dehiss_db": 12.0, "deplosive": 0.45, "declick": 8.0, "tail": 0.45},
    "strong": {"dehiss_db": 18.0, "deplosive": 0.75, "declick": 5.5, "tail": 0.70},
}


def _traversal(text: str) -> bool:
    raw = str(text or "")
    if "\x00" in raw or "%2e%2e" in raw.lower():
        return True
    return ".." in re.split(r"[\\/]", raw)


def _is_system_dir(p: Path) -> bool:
    """A filesystem root, the home folder itself, or one of the system's own trees."""
    try:
        real = Path(os.path.realpath(p))
    except OSError:
        return True
    if real.parent == real or str(real) == real.anchor:
        return True
    try:
        if real == Path(os.path.realpath(Path.home())):
            return True
    except (OSError, RuntimeError):
        pass
    text = str(real).rstrip("/\\") or "/"
    return text in _SYSTEM_DIRS or str(p).rstrip("/\\") in _SYSTEM_DIRS


def _as_folder(value) -> Path | None:
    """A session reference (a folder, or the session file inside it) as a real folder, or None."""
    if value is None or value == "":
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if _traversal(raw):
        raise ValueError("invalid session_dir: directory traversal is not allowed")
    p = Path(raw).expanduser()
    if p.is_file() or p.suffix.lower() == ".ardour":
        p = p.parent
    return Path(os.path.realpath(p))


def _active_session(engine) -> Path | None:
    """The folder of the session the engine has open, or None when no session is open."""
    if engine is None:
        return None
    if isinstance(engine, (str, Path)):
        folder = _as_folder(engine)
        return folder if folder is not None and folder.is_dir() else None
    for attr in ("_session_dir", "session_dir", "session"):
        value = getattr(engine, attr, None)
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if not value:
            continue
        try:
            folder = _as_folder(value)
        except ValueError:
            continue
        if folder is not None and folder.is_dir():
            return folder
    return None


def _managed_dirs() -> list[Path]:
    """HypnoDAW's own clip folders (real, non-symlinked directories only)."""
    out: list[Path] = []
    tmp_root = Path(os.path.realpath(tempfile.gettempdir()))
    cands = [tmp_root / "hypnodaw" / "clip_files", tmp_root / "hypnodaw_pad_instruments"]
    app_home = os.environ.get("HYPNOMIX_APP_HOME", "").strip()
    if app_home and not _traversal(app_home):
        cands.append(Path(os.path.realpath(Path(app_home).expanduser())) / "clip_files")
    for cand in cands:
        try:
            st = os.lstat(cand)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
            real = Path(os.path.realpath(cand))
            if real not in out:
                out.append(real)
    return out


def _session_dir(session_dir, engine) -> Path:
    """The one folder this request may read and write in.

    With an open engine session it is that session's folder (a client ``session_dir`` is used only
    when it is a folder inside it; anything else is ignored). With no open session an explicit,
    existing, non-system ``session_dir`` is required.
    """
    client = _as_folder(session_dir)
    if client is not None and _is_system_dir(client):
        raise ValueError("session_dir must be a song folder, not a system or root folder")
    active = _active_session(engine)
    if active is not None:
        if _is_system_dir(active):
            raise ValueError("the open session folder is a system or root folder")
        if client is not None and client != active and client.is_dir() and _inside(client, active):
            return client
        return active
    if client is None:
        raise ValueError("open a session or pass session_dir (the song folder)")
    if not client.is_dir():
        raise FileNotFoundError("session folder not found")
    return client


def _inside(path: Path, root: Path) -> bool:
    try:
        Path(os.path.realpath(path)).relative_to(Path(os.path.realpath(root)))
        return True
    except ValueError:
        return False


def resolve_audio(raw, session_dir=None, engine=None) -> tuple[Path, Path]:
    """An audio file the DAW is allowed to read. ``..`` is refused before the disk is touched."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("path is required")
    if _traversal(text):
        raise ValueError("invalid path: directory traversal is not allowed")
    root = _session_dir(session_dir, engine)
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = root / path
    resolved = Path(os.path.realpath(path))
    allowed = [root] + [m for m in _managed_dirs() if m != root]
    if not any(_inside(resolved, base) for base in allowed):
        raise ValueError("audio must stay inside the session folder")
    if not resolved.is_file():
        raise FileNotFoundError(f"audio file not found: {path.name}")
    if resolved.suffix.lower() not in _AUDIO:
        raise ValueError(f"unsupported audio format: {resolved.suffix or resolved.name}")
    try:
        size = resolved.stat().st_size
    except OSError as exc:
        raise ValueError("that audio file could not be read") from exc
    if size > MAX_BYTES:
        raise ValueError("audio file exceeds the 256 MB cap")
    return resolved, root


def _read(path: Path) -> tuple[np.ndarray, int]:
    """Decode a clip, after its header says it fits: a small compressed file can describe hours."""
    import soundfile as sf

    try:
        info = sf.info(str(path))
    except Exception as exc:  # soundfile raises its own error types for unreadable headers
        raise ValueError("that audio file could not be read") from exc
    sr = int(info.samplerate or 0)
    channels = int(info.channels or 0)
    frames = int(info.frames or 0)
    if not (MIN_SR <= sr <= MAX_SR):
        raise ValueError(f"unsupported sample rate: {sr} Hz (needs {MIN_SR}-{MAX_SR} Hz)")
    if channels <= 0 or channels > MAX_CHANNELS:
        raise ValueError(f"unsupported channel count: {channels}")
    if frames < 0 or frames * channels > MAX_DECODED_SAMPLES:
        raise ValueError("that clip is too long to restore in one pass (30 minutes of stereo at most)")
    cap_frames = MAX_DECODED_SAMPLES // channels
    # a header can under-report its length: never decode more than the cap allows
    audio, read_sr = sf.read(str(path), frames=cap_frames + 1, always_2d=True, dtype="float64")
    if audio.shape[0] > cap_frames:
        raise ValueError("that clip is too long to restore in one pass (30 minutes of stereo at most)")
    if audio.size == 0 or int(read_sr) <= 0:
        raise ValueError("that file has no audio in it")
    if not np.all(np.isfinite(audio)):
        raise ValueError("that file has a broken sample")
    return audio, int(read_sr)


CLIP_LEVEL = 0.992      # a flat top this close to full scale is clipping, a lower one is a loud note
FLAT_EPS = 1e-6          # neighbouring samples of a clipped run are equal (a sine peak still moves)


def _clipped_samples(audio: np.ndarray, sr: int, eps: float = 1e-4) -> tuple[int, float]:
    """Samples that sit on a flat, near-full-scale run: the ones ``prep.declip`` rebuilds.

    A run counts only when its samples are at ``CLIP_LEVEL`` or above and consecutive samples
    are equal (within ``FLAT_EPS``). A smooth low-frequency sine peak is never flat, so a clean
    50 Hz tone at 0.9 reports nothing.
    """
    total = 0
    peak = 0.0
    limit = max(3, int(0.004 * sr))
    for c in range(audio.shape[1]):
        col = audio[:, c]
        if col.size < 3:
            continue
        hi = float(col.max())
        lo = float(col.min())
        peak = max(peak, abs(hi), abs(lo))
        for sign, level in ((1.0, hi), (-1.0, lo)):
            if sign * level < CLIP_LEVEL:
                continue
            near = (sign * col) >= (sign * level - eps)
            flat = np.abs(np.diff(col)) <= FLAT_EPS
            pair = near[1:] & near[:-1] & flat
            if not np.any(pair):
                continue
            edges = np.diff(np.concatenate([[0], pair.astype(np.int8), [0]]))
            for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
                run = int(b - a) + 1  # k flat pairs cover k + 1 samples
                if 3 <= run <= limit:
                    total += run
    return total, peak


def _click_count(audio: np.ndarray, sr: int) -> int:
    mono = audio.mean(axis=1)
    if mono.size < 64:
        return 0
    diff = np.abs(np.diff(mono, prepend=mono[0]))
    med = float(np.median(diff))
    mad = float(np.median(np.abs(diff - med))) + 1e-12
    idx = np.flatnonzero(diff > 18.0 * 1.4826 * mad)
    if idx.size == 0:
        return 0
    gap = max(1, int(0.001 * sr))
    groups = 1
    for prev, cur in zip(idx[:-1], idx[1:]):
        if int(cur - prev) > gap:
            groups += 1
    return groups


def _level_spikes(audio: np.ndarray, sr: int) -> int:
    """Sudden level jumps, counted with the same smoother ``session.smooth`` uses."""
    from hypnomix.session.smooth import BLOCK, smooth_db

    mono = audio.mean(axis=1)
    hop = max(1, int(BLOCK * sr))
    frames = mono.size // hop
    if frames < 8:
        return 0
    power = (mono[: frames * hop] ** 2).reshape(frames, hop).mean(axis=1)
    level = smooth_db(power, 0.05)
    return int(np.sum(np.abs(np.diff(level)) > 12.0))


def _plosive_bursts(audio: np.ndarray, sr: int) -> int:
    from hypnomix.studio import prep

    log: list[str] = []
    prep.deplosive(np.array(audio, dtype=np.float64, copy=True), sr, log)
    if not log:
        return 0
    match = re.search(r"on (\d+) bursts", log[-1])
    return int(match.group(1)) if match else 1


def _low_share(audio: np.ndarray, sr: int) -> float:
    from hypnomix.session.smooth import PLOSIVE_HZ

    mono = audio.mean(axis=1)
    if mono.size < 64:
        return 0.0
    win = max(64, int(0.08 * sr))
    if mono.size <= win:
        seg = mono
    else:
        power = np.cumsum(mono * mono)
        energy = power[win:] - power[:-win]
        start = int(np.argmax(energy))
        seg = mono[start:start + win]
    spec = np.abs(np.fft.rfft(seg * np.hanning(seg.size))) ** 2
    freqs = np.fft.rfftfreq(seg.size, 1.0 / sr)
    total = float(spec.sum())
    if total <= 0.0:
        return 0.0
    return float(spec[freqs < float(PLOSIVE_HZ)].sum() / total)


def _noise_floor(audio: np.ndarray, sr: int) -> float:
    from hypnomix.core import dsp

    value = float(dsp.noise_floor_db(audio, sr))
    if not np.isfinite(value):
        return -240.0
    return value


def _separate():
    from hypnomix.ears import separate

    return separate


def dereverb_model() -> dict[str, Any]:
    """Whether Stem Fission and its ``dereverb-v1-Large`` weights are on disk. Nothing is downloaded.

    The weights are looked for first in ``separate.stem_fission_weights_dir()`` (which honours
    ``HYPNOMIX_STEM_FISSION_MODELS_DIR``), then in the older stems folders. ``model_installed`` is
    true only when the weights are there AND the Stem Fission backend can run.
    """
    roots: list[Path] = []
    weights_dir: Path | None = None
    backend = False
    try:
        sep = _separate()
        try:
            weights_dir = Path(sep.stem_fission_weights_dir())
            roots.append(weights_dir)
        except (ValueError, OSError):
            weights_dir = None
        try:
            backend = bool(sep.stem_fission_available())
        except Exception:
            backend = False
    except ImportError:
        backend = False
    raw = os.environ.get("HYPNOMIX_STEMS_MODELS_DIR", "").strip()
    if raw and not _traversal(raw):
        roots.append(Path(raw).expanduser())
    home = os.environ.get("HYPNOMIX_HOME", "").strip()
    base = Path(home).expanduser() if home and not _traversal(home) else (Path.home() / ".hypnomix")
    roots.append(base / "models" / "stems")
    roots.append(base / "models")
    token = MODEL_NAME.lower()
    found: Path | None = None
    found_root: Path | None = None
    for root in roots:
        if not root.is_dir():
            continue
        try:
            entries = list(root.iterdir())
        except OSError:
            continue
        for entry in entries:
            if token in entry.name.lower():
                found = entry
                break
            if entry.is_dir():
                try:
                    nested = list(entry.iterdir())
                except OSError:
                    continue
                for child in nested:
                    if token in child.name.lower():
                        found = child
                        break
            if found is not None:
                break
        if found is not None:
            found_root = root
            break
    use_dir = found_root if found_root is not None else weights_dir
    return {
        "model": MODEL_NAME,
        "model_installed": found is not None and backend,
        "weights_found": found is not None,
        "backend_available": backend,
        "weights_dir": str(use_dir) if use_dir is not None else None,
        "model_path": str(found) if found is not None else None,
    }


def _tail(audio: np.ndarray, sr: int) -> tuple[float, float]:
    """Late energy against the recent peak. A dry tone sits near 1; a room tail sits well under it."""
    mono = audio.mean(axis=1)
    hop = max(1, int(0.01 * sr))
    frames = mono.size // hop
    if frames < 12:
        return 0.0, -120.0
    inst = np.sqrt((mono[: frames * hop] ** 2).reshape(frames, hop).mean(axis=1) + 1e-20)
    release = float(np.exp(-1.0 / 18.0))  # ~180 ms at 10 ms hops
    env = np.empty(frames, dtype=np.float64)
    level = 0.0
    for i, sample in enumerate(inst):
        coef = 0.0 if sample > level else release
        level = coef * level + (1.0 - coef) * float(sample)
        env[i] = level
    ratio = float(np.median(inst / (env + 1e-12)))
    ratio = float(np.clip(ratio, 0.0, 1.0))
    tail_db = float(10.0 * np.log10(max(ratio, 1e-12)))
    return ratio, tail_db


def analyze_clip(audio_path, session_dir=None, engine=None) -> dict[str, Any]:
    """A fast report: clipped tops, clicks, hiss, plosives, and whether a room tail is likely."""
    path, _root = resolve_audio(audio_path, session_dir=session_dir, engine=engine)
    audio, sr = _read(path)
    clipped, peak = _clipped_samples(audio, sr)
    clicks = _click_count(audio, sr)
    spikes = _level_spikes(audio, sr)
    floor = _noise_floor(audio, sr)
    peak_db = float(20.0 * np.log10(max(peak, 1e-12)))
    bursts = _plosive_bursts(audio, sr)
    low = _low_share(audio, sr)
    ratio, tail_db = _tail(audio, sr)
    model = dereverb_model()
    return {
        "ok": True,
        "path": str(path),
        "sr": sr,
        "channels": int(audio.shape[1]),
        "seconds": round(audio.shape[0] / sr, 4),
        "clip_fix": {
            "clipped_samples": clipped,
            "peak": round(peak, 6),
            "peak_dbfs": round(peak_db, 3),
            "suggested": clipped > 0,
        },
        "declick": {
            "clicks": clicks,
            "level_spikes": spikes,
            "suggested": clicks > 0 or spikes > 0,
        },
        "dehiss": {
            "noise_floor_dbfs": round(floor, 3),
            "suggested": floor > -55.0 and (peak_db - floor) > 12.0,
        },
        "deplosive": {
            "bursts": bursts,
            "low_share": round(low, 4),
            "suggested": bursts > 0,
        },
        "dereverb": {
            "tail_ratio": round(ratio, 4),
            "tail_db": round(tail_db, 3),
            "suggested": ratio < 0.72 and peak > 1e-4,
            "model": model["model"],
            "model_installed": model["model_installed"],
            "model_path": model["model_path"],
        },
    }


def _gain_curve(mono: np.ndarray, sr: int, amount: float) -> np.ndarray:
    """Per-sample gain for ``_gentle_tail``: 1.0 on steady material, lower on a decay.

    The signal is reflect-padded so the first and last 5 ms see real neighbours (no dip at the
    edges), the level is a 20 ms RMS read every 5 ms, the frame gains are smoothed with an
    edge-held Hann window, and the curve is linearly interpolated per sample (no 5 ms steps).
    """
    n = int(mono.size)
    hop = max(1, int(0.005 * sr))
    win = max(hop, int(0.02 * sr))
    pad = win + hop
    # reflect (not zeros): the edges see the signal's own level; numpy reflects again for short clips
    padded = np.pad(mono, (pad, pad), mode="reflect" if n > 1 else "edge")
    power = np.concatenate([[0.0], np.cumsum(padded * padded)])
    centers = np.arange(0, n + hop, hop, dtype=np.int64)  # frame centres in original samples
    lo = np.clip(centers + pad - win // 2, 0, padded.size)
    hi = np.clip(lo + win, 0, padded.size)
    inst = np.sqrt(np.maximum(power[hi] - power[lo], 0.0) / np.maximum(hi - lo, 1) + 1e-20)
    release = float(np.exp(-(hop / float(sr)) / 0.18))  # ~180 ms release
    env = np.empty(inst.size, dtype=np.float64)
    level = float(inst[0])
    for i, sample in enumerate(inst):
        coef = 0.0 if sample > level else release
        level = coef * level + (1.0 - coef) * float(sample)
        env[i] = level
    ratio = inst / (env + 1e-12)
    tail = np.clip((0.85 - ratio) / 0.85, 0.0, 1.0)
    gain = 1.0 - amount * tail * 0.65
    taps = np.hanning(7)[1:-1]
    taps = taps / taps.sum()
    k = taps.size // 2
    gain = np.convolve(np.pad(gain, (k, k), mode="edge"), taps, mode="valid")
    return np.interp(np.arange(n, dtype=np.float64), centers.astype(np.float64), gain)


def _gentle_tail(audio: np.ndarray, sr: int, amount: float) -> np.ndarray:
    """Turn a decay down. A steady tone is left alone. This is not the optional neural model."""
    amount = float(np.clip(amount, 0.0, 1.0))
    if amount <= 0.0 or audio.shape[0] == 0:
        return audio
    mono = audio.mean(axis=1)
    curve = _gain_curve(mono, sr, amount)
    out = audio * curve[:, None]
    if not np.all(np.isfinite(out)):
        raise ValueError("tail trim produced a broken sample")
    return out


def _fit(audio: np.ndarray, sr: int, want_sr: int, frames: int, channels: int) -> np.ndarray:
    """A separated stem at the clip's rate, length and channel count."""
    work = np.asarray(audio, dtype=np.float64)
    if work.ndim == 1:
        work = work[:, None]
    if int(sr) != int(want_sr) and work.shape[0]:
        from scipy import signal

        g = int(np.gcd(int(want_sr), int(sr)))
        work = signal.resample_poly(work, int(want_sr) // g, int(sr) // g, axis=0)
    if work.shape[1] < channels:
        work = np.repeat(work[:, :1], channels, axis=1)
    work = work[:, :channels]
    if work.shape[0] < frames:
        work = np.pad(work, ((0, frames - work.shape[0]), (0, 0)))
    return work[:frames]


def _fission_dereverb(audio: np.ndarray, sr: int, weights_dir) -> np.ndarray:
    """The dry vocal from Stem Fission's ``dereverb-v1-Large`` (``fission_dereverb``)."""
    import soundfile as sf

    sep = _separate()
    with tempfile.TemporaryDirectory(prefix="hypnomix-dereverb-") as td:
        folder = Path(td)
        src = folder / "in.wav"
        sf.write(str(src), np.asarray(audio, dtype=np.float32), sr, subtype="FLOAT")
        kwargs: dict[str, Any] = {"model": "fission_dereverb", "stems": ["vocals"]}
        if weights_dir:
            kwargs["weights_dir"] = weights_dir
        stems = sep.separate_to_stem_fission(str(src), str(folder / "out"), **kwargs) or {}
        dry = None
        for name, path in dict(stems).items():
            if str(name).strip().lower() == "vocals":
                dry = Path(path)
                break
        if dry is None or not dry.is_file():
            raise RuntimeError("Stem Fission wrote no dry vocal")
        y, ysr = sf.read(str(dry), always_2d=True, dtype="float64")
    out = _fit(y, int(ysr), sr, audio.shape[0], audio.shape[1])
    if not np.all(np.isfinite(out)):
        raise ValueError("de-reverb produced a broken sample")
    return out


def _parse_ops(operations) -> list[str]:
    if operations is None:
        return list(OPS)
    if isinstance(operations, str):
        operations = [part.strip() for part in operations.split(",") if part.strip()]
    if not isinstance(operations, (list, tuple)):
        raise ValueError("operations must be a list")
    unknown = [name for name in operations if name not in OPS]
    if unknown:
        raise ValueError(f"unknown restoration step: {unknown[0]}")
    chosen = [name for name in OPS if name in set(operations)]
    if not chosen:
        raise ValueError("pick at least one repair")
    return chosen


def _is_link(st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _safe_dirs(root: Path, folder: Path, create: bool) -> Path:
    """Walk ``root`` -> ``folder`` one segment at a time with ``lstat``: no symlink or junction anywhere."""
    root = Path(os.path.realpath(root))
    try:
        rel = folder.relative_to(root)
    except ValueError as exc:
        raise ValueError("restored audio must stay inside the session folder") from exc
    cur = root
    for part in rel.parts:
        if part in ("", ".", ".."):
            raise ValueError("invalid output folder")
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            if not create:
                raise
            try:
                os.mkdir(cur, 0o755)
            except FileExistsError:
                pass
            st = os.lstat(cur)
        if _is_link(st):
            raise ValueError("restored audio folder must not be a symlink")
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError("restored audio folder is not a folder")
    if Path(os.path.realpath(cur)) != cur or not _inside(cur, root):
        raise ValueError("restored audio must stay inside the session folder")
    return cur


def _output_dir(source: Path, session: Path, output_dir, preview: bool) -> Path:
    root = Path(os.path.realpath(session))
    if output_dir:
        raw = str(output_dir)
        if _traversal(raw):
            raise ValueError("invalid output_dir: directory traversal is not allowed")
        dest = Path(raw).expanduser()
        if not dest.is_absolute():
            dest = root / dest
        # lexical check first, so nothing is created outside the session
        dest = Path(os.path.abspath(dest))
    else:
        dest = root / "restored"
    if preview:
        dest = dest / "preview"
    try:
        dest.relative_to(root)
    except ValueError as exc:
        raise ValueError("restored audio must stay inside the session folder") from exc
    return _safe_dirs(root, dest, create=True)


def _destination(folder: Path, source: Path) -> Path:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", source.stem).strip("_")[:48] or "clip"
    dest = folder / f"{stem}-restored.wav"
    n = 2
    # lexists: a dangling symlink still "exists" here and is never written through
    while os.path.lexists(dest) or os.path.realpath(dest) == os.path.realpath(source):
        dest = folder / f"{stem}-restored-{n}.wav"
        n += 1
        if n > 1000:
            raise ValueError("too many restored takes already")
    return dest


def _write_take(work: np.ndarray, sr: int, folder: Path, source: Path, root: Path) -> Path:
    """Write to a fresh temp file in ``folder``, then link it into place without clobbering anything."""
    import soundfile as sf

    _safe_dirs(root, folder, create=False)
    fd, tmp_name = tempfile.mkstemp(prefix=".restore-", suffix=".wav", dir=str(folder))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            sf.write(fh, np.asarray(work, dtype=np.float32), sr, format="WAV", subtype="FLOAT")
        st = os.lstat(tmp)
        if _is_link(st) or not stat.S_ISREG(st.st_mode):
            raise ValueError("restored audio temp file was replaced")
        for _attempt in range(50):
            dest = _destination(folder, source)
            if not _inside(dest.parent, root) or Path(os.path.realpath(dest.parent)) != folder:
                raise ValueError("restored audio must stay inside the session folder")
            if os.path.realpath(dest) == os.path.realpath(source):
                raise ValueError("refusing to overwrite the original")
            _safe_dirs(root, folder, create=False)
            try:
                os.link(tmp, dest)  # atomic, and fails on anything already there (a symlink too)
            except FileExistsError:
                continue
            except (OSError, NotImplementedError, AttributeError):
                if os.path.lexists(dest):
                    continue
                os.replace(tmp, dest)  # rename never follows a link at dest
                if not os.path.lexists(tmp):
                    tmp = None
            st = os.lstat(dest)
            if _is_link(st) or not stat.S_ISREG(st.st_mode):
                raise ValueError("restored audio destination is not a regular file")
            return dest
        raise ValueError("could not find a free name for the restored take")
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass


def _apply(audio: np.ndarray, sr: int, operations: list[str], intensity: str) -> tuple[np.ndarray, list[str], str]:
    from hypnomix.studio import dehiss, prep

    level = _LEVEL[intensity]
    work = np.array(audio, dtype=np.float64, copy=True)
    log: list[str] = []
    method = ""
    if "clip_fix" in operations:
        work = prep.declip(work, sr, log)
    if "declick" in operations:
        work = prep.declick(work, sr, log, sensitivity=level["declick"])
    if "deplosive" in operations:
        work = prep.deplosive(work, sr, log, strength=level["deplosive"])
    if "dehiss" in operations:
        cleaned = np.empty_like(work)
        for channel in range(work.shape[1]):
            column, _noise = dehiss.spectral(work[:, channel], sr, level["dehiss_db"])
            if column.shape[0] < work.shape[0]:
                column = np.pad(column, (0, work.shape[0] - column.shape[0]))
            cleaned[:, channel] = column[: work.shape[0]]
        work = cleaned
        log.append(f"dehiss: steady hiss turned down {level['dehiss_db']:g} dB")
    if "dereverb" in operations:
        model = dereverb_model()
        done = False
        if model["model_installed"]:
            try:
                work = _fission_dereverb(work, sr, model.get("weights_dir"))
                method = "stem_fission_dereverb"
                log.append(f"dereverb: dry vocal from Stem Fission {MODEL_NAME}")
                done = True
            except Exception as exc:  # a missing/broken backend falls back, and says so
                log.append(f"dereverb: Stem Fission {MODEL_NAME} failed ({exc}); applied a gentle tail trim")
        if not done:
            work = _gentle_tail(work, sr, level["tail"])
            method = "gentle_tail"
            if not model["model_installed"]:
                log.append(f"dereverb: {MODEL_NAME} is not installed; applied a gentle tail trim")
    if not np.all(np.isfinite(work)):
        raise ValueError("restoration produced a broken sample")
    return work, log, method


def restore_clip(
    audio_path,
    operations=None,
    output_dir=None,
    preview: bool = False,
    intensity: str = "standard",
    session_dir=None,
    engine=None,
) -> dict[str, Any]:
    """Run the chosen repairs onto a new WAV. The source file is only ever opened for reading."""
    if intensity not in _LEVEL:
        raise ValueError("intensity must be subtle, standard, or strong")
    chosen = _parse_ops(operations)
    source, session = resolve_audio(audio_path, session_dir=session_dir, engine=engine)
    before = analyze_clip(source, session_dir=session, engine=engine)
    audio, sr = _read(source)
    work, log, method = _apply(audio, sr, chosen, intensity)
    folder = _output_dir(source, session, output_dir, bool(preview))
    dest = _write_take(work, sr, folder, source, session)
    after = analyze_clip(dest, session_dir=session, engine=engine)
    model = dereverb_model() if "dereverb" in chosen else None
    return {
        "ok": True,
        "preview": bool(preview),
        "intensity": intensity,
        "operations": chosen,
        "dereverb_method": method or None,
        "dereverb_model_installed": bool(model and model["model_installed"]),
        "log": log,
        "output_path": str(dest),
        "original_path": str(source),
        "before": before,
        "after": after,
    }


def status_report() -> dict[str, Any]:
    model = dereverb_model()
    return {
        "ok": True,
        "operations": list(OPS),
        "intensities": list(INTENSITIES),
        "max_bytes": MAX_BYTES,
        "dereverb_model": model["model"],
        "dereverb_model_installed": model["model_installed"],
        "dereverb_method": "stem_fission_dereverb" if model["model_installed"] else "gentle_tail",
    }


def _as_dict(body) -> dict[str, Any]:
    if body is None:
        return {}
    if isinstance(body, (bytes, bytearray)):
        body = body.decode("utf-8")
    if isinstance(body, str):
        if not body.strip():
            return {}
        try:
            body = json.loads(body)
        except json.JSONDecodeError as exc:
            raise ValueError("the request body is not valid JSON") from exc
    if not isinstance(body, dict):
        raise ValueError("the request body must be an object")
    return body


def _flag(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


# ---------------------------------------------------------------- live clip swap
SWAP_ROUTE = "/api/daw/restoration/swap-live"
RESTORED_DIR = "restored"
SWAP_TOOLS = ("session_import_audio", "region_mute", "region_get_info", "region_get_warp", "region_resize_samples",
              "region_move_to_sample")
MAX_BEATS = 1_000_000.0
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,127}")


def _opt_id(data: dict, key: str) -> str | None:
    value = data.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{key} must be text")
    text = str(value).strip()
    if not _ID_RE.fullmatch(text):
        raise ValueError(f"invalid {key}")
    return text


def _opt_number(data: dict, key: str, lo: float, hi: float, above: bool = False) -> float | None:
    value = data.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{key} must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{key} must be a number") from exc
    if not math.isfinite(number) or number < lo or number > hi or (above and number <= lo):
        raise ValueError(f"{key} is out of range")
    return number


def _spellings(session_dir, root: Path) -> list[Path]:
    """The real session folder, plus the way the client spelled it when that spelling is the same folder
    (a temp folder under /var is /private/var once resolved). Lexical only: nothing here follows a link."""
    out = [root]
    raw = str(session_dir or "").strip()
    if raw and not _traversal(raw):
        lex = Path(os.path.abspath(Path(raw).expanduser()))
        for cand in (lex, lex.parent):
            try:
                if Path(os.path.realpath(cand)) == root and cand not in out:
                    out.append(cand)
                    break
            except OSError:
                continue
    return out


def resolve_restored_take(raw, root: Path, session_dir=None) -> Path:
    """An applied take inside ``<session>/restored/``: every folder on the way and the file itself are checked with
    ``lstat`` (no symlink or junction anywhere), ``..`` is refused before the disk is touched, preview takes are
    refused, and only audio files are taken."""
    if raw is None or not isinstance(raw, str):
        raise ValueError("restored_path is required")
    text = raw.strip()
    if not text:
        raise ValueError("restored_path is required")
    if _traversal(text):
        raise ValueError("invalid restored_path: directory traversal is not allowed")
    root = Path(os.path.realpath(root))
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = root / path
    lex = Path(os.path.abspath(path))
    rel = None
    for base in _spellings(session_dir, root):
        try:
            rel = lex.relative_to(base)
            break
        except ValueError:
            continue
    if rel is None or len(rel.parts) < 2 or rel.parts[0] != RESTORED_DIR:
        raise ValueError("restored_path must stay inside the session's restored folder")
    if any(p.lower() == "preview" for p in rel.parts[1:-1]):
        raise ValueError("a preview take is not swapped in: Apply writes the take first")
    if Path(rel.parts[-1]).suffix.lower() not in _AUDIO:
        raise ValueError(f"unsupported audio format: {Path(rel.parts[-1]).suffix or rel.parts[-1]}")
    try:
        folder = _safe_dirs(root, root.joinpath(*rel.parts[:-1]), create=False)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"restored take not found: {rel.parts[-1]}") from exc
    dest = folder / rel.parts[-1]
    try:
        st = os.lstat(dest)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"restored take not found: {dest.name}") from exc
    if _is_link(st):
        raise ValueError("restored_path must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("restored_path is not a regular file")
    if st.st_size > MAX_BYTES:
        raise ValueError("audio file exceeds the 256 MB cap")
    if Path(os.path.realpath(dest)) != dest or not _inside(dest, root / RESTORED_DIR):
        raise ValueError("restored_path must stay inside the session's restored folder")
    import soundfile as sf
    try:
        info = sf.info(str(dest))
    except Exception as exc:
        raise ValueError("that restored audio file could not be read") from exc
    if int(info.samplerate or 0) <= 0 or int(info.channels or 0) <= 0:
        raise ValueError("that restored audio file could not be read")
    return dest


def _connected(engine) -> bool:
    if engine is None or isinstance(engine, (str, Path)):
        return False
    flag = getattr(engine, "connected", None)
    try:
        return bool(flag() if callable(flag) else flag)
    except Exception:
        return False


def _tool_names(engine) -> set[str]:
    lister = getattr(engine, "tools", None)
    if not callable(lister):
        return set()
    try:
        listed = lister() or []
    except Exception:
        return set()
    return {str(t.get("name")) for t in listed if isinstance(t, dict) and t.get("name")}


def _tool(engine, name: str, arguments: dict, timeout: float = 25.0):
    """One engine tool call -> its JSON answer (RuntimeError with the engine's words when it refuses)."""
    res = engine.call("tools/call", {"name": name, "arguments": arguments}, timeout=timeout) or {}
    content = res.get("content") if isinstance(res, dict) else None
    first = content[0] if isinstance(content, list) and content and isinstance(content[0], dict) else {}
    if isinstance(res, dict) and res.get("isError"):
        raise RuntimeError(f"{name}: {first.get('text') or 'refused'}")
    if first:
        try:
            return json.loads(first.get("text") or "null")
        except ValueError:
            return first.get("text")
    return res


def _whole(info: dict, key: str) -> int | None:
    value = info.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        f = float(value)
    except OverflowError:
        return None
    if not math.isfinite(f) or f < 0:
        return None
    return int(value)


def _unlike(info: dict, warp: dict) -> str | None:
    """Why a plain region with the restored audio would not sound like this clip, or None."""
    if info.get("muted"):
        return "the clip is muted"
    if any(d.get("warped") or d.get("followTempo") for d in (info, warp)):
        return "the clip is warped or follows the tempo"
    if info.get("fx_count"):
        return "the clip has its own effects"
    if info.get("envelopeActive"):
        return "the clip has a gain line"
    return None


def _match_clip(engine, rid: str, info: dict, start: int, length: int, offset: int) -> str:
    """Trim the imported take to the part of the file the clip plays, at the clip's place, with its gain and fades.
    The file starts at ``start - offset``; when that is before the song's start it was imported at 0 and is moved."""
    at = max(0, start - offset)
    got = _tool(engine, "region_resize_samples", {"regionId": rid, "startSample": at + offset,
                                                  "endSample": at + offset + length})
    if isinstance(got, dict) and got.get("regionId"):
        rid = str(got["regionId"])
    if at + offset != start:
        got = _tool(engine, "region_move_to_sample", {"regionId": rid, "sample": start})
        if isinstance(got, dict) and got.get("regionId"):
            rid = str(got["regionId"])
    audio = info.get("audio") if isinstance(info.get("audio"), dict) else {}
    gain = audio.get("gainDb")
    if gain or audio.get("polarityInverted"):
        args: dict[str, Any] = {"regionId": rid, "db": float(gain or 0.0)}
        if audio.get("polarityInverted"):
            args["invertPolarity"] = True
        _tool(engine, "region_set_gain_db", args)
    fade_in, fade_out = _whole(info, "fadeInSamples"), _whole(info, "fadeOutSamples")
    if fade_in is not None and fade_out is not None:
        _tool(engine, "region_set_fades", {"region_id": rid,
                                           "fade_in_samples": fade_in if info.get("fadeInActive", True) else 0,
                                           "fade_out_samples": fade_out if info.get("fadeOutActive", True) else 0})
    return rid


def _local(base: dict, note: str) -> tuple[int, dict]:
    return 200, dict(base, swapped_live=False, mode="local_take", note=note)


def swap_live(data: dict, engine=None) -> tuple[int, dict[str, Any]]:
    root = _session_dir(data.get("session_dir"), engine)
    take = resolve_restored_take(data.get("restored_path"), root, data.get("session_dir"))
    original = None
    raw_original = data.get("original_path")
    if raw_original not in (None, ""):
        if not isinstance(raw_original, str):
            raise ValueError("original_path must be text")
        original, _root = resolve_audio(raw_original, session_dir=root, engine=engine)
        if os.path.realpath(original) == os.path.realpath(take):
            raise ValueError("the restored take and the original are the same file")
    track_id = _opt_id(data, "track_id")
    region_id = _opt_id(data, "region_id")
    start_beat = _opt_number(data, "start_beat", 0.0, MAX_BEATS)
    length_beats = _opt_number(data, "length_beats", 0.0, MAX_BEATS, above=True)
    base: dict[str, Any] = {
        "ok": True,
        "restored_path": str(take),
        "original_path": str(original) if original is not None else None,
        "track_id": track_id,
        "region_id": region_id,
        "start_beat": start_beat,
        "length_beats": length_beats,
    }
    if not _connected(engine):
        return _local(base, "No engine is connected: the restored take is saved and the clip now points at it.")
    missing = [name for name in SWAP_TOOLS if name not in _tool_names(engine)]
    if missing:
        return _local(base, "The connected engine cannot import, trim and mute regions (" + ", ".join(missing)
                      + " missing): the restored take is saved and the clip now points at it.")
    if not track_id or not region_id:
        return _local(base, "The clip's track and region are not known: the restored take is saved and the clip "
                            "now points at it.")
    try:
        info = _tool(engine, "region_get_info", {"regionId": region_id})
        warp = _tool(engine, "region_get_warp", {"region_id": region_id})
    except Exception as exc:
        return _local(base, f"The engine could not say where the clip is ({exc}): the take was not placed live.")
    info = info if isinstance(info, dict) else {}
    start, length, offset = (_whole(info, k) for k in ("startSample", "lengthSamples", "sourceStartSamples"))
    if start is None or not length or offset is None:
        return _local(base, "The engine did not say which part of the file the clip plays: the take was not placed live.")
    why = _unlike(info, warp if isinstance(warp, dict) else {})
    if why:
        return _local(base, f"The take was not placed live because {why}: it is saved and the clip now points at it.")
    try:
        imp = _tool(engine, "session_import_audio", {
            "paths": [str(take)], "mode": "to_track", "track_id": track_id, "position_samples": max(0, start - offset),
        }, timeout=600.0)
        made = next((m for m in (imp.get("imported") if isinstance(imp, dict) else None) or []
                     if isinstance(m, dict) and (m.get("regionId") or m.get("region_id"))), None)
        if made is None:
            raise RuntimeError("nothing was imported")
    except Exception as exc:
        return _local(base, f"The engine did not take the restored file ({exc}): the take is saved and the clip "
                            "now points at it.")
    new_region = str(made.get("regionId") or made.get("region_id"))
    step = "matched to the clip"
    try:
        new_region = _match_clip(engine, new_region, info, start, length, offset)
        step = "swapped in: the original could not be muted"
        _tool(engine, "region_mute", {"region_id": region_id, "muted": True})
    except Exception as exc:
        note = f"The restored take was imported but not {step} ({exc})."
        try:
            _tool(engine, "region_mute", {"region_id": new_region, "muted": True})
            note += " The restored region was muted, so nothing plays twice."
        except Exception:
            note += " Both regions are playing: mute one of them."
        return _local(dict(base, restored_region_id=new_region), note)
    return 200, dict(base, swapped_live=True, mode="engine", restored_region_id=new_region,
                     position_samples=start, original_muted=True,
                     note="Swapped live in the engine: the restored take is on the track and the original is muted.")


def handle_swap_live(body, engine=None) -> tuple[int, dict[str, Any]]:
    """POST /api/daw/restoration/swap-live -> (status, answer). A bad path is 400, a missing file is 404."""
    try:
        return swap_live(_as_dict(body), engine=engine)
    except FileNotFoundError as exc:
        return 404, {"ok": False, "error": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}


def handle_get(path, engine=None, q=None):
    """GET /api/daw/restoration/status -> (200, report), or None when the path is not ours."""
    clean = str(path or "").split("?", 1)[0].rstrip("/")
    if clean == "/api/daw/restoration/status":
        return 200, status_report()
    if clean in (SWAP_ROUTE, "/api/daw/restoration/analyze", "/api/daw/restoration/apply"):
        return 405, {"ok": False, "error": f"use POST for {clean}"}
    return None


def handle_post(path, body, engine=None):
    """POST analyze or apply. A bad path is 400, a missing file is 404."""
    clean = str(path or "").split("?", 1)[0].rstrip("/")
    if clean == "/api/daw/restoration/status":
        return 405, {"ok": False, "error": f"use GET for {clean}"}
    if clean == SWAP_ROUTE:
        return handle_swap_live(body, engine=engine)
    if clean not in ("/api/daw/restoration/analyze", "/api/daw/restoration/apply"):
        return None
    try:
        data = _as_dict(body)
        audio = data.get("path") or data.get("audio_path") or data.get("file")
        session = data.get("session_dir")
        if clean.endswith("/analyze"):
            return 200, analyze_clip(audio, session_dir=session, engine=engine)
        return 200, restore_clip(
            audio,
            operations=data.get("operations"),
            output_dir=data.get("output_dir"),
            preview=_flag(data.get("preview")),
            intensity=str(data.get("intensity") or "standard"),
            session_dir=session,
            engine=engine,
        )
    except FileNotFoundError as exc:
        return 404, {"ok": False, "error": str(exc)}
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
