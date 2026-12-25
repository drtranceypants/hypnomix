"""hypnomix chords: read the real chords of a song, bar by bar, each with how sure the reader is.

    hypnomix chords MIX.wav                                   print the chords it hears (writes nothing)
    hypnomix chords MIX.wav --out DIR                         the same, and a NEW lead sheet DIR/chords-1/sheet.json
    hypnomix chords MIX.wav --sheet sheet.json --out DIR      fill an existing lead sheet (bars without chords) into a NEW copy
    hypnomix chords drums.wav bass.wav pad.wav vocal.wav      stems: drums and vocals are left out of the reading, the beat is found in all of them
    hypnomix chords SONG.als                                  a Live set: reads the chords from its MIDI clips, exactly
    hypnomix chords SONG.als MIX.wav                          the set's tempo map and MIDI, the audio where there is no MIDI
    hypnomix chords PART.mid                                  a MIDI file of the chords (or of the whole song)
    hypnomix chords MIX.wav --typed "| Am | F | C | G |"      a chord chart you typed overrides the reading; disagreements are listed
    hypnomix chords --typed "Am F C G" --bpm 100 --key "A minor" --out DIR     a lead sheet from the typed chords alone
    hypnomix chords sheet.json --set "5: Am" --set "6.3: F/C" --out DIR        correct a lead sheet: the fix goes into a NEW sheet

WHAT IT READS. A recording (WAV, AIFF, FLAC, MP3...: a mix, or the stems of a song), a Live set (.als) for its MIDI clips and its
tempo map, a MIDI file, a REAPER project (its tempo map, a ramp too) or a HypnoMix Studio session (its steady tempo only): give the recording too, a lead sheet to fill or
correct, and a chord chart typed by you. The bar lines come from the lead sheet when you give one, else from the set or the file,
else from a beat-tracked recording (a few seconds). With stems the beat is followed in the file named like a mix if there is one,
else in the sum of all the files, so a bass stem with no hits cannot stop it. Give --bpm when the beat is wrongly followed.

THE BAR LINES MATTER MOST. A chord read in the wrong bar is wrong, however clearly it sounds. A beat tracker can take the beat at
half or double speed, or put bar 1 on the wrong beat, and a tracker's bars alone put only 58 percent of the chords in the right bar
on the clean test songs (442 of 768 bars: 12 progressions at 72, 100, 128 and 150 BPM). So the bar lines are checked against the chords: the tracker's
four first-bar-line choices are decoded, and if its tempo wandered (a steady song does not wander) or its bars cut chords in half,
steady tempos fitted to what it found are tried too; the one that puts the chord changes on bar lines wins, and the tracker's own
choice wins a near tie. When it changes the tracker's bars, or cannot tell, it says CHECK THE BAR LINES FIRST at the top, lowers
every "sure", and makes the first question about the bar lines. A song whose tempo really moves a great deal (a ramp of more than
about 1.3 times) is the hard case: give a lead sheet (--sheet) or the tempo (--bpm). A tracker that holds one steady wrong octave
(a steady 50 BPM for a 100 BPM song) is caught only at very slow or fast tempos; --bpm settles it.
A recording with NO DRUMS gives a tracker little to hold on to (few of its beats sit on a real hit): then the bar lines are found
from where the chords change and new sound starts (a note of any stem), at the tempo given with --bpm (kept exactly, never replaced by a
fitted one), else the best of 60 to 180 beats a minute (the tracker's tempo is not used; of a bar and its half or quarter the shortest
that does about as well). Bar 1 is the last bar line at or before the
start of the music, so a pad-only intro does not move it; a tracker that starts late is carried back the same way. With a tempo given and
a bar rhythm that shows in the chords, the bar lines count as checked (a given tempo off by under half a percent cannot be told this way:
play the click); with no tempo (then the tempo is a guess and --bpm is needed), a tempo given that does not sit on the hits, or when few
of the bar lines land on a change (a tempo that moves), the report says CHECK THE BAR LINES FIRST and asks. BPM counts quarter notes in
every meter.

HOW IT READS A RECORDING. The recording is cleaned of drum hits (harmonic part only), its tuning is estimated and followed (a band
that sits 30 cents flat still reads right), and its pitches are folded into twelve pitch classes for each half bar, apart from a
low band that carries the bass. Each half bar is compared with templates for major, minor, 7, maj7, m7, sus2, sus4, dim and aug
chords on every root, plus a "no chord" state for silence and noise; the bass note adds weight to the chord rooted on it and shows
a slash chord (F/C) when it clearly sits on another chord tone. Then a smoothing step (Viterbi) keeps the chord from flickering:
changing the chord costs less on a bar line than in the middle of a bar. Chords in the key of the section are very slightly
preferred; a chord outside the key is never forbidden. There is no model and nothing is downloaded: it is arithmetic on the
recording. The same recording always gives the same chords.

HOW SURE IT IS. Each chord carries a confidence: how clearly it beat the runner-up (0 is a tie, 1 is no contest), the two best
alternatives, and the bass note it heard. The chords it is least sure of come first, as questions. A lead sheet with doubtful
chords that you have not approved is refused by the other Workshop tools until you look: that is the point of the page.

ACCURACY, SAID PLAINLY. Reading major and minor chords from a full mix tops out near 80 percent in the published work, and
human listeners disagree with each other on the rest. Sevenths, suspended chords, slash chords and dense or distorted mixes are
less certain. On the clean synthetic songs this reader is tested on, with the true bar lines supplied (--bpm, or a lead sheet),
it gets the first chord of 90 percent of the bars right (690 of 768, over 12 progressions at 4 tempos), or 96 percent (674 of 704)
leaving out the one progression of sevenths that the test song cannot play (its pad plays triads only); nearly all the other misses
are a first chord read as a major seventh over a pad that is alone. With a melody line that does not always fit the chord played
over them it falls to 81 to 88 percent of the half bars. With the bar lines beat-tracked by itself (no hint) the same songs gave
58 percent before the bar-line check above and give 90 percent after it, the same as with the true bar lines.
It has NOT been measured on real recordings, and nothing here was judged by ear.
Treat the table as a first draft to correct, not as the truth. Stems of the harmony (no drums, no vocals) read best; a vocal that
holds a note under a chord change blurs it. The key is read from the chords: C major and A minor hold the same notes, so the chord
the passage begins on decides, and when that is close the key is listed as a question with its relative.

CORRECTING. --set "5: Am" makes bar 5 an Am. --set "6.3: F/C" makes the chord from beat 3 of bar 6 an F over C (the earlier part
of the bar stays). --set "5: Am F" shares bar 5 between two chords. --set "5-8: Am" is four bars of Am. "N.C." is no chord. A
corrected chord is 100 percent sure and is marked as yours. --approve also marks the new sheet as approved (you looked at every
chord). --lock 5-8 keeps the chords already in the sheet for those bars when reading again; --replace reads every bar of a sheet
again (without it only the bars that have no chord are filled, and the ones that have are compared with the recording and any
disagreement is listed).

WHAT IT WRITES (only with --out DIR, always NEW files in DIR/chords-<n>/): sheet.json (the lead sheet with the chords; for a
recording that had none, only the bars, key and chords: sections, feel, hits and vocal come from hypnomix leadsheet), chords.txt
(the table), chords.json (every chord with its alternatives), and a .prov.json beside each file. It never changes your recording,
your set or your sheet. The new sheet is NOT approved until you say so (--approve, or open it and approve it).

NEVER: it never writes in place, never overwrites a file, never starts Live, never uses a network, a model or a paid service.

Options (--seed, --takes and --float are refused here: reading is not random, it makes one result and it writes no audio).
"""
import json
import math
import re
import tempfile
from pathlib import Path

import numpy as np

from hypnomix.create import CreateError, out, params as P, sheet as S

PARAMS = {
    "resolution": P.Param("half", kind="choice", choices=("half", "beat", "bar"),
                          help="how often the chord may change: per half bar, per beat or per bar"),
    "vocab": P.Param("all", kind="choice", choices=("all", "triads", "basic"),
                     help="which chords it may name: all (major, minor, 7, maj7, m7, sus2, sus4, dim, aug), triads (no sevenths) "
                          "or basic (major and minor only)"),
    "stay": P.Param(0.8, 0.5, 0.99, 0.01, "float",
                    help="how likely a chord is to carry on across a bar line (higher = steadier, fewer changes)"),
    "mid_bar": P.Param(0.35, 0.02, 1.0, 0.01, "float",
                       help="how likely a change in the middle of a bar is, next to one on a bar line (lower = steadier inside a bar)"),
    "bass_weight": P.Param(0.35, 0.0, 1.0, 0.05, "float", help="how much the bass note counts toward the chord rooted on it"),
    "key_prior": P.Param(0.05, 0.0, 0.2, 0.01, "float",
                         help="a small preference for chords that belong to the key (never a rule: borrowed chords survive)"),
    "seventh_penalty": P.Param(0.05, 0.0, 0.2, 0.01, "float",
                               help="a small cost on chords with a seventh, so a plain triad wins when the seventh is not clearly there"),
    "tuning": P.Param(True, kind="bool", help="estimate how far the recording sits from A=440 and follow it"),
    "key": P.Param("", kind="str", help="the key, like 'A minor' (default: from the lead sheet, else estimated from the chords)"),
    "bpm": P.Param(0.0, 0.0, 400.0, 1.0, "float",
                   help="the tempo of a recording whose beat is followed wrongly or that has no drums (0 = find it); also the tempo of a chart typed with no recording",
                   unit="BPM"),
    "beats": P.Param(4, 1, 16, 1, "int", help="beats in a bar when the bar lines have to be found or made (the lead sheet's meter wins)"),
    "sure": P.Param(0.6, 0.05, 0.95, 0.05, "float",
                    help="a chord under this confidence is listed as a question (the other Workshop tools use 0.6)"),
}
PRESETS = {
    "steady": {"resolution": "bar", "stay": 0.85, "_desc": "one chord per bar: the steadiest reading for slow songs"},
    "busy": {"resolution": "beat", "stay": 0.7, "mid_bar": 0.6, "_desc": "the chord may change on every beat"},
    "plain": {"vocab": "basic", "_desc": "major and minor chords only: fewer wrong colours, no sevenths"},
}

AUDIO_SR = 22050
HOP = 512
BPO = 36                        # CQT bins per octave: three per semitone
NOCT = 6                        # C1 to C7
FMIN_HZ = 32.70319566257483     # C1
BASS_BINS = 90                  # the bass band: C1 up to F#3 (about 185 Hz)
OCT_FLOOR = 0.25                # an octave counts only as far as its own loudest note, but not below this share of the loudest octave's
OCT_WEIGHT = (0.0, 0.3, 0.8, 1.0, 1.0, 0.7)       # how much each octave counts toward the chords (the bass has its own band)
BETA_AUDIO = 8.0                # sharpness of the match of a recording
BETA_MIDI = 14.0                # a MIDI note is exact: its match is sharper
TRIM_SEC = 0.15                 # seconds cut from each end of a span: the low notes of the chord next door smear into it
TRIM_MIN, TRIM_MAX = 0.1, 0.3   # but never less than this, nor more than this, share of the span
BASS_FLAT, BASS_SPAN = 0.2, 0.2   # one note holding 20 percent of the bass band's energy is not a bass note; 40 percent is
CONF_SHARP = 3.0                # the confidence is read at this many times the sharpness the path is chosen with
PARTIAL_5TH, PARTIAL_3RD = 0.1, 0.1   # share of a pitch class taken back from the one a fifth / a major third above it (see _less_overtones)
BASS_TONE, BASS_SEVENTH = 0.8, 0.45   # how much a bass note on a chord's third or fifth (or seventh) counts, next to one on its root (1)
COMPRESS = 0.5                  # magnitudes are compressed so one loud partial does not decide the chord
SILENT = 0.03                   # a span quieter than this share of the song's loud spans is "no chord"
STEMS_OUT = ("drum", "kick", "snare", "hat", "perc", "cymbal", "tom", "vocal", "vox", "voice", "sing", "lyric", "choir", "click")
QUAL_SETS = {"all": ("maj", "min", "7", "maj7", "min7", "sus2", "sus4", "dim", "aug"),
             "triads": ("maj", "min", "sus2", "sus4", "dim", "aug"), "basic": ("maj", "min")}
_TONE_W = {"maj": {0: 1.0, 4: 0.9, 7: 0.8}, "min": {0: 1.0, 3: 0.9, 7: 0.8}, "7": {0: 1.0, 4: 0.9, 7: 0.8, 10: 0.6},
           "maj7": {0: 1.0, 4: 0.9, 7: 0.8, 11: 0.6}, "min7": {0: 1.0, 3: 0.9, 7: 0.8, 10: 0.6},
           "sus2": {0: 1.0, 2: 0.9, 7: 0.8}, "sus4": {0: 1.0, 5: 0.9, 7: 0.8}, "dim": {0: 1.0, 3: 0.9, 6: 0.8},
           "aug": {0: 1.0, 4: 0.9, 8: 0.8}}
_FOURNOTE = ("7", "maj7", "min7")
_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


