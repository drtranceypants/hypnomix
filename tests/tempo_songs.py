"""Songs played by made-up people, with the exact beats known: the truth the tempo map is measured against.

Everything is made here from a seed: no downloads, no recordings. A song is a list of parts (Sec). The band drifts (a
slow random walk), pushes into choruses, drags in fills, and every player sits a little off the beat in their own way.
The instruments are simple synthesis with real attacks, some bleed between the microphones and a small room.

  song = make("verse_chorus", seed=3)      -> Song
  Song.audio (frames x channels), .sr, .beats, .bars [(start, end, num, den)], .free [(start, end)], .stems

What counts as a beat, everywhere in the tempo map: the quarter note in x/4, the dotted quarter in 6/8, 9/8 and 12/8, the
eighth note in every other x/8 (5/8, 7/8). `python -m tests.tempo_truth` measures a beat finder on these songs.
"""
import math
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import butter, fftconvolve, sosfilt

SR = 32000
VERSION = 3          # part of the cache's file names: raise it when a song sounds different


@dataclass
class Sec:
    bars: int = 8
    meter: tuple = (4, 4)
    bpm: float = 100.0
    bpm_end: float = None          # a gradual change over the section
    drums: str = None
    bass: str = None
    gtr: str = None
    piano: str = None
    pad: bool = False
    vox: bool = False
    synth: str = None
    dyn: float = 0.8
    last: tuple = None             # the last bar has another meter (a 2/4 bar before a chorus)
    fill: bool = True
    hold: float = 0.0              # seconds the last beat's chord is held after the section (a fermata)
    free: float = 0.0              # not bars at all: seconds without a pulse
    what: str = "chords"           # what sounds in free time: chords, noodle, silence
    pickup: int = 0                # beats played before the first bar line
    count: bool = False            # stick clicks only


@dataclass
class Song:
    name: str
    sr: int
    audio: np.ndarray
    beats: np.ndarray
    bars: list
    free: list
    kind: str = "drums"
    stems: dict = field(default_factory=dict)

    @property
    def lines(self):
        """Every bar line, with the line that closes the last bar when it was played."""
        return np.array([b[0] for b in self.bars])


def beat_len(num, den):
    """Quarter notes in one beat (see above)."""
    if den == 8:
        return 1.5 if num in (6, 9, 12) else 0.5
    return 4.0 / den


# ------------------------------------------------------------------ sounds
def _env(n, a, d):
    t = np.arange(n) / SR
    e = np.exp(-t / d)
    k = max(1, int(a * SR))
    e[:k] *= np.linspace(0, 1, k) ** 1.5 if k > 1 else 1
    return e


def _bp(x, lo, hi):
    return sosfilt(butter(2, [lo, min(hi, SR * 0.48)], "band", fs=SR, output="sos"), x)


