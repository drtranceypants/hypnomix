#!/usr/bin/env python3
"""The Entrancer: master & group-bus song-evolution processor.

Adds slow, hypnotic, section-aware movement and live performance FX:
  - 4-pole (24 dB/oct) cascaded ZDF-SVF DJ Bipolar Filter (-1.0 deep 24 Hz LP <- 0.0 flat -> +1.0 6.8 kHz HP)
    with perceptual wet/dry blend (default 70%) and extreme-end drift/bleed taper
  - 8-line Hadamard FDN Space Reverb Wash (Hall, Plate, anti-aliased quadrature +12st Shimmer)
  - Tempo-Synced Delay (pingpong, tape, dub, stereo, slapback, shimmer; 1/8, 3/16, 1/4, 1/8T, 1/2, 1 bar)
  - Multi-stage Quadrature Phaser, Stereo Width Imager, Sidechain Bus Pump (1/4, 1/8, 1/2)
  - 2x-Oversampled Analog Saturation (tape, tube, warm) & 5-Mode Multiband Cabinet-Voiced Distortion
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

DELAY_DIVS = {
    "1/8": 2.0,
    "3/16": 3.0,
    "1/4": 4.0,
    "1/8T": 4.0 / 3.0,
    "1/2": 8.0,
    "1 bar": 16.0,
    "2 bar": 32.0,
    "2/1": 32.0,
}
DELAY_MODES = ("pingpong", "tape", "dub", "stereo", "slapback", "shimmer")
REVERB_MODES = ("hall", "plate", "shimmer")
SAT_MODES = ("tape", "tube", "warm")
DIST_MODES = ("tube_drive", "warm_overdrive", "tape_crunch", "velvet_fuzz", "wavefold_grit")
PUMP_RATES = {"1/4": 1.0, "1/8": 2.0, "1/2": 0.5}

BW4_K1 = 1.8477590650225735
BW4_K2 = 0.7653668647301796

SECTION_PRESETS = {
    "clean_flat": dict(filter_start=0.0, filter_end=0.0, reverb_start=0.0, reverb_end=0.0,
                       delay_mix=0.0, phaser_mix=0.0, width_mod=0.0, pump_depth=0.0, warmth=0.0),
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
    """One-pole smoothing of a per-sample control curve so a step in it becomes a ramp, not a click."""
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
    per-sample curve."""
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


def _soft_sat_arr(x):
    """Padé rational tanh approximant matching HypnoMix Entrancer's Lua DSP."""
    xc = np.clip(x, -3.0, 3.0)
    x2 = xc * xc
    y = xc * (27.0 + x2) / (27.0 + 9.0 * x2)
    return np.where(x > 3.0, 1.0, np.where(x < -3.0, -1.0, y))


def _soft_ceiling_arr(x):
    """Studio soft ceiling: 100% linear below 0.72, asymptotic ceiling < 0.96 (-0.35 dBFS)."""
    ax = np.abs(x)
    over = np.maximum(0.0, ax - 0.72)
    y = 0.72 + 0.24 * (over / (0.24 + over))
    return np.where(ax <= 0.72, x, np.sign(x) * y)


def _one_pole_lp(x, sr, fc):
    """Exact 1-pole low-pass filter across columns of x."""
    a = 1.0 - math.exp(-2.0 * math.pi * min(max(float(fc), 5.0), 0.48 * sr) / sr)
    try:
        from scipy.signal import lfilter
        return lfilter([a], [1.0, a - 1.0], x, axis=0)
    except ImportError:
        out = np.empty_like(x)
        for c in range(x.shape[1]):
            z = 0.0
            xs = x[:, c].tolist()
            ys = [0.0] * len(xs)
            for i, v in enumerate(xs):
                z += a * (v - z)
                ys[i] = z
            out[:, c] = ys
        return out


def _dc_block(x, r=0.996):
    """First-order DC blocker matching the Lua DSP's asymmetric tube/fuzz stages."""
    try:
        from scipy.signal import lfilter
        return lfilter([1.0, -1.0], [1.0, -r], x, axis=0)
    except ImportError:
        out = np.empty_like(x)
        for c in range(x.shape[1]):
            px = py = 0.0
            xs = x[:, c].tolist()
            ys = [0.0] * len(xs)
            for i, v in enumerate(xs):
                py = v - px + r * py
                px = v
                ys[i] = py
            out[:, c] = ys
        return out


def _zdf_lpf2_fixed(x, sr, fc, k=1.414213562):
    """2-pole Cytomic ZDF TPT SVF low-pass with fixed cutoff fc and damping k."""
    g = math.tan(math.pi * min(max(float(fc), 12.0), 0.45 * sr) / sr)
    a1 = 1.0 / (1.0 + g * (g + k))
    a2 = g * a1
    a3 = g * a2
    try:
        from scipy.signal import lfilter
        # Equivalent bilinear biquad for fixed-coefficient 2-pole TPT SVF low-pass
        g2 = g * g
        d = 1.0 + k * g + g2
        b = [g2 / d, 2.0 * g2 / d, g2 / d]
        a = [1.0, 2.0 * (g2 - 1.0) / d, (1.0 - k * g + g2) / d]
        return lfilter(b, a, x, axis=0)
    except ImportError:
        out = np.empty_like(x)
        for c in range(x.shape[1]):
            ic1 = ic2 = 0.0
            xs = x[:, c].tolist()
            ys = [0.0] * len(xs)
            for i, s in enumerate(xs):
                v3 = s - ic2
                v1 = a1 * ic1 + a2 * v3
                v2 = ic2 + a2 * ic1 + a3 * v3
                ic1 = 2.0 * v1 - ic1
                ic2 = 2.0 * v2 - ic2
                ys[i] = v2
            out[:, c] = ys
        return out


