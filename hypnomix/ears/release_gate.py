#!/usr/bin/env python3
"""10-Check Pre-Delivery Audio QA Release Gate for HypnoDAW & HypnoMix.

Deterministic, fast, dependency-clean pre-delivery audio QA gate combining
technical integrity, BS.1770 loudness/dynamics, tonal corridor, fast-release
compressor flutter, stereo/mono compatibility, vocal-to-backing SNR / bare-acapella
dropout protection, and intro/outro fade preservation.

Every check says how far its verdict can be trusted.  A check is *advisory* when it
cannot tell a fault from a musical choice on its own (for example a level jump with no
reference to compare against, a possible warble, or a long silent intro).  Advisory
findings never fail the gate; they are returned as plain-language ``listen`` notes so a
person can check them by ear.  The same check is a hard gate when it has the evidence
it needs (a reference, or stems).

Report contract (``evaluate_audio_release_gate``):
    ok            True when no non-advisory check failed.
    failed_checks ids of non-advisory failures only.
    failures      "[#id name] reason" strings for non-advisory failures only.
    listen        up to 8 {"check", "id", "time_s", "note"} advisory findings, worst first.
    full_gate     True;  checks_run: the 10 check names.
    checks        per-check dicts with "advisory": bool (plus ok, reasons, warnings, metrics).

Memory: audio is held once as float32 and every analysis runs block-wise, so a long
48 kHz stereo master needs a few hundred MB, not gigabytes.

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

    Exit codes: 0 = pass, 1 = the audio failed a check, 2 = the gate could not check it (a missing
    or unreadable file, a bad option, an internal error). A script can tell "this mix needs work"
    from "nothing was checked". With --json a crash prints {"ok": false, "status": "ERROR", "error": ...}.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

import numpy as np
import soundfile as sf
from scipy.fft import ifft, rfft
from scipy.ndimage import uniform_filter1d
from scipy.signal import butter, resample_poly, sosfilt

EXIT_PASS, EXIT_FAIL, EXIT_ERROR = 0, 1, 2     # CLI exit codes: passed, failed a check, could not check

VALID_PROFILES = ("master", "premaster", "remix", "import")
SAME_LENGTH_PROFILES = ("master", "premaster", "import")
NON_LOOP_PROFILES = ("master", "premaster", "remix")

# Loudness corridor for master/remix: the released album masters measure -8.2 to -13.0
# LUFS integrated, so the corridor is -16 ... -7.5 LUFS (was -14.5 ... -8.5, which failed
# an approved -8.17 LUFS master).  True-peak ceilings and crest minimums are unchanged:
# every approved master sits at <= -0.99 dBTP and >= 8.7 dB crest.
PROFILE_CONFIG: Dict[str, Dict[str, float]] = {
    "master": {
        "true_peak_max_dbtp": -0.5,
        "lufs_min": -16.0,
        "lufs_max": -7.5,
        "crest_min_db": 8.5,
        "low_crest_min_db": 6.5,
    },
    "remix": {
        "true_peak_max_dbtp": -0.5,
        "lufs_min": -16.0,
        "lufs_max": -7.5,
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

CHECK_NAMES = [
    "sample_rate_and_duration",
    "silence_and_automation_mutes",
    "clicks_clipping_and_true_peak",
    "loudness_and_crest",
    "sudden_volume_jumps",
    "tonal_balance_corridor",
    "compressor_warble_flutter",
    "stereo_phase_and_mono_compat",
    "vocal_snr_and_anti_acapella",
    "intro_outro_envelope",
]

EPS = 1e-12
BLOCK = 1 << 18  # samples per processing block (~5.5 s at 48 kHz)
# The ten checks read the track and write nothing back to it but their cached analyses, so they run side by side in this
# many threads (the filters, FFTs and sums let go of the GIL): the same code on the same samples, the same report bit
# for bit (tests/test_release_gate_threads.py), in about a third of the time on a 4-min song. 1 runs them one by one.
GATE_THREADS = max(1, min(4, os.cpu_count() or 1))
LISTEN_CAP = 8
PER_CHECK_LISTEN_CAP = 3  # one check can't crowd out the others in the top-level list

# --- #2 silence -------------------------------------------------------------------
SILENCE_DBFS = -55.0
BLACKOUT_MIN_S = 1.4  # a 1.4 s sliding window always fits inside a >= 1.45 s mute
LEAD_SILENCE_S = 4.0
TRAIL_SILENCE_S = 6.0

# --- #3 clicks --------------------------------------------------------------------
# Candidates are 2nd-derivative spikes (as before).  A candidate only counts as a click
# when one sample explains it: after replacing that sample by its neighbours' mean the
# local 2nd derivative falls back to the background (residual ratio <= 0.15) and the
# removed impulse stands >= 8x above that background.  Approved masters' drum onsets and
# synth saw-wave resets tripped the old detector (up to 153 "clicks" per song); among them,
# candidates as strong as a click (>= 8x) keep a residual ratio >= 0.21 and candidates as
# clean as a click (<= 0.15) stay below 7.2x.  Ten injected 0.5 spikes are still found in
# every one of those songs (9-10 of 10; the dense "Someday Maybe" hides one).
CLICK_MIN_D2 = 0.02
CLICK_CAND_SCORE = 8.0
CLICK_RESIDUAL_MAX = 0.15
CLICK_IMPULSE_SCORE_MIN = 8.0

# --- #5 volume jumps -------------------------------------------------------------
# No reference: a listen note for a big jump (> 6.5 dB, still >= 5.5 dB up a second later,
# the old hard rule), or for a smaller one (> 4.5 dB, >= 3.5 dB) when the whole spectrum
# moves together.  A gain or automation slip lifts every band by the same amount (band
# changes spread <= 2 dB: 6 of 7 injected +6 dB steps), while sections that add or drop
# instruments change the tone (approved songs: most 5-6 dB jumps spread 3-12 dB).
JUMP_LISTEN_DB = 6.5
JUMP_LISTEN_SUSTAIN_DB = 5.5
JUMP_EVEN_DB = 4.5
JUMP_EVEN_SUSTAIN_DB = 3.5
JUMP_EVEN_SPREAD_DB = 2.0
JUMP_REF_STEP_DB = 4.5        # with a reference: hard step in render-minus-reference loudness
JUMP_REF_SUSTAIN_DB = 3.5

# --- #6 tonal ---------------------------------------------------------------------
TONAL_REF_TOL_DB = 3.0
HARSH_LISTEN_DB = -6.0  # approved masters: -7.4 dB or lower

# --- #7 warble --------------------------------------------------------------------
WARBLE_M_MIN = 0.20
WARBLE_RHO_MIN = 0.75
WARBLE_MIN_CARRIERS = 6
WARBLE_CARRIER_FRACTION = 0.85
WARBLE_PEAKINESS_MIN = 15.0
WARBLE_LISTEN_CAP = 4  # passages; ranked by modulation x how much the burst stands out locally

# --- #8 stereo --------------------------------------------------------------------
# Approved masters carry a deliberately wide low end (sub < 150 Hz L/R correlation
# 0.53-0.58, i.e. ~1.0-1.2 dB lost in mono), so the hard floor moves from 0.75 to 0.25
# (~2 dB mono loss) and 0.25-0.5 becomes a listen note.  A polarity flip measures -1.
SUB_CORR_HARD_MIN = 0.25
SUB_CORR_LISTEN_MIN = 0.50


def _lin_to_db(val: float, floor_db: float = -120.0) -> float:
    if val <= 0.0 or not np.isfinite(val):
        return floor_db
    return float(max(floor_db, 20.0 * np.log10(val)))


def _pow_to_db(val: float, floor_db: float = -120.0) -> float:
    if val <= 0.0 or not np.isfinite(val):
        return floor_db
    return float(max(floor_db, 10.0 * np.log10(val)))


def _db_array(ms: np.ndarray, floor_ms: float = 1e-12) -> np.ndarray:
    return np.where(ms > floor_ms, 10.0 * np.log10(np.maximum(ms, floor_ms)), -120.0)


def _fmt_time(t: Optional[float]) -> str:
    if t is None:
        return "?"
    t = max(0.0, float(t))
    return f"{int(t // 60)}:{int(t % 60):02d}"


# ---------------------------------------------------------------------------------
# Audio loading and block-wise helpers
# ---------------------------------------------------------------------------------


def _read_audio(path: Union[str, Path]) -> Tuple[np.ndarray, int, int]:
    """Read audio as float32 (frames, channels); NaN/Inf are counted and repaired in place."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    bad = 0
    for s in range(0, len(data), BLOCK):
        blk = data[s : s + BLOCK]
        n_bad = int(blk.size - np.count_nonzero(np.isfinite(blk)))
        if n_bad:
            bad += n_bad
            np.nan_to_num(blk, copy=False, nan=0.0, posinf=1.0, neginf=-1.0)
    return data, int(sr), bad


def _mono_of(data: np.ndarray) -> np.ndarray:
    if data.shape[1] == 1:
        return data[:, 0]
    mono = np.empty(len(data), dtype=np.float32)
    for s in range(0, len(data), BLOCK):
        mono[s : s + BLOCK] = data[s : s + BLOCK].mean(axis=1)
    return mono


