"""HypnoDAW: the global Chord Track (backend).

A song's chord progression as plain data, one dict per chord:

    {"id": "c1a2b3c4", "start_beat": 0.0, "duration_beats": 4.0, "root": "A", "quality": "min",
     "bass": None, "label": "Am", "notes": [57, 60, 64]}

`notes` are MIDI numbers of the chord in close position around middle C (what the Chord Track lane shows and
auditions); a slash chord's `bass` is a note name ("E" in "Am/E").

What it does:
  - chord theory: parse a label ("F#m7/C#"), spell one, its notes, inversions, and a voice-leading optimiser
    that moves each voice as little as possible from chord to chord;
  - 12 genre starter progressions, put in the song's key (a minor-mode starter in a major key uses the
    relative minor, so it stays in the key);
  - detect_chords_from_audio: chords read from a mix or an instrument stem, on the song's beat grid, from the
    same chroma HypnoMix's tune step uses (hypnomix.studio.chords);
  - export_chords_to_midi_notes / write_midi: the Chord Track as a MIDI clip for any synth or piano track;
  - save / load: kept with the session (<session folder>/hypnomix/chord-track.json), written atomically.

Pure Python + numpy (librosa only for detection). Mounted on the Studio server by get_routes() (wired in server.py).
"""
from __future__ import annotations

import hashlib
import math
import re
import struct
from itertools import permutations
from pathlib import Path


class _LazyNumpy:
    """numpy, imported on first use: server.py mounts this module's routes and its start-up must not pull numpy in
    (tests/test_python_startup_budget.py)."""

    def __getattr__(self, name):
        import numpy
        return getattr(numpy, name)


np = _LazyNumpy()


SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
PC = {"C": 0, "B#": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4, "FB": 4, "E#": 5, "F": 5, "F#": 6,
      "GB": 6, "G": 7, "G#": 8, "AB": 8, "A": 9, "A#": 10, "BB": 10, "B": 11, "CB": 11}

# quality -> (intervals above the root, label suffix)
QUALITIES = {
    "maj": ((0, 4, 7), ""),
    "min": ((0, 3, 7), "m"),
    "7": ((0, 4, 7, 10), "7"),
    "maj7": ((0, 4, 7, 11), "maj7"),
    "m7": ((0, 3, 7, 10), "m7"),
    "sus2": ((0, 2, 7), "sus2"),
    "sus4": ((0, 5, 7), "sus4"),
    "dim": ((0, 3, 6), "dim"),
    "aug": ((0, 4, 8), "aug"),
    "add9": ((0, 4, 7, 14), "add9"),
    "5": ((0, 7), "5"),
    "dim7": ((0, 3, 6, 9), "dim7"),
    "m7b5": ((0, 3, 6, 10), "m7b5"),
}
# spellings people type -> quality (longest first when parsing)
_SUFFIX = {
    "": "maj", "maj": "maj", "M": "maj", "major": "maj",
    "m": "min", "min": "min", "-": "min", "minor": "min",
    "7": "7", "dom7": "7",
    "maj7": "maj7", "M7": "maj7", "Δ": "maj7", "Δ7": "maj7",
    "m7": "m7", "min7": "m7", "-7": "m7",
    "sus2": "sus2", "sus4": "sus4", "sus": "sus4",
    "dim": "dim", "°": "dim", "o": "dim",
    "aug": "aug", "+": "aug",
    "add9": "add9", "add2": "add9",
    "5": "5", "power": "5",
    "dim7": "dim7", "°7": "dim7", "o7": "dim7",
    "m7b5": "m7b5", "ø": "m7b5", "ø7": "m7b5",
}
_FLAT_KEYS = {"F", "Bb", "Eb", "Ab", "Db", "Gb", "Cb"}           # major keys spelled with flats
_FLAT_MINOR = {"D", "G", "C", "F", "Bb", "Eb", "Ab"}             # minor keys spelled with flats


MAX_START_BEAT = 1_000_000.0     # far past any song; keeps a typed or damaged number from becoming an endless clip
MAX_CHORD_BEATS = 100_000.0


def _real(value, what):
    """`value` as a finite float; ValueError (never OverflowError, never NaN / infinity) for anything else."""
    if isinstance(value, bool):
        raise ValueError(f"{what} must be a number")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{what} must be a number") from None
    if not math.isfinite(v):
        raise ValueError(f"{what} must be a real number")
    return v


def _whole(value, what):
    """`value` as an int; ValueError for text, NaN, infinity or a number too large to count with."""
    v = _real(value, what)
    if abs(v) > 1e9:
        raise ValueError(f"{what} is out of range")
    return int(v)


# ------------------------------------------------------------------ names and keys
def pitch_class(name):
    """'F#' / 'Gb' / 'bb' -> 0..11; ValueError for anything else."""
    s = str(name or "").strip()
    if not s:
        raise ValueError("empty note name")
    k = (s[0].upper() + s[1:].replace("♯", "#").replace("♭", "b")).upper()
    if k not in PC:
        raise ValueError(f"not a note name: {name!r}")
    return PC[k]


def note_name(pc, flats=False):
    return (FLAT if flats else SHARP)[int(pc) % 12]


def midi_name(m, flats=False):
    m = int(m)
    return f"{note_name(m, flats)}{m // 12 - 1}"


