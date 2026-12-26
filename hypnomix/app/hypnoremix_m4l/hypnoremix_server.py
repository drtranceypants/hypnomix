#!/usr/bin/env python3
"""HypnoRemix Local Companion Daemon for Ableton Live (HypnoRemix.amxd).

Provides a localhost HTTP JSON API (default http://127.0.0.1:56780) that connects
the HypnoRemix Max for Live device directly to the shared ai-producer / HypnoMix
audio engine:
  - GET  /health           Liveness + version + capabilities check
  - POST /remix/plan       Build a non-destructive remix layer plan for an open Live set
  - POST /remix/generate   Generate key/BPM/chord-locked stems + 64-pad Push 3 kit + MIDI groove
  - POST /tune/vocal       Chord/harmony-safe vocal pitch tuning + overlap-safe comp rendering
  - POST /critic/ratchet   10-check Release Gate QA + optional $0 subscription AI critic -> ±3dB moves
  - POST /master/export    Run HypnoMaster (-14/-11/-9 LUFS) + append-only 48k/24b WAV + 44.1k/320k MP3

All exports follow the append-only Desktop safety invariant and never overwrite
original .als files or raw source audio.
"""
from __future__ import annotations

import argparse
import hmac
import json
import math
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import hypnoremix_dsp as dsp  # noqa: E402
try:
    _REPO_TOP = HERE.parents[2]
except IndexError:                         # a very shallow install folder
    _REPO_TOP = HERE
if (_REPO_TOP / "hypnomix" / "core").is_dir() and str(_REPO_TOP) not in sys.path:
    sys.path.append(str(_REPO_TOP))        # lets the daemon reuse HypnoMix's own loudness meters when it runs from the repo

SILENT_DBFS = -60.0
SILENT_MESSAGE = "Capture was silent \u2014 play the song while capturing"
# The shortest capture the critic will judge. The Release Gate itself only refuses audio under 0.25 s, but its
# checks need room to see anything: loudness is read in 0.4 s blocks, the dynamics check follows a 1 s short-term
# loudness curve (3 s is three readings), the dropout scan slides a 1.4 s window over the middle of the clip, and the
# vocal-gap rule looks for a 3 s hole. Under that a verdict is a guess and a fader move is noise (a 0.25 s capture
# once got a -2.5 dB move). The device records 20 s, so normal use is far above this.
MIN_CAPTURE_SECONDS = 3.0


def _rms_dbfs(y: np.ndarray) -> float:
    """RMS level in dBFS over the finite samples; a capture of only NaN or infinity reads as silent (-120)."""
    if y is None or not len(y):
        return -120.0
    y = np.asarray(y)
    if not np.isfinite(y).all():
        y = y[np.isfinite(y)]
        if not y.size:
            return -120.0
    return 20.0 * math.log10(max(float(np.sqrt(np.mean(np.square(y, dtype=np.float64)))), 1e-12))


def _true_peak_dbtp(y: np.ndarray, sr: int) -> float | None:
    try:
        from hypnomix.core import dsp as core
        return float(core.true_peak(y, sr))
    except Exception:
        pass
    try:
        from scipy.signal import resample_poly
        up = resample_poly(y, 4, 1, axis=0)
        return 20.0 * math.log10(max(float(np.abs(up).max()), 1e-12))
    except Exception:
        return None


def _integrated_lufs(y: np.ndarray, sr: int) -> float | None:
    """Integrated loudness (BS.1770) or None when no meter is installed (never an estimate passed off as LUFS)."""
    try:
        from hypnomix.core import dsp as core
        v = float(core.lufs(y, sr))
        return v if math.isfinite(v) else None
    except Exception:
        pass
    try:
        import pyloudnorm
        v = float(pyloudnorm.Meter(sr).integrated_loudness(y))
        return v if math.isfinite(v) else None
    except Exception:
        return None


def measure_audio(y: np.ndarray, sr: int) -> dict[str, Any]:
    """Measured integrated LUFS plus sample and true peak (None where a meter is unavailable)."""
    y = dsp.as_stereo(y)
    peak = float(np.abs(y).max()) if len(y) else 0.0
    lufs = _integrated_lufs(y, sr)
    tp = _true_peak_dbtp(y, sr)
    return {
        "lufs": None if lufs is None else round(lufs, 2),
        "sample_peak_dbfs": round(20.0 * math.log10(max(peak, 1e-12)), 2),
        "true_peak_dbtp": None if tp is None else round(tp, 2),
    }


try:
    from hypnomix.ears.release_gate import evaluate_audio_release_gate  # noqa: E402
    FULL_RELEASE_GATE = True
except ImportError:
    try:
        from ears.release_gate import evaluate_audio_release_gate  # noqa: E402
        FULL_RELEASE_GATE = True
    except ImportError:
        FULL_RELEASE_GATE = False

        def evaluate_audio_release_gate(wav_path, *, reference_path=None, vocal_stem_path=None, backing_stem_path=None, profile="remix"):
            """Built-in fallback: only TWO real checks (peak headroom, loudness/crest). Says so in its result."""
            y, sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
            y = dsp.as_stereo(y)
            peak = float(np.abs(y).max()) if len(y) else 0.0
            peak_db = 20.0 * math.log10(max(peak, 1e-12))
            _, rms_db = dsp.active_p85_rms(y, sr)
            lufs = _integrated_lufs(y, sr)
            if lufs is None:
                lufs = rms_db - 0.6
            crest_db = peak_db - rms_db
            failures = []
            checks = {
                "clicks_clipping_and_true_peak": {"ok": peak_db <= -0.5, "metrics": {"sample_peak_dbfs": round(peak_db, 2)}},
                "loudness_and_crest": {"ok": -15.5 <= lufs <= -8.0 and crest_db >= 7.5, "metrics": {"integrated_lufs": round(lufs, 2), "target_lufs_range": [-14.5, -8.5], "crest_factor_db": round(crest_db, 2), "min_crest_factor_db": 8.5, "low_end_crest_db": round(crest_db, 2), "min_low_end_crest_db": 6.5}},
            }
            if not checks["clicks_clipping_and_true_peak"]["ok"]:
                failures.append(f"Peak {peak_db:.1f} dBFS exceeds -0.5 dB headroom ceiling.")
            if not checks["loudness_and_crest"]["ok"]:
                failures.append(f"Loudness {lufs:.1f} LUFS / crest {crest_db:.1f} dB outside remix corridor.")
            return {
                "ok": not failures,
                "status": "pass" if not failures else "refine",
                "failures": failures,
                "failed_checks": [k for k, v in checks.items() if not v["ok"]],
                "checks_by_name": checks,
                "checks_run": list(checks),
                "full_gate": False,
                "metrics": {"integrated_lufs": round(lufs, 2), "sample_peak_dbfs": round(peak_db, 2), "true_peak_dbtp": round(peak_db, 2), "crest_factor_db": round(crest_db, 2)},
            }

# Exports root: ~/Desktop/HypnoMix, or HYPNOREMIX_EXPORT_ROOT (tests and custom setups point it somewhere else).
DESKTOP_ROOT = Path(os.environ.get("HYPNOREMIX_EXPORT_ROOT") or (Path.home() / "Desktop" / "HypnoMix"))
_NAME_LOCK = threading.RLock()            # one lock around "pick a free name" + "write it": concurrent exports never share a name
VERSION = "2.1.2"
MAX_TOTAL_MOVE_DB = 3.0                # most any track may change from its snapshot, across all ratchet passes
MAX_BODY_BYTES = 10 * 1024 * 1024  # 10 MB JSON request cap


class PathValidationError(ValueError):
    """Raised when a requested directory path violates confinement rules."""


