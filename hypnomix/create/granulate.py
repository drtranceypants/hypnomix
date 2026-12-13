"""hypnomix granulate: turn a piece of the song's own audio into a cloud of tiny grains.

A grain is a short slice of the source (5 ms to 2 s) with a smooth fade in and out. Thousands of them, overlapped, make a
texture: a slow bloom of a chord, a frozen moment, a shimmer, dust that falls on the kick. This is an offline granulator
written for hypnomix; it uses no model and no downloaded sound, only the audio you give it.

  hypnomix granulate MIX.wav --preset bloom                                   print what it would make, write nothing
  hypnomix granulate MIX.wav --sheet sheet.json --bars 5-8 --preset freeze --length-bars 4 --out takes
  hypnomix granulate DRUMS.wav --sheet sheet.json --preset dust --out takes   grains fired by the song's own kick hits

READS
  AUDIO       the sound to granulate: any audio file (WAV, AIFF, FLAC; MP3/M4A when ffmpeg is installed).
  --bars A-B  only those bars of the file (needs --sheet: the bar lines come from the lead sheet).
  --sheet     the lead sheet. Needed for bars, lengths in bars, grain sizes as note values, key lock and --trigger.
              Without it the tool works on the file alone, in seconds.

THE CONTROLS (each is also an option; every default is shown in the Settings list)
  size        --grain-ms (5 to 2000), or --grain-note 1/16 (1/8t = triplet, 1/4d = dotted; follows the song's tempo),
              --size-spray (how much the sizes differ)
  density     --overlap (how many grains sound at once, on average) or --density (grains per second; wins when above 0),
              --scatter (0 = evenly spaced, 1 = spread at random inside each slot)
  position    --position 0 to 1 (where in the source the reading starts, as a fraction of the part of it that has sound:
              silence before the first note and after the last one is skipped, and the report says how much), --scan (how
              fast the reading point moves: 1 = the source's own speed, 0.1 = a tenth of it, 0 = frozen, negative = backwards),
              --spray-ms (how far each grain may stray from the reading point)
  pitch       --pitch (semitones), --pitch-spray (each grain gets a random pitch within plus or minus this many semitones)
  key lock    --key-lock scale | chord moves every grain so that what the source plays lands on the notes of the song's
              scale (at that bar) or of the chord sounding at that moment. What the source plays is, in order: --root if
              you give it (a note name such as A); the one steady pitch hypnomix finds in the audio (that note is moved
              onto the nearest allowed note, retuned exactly); otherwise, for a pad, a chord or a mix with no one note, the
              source's own pitch content is measured where each grain reads and the whole-semitone shift that puts most of
              it on the allowed notes is chosen (where the content is unclear, as on drums or noise, the chord root at that
              point of the song stands in). The report says which it used and measures each take afterwards: how much of
              its pitch content sits on the chord or scale notes, what chance would give, and what the source itself reaches
              on its own chords. THE LIMIT: a chord moves as one block, so its notes reach the target chord only as far
              as its own shape allows (a minor chord moved over a major one keeps a note off), overtones count against every
              sound, and on a full mix the lock is weak. Do not expect every grain of a pad or a mix to be a chord tone;
              on one steady note (a sung or played note, or --root) it lands every grain on a chord tone.
  space       --pan-spread (0 = all centre, 1 = grains spread across the stereo field), --level-spray (loudness differences)
  shape       --window hann | tukey | triangle | gauss | rise | decay; every grain also gets a short equal-power fade, so
              no grain ever clicks. --reverse is the chance (0 to 1) that a grain plays backwards.
  length      --length seconds or --length-bars N (default: as long as the source region). Exact to the sample.
  --trigger kick | snare | hat | bar   grains fire only in bursts, on the song's own hits (read from the lead sheet, with
              how far each was played from the grid) or on each bar line. --burst-ms or --burst-note says how long a burst
              lasts, --burst-at end makes the burst build up to the hit instead of starting on it, --burst-shape flat |
              swell | fade shapes its level.
  --preset    ten starting points, named by what they do: bloom, freeze, cloud, octave-up, dust, swells, stretch, sparkle,
              drone, stutter. Anything you set yourself wins over the preset.

WRITES (only with --out DIR, into DIR/granulate-N/, new files only)
  take-1.wav ... take-4.wav   24-bit stereo, the same sample rate as the source; each take is a different draw of the same
                              settings (--seed picks which; the same seed gives the same file)
  a .prov.json beside each file and manifest.json.
  --lock BARS keeps those bars (song bar numbers, as printed in the chart) from the earlier take written in the same --out
  and makes the rest again; the locked bars are copied exactly, with a few milliseconds of blend at their edges.

SAFETY
  Loudness is matched to the source region (in --trigger mode the loudness of the bursts is matched, so the gaps between
  them stay quiet), then the true peak is held at or under -1 dBTP by ONE gain (no limiter): when that turns a take down, the
  report says by how many dB, so you know it is quieter than the match. When the loudness match hits its own limit (+12 dB
  for bursts, 18 dB for a cloud) the report says that too. The output is exactly the length asked for. Every grain fades in
  and out, and so does the take itself (8 ms at each end, so it can be dropped in at a bar line without a click). Reading is
  deterministic: no clock, no hidden state.
  A source (or the --bars of it) that is silent is refused in one sentence. A take that still comes out silent (the reading
  point sits in a rest, or no hit falls in the part covered) is never written and never given a level; when every take is
  silent nothing is written and one sentence says why. A value that is out of range is changed and said at
  the top of the report; a negative --length or --length-bars is an error. --root is checked even when key lock is off, and
  said to be unused there.

NEVER
  It never changes the source file, never writes over a file, never sends anything anywhere, and makes no claim that a
  texture sounds good: it measures lengths, grain counts, pitches and levels. Listening is for you.
"""
import math
import re
import sys
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, audio, out as O, params as P, rng as R, sheet as S
from hypnomix.core import pitch as _pitch

from hypnomix.create.params import Param

WINDOWS = ("hann", "tukey", "triangle", "gauss", "rise", "decay")

PARAMS = {
    "grain_ms": Param(80.0, 5.0, 2000.0, 1.0, "float", "grain length", unit="ms"),
    "grain_note": Param("", kind="str", help="grain length as a note value at the song's tempo: 1/16, 1/8t (triplet), 1/4d "
                                             "(dotted); needs --sheet; replaces --grain-ms"),
    "size_spray": Param(0.15, 0.0, 1.0, 0.05, "float", "how much grain lengths differ (0 all equal)"),
    "overlap": Param(4.0, 0.1, 48.0, 0.1, "float", "how many grains sound at once, on average"),
    "density": Param(0.0, 0.0, 600.0, 1.0, "float", "grains per second (0 = use --overlap)", unit="/s"),
    "scatter": Param(0.7, 0.0, 1.0, 0.05, "float", "0 = grains evenly spaced, 1 = placed at random inside their slot"),
    "position": Param(0.0, 0.0, 1.0, 0.01, "float", "where in the source reading starts (0 start, 1 end)"),
    "scan": Param(1.0, -8.0, 8.0, 0.05, "float", "how fast the reading point moves (1 source speed, 0 frozen, negative backwards)"),
    "spray_ms": Param(40.0, 0.0, 5000.0, 5.0, "float", "how far a grain may stray from the reading point", unit="ms"),
    "pitch": Param(0.0, -36.0, 36.0, 0.5, "float", "pitch of every grain", unit="semitones"),
    "pitch_spray": Param(0.0, 0.0, 24.0, 0.5, "float", "each grain's pitch varies by up to this much either way", unit="semitones"),
    "key_lock": Param("off", kind="choice", choices=("off", "scale", "chord"),
                      help="snap grain pitches to the song's scale or to the chord sounding at that moment (needs --sheet)"),
    "root": Param("", kind="str", help="the source's main note for key lock, as a note name such as A or F# (default: measured)"),
    "pan_spread": Param(0.5, 0.0, 1.0, 0.05, "float", "how widely grains are spread across the stereo field"),
    "level_spray": Param(1.5, 0.0, 12.0, 0.5, "float", "each grain's level varies by up to this much either way", unit="dB"),
    "window": Param("hann", kind="choice", choices=WINDOWS, help="the shape of a grain's fade in and out"),
    "reverse": Param(0.0, 0.0, 1.0, 0.05, "float", "chance that a grain plays backwards"),
    "length": Param(0.0, 0.0, 3600.0, 0.5, "float", "output length in seconds (0 = as long as the source region)", unit="s"),
    "length_bars": Param(0, 0, 512, 1, "int", "output length in whole bars of the song (needs --sheet; instead of --length)",
                         unit="bars"),
    "bars": Param("", kind="str", help="use only these bars of the file, as 5-8 or 5 (needs --sheet)"),
    "trigger": Param("none", kind="choice", choices=("none", "kick", "snare", "hat", "bar"),
                     help="fire grains in bursts on the song's own kick, snare or hat hits, or on each bar line (needs --sheet)"),
    "burst_ms": Param(150.0, 10.0, 8000.0, 10.0, "float", "how long one burst lasts", unit="ms"),
    "burst_note": Param("", kind="str", help="burst length as a note value at the song's tempo (instead of --burst-ms)"),
    "burst_at": Param("start", kind="choice", choices=("start", "end"),
                      help="start: the burst begins on the hit. end: it builds up to the hit and stops there"),
    "burst_shape": Param("flat", kind="choice", choices=("flat", "swell", "fade"),
                         help="level inside a burst: flat, swelling up, or dying away"),
    "match": Param(True, kind="bool", help="match the loudness to the source region (off keeps the raw grain level)"),
}

