"""Score-First Sketch: parse ABC-notation melody and chord symbols into editable MIDI clips.

Designed for the editable ABC-notation score that ACE Music V1 Flash writes (local-only;
never run ACE Music V1 Flash as a hosted service without checking its Community License).
Pure Python, zero external dependencies, Python 3.9+.

What it reads (a practical subset of ABC 2.1):

* header fields ``T:`` title, ``M:`` meter (``C`` and ``C|`` too), ``L:`` unit note length,
  ``Q:`` tempo (``Q:1/4=120``, ``Q:3/8=80``, ``Q:120``), ``K:`` key with mode
  (``K:G``, ``K:Am``, ``K:D dor``, ``K:Bb mix`` ...) and ``V:`` voices; the same fields inline as ``[K:D]``;
* notes with accidentals (``^`` ``^^`` ``_`` ``__`` ``=``) that last to the end of the bar,
  the key signature, octave marks (``,`` and ``'``), lengths (``A2`` ``A/`` ``A//`` ``A3/2``),
  ties (``A2-A2``), broken rhythm (``A>B`` ``A<B``), tuplets (``(3ABC``), bracket chords
  (``[CEG]2``), rests (``z`` ``x``) and whole-bar rests (``Z2``);
* chord symbols in quotes (``"Am7"`` ``"F#maj7"`` ``"G/B"``); annotations (``"^Chorus"``) are skipped.

Decorations (``!trill!`` ``+fermata+``), grace notes (``{g}``), lyrics (``w:``) and comments (``%``) are ignored.

The output is deterministic (exact fractions inside, rounded floats outside), and the input and the
output are capped (:data:`MAX_ABC_CHARS`, :data:`MAX_NOTES`, :data:`MAX_CHORD_SYMBOLS`, :data:`MAX_TOTAL_BEATS`)
so a huge or hostile score cannot use unbounded time or memory.
"""
from __future__ import annotations

import math
import re
from fractions import Fraction
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------------------------- limits

MAX_ABC_CHARS = 100_000        # longer text is cut here (a long folk tune book page is ~20k)
MAX_NOTES = 10_000             # melody notes kept; parsing stops after this many
MAX_CHORD_SYMBOLS = 2_000      # chord symbols kept
MAX_TOTAL_BEATS = 16_384       # 4096 bars of 4/4; parsing stops past this point
_MAX_LENGTH_UNITS = 64         # one note or rest is at most 64 unit lengths (A64)
_MAX_REST_BARS = 256           # Z256 at most

DEFAULT_TITLE = "ACE Score Sketch"
LICENSE_NOTE = "ACE Music V1 Flash is local-only (check ACE Community License before any hosted use)."

# ---------------------------------------------------------------------------------------------- pitch tables

# Base MIDI pitch for uppercase C..B (octave 4: C4=60); lowercase is one octave higher.
_NOTE_BASE: dict[str, int] = {"C": 60, "D": 62, "E": 64, "F": 65, "G": 67, "A": 69, "B": 71}

# Chord intervals (semitones from root) for common ABC guitar / lead-sheet symbols.
# Keys are matched case-sensitively first (so "M7" is major seventh, "m7" minor seventh), then lower-cased.
_CHORD_INTERVALS: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7),
    "M": (0, 4, 7),
    "maj": (0, 4, 7),
    "m": (0, 3, 7),
    "min": (0, 3, 7),
    "-": (0, 3, 7),
    "dim": (0, 3, 6),
    "o": (0, 3, 6),
    "°": (0, 3, 6),
    "aug": (0, 4, 8),
    "+": (0, 4, 8),
    "sus": (0, 5, 7),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "5": (0, 7),
    "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "7": (0, 4, 7, 10),
    "7sus4": (0, 5, 7, 10),
    "M7": (0, 4, 7, 11),
    "maj7": (0, 4, 7, 11),
    "Δ": (0, 4, 7, 11),
    "Δ7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "min7": (0, 3, 7, 10),
    "-7": (0, 3, 7, 10),
    "mmaj7": (0, 3, 7, 11),
    "m7b5": (0, 3, 6, 10),
    "ø": (0, 3, 6, 10),
    "ø7": (0, 3, 6, 10),
    "dim7": (0, 3, 6, 9),
    "o7": (0, 3, 6, 9),
    "°7": (0, 3, 6, 9),
    "add9": (0, 4, 7, 14),
    "9": (0, 4, 7, 10, 14),
    "M9": (0, 4, 7, 11, 14),
    "maj9": (0, 4, 7, 11, 14),
    "m9": (0, 3, 7, 10, 14),
    "11": (0, 4, 7, 10, 14, 17),
    "13": (0, 4, 7, 10, 14, 21),
}