class Sounds:
    def __init__(self, seed, electronic=False):
        self.r = np.random.default_rng(seed)
        self.c, self.e = {}, electronic
        r = self.r
        self.kf, self.kd = r.uniform(44, 62), r.uniform(0.09, 0.2)
        self.sf, self.sd = r.uniform(165, 230), r.uniform(0.06, 0.14)
        self.met = r.uniform(3000, 9500, 9)

    def get(self, what, p=0, dur=0.3):
        """A sound from the cache (three takes of each, so that no two hits in a row are the same)."""
        k = (what, p, round(dur, 1), int(self.r.integers(3)))
        if k not in self.c:
            self.c[k] = getattr(self, "_" + what)(p, max(0.1, round(dur, 1))).astype(np.float32)
        return self.c[k]

    def _kick(self, p, d):
        n = int(0.45 * SR); t = np.arange(n) / SR
        f = self.kf + 110 * np.exp(-t * 45)
        x = np.sin(2 * np.pi * np.cumsum(f) / SR) * _env(n, 0.002, self.kd)
        return x + 0.25 * _bp(self.r.standard_normal(n), 1500, 5000) * np.exp(-t * 300)

    def _snare(self, p, d):
        n = int(0.4 * SR); t = np.arange(n) / SR
        x = 0.5 * np.sin(2 * np.pi * self.sf * t) * np.exp(-t * 25) + 0.3 * np.sin(2 * np.pi * self.sf * 1.83 * t) * np.exp(-t * 35)
        return x + 0.8 * _bp(self.r.standard_normal(n), 900, 9000) * _env(n, 0.001, self.sd)

    def _rim(self, p, d):
        n = int(0.12 * SR); t = np.arange(n) / SR
        return (np.sin(2 * np.pi * 1700 * t) + 0.6 * np.sin(2 * np.pi * 2650 * t)) * np.exp(-t * 90) * 0.5

    def _stick(self, p, d):
        n = int(0.08 * SR); t = np.arange(n) / SR
        return (np.sin(2 * np.pi * 2400 * t) + 0.5 * np.sin(2 * np.pi * 3900 * t)) * np.exp(-t * 130) * 0.6

    def _metal(self, n, d, a=0.001):
        t = np.arange(n) / SR
        x = sum(np.sign(np.sin(2 * np.pi * f * t + i)) for i, f in enumerate(self.met)) / 9 + 0.8 * self.r.standard_normal(n)
        return _bp(x, 5500, 15000) * _env(n, a, d)

    def _hat(self, p, d):
        return self._metal(int(0.12 * SR), 0.022) * 0.5

    def _open(self, p, d):
        return self._metal(int(0.6 * SR), 0.16) * 0.5

    def _ride(self, p, d):
        n = int(0.8 * SR); t = np.arange(n) / SR
        ping = sum(np.sin(2 * np.pi * f * t) for f in self.met[:4] * 0.45) * np.exp(-t * 12) * 0.12
        return self._metal(n, 0.25) * 0.22 + ping

    def _crash(self, p, d):
        return self._metal(int(2.0 * SR), 0.6, 0.004) * 0.8

    def _tom(self, p, d):
        n = int(0.5 * SR); t = np.arange(n) / SR
        return np.sin(2 * np.pi * np.cumsum(p + 40 * np.exp(-t * 30)) / SR) * _env(n, 0.002, 0.16) + 0.1 * _bp(self.r.standard_normal(n), 800, 4000) * np.exp(-t * 80)

    def _brush(self, p, d):            # a tap with the brush: soft, slow
        n = int(0.25 * SR)
        return _bp(self.r.standard_normal(n), 1500, 8000) * _env(n, 0.012, 0.05) * 0.5

    def _sweep(self, p, d):            # the brush going round the skin
        n = int(d * SR)
        return _bp(self.r.standard_normal(n), 1200, 6000) * np.sin(np.pi * np.linspace(0, 1, n)) ** 1.5 * 0.16

    def _tone(self, f, n, parts, decay, inh=0.0):
        t = np.arange(n) / SR
        x = np.zeros(n)
        for k, a in enumerate(parts, 1):
            fk = f * k * math.sqrt(1 + inh * k * k)
            if fk > SR * 0.45:
                break
            x += a * np.sin(2 * np.pi * fk * t + self.r.uniform(0, 6)) * np.exp(-t * k ** 0.7 / decay)
        return x

    @staticmethod
    def hz(p):
        return 440.0 * 2 ** ((p - 69) / 12)

    def _end(self, x, d, rel=0.05):
        n = int(d * SR)
        if n < len(x):
            x = x[: n + int(rel * SR)].copy()
            k = min(len(x), int(rel * SR))
            x[-k:] *= np.linspace(1, 0, k)
        return x

    def _bass(self, p, d):
        n = int((d + 0.1) * SR); t = np.arange(n) / SR
        x = self._tone(self.hz(p), n, [1, 0.6, 0.4, 0.22, 0.14, 0.08], 0.9)
        x = x * _env(n, 0.006, 5) + 0.05 * _bp(self.r.standard_normal(n), 700, 3000) * np.exp(-t * 150)
        return self._end(x, d) * 0.7

    def _pluck(self, p, d):            # a plucked string (Karplus-Strong, done as one filter)
        from scipy.signal import lfilter
        n = int((d + 0.1) * SR)
        per = int(round(SR / self.hz(p)))
        ex = np.zeros(n)
        ex[:per] = np.convolve(self.r.uniform(-1, 1, per), [0.3, 0.4, 0.3], "same")
        a = np.zeros(per + 2)
        a[0], a[per], a[per + 1] = 1, -0.4985, -0.4985
        return self._end(lfilter([1], a, ex), d) * 0.45

    def _piano(self, p, d):
        n = int((d + 0.15) * SR); t = np.arange(n) / SR
        f = self.hz(p)
        x = self._tone(f, n, [1, 0.55, 0.35, 0.25, 0.16, 0.1, 0.07, 0.05], 2.2 * (220 / f) ** 0.4, 2e-4)
        x = x * _env(n, 0.003, 6) + 0.05 * _bp(self.r.standard_normal(n), 300, 2500) * np.exp(-t * 70)
        return self._end(x, d, 0.12) * 0.4

    def _padv(self, p, d):
        n = int((d + 0.4) * SR); t = np.arange(n) / SR
        x = sum(self._tone(self.hz(p) * dt, n, [1, 0.5, 0.33, 0.2, 0.12], 60) for dt in (0.997, 1.003))
        return self._end(x * np.minimum(1, t / 0.25), d, 0.35) * 0.14

    def _vox(self, p, d):
        n = int((d + 0.1) * SR); t = np.arange(n) / SR
        f = self.hz(p) * (1 + 0.006 * np.sin(2 * np.pi * 5.3 * t) * np.minimum(1, t * 4)) * (1 - 0.03 * np.exp(-t * 25))
        ph = 2 * np.pi * np.cumsum(f) / SR
        x = sum(np.sin(k * ph) * a for k, a in enumerate((0.6, 1, 0.8, 0.35, 0.3, 0.3, 0.15, 0.1), 1))
        return self._end(x * np.minimum(1, t / 0.06), d, 0.08) * 0.22 + 0.0

    def _saw(self, p, d):
        n = int((d + 0.05) * SR)
        return self._end(self._tone(self.hz(p), n, [1 / k for k in range(1, 16)], 0.5) * _env(n, 0.002, 5), d, 0.02) * 0.3