class PayloadValidationError(ValueError):
    """Raised when an HTTP request header or JSON body is invalid or oversized."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = int(status)

class SilentCaptureError(PayloadValidationError):
    """The captured audio has no signal (play the song while capturing)."""

    def __init__(self, message: str = SILENT_MESSAGE) -> None:
        super().__init__(message, 422)

STYLE_PROFILES: dict[str, dict[str, Any]] = {
    "Organic Indie Folk": {
        "layers": [
            {"key": "drums", "name": "64-Pad Organic Drum Machine", "gain_db": -6.0, "pan": 0.0, "role": "drums"},
            {"key": "pads", "name": "3-Voice Harmony Choir & Swells", "gain_db": -8.0, "pan": 0.0, "role": "pads"},
            {"key": "bass", "name": "Warm Cello & Sub Bed", "gain_db": -7.5, "pan": 0.0, "role": "bass"},
            {"key": "risers", "name": "Reverse Swells & 1-Shot Delays", "gain_db": -8.5, "pan": 0.0, "role": "fx"},
        ],
        "target_crest_db": 11.5,
    },
    "Spacey Trance Drift": {
        "layers": [
            {"key": "pads", "name": "Spacey Sidechain Trance Pad", "gain_db": -5.5, "pan": 0.0, "role": "pads"},
            {"key": "bass", "name": "Dreamy Rolling Sub Pulse", "gain_db": -7.0, "pan": 0.0, "role": "bass"},
            {"key": "risers", "name": "Cathedral Shimmer & Risers", "gain_db": -7.5, "pan": 0.0, "role": "fx"},
        ],
        "target_crest_db": 11.0,
    },
    "Hypnotic Astral Trance": {
        "layers": [
            {"key": "pads", "name": "Astral 16th Arp Pluck", "gain_db": -4.5, "pan": 0.0, "role": "arp"},
            {"key": "bass", "name": "Driving Rolling Trance Bass", "gain_db": -5.5, "pan": 0.0, "role": "bass"},
            {"key": "drums", "name": "Hypnotic 4-on-Floor Percussion", "gain_db": -6.5, "pan": 0.0, "role": "drums"},
            {"key": "risers", "name": "Astral Risers & Drop Impacts", "gain_db": -6.5, "pan": 0.0, "role": "fx"},
        ],
        "target_crest_db": 10.2,
    },
    "Widescreen Cinematic": {
        "layers": [
            {"key": "pads", "name": "Widescreen Strings & Horn Swells", "gain_db": -6.0, "pan": 0.0, "role": "pads"},
            {"key": "bass", "name": "Deep Cinema Sub Boom", "gain_db": -7.0, "pan": 0.0, "role": "bass"},
            {"key": "risers", "name": "Cinematic Sweeps & Drops", "gain_db": -7.5, "pan": 0.0, "role": "fx"},
        ],
        "target_crest_db": 12.0,
    },
    "Lo-Fi Chill": {
        "layers": [
            {"key": "drums", "name": "Dusty Vinyl Breakbeat", "gain_db": -6.5, "pan": 0.0, "role": "drums"},
            {"key": "pads", "name": "Warm Tape Electric Piano & Haze", "gain_db": -7.0, "pan": 0.0, "role": "pads"},
            {"key": "bass", "name": "Mellow Warm Soft Sub", "gain_db": -7.5, "pan": 0.0, "role": "bass"},
        ],
        "target_crest_db": 12.5,
    },
    "Boom-Bap Flip": {
        "layers": [
            {"key": "drums", "name": "Swung Boom-Bap Pocket", "gain_db": -5.0, "pan": 0.0, "role": "drums"},
            {"key": "bass", "name": "Punchy 808 / Warm Sub", "gain_db": -6.5, "pan": 0.0, "role": "bass"},
            {"key": "risers", "name": "Tape Stop & Reverse Chops", "gain_db": -8.0, "pan": 0.0, "role": "fx"},
        ],
        "target_crest_db": 10.5,
    },
    "House / Deep Electronic": {
        "layers": [
            {"key": "drums", "name": "Deep House Top & Clap Loop", "gain_db": -5.5, "pan": 0.0, "role": "drums"},
            {"key": "bass", "name": "Warm Deep House Bassline", "gain_db": -6.0, "pan": 0.0, "role": "bass"},
            {"key": "pads", "name": "Pumping Sidechain Analog Synth Chords", "gain_db": -6.5, "pan": 0.0, "role": "pads"},
            {"key": "risers", "name": "Filter Sweep Risers & Drops", "gain_db": -7.0, "pan": 0.0, "role": "fx"},
        ],
        "target_crest_db": 10.0,
    },
}


def _safe_slug(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text or "").strip()).strip("_-")
    return s[:48].strip("_-") or "Ableton_Set"


def _append_only_path(directory: Path, stem: str, ext: str) -> Path:
    """A path in `directory` that does not exist yet (stem, then stem_v2, stem_v3 ...). Never an existing one.

    With ext == "" the folder is also created inside the lock, so two requests never get the same folder."""
    with _NAME_LOCK:
        base_resolved = directory.resolve()
        cand = directory / f"{stem}{ext}"
        cand_resolved = cand.resolve()
        cand_resolved.relative_to(base_resolved)
        if cand_resolved == base_resolved:
            raise ValueError(f"Output path escapes or equals directory: {cand}")
        directory.mkdir(parents=True, exist_ok=True)
        n = 1
        while True:
            cand_vn = cand if n == 1 else directory / f"{stem}_v{n}{ext}"
            cand_vn.resolve().relative_to(base_resolved)
            if not cand_vn.exists() and not cand_vn.is_symlink():
                if ext == "":
                    cand_vn.mkdir()
                return cand_vn
            n += 1


def _is_desktop_working_dir(cand_resolved: Path) -> bool:
    """Return True iff cand_resolved is strictly under <DESKTOP_ROOT>/<slug>/_working."""
    desk_resolved = DESKTOP_ROOT.resolve()
    try:
        rel = cand_resolved.relative_to(desk_resolved)
    except ValueError:
        return False
    parts = rel.parts
    return len(parts) >= 2 and parts[1] == "_working" and parts[0] not in ("", ".", "..", "_working")


def _validate_working_or_kit_dir(
    candidate_path: str | Path,
    allowed_roots: list[Path] | tuple[Path, ...],
    *,
    allow_desktop_working: bool = True,
    reject_root: bool = False,
) -> Path:
    raw = str(candidate_path).strip() if candidate_path is not None else ""
    if not raw:
        raise PathValidationError("Directory path must not be empty")
    cand_resolved = Path(raw).expanduser().resolve()
    for root in allowed_roots:
        root_resolved = Path(root).expanduser().resolve()
        if reject_root and cand_resolved == root_resolved:
            raise PathValidationError(
                f"Disallowed directory path '{candidate_path}': must be a folder inside the allowed root, not the root itself"
            )
        try:
            cand_resolved.relative_to(root_resolved)
            return cand_resolved
        except ValueError:
            continue
    if allow_desktop_working and _is_desktop_working_dir(cand_resolved):
        return cand_resolved
    raise PathValidationError(
        f"Disallowed directory path '{candidate_path}': must remain inside allowed working or kit roots"
    )


def _normalize_speed_tier(config: dict[str, Any]) -> str:
    raw = str(config.get("speed_tier") or config.get("speed") or "medium").strip().lower()
    if raw.startswith("fast"):
        return "fast"
    if raw.startswith("slow"):
        return "slow"
    return "medium"


def build_remix_plan(set_info: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    style = str(config.get("style") or "Organic Indie Folk")
    artist_prompt = str(config.get("artist_prompt") or "").strip()
    toggles = config.get("toggles") or {}
    depth = max(0.0, min(100.0, float(config.get("depth", 55.0))))
    depth_db = (depth - 55.0) * 0.08
    speed_tier = _normalize_speed_tier(config)
    organic_only = bool(config.get("organic_only", False))
    breakdown_style = str(config.get("breakdown_style") or "none").strip().lower()

    profile = STYLE_PROFILES.get(style, STYLE_PROFILES["Organic Indie Folk"])
    if artist_prompt:
        low = artist_prompt.lower()
        if any(k in low for k in ("trance", "astral", "uplifting", "euphoric", "progressive")):
            profile = STYLE_PROFILES["Hypnotic Astral Trance"]
        elif any(k in low for k in ("washed out", "ambient", "chill", "lo-fi", "lofi")):
            profile = STYLE_PROFILES["Lo-Fi Chill"]
        elif any(k in low for k in ("hip-hop", "boom-bap", "soul flip", "chopped vocal")):
            profile = STYLE_PROFILES["Boom-Bap Flip"]
        elif any(k in low for k in ("house", "uk garage", "melodic house", "deep groove")):
            profile = STYLE_PROFILES["House / Deep Electronic"]

    selected = []
    for layer in profile["layers"]:
        if toggles.get(layer["key"], True):
            role = "pads" if (organic_only and layer["role"] == "arp") else layer["role"]
            selected.append({
                "key": layer["key"],
                "name": layer["name"],
                "role": role,
                "gain_db": round(layer["gain_db"] + depth_db, 1),
                "pan": layer["pan"],
            })

    return {
        "style": style,
        "artist_prompt": artist_prompt,
        "speed_tier": speed_tier,
        "organic_only": organic_only,
        "breakdown_style": breakdown_style,
        "depth": depth,
        "tempo": float(set_info.get("tempo") or 120.0),
        "loop_start_beats": float(set_info.get("loop_start_beats") or 0.0),
        "layers": selected,
        "target_crest_db": profile["target_crest_db"],
    }


def _load_audio_file(path_str: str | None, target_sr: int | None = None) -> tuple[np.ndarray | None, int | None]:
    if not path_str:
        return None, None
    p = Path(path_str)
    if not p.exists() or p.stat().st_size < 1024:
        return None, None
    _check_audio_duration(p)
    try:
        d, sr_in = sf.read(str(p), dtype="float64", always_2d=True)
        arr = dsp.as_stereo(d)
        if target_sr and sr_in != target_sr:
            arr = dsp.resample_audio(arr, sr_in, target_sr)
            return arr, target_sr
        return arr, int(sr_in)
    except Exception:
        return None, None


def _collect_host_audio(
    capture_wav: str,
    config: dict[str, Any],
    data: dict[str, Any] | None = None,
) -> tuple[np.ndarray | None, int, dict[str, np.ndarray]]:
    """Load host/reference/source_stems audio for RMS calibration and sample-flip DSP."""
    data = data or {}
    sr = 48000
    stems: dict[str, np.ndarray] = {}

    cap_path = str(data.get("captured_audio_path") or config.get("captured_audio_path") or capture_wav or "")
    ref_path = str(data.get("reference_path") or config.get("reference_path") or "")
    raw_stems = data.get("source_stems") or config.get("source_stems")

    cap_arr, cap_sr = _load_audio_file(cap_path)
    if cap_arr is not None and _rms_dbfs(cap_arr) < SILENT_DBFS:
        raise SilentCaptureError()
    if cap_arr is not None and cap_sr:
        sr = cap_sr

    ref_arr, ref_sr = _load_audio_file(ref_path, target_sr=sr if cap_arr is not None else None)
    if cap_arr is None and ref_arr is not None and ref_sr:
        sr = ref_sr

    if isinstance(raw_stems, dict):
        for k, v in raw_stems.items():
            arr, s_sr = _load_audio_file(str(v), target_sr=sr)
            if arr is not None:
                stems[str(k)] = arr
                if cap_arr is None and ref_arr is None and s_sr:
                    sr = s_sr
    elif isinstance(raw_stems, list):
        for idx, item in enumerate(raw_stems):
            pth = item.get("path") if isinstance(item, dict) else str(item)
            nm = item.get("name", f"stem_{idx}") if isinstance(item, dict) else f"stem_{idx}"
            arr, s_sr = _load_audio_file(pth, target_sr=sr)
            if arr is not None:
                stems[str(nm)] = arr
                if cap_arr is None and ref_arr is None and s_sr:
                    sr = s_sr

    host = cap_arr if cap_arr is not None else ref_arr
    if host is None and stems:
        min_len = max(len(a) for a in stems.values())
        acc = np.zeros((min_len, 2), dtype=np.float64)
        for a in stems.values():
            acc[: len(a)] += a
        host = acc
    return host, sr, stems


def _smooth_periodic_duck(phase: np.ndarray, floor: float = 0.55, rise_rate: float = 5.0) -> np.ndarray:
    ramp_in = 0.5 * (1.0 - np.cos(np.pi * np.minimum(1.0, phase * 24.0)))
    ramp_out = 0.5 * (1.0 - np.cos(np.pi * np.minimum(1.0, (1.0 - phase) * 24.0)))
    return floor + (1.0 - floor) * (1.0 - np.exp(-phase * rise_rate)) * ramp_in * ramp_out


def _smooth_periodic_pluck(phase: np.ndarray, floor: float = 0.40, decay_rate: float = 3.2) -> np.ndarray:
    ramp_in = 0.5 * (1.0 - np.cos(np.pi * np.minimum(1.0, phase * 24.0)))
    ramp_out = 0.5 * (1.0 - np.cos(np.pi * np.minimum(1.0, (1.0 - phase) * 24.0)))
    return floor + (1.0 - floor) * np.exp(-phase * decay_rate) * ramp_in * ramp_out


def _synth_chord_bed_phase_continuous(
    role: str,
    sr: int,
    n_samples: int,
    bpm: float,
    chords: list[dict[str, Any]],
    organic_only: bool,
) -> np.ndarray:
    """Synthesize continuous-phase (np.cumsum) chord-locked pads, arps, or sub beds."""
    beat_s = 60.0 / max(40.0, float(bpm))
    bar_s = 4.0 * beat_s
    bar_n = max(1, int(round(bar_s * sr)))
    t = np.arange(n_samples, dtype=np.float64) / sr
    beat_phase = (t % beat_s) / beat_s
    step16_phase = (t % (beat_s / 4.0)) / (beat_s / 4.0)

    bar_indices = np.minimum(len(chords) - 1, (np.arange(n_samples) // bar_n).astype(np.int64))
    roots = np.array([c["root_hz"] for c in chords], dtype=np.float64)[bar_indices]
    thirds = np.array([c["root_hz"] * (2.0 ** (c["intervals"][1] / 12.0)) for c in chords], dtype=np.float64)[bar_indices]
    fifths = np.array([c["root_hz"] * (2.0 ** (c["intervals"][2] / 12.0)) for c in chords], dtype=np.float64)[bar_indices]

    if role == "bass":
        # Continuous-phase sub fundamental + gentle 2nd harmonic
        ph1 = np.cumsum(2.0 * np.pi * roots / sr)
        ph2 = np.cumsum(4.0 * np.pi * roots / sr)
        env = _smooth_periodic_pluck((t % (beat_s / 2.0)) / (beat_s / 2.0), floor=0.45, decay_rate=3.2)
        sub = (0.82 * np.sin(ph1) + 0.18 * np.sin(ph2)) * env
        return np.stack([sub, sub], axis=1) * 0.28

    if role == "arp" and not organic_only:
        step_idx = (np.floor(t / (beat_s / 4.0)).astype(np.int64)) % 8
        pool = np.stack([roots * 2.0, thirds * 2.0, fifths * 2.0, roots * 4.0, fifths * 2.0, thirds * 4.0, fifths * 2.0, thirds * 2.0], axis=1)
        freq = pool[np.arange(n_samples), step_idx]
        ph = np.cumsum(2.0 * np.pi * freq / sr)
        env = np.exp(-step16_phase * 7.0) * np.minimum(1.0, step16_phase * 40.0)
        sig = (0.72 * np.sin(ph) + 0.28 * np.sin(2.0 * ph)) * env
        pan_l = 0.55 + 0.30 * np.sin(2 * np.pi * t / (bar_s * 2.0))
        return np.stack([sig * pan_l, sig * (1.0 - pan_l)], axis=1) * 0.26

    # Warm chord pad (3-Voice Choir / Analog Synth / Strings)
    sidechain = _smooth_periodic_duck(beat_phase, floor=0.55, rise_rate=4.5)
    f_r = roots * 2.0
    f_t = thirds * 2.0
    f_f = fifths * 2.0
    ph_r = np.cumsum(2.0 * np.pi * f_r / sr)
    ph_t = np.cumsum(2.0 * np.pi * (f_t * 1.0025) / sr)
    ph_f = np.cumsum(2.0 * np.pi * (f_f * 0.9975) / sr)
    l = (0.38 * np.sin(ph_r) + 0.28 * np.sin(ph_t) + 0.24 * np.sin(ph_f)) * sidechain
    r = (0.38 * np.sin(ph_r * 0.999) + 0.28 * np.sin(ph_t * 0.998) + 0.24 * np.sin(ph_f * 1.002)) * sidechain
    out = np.stack([l, r], axis=1) * 0.24
    if organic_only:
        out = dsp.lowpass_warm(out, sr, cutoff_hz=3800.0, order=2)
    return out


def _synth_layer(
    role: str,
    sr: int,
    n_samples: int,
    bpm: float,
    root_hz: float,
    ref_audio: np.ndarray | None,
    *,
    speed_tier: str = "medium",
    chords: list[dict[str, Any]] | None = None,
    organic_only: bool = False,
    breakdown_style: str = "none",
) -> np.ndarray:
    """Generate clean, musical, tempo- and key/chord-locked stereo companion stems."""
    t = np.arange(n_samples, dtype=np.float64) / sr
    beat_s = 60.0 / max(40.0, float(bpm))
    bar_s = 4.0 * beat_s
    beat_phase = (t % beat_s) / beat_s
    step16_phase = (t % (beat_s / 4.0)) / (beat_s / 4.0)

    if role in ("pads", "arp", "bass") and speed_tier in ("medium", "slow") and chords:
        out = _synth_chord_bed_phase_continuous(role, sr, n_samples, bpm, chords, organic_only)
        # Blend in real warm varispeed chops on pads for medium/slow when source audio is available
        if role == "pads" and ref_audio is not None and len(ref_audio) >= int(0.4 * sr):
            seg = ref_audio[: min(len(ref_audio), int(2.0 * beat_s * sr))]
            v5 = dsp.apply_cosine_fades(dsp.varispeed_chop(seg, sr, -5.0, lpf_hz=4200.0), sr, 25.0, 25.0)
            v12 = dsp.apply_cosine_fades(dsp.varispeed_chop(seg, sr, -12.0, lpf_hz=3800.0), sr, 25.0, 25.0)
            tiled5 = np.tile(v5, (int(math.ceil(n_samples / max(1, len(v5)))), 1))[:n_samples]
            tiled12 = np.tile(v12, (int(math.ceil(n_samples / max(1, len(v12)))), 1))[:n_samples]
            out = out * 0.72 + tiled5 * 0.16 + tiled12 * 0.12
    elif role == "pads":
        sidechain = _smooth_periodic_duck(beat_phase, floor=0.50, rise_rate=5.0)
        f1, f2, f3 = root_hz * 2.0, root_hz * 3.0, root_hz * 4.0
        l = (0.35 * np.sin(2 * np.pi * f1 * t) + 0.25 * np.sin(2 * np.pi * (f2 * 1.003) * t) + 0.18 * np.sin(2 * np.pi * (f3 * 0.997) * t)) * sidechain
        r = (0.35 * np.sin(2 * np.pi * (f1 * 0.998) * t) + 0.25 * np.sin(2 * np.pi * (f2 * 0.997) * t) + 0.18 * np.sin(2 * np.pi * (f3 * 1.003) * t)) * sidechain
        out = np.stack([l, r], axis=1) * 0.22
        if organic_only:
            out = dsp.lowpass_warm(out, sr, cutoff_hz=4000.0, order=2)
    elif role == "arp":
        ratios = [2.0, 3.0, 4.0, 3.0, 4.5, 4.0, 3.0, 2.5]
        step_idx = (np.floor(t / (beat_s / 4.0)).astype(np.int64)) % len(ratios)
        freq = root_hz * np.array([ratios[i] for i in step_idx], dtype=np.float64)
        phase = np.cumsum(2.0 * np.pi * freq / sr)
        env = np.exp(-step16_phase * 7.5) * np.minimum(1.0, step16_phase * 40.0)
        sig = (0.7 * np.sin(phase) + 0.3 * np.sin(2.0 * phase)) * env
        pan_l = 0.55 + 0.35 * np.sin(2 * np.pi * t / (bar_s * 2.0))
        out = np.stack([sig * pan_l, sig * (1.0 - pan_l)], axis=1) * 0.26
    elif role == "bass":
        env = _smooth_periodic_pluck((t % (beat_s / 2.0)) / (beat_s / 2.0), floor=0.35, decay_rate=3.5)
        sub = (0.78 * np.sin(2 * np.pi * root_hz * t) + 0.22 * np.sin(4 * np.pi * root_hz * t)) * env
        out = np.stack([sub, sub], axis=1) * 0.26
    elif role == "drums":
        rng = np.random.default_rng(42)
        noise = rng.standard_normal(n_samples)
        hp_noise = np.diff(noise, prepend=0.0)
        hat_env = np.exp(-step16_phase * 18.0) * (0.35 + 0.65 * (((np.floor(t / (beat_s / 4.0)).astype(np.int64)) % 4) == 2))
        kick_period = beat_s * (2.0 if breakdown_style == "half_time" else 1.0)
        k_phase = (t % kick_period) / kick_period
        kick_env = np.exp(-k_phase * 14.0)
        kick_pitch = 52.0 + 75.0 * np.exp(-k_phase * 30.0)
        kick = np.sin(np.cumsum(2 * np.pi * kick_pitch / sr)) * kick_env * 0.22
        hats = hp_noise * hat_env * 0.08
        out = np.stack([kick + hats * 0.9, kick + hats * 1.1], axis=1)
        if breakdown_style == "drumless" and n_samples > int(4.0 * bar_s * sr):
            # Smoothly duck drums during mid-section breakdown (bars 3..4)
            b0 = int(2.0 * bar_s * sr)
            b1 = min(n_samples, int(3.0 * bar_s * sr))
            out[b0:b1] *= 0.15
    else:  # fx / risers / reverse swells
        if ref_audio is not None and len(ref_audio) >= int(0.4 * sr):
            out = dsp.beat_locked_reverse_swell(ref_audio, sr, n_samples, bpm, organic_only=organic_only)
        else:
            bar_phase = (t % bar_s) / bar_s
            swell_env = np.where(
                bar_phase < 0.90,
                0.5 * (1.0 - np.cos(np.pi * (bar_phase / 0.90))),
                0.5 * (1.0 + np.cos(np.pi * ((bar_phase - 0.90) / 0.10))),
            )
            tone = np.sin(2 * np.pi * (root_hz * 4.0) * t) + 0.5 * np.sin(2 * np.pi * (root_hz * 6.0) * t)
            out = np.stack([tone, tone], axis=1) * (swell_env[:, None] ** 1.35) * 0.16

    out = dsp.apply_cosine_fades(out, sr, fade_in_ms=25.0, fade_out_ms=25.0)
    out = dsp.soft_tanh_ceiling(out, ceiling=dsp.CEIL_NEG1_DBFS)
    return out.astype(np.float32)


def generate_remix_stems(
    set_info: dict[str, Any],
    capture_wav: str,
    config: dict[str, Any],
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data = data or {}
    plan = build_remix_plan(set_info, config)
    bpm = plan["tempo"]
    speed_tier = plan["speed_tier"]
    organic_only = plan["organic_only"]
    breakdown_style = plan["breakdown_style"]
    depth = plan["depth"]

    host_audio, sr, source_stems = _collect_host_audio(capture_wav, config, data)
    root_hz = dsp.estimate_root_hz(host_audio.mean(axis=1), sr) if host_audio is not None else 110.0

    song_bars = max(8, int(round(float(set_info.get("loop_length_beats") or 32.0) / 4.0)))
    if host_audio is not None:
        dur_s = max(4.0, min(480.0, len(host_audio) / float(sr)))
    else:
        dur_s = song_bars * (4.0 * 60.0 / max(bpm, 40.0))
    n_samples = int(round(dur_s * sr))
    n_bars = max(1, int(math.ceil(dur_s / (4.0 * 60.0 / max(bpm, 40.0)))))

    chords = None
    if speed_tier in ("medium", "slow") and host_audio is not None:
        chords = dsp.extract_local_chord_progression(host_audio, sr, bpm, n_bars, deep=(speed_tier == "slow"))

    song_slug = _safe_slug(str(config.get("artist_prompt") or plan["style"]))
    work_dir = _append_only_path(
        DESKTOP_ROOT / "Ableton_Live_M4L" / "_working",
        f"{song_slug}_{int(time.time())}",
        "",
    )
    work_dir.mkdir(parents=True, exist_ok=True)

    # Generate raw stem buffers
    stem_items: list[tuple[dict[str, Any], np.ndarray]] = []
    depth_scale = 0.55 + 0.65 * (depth / 100.0)
    host_p85_rms, host_p85_db = dsp.active_p85_rms(host_audio, sr) if host_audio is not None else (0.12, -18.4)
    host_sub_rms = dsp.band_rms_30_140(host_audio, sr) if host_audio is not None else 0.05

    for layer in plan["layers"]:
        wav = _synth_layer(
            layer["role"],
            sr,
            n_samples,
            bpm,
            root_hz,
            host_audio,
            speed_tier=speed_tier,
            chords=chords,
            organic_only=organic_only,
            breakdown_style=breakdown_style,
        ).astype(np.float64)

        if host_audio is not None:
            if layer["role"] == "bass":
                # Unweighted 30-140 Hz linear RMS matching so sub supports rather than buries host
                cur_sub = dsp.band_rms_30_140(wav, sr)
                target_sub = min(host_sub_rms * 0.72, max(host_sub_rms * 0.50 * depth_scale, 1e-5))
                if cur_sub > 1e-6 and target_sub > 1e-6:
                    wav *= min(3.5, target_sub / cur_sub)
            else:
                cur_p85, _ = dsp.active_p85_rms(wav, sr)
                role_rel = {"drums": 0.42, "pads": 0.36, "arp": 0.34, "fx": 0.30}.get(layer["role"], 0.35)
                target_rms = host_p85_rms * role_rel * depth_scale
                if cur_p85 > 1e-6:
                    wav *= min(4.0, target_rms / cur_p85)
        stem_items.append((layer, wav))

    # Combined-stems headroom guard: summed_stems <= host_rms - 3.0 dB, peak <= -1.0 dBFS
    if stem_items:
        summed = np.sum([w for _, w in stem_items], axis=0)
        if host_audio is not None:
            max_sum_rms = host_p85_rms * (10.0 ** (-3.0 / 20.0))
            sum_rms, _ = dsp.active_p85_rms(summed, sr)
            if sum_rms > max_sum_rms and sum_rms > 1e-9:
                scale = max_sum_rms / sum_rms
                stem_items = [(l, w * scale) for l, w in stem_items]
                summed = np.sum([w for _, w in stem_items], axis=0)

        sum_peak = float(np.max(np.abs(summed)))
        if sum_peak > dsp.CEIL_NEG1_DBFS:
            pk_scale = dsp.CEIL_NEG1_DBFS / sum_peak
            stem_items = [(l, w * pk_scale) for l, w in stem_items]
            summed = np.sum([w for _, w in stem_items], axis=0)

        sum_p85_rms, sum_p85_db = dsp.active_p85_rms(summed, sr)
        sum_peak_db = 20.0 * math.log10(max(float(np.max(np.abs(summed))), 1e-12))
    else:
        sum_p85_db = -120.0
        sum_peak_db = -120.0

    out_layers = []
    for layer, wav in stem_items:
        wav_clean = dsp.soft_tanh_ceiling(wav, ceiling=dsp.CEIL_NEG1_DBFS).astype(np.float32)
        out_path = work_dir / f"{_safe_slug(layer['name'])}.wav"
        sf.write(str(out_path), wav_clean, sr, subtype="PCM_24")
        out_layers.append({
            "name": layer["name"],
            "role": layer["role"],
            "wav_path": str(out_path),
            "start_beats": plan["loop_start_beats"],
            "gain_db": layer["gain_db"],
            "pan": layer["pan"],
        })

    # 64-Pad Push 3 micro-sample kit + Notes 36..99 groove
    kit_dir = work_dir / "64pad_kit"
    env_kit_dir = os.environ.get("HYPNOREMIX_SAMPLER_KIT_DIR")
    allowed_kit_roots = [
        Path(env_kit_dir or (Path.home() / ".hypnomix" / "ableton_kits")).resolve(),
        (DESKTOP_ROOT / "Ableton_Live_M4L" / "_working").resolve(),
    ]
    explicit_kit_dir = config.get("sampler_kit_dir") or data.get("sampler_kit_dir")
    validated_kit_dir = None
    if explicit_kit_dir is not None and str(explicit_kit_dir).strip() != "":
        validated_kit_dir = _validate_working_or_kit_dir(
            str(explicit_kit_dir),
            allowed_kit_roots,
            allow_desktop_working=True,
            reject_root=True,
        )

    mirror_dir = None
    if bool(config.get("export_sampler_kit", data.get("export_sampler_kit", False))):
        if validated_kit_dir is not None:
            mirror_dir = validated_kit_dir
        else:
            default_kit_dir = Path(env_kit_dir) if env_kit_dir else (Path.home() / ".hypnomix" / "ableton_kits" / "latest_64pad")
            mirror_dir = _validate_working_or_kit_dir(
                default_kit_dir,
                allowed_kit_roots,
                allow_desktop_working=True,
            )

    kit_info = dsp.export_64pad_sampler_kit(
        host_audio,
        sr,
        bpm,
        root_hz,
        kit_dir,
        style=plan["style"],
        organic_only=organic_only,
        fast_mode=(speed_tier == "fast"),
        mirror_dir=mirror_dir,
    )
    for mc in kit_info["midi_clips"]:
        mc["start_beats"] = plan["loop_start_beats"]

    # Optional chord/harmony-safe auto_tune on vocal_path / vocal_clips
    tuned_vocal = None
    toggles = config.get("toggles") or {}
    auto_tune_on = bool(config.get("auto_tune", toggles.get("auto_tune", False)))
    vocal_path = data.get("vocal_path") or config.get("vocal_path")
    vocal_clips = data.get("vocal_clips") or config.get("vocal_clips")
    if auto_tune_on and (vocal_path or vocal_clips):
        guide_path = data.get("guide_path") or config.get("guide_path")
        ref_for_tune = data.get("reference_path") or config.get("reference_path") or (capture_wav if capture_wav and Path(capture_wav).exists() else None)
        tuned_vocal = dsp.tune_vocal_chord_safe(
            vocal_path=vocal_path,
            vocal_clips=vocal_clips,
            out_dir=work_dir / "tuned_vocal",
            guide_path=guide_path,
            reference_path=ref_for_tune,
            key_str=config.get("key"),
            **_tune_kwargs(data, config, amount_keys=("tune_amount", "amount")),
        )

    return {
        "ok": True,
        "bpm": bpm,
        "speed_tier": speed_tier,
        "organic_only": organic_only,
        "breakdown_style": breakdown_style,
        "root_hz": round(root_hz, 1),
        "chords": chords or [],
        "work_dir": str(work_dir),
        "layers": out_layers,
        "kit_dir": kit_info["kit_dir"],
        "kit_json": kit_info["kit_json"],
        "mirrored_kit_dir": kit_info["mirrored_dir"],
        "midi_clips": kit_info["midi_clips"],
        "tuned_vocal": tuned_vocal,
        "headroom": {
            "host_p85_db": round(host_p85_db, 2),
            "summed_stems_p85_db": round(sum_p85_db, 2),
            "summed_stems_peak_db": round(sum_peak_db, 2),
            "host_sub_30_140_rms": round(host_sub_rms, 6),
        },
        "summary": f"{len(out_layers)} stems + 64-pad kit @ {bpm:.0f} BPM ({speed_tier})",
    }


TUNE_DEFAULTS = {"amount": 0.35, "tolerance": 20.0, "max_cents": 25.0}   # house rule: tune 35%, notes >20 cents off, max 25 cents


def _tune_settings(data: dict[str, Any], config: dict[str, Any], amount_keys: tuple[str, ...] = ("amount",)) -> dict[str, Any]:
    """Effective gentle-tuning numbers for a request. Unless the request says "person_approved": true they are
    clamped to amount <= 0.35, tolerance >= 20 cents, max shift <= 25 cents."""
    def pick(keys: tuple[str, ...], default: float) -> float:
        for src in (data, config):
            for k in keys:
                if src.get(k) is not None:
                    return float(src[k])
        return default

    approved = bool(data.get("person_approved") or config.get("person_approved"))
    amount = pick(amount_keys, TUNE_DEFAULTS["amount"])
    tol = pick(("tolerance",), TUNE_DEFAULTS["tolerance"])
    mx = pick(("max_cents",), TUNE_DEFAULTS["max_cents"])
    if not approved:
        amount = min(amount, TUNE_DEFAULTS["amount"])
        tol = max(tol, TUNE_DEFAULTS["tolerance"])
        mx = min(mx, TUNE_DEFAULTS["max_cents"])
    return {"amount": amount, "tolerance": tol, "max_cents": mx, "person_approved": approved}


def _tune_kwargs(data: dict[str, Any], config: dict[str, Any], amount_keys: tuple[str, ...] = ("amount",)) -> dict[str, Any]:
    """Keyword arguments for dsp.tune_vocal_chord_safe: the clamped numbers, plus person_approved when the DSP takes it."""
    t = _tune_settings(data, config, amount_keys)
    kw: dict[str, Any] = {"amount": t["amount"], "tolerance": t["tolerance"], "max_cents": t["max_cents"]}
    try:
        import inspect
        if "person_approved" in inspect.signature(dsp.tune_vocal_chord_safe).parameters:
            kw["person_approved"] = t["person_approved"]
    except (TypeError, ValueError):
        pass
    return kw


def tune_vocal_endpoint(data: dict[str, Any]) -> dict[str, Any]:
    config = data.get("config") or {}
    out_dir_raw = data.get("out_dir") if "out_dir" in data else config.get("out_dir")
    work_base = (DESKTOP_ROOT / "Ableton_Live_M4L" / "_working").resolve()
    if out_dir_raw is not None:
        out_dir = _validate_working_or_kit_dir(
            str(out_dir_raw),
            [work_base],
            allow_desktop_working=True,
        )
    else:
        out_dir = _append_only_path(
            DESKTOP_ROOT / "Ableton_Live_M4L" / "_working",
            f"tune_{int(time.time())}",
            "",
        )
    limits = _tune_settings(data, config)
    res = dsp.tune_vocal_chord_safe(
        vocal_path=data.get("vocal_path") or config.get("vocal_path"),
        vocal_clips=data.get("vocal_clips") or config.get("vocal_clips"),
        out_dir=out_dir,
        guide_path=data.get("guide_path") or config.get("guide_path"),
        reference_path=data.get("reference_path") or config.get("reference_path"),
        key_str=data.get("key") or config.get("key"),
        drift=float(data.get("drift", config.get("drift", 0.0))),
        render_audio=bool(data.get("render_audio", config.get("render_audio", True))),
        **_tune_kwargs(data, config),
    )
    if isinstance(res, dict):
        res.setdefault("tuning_limits", {
            "amount": limits["amount"], "tolerance_cents": limits["tolerance"],
            "max_cents": limits["max_cents"], "person_approved": limits["person_approved"],
        })
    return res


def parse_ai_critic_notes(raw_text: str) -> dict[str, Any]:
    """Negation-safe parser for subscription AI critic prose (ignores 'not muddy', 'no harshness', etc.)."""
    clauses = re.split(r"[.!?\n;]+", raw_text or "")
    neg_re = re.compile(r"\b(no|not|never|zero|without|free\s+of|isn't|aren't|doesn't|hardly|avoid(?:ed)?)\b", re.I)

    flags = {"mud": False, "buried_vocals": False, "harsh": False, "excess_sub": False}
    actionable_notes: list[str] = []

    for clause in clauses:
        c = clause.strip()
        if not c:
            continue
        low = c.lower()
        # Check negation strictly on the local clause before triggering any cue
        has_neg = bool(neg_re.search(low))
        if has_neg:
            continue
        if any(k in low for k in ("muddy", "muddiness", "boxy", "250-500", "250–500", "low-mid buildup")):
            flags["mud"] = True
            actionable_notes.append(c)
        if any(k in low for k in ("vocals buried", "buried vocal", "vocal buried", "hard to hear the vocal", "lift vocal")):
            flags["buried_vocals"] = True
            actionable_notes.append(c)
        if any(k in low for k in ("harsh", "piercing", "sibilant", "sibilance", "too bright")):
            flags["harsh"] = True
            actionable_notes.append(c)
        if any(k in low for k in ("boomy", "too much sub", "overpowering bass", "sub buildup")):
            flags["excess_sub"] = True
            actionable_notes.append(c)

    return {"flags": flags, "actionable_notes": actionable_notes[:6]}


def _run_subscription_ai_critic(cap: Path, timeout_s: int = 90) -> dict[str, Any]:
    """Run $0 subscription ears/gemini_opinion.py --backend agy with bounded timeout."""
    script = REPO_ROOT / "ears" / "gemini_opinion.py"
    if not script.exists():
        return {"used": False, "status": "unavailable", "error": "gemini_opinion.py missing"}
    try:
        with tempfile.TemporaryDirectory(prefix="hypnomix-remixer-") as td:
            cmd = [
                sys.executable,
                str(script),
                str(cap),
                "--backend",
                "agy",
                "--out",
                td,
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=min(90, int(timeout_s)))
            if proc.returncode != 0:
                return {"used": False, "status": "fallback", "error": (proc.stderr or proc.stdout).strip()[:240]}
            md_files = list(Path(td).glob("*.md"))
            raw = md_files[0].read_text(encoding="utf-8") if md_files else proc.stdout
            parsed = parse_ai_critic_notes(raw)
            return {
                "used": True,
                "backend": "agy",
                "status": "ok",
                "flags": parsed["flags"],
                "notes": parsed["actionable_notes"],
            }
    except subprocess.TimeoutExpired:
        return {"used": False, "status": "timeout_fallback", "error": f"agy timed out after {timeout_s}s"}
    except Exception as exc:
        return {"used": False, "status": "fallback", "error": str(exc)[:240]}


_VOCAL_WORDS = ("vocal", "vocals", "vox", "voc", "singer", "vocalist", "bgv", "bgvs", "choir", "harm", "harms", "harmony", "harmonies")
_INSTRUMENT_WORDS = ("guitar", "guitars", "gtr", "gtrs", "synth", "synths", "keys", "key", "bass", "piano", "organ", "strings",
                     "string", "sax", "violin", "cello", "horn", "horns", "drums", "kick", "snare", "pad", "pads")


def _is_vocal_name(name: str) -> bool:
    """A vocal track by its name. "Lead" alone is not enough, and a name that is an instrument ("Lead Guitar") never is."""
    tokens = [t for t in re.split(r"[^a-z0-9]+", str(name or "").lower()) if t]
    if any(t in _INSTRUMENT_WORDS for t in tokens):
        return False
    return any(t in _VOCAL_WORDS for t in tokens)


def select_vocal_tracks(tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The user's vocal tracks to move: a vocal GROUP or its children, never both (the group wins when everything
    inside it is a vocal; if it holds anything else, its vocal children are moved one by one instead)."""
    cand = [tr for tr in tracks if not tr.get("is_remix") and _is_vocal_name(tr.get("name", ""))]
    cand_ids = {str(tr.get("id")) for tr in cand if tr.get("id") is not None}
    by_id = {str(tr.get("id")): tr for tr in tracks if tr.get("id") is not None}

    def parent(tr: dict[str, Any]) -> dict[str, Any] | None:
        gid = tr.get("group_id")
        return by_id.get(str(gid)) if gid not in (None, "", 0, "0") else None

    def ancestors(tr: dict[str, Any]) -> list[dict[str, Any]]:
        out, seen, cur = [], set(), parent(tr)
        while cur is not None and id(cur) not in seen:
            seen.add(id(cur))
            out.append(cur)
            cur = parent(cur)
        return out

    def group_is_all_vocal(g: dict[str, Any]) -> bool:
        gid = str(g.get("id"))
        for tr in tracks:
            if tr is g or tr.get("is_foldable") or str(g.get("id")) not in [str(a.get("id")) for a in ancestors(tr)]:
                continue
            if str(tr.get("id")) not in cand_ids:
                return False
        return True

    movable_groups = {str(tr.get("id")) for tr in cand if tr.get("is_foldable") and tr.get("id") is not None and group_is_all_vocal(tr)}
    out = []
    for tr in cand:
        if tr.get("is_foldable") and str(tr.get("id")) not in movable_groups:
            continue                        # a mixed group is never moved as a whole
        if any(str(a.get("id")) in movable_groups for a in ancestors(tr)):
            continue                        # its group is moved instead
        out.append(tr)
    return out


