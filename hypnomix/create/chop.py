"""hypnomix chop: re-cut a recording on its own hits and play the pieces in a new order, on the song's own groove.

    hypnomix chop SRC --sheet sheet.json [--bars 5-12] [--chaos 25] [--seed 1] [--takes 4] [--out DIR]

SRC is a recording of the song's own time line: a drum stem, a vocal, or the whole mix, starting where the lead sheet's
clock starts. Chop cuts the chosen bars (the whole song by default) into slices, then plays the slices again in the
places where the song's own hits fell. The loop is exactly as long as the bars you chose, every slice lands on the spot
it is given (a slice that moves to another hit's place takes that hit's own timing, so the groove stays), and the
first beat and the backbeat stay where they were unless chaos is high.

Slicing (--slices)
    hits        cut at the audio's own hits (the default). Each slice starts a hair before its hit, so the front of the
                hit is never clipped. --min-ms sets the shortest slice (drums 40 ms, vocal 120, anything else 60).
    grid        cut on the sheet's grid: 1/4, 1/8, 1/16, 1/32 or the triplets 1/8t, 1/16t (--grid), with the song's own
                swing. A cell is cut earlier by how early the sheet's measured players hit at that place (up to 20 ms), so a
                hit played ahead of the grid is whole in its own cell. A slice that moves to another place takes that
                place's measured timing from the lead sheet.
    syllables   for a sung part: cut where a new sound starts (a rise in the sound's own spectrum, a change of sung pitch
                held for 50 ms, or a voice coming in), with a 15 ms lead-in so a consonant is not cut.

--chaos 0..100 is the main control. 0 returns the original, sample for sample. Low values keep the downbeat and the
backbeat slices where they were and only vary what is in between; the busiest changes cluster at the end of each
phrase (--phrase-bars, --phrase-shape); at 100 almost everything may move and even the anchors may go (--keep-anchors).

Re-ordering engines (each is a share 0..1 of what chaos touches)
    --shuffle   shuffle slices within the bar          --swap   swap neighbouring slices
    --chain     a re-ordering learned from the original's own order: the slices are grouped by sound, and which group
                tends to follow which is counted from the order they came in (a first-order chain). A slice is only
                taken from the same phrase (--phrase-bars bars), never from far away in the song.
    --cycle L   an odd-length loop: L slices (3, 5, 7...) are picked from the source's own plain bar (the bar with the most
                kinds of sound, spread evenly across it, so the kit is in the loop) and play in turn at the hits' places,
                started on the first downbeat, so the loop drifts against the bar lines. It steps through the places the
                hits already have; it does not make new ones (use --slices grid for steps of an even grid).
Treatments of one slot
    --repeat    a beat repeat: the slot is shared by repeats of the slice's front (--repeat-grid, --repeat-count), each one
                quieter (--repeat-decay dB) and lower (--repeat-pitch semitones)
    --stutter   even repeats      --roll   repeats that speed up or slow down (--roll-accel, --roll-dir, --roll-steps)
    --reverse   play the slice backwards      --dropout   leave the slot silent
    --pitch     re-pitch a slice to a note of the song's scale (--pitch-to chord: a tone of the chord instead), up to
                --pitch-range semitones; a sung slice keeps its vowel colour (Rubber Band), an unpitched one (a hat)
                moves by a step of the key and is sped up or slowed down like tape
Bar-wide moves (a share per bar, busiest at the end of a phrase)
    --halftime  the bar at half speed (tape, or pitch held)       --tapestop  the last beat winds down to stop at the bar line
    --gate      a rhythmic gate (a Euclidean pattern, smooth edges); the downbeat and backbeat hits that are kept pass
--smear lets a long slice ring over the next place; by default it is cut there with a short fade.

What it reads: SRC (a recording), the lead sheet (bars, tempo map, swing, measured feel, key; chords for --pitch-to chord and for
the chord check of a sung part, below). A silent SRC is refused with a sentence.
What it writes (only with --out DIR, new files, in DIR/chop-N/): per take N the audio chop-take-N.wav (exactly the length of
the chosen bars, true peak at or under -1 dBTP, loudness matched to the source), chop-take-N.map.json (which source slice
plays where, enough to render the audio again) and chop-take-N.mid (one note per slice played, for a sampler: the note is the
base note plus the slice number, so a part of 92 slices or fewer is one track. A longer one goes into banks of 92 slices, one
track per bank, so a note never means two slices; --bars chooses fewer bars. The MIDI follows half-time, tape stop and gate
bars (their notes move or drop out like the sound) but not a reversed or re-pitched slice, which only its tag says, and the
velocity is the level); once per run chop-slices.json (every slice: start, end, hit, bar, beat, timing against the grid, kind,
sound features, and the MIDI bank and note it plays on) and chop-source.wav (the chosen bars as cut, to load in the sampler). Each file
has a .prov.json and the run has manifest.json. Without --out it only prints what it would make. Every slice has its own short fades,
but a take's first and last samples are the source's own: a take is a cut of your recording, not a faded loop, so its ends are not
faded (a take that starts or ends mid-sound can click when dropped in at a bar line: fade it in your DAW if it does). Audio is 24-bit
(32-bit float with --float); a take that came out unchanged is the source as it is, and is written as float.
--lock 3,4 keeps those bars' plays as the previous take in --out had them (same source, bars and slicing) and makes the rest
again. The loudness match is made again over the whole take, so the kept bars are the same plays at a level that may differ by a
fraction of a dB, not the same samples.
A sung part (--material vocal) that is re-ordered is checked against the chords: the moved slices that have a clear pitch and
are not a tone of the chord where they now sit are counted in the report (nothing is changed; --pitch-to chord and --pitch
re-pitch them). The report lists only the settings you or a preset changed. A take that needed more than 3 dB of loudness
match, or could not reach the source's loudness under -1 dBTP, says so.
What it never does: change SRC or the sheet, write over a file, quantise your timing (a hit keeps its own position; no random
timing is added), use a model, a sample or a loop that it did not cut from your own recording, or send anything anywhere.
A take that came out the same as the source is the source, untouched, and is written as a 32-bit file.
What is checked is measured (lengths, joins, peaks, loudness, the slice map against the audio); nothing is judged by ear.
"""
import hashlib
import json
import math
import re
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, audio, notes as N, out as O, params as P, rng as R, sheet as S
from hypnomix.create.params import Param

# ---------------------------------------------------------------- the settings
GRIDS = {"1/4": 1.0, "1/8": 0.5, "1/16": 0.25, "1/32": 0.125, "1/8t": 1.0 / 3.0, "1/16t": 1.0 / 6.0}
MATERIAL_MIN_MS = {"drums": 40.0, "vocal": 120.0, "any": 60.0}