_LETTER_PC: dict[str, int] = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}

# Position on the circle of fifths of each major key (sharps positive, flats negative).
_MAJOR_FIFTHS: dict[str, int] = {
    "C": 0, "G": 1, "D": 2, "A": 3, "E": 4, "B": 5, "F#": 6, "C#": 7, "G#": 8, "D#": 9, "A#": 10, "E#": 11, "B#": 12,
    "F": -1, "Bb": -2, "Eb": -3, "Ab": -4, "Db": -5, "Gb": -6, "Cb": -7, "Fb": -8,
}
# Mode -> fifths away from the major key on the same tonic (first three letters, lower case).
_MODE_FIFTHS: dict[str, int] = {
    "": 0, "maj": 0, "ion": 0, "lyd": 1, "mix": -1, "dor": -2, "m": -3, "min": -3, "aeo": -3, "phr": -4, "loc": -5,
}
_SHARP_ORDER = "FCGDAEB"
_FLAT_ORDER = "BEADGCF"

# ---------------------------------------------------------------------------------------------- tokenizer

_LEN = r"\d{0,4}(?:/+\d{0,4})?"                  # ABC length suffix: '', '2', '/', '//', '3/2', '/4'
_NOTE = r"(?:\^{1,2}|_{1,2}|=)?[A-Ga-g][,']{0,8}" + _LEN
_TOKEN_RE = re.compile(
    r'"(?P<sym>[^"]{0,64})"'                                          # chord symbol or annotation
    r"|\[(?P<field>[A-Za-z]):(?P<fval>[^\]]{0,200})\]"                # inline field [K:G]
    r"|\[(?P<chord>(?:" + _NOTE + r"-?){1,16})\](?P<clen>" + _LEN + r")(?P<ctie>-?)"   # [CEG]2
    r"|(?P<acc>\^{1,2}|_{1,2}|=)?(?P<letter>[A-Ga-g])(?P<oct>[,']{0,8})(?P<len>" + _LEN + r")(?P<tie>-?)"
    r"|(?P<rest>[zx])(?P<rlen>" + _LEN + r")"
    r"|Z(?P<zbars>\d{0,3})"
    r"|(?P<bar>\|)"
    r"|(?P<broken>>{1,3}|<{1,3})"
    r"|\((?P<tuplet>[2-9])"
)
_CHORD_NOTE_RE = re.compile(r"(?P<acc>\^{1,2}|_{1,2}|=)?(?P<letter>[A-Ga-g])(?P<oct>[,']{0,8})(?P<len>" + _LEN + r")(?P<tie>-?)")
_STRIP_RE = re.compile(r"![^!\n]{0,40}!|\+[A-Za-z]{1,20}\+|\{[^}\n]{0,200}\}")   # decorations and grace notes
_FIELD_LINE_RE = re.compile(r"^([A-Za-z+]):(.*)$")


def _length(spec: str, unit: Fraction) -> Fraction:
    """Convert an ABC length suffix (e.g. '', '2', '/2', '3/2', '/', '//') into beats (a quarter note = 1 beat)."""
    if not spec:
        return unit
    if "/" not in spec:
        num = int(spec) if spec.isdigit() else 1
        return unit * max(Fraction(1, 16), Fraction(min(num, _MAX_LENGTH_UNITS)))
    num_s, rest = spec.split("/", 1)
    slashes = 1 + len(rest) - len(rest.lstrip("/"))
    den_s = rest.lstrip("/")
    num = int(num_s) if num_s.isdigit() else 1
    if den_s.isdigit() and int(den_s) > 0:
        den = int(den_s)
    else:
        den = 2 ** min(slashes, 6)         # '/' halves, '//' quarters ...
    value = Fraction(min(num, _MAX_LENGTH_UNITS), den)
    return unit * max(Fraction(1, 64), min(Fraction(_MAX_LENGTH_UNITS), value))


def _parse_fraction(spec: str, default_beats: float) -> float:
    """Float form of :func:`_length` (kept for callers of the first version)."""
    unit = Fraction(default_beats).limit_denominator(1024) if math.isfinite(default_beats) and default_beats > 0 else Fraction(1, 2)
    return float(_length(spec, unit))