# ------------------------------------------------------------------ what is played: [(quarter in the bar, sound, velocity)]
def _drum_bar(style, num, den, r, i, fill):
    Q = num * 4.0 / den
    ev = []
    A = lambda q, s, v: ev.append((q, s, v))
    eighths = np.arange(0, Q - 1e-6, 0.5)
    if style in ("rock", "half", "punk", "train", "halfhat"):
        for q in eighths if style != "halfhat" else np.arange(0, Q - 1e-6, 1.0):
            A(q, "hat", 0.75 if q % 1 == 0 else 0.45)
        back = {"half": (2,), "punk": tuple(np.arange(0.5, Q, 1.0))}.get(style, (1, 3))
        for q in back:
            if q < Q:
                A(q, "snare", 0.95)
        kicks = {"half": [0] + ([1.5] if i % 2 else []), "punk": list(np.arange(0, Q, 1.0)),
                 "train": [0, 2]}.get(style, [[0, 2], [0, 2, 2.5], [0, 1.5, 2], [0, 2, 3.5]][(i % 2) + 2 * int(r.random() < 0.25)])
        for q in kicks:
            if q < Q:
                A(q, "kick", 1.0 if q == 0 else 0.85)
        if style == "train":
            for q in np.arange(0.25, Q, 0.25):
                A(q, "snare", 0.18)
    elif style == "funk":
        for q in np.arange(0, Q - 1e-6, 0.25):
            A(q, "hat", 0.7 if q % 1 == 0 else 0.45 if q % 0.5 == 0 else 0.3)
        for q in ([0, 0.75, 2.5] if i % 2 else [0, 1.75, 2.5, 3.75]):
            if q < Q:
                A(q, "kick", 0.95)
        for q in (1, 3):
            if q < Q:
                A(q, "snare", 0.95)
        for q in (1.75, 2.25):
            if q < Q and r.random() < 0.6:
                A(q, "snare", 0.2)
    elif style in ("swing", "shuffle"):
        hh = "ride" if style == "swing" else "hat"
        for b in np.arange(0, Q - 1e-6, 1.0):
            A(b, hh, 0.75)
            if style == "shuffle" or b % 2 == 1:
                A(b + 2 / 3, hh, 0.5)
        for b in (1, 3):
            if b < Q:
                A(b, "hat" if style == "swing" else "snare", 0.6 if style == "swing" else 0.95)
        if style == "swing":
            for b in np.arange(0, Q, 1.0):
                A(b, "kick", 0.25)
            if r.random() < 0.5:
                A(r.choice([1 + 2 / 3, 2 + 2 / 3, 3 + 2 / 3]), "snare", 0.35)
        else:
            A(0, "kick", 1)
            A(2, "kick", 0.9)
            if i % 2:
                A(1 + 2 / 3, "kick", 0.6)
    elif style == "brushes":
        for b in np.arange(0, Q - 1e-6, 1.0):
            A(b, "sweep", 0.7)
            if b % 2 == 1:
                A(b, "brush", 0.9)
                if r.random() < 0.6:
                    A(b + 2 / 3, "brush", 0.4)
        A(0, "kick", 0.35)
        if Q > 2:
            A(2, "kick", 0.25)
    elif style == "waltz":
        A(0, "kick", 1)
        for b in (1, 2):
            A(b, "snare" if b == 2 else "rim", 0.6)
        for q in eighths:
            A(q, "hat", 0.65 if q % 1 == 0 else 0.35)
    elif style == "waltzride":
        A(0, "kick", 0.7)
        for b in (0, 1, 2):
            A(b, "ride", 0.8 if b == 0 else 0.6)
        A(1, "hat", 0.4), A(2, "hat", 0.4)
        A(1 + 2 / 3, "ride", 0.4)
    elif style == "six":
        for q in eighths:
            A(q, "hat", 0.75 if q % 1.5 == 0 else 0.45)
        for d in np.arange(0, Q - 1e-6, 3.0):
            A(d, "kick", 1), A(d + 1.5, "snare", 0.95)
            if i % 2:
                A(d + 2.5, "kick", 0.6)
    elif style == "seven":
        for q in eighths:
            A(q, "hat", 0.7 if q in (0, 1, 2) else 0.42)
        A(0, "kick", 1), A(1, "snare", 0.9), A(2, "kick", 0.85), A(3, "snare", 0.75)
    elif style == "five":
        for q in eighths:
            A(q, "ride" if i % 8 > 3 else "hat", 0.7 if q % 1 == 0 else 0.4)
        A(0, "kick", 1), A(1.5, "kick", 0.6), A(1, "snare", 0.85), A(3, "kick", 0.85), A(4, "snare", 0.9)
    elif style == "onedrop":
        for q in eighths:
            A(q, "hat", 0.45 if q % 1 == 0 else 0.7)
        A(2, "kick", 1), A(2, "rim", 0.9)
    elif style == "house":
        for b in np.arange(0, Q, 1.0):
            A(b, "kick", 1), A(b + 0.5, "open", 0.6)
            if b % 2 == 1:
                A(b, "snare", 0.7)
        for q in np.arange(0, Q, 0.25):
            A(q, "hat", 0.25)
    elif style == "break":
        for q in eighths:
            A(q, "hat", 0.6)
        for q in (0, 2.5):
            A(q, "kick", 1)
        for q in (1, 3):
            A(q, "snare", 1)
        for q in (1.75, 2.25, 3.75):
            A(q, "snare", 0.3)
    elif style == "soft":
        A(0, "kick", 0.5)
        for b in np.arange(0, Q, 1.0):
            A(b, "hat", 0.3)
        if Q > 2:
            A(2, "rim", 0.45)
    if fill and style not in ("brushes", "house", "soft"):
        cut = Q - (1.0 if Q <= 3 or r.random() < 0.5 else 2.0)
        ev = [e for e in ev if e[0] < cut - 1e-6]
        step = 0.5 / 1.5 if style in ("swing", "shuffle", "waltzride") else 0.25
        toms = np.linspace(190, 90, max(1, int(round((Q - cut) / step))))
        for k, p in enumerate(toms):
            if r.random() < 0.85 or k == 0:
                ev.append((cut + k * step, "snare" if k % 4 == 0 else ("tom", float(round(p, -1))), 0.6 + 0.3 * k / len(toms)))
    return ev


KEYS = [(0, 5, 7, 9), (0, 7, 9, 5), (9, 5, 0, 7), (0, 4, 5, 7), (2, 7, 0, 9)]


def _chord(root, minor):
    return [root, root + (3 if minor else 4), root + 7]


def _strums(style, num, den, r, i):
    """[(quarter, down?, velocity)] of the strumming hand."""
    Q = num * 4.0 / den
    if den == 8 and num % 3 == 0:
        return [(q, True if (q / 0.5) % 3 != 1 else False, 0.95 if q % 1.5 == 0 else 0.5) for q in np.arange(0, Q - 1e-6, 0.5)]
    if style == "folk":
        pat = [(0, 1, 1), (1, 1, .7), (1.5, 0, .5), (2.5, 0, .6), (3, 1, .75), (3.5, 0, .5)]
    elif style == "eight":
        pat = [(q, q % 1 == 0, 0.95 if q % 2 == 0 else .75 if q % 1 == 0 else .5) for q in np.arange(0, Q, .5)]
    elif style == "off":
        pat = [(q + .5, 0, .8) for q in np.arange(0, Q, 1.)]
    elif style == "swing4":
        pat = [(q, 1, 0.6 if q % 2 == 0 else .85) for q in np.arange(0, Q, 1.)]
    elif style == "waltz":
        pat = [(0, 1, 1), (1, 1, .6), (1.5, 0, .4), (2, 1, .6), (2.5, 0, .4)]
    else:
        pat = [(0, 1, 1), (1, 1, .6), (2, 1, .85), (3, 1, .6), (3.5, 0, .5)]
    return [(q, d, v) for q, d, v in pat if q < Q - 1e-6 and (r.random() > 0.06 or q == 0)]


