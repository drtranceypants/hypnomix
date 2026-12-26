"""Is this take the instrument that was asked for, on the beat and in key? A light check with numpy and scipy only.

The stem separator (htdemucs) answers the first question best, but it is an optional download. So this check learned from
the separator's answers: a very small network looks at 48 frequency bands of a take, 23 times a second, with half a second
around each moment, and says how the energy is shared between drums, bass, guitar, keys and the rest. `ai_judge.npz` holds
its numbers. How it was taught, and how often it agrees with the separator: docs/plans/ai-arranger.md.
"""
from __future__ import annotations

import functools
import math
from pathlib import Path

import numpy as np

SR = 48000
NAMES = ("drums", "bass", "guitar", "keys", "rest")
SIZE, HOP, N_BANDS = 4096, 2048, 48
AROUND = (-6, -3, -2, -1, 0, 1, 2, 3, 6)                   # the moments one answer looks at, in steps of HOP
MODEL = Path(__file__).with_name("ai_judge.npz")
_EPS = 1e-9


@functools.lru_cache(maxsize=1)
def _bank():
    """Triangles from 30 Hz to 16 kHz, each a fixed step higher than the one before."""
    f = np.fft.rfftfreq(SIZE, 1.0 / SR)
    edge, step = 30.0 * (16000 / 30.0) ** (np.arange(N_BANDS + 1) / N_BANDS), (16000 / 30.0) ** (1.0 / N_BANDS)
    out = np.zeros((N_BANDS, len(f)))
    for i in range(N_BANDS):
        mid, wide = edge[i] * step ** 0.5, max(edge[i + 1] * step ** 0.5 - edge[i] / step ** 0.5, 2.0 * SR / SIZE)
        out[i] = np.maximum(0.0, 1.0 - np.abs(f - mid) / (wide / 2.0))
    return out


