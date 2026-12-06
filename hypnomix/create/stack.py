"""stack: build a vocal harmony stack from ONE take: a choir that follows the chords, in-key harmonies, or a wall of doubles.

  hypnomix stack TAKE.wav --sheet sheet.json                       print the plan, write nothing
  hypnomix stack TAKE.wav --sheet sheet.json --out stacks          write stack-1/ with 2 takes to choose from
  hypnomix stack TAKE.wav --sheet sheet.json --bars 9-16 --out stacks   work on only those bars (the chorus, say): much less to wait for
  hypnomix stack TAKE.wav --sheet sheet.json --mode harmony --intervals 3,5,-8 --out stacks
  hypnomix stack TAKE.wav --mode wall --voices 8 --out stacks      (the lead sheet is optional for a wall)

Three ways (--mode)
  choir     The take's melody is taken out of it (its words and vowels stay) and copies are moved onto the tones of the chord
            the song is playing at each moment, from the lead sheet, so one voice becomes a choir that changes chord on cue.
            Every copy is made in ONE move that includes the flattening, so nothing is shifted twice; the flat carrier
            (the whole take held on the key's tonic) is also written, so you can hear what the copies are made from.
            Controls: --voices 2 to 8, --tones (triad, chord with sevenths and ninths, or open: root and fifth only),
            --octaves, --low-note, --voicing (smooth moves each voice the least at a chord change; root always stacks from the
            root), --glide-ms (how long a held note takes to cross-fade from one chord's tone to the next; 0 is a hard
            switch: it is a cross-fade, not a slide in pitch, which this tool does not make), --formant and --step-db. Where the lead sheet is a draft and a chord was heard with doubt, the choir
            sings only its root and fifth there and the report says where; where there is no chord (N.C.) the voices rest.
  harmony   Copies of the melody moved to stay in the key of the lead sheet, a diatonic interval from each note: a third
            above, a fifth above, an octave below (--intervals 3,5,-8; 2 to 15, minus for below). With --snap chord a voice
            whose scale tone is not in the chord moves to the nearest chord tone on its side. A voice follows the lead's own
            pitch drift and vibrato: it is NOT snapped. --hard asks for the opposite, as an effect: every note held dead on
            its tone with the wobble flattened. It is never on by itself.
  wall      Many slightly different doubles of the same line (--voices 2 to 16): each has its own small detune, vowel colour,
            timing, level and pan, for a thick unison. No chords needed.

What every mode keeps
  * Each voice is a separate stereo WAV (24-bit, the take's length to the sample, lined up with the take to within about
    5 ms) and there is a summed stack of the voices alone. THE LEAD IS NEVER TOUCHED and is not in the files: you mix the
    stack against it.
  * Levels. The first voice sits --level-db under the take (never less than 1.5 dB) and every further voice is --step-db
    quieter, measured on the sounding parts. If the sum would pass -1 dBTP, every voice and the sum are turned down
    together by one gain (no limiter), so the steps between voices stay.
  * Tuning is gentle: voices follow the singer's own drift (see --hard above), and detune is a few cents per voice.
    Choir and --hard voices sit within about 5 cents of their tone before that detune.
  * Feel. Timing offsets are WHITE jitter, new for each phrase and voice, never a drift. Their standard deviation is never larger
    than how loose the lead sheet measured the singer to be (with no measurement: the stated default of 3 ms, said in the report);
    a single offset can be larger than that, up to three times it, and the plan file lists every offset.
    Detune, vowel colour, level and pan differ per voice and per take; the notes stay the same.
  * Notes. A note ends where the singer jumps, rests, or settles on a new level after a slide, so smooth legato steps of a
    semitone or more over up to about 150 ms are separate notes (a chromatic step under a very wide vibrato cannot be told from the
    vibrato and stays one note). The report warns when a carrier's measured spread is over 20 cents or when a choir voice has under
    90% of its frames on chord tones: that is the sign that the notes were not read right.
  * How the pitch is moved. The take is cut at its notes (and, in a choir, where the chord changes under a held note) and
    each piece is moved by one steady amount with Rubber Band's offline R3 engine, formants kept. Pieces that need the same
    amount go through one pass together. Rubber Band's moving-pitch mode is not used: it delays the sound by an amount that
    depends on the shift, so notes would arrive at different times. A piece that is flattened is first read at a speed that
    follows the singer's own wobble (never more than a semitone, and the timing is brought back at the end of the piece).
    A per-voice vowel colour takes one more pass. Where Rubber Band is not installed the report says so: the built-in
    phase vocoder is used instead, the vowel colour moves with the pitch and there is no formant shift. It is a stand-in.

Reads    the take (any audio file hypnomix reads, up to 10 minutes; a stereo take is mixed to mono to be moved), the lead
         sheet (--sheet; needed for choir and harmony), and with --lock the previous take in --out.
Writes   only with --out DIR, only NEW files in DIR/stack-N/: per take n the voices (NAME-take<n>-voice01.wav ...), the sum
         (NAME-take<n>-stack.wav), a plan (NAME-take<n>-plan.json) and, for choir and harmony, the notes the voices sing as
         MIDI (NAME-take<n>-notes.mid) to play through any instrument (a choir's notes follow the rhythm of the sung notes, cut
         where the chord changes; the MIDI has no glide: each note is one steady tone); each with a .prov.json, and
         manifest.json. Nothing else: the stages the voices are made from (a choir's flat carrier, NAME-carrier.wav) are
         written only with --keep-stages. --lock 5-8 keeps those bars of the earlier take in --out.
Size     a take is 5 stereo files of the take's length (4 voices and the sum: 24-bit, about 16 MB a minute each, 32-bit float
         with --float), so a 3-minute vocal at the defaults (4 voices, 2 takes) is about 0.5 GB (it was 1 GB at four takes). Ask for fewer takes
         (--takes 1) or only the bars you need (--bars 9-16) and it is that much smaller and quicker. --bars cuts the files to
         those bars; they start at the second of the song that bar 9 starts at, which is recorded (at_sec), so land puts them
         there. Only the bars asked for are worked on.
Never    changes the take or any file of yours, writes over a file, applies anything to the lead, makes correlated timing
         drift, or uses a model, a sample or a download. Same seed, same bytes.

Time     measured on a ten-core laptop that was busy with other work, one take of a four-voice choir: a 183 second take with
         phrases and rests (about a quarter of it sung) took 13 to 15 s and about 2 GB of memory (the default two takes: 24 s;
         460 MB written); a take sung straight through for 88 s took 16 s, 48 s of processor time and 2.2 GB. A take sung all
         the way through is therefore about a fifth of its length per take, and it needs more memory the more of it is sung
         (the pitch of every voice is read to check it), so a long take that is sung throughout is best done a few bars at a
         time. Most of the time is Rubber Band moving the pitch: a computer with fewer cores takes longer, and a take that
         sings less is quicker. The plan printed without --out gives an estimate; a take longer than a minute at --takes 4 is
         minutes of work, so choose the bars first.
Checked  by measurement, not by ear: the report says how flat the carrier came out, what share of each choir voice sits on a
         tone of the chord that is playing, and the level of each voice against the take. Whether it sounds good is for you
         to hear.
"""
import math
import os
import re
import tempfile
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.create import CreateError, audio, notes as N, out, params, rng, sheet as S
from hypnomix.create.params import Param

MODES = ("choir", "harmony", "wall")
HOP, SR_A = 512, 44100                    # the pitch tracker's frame grid: 46 ms windows every 11.6 ms (keeps vibrato)
FRAME_S = HOP / float(SR_A)
MAX_MINUTES = 10.0
MIN_UPPER_DB = 1.5                         # the house rule: an upper voice sits at least this far under the melody
SPEED = 0.03                               # seconds of work per second of take for one pass, measured on one core (with a margin)
DEFAULT_CHOIR, DEFAULT_WALL = 4, 6
MAX_STEP_SEMIS = 24.0
MIN_REST_WARN_S = 0.1                      # the choir only reports resting under at least this much singing
CARRIER_FLAT_CENTS = 20.0                  # a carrier wider than this is not flat: the report says so
MIN_ON_TONE = 0.90                         # a choir voice with less than this share of frames on chord tones is reported