def _dj_bipolar_filter(x, sr, pos_curve, res=0.0, filter_wet=1.0, wash_curve=0.0):
    """4-pole (24 dB/oct) cascaded Cytomic ZDF TPT SVF DJ bipolar filter:
      pos < 0: 2 cascaded 2-pole ZDF LPF stages sweeping 20.5 kHz -> 24 Hz
      pos > 0: 2 cascaded 2-pole ZDF HPF stages sweeping 16 Hz -> 6800 Hz
      pos == 0: ruler-flat 0.00 dB response
    Uses cascaded 2-pole ZDF allpass phase-aligned dry path + linear wet/dry blend so no phase notch occurs."""
    n, ch = x.shape
    pos = np.broadcast_to(np.clip(pos_curve, -1.0, 1.0), (n,)).astype(np.float64)
    wash = np.broadcast_to(np.clip(wash_curve, 0.0, 1.0), (n,)).astype(np.float64)
    if np.abs(pos).max() < 1e-4 and np.max(wash) <= 1e-3:
        return x.copy()
    fwet = np.broadcast_to(np.clip(filter_wet, 0.0, 1.0), (n,)).astype(np.float64)
    if np.max(fwet) <= 1e-3 and np.max(wash) <= 1e-3:
        return x.copy()

    eff_res = np.clip(float(res) * 0.86 * (1.0 - 0.55 * wash), 0.0, 0.86)
    af = np.abs(pos)

    # Target cutoffs & 4th-order Butterworth / resonant damping coefficients
    u_lp = np.clip((-pos - 0.001) / 0.999, 0.0, 1.0)
    wash_fc_lp = 20500.0 - 13300.0 * (wash ** 1.25)
    fc_lp = np.where(pos < -0.001, np.minimum(wash_fc_lp, 20500.0 * ((24.0 / 20500.0) ** (u_lp ** 0.85))), wash_fc_lp)
    eng_lp = np.where(pos < -0.001, np.clip(u_lp / 0.08, 0.0, 1.0), 0.0)
    res_fl = 1.0 - 0.55 * np.clip((u_lp - 0.82) / 0.18, 0.0, 1.0)
    k1_lp = 1.0 / (0.54119610 + 0.35 * eff_res * eng_lp * res_fl)
    k2_lp = 1.0 / (1.30656296 + 2.40 * eff_res * eng_lp * res_fl)

    u_hp = np.clip((pos - 0.001) / 0.999, 0.0, 1.0)
    v_hp = np.clip((u_hp - 0.02) / 0.98, 0.0, 1.0)
    fc_hp_ramp = np.where(u_hp < 0.02, 4.0 + (16.0 - 4.0) * (u_hp / 0.02), 16.0 * ((6800.0 / 16.0) ** (v_hp ** 0.85)))
    fc_hp = np.where(pos > 0.001, fc_hp_ramp, 4.0)
    eng_hp = np.where(pos > 0.001, np.clip(u_hp / 0.08, 0.0, 1.0), 0.0)
    k1_hp = 1.0 / (0.54119610 + 0.35 * eff_res * eng_hp)
    k2_hp = 1.0 / (1.30656296 + 2.40 * eff_res * eng_hp)

    # Per-sample 4.5 ms slew on g, k, and wet/dry gains
    tgt_g_lp = _smooth(np.tan(math.pi * np.clip(fc_lp, 18.0, 0.44 * sr) / sr), sr, ms=4.5)
    tgt_g_hp = _smooth(np.tan(math.pi * np.clip(fc_hp, 2.0, 0.44 * sr) / sr), sr, ms=4.5)
    k1_lp = _smooth(k1_lp, sr, ms=4.5)
    k2_lp = _smooth(k2_lp, sr, ms=4.5)
    k1_hp = _smooth(k1_hp, sr, ms=4.5)
    k2_hp = _smooth(k2_hp, sr, ms=4.5)

    res_pad = 1.0 / np.sqrt(1.0 + 0.85 * eff_res * np.clip(af * 6.0, 0.0, 1.0))
    eff_fmix = np.clip(fwet + (1.0 - fwet) * wash, 0.0, 1.0)
    f_eng_u = np.clip(np.maximum((af - 0.002) / 0.023, wash / 0.002), 0.0, 1.0)
    f_act = f_eng_u * f_eng_u * (3.0 - 2.0 * f_eng_u)
    wet_amt = np.where((eff_fmix <= 0.0005) | (f_act <= 0.0001), 0.0, f_act * eff_fmix)
    fdry = _smooth(1.0 - wet_amt, sr, ms=4.5)
    fwet_g = _smooth(wet_amt * res_pad, sr, ms=4.5)
    fap_g = _smooth(f_act, sr, ms=4.5)

    lp1_a1 = (1.0 / (1.0 + tgt_g_lp * (tgt_g_lp + k1_lp))).tolist()
    lp1_a2 = (tgt_g_lp * (1.0 / (1.0 + tgt_g_lp * (tgt_g_lp + k1_lp)))).tolist()
    lp2_a1 = (1.0 / (1.0 + tgt_g_lp * (tgt_g_lp + k2_lp))).tolist()
    lp2_a2 = (tgt_g_lp * (1.0 / (1.0 + tgt_g_lp * (tgt_g_lp + k2_lp)))).tolist()
    kap_l = (0.5 * (k1_lp + k2_lp))
    apl_a1 = (1.0 / (1.0 + tgt_g_lp * (tgt_g_lp + kap_l))).tolist()
    apl_a2 = (tgt_g_lp * (1.0 / (1.0 + tgt_g_lp * (tgt_g_lp + kap_l)))).tolist()
    kap_ll = kap_l.tolist()
    glp = tgt_g_lp.tolist()

    hp1_a1 = (1.0 / (1.0 + tgt_g_hp * (tgt_g_hp + k1_hp))).tolist()
    hp1_a2 = (tgt_g_hp * (1.0 / (1.0 + tgt_g_hp * (tgt_g_hp + k1_hp)))).tolist()
    hp2_a1 = (1.0 / (1.0 + tgt_g_hp * (tgt_g_hp + k2_hp))).tolist()
    hp2_a2 = (tgt_g_hp * (1.0 / (1.0 + tgt_g_hp * (tgt_g_hp + k2_hp)))).tolist()
    kap_h = (0.5 * (k1_hp + k2_hp))
    aph_a1 = (1.0 / (1.0 + tgt_g_hp * (tgt_g_hp + kap_h))).tolist()
    aph_a2 = (tgt_g_hp * (1.0 / (1.0 + tgt_g_hp * (tgt_g_hp + kap_h)))).tolist()
    kap_hl = kap_h.tolist()
    ghp = tgt_g_hp.tolist()
    k1h = k1_hp.tolist()
    k2h = k2_hp.tolist()
    dry_l = fdry.tolist()
    wet_l = fwet_g.tolist()
    ap_e = fap_g.tolist()

    out = np.empty_like(x)
    for c in range(ch):
        s0 = s1 = s2 = s3 = s4 = s5 = s6 = s7 = 0.0
        ap0 = ap1 = ap2 = ap3 = 0.0
        xs = x[:, c].tolist()
        ys = [0.0] * n
        for i in range(n):
            xi = xs[i]
            gl = glp[i]
            # Stage 1 & 2: 4-pole ZDF LPF
            a1 = lp1_a1[i]; a2 = lp1_a2[i]; a3 = gl * a2
            v3 = xi - s1; v1 = a1 * s0 + a2 * v3; v2 = s1 + a2 * s0 + a3 * v3
            s0 = 2.0 * v1 - s0; s1 = 2.0 * v2 - s1
            u1 = v2

            a1 = lp2_a1[i]; a2 = lp2_a2[i]; a3 = gl * a2
            v3 = u1 - s3; v1 = a1 * s2 + a2 * v3; v2 = s3 + a2 * s2 + a3 * v3
            s2 = 2.0 * v1 - s2; s3 = 2.0 * v2 - s3
            u2 = v2

            # Stage 3 & 4: 4-pole ZDF HPF
            gh = ghp[i]
            a1 = hp1_a1[i]; a2 = hp1_a2[i]; a3 = gh * a2
            v3 = u2 - s5; v1 = a1 * s4 + a2 * v3; v2 = s5 + a2 * s4 + a3 * v3
            s4 = 2.0 * v1 - s4; s5 = 2.0 * v2 - s5
            u3 = u2 - k1h[i] * v1 - v2

            a1 = hp2_a1[i]; a2 = hp2_a2[i]; a3 = gh * a2
            v3 = u3 - s7; v1 = a1 * s6 + a2 * v3; v2 = s7 + a2 * s6 + a3 * v3
            s6 = 2.0 * v1 - s6; s7 = 2.0 * v2 - s7
            u4 = u3 - k2h[i] * v1 - v2

            # Cascaded 2-pole ZDF allpass matching 4-pole LPF + HPF phase
            a1 = apl_a1[i]; a2 = apl_a2[i]; a3 = gl * a2
            v3 = xi - ap1; v1 = a1 * ap0 + a2 * v3; v2 = ap1 + a2 * ap0 + a3 * v3
            ap0 = 2.0 * v1 - ap0; ap1 = 2.0 * v2 - ap1
            ap_lp = xi - 2.0 * kap_ll[i] * v1

            a1 = aph_a1[i]; a2 = aph_a2[i]; a3 = gh * a2
            v3 = ap_lp - ap3; v1 = a1 * ap2 + a2 * v3; v2 = ap3 + a2 * ap2 + a3 * v3
            ap2 = 2.0 * v1 - ap2; ap3 = 2.0 * v2 - ap3
            ap_out = ap_lp - 2.0 * kap_hl[i] * v1

            dry_ref = xi + ap_e[i] * (ap_out - xi)
            ys[i] = dry_ref * dry_l[i] + u4 * wet_l[i]
        out[:, c] = ys
    return out