PRESETS = {
    "bloom": {"_desc": "a slow bloom of one chord: long soft grains drifting very slowly through the source",
              "grain_ms": 420.0, "overlap": 10.0, "scan": 0.03, "spray_ms": 120.0, "pan_spread": 0.7, "size_spray": 0.25,
              "scatter": 1.0},
    "freeze": {"_desc": "a frozen moment held: the reading point stops and the grains keep re-reading that one spot",
               "grain_ms": 160.0, "overlap": 8.0, "scan": 0.0, "position": 0.5, "spray_ms": 12.0, "pan_spread": 0.6,
               "scatter": 1.0},
    "cloud": {"_desc": "a soft cloud of the whole source: short grains, gentle drift, wide stereo",
              "grain_ms": 90.0, "overlap": 6.0, "scan": 0.5, "spray_ms": 200.0, "pan_spread": 0.85, "size_spray": 0.3,
              "pitch_spray": 0.3},
    "octave-up": {"_desc": "a shimmer an octave up: slow grains of the source lifted twelve semitones",
                  "pitch": 12.0, "grain_ms": 260.0, "overlap": 6.0, "scan": 0.25, "spray_ms": 40.0, "pan_spread": 0.6,
                  "scatter": 1.0},
    "dust": {"_desc": "dust on the kick: short sprays of tiny grains fired by each kick hit",
             "trigger": "kick", "grain_ms": 35.0, "overlap": 3.0, "burst_ms": 180.0, "scan": 0.0, "position": 0.4,
             "spray_ms": 900.0, "pitch_spray": 2.0, "pan_spread": 1.0, "burst_shape": "fade", "size_spray": 0.4},
    "swells": {"_desc": "reverse swells into each bar: backwards grains that build up and stop on every bar line",
               "trigger": "bar", "burst_at": "end", "burst_shape": "swell", "burst_ms": 1100.0, "reverse": 1.0,
               "window": "rise", "grain_ms": 220.0, "overlap": 5.0, "scan": 0.0, "position": 0.5, "spray_ms": 300.0,
               "pan_spread": 0.6},
    "stretch": {"_desc": "a stretched pad at one tenth speed: the source slowed to a drift, without a change of pitch",
                "scan": 0.1, "grain_ms": 360.0, "overlap": 12.0, "spray_ms": 60.0, "pan_spread": 0.7, "scatter": 1.0,
                "size_spray": 0.1},
    "sparkle": {"_desc": "scattered sparkle: a few tiny bright grains, high, in key, all over the stereo field",
                "grain_ms": 28.0, "density": 22.0, "pitch": 12.0, "pitch_spray": 5.0, "key_lock": "scale", "spray_ms": 800.0,
                "scan": 0.4, "pan_spread": 1.0, "size_spray": 0.5, "level_spray": 4.0, "window": "gauss", "scatter": 1.0},
    "drone": {"_desc": "a low drone: slow grains an octave down, locked to the chord that is playing",
              "pitch": -12.0, "grain_ms": 700.0, "overlap": 10.0, "scan": 0.01, "spray_ms": 50.0, "key_lock": "chord",
              "pan_spread": 0.4, "scatter": 1.0},
    "stutter": {"_desc": "a stuttering smear: evenly spaced grains on a sixteenth note, some backwards",
                "grain_note": "1/16", "overlap": 2.0, "scatter": 0.0, "scan": 0.25, "spray_ms": 6.0, "reverse": 0.3,
                "window": "tukey", "pan_spread": 0.5, "size_spray": 0.0},
    "bon-iver-micro-glitch": {"_desc": "fractured OP-1 micro-grain stutters with tight pitch-locked transients",
                              "grain_note": "1/32", "overlap": 2.5, "scatter": 0.25, "scan": 0.35, "spray_ms": 22.0,
                              "pitch_spray": 3.0, "key_lock": "scale", "reverse": 0.35, "window": "tukey",
                              "pan_spread": 0.85, "size_spray": 0.25},
    "33-god-prism-cloud": {"_desc": "octave and chord-locked cavernous grain cloud inspired by 33 GOD and 8 (circle)",
                           "pitch": 12.0, "grain_ms": 310.0, "overlap": 9.0, "scan": 0.12, "spray_ms": 140.0,
                           "pitch_spray": 5.0, "key_lock": "chord", "reverse": 0.2, "pan_spread": 0.9,
                           "size_spray": 0.3, "scatter": 1.0},
}

EDGE_SEC = 0.002               # every grain gets an equal-power fade of up to this long on both edges
CHUNK = 1 << 20                # grain-samples worked at once (about 55 MB of working memory)
MAX_GAIN_DB = 18.0             # the most the loudness match may turn a take up
LOCK_BLEND_SEC = 0.008         # the blend just outside a locked bar
SILENT_PEAK = 1e-4             # a source whose loudest sample is under this (-80 dBFS) is treated as silent
FADE_SEC = 0.008               # the output's own first and last milliseconds fade in and out (equal power), so a take never clicks
SOUND_REL_DB = -50.0           # a stretch of the source counts as silence when it is this far under the source's loudest sample
TRIM_MIN_SEC = 0.5             # leading or trailing silence shorter than this is left alone (it is only an attack or a tail)
CHROMA_HOP = 2048              # key lock by pitch content: one measurement of the source's notes every 2048 samples at 22.05 kHz
CHROMA_CLEAR = 0.55            # the three strongest pitch classes must hold this much of a frame, or the frame is "no clear notes"
_WIN_MEAN_SQ = {}


# ---------------------------------------------------------------- small readers
def parse_note_value(text, what="note value"):
    """'1/16' -> 0.25 beats; '1/8t' (triplet) -> 1/3; '1/4d' (dotted) -> 1.5; '1' -> 4 (a whole note); '2' -> 8."""
    s = str(text).strip().lower()
    m = re.match(r"^(\d+)(?:/(\d+))?([td]?)$", s)
    if not m:
        raise CreateError(f"can't read the {what} {text!r}: write it like 1/16, 1/8t (triplet), 1/4d (dotted) or 1/2")
    num, den = int(m.group(1)), int(m.group(2) or 1)
    if num < 1 or den < 1 or den > 128:
        raise CreateError(f"can't read the {what} {text!r}: write it like 1/16, 1/8t (triplet), 1/4d (dotted) or 1/2")
    beats = 4.0 * num / den
    return beats * (2.0 / 3.0 if m.group(3) == "t" else 1.5 if m.group(3) == "d" else 1.0)


def parse_bars(text):
    """'5-8' -> (5, 8); '5' -> (5, 5)."""
    m = re.match(r"^\s*(\d+)\s*(?:-\s*(\d+))?\s*$", str(text))
    if not m:
        raise CreateError(f"can't read --bars {text!r}: write it like 5-8 or 5")
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    if a < 1 or b < a:
        raise CreateError(f"--bars {text}: bars count from 1 and a range goes upward")
    return a, b


def pc_of_name(text):
    """'A' -> 9, 'F#' -> 6, 'Bb3' -> 10 (a pitch class; any octave is ignored)."""
    m = re.match(r"^\s*([A-Ga-g])([#b]?)(-?\d*)\s*$", str(text))
    if not m:
        raise CreateError(f"can't read --root {text!r}: write a note name such as A, F# or Bb")
    return ({"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(1).upper()]
            + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)) % 12