SECTION_SKIPPED_CHECKS = ("intro_outro_envelope",)
SECTION_NOTE = "Not judged on a short section: the master export checks how the whole song starts and ends."


SONG_ONLY_PLAIN = {
    "true_peak": "its peaks are over the ceiling (the master export's limiter handles that)",
    "low_end_crest": "its low end is squashed",
    "mud": "its low mids are muddy",
    "sub_excess": "it has a lot of sub bass",
    "sub_thin": "its low end is thin",
    "bright": "its top end is harsh or hissy",
    "vocal_snr": "its vocal sits low under the music",
    "bare_acapella": "it has bare a cappella gaps",
}

# each value the critic moves faders for, and the check it belongs to
CRITIC_KEY_CHECK = {
    "true_peak": "clicks_clipping_and_true_peak",
    "low_end_crest": "loudness_and_crest",
    "mud": "tonal_balance_corridor",
    "sub_excess": "tonal_balance_corridor",
    "sub_thin": "tonal_balance_corridor",
    "bright": "tonal_balance_corridor",
    "vocal_snr": "vocal_snr_and_anti_acapella",
    "bare_acapella": "vocal_snr_and_anti_acapella",
}

STALL_DB = 0.25          # a value moved last pass that improved less than this is not the remix's doing
SONG_MARGIN_DB = 1.0     # a problem the song alone already has is the remix's only when the remix makes it this much worse


