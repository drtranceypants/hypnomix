"""Standard Scala (.scl) microtuning parser, presets, and MPE pitch-bend mapper.

Clean-room original MIT implementation with zero third-party code dependencies.
Parses standard Scala ``.scl`` text files (``!`` comments, description line, note count
``N``, followed by ``N`` pitch entries in cents or positive integer ratios with optional
trailing comments), enforces strict size/count/monotonicity bounds, ships five offline
preset tunings, and maps MIDI note numbers to exact frequencies and 14-bit MIDI pitch-bend
values for microtonal / MPE playback.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_SCL_BYTES = 64 * 1024
MIN_SCALE_NOTES = 1
MAX_SCALE_NOTES = 128
MAX_STEP_CENTS = 12_000.0
MAX_RATIO_INT = 1_000_000_000
DEFAULT_ROOT_MIDI = 60
DEFAULT_ROOT_HZ = 261.6255653
PITCH_BEND_CENTER = 8192
PITCH_BEND_MAX = 16383

_INT_RE = re.compile(r"\A[+-]?\d+\Z", re.ASCII)
_RATIO_RE = re.compile(r"\A([+-]?\d+)(?:/([+-]?\d+))?\Z", re.ASCII)
_CENTS_RE = re.compile(r"\A[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?\Z", re.ASCII)


@dataclass(frozen=True)
class ScalaPitch:
    """One parsed pitch degree inside a Scala scale (above the implicit 1/1 unison)."""

    raw: str
    cents: float
    ratio: float
    is_ratio: bool
    comment: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw": self.raw,
            "cents": round(self.cents, 6),
            "ratio": self.ratio,
            "is_ratio": self.is_ratio,
            "comment": self.comment,
        }


@dataclass(frozen=True)
class ScalaScale:
    """Immutable validated Scala tuning scale."""

    name: str
    description: str
    entries: tuple[ScalaPitch, ...]

    @property
    def count(self) -> int:
        return len(self.entries)

    @property
    def cents(self) -> tuple[float, ...]:
        return tuple(e.cents for e in self.entries)

    @property
    def ratios(self) -> tuple[float, ...]:
        return tuple(e.ratio for e in self.entries)

    @property
    def period_cents(self) -> float:
        return self.entries[-1].cents

    @property
    def period_ratio(self) -> float:
        return self.entries[-1].ratio

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "count": self.count,
            "period_cents": round(self.period_cents, 6),
            "period_ratio": self.period_ratio,
            "entries": [e.to_dict() for e in self.entries],
        }


PRESET_SCL_TEXTS: dict[str, str] = {
    "12tet": """! 12tet.scl
12-Tone Equal Temperament (100 cents per semitone)
 12
!
 100.0
 200.0
 300.0
 400.0
 500.0
 600.0
 700.0
 800.0
 900.0
 1000.0
 1100.0
 1200.0
""",
    "just_5limit": """! just_5limit.scl
5-Limit Just Intonation (symmetric 12-tone chromatic)
 12
!
 16/15 minor second
 9/8 major second
 6/5 minor third
 5/4 major third
 4/3 perfect fourth
 45/32 augmented fourth
 3/2 perfect fifth
 8/5 minor sixth
 5/3 major sixth
 9/5 minor seventh
 15/8 major seventh
 2/1 octave
""",
    "pythagorean": """! pythagorean.scl
12-Tone Pythagorean Tuning (pure 3/2 fifths)
 12
!
 256/243 limma
 9/8 whole tone
 32/27 minor third
 81/64 ditone
 4/3 perfect fourth
 729/512 tritone
 3/2 perfect fifth
 128/81 minor sixth
 27/16 major sixth
 16/9 minor seventh
 243/128 major seventh
 2/1 octave
""",
    "bohlen_pierce": """! bohlen_pierce.scl
Bohlen-Pierce 13-Step Just Tritave Scale (3/1 period)
 13
!
 27/25
 25/21
 9/7
 7/5
 75/49
 5/3
 9/5
 49/25
 15/7
 7/3
 63/25
 25/9
 3/1 tritave
""",
    "quarter_tone_24": """! quarter_tone_24.scl
24-Tone Equal Temperament (Quarter-Tone Scale, 50 cents per step)
 24
!
 50.0
 100.0
 150.0
 200.0
 250.0
 300.0
 350.0
 400.0
 450.0
 500.0
 550.0
 600.0
 650.0
 700.0
 750.0
 800.0
 850.0
 900.0
 950.0
 1000.0
 1050.0
 1100.0
 1150.0
 1200.0
