"""The LEAD SHEET: one JSON file (sheet.json) that every Workshop tool reads.

It holds what a musician would write down about a song, plus how the song's own players sit against the grid:
the real bar lines and tempo map, the key of each part of the song, the chords (each with how sure we are), the sections
and how hard each one plays, the measured FEEL, the drum HITS, and the vocal phrases and gaps. For an existing song it
is read from the recording and then corrected by the person (`approved` says they have looked); for a new song it is
made from a short form with `new_sheet`. A sheet is a plain dict (JSON): read it, change it, save it.

JSON SCHEMA, version 1
  version        1
  name           the song's name
  source         {kind: "als" | "rpp" | "ardour" | "audio" | "new", path, mix, stems: {role: path}}
  meter          [numerator, denominator], e.g. [4, 4]; bars carry their own length in beats (`beats`)
  time           {kind: "constant" | "points" | "bars", bpm, points: [[beat, bpm]...], bar_times: [seconds of every
                  bar line, one more than there are bars], start_sec}   (see timemap(sheet))
  bars           [{n (from 1), beat0, t0, t1 (seconds), beats, grid ("16", "8t", "16t" or "mixed"), section (id),
                   energy (0-1), key {tonic (0-11), mode, conf, name}, chords [chord...]}]
        chord    {tw (start in twelfths of a beat from the bar's start), len_tw, label ("Am", "C/E"), root_pc, quality,
                  bass_pc, pcs, conf (0-1), alts [{label, conf}]}
  sections       [{id, name, bar0, bar1 (inclusive), n_bars, energy (0-1), chorus_like}]
  feel           {roles: {role: {slot_offset_ms [12 or 16 numbers], swing, jitter_ms, vel_template [same length], vel_spread,
                  n}}, source_quality: "measured" | "partial" | "default"}   (see FEEL below)
  hits           {kick: [hit...], snare: [...], hat: [...], other: [...]}; hit = {beat, strength (0-1), offset_ms, conf}
                  beat is the grid position the hit belongs to; offset_ms is how far it was played from it (+ = late)
  vocal          {known: bool, phrases: [{beat0, beat1, pitch_lo, pitch_hi, conf}], gaps: [{beat0, beat1}]}
  existing_roles {role: {tracks: [names], midi_lo, midi_hi}}   what the song already has, so a new part complements it
  approved       True once the person has checked it (a sheet made by `new_sheet` is approved: they typed it)
  questions      [text or {text, bars}] what the reader was unsure of and wants the person to answer

FEEL. A role's habits, measured from the song's own players: slot_offset_ms is how far the role sits from the SWUNG grid at
each slot (12 slots = the twelfths of a beat; 16 slots = the sixteenths of a 4-beat bar), + = late, - = early; swing
is where the off-beat eighth falls inside the beat (0.5 straight, 0.667 triplet feel; `swung()` maps a position);
jitter_ms is the standard deviation of what is left after those habits (white, per hit); vel_template is the typical
velocity at each slot, vel_spread the standard deviation of velocity; n is how many hits it was measured from. A
tool adds the slot offset and swing, then at most white jitter up to jitter_ms. Where a role was not measured
(`feel_role` says so), small stated defaults are used (every offset 0, jitter 3 ms, straight) and the report must say so.

Functions
  load(path) / save(path, sheet, overwrite=False)      read (validated) and write (atomic, never over a file by default)
  validate(sheet) -> [plain messages]                  [] = sound
  readiness(sheet, min_conf=0.6, need_chords=True) -> (ok, [messages])
  require_ready(sheet, draft=False, min_conf=0.6, need_chords=True) -> [warnings]
        require_ready ends with one plain sentence (CreateError) when the sheet is not approved and has chords under
        min_conf, unless draft=True (then it returns the warnings to print). It ALSO ends when no bar of the sheet holds
        a chord (draft or not: there is nothing to build on), and it warns when more than a third of the bars have no
        chord. A tool that never reads chords (a pure rhythm tool) passes need_chords=False. Every generator calls it.
  sheet_hash(sheet) -> 16 hex characters               provenance files carry it
  blank_sheet(name, kind="new")                        an empty sheet with every field
  new_sheet(name, bpm, meter, key, chords_text, form, keys=None, energies=None) -> sheet
        bpm: a number, or [(beat, bpm)...] for a tempo map. meter: (4, 4) or "4/4": whole numbers only, the top 1-32, the
          bottom 1, 2, 4, 8, 16 or 32 (anything else is one plain sentence). key: "A minor", "F#", "C dorian"; the spelling
          typed is kept in key["name"] (Eb minor stays Eb minor, F# major stays F# major).
        chords_text: "Am F C G" (one chord per bar, repeated to fill the form), or with bar lines "| Am . F . | C | G7 |"
          (inside a bar each word is an equal share of it, and a "." holds the chord before it; "%" repeats the bar before).
        form: "intro 4, verse 8, chorus 8@0.9" (name, bars, optional @energy). Section names are words (no digits: a forgotten
          comma in "verse 8 chorus 8" is caught). Without a form the bars are the chords' bars. When the chords hold more bars
          than the form, the extra chord bars are not used and the sheet's `questions` say so.
  make_bar(...), make_chord(tw, len_tw, label, conf=1.0, alts=None), set_bar_chords(sheet, bar, [(tw, label)...])
  timemap(sheet) -> TimeMap         grid(sheet) -> BarGrid        n_bars / total_beats / bars(sheet)
  chord_at(sheet, beat) -> {root_pc, quality, pcs, bass_pc, conf, label, alts, beat0, beat1, bar}   (root_pc None = no chord)
  chord_spans(sheet) -> [(beat0, beat1, chord)]        chords_in_bar(sheet, bar)
  key_at(sheet, bar) -> {tonic, mode, conf, name}      scale_pcs(key) -> the scale's pitch classes from the tonic
  section_of(sheet, bar) -> section dict or None       energy_at(sheet, bar) -> 0-1
  bar_of(sheet, beat) -> (bar, beat_in_bar)            beat_of(sheet, bar, beat_in_bar=0.0)
  hits(sheet, role=None) -> sorted hit dicts (role None: all, each with its "role")
  gaps(sheet, min_beats=0.0) -> [{beat0, beat1}] vocal gaps ([] when no vocal was read: check sheet["vocal"]["known"])
  make_gaps(phrases, total_beats, min_beats=1.0)       gaps between phrases, from the phrases
  feel_role(sheet, role) -> (role_feel, measured)      feel_offset_ms(role_feel, pos_in_bar) / feel_velocity(role_feel, pos_in_bar)
  jitter_cap_ms(sheet, role)                           the most white jitter a generator may add for that role
  swung(pos, swing) / unswung(pos, swing)              a position inside a beat (0-1) onto / off the swung grid
  default_feel()                                       the stated defaults
  chart(sheet, cols=4, times=False) -> text            bar numbers, chords, sections, key, tempo, feel, approval: used by every report

Chords
  parse_chord("Am7/G") -> {label, root_pc, quality, bass_pc, pcs}      chord_label(root_pc, quality, bass_pc=None, flats=False)
  Qualities: maj min 7 maj7 min7 sus2 sus4 dim aug add9 (typed "", m, 7, maj7, m7, sus2, sus4, dim, aug, add9; also M7,
  min, -, +, o, sus), a slash bass ("C/E"), and "N.C." for no chord (root_pc None).
  parse_chords_text(text, beats_per_bar=4), parse_form(text), parse_key(text), key_name(tonic, mode), pc_name(pc, flats)
"""
import bisect
import hashlib
import json
import math
import numbers
import re
from pathlib import Path