def _finite(v: Any) -> bool:
    """A real number the critic can act on: NaN or infinity (a failed measurement) never moves a fader."""
    return (isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_))
            and math.isfinite(float(v)))


def critic_progress(checks_by_name: dict[str, Any], gate_metrics: dict[str, Any] | None = None) -> dict[str, float]:
    """One number per value the critic moves faders for, higher = better, so two passes (or the song alone and the
    song with the remix) can be compared. Each tonal band is its own value: one band that can't be fixed must not
    hide another that is improving. NaN or infinite measurements are left out, so they make no move."""
    out: dict[str, float] = {}

    def _m(name: str) -> dict[str, Any]:
        return (checks_by_name.get(name) or {}).get("metrics") or {}

    tp = _m("clicks_clipping_and_true_peak").get("true_peak_dbtp")
    if tp is None:
        tp = (gate_metrics or {}).get("true_peak_dbtp")
    if _finite(tp):
        out["true_peak"] = round(-float(tp), 2)
    lec = _m("loudness_and_crest").get("low_end_crest_db")
    if _finite(lec):
        out["low_end_crest"] = round(float(lec), 2)
    bands = {k: float(v) for k, v in (_m("tonal_balance_corridor").get("bands_rel_mid_db") or {}).items() if _finite(v)}
    if "low_mid_mud_250_500" in bands:
        out["mud"] = round(-bands["low_mid_mud_250_500"], 2)
    if "sub_bass_35_120" in bands:
        out["sub_excess"] = round(-bands["sub_bass_35_120"], 2)
        out["sub_thin"] = round(bands["sub_bass_35_120"], 2)
    if "harshness_2500_5500" in bands or "air_hiss_7000_14000" in bands:
        out["bright"] = round(-max(bands.get("harshness_2500_5500", -99.0) - 3.5,
                                   bands.get("air_hiss_7000_14000", -99.0) - 1.0), 2)
    c9m = _m("vocal_snr_and_anti_acapella")
    snr = c9m.get("median_vocal_to_backing_snr_db")
    if _finite(snr):
        out["vocal_snr"] = round(float(snr), 2)
    if "bare_acapella_dropouts" in c9m:
        out["bare_acapella"] = -float(len(c9m.get("bare_acapella_dropouts") or []))
    return out


