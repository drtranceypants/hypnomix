"""The guide of "Make a part": what the new instrument should play, written from the song and played on simple sounds.

Why it exists: ACE-Step's `lego` task, given the song to hear, played mostly the song's own instruments back (a "bass" that
was 63 % drums), and given silence it played the right instrument in its own time and often in another key. So the app
decides the notes and the time, and the model only turns them into a real instrument (ai_arranger._make_part).

    listen(song, grid, key)          the chords every half bar, and how far the players sit from the grid (the pocket)
    write(part, words, ...)          the notes: [(start, length, midi note or drum voice, strength)], in seconds
    play(part, notes, frames)        those notes as audio, on the app's own built-in sounds (daw_sounds)

The song itself is only measured. None of its audio goes to the model.
"""
from __future__ import annotations

import math
import re

import numpy as np

SR = 48000
CHORD_PARTS = ("guitar", "keyboard", "synth", "strings", "brass", "woodwinds")
DRUM_PARTS = ("drums", "percussion")
# lowest and highest note of each part, as midi notes
RANGES = {"bass": (28, 45), "guitar": (47, 71), "keyboard": (50, 74), "synth": (55, 81), "strings": (50, 79),
          "brass": (50, 72), "woodwinds": (65, 86)}
POCKET_MAX_S = 0.045              # a hit further than this from its slot belongs to another slot
MAJOR, MINOR = (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10)


class Grid:
    """Where the song's beats are. `times` are the seconds of the beats number `first`, `first` + 1, ... (from the page's
    tempo map); without them the beats run evenly at `bpm` from 0:00."""

    def __init__(self, bpm, per_bar=4.0, first=0, times=None):
        self.bpm = float(bpm or 120.0)
        self.per_bar = max(1.0, float(per_bar or 4.0))
        self.first = int(first)
        t = [float(x) for x in (times or [])]
        ok = len(t) >= 2 and all(math.isfinite(x) for x in t) and all(0.05 < b - a < 6.0 for a, b in zip(t, t[1:]))
        self.times = np.array(t) if ok else None
        if ok:
            self.bpm = 60.0 * (len(t) - 1) / (t[-1] - t[0])

    def sec(self, beat):
        if self.times is None:
            return beat * 60.0 / self.bpm
        x, t = beat - self.first, self.times
        if x <= 0:
            return t[0] + x * (t[1] - t[0])
        if x >= len(t) - 1:
            return t[-1] + (x - len(t) + 1) * (t[-1] - t[-2])
        i = int(x)
        return t[i] + (x - i) * (t[i + 1] - t[i])

    def beat(self, sec):
        if self.times is None:
            return sec * self.bpm / 60.0
        t = self.times
        if sec <= t[0]:
            return self.first + (sec - t[0]) / (t[1] - t[0])
        if sec >= t[-1]:
            return self.first + len(t) - 1 + (sec - t[-1]) / (t[-1] - t[-2])
        i = int(np.searchsorted(t, sec, side="right")) - 1
        return self.first + i + (sec - t[i]) / (t[i + 1] - t[i])


# ---------------------------------------------------------------- hearing the song

