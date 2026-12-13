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
from pathlib import Path
from typing import Any

import numpy as np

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
        "label": "Reverse Guitar Swells",
        "group": "swells",
        "default": True,
        "desc": "Reversed electric or acoustic guitar swells with warm tape softening.",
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
]

TECHNIQUE_IDS: frozenset[str] = frozenset(t["id"] for t in TECHNIQUE_CATALOG)


def _to_stereo_f64(audio: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=1)
    if arr.shape[1] == 1:
        return np.repeat(arr, 2, axis=1)
    return arr[:, :2].copy()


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


def _calibrate_rms(x: np.ndarray, target_db: float = -20.0, max_peak: float = 0.88) -> np.ndarray:
    y = _to_stereo_f64(x)
    rms = float(np.sqrt(np.mean(y * y))) if y.size else 0.0
    if rms < 1e-8:
        return y
    gain = (10.0 ** (target_db / 20.0)) / rms
    y = y * gain
    pk = float(np.max(np.abs(y)))
    if pk > max_peak:
        y *= max_peak / pk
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
    return _calibrate_rms(out, target_db=target_rms_db)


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
    return _calibrate_rms(out, target_db=target_rms_db)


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
    return _calibrate_rms(out, target_db=target_rms_db)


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
        role = str(sec.get("role") or sec.get("name") or "").lower()
        sb = max(1, int(sec.get("start_bar", 1)))
        eb = min(bars, int(sec.get("end_bar", sb + 3)))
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
    return _calibrate_rms(out, target_db=target_rms_db)