def gate_as_section(gate: dict[str, Any]) -> dict[str, Any]:
    """A critic capture is a short section (about 20 s), so its first and last moments are not the song's intro and
    ending: the ending check is skipped and the edge-silence notes are dropped. The master export runs the whole gate."""
    g = dict(gate)
    cbn = dict(g.get("checks_by_name") or {})
    skip_ids: set[Any] = set()
    for name in SECTION_SKIPPED_CHECKS:
        c = cbn.get(name)
        if c:
            skip_ids.add(c.get("id"))
            cbn[name] = dict(c, ok=True, skipped=True, advisory=True, reasons=[], listen=[], note=SECTION_NOTE)
    g["checks_by_name"] = cbn
    if isinstance(g.get("checks"), list):
        g["checks"] = [cbn.get(c.get("name"), c) if isinstance(c, dict) else c for c in g["checks"]]
    skip = set(SECTION_SKIPPED_CHECKS) | {i for i in skip_ids if i is not None}
    g["failed_checks"] = [n for n in (g.get("failed_checks") or []) if n not in skip]
    g["failures"] = [f for f in (g.get("failures") or []) if not any(n in str(f) for n in SECTION_SKIPPED_CHECKS)]
    g["listen"] = [x for x in (g.get("listen") or []) if isinstance(x, dict)
                   and x.get("check") not in skip and x.get("id") not in skip
                   and not str(x.get("note") or "").startswith(("The song starts with", "The song ends with"))]
    if not g["failed_checks"]:
        g["ok"] = True
        if str(g.get("status", "")).upper() == "FAIL":
            g["status"] = "PASS"
    g["checks_run"] = [n for n in (g.get("checks_run") or cbn) if n not in skip]
    g["section"] = True
    return g


def gate_pass_text(n_checks: int, full_gate: bool, n_spots: int = 0, section: bool = False) -> str:
    """Says exactly which checks ran: never claims the full Release Gate when only the basic ones are installed."""
    if full_gate:
        text = (f"All {n_checks} checks for this section passed; Master checks the song's start and end" if section
                else f"All {n_checks} Release Gate checks passed")
        if n_spots:
            text += f" \u2014 {n_spots} spot{'s' if n_spots != 1 else ''} to check by ear"
        return text
    return f"{n_checks} basic checks passed \u2014 full Release Gate not installed"


def _add_track_move(acc: dict[int, dict[str, Any]], track_idx: int, delta_db: float, reason: str, track_id: Any = None) -> None:
    if track_idx not in acc:
        acc[track_idx] = {"track_index": int(track_idx), "delta_db": 0.0, "reasons": [], "track_id": track_id}
    acc[track_idx]["delta_db"] += float(delta_db)
    if reason not in acc[track_idx]["reasons"]:
        acc[track_idx]["reasons"].append(reason)


