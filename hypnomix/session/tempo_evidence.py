"""What a recording says about its beat, worked out once: `evidence(path)` -> Evidence. Not a command.

Reading the audio is the slow part (a second or two for a song). Everything after it, tempo_solve.solve(evidence, fixes),
works on these few small curves alone, so a screen can solve again while somebody drags a bar line.

The curves, 100 a second (FPS):
  low, mid, high   how hard something starts in the lows (kick, bass), the middle (snare, chords, voice) and the top
  act              the three together, each measured against the loudest hits of the seconds around it, so a quiet
                   verse counts as much as the chorus and a silence counts as nothing
  loud             level in dB below the song's loudest second
and 20 a second: chroma (which notes sound) and bass (which note is lowest), for "the chord changes here".
"""
import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy import fft as sfft
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, percentile_filter
from scipy.signal import resample_poly

SR = 22050
HOP = 220
FPS = SR / HOP
FINE = 55                     # 2.5 ms: where exactly a hit starts
CHOP = 1102
CFPS = SR / CHOP
MAX_SECONDS = 3 * 3600        # longer than this is not a song


@dataclass
class Evidence:
    dur: float
    low: np.ndarray
    mid: np.ndarray
    high: np.ndarray
    act: np.ndarray
    fine: np.ndarray           # onset curve at SR / FINE, for placing beats
    loud: np.ndarray
    chroma: np.ndarray
    bass: np.ndarray
    names: list = field(default_factory=list)      # the tracks it was made of, with their weights
    memo: dict = field(default_factory=dict)       # tempo_solve keeps what does not depend on the fixes here


def read_mono(path, start=0.0, seconds=None):
    """(mono float32 at SR, length of the file in seconds). Read in blocks, so an hour of 96 kHz audio does not need its
    size in memory; a damaged file's NaN and infinite samples read as silence."""
    import soundfile as sf
    out = []
    with sf.SoundFile(str(path)) as f:
        sr, total = f.samplerate, f.frames
        if total / sr > MAX_SECONDS:
            raise ValueError("this file is longer than three hours: cut out the song first")
        if start:
            f.seek(int(min(total, start * sr)))
        left = total - f.tell() if seconds is None else int(min(total - f.tell(), seconds * sr))
        while left > 0:
            y = f.read(min(left, sr * 60), dtype="float32", always_2d=True)
            if not len(y):
                break
            left -= len(y)
            out.append(np.nan_to_num(y.mean(1), nan=0.0, posinf=0.0, neginf=0.0))
    y = np.concatenate(out) if out else np.zeros(0, np.float32)
    return to_sr(y, sr), total / float(sr)


