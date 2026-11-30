#!/usr/bin/env python3
"""The Entrancer: master & group-bus song-evolution processor.

Adds slow, hypnotic, section-aware movement to static or repetitive sections:
  - DJ Bipolar Filter (-1.0 warm LP <- 0.0 bypass -> +1.0 airy HP) with slow multi-bar drift
  - Lush Space Reverb Wash (diffuse Schroeder wash, low-cut safe)
  - Tempo-Synced Delay (pingpong, tape, dub; 1/8, 3/16, 1/4)
  - Slow Phaser Motion, Stereo Width Breathing, 1/4-Note Trance Pump, and Warmth
  - Section-aware automation curves (intro, verse, chorus, bridge, breakdown, outro)

Usage:
  hypnomix entrancer IN.wav --bpm 120 [--preset trance_drift] [--trance 0.5]
                            [--filter-pos 0.0] [--reverb-mix 0.2] [--delay-mix 0.15]
                            [--delay-mode pingpong] [--out OUT.wav]

Spec: docs/entrancer-design.md
"""
import argparse, json, math, sys
from pathlib import Path

import numpy as np

from hypnomix.session.turnaround_fx import _lowpass

DELAY_DIVS = {"1/8": 2.0, "3/16": 3.0, "1/4": 4.0}
DELAY_MODES = ("pingpong", "tape", "dub")

SECTION_PRESETS = {
    "intro": dict(filter_start=-0.75, filter_end=0.0, reverb_start=0.45, reverb_end=0.10,
                  delay_mix=0.15, phaser_mix=0.08, width_mod=0.10, pump_depth=0.0, warmth=0.05),
    "verse": dict(filter_start=-0.08, filter_end=0.0, reverb_start=0.10, reverb_end=0.15,
                  delay_mix=0.10, phaser_mix=0.12, width_mod=0.18, pump_depth=0.0, warmth=0.05),
    "chorus": dict(filter_start=0.0, filter_end=0.0, reverb_start=0.18, reverb_end=0.22,
                   delay_mix=0.20, phaser_mix=0.10, width_mod=0.35, pump_depth=0.25, warmth=0.15),
    "bridge": dict(filter_start=0.0, filter_end=0.55, reverb_start=0.20, reverb_end=0.55,
                   delay_mix=0.32, phaser_mix=0.22, width_mod=0.30, pump_depth=0.15, warmth=0.05),
    "breakdown": dict(filter_start=0.15, filter_end=0.65, reverb_start=0.30, reverb_end=0.65,
                      delay_mix=0.35, phaser_mix=0.25, width_mod=0.35, pump_depth=0.20, warmth=0.0),
    "outro": dict(filter_start=0.0, filter_end=-0.85, reverb_start=0.20, reverb_end=0.65,
                  delay_mix=0.30, phaser_mix=0.15, width_mod=0.20, pump_depth=0.0, warmth=0.10),
    "trance_drift": dict(filter_start=-0.12, filter_end=0.12, reverb_start=0.22, reverb_end=0.28,
                         delay_mix=0.20, phaser_mix=0.18, width_mod=0.28, pump_depth=0.20, warmth=0.10),
}


SMOOTH_MS = 20.0       # one-pole time constant for macros that change over time (>= 10 ms)
KILL_MS = 8.0          # isolator kill/restore crossfade (a linear ramp of 5-10 ms)


def _smooth(c, sr, ms=SMOOTH_MS):
    """One-pole smoothing of a per-sample control curve so a step in it becomes a ramp, not a click. Curves that
    only drift slowly (preset ramps) are returned untouched."""
    c = np.asarray(c, dtype=np.float64)
    if len(c) < 2 or np.abs(np.diff(c)).max() < 1e-4:
        return c
    a = 1.0 - math.exp(-1.0 / max(ms * 1e-3 * sr, 1.0))
    try:
        from scipy.signal import lfilter
        return lfilter([a], [1.0, a - 1.0], c, zi=[(1.0 - a) * c[0]])[0]
    except ImportError:
        y = [0.0] * len(c)
        z = float(c[0])
        for i, v in enumerate(c.tolist()):
            z += a * (v - z)
            y[i] = z
        return np.asarray(y)