PARAMS = {
    "chaos": Param(25, 0, 100, 1, "int", "the main control: how much changes (0 returns the original, 100 moves almost everything)"),
    "material": Param("drums", kind="choice", choices=("drums", "vocal", "any"),
                      help="what the recording is (sets the shortest slice and how slices are told apart)"),
    "slices": Param("hits", kind="choice", choices=("hits", "grid", "syllables"), help="how the recording is cut"),
    "grid": Param("1/16", kind="choice", choices=tuple(GRIDS), help="the cell of --slices grid"),
    "bars": Param("", kind="str", help="the bars to chop, like 5-12 or 5 (default: the whole song)"),
    "min_ms": Param(0.0, 0.0, 1000.0, 5.0, "float", "the shortest slice, 0 chooses by material", unit="ms"),
    "swing": Param(0.0, 0.0, 0.75, 0.01, "float", "where the off-beat eighth falls in the grid (0.5 straight); 0 takes the song's own measured swing"),
    "keep_anchors": Param("auto", kind="choice", choices=("auto", "always", "never"),
                          help="the downbeat and backbeat slices: auto pins them up to chaos 50 and frees them by 100"),
    "phrase_bars": Param(4, 1, 16, 1, "int", "bars in a phrase: changes are quiet at its start and busiest at its end"),
    "phrase_shape": Param(0.7, 0.0, 1.0, 0.05, "float", "how strongly the phrase shapes the changes (0 flat)"),
    "shuffle": Param(0.8, 0.0, 1.0, 0.05, "float", "share of re-ordering done by shuffling within the bar"),
    "swap": Param(0.6, 0.0, 1.0, 0.05, "float", "share of re-ordering done by swapping neighbours"),
    "chain": Param(0.5, 0.0, 1.0, 0.05, "float", "share of re-ordering that follows the original's own slice order"),
    "cycle": Param(0, 0, 13, 1, "int", "an odd-length loop of this many steps over the bar (0 off, 2 to 13)"),
    "repeat": Param(0.3, 0.0, 1.0, 0.05, "float", "share of slots that become a beat repeat"),
    "repeat_grid": Param("1/16", kind="choice", choices=tuple(GRIDS), help="the grid a repeat divides its slot by"),
    "repeat_count": Param(4, 2, 16, 1, "int", "the most repeats in a slot"),
    "repeat_decay": Param(3.0, 0.0, 12.0, 0.5, "float", "each repeat is this much quieter", unit="dB"),
    "repeat_pitch": Param(0.0, 0.0, 4.0, 0.25, "float", "each repeat is this much lower, like a slowing tape", unit="semitones"),
    "stutter": Param(0.25, 0.0, 1.0, 0.05, "float", "share of slots that become an even stutter"),
    "stutter_count": Param(6, 2, 32, 1, "int", "repeats in a stutter"),
    "roll": Param(0.2, 0.0, 1.0, 0.05, "float", "share of slots that become a roll (repeats that speed up or slow down)"),
    "roll_steps": Param(8, 3, 32, 1, "int", "repeats in a roll"),
    "roll_accel": Param(0.8, 0.5, 0.99, 0.01, "float", "each repeat is this fraction of the one before (smaller is faster)"),
    "roll_dir": Param("speed_up", kind="choice", choices=("speed_up", "slow_down", "alternate"), help="whether a roll speeds up or slows down"),
    "roll_gain": Param(6.0, 0.0, 18.0, 0.5, "float", "a roll swells (or fades) by this much", unit="dB"),
    "reverse": Param(0.15, 0.0, 1.0, 0.05, "float", "share of slots played backwards"),
    "dropout": Param(0.1, 0.0, 1.0, 0.05, "float", "share of slots left silent"),
    "pitch": Param(0.0, 0.0, 1.0, 0.05, "float", "share of slices re-pitched to the song's scale"),
    "pitch_to": Param("scale", kind="choice", choices=("scale", "chord"), help="re-pitch to the key's notes, or to the chord's tones"),
    "pitch_range": Param(5, 1, 12, 1, "int", "the most a slice moves", unit="semitones"),
    "pitch_mode": Param("auto", kind="choice", choices=("auto", "tape", "formant"),
                        help="tape (speed changes with pitch) or formant (length and vowel colour kept); auto: tape for drums, formant for a vocal"),
    "halftime": Param(0.0, 0.0, 1.0, 0.05, "float", "share of bars played at half speed"),
    "halftime_mode": Param("tape", kind="choice", choices=("tape", "held"), help="half speed with the pitch dropping, or with the pitch held"),
    "tapestop": Param(0.0, 0.0, 1.0, 0.05, "float", "share of bars that wind down to a stop at the bar line"),
    "tapestop_beats": Param(1.0, 0.25, 2.0, 0.25, "float", "how long the wind-down lasts", unit="beats"),
    "gate": Param(0.0, 0.0, 1.0, 0.05, "float", "share of bars given a rhythmic gate"),
    "gate_grid": Param("1/16", kind="choice", choices=tuple(GRIDS), help="the step of the gate"),
    "gate_density": Param(0.6, 0.1, 1.0, 0.05, "float", "how much of the gate is open (a Euclidean pattern)"),
    "gate_smooth_ms": Param(3.0, 1.0, 10.0, 0.5, "float", "the gate's edges", unit="ms"),
    "smear": Param(0.0, 0.0, 1.0, 0.05, "float", "how much of a slice's tail may ring over the next place (0 cuts it there)"),
    "fade_in_ms": Param(3.0, 0.5, 20.0, 0.5, "float", "the equal-power fade into a slice (taken from just before it, so the hit is whole)", unit="ms"),
    "fade_out_ms": Param(20.0, 1.0, 60.0, 1.0, "float", "the equal-power fade out of a slice that is cut", unit="ms"),
    "match": Param(True, kind="bool", help="match the loudness of the result to the source"),
    "base_note": Param(36, 0, 100, 1, "int", "the note number of slice 0 in the MIDI part (slice n is this plus n)"),
}
PRESETS = {
    "gentle": {"chaos": 15, "repeat": 0.0, "stutter": 0.0, "roll": 0.0, "reverse": 0.0, "dropout": 0.0,
               "_desc": "light re-ordering only: shuffles, swaps and the original's own order"},
    "glitch": {"chaos": 60, "repeat": 0.4, "stutter": 0.35, "roll": 0.3, "reverse": 0.25, "dropout": 0.2, "gate": 0.2,
               "_desc": "stutters, rolls, reversed slices, drop-outs and a gate"},
    "polymeter": {"chaos": 80, "cycle": 5, "shuffle": 0.0, "swap": 0.0, "chain": 0.0, "repeat": 0.0, "stutter": 0.0,
                  "roll": 0.0, "reverse": 0.0, "dropout": 0.0, "phrase_shape": 0.0,
                  "_desc": "a 5-step loop cycling against the bar and nothing else"},
    "vocal": {"material": "vocal", "slices": "syllables", "chaos": 40, "pitch": 0.5, "pitch_to": "chord", "repeat": 0.1,
              "stutter": 0.15, "roll": 0.0, "reverse": 0.1, "dropout": 0.1,
              "_desc": "sung syllables re-ordered and re-pitched to the chords, vowel colour kept"},
    "fill": {"chaos": 45, "tapestop": 0.5, "roll": 0.4, "halftime": 0.2,
             "_desc": "the end of each phrase winds down, rolls or drops to half speed"},
    "bon-iver-op1": {"chaos": 55, "repeat": 0.3, "stutter": 0.45, "roll": 0.15, "reverse": 0.25, "dropout": 0.2,
                     "halftime": 0.25, "halftime_mode": "tape", "fade_in_ms": 1.0, "fade_out_ms": 4.0, "smear": 0.0,
                     "_desc": "abrupt OP-1 style rhythmic micro-chops, reverses and tape half-speed flips"},
    "bon-iver-varispeed": {"chaos": 40, "pitch": 0.65, "pitch_to": "chord", "halftime": 0.35, "halftime_mode": "tape",
                           "tapestop": 0.2, "reverse": 0.15, "repeat": 0.2, "fade_in_ms": 2.0, "fade_out_ms": 12.0,
                           "_desc": "chord-locked varispeed tape flips and pitched-out rhythmic slices"},
}

FLOOR, GAMMA = 0.1, 2.0            # the phrase curve: m(p) = FLOOR + (1 - FLOOR) * p ** GAMMA
MIN_PART_MS = 3.0                  # no repeat is shorter than this
MIN_SEGMENT = 48                   # a slice cut down to fewer samples than this (about 1 ms) is left out
ANCHOR_TOL = 0.2                   # beats: how close a slot must be to the downbeat or backbeat to be an anchor
TAPE_END_RATE = 0.05               # a tape stop has slowed to this fraction of full speed at the bar line
TONAL_CLARITY = 0.6
SILENT = 1e-5                      # a recording whose highest sample is this low (-100 dBFS) is silence
LOUD_UP_DB = 3.0                   # the loudness match raised a take by more than this: say so
PC_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
EARLY_MARGIN_MS = 1.0              # and a little more, since a hit is never exactly as early as its average
EARLY_CAP_MS = 20.0                # a grid cell is cut at most this much before its place


# ---------------------------------------------------------------- the source and its slices
class Source:
    """The chosen bars of the recording, cut into slices and slots. Plain attributes; see analyse()."""


def _parse_bars(text, n_bars):
    if not text or not str(text).strip():
        return None
    m = re.match(r"^\s*(\d+)\s*(?:[-:]\s*(\d+))?\s*$", str(text))
    if not m:
        raise CreateError(f"can't read the bars {text!r} (write them like 5-12 or 5)")
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else a
    if a < 1 or b < a:
        raise CreateError(f"--bars {text}: bars count from 1 and a range goes upward")
    if b > n_bars:
        raise CreateError(f"--bars {text} names bar {b} but the song has {n_bars} bar{'s' if n_bars != 1 else ''}")
    return a, b


def _mono(x):
    return np.asarray(x, np.float64).mean(axis=1)


def _grid_swing(sheet, v):
    if float(v["swing"]) > 0:
        return float(v["swing"]), "set by you"
    roles = (sheet.get("feel") or {}).get("roles") or {}
    for r in ("hat", "snare", "kick", "other", "voice", "bass"):
        rf = roles.get(r)
        if rf and rf.get("n", 0) > 0 and rf.get("swing"):
            return float(rf["swing"]), f"measured on the {r}"
    return 0.5, "straight (nothing measured)"


def load_region(path, sheet, tm, bars_text, name=None):
    """(region, sr, bar0, bar1, start_sample, notes): the chosen bars of the recording as float32 (samples, channels)."""
    y, sr = audio.load(path)
    n_bars = len(sheet["bars"])
    given = _parse_bars(bars_text, n_bars)
    name = name or Path(path).name
    notes = []
    tol = int(0.25 * sr)
    if given:
        bar0, bar1 = given
    else:
        bar0, bar1 = 1, n_bars
        while bar1 > bar0 and audio.bars_to_samples(tm, bar0, bar1, sr, n_bars)[1] > len(y) + tol:
            bar1 -= 1
        if bar1 < n_bars:
            notes.append(f"{name} is {len(y) / sr:.1f} s long, so only bars {bar0} to {bar1} of the song's {n_bars} are used")
    a, b = audio.bars_to_samples(tm, bar0, bar1, sr, n_bars)
    if a >= len(y) or b > len(y) + tol:
        raise CreateError(f"{name} is {len(y) / sr:.1f} s long but bars {bar0} to {bar1} run from {a / sr:.1f} s to {b / sr:.1f} s: "
                          f"is the recording the whole song, starting at the lead sheet's time zero?")
    x = y[a:b]
    if len(x) < b - a:
        x = np.concatenate([x, np.zeros((b - a - len(x), x.shape[1]), x.dtype)])
        notes.append(f"{name} ends {(b - a - (len(y) - a)) / sr * 1000:.0f} ms before bar {bar1} does: padded with silence")
    return np.ascontiguousarray(x, dtype=np.float32), sr, bar0, bar1, a, notes


def _attack(mono, a, b, sr):
    """The sample where a slice's hit begins: the first time it reaches a quarter of its early peak."""
    L = min(b - a, int(0.04 * sr))
    if L < 2:
        return a
    seg = np.abs(mono[a:a + L])
    pk = float(seg.max())
    if pk <= 0.0:
        return a
    return a + int(np.argmax(seg >= 0.25 * pk))


def _zero_before(mono, i, snap):
    """Move a cut earlier (never later) to a zero crossing within snap samples."""
    lo = max(0, i - snap)
    seg = mono[lo:i + 1]
    if len(seg) > 1:
        zc = np.nonzero(np.signbit(seg[:-1]) != np.signbit(seg[1:]))[0]
        if len(zc):
            return lo + int(zc[-1])
    return i


def slices_hits(x, sr, min_ms):
    mono = _mono(x)
    return [(a, b, _attack(mono, a, b, sr)) for a, b in audio.onset_slices(x, sr, min_ms=min_ms)]


def _early_ms(sheet, bib):
    """How early the song's own players hit at a place in the bar (ms, 0 or more): the earliest measured role there."""
    early = 0.0
    for role in ("kick", "snare", "hat", "other", "voice"):
        rf, measured = S.feel_role(sheet, role)
        if measured:
            early = max(early, -S.feel_offset_ms(rf, bib))
    return min(early + EARLY_MARGIN_MS, EARLY_CAP_MS) if early > 0.05 else 0.0