def _analog_saturation(x, sr, amount, mode="tape"):
    """4x-oversampled analog saturation (tape, tube, warm) with calibrated loudness compensation."""
    amt = np.clip(amount, 0.0, 1.25)
    if np.max(amt) <= 1e-4:
        return x
    m_idx = mode if isinstance(mode, int) else SAT_MODES.index(mode)
    drives = (5.8, 4.2, 4.6)
    trims = (0.32, 0.43, 0.39)
    drv = _col(1.0 + drives[m_idx] * (amt ** 1.05))
    trm = _col(1.0 / (1.0 + ((1.0 / trims[m_idx]) - 1.0) * (amt ** 0.78)))
    wet = _col(np.clip(amt * (0.66 if m_idx == 2 else 0.84), 0.0, 1.0))

    lo_fc = 130.0 if m_idx == 0 else 230.0
    lo_g = (0.20 if m_idx == 0 else (-0.14 if m_idx == 2 else 0.06)) * amt
    base_in = (0.64 * x + 0.36 * _one_pole_lp(x, sr, 5200.0)) if m_idx == 1 else x
    pre = base_in + _col(lo_g) * _one_pole_lp(x, sr, lo_fc)
    xl = pre * drv
    xp = np.vstack([np.zeros((1, xl.shape[1])), xl[:-1]])
    x1, x2, x3 = 0.75 * xp + 0.25 * xl, 0.50 * xp + 0.50 * xl, 0.25 * xp + 0.75 * xl

    if m_idx == 1:
        b = _col(0.24 * amt)
        sb = _soft_sat_arr(b)
        raw = 0.25 * (
            (_soft_sat_arr(x1 + b + 0.12 * x1 * np.abs(x1)) - sb) +
            (_soft_sat_arr(x2 + b + 0.12 * x2 * np.abs(x2)) - sb) +
            (_soft_sat_arr(x3 + b + 0.12 * x3 * np.abs(x3)) - sb) +
            (_soft_sat_arr(xl + b + 0.12 * xl * np.abs(xl)) - sb)
        )
        dc = _dc_block(raw) * trm
        hi = _one_pole_lp(dc, sr, 8600.0)
        hf_m = _col(0.36 * amt)
        shaped = dc * (1.0 - hf_m) + hi * hf_m
    elif m_idx == 2:
        raw = 0.25 * (
            x1 / np.sqrt(1.0 + x1 * x1) + x2 / np.sqrt(1.0 + x2 * x2) +
            x3 / np.sqrt(1.0 + x3 * x3) + xl / np.sqrt(1.0 + xl * xl)
        ) * 1.18 * trm
        hi = _one_pole_lp(raw, sr, 9600.0)
        hf_m = _col(0.30 * amt)
        shaped = raw * (1.0 - hf_m) + hi * hf_m
    else:
        raw = 0.25 * (_soft_sat_arr(x1) + _soft_sat_arr(x2) + _soft_sat_arr(x3) + _soft_sat_arr(xl)) * 1.08 * trm
        hi = _one_pole_lp(raw, sr, 11200.0)
        hf_m = _col(0.38 * amt)
        shaped = raw * (1.0 - hf_m) + hi * hf_m
    return x * (1.0 - wet) + shaped * wet


def _musical_distortion(x, sr, amount, mode="tube_drive"):
    """5-mode multiband oversampled warm cabinet-voiced distortion."""
    amt = np.clip(amount, 0.0, 1.0)
    if np.max(amt) <= 1e-4:
        return x
    m_idx = mode if isinstance(mode, int) else DIST_MODES.index(mode)
    drives = (4.2, 6.8, 5.6, 7.4, 4.0)
    trims = (0.48, 0.40, 0.44, 0.41, 0.50)
    amt_hi = float(np.max(amt))

    sub = _zdf_lpf2_fixed(x, sr, 135.0, k=1.414213562)
    mid = x - sub
    sub_out = _soft_sat_arr(sub * _col(1.0 + 0.55 * amt)) / _col(1.0 + 0.18 * amt)

    php_fc = 520.0 if m_idx == 1 else (380.0 if m_idx == 3 else 300.0)
    mid_lo = _one_pole_lp(mid, sr, php_fc)
    mid_hp = mid - mid_lo
    mid_bp = _one_pole_lp(mid_hp, sr, 1650.0 if m_idx == 1 else 2200.0)
    base_mid = (mid + _col(0.30 * amt) * mid_lo) if m_idx == 2 else ((0.52 * mid + 0.48 * mid_hp) if m_idx == 3 else mid)
    mid_push = 0.65 if m_idx == 1 else (0.14 if m_idx == 0 else (0.20 if m_idx >= 3 else 0.30))
    ilp_fc = 3200.0 if m_idx == 4 else (5600.0 if m_idx == 3 else 7500.0)
    focused = _one_pole_lp(base_mid + _col(mid_push * amt) * mid_bp, sr, ilp_fc)

    drv = _col(1.0 + drives[m_idx] * (amt ** 1.08))
    trm = _col(1.0 / (1.0 + ((1.0 / trims[m_idx]) - 1.0) * (amt ** 0.75)))
    xl = focused * drv

    def _shape(u):
        if m_idx == 0:
            b = _col(0.30 * amt)
            return _soft_sat_arr(u + b + 0.18 * u * np.abs(u)) - _soft_sat_arr(b)
        if m_idx == 1:
            s1 = _soft_sat_arr(u * 1.15)
            return 0.42 * (u / np.sqrt(1.0 + u * u)) + 0.58 * _soft_sat_arr(s1 * 1.25)
        if m_idx == 2:
            s1 = _soft_sat_arr(u * 0.85)
            return _soft_sat_arr(s1 * 1.45 + 0.12 * s1 * s1) - _col(0.03 * amt)
        if m_idx == 3:
            s1 = _soft_sat_arr(u * 0.62 + _col(0.12 * amt))
            return _soft_sat_arr(s1 * 1.55 + _col(0.24 * amt) * (np.abs(s1) - 0.25 * s1 * s1))
        uc = np.clip(u, -1.85, 1.85)
        return 0.38 * np.sin(uc * 1.18) + 0.62 * _soft_sat_arr(u * 1.05)

    xp = np.vstack([np.zeros((1, xl.shape[1])), xl[:-1]])
    if m_idx >= 3:
        raw_d = _dc_block(0.25 * (
            _shape(0.75 * xp + 0.25 * xl) + _shape(0.50 * xp + 0.50 * xl)
            + _shape(0.25 * xp + 0.75 * xl) + _shape(xl)
        ))
    else:
        raw_d = _dc_block(0.5 * (_shape(0.5 * (xp + xl)) + _shape(xl)))

    cab_base = 3500.0 if m_idx == 2 else (3600.0 if m_idx >= 3 else (3800.0 if m_idx == 1 else 4400.0))
    cab = _zdf_lpf2_fixed(raw_d, sr, cab_base - 600.0 * amt_hi, k=1.414213562 if m_idx >= 3 else 1.36) * trm
    wet = _col((0.72 if m_idx >= 3 else 0.78) * (amt ** 0.85))
    dry = 1.0 - 0.68 * wet
    return sub_out + mid * dry + cab * wet