def _root_pc(name: str) -> int | None:
    if not name or name[0] not in _LETTER_PC:
        return None
    pc = _LETTER_PC[name[0]]
    for ch in name[1:]:
        if ch in "#♯":
            pc += 1
        elif ch in "b♭":
            pc -= 1
    return pc % 12


def _chord_pitches(symbol: str, base_octave_midi: int = 48) -> list[int]:
    """Turn a chord symbol like 'Am7', 'F#maj7' or 'G/B' into MIDI pitches around C3 (48).

    A slash bass note (``G/B``) is added an octave below the chord. Annotations and unknown symbols give ``[]``.
    """
    s = (symbol or "").strip()
    if not s:
        return []
    bass_pc = None
    if "/" in s:
        s, bass = s.split("/", 1)
        s = s.strip()
        m_bass = re.match(r"^([A-G](?:#|b|♯|♭)?)\s*$", bass.strip())
        if m_bass:
            bass_pc = _root_pc(m_bass.group(1))
    m = re.match(r"^([A-G](?:#|b|♯|♭)?)(.*)$", s)
    if not m:
        return []
    root_pc = _root_pc(m.group(1))
    if root_pc is None:
        return []
    qual_raw = m.group(2).strip().replace("(", "").replace(")", "")
    intervals = _CHORD_INTERVALS.get(qual_raw)
    if intervals is None:
        qual = qual_raw.lower()
        intervals = _CHORD_INTERVALS.get(qual)
        if intervals is None:
            if qual.startswith(("dim", "o", "°")):
                intervals = _CHORD_INTERVALS["dim"]
            elif qual.startswith(("m", "-")) and not qual.startswith("maj"):
                intervals = _CHORD_INTERVALS["m"]
            else:
                intervals = _CHORD_INTERVALS[""]
    pitches = [base_octave_midi + root_pc + iv for iv in intervals]
    if bass_pc is not None:
        pitches.insert(0, base_octave_midi - 12 + bass_pc)
    return [max(0, min(127, p)) for p in pitches]


def key_signature(key: str) -> dict[str, int]:
    """Alterations ('F' -> +1, 'B' -> -1 ...) of an ABC ``K:`` value such as 'G', 'Am', 'D dor', 'Bb mix' or 'none'."""
    k = (key or "").strip()
    m = re.match(r"^([A-G])([#b]?)\s*([A-Za-z]*)", k)
    if not m:
        return {}
    tonic = m.group(1) + m.group(2)
    mode = m.group(3).lower()
    mode_key = "m" if mode == "m" else mode[:3]
    if mode_key not in _MODE_FIFTHS:
        mode_key = ""                      # 'exp', 'HP' and unknown words: as major
    fifths = _MAJOR_FIFTHS.get(tonic, 0) + _MODE_FIFTHS[mode_key]
    fifths = max(-7, min(7, fifths))
    if mode.startswith("exp"):
        fifths = 0                         # 'K:D exp ^f ^c': only the accidentals written after it
    sig: dict[str, int] = {}
    if fifths > 0:
        for letter in _SHARP_ORDER[:fifths]:
            sig[letter] = 1
    elif fifths < 0:
        for letter in _FLAT_ORDER[:-fifths]:
            sig[letter] = -1
    # explicit accidentals after the key: 'K:D exp ^f _b'
    for acc, letter in re.findall(r"(?:^|\s)(\^{1,2}|_{1,2}|=)([A-Ga-g])(?=\s|$)", k[m.end():]):
        sig[letter.upper()] = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc]
    return sig


def _beats_per_bar(meter: str) -> Fraction:
    m = meter.strip()
    if m == "C":
        return Fraction(4)
    if m == "C|":
        return Fraction(2)
    mm = re.match(r"^(\d{1,2})(?:\+\d{1,2})*\s*/\s*(\d{1,2})$", m)
    if mm and int(mm.group(2)) > 0:
        num = sum(int(x) for x in re.findall(r"\d{1,2}", m.split("/", 1)[0]))
        return max(Fraction(1, 4), min(Fraction(64), Fraction(num * 4, int(mm.group(2)))))
    return Fraction(4)


