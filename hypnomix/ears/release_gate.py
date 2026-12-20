#!/usr/bin/env python3
"""10-Check Pre-Delivery Audio QA Release Gate for HypnoDAW & HypnoMix.

Deterministic, fast, dependency-clean pre-delivery audio QA gate combining
technical integrity, BS.1770 loudness/dynamics, tonal corridor, fast-release
compressor flutter, stereo/mono compatibility, vocal-to-backing SNR / bare-acapella
dropout protection, and intro/outro fade preservation.

Python API:
    from hypnomix.ears.release_gate import evaluate_audio_release_gate
    report = evaluate_audio_release_gate(
        audio_path,
        reference_path=None,
        vocal_stem_path=None,
        backing_stem_path=None,
        profile="master",
        expected_duration_s=None,
    )

CLI:
    python -m hypnomix.ears.release_gate render.wav [--reference orig.wav] \
        [--vocal-stem vox.wav] [--backing-stem band.wav] \
        [--profile master|premaster|remix|import] [--expected-duration 180.0] [--json]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, hilbert, resample_poly, sosfilt

VALID_PROFILES = ("master", "premaster", "remix", "import")
SAME_LENGTH_PROFILES = ("master", "premaster", "import")
NON_LOOP_PROFILES = ("master", "premaster", "remix")

PROFILE_CONFIG: Dict[str, Dict[str, float]] = {
    "master": {
        "true_peak_max_dbtp": -0.5,
        "lufs_min": -14.5,
        "lufs_max": -8.5,
        "crest_min_db": 8.5,
        "low_crest_min_db": 6.5,
    },
    "remix": {
        "true_peak_max_dbtp": -0.5,
        "lufs_min": -14.5,
        "lufs_max": -8.5,
        "crest_min_db": 8.5,
        "low_crest_min_db": 6.5,
    },
    "premaster": {
        "true_peak_max_dbtp": -1.0,
        "lufs_min": -22.0,
        "lufs_max": -12.0,
        "crest_min_db": 11.5,
        "low_crest_min_db": 6.5,
    },
    "import": {
        "true_peak_max_dbtp": 0.0,
        "lufs_min": -36.0,
        "lufs_max": -5.0,
        "crest_min_db": 6.0,
        "low_crest_min_db": 5.0,
    },
}

TONAL_BANDS: Dict[str, Tuple[float, float]] = {
    "sub_bass_35_120": (35.0, 120.0),
    "upper_bass_120_250": (120.0, 250.0),
    "low_mid_mud_250_500": (250.0, 500.0),
    "mid_ref_500_2000": (500.0, 2000.0),
    "harshness_2500_5500": (2500.0, 5500.0),
    "air_hiss_7000_14000": (7000.0, 14000.0),
}

EPS = 1e-12


def _lin_to_db(val: float, floor_db: float = -120.0) -> float:
    if val <= 0.0 or not np.isfinite(val):
        return floor_db
    return float(max(floor_db, 20.0 * np.log10(val)))


def _pow_to_db(val: float, floor_db: float = -120.0) -> float:
    if val <= 0.0 or not np.isfinite(val):
        return floor_db
    return float(max(floor_db, 10.0 * np.log10(val)))


def _read_audio(path: Union[str, Path]) -> Tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype="float64", always_2d=True)
    return data, int(sr)


def _frame_rms_dbfs(data: np.ndarray, sr: int, frame_s: float = 0.05) -> Tuple[np.ndarray, np.ndarray]:
    """Non-overlapping block RMS in dBFS across all channels, returning (times_s, rms_dbfs)."""
    n = len(data)
    step = max(1, int(round(frame_s * sr)))
    n_frames = n // step
    if n_frames == 0:
        rms = float(np.sqrt(np.mean(data ** 2))) if n > 0 else 0.0
        return np.array([0.0]), np.array([_lin_to_db(rms)])
    trimmed = data[: n_frames * step]
    blocks = trimmed.reshape(n_frames, step, data.shape[1])
    ms = np.mean(blocks ** 2, axis=(1, 2))
    db = np.where(ms > 1e-12, 10.0 * np.log10(np.maximum(ms, 1e-12)), -120.0)
    times = (np.arange(n_frames) + 0.5) * (step / sr)
    return times, db


def _sliding_window_rms_dbfs(
    data: np.ndarray, sr: int, win_s: float, hop_s: float
) -> Tuple[np.ndarray, np.ndarray]:
    """Sliding-window RMS in dBFS returning (window_start_times_s, rms_dbfs)."""
    n = len(data)
    win = max(1, int(round(win_s * sr)))
    hop = max(1, int(round(hop_s * sr)))
    if n < win:
        ms = float(np.mean(data ** 2)) if n > 0 else 0.0
        return np.array([0.0]), np.array([_pow_to_db(ms)])
    inst_ms = np.mean(data ** 2, axis=1)
    csum = np.concatenate(([0.0], np.cumsum(inst_ms, dtype=np.float64)))
    starts = np.arange(0, n - win + 1, hop)
    win_ms = (csum[starts + win] - csum[starts]) / float(win)
    db = np.where(win_ms > 1e-12, 10.0 * np.log10(np.maximum(win_ms, 1e-12)), -120.0)
    return starts / float(sr), db


def _integrated_lufs(data: np.ndarray, sr: int) -> float:
    if len(data) == 0:
        return -120.0
    if len(data) <= int(0.42 * sr):
        ms = float(np.sum(np.mean(data ** 2, axis=0)))
        return float(-0.691 + _pow_to_db(ms))
    meter = pyln.Meter(sr)
    val = float(meter.integrated_loudness(data))
    return val if np.isfinite(val) else -120.0


def _k_weight_signal(data: np.ndarray, sr: int) -> np.ndarray:
    """Approximate BS.1770 K-weighting (38 Hz high-pass + ~1.7 kHz +4 dB high-shelf boost)."""
    if len(data) < 32:
        return data
    sos_hp = butter(2, min(38.0, 0.4 * sr), btype="highpass", fs=sr, output="sos")
    hp = sosfilt(sos_hp, data, axis=0)
    if sr > 4000:
        sos_hf = butter(2, min(1680.0, 0.45 * sr), btype="highpass", fs=sr, output="sos")
        hf = sosfilt(sos_hf, hp, axis=0)
        # +4 dB shelf approximation: add ~0.585x high-passed shelf component
        return hp + 0.585 * hf
    return hp


def _short_term_1s_lufs(data: np.ndarray, sr: int) -> Tuple[np.ndarray, np.ndarray]:
    """1.0s window / 1.0s hop BS.1770 K-weighted short-term loudness envelope."""
    kw = _k_weight_signal(data, sr)
    n = len(kw)
    win = max(1, sr)
    hop = max(1, sr)
    if n < win:
        ch_sum = float(np.sum(np.mean(kw ** 2, axis=0))) if n > 0 else 0.0
        return np.array([0.0]), np.array([-0.691 + _pow_to_db(ch_sum)])
    starts = np.arange(0, n - win + 1, hop)
    # Channel-summed mean square per 1.0s window (L + R equal weights per BS.1770)
    if kw.shape[1] >= 2:
        inst_power = kw[:, 0] ** 2 + kw[:, 1] ** 2
    else:
        inst_power = kw[:, 0] ** 2
    csum = np.concatenate(([0.0], np.cumsum(inst_power, dtype=np.float64)))
    win_pow = (csum[starts + win] - csum[starts]) / float(win)
    lufs = np.where(win_pow > 1e-12, -0.691 + 10.0 * np.log10(np.maximum(win_pow, 1e-12)), -120.0)
    return starts / float(sr), lufs


def _detect_clicks_per_channel(data: np.ndarray, sr: int) -> Tuple[int, List[float]]:
    """ears/clicks.py 2nd-derivative discontinuity spike detector run per channel."""
    if len(data) < 8:
        return 0, []
    win = max(3, int(0.01 * sr))
    min_sep = int(0.005 * sr)
    events: List[Tuple[int, float]] = []
    for ch in range(data.shape[1]):
        y = data[:, ch]
        d2 = np.abs(np.diff(y, 2))
        loc = np.sqrt(np.maximum(0.0, uniform_filter1d(d2 ** 2, win))) + 1e-6
        score = d2 / loc
        hits = np.flatnonzero((score > 12.0) & (d2 > 0.02))
        for idx in hits:
            events.append((int(idx), float(d2[idx])))
    if not events:
        return 0, []
    events.sort(key=lambda e: e[0])
    merged: List[List[float]] = []
    for idx, amp in events:
        if not merged or (idx - merged[-1][0]) > min_sep:
            merged.append([float(idx), amp])
        elif amp > merged[-1][1]:
            merged[-1][1] = amp
    merged.sort(key=lambda e: -e[1])
    worst_times = [round(e[0] / float(sr), 3) for e in merged[:8]]
    return len(merged), worst_times


def _count_clipped_runs(data: np.ndarray, threshold: float = 0.9999, min_run: int = 3) -> Tuple[int, int]:
    """Count runs of >= min_run consecutive full-scale (>= threshold) samples across channels."""
    if len(data) == 0:
        return 0, 0
    total_runs = 0
    max_run = 0
    for ch in range(data.shape[1]):
        mask = np.abs(data[:, ch]) >= threshold
        if not np.any(mask):
            continue
        padded = np.concatenate(([False], mask, [False]))
        diffs = np.diff(padded.astype(np.int8))
        starts = np.flatnonzero(diffs == 1)
        ends = np.flatnonzero(diffs == -1)
        lengths = ends - starts
        severe = lengths[lengths >= min_run]
        total_runs += int(len(severe))
        if len(lengths) > 0:
            max_run = max(max_run, int(np.max(lengths)))
    return total_runs, max_run


def _compute_true_peak_dbtp(data: np.ndarray) -> float:
    """4x polyphase oversampled True Peak per ITU-R BS.1770-4."""
    if len(data) == 0:
        return -120.0
    oversampled = resample_poly(data, 4, 1, axis=0)
    peak = float(np.max(np.abs(oversampled)))
    return _lin_to_db(peak)


def _make_check(
    check_id: int,
    name: str,
    title: str,
    ok: bool,
    reasons: Optional[List[str]] = None,
    warnings: Optional[List[str]] = None,
    metrics: Optional[Dict[str, Any]] = None,
    skipped: bool = False,
) -> Dict[str, Any]:
    return {
        "id": check_id,
        "name": name,
        "title": title,
        "ok": bool(ok),
        "skipped": bool(skipped),
        "reasons": list(reasons or []),
        "warnings": list(warnings or []),
        "metrics": dict(metrics or {}),
    }


def _check_1_sample_rate_and_duration(
    data: np.ndarray,
    sr: int,
    profile: str,
    expected_duration_s: Optional[float],
    ref_data: Optional[np.ndarray],
    ref_sr: Optional[int],
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []
    frames = int(len(data))
    duration_s = float(frames / sr) if sr > 0 else 0.0
    ref_duration_s = float(len(ref_data) / ref_sr) if (ref_data is not None and ref_sr) else None

    if frames <= 0:
        reasons.append("Audio contains zero sample frames.")
    elif duration_s < 0.25:
        reasons.append(f"Audio duration ({duration_s:.3f}s) is truncated below 0.25s minimum.")

    if sr not in (44100, 48000):
        reasons.append(f"Unexpected sample rate {sr} Hz (expected 44100 or 48000 Hz).")

    if ref_sr is not None and sr != ref_sr:
        reasons.append(
            f"Sample-rate mismatch vs reference ({sr} Hz vs {ref_sr} Hz) — "
            "indicates potential 44.1/48 kHz pitch/speed detuning."
        )

    if expected_duration_s is not None:
        diff = duration_s - float(expected_duration_s)
        if abs(diff) > 2.5:
            reasons.append(
                f"Duration {duration_s:.2f}s differs from expected {float(expected_duration_s):.2f}s "
                f"by {diff:+.2f}s (tolerance ±2.5s)."
            )
    elif ref_duration_s is not None:
        diff = duration_s - ref_duration_s
        ratio = duration_s / max(ref_duration_s, EPS)
        if abs(ratio - (48000.0 / 44100.0)) < 0.004 or abs(ratio - (44100.0 / 48000.0)) < 0.004:
            warnings.append(
                f"Duration ratio vs reference ({ratio:.5f}) matches 48k/44.1k clock stretch ratio."
            )
        if abs(diff) > 2.5:
            msg = (
                f"Duration {duration_s:.2f}s differs from reference {ref_duration_s:.2f}s "
                f"by {diff:+.2f}s (tolerance ±2.5s)."
            )
            if profile in SAME_LENGTH_PROFILES:
                reasons.append(msg)
            else:
                warnings.append(msg)

    return _make_check(
        1,
        "sample_rate_and_duration",
        "Sample-Rate & Duration / Truncation Check",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "sr": sr,
            "frames": frames,
            "channels": int(data.shape[1]) if data.ndim == 2 else 0,
            "duration_s": round(duration_s, 3),
            "expected_duration_s": round(float(expected_duration_s), 3) if expected_duration_s is not None else None,
            "reference_sr": ref_sr,
            "reference_duration_s": round(ref_duration_s, 3) if ref_duration_s is not None else None,
        },
    )


def _measure_leading_trailing_silence(data: np.ndarray, sr: int, threshold_db: float = -55.0) -> Tuple[float, float]:
    if len(data) == 0 or sr <= 0:
        return 0.0, 0.0
    frame_s = 0.05
    _, db = _frame_rms_dbfs(data, sr, frame_s=frame_s)
    active = np.flatnonzero(db >= threshold_db)
    total_s = len(data) / float(sr)
    if len(active) == 0:
        return total_s, total_s
    lead_s = float(active[0]) * frame_s
    trail_s = max(0.0, total_s - float(active[-1] + 1) * frame_s)
    return lead_s, trail_s


def _find_mid_song_blackouts(
    data: np.ndarray,
    sr: int,
    threshold_db: float = -55.0,
    min_window_s: float = 1.5,
) -> List[Tuple[float, float, float]]:
    """Find sliding >= 1.5s windows < -55 dBFS inside active body [10%..88%]."""
    duration_s = len(data) / float(sr) if sr > 0 else 0.0
    body_start_s = 0.10 * duration_s
    body_end_s = 0.88 * duration_s
    if body_end_s - body_start_s < min_window_s:
        return []

    starts_s, win_db = _sliding_window_rms_dbfs(data, sr, win_s=min_window_s, hop_s=0.05)
    ends_s = starts_s + min_window_s
    in_body = (starts_s >= body_start_s - 1e-6) & (ends_s <= body_end_s + 1e-6)
    silent_mask = in_body & (win_db < threshold_db)
    idxs = np.flatnonzero(silent_mask)
    if len(idxs) == 0:
        return []

    spans: List[Tuple[float, float, float]] = []
    run_start = idxs[0]
    prev = idxs[0]
    min_db = float(win_db[idxs[0]])
    for idx in idxs[1:]:
        if idx == prev + 1:
            min_db = min(min_db, float(win_db[idx]))
            prev = idx
        else:
            spans.append((float(starts_s[run_start]), float(ends_s[prev]), min_db))
            run_start = idx
            prev = idx
            min_db = float(win_db[idx])
    spans.append((float(starts_s[run_start]), float(ends_s[prev]), min_db))
    return spans


def _check_2_silence_and_automation_mutes(
    data: np.ndarray,
    sr: int,
    ref_data: Optional[np.ndarray],
    ref_sr: Optional[int],
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []

    lead_s, trail_s = _measure_leading_trailing_silence(data, sr, threshold_db=-55.0)
    ref_lead_s, ref_trail_s = (None, None)
    if ref_data is not None and ref_sr:
        ref_lead_s, ref_trail_s = _measure_leading_trailing_silence(ref_data, ref_sr, threshold_db=-55.0)

    lead_limit = max(4.0, (ref_lead_s + 1.0) if ref_lead_s is not None else 4.0)
    trail_limit = max(6.0, (ref_trail_s + 1.5) if ref_trail_s is not None else 6.0)

    if lead_s > lead_limit:
        reasons.append(
            f"Dead leading silence / bar-offset of {lead_s:.2f}s exceeds {lead_limit:.2f}s limit (< -55 dBFS)."
        )
    if trail_s > trail_limit:
        reasons.append(
            f"Dead trailing silence of {trail_s:.2f}s exceeds {trail_limit:.2f}s limit (< -55 dBFS)."
        )

    blackouts = _find_mid_song_blackouts(data, sr, threshold_db=-55.0, min_window_s=1.5)
    unmatched_blackouts: List[Dict[str, float]] = []

    ref_win_starts = None
    ref_win_db = None
    if ref_data is not None and ref_sr and len(blackouts) > 0:
        ref_win_starts, ref_win_db = _sliding_window_rms_dbfs(ref_data, ref_sr, win_s=1.5, hop_s=0.05)

    for b_start, b_end, b_min_db in blackouts:
        matched_in_ref = False
        if ref_win_starts is not None and ref_win_db is not None:
            overlap = (ref_win_starts >= b_start - 0.75) & ((ref_win_starts + 1.5) <= b_end + 0.75)
            if np.any(overlap) and float(np.min(ref_win_db[overlap])) < -52.0:
                matched_in_ref = True
        if not matched_in_ref:
            unmatched_blackouts.append(
                {
                    "start_s": round(b_start, 3),
                    "end_s": round(b_end, 3),
                    "duration_s": round(b_end - b_start, 3),
                    "min_dbfs": round(b_min_db, 2),
                }
            )
            reasons.append(
                f"Mid-song automation-mute blackout ({b_min_db:.1f} dBFS < -55 dBFS) from "
                f"{b_start:.2f}s to {b_end:.2f}s ({b_end - b_start:.2f}s) inside active body [10%..88%]."
            )

    return _make_check(
        2,
        "silence_and_automation_mutes",
        "Dead Silence, Bar-Offset & Mid-Song -55 dBFS Automation-Mute Check",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "leading_silence_s": round(lead_s, 3),
            "trailing_silence_s": round(trail_s, 3),
            "reference_leading_silence_s": round(ref_lead_s, 3) if ref_lead_s is not None else None,
            "reference_trailing_silence_s": round(ref_trail_s, 3) if ref_trail_s is not None else None,
            "mid_song_blackouts": unmatched_blackouts,
        },
    )


def _check_3_clicks_clipping_and_true_peak(
    raw_data: np.ndarray,
    clean_data: np.ndarray,
    sr: int,
    profile: str,
) -> Tuple[Dict[str, Any], float, float]:
    reasons: List[str] = []
    warnings: List[str] = []

    non_finite_count = int(raw_data.size - np.count_nonzero(np.isfinite(raw_data)))
    if non_finite_count > 0:
        reasons.append(f"Detected {non_finite_count} NaN/Inf non-finite audio samples.")

    clipped_runs, max_clip_run = _count_clipped_runs(clean_data, threshold=0.9999, min_run=3)
    if clipped_runs > 0:
        reasons.append(
            f"Detected {clipped_runs} digital full-scale clipping run(s) (>= 3 consecutive samples >= 0.9999; "
            f"longest run {max_clip_run} samples)."
        )

    click_count, click_times = _detect_clicks_per_channel(clean_data, sr)
    if click_count > 0:
        reasons.append(
            f"Detected {click_count} isolated 2nd-derivative discontinuity click spike(s) "
            f"(worst at {click_times}s)."
        )

    sample_peak_dbfs = _lin_to_db(float(np.max(np.abs(clean_data))) if len(clean_data) > 0 else 0.0)
    true_peak_dbtp = _compute_true_peak_dbtp(clean_data)
    tp_ceiling = PROFILE_CONFIG[profile]["true_peak_max_dbtp"]
    if true_peak_dbtp > tp_ceiling:
        reasons.append(
            f"True Peak {true_peak_dbtp:.2f} dBTP exceeds '{profile}' ceiling of {tp_ceiling:.2f} dBTP."
        )

    check = _make_check(
        3,
        "clicks_clipping_and_true_peak",
        "Clicks, NaNs/Infs & True-Peak / Full-Scale Clipping Gate",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "non_finite_samples": non_finite_count,
            "clipped_runs_ge3": clipped_runs,
            "max_clipped_run_samples": max_clip_run,
            "click_count": click_count,
            "worst_click_times_s": click_times,
            "sample_peak_dbfs": round(sample_peak_dbfs, 2),
            "true_peak_dbtp": round(true_peak_dbtp, 2),
            "true_peak_ceiling_dbtp": tp_ceiling,
        },
    )
    return check, sample_peak_dbfs, true_peak_dbtp


def _active_crest_factor_db(signal_1d: np.ndarray, data_for_peak: np.ndarray, sr: int) -> float:
    """Crest factor (peak / active RMS) in dB so silent tails cannot artificially inflate dynamics."""
    if len(signal_1d) == 0:
        return 0.0
    peak = float(np.max(np.abs(data_for_peak)))
    if peak <= EPS:
        return 0.0
    step = max(1, int(0.05 * sr))
    n_blocks = len(signal_1d) // step
    if n_blocks >= 2:
        blocks = signal_1d[: n_blocks * step].reshape(n_blocks, step)
        b_ms = np.mean(blocks ** 2, axis=1)
        b_db = np.where(b_ms > 1e-12, 10.0 * np.log10(np.maximum(b_ms, 1e-12)), -120.0)
        max_b_db = float(np.max(b_db))
        active = b_ms[b_db >= max(-55.0, max_b_db - 30.0)]
        rms = float(np.sqrt(np.mean(active))) if len(active) > 0 else float(np.sqrt(np.mean(signal_1d ** 2)))
    else:
        rms = float(np.sqrt(np.mean(signal_1d ** 2)))
    return float(20.0 * np.log10(max(peak, EPS) / max(rms, EPS)))


def _check_4_loudness_and_crest(
    data: np.ndarray,
    mono: np.ndarray,
    sr: int,
    profile: str,
) -> Tuple[Dict[str, Any], float, float, float]:
    reasons: List[str] = []
    warnings: List[str] = []
    cfg = PROFILE_CONFIG[profile]

    integrated_lufs = _integrated_lufs(data, sr)
    crest_db = _active_crest_factor_db(mono, data, sr)

    if len(mono) >= 32 and sr > 500:
        sos_lp200 = butter(4, min(200.0, 0.45 * sr), btype="lowpass", fs=sr, output="sos")
        low_mono = sosfilt(sos_lp200, mono)
        low_crest_db = _active_crest_factor_db(low_mono, low_mono, sr)
    else:
        low_crest_db = 0.0

    if integrated_lufs < cfg["lufs_min"] or integrated_lufs > cfg["lufs_max"]:
        reasons.append(
            f"Integrated loudness {integrated_lufs:.2f} LUFS is outside '{profile}' target "
            f"[{cfg['lufs_min']:.1f}, {cfg['lufs_max']:.1f}] LUFS."
        )

    if crest_db < cfg["crest_min_db"]:
        reasons.append(
            f"Global crest factor {crest_db:.2f} dB is below '{profile}' minimum "
            f"{cfg['crest_min_db']:.1f} dB (over-compressed / crushed transients)."
        )

    if low_crest_db < cfg["low_crest_min_db"]:
        reasons.append(
            f"Low-end (< 200 Hz) crest factor {low_crest_db:.2f} dB is below "
            f"{cfg['low_crest_min_db']:.1f} dB minimum."
        )

    check = _make_check(
        4,
        "loudness_and_crest",
        "Loudness & Dynamic Crest / Low-End Crest Gate",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "integrated_lufs": round(integrated_lufs, 2),
            "target_lufs_range": [cfg["lufs_min"], cfg["lufs_max"]],
            "crest_factor_db": round(crest_db, 2),
            "min_crest_factor_db": cfg["crest_min_db"],
            "low_end_crest_db": round(low_crest_db, 2),
            "min_low_end_crest_db": cfg["low_crest_min_db"],
        },
    )
    return check, integrated_lufs, crest_db, low_crest_db


def _check_5_sudden_volume_jumps(
    data: np.ndarray,
    sr: int,
    ref_data: Optional[np.ndarray],
    ref_sr: Optional[int],
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []

    times_s, env_db = _short_term_1s_lufs(data, sr)
    ref_env_db: Optional[np.ndarray] = None
    if ref_data is not None and ref_sr:
        _, ref_env_db = _short_term_1s_lufs(ref_data, ref_sr)

    # Initial 200ms level to distinguish smooth intro fade-in from an active-section step jump
    n_intro = min(len(data), max(1, int(0.20 * sr)))
    intro_start_db = _pow_to_db(float(np.mean(data[:n_intro] ** 2))) if n_intro > 0 else -120.0
    starts_from_fade = intro_start_db < -45.0

    flagged_jumps: List[Dict[str, float]] = []
    n_win = len(env_db)

    for i in range(1, n_win):
        # Skip initial fade-in window transitions starting from silence
        if starts_from_fade and i == 1:
            continue
        if starts_from_fade and i == 2 and (env_db[1] > env_db[0]) and (env_db[2] - env_db[1] < env_db[1] - env_db[0]):
            continue

        candidates: List[Tuple[int, float, float]] = []
        if env_db[i - 1] >= -42.0:
            candidates.append((i - 1, float(env_db[i] - env_db[i - 1]), float(env_db[i - 1])))
        # Also catch step jumps straddling a 1.0s window boundary (e.g. jump at t = 4.5s)
        if i >= 2 and env_db[i - 2] >= -42.0 and not (starts_from_fade and i - 2 == 0):
            if env_db[i - 1] > env_db[i - 2] + 1.5:
                candidates.append((i - 2, float(env_db[i] - env_db[i - 2]), float(env_db[i - 2])))

        best_jump = None
        for pre_idx, jump_db, pre_db in candidates:
            if jump_db <= 6.5:
                continue
            # Require sustained elevation (if a subsequent window exists, it stays >= +5.5 dB above pre_db)
            if i + 1 < n_win and (env_db[i + 1] - pre_db) < 5.5:
                continue
            if best_jump is None or jump_db > best_jump[1]:
                best_jump = (pre_idx, jump_db, pre_db)

        if best_jump is None:
            continue

        pre_idx, jump_db, pre_db = best_jump
        t_jump = float(times_s[i])
        if flagged_jumps and abs(t_jump - flagged_jumps[-1]["time_s"]) <= 1.05:
            if jump_db > flagged_jumps[-1]["jump_db"]:
                flagged_jumps[-1]["jump_db"] = round(jump_db, 2)
                flagged_jumps[-1]["post_lufs"] = round(float(env_db[i]), 2)
            continue

        # Check whether --reference exhibits a matching musical drop/lift near the same timestamp
        ref_jump_db = 0.0
        if ref_env_db is not None and len(ref_env_db) >= 2:
            lo = max(1, i - 1)
            hi = min(len(ref_env_db) - 1, i + 1)
            for r_idx in range(lo, hi + 1):
                ref_jump_db = max(ref_jump_db, float(ref_env_db[r_idx] - ref_env_db[r_idx - 1]))
                if r_idx >= 2:
                    ref_jump_db = max(ref_jump_db, float(ref_env_db[r_idx] - ref_env_db[r_idx - 2]))

        unmatched_excess_db = jump_db - max(0.0, ref_jump_db)
        if ref_env_db is not None and unmatched_excess_db <= 4.5:
            continue

        flagged_jumps.append(
            {
                "time_s": round(t_jump, 2),
                "jump_db": round(jump_db, 2),
                "pre_lufs": round(pre_db, 2),
                "post_lufs": round(float(env_db[i]), 2),
                "reference_jump_db": round(ref_jump_db, 2) if ref_env_db is not None else 0.0,
            }
        )

    for jmp in flagged_jumps:
        reasons.append(
            f"Anomalous sustained volume jump of +{jmp['jump_db']:.2f} dB at {jmp['time_s']:.1f}s "
            f"({jmp['pre_lufs']:.1f} -> {jmp['post_lufs']:.1f} LUFS; reference jump +{jmp['reference_jump_db']:.1f} dB)."
        )

    max_step_db = 0.0
    if len(env_db) >= 2:
        active_steps = [
            float(env_db[i] - env_db[i - 1])
            for i in range(1, len(env_db))
            if env_db[i - 1] >= -42.0 and not (starts_from_fade and i == 1)
        ]
        if active_steps:
            max_step_db = max(active_steps)

    return _make_check(
        5,
        "sudden_volume_jumps",
        "Sudden Unmusical Volume-Jump Detector",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "window_s": 1.0,
            "hop_s": 1.0,
            "max_active_step_db": round(max_step_db, 2),
            "flagged_jumps": flagged_jumps,
        },
    )


def _check_6_tonal_balance_corridor(
    mono: np.ndarray,
    sr: int,
    profile: str,
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []

    n_fft = 8192 if len(mono) >= 8192 else max(256, 1 << int(np.floor(np.log2(max(len(mono), 256)))))
    hop = max(128, n_fft // 2)
    if len(mono) < n_fft:
        padded = np.pad(mono, (0, n_fft - len(mono)))
        frames = padded[None, :]
    else:
        starts = np.arange(0, len(mono) - n_fft + 1, hop)
        frames = np.stack([mono[s : s + n_fft] for s in starts], axis=0)

    window = np.hanning(n_fft)
    win_norm = float(np.sum(window ** 2))
    spec_power = (np.abs(np.fft.rfft(frames * window[None, :], axis=1)) ** 2) / max(win_norm, EPS)
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))

    # Focus average tonal balance on active musical frames
    frame_tot = np.sum(spec_power, axis=1)
    frame_tot_db = np.where(frame_tot > 1e-12, 10.0 * np.log10(np.maximum(frame_tot, 1e-12)), -120.0)
    peak_frame_db = float(np.max(frame_tot_db)) if len(frame_tot_db) > 0 else -120.0
    active_mask = frame_tot_db >= max(-55.0, peak_frame_db - 30.0)
    active_spec = spec_power[active_mask] if np.any(active_mask) else spec_power
    mean_psd = np.mean(active_spec, axis=0)

    band_powers: Dict[str, float] = {}
    for b_name, (f_lo, f_hi) in TONAL_BANDS.items():
        idx = (freqs >= f_lo) & (freqs < f_hi)
        band_powers[b_name] = float(np.sum(mean_psd[idx])) if np.any(idx) else 0.0

    mid_pow = max(band_powers["mid_ref_500_2000"], 1e-18)
    rel_mid_db = {
        b_name: round(float(10.0 * np.log10(max(p, 1e-18) / mid_pow)), 2)
        for b_name, p in band_powers.items()
    }

    sub_rel = rel_mid_db["sub_bass_35_120"]
    mud_rel = rel_mid_db["low_mid_mud_250_500"]
    harsh_rel = rel_mid_db["harshness_2500_5500"]
    hiss_rel = rel_mid_db["air_hiss_7000_14000"]

    if profile in ("master", "premaster", "remix"):
        if sub_rel < -14.0:
            reasons.append(
                f"Missing sub-bass foundation (35–120 Hz is {sub_rel:+.2f} dB relative to 500–2000 Hz; "
                "minimum -14.0 dB)."
            )
        elif sub_rel > 14.0:
            reasons.append(
                f"Excessive sub-bass boom (35–120 Hz is {sub_rel:+.2f} dB relative to 500–2000 Hz; "
                "maximum +14.0 dB)."
            )

    if mud_rel > 5.5:
        reasons.append(
            f"Excessive low-mid mud buildup (250–500 Hz is {mud_rel:+.2f} dB relative to 500–2000 Hz; "
            "maximum +5.5 dB)."
        )

    if harsh_rel > 3.5:
        reasons.append(
            f"Piercing upper-mid harshness (2.5–5.5 kHz is {harsh_rel:+.2f} dB relative to 500–2000 Hz; "
            "maximum +3.5 dB)."
        )

    if hiss_rel > 1.0:
        reasons.append(
            f"Excessive high-band static/hiss balance (7–14 kHz is {hiss_rel:+.2f} dB relative to 500–2000 Hz; "
            "maximum +1.0 dB)."
        )

    # Frame-level static hiss burst detector (7-14 kHz overpowering 500-2000 Hz for >= 0.30s)
    mid_bins = (freqs >= 500.0) & (freqs < 2000.0)
    hiss_bins = (freqs >= 7000.0) & (freqs < 14000.0)
    static_burst_count = 0
    if np.any(mid_bins) and np.any(hiss_bins) and len(spec_power) >= 3:
        f_mid = np.sum(spec_power[:, mid_bins], axis=1) + 1e-18
        f_hiss = np.sum(spec_power[:, hiss_bins], axis=1) + 1e-18
        # Parseval one-sided rfft power -> dBFS
        f_hiss_dbfs = 10.0 * np.log10((2.0 * f_hiss) / float(n_fft))
        f_ratio_db = 10.0 * np.log10(f_hiss / f_mid)
        burst_frames = (f_ratio_db > 2.5) & (f_hiss_dbfs > -38.0)
        min_run = max(2, int(np.ceil(0.30 / (hop / float(sr)))))
        padded = np.concatenate(([False], burst_frames, [False]))
        diffs = np.diff(padded.astype(np.int8))
        runs = np.flatnonzero(diffs == -1) - np.flatnonzero(diffs == 1)
        static_burst_count = int(np.sum(runs >= min_run))
        if static_burst_count > 0:
            reasons.append(
                f"Detected {static_burst_count} high-band (7–14 kHz) static hiss burst(s) exceeding mid-band by > +2.5 dB."
            )

    return _make_check(
        6,
        "tonal_balance_corridor",
        "Tonal Balance Corridor: Mud, Sub-Bass Floor, Harshness & Static Hiss",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "bands_rel_mid_db": rel_mid_db,
            "static_hiss_bursts": static_burst_count,
        },
    )


def _check_7_compressor_warble_flutter(
    mono: np.ndarray,
    sr: int,
) -> Dict[str, Any]:
    """Detect 18-45 Hz amplitude-modulation flutter on sustained (> 0.5s) tonal segments."""
    reasons: List[str] = []
    warnings: List[str] = []

    duration_s = len(mono) / float(sr) if sr > 0 else 0.0
    if duration_s < 0.5 or sr < 8000:
        return _make_check(
            7,
            "compressor_warble_flutter",
            "Compressor Fast-Release Warble / Amplitude-Flutter Detector",
            ok=True,
            skipped=True,
            metrics={"max_modulation_index": 0.0, "warble_windows": 0},
        )

    win_s = min(0.75, duration_s)
    hop_s = 0.25
    win = int(round(win_s * sr))
    hop = max(1, int(round(hop_s * sr)))
    starts = np.arange(0, max(1, len(mono) - win + 1), hop)

    sos_mid = butter(4, [180.0, min(3500.0, 0.45 * sr)], btype="bandpass", fs=sr, output="sos")
    mid_band = sosfilt(sos_mid, mono)

    hann = np.hanning(win)
    freqs = np.fft.rfftfreq(win, d=1.0 / float(sr))

    max_mod_index = 0.0
    worst_mod_freq_hz = 0.0
    worst_carrier_hz = 0.0
    worst_time_s = 0.0
    warble_events: List[Dict[str, float]] = []

    for s in starts:
        seg_mid = mid_band[s : s + win]
        if len(seg_mid) < win:
            continue
        seg_db = _lin_to_db(float(np.sqrt(np.mean(seg_mid ** 2))))
        if seg_db < -42.0:
            continue

        # Verify steady sustained energy across three sub-windows (> 0.5s sustained segment)
        third = win // 3
        sub_dbs = [
            _lin_to_db(float(np.sqrt(np.mean(seg_mid[k * third : (k + 1) * third] ** 2))))
            for k in range(3)
        ]
        if min(sub_dbs) < -44.0 or (max(sub_dbs) - min(sub_dbs)) > 5.5:
            continue

        spec = np.abs(np.fft.rfft(seg_mid * hann))
        spec_pow = spec ** 2

        vocal_mask = (freqs >= 180.0) & (freqs <= 3500.0)
        if not np.any(vocal_mask):
            continue
        vocal_freqs = freqs[vocal_mask]
        vocal_pow = spec_pow[vocal_mask]
        median_floor = float(np.median(vocal_pow)) + EPS
        max_vocal_pow = float(np.max(vocal_pow))
        if max_vocal_pow < median_floor * 35.0:
            continue

        # Inspect up to 6 distinct tonal carrier peaks separated by >= 85 Hz
        order = np.argsort(vocal_pow)[::-1]
        selected_carriers: List[float] = []
        for idx in order:
            p_val = float(vocal_pow[idx])
            if p_val < max_vocal_pow * 0.025 or p_val < median_floor * 35.0:
                break
            f_cand = float(vocal_freqs[idx])
            if all(abs(f_cand - fc) >= 85.0 for fc in selected_carriers):
                selected_carriers.append(f_cand)
                if len(selected_carriers) >= 6:
                    break

        def _parabolic_bin(arr: np.ndarray, b: int) -> float:
            if b <= 0 or b >= len(arr) - 1:
                return float(b)
            y0, y1, y2 = float(arr[b - 1]), float(arr[b]), float(arr[b + 1])
            denom = y0 - 2.0 * y1 + y2
            if abs(denom) < 1e-12:
                return float(b)
            delta = 0.5 * (y0 - y2) / denom
            return float(b) + float(np.clip(delta, -0.5, 0.5))

        df = float(sr) / float(win)
        k_min = max(2, int(np.floor(18.0 / df)))
        k_max = int(np.ceil(45.0 / df))
        log_spec = np.log(spec + EPS)

        for f_c in selected_carriers:
            c_bin = int(round(f_c / df))
            if c_bin - k_max - 2 < 2 or c_bin + k_max + 2 >= len(spec_pow):
                continue
            # Refine carrier peak bin locally
            c_local = c_bin - 1 + int(np.argmax(spec[c_bin - 1 : c_bin + 2]))
            f_c_exact = _parabolic_bin(log_spec, c_local) * df

            # Carrier mainlobe power (±2 bins for Hann mainlobe)
            p_carrier = float(np.sum(spec_pow[max(0, c_local - 2) : c_local + 3]))
            if p_carrier <= EPS:
                continue

            # Outer background floor [50..76 Hz] around f_c
            out_lo = (freqs >= max(30.0, f_c_exact - 76.0)) & (freqs < max(35.0, f_c_exact - 50.0))
            out_hi = (freqs > f_c_exact + 50.0) & (freqs <= f_c_exact + 76.0)
            out_bins = int(np.count_nonzero(out_lo) + np.count_nonzero(out_hi))
            out_bin_floor = (
                float(np.sum(spec_pow[out_lo]) + np.sum(spec_pow[out_hi])) / float(out_bins)
                if out_bins > 0
                else 0.0
            )

            # Locate dominant sideband peaks in [18..45 Hz] below and above f_c_exact.
            # Genuine AM places symmetric sidebands at (f_c - f_m) and (f_c + f_m) with identical f_m
            # (within <= 1.5 Hz) and sideband power <= 0.25 * p_carrier (m <= 1.0), whereas 12-TET
            # musical triads (e.g. F3-A3-C4 = -45.4 Hz / +41.6 Hz) differ by >= 2.4-3.8 Hz.
            best_pair_mod = 0.0
            best_pair_fm = 0.0
            for k in range(k_min, k_max + 1):
                b_lo = c_local - k
                b_hi = c_local + k
                # Require local spectral peak on both lower and upper sidebands (within ±1 bin)
                lo_pk = b_lo - 1 + int(np.argmax(spec[b_lo - 1 : b_lo + 2]))
                hi_pk = b_hi - 1 + int(np.argmax(spec[b_hi - 1 : b_hi + 2]))
                if not (spec[lo_pk] >= spec[lo_pk - 1] and spec[lo_pk] >= spec[lo_pk + 1]):
                    continue
                if not (spec[hi_pk] >= spec[hi_pk - 1] and spec[hi_pk] >= spec[hi_pk + 1]):
                    continue

                df_lo = f_c_exact - (_parabolic_bin(log_spec, lo_pk) * df)
                df_hi = (_parabolic_bin(log_spec, hi_pk) * df) - f_c_exact
                if not (17.5 <= df_lo <= 45.5 and 17.5 <= df_hi <= 45.5):
                    continue
                if abs(df_hi - df_lo) > 1.5:
                    continue

                p_lo = float(np.sum(spec_pow[max(0, lo_pk - 1) : lo_pk + 2]))
                p_hi = float(np.sum(spec_pow[max(0, hi_pk - 1) : hi_pk + 2]))
                if p_lo <= EPS or p_hi <= EPS:
                    continue
                # Physical AM bound (m <= 1.0 -> each sideband power <= 0.25 * carrier power)
                if p_lo > 0.26 * p_carrier or p_hi > 0.26 * p_carrier:
                    continue
                if abs(10.0 * np.log10(p_hi / p_lo)) > 5.0:
                    continue
                net_pair = max(0.0, min(p_lo, p_hi) - 3.0 * out_bin_floor)
                if net_pair <= 0.0:
                    continue
                pair_mod = float(2.0 * np.sqrt(net_pair / p_carrier))
                if pair_mod > best_pair_mod:
                    best_pair_mod = pair_mod
                    best_pair_fm = 0.5 * (df_lo + df_hi)

            sym_mod_index = best_pair_mod
            if sym_mod_index < 0.15:
                continue

            # Confirm via narrowband Hilbert amplitude envelope modulation index near best_pair_fm
            bw_lo = max(60.0, f_c - 52.0)
            bw_hi = min(0.45 * sr, f_c + 52.0)
            if bw_hi - bw_lo < 40.0:
                continue
            sos_nb = butter(4, [bw_lo, bw_hi], btype="bandpass", fs=sr, output="sos")
            nb_sig = sosfilt(sos_nb, mono[s : s + win])
            pad = max(1, win // 10)
            env = np.abs(hilbert(nb_sig))[pad:-pad]
            env_dc = float(np.mean(env))
            if env_dc <= EPS:
                continue

            env_ac = (env - env_dc) * np.hanning(len(env))
            env_spec = np.abs(np.fft.rfft(env_ac))
            env_freqs = np.fft.rfftfreq(len(env_ac), d=1.0 / float(sr))
            mod_mask = (env_freqs >= max(18.0, best_pair_fm - 4.0)) & (env_freqs <= min(45.0, best_pair_fm + 4.0))
            if not np.any(mod_mask):
                continue

            hann_gain = float(np.mean(np.hanning(len(env)))) * len(env)
            mod_sub = env_spec[mod_mask]
            peak_idx = int(np.argmax(mod_sub))
            f_mod_peak = float(env_freqs[mod_mask][peak_idx])
            env_mod_peak = float(2.0 * mod_sub[peak_idx] / max(hann_gain * env_dc, EPS))
            eff_mod = min(sym_mod_index, env_mod_peak)

            if eff_mod > max_mod_index:
                max_mod_index = eff_mod
                worst_mod_freq_hz = f_mod_peak
                worst_carrier_hz = f_c
                worst_time_s = float(s / float(sr))

            if eff_mod >= 0.16:
                warble_events.append(
                    {
                        "time_s": round(float(s / float(sr)), 2),
                        "carrier_hz": round(f_c, 1),
                        "mod_freq_hz": round(f_mod_peak, 1),
                        "modulation_index": round(eff_mod, 3),
                    }
                )
                break

    min_warble_windows = 2 if len(starts) >= 3 else 1
    if len(warble_events) >= min_warble_windows:
        reasons.append(
            f"Detected severe 18–45 Hz compressor/AM warble flutter on {len(warble_events)} sustained "
            f"tonal window(s) (worst mod index {max_mod_index:.3f} at {worst_mod_freq_hz:.1f} Hz on "
            f"{worst_carrier_hz:.0f} Hz carrier @ {worst_time_s:.2f}s; threshold 0.160)."
        )

    return _make_check(
        7,
        "compressor_warble_flutter",
        "Compressor Fast-Release Warble / Amplitude-Flutter Detector",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "max_modulation_index": round(max_mod_index, 3),
            "threshold_modulation_index": 0.16,
            "worst_mod_freq_hz": round(worst_mod_freq_hz, 1) if max_mod_index > 0 else None,
            "worst_carrier_hz": round(worst_carrier_hz, 1) if max_mod_index > 0 else None,
            "warble_windows": len(warble_events),
            "events": warble_events[:6],
        },
    )


def _safe_corrcoef(a: np.ndarray, b: np.ndarray) -> float:
    sa = float(np.std(a))
    sb = float(np.std(b))
    if sa < 1e-9 and sb < 1e-9:
        return 1.0
    if sa < 1e-9 or sb < 1e-9:
        return 0.0
    c = float(np.corrcoef(a, b)[0, 1])
    return c if np.isfinite(c) else 0.0


def _check_8_stereo_phase_and_mono_compat(
    data: np.ndarray,
    sr: int,
) -> Tuple[Dict[str, Any], Optional[float], Optional[float], Optional[float]]:
    reasons: List[str] = []
    warnings: List[str] = []

    if data.shape[1] < 2 or len(data) == 0:
        return (
            _make_check(
                8,
                "stereo_phase_and_mono_compat",
                "Stereo Phase & Mono Fold-Down Compatibility Gate",
                ok=True,
                warnings=["Mono audio input (1 channel); L/R phase correlation defaults to +1.0."],
                metrics={
                    "is_mono": True,
                    "lr_correlation": 1.0,
                    "lr_correlation_below_150hz": 1.0,
                    "mono_folddown_loss_db": 0.0,
                },
            ),
            1.0,
            1.0,
            0.0,
        )

    left = data[:, 0]
    right = data[:, 1]
    lr_corr = _safe_corrcoef(left, right)

    p_stereo = 0.5 * (float(np.mean(left ** 2)) + float(np.mean(right ** 2)))
    mid = 0.5 * (left + right)
    p_mono = float(np.mean(mid ** 2))
    if p_stereo <= 1e-14:
        fold_loss_db = 0.0
    elif p_mono <= 1e-16:
        fold_loss_db = 99.0
    else:
        fold_loss_db = float(max(0.0, 10.0 * np.log10(p_stereo / p_mono)))

    sub_corr = 1.0
    sub_level_dbfs = -120.0
    if len(data) >= 32 and sr > 500:
        sos_sub = butter(4, min(150.0, 0.45 * sr), btype="lowpass", fs=sr, output="sos")
        l_sub = sosfilt(sos_sub, left)
        r_sub = sosfilt(sos_sub, right)
        sub_power = 0.5 * (float(np.mean(l_sub ** 2)) + float(np.mean(r_sub ** 2)))
        sub_level_dbfs = _pow_to_db(sub_power)
        if sub_level_dbfs > -60.0:
            sub_corr = _safe_corrcoef(l_sub, r_sub)

    if lr_corr < 0.15:
        reasons.append(f"Overall L/R stereo correlation {lr_corr:+.3f} is below +0.15 minimum.")
    if sub_level_dbfs > -60.0 and sub_corr < 0.75:
        reasons.append(
            f"Sub-bass (< 150 Hz) L/R correlation {sub_corr:+.3f} is below +0.75 minimum."
        )
    if fold_loss_db > 3.0:
        reasons.append(
            f"Mono fold-down RMS loss {fold_loss_db:.2f} dB exceeds 3.0 dB maximum (severe phase cancellation)."
        )

    check = _make_check(
        8,
        "stereo_phase_and_mono_compat",
        "Stereo Phase & Mono Fold-Down Compatibility Gate",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "is_mono": False,
            "lr_correlation": round(lr_corr, 3),
            "lr_correlation_below_150hz": round(sub_corr, 3),
            "sub_150hz_level_dbfs": round(sub_level_dbfs, 2),
            "mono_folddown_loss_db": round(fold_loss_db, 2),
        },
    )
    return check, lr_corr, sub_corr, fold_loss_db


def _extract_backing_proxy_frame_db(data: np.ndarray, sr: int, frame_s: float = 0.25) -> Tuple[np.ndarray, np.ndarray]:
    """Estimate vocal-band Mid (300-3400 Hz) vs non-center/rhythm backing proxy in 0.25s blocks."""
    if data.shape[1] >= 2:
        mid = 0.5 * (data[:, 0] + data[:, 1])
        side = 0.5 * (data[:, 0] - data[:, 1])
    else:
        mid = data[:, 0]
        side = np.zeros_like(mid)

    sos_vox = butter(4, [300.0, min(3400.0, 0.45 * sr)], btype="bandpass", fs=sr, output="sos")
    sos_low = butter(4, min(200.0, 0.45 * sr), btype="lowpass", fs=sr, output="sos")
    vox_sig = sosfilt(sos_vox, mid)[:, None]
    low_sig = sosfilt(sos_low, mid)

    if sr > 10500:
        sos_hi = butter(4, min(4800.0, 0.45 * sr), btype="highpass", fs=sr, output="sos")
        hi_sig = sosfilt(sos_hi, mid)
    else:
        hi_sig = np.zeros_like(mid)

    step = max(1, int(round(frame_s * sr)))
    n_frames = len(mid) // step
    if n_frames == 0:
        v_db = _pow_to_db(float(np.mean(vox_sig ** 2)))
        b_pow = float(np.mean(low_sig ** 2) + np.mean(hi_sig ** 2) + np.mean(side ** 2))
        return np.array([v_db]), np.array([_pow_to_db(b_pow)])

    end = n_frames * step
    v_ms = np.mean(vox_sig[:end].reshape(n_frames, step) ** 2, axis=1)
    b_ms = (
        np.mean(low_sig[:end].reshape(n_frames, step) ** 2, axis=1)
        + np.mean(hi_sig[:end].reshape(n_frames, step) ** 2, axis=1)
        + np.mean(side[:end].reshape(n_frames, step) ** 2, axis=1)
    )
    v_db = np.where(v_ms > 1e-12, 10.0 * np.log10(np.maximum(v_ms, 1e-12)), -120.0)
    b_db = np.where(b_ms > 1e-12, 10.0 * np.log10(np.maximum(b_ms, 1e-12)), -120.0)
    return v_db, b_db


def _check_9_vocal_snr_and_anti_acapella(
    data: np.ndarray,
    sr: int,
    vocal_stem_path: Optional[Union[str, Path]],
    backing_stem_path: Optional[Union[str, Path]],
    ref_data: Optional[np.ndarray],
    ref_sr: Optional[int],
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []
    frame_s = 0.25
    stems_provided = vocal_stem_path is not None and backing_stem_path is not None

    if stems_provided:
        vox_data, vox_sr = _read_audio(vocal_stem_path)  # type: ignore[arg-type]
        back_data, back_sr = _read_audio(backing_stem_path)  # type: ignore[arg-type]
        vox_data = np.nan_to_num(vox_data, nan=0.0, posinf=1.0, neginf=-1.0)
        back_data = np.nan_to_num(back_data, nan=0.0, posinf=1.0, neginf=-1.0)
        _, vox_db = _frame_rms_dbfs(vox_data, vox_sr, frame_s=frame_s)
        _, back_db = _frame_rms_dbfs(back_data, back_sr, frame_s=frame_s)
        n = min(len(vox_db), len(back_db))
        vox_db = vox_db[:n]
        back_db = back_db[:n]
        mode = "stems"
        buried_threshold_db = -9.0
    else:
        if (vocal_stem_path is None) != (backing_stem_path is None):
            warnings.append(
                "Only one of --vocal-stem / --backing-stem was provided; falling back to Mid/Side vocal-band estimation."
            )
        vox_db, back_db = _extract_backing_proxy_frame_db(data, sr, frame_s=frame_s)
        mode = "mid_side_estimate"
        buried_threshold_db = -9.0

    ref_back_db: Optional[np.ndarray] = None
    if ref_data is not None and ref_sr:
        _, ref_back_db = _extract_backing_proxy_frame_db(ref_data, ref_sr, frame_s=frame_s)

    audible_vox = vox_db[vox_db > -45.0]
    median_snr_db: Optional[float] = None
    acapella_dropouts: List[Dict[str, float]] = []

    if len(audible_vox) > 0:
        vox_p90 = float(np.percentile(audible_vox, 90))
        active_vox_mask = (vox_db >= max(-40.0, vox_p90 - 15.0)) & (back_db > -45.0)
        if np.any(active_vox_mask):
            median_snr_db = float(np.median(vox_db[active_vox_mask] - back_db[active_vox_mask]))
            if median_snr_db < buried_threshold_db:
                reasons.append(
                    f"Buried vocals ({mode}): median vocal-to-backing SNR {median_snr_db:+.2f} dB "
                    f"is below {buried_threshold_db:+.1f} dB threshold."
                )

        # Bare-acapella dropout: backing < -45 dBFS for >= 3.0s while vocals sing at full level
        full_vox_floor = max(-34.0, vox_p90 - 12.0)
        bare_mask = (back_db < -45.0) & (vox_db >= full_vox_floor)
        min_frames = int(np.ceil(3.0 / frame_s))  # 12 frames = 3.0s
        if np.any(bare_mask):
            padded = np.concatenate(([False], bare_mask, [False]))
            diffs = np.diff(padded.astype(np.int8))
            starts = np.flatnonzero(diffs == 1)
            ends = np.flatnonzero(diffs == -1)
            for s_idx, e_idx in zip(starts, ends):
                if (e_idx - s_idx) < min_frames:
                    continue
                t_start = float(s_idx) * frame_s
                t_end = float(e_idx) * frame_s
                # Check if --reference also had an intentional bare-acapella dropout here
                if ref_back_db is not None and len(ref_back_db) > s_idx:
                    r_slice = ref_back_db[s_idx : min(len(ref_back_db), e_idx)]
                    if len(r_slice) > 0 and float(np.percentile(r_slice, 75)) < -44.0:
                        continue
                min_back = float(np.min(back_db[s_idx:e_idx]))
                mean_vox = float(np.mean(vox_db[s_idx:e_idx]))
                acapella_dropouts.append(
                    {
                        "start_s": round(t_start, 2),
                        "end_s": round(t_end, 2),
                        "duration_s": round(t_end - t_start, 2),
                        "min_backing_dbfs": round(min_back, 2),
                        "mean_vocal_dbfs": round(mean_vox, 2),
                    }
                )
                reasons.append(
                    f"Unintended bare-acapella dropout ({mode}): backing dropped to {min_back:.1f} dBFS "
                    f"(< -45 dBFS) while vocal sang at {mean_vox:.1f} dBFS from {t_start:.2f}s to "
                    f"{t_end:.2f}s ({t_end - t_start:.2f}s >= 3.0s)."
                )

    return _make_check(
        9,
        "vocal_snr_and_anti_acapella",
        "Vocal-to-Backing SNR & Anti-Bare-Acapella Gate",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "mode": mode,
            "median_vocal_to_backing_snr_db": round(median_snr_db, 2) if median_snr_db is not None else None,
            "min_snr_threshold_db": buried_threshold_db,
            "bare_acapella_dropouts": acapella_dropouts,
        },
    )


def _window_edge_dbfs(data: np.ndarray, sr: int) -> Tuple[float, float, float, float]:
    """Return (first_50ms_db, first_250ms_db, final_250ms_db, final_100ms_db)."""
    n = len(data)
    if n == 0 or sr <= 0:
        return -120.0, -120.0, -120.0, -120.0
    n50 = max(1, min(n, int(round(0.05 * sr))))
    n100 = max(1, min(n, int(round(0.10 * sr))))
    n250 = max(1, min(n, int(round(0.25 * sr))))
    first_50 = _pow_to_db(float(np.mean(data[:n50] ** 2)))
    first_250 = _pow_to_db(float(np.mean(data[:n250] ** 2)))
    final_250 = _pow_to_db(float(np.mean(data[-n250:] ** 2)))
    final_100 = _pow_to_db(float(np.mean(data[-n100:] ** 2)))
    return first_50, first_250, final_250, final_100


def _body_median_dbfs(data: np.ndarray, sr: int) -> float:
    _, db = _frame_rms_dbfs(data, sr, frame_s=0.10)
    active = db[db > -50.0]
    return float(np.median(active)) if len(active) > 0 else -120.0


def _check_10_intro_outro_envelope(
    data: np.ndarray,
    sr: int,
    profile: str,
    ref_data: Optional[np.ndarray],
    ref_sr: Optional[int],
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []

    first_50_db, first_250_db, final_250_db, final_100_db = _window_edge_dbfs(data, sr)
    body_db = _body_median_dbfs(data, sr)

    ref_metrics: Dict[str, Optional[float]] = {
        "ref_first_250ms_dbfs": None,
        "ref_final_100ms_dbfs": None,
    }

    # Intrinsic hard-chop ending check on non-loop profiles (> -22 dBFS in final 100 ms)
    if profile in NON_LOOP_PROFILES and final_100_db > -22.0:
        reasons.append(
            f"Abrupt hard-chopped ending: final 100 ms RMS is {final_100_db:.2f} dBFS "
            "(exceeds -22.0 dBFS ceiling for non-loop delivery)."
        )

    if ref_data is not None and ref_sr and len(ref_data) > 0:
        _, ref_first_250_db, _, ref_final_100_db = _window_edge_dbfs(ref_data, ref_sr)
        ref_body_db = _body_median_dbfs(ref_data, ref_sr)
        ref_metrics["ref_first_250ms_dbfs"] = round(ref_first_250_db, 2)
        ref_metrics["ref_final_100ms_dbfs"] = round(ref_final_100_db, 2)

        # Preserve intro fade-in slope relative to body when reference fades in smoothly
        ref_intro_atten = ref_body_db - ref_first_250_db
        ren_intro_atten = body_db - first_250_db
        if ref_intro_atten >= 12.0 and ren_intro_atten < (ref_intro_atten - 9.0) and first_250_db > -30.0:
            reasons.append(
                f"Intro fade-in slope lost vs reference: render first 250 ms is {first_250_db:.1f} dBFS "
                f"({ren_intro_atten:.1f} dB below body) vs reference {ref_first_250_db:.1f} dBFS "
                f"({ref_intro_atten:.1f} dB below body)."
            )

        # Preserve clean -55 dBFS outro tail decay when reference decays cleanly
        if ref_final_100_db <= -55.0 and final_100_db > -48.0:
            reasons.append(
                f"Outro fade-out tail failed to reach clean -55 dBFS decay matched to reference "
                f"(render final 100 ms {final_100_db:.1f} dBFS vs reference {ref_final_100_db:.1f} dBFS)."
            )
    elif profile in NON_LOOP_PROFILES and final_100_db > -55.0 and final_100_db <= -22.0:
        warnings.append(
            f"Final 100 ms tail ({final_100_db:.1f} dBFS) has not fully decayed below -55.0 dBFS "
            "(provide --reference to enforce exact outro slope matching)."
        )

    return _make_check(
        10,
        "intro_outro_envelope",
        "Intro / Outro Envelope Preservation Gate",
        ok=(len(reasons) == 0),
        reasons=reasons,
        warnings=warnings,
        metrics={
            "first_50ms_dbfs": round(first_50_db, 2),
            "first_250ms_dbfs": round(first_250_db, 2),
            "final_250ms_dbfs": round(final_250_db, 2),
            "final_100ms_dbfs": round(final_100_db, 2),
            "body_median_dbfs": round(body_db, 2),
            **ref_metrics,
        },
    )


def evaluate_audio_release_gate(
    audio_path: Union[str, Path],
    reference_path: Optional[Union[str, Path]] = None,
    vocal_stem_path: Optional[Union[str, Path]] = None,
    backing_stem_path: Optional[Union[str, Path]] = None,
    profile: str = "master",
    expected_duration_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Run all 10 deterministic pre-delivery audio QA checks and return a structured report."""
    if profile not in VALID_PROFILES:
        raise ValueError(f"Unsupported profile '{profile}'. Expected one of {VALID_PROFILES}.")

    audio_p = Path(audio_path)
    raw_data, sr = _read_audio(audio_p)
    clean_data = np.nan_to_num(raw_data, nan=0.0, posinf=1.0, neginf=-1.0)
    mono = np.mean(clean_data, axis=1) if len(clean_data) > 0 else np.zeros(0, dtype=np.float64)

    ref_data: Optional[np.ndarray] = None
    ref_sr: Optional[int] = None
    if reference_path is not None:
        ref_raw, ref_sr = _read_audio(reference_path)
        ref_data = np.nan_to_num(ref_raw, nan=0.0, posinf=1.0, neginf=-1.0)

    c1 = _check_1_sample_rate_and_duration(clean_data, sr, profile, expected_duration_s, ref_data, ref_sr)
    c2 = _check_2_silence_and_automation_mutes(clean_data, sr, ref_data, ref_sr)
    c3, sample_peak_dbfs, true_peak_dbtp = _check_3_clicks_clipping_and_true_peak(
        raw_data, clean_data, sr, profile
    )
    c4, integrated_lufs, crest_db, low_crest_db = _check_4_loudness_and_crest(clean_data, mono, sr, profile)
    c5 = _check_5_sudden_volume_jumps(clean_data, sr, ref_data, ref_sr)
    c6 = _check_6_tonal_balance_corridor(mono, sr, profile)
    c7 = _check_7_compressor_warble_flutter(mono, sr)
    c8, lr_corr, sub_corr, fold_loss_db = _check_8_stereo_phase_and_mono_compat(clean_data, sr)
    c9 = _check_9_vocal_snr_and_anti_acapella(
        clean_data, sr, vocal_stem_path, backing_stem_path, ref_data, ref_sr
    )
    c10 = _check_10_intro_outro_envelope(clean_data, sr, profile, ref_data, ref_sr)

    checks = [c1, c2, c3, c4, c5, c6, c7, c8, c9, c10]
    failed_ids = [c["id"] for c in checks if not c["ok"]]
    ok = len(failed_ids) == 0

    failures: List[str] = []
    warnings_flat: List[str] = []
    for c in checks:
        for r in c["reasons"]:
            failures.append(f"[#{c['id']} {c['name']}] {r}")
        for w in c["warnings"]:
            warnings_flat.append(f"[#{c['id']} {c['name']}] {w}")

    return {
        "ok": ok,
        "status": "PASS" if ok else "FAIL",
        "file": str(audio_p),
        "reference": str(reference_path) if reference_path is not None else None,
        "profile": profile,
        "metrics": {
            "sr": sr,
            "channels": int(clean_data.shape[1]) if clean_data.ndim == 2 else 0,
            "frames": int(len(clean_data)),
            "duration_s": round(len(clean_data) / float(sr), 3) if sr > 0 else 0.0,
            "integrated_lufs": round(integrated_lufs, 2),
            "sample_peak_dbfs": round(sample_peak_dbfs, 2),
            "true_peak_dbtp": round(true_peak_dbtp, 2),
            "crest_factor_db": round(crest_db, 2),
            "low_end_crest_db": round(low_crest_db, 2),
            "lr_correlation": round(lr_corr, 3) if lr_corr is not None else None,
            "lr_correlation_below_150hz": round(sub_corr, 3) if sub_corr is not None else None,
            "mono_folddown_loss_db": round(fold_loss_db, 2) if fold_loss_db is not None else None,
        },
        "checks": checks,
        "checks_by_name": {c["name"]: dict(c) for c in checks},
        "failed_checks": failed_ids,
        "failures": failures,
        "warnings": warnings_flat,
    }