def _slow_phaser(x, sr, bpm, drift_bars, mix, stages=4):
    """Multi-stage stereo quadrature resonant allpass phaser (2..8 stages)."""
    if np.max(mix) <= 1e-4:
        return x
    n, ch = x.shape
    bar_s = 60.0 / bpm * 4.0
    lfo_hz = 1.0 / max(bar_s * 0.85, 0.35)
    t = np.arange(n) / sr
    n_st = min(max(int(round(stages)), 2), 8)
    m_arr = np.broadcast_to(np.clip(mix, 0.0, 1.0), (n,))
    stg_scale = 4.0 / max(n_st, 4.0)
    fb_arr = ((0.14 + 0.14 * m_arr) * stg_scale).tolist()
    fb_lp_a = 1.0 - math.exp(-2.0 * math.pi * 1850.0 / sr)
    wet = np.empty_like(x)
    for c in range(ch):
        ph_off = (0.5 * math.pi) if c == 1 else 0.0
        lfo = 0.5 + 0.5 * np.sin(2.0 * math.pi * lfo_hz * t + ph_off)
        fc = np.clip(155.0 * (7.2 ** lfo), 80.0, 0.43 * sr)
        tn = np.tan(math.pi * fc / sr)
        al = ((tn - 1.0) / (tn + 1.0)).tolist()
        zs = [0.0] * n_st
        fb_s = fb_lp = 0.0
        xs = x[:, c].tolist()
        ys = [0.0] * n
        for i in range(n):
            a = al[i]
            fb_lp += fb_lp_a * (fb_s - fb_lp)
            u = xs[i] + fb_arr[i] * fb_lp
            if u > 3.0:
                u = 1.0
            elif u < -3.0:
                u = -1.0
            else:
                u2 = u * u
                u = u * (27.0 + u2) / (27.0 + 9.0 * u2)
            for st in range(n_st):
                y_st = a * u + zs[st]
                zs[st] = u - a * y_st
                u = y_st
            fb_s = u * 0.85
            ys[i] = u
        wet[:, c] = ys
    wet_bp = _one_pole_lp(wet - _one_pole_lp(wet, sr, 185.0), sr, 2650.0)
    m = _col(m_arr)
    return x * (1.0 - 0.14 * m) + wet_bp * (0.48 * m)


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


def _schroeder_ap(x, delay_samps, g):
    """Series Schroeder allpass diffuser across columns of x."""
    n, ch = x.shape
    d = max(4, int(delay_samps))
    try:
        from scipy.signal import lfilter
        b = np.zeros(d + 1); a = np.zeros(d + 1)
        b[0] = g; b[d] = 1.0
        a[0] = 1.0; a[d] = g
        return lfilter(b, a, x, axis=0)
    except ImportError:
        out = np.empty_like(x)
        for c in range(ch):
            buf = [0.0] * d
            idx = 0
            xs = x[:, c].tolist()
            ys = [0.0] * n
            for i, s in enumerate(xs):
                rd = buf[idx]
                v = s - g * rd
                buf[idx] = v
                idx = (idx + 1) % d
                ys[i] = rd + g * v
            out[:, c] = ys
        return out


def _octave_shimmer(x, sr):
    """Constant-power 4-grain +12st octave pitch shifter (180 ms half-sine crossfade: zero tail flutter!)."""
    n, ch = x.shape
    pre = _zdf_lpf2_fixed(x, sr, 3300.0, k=1.414213562)
    grain_n = 4 * max(512, int(round(sr * 0.045)))
    half_g = grain_n // 2
    qtr_g = grain_n // 4
    win = np.sin(math.pi * np.arange(grain_n) / grain_n)
    idx = np.arange(n)
    k0 = idx % grain_n
    k1 = (k0 + qtr_g) % grain_n
    k2 = (k0 + half_g) % grain_n
    k3 = (k1 + half_g) % grain_n
    r0 = np.maximum(0, idx - ((2 * grain_n) - k0))
    r1 = np.maximum(0, idx - ((2 * grain_n) - k1))
    r2 = np.maximum(0, idx - ((2 * grain_n) - k2))
    r3 = np.maximum(0, idx - ((2 * grain_n) - k3))
    w0, w1, w2, w3 = win[k0], win[k1], win[k2], win[k3]
    out = np.zeros_like(x)
    if ch == 2:
        out[:, 0] = 0.7071 * (w0 * pre[r0, 0] + w2 * pre[r2, 0] + w1 * (0.72 * pre[r1, 0] + 0.28 * pre[r1, 1]) + w3 * (0.72 * pre[r3, 0] + 0.28 * pre[r3, 1]))
        out[:, 1] = 0.7071 * (w1 * pre[r1, 1] + w3 * pre[r3, 1] + w0 * (0.72 * pre[r0, 1] + 0.28 * pre[r0, 0]) + w2 * (0.72 * pre[r2, 1] + 0.28 * pre[r2, 0]))
    else:
        out[:, 0] = 0.7071 * (w0 * pre[r0, 0] + w1 * pre[r1, 0] + w2 * pre[r2, 0] + w3 * pre[r3, 0])
    hp = out - _one_pole_lp(out, sr, 380.0)
    return _one_pole_lp(_one_pole_lp(hp, sr, 4200.0), sr, 4200.0)


