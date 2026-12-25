"""Beats, bar lines, meters and free time out of the evidence of tempo_evidence.py. Not a command.

  r = analyse("song.wav")                       evidence and solution in one step
  ev = tempo_evidence.evidence("song.wav")      the slow part, once
  r = solve(ev, fixes)                          the quick part, again after every correction
  is_steady(r)                                  True when the song sits on one fixed grid
  first_file("song.wav", quick=True/False)      summary for dropping a first file into an empty project

Three steps:
  1. pulse     a path through the whole song that steps from hit to hit at a tempo that may change a little with every
               step; it may also stop and start again (free time, silence), which costs something, so it does not do it
               for one empty beat.
  2. bars      over the half steps of that pulse, the best row of bars: which step is a beat, which beat is "one", how
               many beats a bar has. Kick and bass, snare, changing chords and accents are held against what a bar of
               each meter looks like. Changing the meter costs something, so it happens only where the song says so.
  3. times     each beat goes to the hit it belongs to and is then eased against its neighbours, because a player's
               single early hit is not a change of tempo. Pins are never moved.
"""
import math
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from hypnomix.session import tempo_evidence as TE

FPS = TE.FPS
FINE_FPS = TE.SR / TE.FINE
BIG = 1e4
SCHEMA_VERSION = 1

# What the choices weigh. Set on the dev songs of tests/tempo_songs.py and dev real recordings, never on held sets.
W = dict(
    blur=1.6, base=0.30, enter=0.95, change=0.075, spread=0.075, half=0.16, offgrid=0.10,
    pmin=0.28, pmax=0.78, centre=0.50, wide=1.1, lean=0.06,
    low=0.95, mid=0.80, tot=0.50, chord=1.15, bass=0.6,
    tempo=0.28, beat_centre=0.58, beat_wide=0.90, compound_centre=0.90,
    first=0.8, swing=0.2, swung=0.02, swing16=0.08, power=0.8, comb=0.8, comb_win=4.0, comb_blur=2.5,
    p_backbeat=0.0, p_halftime=-0.22, p_plain=-0.05, p_drop=-0.16, p_short=-0.12, p_waltz=-0.05, p_plain3=-0.07,
    p_five=-0.16, p_six=-0.05, p_plain6=-0.07, p_seven=-0.16, p_plain7=-0.18, p_asked=0.0, rep=0.25,
    style=5.0, meter=15.0, short=9.5, back=1.5, scale=18.0, start_beat=2.5, start_off=6.0, temper=0.45,
    clear=0.30,
)