def onsets(y, sr=SR, hop_s=0.005):
    """How strongly something starts, every 5 ms. A start is marked where it is heard, not a window later."""
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    hop, size = max(1, int(round(sr * hop_s))), int(round(sr * 0.02))
    if m.shape[0] < size + hop:
        return np.zeros(1)
    m = np.concatenate([np.zeros(size // 2), m, np.zeros(size)])
    win, n = np.hanning(size), (m.shape[0] - size) // hop
    out, last = np.zeros(n), None
    frames = np.lib.stride_tricks.sliding_window_view(m, size)[::hop]
    for a in range(0, n, 2048):                          # in pieces: ten minutes at once would need gigabytes
        s = np.log1p(200.0 * np.abs(np.fft.rfft(frames[a:min(n, a + 2048)] * win, axis=1)) / size)
        prev = np.vstack([s[:1] if last is None else last, s[:-1]])
        out[a:a + s.shape[0]] = np.maximum(0.0, s - prev).sum(axis=1)
        last = s[-1:]
    return out


def peaks(o, hop_s=0.005, least=0.18):
    """The clear starts in an onset curve: [(seconds, strength)]."""
    top = float(np.percentile(o, 99.5)) if o.size else 0.0
    if top <= 1e-9:
        return []
    out = []
    for i in range(1, len(o) - 1):
        if o[i] >= least * top and o[i] >= o[i - 1] and o[i] > o[i + 1]:
            if out and i * hop_s - out[-1][0] < 0.04:
                if o[i] > out[-1][1]:
                    out[-1] = (i * hop_s, float(o[i]))
                continue
            out.append((i * hop_s, float(o[i])))
    return out


def pocket(y, start_s, grid, sr=SR):
    """How far the players sit from the grid: {sixteenth of the beat (0-3): seconds}, from the song's own hits, and the
    share of the hits that are near a sixteenth at all."""
    hits = peaks(onsets(y, sr))
    near = {0: [], 1: [], 2: [], 3: []}
    step = 15.0 / grid.bpm
    lim = min(POCKET_MAX_S, step * 0.4)
    for t, w in hits:
        b = grid.beat(start_s + t) * 4.0
        k = round(b)
        d = start_s + t - grid.sec(k / 4.0)
        if abs(d) <= lim:
            near[int(k) % 4].append(d)
    out = {k: (float(np.median(v)) if len(v) >= 4 else None) for k, v in near.items()}
    known = [v for v in out.values() if v is not None]
    base = float(np.median(known)) if known else 0.0
    n = sum(len(v) for v in near.values())
    return {k: (base if v is None else v) for k, v in out.items()}, (n / len(hits) if hits else None)


def _peaks_of(m, sr, lo, hi, size=8192):
    """The 12 notes between lo and hi Hz, C first (sum 1), or None."""
    if m.shape[0] < size:
        m = np.concatenate([m, np.zeros(size - m.shape[0])])
    f = np.fft.rfftfreq(size, 1.0 / sr)
    a, b = np.searchsorted(f, lo), np.searchsorted(f, hi)
    note = np.round(69 + 12 * np.log2(f[a:b] / 440.0)).astype(int) % 12
    win, total = np.hanning(size), np.zeros(12)
    for s in range(0, m.shape[0] - size + 1, size // 4):
        p = np.abs(np.fft.rfft(m[s:s + size] * win))[a - 1:b + 1]
        mid = p[1:-1] * ((p[1:-1] > p[:-2]) & (p[1:-1] >= p[2:]))
        total += np.bincount(note, weights=mid, minlength=12)
    return total / total.sum() if total.sum() > 1e-6 else None


def scale_of(key):
    """(root, notes of the scale) of "F# minor", or None."""
    from hypnomix.app.ai_arranger import _scale
    notes = _scale(key)
    return (notes[0], tuple(notes)) if notes else None


def _triads(key):
    """The chords to choose from: the ones of the key (no diminished one, and also the major V of a minor key)."""
    s = scale_of(key)
    if not s:
        return [(r, q) for r in range(12) for q in ("maj", "min")]
    root, notes = s
    out = [(r, q) for r in range(12) for q in ("maj", "min")
           if {r, (r + (4 if q == "maj" else 3)) % 12, (r + 7) % 12} <= set(notes)]
    if (notes[2] - root) % 12 == 3:
        out.append(((root + 7) % 12, "maj"))
    return out


def tones(chord):
    r, q = chord
    return (r, (r + (4 if q == "maj" else 3)) % 12, (r + 7) % 12)


def _halves(y, start_s, grid, sr=SR):
    """(first half bar, [(its 12 notes, its 12 low notes) or None, ...]) for every half bar this stretch of song touches."""
    from scipy.signal import resample_poly
    m = np.asarray(y, dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    m = resample_poly(m, 1, 4)
    fs, half = sr / 4.0, grid.per_bar / 2.0
    end_s = start_s + len(m) / fs
    lo, hi = math.floor(grid.beat(start_s) / half + 1e-6), math.ceil(grid.beat(end_s) / half - 1e-6)
    loud = float(np.sqrt(np.mean(m * m))) if m.size else 0.0
    rows = []
    for k in range(lo, hi):
        a, b = (int((grid.sec(x * half) - start_s) * fs) for x in (k, k + 1))
        seg = m[max(0, a):max(0, b)]
        if seg.size < 1024 or np.sqrt(np.mean(seg * seg)) < max(1e-5, 0.05 * loud):
            rows.append(None)
            continue
        v, low = _peaks_of(seg, fs, 110.0, 1600.0), _peaks_of(seg, fs, 38.0, 180.0, 16384)
        rows.append(None if v is None else (v, np.zeros(12) if low is None else low))
    return lo, rows


def _score(row, chord):
    r, t, f = tones(chord)
    return row[0][r] + row[0][t] + 0.8 * row[0][f] + 0.35 * row[1][r]


def key_of(y, start_s, grid, sr=SR):
    """The key whose own chords explain the song best ("D minor"), or None for a song without notes. Between a major key
    and its relative minor the one whose home chord is heard more, and heard first, wins."""
    from hypnomix.app.ai_arranger import NOTE_NAMES
    _, rows = _halves(y, start_s, grid, sr)
    rows = [r for r in rows if r is not None]
    if not rows:
        return None
    best = None
    for root in range(12):
        for mode in ("major", "minor"):
            key = "%s %s" % (NOTE_NAMES[root], mode)
            home = (root, "min" if mode == "minor" else "maj")
            pool = _triads(key)
            picks = [max((_score(r, c), c) for c in pool) for r in rows]
            fit = sum(p[0] for p in picks) / len(rows)
            fit += 0.10 * sum(p[1] == home for p in picks) / len(rows) + (0.03 if picks[0][1] == home else 0.0)
            if best is None or fit > best[0]:
                best = (fit, key)
    return best[1]


def chords(y, start_s, grid, key, sr=SR):
    """{half bar number: (root, "maj" or "min")} for every half bar this stretch of song touches. Where nothing has a
    pitch the chord before goes on; a song without any gets a plain progression in the key."""
    lo, rows = _halves(y, start_s, grid, sr)
    pool = _triads(key)
    rows = [None if r is None else np.array([_score(r, c) for c in pool]) for r in rows]
    if all(r is None for r in rows):
        return plain(key, lo, lo + len(rows))
    # the best path: a change in the middle of a bar needs a better reason than one on the bar line
    cost = np.zeros(len(pool))
    back = []
    for i, r in enumerate(rows):
        r = np.zeros(len(pool)) if r is None else r
        stay = 0.10 if (lo + i) % 2 else 0.03
        j = int(np.argmax(cost))
        come = np.where(cost >= cost[j] - stay, np.arange(len(pool)), j)
        cost = np.maximum(cost, cost[j] - stay) + r
        back.append(come)
    j, path = int(np.argmax(cost)), []
    for come in reversed(back):
        path.append(j)
        j = int(come[j])
    path.reverse()
    return {lo + i: pool[j] for i, j in enumerate(path)}


def plain(key, lo, hi):
    """Four chords in the key, a bar each: for a song with no notes to follow."""
    root, notes = scale_of(key) or (9, tuple((9 + k) % 12 for k in MINOR))
    minor = (notes[2] - root) % 12 == 3
    prog = [(root, "min"), ((root + 8) % 12, "maj"), ((root + 3) % 12, "maj"), ((root + 10) % 12, "maj")] if minor else \
           [(root, "maj"), ((root + 7) % 12, "maj"), ((root + 9) % 12, "min"), ((root + 5) % 12, "maj")]
    return {k: prog[(k // 2) % 4] for k in range(lo, hi)}


# ---------------------------------------------------------------- writing the part
# Patterns count in beats of a four-beat bar: (start, length, which note, strength). A shorter bar keeps the opening, a
# longer one repeats its second half (_fit_bar).
_BASS = {
    "long": [[(0, 3.8, 0, 1.0)], [(0, 1.9, 0, 1.0), (2, 1.9, 0, .9)]],
    "normal": [[(0, 1.4, 0, 1.0), (1.5, .9, 0, .85), (2.5, 1.2, 2, .85)],
               [(0, .9, 0, 1.0), (1.5, .45, 0, .8), (2, .9, 0, .95), (3, .45, 2, .8), (3.5, .45, 3, .8)],
               [(0, .9, 0, 1.0), (1, .9, 0, .85), (2, .9, 0, .95), (3, .9, 2, .85)]],
    "busy": [[(k * .5, .42, (0, 0, 3, 0, 0, 0, 2, 3)[k], .95 if k % 2 == 0 else .8) for k in range(8)],
             [(0, .4, 0, 1.0), (.75, .22, 0, .75), (1, .4, 3, .85), (1.75, .22, 0, .75), (2, .4, 0, .95), (2.5, .4, 2, .8),
              (3, .22, 0, .85), (3.25, .22, 0, .7), (3.5, .4, 3, .85)]],
}
_CHORD = {
    "long": [[(0, 3.8, "all", .9)], [(0, 1.9, "all", .9), (2, 1.9, "all", .8)]],
    "normal": [[(0, 1.4, "all", .9), (1.5, .9, "all", .75), (2.5, 1.3, "all", .8)],
               [(0, .9, "all", .9), (1, .9, "all", .7), (2, .9, "all", .85), (3, .9, "all", .7)],
               [(0, .7, "all", .9), (.75, .7, "all", .7), (1.5, 1.0, "all", .8), (2.75, 1.0, "all", .75)]],
    "busy": [[(k * .5, .42, "all", .9 if k % 2 == 0 else .7) for k in range(8)],
             [(0, .3, "all", .9), (.75, .3, "all", .75), (1.5, .3, "all", .8), (2, .3, "all", .85), (2.75, .3, "all", .75),
              (3.5, .3, "all", .8)]],
    "arp": [[(k * .5, .5, (0, 1, 2, 3, 2, 1, 2, 1)[k], .9 if k % 4 == 0 else .72) for k in range(8)],
            [(k * .5, .5, (0, 2, 1, 2, 3, 2, 1, 2)[k], .9 if k % 4 == 0 else .72) for k in range(8)]],
    "stabs": [[(.5, .25, "all", .9), (1.5, .25, "all", .8), (2.5, .25, "all", .9), (3.5, .25, "all", .8)],
              [(0, .25, "all", .95), (1.5, .25, "all", .85), (2.5, .25, "all", .85)]],
}
_FUNK = [[(k * .25, .3 if k in hits else .08, "all", .9 if k in hits else .45) for k in range(16) if k in hits or k % 4 != 3]
         for hits in ((2, 6, 10, 13), (0, 3, 6, 10, 14))]               # short chords, and muted strings struck between them
_DRUMS = {"long": ["halftime"], "normal": ["backbeat", "twostep"], "busy": ["break", "electro_funk"], "house": ["four", "trance_drive"],
          "boombap": ["boombap"], "trap": ["rolls", "trap_triplet"], "dnb": ["dnb_roller"], "afro": ["afrobeat"],
          "percussion": ["perc"]}
_SAYS = (("arp", r"arpeggio\w*|arp\w*|picked|picking|fingerpick\w*|pluck\w*"),
         ("stabs", r"stabs?|off-?beats?|skank|reggae|staccato|short"),
         ("long", r"sustain\w*|long|slow|legato|pads?|held|sparse|minimal|simple|half-?time|sub|drone|swell\w*|ambient|ballad"),
         ("busy", r"16th\w*|sixteenth\w*|busy|driving|fast|syncopat\w*|funk\w*|strum\w*|rolling|energetic|slap"))
_DRUM_SAYS = (("house", r"house|four[- ]on[- ]the[- ]floor|techno|trance|disco|edm|dance"), ("boombap", r"boom[- ]?bap|hip[- ]?hop|lo-?fi"),
              ("trap", r"trap|808"), ("dnb", r"dnb|drum (?:and|&|n) bass|jungle"), ("afro", r"afro\w*|latin|congas?"),
              ("busy", r"break\w*|funk\w*|busy|16th\w*|fast"), ("long", r"half-?time|sparse|slow|minimal|ballad|brush\w*"))


def feel(part, words, dense=None):
    """Which kind of pattern the words ask for. With no hint in them a song that is busy already gets a calmer part."""
    text = str(words or "").lower()
    for name, rx in (_DRUM_SAYS if part == "drums" else () if part == "percussion" else _SAYS):
        if re.search(r"\b(?:%s)\b" % rx, text) and (part != "bass" or name in _BASS):
            return name
    if part in DRUM_PARTS:
        return "percussion" if part == "percussion" else "normal"
    if part in ("strings", "woodwinds"):
        return "long"
    if part == "brass":
        return "stabs"
    return "long" if dense is not None and dense > 7.0 and part in ("keyboard", "synth") else "normal"


ROCK = r"\b(?:over-?driv\w*|distort\w*|rock|metal|punk|power chords?|heavy|crunch\w*|fuzz\w*)\b"


def _fit_bar(pat, per_bar):
    if per_bar == 4.0:
        return pat
    out = [(s, min(l, per_bar - s), k, v) for s, l, k, v in pat if s < per_bar - 0.05]
    at = 4.0
    while at < per_bar - 0.05:
        out += [(at + s - 2.0, min(l, per_bar - at - s + 2.0), k, v) for s, l, k, v in pat if 2.0 <= s < 4.0 and at + s - 2.0 < per_bar - 0.05]
        at += 2.0
    return out


def _voicing(chord, lo, hi, last):
    """Three or four notes of the chord inside the range, as near as can be to the chord before."""
    t = tones(chord)
    best = None
    for inv in range(3):
        order = t[inv:] + t[:inv]
        for base in range(lo, hi):
            if base % 12 != order[0]:
                continue
            v = [base]
            for pc in order[1:]:
                v.append(v[-1] + ((pc - v[-1]) % 12 or 12))
            if v[-1] > hi:
                continue
            mid = sum(v) / 3.0
            far = abs(mid - (sum(last[:3]) / 3.0 if last else (lo + hi) / 2.0))
            if best is None or far < best[0]:
                best = (far, v)
    v = best[1] if best else [lo + (pc - lo) % 12 for pc in t]
    return v


def write(part, words, start_s, end_s, grid, harmony, sits, rng, dense=None):
    """The notes of a part from start_s to end_s, times in seconds of the song. `sits` is the pocket's {0-3: seconds}."""
    from hypnomix.app import daw_sounds as DS
    kind, per = feel(part, words, dense), grid.per_bar
    b0, b1 = math.floor(grid.beat(start_s) / per), math.ceil(grid.beat(end_s) / per)
    out = []

    def put(beat, length, what, vel):
        k = int(round(beat * 4.0)) % 4
        a = grid.sec(beat) + (sits or {}).get(k, 0.0) + rng.gauss(0.0, 0.003)
        b = grid.sec(beat + length) + (sits or {}).get(k, 0.0)
        if a < end_s and b > start_s:
            out.append((a, max(0.05, b - a), what, max(0.2, min(1.0, vel + rng.uniform(-0.06, 0.06)))))

    if part == "fx":                                                # a rise into the end of the range, and a soft hit on it
        long = min(4 * per, (b1 - b0) * per)
        return [(grid.sec(b1 * per - long), grid.sec(b1 * per) - grid.sec(b1 * per - long), "rise", 0.8),
                (grid.sec(b0 * per), 1.0, "crash", 0.6)]
    if part in DRUM_PARTS:
        name = rng.choice(_DRUMS.get(kind) or _DRUMS["normal"])
        _, steps, swing, rows = DS.PATTERNS[name]
        size = 4.0 / steps
        for bar in range(b0, b1):
            for voice, row in rows.items():
                for i in range(int(round(per / size))):
                    c = row[((bar % (len(row) // steps)) * steps + i % steps) % len(row)]
                    if c in DS.VEL:
                        put(bar * per + (i + (swing if i % 2 else 0.0)) * size, 0.2, voice, DS.VEL[c])
            if bar % 4 == 0 and part == "drums" and kind != "long":
                put(bar * per, 0.5, "crash", 0.6)
        return out

    half = per / 2.0
    lo, hi = RANGES.get(part, (50, 74))
    book = _BASS if part == "bass" else _CHORD
    power = part == "guitar" and kind != "arp" and re.search(ROCK, str(words or "").lower())
    pats = book.get(kind) or book["normal"]
    if part == "guitar" and kind == "stabs" and grid.bpm < 125:
        pats = _FUNK
    elif power and kind == "long":                                  # an overdriven chord held for a bar turned into an organ
        pats = [[(0, 1.9, "all", .9), (2, 1.4, "all", .85), (3.5, .45, "all", .8)], [(0, 1.4, "all", .9), (1.5, 2.4, "all", .85)]]
    pat = [_fit_bar(p, per) for p in pats]
    main = rng.randrange(len(pat))
    last = None
    for bar in range(b0, b1):
        use = pat[(main + 1) % len(pat)] if bar % 4 == 3 else pat[main]       # every fourth bar moves a little
        for s, l, which, vel in use:
            at = bar * per + s
            h = math.floor(at / half + 1e-6)
            chord = harmony.get(h) or harmony[min(harmony, key=lambda k: abs(k - h))]
            change = harmony.get(h + 1)
            if s < half < s + l and change and change != chord:
                l = half - s                                        # a held note stops where the chord moves
                put(bar * per + half, min(half, 1.9), 0, vel) if part == "bass" else None
            if part == "bass":
                r, _, f = tones(chord)
                n = lo + (r - lo) % 12
                n = {0: n, 2: n + 7 if n + 7 <= hi else n - 5, 3: n + 12 if n + 12 <= hi + 4 else n}[which]
                put(at, l * 0.95, n, vel)
                continue
            v = _voicing(chord, lo, hi, last)
            if power:                                               # root, fifth and octave on the low strings, no third
                r = 40 + (chord[0] - 40) % 12
                v = [r, r + 7, r + 12]
            last = v
            if which == "all":
                for i, n in enumerate(v):
                    put(at + (i * 0.02 if part == "guitar" and l > 0.3 else 0.0), l * 0.95, n, vel)
                if s < half < s + l + 0.01 and change and change != chord and kind == "long":
                    v = last = [n + 40 + (change[0] - 40) % 12 for n in (0, 7, 12)] if power else _voicing(change, lo, hi, last)
                    for n in v:
                        put(bar * per + half, half * 0.95, n, vel)
            else:
                put(at, l * 1.4 if part in ("guitar", "keyboard") else l * 0.95, (v + [v[0] + 12])[which], vel)
    if part == "bass":                                              # one note at a time
        out.sort()
        out = [(a, min(l, out[i + 1][0] - a), n, v) if i + 1 < len(out) else (a, l, n, v) for i, (a, l, n, v) in enumerate(out)]
        out = [x for x in out if x[1] > 0.04]
    return out


# ---------------------------------------------------------------- playing it

def _string(midi, seconds, side=0):
    """A plucked steel string: a short burst going round a loop as long as one wave (Karplus and Strong), struck near the
    bridge. `side` 0 and 1 are two different plucks of the same note."""
    from scipy.signal import lfilter
    f = 440.0 * 2.0 ** ((midi - 69) / 12.0)
    n, period = int((seconds + 0.15) * SR), SR / f - 0.5
    p = int(period)
    frac = period - p
    burst = lfilter([0.4], [1.0, -0.6], np.random.default_rng(int(midi) * 7 + side).uniform(-1.0, 1.0, p))
    burst -= burst.mean()
    burst -= np.roll(burst, max(1, int(p * 0.13)))
    x = np.zeros(n)
    x[:min(n, p)] = burst[:min(n, p)]
    keep = 10.0 ** (-3.0 / (f * (4.0 if midi < 60 else 2.8)))        # the seconds it takes to fall by 60 dB
    a = np.zeros(p + 3)
    a[0] = 1.0
    a[p] -= keep * 0.5 * (1 - frac)
    a[p + 1] -= keep * 0.5
    a[p + 2] -= keep * 0.5 * frac
    y = lfilter([1.0], a, x)
    y *= np.where(np.arange(n) < seconds * SR, 1.0, np.exp(-(np.arange(n) - seconds * SR) / (0.025 * SR)))
    return y / (np.max(np.abs(y)) + 1e-9)


def _amp(m, drive):
    """A guitar amplifier: a little or a lot of overdrive, more upper middle, and a speaker that ends at 5 kHz."""
    from scipy.signal import butter, lfilter, sosfilt
    top = float(np.max(np.abs(m)))
    if top < 1e-9:
        return m
    m = np.tanh(m / top * drive)
    for f, gain, q in ((2500.0, 5.0, 1.0), (400.0, -3.0, 1.0)):
        g, w = 10.0 ** (gain / 40.0), 2 * math.pi * f / SR
        al, c = math.sin(w) / (2 * q), -2 * math.cos(w)
        m = lfilter([1 + al * g, c, 1 - al * g], [1 + al / g, c, 1 - al / g], m)
    m = sosfilt(butter(2, 90.0, "high", fs=SR, output="sos"), m)
    return sosfilt(butter(4, 5000.0, "low", fs=SR, output="sos"), m)


def _guitars(notes, start_s, frames, words):
    """Two electric guitars playing the same, one more to each side. Played clean the model took them for a keyboard."""
    hard = re.search(ROCK, str(words or "").lower())
    out = np.zeros((int(frames), 2))
    for side in (0, 1):
        late = np.random.default_rng(side)
        for a, l, what, vel in notes:
            y, at = _string(what, l, side) * vel, int(round((a - start_s + float(late.normal(0.0, 0.003))) * SR))
            y, at = (y[-at:], 0) if at < 0 else (y, at)
            y = y[:max(0, len(out) - at)]
            out[at:at + len(y), side] += y
        out[:, side] = _amp(out[:, side], 6.0 if hard else 2.5)
    return out @ np.array([[0.8, 0.2], [0.2, 0.8]])


VOICE = {"bass": "bass", "keyboard": "keys", "synth": "lead", "strings": "strings", "brass": "lead", "woodwinds": "organ"}


def play(part, notes, start_s, frames, words=""):
    """The notes as stereo audio, `frames` long at 48 kHz, starting at start_s of the song; peak -3 dB."""
    from hypnomix.app import daw_sounds as DS
    buf, cache = np.zeros((int(frames), 2)), {}
    if part == "guitar":
        buf, notes = _guitars(notes, start_s, frames, words), []
    for a, l, what, vel in notes:
        k = (what, round(l, 2))
        if k not in cache:
            if what == "rise":
                y = np.asarray(DS._sweep(k[1], True), dtype=np.float64)
                y = _at_48k(y if y.ndim == 2 else np.stack([y, y], axis=1), DS.SR)
            elif isinstance(what, str):
                y = np.asarray(DS.hit("clean", what), dtype=np.float64)
                y = y[:, None] * (DS.LEVEL[what] * np.array([1.0 - max(0.0, DS.PAN.get(what, 0.0)), 1.0 + min(0.0, DS.PAN.get(what, 0.0))]))
                y = _at_48k(y, DS.SR)
            else:
                y = _at_48k(DS._note(VOICE.get(part, "keys"), what, k[1]), DS.SR)
            cache[k] = y
        y, at = cache[k] * vel, int(round((a - start_s) * SR))
        if at < 0:
            y, at = y[-at:], 0
        y = y[:max(0, len(buf) - at)]
        buf[at:at + len(y)] += y
    top = float(np.max(np.abs(buf))) if buf.size else 0.0
    return (buf * (0.7 / top) if top > 1e-9 else buf).astype(np.float32)


def _at_48k(y, sr):
    if sr == SR:
        return y
    from scipy.signal import resample_poly
    g = math.gcd(int(sr), SR)
    return resample_poly(y, SR // g, int(sr) // g, axis=0)