def _space_reverb(x, sr, size=0.7, mode="hall"):
    """Lush diffused reverb wash (hall, plate, or constant-power +12st shimmer)."""
    n, ch = x.shape
    m_name = REVERB_MODES[mode] if isinstance(mode, int) else mode
    sz = min(max(float(size), 0.1), 1.0)
    hp1 = x - _one_pole_lp(x, sr, 320.0 if m_name == "shimmer" else 195.0)
    clean = (hp1 - _one_pole_lp(hp1, sr, 320.0)) if m_name == "shimmer" else hp1
    clean = _one_pole_lp(clean, sr, 9200.0 if m_name == "plate" else (13500.0 if m_name == "shimmer" else 6800.0))
    for ms, g in ((2.41, 0.67), (4.63, 0.67), (8.29, 0.63), (13.07, 0.63)):
        clean = _schroeder_ap(clean, round(ms * 1e-3 * sr), g)
    scale = (0.52 + 0.58 * sz) if m_name == "plate" else ((0.72 + 0.86 * sz) if m_name == "shimmer" else (0.65 + 0.70 * sz))
    comb_d = [max(32, int(round(ms * 1e-3 * sr * scale))) for ms in (24.1, 29.3, 36.7, 44.9, 53.3, 65.9, 79.7, 97.1)]
    fb = (0.58 + 0.22 * sz) if m_name == "plate" else ((0.64 + 0.21 * sz) if m_name == "shimmer" else (0.60 + 0.22 * sz))
    acc = np.zeros((n, ch))
    signs = (1.0, -1.0, 1.0, 1.0, -1.0, 1.0, -1.0, 1.0)
    for idx, d in enumerate(comb_d):
        y = np.zeros((n, ch))
        g_line = fb ** ((comb_d[idx] / sr) / 0.052)
        for b in range(d, n, d):
            m = min(d, n - b)
            y[b:b + m] = clean[b - d:b - d + m] + g_line * y[b - d:b - d + m]
        sgn = signs[idx]
        if ch == 2 and idx % 2 == 1:
            acc[:, 0] += sgn * y[:, 1]
            acc[:, 1] -= sgn * y[:, 0]
        else:
            acc += sgn * y
    acc *= (1.0 / len(comb_d)) * 1.58
    for ms, g in ((4.19, 0.60), (7.39, 0.58)):
        acc = _schroeder_ap(acc, round(ms * 1e-3 * sr), g)
    acc = acc - _one_pole_lp(acc, sr, 255.0 if m_name == "shimmer" else 165.0)
    lp_hz = 7600.0 if m_name == "plate" else (5400.0 if m_name == "shimmer" else 5200.0)
    acc = _one_pole_lp(acc, sr, lp_hz)
    if m_name == "plate":
        acc = acc + 0.22 * (acc - _one_pole_lp(acc, sr, 3600.0))
    elif m_name == "shimmer":
        sh = _octave_shimmer(acc, sr)
        acc = 0.84 * acc + 0.44 * sh
    return acc


def _drum_gate_env(x, sr):
    """Fast-minus-slow transient envelope detector (2 ms attack / 90 ms decay) isolating percussive drum hits."""
    mono_abs = np.mean(np.abs(x), axis=1)
    a_fa = 1.0 - math.exp(-1.0 / max(0.0015 * sr, 1.0))
    a_fr = 1.0 - math.exp(-1.0 / max(0.0300 * sr, 1.0))
    a_sa = 1.0 - math.exp(-1.0 / max(0.0260 * sr, 1.0))
    a_sr = 1.0 - math.exp(-1.0 / max(0.5200 * sr, 1.0))
    a_ga = 1.0 - math.exp(-1.0 / max(0.0020 * sr, 1.0))
    a_gr = 1.0 - math.exp(-1.0 / max(0.0900 * sr, 1.0))
    fast = slow = gate = 0.0
    g_arr = [0.0] * len(mono_abs)
    for i, e in enumerate(mono_abs.tolist()):
        fast += (a_fa if e > fast else a_fr) * (e - fast)
        slow += (a_sa if e > slow else a_sr) * (e - slow)
        crest = max(0.0, fast - 1.08 * slow) / (slow + 0.015)
        tgt = min(max((crest - 0.12) * 3.2, 0.0), 1.0)
        gate += (a_ga if tgt > gate else a_gr) * (tgt - gate)
        g_arr[i] = gate
    return np.asarray(g_arr, dtype=np.float64)


def _percussive_gate(x, sr):
    """Fast-minus-slow transient envelope gate (2 ms attack / 90 ms decay) for Drums-Only delay."""
    return x * _drum_gate_env(x, sr)[:, None]


def _tempo_delay(x, sr, bpm, mode="pingpong", div="3/16", fb=0.45, drums_only=False):
    """Tempo-synced bus delay (pingpong, tape, dub, stereo, slapback, or shimmer)."""
    n, ch = x.shape
    if n == 0:
        return x.copy()
    sr = max(1, int(sr))
    bpm = max(1.0, float(bpm))
    x_in = _percussive_gate(x, sr) if drums_only else x
    step = sr * 60.0 / bpm / 4.0
    d = max(32, int(round(DELAY_DIVS.get(div, 3.0) * step)))
    if mode == "slapback":
        d = max(32, int(round(d * 0.35)))
    fb = min(max(float(fb), 0.0), 0.85)
    if mode == "slapback":
        fb *= 0.42
    y = np.zeros((n, ch))
    if mode == "pingpong" and ch == 2:
        mono_in = 0.5 * (x_in[:, 0] + x_in[:, 1])
        for b in range(d, n, d):
            m = min(d, n - b)
            y[b:b + m, 0] = mono_in[b - d:b - d + m] + fb * y[b - d:b - d + m, 1]
            y[b:b + m, 1] = fb * y[b - d:b - d + m, 0]
    else:
        for b in range(d, n, d):
            m = min(d, n - b)
            y[b:b + m] = x_in[b - d:b - d + m] + fb * y[b - d:b - d + m]
        if mode in ("tape", "dub"):
            y = np.tanh(y * 1.15) / 1.15
    lp_hz = 2600.0 if mode == "dub" else (3400.0 if mode == "tape" else (7500.0 if mode == "stereo" else 5500.0))
    y = _one_pole_lp(y, sr, lp_hz)
    if mode == "shimmer":
        y = 0.48 * y + 0.62 * _octave_shimmer(y, sr)
    return y


def _detect_kick_downbeat_s(x2, sr, bpm):
    """Detect the song's real kick beat + 4-beat bar phase offset (in seconds) from low-frequency (<155 Hz) onset flux."""
    n = len(x2)
    beat_s = 60.0 / max(20.0, float(bpm))
    if n < int(0.8 * sr) or beat_s <= 0.0:
        return 0.0
    mono = np.mean(x2, axis=1)
    # Decimate to ~1500 Hz (mirrors Lua CTRL_BLOCK=32 @ 48 kHz) for fast, noise-immune kick detection
    step = max(1, int(round(sr / 1500.0)))
    dec = mono[::step]
    dsr = sr / float(step)
    lp = _one_pole_lp(dec[:, None], dsr, 145.0)[:, 0]
    ke = np.abs(lp)
    fast = _one_pole_lp(ke[:, None], dsr, 38.0)[:, 0]
    slow = _one_pole_lp(ke[:, None], dsr, 3.2)[:, 0]
    flux = np.maximum(0.0, fast - 1.18 * slow)
    mask = flux > 0.008
    if int(np.count_nonzero(mask)) < 4:
        return 0.0
    t_sec = (np.arange(len(dec), dtype=np.float64) / dsr)[mask]
    w = flux[mask]
    ang = 2.0 * math.pi * ((t_sec / beat_s) % 1.0)
    csum = float(np.sum(w * np.cos(ang)))
    ssum = float(np.sum(w * np.sin(ang)))
    if math.hypot(csum, ssum) < 0.02 * float(np.sum(w)) + 1e-6:
        return 0.0
    beat_off = ((math.atan2(ssum, csum) / (2.0 * math.pi)) - 0.05) % 1.0
    # 4-beat bar accent histogram for +1 Beat downbeat guard
    adj_beats = (t_sec / beat_s) - beat_off
    slots = np.floor(adj_beats + 0.5).astype(np.int64) % 4
    bins = np.bincount(slots, weights=w, minlength=4)
    order = np.argsort(bins)[::-1]
    bar_off = int(order[0]) if (bins[order[0]] > 0.03 and bins[order[0]] > bins[order[1]] * 1.18) else 0
    return float((bar_off + beat_off) * beat_s)