def _ramp(c, sr, ms=KILL_MS):
    """Linear-ramp (boxcar) smoothing: a 0 <-> 1 toggle becomes a crossfade of `ms` milliseconds."""
    c = np.asarray(c, dtype=np.float64)
    w = max(int(round(ms * 1e-3 * sr)), 1)
    if len(c) < 2 or w < 2 or np.abs(np.diff(c)).max() < 1e-4:
        return c
    pad = np.concatenate([np.full(w // 2, c[0]), c, np.full(w - w // 2, c[-1])])
    cs = np.concatenate([[0.0], np.cumsum(pad)])
    return (cs[w:w + len(c)] - cs[:len(c)]) / w


def _ctl(v, n, sr, lo=0.0, hi=None, ramp=False):
    """A macro as a clipped float (constant over the render) or, when given per sample (length n), a smoothed
    per-sample curve. Macros that change over time must come through here."""
    a = np.asarray(v, dtype=np.float64)
    if a.ndim == 0:
        return float(np.clip(a, lo, hi))
    if a.shape != (n,):
        raise ValueError(f"a time-varying macro needs {n} samples, got shape {a.shape}")
    a = _ramp(a, sr) if ramp else _smooth(a, sr)
    return np.clip(a, lo, hi)


def _col(v):
    """A macro as something that multiplies an (n, ch) block."""
    v = np.asarray(v)
    return v[:, None] if v.ndim == 1 else v


def _dj_bipolar_filter(x, sr, pos_curve, res=0.25):
    """TPT SVF DJ bipolar filter: pos in [-1, 1].
    pos < 0: LP sweeping 18000 Hz -> 180 Hz; pos > 0: HP sweeping 25 Hz -> 3500 Hz; pos == 0: bypass."""
    n, ch = x.shape
    pos = np.clip(pos_curve, -1.0, 1.0)
    if np.abs(pos).max() < 1e-4:
        return x.copy()
    Q = 0.707 + 2.2 * min(max(float(res), 0.0), 0.85)
    k = 1.0 / Q
    # Compute cutoff per sample
    fc = np.where(
        pos < 0.0,
        18000.0 * (180.0 / 18000.0) ** (-pos),
        25.0 * (3500.0 / 25.0) ** pos,
    )
    fc = np.minimum(fc, 0.45 * sr)
    g = np.tan(math.pi * fc / sr)
    a1 = (1.0 / (1.0 + g * (g + k))).tolist()
    gl = g.tolist()
    # Smooth dry/wet blend near 0 so bypass is 100% transparent without clicks
    wet_amt = np.clip(np.abs(pos) / 0.05, 0.0, 1.0)
    is_hp = (pos > 0.0)
    out = np.empty_like(x)
    for c in range(ch):
        ic1 = ic2 = 0.0
        xs = x[:, c].tolist()
        ys = [0.0] * n
        for i in range(n):
            a = a1[i]; gg = gl[i]
            v3 = xs[i] - ic2
            v1 = a * ic1 + gg * a * v3
            v2 = ic2 + gg * a * ic1 + gg * gg * a * v3
            ic1 = 2.0 * v1 - ic1
            ic2 = 2.0 * v2 - ic2
            filt = (xs[i] - k * v1 - v2) if is_hp[i] else v2
            w = wet_amt[i]
            ys[i] = xs[i] * (1.0 - w) + filt * w
        out[:, c] = ys
    return out


def _slow_phaser(x, sr, bpm, drift_bars, mix):
    """Slow tempo-synced 2-stage allpass phaser for hypnotic psychedelic motion."""
    if np.max(mix) <= 1e-4:
        return x
    n, ch = x.shape
    bar_s = 60.0 / bpm * 4.0
    lfo_hz = 1.0 / max(drift_bars * bar_s * 0.5, 0.5)
    t = np.arange(n) / sr
    # Sweep allpass break frequency 300 Hz <-> 2400 Hz
    fc = 300.0 * (2400.0 / 300.0) ** (0.5 + 0.5 * np.sin(2.0 * math.pi * lfo_hz * t))
    al = ((np.tan(math.pi * fc / sr) - 1.0) / (np.tan(math.pi * fc / sr) + 1.0)).tolist()
    wet = np.empty_like(x)
    for c in range(ch):
        z1 = z2 = 0.0
        xs = x[:, c].tolist()
        ys = [0.0] * n
        for i in range(n):
            a = al[i]
            y1 = a * xs[i] + z1
            z1 = xs[i] - a * y1
            y2 = a * y1 + z2
            z2 = y1 - a * y2
            ys[i] = 0.5 * (xs[i] + y2)
        wet[:, c] = ys
    m = _col(np.clip(mix, 0.0, 1.0))
    return x * (1.0 - m) + wet * m


def _stereo_width_breathe(x, sr, bpm, drift_bars, width_mod):
    """Slow M/S stereo width modulation (stereo only)."""
    if np.max(width_mod) <= 1e-4 or x.shape[1] != 2:
        return x
    n = len(x)
    bar_s = 60.0 / bpm * 4.0
    lfo_hz = 1.0 / max(drift_bars * bar_s, 1.0)
    t = np.arange(n) / sr
    side_gain = (1.0 + 0.65 * width_mod * (0.5 + 0.5 * np.sin(2.0 * math.pi * lfo_hz * t)))
    mid = 0.5 * (x[:, 0] + x[:, 1])
    side = 0.5 * (x[:, 0] - x[:, 1]) * side_gain
    out = np.empty_like(x)
    out[:, 0] = mid + side
    out[:, 1] = mid - side
    return out


def _space_reverb(x, sr, size=0.7):
    """Lush 4-comb diffuse reverb wash (block-vectorized for speed)."""
    n, ch = x.shape
    scale = 0.7 + 0.6 * min(max(float(size), 0.1), 1.0)
    comb_d = [max(32, int(round(ms * 1e-3 * sr * scale))) for ms in (31.3, 39.7, 47.9, 58.1)]
    fb = 0.62 + 0.24 * min(max(float(size), 0.1), 1.0)
    acc = np.zeros((n, ch))
    for idx, d in enumerate(comb_d):
        y = np.zeros((n, ch))
        for b in range(d, n, d):
            m = min(d, n - b)
            y[b:b + m] = x[b - d:b - d + m] + fb * y[b - d:b - d + m]
        # Slight L/R stereo decorrelation on stereo
        if ch == 2 and idx % 2 == 1:
            acc[:, 0] += y[:, 1]
            acc[:, 1] += y[:, 0]
        else:
            acc += y
    acc *= 0.25
    # Gentle 1-pole LP damping at 4.5 kHz
    al = 1.0 - math.exp(-2.0 * math.pi * 4500.0 / sr)
    h = al * (1.0 - al) ** np.arange(48)
    for c in range(ch):
        acc[:, c] = np.convolve(acc[:, c], h)[:n]
    return acc


def _tempo_delay(x, sr, bpm, mode="pingpong", div="3/16", fb=0.45):
    """Tempo-synced bus delay (pingpong, tape, or dub)."""
    n, ch = x.shape
    step = sr * 60.0 / bpm / 4.0
    d = max(32, int(round(DELAY_DIVS.get(div, 3.0) * step)))
    fb = min(max(float(fb), 0.0), 0.85)
    y = np.zeros((n, ch))
    if mode == "pingpong" and ch == 2:
        mono_in = 0.5 * (x[:, 0] + x[:, 1])
        for b in range(d, n, d):
            m = min(d, n - b)
            y[b:b + m, 0] = mono_in[b - d:b - d + m] + fb * y[b - d:b - d + m, 1]
            y[b:b + m, 1] = fb * y[b - d:b - d + m, 0]
    else:
        for b in range(d, n, d):
            m = min(d, n - b)
            y[b:b + m] = x[b - d:b - d + m] + fb * y[b - d:b - d + m]
        if mode in ("tape", "dub"):
            y = np.tanh(y * 1.15) / 1.15
    lp_hz = 2600.0 if mode == "dub" else (3400.0 if mode == "tape" else 5500.0)
    al = 1.0 - math.exp(-2.0 * math.pi * lp_hz / sr)
    h = al * (1.0 - al) ** np.arange(48)
    for c in range(ch):
        y[:, c] = np.convolve(y[:, c], h)[:n]
    return y


def _pump_env(n, sr, bpm, downbeat_s, depth):
    """1/4-note trance sidechain pump envelope."""
    if np.max(depth) <= 1e-4:
        return np.ones((n, 1))
    depth = np.clip(depth, 0.0, 1.0)
    beat = sr * 60.0 / bpm
    phase = ((np.arange(n) - downbeat_s * sr) % beat) / beat
    env = (1.0 - depth) + depth * (phase ** 0.65)
    return env[:, None]


def _butter2(x, sr, fc, kind):
    """2-pole Butterworth (Q 0.707) low- or high-pass, run as a truncated impulse response through an FFT
    (the same method as turnaround_fx._lowpass; a real-time port runs the biquad itself)."""
    fc = min(max(float(fc), 20.0), 0.45 * sr)
    w0 = 2 * math.pi * fc / sr
    al = math.sin(w0) / (2 * (1 / math.sqrt(2)))
    c = math.cos(w0)
    if kind == "lp":
        b0 = (1 - c) / 2; b1 = 1 - c; b2 = b0
    else:
        b0 = (1 + c) / 2; b1 = -(1 + c); b2 = b0
    a0 = 1 + al; a1 = -2 * c; a2 = 1 - al
    b0, b1, b2, a1, a2 = b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0
    h = np.zeros(16384)
    x1 = x2 = y1 = y2 = 0.0
    for i in range(len(h)):
        xi = 1.0 if i == 0 else 0.0
        y = b0 * xi + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        h[i] = y
        x2, x1, y2, y1 = x1, xi, y1, y
    n = len(x)
    nfft = 1 << int(math.ceil(math.log2(n + len(h))))
    H = np.fft.rfft(h, nfft)
    out = np.empty_like(x)
    for ch in range(x.shape[1]):
        out[:, ch] = np.fft.irfft(np.fft.rfft(x[:, ch], nfft) * H, nfft)[:n]
    return out


def _lr4(x, sr, fc):
    """Linkwitz-Riley 24 dB/oct crossover: (low, high). low + high is an allpass of x (flat level)."""
    return (_butter2(_butter2(x, sr, fc, "lp"), sr, fc, "lp"),
            _butter2(_butter2(x, sr, fc, "hp"), sr, fc, "hp"))


def _isolator_bands(x, sr, f_lo=250.0, f_hi=2500.0):
    """Low, mid and high bands of a 3-band LR4 isolator. The low band goes through the f_hi crossover's allpass
    too, so all three are phase-aligned and low + mid + high has a flat level (an allpass of x)."""
    lo, rest = _lr4(x, sr, f_lo)
    mid, hi = _lr4(rest, sr, f_hi)
    lo_l, lo_h = _lr4(lo, sr, f_hi)
    return lo_l + lo_h, mid, hi


def _isolator_eq(x, sr, low=1.0, mid=1.0, high=1.0, f_lo=250.0, f_hi=2500.0):
    """3-band DJ Isolator EQ (full kill at 0.0, unity at 1.0, +6 dB at 2.0). Returns (eq'd, aligned dry): the
    aligned dry is the same allpass the bands sum to, so a dry/wet mix with it does not comb. Unity on all three
    bands returns x itself for both (exact dry)."""
    low, mid, high = (np.maximum(np.asarray(g, dtype=np.float64), 0.0) for g in (low, mid, high))
    if all(np.abs(g - 1.0).max() < 1e-4 for g in (low, mid, high)):
        return x, x
    lo_band, mid_band, hi_band = _isolator_bands(x, sr, f_lo, f_hi)
    aligned = lo_band + mid_band + hi_band
    return lo_band * _col(low) + mid_band * _col(mid) + hi_band * _col(high), aligned


def _params(**kw):
    p = dict(
        trance=0.5,
        filter_pos=0.0,
        filter_res=0.25,
        filter_drift=0.2,
        drift_bars=16,
        reverb_mix=0.2,
        reverb_size=0.7,
        delay_mix=0.15,
        delay_mode="pingpong",
        delay_div="3/16",
        delay_fb=0.45,
        phaser_mix=0.1,
        width_mod=0.15,
        pump_depth=0.0,
        warmth=0.0,
        washout=0.0,
        iso_low=1.0,
        iso_mid=1.0,
        iso_high=1.0,
        keep_lows=True,
        keep_lows_hz=120.0,
        mix=1.0,
        preset=None,
        sections=None,
    )
    bad = set(kw) - set(p)
    if bad:
        raise TypeError("unknown parameter: " + ", ".join(sorted(bad)))
    p.update(kw)
    if p["delay_mode"] not in DELAY_MODES:
        raise ValueError(f"unknown delay_mode {p['delay_mode']!r} (one of: {', '.join(DELAY_MODES)})")
    if p["delay_div"] not in DELAY_DIVS:
        raise ValueError(f"unknown delay_div {p['delay_div']!r} (one of: {', '.join(DELAY_DIVS)})")
    return p


def _build_curves(n, sr, bpm, downbeat_s, p):
    """Build per-sample filter_pos and reverb_mix curves from preset/sections + slow drift."""
    bar_s = 60.0 / bpm * 4.0
    t = np.arange(n) / sr
    tr = np.clip(p["trance"], 0.0, 1.0)
    f_curve = np.broadcast_to(np.asarray(p["filter_pos"], dtype=np.float64), (n,)).copy()
    r_curve = np.broadcast_to(np.asarray(p["reverb_mix"], dtype=np.float64), (n,)).copy()

    if p["preset"] is not None:
        if p["preset"] not in SECTION_PRESETS:
            raise ValueError(f"unknown preset {p['preset']!r} (one of: {', '.join(SECTION_PRESETS)})")
        pr = SECTION_PRESETS[p["preset"]]
        f_curve = np.linspace(pr["filter_start"], pr["filter_end"], n)
        r_curve = np.linspace(pr["reverb_start"], pr["reverb_end"], n)
    elif p["sections"]:
        for sec in p["sections"]:
            name = sec.get("preset") or sec.get("name", "verse")
            pr = SECTION_PRESETS.get(name, SECTION_PRESETS["verse"])
            a = max(0, int(round((downbeat_s + sec["start_bar"] * bar_s) * sr)))
            b = min(n, int(round((downbeat_s + sec["end_bar"] * bar_s) * sr)))
            if b <= a:
                continue
            f_curve[a:b] = np.linspace(sec.get("filter_start", pr["filter_start"]),
                                       sec.get("filter_end", pr["filter_end"]), b - a)
            r_curve[a:b] = np.linspace(sec.get("reverb_start", pr["reverb_start"]),
                                       sec.get("reverb_end", pr["reverb_end"]), b - a)

    # Add slow multi-bar drift to filter
    drift = float(p["filter_drift"]) * tr
    if np.max(drift) > 1e-4:
        lfo_hz = 1.0 / max(p["drift_bars"] * bar_s, 1.0)
        f_curve = f_curve + 0.25 * drift * np.sin(2.0 * math.pi * lfo_hz * t)

    # Section edges and automated macros step; ramp them so the filter and reverb send glide instead of clicking
    f_curve = np.clip(_smooth(f_curve, sr) * tr, -1.0, 1.0)
    r_curve = np.clip(_smooth(r_curve, sr) * tr, 0.0, 1.0)
    return f_curve, r_curve


def render(x, sr, bpm, downbeat_s=0.0, **params):
    """Apply The Entrancer to a master or group stem. x: (n,) or (n, 2) float; returns same shape."""
    p = _params(**params)
    x = np.asarray(x, dtype=np.float64)
    mono = x.ndim == 1
    x2 = x[:, None] if mono else x
    n = len(x2)
    # Every macro that can change over time comes in as a scalar or a per-sample curve, and curves are ramped
    c = lambda name, hi=None, lo=0.0, **k: _ctl(p[name], n, sr, lo, hi, **k)
    tr = c("trance", 1.0)
    mix = c("mix", 1.0)
    wash = c("washout", 1.0)
    iso = [c(k, None, ramp=True) for k in ("iso_low", "iso_mid", "iso_high")]
    iso_unity = all(np.abs(g - 1.0).max() < 1e-4 for g in iso)
    fpos = c("filter_pos", 1.0, -1.0)
    rmix = c("reverb_mix")
    dmix = c("delay_mix")
    phmix = c("phaser_mix", 1.0)
    wmod = c("width_mod")
    pdep = c("pump_depth", 1.0)
    warm = c("warmth")
    if np.max(mix) <= 1e-6 or (np.max(tr) <= 1e-6 and iso_unity and np.max(wash) <= 1e-6):
        return x.copy()
    # Idle short-circuit: nothing set to do anything (no preset/sections, no drift, every send and mod at zero,
    # unity isolator, no washout) -> bit-identical dry, without the band split or any filter pass
    drift = float(p["filter_drift"]) * tr
    if (iso_unity and np.max(wash) <= 1e-6 and p["preset"] is None and not p["sections"]
            and np.max(np.abs(fpos)) < 1e-4 and np.max(drift) <= 1e-4
            and all(np.max(v * tr) <= 1e-4 for v in (rmix, dmix, phmix, wmod, pdep, warm))):
        return x.copy()

    # 3-Band DJ Isolator EQ (applied pre-crossover so full bass kill works even when keep_lows=True)
    x_eq, x_dry = _isolator_eq(x2, sr, *iso)

    if p["keep_lows"]:
        lo = _lowpass(x_eq, sr, p["keep_lows_hz"])
        hi = x_eq - lo
    else:
        lo = np.zeros_like(x_eq)
        hi = x_eq

    f_curve, r_curve = _build_curves(n, sr, bpm, downbeat_s, dict(p, trance=tr, filter_pos=fpos, reverb_mix=rmix))
    if np.max(wash) > 1e-4:
        # One-knob Washout (Fade-to-Grey): adds airy HP lift + huge reverb/delay swell + dry fade past 0.5
        f_curve = np.clip(f_curve + 0.65 * wash, -1.0, 1.0)
        r_curve = np.clip(r_curve + 0.75 * wash, 0.0, 1.0)

    proc = _dj_bipolar_filter(hi, sr, f_curve, res=p["filter_res"])
    proc = _slow_phaser(proc, sr, bpm, p["drift_bars"], phmix * tr)
    proc = _stereo_width_breathe(proc, sr, bpm, p["drift_bars"], wmod * tr)

    # Parallel space sends (reverb wash + tempo-synced delay), optionally pumped
    pump = _pump_env(n, sr, bpm, downbeat_s, pdep * tr)
    send_wet = np.zeros_like(proc)
    wash_hi = float(np.max(wash))
    if r_curve.max() > 1e-4:
        r_size = min(1.0, p["reverb_size"] + 0.25 * wash_hi)
        send_wet += _space_reverb(proc, sr, size=r_size) * r_curve[:, None]
    d_mix = np.minimum(1.0, dmix * tr + 0.55 * wash)
    if np.max(d_mix) > 1e-4:
        d_fb = min(0.85, float(p["delay_fb"]) + 0.25 * wash_hi)
        send_wet += _tempo_delay(proc, sr, bpm, mode=p["delay_mode"], div=p["delay_div"], fb=d_fb) * _col(d_mix)

    # Dry fade-out when washout > 0.5 so track dissolves cleanly into the cloud
    dry_gain = _col(np.where(wash <= 0.5, 1.0, np.maximum(0.0, 1.0 - (wash - 0.5) * 2.0)))
    proc = proc * dry_gain + send_wet * pump
    lo = lo * dry_gain

    warmth = warm * tr
    if np.max(warmth) > 1e-4:
        # Saturation, not a level change: divide by the drive so quiet material passes at unity gain and only the
        # peaks are rounded off. (Dividing by tanh(drive) instead turned warmth 1.0 into about +8 dB of gain.)
        drive = _col(1.0 + 1.5 * warmth)
        proc = np.tanh(proc * drive) / drive

    wet_full = lo + proc
    out = x_dry * (1.0 - _col(mix)) + wet_full * _col(mix)
    out[np.abs(out) < 1e-30] = 0.0                       # flush denormals out of the reverb/delay tails
    return out[:, 0] if mono else out


def main():
    import soundfile as sf
    ap = argparse.ArgumentParser(prog="hypnomix entrancer", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("infile")
    ap.add_argument("--bpm", type=float, required=True)
    ap.add_argument("--downbeat", type=float, default=0.0)
    ap.add_argument("--preset", choices=sorted(SECTION_PRESETS), default=None)
    ap.add_argument("--sections-json", default=None, help="JSON file of [{name, start_bar, end_bar}, ...]")
    ap.add_argument("--trance", type=float, default=0.5)
    ap.add_argument("--filter-pos", type=float, default=0.0)
    ap.add_argument("--filter-res", type=float, default=0.25)
    ap.add_argument("--filter-drift", type=float, default=0.2)
    ap.add_argument("--drift-bars", type=int, default=16)
    ap.add_argument("--reverb-mix", type=float, default=0.2)
    ap.add_argument("--reverb-size", type=float, default=0.7)
    ap.add_argument("--delay-mix", type=float, default=0.15)
    ap.add_argument("--delay-mode", choices=DELAY_MODES, default="pingpong")
    ap.add_argument("--delay-div", choices=sorted(DELAY_DIVS), default="3/16")
    ap.add_argument("--delay-fb", type=float, default=0.45)
    ap.add_argument("--phaser-mix", type=float, default=0.1)
    ap.add_argument("--width-mod", type=float, default=0.15)
    ap.add_argument("--pump-depth", type=float, default=0.0)
    ap.add_argument("--warmth", type=float, default=0.0)
    ap.add_argument("--washout", type=float, default=0.0, help="0..1 one-knob Fade-to-Grey washout")
    ap.add_argument("--iso-low", type=float, default=1.0, help="0=kill, 1=unity, 2=+6dB")
    ap.add_argument("--iso-mid", type=float, default=1.0)
    ap.add_argument("--iso-high", type=float, default=1.0)
    ap.add_argument("--no-keep-lows", action="store_true")
    ap.add_argument("--keep-lows-hz", type=float, default=120.0)
    ap.add_argument("--mix", type=float, default=1.0)
    ap.add_argument("--out")
    a = ap.parse_args(sys.argv[1:])
    sections = json.loads(Path(a.sections_json).read_text(encoding="utf-8")) if a.sections_json else None
    x, sr = sf.read(a.infile, dtype="float64", always_2d=False)
    y = render(
        x, sr, a.bpm, a.downbeat,
        trance=a.trance, filter_pos=a.filter_pos, filter_res=a.filter_res,
        filter_drift=a.filter_drift, drift_bars=a.drift_bars,
        reverb_mix=a.reverb_mix, reverb_size=a.reverb_size,
        delay_mix=a.delay_mix, delay_mode=a.delay_mode, delay_div=a.delay_div, delay_fb=a.delay_fb,
        phaser_mix=a.phaser_mix, width_mod=a.width_mod, pump_depth=a.pump_depth,
        warmth=a.warmth, washout=a.washout, iso_low=a.iso_low, iso_mid=a.iso_mid, iso_high=a.iso_high,
        keep_lows=not a.no_keep_lows, keep_lows_hz=a.keep_lows_hz,
        mix=a.mix, preset=a.preset, sections=sections,
    )
    out = a.out or str(Path(a.infile).with_name(Path(a.infile).stem + " (entrancer).wav"))
    sf.write(out, y, sr, subtype="PCM_24" if sf.info(a.infile).subtype != "FLOAT" else "FLOAT")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