# ================================================================ templates and units
class Vocab:
    """The states of the reader: every (root, quality) of the chosen vocabulary, then "no chord"."""

    def __init__(self, name):
        self.name = name
        self.quals = QUAL_SETS[name]
        self.states = [(r, q) for r in range(12) for q in self.quals]
        self.n = len(self.states) + 1                       # + no chord
        self.NC = self.n - 1
        m = np.zeros((self.n - 1, 12))
        bonus = np.zeros((self.n - 1, 12))
        four = np.zeros(self.n - 1)
        for i, (r, q) in enumerate(self.states):
            for iv, w in _TONE_W[q].items():
                m[i, (r + iv) % 12] = w
                if iv:
                    bonus[i, (r + iv) % 12] = BASS_SEVENTH if iv in (10, 11) else BASS_TONE
            bonus[i, r] = 1.0
            four[i] = 1.0 if q in _FOURNOTE else 0.0
        self.tmpl = m / np.linalg.norm(m, axis=1, keepdims=True)
        self.bonus = bonus
        self.four = four
        self.pcs = [frozenset((r + iv) % 12 for iv in _TONE_W[q]) for r, q in self.states]

    def label(self, i, flats=False, bass=None):
        if i == self.NC:
            return S.NO_CHORD
        r, q = self.states[i]
        return S.chord_label(r, q, bass, flats)


class Units:
    """The spans the chord may change at: per bar, half bar or beat. Parallel lists; kind[i] says what the START of unit i is:
    "bar" (a bar line), "half" (the middle of a bar) or "beat"."""

    def __init__(self, sheet, resolution):
        self.bar, self.tw0, self.twlen, self.b0, self.b1, self.kind = [], [], [], [], [], []
        for b in sheet["bars"]:
            L = float(b["beats"])
            if resolution == "bar" or L < 2.0:
                cuts = [(0.0, L)]
            elif resolution == "half":
                cuts = [(0.0, L / 2.0), (L / 2.0, L)]
            else:
                k = int(math.ceil(L - 1e-9))
                cuts = [(float(j), min(float(j + 1), L)) for j in range(k)]
            for off, end in cuts:
                a, z = int(round(off * S.TW)), int(round(end * S.TW))
                if z <= a:
                    continue
                self.bar.append(b["n"])
                self.tw0.append(a)
                self.twlen.append(z - a)
                self.b0.append(b["beat0"] + a / float(S.TW))
                self.b1.append(b["beat0"] + z / float(S.TW))
                self.kind.append("bar" if a == 0 else "half" if abs(a - L * S.TW / 2.0) < 1 else "beat")
        self.n = len(self.bar)

    def change_cost(self, stay, mid_bar):
        """Nats it costs to change the chord at the start of each unit (the first unit: 0)."""
        pc = {"bar": 1.0 - stay, "half": (1.0 - stay) * mid_bar, "beat": (1.0 - stay) * mid_bar * 0.35}
        cost = np.zeros(self.n)
        for i in range(1, self.n):
            c = min(max(pc[self.kind[i]], 1e-4), 0.5)
            cost[i] = math.log((1.0 - c) / c)
        return cost


