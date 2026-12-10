"""Session Groove Drummer & Seed Groove DNA Engine for HypnoMix Studio and Live.

Generates multi-section drum arrangements (Intro, Verse, Pre-Chorus, Chorus,
Bridge, Outro) with:
  - 12 studio drum styles
  - Continuous 2D X-Y macro control (Complexity x Energy/Intensity)
  - Bjorklund Euclidean rhythm syncopation and fill skeletons
  - Correlated micro-timing drift, independent backbeat pocket (ms), swing,
    and 16th-note hi-hat sticking accent curves
  - 4-limb physical constraint enforcement (2 hands + 2 feet) and hi-hat choking
  - Phrase-end mini-turnarounds (4-bar midpoints) and full section-transition fills
  - Seed Groove DNA extraction from recorded MIDI notes or recorded audio loops
    (3-band kick/snare/hat transient decomposition) so generated song structures
    stay locked to the player's own groove and tempo.
"""
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import numpy as np

# ---------------------------------------------------------------------------
# General MIDI / Drum Rack Standard Pitch Mapping
# ---------------------------------------------------------------------------
KICK = 36
RIM = 37
SNARE = 38
CLAP = 39
TOM_LOW = 41
HAT_CLOSED = 42
HAT_PEDAL = 44
TOM_MID = 45
HAT_OPEN = 46
TOM_HIGH = 48
CRASH = 49
RIDE = 51
TAMB = 54
PERC = 56

GM_DRUM_NAMES: dict[int, str] = {
    KICK: "Kick",
    RIM: "Side Stick",
    SNARE: "Snare",
    CLAP: "Clap",
    TOM_LOW: "Low Tom",
    HAT_CLOSED: "Closed Hat",
    HAT_PEDAL: "Pedal Hat",
    TOM_MID: "Mid Tom",
    HAT_OPEN: "Open Hat",
    TOM_HIGH: "High Tom",
    CRASH: "Crash",
    RIDE: "Ride",
    TAMB: "Tambourine",
    PERC: "Percussion",
}

HAND_PITCHES = frozenset({
    RIM, SNARE, CLAP, TOM_LOW, HAT_CLOSED, TOM_MID, HAT_OPEN, TOM_HIGH, CRASH, RIDE, TAMB, PERC
})
FOOT_PITCHES = frozenset({KICK, HAT_PEDAL})

HAND_PRIORITY: dict[int, int] = {
    CRASH: 100,
    SNARE: 92,
    RIM: 88,
    CLAP: 86,
    TOM_LOW: 82,
    TOM_MID: 80,
    TOM_HIGH: 78,
    HAT_OPEN: 72,
    RIDE: 70,
    HAT_CLOSED: 60,
    TAMB: 52,
    PERC: 48,
}

# 16th-note natural sticking velocity curve within each quarter-note beat (1, e, &, a)
HAT_16TH_CURVE = (1.00, 0.58, 0.79, 0.64)

# Section colors (hex + Live clip color index)
SECTION_COLORS: dict[str, dict[str, Any]] = {
    "intro":      {"hex": "#6f93ab", "live_color": 42},
    "verse":      {"hex": "#5f8f92", "live_color": 26},
    "pre_chorus": {"hex": "#c99a3a", "live_color": 13},
    "chorus":     {"hex": "#d46a52", "live_color": 9},
    "bridge":     {"hex": "#9b72aa", "live_color": 48},
    "outro":      {"hex": "#7b848c", "live_color": 56},
}

SECTION_MODIFIERS: dict[str, dict[str, float]] = {
    "intro":      {"energy": -0.24, "complexity": -0.22},
    "verse":      {"energy": -0.06, "complexity": -0.04},
    "pre_chorus": {"energy": +0.08, "complexity": +0.10},
    "chorus":     {"energy": +0.24, "complexity": +0.14},
    "bridge":     {"energy": -0.16, "complexity": -0.08},
    "outro":      {"energy": -0.20, "complexity": -0.18},
}

# ---------------------------------------------------------------------------
# 12 Authentic Musical Styles
# ---------------------------------------------------------------------------
STYLES: dict[str, dict[str, Any]] = {
    "indie_pocket": {
        "id": "indie_pocket",
        "label": "Indie Studio Pocket",
        "subtitle": "Warm organic studio groove, ghost snares, chorus ride & open hats",
        "bpm": 98,
        "swing": 0.08,
        "pocket_ms": 5.0,
        "complexity": 0.48,
        "energy": 0.56,
        "humanize": 0.55,
        "fill_amount": 0.55,
        "kit_character": "warm_studio",
        "kick_base": [0, 10],
        "kick_alt": [0, 6, 10],
        "kick_busy": [0, 3, 6, 10, 14],
        "snare_steps": [4, 12],
        "ghost_steps": [7, 9, 15],
        "hat_mode": "8th",
        "chorus_top": "ride",
        "fill_flavor": "tom_cascade",
    },
    "neo_soul_dilla": {
        "id": "neo_soul_dilla",
        "label": "Neo-Soul / Laid-Back Pocket",
        "subtitle": "Swung 16ths, deep +14 ms laid-back snare pocket, lush ghost notes",
        "bpm": 86,
        "swing": 0.34,
        "pocket_ms": 14.0,
        "complexity": 0.58,
        "energy": 0.50,
        "humanize": 0.68,
        "fill_amount": 0.48,
        "kit_character": "dusty_warm",
        "kick_base": [0, 10],
        "kick_alt": [0, 7, 10, 14],
        "kick_busy": [0, 3, 7, 10, 11, 14],
        "snare_steps": [4, 12],
        "ghost_steps": [2, 7, 9, 15],
        "hat_mode": "16th",
        "chorus_top": "open_bark",
        "fill_flavor": "ghost_flam",
    },
    "boom_bap": {
        "id": "boom_bap",
        "label": "Golden-Era Boom Bap",
        "subtitle": "Heavy 62% sampler swing, punchy kick syncopation, crisp turnarounds",
        "bpm": 90,
        "swing": 0.38,
        "pocket_ms": 8.0,
        "complexity": 0.54,
        "energy": 0.62,
        "humanize": 0.52,
        "fill_amount": 0.52,
        "kit_character": "punchy_tape",
        "kick_base": [0, 8, 10],
        "kick_alt": [0, 3, 8, 10, 14],
        "kick_busy": [0, 3, 6, 8, 10, 13, 14],
        "snare_steps": [4, 12],
        "ghost_steps": [7, 11, 15],
        "hat_mode": "8th",
        "chorus_top": "open_bark",
        "fill_flavor": "chop_break",
    },
    "funk_break": {
        "id": "funk_break",
        "label": "70s Funk & Clyde Pocket",
        "subtitle": "Syncopated ghost-snare linear funk, barked open-hat turnarounds",
        "bpm": 104,
        "swing": 0.16,
        "pocket_ms": 6.0,
        "complexity": 0.68,
        "energy": 0.64,
        "humanize": 0.60,
        "fill_amount": 0.62,
        "kit_character": "tight_funk",
        "kick_base": [0, 3, 10],
        "kick_alt": [0, 3, 6, 10, 13],
        "kick_busy": [0, 2, 3, 6, 10, 13, 14],
        "snare_steps": [4, 12],
        "ghost_steps": [1, 7, 9, 11, 15],
        "hat_mode": "16th",
        "chorus_top": "open_bark",
        "fill_flavor": "funk_linear",
    },
    "house_groove": {
        "id": "house_groove",
        "label": "Deep / Classic House",
        "subtitle": "Four-on-the-floor kick, offbeat open hat, shuffled 16th tops, snare builds",
        "bpm": 124,
        "swing": 0.18,
        "pocket_ms": 3.0,
        "complexity": 0.52,
        "energy": 0.68,
        "humanize": 0.36,
        "fill_amount": 0.56,
        "kit_character": "club_clean",
        "kick_base": [0, 4, 8, 12],
        "kick_alt": [0, 4, 8, 12, 14],
        "kick_busy": [0, 4, 7, 8, 12, 14, 15],
        "snare_steps": [4, 12],
        "clap_layer": True,
        "ghost_steps": [3, 9, 15],
        "hat_mode": "house_offbeat",
        "chorus_top": "ride_offbeat",
        "fill_flavor": "snare_build",
    },
    "psych_motorik": {
        "id": "psych_motorik",
        "label": "Hypnotic Motorik / Kraut",
        "subtitle": "Relentless driving 8th pulse, hypnotic tom & crash builds every 8 bars",
        "bpm": 126,
        "swing": 0.02,
        "pocket_ms": 0.0,
        "complexity": 0.46,
        "energy": 0.64,
        "humanize": 0.44,
        "fill_amount": 0.58,
        "kit_character": "warm_studio",
        "kick_base": [0, 2, 6, 8, 10],
        "kick_alt": [0, 2, 4, 6, 8, 10, 14],
        "kick_busy": [0, 2, 4, 6, 8, 10, 12, 14],
        "snare_steps": [4, 12],
        "ghost_steps": [14, 15],
        "hat_mode": "8th_drive",
        "chorus_top": "ride",
        "fill_flavor": "motorik_tom",
    },
    "lofi_tape": {
        "id": "lofi_tape",
        "label": "Lo-Fi Chillhop",
        "subtitle": "Lazy swung dusty groove, soft rimshot verses, warm snare choruses",
        "bpm": 80,
        "swing": 0.30,
        "pocket_ms": 11.0,
        "complexity": 0.42,
        "energy": 0.42,
        "humanize": 0.66,
        "fill_amount": 0.40,
        "kit_character": "dusty_warm",
        "kick_base": [0, 10],
        "kick_alt": [0, 7, 10],
        "kick_busy": [0, 3, 7, 10, 14],
        "snare_steps": [4, 12],
        "verse_rim": True,
        "ghost_steps": [7, 15],
        "hat_mode": "8th",
        "chorus_top": "closed_warm",
        "fill_flavor": "ghost_flam",
    },
    "pop_modern": {
        "id": "pop_modern",
        "label": "Modern Pop / Funk-Pop",
        "subtitle": "Tight pocket verse, driving 8th chorus, pre-chorus half-time & riser build",
        "bpm": 114,
        "swing": 0.09,
        "pocket_ms": 3.0,
        "complexity": 0.50,
        "energy": 0.64,
        "humanize": 0.42,
        "fill_amount": 0.58,
        "kit_character": "punchy_tape",
        "kick_base": [0, 6, 8],
        "kick_alt": [0, 6, 8, 10, 14],
        "kick_busy": [0, 3, 6, 8, 10, 14],
        "snare_steps": [4, 12],
        "clap_chorus": True,
        "ghost_steps": [7, 15],
        "hat_mode": "16th_light",
        "chorus_top": "open_8th",
        "fill_flavor": "snare_build",
    },
    "breakbeat_jungle": {
        "id": "breakbeat_jungle",
        "label": "Amen / Breakbeat Roller",
        "subtitle": "Syncopated breakbeat slices, rapid ghost snares, chop turnarounds",
        "bpm": 164,
        "swing": 0.04,
        "pocket_ms": 2.0,
        "complexity": 0.72,
        "energy": 0.74,
        "humanize": 0.48,
        "fill_amount": 0.68,
        "kit_character": "tight_funk",
        "kick_base": [0, 2, 10],
        "kick_alt": [0, 2, 10, 11],
        "kick_busy": [0, 2, 6, 10, 11, 14],
        "snare_steps": [4, 14],
        "snare_alt": [4, 10, 14],
        "ghost_steps": [7, 9, 12, 15],
        "hat_mode": "8th_drive",
        "chorus_top": "ride",
        "fill_flavor": "chop_break",
    },
    "trap_halftime": {
        "id": "trap_halftime",
        "label": "Half-Time / Bounce",
        "subtitle": "Beat-3 backbeat snare, rolling triplet/32nd hat bursts, sub-friendly space",
        "bpm": 140,
        "swing": 0.06,
        "pocket_ms": 4.0,
        "complexity": 0.56,
        "energy": 0.66,
        "humanize": 0.34,
        "fill_amount": 0.50,
        "kit_character": "club_clean",
        "kick_base": [0, 10],
        "kick_alt": [0, 6, 11],
        "kick_busy": [0, 3, 6, 11, 14],
        "snare_steps": [8],
        "clap_layer": True,
        "ghost_steps": [14, 15],
        "hat_mode": "trap_rolls",
        "chorus_top": "open_bark",
        "fill_flavor": "snare_build",
    },
    "motown_soul": {
        "id": "motown_soul",
        "label": "60s Soul / Tambourine",
        "subtitle": "Four-on-the-snare & tambourine drive, warm kicks, melodic tom turnarounds",
        "bpm": 118,
        "swing": 0.14,
        "pocket_ms": 5.0,
        "complexity": 0.52,
        "energy": 0.64,
        "humanize": 0.58,
        "fill_amount": 0.60,
        "kit_character": "warm_studio",
        "kick_base": [0, 6, 8, 10],
        "kick_alt": [0, 3, 6, 8, 10, 14],
        "kick_busy": [0, 2, 6, 8, 10, 14],
        "snare_steps": [0, 4, 8, 12],
        "tamb_quarter": True,
        "ghost_steps": [7, 15],
        "hat_mode": "8th",
        "chorus_top": "ride",
        "fill_flavor": "tom_cascade",
    },
    "brushes_ballad": {
        "id": "brushes_ballad",
        "label": "Intimate Slow Jam / Half-Time Ballad",
        "subtitle": "Cross-stick verse pocket, warm breathing hats, big emotional chorus lift",
        "bpm": 72,
        "swing": 0.18,
        "pocket_ms": 9.0,
        "complexity": 0.40,
        "energy": 0.44,
        "humanize": 0.65,
        "fill_amount": 0.46,
        "kit_character": "warm_studio",
        "kick_base": [0, 8],
        "kick_alt": [0, 6, 8, 14],
        "kick_busy": [0, 3, 6, 8, 10, 14],
        "snare_steps": [4, 12],
        "verse_rim": True,
        "ghost_steps": [7, 11, 15],
        "hat_mode": "16th_light",
        "chorus_top": "ride",
        "fill_flavor": "tom_cascade",
    },
}

STYLE_ORDER = tuple(STYLES.keys())