class Band:
    """Turns sections into notes and beats."""

    def __init__(self, name, secs, seed, drift=0.006, jitter=0.008, kind="drums", rubato=0.0, steady=False, lead=0.4,
                 electronic=False, mix="plain", push=0.012, tail=1.5):
        self.name, self.kind, self.mix = name, kind, mix
        r = self.r = np.random.default_rng(seed)
        self.snd = Sounds(seed + 1, electronic)
        self.steady, self.jit, self.drift, self.rub, self.push = steady, 0 if steady else jitter, drift, rubato, push
        self.notes = {k: [] for k in ("drums", "bass", "gtr", "piano", "pad", "vox", "synth")}
        self.feel = {k: 0.0 if steady else float(r.uniform(-0.012, 0.014)) for k in self.notes}
        self.feel["drums"] = 0.0 if steady else float(r.uniform(-0.004, 0.004))
        self.prog = KEYS[int(r.integers(len(KEYS)))]
        self.key = int(r.integers(40, 48))
        self.t, self.walk = lead, 0.0
        self.beats, self.bars, self.free = [], [], []
        self.nb = 0
        for i, s in enumerate(secs):
            self._sec(s, i, i + 1 < len(secs), secs[i + 1] if i + 1 < len(secs) else None)
        self.dur = self.t + tail

    # ---- time
    def _beat(self, spb):
        """The length of the next beat: the tempo asked for, times the band's own drift."""
        if self.steady:
            return spb
        self.walk = 0.93 * self.walk + self.r.normal(0, self.drift)
        return spb * math.exp(self.walk)

    def add(self, part, t, sound, p, dur, v):
        f = 0.0 if self.steady else self.feel[part] + self.r.normal(0, self.jit)
        self.notes[part].append((max(0.0, t + f), sound, p, dur, v))

    def _strike(self, t, chord, part, dur, v, down=True, spread=None):
        tones = [chord[0], chord[0] + 7, chord[0] + 12, chord[1] + 12, chord[2] + 12, chord[0] + 24]
        if not down:
            tones = tones[:1:-1]
        gap = (spread if spread is not None else self.r.uniform(0.003, 0.009))
        t0 = t - gap * len(tones) * 0.3
        f = 0.0 if self.steady else self.feel[part] + self.r.normal(0, self.jit)
        for k, p in enumerate(tones):
            self.notes[part].append((max(0.0, t0 + f + k * gap), "pluck", p, dur, v * self.r.uniform(0.75, 1)))

    def _sec(self, s, idx, more, nxt):
        r = self.r
        if s.free:
            a = self.t
            self._free(s)
            self.free.append((a, self.t))
            return
        if s.pickup:
            spb = 60 / s.bpm * beat_len(*s.meter)
            for k in range(s.pickup):
                d = self._beat(spb)
                self.beats.append(self.t)
                p = self.key + 24 + [7, 9, 11, 12][-s.pickup:][k]
                part = "vox" if s.vox else "piano" if s.piano else "gtr"
                self.add(part, self.t, {"vox": "vox", "piano": "piano", "gtr": "pluck"}[part], p, d * 0.95, 0.9)
                if s.drums:
                    self.add("drums", self.t, "snare", 0, 0.3, 0.5 + 0.2 * k)
                self.t += d
        total = sum((s.last if s.last and i == s.bars - 1 else s.meter)[0] for i in range(s.bars))
        done = 0
        for i in range(s.bars):
            num, den = s.last if s.last and i == s.bars - 1 else s.meter
            fill = s.fill and more and i == s.bars - 1 and s.bars > 2 and not s.count and not s.hold
            L = beat_len(num, den)
            nb = int(round(num * 4.0 / den / L))
            edge = [self.t]
            phrase = math.sin(2 * math.pi * (i % 4) / 4) if self.rub else 0
            for b in range(nb):
                x = (done + (b + 0.5) * num / nb) / total
                bpm = s.bpm + ((s.bpm_end or s.bpm) - s.bpm) * x
                k = 1.0
                if not self.steady:
                    if fill and b >= nb / 2:
                        k *= 1 + self.push * r.uniform(0.3, 1.2)
                    if self.rub:
                        k *= math.exp(self.rub * (0.5 * phrase + 0.6 * ((b + 1) / nb) ** 2 * (i % 4 == 3) + r.normal(0, 0.35)))
                edge.append(edge[-1] + self._beat(60.0 / bpm * L) * k)
            done += num
            self._bar(s, num, den, np.array(edge), L, i, fill, idx)
            self.beats += edge[:-1]
            self.bars.append((edge[0], edge[-1], num, den))
            self.t = edge[-1]
            self.nb += 1
        if s.hold:
            a = self.t                                             # the chord on this bar line is held
            self.beats.append(a)
            self.bars.append((a, a + s.hold, *s.meter))
            c = _chord(self.key + self.prog[0], False)
            if s.gtr or not s.piano:
                self._strike(a, c, "gtr", s.hold, 0.95)
            if s.piano:
                for p in c + [c[0] - 12, c[0] + 12]:
                    self.add("piano", a, "piano", p + 12, s.hold, 0.9)
            if s.bass:
                self.add("bass", a, "bass", c[0] - 12, s.hold, 0.9)
            if s.drums:
                self.add("drums", a, "crash", 0, 2, 0.7), self.add("drums", a, "kick", 0, 0.4, 1)
            self.t = a + s.hold
            self.free.append((a + 60 / s.bpm, self.t))
        elif not more:                                             # the last hit of the song, on a bar line
            if s.drums or s.gtr or s.piano or s.bass:
                self.beats.append(self.t)
                self.bars.append((self.t, self.t + 1, *s.meter))
                c = _chord(self.key + self.prog[0], False)
                if s.drums:
                    self.add("drums", self.t, "kick", 0, 0.4, 1), self.add("drums", self.t, "crash", 0, 2, 0.6)
                if s.gtr:
                    self._strike(self.t, c, "gtr", 1.4, 0.9)
                if s.piano:
                    for p in c:
                        self.add("piano", self.t, "piano", p + 12, 1.4, 0.9)
                if s.bass:
                    self.add("bass", self.t, "bass", c[0] - 12, 1.3, 0.9)

    def _bar(self, s, num, den, edge, L, i, fill, idx):
        r, v = self.r, s.dyn
        Q = num * 4.0 / den
        at = lambda q: float(np.interp(q / L, np.arange(len(edge)), edge)) if q <= Q else float(edge[-1] + (q - Q) / L * (edge[-1] - edge[-2]))
        if s.count:
            for b in range(len(edge) - 1):
                self.add("drums", float(edge[b]), "stick", 0, 0.1, 0.8)
            return
        deg = self.prog[self.nb % 4]
        root = self.key + deg
        c = _chord(root, deg in (2, 4, 9))
        if s.drums:
            for q, snd, vel in _drum_bar(s.drums, num, den, r, i, fill):
                p = 0
                if isinstance(snd, tuple):
                    snd, p = snd
                ln = (at(q + 1) - at(q)) * 0.95 if snd == "sweep" else 0.3
                self.add("drums", at(q), snd, p, ln, vel * (0.75 + 0.25 * v) * r.uniform(0.85, 1.1))
            if i == 0 and s.dyn > 0.75 and s.drums not in ("brushes", "soft", "house"):
                self.add("drums", at(0), "crash", 0, 2, 0.6)
        if s.bass:
            pats = {"root8": [(q, 0) for q in np.arange(0, Q, .5)], "root4": [(q, 0) for q in np.arange(0, Q, 1.)],
                    "walk": [(q, [0, 4, 7, 9, 10][int(q) % 5]) for q in np.arange(0, Q, 1.)],
                    "long": [(0, 0)] + ([(2, 7)] if Q > 3 else []), "sync": [(0, 0), (1.5, 0), (2.5, 7), (3.5, 10)],
                    "dots": [(q, 0 if q % 3 == 0 else 7) for q in np.arange(0, Q, 1.5)],
                    "ones": [(0, 0)]}
            seq = [(q, o) for q, o in pats[s.bass] if q < Q - 1e-6]
            for k, (q, o) in enumerate(seq):
                e = seq[k + 1][0] if k + 1 < len(seq) else Q
                self.add("bass", at(q), "bass", root - 12 + o, max(0.1, (at(e) - at(q)) * 0.9), v * (1 if q == 0 else 0.8))
        if s.gtr == "pick":                                          # finger picking: a bass note, then single strings
            step = 0.5
            tones = [c[0], c[2], c[0] + 12, c[1] + 12, c[2] + 12, c[1] + 12, c[0] + 12, c[2]]
            for k, q in enumerate(np.arange(0, Q - 1e-6, step)):
                bass = q % (1.5 if den == 8 and num % 3 == 0 else 2) == 0
                self.add("gtr", at(q), "pluck", tones[k % 8] if not bass else c[0] if q == 0 else c[2] - 12, 0.9, v * (1 if bass else 0.6))
        elif s.gtr:
            st = _strums(s.gtr, num, den, r, i)
            for k, (q, d, vel) in enumerate(st):
                e = st[k + 1][0] if k + 1 < len(st) else Q
                self._strike(at(q), c, "gtr", min(1.8, max(0.1, at(e) - at(q)) * (0.5 if s.gtr in ("off", "swing4") else 1)), v * vel, bool(d))
        if s.piano:
            if s.piano == "ballad":                                  # left hand on 1 (and 3), right hand in eighths
                for q in np.arange(0, Q - 1e-6, 2.0 if den == 4 and num != 3 else Q):
                    self.add("piano", at(q), "piano", c[0] - 12, 1.8, v)
                for k, q in enumerate(np.arange(0, Q - 1e-6, 0.5)):
                    self.add("piano", at(q), "piano", (c + [c[0] + 12])[[0, 2, 1, 2, 3, 2, 1, 2][k % 8]] + 12, 0.7, v * (0.75 if q % 1 == 0 else 0.5))
            elif s.piano == "waltz":
                self.add("piano", at(0), "piano", c[0] - 12, 0.9, v)
                for q in np.arange(1, Q - 1e-6, 1.0):
                    for p in c:
                        self.add("piano", at(q), "piano", p + 12, 0.4, v * 0.5)
            elif s.piano == "chords":
                for q in np.arange(0, Q - 1e-6, 1.0 if den == 4 else 1.5):
                    for p in c + ([c[0] - 12] if q == 0 else []):
                        self.add("piano", at(q), "piano", p + 12, 0.8, v * (0.9 if q == 0 else 0.6))
            elif s.piano == "comp":
                for q in (0.0, 1.5, 2 + 2 / 3) if r.random() < 0.5 else (1 + 2 / 3, 3.0):
                    if q < Q:
                        for p in c:
                            self.add("piano", at(q), "piano", p + 12, 0.35, v * 0.6)
            if s.piano in ("ballad", "waltz", "chords") and r.random() < 0.8:      # a tune on top
                for q in sorted(r.choice(np.arange(0, Q, 0.5), size=min(3, int(Q)), replace=False)):
                    self.add("piano", at(q), "piano", int(r.choice(c)) + 24, 0.8, v * 0.8)
        if s.pad:
            for p in c:
                self.add("pad", at(0), "padv", p + 12, at(Q) - at(0), 0.8)
        if s.synth:
            for q in np.arange(0, Q - 1e-6, 0.25 if s.synth == "arp" else 1.0):
                self.add("synth", at(q), "saw", c[int(q * 4) % 3] + 24, 0.12, 0.5)
            if s.synth == "stab":
                for q in (0.75, 1.5, 2.75):
                    for p in c:
                        self.add("synth", at(q), "saw", p + 12, 0.2, 0.7)
        if s.vox and i % 4 != 3:
            q = float(r.choice([0, 0.5, 0.5, 1]))
            while q < Q - 0.3:
                d = float(r.choice([0.5, 1, 1, 1.5]))
                self.add("vox", at(q) + r.normal(0.01, 0.018), "vox", int(r.choice(c)) + 24, max(0.15, at(min(Q, q + d)) - at(q) - 0.05), 0.85)
                q += d
        if i % 4 == 3 and not self.steady and r.random() < 0.25 and s.gtr == "folk":   # the next chord comes an eighth early
            n = self.key + self.prog[(self.nb + 1) % 4]
            self._strike(at(Q - 0.5), _chord(n, False), "gtr", 0.5, v)

    def _free(self, s):
        """Seconds without a pulse: chords when they come, single notes that hurry and wait, or nothing."""
        r, end = self.r, self.t + s.free
        t = self.t + 0.1
        part = "gtr" if s.gtr or not s.piano else "piano"
        while s.what != "silence" and t < end - 0.8:
            c = _chord(self.key + int(r.choice(self.prog)), False)
            if s.what == "chords":
                if part == "gtr":
                    self._strike(t, c, "gtr", 3.0, r.uniform(0.5, 0.9), spread=r.uniform(0.02, 0.07))
                else:
                    for p in c:
                        self.add("piano", t + r.uniform(0, 0.06), "piano", p + 12, 3.0, 0.7)
                t += float(r.uniform(1.2, 3.4))
            else:
                self.add(part, t, "pluck" if part == "gtr" else "piano", int(r.choice(c)) + 12 * int(r.integers(1, 3)), 1.5, r.uniform(0.4, 0.9))
                t += float(np.clip(r.lognormal(-1.0, 0.75), 0.09, 2.2))
        if s.pad and s.what != "silence":
            for p in _chord(self.key, False):
                self.add("pad", self.t, "padv", p + 12, s.free, 0.7)
        self.t = end

    # ---- sound
    def render(self):
        n = int(self.dur * SR)
        r, st = self.r, {}
        gain = dict(drums=0.62, bass=0.42, gtr=0.36, piano=0.5, pad=0.4, vox=0.6, synth=0.3)
        pan = dict(drums=0, bass=0, gtr=-0.5, piano=0.45, pad=0.2, vox=0, synth=0.4)
        rt = 0.02 if self.steady else r.uniform(0.18, 0.5)
        ir = r.standard_normal((int(min(1.2, rt * 3) * SR), 2)) * np.exp(-np.arange(int(min(1.2, rt * 3) * SR)) / SR / rt * 2.3)[:, None]
        ir /= np.sqrt((ir ** 2).sum(0))
        for part, notes in self.notes.items():
            if not notes:
                continue
            y = np.zeros(n + SR * 6, dtype=np.float32)
            for t, snd, p, d, v in notes:
                x = self.snd.get(snd, p, d)
                a = int(t * SR)
                if a < n:
                    y[a:a + len(x)] += (v * x)[: len(y) - a]
            st[part] = y[:n] * gain[part]
        if "drums" in st and not self.steady:                        # the drums are in everybody's microphone
            for k in ("gtr", "piano", "vox"):
                if k in st:
                    st[k] = st[k] + 0.06 * np.roll(st["drums"], int(0.006 * SR))
        mix = np.zeros((n, 2))
        for k, y in st.items():
            mix += y[:, None] * np.array([1 - max(0, pan[k]), 1 + min(0, pan[k])])
        wet = np.stack([fftconvolve(mix.mean(1), ir[:, c])[:n] for c in range(2)], 1)
        mix = mix + (0.03 if self.steady else 0.16) * wet
        mix += r.standard_normal(mix.shape) * 10 ** (-66 / 20)
        if self.mix == "loud":                                       # a finished, bright, limited record
            hi = sosfilt(butter(1, 3000, "high", fs=SR, output="sos"), mix, axis=0)
            mix = np.tanh(2.6 * (mix + 0.8 * hi) / (np.percentile(np.abs(mix), 99.5) + 1e-9)) * 0.89
        else:
            mix = mix / (np.abs(mix).max() + 1e-9) * 0.7
        return Song(self.name, SR, mix.astype(np.float32), np.array(self.beats), self.bars, self.free, self.kind, st)