def _load_audio_resampled(path: str | Path, sr: int, target_len: int) -> np.ndarray | None:
    import soundfile as sf
    from scipy.signal import resample_poly

    p = Path(path)
    if not p.is_file():
        return None
    try:
        y, file_sr = sf.read(str(p), dtype="float32", always_2d=True)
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
    if any(k in low for k in ("pad", "synth", "key", "piano", "rhodes", "equator", "string", "organ")):
        return "keys_pads"
    if any(k in low for k in ("vox", "vocal", "voice", "sing", "lead_vox", "harm", "bgv", "choir", "backing", "adlib")):
        return "vocals"
    if any(k in low for k in ("guitar", "gtr", "banjo", "acoustic", "electric", "lead")):
        return "guitars"
    return "other"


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
) -> list[dict[str, Any]]:
    """Render requested sample-flip & reverse-swell WAV stems from host audio or fallback stems."""
    tech_set = {str(t).strip().lower() for t in (techniques or [])}
    actions = {str(k).lower(): str(v).lower() for k, v in (instrument_actions or {}).items()}
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = max(40.0, min(240.0, float(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 120.0)))
    bars = max(4, min(256, int(remix.get("bars") or bp.get("bars") or 16)))
    sections = remix.get("sections") or bp.get("sections") or []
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
            if is_harm and float(np.max(np.abs(arr[:, 0] - arr[:, 1]))) < 1e-4:
                pan = -0.62 if (vocal_count % 2 == 0) else 0.62
                arr = _stereo_pan(arr, pan) * 0.78
            buckets["vocals"] = (buckets["vocals"] + arr) if "vocals" in buckets else arr
            vocal_count += 1
        else:
            buckets[cat] = arr

    fallback_pad = (rendered_stems or {}).get("pad")
    fallback_melody = buckets.get("guitars")
    if fallback_melody is None:
        fallback_melody = buckets.get("other")
    if fallback_melody is None:
        fallback_melody = buckets.get("keys_pads")
    if fallback_melody is None and fallback_pad is not None:
        fallback_melody = _to_stereo_f64(fallback_pad)[:n_samples]

    pad_src = buckets.get("keys_pads")
    if pad_src is None and fallback_pad is not None:
        pad_src = _to_stereo_f64(fallback_pad)[:n_samples]
    if pad_src is None:
        pad_src = fallback_melody

    pump_pat = "boom-bap" if "sidechain_pump" in tech_set else "none"
    add_flutter = "tape_flutter" in tech_set
    stems_out: list[dict[str, Any]] = []

    def _emit(stem_id: str, name: str, role: str, fname: str, audio: np.ndarray) -> None:
        import soundfile as sf

        buf = apply_tape_flutter(audio, sr, 0.55, 0.42) if add_flutter else audio
        buf = fade_edges(buf, sr, 10.0, 16.0)
        wav = out_path / fname
        sf.write(str(wav), buf.astype(np.float32), sr, subtype="PCM_24")
        pk = float(np.max(np.abs(buf))) if buf.size else 0.0
        stems_out.append({
            "id": stem_id,
            "name": name,
            "role": role,
            "path": str(wav),
            "peak_dbfs": round(20.0 * math.log10(max(1e-12, pk)), 2),
        })

    if "reverse_pad_swells" in tech_set and pad_src is not None and actions.get("keys_pads") != "mute":
        rev_pad = create_reverse_swell(
            pad_src, sr=sr, bpm=bpm, mode="pad", chunk_beats=4.0, pump_pattern=pump_pat, target_rms_db=-22.5
        )
        _emit("reverse_pad_swells", "Reverse Pad Swells", "reverse_pad", "06_reverse_pad_swells.wav", rev_pad)

    if "reverse_guitar_swells" in tech_set and fallback_melody is not None and actions.get("guitars") != "mute":
        rev_gtr = create_reverse_swell(
            fallback_melody, sr=sr, bpm=bpm, mode="guitar", chunk_beats=4.0, pump_pattern=pump_pat, target_rms_db=-20.5
        )
        _emit("reverse_guitar_swells", "Reverse Guitar Swells", "reverse_guitar", "07_reverse_guitar_swells.wav", rev_gtr)

    if "guitar_chops" in tech_set and fallback_melody is not None and actions.get("guitars") not in ("keep", "mute"):
        chopped = chop_melodic_stem(
            fallback_melody,
            sr=sr,
            bpm=bpm,
            bars=bars,
            variation=variation_amount,
            reverse_turnarounds=True,
            target_rms_db=-16.5,
        )
        _emit("guitar_chops", "Sample-Flip Guitar", "guitar_chops", "08_sample_flip_guitar.wav", chopped)

    if "beat_shifted_layers" in tech_set and fallback_melody is not None and actions.get("guitars") not in ("keep", "mute"):
        shifted = make_beat_shifted_stereo_layer(
            fallback_melody, sr=sr, bpm=bpm, shift_beats_l=1.0, shift_beats_r=2.0, target_rms_db=-19.2
        )
        _emit("beat_shifted_layers", "Beat-Shifted Guitar L/R", "beat_shifted", "09_beat_shifted_guitar_lr.wav", shifted)

    vox_src = buckets.get("vocals")
    if "vocal_chops" in tech_set and vox_src is not None and actions.get("vocals") != "mute":
        vchop = make_vocal_chops(
            vox_src,
            sr=sr,
            bpm=bpm,
            bars=bars,
            sections=sections,
            variation=variation_amount,
            ratchet_buildups=("ratchet_buildups" in tech_set),
            target_rms_db=-18.0,
        )
        _emit("vocal_chops", "Vocal Sample Chops", "vocal_chops", "10_vocal_sample_chops.wav", vchop)

    return stems_out


def slice_stems_to_scenes(
    stems: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    bpm: float,
    sr: int,
    out_dir: str | Path,
    version_prefix: str = "R1",
) -> list[dict[str, Any]]:
    """Slice rendered remix stems on exact bar boundaries into Session View scene WAVs."""
    import soundfile as sf

    if not stems or not sections:
        return []
    scenes_root = Path(out_dir) / "scenes"
    scenes_root.mkdir(parents=True, exist_ok=True)
    bar_s = 4.0 * 60.0 / max(40.0, float(bpm))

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

    scenes_out: list[dict[str, Any]] = []
    for idx, sec in enumerate(sections, start=1):
        sb = max(1, int(sec.get("start_bar", 1)))
        eb = max(sb, int(sec.get("end_bar", sb + 3)))
        n_bars = eb - sb + 1
        s0 = int(round((sb - 1) * bar_s * sr))
        n_samp = max(256, int(round(n_bars * bar_s * sr)))
        sec_name = str(sec.get("name") or sec.get("role") or f"Section {idx}").strip()
        scene_label = f"{version_prefix} · {sec_name}"
        sec_dir = scenes_root / f"scene_{idx:02d}"
        sec_dir.mkdir(parents=True, exist_ok=True)

        clips: list[dict[str, Any]] = []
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
            clip_path = sec_dir / f"{st.get('id') or 'stem'}.wav"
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
