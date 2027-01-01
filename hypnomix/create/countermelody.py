"""Clean-room voice-led countermelody and accompaniment generator.

100% original MIT pure-Python implementation with zero third-party code reuse.
Inspects an existing melody note list plus optional chord progression, key, scale, role,
and Scala microtuning, then generates deterministic, musically coherent companion MIDI
parts using classical voice-leading heuristics:

- Contrary and oblique motion preference against the melody contour, avoiding parallel
  perfect fifths and octaves whenever a consonant alternative exists.
- Complementary rhythmic phrasing that answers sustained melody notes and rests rather
  than colliding on every melody onset.
- Role-specific register separation:
    * ``countermelody`` — independent melodic line in a complementary tessitura.
    * ``harmony_3rd`` — diatonic thirds/sixths tracking the melody.
    * ``bass_counterpoint`` — chord-anchored bass line in MIDI ``36..55`` with contrary motion.
    * ``arp_pad`` — voice-led chord-tone arpeggio / pad accompaniment.
- Optional Scala ``.scl`` microtuning metadata (``cents_offset``, ``hz``, ``bend_14bit``)
  attached to every generated note.
"""
from __future__ import annotations

import math
import re
from typing import Any

from hypnomix.create.scala_tuning import (
    DEFAULT_ROOT_HZ,
    DEFAULT_ROOT_MIDI,
    ScalaScale,
    midi_note_to_pitch_bend,
)

MAX_INPUT_NOTES = 4096
MAX_OUTPUT_NOTES = 8192
MAX_CHORDS = 1024
MAX_TIMELINE_BEATS = 2048.0
MIN_DURATION_BEATS = 0.0625
BASS_MIN_MIDI = 36
BASS_MAX_MIDI = 55

VALID_ROLES: tuple[str, ...] = (
    "countermelody",
    "harmony_3rd",
    "bass_counterpoint",
    "arp_pad",
)

ROOT_NAMES: tuple[str, ...] = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
_ROOT_ALIASES: dict[str, int] = {
    "C": 0, "B#": 0,
    "C#": 1, "DB": 1,
    "D": 2,
    "D#": 3, "EB": 3,
    "E": 4, "FB": 4,
    "F": 5, "E#": 5,
    "F#": 6, "GB": 6,
    "G": 7,
    "G#": 8, "AB": 8,
    "A": 9,
    "A#": 10, "BB": 10,
    "B": 11, "CB": 11,
}

SCALES: dict[str, tuple[int, ...]] = {
    "Major": (0, 2, 4, 5, 7, 9, 11),
    "Minor": (0, 2, 3, 5, 7, 8, 10),
    "Dorian": (0, 2, 3, 5, 7, 9, 10),
    "Phrygian": (0, 1, 3, 5, 7, 8, 10),
    "Lydian": (0, 2, 4, 6, 7, 9, 11),
    "Mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "Harmonic Minor": (0, 2, 3, 5, 7, 8, 11),
    "Pentatonic Minor": (0, 3, 5, 7, 10),
    "Pentatonic Major": (0, 2, 4, 7, 9),
    "Blues": (0, 3, 5, 6, 7, 10),
}

_SCALE_ALIASES: dict[str, str] = {
    "major": "Major",
    "maj": "Major",
    "ionian": "Major",
    "minor": "Minor",
    "min": "Minor",
    "natural minor": "Minor",
    "natural_minor": "Minor",
    "aeolian": "Minor",
    "dorian": "Dorian",
    "phrygian": "Phrygian",
    "lydian": "Lydian",
    "mixolydian": "Mixolydian",
    "harmonic minor": "Harmonic Minor",
    "harmonic_minor": "Harmonic Minor",
    "pentatonic minor": "Pentatonic Minor",
    "pentatonic_minor": "Pentatonic Minor",
    "minor pentatonic": "Pentatonic Minor",
    "pentatonic major": "Pentatonic Major",
    "pentatonic_major": "Pentatonic Major",
    "major pentatonic": "Pentatonic Major",
    "blues": "Blues",
}

_CHORD_QUALITIES: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7),
    "maj": (0, 4, 7),
    "M": (0, 4, 7),
    "m": (0, 3, 7),
    "min": (0, 3, 7),
    "-": (0, 3, 7),
    "dim": (0, 3, 6),
    "o": (0, 3, 6),
    "aug": (0, 4, 8),
    "+": (0, 4, 8),
    "sus2": (0, 2, 7),
    "sus4": (0, 5, 7),
    "sus": (0, 5, 7),
    "5": (0, 7),
    "6": (0, 4, 7, 9),
    "m6": (0, 3, 7, 9),
    "7": (0, 4, 7, 10),
    "maj7": (0, 4, 7, 11),
    "M7": (0, 4, 7, 11),
    "m7": (0, 3, 7, 10),
    "min7": (0, 3, 7, 10),
    "m7b5": (0, 3, 6, 10),
    "dim7": (0, 3, 6, 9),
    "add9": (0, 4, 7, 14),
    "madd9": (0, 3, 7, 14),
    "9": (0, 4, 7, 10, 14),
    "m9": (0, 3, 7, 10, 14),
}

_CHORD_RE = re.compile(r"^([A-Ga-g])([#b]?)(.*?)(?:/([A-Ga-g][#b]?))?$")