# ---------------------------------------------------------------------------
# Song Section Arrangement Templates
# ---------------------------------------------------------------------------
ARRANGEMENT_PRESETS: dict[str, dict[str, Any]] = {
    "full_song": {
        "id": "full_song",
        "label": "Full Song (64 Bars)",
        "bars": 64,
        "sections": [
            {"name": "Intro",      "role": "intro",      "bars": 4, "energy_offset":  0.00, "complexity_offset":  0.00},
            {"name": "Verse 1",    "role": "verse",      "bars": 8, "energy_offset":  0.00, "complexity_offset":  0.00},
            {"name": "Pre-Chorus", "role": "pre_chorus", "bars": 4, "energy_offset":  0.00, "complexity_offset":  0.00},
            {"name": "Chorus 1",   "role": "chorus",     "bars": 8, "energy_offset":  0.00, "complexity_offset":  0.00},
            {"name": "Verse 2",    "role": "verse",      "bars": 8, "energy_offset": +0.06, "complexity_offset": +0.08},
            {"name": "Pre-Chorus", "role": "pre_chorus", "bars": 4, "energy_offset": +0.04, "complexity_offset": +0.04},
            {"name": "Chorus 2",   "role": "chorus",     "bars": 8, "energy_offset": +0.06, "complexity_offset": +0.05},
            {"name": "Bridge",     "role": "bridge",     "bars": 8, "energy_offset":  0.00, "complexity_offset":  0.00},
            {"name": "Chorus 3",   "role": "chorus",     "bars": 8, "energy_offset": +0.12, "complexity_offset": +0.10},
            {"name": "Outro",      "role": "outro",      "bars": 4, "energy_offset":  0.00, "complexity_offset":  0.00},
        ],
    },
    "jam_sketch": {
        "id": "jam_sketch",
        "label": "Jam Sketch (48 Bars)",
        "bars": 48,
        "sections": [
            {"name": "Count-In / Intro", "role": "intro",  "bars": 4,  "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Verse Groove",     "role": "verse",  "bars": 16, "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Chorus Lift",      "role": "chorus", "bars": 16, "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Breakdown",        "role": "bridge", "bars": 8,  "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Outro",            "role": "outro",  "bars": 4,  "energy_offset": 0.0, "complexity_offset": 0.0},
        ],
    },
    "short_hook": {
        "id": "short_hook",
        "label": "Short Hook (24 Bars)",
        "bars": 24,
        "sections": [
            {"name": "Intro",  "role": "intro",  "bars": 4, "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Verse",  "role": "verse",  "bars": 8, "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Chorus", "role": "chorus", "bars": 8, "energy_offset": 0.0, "complexity_offset": 0.0},
            {"name": "Outro",  "role": "outro",  "bars": 4, "energy_offset": 0.0, "complexity_offset": 0.0},
        ],
    },
    "endless_pocket": {
        "id": "endless_pocket",
        "label": "Endless Pocket (32 Bars)",
        "bars": 32,
        "sections": [
            {"name": "Groove A",        "role": "verse",      "bars": 8, "energy_offset": 0.00, "complexity_offset": 0.00},
            {"name": "Groove B",        "role": "verse",      "bars": 8, "energy_offset": 0.08, "complexity_offset": 0.10},
            {"name": "Turnaround Lift", "role": "pre_chorus", "bars": 8, "energy_offset": 0.06, "complexity_offset": 0.12},
            {"name": "Peak Groove",     "role": "chorus",     "bars": 8, "energy_offset": 0.10, "complexity_offset": 0.08},
        ],
    },
}