""",
}

_PRESET_ALIASES: dict[str, str] = {
    "12tet": "12tet",
    "12-tet": "12tet",
    "12edo": "12tet",
    "12-edo": "12tet",
    "equal": "12tet",
    "just_5limit": "just_5limit",
    "just-5limit": "just_5limit",
    "5limit": "just_5limit",
    "5-limit": "just_5limit",
    "just": "just_5limit",
    "ji": "just_5limit",
    "pythagorean": "pythagorean",
    "pyth": "pythagorean",
    "bohlen_pierce": "bohlen_pierce",
    "bohlen-pierce": "bohlen_pierce",
    "bp": "bohlen_pierce",
    "quarter_tone_24": "quarter_tone_24",
    "quarter-tone-24": "quarter_tone_24",
    "quarter_tone": "quarter_tone_24",
    "24tet": "quarter_tone_24",
    "24-tet": "quarter_tone_24",
    "24edo": "quarter_tone_24",
    "24-edo": "quarter_tone_24",
}


def _parse_pitch_line(line: str, line_index: int) -> ScalaPitch:
    """Parse one pitch entry line from a Scala .scl file."""
    stripped = line.strip()
    if not stripped:
        raise ValueError(f"Empty pitch entry on line {line_index}")

    # Separate leading pitch token from optional trailing comment (whitespace or '!').
    bang_idx = stripped.find("!")
    if bang_idx >= 0:
        head = stripped[:bang_idx].strip()
        tail_comment = stripped[bang_idx + 1 :].strip()
    else:
        head = stripped
        tail_comment = ""

    parts = head.split(None, 1)
    if not parts:
        raise ValueError(f"Missing pitch value on line {line_index}")
    token = parts[0]
    inline_comment = parts[1].strip() if len(parts) > 1 else ""
    if inline_comment and tail_comment:
        comment = f"{inline_comment} ! {tail_comment}"
    else:
        comment = inline_comment or tail_comment

    low = token.lower()
    if low in ("nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"):
        raise ValueError(f"Non-finite pitch value '{token}' on line {line_index}")

    if "." in token:
        if not _CENTS_RE.match(token):
            raise ValueError(f"Malformed cents value '{token}' on line {line_index}")
        try:
            cents = float(token)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid cents value '{token}' on line {line_index}") from exc
        if not math.isfinite(cents):
            raise ValueError(f"Non-finite cents value '{token}' on line {line_index}")
        if cents <= 0.0:
            raise ValueError(f"Cents pitch must be strictly positive (got {cents}) on line {line_index}")
        if cents > MAX_STEP_CENTS:
            raise ValueError(f"Cents pitch exceeds {MAX_STEP_CENTS} cents on line {line_index}")
        ratio = 2.0 ** (cents / 1200.0)
        if not math.isfinite(ratio) or ratio <= 1.0:
            raise ValueError(f"Invalid cents ratio for '{token}' on line {line_index}")
        return ScalaPitch(raw=token, cents=cents, ratio=ratio, is_ratio=False, comment=comment)

    match = _RATIO_RE.match(token)
    if not match:
        raise ValueError(f"Malformed ratio value '{token}' on line {line_index}")
    num = int(match.group(1))
    den = int(match.group(2)) if match.group(2) is not None else 1
    if num <= 0 or den <= 0:
        raise ValueError(f"Ratio numerator and denominator must be positive (got '{token}') on line {line_index}")
    if num > MAX_RATIO_INT or den > MAX_RATIO_INT:
        raise ValueError(f"Ratio components exceed safety limit in '{token}' on line {line_index}")
    ratio = num / den
    if not math.isfinite(ratio) or ratio <= 1.0:
        raise ValueError(f"Scale ratio must be strictly greater than 1/1 (got '{token}') on line {line_index}")
    cents = 1200.0 * math.log2(ratio)
    if not math.isfinite(cents) or cents <= 0.0 or cents > MAX_STEP_CENTS:
        raise ValueError(f"Scale ratio out of valid range ('{token}') on line {line_index}")
    return ScalaPitch(raw=token, cents=cents, ratio=ratio, is_ratio=True, comment=comment)


def parse_scl(text: str, *, name: str = "custom") -> ScalaScale:
    """Parse standard Scala ``.scl`` text into a validated :class:`ScalaScale`."""
    if not isinstance(text, str):
        raise ValueError("SCL input must be a string")
    if "\x00" in text:
        raise ValueError("SCL input contains NUL bytes")
    raw_bytes = text.encode("utf-8")
    if len(raw_bytes) > MAX_SCL_BYTES:
        raise ValueError(f"SCL input exceeds {MAX_SCL_BYTES} byte safety limit")

    cleaned = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    non_comment: list[tuple[int, str]] = []
    for idx, line in enumerate(cleaned.split("\n"), start=1):
        if line.lstrip().startswith("!"):
            continue
        non_comment.append((idx, line))

    if len(non_comment) < 2:
        raise ValueError("SCL input must contain at least a description line and a note count line")

    # Line 1 (first non-comment): description (may be blank in standard .scl).
    description = non_comment[0][1].strip()

    # Line 2 (second non-comment): integer note count N (1 <= N <= 128).
    count_lineno, count_line = non_comment[1]
    count_head = count_line.split("!", 1)[0].strip()
    if not count_head or not _INT_RE.match(count_head):
        raise ValueError(f"Malformed note count '{count_line.strip()}' on line {count_lineno}")
    count = int(count_head)
    if count < MIN_SCALE_NOTES or count > MAX_SCALE_NOTES:
        raise ValueError(f"Note count must be between {MIN_SCALE_NOTES} and {MAX_SCALE_NOTES} (got {count})")

    pitch_lines = [(ln, txt) for ln, txt in non_comment[2:] if txt.strip()]
    if len(pitch_lines) != count:
        raise ValueError(f"SCL note count mismatch: declared {count}, found {len(pitch_lines)} pitch entries")

    entries: list[ScalaPitch] = []
    prev_cents = 0.0
    for ln, line in pitch_lines:
        pitch = _parse_pitch_line(line, ln)
        if pitch.cents <= prev_cents + 1e-9:
            raise ValueError(
                f"SCL pitches must be strictly increasing (line {ln}: {pitch.raw} = {pitch.cents:.4f}c <= {prev_cents:.4f}c)"
            )
        prev_cents = pitch.cents
        entries.append(pitch)

    scale_name = str(name or "custom").strip()[:64] or "custom"
    return ScalaScale(name=scale_name, description=description, entries=tuple(entries))


def parse_scl_file(path: str | Path) -> ScalaScale:
    """Read and parse a Scala ``.scl`` file from disk using UTF-8 encoding."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError as exc:
        raise ValueError(f"Cannot read SCL file '{p}': {exc}") from exc
    if st.st_size > MAX_SCL_BYTES:
        raise ValueError(f"SCL file '{p.name}' exceeds {MAX_SCL_BYTES} byte safety limit")
    text = p.read_text(encoding="utf-8")
    return parse_scl(text, name=p.stem)


