"""Score-First Sketch: parse ABC-notation melody and chord symbols into editable MIDI clips.

Designed for ACE Music V1 Flash's editable ABC-notation score output (local-only;
never run ACE Music V1 Flash as a hosted service without checking its Community License).
Pure Python, zero external dependencies.
"""
from __future__ import annotations

import re
from typing import Any

# Base MIDI pitch for uppercase C..B (octave 4: C4=60)
_NOTE_BASE: dict[str, int] = {
    "C": 60,
    "D": 62,
    "E": 64,
    "F": 65,
    "G": 67,
    "A": 69,
    "B": 71,
}

# Chord intervals (semitones from root) for common ABC guitar/lead-sheet symbols
_CHORD_INTERVALS: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7),
    "maj": (0, 4, 7),
    "m": (0, 3, 7),
    "min": (0, 3, 7),
    "dim": (0, 3, 6),
    "aug": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "min7": (0, 3, 7, 10),
    "dim7": (0, 3, 6, 9),
    "add9": (0, 4, 7, 14),
    "9": (0, 4, 7, 10, 14),
}

_ROOT_SEMITONES: dict[str, int] = {
    "C": 0, "C#": 1, "Db": 1,
    "D": 2, "D#": 3, "Eb": 3,
    "E": 4,
    "F": 5, "F#": 6, "Gb": 6,
    "G": 7, "G#": 8, "Ab": 8,
    "A": 9, "A#": 10, "Bb": 10,
    "B": 11,
}

_TOKEN_RE = re.compile(
    r'"([^"]+)"'                              # 1: chord symbol e.g. "Am7"
    r'|(\^{1,2}|_{1,2}|=)?([A-Ga-g])([,\']*)(\d*(?:/\d*)?)'  # 2-6: note
    r'|([zx])(\d*(?:/\d*)?)'                  # 7-8: rest
)


def _parse_fraction(spec: str, default_beats: float) -> float:
    """Convert an ABC duration suffix (e.g. '', '2', '/2', '3/2', '/') into beats."""
    if not spec:
        return default_beats
    if "/" not in spec:
        try:
            return default_beats * max(0.0625, float(spec))
        except ValueError:
            return default_beats
    num_s, den_s = spec.split("/", 1)
    num = float(num_s) if num_s else 1.0
    den = float(den_s) if den_s else 2.0
    if den <= 0:
        den = 2.0
    return default_beats * max(0.0625, num / den)


def _chord_pitches(symbol: str, base_octave_midi: int = 48) -> list[int]:
    """Turn a chord symbol like 'Am7' or 'F#maj7' into MIDI pitches around C3 (48)."""
    s = symbol.strip()
    if not s:
        return []
    # Strip bass slash if present (e.g. G/B)
    s = s.split("/", 1)[0].strip()
    m = re.match(r"^([A-G][#b]?)(.*)$", s)
    if not m:
        return []
    root_name, qual = m.group(1), m.group(2).strip().lower()
    root_pc = _ROOT_SEMITONES.get(root_name)
    if root_pc is None:
        return []
    intervals = _CHORD_INTERVALS.get(qual)
    if intervals is None:
        intervals = _CHORD_INTERVALS["m"] if qual.startswith("m") and not qual.startswith("maj") else _CHORD_INTERVALS[""]
    return [base_octave_midi + root_pc + iv for iv in intervals]