def _tempo(val: str) -> float | None:
    """Quarter-note BPM from a ``Q:`` value; ``Q:3/8=80`` is 80 dotted quarters, so 120 quarter notes."""
    m = re.search(r"((?:\d{1,2}/\d{1,3}\s*)+)=\s*(\d{1,4}(?:\.\d{1,3})?)", val)
    if m:
        try:
            beat = sum((Fraction(int(a), int(b)) for a, b in re.findall(r"(\d{1,2})/(\d{1,3})", m.group(1)) if int(b) > 0),
                       Fraction(0))
            bpm = float(m.group(2)) * float(beat * 4)
        except (ValueError, ZeroDivisionError):
            return None
    else:
        m2 = re.search(r"(?<![\d/])(\d{1,4}(?:\.\d{1,3})?)\s*$", val.strip())
        if not m2:
            return None
        bpm = float(m2.group(1))
    if not math.isfinite(bpm) or bpm <= 0:
        return None
    return max(30.0, min(300.0, bpm))


class _Voice:
    __slots__ = ("cursor", "bar_acc", "last_note", "last_dur", "pending_tie", "broken", "tuplet_left", "tuplet_factor")

    def __init__(self) -> None:
        self.cursor = Fraction(0)
        self.last_dur = Fraction(0)
        self.bar_acc: dict[int, int] = {}        # natural pitch -> alteration, until the next bar line
        self.last_note: list[dict[str, Any]] = []  # the notes of the last note or chord (for ties / broken rhythm)
        self.pending_tie: list[dict[str, Any]] = []
        self.broken: Fraction | None = None      # factor for the next note after 'A>B'
        self.tuplet_left = 0
        self.tuplet_factor = Fraction(1)