def slices_grid(x, sr, tm, grid, bar0, bar1, start, swing, cell_beats, sheet=None):
    """Cells of the grid across the chosen bars (cumulative rounding, so the cells tile the audio exactly). A cell is cut
    earlier by how early the song's own players hit at that place (from the lead sheet's measured feel), so a hit played
    ahead of the grid is whole in its own cell; the slice's hit stays at the grid position itself."""
    n = len(x)
    cells = []
    for bar in range(bar0, bar1 + 1):
        b_start = float(tm.bar_beat(bar))
        nb = float(grid.length(bar))
        k = 0
        while k * cell_beats < nb - 1e-9:
            pos = k * cell_beats
            whole = math.floor(pos + 1e-9)
            frac = pos - whole
            sw = swing if abs(cell_beats * 3 - round(cell_beats * 3)) > 1e-6 and cell_beats < 1.0 else 0.5
            inb = whole + (S.swung(frac, sw) if frac > 1e-9 else 0.0)
            e = int(round(float(tm.sec(b_start + inb)) * sr)) - start
            cells.append((min(max(e, 0), n), inb))
            k += 1
    nominal = {}
    for e, inb in cells:
        nominal.setdefault(e, inb)
    edges = sorted(nominal)
    if not edges or edges[0] != 0:
        nominal.setdefault(0, 0.0)
        edges = [0] + edges
    cuts = []
    for i, e in enumerate(edges):
        lead = 0
        if i > 0 and sheet is not None:
            room = (e - edges[i - 1]) // 2                           # never more than half the cell before
            lead = min(int(round(_early_ms(sheet, nominal[e]) / 1000.0 * sr)), room)
        cuts.append(e - lead)
    ends = cuts[1:] + [n]
    return [(c, b, e) for c, b, e in zip(cuts, ends, edges) if b > c]


def _f0_steps(f, tf, w=8):
    """Times where the sung pitch steps by more than 80 cents and holds the new pitch for about 50 ms."""
    from scipy.ndimage import median_filter
    midi = 69.0 + 12.0 * np.log2(np.maximum(f, 1.0) / 440.0)
    midi = median_filter(midi, size=5, mode="nearest")
    out = []
    for i in range(w, len(midi) - w):
        d = abs(float(np.median(midi[i:i + w]) - np.median(midi[i - w:i])))
        if d > 0.8:
            out.append((i, d))
    cuts, run = [], []                                     # one cut per step: the biggest difference in a run of neighbours
    for i, d in out:
        if run and i - run[-1][0] > 2:
            cuts.append(max(run, key=lambda t: t[1]))
            run = []
        run.append((i, d))
    if run:
        cuts.append(max(run, key=lambda t: t[1]))
    return [float(tf[i]) for i, _ in cuts]


def slices_syllables(x, sr, min_ms):
    """Cuts where a new sound starts in a sung part: onsets of the spectrum (spectral flux with a max filter), pitch steps
    held for 50 ms, and a voice coming in from near silence. Returns (a, b, onset) with a 15 ms lead-in before the onset."""
    import librosa
    n = len(x)
    mono = _mono(x)
    sr2 = 22050
    y = librosa.resample(mono.astype(np.float32), orig_sr=sr, target_sr=sr2) if sr != sr2 else mono.astype(np.float32)
    hop = 110
    env = librosa.onset.onset_strength(y=y, sr=sr2, hop_length=hop, lag=2, max_size=3, n_fft=1024, n_mels=138, fmin=27.5,
                                       fmax=10000, aggregate=np.max)
    pk = librosa.onset.onset_detect(onset_envelope=env, sr=sr2, hop_length=hop, units="frames")
    cands = []
    pk_t, pk_s = np.zeros(0), np.zeros(0)
    ref = 1e-9
    if len(pk):
        pk_t, pk_s = pk * hop / float(sr2), env[pk]
        ref = max(float(np.percentile(pk_s, 75)), 1e-9)
        for t, s_ in zip(pk_t, pk_s):
            if s_ >= 1.25 * ref:                              # a clear rise, not the wobble inside a held vowel
                cands.append((float(t), 1.0 + min(float(s_) / ref, 3.0) * 0.2))
    hop2 = 128
    if len(y) > 1024 + hop2:
        f = librosa.yin(y, fmin=70, fmax=1000, sr=sr2, frame_length=1024, hop_length=hop2)
        rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=hop2)[0]
        m = min(len(rms), len(f))
        f, rms = f[:m], rms[:m]
        tf = librosa.times_like(f, sr=sr2, hop_length=hop2)
        voiced = rms > 0.1 * max(float(rms.max()), 1e-9)
        last = float(np.median(f[voiced])) if voiced.any() else 200.0
        # silence makes no pitch step: hold the last voiced pitch (a vectorised forward fill, no per-frame Python loop)
        held = np.where(voiced, np.arange(m), -1)
        np.maximum.accumulate(held, out=held)
        ff = np.where(held >= 0, f[np.maximum(held, 0)], last)
        for t in _f0_steps(ff, tf):
            i = int(np.searchsorted(tf, t))
            if voiced[max(0, i - 8)] and voiced[min(m - 1, i + 7)]:
                near = [(abs(pt - t), pt) for pt, ps in zip(pk_t, pk_s) if abs(pt - t) <= 0.12 and ps >= 0.5 * ref]
                cands.append((min(near)[1] if near else t, 2.0))      # a step is placed on the onset that caused it
        for i in np.nonzero(voiced[1:] & ~voiced[:-1])[0] + 1:
            cands.append((float(tf[i]), 1.5))
    cands.sort(key=lambda c: -c[1])
    min_s = min_ms / 1000.0
    kept = []
    for t, _score in cands:
        if t < min_s or t >= n / float(sr) - 0.5 * min_s:
            continue
        if all(abs(t - k) >= min_s for k in kept):
            kept.append(t)
    kept.sort()
    pre = int(0.015 * sr)
    snap = int(0.003 * sr)
    cuts, onsets = [0], [0]
    for t in kept:
        o = int(round(t * sr))
        c = _zero_before(mono, max(cuts[-1] + 1, o - pre), snap)
        if c <= cuts[-1] or n - c < 2:
            continue
        cuts.append(c)
        onsets.append(o)
    ends = cuts[1:] + [n]
    return [(c, e, max(c, min(o, e - 1))) for c, e, o in zip(cuts, ends, onsets)]


def _band_features(mono, a, att, b, sr):
    L = min(b - att, int(0.1 * sr))
    seg = mono[att:att + max(L, 0)]
    if len(seg) < 8:
        return 0.0, 0.0, 0.0, 0.0
    w = seg * np.hanning(len(seg))
    sp = np.abs(np.fft.rfft(w, n=max(512, 1 << int(math.ceil(math.log2(len(w)))))))
    f = np.fft.rfftfreq(max(512, 1 << int(math.ceil(math.log2(len(w))))), 1.0 / sr)
    p = sp ** 2
    tot = float(p.sum()) + 1e-20
    low = float(p[f < 200].sum() / tot)
    mid = float(p[(f >= 200) & (f < 2000)].sum() / tot)
    high = float(p[f >= 2000].sum() / tot)
    cen = float((f * p).sum() / tot)
    return low, mid, high, cen


def _kind(low, mid, high, material):
    if material == "vocal":
        return "voice"
    if low > 0.5:
        return "kick"
    if high > 0.4 and low >= 0.1:
        return "snare"                                   # noise with some body under it
    if high > 0.55:
        return "hat"
    if mid > 0.35 and high > 0.12:
        return "snare"
    return "other"