def parse_key(key):
    """'A minor', 'Am', 'C#', 'Eb major', 'f# min' -> (tonic pc, 'major' | 'minor'). None/'' -> (0, 'major')."""
    s = str(key or "").strip()
    if not s:
        return 0, "major"
    m = re.match(r"^\s*([A-Ga-g])([#b♯♭]?)\s*(.*)$", s)
    if not m:
        raise ValueError(f"not a key: {key!r}")
    tonic = pitch_class(m.group(1) + m.group(2))
    rest = m.group(3).strip().lower()
    if rest in ("", "maj", "major", "ionian", "M"):
        return tonic, "major"
    if rest in ("m", "min", "minor", "aeolian", "-"):
        return tonic, "minor"
    raise ValueError(f"not a key: {key!r} (say e.g. 'A minor' or 'C major')")


def key_uses_flats(key):
    tonic, mode = parse_key(key)
    name = FLAT[tonic]
    return name in (_FLAT_MINOR if mode == "minor" else _FLAT_KEYS) or "b" in str(key or "").strip()[1:2]


def scale_pcs(key):
    tonic, mode = parse_key(key)
    steps = (0, 2, 4, 5, 7, 9, 11) if mode == "major" else (0, 2, 3, 5, 7, 8, 10)
    return [(tonic + s) % 12 for s in steps]


def parse_chord(label):
    """'F#m7/C#' -> {"root": "F#", "quality": "m7", "bass": "C#"}; 'N' / 'N.C.' -> None (no chord)."""
    s = str(label or "").strip()
    if s.upper() in ("N", "NC", "N.C.", "-", ""):
        return None
    main, _, bass = s.partition("/")
    m = re.match(r"^([A-Ga-g])([#b♯♭]?)(.*)$", main.strip())
    if not m:
        raise ValueError(f"not a chord: {label!r}")
    root = m.group(1).upper() + m.group(2).replace("♯", "#").replace("♭", "b")
    suffix = m.group(3).strip()
    if suffix not in _SUFFIX and suffix.lower() in _SUFFIX:
        suffix = suffix.lower()
    if suffix not in _SUFFIX:
        raise ValueError(f"unknown chord quality {suffix!r} in {label!r}")
    pitch_class(root)
    bass = bass.strip().replace("♯", "#").replace("♭", "b")        # "Am/ " has no bass (it was an IndexError)
    if bass:
        bass = bass[0].upper() + bass[1:]
        pitch_class(bass)
    return {"root": root, "quality": _SUFFIX[suffix], "bass": bass or None}


def chord_label(root, quality, bass=None):
    if quality not in QUALITIES:
        raise ValueError(f"unknown chord quality {quality!r}")
    return f"{root}{QUALITIES[quality][1]}" + (f"/{bass}" if bass else "")


def chord_pcs(root, quality):
    """Pitch classes of a chord, root first."""
    r = pitch_class(root)
    out = []
    for iv in QUALITIES[quality][0]:
        pc = (r + iv) % 12
        if pc not in out:
            out.append(pc)
    return out


def chord_notes(root, quality, bass=None, inversion=0, octave=4):
    """Close-position MIDI notes of a chord, root in `octave` (4 = middle C's octave), turned `inversion` times
    (the lowest note goes up an octave each time). A slash bass is added below, under the chord."""
    base = 12 * (octave + 1) + pitch_class(root)
    notes = [base + iv for iv in QUALITIES[quality][0]]
    for _ in range(int(inversion) % max(1, len(notes))):
        notes = sorted(notes[1:] + [notes[0] + 12])
    if bass:
        b = pitch_class(bass)
        low = notes[0] - ((notes[0] - b) % 12 or 12)
        notes = [low] + notes
    return sorted(notes)


# ------------------------------------------------------------------ voice leading
def _candidates(pcs, low=52, high=79):
    """Every close or open voicing of the pitch classes (one note each) inside [low, high]."""
    n = len(pcs)
    out = set()
    for order in permutations(pcs):
        for start in range(low, low + 12):
            if start % 12 != order[0]:
                continue
            v = [start]
            for pc in order[1:]:
                nxt = v[-1] + ((pc - v[-1]) % 12 or 12)
                v.append(nxt)
            if v[-1] <= high and v[-1] - v[0] <= 19:
                out.add(tuple(v))
    if not out:                                     # range too tight: plain root position around middle C
        out.add(tuple(sorted(60 + ((pc - 60) % 12) for pc in pcs)))
    return [list(v) for v in out]


def _movement(a, b):
    """Total semitones the voices travel from voicing a to voicing b (sorted voices matched in order; a voice
    added or dropped counts from/to its nearest neighbour)."""
    a, b = sorted(a), sorted(b)
    if len(a) == len(b):
        return sum(abs(x - y) for x, y in zip(a, b))
    small, big = (a, b) if len(a) < len(b) else (b, a)
    return sum(min(abs(x - y) for y in small) for x in big)


def voice_lead(prev, root, quality, low=52, high=79):
    """The voicing of a chord (upper voices, no bass) closest to `prev` (list of MIDI notes). With no `prev`, the
    voicing nearest a middle-C centre. Ties go to the more compact voicing."""
    pcs = chord_pcs(root, quality)
    cands = _candidates(pcs, low, high)
    if not prev:
        return min(cands, key=lambda v: (abs(np.mean(v) - 64), v[-1] - v[0], v))
    return min(cands, key=lambda v: (_movement(prev, v), v[-1] - v[0], v))