_PC_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


# ---------------------------------------------------------------- the song, as arrays
class Song:
    """The lead sheet's bars, keys and chords as arrays, so a thousand grains are looked up at once."""

    def __init__(self, sheet):
        self.sheet = sheet
        self.tm = S.timemap(sheet)
        bars = sheet["bars"]
        self.n_bars = len(bars)
        self.bar0 = np.array([b["beat0"] for b in bars], float)
        self.scale = np.zeros((self.n_bars, 12), bool)
        self.tonic = np.zeros(self.n_bars, int)
        for i, b in enumerate(bars):
            for pc in S.scale_pcs(b["key"]):
                self.scale[i, pc % 12] = True
            self.tonic[i] = int(b["key"]["tonic"]) % 12
        spans = S.chord_spans(sheet)
        self.cb0 = np.array([s[0] for s in spans], float)
        self.cb1 = np.array([s[1] for s in spans], float)
        self.croot = np.array([-1 if s[2]["root_pc"] is None else int(s[2]["root_pc"]) % 12 for s in spans], int)
        self.cmask = np.zeros((len(spans), 12), bool)
        for i, s in enumerate(spans):
            if s[2]["root_pc"] is not None:
                for pc in s[2]["pcs"]:
                    self.cmask[i, int(pc) % 12] = True
        self.end = S.total_beats(sheet)

    def sheet_beat(self, bar):
        return S.beat_of(self.sheet, bar)

    def bar_index(self, beats):
        return np.clip(np.searchsorted(self.bar0, np.asarray(beats, float) + 1e-9, "right") - 1, 0, self.n_bars - 1)

    def scale_mask(self, beats):
        return self.scale[self.bar_index(beats)]

    def tonic_at(self, beats):
        return self.tonic[self.bar_index(beats)]

    def chord(self, beats):
        """(root pitch class or -1, mask of the chord's pitch classes) at each beat."""
        b = np.asarray(beats, float)
        if len(self.cb0) == 0:
            return np.full(b.shape, -1), np.zeros(b.shape + (12,), bool)
        i = np.clip(np.searchsorted(self.cb0, b + 1e-9, "right") - 1, 0, len(self.cb0) - 1)
        ok = (b >= self.cb0[i] - 1e-9) & (b < self.cb1[i] - 1e-9) & (b >= 0) & (b < self.end)
        root = np.where(ok, self.croot[i], -1)
        mask = np.where(ok[..., None], self.cmask[i], False)
        return root, mask


