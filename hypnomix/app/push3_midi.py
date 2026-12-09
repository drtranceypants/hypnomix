"""Ableton Push 3 (and Push 2) MIDI/SysEx Bridge, Context-Aware Modes & Looper Engine.

Covers:
  - 8 touch-sensitive endless encoders (CC 71..78, relative 2's complement)
  - Capacitive touch sensors (Notes 0..7, vel 127=touch, 0=release)
  - Upper/Lower LCD buttons (CC 20..27, CC 102..109), Device/Mix/Browse/Clip/
    Page/Octave/Transport/Shift/Mute/Solo/Undo/User buttons
  - 64 MPE pads (Notes 36..99, 8x8 grid bottom-left=36 to top-right=99) with
    Poly Aftertouch, MPE Pitch Bend, Slide CC 74, and RGB LED palette feedback
  - Push 3 / Push 2 SysEx builders (LED color palette entry, reapply palette,
    MIDI mode select, MPE mode config, display brightness)
  - Zero-dependency macOS CoreMIDI ctypes driver (with hot-plug port discovery
    and graceful virtual fallback when no hardware is attached)
  - 7 Context-Aware Modes:
      pedalboard | dj | looper | modular | mpe | mixer | session
  - Multi-Slot Hardware Looper state engine (8 slots: empty/armed/recording/
    overdubbing/playing/muted/stopped, undo stack, bar-length, quantize)
  - Customizable per-mode user pad & encoder mappings
"""

from __future__ import annotations

import ctypes
import json
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

# ── Push 3 / Push 2 MIDI Constants ───────────────────────────────────────────

SYSEX_HEADER = bytes([0xF0, 0x00, 0x21, 0x1D, 0x01, 0x01])
SYSEX_END = bytes([0xF7])

# Encoders (relative 2's complement: 1..63 = +1..+63 CW, 65..127 = -63..-1 CCW)
ENCODER_CCS: Tuple[int, ...] = (71, 72, 73, 74, 75, 76, 77, 78)
ENCODER_MASTER_CC = 79
ENCODER_TEMPO_CC = 14
ENCODER_SWING_CC = 15

# Capacitive touch (Note On vel=127 touched, vel=0 released)
ENCODER_TOUCH_NOTES: Tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 7)
ENCODER_MASTER_TOUCH_NOTE = 8
ENCODER_SWING_TOUCH_NOTE = 9
ENCODER_TEMPO_TOUCH_NOTE = 10
TOUCH_STRIP_TOUCH_NOTE = 12

# Upper & Lower 8 LCD selection buttons
UPPER_DISPLAY_BUTTON_CCS: Tuple[int, ...] = (20, 21, 22, 23, 24, 25, 26, 27)
LOWER_DISPLAY_BUTTON_CCS: Tuple[int, ...] = (102, 103, 104, 105, 106, 107, 108, 109)

# 64-pad 8x8 matrix (row 0 = bottom, row 7 = top; col 0 = left, col 7 = right)
PAD_NOTE_MIN = 36
PAD_NOTE_MAX = 99

# Named Push 3 / Push 2 Control Buttons
BUTTON_CCS: Dict[int, str] = {
    3: "tap_tempo",
    9: "metronome",
    28: "master",
    29: "stop_clip",
    30: "setup",
    31: "layout",
    36: "scene_1",
    37: "scene_2",
    38: "scene_3",
    39: "scene_4",
    40: "scene_5",
    41: "scene_6",
    42: "scene_7",
    43: "scene_8",
    44: "left",
    45: "right",
    46: "up",
    47: "down",
    48: "select",
    49: "shift",
    50: "note",
    51: "session",
    52: "add_device",
    53: "add_track",
    54: "octave_down",
    55: "octave_up",
    56: "repeat",
    57: "accent",
    58: "scale",
    59: "user",
    60: "mute",
    61: "solo",
    62: "page_left",
    63: "page_right",
    85: "play",
    86: "record",
    87: "new",
    88: "duplicate",
    89: "automation",
    90: "fixed_length",
    110: "device",
    111: "browse",
    112: "mix",
    113: "clip",
    116: "quantize",
    117: "double_loop",
    118: "delete",
    119: "undo",
}

# LED Animation Channels (MIDI Note/CC channel for Push LED behavior)
LED_CH_SOLID = 0
LED_CH_PULSE_QUARTER = 9
LED_CH_BLINK_FAST = 14

# Semantic Push LED Palette Indices (0..127; customized via SysEx palette cmd)
LED_COLOR_INDEX: Dict[str, int] = {
    "off": 0,
    "dim_white": 1,
    "white": 122,
    "red": 127,
    "crimson": 127,
    "orange": 126,
    "amber": 126,
    "yellow": 125,
    "lime": 124,
    "green": 123,
    "emerald": 123,
    "teal": 115,
    "cyan": 114,
    "cobalt": 110,
    "blue": 110,
    "indigo": 106,
    "violet": 104,
    "magenta": 102,
    "pink": 101,
    "brass": 120,
    "slate": 118,
}

# RGB triples for our custom palette slots (for SysEx LED palette sync & browser mirror)
LED_PALETTE_RGB: Dict[int, Tuple[int, int, int]] = {
    0: (12, 14, 18),        # off
    1: (48, 54, 64),        # dim white
    101: (236, 98, 168),    # pink
    102: (224, 64, 196),    # magenta
    104: (146, 98, 240),    # violet
    106: (98, 114, 238),    # indigo
    110: (52, 138, 245),    # cobalt / blue
    114: (46, 212, 232),    # cyan
    115: (36, 184, 178),    # teal
    118: (116, 132, 152),   # slate
    120: (218, 172, 68),    # brass
    122: (242, 244, 248),   # white
    123: (54, 216, 118),    # emerald / green
    124: (152, 232, 74),    # lime
    125: (246, 212, 58),    # yellow
    126: (246, 148, 42),    # amber / orange
    127: (238, 58, 68),     # crimson / red
}

# 10 Context-Aware Push 3 Modes
PUSH_MODES: Tuple[str, ...] = (
    "pedalboard",
    "dj",
    "morph",
    "looper",
    "modular",
    "drummer",
    "mpe",
    "review",
    "mixer",
    "session",
)

# Automatic mapping from HypnoMix Studio active view -> Push 3 mode
VIEW_TO_PUSH_MODE: Dict[str, str] = {
    "arrange": "pedalboard",
    "review": "review",
    "record": "looper",
    "dj": "dj",
    "modular": "modular",
    "mixer": "mixer",
    "session": "session",
    "create": "drummer",
}

# Dynamic Touch Strip Ribbon assignments per Push 3 mode
TOUCH_STRIP_MODE_MAP: Dict[str, Dict[str, Any]] = {
    "pedalboard": {"role": "master_filter", "label": "FILTER SWEEP", "bipolar": True,  "spring": False},
    "dj":         {"role": "crossfader",    "label": "CROSSFADER",   "bipolar": True,  "spring": False},
    "morph":      {"role": "fx_morph_z",    "label": "FX INTENSITY", "bipolar": False, "spring": True},
    "looper":     {"role": "tape_speed",    "label": "TAPE SPEED",   "bipolar": True,  "spring": True},
    "modular":    {"role": "mod_wheel",     "label": "CV MOD STRIP", "bipolar": False, "spring": False},
    "drummer":    {"role": "repeat_swing",  "label": "REPEAT / SWG", "bipolar": False, "spring": False},
    "mpe":        {"role": "pitch_bend",    "label": "PITCH GLIDE",  "bipolar": True,  "spring": True},
    "review":     {"role": "review_amount", "label": "FIX AMOUNT",   "bipolar": False, "spring": False},
    "mixer":      {"role": "master_vol",    "label": "MASTER TRIM",  "bipolar": True,  "spring": False},
    "session":    {"role": "scene_xfade",   "label": "SCENE XFADE",  "bipolar": True,  "spring": False},
}

# Groove Drummer 16-pad Drum Rack + 16-pad Smart Chord Pack
DRUM_RACK_PADS: Tuple[Dict[str, Any], ...] = (
    {"id": "kick",   "label": "KICK",    "note": 36, "color": "crimson"},
    {"id": "rim",    "label": "RIM",     "note": 37, "color": "amber"},
    {"id": "snare",  "label": "SNARE",   "note": 38, "color": "amber"},
    {"id": "clap",   "label": "CLAP",    "note": 39, "color": "orange"},
    {"id": "hat_c",  "label": "CH HAT",  "note": 42, "color": "cyan"},
    {"id": "hat_p",  "label": "PD HAT",  "note": 44, "color": "teal"},
    {"id": "hat_o",  "label": "OP HAT",  "note": 46, "color": "cyan"},
    {"id": "crash",  "label": "CRASH",   "note": 49, "color": "yellow"},
    {"id": "tom_l",  "label": "LO TOM",  "note": 41, "color": "emerald"},
    {"id": "tom_m",  "label": "MD TOM",  "note": 45, "color": "emerald"},
    {"id": "tom_h",  "label": "HI TOM",  "note": 48, "color": "lime"},
    {"id": "ride",   "label": "RIDE",    "note": 51, "color": "yellow"},
    {"id": "perc1",  "label": "PERC 1",  "note": 56, "color": "violet"},
    {"id": "perc2",  "label": "PERC 2",  "note": 58, "color": "violet"},
    {"id": "sub808", "label": "808 SUB", "note": 35, "color": "crimson"},
    {"id": "fxhit",  "label": "FX HIT",  "note": 60, "color": "magenta"},
)

CHORD_PACK_PADS: Tuple[Dict[str, Any], ...] = (
    {"id": "ch_0",  "label": "i",      "intervals": (0, 3, 7),         "color": "cobalt"},
    {"id": "ch_1",  "label": "ii°",    "intervals": (2, 5, 8),         "color": "indigo"},
    {"id": "ch_2",  "label": "III",    "intervals": (3, 7, 10),        "color": "cyan"},
    {"id": "ch_3",  "label": "iv",     "intervals": (5, 8, 12),        "color": "cobalt"},
    {"id": "ch_4",  "label": "v",      "intervals": (7, 10, 14),       "color": "indigo"},
    {"id": "ch_5",  "label": "VI",     "intervals": (8, 12, 15),       "color": "violet"},
    {"id": "ch_6",  "label": "VII",    "intervals": (10, 14, 17),      "color": "cyan"},
    {"id": "ch_7",  "label": "i9",     "intervals": (0, 3, 7, 10, 14), "color": "brass"},
    {"id": "ch_8",  "label": "i7",     "intervals": (0, 3, 7, 10),     "color": "blue"},
    {"id": "ch_9",  "label": "iv7",    "intervals": (5, 8, 12, 15),    "color": "blue"},
    {"id": "ch_10", "label": "V7",     "intervals": (7, 11, 14, 17),   "color": "magenta"},
    {"id": "ch_11", "label": "VImaj7", "intervals": (8, 12, 15, 19),   "color": "violet"},
    {"id": "ch_12", "label": "IIIsus2","intervals": (3, 5, 10),        "color": "teal"},
    {"id": "ch_13", "label": "iv9",    "intervals": (5, 8, 12, 15, 19),"color": "brass"},
    {"id": "ch_14", "label": "VII6",   "intervals": (10, 14, 17, 19),  "color": "teal"},
    {"id": "ch_15", "label": "i11",    "intervals": (0, 3, 7, 10, 17), "color": "amber"},
)