def voice_progression(chords, voicing="smooth", bass=True):
    """[(chord dict, [MIDI notes])] for a progression. voicing: "smooth" (voice-led upper voices, bass below),
    "close" (root position, octave 4), "root" (close + a root/slash bass an octave down)."""
    out, prev = [], None
    for c in chords:
        if voicing == "smooth":
            upper = voice_lead(prev, c["root"], c["quality"])
            prev = upper
            notes = list(upper)
            if bass:
                b = pitch_class(c.get("bass") or c["root"])
                notes = [36 + ((b - 36) % 12)] + notes             # bass in C2..B2
        elif voicing == "close":
            notes = chord_notes(c["root"], c["quality"], c.get("bass"))
        elif voicing == "root":
            notes = chord_notes(c["root"], c["quality"])
            b = pitch_class(c.get("bass") or c["root"])
            notes = [36 + ((b - 36) % 12)] + notes
        elif voicing == "open":
            notes = open_voicing(c["root"], c["quality"], c.get("bass"))
        else:
            raise ValueError("voicing must be smooth, close, root or open")
        out.append((c, sorted(set(notes))))
    return out


def open_voicing(root, quality, bass=None):
    """A spread voicing: the bass note low, the fifth an octave above it, the other chord tones stacked above
    with room between them (about two octaves wide)."""
    pcs = chord_pcs(root, quality)
    b = pitch_class(bass or root)
    low = 36 + ((b - 36) % 12)
    notes = [low]
    lower = [pc for pc in pcs[2:3] if pc != b]
    upper = [pc for pc in pcs[1:2] + pcs[3:] if pc != b]
    if b != pcs[0]:
        upper.insert(0, pcs[0])                     # a slash chord keeps its own root above the bass
    prev = low
    if lower:
        prev = low + 12 + ((lower[0] - low) % 12)
        notes.append(prev)
    for pc in upper:
        n = prev + 3 + ((pc - prev - 3) % 12)
        notes.append(n)
        prev = n
    return notes


# ------------------------------------------------------------------ the data model
def _chord_id(start_beat, label, n=0):
    return hashlib.sha1(f"{start_beat:.4f}|{label}|{n}".encode()).hexdigest()[:8]


def make_chord(start_beat, duration_beats, root, quality="maj", bass=None, flats=None, id=None):
    """One chord of the Chord Track (see the module docstring). Spelling follows `flats` when given."""
    if duration_beats is None:
        raise ValueError("a chord needs a duration above 0 beats")
    start_beat, duration_beats = _real(start_beat, "a chord's start"), _real(duration_beats, "a chord's duration")
    if duration_beats <= 0:
        raise ValueError("a chord needs a duration above 0 beats")
    if start_beat < 0:
        raise ValueError("a chord cannot start before beat 0")
    if start_beat > MAX_START_BEAT or duration_beats > MAX_CHORD_BEATS:
        raise ValueError("that chord is too far along or too long for a song")
    if not isinstance(quality, str) or quality not in QUALITIES:
        raise ValueError(f"unknown chord quality {quality!r}")
    if not isinstance(root, str) or (bass is not None and not isinstance(bass, str)):
        raise ValueError("a chord's root and bass must be note names")
    root = root.strip().replace("♯", "#").replace("♭", "b")
    root = root[:1].upper() + root[1:].lower()
    pitch_class(root)
    if bass and bass.strip():
        bass = bass.strip().replace("♯", "#").replace("♭", "b")
        bass = bass[:1].upper() + bass[1:].lower()
        pitch_class(bass)
    else:
        bass = None
    if flats is not None:
        root = note_name(pitch_class(root), flats)
        bass = note_name(pitch_class(bass), flats) if bass else None
    label = chord_label(root, quality, bass)
    duration_beats = max(round(duration_beats, 4), 0.0001)             # never rounded away to a chord of no length
    return {"id": id or _chord_id(start_beat, label), "start_beat": round(start_beat, 4),
            "duration_beats": duration_beats, "root": root, "quality": quality, "bass": bass or None,
            "label": label, "notes": chord_notes(root, quality, bass)}


def chord_from_label(start_beat, duration_beats, label, id=None):
    p = parse_chord(label)
    if p is None:
        raise ValueError("no chord (N.C.) is a gap in the Chord Track, not a chord")
    return make_chord(start_beat, duration_beats, p["root"], p["quality"], p["bass"], id=id)


def normalize(chords):
    """Check and tidy a progression: every chord rebuilt from its root/quality/bass (or its label), sorted by
    start, unique ids, no overlaps. -> new list. ValueError says what is wrong."""
    out = []
    for n, c in enumerate(chords or []):
        if not isinstance(c, dict):
            raise ValueError(f"chord {n}: must be an object")
        if "root" in c and "quality" in c:
            ch = make_chord(c.get("start_beat", 0), c.get("duration_beats", 4), c["root"], c["quality"], c.get("bass"),
                            id=c.get("id"))
        elif c.get("label"):
            ch = chord_from_label(c.get("start_beat", 0), c.get("duration_beats", 4), c["label"], id=c.get("id"))
        else:
            raise ValueError(f"chord {n}: needs root and quality, or a label")
        out.append(ch)
    out.sort(key=lambda c: c["start_beat"])
    seen = set()
    for k, c in enumerate(out):
        if not re.match(r"^[A-Za-z0-9_-]{1,64}$", str(c["id"])):
            raise ValueError(f"chord at beat {c['start_beat']}: id must be letters, digits, - or _")
        if c["id"] in seen:
            c["id"] = _chord_id(c["start_beat"], c["label"], k)
        seen.add(c["id"])
        if k and out[k - 1]["start_beat"] + out[k - 1]["duration_beats"] > c["start_beat"] + 1e-6:
            raise ValueError(f"chords overlap at beat {c['start_beat']}: {out[k - 1]['label']} and {c['label']}")
    return out