def _frame_ms(x: np.ndarray, step: int) -> np.ndarray:
    """Mean square per non-overlapping frame (over samples and channels), float64."""
    step = max(1, int(step))
    n_frames = len(x) // step
    out = np.empty(n_frames, dtype=np.float64)
    fpb = max(1, BLOCK // step)
    for f0 in range(0, n_frames, fpb):
        f1 = min(n_frames, f0 + fpb)
        blk = np.asarray(x[f0 * step : f1 * step], dtype=np.float64)
        blk = blk.reshape((f1 - f0, -1))
        out[f0:f1] = np.mean(blk * blk, axis=1)
    return out


def _sos_blocks(sos: np.ndarray, x: np.ndarray, block: int = BLOCK) -> Iterator[Tuple[int, int, np.ndarray]]:
    """Run an SOS filter over x (axis 0) block by block, carrying the filter state."""
    zi = None
    n = len(x)
    for s in range(0, n, block):
        xb = np.asarray(x[s : s + block], dtype=np.float64)
        if zi is None:
            zi = np.zeros((sos.shape[0], 2) + xb.shape[1:], dtype=np.float64)
        yb, zi = sosfilt(sos, xb, axis=0, zi=zi)
        yield s, s + len(xb), yb


def _filtered_frame_ms(sos: np.ndarray, x: np.ndarray, step: int) -> Tuple[np.ndarray, float]:
    """Frame mean squares and absolute peak of a filtered 1-D signal, computed block-wise."""
    step = max(1, int(step))
    n_frames = len(x) // step
    out = np.empty(n_frames, dtype=np.float64)
    peak = 0.0
    block = step * max(1, BLOCK // step)
    for s, e, yb in _sos_blocks(sos, x, block=block):
        if len(yb):
            peak = max(peak, float(np.max(np.abs(yb))))
        f0 = s // step
        nf = min(n_frames, e // step) - f0
        if nf > 0:
            seg = yb[: nf * step].reshape(nf, step)
            out[f0 : f0 + nf] = np.mean(seg * seg, axis=1)
    return out, peak


class _Track:
    """Audio plus lazily computed, cached block-wise analyses."""

    def __init__(self, data: np.ndarray, sr: int, non_finite: int = 0) -> None:
        self.data = data
        self.sr = int(sr)
        self.n = int(len(data))
        self.channels = int(data.shape[1])
        self.non_finite = int(non_finite)
        self._mono: Optional[np.ndarray] = None
        self._frames: Dict[int, np.ndarray] = {}
        self._kw: Optional[Tuple[np.ndarray, int]] = None
        self._bands: Optional[Dict[str, Any]] = None
        # one lock per cached analysis: checks running side by side wait for the first to work it out, never redo it
        self._locks = {k: threading.Lock() for k in ("mono", "frames", "kw", "bands")}

    @property
    def duration_s(self) -> float:
        return self.n / float(self.sr) if self.sr > 0 else 0.0

    @property
    def mono(self) -> np.ndarray:
        if self._mono is None:
            with self._locks["mono"]:
                if self._mono is None:
                    self._mono = _mono_of(self.data)
        return self._mono

    def frames_ms(self, frame_s: float) -> np.ndarray:
        step = max(1, int(round(frame_s * self.sr)))
        if step not in self._frames:
            with self._locks["frames"]:
                if step not in self._frames:
                    self._frames[step] = _frame_ms(self.data, step)
        return self._frames[step]

    def kweighted_subblocks(self) -> Tuple[np.ndarray, int]:
        """BS.1770-4 K-weighted energy per channel in 100 ms sub-blocks: (channels, k), step."""
        if self._kw is None:
            with self._locks["kw"]:
                if self._kw is None:
                    self._kw = self._kweighted_subblocks()
        return self._kw

    def _kweighted_subblocks(self) -> Tuple[np.ndarray, int]:
        """kweighted_subblocks() worked out (once, under its lock)."""
        sr = self.sr
        step = max(1, int(round(0.1 * sr)))
        n_sub = int(np.ceil(self.n / step))
        energy = np.zeros((self.channels, n_sub), dtype=np.float64)
        sos = _k_weighting_sos(sr)
        block = step * max(1, BLOCK // step)
        for s, e, yb in _sos_blocks(sos, self.data, block=block):
            f0 = s // step
            nf = int(np.ceil((e - s) / step))
            sq = yb * yb
            full = (e - s) // step
            if full:
                energy[:, f0 : f0 + full] = sq[: full * step].reshape(full, step, -1).sum(axis=1).T
            if nf > full:
                energy[:, f0 + full] = sq[full * step :].sum(axis=0)
        return (energy, step)


def _k_weighting_sos(sr: int) -> np.ndarray:
    """BS.1770-4 K-weighting (pyloudnorm's high-shelf + high-pass stages) as SOS."""
    try:
        import pyloudnorm as pyln

        meter = pyln.Meter(sr)
        rows = []
        for stage in meter._filters.values():  # high_shelf, high_pass
            b = np.asarray(stage.b, dtype=np.float64) * float(getattr(stage, "passband_gain", 1.0))
            a = np.asarray(stage.a, dtype=np.float64)
            rows.append(np.concatenate([b / a[0], a / a[0]]))
        return np.vstack(rows)
    except Exception:  # pragma: no cover - fallback when pyloudnorm internals change
        hp = butter(2, min(38.0, 0.4 * sr), btype="highpass", fs=sr, output="sos")
        return hp


def _channel_gains(channels: int) -> np.ndarray:
    """BS.1770 channel weights (L, R, C 1.0; Ls, Rs 1.41); any channel past the fifth counts 1.0. Sliced to five, a
    6- or 8-channel file used to crash the whole gate."""
    g = np.ones(max(1, int(channels)))
    g[3:5] = 1.41
    return g


def _integrated_lufs(track: _Track) -> float:
    """Gated integrated loudness (BS.1770-4, same gating as pyloudnorm), block-wise."""
    sr = track.sr
    if track.n == 0:
        return -120.0
    gains = _channel_gains(track.channels)
    if track.n <= int(0.42 * sr):
        # one block: still K-weighted (plain power read about 0.65 dB high on a 0.41 s clip)
        y = sosfilt(_k_weighting_sos(sr), np.asarray(track.data, dtype=np.float64), axis=0)
        ms = float(np.sum(gains * np.mean(y ** 2, axis=0)))
        return float(-0.691 + _pow_to_db(ms))
    energy, step = track.kweighted_subblocks()
    t_total = track.n / float(sr)
    n_blocks = int(np.round((t_total - 0.4) / 0.1)) + 1
    n_sub = energy.shape[1]
    csum = np.concatenate([np.zeros((energy.shape[0], 1)), np.cumsum(energy, axis=1)], axis=1)
    j = np.arange(n_blocks)
    lo = np.minimum(j, n_sub)
    hi = np.minimum(j + 4, n_sub)
    z = (csum[:, hi] - csum[:, lo]) / (0.4 * sr)
    weighted = np.sum(gains[:, None] * z, axis=0)
    with np.errstate(divide="ignore"):
        l_blk = -0.691 + 10.0 * np.log10(np.maximum(weighted, 1e-30))
    gate_a = l_blk >= -70.0
    if not np.any(gate_a):
        return -120.0
    z_avg = np.mean(z[:, gate_a], axis=1)
    gamma_r = -0.691 + 10.0 * np.log10(max(float(np.sum(gains * z_avg)), 1e-30)) - 10.0
    gate_r = (l_blk > gamma_r) & gate_a
    if not np.any(gate_r):
        return -120.0
    z_avg = np.mean(z[:, gate_r], axis=1)
    val = -0.691 + 10.0 * np.log10(max(float(np.sum(gains * z_avg)), 1e-30))
    return float(val) if np.isfinite(val) else -120.0


def _short_term_1s_lufs(track: _Track) -> Tuple[np.ndarray, np.ndarray]:
    """1.0 s window / 1.0 s hop K-weighted short-term loudness envelope."""
    sr = track.sr
    energy, step = track.kweighted_subblocks()
    total = np.sum(energy, axis=0)  # L + R equal weights per BS.1770
    if track.n < sr:
        p = float(np.sum(total)) / max(track.n, 1)
        return np.array([0.0]), np.array([-0.691 + _pow_to_db(p)])
    per_win = max(1, int(round(sr / float(step))))
    n_win = (track.n - sr) // sr + 1
    csum = np.concatenate([[0.0], np.cumsum(total)])
    idx = np.arange(n_win) * per_win
    hi = np.minimum(idx + per_win, len(total))
    win_pow = (csum[hi] - csum[idx]) / float(sr)
    lufs = np.where(win_pow > 1e-12, -0.691 + 10.0 * np.log10(np.maximum(win_pow, 1e-12)), -120.0)
    return np.arange(n_win, dtype=np.float64), lufs


# ---------------------------------------------------------------------------------
# Check plumbing
# ---------------------------------------------------------------------------------


def _listen_item(check_id: int, name: str, time_s: Optional[float], note: str, severity: float) -> Dict[str, Any]:
    return {
        "check": name,
        "id": int(check_id),
        "time_s": round(float(time_s), 2) if time_s is not None else None,
        "note": note,
        "_severity": float(severity),
    }


def _make_check(
    check_id: int,
    name: str,
    title: str,
    ok: bool,
    reasons: Optional[List[str]] = None,
    warnings: Optional[List[str]] = None,
    metrics: Optional[Dict[str, Any]] = None,
    skipped: bool = False,
    advisory: bool = False,
    listen: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    return {
        "id": check_id,
        "name": name,
        "title": title,
        "ok": bool(ok),
        "advisory": bool(advisory),
        "skipped": bool(skipped),
        "reasons": list(reasons or []),
        "warnings": list(warnings or []),
        "metrics": dict(metrics or {}),
        "listen": list(listen or []),
    }


def _finish_check(
    check_id: int,
    name: str,
    title: str,
    hard: List[str],
    soft: List[str],
    listen: List[Dict[str, Any]],
    warnings: List[str],
    metrics: Dict[str, Any],
    advisory_only: bool,
    skipped: bool = False,
) -> Dict[str, Any]:
    """Hard reasons fail the gate; soft (advisory) reasons only produce listen notes."""
    if hard:
        return _make_check(check_id, name, title, ok=False, reasons=hard, warnings=warnings,
                           metrics=metrics, skipped=skipped, advisory=False, listen=listen)
    if soft:
        return _make_check(check_id, name, title, ok=False, reasons=soft, warnings=warnings,
                           metrics=metrics, skipped=skipped, advisory=True, listen=listen)
    return _make_check(check_id, name, title, ok=True, reasons=[], warnings=warnings,
                       metrics=metrics, skipped=skipped, advisory=advisory_only, listen=listen)


# ---------------------------------------------------------------------------------
# Check 1
# ---------------------------------------------------------------------------------


def _check_1_sample_rate_and_duration(
    track: _Track,
    profile: str,
    expected_duration_s: Optional[float],
    ref: Optional[_Track],
) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []
    sr = track.sr
    frames = track.n
    duration_s = track.duration_s
    ref_sr = ref.sr if ref is not None else None
    ref_duration_s = ref.duration_s if ref is not None else None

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
            "channels": track.channels,
            "duration_s": round(duration_s, 3),
            "expected_duration_s": round(float(expected_duration_s), 3) if expected_duration_s is not None else None,
            "reference_sr": ref_sr,
            "reference_duration_s": round(ref_duration_s, 3) if ref_duration_s is not None else None,
        },
    )


# ---------------------------------------------------------------------------------
# Check 2
# ---------------------------------------------------------------------------------


def _measure_leading_trailing_silence(track: _Track, threshold_db: float = SILENCE_DBFS) -> Tuple[float, float]:
    if track.n == 0 or track.sr <= 0:
        return 0.0, 0.0
    frame_s = 0.05
    db = _db_array(track.frames_ms(frame_s))
    total_s = track.duration_s
    if len(db) == 0:
        return 0.0, 0.0
    active = np.flatnonzero(db >= threshold_db)
    if len(active) == 0:
        return total_s, total_s
    lead_s = float(active[0]) * frame_s
    trail_s = max(0.0, total_s - float(active[-1] + 1) * frame_s)
    return lead_s, trail_s


def _sliding_quiet_windows(track: _Track, win_s: float = BLACKOUT_MIN_S) -> Tuple[np.ndarray, np.ndarray, float]:
    """(window_start_s, window_dbfs, frame_s) for win_s windows on a 10 ms grid."""
    frame_s = 0.01
    ms = track.frames_ms(frame_s)
    k = max(1, int(round(win_s / frame_s)))
    if len(ms) < k:
        return np.zeros(0), np.zeros(0), frame_s
    csum = np.concatenate([[0.0], np.cumsum(ms)])
    win_ms = (csum[k:] - csum[:-k]) / float(k)
    starts = np.arange(len(win_ms)) * frame_s
    return starts, _db_array(win_ms), frame_s


def _find_mid_song_blackouts(
    track: _Track, threshold_db: float = SILENCE_DBFS, lead_s: float = 0.0, trail_s: float = 0.0
) -> List[Tuple[float, float, float]]:
    """Spans inside the active body [10%..88%] where a 1.4 s window sits below -55 dBFS.

    The body never includes the leading/trailing silence itself: those are edge findings."""
    duration_s = track.duration_s
    body_start_s = max(0.10 * duration_s, lead_s)
    body_end_s = min(0.88 * duration_s, duration_s - trail_s)
    if body_end_s - body_start_s < BLACKOUT_MIN_S:
        return []
    starts_s, win_db, _ = _sliding_quiet_windows(track)
    if len(starts_s) == 0:
        return []
    ends_s = starts_s + BLACKOUT_MIN_S
    in_body = (starts_s >= body_start_s - 1e-6) & (ends_s <= body_end_s + 1e-6)
    idxs = np.flatnonzero(in_body & (win_db < threshold_db))
    if len(idxs) == 0:
        return []
    spans: List[Tuple[float, float, float]] = []
    run_start = prev = int(idxs[0])
    min_db = float(win_db[idxs[0]])
    for idx in idxs[1:]:
        idx = int(idx)
        if idx == prev + 1:
            min_db = min(min_db, float(win_db[idx]))
            prev = idx
        else:
            spans.append((float(starts_s[run_start]), float(ends_s[prev]), min_db))
            run_start = prev = idx
            min_db = float(win_db[idx])
    spans.append((float(starts_s[run_start]), float(ends_s[prev]), min_db))
    return spans


def _check_2_silence_and_automation_mutes(track: _Track, ref: Optional[_Track]) -> Dict[str, Any]:
    name = "silence_and_automation_mutes"
    title = "Dead Silence, Bar-Offset & Mid-Song -55 dBFS Automation-Mute Check"
    hard: List[str] = []
    soft: List[str] = []
    listen: List[Dict[str, Any]] = []
    warnings: List[str] = []

    lead_s, trail_s = _measure_leading_trailing_silence(track)
    ref_lead_s = ref_trail_s = None
    if ref is not None:
        ref_lead_s, ref_trail_s = _measure_leading_trailing_silence(ref)

    # Edge silence: with a reference it is a hard comparison; without one a long quiet
    # intro/outro is a musical choice we cannot judge (approved masters carry 4.5-12.5 s).
    lead_limit = max(LEAD_SILENCE_S, (ref_lead_s + 1.0) if ref_lead_s is not None else LEAD_SILENCE_S)
    trail_limit = max(TRAIL_SILENCE_S, (ref_trail_s + 1.5) if ref_trail_s is not None else TRAIL_SILENCE_S)
    if lead_s > lead_limit:
        msg = f"Dead leading silence / bar-offset of {lead_s:.2f}s exceeds {lead_limit:.2f}s limit (< -55 dBFS)."
        if ref is not None:
            hard.append(msg + f" Reference has {ref_lead_s:.2f}s.")
        else:
            soft.append(msg)
            listen.append(_listen_item(2, name, 0.0,
                f"The song starts with {lead_s:.1f} seconds of near-silence; trim it unless the quiet start is intended.",
                0.2 + 0.02 * lead_s))
    if trail_s > trail_limit:
        msg = f"Dead trailing silence of {trail_s:.2f}s exceeds {trail_limit:.2f}s limit (< -55 dBFS)."
        if ref is not None:
            hard.append(msg + f" Reference has {ref_trail_s:.2f}s.")
        else:
            soft.append(msg)
            listen.append(_listen_item(2, name, round(track.duration_s - trail_s, 2),
                f"The song ends with {trail_s:.1f} seconds of near-silence; shorten the tail unless you want that gap.",
                0.2 + 0.02 * trail_s))

    blackouts = _find_mid_song_blackouts(track, lead_s=lead_s, trail_s=trail_s)
    unmatched: List[Dict[str, float]] = []
    ref_starts = ref_db = None
    if ref is not None and blackouts:
        ref_starts, ref_db, _ = _sliding_quiet_windows(ref)
    for b_start, b_end, b_min_db in blackouts:
        matched = False
        if ref_starts is not None and ref_db is not None and len(ref_starts):
            overlap = (ref_starts >= b_start - 0.75) & ((ref_starts + BLACKOUT_MIN_S) <= b_end + 0.75)
            if np.any(overlap) and float(np.min(ref_db[overlap])) < -52.0:
                matched = True
        if matched:
            continue
        unmatched.append({
            "start_s": round(b_start, 3),
            "end_s": round(b_end, 3),
            "duration_s": round(b_end - b_start, 3),
            "min_dbfs": round(b_min_db, 2),
        })
        hard.append(
            f"Mid-song automation-mute blackout ({b_min_db:.1f} dBFS < -55 dBFS) from "
            f"{b_start:.2f}s to {b_end:.2f}s ({b_end - b_start:.2f}s) inside active body [10%..88%]."
        )

    return _finish_check(
        2, name, title, hard, soft, listen, warnings,
        metrics={
            "leading_silence_s": round(lead_s, 3),
            "trailing_silence_s": round(trail_s, 3),
            "reference_leading_silence_s": round(ref_lead_s, 3) if ref_lead_s is not None else None,
            "reference_trailing_silence_s": round(ref_trail_s, 3) if ref_trail_s is not None else None,
            "mid_song_blackouts": unmatched,
        },
        advisory_only=False,
    )


# ---------------------------------------------------------------------------------
# Check 3
# ---------------------------------------------------------------------------------


def _count_clipped_runs(data: np.ndarray, threshold: float = 0.9999, min_run: int = 3) -> Tuple[int, int]:
    """Runs of >= min_run consecutive full-scale samples per channel (block-wise)."""
    total = 0
    max_run = 0
    n = len(data)
    for ch in range(data.shape[1]):
        run = 0
        for s in range(0, n, BLOCK):
            m = np.abs(data[s : s + BLOCK, ch]) >= threshold
            if not m.any():
                if run:
                    total += int(run >= min_run)
                    max_run = max(max_run, run)
                    run = 0
                continue
            d = np.diff(np.concatenate(([False], m, [False])).astype(np.int8))
            lens = (np.flatnonzero(d == -1) - np.flatnonzero(d == 1)).tolist()
            if run:
                if m[0]:
                    lens[0] += run
                else:
                    total += int(run >= min_run)
                    max_run = max(max_run, run)
                run = 0
            if m[-1]:
                run = int(lens.pop())
            for length in lens:
                total += int(length >= min_run)
                max_run = max(max_run, int(length))
        if run:
            total += int(run >= min_run)
            max_run = max(max_run, run)
    return total, max_run


_TP_MARGIN = 64          # samples of real neighbours around a block (the 4x filter reaches ~10)
_TP_SCREEN_MIN = 1 << 15  # shorter signals are one or two cheap blocks: measured in full
_TP_CHUNK = 1 << 14       # screening chunk (divides BLOCK, so a chunk never straddles two blocks)
_TP_MAIN = 3              # taps either side of the centre that the screen computes outright
_TP_SLACK = 1e-9          # relative slack on the screen's bounds (the rounding error is ~1e-14)


def _true_peak_block(data: np.ndarray, s: int) -> float:
    """Largest |4x oversampled| value for the output samples of input block [s, s + BLOCK): the exact
    block computation (resample_poly over the block plus _TP_MARGIN real neighbours either side)."""
    n = len(data)
    e = min(n, s + BLOCK)
    a = max(0, s - _TP_MARGIN)
    b = min(n, e + _TP_MARGIN)
    up = resample_poly(np.asarray(data[a:b], dtype=np.float64), 4, 1, axis=0)
    lo = (s - a) * 4
    hi = lo + (e - s) * 4
    return float(np.max(np.abs(up[lo:hi])))


_TP_TAPS_CACHE: List[Any] = []


def _tp_taps() -> Optional[Tuple[np.ndarray, int]]:
    """The 4x filter of `resample_poly(x, 4, 1)` read off its own impulse response: W[k, p] is the weight of
    x[i + k - D] in output sample 4*i + p. None when scipy's filter is not what the screen expects."""
    if _TP_TAPS_CACHE:
        return _TP_TAPS_CACHE[0]
    out: Optional[Tuple[np.ndarray, int]] = None
    try:
        c = 128
        imp = np.zeros(2 * c)
        imp[c] = 1.0
        r = resample_poly(imp, 4, 1)
        nz = np.flatnonzero(r[: 4 * c * 2])
        m_lo, m_hi = int(nz.min()) - 4 * c, int(nz.max()) - 4 * c
        d = max(-(m_lo // 4), m_hi // 4, _TP_MAIN)
        if 8 <= d <= 15 and 4 * c - 4 * d - 4 >= 0 and 4 * c + 4 * d + 4 <= len(r):
            w = np.zeros((2 * d + 1, 4))
            for k in range(2 * d + 1):
                for p in range(4):
                    w[k, p] = r[4 * c + 4 * (d - k) + p]
            probe = np.random.default_rng(12345).standard_normal(4096)
            pad = np.concatenate([np.zeros(d), probe, np.zeros(d)])
            model = (np.lib.stride_tricks.sliding_window_view(pad, 2 * d + 1) @ w).reshape(-1)
            ref = resample_poly(probe, 4, 1)
            if model.shape == ref.shape and float(np.max(np.abs(model - ref))) < 1e-12:
                out = (w, d)
    except Exception:
        out = None
    _TP_TAPS_CACHE.append(out)
    return out


def _true_peak_candidate_blocks(data: np.ndarray, taps: Tuple[np.ndarray, int]) -> Optional[List[int]]:
    """Starts of the blocks that can hold the true peak, or None when the screen cannot take this input.

    Every 4x output sample is a fixed FIR of 2D+1 input samples (the taps W), so it is known from the input alone:
    1. i* = the loudest input sample; the exact value A* of its phase-0 output is a lower bound of the peak.
    2. Per sample, an upper bound U = |the 7 centre taps computed outright| + (sum of |the other taps|) * (the
       window's largest |x|) of every output near it. U < L = A* - 3 tol means no output there can be the peak.
    3. The (few) samples left get their full 4-phase value; a block whose best such value is within tol of the
       best overall can hold the peak, any other block's peak is strictly lower (the model and resample_poly agree
       to ~1e-14 relative, tol is 1e-9 relative).
    The caller then measures those blocks the old way, so the answer is the same float the old loop gave."""
    if BLOCK % _TP_CHUNK:
        return None
    w, d = taps
    n = len(data)
    x2 = data.reshape(n, -1) if data.ndim == 1 else data
    ch = x2.shape[1]
    nblocks = (n + BLOCK - 1) // BLOCK
    peak, p_blk, p_ch, p_idx = 0.0, 0, 0, 0
    for k in range(nblocks):
        blk = np.abs(np.asarray(x2[k * BLOCK : (k + 1) * BLOCK], dtype=np.float64))
        m = float(np.max(blk))
        if not np.isfinite(m):
            return None
        if m > peak:
            peak = m
            j = int(np.argmax(blk))
            p_blk, p_idx, p_ch = k, k * BLOCK + j // ch, j % ch
    if peak == 0.0:
        return []                      # silence: every output is exactly 0.0, the old loop's answer too
    if not (1e-100 < peak < 1e100):
        return None
    lo_i, hi_i = max(0, p_idx - d), min(n, p_idx + d + 1)
    win = np.zeros(2 * d + 1)
    win[lo_i - (p_idx - d) : lo_i - (p_idx - d) + (hi_i - lo_i)] = np.asarray(x2[lo_i:hi_i, p_ch], dtype=np.float64)
    a_star = abs(float(win @ w[:, 0]))
    tol = _TP_SLACK * a_star
    floor = a_star - 3.0 * tol
    wm = w[d - _TP_MAIN : d + _TP_MAIN + 1]
    tail = np.abs(w).sum(axis=0) - np.abs(wm).sum(axis=0)
    wmt = np.ascontiguousarray(wm.T)
    tail_col = tail[:, None]
    best = np.zeros(nblocks)
    best[p_blk] = a_star
    ln = 2 * d + 1
    for c_ in range(ch):
        for s in range(0, n, _TP_CHUNK):
            e = min(n, s + _TP_CHUNK)
            seg = np.zeros(e - s + 2 * d)
            a = max(0, s - d)
            b = min(n, e + d)
            seg[a - (s - d) : a - (s - d) + (b - a)] = x2[a:b, c_]
            sw = np.lib.stride_tricks.sliding_window_view(seg, ln)
            # largest |x| in each sample's window of ln: doubling maxima, then two overlapping windows of 16
            m = np.abs(seg)
            for step in (1, 2, 4, 8):
                m = np.maximum(m[:-step], m[step:])
            lmax = np.maximum(m[: e - s], m[ln - 16 : ln - 16 + (e - s)])
            main = np.empty((2 * _TP_MAIN + 1, e - s))
            for j in range(2 * _TP_MAIN + 1):
                main[j] = seg[d - _TP_MAIN + j : d - _TP_MAIN + j + (e - s)]
            ub = np.abs(wmt @ main)                       # (4, N): the centre taps' output, per phase
            ub += tail_col * lmax
            hit = np.flatnonzero(ub.max(axis=0) * (1.0 + _TP_SLACK) >= floor)
            if hit.size:
                full = float(np.max(np.abs(sw[hit] @ w)))
                k = s // BLOCK
                if full > best[k]:
                    best[k] = full
    top = max(float(best.max()), a_star)
    return [int(k) * BLOCK for k in np.flatnonzero(best >= top - tol)]


def _compute_true_peak_dbtp(data: np.ndarray) -> float:
    """4x polyphase oversampled True Peak per ITU-R BS.1770-4, block-wise with overlap.

    Only the blocks that can hold the peak are oversampled (see _true_peak_candidate_blocks): the answer is
    bit for bit what measuring every block gives."""
    n = len(data)
    if n == 0:
        return -120.0
    starts: Optional[List[int]] = None
    if n >= _TP_SCREEN_MIN:
        taps = _tp_taps()
        if taps is not None:
            starts = _true_peak_candidate_blocks(data, taps)
    if starts is None:
        starts = list(range(0, n, BLOCK))
    peak = 0.0
    for s in starts:
        peak = max(peak, _true_peak_block(data, s))
    return _lin_to_db(peak)


def _detect_clicks(data: np.ndarray, sr: int) -> Tuple[int, List[float], int]:
    """Single-sample impulse clicks: (count, worst times, transient candidates ignored)."""
    n = len(data)
    if n < 16:
        return 0, [], 0
    win = max(3, int(0.01 * sr))
    W = max(4, int(0.003 * sr))
    margin = win + W + 8
    min_sep = max(1, int(0.005 * sr))
    offs = np.arange(-W - 2, W + 3)
    j = W + 2
    clicks: List[Tuple[int, float]] = []
    ignored = 0
    for ch in range(data.shape[1]):
        col = data[:, ch]
        for s in range(0, n, BLOCK):
            e = min(n, s + BLOCK)
            a = max(0, s - margin)
            b = min(n, e + margin)
            y = np.asarray(col[a:b], dtype=np.float64)
            if len(y) < 8:
                continue
            # At the file's first and last samples there was no room for the 3 ms each side the impulse test needs,
            # so a click in the first or last 3 ms was never found. Extend the audio with its edge sample there (a
            # flat extension adds no impulse of its own) and count clicks only inside the file.
            pad_l = margin if a == 0 else 0
            pad_r = margin if b == n else 0
            if pad_l or pad_r:
                y = np.concatenate((np.full(pad_l, y[0]), y, np.full(pad_r, y[-1])))
                a -= pad_l
            d2 = np.abs(np.diff(y, 2))
            loc = np.sqrt(np.maximum(0.0, uniform_filter1d(d2 * d2, win))) + 1e-6
            hits = np.flatnonzero((d2 > CLICK_MIN_D2) & (d2 > CLICK_CAND_SCORE * loc))
            if len(hits) == 0:
                continue
            ctr = hits + 1 + a
            hits = hits[(ctr >= s) & (ctr < e)]
            if len(hits) == 0:
                continue
            # merge candidates within 5 ms, keeping the strongest
            keep: List[int] = []
            for h in hits.tolist():
                if keep and h - keep[-1] <= min_sep:
                    if d2[h] > d2[keep[-1]]:
                        keep[-1] = h
                else:
                    keep.append(h)
            hk = np.asarray(keep, dtype=np.int64)
            best_sc = np.zeros(len(hk))
            best_rr = np.ones(len(hk))
            best_amp = np.zeros(len(hk))
            best_c = hk + 1
            for dc in (0, 1, 2):
                c = hk + dc
                valid = (c - W - 2 >= 0) & (c + W + 3 <= len(y))
                if not np.any(valid):
                    continue
                vi = np.flatnonzero(valid)
                seg = y[c[vi, None] + offs[None, :]]
                amp = seg[:, j] - 0.5 * (seg[:, j - 1] + seg[:, j + 1])
                d2a = np.abs(np.diff(seg, 2, axis=1))
                seg[:, j] -= amp
                d2b = np.abs(np.diff(seg, 2, axis=1))
                near = np.max(d2b[:, j - 3 : j + 2], axis=1)
                bg = np.sqrt(np.mean(d2b * d2b, axis=1)) + 1e-9
                rr = near / (np.max(d2a, axis=1) + 1e-9)
                sc = np.abs(amp) / bg
                better = sc > best_sc[vi]
                upd = vi[better]
                best_sc[upd] = sc[better]
                best_rr[upd] = rr[better]
                best_amp[upd] = np.abs(amp[better])
                best_c[upd] = c[vi][better]
            is_click = (best_rr <= CLICK_RESIDUAL_MAX) & (best_sc >= CLICK_IMPULSE_SCORE_MIN) & (best_amp >= 0.5 * CLICK_MIN_D2)
            ignored += int(np.count_nonzero(~is_click))
            for idx in np.flatnonzero(is_click):
                pos = int(best_c[idx]) + a
                if 0 <= pos < n:
                    clicks.append((pos, float(best_amp[idx])))
    if not clicks:
        return 0, [], ignored
    clicks.sort(key=lambda e: e[0])
    merged: List[List[float]] = []
    for idx, amp in clicks:
        if not merged or (idx - merged[-1][0]) > min_sep:
            merged.append([float(idx), amp])
        elif amp > merged[-1][1]:
            merged[-1][1] = amp
    merged.sort(key=lambda e: -e[1])
    worst = [round(e[0] / float(sr), 3) for e in merged[:8]]
    return len(merged), worst, ignored


def _sample_peak(track: _Track) -> float:
    """Largest |sample| over every channel, block by block."""
    sample_peak = 0.0
    for s in range(0, track.n, BLOCK):
        blk = track.data[s : s + BLOCK]
        if len(blk):
            sample_peak = max(sample_peak, float(np.max(np.abs(blk))))
    return sample_peak


def _check_3_clicks_clipping_and_true_peak(track: _Track, profile: str) -> Tuple[Dict[str, Any], float, float]:
    reasons: List[str] = []
    warnings: List[str] = []
    data = track.data

    if track.non_finite > 0:
        reasons.append(f"Detected {track.non_finite} NaN/Inf non-finite audio samples.")

    clipped_runs, max_clip_run = _count_clipped_runs(data, threshold=0.9999, min_run=3)
    if clipped_runs > 0:
        reasons.append(
            f"Detected {clipped_runs} digital full-scale clipping run(s) (>= 3 consecutive samples >= 0.9999; "
            f"longest run {max_clip_run} samples)."
        )

    click_count, click_times, transients_ignored = _detect_clicks(data, track.sr)
    if click_count > 0:
        reasons.append(
            f"Detected {click_count} isolated single-sample click spike(s) (worst at {click_times}s)."
        )

    sample_peak_dbfs = _lin_to_db(_sample_peak(track))
    true_peak_dbtp = _compute_true_peak_dbtp(data)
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
            "non_finite_samples": track.non_finite,
            "clipped_runs_ge3": clipped_runs,
            "max_clipped_run_samples": max_clip_run,
            "click_count": click_count,
            "worst_click_times_s": click_times,
            "transient_edges_ignored": transients_ignored,
            "sample_peak_dbfs": round(sample_peak_dbfs, 2),
            "true_peak_dbtp": round(true_peak_dbtp, 2),
            "true_peak_ceiling_dbtp": tp_ceiling,
        },
    )
    return check, sample_peak_dbfs, true_peak_dbtp


# ---------------------------------------------------------------------------------
# Check 4
# ---------------------------------------------------------------------------------


def _active_crest_from_frames(peak: float, frame_ms: np.ndarray, fallback_ms: float) -> float:
    """Crest factor (peak / active RMS) in dB so silent tails cannot inflate dynamics."""
    if peak <= EPS:
        return 0.0
    if len(frame_ms) >= 2:
        b_db = _db_array(frame_ms)
        max_b_db = float(np.max(b_db))
        active = frame_ms[b_db >= max(-55.0, max_b_db - 30.0)]
        rms = float(np.sqrt(np.mean(active))) if len(active) > 0 else float(np.sqrt(fallback_ms))
    else:
        rms = float(np.sqrt(fallback_ms))
    return float(20.0 * np.log10(max(peak, EPS) / max(rms, EPS)))


def _check_4_loudness_and_crest(track: _Track, profile: str, sample_peak_lin: float) -> Tuple[Dict[str, Any], float, float, float]:
    reasons: List[str] = []
    warnings: List[str] = []
    cfg = PROFILE_CONFIG[profile]
    sr = track.sr
    mono = track.mono

    integrated_lufs = _integrated_lufs(track)
    step = max(1, int(0.05 * sr))
    mono_frames = _frame_ms(mono, step)
    mono_ms = float(np.mean(np.asarray(mono, dtype=np.float64) ** 2)) if len(mono_frames) < 2 and len(mono) else 0.0
    crest_db = _active_crest_from_frames(sample_peak_lin, mono_frames, mono_ms)

    if len(mono) >= 32 and sr > 500:
        sos_lp200 = butter(4, min(200.0, 0.45 * sr), btype="lowpass", fs=sr, output="sos")
        low_frames, low_peak = _filtered_frame_ms(sos_lp200, mono, step)
        low_ms = float(np.mean(low_frames)) if len(low_frames) else 0.0
        low_crest_db = _active_crest_from_frames(low_peak, low_frames, low_ms)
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


# ---------------------------------------------------------------------------------
# Check 5
# ---------------------------------------------------------------------------------


def _band_change_spread(track: _Track, pre_idx: int, post_idx: int) -> Optional[float]:
    """Spread (std, dB) of the per-band level change between two 1 s windows; None if unknown."""
    bf = _band_frames(track)
    c = bf["centers_s"]
    pre = (c >= pre_idx) & (c < pre_idx + 1)
    post = (c >= post_idx) & (c < post_idx + 1)
    if not np.any(pre) or not np.any(post):
        return None
    a = 10.0 * np.log10(np.mean(bf["bands"][pre], axis=0) + 1e-20)
    b = 10.0 * np.log10(np.mean(bf["bands"][post], axis=0) + 1e-20)
    use = np.maximum(a, b) > max(float(a.max()), float(b.max())) - 40.0
    if np.count_nonzero(use) < 3:
        return None
    return float(np.std((b - a)[use]))


def _unreferenced_jumps(track: _Track, env_db: np.ndarray, times_s: np.ndarray) -> List[Dict[str, Any]]:
    """No-reference detector: sustained upward steps in 1 s loudness (listen notes only).

    Without a reference a jump cannot be told from a planned build, so it is never a
    failure.  Big jumps are noted as before; a smaller jump is noted when the whole
    spectrum rises together, which is what a gain or automation slip does."""
    n_intro = min(track.n, max(1, int(0.20 * track.sr)))
    intro = np.asarray(track.data[:n_intro], dtype=np.float64)
    intro_start_db = _pow_to_db(float(np.mean(intro ** 2))) if n_intro > 0 else -120.0
    starts_from_fade = intro_start_db < -45.0
    flagged: List[Dict[str, Any]] = []
    n_win = len(env_db)
    for i in range(1, n_win):
        if starts_from_fade and i == 1:
            continue
        if starts_from_fade and i == 2 and (env_db[1] > env_db[0]) and (env_db[2] - env_db[1] < env_db[1] - env_db[0]):
            continue
        candidates: List[Tuple[int, float, float]] = []
        if env_db[i - 1] >= -42.0:
            candidates.append((i - 1, float(env_db[i] - env_db[i - 1]), float(env_db[i - 1])))
        if i >= 2 and env_db[i - 2] >= -42.0 and not (starts_from_fade and i - 2 == 0):
            if env_db[i - 1] > env_db[i - 2] + 1.5:
                candidates.append((i - 2, float(env_db[i] - env_db[i - 2]), float(env_db[i - 2])))
        best = None
        for pre_idx, jump_db, pre_db in candidates:
            if jump_db <= JUMP_EVEN_DB:
                continue
            held = float(env_db[i + 1] - pre_db) if i + 1 < n_win else jump_db
            big = jump_db > JUMP_LISTEN_DB and held >= JUMP_LISTEN_SUSTAIN_DB
            spread = None
            even = False
            if not big and held >= JUMP_EVEN_SUSTAIN_DB:
                spread = _band_change_spread(track, pre_idx, i)
                even = spread is not None and spread <= JUMP_EVEN_SPREAD_DB
            if not (big or even):
                continue
            if spread is None:
                spread = _band_change_spread(track, pre_idx, i)
            even = spread is not None and spread <= JUMP_EVEN_SPREAD_DB
            if best is None or jump_db > best[1]:
                best = (pre_idx, jump_db, pre_db, even, spread)
        if best is None:
            continue
        pre_idx, jump_db, pre_db, even, spread = best
        t_jump = float(times_s[pre_idx + 1])  # the step happened after the last quiet window
        if flagged and abs(t_jump - flagged[-1]["time_s"]) <= 1.05:
            if jump_db > flagged[-1]["jump_db"]:
                flagged[-1].update(jump_db=round(jump_db, 2), post_lufs=round(float(env_db[i]), 2), even=bool(even),
                                   band_spread_db=round(spread, 2) if spread is not None else None)
            continue
        flagged.append({
            "time_s": round(t_jump, 2),
            "jump_db": round(jump_db, 2),
            "pre_lufs": round(pre_db, 2),
            "post_lufs": round(float(env_db[i]), 2),
            "reference_jump_db": 0.0,
            "even": bool(even),
            "band_spread_db": round(spread, 2) if spread is not None else None,
        })
    return flagged


def _referenced_steps(env_db: np.ndarray, ref_env_db: np.ndarray, times_s: np.ndarray) -> List[Dict[str, float]]:
    """Sudden sustained steps in the render-minus-reference loudness difference."""
    n = min(len(env_db), len(ref_env_db))
    if n < 3:
        return []
    r = env_db[:n]
    f = ref_env_db[:n]
    valid = (r > -50.0) & (f > -50.0)
    diff = np.where(valid, r - f, np.nan)
    flagged: List[Dict[str, float]] = []
    for i in range(1, n):
        best = None
        for back in (1, 2):
            p = i - back
            if p < 0 or not (np.isfinite(diff[p]) and np.isfinite(diff[i])):
                continue
            step = float(diff[i] - diff[p])
            if abs(step) <= JUMP_REF_STEP_DB:
                continue
            # sustained: the next window stays shifted by >= 3.5 dB in the same direction
            if i + 1 < n and np.isfinite(diff[i + 1]):
                if np.sign(step) * float(diff[i + 1] - diff[p]) < JUMP_REF_SUSTAIN_DB:
                    continue
            if best is None or abs(step) > abs(best[0]):
                best = (step, p)
        if best is None:
            continue
        step, p = best
        t = float(times_s[p + 1])
        if flagged and abs(t - flagged[-1]["time_s"]) <= 1.05 and np.sign(step) == np.sign(flagged[-1]["jump_db"]):
            if abs(step) > abs(flagged[-1]["jump_db"]):
                flagged[-1]["jump_db"] = round(step, 2)
            continue
        flagged.append({
            "time_s": round(t, 2),
            "jump_db": round(step, 2),
            "pre_lufs": round(float(r[p]), 2),
            "post_lufs": round(float(r[i]), 2),
            "reference_jump_db": round(float(f[i] - f[p]), 2),
        })
    return flagged


def _check_5_sudden_volume_jumps(track: _Track, ref: Optional[_Track], profile: str) -> Dict[str, Any]:
    name = "sudden_volume_jumps"
    title = "Sudden Unmusical Volume-Jump Detector"
    hard: List[str] = []
    soft: List[str] = []
    listen: List[Dict[str, Any]] = []
    warnings: List[str] = []

    times_s, env_db = _short_term_1s_lufs(track)
    # A reference only proves a jump is wrong when it lines up with the render in time.
    aligned_ref = ref is not None and abs(track.duration_s - ref.duration_s) <= 2.5
    if ref is not None and not aligned_ref:
        warnings.append("Reference length differs by more than 2.5 s; jumps are judged without it (listen only).")

    if aligned_ref:
        _, ref_env_db = _short_term_1s_lufs(ref)  # type: ignore[arg-type]
        flagged = _referenced_steps(env_db, ref_env_db, times_s)
        for jmp in flagged:
            hard.append(
                f"Volume step of {jmp['jump_db']:+.2f} dB at {jmp['time_s']:.1f}s that the reference does not have "
                f"({jmp['pre_lufs']:.1f} -> {jmp['post_lufs']:.1f} LUFS; reference moved {jmp['reference_jump_db']:+.1f} dB)."
            )
    else:
        flagged = _unreferenced_jumps(track, env_db, times_s)
        for jmp in flagged:
            soft.append(
                f"Sustained volume jump of +{jmp['jump_db']:.2f} dB at {jmp['time_s']:.1f}s "
                f"({jmp['pre_lufs']:.1f} -> {jmp['post_lufs']:.1f} LUFS; "
                f"{'every band rises together' if jmp['even'] else 'the tone changes too'}; no reference to compare)."
            )
            if jmp["even"]:
                note = (f"The whole mix gets {jmp['jump_db']:.0f} dB louder at {_fmt_time(jmp['time_s'])} without any change "
                        "in tone, which is how a volume automation or gain mistake sounds; check it is meant to be there.")
                severity = 0.55 + 0.04 * float(jmp["jump_db"])
            else:
                note = (f"The level jumps up by {jmp['jump_db']:.0f} dB at {_fmt_time(jmp['time_s'])}; fine for a planned build "
                        "into a louder section, but check it isn't a mute or automation mistake.")
                severity = 0.3 + 0.04 * float(jmp["jump_db"])
            listen.append(_listen_item(5, name, jmp["time_s"], note, severity))

    listen = sorted(listen, key=lambda it: -it["_severity"])[:PER_CHECK_LISTEN_CAP]
    max_step_db = 0.0
    if len(env_db) >= 2:
        prev = env_db[:-1]
        steps = np.diff(env_db)[prev >= -42.0]
        if len(steps):
            max_step_db = float(np.max(steps))

    return _finish_check(
        5, name, title, hard, soft, listen, warnings,
        metrics={
            "window_s": 1.0,
            "hop_s": 1.0,
            "max_active_step_db": round(max_step_db, 2),
            "reference_used": bool(aligned_ref),
            "flagged_jumps": flagged,
        },
        advisory_only=not aligned_ref,
    )


# ---------------------------------------------------------------------------------
# Check 6
# ---------------------------------------------------------------------------------


def _band_frames(track: _Track) -> Dict[str, Any]:
    """Per-frame power in the TONAL_BANDS (8192-point STFT, 50% hop), cached on the track."""
    if track._bands is not None:
        return track._bands
    with track._locks["bands"]:
        if track._bands is None:
            track._bands = _band_frames_of(track)
    return track._bands


def _band_frames_of(track: _Track) -> Dict[str, Any]:
    mono, sr = track.mono, track.sr
    n_fft = 8192 if len(mono) >= 8192 else max(256, 1 << int(np.floor(np.log2(max(len(mono), 256)))))
    hop = max(128, n_fft // 2)
    window = np.hanning(n_fft).astype(np.float32)
    win_norm = float(np.sum(window.astype(np.float64) ** 2))
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))
    band_idx = {b: (int(np.searchsorted(freqs, lo, "left")), int(np.searchsorted(freqs, hi, "left")))
                for b, (lo, hi) in TONAL_BANDS.items()}
    names = list(TONAL_BANDS)

    if len(mono) < n_fft:
        padded = np.zeros(n_fft, dtype=np.float32)
        padded[: len(mono)] = mono
        frame_iter = [padded[None, :]]
        n_frames = 1
    else:
        n_frames = (len(mono) - n_fft) // hop + 1
        frame_iter = (
            np.stack([mono[s : s + n_fft] for s in range(f0 * hop, min(n_frames, f0 + 64) * hop, hop)])
            for f0 in range(0, n_frames, 64)
        )
    tot_list: List[np.ndarray] = []
    band_list: List[np.ndarray] = []
    for frames in frame_iter:
        spec = rfft(frames * window[None, :], axis=1)
        pw = (spec.real.astype(np.float64) ** 2 + spec.imag.astype(np.float64) ** 2) / max(win_norm, EPS)
        cs = np.concatenate([np.zeros((pw.shape[0], 1)), np.cumsum(pw, axis=1)], axis=1)
        tot_list.append(cs[:, -1])
        band_list.append(np.stack([cs[:, band_idx[b][1]] - cs[:, band_idx[b][0]] for b in names], axis=1))
    return {
        "names": names,
        "band_idx": band_idx,
        "n_fft": n_fft,
        "hop": hop,
        "frame_tot": np.concatenate(tot_list),
        "bands": np.concatenate(band_list, axis=0),
        "centers_s": (np.arange(n_frames) * hop + 0.5 * n_fft) / float(sr),
    }


def _tonal_profile(track: _Track) -> Tuple[Dict[str, float], int]:
    """Band balance relative to 500-2000 Hz over active frames, plus static hiss bursts."""
    bf = _band_frames(track)
    names, band_idx, n_fft, hop = bf["names"], bf["band_idx"], bf["n_fft"], bf["hop"]
    frame_tot, bands = bf["frame_tot"], bf["bands"]
    sr = track.sr

    frame_tot_db = _db_array(frame_tot)
    peak_frame_db = float(np.max(frame_tot_db)) if len(frame_tot_db) else -120.0
    active = frame_tot_db >= max(-55.0, peak_frame_db - 30.0)
    sel = bands[active] if np.any(active) else bands
    band_pow = np.mean(sel, axis=0)
    mid_i = names.index("mid_ref_500_2000")
    mid_pow = max(float(band_pow[mid_i]), 1e-18)
    rel = {b: round(float(10.0 * np.log10(max(float(band_pow[k]), 1e-18) / mid_pow)), 2) for k, b in enumerate(names)}

    static_bursts = 0
    hiss_i = names.index("air_hiss_7000_14000")
    if len(bands) >= 3 and band_idx["air_hiss_7000_14000"][1] > band_idx["air_hiss_7000_14000"][0]:
        f_mid = bands[:, mid_i] + 1e-18
        f_hiss = bands[:, hiss_i] + 1e-18
        f_hiss_dbfs = 10.0 * np.log10((2.0 * f_hiss) / float(n_fft))
        ratio_db = 10.0 * np.log10(f_hiss / f_mid)
        burst = (ratio_db > 2.5) & (f_hiss_dbfs > -38.0)
        min_run = max(2, int(np.ceil(0.30 / (hop / float(sr)))))
        d = np.diff(np.concatenate(([False], burst, [False])).astype(np.int8))
        runs = np.flatnonzero(d == -1) - np.flatnonzero(d == 1)
        static_bursts = int(np.sum(runs >= min_run))
    return rel, static_bursts


def _check_6_tonal_balance_corridor(track: _Track, profile: str, ref: Optional[_Track]) -> Dict[str, Any]:
    name = "tonal_balance_corridor"
    title = "Tonal Balance Corridor: Mud, Sub-Bass Floor, Harshness & Static Hiss"
    hard: List[str] = []
    soft: List[str] = []
    listen: List[Dict[str, Any]] = []
    warnings: List[str] = []

    rel, static_bursts = _tonal_profile(track)
    sub_rel = rel["sub_bass_35_120"]
    mud_rel = rel["low_mid_mud_250_500"]
    harsh_rel = rel["harshness_2500_5500"]
    hiss_rel = rel["air_hiss_7000_14000"]

    # Absolute corridor (unchanged): extreme imbalance is a fault in any genre.
    if profile in ("master", "premaster", "remix"):
        if sub_rel < -14.0:
            hard.append(f"Missing sub-bass foundation (35–120 Hz is {sub_rel:+.2f} dB relative to 500–2000 Hz; minimum -14.0 dB).")
        elif sub_rel > 14.0:
            hard.append(f"Excessive sub-bass boom (35–120 Hz is {sub_rel:+.2f} dB relative to 500–2000 Hz; maximum +14.0 dB).")
    if mud_rel > 5.5:
        hard.append(f"Excessive low-mid mud buildup (250–500 Hz is {mud_rel:+.2f} dB relative to 500–2000 Hz; maximum +5.5 dB).")
    if harsh_rel > 3.5:
        hard.append(f"Piercing upper-mid harshness (2.5–5.5 kHz is {harsh_rel:+.2f} dB relative to 500–2000 Hz; maximum +3.5 dB).")
    if hiss_rel > 1.0:
        hard.append(f"Excessive high-band static/hiss balance (7–14 kHz is {hiss_rel:+.2f} dB relative to 500–2000 Hz; maximum +1.0 dB).")
    if static_bursts > 0:
        hard.append(f"Detected {static_bursts} high-band (7–14 kHz) static hiss burst(s) exceeding mid-band by > +2.5 dB.")

    ref_rel: Optional[Dict[str, float]] = None
    deviations: Dict[str, float] = {}
    if ref is not None:
        ref_rel, _ = _tonal_profile(ref)
        for b in TONAL_BANDS:
            if b == "mid_ref_500_2000":
                continue
            dev = round(float(rel[b] - ref_rel[b]), 2)
            deviations[b] = dev
            if abs(dev) > TONAL_REF_TOL_DB:
                lo, hi = TONAL_BANDS[b]
                msg = (f"Tonal balance moved vs reference: {lo:.0f}–{hi:.0f} Hz is {dev:+.2f} dB relative to 500–2000 Hz "
                       f"compared with the reference (tolerance ±{TONAL_REF_TOL_DB:.1f} dB).")
                if profile == "remix":
                    soft.append(msg)
                    listen.append(_listen_item(6, name, None,
                        f"The {lo:.0f}–{hi:.0f} Hz range is {dev:+.1f} dB different from the reference; fine for a remix, "
                        "but make sure that change in tone is on purpose.", 0.3 + 0.05 * abs(dev)))
                else:
                    hard.append(msg)
    else:
        # No reference: the hard corridor above stays wide (genres differ).  Upper mids
        # stronger than any approved master get a listen note.  (No such note for low mids:
        # approved warm mixes already reach +5.0 dB, so it would mostly flag good songs.)
        if HARSH_LISTEN_DB < harsh_rel <= 3.5:
            soft.append(f"Upper mids (2.5–5.5 kHz) at {harsh_rel:+.2f} dB relative to 500–2000 Hz are forward "
                        "(approved masters sit at -7.4 dB or lower).")
            listen.append(_listen_item(6, name, None,
                "The upper mids (2.5–5.5 kHz) are unusually strong compared with the mids; listen for harshness on vocals and cymbals.",
                0.3 + 0.05 * (harsh_rel - HARSH_LISTEN_DB)))

    return _finish_check(
        6, name, title, hard, soft, listen, warnings,
        metrics={
            "bands_rel_mid_db": rel,
            "static_hiss_bursts": static_bursts,
            "reference_bands_rel_mid_db": ref_rel,
            "deviation_vs_reference_db": deviations or None,
        },
        advisory_only=False,
    )


# ---------------------------------------------------------------------------------
# Check 7
# ---------------------------------------------------------------------------------


def _warble_scan(mono: np.ndarray, sr: int, win_s: float = 0.5, hop_s: float = 0.1,
                 fmin: float = 150.0, fmax: float = 5000.0, max_carriers: int = 8,
                 carriers: Optional[Dict[int, np.ndarray]] = None) -> np.ndarray:
    """Per-window shared 18-45 Hz amplitude modulation across the strongest tonal partials.

    For each 0.5 s window the strongest (<= 8) spectral peaks between 150 Hz and 5 kHz are
    taken as carriers.  Each carrier's envelope is recovered from the +-48 Hz band around it
    and its modulation spectrum normalised by its own DC.  A compressor/limiter gain wobble
    modulates every partial it touches with the same rate and phase, while musical beating
    between neighbouring partials gives each carrier its own rate and phase.  So the score is
    the amplitude-weighted *coherent* modulation index across carriers, with its coherence
    (rho), how many carriers carry it, and how sharp the modulation peak is.

    Returns rows: [time_s, m, f_mod_hz, n_mod_carriers, rho, peakiness, n_carriers, steady].
    When ``carriers`` is a dict, the carrier frequencies of every window with m >= the
    warble threshold are stored in it under the row index.
    """
    L = int(round(win_s * sr))
    L += L % 2
    hop = max(1, int(round(hop_s * sr)))
    n = len(mono)
    if n < L or sr < 8000:
        return np.zeros((0, 8))
    starts = np.arange(0, n - L + 1, hop)
    w = np.hanning(L).astype(np.float32)
    wnorm = float(np.sum(w.astype(np.float64) ** 2))
    df = sr / float(L)
    B = int(np.ceil(48.0 / df))
    NZ = 1 << int(np.ceil(np.log2(2 * B + 2)))
    env_sr = NZ * df
    NF = 4 * NZ
    ef = np.fft.rfftfreq(NF, 1.0 / env_sr)
    fidx = np.flatnonzero((ef >= 18.0) & (ef <= 45.0))
    ctx_mask = (ef >= 10.0) & (ef <= 90.0)
    k_lo = max(B + 2, int(fmin / df))
    k_hi = min(L // 2 - B - 2, int(fmax / df))
    if k_hi - k_lo < 8 or len(fidx) == 0:
        return np.zeros((0, 8))
    sep = int(np.ceil(60.0 / df))
    ln20 = float(np.log(20.0))
    ln1000 = float(np.log(1000.0))
    third = L // 3
    rows: List[List[float]] = []
    for b0 in range(0, len(starts), 64):
        st = starts[b0 : b0 + 64]
        raw = np.stack([mono[s : s + L] for s in st])
        sub_db = 10.0 * np.log10(np.stack([np.mean(raw[:, k * third : (k + 1) * third].astype(np.float64) ** 2, axis=1)
                                           for k in range(3)], axis=1) + 1e-20)
        X = rfft(raw * w[None, :], axis=1)
        P = X.real.astype(np.float64) ** 2 + X.imag.astype(np.float64) ** 2
        band = P[:, k_lo:k_hi]
        lvl_db = 10.0 * np.log10(2.0 * band.sum(axis=1) / (wnorm * L) + 1e-20)
        logp = np.log(band + 1e-30)
        floor = uniform_filter1d(logp, 51, axis=1)
        for i in range(len(st)):
            if lvl_db[i] < -45.0:
                continue
            lp = logp[i]
            pr = lp - floor[i]
            core = lp[2:-2]
            cand = np.flatnonzero((core >= lp[1:-3]) & (core >= lp[3:-1]) & (core >= lp[:-4]) & (core >= lp[4:])
                                  & (pr[2:-2] >= ln20)) + 2
            if len(cand) < 2:
                continue
            cand = cand[np.argsort(lp[cand])[::-1]]
            top = lp[cand[0]]
            chosen: List[int] = []
            for c in cand.tolist():
                if lp[c] < top - ln1000:
                    break
                if all(abs(c - q) >= sep for q in chosen):
                    chosen.append(c)
                    if len(chosen) >= max_carriers:
                        break
            if len(chosen) < 2:
                continue
            ch_idx = np.asarray(chosen)
            kc = ch_idx + k_lo
            Z = np.zeros((len(kc), NZ), dtype=np.complex64)
            for jj, k in enumerate(kc.tolist()):
                Z[jj, : B + 1] = X[i, k : k + B + 1]
                Z[jj, -B:] = X[i, k - B : k]
            env = np.abs(ifft(Z, axis=1))
            E = np.fft.rfft(env, n=NF, axis=1)
            N = E / (E[:, :1].real + 1e-20)
            amp = np.sqrt(np.exp(lp[ch_idx]))
            aw = amp / amp.sum()
            G = (aw[:, None] * N).sum(axis=0)
            m_all = 2.0 * np.abs(G)
            den = (aw[:, None] * np.abs(N) ** 2).sum(axis=0) + 1e-20
            fi = int(fidx[int(np.argmax(m_all[fidx]))])
            m = float(m_all[fi])
            fstar = float(ef[fi])
            rho = float(np.abs(G[fi]) ** 2 / den[fi])
            k_mod = int(np.sum(2.0 * np.abs(N[:, fi]) >= 0.08))
            ctx = ctx_mask & (np.abs(ef - fstar) > 4.0)
            peak = m * m / (float(np.median(m_all[ctx] ** 2)) + 1e-12)
            steady = float((sub_db[i].max() - sub_db[i].min()) <= 6.0)
            if carriers is not None and m >= WARBLE_M_MIN:
                carriers[len(rows)] = (kc * df).astype(np.float64)
            rows.append([(st[i] + 0.5 * L) / float(sr), m, fstar, k_mod, rho, peak, len(kc), steady])
    return np.asarray(rows, dtype=np.float64) if rows else np.zeros((0, 8))


def _modulation_at(mono: np.ndarray, sr: int, t_center: float, carriers_hz: np.ndarray, f_mod: float,
                   win_s: float = 0.5) -> float:
    """Shared modulation index at f_mod for the given carriers in one window (same maths as the scan)."""
    L = int(round(win_s * sr))
    L += L % 2
    s0 = int(round(t_center * sr)) - L // 2
    if s0 < 0 or s0 + L > len(mono) or len(carriers_hz) == 0:
        return 0.0
    w = np.hanning(L)
    X = rfft(np.asarray(mono[s0 : s0 + L], dtype=np.float64) * w)
    df = sr / float(L)
    B = int(np.ceil(48.0 / df))
    NZ = 1 << int(np.ceil(np.log2(2 * B + 2)))
    NF = 4 * NZ
    ef = np.fft.rfftfreq(NF, 1.0 / (NZ * df))
    fi = int(np.argmin(np.abs(ef - f_mod)))
    kc = np.clip(np.round(np.asarray(carriers_hz) / df).astype(int), B, len(X) - B - 2)
    Z = np.zeros((len(kc), NZ), dtype=np.complex128)
    for jj, k in enumerate(kc.tolist()):
        Z[jj, : B + 1] = X[k : k + B + 1]
        Z[jj, -B:] = X[k - B : k]
    env = np.abs(ifft(Z, axis=1))
    E = np.fft.rfft(env, n=NF, axis=1)
    N = E / (E[:, :1].real + 1e-20)
    amp = np.abs(X[kc]) + 1e-20
    aw = amp / amp.sum()
    return float(2.0 * np.abs((aw[:, None] * N).sum(axis=0)[fi]))


def _warble_flags(rows: np.ndarray) -> np.ndarray:
    if len(rows) == 0:
        return np.zeros(0, dtype=bool)
    return (
        (rows[:, 1] >= WARBLE_M_MIN)
        & (rows[:, 4] >= WARBLE_RHO_MIN)
        & (rows[:, 3] >= WARBLE_MIN_CARRIERS)
        & (rows[:, 3] >= WARBLE_CARRIER_FRACTION * rows[:, 6])
        & (rows[:, 5] >= WARBLE_PEAKINESS_MIN)
        & (rows[:, 7] > 0.5)
    )


def _check_7_compressor_warble_flutter(track: _Track, ref: Optional[_Track]) -> Dict[str, Any]:
    name = "compressor_warble_flutter"
    title = "Compressor Fast-Release Warble / Amplitude-Flutter Detector"
    if track.duration_s < 0.6 or track.sr < 8000:
        return _make_check(7, name, title, ok=True, skipped=True, advisory=ref is None,
                           metrics={"max_modulation_index": 0.0, "warble_windows": 0})
    hard: List[str] = []
    soft: List[str] = []
    listen: List[Dict[str, Any]] = []
    warnings: List[str] = []

    carriers: Dict[int, np.ndarray] = {}
    rows = _warble_scan(track.mono, track.sr, carriers=carriers)
    flags = _warble_flags(rows)
    use_ref = ref is not None and ref.sr >= 8000 and ref.duration_s >= 0.6

    # group flagged windows into events (windows overlap; 0.3 s gap merges)
    events: List[Dict[str, Any]] = []
    for i in np.flatnonzero(flags):
        r = rows[i]
        t, m, fm = float(r[0]), float(r[1]), float(r[2])
        # How much of the surrounding +-10 s is itself strongly modulated.  A lone burst
        # stands out from steady music; a tremolo-like texture lights up its whole section.
        near = (np.abs(rows[:, 0] - t) <= 10.0) & (np.abs(rows[:, 0] - t) > 0.6)
        busy = float(np.mean(rows[near, 1] >= 0.15)) if np.any(near) else 0.0
        score = m * (1.0 - busy)
        if events and t - events[-1]["end_s"] <= 0.3:
            ev = events[-1]
            ev["end_s"] = t
            ev["windows"] += 1
            if m > ev["modulation_index"]:
                ev.update(time_s=round(t, 2), modulation_index=round(m, 3), mod_freq_hz=round(fm, 1), _row=int(i))
            ev["_score"] = max(ev["_score"], score)
        else:
            events.append({"time_s": round(t, 2), "start_s": t, "end_s": t, "windows": 1,
                           "modulation_index": round(m, 3), "mod_freq_hz": round(fm, 1), "_score": score,
                           "_row": int(i)})

    for ev in events:
        ev["start_s"] = round(ev["start_s"], 2)
        ev["end_s"] = round(ev["end_s"], 2)
        if use_ref:
            # Same window, same partials, same modulation rate in the reference: music that
            # really moves like this (tremolo, beating) measures the same there.
            row = rows[ev["_row"]]
            ref_m = _modulation_at(ref.mono, ref.sr, float(row[0]), carriers.get(ev["_row"], np.zeros(0)),  # type: ignore[union-attr]
                                   float(row[2]))
            ev["reference_modulation_index"] = round(ref_m, 3)
            if ref_m >= 0.5 * ev["modulation_index"]:
                ev["in_reference"] = True
                continue
            ev["in_reference"] = False
            hard.append(
                f"{ev['mod_freq_hz']:.0f} Hz amplitude flutter (shared modulation index {ev['modulation_index']:.2f}) at "
                f"{ev['time_s']:.2f}s that the reference does not have (reference {ref_m:.2f})."
            )
        else:
            soft.append(
                f"Possible {ev['mod_freq_hz']:.0f} Hz compressor/limiter flutter at {ev['time_s']:.2f}s "
                f"(shared modulation index {ev['modulation_index']:.2f} across the main partials)."
            )

    if not use_ref and events:
        # One listen note per passage: events less than 25 s apart are the same passage.
        groups: List[List[Dict[str, Any]]] = []
        for ev in events:
            if groups and ev["start_s"] - groups[-1][-1]["end_s"] <= 25.0:
                groups[-1].append(ev)
            else:
                groups.append([ev])
        for grp in groups:
            top = max(grp, key=lambda e: e["_score"])
            lo_hz = min(e["mod_freq_hz"] for e in grp)
            hi_hz = max(e["mod_freq_hz"] for e in grp)
            rate = f"{lo_hz:.0f} Hz" if round(lo_hz) == round(hi_hz) else f"{lo_hz:.0f}-{hi_hz:.0f} Hz"
            if len(grp) == 1:
                where = f"around {_fmt_time(top['time_s'])}"
            else:
                where = f"in a few spots between {_fmt_time(grp[0]['start_s'])} and {_fmt_time(grp[-1]['end_s'])}"
            listen.append(_listen_item(7, name, top["time_s"],
                f"There may be a fast {rate} flutter (a compressor or limiter pumping too fast) {where}; "
                "listen on headphones for a buzzy, warbling sound.",
                0.35 + max(e["_score"] for e in grp)))
    for ev in events:
        ev.pop("_score", None)
        ev.pop("_row", None)

    listen = sorted(listen, key=lambda it: -it["_severity"])[:WARBLE_LISTEN_CAP]
    worst = max(events, key=lambda e: e["modulation_index"]) if events else None
    max_m = float(np.max(rows[:, 1])) if len(rows) else 0.0
    return _finish_check(
        7, name, title, hard, soft, listen, warnings,
        metrics={
            "max_modulation_index": round(worst["modulation_index"], 3) if worst else 0.0,
            "max_raw_modulation_index": round(max_m, 3),
            "threshold_modulation_index": WARBLE_M_MIN,
            "worst_mod_freq_hz": worst["mod_freq_hz"] if worst else None,
            "worst_time_s": worst["time_s"] if worst else None,
            "warble_windows": int(np.count_nonzero(flags)),
            "windows_scanned": int(len(rows)),
            "reference_used": use_ref,
            "events": events[:6],
        },
        advisory_only=not use_ref,
    )


# ---------------------------------------------------------------------------------
# Check 8
# ---------------------------------------------------------------------------------


def _corr_from_sums(n: int, sl: float, sr_: float, sll: float, srr: float, slr: float) -> float:
    if n <= 1:
        return 1.0
    var_l = max(0.0, sll / n - (sl / n) ** 2)
    var_r = max(0.0, srr / n - (sr_ / n) ** 2)
    sd_l, sd_r = np.sqrt(var_l), np.sqrt(var_r)
    if sd_l < 1e-9 and sd_r < 1e-9:
        return 1.0
    if sd_l < 1e-9 or sd_r < 1e-9:
        return 0.0
    c = (slr / n - (sl / n) * (sr_ / n)) / (sd_l * sd_r)
    return float(np.clip(c, -1.0, 1.0)) if np.isfinite(c) else 0.0


def _stereo_sums(x: np.ndarray) -> Tuple[float, float, float, float, float]:
    xl = x[:, 0]
    xr = x[:, 1]
    return float(xl.sum()), float(xr.sum()), float(np.dot(xl, xl)), float(np.dot(xr, xr)), float(np.dot(xl, xr))


def _check_8_stereo_phase_and_mono_compat(track: _Track) -> Tuple[Dict[str, Any], Optional[float], Optional[float], Optional[float]]:
    name = "stereo_phase_and_mono_compat"
    title = "Stereo Phase & Mono Fold-Down Compatibility Gate"
    hard: List[str] = []
    soft: List[str] = []
    listen: List[Dict[str, Any]] = []
    warnings: List[str] = []
    data = track.data
    sr = track.sr
    n = track.n

    if track.channels < 2 or n == 0:
        check = _make_check(8, name, title, ok=True,
                            warnings=["Mono audio input (1 channel); L/R phase correlation defaults to +1.0."],
                            metrics={"is_mono": True, "lr_correlation": 1.0, "lr_correlation_below_150hz": 1.0,
                                     "mono_folddown_loss_db": 0.0})
        return check, 1.0, 1.0, 0.0

    acc = np.zeros(5)
    for s in range(0, n, BLOCK):
        acc += np.asarray(_stereo_sums(np.asarray(data[s : s + BLOCK, :2], dtype=np.float64)))
    sl, sr_, sll, srr, slr = acc.tolist()
    lr_corr = _corr_from_sums(n, sl, sr_, sll, srr, slr)
    p_stereo = 0.5 * (sll + srr) / n
    p_mono = 0.25 * (sll + 2.0 * slr + srr) / n
    if p_stereo <= 1e-14:
        fold_loss_db = 0.0
    elif p_mono <= 1e-16:
        fold_loss_db = 99.0
    else:
        fold_loss_db = float(max(0.0, 10.0 * np.log10(p_stereo / p_mono)))

    sub_corr = 1.0
    sub_level_dbfs = -120.0
    sub_fold_loss_db = 0.0
    if n >= 32 and sr > 500:
        sos_sub = butter(4, min(150.0, 0.45 * sr), btype="lowpass", fs=sr, output="sos")
        sacc = np.zeros(5)
        for _, _, yb in _sos_blocks(sos_sub, data[:, :2]):
            sacc += np.asarray(_stereo_sums(yb))
        a_l, a_r, a_ll, a_rr, a_lr = sacc.tolist()
        sub_power = 0.5 * (a_ll + a_rr) / n
        sub_level_dbfs = _pow_to_db(sub_power)
        if sub_level_dbfs > -60.0:
            sub_corr = _corr_from_sums(n, a_l, a_r, a_ll, a_rr, a_lr)
            sub_mono = 0.25 * (a_ll + 2.0 * a_lr + a_rr) / n
            sub_fold_loss_db = float(max(0.0, 10.0 * np.log10(sub_power / max(sub_mono, 1e-16))))

    if lr_corr < 0.15:
        hard.append(f"Overall L/R stereo correlation {lr_corr:+.3f} is below +0.15 minimum.")
    if sub_level_dbfs > -60.0 and sub_corr < SUB_CORR_HARD_MIN:
        hard.append(
            f"Sub-bass (< 150 Hz) L/R correlation {sub_corr:+.3f} is below +{SUB_CORR_HARD_MIN:.2f} minimum "
            f"({sub_fold_loss_db:.1f} dB of low end lost in mono)."
        )
    elif sub_level_dbfs > -60.0 and sub_corr < SUB_CORR_LISTEN_MIN:
        soft.append(f"Sub-bass (< 150 Hz) L/R correlation {sub_corr:+.3f} is wide ({sub_fold_loss_db:.1f} dB mono loss).")
        listen.append(_listen_item(8, name, None,
            f"The low end is quite wide in stereo (correlation {sub_corr:.2f}); check that the bass still sounds full in mono.",
            0.3 + (SUB_CORR_LISTEN_MIN - sub_corr)))
    if fold_loss_db > 3.0:
        hard.append(f"Mono fold-down RMS loss {fold_loss_db:.2f} dB exceeds 3.0 dB maximum (severe phase cancellation).")

    check = _finish_check(
        8, name, title, hard, soft, listen, warnings,
        metrics={
            "is_mono": False,
            "lr_correlation": round(lr_corr, 3),
            "lr_correlation_below_150hz": round(sub_corr, 3),
            "sub_150hz_level_dbfs": round(sub_level_dbfs, 2),
            "sub_150hz_mono_loss_db": round(sub_fold_loss_db, 2),
            "mono_folddown_loss_db": round(fold_loss_db, 2),
        },
        advisory_only=False,
    )
    return check, lr_corr, sub_corr, fold_loss_db


# ---------------------------------------------------------------------------------
# Check 9
# ---------------------------------------------------------------------------------


def _extract_backing_proxy_frame_db(track: _Track, frame_s: float = 0.25) -> Tuple[np.ndarray, np.ndarray]:
    """Vocal-band Mid (300-3400 Hz) vs low + high + Side backing proxy in 0.25 s blocks."""
    sr = track.sr
    data = track.data
    step = max(1, int(round(frame_s * sr)))
    n_frames = track.n // step
    sos_vox = butter(4, [300.0, min(3400.0, 0.45 * sr)], btype="bandpass", fs=sr, output="sos")
    sos_low = butter(4, min(200.0, 0.45 * sr), btype="lowpass", fs=sr, output="sos")
    sos_hi = butter(4, min(4800.0, 0.45 * sr), btype="highpass", fs=sr, output="sos") if sr > 10500 else None

    if track.n == 0:                          # an empty file: nothing to filter (sosfilt fails on no samples)
        return np.array([-120.0]), np.array([-120.0])
    if n_frames == 0:
        mid = np.asarray(track.mono, dtype=np.float64)
        side = (0.5 * (data[:, 0].astype(np.float64) - data[:, 1])) if track.channels >= 2 else np.zeros_like(mid)
        v = sosfilt(sos_vox, mid)
        lo = sosfilt(sos_low, mid)
        hi = sosfilt(sos_hi, mid) if sos_hi is not None else np.zeros_like(mid)
        b_pow = float(np.mean(lo ** 2) + np.mean(hi ** 2) + np.mean(side ** 2))
        return np.array([_pow_to_db(float(np.mean(v ** 2)))]), np.array([_pow_to_db(b_pow)])

    v_ms = np.zeros(n_frames)
    b_ms = np.zeros(n_frames)
    block = step * max(1, BLOCK // step)
    zi_v = np.zeros((sos_vox.shape[0], 2))
    zi_l = np.zeros((sos_low.shape[0], 2))
    zi_h = np.zeros((sos_hi.shape[0], 2)) if sos_hi is not None else None
    for s in range(0, n_frames * step, block):
        e = min(n_frames * step, s + block)
        blk = np.asarray(data[s:e], dtype=np.float64)
        if track.channels >= 2:
            mid = 0.5 * (blk[:, 0] + blk[:, 1])
            side = 0.5 * (blk[:, 0] - blk[:, 1])
        else:
            mid = blk[:, 0]
            side = np.zeros_like(mid)
        v, zi_v = sosfilt(sos_vox, mid, zi=zi_v)
        lo, zi_l = sosfilt(sos_low, mid, zi=zi_l)
        if sos_hi is not None:
            hi, zi_h = sosfilt(sos_hi, mid, zi=zi_h)
        else:
            hi = np.zeros_like(mid)
        nf = (e - s) // step
        f0 = s // step
        v_ms[f0 : f0 + nf] = np.mean(v.reshape(nf, step) ** 2, axis=1)
        b_ms[f0 : f0 + nf] = (np.mean(lo.reshape(nf, step) ** 2, axis=1) + np.mean(hi.reshape(nf, step) ** 2, axis=1)
                              + np.mean(side.reshape(nf, step) ** 2, axis=1))
    return _db_array(v_ms), _db_array(b_ms)


def _median_snr(vox_db: np.ndarray, back_db: np.ndarray) -> Optional[float]:
    audible = vox_db[vox_db > -45.0]
    if len(audible) == 0:
        return None
    p90 = float(np.percentile(audible, 90))
    mask = (vox_db >= max(-40.0, p90 - 15.0)) & (back_db > -45.0)
    if not np.any(mask):
        return None
    return float(np.median(vox_db[mask] - back_db[mask]))


def _check_9_vocal_snr_and_anti_acapella(
    track: _Track,
    vocal_stem_path: Optional[Union[str, Path]],
    backing_stem_path: Optional[Union[str, Path]],
    ref: Optional[_Track],
) -> Dict[str, Any]:
    name = "vocal_snr_and_anti_acapella"
    title = "Vocal-to-Backing SNR & Anti-Bare-Acapella Gate"
    hard: List[str] = []
    soft: List[str] = []
    listen: List[Dict[str, Any]] = []
    warnings: List[str] = []
    frame_s = 0.25
    stems = vocal_stem_path is not None and backing_stem_path is not None
    buried_threshold_db = -9.0

    if stems:
        vox_raw, vox_sr, _ = _read_audio(vocal_stem_path)  # type: ignore[arg-type]
        vox_db = _db_array(_frame_ms(vox_raw, max(1, int(round(frame_s * vox_sr)))))
        del vox_raw
        back_raw, back_sr, _ = _read_audio(backing_stem_path)  # type: ignore[arg-type]
        back_db = _db_array(_frame_ms(back_raw, max(1, int(round(frame_s * back_sr)))))
        del back_raw
        n = min(len(vox_db), len(back_db))
        vox_db, back_db = vox_db[:n], back_db[:n]
        mode = "stems"
    else:
        if (vocal_stem_path is None) != (backing_stem_path is None):
            warnings.append("Only one of --vocal-stem / --backing-stem was provided; falling back to Mid/Side vocal-band estimation.")
        vox_db, back_db = _extract_backing_proxy_frame_db(track, frame_s=frame_s)
        mode = "mid_side_estimate"

    ref_vox_db = ref_back_db = None
    ref_snr = None
    if ref is not None:
        ref_vox_db, ref_back_db = _extract_backing_proxy_frame_db(ref, frame_s=frame_s)
        if mode == "mid_side_estimate":
            ref_snr = _median_snr(ref_vox_db, ref_back_db)

    # Stems make the vocal level a measurement (hard).  The Mid/Side estimate is a guess
    # (approved masters estimate -11.2 / -10.2 dB), so alone it is a listen note; with a
    # reference it becomes a hard check on how far the vocal fell relative to the reference.
    median_snr_db = _median_snr(vox_db, back_db)
    dropouts: List[Dict[str, float]] = []
    if median_snr_db is not None:
        if mode == "stems":
            if median_snr_db < buried_threshold_db:
                hard.append(f"Buried vocals (stems): median vocal-to-backing SNR {median_snr_db:+.2f} dB is below {buried_threshold_db:+.1f} dB threshold.")
        elif ref_snr is not None:
            if median_snr_db < ref_snr - 4.0:
                hard.append(f"Vocal band dropped vs reference: estimated vocal-to-backing {median_snr_db:+.2f} dB vs reference {ref_snr:+.2f} dB (> 4 dB lower).")
        elif median_snr_db < buried_threshold_db:
            soft.append(f"Possibly buried vocals (mid_side_estimate): median vocal-to-backing estimate {median_snr_db:+.2f} dB is below {buried_threshold_db:+.1f} dB.")
            listen.append(_listen_item(9, name, None,
                f"The vocal may be sitting low in the mix (estimated {abs(median_snr_db):.0f} dB under the backing); "
                "check that the words are easy to follow.", 0.3 + 0.03 * (buried_threshold_db - median_snr_db)))

    audible = vox_db[vox_db > -45.0]
    if len(audible) > 0:
        vox_p90 = float(np.percentile(audible, 90))
        full_vox_floor = max(-34.0, vox_p90 - 12.0)
        bare = (back_db < -45.0) & (vox_db >= full_vox_floor)
        min_frames = int(np.ceil(3.0 / frame_s))
        if np.any(bare):
            d = np.diff(np.concatenate(([False], bare, [False])).astype(np.int8))
            for s_idx, e_idx in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)):
                if (e_idx - s_idx) < min_frames:
                    continue
                t0, t1 = float(s_idx) * frame_s, float(e_idx) * frame_s
                if ref_back_db is not None and len(ref_back_db) > s_idx:
                    r_slice = ref_back_db[s_idx : min(len(ref_back_db), e_idx)]
                    if len(r_slice) > 0 and float(np.percentile(r_slice, 75)) < -44.0:
                        continue
                min_back = float(np.min(back_db[s_idx:e_idx]))
                mean_vox = float(np.mean(vox_db[s_idx:e_idx]))
                dropouts.append({"start_s": round(t0, 2), "end_s": round(t1, 2), "duration_s": round(t1 - t0, 2),
                                 "min_backing_dbfs": round(min_back, 2), "mean_vocal_dbfs": round(mean_vox, 2)})
                msg = (f"Unintended bare-acapella dropout ({mode}): backing dropped to {min_back:.1f} dBFS "
                       f"(< -45 dBFS) while vocal sang at {mean_vox:.1f} dBFS from {t0:.2f}s to {t1:.2f}s ({t1 - t0:.2f}s >= 3.0s).")
                if mode == "stems" or ref is not None:
                    hard.append(msg)
                else:
                    soft.append(msg)
                    listen.append(_listen_item(9, name, t0,
                        f"The backing seems to drop out for {t1 - t0:.1f} seconds at {_fmt_time(t0)} while the vocal keeps going; "
                        "make sure that a cappella moment is intended.", 0.5 + 0.05 * (t1 - t0)))

    # one check can't crowd out the others: a long a cappella-heavy song made all 8 top-level notes check 9's
    listen = sorted(listen, key=lambda it: -it["_severity"])[:PER_CHECK_LISTEN_CAP]
    return _finish_check(
        9, name, title, hard, soft, listen, warnings,
        metrics={
            "mode": mode,
            "median_vocal_to_backing_snr_db": round(median_snr_db, 2) if median_snr_db is not None else None,
            "reference_vocal_to_backing_snr_db": round(ref_snr, 2) if ref_snr is not None else None,
            "min_snr_threshold_db": buried_threshold_db,
            "bare_acapella_dropouts": dropouts,
        },
        advisory_only=(mode != "stems" and ref is None),
    )


# ---------------------------------------------------------------------------------
# Check 10
# ---------------------------------------------------------------------------------


def _window_edge_dbfs(track: _Track) -> Tuple[float, float, float, float]:
    """Return (first_50ms_db, first_250ms_db, final_250ms_db, final_100ms_db)."""
    n, sr = track.n, track.sr
    if n == 0 or sr <= 0:
        return -120.0, -120.0, -120.0, -120.0
    data = track.data
    n50 = max(1, min(n, int(round(0.05 * sr))))
    n100 = max(1, min(n, int(round(0.10 * sr))))
    n250 = max(1, min(n, int(round(0.25 * sr))))

    def _ms(x: np.ndarray) -> float:
        x = np.asarray(x, dtype=np.float64)
        return float(np.mean(x * x))

    return (_pow_to_db(_ms(data[:n50])), _pow_to_db(_ms(data[:n250])),
            _pow_to_db(_ms(data[-n250:])), _pow_to_db(_ms(data[-n100:])))


def _body_median_dbfs(track: _Track) -> float:
    db = _db_array(track.frames_ms(0.10))
    active = db[db > -50.0]
    return float(np.median(active)) if len(active) > 0 else -120.0


def _check_10_intro_outro_envelope(track: _Track, profile: str, ref: Optional[_Track]) -> Dict[str, Any]:
    reasons: List[str] = []
    warnings: List[str] = []
    first_50_db, first_250_db, final_250_db, final_100_db = _window_edge_dbfs(track)
    body_db = _body_median_dbfs(track)
    ref_metrics: Dict[str, Optional[float]] = {"ref_first_250ms_dbfs": None, "ref_final_100ms_dbfs": None}

    if profile in NON_LOOP_PROFILES and final_100_db > -22.0:
        reasons.append(
            f"Abrupt hard-chopped ending: final 100 ms RMS is {final_100_db:.2f} dBFS "
            "(exceeds -22.0 dBFS ceiling for non-loop delivery)."
        )

    if ref is not None and ref.n > 0:
        _, ref_first_250_db, _, ref_final_100_db = _window_edge_dbfs(ref)
        ref_body_db = _body_median_dbfs(ref)
        ref_metrics["ref_first_250ms_dbfs"] = round(ref_first_250_db, 2)
        ref_metrics["ref_final_100ms_dbfs"] = round(ref_final_100_db, 2)
        ref_intro_atten = ref_body_db - ref_first_250_db
        ren_intro_atten = body_db - first_250_db
        if ref_intro_atten >= 12.0 and ren_intro_atten < (ref_intro_atten - 9.0) and first_250_db > -30.0:
            reasons.append(
                f"Intro fade-in slope lost vs reference: render first 250 ms is {first_250_db:.1f} dBFS "
                f"({ren_intro_atten:.1f} dB below body) vs reference {ref_first_250_db:.1f} dBFS "
                f"({ref_intro_atten:.1f} dB below body)."
            )
        if ref_final_100_db <= -55.0 and final_100_db > -48.0:
            reasons.append(
                f"Outro fade-out tail failed to reach clean -55 dBFS decay matched to reference "
                f"(render final 100 ms {final_100_db:.1f} dBFS vs reference {ref_final_100_db:.1f} dBFS)."
            )
    elif profile in NON_LOOP_PROFILES and -55.0 < final_100_db <= -22.0:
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


# ---------------------------------------------------------------------------------
# Gate
# ---------------------------------------------------------------------------------


def evaluate_audio_release_gate(
    audio_path: Union[str, Path],
    reference_path: Optional[Union[str, Path]] = None,
    vocal_stem_path: Optional[Union[str, Path]] = None,
    backing_stem_path: Optional[Union[str, Path]] = None,
    profile: str = "master",
    expected_duration_s: Optional[float] = None,
    stubbed_plugins: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run all 10 deterministic pre-delivery audio QA checks and return a structured report.

    ``stubbed_plugins`` is optional context from the render: the plug-ins that loaded switched off (a headless engine's
    blocklisted or bypassed stubs), such as ``["ACE EQ on Vocal Bus"]``. When it is not empty the report gets a
    ``stubbed_plugins`` list, a first ``listen`` note and a warning saying the moves on them were skipped; the gate's
    verdict and every check are unchanged. Without it the report is exactly what it always was."""
    if profile not in VALID_PROFILES:
        raise ValueError(f"Unsupported profile '{profile}'. Expected one of {VALID_PROFILES}.")

    audio_p = Path(audio_path)
    data, sr, non_finite = _read_audio(audio_p)
    track = _Track(data, sr, non_finite)

    ref: Optional[_Track] = None
    if reference_path is not None:
        ref_data, ref_sr, ref_bad = _read_audio(reference_path)
        ref = _Track(ref_data, ref_sr, ref_bad)

    # check 4 takes the sample peak check 3 reports, worked out here the same way (a few ms), so no check waits for
    # another. Longest first, so the threads finish together.
    peak_dbfs = _lin_to_db(_sample_peak(track))
    sample_peak_lin = 10.0 ** (peak_dbfs / 20.0) if peak_dbfs > -120.0 else 0.0
    jobs = [lambda: _check_3_clicks_clipping_and_true_peak(track, profile),
            lambda: _check_4_loudness_and_crest(track, profile, sample_peak_lin),
            lambda: _check_7_compressor_warble_flutter(track, ref),
            lambda: _check_8_stereo_phase_and_mono_compat(track),
            lambda: _check_9_vocal_snr_and_anti_acapella(track, vocal_stem_path, backing_stem_path, ref),
            lambda: _check_6_tonal_balance_corridor(track, profile, ref),
            lambda: _check_2_silence_and_automation_mutes(track, ref),
            lambda: _check_10_intro_outro_envelope(track, profile, ref),
            lambda: _check_5_sudden_volume_jumps(track, ref, profile),
            lambda: _check_1_sample_rate_and_duration(track, profile, expected_duration_s, ref)]
    in_check_order = (9, 6, 0, 1, 8, 5, 2, 3, 4, 7)       # checks 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
    results: List[Any] = [None] * len(jobs)
    if GATE_THREADS > 1:
        with ThreadPoolExecutor(max_workers=GATE_THREADS, thread_name_prefix="release-gate") as ex:
            futures = [ex.submit(job) for job in jobs]
            for i in in_check_order:                       # an error is raised as one by one did: the first check's
                results[i] = futures[i].result()
    else:
        for i in in_check_order:
            results[i] = jobs[i]()
    (c3, sample_peak_dbfs, true_peak_dbtp), (c4, integrated_lufs, crest_db, low_crest_db), c7, \
        (c8, lr_corr, sub_corr, fold_loss_db), c9, c6, c2, c10, c5, c1 = results

    checks = [c1, c2, c3, c4, c5, c6, c7, c8, c9, c10]
    hard_failed = [c for c in checks if not c["ok"] and not c["advisory"]]
    failed_ids = [c["id"] for c in hard_failed]
    ok = len(failed_ids) == 0

    failures: List[str] = []
    warnings_flat: List[str] = []
    for c in hard_failed:
        for r in c["reasons"]:
            failures.append(f"[#{c['id']} {c['name']}] {r}")
    for c in checks:
        for w in c["warnings"]:
            warnings_flat.append(f"[#{c['id']} {c['name']}] {w}")

    pool: List[Dict[str, Any]] = []
    for c in checks:
        pool.extend(c["listen"])
        c["listen"] = [{k: v for k, v in item.items() if not k.startswith("_")} for item in c["listen"]]
    pool.sort(key=lambda it: -float(it.get("_severity", 0.0)))
    listen = [{k: v for k, v in item.items() if not k.startswith("_")} for item in pool[:LISTEN_CAP]]

    report = {
        "ok": ok,
        "status": "PASS" if ok else "FAIL",
        "full_gate": True,
        "checks_run": list(CHECK_NAMES),
        "file": str(audio_p),
        "reference": str(reference_path) if reference_path is not None else None,
        "profile": profile,
        "metrics": {
            "sr": sr,
            "channels": track.channels,
            "frames": track.n,
            "duration_s": round(track.duration_s, 3),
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
        "listen": listen,
        "warnings": warnings_flat,
    }
    stubs = [str(x).strip() for x in (stubbed_plugins or []) if str(x).strip()]
    if stubs:
        n = len(stubs)
        note = (f"{n} plug-in{'s' if n != 1 else ''} did nothing in this render (loaded switched off): "
                + ", ".join(stubs) + ". The moves on " + ("them" if n != 1 else "it")
                + " were skipped, so this is not how the session sounds.")
        report["stubbed_plugins"] = stubs
        report["warnings"] = [f"[plug-ins] {note}"] + report["warnings"]
        report["listen"] = ([{"check": "stubbed_plugins", "id": 0, "time_s": None, "note": note}] + report["listen"])[:8]
    return report


def _format_human_report(report: Dict[str, Any]) -> str:
    m = report["metrics"]
    lines = [
        f"Audio Release Gate [{report['status']}] — {Path(report['file']).name} "
        f"(profile={report['profile']}, {m['duration_s']:.2f}s @ {m['sr']} Hz, "
        f"{m['integrated_lufs']:.2f} LUFS, {m['true_peak_dbtp']:.2f} dBTP, "
        f"crest {m['crest_factor_db']:.2f} dB)"
    ]
    for c in report["checks"]:
        if c["skipped"]:
            badge = "SKIP"
        elif c["ok"]:
            badge = "PASS"
        else:
            badge = "LISTEN" if c["advisory"] else "FAIL"
        lines.append(f"  [{badge}] #{c['id']:02d} {c['title']}")
        if not c["advisory"]:
            for r in c["reasons"]:
                lines.append(f"         - FAIL: {r}")
        for w in c["warnings"]:
            lines.append(f"         - WARN: {w}")
    if report.get("listen"):
        lines.append("  Listen for:")
        for item in report["listen"]:
            when = f" @ {_fmt_time(item['time_s'])}" if item.get("time_s") is not None else ""
            lines.append(f"    - #{item['id']}{when}: {item['note']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="10-check pre-delivery audio QA release gate.")
    ap.add_argument("audio_path", help="Path to rendered audio file (.wav/.flac/.aiff)")
    ap.add_argument("--reference", default=None, help="Optional original/reference audio path")
    ap.add_argument("--vocal-stem", default=None, help="Optional vocal stem audio path")
    ap.add_argument("--backing-stem", default=None, help="Optional backing/instrumental stem audio path")
    ap.add_argument("--profile", default="master", choices=list(VALID_PROFILES),
                    help="Target QA delivery profile (default: master)")
    ap.add_argument("--expected-duration", type=float, default=None,
                    help="Optional expected duration in seconds (±2.5s tolerance)")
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
        # Not a verdict on the audio: the gate could not check it. Exit 2 (as argparse does for a bad option) so a
        # script running the gate can tell "this mix failed a check" (1) from "nothing was checked".
        if args.json:
            print(json.dumps({"ok": False, "status": "ERROR", "error": str(exc)}, indent=2))
        else:
            print(f"Audio Release Gate [ERROR] could not check this file: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(_format_human_report(report))
    return EXIT_PASS if report["ok"] else EXIT_FAIL


if __name__ == "__main__":
    sys.exit(main())