def evaluate_and_recommend_mix(
    set_info: dict[str, Any],
    capture_wav: str,
    config: dict[str, Any],
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run 10-check ears/release_gate.py + optional subscription AI critic -> ±3.0 dB LOM moves."""
    data = data or {}
    cap = Path(capture_wav) if capture_wav else None
    if not cap or not cap.exists() or cap.stat().st_size < 4096:
        return {
            "ok": False,
            "verdict": "no_audio",
            "score": 0,
            "moves": [],
            "findings": ["Capture WAV missing or silent — press Play/Capture first."],
        }

    _check_audio_duration(cap)
    try:
        y_cap, _sr_cap = sf.read(str(cap), dtype="float32", always_2d=True)
    except Exception:
        y_cap = None
    # NaN or infinite samples count as silence: a capture of nothing but NaN once got a -1.5 dB move
    if y_cap is not None and _rms_dbfs(y_cap[np.isfinite(y_cap)]) < SILENT_DBFS:
        return {"ok": False, "verdict": "silent", "score": 0, "moves": [], "findings": [SILENT_MESSAGE], "error": SILENT_MESSAGE}
    cap_seconds = (float(y_cap.shape[0]) / float(_sr_cap)) if (y_cap is not None and _sr_cap) else None
    del y_cap
    if cap_seconds is not None and cap_seconds < MIN_CAPTURE_SECONDS:
        # no moves and no "progress": a capture too short to judge must not start (or extend) a stalled state
        msg = (f"Too short to judge: record at least {MIN_CAPTURE_SECONDS:g} seconds "
               f"(this capture is {cap_seconds:.1f} s)")
        return {"ok": False, "verdict": "too_short", "score": 0, "moves": [], "findings": [msg], "error": msg}

    gate_profile = str(config.get("gate_profile") or ("premaster" if config.get("is_premaster") else "remix"))
    if gate_profile not in ("master", "premaster", "remix", "import"):
        gate_profile = "remix"

    ref_path = data.get("reference_path") or config.get("reference_path")
    vox_stem = data.get("vocal_stem_path") or config.get("vocal_stem_path")
    back_stem = data.get("backing_stem_path") or config.get("backing_stem_path")

    stub_kw: dict[str, Any] = {}
    stubbed = data.get("stubbed_plugins") or config.get("stubbed_plugins")
    if isinstance(stubbed, (list, tuple)) and any(str(x).strip() for x in stubbed):
        stub_kw["stubbed_plugins"] = [str(x) for x in stubbed]       # only passed when there are some: an older gate lacks it
    gate = evaluate_audio_release_gate(
        str(cap),
        reference_path=ref_path if (ref_path and Path(ref_path).exists()) else None,
        vocal_stem_path=vox_stem if (vox_stem and Path(vox_stem).exists()) else None,
        backing_stem_path=back_stem if (back_stem and Path(back_stem).exists()) else None,
        profile=gate_profile,
        **stub_kw,
    )
    if not (data.get("full_song") or config.get("full_song")):
        gate = gate_as_section(gate)

    tracks = set_info.get("tracks") or []
    remix_tracks = [tr for tr in tracks if tr.get("is_remix")]
    pad_verb_tracks = [          # only HypnoRemix's own layers: the user's pad/string/chord tracks are never touched
        tr for tr in remix_tracks
        if any(k in str(tr.get("name", "")).lower() for k in ("pad", "reverb", "verb", "return", "choir", "horn", "string", "chord"))
    ]
    bass_tracks = [
        tr for tr in tracks
        if tr.get("is_remix") and any(k in str(tr.get("name", "")).lower() for k in ("bass", "sub", "cello", "808"))
    ]
    bright_tracks = [
        tr for tr in tracks
        if tr.get("is_remix") and any(k in str(tr.get("name", "")).lower() for k in ("arp", "riser", "fx", "shimmer", "hat", "drum"))
    ]
    vocal_tracks = select_vocal_tracks(tracks)

    move_acc: dict[int, dict[str, Any]] = {}
    findings: list[str] = list(gate.get("failures") or [])
    checks_by_name = gate.get("checks_by_name") or {}
    listen = [dict(x) for x in (gate.get("listen") or []) if isinstance(x, dict)]
    for item in listen:
        note = str(item.get("note") or "").strip()
        t = item.get("time_s")
        if isinstance(t, (int, float)) and t >= 0:
            secs = int(round(float(t)))
            findings.append(f"Listen at {secs // 60}:{secs % 60:02d} \u2014 {note}")
        elif note:
            findings.append(note)

    # what the song ALONE measures (known only offline, where HypnoDAW has the song on its own): a problem the song
    # already has is not the remix's doing unless the remix makes it more than 1 dB worse, and then only that much is
    # the remix's to fix. Compared value by value, never by whole check (a quiet unmastered song fails check 4 on
    # loudness alone; that must not hide a low end the remix squashes).
    song_metrics = data.get("song_metrics") if isinstance(data.get("song_metrics"), dict) else {}
    song_only: list[str] = []
    # a value the last passes moved faders for that barely changed: more of the same move is a wasted capture. Once
    # stalled it stays stalled for the rest of the run (passed back and forth in "progress").
    progress = critic_progress(checks_by_name, gate.get("metrics"))
    prev = data.get("previous") if isinstance(data.get("previous"), dict) else {}
    prev_metrics = prev.get("metrics") if isinstance(prev.get("metrics"), dict) else {}
    stalled = {n for n in (prev.get("moved") or []) if isinstance(n, str)
               and _finite(prev_metrics.get(n)) and n in progress
               and progress[n] - float(prev_metrics[n]) < STALL_DB}
    stalled |= {n for n in (prev.get("stalled") or []) if isinstance(n, str)}
    stalled_hit: list[str] = []
    reason_key: dict[str, tuple[str, int]] = {}

    c4m = (checks_by_name.get("loudness_and_crest") or {}).get("metrics") or {}
    c9m = (checks_by_name.get("vocal_snr_and_anti_acapella") or {}).get("metrics") or {}
    limits = {"true_peak": 0.5, "low_end_crest": float(c4m.get("min_low_end_crest_db", 6.5)), "mud": -5.5,
              "sub_excess": -14.0, "sub_thin": -14.0, "bright": 0.0,
              "vocal_snr": float(c9m.get("min_snr_threshold_db", -9.0)), "bare_acapella": 0.0}

    def _need(key: str) -> float:
        """How far this value is past its line and the remix's to fix (0 = no move): its check failed and counts
        (advisory checks only point to places to listen), and it is neither the song's own nor stalled."""
        c = checks_by_name.get(CRITIC_KEY_CHECK[key]) or {}
        if not c or c.get("ok", True) or c.get("advisory"):
            return 0.0
        m, lim = progress.get(key), limits[key]
        if not _finite(m) or not _finite(lim) or m >= lim:
            return 0.0
        excess = lim - m
        s0 = song_metrics.get(key)
        if _finite(s0) and float(s0) < lim:
            worse = float(s0) - m
            if worse <= SONG_MARGIN_DB:
                if key not in song_only:
                    song_only.append(key)
                return 0.0
            excess = min(excess, worse)
        if key in stalled:
            if key not in stalled_hit:
                stalled_hit.append(key)
            return 0.0
        return excess

    def _mv(key: str, track_idx: int, delta_db: float, reason: str, track_id: Any = None) -> None:
        """A move made for one value (remembered with its direction, so the next pass can see whether it helped)."""
        _add_track_move(move_acc, track_idx, delta_db, reason, track_id=track_id)
        reason_key[reason] = (key, 1 if delta_db > 0 else -1)

    def _half(excess: float) -> float:
        """About half the measured excess, 0.1 dB steps, at least 0.5 dB and at most 2.5 dB (so passes converge, never overshoot)."""
        return max(0.5, min(2.5, round(float(excess) * 0.5, 1)))

    # Check #3: True peak. Only real headroom trouble (above -0.5 dBTP) moves faders; loudness is the master's job.
    e = _need("true_peak")
    if e:
        cut = _half(e + 0.5)
        for tr in remix_tracks:
            _mv("true_peak", tr["index"], -cut, "true_peak_headroom", track_id=tr.get("id"))

    # Check #4: Loudness & Crest. A capture is the mix BEFORE mastering: its loudness alone is not a fault (the master
    # export sets it), so it is a note, not a failure, unless the crest says the mix itself is squashed.
    c4 = checks_by_name.get("loudness_and_crest") or {}
    loudness_only = False
    if c4 and not c4.get("ok", True) and not c4.get("advisory"):
        loudness_only = (float(c4m.get("crest_factor_db", 99.0)) >= float(c4m.get("min_crest_factor_db", 0.0))
                         and float(c4m.get("low_end_crest_db", 99.0)) >= float(c4m.get("min_low_end_crest_db", 0.0)))
        if loudness_only and _finite(c4m.get("integrated_lufs")):
            findings = [f for f in findings if "loudness_and_crest" not in f and not f.startswith("Loudness ")]
            findings.append(f"Loudness before mastering: {float(c4m['integrated_lufs']):.1f} LUFS. "
                            "The master export brings it to your loudness target.")
    if _need("low_end_crest"):
        for tr in (bass_tracks or remix_tracks):
            _mv("low_end_crest", tr["index"], -1.5, "low_end_crest", track_id=tr.get("id"))

    # Check #6: Tonal balance corridor (mud 250-500 Hz, sub, harshness, hiss): half the excess, per band
    e = _need("mud")
    if e:
        for tr in (pad_verb_tracks or remix_tracks):
            _mv("mud", tr["index"], -_half(e), "low_mid_mud_250_500", track_id=tr.get("id"))
    e = _need("sub_excess")
    if e:
        for tr in (bass_tracks or remix_tracks):
            _mv("sub_excess", tr["index"], -_half(e), "excess_sub_bass", track_id=tr.get("id"))
    e = _need("sub_thin")
    if e:
        # only a bass layer can add low end: lifting a pad, drums or FX for it adds mids and makes it thinner still
        for tr in bass_tracks:
            _mv("sub_thin", tr["index"], +_half(e), "thin_sub_bass", track_id=tr.get("id"))
    e = _need("bright")
    if e:
        for tr in (bright_tracks or remix_tracks):
            _mv("bright", tr["index"], -_half(e), "harshness_hiss", track_id=tr.get("id"))

    # Check #9: Vocal SNR & Anti-Bare-Acapella
    e = _need("vocal_snr")
    if e:
        # Preserve lead-vs-harmony balance by lifting all vocal tracks uniformly and tucking remix layers by half that
        lift = _half(e)
        for tr in vocal_tracks:
            _mv("vocal_snr", tr["index"], +lift, "vocal_snr_clarity", track_id=tr.get("id"))
        # with no vocal track to lift, the remix layers make the whole move (half of it left the gap open for passes)
        tuck = round(lift * 0.5, 2) if vocal_tracks else lift
        for tr in remix_tracks:
            _mv("vocal_snr", tr["index"], -tuck, "vocal_snr_headroom", track_id=tr.get("id"))
    if _need("bare_acapella"):
        for tr in (pad_verb_tracks or remix_tracks):
            _mv("bare_acapella", tr["index"], +1.5, "anti_bare_acapella", track_id=tr.get("id"))

    if song_only:
        what = "; ".join(SONG_ONLY_PLAIN.get(n, n.replace("_", " ")) for n in song_only)
        findings.append(f"Your song already has this before the remix layers are added: {what}. Changing the remix "
                        "level can't fix it, so the remix faders were left alone for it.")
    if stalled_hit:
        what = "; ".join(SONG_ONLY_PLAIN.get(n, n.replace("_", " ")).replace("its ", "the ") for n in stalled_hit)
        findings.append(f"Changing the remix level last pass didn't change this, so it comes from your own tracks: "
                        f"{what}. The remix faders were left alone for it.")

    # Optional explicit user vocal balance bias
    vocal_bias = float(config.get("vocal_balance_db", 0.0))
    if abs(vocal_bias) >= 0.5 and vocal_tracks:
        delta_v = max(-2.5, min(2.5, vocal_bias * 0.4))
        for tr in vocal_tracks:
            _add_track_move(move_acc, tr["index"], delta_v, "vocal_balance_bias", track_id=tr.get("id"))

    # Optional $0 subscription AI critic (opt-in or Slow mode)
    use_ai = bool(config.get("use_ai_critic", data.get("use_ai_critic", False)))
    ai_critic: dict[str, Any] = {"used": False, "status": "skipped"}
    if use_ai:
        ai_critic = _run_subscription_ai_critic(cap, timeout_s=int(config.get("ai_timeout_s", 90)))
        if ai_critic.get("used"):
            flags = ai_critic.get("flags") or {}
            if flags.get("mud"):
                for tr in (pad_verb_tracks or remix_tracks):
                    _add_track_move(move_acc, tr["index"], -1.0, "ai_critic_mud", track_id=tr.get("id"))
                findings.append("[AI Critic] Detected low-mid mud — trimming pad/reverb layers.")
            if flags.get("buried_vocals"):
                for tr in vocal_tracks:
                    _add_track_move(move_acc, tr["index"], +1.0, "ai_critic_vocal_lift", track_id=tr.get("id"))
                findings.append("[AI Critic] Vocals slightly buried — lifting vocal bus.")
            if flags.get("harsh"):
                for tr in (bright_tracks or remix_tracks):
                    _add_track_move(move_acc, tr["index"], -1.0, "ai_critic_harshness", track_id=tr.get("id"))
            if flags.get("excess_sub"):
                for tr in (bass_tracks or remix_tracks):
                    _add_track_move(move_acc, tr["index"], -1.0, "ai_critic_sub", track_id=tr.get("id"))

    # Clamp every move strictly to [-3.0, +3.0] dB per ratchet pass
    moves: list[dict[str, Any]] = []
    by_index = {int(t["index"]): t for t in tracks if "index" in t}
    for idx in sorted(move_acc):
        item = move_acc[idx]
        lo, hi = -3.0, 3.0
        tr = by_index.get(idx) or {}
        cur_db, base_db = tr.get("volume_db"), tr.get("baseline_db")
        if isinstance(cur_db, (int, float)) and isinstance(base_db, (int, float)):
            # the TOTAL change since the snapshot stays within +-3 dB, however many passes ran
            lo, hi = max(lo, base_db - MAX_TOTAL_MOVE_DB - cur_db), min(hi, base_db + MAX_TOTAL_MOVE_DB - cur_db)
            lo, hi = min(lo, 0.0), max(hi, 0.0)
        clamped = round(max(lo, min(hi, float(item["delta_db"]))), 2)
        if abs(clamped) >= 0.1:
            mv = {
                "track_index": idx,
                "delta_db": clamped,
                "reason": ",".join(item["reasons"]),
            }
            if item.get("track_id") is not None:
                mv["track_id"] = item["track_id"]
            moves.append(mv)

    # the values whose moves survived the +-3 dB clamp in the direction they asked for (a move clamped away, or
    # cancelled by an opposite move on the same track, was not made)
    moved_checks = list(dict.fromkeys(
        reason_key[r][0] for mv in moves for r in str(mv.get("reason", "")).split(",")
        if r in reason_key and reason_key[r][0] in progress
        and (1 if float(mv["delta_db"]) > 0 else -1) == reason_key[r][1]))
    gm = gate["metrics"]
    failed_checks = [n for n in (gate.get("failed_checks") or [])
                     if not (checks_by_name.get(n) or {}).get("advisory")
                     and not (loudness_only and n in (4, "loudness_and_crest"))]
    score = max(1.0, min(10.0, 9.5 - len(failed_checks) * 1.1 - len(listen) * 0.2))
    checks_run = list(gate.get("checks_run") or checks_by_name)
    full_gate = bool(gate.get("full_gate", FULL_RELEASE_GATE))
    if not failed_checks:
        findings.insert(0, gate_pass_text(len(checks_run), full_gate, len(listen), section=bool(gate.get("section"))))

    # refine: there are moves to try; pass: nothing left to fix; review: what is left needs your hands or ears
    # (a fader cannot fix it), so the device stops instead of capturing again for nothing
    verdict = "refine" if moves else ("pass" if not failed_checks else "review")
    return {
        "ok": True,
        "verdict": verdict,
        "score": round(score, 1),
        "lufs": gm["integrated_lufs"],
        "peak_db": gm["sample_peak_dbfs"],
        "true_peak_dbtp": gm["true_peak_dbtp"],
        "crest_db": gm["crest_factor_db"],
        "moves": moves,
        "findings": findings,
        "release_gate": {
            "ok": gate["ok"],
            "status": gate["status"],
            "profile": gate_profile,
            "failed_checks": failed_checks,
            "listen": listen,
            "checks_run": checks_run,
            "full_gate": full_gate,
            "metrics": gm,
        },
        "ai_critic": ai_critic,
        # sent back as "previous" with the next pass, so a move that changed nothing is not repeated
        "progress": {"metrics": progress, "moved": moved_checks, "stalled": sorted(stalled)},
    }


def _fallback_limit(src_wav: Path, dst_wav: Path, target_lufs: float) -> None:
    """The internal QUICK master: a plain gain toward the target (at most +14 dB) into a soft clipper. Not HypnoMaster."""
    y, sr = sf.read(str(src_wav), dtype="float64", always_2d=True)
    y = dsp.as_stereo(y)
    if sr != 48000:
        y = dsp.resample_audio(y, sr, 48000)
        sr = 48000
    rms_lin, rms_db = dsp.active_p85_rms(y, sr)
    gain_db = max(-6.0, min(14.0, (target_lufs + 0.6) - rms_db))
    y_g = y * (10.0 ** (gain_db / 20.0))
    y_lim = dsp.soft_tanh_ceiling(y_g, ceiling=dsp.CEIL_NEG1_DBFS)
    for _ in range(2):          # the soft clip only limits sample peaks: trim until the true peak is also at or under -1.0 dBTP
        tp = _true_peak_dbtp(y_lim, sr)
        if tp is None or tp <= -1.0:
            break
        y_lim = y_lim * (10.0 ** ((-1.0 - tp - 0.05) / 20.0))
    sf.write(str(dst_wav), y_lim.astype(np.float32), 48000, subtype="PCM_24")


def _hypnomix_pythonpath() -> str | None:
    """Folder that holds the `hypnomix` package (so `python -m hypnomix.engineer.master` runs), or None if it is not here."""
    env = os.environ.get("HYPNOREMIX_HYPNOMIX_ROOT")
    cands = [Path(env)] if env else []
    cands.append(_REPO_TOP)
    for c in cands:
        if (c / "hypnomix" / "engineer" / "master.py").is_file():
            return str(c)
    try:
        import importlib.util
        if importlib.util.find_spec("hypnomix.engineer.master") is not None:
            return ""                       # importable already, no PYTHONPATH change needed
    except (ImportError, ValueError):
        pass
    return None


def _run_hypnomaster(cap: Path, out_wav: Path, target_lufs: float, tmp_dir: Path, timeout_s: int = 900) -> str | None:
    """Real HypnoMaster (`hypnomix master`): writes a 48 kHz / 24-bit WAV to out_wav. Returns None on success, else why not."""
    if os.environ.get("HYPNOREMIX_NO_EXTERNAL_CLI") == "1":
        return "HypnoMaster switched off (HYPNOREMIX_NO_EXTERNAL_CLI)"
    pp = _hypnomix_pythonpath()
    if pp is None:
        return "HypnoMaster engine not found next to this device"
    env = dict(os.environ)
    if pp:
        env["PYTHONPATH"] = pp + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "hypnomix.engineer.master", str(Path(cap).resolve()), "--target", str(target_lufs), "--out", str(tmp_dir)]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=timeout_s)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"HypnoMaster did not run: {str(exc)[:120]}"
    masters = sorted(tmp_dir.glob("*(master).wav"))
    if res.returncode != 0 or not masters:
        return "HypnoMaster failed: " + ((res.stderr or res.stdout).strip().splitlines() or ["no output"])[-1][:160]
    y_m, sr_m = sf.read(str(masters[-1]), dtype="float64", always_2d=True)
    if sr_m != 48000:
        y_m = dsp.resample_audio(y_m, sr_m, 48000)
    sf.write(str(out_wav), y_m.astype(np.float32), 48000, subtype="PCM_24")
    return None