def transpose(chords, semitones, flats=None):
    out = []
    for c in normalize(chords):
        root = note_name(pitch_class(c["root"]) + semitones, bool(flats))
        bass = note_name(pitch_class(c["bass"]) + semitones, bool(flats)) if c.get("bass") else None
        out.append(make_chord(c["start_beat"], c["duration_beats"], root, c["quality"], bass, id=c["id"]))
    return out


# ------------------------------------------------------------------ genre starters
# Roman numerals over the tonic's MAJOR scale, with b/# for borrowed degrees (minor-mode songs read i bVI bIII bVII).
# mode: the mode the starter is written in; it is put in the song's key (or its relative, see starter_progression).
GENRES = {
    "pop-ballad": {"name": "Pop / Ballad", "mode": "major", "bpm": 76,
                   "chords": [("I", "maj"), ("V", "maj"), ("vi", "min"), ("IV", "maj")]},
    "uplifting-trance": {"name": "Uplifting Trance", "mode": "minor", "bpm": 138,
                         "chords": [("i", "min"), ("bVI", "maj"), ("bIII", "maj"), ("bVII", "maj")]},
    "house-edm": {"name": "House / EDM", "mode": "minor", "bpm": 124,
                  "chords": [("i", "m7"), ("iv", "m7"), ("bVII", "7"), ("bIII", "maj7")]},
    "lofi-chill": {"name": "Lo-Fi Chill", "mode": "major", "bpm": 82,
                   "chords": [("ii", "m7"), ("V", "7"), ("I", "maj7"), ("vi", "m7")]},
    "synthwave": {"name": "Synthwave", "mode": "minor", "bpm": 100,
                  "chords": [("i", "min"), ("bVII", "maj"), ("bVI", "maj"), ("bVII", "maj")]},
    "rock-indie": {"name": "Rock / Indie", "mode": "major", "bpm": 120,
                   "chords": [("I", "maj"), ("bVII", "maj"), ("IV", "maj"), ("I", "maj")]},
    "neo-soul": {"name": "Neo-Soul", "mode": "major", "bpm": 88,
                 "chords": [("IV", "maj7"), ("iii", "m7"), ("ii", "m7"), ("I", "maj7")]},
    "cinematic-minor": {"name": "Cinematic Minor", "mode": "minor", "bpm": 90,
                        "chords": [("i", "min"), ("iv", "min"), ("bVI", "maj"), ("V", "maj")]},
    "country": {"name": "Country", "mode": "major", "bpm": 110,
                "chords": [("I", "maj"), ("IV", "maj"), ("V", "maj"), ("I", "maj")]},
    "dark-techno": {"name": "Dark Techno", "mode": "minor", "bpm": 130,
                    "chords": [("i", "5"), ("bII", "maj"), ("i", "5"), ("bVII", "sus4")]},
    "acoustic-folk": {"name": "Acoustic Folk", "mode": "major", "bpm": 96,
                      "chords": [("I", "maj"), ("IV", "add9"), ("vi", "min"), ("V", "sus4")]},
    "rnb": {"name": "R&B", "mode": "major", "bpm": 92,
            "chords": [("I", "maj7"), ("vi", "m7"), ("ii", "m7"), ("V", "7")]},
}
_ROMAN = {"I": 0, "II": 2, "III": 4, "IV": 5, "V": 7, "VI": 9, "VII": 11}


def degree_semitones(roman):
    m = re.match(r"^([b#]?)([ivIV]+)$", roman)
    if not m or m.group(2).upper() not in _ROMAN:
        raise ValueError(f"not a degree: {roman!r}")
    return (_ROMAN[m.group(2).upper()] + {"b": -1, "#": 1, "": 0}[m.group(1)]) % 12


def genres():
    """[{id, name, mode, bpm, numerals}] for the starter menu."""
    def numeral(r, q):
        if q in ("maj", "min"):
            return r
        suffix = QUALITIES[q][1]
        return r + (suffix[1:] if r.lstrip("b#").islower() and suffix.startswith("m") and suffix != "maj7" else suffix)
    return [{"id": g, "name": v["name"], "mode": v["mode"], "bpm": v["bpm"],
             "numerals": [numeral(r, q) for r, q in v["chords"]]}
            for g, v in GENRES.items()]


def starter_progression(genre, key="C major", beats_per_chord=4, start_beat=0.0, repeats=1):
    """A genre starter in the song's key -> (chords, info). A minor-mode starter in a major key is played in the
    relative minor (and the other way round), so every chord stays in the song's key signature."""
    if not isinstance(genre, str) or genre not in GENRES:
        raise ValueError(f"unknown genre {genre!r}; one of {', '.join(GENRES)}")
    beats_per_chord, start_beat = _real(beats_per_chord, "beats per chord"), _real(start_beat, "the start beat")
    repeats = _whole(repeats, "repeats")
    if not 0.25 <= beats_per_chord <= 64:
        raise ValueError("beats per chord must be from 0.25 to 64")
    if not 1 <= repeats <= 64:
        raise ValueError("repeats must be from 1 to 64")
    g = GENRES[genre]
    tonic, mode = parse_key(key)
    if g["mode"] == "minor" and mode == "major":
        tonic = (tonic + 9) % 12
    elif g["mode"] == "major" and mode == "minor":
        tonic = (tonic + 3) % 12
    flats = key_uses_flats(key)
    chords, beat = [], start_beat
    for _ in range(repeats):
        for roman, quality in g["chords"]:
            root = note_name(tonic + degree_semitones(roman), flats)
            ch = make_chord(beat, beats_per_chord, root, quality)
            ch["id"] = _chord_id(beat, ch["label"], len(chords))
            ch["numeral"] = roman
            chords.append(ch)
            beat += beats_per_chord
    info = {"genre": genre, "name": g["name"], "key": key, "played_in": f"{note_name(tonic, flats)} {g['mode']}",
            "bpm": g["bpm"]}
    return chords, info