def to_sr(y, sr):
    if sr == SR or not len(y):
        return y.astype(np.float32)
    g = int(np.gcd(int(sr), SR))
    return resample_poly(y, SR // g, int(sr) // g).astype(np.float32)


def _stft(y, n, hop, take=None):
    """|STFT| frames x bins (centred), in blocks; `take`: a matrix the bins are multiplied with straight away."""
    w = np.hanning(n + 1)[:-1].astype(np.float32)
    y = np.pad(y, (n // 2, n // 2))
    k = 1 + (len(y) - n) // hop
    v = np.lib.stride_tricks.sliding_window_view(y, n)[::hop][:k]
    out = []
    for a in range(0, k, 2048):
        s = np.abs(sfft.rfft(v[a:a + 2048] * w, axis=1)).astype(np.float32)
        out.append(s if take is None else s @ take)
    return np.concatenate(out)


def _bands(n, edges):
    """Triangles between neighbouring edges (Hz), as a bins x bands matrix."""
    f = np.arange(n // 2 + 1) * SR / n
    M = np.zeros((len(f), len(edges) - 2), np.float32)
    for k in range(len(edges) - 2):
        a, b, c = edges[k:k + 3]
        M[:, k] = np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, 1)
        if M[:, k].sum() == 0:
            M[int(np.argmin(np.abs(f - b))), k] = 1
        M[:, k] /= M[:, k].sum()
    return M


N = 1024
EDGES = np.concatenate([[25, 45], np.geomspace(70, 10500, 38)])
_M = _bands(N, EDGES)
_CENTRE = EDGES[1:-1]
LOW, MID, HIGH = _CENTRE < 115, (_CENTRE >= 115) & (_CENTRE < 3000), _CENTRE >= 3000


def _chroma_mats():
    f = np.arange(4096 // 2 + 1) * SR / 4096
    C, Bm = np.zeros((len(f), 12), np.float32), np.zeros((len(f), 12), np.float32)
    for i, x in enumerate(f):
        if 60 <= x <= 2200:
            p = 69 + 12 * np.log2(x / 440)
            k, d = int(round(p)), abs(p - round(p))
            v = np.exp(-0.5 * (d / 0.22) ** 2)
            if x >= 180:
                C[i, k % 12] += v
            if x <= 320:
                Bm[i, k % 12] += v
    return C, Bm


def _flux(X, lag=2):
    """How much louder each band got in the last `lag` frames; the maximum over neighbouring bands keeps vibrato out."""
    ref = maximum_filter1d(X, 3, axis=1)
    d = np.zeros_like(X)
    d[lag:] = np.maximum(0, X[lag:] - ref[:-lag])
    return d


def level(x, fps, win=6.0, floor=0.12):
    """The size of the strong hits around every moment (a smoothed high percentile), never under a share of the song's."""
    step = max(1, int(round(fps * 0.25)))
    n = len(x) // step
    if n < 1:
        return np.full(len(x), float(x.max()) + 1e-9 if len(x) else 1.0)
    pk = x[: n * step].reshape(n, step).max(1)
    loc = percentile_filter(pk, 75, size=max(3, int(win / 0.25)), mode="nearest")
    loc = gaussian_filter1d(loc, 4, mode="nearest")
    top = float(np.percentile(pk, 90)) + 1e-9
    loc = np.maximum(loc, floor * top)
    return np.interp(np.arange(len(x)), (np.arange(n) + 0.5) * step, loc)


def curves(y):
    """The onset curves of one track (mono at SR)."""
    X = _stft(y, N, HOP, _M)
    top = float(np.percentile(X.max(1), 99.5)) if len(X) else 0.0
    if top <= 1e-7:
        z = np.zeros(len(X), np.float32)
        return dict(low=z, mid=z, high=z, loud=np.full(len(X), -120.0, np.float32), power=z)
    L = np.log1p(X * (300.0 / top))                       # -50 dB below the top is where a sound starts to count
    F = _flux(L)
    p = (X ** 2).sum(1)
    sm = gaussian_filter1d(p, FPS * 0.1)
    return dict(low=F[:, LOW].mean(1), mid=F[:, MID].mean(1), high=F[:, HIGH].mean(1),
                loud=(10 * np.log10(sm / (sm.max() + 1e-20) + 1e-12)).astype(np.float32), power=p)


WEIGHT = dict(low=0.36, mid=0.40, high=0.24)


def combine(c):
    """act out of the three bands: each against its own strong hits nearby."""
    tot = 0.0
    top = {k: float(np.percentile(c[k], 97)) if len(c[k]) else 0 for k in WEIGHT}
    big = max(top.values()) + 1e-9
    w = {k: WEIGHT[k] * min(1.0, 3.0 * top[k] / big) for k in WEIGHT}     # a band with nothing in it has no say
    s = sum(w.values()) + 1e-9
    for k in WEIGHT:
        tot = tot + w[k] / s * np.minimum(1.6, c[k] / level(c[k], FPS))
    return np.minimum(1.5, tot / (np.percentile(level(tot, FPS), 50) + 1e-9)) if len(tot) else tot


def _fine(y):
    """Onset curve every 2.5 ms (short window), for the exact start of a hit."""
    X = _stft(y, 256, FINE, _bands(256, np.concatenate([[20], np.geomspace(100, 10000, 14)])))
    top = float(np.percentile(X.max(1), 99.5)) + 1e-9
    L = np.log1p(X * (300.0 / top))
    d = np.zeros(len(L), np.float32)
    d[2:] = np.maximum(0, L[2:] - L[:-2]).mean(1)
    return d


def from_mono(y, dur=None, names=()):
    if len(y) < SR // 5:
        raise ValueError("too short to follow a beat: is this file empty?")
    c = curves(y)
    if not np.any(c["mid"] > 0) and not np.any(c["low"] > 0) and not np.any(c["high"] > 0):
        raise ValueError("no hits found: is this file silent?")
    return _finish(c, _fine(y), y, len(y) / SR if dur is None else dur, list(names))


def _finish(c, fine, y, dur, names):
    n = len(c["low"])
    C, Bm = _chroma_mats()
    S = _stft(y, 4096, CHOP)
    S = np.minimum(S, np.percentile(S, 99.9) + 1e-12)
    ch, bs = np.sqrt(S @ C), np.sqrt(S @ Bm)
    return Evidence(dur=dur, low=(c["low"] / level(c["low"], FPS)).astype(np.float32), mid=(c["mid"] / level(c["mid"], FPS)).astype(np.float32),
                    high=(c["high"] / level(c["high"], FPS)).astype(np.float32), act=np.asarray(combine(c), np.float32), fine=fine,
                    loud=c["loud"][:n], chroma=ch.astype(np.float32), bass=bs.astype(np.float32), names=names)


def evidence(path, start=0.0, seconds=None):
    """Evidence of one audio file."""
    y, dur = read_mono(path, start, seconds)
    return from_mono(y, len(y) / SR if (start or seconds) else dur, [(Path(path).name, 1.0)])


# ------------------------------------------------------------------ a song in tracks
def rhythm_share(c):
    """How much rhythm a track carries, 0 to 1: sharp starts that come back at even distances. A pad or a voice scores low,
    drums and a strummed guitar high."""
    x_raw = c["low"] + c["mid"] + c["high"]
    if not len(x_raw) or x_raw.max() <= 0:
        return 0.0
    # Raw flux floor: a steady drone/pad has negligible spectral flux even if loud
    raw_hi = float(np.percentile(x_raw, 97))
    if raw_hi < 0.06:
        return 0.0
    raw_scale = float(np.clip((raw_hi - 0.06) / 0.35, 0.0, 1.0))
    x = np.minimum(1.5, x_raw / level(x_raw, FPS, floor=0.2))
    sharp = float(np.percentile(x, 97) - np.percentile(x, 50))
    z = x - x.mean()
    n = int(2 ** np.ceil(np.log2(2 * len(z))))
    f = sfft.rfft(z, n)
    ac = sfft.irfft(np.abs(f) ** 2, n)[: int(2.5 * FPS)]
    ac = ac / (ac[0] + 1e-9)
    even = float(np.clip(ac[int(0.25 * FPS):].max(), 0, 1)) if len(ac) > int(0.3 * FPS) else 0.0
    return float(raw_scale * np.clip(sharp, 0, 1) * (0.25 + 0.75 * even))


def from_tracks(tracks, guide=None):
    """Evidence of a song in several tracks: [(name, mono at SR, start second in the song)]. Every track is weighed by how
    much rhythm it carries; `guide` names the one track that leads (the others then only help with chords and bar lines)."""
    n = max(int(round(at * SR)) + len(y) for _, y, at in tracks)
    if n > MAX_SECONDS * SR:
        raise ValueError("this song is longer than three hours")
    rows, mix = [], np.zeros(n, np.float32)
    for name, y, at in tracks:
        z = np.zeros(n, np.float32)
        a = int(round(at * SR))
        z[a:a + len(y)] = y
        mix += z
        rows.append((name, z))
    parts = []
    for name, z in rows:
        c = curves(z)
        w = rhythm_share(c) * float(np.clip(0.3 + 0.7 * np.mean(c["loud"] > -35) * 1.5, 0, 1)) if c["power"].max() > 0 else 0.0
        parts.append([name, c, w, z])
    top = max(p[2] for p in parts)
    if top <= 0:
        raise ValueError("no hits found: are these tracks silent?")
    for p in parts:
        p[2] = p[2] / top
        if guide is not None:
            p[2] = 1.0 if p[0] == guide else 0.08 * p[2]
        elif p[2] < 0.15:
            p[2] = 0.0
    tot = sum(p[2] for p in parts)
    out = {}
    for k in ("low", "mid", "high"):
        out[k] = sum((p[2] / tot) * np.minimum(1.6, p[1][k] / level(p[1][k], FPS)) * _alive(p[1]) for p in parts if p[2] > 0)
    fine = 0.0
    for p in parts:
        if p[2] > 0:
            f = _fine(p[3])
            fine = fine + p[2] * f / (np.percentile(f, 99) + 1e-9)
    cm = curves(mix)
    out["loud"], out["power"] = cm["loud"], cm["power"]
    return _finish(out, np.asarray(fine, np.float32), mix, n / SR, [(p[0], round(float(p[2]), 2)) for p in parts])


def _alive(c):
    return np.clip((c["loud"] + 55) / 15, 0, 1)


def is_file(p):
    return p is not None and os.path.isfile(str(p))