ARRANGEMENT_ORDER = tuple(ARRANGEMENT_PRESETS.keys())


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def bjorklund(pulses: int, steps: int, rotation: int = 0) -> list[int]:
    """Generate a Bjorklund Euclidean binary rhythm E(pulses, steps) with optional rotation."""
    steps = max(1, int(steps))
    pulses = max(0, min(steps, int(pulses)))
    if pulses == 0:
        return [0] * steps
    if pulses == steps:
        return [1] * steps
    pattern: list[int] = []
    counts: list[int] = []
    remainders: list[int] = [pulses]
    divisor = steps - pulses
    level = 0
    while True:
        counts.append(divisor // remainders[level])
        remainders.append(divisor % remainders[level])
        divisor = remainders[level]
        level += 1
        if remainders[level] <= 1:
            break
    counts.append(divisor)

    def _build(lvl: int) -> None:
        if lvl == -1:
            pattern.append(0)
        elif lvl == -2:
            pattern.append(1)
        else:
            for _ in range(counts[lvl]):
                _build(lvl - 1)
            if remainders[lvl] != 0:
                _build(lvl - 2)

    _build(level)
    first_one = pattern.index(1)
    out = pattern[first_one:] + pattern[:first_one]
    if rotation:
        r = int(rotation) % steps
        out = out[-r:] + out[:-r]
    return out


def presets_catalogue() -> dict[str, Any]:
    """Metadata dictionary returned to Studio and external callers."""
    styles_out = []
    for sid in STYLE_ORDER:
        s = STYLES[sid]
        styles_out.append({
            "id": s["id"],
            "label": s["label"],
            "subtitle": s["subtitle"],
            "bpm": s["bpm"],
            "swing": s["swing"],
            "pocket_ms": s["pocket_ms"],
            "complexity": s["complexity"],
            "energy": s["energy"],
            "humanize": s["humanize"],
            "fill_amount": s["fill_amount"],
            "kit_character": s["kit_character"],
        })
    arrangements_out = [ARRANGEMENT_PRESETS[aid] for aid in ARRANGEMENT_ORDER]
    return {
        "styles": styles_out,
        "arrangements": arrangements_out,
        "kit_presets": [
            {"id": kid, "label": BUILTIN_KIT_PRESETS[kid]["label"], "subtitle": BUILTIN_KIT_PRESETS[kid]["subtitle"]}
            for kid in KIT_PRESET_ORDER
        ],
        "defaults": {
            "style": "indie_pocket",
            "arrangement": "full_song",
            "seed_mode": "none",
            "kit_mode": "new_kit",
            "kit_preset": "studio_acoustic",
            "bpm": 98.0,
            "complexity": 0.50,
            "energy": 0.58,
            "swing": 0.12,
            "pocket_ms": 6.0,
            "humanize": 0.55,
            "fill_amount": 0.55,
            "variation": 0.45,
            "seed": 42,
        },
        "gm_map": GM_DRUM_NAMES,
    }


# ---------------------------------------------------------------------------
# Seed Groove DNA Extraction (MIDI & Recorded Audio Loops)
# ---------------------------------------------------------------------------
def _classify_midi_pitch(pitch: int) -> str:
    p = int(pitch)
    if p in (35, 36):
        return "kick"
    if p in (37, 38, 39, 40):
        return "snare"
    if p in (46,):
        return "hat_open"
    if p in (42, 44, 51, 53, 59):
        return "hat_closed"
    if p in (41, 43, 45, 47, 48, 50):
        return "tom"
    if p in (49, 52, 55, 57):
        return "crash"
    return "perc"


def _infer_loop_bars(max_beat: float, length_beats: float | None = None) -> int:
    raw_beats = float(length_beats) if (length_beats and length_beats > 0) else max(1.0, math.ceil(max_beat))
    raw_bars = max(1, int(round(raw_beats / 4.0)))
    for candidate in (1, 2, 4, 8):
        if raw_bars <= candidate:
            return candidate
    return 8


def _extract_dna_from_events(
    events: list[dict[str, Any]],
    loop_bars: int,
    bpm: float,
    source_kind: str,
    name: str = "Seed Groove",
) -> dict[str, Any]:
    """Convert [{role, pitch, beat, vel}] into a normalized Groove DNA dictionary."""
    loop_bars = max(1, min(8, int(loop_bars)))
    total_steps = loop_bars * 16
    loop_beats = loop_bars * 4.0
    bpm = _clamp(bpm or 120.0, 40.0, 240.0)

    kick_grid = [0] * total_steps
    snare_grid = [0] * total_steps
    hat_grid = [0] * total_steps
    open_hat_steps: set[int] = set()
    tom_steps: dict[int, tuple[int, int]] = {}
    perc_steps: dict[int, int] = {}

    step_offsets_accum: list[list[float]] = [[] for _ in range(16)]
    odd_16th_offsets: list[float] = []
    kick_downbeat_offsets: list[float] = []
    snare_backbeat_offsets: list[float] = []

    for ev in events:
        b_raw = float(ev["beat"]) % loop_beats
        vel = max(1, min(127, int(round(ev["vel"]))))
        role = str(ev["role"])
        step_float = b_raw * 4.0
        nearest = int(round(step_float))
        offset_beats = (step_float - nearest) * 0.25  # [-0.125 .. +0.125] beats
        step_idx = nearest % total_steps
        step16 = step_idx % 16

        if abs(offset_beats) <= 0.11:
            step_offsets_accum[step16].append(offset_beats)

        if role == "kick":
            if vel > kick_grid[step_idx]:
                kick_grid[step_idx] = vel
            if step16 in (0, 8) and abs(offset_beats) <= 0.08:
                kick_downbeat_offsets.append(offset_beats)
        elif role == "snare":
            if vel > snare_grid[step_idx]:
                snare_grid[step_idx] = vel
            if step16 in (4, 8, 12) and vel >= 55 and abs(offset_beats) <= 0.10:
                snare_backbeat_offsets.append(offset_beats)
        elif role in ("hat_closed", "hat_open"):
            if vel > hat_grid[step_idx]:
                hat_grid[step_idx] = vel
            if role == "hat_open":
                open_hat_steps.add(step_idx)
            if step16 % 2 == 1 and offset_beats >= -0.02 and offset_beats <= 0.11:
                odd_16th_offsets.append(offset_beats)
        elif role == "tom":
            prev = tom_steps.get(step_idx)
            if not prev or vel > prev[1]:
                tom_steps[step_idx] = (int(ev.get("pitch", TOM_MID)), vel)
        elif role == "perc":
            if vel > perc_steps.get(step_idx, 0):
                perc_steps[step_idx] = vel

        if role in ("kick", "snare") and step16 % 2 == 1 and 0.0 <= offset_beats <= 0.11:
            odd_16th_offsets.append(offset_beats)

    # Guarantee at least an anchor beat-1 kick if input was totally empty
    if sum(kick_grid) == 0 and sum(snare_grid) == 0 and sum(hat_grid) == 0:
        kick_grid[0] = 104
        if total_steps >= 16:
            snare_grid[4] = 100
            snare_grid[12] = 102

    # Measured swing: odd 16th delay mapped to [0.0 .. 0.65] (0.0833 beats = triplet = ~0.60 swing)
    if odd_16th_offsets:
        mean_odd = float(np.median(odd_16th_offsets))
        measured_swing = _clamp(mean_odd / 0.135, 0.0, 0.65)
    else:
        measured_swing = 0.0

    # Measured pocket_ms: backbeat snare offset minus downbeat kick offset
    anchor_off = float(np.median(kick_downbeat_offsets)) if kick_downbeat_offsets else 0.0
    if snare_backbeat_offsets:
        snare_rel_beats = float(np.median(snare_backbeat_offsets)) - anchor_off
        pocket_ms = _clamp(snare_rel_beats * (60000.0 / bpm), -10.0, 25.0)
    else:
        pocket_ms = 0.0

    # Residual per-step micro-timing offsets (after removing uniform swing so we never double-swing)
    timing_offsets = []
    for s16 in range(16):
        vals = step_offsets_accum[s16]
        if not vals:
            timing_offsets.append(0.0)
            continue
        med = float(np.median(vals)) - anchor_off
        if s16 % 2 == 1:
            med -= measured_swing * 0.135
        timing_offsets.append(round(_clamp(med, -0.045, 0.045), 5))

    kick_hits = sum(1 for v in kick_grid if v > 0)
    snare_hits = sum(1 for v in snare_grid if v > 0)
    hat_hits = sum(1 for v in hat_grid if v > 0)
    swing_pct = int(round(50.0 + measured_swing * 38.0))
    pocket_txt = f"{pocket_ms:+.0f}ms pocket" if abs(pocket_ms) >= 1.0 else "tight grid"
    summary = (
        f"Seeded from '{name}' ({source_kind.upper()}, {loop_bars}b @ {bpm:.0f} BPM) · "
        f"{kick_hits + snare_hits} kick/snare hits · {hat_hits} hats · {swing_pct}% swing · {pocket_txt}"
    )

    return {
        "name": str(name or "Seed Groove"),
        "source_kind": source_kind,
        "detected_bpm": round(float(bpm), 2),
        "loop_bars": loop_bars,
        "total_steps": total_steps,
        "kick_grid": kick_grid,
        "snare_grid": snare_grid,
        "hat_grid": hat_grid,
        "open_hat_steps": sorted(open_hat_steps),
        "tom_steps": {str(k): [p, v] for k, (p, v) in tom_steps.items()},
        "perc_steps": {str(k): v for k, v in perc_steps.items()},
        "swing": round(measured_swing, 4),
        "pocket_ms": round(pocket_ms, 2),
        "timing_offsets": timing_offsets,
        "kick_hits": kick_hits,
        "snare_hits": snare_hits,
        "hat_hits": hat_hits,
        "summary": summary,
    }


def analyze_midi_seed(
    notes: list[dict[str, Any]],
    length_beats: float | None = None,
    bpm: float = 120.0,
    name: str = "MIDI Clip",
) -> dict[str, Any]:
    """Analyze a recorded MIDI drum clip into a Groove DNA profile."""
    parsed: list[dict[str, Any]] = []
    max_beat = 0.0
    for n in notes or []:
        if not isinstance(n, dict):
            continue
        if n.get("mute") in (1, True):
            continue
        pitch = int(n.get("pitch", n.get("key", n.get("n", 36))))
        beat = float(n.get("start_time", n.get("start", n.get("t", n.get("b", 0.0)))))
        dur = float(n.get("duration", n.get("dur", n.get("len", n.get("l", 0.25)))))
        vel = int(round(float(n.get("velocity", n.get("vel", n.get("v", 96))))))
        if beat < -0.125:
            continue
        beat = max(0.0, beat)
        max_beat = max(max_beat, beat + max(0.125, min(1.0, dur)))
        parsed.append({
            "role": _classify_midi_pitch(pitch),
            "pitch": pitch,
            "beat": beat,
            "vel": vel,
        })
    loop_bars = _infer_loop_bars(max_beat, length_beats)
    return _extract_dna_from_events(parsed, loop_bars=loop_bars, bpm=bpm, source_kind="midi", name=name)


def _bandpass_env(mono: np.ndarray, sr: int, lo_hz: float, hi_hz: float, hop: int) -> np.ndarray:
    """Compute a half-wave-rectified frame RMS/transient envelope in [lo_hz, hi_hz]."""
    nyq = 0.5 * sr
    lo = max(18.0, min(lo_hz, nyq * 0.90))
    hi = max(lo + 40.0, min(hi_hz, nyq * 0.96))
    try:
        from scipy.signal import butter, sosfiltfilt
        sos = butter(3, [lo / nyq, hi / nyq], btype="bandpass", output="sos")
        y = sosfiltfilt(sos, mono).astype(np.float32)
    except Exception:
        freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
        spec = np.fft.rfft(mono)
        mask = ((freqs >= lo) & (freqs <= hi)).astype(np.float32)
        y = np.fft.irfft(spec * mask, n=len(mono)).astype(np.float32)

    n_frames = max(1, len(y) // hop)
    trimmed = y[: n_frames * hop].reshape(n_frames, hop)
    rms = np.sqrt(np.mean(trimmed * trimmed, axis=1) + 1e-12)
    return rms


def _onset_flux(rms: np.ndarray) -> np.ndarray:
    diff = np.maximum(0.0, np.diff(rms, prepend=0.0))
    if len(diff) >= 3:
        smoothed = np.convolve(diff, np.array([0.20, 0.60, 0.20], dtype=np.float32), mode="same")
        smoothed[0] = max(float(diff[0]) * 0.85, float(smoothed[0]))
        return smoothed
    return diff


def _pick_peaks(
    env: np.ndarray,
    rms: np.ndarray,
    min_dist_frames: int,
    rel_thresh: float = 0.22,
) -> list[tuple[int, float]]:
    if len(env) < 3:
        return []
    peak_max = float(np.max(env))
    if peak_max <= 1e-7:
        return []
    thresh = peak_max * rel_thresh
    candidates: list[tuple[int, float]] = []
    if float(env[0]) >= thresh and float(env[0]) >= float(env[1]):
        candidates.append((0, float(env[0])))
    for i in range(1, len(env) - 1):
        v = float(env[i])
        if v >= thresh and v >= float(env[i - 1]) and v >= float(env[i + 1]):
            if v == float(env[i - 1]) and i > 1 and float(env[i - 1]) >= float(env[i - 2]):
                continue
            # Reject decaying-tail ripples: require local RMS rise over the preceding frames
            pre_lo = max(0, i - 5)
            pre_hi = max(1, i - 1)
            pre_rms = float(np.min(rms[pre_lo:pre_hi])) if i >= 2 else 0.0
            cur_rms = float(np.max(rms[i : min(len(rms), i + 2)]))
            if i >= 3 and cur_rms < pre_rms * 1.30:
                continue
            candidates.append((i, v))

    # Non-maximum suppression within min_dist_frames (strongest peak wins)
    candidates.sort(key=lambda x: x[1], reverse=True)
    kept: list[tuple[int, float]] = []
    for idx, val in candidates:
        if all(abs(idx - k_idx) >= min_dist_frames for k_idx, _ in kept):
            kept.append((idx, val))
    kept.sort(key=lambda x: x[0])
    return kept


def _estimate_bpm_and_bars(
    duration_sec: float,
    onset_env: np.ndarray,
    frame_sr: float,
    bpm_hint: float | None = None,
    bars_hint: int | None = None,
) -> tuple[float, int]:
    if bpm_hint and bpm_hint > 0:
        bpm = _clamp(bpm_hint, 45.0, 220.0)
        if bars_hint and bars_hint > 0:
            return bpm, max(1, min(8, int(bars_hint)))
        raw_bars = max(1, int(round((duration_sec * bpm / 60.0) / 4.0)))
        for c in (1, 2, 4, 8):
            if abs(raw_bars - c) <= 1 or raw_bars <= c:
                return bpm, c
        return bpm, 8

    # Autocorrelation of onset envelope combined with integer-bar loop length prior
    x = onset_env - float(np.mean(onset_env))
    norm = float(np.dot(x, x)) + 1e-9
    ac = np.correlate(x, x, mode="full")[len(x) - 1 :] / norm

    best_score = -1.0
    best_bpm = 120.0
    best_bars = 2

    if bars_hint and bars_hint > 0:
        bar_candidates = (max(1, min(8, int(bars_hint))),)
    else:
        bar_candidates = (1, 2, 4, 8)

    for b_cand in bar_candidates:
        cand_bpm = (b_cand * 4.0 * 60.0) / max(0.4, duration_sec)
        if not (62.0 <= cand_bpm <= 185.0):
            continue
        lag = int(round((60.0 / cand_bpm) * frame_sr))
        score = 0.25
        for mult, wt in ((1, 1.0), (2, 0.65), (0.5, 0.4)):
            lg = int(round(lag * mult))
            if 2 <= lg < len(ac):
                w_lo = max(1, lg - 2)
                w_hi = min(len(ac), lg + 3)
                score += wt * float(np.max(ac[w_lo:w_hi]))
        # Gentle musical tempo center preference around 85-135 BPM
        if 78.0 <= cand_bpm <= 145.0:
            score += 0.12
        if score > best_score:
            best_score = score
            best_bpm = cand_bpm
            best_bars = b_cand

    if best_score < 0:
        # Arbitrary length recording (not a trimmed bar loop): pure autocorrelation BPM
        for cand_bpm in range(72, 168):
            lag = int(round((60.0 / cand_bpm) * frame_sr))
            if 2 <= lag < len(ac):
                sc = float(ac[lag]) + (0.5 * float(ac[lag * 2]) if lag * 2 < len(ac) else 0.0)
                if sc > best_score:
                    best_score = sc
                    best_bpm = float(cand_bpm)
        best_bars = max(1, min(8, int(round((duration_sec * best_bpm / 60.0) / 4.0))))

    return round(best_bpm, 2), best_bars


def _load_audio_mono(
    audio_path_or_array: str | Path | np.ndarray,
    sr: int | None = None,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> tuple[np.ndarray, int, str]:
    if isinstance(audio_path_or_array, np.ndarray):
        arr = np.asarray(audio_path_or_array, dtype=np.float32)
        rate = int(sr or 44100)
        mono = arr.mean(axis=1) if arr.ndim > 1 else arr
        label = "Audio Buffer"
    else:
        p = Path(str(audio_path_or_array)).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"audio file not found: {p.name}")
        label = p.stem
        import soundfile as sf
        data, rate = sf.read(str(p), dtype="float32", always_2d=True)
        mono = data.mean(axis=1)

    if start_sec is not None or end_sec is not None:
        i0 = max(0, int(round(float(start_sec or 0.0) * rate)))
        i1 = min(len(mono), int(round(float(end_sec) * rate))) if end_sec is not None else len(mono)
        if i1 > i0 + int(0.2 * rate):
            mono = mono[i0:i1]

    # Cap analysis length at 32 seconds so UI stays instantaneous even on full stems
    max_samples = int(32.0 * rate)
    if len(mono) > max_samples:
        mono = mono[:max_samples]
    peak = float(np.max(np.abs(mono))) if len(mono) else 0.0
    if peak > 1e-6:
        mono = mono / peak
    return mono, rate, label


def analyze_audio_seed(
    audio_path_or_array: str | Path | np.ndarray,
    sr: int | None = None,
    bpm: float | None = None,
    loop_bars: int | None = None,
    start_sec: float | None = None,
    end_sec: float | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Decompose a recorded drum audio loop into Kick, Snare, and Hi-Hat Groove DNA."""
    mono, rate, auto_label = _load_audio_mono(
        audio_path_or_array, sr=sr, start_sec=start_sec, end_sec=end_sec
    )
    label = str(name or auto_label or "Audio Drum Loop")
    if len(mono) < int(0.2 * rate):
        raise ValueError("audio clip is too short to extract a drum groove")

    hop = max(32, int(round(rate * 0.003)))  # ~3 ms onset resolution
    frame_sr = rate / float(hop)
    duration_sec = len(mono) / float(rate)

    # 3-band decomposition + snare core body detector (340-1800 Hz, above kick pitch sweep)
    rms_kick = _bandpass_env(mono, rate, 28.0, 130.0, hop)
    rms_snare = _bandpass_env(mono, rate, 280.0, 2600.0, hop)
    rms_body = _bandpass_env(mono, rate, 340.0, 1800.0, hop)
    rms_hat = _bandpass_env(mono, rate, 5600.0, min(16000.0, rate * 0.47), hop)

    flux_kick = _onset_flux(rms_kick)
    flux_snare = _onset_flux(rms_snare)
    flux_body = _onset_flux(rms_body)
    flux_hat = _onset_flux(rms_hat)

    combined_flux = (
        flux_kick / (float(np.max(flux_kick)) + 1e-7)
        + flux_snare / (float(np.max(flux_snare)) + 1e-7)
        + 0.6 * flux_hat / (float(np.max(flux_hat)) + 1e-7)
    )
    est_bpm, est_bars = _estimate_bpm_and_bars(
        duration_sec, combined_flux, frame_sr, bpm_hint=bpm, bars_hint=loop_bars
    )
    sec_per_beat = 60.0 / est_bpm

    sixteenth_frames = max(4, int(round(sec_per_beat * 0.22 * frame_sr)))
    min_kick_frames = max(sixteenth_frames, int(round(0.115 * frame_sr)))
    min_snare_frames = max(sixteenth_frames, int(round(0.095 * frame_sr)))
    min_hat_frames = max(3, int(round(min(0.075, sec_per_beat * 0.20) * frame_sr)))

    kick_peaks = _pick_peaks(flux_kick, rms_kick, min_kick_frames, rel_thresh=0.26)
    snare_peaks = _pick_peaks(flux_snare, rms_snare, min_snare_frames, rel_thresh=0.22)
    hat_peaks = _pick_peaks(flux_hat, rms_hat, min_hat_frames, rel_thresh=0.20)

    max_k = max((v for _, v in kick_peaks), default=1.0)
    max_s = max((v for _, v in snare_peaks), default=1.0)
    max_h = max((v for _, v in hat_peaks), default=1.0)
    max_body = float(np.max(flux_body)) + 1e-7

    kick_frames = [f for f, _ in kick_peaks]
    events: list[dict[str, Any]] = []

    for f_idx, val in kick_peaks:
        t_sec = (f_idx * hop) / float(rate)
        vel = int(round(58 + 64 * (val / max_k) ** 0.65))
        events.append({"role": "kick", "pitch": KICK, "beat": t_sec / sec_per_beat, "vel": vel})

    max_rk = float(np.max(rms_kick)) + 1e-7
    for f_idx, val in snare_peaks:
        # Suppress kick+hat bleed unless mid-range snare shell body (340-1800 Hz) is strong
        k_lo = max(0, f_idx - max(4, int(round(0.025 * frame_sr))))
        k_hi = min(len(rms_kick), f_idx + max(6, int(round(0.045 * frame_sr))))
        local_kick = float(np.max(rms_kick[k_lo:k_hi])) / max_rk
        near_kick = any(-int(round(0.045 * frame_sr)) <= (f_idx - kf) <= int(round(0.030 * frame_sr)) for kf in kick_frames) or (local_kick > 0.42)
        w0 = max(0, f_idx - 1)
        w1 = min(len(flux_body), f_idx + 3)
        body_norm = float(np.max(flux_body[w0:w1])) / max_body
        snare_norm = val / max_s
        if near_kick and (body_norm < 0.72 or snare_norm < 0.72):
            continue
        t_sec = (f_idx * hop) / float(rate)
        vel = int(round(36 + 82 * (snare_norm ** 0.72)))
        events.append({"role": "snare", "pitch": SNARE, "beat": t_sec / sec_per_beat, "vel": vel})

    # Distinguish open vs closed hats by high-band sustain 35..100ms after onset
    tail_lo = max(2, int(round(0.035 * frame_sr)))
    tail_hi = max(tail_lo + 2, int(round(0.105 * frame_sr)))
    snare_frames = [int(round(e["beat"] * sec_per_beat * frame_sr)) for e in events if e["role"] == "snare" and e["vel"] >= 70]

    for f_idx, val in hat_peaks:
        # Skip pure snare wire transient unless high band is prominent on its own
        near_snare = any(abs(f_idx - sf_i) <= max(2, int(round(0.018 * frame_sr))) for sf_i in snare_frames)
        norm_h = val / max_h
        if near_snare and norm_h < 0.42:
            continue
        peak_rms = float(np.max(rms_hat[f_idx : min(len(rms_hat), f_idx + 3)])) + 1e-8
        t0 = min(len(rms_hat), f_idx + tail_lo)
        t1 = min(len(rms_hat), f_idx + tail_hi)
        sustain_ratio = (float(np.mean(rms_hat[t0:t1])) / peak_rms) if t1 > t0 else 0.0
        is_open = sustain_ratio > 0.36 and norm_h > 0.35
        t_sec = (f_idx * hop) / float(rate)
        vel = int(round(44 + 68 * (norm_h ** 0.70)))
        events.append({
            "role": "hat_open" if is_open else "hat_closed",
            "pitch": HAT_OPEN if is_open else HAT_CLOSED,
            "beat": t_sec / sec_per_beat,
            "vel": vel,
        })

    return _extract_dna_from_events(events, loop_bars=est_bars, bpm=est_bpm, source_kind="audio", name=label)


# ---------------------------------------------------------------------------
# Humanization, Micro-Timing, Choke & 4-Limb Physical Constraint Engine
# ---------------------------------------------------------------------------
def _apply_groove_and_humanize(
    raw_notes: list[dict[str, Any]],
    clip_beats: float,
    bpm: float,
    swing: float,
    pocket_ms: float,
    humanize: float,
    rng: random.Random,
    seed_offsets: list[float] | None = None,
) -> list[dict[str, Any]]:
    """Apply swing, inter-voice pocket (ms), correlated bar drift, Gaussian velocity humanization,
    4-limb physical constraints, and hi-hat choking."""
    beats_per_ms = bpm / 60000.0
    pocket_beats = pocket_ms * beats_per_ms

    # Correlated AR(1) random walk per beat so timing breathes like a real human drummer
    n_beats = max(1, int(math.ceil(clip_beats)) + 1)
    beat_drift = [0.0] * n_beats
    cur_drift = 0.0
    max_drift_beats = 4.5 * beats_per_ms * humanize
    for bi in range(1, n_beats):
        cur_drift = 0.68 * cur_drift + rng.gauss(0.0, max_drift_beats * 0.45)
        cur_drift = _clamp(cur_drift, -max_drift_beats, max_drift_beats)
        beat_drift[bi] = cur_drift

    processed: list[dict[str, Any]] = []
    for n in raw_notes:
        pitch = int(n["pitch"])
        grid_beat = float(n["start_time"])
        dur = float(n["duration"])
        vel = float(n["velocity"])
        is_fill = bool(n.get("fill", False))

        step16 = int(round(grid_beat * 4.0)) % 16
        frac_in_half = grid_beat % 0.5
        is_odd_16th = abs(frac_in_half - 0.25) < 0.03

        # 1. Swing on odd 16th subdivisions (up to +0.088 beats at heavy MPC swing)
        dt = (swing * 0.135) if is_odd_16th else 0.0

        # 2. Seed DNA micro-timing template if present
        if seed_offsets and len(seed_offsets) == 16 and not is_fill:
            dt += float(seed_offsets[step16]) * 0.85

        # 3. Inter-voice pocket: backbeat snares/rims/claps lean into pocket_ms; upbeats lean 55%; downbeat 1 stays tight!
        is_bar1_downbeat = grid_beat < 0.05
        if not is_bar1_downbeat:
            if pitch in (SNARE, RIM, CLAP) and (step16 in (4, 8, 12)):
                dt += pocket_beats
            elif pitch in (HAT_CLOSED, HAT_OPEN, RIDE, TAMB) and (step16 % 4 != 0):
                dt += pocket_beats * 0.52
            elif pitch == KICK and step16 == 0:
                dt += pocket_beats * 0.10  # Kick downbeat anchors the pocket

        # 4. Correlated human drift + micro Gaussian jitter
        if humanize > 0.001 and not is_bar1_downbeat:
            b_idx = min(n_beats - 1, max(0, int(grid_beat)))
            jitter_sigma = (2.6 if pitch in (KICK, SNARE, RIM) else 3.8) * beats_per_ms * humanize
            dt += beat_drift[b_idx] + rng.gauss(0.0, jitter_sigma)

        # 5. Velocity accent curve + Gaussian humanization
        if pitch in (HAT_CLOSED, RIDE, TAMB) and not is_fill:
            curve_mul = 1.0 - (1.0 - HAT_16TH_CURVE[step16 % 4]) * (0.45 + 0.45 * humanize)
            vel *= curve_mul

        if humanize > 0.001:
            vel_sigma = (3.5 if pitch == KICK else 5.2) * humanize
            vel += rng.gauss(0.0, vel_sigma)

        final_t = _clamp(grid_beat + dt, 0.0, max(0.0, clip_beats - 0.03))
        final_dur = _clamp(dur, 0.05, max(0.05, clip_beats - final_t))
        final_vel = int(round(_clamp(vel, 16.0, 127.0)))
        processed.append({
            "pitch": pitch,
            "start_time": round(final_t, 4),
            "duration": round(final_dur, 4),
            "velocity": final_vel,
        })

    return enforce_limb_constraints(processed, clip_beats=clip_beats)


def enforce_limb_constraints(notes: list[dict[str, Any]], clip_beats: float | None = None) -> list[dict[str, Any]]:
    """Enforce human 4-limb physical limits (max 2 simultaneous hand hits, valid foot hat state)
    and truncate open hi-hat durations when choked by a closed or pedal hi-hat."""
    if not notes:
        return []
    ordered = sorted(notes, key=lambda x: (x["start_time"], -HAND_PRIORITY.get(x["pitch"], 65)))

    # Deduplicate identical pitch within 20 milli-beats
    deduped: list[dict[str, Any]] = []
    last_by_pitch: dict[int, dict[str, Any]] = {}
    for n in ordered:
        p = n["pitch"]
        prev = last_by_pitch.get(p)
        if prev is not None and abs(n["start_time"] - prev["start_time"]) < 0.025:
            if n["velocity"] > prev["velocity"]:
                prev["velocity"] = n["velocity"]
            continue
        copy_n = dict(n)
        deduped.append(copy_n)
        last_by_pitch[p] = copy_n

    # Group simultaneous hits within a 0.03-beat (~15 ms) window and cap hand hits at 2
    cleaned: list[dict[str, Any]] = []
    i = 0
    total = len(deduped)
    while i < total:
        j = i + 1
        t0 = deduped[i]["start_time"]
        while j < total and (deduped[j]["start_time"] - t0) < 0.030:
            j += 1
        cluster = deduped[i:j]
        feet = [c for c in cluster if c["pitch"] in FOOT_PITCHES]
        hands = [c for c in cluster if c["pitch"] in HAND_PITCHES]
        other = [c for c in cluster if c["pitch"] not in FOOT_PITCHES and c["pitch"] not in HAND_PITCHES]

        # Left foot cannot press pedal hat while hand plays open hat
        has_open_hat = any(c["pitch"] == HAT_OPEN for c in hands)
        if has_open_hat:
            feet = [c for c in feet if c["pitch"] != HAT_PEDAL]
            hands = [c for c in hands if c["pitch"] != HAT_CLOSED]

        if len(hands) > 2:
            hands.sort(key=lambda c: (HAND_PRIORITY.get(c["pitch"], 50), c["velocity"]), reverse=True)
            hands = hands[:2]

        cleaned.extend(feet)
        cleaned.extend(hands)
        cleaned.extend(other)
        i = j

    cleaned.sort(key=lambda x: (x["start_time"], x["pitch"]))

    # Choke open hi-hat (46) whenever closed hat (42) or pedal hat (44) follows
    open_active: list[dict[str, Any]] = []
    for n in cleaned:
        p = n["pitch"]
        if p in (HAT_CLOSED, HAT_PEDAL) and open_active:
            for oh in open_active:
                gap = n["start_time"] - oh["start_time"]
                if 0.02 <= gap < oh["duration"]:
                    oh["duration"] = round(max(0.05, gap - 0.01), 4)
            open_active.clear()
        elif p == HAT_OPEN:
            open_active.append(n)

    if clip_beats is not None:
        for n in cleaned:
            if n["start_time"] + n["duration"] > clip_beats:
                n["duration"] = round(max(0.04, clip_beats - n["start_time"]), 4)

    return cleaned


# ---------------------------------------------------------------------------
# Turnaround & Fill Generator (Midpoint Mini-Turnarounds + Section Fills)
# ---------------------------------------------------------------------------
def _generate_turnaround_fill(
    bar_offset: float,
    fill_beats: float,
    flavor: str,
    eff_energy: float,
    eff_complexity: float,
    next_role: str | None,
    rng: random.Random,
) -> tuple[float, list[dict[str, Any]]]:
    """Generate a phrase-end turnaround fill in the last `fill_beats` of the bar starting at `bar_offset`.
    Returns `(cutoff_beat_in_clip, fill_notes)` so groove notes after `cutoff_beat` are replaced cleanly."""
    fill_beats = _clamp(fill_beats, 1.0, 4.0)
    start_b = bar_offset + (4.0 - fill_beats)
    notes: list[dict[str, Any]] = []
    vel_top = 82.0 + 38.0 * eff_energy

    def f_add(pitch: int, rel_b: float, dur: float, vel: float) -> None:
        if 0.0 <= rel_b < fill_beats:
            notes.append({
                "pitch": pitch,
                "start_time": start_b + rel_b,
                "duration": dur,
                "velocity": _clamp(vel, 28.0, 126.0),
                "fill": True,
            })

    into_big = next_role in ("chorus", "pre_chorus")

    if fill_beats <= 1.2:
        # Crisp 1-beat pickup (ghost flam -> snare crack or open-hat bark)
        f_add(SNARE, 0.0, 0.16, vel_top * 0.56)
        f_add(HAT_OPEN if eff_energy < 0.6 else TOM_MID, 0.5, 0.22, vel_top * 0.84)
        f_add(TOM_LOW if into_big else SNARE, 0.75, 0.20, vel_top * 0.94)
        return start_b, notes

    if fill_beats <= 2.2:
        # 2-beat mini-turnaround (e.g. bar-4 midpoint or subtle verse transition)
        if flavor in ("ghost_flam", "chop_break"):
            f_add(KICK, 0.0, 0.22, vel_top * 0.82)
            f_add(SNARE, 0.38, 0.12, vel_top * 0.45)  # Grace flam
            f_add(SNARE, 0.50, 0.20, vel_top * 0.88)
            f_add(KICK, 1.00, 0.20, vel_top * 0.85)
            f_add(HAT_OPEN, 1.50, 0.42, vel_top * 0.82)
            if eff_complexity > 0.52:
                f_add(SNARE, 1.75, 0.18, vel_top * 0.92)
        else:
            # Classic High -> Mid -> Low tom cascade
            f_add(SNARE, 0.0, 0.20, vel_top * 0.78)
            f_add(TOM_HIGH, 0.50, 0.20, vel_top * 0.84)
            if eff_complexity > 0.45:
                f_add(TOM_HIGH, 0.75, 0.18, vel_top * 0.76)
            f_add(TOM_MID, 1.00, 0.22, vel_top * 0.90)
            f_add(TOM_LOW, 1.50, 0.24, vel_top * 0.98)
            f_add(KICK, 1.50, 0.24, vel_top * 0.92)
        return start_b, notes

    # Full 4-beat (1-bar) section-transition turnaround!
    if flavor == "snare_build" or (next_role == "chorus" and flavor in ("motorik_tom", "snare_build")):
        # 16th-note crescendo build with dramatic beat-4.5 breath ("drop") before Chorus Crash!
        n_steps = 14 if into_big else 16
        for s in range(n_steps):
            prog = s / float(max(1, n_steps - 1))
            v = vel_top * (0.42 + 0.58 * (prog ** 1.4))
            if s % 4 == 0 and s < 12:
                f_add(KICK, s * 0.25, 0.20, v * 0.95)
            if s % 2 == 0 or eff_complexity > 0.42 or s >= 8:
                drum = TOM_LOW if (flavor == "motorik_tom" and s % 4 == 2) else SNARE
                f_add(drum, s * 0.25, 0.18, v)
        if into_big:
            # Punchy unison hit on beat 4 ("3.0") leaving 3.5 open air before Chorus Bar 1 Crash!
            f_add(SNARE, 3.0, 0.25, vel_top * 1.04)
            f_add(TOM_LOW, 3.0, 0.25, vel_top * 0.98)
        return start_b, notes

    if flavor in ("chop_break", "funk_linear"):
        # Euclidean syncopated breakbeat / linear funk turnaround
        pulses = max(5, min(12, int(round(6 + 5 * eff_complexity))))
        euc = bjorklund(pulses, 16, rotation=rng.choice((0, 1, 2)))
        voices = [SNARE, TOM_HIGH, SNARE, TOM_MID, KICK, SNARE, TOM_LOW, HAT_OPEN]
        vi = 0
        for s in range(16):
            pos = s * 0.25
            if euc[s]:
                p = voices[vi % len(voices)]
                vi += 1
                if s >= 12 and p == KICK:
                    p = TOM_LOW
                f_add(p, pos, 0.20, vel_top * (0.72 + 0.28 * (s / 15.0)))
            elif eff_complexity > 0.55 and s % 2 == 1 and s < 14:
                f_add(SNARE, pos, 0.12, vel_top * 0.38)  # Linear ghost filler
        return start_b, notes

    # Melodic Studio Tom Cascade + Euclidean Accents (indie, soul, ballad, neo-soul)
    euc = bjorklund(max(5, min(11, int(round(5 + 5 * eff_complexity)))), 16, rotation=0)
    for s in range(16):
        pos = s * 0.25
        prog = s / 15.0
        if s < 4:
            if s == 0:
                f_add(KICK, pos, 0.24, vel_top * 0.88)
                f_add(SNARE, pos + 0.5, 0.20, vel_top * 0.82)
        else:
            if euc[s] or s in (4, 8, 12, 14):
                if s < 8:
                    drum = SNARE if s == 4 else TOM_HIGH
                elif s < 12:
                    drum = TOM_MID
                else:
                    drum = TOM_LOW
                f_add(drum, pos, 0.20, vel_top * (0.70 + 0.32 * prog))
                if s in (8, 14):
                    f_add(KICK, pos, 0.20, vel_top * 0.86)
    return start_b, notes


# ---------------------------------------------------------------------------
# Style & Seed Pattern Bar Generators
# ---------------------------------------------------------------------------
def _generate_style_bar(
    bar_idx: int,
    total_bars: int,
    role: str,
    style_spec: dict[str, Any],
    eff_complexity: float,
    eff_energy: float,
    rng: random.Random,
) -> list[dict[str, Any]]:
    """Generate 1 bar (beats 0..4 relative to bar_offset) for one of the 12 studio styles."""
    notes: list[dict[str, Any]] = []
    o = bar_idx * 4.0
    vel_scale = 0.64 + 0.42 * eff_energy

    def add(pitch: int, step_in_bar: float, dur: float, base_vel: float) -> None:
        notes.append({
            "pitch": pitch,
            "start_time": o + step_in_bar * 0.25,
            "duration": dur,
            "velocity": base_vel * vel_scale,
        })

    # 1. Crash on Bar 1 Beat 1 of Chorus, Pre-Chorus lift, or high-energy 8-bar boundary
    if bar_idx == 0 and role in ("chorus", "outro") and eff_energy >= 0.45:
        add(CRASH, 0, 1.2, 108)
    elif bar_idx > 0 and bar_idx % 8 == 0 and role == "chorus" and eff_energy >= 0.68:
        add(CRASH, 0, 1.2, 102)

    # 2. Kick Selection (complexity interpolates base -> alt -> busy + Euclidean micro-syncopation)
    if role == "intro" and bar_idx < total_bars - 1 and eff_energy < 0.42:
        kicks = [0, 8] if eff_complexity > 0.35 else [0]
    elif role == "bridge" and eff_energy < 0.45:
        kicks = [0, 10] if bar_idx % 2 == 1 else [0]
    elif eff_complexity < 0.34:
        kicks = list(style_spec["kick_base"])
    elif eff_complexity < 0.70:
        kicks = list(style_spec["kick_alt"] if (bar_idx % 2 == 1) else style_spec["kick_base"])
    else:
        kicks = list(style_spec["kick_busy"] if (bar_idx % 2 == 1) else style_spec["kick_alt"])
        # Add subtle Euclidean pickup kick on 4th bar when very busy
        if bar_idx % 4 == 2:
            euc_k = bjorklund(3, 16, rotation=2)
            for s, on in enumerate(euc_k):
                if on and s not in kicks and s not in (4, 12):
                    kicks.append(s)
                    break

    for ks in sorted(set(kicks)):
        is_down = ks in (0, 8)
        add(KICK, ks, 0.28, 110 if is_down else 94)

    # 3. Snare / Rimshot / Clap Backbeat + Ghost Notes
    use_rim = (
        (role in ("intro", "bridge") and eff_energy < 0.48)
        or (role == "verse" and style_spec.get("verse_rim") and eff_energy < 0.56)
    )
    snare_pitch = RIM if use_rim else SNARE
    snare_steps = list(
        style_spec.get("snare_alt", style_spec["snare_steps"])
        if (bar_idx % 2 == 1 and eff_complexity > 0.55 and "snare_alt" in style_spec)
        else style_spec["snare_steps"]
    )
    if role == "pre_chorus" and style_spec["id"] == "pop_modern":
        snare_steps = [8]  # Classic pop pre-chorus half-time pull!

    if not (role == "intro" and eff_energy < 0.26 and bar_idx < total_bars - 1):
        for ss in snare_steps:
            add(snare_pitch, ss, 0.24, 106 if not use_rim else 82)
            if (style_spec.get("clap_layer") and eff_energy > 0.50) or (
                style_spec.get("clap_chorus") and role == "chorus" and eff_energy > 0.58
            ):
                add(CLAP, ss, 0.22, 92)

    # Ghost snares scale smoothly with complexity
    if eff_complexity > 0.28 and snare_pitch == SNARE:
        ghost_pool = list(style_spec.get("ghost_steps", []))
        if eff_complexity > 0.72:
            euc_g = bjorklund(5, 16, rotation=1)
            for s, on in enumerate(euc_g):
                if on and s not in snare_steps and s not in ghost_pool and s % 4 != 0:
                    ghost_pool.append(s)
        prob = _clamp((eff_complexity - 0.22) * 1.15, 0.0, 0.95)
        for gs in ghost_pool:
            if gs not in snare_steps and rng.random() < prob:
                add(SNARE, gs, 0.14, rng.uniform(30, 46) / max(0.65, vel_scale))

    # 4. Top-End Cymbals / Hats (Energy elevates Closed Hat -> Open Hat / Ride!)
    hat_mode = style_spec["hat_mode"]
    chorus_top = style_spec["chorus_top"]
    is_lifted = (role == "chorus" and eff_energy >= 0.52) or eff_energy >= 0.78

    if is_lifted and chorus_top == "ride":
        step_size = 2 if eff_complexity < 0.72 else 1
        for s in range(0, 16, step_size):
            if step_size == 1 and s % 2 == 1 and rng.random() > 0.45:
                continue
            if not (bar_idx == 0 and s == 0 and role == "chorus"):
                add(RIDE, s, 0.30, 86 if s % 4 == 0 else 68)
            if s in (4, 12) and eff_complexity > 0.40:
                add(HAT_PEDAL, s, 0.18, 62)
    elif hat_mode == "house_offbeat":
        for beat in range(4):
            s_off = beat * 4 + 2
            add(RIDE if (is_lifted and chorus_top == "ride_offbeat") else HAT_OPEN, s_off, 0.26, 88)
            if eff_complexity > 0.38:
                add(HAT_CLOSED, beat * 4, 0.14, 58)
            if eff_complexity > 0.56:
                add(HAT_CLOSED, beat * 4 + 1, 0.12, 48)
                add(HAT_CLOSED, beat * 4 + 3, 0.12, 54)
    elif hat_mode == "trap_rolls":
        for s in range(0, 16, 2):
            if not (bar_idx == 0 and s == 0 and role == "chorus"):
                add(HAT_CLOSED, s, 0.15, 82 if s % 4 == 0 else 66)
            # Signature 32nd / triplet hat rolls at beat ends when complexity > 0.35
            if eff_complexity > 0.35 and s in (6, 14) and (bar_idx % 2 == 1 or eff_complexity > 0.65):
                for sub in (0.66, 1.33):
                    add(HAT_CLOSED, s + sub, 0.10, 62)
        if is_lifted and bar_idx % 2 == 1:
            add(HAT_OPEN, 2, 0.30, 84)
    else:
        use_16th = hat_mode == "16th" or (hat_mode == "16th_light" and eff_complexity > 0.48) or eff_complexity > 0.76
        step_inc = 1 if use_16th else 2
        if role == "intro" and eff_energy < 0.35:
            step_inc = 4
        for s in range(0, 16, step_inc):
            if bar_idx == 0 and s == 0 and role in ("chorus", "outro") and eff_energy >= 0.45:
                continue  # Crash already struck on beat 1
            open_here = (
                (is_lifted and chorus_top == "open_8th" and s % 4 == 2)
                or (chorus_top == "open_bark" and s == 14 and (is_lifted or (bar_idx % 2 == 1 and eff_complexity > 0.42)))
            )
            add(HAT_OPEN if open_here else HAT_CLOSED, s, 0.32 if open_here else 0.16, 84 if open_here else 76)

    # Optional Motown/Soul tambourine reinforcement in Chorus / energetic sections
    if style_spec.get("tamb_quarter") and role in ("chorus", "pre_chorus") and eff_energy > 0.50:
        for s in (4, 12) if eff_complexity < 0.5 else (0, 4, 8, 12):
            add(TAMB, s, 0.20, 70)

    # Outro graceful wind-down in final bar
    if role == "outro" and bar_idx == total_bars - 1:
        notes = [n for n in notes if (n["start_time"] - o) <= 2.05]
        notes.append({"pitch": KICK, "start_time": o + 2.0, "duration": 0.5, "velocity": 106 * vel_scale})
        notes.append({"pitch": CRASH, "start_time": o + 2.0, "duration": 1.5, "velocity": 98 * vel_scale})

    return notes


def _generate_seed_bar(
    bar_idx: int,
    total_bars: int,
    role: str,
    seed_dna: dict[str, Any],
    variation: float,
    eff_complexity: float,
    eff_energy: float,
    rng: random.Random,
) -> list[dict[str, Any]]:
    """Generate 1 bar derived directly from the user's recorded `seed_dna` so every song section
    stays locked to the recorded groove while evolving musically across Intro/Verse/Chorus/Bridge/Outro."""
    notes: list[dict[str, Any]] = []
    o = bar_idx * 4.0
    loop_bars = max(1, int(seed_dna.get("loop_bars", 1)))
    src_bar = bar_idx % loop_bars
    base_step = src_bar * 16

    k_grid = seed_dna.get("kick_grid") or ([100] + [0] * 15)
    s_grid = seed_dna.get("snare_grid") or ([0, 0, 0, 0, 100, 0, 0, 0, 0, 0, 0, 0, 100, 0, 0, 0])
    h_grid = seed_dna.get("hat_grid") or [0] * 16
    oh_set = set(int(x) for x in (seed_dna.get("open_hat_steps") or []))

    vel_scale = 0.72 + 0.36 * eff_energy

    def add(pitch: int, step_in_bar: int, dur: float, vel: float) -> None:
        notes.append({
            "pitch": pitch,
            "start_time": o + step_in_bar * 0.25,
            "duration": dur,
            "velocity": _clamp(vel * vel_scale, 20.0, 127.0),
        })

    # Crash on Chorus / Outro downbeat
    has_crash = False
    if bar_idx == 0 and role in ("chorus", "outro") and eff_energy >= 0.45:
        add(CRASH, 0, 1.2, 110)
        has_crash = True
    elif bar_idx > 0 and bar_idx % 8 == 0 and role == "chorus" and eff_energy >= 0.68:
        add(CRASH, 0, 1.2, 104)
        has_crash = True

    # 1. Kick: preserve core anchor kicks (>= 68) in Verse/Chorus/Pre-Chorus; thin in Intro/Bridge
    for s in range(16):
        kv = int(k_grid[(base_step + s) % len(k_grid)])
        if kv <= 0:
            # Variation can add tasteful pickup kicks in Chorus or bar 2/4
            if variation > 0.35 and role in ("chorus", "verse") and bar_idx % 2 == 1 and s in (6, 10, 14):
                if int(s_grid[(base_step + s) % len(s_grid)]) < 65 and rng.random() < variation * 0.28 * eff_complexity:
                    add(KICK, s, 0.26, 86)
            continue

        is_anchor = (s == 0) or (kv >= 72)
        if role == "intro":
            if s == 0 or (bar_idx == total_bars - 1 and is_anchor):
                add(KICK, s, 0.28, kv * 0.88)
        elif role == "bridge":
            if s == 0 or (s in (8, 10) and is_anchor and eff_energy > 0.35):
                add(KICK, s, 0.28, kv * 0.86)
        else:
            if is_anchor or rng.random() > (variation * 0.35):
                boost = 1.08 if role == "chorus" else 1.0
                add(KICK, s, 0.28, kv * boost)

    # 2. Snare / Rimshot / Ghost Notes
    use_rim = role in ("intro", "bridge") and eff_energy < 0.52
    for s in range(16):
        sv = int(s_grid[(base_step + s) % len(s_grid)])
        if sv >= 65:
            # Anchor backbeat hit
            if role == "intro" and bar_idx < total_bars - 1 and eff_energy < 0.32:
                continue
            add(RIM if use_rim else SNARE, s, 0.24, sv * (0.82 if use_rim else (1.08 if role == "chorus" else 1.0)))
            if role == "chorus" and eff_energy > 0.68 and s in (4, 12):
                add(CLAP, s, 0.20, sv * 0.84)
        elif sv > 0:
            # Recorded ghost note
            if not use_rim and (rng.random() > variation * 0.30):
                add(SNARE, s, 0.14, sv)
        elif variation > 0.20 and eff_complexity > 0.42 and not use_rim and role in ("verse", "chorus"):
            if s in (7, 9, 15) and int(k_grid[(base_step + s) % len(k_grid)]) == 0:
                if rng.random() < variation * 0.26 * eff_complexity:
                    add(SNARE, s, 0.14, rng.uniform(32, 48))

    # 3. Hats / Ride / Pre-Chorus Tom Pulse
    has_seed_hats = sum(h_grid) > 0
    for s in range(16):
        if has_crash and s == 0:
            continue
        hv = int(h_grid[(base_step + s) % len(h_grid)])
        is_seed_oh = ((base_step + s) % len(h_grid)) in oh_set

        if role == "pre_chorus":
            # Tension lift: steady 8th pulse with rising intensity over the user's kick/snare DNA
            if s % 2 == 0:
                prog = (bar_idx * 16 + s) / float(max(1, total_bars * 16))
                p = TOM_LOW if (s % 4 == 2 and eff_energy > 0.55) else (HAT_OPEN if s == 14 else HAT_CLOSED)
                add(p, s, 0.22, 68 + 34 * prog)
            continue

        if has_seed_hats and hv > 0:
            if role in ("intro", "bridge") and s % 2 == 1 and eff_complexity < 0.60:
                continue  # Breathe in Intro/Bridge by thinning 16th subdivisions to 8ths
            if role == "chorus" and eff_energy >= 0.58:
                # Elevate seed's closed hats to Ride or Open-Hat barks!
                if is_seed_oh or (s == 14 and bar_idx % 2 == 1):
                    add(HAT_OPEN, s, 0.32, max(80, hv))
                else:
                    add(RIDE, s, 0.28, max(72, hv))
            else:
                add(HAT_OPEN if is_seed_oh else HAT_CLOSED, s, 0.30 if is_seed_oh else 0.16, hv)
        elif not has_seed_hats and s % 2 == 0:
            # Seed had only kick/snare: supply tasteful top-end pulse matching section role
            p = RIDE if (role == "chorus" and eff_energy >= 0.58) else HAT_CLOSED
            if not (role == "intro" and s % 4 != 0):
                add(p, s, 0.22, 74 if s % 4 == 0 else 58)

    if role == "outro" and bar_idx == total_bars - 1:
        notes = [n for n in notes if (n["start_time"] - o) <= 2.05]
        notes.append({"pitch": KICK, "start_time": o + 2.0, "duration": 0.5, "velocity": 106 * vel_scale})
        notes.append({"pitch": CRASH, "start_time": o + 2.0, "duration": 1.5, "velocity": 98 * vel_scale})

    return notes


# ---------------------------------------------------------------------------
# Full Multi-Section Song & Single-Section Generator
# ---------------------------------------------------------------------------
def _resolve_sections(arrangement: str | None, custom_sections: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if custom_sections and isinstance(custom_sections, list):
        cleaned = []
        for idx, sec in enumerate(custom_sections):
            if not isinstance(sec, dict):
                continue
            role = str(sec.get("role") or "verse").lower().strip()
            if role not in SECTION_MODIFIERS:
                role = "verse"
            bars = max(1, min(64, int(sec.get("bars", 8))))
            cleaned.append({
                "name": str(sec.get("name") or f"Section {idx + 1}").strip()[:48],
                "role": role,
                "bars": bars,
                "energy_offset": float(sec.get("energy_offset", 0.0)),
                "complexity_offset": float(sec.get("complexity_offset", 0.0)),
            })
        if cleaned:
            return cleaned
    arr_key = str(arrangement or "full_song").strip()
    preset = ARRANGEMENT_PRESETS.get(arr_key, ARRANGEMENT_PRESETS["full_song"])
    return [dict(s) for s in preset["sections"]]


def generate_song(
    style: str = "indie_pocket",
    bpm: float | None = None,
    arrangement: str = "full_song",
    sections: list[dict[str, Any]] | None = None,
    complexity: float | None = None,
    energy: float | None = None,
    swing: float | None = None,
    pocket_ms: float | None = None,
    humanize: float | None = None,
    fill_amount: float | None = None,
    seed: int = 42,
    seed_dna: dict[str, Any] | None = None,
    variation: float = 0.45,
) -> dict[str, Any]:
    """Generate a complete humanized, multi-section drum track with turnarounds and locators.

    Returns `{ok, style, style_label, bpm, total_bars, total_beats, sections, clips, locators, seed_dna_summary}`.
    Each clip has `{index, name, role, start_bar, bars, start_beat, length_beats, color, live_color, notes}`,
    where `notes` are clip-relative `[{pitch, start_time, duration, velocity}]` ready for both HypnoMix Studio
    and Live 11/12's `clip.call("add_new_notes", {"notes": ...})`.
    """
    style_key = str(style or "indie_pocket").strip()
    if style_key not in STYLES:
        style_key = "indie_pocket"
    spec = STYLES[style_key]

    has_seed = isinstance(seed_dna, dict) and bool(seed_dna.get("kick_grid") or seed_dna.get("snare_grid"))

    eff_bpm = _clamp(
        bpm if bpm is not None else (seed_dna.get("detected_bpm") if has_seed else spec["bpm"]),
        50.0,
        200.0,
    )
    base_complexity = _clamp(complexity if complexity is not None else spec["complexity"], 0.0, 1.0)
    base_energy = _clamp(energy if energy is not None else spec["energy"], 0.0, 1.0)
    eff_swing = _clamp(
        swing if swing is not None else (seed_dna.get("swing", spec["swing"]) if has_seed else spec["swing"]),
        0.0,
        0.65,
    )
    eff_pocket = _clamp(
        pocket_ms if pocket_ms is not None else (seed_dna.get("pocket_ms", spec["pocket_ms"]) if has_seed else spec["pocket_ms"]),
        -10.0,
        25.0,
    )
    eff_humanize = _clamp(humanize if humanize is not None else spec["humanize"], 0.0, 1.0)
    eff_fills = _clamp(fill_amount if fill_amount is not None else spec["fill_amount"], 0.0, 1.0)
    eff_variation = _clamp(variation, 0.0, 1.0)
    seed_int = int(seed if seed is not None else 42)

    sec_specs = _resolve_sections(arrangement, sections)
    seed_offsets = seed_dna.get("timing_offsets") if has_seed else None

    clips_out: list[dict[str, Any]] = []
    sections_out: list[dict[str, Any]] = []
    locators_out: list[dict[str, Any]] = []

    cursor_beat = 0.0
    cursor_bar = 1

    for sec_idx, sec in enumerate(sec_specs):
        role = sec["role"]
        bars = int(sec["bars"])
        clip_beats = bars * 4.0
        next_role = sec_specs[sec_idx + 1]["role"] if (sec_idx + 1 < len(sec_specs)) else None

        mod = SECTION_MODIFIERS.get(role, SECTION_MODIFIERS["verse"])
        sec_energy = _clamp(base_energy + mod["energy"] + float(sec.get("energy_offset", 0.0)), 0.08, 1.0)
        sec_complexity = _clamp(base_complexity + mod["complexity"] + float(sec.get("complexity_offset", 0.0)), 0.05, 1.0)

        rng = random.Random((seed_int * 104729) + (sec_idx * 7919) + 17)
        raw_clip_notes: list[dict[str, Any]] = []

        for b in range(bars):
            if has_seed:
                bar_notes = _generate_seed_bar(
                    b, bars, role, seed_dna, eff_variation, sec_complexity, sec_energy, rng
                )
            else:
                bar_notes = _generate_style_bar(
                    b, bars, role, spec, sec_complexity, sec_energy, rng
                )

            is_last_bar = (b == bars - 1) and (role != "outro")
            is_mid_phrase = (not is_last_bar) and (bars >= 8) and ((b + 1) % 4 == 0)

            flavor = spec["fill_flavor"]
            if role == "pre_chorus" and next_role == "chorus":
                flavor = "snare_build"

            if is_last_bar and eff_fills > 0.04:
                # Section-end turnaround fill!
                fill_beats = 4.0 if (eff_fills >= 0.48 or next_role == "chorus") else (2.0 if eff_fills >= 0.22 else 1.0)
                cutoff, fill_notes = _generate_turnaround_fill(
                    b * 4.0, fill_beats, flavor, sec_energy, sec_complexity, next_role, rng
                )
                bar_notes = [n for n in bar_notes if n["start_time"] < cutoff - 0.01]
                bar_notes.extend(fill_notes)
            elif is_mid_phrase and eff_fills > 0.30:
                # 4-bar midpoint 2-beat mini-turnaround!
                mid_beats = 2.0 if eff_fills >= 0.55 else 1.0
                cutoff, fill_notes = _generate_turnaround_fill(
                    b * 4.0, mid_beats, flavor, sec_energy * 0.92, sec_complexity, role, rng
                )
                bar_notes = [n for n in bar_notes if n["start_time"] < cutoff - 0.01]
                bar_notes.extend(fill_notes)

            raw_clip_notes.extend(bar_notes)

        humanized_notes = _apply_groove_and_humanize(
            raw_clip_notes,
            clip_beats=clip_beats,
            bpm=eff_bpm,
            swing=eff_swing,
            pocket_ms=eff_pocket,
            humanize=eff_humanize,
            rng=rng,
            seed_offsets=seed_offsets,
        )

        col = SECTION_COLORS.get(role, SECTION_COLORS["verse"])
        clip_dict = {
            "index": sec_idx,
            "name": sec["name"],
            "role": role,
            "start_bar": cursor_bar,
            "bars": bars,
            "start_beat": round(cursor_beat, 4),
            "length_beats": round(clip_beats, 4),
            "energy": round(sec_energy, 3),
            "complexity": round(sec_complexity, 3),
            "color": col["hex"],
            "live_color": col["live_color"],
            "note_count": len(humanized_notes),
            "notes": humanized_notes,
        }
        clips_out.append(clip_dict)
        sections_out.append({
            "index": sec_idx,
            "name": sec["name"],
            "role": role,
            "start_bar": cursor_bar,
            "bars": bars,
            "start_beat": round(cursor_beat, 4),
            "length_beats": round(clip_beats, 4),
            "energy": round(sec_energy, 3),
            "complexity": round(sec_complexity, 3),
            "color": col["hex"],
            "note_count": len(humanized_notes),
        })
        locators_out.append({
            "id": f"gd_loc_{sec_idx + 1}",
            "name": sec["name"],
            "role": role,
            "bar": cursor_bar,
            "beat": round(cursor_beat, 4),
        })

        cursor_beat += clip_beats
        cursor_bar += bars

    total_bars = cursor_bar - 1
    return {
        "ok": True,
        "style": style_key,
        "style_label": spec["label"] if not has_seed else f"{spec['label']} · Seeded ({seed_dna.get('name', 'Loop')})",
        "kit_character": spec["kit_character"],
        "bpm": round(eff_bpm, 2),
        "complexity": round(base_complexity, 3),
        "energy": round(base_energy, 3),
        "swing": round(eff_swing, 4),
        "pocket_ms": round(eff_pocket, 2),
        "humanize": round(eff_humanize, 3),
        "fill_amount": round(eff_fills, 3),
        "variation": round(eff_variation, 3),
        "seed": seed_int,
        "seeded": has_seed,
        "seed_dna_summary": seed_dna.get("summary", "") if has_seed else "",
        "total_bars": total_bars,
        "total_beats": round(cursor_beat, 4),
        "sections": sections_out,
        "clips": clips_out,
        "locators": locators_out,
    }


def write_clip_smf(path: str | Path, clip: dict[str, Any]) -> Path:
    """Write one generated section clip dictionary to a Standard MIDI File (.mid)."""
    from hypnomix.project import als2ardour as A
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        (float(n["start_time"]), float(n["duration"]), int(n["pitch"]), int(n["velocity"]))
        for n in clip.get("notes", [])
    ]
    A.write_smf(dest, rows, float(clip.get("length_beats", 16.0)))
    return dest


def write_song_smf(path: str | Path, song: dict[str, Any]) -> Path:
    """Write the entire multi-section drum arrangement as a single timeline Standard MIDI File (.mid)."""
    from hypnomix.project import als2ardour as A
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for clip in song.get("clips", []):
        c_start = float(clip.get("start_beat", 0.0))
        for n in clip.get("notes", []):
            rows.append((
                c_start + float(n["start_time"]),
                float(n["duration"]),
                int(n["pitch"]),
                int(n["velocity"]),
            ))
    A.write_smf(dest, rows, float(song.get("total_beats", 16.0)))
    return dest


# ---------------------------------------------------------------------------
# Built-In Multi-Velocity Kit Presets & Audio Seed One-Shot Kit Extractor
# ---------------------------------------------------------------------------
KIT_SR = 44100

BUILTIN_KIT_PRESETS: dict[str, dict[str, Any]] = {
    "studio_acoustic": {
        "id": "studio_acoustic",
        "label": "Studio Acoustic",
        "subtitle": "Balanced maple shell kit, articulate snare wires, shimmering bronze cymbals",
        "kick_f0": 154.0, "kick_f1": 49.0, "kick_decay": 0.27, "drive": 1.26,
        "snare_f": 186.0, "snare_decay": 0.17, "hat_hp": 6800.0, "lp": 16800.0,
    },
    "tight_indie_dry": {
        "id": "tight_indie_dry",
        "label": "Tight Indie Dry",
        "subtitle": "Damped dry studio heads, crisp pocket snare, focused dry hats",
        "kick_f0": 168.0, "kick_f1": 54.0, "kick_decay": 0.19, "drive": 1.42,
        "snare_f": 208.0, "snare_decay": 0.12, "hat_hp": 7400.0, "lp": 14200.0,
    },
    "dusty_boombap": {
        "id": "dusty_boombap",
        "label": "Dusty Boom-Bap",
        "subtitle": "Warm tape-saturated punch, thick low kick, crunchy rolled-off tops",
        "kick_f0": 132.0, "kick_f1": 45.0, "kick_decay": 0.31, "drive": 1.82,
        "snare_f": 172.0, "snare_decay": 0.18, "hat_hp": 5100.0, "lp": 8400.0,
    },
    "warm_club": {
        "id": "warm_club",
        "label": "Warm Club",
        "subtitle": "Deep sub kick, snappy layered backbeat, crisp modern club hats",
        "kick_f0": 188.0, "kick_f1": 43.0, "kick_decay": 0.34, "drive": 1.55,
        "snare_f": 212.0, "snare_decay": 0.14, "hat_hp": 8400.0, "lp": 18500.0,
    },
    "vintage_70s": {
        "id": "vintage_70s",
        "label": "Vintage 70s",
        "subtitle": "Warm open resonant shells, fat funk snare, dark vintage cymbals",
        "kick_f0": 144.0, "kick_f1": 51.0, "kick_decay": 0.25, "drive": 1.52,
        "snare_f": 178.0, "snare_decay": 0.19, "hat_hp": 5900.0, "lp": 12400.0,
    },
}

KIT_PRESET_ORDER = tuple(BUILTIN_KIT_PRESETS.keys())

KIT_CHARACTER_TO_PRESET: dict[str, str] = {
    "warm_studio": "studio_acoustic",
    "tight_funk": "tight_indie_dry",
    "dusty_warm": "dusty_boombap",
    "punchy_tape": "vintage_70s",
    "club_clean": "warm_club",
}


def resolve_kit_preset_id(kit_id_or_char: str | None) -> str:
    s = str(kit_id_or_char or "").strip()
    if s in BUILTIN_KIT_PRESETS:
        return s
    if s in KIT_CHARACTER_TO_PRESET:
        return KIT_CHARACTER_TO_PRESET[s]
    return "studio_acoustic"


def _kit_biquad(sig: np.ndarray, kind: str, cutoff_hz: float, sr: int = KIT_SR) -> np.ndarray:
    nyq = 0.5 * sr
    fc = max(25.0, min(cutoff_hz, nyq * 0.94))
    if kind == "lowpass" and fc >= nyq * 0.92:
        return sig
    try:
        from scipy.signal import butter, sosfilt
        sos = butter(2, fc / nyq, btype=kind, output="sos")
        return sosfilt(sos, sig).astype(np.float32)
    except Exception:
        freqs = np.fft.rfftfreq(len(sig), 1.0 / sr)
        if kind == "highpass":
            resp = (freqs / np.maximum(1.0, fc)) ** 2 / (1.0 + (freqs / np.maximum(1.0, fc)) ** 2)
        else:
            resp = 1.0 / np.sqrt(1.0 + (freqs / fc) ** 4)
        return np.fft.irfft(np.fft.rfft(sig) * resp, n=len(sig)).astype(np.float32)


def _kit_stereo_pan(mono: np.ndarray, pan: float, width_ms: float = 0.0, sr: int = KIT_SR) -> np.ndarray:
    sig = np.asarray(mono, dtype=np.float64).copy()
    n = len(sig)
    if n == 0:
        return np.zeros((0, 2), dtype=np.float32)
    # Short 0.5 ms half-cosine start micro-fade before stereo delay: eliminates
    # sample-0 start clicks on both L and delayed R while preserving drum attack.
    fi = min(n // 4, max(4, int(round(0.0005 * sr))))
    if fi > 1:
        sig[:fi] *= 0.5 - 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fi, dtype=np.float64))
    ang = (max(-1.0, min(1.0, pan)) + 1.0) * (math.pi * 0.25)
    lg, rg = math.cos(ang), math.sin(ang)
    left = sig * lg
    right = sig * rg
    if width_ms > 0.05:
        shift = max(1, int(round(width_ms * 0.001 * sr)))
        if shift < n:
            right = np.concatenate([np.zeros(shift, dtype=np.float64), right[:-shift]])
    out = np.stack([left, right], axis=1)
    fade = min(n, int(0.008 * sr))
    if fade > 2:
        out[-fade:] *= (0.5 + 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fade, dtype=np.float64)))[:, None]
    # True-peak-safe ceiling (<= -1.05 dBTP at 4x oversampling) instead of bare clipping.
    ceil_dbtp = -1.05
    ceil_lin = 10.0 ** (ceil_dbtp / 20.0)
    try:
        from hypnomix.core import dsp as _dsp
        tp = _dsp.true_peak(out, int(sr))
        if tp > ceil_dbtp:
            out *= 10.0 ** ((ceil_dbtp - tp) / 20.0)
    except Exception:
        pk = float(np.max(np.abs(out)))
        if pk > ceil_lin:
            out *= ceil_lin / pk
    return np.clip(out, -ceil_lin, ceil_lin).astype(np.float32)


def _synth_kit_voice(voice: str, vel_norm: float, kc: dict[str, Any], seed: int) -> tuple[np.ndarray, float, float]:
    """Synthesize a high-craft studio drum hit `(mono_f32, pan, width_ms)` at `KIT_SR`."""
    rng = np.random.default_rng(seed)
    v = max(0.20, min(1.0, float(vel_norm)))
    drive = float(kc["drive"]) * (0.75 + 0.45 * v)

    if voice == "kick":
        dur = float(kc["kick_decay"]) * 2.8
        t = np.arange(int(dur * KIT_SR), dtype=np.float32) / KIT_SR
        f0 = float(kc["kick_f0"]) * (0.82 + 0.28 * v)
        f1 = float(kc["kick_f1"])
        freq = f1 + (f0 - f1) * np.exp(-t / 0.024)
        ph = 2.0 * math.pi * np.cumsum(freq) / KIT_SR
        body = np.sin(ph) * np.exp(-t / float(kc["kick_decay"]))
        click = _kit_biquad(rng.standard_normal(len(t)).astype(np.float32), "lowpass", 1800.0 + 2600.0 * v)
        click *= np.exp(-t / 0.0035) * (0.12 + 0.28 * v)
        sig = np.tanh((body + click) * drive) / math.tanh(drive) * (0.48 + 0.46 * v)
        return sig.astype(np.float32), 0.0, 0.0

    if voice in ("sidestick", "rim"):
        t = np.arange(int(0.16 * KIT_SR), dtype=np.float32) / KIT_SR
        wood = (
            np.sin(2.0 * math.pi * 430.0 * t) * 0.55
            + np.sin(2.0 * math.pi * 890.0 * t) * 0.45
            + np.sin(2.0 * math.pi * 1720.0 * t) * 0.30 * v
        ) * np.exp(-t / 0.026)
        click = rng.standard_normal(len(t)).astype(np.float32) * np.exp(-t / 0.0025) * 0.35 * v
        sig = np.tanh((wood + click) * 1.4) * (0.36 + 0.46 * v)
        return _kit_biquad(sig, "lowpass", float(kc["lp"])), -0.10, 0.35

    if voice == "snare":
        dec = float(kc["snare_decay"]) * (0.85 + 0.25 * v)
        t = np.arange(int(dec * 4.2 * KIT_SR), dtype=np.float32) / KIT_SR
        f = float(kc["snare_f"])
        shell = (
            np.sin(2.0 * math.pi * (f + 45.0 * np.exp(-t / 0.012)) * t) * 0.65
            + np.sin(2.0 * math.pi * (f * 1.62) * t) * 0.35
        ) * np.exp(-t / (dec * 0.48))
        wires = _kit_biquad(rng.standard_normal(len(t)).astype(np.float32), "highpass", 1350.0)
        wires = _kit_biquad(wires, "lowpass", min(float(kc["lp"]), 5500.0 + 7500.0 * v))
        wires *= np.exp(-t / dec) * (0.38 + 0.62 * v)
        sig = np.tanh((shell * 0.62 + wires) * drive) / math.tanh(drive) * (0.32 + 0.58 * v)
        return sig.astype(np.float32), -0.05, 0.45

    if voice == "clap":
        t = np.arange(int(0.32 * KIT_SR), dtype=np.float32) / KIT_SR
        nz = _kit_biquad(rng.standard_normal(len(t)).astype(np.float32), "highpass", 950.0)
        nz = _kit_biquad(nz, "lowpass", 5200.0)
        env = (
            np.exp(-np.maximum(0.0, t) / 0.007)
            + 0.85 * np.exp(-np.maximum(0.0, t - 0.011) / 0.008) * (t >= 0.011)
            + 0.92 * np.exp(-np.maximum(0.0, t - 0.023) / 0.085) * (t >= 0.023)
        )
        sig = np.tanh(nz * env * 1.4) * (0.36 + 0.48 * v)
        return sig.astype(np.float32), 0.08, 0.80

    if voice in ("closed_hat", "pedal_hat", "open_hat"):
        dur = 0.48 if voice == "open_hat" else (0.085 if voice == "pedal_hat" else 0.095)
        dec = 0.145 if voice == "open_hat" else (0.018 if voice == "pedal_hat" else 0.022 + 0.008 * v)
        t = np.arange(int(dur * KIT_SR), dtype=np.float32) / KIT_SR
        partials = sum(
            np.sign(np.sin(2.0 * math.pi * pf * t))
            for pf in (317.0, 463.0, 619.0, 811.0, 1103.0, 1489.0)
        ) / 6.0
        raw = partials * 0.42 + rng.standard_normal(len(t)).astype(np.float32) * 0.68
        hp = _kit_biquad(raw, "highpass", float(kc["hat_hp"]))
        hp = _kit_biquad(hp, "lowpass", min(float(kc["lp"]), 9000.0 + 7000.0 * v))
        sig = hp * np.exp(-t / dec) * (0.28 + 0.46 * v)
        return sig.astype(np.float32), 0.18, 0.25

    if voice in ("low_tom", "mid_tom", "high_tom"):
        f_map = {
            "low_tom": (142.0, 84.0, 0.26, -0.28),
            "mid_tom": (195.0, 118.0, 0.22, 0.08),
            "high_tom": (255.0, 158.0, 0.19, 0.24),
        }
        f0, f1, dec, pan = f_map[voice]
        t = np.arange(int(dec * 3.2 * KIT_SR), dtype=np.float32) / KIT_SR
        freq = f1 + (f0 - f1) * np.exp(-t / 0.028)
        ph = 2.0 * math.pi * np.cumsum(freq) / KIT_SR
        body = (np.sin(ph) + 0.24 * np.sin(ph * 1.52) * v) * np.exp(-t / dec)
        stick = _kit_biquad(rng.standard_normal(len(t)).astype(np.float32), "lowpass", 2800.0) * np.exp(-t / 0.004) * 0.22 * v
        sig = np.tanh((body + stick) * 1.35) * (0.38 + 0.50 * v)
        return sig.astype(np.float32), pan, 0.30

    if voice in ("crash", "ride"):
        is_crash = voice == "crash"
        dur = 1.65 if is_crash else 1.25
        dec = 0.52 if is_crash else 0.38
        t = np.arange(int(dur * KIT_SR), dtype=np.float32) / KIT_SR
        freqs = (347.0, 521.0, 739.0, 1031.0, 1453.0, 2089.0) if is_crash else (487.0, 733.0, 1097.0, 1613.0, 2411.0, 3187.0)
        metal = sum(
            np.sin(2.0 * math.pi * pf * t) * np.exp(-t / (dec * (0.7 + 0.1 * idx)))
            for idx, pf in enumerate(freqs)
        ) / 4.5
        wash = _kit_biquad(rng.standard_normal(len(t)).astype(np.float32), "highpass", 3400.0 if is_crash else 4800.0)
        atk = 1.0 - np.exp(-t / (0.003 if is_crash else 0.0015))
        sig = (metal * (0.45 if is_crash else 0.65) + wash * (0.58 if is_crash else 0.34)) * np.exp(-t / dec) * atk
        sig = _kit_biquad(sig, "lowpass", float(kc["lp"])) * (0.30 + 0.42 * v)
        return sig.astype(np.float32), (-0.22 if is_crash else 0.26), 0.65

    t = np.arange(int(0.24 * KIT_SR), dtype=np.float32) / KIT_SR
    jingles = sum(np.sin(2.0 * math.pi * pf * t) for pf in (5400.0, 7100.0, 8950.0, 11200.0)) * 0.15
    nz = _kit_biquad(rng.standard_normal(len(t)).astype(np.float32), "highpass", 5200.0) * 0.55
    burst = np.exp(-t / 0.012) + 0.65 * np.exp(-np.maximum(0.0, t - 0.022) / 0.045) * (t >= 0.022)
    sig = (jingles + nz) * burst * (0.28 + 0.42 * v)
    return sig.astype(np.float32), -0.18, 0.40


_GM_KIT_VOICES: list[tuple[str, tuple[int, ...], list[tuple[str, int, int, float]], int]] = [
    ("kick",       (35, 36),     [("soft", 1, 68, 0.52), ("med", 69, 102, 0.78), ("hard", 103, 127, 1.00)], 0),
    ("sidestick",  (37,),        [("soft", 1, 80, 0.58), ("hard", 81, 127, 0.96)], 0),
    ("snare",      (38, 40),     [("ghost", 1, 62, 0.36), ("med", 63, 98, 0.74), ("hard", 99, 127, 1.00)], 0),
    ("clap",       (39,),        [("med", 1, 92, 0.72), ("hard", 93, 127, 1.00)], 0),
    ("closed_hat", (42,),        [("soft", 1, 64, 0.45), ("med", 65, 98, 0.74), ("hard", 99, 127, 0.98)], 1),
    ("pedal_hat",  (44,),        [("med", 1, 127, 0.72)], 1),
    ("open_hat",   (46,),        [("soft", 1, 82, 0.65), ("hard", 83, 127, 0.98)], 1),
    ("low_tom",    (41, 43),     [("med", 1, 90, 0.72), ("hard", 91, 127, 1.00)], 0),
    ("mid_tom",    (45, 47),     [("med", 1, 90, 0.72), ("hard", 91, 127, 1.00)], 0),
    ("high_tom",   (48, 50),     [("med", 1, 90, 0.72), ("hard", 91, 127, 1.00)], 0),
    ("crash",      (49, 57),     [("med", 1, 92, 0.76), ("hard", 93, 127, 1.00)], 0),
    ("ride",       (51, 53, 59), [("soft", 1, 84, 0.64), ("hard", 85, 127, 0.96)], 0),
    ("tamb",       (54, 56),     [("med", 1, 127, 0.85)], 0),
]


def _pack_sf2(name: str, voices: list[tuple[str, np.ndarray, tuple[int, ...], float]], sr: int = KIT_SR) -> bytes:
    """Build a compact SoundFont 2.01 (.sf2) fallback playable by a-fluidsynth."""
    import struct as _struct
    pad = lambda b: b + b"\0" * (len(b) & 1)
    ck = lambda tag, data: tag + _struct.pack("<I", len(data)) + pad(data)
    lst = lambda kind, *chunks: ck(b"LIST", kind + b"".join(chunks))
    zs = lambda text, n: text.encode("ascii", "replace")[: n - 1].ljust(n, b"\0")
    smpl, shdr, ibag, igen = b"", b"", b"", b""
    gens = 0
    for label, y_mono, keys, pan in voices:
        pcm = (np.clip(y_mono, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        start = len(smpl) // 2
        smpl += pcm + b"\0" * 92
        end = start + len(pcm) // 2
        shdr += zs(label, 20) + _struct.pack("<IIIIIBbHH", start, end, start, end, int(sr), 60, 0, 0, 1)
        for key in keys:
            ibag += _struct.pack("<HH", gens, 0)
            exclusive = 1 if label in ("closed_hat", "pedal_hat", "open_hat") else 0
            zone = [
                (43, key | (key << 8)),
                (17, int(pan * 500) & 0xFFFF),
                (38, 2400),
                (58, key),
                (57, exclusive),
                (54, 0),
                (53, len(shdr) // 46 - 1),
            ]
            igen += b"".join(_struct.pack("<HH", g, v) for g, v in zone)
            gens += len(zone)
    shdr += zs("EOS", 20) + b"\0" * 26
    ibag += _struct.pack("<HH", gens, 0)
    igen += _struct.pack("<HH", 0, 0)
    mod = b"\0" * 10
    pdta = lst(
        b"pdta",
        ck(
            b"phdr",
            zs(name, 20) + _struct.pack("<HHHIII", 0, 0, 0, 0, 0, 0)
            + zs(name, 20) + _struct.pack("<HHHIII", 0, 128, 1, 0, 0, 0)
            + zs("EOP", 20) + _struct.pack("<HHHIII", 0, 0, 2, 0, 0, 0),
        ),
        ck(b"pbag", _struct.pack("<HHHHHH", 0, 0, 1, 0, 2, 0)),
        ck(b"pmod", mod),
        ck(b"pgen", _struct.pack("<HHHHHH", 41, 0, 41, 0, 0, 0)),
        ck(b"inst", zs(name, 20) + _struct.pack("<H", 0) + zs("EOI", 20) + _struct.pack("<H", len(ibag) // 4 - 1)),
        ck(b"ibag", ibag),
        ck(b"imod", mod),
        ck(b"igen", igen),
        ck(b"shdr", shdr),
    )
    info = lst(
        b"INFO",
        ck(b"ifil", _struct.pack("<HH", 2, 1)),
        ck(b"isng", zs("EMU8000", 8)),
        ck(b"INAM", zs(name, 32)),
        ck(b"ISFT", zs("HypnoMix", 10)),
    )
    body = b"sfbk" + info + lst(b"sdta", ck(b"smpl", smpl)) + pdta
    return b"RIFF" + _struct.pack("<I", len(body)) + body


def build_kit_preset_sfz(kit_id: str, output_dir: str | Path) -> dict[str, Any]:
    """Synthesize multi-velocity stereo 24-bit WAVs + `.sfz` (+ `.sf2` fallback) for a built-in kit preset."""
    import json as _json
    import soundfile as sf

    preset_id = resolve_kit_preset_id(kit_id)
    kc = BUILTIN_KIT_PRESETS[preset_id]
    out_path = Path(output_dir).expanduser()
    samples_dir = out_path / "samples"
    sfz_path = out_path / f"{preset_id}.sfz"
    sf2_path = out_path / f"{preset_id}.sf2"
    marker = out_path / ".kit_ready.json"

    if sfz_path.is_file() and sf2_path.is_file() and marker.is_file():
        try:
            cached = _json.loads(marker.read_text(encoding="utf-8"))
            if cached.get("kit_id") == preset_id:
                return cached
        except Exception:
            pass

    samples_dir.mkdir(parents=True, exist_ok=True)
    sfz_lines = [
        f"// HypnoMix Groove Drummer Preset Kit: {kc['label']}",
        "<global>",
        "loop_mode=one_shot",
        "ampeg_attack=0.0005",
        "ampeg_release=2.4",
        "amp_veltrack=88",
        "",
    ]
    sf2_voices: list[tuple[str, np.ndarray, tuple[int, ...], float]] = []
    samples_map: dict[str, str] = {}
    gm_samples: dict[str, str] = {}
    wav_count = 0

    for v_idx, (voice_id, keys, layers, choke_grp) in enumerate(_GM_KIT_VOICES):
        sfz_lines.append(
            f"<group> group={choke_grp} off_by={choke_grp} off_mode=fast" if choke_grp > 0 else "<group>"
        )
        rep_mono = None
        rep_pan = 0.0
        for l_idx, (tag, lovel, hivel, v_norm) in enumerate(layers):
            mono, pan, width_ms = _synth_kit_voice(voice_id, v_norm, kc, seed=2000 + v_idx * 41 + l_idx * 13)
            stereo = _kit_stereo_pan(mono, pan=pan, width_ms=width_ms)
            wav_name = f"{voice_id}_{tag}.wav"
            wav_file = samples_dir / wav_name
            sf.write(str(wav_file), stereo, KIT_SR, subtype="PCM_24")
            wav_count += 1
            if rep_mono is None or tag in ("med", "hard"):
                rep_mono, rep_pan = mono, pan
                samples_map[voice_id] = str(wav_file)
                for key in keys:
                    gm_samples[str(key)] = str(wav_file)
            for key in keys:
                sfz_lines.append(
                    f"<region> sample=samples/{wav_name} lokey={key} hikey={key} "
                    f"pitch_keycenter={key} lovel={lovel} hivel={hivel}"
                )
        sfz_lines.append("")
        if rep_mono is not None:
            sf2_voices.append((voice_id[:18], rep_mono, keys, rep_pan))

    sfz_path.write_text("\n".join(sfz_lines) + "\n", encoding="utf-8")
    sf2_path.write_bytes(_pack_sf2(kc["label"], sf2_voices, sr=KIT_SR))

    result = {
        "kit_mode": "new_kit",
        "kit_id": preset_id,
        "label": kc["label"],
        "sfz_path": str(sfz_path),
        "sf2_path": str(sf2_path),
        "output_dir": str(out_path),
        "wav_count": wav_count,
        "samples": samples_map,
        "gm_samples": gm_samples,
    }
    marker.write_text(_json.dumps(result, indent=2), encoding="utf-8")
    return result


def extract_kit_from_audio_seed(
    audio_path: str | Path | np.ndarray,
    output_dir: str | Path,
    sr: int | None = None,
    start_sec: float | None = None,
    end_sec: float | None = None,
    fallback_kit_id: str = "studio_acoustic",
) -> dict[str, Any]:
    """Slice clean transient one-shot WAVs from a recorded audio clip, classify each slice by spectral
    profile into GM drum roles (`kick`, `sidestick`, `snare`, `closed_hat`, `open_hat`, `low_tom`,
    `mid_tom`, `crash`, `ride`), synthesize fallback hits for any missing GM roles, and write a
    ready-to-play `.sfz` (+ `.sf2` fallback)."""
    import soundfile as sf

    out_path = Path(output_dir).expanduser()
    samples_dir = out_path / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)

    if isinstance(audio_path, np.ndarray):
        arr = np.asarray(audio_path, dtype=np.float32)
        rate = int(sr or KIT_SR)
        stereo_src = np.stack([arr, arr], axis=1) if arr.ndim == 1 else arr[:, :2]
        src_name = "Audio_Seed"
    else:
        p = Path(str(audio_path)).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"audio file not found: {p.name}")
        src_name = p.stem
        stereo_src, rate = sf.read(str(p), dtype="float32", always_2d=True)
        if stereo_src.shape[1] == 1:
            stereo_src = np.repeat(stereo_src, 2, axis=1)
        else:
            stereo_src = stereo_src[:, :2]

    if start_sec is not None or end_sec is not None:
        i0 = max(0, int(round(float(start_sec or 0.0) * rate)))
        i1 = min(len(stereo_src), int(round(float(end_sec) * rate))) if end_sec is not None else len(stereo_src)
        if i1 > i0 + int(0.15 * rate):
            stereo_src = stereo_src[i0:i1]

    mono = stereo_src.mean(axis=1).astype(np.float32)
    peak_all = float(np.max(np.abs(mono))) if len(mono) else 0.0
    if peak_all > 1e-6:
        mono = mono / peak_all
        stereo_src = stereo_src / peak_all

    hop = max(32, int(round(rate * 0.003)))
    rms_sub = _bandpass_env(mono, rate, 28.0, 135.0, hop)
    rms_lowmid = _bandpass_env(mono, rate, 135.0, 340.0, hop)
    rms_body = _bandpass_env(mono, rate, 340.0, 2200.0, hop)
    rms_high = _bandpass_env(mono, rate, 4800.0, min(16000.0, rate * 0.47), hop)

    total_rms = np.sqrt(rms_sub ** 2 + rms_lowmid ** 2 + rms_body ** 2 + rms_high ** 2 + 1e-12)
    flux_total = (
        _onset_flux(rms_sub) / (float(np.max(_onset_flux(rms_sub))) + 1e-7)
        + _onset_flux(rms_body) / (float(np.max(_onset_flux(rms_body))) + 1e-7)
        + 0.75 * _onset_flux(rms_high) / (float(np.max(_onset_flux(rms_high))) + 1e-7)
    )
    min_sep = max(4, int(round(0.065 * (rate / float(hop)))))
    onsets = _pick_peaks(flux_total, total_rms, min_sep, rel_thresh=0.16)
    onset_samples = [f * hop for f, _ in onsets]

    # Classify each candidate transient slice into a GM drum role and pick the cleanest slice per role
    best_by_role: dict[str, tuple[float, np.ndarray]] = {}
    freqs_cache: dict[int, np.ndarray] = {}

    for idx, s0 in enumerate(onset_samples):
        start_smp = max(0, s0 - int(0.002 * rate))
        next_smp = onset_samples[idx + 1] - int(0.004 * rate) if (idx + 1 < len(onset_samples)) else len(stereo_src)
        max_len = int(0.45 * rate)
        end_smp = min(len(stereo_src), max(start_smp + int(0.035 * rate), min(next_smp, start_smp + max_len)))
        seg_mono = mono[start_smp:end_smp]
        if len(seg_mono) < int(0.025 * rate):
            continue

        # Measure band energies over the attack + early body (first 65 ms)
        win = seg_mono[: min(len(seg_mono), int(0.065 * rate))]
        n_fft = len(win)
        if n_fft not in freqs_cache:
            freqs_cache[n_fft] = np.fft.rfftfreq(n_fft, 1.0 / rate)
        fr = freqs_cache[n_fft]
        mag2 = np.abs(np.fft.rfft(win * np.hanning(n_fft))) ** 2 + 1e-12
        tot_e = float(np.sum(mag2))
        e_sub = float(np.sum(mag2[(fr >= 26.0) & (fr < 140.0)])) / tot_e
        e_tom = float(np.sum(mag2[(fr >= 90.0) & (fr < 320.0)])) / tot_e
        e_shell = float(np.sum(mag2[(fr >= 155.0) & (fr < 1600.0)])) / tot_e
        e_mid = float(np.sum(mag2[(fr >= 155.0) & (fr < 3000.0)])) / tot_e
        e_hi = float(np.sum(mag2[fr >= 4500.0])) / tot_e

        rms_pk = float(np.sqrt(np.mean(seg_mono[: min(len(seg_mono), int(0.030 * rate))] ** 2))) + 1e-7
        tail_seg = seg_mono[int(0.045 * rate) : min(len(seg_mono), int(0.160 * rate))]
        tail_ratio = (float(np.sqrt(np.mean(tail_seg ** 2))) / rms_pk) if len(tail_seg) > 16 else 0.0

        # Role classification + purity score (prefers isolated hits over simultaneous stacked hits)
        if e_sub >= 0.38 and e_sub > e_shell:
            role = "kick"
            purity = e_sub * (1.0 - 0.5 * e_hi) * rms_pk
        elif e_shell >= 0.15 and e_mid >= 0.20 and e_sub < 0.38 and e_hi >= 0.03:
            role = "sidestick" if (tail_ratio < 0.09 and e_hi < 0.12) else "snare"
            purity = (e_mid + 0.35 * e_hi) * (1.0 - 0.5 * e_sub) * rms_pk
        elif e_hi >= 0.50 and e_sub < 0.20 and e_shell < 0.18:
            if tail_ratio > 0.24 and len(seg_mono) >= int(0.11 * rate):
                role = "crash" if (e_mid > 0.14 and tail_ratio > 0.42) else "open_hat"
            else:
                role = "closed_hat"
            purity = e_hi * (1.0 - e_sub) * rms_pk
        elif e_tom >= 0.38 and e_hi < 0.12:
            centroid = float(np.sum(fr * mag2) / tot_e)
            role = "low_tom" if centroid < 175.0 else "mid_tom"
            purity = e_tom * rms_pk
        else:
            continue

        # Envelope shape: 1.5 ms click-free fade-in + 18 ms smooth fade-out, normalized to -1.2 dBFS
        sl = stereo_src[start_smp:end_smp].copy()
        fi = min(len(sl) // 4, max(4, int(round(0.0015 * rate))))
        fo = min(len(sl) // 3, max(16, int(round(0.018 * rate))))
        sl[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)[:, None]
        sl[-fo:] *= (np.cos(np.linspace(0.0, math.pi * 0.5, fo, dtype=np.float32)) ** 2)[:, None]
        pk = float(np.max(np.abs(sl)))
        if pk > 1e-5:
            sl = sl * (0.86 / pk)

        prev = best_by_role.get(role)
        if prev is None or purity > prev[0]:
            best_by_role[role] = (purity, sl.astype(np.float32))

    # Write sliced WAVs for detected roles + fallback synthesized WAVs for missing GM roles
    fb_preset_id = resolve_kit_preset_id(fallback_kit_id)
    fb_kc = BUILTIN_KIT_PRESETS[fb_preset_id]

    role_specs = [
        ("kick",       (35, 36),     0),
        ("sidestick",  (37,),        0),
        ("snare",      (38, 40),     0),
        ("clap",       (39,),        0),
        ("closed_hat", (42,),        1),
        ("pedal_hat",  (44,),        1),
        ("open_hat",   (46,),        1),
        ("low_tom",    (41, 43),     0),
        ("mid_tom",    (45, 47),     0),
        ("high_tom",   (48, 50),     0),
        ("crash",      (49, 57),     0),
        ("ride",       (51, 53, 59), 0),
        ("tamb",       (54, 56),     0),
    ]

    # Allow pedal_hat to reuse sliced closed_hat (shortened) when closed_hat was sliced
    if "closed_hat" in best_by_role and "pedal_hat" not in best_by_role:
        ch_sl = best_by_role["closed_hat"][1]
        ph_len = min(len(ch_sl), int(0.065 * rate))
        ph_sl = ch_sl[:ph_len].copy()
        fo = min(len(ph_sl) // 2, max(8, int(0.012 * rate)))
        ph_sl[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)[:, None]
        best_by_role["pedal_hat"] = (best_by_role["closed_hat"][0] * 0.9, ph_sl)

    sfz_lines = [
        f"// HypnoMix Groove Drummer Sliced Audio Kit (from {src_name})",
        "<global>",
        "loop_mode=one_shot",
        "ampeg_attack=0.0005",
        "ampeg_release=2.2",
        "amp_veltrack=86",
        "",
    ]
    sliced_roles: list[str] = []
    fallback_roles: list[str] = []
    samples_map: dict[str, str] = {}
    gm_samples: dict[str, str] = {}
    sf2_voices: list[tuple[str, np.ndarray, tuple[int, ...], float]] = []

    for r_idx, (role, keys, choke_grp) in enumerate(role_specs):
        sfz_lines.append(
            f"<group> group={choke_grp} off_by={choke_grp} off_mode=fast" if choke_grp > 0 else "<group>"
        )
        if role in best_by_role:
            st_wav = best_by_role[role][1]
            wav_rate = rate
            prefix = "sliced"
            sliced_roles.append(role)
            pan_est = 0.0
        else:
            mono_fb, pan_est, width_ms = _synth_kit_voice(role, 0.86, fb_kc, seed=3100 + r_idx * 29)
            st_wav = _kit_stereo_pan(mono_fb, pan=pan_est, width_ms=width_ms, sr=KIT_SR)
            wav_rate = KIT_SR
            prefix = "fallback"
            fallback_roles.append(role)

        wav_name = f"{prefix}_{role}.wav"
        wav_path = samples_dir / wav_name
        sf.write(str(wav_path), st_wav, wav_rate, subtype="PCM_24")
        samples_map[role] = str(wav_path)
        for k in keys:
            gm_samples[str(k)] = str(wav_path)
            sfz_lines.append(
                f"<region> sample=samples/{wav_name} lokey={k} hikey={k} "
                f"pitch_keycenter={k} lovel=1 hivel=127"
            )
        sfz_lines.append("")

        # Resample to KIT_SR if needed for SF2 fallback bank
        mono_for_sf2 = st_wav.mean(axis=1).astype(np.float32)
        if wav_rate != KIT_SR and len(mono_for_sf2) > 8:
            x_old = np.linspace(0.0, 1.0, len(mono_for_sf2), dtype=np.float32)
            x_new = np.linspace(0.0, 1.0, max(8, int(round(len(mono_for_sf2) * KIT_SR / float(wav_rate)))), dtype=np.float32)
            mono_for_sf2 = np.interp(x_new, x_old, mono_for_sf2).astype(np.float32)
        sf2_voices.append((role[:18], mono_for_sf2, keys, pan_est))

    sfz_path = out_path / "sliced_kit.sfz"
    sf2_path = out_path / "sliced_kit.sf2"
    sfz_path.write_text("\n".join(sfz_lines) + "\n", encoding="utf-8")
    sf2_path.write_bytes(_pack_sf2(f"Sliced {src_name}"[:20], sf2_voices, sr=KIT_SR))

    return {
        "kit_mode": "sliced_from_audio",
        "label": f"Sliced Kit ({src_name})",
        "source_name": src_name,
        "sfz_path": str(sfz_path),
        "sf2_path": str(sf2_path),
        "output_dir": str(out_path),
        "sliced_roles": sliced_roles,
        "fallback_roles": fallback_roles,
        "wav_count": len(role_specs),
        "samples": samples_map,
        "gm_samples": gm_samples,
    }