def parse_abc_score(abc_text: str) -> dict[str, Any]:
    """Parse an ABC-notation string into metadata, melody notes, and chord notes.

    Returns:
        {
          "title": str,
          "bpm": float,
          "meter": str,
          "key": str,
          "default_note_beats": float,
          "melody": [{"pitch": int, "start_beat": float, "duration_beats": float, "velocity": int}],
          "chords": [{"pitch": int, "start_beat": float, "duration_beats": float, "velocity": int}],
          "total_beats": float,
        }
    """
    title = "ACE Score Sketch"
    bpm = 120.0
    meter = "4/4"
    key = "C"
    default_note_beats = 0.5  # L:1/8 -> half a quarter-note beat

    body_lines: list[str] = []
    for raw_line in (abc_text or "").splitlines():
        line = raw_line.split("%", 1)[0].strip()
        if not line:
            continue
        if len(line) >= 2 and line[1] == ":" and line[0].isalpha():
            tag, val = line[0].upper(), line[2:].strip()
            if tag == "T" and val:
                title = val
            elif tag == "M" and val:
                meter = val
            elif tag == "K" and val:
                key = val
            elif tag == "L" and "/" in val:
                try:
                    n_s, d_s = val.split("/", 1)
                    # Quarter note = 1.0 beat -> 1/8 = 0.5 beats, 1/4 = 1.0 beat
                    default_note_beats = 4.0 * (float(n_s) / float(d_s))
                except (ValueError, ZeroDivisionError):
                    pass
            elif tag == "Q" and val:
                m_q = re.search(r"(\d+(?:\.\d+)?)\s*$", val)
                if m_q:
                    try:
                        bpm = max(30.0, min(300.0, float(m_q.group(1))))
                    except ValueError:
                        pass
        else:
            body_lines.append(line)

    body = " ".join(body_lines)
    melody: list[dict[str, Any]] = []
    chord_events: list[tuple[float, list[int]]] = []
    cursor = 0.0

    for m in _TOKEN_RE.finditer(body):
        chord_sym = m.group(1)
        if chord_sym is not None:
            pitches = _chord_pitches(chord_sym)
            if pitches:
                chord_events.append((cursor, pitches))
            continue

        note_letter = m.group(3)
        if note_letter is not None:
            acc = m.group(2) or ""
            oct_marks = m.group(4) or ""
            dur_spec = m.group(5) or ""

            base = _NOTE_BASE[note_letter.upper()]
            if note_letter.islower():
                base += 12
            for ch in oct_marks:
                if ch == "'":
                    base += 12
                elif ch == ",":
                    base -= 12
            if acc == "^":
                base += 1
            elif acc == "^^":
                base += 2
            elif acc == "_":
                base -= 1
            elif acc == "__":
                base -= 2

            pitch = max(0, min(127, base))
            dur = _parse_fraction(dur_spec, default_note_beats)
            melody.append({
                "pitch": pitch,
                "start_beat": round(cursor, 4),
                "duration_beats": round(dur, 4),
                "velocity": 96,
            })
            cursor += dur
            continue

        rest_letter = m.group(7)
        if rest_letter is not None:
            dur = _parse_fraction(m.group(8) or "", default_note_beats)
            cursor += dur

    # Expand chord events into sustained chord notes until the next chord (or end of piece)
    chords: list[dict[str, Any]] = []
    total_beats = max(cursor, 4.0)
    for idx, (start_b, pitches) in enumerate(chord_events):
        end_b = chord_events[idx + 1][0] if idx + 1 < len(chord_events) else total_beats
        dur = max(0.5, round(end_b - start_b, 4))
        for p in pitches:
            chords.append({
                "pitch": max(0, min(127, p)),
                "start_beat": round(start_b, 4),
                "duration_beats": dur,
                "velocity": 78,
            })

    return {
        "title": title,
        "bpm": bpm,
        "meter": meter,
        "key": key,
        "default_note_beats": default_note_beats,
        "melody": melody,
        "chords": chords,
        "total_beats": round(total_beats, 4),
    }


def score_to_midi_clips(abc_text: str) -> dict[str, Any]:
    """Convert an ABC-notation score into HypnoDAW-ready editable MIDI clip specs."""
    parsed = parse_abc_score(abc_text)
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
    return {
        "ok": True,
        "title": parsed["title"],
        "bpm": parsed["bpm"],
        "meter": parsed["meter"],
        "key": parsed["key"],
        "total_beats": parsed["total_beats"],
        "clips": clips,
        "license_note": "ACE Music V1 Flash is local-only (check ACE Community License before any hosted use).",
    }
