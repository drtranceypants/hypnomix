"""HypnoDAW · Reusable Sample-Flip, Reverse-Swell & Beat-Shifted Overdub DSP Engine.

Pure numpy / scipy / soundfile DSP primitives for HypnoDAW Remix Mode:
  - `create_reverse_swell`: beat-aligned reverse pad swells & reverse guitar swells
    with raised-cosine anti-click edges, warm analog EQ, and optional kick sidechain pump.
  - `chop_melodic_stem`: bar-respecting rhythmic slicing & phrase rearrangement that
    keeps underlying chord changes intact while scaling phrase variety with `variation`.
  - `make_beat_shifted_stereo_layer`: wide stereo beat-shifted overdub canon (-1 beat L,
    -2 beats R) that weaves around the original guitar/melody without muddying low mids.
  - `make_vocal_chops`: dotted-8th stereo vocal hook chops in breakdowns plus accelerating
    1/2 -> 1/4 -> 1/8 -> 1/16 buildup ratchets with 2-beat pre-drop dead stops.
  - `slice_stems_to_scenes`: bar-exact, click-free per-section WAV slices for Session View.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np

from hypnomix.session.part_levels import section_bars

DEFAULT_SR = 48000

TECHNIQUE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "reverse_pad_swells",
        "label": "Reverse Pad Swells",
        "group": "swells",
        "default": True,
        "desc": "Beat-synced reversed pad & synth swells that bloom into every bar.",
    },
    {
        "id": "reverse_guitar_swells",
        "label": "Reverse Guitar / Melody Swells",
        "group": "swells",
        "default": True,
        "desc": "Your guitar, or your keys when there is no guitar, reversed with warm tape softening.",
    },
    {
        "id": "guitar_chops",
        "label": "Guitar / Melody Chops",
        "group": "sampling",
        "default": True,
        "desc": "Cuts and resequences melodic phrases while staying locked to your chord changes.",
    },
    {
        "id": "beat_shifted_layers",
        "label": "Beat-Shifted Overdubs",
        "group": "sampling",
        "default": True,
        "desc": "Layers a wide stereo melodic overdub shifted back 1-2 beats for a new rhythmic groove.",
    },
    {
        "id": "vocal_chops",
        "label": "Vocal Hook Chops",
        "group": "sampling",
        "default": False,
        "desc": "Rhythmic vocal stabs and stereo echoes in breakdowns and transitions.",
    },
    {
        "id": "ratchet_buildups",
        "label": "Buildup Ratchets & Stops",
        "group": "fx",
        "default": True,
        "desc": "Accelerating 1/4 -> 1/8 -> 1/16 stutter builds into a clean pre-drop dead stop.",
    },
    {
        "id": "filter_sweeps",
        "label": "Filter Sweeps",
        "group": "fx",
        "default": True,
        "desc": "Smooth low-pass and high-pass sweeps through builds and drops.",
    },
    {
        "id": "sidechain_pump",
        "label": "Sidechain Pump",
        "group": "fx",
        "default": True,
        "desc": "Rhythmic kick-synced ducking on pads, swells, and bass layers.",
    },
    {
        "id": "tape_flutter",
        "label": "Tape Warmth & Flutter",
        "group": "fx",
        "default": False,
        "desc": "Subtle analog pitch drift and soft tape saturation on sampled layers.",
    },
    {
        "id": "strings_violin_loops",
        "label": "Violin / Strings Swells",
        "group": "swells",
        "default": True,
        "desc": "Longer 8-16 bar soaring violin & string layers that rise and fall with lush hall reverb.",
    },
    {
        "id": "longer_phrase_loops",
        "label": "Longer Phrase Loops (4-16 Bar)",
        "group": "sampling",
        "default": True,
        "desc": "Uses longer melodic guitar, violin, and vocal phrases so remixes evolve organically.",
    },
    {
        "id": "match_reverb_fx",
        "label": "Match Original Reverb & Levels",
        "group": "fx",
        "default": True,
        "desc": "Matches your original song's vocal presence and lush hall reverb space on added layers.",
    },
]

TECHNIQUE_IDS: frozenset[str] = frozenset(t["id"] for t in TECHNIQUE_CATALOG)


def _safe_int(raw: Any, default: int) -> int:
    """`raw` as a whole number; `default` for None, text, NaN or infinity."""
    if raw is None or isinstance(raw, bool):
        return int(default)
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return int(default)
    if not math.isfinite(val) or abs(val) > 1e9:
        return int(default)
    return int(val)


def _safe_float(raw: Any, default: float) -> float:
    """`raw` as a finite number; `default` for None, text, NaN or infinity."""
    if raw is None or isinstance(raw, bool):
        return float(default)
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return val if math.isfinite(val) else float(default)


def _safe_bpm(raw: Any, default: float = 120.0) -> float:
    """A tempo in 40-240 BPM: zero, NaN or infinity would divide by zero or make bars of no length."""
    val = _safe_float(raw, default)
    if val <= 0:
        val = default
    return max(40.0, min(240.0, val))


def _safe_file_stem(raw: Any, default: str) -> str:
    """Text made safe to use inside a file name on macOS and Windows.

    Stem ids and roles can come from a session or a request: path separators,
    "..", and characters Windows refuses (: * ? " < > |) are all replaced.
    """
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(raw or "")).strip("_-")[:48]
    return text or default


def _to_stereo_f64(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 0:
        return np.zeros((0, 2), dtype=np.float64)
    if arr.ndim == 1:
        out = np.stack([arr, arr], axis=1)
    elif arr.ndim > 2:
        out = arr.reshape(arr.shape[0], -1)[:, :2].copy()
        if out.shape[1] == 1:
            out = np.repeat(out, 2, axis=1)
    elif arr.shape[1] == 0:
        return np.zeros((arr.shape[0], 2), dtype=np.float64)
    elif arr.shape[1] == 1:
        out = np.repeat(arr, 2, axis=1)
    else:
        out = arr[:, :2].copy()
    # A float file can hold NaN or infinite samples; one of them would turn a
    # whole filtered or normalised stem silent. The sum is non-finite exactly
    # when such a sample is present, so clean audio pays for one pass only.
    if out.size and not math.isfinite(float(out.sum())):
        out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    return out


def fade_edges(x: np.ndarray, sr: int, fade_in_ms: float = 8.0, fade_out_ms: float = 12.0) -> np.ndarray:
    """Raised-cosine fade-in / fade-out to eliminate click discontinuities."""
    y = _to_stereo_f64(x)
    n = len(y)
    if n < 4:
        return y
    fi = min(n // 3, max(0, int(round(fade_in_ms * sr / 1000.0))))
    fo = min(n // 3, max(0, int(round(fade_out_ms * sr / 1000.0))))
    if fi > 1:
        y[:fi] *= (0.5 - 0.5 * np.cos(math.pi * np.linspace(0.0, 1.0, fi)))[:, None]
    if fo > 1:
        y[-fo:] *= (0.5 + 0.5 * np.cos(math.pi * np.linspace(0.0, 1.0, fo)))[:, None]
    return y


def _bandpass(x: np.ndarray, sr: int, hp_hz: float = 0.0, lp_hz: float = 0.0, order: int = 2) -> np.ndarray:
    from scipy.signal import butter, sosfiltfilt

    y = _to_stereo_f64(x)
    if len(y) < 32:
        return y
    nyq = 0.5 * sr
    if hp_hz > 15.0 and hp_hz < nyq * 0.92:
        sos = butter(order, hp_hz / nyq, btype="highpass", output="sos")
        y = sosfiltfilt(sos, y, axis=0)
    if lp_hz > 15.0 and lp_hz < nyq * 0.92:
        sos = butter(order, lp_hz / nyq, btype="lowpass", output="sos")
        y = sosfiltfilt(sos, y, axis=0)
    return y


def _active_p85_rms(y: np.ndarray, sr: int = DEFAULT_SR, frame_ms: float = 50.0, floor_db: float = -55.0) -> float:
    """Active non-silent 85th-percentile frame RMS so sparse stems aren't over-boosted."""
    if y.size == 0:
        return 0.0
    frame_n = max(64, int(round(frame_ms * 0.001 * max(8000, int(sr)))))
    n_frames = y.shape[0] // frame_n
    if n_frames >= 1:
        blocks = y[: n_frames * frame_n].reshape(n_frames, frame_n, y.shape[1])
        frame_rms = np.sqrt(np.mean(blocks * blocks, axis=(1, 2)))
        thresh = 10.0 ** (floor_db / 20.0)
        active = frame_rms[frame_rms > thresh]
        if active.size >= 3:
            return float(np.percentile(active, 85))
    return float(np.sqrt(np.mean(y * y)))


def _knee_ceiling(y: np.ndarray, ceiling: float, knee: float = 0.7) -> np.ndarray:
    """Leave samples below knee*ceiling untouched; softly saturate only above it (never past the ceiling)."""
    y = np.asarray(y, dtype=np.float64)
    k = float(ceiling) * float(knee)
    a = np.abs(y)
    over = a > k
    if not np.any(over):
        return y
    out = y.copy()
    room = float(ceiling) - k
    out[over] = np.sign(y[over]) * (k + room * np.tanh((a[over] - k) / room))
    return out


def _calibrate_rms(x: np.ndarray, target_db: float = -20.0, max_peak: float = 0.88, sr: int = DEFAULT_SR) -> np.ndarray:
    y = _to_stereo_f64(x)
    rms = _active_p85_rms(y, sr=sr)
    if rms < 1e-8:
        return y
    gain = (10.0 ** (target_db / 20.0)) / rms
    y = y * gain
    pk = float(np.max(np.abs(y)))
    if pk > max_peak:
        y = _knee_ceiling(y, max_peak)
    return y


def _stereo_pan(x: np.ndarray, pan: float) -> np.ndarray:
    y = _to_stereo_f64(x)
    m = 0.5 * (y[:, 0] + y[:, 1])
    ang = (max(-1.0, min(1.0, float(pan))) + 1.0) * 0.25 * math.pi
    return np.stack([m * math.cos(ang), m * math.sin(ang)], axis=1) * 1.15


def _stereo_delay(
    x: np.ndarray,
    sr: int,
    bpm: float,
    delay_beats_l: float = 0.75,
    delay_beats_r: float = 0.5,
    fb: float = 0.30,
    wet: float = 0.24,
) -> np.ndarray:
    y = _to_stereo_f64(x)
    n = len(y)
    beat_s = 60.0 / max(40.0, float(bpm))
    dl = max(1, int(round(delay_beats_l * beat_s * sr)))
    dr = max(1, int(round(delay_beats_r * beat_s * sr)))
    out = np.zeros_like(y)
    tap = _bandpass(y, sr, hp_hz=280.0, lp_hz=4500.0)
    for k in range(1, 5):
        g = wet * (fb ** (k - 1))
        sl = k * dl
        sr_ = k * dr
        if sl < n:
            out[sl:, 0] += tap[: n - sl, 0] * g
        if sr_ < n:
            out[sr_:, 1] += tap[: n - sr_, 1] * g
    return y + out


def apply_tape_flutter(x: np.ndarray, sr: int, depth_ms: float = 0.75, rate_hz: float = 0.45) -> np.ndarray:
    """Gentle stereo analog wow/flutter + soft tape saturation."""
    y = _to_stereo_f64(x)
    n = len(y)
    if n < 32 or depth_ms <= 0.0:
        return y
    t = np.arange(n, dtype=np.float64) / float(sr)
    idx = np.arange(n, dtype=np.float64)
    d = float(depth_ms) * float(sr) / 1000.0
    ol = d * np.sin(2.0 * math.pi * rate_hz * t)
    or_ = d * np.sin(2.0 * math.pi * (rate_hz * 1.17) * t + 1.85)
    out = np.empty_like(y)
    out[:, 0] = np.interp(np.clip(idx - ol, 0.0, n - 1.0), idx, y[:, 0])
    out[:, 1] = np.interp(np.clip(idx - or_, 0.0, n - 1.0), idx, y[:, 1])
    return np.tanh(out * 1.12) / 1.12


def _pump_envelope(n: int, sr: int, bpm: float, pattern: str = "boom-bap", depth: float = 0.42) -> np.ndarray:
    if pattern == "none" or depth <= 0.0:
        return np.ones(n, dtype=np.float64)
    beat_s = 60.0 / max(40.0, float(bpm))
    bar_s = 4.0 * beat_s
    if pattern == "four-on-floor":
        k_beats = [0.0, 1.0, 2.0, 3.0]
    elif pattern == "halftime":
        k_beats = [0.0, 2.5]
    else:
        k_beats = [0.0, 1.75, 2.5]
    env = np.ones(n, dtype=np.float64)
    duck_n = max(8, int(round(0.24 * beat_s * sr)))
    att_n = max(4, int(round(0.006 * sr)))
    rel_n = max(4, duck_n - att_n)
    shape = np.concatenate([
        np.linspace(0.0, 1.0, att_n, endpoint=False),
        np.exp(-np.linspace(0.0, 4.2, rel_n)),
    ])
    total_bars = int(math.ceil(n / max(1.0, bar_s * sr)))
    for b in range(total_bars):
        for kb in k_beats:
            s = int(round((b * bar_s + kb * beat_s) * sr))
            if s >= n:
                break
            m = min(len(shape), n - s)
            env[s : s + m] *= (1.0 - depth * shape[:m])
    return np.clip(env, 0.15, 1.0)


def create_reverse_swell(
    audio: np.ndarray,
    sr: int = DEFAULT_SR,
    bpm: float = 120.0,
    mode: str = "pad",
    chunk_beats: float = 4.0,
    pump_pattern: str = "boom-bap",
    pump_depth: float = 0.40,
    target_rms_db: float = -20.0,
) -> np.ndarray:
    """Turn a pad, synth, or guitar stem into beat-aligned reverse swells.

    Each `chunk_beats` slice is reversed in place (keeping chord changes locked to the
    original bar grid), shaped with a smooth blooming envelope and warm filtering, and
    optionally sidechain-pumped to sit cleanly in the pocket.
    """
    y = _to_stereo_f64(audio)
    n = len(y)
    if n < 64:
        return y

    beat_s = 60.0 / max(40.0, float(bpm))
    chunk_n = max(256, int(round(float(chunk_beats) * beat_s * sr)))
    is_guitar = str(mode).strip().lower() == "guitar"

    # Pre-filter so reversed swells stay dreamy and never muddy the sub or hiss the highs
    pre = _bandpass(
        y,
        sr,
        hp_hz=230.0 if is_guitar else 170.0,
        lp_hz=4800.0 if is_guitar else 5600.0,
    )

    out = np.zeros_like(pre)
    for start in range(0, n, chunk_n):
        end = min(n, start + chunk_n)
        m = end - start
        if m < 64:
            continue
        seg = pre[start:end][::-1].copy()
        # Blooming swell envelope: rise smoothly across 82% of chunk, quick clean release at end
        rise_n = max(16, int(round(m * 0.84)))
        rel_n = max(8, m - rise_n)
        t_rise = np.linspace(0.0, 1.0, rise_n, dtype=np.float64)
        rise_curve = (0.5 - 0.5 * np.cos(math.pi * t_rise)) ** (1.35 if is_guitar else 1.15)
        rel_curve = 0.5 + 0.5 * np.cos(math.pi * np.linspace(0.0, 1.0, rel_n, dtype=np.float64))
        env = np.concatenate([rise_curve, rel_curve])[:m]
        seg *= env[:, None]
        seg = fade_edges(seg, sr, fade_in_ms=14.0, fade_out_ms=18.0)
        out[start:end] = seg

    out = _stereo_delay(
        out,
        sr=sr,
        bpm=bpm,
        delay_beats_l=0.75,
        delay_beats_r=0.5,
        fb=0.34 if is_guitar else 0.42,
        wet=0.28 if is_guitar else 0.35,
    )
    out = apply_tape_flutter(out, sr, depth_ms=0.85 if is_guitar else 0.65, rate_hz=0.42)
    pump = _pump_envelope(n, sr, bpm, pattern=pump_pattern, depth=pump_depth)
    out *= pump[:, None]
    out = fade_edges(out, sr, fade_in_ms=12.0, fade_out_ms=22.0)
    return _calibrate_rms(out, target_db=target_rms_db, sr=sr)


def chop_melodic_stem(
    audio: np.ndarray,
    sr: int = DEFAULT_SR,
    bpm: float = 120.0,
    bars: int = 16,
    variation: float = 0.65,
    dusty: bool = False,
    reverse_turnarounds: bool = True,
    seed: int = 101,
    target_rms_db: float = -16.5,
) -> np.ndarray:
    """Slice and resequence a guitar or melodic stem into chord-safe rhythmic phrases."""
    y = _to_stereo_f64(audio)
    beat_s = 60.0 / max(40.0, float(bpm))
    bar_s = 4.0 * beat_s
    bar_n = max(256, int(round(bar_s * sr)))
    total_n = max(bar_n, int(round(bars * bar_s * sr)))
    if len(y) == 0:
        # Nothing to chop: silence of the right length, not a shape error.
        return np.zeros((total_n, 2), dtype=np.float64)

    # Tile/pad source to cover `total_n` cleanly
    if len(y) < total_n:
        reps = int(math.ceil(total_n / max(1, len(y))))
        src = np.tile(y, (reps, 1))[:total_n]
    else:
        src = y[:total_n].copy()

    var = max(0.0, min(1.0, float(variation)))
    rng = np.random.default_rng(int(seed))
    out = np.zeros((total_n, 2), dtype=np.float64)

    # 3 distinct chop pattern banks scaled by variation level (each stays inside its 4-bar chord span)
    patterns_simple = [
        [(0, 4, False, 1.0), (4, 4, False, 1.0), (8, 4, False, 1.0), (12, 2, False, 1.0), (14, 2, reverse_turnarounds, 0.92)],
    ]
    patterns_mid = [
        [(0, 2, False, 1.0), (2, 2, False, 0.95), (4, 2, False, 1.0), (6, 2, reverse_turnarounds, 0.90),
         (8, 2, False, 1.0), (10, 2, False, 0.95), (12, 2, False, 1.0), (14, 2, reverse_turnarounds, 0.94)],
        [(0, 3, False, 1.0), (2, 1, reverse_turnarounds, 0.85), (4, 4, False, 1.0),
         (8, 2, False, 1.0), (8, 2, False, 0.92), (12, 4, False, 1.0)],
    ]
    patterns_wild = [
        [(0, 1.5, False, 1.0), (0, 0.5, False, 0.86), (2, 2, reverse_turnarounds, 0.88),
         (4, 2, False, 1.0), (6, 1, False, 0.94), (7, 1, reverse_turnarounds, 0.90),
         (8, 2, False, 1.0), (10, 2, False, 0.96), (12, 1, False, 1.0), (12, 1, False, 0.95), (14, 2, reverse_turnarounds, 0.94)],
        [(0, 4, False, 1.04), (4, 2, False, 1.0), (5, 2, False, 0.92),
         (8, 3, False, 1.0), (11, 1, reverse_turnarounds, 0.90),
         (12, 1, False, 1.0), (12, 1, False, 1.03), (12, 1, False, 1.06), (12, 1, False, 1.08)],
    ]

    if var < 0.35:
        pool = patterns_simple
    elif var < 0.70:
        pool = patterns_simple + patterns_mid
    else:
        pool = patterns_mid + patterns_wild

    for bar_idx in range(0, bars, 4):
        span_bars = min(4, bars - bar_idx)
        s0 = int(round(bar_idx * bar_s * sr))
        s1 = min(total_n, s0 + int(round(span_bars * bar_s * sr)))
        chunk = src[s0:s1]
        pat = pool[int(rng.integers(0, len(pool)))] if (var >= 0.25 or bar_idx == 0) else pool[0]
        dst_chunk = np.zeros_like(chunk)
        cursor_beats = 0.0
        max_beats = span_bars * 4.0
        for src_b, dur_b, rev, g in pat:
            if cursor_beats >= max_beats:
                break
            dur_clamped = min(float(dur_b), max_beats - cursor_beats)
            i_src = int(round(float(src_b) * beat_s * sr))
            i_len = int(round(dur_clamped * beat_s * sr))
            i_dst = int(round(cursor_beats * beat_s * sr))
            if i_src >= len(chunk):
                i_src = i_src % max(1, len(chunk))
            m = min(i_len, len(chunk) - i_src, len(dst_chunk) - i_dst)
            if m > 64:
                seg = chunk[i_src : i_src + m].copy()
                if rev:
                    seg = seg[::-1].copy()
                seg = fade_edges(seg, sr, 10.0, 14.0) * float(g)
                dst_chunk[i_dst : i_dst + m] += seg
            cursor_beats += dur_clamped
        out[s0:s1] = dst_chunk

    if dusty:
        out = _bandpass(out, sr, hp_hz=250.0, lp_hz=2800.0)
        out = np.tanh(out * 1.40) / 1.40
    else:
        out = _bandpass(out, sr, hp_hz=120.0, lp_hz=8800.0)
        out = np.tanh(out * 1.12) / 1.12

    out = _stereo_delay(out, sr, bpm, delay_beats_l=0.75, delay_beats_r=0.5, fb=0.26, wet=0.18)
    out = fade_edges(out, sr, 10.0, 16.0)
    return _calibrate_rms(out, target_db=target_rms_db, sr=sr)


def make_beat_shifted_stereo_layer(
    audio: np.ndarray,
    sr: int = DEFAULT_SR,
    bpm: float = 120.0,
    shift_beats_l: float = 1.0,
    shift_beats_r: float = 2.0,
    target_rms_db: float = -19.2,
) -> np.ndarray:
    """Create a wide beat-shifted stereo overdub layer (-1 beat L, -2 beats R) wrapped per 4-bar phrase."""
    y = _to_stereo_f64(audio)
    clean = _bandpass(y, sr, hp_hz=240.0, lp_hz=6200.0)
    n = len(clean)
    beat_s = 60.0 / max(40.0, float(bpm))
    bar4_n = max(256, int(round(16.0 * beat_s * sr)))
    sl = int(round(float(shift_beats_l) * beat_s * sr))
    sr_ = int(round(float(shift_beats_r) * beat_s * sr))

    out = np.zeros_like(clean)
    for start in range(0, n, bar4_n):
        end = min(n, start + bar4_n)
        seg = clean[start:end]
        if len(seg) < 64:
            continue
        l_src = fade_edges(np.roll(seg, sl % len(seg), axis=0), sr, 12.0, 14.0)
        r_src = fade_edges(np.roll(seg, sr_ % len(seg), axis=0), sr, 12.0, 14.0)
        l_mono = 0.5 * (l_src[:, 0] + l_src[:, 1])
        r_mono = 0.5 * (r_src[:, 0] + r_src[:, 1])
        out[start:end] = np.stack([l_mono * 0.92 + r_mono * 0.18, r_mono * 0.92 + l_mono * 0.18], axis=1)

    out = apply_tape_flutter(out, sr, depth_ms=0.70, rate_hz=0.38)
    out = fade_edges(out, sr, 12.0, 16.0)
    return _calibrate_rms(out, target_db=target_rms_db, sr=sr)


def make_vocal_chops(
    audio: np.ndarray,
    sr: int = DEFAULT_SR,
    bpm: float = 120.0,
    bars: int = 16,
    sections: list[dict[str, Any]] | None = None,
    variation: float = 0.65,
    ratchet_buildups: bool = True,
    target_rms_db: float = -18.2,
) -> np.ndarray:
    """Create rhythmic vocal sample chops for breakdowns/pockets and buildup ratchets."""
    y = _to_stereo_f64(audio)
    beat_s = 60.0 / max(40.0, float(bpm))
    bar_s = 4.0 * beat_s
    beat_n = max(128, int(round(beat_s * sr)))
    total_n = max(beat_n * 4, int(round(bars * bar_s * sr)))

    src = _bandpass(y, sr, hp_hz=280.0, lp_hz=6800.0)
    # Locate the loudest 1-beat vocal transient window as our core chop hook
    win = min(len(src), max(beat_n, int(round(1.5 * beat_n))))
    best_pos = 0
    if len(src) > win:
        step = max(beat_n // 2, 1)
        best_e = -1.0
        for pos in range(0, len(src) - win, step):
            e = float(np.mean(src[pos : pos + win] ** 2))
            if e > best_e:
                best_e = e
                best_pos = pos
    hit_a = fade_edges(src[best_pos : best_pos + min(int(round(1.25 * beat_n)), len(src) - best_pos)], sr, 8.0, 24.0)
    hit_b_pos = min(max(0, len(src) - beat_n), best_pos + 2 * beat_n)
    hit_b = fade_edges(src[hit_b_pos : hit_b_pos + min(beat_n, len(src) - hit_b_pos)], sr, 8.0, 24.0)

    out = np.zeros((total_n, 2), dtype=np.float64)

    def _place(abs_beat: float, seg: np.ndarray, max_beats: float, pan: float, gain: float) -> None:
        s = int(round(abs_beat * beat_s * sr))
        m = min(len(seg), int(round(max_beats * beat_s * sr)), total_n - s)
        if s >= 0 and m > 64:
            piece = fade_edges(seg[:m], sr, 6.0, 14.0)
            out[s : s + m] += _stereo_pan(piece, pan) * float(gain)

    sec_list = sections if isinstance(sections, list) and sections else [
        {"role": "intro", "start_bar": 1, "end_bar": max(4, bars // 4)},
        {"role": "buildup", "start_bar": max(5, bars // 2 - 3), "end_bar": max(8, bars // 2)},
    ]
    for sec in sec_list:
        if not isinstance(sec, dict):
            continue
        role = str(sec.get("role") or sec.get("name") or "").lower()
        sb, eb = section_bars(sec)
        sb, eb = sb + 1, min(bars, eb)            # from 1, the last bar included
        base_beat = (sb - 1) * 4.0
        span_bars = eb - sb + 1
        if "build" in role and ratchet_buildups and span_bars >= 2:
            # Accelerating ratchet over the last up to 4 bars of buildup, leaving last 2 beats dead stop
            r_bars = min(4, span_bars)
            r_start = (eb - r_bars) * 4.0
            if r_bars >= 4:
                for b in (0.0, 2.0):
                    _place(r_start + b, hit_a, 1.0, -0.25 if b == 0 else 0.25, 0.78)
                for b in (4.0, 5.0, 6.0, 7.0):
                    _place(r_start + b, hit_a, 0.72, -0.35 if int(b) % 2 == 0 else 0.35, 0.86)
                for i in range(8):
                    _place(r_start + 8.0 + i * 0.5, hit_a, 0.42, -0.45 if i % 2 == 0 else 0.45, 0.92 + i * 0.025)
                for i in range(8):
                    _place(r_start + 12.0 + i * 0.25, hit_a, 0.22, -0.5 if i % 2 == 0 else 0.5, 1.0 + i * 0.035)
            else:
                for i in range(r_bars * 4 - 2):
                    _place(r_start + i * 0.5, hit_a, 0.40, -0.4 if i % 2 == 0 else 0.4, 0.85 + i * 0.03)
        elif any(k in role for k in ("break", "intro", "outro", "verse", "interlude")):
            for local_bar in range(0, span_bars, 4):
                b0 = base_beat + local_bar * 4.0
                _place(b0 + 0.0, hit_a, 1.2, -0.32, 0.95)
                if variation >= 0.35:
                    _place(b0 + 2.5, hit_a, 0.72, 0.35, 0.72)
                    _place(b0 + 4.0, hit_b, 1.0, 0.25, 0.90)
                if variation >= 0.65:
                    _place(b0 + 11.0, hit_a, 0.48, 0.45, 0.78)
                    _place(b0 + 11.5, hit_a, 0.48, -0.45, 0.85)
                    _place(b0 + 12.0, hit_a, 1.2, 0.0, 1.0)

    out = _stereo_delay(out, sr, bpm, delay_beats_l=0.75, delay_beats_r=0.5, fb=0.36, wet=0.32)
    out = fade_edges(out, sr, 10.0, 18.0)
    return _calibrate_rms(out, target_db=target_rms_db, sr=sr)


def apply_hall_reverb(
    x: np.ndarray,
    sr: int,
    rt60_s: float = 2.8,
    wet: float = 0.48,
    dry: float = 0.80,
    predelay_ms: float = 26.0,
    seed: int = 106,
) -> np.ndarray:
    """Lush stereo hall reverb matching warm studio vocal & string tails (zero brittle highs)."""
    from scipy.signal import fftconvolve

    x64 = _to_stereo_f64(x)
    n = len(x64)
    if n < 32:
        return x64
    rt = max(0.35, min(6.0, float(rt60_s)))
    ir_len = min(int(round(min(rt * 1.15, 4.2) * sr)), max(sr // 2, n))
    rng = np.random.default_rng(seed)
    t = np.arange(ir_len, dtype=np.float64) / float(sr)
    decay = np.exp(-6.907755 * t / rt)
    ir = rng.standard_normal((ir_len, 2)) * decay[:, None]
    # Soft predelay & early reflections
    pd = min(ir_len // 4, max(0, int(round((predelay_ms / 1000.0) * sr))))
    if pd > 0:
        ir = np.vstack([np.zeros((pd, 2), dtype=np.float64), ir[:-pd]])
    # Warm hall EQ: remove mud below 140 Hz and harsh sibilance above 5.8 kHz
    ir = _bandpass(ir, sr, hp_hz=140.0, lp_hz=5800.0)
    ir_rms = float(np.sqrt(np.mean(ir * ir)) + 1e-12)
    ir = ir / (ir_rms * math.sqrt(max(1.0, ir_len / float(sr) * 18.0)))

    wet_l = fftconvolve(x64[:, 0], ir[:, 0], mode="full")[:n]
    wet_r = fftconvolve(x64[:, 1], ir[:, 1], mode="full")[:n]
    wet_sig = np.stack([wet_l, wet_r], axis=1)
    # Match wet RMS BEFORE post-reverb HPF so <240 Hz mud stays genuinely attenuated (never boosted back up)
    src_rms = float(np.sqrt(np.mean(x64 * x64)) + 1e-12)
    w_rms = float(np.sqrt(np.mean(wet_sig * wet_sig)) + 1e-12)
    if w_rms > 1e-9 and src_rms > 1e-9:
        wet_sig *= min(2.2, (src_rms / w_rms) * 0.72)
    # Post-reverb HPF (240 Hz) & warm LPF (5.8 kHz): convolution re-generates low-mid mud if unfiltered
    wet_sig = _bandpass(wet_sig, sr, hp_hz=240.0, lp_hz=5800.0)

    out = dry * x64 + wet * wet_sig
    return fade_edges(out, sr, 8.0, 20.0)


def make_violin_swell_layers(
    src: np.ndarray,
    sr: int,
    bpm: float,
    bars: int,
    loop_bars: int = 8,
    target_rms_db: float = -19.2,
    speed_mode: str = "medium",
) -> np.ndarray:
    """Longer 4-16 bar rising/falling violin & strings arcs bathed in lush stereo hall reverb."""
    src64 = _to_stereo_f64(src)
    bar_s = 4.0 * 60.0 / max(40.0, float(bpm))
    total_n = max(1, int(round(bars * bar_s * sr)))
    if len(src64) < sr // 2:
        return np.zeros((total_n, 2), dtype=np.float64)

    eff_loop_bars = max(4, min(16, int(loop_bars or 8)))
    if speed_mode == "fast":
        eff_loop_bars = min(eff_loop_bars, 4)
    phrase_n = max(sr, int(round(eff_loop_bars * bar_s * sr)))
    phrase_n = min(phrase_n, len(src64))

    # Rank candidate phrases across the source so we use the richest sustained violin moments
    step_n = max(sr, int(round(2 * bar_s * sr)))
    candidates: list[tuple[float, np.ndarray]] = []
    for s0 in range(0, max(1, len(src64) - phrase_n + 1), step_n):
        seg = src64[s0 : s0 + phrase_n]
        rms = float(np.sqrt(np.mean(seg * seg)))
        candidates.append((rms, seg))
    candidates.sort(key=lambda it: it[0], reverse=True)
    top_phrases = [c[1] for c in candidates[: max(1, min(4, len(candidates)))]]
    if not top_phrases:
        top_phrases = [src64[:phrase_n]]

    out = np.zeros((total_n, 2), dtype=np.float64)
    n_slots = max(1, int(math.ceil(total_n / float(phrase_n))))
    for idx in range(n_slots):
        s0 = idx * phrase_n
        s1 = min(total_n, s0 + phrase_n)
        seg_n = s1 - s0
        if seg_n < 64:
            continue
        chosen = top_phrases[idx % len(top_phrases)][:seg_n].copy()
        # Smooth rising & falling swell arc so violins breathe organically in & out of the mix
        ph = np.linspace(0.0, 1.0, seg_n, dtype=np.float64)
        swell = 0.16 + 0.84 * (np.sin(math.pi * ph) ** 1.35)
        chosen *= swell[:, None]
        chosen = fade_edges(chosen, sr, 24.0, 36.0)
        out[s0:s1] += chosen

    # Warm silky strings tone (never shrill above 5.2 kHz)
    out = _bandpass(out, sr, hp_hz=180.0, lp_hz=5200.0)
    rt60 = 1.9 if speed_mode == "fast" else (2.8 if speed_mode == "slow" else 2.4)
    out = apply_hall_reverb(out, sr=sr, rt60_s=rt60, wet=0.34, dry=0.88, predelay_ms=26.0, seed=212)

    # In medium/slow modes, weave a subtle wide beat-shifted shimmer layer for cinematic motion
    if speed_mode != "fast":
        shimmer = make_beat_shifted_stereo_layer(
            out, sr=sr, bpm=bpm, shift_beats_l=1.5, shift_beats_r=3.0, target_rms_db=target_rms_db - 6.5
        )
        out = out + shimmer * 0.28

    out = fade_edges(out, sr, 20.0, 40.0)
    return _calibrate_rms(out, target_db=target_rms_db, sr=sr)


_NOTE_NAMES_SHARP = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def _midi_note_label(note: int) -> str:
    octave = (note // 12) - 1
    return f"{_NOTE_NAMES_SHARP[note % 12]}{octave}"


def apply_gentle_vocal_rider(
    audio: np.ndarray,
    sr: int,
    max_boost_db: float = 2.5,
    max_cut_db: float = 2.5,
    window_ms: float = 180.0,
) -> np.ndarray:
    """Apply a transparent, gentle vocal rider (±2.5 dB) to even out vocal dynamics for compressors
    without altering the artist's original lead-vs-harmony balance."""
    x = _to_stereo_f64(audio)
    n = len(x)
    if n < 32 or sr <= 0:
        return x
    mono_sq = np.mean(x * x, axis=1)
    win = max(16, int(round(window_ms * 0.001 * sr)))
    kernel = np.ones(win, dtype=np.float64) / float(win)
    env = np.sqrt(np.maximum(1e-12, np.convolve(mono_sq, kernel, mode="same")))
    active = env > 10.0 ** (-45.0 / 20.0)
    if not np.any(active):
        return x
    target_rms = float(np.median(env[active]))
    if target_rms <= 1e-8:
        return x
    ratio = np.where(active, target_rms / np.maximum(env, 1e-8), 1.0)
    max_boost = 10.0 ** (abs(float(max_boost_db)) / 20.0)
    max_cut = 10.0 ** (-abs(float(max_cut_db)) / 20.0)
    gain = np.clip(ratio, max_cut, max_boost)
    # Smooth gain curve (~250 ms) so zero pumping or syllable edge artifacts occur
    smooth_n = max(32, int(round(0.25 * sr)))
    sk = np.ones(smooth_n, dtype=np.float64) / float(smooth_n)
    gain = np.convolve(gain, sk, mode="same")
    return x * gain[:, None]


def ensure_consistent_vocal_group_level(
    vocal_group: np.ndarray,
    sr: int,
    *,
    backing_mix: np.ndarray | None = None,
    target_rms_db: float = -18.5,
    lead_over_backing_db: float = 1.5,
    section_bars: int = 8,
    bpm: float = 120.0,
    max_section_boost_db: float = 4.5,
    max_section_cut_db: float = 2.5,
) -> np.ndarray:
    """Keep the grouped vocal bus (Lead + All Harmonies together) consistently audible across
    every song, every remix version, and every quiet/loud section without altering the artist's
    internal lead-vs-harmony balance."""
    x = _to_stereo_f64(vocal_group)
    n = len(x)
    if n < 64 or sr <= 0:
        return x

    # 1) Determine global vocal-group target RMS (either relative to backing mix or target_rms_db)
    mono_sq = np.mean(x * x, axis=1)
    win = max(32, int(round(0.15 * sr)))
    env = np.sqrt(np.maximum(1e-12, np.convolve(mono_sq, np.ones(win) / float(win), mode="same")))
    active = env > 10.0 ** (-44.0 / 20.0)
    if not np.any(active):
        return x

    global_target_lin = 10.0 ** (float(target_rms_db) / 20.0)
    if backing_mix is not None and len(backing_mix) > 64:
        b = _to_stereo_f64(backing_mix)[:n]
        b_rms = float(np.sqrt(np.mean(b[active[: len(b)]] ** 2))) if np.any(active[: len(b)]) else 0.0
        if b_rms > 1e-6:
            rel_target = b_rms * (10.0 ** (float(lead_over_backing_db) / 20.0))
            global_target_lin = max(global_target_lin * 0.7, min(global_target_lin * 1.8, rel_target))

    # 2) Section-by-section smooth gain curve so quiet verses/breakdowns never get buried
    sec_n = max(sr, int(round(max(2, int(section_bars)) * (4.0 * 60.0 / max(40.0, float(bpm))) * sr)))
    sec_gain = np.ones(n, dtype=np.float64)
    min_g = 10.0 ** (-abs(float(max_section_cut_db)) / 20.0)
    max_g = 10.0 ** (abs(float(max_section_boost_db)) / 20.0)
    for s0 in range(0, n, sec_n):
        s1 = min(n, s0 + sec_n)
        sec_act = active[s0:s1]
        if not np.any(sec_act):
            continue
        sec_rms = float(np.median(env[s0:s1][sec_act]))
        if sec_rms > 1e-7:
            g = float(np.clip(global_target_lin / sec_rms, min_g, max_g))
            sec_gain[s0:s1] = g

    # Smooth transitions across section boundaries (~1.0s) so changes are 100% transparent
    sm_n = min(n // 2, max(64, int(round(1.0 * sr))))
    if sm_n > 1:
        sec_gain = np.convolve(sec_gain, np.ones(sm_n) / float(sm_n), mode="same")
    leveled = x * sec_gain[:, None]
    # 3) Apply gentle phrase-level vocal rider (±2.0 dB) for even compressor feeding
    return apply_gentle_vocal_rider(leveled, sr, max_boost_db=2.0, max_cut_db=2.0)


def _varispeed_resample(seg: np.ndarray, semitones: float) -> np.ndarray:
    """True tape-style varispeed pitch shift (changes playback speed smoothly without granular artifacts)."""
    if abs(semitones) < 1e-3 or len(seg) < 16:
        return seg.copy()
    ratio = 2.0 ** (float(semitones) / 12.0)
    n_in = len(seg)
    n_out = max(16, int(round(n_in / ratio)))
    idx = np.linspace(0.0, n_in - 1, n_out, dtype=np.float64)
    out = np.zeros((n_out, seg.shape[1]), dtype=np.float64)
    for ch in range(seg.shape[1]):
        out[:, ch] = np.interp(idx, np.arange(n_in, dtype=np.float64), seg[:, ch])
    return out


def _apply_pad_flavor(seg: np.ndarray, sr: int, flavor: str, beat_s: float) -> np.ndarray:
    """Transform a raw micro-sample hit into a Push 3 varispeed / glitch / reverse / warm pad hit."""
    s = seg.copy()
    if flavor == "clean":
        pass
    elif flavor == "varispeed_m5":
        s = _varispeed_resample(s, -5.0)
    elif flavor == "varispeed_m12":
        s = _varispeed_resample(s, -12.0)
    elif flavor == "reverse_swell":
        s = s[::-1].copy()
        n = len(s)
        env = np.sin(np.linspace(0.0, np.pi * 0.5, n, dtype=np.float64)) ** 1.4
        s *= env[:, None]
    elif flavor == "glitch_stutter":
        sub_n = max(64, int(round(0.125 * beat_s * sr)))
        chunk = fade_edges(s[: min(len(s), sub_n)].copy(), sr, 2.0, 4.0)
        reps = [chunk * (0.95 ** i) for i in range(4)]
        s = np.concatenate(reps, axis=0)
    elif flavor == "perc_micro":
        hit_n = max(64, min(len(s), int(round(0.22 * sr))))
        s = s[:hit_n].copy()
        t = np.arange(len(s), dtype=np.float64) / max(1, sr)
        env = np.minimum(1.0, t / 0.003) * np.exp(-t / 0.065)
        s *= env[:, None]
    elif flavor == "warm_tape":
        s = np.tanh(s * 1.45) / np.tanh(1.45)
        # Gentle 1-pole LPF warmth
        alpha = min(0.95, 2.0 * math.pi * 3600.0 / max(8000.0, float(sr)))
        for ch in range(s.shape[1]):
            y = np.empty_like(s[:, ch])
            prev = 0.0
            for i in range(len(y)):
                prev = prev + alpha * (s[i, ch] - prev)
                y[i] = prev
            s[:, ch] = y
    elif flavor == "varispeed_p5":
        s = _varispeed_resample(s, 5.0)
    # Trim to reasonable pad length (<= 2.2s) and apply click-free fades
    max_n = int(round(min(2.2, max(0.35, 3.0 * beat_s)) * sr))
    if len(s) > max_n:
        s = s[:max_n]
    s = fade_edges(s, sr, 3.0, 14.0)
    pk = float(np.max(np.abs(s)))
    if pk > 1e-6:
        s = s * min(0.90 / pk, 2.2)
    return s


def build_microsample_midi_sequence(
    pads: list[dict[str, Any]],
    bpm: float,
    bars: int,
    sections: list[dict[str, Any]] | None = None,
    variation: float = 0.65,
    sparse: bool = True,
) -> list[dict[str, Any]]:
    """Generate an ever-changing, groove-locked editable MIDI sequence triggering the 64-pad Push 3
    varispeed/glitch/micro-sample instrument (Notes 36..99)."""
    if not pads or bars <= 0:
        return []
    notes_pool = [int(p.get("midi_note", 36 + i)) for i, p in enumerate(pads[:64])]
    perc_pool = [int(p.get("midi_note", 36)) for p in pads if p.get("flavor") in ("perc_micro", "glitch_stutter", "clean")] or notes_pool
    melodic_pool = [int(p.get("midi_note", 36)) for p in pads if p.get("flavor") in ("varispeed_m5", "varispeed_m12", "warm_tape", "reverse_swell", "varispeed_p5")] or notes_pool

    midi_notes: list[dict[str, Any]] = []
    # 4-bar evolving drum-machine pocket patterns (16th-note grid, beats 0..3.75)
    pocket_steps = [
        [0.50, 1.75, 2.50, 3.50],
        [0.75, 1.50, 2.75, 3.25],
        [0.50, 1.25, 2.50, 3.75],
        [0.25, 1.50, 2.25, 3.00, 3.50, 3.75],  # turnaround fill bar
    ]
    for bar in range(bars):
        # Respect gradual staged intro/outro (leave first 4 bars sparse, last 4 bars fading out)
        if bar < 2 or bar >= bars - 2:
            continue
        is_turnaround = (bar % 4 == 3)
        if sparse and not is_turnaround and (bar % 2 == 0) and variation < 0.75:
            continue
        bar_beat = float(bar * 4)
        steps = pocket_steps[bar % 4]
        if sparse and not is_turnaround:
            steps = steps[:2]
        for si, st_off in enumerate(steps):
            pool = melodic_pool if (si == 0 and is_turnaround) else perc_pool
            idx = (bar * 5 + si * 3) % len(pool)
            pitch = pool[idx]
            vel = int(max(44, min(110, 68 + ((bar * 11 + si * 17) % 28) + (12 if is_turnaround else 0))))
            dur = 0.75 if (pool is melodic_pool) else 0.35
            midi_notes.append({
                "pitch": pitch,
                "start_beat": round(bar_beat + st_off, 4),
                "length_beats": dur,
                "velocity": vel,
                "channel": 0,
            })
    return midi_notes


def _top_pad_windows_exact(y64: np.ndarray, win_n: int, hop_n: int) -> list[tuple[float, int]]:
    """The eight loudest windows (rms, start) of a stem, loudest first, windows under 2e-4 left out: every window
    scored in float64. The reference for `_top_pad_windows`."""
    scored: list[tuple[float, int]] = []
    for s0 in range(0, max(1, len(y64) - win_n + 1), hop_n):
        seg = y64[s0 : s0 + win_n]
        rms = float(np.sqrt(np.mean(seg * seg)))
        if rms > 2e-4:
            scored.append((rms, s0))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:8]


_PAD_SCREEN_TOL = 1e-3          # float32 window rms is good to ~1e-6 (pairwise sums of squares); this is the margin


def _top_pad_windows(y64: np.ndarray, win_n: int, hop_n: int, y32: np.ndarray | None = None) -> list[tuple[float, int]]:
    """`_top_pad_windows_exact`, same list to the last bit, scoring in float32 first. Every window is screened in
    float32 (half the memory traffic, no temporaries); only the windows that could still be one of the eight, or
    sit on the 2e-4 bar, are scored again in float64, and the original sort picks among those. A window left out
    is left out only when its float32 rms plus the margin is under the eighth best window's minus the margin, so
    near-ties and the bar are always settled in float64."""
    starts = list(range(0, max(1, len(y64) - win_n + 1), hop_n))
    if len(starts) <= 8 or len(y64) == 0:
        return _top_pad_windows_exact(y64, win_n, hop_n)
    src = y32 if y32 is not None else y64.astype(np.float32)
    src = src[:, :2]
    buf = np.empty((win_n, 2), dtype=np.float32)
    approx = np.empty(len(starts))
    with np.errstate(all="ignore"):
        for k, s0 in enumerate(starts):
            seg = src[s0 : s0 + win_n]
            b = buf[: len(seg)]
            np.multiply(seg, seg, out=b)
            approx[k] = float(np.sqrt(b.sum(dtype=np.float32) / np.float32(b.size)))
    if not np.isfinite(approx).all() or len(src) != len(y64):
        return _top_pad_windows_exact(y64, win_n, hop_n)
    lo, hi = approx * (1.0 - _PAD_SCREEN_TOL), approx * (1.0 + _PAD_SCREEN_TOL)
    sure = lo > 2e-4
    floor = float(np.sort(lo[sure])[-8]) if int(sure.sum()) >= 8 else 0.0
    keep = np.flatnonzero((hi > 2e-4) & (hi >= floor))
    scored: list[tuple[float, int]] = []
    for k in keep:
        s0 = starts[int(k)]
        seg = y64[s0 : s0 + win_n]
        rms = float(np.sqrt(np.mean(seg * seg)))
        if rms > 2e-4:
            scored.append((rms, s0))
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[:8]


def _played_beat(played: list[float] | None, k: int) -> float:
    """where the counted beat `k` sounds, in beats of the remix's tempo (past the last known beat: counted on from it)"""
    if not played:
        return float(k)
    i = min(int(k), len(played) - 1)
    return float(played[i]) + (int(k) - i)


CHOP_ROLES = ("guitar_chops", "vocal_chops")
_CHOP_EDGE_S = 0.002            # two pieces that touch cross over this long, so a chop cut in two sounds like one


def chop_kit(
    stems: list[dict[str, Any]],
    bpm: float,
    out_dir: str | Path,
    max_pads: int = 64,
    version_prefix: str = "R1",
    played: list[float] | None = None,
    breaks: list[int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The remix's own chops as an instrument: (pads, notes). Every pad is a piece of a rendered chop stem, and the notes
    play the pieces where the stem has them, so the kit sounds like the stems it stands for, and each hit can be moved,
    left out or played by hand. At most five pads in eight go to the chops; the rest stay for the versions beside them.
    `played`: where the players put each counted beat (in beats of `bpm`); the pieces are cut on those beats. A note's
    `start_beat` is where it sounds, in beats of `bpm` from the start of the remix, not a counted beat. `breaks`: counted
    beats no piece runs across (where the sections start)."""
    import soundfile as sf

    beat_s = 60.0 / _safe_bpm(bpm)
    room = max(1, min(64, int(max_pads or 64)) * 5 // 8)
    chops: list[tuple[dict[str, Any], np.ndarray, int, list[int], np.ndarray]] = []
    for st in stems:
        if str(st.get("role") or "").lower() not in CHOP_ROLES or st.get("muted_by_default"):
            continue
        try:
            y, rate = sf.read(str(st.get("path") or ""), dtype="float32", always_2d=True)
        except (OSError, RuntimeError):
            continue
        if not y.size or not np.isfinite(y).all():
            continue
        n_beats = int(math.ceil(len(y) / (beat_s * rate) - 1e-6))
        cut = [min(len(y), max(0, int(round(_played_beat(played, k) * beat_s * rate)))) for k in range(n_beats + 1)]
        heard = np.array([cut[k + 1] > cut[k] and float(np.max(np.abs(y[cut[k]:cut[k + 1]]))) > 1e-3 for k in range(n_beats)], dtype=bool)
        if heard.any():
            chops.append((st, y, int(rate), cut, heard))
    if not chops:
        return [], []

    def joined(heard: np.ndarray, a: int) -> bool:
        """a sound runs over the beat `a`; when it doesn't, a piece that starts there keeps its attack as it is"""
        return a > 0 and bool(heard[a - 1])

    def pieces(span: int) -> list[tuple[int, int, int, int | None]]:
        """(stem, first beat, end beat, the earlier piece it repeats) with `span` beats to a pad"""
        out: list[tuple[int, int, int, int | None]] = []
        for i, (_st, y, _rate, cut, heard) in enumerate(chops):
            ends = sorted({0, len(heard)} | {int(b) for b in breaks or () if 0 < int(b) < len(heard)})
            for b0, b1 in ((k, min(k + span, hi)) for lo, hi in zip(ends, ends[1:]) for k in range(lo, hi, span)):
                on = np.flatnonzero(heard[b0:b1])
                if not len(on):
                    continue
                a, b = b0 + int(on[0]), b0 + int(on[-1]) + 1
                seg = y[cut[a] : cut[b]]
                same = None
                for j, (i2, a2, b2, first) in enumerate(out):
                    if i2 != i or first is not None or joined(heard, a) != joined(heard, a2):
                        continue
                    other = y[cut[a2] : cut[b2]]
                    n = min(len(seg), len(other))
                    if abs(len(seg) - len(other)) > 2 or abs(float(np.max(np.abs(seg))) - float(np.max(np.abs(other)))) > 0.02:
                        continue
                    if float(np.sqrt(np.mean((seg[:n] - other[:n]) ** 2))) < 0.02 * float(np.sqrt(np.mean(seg[:n] ** 2)) + 1e-9):
                        same = j
                        break
                out.append((i, a, b, same))
        return out

    span = 2
    cut_up = pieces(span)
    longest = max(len(c[4]) for c in chops)
    while sum(1 for x in cut_up if x[3] is None) > room:
        if span >= longest:                             # so many sections that they can't all have a pad: no kit, the chops stay audio
            return [], []
        span *= 2
        cut_up = pieces(span)

    pads_dir = Path(out_dir) / "pads"
    pads_dir.mkdir(parents=True, exist_ok=True)
    pads: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    pad_of: dict[int, dict[str, Any]] = {}
    for j, (i, a, b, same) in enumerate(cut_up):
        st, y, rate, cut, heard = chops[i]
        s0, s1 = cut[a], cut[b]
        if same is None:
            edge = max(1, int(round(_CHOP_EDGE_S * rate)))
            seg = y[s0 : min(len(y), s1 + edge)].copy()
            up = np.linspace(0.0, 1.0, edge, endpoint=False, dtype=np.float32)
            if joined(heard, a):
                seg[: len(up)] *= up[: len(seg), None]
            tail = len(seg) - (s1 - s0)
            if tail > 0:
                seg[-tail:] *= (1.0 - up[:tail])[:, None]
            role = str(st.get("role")).lower()
            nr = len(pads)
            path = pads_dir / f"pad_{nr + 1:02d}_{_safe_file_stem(role, 'other')}_chop.wav"
            sf.write(str(path), seg, rate, subtype="PCM_24")
            name = str(st.get("name") or role.replace("_", " ").title())
            pad_of[j] = {
                "pad_index": nr,
                "midi_note": 36 + nr,
                "note_name": _midi_note_label(36 + nr),
                "label": f"{version_prefix} {name[:16]} {sum(1 for p in pads if p['role'] == role) + 1}",
                "stem_id": str(st.get("id") or role),
                "role": role,
                "flavor": "chop",
                "path": str(path),
                "duration_sec": round(len(seg) / float(rate), 3),
                "bars": round((s1 - s0) / float(rate) / (4.0 * beat_s), 2),
                "rms_db": round(20.0 * math.log10(max(1e-12, float(np.sqrt(np.mean(seg * seg))))), 2),
            }
            pads.append(pad_of[j])
        pad = pad_of[j if same is None else same]
        notes.append({
            "pitch": pad["midi_note"],
            "start_beat": round(s0 / float(rate) / beat_s, 5),
            "length_beats": round((s1 - s0) / float(rate) / beat_s, 5),
            "velocity": 127,
            "channel": 0,
        })
    notes.sort(key=lambda n: (n["start_beat"], n["pitch"]))
    return pads, notes


def add_kit_to_scenes(
    scenes: list[dict[str, Any]],
    notes: list[dict[str, Any]],
    bpm: float,
    out_dir: str | Path,
    played: list[float] | None = None,
) -> int:
    """Give every Session View scene the kit's notes of its section, as a MIDI clip for the kit's track. Returns how many."""
    from hypnomix.project.import_midi import track_smf

    ppq = 960
    made = 0
    for sc in scenes:
        a = _played_beat(played, (int(sc["start_bar"]) - 1) * 4)
        b = _played_beat(played, int(sc["end_bar"]) * 4)
        ev: list[tuple[int, int, bytes]] = []
        for n in notes:
            on = float(n["start_beat"]) - a
            if on < -1e-3 or float(n["start_beat"]) >= b - 1e-3:
                continue
            t0 = max(0, int(round(on * ppq)))
            t1 = max(t0 + 1, int(round(min(on + float(n["length_beats"]), b - a) * ppq)))
            ev.append((t0, 1, bytes([0x90, int(n["pitch"]), int(n["velocity"])])))
            ev.append((t1, 0, bytes([0x80, int(n["pitch"]), 0])))
        if not ev:
            continue
        ev.sort(key=lambda e: (e[0], e[1]))
        path = Path(out_dir) / "scenes" / f"scene_{int(sc['index']) + 1:02d}" / "sample_kit.mid"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(track_smf([(0, b"\xff\x51\x03" + int(round(60_000_000 / _safe_bpm(bpm))).to_bytes(3, "big"))] + [(t, m) for t, _o, m in ev], ppq, int(round((b - a) * ppq))))
        sc["clips"].append({"stem_id": "sample_kit", "stem_name": "Sample kit", "role": "sample_kit", "path": str(path), "bars": sc["bars"]})
        made += 1
    return made


def extract_sample_pad_slices(
    stems: list[dict[str, Any]],
    bpm: float,
    sr: int,
    out_dir: str | Path,
    max_pads: int = 64,
    version_prefix: str = "R1",
    first_pad: int = 0,
) -> list[dict[str, Any]]:
    """Slice top punchy hits & 1-2 bar phrases into a playable 64-pad Push 3 Sampler kit
    with varispeed, glitch, reverse, and percussive micro-sample pad versions (MIDI 36..99).
    `first_pad`: that many pads are taken already (chop_kit); the kit goes on after them, up to `max_pads` in all."""
    import soundfile as sf

    if not stems:
        return []
    pads_dir = Path(out_dir) / "pads"
    pads_dir.mkdir(parents=True, exist_ok=True)
    beat_s = 60.0 / max(40.0, float(bpm))
    bar_s = 4.0 * beat_s

    # Priority order for live performance pads: drums, guitar chops, vocal loops, violin swells, reverse swells, bass
    role_durations = {
        "drums": 1.0 * beat_s,
        "guitar_chops": 2.0 * beat_s,
        "beat_shifted": 2.0 * beat_s,
        "vocal_chops": 2.0 * beat_s,
        "strings_swells": 4.0 * beat_s,
        "reverse_pad": 4.0 * beat_s,
        "reverse_guitar": 4.0 * beat_s,
        "pad": 4.0 * beat_s,
        "bass": 2.0 * beat_s,
        "sub_bass": 2.0 * beat_s,
    }
    flavors = [
        ("clean", "Clean"),
        ("perc_micro", "Micro"),
        ("varispeed_m5", "-5st"),
        ("varispeed_m12", "-12st"),
        ("reverse_swell", "Rev"),
        ("glitch_stutter", "Glitch"),
        ("warm_tape", "Tape"),
        ("varispeed_p5", "+5st"),
    ]

    pads_out: list[dict[str, Any]] = []
    cap = max(4, min(64, int(max_pads or 64)))
    raw_candidates: list[tuple[np.ndarray, int, str, str, str, float]] = []

    for st in stems:
        if st.get("muted_by_default"):
            continue
        p = Path(str(st.get("path") or ""))
        if not p.is_file():
            continue
        try:
            y, fsr = sf.read(str(p), dtype="float32", always_2d=True)
        except Exception:
            continue
        if y.size == 0 or int(fsr) <= 0:
            continue
        y64 = _to_stereo_f64(y)
        role = str(st.get("role") or "other").lower()
        stem_name = str(st.get("name") or role.replace("_", " ").title())
        dur_s = role_durations.get(role, 2.0 * beat_s)
        win_n = max(int(0.25 * fsr), min(len(y64), int(round(dur_s * fsr))))
        hop_n = max(int(round(0.5 * bar_s * fsr)), min(win_n, int(round(bar_s * fsr))))

        y32 = y if (y.dtype == np.float32 and y.ndim == 2 and y.shape[1] >= 2) else None
        for rms_val, s0 in _top_pad_windows(y64, win_n, hop_n, y32):
            raw_candidates.append((y64[s0 : s0 + win_n].copy(), int(fsr), role, stem_name, str(st.get("id") or role), rms_val))

    if not raw_candidates:
        return []

    # Populate up to `cap` (default 64) Push 3 pads by cycling candidates × varispeed/glitch/micro flavors
    for pad_idx in range(max(0, int(first_pad)), cap):
        nth = pad_idx - max(0, int(first_pad))
        cand_idx = nth % len(raw_candidates)
        flavor_idx = (nth // max(1, min(8, len(raw_candidates)))) % len(flavors)
        raw_seg, fsr, role, stem_name, stem_id, rms_val = raw_candidates[cand_idx]
        flavor_key, flavor_tag = flavors[flavor_idx]
        seg = _apply_pad_flavor(raw_seg, fsr, flavor_key, beat_s)
        midi_note = 36 + pad_idx  # Push 3 64-pad matrix C1 (36) .. D#6 (99)
        pad_path = pads_dir / f"pad_{pad_idx + 1:02d}_{_safe_file_stem(role, 'other')}_{flavor_key}.wav"
        sf.write(str(pad_path), seg.astype(np.float32), int(fsr), subtype="PCM_24")
        pads_out.append({
            "pad_index": pad_idx,
            "midi_note": midi_note,
            "note_name": _midi_note_label(midi_note),
            "label": f"{version_prefix} {stem_name[:12]} {flavor_tag}",
            "stem_id": stem_id,
            "role": role,
            "flavor": flavor_key,
            "path": str(pad_path),
            "duration_sec": round(len(seg) / float(fsr), 3),
            "bars": round((len(seg) / float(fsr)) / max(0.25, bar_s), 2),
            "rms_db": round(20.0 * math.log10(max(1e-12, rms_val)), 2),
        })

    return pads_out


def analyze_reference_track(ref_path: str | Path, sr: int = DEFAULT_SR) -> dict[str, Any]:
    """Extract fast tonal, dynamic, and tempo hints from a user-supplied reference track."""
    import soundfile as sf

    p = Path(str(ref_path or "").strip())
    if not str(p) or not p.is_file():
        return {"ok": False, "error": "Reference track file not found", "path": str(p)}
    try:
        info = sf.info(str(p))
        file_sr = int(info.samplerate or sr)
        # Analyze up to 45s from the energetic middle section for instant turnaround
        total_frames = int(info.frames or 0)
        max_frames = min(total_frames, file_sr * 45)
        start_frame = max(0, (total_frames - max_frames) // 3)
        y, file_sr = sf.read(str(p), start=start_frame, frames=max_frames, dtype="float32", always_2d=True)
    except Exception as exc:
        return {"ok": False, "error": f"Could not read reference audio: {exc}", "path": str(p)}

    if y.size == 0 or file_sr <= 0:
        return {"ok": False, "error": "Reference track contains no audio", "path": str(p)}

    mono = np.mean(y.astype(np.float64), axis=1)
    if not math.isfinite(float(mono.sum())):
        # NaN/infinite samples would put NaN into the profile (not valid JSON).
        mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)
    rms = float(np.sqrt(np.mean(mono * mono)) + 1e-12)
    peak = float(np.max(np.abs(mono)) + 1e-12)
    rms_db = round(20.0 * math.log10(rms), 2)
    peak_dbfs = round(20.0 * math.log10(peak), 2)
    crest_db = round(peak_dbfs - rms_db, 2)

    # Spectral balance across 3 musical bands using power spectrum
    n_fft = min(len(mono), 131072)
    win = np.hanning(n_fft)
    spec = np.abs(np.fft.rfft(mono[:n_fft] * win)) ** 2
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(file_sr))
    total_e = float(np.sum(spec) + 1e-12)
    low_ratio = float(np.sum(spec[(freqs >= 25.0) & (freqs < 160.0)]) / total_e)
    mid_ratio = float(np.sum(spec[(freqs >= 160.0) & (freqs < 2500.0)]) / total_e)
    high_ratio = float(np.sum(spec[(freqs >= 2500.0) & (freqs <= 16000.0)]) / total_e)

    # Fast onset-envelope autocorrelation BPM estimate (65-185 BPM)
    hop = max(1, int(file_sr // 100))  # 100 Hz envelope
    n_frames = len(mono) // hop
    estimated_bpm = 120.0
    if n_frames >= 200:
        frames = mono[: n_frames * hop].reshape(n_frames, hop)
        env = np.sqrt(np.mean(frames * frames, axis=1))
        diff = np.maximum(0.0, np.diff(env))
        diff = diff - float(np.mean(diff))
        ac = np.correlate(diff, diff, mode="full")[len(diff) - 1 :]
        env_sr = float(file_sr) / float(hop)
        min_lag = max(1, int(round(env_sr * 60.0 / 185.0)))
        max_lag = min(len(ac) - 1, int(round(env_sr * 60.0 / 65.0)))
        if max_lag > min_lag:
            best_lag = int(min_lag + np.argmax(ac[min_lag : max_lag + 1]))
            if best_lag > 0:
                estimated_bpm = round(float(env_sr * 60.0 / best_lag), 1)

    # Derive musical remix steering hints from the reference profile
    suggested_energy = round(max(0.25, min(0.96, 0.35 + (rms_db + 22.0) / 18.0)), 2)
    suggested_pump = round(max(0.20, min(0.90, 0.32 + low_ratio * 1.15)), 2)
    suggested_filter = round(max(0.25, min(0.90, 0.35 + high_ratio * 2.1)), 2)
    suggested_reverb_wet = round(max(0.14, min(0.38, 0.30 - max(0.0, (12.0 - crest_db)) * 0.02)), 2)

    tone_desc = (
        "bass-heavy club"
        if low_ratio >= 0.38
        else ("bright high-energy" if high_ratio >= 0.22 else "warm balanced")
    )
    summary = (
        f"{p.stem}: {tone_desc} profile · ~{estimated_bpm:.0f} BPM · "
        f"{rms_db:.1f} dB RMS (crest {crest_db:.1f} dB)"
    )
    return {
        "ok": True,
        "path": str(p),
        "name": p.name,
        "duration_sec": round(total_frames / float(file_sr), 2),
        "rms_db": rms_db,
        "peak_dbfs": peak_dbfs,
        "crest_db": crest_db,
        "low_end_ratio": round(low_ratio, 3),
        "mid_ratio": round(mid_ratio, 3),
        "brightness_ratio": round(high_ratio, 3),
        "estimated_bpm": estimated_bpm,
        "suggested_energy": suggested_energy,
        "suggested_sidechain_pump": suggested_pump,
        "suggested_filter_sweep": suggested_filter,
        "suggested_reverb_wet": suggested_reverb_wet,
        "summary": summary,
    }


def _load_audio_resampled(path: str | Path, sr: int, target_len: int) -> np.ndarray | None:
    import soundfile as sf
    from scipy.signal import resample_poly

    p = Path(path)
    try:
        if not p.is_file():
            return None
    except OSError:
        return None
    target_len = max(1, int(target_len))
    try:
        # Only the first `target_len` output samples are used, so only that
        # much of the file is read and resampled (plus a margin for the
        # resampling filter), not a whole multi-minute stem.
        info_sr = int(sf.info(str(p)).samplerate or 0)
        need = -1
        if info_sr > 0:
            need = int(math.ceil(target_len * info_sr / float(sr))) + 4096
        y, file_sr = sf.read(str(p), frames=need, dtype="float32", always_2d=True)
    except Exception:
        return None
    if y.size == 0:
        return None
    y64 = _to_stereo_f64(y)
    if int(file_sr) != int(sr) and file_sr > 0:
        g = math.gcd(int(sr), int(file_sr))
        y64 = resample_poly(y64, int(sr) // g, int(file_sr) // g, axis=0)
    if len(y64) < target_len:
        reps = int(math.ceil(target_len / max(1, len(y64))))
        y64 = np.tile(y64, (reps, 1))[:target_len]
    else:
        y64 = y64[:target_len]
    return y64


def _classify_stem_path(path_str: str) -> str:
    low = Path(path_str).name.lower()
    # Check specific instrument families BEFORE broad adjectives like "acoustic", "electric", or "double"
    if any(k in low for k in ("drum", "kick", "snare", "hat", "kit", "perc", "break")):
        return "drums"
    if any(k in low for k in ("bass", "sub", "808")):
        return "bass"
    if any(k in low for k in ("violin", "viola", "cello", "fiddle", "string", "orch")):
        return "strings"
    if any(k in low for k in ("pad", "synth", "key", "piano", "rhodes", "equator", "organ")):
        return "keys_pads"
    if any(k in low for k in ("vox", "vocal", "voice", "sing", "lead_vox", "harm", "bgv", "choir", "backing", "adlib")):
        return "vocals"
    if any(k in low for k in ("guitar", "gtr", "banjo", "acoustic", "electric", "lead")):
        return "guitars"
    return "other"


def apply_staged_intro_outro(
    audio: np.ndarray,
    sr: int,
    bpm: float,
    bars: int,
    role: str,
) -> np.ndarray:
    """Layer companion stems IN gradually across the intro and OUT across the outro."""
    buf = _to_stereo_f64(audio)
    n = len(buf)
    if n == 0 or bars < 8 or bpm <= 0:
        return buf
    bar_samps = max(1, int(round((4.0 * 60.0 / _safe_bpm(bpm)) * sr)))
    r = str(role or "").lower()
    if r in ("reverse_pad", "strings_swells"):
        in_start_b, in_len_b, out_margin_b, out_len_b = 0, 2, 0, 2
    elif r in ("reverse_guitar", "beat_shifted"):
        in_start_b, in_len_b, out_margin_b, out_len_b = 2, 2, 1, 2
    else:
        # guitar_chops, vocal_chops, and other rhythmic/melodic accents enter last & exit earliest
        in_start_b, in_len_b, out_margin_b, out_len_b = 4, 1, 2, 2

    if in_start_b + in_len_b + out_margin_b + out_len_b >= bars:
        return buf

    env = np.ones(n, dtype=np.float64)
    i0 = min(n, in_start_b * bar_samps)
    i1 = min(n, (in_start_b + in_len_b) * bar_samps)
    if i0 > 0:
        env[:i0] = 0.0
    if i1 > i0:
        t = np.linspace(0.0, math.pi, i1 - i0, dtype=np.float64)
        env[i0:i1] = 0.5 * (1.0 - np.cos(t))

    o_end = max(0, n - out_margin_b * bar_samps)
    o_start = max(i1, o_end - out_len_b * bar_samps)
    if o_end < n:
        env[o_end:] = 0.0
    if o_end > o_start:
        t = np.linspace(0.0, math.pi, o_end - o_start, dtype=np.float64)
        env[o_start:o_end] *= 0.5 * (1.0 + np.cos(t))

    return buf * env[:, None]


def apply_sparse_micro_gate(
    audio: np.ndarray,
    sr: int,
    bpm: float,
    bars: int,
) -> np.ndarray:
    """Keep micro-samples sparse and breathing (keep turnarounds & accent bars, soften busy bars)."""
    buf = _to_stereo_f64(audio)
    n = len(buf)
    if n == 0 or bars < 8 or bpm <= 0:
        return buf
    bar_samps = max(1, int(round((4.0 * 60.0 / _safe_bpm(bpm)) * sr)))
    ramp = max(16, min(bar_samps // 8, int(round(0.025 * sr))))
    env = np.zeros(n, dtype=np.float64)
    for b in range(bars):
        # Keep every 4th turnaround bar (3, 7, 11...) and every 4-bar phrase answer (1, 5, 9...) at 0.72
        mod = b % 4
        gain = 1.0 if mod == 3 else (0.72 if mod == 1 else 0.0)
        if gain <= 0.0:
            continue
        s0 = b * bar_samps
        s1 = min(n, (b + 1) * bar_samps)
        if s0 >= n or s1 <= s0:
            break
        seg = np.full(s1 - s0, gain, dtype=np.float64)
        r_len = min(ramp, len(seg) // 2)
        if r_len > 1:
            t_in = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, r_len, dtype=np.float64)))
            seg[:r_len] *= t_in
            seg[-r_len:] *= t_in[::-1]
        env[s0:s1] = seg
    return buf * env[:, None]


def render_sample_flip_stems(
    remix: dict[str, Any],
    techniques: list[str] | set[str],
    out_dir: str | Path,
    host_audio_paths: list[str] | None = None,
    vocal_paths: list[str] | None = None,
    rendered_stems: dict[str, np.ndarray] | None = None,
    instrument_actions: dict[str, str] | None = None,
    variation_amount: float = 0.65,
    sr: int = DEFAULT_SR,
    loop_length_bars: int = 8,
    match_original_levels_fx: bool = True,
    speed_mode: str = "medium",
    reference_profile: dict[str, Any] | None = None,
    staged_intro_outro: bool = True,
    sparse_micro_samples: bool = True,
    honor_intro_outro_fades: bool = True,
) -> list[dict[str, Any]]:
    """Render requested sample-flip, reverse-swell, and violin/strings WAV stems from host audio."""
    tech_set = {str(t).strip().lower() for t in (techniques or [])}
    actions = {str(k).lower(): str(v).lower() for k, v in (instrument_actions or {}).items()}
    speed = str(speed_mode or "medium").strip().lower()
    if speed not in ("fast", "medium", "slow"):
        speed = "medium"
    ref_prof = reference_profile if isinstance(reference_profile, dict) and reference_profile.get("ok") else None
    remix = remix if isinstance(remix, dict) else {}
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm_raw = next(
        (v for v in (_safe_float(remix.get("target_bpm"), 0.0), _safe_float(bp.get("target_bpm"), 0.0),
                     _safe_float(bp.get("bpm"), 0.0)) if v > 0),
        120.0,
    )
    bpm = max(40.0, min(240.0, bpm_raw))
    bars = max(4, min(256, _safe_int(remix.get("bars"), 0) or _safe_int(bp.get("bars"), 0) or 16))
    sections = remix.get("sections") or bp.get("sections") or []
    if not isinstance(sections, list):
        sections = []
    bar_s = 4.0 * 60.0 / bpm
    n_samples = max(int(round(bars * bar_s * sr)), sr)

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    # Bucket available host stems by category.
    # IMPORTANT: Explicit vocal_paths ALWAYS route to "vocals" (even if the take filename is e.g. "Audio 12.wav"),
    # and ALL lead + harmony/backing vocal stems are summed together so harmonies are never dropped or chopped as melody!
    explicit_vocals = {str(Path(p).resolve()) if Path(p).exists() else str(p) for p in (vocal_paths or [])}
    buckets: dict[str, np.ndarray] = {}
    vocal_count = 0
    seen_paths: set[str] = set()
    ordered_paths = list(vocal_paths or []) + list(host_audio_paths or [])
    for p in ordered_paths:
        p_str = str(p)
        p_key = str(Path(p_str).resolve()) if Path(p_str).exists() else p_str
        if p_key in seen_paths:
            continue
        seen_paths.add(p_key)
        cat = "vocals" if p_key in explicit_vocals else _classify_stem_path(p_str)
        if cat != "vocals" and cat in buckets:
            continue
        arr = _load_audio_resampled(p_str, sr, n_samples)
        if arr is None:
            continue
        if cat == "vocals":
            low_name = Path(p_str).name.lower()
            is_harm = any(k in low_name for k in ("harm", "bgv", "backing", "choir", "double", "adlib"))
            # Preserve original vocal group level ratios; only apply gentle vocal rider (±2.5 dB)
            arr = apply_gentle_vocal_rider(arr, sr, max_boost_db=2.5, max_cut_db=2.5)
            if is_harm and float(np.max(np.abs(arr[:, 0] - arr[:, 1]))) < 1e-4:
                pan = -0.58 if (vocal_count % 2 == 0) else 0.58
                arr = _stereo_pan(arr, pan) * 0.94
            buckets["vocals"] = (buckets["vocals"] + arr) if "vocals" in buckets else arr
            vocal_count += 1
        else:
            buckets[cat] = arr

    if "vocals" in buckets:
        backing_ref = None
        for bk in ("guitars", "drums", "keys_pads", "other"):
            if bk in buckets:
                backing_ref = buckets[bk] if backing_ref is None else (backing_ref + buckets[bk])
        buckets["vocals"] = ensure_consistent_vocal_group_level(
            buckets["vocals"],
            sr=sr,
            backing_mix=backing_ref,
            bpm=bpm,
        )

    fallback_pad = (rendered_stems or {}).get("pad")
    # The melody the flips are cut from, and what to call it: a part made of your keys is never named a guitar
    fallback_melody, melody_word = next(
        ((buckets[k], word) for k, word in (("guitars", "Guitar"), ("other", "Melody"), ("keys_pads", "Keys")) if k in buckets),
        (None, "Pad"))
    if fallback_melody is None and fallback_pad is not None:
        fallback_melody = _to_stereo_f64(fallback_pad)[:n_samples]

    pad_src = buckets.get("keys_pads")
    if pad_src is None and fallback_pad is not None:
        pad_src = _to_stereo_f64(fallback_pad)[:n_samples]
    if pad_src is None:
        pad_src = fallback_melody

    pump_pat = "boom-bap" if "sidechain_pump" in tech_set else "none"
    add_flutter = "tape_flutter" in tech_set
    reverb_wet_eff = _safe_float(ref_prof.get("suggested_reverb_wet"), 0.24) if ref_prof else 0.24
    reverb_wet_eff = max(0.0, min(1.0, reverb_wet_eff))
    reverb_rt60 = 1.6 if speed == "fast" else (2.4 if speed == "slow" else 2.0)
    eff_loop_bars = max(2, min(16, _safe_int(loop_length_bars, 0) or (4 if speed == "fast" else 8)))

    def _emit(stem_id: str, name: str, role: str, fname: str, audio: np.ndarray, called: str = "") -> dict[str, Any]:
        """`called`: the part in a sentence ("reversed keys")."""
        import soundfile as sf

        buf = apply_tape_flutter(audio, sr, 0.55, 0.42) if add_flutter else audio
        if sparse_micro_samples and role in ("guitar_chops", "vocal_chops"):
            buf = apply_sparse_micro_gate(buf, sr=sr, bpm=bpm, bars=bars)
        if staged_intro_outro:
            buf = apply_staged_intro_outro(buf, sr=sr, bpm=bpm, bars=bars, role=role)
        if honor_intro_outro_fades and not staged_intro_outro:
            # Gentle fade-in/out over 1 bar at boundaries to honor original song fades
            bar_n = min(len(buf) // 3, max(64, int(round((4.0 * 60.0 / _safe_bpm(bpm)) * sr))))
            if bar_n > 8 and len(buf) > 2 * bar_n:
                ramp_in = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, bar_n, dtype=np.float64)))
                buf[:bar_n] *= ramp_in[:, None]
                buf[-bar_n:] *= ramp_in[::-1, None]
        buf = fade_edges(buf, sr, 10.0, 16.0)
        wav = out_path / fname
        sf.write(str(wav), buf.astype(np.float32), sr, subtype="PCM_24")
        pk = float(np.max(np.abs(buf))) if buf.size else 0.0
        return {
            "id": stem_id,
            "name": name,
            "role": role,
            "path": str(wav),
            "peak_dbfs": round(20.0 * math.log10(max(1e-12, pk)), 2),
            **({"called": called} if called else {}),
        }

    mel = melody_word.lower()
    jobs: list[Any] = []

    if "reverse_pad_swells" in tech_set and pad_src is not None and actions.get("keys_pads") != "mute":
        def _job_rev_pad() -> dict[str, Any]:
            rev_pad = create_reverse_swell(
                pad_src, sr=sr, bpm=bpm, mode="pad",
                chunk_beats=8.0 if speed == "slow" else 4.0,
                pump_pattern=pump_pat, target_rms_db=-22.5,
            )
            return _emit("reverse_pad_swells", "Reverse Pad Swells", "reverse_pad", "06_reverse_pad_swells.wav", rev_pad)
        jobs.append(_job_rev_pad)

    if "reverse_guitar_swells" in tech_set and fallback_melody is not None and actions.get("guitars") != "mute":
        def _job_rev_gtr() -> dict[str, Any]:
            rev_gtr = create_reverse_swell(
                fallback_melody, sr=sr, bpm=bpm, mode="guitar",
                chunk_beats=8.0 if speed == "slow" else 4.0,
                pump_pattern=pump_pat, target_rms_db=-20.5,
            )
            return _emit("reverse_guitar_swells", f"Reverse {melody_word} Swells", "reverse_guitar", f"07_reverse_{mel}_swells.wav", rev_gtr, f"reversed {mel}")
        jobs.append(_job_rev_gtr)

    if "guitar_chops" in tech_set and fallback_melody is not None and actions.get("guitars") not in ("keep", "mute"):
        def _job_gtr_chops() -> dict[str, Any]:
            chopped = chop_melodic_stem(
                fallback_melody, sr=sr, bpm=bpm, bars=bars,
                variation=variation_amount, reverse_turnarounds=(speed != "fast"), target_rms_db=-16.5,
            )
            if match_original_levels_fx and speed != "fast":
                chopped = apply_hall_reverb(chopped, sr=sr, rt60_s=reverb_rt60 * 0.72, wet=reverb_wet_eff * 0.62, dry=0.88, seed=108)
            return _emit("guitar_chops", f"Sample-Flip {melody_word}", "guitar_chops", f"08_sample_flip_{mel}.wav", chopped, f"{mel} chops")
        jobs.append(_job_gtr_chops)

    if "beat_shifted_layers" in tech_set and fallback_melody is not None and actions.get("guitars") not in ("keep", "mute"):
        def _job_beat_shifted() -> dict[str, Any]:
            shifted = make_beat_shifted_stereo_layer(
                fallback_melody, sr=sr, bpm=bpm, shift_beats_l=1.0, shift_beats_r=2.0, target_rms_db=-19.2,
            )
            if speed == "slow" or match_original_levels_fx:
                shifted = apply_hall_reverb(shifted, sr=sr, rt60_s=reverb_rt60 * 0.85, wet=reverb_wet_eff * 0.75, dry=0.84, seed=109)
            return _emit("beat_shifted_layers", f"Beat-Shifted {melody_word} L/R", "beat_shifted", f"09_beat_shifted_{mel}_lr.wav", shifted, f"shifted {mel}")
        jobs.append(_job_beat_shifted)

    vox_src = buckets.get("vocals")
    wants_reverb = bool(match_original_levels_fx or ("match_reverb_fx" in tech_set))
    if "vocal_chops" in tech_set and vox_src is not None and actions.get("vocals") != "mute":
        def _job_vox_chops() -> dict[str, Any]:
            vchop = make_vocal_chops(
                vox_src, sr=sr, bpm=bpm, bars=bars, sections=sections,
                variation=variation_amount, ratchet_buildups=("ratchet_buildups" in tech_set),
                target_rms_db=-16.2 if match_original_levels_fx else -17.8,
            )
            if wants_reverb:
                vchop = apply_hall_reverb(vchop, sr=sr, rt60_s=reverb_rt60, wet=reverb_wet_eff, dry=0.82, seed=106)
            return _emit("vocal_chops", "Vocal & Harmony Loops", "vocal_chops", "10_vocal_sample_chops.wav", vchop)
        jobs.append(_job_vox_chops)

    str_src, str_word = buckets.get("strings"), "Violin & Strings"
    if str_src is None and "strings_violin_loops" in tech_set:
        str_src = pad_src
        str_word = "Long " + ("Keys" if "keys_pads" in buckets else "Pad" if fallback_pad is not None else melody_word)
    if "strings_violin_loops" in tech_set and str_src is not None and actions.get("strings") != "mute":
        def _job_strings() -> dict[str, Any]:
            vln_layer = make_violin_swell_layers(
                str_src, sr=sr, bpm=bpm, bars=bars,
                loop_bars=max(4, min(16, eff_loop_bars)),
                target_rms_db=-23.5, speed_mode=speed,
            )
            return _emit("strings_violin_loops", f"{str_word} Swells", "strings_swells", "11_long_swells.wav", vln_layer,
                         "" if "strings" in buckets else f"{str_word.lower()} swells")
        jobs.append(_job_strings)

    if len(jobs) <= 1:
        return [fn() for fn in jobs]
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as pool:
        return list(pool.map(lambda fn: fn(), jobs))


def slice_stems_to_scenes(
    stems: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    bpm: float,
    sr: int,
    out_dir: str | Path,
    version_prefix: str = "R1",
    played: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Slice rendered remix stems on exact bar boundaries into Session View scene WAVs.
    `played`: where the players put each counted beat (in beats of `bpm`), when that isn't a steady tempo."""
    import soundfile as sf

    if not stems or not sections:
        return []
    scenes_root = Path(out_dir) / "scenes"
    scenes_root.mkdir(parents=True, exist_ok=True)
    bar_s = 4.0 * 60.0 / _safe_bpm(bpm)

    # Load each stem once to avoid repeated disk reads
    loaded: list[tuple[dict[str, Any], np.ndarray]] = []
    for st in stems:
        p = Path(str(st.get("path") or ""))
        if not p.is_file():
            continue
        try:
            y, fsr = sf.read(str(p), dtype="float32", always_2d=True)
            if y.size and int(fsr) == int(sr):
                loaded.append((st, y))
        except Exception:
            continue

    if not loaded:
        return []

    # A section may run a little past the audio (it is padded with silence),
    # but a huge or corrupt end bar must not allocate gigabytes of silence.
    bar_samps = max(1.0, bar_s * sr)
    max_audio_bars = int(math.ceil(max(len(a) for _, a in loaded) / bar_samps))

    def _bar_time(bars: int) -> float:
        """seconds from the start of the remix to the end of that many bars"""
        return _played_beat(played, bars * 4) * bar_s / 4.0

    scenes_out: list[dict[str, Any]] = []
    for idx, sec in enumerate(sections, start=1):
        if not isinstance(sec, dict):
            continue
        sb, eb = section_bars(sec)
        sb += 1                                   # from 1, the last bar included
        eb = min(eb, max(sb, max_audio_bars + 64))
        n_bars = eb - sb + 1
        s0 = int(round(_bar_time(sb - 1) * sr))
        n_samp = max(256, int(round((_bar_time(eb) - _bar_time(sb - 1)) * sr)))
        sec_name = str(sec.get("name") or sec.get("label") or sec.get("role") or f"Section {idx}").strip()
        scene_label = f"{version_prefix} · {sec_name}"
        sec_dir = scenes_root / f"scene_{idx:02d}"
        sec_dir.mkdir(parents=True, exist_ok=True)

        clips: list[dict[str, Any]] = []
        used_names: set[str] = set()
        for st, audio in loaded:
            if s0 >= len(audio):
                continue
            seg = np.zeros((n_samp, audio.shape[1]), dtype=np.float32)
            avail = min(n_samp, len(audio) - s0)
            if avail <= 0:
                continue
            seg[:avail] = audio[s0 : s0 + avail]
            if float(np.max(np.abs(seg))) < 1e-4:
                continue
            seg_faded = fade_edges(seg, sr, 5.0, 8.0).astype(np.float32)
            # Safe, unique file name: two stems sharing an id must not
            # overwrite each other's clip.
            base_name = _safe_file_stem(st.get("id"), "stem")
            clip_name = base_name
            dup = 2
            while clip_name.lower() in used_names:
                clip_name = f"{base_name}_{dup}"
                dup += 1
            used_names.add(clip_name.lower())
            clip_path = sec_dir / f"{clip_name}.wav"
            sf.write(str(clip_path), seg_faded, sr, subtype="PCM_24")
            clips.append({
                "stem_id": st.get("id"),
                "stem_name": st.get("name"),
                "role": st.get("role"),
                "path": str(clip_path),
                "bars": n_bars,
            })

        if clips:
            scenes_out.append({
                "index": idx - 1,
                "name": scene_label,
                "section_name": sec_name,
                "start_bar": sb,
                "end_bar": eb,
                "bars": n_bars,
                "clips": clips,
            })

    return scenes_out


def apply_selective_structure_fx(
    audio: np.ndarray,
    sr: int,
    bpm: float,
    fx_events: list[dict[str, Any]],
    stem_role: str = "",
) -> np.ndarray:
    """Apply selective DJ/transition FX ONLY inside scheduled structural windows.

    Outside scheduled event windows, audio is left completely dry and untouched.
    Every event crossfades smoothly (zero clicks) and hard-cuts cleanly at drop beat 1.
    """
    buf = _to_stereo_f64(audio)
    n_total = len(buf)
    if n_total == 0 or not fx_events:
        return buf

    from scipy.signal import butter, sosfilt

    bpm_c = _safe_bpm(bpm)
    bar_samps = int(round((4.0 * 60.0 / bpm_c) * sr))
    beat_samps = max(1, int(round((60.0 / bpm_c) * sr)))
    role_l = str(stem_role or "").strip().lower()
    sub_safe_roles = {"sub_bass", "bass"}

    out = buf.copy()
    for ev in fx_events:
        if not isinstance(ev, dict):
            continue
        fx_id = str(ev.get("fx_id") or "").strip().lower()
        target_roles = ev.get("target_roles")
        if isinstance(target_roles, (list, tuple, set)) and target_roles and role_l:
            if "all" not in target_roles and role_l not in target_roles:
                continue
        # Never mud sub-bass with reverb/delay/shimmer wash
        if role_l in sub_safe_roles and fx_id in ("washout_riser", "shimmer_breakdown", "dub_delay_throws"):
            continue

        # One event with a bad bar number is skipped on its own; it must not
        # abort every other effect on this stem.
        sb = max(1, _safe_int(ev.get("start_bar"), 1))
        eb = max(sb, _safe_int(ev.get("end_bar"), sb))
        s0 = (sb - 1) * bar_samps
        s1 = min(n_total, eb * bar_samps)
        win_n = s1 - s0
        if win_n < 64 or s0 >= n_total:
            continue

        seg = out[s0:s1].copy()
        wet_peak = max(0.05, min(0.95, _safe_float(ev.get("peak_wet"), 0.55)))
        t_norm = np.linspace(0.0, 1.0, win_n, dtype=np.float64)

        if fx_id == "washout_riser":
            # Progressive HPF + hall reverb bloom that hard-cuts dry on drop beat 1
            hp_sos = butter(2, min(0.45, 780.0 / (0.5 * sr)), btype="high", output="sos")
            hp_sig = sosfilt(hp_sos, seg, axis=0)
            rev = apply_hall_reverb(hp_sig, sr=sr, rt60_s=2.4, wet=0.68, dry=0.45)
            ramp = (t_norm ** 1.6)[:, None] * wet_peak
            proc = seg * (1.0 - 0.55 * ramp) + rev * ramp
            # 6 ms micro-fade at drop boundary so the hard cut never clicks
            cut_n = min(int(0.006 * sr), win_n // 4)
            if cut_n > 2:
                proc[-cut_n:] *= np.linspace(1.0, 0.0, cut_n)[:, None]

        elif fx_id == "filter_sweep":
            direction = str(ev.get("direction") or "up").lower()
            lp_sos = butter(2, min(0.45, 620.0 / (0.5 * sr)), btype="low", output="sos")
            lp_sig = sosfilt(lp_sos, seg, axis=0)
            if direction == "down":
                # Smoothly warm/darken into a breakdown
                env = np.sin(np.pi * t_norm)[:, None] * wet_peak
            else:
                # Open up from warm filtered to bright dry before a drop
                env = (1.0 - t_norm)[:, None] * wet_peak
            proc = seg * (1.0 - env) + lp_sig * env

        elif fx_id == "stutter_gate":
            # 1/8 note -> 1/16 note accelerating rhythmic gate over the transition window
            half = win_n // 2
            gate = np.ones(win_n, dtype=np.float64)
            step8 = max(16, beat_samps // 2)
            step16 = max(16, beat_samps // 4)
            idx = np.arange(win_n)
            p1 = (idx[:half] % step8) / float(step8)
            p2 = ((idx[half:] - half) % step16) / float(step16)
            g1 = np.where(p1 < 0.58, 1.0, 0.12)
            g2 = np.where(p2 < 0.52, 1.0, 0.08)
            gate[:half] = g1
            gate[half:] = g2
            # Smooth gate edges (3 ms) to guarantee zero clicks; clamp kernel <= win_n
            kern = min(win_n, max(3, int(0.003 * sr)))
            gate = np.convolve(gate, np.ones(kern) / kern, mode="same")[:win_n]
            mix_g = (1.0 - wet_peak) + wet_peak * gate
            proc = seg * mix_g[:, None]

        elif fx_id == "tape_stop":
            # Vinyl/tape brake over the final 2 beats of the window
            brake_n = min(win_n, max(64, int(beat_samps * 1.5)))
            proc = seg.copy()
            b0 = win_n - brake_n
            # Quadratic phase slowdown: instantaneous rate goes 1.0 -> 0.06
            u = np.linspace(0.0, 1.0, brake_n, dtype=np.float64)
            src_pos = np.cumsum(1.0 - 0.94 * (u ** 1.4))
            src_pos = np.clip(src_pos, 0.0, float(brake_n - 1))
            i0 = np.floor(src_pos).astype(np.int64)
            i1 = np.minimum(i0 + 1, brake_n - 1)
            frac = (src_pos - i0)[:, None]
            braked = seg[b0 + i0] * (1.0 - frac) + seg[b0 + i1] * frac
            # Smooth tail fade to zero so the drop entry never clicks
            tail_fade = np.linspace(1.0, 0.0, brake_n)[:, None]
            proc[b0:] = braked * tail_fade

        elif fx_id == "dub_delay_throws":
            # Dotted-1/8 (0.75 beat) warm band-passed stereo ping-pong throw
            d_samps = max(64, int(round(0.75 * beat_samps)))
            bp_sos = butter(2, [min(0.42, 340.0 / (0.5 * sr)), min(0.46, 3200.0 / (0.5 * sr))], btype="band", output="sos")
            bp_sig = sosfilt(bp_sos, seg, axis=0)
            throw = np.zeros_like(seg)
            fb = 0.46
            for tap in range(1, 5):
                off = tap * d_samps
                if off >= win_n:
                    break
                gain = (fb ** tap) * wet_peak
                if tap % 2 == 1:
                    throw[off:, 0] += bp_sig[: win_n - off, 1] * gain
                    throw[off:, 1] += bp_sig[: win_n - off, 0] * (gain * 0.45)
                else:
                    throw[off:, 0] += bp_sig[: win_n - off, 1] * (gain * 0.45)
                    throw[off:, 1] += bp_sig[: win_n - off, 0] * gain
            proc = seg + throw

        elif fx_id == "shimmer_breakdown":
            # Lush cathedral reverb bloom only inside breakdown/intro window
            rev = apply_hall_reverb(seg, sr=sr, rt60_s=2.8, wet=0.52, dry=0.72)
            env = np.sin(np.pi * t_norm)[:, None] * wet_peak
            proc = seg * (1.0 - 0.35 * env) + rev * env

        elif fx_id == "drive_crunch":
            # Warm gain-compensated analog saturation swell on drop peak
            drive = 1.0 + 2.4 * wet_peak
            sat = np.tanh(seg * drive) / math.tanh(drive)
            env = np.sin(np.pi * t_norm)[:, None] * wet_peak
            proc = seg * (1.0 - env) + sat * env

        elif fx_id == "dubstep_wobble_fill":
            # 1/8-note DJ-mode resonant wobble modulation over a short turnaround fill
            lfo_hz = (bpm_c / 60.0) * 2.0
            t_sec = np.arange(win_n, dtype=np.float64) / float(sr)
            lfo = 0.5 - 0.5 * np.cos(2.0 * np.pi * lfo_hz * t_sec)
            lp_sos = butter(2, min(0.45, 420.0 / (0.5 * sr)), btype="low", output="sos")
            bp_sos = butter(2, [min(0.42, 420.0 / (0.5 * sr)), min(0.46, 2200.0 / (0.5 * sr))], btype="band", output="sos")
            low_part = sosfilt(lp_sos, seg, axis=0)
            mid_part = sosfilt(bp_sos, seg, axis=0) * 1.35
            wob = low_part + mid_part * lfo[:, None]
            env = (wet_peak * np.sin(np.pi * t_norm))[:, None]
            proc = seg * (1.0 - env) + wob * env

        else:
            continue

        # Equal-power 18ms boundary crossfade so entry/exit is always click-free
        xf_n = min(int(0.018 * sr), win_n // 4)
        blend = np.ones(win_n, dtype=np.float64)
        if xf_n > 2:
            blend[:xf_n] = np.linspace(0.0, 1.0, xf_n)
            if fx_id not in ("washout_riser", "tape_stop"):
                blend[-xf_n:] = np.linspace(1.0, 0.0, xf_n)
        blended = seg * (1.0 - blend[:, None]) + proc * blend[:, None]
        # Per-window safety peak guard (never touches audio outside scheduled event windows!)
        pk_win = float(np.max(np.abs(blended)))
        if pk_win > 0.94:
            blended = np.tanh(blended / 0.94) * 0.94
        out[s0:s1] = blended

    return out
