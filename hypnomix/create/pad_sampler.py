"""Live Clip-to-Pad Sampler Instrument Engine (Indie Folktronica / Tape / Micro-Sample Edition).

Turns any recorded audio clip, Looper slot, Session scene clip, or bounced MIDI track into
a playable 16-pad sampler instrument (C1–D#2, MIDI 36–51) formatted for HypnoMix Sampler
(`urn:hypnomix:sampler:zones`) and Push 3 live pad performance.

Every flavor selects the best 16 musical one-shot / 1-beat slices (snapped to zero-crossings,
click-free equal-power fades, level-matched, true-peak guarded at -1.0 dBTP) and applies a
distinct Bon Iver-inspired processing chain:
  - op1-varispeed   : OP-1 style rhythmic cuts, half/double-speed tape varispeed & reverses
  - messina-harmony : 715 Messina-style fused harmony chord stack + subtle tape grit
  - cavern-delay    : 33 GOD tempo-synced dotted-eighth ping-pong tape delay + cavern tail
  - broken-tape     : 10 dEAThbREasT hot-printed broken tape saturation + wow/flutter
  - micro-stutter   : iMi 1/16 & 1/32 rhythmic micro-stutter repeats + reverse lead-ins
  - clean-chops     : Pure, click-free 1-beat / one-shot slices with gentle analog sheen
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal as sp_signal

from hypnomix.create import audio as A

NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

PAD_FLAVORS: dict[str, dict[str, Any]] = {
    "op1-varispeed": {
        "id": "op1-varispeed",
        "name": "OP-1 Varispeed Chops",
        "short": "OP-1 Varispeed",
        "description": "Abrupt OP-1 cuts, half/double-speed tape flips, fifth shifts, and reverses (choke group 1).",
        "choke_group": 1,
        "accent": "#e0895d",
        "suggested_fx": ["HypnoBoard: 22 Over Soon Varispeed Lo-Fi"],
    },
    "messina-harmony": {
        "id": "messina-harmony",
        "name": "Choir Harmony Pads",
        "short": "Choir Pads",
        "description": "Fused 3-voice harmony chord stack per slice with warm tape grit and gentle top roll-off.",
        "choke_group": 0,
        "accent": "#5cc8d8",
        "suggested_fx": ["HypnoHarmony: Live Choir"],
    },
    "cavern-delay": {
        "id": "cavern-delay",
        "name": "33 GOD Delay & Cavern",
        "short": "Cavern Delay",
        "description": "Tempo-synced dotted-eighth ping-pong tape delay and shimmering cavernous diffusion tails.",
        "choke_group": 0,
        "accent": "#b69bf5",
        "suggested_fx": ["HypnoBoard: Shimmer Cavern"],
    },
    "broken-tape": {
        "id": "broken-tape",
        "name": "10 dEAThbREasT Broken Tape",
        "short": "Broken Tape",
        "description": "Hot-printed asymmetric tape saturation, pitch wow/flutter, low-end head bump, and transient smash.",
        "choke_group": 1,
        "accent": "#e87898",
        "suggested_fx": ["HypnoBoard: 10 dEAThbREasT Broken Tape"],
    },
    "micro-stutter": {
        "id": "micro-stutter",
        "name": "iMi Micro-Stutter Pads",
        "short": "Micro-Stutter",
        "description": "Rhythmic 1/16 and 1/32 micro-repeat stutters, reverse lead-ins, and octave flips (choke group 1).",
        "choke_group": 1,
        "accent": "#f0c365",
        "suggested_fx": ["HypnoBoard: iMi Granular Micro-Glitch"],
    },
    "clean-chops": {
        "id": "clean-chops",
        "name": "Pure 1-Beat Chops",
        "short": "Clean Chops",
        "description": "Clean, zero-crossed, level-matched 1-beat and one-shot slices straight from your clip.",
        "choke_group": 1,
        "accent": "#8ad27a",
        "suggested_fx": [],
    },
}


def list_pad_flavors() -> list[dict[str, Any]]:
    """Return ordered list of pad instrument flavor metadata."""
    return [dict(v) for v in PAD_FLAVORS.values()]


def _midi_note_name(note: int) -> str:
    n = max(0, min(127, int(note)))
    return f"{NOTE_NAMES[n % 12]}{(n // 12) - 2}"


def _slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(text or "clip")).strip("_").lower()
    return (s[:40] or "clip")


def _snap_zero_crossing(mono: np.ndarray, idx: int, sr: int, search_ms: float = 3.0) -> int:
    """Move idx slightly backward (preferred) or forward to the nearest zero crossing."""
    n = len(mono)
    if n < 4:
        return max(0, min(n - 1, idx))
    idx = max(0, min(n - 1, idx))
    win = max(8, int(sr * search_ms * 0.001))
    lo = max(1, idx - win)
    hi = min(n - 1, idx + max(4, win // 3))
    seg = mono[lo - 1 : hi + 1]
    # Zero crossings where sign changes
    crossings = np.where((seg[:-1] <= 0.0) & (seg[1:] > 0.0) | (seg[:-1] >= 0.0) & (seg[1:] < 0.0))[0]
    if crossings.size == 0:
        return idx
    abs_pos = crossings + lo
    best = abs_pos[int(np.argmin(np.abs(abs_pos - idx)))]
    return int(best)


def _apply_edge_fades(seg: np.ndarray, sr: int, fade_in_ms: float = 2.0, fade_out_ms: float = 6.0) -> np.ndarray:
    """Apply click-free equal-power fades to both ends of a (samples, channels) slice."""
    out = np.array(seg, dtype=np.float32, copy=True)
    n = out.shape[0]
    if n < 8:
        return out
    fi = min(n // 4, max(4, int(round(sr * fade_in_ms * 0.001))))
    fo = min(n // 3, max(8, int(round(sr * fade_out_ms * 0.001))))
    if fi > 1:
        curve = A.fade_curve(fi, "in").astype(np.float32)[:, None]
        out[:fi] *= curve
    if fo > 1:
        curve = A.fade_curve(fo, "out").astype(np.float32)[:, None]
        out[-fo:] *= curve
    return out


def _varispeed_resample(seg: np.ndarray, semitones: float) -> np.ndarray:
    """True tape varispeed (changes both pitch and speed like OP-1 / reel-to-reel) via cubic interp."""
    if abs(semitones) < 1e-3 or seg.shape[0] < 8:
        return seg.astype(np.float32, copy=True)
    ratio = float(2.0 ** (semitones / 12.0))
    n_in = seg.shape[0]
    n_out = max(64, int(round(n_in / ratio)))
    pos = np.linspace(0.0, max(0.0, n_in - 1.001), n_out, dtype=np.float64)
    out = A.frac_read(seg, pos).astype(np.float32)
    return out


def _pitch_layer_same_len(seg: np.ndarray, sr: int, semitones: float) -> np.ndarray:
    """Fast, click-free time-preserved pitch layer using overlap-add granular resampling (no external CLI)."""
    if abs(semitones) < 1e-3 or seg.shape[0] < 64:
        return seg.astype(np.float32, copy=True)
    n_in, ch = seg.shape
    ratio = float(2.0 ** (semitones / 12.0))
    grain = max(512, min(2048, int(sr * 0.042)))  # ~42ms Hann grains
    hop = grain // 4
    win = np.hanning(grain).astype(np.float32)[:, None]
    out = np.zeros((n_in, ch), dtype=np.float32)
    norm = np.zeros((n_in, 1), dtype=np.float32)

    for start in range(0, n_in, hop):
        end = min(n_in, start + grain)
        g_len = end - start
        if g_len < 32:
            break
        # Read from source at `ratio` speed centered around `start`
        src_pos = start + np.arange(g_len, dtype=np.float64) * ratio
        # Wrap gently inside slice if we run past the end
        src_pos = np.clip(src_pos, 0.0, max(0.0, n_in - 1.001))
        g_audio = A.frac_read(seg, src_pos).astype(np.float32)
        w = win[:g_len]
        out[start:end] += g_audio * w
        norm[start:end] += w

    out /= np.maximum(norm, 1e-4)
    return out


def _tape_saturate(seg: np.ndarray, sr: int, drive: float = 0.5, lpf_hz: float = 7500.0, bump_db: float = 1.5) -> np.ndarray:
    """Unity-small-signal asymmetric tape saturation + gentle analog HF warmth + head bump."""
    x = seg.astype(np.float32, copy=True)
    drv = 1.0 + 4.2 * max(0.0, min(1.0, float(drive)))
    bias = 0.14 * max(0.0, min(1.0, float(drive)))
    # Unity small-signal gain normalization (sech^2(bias * drv) * drv)
    sech = 1.0 / math.cosh(bias * drv)
    inv_g = 1.0 / max(1e-4, drv * sech * sech)
    b_off = math.tanh(bias * drv)
    y = (np.tanh((x + bias) * drv) - b_off) * inv_g

    # Remove any signal-dependent DC offset (25 Hz HPF)
    nyq = 0.5 * sr
    hp_sos = sp_signal.butter(1, min(0.45, 25.0 / nyq), btype="highpass", output="sos")
    y = sp_signal.sosfilt(hp_sos, y, axis=0).astype(np.float32)

    # Warm tape HF roll-off
    if lpf_hz > 100.0 and lpf_hz < nyq * 0.92:
        lp_sos = sp_signal.butter(2, lpf_hz / nyq, btype="lowpass", output="sos")
        y = sp_signal.sosfilt(lp_sos, y, axis=0).astype(np.float32)

    # Subtle 85 Hz tape head bump
    if bump_db > 0.1 and 85.0 < nyq * 0.5:
        b_sos = sp_signal.butter(2, [55.0 / nyq, 140.0 / nyq], btype="bandpass", output="sos")
        low_band = sp_signal.sosfilt(b_sos, y, axis=0).astype(np.float32)
        gain_add = (10.0 ** (bump_db / 20.0)) - 1.0
        y = y + low_band * gain_add

    return y.astype(np.float32)


def _apply_wow_flutter(seg: np.ndarray, sr: int, wow_cents: float = 8.0, flutter_cents: float = 2.5, seed: int = 0) -> np.ndarray:
    """Subtle pitch wobble (wow + flutter) via smooth fractional delay modulation."""
    n = seg.shape[0]
    if n < 64:
        return seg.astype(np.float32, copy=True)
    t = np.arange(n, dtype=np.float64) / sr
    ph1 = (seed * 1.37) % (2.0 * math.pi)
    ph2 = (seed * 2.91) % (2.0 * math.pi)
    # Convert cents deviation into cumulative sample offset
    cents = wow_cents * np.sin(2.0 * math.pi * 0.72 * t + ph1) + flutter_cents * np.sin(2.0 * math.pi * 8.4 * t + ph2)
    speed = 2.0 ** (cents / 1200.0)
    pos = np.cumsum(speed) - speed[0]
    pos = np.clip(pos, 0.0, max(0.0, n - 1.001))
    return A.frac_read(seg, pos).astype(np.float32)


def select_best_slices(
    y: np.ndarray,
    sr: int,
    *,
    bpm: float = 120.0,
    count: int = 16,
    beat_len: float = 1.0,
) -> list[tuple[int, int, str]]:
    """Select `count` musical, non-silent, well-spaced 1-beat / one-shot slices from `y`.

    Returns list of `(start_sample, end_sample, label)` sorted chronologically.
    """
    stereo = A.as_stereo(y).astype(np.float32)
    n_samples = stereo.shape[0]
    if n_samples < 128:
        return [(0, n_samples, "Hit 1")]

    mono = np.mean(stereo, axis=1)
    bpm = max(40.0, min(240.0, float(bpm or 120.0)))
    beat_samples = max(256, int(round(sr * (60.0 / bpm) * max(0.25, min(2.0, float(beat_len))))))
    min_slice = max(int(sr * 0.14), beat_samples // 4)
    max_slice = min(n_samples, max(beat_samples, int(sr * 0.25)))

    # 1. Gather onset candidates from audio.onset_slices + regular beat grid
    candidates: list[tuple[int, int]] = []
    try:
        raw_onsets = A.onset_slices(stereo, sr, min_ms=60, snap_ms=3)
    except Exception:
        raw_onsets = []

    for s, e in raw_onsets:
        if e - s < min_slice // 2:
            continue
        end = min(n_samples, max(s + min_slice, min(e, s + max_slice)))
        candidates.append((s, end))

    # Also add half-beat / 1-beat grid candidates so tonal/pad stems with soft attacks still yield 16 rich pads
    grid_step = max(min_slice, min(beat_samples // 2, max(256, n_samples // max(count * 2, 16))))
    for pos in range(0, max(1, n_samples - min_slice), grid_step):
        s = _snap_zero_crossing(mono, pos, sr, search_ms=3.0)
        e = min(n_samples, s + min(max_slice, max(min_slice, beat_samples)))
        if e - s >= min_slice // 2:
            candidates.append((s, e))

    # Deduplicate overlapping starts within 80 ms
    min_gap = max(int(sr * 0.08), min(beat_samples // 3, n_samples // max(count * 2, 16)))
    candidates.sort(key=lambda pair: pair[0])
    deduped: list[tuple[int, int]] = []
    for s, e in candidates:
        if not deduped or (s - deduped[-1][0]) >= min_gap:
            deduped.append((s, e))

    # Score each candidate: energy + attack contrast + spectral activity (penalize silence)
    global_rms = float(np.sqrt(np.mean(mono * mono)) + 1e-7)
    scored: list[tuple[float, int, int]] = []
    for s, e in deduped:
        seg = mono[s:e]
        if seg.size < 32:
            continue
        rms = float(np.sqrt(np.mean(seg * seg)))
        peak = float(np.max(np.abs(seg)))
        if peak < 1e-4 or rms < global_rms * 0.08:
            continue
        # Attack sharpness: first 25% RMS vs overall RMS
        head = seg[: max(16, seg.size // 4)]
        head_rms = float(np.sqrt(np.mean(head * head)))
        attack_bonus = min(2.0, head_rms / (rms + 1e-7))
        # High-frequency / harmonic richness proxy (zero-crossing rate diversity)
        zcr = float(np.mean(np.abs(np.diff(np.signbit(seg).astype(np.float32)))))
        richness = 1.0 - abs(zcr - 0.12) * 2.5
        score = (rms / global_rms) * 0.65 + attack_bonus * 0.30 + max(0.0, richness) * 0.25
        scored.append((score, s, e))

    # Pick top `count` slices with diversity across the timeline (stratified + best score)
    selected: list[tuple[int, int]] = []
    if len(scored) >= count:
        # Divide song into `count` zones and pick the highest-scoring candidate in each zone first,
        # then fill any empty zones from remaining highest-scoring candidates.
        scored_by_pos = sorted(scored, key=lambda x: x[1])
        zone_w = max(1.0, n_samples / float(count))
        used_starts: set[int] = set()
        for z in range(count):
            z_lo = z * zone_w
            z_hi = (z + 1) * zone_w
            in_zone = [item for item in scored_by_pos if z_lo <= item[1] < z_hi and item[1] not in used_starts]
            if in_zone:
                best = max(in_zone, key=lambda x: x[0])
                selected.append((best[1], best[2]))
                used_starts.add(best[1])
        if len(selected) < count:
            rest = sorted([item for item in scored if item[1] not in used_starts], key=lambda x: x[0], reverse=True)
            for item in rest:
                if len(selected) >= count:
                    break
                selected.append((item[1], item[2]))
                used_starts.add(item[1])
    else:
        selected = [(s, e) for _, s, e in scored]

    # If the clip is super short or sparse and we still have < count slices, subdivide evenly
    if len(selected) < count:
        step = max(64, n_samples // count)
        for i in range(count):
            if len(selected) >= count:
                break
            s = _snap_zero_crossing(mono, min(n_samples - 64, i * step), sr, search_ms=2.0)
            e = min(n_samples, s + max(step, min(beat_samples, n_samples - s)))
            if e <= s:
                s, e = 0, n_samples
            selected.append((s, e))

    selected.sort(key=lambda pair: pair[0])
    selected = selected[:count]
    out: list[tuple[int, int, str]] = []
    for idx, (s, e) in enumerate(selected):
        beat_pos = (s / float(sr)) * (bpm / 60.0)
        bar = int(beat_pos // 4) + 1
        beat = int(beat_pos % 4) + 1
        out.append((s, e, f"B{bar}.{beat}"))
    return out


def _process_pad(
    seg: np.ndarray,
    sr: int,
    *,
    flavor: str,
    pad_idx: int,
    bpm: float,
) -> tuple[np.ndarray, str, float]:
    """Apply a sampler flavor transformation to one slice.

    Returns `(processed_stereo, tag_label, suggested_pan)`.
    """
    x = A.as_stereo(seg).astype(np.float32)
    beat_s = 60.0 / max(40.0, min(240.0, float(bpm or 120.0)))

    if flavor == "op1-varispeed":
        # 16-pad OP-1 varispeed performance palette:
        # Row 1 (0..3): crisp normal chops
        # Row 2 (4..7): tape half-speed (-12 st) & -5 st warm varispeed
        # Row 3 (8..11): pitched-up (+7 st fifth / +12 st octave) OP-1 micro-hits
        # Row 4 (12..15): reversed & reversed-varispeed chops
        modes = [
            (0.0, False, "Chop"), (0.0, False, "Chop"), (0.0, False, "Chop"), (0.0, False, "Chop"),
            (-12.0, False, "-12v"), (-5.0, False, "-5v"), (-12.0, False, "-12v"), (-7.0, False, "-7v"),
            (7.0, False, "+7v"), (12.0, False, "+12v"), (5.0, False, "+5v"), (12.0, False, "+12v"),
            (0.0, True, "Rev"), (-12.0, True, "Rev-12"), (7.0, True, "Rev+7"), (0.0, True, "Rev"),
        ]
        st, rev, tag = modes[pad_idx % len(modes)]
        y = _varispeed_resample(x, st)
        if rev:
            y = y[::-1].copy()
        # Cap length to 2 beats so half-speed pads stay snappy for live playing
        max_len = int(sr * beat_s * 2.0)
        if y.shape[0] > max_len:
            y = y[:max_len]
        y = _tape_saturate(y, sr, drive=0.28, lpf_hz=11500.0, bump_db=1.0)
        y = _apply_edge_fades(y, sr, fade_in_ms=1.5, fade_out_ms=6.0)
        pan = (-0.25 if pad_idx % 2 == 0 else 0.25) if pad_idx >= 8 else 0.0
        return y, tag, pan

    if flavor == "messina-harmony":
        # Fused vocal-choir chord stack: blend root + harmonic intervals + warm tape grit
        voicings = [
            ((0.0, 7.0, 12.0), "5th+Oct"),
            ((0.0, 4.0, 7.0), "Maj"),
            ((0.0, 3.0, 7.0), "Min"),
            ((0.0, 7.0, 11.0), "Maj7"),
            ((-12.0, 0.0, 7.0), "Sub+5"),
            ((0.0, 5.0, 12.0), "Sus4"),
            ((0.0, 7.0, 14.0), "Add9"),
            ((-12.0, 0.0, 4.0), "Warm3"),
        ]
        intervals, tag = voicings[pad_idx % len(voicings)]
        n = x.shape[0]
        acc = np.zeros((n, 2), dtype=np.float32)
        weights = (0.58, 0.36, 0.28)
        pans = (0.0, -0.35, 0.35)
        for st, w, p in zip(intervals, weights, pans):
            layer = _pitch_layer_same_len(x, sr, st)
            lg = math.sqrt(0.5 * (1.0 - p))
            rg = math.sqrt(0.5 * (1.0 + p))
            acc[:, 0] += layer[:, 0] * (w * lg * 1.414)
            acc[:, 1] += layer[:, 1] * (w * rg * 1.414)
        y = _tape_saturate(acc, sr, drive=0.38, lpf_hz=7200.0, bump_db=1.8)
        y = _apply_edge_fades(y, sr, fade_in_ms=8.0, fade_out_ms=35.0)
        return y, f"Mes {tag}", 0.0

    if flavor == "cavern-delay":
        # 33 GOD dotted-eighth ping-pong tape delay + allpass cavern tail
        nyq = 0.5 * sr
        loop_sos = sp_signal.butter(2, min(0.45, 4200.0 / nyq), btype="lowpass", output="sos")
        dly_s = beat_s * (0.75 if pad_idx % 2 == 0 else 0.5)
        tail_len = min(int(sr * 2.4), x.shape[0] + int(sr * dly_s * 3.0))
        wet, _ = A.feedback_loop(
            x,
            sr,
            delay_s=dly_s,
            feedback=0.46,
            loop_sos=loop_sos,
            cross=0.85,
            length=tail_len,
            max_tail_s=2.0,
        )
        # Diffuse tail with two prime-length allpass stages for shimmering cavern feel
        ap1 = A.allpass_loop(wet, max(64, int(sr * 0.031)), 0.55)
        ap2 = A.allpass_loop(ap1, max(64, int(sr * 0.047)), 0.52)
        ap2 = _apply_edge_fades(ap2, sr, fade_in_ms=10.0, fade_out_ms=60.0)
        x_faded = _apply_edge_fades(x, sr, fade_in_ms=5.0, fade_out_ms=18.0)
        dry_pad = np.zeros_like(ap2)
        dry_pad[: x_faded.shape[0]] = x_faded
        y = dry_pad * 0.72 + ap2 * 0.34
        y = _apply_edge_fades(y, sr, fade_in_ms=4.0, fade_out_ms=65.0)
        pan = -0.3 if pad_idx % 2 == 0 else 0.3
        tag = "Dly 3/16" if pad_idx % 2 == 0 else "Dly 1/8"
        return y, tag, pan

    if flavor == "broken-tape":
        # 10 dEAThbREasT hot-printed broken tape + wow/flutter + punchy smash
        y = _apply_wow_flutter(x, sr, wow_cents=9.0 + (pad_idx % 4) * 2.5, flutter_cents=3.0, seed=pad_idx + 1)
        y = _tape_saturate(y, sr, drive=0.82, lpf_hz=5800.0, bump_db=3.2)
        y = A.soft_limit(y * 1.25, thresh=0.72, ceiling=0.95).astype(np.float32)
        y = _apply_edge_fades(y, sr, fade_in_ms=1.5, fade_out_ms=12.0)
        return y, "TapeHit", 0.0

    if flavor == "micro-stutter":
        # iMi rhythmic 1/16 & 1/32 micro-stutters + reverse lead-ins
        sub_div = 4 if pad_idx % 3 == 0 else (8 if pad_idx % 3 == 1 else 6)
        grain_n = max(int(sr * 0.035), min(x.shape[0], int(round(sr * beat_s / (sub_div * 0.5)))))
        repeats = 4 if sub_div == 4 else (6 if sub_div == 8 else 3)
        chunk = x[:grain_n].copy()
        if pad_idx % 4 == 3:
            chunk = chunk[::-1].copy()
        chunk = _apply_edge_fades(chunk, sr, fade_in_ms=1.5, fade_out_ms=3.5)
        parts = []
        for r in range(repeats):
            decay = 1.0 - 0.14 * r
            part = chunk * decay
            if pad_idx >= 12 and r == repeats - 1:
                part = _varispeed_resample(part, 12.0)
                part = _apply_edge_fades(part, sr, fade_in_ms=1.0, fade_out_ms=3.0)
            parts.append(part)
        y = np.concatenate(parts, axis=0)
        y = _tape_saturate(y, sr, drive=0.22, lpf_hz=12500.0, bump_db=0.8)
        y = _apply_edge_fades(y, sr, fade_in_ms=1.0, fade_out_ms=8.0)
        pan = ((pad_idx % 4) - 1.5) * 0.25
        tag = f"Stut 1/{sub_div * 4}" if pad_idx % 4 != 3 else "RevStut"
        return y, tag, pan

    # Default: clean-chops
    y = _apply_edge_fades(x, sr, fade_in_ms=2.0, fade_out_ms=10.0)
    return y, "Chop", 0.0


def build_pad_instrument(
    source_path: str | Path,
    out_dir: str | Path,
    *,
    flavor: str = "op1-varispeed",
    bpm: float = 120.0,
    count: int = 16,
    base_note: int = 36,
    clip_name: str = "",
) -> dict[str, Any]:
    """Slice `source_path` into a 16-pad sampler instrument inside `out_dir`.

    Writes `pad_01.wav .. pad_16.wav` and returns a manifest containing:
      - `flavor`, `flavorName`, `trackName`, `bpm`, `sr`, `chokeGroup`, `suggestedFx`
      - `pads`: list of 16 pad dicts (`note`, `label`, `name`, `path`, `startSec`, `endSec`, `gainDb`, `pan`, `tuneCents`, `chokeGroup`)
      - `zonesText`: exact 14-field pipe-delimited string for `urn:hypnomix:sampler:zones`
    """
    src = Path(source_path)
    if not src.is_file():
        raise FileNotFoundError(f"Source audio file not found: {src}")

    fl_key = str(flavor or "op1-varispeed").strip().lower()
    if fl_key not in PAD_FLAVORS:
        raise ValueError(f"Unknown pad flavor '{fl_key}'. Valid: {', '.join(PAD_FLAVORS)}")
    fl_meta = PAD_FLAVORS[fl_key]

    y, sr = A.load(src, dtype=np.float32)
    stereo = A.as_stereo(y).astype(np.float32)
    ref_rms = float(np.sqrt(np.mean(stereo * stereo)))
    if not math.isfinite(ref_rms) or ref_rms < 1e-3:
        raise ValueError("Source audio is silent or below -60 dBFS; record audio before slicing to pads.")

    bpm_f = float(bpm) if bpm is not None else 120.0
    bpm_clamped = max(40.0, min(240.0, bpm_f if math.isfinite(bpm_f) else 120.0))
    count = max(4, min(16, int(count)))
    base_note_clamped = max(0, min(127 - count + 1, int(base_note)))
    slices = select_best_slices(stereo, sr, bpm=bpm_clamped, count=count)

    clip_label = str(clip_name or src.stem).strip() or "Clip"
    dest = Path(out_dir) / f"{_slug(clip_label)}_{fl_key}"
    dest.mkdir(parents=True, exist_ok=True)

    # Target RMS across pads so every pad hits with balanced live volume
    target_rms = max(0.06, min(0.22, ref_rms * 1.15))

    pads: list[dict[str, Any]] = []
    zone_lines: list[str] = []
    choke = int(fl_meta["choke_group"])

    for idx, (s, e, pos_lbl) in enumerate(slices):
        note = base_note_clamped + idx
        raw_seg = stereo[s:e]
        proc, tag, pan = _process_pad(raw_seg, sr, flavor=fl_key, pad_idx=idx, bpm=bpm_clamped)

        # Level-match pad RMS cleanly (bounded to +/-12 dB) + true-peak guard at -1.0 dBTP
        pad_rms = float(np.sqrt(np.mean(proc * proc)) + 1e-7)
        gain = max(0.25, min(4.0, target_rms / pad_rms))
        proc = (proc * gain).astype(np.float32)
        proc = A.peak_guard(proc, ceiling_db=-1.0, sr=sr).astype(np.float32)

        pad_file = dest / f"pad_{idx + 1:02d}_{_slug(tag)}.wav"
        A.save(pad_file, proc, sr, bits=24, overwrite=True)

        pad_name = f"{tag} ({pos_lbl})"
        pads.append({
            "index": idx,
            "note": note,
            "label": _midi_note_name(note),
            "name": pad_name,
            "path": str(pad_file),
            "startSec": round(s / float(sr), 4),
            "endSec": round(e / float(sr), 4),
            "durationSec": round(proc.shape[0] / float(sr), 4),
            "gainDb": 0.0,
            "pan": round(float(pan), 3),
            "tuneCents": 0.0,
            "chokeGroup": choke,
        })
        # Exact 14-field hx-sampler zone format:
        # path|lo_key|hi_key|root_key|lo_vel|hi_vel|rr_group|rr_idx|gain_db|pan|tune_cents|start|end|loop
        zone_lines.append(
            f"{pad_file}|{note}|{note}|{note}|0|127|0|0|0.0|{pan:.3f}|0.0|0.0|1.0|0"
        )

    track_name = f"{clip_label} · {fl_meta['short']}"
    return {
        "ok": True,
        "flavor": fl_key,
        "flavorName": fl_meta["name"],
        "shortName": fl_meta["short"],
        "description": fl_meta["description"],
        "trackName": track_name,
        "sourcePath": str(src),
        "outDir": str(dest),
        "bpm": round(bpm_clamped, 2),
        "sr": int(sr),
        "baseNote": base_note_clamped,
        "chokeGroup": choke,
        "suggestedFx": list(fl_meta["suggested_fx"]),
        "pads": pads,
        "zonesText": "\n".join(zone_lines),
    }


def render_demo_sequence(
    manifest: dict[str, Any],
    out_path: str | Path,
    *,
    bpm: float | None = None,
    bars: int = 4,
) -> Path:
    """Render a rhythmic 4-bar live pad performance audition WAV from a pad instrument manifest."""
    pads = manifest.get("pads") or []
    if not pads:
        raise ValueError("Manifest contains no pads")
    sr = int(manifest.get("sr") or 48000)
    tempo = float(bpm or manifest.get("bpm") or 120.0)
    tempo = tempo if math.isfinite(tempo) else 120.0
    beat_s = 60.0 / max(40.0, min(240.0, tempo))
    total_samples = int(round(bars * 4 * beat_s * sr)) + int(sr * 1.0)
    buf = np.zeros((total_samples, 2), dtype=np.float32)

    # Load pad buffers once
    loaded = [A.as_stereo(A.load(p["path"], sr=sr, dtype=np.float32)[0]) for p in pads]
    choke = int(manifest.get("chokeGroup") or 0)

    # Syncopated Bon Iver-style 16th-note pad performance pattern across all 16 pads
    # (beat_offset, pad_index, velocity_gain)
    pattern = [
        (0.0, 0, 1.0), (0.75, 4, 0.85), (1.5, 1, 0.92), (2.0, 8, 0.90),
        (2.75, 12, 0.82), (3.5, 5, 0.88),
        (4.0, 2, 1.0), (4.5, 9, 0.78), (5.25, 6, 0.92), (6.0, 13, 0.86),
        (6.75, 3, 0.85), (7.5, 10, 0.90),
        (8.0, 1, 0.98), (8.75, 7, 0.86), (9.5, 14, 0.88), (10.0, 11, 0.92),
        (10.75, 4, 0.82), (11.25, 15, 0.88),
        (12.0, 0, 1.0), (12.75, 8, 0.88), (13.5, 5, 0.90), (14.0, 12, 0.92),
        (14.75, 15, 0.86), (15.5, 6, 0.80),
    ]
    events = [(b, idx % len(loaded), vel) for b, idx, vel in pattern if b < bars * 4]

    for i, (b, pidx, vel) in enumerate(events):
        pos = int(round(b * beat_s * sr))
        seg = loaded[pidx]
        if choke > 0 and i + 1 < len(events):
            next_pos = int(round(events[i + 1][0] * beat_s * sr))
            max_n = max(64, next_pos - pos + int(sr * 0.008))
            if seg.shape[0] > max_n:
                seg = _apply_edge_fades(seg[:max_n], sr, fade_in_ms=1.0, fade_out_ms=6.0)
        A.place(buf, seg, pos, fade_in=0, fade_out=0, gain=vel)

    buf = A.peak_guard(buf, ceiling_db=-1.0, sr=sr).astype(np.float32)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    return A.save(out, buf, sr, bits=24, overwrite=True)