def _pump_env(n, sr, bpm, downbeat_s, depth, rate="1/4", shift_beat=False):
    """Rhythmic sidechain bus pump envelope (1/4, 1/8, or 1/2) with optional +1 beat downbeat guard."""
    if np.max(depth) <= 1e-4:
        return np.ones((n, 1))
    depth = np.clip(1.0 - (1.0 - np.clip(depth, 0.0, 1.0)) ** 1.65, 0.0, 0.98)
    mult = PUMP_RATES.get(rate, 1.0) if isinstance(rate, str) else (2.0 if rate == 1 else (0.5 if rate == 2 else 1.0))
    if shift_beat:
        beats = ((np.arange(n) / sr) - downbeat_s) * (bpm / 60.0)
        bar_beat = beats % 4.0
        ph = ((bar_beat - 1.0) * mult) % 1.0
        d = 0.5 - 0.5 * np.cos(math.pi * np.clip(ph / 0.06, 0.0, 1.0))
        u = np.clip((ph - 0.14) / 0.86, 0.0, 1.0)
        swell = 0.5 - 0.5 * np.cos(math.pi * (u ** 1.35))
        pumped = np.where(ph < 0.06, 1.0 - depth * d, np.where(ph < 0.14, 1.0 - depth, (1.0 - depth) + depth * swell))
        env = np.where(bar_beat < 1.0, 1.0, pumped)
    else:
        cyc = (sr * 60.0 / bpm) / mult
        ph = (((np.arange(n) - downbeat_s * sr) % cyc) / cyc)
        d = 0.5 - 0.5 * np.cos(math.pi * np.clip(ph / 0.06, 0.0, 1.0))
        u = np.clip((ph - 0.14) / 0.86, 0.0, 1.0)
        swell = 0.5 - 0.5 * np.cos(math.pi * (u ** 1.35))
        env = np.where(ph < 0.06, 1.0 - depth * d, np.where(ph < 0.14, 1.0 - depth, (1.0 - depth) + depth * swell))
    env = _smooth(env, sr, ms=4.5)
    return np.clip(env, 0.0, 1.0)[:, None]


def _butter2(x, sr, fc, kind):
    """2-pole Butterworth (Q 0.707) low- or high-pass via FFT."""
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
    """Low, mid and high bands of a 3-band LR4 isolator."""
    lo, rest = _lr4(x, sr, f_lo)
    mid, hi = _lr4(rest, sr, f_hi)
    lo_l, lo_h = _lr4(lo, sr, f_hi)
    return lo_l + lo_h, mid, hi


def _isolator_eq(x, sr, low=1.0, mid=1.0, high=1.0, f_lo=250.0, f_hi=2500.0):
    """3-band DJ Isolator EQ (full kill at 0.0, unity at 1.0, +6 dB at 2.0)."""
    low, mid, high = (np.maximum(np.asarray(g, dtype=np.float64), 0.0) for g in (low, mid, high))
    if all(np.abs(g - 1.0).max() < 1e-4 for g in (low, mid, high)):
        return x, x
    lo_band, mid_band, hi_band = _isolator_bands(x, sr, f_lo, f_hi)
    aligned = lo_band + mid_band + hi_band
    return lo_band * _col(low) + mid_band * _col(mid) + hi_band * _col(high), aligned


def _params(**kw):
    p = dict(
        trance=0.0,
        filter_pos=0.0,
        filter_res=0.0,
        filter_drift=0.0,
        filter_wet=1.0,
        drift_bars=16,
        reverb_mix=0.0,
        reverb_size=0.7,
        reverb_mode="hall",
        delay_mix=0.0,
        delay_mode="pingpong",
        delay_div="3/16",
        delay_fb=0.45,
        delay_drums_only=False,
        phaser_mix=0.0,
        phaser_stages=4,
        width_mod=0.0,
        pump_depth=0.0,
        pump_mix=1.0,
        pump_rate="1/4",
        pump_shift_beat=False,
        pump_drums_dry=False,
        pump_auto_beat=False,
        warmth=0.0,
        saturation=0.0,
        saturation_mode="tape",
        distortion=0.0,
        distortion_mode="tube_drive",
        washout=0.0,
        iso_low=1.0,
        iso_mid=1.0,
        iso_high=1.0,
        keep_lows=True,
        keep_lows_hz=120.0,
        mix=1.0,
        preset="clean_flat",
        sections=None,
    )
    bad = set(kw) - set(p)
    if bad:
        raise TypeError("unknown parameter: " + ", ".join(sorted(bad)))
    defaults = dict(p)
    p.update(kw)
    for k, dflt in defaults.items():
        # a setting that is not a real number (NaN from a damaged automation lane, inf from a divide) falls back to
        # its default: left in, it passed every clip() untouched and came out as NaN in every sample of the render
        if isinstance(dflt, bool) or not isinstance(dflt, (int, float)) or isinstance(p[k], (str, bool)) or p[k] is None:
            continue
        try:
            arr = np.asarray(p[k], dtype=np.float64)
        except (TypeError, ValueError):
            raise ValueError(f"{k} must be a number, got {p[k]!r}") from None
        if not np.isfinite(arr).all():
            p[k] = float(dflt) if arr.ndim == 0 else np.nan_to_num(arr, nan=float(dflt), posinf=float(dflt), neginf=float(dflt))
    if "trance" not in kw and (p["preset"] not in (None, "clean_flat") or p["sections"]):
        p["trance"] = 0.5
    if p["delay_mode"] not in DELAY_MODES:
        raise ValueError(f"unknown delay_mode {p['delay_mode']!r} (one of: {', '.join(DELAY_MODES)})")
    if p["delay_div"] not in DELAY_DIVS:
        raise ValueError(f"unknown delay_div {p['delay_div']!r} (one of: {', '.join(DELAY_DIVS)})")
    if not (isinstance(p["reverb_mode"], int) and 0 <= p["reverb_mode"] <= 2) and p["reverb_mode"] not in REVERB_MODES:
        raise ValueError(f"unknown reverb_mode {p['reverb_mode']!r}")
    if not (isinstance(p["saturation_mode"], int) and 0 <= p["saturation_mode"] <= 2) and p["saturation_mode"] not in SAT_MODES:
        raise ValueError(f"unknown saturation_mode {p['saturation_mode']!r}")
    if not (isinstance(p["distortion_mode"], int) and 0 <= p["distortion_mode"] <= 4) and p["distortion_mode"] not in DIST_MODES:
        raise ValueError(f"unknown distortion_mode {p['distortion_mode']!r}")
    return p