# ---------------------------------------------------------------- finding the source's pitch
def f0_frames(mono, sr, fmin=65.0, fmax=1000.0, floor_db=35.0):
    """Frame pitches (Hz, NaN where nothing steady is sounding) of a mono signal, with hypnomix's own pitch tracker
    (core/pitch.py): yin on the stretches where something sounds. Works on the audio in memory; returns (f0, hop seconds)."""
    import librosa
    from scipy.signal import resample_poly
    work_sr, hop, frame = 22050, 256, 2048
    m = np.asarray(mono, np.float64)
    if sr != work_sr:
        g = math.gcd(int(sr), work_sr)
        m = resample_poly(m, work_sr // g, int(sr) // g)
    n = 1 + len(m) // hop
    if len(m) < frame:
        return np.full(1, np.nan), hop / work_sr
    rms = librosa.feature.rms(y=m, frame_length=2048, hop_length=hop, center=True)[0][:n]
    db = 20 * np.log10(rms + 1e-9)
    f0 = np.full(len(db), np.nan)
    for a, b in _pitch.active_segments(db, floor_db, hop / work_sr):
        seg = m[a * hop: b * hop + frame]
        if len(seg) < frame:
            continue
        est = librosa.yin(seg, fmin=fmin, fmax=fmax, sr=work_sr, frame_length=frame, hop_length=hop)[: b - a]
        ok = (est > fmin * 1.03) & (est < fmax * 0.97)
        f0[a:a + len(est)] = np.where(ok, est, np.nan)
    f0[db < db.max() - floor_db] = np.nan
    return f0, hop / work_sr


def steady_pitch(y, sr, fmin=65.0, fmax=1000.0, max_sec=20.0):
    """(midi pitch as a float, why) for audio that holds ONE steady pitch; (None, why not) for chords, noise, speech or
    anything that wanders. 'Steady' = at least 12 pitched frames, three quarters of them within 40 cents of the median."""
    mono = np.asarray(y, np.float64)
    mono = mono.mean(axis=1) if mono.ndim == 2 else mono
    if len(mono) > max_sec * sr:
        a = (len(mono) - int(max_sec * sr)) // 2
        mono = mono[a:a + int(max_sec * sr)]
    f0, _ = f0_frames(mono, sr, fmin, fmax)
    v = f0[np.isfinite(f0)]
    if len(v) < 12:
        return None, "too little of it is pitched"
    med = float(np.median(v))
    cents = 1200.0 * np.log2(v / med)
    frac = float(np.mean(np.abs(cents) < 40.0))
    if frac < 0.75:
        return None, f"no steady pitch (only {frac * 100:.0f}% of the pitched frames agree)"
    f = refine_f0(mono, sr, float(np.median(v[np.abs(cents) < 40.0])))
    return 69.0 + 12.0 * math.log2(f / 440.0), "one steady pitch"


def refine_f0(mono, sr, f0, win_sec=0.4):
    """f0 (Hz) refined on the audio at its own sample rate: the autocorrelation peak near the period of the guess, in the
    steadiest stretch (the window whose level varies least), with parabolic interpolation. Good to a few cents on a held
    note. Returns the guess unchanged when it cannot do better."""
    m = np.asarray(mono, np.float64)
    T = sr / f0
    n = min(len(m), int(win_sec * sr))
    if n < 6 * T:
        return f0
    hop = max(1, n // 4)
    best, best_var = None, None
    for a in range(0, max(1, len(m) - n + 1), hop):
        seg = m[a:a + n]
        blk = n // 16
        e = np.sqrt(np.mean(seg[:blk * 16].reshape(16, blk) ** 2, axis=1))
        var = float(np.std(e) / (np.mean(e) + 1e-12))
        if np.mean(e) > 1e-4 and (best_var is None or var < best_var):
            best, best_var = a, var
    if best is None:
        return f0
    seg = m[best:best + n]
    seg = seg - seg.mean()
    lo, hi = int(max(2, math.floor(T * 0.96))), int(math.ceil(T * 1.04)) + 1
    if hi + 3 >= len(seg):
        return f0
    size = 1 << int(math.ceil(math.log2(2 * len(seg))))
    F = np.fft.rfft(seg, size)
    ac = np.fft.irfft(F * np.conj(F), size)[:hi + 3]
    lags = np.arange(lo - 1, hi + 2)
    # normalise by the overlap length so a longer lag is not punished
    norm = ac[lags] / (len(seg) - lags)
    k = int(np.argmax(norm[1:-1])) + 1
    y0, y1, y2 = norm[k - 1], norm[k], norm[k + 1]
    den = y0 - 2 * y1 + y2
    d = 0.5 * (y0 - y2) / den if abs(den) > 1e-18 else 0.0
    lag = lags[k] + max(-1.0, min(1.0, d))
    f = sr / lag
    return f if abs(1200.0 * math.log2(f / f0)) < 70.0 else f0


# ---------------------------------------------------------------- where the source has sound
def sounding_span(y, sr, rel_db=SOUND_REL_DB, frame_sec=0.01):
    """(first, last) sample of the part of `y` that has sound: from the first to the last 10 ms frame whose loudest sample is
    within `rel_db` of the loudest sample of the whole of `y` (and above the silence floor). (0, 0) when nothing sounds."""
    a = np.abs(np.asarray(y, np.float32))
    if a.ndim == 2:
        a = a.max(axis=1)
    n = len(a)
    peak = float(a.max()) if n else 0.0
    if peak < SILENT_PEAK:
        return 0, 0
    f = max(1, int(frame_sec * sr))
    k = n // f
    if k < 1:
        return 0, n
    fm = a[:k * f].reshape(k, f).max(axis=1)
    loud = np.nonzero(fm >= max(SILENT_PEAK, peak * 10.0 ** (rel_db / 20.0)))[0]
    if len(loud) == 0:
        return 0, n
    return int(loud[0] * f), int(n if loud[-1] == k - 1 else (loud[-1] + 1) * f)


def edge_fade(y, sr, sec=FADE_SEC):
    """`y` (samples, channels) with an equal-power fade in over its first `sec` and out over its last `sec`, in place."""
    n = min(int(round(sec * sr)), len(y) // 2)
    if n < 1:
        return y
    r = np.sin(0.5 * np.pi * (np.arange(n) + 0.5) / n).astype(y.dtype)
    y[:n] *= r[:, None]
    y[len(y) - n:] *= r[::-1, None]
    return y


# ---------------------------------------------------------------- the source's notes, as pitch classes
def source_chroma(y, sr):
    """(chroma, hop seconds, clear): the pitch content of the source, one row of 12 pitch classes (summing to 1) per frame;
    `clear` says which frames have clear notes (the three strongest pitch classes hold CHROMA_CLEAR of the frame or more) and
    which are noise, drums or silence. A chord gives a few strong classes, a full mix a flat row."""
    import librosa
    from scipy.signal import resample_poly
    work = 22050
    m = np.asarray(y, np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    if sr != work:
        g = math.gcd(int(sr), work)
        m = resample_poly(m, work // g, int(sr) // g)
    hop = CHROMA_HOP / float(work)
    if len(m) < 4096:
        return np.zeros((1, 12)), hop, np.zeros(1, bool)
    ch = librosa.feature.chroma_stft(y=m, sr=work, n_fft=4096, hop_length=CHROMA_HOP, tuning=0.0, norm=None).T
    tot = ch.sum(axis=1)
    live = tot > 1e-3 * max(float(tot.max()), 1e-12)
    ch = np.where(live[:, None], ch / np.maximum(tot, 1e-12)[:, None], 0.0)
    top3 = np.sort(ch, axis=1)[:, -3:].sum(axis=1)
    return ch, hop, live & (top3 >= CHROMA_CLEAR)


def key_share(y, sr, song, out_t0, mode, chroma=None):
    """(share, chance) for a stretch of audio that starts at song second `out_t0`: the part of its pitch content that sits on
    the chord that is sounding (mode 'chord'; the scale where the sheet has no chord) or on the key's scale (mode 'scale'),
    and the share a flat content would have there by chance. None when nothing in it has pitch content."""
    ch, hop, _ = chroma if chroma is not None else source_chroma(y, sr)
    t = out_t0 + (np.arange(len(ch)) + 0.5) * hop
    beats = song.tm.beat(t)
    allowed = song.scale_mask(beats)
    if mode == "chord":
        root, cm = song.chord(beats)
        allowed = np.where((root >= 0)[:, None], cm, allowed)
    w = ch.sum(axis=1)
    if not np.any(w > 0):
        return None
    return float(np.sum(ch * allowed) / np.sum(ch)), float(np.sum(allowed.mean(axis=1) * (w > 0)) / np.sum(w > 0))


# ---------------------------------------------------------------- the grain windows
def _window(kind, u):
    """The grain shape at u in [0, 1): peak 1."""
    if kind == "hann":
        return 0.5 - 0.5 * np.cos(2 * np.pi * u)
    if kind == "tukey":
        e = 0.25
        return np.where(u < e, 0.5 - 0.5 * np.cos(np.pi * u / e), np.where(u > 1 - e, 0.5 - 0.5 * np.cos(np.pi * (1 - u) / e), 1.0))
    if kind == "triangle":
        return 1.0 - np.abs(2.0 * u - 1.0)
    if kind == "gauss":
        return np.exp(-0.5 * ((u - 0.5) / 0.18) ** 2)
    if kind == "rise":
        return u * u
    if kind == "decay":
        return (1.0 - u) ** 2
    raise CreateError(f"unknown window {kind!r}")


def window_power(kind):
    """The mean square of a window (what a grain of that shape adds to the level, relative to a full-level one)."""
    if kind not in _WIN_MEAN_SQ:
        u = (np.arange(4096) + 0.5) / 4096.0
        _WIN_MEAN_SQ[kind] = float(np.mean(_window(kind, u) ** 2))
    return _WIN_MEAN_SQ[kind]


# ---------------------------------------------------------------- planning the grains
def _stratified(g, lo, hi, rate_at, scatter):
    """Grain times in [lo, hi): evenly spaced slots of the local spacing, each grain placed inside its slot by `scatter`."""
    dt = 0.05
    tg = np.arange(lo, hi + dt, dt)
    r = rate_at(tg)
    cum = np.concatenate([[0.0], np.cumsum((r[1:] + r[:-1]) * 0.5 * np.diff(tg))])
    k = int(math.floor(cum[-1]))
    if k < 1:
        return np.zeros(0)
    kk = np.arange(k) + 0.5 + scatter * (g.random(k) - 0.5)
    return np.interp(kk, cum, tg)


def plan_grains(values, n_src, sr, n_out, g, song=None, out_t0=0.0, src_t0=0.0, ref=None, hits=None, chroma=None):
    """The grain table for one take: a dict of equal-length arrays (onset, a0, step, length, gl, gr, shift, ...) plus info.

    values   the resolved parameters            g   a numpy Generator (the take's random stream)
    n_src    samples in the source region       n_out   samples to make
    song     a Song (for grain notes, key lock, hits) or None     out_t0   the song second the output starts at
    src_t0   the song second the source region starts at           ref   key-lock reference {"kind", "pc"|"midi"} or None
    hits     [(second, strength)] on the song's clock for --trigger, or None
    chroma   source_chroma(...) of the source, for key lock when the source's note is not known (else None)
    Nothing here reads audio: it is the plan, so it can be inspected and tested on its own."""
    v = values
    T = n_out / float(sr)
    note_beats = parse_note_value(v["grain_note"], "--grain-note") if v["grain_note"] else None

    def lnom(t):                                    # nominal grain length, seconds, at output times t
        t = np.asarray(t, float)
        if note_beats is None:
            return np.full(t.shape, v["grain_ms"] / 1000.0)
        beats = song.tm.beat(out_t0 + t)
        return note_beats * 60.0 / np.maximum(song.tm.bpm_at(beats), 1.0)

    size_up = 2.0 ** (0.5 * v["size_spray"])
    density = float(v["density"])

    def rate_at(t):                                 # slots per second at times t
        return np.full(np.asarray(t).shape, density) if density > 0 else v["overlap"] / lnom(t)

    info = {"mode": "cloud", "hits_used": 0}
    if v["trigger"] == "none":
        pre = float(lnom(np.arange(0.0, T + 0.05, 0.05)).max()) * size_up
        t = _stratified(g, -pre, T, rate_at, v["scatter"])
        gain = np.ones(len(t))
        strength = np.ones(len(t))
    else:
        info["mode"] = "trigger"
        ts, gs = [], []
        for th, st in (hits or []):
            ln = float(lnom(np.array([th]))[0])
            sp = 1.0 / density if density > 0 else ln / v["overlap"]
            if v["burst_note"]:
                bl = parse_note_value(v["burst_note"], "--burst-note") * 60.0 / max(float(song.tm.bpm_at(float(song.tm.beat(out_t0 + th)))), 1.0)
            else:
                bl = v["burst_ms"] / 1000.0
            if v["burst_at"] == "end":
                a, b = th - bl, th - ln * size_up                   # the last grain is over by the hit
                if b - a < sp:
                    b = a + sp
            else:
                a, b = th, th + bl
            if b < -ln * size_up or a >= T:
                continue
            n = max(1, int(round((b - a) / sp)))
            if v["burst_at"] == "start":                  # the first grain is ON the hit; the others are scattered after it
                kk = np.arange(n) + v["scatter"] * g.random(n) * (np.arange(n) > 0)
            else:
                kk = np.arange(n) + 0.5 + v["scatter"] * (g.random(n) - 0.5)
            tt = a + kk * (b - a) / n
            q = (tt - a) / (b - a)
            shape = np.ones(n) if v["burst_shape"] == "flat" else np.maximum(q, 0.03) ** 2 if v["burst_shape"] == "swell" \
                else (1.0 - q) ** 2
            ts.append(tt)
            gs.append(shape * (0.35 + 0.65 * float(st)))
            info["hits_used"] += 1
        t = np.concatenate(ts) if ts else np.zeros(0)
        gain = np.concatenate(gs) if gs else np.zeros(0)
        strength = gain
    m = len(t)
    # the random numbers, always drawn in this order and this amount, so a change in one control does not shuffle the others
    u_pitch, u_size, u_rev, u_pan, u_lvl, u_pos = (g.random(m) for _ in range(6))
    L_sec = lnom(t) * 2.0 ** (v["size_spray"] * (u_size - 0.5))
    keep = (t < T) & (t + L_sec > 0.0)
    if m and not keep.all():
        t, gain, L_sec, u_pitch, u_rev, u_pan, u_lvl, u_pos = (a[keep] for a in (t, gain, L_sec, u_pitch, u_rev, u_pan, u_lvl, u_pos))
        m = len(t)
    order = np.argsort(t, kind="stable")
    t, gain, L_sec, u_pitch, u_rev, u_pan, u_lvl, u_pos = (a[order] for a in (t, gain, L_sec, u_pitch, u_rev, u_pan, u_lvl, u_pos))
    L = np.maximum(L_sec * sr, 8.0)
    shift = v["pitch"] + v["pitch_spray"] * (2.0 * u_pitch - 1.0)
    # where the reading point is for each grain (before the pitch changes the span)
    centre = v["position"] * n_src + v["scan"] * t * sr + v["spray_ms"] * sr / 1000.0 * (2.0 * u_pos - 1.0)
    centre = np.mod(centre, float(n_src))
    info["key_lock"] = None
    if v["key_lock"] != "off" and m:
        shift, kinfo = _key_lock(shift, t, centre, v["key_lock"], song, out_t0, src_t0, sr, ref, chroma)
        info["key_lock"] = kinfo
    rate = 2.0 ** (shift / 12.0)
    span = L * rate
    cap = float(n_src) - 3.0
    over = span > cap
    if over.any():
        span = np.where(over, cap, span)
        L = np.where(over, cap / rate, L)
    start = np.clip(centre - span / 2.0, 0.0, np.maximum(float(n_src) - 2.0 - span, 0.0))
    rev = u_rev < v["reverse"]
    a0 = np.where(rev, start + span, start)
    step = np.where(rev, -rate, rate)
    p = v["pan_spread"] * (2.0 * u_pan - 1.0)
    th = (p + 1.0) * math.pi / 4.0
    lvl = 10.0 ** (v["level_spray"] * (2.0 * u_lvl - 1.0) / 20.0)
    # level: a cloud of N grains at full level is N times as loud in power; bring it back to about one source's worth
    nominal_overlap = (density * float(np.mean(L_sec)) if density > 0 else v["overlap"]) if m else 1.0
    norm = 1.0 / math.sqrt(max(nominal_overlap, 0.05) * window_power(v["window"]))
    amp = gain * lvl * norm
    plan = {"onset": t * sr, "a0": a0, "step": step, "length": L, "gl": amp * math.sqrt(2.0) * np.cos(th),
            "gr": amp * math.sqrt(2.0) * np.sin(th), "shift": shift, "reverse": rev, "t": t, "centre": centre, "norm": norm}
    info.update({"grains": m, "norm_db": 20 * math.log10(norm), "mean_length_ms": float(np.mean(L_sec) * 1000.0) if m else 0.0,
                 "reversed": int(np.sum(rev)), "nominal_overlap": nominal_overlap})
    return plan, info


def _chroma_shifts(shift, allowed, centre, sr, chroma):
    """For grains that read a part of the source with clear notes: the whole-semitone shift (the asked one moved by at most
    six semitones, the smallest move that helps) that puts the most of what that part plays onto the allowed pitch classes.
    Returns (which grains, their new shifts, the share they reach, the share the asked shift gave)."""
    c, hop, clear = chroma
    fi = np.clip(np.round(centre / sr / hop).astype(int), 0, len(c) - 1)
    use = clear[fi] & allowed.any(axis=1)
    idx = np.nonzero(use)[0]
    if len(idx) == 0:
        return idx, np.zeros(0), np.zeros(0), np.zeros(0)
    cc, al = c[fi[idx]], allowed[idx]
    base = np.round(shift[idx]).astype(int)
    ds = np.arange(-6, 7)
    pcs = np.arange(12)[None, :]
    shares = np.empty((len(idx), len(ds)))
    for j, d in enumerate(ds):
        s = (base + d) % 12
        shares[:, j] = np.sum(cc * np.take_along_axis(al, (pcs + s[:, None]) % 12, axis=1), axis=1)
    j = np.argmax(shares - 0.02 * np.abs(ds)[None, :], axis=1)         # a tie goes to the smaller move
    k = np.arange(len(idx))
    return idx, (base + ds[j]).astype(float), shares[k, j], shares[:, 6]


def _key_lock(shift, t, centre, mode, song, out_t0, src_t0, sr, ref, chroma=None):
    """Snap each grain's shift so that the source's notes, moved by it, land on allowed pitch classes. With one known note
    (--root, or one steady pitch found) that note is moved onto the nearest allowed class. With no known note the source's own
    pitch content is measured (`chroma`, from source_chroma) at the point each grain reads and the shift that puts most of it
    on allowed classes is chosen; where the content is unclear (drums, noise, silence) the chord root at that point of the
    song stands in for the note."""
    n = len(shift)
    beats_out = song.tm.beat(out_t0 + t)
    mask_scale = song.scale_mask(beats_out)
    if mode == "chord":
        root, cm = song.chord(beats_out)
        has = root >= 0
        allowed = np.where(has[:, None], cm, mask_scale)
        n_fallback = int(np.sum(~has))
    else:
        allowed, n_fallback = mask_scale, 0
    if ref["kind"] == "root":
        ref_pc = np.full(n, float(ref["pc"]))
    elif ref["kind"] == "detected":
        ref_pc = np.full(n, ref["midi"] % 12.0)
    else:                                               # the chord that plays where the grain reads, else the key's tonic
        beats_src = song.tm.beat(src_t0 + centre / sr)
        sroot, _ = song.chord(beats_src)
        ref_pc = np.where(sroot >= 0, sroot, song.tonic_at(beats_src)).astype(float)
    target = ref_pc + shift
    base = np.round(target).astype(int)
    cand = base[:, None] + np.arange(-12, 13)[None, :]
    ok = allowed[np.arange(n)[:, None], cand % 12]
    dist = np.where(ok, np.abs(cand - target[:, None]), np.inf)
    j = np.argmin(dist, axis=1)
    snapped = cand[np.arange(n), j].astype(float)
    none_ok = ~np.isfinite(dist[np.arange(n), j])        # nothing allowed at all: leave the shift alone
    new = np.where(none_ok, shift, snapped - ref_pc)
    method, by_content, expected, asked = "interval", 0, None, None
    if ref["kind"] == "chord" and chroma is not None:
        idx, shifts, got, was = _chroma_shifts(shift, allowed, centre, sr, chroma)
        if len(idx):
            new[idx] = shifts
            method, by_content = "content", int(len(idx))
            expected, asked = float(np.mean(got)), float(np.mean(was))
    landed = np.mod(np.round(ref_pc + new).astype(int), 12)
    used = np.bincount(landed, minlength=12)
    return new, {"mode": mode, "ref": ref["kind"], "landed": used.tolist(), "chord_fallback_grains": n_fallback,
                 "moved_grains": int(np.sum(np.abs(new - shift) > 1e-9)), "method": method, "content_grains": by_content,
                 "expected_share": expected, "asked_share": asked}


# ---------------------------------------------------------------- the overlap-add kernel
def render_grains(src, plan, n_out, kind="hann", sr=44100):
    """Overlap-add the planned grains of `src` (samples, channels) into a float64 stereo buffer of exactly n_out samples.

    Each grain is placed at a FRACTIONAL onset: its window and its read position are worked out at (k - fraction), so a
    click train placed at known times comes back within a fraction of a sample. Reads are linear. Worked in chunks of
    grains with numpy; bincount does the adding. Every window other than hann also gets an equal-power fade of up to 2 ms
    on both edges, so no grain can click."""
    out = np.zeros((n_out, 2))
    G = len(plan["onset"])
    if G == 0:
        return out
    src = np.asarray(src, np.float32)
    if src.ndim == 1:
        src = src[:, None]
    sL = np.ascontiguousarray(src[:, 0])
    sR = np.ascontiguousarray(src[:, 1 if src.shape[1] > 1 else 0])
    n_src = len(sL)
    onset, a0, step, L = plan["onset"], plan["a0"], plan["step"], plan["length"]
    gl, gr = plan["gl"], plan["gr"]
    edge = EDGE_SEC * sr
    kmax = int(math.ceil(float(L.max()))) + 2
    per = max(1, CHUNK // kmax)
    for i in range(0, G, per):
        j = min(G, i + per)
        on, Lc = onset[i:j], L[i:j]
        i0 = np.floor(on).astype(np.int64)
        f = on - i0
        K = int(math.ceil(float(Lc.max()))) + 2
        k = np.arange(K, dtype=np.float64)
        tau = k[None, :] - f[:, None]
        inside = (tau >= 0.0) & (tau < Lc[:, None])
        u = np.where(inside, tau / Lc[:, None], 0.0)
        w = _window(kind, u)
        if kind != "hann":
            e = np.minimum(0.5 * Lc, edge)[:, None]
            w = w * np.sin(0.5 * np.pi * np.minimum(1.0, tau / e)) * np.sin(0.5 * np.pi * np.minimum(1.0, (Lc[:, None] - tau) / e))
        oi = i0[:, None] + np.arange(K)[None, :]
        valid = inside & (oi >= 0) & (oi < n_out)
        w = np.where(valid, w, 0.0)
        pos = a0[i:j, None] + step[i:j, None] * tau
        np.clip(pos, 0.0, n_src - 2.0001, out=pos)
        idx = pos.astype(np.int64)
        fr = (pos - idx).astype(np.float32)
        oi = np.clip(oi, 0, n_out - 1)
        base = int(oi.min())
        hi = int(oi.max())
        flat = (oi - base).ravel()
        for c, (s, gch) in enumerate(((sL, gl), (sR, gr))):
            val = s[idx] * (1.0 - fr) + s[idx + 1] * fr
            contrib = (val * w) * gch[i:j, None]
            out[base:hi + 1, c] += np.bincount(flat, weights=contrib.ravel(), minlength=hi - base + 1)
    return out


# ---------------------------------------------------------------- level
def _active_gain_raw(out, ref, sr):
    """The gain (dB, not limited) that brings the loud parts of `out` (frames within 20 dB of its loudest) to the source's
    mean power; None when either is silent."""
    frame = max(1, int(0.1 * sr))
    n = len(out) // frame
    if n < 1:
        return None
    p = np.mean(out[:n * frame].astype(np.float64) ** 2, axis=1).reshape(n, frame).mean(axis=1)
    top = float(p.max())
    if top <= 1e-12:
        return None
    act = float(np.mean(p[p > top * 0.01]))
    pr = float(np.mean(np.asarray(ref, np.float64) ** 2))
    if pr <= 1e-12:
        return None
    return float(10.0 * math.log10(pr / act))


def _active_gain_db(out, ref, sr):
    """_active_gain_raw held to plus or minus 12 dB (0 when there is nothing to match)."""
    raw = _active_gain_raw(out, ref, sr)
    return 0.0 if raw is None else float(np.clip(raw, -12.0, 12.0))


def hold_peak(y, sr, ceiling_db=-1.0):
    """(y, dB turned down): `y` made quieter by ONE gain, if its true peak is above the ceiling. No limiter and no copy of
    the whole take at 8x: the true peak is measured in blocks (audio.true_peak_db), so a long take needs no extra memory.
    The result is at or under the ceiling (checked again after the gain, and nudged down if the rounding left it above)."""
    y = np.nan_to_num(np.asarray(y, np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    tp = audio.true_peak_db(y, sr)
    total = 0.0
    for _ in range(4):
        if tp <= ceiling_db:
            break
        d = ceiling_db - tp - 0.01
        y = (y * np.float32(10.0 ** (d / 20.0))).astype(np.float32)
        total += d
        tp = audio.true_peak_db(y, sr)
    return y, float(total)


def resolve_ref(y, sr, values):
    """What key lock takes to be the source's main note: (ref dict, plain sentence). In order: the --root you gave, the one
    steady pitch found in the audio, else the root of the chord that plays where each grain reads (the key's tonic where
    there is no chord)."""
    if values["root"]:
        pc = pc_of_name(values["root"])
        return {"kind": "root", "pc": pc}, f"the note you gave ({_PC_NAMES[pc]})"
    midi, why = steady_pitch(y, sr)
    if midi is not None:
        return ({"kind": "detected", "midi": midi},
                f"the steady pitch found in the audio (MIDI {midi:.2f}, {_PC_NAMES[int(round(midi)) % 12]})")
    return {"kind": "chord"}, (f"no single steady note: {why}; so the source's own pitch content where each grain reads is measured "
                               f"and each grain's shift is chosen to put most of it on the allowed notes; where it has no clear notes "
                               f"(drums, noise, silence) the chord root there stands in, or the key's tonic where there is none")


def granulate_audio(y, sr, values, seed=1, take=1, n_out=None, song=None, out_t0=0.0, src_t0=0.0, ref=None, hits=None,
                    ref_lufs=None, chroma=None):
    """One take of the cloud. Returns (float32 stereo array of EXACTLY n_out samples, info dict).

    y         the source region (samples, channels)       sr   its sample rate
    values    resolved parameters (hypnomix.create.params.resolve(args, PARAMS, PRESETS))
    n_out     samples to make (default: the length of y)
    song      a Song built from the lead sheet, or None   out_t0 / src_t0   the song second the output / the source starts at
    ref       key-lock reference: {"kind": "root", "pc": 9} | {"kind": "detected", "midi": 57.1} | {"kind": "chord"};
              None works it out from the audio (resolve_ref)
    hits      [(second on the song's clock, strength 0-1)] for --trigger
    ref_lufs  the source's integrated loudness, if the caller measured it already (saves a measurement per take)
    chroma    source_chroma(y, sr), if the caller measured it already (key lock without a known note measures it otherwise)
    Loudness is matched to y unless values["match"] is off (info["match_limited"] says when the match hit its limit). The
    true peak is NOT held here: the caller does it with hold_peak (the command does, after any --lock put-back)."""
    y = np.asarray(y, np.float32)
    if y.ndim == 1:
        y = y[:, None]
    n_out = len(y) if n_out is None else int(n_out)
    if len(y) < 64:
        raise CreateError("the source is shorter than 64 samples: there is nothing to make grains from")
    if values["key_lock"] != "off":
        if song is None:
            raise CreateError("key lock needs the song's lead sheet (its keys and chords)")
        ref = ref or resolve_ref(y, sr, values)[0]
        if ref["kind"] == "chord" and chroma is None:
            chroma = source_chroma(y, sr)
    if values["trigger"] != "none" and (song is None or hits is None):
        raise CreateError("--trigger needs the song's lead sheet and its hits")
    g = R.rng(seed, take, 0, "granulate")
    plan, info = plan_grains(values, len(y), sr, n_out, g, song, out_t0, src_t0, ref, hits, chroma)
    raw = render_grains(y, plan, n_out, values["window"], sr)
    out = raw.astype(np.float32)
    del raw
    gain_db, wanted_db, limit_db = 0.0, None, None
    if values["match"] and np.any(out):
        if values["trigger"] != "none":
            wanted_db = _active_gain_raw(out, y, sr)
            limit_db = 12.0
            gain_db = 0.0 if wanted_db is None else float(np.clip(wanted_db, -limit_db, limit_db))
            out = (out * np.float32(10 ** (gain_db / 20.0))).astype(np.float32)
        elif ref_lufs is not None and len(out) >= int(0.4 * sr):
            lo = audio.dsp.lufs(np.asarray(out, np.float64), sr)               # the source's loudness was measured once, by the caller
            limit_db = MAX_GAIN_DB
            wanted_db = None if lo <= -69.0 else float(ref_lufs - lo)
            gain_db = 0.0 if wanted_db is None else float(np.clip(wanted_db, -limit_db, limit_db))
            out = (out * np.float32(10 ** (gain_db / 20.0))).astype(np.float32)
        else:
            limit_db = MAX_GAIN_DB
            out, gain_db = audio.loudness_match(out, y, sr, MAX_GAIN_DB)
            wanted_db = gain_db if abs(gain_db) < MAX_GAIN_DB - 1e-9 else None      # the clamp was hit: the wish is not known
    # the match was held back when it wanted more than the limit allows
    info["match_limited"] = None
    if limit_db is not None and (wanted_db is None and abs(gain_db) >= limit_db - 1e-9
                                 or wanted_db is not None and abs(wanted_db) > limit_db + 1e-9):
        info["match_limited"] = {"limit_db": float(limit_db), "wanted_db": None if wanted_db is None else float(wanted_db)}
    info["match_gain_db"] = float(gain_db)
    info["plan"] = plan
    out = np.array(audio.fit(out, n_out), np.float32)
    edge_fade(out, sr)                  # the cloud's first and last milliseconds: grains cut at the edge must not click
    info["silent"] = float(np.max(np.abs(out))) < SILENT_PEAK if out.size else True
    return out, info


# ---------------------------------------------------------------- locking bars of an audio take
def bars_span(song, bar0, bar1, out_t0, n_out, sr, what="--lock"):
    """Sample range (a, b) of bars bar0..bar1 inside an output that starts at song second out_t0 and is n_out samples long.
    A bar the output does not cover is one plain sentence."""
    a_sec = float(song.tm.sec(song.sheet_beat(bar0)))
    b_sec = float(song.tm.sec(song.sheet_beat(bar1 + 1)))
    a = int(round((a_sec - out_t0) * sr))
    b = int(round((b_sec - out_t0) * sr))
    tol = int(0.005 * sr)
    if a < -tol or b > n_out + tol:
        first = int(song.bar_index(song.tm.beat(out_t0))) + 1
        last = int(song.bar_index(song.tm.beat(out_t0 + n_out / sr - 1e-6))) + 1
        raise CreateError(f"{what} names bar {bar0 if a < -tol else bar1}, but this take covers only bars {first} to {last}")
    return max(0, a), min(n_out, b)


def previous_audio(run, sr, n_out):
    """The kept (else first) take of the earlier run of this command in --out, as float32 stereo, for --lock.
    A foundation helper for audio would be better (the foundation's own reads only MIDI); this one is local."""
    if not run.writing:
        raise CreateError("--lock keeps bars from the previous take written in --out: give --out DIR (the same folder as before)")
    prev = run.previous()
    wav = None
    if prev is not None:
        for t in prev["manifest"].get("takes", []):
            if t["n"] == prev["take"]:
                for f in t["files"]:
                    if f["kind"] == "wav" and (prev["folder"] / f["name"]).is_file():
                        wav = prev["folder"] / f["name"]
    if wav is None:
        raise CreateError(f"--lock found no earlier hypnomix {run.command} run in {run.out.name}: make one first with --out, "
                          f"then lock the bars you like")
    y, fsr = audio.load(wav, None, mono=False)
    if fsr != sr or len(y) != n_out:
        raise CreateError(f"the earlier take ({wav.name}) is {len(y) / fsr:.3f} s at {fsr} Hz but this one is "
                          f"{n_out / sr:.3f} s at {sr} Hz: --lock needs the same length and source")
    run._lock_used = True
    return audio.as_stereo(y).astype(np.float32)


def keep_locked_spans(new, old, spans, sr):
    """`new` with the sample ranges `spans` taken exactly from `old`. Just OUTSIDE each range the two are blended with an
    equal-power ramp of a few milliseconds, so a locked bar is untouched and its neighbours do not click."""
    n = len(new)
    x = max(1, int(LOCK_BLEND_SEC * sr))
    keep = np.zeros(n)
    for a, b in spans:
        if b <= a:
            continue
        keep[a:b] = 1.0
        lo = max(0, a - x)
        if a > lo:
            ramp = (np.arange(a - lo) + 0.5) / float(a - lo)
            keep[lo:a] = np.maximum(keep[lo:a], ramp)
        hi = min(n, b + x)
        if hi > b:
            ramp = 1.0 - (np.arange(hi - b) + 0.5) / float(hi - b)
            keep[b:hi] = np.maximum(keep[b:hi], ramp)
    gp, gn = np.sin(0.5 * np.pi * keep), np.cos(0.5 * np.pi * keep)
    out = old.astype(np.float64) * gp[:, None] + new.astype(np.float64) * gn[:, None]
    return out.astype(np.float32)


def merge_spans(spans):
    spans = sorted(spans)
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


# ---------------------------------------------------------------- the command
def say_clipped(run, v):
    """Say, at the top of the report, which values were out of range and what was used instead (the Settings list at the
    bottom says it too; a value that is quietly changed is easy to miss there)."""
    if v.clipped:
        run.say("Out of range, so changed: " + "; ".join(v.clipped) + ".")


def _need_sheet(v, a, run):
    why = []
    if v["bars"]:
        why.append("--bars")
    if v["length_bars"] > 0:
        why.append("--length-bars")
    if v["grain_note"]:
        why.append("--grain-note")
    if v["burst_note"] and v["trigger"] != "none":
        why.append("--burst-note")
    if v["key_lock"] != "off":
        why.append("--key-lock")
    if v["trigger"] != "none":
        why.append("--trigger")
    if run.lock:
        why.append("--lock")
    return why


def _source_path(a, sheet, sheet_path):
    if a.source:
        return Path(a.source).expanduser()
    mix = ((sheet or {}).get("source") or {}).get("mix") or ""
    if mix and sheet_path is not None:
        p = Path(mix).expanduser()
        for cand in ([p] if p.is_absolute() else [Path(sheet_path).parent / p, p]):
            if cand.is_file():
                return cand
    raise CreateError("give the audio file to granulate: hypnomix granulate AUDIO.wav [options]")


def main(argv=None):
    ap = O.parser("granulate", __doc__, PARAMS, PRESETS, takes=4)
    ap.add_argument("source", nargs="?", metavar="AUDIO", help="the audio file to granulate (default: the lead sheet's mix)")
    a = ap.parse_args(argv)
    v = P.resolve(a, PARAMS, PRESETS)
    run = O.Run.from_args("granulate", a, v)
    reasons = _need_sheet(v, a, run)
    if reasons and not a.sheet:
        raise CreateError(f"{' and '.join(reasons)} need{'s' if len(reasons) == 1 else ''} the song's lead sheet: give --sheet PATH "
                          f"(make one with hypnomix leadsheet)"
                          + (f". The {v.preset} preset sets some of these" if v.preset else ""))
    if v["length"] > 0 and v["length_bars"] > 0:
        raise CreateError("give --length (seconds) or --length-bars, not both")
    for flag, name in (("--length", "length"), ("--length-bars", "length_bars")):
        if (getattr(a, name, None) or 0) < 0:
            raise CreateError(f"{flag} {getattr(a, name):g} is below zero: give how long the output should be "
                              f"(leave it out to use the length of the source)")
    if v["root"]:
        pc_of_name(v["root"])                          # a typo is an error even when key lock is off
        if v["key_lock"] == "off":
            run.warn("--root only matters with --key-lock: it was ignored")
    sheet = run.load_sheet(required=False, need_chords=(v["key_lock"] == "chord"))
    song = Song(sheet) if sheet else None
    path = _source_path(a, sheet, run.sheet_path)
    say_clipped(run, v)
    y, sr = audio.load(path, None)
    # the region of the file we read from
    src_t0, bars_txt = 0.0, ""
    if v["bars"]:
        b0, b1 = parse_bars(v["bars"])
        run.check_bars([b0, b1], what="--bars")
        s0, s1 = audio.bars_to_samples(song.tm, b0, b1, sr, n_bars=song.n_bars)
        if s0 >= len(y):
            raise CreateError(f"bars {b0}-{b1} start at {s0 / sr:.1f} s but {path.name} is only {len(y) / sr:.1f} s long")
        s1 = min(s1, len(y))
        y = y[s0:s1]
        src_t0 = s0 / float(sr)
        bars_txt = f", bars {b0}-{b1}"
    if len(y) < 64:
        raise CreateError("the source region is almost empty: there is nothing to make grains from")
    if float(np.max(np.abs(y))) < SILENT_PEAK:
        raise CreateError(f"the source {'region ' if bars_txt else ''}is silent ({path.name}{bars_txt}: its loudest sample is "
                          f"below -80 dBFS), so every grain would be silence: choose other audio or other --bars")
    # the output: how long, and where it sits on the song's clock
    out_t0 = src_t0
    n_region = len(y)
    # the reading point lives in the part of the source that has sound: silence before the first note and after the last
    # one is skipped, so a vocal that starts after a long rest still makes a cloud (the output keeps the region's length)
    first, last = sounding_span(y, sr)
    if first >= TRIM_MIN_SEC * sr or n_region - last >= TRIM_MIN_SEC * sr:
        if last - first < 64:
            raise CreateError(f"the source {'region ' if bars_txt else ''}is silent except for a click ({path.name}{bars_txt}): "
                              f"choose other audio or other --bars")
        y = y[first:last]
        src_t0 += first / float(sr)
        run.say(f"Reading from the part of the source that has sound: {src_t0:.2f} s to {src_t0 + len(y) / sr:.2f} s of the file "
                f"(skipped {first / sr:.1f} s of silence before it and {(n_region - last) / sr:.1f} s after it). "
                f"--position and --scan work inside that part.")
    if v["length_bars"] > 0:
        start_bar = parse_bars(v["bars"])[0] if v["bars"] else 1
        sec0 = float(song.tm.sec(S.beat_of(sheet, start_bar)))
        sec1 = float(song.tm.sec(S.beat_of(sheet, start_bar + v["length_bars"])))
        n_out = max(1, int(round((sec1 - sec0) * sr)))
    elif v["length"] > 0:
        n_out = max(1, int(round(v["length"] * sr)))
    else:
        n_out = n_region
    run.title(f"{path.name}{bars_txt} -> {n_out / sr:.2f} s of grains")
    # key lock reference
    ref, chroma, own_share = None, None, None
    if v["key_lock"] != "off":
        ref, ref_text = resolve_ref(y, sr, v)
        if ref["kind"] == "chord":
            chroma = source_chroma(y, sr)
            run.say(f"Key lock ({v['key_lock']}): the source has {ref_text}.")
            own_share = key_share(y, sr, song, src_t0, v["key_lock"], chroma)
        else:
            run.say(f"Key lock ({v['key_lock']}): the source's main note is {ref_text}.")
    # the hits
    hits = None
    if v["trigger"] != "none":
        if v["trigger"] == "bar":
            hits = [(float(song.tm.sec(b["beat0"])) - out_t0, 1.0) for b in sheet["bars"]]
        else:
            lst = S.hits(sheet, v["trigger"])
            if not lst:
                raise CreateError(f"the lead sheet holds no {v['trigger']} hits (hypnomix leadsheet reads them from the drums)")
            hits = [(float(song.tm.sec(h["beat"])) + float(h.get("offset_ms", 0.0)) / 1000.0 - out_t0,
                     float(h.get("strength", 0.8))) for h in lst]
        run.say(f"Trigger: grains fire on {v['trigger']} {'lines' if v['trigger'] == 'bar' else 'hits'}"
                f" ({len(hits)} in the song).")
    if v["trigger"] != "none" and v["burst_at"] == "end":
        run.say("Bursts build up to each hit and stop on it.")
    if v["scan"] == 0.0:
        run.say("The reading point is frozen: every grain re-reads the same moment of the source.")
    lock_prev, lock_spans = None, []
    if run.lock:
        lock_prev = previous_audio(run, sr, n_out)
        lock_spans = merge_spans([bars_span(song, b, b, out_t0, n_out, sr) for b in run.lock])
    infos = []
    ref_lufs = None
    if v["match"] and v["trigger"] == "none" and len(y) >= int(0.4 * sr):
        ly = float(audio.dsp.lufs(np.asarray(y, np.float64), sr))
        ref_lufs = ly if ly > -69.0 else None
    refused = []
    for take in run.take_numbers():
        out, info = granulate_audio(y, sr, v, run.seed, take, n_out, song, out_t0, src_t0, ref, hits, ref_lufs, chroma)
        if lock_prev is not None:
            out = keep_locked_spans(out, lock_prev, lock_spans, sr)
        n = info["grains"]
        per_s = n / (n_out / float(sr))
        if float(np.max(np.abs(out))) < SILENT_PEAK:                      # silence is never written, and never given a level
            if info["mode"] == "trigger" and not info["hits_used"]:
                why = (f"no {v['trigger']} {'line' if v['trigger'] == 'bar' else 'hit'} falls inside the part of the song this "
                       f"output covers ({out_t0:.1f} s to {out_t0 + n_out / sr:.1f} s): lengthen it with --length or "
                       f"--length-bars, or choose other --bars")
            else:
                why = ("the source has no sound where the reading point goes. Move --position, raise --spray-ms or --scan, "
                       "or choose other audio or other --bars")
            run.say(f"take {take}: silent ({n} grains, none made a sound), so it was not written")
            refused.append((take, why))
            continue
        out, down_db = hold_peak(out, sr, -1.0)
        tp = audio.true_peak_db(out, sr)
        if len(out) < int(0.4 * sr):                                      # the loudness meter reads 400 ms blocks: shorter audio gets its floor, -70, not a measure
            lufs, lufs_text = None, "too short to measure loudness"
        else:
            lufs = round(float(audio.dsp.lufs(np.asarray(out, np.float64), sr)), 2)
            lufs_text = f"{lufs:.1f} LUFS"
        line = (f"take {take}: {n} grains ({per_s:.0f} per second, about {info['nominal_overlap']:.1f} sounding at once), "
                f"{len(out) / sr:.3f} s, level {info['match_gain_db']:+.1f} dB to match, true peak {tp:.1f} dBTP, {lufs_text}")
        ml = info["match_limited"]
        if ml:
            line += (f"\n         the loudness match is held to {ml['limit_db']:+.0f} dB"
                     + (f" (it wanted {ml['wanted_db']:+.1f} dB)" if ml["wanted_db"] is not None else "")
                     + (": this take is quieter than the source" if info["match_gain_db"] > 0 else ": this take is louder than the source"))
        if down_db < -0.005:
            line += (f"\n         turned down {-down_db:.1f} dB to stay under -1 dBTP (one gain, no limiter), "
                     f"so it is {-down_db:.1f} dB quieter than the match")
        if info["key_lock"]:
            kl = info["key_lock"]
            used = ", ".join(f"{_PC_NAMES[i]} {c}" for i, c in sorted(enumerate(kl["landed"]), key=lambda x: -x[1]) if c)
            if kl["method"] == "content":
                line += (f"\n         key lock: {kl['content_grains']} of {n} grains had their shift chosen from what the source plays where "
                         f"they read (expected {kl['expected_share'] * 100:.0f}% of it on the allowed notes, against "
                         f"{kl['asked_share'] * 100:.0f}% without the lock)")
                if n - kl["content_grains"]:
                    line += f"; the other {n - kl['content_grains']} read no clear notes and used the chord root there"
            else:
                line += f"\n         key lock: the source's note landed on {used}"
            if kl["chord_fallback_grains"]:
                line += f" ({kl['chord_fallback_grains']} grains had no chord and used the scale)"
            got = key_share(out, sr, song, out_t0, v["key_lock"])
            if got:
                line += (f"\n         measured on this take: {got[0] * 100:.0f}% of its pitch content is on the "
                         f"{'chord' if v['key_lock'] == 'chord' else 'scale'} notes (chance {got[1] * 100:.0f}%")
                if own_share:
                    line += f"; the source on its own chords {own_share[0] * 100:.0f}%"
                line += "; overtones count against every sound, so 100% is out of reach)"
        if info["mode"] == "trigger":
            line += f"\n         {info['hits_used']} bursts"
        if info["reversed"]:
            line += f"\n         {info['reversed']} grains play backwards"
        run.say(line)
        run.write_wav(f"take-{take}.wav", out, sr, take=take, grains=n)
        infos.append({"take": take, "grains": n, "grains_per_second": round(per_s, 2), "true_peak_db": round(float(tp), 2),
                      "lufs": lufs, "match_gain_db": round(info["match_gain_db"], 2), "seconds": round(len(out) / sr, 4),
                      "match_limited": ml, "turned_down_db": round(-down_db, 2)})
    if refused and len(refused) == len(run.take_numbers()):
        raise CreateError(f"every take came out silent, so nothing was written: {refused[0][1]}")
    for take, _ in refused:
        run.warn(f"take {take} came out silent and was not written (the other takes were)")
    if run.lock:
        run.say(f"Bars kept from the earlier take: {O._ranges(run.lock)} (copied exactly).")
    if v["match"]:
        run.say("Loudness matched to the source region" + (" (the bursts' level, not the whole file)." if hits is not None else "."))
    run.say("Checked by measurement: length, grain count, true peak, loudness. Nothing here was judged by ear.")
    run.finish({"takes_info": infos, "sample_rate": sr, "output_samples": n_out, "clipped": list(v.clipped)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