# ================================================================ evidence: audio
def _fold_matrices():
    """(72 x bins): the CQT folded into twelve pitch classes for each of the six octaves; (12 x bins): the bass band folded."""
    nb = NOCT * BPO
    octs = np.zeros((NOCT * 12, nb))
    bass = np.zeros((12, nb))
    for i in range(nb):
        s = (i + 1) // 3
        w = 1.0 if i - 3 * s == 0 else 0.5
        octs[min(s // 12, NOCT - 1) * 12 + s % 12, i] += w
        if i < BASS_BINS:
            bass[s % 12, i] += w
    return octs, bass


def _fold_octaves(o):
    """(6, 12) octave chromas of one span -> 12 pitch classes: each octave is brought to its own scale first (so a loud bass octave
    cannot swamp the notes above it), then the octaves are added with OCT_WEIGHT."""
    top = float(o.max())
    if top <= 0:
        return np.zeros(12)
    norm = o / np.maximum(o.max(axis=1, keepdims=True), OCT_FLOOR * top)
    return (np.asarray(OCT_WEIGHT)[:, None] * norm).sum(axis=0)


def _less_overtones(c):
    """A played note also sounds partials: the third lands a fifth above it, the fifth a major third above it. Take back a share of
    each pitch class from the ones those partials land on, so the major third of a chord does not make a major seventh of it."""
    if not (PARTIAL_5TH or PARTIAL_3RD):
        return c
    out_ = c - PARTIAL_5TH * np.roll(c, 7) - PARTIAL_3RD * np.roll(c, 4)
    return np.maximum(out_, 0.0)


def stem_is_harmony(name):
    n = Path(name).stem.lower()
    return not any(w in n for w in STEMS_OUT)


def load_mono(paths, note):
    """One mono signal at AUDIO_SR from a mix or from the harmony stems. Drum and vocal stems are left out when others exist."""
    import librosa
    from hypnomix.create import audio
    paths = [Path(p) for p in paths]
    keep = [p for p in paths if stem_is_harmony(p.name)]
    if len(paths) > 1 and keep and len(keep) < len(paths):
        note("left out of the reading (drums and vocals): " + ", ".join(p.name for p in paths if p not in keep))
    if not keep:
        keep = paths
    mix = None
    for p in keep:
        y, sr = audio.load(p, mono=True)
        y = y[:, 0].astype(np.float32)
        if sr != AUDIO_SR:
            y = librosa.resample(y, orig_sr=sr, target_sr=AUDIO_SR)
        if mix is None:
            mix = y.astype(np.float64)
        else:
            n = max(len(mix), len(y))
            a = np.zeros(n)
            a[:len(mix)] += mix
            a[:len(y)] += y
            mix = a
    if mix is None or not len(mix):
        raise CreateError("there is no audio to read")
    return mix.astype(np.float32)


def estimate_tuning_cents(y):
    """How far the recording sits from A=440, in cents (-50..+50), from the pitch peaks of its spectrum."""
    import librosa
    import warnings
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            t = float(librosa.estimate_tuning(y=y, sr=AUDIO_SR, resolution=0.01, bins_per_octave=12))
    except Exception:
        return 0.0
    return 100.0 * t if t == t else 0.0


def audio_frontend(y, use_tuning=True):
    """The part of reading a recording that does not depend on where the bar lines are: the tuning, the harmonic part of the
    spectrum folded into pitch classes for every frame. Computed once, then pooled over any grid with pool_evidence."""
    import librosa
    import warnings
    cents = estimate_tuning_cents(y) if use_tuning else 0.0
    with warnings.catch_warnings():                              # a very short or empty recording makes librosa talk; the answer is the same
        warnings.simplefilter("ignore")
        C = np.abs(librosa.cqt(y, sr=AUDIO_SR, hop_length=HOP, fmin=FMIN_HZ, n_bins=NOCT * BPO, bins_per_octave=BPO,
                               tuning=cents / 100.0 * (BPO / 12.0)))
        from hypnomix.ears.key import hpss                      # librosa's split; the same every run on a 2- or 3-frame clip
        H, _ = hpss(C, margin=3.0)                                # the part that holds still: chords, not drum hits
    Hc = H ** COMPRESS
    fm, fb = _fold_matrices()
    return {"ch": fm @ Hc, "bs": fb @ Hc, "en": H.sum(axis=0), "tuning_cents": float(cents), "dur": len(y) / float(AUDIO_SR)}


def pool_evidence(fe, tm, units):
    """Per unit: chroma (12), bass chroma (12), loudness, from a front end and the bar lines of a time map."""
    ch, bs, en = fe["ch"], fe["bs"], fe["en"]
    n_fr = ch.shape[1]
    T = units.n
    chroma, bass, energy = np.zeros((T, 12)), np.zeros((T, 12)), np.zeros(T)
    s0 = tm.sec(np.asarray(units.b0))
    s1 = tm.sec(np.asarray(units.b1))
    dur = fe["dur"]
    for i in range(T):
        if s0[i] >= dur - 0.05 or s1[i] <= 0:
            continue
        k0, k1 = s0[i] * AUDIO_SR / HOP, s1[i] * AUDIO_SR / HOP
        span = k1 - k0
        trim = min(max(TRIM_SEC * AUDIO_SR / HOP, TRIM_MIN * span), TRIM_MAX * span) if span >= 8 else 0.0
        a, z = int(math.ceil(max(k0 + trim, 0))), int(math.floor(min(k1 - trim, n_fr)))
        if z <= a:
            z = min(n_fr, a + 1)
            if z <= a:
                continue
        chroma[i] = _less_overtones(_fold_octaves(np.median(ch[:, a:z], axis=1).reshape(NOCT, 12)))
        bass[i] = np.median(bs[:, a:z], axis=1)
        energy[i] = float(np.median(en[a:z]))
    return {"chroma": chroma, "bass": bass, "energy": energy, "tuning_cents": fe["tuning_cents"]}


def audio_evidence(y, tm, units, use_tuning=True, fe=None):
    """Per unit: chroma (12), bass chroma (12), loudness. Returns a dict with the tuning used."""
    return pool_evidence(fe if fe is not None else audio_frontend(y, use_tuning), tm, units)


# ================================================================ evidence: MIDI
def midi_evidence(notes, units):
    """Per unit from notes [(start_beat, end_beat, pitch, weight)]: a pitch-class histogram weighted by length and velocity, and the
    lowest sounding note as the bass. The histogram is compressed like the audio's, so a note that sounds in every voice does not
    drown the rest of the chord. `have` is True where any note sounds."""
    T = units.n
    chroma, bass, have = np.zeros((T, 12)), np.zeros((T, 12)), np.zeros(T, bool)
    if not notes:
        return {"chroma": chroma, "bass": bass, "have": have}
    arr = np.asarray(notes, float)
    arr = arr[np.argsort(arr[:, 0], kind="stable")]
    starts = arr[:, 0]
    ends_max = np.maximum.accumulate(arr[:, 1])
    for i in range(T):
        b0, b1 = units.b0[i], units.b1[i]
        hi = np.searchsorted(starts, b1, "left")
        lo = np.searchsorted(ends_max, b0, "right")
        if hi <= lo:
            continue
        sub = arr[lo:hi]
        ov = np.minimum(sub[:, 1], b1) - np.maximum(sub[:, 0], b0)
        m = ov > 1e-6
        if not m.any():
            continue
        sub, ov = sub[m], ov[m]
        have[i] = True
        pcs = (np.round(sub[:, 2]).astype(int)) % 12
        w = ov * sub[:, 3]
        np.add.at(chroma[i], pcs, w)
        solid = ov >= 0.25 * (b1 - b0)
        pool = np.where(solid)[0] if solid.any() else np.arange(len(sub))
        j = pool[int(np.argmin(sub[pool, 2]))]
        bass[i, pcs[j]] = 1.0
    return {"chroma": chroma ** COMPRESS, "bass": bass, "have": have}


# ================================================================ scoring and decoding
def key_pcs(key):
    """The pitch classes a chord may use and still be 'in the key': the scale, plus the raised seventh of a minor key."""
    pcs = set(S.scale_pcs(key))
    if key["mode"] == "minor":
        pcs.add((key["tonic"] + 11) % 12)
    return pcs


def score_units(voc, ev, bar_keys, units, p, have_midi=None):
    """The match of every unit with every state: (units, states) scores (about 0 to 1.3), and the sharpness of each unit's match."""
    T = units.n
    chroma, bass = ev["chroma"], ev["bass"]
    cn = chroma / np.maximum(np.linalg.norm(chroma, axis=1, keepdims=True), 1e-12)
    sc = np.zeros((T, voc.n))
    sc[:, :-1] = cn @ voc.tmpl.T
    bmax = np.max(bass, axis=1, keepdims=True)
    bn = np.where(bmax > 0, bass / np.maximum(bmax, 1e-12), 0.0) * bass_dominance(bass)[:, None]      # a bass band with no clear note counts for nothing
    sc[:, :-1] += p["bass_weight"] * (bn @ voc.bonus.T)
    sc[:, :-1] -= p["seventh_penalty"] * voc.four[None, :]
    if bar_keys is not None and p["key_prior"] > 0:
        cache = {}
        for i in range(T):
            k = bar_keys[units.bar[i] - 1]
            kk = (k["tonic"], k["mode"])
            if kk not in cache:
                allow = key_pcs(k)
                cache[kk] = np.array([1.0 if pcs <= allow else 0.0 for pcs in voc.pcs])
            sc[i, :-1] += p["key_prior"] * cache[kk]
    energy = ev.get("energy")
    cm = chroma + 1e-12
    flat = np.exp(np.mean(np.log(cm), axis=1)) / np.mean(cm, axis=1)
    sc[:, -1] = 0.7 * np.clip((flat - 0.75) / 0.25, 0.0, 1.0)            # a chroma with no shape: no chord
    if energy is not None:
        loud = energy[energy > 0]
        e_ref = float(np.percentile(loud, 90)) if len(loud) else 0.0
        quiet = energy < SILENT * e_ref if e_ref > 0 else energy <= 0
        sc[quiet, -1] = 3.0
    beta = np.full(T, BETA_AUDIO)
    if have_midi is not None:
        beta = np.where(have_midi, BETA_MIDI, beta)
    return sc, beta


def decode(score, beta, cost):
    """Viterbi path and the posterior of every state at every unit. Changing the chord costs cost[t] nats at unit t, whatever
    chord it changes to; staying is free. Returns (path, posterior (units, states))."""
    T, K = score.shape
    lg = score * beta[:, None]
    lg = lg - lg.max(axis=1, keepdims=True)
    em = np.exp(lg)
    em /= em.sum(axis=1, keepdims=True)
    le = np.log(em + 1e-300)
    delta = le[0].copy()
    back = np.zeros((T, K), dtype=np.int32)
    ar = np.arange(K)
    for t in range(1, T):
        bi = int(np.argmax(delta))
        move = delta[bi] - cost[t]
        take = move > delta
        back[t] = np.where(take, bi, ar)
        delta = np.where(take, move, delta) + le[t]
    path = np.zeros(T, dtype=np.int32)
    path[-1] = int(np.argmax(delta))
    for t in range(T - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    # the posterior: the same model at a sharper temperature (scores and change costs both scaled), so the confidence tells a clear
    # chord from a near tie instead of spreading its weight over every chord that shares two notes with the right one
    lg = score * (beta * CONF_SHARP)[:, None]
    lg = lg - lg.max(axis=1, keepdims=True)
    em = np.exp(lg)
    em /= em.sum(axis=1, keepdims=True)
    q = np.exp(-cost * CONF_SHARP)
    alpha = np.zeros((T, K))
    a = em[0] / em[0].sum()
    alpha[0] = a
    for t in range(1, T):
        a = em[t] * ((1.0 - q[t]) * a + q[t])
        a /= a.sum()
        alpha[t] = a
    bk = np.ones(K) / K
    post = np.zeros((T, K))
    post[-1] = alpha[-1]
    for t in range(T - 2, -1, -1):
        v = em[t + 1] * bk
        bk = (1.0 - q[t + 1]) * v + q[t + 1] * v.sum()
        bk /= bk.sum()
        g = alpha[t] * bk
        post[t] = g / g.sum()
    return path, post


def margin_conf(post_row, chosen):
    """How clearly the chosen state beats the runner-up: 0 (a tie, or behind) to 1 (no contest); and the two best others as
    (state, how nearly it could have won: 1 is a tie)."""
    p1 = float(post_row[chosen])
    other = post_row.copy()
    other[chosen] = -1.0
    order = np.argsort(other)[::-1][:2]
    p2 = float(other[order[0]])
    conf = max(0.0, (p1 - p2) / max(p1 + p2, 1e-12))
    return conf, [(int(j), float(post_row[j] / max(p1, 1e-12))) for j in order if post_row[j] > 1e-4]


# ================================================================ keys
def estimate_keys(voc, path, post, units, n_bars, win=8):
    """A key for every bar from the chords read: the chord tones of a window of bars are matched with the profiles of the 24
    keys, and a smoothing step lets the key change only where the evidence is clear. Returns [{tonic, mode, conf, name}]."""
    from hypnomix.ears import key as K
    hist = np.zeros((n_bars, 12))
    for i in range(units.n):
        s = int(path[i])
        if s == voc.NC:
            continue
        r = voc.states[s][0]
        w = units.twlen[i] / float(S.TW) * max(float(post[i, s]), 0.2)
        for pc in voc.pcs[s]:
            hist[units.bar[i] - 1, pc] += w * (2.0 if pc == r else 1.0)
    em = np.zeros((n_bars, 24))
    for b in range(n_bars):
        lo, hi = max(0, b - win // 2), min(n_bars, b + win // 2 + 1)
        h = hist[lo:hi].sum(axis=0)
        em[b] = K.key_scores(h) if h.sum() > 0 else 0.0
    lg = em * 6.0
    delta = lg[0].copy()
    back = np.zeros((n_bars, 24), dtype=np.int32)
    for t in range(1, n_bars):
        bi = int(np.argmax(delta))
        move = delta[bi] - 4.0
        take = move > delta
        back[t] = np.where(take, bi, np.arange(24))
        delta = np.where(take, move, delta) + lg[t]
    ks = np.zeros(n_bars, dtype=int)
    ks[-1] = int(np.argmax(delta))
    for t in range(n_bars - 1, 0, -1):
        ks[t - 1] = back[t, ks[t]]
    alt = _relative_pairs(voc, path, units, ks, em, n_bars)
    out_keys = []
    for b in range(n_bars):
        k = int(ks[b])
        order = np.argsort(em[b])[::-1]
        rival = float(em[b][order[0] if order[0] != k else order[1]])
        conf = float(np.clip(0.5 + (float(em[b][k]) - rival) / 0.25, 0.0, 1.0))
        tonic, mode = (k, "major") if k < 12 else (k - 12, "minor")
        d = {"tonic": tonic, "mode": mode, "conf": conf, "name": S.key_name(tonic, mode)}
        if b in alt:                                      # a relative major or minor with the same notes: not settled by notes alone
            d["conf"] = min(conf, REL_CONF)
            d["alt"] = alt[b]
        out_keys.append(d)
    return out_keys


REL_CLOSE = 0.25          # a relative major / minor within this correlation of the best key is a rival, not a different key
REL_CONF = 0.55           # and the key is then called a doubt (under the 0.6 that the other Workshop tools ask about)
REL_SURE = 0.4            # unless the chords on the tonic decide it by this share of the bars they have between them


def _relative_pairs(voc, path, units, ks, em, n_bars):
    """The notes of a key and of its relative (C major and A minor) are the same, so a chord list cannot tell them apart by
    notes alone, and the major profile usually scores a little higher. Settle it as a musician does, by the chords on the two tonics:
    the one that begins the passage, the one that ends it, the time spent on each. Rewrites ks in place where the minor wins.
    Returns {bar index: name of the rival key} for the bars where the two stay close."""
    alt = {}
    b = 0
    while b < n_bars:
        e = b
        while e + 1 < n_bars and ks[e + 1] == ks[b]:
            e += 1
        k = int(ks[b])
        major = k < 12
        rel = 12 + (k + 9) % 12 if major else (k - 12 + 3) % 12
        gap = float(np.mean(em[b:e + 1, k] - em[b:e + 1, rel]))
        if gap <= REL_CLOSE:
            tonics = {True: (k if major else rel), False: ((k - 12) if not major else rel - 12)}
            seq = []
            for i in range(units.n):
                if b < units.bar[i] <= e + 1 and int(path[i]) != voc.NC:
                    seq.append((voc.states[int(path[i])], units.twlen[i] / float(S.TW)))
            if seq:
                vote = {True: 0.0, False: 0.0}
                for want_major in (True, False):
                    ok = ("maj", "maj7", "7") if want_major else ("min", "min7")
                    for j, ((r, q), ln) in enumerate(seq):
                        if r == tonics[want_major] and q in ok:
                            vote[want_major] += ln / 4.0
                            if j == 0:
                                vote[want_major] += 1.5
                            if j == len(seq) - 1:
                                vote[want_major] += 1.0
                tot = vote[True] + vote[False]
                new_major = vote[True] >= vote[False] if tot > 0 else major
                if tot > 0 and vote[True] != vote[False] and new_major != major:
                    ks[b:e + 1] = (12 + tonics[False]) if not new_major else tonics[True]
                    k = int(ks[b])
                    major = k < 12
                    rel = 12 + (k + 9) % 12 if major else (k - 12 + 3) % 12
                margin = abs(vote[True] - vote[False]) / tot if tot > 0 else 0.0
                if margin < REL_SURE:
                    name = S.key_name(rel, "major") if rel < 12 else S.key_name(rel - 12, "minor")
                    for x in range(b, e + 1):
                        alt[x] = name
        b = e + 1
    return alt


# ================================================================ the grid: bars from a sheet, a set, a file or a recording
def _tm_points(tm):
    """Tempo points [[beat, bpm]] that rebuild a TimeMap (a ramp stays a ramp, a step stays a step)."""
    kb, v0, v1 = tm.kb, tm.v0, tm.v1
    if len(v0) == 0:
        return [[float(kb[0]), float(tm.tail_bpm)]]
    pts = []
    if abs(tm.head_bpm - v0[0]) > 1e-9:
        pts.append([float(kb[0]), float(tm.head_bpm)])
    pts.append([float(kb[0]), float(v0[0])])
    for i in range(1, len(kb)):
        left = float(v1[i - 1])
        right = float(v0[i]) if i < len(v0) else float(tm.tail_bpm)
        pts.append([float(kb[i]), left])
        if abs(left - right) > 1e-9:
            pts.append([float(kb[i]), right])
    return pts


def _bpb_of(tm, i):
    b = tm.beats_per_bar
    if isinstance(b, (int, float, np.integer, np.floating)):
        return float(b)
    L = [float(x) for x in b]
    return L[i] if i < len(L) else L[-1]


def bars_in_audio(tm, dur, limit=3000):
    """How many bars of a map the audio covers (a last bar counts when at least half of it is there)."""
    n = 0
    while n < limit:
        b0 = tm.bar_beat(n + 1)
        s0, s1 = float(tm.sec(b0)), float(tm.sec(b0 + _bpb_of(tm, n)))
        if s0 >= dur - 0.05 or (s1 > dur and dur - s0 < 0.5 * (s1 - s0)):
            break
        n += 1
    return n


def sheet_from_timemap(name, tm, n_bars, source, key=None):
    """A lead sheet with bars and a tempo map and nothing else: the page the chords are written on."""
    if n_bars < 1:
        raise CreateError("no bars to put chords on: the recording or file is too short, or silent")
    sh = S.blank_sheet(name, source.get("kind", "audio"))
    sh["source"].update(source)
    num, den = tm.meter
    sh["meter"] = [int(num), int(den)]
    start = float(tm.sec(0.0))
    if tm.kind == "bars":
        sh["time"] = {"kind": "bars", "bpm": float(tm.head_bpm), "points": [], "bar_times": tm.bar_times(n_bars), "start_sec": 0.0}
    elif tm.is_constant:
        sh["time"] = {"kind": "constant", "bpm": float(tm.head_bpm), "points": [], "bar_times": [], "start_sec": start}
    else:
        pts = _tm_points(tm)
        sh["time"] = {"kind": "points", "bpm": pts[0][1], "points": pts, "bar_times": [], "start_sec": start}
    k0 = S.parse_key(key) if key else {"tonic": 0, "mode": "major", "conf": 0.0, "name": "C major"}
    sh["sections"].append({"id": "song", "name": "song", "bar0": 1, "bar1": n_bars, "n_bars": n_bars, "energy": 0.5,
                           "chorus_like": False})
    for i in range(n_bars):
        b0 = tm.bar_beat(i + 1)
        L = _bpb_of(tm, i)
        sh["bars"].append(S.make_bar(i + 1, b0, float(tm.sec(b0)), float(tm.sec(b0 + L)), L, "song", 0.5, dict(k0), []))
    sh["approved"] = False
    return sh


# ================================================================ the bar lines of a recording
MIX_WORDS = ("mix", "master", "full", "bounce", "final", "song", "all")
SPREAD_OK = 1.25          # bar-to-bar tempos (10th to 90th percentile) within this ratio count as one steady tempo
BEAT_BPM = (50.0, 210.0)  # the beat tempos a steady fit may use
PHASE_BIAS = 0.01         # the beat tracker's own guess of the first bar line wins a near tie (share of the score)
SLOW_BEAT, FAST_BEAT = 70.0, 160.0   # a beat slower / faster than this (BPM) may have been counted at half / double speed
MID_OK = 0.2              # a grid whose chord changes fall in the middle of a bar this often is not trusted
GRID_MARGIN = 0.08        # a bar-line choice that wins by less than this share of its score is called a guess


def _words(name):
    return set(re.split(r"[^a-z0-9]+", Path(name).stem.lower()))


def beat_source(paths, workdir):
    """(path, how) of the file to follow the beat in: the only file; a file named like a mix; else the sum of every file given
    (a stem with no hits of its own, a bass line say, cannot stop the beat being found in the others)."""
    paths = [Path(p) for p in paths]
    if len(paths) == 1:
        return paths[0], ""
    for q in paths:
        if _words(q.name) & set(MIX_WORDS):
            return q, f"the beat is followed in '{q.name}'"
    import librosa
    import soundfile as sf
    from hypnomix.create import audio
    tot = None
    for q in paths:
        y, sr = audio.load(q, mono=True)
        y = y[:, 0].astype(np.float32)
        if sr != AUDIO_SR:
            y = librosa.resample(y, orig_sr=sr, target_sr=AUDIO_SR)
        if tot is None:
            tot = y.astype(np.float64)
        else:
            n = max(len(tot), len(y))
            a = np.zeros(n)
            a[:len(tot)] += tot
            a[:len(y)] += y
            tot = a
    pk = float(np.max(np.abs(tot))) if tot is not None and len(tot) else 0.0
    if pk <= 0:
        raise CreateError("every file given is silent: there is no beat to follow")
    path = Path(workdir) / "beat-sum.wav"
    sf.write(str(path), (tot * (0.9 / pk)).astype(np.float32), AUDIO_SR, subtype="FLOAT")
    return path, f"the beat is followed in the sum of all {len(paths)} files"


def _no_beat_error(path, bpm):
    import soundfile as sf
    name = Path(path).name if Path(path).name != "beat-sum.wav" else "the files given"
    try:
        info = sf.info(str(path))
        dur = info.frames / float(info.samplerate)
        y, _ = sf.read(str(path), frames=min(info.frames, 44100 * 60), dtype="float32")
        silent = float(np.max(np.abs(y))) < 1e-4 if len(y) else True
    except Exception:
        return CreateError(f"can't follow the beat of '{name}'")
    if silent:
        return CreateError(f"'{name}' is silent: there is nothing to read")
    return CreateError(f"can't follow the beat of '{name}' ({dur:.1f} s long): it is too short, or has no clear beats. "
                       f"Give the tempo with --bpm, or a lead sheet with --sheet that holds the bar lines")


def track_beats(path, bpb, bpm):
    """The beat tracker's reading of a recording (see session/beats.py track_hits), or None when it finds no beat and a tempo was given."""
    import warnings
    from hypnomix.session import beats as B
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return B.track_hits(path, bpb=int(bpb), bpm=bpm)
    except ValueError:
        if bpm:
            return None
        raise _no_beat_error(path, bpm)
    except Exception as e:                                  # a file that is not audio, or cut short (the reader's own error)
        raise CreateError(f"can't read '{Path(path).name}' as audio: {str(e).splitlines()[0] if str(e) else type(e).__name__}")


def _path_logprob(score, beta, cost):
    """The log-probability of the best path through the same model decode() uses (no posterior: just how well the best chord
    sequence explains the recording on this grid)."""
    lg = score * beta[:, None]
    lg = lg - lg.max(axis=1, keepdims=True)
    le = lg - np.log(np.exp(lg).sum(axis=1, keepdims=True))
    delta = le[0].copy()
    for t in range(1, len(le)):
        delta = np.maximum(delta, delta.max() - cost[t]) + le[t]
    return float(delta.max())


def grid_fit(fe, bar_starts, bpb, p, voc):
    """How well one set of bar lines explains the recording. Returns {"J", "n", "mid"} or None: J is the log-probability of the
    best chord path per second of audio covered (higher is better; only comparable between grids of the same tempo), n the number
    of bars, and mid the share of the chord changes that fall in the middle of a bar rather than on a bar line (a grid with its
    bar lines in the right place has changes on bar lines). A bar line in the wrong place cuts a chord in two, which the half-bar
    spans then see as two chords at once; a half-bar shift is told apart by the cost of changing mid-bar."""
    from hypnomix.create.timemap import TimeMap
    try:
        tm = TimeMap.from_bar_times([float(t) for t in bar_starts], int(bpb))
    except CreateError:
        return None
    n = min(bars_in_audio(tm, fe["dur"]), tm.n_bars or 0)
    if n < 2:
        return None
    fake = {"bars": [{"n": i + 1, "beats": float(bpb), "beat0": tm.bar_beat(i + 1)} for i in range(n)]}
    units = Units(fake, "half")
    ev = pool_evidence(fe, tm, units)
    sc, beta = score_units(voc, ev, None, units, p)
    cost = units.change_cost(p["stay"], p["mid_bar"])
    s0, s1 = tm.sec(np.asarray(units.b0)), tm.sec(np.asarray(units.b1))
    cov = float(np.sum(np.clip(np.minimum(s1, fe["dur"]) - np.maximum(s0, 0.0), 0.0, None)))
    if cov <= 0:
        return None
    path, _post = decode(sc, beta, cost)
    ch = [i for i in range(1, units.n) if path[i] != path[i - 1]]
    mid = sum(1 for i in ch if units.kind[i] != "bar") / float(len(ch)) if ch else 0.0
    return {"J": _path_logprob(sc, beta, cost) / cov, "n": n, "mid": mid, "changes": len(ch)}


def _clusters(iv):
    """Typical beat periods in a list of beat intervals: the median, and the same cluster at half and twice the period, each only
    when at least four intervals sit near it. [(period, how many intervals)]"""
    if not len(iv):
        return []
    med = float(np.median(iv))
    out_ = []
    for x in (med, med * 2.0, med / 2.0):
        near = iv[(iv > x * 0.85) & (iv < x * 1.15)]
        if len(near) >= 4 and BEAT_BPM[0] <= 60.0 / float(np.median(near)) <= BEAT_BPM[1]:
            out_.append((float(np.median(near)), len(near)))
    seen, keep = [], []
    for per, n in sorted(out_, key=lambda t: -t[1]):
        if all(abs(per - q) > 0.05 * q for q in seen):
            seen.append(per)
            keep.append((per, n))
    return keep


def _steady_beats(beats, per, t_end):
    """Beat times on one steady period fitted to the stretches of the tracker's beats that already run at about that period."""
    iv = np.diff(beats)
    good = np.abs(iv - per) < 0.1 * per
    idx = sorted(set(np.where(good)[0]) | set(np.where(good)[0] + 1))
    if len(idx) < 3:
        return None
    t = beats[idx]
    k = np.round((t - t[0]) / per)
    for _ in range(2):
        b, a = np.polyfit(k, t, 1)                       # slope (the period), intercept (where beat 0 falls)
        keep = np.abs(t - (a + b * k)) < 0.15 * per
        if keep.sum() < 3:
            return None
        k, t = k[keep], t[keep]
    b, a = np.polyfit(k, t, 1)
    if not 0.9 * per < b < 1.1 * per:
        return None
    lo = int(math.ceil((beats[0] - 0.25 * b - a) / b))
    hi = int(math.floor((max(beats[-1], t_end) - a) / b))
    return a + b * np.arange(lo, hi + 1)


def _irregular(beats, wander):
    iv = np.diff(beats)
    if not len(iv):
        return False
    med = float(np.median(iv))
    off = float(np.mean((iv < 0.8 * med) | (iv > 1.25 * med)))
    return wander > SPREAD_OK or off > 0.04


def _best_phase(fe, beats, bpb, p, voc, favour=None):
    """The best of the bpb first-bar-line choices of a run of beats: (fit dict, phase, runner-up fit's J or None)."""
    fits = []
    for ph in range(bpb):
        f = grid_fit(fe, beats[ph::bpb], bpb, p, voc)
        if f is not None:
            f["phase"] = ph
            f["starts"] = beats[ph::bpb]
            f["pick"] = f["J"] + (PHASE_BIAS * abs(f["J"]) if ph == favour else 0.0)
            fits.append(f)
    if not fits:
        return None, None
    fits.sort(key=lambda d: -d["pick"])
    return fits[0], (fits[1]["J"] if len(fits) > 1 else None)


def _phase_sure(best, runner_J):
    if runner_J is None:
        return 1.0
    return float(np.clip((best["J"] - runner_J) / max(abs(best["J"]), 1e-9) / (2.0 * GRID_MARGIN), 0.0, 1.0))


# ---- bar lines from the harmony and the hits of any stem, for a recording with no beat to follow (no drums)
COMB_REL = 0.08           # a steady tempo is searched this far (share) either side of the tempo given or found
COMB_STEP = 0.002         # in steps of this share
COMB_SEARCH_BPM = (60.0, 180.0)   # with no tempo to start from, the beat tempos searched (quarter notes a minute)
COMB_SUB = 0.8            # a half or a quarter of the best period counts as the bar when its lines carry this share of the best's novelty
COMB_TOL = 2             # frames: a chord change or a hit counts as on a bar line this close to it
COMB_CONTRAST = 3.2       # bar lines must carry this many times the average novelty ...
COMB_SHARP = 2.2          # ... and this many times what the best tempo's other first-bar-line positions carry, to count as a bar rhythm
LEAD_NEG = 0.15           # seconds: a first bar line this far before the start of the file is moved onto it
FIT_TIGHT = 0.025         # seconds: with a tempo given, a bar line counts as on its hit when it is this close (the tolerance the article states)
GIVEN_OFF = 0.004         # a tempo given is called off when another this far (share) from it puts GIVEN_GAIN more of the lines on a hit
GIVEN_GAIN = 0.25
GIVEN_SHARE_MIN = 0.4     # ... or when fewer than this share of the lines have a hit near them at all
TRACK_SNAP = 0.6        # a beat tracker whose beats sit on a real hit less often than this, and wanders, has nothing to hold on to


def first_sound(fe):
    """The second the music starts: the first frame whose harmonic loudness is at least 5 percent of the loud frames'."""
    en = np.asarray(fe["en"], float)
    if not len(en) or float(en.max()) <= 0:
        return 0.0
    k = np.flatnonzero(en > 0.05 * float(np.percentile(en, 90)))
    return float(k[0]) * HOP / AUDIO_SR if len(k) else 0.0


def novelty_curve(fe, y):
    """Per frame, how much new happens here: the chord changing (the pitch classes before and after a frame differ) plus new
    sound starting (any stem: a note, a hit), each scaled by its own loud peaks. Used to find where the bars start when no
    drum gives a beat."""
    import warnings
    import librosa
    ch = np.asarray(fe["ch"], float)
    c = (ch.reshape(NOCT, 12, -1) * np.array(OCT_WEIGHT)[:, None, None]).sum(0)
    n = c.shape[1]
    W = max(3, int(round(0.3 * AUDIO_SR / HOP)))
    hc = np.zeros(n)
    if n > 2 * W + 1:
        cs = np.concatenate([np.zeros((12, 1)), np.cumsum(c, axis=1)], axis=1)
        i = np.arange(W, n - W)
        A, B = (cs[:, i] - cs[:, i - W]) / W, (cs[:, i + W] - cs[:, i]) / W
        na, nb = np.linalg.norm(A, axis=0), np.linalg.norm(B, axis=0)
        loud = float(np.percentile(np.linalg.norm(c, axis=0), 90)) + 1e-12
        hc[i] = (1.0 - (A * B).sum(0) / (na * nb + 1e-12)) * np.clip(np.minimum(na, nb) / (0.1 * loud), 0.0, 1.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        o = librosa.onset.onset_strength(y=np.asarray(y, np.float32), sr=AUDIO_SR, hop_length=HOP)
    o = np.pad(o[:n], (0, max(0, n - len(o))))
    return (np.clip(hc / max(float(np.percentile(hc, 98)), 0.05), 0.0, 1.5)
            + 0.7 * np.clip(o / max(float(np.percentile(o, 98)), 1e-9), 0.0, 1.5))


def _comb_scores(ns, per, dur):
    dt = HOP / float(AUDIO_SR)
    k = max(int(dur // per), 1)
    ph = np.arange(0.0, per, 0.01)
    idx = np.clip(np.rint((ph[:, None] + per * np.arange(k)[None, :]) / dt).astype(int), 0, len(ns) - 1)
    return ph, ns[idx].mean(axis=1)


def _fit_lines(nv, per, ph, dur, on_t=None, on_s=None, fixed=False, info=None):
    """Steady bar lines tuned to the hits near the first guess: (first line, period) by a robust straight-line fit through the
    strongest hit start (a fine onset: a note, a strum, a drum hit of any stem) next to each guessed line; the guess comes from a
    smoothed curve that peaks a little after the hit, so the hit is looked for from a little before the guess. Where there are
    no clear hits, the peaks of the novelty curve itself are used.

    With `fixed` the period is the one given and only the first line is fitted (a tempo the person gave is never replaced by one
    fitted to a few weak hits); `info["tight"]` then gets the share of the lines with a hit within FIT_TIGHT seconds of them."""
    dt = HOP / float(AUDIO_SR)
    k = np.arange(int((dur - ph) // per) + 1)
    pk_t, pk_k, pk_v = [], [], []
    if on_t is not None and len(on_t):
        for kk in k:
            t = ph + per * kk
            m = (on_t >= t - 0.12) & (on_t <= t + 0.06)
            if m.any():
                j = int(np.flatnonzero(m)[int(np.argmax(on_s[m]))])
                pk_t.append(float(on_t[j]))
                pk_k.append(kk)
                pk_v.append(float(on_s[j]))
    if len(pk_t) < max(4, int(0.5 * len(k))):
        pk_t, pk_k, pk_v = [], [], []
        for kk in k:
            c = int(round((ph + per * kk) / dt))
            lo, hi = max(c - 3, 1), min(c + 4, len(nv) - 1)
            if hi - lo < 3:
                continue
            j = lo + int(np.argmax(nv[lo:hi]))
            if 1 <= j < len(nv) - 1:
                a, b, g = nv[j - 1], nv[j], nv[j + 1]
                den = a - 2.0 * b + g
                sub = 0.5 * (a - g) / den if den < -1e-12 else 0.0
                pk_t.append((j + float(np.clip(sub, -0.5, 0.5))) * dt)
                pk_k.append(kk)
                pk_v.append(b)
    if len(pk_t) < 4:
        return ph, per, 0.0
    pk_t, pk_k, pk_v = np.array(pk_t), np.array(pk_k, float), np.array(pk_v)
    keep = pk_v >= 0.5 * float(np.median(pk_v))
    sl = ic = None
    for rnd in range(3):
        if keep.sum() < 4:
            return ph, per, 0.0
        if fixed:
            sl, ic = float(per), float(np.median(pk_t[keep] - per * pk_k[keep]))
        else:
            sl, ic = np.polyfit(pk_k[keep], pk_t[keep], 1)
        if rnd < 2:
            keep = keep & (np.abs(pk_t - (ic + sl * pk_k)) < 2.0 * dt)
    if not (0.98 * per < sl < 1.02 * per) or not -0.15 < ic - ph < 0.08:
        return ph, per, 0.0
    if info is not None:
        info["tight"] = float((np.abs(pk_t - (ic + sl * pk_k)) <= FIT_TIGHT).sum()) / max(len(k), 1)
    return float(ic), float(sl), float(keep.sum()) / max(len(k), 1)


def comb_grid(fe, y, bpb, center_bpm, p, voc, given=False):
    """Bar lines for a recording with no beat to follow: a steady tempo and first bar line found from where the harmony changes
    and new sound starts (any stem). The tempo is searched within a few percent of `center_bpm` (the tempo given, or the beat
    tracker's median); the first bar line is the last one at or before the start of the music, so a pad-only intro does not move
    bar 1. With `given` (the tempo is the person's) the tempo is kept exactly and only the first bar line is found; "share" is then the
    share of the lines with a hit within 25 ms of them, so a given tempo that does not fit the recording is flagged, not quietly replaced.
    Returns {"tm", "strength" 0-1, "contrast", "sharp", "bpm", "first", "mid"} or None when the novelty shows no bar rhythm."""
    from scipy.ndimage import maximum_filter1d
    from hypnomix.create.timemap import TimeMap
    dur = float(fe["dur"])
    if dur < 4.0:
        return None
    nv = novelty_curve(fe, y)
    ns = maximum_filter1d(nv, size=2 * COMB_TOL + 1, mode="nearest")
    mean = float(np.mean(nv))
    if mean <= 1e-9:
        return None                                                  # nothing happens in this recording: silence
    mean += 1e-12

    def best_of(pers):
        out = []
        for per in pers:
            if dur // per < 4:
                continue
            ph, sc = _comb_scores(ns, per, dur)
            j = int(np.argmax(sc))
            out.append((float(sc[j]), float(ph[j]), float(per), float(np.median(sc))))
        return out
    if center_bpm and given:
        scored = best_of([60.0 * bpb / float(center_bpm)])            # the tempo is the person's: only the first bar line is found
        best = max(scored) if scored else None
    else:          # no tempo of the person's (a beat tracker's tempo with no hits to hold on to is no help): every tempo from 60 to 180 beats a minute
        lo, hi = 60.0 * bpb / COMB_SEARCH_BPM[1], 60.0 * bpb / COMB_SEARCH_BPM[0]
        scored = best_of(lo * 1.004 ** np.arange(int(math.log(hi / lo) / math.log(1.004)) + 1))
        best = max(scored) if scored else None
        if best is not None:                   # a period of two or four bars scores as well as the bar: the shortest whole fraction of it that does about as well
            top = best
            best = min([s for s in scored if s[0] >= COMB_SUB * top[0] and any(abs(top[2] / s[2] - k) < 0.03 * k for k in (1, 2, 4))],
                       key=lambda s: s[2])
            near = best_of([best[2] * (1.0 + f) for f in np.arange(-0.01, 0.0101, COMB_STEP)])
            best = max(near) if near else best
    if best is None:
        return None
    contrast, sharp = best[0] / mean, best[0] / (best[3] + 1e-12)
    if contrast < COMB_CONTRAST or sharp < COMB_SHARP:
        return None
    strength = float(np.clip(min((contrast - 2.0) / 3.0, (sharp - 1.2) / 2.0), 0.0, 1.0))
    from hypnomix.session import beats as B
    try:
        on_t, on_s = B.onset_times(np.asarray(y, np.float32), AUDIO_SR)
    except Exception:
        on_t = on_s = None
    fit = {}
    ph, per, share = _fit_lines(nv, best[2], best[1], dur, on_t, on_s, fixed=bool(given and center_bpm), info=fit)
    if not (given and center_bpm):          # a tempo fitted to a few weak hits is kept only when it puts more lines on a hit than the comb's own
        fit2 = {}
        r2 = _fit_lines(nv, best[2], best[1], dur, on_t, on_s, fixed=True, info=fit2)
        if r2[2] > 0 and fit2.get("tight", 0.0) >= fit.get("tight", 0.0):
            ph, per, share = r2
    off_bpm = None
    if given and center_bpm:
        off_bpm = _given_misfit(nv, ns, bpb, float(center_bpm), dur, on_t, on_s, fit.get("tight", 0.0))
        c_per = 60.0 * bpb / float(center_bpm)                   # does the song keep one steady tempo at all? A free fit near the tempo given says
        near = best_of([c_per * (1.0 + f_) for f_ in np.arange(-COMB_REL, COMB_REL + 1e-9, COMB_STEP)])
        free = _fit_lines(nv, *(lambda b: (b[2], b[1]))(max(near)), dur, on_t, on_s)[2] if near else 0.0
        if off_bpm is not None:
            share = min(share, 0.5)                              # the tempo given does not sit on the hits: say so, never replace it
        elif free < 0.7 or share < GIVEN_SHARE_MIN:
            share = min(share, free)                             # a tempo that moves (or no hits to hold on to): not sure
        else:
            share = 1.0                                          # a given tempo with no better one near it, and a steady song
    strength = min(strength, share)                                # a steady grid that misses many of its lines (a tempo that moves) is not sure
    beat = per / bpb
    lines = ph + per * np.arange(-int(ph // per) - 1, int((dur - ph) // per) + 2)
    lines = lines[lines >= -LEAD_NEG]
    before = lines[lines <= first_sound(fe) + 0.5 * beat]
    first = max(float(before[-1]) if len(before) else float(lines[0]), 0.0)
    bpm = 60.0 * bpb / per
    grid = np.array([first + per * k for k in range(int((dur - first) // per) + 2)])
    f = grid_fit(fe, grid, bpb, p, voc)
    return {"tm": TimeMap.constant(round(bpm, 3), first, bpb), "strength": strength, "contrast": contrast, "sharp": sharp,
            "share": share, "bpm": bpm, "first": first, "mid": f["mid"] if f else 0.0, "nv": nv, "off_bpm": off_bpm}


def _given_misfit(nv, ns, bpb, bpm, dur, on_t, on_s, tight):
    """A tempo near the one given that puts clearly more bar lines on a hit, or None. The given tempo is never replaced (hits
    next to a bar line are only good to a few tens of milliseconds); this only tells whether it looks wrong: a tempo at least
    GIVEN_OFF (share) away whose lines have a hit within FIT_TIGHT of them for GIVEN_GAIN more of the lines."""
    best = None
    for f in np.arange(-0.012, 0.0121, 0.002):
        if abs(f) < GIVEN_OFF:
            continue
        per = 60.0 * bpb / bpm * (1.0 + f)
        if dur // per < 4:
            continue
        ph, sc = _comb_scores(ns, per, dur)
        info = {}
        _fit_lines(nv, per, float(ph[int(np.argmax(sc))]), dur, on_t, on_s, fixed=True, info=info)
        t = info.get("tight", 0.0)
        if t >= tight + GIVEN_GAIN and (best is None or t > best[0]):
            best = (t, bpm / (1.0 + f))
    return None if best is None else float(best[1])


def _lines_contrast(nv, starts):
    """How many times the average novelty the bar lines `starts` (seconds) carry: the peak of the curve within a few frames after each
    line (the curve peaks a little after the start of a hit), over the average of the whole curve."""
    idx = np.rint(np.asarray(starts, float) * AUDIO_SR / HOP).astype(int)
    vals = [max(float(nv[min(max(i + d, 0), len(nv) - 1)]) for d in range(-1, 4)) for i in idx]
    return float(np.mean(vals) / (float(np.mean(nv)) + 1e-12)) if vals else 0.0


def _beat_y(path):
    """The beat source as one mono signal at AUDIO_SR (the novelty curve reads its hits from it)."""
    import librosa
    from hypnomix.create import audio
    y, sr = audio.load(path, mono=True)
    y = y[:, 0].astype(np.float32)
    return librosa.resample(y, orig_sr=sr, target_sr=AUDIO_SR) if sr != AUDIO_SR else y


def _comb_result(cg, given, tracker_bpm, note):
    """(TimeMap, info) for bar lines found from the harmony (see comb_grid), saying how far they can be trusted. A tempo that was
    given and a bar rhythm that is clear make them sure; a tempo found only from the chords (no drums to follow) never does."""
    sure = cg["strength"] if given else min(cg["strength"], 0.45)
    why = ""
    if not given:
        why = (f"there is no clear beat to follow (no drums?), so the bar lines come from where the chords change and new sound starts, "
               f"at a steady {cg['bpm']:.1f} BPM, which is a guess (it may be half or double speed, and a tempo that moves is not followed): "
               f"give --bpm if you know the tempo")
    elif cg["mid"] > MID_OK:
        why = "the chords change in the middle of the bars as often as on bar lines, so the bar lines may be wrong"
    elif cg.get("off_bpm"):
        why = (f"the tempo you gave ({float(given):g} BPM) puts fewer bar lines on a hit than about {cg['off_bpm']:.1f} BPM does, so it "
               f"may be a little off, and bar lines that follow it drift if it is: they are kept at your tempo, so check them")
    elif cg.get("share", 1.0) < 0.7:
        why = ("a steady tempo puts only " + f"{cg['share']:.0%}" + " of the bar lines on a chord change or a hit: the tempo probably moves, "
               "which these bar lines cannot follow. Give a lead sheet (--sheet) or a project that holds the tempo map")
    elif sure < 0.5:
        why = "the changes in the recording show only a weak bar rhythm at that tempo, so the bar lines are a guess"
    if not given and cg.get("share", 1.0) < 0.7:
        why += f"; only {cg['share']:.0%} of the bar lines sit on a chord change or a hit, so the tempo probably moves, which steady bar lines cannot follow"
    note(f"no clear beat to follow: the bar lines come from where the chords change and new sound starts, at a steady "
         f"{cg['bpm']:.1f} BPM from {cg['first']:.2f} s" + (f" (the beat tracker said {tracker_bpm:.0f})" if tracker_bpm and not given else ""))
    return cg["tm"], {"sure": sure, "doubtful": bool(why), "why": why, "tracked": False, "mid": cg["mid"], "bpm": cg["bpm"],
                      "basis": "harmony"}


def _carry_back(starts, s0, bpb):
    """Bar lines carried back at the tempo of the first bars while the music starts well before the first one (a tracker holds
    on to the hits and misses a pad-only intro). Returns (starts, how many were added)."""
    starts = [float(t) for t in starts]
    if len(starts) < 3:
        return starts, 0
    per = float(np.median(np.diff(starts[:5])))
    added = 0
    while starts[0] > s0 + 0.5 * per / bpb and starts[0] - per >= -LEAD_NEG and added < 64:
        starts.insert(0, starts[0] - per)
        added += 1
    if added:
        starts[0] = max(starts[0], 0.0)
    return starts, added


def audio_grid(path, fe, bpb, bpm, p, note):
    """The bar lines of a recording followed in `path`: the beat tracker's, checked against the chords themselves. Returns
    (TimeMap, info) with info {"sure": 0-1, "doubtful": bool, "why": sentence}.

    The tracker can lose the tempo (half, double) or the first bar line; either puts most chords in the wrong bar, and every chord
    still looks sure of itself. So the bar lines are checked by decoding the chords on them: the tracker's four possible first bar
    lines are tried (the one with the changes on bar lines wins; its own wins a near tie). If its tempo wandered, or its bars
    put chord changes in the middle of bars, steady tempos fitted to what it found are tried too, and the slowest one whose chord
    changes fall on bar lines is taken (one chord per bar or per two bars is the common case; the tracker may have counted the
    beat at half or double speed)."""
    from hypnomix.create.timemap import TimeMap
    try:
        r = track_beats(path, bpb, bpm)
    except CreateError:                                      # not a single beat to follow and no tempo given: the harmony may still show the bars
        cg = comb_grid(fe, _beat_y(path), int(bpb), None, p, Vocab(p["vocab"]))
        if cg is None:
            raise
        return _comb_result(cg, None, None, note)
    if r is None:                                            # no beat to follow, but a tempo was given: find the bars from the harmony
        cg = comb_grid(fe, _beat_y(path), int(bpb), bpm, p, Vocab(p["vocab"]), given=True)
        if cg is not None:
            return _comb_result(cg, bpm, None, note)
        tm = TimeMap.constant(float(bpm), 0.0, int(bpb))
        note(f"no clear beat was found, so the bars are steady at {bpm:g} BPM from the start of the recording")
        return tm, {"sure": 0.4, "doubtful": True, "tracked": False,
                    "why": "no beat could be followed, so the bar lines are only the steady tempo you gave"}
    beats = np.asarray(r["beats"], float)
    bpb = int(bpb)
    voc = Vocab(p["vocab"])
    bar_bpm = np.asarray(r["bar_bpm"], float)
    wander = float(np.percentile(bar_bpm, 90) / max(np.percentile(bar_bpm, 10), 1e-9)) if len(bar_bpm) >= 4 else 1.0
    own, runner = _best_phase(fe, beats, bpb, p, voc, int(r["down"]))
    if own is None:
        raise CreateError(f"'{Path(path).name}' is too short to hold two bars: give a longer recording, or a lead sheet with --sheet")
    few_hits = float(r.get("snapped", 1.0)) < TRACK_SNAP                  # few of the tracker's beats sit on a real hit: it has little to hold on to
    lost = few_hits and (_irregular(beats, wander) or bool(bpm and abs(float(r["bpm"]) / float(bpm) - 1.0) > 0.04))
    if lost or few_hits:
        cg = comb_grid(fe, _beat_y(path), bpb, bpm or None, p, voc, given=bool(bpm))      # no drums to follow: the harmony and the hits of any stem decide
        # a steady tracker is kept unless the harmony's bar lines carry clearly more of the changes and hits than its own
        if cg is not None and (lost or cg["contrast"] > 1.25 * _lines_contrast(cg["nv"], own["starts"])):
            return _comb_result(cg, bpm, float(r["bpm"]), note)
    lo, hi, med = r["lo"], r["hi"], r["bpm"]
    bpm_txt = f"{lo:.0f} to {hi:.0f} BPM, median {med:.0f}"
    pick, sure, why, tracked = own, _phase_sure(own, runner), "", True
    if _irregular(beats, wander) or own["mid"] > MID_OK:
        steady = []
        for per, _n in _clusters(np.diff(beats)):
            sb = _steady_beats(beats, per, float(fe["dur"]))
            if sb is not None and len(sb) >= 2 * bpb:
                f, rj = _best_phase(fe, sb, bpb, p, voc, None)
                if f is not None:
                    f["per"], f["sure"] = per, _phase_sure(f, rj)
                    steady.append(f)
        if own["mid"] > MID_OK:                          # a tracker that holds one very slow or very fast tempo has probably taken
            per0 = float(np.median(np.diff(beats)))       # the beat at half or double speed: try the other octave, for those tempos only
            extra = []
            if 60.0 / per0 < SLOW_BEAT and 60.0 / per0 * 2.0 <= BEAT_BPM[1]:
                extra.append((per0 / 2.0, np.sort(np.concatenate([beats, (beats[:-1] + beats[1:]) / 2.0]))))
            if 60.0 / per0 > FAST_BEAT and 60.0 / per0 / 2.0 >= BEAT_BPM[0]:
                extra += [(per0 * 2.0, beats[k::2]) for k in (0, 1)]
            for per, bb in extra:
                f, rj = _best_phase(fe, bb, bpb, p, voc, None)
                if f is not None:
                    f["per"], f["sure"] = per, _phase_sure(f, rj)
                    steady.append(f)
        if own["mid"] > MID_OK or wander > SPREAD_OK:
            ok = sorted([f for f in steady if f["mid"] <= MID_OK], key=lambda f: -f["per"])
            if own["mid"] <= MID_OK and not ok:
                pass                                                 # the tracker's own bars hold the changes: keep them
            elif ok or steady:
                pick = ok[0] if ok else min(steady, key=lambda f: (f["mid"], -f["J"]))
                tracked, sure = False, min(pick["sure"], 0.75 if ok else 0.3)
                why = (f"the beat tracker's tempo wandered ({bpm_txt}), which a steady song does not, so the bar lines were refitted "
                       f"to one steady {60.0 / pick['per']:.1f} BPM beat (the tracker may have counted the beat at half or double speed)"
                       if wander > SPREAD_OK or _irregular(beats, wander) else
                       f"the chords changed in the middle of the beat tracker's bars, so the bar lines were refitted to one steady "
                       f"{60.0 / pick['per']:.1f} BPM beat")
                if not ok:
                    why += "; no tempo put the chord changes on bar lines"
    if tracked:
        if pick["phase"] != int(r["down"]):
            why = ("the chords fit better with the first bar line on another beat than the beat tracker chose, "
                   f"so bar 1 was moved (the tracker had it {(int(r['down']) - pick['phase']) % bpb} beat(s) away)")
            note(f"bar lines follow the recording ({bpm_txt}); {why}")
        else:
            note(f"bar lines follow the recording ({bpm_txt}); the first bar line is a guess at {r['downbeat_sure']:.0%} sure by "
                 f"the beat tracker, and {'confirmed' if sure >= 0.5 else 'not confirmed'} by the chords")
        if pick["mid"] > MID_OK and not why:
            why = "the chords change in the middle of the bars as often as on bar lines, so the bar lines may be wrong"
    else:
        note(why)
    doubtful = (not tracked) or sure < 0.5 or bool(why)
    if sure < 0.5 and not why:
        why = "the chords fit almost as well with the bar lines in another place, so the bar numbers are a guess"
    starts, back = _carry_back(pick["starts"], first_sound(fe), bpb)
    if back:
        note(f"{back} bar line{'s' if back != 1 else ''} {'were' if back != 1 else 'was'} carried back at the tempo of the first bars, "
             f"because the music starts before the first beat the tracker found (a quiet intro)")
    tm = TimeMap.from_bar_times(starts, bpb)
    return tm, {"sure": sure, "doubtful": doubtful, "why": why, "tracked": tracked, "mid": pick["mid"], "bpm": med}


# ================================================================ chords on a sheet
def _mk_chord(tw, ln, label, conf, alts, source, heard_bass=None):
    c = S.make_chord(tw, ln, label, conf, alts)
    c["source"] = source
    if heard_bass is not None:
        c["heard_bass_pc"] = int(heard_bass)
    return c


def edit_bar(sheet, bar_n, from_beat, labels):
    """--set: from `from_beat` (0-based; None = the bar's start) to the bar's end the chords are `labels`, sharing that span
    equally. Chords before it stay (the one that crosses it is cut short)."""
    b = sheet["bars"][bar_n - 1]
    total = int(round(b["beats"] * S.TW))
    start = 0 if from_beat is None else int(round(from_beat * S.TW))
    if not 0 <= start < total:
        raise CreateError(f"bar {bar_n} has {b['beats']:g} beats: there is no beat {from_beat + 1:g} to start a chord on")
    keep = []
    for c in b["chords"]:
        if c["tw"] >= start:
            continue
        c = dict(c)
        c["len_tw"] = min(c["tw"] + c["len_tw"], start) - c["tw"]
        keep.append(c)
    n = len(labels)
    cuts = [start + int(round(i * (total - start) / float(n))) for i in range(n)] + [total]
    new = []
    for i, lab in enumerate(labels):
        if cuts[i + 1] <= cuts[i]:
            continue
        if new and new[-1]["label"] == lab:
            new[-1]["len_tw"] += cuts[i + 1] - cuts[i]
        else:
            new.append(_mk_chord(cuts[i], cuts[i + 1] - cuts[i], lab, 1.0, [], "edited"))
    b["chords"] = keep + new
    return b


_SET_RE = re.compile(r"^\s*(\d+)(?:\.(\d+)(?:\.(\d+))?)?(?:\s*-\s*(\d+))?\s*[:=]\s*(.+?)\s*$")


def parse_set(text):
    """'5: Am' / '6.3: F/C' / '17.1 = F#m7' / '5-8: Am' / '5: Am F' -> (bar0, bar1, 0-based beat or None, [labels])."""
    m = _SET_RE.match(str(text))
    if not m:
        raise CreateError(f"can't read --set {text!r}: write it like '5: Am', '6.3: F/C' (from beat 3 of bar 6), '5-8: Am' or '5: Am F'")
    bar0 = int(m.group(1))
    bar1 = int(m.group(4)) if m.group(4) else bar0
    if bar0 < 1 or bar1 < bar0:
        raise CreateError(f"--set {text!r}: bars count from 1 and a range goes upward")
    beat = None
    if m.group(2) is not None:
        beat = float(m.group(2) + ("." + m.group(3) if m.group(3) else "")) - 1.0
        if beat < 0:
            raise CreateError(f"--set {text!r}: beats count from 1")
        if bar1 != bar0:
            raise CreateError(f"--set {text!r}: a beat and a range of bars do not go together")
    labels = []
    for w in re.split(r"[\s,]+", m.group(5).strip()):
        if not w:
            continue
        if w == "." and labels:
            labels.append(labels[-1])
            continue
        try:
            labels.append(S.parse_chord(w)["label"])
        except CreateError as e:
            raise CreateError(f"--set {text!r}: {e}")
    if not labels:
        raise CreateError(f"--set {text!r}: no chord given")
    return bar0, bar1, beat, labels


def apply_sets(sheet, sets):
    """Apply the --set corrections in order. Returns the bars changed."""
    n = len(sheet["bars"])
    changed = []
    for text in sets:
        bar0, bar1, beat, labels = parse_set(text)
        if bar1 > n:
            raise CreateError(f"--set {text!r}: the song has {n} bar{'s' if n != 1 else ''}, so there is no bar {bar1}")
        for bn in range(bar0, bar1 + 1):
            edit_bar(sheet, bn, beat, labels)
            changed.append(bn)
    return sorted(set(changed))


def apply_typed(sheet, text, start_bar, cycle):
    """Lay a typed chord chart on the sheet from `start_bar`. Returns (the bars it covers, how many bars the chart holds)."""
    bpb = sheet["bars"][0]["beats"] if sheet["bars"] else 4.0
    typed = S.parse_chords_text(text, bpb)
    n = len(sheet["bars"])
    if start_bar < 1 or start_bar > n:
        raise CreateError(f"--typed-start {start_bar}: the song has {n} bar{'s' if n != 1 else ''}")
    covered = []
    for k, bn in enumerate(range(start_bar, n + 1)):
        if k >= len(typed) and not cycle:
            break
        sheet["bars"][bn - 1]["chords"] = [_mk_chord(tw, ln, lab, 1.0, [], "typed") for tw, ln, lab in typed[k % len(typed)]]
        covered.append(bn)
    return covered, len(typed)


# ================================================================ the reading
class Reading:
    """What the reader found, one entry per unit (see read_chords)."""

    def __init__(self):
        self.units = self.path = self.post = self.voc = self.keys = None
        self.source, self.bass_pc, self.bass_slash, self.conf, self.alts, self.flats = [], [], [], None, [], []
        self.tuning_cents = 0.0
        self.any_chord = True


def bass_dominance(bass):
    """0 to 1: how much a bass band holds one clear note (1) rather than no particular note (0). bass is (units, 12) or (12,)."""
    b = np.atleast_2d(bass)
    return np.clip((b.max(axis=1) / np.maximum(b.sum(axis=1), 1e-12) - BASS_FLAT) / BASS_SPAN, 0.0, 1.0)


def _bass_summary(voc, path, ev):
    """Per unit: the bass pitch class heard (None when no note stands out), and the one that clearly sits on a chord tone other
    than the chord's root (what makes F/C)."""
    T = len(path)
    heard, slash = [None] * T, [None] * T
    dom = bass_dominance(ev["bass"])
    for i in range(T):
        b = ev["bass"][i]
        if b.max() <= 0 or dom[i] < 0.5:
            continue
        pc = int(np.argmax(b))
        heard[i] = pc
        s = int(path[i])
        if s == voc.NC or dom[i] < 0.75:
            continue
        r = voc.states[s][0]
        if pc != r and pc in voc.pcs[s] and b[r] <= 0.6 * b[pc]:
            slash[i] = pc
    return heard, slash


def read_chords(sheet, p, audio_y=None, midi_notes=None, key_text="", frontend=None):
    """Read the chords of every unit of the sheet's bars from audio and/or MIDI evidence. Returns a Reading. `frontend` is an
    audio_frontend() already computed for the same recording (saves doing it twice)."""
    units = Units(sheet, p["resolution"])
    tm = S.timemap(sheet)
    have_audio = audio_y is not None or frontend is not None
    ev_a = audio_evidence(audio_y, tm, units, p["tuning"], frontend) if have_audio else None
    ev_m = midi_evidence(midi_notes, units) if midi_notes else None
    if ev_a is None and ev_m is None:
        raise CreateError("nothing to read the chords from: give a recording, a Live set with MIDI clips, or a MIDI file")
    have_m = None
    if ev_a is not None and ev_m is not None and bool(np.any(ev_m["have"])):
        use_m = ev_m["have"]
        loud = ev_a["energy"][ev_a["energy"] > 0]
        e_m = float(np.percentile(loud, 90)) if len(loud) else 1.0
        ev = {"chroma": np.where(use_m[:, None], ev_m["chroma"], ev_a["chroma"]),
              "bass": np.where(use_m[:, None], ev_m["bass"], ev_a["bass"]),
              "energy": np.where(use_m, e_m, ev_a["energy"])}
        have_m = use_m
    elif ev_a is not None:
        ev = ev_a
    else:
        ev = {"chroma": ev_m["chroma"], "bass": ev_m["bass"], "energy": np.where(ev_m["have"], 1.0, 0.0)}
        have_m = ev_m["have"]
    rd = decode_evidence(sheet, p, units, ev, have_m, key_text)
    rd.tuning_cents = ev_a["tuning_cents"] if ev_a is not None else 0.0
    return rd


def decode_evidence(sheet, p, units, ev, have_m=None, key_text=""):
    """From evidence per unit ({chroma (units, 12), bass (units, 12), energy (units)}, and `have_m`, the units that come from MIDI
    notes) to a Reading: the chords, how sure, the keys. The part of reading that does not depend on where the evidence came from."""
    voc = Vocab(p["vocab"])
    n_bars = len(sheet["bars"])
    T = units.n
    cost = units.change_cost(p["stay"], p["mid_bar"])
    fixed_keys = [dict(S.parse_key(key_text)) for _ in range(n_bars)] if key_text else None
    sheet_keys = None
    if fixed_keys is None and sheet.get("approved") and any(b["key"].get("conf", 0) > 0 for b in sheet["bars"]):
        sheet_keys = [dict(b["key"]) for b in sheet["bars"]]
    sc, beta = score_units(voc, ev, fixed_keys or sheet_keys, units, p, have_m)
    path, post = decode(sc, beta, cost)
    keys = fixed_keys or sheet_keys
    if keys is None:                                 # learn the key from a first reading, then read again with it
        keys = estimate_keys(voc, path, post, units, n_bars)
        if p["key_prior"] > 0:
            sc, beta = score_units(voc, ev, keys, units, p, have_m)
            path, post = decode(sc, beta, cost)
            keys = estimate_keys(voc, path, post, units, n_bars)
    rd = Reading()
    rd.units, rd.path, rd.post, rd.voc, rd.keys = units, path, post, voc, keys
    rd.source = ["midi" if (have_m is not None and have_m[i]) else "audio" for i in range(T)]
    rd.bass_pc, rd.bass_slash = _bass_summary(voc, path, ev)
    rd.conf = np.zeros(T)
    rd.alts = [None] * T
    for i in range(T):
        rd.conf[i], rd.alts[i] = margin_conf(post[i], int(path[i]))
    rd.flats = [S.key_flats(k["tonic"], k["mode"]) for k in keys]
    rd.any_chord = bool(np.any(path != voc.NC))
    return rd


def reading_chords(rd, bar_n):
    """The chords of one bar from a Reading, as sheet chords (neighbouring units with the same chord are one chord)."""
    voc = rd.voc
    flats = rd.flats[bar_n - 1]
    out_ = []
    for i in range(rd.units.n):
        if rd.units.bar[i] != bar_n:
            continue
        s = int(rd.path[i])
        label = voc.label(s, flats, rd.bass_slash[i])
        alts = [{"label": voc.label(j, flats), "conf": round(min(rel, 1.0), 3)} for j, rel in rd.alts[i]]
        c = _mk_chord(rd.units.tw0[i], rd.units.twlen[i], label, round(float(rd.conf[i]), 3), alts, rd.source[i], rd.bass_pc[i])
        if out_ and out_[-1]["label"] == label and out_[-1]["tw"] + out_[-1]["len_tw"] == c["tw"]:
            m = out_[-1]
            tot = m["len_tw"] + c["len_tw"]
            m["conf"] = round((m["conf"] * m["len_tw"] + c["conf"] * c["len_tw"]) / tot, 3)
            m["len_tw"] = tot
        else:
            out_.append(c)
    return out_


# ================================================================ the table and the report
def _pc_name(pc, flats):
    return "-" if pc is None else S.pc_name(pc, flats)


def _beat_text(beat):
    return f"{beat:g}"


def table_rows(sheet, sure=S.LOW_CONF):
    """One row per chord of the sheet: bar, beat (from 1), label, confidence, alternatives, heard bass, source."""
    rows = []
    for b in sheet["bars"]:
        flats = S.key_flats(b["key"]["tonic"], b["key"]["mode"])
        for c in b["chords"]:
            real = c["root_pc"] is not None
            rows.append({"bar": b["n"], "beat": round(c["tw"] / float(S.TW) + 1.0, 3), "label": c["label"],
                         "conf": float(c.get("conf", 1.0)), "alts": [dict(a) for a in c.get("alts", [])],
                         "bass": _pc_name(c.get("heard_bass_pc", c.get("bass_pc")), flats) if real else "-",
                         "source": c.get("source", "sheet"), "len_beats": round(c["len_tw"] / float(S.TW), 3),
                         "ask": bool(real and c.get("conf", 1.0) < sure)})
    return rows


def format_table(rows):
    lines = ["  bar.beat  chord      sure   bass  also"]
    for r in rows:
        also = ", ".join(f"{a['label']} ({a['conf']:.0%} as likely)" for a in r["alts"][:2]) if r["conf"] < 0.85 else ""
        lines.append(f"  {r['bar']:>3}.{_beat_text(r['beat']):<5} {r['label']:<10} {r['conf']:>4.0%}   {r['bass']:<4}  {also}".rstrip())
    return lines


def questions_for(rows, limit=12):
    """The chords it is least sure of, least sure first, as plain questions. Returns (questions, how many more were left out)."""
    low = sorted([r for r in rows if r["ask"]], key=lambda r: (r["conf"], r["bar"], r["beat"]))
    out_ = []
    for r in low[:limit]:
        alt = r["alts"][0]["label"] if r["alts"] else ""
        what = f"{r['label']} or {alt}" if alt else r["label"]
        out_.append({"text": f"chords: bar {r['bar']} beat {_beat_text(r['beat'])}: {what}? ({r['conf']:.0%} sure)",
                     "bars": [r["bar"]], "beat": r["beat"], "label": r["label"], "conf": r["conf"], "alt": alt})
    return out_, max(0, len(low) - limit)


def disagreements(sheet, rd, bars):
    """Where chords the person gave (typed, or already on the sheet) differ from what the recording sounds like:
    [(bar, beat, sheet's chord, heard chord, confidence)], one per bar and pair."""
    voc = rd.voc
    out_, seen = [], set()
    for i in range(rd.units.n):
        bn = rd.units.bar[i]
        if bn not in bars:
            continue
        mid = rd.units.tw0[i] + rd.units.twlen[i] / 2.0
        cur = next((c for c in sheet["bars"][bn - 1]["chords"] if c["tw"] <= mid < c["tw"] + c["len_tw"]), None)
        if cur is None:
            continue
        s = int(rd.path[i])
        heard = (None, "none") if s == voc.NC else voc.states[s]
        have = (cur["root_pc"], cur["quality"]) if cur["root_pc"] is not None else (None, "none")
        if have != heard and (bn, cur["label"], s) not in seen:
            seen.add((bn, cur["label"], s))
            out_.append((bn, rd.units.tw0[i] / float(S.TW) + 1.0, cur["label"], voc.label(s, rd.flats[bn - 1]), float(rd.conf[i])))
    return out_


# ================================================================ sources and the new sheet
def _classify(paths):
    from hypnomix.core import dsp
    kinds = {"sheet": [], "audio": [], "set": [], "project": [], "midi": []}
    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            raise CreateError(f"can't find '{raw}'")
        suf = p.suffix.lower()
        if p.is_dir():
            files = sorted(f for f in p.iterdir() if f.is_file() and f.suffix.lower() in dsp.AUDIO_EXT and not f.name.startswith("."))
            if not files:
                raise CreateError(f"'{p.name}' holds no audio files (give the stems or the mix, or a Live set or lead sheet)")
            kinds["audio"].extend(files)
        elif suf == ".json":
            kinds["sheet"].append(p)
        elif suf == ".als":
            kinds["set"].append(p)
        elif suf in (".rpp", ".ardour"):
            kinds["project"].append(p)
        elif suf in (".mid", ".midi"):
            kinds["midi"].append(p)
        elif suf in dsp.AUDIO_EXT:
            kinds["audio"].append(p)
        else:
            raise CreateError(f"don't know how to read '{p.name}': give a recording, a Live set, a MIDI file, a lead sheet or a project")
    return kinds


def _midi_from_set(path, note):
    from hypnomix.ears import key as K
    try:
        notes, _tempo = K.midi_notes(str(path))
    except SystemExit:
        raise
    except Exception as e:
        raise CreateError(f"can't read the MIDI clips of '{path.name}' as a Live set: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
    if not notes:
        note(f"'{path.name}' has no MIDI notes on unmuted tracks (drum racks are left out): give the recording to read the chords from audio")
    return [(float(a), float(b), int(k), float(w)) for a, b, k, w in notes]


def _midi_from_file(path):
    from hypnomix.create import smf
    parts, tm, _meter = smf.read_smf(path)
    notes = [(n.start_beat, n.end, n.pitch, n.vel / 100.0) for part in parts if not part.is_drum for n in part.notes]
    return notes, tm


def _name_of(kinds):
    for k in ("sheet", "set", "project", "midi", "audio"):
        if kinds[k]:
            return kinds[k][0].stem
    return "Untitled"


def _key_of_chart(text, bpb):
    from hypnomix.ears import key as K
    h = np.zeros(12)
    first = None
    for cells in S.parse_chords_text(text, bpb):
        for tw, ln, lab in cells:
            c = S.parse_chord(lab)
            if c["root_pc"] is None:
                continue
            first = first or c
            for pc in c["pcs"]:
                h[pc] += ln * (2.0 if pc == c["root_pc"] else 1.0)
    e = K.key_scores(h)
    k = int(np.argmax(e))
    if k < 12 and first is not None:                      # C major or A minor: the same notes; the chord the chart begins on decides
        rel = 12 + (k + 9) % 12
        if e[k] - e[rel] <= REL_CLOSE and first["root_pc"] == (k + 9) % 12 and first["quality"] in ("min", "min7"):
            k = rel
    return f"{_NAMES[k % 12]} {'major' if k < 12 else 'minor'}"


def _make_sheet(a, p, kinds, midi_notes, tm_mid, note, fe=None, workdir=None):
    """A new lead sheet with bars from the best source of bar lines: a MIDI file, a set, a project, a beat-tracked recording.
    Returns (sheet, grid) where grid says how far the bar lines can be trusted (None when they are exact)."""
    from hypnomix.create.timemap import TimeMap
    bpb = int(p["beats"])
    bpm = p["bpm"] or None
    name = a.name or _name_of(kinds)
    audio_paths = kinds["audio"]
    if a.typed and not (audio_paths or midi_notes or kinds["set"] or kinds["project"] or kinds["midi"]):
        if not bpm:
            raise CreateError("a chord chart typed with no recording needs a tempo: add --bpm 100 (and --key if you know it)")
        if a.typed_start != 1:
            raise CreateError("--typed-start needs a recording or a lead sheet to say what comes before the chart: with the chart alone "
                              "it always starts on bar 1")
        sh = S.new_sheet(name, bpm, (bpb, 4), p["key"] or _key_of_chart(a.typed, bpb), a.typed, None)
        for b in sh["bars"]:
            for c in b["chords"]:
                c["source"] = "typed"
        return sh, None
    grid = None
    src = {"kind": "audio", "path": "", "mix": "", "stems": {}}
    dur = None
    if audio_paths:
        import soundfile as sf
        try:
            dur = max(sf.info(str(q)).duration for q in audio_paths)
        except Exception:
            dur = None
        src["mix"] = src["path"] = str(audio_paths[0].resolve())
        if len(audio_paths) > 1:
            src["mix"] = ""
            src["stems"] = {q.stem: str(q.resolve()) for q in audio_paths}
    if kinds["midi"] and tm_mid is not None:
        tm, src["kind"], src["path"] = tm_mid, "midi", str(kinds["midi"][0].resolve())
    elif kinds["set"]:
        tm = TimeMap.from_source(kinds["set"][0], bpb if bpb != 4 else None, bpm)
        src["kind"], src["path"] = "als", str(kinds["set"][0].resolve())
    elif kinds["project"]:
        tm = TimeMap.from_source(kinds["project"][0], None, bpm)
        src["kind"] = "rpp" if kinds["project"][0].suffix.lower() == ".rpp" else "ardour"
        src["path"] = str(kinds["project"][0].resolve())
    elif audio_paths:
        beat_path, how = beat_source(audio_paths, workdir)
        if how:
            note(how)
        tm, grid = audio_grid(beat_path, fe, bpb, bpm, p, note)
    else:
        raise CreateError("no bar lines to work on: give a recording, a Live set, a MIDI file, or --typed with --bpm")
    for n in tm.notes:
        note(n)
    n_bars = bars_in_audio(tm, dur) if dur else 0
    if midi_notes:
        last = max(e for _, e, _, _ in midi_notes)
        n_mid = 0
        while tm.bar_beat(n_mid + 1) < last - 1e-6 and n_mid < 3000:
            n_mid += 1
        n_bars = max(n_bars, n_mid)
    if tm.kind == "bars" and tm.n_bars:
        n_bars = min(n_bars, tm.n_bars) if n_bars else tm.n_bars
    return sheet_from_timemap(name, tm, n_bars, src, p["key"] or None), grid


# ================================================================ main
def build_parser():
    ap = out.parser("chords", __doc__, PARAMS, PRESETS, takes=1)
    ap.add_argument("sources", nargs="*", metavar="SOURCE",
                    help="a recording (or the stems of one, or a folder of stems), a Live set (.als), a MIDI file, a REAPER project or a "
                         "HypnoMix Studio session, or a lead sheet (sheet.json) to fill or correct")
    ap.add_argument("--typed", default=None, metavar="CHART", help="a chord chart you typed, like '| Am | F | C | G |' or 'Am F C G'")
    ap.add_argument("--typed-start", type=int, default=1, metavar="BAR", help="the bar the first typed bar goes on (default 1)")
    ap.add_argument("--cycle", action="store_true", help="repeat the typed chart to fill the rest of the song")
    ap.add_argument("--set", dest="sets", action="append", default=[], metavar="BAR[.BEAT]: CHORD",
                    help="a correction, like '5: Am' or '6.3: F/C' (may be given many times)")
    ap.add_argument("--replace", action="store_true",
                    help="read every bar of an existing lead sheet again, not only the bars with no chord")
    ap.add_argument("--approve", action="store_true", help="mark the new lead sheet approved (you have looked at every chord)")
    ap.add_argument("--name", default=None, metavar="TEXT", help="the song's name for a new lead sheet (default: the file's name)")
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    p = P.resolve(a, PARAMS, PRESETS)
    if not (a.sources or a.typed or a.sets or a.sheet):
        raise CreateError("nothing to read: give a recording, a Live set, a MIDI file, a lead sheet, or a chord chart with --typed")
    kinds = _classify(a.sources)
    if len(kinds["sheet"]) > 1:
        raise CreateError("give only one lead sheet")
    if kinds["sheet"] and a.sheet:
        raise CreateError("a lead sheet is given twice: once as a file and once with --sheet")
    if kinds["sheet"]:
        a.sheet = str(kinds["sheet"][0])
    run = out.Run.from_args("chords", a, p)
    run._lock_used = True        # here --lock keeps the chords of the lead sheet that was given, not bars of an earlier take
    note = run.warn
    for w in p.clipped:
        note(w)

    sheet, made_new = None, False
    if a.sheet:
        loaded = S.load(Path(a.sheet).expanduser())
        run.use_sheet(loaded)
        run.check_bars(run.lock)
        sheet = json.loads(json.dumps(loaded))
    midi_notes, tm_mid = [], None
    for mp in kinds["midi"]:
        nn, tm_file = _midi_from_file(mp)
        midi_notes += nn
        tm_mid = tm_mid or tm_file
    for sp in kinds["set"]:
        midi_notes += _midi_from_set(sp, note)
    audio_paths = kinds["audio"]
    have_evidence = bool(audio_paths or midi_notes)
    if kinds["set"] and not midi_notes and not audio_paths and sheet is None:
        raise CreateError(f"'{kinds['set'][0].name}' has no MIDI notes on unmuted tracks (drum racks are left out), so there is no "
                          f"chord to read: give the recording too, like: hypnomix chords {kinds['set'][0].name} MIX.wav")
    if sheet is None and kinds["project"] and not midi_notes and not audio_paths:
        nm = kinds["project"][0].name
        raise CreateError(f"'{nm}' gives a tempo but no recording or MIDI notes to read the chords from, and no length to count bars "
                          f"over: give the recording too, like: hypnomix chords {nm} MIX.wav")
    y = fe = None
    if audio_paths:
        y = load_mono(audio_paths, note)
        fe = audio_frontend(y, p["tuning"])
    grid = None
    if sheet is None:
        if run.lock:
            raise CreateError("--lock keeps bars of the lead sheet you give (a sheet.json); there is none to keep bars from")
        with tempfile.TemporaryDirectory(prefix="hypnomix-chords-") as wd:
            sheet, grid = _make_sheet(a, p, kinds, midi_notes, tm_mid, note, fe, wd)
        made_new = True
    elif kinds["project"] or kinds["set"] or kinds["midi"] or audio_paths:
        note("the bar lines and tempo come from your lead sheet, not from the other files")
    n_bars = len(sheet["bars"])
    had = {b["n"] for b in sheet["bars"] if any(c["root_pc"] is not None for c in b["chords"])}
    if not made_new and not have_evidence and not a.typed and not a.sets and not had:
        raise CreateError(S.NO_CHORDS_MESSAGE[0].upper() + S.NO_CHORDS_MESSAGE[1:] + " (give the recording, or --typed)")

    covered = []
    if a.typed:
        was_typed_only = made_new and sheet["source"].get("kind") == "new"
        if not was_typed_only:
            covered, n_typed = apply_typed(sheet, a.typed, a.typed_start, a.cycle)
            if n_typed > n_bars - a.typed_start + 1:
                note(f"the typed chart has {n_typed} bars but the song has {n_bars - a.typed_start + 1} from bar {a.typed_start}: "
                     f"the extra bars were not used")
            if covered and len(covered) < n_bars and have_evidence:
                note(f"the typed chart covers bars {covered[0]}-{covered[-1]}; the other bars are read from the recording")
        else:
            covered = list(range(1, n_bars + 1))
    keep = set(covered) | (set(run.lock) & had)
    if not made_new and not a.replace:
        keep |= had
    reading, diffs, key_qs = None, [], []
    if have_evidence:
        reading = read_chords(sheet, p, y, midi_notes, p["key"], fe)
        for bn in range(1, n_bars + 1):
            if bn not in keep:
                sheet["bars"][bn - 1]["chords"] = reading_chords(reading, bn)
                if grid and grid["doubtful"]:                        # bars that may be in the wrong place cannot be as sure as they look
                    for c in sheet["bars"][bn - 1]["chords"]:
                        c["conf"] = round(c["conf"] * (0.5 + 0.5 * grid["sure"]), 3)
        if (made_new or not any(b["key"].get("conf", 0) > 0 for b in sheet["bars"])) and reading.any_chord:
            for b, k in zip(sheet["bars"], reading.keys):
                b["key"] = {kk: vv for kk, vv in k.items() if kk != "alt"}
            key_qs = _key_questions(reading)
        diffs = disagreements(sheet, reading, keep)
    changed = apply_sets(sheet, a.sets) if a.sets else []

    rows = table_rows(sheet, p["sure"])
    qs, more = questions_for(rows)
    kept_q = [q for q in sheet.get("questions", []) if not str(q.get("text", "") if isinstance(q, dict) else q).startswith("chords:")]
    sheet["questions"] = ([{"text": "chords: " + _grid_question(grid), "bars": [1]}] if grid and grid["doubtful"] else []) \
        + kept_q + key_qs + [{"text": q["text"], "bars": q["bars"]} for q in qs]
    if more:
        sheet["questions"].append({"text": f"chords: and {more} more chords under {p['sure']:.0%} sure (see chords.txt)", "bars": []})
    read_any = reading is not None and any(bn not in keep for bn in range(1, n_bars + 1))
    if a.approve:
        sheet["approved"] = True
    elif read_any:
        sheet["approved"] = False
    elif made_new and covered and len(covered) == n_bars:
        sheet["approved"] = True                    # every chord was typed by the person: they are the authority

    run.title(str(sheet.get("name", "Untitled")))
    _report(run, sheet, rows, qs, more, reading, p, covered, diffs, changed, grid)
    run.write_json("sheet.json", sheet, bars=n_bars, chords=len(rows))        # without --out these only record what would be written
    run.write_text("chords.txt", "\n".join(_chords_txt(sheet, rows, qs, p, grid)) + "\n", rows=len(rows), encoding="utf-8")
    run.write_json("chords.json", {"chords": rows, "questions": qs, "tuning_cents": reading.tuning_cents if reading else None,
                                   "settings": dict(p)}, rows=len(rows))
    extra = {"chords": rows, "questions": qs, "bars": n_bars, "new_sheet": made_new,
             "tuning_cents": reading.tuning_cents if reading else None, "approved": bool(sheet.get("approved")),
             "disagreements": [{"bar": d[0], "beat": d[1], "have": d[2], "heard": d[3], "conf": d[4]} for d in diffs],
             "bar_lines": {"doubtful": bool(grid and grid["doubtful"]), "sure": round(grid["sure"], 3) if grid else None,
                           "why": grid["why"] if grid else ""}}
    if run.json:
        extra["sheet"] = sheet
    return run.finish(extra)


def _chords_txt(sheet, rows, qs, p, grid=None):
    lines = [f"{sheet.get('name', 'Untitled')}: chords read by hypnomix chords", ""]
    if grid and grid["doubtful"]:
        lines += ["Check the bar lines first:", "  " + _grid_question(grid), ""]
    if qs:
        lines.append("Questions (least sure first):")
        lines += [f"  {q['text'][len('chords: '):]}" for q in qs]
        lines.append("")
    lines.append("Chords")
    lines += format_table(rows)
    return lines


def _key_questions(reading):
    """A question for each stretch of the song whose key is one of a relative pair (C major or A minor): the notes cannot say."""
    qs, b = [], 0
    ks = reading.keys
    while b < len(ks):
        e = b
        while e + 1 < len(ks) and ks[e + 1]["name"] == ks[b]["name"] and ks[e + 1].get("alt") == ks[b].get("alt"):
            e += 1
        if ks[b].get("alt"):
            qs.append({"text": f"chords: key: {ks[b]['name']} or {ks[b]['alt']}? (the notes of the two are the same; "
                               f"the chords settle it only a little)", "bars": [b + 1]})
        b = e + 1
    return qs


def _grid_question(grid):
    return ("are the bar lines right? " + grid["why"] + ". Check that bar 1 and the next few start where you hear the bars start; "
            "if not, give the tempo with --bpm (or your lead sheet with --sheet). Until they are right the chords below may sit in "
            "the wrong bars")


def _report(run, sheet, rows, qs, more, reading, p, covered, diffs, changed, grid=None):
    n = len(sheet["bars"])
    if grid and grid["doubtful"]:
        run.say("CHECK THE BAR LINES FIRST: " + grid["why"] + ".")
        run.say("  The chords are only as good as the bars they sit in: check that bar 1 and the next few start where you hear them start.")
        run.say("  If not, give the tempo with --bpm, or your lead sheet with --sheet. The sure-percentages below were lowered for this.")
        run.say("")
    if reading is not None:
        mids = sum(1 for s in reading.source if s == "midi")
        how = "from MIDI notes" if mids == len(reading.source) else "from audio and MIDI notes" if mids else "from the recording"
        every = {"bar": "bar", "beat": "beat", "half": "half bar"}[p["resolution"]]
        names = [k["name"] for k in reading.keys]
        top = max(set(names), key=names.count)
        k_conf = float(np.mean([k["conf"] for k in reading.keys if k["name"] == top]))
        alt = next((k["alt"] for k in reading.keys if k["name"] == top and k.get("alt")), "")
        n_keys = len(set(names))
        kn = f"; key {top}" + (f" (or {alt})" if alt else "") + f" ({k_conf:.0%} sure)" + (f", moving through {n_keys} keys" if n_keys > 1 else "") if reading.any_chord else ""
        run.say(f"Read {n} bar{'s' if n != 1 else ''} {how}, a chord change at most every {every}{kn}" +
                ("" if reading.any_chord else ": no chord was heard (silence or noise), so there is no key to name"))
        if mids < len(reading.source):
            run.say(f"tuning {reading.tuning_cents:+.0f} cents from A=440" + ("" if p["tuning"] else " (not followed: --no-tuning)"))
    else:
        run.say(f"{n} bar{'s' if n != 1 else ''}, chords from the lead sheet")
    have, none, total = S.chord_stats(sheet)
    run.say(f"{have} of {total} bars hold a chord" + (f"; {none} hold none" if none else ""))
    if covered:
        run.say(f"your typed chart is on bars {covered[0]}-{covered[-1]}")
    if changed:
        run.say(f"you corrected bar{'s' if len(changed) != 1 else ''} " + ", ".join(str(b) for b in changed[:12]) + (" ..." if len(changed) > 12 else ""))
    if diffs:
        run.say("")
        run.say(f"Where the chords you gave differ from the recording ({len(diffs)}; yours were kept):")
        for bn, beat, have_l, heard, conf in diffs[:12]:
            run.say(f"  bar {bn} beat {_beat_text(beat)}: you have {have_l}, the recording sounds like {heard} ({conf:.0%} sure)")
        if len(diffs) > 12:
            run.say(f"  ... and {len(diffs) - 12} more")
    if qs:
        run.say("")
        run.say(f"Questions: {len(qs) + more} chord{'s' if len(qs) + more != 1 else ''} under {p['sure']:.0%} sure, least sure first")
        for q in qs:
            run.say("  " + q["text"][len("chords: "):])
        if more:
            run.say(f"  ... and {more} more (see the table)")
    run.say("")
    run.say("Chords")
    for l in format_table(rows):
        run.say(l)
    if reading is not None:
        run.say("")
        run.say("This is a first draft: about 80 percent of major and minor chords is the most that published methods reach on real mixes,")
        run.say("and this reader has not been measured on real recordings. Nothing was judged by ear. Correct the table, then approve it.")
    if not sheet.get("approved"):
        run.say("The lead sheet is NOT approved: other Workshop tools stop at chords they were unsure of until you approve it (--approve).")
