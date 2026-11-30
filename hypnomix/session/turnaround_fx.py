#!/usr/bin/env python3
"""Fills engine preview: periodic turnarounds, glitches and fills on a loop, offline.

The reference for the HypnoMix Turnaround device (gen~ does the same live). One fill is planned for the
last few steps of every cycle (4 / 8 / 16 bars), from a seeded random pattern: repeats, rolls, reverse,
tape stop, half time, drop-outs, filter sweeps, gates, bit crush, echo, rearranged steps, and (off until
you give them a weight) tape echo, ping-pong, dub throw, spiral delay, backspin, scratch and jet flanger. Everything
ends exactly at the next downbeat, which is never touched. Constant tempo only.

Usage:
  hypnomix turnaround fx IN.wav --bpm 120 [--preset NAME] [--list-presets] [--downbeat 0.0]
                         [--cycle 4] [--where 8] [--level 1] [--seed 1] [--chance 0.75]
                         [--evolve 1] [--no-grow] [--beats-per-bar 4]
                         [--weights repeat=3,roll=2,crush=0 ...] [--no-keep-lows] [--mix 1]
                         [--humanise-ms 1.5] [--out OUT.wav] [--json PATTERNS.json]

Spec: docs/turnaround-design.md, section 1 (the RNG and the order of rnd() calls are part of it).
"""
import argparse, json, math, sys
from pathlib import Path

import numpy as np

# ---------------------------------------------------------------- constants (spec: Effects table)
EFFECTS = {1: "repeat", 2: "roll", 3: "reverse", 4: "tapestop", 5: "halftime", 6: "drop",
           7: "filter", 8: "gate", 9: "crush", 10: "echo", 11: "rearrange",
           12: "tape", 13: "pingpong", 14: "dub", 15: "spiral", 16: "backspin", 17: "scratch", 18: "jet",
           19: "pitch_stutter", 20: "gran_freeze", 21: "comb_buzz", 22: "reverb_wash",
           23: "reverse_delay", 24: "riser_noise"}
IDS = {v: k for k, v in EFFECTS.items()}
DEFAULT_WEIGHTS = {1: 3, 2: 2, 3: 2, 4: 1, 5: 1, 6: 2, 7: 2, 8: 1, 9: 0, 10: 1, 11: 2,
                   12: 0, 13: 0, 14: 0, 15: 0, 16: 0, 17: 0, 18: 0,
                   19: 0, 20: 0, 21: 0, 22: 0, 23: 0, 24: 0}   # newer effects start off: old seeds keep their fills
BANKS = {
    "glitch": (1, 2, 3, 8, 9, 11, 19, 20, 21),
    "delay": (10, 12, 13, 14, 15, 22, 23),
    "dj": (4, 5, 16, 17, 18),
    "transition": (6, 7, 24),
}
DELAYS = (10, 12, 13, 14, 15, 22, 23)    # effects whose tail rings on after the window
LENGTHS = (1, 2, 4, 8)          # spec: pattern step 3, candidate segment lengths (steps)
LENGTH_W = (1, 3, 3, 1)
FADE_MS = 3.0                   # spec: click safety, segment fade in/out
RESTART_MS = 2.0                # spec: click safety, repeat restart fade
MAXW = 32                       # spec: grow cap (steps)
MAXLEVEL = 3


def _preset_weights(**active):
    w = {name: 0 for name in IDS}
    for name, val in active.items():
        if name not in IDS:
            raise ValueError(f"unknown effect in preset: {name!r}")
        w[name] = val
    return w


PRESETS = {
    "subtle_groove": dict(
        description="Light, tasteful phrase-end movement with gentle repeats, filters, and echoes",
        cycle=8, where=4, grow=True, chance=0.55, level=1, evolve=2, mix=0.75,
        weights=_preset_weights(repeat=3, filter=3, echo=2, drop=1, reverse=1),
    ),
    "club_build": dict(
        description="Classic 4-bar club turnaround with snare rolls, filter sweeps, drops, and risers",
        cycle=4, where=8, grow=True, chance=0.80, level=2, evolve=1, mix=1.0,
        weights=_preset_weights(roll=4, repeat=3, filter=3, drop=2, echo=2, riser_noise=2, reverse=1),
    ),
    "dub_throw": dict(
        description="Spacious dub and tape echo throws ringing across the downbeat",
        cycle=8, where=8, grow=False, chance=0.70, level=1, evolve=1, mix=0.90,
        weights=_preset_weights(echo=4, dub=4, tape=3, pingpong=2, filter=2, drop=1, reverb_wash=2),
    ),
    "glitch_hop": dict(
        description="Choppy, syncopated stutters, reverses, gates, bit-crush, and rearranged steps",
        cycle=4, where=8, grow=True, chance=0.85, level=2, evolve=1, mix=1.0,
        weights=_preset_weights(repeat=3, reverse=3, gate=3, crush=2, rearrange=3, pitch_stutter=2, gran_freeze=2),
    ),
    "trance_lift": dict(
        description="Long 8-bar euphoric lifts with rolls, filter sweeps, gates, and diffuse washes",
        cycle=8, where=16, grow=True, chance=0.80, level=2, evolve=2, mix=0.95,
        weights=_preset_weights(roll=3, filter=4, gate=3, echo=2, reverb_wash=3, riser_noise=3, reverse_delay=2),
    ),
    "vinyl_dj": dict(
        description="Classic turntable moves: tape stops, half-time, backspins, scratches, and jet flanger",
        cycle=4, where=8, grow=True, chance=0.75, level=2, evolve=1, mix=1.0,
        weights=_preset_weights(tapestop=4, halftime=3, backspin=3, scratch=3, jet=2, drop=2, filter=2, reverse=1),
    ),
    "wild_break": dict(
        description="High-energy, dense multi-effect chaos across the final bar of every 4-bar phrase",
        cycle=4, where=16, grow=True, chance=0.95, level=3, evolve=1, mix=1.0,
        weights=_preset_weights(repeat=3, roll=3, reverse=2, tapestop=2, halftime=2, drop=2,
                                filter=2, gate=2, crush=2, echo=2, rearrange=3, spiral=2, comb_buzz=2),
    ),
}

_M = 2147483647
_A = 16807