def parse_abc_score(abc_text: str, *, max_chars: int = MAX_ABC_CHARS) -> dict[str, Any]:
    """Parse an ABC-notation string into metadata, melody notes, and chord notes.

    Returns::

        {
          "title": str, "bpm": float, "meter": str, "key": str, "default_note_beats": float,
          "melody": [{"pitch": int, "start_beat": float, "duration_beats": float, "velocity": int}],
          "chords": [{"pitch": int, "start_beat": float, "duration_beats": float, "velocity": int}],
          "total_beats": float, "truncated": bool, "warnings": [str],
        }

    Beats are quarter notes. Anything that is not text is read as an empty score.
    """
    title = DEFAULT_TITLE
    bpm = 120.0
    meter = "4/4"
    key = "C"
    unit = Fraction(1, 2)          # L:1/8 -> half a quarter-note beat
    unit_set = False
    sig: dict[str, int] = {}
    warnings: list[str] = []
    truncated = False

    text = abc_text if isinstance(abc_text, str) else ""
    limit = max(0, int(max_chars)) if isinstance(max_chars, int) and not isinstance(max_chars, bool) else MAX_ABC_CHARS
    limit = min(limit, MAX_ABC_CHARS)
    if len(text) > limit:
        text = text[:limit]
        truncated = True
        warnings.append(f"The score was longer than {limit} characters; only the first {limit} were read.")

    voices: dict[str, _Voice] = {"1": _Voice()}
    voice = voices["1"]
    melody: list[dict[str, Any]] = []
    chord_events: list[tuple[Fraction, list[int]]] = []
    stopped = False

    def set_field(tag: str, val: str) -> None:
        nonlocal title, meter, key, unit, unit_set, sig, bpm, voice
        tag = tag.upper()
        val = val.strip()
        if tag == "T" and val and title == DEFAULT_TITLE:
            title = val[:200]
        elif tag == "M" and val:
            meter = val[:20]
            if not unit_set and not melody:  # ABC: without L:, a meter under 0.75 uses 1/16
                bpb = _beats_per_bar(meter)
                unit = Fraction(1, 4) if bpb < 3 and meter not in ("C", "C|") and "/" in meter else Fraction(1, 2)
        elif tag == "K" and val:
            key = val.split("%", 1)[0].strip()[:40] or key
            sig = key_signature(key)
        elif tag == "L" and "/" in val:
            mm = re.match(r"^\s*(\d{1,3})\s*/\s*(\d{1,3})", val)
            if mm and int(mm.group(1)) > 0 and int(mm.group(2)) > 0:
                unit = max(Fraction(1, 16), min(Fraction(8), Fraction(int(mm.group(1)) * 4, int(mm.group(2)))))
                unit_set = True
        elif tag == "Q" and val:
            q = _tempo(val)
            if q is not None:
                bpm = q
        elif tag == "V" and val:
            vid = val.split()[0][:32]
            if vid not in voices:
                if len(voices) >= 16:
                    return
                voices[vid] = _Voice()
            voice = voices[vid]

    def place(pitches: list[tuple[int, int]], dur: Fraction, tie_out: bool) -> None:
        """Write one note or chord (pitches as (natural pitch, sounding pitch)) at the voice's cursor."""
        nonlocal stopped
        v = voice
        if v.tuplet_left > 0:
            dur *= v.tuplet_factor
            v.tuplet_left -= 1
        if v.broken is not None:
            dur *= v.broken
            v.broken = None
        placed: list[dict[str, Any]] = []
        tied_from = {n["pitch"]: n for n in v.pending_tie}
        for _natural, sounding in pitches:
            prev = tied_from.get(sounding)
            if prev is not None and prev["_end"] == v.cursor:
                prev["_dur"] += dur
                prev["_end"] += dur
                placed.append(prev)
                continue
            if len(melody) >= MAX_NOTES:
                stopped = True
                return
            n = {"pitch": sounding, "_start": v.cursor, "_dur": dur, "_end": v.cursor + dur, "velocity": 96}
            melody.append(n)
            placed.append(n)
        v.last_note = placed
        v.last_dur = dur
        v.pending_tie = placed if tie_out else []
        v.cursor += dur

    def sounding_pitch(acc: str, letter: str, octs: str) -> tuple[int, int]:
        natural = _NOTE_BASE[letter.upper()] + (12 if letter.islower() else 0)
        natural += 12 * octs.count("'") - 12 * octs.count(",")
        v = voice
        if acc:
            alter = {"^": 1, "^^": 2, "_": -1, "__": -2, "=": 0}[acc]
            v.bar_acc[natural] = alter
        elif natural in v.bar_acc:
            alter = v.bar_acc[natural]
        else:
            alter = sig.get(letter.upper(), 0)
        return natural, max(0, min(127, natural + alter))

    for raw_line in text.splitlines():
        if stopped:
            break
        line = raw_line.split("%", 1)[0].strip()
        if not line:
            continue
        fm = _FIELD_LINE_RE.match(line)
        if fm and not (len(line) > 2 and line[1] == ":" and line[2] in "|:"):   # 'A:|' is music, not a field
            set_field(fm.group(1), fm.group(2))
            continue
        line = _STRIP_RE.sub(" ", line)
        for m in _TOKEN_RE.finditer(line):
            if voice.cursor > MAX_TOTAL_BEATS:
                stopped = True
            if stopped:
                break
            g = m.group
            if g("sym") is not None:
                sym = g("sym").strip()
                if not sym or sym[0] in "^_<>@":
                    continue                     # an annotation, not a chord
                pitches = _chord_pitches(sym)
                if not pitches:
                    continue
                if chord_events and chord_events[-1][0] == voice.cursor:
                    chord_events[-1] = (voice.cursor, pitches)      # two symbols on one beat: the last one sounds
                elif len(chord_events) >= MAX_CHORD_SYMBOLS:
                    stopped = True
                else:
                    chord_events.append((voice.cursor, pitches))
            elif g("field") is not None:
                set_field(g("field"), g("fval"))
            elif g("chord") is not None:
                notes = list(_CHORD_NOTE_RE.finditer(g("chord")))
                if not notes:
                    continue
                first_len = _length(notes[0].group("len") or "", unit)
                dur = first_len * (_length(g("clen"), Fraction(1)) if g("clen") else 1)
                pitches = [sounding_pitch(n.group("acc") or "", n.group("letter"), n.group("oct") or "") for n in notes]
                tie = bool(g("ctie")) or any(n.group("tie") for n in notes)
                place(pitches, dur, tie)
            elif g("letter") is not None:
                p = sounding_pitch(g("acc") or "", g("letter"), g("oct") or "")
                place([p], _length(g("len") or "", unit), bool(g("tie")))
            elif g("rest") is not None:
                dur = _length(g("rlen") or "", unit)
                if voice.tuplet_left > 0:
                    dur *= voice.tuplet_factor
                    voice.tuplet_left -= 1
                if voice.broken is not None:
                    dur *= voice.broken
                    voice.broken = None
                voice.cursor += dur
                voice.last_note, voice.pending_tie = [], []
            elif g("zbars") is not None:
                bars = int(g("zbars")) if g("zbars") else 1
                voice.cursor += _beats_per_bar(meter) * max(1, min(bars, _MAX_REST_BARS))
                voice.last_note, voice.pending_tie = [], []
            elif g("bar") is not None:
                voice.bar_acc = {}
                voice.last_note = []
            elif g("broken") is not None:
                depth = len(g("broken"))
                short = Fraction(1, 2 ** depth)
                long_ = 2 - short
                first, second = (long_, short) if g("broken")[0] == ">" else (short, long_)
                prev = voice.last_note
                if prev and voice.broken is None:
                    extra = voice.last_dur * (first - 1)
                    if all(n["_dur"] + extra > 0 for n in prev) and voice.cursor + extra >= 0:
                        for n in prev:
                            n["_dur"] += extra
                            n["_end"] += extra
                        voice.cursor += extra
                        voice.broken = second
                    voice.last_note = []
            elif g("tuplet") is not None:
                p = int(g("tuplet"))
                q = {2: 3, 3: 2, 4: 3, 6: 2, 8: 3}.get(p, 2)
                voice.tuplet_left = p
                voice.tuplet_factor = Fraction(q, p)

    if stopped:
        truncated = True
        warnings.append(f"The score was cut short: at most {MAX_NOTES} notes, {MAX_CHORD_SYMBOLS} chord symbols "
                        f"and {MAX_TOTAL_BEATS} beats are read.")

    end = max((v.cursor for v in voices.values()), default=Fraction(0))
    end = max(end, max((n["_end"] for n in melody), default=Fraction(0)))
    has_content = bool(melody or chord_events)
    total = max(end, Fraction(4)) if has_content else Fraction(0)

    melody = [n for n in melody if n["_dur"] > 0 and n["_start"] >= 0]
    melody.sort(key=lambda n: (n["_start"], n["pitch"]))
    melody_out = [{"pitch": n["pitch"], "start_beat": round(float(n["_start"]), 4),
                   "duration_beats": round(float(n["_dur"]), 4), "velocity": n["velocity"]} for n in melody]

    # Expand chord symbols into sustained chord notes until the next symbol (or the end of the piece).
    chord_events.sort(key=lambda e: e[0])
    chords: list[dict[str, Any]] = []
    for idx, (start_b, pitches) in enumerate(chord_events):
        end_b = chord_events[idx + 1][0] if idx + 1 < len(chord_events) else total
        dur = max(Fraction(1, 2), end_b - start_b)
        for p in pitches:
            chords.append({"pitch": p, "start_beat": round(float(start_b), 4),
                           "duration_beats": round(float(dur), 4), "velocity": 78})

    return {
        "title": title,
        "bpm": bpm,
        "meter": meter,
        "key": key,
        "default_note_beats": float(unit),
        "melody": melody_out,
        "chords": chords,
        "total_beats": round(float(total), 4),
        "truncated": truncated,
        "warnings": warnings,
    }