# ------------------------------------------------------------------ chords from audio
_DETECT_QUALITIES = ("maj", "min", "7", "maj7", "m7", "sus2", "sus4", "dim", "aug", "5")
_COMPLEXITY = {"maj": 0.0, "min": 0.0, "5": 0.04, "7": 0.035, "maj7": 0.035, "m7": 0.035, "sus2": 0.05,
               "sus4": 0.05, "dim": 0.06, "aug": 0.08}


_TEMPLATES = None


def _templates():
    """The 120 chord shapes a chroma frame is matched against (built once: it was rebuilt for every window)."""
    global _TEMPLATES
    if _TEMPLATES is not None:
        return _TEMPLATES
    out = []
    for q in _DETECT_QUALITIES:
        ivs = sorted({iv % 12 for iv in QUALITIES[q][0]})
        for r in range(12):
            t = np.zeros(12)
            for iv in ivs:
                t[(r + iv) % 12] = 1.0
            t[r] += 0.25                                       # the root counts a little more
            out.append((r, q, t / np.linalg.norm(t)))
    _TEMPLATES = out
    return out


def match_chroma(c, flats=False):
    """One 12-bin chroma vector -> (root name, quality, score 0..1); simpler chords win near-ties."""
    c = np.asarray(c, float)
    if c.max() <= 1e-9:
        return None
    v = c / np.linalg.norm(c)
    best = None
    for r, q, t in _templates():
        s = float(v @ t) - _COMPLEXITY[q]
        if best is None or s > best[2]:
            best = (note_name(r, flats), q, s)
    return best


def chroma_of(wav_path):
    """12 x N chroma on hypnomix.studio.chords' grid (silent frames zero)."""
    from hypnomix.studio import chords as CH
    return CH.chroma(wav_path), CH.HOP_S


def detect_chords_from_audio(wav_path, bpm, beats_per_chord=2, beats_per_bar=4, offset_s=0.0, key=None,
                             min_score=0.55, merge=True, edges=None):
    """Chords of a recording on the song's beat grid -> list of chord dicts (each with a `confidence`).

    One chord per `beats_per_chord` beats (2 = half a bar, how the tune step reads harmony), starting at
    `offset_s` (where beat 0 falls in the file). Silent or unclear windows are left out (a gap in the track).
    Equal neighbours are merged when `merge`. `edges` (beats at `bpm`, rising) gives the windows instead: the bars and
    half bars of a song whose tempo changes, or of one that is not in 4/4, are not all as long as each other."""
    # every number is checked before the loop below: a tempo of 0 or infinity, or 0 beats per chord, made a window of
    # no length (the loop never ended), and a start far before the file walked millions of empty windows
    bpm, beats_per_chord = _real(bpm, "bpm"), _real(beats_per_chord, "beats per chord")
    offset_s, min_score = _real(offset_s, "the offset"), _real(min_score, "the score")
    if not 20 <= bpm <= 400:
        raise ValueError("the tempo must be between 20 and 400 BPM")
    if not 0.25 <= beats_per_chord <= 64:
        raise ValueError("beats per chord must be from 0.25 to 64")
    ch, hop_s = chroma_of(wav_path)
    flats = key_uses_flats(key) if key else False
    spb = 60.0 / bpm
    win = spb * beats_per_chord
    n_frames = ch.shape[1] if getattr(ch, "ndim", 0) == 2 else 0
    total = n_frames * hop_s
    out = []
    for beat, length in _listening_windows(edges, beats_per_chord, spb, offset_s, total):
        t, win = offset_s + beat * spb, length * spb
        k0, k1 = max(0, int(t / hop_s)), min(n_frames, int((t + win) / hop_s))
        sounding = (ch[:, k0:k1].max(0) > 0).mean() if k1 > k0 else 0.0
        if sounding >= 0.5:                         # a mostly silent window is a gap, not the last chord's tail
            m = match_chroma(ch[:, k0:k1].mean(1), flats)
            if m and m[2] >= min_score:
                root, q, score = m
                label = chord_label(root, q)
                if merge and out and out[-1]["label"] == label and abs(out[-1]["start_beat"] + out[-1]["duration_beats"] - beat) < 1e-3:
                    out[-1]["duration_beats"] = round(beat + length - out[-1]["start_beat"], 4)
                    out[-1]["confidence"] = round(min(out[-1]["confidence"], score), 3)
                else:
                    c = make_chord(beat, length, root, q)
                    c["id"] = _chord_id(beat, label, len(out))
                    c["confidence"] = round(score, 3)
                    out.append(c)
    return out


def _listening_windows(edges, beats_per_chord, spb, offset_s, total):
    """(start beat, length in beats) of every window detect_chords_from_audio() listens to, inside the file."""
    if edges is None:
        beat = 0.0
        if offset_s < 0:                             # beat 0 is before the file: start at the first window that reaches it
            beat = math.floor(-offset_s / (spb * beats_per_chord)) * beats_per_chord
        while offset_s + beat * spb < total - 0.25 * beats_per_chord * spb:
            yield beat, beats_per_chord
            beat += beats_per_chord
        return
    if not isinstance(edges, (list, tuple)) or not 2 <= len(edges) <= 50000:
        raise ValueError("the bar lines must be a list of beats")
    at = [_real(e, "a bar line") for e in edges]
    if at[0] < 0 or any(b <= a for a, b in zip(at, at[1:])):
        raise ValueError("the bar lines must be rising beats")
    for a, b in zip(at, at[1:]):
        if offset_s + b * spb > 0 and offset_s + a * spb < total - 0.25 * (b - a) * spb:
            yield a, b - a