class ParkMiller:
    """spec: Random numbers. s = s * 16807 mod 2147483647 (exact in doubles); rnd() = s / 2147483647."""
    def __init__(self, s):
        self.s = int(s)

    def rnd(self):
        self.s = (self.s * _A) % _M
        return self.s / _M


def seed_state(seed, fill_index, evolve):
    """spec: s0 = 1 + ((seed*7919 + epoch*104729) mod 2147483646); epoch = fill_index // evolve (0: never)."""
    epoch = fill_index // evolve if evolve >= 1 else 0
    return 1 + ((int(seed) * 7919 + epoch * 104729) % 2147483646)


def _eff_id(k):
    return IDS[k] if isinstance(k, str) else int(k)


def _weights(weights, bank_weights=None, locked_effect=None, excluded_effects=None):
    w = dict(DEFAULT_WEIGHTS)
    if weights:
        for k, v in (weights.items() if hasattr(weights, "items") else enumerate(weights, 1)):
            w[_eff_id(k)] = float(v)
    if bank_weights:
        for bname, mult in bank_weights.items():
            if bname not in BANKS:
                raise ValueError(f"unknown bank {bname!r} (one of: {', '.join(BANKS)})")
            for eid in BANKS[bname]:
                w[eid] *= float(mult)
    if excluded_effects:
        for k in excluded_effects:
            w[_eff_id(k)] = 0.0
    if locked_effect is not None:
        lid = _eff_id(locked_effect)
        w = {e: (1.0 if e == lid else 0.0) for e in w}
    return w


# ---------------------------------------------------------------- pattern generator (spec: section 1)
def pattern(seed, fill_index, W, level=1, weights=None, chance=0.75, evolve=1,
            bank_weights=None, locked_effect=None, excluded_effects=None):
    """Segments of one fill, sorted by start (steps 0..W-1 relative to the window start).
    Returns a list of {start, length, effect, name, p}. The order of rnd() calls is part of the spec."""
    w = _weights(weights, bank_weights=bank_weights, locked_effect=locked_effect, excluded_effects=excluded_effects)
    on = [e for e in sorted(w) if w[e] > 0]
    r = ParkMiller(seed_state(seed, fill_index, evolve))
    for _ in range(3):
        r.rnd()                                            # warm up
    if not (r.rnd() < chance):                             # 1. active?
        return []
    k = 1 + int(math.floor(r.rnd() * level))               # 2. number of effect segments
    if not on:                                             # spec: (nothing enabled -> no fill)
        return []
    segs, pos, prev = [], W, None
    tot = float(sum(LENGTH_W))
    for _j in range(k):                                    # 3. build backwards from the window end
        if pos <= 0:
            break
        x = r.rnd()                                        # length
        c, length = 0.0, LENGTHS[-1]
        for cand, cw in zip(LENGTHS, LENGTH_W):
            c += cw / tot
            if x < c:
                length = cand
                break
        if _j == 0 and W >= 8:
            length = max(length, 2)
        length = min(length, pos)
        cands = [e for e in on if e != prev] or on         # effect, excluding the previous segment's
        t = r.rnd() * sum(w[e] for e in cands)
        c, eff = 0.0, cands[-1]
        for e in cands:
            c += w[e]
            if t < c:
                eff = e
                break
        p = r.rnd()                                        # param
        segs.append({"start": pos - length, "length": length, "effect": eff, "name": EFFECTS[eff], "p": p})
        pos -= length
        if r.rnd() < 0.5 - 0.15 * level:                   # gap
            pos -= 2 if r.rnd() < 0.5 else 4
            pos = max(pos, 0)
        prev = eff
    segs.sort(key=lambda s: s["start"])
    return segs