# ------------------------------------------------------------------ 1. the pulse & silence/free gaps
def _comb_raw(ev, P, w=W):
    """Raw normalised autocorrelation comb (windows x periods), plus window index per frame and peak periodicity."""
    key = ("comb", int(P[0]), int(P[-1]), len(P), w["power"], w["comb_win"], w["comb_blur"])
    if key in ev.memo:
        return ev.memo[key]
    x = gaussian_filter1d(np.minimum(1.3, np.maximum(ev.act, 0)).astype(float) ** w["power"], w["comb_blur"])
    T, hop, half = len(x), 25, int(3 * w["comb_win"] * FPS)
    x = x - gaussian_filter1d(x, FPS * 1.0)
    pad = np.concatenate([np.zeros(half), x, np.zeros(half + hop)])
    c = np.arange(0, T, hop)
    win = np.exp(-0.5 * (np.arange(-half, half) / (w["comb_win"] * FPS)) ** 2)
    n = 1 << int(np.ceil(np.log2(2 * half + 4 * P[-1] + 8)))
    v = np.lib.stride_tricks.sliding_window_view(pad, 2 * half)[c]
    out = np.zeros((len(c), len(P)))
    lags = np.arange(4 * P[-1] + 1)
    bias = np.correlate(win, win, "full")[2 * half - 1:][: len(lags)] if half < 600 else np.exp(-0.25 * (lags / (w["comb_win"] * FPS)) ** 2)
    bias = bias / bias[0]
    for a in range(0, len(c), 256):
        f = np.fft.rfft(v[a:a + 256] * win, n)
        ac = np.fft.irfft(f.real ** 2 + f.imag ** 2, n)[:, : len(lags)]
        ac = ac / (ac[:, :1] + 1e-3) / np.maximum(bias, 0.2)
        out[a:a + 256] = sum(g * ac[:, k * P] for k, g in ((1, 0.35), (2, 0.30), (3, 0.15), (4, 0.20)))
    at_tg = np.minimum(len(c) - 1, (np.arange(T) + hop // 2) // hop)
    # Short-window periodicity (1.8 s Gaussian) for detecting free-time passages accurately at boundaries
    half_s = int(2.5 * FPS)
    pad_s = np.concatenate([np.zeros(half_s), x, np.zeros(half_s + hop)])
    win_s = np.exp(-0.5 * (np.arange(-half_s, half_s) / (1.8 * FPS)) ** 2)
    ns = 1 << int(np.ceil(np.log2(2 * half_s + 4 * P[-1] + 8)))
    vs = np.lib.stride_tricks.sliding_window_view(pad_s, 2 * half_s)[c]
    bias_s = np.correlate(win_s, win_s, "full")[2 * half_s - 1:][: len(lags)]
    bias_s = bias_s / bias_s[0]
    pk = np.zeros(len(c))
    for a in range(0, len(c), 256):
        f = np.fft.rfft(vs[a:a + 256] * win_s, ns)
        ac = np.fft.irfft(f.real ** 2 + f.imag ** 2, ns)[:, : len(lags)]
        ac = ac / (ac[:, :1] + 1e-6) / np.maximum(bias_s, 0.25)
        sc = sum(g * ac[:, k * P] for k, g in ((1, 0.40), (2, 0.35), (3, 0.15), (4, 0.10)))
        pk[a:a + 256] = sc.max(1)
    # Gate comb by local onset activity so periodicity never leaks into silence or held chords
    act_loc = maximum_filter1d(ev.act.astype(float), int(1.4 * FPS))
    gate = np.clip((act_loc[c] - 0.12) / 0.25, 0.0, 1.0)
    centered = (out - out.mean(1, keepdims=True)) * gate[:, None]
    res = (centered, out, pk * gate, at_tg, c / FPS)
    ev.memo[key] = res
    return res


def comb(ev, P, w=W):
    """(windows x periods) centred comb and window index per frame."""
    centered, _, _, at_tg, _ = _comb_raw(ev, P, w)
    return centered, at_tg


def _no_hit_gaps(ev, min_gap=2.2, edge_pad=0.35):
    """Find stretches without musical hits (silences and held chords/fermatas): [(start, end, reason)]."""
    T = len(ev.act)
    if T == 0:
        return []
    # A hit counts if act >= 0.24 and the audio is not deep silence
    hit = (ev.act >= 0.24) & (ev.loud > -46.0)
    idx = np.flatnonzero(hit)
    if not len(idx):
        return [(0.0, ev.dur, "silence")]
    gaps = []
    # Interior gaps between consecutive hits
    diffs = np.diff(idx) / FPS
    for k in np.flatnonzero(diffs >= min_gap):
        a = idx[k] / FPS + edge_pad
        b = idx[k + 1] / FPS - edge_pad
        if b - a >= min_gap - 2 * edge_pad:
            seg_loud = ev.loud[int(a * FPS): int(b * FPS)]
            reason = "silence" if (len(seg_loud) and float(np.median(seg_loud)) < -38.0) else "held chord or fermata"
            gaps.append((a, b, reason))
    # Trailing held chord / decay after the last real hit
    last_t = idx[-1] / FPS
    if ev.dur - last_t >= 2.2:
        a = last_t + edge_pad
        seg_loud = ev.loud[int(a * FPS):]
        # Only report as a free passage if audio is still sounding (held chord), otherwise silence tail
        if len(seg_loud) and float(np.percentile(seg_loud, 70)) > -42.0:
            gaps.append((a, ev.dur, "held ending"))
        else:
            gaps.append((a, ev.dur, "trailing silence"))
    return gaps


def _free_rubato_ranges(ev, P, w=W, gaps=(), pins=()):
    """Find played stretches without a steady pulse (rubato intros, free passages): [(start, end, reason)]."""
    _, _, pk, _, ct = _comb_raw(ev, P, w)
    if len(ct) < 12:
        return []
    # Smooth short-window comb peak over ~1.5 s
    pks = gaussian_filter1d(pk, 3.0, mode="nearest")
    # Local onset presence so we only look at played passages here (no-hit gaps are handled by _no_hit_gaps)
    act_loc = np.array([float(ev.act[max(0, int((t - 0.8) * FPS)): min(len(ev.act), int((t + 0.8) * FPS))].max())
                        if len(ev.act) else 0.0 for t in ct])
    loud_loc = np.array([float(ev.loud[max(0, int((t - 0.8) * FPS)): min(len(ev.loud), int((t + 0.8) * FPS))].max())
                         if len(ev.loud) else -120.0 for t in ct])
    # Song-wide pulsed reference: don't flag the entire song as free if it's a quiet solo rubato piano
    played = (act_loc >= 0.25) & (loud_loc > -44.0)
    if played.sum() < 12:
        return []
    top_pk = float(np.percentile(pks[played], 85))
    # A rubato intro/passage has genuinely low periodicity (< 0.24) AND is much less periodic than the pulsed body
    thresh = min(0.24, 0.55 * top_pk) if top_pk > 0.38 else 0.16
    low = played & (pks < thresh)
    # Don't mark regions containing explicit user pins
    for pt in pins:
        low &= np.abs(ct - pt) > 1.0
    out = []
    i, n = 0, len(ct)
    while i < n:
        if not low[i]:
            i += 1
            continue
        j = i
        while j < n and low[j]:
            j += 1
        a, b = float(ct[i]), float(ct[min(n - 1, j)])
        if b - a >= 4.0:
            # Pull the end back slightly to the first strong onset after periodicity rises, so bar 1 of the band isn't cut
            b_adj = max(a + 3.0, b - 0.35)
            out.append((a, b_adj, "no steady pulse"))
        i = j
    return out


def pulse(ev, w=W, pins=(), closed=(), only=None, period_bias=None):
    """Chains of pulse frames: [array of frames], one per stretch with a pulse. pins: seconds that must be on the pulse;
    closed: (start, end) seconds without a pulse; only: (lo, hi) seconds for one step;
    period_bias: optional callable(T, P) -> (T, K) score adjustment."""
    act = gaussian_filter1d(np.maximum(ev.act, 0).astype(float) ** w["power"], w["blur"])
    b = act * 1.35
    lowb = gaussian_filter1d(ev.low.astype(float), w["blur"])
    b = np.minimum(1.25, b + 0.12 * np.minimum(1.0, lowb))
    T = len(b)
    lo, hi = only or (w["pmin"], w["pmax"])
    P = np.arange(max(8, int(round(lo * FPS))), int(round(hi * FPS)) + 1)
    K, B = len(P), int(P[0])
    lp = np.log(P)
    sec = P / FPS
    g = w["change"] * np.minimum(((lp[:, None] - lp[None, :]) / w["spread"]) ** 2 / 2, 40.0)
    lean = -w["lean"] * ((np.log2(sec / w["centre"])) / w["wide"]) ** 2
    pad = int(P[-1]) + 2
    bb = np.concatenate([np.zeros(pad), b])
    base = np.full(T, w["base"])
    # Penalise stepping through silence strongly so pulse breaks rather than hallucinating beats
    base = np.where(ev.loud < -42.0, base + 0.45, base)
    for a, z in closed:
        ia, iz = max(0, int(round(a * FPS))), min(T, int(round(z * FPS)))
        if iz > ia:
            base[ia:iz] = BIG
    force = np.zeros(T)
    for t in pins:
        i = int(round(t * FPS))
        if 0 <= i < T:
            force[max(0, i - int(0.10 * FPS)): min(T, i + int(0.10 * FPS) + 1)] -= BIG
            force[i] = BIG
    TG, at_tg = comb(ev, P, w)
    R = np.empty((T, K))
    t = np.arange(T)
    for k, p in enumerate(P):
        h = lambda f: bb[pad + t - p + int(round(f * p))]
        x3, x6 = h(1 / 3), h(2 / 3)
        mid = w["half"] * h(0.5)
        play = np.maximum(mid - w["offgrid"] * 0.5 * (h(0.25) + h(0.75)) - w["swing"] * (x3 + x6),
                          w["half"] * x6 - w["swing"] * x3 - w["swung"])
        play = np.maximum(play, mid + w["swing16"] * (x3 + h(5 / 6) - h(1 / 6) - x6) - w["swung"])
        R[:, k] = sec[k] * (b + play - base + lean[k] + w["comb"] * TG[at_tg, k])
    if period_bias is not None:
        R = R + period_bias(T, P)
    R += force[:, None]
    first = w["first"] * (b - base) + force
    D = np.full((T, K), -np.inf)
    M = np.full((T + 1, K), -np.inf)
    back = np.full((T, K), -1, np.int16)
    N, at = np.zeros(T), np.full(T, -1, np.int64)
    prev, prev_at = 0.0, -1
    for a in range(0, T, B):
        z = min(T, a + B)
        i = np.arange(a, z)
        src = i[:, None] - P[None, :]
        D[a:z] = np.where(src >= 0, R[a:z] + M[np.maximum(src, 0), np.arange(K)[None, :]], -np.inf)
        m = D[a:z].max(1)
        run = np.maximum.accumulate(np.concatenate([[prev], m]))
        better = np.concatenate([[prev_at], np.where(m > run[:-1], i, -1)])
        better = np.maximum.accumulate(better)
        N[a:z], at[a:z] = run[1:], better[1:]
        prev, prev_at = run[-1], better[-1]
        X = D[a:z, :, None] - g[None]
        j = X.argmax(1)
        v = np.take_along_axis(X, j[:, None, :], 1)[:, 0, :]
        fresh = (np.concatenate([[N[a - 1] if a else 0.0], N[a:z - 1]]) + first[a:z] - w["enter"])[:, None]
        new = fresh > v
        M[a:z] = np.where(new, fresh, v)
        back[a:z] = np.where(new, -1, j)
    chains, t = [], int(at[T - 1])
    while t >= 0:
        k, ch = int(D[t].argmax()), [t]
        while True:
            s = ch[-1] - int(P[k])
            ch.append(s)
            j = int(back[s, k])
            if j < 0:
                break
            k = j
        chains.append(np.array(ch[::-1]))
        s = ch[-1]
        t = int(at[s - 1]) if s > 0 else -1
    return chains[::-1]


# ------------------------------------------------------------------ 2. bars
class Kind:
    """One way to read the steps: a meter, a way of playing it, and how many steps (half pulses) a beat has."""

    def __init__(self, num, den, style, per, beats, low, mid, tot, chord, prior="p_plain"):
        self.num, self.den, self.style, self.per, self.beats, self.prior = num, den, style, per, beats, prior
        self.n = per * beats
        rows = [np.asarray(x, float) for x in (low, mid, tot, chord)]
        if self.n < len(low):
            rows = [x[::max(1, len(low) // self.n)][:self.n] for x in rows]
        self.f = np.stack([self._norm(self._up(x, max(1, self.n // len(x)))) for x in rows])

    @staticmethod
    def _up(x, k):
        if k <= 1:
            return x
        # Intermediate subdivisions (e.g. 16th notes when per=4) are neutral-weak, not extreme min(),
        # so 16th-note hi-hats/strums do not crush per=4 against double-time per=2.
        y = np.full(len(x) * k, max(-0.2, 0.35 * float(x.min())))
        y[::k] = x
        return y

    @staticmethod
    def _norm(x):
        x = x - x.mean()
        s = math.sqrt((x ** 2).mean())
        return x / s if s > 1e-9 else x


def _custom_kind(num, den, per):
    """Build a generic Kind for an arbitrary user-requested meter (num/den)."""
    if den == 8 and num % 3 == 0:
        beats = max(1, num // 3)
        slots = beats * 3
    elif den == 8:
        beats = num
        slots = num
    else:
        beats = num
        slots = num * 2
    low = np.full(slots, -0.25)
    mid = np.full(slots, -0.15)
    tot = np.full(slots, -0.30)
    chord = np.full(slots, -0.20)
    low[0], tot[0], chord[0] = 1.0, 0.85, 1.0
    step = slots // beats
    for b in range(1, beats):
        tot[b * step] = 0.35
        mid[b * step] = 0.15
    if beats >= 4:
        low[(beats // 2) * step] = 0.35
    return Kind(num, den, "asked", per, beats, low, mid, tot, chord, "p_asked")


def kinds(extra_meters=()):
    out = []
    E = lambda *a: list(a)

    def simple(per):                       # templates in eighths (two to a beat); per = steps to a beat
        # 4/4: backbeat (tolerant of syncopated kick on 3&), half time, plain (drumless/acoustic), one drop
        out.append(Kind(4, 4, "backbeat", per, 4, E(1.0, -.25, -.9, -.15, .38, .12, -.9, -.2),
                        E(-.85, -.35, 1.0, -.35, -.65, -.35, 1.0, -.35),
                        E(.65, -.4, .65, -.4, .35, -.3, .65, -.4), E(1.0, -.2, -.3, -.2, .15, -.2, -.3, -.1), "p_backbeat"))
        out.append(Kind(4, 4, "halftime", per, 4, E(1.0, -.2, -.4, .1, -.5, -.2, -.4, -.1),
                        E(-.6, -.4, -.3, -.4, 1.4, -.4, -.3, -.4),
                        E(.7, -.4, .2, -.5, .7, -.5, .2, -.5), E(1.0, -.2, -.3, -.2, .0, -.2, -.3, -.1), "p_halftime"))
        # Plain: relies on low, total accent and chord change on 1 — NOT snare on 1 (so loud snares pick backbeat!)
        out.append(Kind(4, 4, "plain", per, 4, E(1.0, -.2, -.3, -.2, .4, -.2, -.3, -.2),
                        E(.1, -.1, .15, -.1, .1, -.1, .15, -.1),
                        E(.8, -.5, .3, -.5, .5, -.5, .3, -.5), E(1.0, -.2, -.3, -.2, .15, -.2, -.3, -.1), "p_plain"))
        out.append(Kind(4, 4, "drop", per, 4, E(-.3, -.3, -.3, -.3, 1.4, -.3, -.3, .1),
                        E(-.3, -.3, .1, .1, 1.0, -.3, .1, .1),
                        E(.2, .1, .2, .1, .7, .1, .2, .1), E(1.0, -.2, -.3, -.2, .0, -.2, -.3, -.1), "p_drop"))
        out.append(Kind(2, 4, "short", per, 2, E(1.0, -.3, -.6, -.3), E(-.7, -.4, .9, -.4),
                        E(.6, -.5, .5, -.5), E(1.0, -.3, -.4, -.3), "p_short"))
        out.append(Kind(3, 4, "waltz", per, 3, E(1.0, -.2, -.5, -.2, -.5, -.2), E(-.8, -.4, .7, -.3, .8, -.3),
                        E(.7, -.5, .45, -.5, .45, -.5), E(1.0, -.25, -.25, -.25, -.25, -.2), "p_waltz"))
        out.append(Kind(3, 4, "plain", per, 3, E(1.0, -.2, -.4, -.2, -.4, -.2), E(.1, -.1, .15, -.1, .15, -.1),
                        E(.8, -.5, .3, -.5, .3, -.5), E(1.0, -.25, -.25, -.25, -.25, -.2), "p_plain3"))
        out.append(Kind(5, 4, "five", per, 5, E(1.0, -.3, -.5, 0, -.3, -.2, .6, -.2, -.5, -.2),
                        E(-.6, -.3, .7, -.3, -.2, -.3, -.4, -.3, .9, -.3),
                        E(.7, -.5, .4, -.4, .4, -.5, .5, -.5, .5, -.5), E(1.0, -.2, -.2, -.2, -.2, -.2, .2, -.2, -.2, -.2), "p_five"))

    def compound(per):                     # three to a beat
        out.append(Kind(6, 8, "six", per, 2, E(1.0, -.3, -.3, -.3, -.3, 0), E(-.7, -.4, -.4, 1.2, -.4, -.3),
                        E(.7, -.4, -.3, .7, -.4, -.3), E(1.0, -.25, -.25, .0, -.25, -.2), "p_six"))
        out.append(Kind(6, 8, "plain", per, 2, E(1.0, -.4, -.4, .4, -.4, -.4), E(.15, -.15, -.15, .15, -.15, -.15),
                        E(.8, -.4, -.4, .6, -.4, -.4), E(1.0, -.25, -.25, 0, -.25, -.2), "p_plain6"))

    def uneven(per):                       # the eighth is the beat
        out.append(Kind(7, 8, "seven", per, 7, E(1.0, -.4, -.3, -.3, .6, -.3, -.3), E(-.6, -.4, .9, -.3, -.4, -.3, .7),
                        E(.7, -.5, .6, -.5, .6, -.5, .4), E(1.0, -.2, -.2, -.2, 0, -.2, -.2), "p_seven"))
        out.append(Kind(7, 8, "plain", per, 7, E(1.0, -.3, 0, -.3, 0, -.3, 0), E(.15, -.15, .15, -.15, .15, -.15, .15),
                        E(.8, -.4, .3, -.4, .3, -.4, .2), E(1.0, -.2, -.2, -.2, 0, -.2, -.2), "p_plain7"))

    simple(2), simple(4), simple(1)
    compound(3), compound(6)
    uneven(1), uneven(2)
    have = {(k.num, k.den) for k in out}
    for num, den in extra_meters:
        if (num, den) not in have:
            pers = (3, 6) if (den == 8 and num % 3 == 0) else ((1, 2) if den == 8 else (2, 4, 1))
            for per in pers:
                out.append(_custom_kind(num, den, per))
            have.add((num, den))
    return out


KINDS = kinds()


def _peak(x, frames, reach):
    y = maximum_filter1d(x, 2 * reach + 1)
    return y[np.clip(np.round(frames).astype(int), 0, len(y) - 1)]


def steps_of(chain):
    """The half steps of a pulse chain (frames, floats): pulses and the points between them."""
    c = np.asarray(chain, float)
    s = np.empty(2 * len(c) - 1)
    s[::2], s[1::2] = c, (c[:-1] + c[1:]) / 2
    return s


def features(ev, s, w=W):
    """(4 x steps) kick/low, snare, all, chord: each against its own surroundings (mean 0, size about 1)."""
    per = np.median(np.diff(s)) if len(s) > 1 else 25
    r = int(max(2, min(5, 0.22 * per)))
    sm = lambda x: gaussian_filter1d(np.minimum(1.6, x.astype(float)), 1.2)
    late = s.copy()
    late[1::2] += per * 0.33

    def at(x):
        a = _peak(x, s, r)
        b = _peak(x, late, r)
        a[1::2] = np.maximum(a[1::2], 0.9 * b[1::2])
        return a

    low_raw, mid_raw, high_raw, act = at(sm(ev.low)), at(sm(ev.mid)), at(sm(ev.high)), at(sm(ev.act))
    snare = np.maximum(0.0, mid_raw + 0.55 * high_raw - 0.55 * low_raw)
    # Subtract high-wire + strong mid bleed from low so loud acoustic snares never masquerade as kicks on beat 1
    kick = np.maximum(0.0, low_raw - 0.30 * high_raw - 0.14 * np.maximum(0.0, mid_raw - low_raw))
    ch = change(ev.chroma, s, per) + w["bass"] * change(ev.bass, s, per)
    F = np.stack([kick, snare, act, ch])
    n = F.shape[1]
    out = np.zeros_like(F)
    for i, x in enumerate(F):
        m = gaussian_filter1d(x, 12, mode="nearest")
        v = np.sqrt(gaussian_filter1d((x - m) ** 2, 24, mode="nearest"))
        out[i] = np.clip((x - m) / np.maximum(v, 0.45 * (x.std() if n > 1 else 1) + 0.03), -2.5, 3)
    return out


def repeats(X, sizes):
    """{n: per step, how much the music around it is like the music n steps later}, against the other sizes."""
    out, n = {}, X.shape[1]
    Z = X[:3] / 3
    e = gaussian_filter1d((Z ** 2).sum(0), 16, mode="nearest") + 0.1
    for L in sizes:
        if L >= n:
            out[L] = np.zeros(n)
            continue
        c = np.zeros(n)
        c[:-L] = (Z[:, :-L] * Z[:, L:]).sum(0)
        c[n - L:] = c[n - L - 1]
        out[L] = np.clip(gaussian_filter1d(c, 16, mode="nearest") / e, -1, 1)
    return out


def change(C, s, per):
    """How different the notes just after every step are from the notes just before it."""
    n = len(C)
    if n < 4:
        return np.zeros(len(s))
    cs = np.concatenate([np.zeros((1, C.shape[1])), np.cumsum(C, 0)])
    k = TE.CFPS / FPS
    span = max(2.0, min(2.2 * per * k, 12.0))

    def mean(a, b):
        a, b = np.clip(np.round(a).astype(int), 0, n), np.clip(np.round(b).astype(int), 0, n)
        b = np.maximum(b, np.minimum(a + 1, n))
        return (cs[b] - cs[a]) / np.maximum(1, b - a)[:, None]

    f = s * k
    A, B = mean(f - span, f - 0.5), mean(f + 1.0, f + 1.0 + span)
    na, nb = np.linalg.norm(A, axis=1), np.linalg.norm(B, axis=1)
    d = 1 - (A * B).sum(1) / (na * nb + 1e-9)
    return np.where((nb < 0.05 * nb.max() + 1e-9), 0.0, np.clip(d, 0, 1))


def bars(ev, chain, w=W, first=True, fixed=None, start_kind=None, extra_meters=()):
    """The best row of bars over one chain: dict(steps, state (kind, position) of every step, score per step, margin...)."""
    s = steps_of(chain)
    X = features(ev, s, w)
    n = X.shape[1]
    per = gaussian_filter1d(np.gradient(s), 8, mode="nearest") / FPS if n > 2 else np.full(n, 0.25)
    a = np.array([w["low"], w["mid"], w["tot"], w["chord"]])
    K = kinds(extra_meters) if extra_meters else KINDS
    off = np.cumsum([0] + [k.n for k in K])
    S = off[-1]
    E = np.empty((n, S))
    for i, k in enumerate(K):
        beat = per * k.per * (1.0 if k.den == 4 or k.num % 3 == 0 else 2.0)
        centre = w["compound_centre"] if (k.den == 8 and k.num % 3 == 0) else w["beat_centre"]
        lp = -0.5 * ((np.log2(np.maximum(beat, 0.05) / centre)) / w["beat_wide"]) ** 2 * w["tempo"]
        E[:, off[i]:off[i + 1]] = (X * a[:, None]).T @ k.f / a.sum() + (lp + w[k.prior])[:, None]
    if w["rep"]:
        R = repeats(X, sorted({k.n for k in K}))
        for i, k in enumerate(K):
            E[:, off[i]:off[i + 1]] += w["rep"] * R[k.n][:, None]
    if fixed is not None:
        E = E + fixed(s, K, off, per)
    C = np.zeros((len(K), len(K)))
    for i, p in enumerate(K):
        for j, q in enumerate(K):
            if i == j:
                continue
            same = (p.num, p.den) == (q.num, q.den)
            c = w["style"] if same else w["meter"]
            # A 2/4 bar ("short") is a quick bar inside 4/4, never a cheap bridge into 3/4!
            if not same and p.num == 4 and p.den == 4 and q.style == "short":
                c = w["short"]
            if not same and p.style == "short" and q.num == 4 and q.den == 4:
                c = w["back"]
            if p.beats and _beat_steps(p) != _beat_steps(q):
                c += w["scale"]
            C[i, j] = c
    C *= w["temper"] * 0.5
    V = np.full(S, -np.inf)
    for i, k in enumerate(K):
        for q in range(k.n):
            c = 0.0 if q == 0 else (w["start_beat"] if q % k.per == 0 else w["start_off"])
            V[off[i] + q] = -c * w["temper"] * 0.5
    bk = np.zeros((n, len(K)), np.int16)
    starts, ends = off[:-1], off[1:] - 1
    alpha = np.empty((n, S))
    V = V + E[0]
    alpha[0] = V
    for t in range(1, n):
        U = np.empty(S)
        U[1:] = V[:-1]
        x = V[ends][:, None] - C
        j = x.argmax(0)
        U[starts] = x[j, np.arange(len(K))]
        bk[t] = j
        V = U + E[t]
        alpha[t] = V
    st = np.empty(n, int)
    st[-1] = int(V.argmax())
    which = np.searchsorted(off, np.arange(S), "right") - 1
    for t in range(n - 1, 0, -1):
        c = st[t]
        i = which[c]
        st[t - 1] = ends[bk[t, i]] if c == starts[i] else c - 1
    beta = np.empty((n, S))
    beta[-1] = 0
    for t in range(n - 2, -1, -1):
        nx = beta[t + 1] + E[t + 1]
        U = np.empty(S)
        U[:-1] = nx[1:]
        U[ends] = (nx[starts][None, :] - C).max(1)
        beta[t] = U
    return dict(s=s, st=st, kind=which[st], pos=st - off[which[st]], through=alpha + beta, off=off, which=which,
                X=X, E=E, score=float(V.max()) / max(1, n), per=per, K=K)


def _beat_steps(k):
    """Steps in a quarter note (what must agree for the tempo to go on through a change of meter)."""
    return k.per * 2 if k.den == 8 and k.num % 3 else k.per * 2 / 3 if k.den == 8 else k.per


# ------------------------------------------------------------------ 3. times, fixes, confidence, result
def _norm_fixes(fixes):
    """Normalise user corrections into a list of dicts."""
    if not fixes:
        return []
    if isinstance(fixes, dict):
        # Accept either one fix dict (with 'kind') or a shorthand mapping {downbeat, double, half, bpm, ...}
        if "kind" in fixes:
            return [dict(fixes)]
        out = []
        if fixes.get("downbeat") is not None:
            out.append({"kind": "one", "t": float(fixes["downbeat"])})
        if fixes.get("bar") is not None:
            out.append({"kind": "bar", "t": float(fixes["bar"])})
        if fixes.get("double"):
            out.append({"kind": "scale", "factor": 2.0})
        if fixes.get("half"):
            out.append({"kind": "scale", "factor": 0.5})
        if fixes.get("bpm") is not None:
            out.append({"kind": "bpm", "bpm": float(fixes["bpm"])})
        if fixes.get("meter") is not None:
            m = fixes["meter"]
            out.append({"kind": "meter", "num": int(m[0]), "den": int(m[1])})
        for x in fixes.get("taps") or []:
            if isinstance(x, dict):
                out.append(dict(kind="taps", **x))
            else:
                out.append({"kind": "beat", "t": float(x)})
        for a, b in fixes.get("free") or []:
            out.append({"kind": "free", "start": float(a), "end": float(b)})
        return out
    return [dict(x) for x in fixes]


def _snap_fine(ev, t, reach=0.042):
    """Snap time `t` (s) to the nearest strong fine onset peak within `reach` s. Returns (new_t, on_hit, strength)."""
    fine = ev.fine
    if not len(fine):
        return t, False, 0.0
    c = int(round(t * FINE_FPS))
    r = int(round(reach * FINE_FPS))
    a, b = max(0, c - r), min(len(fine), c + r + 1)
    if b <= a:
        return t, False, 0.0
    seg = fine[a:b]
    # Local reference scale around t (2 s window)
    wa, wb = max(0, c - int(2.0 * FINE_FPS)), min(len(fine), c + int(2.0 * FINE_FPS))
    ref = float(np.percentile(fine[wa:wb], 92)) + 1e-6
    # Prefer peaks close to t via gentle Gaussian window
    off = (np.arange(a, b) - c) / FINE_FPS
    score = seg * np.exp(-0.5 * (off / (0.65 * reach)) ** 2)
    j = int(np.argmax(score))
    pk = float(seg[j])
    rel = pk / ref
    if rel < 0.28:
        return t, False, rel
    # Backtrack slightly to the onset rise (half-max of peak within 10 ms before peak)
    k = a + j
    half_v = 0.45 * pk
    back = k
    while back > max(a, k - 4) and fine[back - 1] > half_v:
        back -= 1
    return back / FINE_FPS, True, rel


def _ease_beats(times, on_hit, pinned):
    """Ease unpinned beat times gently against neighbours so a single early/late hit doesn't spike the tempo."""
    t = np.asarray(times, dtype=float).copy()
    n = len(t)
    if n < 3:
        return t
    # One-pass local median-period smoothing: preserve real ramps, smooth single-beat micro-jitter
    orig = t.copy()
    for i in range(1, n - 1):
        if pinned[i]:
            continue
        pred = 0.5 * (orig[i - 1] + orig[i + 1])
        err = orig[i] - pred
        # Keep genuine hits close to the transient, but ease small 5-25 ms micro-timing jitter slightly
        if on_hit[i]:
            if abs(err) < 0.035:
                t[i] = orig[i] - 0.35 * err
        else:
            t[i] = pred
    # Enforce strict monotonicity
    for i in range(1, n):
        if not pinned[i] and t[i] <= t[i - 1] + 0.05:
            t[i] = t[i - 1] + 0.05
    return t


def _trim_chain_edges(ev, chain, pins=()):
    """Drop leading/trailing pulse beats that sit in silence or decay with no real onset hit."""
    if len(chain) <= 2:
        return chain
    act = maximum_filter1d(ev.act.astype(float), 9)
    loud = ev.loud
    pin_set = list(pins)
    is_pin = lambda fr: any(abs(fr / FPS - p) < 0.09 for p in pin_set)
    lo, hi = 0, len(chain) - 1
    while lo < hi - 1 and not is_pin(chain[lo]):
        f = int(np.clip(round(chain[lo]), 0, len(act) - 1))
        if act[f] < 0.22 or loud[f] < -44.0:
            lo += 1
        else:
            break
    while hi > lo + 1 and not is_pin(chain[hi]):
        f = int(np.clip(round(chain[hi]), 0, len(act) - 1))
        if act[f] < 0.22 or loud[f] < -44.0:
            hi -= 1
        else:
            break
    return chain[lo:hi + 1]


def _bar_sure_and_alt(res, step_i, k_idx):
    """Honest bar-line confidence (0..1) and best competing alternative using local per-bar evidence
    (independent of song length and HMM transition penalties)."""
    E = res["E"]
    off = res["off"]
    K = res["K"]
    k = K[k_idx]
    n = E.shape[0]
    L = min(k.n, n - step_i)
    if L < 2:
        return 0.5, None, 0.0
    qs = np.arange(L)
    s0 = float(E[step_i + qs, off[k_idx] + qs].mean())
    best_alt = -np.inf
    alt_desc = None
    # Check shifted phases of the same meter + competing meters/subdivisions over this bar
    for j, kj in enumerate(K):
        if kj.n < 2:
            continue
        for shift in range(0, kj.n, max(1, kj.per)):
            if shift == 0 and kj.num == k.num and kj.den == k.den and kj.per == k.per:
                continue
            v = float(E[step_i + qs, off[j] + ((qs + shift) % kj.n)].mean())
            if v > best_alt:
                best_alt = v
                if kj.num == k.num and kj.den == k.den and kj.per == k.per:
                    b_shift = shift // max(1, kj.per)
                    alt_desc = f"bar line shifted by {b_shift} beat(s)"
                elif kj.per != k.per and kj.num == k.num and kj.den == k.den:
                    alt_desc = "double time" if kj.per < k.per else "half time"
                else:
                    alt_desc = f"{kj.num}/{kj.den} ({kj.style})"
    margin = s0 - best_alt
    # Also check chord/harmonic support: percussion-only bars have genuine downbeat ambiguity
    chord_var = float(np.std(res["X"][3, step_i:step_i + L])) if L >= 2 else 0.0
    cap = 0.98 if chord_var > 0.35 else 0.84
    sure = float(1.0 / (1.0 + math.exp(-5.0 * (margin - 0.06))))
    return float(np.clip(sure, 0.15, cap)), alt_desc, float(margin)


def _beat_sure(ev, res, step_i, k_idx, on_hit, strength, pk_val):
    """Honest beat confidence (0..1) from hit support, periodicity, and octave/phase margin."""
    through = res["through"]
    off = res["off"]
    K = res["K"]
    k = K[k_idx]
    pos = int(res["pos"][step_i])
    chosen = float(through[step_i, off[k_idx] + pos])
    # Compare against off-beat or wrong-octave states at this step
    alt_best = -np.inf
    for j, kj in enumerate(K):
        for q in range(kj.n):
            is_same_beat = (q % kj.per == 0) and (kj.per == k.per)
            if is_same_beat:
                continue
            v = float(through[step_i, off[j] + q])
            if v > alt_best:
                alt_best = v
    margin = max(0.0, chosen - alt_best)
    # Combine hit evidence, local periodicity, and HMM beat-grid margin
    hit_s = 0.95 if (on_hit and strength >= 0.55) else (0.78 if on_hit else 0.42)
    per_s = float(np.clip((pk_val - 0.12) / 0.45, 0.15, 1.0))
    hmm_s = float(1.0 / (1.0 + math.exp(-0.30 * (margin - 1.5))))
    sure = 0.40 * hit_s + 0.35 * per_s + 0.25 * hmm_s
    return float(np.clip(sure, 0.08, 0.99))


def _check_steady(beats_list, free_list):
    """Test whether beats sit on one fixed grid (even across a brief drumless breakdown on the same grid).
    Returns (steady: bool, exact_bpm: float | None, p90_resid_ms: float)."""
    if len(beats_list) < 8:
        return False, None, 999.0
    # A song with a true silence stop or held fermata ending is human/free, not a fixed electronic grid
    if any(f.get("reason") in ("silence", "held chord or fermata", "held ending", "marked free") for f in free_list):
        return False, None, 999.0
    t = np.array([b["t"] for b in beats_list], dtype=float)
    on = np.array([b["on_hit"] for b in beats_list], dtype=bool)
    use = on if on.sum() >= max(8, int(0.4 * len(t))) else np.ones(len(t), bool)
    tu = t[use]
    dt = np.diff(t)
    valid_dt = dt[(dt > 0.12) & (dt < 1.5)]
    if not len(valid_dt):
        return False, None, 999.0
    P = float(np.median(valid_dt))
    t0 = float(tu[0])
    # Iterative integer-beat grid fit: catches exact fixed grids even across a beatless synth breakdown
    for _ in range(4):
        ku = np.round((tu - t0) / P)
        if len(np.unique(ku)) < 8:
            return False, None, 999.0
        slope, intercept = np.polyfit(ku, tu, 1)
        resid = tu - (intercept + slope * ku)
        inl = np.abs(resid) < 0.025
        if inl.sum() >= max(8, int(0.65 * len(tu))):
            slope, intercept = np.polyfit(ku[inl], tu[inl], 1)
        P, t0 = float(slope), float(intercept)
    ku = np.round((tu - t0) / P)
    resid = tu - (t0 + P * ku)
    med_r = float(np.median(np.abs(resid)))
    p90_r = float(np.percentile(np.abs(resid), 90))
    inl = np.abs(resid) < 0.030
    if inl.sum() < max(8, int(0.75 * len(tu))):
        return False, None, round(p90_r * 1000.0, 1)
    ki, ti = ku[inl], tu[inl]
    mid = len(ki) // 2
    s1 = np.polyfit(ki[:mid], ti[:mid], 1)[0]
    s2 = np.polyfit(ki[mid:], ti[mid:], 1)[0]
    bpm_all = 60.0 / P
    drift_bpm = abs(60.0 / s1 - 60.0 / s2)
    w_bpms = []
    step_w = max(8, len(ki) // 4)
    for a in range(0, len(ki) - step_w + 1, max(4, step_w // 2)):
        sw = np.polyfit(ki[a:a + step_w], ti[a:a + step_w], 1)[0]
        w_bpms.append(60.0 / sw)
    span_bpm = (max(w_bpms) - min(w_bpms)) if len(w_bpms) >= 2 else 0.0
    steady = (med_r < 0.008) and (p90_r < 0.020) and (drift_bpm < 0.15) and (span_bpm < 0.35)
    return bool(steady), (round(bpm_all, 2) if steady else None), round(p90_r * 1000.0, 1)


def _bar_resolution(bar_beats, bar_bpm, prev_bpm, next_bpm):
    """Decide whether a bar's playing supports per-beat tempo points ('beat') or bar-level ('bar')."""
    if len(bar_beats) < 3:
        return "bar"
    on_rate = sum(1 for b in bar_beats if b["on_hit"]) / len(bar_beats)
    mean_sure = sum(b["sure"] for b in bar_beats) / len(bar_beats)
    if on_rate < 0.75 or mean_sure < 0.72:
        return "bar"
    # Check whether beat intervals vary smoothly (a real accelerando/ritardando) vs alternating micro-jitter
    t = np.array([b["t"] for b in bar_beats], dtype=float)
    iv = np.diff(t)
    if len(iv) < 2:
        return "bar"
    # Monotonic trend inside the bar or big tempo shift across neighbours (> 4.5%)
    d = np.diff(iv)
    monotonic = np.all(d >= -0.005) or np.all(d <= 0.005)
    big_change = (abs(bar_bpm - prev_bpm) / max(bar_bpm, 1.0) > 0.045) or (abs(next_bpm - bar_bpm) / max(bar_bpm, 1.0) > 0.045)
    span = (iv.max() - iv.min()) / max(iv.mean(), 1e-4)
    if (monotonic and span > 0.04) or (big_change and on_rate >= 0.85):
        return "beat"
    return "bar"


def _quarter_len(num, den):
    """Quarter notes in one beat (for tempo conversion to QPM/BPM)."""
    if den == 8:
        return 1.5 if num in (6, 9, 12) else 0.5
    return 4.0 / den


def _build_daw_points(beats, bars, steady, exact_bpm):
    """Build DAW-ready tempo & meter points: one point when steady, else per-bar or per-beat points."""
    real_bars = [b for b in bars if b["kind"] != "free"]
    if not real_bars:
        return []
    first_num, first_den = real_bars[0]["num"], real_bars[0]["den"]
    if steady and exact_bpm is not None:
        return [dict(t=round(real_bars[0]["start"], 4), bar=1, beat=1, bpm=round(exact_bpm, 2),
                     num=first_num, den=first_den, ramp=False)]
    pts = []
    prev_m = None
    for idx, bar in enumerate(bars):
        if bar["kind"] == "free":
            # Hold the previous tempo across free time
            continue
        m = (bar["num"], bar["den"])
        meter_changed = (m != prev_m)
        res = bar.get("resolution", "bar")
        # Find beats inside this bar
        bb = [b for b in beats if b["bar"] == bar["index"]]
        if res == "beat" and len(bb) >= 2:
            for j, b in enumerate(bb):
                t0 = b["t"]
                t1 = bb[j + 1]["t"] if j + 1 < len(bb) else bar["end"]
                dt = max(0.08, t1 - t0)
                qlen = _quarter_len(bar["num"], bar["den"])
                bpm = float(np.clip(60.0 * qlen / dt, 20.0, 400.0))
                pts.append(dict(t=round(t0, 4), bar=bar["index"], beat=b["beat"], bpm=round(bpm, 2),
                                num=bar["num"], den=bar["den"], ramp=True,
                                meter_change=bool(meter_changed and j == 0)))
        else:
            bpm = float(np.clip(bar["bpm"], 20.0, 400.0))
            pts.append(dict(t=round(bar["start"], 4), bar=bar["index"], beat=1, bpm=round(bpm, 2),
                            num=bar["num"], den=bar["den"], ramp=False, meter_change=bool(meter_changed)))
        prev_m = m
    return pts


def solve(ev, fixes=None, w=W):
    """Solve beats, bar lines, meters, free time, confidence and DAW points from Evidence + optional fixes."""
    fx = _norm_fixes(fixes)
    # Gather explicit constraints from fixes
    pin_ones = [float(f["t"]) for f in fx if f["kind"] in ("one", "downbeat", "bar")]
    pin_beats = [float(f["t"]) for f in fx if f["kind"] == "beat"]
    user_free = [(float(f["start"]), float(f["end"])) for f in fx if f["kind"] == "free"]
    meter_fixes = [f for f in fx if f["kind"] == "meter"]
    scale_fixes = [f for f in fx if f["kind"] == "scale"]
    bpm_fixes = [f for f in fx if f["kind"] == "bpm"]
    tap_fixes = [f for f in fx if f["kind"] == "taps" and len(f.get("times") or []) >= 2]
    for tf in tap_fixes:
        ts = sorted(float(x) for x in tf["times"])
        pin_beats.extend(ts)
        if tf.get("first_is_one"):
            pin_ones.append(ts[0])
    all_pins = sorted(set(pin_ones + pin_beats))
    extra_meters = [(int(f["num"]), int(f["den"])) for f in meter_fixes]

    # Automatic silence / held-chord gaps (never override ranges with user pins)
    auto_gaps = _no_hit_gaps(ev)
    closed = list(user_free)
    free_meta = [(a, b, "marked free") for a, b in user_free]
    for a, b, reason in auto_gaps:
        if any(a - 0.2 <= p <= b + 0.2 for p in all_pins):
            continue
        closed.append((a, b))
        if reason != "trailing silence":
            free_meta.append((a, b, reason))

    # Automatic rubato / arhythmic free-time stretches
    P_full = np.arange(max(8, int(round(w["pmin"] * FPS))), int(round(w["pmax"] * FPS)) + 1)
    if not bpm_fixes and not tap_fixes:
        for a, b, reason in _free_rubato_ranges(ev, P_full, w, auto_gaps, all_pins):
            if any(a - 0.2 <= p <= b + 0.2 for p in all_pins):
                continue
            closed.append((a, b))
            free_meta.append((a, b, reason))

    # Optional period bias for --bpm or taps
    period_bias = None
    if bpm_fixes or tap_fixes:
        def _pb(T, P):
            bias = np.zeros((T, len(P)))
            sec = P / FPS
            for bf in bpm_fixes:
                target = 60.0 / float(bf["bpm"])
                ia = max(0, int(round(float(bf.get("start", 0.0)) * FPS)))
                iz = min(T, int(round(float(bf.get("end", ev.dur)) * FPS)))
                bias[ia:iz] += -1.5 * (np.log2(sec / target) / 0.25) ** 2
            for tf in tap_fixes:
                ts = sorted(float(x) for x in tf["times"])
                med = float(np.median(np.diff(ts)))
                if med > 0.05:
                    ia = max(0, int(round((ts[0] - 0.5) * FPS)))
                    iz = min(T, int(round((ts[-1] + 0.5) * FPS)))
                    bias[ia:iz] += -2.0 * (np.log2(sec / med) / 0.20) ** 2
            return bias
        period_bias = _pb

    # If a global or range scale fix is requested, obtain baseline period to shift relative to it
    base_per_map = None
    if scale_fixes:
        base_chains = pulse(ev, w=w, pins=all_pins, closed=closed, period_bias=period_bias)
        base_per_map = []
        for ch in base_chains:
            if len(ch) >= 3:
                br = bars(ev, ch, w=w)
                s = br["s"] / FPS
                K = br["K"]
                for i in range(len(s)):
                    k = K[br["kind"][i]]
                    base_per_map.append((float(s[i]), float(br["per"][i] * k.per)))
        # If global half/double pushes beat period outside normal pulse range, adjust pulse directly
        chains = pulse(ev, w=w, pins=all_pins, closed=closed, period_bias=period_bias)
    else:
        chains = pulse(ev, w=w, pins=all_pins, closed=closed, period_bias=period_bias)

    # Trim silent/unplayed chain edges and drop tiny noise fragments
    clean_chains = []
    for ch in chains:
        ch = _trim_chain_edges(ev, ch, pins=all_pins)
        if len(ch) >= 3 or any(any(abs(f / FPS - p) < 0.12 for p in all_pins) for f in ch):
            if len(ch) >= 2:
                clean_chains.append(ch)
    if not clean_chains and chains:
        clean_chains = [max(chains, key=len)]

    # Build bar-level constraints callback for fixes
    def make_fixed():
        if not (pin_ones or pin_beats or meter_fixes or scale_fixes or bpm_fixes):
            return None

        def _fixed(s, K, off, per):
            n, S = len(s), off[-1]
            adj = np.zeros((n, S))
            st_sec = s / FPS
            for t in pin_ones:
                if st_sec[0] - 0.2 <= t <= st_sec[-1] + 0.2:
                    idx = int(np.argmin(np.abs(st_sec - t)))
                    adj[idx, :] -= 50.0
                    for j, kj in enumerate(K):
                        adj[idx, off[j]] += 50.0
            for t in pin_beats:
                if st_sec[0] - 0.2 <= t <= st_sec[-1] + 0.2:
                    idx = int(np.argmin(np.abs(st_sec - t)))
                    adj[idx, :] -= 30.0
                    for j, kj in enumerate(K):
                        for q in range(0, kj.n, kj.per):
                            adj[idx, off[j] + q] += 30.0
            for mf in meter_fixes:
                a = float(mf.get("start", 0.0))
                b = float(mf.get("end", ev.dur))
                num, den = int(mf["num"]), int(mf["den"])
                mask = (st_sec >= a - 1e-3) & (st_sec <= b + 1e-3)
                if mask.any():
                    for j, kj in enumerate(K):
                        if (kj.num, kj.den) != (num, den):
                            adj[mask, off[j]:off[j + 1]] -= 40.0
            for sf in scale_fixes:
                a = float(sf.get("start", 0.0))
                b = float(sf.get("end", ev.dur))
                fac = float(sf["factor"])  # 2.0 = double speed (half beat length), 0.5 = half speed (double beat length)
                mask = (st_sec >= a - 1e-3) & (st_sec <= b + 1e-3)
                if mask.any() and base_per_map:
                    bt_arr = np.array([x[0] for x in base_per_map])
                    bp_arr = np.array([x[1] for x in base_per_map])
                    target_beat = np.interp(st_sec, bt_arr, bp_arr) / fac
                    for j, kj in enumerate(K):
                        cand_beat = per * kj.per
                        err = np.abs(np.log2(np.maximum(cand_beat, 0.05) / np.maximum(target_beat, 0.05)))
                        adj[mask, off[j]:off[j + 1]] += -25.0 * (err[mask, None] ** 2)
            for bf in bpm_fixes:
                a = float(bf.get("start", 0.0))
                b = float(bf.get("end", ev.dur))
                target_beat = 60.0 / float(bf["bpm"])
                mask = (st_sec >= a - 1e-3) & (st_sec <= b + 1e-3)
                if mask.any():
                    for j, kj in enumerate(K):
                        cand_beat = per * kj.per
                        err = np.abs(np.log2(np.maximum(cand_beat, 0.05) / target_beat))
                        adj[mask, off[j]:off[j + 1]] += -20.0 * (err[mask, None] ** 2)
            return adj

        return _fixed

    fixed_fn = make_fixed()
    _, _, pk_arr, _, ct_arr = _comb_raw(ev, P_full, w)

    # Solve bars for each chain and assemble beats + bars
    raw_beats = []
    raw_bars = []
    alternatives = []
    bar_idx = 0

    for ci, ch in enumerate(clean_chains):
        res = bars(ev, ch, w=w, first=(ci == 0), fixed=fixed_fn, extra_meters=extra_meters)
        s = res["s"] / FPS
        K = res["K"]
        kinds_i, pos_i = res["kind"], res["pos"]
        # Collect beat steps in this chain
        c_beats = []
        for i in range(len(s)):
            k = K[kinds_i[i]]
            if pos_i[i] % k.per != 0:
                continue
            t_raw = float(s[i])
            # Check if close to an explicit pin
            pin_match = None
            for pt in all_pins:
                if abs(t_raw - pt) <= 0.09:
                    pin_match = pt
                    break
            if pin_match is not None:
                t_snap, on_hit, strength, pinned = pin_match, True, 1.0, True
            else:
                t_snap, on_hit, strength = _snap_fine(ev, t_raw)
                pinned = False
            pk_val = float(np.interp(t_snap, ct_arr, pk_arr)) if len(ct_arr) else 0.5
            sure = 1.0 if pinned else _beat_sure(ev, res, i, int(kinds_i[i]), on_hit, strength, pk_val)
            is_one = (pos_i[i] == 0)
            b_sure, b_alt, b_margin = (1.0 if (pinned and any(abs(t_snap - po) < 0.09 for po in pin_ones)) else None, None, 0.0)
            if is_one and b_sure is None:
                b_sure, b_alt, b_margin = _bar_sure_and_alt(res, i, int(kinds_i[i]))
            c_beats.append(dict(
                t=t_snap, t_raw=t_raw, step=i, k=k, k_idx=int(kinds_i[i]), pos=int(pos_i[i]),
                beat_in_bar=(int(pos_i[i]) // k.per) + 1, is_one=is_one,
                on_hit=bool(on_hit), pinned=bool(pinned), sure=round(sure, 3),
                bar_sure=round(b_sure, 3) if b_sure is not None else None,
                bar_alt=b_alt,
            ))
        if not c_beats:
            continue
        # Ease unpinned beat times gently against neighbours
        eased = _ease_beats([b["t"] for b in c_beats], [b["on_hit"] for b in c_beats], [b["pinned"] for b in c_beats])
        for b, et in zip(c_beats, eased):
            b["t"] = round(float(et), 4)

        # Group chain beats into pickup (if leading partial bar) + full bars
        first_one = next((j for j, b in enumerate(c_beats) if b["is_one"]), None)
        if first_one is not None and first_one > 0:
            pk_beats = c_beats[:first_one]
            k0 = pk_beats[0]["k"]
            bar_idx += 1
            dur_pk = max(0.05, c_beats[first_one]["t"] - pk_beats[0]["t"])
            bpm_pk = 60.0 * _quarter_len(k0.num, k0.den) * len(pk_beats) / dur_pk
            raw_bars.append(dict(
                index=bar_idx, start=pk_beats[0]["t"], end=c_beats[first_one]["t"],
                num=k0.num, den=k0.den, bpm=round(float(np.clip(bpm_pk, 20.0, 400.0)), 2),
                sure=round(float(np.mean([b["sure"] for b in pk_beats])), 3),
                kind="pickup", style=k0.style, resolution="bar", runner_up=None,
                _beats=pk_beats,
            ))
            for b in pk_beats:
                b["bar"] = bar_idx
        start_j = first_one if first_one is not None else 0
        one_positions = [j for j in range(start_j, len(c_beats)) if c_beats[j]["is_one"]]
        if not one_positions:
            one_positions = [0]
        for idx_o, j0 in enumerate(one_positions):
            j1 = one_positions[idx_o + 1] if idx_o + 1 < len(one_positions) else len(c_beats)
            bb = c_beats[j0:j1]
            k = bb[0]["k"]
            t_start = bb[0]["t"]
            if idx_o + 1 < len(one_positions):
                t_end = c_beats[j1]["t"]
                n_beats = j1 - j0
            else:
                iv = float(np.median(np.diff([b["t"] for b in c_beats[max(0, j0 - 4):j1]]))) if j1 - max(0, j0 - 4) > 1 else 0.5
                t_end = round(bb[-1]["t"] + iv, 4)
                n_beats = len(bb)
            dur_bar = max(0.08, t_end - t_start)
            bpm_bar = 60.0 * _quarter_len(k.num, k.den) * n_beats / dur_bar
            bar_idx += 1
            bsure = bb[0]["bar_sure"] if bb[0]["bar_sure"] is not None else float(np.mean([b["sure"] for b in bb]))
            # Blend bar-line margin with mean beat sureness
            bsure = round(float(np.clip(0.55 * bsure + 0.45 * float(np.mean([b["sure"] for b in bb])), 0.1, 1.0)), 3)
            if bb[0]["pinned"] and any(abs(t_start - po) < 0.09 for po in pin_ones):
                bsure = 1.0
            bar_entry = dict(
                index=bar_idx, start=t_start, end=t_end, num=k.num, den=k.den,
                bpm=round(float(np.clip(bpm_bar, 20.0, 400.0)), 2),
                sure=bsure, kind="bar", style=k.style, resolution="bar",
                runner_up=bb[0]["bar_alt"] if bsure < 0.72 else None,
                _beats=bb,
            )
            if bsure < 0.65 and bb[0]["bar_alt"]:
                alternatives.append(dict(bar=bar_idx, t=t_start, current=f"{k.num}/{k.den}", alternative=bb[0]["bar_alt"], sure=bsure))
            for b in bb:
                b["bar"] = bar_idx
            raw_bars.append(bar_entry)
        raw_beats.extend(c_beats)

    # Ensure every explicit user pin is present in beats (and pin_ones in bars) even if outside a chain
    for pt in sorted(all_pins):
        if not any(abs(b["t"] - pt) < 0.05 for b in raw_beats):
            is_one = any(abs(pt - po) < 0.05 for po in pin_ones)
            raw_beats.append(dict(t=round(pt, 4), beat_in_bar=1, is_one=is_one, on_hit=True, pinned=True, sure=1.0, bar=0))
    raw_beats.sort(key=lambda b: b["t"])
    # Deduplicate overlapping beats at chain boundaries (keep pinned or higher-confidence beat)
    dedup = []
    for b in raw_beats:
        if dedup and abs(b["t"] - dedup[-1]["t"]) < 0.08:
            if b["pinned"] or (not dedup[-1]["pinned"] and b["sure"] > dedup[-1]["sure"]):
                dedup[-1] = b
        else:
            dedup.append(b)
    raw_beats = dedup

    # Merge overlapping free ranges and also record gaps between separate chains
    all_free = list(free_meta)
    for a_ch, b_ch in zip(clean_chains[:-1], clean_chains[1:]):
        ta = float(a_ch[-1]) / FPS + 0.35
        tb = float(b_ch[0]) / FPS - 0.35
        if tb - ta >= 1.5:
            seg_loud = ev.loud[int(ta * FPS): int(tb * FPS)]
            reason = "silence" if (len(seg_loud) and float(np.median(seg_loud)) < -38.0) else "free time"
            all_free.append((ta, tb, reason))
    all_free.sort(key=lambda x: x[0])
    merged_free = []
    for a, b, reason in all_free:
        a, b = max(0.0, round(a, 3)), min(round(ev.dur, 3), round(b, 3))
        if b - a < 0.5:
            continue
        if merged_free and a <= merged_free[-1]["end"] + 0.4:
            merged_free[-1]["end"] = max(merged_free[-1]["end"], b)
        else:
            merged_free.append(dict(start=a, end=b, reason=reason))

    # Drop any stray unpinned beats sitting strictly inside a free-time range
    if merged_free:
        raw_beats = [b for b in raw_beats if b["pinned"] or not any(f["start"] + 0.08 < b["t"] < f["end"] - 0.08 for f in merged_free)]

    # Decide per-bar vs per-beat resolution
    for i, bar in enumerate(raw_bars):
        if bar["kind"] == "bar":
            prev_bpm = raw_bars[i - 1]["bpm"] if i > 0 else bar["bpm"]
            next_bpm = raw_bars[i + 1]["bpm"] if i + 1 < len(raw_bars) else bar["bpm"]
            bar["resolution"] = _bar_resolution(bar.get("_beats", []), bar["bpm"], prev_bpm, next_bpm)

    # Check fixed-grid steadiness
    steady, exact_bpm, resid_ms = _check_steady(raw_beats, merged_free)
    if steady and exact_bpm is not None:
        # When the entire song sits on one exact fixed grid (even across a drumless synth breakdown),
        # fill any skipped interior beats on that exact grid and drop spurious breakdown free-time flags.
        P_exact = 60.0 / exact_bpm
        t_arr = np.array([b["t"] for b in raw_beats], dtype=float)
        on_arr = np.array([b["on_hit"] for b in raw_beats], dtype=bool)
        tu = t_arr[on_arr] if on_arr.sum() >= 8 else t_arr
        t0 = float(tu[0])
        ku = np.round((tu - t0) / P_exact)
        t0 = float(np.median(tu - ku * P_exact))
        k_min, k_max = int(round((t_arr[0] - t0) / P_exact)), int(round((t_arr[-1] - t0) / P_exact))
        have_k = {int(round((b["t"] - t0) / P_exact)): b for b in raw_beats}
        filled_beats = []
        real_only = [b for b in raw_bars if b["kind"] == "bar"]
        if real_only:
            # Use the majority meter and majority downbeat phase across all detected bars (immune to a leading bar hiccup)
            m_pairs = [(b["num"], b["den"]) for b in real_only]
            ref_num, ref_den = max(set(m_pairs), key=m_pairs.count)
            same_m = [b for b in real_only if (b["num"], b["den"]) == (ref_num, ref_den)]
            bpb_grid = max(1, ref_num // 3) if (ref_den == 8 and ref_num % 3 == 0) else max(1, ref_num)
            phases = [int(round((b["start"] - t0) / P_exact)) % bpb_grid for b in same_m]
            best_ph = max(set(phases), key=phases.count)
            first_k = int(round((same_m[0]["start"] - t0) / P_exact))
            bar0_k = first_k + ((best_ph - first_k) % bpb_grid)
            while bar0_k - bpb_grid >= k_min:
                bar0_k -= bpb_grid
        else:
            ref_num, ref_den, bpb_grid, bar0_k = 4, 4, 4, k_min
        for k in range(k_min, k_max + 1):
            if k in have_k:
                filled_beats.append(have_k[k])
            else:
                b_in_bar = ((k - bar0_k) % bpb_grid) + 1
                filled_beats.append(dict(
                    t=round(t0 + k * P_exact, 4), beat_in_bar=b_in_bar, is_one=(b_in_bar == 1),
                    on_hit=False, pinned=False, sure=0.88, bar=0,
                ))
        if len(filled_beats) > len(raw_beats):
            raw_beats = filled_beats
            merged_free = []
            # Rebuild clean steady bars aligned to bar0_k
            new_bars = []
            b_idx = 0
            for k in range(bar0_k, k_max + 1, bpb_grid):
                b_idx += 1
                bs = round(t0 + k * P_exact, 4)
                be = round(t0 + (k + bpb_grid) * P_exact, 4)
                new_bars.append(dict(
                    index=b_idx, start=bs, end=be, num=ref_num, den=ref_den,
                    bpm=exact_bpm, sure=0.95, kind="bar", style="steady",
                    resolution="steady", runner_up=None,
                ))
            for b in raw_beats:
                k = int(round((b["t"] - t0) / P_exact))
                b["bar"] = max(1, (k - bar0_k) // bpb_grid + 1) if k >= bar0_k else 0
            raw_bars = new_bars
        else:
            for bar in raw_bars:
                bar["bpm"] = exact_bpm
                bar["resolution"] = "steady"

    # Build public beats, bars (with free ranges interleaved), meters, tempo curve, reasons
    out_beats = [dict(t=b["t"], bar=b.get("bar", 0), beat=b["beat_in_bar"], sure=b["sure"],
                      on_hit=b["on_hit"], pinned=b["pinned"]) for b in raw_beats]
    out_bars = []
    for bar in raw_bars:
        out_bars.append({k: v for k, v in bar.items() if k != "_beats"})
    # Interleave free ranges as kind="free" entries in bars (expected by tempo_truth.flat)
    for f in merged_free:
        out_bars.append(dict(index=0, start=f["start"], end=f["end"], num=0, den=0, bpm=0.0,
                             sure=0.9, kind="free", style="free", resolution="hold", runner_up=None,
                             reason=f["reason"]))
    out_bars.sort(key=lambda x: x["start"])

    # Summarise meter sections
    meters = []
    for b in out_bars:
        if b["kind"] == "bar":
            if not meters or (meters[-1]["num"], meters[-1]["den"]) != (b["num"], b["den"]):
                meters.append(dict(start=b["start"], bar=b["index"], num=b["num"], den=b["den"], sure=b["sure"]))

    bar_bpms = [b["bpm"] for b in out_bars if b["kind"] == "bar"]
    med_bpm = exact_bpm if (steady and exact_bpm is not None) else (round(float(np.median(bar_bpms)), 2) if bar_bpms else 0.0)
    lo_bpm = round(float(min(bar_bpms)), 2) if bar_bpms else med_bpm
    hi_bpm = round(float(max(bar_bpms)), 2) if bar_bpms else med_bpm
    wander_pct = 0.0 if steady else (round(float((np.percentile(bar_bpms, 95) - np.percentile(bar_bpms, 5)) / max(med_bpm, 1.0) * 100.0), 2) if len(bar_bpms) >= 2 else 0.0)

    n_beat_res = sum(1 for b in out_bars if b["kind"] == "bar" and b["resolution"] == "beat")
    n_real_bars = sum(1 for b in out_bars if b["kind"] == "bar")
    overall_res = "steady" if steady else ("beat" if n_real_bars and n_beat_res >= 0.4 * n_real_bars else ("mixed" if n_beat_res else "bar"))

    daw_points = _build_daw_points(out_beats, out_bars, steady, exact_bpm)
    tempo_curve = [dict(t=b["start"], bpm=b["bpm"], resolution=b["resolution"]) for b in out_bars if b["kind"] == "bar"]

    # Plain-English reasons
    reasons = []
    if steady:
        reasons.append(f"Fixed grid at {med_bpm:.2f} BPM (90% of hits within {resid_ms:.1f} ms of a single steady tempo).")
    elif bar_bpms:
        reasons.append(f"Human timing around {med_bpm:.1f} BPM (bars range {lo_bpm:.1f}–{hi_bpm:.1f} BPM, wander {wander_pct:.1f}%).")
    if overall_res == "beat":
        reasons.append("Per-beat tempo points chosen because hits are crisp and tempo moves within bars.")
    elif overall_res == "mixed":
        reasons.append(f"Per-bar tempo on steady stretches and per-beat on {n_beat_res} moving bar(s).")
    elif overall_res == "bar":
        reasons.append("Per-bar tempo points chosen to keep the feel inside each bar natural.")
    if meters:
        if len(meters) == 1:
            reasons.append(f"Meter: {meters[0]['num']}/{meters[0]['den']}.")
        else:
            m_txt = ", ".join(f"{m['num']}/{m['den']} at bar {m['bar']}" for m in meters[:5])
            reasons.append(f"Meter changes detected: {m_txt}.")
    if merged_free:
        reasons.append(f"{len(merged_free)} free-time or silent passage(s) detected; tempo held with no invented beats.")
    unsure_bars = [b["index"] for b in out_bars if b["kind"] == "bar" and b["sure"] < 0.65]
    if unsure_bars:
        reasons.append(f"{len(unsure_bars)} bar(s) have low confidence (check with --click or pin a bar line).")

    mean_beat_sure = round(float(np.mean([b["sure"] for b in out_beats])), 3) if out_beats else 0.0
    mean_bar_sure = round(float(np.mean([b["sure"] for b in out_bars if b["kind"] == "bar"])), 3) if n_real_bars else 0.0

    return dict(
        version=SCHEMA_VERSION,
        duration=round(float(ev.dur), 4),
        bpm=med_bpm,
        bpm_lo=lo_bpm,
        bpm_hi=hi_bpm,
        wander_pct=wander_pct,
        steady=bool(steady),
        resolution=overall_res,
        beats=out_beats,
        bars=out_bars,
        meters=meters,
        free=merged_free,
        confidence=dict(beats=mean_beat_sure, bars=mean_bar_sure, unsure_bars=unsure_bars),
        tempo_curve=tempo_curve,
        daw_points=daw_points,
        alternatives=alternatives[:12],
        reasons=reasons,
        tracks=[dict(name=n, weight=wt) for n, wt in ev.names],
    )


def analyse(path, fixes=None, guide=None, separate=False):
    """Analyse one audio file (or a list of (name, mono, start) tracks) -> versioned tempo-map dict."""
    if isinstance(path, (list, tuple)):
        ev = TE.from_tracks(path, guide=guide)
    else:
        ev = _evidence_for_file(path, separate=separate)
    return solve(ev, fixes=fixes)


def _evidence_for_file(path, separate=False):
    """Build Evidence for a single file, optionally using separated stems for measurement only."""
    if separate:
        stems = _try_separate_stems(path)
        if stems:
            return TE.from_tracks(stems)
    return TE.evidence(path)


def _try_separate_stems(path):
    """Optionally separate stems purely for measuring tempo when a separation tool is installed. Never touches the song."""
    import shutil
    import subprocess
    import tempfile
    demucs = shutil.which("demucs")
    if not demucs:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="hypnomix-tempo-sep-") as td:
            r = subprocess.run([demucs, "-n", "htdemucs", "--two-stems=drums", "-o", td, str(path)],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
            if r.returncode != 0:
                return None
            out = []
            for wav in sorted(Path(td).rglob("*.wav")):
                y, _ = TE.read_mono(wav)
                out.append((wav.stem, y, 0.0))
            return out if len(out) >= 2 else None
    except Exception:
        return None


def is_steady(result):
    """True when the tempo map sits on one fixed grid (no human drift or tempo changes)."""
    return bool((result or {}).get("steady", False))


def first_file(path, quick=False, callback=None):
    """Summary for dropping a first audio file into an empty project:
      tempo, meter, bar1_s, steady, map (full result when quick=False).
    When `quick=True`, reads a representative window (~45 s) in ~1 s for an immediate answer;
    when `callback` is given, calls `callback(quick_summary)` first, then returns the full exact summary."""
    def _pack(r, is_quick):
        real_bars = [b for b in r["bars"] if b["kind"] == "bar"]
        bar1 = real_bars[0]["start"] if real_bars else (r["beats"][0]["t"] if r["beats"] else 0.0)
        m = (real_bars[0]["num"], real_bars[0]["den"]) if real_bars else (4, 4)
        return dict(
            version=SCHEMA_VERSION,
            file=str(path),
            quick=bool(is_quick),
            bpm=r["bpm"],
            meter=list(m),
            bar1_s=round(float(bar1), 4),
            steady=is_steady(r),
            mode="steady" if is_steady(r) else "follow",
            confidence=r["confidence"],
            reasons=r["reasons"],
            map=r,
        )

    if quick or callback is not None:
        ev_q = TE.evidence(path, start=0.0, seconds=45.0)
        q_res = _pack(solve(ev_q), is_quick=True)
        if quick and callback is None:
            return q_res
        if callback is not None:
            callback(q_res)
    ev_full = TE.evidence(path)
    return _pack(solve(ev_full), is_quick=False)