def _encode_mp3(src_wav: Path, dst_mp3: Path) -> None:
    # Universal 44.1 kHz / 320 kbps CBR MP3 (never 48 kHz MP3, so Google Drive & mobile players never hang).
    # ffmpeg gets no input to read (-nostdin, stdin=DEVNULL), as in engineer/translate.py: otherwise it reads key
    # commands from whatever terminal it inherits.
    subprocess.run(
        ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src_wav), "-ar", "44100", "-ac", "2",
         "-codec:a", "libmp3lame", "-b:a", "320k", str(dst_mp3)],
        check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=600,
    )


def _decoded_true_peak(audio_path: Path, tmp_dir: Path, errors: list[str] | None = None) -> float | None:
    """True peak of a finished file after it is decoded again (what a player hears), or None when it cannot be decoded.

    The file is read by soundfile first (its libsndfile decodes MP3 on every platform, with no extra program), and by
    ffmpeg only when that fails. When both fail, the reasons go into `errors` (if given) so a None says why."""
    try:
        y, sr = sf.read(str(audio_path), dtype="float64", always_2d=True)
        tp = _true_peak_dbtp(dsp.as_stereo(y), sr)
        if tp is not None:
            return round(tp, 2)
        if errors is not None:
            errors.append("soundfile: no true peak from the decoded audio")
    except Exception as exc:
        if errors is not None:
            errors.append(f"soundfile: {str(exc)[:120]}")
    if not shutil.which("ffmpeg"):
        if errors is not None:
            errors.append("ffmpeg not found")
        return None
    dec = tmp_dir / "decoded_check.wav"
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(audio_path), "-c:a", "pcm_f32le", str(dec)],
                       check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=300)
        y, sr = sf.read(str(dec), dtype="float64", always_2d=True)
        tp = _true_peak_dbtp(dsp.as_stereo(y), sr)
        if tp is None and errors is not None:
            errors.append("ffmpeg: no true peak from the decoded audio")
        return None if tp is None else round(tp, 2)
    except Exception as exc:
        if errors is not None:
            detail = getattr(exc, "stderr", None)
            detail = detail.decode("utf-8", "replace").strip() if isinstance(detail, bytes) else ""
            try:
                size = f" (the file is {audio_path.stat().st_size} bytes)"
            except OSError:
                size = ""
            errors.append(f"ffmpeg: {(detail or str(exc))[:160]}{size}")
        return None
    finally:
        try:
            dec.unlink()
        except OSError:
            pass


def _publish_pair(out_dir: Path, stem: str, parts: list[tuple[Path, str]]) -> list[Path]:
    """Move finished files into out_dir under ONE shared version suffix, never overwriting anything there.

    `parts` is [(finished file in the work folder, extension)]. Each file is first copied to a hidden temp sibling in
    out_dir, then renamed into place, all inside the module lock, so a failure leaves no half-written file."""
    with _NAME_LOCK:
        out_dir.mkdir(parents=True, exist_ok=True)
        n = 1
        while True:
            suffix = "" if n == 1 else f"_v{n}"
            finals = [out_dir / f"{stem}{suffix}{ext}" for _, ext in parts]
            if not any(f.exists() or f.is_symlink() for f in finals):
                break
            n += 1
        temps: list[Path] = []
        done: list[Path] = []
        try:
            for (src, _ext), final in zip(parts, finals):
                tmp = out_dir / f".{final.name}.{os.getpid()}.part"
                temps.append(tmp)
                shutil.copyfile(src, tmp)
            for tmp, final in zip(temps, finals):
                os.replace(tmp, final)
                done.append(final)
        except BaseException:
            for f in done:                   # only files this call just created
                try:
                    f.unlink()
                except OSError:
                    pass
            raise
        finally:
            for tmp in temps:
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return finals


def master_and_export(set_info: dict[str, Any], capture_wav: str, config: dict[str, Any]) -> dict[str, Any]:
    cap = Path(capture_wav) if capture_wav else None
    if not cap or not cap.exists() or cap.stat().st_size < 4096:
        return {"ok": False, "error": "Capture WAV missing \u2014 capture the mix before mastering."}
    _check_audio_duration(cap)
    try:
        y_cap, _ = sf.read(str(cap), dtype="float64", always_2d=True)
    except Exception as exc:
        return {"ok": False, "error": f"Capture could not be read: {str(exc)[:120]}"}
    if _rms_dbfs(y_cap) < SILENT_DBFS:
        return {"ok": False, "error": SILENT_MESSAGE}
    del y_cap

    target_lufs = float(config.get("target_lufs", -11.0))
    export_mp3 = bool(config.get("export_mp3", True))
    slug = _safe_slug(str(config.get("artist_prompt") or config.get("style") or "Ableton_Remix"))
    out_dir = DESKTOP_ROOT / "Ableton_Live_M4L"
    work_root = out_dir / "_working"
    tmp_dir = _append_only_path(work_root, f"master_{int(time.time())}", "")     # a folder this call made: it removes it again
    try:
        work_wav = tmp_dir / "master_48k.wav"
        why_not = None
        if bool(config.get("prefer_external_cli", True)):
            why_not = _run_hypnomaster(cap, work_wav, target_lufs, tmp_dir / "hypnomaster")
        else:
            why_not = "HypnoMaster not requested"
        if why_not is None:
            kind, label = "hypnomaster", "HypnoMaster"
        else:
            _fallback_limit(cap, work_wav, target_lufs)
            kind, label = "quick", "Quick master"

        y_m, sr_m = sf.read(str(work_wav), dtype="float64", always_2d=True)
        measured = measure_audio(y_m, sr_m)
        del y_m

        work_mp3 = None
        mp3_error = None
        if export_mp3:
            if shutil.which("ffmpeg"):
                try:
                    work_mp3 = tmp_dir / "master_44k1.mp3"
                    _encode_mp3(work_wav, work_mp3)
                except Exception as exc:
                    work_mp3, mp3_error = None, f"MP3 encoding failed: {str(exc)[:120]}"
            else:
                mp3_error = "ffmpeg not found \u2014 no MP3 written"

        gate_result: dict[str, Any] | None = None
        gate_error = None
        try:
            g = evaluate_audio_release_gate(str(work_wav), profile="master")
            gate_result = {
                "ok": bool(g.get("ok")),
                "failed_checks": list(g.get("failed_checks") or []),
                "failures": list(g.get("failures") or []),
                "listen": list(g.get("listen") or []),
                "metrics": g.get("metrics") or {},
            }
        except Exception as exc:
            gate_error = f"Release Gate check could not run: {str(exc)[:120]}"
        mp3_tp_errors: list[str] = []
        mp3_tp = _decoded_true_peak(work_mp3, tmp_dir, mp3_tp_errors) if work_mp3 else None
        mp3_note = None
        if mp3_tp is not None and mp3_tp > -0.1:
            mp3_note = (f"The MP3 overshoots 0 dBTP after decoding ({mp3_tp:.1f} dBTP); "
                        "lower the loudness target and export again.")

        stem = f"{slug}_{'HypnoMaster' if kind == 'hypnomaster' else 'QuickMaster'}"
        parts = [(work_wav, ".wav")] + ([(work_mp3, ".mp3")] if work_mp3 else [])
        finals = _publish_pair(out_dir, stem, parts)
    finally:
        try:
            if tmp_dir.resolve().parent == work_root.resolve():
                shutil.rmtree(tmp_dir, ignore_errors=True)
        except OSError:
            pass

    out_wav = finals[0]
    out_mp3 = finals[1] if work_mp3 else None
    return {
        "ok": True,
        "master_kind": kind,
        "master_label": label,
        "master_note": " ".join(x for x in (None if why_not is None else f"{label} used: {why_not}", mp3_note) if x) or None,
        "target_lufs": target_lufs,
        "master_lufs": measured["lufs"],
        "measured": measured,
        "wav_path": str(out_wav),
        "wav_sr": 48000,
        "wav_subtype": "PCM_24",
        "mp3_path": str(out_mp3) if out_mp3 else None,
        "mp3_name": out_mp3.name if out_mp3 else None,
        "mp3_sr": 44100 if out_mp3 else None,
        "mp3_bitrate_kbps": 320 if out_mp3 else None,
        "mp3_error": mp3_error,
        "mp3_true_peak_dbtp": mp3_tp,
        "mp3_true_peak_error": ("; ".join(mp3_tp_errors) or None) if mp3_tp is None else None,
        "release_gate": gate_result,
        **({"release_gate_error": gate_error} if gate_error else {}),
    }