def _build_curves(n, sr, bpm, downbeat_s, p):
    """Build per-sample filter_pos and reverb_mix curves from preset/sections + slow drift."""
    if n <= 0:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)
    sr = max(1, int(sr))
    bpm = max(1.0, float(bpm))
    bar_s = 60.0 / bpm * 4.0
    t = np.arange(n) / sr
    tr = np.clip(p["trance"], 0.0, 1.0)
    f_curve = np.broadcast_to(np.asarray(p["filter_pos"], dtype=np.float64), (n,)).copy()
    r_curve = np.broadcast_to(np.asarray(p["reverb_mix"], dtype=np.float64), (n,)).copy()

    if p["preset"] is not None:
        if p["preset"] not in SECTION_PRESETS:
            raise ValueError(f"unknown preset {p['preset']!r} (one of: {', '.join(SECTION_PRESETS)})")
        if p["preset"] != "clean_flat":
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

    # Taper LFO drift smoothly down to 0 at extreme ends so -1.0 stays locked at deep 24 Hz sub
    drift = float(p["filter_drift"]) * tr
    if np.max(drift) > 1e-4:
        lfo_hz = 1.0 / max(float(p["drift_bars"]) * bar_s, 0.05)
        end_taper = 1.0 - np.clip((np.abs(f_curve * tr) - 0.82) / 0.18, 0.0, 1.0)
        f_curve = f_curve + 0.25 * drift * end_taper * np.sin(2.0 * math.pi * lfo_hz * t)

    f_curve = np.clip(_smooth(f_curve, sr) * tr, -1.0, 1.0)
    r_curve = np.clip(_smooth(r_curve, sr) * tr, 0.0, 1.0)
    return f_curve, r_curve


def render(x, sr, bpm, downbeat_s=0.0, **params):
    """Apply The Entrancer to a master or group stem. x: (n,) or (n, 2) float; returns same shape."""
    p = _params(**params)
    x = np.nan_to_num(np.asarray(x, dtype=np.float64), nan=0.0, posinf=1.0, neginf=-1.0)
    if x.ndim not in (1, 2):
        raise ValueError("x must be 1D mono or 2D stereo")
    mono = x.ndim == 1
    x2 = x[:, None] if mono else x
    n = len(x2)
    if n == 0:
        return x.copy()
    try:
        sr_ok = math.isfinite(float(sr))
    except (TypeError, ValueError):
        sr_ok = False
    if not sr_ok:                           # int(NaN) and int(inf) raise with nothing to say which value it was
        raise ValueError(f"the sample rate must be a number, got {sr!r}")
    sr = max(1, int(sr))
    bpm = float(bpm)
    bpm = max(1.0, bpm) if math.isfinite(bpm) else 120.0
    downbeat_s = 0.0 if not math.isfinite(float(downbeat_s)) else float(downbeat_s)
    c = lambda name, hi=None, lo=0.0, **k: _ctl(p[name], n, sr, lo, hi, **k)
    tr = c("trance", 1.0)
    mix = c("mix", 1.0)
    wash = c("washout", 1.0)
    iso = [c(k, None, ramp=True) for k in ("iso_low", "iso_mid", "iso_high")]
    iso_unity = all(np.abs(g - 1.0).max() < 1e-4 for g in iso)
    fpos = c("filter_pos", 1.0, -1.0)
    fwet = c("filter_wet", 1.0, 0.0)
    rmix = c("reverb_mix")
    dmix = c("delay_mix")
    phmix = c("phaser_mix", 1.0)
    wmod = c("width_mod")
    pdep = c("pump_depth", 1.0) * c("pump_mix", 1.0, 0.0)
    warm = c("warmth")
    sat = c("saturation", 1.0)
    dist = c("distortion", 1.0)
    if np.max(mix) <= 1e-6 or (
        np.max(tr) <= 1e-6 and iso_unity and np.max(wash) <= 1e-6
        and np.max(sat) <= 1e-6 and np.max(dist) <= 1e-6
    ):
        return x.copy()
    drift = float(p["filter_drift"]) * tr
    if (iso_unity and np.max(wash) <= 1e-6 and p["preset"] in (None, "clean_flat") and not p["sections"]
            and np.max(np.abs(fpos)) < 1e-4 and np.max(drift) <= 1e-4
            and np.max(sat) <= 1e-4 and np.max(dist) <= 1e-4
            and all(np.max(v * tr) <= 1e-4 for v in (rmix, dmix, phmix, wmod, pdep, warm))):
        return x.copy()

    # 3-Band DJ Isolator EQ (applied pre-crossover so full bass kill works even when keep_lows=True)
    x_eq, x_dry = _isolator_eq(x2, sr, *iso)

    f_curve, r_curve = _build_curves(n, sr, bpm, downbeat_s, dict(p, trance=tr, filter_pos=fpos, reverb_mix=rmix))
    if np.max(wash) > 1e-4:
        f_curve = np.clip(f_curve + 0.62 * wash, -1.0, 1.0)
        r_curve = np.clip(r_curve + 0.72 * wash, 0.0, 1.0)

    # Apply LPF half (< 0) to the entire signal BEFORE Keep-Lows split so -1.0 LP reaches deep 24 Hz sub
    # with zero bass/mid/high leak, while Keep-Lows still preserves <120 Hz sub on HPF sweeps and spatial/dirt FX!
    lp_curve = np.minimum(f_curve, 0.0)
    hp_curve = np.maximum(f_curve, 0.0)
    x_filt = _dj_bipolar_filter(x_eq, sr, lp_curve, res=p["filter_res"], filter_wet=fwet, wash_curve=wash)

    if np.max(sat) > 1e-4:
        x_filt = _analog_saturation(x_filt, sr, sat, mode=p["saturation_mode"])

    if p["keep_lows"]:
        lo = _lowpass(x_filt, sr, p["keep_lows_hz"])
        hi = x_filt - lo
    else:
        lo = np.zeros_like(x_filt)
        hi = x_filt

    proc = _dj_bipolar_filter(hi, sr, hp_curve, res=p["filter_res"], filter_wet=fwet, wash_curve=wash)
    if np.max(dist) > 1e-4:
        proc = _musical_distortion(proc, sr, dist, mode=p["distortion_mode"])
        if p["keep_lows"]:
            lo = _soft_sat_arr(lo * _col(1.0 + 0.55 * dist)) / _col(1.0 + 0.18 * dist)
    proc = _slow_phaser(proc, sr, bpm, p["drift_bars"], phmix * tr, stages=p["phaser_stages"])
    proc = _stereo_width_breathe(proc, sr, bpm, p["drift_bars"], wmod * tr)

    # Parallel space sends (reverb wash + tempo-synced delay)
    eff_downbeat_s = downbeat_s
    if bool(p.get("pump_auto_beat")) and abs(downbeat_s) <= 1e-6 and np.max(pdep * tr) > 1e-4:
        eff_downbeat_s = _detect_kick_downbeat_s(x2, sr, bpm)
    pump = _pump_env(
        n, sr, bpm, eff_downbeat_s, pdep * tr,
        rate=p["pump_rate"], shift_beat=bool(p["pump_shift_beat"]),
    )
    send_wet = np.zeros_like(proc)
    wash_hi = float(np.max(wash))
    wash_pad = _col(1.0 / (1.0 + 0.52 * wash))
    if r_curve.max() > 1e-4:
        r_size = min(1.0, p["reverb_size"] + 0.25 * wash_hi)
        send_wet += _space_reverb(proc, sr, size=r_size, mode=p["reverb_mode"]) * r_curve[:, None] * wash_pad
    d_mix = np.minimum(1.0, dmix * tr + 0.50 * wash)
    if np.max(d_mix) > 1e-4:
        d_fb = min(0.85, float(p["delay_fb"]) + 0.22 * wash_hi)
        send_wet += _tempo_delay(
            proc, sr, bpm, mode=p["delay_mode"], div=p["delay_div"],
            fb=d_fb, drums_only=bool(p["delay_drums_only"]),
        ) * _col(d_mix) * wash_pad

    dry_gain = _col(np.where(wash <= 0.45, 1.0, np.maximum(0.05, 1.0 - (wash - 0.45) * 1.75)))
    if np.max(pdep * tr) > 1e-4:
        if p["pump_drums_dry"]:
            d_gate = _drum_gate_env(lo + proc, sr)
            drum_keep = np.clip(d_gate * 1.28, 0.0, 1.0)[:, None]
            sub_keep = np.clip(0.45 + d_gate * 0.85, 0.0, 1.0)[:, None]
            band_pump = pump + drum_keep * (1.0 - pump)
            sub_pump = pump + sub_keep * (1.0 - pump)
        else:
            band_pump = pump
            sub_pump = pump
        proc = proc * dry_gain * band_pump + send_wet * pump
        lo = lo * dry_gain * sub_pump
    else:
        proc = proc * dry_gain + send_wet
        lo = lo * dry_gain

    warmth = warm * tr
    if np.max(warmth) > 1e-4:
        drive = _col(1.0 + 1.5 * warmth)
        proc = np.tanh(proc * drive) / drive

    wet_full = _soft_ceiling_arr(lo + proc)
    out = x_dry * (1.0 - _col(mix)) + wet_full * _col(mix)
    out[np.abs(out) < 1e-30] = 0.0
    return out[:, 0] if mono else out