_PRESET_CACHE: dict[str, ScalaScale] = {
    preset_id: parse_scl(scl_text, name=preset_id)
    for preset_id, scl_text in PRESET_SCL_TEXTS.items()
}


def get_preset_scale(preset_id: str) -> ScalaScale:
    """Return one of the built-in offline Scala tuning presets."""
    if not isinstance(preset_id, str) or not preset_id.strip():
        raise ValueError("Preset name must be a non-empty string")
    key = _PRESET_ALIASES.get(preset_id.strip().lower().replace(" ", "_"))
    if key is None or key not in _PRESET_CACHE:
        valid = ", ".join(sorted(_PRESET_CACHE))
        raise ValueError(f"Unknown Scala preset '{preset_id}'. Available presets: {valid}")
    return _PRESET_CACHE[key]


def list_presets() -> list[dict[str, Any]]:
    """Return metadata summaries for all built-in offline Scala presets."""
    return [
        {
            "id": pid,
            "name": scale.name,
            "description": scale.description,
            "count": scale.count,
            "period_cents": round(scale.period_cents, 4),
            "period_ratio": scale.period_ratio,
        }
        for pid, scale in _PRESET_CACHE.items()
    ]


def _validate_midi_note(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer in 0..127")
    if value < 0 or value > 127:
        raise ValueError(f"{label} must be in 0..127 (got {value})")
    return value


def _validate_positive_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a positive finite number")
    try:
        val = float(value)
    except OverflowError as exc:
        raise ValueError(f"{label} must be a positive finite number") from exc
    if not math.isfinite(val) or val <= 0.0:
        raise ValueError(f"{label} must be a positive finite number (got {value})")
    return val


def _note_period_and_degree(midi_note: int, scale: ScalaScale, root_midi: int) -> tuple[int, int]:
    if not isinstance(scale, ScalaScale):
        raise ValueError("scale must be a ScalaScale instance")
    note = _validate_midi_note(midi_note, "midi_note")
    root = _validate_midi_note(root_midi, "root_midi")
    return divmod(note - root, scale.count)


def midi_note_to_hz(
    midi_note: int,
    scale: ScalaScale,
    root_midi: int = DEFAULT_ROOT_MIDI,
    root_hz: float = DEFAULT_ROOT_HZ,
) -> float:
    """Convert a MIDI note number to frequency in Hz using ``scale``."""
    hz0 = _validate_positive_float(root_hz, "root_hz")
    periods, degree = _note_period_and_degree(midi_note, scale, root_midi)
    degree_ratio = 1.0 if degree == 0 else scale.entries[degree - 1].ratio
    hz = hz0 * (scale.period_ratio ** periods) * degree_ratio
    if not math.isfinite(hz) or hz <= 0.0:
        raise ValueError(f"Computed frequency out of finite range for MIDI note {midi_note}")
    return hz


def midi_note_to_pitch_bend(
    midi_note: int,
    scale: ScalaScale,
    bend_range_semitones: float = 2.0,
    root_midi: int = DEFAULT_ROOT_MIDI,
    root_hz: float = DEFAULT_ROOT_HZ,
) -> dict[str, Any]:
    """Map a MIDI note through ``scale`` to nearest 12-TET MIDI note, cents offset, 14-bit bend, and Hz."""
    bend_range = _validate_positive_float(bend_range_semitones, "bend_range_semitones")
    hz = midi_note_to_hz(midi_note, scale, root_midi=root_midi, root_hz=root_hz)
    periods, degree = _note_period_and_degree(midi_note, scale, root_midi)

    degree_cents = 0.0 if degree == 0 else scale.entries[degree - 1].cents
    total_cents = periods * scale.period_cents + degree_cents
    exact_midi = root_midi + (total_cents / 100.0)
    nearest_midi = max(0, min(127, int(round(exact_midi))))
    cents_offset = (exact_midi - nearest_midi) * 100.0
    if abs(cents_offset) < 1e-9:
        cents_offset = 0.0

    bend_range_cents = bend_range * 100.0
    normalized = max(-1.0, min(1.0, cents_offset / bend_range_cents))
    if normalized >= 0.0:
        bend_14bit = PITCH_BEND_CENTER + int(round(normalized * (PITCH_BEND_MAX - PITCH_BEND_CENTER)))
    else:
        bend_14bit = PITCH_BEND_CENTER + int(round(normalized * PITCH_BEND_CENTER))
    bend_14bit = max(0, min(PITCH_BEND_MAX, bend_14bit))

    return {
        "nearest_midi": nearest_midi,
        "cents_offset": cents_offset,
        "bend_14bit": bend_14bit,
        "hz": hz,
    }


def build_tuning_table(
    scale: ScalaScale,
    *,
    root_midi: int = DEFAULT_ROOT_MIDI,
    root_hz: float = DEFAULT_ROOT_HZ,
    bend_range_semitones: float = 2.0,
    low_midi: int = 36,
    high_midi: int = 96,
) -> list[dict[str, Any]]:
    """Build a per-MIDI-note frequency and MPE pitch-bend table across ``[low_midi, high_midi]``."""
    lo = _validate_midi_note(low_midi, "low_midi")
    hi = _validate_midi_note(high_midi, "high_midi")
    if lo > hi:
        raise ValueError(f"low_midi ({lo}) cannot exceed high_midi ({hi})")
    rows: list[dict[str, Any]] = []
    for note in range(lo, hi + 1):
        mapped = midi_note_to_pitch_bend(
            note,
            scale,
            bend_range_semitones=bend_range_semitones,
            root_midi=root_midi,
            root_hz=root_hz,
        )
        rows.append(
            {
                "midi_note": note,
                "nearest_midi": mapped["nearest_midi"],
                "cents_offset": round(mapped["cents_offset"], 4),
                "bend_14bit": mapped["bend_14bit"],
                "hz": round(mapped["hz"], 6),
            }
        )
    return rows