# Classic key-profile weights for lightweight offline key inference when no key is given.
_PROFILE_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
_PROFILE_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def _finite_float(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    try:
        f = float(val)
    except OverflowError:
        return None
    return f if math.isfinite(f) else None


def _finite_int(val: Any) -> int | None:
    f = _finite_float(val)
    if f is None:
        return None
    return int(round(f))


def _sanitize_melody(melody_notes: Any) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate, bound, and sanitize input melody notes into canonical form."""
    if not isinstance(melody_notes, (list, tuple)):
        raise ValueError("melody_notes must be a list of note dictionaries")
    if len(melody_notes) > MAX_INPUT_NOTES:
        raise ValueError(f"melody_notes exceeds maximum of {MAX_INPUT_NOTES} notes (got {len(melody_notes)})")

    warnings: list[str] = []
    skipped = 0
    clean: list[dict[str, Any]] = []

    for item in melody_notes:
        if not isinstance(item, dict):
            skipped += 1
            continue
        raw_pitch = item.get("pitch", item.get("midi", item.get("note")))
        raw_start = item.get("start_beat", item.get("start"))
        raw_dur = item.get("duration_beats", item.get("dur", item.get("duration")))
        raw_vel = item.get("velocity", item.get("vel", 88))

        pitch_i = _finite_int(raw_pitch)
        start_f = _finite_float(raw_start)
        dur_f = _finite_float(raw_dur)
        vel_i = _finite_int(raw_vel)

        if pitch_i is None or start_f is None or dur_f is None or vel_i is None:
            skipped += 1
            continue
        if dur_f <= 0.0:
            skipped += 1
            continue

        # Trim notes starting slightly before beat 0; skip notes wholly before beat 0.
        if start_f < 0.0:
            end_f = start_f + dur_f
            if end_f <= 0.0:
                skipped += 1
                continue
            start_f = 0.0
            dur_f = end_f
        if start_f >= MAX_TIMELINE_BEATS:
            skipped += 1
            continue

        dur_f = min(dur_f, MAX_TIMELINE_BEATS - start_f)
        if dur_f < MIN_DURATION_BEATS:
            dur_f = MIN_DURATION_BEATS

        pitch_i = max(0, min(127, pitch_i))
        vel_i = max(1, min(127, vel_i))
        clean.append(
            {
                "pitch": pitch_i,
                "start_beat": round(start_f, 4),
                "duration_beats": round(dur_f, 4),
                "velocity": vel_i,
            }
        )

    if skipped:
        warnings.append(f"Skipped {skipped} malformed or non-finite melody note(s)")
    clean.sort(key=lambda n: (n["start_beat"], -n["pitch"]))
    return clean, warnings


def _extract_top_line(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse simultaneous melody notes into a clean monophonic top-voice contour."""
    line: list[dict[str, Any]] = []
    for n in notes:
        if line and abs(n["start_beat"] - line[-1]["start_beat"]) < 1e-4:
            if n["pitch"] > line[-1]["pitch"]:
                line[-1] = n
        else:
            line.append(n)
    return line


def _resolve_scale_name(scale: str | None) -> str | None:
    if not scale or not isinstance(scale, str):
        return None
    s = scale.strip()
    if s in SCALES:
        return s
    return _SCALE_ALIASES.get(s.lower().replace("-", " "))


def _infer_key_and_scale(notes: list[dict[str, Any]]) -> tuple[int, str]:
    """Infer root pitch class and Major/Minor scale deterministically from melody histogram."""
    if not notes:
        return 0, "Major"
    hist = [0.0] * 12
    for n in notes:
        hist[n["pitch"] % 12] += n["duration_beats"]
    best_score = -1e9
    best_root = 0
    best_scale = "Major"
    first_pc = notes[0]["pitch"] % 12
    last_pc = notes[-1]["pitch"] % 12
    for root in range(12):
        for scale_name, prof in (("Major", _PROFILE_MAJOR), ("Minor", _PROFILE_MINOR)):
            score = sum(hist[(root + i) % 12] * prof[i] for i in range(12))
            if root == last_pc:
                score += 0.35
            if root == first_pc:
                score += 0.20
            if score > best_score:
                best_score = score
                best_root = root
                best_scale = scale_name
    return best_root, best_scale


def _parse_key_and_scale(
    key: str | None,
    scale: str | None,
    notes: list[dict[str, Any]],
) -> tuple[int, str]:
    """Parse key & scale hints, inferring from melody if omitted."""
    resolved_scale = _resolve_scale_name(scale)
    if not key or not isinstance(key, str) or not key.strip():
        inferred_root, inferred_scale = _infer_key_and_scale(notes)
        return inferred_root, resolved_scale or inferred_scale

    text = key.strip()
    parts = text.split(None, 1)
    head = parts[0]
    tail = parts[1].strip() if len(parts) > 1 else ""

    inferred_from_key = _resolve_scale_name(tail) if tail else None
    if not inferred_from_key and len(head) >= 2 and head.endswith("m") and not head.endswith("dim"):
        root_token = head[:-1]
        inferred_from_key = "Minor"
    else:
        root_token = head

    root_pc = _ROOT_ALIASES.get(root_token.upper())
    if root_pc is None:
        raise ValueError(f"Unrecognized musical key '{key}'")
    final_scale = resolved_scale or inferred_from_key or "Major"
    return root_pc, final_scale


def _parse_chord_symbol(symbol: str) -> dict[str, Any] | None:
    if not isinstance(symbol, str):
        return None
    s = symbol.strip()
    if not s or s.upper() in ("N.C.", "NC", "NONE"):
        return None
    m = _CHORD_RE.match(s)
    if not m:
        return None
    root_name = (m.group(1) + m.group(2)).upper()
    root_pc = _ROOT_ALIASES.get(root_name)
    if root_pc is None:
        return None
    qual = m.group(3).strip()
    intervals = _CHORD_QUALITIES.get(qual) or _CHORD_QUALITIES.get(qual.lower())
    if intervals is None:
        if qual.lower().startswith("m") and not qual.lower().startswith("maj"):
            intervals = (0, 3, 7)
        else:
            intervals = (0, 4, 7)
    bass_pc = root_pc
    if m.group(4):
        bpc = _ROOT_ALIASES.get(m.group(4).upper())
        if bpc is not None:
            bass_pc = bpc
    pcs = tuple(sorted({(root_pc + iv) % 12 for iv in intervals}))
    return {
        "symbol": s,
        "root_pc": root_pc,
        "bass_pc": bass_pc,
        "intervals": intervals,
        "pcs": pcs,
    }


def _resolve_chords(
    chords: Any,
    melody: list[dict[str, Any]],
    root_pc: int,
    scale_intervals: tuple[int, ...],
    total_beats: float,
    beats_per_bar: float,
) -> list[dict[str, Any]]:
    """Normalize explicit chord progression or infer a bar-by-bar diatonic progression."""
    n_bars = max(1, int(math.ceil(max(total_beats, beats_per_bar) / beats_per_bar)))
    out: list[dict[str, Any]] = []

    if isinstance(chords, (list, tuple)):
        if len(chords) > MAX_CHORDS:
            raise ValueError(f"chords exceeds maximum of {MAX_CHORDS} entries (got {len(chords)})")
    if isinstance(chords, (list, tuple)) and chords:
        if all(isinstance(c, str) for c in chords):
            parsed = [_parse_chord_symbol(c) for c in chords]
            valid = [p for p in parsed if p is not None]
            if valid:
                for bar in range(n_bars):
                    c = dict(valid[bar % len(valid)])
                    c["start_beat"] = round(bar * beats_per_bar, 4)
                    c["duration_beats"] = round(beats_per_bar, 4)
                    out.append(c)
                return out
        else:
            cursor = 0.0
            for item in chords:
                if isinstance(item, str):
                    c = _parse_chord_symbol(item)
                    if c is None:
                        cursor += beats_per_bar
                        continue
                    c["start_beat"] = round(cursor, 4)
                    c["duration_beats"] = round(beats_per_bar, 4)
                    out.append(c)
                    cursor += beats_per_bar
                elif isinstance(item, dict):
                    sym = item.get("symbol", item.get("chord", item.get("name", "")))
                    c = _parse_chord_symbol(str(sym))
                    if c is None:
                        continue
                    st = _finite_float(item.get("start_beat", item.get("start")))
                    dur = _finite_float(item.get("duration_beats", item.get("dur")))
                    if st is None:
                        st = cursor
                    if dur is None or dur <= 0.0:
                        dur = beats_per_bar
                    c["start_beat"] = round(max(0.0, st), 4)
                    c["duration_beats"] = round(min(dur, MAX_TIMELINE_BEATS), 4)
                    out.append(c)
                    cursor = c["start_beat"] + c["duration_beats"]
            if out:
                out.sort(key=lambda x: x["start_beat"])
                return out

    # Infer diatonic triads per bar from melody weights.
    scale_len = len(scale_intervals)
    diatonic_chords: list[dict[str, Any]] = []
    for deg in range(scale_len):
        r = (root_pc + scale_intervals[deg]) % 12
        t3 = (root_pc + scale_intervals[(deg + 2) % scale_len]) % 12
        t5 = (root_pc + scale_intervals[(deg + 4) % scale_len]) % 12
        iv3 = (t3 - r) % 12
        iv5 = (t5 - r) % 12
        if iv3 == 3 and iv5 == 6:
            q = "dim"
        elif iv3 == 3:
            q = "m"
        else:
            q = ""
        sym = f"{ROOT_NAMES[r]}{q}"
        diatonic_chords.append(
            {
                "symbol": sym,
                "root_pc": r,
                "bass_pc": r,
                "intervals": (0, iv3, iv5),
                "pcs": tuple(sorted({r, t3, t5})),
                "degree": deg,
            }
        )

    for bar in range(n_bars):
        b0 = bar * beats_per_bar
        b1 = b0 + beats_per_bar
        weights = [0.0] * 12
        for n in melody:
            n0 = n["start_beat"]
            n1 = n0 + n["duration_beats"]
            ov = max(0.0, min(b1, n1) - max(b0, n0))
            if ov > 0.0:
                weights[n["pitch"] % 12] += ov
        best = diatonic_chords[0]
        best_score = -1e9
        for ch in diatonic_chords:
            score = sum(weights[pc] for pc in ch["pcs"])
            if ch["degree"] == 0:
                score += 0.15
            elif ch["degree"] in (3, 4):
                score += 0.08
            elif ch["degree"] == 6 and ch["intervals"] == (0, 3, 6):
                score -= 0.25
            if score > best_score:
                best_score = score
                best = ch
        chosen = {k: v for k, v in best.items() if k != "degree"}
        chosen["start_beat"] = round(b0, 4)
        chosen["duration_beats"] = round(beats_per_bar, 4)
        out.append(chosen)
    return out


def _chord_at(chords: list[dict[str, Any]], beat: float) -> dict[str, Any]:
    for ch in chords:
        if ch["start_beat"] <= beat < ch["start_beat"] + ch["duration_beats"] - 1e-6:
            return ch
    return chords[-1]


def _melody_at(top_line: list[dict[str, Any]], beat: float) -> tuple[dict[str, Any], int]:
    """Return the active (or most recently started) melody note at ``beat`` and its index."""
    idx = 0
    for i, n in enumerate(top_line):
        if n["start_beat"] <= beat + 1e-4:
            idx = i
        else:
            break
    return top_line[idx], idx


def _build_scale_midi(root_pc: int, intervals: tuple[int, ...], lo: int = 0, hi: int = 127) -> list[int]:
    pcs = {(root_pc + iv) % 12 for iv in intervals}
    return [m for m in range(lo, hi + 1) if (m % 12) in pcs]


def _is_parallel_perfect(prev_m: int, curr_m: int, prev_v: int, curr_v: int) -> bool:
    """Return True if moving (prev_m, prev_v) -> (curr_m, curr_v) creates parallel P5 or P8/unison."""
    dm = curr_m - prev_m
    dv = curr_v - prev_v
    if dm == 0 or dv == 0 or (dm > 0) != (dv > 0):
        return False
    prev_iv = abs(prev_m - prev_v) % 12
    curr_iv = abs(curr_m - curr_v) % 12
    return (prev_iv == 7 and curr_iv == 7) or (prev_iv == 0 and curr_iv == 0)


def _score_voice_lead_pitch(
    cand: int,
    *,
    mel_curr: int,
    mel_prev: int | None,
    prev_pitch: int | None,
    chord: dict[str, Any],
    tess_center: float,
    strong_beat: bool,
    seed_bias: int = 0,
) -> float:
    """Score a candidate counter-voice MIDI pitch using classical voice-leading heuristics."""
    score = 0.0
    pc = cand % 12
    chord_pcs = chord["pcs"]

    # Harmonic fit with active chord.
    if pc in chord_pcs:
        score += 4.2 if strong_beat else 2.8
    if pc == chord["root_pc"] and not strong_beat:
        score += 0.4

    # Vertical consonance with current melody pitch.
    iv = abs(cand - mel_curr) % 12
    if cand == mel_curr:
        score -= 6.5  # Avoid pitch collision / unison masking.
    elif iv in (3, 4, 8, 9):
        score += 3.8  # Imperfect consonances (3rds and 6ths) shine in counterpoint.
    elif iv in (5, 7):
        score += 1.6  # Perfect 4th / 5th.
    elif iv == 0:
        score -= 1.2  # Octave is weak for an independent countermelody.
    elif iv in (1, 11):
        score -= 5.5 if strong_beat else 3.0
    elif iv in (2, 10):
        score -= 2.2 if strong_beat else 0.6
    elif iv == 6:
        score -= 2.8

    # Motion relative to melody and previous voice note.
    if prev_pitch is not None:
        dv = cand - prev_pitch
        step_dist = abs(dv)

        # Smooth stepwise voice leading, penalize awkward leaps.
        if step_dist == 0:
            score += 0.5
        elif step_dist <= 2:
            score += 3.2
        elif step_dist <= 4:
            score += 2.4
        elif step_dist <= 7:
            score += 0.8
        elif step_dist <= 9:
            score -= 1.5
        else:
            score -= 4.0

        if mel_prev is not None:
            dm = mel_curr - mel_prev
            if dm != 0 and dv != 0:
                if (dm > 0 and dv < 0) or (dm < 0 and dv > 0):
                    score += 5.2  # Contrary motion strongly rewarded.
                else:
                    score -= 1.4  # Similar / parallel motion discouraged.
            elif dm == 0 and 1 <= step_dist <= 4:
                score += 2.6  # Oblique stepwise movement over held melody.
            elif dv == 0 and dm != 0:
                score += 1.8  # Oblique hold while melody moves.

            if _is_parallel_perfect(mel_prev, mel_curr, prev_pitch, cand):
                score -= 12.0  # Strong rule against parallel 5ths/octaves.

    # Gentle register pull toward tessitura center.
    score -= 0.14 * abs(cand - tess_center)

    # Tiny deterministic tie-breaker controlled by seed.
    if seed_bias:
        score += (((cand * 31 + seed_bias * 17) % 11) - 5) * 0.01
    return score


def _generate_countermelody_role(
    top_line: list[dict[str, Any]],
    chords: list[dict[str, Any]],
    scale_notes: list[int],
    beats_per_bar: float,
    total_beats: float,
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Generate an independent voice-led countermelody with complementary rhythm."""
    pitches = sorted(n["pitch"] for n in top_line)
    med = pitches[len(pitches) // 2]

    # Choose complementary tessitura separated from melody median.
    if med >= 65:
        lo = max(48, med - 15)
        hi = min(74, med - 2)
        tess_center = float(max(lo, min(hi, med - 7)))
    else:
        lo = max(55, med + 2)
        hi = min(86, med + 15)
        tess_center = float(max(lo, min(hi, med + 7)))

    candidates = [p for p in scale_notes if lo <= p <= hi]
    if not candidates:
        candidates = [p for p in scale_notes if 48 <= p <= 84] or [max(48, min(84, med - 5))]

    # Build complementary rhythmic slots:
    # 1. Answer sustained melody notes mid-note (avoiding simultaneous attack).
    # 2. Fill melodic rests/gaps between phrases.
    # 3. Over rapid runs, place slower sustained counter-notes on half-bar boundaries.
    slots: list[tuple[float, float, int, int, int]] = []  # (start, dur, mel_pitch, mel_vel, mel_idx)
    mel_onsets = {round(n["start_beat"], 3) for n in top_line}

    for i, n in enumerate(top_line):
        st = n["start_beat"]
        dur = n["duration_beats"]
        end = st + dur
        next_start = top_line[i + 1]["start_beat"] if i + 1 < len(top_line) else total_beats
        gap = max(0.0, next_start - end)

        if dur >= 1.5:
            # Answer inside sustained melody note after an offset so onsets complement.
            offset = 0.5 if dur < 2.5 else 1.0
            ans_start = st + offset
            ans_dur = min(1.0, max(0.5, end - ans_start))
            slots.append((ans_start, ans_dur, n["pitch"], n["velocity"], i))
            if dur >= 3.0 and ans_start + ans_dur + 0.5 <= end:
                second_start = ans_start + ans_dur
                slots.append((second_start, min(1.0, end - second_start), n["pitch"], n["velocity"], i))
        if gap >= 0.5:
            # Fill rest with 1 or 2 gentle answering notes.
            fill_start = end + (0.25 if gap >= 1.25 else 0.0)
            avail = max(0.25, next_start - fill_start)
            if avail >= 1.5:
                half = round(min(1.0, avail * 0.5), 4)
                slots.append((fill_start, half, n["pitch"], n["velocity"], i))
                slots.append((fill_start + half, round(min(1.0, avail - half), 4), n["pitch"], n["velocity"], i))
            else:
                slots.append((fill_start, round(min(1.0, avail), 4), n["pitch"], n["velocity"], i))

    # If the melody is dense (no sustained notes and no gaps), weave slower off-beat / half-bar notes.
    if len(slots) < max(2, len(top_line) // 3):
        step = max(1.0, beats_per_bar / 2.0)
        t = 0.5
        while t < total_beats - 0.125:
            # Shift slightly off melody onset if it coincides and room exists.
            if round(t, 3) in mel_onsets and (t + 0.5) < total_beats - 0.125:
                t_use = t + 0.5
            else:
                t_use = t
            m_note, m_idx = _melody_at(top_line, t_use)
            dur = min(step * 0.85, max(0.5, total_beats - t_use))
            slots.append((t_use, dur, m_note["pitch"], m_note["velocity"], m_idx))
            t += step

    # Sort and de-overlap slots cleanly.
    slots.sort(key=lambda s: s[0])
    merged: list[tuple[float, float, int, int, int]] = []
    for st, dur, mp, mv, mi in slots:
        st = round(max(0.0, st), 4)
        dur = round(max(MIN_DURATION_BEATS, dur), 4)
        if merged:
            prev_st, prev_dur, pmp, pmv, pmi = merged[-1]
            if st < prev_st + 0.25:
                continue
            if st < prev_st + prev_dur:
                merged[-1] = (prev_st, round(max(MIN_DURATION_BEATS, st - prev_st), 4), pmp, pmv, pmi)
        merged.append((st, dur, mp, mv, mi))

    notes_out: list[dict[str, Any]] = []
    prev_pitch: int | None = None
    prev_mel: int | None = None
    metrics = {"contrary": 0, "oblique": 0, "total_moves": 0, "parallel_avoided": 0}

    for idx_slot, (st, dur, mel_pitch, mel_vel, mel_idx) in enumerate(merged):
        if len(notes_out) >= MAX_OUTPUT_NOTES:
            break
        chord = _chord_at(chords, st)
        strong = abs((st % beats_per_bar) - 0.0) < 0.05 or abs((st % beats_per_bar) - beats_per_bar / 2.0) < 0.05

        # Reference melody pitch from the previous slot (or previous melody note) for motion checks.
        if prev_mel is None and mel_idx > 0:
            ref_mel_prev: int | None = top_line[mel_idx - 1]["pitch"]
        else:
            ref_mel_prev = prev_mel

        best_p = candidates[0]
        best_s = -1e9
        had_parallel_candidate = False
        for cand in candidates:
            if prev_pitch is not None and ref_mel_prev is not None:
                if _is_parallel_perfect(ref_mel_prev, mel_pitch, prev_pitch, cand):
                    had_parallel_candidate = True
            s = _score_voice_lead_pitch(
                cand,
                mel_curr=mel_pitch,
                mel_prev=ref_mel_prev,
                prev_pitch=prev_pitch,
                chord=chord,
                tess_center=tess_center,
                strong_beat=strong,
                seed_bias=seed + idx_slot,
            )
            if s > best_s:
                best_s = s
                best_p = cand

        if prev_pitch is not None and ref_mel_prev is not None:
            dm = mel_pitch - ref_mel_prev
            dv = best_p - prev_pitch
            if dm != 0 or dv != 0:
                metrics["total_moves"] += 1
                if dm != 0 and dv != 0 and ((dm > 0 and dv < 0) or (dm < 0 and dv > 0)):
                    metrics["contrary"] += 1
                elif dm == 0 or dv == 0:
                    metrics["oblique"] += 1
            if had_parallel_candidate and not _is_parallel_perfect(ref_mel_prev, mel_pitch, prev_pitch, best_p):
                metrics["parallel_avoided"] += 1

        vel = max(42, min(108, int(round(mel_vel * 0.78)) + (4 if strong else -3)))
        notes_out.append(
            {
                "pitch": best_p,
                "start_beat": round(st, 4),
                "duration_beats": round(max(MIN_DURATION_BEATS, dur), 4),
                "velocity": vel,
            }
        )
        prev_pitch = best_p
        prev_mel = mel_pitch

    return notes_out, metrics


def _generate_harmony_3rd_role(
    top_line: list[dict[str, Any]],
    chords: list[dict[str, Any]],
    scale_notes: list[int],
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Generate diatonic thirds/sixths harmony voice-led to the melody."""
    pitches = sorted(n["pitch"] for n in top_line)
    med = pitches[len(pitches) // 2]
    prefer_below = med >= 62

    notes_out: list[dict[str, Any]] = []
    prev_pitch: int | None = None
    prev_mel: int | None = None
    metrics = {"contrary": 0, "oblique": 0, "total_moves": 0, "parallel_avoided": 0}

    for i, n in enumerate(top_line):
        if len(notes_out) >= MAX_OUTPUT_NOTES:
            break
        mp = n["pitch"]
        st = n["start_beat"]
        dur = n["duration_beats"]
        chord = _chord_at(chords, st)

        # Find nearest scale index to melody pitch.
        nearest_idx = min(range(len(scale_notes)), key=lambda k: abs(scale_notes[k] - mp))
        candidate_offsets = (-2, -5, 2, 5) if prefer_below else (2, 5, -2, -5)
        cands: list[int] = []
        for off in candidate_offsets:
            idx = nearest_idx + off
            if 0 <= idx < len(scale_notes):
                p = scale_notes[idx]
                if 36 <= p <= 96 and p != mp:
                    cands.append(p)
        if not cands:
            cands = [max(36, min(96, mp - 3 if prefer_below else mp + 3))]

        best_p = cands[0]
        best_s = -1e9
        for cand in cands:
            s = 0.0
            iv = abs(cand - mp) % 12
            if iv in (3, 4):
                s += 5.0  # Diatonic 3rd primary target.
            elif iv in (8, 9):
                s += 3.5  # Diatonic 6th secondary target.
            if (cand % 12) in chord["pcs"]:
                s += 2.5
            if (prefer_below and cand < mp) or ((not prefer_below) and cand > mp):
                s += 1.2
            if prev_pitch is not None:
                s -= 0.25 * abs(cand - prev_pitch)
                if prev_mel is not None and _is_parallel_perfect(prev_mel, mp, prev_pitch, cand):
                    s -= 10.0
            if seed:
                s += (((cand * 19 + seed * 7 + i) % 7) - 3) * 0.005
            if s > best_s:
                best_s = s
                best_p = cand

        if prev_pitch is not None and prev_mel is not None:
            dm = mp - prev_mel
            dv = best_p - prev_pitch
            if dm != 0 or dv != 0:
                metrics["total_moves"] += 1
                if dm != 0 and dv != 0 and ((dm > 0 and dv < 0) or (dm < 0 and dv > 0)):
                    metrics["contrary"] += 1
                elif dm == 0 or dv == 0:
                    metrics["oblique"] += 1

        vel = max(44, min(112, int(round(n["velocity"] * 0.82))))
        notes_out.append(
            {
                "pitch": best_p,
                "start_beat": round(st, 4),
                "duration_beats": round(max(MIN_DURATION_BEATS, dur), 4),
                "velocity": vel,
            }
        )
        prev_pitch = best_p
        prev_mel = mp

    return notes_out, metrics


def _nearest_in_range(pc: int, lo: int, hi: int, target: float) -> int:
    cands = [m for m in range(lo, hi + 1) if (m % 12) == (pc % 12)]
    if not cands:
        return max(lo, min(hi, int(round(target))))
    return min(cands, key=lambda m: abs(m - target))


def _generate_bass_counterpoint_role(
    top_line: list[dict[str, Any]],
    chords: list[dict[str, Any]],
    scale_notes: list[int],
    beats_per_bar: float,
    total_beats: float,
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Generate a chord-anchored bass counterpoint line strictly within MIDI 36..55."""
    bass_scale = [p for p in scale_notes if BASS_MIN_MIDI <= p <= BASS_MAX_MIDI]
    if not bass_scale:
        bass_scale = list(range(BASS_MIN_MIDI, BASS_MAX_MIDI + 1))

    notes_out: list[dict[str, Any]] = []
    prev_pitch: int | None = None
    prev_mel: int | None = None
    metrics = {"contrary": 0, "oblique": 0, "total_moves": 0, "parallel_avoided": 0}
    center = 44.0

    for idx_ch, ch in enumerate(chords):
        st = ch["start_beat"]
        if st >= total_beats - 1e-4:
            break
        dur = min(ch["duration_beats"], total_beats - st)
        if dur < MIN_DURATION_BEATS:
            continue

        root_pc = ch["bass_pc"]
        fifth_pc = (ch["root_pc"] + 7) % 12
        next_ch = chords[idx_ch + 1] if idx_ch + 1 < len(chords) else chords[0]
        next_root_pc = next_ch["bass_pc"]

        # Downbeat: anchor root in MIDI 36..55, preferring contrary motion if two octaves fit.
        m_down, _ = _melody_at(top_line, st)
        root_cands = [m for m in range(BASS_MIN_MIDI, BASS_MAX_MIDI + 1) if (m % 12) == root_pc]
        if not root_cands:
            root_cands = [_nearest_in_range(root_pc, BASS_MIN_MIDI, BASS_MAX_MIDI, center)]
        if prev_pitch is not None and prev_mel is not None:
            dm = m_down["pitch"] - prev_mel
            anchor = max(
                root_cands,
                key=lambda c: (
                    (3.0 if (dm > 0 and c < prev_pitch) or (dm < 0 and c > prev_pitch) else 0.0)
                    - (10.0 if _is_parallel_perfect(prev_mel, m_down["pitch"], prev_pitch, c) else 0.0)
                    - 0.2 * abs(c - prev_pitch)
                ),
            )
        else:
            anchor = min(root_cands, key=lambda c: abs(c - center))

        # Split longer chords (>= 2.5 beats) into anchor + rhythmic 5th/approach counterpoint note.
        if dur >= 2.5:
            first_dur = round(min(2.0, dur * 0.5), 4)
            rem = round(dur - first_dur, 4)
            vel1 = max(68, min(112, int(round(m_down["velocity"] * 0.92))))
            notes_out.append(
                {
                    "pitch": anchor,
                    "start_beat": round(st, 4),
                    "duration_beats": max(MIN_DURATION_BEATS, first_dur),
                    "velocity": vel1,
                }
            )
            if prev_pitch is not None and prev_mel is not None:
                dm = m_down["pitch"] - prev_mel
                dv = anchor - prev_pitch
                if dm != 0 or dv != 0:
                    metrics["total_moves"] += 1
                    if dm != 0 and dv != 0 and ((dm > 0 and dv < 0) or (dm < 0 and dv > 0)):
                        metrics["contrary"] += 1
                    elif dm == 0 or dv == 0:
                        metrics["oblique"] += 1
            prev_pitch = anchor
            prev_mel = m_down["pitch"]

            # Second half: 5th or stepwise approach tone toward next chord root, avoiding parallel P8/P5.
            mid_beat = round(st + first_dur, 4)
            m_mid, _ = _melody_at(top_line, mid_beat)
            next_root_note = _nearest_in_range(next_root_pc, BASS_MIN_MIDI, BASS_MAX_MIDI, float(anchor))
            fifth_cands = [m for m in range(BASS_MIN_MIDI, BASS_MAX_MIDI + 1) if (m % 12) == fifth_pc]
            step_cands = [p for p in bass_scale if abs(p - next_root_note) in (1, 2)]
            second_pool = sorted(set(fifth_cands + step_cands + [anchor]))

            best_p2 = anchor
            best_s2 = -1e9
            for cand in second_pool:
                s = 0.0
                if (cand % 12) == fifth_pc:
                    s += 3.0
                if abs(cand - next_root_note) in (1, 2):
                    s += 2.6
                if cand != anchor:
                    s += 1.0
                dm = m_mid["pitch"] - prev_mel
                dv = cand - prev_pitch
                if dm != 0 and dv != 0 and ((dm > 0 and dv < 0) or (dm < 0 and dv > 0)):
                    s += 4.0
                if _is_parallel_perfect(prev_mel, m_mid["pitch"], prev_pitch, cand):
                    s -= 12.0
                s -= 0.15 * abs(cand - prev_pitch)
                if seed:
                    s += (((cand * 13 + seed * 5 + idx_ch) % 7) - 3) * 0.01
                if s > best_s2:
                    best_s2 = s
                    best_p2 = cand

            if rem >= 1.5 and len(notes_out) + 2 <= MAX_OUTPUT_NOTES:
                # Two responsive bass notes (e.g. beat 3 fifth, beat 4 stepwise approach).
                mid_dur = round(rem * 0.5, 4)
                app_beat = round(mid_beat + mid_dur, 4)
                app_dur = round(dur - first_dur - mid_dur, 4)
                notes_out.append(
                    {
                        "pitch": best_p2,
                        "start_beat": mid_beat,
                        "duration_beats": max(MIN_DURATION_BEATS, mid_dur),
                        "velocity": max(58, vel1 - 10),
                    }
                )
                approach_pool = [p for p in bass_scale if abs(p - next_root_note) in (1, 2)] or [best_p2]
                m_app, _ = _melody_at(top_line, app_beat)
                app_pitch = min(
                    approach_pool,
                    key=lambda p: (
                        abs(p - best_p2)
                        + (12.0 if _is_parallel_perfect(m_mid["pitch"], m_app["pitch"], best_p2, p) else 0.0)
                    ),
                )
                notes_out.append(
                    {
                        "pitch": app_pitch,
                        "start_beat": app_beat,
                        "duration_beats": max(MIN_DURATION_BEATS, app_dur),
                        "velocity": max(56, vel1 - 12),
                    }
                )
                prev_pitch = app_pitch
                prev_mel = m_app["pitch"]
            else:
                notes_out.append(
                    {
                        "pitch": best_p2,
                        "start_beat": mid_beat,
                        "duration_beats": max(MIN_DURATION_BEATS, rem),
                        "velocity": max(58, vel1 - 8),
                    }
                )
                prev_pitch = best_p2
                prev_mel = m_mid["pitch"]
        else:
            vel1 = max(68, min(112, int(round(m_down["velocity"] * 0.90))))
            notes_out.append(
                {
                    "pitch": anchor,
                    "start_beat": round(st, 4),
                    "duration_beats": round(max(MIN_DURATION_BEATS, dur), 4),
                    "velocity": vel1,
                }
            )
            prev_pitch = anchor
            prev_mel = m_down["pitch"]

        if len(notes_out) >= MAX_OUTPUT_NOTES:
            break

    return notes_out[:MAX_OUTPUT_NOTES], metrics


def _voice_led_chord_voicing(
    chord: dict[str, Any],
    prev_voicing: list[int] | None,
    lo: int,
    hi: int,
) -> list[int]:
    """Build a 3- or 4-note chord voicing inside [lo, hi] with minimal voice movement."""
    pcs = list(chord["pcs"])
    if len(pcs) < 3:
        pcs = list(dict.fromkeys(pcs + [(chord["root_pc"] + 7) % 12]))
    center = sum(prev_voicing) / len(prev_voicing) if prev_voicing else (lo + hi) / 2.0

    # Gather chord tones in [lo, hi] and pick the compact window closest to center.
    tones = [m for m in range(lo, hi + 1) if (m % 12) in pcs]
    if not tones:
        base = max(lo, min(hi - 7, 48 + chord["root_pc"]))
        return [base, base + 4, base + 7]

    size = min(max(3, len(pcs)), len(tones))
    best_win = tones[:size]
    best_cost = 1e9
    for start in range(len(tones) - size + 1):
        win = tones[start : start + size]
        if len({p % 12 for p in win}) < min(len(pcs), size):
            continue
        if prev_voicing and len(prev_voicing) == len(win):
            cost = sum(abs(a - b) for a, b in zip(win, prev_voicing)) + 0.1 * abs(sum(win) / size - center)
        else:
            cost = abs(sum(win) / size - center) + 0.05 * (win[-1] - win[0])
        if cost < best_cost:
            best_cost = cost
            best_win = win
    return best_win


def _generate_arp_pad_role(
    top_line: list[dict[str, Any]],
    chords: list[dict[str, Any]],
    total_beats: float,
    seed: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Generate a clean chord-tone arpeggio / pad pattern with voice-led chord inversions."""
    pitches = sorted(n["pitch"] for n in top_line)
    med = pitches[len(pitches) // 2]
    lo = 48 if med >= 62 else 52
    hi = 72 if med >= 62 else 76

    step = 0.5  # Flowing eighth-note arp-pad pulse.
    notes_out: list[dict[str, Any]] = []
    prev_voicing: list[int] | None = None
    metrics = {"contrary": 0, "oblique": 0, "total_moves": 0, "parallel_avoided": 0}

    for idx_ch, ch in enumerate(chords):
        st = ch["start_beat"]
        if st >= total_beats - 1e-4:
            break
        dur = min(ch["duration_beats"], total_beats - st)
        if dur < MIN_DURATION_BEATS:
            continue
        voicing = _voice_led_chord_voicing(ch, prev_voicing, lo, hi)
        prev_voicing = voicing

        # Up-down pattern over the voice-led chord tones.
        if len(voicing) >= 3:
            pattern = list(voicing) + list(reversed(voicing[1:-1]))
        else:
            pattern = list(voicing)
        if seed and len(pattern) > 1:
            rot = seed % len(pattern)
            pattern = pattern[rot:] + pattern[:rot]

        n_steps = max(1, int(math.floor((dur + 1e-6) / step)))
        for s_idx in range(n_steps):
            if len(notes_out) >= MAX_OUTPUT_NOTES:
                break
            t = round(st + s_idx * step, 4)
            rem = total_beats - t
            if rem < MIN_DURATION_BEATS:
                break
            note_dur = round(min(step * 1.35, dur - s_idx * step, rem), 4)
            if note_dur < MIN_DURATION_BEATS:
                note_dur = MIN_DURATION_BEATS
            pitch = pattern[s_idx % len(pattern)]
            # Gentle velocity wave: warm accent on chord change, softer inner notes.
            vel = 78 if s_idx == 0 else (68 if s_idx % 2 == 0 else 60)
            notes_out.append(
                {
                    "pitch": max(0, min(127, pitch)),
                    "start_beat": t,
                    "duration_beats": note_dur,
                    "velocity": vel,
                }
            )
        if len(notes_out) >= MAX_OUTPUT_NOTES:
            break

    return notes_out, metrics


def _attach_scala_metadata(
    notes: list[dict[str, Any]],
    scale: ScalaScale,
    *,
    root_midi: int,
    root_hz: float,
    bend_range_semitones: float,
) -> None:
    for n in notes:
        mapped = midi_note_to_pitch_bend(
            n["pitch"],
            scale,
            bend_range_semitones=bend_range_semitones,
            root_midi=root_midi,
            root_hz=root_hz,
        )
        n["cents_offset"] = round(mapped["cents_offset"], 4)
        n["hz"] = round(mapped["hz"], 6)
        n["bend_14bit"] = mapped["bend_14bit"]
        n["nearest_midi"] = mapped["nearest_midi"]


def _validate_output_notes(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Final invariant barrier guaranteeing valid MIDI ranges and finite positive durations."""
    validated: list[dict[str, Any]] = []
    for n in notes[:MAX_OUTPUT_NOTES]:
        st = float(n["start_beat"])
        dur = float(n["duration_beats"])
        pitch = int(n["pitch"])
        vel = int(n["velocity"])
        if not (math.isfinite(st) and math.isfinite(dur)):
            continue
        item = dict(n)
        item["start_beat"] = round(max(0.0, st), 4)
        item["duration_beats"] = round(max(MIN_DURATION_BEATS, dur), 4)
        item["pitch"] = max(0, min(127, pitch))
        item["velocity"] = max(1, min(127, vel))
        validated.append(item)
    validated.sort(key=lambda x: (x["start_beat"], x["pitch"]))
    return validated


def generate_countermelody(
    melody_notes: list[dict[str, Any]],
    *,
    chords: list[Any] | None = None,
    key: str | None = None,
    scale: str | None = None,
    role: str = "countermelody",
    beats_per_bar: float = 4.0,
    seed: int = 0,
    scala_scale: ScalaScale | None = None,
    root_midi: int = DEFAULT_ROOT_MIDI,
    root_hz: float = DEFAULT_ROOT_HZ,
    bend_range_semitones: float = 2.0,
) -> dict[str, Any]:
    """Generate a deterministic, voice-led companion MIDI line for ``melody_notes``."""
    if not isinstance(role, str) or role.strip().lower() not in VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'. Valid roles: {', '.join(VALID_ROLES)}")
    norm_role = role.strip().lower()

    bpb = _finite_float(beats_per_bar)
    if bpb is None or bpb < 1.0 or bpb > 16.0:
        raise ValueError("beats_per_bar must be a finite number between 1 and 16")

    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")

    if scala_scale is not None and not isinstance(scala_scale, ScalaScale):
        raise ValueError("scala_scale must be a ScalaScale instance or None")
    if chords is not None and isinstance(chords, (list, tuple)) and len(chords) > MAX_CHORDS:
        raise ValueError(f"chords exceeds maximum of {MAX_CHORDS} entries (got {len(chords)})")

    clean_melody, warnings = _sanitize_melody(melody_notes)
    root_pc, resolved_scale = _parse_key_and_scale(key, scale, clean_melody)
    scale_intervals = SCALES[resolved_scale]
    key_label = f"{ROOT_NAMES[root_pc]} {resolved_scale}"

    if not clean_melody:
        warnings.append("No valid melody notes supplied")
        return {
            "role": norm_role,
            "key": key_label,
            "scale": resolved_scale,
            "beats_per_bar": bpb,
            "total_beats": 0.0,
            "chords": [],
            "notes": [],
            "stats": {
                "input_note_count": 0,
                "output_note_count": 0,
                "contrary_motion_ratio": 0.0,
                "oblique_motion_ratio": 0.0,
                "parallel_perfect_avoided": 0,
                "complementary_onset_ratio": 0.0,
                "pitch_range": None,
            },
            "tuning": scala_scale.to_dict() if scala_scale is not None else None,
            "warnings": warnings,
        }

    top_line = _extract_top_line(clean_melody)
    max_end = max(n["start_beat"] + n["duration_beats"] for n in top_line)
    total_beats = round(max(bpb, math.ceil(max_end / bpb) * bpb), 4)
    total_beats = min(total_beats, MAX_TIMELINE_BEATS)

    resolved_chords = _resolve_chords(chords, top_line, root_pc, scale_intervals, total_beats, bpb)
    scale_notes = _build_scale_midi(root_pc, scale_intervals)

    if norm_role == "countermelody":
        raw_notes, metrics = _generate_countermelody_role(top_line, resolved_chords, scale_notes, bpb, total_beats, seed)
    elif norm_role == "harmony_3rd":
        raw_notes, metrics = _generate_harmony_3rd_role(top_line, resolved_chords, scale_notes, seed)
    elif norm_role == "bass_counterpoint":
        raw_notes, metrics = _generate_bass_counterpoint_role(top_line, resolved_chords, scale_notes, bpb, total_beats, seed)
    else:
        raw_notes, metrics = _generate_arp_pad_role(top_line, resolved_chords, total_beats, seed)

    output_notes = _validate_output_notes(raw_notes)
    if scala_scale is not None:
        _attach_scala_metadata(
            output_notes,
            scala_scale,
            root_midi=root_midi,
            root_hz=root_hz,
            bend_range_semitones=bend_range_semitones,
        )

    # Compute honest musical statistics.
    mel_onsets = {round(n["start_beat"], 2) for n in top_line}
    if output_notes:
        non_colliding = sum(1 for n in output_notes if round(n["start_beat"], 2) not in mel_onsets)
        comp_ratio = round(non_colliding / len(output_notes), 4)
        out_pitches = [n["pitch"] for n in output_notes]
        pitch_range: list[int] | None = [min(out_pitches), max(out_pitches)]
    else:
        comp_ratio = 0.0
        pitch_range = None

    total_moves = max(1, metrics["total_moves"])
    contrary_ratio = round(metrics["contrary"] / total_moves, 4) if metrics["total_moves"] else 0.0
    oblique_ratio = round(metrics["oblique"] / total_moves, 4) if metrics["total_moves"] else 0.0

    public_chords = [
        {
            "symbol": c["symbol"],
            "start_beat": c["start_beat"],
            "duration_beats": c["duration_beats"],
        }
        for c in resolved_chords
    ]

    return {
        "role": norm_role,
        "key": key_label,
        "scale": resolved_scale,
        "beats_per_bar": bpb,
        "total_beats": total_beats,
        "chords": public_chords,
        "notes": output_notes,
        "stats": {
            "input_note_count": len(clean_melody),
            "output_note_count": len(output_notes),
            "contrary_motion_ratio": contrary_ratio,
            "oblique_motion_ratio": oblique_ratio,
            "parallel_perfect_avoided": metrics["parallel_avoided"],
            "complementary_onset_ratio": comp_ratio,
            "pitch_range": pitch_range,
        },
        "tuning": scala_scale.to_dict() if scala_scale is not None else None,
        "warnings": warnings,
    }