AUDIO_EXTENSIONS = (".wav", ".aif", ".aiff", ".flac", ".mp3", ".m4a", ".ogg")
MAX_INPUT_AUDIO_SECONDS = 900.0
_PATH_FIELDS = ("capture_wav", "captured_audio_path", "vocal_path", "guide_path", "reference_path",
                "vocal_stem_path", "backing_stem_path")
# a capture not made yet gets the friendly "capture first" note; a missing gate stem is just left out, as before
_MISSING_OK_FIELDS = ("capture_wav", "captured_audio_path", "vocal_stem_path", "backing_stem_path")


def _resolve_audio_input(value: Any, field: str, missing_ok: bool = False) -> str:
    """Absolute path of an existing regular audio file from a request body, or a 400."""
    raw = str(value).strip() if value is not None else ""
    if not raw or "\x00" in raw:
        raise PayloadValidationError(f"{field}: path must not be empty", status=400)
    try:
        p = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise PayloadValidationError(f"{field}: path could not be resolved", status=400)
    if p.suffix.lower() not in AUDIO_EXTENSIONS:
        raise PayloadValidationError(f"{field}: not an audio file (need one of {', '.join(AUDIO_EXTENSIONS)})", status=400)
    if missing_ok and not p.exists():
        return str(p)
    if not p.is_file():
        raise PayloadValidationError(f"{field}: audio file not found", status=400)
    _check_audio_duration(p)   # every input, not only the capture: nothing over 15 minutes is read
    return str(p)


def _check_audio_duration(path: Any) -> None:
    """Refuse audio longer than 15 minutes before any of it is read into memory."""
    try:
        info = sf.info(str(path))
        seconds = float(info.frames) / float(info.samplerate)
    except Exception:
        return
    if seconds > MAX_INPUT_AUDIO_SECONDS:
        raise PayloadValidationError(
            f"Audio is {seconds / 60.0:.1f} minutes long; the limit is {MAX_INPUT_AUDIO_SECONDS / 60.0:.0f} minutes",
            status=400,
        )


def _sanitize_body_paths(container: dict[str, Any]) -> None:
    """Resolve and check every input audio path in a request body (or its config) in place."""
    for key in _PATH_FIELDS:
        if container.get(key) not in (None, ""):
            container[key] = _resolve_audio_input(container[key], key, missing_ok=key in _MISSING_OK_FIELDS)
    stems = container.get("source_stems")
    if isinstance(stems, dict):
        for k, v in list(stems.items()):
            stems[k] = _resolve_audio_input(v, f"source_stems.{k}")
    elif isinstance(stems, list):
        for i, item in enumerate(stems):
            if isinstance(item, dict):
                if item.get("path") not in (None, ""):
                    item["path"] = _resolve_audio_input(item["path"], f"source_stems[{i}].path")
            else:
                stems[i] = _resolve_audio_input(item, f"source_stems[{i}]")
    clips = container.get("vocal_clips")
    if isinstance(clips, list):
        for i, clip in enumerate(clips):
            if isinstance(clip, dict) and clip.get("audio") is None and clip.get("path") not in (None, ""):
                clip["path"] = _resolve_audio_input(clip["path"], f"vocal_clips[{i}].path")


def _is_loopback_bind_host(host: str) -> bool:
    h = str(host or "").strip().lower().strip("[]")
    return h in ("127.0.0.1", "localhost", "::1")


def _is_allowed_origin(origin: str | None) -> bool:
    if not origin:
        return True
    try:
        parsed = urlsplit(origin.strip())
    except Exception:
        return False
    return parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost")


def _is_allowed_host_header(host_header: str | None) -> bool:
    if not host_header:
        return True
    try:
        parsed = urlsplit(f"http://{host_header.strip()}")
    except Exception:
        return False
    return parsed.hostname in ("127.0.0.1", "localhost", "::1")


class HypnoRemixHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, obj: dict[str, Any]) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_origin_and_host(self, post: bool = False) -> bool:
        site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if site in ("cross-site", "same-site"):
            self._send_json(403, {"ok": False, "error": f"Forbidden Sec-Fetch-Site: {site}"})
            return False
        origin = self.headers.get("Origin")
        if not _is_allowed_origin(origin):
            self._send_json(403, {"ok": False, "error": f"Forbidden Origin: {origin}"})
            return False
        if post and origin:
            port = self.server.server_address[1]
            own = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")
            if origin.strip().rstrip("/") not in own:
                self._send_json(403, {"ok": False, "error": f"Forbidden Origin: {origin}"})
                return False
        if not getattr(self.server, "allow_remote", False):
            host_hdr = self.headers.get("Host")
            if not _is_allowed_host_header(host_hdr):
                self._send_json(403, {"ok": False, "error": f"Forbidden Host header: {host_hdr}"})
                return False
        else:
            token = getattr(self.server, "token", None)
            sent = self.headers.get("X-HypnoRemix-Token") or ""
            if not token or not hmac.compare_digest(sent.encode("utf-8"), str(token).encode("utf-8")):
                self._send_json(401, {"ok": False, "error": "Missing or wrong X-HypnoRemix-Token header"})
                return False
        return True

    def _read_json(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError:
            raise PayloadValidationError("Invalid Content-Length header", status=400)
        if length < 0:
            raise PayloadValidationError("Negative Content-Length header", status=400)
        if length > MAX_BODY_BYTES:
            raise PayloadValidationError(
                f"Request body too large ({length} bytes > {MAX_BODY_BYTES} byte limit)",
                status=413,
            )
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            parsed = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PayloadValidationError(f"Invalid JSON payload: {exc}", status=400)
        if not isinstance(parsed, dict):
            raise PayloadValidationError("JSON body must be an object", status=400)
        return parsed

    def do_GET(self) -> None:
        if not self._check_origin_and_host():
            return
        if self.path == "/health":
            self._send_json(200, {
                "ok": True,
                "name": "HypnoRemix M4L Companion",
                "version": VERSION,
                "styles": list(STYLE_PROFILES.keys()) + ["Custom Artist Prompt"],
                "capabilities": [
                    "remix_plan",
                    "remix_generate",
                    "64pad_sampler_kit",
                    "tune_vocal_chord_safe",
                    "critic_ratchet_release_gate",
                    "hypnomaster_export_48k_wav_44k1_mp3",
                ],
            })
        else:
            self._send_json(404, {"ok": False, "error": f"Unknown route {self.path}"})

    def do_POST(self) -> None:
        if not self._check_origin_and_host(post=True):
            return
        try:
            data = self._read_json()
            _sanitize_body_paths(data)
            if isinstance(data.get("config"), dict):
                _sanitize_body_paths(data["config"])
            set_info = data.get("set_info") or {}
            config = data.get("config") or {}
            capture_wav = str(data.get("capture_wav") or data.get("captured_audio_path") or "")

            if self.path == "/remix/plan":
                self._send_json(200, {"ok": True, "plan": build_remix_plan(set_info, config)})
            elif self.path == "/remix/generate":
                self._send_json(200, generate_remix_stems(set_info, capture_wav, config, data=data))
            elif self.path == "/tune/vocal":
                self._send_json(200, tune_vocal_endpoint(data))
            elif self.path == "/critic/ratchet":
                self._send_json(200, evaluate_and_recommend_mix(set_info, capture_wav, config, data=data))
            elif self.path == "/master/export":
                res = master_and_export(set_info, capture_wav, config)
                self._send_json(200 if res.get("ok") else 400, res)
            else:
                self._send_json(404, {"ok": False, "error": f"Unknown route {self.path}"})
        except PathValidationError as exc:
            self._send_json(403, {"ok": False, "error": str(exc)})
        except PayloadValidationError as exc:
            self._send_json(exc.status, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": str(exc)})


class _Server(ThreadingHTTPServer):
    request_queue_size = 128        # connections that may wait; with Python's own 5 a busy computer resets some (core/serve.py)

    def server_bind(self) -> None:
        # HTTPServer's own asks for this computer's name, which can take half a minute with a slow resolver. Nothing here uses it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def serve(host: str = "127.0.0.1", port: int = 56780, allow_remote: bool = False) -> None:
    if not allow_remote and not _is_loopback_bind_host(host):
        raise ValueError(
            f"Refusing to bind non-loopback host '{host}' without allow_remote=True (--allow-remote)"
        )
    token = os.environ.get("HYPNOREMIX_TOKEN", "")
    if allow_remote and not token:
        raise ValueError("--allow-remote needs a shared secret: set the HYPNOREMIX_TOKEN environment variable first")
    httpd = _Server((host, port), HypnoRemixHandler)
    httpd.allow_remote = bool(allow_remote)  # type: ignore[attr-defined]
    httpd.token = token if allow_remote else None  # type: ignore[attr-defined]
    print(f"HypnoRemix M4L daemon v{VERSION} listening on http://{host}:{port}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=56780)
    ap.add_argument("--allow-remote", action="store_true", help="Allow binding to non-loopback host addresses")
    args = ap.parse_args()
    if not args.allow_remote and not _is_loopback_bind_host(args.host):
        print(
            f"Error: refusing non-loopback --host '{args.host}' without --allow-remote",
            file=sys.stderr,
        )
        return 2
    if args.allow_remote and not os.environ.get("HYPNOREMIX_TOKEN"):
        print(
            "Error: --allow-remote needs a shared secret: set the HYPNOREMIX_TOKEN environment variable "
            "(clients send it as the X-HypnoRemix-Token header)",
            file=sys.stderr,
        )
        return 2
    serve(args.host, args.port, allow_remote=args.allow_remote)
    return 0


if __name__ == "__main__":
    sys.exit(main())