def _format_human_report(report: Dict[str, Any]) -> str:
    m = report["metrics"]
    lines = [
        f"Audio Release Gate [{report['status']}] — {Path(report['file']).name} "
        f"(profile={report['profile']}, {m['duration_s']:.2f}s @ {m['sr']} Hz, "
        f"{m['integrated_lufs']:.2f} LUFS, {m['true_peak_dbtp']:.2f} dBTP, "
        f"crest {m['crest_factor_db']:.2f} dB)"
    ]
    for c in report["checks"]:
        badge = "SKIP" if c["skipped"] else ("PASS" if c["ok"] else "FAIL")
        lines.append(f"  [{badge}] #{c['id']:02d} {c['title']}")
        for r in c["reasons"]:
            lines.append(f"         - FAIL: {r}")
        for w in c["warnings"]:
            lines.append(f"         - WARN: {w}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="10-check pre-delivery audio QA release gate.")
    ap.add_argument("audio_path", help="Path to rendered audio file (.wav/.flac/.aiff)")
    ap.add_argument("--reference", default=None, help="Optional original/reference audio path")
    ap.add_argument("--vocal-stem", default=None, help="Optional vocal stem audio path")
    ap.add_argument("--backing-stem", default=None, help="Optional backing/instrumental stem audio path")
    ap.add_argument(
        "--profile",
        default="master",
        choices=list(VALID_PROFILES),
        help="Target QA delivery profile (default: master)",
    )
    ap.add_argument(
        "--expected-duration",
        type=float,
        default=None,
        help="Optional expected duration in seconds (±2.5s tolerance)",
    )
    ap.add_argument("--json", action="store_true", help="Print full JSON report to stdout")
    args = ap.parse_args(argv)

    try:
        report = evaluate_audio_release_gate(
            audio_path=args.audio_path,
            reference_path=args.reference,
            vocal_stem_path=args.vocal_stem,
            backing_stem_path=args.backing_stem,
            profile=args.profile,
            expected_duration_s=args.expected_duration,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "status": "FAIL", "error": str(exc)}, indent=2))
        else:
            print(f"Audio Release Gate [FAIL] — {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_human_report(report))

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
