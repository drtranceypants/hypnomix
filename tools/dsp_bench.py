#!/usr/bin/env python3
"""Clean-room audio DSP measurement bench.

A zero-GUI laboratory for a processor ``fn(x, sr) -> y``. It is meant for a person
reading the curves and for an agent reading the JSON. Everything is NumPy / SciPy,
deterministic, and finite.

Eight families:

1. Impulse and frequency response (log-spaced magnitude, ripple, -3 dB rolloffs)
2. Phase and group delay, plus latency from the impulse peak
3. THD, THD+N, SINAD, and foldback aliasing at 1 kHz and 5 kHz
4. SMPTE intermodulation (60 Hz + 7 kHz, 4:1)
5. Dynamic transfer curve, ratio, and threshold
6. Step-envelope attack and release (63% and 90%)
7. Idle noise, DC, finiteness, silence drift, denormal safety
8. Stereo correlation and mid/side width

Built-ins: ``identity``, ``bez_eq4`` (neutral HypnoMix tone EQ), ``gain_eq``,
``softclip``, ``compressor``.

    python3 tools/dsp_bench.py --builtin bez_eq4 --out-json report.json --out-csv curve.csv
    python3 tools/dsp_bench.py --compare-wavs dry.wav wet.wav --out-json report.json
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
from scipy import signal

BENCH_VERSION = "2.3.3"
SR_DEFAULT = 48000
TONE_SECONDS = 0.25
IMD_SECONDS = 0.5
IMPULSE_LEN = 8192
SOFTCLIP_COEFF = 0.4          # y = x - a x^3, odd symmetry, one harmonic
SOFTCLIP_AMP = 0.5            # peak of the THD tone. THD is then |H3| / |H1|
COMPRESSOR_THRESHOLD_DB = -18.0
COMPRESSOR_RATIO = 4.0
COMPRESSOR_ATTACK_MS = 15.0
COMPRESSOR_RELEASE_MS = 120.0
_DB_FLOOR = 1e-18
_FAMILIES = (
    "impulse_frequency",
    "phase_group_delay",
    "distortion",
    "imd",
    "dynamics",
    "envelope",
    "noise",
    "stereo",
)


def _db(amplitude: float) -> float:
    return float(20.0 * np.log10(max(float(amplitude), _DB_FLOOR)))


def _rms(x: np.ndarray) -> float:
    a = np.asarray(x, dtype=np.float64)
    if a.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(a * a)))


def _finite(x: np.ndarray) -> np.ndarray:
    y = np.asarray(x, dtype=np.float64)
    if y.size and not np.all(np.isfinite(y)):
        raise ValueError("processor returned a non-finite sample")
    return y


def _match_len(y: np.ndarray, n: int) -> np.ndarray:
    y = _finite(y)
    if y.shape[0] == n:
        return y
    if y.shape[0] > n:
        return y[:n]
    extra = n - y.shape[0]
    if y.ndim == 1:
        return np.pad(y, (0, extra))
    return np.pad(y, ((0, extra), (0, 0)))


def _call(fn, x: np.ndarray, sr: int) -> np.ndarray:
    y = fn(x, sr)
    y = _match_len(y, int(x.shape[0]))
    if x.ndim == 1 and y.ndim == 2 and y.shape[1] == 1:
        y = y[:, 0]
    if x.ndim == 2 and y.ndim == 1:
        y = np.column_stack([y, y])
    return y


def _mono(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 2:
        return x.mean(axis=1)
    return x


def _coherent_n(sr: int, freq: float, seconds: float) -> int:
    cycles = max(1, int(round(float(freq) * float(seconds))))
    n = int(round(cycles * sr / float(freq)))
    return max(n, 16)


def _sine(sr: int, freq: float, seconds: float, peak: float) -> np.ndarray:
    n = _coherent_n(sr, freq, seconds)
    t = np.arange(n, dtype=np.float64) / float(sr)
    return peak * np.sin(2.0 * np.pi * float(freq) * t)


def _hop(sr: int) -> int:
    return max(1, int(round(float(sr) * 0.001)))


def _fold(freq: float, sr: int) -> float:
    ny = sr / 2.0
    f = abs(float(freq)) % float(sr)
    if f > ny:
        f = float(sr) - f
    return f


# ---------------------------------------------------------------- processors
def identity(x, sr):
    """Wire: the sample that went in is the sample that comes out."""
    return np.array(x, dtype=np.float64, copy=True)


def bez_eq4(x, sr):
    """Neutral 4-band tone EQ from HypnoMix. At the centre gains this is a straight wire."""
    from hypnomix.core.dsp import bez_eq4 as _eq

    return _eq(np.asarray(x, dtype=np.float64), sr)


def gain_eq(x, sr):
    """+6 dB and a 2nd-order high-pass at 200 Hz. A known linear target."""
    from hypnomix.core import dsp

    arr = np.asarray(x, dtype=np.float64)
    mono = arr.ndim == 1
    y = (arr[:, None] if mono else arr) * 2.0
    y = dsp.filt(y, dsp.highpass(200.0, sr, 2))
    return y[:, 0] if mono else y


def softclip(x, sr):
    """Cubic soft clip ``y = x - 0.4 x^3``. One harmonic, no even-order products."""
    z = np.asarray(x, dtype=np.float64)
    return z - SOFTCLIP_COEFF * z * z * z


def ref_compressor(
    x,
    sr,
    threshold_db: float = COMPRESSOR_THRESHOLD_DB,
    ratio: float = COMPRESSOR_RATIO,
    attack_ms: float = COMPRESSOR_ATTACK_MS,
    release_ms: float = COMPRESSOR_RELEASE_MS,
):
    """Feed-forward compressor.

    The level is the RMS of each 1 ms hop (an integer number of 1 kHz cycles at 48 kHz),
    so a steady sine does not ripple the detector. Attack and release are one-pole time
    constants on the *gain*: 63% of a linear gain change lands on the time constant,
    90% lands at about 2.30 times that.
    """
    z = np.asarray(x, dtype=np.float64)
    mono = z.ndim == 1
    det = z if mono else z.mean(axis=1)
    n = int(det.shape[0])
    hop = _hop(sr)
    frames = max(1, n // hop)
    use = frames * hop
    chunk = det[:use].reshape(frames, hop)
    level = np.sqrt(np.mean(chunk * chunk, axis=1) + 1e-24)
    thr = 10.0 ** (float(threshold_db) / 20.0)
    ratio = max(float(ratio), 1.0)
    atk = float(np.exp(-hop / (max(attack_ms, 0.05) * 0.001 * sr)))
    rel = float(np.exp(-hop / (max(release_ms, 0.05) * 0.001 * sr)))
    expo = (1.0 / ratio) - 1.0
    scale = thr ** (1.0 - 1.0 / ratio)
    g = 1.0
    gains = np.empty(frames, dtype=np.float64)
    for i, lv in enumerate(level):
        tgt = float(scale * (lv ** expo)) if lv > thr else 1.0
        coef = atk if tgt < g else rel
        g = coef * g + (1.0 - coef) * tgt
        gains[i] = g
    g_s = np.repeat(gains, hop)
    if g_s.shape[0] < n:
        g_s = np.pad(g_s, (0, n - g_s.shape[0]), mode="edge")
    g_s = g_s[:n]
    out = det * g_s if mono else z * g_s[:, None]
    return out


def compressor(x, sr):
    """Reference compressor: -18 dBFS RMS, 4:1, 15 ms attack, 120 ms release."""
    return ref_compressor(x, sr)


BUILTINS = {
    "identity": identity,
    "bez_eq4": bez_eq4,
    "gain_eq": gain_eq,
    "softclip": softclip,
    "compressor": compressor,
}


# ---------------------------------------------------------------- families
def _impulse_and_phase(fn, sr: int) -> tuple[dict, dict]:
    n = IMPULSE_LEN
    x = np.zeros(n, dtype=np.float64)
    x[0] = 1.0
    y = _mono(_call(fn, x, sr))
    peak_at = int(np.argmax(np.abs(y))) if y.size else 0
    spec = np.fft.rfft(y)
    freq = np.fft.rfftfreq(n, 1.0 / sr)
    # Unit impulse: rfft is the frequency response itself (identity is 0 dB, not a sine-bin scale).
    mag = np.abs(spec)
    mag_db = np.array([_db(v) for v in mag], dtype=np.float64)
    hi = min(20000.0, sr * 0.49)
    band_f = np.geomspace(20.0, hi, 96)
    band_db = np.interp(band_f, freq, mag_db)
    ref_band = (band_f >= 400.0) & (band_f <= 4000.0)
    reference = float(np.median(band_db[ref_band])) if np.any(ref_band) else float(np.median(band_db))
    mag_1k = float(np.interp(1000.0, band_f, band_db))
    ripple = float(np.max(band_db) - np.min(band_db))
    def _crossings(kind: str) -> float | None:
        line = reference - 3.0
        found = []
        for i in range(len(band_f) - 1):
            a, b = float(band_db[i]), float(band_db[i + 1])
            if a == b or (a - line) * (b - line) > 0:
                continue
            rising = b > a
            if kind == "low" and not rising:
                continue
            if kind == "high" and rising:
                continue
            t = (line - a) / (b - a)
            found.append(float(np.exp(np.log(band_f[i]) + t * (np.log(band_f[i + 1]) - np.log(band_f[i])))))
        if not found:
            return None
        return found[0] if kind == "low" else found[-1]

    low_cut = _crossings("low")
    high_cut = _crossings("high")
    in_pass = band_db >= (reference - 3.0)
    if low_cut is not None:
        in_pass = in_pass & (band_f >= low_cut)
    if high_cut is not None:
        in_pass = in_pass & (band_f <= high_cut)
    pass_ripple = float(np.max(band_db[in_pass]) - np.min(band_db[in_pass])) if np.any(in_pass) else ripple

    phase = np.unwrap(np.angle(spec))
    phase = phase + (2.0 * np.pi * freq * (peak_at / float(sr)))
    omega = 2.0 * np.pi * freq
    with np.errstate(divide="ignore", invalid="ignore"):
        gd = -np.gradient(phase, omega)
    gd = np.where(np.isfinite(gd), gd, 0.0)
    gd_ms = gd * 1000.0
    mask = (freq >= 20.0) & (freq <= hi) & (mag_db >= reference - 6.0)
    if not np.any(mask):
        mask = (freq >= 20.0) & (freq <= hi)
    err_deg = np.abs(phase[mask]) * (180.0 / np.pi)
    gd_pass = gd_ms[mask]
    frequency = {
        "bands": [{"hz": round(float(f), 4), "mag_db": round(float(m), 6)} for f, m in zip(band_f, band_db)],
        "ripple_db": round(ripple, 6),
        "passband_ripple_db": round(pass_ripple, 6),
        "low_rolloff_hz": None if low_cut is None else round(low_cut, 3),
        "high_rolloff_hz": None if high_cut is None else round(high_cut, 3),
        "mag_1k_db": round(mag_1k, 6),
        "reference_db": round(reference, 6),
    }
    phase_report = {
        "latency_samples": peak_at,
        "phase_error_median_deg": round(float(np.median(err_deg)), 6),
        "phase_error_max_deg": round(float(np.max(err_deg)), 6),
        "group_delay_median_ms": round(float(np.median(gd_pass)), 6),
        "group_delay_max_ms": round(float(np.max(gd_pass)), 6),
    }
    return frequency, phase_report


def _one_tone(fn, sr: int, freq: float, peak: float) -> dict:
    x = _sine(sr, freq, TONE_SECONDS, peak)
    y = _mono(_call(fn, x, sr))
    n = int(y.shape[0])
    spec = np.fft.rfft(y)
    mag = np.abs(spec) * (2.0 / n)
    if mag.size:
        mag[0] *= 0.5
    k1 = int(round(freq * n / sr))
    fund = float(mag[k1]) if 0 <= k1 < mag.size else 0.0
    harm_power = 0.0
    alias_peak = 0.0
    for h in range(2, 13):
        true_f = h * freq
        folded = _fold(true_f, sr)
        bin_i = int(round(folded * n / sr))
        if bin_i <= 0 or bin_i >= mag.size or bin_i == k1:
            continue
        amp = float(mag[bin_i])
        if true_f < (sr / 2.0) - 5.0:
            harm_power += amp * amp
        else:
            alias_peak = max(alias_peak, amp)
    thd = (np.sqrt(harm_power) / fund) if fund > _DB_FLOOR else 0.0
    total = float(np.mean(y * y))
    dc = float(np.mean(y)) ** 2
    fund_power = (fund ** 2) / 2.0
    resid = max(0.0, total - dc - fund_power)
    thdn = np.sqrt(resid / fund_power) if fund_power > 0 else 0.0
    if fund_power <= 0:
        sinad = 0.0
    elif resid <= fund_power * 1e-24:
        sinad = 240.0
    else:
        sinad = float(10.0 * np.log10(fund_power / resid))
    return {
        "hz": freq,
        "peak": peak,
        "thd_percent": round(float(100.0 * thd), 6),
        "thdn_percent": round(float(100.0 * thdn), 6),
        "sinad_db": round(float(sinad), 4),
        "alias_db": round(_db(alias_peak / fund if fund > _DB_FLOOR else 0.0), 4),
    }


def _distortion(fn, sr: int) -> dict:
    return {"tones": {"1000": _one_tone(fn, sr, 1000.0, SOFTCLIP_AMP), "5000": _one_tone(fn, sr, 5000.0, SOFTCLIP_AMP)}}


def _imd(fn, sr: int) -> dict:
    """SMPTE: low tone four times the high tone, both modest so a cubic stays in its polynomial."""
    n = _coherent_n(sr, 60.0, IMD_SECONDS)
    t = np.arange(n, dtype=np.float64) / float(sr)
    low, high = 0.4, 0.1
    x = low * np.sin(2.0 * np.pi * 60.0 * t) + high * np.sin(2.0 * np.pi * 7000.0 * t)
    y = _mono(_call(fn, x, sr))
    spec = np.fft.rfft(y)
    mag = np.abs(spec) * (2.0 / n)
    def amp_at(freq: float) -> float:
        k = int(round(freq * n / sr))
        if 0 <= k < mag.size:
            return float(mag[k])
        return 0.0
    carrier = amp_at(7000.0)
    side = 0.0
    strongest = 0.0
    for order in (1, 2, 3, 4):
        for sign in (-1, 1):
            f = 7000.0 + sign * order * 60.0
            a = amp_at(f)
            side += a * a
            strongest = max(strongest, a)
    imd = (np.sqrt(side) / carrier) if carrier > _DB_FLOOR else 0.0
    return {
        "lf_hz": 60.0,
        "hf_hz": 7000.0,
        "amplitude_ratio": "4:1",
        "imd_percent": round(float(100.0 * imd), 6),
        "sideband_db": round(_db(strongest / carrier if carrier > _DB_FLOOR else 0.0), 4),
    }


def _dynamics(fn, sr: int) -> dict:
    hop_n = _hop(sr)
    curve = []
    for db in range(-48, 1, 4):
        rms = 10.0 ** (db / 20.0)
        n = _coherent_n(sr, 1000.0, 0.20)
        n -= n % hop_n
        x = _sine(sr, 1000.0, n / float(sr), rms * np.sqrt(2.0))[:n]
        y = _mono(_call(fn, x, sr))
        start = int(n * 0.55)
        in_db = 20.0 * np.log10(max(_rms(x[start:]), _DB_FLOOR))
        out_db = 20.0 * np.log10(max(_rms(y[start:]), _DB_FLOOR))
        curve.append({"in_dbfs": round(float(in_db), 4), "out_dbfs": round(float(out_db), 4)})
    hi = [p for p in curve if p["in_dbfs"] >= -12.0]
    xs = np.array([p["in_dbfs"] for p in hi], dtype=np.float64)
    ys = np.array([p["out_dbfs"] for p in hi], dtype=np.float64)
    slope, intercept = [float(v) for v in np.polyfit(xs, ys, 1)]
    if abs(slope - 1.0) < 0.08 or slope <= 0.02:
        ratio = 1.0 if slope > 0.5 else None
        threshold = None
    else:
        ratio = float(1.0 / slope)
        threshold = float(intercept / (1.0 - slope))
    knee = None
    if threshold is not None:
        over = [p for p in curve if (p["in_dbfs"] - p["out_dbfs"]) > 1.0]
        under = [p for p in curve if (p["in_dbfs"] - p["out_dbfs"]) <= 0.5]
        if over and under:
            knee = round(float(over[0]["in_dbfs"] - under[-1]["in_dbfs"]), 3)
    return {
        "curve": curve,
        "ratio": None if ratio is None else round(float(ratio), 4),
        "threshold_db": None if threshold is None else round(float(threshold), 3),
        "knee_db": knee,
        "level": "rms",
    }


def _envelope(fn, sr: int) -> dict:
    hop = _hop(sr)
    parts = ((-24.0, 250), (-3.0, 300), (-24.0, 450))
    chunks = []
    for db, ms in parts:
        n = int(round(ms * 0.001 * sr))
        n -= n % hop
        rms = 10.0 ** (db / 20.0)
        chunks.append(_sine(sr, 1000.0, n / sr, rms * np.sqrt(2.0))[:n])
    x = np.concatenate(chunks)
    y = _mono(_call(fn, x, sr))
    frames = x.shape[0] // hop
    def hop_rms(sig: np.ndarray) -> np.ndarray:
        return np.sqrt(np.mean(sig[: frames * hop].reshape(frames, hop) ** 2, axis=1) + 1e-24)
    gain = hop_rms(y) / np.maximum(hop_rms(x), 1e-12)
    h0 = chunks[0].shape[0] // hop
    h1 = h0 + chunks[1].shape[0] // hop
    g_lo = float(np.median(gain[int(h0 * 0.6):h0]))
    g_hi = float(np.median(gain[h0 + int(0.55 * (h1 - h0)):h1]))
    span = g_lo - g_hi
    gr_db = _db(g_lo) - _db(g_hi) if g_lo > 0 and g_hi > 0 else 0.0

    def _hit(start: int, stop: int, frac: float, down: bool) -> float | None:
        if span <= 0.02:
            return None
        if down:
            target = g_lo - frac * span
            for i in range(start, stop):
                if gain[i] <= target:
                    return float((i - start) * hop / sr * 1000.0)
        else:
            target = g_hi + frac * span
            for i in range(start, stop):
                if gain[i] >= target:
                    return float((i - start) * hop / sr * 1000.0)
        return None

    def _round(v: float | None) -> float | None:
        return None if v is None else round(float(v), 3)

    return {
        "attack_63_ms": _round(_hit(h0, h1, 0.63, True)),
        "attack_90_ms": _round(_hit(h0, h1, 0.90, True)),
        "release_63_ms": _round(_hit(h1, frames, 0.63, False)),
        "release_90_ms": _round(_hit(h1, frames, 0.90, False)),
        "gain_reduction_db": round(float(gr_db), 4),
    }


def _noise(fn, sr: int) -> dict:
    n = max(4096, sr // 8)
    y = _mono(_call(fn, np.zeros(n, dtype=np.float64), sr))
    rms = _rms(y)
    den = _mono(_call(fn, np.full(4096, 1e-30, dtype=np.float64), sr))
    tone = _sine(sr, 1000.0, 0.1, 0.25)
    dc = float(np.mean(_mono(_call(fn, tone, sr))))
    return {
        "idle_dbfs": round(_db(rms), 4),
        "dc_offset": round(dc, 8),
        "finite": True,
        "silence_drift": round(float(np.max(np.abs(y))) if y.size else 0.0, 8),
        "denormal_finite": bool(np.all(np.isfinite(den))),
        "denormal_peak": round(float(np.max(np.abs(den))) if den.size else 0.0, 12),
    }


def _stereo(fn, sr: int) -> dict:
    n = _coherent_n(sr, 440.0, 0.25)
    t = np.arange(n, dtype=np.float64) / float(sr)
    left = 0.4 * np.sin(2.0 * np.pi * 440.0 * t)
    right = left * (10.0 ** (-1.0 / 20.0))
    x = np.column_stack([left, right])
    try:
        y = _call(fn, x, sr)
    except (ValueError, TypeError):
        y = np.column_stack([_mono(_call(fn, left, sr)), _mono(_call(fn, right, sr))])
    if y.ndim == 1:
        y = np.column_stack([y, y])
    yl, yr = y[:, 0], y[:, 1]

    def match(a, b) -> float:
        return _db(_rms(a)) - _db(_rms(b))

    def width(a, b) -> float:
        mid = 0.5 * (a + b)
        side = 0.5 * (a - b)
        return _rms(side) / max(_rms(mid), _DB_FLOOR)

    def corr(a, b) -> float:
        if _rms(a) < 1e-12 or _rms(b) < 1e-12:
            return 1.0
        c = float(np.corrcoef(a, b)[0, 1])
        return 0.0 if not np.isfinite(c) else c

    return {
        "lr_gain_match_error_db": round(match(yl, yr) - match(left, right), 6),
        "phase_correlation": round(corr(yl, yr), 6),
        "input_correlation": round(corr(left, right), 6),
        "ms_width_delta": round(width(yl, yr) - width(left, right), 6),
    }


def measure(fn, sr: int = SR_DEFAULT, name: str | None = None) -> dict:
    """Run all eight families. ``fn(x, sr)`` may take a mono vector or a stereo ``(n, 2)`` array."""
    if sr < 8000:
        raise ValueError("sample rate must be at least 8000 Hz")
    report = {
        "bench": "dsp_bench",
        "version": BENCH_VERSION,
        "name": name or getattr(fn, "__name__", "processor"),
        "sr": int(sr),
        "mode": "processor",
        "finite": True,
        "ok": True,
    }
    freq, phase = _impulse_and_phase(fn, sr)
    report["impulse_frequency"] = freq
    report["phase_group_delay"] = phase
    report["distortion"] = _distortion(fn, sr)
    report["imd"] = _imd(fn, sr)
    report["dynamics"] = _dynamics(fn, sr)
    report["envelope"] = _envelope(fn, sr)
    report["noise"] = _noise(fn, sr)
    report["stereo"] = _stereo(fn, sr)
    return _clean(report)


def _transfer(dry: np.ndarray, wet: np.ndarray, sr: int) -> tuple[dict, dict, int, float]:
    if dry.size == 0 or wet.size == 0 or dry.shape[0] == 0 or wet.shape[0] == 0:
        raise ValueError("audio signal is empty")
    d = dry.mean(axis=1)
    w = wet.mean(axis=1)
    n = min(d.shape[0], w.shape[0], sr * 5)
    if n <= 0:
        raise ValueError("audio signal is empty")
    d, w = d[:n], w[:n]
    corr = signal.fftconvolve(w, d[::-1], mode="full")
    lag = int(np.argmax(np.abs(corr)) - (n - 1))
    if lag > 0:
        w = w[lag:]
        d = d[: w.shape[0]]
    elif lag < 0:
        d = d[-lag:]
        w = w[: d.shape[0]]
    n = min(d.shape[0], w.shape[0])
    if n <= 0:
        raise ValueError("audio signal is empty")
    d, w = d[:n], w[:n]
    gain = _rms(w) / max(_rms(d), _DB_FLOOR)
    gain_db = _db(gain)
    pred = d * gain
    residual = _db(_rms(w - pred))
    nper = int(min(4096, max(256, n // 4)))
    freqs, pxy = signal.csd(d, w, fs=sr, nperseg=nper)
    _, pxx = signal.welch(d, fs=sr, nperseg=nper)
    H = pxy / (np.maximum(pxx, 1e-20))
    mag_db = 20.0 * np.log10(np.maximum(np.abs(H), _DB_FLOOR))
    hi = min(20000.0, sr * 0.49)
    keep = (freqs >= 20.0) & (freqs <= hi)
    band_f = np.geomspace(20.0, hi, 64)
    band_db = np.interp(band_f, freqs[keep] if np.any(keep) else freqs, mag_db[keep] if np.any(keep) else mag_db)
    ref = float(np.interp(1000.0, band_f, band_db))
    ripple = float(np.max(band_db) - np.min(band_db))
    # d and w are already aligned by ``lag`` above, so H carries only the processor's own
    # phase. Adding 2*pi*f*lag/sr back here would count the delay a second time.
    phase = np.unwrap(np.angle(H))
    # Bins where the dry signal carries no energy have no meaningful phase.
    live = keep & (pxx > max(float(np.max(pxx)) if pxx.size else 0.0, 1e-30) * 1e-9)
    err = np.abs(phase[live]) * (180.0 / np.pi) if np.any(live) else np.array([0.0])
    frequency = {
        "bands": [{"hz": round(float(f), 4), "mag_db": round(float(m), 6)} for f, m in zip(band_f, band_db)],
        "ripple_db": round(ripple, 6),
        "passband_ripple_db": round(ripple, 6),
        "low_rolloff_hz": None,
        "high_rolloff_hz": None,
        "mag_1k_db": round(ref, 6),
        "reference_db": round(ref, 6),
    }
    phase_report = {
        "latency_samples": lag,
        "phase_error_median_deg": round(float(np.median(err)), 6),
        "phase_error_max_deg": round(float(np.max(err)), 6),
        "group_delay_median_ms": round(max(lag, 0) / sr * 1000.0, 6),
        "group_delay_max_ms": round(max(lag, 0) / sr * 1000.0, 6),
    }
    return frequency, phase_report, lag, gain_db if np.isfinite(gain_db) else 0.0, residual


def compare_wavs(dry_path, wet_path) -> dict:
    """Measure a rendered pair (a plug-in bounce, a rack, a hardware pass) without the processor."""
    import soundfile as sf

    dry, sr = sf.read(str(dry_path), always_2d=True, dtype="float64")
    wet, sr_w = sf.read(str(wet_path), always_2d=True, dtype="float64")
    if dry.size == 0 or wet.size == 0:
        raise ValueError("audio signal is empty")
    sr, sr_w = int(sr), int(sr_w)
    if sr <= 0 or sr_w <= 0:
        raise ValueError("a wav has an invalid sample rate")
    if sr_w != sr:
        g = int(np.gcd(sr, sr_w))
        wet = signal.resample_poly(wet, sr // g, sr_w // g, axis=0)
    if not np.all(np.isfinite(dry)) or not np.all(np.isfinite(wet)):
        raise ValueError("a wav contains a non-finite sample")
    n = min(dry.shape[0], wet.shape[0])
    dry, wet = dry[:n], wet[:n]
    if dry.shape[1] == 1 and wet.shape[1] == 2:
        dry = np.repeat(dry, 2, axis=1)
    if wet.shape[1] == 1 and dry.shape[1] == 2:
        wet = np.repeat(wet, 2, axis=1)
    channels = min(dry.shape[1], wet.shape[1])
    dry, wet = dry[:, :channels], wet[:, :channels]
    frequency, phase, lag, gain_db, residual = _transfer(dry, wet, sr)
    yl, yr = (wet[:, 0], wet[:, 1] if wet.shape[1] > 1 else wet[:, 0])
    dl, dr = (dry[:, 0], dry[:, 1] if dry.shape[1] > 1 else dry[:, 0])

    def width(a, b):
        return _rms(0.5 * (a - b)) / max(_rms(0.5 * (a + b)), _DB_FLOOR)

    def corr(a, b):
        if _rms(a) < 1e-12 or _rms(b) < 1e-12:
            return 1.0
        c = float(np.corrcoef(a, b)[0, 1])
        return 0.0 if not np.isfinite(c) else c

    idle = _db(_rms(wet))
    report = {
        "bench": "dsp_bench",
        "version": BENCH_VERSION,
        "name": "compare",
        "sr": sr,
        "mode": "compare",
        "dry": str(dry_path),
        "wet": str(wet_path),
        "finite": True,
        "ok": True,
        "gain_db": round(float(gain_db), 4),
        "residual_db": round(float(residual), 4),
        "impulse_frequency": frequency,
        "phase_group_delay": phase,
        "distortion": {
            "tones": {},
            "residual_db": round(float(residual), 4),
            "note": "one dry/wet pair has no separate harmonic sweep",
        },
        "imd": {"imd_percent": None, "note": "one dry/wet pair has no SMPTE pair unless the dry already is one"},
        "dynamics": {"curve": [{"in_dbfs": round(_db(_rms(dry)), 4), "out_dbfs": round(_db(_rms(wet)), 4)}], "ratio": None, "threshold_db": None, "knee_db": None, "level": "rms"},
        "envelope": {"attack_63_ms": None, "attack_90_ms": None, "release_63_ms": None, "release_90_ms": None, "gain_reduction_db": 0.0},
        "noise": {
            "idle_dbfs": round(idle, 4),
            "dc_offset": round(float(np.mean(wet)), 8),
            "finite": True,
            "silence_drift": 0.0,
            "denormal_finite": True,
            "denormal_peak": 0.0,
        },
        "stereo": {
            "lr_gain_match_error_db": round((_db(_rms(yl)) - _db(_rms(yr))) - (_db(_rms(dl)) - _db(_rms(dr))), 6),
            "phase_correlation": round(corr(yl, yr), 6),
            "input_correlation": round(corr(dl, dr), 6),
            "ms_width_delta": round(width(yl, yr) - width(dl, dr), 6),
        },
        "latency_samples": lag,
    }
    return _clean(report)


def _clean(value):
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, (np.floating, float)):
        v = float(value)
        if not np.isfinite(v):
            raise ValueError("measurement produced a non-finite number")
        return v
    if value is None:
        return None
    return value


def write_csv(path, report: dict) -> None:
    """Tidy curves: frequency response and the transfer (or compare) curve."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["curve", "x", "y", "unit_x", "unit_y"])
        freq = report.get("impulse_frequency") or {}
        for band in freq.get("bands") or []:
            out.writerow(["frequency_response", band["hz"], band["mag_db"], "Hz", "dB"])
        dyn = report.get("dynamics") or {}
        for point in dyn.get("curve") or []:
            out.writerow(["transfer", point["in_dbfs"], point["out_dbfs"], "dBFS", "dBFS"])
        if "gain_db" in report:
            out.writerow(["gain", 0, report["gain_db"], "step", "dB"])