PARAMS = {
    "mode": Param("choir", kind="choice", choices=MODES,
                  help="choir: copies of one held pitch moved onto the chord; harmony: copies at in-key intervals; wall: many doubles"),
    "voices": Param(0, 0, 16, 1, kind="int",
                    help="how many voices (0: the mode's own: choir 4, harmony one per interval, wall 6; a choir takes 2 to 8)"),
    "level_db": Param(3.0, MIN_UPPER_DB, 24.0, 0.5, kind="float", unit="dB",
                      help="how far the first voice sits under the take (never less than 1.5 dB)"),
    "step_db": Param(1.5, 0.0, 6.0, 0.25, kind="float", unit="dB", help="how much quieter each further voice is"),
    "spread": Param(0.6, 0.0, 1.0, 0.05, kind="float", help="stereo width of the voices (0 all in the centre, 1 hard left and right)"),
    "detune_cents": Param(6.0, 0.0, 50.0, 0.5, kind="float", unit="cents", help="how far each voice is detuned at most, a different amount each"),
    "formant": Param(0.4, 0.0, 4.0, 0.1, kind="float", unit="semitones",
                     help="how far each voice's vowel colour is moved at most, a different amount each (needs Rubber Band)"),
    "timing_ms": Param(6.0, 0.0, 30.0, 0.5, kind="float", unit="ms",
                       help="white timing offset per voice and phrase: its standard deviation is held to how loose the sheet measured the singer to be"),
    "tones": Param("triad", kind="choice", choices=("triad", "chord", "open"),
                   help="choir: which chord tones to sing: triad, chord (with sevenths and ninths) or open (root and fifth)"),
    "octaves": Param(2, 1, 3, 1, kind="int", help="choir: how many octaves the choir spreads over (more voices than tones double up)"),
    "low_note": Param(0, 0, 84, 1, kind="int", help="choir: the lowest voice sits on or above this MIDI note (0: nine semitones under the take's middle pitch)"),
    "voicing": Param("smooth", kind="choice", choices=("smooth", "root"),
                     help="choir: smooth moves each voice the least at a chord change; root always stacks from the root"),
    "glide_ms": Param(30.0, 0.0, 500.0, 5.0, kind="float", unit="ms",
                      help="choir: how long a held note takes to cross-fade from one chord's tone to the next (0: a hard switch)"),
    "carrier_lane": Param(True, kind="bool", help="choir: make the flat carrier the choir is moved from, to measure how flat it came out "
                                                  "(it is written only with --keep-stages)"),
    "keep_stages": Param(False, kind="bool", help="choir: also write the stages the voices are made from (the flat carrier); "
                                                  "the stack and its voices do not need them"),
    "bars": Param("", kind="str", help="work on only these bars of the song, like 9-16 (needs --sheet): the files then hold just those "
                                       "bars, and land puts them where they belong"),
    "intervals": Param("3,5,-8", kind="str",
                       help="harmony: the intervals, 2 to 15, minus for below: 3 a third above, 5 a fifth, -8 an octave below"),
    "snap": Param("scale", kind="choice", choices=("scale", "chord"),
                  help="harmony: stay on the key's scale, or move to the nearest chord tone where the scale tone is not in the chord"),
    "hard": Param(False, kind="bool",
                  help="harmony: an EFFECT, not a correction: every note held dead on its tone with the wobble flattened"),
    "level_scatter_db": Param(0.6, 0.0, 3.0, 0.1, kind="float", unit="dB", help="wall: how much each double's level varies"),
    "at_sec": Param(0.0, 0.0, 7200.0, 0.1, kind="float", unit="s",
                    help="the second of the song where the take's first sample sits (0 for a stem that starts with the song)"),
}
PRESETS = {
    "chord-choir": {"mode": "choir", "voices": 4, "tones": "triad", "_desc": "four voices on the triad of each chord, a short glide"},
    "slow-choir": {"mode": "choir", "voices": 6, "glide_ms": 180.0, "spread": 0.9, "step_db": 1.0,
                   "_desc": "six voices that melt from one chord into the next over a fifth of a second, wide"},
    "open-fifths": {"mode": "choir", "voices": 4, "tones": "open", "octaves": 3,
                    "_desc": "root and fifth only, over three octaves: hollow and wide"},
    "thirds-and-fifths": {"mode": "harmony", "intervals": "3,5", "_desc": "a third and a fifth above the melody, in key"},
    "third-and-octave-below": {"mode": "harmony", "intervals": "3,-8", "_desc": "a third above and an octave below"},
    "thick-unison": {"mode": "wall", "voices": 8, "detune_cents": 8.0, "spread": 0.8, "step_db": 0.75,
                     "_desc": "eight doubles of the same line with small differences in pitch, vowel and timing"},
    "snapped-effect": {"mode": "harmony", "intervals": "3,5", "hard": True,
                       "_desc": "an effect, not a correction: thirds and fifths held dead on their tones"},
}
CHOIR_ONLY = ("tones", "octaves", "low_note", "voicing", "glide_ms", "carrier_lane", "keep_stages")
HARMONY_ONLY = ("intervals", "snap", "hard")
WALL_ONLY = ("level_scatter_db",)
INTERVAL_WORDS = {2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "octave", 9: "ninth", 10: "tenth",
                  11: "eleventh", 12: "twelfth", 13: "thirteenth", 14: "fourteenth", 15: "fifteenth"}


# ---------------------------------------------------------------- small helpers
def _name(m):
    return N.pitch_name(int(round(m)))


def _safe_stem(path):
    s = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(path).stem).strip("-.")
    return (s or "take")[:40]


def _db(x):
    return 20.0 * math.log10(max(float(x), 1e-12))


def _ud(d):
    return 10.0 ** (float(d) / 20.0)