def main():
    import soundfile as sf
    ap = argparse.ArgumentParser(prog="hypnomix entrancer", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("infile")
    ap.add_argument("--bpm", type=float, required=True)
    ap.add_argument("--downbeat", type=float, default=0.0)
    ap.add_argument("--preset", choices=sorted(SECTION_PRESETS), default="clean_flat")
    ap.add_argument("--sections-json", default=None, help="JSON file of [{name, start_bar, end_bar}, ...]")
    ap.add_argument("--trance", type=float, default=0.0)
    ap.add_argument("--filter-pos", type=float, default=0.0)
    ap.add_argument("--filter-res", type=float, default=0.0)
    ap.add_argument("--filter-drift", type=float, default=0.0)
    ap.add_argument("--filter-wet", type=float, default=1.0)
    ap.add_argument("--drift-bars", type=float, default=16.0)
    ap.add_argument("--reverb-mix", type=float, default=0.0)
    ap.add_argument("--reverb-size", type=float, default=0.7)
    ap.add_argument("--reverb-mode", choices=REVERB_MODES, default="hall")
    ap.add_argument("--delay-mix", type=float, default=0.0)
    ap.add_argument("--delay-mode", choices=DELAY_MODES, default="pingpong")
    ap.add_argument("--delay-div", choices=sorted(DELAY_DIVS), default="3/16")
    ap.add_argument("--delay-fb", type=float, default=0.45)
    ap.add_argument("--delay-drums-only", action="store_true")
    ap.add_argument("--phaser-mix", type=float, default=0.0)
    ap.add_argument("--phaser-stages", type=int, default=4)
    ap.add_argument("--width-mod", type=float, default=0.0)
    ap.add_argument("--pump-depth", type=float, default=0.0)
    ap.add_argument("--pump-mix", type=float, default=1.0)
    ap.add_argument("--pump-rate", choices=sorted(PUMP_RATES), default="1/4")
    ap.add_argument("--pump-shift-beat", action="store_true")
    ap.add_argument("--pump-drums-dry", action="store_true")
    ap.add_argument("--warmth", type=float, default=0.0)
    ap.add_argument("--saturation", type=float, default=0.0)
    ap.add_argument("--saturation-mode", choices=SAT_MODES, default="tape")
    ap.add_argument("--distortion", type=float, default=0.0)
    ap.add_argument("--distortion-mode", choices=DIST_MODES, default="tube_drive")
    ap.add_argument("--washout", type=float, default=0.0, help="0..1 one-knob Fade-to-Grey washout")
    ap.add_argument("--iso-low", type=float, default=1.0, help="0=kill, 1=unity, 2=+6dB")
    ap.add_argument("--iso-mid", type=float, default=1.0)
    ap.add_argument("--iso-high", type=float, default=1.0)
    ap.add_argument("--no-keep-lows", action="store_true")
    ap.add_argument("--keep-lows-hz", type=float, default=120.0)
    ap.add_argument("--mix", type=float, default=1.0)
    ap.add_argument("--out")
    a = ap.parse_args(sys.argv[1:])
    if not (math.isfinite(a.bpm) and a.bpm > 0):
        ap.error("--bpm must be a number above 0")
    if not math.isfinite(a.downbeat):
        ap.error("--downbeat must be a number of seconds")
    sections = None
    if a.sections_json:
        try:
            sections = json.loads(Path(a.sections_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            ap.error(f"--sections-json: {a.sections_json} could not be read as JSON ({e})")
        if not isinstance(sections, list) or not all(isinstance(s, dict) for s in sections):
            ap.error("--sections-json: the file must hold a list like [{\"name\": ..., \"start_bar\": ..., \"end_bar\": ...}]")
    from hypnomix.session.turnaround_fx import _same_file, _write_audio
    out = a.out or str(Path(a.infile).with_name(Path(a.infile).stem + " (entrancer).wav"))
    if _same_file(out, a.infile):
        ap.error("--out is the input file: give another name (the original is never written over)")
    x, sr = sf.read(a.infile, dtype="float64", always_2d=False)
    y = render(
        x, sr, a.bpm, a.downbeat,
        trance=a.trance, filter_pos=a.filter_pos, filter_res=a.filter_res,
        filter_drift=a.filter_drift, filter_wet=a.filter_wet, drift_bars=a.drift_bars,
        reverb_mix=a.reverb_mix, reverb_size=a.reverb_size, reverb_mode=a.reverb_mode,
        delay_mix=a.delay_mix, delay_mode=a.delay_mode, delay_div=a.delay_div,
        delay_fb=a.delay_fb, delay_drums_only=a.delay_drums_only,
        phaser_mix=a.phaser_mix, phaser_stages=a.phaser_stages, width_mod=a.width_mod,
        pump_depth=a.pump_depth, pump_mix=a.pump_mix, pump_rate=a.pump_rate,
        pump_shift_beat=a.pump_shift_beat, pump_drums_dry=a.pump_drums_dry,
        warmth=a.warmth, saturation=a.saturation, saturation_mode=a.saturation_mode,
        distortion=a.distortion, distortion_mode=a.distortion_mode,
        washout=a.washout, iso_low=a.iso_low, iso_mid=a.iso_mid, iso_high=a.iso_high,
        keep_lows=not a.no_keep_lows, keep_lows_hz=a.keep_lows_hz,
        mix=a.mix, preset=a.preset, sections=sections,
    )
    _write_audio(out, y, sr, "PCM_24" if sf.info(a.infile).subtype != "FLOAT" else "FLOAT")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