def fill_windows(n_bars, cycle=4, where=8, grow=True, beats_per_bar=4):
    """[(fill_index, first_step, W, level_bump)] in song steps, for every cycle that completes within n_bars.
    spec: grow: at every 2C bars the window doubles and level +1; at every 4C it doubles again (cap 32, level cap 3)."""
    bar_steps = 4 * beats_per_bar
    out = []
    for k in range(int(n_bars) // cycle):
        end_bar = (k + 1) * cycle
        W, bump = where, 0
        if grow:
            if end_bar % (4 * cycle) == 0:
                W, bump = where * 4, 2
            elif end_bar % (2 * cycle) == 0:
                W, bump = where * 2, 1
        W = min(W, MAXW)
        out.append((k, end_bar * bar_steps - W, W, bump))
    return out


# ---------------------------------------------------------------- DSP helpers
def _read(src, pos):
    """src[(n, ch)] at float positions pos (linear interpolation, clamped to the file)."""
    n = len(src)
    pos = np.clip(pos, 0, n - 1)
    i = np.floor(pos).astype(np.int64)
    f = (pos - i)[:, None]
    j = np.minimum(i + 1, n - 1)
    return src[i] * (1 - f) + src[j] * f


def _lowpass(x, sr, fc=150.0):
    """spec: keep_lows: 2-pole Butterworth low-pass at fc Hz (default 150 Hz). Run as a (truncated, 16384-tap) impulse
    response through an FFT, so a whole file is fast; the gen~ port runs the biquad itself (difference ~1e-9)."""
    fc = min(max(float(fc), 20.0), 0.45 * sr)
    w0 = 2 * math.pi * fc / sr
    al = math.sin(w0) / (2 * (1 / math.sqrt(2)))
    b0 = (1 - math.cos(w0)) / 2; b1 = 1 - math.cos(w0); b2 = b0
    a0 = 1 + al; a1 = -2 * math.cos(w0); a2 = 1 - al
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
    for c in range(x.shape[1]):
        out[:, c] = np.fft.irfft(np.fft.rfft(x[:, c], nfft) * H, nfft)[:n]
    return out


def _lowpass_150(x, sr):
    return _lowpass(x, sr, 150.0)


def _svf(x, sr, f0, f1, mode):
    """spec row 7 (filter): 2-pole (TPT) SVF, Q 0.9, cutoff sweeping exponentially f0 -> f1 over the segment."""
    L = len(x)
    t = np.arange(L) / max(L, 1)
    fc = np.minimum(f0 * (f1 / f0) ** t, 0.45 * sr)
    g = np.tan(math.pi * fc / sr)
    k = 1.0 / 0.9
    a1 = (1.0 / (1.0 + g * (g + k))).tolist()
    gl = g.tolist()
    out = np.empty_like(x)
    for c in range(x.shape[1]):
        ic1 = ic2 = 0.0
        xs = x[:, c].tolist()
        ys = [0.0] * L
        for i in range(L):
            a = a1[i]; gg = gl[i]
            v3 = xs[i] - ic2
            v1 = a * ic1 + gg * a * v3
            v2 = ic2 + gg * a * ic1 + gg * gg * a * v3
            ic1 = 2 * v1 - ic1
            ic2 = 2 * v2 - ic2
            ys[i] = v2 if mode == "lp" else xs[i] - k * v1 - v2
        out[:, c] = ys
    return out


def _fade_env(L, sr):
    """spec: click safety: 3 ms in from dry, 3 ms out to dry (inside the segment). Shape (L, 1)."""
    f = min(int(round(FADE_MS * 1e-3 * sr)), L // 2)
    e = np.ones(L)
    if f > 0:
        e[:f] = np.arange(f) / f
        e[L - f:] = (f - 1 - np.arange(f)) / f
    return e[:, None]


class _Ctx:
    def __init__(self, sr, bpm, bpb, p):
        self.sr = sr
        self.step = sr * 60.0 / bpm / 4.0          # samples per step (16th in 4/4)
        self.bar = int(round(self.step * 4 * bpb))
        self.p = p


# ---------------------------------------------------------------- effects: each returns wet (L, ch)
def _thirds(p):
    return min(2, int(p * 3))


def _repeat(hi, a, L, p, cx, rng2, roll):
    """spec rows 1 and 2 (repeat, roll). Blocks start at the segment start; every restart replays the input
    from the segment start. Restart jumps are shifted by humanise (second RNG stream), 2 ms fades at each jump."""
    sr, st = cx.sr, cx.step
    hum = cx.p["humanise_ms"]
    if roll:
        def size(b):                                        # 1/8 -> 1/16 at 1/2, -> 1/32 at 3/4 of the segment
            return max(1, int(round(st * (2 if b < L / 2 else 1 if b < L * 0.75 else 0.5))))
    else:
        s0 = max(1, int(round(st * (2, 1, 0.5)[_thirds(p)])))   # 1/8, 1/16, 1/32 note by p (thirds)
        size = lambda b: s0
    bounds, b = [0], 0
    while True:
        nb = b + size(b)
        if nb >= L:
            break
        if hum > 0:
            nb += int(round((rng2.rnd() * 2 - 1) * hum * 1e-3 * sr))
            nb = min(max(nb, b + 1), L - 1)
        bounds.append(nb)
        b = nb
    bounds.append(L)
    wet = np.zeros((L, hi.shape[1]))
    r = max(1, int(round(RESTART_MS * 1e-3 * sr)))
    for k in range(len(bounds) - 1):
        b0, b1 = bounds[k], bounds[k + 1]
        m = b1 - b0
        blk = hi[a:a + m].copy()
        if len(blk) < m:
            blk = np.vstack([blk, np.zeros((m - len(blk), hi.shape[1]))])
        env = np.ones(m)
        rr = min(r, m // 2)
        if rr > 0:
            if k > 0:
                env[:rr] = np.arange(rr) / rr
            if k < len(bounds) - 2:
                env[m - rr:] *= (rr - 1 - np.arange(rr)) / rr
        g = 1.0 if roll else 0.92 ** k
        wet[b0:b1] = blk * (env * g)[:, None]
    if roll:
        wet *= (0.8 + 0.2 * np.arange(L) / L)[:, None]      # gain rises 0.8 -> 1.0
    return wet


def _echo(hi, a, L, cx):
    """spec row 10: dry stays; the segment (faded 3 ms) feeds a 3/16 delay, feedback 0.45, LP 4 kHz on the wet.
    Returns (wet, length); the tail rings on past the window until it is below -60 dB or the file ends."""
    n, sr = len(hi), cx.sr
    d = max(1, int(round(3 * cx.step)))
    fb = 0.45
    tail = int(math.ceil(math.log(1e-3) / math.log(fb))) * d
    M = min(L + tail, n - a)
    u = np.zeros((M, hi.shape[1]))
    u[:L] = hi[a:a + L] * _fade_env(L, sr)
    y = np.zeros_like(u)
    for b in range(d, M, d):                                # y[n] = u[n-d] + fb*y[n-d], one block of d at a time
        m = min(d, M - b)
        y[b:b + m] = u[b - d:b - d + m] + fb * y[b - d:b - d + m]
    al = 1.0 - math.exp(-2 * math.pi * 4000.0 / sr)
    h = al * (1 - al) ** np.arange(64)
    for c in range(y.shape[1]):
        y[:, c] = np.convolve(y[:, c], h)[:M]
    return y, M


def _delay_loop(ein, L, kind, p, st, sr, pp):
    """spec rows 12-15: one sample at a time, the same recursion as the gen~ delay line.
    ein (M, ch): the segment's input (faded), zeros after it. Returns the wet tail (M, ch)."""
    M, ch = ein.shape
    u = np.zeros((M, ch))
    out = np.zeros((M, ch))
    lp = np.zeros(ch)
    hl = np.zeros(ch)
    fbs = np.zeros(ch)
    for n in range(M):
        x = n / L if n < L else (L - 1) / L
        insg = n < L
        if kind == 12:                                     # tape: 3/16 (1/4), wow, warm, saturating
            edt = (3.0 if p < 0.5 else 4.0) * st * (1 + 0.004 * math.sin(2 * math.pi * 0.7 * n / sr))
            efb, elc, ehc, sat = 0.6, 3000.0, 0.0, True
        elif kind == 13:                                   # ping-pong: 1/8 (3/16), left / right
            edt = (2.0 if p < 0.5 else 3.0) * st
            efb, elc, ehc, sat = 0.55, 5000.0, 0.0, False
        elif kind == 14:                                   # dub throw: 3/16 (3/8), feedback builds, band-passed
            edt = (3.0 if p < 0.5 else 6.0) * st
            efb = 0.5 + 0.4 * x if insg else 0.7
            elc, ehc, sat = 2500.0, 300.0, True
        else:                                              # spiral: delay time sweeps (pitch dives / rises)
            d0, d1 = (0.5 * st, 3.0 * st) if p < 0.5 else (3.0 * st, 0.5 * st)
            edt = d0 * (d1 / d0) ** x
            efb, elc, ehc, sat = 0.7, 6000.0, 0.0, True
        edl = min(max(edt, 1.0), M)
        lpa = 1 - math.exp(-2 * math.pi * elc / sr)
        hpa = 1 - math.exp(-2 * math.pi * max(ehc, 1.0) / sr)
        rp = n - edl
        i0 = int(math.floor(rp)); f = rp - i0
        for c in range(ch):
            v0 = u[i0, c] if i0 >= 0 else 0.0
            v1 = u[i0 + 1, c] if i0 + 1 >= 0 and i0 + 1 < n else 0.0
            r = v0 * (1 - f) + v1 * f
            lp[c] += (r - lp[c]) * lpa
            hl[c] += (lp[c] - hl[c]) * hpa
            eo = lp[c] - hl[c] if ehc > 0 else lp[c]
            out[n, c] = eo
            fb = efb * eo
            fbs[c] = math.tanh(fb) if sat else fb
        if pp:
            u[n, 0] = 0.5 * (ein[n, 0] + ein[n, 1]) + fbs[1]
            u[n, 1] = fbs[0]
        else:
            for c in range(ch):
                u[n, c] = ein[n, c] + fbs[c]
    return out


try:                                                       # fast when numba is there; same maths either way
    import numba as _nb
    _delay_loop = _nb.njit(cache=True)(_delay_loop)
except Exception:                                          # pragma: no cover
    pass


def _delay(hi, a, L, p, kind, cx):
    """Rows 12-15. Returns (wet, M): dry stays, the delay's tail rings on past the window (at most 6 s)."""
    n, sr, st = len(hi), cx.sr, cx.step
    fbt = {12: 0.6, 13: 0.55, 14: 0.7, 15: 0.7}[kind]
    dmax = {12: 4.0, 13: 3.0, 14: 6.0, 15: 3.0}[kind] * st
    tail = int(math.ceil(math.log(1e-3) / math.log(fbt) * dmax))
    M = min(L + min(tail, int(6 * sr)), n - a)
    ein = np.zeros((M, hi.shape[1]))
    ein[:L] = hi[a:a + L] * _fade_env(L, sr)
    y = _delay_loop(ein, L, kind, float(p), float(st), float(sr), hi.shape[1] == 2 and kind == 13)
    f = min(int(0.05 * sr), M - L)                         # never cut a tail off: fade its last 50 ms
    if f > 0:
        y[M - f:] *= np.linspace(1, 0, f)[:, None]
    return y, M


def _reverb_wash(seg, M, p, sr):
    """spec row 22 (reverb_wash): 4-comb + 2-allpass Schroeder diffuse wash that swells and rings past the window."""
    L, ch = seg.shape
    u = np.zeros((M, ch))
    u[:L] = seg * _fade_env(L, sr) * (0.25 + 0.75 * (np.arange(L) / max(L, 1))[:, None])
    # Prime-ish comb delays (~29, 37, 43, 53 ms) scaled slightly by p
    scale = 0.85 + 0.3 * p
    comb_d = [max(16, int(round(ms * 1e-3 * sr * scale))) for ms in (29.7, 37.1, 43.3, 53.9)]
    fb = 0.78 if p < 0.5 else 0.84
    acc = np.zeros((M, ch))
    for d in comb_d:
        y = np.zeros((M, ch))
        for b in range(d, M, d):
            m = min(d, M - b)
            y[b:b + m] = u[b - d:b - d + m] + fb * y[b - d:b - d + m]
        acc += y
    acc *= 0.28
    # Light 1-pole LP damping at 5 kHz + HP at 200 Hz
    al_lp = 1.0 - math.exp(-2 * math.pi * 5000.0 / sr)
    h_lp = al_lp * (1 - al_lp) ** np.arange(48)
    for c in range(ch):
        acc[:, c] = np.convolve(acc[:, c], h_lp)[:M]
    f = min(int(0.05 * sr), M - L)
    if f > 0:
        acc[M - f:] *= np.linspace(1, 0, f)[:, None]
    return acc


def _reverse_delay(seg, M, p, st, sr):
    """spec row 23 (reverse_delay): 1/8 (or 3/16) reversed blocks feeding a 0.5 feedback delay tail."""
    L, ch = seg.shape
    d = max(16, int(round((2.0 if p < 0.5 else 3.0) * st)))
    u = np.zeros((M, ch))
    # Reverse each block of size d inside the segment with 3ms edge fades
    rev = np.zeros_like(seg)
    rf = min(int(round(FADE_MS * 1e-3 * sr)), d // 4)
    for b in range(0, L, d):
        blk = seg[b:min(b + d, L)][::-1].copy()
        m = len(blk)
        rr = min(rf, m // 2)
        if rr > 0:
            blk[:rr] *= (np.arange(rr) / rr)[:, None]
            blk[m - rr:] *= ((rr - 1 - np.arange(rr)) / rr)[:, None]
        rev[b:b + m] = blk
    u[:L] = rev * _fade_env(L, sr)
    fb = 0.5
    y = np.zeros((M, ch))
    for b in range(d, M, d):
        m = min(d, M - b)
        y[b:b + m] = u[b - d:b - d + m] + fb * y[b - d:b - d + m]
    f = min(int(0.05 * sr), M - L)
    if f > 0:
        y[M - f:] *= np.linspace(1, 0, f)[:, None]
    # Keep reverse_delay wet level controlled so adding it to a hot dry stem does not clip (+6.6 dBFS bug)
    seg_pk = float(np.abs(seg).max())
    y_pk = float(np.abs(y).max())
    if seg_pk > 1e-6 and y_pk > 0.45 * seg_pk:
        y *= (0.45 * seg_pk) / y_pk
    return y


def _render_delay_seg(seg, max_M, kind, p, cx):
    """Render any DELAYS effect (10, 12-15, 22, 23) from an arbitrary (L, ch) segment buffer."""
    L, ch = seg.shape
    sr, st = cx.sr, cx.step
    if kind == 10:
        d = max(1, int(round(3 * st)))
        fb = 0.45
        tail = int(math.ceil(math.log(1e-3) / math.log(fb))) * d
        M = min(L + tail, max_M)
        u = np.zeros((M, ch))
        u[:L] = seg * _fade_env(L, sr)
        y = np.zeros_like(u)
        for b in range(d, M, d):
            m = min(d, M - b)
            y[b:b + m] = u[b - d:b - d + m] + fb * y[b - d:b - d + m]
        al = 1.0 - math.exp(-2 * math.pi * 4000.0 / sr)
        h = al * (1 - al) ** np.arange(64)
        for c in range(ch):
            y[:, c] = np.convolve(y[:, c], h)[:M]
        return y, M
    if kind == 22:
        M = min(L + int(4.0 * sr), max_M)
        return _reverb_wash(seg, M, p, sr), M
    if kind == 23:
        d = max(16, int(round((2.0 if p < 0.5 else 3.0) * st)))
        tail = int(math.ceil(math.log(1e-3) / math.log(0.5))) * d
        M = min(L + min(tail, int(5.0 * sr)), max_M)
        return _reverse_delay(seg, M, p, st, sr), M
    # kinds 12..15
    fbt = {12: 0.6, 13: 0.55, 14: 0.7, 15: 0.7}[kind]
    dmax = {12: 4.0, 13: 3.0, 14: 6.0, 15: 3.0}[kind] * st
    tail = int(math.ceil(math.log(1e-3) / math.log(fbt) * dmax))
    M = min(L + min(tail, int(6 * sr)), max_M)
    ein = np.zeros((M, ch))
    ein[:L] = seg * _fade_env(L, sr)
    y = _delay_loop(ein, L, kind, float(p), float(st), float(sr), ch == 2 and kind == 13)
    f = min(int(0.05 * sr), M - L)
    if f > 0:
        y[M - f:] *= np.linspace(1, 0, f)[:, None]
    # Keep reverse_delay wet level controlled so adding it to a hot dry stem does not clip (+6.6 dBFS bug)
    seg_pk = float(np.abs(seg).max())
    y_pk = float(np.abs(y).max())
    if seg_pk > 1e-6 and y_pk > 0.45 * seg_pk:
        y *= (0.45 * seg_pk) / y_pk
    return y, M


def _pitch_stutter(hi, a, L, p, cx):
    """spec row 19 (pitch_stutter): 1/16 (or 1/8) slices stepping +2 or -2 semitones per slice."""
    sr, st = cx.sr, cx.step
    s0 = max(16, int(round(st * (1.0 if p < 0.5 else 2.0))))
    semi = 2.0 if p < 0.5 else -2.0
    wet = np.zeros((L, hi.shape[1]))
    r = max(1, int(round(RESTART_MS * 1e-3 * sr)))
    k = 0
    b = 0
    while b < L:
        m = min(s0, L - b)
        rate = 2.0 ** ((semi * k) / 12.0)
        pos = a + rate * np.arange(m)
        blk = _read(hi, pos)
        env = np.ones(m)
        rr = min(r, m // 2)
        if rr > 0:
            if k > 0:
                env[:rr] = np.arange(rr) / rr
            if b + m < L:
                env[m - rr:] *= (rr - 1 - np.arange(rr)) / rr
        wet[b:b + m] = blk * env[:, None]
        b += m
        k += 1
    return wet


def _gran_freeze(hi, a, L, p, cx):
    """spec row 20 (gran_freeze): Hann-windowed 50% overlap-add freeze of the grain at segment start."""
    sr = cx.sr
    g_len = max(64, int(round((0.035 if p < 0.5 else 0.070) * sr)))
    g_len = min(g_len, max(64, L))
    hop = max(32, g_len // 2)
    grain = hi[a:min(a + g_len, len(hi))].copy()
    if len(grain) < g_len:
        grain = np.vstack([grain, np.zeros((g_len - len(grain), hi.shape[1]))])
    win = (0.5 - 0.5 * np.cos(2 * math.pi * np.arange(g_len) / g_len))[:, None]
    g_win = grain * win
    wet = np.zeros((L, hi.shape[1]))
    pos = 0
    while pos < L:
        m = min(g_len, L - pos)
        wet[pos:pos + m] += g_win[:m]
        pos += hop
    return wet


def _comb_buzz(hi, a, L, p, cx):
    """spec row 21 (comb_buzz): sweeping resonant comb filter (80 <-> 400 Hz), feedback 0.78."""
    sr = cx.sr
    seg = hi[a:a + L]
    ch = seg.shape[1]
    f0, f1 = (80.0, 400.0) if p < 0.5 else (400.0, 80.0)
    t = np.arange(L) / max(L, 1)
    d_arr = sr / (f0 * (f1 / f0) ** t)
    buf = np.zeros((L, ch))
    fb = 0.78
    for n in range(L):
        rp = n - d_arr[n]
        i0 = int(math.floor(rp))
        frac = rp - i0
        for c in range(ch):
            v0 = buf[i0, c] if i0 >= 0 else 0.0
            v1 = buf[i0 + 1, c] if 0 <= i0 + 1 < n else 0.0
            delayed = v0 * (1.0 - frac) + v1 * frac
            buf[n, c] = math.tanh(seg[n, c] + fb * delayed)
    return 0.35 * seg + 0.65 * buf


def _riser_noise(hi, a, L, p, cx, rng2):
    """spec row 24 (riser_noise): deterministic noise swept through bandpass SVF, swelling to the downbeat."""
    sr = cx.sr
    seg = hi[a:a + L]
    # Deterministic white noise from rng2 (fast LCG vector)
    s = int(rng2.s)
    # Use numpy's default_rng seeded from s for speed while staying 100% deterministic
    noise = np.random.RandomState(s % (2 ** 31 - 1)).uniform(-1.0, 1.0, size=(L, seg.shape[1]))
    rng2.rnd()
    f0, f1 = (300.0, 9000.0) if p < 0.5 else (600.0, 12000.0)
    swept = _svf(_svf(noise, sr, f0, f1, "hp"), sr, min(f0 * 2.5, 0.4 * sr), min(f1 * 1.2, 0.45 * sr), "lp")
    env = ((np.arange(L) / max(L, 1)) ** 2)[:, None]
    return seg + 0.35 * env * swept


def _effect(eff, hi, a, L, p, cx, rng2):
    sr, st, bar = cx.sr, cx.step, cx.bar
    n = len(hi)
    t = np.arange(L)
    if eff == 1:
        return _repeat(hi, a, L, p, cx, rng2, False)                        # 1 repeat
    if eff == 2:
        return _repeat(hi, a, L, p, cx, rng2, True)                         # 2 roll
    if eff == 3:                                                            # 3 reverse: a - bar + (L - t)
        return hi[np.clip(a - bar + (L - t), 0, n - 1)]
    if eff == 4:                                                            # 4 tapestop: rate (1 - t/L)**1.5
        rate = (1 - t / L) ** 1.5
        pos = a + np.cumsum(rate) - rate
        return _read(hi, pos)
    if eff == 5:                                                            # 5 halftime: rate 0.5
        return _read(hi, a + 0.5 * t)
    if eff == 6:                                                            # 6 drop: gain 0 (p < .5: last half)
        wet = hi[a:a + L].copy()
        h = L // 2 if p < 0.5 else 0
        wet[h:] = 0.0
        f = min(int(round(FADE_MS * 1e-3 * sr)), h)         # spec: (click safety) the mid-segment drop ramps over 3 ms
        if f > 0:
            wet[h - f:h] *= (1 - (np.arange(f) + 1) / f)[:, None]
        return wet
    if eff == 7:                                                            # 7 filter
        seg = hi[a:a + L]
        return _svf(seg, sr, 18000.0, 400.0, "lp") if p < 0.5 else _svf(seg, sr, 30.0, 1500.0, "hp")
    if eff == 8:                                                            # 8 gate: on first half of each 1/16 (1/32)
        per = st if p < 0.5 else st / 2
        g = ((t % per) < per / 2).astype(float)
        w = max(1, int(round(0.002 * sr)))
        g = np.convolve(g, np.ones(w) / w, "same")                          # 2 ms ramps
        return hi[a:a + L] * g[:, None]
    if eff == 9:                                                            # 9 crush: hold 8th (16th) sample, 8 bit, 50 % wet
        hold = 8 if p < 0.5 else 16
        seg = hi[a:a + L]
        held = seg[(t // hold) * hold]
        return 0.5 * seg + 0.5 * np.round(held * 127.0) / 127.0
    if eff == 11:                                                           # 11 rearrange: a - bar + off*step + t
        off = (-4, -8, 4)[_thirds(p)]
        return hi[np.clip(a - bar + int(round(off * st)) + t, 0, n - 1)]
    if eff == 16:                                                           # 16 backspin: spun back, fading out
        x = t / L
        amt = L * (1.0 if p < 0.5 else 2.0)
        return _read(hi, a - amt * (1 - (1 - x) ** 3)) * (1 - x * x)[:, None]
    if eff == 17:                                                           # 17 scratch: back and forth on the start
        P = 2 * st if p < 0.5 else st
        return _read(hi, a - 0.7 * P * (1 - np.cos(2 * math.pi * t / P)) / 2)
    if eff == 18:                                                           # 18 jet: flanger, 0.5 -> 8 ms (or back)
        x = t / L
        d = 0.0005 * sr * 16.0 ** (x if p < 0.5 else 1 - x)
        return 0.5 * (hi[a:a + L] + _read(hi, a + t - d))
    if eff == 19:
        return _pitch_stutter(hi, a, L, p, cx)                              # 19 pitch_stutter
    if eff == 20:
        return _gran_freeze(hi, a, L, p, cx)                                # 20 gran_freeze
    if eff == 21:
        return _comb_buzz(hi, a, L, p, cx)                                  # 21 comb_buzz
    if eff == 24:
        return _riser_noise(hi, a, L, p, cx, rng2)                          # 24 riser_noise
    raise ValueError(eff)


def _duck_tail(wet, L, sr, step, depth):
    """Duck the wet tail right at the downbeat (sample index L) for 1/8 note so the kick punches through."""
    if depth <= 0.0 or len(wet) <= L:
        return wet
    depth = min(max(float(depth), 0.0), 1.0)
    tail_len = len(wet) - L
    duck_len = min(tail_len, max(1, int(round(2.0 * step))))
    atk = min(duck_len, max(1, int(round(FADE_MS * 1e-3 * sr))))
    env = np.ones(duck_len)
    if atk > 0:
        env[:atk] = 1.0 - depth * (np.arange(atk) / atk)
    if duck_len > atk:
        t = np.arange(duck_len - atk) / max(duck_len - atk, 1)
        env[atk:] = (1.0 - depth) + depth * (t ** 1.5)
    out = wet.copy()
    out[L:L + duck_len] *= env[:, None]
    return out


# ---------------------------------------------------------------- render
def _params(**kw):
    p = dict(cycle=4, where=8, level=1, seed=1, chance=0.75, evolve=1, grow=True, beats_per_bar=4,
             weights=None, keep_lows=True, keep_lows_hz=150.0, mix=1.0, humanise_ms=1.5,
             bank_weights=None, locked_effect=None, excluded_effects=None,
             chain_delay=False, chain_delay_mix=0.45, chain_delay_effect=None,
             intensity=None, duck_downbeat=0.0, safety_clip=True, preset=None)
    bad = set(kw) - set(p)
    if bad:
        raise TypeError("unknown parameter: " + ", ".join(sorted(bad)))
    preset_name = kw.get("preset")
    if preset_name is not None:
        if preset_name not in PRESETS:
            raise ValueError(f"unknown preset {preset_name!r} (one of: {', '.join(PRESETS)})")
        preset_cfg = {k: v for k, v in PRESETS[preset_name].items() if k != "description"}
        p.update(preset_cfg)
        if "weights" in preset_cfg and preset_cfg["weights"] is not None:
            p["weights"] = dict(preset_cfg["weights"])
    for k, v in kw.items():
        if k == "weights" and v is not None and p["weights"] is not None:
            merged = dict(p["weights"])
            if hasattr(v, "items"):
                merged.update(v)
            else:
                for idx, val in enumerate(v, 1):
                    merged[EFFECTS[idx]] = val
            p["weights"] = merged
        elif v is not None or k not in ("cycle", "where", "level", "chance", "evolve", "grow", "mix", "weights"):
            p[k] = v
    if p["intensity"] is not None:
        inten = min(max(float(p["intensity"]), 0.0), 1.0)
        p["chance"] = 0.25 + 0.75 * inten
        p["level"] = 1 if inten < 0.34 else (2 if inten < 0.67 else 3)
        p["mix"] = p["mix"] * (0.4 + 0.6 * inten)
    return p


SAFE_KNEE = 10.0 ** (-3.0 / 20.0)      # the safety clip leaves everything below -3 dBFS untouched
SAFE_CEIL = 10.0 ** (-0.3 / 20.0)      # and never lets a sample past -0.3 dBFS


def _safety_clip(x):
    """Gentle output safety: identity below the knee, a tanh shoulder from the knee up to the ceiling."""
    a = np.abs(x)
    if not (a > SAFE_KNEE).any():
        return x
    room = SAFE_CEIL - SAFE_KNEE
    over = np.maximum(a - SAFE_KNEE, 0.0)
    return np.where(a > SAFE_KNEE, np.sign(x) * (SAFE_KNEE + room * np.tanh(over / room)), x)


def _apply(x2, sr, bpm, downbeat_s, windows, p):
    n = len(x2)
    cx = _Ctx(sr, bpm, p["beats_per_bar"], p)
    db = downbeat_s * sr
    plans = []
    pat_kw = {}
    if p["bank_weights"] is not None:
        pat_kw["bank_weights"] = p["bank_weights"]
    if p["locked_effect"] is not None:
        pat_kw["locked_effect"] = p["locked_effect"]
    if p["excluded_effects"] is not None:
        pat_kw["excluded_effects"] = p["excluded_effects"]
    for fi, first, W, bump in windows:
        if int(round(db + (first + W) * cx.step)) > n:     # spec: a window that would run past the file is skipped
            continue
        segs = pattern(p["seed"], fi, W, min(MAXLEVEL, p["level"] + bump), p["weights"], p["chance"], p["evolve"], **pat_kw)
        if segs:
            plans.append((fi, first, segs))
    out = x2.copy()
    if not plans:
        return out, []
    if p["keep_lows"]:
        lo = _lowpass(x2, sr, p["keep_lows_hz"])
        hi = x2 - lo
    else:
        hi = x2
    mix = p["mix"]
    duck = p["duck_downbeat"]
    chain = bool(p["chain_delay"])
    chain_mix = float(p["chain_delay_mix"])
    chain_eff = _eff_id(p["chain_delay_effect"]) if p["chain_delay_effect"] is not None else None
    for fi, first, segs in plans:
        s0 = seed_state(p["seed"], fi, p["evolve"])
        rng2 = ParkMiller(s0 + 1)                                          # spec: humanise stream seeded s0 + 1
        rng3 = ParkMiller(s0 + 2) if chain else None                       # spec v2: Lane B delay stream seeded s0 + 2
        for s in segs:
            a = int(round(db + (first + s["start"]) * cx.step))
            L = int(round(db + (first + s["start"] + s["length"]) * cx.step)) - a
            if L < 2:
                continue
            if s["effect"] in DELAYS:
                if s["effect"] == 10:
                    wet, M = _echo(hi, a, L, cx)
                elif s["effect"] in (12, 13, 14, 15):
                    wet, M = _delay(hi, a, L, s["p"], s["effect"], cx)
                else:
                    wet, M = _render_delay_seg(hi[a:a + L], n - a, s["effect"], s["p"], cx)
                if duck > 0.0:
                    wet = _duck_tail(wet, L, sr, cx.step, duck)
                if s["effect"] == 23:
                    dry_pk = float(np.abs(out[a:a + M]).max())
                    cand = out[a:a + M] + mix * wet
                    if dry_pk > 1e-6 and float(np.abs(cand).max()) > dry_pk:
                        out[a:a + M] = np.clip(cand, -dry_pk, dry_pk)
                    else:
                        out[a:a + M] = cand
                else:
                    out[a:a + M] += mix * wet                                  # tail rings on after the window
                continue
            wet = _effect(s["effect"], hi, a, L, s["p"], cx, rng2)
            dry = hi[a:a + L]
            out[a:a + L] += _fade_env(L, sr) * ((wet - dry) * mix)         # = lo + hi + e*(mixed - hi)
            if chain and chain_mix > 0.0:
                deff = chain_eff if chain_eff in DELAYS else DELAYS[int(rng3.rnd() * len(DELAYS)) % len(DELAYS)]
                dp = rng3.rnd()
                tail, M = _render_delay_seg(wet, n - a, deff, dp, cx)
                if duck > 0.0:
                    tail = _duck_tail(tail, L, sr, cx.step, duck)
                out[a:a + M] += (mix * chain_mix) * tail
    if p["safety_clip"]:
        touched = out != x2                    # only the fills and their tails: untouched song audio stays bit-identical
        if touched.any():
            out = np.where(touched, _safety_clip(out), out)
    return out, plans


def _shape(x):
    x = np.asarray(x, dtype=np.float64)
    return (x[:, None], True) if x.ndim == 1 else (x, False)


def render(x, sr, bpm, downbeat_s=0.0, **params):
    """Fills for the whole file. x: (n,) or (n, 2) float; returns the same shape and length."""
    p = _params(**params)
    x2, mono = _shape(x)
    bar = sr * 60.0 / bpm * p["beats_per_bar"]
    n_bars = int((len(x2) - downbeat_s * sr) // bar) if len(x2) > downbeat_s * sr else 0
    windows = fill_windows(n_bars, p["cycle"], p["where"], p["grow"], p["beats_per_bar"])
    y, _ = _apply(x2, sr, bpm, downbeat_s, windows, p)
    return y[:, 0] if mono else y


def render_window(x, sr, bpm, fill_index, first_step, W, level_bump=0, downbeat_s=0.0, **params):
    """One fill only (as given by fill_windows), the rest of the file untouched."""
    p = _params(**params)
    x2, mono = _shape(x)
    y, _ = _apply(x2, sr, bpm, downbeat_s, [(fill_index, first_step, W, level_bump)], p)
    return y[:, 0] if mono else y


def plan(n, sr, bpm, downbeat_s=0.0, **params):
    """The fills (window + segments) render() would make for a file of n samples."""
    p = _params(**params)
    bar = sr * 60.0 / bpm * p["beats_per_bar"]
    n_bars = int((n - downbeat_s * sr) // bar) if n > downbeat_s * sr else 0
    pat_kw = {}
    if p["bank_weights"] is not None:
        pat_kw["bank_weights"] = p["bank_weights"]
    if p["locked_effect"] is not None:
        pat_kw["locked_effect"] = p["locked_effect"]
    if p["excluded_effects"] is not None:
        pat_kw["excluded_effects"] = p["excluded_effects"]
    out = []
    for fi, first, W, bump in fill_windows(n_bars, p["cycle"], p["where"], p["grow"], p["beats_per_bar"]):
        segs = pattern(p["seed"], fi, W, min(MAXLEVEL, p["level"] + bump), p["weights"], p["chance"], p["evolve"], **pat_kw)
        out.append({"fill_index": fi, "first_step": first, "W": W, "level": min(MAXLEVEL, p["level"] + bump), "segments": segs})
    return out


def _print_presets():
    for name, cfg in PRESETS.items():
        print(f"  {name:<15} {cfg['description']}")


# ---------------------------------------------------------------- CLI
def main():
    import soundfile as sf
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] == "--list-presets":
        _print_presets()
        return 0
    if argv[0] != "fx":
        print("hypnomix turnaround: unknown subcommand %r (try: fx)" % argv[0], file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser(prog="hypnomix turnaround fx", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("infile", nargs="?")
    ap.add_argument("--bpm", type=float, default=None)
    ap.add_argument("--preset", choices=list(PRESETS), default=None, help="apply a built-in turnaround preset")
    ap.add_argument("--list-presets", action="store_true", help="list built-in presets and exit")
    ap.add_argument("--downbeat", type=float, default=0.0, help="seconds to the first downbeat")
    ap.add_argument("--cycle", type=int, default=None, choices=(4, 8, 16))
    ap.add_argument("--where", type=int, default=None, help="window in steps: 4, 8, 16 or 32")
    ap.add_argument("--level", type=int, default=None, choices=(1, 2, 3))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--chance", type=float, default=None)
    ap.add_argument("--evolve", type=int, default=None, help="new pattern every N fills; 0 = never")
    ap.add_argument("--no-grow", action="store_true")
    ap.add_argument("--beats-per-bar", type=int, default=4)
    ap.add_argument("--weights", default="", help="e.g. repeat=3,crush=1,echo=0 (0 = off)")
    ap.add_argument("--bank-weights", default="", help="e.g. glitch=2,delay=0.5,dj=0")
    ap.add_argument("--lock", default=None, help="lock all fills to a single effect name or id")
    ap.add_argument("--exclude", default="", help="comma-separated effect names or ids to exclude")
    ap.add_argument("--chain-delay", action="store_true", help="feed Lane A glitch output into a Lane B delay tail")
    ap.add_argument("--chain-delay-mix", type=float, default=0.45)
    ap.add_argument("--chain-delay-effect", default=None)
    ap.add_argument("--intensity", type=float, default=None, help="0..1 macro scaling chance, level, and mix")
    ap.add_argument("--no-keep-lows", action="store_true")
    ap.add_argument("--keep-lows-hz", type=float, default=150.0)
    ap.add_argument("--duck-downbeat", type=float, default=0.0, help="0..1 tail ducking depth on next downbeat")
    ap.add_argument("--mix", type=float, default=None)
    ap.add_argument("--humanise-ms", type=float, default=1.5)
    ap.add_argument("--out")
    ap.add_argument("--json")
    a = ap.parse_args(argv[1:])
    if a.list_presets:
        _print_presets()
        return 0
    if not a.infile:
        ap.error("the following arguments are required: infile")
    if a.bpm is None:
        ap.error("the following arguments are required: --bpm")
    wts = {}
    for part in filter(None, a.weights.split(",")):
        k, _, v = part.partition("=")
        k = k.strip()
        if k not in IDS and not k.isdigit():
            ap.error("unknown effect %r (one of: %s)" % (k, ", ".join(IDS)))
        wts[k if k in IDS else int(k)] = float(v)
    bwts = {}
    for part in filter(None, a.bank_weights.split(",")):
        k, _, v = part.partition("=")
        k = k.strip()
        if k not in BANKS:
            ap.error("unknown bank %r (one of: %s)" % (k, ", ".join(BANKS)))
        bwts[k] = float(v)
    excl = [k.strip() for k in filter(None, a.exclude.split(","))] or None
    x, sr = sf.read(a.infile, dtype="float64", always_2d=False)
    prm = dict(preset=a.preset, cycle=a.cycle, where=a.where, level=a.level, seed=a.seed,
               chance=a.chance, evolve=a.evolve, grow=False if a.no_grow else None,
               beats_per_bar=a.beats_per_bar, weights=wts or None,
               bank_weights=bwts or None, locked_effect=a.lock, excluded_effects=excl,
               chain_delay=a.chain_delay, chain_delay_mix=a.chain_delay_mix,
               chain_delay_effect=a.chain_delay_effect, intensity=a.intensity,
               keep_lows=not a.no_keep_lows, keep_lows_hz=a.keep_lows_hz,
               duck_downbeat=a.duck_downbeat, mix=a.mix, humanise_ms=a.humanise_ms)
    y = render(x, sr, a.bpm, a.downbeat, **prm)
    out = a.out or str(Path(a.infile).with_name(Path(a.infile).stem + " (turnaround).wav"))
    sf.write(out, y, sr, subtype="PCM_24" if sf.info(a.infile).subtype != "FLOAT" else "FLOAT")
    fills = plan(len(y), sr, a.bpm, a.downbeat, **prm)
    if a.json:
        Path(a.json).write_text(json.dumps(fills, indent=1), encoding="utf-8")
    for f in fills:
        print("fill %d  steps %d..%d  %s" % (f["fill_index"], f["first_step"], f["first_step"] + f["W"],
              ", ".join("%s@%d+%d" % (s["name"], s["start"], s["length"]) for s in f["segments"]) or "(none)"))
    print("wrote", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