def _f0(mono, a, att, b, sr):
    """(f0 in Hz or 0, clarity): the pitch of the steady part of a slice by autocorrelation."""
    body = b - att
    if body < int(0.03 * sr):
        return 0.0, 0.0
    i0 = att + min(int(0.25 * body), int(0.08 * sr))
    seg = mono[i0:min(b, i0 + 2048)]
    if len(seg) < int(0.025 * sr):
        return 0.0, 0.0
    seg = seg - seg.mean()
    if float(np.max(np.abs(seg))) < 1e-5:
        return 0.0, 0.0
    n = len(seg)
    nf = 1 << int(math.ceil(math.log2(2 * n)))
    sp = np.fft.rfft(seg * np.hanning(n), nf)
    r = np.fft.irfft(sp * np.conj(sp))[:n]
    if r[0] <= 0:
        return 0.0, 0.0
    win = np.hanning(n)
    wsp = np.fft.rfft(win, nf)
    rw = np.fft.irfft(wsp * np.conj(wsp))[:n]
    r = (r / r[0]) / np.maximum(rw / rw[0], 1e-3)               # the window's own fall-off with lag is undone
    lo, hi = int(sr / 1000.0), min(int(sr / 70.0), n // 2)
    if hi <= lo + 2:
        return 0.0, 0.0
    from scipy.signal import find_peaks
    seg_r = r[lo:hi]
    pk, _ = find_peaks(seg_r)
    if not len(pk):
        return 0.0, 0.0
    top = float(seg_r[pk].max())
    if top <= 0.0:
        return 0.0, 0.0
    first = [p for p in pk if seg_r[p] >= 0.9 * top][0]
    k = lo + int(first)
    y0, y1, y2 = r[k - 1], r[k], r[k + 1]
    den = y0 - 2 * y1 + y2
    off = 0.5 * (y0 - y2) / den if abs(den) > 1e-12 else 0.0
    return float(sr / (k + off)), float(y1)


def _cluster(feat, k):
    """A deterministic k-means (the farthest slice from the last picked is the next centre): labels per row."""
    n = len(feat)
    k = max(1, min(k, n))
    c = [int(np.argmax(feat[:, 0]))]
    for _ in range(1, k):
        d = np.min(((feat[:, None, :] - feat[c][None, :, :]) ** 2).sum(-1), axis=1)
        c.append(int(np.argmax(d)))
    cent = feat[c].copy()
    lab = np.zeros(n, int)
    for _ in range(12):
        d = ((feat[:, None, :] - cent[None, :, :]) ** 2).sum(-1)
        lab = np.argmin(d, axis=1)
        for j in range(k):
            if np.any(lab == j):
                cent[j] = feat[lab == j].mean(axis=0)
    return lab


def _backbeats(nb):
    if nb >= 4 - 1e-9:
        return (1.0, 3.0)
    if nb >= 3 - 1e-9:
        return (1.0, 2.0)
    if nb >= 2 - 1e-9:
        return (1.0,)
    return ()


def analyse(path, sheet, tm, v, name=None):
    """Read the recording, cut the chosen bars into slices and describe each one and its slot. Returns a Source."""
    x, sr, bar0, bar1, start, notes = load_region(path, sheet, tm, v["bars"], name)
    src = Source()
    src.x, src.sr, src.bar0, src.bar1, src.start, src.notes = x, sr, bar0, bar1, start, list(notes)
    src.name = name or Path(path).name
    src.n = len(x)
    src.tm = tm
    src.sheet = sheet
    src.grid = S.grid(sheet)
    src.mono = _mono(x)
    src.mode = v["slices"]
    material = v["material"]
    min_ms = float(v["min_ms"]) or MATERIAL_MIN_MS[material]
    src.min_ms = min_ms
    swing, swing_how = _grid_swing(sheet, v)
    src.swing, src.swing_how = swing, swing_how
    mode = v["slices"]
    if mode == "hits":
        cuts = slices_hits(x, sr, min_ms)
    elif mode == "grid":
        cuts = slices_grid(x, sr, tm, src.grid, bar0, bar1, start, swing, GRIDS[v["grid"]], sheet)
    else:
        cuts = slices_syllables(x, sr, min_ms)
    if not cuts:
        cuts = [(0, src.n, 0)]
    src.bar_edges = [int(round(float(tm.sec(tm.bar_beat(b))) * sr)) - start for b in range(bar0, bar1 + 2)]
    mono = src.mono
    sl = []
    for i, (a, b, att) in enumerate(cuts):
        low, mid, high, cen = _band_features(mono, a, att, b, sr)
        seg = x[att:min(b, att + int(0.06 * sr))]
        strength = float(np.max(np.abs(seg))) if len(seg) else 0.0
        body = mono[a:b]
        rms = float(np.sqrt(np.mean(body ** 2))) if len(body) else 0.0
        sl.append({"id": i, "a": int(a), "b": int(b), "att": int(att), "pre": int(att - a), "strength": strength, "rms": rms,
                   "low": low, "mid": mid, "high": high, "centroid": cen, "kind": _kind(low, mid, high, material)})
    top = max([s["strength"] for s in sl] + [1e-9])
    for s in sl:
        s["strength"] = round(s["strength"] / top, 4)
    src.slices = sl
    # slots: one per slice, at the slice's own hit
    gridb = src.grid
    sw = swing
    slots = []
    for j, s in enumerate(sl):
        t = (start + s["att"]) / float(sr)
        beat = float(tm.beat(t))
        bar, bib = gridb.locate(beat)
        nb_ = float(gridb.length(bar))
        if nb_ - bib < ANCHOR_TOL and bar < bar1:               # a hit just before the bar line belongs to the next bar
            bar, bib = bar + 1, bib - nb_
        beat_int = int(math.floor(bib + 1e-9))
        frac = bib - beat_int
        cands = [S.swung(k / 12.0, sw) for k in range(13)]
        k = int(np.argmin([abs(frac - c) for c in cands]))
        off_beats = frac - cands[k]
        bpm = float(tm.bpm_at(beat))
        s["bar"], s["beat_in_bar"] = int(bar), round(float(bib), 4)
        s["grid_slot"] = int((beat_int * 12 + k) % (12 * max(1, int(round(gridb.length(bar))))))
        s["offset_ms"] = round(off_beats * 60000.0 / bpm, 3)
        end = sl[j + 1]["att"] if j + 1 < len(sl) else src.n
        slots.append({"slot": j, "att": s["att"], "end": int(end), "bar": int(bar), "bib": float(bib), "anchor": "", "bpm": bpm,
                      "role": _role_for(s["kind"], material)})
    # anchors: the slot nearest the downbeat and each backbeat of every bar
    by_bar = {}
    for sl_ in slots:
        by_bar.setdefault(sl_["bar"], []).append(sl_)
    for bar, lst in by_bar.items():
        nb = float(gridb.length(bar))
        for pos, nm in [(0.0, "down")] + [(p, "back") for p in _backbeats(nb)]:
            best = min(lst, key=lambda q: abs(q["bib"] - pos))
            if abs(best["bib"] - pos) <= ANCHOR_TOL and not best["anchor"]:
                best["anchor"] = nm
    src.slots = slots
    src.by_bar = {b: [q["slot"] for q in lst] for b, lst in by_bar.items()}
    # a signature: a lock can only be read back against the same slicing
    h = hashlib.sha256(json.dumps([bar0, bar1, src.n, [[s["a"], s["b"], s["att"]] for s in sl]]).encode()).hexdigest()[:16]
    src.sig = h
    src._f0 = None
    src._clusters = None
    src._shift = {}
    src._lufs = None
    src.feel_notes = _feel_notes(sheet, slots, v)
    return src


def _role_for(kind, material):
    return {"kick": "kick", "snare": "snare", "hat": "hat", "voice": "voice"}.get(kind, "other")


def _feel_notes(sheet, slots, v):
    if v["slices"] != "grid":
        return "slots keep the hits' own timing"
    roles = sorted({q["role"] for q in slots})
    meas = [r for r in roles if S.feel_role(sheet, r)[1]]
    miss = [r for r in roles if r not in meas]
    t = "a moved slice takes the measured timing of its new place (" + (", ".join(meas) if meas else "nothing measured") + ")"
    if miss:
        t += "; no measured timing for " + ", ".join(miss) + ": none applied"
    return t


def _clusters(src):
    if src._clusters is None:
        sl = src.slices
        feat = np.array([[math.log10(max(s["strength"], 1e-3)), math.log10(max(s["centroid"], 20.0)) / 4.0, s["low"], s["mid"], s["high"]]
                         for s in sl])
        k = int(max(2, min(8, round(math.sqrt(len(sl))))))
        lab = _cluster(feat, k)
        K = int(lab.max()) + 1
        cnt = np.full((K, K), 0.1)
        for i in range(len(sl)):
            cnt[lab[i], lab[(i + 1) % len(sl)]] += 1.0
        src._clusters = (lab, cnt / cnt.sum(axis=1, keepdims=True))
    return src._clusters


def _slice_f0(src, sid):
    if src._f0 is None:
        src._f0 = {}
    if sid not in src._f0:
        s = src.slices[sid]
        src._f0[sid] = _f0(src.mono, s["a"], s["att"], s["b"], src.sr)
    return src._f0[sid]


# ---------------------------------------------------------------- planning
def _partition(total, weights):
    """Integer sizes in proportion to weights that add up to `total` exactly (cumulative rounding)."""
    w = np.asarray(weights, np.float64)
    c = np.cumsum(w) / w.sum()
    edges = np.concatenate([[0], np.round(c * total).astype(np.int64)])
    edges[-1] = total
    return [int(d) for d in np.diff(edges)]


def _parts(total, n, ratio, min_len):
    """n parts of a block, each at least min_len, geometric by `ratio` (1 is even); fewer parts if they do not fit."""
    n = int(n)
    while n >= 2:
        w = [ratio ** k for k in range(n)]
        sizes = _partition(total, w)
        if min(sizes) >= min_len:
            return sizes
        n -= 1
    return None


def _make_play(slot, sid, src0, src1, out0, rate=1.0, rev=False, gain=1.0, st=0.0, tag="slice"):
    return {"slot": int(slot), "slice": int(sid), "src0": int(src0), "src1": int(src1), "out0": int(out0), "rate": float(rate),
            "rev": bool(rev), "gain": float(gain), "st": float(st), "tag": tag}


def _slot_delta(src, j, sid):
    """Grid slices only: how far (samples) a slice moves from its own place's measured timing to the new place's."""
    if src.mode != "grid" or j == sid:
        return 0
    s = src.slices[sid]
    role = src.slots[sid]["role"]
    rf, measured = S.feel_role(src.sheet, role)
    if not measured:
        return 0
    off_new = S.feel_offset_ms(rf, src.slots[j]["bib"])
    off_old = S.feel_offset_ms(rf, src.slots[sid]["bib"])
    return int(round((off_new - off_old) * src.sr / 1000.0))


def _pitch_for(src, j, sid, g, v):
    """The semitone shift for a slice in slot j, a record of why, or (0, None): drawn from the song's scale or chord."""
    rngp = int(v["pitch_range"])
    q = src.slots[j]
    key = S.key_at(src.sheet, q["bar"])
    beat = float(src.grid.start(q["bar"])) + q["bib"]
    chord = S.chord_at(src.sheet, beat) if v["pitch_to"] == "chord" else None
    if chord is not None and chord["root_pc"] is not None:
        allowed = sorted(set(int(p) % 12 for p in chord["pcs"]))
        rel_root = int(chord["root_pc"])
        what = "chord " + chord["label"]
    else:
        allowed = sorted(S.scale_pcs(key))
        rel_root = int(key["tonic"])
        what = "key " + str(key["name"])
    f0, clarity = _slice_f0(src, sid) if src.slices[sid]["kind"] in ("voice", "other", "kick") else (0.0, 0.0)
    cands = []
    if f0 > 0 and clarity >= TONAL_CLARITY:
        m0 = 69.0 + 12.0 * math.log2(f0 / 440.0)
        for t in range(int(math.floor(m0)) - rngp, int(math.ceil(m0)) + rngp + 1):
            d = t - m0
            if t % 12 in allowed and 1.0 <= abs(d) <= rngp + 0.5:
                cands.append((t, d))
        if not cands:
            return 0.0, None
        w = np.array([1.0 / (1.0 + abs(d)) for _, d in cands])
        t, d = cands[int(g.choice(len(cands), p=w / w.sum()))]
        return float(d), {"from": what, "target_midi": int(t), "target_pc": int(t % 12), "f0_hz": round(f0, 2), "tonal": True}
    ivs = sorted(set(((p - rel_root) % 12) for p in allowed) - {0})
    steps = []
    for iv in ivs:
        for d in (iv, iv - 12):
            if 1 <= abs(d) <= rngp:
                steps.append(d)
    if not steps:
        return 0.0, None
    d = steps[int(g.integers(len(steps)))]
    return float(d), {"from": what, "interval": int(d), "tonal": False}


def _repeat_plays(src, j, sid, sizes, gains, rates, tag, v):
    """The plays of a slot shared by repeats of the front of a slice: part k starts at the slot's hit plus the earlier parts."""
    s = src.slices[sid]
    q = src.slots[j]
    plays, cum = [], 0
    body = s["b"] - s["att"]
    delta = _slot_delta(src, j, sid)
    for k, size in enumerate(sizes):
        rate = rates[k]
        want = int(round(size * rate))
        src1 = s["att"] + min(want, body)
        pre_out = int(round(s["pre"] / rate)) if rate != 1.0 else s["pre"]
        out0 = q["att"] + cum - pre_out + delta
        plays.append(_make_play(j, sid, s["a"], src1, out0, rate=rate, gain=gains[k], tag=tag))
        cum += size
    return plays


def _tape_play(src, j, sid, rate, delta):
    s = src.slices[sid]
    pre_out = int(round(s["pre"] / rate))
    return s["a"], s["b"], src.slots[j]["att"] - pre_out + delta


def _curve(src, v, bar, bib):
    """The phrase curve at a place: quiet at the start of a phrase, busy at its end (1 is the busiest)."""
    ph = max(1, min(int(v["phrase_bars"]), src.bar1 - src.bar0 + 1))
    nb = float(src.grid.length(bar))
    p = (((bar - src.bar0) % ph) + min(max(bib, 0.0) / nb, 1.0)) / ph
    m = FLOOR + (1.0 - FLOOR) * p ** GAMMA
    return 1.0 - float(v["phrase_shape"]) * (1.0 - m)


def _cycle_pattern(src, L):
    """The L slices of an odd-length loop, taken from the source's own plain bar: the bar (with room for L of its slices)
    that holds the most kinds of sound, and L of its slices spread evenly across it, so the loop has the kit in it and not
    only the first few hits of the song. It starts on that bar's first slice."""
    best, best_score = None, (-1, 0)
    for bar in sorted(src.by_bar):
        idx = src.by_bar[bar]
        score = (min(len(idx), L) >= L, len({src.slices[j]["kind"] for j in idx}))
        if score > best_score:
            best, best_score = idx, score
    idx = best or list(range(len(src.slots)))
    if len(idx) >= L:
        pos = [int(round(k * (len(idx) - 1) / float(L - 1))) for k in range(L)]
        if len(set(pos)) < L:
            pos = list(range(L))
        return [idx[k] for k in pos]
    return [idx[k % len(idx)] for k in range(L)]


def _chord_clashes(src, plays):
    """(checked, clashes): the sung slices that moved to another place and have a clear pitch of their own, and those of them
    that are not a tone of the chord where they now sit (counting a re-pitch they were given). No chords: (0, [])."""
    checked, clashes, seen = 0, [], set()
    for p in plays:
        sid, j = p["slice"], p["slot"]
        if p["tag"] == "dropout" or j in seen or sid == j or src.slices[sid]["kind"] != "voice":
            continue
        seen.add(j)
        f0, clarity = _slice_f0(src, sid)
        if f0 <= 0 or clarity < TONAL_CLARITY:
            continue
        q = src.slots[j]
        ch = S.chord_at(src.sheet, float(src.grid.start(q["bar"])) + q["bib"])
        if ch["root_pc"] is None:
            continue
        m = 69.0 + 12.0 * math.log2(f0 / 440.0) + float(p.get("st", 0.0)) + 12.0 * math.log2(p["rate"])
        checked += 1
        pc = int(round(m)) % 12
        if pc not in {int(x) % 12 for x in ch["pcs"]}:
            clashes.append({"slot": int(j), "slice": int(sid), "note": PC_NAMES[pc],
                            "chord": ch["label"]})
    return checked, clashes


def plan_take(src, v, seed, take, previous=None, lock=()):
    """The plan of one take: {plays, stages, dropouts, pinned, stats}. A function of (source, settings, seed, take); a bar
    draws only from its own random stream, so a locked bar can be kept while the others are made again."""
    sr = src.sr
    M = len(src.slots)
    chaos = float(v["chaos"]) / 100.0
    sl = src.slices
    plays, stages, dropouts, pinned_all = [], [], [], []
    stats = {"slots": M, "reordered": 0, "pinned": 0, "repeat": 0, "stutter": 0, "roll": 0, "reverse": 0, "dropout": 0, "pitch": 0,
             "halftime": 0, "tapestop": 0, "gate": 0}
    A = list(range(M))
    W = {"shuffle": float(v["shuffle"]), "swap": float(v["swap"]), "chain": float(v["chain"]),
         "cycle": 1.0 if int(v["cycle"]) >= 2 else 0.0}
    engines = [k for k in ("shuffle", "swap", "cycle", "chain") if W[k] > 0]
    wsum = sum(W[k] for k in engines)
    L = int(v["cycle"])
    pattern = _cycle_pattern(src, L) if L >= 2 else []
    first_down = next((q["slot"] for q in src.slots if q["anchor"] == "down"), 0)
    treat = [("repeat", float(v["repeat"])), ("stutter", float(v["stutter"])), ("roll", float(v["roll"])),
             ("reverse", float(v["reverse"])), ("dropout", float(v["dropout"]))]
    min_part = max(2, int(MIN_PART_MS / 1000.0 * sr))
    mode = v["pitch_mode"]
    if mode == "auto":
        mode = "formant" if v["material"] == "vocal" else "tape"
    lab, trans = _clusters(src) if (chaos > 0 and "chain" in engines) else (None, None)
    curve = [_curve(src, v, q["bar"], q["bib"]) for q in src.slots]
    phrase_pool = {}
    if lab is not None:
        ph0 = max(1, min(int(v["phrase_bars"]), src.bar1 - src.bar0 + 1))
        for i, s_ in enumerate(sl):
            phrase_pool.setdefault((s_["bar"] - src.bar0) // ph0, []).append(i)
        phrase_pool = {k: np.array(x, int) for k, x in phrase_pool.items()}
    for bar in sorted(src.by_bar):
        idx = src.by_bar[bar]
        idxset = set(idx)
        if chaos <= 0:
            continue
        g_anchor = R.rng(seed, take, bar, "chop-anchor")
        g_order = R.rng(seed, take, bar, "chop-order")
        g_treat = R.rng(seed, take, bar, "chop-treat")
        # --- which anchors stay
        pinned = set()
        ua = g_anchor.random(len(idx))
        for u, j in zip(ua, idx):
            if not src.slots[j]["anchor"]:
                continue
            pin = v["keep_anchors"] == "always" or (v["keep_anchors"] == "auto" and (chaos <= 0.5 or u < (1.0 - chaos) / 0.5))
            if pin:
                pinned.add(j)
        pinned_all += sorted(pinned)
        stats["pinned"] += len(pinned)
        # --- the order
        u_touch = g_order.random(len(idx))
        u_eng = g_order.random(len(idx))
        touched = {}
        for u, e, j in zip(u_touch, u_eng, idx):
            if j in pinned or not engines:
                continue
            T = min(1.0, curve[j] * (1.0 + chaos) * chaos)
            if u < T:
                pick, acc = engines[-1], 0.0
                for name in engines:
                    acc += W[name] / wsum
                    if e < acc:
                        pick = name
                        break
                touched[j] = pick
        free = [j for j in idx if j not in pinned]
        grp = [j for j in idx if touched.get(j) == "shuffle"]
        if grp:
            if len(grp) == 1:
                others = [j for j in free if j != grp[0]]
                if others:
                    grp.append(others[int(g_order.integers(len(others)))])
            if len(grp) >= 2:
                vals = [A[j] for j in grp]
                for _ in range(6):
                    perm = g_order.permutation(len(grp))
                    new = [vals[p] for p in perm]
                    if new != vals:
                        break
                for j, a in zip(grp, new):
                    A[j] = a
        used = set()
        for j in idx:
            if touched.get(j) == "swap" and j not in used:
                for k in (j + 1, j - 1):
                    if k in src.by_bar[bar] and k not in pinned and k not in used:
                        A[j], A[k] = A[k], A[j]
                        used.update((j, k))
                        break
        for j in idx:
            if touched.get(j) == "cycle" and pattern:
                A[j] = pattern[(j - first_down) % L]
        if lab is not None:
            ph_ = max(1, min(int(v["phrase_bars"]), src.bar1 - src.bar0 + 1))
            pool = phrase_pool[(bar - src.bar0) // ph_]              # the chain draws from this phrase only
            pool_lab = lab[pool]
            for j in idx:
                if touched.get(j) != "chain":
                    continue
                prev = A[j - 1] if (j - 1) in idxset else (j - 1 if j >= 1 else None)
                pc = int(lab[prev]) if prev is not None else int(lab[j])
                pr = np.where(np.isin(np.arange(trans.shape[1]), pool_lab), trans[pc], 0.0)
                cl = int(g_order.choice(len(trans), p=pr / pr.sum()))
                members = [int(i) for i in pool[pool_lab == cl]]
                wt = np.array([math.exp(-abs(sl[i]["strength"] - sl[j]["strength"]) / 0.25) for i in members])
                A[j] = int(members[int(g_order.choice(len(members), p=wt / wt.sum()))])
        stats["reordered"] += sum(1 for j in idx if A[j] != j)
        # --- the treatments and the plays of the bar
        ut = g_treat.random(len(idx))
        up = g_treat.random(len(idx))
        for u, uu, j in zip(ut, up, idx):
            sid = A[j]
            s = sl[sid]
            q = src.slots[j]
            c = curve[j] * chaos
            slot_len = q["end"] - q["att"]
            kind, acc = "", 0.0
            if j not in pinned:
                for name, w in treat:
                    acc += w * c
                    if u < acc:
                        kind = name
                        break
            delta = _slot_delta(src, j, sid)
            body = s["b"] - s["att"]
            st_info = None
            rate = 1.0
            st = 0.0
            if j not in pinned and kind not in ("reverse", "dropout") and uu < float(v["pitch"]) * c:
                d, info = _pitch_for(src, j, sid, g_treat, v)
                if info is not None and d != 0.0:
                    st_info = dict(info, semitones=round(d, 3), mode=mode)
                    if mode == "tape":
                        rate = 2.0 ** (d / 12.0)
                    else:
                        st = d
                    stats["pitch"] += 1
            if kind == "dropout":
                # a silent play: whatever rang from the slot before is cut here, and the slot stays empty
                dropouts.append(j)
                stats["dropout"] += 1
                plays.append(_make_play(j, sid, s["a"], min(s["b"], s["a"] + s["pre"] + slot_len), q["att"] - s["pre"] + delta,
                                        gain=0.0, tag="dropout"))
                continue
            made = None
            if kind in ("repeat", "stutter", "roll") and slot_len >= 2 * min_part:
                if kind == "repeat":
                    gb = GRIDS[v["repeat_grid"]]
                    beats = slot_len / sr * q["bpm"] / 60.0
                    n = int(min(int(v["repeat_count"]), max(2, round(beats / gb))))
                    sizes = _parts(slot_len, n, 1.0, min_part)
                    if sizes:
                        k = np.arange(len(sizes))
                        gains = list(10.0 ** (-float(v["repeat_decay"]) * k / 20.0))
                        rates = list(2.0 ** (-float(v["repeat_pitch"]) * k / 12.0))
                        if st:
                            rates = [1.0] * len(sizes)
                        made = _repeat_plays(src, j, sid, sizes, gains, [r * rate for r in rates], "repeat", v)
                elif kind == "stutter":
                    sizes = _parts(slot_len, int(v["stutter_count"]), 1.0, min_part)
                    if sizes:
                        made = _repeat_plays(src, j, sid, sizes, [1.0] * len(sizes), [rate] * len(sizes), "stutter", v)
                else:
                    direction = v["roll_dir"]
                    if direction == "alternate":
                        direction = "speed_up" if (j % 2 == 0) else "slow_down"
                    ratio = float(v["roll_accel"]) if direction == "speed_up" else 1.0 / float(v["roll_accel"])
                    sizes = _parts(slot_len, int(v["roll_steps"]), ratio, min_part)
                    if sizes:
                        n = len(sizes)
                        ramp = np.linspace(-float(v["roll_gain"]), 0.0, n) if direction == "speed_up" else np.linspace(0.0, -float(v["roll_gain"]), n)
                        made = _repeat_plays(src, j, sid, sizes, list(10.0 ** (ramp / 20.0)), [rate] * n, "roll", v)
                if made:
                    stats[kind] += 1
                    if st:
                        for p in made:
                            p["st"] = st
            if made is None and kind == "reverse":
                take_n = min(s["b"] - s["a"], slot_len + s["pre"])
                if take_n >= 2 * min_part:
                    made = [_make_play(j, sid, s["b"] - take_n, s["b"], q["att"] - s["pre"] + delta, rev=True, tag="reverse")]
                    stats["reverse"] += 1
            if made is None:
                if rate != 1.0:
                    a0, b0, o0 = _tape_play(src, j, sid, rate, delta)
                    made = [_make_play(j, sid, a0, b0, o0, rate=rate, st=0.0, tag="slice")]
                else:
                    made = [_make_play(j, sid, s["a"], s["b"], q["att"] - s["pre"] + delta, st=st, tag="slice")]
            if st_info is not None:
                made[0]["pitch"] = st_info
            plays += made
    # --- the bar-wide moves
    if chaos > 0:
        for bar in range(src.bar0, src.bar1 + 1):                 # every bar, even one with no hit in it
            g = R.rng(seed, take, bar, "chop-stage")
            u_ht, u_ts, u_g, u_rot = g.random(), g.random(), g.random(), g.random()
            idx = src.by_bar.get(bar, [])
            nb = float(src.grid.length(bar))
            ph = max(1, min(int(v["phrase_bars"]), src.bar1 - src.bar0 + 1))
            p_end = ((bar - src.bar0) % ph + 1.0) / ph
            m_end = FLOOR + (1.0 - FLOOR) * p_end ** GAMMA
            c = (1.0 - float(v["phrase_shape"]) * (1.0 - m_end)) * chaos
            b0 = src.bar_edges[bar - src.bar0]
            b1 = src.bar_edges[bar - src.bar0 + 1]
            down_pinned = any(j in pinned_all and src.slots[j]["anchor"] == "down" for j in idx)
            did = False
            if u_ht < float(v["halftime"]) * c and not down_pinned and b1 - b0 > 8 * min_part:
                stages.append({"type": "halftime", "bar": bar, "a": b0, "b": b1, "mode": v["halftime_mode"]})
                stats["halftime"] += 1
                did = True
            if not did and u_ts < float(v["tapestop"]) * c:
                beat_end = float(src.grid.start(bar)) + nb
                w0 = max(b0, int(round(float(src.tm.sec(beat_end - float(v["tapestop_beats"]))) * sr)) - src.start)
                if b1 - w0 > 8 * min_part:
                    stages.append({"type": "tapestop", "bar": bar, "a": w0, "b": b1,
                                   "tau": (b1 - w0) / math.log(1.0 / TAPE_END_RATE)})
                    stats["tapestop"] += 1
            if u_g < float(v["gate"]) * c:
                gb = GRIDS[v["gate_grid"]]
                steps = max(2, int(round(nb / gb)))
                k = max(1, int(round(float(v["gate_density"]) * steps)))
                rot = int(u_rot * steps)
                opn = [1 if ((((i + rot) % steps) * k) % steps) < k else 0 for i in range(steps)]
                bb = float(src.grid.start(bar))
                edges = [int(round(float(src.tm.sec(bb + i * nb / steps)) * sr)) - src.start for i in range(steps)] + [b1]
                edges[0] = b0
                force = []
                for j in idx:
                    if j in pinned_all and src.slots[j]["anchor"]:
                        force.append([src.slots[j]["att"], min(b1, src.slots[j]["att"] + int(0.04 * sr))])
                stages.append({"type": "gate", "bar": bar, "a": b0, "b": b1, "edges": edges, "open": opn,
                               "smooth": max(3, int(float(v["gate_smooth_ms"]) / 1000.0 * sr) | 1), "force": force})
                stats["gate"] += 1
    stages.sort(key=lambda s: (s["a"], 0 if s["type"] != "gate" else 1))
    if chaos <= 0:                                            # chaos 0: every slice in its own place
        for j, s in enumerate(sl):
            plays.append(_make_play(j, j, s["a"], s["b"], s["a"]))
    plays.sort(key=lambda p: (p["out0"], p["slot"]))
    # --- the lock: bars kept from the previous take
    if lock and previous is not None:
        lk = set(lock)
        slot_bar = {q["slot"]: q["bar"] for q in src.slots}
        plays = [p for p in plays if slot_bar[p["slot"]] not in lk] + [dict(p) for p in previous["plays"] if slot_bar[p["slot"]] in lk]
        stages = [s_ for s_ in stages if s_["bar"] not in lk] + [dict(s_) for s_ in previous["stages"] if s_["bar"] in lk]
        dropouts = [j for j in dropouts if slot_bar[j] not in lk] + [j for j in previous["dropouts"] if slot_bar[j] in lk]
        pinned_all = [j for j in pinned_all if slot_bar[j] not in lk] + [j for j in previous["pinned"] if slot_bar[j] in lk]
        plays.sort(key=lambda p: (p["out0"], p["slot"]))
        stages.sort(key=lambda s: (s["a"], 0 if s["type"] != "gate" else 1))
    checked, clashes = _chord_clashes(src, plays) if chaos > 0 and v["material"] == "vocal" else (0, [])
    stats["sung_checked"], stats["clashes"] = checked, len(clashes)
    return {"plays": plays, "stages": stages, "dropouts": sorted(dropouts), "pinned": sorted(pinned_all), "stats": stats,
            "clashes": clashes}


# ---------------------------------------------------------------- rendering
def _fade(n, kind):
    return audio.fade_curve(int(n), kind)[:, None]


def _read_play(x, p, drop, n, sr, shift_cache):
    """The audio of a play for output samples drop .. drop + n of it (float64, shape (n, channels))."""
    nx = len(x)
    src0, src1, rate = p["src0"], p["src1"], p["rate"]
    st = p.get("st", 0.0)
    if st:
        key = (src0, src1, round(st, 3))
        if key not in shift_cache:
            shift_cache[key] = np.asarray(audio.pitch_shift(x[src0:src1], sr, st, True), np.float64)
        seg = shift_cache[key][drop:drop + n].copy()           # a copy: the fades below must not change the cached shift
    elif rate == 1.0 and not p["rev"]:
        seg = x[src0 + drop:src0 + drop + n].astype(np.float64)
    else:
        k = np.arange(drop, drop + n, dtype=np.float64)
        pos = (src1 - 1) - k * rate if p["rev"] else src0 + k * rate
        lo = max(0, src0 - 8)
        hi = min(nx, src1 + 8)
        buf = x[lo:hi].astype(np.float64)
        if rate > 1.0:
            from scipy.signal import butter, sosfiltfilt
            sos = butter(4, min(0.95, 0.9 / rate), output="sos")
            if len(buf) > 24:
                buf = sosfiltfilt(sos, buf, axis=0)
        seg = audio.frac_read(buf, pos - lo)
    seg = np.asarray(seg, np.float64)
    if len(seg) < n:
        seg = np.concatenate([seg, np.zeros((n - len(seg), x.shape[1]))])
    if p["gain"] != 1.0:
        seg = seg * p["gain"]
    return seg


def render_map(x, mp, sr, shift_cache=None):
    """The audio a slice map describes, before the loudness match: a pure function of the source and the map.
    Plain slices that follow each other in their own order are one copy of the source, so an untouched take is the source."""
    x = np.asarray(x)
    N = int(mp["length"])
    ch = x.shape[1]
    shift_cache = {} if shift_cache is None else shift_cache
    out = np.zeros((N, ch), np.float64)
    fi = int(mp["render"]["fade_in"])
    fo = int(mp["render"]["fade_out"])
    smear = float(mp["render"]["smear"])
    order = sorted(range(len(mp["plays"])), key=lambda i: (mp["plays"][i]["out0"], i))
    segs = []
    for i in order:
        p = mp["plays"][i]
        plain = p["rate"] == 1.0 and not p["rev"] and p["gain"] == 1.0 and not p.get("st")
        if segs and plain and segs[-1]["plain"] and p["src0"] == segs[-1]["src1"] and \
                p["out0"] == segs[-1]["out0"] + (segs[-1]["src1"] - segs[-1]["src0"]):
            segs[-1]["src1"] = p["src1"]
        else:
            segs.append({"src0": p["src0"], "src1": p["src1"], "out0": p["out0"], "rate": p["rate"], "rev": p["rev"],
                         "gain": p["gain"], "st": p.get("st", 0.0), "plain": plain})
    for i, s in enumerate(segs):
        nat = (s["src1"] - s["src0"]) if s["rate"] == 1.0 else int(math.ceil((s["src1"] - s["src0"]) / s["rate"]))
        out1 = s["out0"] + nat
        end = out1
        if i + 1 < len(segs):
            n0 = segs[i + 1]["out0"]
            if s["out0"] < n0 < out1:
                end = n0 + int(round(smear * (out1 - n0)))
        end = min(end, N)
        o0 = max(s["out0"], 0)
        drop = o0 - s["out0"]
        n = end - o0
        if n < MIN_SEGMENT or drop >= nat:                         # a sliver this short is a blip, not a sound
            continue
        seg = _read_play(x, s, drop, n, sr, shift_cache)
        padable = s["rate"] == 1.0 and not s["rev"] and not s["st"]
        first = s["src0"] == 0 and o0 == 0 and drop == 0 and padable
        pad = 0 if first or not padable or drop else min(fi, s["src0"], o0)
        if pad > 0:
            pre = x[s["src0"] - pad:s["src0"]].astype(np.float64)
            if s["gain"] != 1.0:
                pre = pre * s["gain"]
            pre = pre * _fade(pad, "in")
            seg = np.concatenate([pre, seg])
        elif not first:
            k = min(fi, n // 4)
            if k > 0:
                seg[:k] *= _fade(k, "in")
        last = padable and end == N and s["src0"] + drop + n >= len(x)
        if not last:
            k = min(fo, n // 4)
            if k > 0:
                seg[len(seg) - k:] *= _fade(k, "out")
        out[o0 - pad:o0 - pad + len(seg)] += seg
    # the bar-wide moves
    for st in mp["stages"]:
        a, b = int(st["a"]), int(st["b"])
        if st["type"] == "gate":
            _gate(out, st, sr)
        elif st["type"] == "tapestop":
            W = b - a
            t = np.arange(W, dtype=np.float64)
            tau = float(st["tau"])
            pos = tau * (1.0 - np.exp(-t / tau))
            win = out[a:b].copy()
            seg = audio.frac_read(win, pos)
            F = max(1, int(0.1 * W))
            seg[W - F:] *= _fade(F, "out")
            out[a:b] = seg
            _join_in(out, b, fi)
        elif st["type"] == "halftime":
            W = b - a
            if st.get("mode") == "held":
                half = out[a:a + W // 2].copy()
                seg = np.asarray(audio.stretch_to(half, sr, W / float(sr)), np.float64)
                seg = seg[:W] if len(seg) >= W else np.concatenate([seg, np.zeros((W - len(seg), ch))])
            else:
                win = out[a:a + W // 2 + 4].copy()
                seg = audio.frac_read(win, np.arange(W, dtype=np.float64) * 0.5)
            F = min(fo, W // 4)
            if F > 0:
                seg[W - F:] *= _fade(F, "out")
            out[a:b] = seg
            _join_in(out, b, fi)
    return out


def _join_in(out, pos, n):
    n = min(int(n), len(out) - int(pos))
    if n > 0:
        out[pos:pos + n] *= _fade(n, "in")


def _gate(out, st, sr):
    a, b = int(st["a"]), int(st["b"])
    m = np.zeros(b - a)
    edges = st["edges"]
    for i, o in enumerate(st["open"]):
        m[edges[i] - a:edges[i + 1] - a] = float(o)
    for fa, fb in st["force"]:
        m[max(fa - a, 0):max(fb - a, 0)] = 1.0
    k = int(st["smooth"])
    h = k // 2
    padm = np.concatenate([np.ones(k), m, np.ones(k)])             # open outside the bar, so its edges ramp instead of cutting
    ker = np.hanning(k + 2)[1:-1]
    env = np.convolve(padm, ker / ker.sum(), mode="same")[k - h:k - h + (b - a) + 2 * h]
    lo, hi = a - h, b + h
    c0, c1 = max(lo, 0), min(hi, len(out))
    out[c0:c1] *= env[c0 - lo:c1 - lo, None]


# ---------------------------------------------------------------- one take
def make_take(src, v, seed, take, previous=None, lock=(), finish=True):
    """Plan, render and finish one take: {map, audio (float32), pre_gain, unchanged, stats}. Nothing is written.
    finish=False stops before the loudness match and the peak guard (the audio is then the plain render)."""
    sr = src.sr
    plan = plan_take(src, v, seed, take, previous, lock)
    mp = {"tool": "hypnomix chop", "take": int(take), "seed": int(seed), "chaos": int(v["chaos"]), "sr": int(sr),
          "length": int(src.n), "bars": [src.bar0, src.bar1], "slices_sig": src.sig,
          "render": {"fade_in": int(round(float(v["fade_in_ms"]) / 1000.0 * sr)),
                     "fade_out": int(round(float(v["fade_out_ms"]) / 1000.0 * sr)), "smear": float(v["smear"])},
          "plays": plan["plays"], "stages": plan["stages"], "dropouts": plan["dropouts"], "pinned": plan["pinned"],
          "chord_clashes": plan["clashes"]}
    shift = src._shift
    y = render_map(src.x, mp, sr, shift)
    y32 = y.astype(np.float32)
    unchanged = bool(np.array_equal(y32, src.x))
    if unchanged or not finish:
        outa, gain, limited = (src.x.copy() if unchanged else y32), 0.0, False
        tp = audio.true_peak_db(outa, sr) if finish else 0.0
    else:
        y2, gain = audio.loudness_match(y32, src.x, sr) if v["match"] else (y32, 0.0)
        tp = audio.true_peak_db(y2, sr)
        limited = tp > -1.0
        outa = y2
        if limited:
            outa = audio.peak_guard(y2, -1.0, sr)
            tp = audio.true_peak_db(outa, sr)
        if len(outa) != src.n:
            raise CreateError("internal error: a take came out the wrong length")
    rep = {"gain_db": float(gain), "true_peak_db": round(float(tp), 2), "limited": bool(limited),
           "lufs": round(float(audio.dsp.lufs(np.asarray(outa, np.float64), sr)), 2) if finish else 0.0}
    if finish and limited:                                     # a limited take may not have reached the source's loudness
        if getattr(src, "_lufs", None) is None:
            src._lufs = round(float(audio.dsp.lufs(np.asarray(src.x, np.float64), sr)), 2)
        rep["lufs_src"] = src._lufs
    mp["output"] = dict(rep, unchanged=unchanged)
    mp["stats"] = plan["stats"]
    mp["pre_gain_hash"] = O.audio_hash(y32)
    return {"map": mp, "audio": outa, "unchanged": unchanged, "stats": plan["stats"], "pre_gain": y32}


def _through_stages(stages, att, end):
    """Where a note heard at output samples att .. end sounds after the bar-wide moves of the take: (att, end), or None when
    the move leaves it unheard (the half of a bar that half-time drops, the end of a tape stop, a closed gate step)."""
    for st in stages:
        a, b = int(st["a"]), int(st["b"])
        if not a <= att < b:
            continue
        W = b - a
        if st["type"] == "halftime":
            if att - a >= W // 2:
                return None
            att, end = a + 2 * (att - a), min(b, a + 2 * (end - a))
        elif st["type"] == "tapestop":
            tau = float(st["tau"])
            reach = tau * (1.0 - TAPE_END_RATE)
            if att - a >= reach:
                return None
            att = a + int(round(-tau * math.log(1.0 - (att - a) / tau)))
            end = min(b, a + int(round(-tau * math.log(max(1.0 - (end - a) / tau, TAPE_END_RATE)))))
        elif st["type"] == "gate":
            e = st["edges"]
            i = max(0, min(len(st["open"]) - 1, int(np.searchsorted(e, att, side="right")) - 1))
            if not st["open"][i] and not any(fa <= att < fb for fa, fb in st["force"]):
                return None
    return att, max(end, att + 1)


def note_table(src, v):
    """Which MIDI note and bank each slice plays on: a bank holds as many slices as there are notes from the base note up."""
    room = 128 - int(v["base_note"])
    return [{"id": s["id"], "bank": s["id"] // room, "note": int(v["base_note"]) + s["id"] % room} for s in src.slices]


def parts_for(src, mp, name, v):
    """The take as MIDI parts: one note per slice played, on the slice's own note. The note is the base note plus the slice's
    number, and a recording with more slices than there are notes goes into banks, one part (one track) per bank, so no note
    ever means two slices. Half-time, tape stop and gate bars move and drop the notes the way they do the audio; a reversed or
    re-pitched slice is not changed in the notes (the note's tag says so) and the level is the velocity. Returns (parts, banks)."""
    tm, sr = src.tm, src.sr
    table = note_table(src, v)
    banks = (max(t_["bank"] for t_ in table) + 1) if table else 1
    top = max([s["strength"] for s in src.slices] + [1e-9])
    by_bank = {}
    for p in mp["plays"]:
        if p["tag"] == "dropout":
            continue                                              # a silent slot has no note
        s = src.slices[p["slice"]]
        att = p["out0"] + int(round((s["att"] - p["src0"]) / p["rate"])) if not p["rev"] else p["out0"]
        att = max(att, 0)
        nat = (p["src1"] - p["src0"]) if p["rate"] == 1.0 else int(math.ceil((p["src1"] - p["src0"]) / p["rate"]))
        end = min(p["out0"] + nat, src.n)
        moved = _through_stages(mp["stages"], att, max(end, att + 1))
        if moved is None:
            continue
        att, end = moved
        t0 = (src.start + att) / float(sr)
        t1 = (src.start + max(end, att + 1)) / float(sr)
        b0, b1 = float(tm.beat(t0)), float(tm.beat(t1))
        tab = table[p["slice"]]
        vel = int(np.clip(round(30 + 97 * min(1.0, s["strength"] / top) * min(1.0, p["gain"])), 1, 127))
        tag = p["tag"] + (" reverse" if p["rev"] and p["tag"] != "reverse" else "")
        by_bank.setdefault(tab["bank"], []).append(N.Note(b0, max(b1 - b0, 1e-3), tab["note"], vel, tag=tag))
    parts = []
    for bk in range(banks):
        ns = sorted(by_bank.get(bk, []), key=lambda n: (n.start_beat, n.pitch))
        if bk == 0 or ns:
            nm = name if banks == 1 else f"{name} bank {bk + 1}"
            parts.append(N.Part(nm, "sampler", ns, {"generator": "chop", "take": mp["take"], "bank": bk}))
    return parts, banks


# ---------------------------------------------------------------- the report
def _strip(src, mp, max_bars):
    """Original order above, new order below, bar by bar: a slice number, with R backwards, x4 four repeats, -- silent,
    +3 a pitch step in semitones."""
    by_slot = {}
    for p in mp["plays"]:
        by_slot.setdefault(p["slot"], []).append(p)
    drops = set(mp["dropouts"])
    pinned = set(mp["pinned"])
    lines = []
    bars = sorted(src.by_bar)[:max_bars]
    for bar in bars:
        idx = src.by_bar[bar]
        orig = " ".join(f"{j:>4}" for j in idx)
        new = []
        for j in idx:
            if j in drops:
                tok = "--"
            else:
                ps = by_slot.get(j, [])
                if not ps:
                    tok = "?"
                else:
                    p = ps[0]
                    tok = str(p["slice"])
                    if len(ps) > 1:
                        tok += {"repeat": "x", "stutter": "s", "roll": "l"}.get(p["tag"], "x") + str(len(ps))
                    if p["rev"]:
                        tok += "R"
                    pi = p.get("pitch")
                    if pi:
                        tok += f"{pi['semitones']:+.0f}"
            new.append(("=" if j in pinned and tok == str(j) else "") + tok)
        lines.append(f"  bar {bar:>3}  was " + orig)
        lines.append(f"           now " + " ".join(f"{t:>4}" for t in new))
        stg = [s["type"] for s in mp["stages"] if s["bar"] == bar]
        if stg:
            lines.append(f"           (" + ", ".join(stg) + ")")
    if len(src.by_bar) > len(bars):
        lines.append(f"  ... {len(src.by_bar) - len(bars)} more bars")
    return lines


def _stats_line(st):
    bits = [f"{st['reordered']} of {st['slots']} slots re-ordered ({st['pinned']} anchors pinned)"]
    for k in ("repeat", "stutter", "roll", "reverse", "dropout", "pitch", "halftime", "tapestop", "gate"):
        if st[k]:
            bits.append(f"{st[k]} {k}")
    return ", ".join(bits)


def slice_table(src, v=None):
    """Every slice with its facts and, for a sampler, the MIDI bank and note it plays on."""
    tab = note_table(src, v) if v is not None else [{}] * len(src.slices)
    return [dict({k: s[k] for k in ("id", "a", "b", "att", "pre", "bar", "beat_in_bar", "grid_slot", "offset_ms", "kind", "strength",
                                    "rms", "low", "mid", "high", "centroid")}, **{k: x[k] for k in ("bank", "note") if k in x})
            for s, x in zip(src.slices, tab)]


class _Short(P.Resolved):
    """The settings as resolved, but a report that lists only what you set or a preset set (the rest is the default)."""

    def report(self, only=None):
        keep = [k for k in self if k in self.given or k in self.from_preset]
        lines = super().report(only=keep)
        if not keep:
            lines.insert(0, "  everything is at its default")
        else:
            lines.append("  (every other setting is at its default: see --help)")
        return lines


def _short(v):
    s = _Short(v)
    s.clipped, s.given, s.preset, s.from_preset, s._params = v.clipped, v.given, v.preset, v.from_preset, v._params
    return s


# ---------------------------------------------------------------- the command
def main(argv=None):
    ap = O.parser("chop", __doc__, PARAMS, PRESETS)
    ap.add_argument("src", metavar="SRC", help="the recording to chop: a stem or a mix, starting at the lead sheet's time zero")
    a = ap.parse_args(argv)
    v = _short(P.resolve(a, PARAMS, PRESETS))
    if int(v["cycle"]) == 1:
        raise CreateError("--cycle 1 is not a cycle: use 2 to 13 steps (or 0 for none)")
    run = O.Run.from_args("chop", a, v)
    pitched_chords = float(v["pitch"]) > 0 and v["pitch_to"] == "chord"
    sheet = run.load_sheet(need_chords=pitched_chords)
    tm = run.timemap()
    path = Path(a.src).expanduser()
    src = analyse(path, sheet, tm, v, path.name)
    top = float(np.max(np.abs(src.x))) if src.x.size else 0.0
    if top > 1.0 + 1e-4:
        raise CreateError(f"{src.name} peaks at {20 * math.log10(top):+.1f} dBFS: bring it down under 0 dBFS first, since a "
                          f"chop is written as a file that cannot hold more")
    if top <= SILENT:
        raise CreateError(f"{src.name} is silent in bars {src.bar0} to {src.bar1}: there is nothing to chop (is it the right file, "
                          f"and does it start at the lead sheet's time zero?)")
    for n in src.notes:
        run.warn(n)
    outside = [b for b in run.lock if not src.bar0 <= b <= src.bar1]
    if outside:
        raise CreateError(f"--lock names bar {outside[0]} but the chosen bars are {src.bar0} to {src.bar1}")
    run.title(f"{sheet.get('name') or path.stem}, bars {src.bar0}-{src.bar1}")
    run.say(f"Source: {src.name}, {src.sr} Hz, {src.x.shape[1]} channel{'s' if src.x.shape[1] != 1 else ''}; the chosen bars are "
            f"{src.n / src.sr:.2f} s ({src.n} samples)")
    kinds = {}
    for s in src.slices:
        kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    anchors = sum(1 for q in src.slots if q["anchor"])
    run.say(f"Slices: {len(src.slices)} cut by {v['slices']}"
            + (f" ({v['grid']})" if v["slices"] == "grid" else f", shortest {src.min_ms:g} ms")
            + "; " + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) + f"; {anchors} anchors (downbeats and backbeats)")
    if v["slices"] == "grid":
        run.say(f"Grid swing {src.swing:g} ({src.swing_how}); {src.feel_notes}")
    else:
        run.say(f"Timing: {src.feel_notes}; swing for the grid positions below {src.swing:g} ({src.swing_how})")
    run.say(audio.engine_note() if float(v["pitch"]) > 0 or v["halftime_mode"] == "held" else
            "no stretching or pitch shifting is needed with these settings")
    if len(src.slices) == 1:
        run.warn("only one slice was found: try --slices grid, or a smaller --min-ms")
    if int(v["chaos"]) == 0:
        run.warn("--chaos 0 returns the original: every take is the source, sample for sample")
    previous = None
    if run.lock:
        run.need_lock_source()
        prev = run.previous()
        f = prev["folder"] / f"chop-take-{prev['take']}.map.json"
        try:
            previous = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise CreateError(f"can't read {f.name} in {prev['folder'].name}, so --lock has nothing to keep")
        if previous.get("slices_sig") != src.sig:
            raise CreateError(f"the earlier take in {prev['folder'].name} was cut from other slices (a different recording, bars or "
                              f"slicing): --lock can only keep bars from a take made the same way")
    run.write_json("chop-slices.json", {"source": src.name, "sr": src.sr, "bars": [src.bar0, src.bar1], "length": src.n,
                                        "start_sample": src.start, "mode": v["slices"], "slices_sig": src.sig,
                                        "slices": slice_table(src, v)}, slices=len(src.slices))
    run.write_wav("chop-source.wav", src.x, src.sr, note="the chosen bars as cut, to load in a sampler")      # 24-bit; --float keeps float
    summary = []
    unchanged_takes = []
    banks_said = False
    chord_notes = 0
    for take in run.take_numbers():
        t = make_take(src, v, run.seed, take, previous, run.lock)
        mp = t["map"]
        parts, banks = parts_for(src, mp, f"Chop take {take}", v)
        if banks > 1 and not banks_said:
            banks_said = True
            run.warn(f"{len(src.slices)} slices do not fit in the {128 - int(v['base_note'])} notes from base note {v['base_note']}: the "
                     f"MIDI has {banks} banks, one track each (bank 1 is slices 0 to {128 - int(v['base_note']) - 1} and so on); "
                     f"chop-slices.json lists every slice's bank and note, and --bars chooses fewer bars and so fewer slices")
        out_rep = mp["output"]
        run.say("")
        run.say(f"Take {take}: " + (_stats_line(t["stats"]) if not t["unchanged"] else "unchanged (nothing moved)")
                + f"; true peak {out_rep['true_peak_db']:+.1f} dBTP, loudness {out_rep['gain_db']:+.1f} dB against the source"
                + (" (limited)" if out_rep["limited"] else ""))
        for l in _strip(src, mp, 8):
            run.say(l)
        st_ = t["stats"]
        if st_.get("clashes"):
            slots_ = ", ".join(str(c["slot"]) for c in mp["chord_clashes"][:8])
            more = f" and {st_['clashes'] - 8} more" if st_["clashes"] > 8 else ""
            run.say(f"  {st_['clashes']} of {st_['sung_checked']} moved sung slices are not a tone of the chord where they now sit "
                    f"(slots {slots_}{more}); --pitch-to chord with a higher --pitch moves sung slices onto the chord")
            chord_notes += 1
        if out_rep["gain_db"] > LOUD_UP_DB and not t["unchanged"]:
            run.warn(f"take {take} came out {out_rep['gain_db']:.1f} dB quieter than the source and was brought up to match it")
        if out_rep["limited"] and out_rep.get("lufs_src") is not None and abs(out_rep["lufs"] - out_rep["lufs_src"]) > 1.0:
            run.warn(f"take {take} could not be brought to the source's loudness without passing -1 dBTP: it is "
                     f"{out_rep['lufs'] - out_rep['lufs_src']:+.1f} LU from the source")
        if t["unchanged"] and int(v["chaos"]) > 0:
            unchanged_takes.append(take)
        if t["unchanged"] and out_rep["true_peak_db"] > -1.0:
            run.warn(f"the source itself peaks at {out_rep['true_peak_db']:+.1f} dBTP; a take that came out unchanged is the source "
                     f"as it is, so it is not brought down to -1 dBTP")
        run.write_wav(f"chop-take-{take}.wav", t["audio"], src.sr, take=take, bits=32 if t["unchanged"] else 24,
                      slices=len(mp["plays"]))
        run.write_json(f"chop-take-{take}.map.json", mp, take=take, plays=len(mp["plays"]))
        run.write_mid(f"chop-take-{take}.mid", parts, tm, take=take, notes=sum(len(p.notes) for p in parts), banks=banks)
        summary.append({"take": take, "stats": t["stats"], "unchanged": t["unchanged"], "output": out_rep})
    if chord_notes:
        run.warn("some sung slices were moved onto a chord they do not fit: they are listed under the take strips above; "
                 "nothing was re-pitched that you did not ask for")
    if unchanged_takes:
        run.warn("take " + ", ".join(map(str, unchanged_takes)) + " came out as the source: raise --chaos or give a treatment a share")
    return run.finish({"region": {"bars": [src.bar0, src.bar1], "samples": src.n, "sr": src.sr}, "slices": len(src.slices),
                       "takes_made": summary})


if __name__ == "__main__":
    main()