# ------------------------------------------------------------------ the songs
def full(d="rock", **k):
    return dict(dict(drums=d, bass="root8", gtr="eight", vox=True), **k)


def cases():
    """{name: (kind, build(seed, rng) -> Band)}. kind: drums, mix, solo, control (the groups of the gate)."""
    S, C = Sec, {}

    def case(kind):
        def deco(f):
            C[f.__name__] = (kind, f)
            return f
        return deco

    def B(name, secs, seed, **k):
        return Band(name, secs, seed, kind=C[name][0], **k)

    # drums and a small band: the takes a drummer plays without a click
    @case("drums")
    def drift(s, r):
        t = r.uniform(84, 128)
        return B("drift", [S(12, bpm=t, drums="rock"), S(12, bpm=t * 1.02, drums="rock", bass="root8"), S(12, bpm=t, drums="funk", bass="sync")], s, drift=0.012)

    @case("drums")
    def drum_solo_take(s, r):
        t = r.uniform(90, 135)
        return B("drum_solo_take", [S(8, bpm=t, drums=d) for d in r.permutation(["rock", "funk", "train", "break"])], s, drift=0.01)

    @case("drums")
    def verse_chorus(s, r):
        a, b = r.uniform(84, 92), r.uniform(1.055, 1.085)
        v, c = S(8, bpm=a, drums="rock", bass="root4", gtr="folk", dyn=0.55), S(8, bpm=a * b, drums="rock", bass="root8", gtr="eight", dyn=1.0)
        return B("verse_chorus", [v, c, v, c, S(1, bpm=a * b * 0.96, drums="rock", bass="root4", gtr="folk", fill=False)], s)

    @case("drums")
    def accel_rit(s, r):
        t = r.uniform(88, 104)
        k = full(vox=False)
        return B("accel_rit", [S(8, bpm=t, **k), S(8, bpm=t, bpm_end=t * 1.32, **k), S(8, bpm=t * 1.32, **k), S(5, bpm=t * 1.3, bpm_end=t * 0.78, **k)], s)

    @case("drums")
    def fermata(s, r):
        t = r.uniform(80, 110)
        k = full("rock", gtr="folk", bass="root4")
        return B("fermata", [S(8, bpm=t, hold=r.uniform(4, 5.5), **k), S(10, bpm=t * r.uniform(0.95, 1.06), hold=6, **k)], s)

    @case("drums")
    def count_in(s, r):
        t = r.uniform(96, 150)
        return B("count_in", [S(1, bpm=t, count=True), S(12, bpm=t, **full("rock")), S(12, bpm=t * 1.02, **full("funk", bass="sync"))], s)

    @case("drums")
    def odd_bar(s, r):
        t = r.uniform(92, 124)
        v, c = S(8, bpm=t, last=(2, 4), **full("rock", bass="root4", gtr="folk")), S(8, bpm=t * 1.02, **full("rock"))
        return B("odd_bar", [v, c, v, c], s)

    @case("drums")
    def waltz(s, r):
        t = r.uniform(96, 150)
        return B("waltz", [S(16, (3, 4), t, drums="waltz", bass="ones", gtr="waltz"), S(16, (3, 4), t, drums="waltzride", bass="ones", piano="waltz", vox=True)], s)

    @case("drums")
    def six_eight(s, r):
        t = r.uniform(78, 110)          # quarter notes a minute: the dotted beat is two thirds of it
        return B("six_eight", [S(14, (6, 8), t, drums="six", bass="dots", gtr="folk"), S(14, (6, 8), t * 1.03, drums="six", bass="dots", gtr="folk", vox=True)], s)

    @case("drums")
    def seven_eight(s, r):
        t = r.uniform(105, 140)
        return B("seven_eight", [S(16, (7, 8), t, drums="seven", bass="root8"), S(16, (7, 8), t, drums="seven", bass="root8", synth="arp")], s, drift=0.005)

    @case("drums")
    def half_time_bridge(s, r):
        t = r.uniform(120, 144)
        k = full("rock")
        return B("half_time_bridge", [S(12, bpm=t, **k), S(8, bpm=t, **full("half", bass="long")), S(12, bpm=t * 1.01, **k)], s)

    @case("drums")
    def free_intro(s, r):
        t = r.uniform(86, 118)
        return B("free_intro", [S(free=r.uniform(12, 17), gtr="folk", what=str(r.choice(["chords", "noodle"]))), S(12, bpm=t, **full("rock")), S(12, bpm=t * 1.02, **full("rock"))], s)

    @case("drums")
    def stop_middle(s, r):
        t = r.uniform(90, 126)
        return B("stop_middle", [S(12, bpm=t, fill=False, **full("rock")), S(free=4.0 + r.uniform(0, .5), what="silence"), S(12, bpm=t * r.uniform(.96, 1.05), **full("rock"))], s)

    @case("drums")
    def brushes(s, r):
        t = r.uniform(76, 112)
        return B("brushes", [S(12, bpm=t, drums="brushes", bass="root4", gtr="swing4", dyn=0.5), S(12, bpm=t, drums="brushes", bass="walk", piano="comp", dyn=0.6)], s)

    @case("drums")
    def swing(s, r):
        t = r.uniform(116, 168)
        return B("swing", [S(16, bpm=t, drums="swing", bass="walk", piano="comp"), S(16, bpm=t * 1.02, drums="swing", bass="walk", gtr="swing4")], s)

    @case("drums")
    def shuffle(s, r):
        t = r.uniform(84, 124)
        return B("shuffle", [S(12, bpm=t, drums="shuffle", bass="root4", gtr="swing4"), S(12, bpm=t, drums="shuffle", bass="walk", piano="chords", vox=True)], s)

    @case("drums")
    def fast_trap(s, r):                # 170 to 190: half of it is a tempting wrong answer
        t = r.uniform(168, 188)
        return B("fast_trap", [S(20, bpm=t, drums="rock", bass="root8", gtr="eight"), S(20, bpm=t, drums="rock", bass="root8", gtr="eight", vox=True)], s)

    @case("drums")
    def slow_trap(s, r):                # 62 to 74, with sixteenths: twice is a tempting wrong answer
        t = r.uniform(62, 74)
        return B("slow_trap", [S(8, bpm=t, drums="funk", bass="long", piano="ballad"), S(8, bpm=t, drums="funk", bass="sync", piano="chords", vox=True)], s)

    # only in the set kept aside
    @case("drums")
    def five_four(s, r):
        t = r.uniform(120, 165)
        return B("five_four", [S(12, (5, 4), t, drums="five", bass="root4", piano="comp"), S(12, (5, 4), t, drums="five", bass="root4", gtr="off")], s)

    @case("drums")
    def one_drop(s, r):
        t = r.uniform(70, 84)
        return B("one_drop", [S(10, bpm=t, drums="onedrop", bass="sync", gtr="off"), S(10, bpm=t, drums="onedrop", bass="sync", gtr="off", vox=True)], s)

    # an electronic track on a fixed grid
    @case("control")
    def fixed_grid(s, r):
        t = float(r.integers(118, 141)) + float(r.choice([0, 0, 0.5]))
        return B("fixed_grid", [S(8, bpm=t, drums="house", fill=False), S(16, bpm=t, drums="house", synth="stab", bass="root8", pad=True, fill=False),
                                S(8, bpm=t, synth="arp", pad=True, fill=False), S(16, bpm=t, drums="house", synth="arp", bass="root8", fill=False)], s, steady=True, electronic=True, mix="loud")

    @case("control")
    def fixed_break(s, r):
        t = float(r.integers(84, 100))
        return B("fixed_break", [S(16, bpm=t, drums="break", bass="sync", pad=True, fill=False), S(16, bpm=t, drums="break", synth="stab", bass="long", fill=False)], s, steady=True, electronic=True, mix="loud")

    # finished mixes of whole songs
    @case("mix")
    def mix_song(s, r):
        a = r.uniform(82, 118)
        v = S(8, bpm=a, drums="rock", bass="root4", gtr="folk", vox=True, dyn=0.6)
        c = S(8, bpm=a * 1.05, drums="rock", bass="root8", gtr="eight", vox=True, pad=True, dyn=1)
        return B("mix_song", [S(4, bpm=a, gtr="folk", dyn=0.6), v, c, v, c, S(4, bpm=a, gtr="folk", piano="chords", hold=4)], s, mix="loud")

    @case("mix")
    def mix_odd(s, r):
        a = r.uniform(96, 126)
        v = S(8, bpm=a, drums="rock", bass="root8", gtr="folk", vox=True, last=(2, 4), dyn=0.7)
        c = S(8, bpm=a * 1.03, drums="rock", bass="root8", gtr="eight", vox=True, pad=True, dyn=1)
        return B("mix_odd", [S(4, bpm=a, piano="chords"), v, c, v, c], s, mix="loud")

    @case("mix")
    def mix_free(s, r):
        a = r.uniform(84, 112)
        return B("mix_free", [S(free=r.uniform(10, 14), piano="chords", pad=True), S(8, bpm=a, drums="rock", bass="root4", piano="ballad", vox=True),
                              S(8, bpm=a * 1.04, drums="rock", bass="root8", gtr="eight", pad=True, vox=True), S(free=4.2, what="silence"),
                              S(12, bpm=a * 1.02, drums="rock", bass="root8", gtr="eight", vox=True)], s, mix="loud")

    @case("mix")
    def mix_ballad(s, r):
        a = r.uniform(62, 78)
        return B("mix_ballad", [S(4, bpm=a, piano="ballad", dyn=0.5), S(8, bpm=a, piano="ballad", vox=True, pad=True, dyn=0.6),
                                S(8, bpm=a * 1.03, piano="ballad", drums="rock", bass="long", vox=True, pad=True, dyn=0.9),
                                S(4, bpm=a, bpm_end=a * 0.75, piano="ballad", vox=True, hold=5)], s, mix="loud", drift=0.012)

    @case("mix")
    def mix_waltz(s, r):
        a = r.uniform(94, 150)
        return B("mix_waltz", [S(8, (3, 4), a, piano="waltz", dyn=0.6), S(16, (3, 4), a, drums="waltz", bass="ones", piano="waltz", vox=True),
                               S(16, (3, 4), a * 1.04, drums="waltz", bass="ones", gtr="waltz", vox=True, pad=True)], s, mix="loud")

    @case("mix")
    def mix_six(s, r):
        a = r.uniform(80, 108)
        return B("mix_six", [S(4, (6, 8), a, gtr="pick"), S(12, (6, 8), a, drums="six", bass="dots", gtr="pick", vox=True),
                             S(12, (6, 8), a * 1.04, drums="six", bass="dots", gtr="folk", vox=True, pad=True)], s, mix="loud")

    @case("mix")
    def mix_pickup(s, r):
        a = r.uniform(94, 132)
        return B("mix_pickup", [S(8, bpm=a, pickup=int(r.integers(1, 4)), drums="rock", bass="root4", gtr="folk", vox=True),
                                S(8, bpm=a * 1.02, **full("rock")), S(8, bpm=a, **full("funk", bass="sync")), S(4, bpm=a, bpm_end=a * 0.8, **full("rock"))], s, mix="loud")

    @case("mix")
    def mix_meters(s, r):               # only in the set kept aside: 4/4 with a 3/4 part
        a = r.uniform(100, 130)
        return B("mix_meters", [S(12, bpm=a, **full("rock")), S(12, (3, 4), a, drums="waltz", bass="ones", gtr="waltz", vox=True), S(12, bpm=a, **full("rock"))], s, mix="loud")

    # one player alone
    @case("solo")
    def guitar_strum(s, r):
        a = r.uniform(84, 124)
        return B("guitar_strum", [S(12, bpm=a, gtr="folk"), S(12, bpm=a * 1.03, gtr="eight"), S(8, bpm=a, gtr="folk", hold=4)], s, drift=0.012)

    @case("solo")
    def guitar_pick(s, r):
        a = r.uniform(80, 116)
        return B("guitar_pick", [S(16, bpm=a, gtr="pick"), S(12, bpm=a * 0.97, gtr="pick")], s, drift=0.014, tail=2.5)

    @case("solo")
    def guitar_waltz(s, r):
        a = r.uniform(96, 144)
        return B("guitar_waltz", [S(16, (3, 4), a, gtr="waltz"), S(16, (3, 4), a, gtr="waltz")], s, drift=0.012)

    @case("solo")
    def piano_rubato(s, r):
        a = r.uniform(66, 88)
        return B("piano_rubato", [S(16, bpm=a, piano="ballad"), S(12, bpm=a * 1.06, piano="ballad"), S(4, bpm=a, bpm_end=a * 0.7, piano="ballad", hold=4)], s, rubato=0.11, drift=0.01)

    @case("solo")
    def piano_chords(s, r):
        a = r.uniform(76, 112)
        return B("piano_chords", [S(16, bpm=a, piano="chords"), S(12, bpm=a, piano="ballad")], s, rubato=0.05, drift=0.012)

    @case("solo")
    def piano_waltz(s, r):
        a = r.uniform(100, 140)
        return B("piano_waltz", [S(16, (3, 4), a, piano="waltz"), S(16, (3, 4), a * 1.04, piano="waltz")], s, rubato=0.06, drift=0.012)

    @case("solo")
    def no_drums(s, r):
        a = r.uniform(80, 112)
        return B("no_drums", [S(12, bpm=a, gtr="folk", bass="root4", vox=True), S(12, bpm=a * 1.03, gtr="eight", bass="root8", piano="chords", vox=True)], s, drift=0.012)

    return C


HELD_ONLY = ("five_four", "one_drop", "mix_meters")
DEV_SEEDS, HELD_SEEDS = (101, 102), (901, 902)


def make(name, seed=101):
    kind, f = cases()[name]
    return f(seed * 1000 + sum(ord(c) * (i + 1) for i, c in enumerate(name)) % 997, np.random.default_rng([seed, len(name), ord(name[0]), ord(name[-1])])).render()


def split(which):
    """[(name, seed)] of the songs to tune on ("dev") or of the ones kept aside ("held")."""
    if which == "dev":
        return [(n, s) for n in cases() if n not in HELD_ONLY for s in DEV_SEEDS]
    return [(n, s) for n in cases() for s in HELD_SEEDS]