def near_true_peak_db(x, sr, share=0.35, block=32, context=16):
    """The true peak (8x oversampled, dBTP) of `x`, worked out only where it can be: round every sample at or above `share` of the
    loudest one (about -9 dB). The rest of the file cannot hold the true peak, and oversampling all of a long take costs more than
    everything else the guard does. Same filter as audio.true_peak_db. A file with too many loud samples is measured whole."""
    from scipy.signal import resample_poly
    a = np.asarray(x, np.float32)
    a = a.reshape(-1, 1) if a.ndim == 1 else a
    mag = np.abs(a).max(axis=1)
    top = float(mag.max()) if len(mag) else 0.0
    if top <= 0.0:
        return -120.0
    if sr >= 176400:                                                              # already oversampled
        return float(20.0 * math.log10(top))
    blocks = np.unique(np.nonzero(mag >= share * top)[0] // block)
    if len(blocks) * (block + 2 * context) > len(a) // 2:
        return float(audio.true_peak_db(a, sr))
    padded = np.concatenate([np.zeros((context, a.shape[1]), np.float32), a, np.zeros((context + block, a.shape[1]), np.float32)])
    best = 0.0
    for i in range(0, len(blocks), 4096):
        sel = blocks[i:i + 4096]
        idx = (sel[:, None] * block + np.arange(block + 2 * context)[None, :])
        win = padded[idx]                                                         # (blocks, block + 2 context, channels)
        up = resample_poly(win, 8, 1, axis=1)
        best = max(best, float(np.abs(up[:, 8 * context: 8 * (context + block) + 1]).max()))
    return float(20.0 * math.log10(max(best, top, 1e-12)))


def parse_intervals(text):
    """'3,5,-8' -> [3, 5, -8]: musical intervals, 2 to 15 (minus for below). One plain sentence when it cannot be read."""
    items = [w for w in re.split(r"[,\s]+", str(text).strip()) if w]
    if not items:
        raise CreateError("--intervals needs at least one interval, such as 3,5,-8 (a third above, a fifth above, an octave below)")
    vals = []
    for w in items:
        try:
            n = int(w)
        except ValueError:
            raise CreateError(f"can't read the interval {w!r} in --intervals: write whole numbers such as 3,5,-8")
        if abs(n) < 2 or abs(n) > 15:
            raise CreateError(f"the interval {n} in --intervals must be 2 to 15 above or -2 to -15 below (1 would only copy the melody: "
                              f"use --mode wall for doubles)")
        vals.append(n)
    if len(vals) > 8:
        raise CreateError("--intervals holds at most 8 intervals")
    return vals


def interval_label(n):
    w = INTERVAL_WORDS.get(abs(n), str(abs(n)) + "th")
    return f"{'an' if w[0] in 'aeiou' else 'a'} {w} {'above' if n > 0 else 'below'}"


def _runs(mask):
    """[(a, b)] half-open index ranges where mask is True."""
    m = np.asarray(mask, bool)
    if not m.any():
        return []
    d = np.diff(np.concatenate([[0], m.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


# ---------------------------------------------------------------- listening to the take
class Heard:
    """What the take is: its mono mix, its pitch track and where it sounds."""

    def __init__(self, mono, sr, t, m, db, repaired, phrases):
        self.mono, self.sr, self.t, self.m, self.db, self.repaired = mono, sr, t, m, db, repaired
        self.n = len(mono)
        self.voiced = np.isfinite(m)
        self.phrases = phrases                          # [(a, b)] samples
        self.mask = np.zeros(self.n, bool)
        for a, b in phrases:
            self.mask[a:b] = True
        self.frame_samples = np.round(t * sr).astype(np.int64)
        self.sing = np.zeros(len(t), bool)                  # the pitch frames that fall inside a phrase
        for a, b in phrases:
            self.sing[(self.frame_samples >= a) & (self.frame_samples < b)] = True
        pitched = m[self.voiced]
        self.median = float(np.median(pitched)) if len(pitched) else float("nan")
        self.lo = float(np.percentile(pitched, 2)) if len(pitched) else float("nan")
        self.hi = float(np.percentile(pitched, 98)) if len(pitched) else float("nan")

    def active_rms(self, x, mask=None):
        mk = self.mask if mask is None else mask
        sel = np.asarray(x)[mk[:len(x)]].astype(np.float64)               # the sounding samples only: no float64 copy of the whole take
        return float(np.sqrt(np.mean(sel ** 2))) if len(sel) else 0.0


def track_pitch(mono, sr):
    """(t seconds, MIDI pitch as floats with NaN where nothing is pitched, level dB) from hypnomix's own pitch tracker."""
    from hypnomix.core import pitch as P
    with tempfile.TemporaryDirectory(prefix="hypnomix-create-") as td:
        p = Path(td) / "t.wav"
        sf.write(str(p), np.asarray(mono, np.float32), int(sr), subtype="FLOAT")
        t, f0, db = P.track(str(p), sr=SR_A, hop=HOP, cache=False)
    m = np.full(len(f0), np.nan)
    ok = np.isfinite(f0) & (f0 > 0)
    m[ok] = 69.0 + 12.0 * np.log2(f0[ok] / 440.0)
    return t, m, db


def _pieces(m, step=0.6, gap=2):
    """[(first frame, last frame + 1, median pitch)]: runs of pitched frames with no jump of more than `step` semitones."""
    idx = np.flatnonzero(np.isfinite(m))
    if not len(idx):
        return []
    out_, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev > gap or abs(m[i] - m[prev]) > step:
            out_.append((start, prev + 1))
            start = i
        prev = i
    out_.append((start, prev + 1))
    return [(int(a), int(b), float(np.median(m[a:b][np.isfinite(m[a:b])]))) for a, b in out_]


def repair_pitch(m):
    """What a pitch tracker gets wrong, taken out so it cannot steer a pitch pass. Frames that sit more than a semitone from the
    7-frame median of their run are slips (a median keeps a real step in pitch exactly where it is, and a vibrato is far less than
    a semitone from its own median): they are replaced by that median, so the singer's wobble is not smoothed. Then a short piece
    (under 12 frames) that sits more than 4 semitones from the piece beside it is a slip too: the tracker latches onto a lower
    octave for about 90 ms while its window holds two notes, so it goes. Pitched runs under 4 frames are dropped. The frames taken
    out are treated as unpitched and crossed in a straight line later. -> (m, number of frames repaired or dropped)."""
    from scipy.ndimage import median_filter
    raw = np.asarray(m, np.float64)
    res = raw.copy()
    for a, b in _runs(np.isfinite(raw)):
        if b - a < 4:
            res[a:b] = np.nan
            continue
        med = median_filter(raw[a:b], size=7 if b - a >= 7 else (b - a) | 1, mode="nearest")
        res[a:b] = np.where(np.abs(raw[a:b] - med) > 1.0, med, raw[a:b])
    pcs = _pieces(res)
    for i, (a, b, med) in enumerate(pcs):
        if b - a >= 12:
            continue
        near = [abs(med - pcs[k][2]) for k in (i - 1, i + 1) if 0 <= k < len(pcs) and (a - pcs[k][1] <= 2 if k < i else pcs[k][0] - b <= 2)]
        if near and min(near) > 4.0:
            res[a:b] = np.nan
    fixed = int(np.sum(np.isfinite(raw) & (~np.isfinite(res) | (np.abs(res - raw) > 0.5))))
    return res, fixed


def listen(y, sr):
    """Hear the take: -> Heard. Raises CreateError when nothing pitched is sounding."""
    from hypnomix.core import pitch as P
    mono = np.asarray(y, np.float64).mean(axis=1).astype(np.float32)
    t, m_raw, db = track_pitch(mono, sr)
    m, repaired = repair_pitch(m_raw)
    segs = P.active_segments(db, 35.0, FRAME_S, pad_s=0.05, merge_s=0.3) if len(db) and db.max() > -100 else []
    phrases = []
    for i0, i1 in segs:
        a, b = max(0, int(i0 * HOP / SR_A * sr)), min(len(mono), int(i1 * HOP / SR_A * sr))
        if b - a > int(0.05 * sr):
            phrases.append((a, b))
    if int(np.isfinite(m).sum()) < 8 or not phrases:
        raise CreateError("no pitched singing was found in this take (it is silent or all noise): stack needs a sung or played "
                          "single line")
    h = Heard(mono, sr, t, m, db, repaired, phrases)
    steady = sum(b - a for a, b, _ in notes_of(h, min_frames=8))
    h.pitched_share = steady / float(max(1, int(h.sing.sum())))
    if h.pitched_share < 0.3:
        raise CreateError(f"only {100 * h.pitched_share:.0f}% of the sounding part of this take holds a steady pitch: stack needs a sung or "
                          f"played single line (not noise, speech or chords)")
    return h


HOLD_FRAMES = 14                # a note change is read from a window this long either side (about 0.16 s: a whole vibrato cycle)
HOLD_SEMIS = 0.7                # ... when the typical pitch of the two windows differs by this much (and by more than the wobble does)


def plateau_changes(m, window=HOLD_FRAMES, min_semis=HOLD_SEMIS, wobble_factor=2.5):
    """Where the pitch moves from one steady level to another, even when it does so smoothly (a slide of up to about 150 ms, which a
    tracker smears into steps of well under a semitone a frame): the frame index in m at which each sustained change of `min_semis`
    semitones or more is steepest. Each frame is compared with the median of the `window` frames before it and the median of the
    `window` frames from it on; a change counts only when the two medians differ by more than `wobble_factor` times the typical
    deviation inside the two windows, so a wide vibrato on one held note is not read as a change. m holds NaN where nothing is pitched.
    Changes closer together than `window` frames cannot be told apart: the steepest one stays."""
    from numpy.lib.stride_tricks import sliding_window_view
    from scipy.signal import find_peaks
    m = np.asarray(m, np.float64)
    n = len(m)
    if n < 2 * window:
        return []
    pad = np.concatenate([np.full(window, np.nan), m, np.full(window, np.nan)])
    win = sliding_window_view(pad, window)                       # win[j] is pad[j:j + window]
    with np.errstate(all="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore")
        med = np.nanmedian(win, axis=1)
        mad = np.nanmedian(np.abs(win - med[:, None]), axis=1)
        have = np.isfinite(win).sum(axis=1)
    i = np.arange(n)
    before, after = i, i + window                                # m[i - window:i] and m[i:i + window]
    d = np.abs(med[after] - med[before])
    wobble = (mad[after] + mad[before]) / 2.0
    need = (3 * window) // 4                                      # both windows mostly there, and no change within a window of either end of a run
    ok = (have[after] >= need) & (have[before] >= need) & (i >= window) & (i <= n - window) & np.isfinite(d) & (d >= np.maximum(min_semis, wobble_factor * wobble))
    score = np.where(ok, d, 0.0)
    peaks, _ = find_peaks(score, height=min_semis, distance=window)
    return [int(k) for k in peaks]


def notes_of(h, max_gap=22, step=0.6, min_frames=4):
    """The sung notes: [(first frame, last frame + 1, median pitch)]. A note ends where the pitch jumps by more than `step` semitones
    between two pitched frames, where it is silent for more than `max_gap` frames, or where it settles on a new level after a slide
    (plateau_changes: a smooth step of a semitone or more over up to about 150 ms, as in legato singing, is two notes, not one);
    vibrato and slow drift stay inside a note."""
    cache = getattr(h, "_notes_cache", None)
    key = (max_gap, step, min_frames)
    if cache is not None and key in cache:
        return list(cache[key])
    idx = np.flatnonzero(h.voiced)
    if not len(idx):
        return []
    gaps = np.flatnonzero(np.diff(idx) > max_gap) + 1             # positions in idx where a new run of singing starts
    jumps = np.flatnonzero((np.diff(idx) <= max_gap) & (np.abs(np.diff(h.m[idx])) > step)) + 1
    starts = set(int(p) for p in gaps) | set(int(p) for p in jumps) | {0}
    ends = list(gaps) + [len(idx)]
    for r0, r1 in zip([0] + list(gaps), ends):                    # each run of singing: look for slides between steady levels
        for c in plateau_changes(h.m[idx[r0]:idx[r1 - 1] + 1]):
            p = int(np.searchsorted(idx, idx[r0] + c))
            if r0 < p < r1 and all(abs(p - q) > HOLD_FRAMES // 2 for q in starts):
                starts.add(p)                                     # (a change within half a window of a jump or a rest is that same change of note)
    cut = sorted(starts) + [len(idx)]
    res = []
    for p, q in zip(cut[:-1], cut[1:]):
        sel = h.m[idx[p]:idx[q - 1] + 1]
        sel = sel[np.isfinite(sel)]
        if len(sel) >= min_frames:
            res.append((int(idx[p]), int(idx[q - 1]) + 1, float(np.median(sel))))
    if cache is None:
        try:
            h._notes_cache = cache = {}
        except AttributeError:
            return res
    cache[key] = list(res)
    return res


# ---------------------------------------------------------------- curves
def fill_gaps(values, voiced, max_interp=13, ramp=5):
    """Fill the frames where nothing is pitched. Short gaps (under `max_interp` frames) are crossed in a straight line; a long
    gap (a breath, a rest) holds the last value and moves to the next one over its last `ramp` frames; the ends hold."""
    v = np.asarray(values, np.float64).copy()
    ok = np.asarray(voiced, bool) & np.isfinite(v)
    idx = np.flatnonzero(ok)
    if not len(idx):
        return np.zeros_like(v)
    v[:idx[0]] = v[idx[0]]
    v[idx[-1] + 1:] = v[idx[-1]]
    for a, b in zip(idx[:-1], idx[1:]):
        if b - a <= 1:
            continue
        if b - a <= max_interp:
            v[a + 1:b] = np.linspace(v[a], v[b], b - a + 1)[1:-1]
        else:
            v[a + 1:b] = v[a]
            r = min(ramp, b - a - 1)
            v[b - r:b] = np.linspace(v[a], v[b], r + 2)[1:-1]
    return v


# ---------------------------------------------------------------- chords and voicings
def chord_intervals(chord, tones):
    base = S.QUALITIES.get(chord.get("quality"))
    if base is None:
        root = chord["root_pc"]
        base = sorted({(p - root) % 12 for p in chord["pcs"]}) or [0, 7]
    if tones == "open":
        pick = [0, base[2] if len(base) > 2 else base[-1]]
    elif tones == "triad":
        pick = list(base[:3])
    else:
        pick = list(base)
    return sorted({i % 12 for i in pick})


def _lowest(pc, low):
    return low + ((pc - low) % 12)


def _ladder(ivs, r, lowest, count):
    M = len(ivs)
    p = [int(lowest)]
    for i in range(1, count):
        step = (ivs[(r + i) % M] - ivs[(r + i - 1) % M]) % 12
        p.append(p[-1] + (step or 12))
    return p


def voice_pitches(chord, n_voices, tones, octaves, low, prev, voicing):
    """The note of each voice for one chord: chord tones stacked upward from the lowest voice, which sits in [low, low + 12)."""
    ivs = chord_intervals(chord, tones)
    M = len(ivs)
    root = chord["root_pc"]
    span = M * octaves
    best = None
    for r in (range(M) if (voicing == "smooth" and prev is not None) else [0]):
        lad = _ladder(ivs, r, _lowest((root + ivs[r]) % 12, low), span)
        cand = [lad[k if k < span else k % span] for k in range(n_voices)]
        cost = sum(abs(a - b) for a, b in zip(cand, prev)) if prev is not None else 0
        if best is None or cost < best[0]:
            best = (cost, cand, r)
    return best[1], ivs


def chord_timeline(sheet, tm, heard, at_sec):
    """Per pitch frame, which chord span sounds (-1: none). -> (frame index array, spans)."""
    spans = S.chord_spans(sheet)
    spans = [s for s in spans if s[2].get("root_pc") is not None]
    if not spans:
        raise CreateError(S.NO_CHORDS_MESSAGE[0].upper() + S.NO_CHORDS_MESSAGE[1:])
    b0 = np.array([s[0] for s in spans])
    b1 = np.array([s[1] for s in spans])
    beats = np.asarray(tm.beat(heard.t + at_sec), np.float64)
    idx = np.searchsorted(b0, beats + 1e-9, side="right") - 1
    ok = (idx >= 0) & (beats < b1[np.clip(idx, 0, None)] - 1e-9)
    return np.where(ok, idx, -1), spans


def plan_choir(sheet, tm, heard, values, n_voices, at_sec, approved):
    """The choir's notes: one pitch per voice for each chord that sounds under the singing, and where each chord starts and ends in
    the take's samples."""
    low = values["low_note"] or int(round(heard.median)) - 9
    low = int(min(max(low, 24), 96))
    fidx, spans = chord_timeline(sheet, tm, heard, at_sec)
    used = sorted({int(j) for j in fidx[heard.sing] if j >= 0})
    if not used:
        raise CreateError("none of the take falls on a chord of the lead sheet: check --at-sec (where the take sits in the song) "
                          "and that the sheet's chords cover the singing")
    voicings, flags, prev = {}, {}, None
    for j in range(len(spans)):
        chord = spans[j][2]
        doubtful = (not approved) and chord.get("conf", 1.0) < S.LOW_CONF
        tones = "open" if doubtful else values["tones"]
        pitches, ivs = voice_pitches(chord, n_voices, tones, values["octaves"], low, prev, values["voicing"])
        voicings[j], flags[j] = pitches, {"doubtful": doubtful, "tones": tones}
        prev = pitches
    bounds = {}                                         # the chord spans in the take's samples
    for j, (b0, b1, _) in enumerate(spans):
        bounds[j] = (int(round((float(tm.sec(b0)) - at_sec) * heard.sr)), int(round((float(tm.sec(b1)) - at_sec) * heard.sr)))
    return {"low": low, "fidx": fidx, "spans": spans, "voicings": voicings, "flags": flags, "bounds": bounds, "used": used,
            "rest": fidx < 0, "sing": heard.sing, "notes": notes_of(heard)}


def chord_of_sample(plan, pos):
    """The index of the chord span that sounds at a sample of the take, or -1."""
    for j, (a, b) in plan["bounds"].items():
        if a <= pos < b:
            return j
    return -1


def scale_ladder(pcs):
    return [m for m in range(0, 128) if m % 12 in pcs]


def nearest_index(ladder, x):
    """Index of the ladder tone nearest x (ties go down)."""
    import bisect
    i = bisect.bisect_left(ladder, x)
    if i == 0:
        return 0
    if i >= len(ladder):
        return len(ladder) - 1
    return i - 1 if (x - ladder[i - 1]) <= (ladder[i] - x) else i


def plan_harmony(sheet, tm, heard, notes, values, intervals, at_sec, approved):
    """Per sung note and per voice: the interval in semitones to add to the lead, and the exact tone it belongs to."""
    if not notes:
        raise CreateError("no sung notes were found in this take")
    plans = []
    clashes = 0
    for (a, b, med) in notes:
        tmid = float(heard.t[(a + b) // 2]) + at_sec
        beat = float(tm.beat(tmid))
        bar = S.bar_of(sheet, beat)[0]
        key = S.key_at(sheet, bar)
        pcs = S.scale_pcs(key)
        lad = scale_ladder(pcs)
        d = nearest_index(lad, med)
        lead_tone = lad[d]
        chord = S.chord_at(sheet, beat) if values["snap"] == "chord" else None
        usable = bool(chord and chord["root_pc"] is not None and (approved or chord.get("conf", 1.0) >= S.LOW_CONF))
        row = {"frames": (a, b), "pitch": med, "lead_tone": lead_tone, "bar": bar, "key": key["name"],
               "chord": chord["label"] if usable else "", "voices": []}
        for n in intervals:
            steps = n - 1 if n > 0 else n + 1
            j = min(max(d + steps, 0), len(lad) - 1)
            target, clash, moved = lad[j], False, False
            if usable and target % 12 not in chord["pcs"]:
                cands = [c for c in range(target - 3, target + 4) if c % 12 in chord["pcs"]
                         and ((c > lead_tone) if n > 0 else (c < lead_tone))]
                if cands:
                    target = min(cands, key=lambda c: (abs(c - target), -c if n > 0 else c))
                    moved = True
                else:
                    clash = True
            clashes += int(clash)
            row["voices"].append({"interval": n, "target": int(target), "semis": int(target - lead_tone), "moved": moved, "clash": clash})
        plans.append(row)
    return {"notes": plans, "clashes": clashes}


# ---------------------------------------------------------------- the pitch engine
# A voice is made of PIECES of the take, each moved by ONE steady amount of pitch. Rubber Band's offline R3 engine moves a steady
# pitch very well and puts the result where it belongs in time; its moving-pitch mode (--pitchmap) delays the sound by an amount
# that depends on the shift (about 45 ms times 1/ratio - 1: 20 to 45 ms at plus or minus a fifth), so a voice made with it
# would arrive at a different time on every note. Pieces that need the same shift are put in one buffer, with silence between
# them, and shifted in one pass; the pieces are then crossfaded back together.
QUANT = 0.1                     # semitones: pieces that are flattened share a pass when their shifts agree to this
CTX_S, PAD_S, EDGE_S = 0.025, 0.2, 0.005
FORMANT_MARGIN_S = 0.3          # the vowel-colour pass works on the singing and this much round it: the rests are left alone
FLATTEN_LIMIT = 1.0             # semitones: the most a note's own wobble is stretched or squeezed to flatten it


def tile_cores(heard, notes):
    """[(s0, s1, note index)]: every phrase cut into one core per sung note, with no gap between cores. A cut between two notes that
    follow each other closely goes in the middle of what lies between them (the change of note); after a longer gap (a consonant,
    a breath) it goes just before the next note, so the consonant moves with the note it leads into."""
    fs = heard.frame_samples
    cores = []
    for A, B in heard.phrases:
        idx = [i for i, (a, b, _) in enumerate(notes) if A <= fs[a] < B]
        if not idx:
            continue
        cuts = [A]
        for p, q in zip(idx[:-1], idx[1:]):
            end_p, start_q = notes[p][1] - 1, notes[q][0]
            if start_q - end_p - 1 <= 12:
                cut = (int(fs[end_p]) + int(fs[start_q])) // 2
            else:
                cut = int(fs[max(end_p + 1, start_q - 3)])
            cuts.append(max(cut, cuts[-1] + 1))
        cuts.append(B)
        for k, i in enumerate(idx):
            if cuts[k + 1] > cuts[k]:
                cores.append((int(cuts[k]), int(cuts[k + 1]), i))
    return cores


def split_cores(cores, cut_points):
    """The cores cut again where a chord changes inside a note: [(s0, s1, note index, True when the start is such a cut)]."""
    out_ = []
    for s0, s1, i in cores:
        inside = sorted({int(c) for c in cut_points if s0 + 1 < c < s1 - 1})
        edges = [s0] + inside + [s1]
        for k in range(len(edges) - 1):
            out_.append((edges[k], edges[k + 1], i, k > 0))
    return out_


def build_pieces(cores, notes, T_of, Q_of, f, quant=QUANT):
    """The pieces of one voice. T_of(piece) is the exact pitch (MIDI, float) the piece must sit on, or None to follow the singer;
    Q_of(piece) the shift in semitones for a piece that follows. Pieces that agree are joined. -> list of dicts."""
    pcs = []
    for s0, s1, i, chord_cut in cores:
        piece = {"s0": s0, "s1": s1, "note": i, "chord_cut": chord_cut, "f": f}
        T = T_of(piece)
        if T is False:                                  # a rest: nothing is sung here
            piece["rest"] = True
            pcs.append(piece)
            continue
        if T is None:
            piece["Q"], piece["q"] = float(Q_of(piece)) - f, None
        else:
            exact = float(T) - (notes[i][2] + f)
            piece["Q"] = round(exact / quant) * quant
            piece["q"] = float(T) - piece["Q"]
        piece["Q"] = float(np.clip(piece["Q"], -MAX_STEP_SEMIS, MAX_STEP_SEMIS))
        pcs.append(piece)
    merged = []
    for p in pcs:
        last = merged[-1] if merged else None
        if (last and not p.get("rest") and not last.get("rest") and last["s1"] == p["s0"] and abs(last["Q"] - p["Q"]) < 1e-6
                and ((last["q"] is None and p["q"] is None) or (last["q"] is not None and p["q"] is not None and abs(last["q"] - p["q"]) < 1e-6))):
            last["s1"] = p["s1"]
            continue
        merged.append(dict(p))
    return merged


def _flatten(x, heard, e0, e1, q, f):
    """x[e0:e1] read at a speed that follows the singer's own wobble, so that it sits on the pitch q (semitones, MIDI) and is held
    there; the read position is brought back to the start's at the end, so the timing does not drift."""
    n = e1 - e0
    fa = int(np.searchsorted(heard.frame_samples, e0 - 2 * HOP * heard.sr // SR_A, "left"))
    fb = int(np.searchsorted(heard.frame_samples, e1 + 2 * HOP * heard.sr // SR_A, "right"))
    fa, fb = max(0, fa - 1), min(len(heard.m), fb + 1)
    m = heard.m[fa:fb] + f
    ok = np.isfinite(m) & (np.abs(m - q) <= 0.8)               # only the frames of this note: a neighbour's pitch is not ours to flatten
    if ok.sum() < 2:
        return x[e0:e1].copy()
    dev = np.clip(q - fill_gaps(np.where(ok, m, np.nan), ok), -FLATTEN_LIMIT, FLATTEN_LIMIT)
    d = np.interp(np.arange(e0, e1), heard.frame_samples[fa:fb], dev)
    rate = 2.0 ** (d / 12.0)
    delta = np.cumsum(rate - 1.0)
    delta -= delta[-1] * np.arange(1, n + 1) / float(n)                  # back to zero at the end: no drift in time
    return audio.frac_read(x, np.arange(e0, e1) + delta).astype(np.float32)


def shift_group(buf, sr, Q):
    """One buffer moved by Q semitones with its formants kept. Rubber Band's offline engine puts a steady shift back where it
    belongs in time (measured here: within about 2 ms, the width of a waveform's own ripple), so nothing is realigned."""
    if abs(Q) < 0.0005:
        return buf.copy()
    return audio.pitch_shift(buf.reshape(-1, 1), sr, float(Q), keep_formant=True)[:, 0].astype(np.float32)


def _hx(ms, sr):
    return max(0, int(round(ms / 1000.0 * sr / 2.0)))


def render_pieces(heard, x, pieces, glide_ms, workers=1):
    """The voice from its pieces: mono, exactly the take's length, lined up with it. `x` is the take (after any formant pass).
    `workers` is how many of the pitch passes may run at once (the result is the same bytes either way)."""
    sr, n = heard.sr, heard.n
    live = [p for p in pieces if not p.get("rest")]
    for a, b in zip(pieces[:-1], pieces[1:]):                    # how long each join is: half of it either side
        a["h_right"] = b["h_left"] = 0
        if a["s1"] == b["s0"] and not a.get("rest") and not b.get("rest"):
            h = _hx(max(glide_ms, 2.0) if b.get("chord_cut") else min(max(glide_ms, 2.0), 12.0), sr)
            h = min(h, (a["s1"] - a["s0"]) // 4, (b["s1"] - b["s0"]) // 4)
            a["h_right"] = b["h_left"] = max(h, 0)
    ctx = int(CTX_S * sr)
    for p in live:
        p.setdefault("h_left", 0)
        p.setdefault("h_right", 0)
        e0 = max(0, p["s0"] - p["h_left"] - ctx)
        e1 = min(n, p["s1"] + p["h_right"] + ctx)
        p["e"] = (e0, e1)
        p["in"] = _flatten(x, heard, e0, e1, p["q"], p.get("f", 0.0)) if p["q"] is not None else x[e0:e1].copy()
    groups = {}
    for idx, p in enumerate(live):
        groups.setdefault(round(p["Q"], 4), []).append(idx)
    res = np.zeros(n, np.float32)
    pad = np.zeros(int(PAD_S * sr), np.float32)
    bufs = []
    for Q, idxs in sorted(groups.items()):
        parts, at = [pad], len(pad)
        for k in idxs:
            live[k]["at"] = at
            parts += [live[k]["in"], pad]
            at += len(live[k]["in"]) + len(pad)
        bufs.append((Q, idxs, np.concatenate(parts)))
    if workers > 1 and len(bufs) > 1:                                  # the passes are independent programs: run several at once
        with ThreadPoolExecutor(max_workers=min(workers, len(bufs))) as ex:
            moved = list(ex.map(lambda b: shift_group(b[2], sr, b[0]), bufs))
    else:
        moved = None
    for gi, (Q, idxs, buf) in enumerate(bufs):                         # always put back in the same order, so the sum is the same bytes
        shifted = moved[gi] if moved is not None else shift_group(buf, sr, Q)
        for k in idxs:
            p = live[k]
            m = len(p["in"])
            seg = np.zeros(m, np.float32)
            a0 = p["at"]
            lo, hi = max(0, a0), min(len(shifted), a0 + m)
            if hi > lo:
                seg[lo - a0:hi - a0] = shifted[lo:hi]
            e0 = p["e"][0]
            r0, r1 = p["s0"] - p["h_left"], p["s1"] + p["h_right"]
            core = seg[r0 - e0:r1 - e0].astype(np.float32)
            w = np.ones(len(core), np.float32)
            fin = 2 * p["h_left"] if p["h_left"] else min(int(EDGE_S * sr), len(core) // 2)
            fout = 2 * p["h_right"] if p["h_right"] else min(int(EDGE_S * sr), len(core) // 2)
            if fin:
                w[:fin] *= audio.fade_curve(fin, "in").astype(np.float32)
            if fout:
                w[len(core) - fout:] *= audio.fade_curve(fout, "out").astype(np.float32)
            res[r0:r0 + len(core)] += core * w
    return res


def formant_pass(heard, f, rb):
    """The take with its vowel colour moved `f` semitones (and its pitch with it): a plain pitch shift without formant preservation.
    Only with Rubber Band; without it the take is returned as it is."""
    if not rb or abs(f) < 0.02:
        return heard.mono
    x, sr, n = heard.mono, heard.sr, heard.n
    margin = int(FORMANT_MARGIN_S * sr)
    spans = []                                                   # only where there is singing (and a margin round it): rests are not moved
    for a, b in heard.phrases:
        a, b = max(0, a - margin), min(n, b + margin)
        if spans and a <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], b)
        else:
            spans.append([a, b])
    if sum(b - a for a, b in spans) >= 0.85 * n:
        return audio.pitch_shift(x.reshape(-1, 1), sr, float(f), keep_formant=False)[:, 0].astype(np.float32)
    pad = np.zeros(int(PAD_S * sr), np.float32)
    parts, at = [pad], len(pad)
    for a, b in spans:
        parts += [x[a:b], pad]
        at += (b - a) + len(pad)
    shifted = audio.pitch_shift(np.concatenate(parts).reshape(-1, 1), sr, float(f), keep_formant=False)[:, 0].astype(np.float32)
    res = x.copy()
    at = len(pad)
    for a, b in spans:
        res[a:b] = shifted[at:at + (b - a)]
        at += (b - a) + len(pad)
    return res


# ---------------------------------------------------------------- one voice, finished
def pan_gains(p):
    th = (float(p) + 1.0) * math.pi / 4.0
    return math.cos(th), math.sin(th)


def pan_positions(n, spread, g=None):
    """Where each voice sits: centre-out for a stack (the first voice nearest the middle), or shuffled for a wall."""
    if n == 1:
        return [0.0]
    pos = np.linspace(-1.0, 1.0, n)
    if g is not None:
        order = g.permutation(n)
    else:
        order = sorted(range(n), key=lambda i: (abs(pos[i]), pos[i]))
    return [float(pos[order[k]] * spread) for k in range(n)]


def apply_timing(v, sr, phrases, offsets_ms):
    """Each phrase of the voice moved by its own white offset (the gaps between phrases are quiet, so nothing is heard to jump)."""
    res = np.zeros(len(v), np.float32)
    fade = int(0.010 * sr)
    for (a, b), ms in zip(phrases, offsets_ms):
        audio.place(res, v[a:b], a + float(ms) * sr / 1000.0, fade_in=fade, fade_out=fade)
    return res


def finish_voice(heard, v, level_db, pan, timing_ms, rest_mask=None):
    """Level it to the take, then time it and pan it. -> (stereo float32, the level it really has under the take in dB). The level is
    measured on the sounding parts of the take (not where the voice rests)."""
    sr = heard.sr
    mask = heard.mask if rest_mask is None else heard.mask & ~rest_mask
    ref = heard.active_rms(heard.mono, mask)
    cur = heard.active_rms(v, mask)
    if cur < 1e-9 or ref < 1e-9:
        return np.zeros((heard.n, 2), np.float32), -120.0
    mono = apply_timing(v * np.float32(ref / cur * _ud(-level_db)), sr, heard.phrases, timing_ms)
    l, r = pan_gains(pan)
    st = np.stack([mono * np.float32(l), mono * np.float32(r)], axis=1)
    return st, _db(_power_rms(st, mask) / ref)


def _power_rms(st, mask):
    sel = np.asarray(st)[mask[:len(st)]].astype(np.float64)
    return float(np.sqrt(np.mean(np.sum(sel ** 2, axis=1)))) if len(sel) else 0.0


# ---------------------------------------------------------------- measuring the result
def measure_pitch(x, sr):
    """(t, MIDI pitch NaN where unpitched) of a mono voice, repaired the same way as the take's."""
    t, m, _ = track_pitch(np.asarray(x, np.float32), sr)
    return t, repair_pitch(m)[0]


def carrier_spread(x, sr, heard, notes, edge_frames=7):
    """How flat the carrier is: the spread in cents (5th to 95th percentile, centred on the median) of its pitched frames on the
    sounding parts, leaving out `edge_frames` frames either side of each note change, where a pitch tracker slips."""
    t, m = measure_pitch(x, sr)
    n = min(len(m), len(heard.voiced))
    sel = np.isfinite(m[:n]) & heard.voiced[:n]
    edges = np.zeros(n, bool)
    for a, b, _ in notes:
        edges[max(0, a - edge_frames):a + edge_frames] = True
        edges[max(0, b - edge_frames):b + edge_frames] = True
    sel &= ~edges
    if sel.sum() < 10:
        return None
    v = m[:n][sel]
    med = float(np.median(v))
    lo, hi = np.percentile(v, [5, 95])
    return {"median": med, "spread_cents": float((hi - lo) * 100.0), "std_cents": float(np.std(v) * 100.0), "frames": int(sel.sum())}


def on_chord_tones(x, sr, heard, plan, tol_cents=35.0, edge_frames=7):
    """What share of a choir voice's pitched frames sit within tol_cents of a tone of the chord at that moment, leaving out
    the frames near a chord change. -> (share 0-1, frames)."""
    t, m = measure_pitch(x, sr)
    n = min(len(m), len(heard.t))
    fidx = plan["fidx"][:n]
    edge = np.zeros(n, bool)
    ch = np.flatnonzero(np.diff(fidx) != 0) + 1
    for c in ch:
        edge[max(0, c - edge_frames):c + edge_frames] = True
    sel = np.isfinite(m[:n]) & (fidx >= 0) & plan["sing"][:n] & ~edge
    if sel.sum() < 10:
        return None
    hit = 0
    for f in np.flatnonzero(sel):
        pcs = plan["spans"][fidx[f]][2]["pcs"]
        d = min(abs(((m[f] - p) + 6.0) % 12.0 - 6.0) for p in pcs)
        hit += int(d * 100.0 <= tol_cents)
    return float(hit) / int(sel.sum()), int(sel.sum())


# ---------------------------------------------------------------- the traits of the voices of one take
def traits(values, mode, n, seed, take, cap_ms, n_phrases):
    """Everything that differs from voice to voice and from take to take, drawn from seeded streams (new numbers for each take)."""
    g_det, g_for = rng.rng(seed, take, 0, "stack-detune"), rng.rng(seed, take, 0, "stack-formant")
    g_pan, g_lvl = rng.rng(seed, take, 0, "stack-pan"), rng.rng(seed, take, 0, "stack-level")
    if mode == "wall":
        strat = lambda g: ((np.arange(n) + g.uniform(0.1, 0.9, n)) / n * 2.0 - 1.0)[g.permutation(n)]
        det = values["detune_cents"] * strat(g_det)
        form = values["formant"] * strat(g_for)
        pan = pan_positions(n, values["spread"], g_pan)
    else:
        sg = np.array([1.0 if k % 2 == 0 else -1.0 for k in range(n)])
        det = values["detune_cents"] * sg * g_det.uniform(0.5, 1.0, n)
        form = values["formant"] * -sg * g_for.uniform(0.5, 1.0, n)
        pan = pan_positions(n, values["spread"])
    level = np.array([values["level_db"] + k * values["step_db"] for k in range(n)], np.float64)
    if mode == "wall" and values["level_scatter_db"] > 0:
        level = level + np.clip(g_lvl.normal(0.0, values["level_scatter_db"], n), -2 * values["level_scatter_db"],
                                2 * values["level_scatter_db"])
        level = np.maximum(level, MIN_UPPER_DB)
    timing = [rng.jitter_ms(rng.rng(seed, take, k + 1, "stack-timing"), n_phrases, values["timing_ms"], cap_ms) for k in range(n)]
    return {"detune": [float(x) for x in det], "formant": [float(x) for x in form], "pan": pan, "level": [float(x) for x in level],
            "timing": timing}


# ---------------------------------------------------------------- the report
def estimate_seconds(seconds, passes, takes, workers):
    """A rough time for the whole job: the pitch passes (side by side), plus listening, measuring and writing (about 0.03 s a second).
    Measured on ten cores: a 192 s take, 9 passes, 4 at a time: 13 s; this says about 19 s (it errs on the long side)."""
    return seconds * (passes * SPEED / max(1, workers) + 0.03) * takes


def _spans_text(plan, heard, limit=10):
    rows, seen = [], set()
    for j in plan["used"]:
        if j in seen:
            continue
        seen.add(j)
        beat0, _, chord = plan["spans"][j]
        flag = plan["flags"][j]
        notes_ = " ".join(_name(p) for p in plan["voicings"][j])
        rows.append((beat0, chord, flag, notes_))
    lines = []
    for beat0, chord, flag, notes_ in rows[:limit]:
        tag = "  (doubtful chord: root and fifth only)" if flag["doubtful"] else ""
        lines.append(f"    {chord['label']:<7} {notes_}{tag}")
    if len(rows) > limit:
        lines.append(f"    ... and {len(rows) - limit} more chord{'s' if len(rows) - limit != 1 else ''}")
    return lines


def _fmt_ms(ms):
    return "none" if not len(ms) or float(np.max(np.abs(ms))) < 1e-9 else f"{float(np.min(ms)):+.1f} to {float(np.max(ms)):+.1f} ms"


def _mono_word(y):
    return "mono" if y.shape[1] == 1 else "stereo, mixed to mono" if y.shape[1] == 2 else f"{y.shape[1]} channels, mixed to mono"


# ---------------------------------------------------------------- lock
def _previous_voices(run, n_voices, sr, n):
    """The kept take of the newest earlier run: ({voice number: stereo audio restored to its level before the safety gain}) or an error."""
    p = run.previous()
    if p is None:
        raise CreateError(f"--lock found no earlier hypnomix stack run in {run.out.name}: make one first with --out, then lock the bars you like")
    files = {}
    plan_file = None
    for t in p["manifest"].get("takes", []):
        if t["n"] == p["take"]:
            for f in t["files"]:
                m = re.search(r"-voice(\d+)\.wav$", f["name"])
                if m and (p["folder"] / f["name"]).is_file():
                    files[int(m.group(1))] = p["folder"] / f["name"]
                if f["name"].endswith("-plan.json") and (p["folder"] / f["name"]).is_file():
                    plan_file = p["folder"] / f["name"]
    if not files or plan_file is None:
        raise CreateError(f"--lock found no voices of take {p['take']} in {p['folder'].name}: it was not made by hypnomix stack, or files were moved")
    import json
    pl = json.loads(plan_file.read_text(encoding="utf-8"))
    if pl.get("voices_count") != n_voices or sorted(files) != list(range(1, n_voices + 1)):
        raise CreateError(f"the earlier take has {len(files)} voices and this run has {n_voices}: use the same --voices and --intervals, "
                          f"or drop --lock")
    res = {}
    back = _ud(-float(pl.get("safety_gain_db", 0.0)))
    for k, f in files.items():
        y, fsr = audio.load(f, dtype=np.float32)
        if fsr != sr or len(y) != n:
            raise CreateError(f"the earlier take's voices are {len(y) / fsr:.2f} s at {fsr} Hz and this take is {n / sr:.2f} s at {sr} Hz: "
                              f"use the same take file, or drop --lock")
        res[k] = y * np.float32(back)
    return res, p["take"]


def put_back_bars(new, base, ranges, sr, fade_ms=10.0):
    """`base` put back over each (a, z) sample range of `new` (on a copy), with short equal-power fades just outside the range."""
    res = np.array(new, copy=True)
    last = len(res)
    f = max(1, int(round(fade_ms / 1000.0 * sr)))
    for a, z in ranges:
        a, z = max(0, min(a, last)), max(0, min(z, last))
        if z <= a:
            continue
        res[a:z] = base[a:z]
        fa = min(f, a)
        if fa > 0:
            res[a - fa:a] = base[a - fa:a] * audio.fade_curve(fa, "in")[:, None] + new[a - fa:a] * audio.fade_curve(fa, "out")[:, None]
        fz = min(f, last - z)
        if fz > 0:
            res[z:z + fz] = base[z:z + fz] * audio.fade_curve(fz, "out")[:, None] + new[z:z + fz] * audio.fade_curve(fz, "in")[:, None]
    return res


def _lock_ranges(tm, lock, sr, at_sec, n, n_bars):
    runs, cur = [], []
    for b in sorted(set(lock)):
        if cur and b == cur[-1] + 1:
            cur.append(b)
        else:
            if cur:
                runs.append((cur[0], cur[-1]))
            cur = [b]
    if cur:
        runs.append((cur[0], cur[-1]))
    shift = int(round(at_sec * sr))
    out_ = []
    for b0, b1 in runs:
        a, z = audio.bars_to_samples(tm, b0, b1, sr, n_bars)
        out_.append((a - shift, z - shift))
    return out_


# ---------------------------------------------------------------- notes as MIDI
def choir_parts(plan, heard, tm, at_sec, n_voices, cores):
    """The choir's notes at the rhythm of the sung notes: each voice re-sounds with every sung note (as the audio does) and changes tone
    where the chord changes. `cores` are the pieces the voices are cut into: (first sample, end sample, sung note, chord cut)."""
    pieces = []
    for s0, s1, i, _ in cores:
        j = chord_of_sample(plan, (s0 + s1) // 2)
        if j >= 0:
            pieces.append((s0, s1, i, j))
    parts = []
    for k in range(n_voices):
        ns, last = [], None
        for s0, s1, i, j in pieces:
            pitch = int(plan["voicings"][j][k])
            b0 = float(tm.beat(s0 / float(heard.sr) + at_sec))
            b1 = float(tm.beat(s1 / float(heard.sr) + at_sec))
            if last is not None and last["end"] == s0 and last["note"] == i and last["pitch"] == pitch:
                ns[-1] = N.Note(ns[-1].start_beat, b1 - ns[-1].start_beat, pitch, 80, tag="choir")       # the same tone across a chord change
            elif b1 - b0 > 0.05:
                ns.append(N.Note(b0, b1 - b0, pitch, 80, tag="choir"))
            else:
                continue
            last = {"end": s1, "note": i, "pitch": pitch}
        parts.append(N.Part(f"Choir voice {k + 1}", "voice", ns, {"generator": "stack", "voice": k + 1}))
    return parts


def harmony_parts(hp, heard, tm, at_sec, n_voices, intervals):
    parts = []
    for k in range(n_voices):
        ns = []
        for row in hp["notes"]:
            a, b = row["frames"]
            b0 = float(tm.beat(float(heard.t[a]) + at_sec))
            b1 = float(tm.beat(float(heard.t[min(b, len(heard.t) - 1)]) + at_sec))
            if b1 - b0 > 0.05:
                ns.append(N.Note(b0, b1 - b0, int(row["voices"][k]["target"]), 80, tag="harmony"))
        parts.append(N.Part(f"Harmony {interval_label(intervals[k])}", "voice", ns, {"generator": "stack", "voice": k + 1}))
    return parts


# ---------------------------------------------------------------- main
def _check_options(values, mode, run):
    only = {"choir": CHOIR_ONLY, "harmony": HARMONY_ONLY, "wall": WALL_ONLY}
    for m, keys in only.items():
        if m != mode:
            ign = [k.replace("_", "-") for k in keys if k in values.given or k in values.from_preset]
            if ign:
                run.warn(f"--{', --'.join(ign)} only matter{'s' if len(ign) == 1 else ''} in {m} mode and {'is' if len(ign) == 1 else 'are'} "
                         f"ignored in {mode} mode")


def voice_count(values, mode, intervals):
    v = values["voices"]
    if mode == "harmony":
        if v and v > len(intervals):
            raise CreateError(f"--voices {v} asks for more voices than the {len(intervals)} interval{'s' if len(intervals) != 1 else ''} "
                              f"in --intervals: add intervals, or lower --voices")
        return v or len(intervals)
    if mode == "choir":
        n = v or DEFAULT_CHOIR
        if not 2 <= n <= 8:
            raise CreateError(f"a choir takes 2 to 8 voices, not {n}")
        return n
    n = v or DEFAULT_WALL
    if n < 2:
        raise CreateError("a wall needs at least 2 doubles: use --voices 2 or more")
    return n




def wall_voice(heard, semis, formant, rb):
    """One double: the take moved by a tiny steady pitch, with its vowel colour moved by `formant` semitones (Rubber Band only):
    two passes, the first carrying pitch and colour up together, the second bringing the pitch to its place and keeping the colour.
    (hypnomix's vocalign formant tool does the same, but it lines the result up from the loudness shape, which put a 0.3 semitone
    shift of a legato line 60 ms late in tests, so the passes are made here with nothing realigned.)"""
    sr = heard.sr
    x = heard.mono.reshape(-1, 1)
    if abs(semis) < 0.0005 and (abs(formant) < 0.02 or not rb):
        return heard.mono.copy()
    if rb and abs(formant) >= 0.02:
        x = audio.pitch_shift(x, sr, float(formant), keep_formant=False)
        return audio.pitch_shift(x, sr, float(semis) - float(formant), keep_formant=True)[:, 0].astype(np.float32)
    return audio.pitch_shift(x, sr, float(semis), keep_formant=True)[:, 0].astype(np.float32)


def rest_samples(pieces, n):
    mask = np.zeros(n, bool)
    for p in pieces:
        if p.get("rest"):
            mask[p["s0"]:p["s1"]] = True
    return mask


def main(argv=None):
    ap = out.parser("stack", __doc__, PARAMS, PRESETS, takes=2)
    ap.add_argument("src", metavar="TAKE", help="the vocal take (any audio file hypnomix reads, up to 10 minutes)")
    a = ap.parse_args(argv)
    values = params.resolve(a, PARAMS, PRESETS)
    mode = values["mode"]
    hide = {"choir": HARMONY_ONLY + WALL_ONLY, "harmony": CHOIR_ONLY + WALL_ONLY, "wall": CHOIR_ONLY + HARMONY_ONLY}[mode]
    full_report = values.report
    values.report = lambda only=None: full_report(only=[k for k in values if k not in hide])
    run = out.Run.from_args("stack", a, values)
    intervals = parse_intervals(values["intervals"]) if mode == "harmony" else []
    n_voices = voice_count(values, mode, intervals)
    if mode == "harmony":
        intervals = intervals[:n_voices]
    _check_options(values, mode, run)
    y, sr = audio.load(a.src, dtype=np.float32)
    seconds = len(y) / float(sr)
    if len(y) == 0:
        raise CreateError(f"{Path(a.src).name} holds no audio")
    if seconds > MAX_MINUTES * 60.0:
        raise CreateError(f"{Path(a.src).name} is {seconds / 60.0:.1f} minutes long: stack works on up to {MAX_MINUTES:.0f} minutes, "
                          f"cut it into parts first")
    if mode != "wall" and not a.sheet:
        raise CreateError(f"{mode} mode follows the song's chords and key: give --sheet PATH (make one with hypnomix leadsheet)")
    if run.lock and not a.sheet:
        raise CreateError("--lock names bars of the song, so it needs its lead sheet: give --sheet PATH")
    sheet = run.load_sheet(required=False, need_chords=(mode == "choir" or (mode == "harmony" and values["snap"] == "chord")))
    tm = run.timemap() if sheet is not None else None
    approved = bool(sheet and sheet.get("approved"))
    at_sec = float(values["at_sec"])
    bars_text = ""
    if values["bars"].strip():
        if sheet is None:
            raise CreateError("--bars names bars of the song, so it needs its lead sheet: give --sheet PATH")
        wanted = out.parse_lock(values["bars"], flag="--bars")
        if not wanted or wanted != list(range(wanted[0], wanted[-1] + 1)):
            raise CreateError(f"--bars {values['bars']!r}: give one run of bars, like 9-16")
        run.check_bars([wanted[0], wanted[-1]], what="--bars")
        t0, t1 = (float(tm.sec(S.beat_of(sheet, b))) for b in (wanted[0], wanted[-1] + 1))
        s0, s1 = max(0, int(round((t0 - at_sec) * sr))), min(len(y), int(round((t1 - at_sec) * sr)))
        if s1 - s0 < int(0.2 * sr):
            raise CreateError(f"bars {wanted[0]}-{wanted[-1]} ({t0:.1f} s to {t1:.1f} s of the song) hold almost none of this take, which "
                              f"covers {at_sec:.1f} s to {at_sec + seconds:.1f} s: choose other --bars or give --at-sec")
        y = y[s0:s1]
        at_sec = at_sec + s0 / float(sr)
        values["at_sec"] = round(at_sec, 6)                  # what the files start at, so land puts them where they belong
        values.given.add("at_sec")
        bars_text = f"bars {wanted[0]}-{wanted[-1]} only ({len(y) / float(sr):.1f} s of {seconds:.1f} s, starting at {at_sec:.3f} s of the song); "
        seconds = len(y) / float(sr)
    if run.lock:
        if not run.writing:
            raise CreateError("--lock keeps bars from the previous take written in --out: give --out DIR (the same folder as before)")
        try:
            run.need_lock_source()                 # marks --lock as read; this tool keeps audio, and finds it itself
        except CreateError:
            pass
    rb = audio.rubberband_path() is not None
    stem = _safe_stem(a.src)
    run.title(f"{Path(a.src).name}")
    heard = listen(y, sr)
    notes = notes_of(heard)
    if heard.pitched_share < 0.6:
        run.warn(f"only {100 * heard.pitched_share:.0f}% of the sounding part of the take holds a steady pitch: the rest (speech, breaths, "
                 f"effects, several voices at once?) cannot be moved with the singing, so listen to the result with care")
    run.say(f"Take: {Path(a.src).name}, {bars_text}{seconds:.2f} s, {sr} Hz, {_mono_word(y)}; {len(heard.phrases)} phrase{'s' if len(heard.phrases) != 1 else ''}, "
            f"{len(notes)} sung note{'s' if len(notes) != 1 else ''}, middle pitch {_name(heard.median)} (range {_name(heard.lo)} to "
            f"{_name(heard.hi)}); {heard.repaired} frame{'s' if heard.repaired != 1 else ''} of the pitch track repaired")
    if sheet is not None:
        end_sec = float(tm.sec(S.total_beats(sheet)))
        if at_sec + seconds > end_sec + 1.0:
            run.warn(f"the take runs {at_sec + seconds - end_sec:.1f} s past the last bar of the lead sheet: there is no chord or key there")
    cap = S.jitter_cap_ms(sheet, "voice") if sheet is not None else S.DEFAULT_JITTER_MS
    measured = bool(sheet is not None and S.feel_role(sheet, "voice")[1])
    if values["timing_ms"] > 0:
        if measured:
            run.say(f"Timing: white offsets with a standard deviation of {min(values['timing_ms'], cap):.1f} ms at most (single offsets can be up to "
                    f"three times that); the lead sheet measured this singer {cap:.1f} ms loose, which is the limit on the standard deviation"
                    + (f" (you asked for {values['timing_ms']:.1f} ms)" if values["timing_ms"] > cap else ""))
        else:
            run.say(f"Timing: white offsets with a standard deviation of {min(values['timing_ms'], cap):.1f} ms at most (single offsets can be up "
                    f"to three times that); {'no lead sheet was given' if sheet is None else 'the lead sheet has no measurement of this singer'}, "
                    f"so the stated default limit of {S.DEFAULT_JITTER_MS:.0f} ms on the standard deviation applies")
    plan = hp = None
    if mode == "choir":
        plan = plan_choir(sheet, tm, heard, values, n_voices, at_sec, approved)
        doubt = [plan["spans"][j][2]["label"] for j in plan["used"] if plan["flags"][j]["doubtful"]]
        if doubt:
            run.warn("these chords were heard with doubt and the sheet is a draft, so the choir sings only the root and fifth there: "
                     + ", ".join(sorted(set(doubt))) + ". Correct and approve the lead sheet to hear the full chord")
        rest = int(((plan["rest"]) & plan["sing"]).sum())
        if rest * FRAME_S >= MIN_REST_WARN_S:                  # a frame or two of padding past the last bar is not a rest
            run.warn(f"{rest * FRAME_S:.1f} s of the singing has no chord under it (N.C. or past the lead sheet): the choir rests there")
        run.say(f"Choir: {n_voices} voices on the {values['tones']} of each chord, {values['octaves']} octave{'s' if values['octaves'] != 1 else ''}, "
                f"lowest voice from {_name(plan['low'])}, {values['voicing']} voicing, {values['glide_ms']:.0f} ms glide between chords")
        run.say("  chord   voices, lowest first")
        for l in _spans_text(plan, heard):
            run.say(l)
    elif mode == "harmony":
        hp = plan_harmony(sheet, tm, heard, notes, values, intervals, at_sec, approved)
        keys = sorted({r["key"] for r in hp["notes"]})
        how = "held dead on each tone (an EFFECT, not a correction)" if values["hard"] else "following the lead's own drift"
        run.say(f"Harmony: {n_voices} voice{'s' if n_voices != 1 else ''} ({', '.join(interval_label(n) for n in intervals)}) on {len(hp['notes'])} "
                f"sung notes, in {', '.join(keys)}; {how}; {'chord tones where the scale tone clashes' if values['snap'] == 'chord' else 'scale tones'}")
        if hp["clashes"]:
            run.warn(f"{hp['clashes']} voice note{'s' if hp['clashes'] != 1 else ''} sit on a scale tone that is not in the chord and no chord tone is "
                     f"within reach on that side: listen there, or try --snap chord or other intervals")
        if not approved and S.key_at(sheet, 1).get("conf", 1.0) <= 0.0:
            run.warn("the lead sheet carries no key reading (it says C major with no confidence): open it and set the key before trusting these intervals")
        for row in hp["notes"][:6]:
            run.say(f"    bar {row['bar']:<3} lead {_name(row['pitch'])}: " + "  ".join(f"{_name(v['target'])}" for v in row["voices"]))
        if len(hp["notes"]) > 6:
            run.say(f"    ... and {len(hp['notes']) - 6} more notes")
    else:
        run.say(f"Wall: {n_voices} doubles of the take, each with its own detune (up to {values['detune_cents']:.1f} cents), vowel colour (up to "
                f"{values['formant']:.1f} semitones), timing, level and pan")
    if not rb:
        run.warn("Rubber Band is not available here (" + ("switched off with HYPNOMIX_NO_RUBBERBAND" if os.environ.get("HYPNOMIX_NO_RUBBERBAND")
                                                         else "install it with: brew install rubberband")
                 + "). The built-in phase vocoder moves the pitch instead: the vowel colour moves with the pitch, there is no formant shift, "
                   "and the sound is rougher. It is a stand-in, not a replacement.")
    form_pass = rb and values["formant"] >= 0.02
    make_carrier = mode == "choir" and (values["carrier_lane"] or values["keep_stages"])
    passes = n_voices * (2 if form_pass else 1) + (1 if make_carrier else 0)
    workers = max(1, min(6, os.cpu_count() or 1, n_voices))
    inner = max(1, min(4, (os.cpu_count() or 1) // workers))             # each voice may also run its own pitch passes side by side
    est = estimate_seconds(float(len(heard.mono)) / sr, passes, 1, workers)
    run.say(f"Makes per take: {n_voices} voice file{'s' if n_voices != 1 else ''}, the sum" + (", the notes as MIDI" if mode != "wall" else "")
            + f"; about {est:.0f} s of work per take on this computer (an estimate: {passes} passes over the take, {workers} at a time)")
    if values["hard"] and mode == "harmony":
        run.warn("--hard is an effect, not a correction: the voices are held on their tones and the singer's own wobble is taken out of them")
    stack_note = "the voices alone (the lead is not in it)"
    takes = run.take_numbers()
    # ------------------------------------------------------------ report only: say what would be written, then stop
    if run.report_only:
        tr = traits(values, mode, n_voices, run.seed, 1, cap if values["timing_ms"] > 0 else 0.0, len(heard.phrases))
        run.say("Voices of take 1 (the other takes draw new small differences; the notes are the same):")
        for k in range(n_voices):
            what = f"{interval_label(intervals[k])}, " if mode == "harmony" else ""
            run.say(f"    voice {k + 1}: {what}{-tr['level'][k]:.1f} dB, pan {tr['pan'][k]:+.2f}, detune {tr['detune'][k]:+.1f} cents, "
                    f"vowel colour {(tr['formant'][k] if rb else 0.0) + 0.0:+.2f} st, timing {_fmt_ms(tr['timing'][k])}")
        ph = np.zeros((1, 2), np.float32)
        for take in takes:
            for k in range(n_voices):
                run.write_wav(f"{stem}-take{take}-voice{k + 1:02d}.wav", ph, sr, take=take, seconds=round(seconds, 3), voice=k + 1)
            run.write_wav(f"{stem}-take{take}-stack.wav", ph, sr, take=take, seconds=round(seconds, 3), holds=stack_note)
            if mode != "wall":
                run.write_text(f"{stem}-take{take}-notes.mid", "", take=take, holds="the notes the voices sing", encoding="utf-8")
            run.write_text(f"{stem}-take{take}-plan.json", "", take=take, encoding="utf-8")
        if mode == "choir" and values["keep_stages"]:
            run.write_wav(f"{stem}-carrier.wav", ph, sr, seconds=round(seconds, 3), holds="the take flattened to one held pitch")
        return run.finish()
    # ------------------------------------------------------------ write: render every take
    cores0 = tile_cores(heard, notes)
    if mode == "choir":
        cuts = sorted({c for ab in plan["bounds"].values() for c in ab})
        cores = split_cores(cores0, cuts)
        key0 = S.key_at(sheet, S.bar_of(sheet, float(tm.beat(float(heard.t[np.flatnonzero(heard.voiced)[0]]) + at_sec)))[0])
        carrier = min([m for m in range(24, 100) if m % 12 == key0["tonic"]], key=lambda m: abs(m - heard.median))
        if make_carrier:
            pcs = build_pieces([(a, b, i, False) for a, b, i in cores0], notes, lambda p: float(carrier), None, 0.0)
            flat = render_pieces(heard, heard.mono, pcs, 10.0, max(1, min(6, os.cpu_count() or 1)))
            ref, cur = heard.active_rms(heard.mono), heard.active_rms(flat)
            flat = flat * np.float32(ref / cur) if cur > 1e-9 else flat
            sp = carrier_spread(flat, sr, heard, notes)
            if sp is not None:
                run.say(f"Carrier: the take held on {_name(carrier)}; measured pitch spread {sp['spread_cents']:.0f} cents "
                        f"(5th to 95th percentile of {sp['frames']} pitched frames in the middle of the notes; {sp['std_cents']:.0f} cents standard deviation)")
                if sp["spread_cents"] > CARRIER_FLAT_CENTS:
                    run.warn(f"the carrier is not flat: its pitch spread measured {sp['spread_cents']:.0f} cents (more than {CARRIER_FLAT_CENTS:.0f}), so "
                             f"the choir voices will not sit steadily on their tones. The usual cause is a note change that was read as one note "
                             f"(a chromatic step under a very wide vibrato, or an unclear take): listen to the carrier before using the voices")
            if values["keep_stages"]:
                run.write_wav(f"{stem}-carrier.wav", audio.peak_guard(np.stack([flat, flat], axis=1), -1.0, sr), sr,
                              seconds=round(seconds, 3), holds=f"the take held flat on {_name(carrier)}")
    else:
        cores = [(a, b, i, False) for a, b, i in cores0]
    prev_voices = ranges = None
    if run.lock:
        prev_voices, prev_take = _previous_voices(run, n_voices, sr, heard.n)
        ranges = _lock_ranges(tm, run.lock, sr, at_sec, heard.n, len(sheet["bars"]))
        run.say(f"Bars kept from take {prev_take} of the earlier run: {', '.join(str(b) for b in run.lock)}")
    checks = []
    for take in takes:
        tr = traits(values, mode, n_voices, run.seed, take, cap if values["timing_ms"] > 0 else 0.0, len(heard.phrases))

        def render(k):
            det = tr["detune"][k] / 100.0
            f = tr["formant"][k] if rb else 0.0
            if mode == "wall":
                return wall_voice(heard, det, f, rb), None
            if mode == "choir":
                def T_of(p):
                    j = chord_of_sample(plan, (p["s0"] + p["s1"]) // 2)
                    return False if j < 0 else plan["voicings"][j][k] + det
                pcs = build_pieces(cores, notes, T_of, None, f)
            elif values["hard"]:
                pcs = build_pieces(cores, notes, lambda p: hp["notes"][p["note"]]["voices"][k]["target"] + det, None, f)
            else:
                pcs = build_pieces(cores, notes, lambda p: None, lambda p: hp["notes"][p["note"]]["voices"][k]["semis"] + det, f)
            v = render_pieces(heard, formant_pass(heard, f, rb), pcs, values["glide_ms"], inner)
            return v, rest_samples(pcs, heard.n)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            raw = list(ex.map(render, range(n_voices)))
        voices, levels = [], []
        for k in range(n_voices):
            st, lv = finish_voice(heard, raw[k][0], tr["level"][k], tr["pan"][k], tr["timing"][k], raw[k][1])
            raw[k] = None                                       # the mono render is not needed again: one voice in memory at a time, not two
            if prev_voices is not None:
                st = put_back_bars(st, prev_voices[k + 1], ranges, sr)
            voices.append(st)
            levels.append(lv)
        total = voices[0].copy()                                        # the sum voice by voice, in the same order and precision as np.sum
        for v in voices[1:]:                                            # over a stacked copy, without the stacked copy (4 voices of a long take)
            total += v
        tp_sum = audio.true_peak_db(total, sr)                          # the sum is measured in full, once
        with ThreadPoolExecutor(max_workers=workers) as ex:             # each voice only where it is loud (near_true_peak_db)
            tp = max([tp_sum] + list(ex.map(lambda v: near_true_peak_db(v, sr), voices)))
        safety = 0.0
        for _ in range(3):                                   # one gain for every voice and the sum: only ever turns down
            if tp <= -1.0:
                break
            g = -1.0 - tp - 0.02
            safety += g
            voices = [v * np.float32(_ud(g)) for v in voices]
            total = total * np.float32(_ud(g))
            tp_sum = audio.true_peak_db(total, sr)           # a gain moves every true peak by the same amount, so the sum says it all
            tp = tp_sum
        total = total.astype(np.float32)
        res_levels = [lv + safety for lv in levels]
        for k in range(n_voices):
            run.write_wav(f"{stem}-take{take}-voice{k + 1:02d}.wav", voices[k], sr, take=take, voice=k + 1,
                          level_db=round(float(res_levels[k]), 2), pan=round(float(tr["pan"][k]), 2))
        run.write_wav(f"{stem}-take{take}-stack.wav", total, sr, take=take, holds=stack_note, true_peak_db=round(float(tp_sum), 2))
        if mode == "choir":
            run.write_mid(f"{stem}-take{take}-notes.mid", choir_parts(plan, heard, tm, at_sec, n_voices, cores), tm, take=take)
        elif mode == "harmony":
            run.write_mid(f"{stem}-take{take}-notes.mid", harmony_parts(hp, heard, tm, at_sec, n_voices, intervals), tm, take=take)
        found = [None] * n_voices
        if mode == "choir" and take == takes[0]:
            with ThreadPoolExecutor(max_workers=min(workers, 2)) as ex:       # a pitch track of a long take is the biggest thing here: two at a time
                found = list(ex.map(lambda v: on_chord_tones(v[:, 0] + v[:, 1], sr, heard, plan), voices))
        meas = []
        for k in range(n_voices):
            row = {"voice": k + 1, "level_db": round(float(res_levels[k]), 2), "asked_level_db": round(-float(tr["level"][k]) + safety, 2),
                   "pan": round(float(tr["pan"][k]), 3), "detune_cents": round(float(tr["detune"][k]), 2),
                   "formant_semitones": round(float(tr["formant"][k]) if rb else 0.0, 2), "timing_ms": [round(float(v), 2) for v in tr["timing"][k]]}
            if found[k] is not None:
                row["on_chord_tone"] = round(found[k][0], 3)
                checks.append((k + 1, found[k]))
            meas.append(row)
        if take == takes[0]:
            low_share = [(k, sh) for k, (sh, _) in checks if sh < MIN_ON_TONE]
            if low_share:
                run.warn("take 1: " + ", ".join(f"choir voice {k} has only {100 * sh:.0f}% of its frames" for k, sh in low_share)
                         + f" on a tone of the chord that is playing (under {100 * MIN_ON_TONE:.0f}%): some notes were probably read at the wrong pitch, "
                           f"so listen to those voices with care")
            if checks:
                run.say("Checked by measuring take 1: " + ", ".join(f"voice {k} {100 * s:.0f}%" for k, (s, _) in checks)
                        + " of its pitched frames sit within 35 cents of a tone of the chord at that moment (frames next to a chord change left out)")
            for k in range(n_voices):
                run.say(f"    take 1 voice {k + 1}: level {meas[k]['level_db']:+.1f} dB against the take (measured), pan {meas[k]['pan']:+.2f}, "
                        f"detune {meas[k]['detune_cents'] + 0.0:+.1f} cents, vowel colour {meas[k]['formant_semitones'] + 0.0:+.2f} st")
            if safety < -0.01:
                run.warn(f"take 1: the sum would have passed -1 dBTP, so every voice and the sum were turned down together by {-safety:.2f} dB "
                         f"(the steps between the voices are unchanged)")
        plan_doc = {"command": "hypnomix stack", "mode": mode, "take": take, "seed": run.seed, "voices_count": n_voices,
                    "engine": "Rubber Band R3, formants kept" if rb else "built-in phase vocoder (Rubber Band not available)",
                    "safety_gain_db": round(float(safety), 4), "take_seconds": round(seconds, 3), "sample_rate": sr, "at_sec": at_sec,
                    "timing_limit_ms": round(float(min(values["timing_ms"], cap)), 3),
                    "timing_limit_source": "measured from the lead sheet" if measured else "stated default",
                    "intervals": intervals, "voices": meas, "phrases": [[round(a / sr, 3), round(b / sr, 3)] for a, b in heard.phrases]}
        if mode == "choir":
            plan_doc["chords"] = [{"chord": plan["spans"][j][2]["label"], "beat": plan["spans"][j][0], "voices": [int(p) for p in plan["voicings"][j]],
                                   "tones": plan["flags"][j]["tones"]} for j in plan["used"]]
        elif mode == "harmony":
            plan_doc["notes"] = [{"bar": r["bar"], "key": r["key"], "lead": round(r["pitch"], 2), "voices": r["voices"]} for r in hp["notes"]]
        run.write_json(f"{stem}-take{take}-plan.json", plan_doc, take=take)
    return run.finish(extra={"stack": {"mode": mode, "voices": n_voices, "engine": "rubberband" if rb else "phase vocoder", "checks": [
        {"voice": k, "on_chord_tone": round(s, 3)} for k, (s, _) in checks]}})


if __name__ == "__main__":
    main()