def _emit(report: dict, out_json: str | None, out_csv: str | None) -> None:
    text = json.dumps(report, indent=2)
    if out_json:
        dest = Path(out_json)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    if out_csv:
        write_csv(out_csv, report)


def import_vista_json(path) -> dict:
    """Normalize an Acustica Audio VISTA CLI JSON export into dsp_bench's 8-family schema.

    Accepts flat or nested VISTA metric dicts (case-insensitive keys) so agents can
    diff external VISTA measurements against clean-room dsp_bench baselines.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("VISTA JSON root must be an object")

    flat: dict[str, float] = {}

    def _walk(obj, prefix=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                key = f"{prefix}.{k}".lstrip(".").lower()
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    flat[key] = float(v)
                    flat.setdefault(str(k).lower(), float(v))
                elif isinstance(v, dict):
                    _walk(v, key)

    _walk(raw)

    def _pick(*names: str) -> float | None:
        for n in names:
            if n in flat:
                return flat[n]
        return None

    report = {
        "bench_version": BENCH_VERSION,
        "source": "acustica_vista_cli",
        "name": str(raw.get("plugin") or raw.get("name") or Path(path).stem),
        "sr": int(_pick("sample_rate", "sr") or SR_DEFAULT),
        "impulse_frequency": {
            "ripple_db": _pick("ripple_db", "freq_ripple_db", "frequency_response.ripple_db"),
            "low_rolloff_hz": _pick("low_rolloff_hz", "f_low_3db_hz"),
            "high_rolloff_hz": _pick("high_rolloff_hz", "f_high_3db_hz"),
            "bands": raw.get("bands") if isinstance(raw.get("bands"), list) else [],
        },
        "phase_group_delay": {
            "latency_samples": _pick("latency_samples", "latency", "delay_samples"),
            "group_delay_ms": _pick("group_delay_ms", "avg_group_delay_ms"),
        },
        "distortion": {
            "thd_db": _pick("thd_db", "thd_1khz_db"),
            "thd_n_db": _pick("thd_n_db", "thdn_db"),
            "sinad_db": _pick("sinad_db", "sinad"),
            "aliasing_db": _pick("aliasing_db", "foldback_aliasing_db"),
        },
        "imd": {
            "smpte_imd_db": _pick("smpte_imd_db", "imd_db"),
        },
        "dynamics": {
            "threshold_db": _pick("threshold_db", "comp_threshold_db"),
            "ratio": _pick("ratio", "comp_ratio"),
            "curve": raw.get("curve") if isinstance(raw.get("curve"), list) else [],
        },
        "envelope": {
            "attack_ms": _pick("attack_ms", "attack_63_ms"),
            "release_ms": _pick("release_ms", "release_63_ms"),
        },
        "noise": {
            "noise_floor_dbfs": _pick("noise_floor_dbfs", "idle_noise_dbfs"),
            "dc_offset": _pick("dc_offset", "dc_offset_db"),
        },
        "stereo": {
            "correlation": _pick("correlation", "stereo_correlation"),
            "width": _pick("width", "mid_side_width"),
        },
        "vista_metric_count": len(flat),
    }
    return _clean(report)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dsp_bench", description="Clean-room DSP measurement bench")
    ap.add_argument("--builtin", choices=sorted(BUILTINS), help="measure a built-in processor")
    ap.add_argument("--compare-wavs", nargs=2, metavar=("DRY", "WET"), help="measure a dry/wet render pair")
    ap.add_argument("--import-vista-json", metavar="JSON", help="normalize an Acustica Audio VISTA CLI JSON export")
    ap.add_argument("--out-json", help="write the report JSON here")
    ap.add_argument("--out-csv", help="write frequency and transfer curves as CSV")
    ap.add_argument("--sr", type=int, default=SR_DEFAULT, help="sample rate for --builtin (default 48000)")
    args = ap.parse_args(argv)
    modes = sum(bool(x) for x in (args.builtin, args.compare_wavs, args.import_vista_json))
    if modes != 1:
        ap.error("pass exactly one of --builtin, --compare-wavs, or --import-vista-json")
    try:
        if args.builtin:
            report = measure(BUILTINS[args.builtin], sr=args.sr, name=args.builtin)
        elif args.compare_wavs:
            report = compare_wavs(args.compare_wavs[0], args.compare_wavs[1])
        else:
            report = import_vista_json(args.import_vista_json)
        _emit(report, args.out_json, args.out_csv)
    except (OSError, ValueError) as exc:
        print(f"dsp_bench: {exc}", file=sys.stderr)
        return 1
    missing = [name for name in _FAMILIES if name not in report]
    if missing:
        print(f"dsp_bench: report is missing {', '.join(missing)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