# ── Pure Protocol Helpers (Relative Encoders, Pads, SysEx) ───────────────────

def decode_relative_encoder(cc_value: int) -> int:
    """Decode Push 2/3 relative 7-bit 2's complement CC value into signed steps.

    Push sends:
      1..63   -> clockwise (+1..+63)
      65..127 -> counter-clockwise (-63..-1)
      0 or 64 -> 0 (no delta)
    """
    v = int(cc_value) & 0x7F
    if v == 0 or v == 64:
        return 0
    if v < 64:
        return v
    return v - 128


def pad_note_to_coords(note: int) -> Optional[Tuple[int, int]]:
    """Convert Push 64-pad MIDI note (36..99) to (row, col) where (0,0) is bottom-left."""
    n = int(note)
    if n < PAD_NOTE_MIN or n > PAD_NOTE_MAX:
        return None
    idx = n - PAD_NOTE_MIN
    return (idx // 8, idx % 8)


def coords_to_pad_note(row: int, col: int) -> int:
    """Convert (row 0..7, col 0..7) to Push MIDI note (36..99)."""
    r = max(0, min(7, int(row)))
    c = max(0, min(7, int(col)))
    return PAD_NOTE_MIN + r * 8 + c


def build_sysex_set_midi_mode(mode: int = 1) -> bytes:
    """Build Push 2/3 Set MIDI Mode SysEx (0=Live, 1=User, 2=Dual)."""
    m = max(0, min(2, int(mode)))
    return SYSEX_HEADER + bytes([0x0A, m]) + SYSEX_END


def build_sysex_set_led_color_entry(
    index: int,
    r: int,
    g: int,
    b: int,
    white: int = 0,
) -> bytes:
    """Build Push 2/3 Set LED Color Palette Entry SysEx (cmd 0x03).

    Each 8-bit channel is split into (lsb_7bit, msb_1bit): value & 0x7F, (value >> 7) & 0x01.
    """
    idx = int(index) & 0x7F
    ch = []
    for val in (r, g, b, white):
        v = max(0, min(255, int(val)))
        ch.extend([v & 0x7F, (v >> 7) & 0x01])
    return SYSEX_HEADER + bytes([0x03, idx] + ch) + SYSEX_END


def build_sysex_reapply_palette() -> bytes:
    """Build Push 2/3 Reapply Color Palette SysEx (cmd 0x05)."""
    return SYSEX_HEADER + bytes([0x05]) + SYSEX_END


def build_sysex_set_led_brightness(brightness: int = 127) -> bytes:
    """Build Push 2/3 Set LED Brightness SysEx (cmd 0x06, 0..127)."""
    v = max(0, min(127, int(brightness)))
    return SYSEX_HEADER + bytes([0x06, v]) + SYSEX_END


def build_sysex_set_display_brightness(brightness: int = 255) -> bytes:
    """Build Push 2/3 Set Display Brightness SysEx (cmd 0x08, 0..255)."""
    v = max(0, min(255, int(brightness)))
    return SYSEX_HEADER + bytes([0x08, v & 0x7F, (v >> 7) & 0x01]) + SYSEX_END


def build_sysex_set_mpe_mode(enabled: bool = True, pitch_bend_range: int = 48) -> bytes:
    """Build Push 3 MPE / Polyphonic Expression configuration SysEx + standard MCM helper."""
    # Push 2/3 aftertouch mode: 0 = channel pressure, 1 = polyphonic aftertouch (MPE-ready)
    at_mode = 1 if enabled else 0
    return SYSEX_HEADER + bytes([0x1E, at_mode]) + SYSEX_END


def build_sysex_touch_strip_config(bipolar: bool = True, spring_return: bool = True) -> bytes:
    """Build Push 2/3 Touch Strip Configuration SysEx (cmd 0x17).

    Flags bitfield (Ableton Push spec):
      bit 0: controlled by host (0) / Push (1)
      bit 1: host sends values (0) / sysex LEDs (1)
      bit 2: values sent as pitch bend (0) / mod wheel (1)
      bit 3: LEDs show point (0) / bar (1)
      bit 4: bar starts at bottom (0) / center (1, bipolar)
      bit 5: autoreturn off (0) / on (1, spring)
      bit 6: autoreturn to bottom (0) / center (1)
    """
    flags = (1 << 3)  # bar LED display
    if bipolar:
        flags |= (1 << 4)
    if spring_return:
        flags |= (1 << 5)
        if bipolar:
            flags |= (1 << 6)
    return SYSEX_HEADER + bytes([0x17, flags & 0x7F]) + SYSEX_END


def build_pad_led_message(
    row: int,
    col: int,
    color_index: int,
    animation_channel: int = LED_CH_SOLID,
) -> bytes:
    """Build 3-byte MIDI Note On message to light a Push pad LED."""
    note = coords_to_pad_note(row, col)
    ch = max(0, min(15, int(animation_channel)))
    vel = max(0, min(127, int(color_index)))
    return bytes([0x90 | ch, note, vel])


def build_button_led_message(
    cc: int,
    color_index: int,
    animation_channel: int = LED_CH_SOLID,
) -> bytes:
    """Build 3-byte MIDI CC message to light a Push button LED."""
    ch = max(0, min(15, int(animation_channel)))
    vel = max(0, min(127, int(color_index)))
    return bytes([0xB0 | ch, int(cc) & 0x7F, vel])


# ── DJ Performance Mode 64-Pad Matrix Definition ─────────────────────────────

DJ_PAD_LAYOUT: Dict[Tuple[int, int], Dict[str, Any]] = {
    # Row 7 (top): 8 Core Momentary Release FX (mirrors DJ Mode bottom bar 1:1)
    (7, 0): {"id": "roll_4",       "label": "ROLL 1/4",   "group": "fx",     "color": "cyan",    "momentary": True},
    (7, 1): {"id": "roll_8",       "label": "ROLL 1/8",   "group": "fx",     "color": "cyan",    "momentary": True},
    (7, 2): {"id": "roll_16",      "label": "ROLL 1/16",  "group": "fx",     "color": "teal",    "momentary": True},
    (7, 3): {"id": "roll_32",      "label": "ROLL 1/32",  "group": "fx",     "color": "teal",    "momentary": True},
    (7, 4): {"id": "brake",        "label": "VINYL BRK",  "group": "fx",     "color": "crimson", "momentary": True},
    (7, 5): {"id": "backspin",     "label": "BACKSPIN",   "group": "fx",     "color": "amber",   "momentary": True},
    (7, 6): {"id": "echo_out",     "label": "ECHO FRZ",   "group": "fx",     "color": "emerald", "momentary": True},
    (7, 7): {"id": "riser",        "label": "RISER SWP",  "group": "fx",     "color": "violet",  "momentary": True},
    # Row 6: 8 Expanded Tactile Touch FX
    (6, 0): {"id": "filter_lp",    "label": "LP SWEEP",   "group": "fx2",    "color": "cobalt",  "momentary": True},
    (6, 1): {"id": "filter_hp",    "label": "HP SWEEP",   "group": "fx2",    "color": "cobalt",  "momentary": True},
    (6, 2): {"id": "tape_stop",    "label": "TAPE STOP",  "group": "fx2",    "color": "crimson", "momentary": True},
    (6, 3): {"id": "stutter_8t",   "label": "STUT 1/8T",  "group": "fx2",    "color": "cyan",    "momentary": True},
    (6, 4): {"id": "dub_throw",    "label": "DUB THROW",  "group": "fx2",    "color": "emerald", "momentary": True},
    (6, 5): {"id": "washout_hold", "label": "WASHOUT",    "group": "fx2",    "color": "violet",  "momentary": True},
    (6, 6): {"id": "phaser_jet",   "label": "PHASER JET", "group": "fx2",    "color": "magenta", "momentary": True},
    (6, 7): {"id": "trance_gate",  "label": "GATE 1/16",  "group": "fx2",    "color": "amber",   "momentary": True},
    # Row 5: Hot Cues — Deck A (cols 0..3) & Deck B (cols 4..7)
    (5, 0): {"id": "hc_a_0", "label": "A CUE 1", "group": "hotcue", "deck": "A", "slot": 0, "color": "cyan"},
    (5, 1): {"id": "hc_a_1", "label": "A CUE 2", "group": "hotcue", "deck": "A", "slot": 1, "color": "cyan"},
    (5, 2): {"id": "hc_a_2", "label": "A CUE 3", "group": "hotcue", "deck": "A", "slot": 2, "color": "cyan"},
    (5, 3): {"id": "hc_a_3", "label": "A CUE 4", "group": "hotcue", "deck": "A", "slot": 3, "color": "cyan"},
    (5, 4): {"id": "hc_b_0", "label": "B CUE 1", "group": "hotcue", "deck": "B", "slot": 0, "color": "magenta"},
    (5, 5): {"id": "hc_b_1", "label": "B CUE 2", "group": "hotcue", "deck": "B", "slot": 1, "color": "magenta"},
    (5, 6): {"id": "hc_b_2", "label": "B CUE 3", "group": "hotcue", "deck": "B", "slot": 2, "color": "magenta"},
    (5, 7): {"id": "hc_b_3", "label": "B CUE 4", "group": "hotcue", "deck": "B", "slot": 3, "color": "magenta"},
    # Row 4: Deck Auto Loops — Deck A & Deck B
    (4, 0): {"id": "loop_a_05", "label": "A 1/2B", "group": "loop", "deck": "A", "bars": 0.5, "color": "blue"},
    (4, 1): {"id": "loop_a_1",  "label": "A 1 BAR", "group": "loop", "deck": "A", "bars": 1,   "color": "blue"},
    (4, 2): {"id": "loop_a_2",  "label": "A 2 BAR", "group": "loop", "deck": "A", "bars": 2,   "color": "blue"},
    (4, 3): {"id": "loop_a_4",  "label": "A 4 BAR", "group": "loop", "deck": "A", "bars": 4,   "color": "blue"},
    (4, 4): {"id": "loop_b_05", "label": "B 1/2B", "group": "loop", "deck": "B", "bars": 0.5, "color": "indigo"},
    (4, 5): {"id": "loop_b_1",  "label": "B 1 BAR", "group": "loop", "deck": "B", "bars": 1,   "color": "indigo"},
    (4, 6): {"id": "loop_b_2",  "label": "B 2 BAR", "group": "loop", "deck": "B", "bars": 2,   "color": "indigo"},
    (4, 7): {"id": "loop_b_4",  "label": "B 4 BAR", "group": "loop", "deck": "B", "bars": 4,   "color": "indigo"},
    # Row 3: 3-Band EQ Kills + Sub Protect + 4 Stem Mutes
    (3, 0): {"id": "kill_low",   "label": "KILL LOW",  "group": "kill", "color": "amber"},
    (3, 1): {"id": "kill_mid",   "label": "KILL MID",  "group": "kill", "color": "amber"},
    (3, 2): {"id": "kill_high",  "label": "KILL HI",   "group": "kill", "color": "amber"},
    (3, 3): {"id": "keep_lows",  "label": "SUB PROT",  "group": "kill", "color": "brass"},
    (3, 4): {"id": "stem_drums", "label": "ST DRUMS",  "group": "stem", "color": "emerald"},
    (3, 5): {"id": "stem_bass",  "label": "ST BASS",   "group": "stem", "color": "emerald"},
    (3, 6): {"id": "stem_vocal", "label": "ST VOCAL",  "group": "stem", "color": "emerald"},
    (3, 7): {"id": "stem_other", "label": "ST OTHER",  "group": "stem", "color": "emerald"},
    # Row 2: AI Genre Kit Presets (instant performance switches)
    (2, 0): {"id": "preset_genre_dubstep",   "label": "DUBSTEP",  "group": "preset", "preset": "genre_dubstep",   "color": "violet"},
    (2, 1): {"id": "preset_genre_house",     "label": "HOUSE",    "group": "preset", "preset": "genre_house",     "color": "amber"},
    (2, 2): {"id": "preset_genre_trance",    "label": "TRANCE",   "group": "preset", "preset": "genre_trance",    "color": "cyan"},
    (2, 3): {"id": "preset_genre_dnb",       "label": "DNB",      "group": "preset", "preset": "genre_dnb",       "color": "lime"},
    (2, 4): {"id": "preset_genre_trap",      "label": "TRAP",     "group": "preset", "preset": "genre_trap",      "color": "crimson"},
    (2, 5): {"id": "preset_genre_synthwave", "label": "SYNTHWV",  "group": "preset", "preset": "genre_synthwave", "color": "magenta"},
    (2, 6): {"id": "preset_genre_lofi",      "label": "LO-FI",    "group": "preset", "preset": "genre_lofi",      "color": "brass"},
    (2, 7): {"id": "preset_clean_flat",      "label": "CLEAN",    "group": "preset", "preset": "clean_flat",      "color": "white"},
    # Row 1: Macro & Drop Triggers
    (1, 0): {"id": "dj_drop",     "label": "DROP!",    "group": "macro", "color": "crimson"},
    (1, 1): {"id": "dj_bank_eq",  "label": "BANK EQ",  "group": "bank",  "bank": 0, "color": "cobalt"},
    (1, 2): {"id": "dj_bank_fx",  "label": "BANK FX",  "group": "bank",  "bank": 1, "color": "brass"},
    (1, 3): {"id": "xf_left",     "label": "XF -> A",  "group": "xf",    "val": -1.0, "color": "cyan"},
    (1, 4): {"id": "xf_center",   "label": "XF CTR",   "group": "xf",    "val": 0.0,  "color": "white"},
    (1, 5): {"id": "xf_right",    "label": "XF -> B",  "group": "xf",    "val": 1.0,  "color": "magenta"},
    (1, 6): {"id": "tap_tempo",   "label": "TAP BPM",  "group": "sync",  "color": "slate"},
    (1, 7): {"id": "dj_panic",    "label": "FX RESET", "group": "macro", "color": "dim_white"},
    # Row 0 (bottom): Deck A & B Transport
    (0, 0): {"id": "deck_a_play", "label": "A PLAY", "group": "deck", "deck": "A", "color": "green"},
    (0, 1): {"id": "deck_a_cue",  "label": "A CUE",  "group": "deck", "deck": "A", "color": "amber"},
    (0, 2): {"id": "deck_a_sync", "label": "A SYNC", "group": "deck", "deck": "A", "color": "cyan"},
    (0, 3): {"id": "deck_a_bend", "label": "A NUDGE","group": "deck", "deck": "A", "color": "slate"},
    (0, 4): {"id": "deck_b_play", "label": "B PLAY", "group": "deck", "deck": "B", "color": "green"},
    (0, 5): {"id": "deck_b_cue",  "label": "B CUE",  "group": "deck", "deck": "B", "color": "amber"},
    (0, 6): {"id": "deck_b_sync", "label": "B SYNC", "group": "deck", "deck": "B", "color": "magenta"},
    (0, 7): {"id": "deck_b_bend", "label": "B NUDGE","group": "deck", "deck": "B", "color": "slate"},
}


# ── Multi-Slot Hardware Looper Engine (8 Slots) ──────────────────────────────

@dataclass
class LooperSlot:
    slot: int
    name: str
    state: str = "empty"        # empty | armed | recording | overdubbing | playing | muted | stopped
    bars: int = 4
    phase: float = 0.0          # 0.0 .. 1.0 around the loop ring
    level: float = 0.85         # 0.0 .. 1.0
    feedback: float = 0.90      # 0.0 .. 1.0
    filter: float = 0.50        # 0.0 (LP) .. 0.5 (flat) .. 1.0 (HP)
    speed: float = 1.0          # 0.5, 1.0, 2.0
    layers: int = 0
    has_audio: bool = False
    undo_stack: List[dict] = field(default_factory=list, repr=False)

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "bars": self.bars,
            "layers": self.layers,
            "has_audio": self.has_audio,
            "level": self.level,
            "feedback": self.feedback,
        }

    def led_color_and_anim(self) -> Tuple[str, int]:
        if self.state == "recording":
            return ("red", LED_CH_SOLID)
        if self.state == "armed":
            return ("red", LED_CH_PULSE_QUARTER)
        if self.state == "overdubbing":
            return ("amber", LED_CH_SOLID)
        if self.state == "playing":
            return ("green", LED_CH_SOLID)
        if self.state == "muted":
            return ("cobalt", LED_CH_PULSE_QUARTER)
        if self.state == "stopped" and self.has_audio:
            return ("blue", LED_CH_SOLID)
        return ("dim_white", LED_CH_SOLID)

    def to_dict(self) -> dict:
        color, anim = self.led_color_and_anim()
        return {
            "slot": self.slot,
            "name": self.name,
            "state": self.state,
            "bars": self.bars,
            "phase": round(self.phase, 4),
            "level": round(self.level, 3),
            "feedback": round(self.feedback, 3),
            "filter": round(self.filter, 3),
            "speed": self.speed,
            "layers": self.layers,
            "has_audio": self.has_audio,
            "can_undo": len(self.undo_stack) > 0,
            "led_color": color,
            "led_anim": anim,
        }