from hypnomix.create import CreateError, SCHEMA_VERSION
from hypnomix.create.notes import BarGrid

TW = 12                       # twelfths per beat
LOW_CONF = 0.6
DEFAULT_JITTER_MS = 3.0
DEFAULT_ROLES = ("kick", "snare", "hat", "other", "bass", "keys", "pad", "lead", "voice")

MODES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10), "dorian": (0, 2, 3, 5, 7, 9, 10),
         "mixolydian": (0, 2, 4, 5, 7, 9, 10), "lydian": (0, 2, 4, 6, 7, 9, 11), "phrygian": (0, 1, 3, 5, 7, 8, 10),
         "locrian": (0, 1, 3, 5, 6, 8, 10)}
_MODE_TO_MAJOR = {"major": 0, "minor": 3, "dorian": 10, "mixolydian": 5, "lydian": 7, "phrygian": 8, "locrian": 1}
_MODE_ALIAS = {"": "major", "maj": "major", "major": "major", "ionian": "major", "m": "minor", "min": "minor", "minor": "minor",
               "aeolian": "minor", "dorian": "dorian", "mixolydian": "mixolydian", "lydian": "lydian",
               "phrygian": "phrygian", "locrian": "locrian"}

QUALITIES = {"maj": (0, 4, 7), "min": (0, 3, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "min7": (0, 3, 7, 10),
             "sus2": (0, 2, 7), "sus4": (0, 5, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "add9": (0, 4, 7, 14)}
_SUFFIX = {"maj": "", "min": "m", "7": "7", "maj7": "maj7", "min7": "m7", "sus2": "sus2", "sus4": "sus4", "dim": "dim",
           "aug": "aug", "add9": "add9"}
_QUAL_IN = {"": "maj", "maj": "maj", "M": "maj", "m": "min", "min": "min", "mi": "min", "-": "min", "7": "7", "dom7": "7",
            "maj7": "maj7", "M7": "maj7", "ma7": "maj7", "Δ": "maj7", "Δ7": "maj7", "m7": "min7", "min7": "min7",
            "mi7": "min7", "-7": "min7", "sus2": "sus2", "sus4": "sus4", "sus": "sus4", "dim": "dim", "o": "dim",
            "°": "dim", "aug": "aug", "+": "aug", "add9": "add9"}
_LETTER = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_SHARP = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
_FLAT = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
_FLAT_KEYS = {5, 10, 3, 8, 1, 6}             # major keys written with flats: F Bb Eb Ab Db Gb
NO_CHORD = "N.C."
_NC_WORDS = {"n", "n.c.", "nc", "n.c", "x"}
SECTION_ENERGY = {"intro": 0.3, "verse": 0.45, "prechorus": 0.6, "pre-chorus": 0.6, "pre": 0.6, "chorus": 0.85, "hook": 0.85,
                  "bridge": 0.55, "break": 0.3, "breakdown": 0.25, "drop": 0.9, "solo": 0.7, "outro": 0.3, "interlude": 0.4,
                  "tag": 0.5}


# ---------------------------------------------------------------- pitch classes, keys, chords
def pc_name(pc, flats=False):
    return (_FLAT if flats else _SHARP)[int(pc) % 12]


def _parse_root(s):
    """'F#' / 'Bb' / 'a' -> (pc, characters used) or None."""
    if not s:
        return None
    base = _LETTER.get(s[0].upper())
    if base is None:
        return None
    n = 1
    if len(s) > 1 and s[1] in "#♯":
        base, n = base + 1, 2
    elif len(s) > 1 and s[1] in "b♭":
        base, n = base - 1, 2
    return base % 12, n


_MAJOR_NAMES = ("C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
_MINOR_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B")


def key_flats(tonic, mode):
    """Whether a key's notes are usually written with flats (by the relative major's key signature)."""
    return (int(tonic) + _MODE_TO_MAJOR.get(mode, 0)) % 12 in _FLAT_KEYS


def key_name(tonic, mode, spelling=None):
    """'A minor', 'Eb minor', 'F# major'. `spelling` is the tonic as the person typed it ('Eb', 'F#'); without it the common
    name is used (major: Db Eb F# Ab Bb; minor: C# Eb F# G# Bb; other modes by the relative major's signature)."""
    if spelling:
        return f"{spelling} {mode}"
    t = int(tonic) % 12
    if mode == "major":
        return f"{_MAJOR_NAMES[t]} major"
    if mode == "minor":
        return f"{_MINOR_NAMES[t]} minor"
    return f"{pc_name(t, key_flats(t, mode))} {mode}"


def _spelled(text):
    """'eb' -> 'Eb', 'F#' -> 'F#' (the root as typed, tidied)."""
    r = _parse_root(text)
    if r is None:
        return None
    t = str(text)[:r[1]]
    return t[0].upper() + ({"♯": "#", "♭": "b"}.get(t[1], t[1]) if len(t) > 1 else "")


def parse_key(text, conf=1.0):
    """'A minor', 'Am', 'F#', 'Bb major', 'C dorian', (9, 'minor') or a key dict -> {tonic, mode, conf, name}."""
    if isinstance(text, dict):
        tonic = text["tonic"]
        spell = None
        if not isinstance(tonic, int):
            r = _parse_root(str(tonic))
            if r is None:
                raise CreateError(f"can't read the key {text!r}")
            spell, tonic = _spelled(str(tonic)), r[0]
        mode = text.get("mode", "major")
        if mode not in MODES:
            raise CreateError(f"unknown mode {mode!r}: one of {', '.join(MODES)}")
        name = key_name(tonic, mode, spell)
        given = str(text.get("name") or "")
        gr = _parse_root(given) if given else None
        if gr is not None and gr[0] == int(tonic) % 12 and given[gr[1]:].strip().lower() == mode:   # keep a spelling that still fits
            name = _spelled(given) + " " + mode
        return {"tonic": int(tonic) % 12, "mode": mode, "conf": float(text.get("conf", conf)), "name": name}
    if isinstance(text, (tuple, list)):
        t, m = text
        return parse_key({"tonic": t, "mode": m}, conf)
    s = str(text).strip()
    r = _parse_root(s)
    if r is None:
        raise CreateError(f"can't read the key {text!r} (try 'A minor', 'F# major', 'C dorian')")
    pc, n = r
    rest = s[n:].strip().lower()
    mode = _MODE_ALIAS.get(rest)
    if mode is None:
        raise CreateError(f"can't read the key {text!r}: {rest!r} is not a mode (major, minor, dorian, mixolydian, lydian, phrygian, locrian)")
    return {"tonic": pc, "mode": mode, "conf": float(conf), "name": key_name(pc, mode, _spelled(s[:n]))}


def scale_pcs(key):
    """The scale's pitch classes in order from the tonic: [9, 11, 0, 2, 4, 5, 7] for A minor. `key` may be text."""
    k = parse_key(key) if not (isinstance(key, dict) and isinstance(key.get("tonic"), int)) else key
    return [(k["tonic"] + i) % 12 for i in MODES[k["mode"]]]


def chord_pcs(root_pc, quality, bass_pc=None):
    pcs = []
    for i in QUALITIES[quality]:
        p = (root_pc + i) % 12
        if p not in pcs:
            pcs.append(p)
    if bass_pc is not None and bass_pc not in pcs:
        pcs.append(bass_pc)
    return pcs


def chord_label(root_pc, quality, bass_pc=None, flats=False):
    if root_pc is None or quality == "none":
        return NO_CHORD
    s = pc_name(root_pc, flats) + _SUFFIX[quality]
    if bass_pc is not None and bass_pc % 12 != root_pc % 12:
        s += "/" + pc_name(bass_pc, flats)
    return s


def parse_chord(text):
    """'Am7/G' -> {label, root_pc, quality, bass_pc, pcs}. 'N.C.' -> root_pc None. Raises CreateError with advice."""
    s = str(text).strip()
    if s.lower() in _NC_WORDS:
        return {"label": NO_CHORD, "root_pc": None, "quality": "none", "bass_pc": None, "pcs": []}
    r = _parse_root(s)
    if r is None:
        raise CreateError(f"can't read the chord {text!r} (try Am, F#m7, Cmaj7, Dsus4, G/B)")
    root, n = r
    rest, bass = s[n:], None
    if "/" in rest:
        rest, b = rest.split("/", 1)
        rb = _parse_root(b.strip())
        if rb is None or rb[1] != len(b.strip()):
            raise CreateError(f"can't read the bass note in {text!r} (try C/E)")
        bass = rb[0]
    q = _QUAL_IN.get(rest)
    if q is None:
        raise CreateError(f"can't read the chord {text!r}: {rest!r} is not a chord type hypnomix knows "
                          f"(major, m, 7, maj7, m7, sus2, sus4, dim, aug, add9)")
    bass = root if bass is None else bass
    flats = "b" in s[:n] or "♭" in s[:n] or ("/" in s and ("b" in s.split("/", 1)[1][1:] or "♭" in s.split("/", 1)[1]))
    return {"label": chord_label(root, q, bass, flats), "root_pc": root, "quality": q, "bass_pc": bass,
            "pcs": chord_pcs(root, q, bass)}


def transpose_label(label, semitones, flats=False):
    c = parse_chord(label)
    if c["root_pc"] is None:
        return NO_CHORD
    return chord_label((c["root_pc"] + semitones) % 12, c["quality"], (c["bass_pc"] + semitones) % 12, flats)


def make_chord(tw, len_tw, label, conf=1.0, alts=None):
    c = parse_chord(label)
    return {"tw": int(tw), "len_tw": int(len_tw), "label": c["label"], "root_pc": c["root_pc"], "quality": c["quality"],
            "bass_pc": c["bass_pc"], "pcs": c["pcs"], "conf": float(conf), "alts": list(alts or [])}


def parse_chords_text(text, beats_per_bar=4):
    """'Am F C G' or '| Am . F . | C | G7 |' -> one list of (tw, len_tw, label) per bar."""
    s = str(text).replace(",", " ").replace("\n", " ").strip()
    if not s:
        raise CreateError("no chords given (type them like: Am F C G)")
    total = int(round(beats_per_bar * TW))
    if "|" in s:
        segs = [x.split() for x in s.split("|")]
        segs = [x for x in segs if x]
    else:
        segs = [[w] for w in s.split()]
    bars = []
    for bi, toks in enumerate(segs, 1):
        if toks in (["%"], ["."]):
            if not bars:
                raise CreateError(f"bar {bi}: '{toks[0]}' repeats the bar before, but this is the first bar")
            bars.append(list(bars[-1]))
            continue
        n = len(toks)
        starts = [int(round(i * total / n)) for i in range(n)]
        labels = []
        for t in toks:
            if t == ".":
                if not labels:
                    raise CreateError(f"bar {bi}: a '.' holds the chord before it, but nothing comes before it")
                labels.append(labels[-1])
            else:
                try:
                    labels.append(parse_chord(t)["label"])
                except CreateError as e:
                    raise CreateError(f"bar {bi}: {e}")
        cells = []
        for i, (tw, lab) in enumerate(zip(starts, labels)):
            if cells and cells[-1][2] == lab:
                continue
            cells.append([tw, 0, lab])
        for i, c in enumerate(cells):
            nxt = cells[i + 1][0] if i + 1 < len(cells) else total
            c[1] = nxt - c[0]
        bars.append([tuple(c) for c in cells])
    return bars


def parse_form(text):
    """'intro 4, verse 8, chorus 8@0.9' -> [(name, n_bars, energy or None)]."""
    out = []
    for item in re.split(r"[,;\n]", str(text)):
        item = item.strip()
        if not item:
            continue
        m = re.match(r"^([A-Za-z][A-Za-z \-']*?)\s*[: ]\s*(\d+)\s*(?:@\s*([0-9.]+))?$", item)
        if not m:
            if len(re.findall(r"\d+", item)) > 1:
                raise CreateError(f"the form item {item!r} holds more than one number: sections go between commas "
                                  f"(write: verse 8, chorus 8)")
            raise CreateError(f"can't read the form item {item!r} (write it like: verse 8, or chorus 8@0.9; a name has no digits)")
        n = int(m.group(2))
        if n < 1:
            raise CreateError(f"the form item {item!r} has no bars")
        e = float(m.group(3)) if m.group(3) else None
        if e is not None and not 0.0 <= e <= 1.0:
            raise CreateError(f"the energy in {item!r} must be between 0 and 1")
        out.append((m.group(1).strip().lower(), n, e))
    if not out:
        raise CreateError("no form given (write it like: intro 4, verse 8, chorus 8)")
    return out


# ---------------------------------------------------------------- feel
def swung(pos, swing=0.5):
    """A position inside a beat (0 to 1) on the straight grid -> where it falls on the swung grid. The eighth (0.5)
    lands at `swing`; everything else follows in a straight line (0.25 lands at swing / 2)."""
    pos = pos % 1.0 if pos != 1.0 else 1.0
    if pos < 0.5:
        return pos * 2.0 * swing
    return swing + (pos - 0.5) * 2.0 * (1.0 - swing)


def unswung(pos, swing=0.5):
    if pos < swing:
        return pos / (2.0 * swing)
    return 0.5 + (pos - swing) / (2.0 * (1.0 - swing))


def default_feel():
    """The stated defaults used where nothing was measured: every offset 0, straight, 3 ms of white jitter."""
    return {"roles": {r: {"slot_offset_ms": [0.0] * 12, "swing": 0.5, "jitter_ms": DEFAULT_JITTER_MS, "vel_template": None,
                          "vel_spread": 8.0, "n": 0} for r in DEFAULT_ROLES}, "source_quality": "default"}


def feel_role(sheet, role):
    """(role_feel, measured). `measured` is False when the role has no measurement (n == 0 or missing): the stated
    defaults are returned and the tool must say so in its report."""
    roles = (sheet.get("feel") or {}).get("roles") or {}
    r = roles.get(role)
    if r and r.get("n", 0) > 0:
        return r, True
    return dict(default_feel()["roles"].get(role) or default_feel()["roles"]["other"]), False


def _lookup(arr, pos, interpolate):
    n = len(arr)
    if n == 12:
        x = (pos % 1.0) * 12.0
    elif n == 16:
        x = (pos * 4.0) % 16.0
    else:
        raise ValueError("slot arrays have 12 or 16 entries")
    if not interpolate:
        return arr[int(round(x)) % n]
    i = int(math.floor(x)) % n
    f = x - math.floor(x)
    return arr[i] * (1 - f) + arr[(i + 1) % n] * f


def feel_offset_ms(role_feel, pos_in_bar):
    """The role's habitual offset (ms, + late) at a position in the bar (beats from the bar's start), interpolating
    between slots. Add it AFTER placing the note on the swung grid."""
    arr = role_feel.get("slot_offset_ms")
    return 0.0 if not arr else float(_lookup(arr, float(pos_in_bar), True))


def feel_velocity(role_feel, pos_in_bar, default=90):
    arr = role_feel.get("vel_template")
    return float(default) if not arr else float(_lookup(arr, float(pos_in_bar), False))


def jitter_cap_ms(sheet, role):
    """The most white jitter (a standard deviation, ms) a generator may add: the role's own measured looseness, else the
    stated default."""
    r, measured = feel_role(sheet, role)
    return float(r.get("jitter_ms", DEFAULT_JITTER_MS)) if measured else DEFAULT_JITTER_MS


# ---------------------------------------------------------------- building a sheet
def blank_sheet(name="Untitled", kind="new"):
    return {"version": SCHEMA_VERSION, "name": name, "source": {"kind": kind, "path": "", "mix": "", "stems": {}},
            "meter": [4, 4], "time": {"kind": "constant", "bpm": 120.0, "points": [], "bar_times": [], "start_sec": 0.0},
            "bars": [], "sections": [], "feel": {"roles": {}, "source_quality": "default"},
            "hits": {"kick": [], "snare": [], "hat": [], "other": []},
            "vocal": {"known": False, "phrases": [], "gaps": []}, "existing_roles": {}, "approved": False, "questions": []}


def make_bar(n, beat0, t0, t1, beats, section="", energy=0.5, key=None, chords=None, grid="16"):
    return {"n": int(n), "beat0": float(beat0), "t0": float(t0), "t1": float(t1), "beats": float(beats), "grid": grid,
            "section": section, "energy": float(energy), "key": key or {"tonic": 0, "mode": "major", "conf": 0.0, "name": "C major"},
            "chords": list(chords or [])}


def _meter_pair(meter):
    """(numerator, denominator) from '4/4' or (4, 4). Whole numbers only: top 1-32, bottom 1, 2, 4, 8, 16 or 32."""
    if isinstance(meter, str):
        m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", meter)
        if not m:
            raise CreateError(f"can't read the meter {meter!r} (write it like 4/4 or 6/8)")
        num, den = int(m.group(1)), int(m.group(2))
    else:
        try:
            num, den = meter
        except (TypeError, ValueError):
            raise CreateError(f"can't read the meter {meter!r}: give two whole numbers, like 4/4 or 6/8")
        if any(isinstance(x, bool) or not (isinstance(x, numbers.Integral) or (isinstance(x, float) and x == int(x)))
               for x in (num, den)):
            raise CreateError(f"can't read the meter {meter!r}: the two numbers must be whole, like 4/4 or 6/8")
        num, den = int(num), int(den)
    if not 1 <= num <= 32:
        raise CreateError(f"a meter of {num}/{den} has no sense: the top number is a beat count from 1 to 32")
    if den not in (1, 2, 4, 8, 16, 32):
        raise CreateError(f"a meter of {num}/{den} has no sense: the bottom number is 1, 2, 4, 8, 16 or 32")
    return num, den


def new_sheet(name, bpm, meter, key, chords_text, form=None, keys=None, energies=None):
    """A song from nothing (see the module docstring). `keys` {section name: key text} gives a section its own key;
    `energies` {section name: 0-1} overrides the default energy of a section name."""
    from hypnomix.create.timemap import TimeMap
    num, den = _meter_pair(meter)
    bpb = num * 4.0 / den
    if abs(bpb * TW - round(bpb * TW)) > 1e-9:
        raise CreateError(f"a bar of {num}/{den} does not fit the twelfths-of-a-beat grid")
    bars_chords = parse_chords_text(chords_text, bpb)
    if form:
        plan = parse_form(form)
    else:
        plan = [("song", len(bars_chords), None)]
    n_total = sum(n for _, n, _ in plan)
    k0 = parse_key(key)
    sheet = blank_sheet(name, "new")
    if form and len(bars_chords) > n_total:
        sheet["questions"].append(f"the chords hold {len(bars_chords)} bars but the form has only {n_total}: the last "
                                  f"{len(bars_chords) - n_total} bars of chords were not used")
    sheet["approved"] = True                    # the person typed it: they are the authority
    sheet["meter"] = [num, den]
    if isinstance(bpm, (list, tuple)):
        pts = [[float(b), float(v)] for b, v in bpm]
        sheet["time"] = {"kind": "points", "bpm": pts[0][1], "points": pts, "bar_times": [], "start_sec": 0.0}
        tm = TimeMap.from_points(pts, 0.0, bpb)
    else:
        sheet["time"] = {"kind": "constant", "bpm": float(bpm), "points": [], "bar_times": [], "start_sec": 0.0}
        tm = TimeMap.constant(float(bpm), 0.0, bpb)
    count, seen = {}, {}
    for nm, _, _ in plan:
        seen[nm] = seen.get(nm, 0) + 1
    bar_no = 1
    for nm, nb, en in plan:
        count[nm] = count.get(nm, 0) + 1
        sid = nm if seen[nm] == 1 else f"{nm}{count[nm]}"
        e = en if en is not None else (energies or {}).get(nm, SECTION_ENERGY.get(nm, 0.5))
        sk = parse_key(keys[nm]) if keys and nm in keys else k0
        sheet["sections"].append({"id": sid, "name": nm, "bar0": bar_no, "bar1": bar_no + nb - 1, "n_bars": nb,
                                  "energy": float(e), "chorus_like": nm in ("chorus", "hook", "drop")})
        for _ in range(nb):
            i = bar_no - 1
            beat0 = i * bpb
            chs = [make_chord(tw, ln, lab) for tw, ln, lab in bars_chords[i % len(bars_chords)]]
            sheet["bars"].append(make_bar(bar_no, beat0, float(tm.sec(beat0)), float(tm.sec(beat0 + bpb)), bpb, sid, e, dict(sk), chs))
            bar_no += 1
    return sheet


def set_bar_chords(sheet, bar, chords, conf=1.0):
    """Replace bar `bar`'s chords with [(tw, label)...] (a chord lasts until the next one or the bar's end)."""
    b = sheet["bars"][bar - 1]
    total = int(round(b["beats"] * TW))
    chords = sorted(chords)
    out = []
    for i, (tw, lab) in enumerate(chords):
        nxt = chords[i + 1][0] if i + 1 < len(chords) else total
        out.append(make_chord(tw, nxt - tw, lab, conf))
    b["chords"] = out
    return b


def set_approved(sheet, flag=True):
    sheet["approved"] = bool(flag)
    return sheet


# ---------------------------------------------------------------- reading a sheet
def bars(sheet):
    return sheet["bars"]


def n_bars(sheet):
    return len(sheet["bars"])


def total_beats(sheet):
    b = sheet["bars"]
    return b[-1]["beat0"] + b[-1]["beats"] if b else 0.0


def grid(sheet):
    """The sheet's bars as a BarGrid that also knows how long a beat lasts in each bar (from the bar's own seconds), so that
    "which bar is this note in" (notes.bar_of) can allow a stretch of TIME, not of beats, for a downbeat played early."""
    spb = []
    for b in sheet["bars"]:
        try:
            s = (float(b["t1"]) - float(b["t0"])) / float(b["beats"])
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            s = 0.0
        spb.append(s if s > 0 else 0.0)
    return BarGrid([b["beats"] for b in sheet["bars"]], sec_per_beat=spb if any(spb) else None)


def timemap(sheet):
    from hypnomix.create.timemap import TimeMap
    t = sheet["time"]
    bpbs = [b["beats"] for b in sheet["bars"]] or 4
    flat = bpbs[0] if isinstance(bpbs, list) and len(set(bpbs)) == 1 else bpbs
    if isinstance(flat, float) and flat == int(flat):
        flat = int(flat)
    kind = t.get("kind", "constant")
    if kind == "bars":
        tm = TimeMap.from_bar_times(t["bar_times"], bpbs if isinstance(bpbs, list) else [bpbs])
    elif kind == "points":
        tm = TimeMap.from_points([(b, v) for b, v in t["points"]], t.get("start_sec", 0.0), flat)
    else:
        tm = TimeMap.constant(t["bpm"], t.get("start_sec", 0.0), flat)
    tm.n_bars = len(sheet["bars"]) or None
    m = sheet.get("meter")
    if isinstance(m, (list, tuple)) and len(m) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and x > 0 for x in m):
        tm.meter = (int(m[0]), int(m[1]))          # 6/8 and 3/4 have bars of the same length: the sheet knows which one it is
    return tm


def _starts(sheet):
    return [b["beat0"] for b in sheet["bars"]]


def bar_of(sheet, beat):
    """(bar, beat_in_bar); beats past the last bar are counted on in bars of the last length."""
    return grid(sheet).locate(beat)


def beat_of(sheet, bar, beat_in_bar=0.0):
    return grid(sheet).beat(bar, beat_in_bar)


def _no_chord(beat0=0.0, beat1=0.0, bar=0):
    return {"root_pc": None, "quality": "none", "pcs": [], "bass_pc": None, "conf": 0.0, "label": NO_CHORD, "alts": [],
            "beat0": beat0, "beat1": beat1, "bar": bar}


def chord_at(sheet, beat):
    """The chord sounding at a beat, as a dict. `root_pc` is None where there is no chord (a gap, or outside the song)."""
    bs = sheet["bars"]
    if not bs or beat < bs[0]["beat0"] or beat >= total_beats(sheet) - 1e-9:
        return _no_chord()
    i = max(0, bisect.bisect_right(_starts(sheet), beat + 1e-9) - 1)
    b = bs[i]
    rel = (beat - b["beat0"]) * TW
    for c in b["chords"]:
        if c["tw"] - 1e-6 <= rel < c["tw"] + c["len_tw"] - 1e-6:
            return {"root_pc": c["root_pc"], "quality": c["quality"], "pcs": list(c["pcs"]), "bass_pc": c["bass_pc"],
                    "conf": c.get("conf", 1.0), "label": c["label"], "alts": list(c.get("alts", [])),
                    "beat0": b["beat0"] + c["tw"] / TW, "beat1": b["beat0"] + (c["tw"] + c["len_tw"]) / TW, "bar": b["n"]}
    return _no_chord(b["beat0"], b["beat0"] + b["beats"], b["n"])


def chords_in_bar(sheet, bar):
    return list(sheet["bars"][bar - 1]["chords"])


def chord_spans(sheet):
    """[(beat0, beat1, chord dict)] for every chord of the song in order (gaps are not listed)."""
    out = []
    for b in sheet["bars"]:
        for c in b["chords"]:
            out.append((b["beat0"] + c["tw"] / TW, b["beat0"] + (c["tw"] + c["len_tw"]) / TW, c))
    return out


def key_at(sheet, bar):
    k = sheet["bars"][min(max(bar, 1), n_bars(sheet)) - 1]["key"]
    return {"tonic": k["tonic"], "mode": k["mode"], "conf": k.get("conf", 1.0), "name": k.get("name") or key_name(k["tonic"], k["mode"])}


def section_of(sheet, bar):
    for s in sheet["sections"]:
        if s["bar0"] <= bar <= s["bar1"]:
            return s
    return None


def energy_at(sheet, bar):
    return float(sheet["bars"][min(max(bar, 1), n_bars(sheet)) - 1].get("energy", 0.5))


def hits(sheet, role=None):
    h = sheet.get("hits") or {}
    if role is not None:
        return sorted(h.get(role, []), key=lambda x: x["beat"])
    out = []
    for r, lst in h.items():
        out += [dict(x, role=r) for x in lst]
    return sorted(out, key=lambda x: x["beat"])


def make_gaps(phrases, total, min_beats=1.0):
    """The silences around and between vocal phrases [{beat0, beat1}] that are at least min_beats long."""
    out, t = [], 0.0
    for p in sorted(phrases, key=lambda x: x["beat0"]):
        if p["beat0"] - t >= min_beats:
            out.append({"beat0": float(t), "beat1": float(p["beat0"])})
        t = max(t, p["beat1"])
    if total - t >= min_beats:
        out.append({"beat0": float(t), "beat1": float(total)})
    return out


def gaps(sheet, min_beats=0.0):
    v = sheet.get("vocal") or {}
    if not v.get("known") and not v.get("phrases") and not v.get("gaps"):
        return []
    lst = v.get("gaps")
    if not lst:
        lst = make_gaps(v.get("phrases", []), total_beats(sheet), max(min_beats, 1e-9))
    return [dict(g) for g in lst if g["beat1"] - g["beat0"] >= min_beats]


# ---------------------------------------------------------------- validation, readiness, files
def validate(sheet):
    """Plain messages about what is wrong with a sheet ([] = sound)."""
    bad = []
    if not isinstance(sheet, dict):
        return ["a lead sheet is a JSON object"]
    if sheet.get("version") != SCHEMA_VERSION:
        bad.append(f"this lead sheet is version {sheet.get('version')!r}; this hypnomix reads version {SCHEMA_VERSION}")
        return bad
    for k in ("name", "source", "meter", "time", "bars", "sections", "feel", "hits", "vocal", "approved"):
        if k not in sheet:
            bad.append(f"the lead sheet has no '{k}'")
    if bad:
        return bad
    m = sheet["meter"]
    if not (isinstance(m, (list, tuple)) and len(m) == 2 and all(isinstance(x, int) and x > 0 for x in m)):
        bad.append("meter must be two whole numbers, like [4, 4]")
    t = sheet["time"]
    if t.get("kind") not in ("constant", "points", "bars"):
        bad.append("time.kind must be constant, points or bars")
    elif t["kind"] == "constant" and not (isinstance(t.get("bpm"), (int, float)) and 5 <= t["bpm"] <= 999):
        bad.append("time.bpm must be a tempo between 5 and 999")
    elif t["kind"] == "points" and not t.get("points"):
        bad.append("time.points is empty")
    elif t["kind"] == "bars" and len(t.get("bar_times", [])) != len(sheet["bars"]) + 1:
        bad.append("time.bar_times needs one time per bar line (one more than there are bars)")
    bs = sheet["bars"]
    if not bs:
        bad.append("the lead sheet has no bars")
    sec_ids = {s.get("id") for s in sheet["sections"]}
    beat, tprev = 0.0, None
    for i, b in enumerate(bs, 1):
        w = f"bar {i}"
        if b.get("n") != i:
            bad.append(f"{w}: numbered {b.get('n')!r}; bars count 1, 2, 3 ... in order")
        if not b.get("beats", 0) > 0:
            bad.append(f"{w}: has no length in beats")
            continue
        if abs(b.get("beat0", -1) - beat) > 1e-6:
            bad.append(f"{w}: starts at beat {b.get('beat0')} but the bars before it end at beat {beat:g}")
        beat += b["beats"]
        if not b.get("t1", 0) > b.get("t0", 0):
            bad.append(f"{w}: its end time is not after its start time")
        if tprev is not None and b.get("t0", 0) < tprev - 1e-6:
            bad.append(f"{w}: starts before the bar before it ends")
        tprev = b.get("t1")
        if b.get("section") and sec_ids and b["section"] not in sec_ids:
            bad.append(f"{w}: names the section {b['section']!r}, which is not in the sections list")
        if not 0.0 <= b.get("energy", 0.5) <= 1.0:
            bad.append(f"{w}: energy must be between 0 and 1")
        k = b.get("key") or {}
        if not (isinstance(k.get("tonic"), int) and 0 <= k["tonic"] < 12 and k.get("mode") in MODES):
            bad.append(f"{w}: the key needs a tonic 0-11 and a mode ({', '.join(MODES)})")
        total_tw, last_end = int(round(b["beats"] * TW)), 0
        for c in b.get("chords", []):
            try:
                p = parse_chord(c.get("label", ""))
            except CreateError as e:
                bad.append(f"{w}: {e}")
                continue
            if p["root_pc"] != c.get("root_pc") or p["quality"] != c.get("quality"):
                bad.append(f"{w}: the chord {c['label']!r} does not match its root and quality fields")
            if c["tw"] < last_end:
                bad.append(f"{w}: chords overlap at {c['label']!r}")
            if c["len_tw"] <= 0 or c["tw"] < 0 or c["tw"] + c["len_tw"] > total_tw:
                bad.append(f"{w}: the chord {c['label']!r} runs outside the bar")
            last_end = c["tw"] + c["len_tw"]
            if not 0.0 <= c.get("conf", 1.0) <= 1.0:
                bad.append(f"{w}: the confidence of {c['label']!r} must be between 0 and 1")
    for s in sheet["sections"]:
        if not (1 <= s.get("bar0", 0) <= s.get("bar1", 0) <= len(bs)):
            bad.append(f"section {s.get('id')!r}: its bars {s.get('bar0')}-{s.get('bar1')} are not inside the song")
    roles = (sheet["feel"] or {}).get("roles", {})
    for r, f in roles.items():
        so = f.get("slot_offset_ms")
        if so is not None and len(so) not in (12, 16):
            bad.append(f"feel {r}: slot_offset_ms needs 12 or 16 numbers, not {len(so)}")
        vt = f.get("vel_template")
        if vt is not None and so is not None and len(vt) != len(so):
            bad.append(f"feel {r}: vel_template must have as many numbers as slot_offset_ms")
    for r, lst in sheet["hits"].items():
        for h in lst:
            if "beat" not in h:
                bad.append(f"hits {r}: a hit has no beat")
                break
    for p in sheet["vocal"].get("phrases", []):
        if not p["beat1"] > p["beat0"]:
            bad.append("vocal: a phrase ends before it starts")
            break
    return bad


def _low_bars(sheet, min_conf):
    return [b["n"] for b in sheet["bars"] if any(c.get("conf", 1.0) < min_conf and c["root_pc"] is not None for c in b["chords"])]


def _low_message(low, min_conf):
    shown = ", ".join(str(x) for x in low[:8]) + (" ..." if len(low) > 8 else "")
    return (f"{len(low)} bar{'s' if len(low) != 1 else ''} hold chords under {min_conf:.0%} sure (bars {shown}): "
            f"parts built on them follow what was heard, which may be wrong")


NO_CHORD_WARN = 1.0 / 3.0            # warn when more than this share of the bars has no chord


def chord_stats(sheet):
    """(bars with at least one real chord, bars with none, total bars)."""
    bs = sheet.get("bars") or []
    have = sum(1 for b in bs if any(c.get("root_pc") is not None for c in b.get("chords", [])))
    return have, len(bs) - have, len(bs)


NO_CHORDS_MESSAGE = ("this lead sheet has no chords: add them with hypnomix chords (to read them from the recording) or by "
                     "hand, then try again")


def readiness(sheet, min_conf=LOW_CONF, need_chords=True):
    """(ok, messages). ok is False when the sheet is not approved and has chords the reader was not sure of, or (with
    need_chords) when no bar holds a chord at all."""
    low = _low_bars(sheet, min_conf)
    msgs = []
    have, none, total = chord_stats(sheet)
    if need_chords and total and have == 0:
        msgs.append(NO_CHORDS_MESSAGE)
    elif need_chords and total and none / float(total) > NO_CHORD_WARN:
        msgs.append(f"{none} of the {total} bars have no chord: parts that follow the chords will rest or guess there")
    if not sheet.get("approved"):
        msgs.append("this lead sheet has not been approved yet (it is a draft: nobody has checked it)")
    if low:
        msgs.append(_low_message(low, min_conf))
    q = sheet.get("questions") or []
    if q and not sheet.get("approved"):
        msgs.append(f"{len(q)} question{'s' if len(q) != 1 else ''} on the sheet are still open")
    ok = (bool(sheet.get("approved")) or not low) and not (need_chords and total and have == 0)
    return ok, msgs


def require_ready(sheet, draft=False, min_conf=LOW_CONF, need_chords=True):
    """Refuse (CreateError) when no bar holds a chord (a tool that reads chords; need_chords=False for one that does not),
    or when the sheet is not approved and has low-confidence chords, unless draft. Returns the warnings to print (empty
    when the sheet is approved and every bar has a chord)."""
    have, none, total = chord_stats(sheet)
    if need_chords and total and have == 0:
        raise CreateError(NO_CHORDS_MESSAGE[0].upper() + NO_CHORDS_MESSAGE[1:])
    ok, msgs = readiness(sheet, min_conf, need_chords)
    if not ok and not draft:
        raise CreateError("this lead sheet is not approved and " + _low_message(_low_bars(sheet, min_conf), min_conf)
                          + ". Open the lead sheet (hypnomix leadsheet), correct the chords and approve it, "
                            "or add --draft to go ahead on what was heard")
    if sheet.get("approved"):
        return [m for m in msgs if "no chord" in m]
    return msgs


def canonical(sheet):
    return json.dumps(sheet, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sheet_hash(sheet):
    return hashlib.sha256(canonical(sheet).encode("utf-8")).hexdigest()[:16]


def load(path):
    from hypnomix.core import atomic
    p = Path(path).expanduser()
    if not p.is_file():
        raise CreateError(f"can't find the lead sheet '{p.name}'" + (" (it is a folder)" if p.is_dir() else ""))
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CreateError(f"can't read '{p.name}' as a lead sheet: {e}")
    bad = validate(data)
    if bad:
        raise CreateError(f"'{p.name}' is not a sound lead sheet: " + "; ".join(bad[:4]) + (f" (and {len(bad) - 4} more)" if len(bad) > 4 else ""))
    return data


def save(path, sheet, overwrite=False):
    from hypnomix.core import atomic
    p = Path(path)
    if p.exists() and not overwrite:
        raise CreateError(f"{p.name} already exists: a Workshop tool never writes over a file")
    bad = validate(sheet)
    if bad:
        raise CreateError("not saving an unsound lead sheet: " + "; ".join(bad[:3]))
    return atomic.write_json(p, sheet, indent=1, sort_keys=False)


# ---------------------------------------------------------------- the chart
def _mmss(t):
    t = max(0.0, float(t))
    return f"{int(t // 60)}:{t % 60:04.1f}"


def _bar_cell(b, lowconf=LOW_CONF):
    if not b["chords"]:
        return "-"
    parts = []
    for c in b["chords"]:
        lab = "-" if c["root_pc"] is None else c["label"]
        if c.get("conf", 1.0) < lowconf and c["root_pc"] is not None:
            lab += "?"
        parts.append(lab)
    return " ".join(parts)


def chart(sheet, cols=4, times=False):
    """The lead sheet as text: bar numbers, chords ('?' after a chord under 60% sure), sections with their energy and key,
    the tempo, and what is known about the feel, hits, vocal and approval."""
    bs = sheet["bars"]
    num, den = sheet["meter"]
    try:
        tdesc = timemap(sheet).describe() if bs else "no bars"
    except Exception:
        tdesc = "tempo unreadable"
    first_key = bs[0]["key"] if bs else {"tonic": 0, "mode": "major"}
    kname = first_key.get("name") or key_name(first_key["tonic"], first_key["mode"])
    lines = [f"{sheet.get('name', 'Untitled')}  -  {num}/{den}, {tdesc}, key {kname}, {len(bs)} bars, "
             f"{'approved' if sheet.get('approved') else 'NOT approved (a draft)'}"]
    cells = [_bar_cell(b) for b in bs]
    w = min(max([9] + [len(c) + 3 for c in cells]), 26)
    sec_by_id = {s["id"]: s for s in sheet["sections"]}
    i = 0
    cur_sec, cur_key = object(), None
    while i < len(bs):
        b = bs[i]
        if b["section"] != cur_sec:
            s = sec_by_id.get(b["section"])
            if s:
                lines.append("")
                lines.append(f"[{s['id']}]  bars {s['bar0']}-{s['bar1']}  energy {s['energy']:.2f}"
                             + ("  (chorus-like)" if s.get("chorus_like") else ""))
            cur_sec, cur_key = b["section"], None
        k = b["key"]
        kn = k.get("name") or key_name(k["tonic"], k["mode"])
        row = [b]
        j = i + 1
        while j < len(bs) and len(row) < cols and bs[j]["section"] == b["section"] and bs[j]["key"]["tonic"] == k["tonic"] \
                and bs[j]["key"]["mode"] == k["mode"]:
            row.append(bs[j])
            j += 1
        if cur_key is not None and kn != cur_key:
            lines.append(f"   key changes to {kn}")
        cur_key = kn
        label = f"{row[0]['n']:>3}" if len(row) == 1 else f"{row[0]['n']:>3}-{row[-1]['n']:<3}"
        body = "".join(f"| {_bar_cell(x):<{w - 2}}" for x in row) + "|"
        t = f"  {_mmss(row[0]['t0']):>6}" if times else ""
        lines.append(f"{label:<7}{body}{t}")
        i = j
    lines.append("")
    # what is known besides chords
    roles = (sheet.get("feel") or {}).get("roles", {})
    measured = {r: f for r, f in roles.items() if f.get("n", 0) > 0}
    if measured:
        lines.append("feel: measured from the song for " + ", ".join(f"{r} ({f['n']} hits)" for r, f in measured.items()))
    else:
        lines.append(f"feel: not measured: stated defaults (every offset 0, {DEFAULT_JITTER_MS:g} ms of jitter, straight) will be used")
    h = sheet.get("hits") or {}
    counts = [f"{r} {len(v)}" for r, v in h.items() if v]
    lines.append("hits: " + (", ".join(counts) if counts else "none read"))
    v = sheet.get("vocal") or {}
    if v.get("known") or v.get("phrases"):
        lines.append(f"vocal: {len(v.get('phrases', []))} phrases, {len(gaps(sheet))} gaps")
    else:
        lines.append("vocal: not read")
    ok, msgs = readiness(sheet)
    for m in msgs:
        lines.append("note: " + m)
    for q in sheet.get("questions") or []:
        lines.append("question: " + (q if isinstance(q, str) else q.get("text", "")))
    return "\n".join(lines)