# ------------------------------------------------------------------ MIDI export
VOICINGS = ("smooth", "close", "root", "open")
PATTERNS = ("block", "pad", "strum", "arp_up", "arp_updown", "comp")
RATES = {"1/8": 0.5, "1/16": 0.25}
# rhythmic comping figures within a 4-beat bar: (start beat, length in beats)
COMP_STYLES = {
    "pop": [(0, 1.5), (1.5, 1.0), (2.5, 0.5), (3.5, 0.5)],
    "reggae": [(1, 0.5), (3, 0.5)],
    "house": [(0.5, 0.25), (1.5, 0.25), (2.5, 0.25), (3.5, 0.25)],
    "bossa": [(0, 1.5), (1.5, 1.0), (3, 0.5)],
}
STRUM_MS = (10.0, 25.0)       # gap between strummed notes
HUMAN_MS, HUMAN_VEL = 8.0, 6  # humanise: timing +-ms, velocity +-


def _check_options(voicing, pattern, rate, comp_style, octave, velocity):
    if voicing not in VOICINGS:
        raise ValueError("voicing must be one of: " + ", ".join(VOICINGS))
    if pattern not in PATTERNS:
        raise ValueError("pattern must be one of: " + ", ".join(PATTERNS))
    if rate not in RATES:
        raise ValueError("rate must be 1/8 or 1/16")
    if comp_style not in COMP_STYLES:
        raise ValueError("comp_style must be one of: " + ", ".join(COMP_STYLES))
    if isinstance(octave, bool) or not isinstance(octave, int) or not -3 <= octave <= 3:
        raise ValueError("octave must be a whole number from -3 to 3")
    if isinstance(velocity, bool) or not isinstance(velocity, (int, float)) or not 1 <= velocity <= 127:
        raise ValueError("velocity must be a number from 1 to 127")


def arpeggio_order(n, steps, updown=False):
    """The index into n sorted chord notes for each of `steps` arpeggio steps (up, or up then back down)."""
    if n <= 1:
        return [0] * steps
    cycle = list(range(n)) + (list(range(n - 2, 0, -1)) if updown else [])
    return [cycle[i % len(cycle)] for i in range(steps)]


def _pattern_events(pattern, notes, dur, rate, comp_style, rng):
    """[(pitch, offset_beats, length_beats, velocity_scale)] for one chord lasting `dur` beats."""
    notes = sorted(notes)
    if pattern in ("block", "pad"):
        return [(p, 0.0, dur, 1.0) for p in notes]
    if pattern == "strum":
        gap_s = rng.uniform(*STRUM_MS) / 1000.0
        return [(p, i * gap_s, dur, 1.0 - 0.03 * i) for i, p in enumerate(notes)]     # offsets in seconds here
    if pattern in ("arp_up", "arp_updown"):
        step = RATES[rate]
        count = max(1, int(dur / step + 1e-6))
        order = arpeggio_order(len(notes), count, pattern == "arp_updown")
        return [(notes[k], i * step, min(step * 0.95, dur - i * step), 1.0) for i, k in enumerate(order)]
    out = []                                                                          # comp
    bar = 0.0
    while bar < dur - 1e-6:
        for at, ln in COMP_STYLES[comp_style]:
            t = bar + at
            if t < dur - 1e-6:
                out.extend((p, t, min(ln * 0.9, dur - t), 1.0 if at in (0, 1.5, 3) else 0.9) for p in notes)
        bar += 4.0
    return out or [(p, 0.0, dur, 1.0) for p in notes]          # a chord too short for the rhythm is held as a block