class PushLooperEngine:
    """8-slot hardware Looper engine synced to tempo/bars with undo & RGB LED feedback."""

    DEFAULT_NAMES = (
        "LOOP 1", "LOOP 2", "LOOP 3", "LOOP 4",
        "LOOP 5", "LOOP 6", "LOOP 7", "LOOP 8",
    )

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.slots: List[LooperSlot] = [
            LooperSlot(slot=i, name=self.DEFAULT_NAMES[i]) for i in range(8)
        ]
        self.selected_slot: int = 0
        self.default_bars: int = 4
        self.quantize: str = "1 Bar"   # Off | 1 Beat | 1 Bar | 2 Bars
        self.tempo: float = 120.0
        self.running_since: float = time.monotonic()

    def _push_undo(self, s: LooperSlot) -> None:
        s.undo_stack.append(s.snapshot())
        if len(s.undo_stack) > 16:
            s.undo_stack.pop(0)

    def trigger(self, slot_idx: int) -> dict:
        """One-button Push pad cycle: empty->recording->playing->overdubbing->playing (or stopped->playing)."""
        with self._lock:
            s = self.slots[max(0, min(7, int(slot_idx)))]
            self.selected_slot = s.slot
            self._push_undo(s)
            if s.state == "empty":
                s.state = "recording"
                s.bars = self.default_bars
                s.phase = 0.0
                s.has_audio = True
                s.layers = 1
            elif s.state == "armed":
                s.state = "recording"
                s.phase = 0.0
                s.has_audio = True
                s.layers = max(1, s.layers)
            elif s.state == "recording":
                s.state = "playing"
            elif s.state == "playing":
                s.state = "overdubbing"
                s.layers += 1
            elif s.state == "overdubbing":
                s.state = "playing"
            elif s.state in ("stopped", "muted"):
                s.state = "playing" if s.has_audio else "recording"
                if s.state == "recording":
                    s.has_audio = True
                    s.layers = 1
            return s.to_dict()

    def arm(self, slot_idx: int) -> dict:
        with self._lock:
            s = self.slots[max(0, min(7, int(slot_idx)))]
            self.selected_slot = s.slot
            self._push_undo(s)
            s.state = "armed"
            return s.to_dict()

    def set_state(self, slot_idx: int, new_state: str) -> dict:
        with self._lock:
            s = self.slots[max(0, min(7, int(slot_idx)))]
            self.selected_slot = s.slot
            if new_state not in ("empty", "armed", "recording", "overdubbing", "playing", "muted", "stopped"):
                raise ValueError(f"Invalid looper state: {new_state}")
            self._push_undo(s)
            s.state = new_state
            if new_state == "empty":
                s.has_audio = False
                s.layers = 0
                s.phase = 0.0
            elif new_state in ("recording", "overdubbing"):
                s.has_audio = True
                s.layers = max(1, s.layers + (1 if new_state == "overdubbing" else 0))
            return s.to_dict()

    def toggle_mute(self, slot_idx: int) -> dict:
        with self._lock:
            s = self.slots[max(0, min(7, int(slot_idx)))]
            self.selected_slot = s.slot
            if not s.has_audio:
                return s.to_dict()
            self._push_undo(s)
            s.state = "playing" if s.state == "muted" else "muted"
            return s.to_dict()

    def clear(self, slot_idx: int) -> dict:
        with self._lock:
            s = self.slots[max(0, min(7, int(slot_idx)))]
            self.selected_slot = s.slot
            self._push_undo(s)
            s.state = "empty"
            s.has_audio = False
            s.layers = 0
            s.phase = 0.0
            return s.to_dict()

    def undo(self, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            idx = self.selected_slot if slot_idx is None else max(0, min(7, int(slot_idx)))
            s = self.slots[idx]
            if s.undo_stack:
                prev = s.undo_stack.pop()
                s.state = prev["state"]
                s.bars = prev["bars"]
                s.layers = prev["layers"]
                s.has_audio = prev["has_audio"]
                s.level = prev["level"]
                s.feedback = prev["feedback"]
            return s.to_dict()

    def stop_all(self) -> List[dict]:
        with self._lock:
            for s in self.slots:
                if s.has_audio and s.state in ("playing", "recording", "overdubbing"):
                    s.state = "stopped"
                elif s.state == "armed":
                    s.state = "empty" if not s.has_audio else "stopped"
            return [s.to_dict() for s in self.slots]

    def set_bars(self, bars: int, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            b = max(1, min(16, int(bars)))
            self.default_bars = b
            if slot_idx is not None:
                s = self.slots[max(0, min(7, int(slot_idx)))]
                s.bars = b
                return s.to_dict()
            return self.to_dict()

    def adjust_level(self, slot_idx: int, delta: float) -> dict:
        with self._lock:
            s = self.slots[max(0, min(7, int(slot_idx)))]
            s.level = max(0.0, min(1.0, s.level + float(delta)))
            return s.to_dict()

    def tick_phase(self, beat_pos: Optional[float] = None, tempo: Optional[float] = None) -> None:
        with self._lock:
            if tempo is not None and tempo >= 30:
                self.tempo = float(tempo)
            if beat_pos is None:
                elapsed = time.monotonic() - self.running_since
                beat_pos = elapsed * (self.tempo / 60.0)
            for s in self.slots:
                if s.state in ("recording", "overdubbing", "playing", "muted"):
                    total_beats = max(1.0, float(s.bars) * 4.0)
                    s.phase = (float(beat_pos) * s.speed % total_beats) / total_beats

    def to_dict(self) -> dict:
        with self._lock:
            return {
                "selected_slot": self.selected_slot,
                "default_bars": self.default_bars,
                "quantize": self.quantize,
                "tempo": self.tempo,
                "slots": [s.to_dict() for s in self.slots],
            }


# ── macOS CoreMIDI ctypes Backend (Zero Third-Party Dependencies) ────────────

class CoreMidiPortDiscovery:
    """Zero-dependency CoreMIDI port scanner for Ableton Push 3 / Push 2 on macOS."""

    PUSH_PORT_KEYWORDS = ("ableton push 3", "ableton push 2", "push 3", "push 2")

    def __init__(self) -> None:
        self._cm = None
        self._cf = None
        if sys.platform == "darwin":
            try:
                cm = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")
                cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
                cm.MIDIGetNumberOfSources.restype = ctypes.c_ulong
                cm.MIDIGetNumberOfDestinations.restype = ctypes.c_ulong
                cm.MIDIGetSource.argtypes = [ctypes.c_ulong]
                cm.MIDIGetSource.restype = ctypes.c_uint32
                cm.MIDIGetDestination.argtypes = [ctypes.c_ulong]
                cm.MIDIGetDestination.restype = ctypes.c_uint32
                cm.MIDIObjectGetStringProperty.argtypes = [
                    ctypes.c_uint32,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                ]
                cm.MIDIObjectGetStringProperty.restype = ctypes.c_int32
                cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
                cf.CFStringCreateWithCString.restype = ctypes.c_void_p
                cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
                cf.CFStringGetCString.restype = ctypes.c_bool
                cf.CFRelease.argtypes = [ctypes.c_void_p]
                self._cm = cm
                self._cf = cf
                self._k_display_name = cf.CFStringCreateWithCString(None, b"displayName", 0x08000100)
            except Exception:
                self._cm = None
                self._cf = None

    def _obj_name(self, obj: int) -> str:
        if not self._cm or not self._cf or not obj:
            return ""
        out = ctypes.c_void_p()
        if self._cm.MIDIObjectGetStringProperty(obj, self._k_display_name, ctypes.byref(out)) == 0 and out.value:
            buf = ctypes.create_string_buffer(256)
            ok = self._cf.CFStringGetCString(out, buf, 256, 0x08000100)
            try:
                self._cf.CFRelease(out)
            except Exception:
                pass
            if ok:
                return buf.value.decode("utf-8", "replace")
        return ""

    def list_ports(self) -> Dict[str, List[str]]:
        if not self._cm:
            return {"inputs": [], "outputs": [], "push_inputs": [], "push_outputs": []}
        ins = [self._obj_name(self._cm.MIDIGetSource(i)) for i in range(self._cm.MIDIGetNumberOfSources())]
        outs = [self._obj_name(self._cm.MIDIGetDestination(i)) for i in range(self._cm.MIDIGetNumberOfDestinations())]
        ins = [n for n in ins if n]
        outs = [n for n in outs if n]
        p_ins = [n for n in ins if any(k in n.lower() for k in self.PUSH_PORT_KEYWORDS)]
        p_outs = [n for n in outs if any(k in n.lower() for k in self.PUSH_PORT_KEYWORDS)]
        # Prefer Push 3 Port 1 (Live control surface port) ahead of Port 2 / Push 2
        def _rank(name: str) -> Tuple[int, int, str]:
            low = name.lower()
            is_p3 = 0 if "push 3" in low else 1
            if "port 1" in low or "live port" in low:
                port_rank = 0
            elif "port 2" in low or "user port" in low:
                port_rank = 1
            else:
                port_rank = 2
            return (is_p3, port_rank, low)

        p_ins.sort(key=_rank)
        p_outs.sort(key=_rank)
        return {
            "inputs": ins,
            "outputs": outs,
            "push_inputs": p_ins,
            "push_outputs": p_outs,
        }


class CoreMidiTransport:
    """Zero-dependency macOS CoreMIDI bidirectional I/O for Push 3 / Push 2.

    Supports:
      - Sending short MIDI messages (Note On/Off, CC, Pitch Bend, Poly AT) via MIDISend
      - Sending SysEx messages via MIDISendSysex (or chunked MIDIPacketList)
      - Receiving live MIDI input packets from Push 3 on a CoreFoundation RunLoop thread
    """

    def __init__(self, on_message: Optional[Callable[[bytes], None]] = None) -> None:
        self._on_message = on_message
        self._cm = None
        self._cf = None
        self._client = ctypes.c_uint32(0)
        self._out_port = ctypes.c_uint32(0)
        self._in_port = ctypes.c_uint32(0)
        self._src_ep = ctypes.c_uint32(0)
        self._dst_ep = ctypes.c_uint32(0)
        self._connected_name: Optional[str] = None
        self._read_proc_ref = None  # prevent GC of ctypes callback
        self._lock = threading.RLock()
        self._init_frameworks()

    def _init_frameworks(self) -> None:
        if sys.platform != "darwin":
            return
        try:
            cm = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreMIDI.framework/CoreMIDI")
            cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
            cf.CFStringCreateWithCString.restype = ctypes.c_void_p
            cf.CFRelease.argtypes = [ctypes.c_void_p]

            cm.MIDIGetNumberOfSources.restype = ctypes.c_ulong
            cm.MIDIGetNumberOfDestinations.restype = ctypes.c_ulong
            cm.MIDIGetSource.argtypes = [ctypes.c_ulong]
            cm.MIDIGetSource.restype = ctypes.c_uint32
            cm.MIDIGetDestination.argtypes = [ctypes.c_ulong]
            cm.MIDIGetDestination.restype = ctypes.c_uint32
            cm.MIDIObjectGetStringProperty.argtypes = [
                ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
            ]
            cm.MIDIObjectGetStringProperty.restype = ctypes.c_int32
            cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
            cf.CFStringGetCString.restype = ctypes.c_bool

            cm.MIDIClientCreate.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32),
            ]
            cm.MIDIClientCreate.restype = ctypes.c_int32
            cm.MIDIClientDispose.argtypes = [ctypes.c_uint32]
            cm.MIDIClientDispose.restype = ctypes.c_int32
            cm.MIDIOutputPortCreate.argtypes = [ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
            cm.MIDIOutputPortCreate.restype = ctypes.c_int32
            cm.MIDIInputPortCreate.argtypes = [
                ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32),
            ]
            cm.MIDIInputPortCreate.restype = ctypes.c_int32
            cm.MIDIPortConnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
            cm.MIDIPortConnectSource.restype = ctypes.c_int32
            cm.MIDIPortDisconnectSource.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
            cm.MIDIPortDisconnectSource.restype = ctypes.c_int32
            cm.MIDIPacketListInit.argtypes = [ctypes.c_void_p]
            cm.MIDIPacketListInit.restype = ctypes.c_void_p
            cm.MIDIPacketListAdd.argtypes = [
                ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
                ctypes.c_uint64, ctypes.c_size_t, ctypes.c_char_p,
            ]
            cm.MIDIPacketListAdd.restype = ctypes.c_void_p
            cm.MIDISend.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
            cm.MIDISend.restype = ctypes.c_int32

            self._cm = cm
            self._cf = cf
            self._k_display_name = cf.CFStringCreateWithCString(None, b"displayName", 0x08000100)
        except Exception:
            self._cm = None
            self._cf = None

    def _cfstr(self, s: str) -> ctypes.c_void_p:
        return self._cf.CFStringCreateWithCString(None, s.encode("utf-8"), 0x08000100)

    def _ep_name(self, ep: int) -> str:
        if not ep or not self._cm:
            return ""
        out = ctypes.c_void_p()
        if self._cm.MIDIObjectGetStringProperty(ep, self._k_display_name, ctypes.byref(out)) == 0 and out.value:
            buf = ctypes.create_string_buffer(256)
            ok = self._cf.CFStringGetCString(out, buf, 256, 0x08000100)
            try:
                self._cf.CFRelease(out)
            except Exception:
                pass
            if ok:
                return buf.value.decode("utf-8", "replace")
        return ""

    @property
    def is_open(self) -> bool:
        return bool(self._dst_ep.value or self._src_ep.value)

    def open(self, preferred_name: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
        if not self._cm or not self._cf:
            return (None, None)
        with self._lock:
            self.close()
            # Discover Push 3 Port 1 (or Push 2) source and destination endpoints
            def _pick(count_fn, get_fn):
                cands = []
                for i in range(count_fn()):
                    ep = get_fn(i)
                    nm = self._ep_name(ep)
                    low = nm.lower()
                    if preferred_name and nm == preferred_name:
                        return (ep, nm)
                    if any(k in low for k in CoreMidiPortDiscovery.PUSH_PORT_KEYWORDS):
                        p3 = 0 if "push 3" in low else 1
                        pr = 0 if ("port 1" in low or "live port" in low) else (1 if ("port 2" in low or "user port" in low) else 2)
                        cands.append(((p3, pr, low), ep, nm))
                if cands:
                    cands.sort(key=lambda x: x[0])
                    return (cands[0][1], cands[0][2])
                return (0, None)

            src_ep, src_name = _pick(self._cm.MIDIGetNumberOfSources, self._cm.MIDIGetSource)
            dst_ep, dst_name = _pick(self._cm.MIDIGetNumberOfDestinations, self._cm.MIDIGetDestination)
            if not src_ep and not dst_ep:
                return (None, None)

            cname = self._cfstr("HypnoMixPush3")
            rc = self._cm.MIDIClientCreate(cname, None, None, ctypes.byref(self._client))
            self._cf.CFRelease(cname)
            if rc != 0:
                return (None, None)

            if dst_ep:
                oname = self._cfstr("HypnoMixPush3Out")
                if self._cm.MIDIOutputPortCreate(self._client, oname, ctypes.byref(self._out_port)) == 0:
                    self._dst_ep = ctypes.c_uint32(dst_ep)
                self._cf.CFRelease(oname)

            if src_ep and self._on_message is not None:
                READ_PROC = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

                def _read_cb(pktlist_ptr, _read_refcon, _src_refcon):
                    try:
                        # MIDIPacketList: uint32 numPackets; followed by packed MIDIPacket structs:
                        # On macOS arm64: uint64 timeStamp (offset 0), uint16 length (offset 8), uint8 data[length] (offset 10)
                        # MIDIPacketList header is 4 bytes (numPackets), then packets start at offset 4.
                        num_pkts = ctypes.c_uint32.from_address(pktlist_ptr).value
                        addr = pktlist_ptr + 4
                        for _ in range(min(num_pkts, 64)):
                            length = ctypes.c_uint16.from_address(addr + 8).value
                            if length > 0 and length <= 512:
                                raw = ctypes.string_at(addr + 10, length)
                                self._dispatch_raw_bytes(raw)
                            # Advance to next packet (4-byte aligned on arm64/x86_64)
                            step = 10 + length
                            step = (step + 3) & ~3
                            addr += step
                    except Exception:
                        pass

                self._read_proc_ref = READ_PROC(_read_cb)
                iname = self._cfstr("HypnoMixPush3In")
                if self._cm.MIDIInputPortCreate(self._client, iname, self._read_proc_ref, None, ctypes.byref(self._in_port)) == 0:
                    if self._cm.MIDIPortConnectSource(self._in_port, src_ep, None) == 0:
                        self._src_ep = ctypes.c_uint32(src_ep)
                self._cf.CFRelease(iname)

            self._connected_name = src_name or dst_name
            return (src_name, dst_name)

    def _dispatch_raw_bytes(self, raw: bytes) -> None:
        """Split concatenated MIDI messages inside one CoreMIDI packet cleanly."""
        if not raw or self._on_message is None:
            return
        i = 0
        n = len(raw)
        while i < n:
            st = raw[i]
            if st == 0xF0:
                end = raw.find(b"\xF7", i)
                if end == -1:
                    self._on_message(raw[i:])
                    return
                self._on_message(raw[i:end + 1])
                i = end + 1
            elif st & 0x80:
                hi = st & 0xF0
                msg_len = 2 if hi in (0xC0, 0xD0) else (1 if st >= 0xF8 else 3)
                if i + msg_len <= n:
                    self._on_message(raw[i:i + msg_len])
                i += msg_len
            else:
                i += 1

    def send(self, raw: bytes) -> bool:
        if not self._cm or not self._out_port.value or not self._dst_ep.value:
            return False
        data = bytes(raw)
        if not data:
            return False
        with self._lock:
            buf_size = max(1024, len(data) + 64)
            pkt_buf = ctypes.create_string_buffer(buf_size)
            pkt = self._cm.MIDIPacketListInit(pkt_buf)
            pkt = self._cm.MIDIPacketListAdd(pkt_buf, buf_size, pkt, 0, len(data), data)
            if not pkt:
                return False
            rc = self._cm.MIDISend(self._out_port, self._dst_ep, pkt_buf)
            return rc == 0

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            if self._cm:
                if self._in_port.value and self._src_ep.value:
                    try:
                        self._cm.MIDIPortDisconnectSource(self._in_port, self._src_ep)
                    except Exception:
                        pass
                if self._client.value:
                    try:
                        self._cm.MIDIClientDispose(self._client)
                    except Exception:
                        pass
            self._client = ctypes.c_uint32(0)
            self._out_port = ctypes.c_uint32(0)
            self._in_port = ctypes.c_uint32(0)
            self._src_ep = ctypes.c_uint32(0)
            self._dst_ep = ctypes.c_uint32(0)
            self._connected_name = None


# ── Custom User Mapping Store ────────────────────────────────────────────────

DEFAULT_CUSTOM_MAPPINGS: Dict[str, Any] = {
    "encoders": {},   # e.g. "pedalboard:0": {"target": "param", "label": "...", "sensitivity": 1.0}
    "pads": {},       # e.g. "dj:7,0": {"action": "roll_4", "color": "cyan", "momentary": True}
    "auto_switch_modes": True,
    "encoder_sensitivity": 1.0,
    "pad_velocity_curve": "linear",
    "mpe_enabled": True,
    "mpe_pitch_bend_range": 48,
}


def load_custom_mappings(path: Optional[Path] = None) -> Dict[str, Any]:
    target = path or (Path.home() / ".hypnomix" / "push3_mappings.json")
    merged = json.loads(json.dumps(DEFAULT_CUSTOM_MAPPINGS))
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged.update(data)
        except Exception:
            pass
    return merged


def save_custom_mappings(mappings: Dict[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    target = path or (Path.home() / ".hypnomix" / "push3_mappings.json")
    clean = json.loads(json.dumps(DEFAULT_CUSTOM_MAPPINGS))
    if isinstance(mappings, dict):
        for k in ("auto_switch_modes", "encoder_sensitivity", "pad_velocity_curve", "mpe_enabled", "mpe_pitch_bend_range"):
            if k in mappings:
                clean[k] = mappings[k]
        if isinstance(mappings.get("encoders"), dict):
            clean["encoders"] = dict(mappings["encoders"])
        if isinstance(mappings.get("pads"), dict):
            clean["pads"] = dict(mappings["pads"])
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass
    return clean


# ── Push 3 MIDI / SysEx Controller Engine ────────────────────────────────────

class Push3MidiBridge:
    """Parses Push 3/2 MIDI input, tracks touch/MPE/modes, generates RGB LED feedback."""

    def __init__(
        self,
        *,
        mappings_path: Optional[Path] = None,
        midi_out_sink: Optional[Callable[[bytes], None]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._port_scanner = CoreMidiPortDiscovery()
        self._midi_out_sink = midi_out_sink
        self._mappings_path = mappings_path
        self.mappings: Dict[str, Any] = load_custom_mappings(mappings_path)

        self.mode: str = "pedalboard"
        self.auto_switch: bool = bool(self.mappings.get("auto_switch_modes", True))
        self._last_view: Optional[str] = None
        self.shift_held: bool = False
        self.bank: int = 0
        self.selected_device_idx: int = 0
        self.selected_track_idx: int = 0

        # Encoder capacitive touch flags (8 encoders)
        self.touched_encoders: List[bool] = [False] * 8
        self.last_touched_encoder: Optional[int] = None
        self.last_touch_ts: float = 0.0

        # 64-pad live state (8x8)
        self.pad_pressed: List[List[bool]] = [[False] * 8 for _ in range(8)]
        self.pad_led_grid: List[List[str]] = [["off"] * 8 for _ in range(8)]
        self.pad_led_anim: List[List[int]] = [[LED_CH_SOLID] * 8 for _ in range(8)]
        self.active_dj_fx: set[str] = set()

        # MPE live expression telemetry
        self.mpe_state: Dict[str, Any] = {
            "enabled": bool(self.mappings.get("mpe_enabled", True)),
            "pitch_bend_range": int(self.mappings.get("mpe_pitch_bend_range", 48)),
            "last_note": None,
            "velocity": 0,
            "pressure": 0.0,
            "slide": 0.0,
            "pitch_bend": 0.0,
            "scale_root": "A",
            "scale_name": "Minor",
            "octave": 3,
        }

        # Multi-slot hardware looper
        self.looper = PushLooperEngine()

        # Feature 1: Pedalboard Board/Parallel/Reorder state
        self.pedalboard_state: Dict[str, Any] = {
            "view": "single",         # single | board
            "parallel_split": False,
            "parallel_mix": 0.5,
        }

        # Feature 2: MPE X/Y/Pressure Touch-FX Morph Pad state
        self.morph_state: Dict[str, Any] = {
            "x": 0.5,                 # 0..1 -> Filter Sweep (-1..+1)
            "y": 0.25,                # 0..1 -> Reverb / Washout
            "z": 0.0,                 # 0..1 -> Pressure / Stutter / Drive
            "active": False,
            "latch": False,
            "target": "entrancer",    # entrancer | filter_delay | stutter_wash
        }

        # Feature 3: Dynamic Push 3 Touch Strip Ribbon state
        self.touch_strip: Dict[str, Any] = {
            "touched": False,
            "value": 0.0,             # -1.0 .. +1.0 (bipolar) or 0.0 .. 1.0 (unipolar)
            "role": TOUCH_STRIP_MODE_MAP["pedalboard"]["role"],
            "label": TOUCH_STRIP_MODE_MAP["pedalboard"]["label"],
            "bipolar": True,
            "spring": False,
        }

        # Feature 4: AI Mix Review Approval state
        self.review_state: Dict[str, Any] = {
            "index": 0,
            "amount": 75,
            "ab_bypass": False,
            "decisions": {},          # finding_id -> approved|declined|pending
            "findings": [
                {"id": "f1", "title": "Vocal 3.2 kHz Presence Lift", "track": "Lead Vocal", "category": "EQ", "severity": "medium", "detail": "+2.1 dB wide bell for clarity over synths", "amount": 75, "decision": "pending"},
                {"id": "f2", "title": "Bass / Kick Sub Masking 62 Hz", "track": "Sub Bass", "category": "Dynamics", "severity": "high", "detail": "Sidechain dip -3.4 dB @ 62 Hz on kick hits", "amount": 80, "decision": "pending"},
                {"id": "f3", "title": "Master Glue Compression", "track": "Master", "category": "Master", "severity": "low", "detail": "1.8 dB GR gentle bus cohesion", "amount": 60, "decision": "pending"},
            ],
        }

        # Feature 5: Groove Drummer & Smart Chord-Pack state
        self.drummer_state: Dict[str, Any] = {
            "swing": 18.0,            # 0..75 %
            "humanize": 24.0,         # 0..100 %
            "groove_lock": 65.0,      # 0..100 %
            "velocity": 108,          # 1..127
            "kick_punch": 72.0,
            "hat_groove": 58.0,
            "kit_drive": 32.0,
            "repeat_div": "1/16",
            "active_step": 0,
            "steps": [1, 0, 0, 0, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 1, 0],
            "last_hit": "KICK",
            "last_chord": "i",
        }

        # Outbound MIDI log (for hardware sink or tests) & inbound event queue for Studio UI
        self._tx_queue: Deque[bytes] = deque(maxlen=512)
        self._events: Deque[dict] = deque(maxlen=256)
        self._event_seq: int = 0
        self._connected_in: Optional[str] = None
        self._connected_out: Optional[str] = None
        self._coremidi: Optional[CoreMidiTransport] = None
        self._mido_in = None
        self._mido_out = None

        self.refresh_led_grid()

    def connect_hardware(self) -> Dict[str, Any]:
        """Open bidirectional CoreMIDI connection to Push 3 / Push 2 when attached."""
        with self._lock:
            if self._coremidi is None:
                self._coremidi = CoreMidiTransport(on_message=self.handle_midi_message)
            src_name, dst_name = self._coremidi.open()
            self._connected_in = src_name
            self._connected_out = dst_name
            return {
                "connected": bool(src_name or dst_name),
                "push_input": src_name,
                "push_output": dst_name,
            }

    def close_hardware(self) -> None:
        with self._lock:
            if self._coremidi is not None:
                self._coremidi.close()
            self._connected_in = None
            self._connected_out = None

    def _emit_event(self, kind: str, **payload: Any) -> dict:
        self._event_seq += 1
        ev = {"seq": self._event_seq, "ts": round(time.time(), 4), "kind": kind, "mode": self.mode}
        ev.update(payload)
        self._events.append(ev)
        return ev

    def drain_events(self, since_seq: int = 0) -> List[dict]:
        with self._lock:
            return [e for e in self._events if e["seq"] > since_seq]

    def send_midi(self, raw: bytes) -> None:
        self._tx_queue.append(bytes(raw))
        if self._midi_out_sink is not None:
            try:
                self._midi_out_sink(bytes(raw))
            except Exception:
                pass
        if self._coremidi is not None and self._coremidi.is_open:
            try:
                self._coremidi.send(raw)
            except Exception:
                pass
        if self._mido_out is not None:
            try:
                import mido  # type: ignore
                self._mido_out.send(mido.Message.from_bytes(raw))
            except Exception:
                pass

    def probe_midi_ports(self) -> Dict[str, Any]:
        ports = self._port_scanner.list_ports()
        with self._lock:
            self._connected_in = ports["push_inputs"][0] if ports["push_inputs"] else None
            self._connected_out = ports["push_outputs"][0] if ports["push_outputs"] else None
            return {
                "connected": bool(self._connected_in or self._connected_out),
                "push_input": self._connected_in,
                "push_output": self._connected_out,
                "all_inputs": ports["inputs"],
                "all_outputs": ports["outputs"],
            }

    def initialize_hardware_handshake(self) -> List[bytes]:
        """Send Push 3 / Push 2 Live-port (Port 1) + LED palette + brightness + MPE init SysEx."""
        msgs: List[bytes] = [
            build_sysex_set_midi_mode(0),           # Live mode -> Port 1 receives encoders/pads/LEDs
            build_sysex_set_led_brightness(127),    # Full LED brightness
            build_sysex_set_display_brightness(255),
            build_sysex_set_mpe_mode(bool(self.mpe_state["enabled"]), int(self.mpe_state["pitch_bend_range"])),
        ]
        for idx, (r, g, b) in LED_PALETTE_RGB.items():
            msgs.append(build_sysex_set_led_color_entry(idx, r, g, b))
        msgs.append(build_sysex_reapply_palette())
        with self._lock:
            for m in msgs:
                self.send_midi(m)
            self.push_led_grid_to_hardware()
        return msgs

    def _sync_touch_strip_for_mode(self) -> None:
        cfg = TOUCH_STRIP_MODE_MAP.get(self.mode, TOUCH_STRIP_MODE_MAP["pedalboard"])
        self.touch_strip["role"] = cfg["role"]
        self.touch_strip["label"] = cfg["label"]
        self.touch_strip["bipolar"] = bool(cfg["bipolar"])
        self.touch_strip["spring"] = bool(cfg["spring"])
        if cfg["bipolar"] and not (-1.0 <= float(self.touch_strip["value"]) <= 1.0):
            self.touch_strip["value"] = 0.0
        self.send_midi(build_sysex_touch_strip_config(cfg["bipolar"], cfg["spring"]))

    def set_touch_strip(self, value: float, *, touched: Optional[bool] = None) -> dict:
        with self._lock:
            if touched is not None:
                self.touch_strip["touched"] = bool(touched)
            bipolar = bool(self.touch_strip["bipolar"])
            v = max(-1.0, min(1.0, float(value))) if bipolar else max(0.0, min(1.0, float(value)))
            self.touch_strip["value"] = round(v, 4)
            role = self.touch_strip["role"]
            if role == "tape_speed":
                speed = round(0.5 + (v + 1.0) * 0.75, 2)  # -1->0.5x, 0->1.25x? Let's map -1->0.5, 0->1.0, +1->2.0
                speed = round(2.0 ** v, 2)
                for s in self.looper.slots:
                    s.speed = speed
            elif role == "fx_morph_z":
                self.morph_state["z"] = round(max(0.0, min(1.0, v)), 4)
            elif role == "review_amount":
                self.review_state["amount"] = int(round(max(0.0, min(1.0, v)) * 100))
            elif role == "repeat_swing":
                self.drummer_state["swing"] = round(max(0.0, min(1.0, v)) * 75.0, 1)
            return self._emit_event("touch_strip", value=self.touch_strip["value"], role=role, touched=self.touch_strip["touched"])

    def set_mode(self, mode: str, *, manual: bool = True) -> str:
        m = str(mode or "").strip().lower()
        if m not in PUSH_MODES:
            raise ValueError(f"Unknown Push 3 mode '{mode}'. Valid: {', '.join(PUSH_MODES)}")
        with self._lock:
            changed = (self.mode != m)
            self.mode = m
            if manual:
                self.bank = 0
            self._sync_touch_strip_for_mode()
            self.refresh_led_grid()
            self.push_led_grid_to_hardware()
            if changed:
                self._emit_event("mode_change", target_mode=m, manual=manual)
            return self.mode

    def sync_view_context(self, view_name: str) -> str:
        """Context-aware auto-mode switching ONLY when HypnoMix Studio changes view."""
        with self._lock:
            v = str(view_name or "").lower()
            if not v or v == self._last_view:
                return self.mode
            self._last_view = v
            if not self.auto_switch:
                return self.mode
            mapped = VIEW_TO_PUSH_MODE.get(v)
            if mapped and mapped != self.mode:
                self.mode = mapped
                self.bank = 0
                self._sync_touch_strip_for_mode()
                self.refresh_led_grid()
                self.push_led_grid_to_hardware()
                self._emit_event("mode_change", target_mode=mapped, manual=False, view=v)
            return self.mode

    def update_mappings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            merged = dict(self.mappings)
            for k, v in (patch or {}).items():
                if k in ("encoders", "pads") and isinstance(v, dict):
                    merged[k] = dict(merged.get(k) or {})
                    merged[k].update(v)
                else:
                    merged[k] = v
            self.mappings = save_custom_mappings(merged, self._mappings_path)
            self.auto_switch = bool(self.mappings.get("auto_switch_modes", True))
            self.mpe_state["enabled"] = bool(self.mappings.get("mpe_enabled", True))
            self.mpe_state["pitch_bend_range"] = int(self.mappings.get("mpe_pitch_bend_range", 48))
            self.refresh_led_grid()
            return dict(self.mappings)

    def reset_mappings(self) -> Dict[str, Any]:
        with self._lock:
            self.mappings = save_custom_mappings(DEFAULT_CUSTOM_MAPPINGS, self._mappings_path)
            self.auto_switch = True
            self.refresh_led_grid()
            return dict(self.mappings)

    # ── Core MIDI Message Parser ─────────────────────────────────────────────

    def handle_midi_message(self, raw: bytes) -> Optional[dict]:
        """Parse an incoming Push 3 / Push 2 MIDI packet and emit normalized DAW event."""
        if not raw:
            return None
        b = bytes(raw)
        status = b[0]
        msg_type = status & 0xF0
        channel = status & 0x0F

        with self._lock:
            # Note On / Note Off
            if msg_type in (0x90, 0x80) and len(b) >= 3:
                note = b[1] & 0x7F
                vel = 0 if msg_type == 0x80 else (b[2] & 0x7F)
                pressed = vel > 0

                # 1. Capacitive encoder touch (Notes 0..7)
                if note in ENCODER_TOUCH_NOTES:
                    enc_idx = note
                    self.touched_encoders[enc_idx] = pressed
                    if pressed:
                        self.last_touched_encoder = enc_idx
                        self.last_touch_ts = time.monotonic()
                    elif self.last_touched_encoder == enc_idx:
                        # Pick any other currently held encoder, else None
                        held = [i for i, t in enumerate(self.touched_encoders) if t]
                        self.last_touched_encoder = held[-1] if held else None
                    return self._emit_event("encoder_touch", encoder=enc_idx, touched=pressed)

                # 1b. Capacitive Touch Strip touch sensor (Note 12)
                if note == TOUCH_STRIP_TOUCH_NOTE:
                    self.touch_strip["touched"] = pressed
                    if not pressed and self.touch_strip.get("spring"):
                        self.touch_strip["value"] = 0.0
                        if self.touch_strip["role"] == "tape_speed":
                            for s in self.looper.slots:
                                s.speed = 1.0
                    return self._emit_event(
                        "touch_strip_touch",
                        touched=pressed,
                        role=self.touch_strip["role"],
                        value=self.touch_strip["value"],
                    )

                # 2. 64-pad matrix (Notes 36..99)
                coords = pad_note_to_coords(note)
                if coords is not None:
                    row, col = coords
                    self.pad_pressed[row][col] = pressed
                    return self._handle_pad(row, col, vel, pressed, channel)

                return None

            # Polyphonic Aftertouch (MPE pressure per pad)
            if msg_type == 0xA0 and len(b) >= 3:
                note = b[1] & 0x7F
                pressure = (b[2] & 0x7F) / 127.0
                self.mpe_state["pressure"] = round(pressure, 4)
                if self.mode == "morph":
                    self.morph_state["z"] = round(pressure, 4)
                coords = pad_note_to_coords(note)
                return self._emit_event(
                    "mpe_pressure",
                    note=note,
                    row=coords[0] if coords else None,
                    col=coords[1] if coords else None,
                    pressure=round(pressure, 4),
                    channel=channel,
                )

            # Channel Pressure (MPE per-channel pressure)
            if msg_type == 0xD0 and len(b) >= 2:
                pressure = (b[1] & 0x7F) / 127.0
                self.mpe_state["pressure"] = round(pressure, 4)
                if self.mode == "morph":
                    self.morph_state["z"] = round(pressure, 4)
                return self._emit_event("mpe_pressure", pressure=round(pressure, 4), channel=channel)

            # Pitch Bend: Channel 0 = Push 3 Left Touch Strip Ribbon; Channels 1..15 = MPE per-note glide
            if msg_type == 0xE0 and len(b) >= 3:
                val14 = ((b[2] & 0x7F) << 7) | (b[1] & 0x7F)
                norm = (val14 - 8192) / 8192.0
                if channel == 0:
                    mapped = norm if self.touch_strip["bipolar"] else (norm + 1.0) * 0.5
                    return self.set_touch_strip(mapped, touched=True)
                self.mpe_state["pitch_bend"] = round(norm, 4)
                if self.mode == "morph":
                    self.morph_state["x"] = round(max(0.0, min(1.0, self.morph_state["x"] + norm * 0.08)), 4)
                return self._emit_event("mpe_pitch_bend", value=round(norm, 4), channel=channel)

            # Control Change
            if msg_type == 0xB0 and len(b) >= 3:
                cc = b[1] & 0x7F
                val = b[2] & 0x7F

                # 1. MPE Slide CC 74 on MPE member channels (1..15) takes priority over CC 74 encoder
                if cc == 74 and channel > 0:
                    slide = val / 127.0
                    self.mpe_state["slide"] = round(slide, 4)
                    return self._emit_event("mpe_slide", value=round(slide, 4), channel=channel)

                # 2. 8 Endless Touch Encoders (CC 71..78 on channel 0)
                if cc in ENCODER_CCS and channel == 0:
                    enc_idx = cc - 71
                    steps = decode_relative_encoder(val)
                    if steps == 0:
                        return None
                    sens = float(self.mappings.get("encoder_sensitivity", 1.0))
                    fine = 0.25 if self.shift_held else 1.0
                    delta_norm = steps * 0.015 * sens * fine
                    custom_key = f"{self.mode}:{enc_idx}"
                    custom = (self.mappings.get("encoders") or {}).get(custom_key) or (self.mappings.get("encoders") or {}).get(f"*:{enc_idx}")
                    if self.mode == "looper":
                        self.looper.adjust_level(enc_idx, delta_norm)
                    elif self.mode == "pedalboard" and self.shift_held and enc_idx == 7:
                        return self._emit_event("device_reorder", direction=(1 if steps > 0 else -1), device_idx=self.selected_device_idx)
                    elif self.mode == "review":
                        if enc_idx == 0:
                            amt = max(0, min(100, int(round(self.review_state["amount"] + steps * 2))))
                            self.review_state["amount"] = amt
                            if self.review_state["findings"]:
                                idx_f = max(0, min(len(self.review_state["findings"]) - 1, int(self.review_state["index"])))
                                self.review_state["findings"][idx_f]["amount"] = amt
                            return self._emit_event("review_amount", amount=amt, index=self.review_state["index"])
                        if enc_idx == 1 and self.review_state["findings"]:
                            n_f = len(self.review_state["findings"])
                            self.review_state["index"] = (int(self.review_state["index"]) + (1 if steps > 0 else -1)) % n_f
                            return self._emit_event("review_select", index=self.review_state["index"])
                    elif self.mode == "drummer":
                        keys = ("swing", "humanize", "groove_lock", "velocity", "kick_punch", "hat_groove", "kit_drive")
                        if enc_idx < len(keys):
                            k = keys[enc_idx]
                            hi = 75.0 if k == "swing" else (127.0 if k == "velocity" else 100.0)
                            nv = max(0.0, min(hi, float(self.drummer_state[k]) + delta_norm * hi))
                            self.drummer_state[k] = int(round(nv)) if k == "velocity" else round(nv, 1)
                    return self._emit_event(
                        "encoder_turn",
                        encoder=enc_idx,
                        steps=steps,
                        delta=round(delta_norm, 5),
                        fine=self.shift_held,
                        bank=self.bank,
                        custom=custom,
                    )

                # 3. Upper display buttons (CC 20..27) -> device/slot/mode select
                if cc in UPPER_DISPLAY_BUTTON_CCS and val > 0:
                    idx = cc - 20
                    if self.shift_held and idx < len(PUSH_MODES):
                        self.set_mode(PUSH_MODES[idx], manual=True)
                        return self._emit_event("mode_button", index=idx, target_mode=self.mode)
                    self.selected_device_idx = idx
                    return self._emit_event("upper_button", index=idx)

                # 4. Lower display buttons (CC 102..109) -> track/bypass/mute
                if cc in LOWER_DISPLAY_BUTTON_CCS and val > 0:
                    idx = cc - 102
                    if self.mode == "looper":
                        slot_d = self.looper.toggle_mute(idx)
                        self.refresh_led_grid()
                        return self._emit_event("looper_mute", slot=idx, slot_state=slot_d)
                    self.selected_track_idx = idx
                    return self._emit_event("lower_button", index=idx)

                # 5. Shift key
                if cc == 49:
                    self.shift_held = val > 0
                    return self._emit_event("button", button="shift", pressed=self.shift_held)

                # 6. Mode / Transport / Navigation buttons
                btn_name = BUTTON_CCS.get(cc)
                if btn_name and val > 0:
                    if btn_name == "device":
                        self.set_mode("pedalboard", manual=True)
                    elif btn_name == "mix":
                        self.set_mode("mixer", manual=True)
                    elif btn_name == "session":
                        self.set_mode("session", manual=True)
                    elif btn_name == "note":
                        self.set_mode("mpe", manual=True)
                    elif btn_name == "user":
                        self.set_mode("dj", manual=True)
                    elif btn_name == "repeat":
                        self.set_mode("looper", manual=True)
                    elif btn_name == "layout":
                        if self.mode == "pedalboard":
                            self.pedalboard_state["view"] = "board" if self.pedalboard_state["view"] == "single" else "single"
                            return self._emit_event("pedalboard_view", view=self.pedalboard_state["view"])
                        nxt = PUSH_MODES[(PUSH_MODES.index(self.mode) + 1) % len(PUSH_MODES)]
                        self.set_mode(nxt, manual=True)
                    elif btn_name == "page_left":
                        if self.mode == "pedalboard" and self.shift_held:
                            return self._emit_event("device_reorder", direction=-1, device_idx=self.selected_device_idx)
                        if self.mode == "review" and self.review_state["findings"]:
                            self.review_state["index"] = (int(self.review_state["index"]) - 1) % len(self.review_state["findings"])
                            return self._emit_event("review_select", index=self.review_state["index"])
                        self.bank = max(0, self.bank - 1)
                    elif btn_name == "page_right":
                        if self.mode == "pedalboard" and self.shift_held:
                            return self._emit_event("device_reorder", direction=1, device_idx=self.selected_device_idx)
                        if self.mode == "review" and self.review_state["findings"]:
                            self.review_state["index"] = (int(self.review_state["index"]) + 1) % len(self.review_state["findings"])
                            return self._emit_event("review_select", index=self.review_state["index"])
                        self.bank = min(7, self.bank + 1)
                    elif btn_name == "octave_up":
                        self.mpe_state["octave"] = min(7, int(self.mpe_state["octave"]) + 1)
                    elif btn_name == "octave_down":
                        self.mpe_state["octave"] = max(0, int(self.mpe_state["octave"]) - 1)
                    elif btn_name == "undo" and self.mode == "looper":
                        slot_d = self.looper.undo()
                        self.refresh_led_grid()
                        return self._emit_event("looper_undo", slot_state=slot_d)
                    return self._emit_event("button", button=btn_name, pressed=True, bank=self.bank)

        return None

    def _handle_pad(self, row: int, col: int, vel: int, pressed: bool, channel: int) -> dict:
        # Check custom user pad mapping override first
        pad_key = f"{self.mode}:{row},{col}"
        custom = (self.mappings.get("pads") or {}).get(pad_key)
        if custom:
            return self._emit_event(
                "pad_custom",
                row=row,
                col=col,
                velocity=vel,
                pressed=pressed,
                custom=custom,
            )

        if self.mode == "dj":
            spec = DJ_PAD_LAYOUT.get((row, col))
            if spec:
                fx_id = spec["id"]
                if spec.get("momentary"):
                    if pressed:
                        self.active_dj_fx.add(fx_id)
                    else:
                        self.active_dj_fx.discard(fx_id)
                elif pressed and spec.get("group") == "bank":
                    self.bank = int(spec.get("bank", 0))
                self.refresh_led_grid()
                return self._emit_event(
                    "dj_pad",
                    row=row,
                    col=col,
                    velocity=vel,
                    pressed=pressed,
                    action=fx_id,
                    spec=spec,
                )

        if self.mode == "looper":
            if pressed:
                # Row 7 = Trigger (Rec/Play/Overdub) for slots 0..7
                if row == 7:
                    sd = self.looper.trigger(col)
                    self.refresh_led_grid()
                    return self._emit_event("looper_trigger", slot=col, slot_state=sd)
                # Row 6 = Arm slot 0..7
                if row == 6:
                    sd = self.looper.arm(col)
                    self.refresh_led_grid()
                    return self._emit_event("looper_arm", slot=col, slot_state=sd)
                # Row 5 = Mute toggle slot 0..7
                if row == 5:
                    sd = self.looper.toggle_mute(col)
                    self.refresh_led_grid()
                    return self._emit_event("looper_mute", slot=col, slot_state=sd)
                # Row 4 = Clear slot 0..7
                if row == 4:
                    sd = self.looper.clear(col)
                    self.refresh_led_grid()
                    return self._emit_event("looper_clear", slot=col, slot_state=sd)
                # Row 3 = Bar Length (1, 2, 4, 8, 16) + Quantize + Undo + Stop All
                if row == 3:
                    bar_choices = {0: 1, 1: 2, 2: 4, 3: 8, 4: 16}
                    if col in bar_choices:
                        self.looper.set_bars(bar_choices[col])
                        self.refresh_led_grid()
                        return self._emit_event("looper_bars", bars=bar_choices[col])
                    if col == 5:
                        q_opts = ("Off", "1 Beat", "1 Bar", "2 Bars")
                        self.looper.quantize = q_opts[(q_opts.index(self.looper.quantize) + 1) % len(q_opts)]
                        self.refresh_led_grid()
                        return self._emit_event("looper_quantize", quantize=self.looper.quantize)
                    if col == 6:
                        sd = self.looper.undo()
                        self.refresh_led_grid()
                        return self._emit_event("looper_undo", slot_state=sd)
                    if col == 7:
                        slots = self.looper.stop_all()
                        self.refresh_led_grid()
                        return self._emit_event("looper_stop_all", slots=slots)

        if self.mode == "morph":
            # Full 8x8 continuous MPE X/Y/Z Touch-FX Morph Pad!
            x_norm = round(col / 7.0, 4)
            y_norm = round(row / 7.0, 4)
            z_norm = round(vel / 127.0, 4) if pressed else (self.morph_state["z"] if self.morph_state["latch"] else 0.0)
            if pressed:
                self.morph_state["x"] = x_norm
                self.morph_state["y"] = y_norm
                self.morph_state["z"] = z_norm
                self.morph_state["active"] = True
            elif not self.morph_state["latch"]:
                self.morph_state["active"] = False
                self.morph_state["z"] = 0.0
            self.refresh_led_grid()
            return self._emit_event(
                "morph_xy",
                row=row,
                col=col,
                x=self.morph_state["x"],
                y=self.morph_state["y"],
                z=self.morph_state["z"],
                active=self.morph_state["active"],
                pressed=pressed,
            )

        if self.mode == "review":
            if pressed:
                findings = self.review_state["findings"]
                idx_f = max(0, min(max(0, len(findings) - 1), int(self.review_state["index"])))
                cur = findings[idx_f] if findings else None
                if row >= 5 and col in (0, 1):
                    # A/B Bypass toggle
                    self.review_state["ab_bypass"] = not self.review_state["ab_bypass"]
                    self.refresh_led_grid()
                    return self._emit_event("review_ab", ab_bypass=self.review_state["ab_bypass"])
                if row >= 5 and col in (2, 3, 4) and cur:
                    cur["decision"] = "approved"
                    self.review_state["decisions"][cur["id"]] = "approved"
                    self.refresh_led_grid()
                    return self._emit_event("review_decide", id=cur["id"], decision="approved", index=idx_f)
                if row >= 5 and col in (5, 6, 7) and cur:
                    cur["decision"] = "declined"
                    self.review_state["decisions"][cur["id"]] = "declined"
                    self.refresh_led_grid()
                    return self._emit_event("review_decide", id=cur["id"], decision="declined", index=idx_f)
                if row == 3 and findings:
                    if col < len(findings):
                        self.review_state["index"] = col
                        self.review_state["amount"] = int(findings[col].get("amount", 75))
                        self.refresh_led_grid()
                        return self._emit_event("review_select", index=col)
            return self._emit_event("review_pad", row=row, col=col, pressed=pressed)

        if self.mode == "drummer":
            # Rows 7..6: 16-step Groove Sequencer toggle
            if row in (7, 6) and pressed:
                step_idx = (0 if row == 7 else 8) + col
                cur_val = int(self.drummer_state["steps"][step_idx])
                self.drummer_state["steps"][step_idx] = (cur_val + 1) % 3  # 0=off, 1=hit, 2=accent
                self.refresh_led_grid()
                return self._emit_event("drummer_step", step=step_idx, state=self.drummer_state["steps"][step_idx])
            # Rows 3..0, Cols 0..3: 16 velocity-sensitive Drum Rack pads
            if row < 4 and col < 4:
                pad_i = row * 4 + col
                spec = DRUM_RACK_PADS[pad_i]
                if pressed:
                    self.drummer_state["last_hit"] = spec["label"]
                return self._emit_event(
                    "drummer_hit",
                    drum=spec["id"],
                    label=spec["label"],
                    note=spec["note"],
                    velocity=vel,
                    pressed=pressed,
                )
            # Rows 3..0, Cols 4..7: 16 Smart Chord-Pack pads
            if row < 4 and col >= 4:
                ch_i = row * 4 + (col - 4)
                spec = CHORD_PACK_PADS[ch_i]
                root_midi = 57  # A3 default (synced to song key in Studio)
                notes = [root_midi + iv for iv in spec["intervals"]]
                if pressed:
                    self.drummer_state["last_chord"] = spec["label"]
                return self._emit_event(
                    "drummer_chord",
                    chord=spec["id"],
                    label=spec["label"],
                    notes=notes,
                    velocity=vel,
                    pressed=pressed,
                )

        if self.mode == "mpe" or self.mode == "pedalboard":
            # Isometric 4ths layout (Push standard: +5 semitones per row, +1 per col)
            base = (int(self.mpe_state.get("octave", 3)) + 1) * 12
            midi_note = max(0, min(127, base + row * 5 + col))
            if pressed:
                self.mpe_state["last_note"] = midi_note
                self.mpe_state["velocity"] = vel
            return self._emit_event(
                "pad_note",
                row=row,
                col=col,
                note=midi_note,
                velocity=vel,
                pressed=pressed,
                channel=channel,
            )

        return self._emit_event(
            "pad",
            row=row,
            col=col,
            velocity=vel,
            pressed=pressed,
            channel=channel,
        )

    # ── 8x8 RGB Pad LED Grid Computation ─────────────────────────────────────

    def refresh_led_grid(self) -> List[List[dict]]:
        """Recompute semantic RGB LED colors for all 64 pads based on active mode."""
        grid = [["off"] * 8 for _ in range(8)]
        anim = [[LED_CH_SOLID] * 8 for _ in range(8)]

        if self.mode == "dj":
            for (r, c), spec in DJ_PAD_LAYOUT.items():
                col_name = spec.get("color", "slate")
                if spec["id"] in self.active_dj_fx:
                    grid[r][c] = "white"
                    anim[r][c] = LED_CH_BLINK_FAST
                else:
                    grid[r][c] = col_name

        elif self.mode == "looper":
            for c, s in enumerate(self.looper.slots):
                color, a = s.led_color_and_anim()
                grid[7][c] = color
                anim[7][c] = a
                grid[6][c] = "red" if s.state == "armed" else "dim_white"
                anim[6][c] = LED_CH_PULSE_QUARTER if s.state == "armed" else LED_CH_SOLID
                grid[5][c] = "cobalt" if s.state == "muted" else ("slate" if s.has_audio else "off")
                grid[4][c] = "crimson" if s.has_audio else "off"
            bar_cols = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}
            for b_val, c in bar_cols.items():
                grid[3][c] = "amber" if self.looper.default_bars == b_val else "dim_white"
            grid[3][5] = "cyan"
            grid[3][6] = "yellow"
            grid[3][7] = "crimson"

        elif self.mode == "modular":
            # Rows 7..6: SEQ-16 16-step grid (amber/emerald)
            for c in range(8):
                grid[7][c] = "amber" if (c % 2 == 0) else "dim_white"
                grid[6][c] = "amber" if (c % 4 == 0) else "dim_white"
            # Row 5: 4 Drum triggers (Kick/Snare/Hat/Perc) + 4 Module bank recalls
            for c, col_n in enumerate(("crimson", "amber", "cyan", "emerald", "slate", "slate", "slate", "slate")):
                grid[5][c] = col_n
            # Rows 3..0: 2-octave playable synth pad matrix
            for r in range(4):
                for c in range(8):
                    semi = (r * 5 + c) % 12
                    grid[r][c] = "emerald" if semi == 0 else ("teal" if semi in (2, 3, 5, 7, 8, 10) else "dim_white")

        elif self.mode == "morph":
            # 8x8 continuous gradient heatmap + glowing white crosshair on active X/Y pad!
            mx = int(round(float(self.morph_state["x"]) * 7))
            my = int(round(float(self.morph_state["y"]) * 7))
            for r in range(8):
                for c in range(8):
                    if r == my and c == mx:
                        grid[r][c] = "white"
                        anim[r][c] = LED_CH_BLINK_FAST if self.morph_state["active"] else LED_CH_PULSE_QUARTER
                    elif r == my or c == mx:
                        grid[r][c] = "amber"
                    elif r >= 5:
                        grid[r][c] = "violet" if c >= 4 else "cyan"
                    elif r >= 3:
                        grid[r][c] = "magenta" if c >= 4 else "teal"
                    else:
                        grid[r][c] = "crimson" if c >= 4 else "cobalt"

        elif self.mode == "review":
            # Rows 7..5: A/B Bypass (cols 0..1), APPROVE (cols 2..4 green), DECLINE (cols 5..7 red)
            ab_col = "amber" if self.review_state["ab_bypass"] else "cyan"
            for r in (7, 6, 5):
                for c in (0, 1):
                    grid[r][c] = ab_col
                for c in (2, 3, 4):
                    grid[r][c] = "emerald"
                for c in (5, 6, 7):
                    grid[r][c] = "crimson"
            # Row 3: Finding slots (emerald=approved, crimson=declined, white=selected, cobalt=pending)
            findings = self.review_state["findings"]
            sel_f = int(self.review_state["index"])
            for c, f in enumerate(findings[:8]):
                dec = f.get("decision", "pending")
                if c == sel_f:
                    grid[3][c] = "white"
                    anim[3][c] = LED_CH_PULSE_QUARTER
                elif dec == "approved":
                    grid[3][c] = "emerald"
                elif dec == "declined":
                    grid[3][c] = "crimson"
                else:
                    grid[3][c] = "cobalt"

        elif self.mode == "drummer":
            # Rows 7..6: 16-step Groove Sequencer (amber=hit, crimson=accent, dim_white=off)
            steps = self.drummer_state["steps"]
            for s_i in range(16):
                r = 7 if s_i < 8 else 6
                c = s_i % 8
                v = int(steps[s_i])
                grid[r][c] = "crimson" if v == 2 else ("amber" if v == 1 else "dim_white")
            # Rows 3..0, Cols 0..3: 16 Drum Rack pads
            for i, dp in enumerate(DRUM_RACK_PADS):
                grid[i // 4][i % 4] = dp["color"]
            # Rows 3..0, Cols 4..7: 16 Smart Chord Pack pads
            for i, cp in enumerate(CHORD_PACK_PADS):
                grid[i // 4][4 + (i % 4)] = cp["color"]

        elif self.mode == "mpe":
            # Isometric 4ths in-key highlight (A minor / song scale roots in cobalt, scale tones white)
            scale_degrees = {0, 2, 3, 5, 7, 8, 10}
            for r in range(8):
                for c in range(8):
                    semi = (r * 5 + c) % 12
                    if self.pad_pressed[r][c]:
                        grid[r][c] = "amber"
                    elif semi == 0:
                        grid[r][c] = "cobalt"
                    elif semi in scale_degrees:
                        grid[r][c] = "white"
                    else:
                        grid[r][c] = "off"

        elif self.mode == "mixer":
            # 8 columns = 8 mixer tracks; top rows = meter/select, row 2 = Mute, row 1 = Solo, row 0 = Arm
            track_cols = ("crimson", "amber", "yellow", "emerald", "cyan", "cobalt", "violet", "magenta")
            for c in range(8):
                grid[7][c] = track_cols[c]
                grid[2][c] = "amber"
                grid[1][c] = "cyan"
                grid[0][c] = "crimson"

        elif self.mode == "session":
            # 8x8 Session clip grid
            track_cols = ("crimson", "amber", "yellow", "emerald", "cyan", "cobalt", "violet", "magenta")
            for r in range(8):
                for c in range(8):
                    grid[r][c] = track_cols[c] if r >= 4 else "dim_white"

        else:  # pedalboard
            # Top row = 8 stompbox quick-select / bypass pedals, lower rows = chromatic/scale note pads
            stomp_cols = ("cobalt", "amber", "crimson", "teal", "emerald", "brass", "slate", "violet")
            for c in range(8):
                grid[7][c] = "white" if c == self.selected_device_idx else stomp_cols[c]
                grid[6][c] = "emerald" if c == self.selected_device_idx else "dim_white"
            for r in range(4):
                for c in range(8):
                    semi = (r * 5 + c) % 12
                    grid[r][c] = "cobalt" if semi == 0 else ("dim_white" if semi in (2, 3, 5, 7, 8, 10) else "off")

        self.pad_led_grid = grid
        self.pad_led_anim = anim
        return self.get_led_grid_payload()

    def push_led_grid_to_hardware(self) -> int:
        """Emit MIDI Note On LED messages for all 64 pads."""
        sent = 0
        for r in range(8):
            for c in range(8):
                col_name = self.pad_led_grid[r][c]
                idx = LED_COLOR_INDEX.get(col_name, 0)
                anim = self.pad_led_anim[r][c]
                self.send_midi(build_pad_led_message(r, c, idx, anim))
                sent += 1
        return sent

    def get_led_grid_payload(self) -> List[List[dict]]:
        rows: List[List[dict]] = []
        for r in range(8):
            row_items = []
            for c in range(8):
                cname = self.pad_led_grid[r][c]
                idx = LED_COLOR_INDEX.get(cname, 0)
                rgb = LED_PALETTE_RGB.get(idx, (12, 14, 18))
                label = ""
                if self.mode == "dj" and (r, c) in DJ_PAD_LAYOUT:
                    label = DJ_PAD_LAYOUT[(r, c)]["label"]
                elif self.mode == "looper":
                    if r == 7:
                        label = f"L{c + 1} {self.looper.slots[c].state[:3].upper()}"
                    elif r == 6:
                        label = f"ARM {c + 1}"
                    elif r == 5:
                        label = f"MUTE {c + 1}"
                    elif r == 4:
                        label = f"CLR {c + 1}"
                    elif r == 3:
                        label = ("1 BAR", "2 BAR", "4 BAR", "8 BAR", "16 B", "QUANT", "UNDO", "STOP")[c]
                elif self.mode == "morph":
                    if r == 7 and c == 0:
                        label = "LP+WET"
                    elif r == 7 and c == 7:
                        label = "HP+WET"
                    elif r == 0 and c == 0:
                        label = "LP DRY"
                    elif r == 0 and c == 7:
                        label = "HP DRY"
                    elif r == int(round(float(self.morph_state["y"]) * 7)) and c == int(round(float(self.morph_state["x"]) * 7)):
                        label = "MORPH"
                elif self.mode == "review":
                    if r == 6 and c == 0:
                        label = "A/B"
                    elif r == 6 and c == 3:
                        label = "APPROVE"
                    elif r == 6 and c == 6:
                        label = "DECLINE"
                    elif r == 3 and c < len(self.review_state["findings"]):
                        label = f"FIX {c + 1}"
                elif self.mode == "drummer":
                    if r in (7, 6):
                        label = f"S{(0 if r == 7 else 8) + c + 1}"
                    elif r < 4 and c < 4:
                        label = DRUM_RACK_PADS[r * 4 + c]["label"]
                    elif r < 4 and c >= 4:
                        label = CHORD_PACK_PADS[r * 4 + (c - 4)]["label"]
                row_items.append({
                    "row": r,
                    "col": c,
                    "note": coords_to_pad_note(r, c),
                    "color": cname,
                    "rgb": list(rgb),
                    "anim": self.pad_led_anim[r][c],
                    "pressed": self.pad_pressed[r][c],
                    "label": label,
                })
            rows.append(row_items)
        return rows

    def status(self) -> dict:
        with self._lock:
            return {
                "mode": self.mode,
                "modes": list(PUSH_MODES),
                "auto_switch": self.auto_switch,
                "bank": self.bank,
                "selected_device_idx": self.selected_device_idx,
                "selected_track_idx": self.selected_track_idx,
                "shift_held": self.shift_held,
                "touched_encoders": list(self.touched_encoders),
                "last_touched_encoder": self.last_touched_encoder,
                "active_dj_fx": sorted(self.active_dj_fx),
                "mpe": dict(self.mpe_state),
                "looper": self.looper.to_dict(),
                "pedalboard": dict(self.pedalboard_state),
                "morph": dict(self.morph_state),
                "touch_strip": dict(self.touch_strip),
                "review": {
                    "index": self.review_state["index"],
                    "amount": self.review_state["amount"],
                    "ab_bypass": self.review_state["ab_bypass"],
                    "decisions": dict(self.review_state["decisions"]),
                    "findings": list(self.review_state["findings"]),
                },
                "drummer": {
                    **self.drummer_state,
                    "steps": list(self.drummer_state["steps"]),
                },
                "midi_in": self._connected_in,
                "midi_out": self._connected_out,
                "mappings": dict(self.mappings),
                "led_grid": self.get_led_grid_payload(),
                "event_seq": self._event_seq,
            }