def score_to_midi_clips(abc_text: str, *, max_chars: int = MAX_ABC_CHARS) -> dict[str, Any]:
    """Convert an ABC-notation score into HypnoDAW-ready editable MIDI clip specs (Melody and Chords).

    ``ok`` is False, with an ``error`` sentence, when the text has no notes and no chord symbols.
    """
    parsed = parse_abc_score(abc_text, max_chars=max_chars)
    clips: list[dict[str, Any]] = []
    if parsed["melody"]:
        clips.append({
            "name": f"{parsed['title']} · Melody",
            "role": "melody",
            "start_beat": 0.0,
            "length_beats": parsed["total_beats"],
            "notes": parsed["melody"],
        })
    if parsed["chords"]:
        clips.append({
            "name": f"{parsed['title']} · Chords",
            "role": "chords",
            "start_beat": 0.0,
            "length_beats": parsed["total_beats"],
            "notes": parsed["chords"],
        })
    out: dict[str, Any] = {
        "ok": bool(clips),
        "title": parsed["title"],
        "bpm": parsed["bpm"],
        "meter": parsed["meter"],
        "key": parsed["key"],
        "total_beats": parsed["total_beats"],
        "clips": clips,
        "truncated": parsed["truncated"],
        "warnings": parsed["warnings"],
        "license_note": LICENSE_NOTE,
    }
    if not clips:
        out["error"] = "No notes or chord symbols were found in the ABC text."
    return out


def read_abc_file(path: str | Path, *, max_chars: int = MAX_ABC_CHARS) -> str:
    """Read an ``.abc`` file as UTF-8 (bad bytes replaced), never more than ``max_chars`` characters."""
    limit = max(0, min(int(max_chars), MAX_ABC_CHARS))
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read(limit + 1)


def abc_file_to_midi_clips(path: str | Path, *, max_chars: int = MAX_ABC_CHARS) -> dict[str, Any]:
    """:func:`score_to_midi_clips` for a file on disk (UTF-8, capped at ``max_chars``)."""
    return score_to_midi_clips(read_abc_file(path, max_chars=max_chars), max_chars=max_chars)