def export_chords_to_midi_notes(chords, bpm, voicing="smooth", velocity=90, bass=True, pattern="block", rate="1/8",
                                comp_style="pop", octave=0, humanise=False, seed=None):
    """The Chord Track as notes for a MIDI clip: [{pitch, start_beat, duration_beats, start_s, duration_s,
    velocity, chord_id}], sorted by start then pitch.
    voicing: smooth (voice-led), close, root (root position + bass) or open (spread).
    pattern: block, pad (held for the whole chord, so it joins the next one), strum (notes 10-25 ms apart), arp_up or arp_updown at
    `rate` 1/8 or 1/16, comp (a rhythm from `comp_style`: pop, reggae, house, bossa).
    octave: -3..3 octaves up or down. humanise: tiny random timing (+-8 ms) and velocity (+-6), never quantised;
    `seed` makes it repeatable (by default the same chords give the same result)."""
    import random
    _check_options(voicing, pattern, rate, comp_style, octave, velocity)
    bpm = _real(bpm, "bpm")
    if not 20 <= bpm <= 400:                        # also rejects nan and infinity
        raise ValueError("the tempo must be between 20 and 400 BPM")
    spb = 60.0 / bpm
    vel = int(max(1, min(127, velocity)))
    prog = voice_progression(normalize(chords), voicing, bass)
    rng = random.Random(seed if seed is not None else len(prog) * 7919 + int(bpm))
    out = []
    for i, (c, notes) in enumerate(prog):
        shift = 12 * octave
        notes = [p + shift for p in notes if 0 <= p + shift <= 127]
        dur = c["duration_beats"]
        end = c["start_beat"] + dur
        events = _pattern_events(pattern, notes, dur, rate, comp_style, rng)
        if pattern == "strum":                       # offsets are seconds here: keep the whole strum inside half the chord
            cap = dur * 0.5 * spb
            top = max((e[1] for e in events), default=0.0)
            k = min(1.0, cap / top) if top > 0 else 1.0
            events = [(p, off * k / spb, dur - off * k / spb, vs) for p, off, _, vs in events]
        for p, off, ln, vs in events:
            t = c["start_beat"] + off
            v = vel * vs
            if humanise:
                t += rng.uniform(-HUMAN_MS, HUMAN_MS) / 1000.0 / spb
                v += rng.uniform(-HUMAN_VEL, HUMAN_VEL)
                t = max(c["start_beat"], min(t, end - 1e-3))       # never before its own chord (or before beat 0)
            ln = max(1e-4, min(ln, end - t))
            v = int(round(max(1, min(127, v if p >= 48 + shift else v + 8))))
            out.append({"pitch": int(p), "start_beat": t, "duration_beats": ln, "velocity": v, "chord_id": c["id"]})
    # one note per pitch at a time: a note ends before the next one of the same pitch begins
    by_pitch = {}
    for n in out:
        by_pitch.setdefault(n["pitch"], []).append(n)
    for ns in by_pitch.values():
        ns.sort(key=lambda n: n["start_beat"])
        for a_, b_ in zip(ns, ns[1:]):
            if a_["start_beat"] + a_["duration_beats"] > b_["start_beat"] - 1e-4:
                a_["duration_beats"] = max(1e-4, b_["start_beat"] - 1e-4 - a_["start_beat"])
    for n in out:
        t, ln = round(n["start_beat"], 6), round(n["duration_beats"], 6)
        n.update(start_beat=t, duration_beats=ln, start_s=round(t * spb, 6), duration_s=round(ln * spb, 6))
    out.sort(key=lambda n: (n["start_beat"], n["pitch"]))
    return out


def _vlq(n):
    n = max(0, int(n))                               # a negative delta would never shift down to 0: an endless loop
    b = [n & 0x7F]
    n >>= 7
    while n:
        b.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(b))


def midi_bytes(notes, bpm, ppq=480, channel=0, name="Chord Track"):
    """A format-0 Standard MIDI File of export_chords_to_midi_notes' notes."""
    ev = []
    for n in notes:
        t0 = int(round(n["start_beat"] * ppq))
        t1 = int(round((n["start_beat"] + n["duration_beats"]) * ppq))
        ev.append((t1, 0, bytes((0x80 | channel, n["pitch"], 64))))
        ev.append((t0, 1, bytes((0x90 | channel, n["pitch"], n["velocity"]))))
    ev.sort(key=lambda e: (e[0], e[1]))
    tempo = int(round(60_000_000 / float(bpm)))
    nm = name.encode("utf-8")[:120]
    body = b"\x00\xff\x03" + _vlq(len(nm)) + nm
    body += b"\x00\xff\x51\x03" + tempo.to_bytes(3, "big")
    body += b"\x00\xff\x58\x04\x04\x02\x18\x08"
    last = 0
    for t, _, msg in ev:
        body += _vlq(t - last) + msg
        last = t
    body += b"\x00\xff\x2f\x00"
    return b"MThd" + struct.pack(">IHHH", 6, 0, 1, ppq) + b"MTrk" + struct.pack(">I", len(body)) + body


def write_midi(chords, bpm, path, voicing="smooth", velocity=90, **options):
    """Write the Chord Track as a .mid file (atomically) -> the path."""
    p = Path(path)
    return _write_midi_bytes(p, midi_bytes(export_chords_to_midi_notes(chords, bpm, voicing, velocity, **options), bpm))


def _write_midi_bytes(path, data):
    """`data` into `path`, whole or not at all; a write that fails leaves no half-written .tmp behind."""
    from hypnomix.core.atomic import replace as atomic_replace
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_bytes(data)
        atomic_replace(tmp, p)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return str(p)


# ------------------------------------------------------------------ kept with the session
STATE_VERSION = 1


def state_path(session_dir):
    return Path(session_dir) / "hypnomix" / "chord-track.json"


