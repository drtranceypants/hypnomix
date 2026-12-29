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
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import numpy as np

MAX_BYTES = 256 * 1024 * 1024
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


def _session_dir(session_dir, engine) -> Path | None:
    if session_dir:
        if _traversal(str(session_dir)):
            raise ValueError("invalid session_dir: directory traversal is not allowed")
        p = Path(str(session_dir)).expanduser()
        if p.is_file():
            p = p.parent
        return p.resolve()
    if engine is None:
        return None
    if isinstance(engine, (str, Path)):
        p = Path(engine)
        return (p if p.is_dir() else p.parent).resolve()
    for attr in ("session_dir", "session"):
        value = getattr(engine, attr, None)
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if not value:
            continue
        p = Path(str(value))
        if p.is_file():
            p = p.parent
        if p.exists():
            return p.resolve()
    return None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def resolve_audio(raw, session_dir=None, engine=None) -> tuple[Path, Path | None]:
    """An audio file the DAW is allowed to read. ``..`` is refused before the disk is touched."""
    text = str(raw or "").strip()
    if not text:
        raise ValueError("path is required")
    if _traversal(text):
        raise ValueError("invalid path: directory traversal is not allowed")
    root = _session_dir(session_dir, engine)
    path = Path(text).expanduser()
    if not path.is_absolute():
        if root is None:
            raise ValueError("a relative path needs the session folder")
        path = root / path
    if not path.is_file():
        raise FileNotFoundError(f"audio file not found: {path.name}")
    if path.suffix.lower() not in _AUDIO:
        raise ValueError(f"unsupported audio format: {path.suffix or path.name}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ValueError("that audio file could not be read") from exc
    if size > MAX_BYTES:
        raise ValueError("audio file exceeds the 256 MB cap")
    resolved = path.resolve()
    if root is not None and not _inside(resolved, root):
        raise ValueError("audio must stay inside the session folder")
    return resolved, root


def _read(path: Path) -> tuple[np.ndarray, int]:
    import soundfile as sf

    audio, sr = sf.read(str(path), always_2d=True, dtype="float64")
    if audio.size == 0 or int(sr) <= 0:
        raise ValueError("that file has no audio in it")
    if not np.all(np.isfinite(audio)):
        raise ValueError("that file has a broken sample")
    return audio, int(sr)


def _clipped_samples(audio: np.ndarray, sr: int, eps: float = 1e-4) -> tuple[int, float]:
    """Samples that sit on a flat full-scale run: the ones ``prep.declip`` rebuilds."""
    total = 0
    peak = 0.0
    limit = int(0.004 * sr)
    for c in range(audio.shape[1]):
        col = audio[:, c]
        hi = float(col.max()) if col.size else 0.0
        lo = float(col.min()) if col.size else 0.0
        peak = max(peak, abs(hi), abs(lo))
        hot = ((col >= hi - eps) & (hi > 0.5)) | ((col <= lo + eps) & (lo < -0.5))
        if int(hot.sum()) < 3:
            continue
        edges = np.diff(np.concatenate([[0], hot.astype(np.int8), [0]]))
        for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
            if 3 <= int(b - a) <= limit:
                total += int(b - a)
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


def dereverb_model() -> dict[str, Any]:
    """Whether the optional ``dereverb-v1-Large`` weights are on disk. Nothing is downloaded."""
    roots: list[Path] = []
    raw = os.environ.get("HYPNOMIX_STEMS_MODELS_DIR", "").strip()
    if raw and not _traversal(raw):
        roots.append(Path(raw).expanduser())
    home = os.environ.get("HYPNOMIX_HOME", "").strip()
    base = Path(home).expanduser() if home and not _traversal(home) else (Path.home() / ".hypnomix")
    roots.append(base / "models" / "stems")
    roots.append(base / "models")
    token = MODEL_NAME.lower()
    found: Path | None = None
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
            break
    return {
        "model": MODEL_NAME,
        "model_installed": found is not None,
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


def _gentle_tail(audio: np.ndarray, sr: int, amount: float) -> np.ndarray:
    """Turn a decay down. A steady tone is left alone. This is not the optional neural model."""
    amount = float(np.clip(amount, 0.0, 1.0))
    if amount <= 0.0:
        return audio
    mono = audio.mean(axis=1)
    hop = max(1, int(0.005 * sr))
    frames = max(1, mono.size // hop)
    use = frames * hop
    inst = np.sqrt((mono[:use] ** 2).reshape(frames, hop).mean(axis=1) + 1e-20)
    release = float(np.exp(-5.0 / 180.0))
    env = np.empty(frames, dtype=np.float64)
    level = 0.0
    for i, sample in enumerate(inst):
        coef = 0.0 if sample > level else release
        level = coef * level + (1.0 - coef) * float(sample)
        env[i] = level
    ratio = inst / (env + 1e-12)
    tail = np.clip((0.85 - ratio) / 0.85, 0.0, 1.0)
    gain = 1.0 - amount * tail * 0.65
    gain = np.convolve(gain, np.ones(3) / 3.0, mode="same")
    curve = np.repeat(gain, hop)
    if curve.shape[0] < audio.shape[0]:
        curve = np.pad(curve, (0, audio.shape[0] - curve.shape[0]), mode="edge")
    out = audio * curve[: audio.shape[0], None]
    if not np.all(np.isfinite(out)):
        raise ValueError("tail trim produced a broken sample")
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


def _output_dir(source: Path, session: Path | None, output_dir, preview: bool) -> Path:
    if output_dir:
        if _traversal(str(output_dir)):
            raise ValueError("invalid output_dir: directory traversal is not allowed")
        dest = Path(str(output_dir)).expanduser().resolve()
    else:
        base = session if session is not None else source.parent
        dest = (base / "restored").resolve()
    if preview:
        dest = dest / "preview"
    anchor = session if session is not None else source.parent
    if not _inside(dest, anchor):
        raise ValueError("restored audio must stay inside the session folder")
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def _destination(folder: Path, source: Path) -> Path:
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", source.stem).strip("_")[:48] or "clip"
    dest = folder / f"{stem}-restored.wav"
    n = 2
    while dest.exists() or dest.resolve() == source.resolve():
        dest = folder / f"{stem}-restored-{n}.wav"
        n += 1
        if n > 1000:
            raise ValueError("too many restored takes already")
    if dest.resolve() == source.resolve():
        raise ValueError("refusing to overwrite the original")
    return dest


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
        work = _gentle_tail(work, sr, level["tail"])
        method = "gentle_tail_trim"
        if model["model_installed"]:
            log.append(f"dereverb: {MODEL_NAME} is installed; this pass still uses a gentle tail trim")
        else:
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
    dest = _destination(folder, source)
    if dest.resolve() == source.resolve():
        raise ValueError("refusing to overwrite the original")
    import soundfile as sf

    sf.write(str(dest), np.asarray(work, dtype=np.float32), sr, subtype="FLOAT")
    after = analyze_clip(dest, session_dir=session if session is not None else dest.parent.parent, engine=engine)
    return {
        "ok": True,
        "preview": bool(preview),
        "intensity": intensity,
        "operations": chosen,
        "dereverb_method": method or None,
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


def handle_get(path, engine=None, q=None):
    """GET /api/daw/restoration/status -> (200, report), or None when the path is not ours."""
    clean = str(path or "").split("?", 1)[0].rstrip("/")
    if clean == "/api/daw/restoration/status":
        return 200, status_report()
    return None


def handle_post(path, body, engine=None):
    """POST analyze or apply. A bad path is 400, a missing file is 404."""
    clean = str(path or "").split("?", 1)[0].rstrip("/")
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