def bands(y, sr=SR):
    """The energy of every band at every step: (moments, 48)."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    if sr != SR:
        from scipy.signal import resample_poly
        g = math.gcd(int(sr), SR)
        m = resample_poly(m, SR // g, int(sr) // g)
    n = len(m) // HOP
    m = np.concatenate([np.zeros(HOP // 2), m, np.zeros(SIZE)])
    fr = np.lib.stride_tricks.sliding_window_view(m, SIZE)[::HOP][:n]
    return (np.abs(np.fft.rfft(fr * np.hanning(SIZE), axis=1)) ** 2) @ _bank().T


def view(b):
    """What the network sees of those bands. How loud the take is makes no difference."""
    x = np.log10(b / (np.percentile(b.sum(1), 95) + 1e-12) + 1e-6) / 2.0 + 1.0
    at = np.clip(np.arange(len(x))[:, None] + np.array(AROUND), 0, len(x) - 1)
    return x[at].reshape(len(x), -1).astype(np.float32)


@functools.lru_cache(maxsize=1)
def _net():
    with np.load(MODEL) as z:
        return tuple(z[k].astype(np.float32) for k in ("w1", "b1", "w2", "b2"))


def shares(y, sr=SR):
    """{"drums", "bass", "guitar", "keys", "rest"}: the estimated shares of the energy (sum 1), or None for silence."""
    b = bands(y, sr)
    if len(b) < 8 or float(b.sum()) < 1e-9:
        return None
    w1, b1, w2, b2 = _net()
    z = np.maximum(0.0, view(b) @ w1.T + b1) @ w2.T + b2
    q = np.exp(z - z.max(axis=1, keepdims=True))
    q = (q / q.sum(axis=1, keepdims=True) * b.sum(1)[:, None]).sum(0)
    return dict(zip(NAMES, (float(k) for k in q / q.sum())))


# ---------------------------------------------------------------- the whole check of a take

# which shares count for a part; whatever is not drums, bass or guitar is "keys" or "rest" to the separator
KIND = {"drums": ("drums",), "percussion": ("drums",), "bass": ("bass",), "guitar": ("guitar",)}
OTHER = ("keys", "rest")
ENOUGH = {"drums": 0.65, "percussion": 0.65, "bass": 0.70, "guitar": 0.65}
ENOUGH_OTHER = 0.65
ON_BEAT = 0.30                    # how alike the hits of the take and of what it was asked to play must be (1 = the same)
LATE_S = 0.06                     # a take that is early or late by up to this much is moved into place
IN_KEY = 0.80                     # the share of its notes that belong to the key, or a little less than the guide has:
KEY_LESS = 0.08                   # the overtones of a bass or a guitar are not all in the key
GAP_S = 1.5                       # silence this much longer than the part's own longest rest
WHY = {"instrument": "other instruments in it", "beat": "off the beat", "key": "out of key", "gap": "silent for part of it",
       "silent": "silence", "broken": "broken sound"}


def share_of(y, part, sr=SR):
    """How much of this take is the part that was asked for, 0 to 1."""
    est = shares(y, sr)
    return sum(est[k] for k in KIND.get(part, OTHER)) if est else 0.0


def _smooth(o, k=5):
    return np.convolve(o, np.ones(k) / k, "same")


def beat_match(y, guide, hop_s=0.005):
    """(how alike the hits of two takes are, from -1 to 1, and how late the first one is in seconds)."""
    from hypnomix.app.ai_guide import onsets
    a, b = _smooth(onsets(y)), _smooth(onsets(guide))
    n, k = min(len(a), len(b)), int(LATE_S / hop_s)
    if n < 4 * k:
        return 0.0, 0.0
    best = (-1.0, 0)
    for lag in range(-k, k + 1):
        u, v = a[max(0, lag):n + min(0, lag)], b[max(0, -lag):n - max(0, lag)]
        u, v = u - u.mean(), v - v.mean()
        c = float((u * v).sum() / (math.sqrt(float((u * u).sum() * (v * v).sum())) + _EPS))
        if c > best[0] + 1e-9:
            best = (c, lag)
    return best[0], best[1] * hop_s


def longest_gap(y, sr=SR):
    """The longest stretch in seconds that is 40 dB under the take's own loud moments."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    k = int(sr * 0.05)
    n = len(m) // k
    if not n:
        return 0.0
    e = np.sqrt((m[:n * k].reshape(n, k) ** 2).mean(1))
    low = e < 0.01 * (np.percentile(e, 95) + _EPS)
    best = run = 0
    for q in low:
        run = run + 1 if q else 0
        best = max(best, run)
    return best * 0.05


def check(y, part, guide, key, sr=SR):
    """What is wrong with this take, and the numbers behind it. `y` and `guide` start at the same moment.

    {"why": None or a key of WHY, "score": higher is better, "late_s", "instrument", "beat", "key", "gap_s"}"""
    from hypnomix.app import ai_arranger as A
    out = {"why": None, "score": 0.0, "late_s": 0.0, "instrument": None, "beat": None, "key": None, "gap_s": 0.0}
    bad = A._sound(y)
    if bad:
        return dict(out, why=bad)
    if part == "fx":                                                 # a sweep has no beat, no key and no stem
        return out
    mine = share_of(y, part, sr)
    out["instrument"] = round(mine, 3)
    c, late = beat_match(y, guide)
    out["beat"], out["late_s"] = round(c, 3), late
    out["gap_s"] = round(max(0.0, longest_gap(y, sr) - longest_gap(guide, sr)), 2)
    least = IN_KEY
    if part not in A.NOISE_EXEMPT and key and A._scale(key):
        v, g, scale = A._pitches(y, sr), A._pitches(guide, sr), A._scale(key)
        if v is not None:
            out["key"] = round(float(v[scale].sum()), 3)
        if g is not None:
            least = min(IN_KEY, float(g[scale].sum()) - KEY_LESS)
    if mine < ENOUGH.get(part, ENOUGH_OTHER):
        out["why"] = "instrument"
    elif c < ON_BEAT:
        out["why"] = "beat"
    elif out["key"] is not None and out["key"] < least:
        out["why"] = "key"
    elif out["gap_s"] > GAP_S:
        out["why"] = "gap"
    out["score"] = round(mine + 0.5 * c + 0.5 * (out["key"] if out["key"] is not None else 1.0), 3)
    return out