def save(session_dir, chords, key=None, bpm=None, genre=None):
    """Keep the Chord Track with the session, written whole then renamed (a crash never leaves half a file)."""
    from hypnomix.core.atomic import write_json
    if key:
        parse_key(key)
    if bpm:
        bpm = _real(bpm, "bpm")
        if bpm <= 0:
            raise ValueError("bpm must be above 0")
    data = {"version": STATE_VERSION, "key": str(key) if key else None, "bpm": bpm or None,
            "genre": genre if isinstance(genre, str) and genre else None, "chords": normalize(chords)}
    p = state_path(session_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    write_json(p, data)
    return data


def load(session_dir):
    """The session's Chord Track, or an empty one. A file from a newer HypnoMix is refused, not misread."""
    from hypnomix.core.atomic import load_json
    empty = {"version": STATE_VERSION, "key": None, "bpm": None, "genre": None, "chords": []}
    p = state_path(session_dir)
    if not p.exists():
        return empty
    # A file cut off by a crash falls back to its .bak (the broken one is kept as .corrupt); with neither, or with
    # something that is not a Chord Track at all, the track opens empty instead of failing on every open.
    data = load_json(p, None, warn=False)
    if not isinstance(data, dict):
        return empty
    try:
        version = int(data.get("version") or 0)
    except (TypeError, ValueError, OverflowError):
        version = 0
    if version > STATE_VERSION:
        raise ValueError("this Chord Track was saved by a newer HypnoMix; update HypnoMix to open it")
    chords = data.get("chords")
    chords = chords if isinstance(chords, list) else []
    try:
        data["chords"] = normalize(chords)
    except (ValueError, TypeError, KeyError):
        data["chords"], dropped = _salvage(chords)
        data["dropped"] = dropped                    # how many damaged chords were left out
    for k in ("key", "genre"):
        if not isinstance(data.get(k), str):
            data[k] = None
    if data["key"]:
        try:
            parse_key(data["key"])
        except ValueError:
            data["key"] = None
    try:
        data["bpm"] = _real(data.get("bpm"), "bpm") if data.get("bpm") else None
    except ValueError:
        data["bpm"] = None
    return data


def _salvage(chords):
    """The chords of a damaged file that are still good -> (chords, how many were dropped): each one checked on its
    own, then any that overlaps the one before it is left out, so one bad entry does not lose the whole track."""
    good = []
    for c in chords:
        try:
            good.extend(normalize([c]))
        except (ValueError, TypeError, KeyError):
            pass
    good.sort(key=lambda c: c["start_beat"])
    kept, seen = [], set()
    for c in good:
        if kept and kept[-1]["start_beat"] + kept[-1]["duration_beats"] > c["start_beat"] + 1e-6:
            continue
        if c["id"] in seen:
            c["id"] = _chord_id(c["start_beat"], c["label"], len(kept))
        seen.add(c["id"])
        kept.append(c)
    return kept, len(chords) - len(kept)


# ------------------------------------------------------------------ routes (mounted by server.py)
def _route_genres(body):
    return {"genres": genres()}


def _route_starter(body):
    chords, info = starter_progression(body.get("genre", "pop-ballad"), body.get("key") or "C major",
                                       body.get("beats_per_chord", 4), body.get("start_beat", 0),
                                       body.get("repeats", 1))
    return {"chords": chords, "info": info}


def _route_detect(body):
    return {"chords": detect_chords_from_audio(body["path"], body["bpm"], body.get("beats_per_chord", 2),
                                               offset_s=body.get("offset_s") or 0, key=body.get("key"),
                                               edges=body.get("edges"))}


def _midi_options(body):
    o = {"pattern": body.get("pattern", "block"), "rate": body.get("rate", "1/8"),
         "comp_style": body.get("comp_style", "pop"), "octave": body.get("octave", 0),
         "humanise": bool(body.get("humanise", False))}
    if body.get("seed") is not None:
        o["seed"] = _whole(body["seed"], "seed")
    return o


def _route_midi(body):
    voicing, velocity, opts = body.get("voicing", "smooth"), body.get("velocity", 90), _midi_options(body)
    bpm = _real(body["bpm"], "bpm")
    notes = export_chords_to_midi_notes(body.get("chords") or [], bpm, voicing, velocity, **opts)
    out = {"notes": notes}
    if body.get("out"):                             # the same notes the page gets (they were worked out twice before)
        out["path"] = _write_midi_bytes(body["out"], midi_bytes(notes, bpm))
    return out


def _route_get(body):
    return load(body["session"])


def _route_save(body):
    return save(body["session"], body.get("chords") or [], body.get("key"), body.get("bpm"), body.get("genre"))


def _route_transpose(body):
    """{chords, semitones, key?, flats?} -> {chords, key}: every chord moved together, and the key with them."""
    semi = _whole(body.get("semitones", 0), "semitones")
    if abs(semi) > 24:
        raise ValueError("transpose by at most two octaves (24 semitones)")
    chords = normalize(body.get("chords") or [])
    key = body.get("key")
    flats = body.get("flats")
    new_key = None
    if key:
        tonic, mode = parse_key(key)
        target = (tonic + semi) % 12
        if flats is None:
            flats = key_uses_flats(f"{FLAT[target]} {mode}")
        new_key = f"{note_name(target, bool(flats))} {mode}"
    elif flats is None:
        flats = any("b" in c["root"][1:] for c in chords)
    out = transpose(chords, semi, bool(flats))
    if new_key and not flats:
        # a key without flats that is not a sharp key (C major, A minor) still writes its Bb, Eb and Ab as flats
        t, m = parse_key(new_key)
        if t not in ({7, 2, 9, 4, 11, 6} if m == "major" else {4, 11, 6, 1, 8, 3}):
            fix = {3: "Eb", 8: "Ab", 10: "Bb"}
            spell = lambda n: fix.get(pitch_class(n), n) if n else n
            out = [make_chord(c["start_beat"], c["duration_beats"], spell(c["root"]), c["quality"], spell(c["bass"]), id=c["id"])
                   for c in out]
    return {"chords": out, "key": new_key}


def get_routes():
    """{(method, path): handler(body dict) -> dict} for server.py to mount (Wave 3)."""
    return {
        ("GET", "/api/daw/chord-track/genres"): _route_genres,
        ("POST", "/api/daw/chord-track/starter"): _route_starter,
        ("POST", "/api/daw/chord-track/detect"): _route_detect,
        ("POST", "/api/daw/chord-track/midi"): _route_midi,
        ("POST", "/api/daw/chord-track/get"): _route_get,
        ("POST", "/api/daw/chord-track/save"): _route_save,
        ("POST", "/api/daw/chord-track/transpose"): _route_transpose,
    }
