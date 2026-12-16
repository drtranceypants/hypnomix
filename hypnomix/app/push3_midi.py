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
import math
import os
import platform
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
ENCODER_JOG_CC = 80
ENCODER_PRESET_CC = 70  # Real Ableton Push 3 left-side / browse scroll encoder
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

# Named Push 3 / Push 2 Control Buttons (Full Ableton Live Parity)
BUTTON_CCS: Dict[int, str] = {
    3: "tap_tempo",
    9: "metronome",
    28: "master",
    29: "stop_clip",
    30: "setup",
    31: "layout",
    35: "convert",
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
    68: "capture",
    69: "lock",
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

BUTTON_NAME_TO_CC: Dict[str, int] = {name: cc for cc, name in BUTTON_CCS.items()}

# Rainbow palette used in Visualizer mode (8 columns)
RAINBOW_PALETTE: Tuple[str, ...] = (
    "crimson",
    "orange",
    "yellow",
    "lime",
    "emerald",
    "cyan",
    "cobalt",
    "violet",
)

# Standard 8-knob external USB/TRS MIDI controller CC banks
EXTERNAL_KNOB_BANKS: Tuple[Tuple[int, int, str], ...] = (
    (1, 8, "cc_1_8"),
    (16, 23, "cc_16_23"),
    (21, 28, "cc_21_28"),
    (71, 78, "cc_71_78"),
    (14, 21, "cc_14_21"),
)

# Pedalboard, Looper, Layout & External Option enumerations
PEDALBOARD_VIEWS: Tuple[str, ...] = ("single", "board", "closeup")
LOOPER_INPUT_SOURCES: Tuple[str, ...] = (
    "drums",
    "synth",
    "input_1",
    "input_2",
    "stereo_1_2",
    "daw_bus",
    "all",
)
LOOPER_CYCLE_ORDERS: Tuple[str, ...] = ("rec_play_overdub", "rec_overdub_play")
LOOPER_TIMING_MODES: Tuple[str, ...] = ("grid", "freeform")
EXTERNAL_MODES: Tuple[str, ...] = ("auto", "learn", "off")
LOOPER_HOLD_CLEAR_SEC: float = 0.65
LOOPER_DOUBLE_TAP_SEC: float = 0.32
DRUM_HOLD_EDIT_SEC: float = 1.20
DRUM_RETRIGGER_DEBOUNCE_SEC: float = 0.032

# Push 3 Layout Switcher (all 13 playable hardware layouts)
PUSH_LAYOUTS: Tuple[str, ...] = (
    "looper_drums",
    "looper_synth",
    "looper_pure",
    "session",
    "mpe_synth",
    "pedalboard",
    "dj",
    "modular",
    "mixer",
    "visualizer",
    "review",
    "drummer",
    "morph",
)
LOOPER_SUBLAYOUTS: Tuple[str, ...] = ("drums", "synth", "pure")

# Looper Mode lower 3 rows (rows 0, 1, 2 = 24 pads): Live Playable 24-Pad MPE Drum Kit
LOOPER_MPE_DRUM_PADS: Dict[Tuple[int, int], Dict[str, Any]] = {
    # Row 0 (bottom — 8 Kicks, crimson/red/orange/amber palette matching mpe_drums.js 1:1)
    (0, 0): {"drum": "kick_808",      "label": "808 SUB",  "note": 36, "group": "kick",  "color": "crimson"},
    (0, 1): {"drum": "kick_punch",    "label": "PUNCH BD", "note": 35, "group": "kick",  "color": "crimson"},
    (0, 2): {"drum": "kick_909",      "label": "909 KICK", "note": 36, "group": "kick",  "color": "red"},
    (0, 3): {"drum": "kick_acoustic", "label": "ACOUSTIC", "note": 36, "group": "kick",  "color": "orange"},
    (0, 4): {"drum": "kick_dist",     "label": "DIST BD",  "note": 35, "group": "kick",  "color": "crimson"},
    (0, 5): {"drum": "kick_sub",      "label": "SUB THMP", "note": 35, "group": "kick",  "color": "red"},
    (0, 6): {"drum": "kick_lofi",     "label": "LO-FI BD", "note": 36, "group": "kick",  "color": "amber"},
    (0, 7): {"drum": "kick_tech",     "label": "TECH BD",  "note": 36, "group": "kick",  "color": "orange"},
    # Row 1 (middle — 8 Snares/Claps/Rims, amber/orange/yellow/brass/magenta/pink palette matching mpe_drums.js 1:1)
    (1, 0): {"drum": "snare_crisp",   "label": "CRISP SN", "note": 38, "group": "snare", "color": "amber"},
    (1, 1): {"drum": "snare_909",     "label": "909 SNR",  "note": 40, "group": "snare", "color": "amber"},
    (1, 2): {"drum": "clap_fat",      "label": "FAT CLAP", "note": 39, "group": "snare", "color": "orange"},
    (1, 3): {"drum": "rimshot",       "label": "RIMSHOT",  "note": 37, "group": "snare", "color": "yellow"},
    (1, 4): {"drum": "sidestick",     "label": "SIDESTK",  "note": 37, "group": "snare", "color": "brass"},
    (1, 5): {"drum": "snare_trap",    "label": "TRAP SNR", "note": 38, "group": "snare", "color": "magenta"},
    (1, 6): {"drum": "snare_lofi",    "label": "LOFI SNR", "note": 40, "group": "snare", "color": "amber"},
    (1, 7): {"drum": "noise_snap",    "label": "SNAP",     "note": 39, "group": "snare", "color": "pink"},
    # Row 2 (top drum row — 8 Clicks/Hats/Accessories, cyan/teal/white/emerald/lime/cobalt/violet/yellow matching mpe_drums.js 1:1)
    (2, 0): {"drum": "hat_closed",    "label": "CL HAT",   "note": 42, "group": "hat",   "color": "cyan"},
    (2, 1): {"drum": "hat_open",      "label": "OP HAT",   "note": 46, "group": "hat",   "color": "teal"},
    (2, 2): {"drum": "micro_click",   "label": "CLICK",    "note": 44, "group": "perc",  "color": "white"},
    (2, 3): {"drum": "shaker",        "label": "SHAKER",   "note": 70, "group": "perc",  "color": "emerald"},
    (2, 4): {"drum": "tambourine",    "label": "TAMB",     "note": 54, "group": "perc",  "color": "lime"},
    (2, 5): {"drum": "woodblock",     "label": "WOODBLK",  "note": 76, "group": "perc",  "color": "cobalt"},
    (2, 6): {"drum": "cowbell",       "label": "COWBELL",  "note": 56, "group": "perc",  "color": "violet"},
    (2, 7): {"drum": "crash_ride",    "label": "CRASH",    "note": 49, "group": "cym",   "color": "yellow"},
}
LOOPER_DRUM_KIT_PADS = LOOPER_MPE_DRUM_PADS
LOOPER_MPE_DRUM_BY_ID: Dict[str, Tuple[int, int, Dict[str, Any]]] = {
    spec["drum"]: (rc[0], rc[1], spec) for rc, spec in LOOPER_MPE_DRUM_PADS.items()
}

# Click-and-Hold Drum Pad Sound Editor: 3 pages x 8 Ableton Drum Buss + HypnoMix knobs
DRUM_EDITOR_PAGES: Tuple[Dict[str, Any], ...] = (
    {
        "page": 0,
        "name": "TONE & ENV",
        "params": (
            {"id": "tune",        "label": "TUNE",     "min": -24.0, "max": 24.0,    "default": 0.0,     "unit": "st"},
            {"id": "decay",       "label": "DECAY",    "min": 20.0,  "max": 2000.0,  "default": 320.0,   "unit": "ms"},
            {"id": "punch",       "label": "PUNCH",    "min": 0.0,   "max": 100.0,   "default": 55.0,    "unit": "%"},
            {"id": "filter_freq", "label": "FILT FRQ", "min": 80.0,  "max": 18000.0, "default": 12000.0, "unit": "Hz"},
            {"id": "filter_res",  "label": "FILT RES", "min": 0.0,   "max": 100.0,   "default": 12.0,    "unit": "%"},
            {"id": "drive",       "label": "DRIVE",    "min": 0.0,   "max": 100.0,   "default": 18.0,    "unit": "%"},
            {"id": "tone",        "label": "TONE",     "min": -100.0,"max": 100.0,   "default": 0.0,     "unit": "%"},
            {"id": "level",       "label": "LEVEL",    "min": 0.0,   "max": 125.0,   "default": 100.0,   "unit": "%"},
        ),
    },
    {
        "page": 1,
        "name": "DRUM BUSS & FX",
        "params": (
            {"id": "boom",        "label": "BOOM",     "min": 0.0,   "max": 100.0,   "default": 20.0,    "unit": "%"},
            {"id": "damp",        "label": "DAMP",     "min": 0.0,   "max": 100.0,   "default": 15.0,    "unit": "%"},
            {"id": "snap",        "label": "SNAP",     "min": 0.0,   "max": 100.0,   "default": 30.0,    "unit": "%"},
            {"id": "pitch_env",   "label": "PITCH ENV","min": 0.0,   "max": 100.0,   "default": 25.0,    "unit": "%"},
            {"id": "crush",       "label": "CRUSH",    "min": 0.0,   "max": 100.0,   "default": 0.0,     "unit": "%"},
            {"id": "reverb_send", "label": "REVERB",   "min": 0.0,   "max": 100.0,   "default": 10.0,    "unit": "%"},
            {"id": "delay_send",  "label": "DELAY",    "min": 0.0,   "max": 100.0,   "default": 0.0,     "unit": "%"},
            {"id": "pan",         "label": "PAN",      "min": -100.0,"max": 100.0,   "default": 0.0,     "unit": "%"},
        ),
    },
    {
        "page": 2,
        "name": "MPE & HYPNOMIX",
        "params": (
            {"id": "mpe_pitch",   "label": "MPE PTCH", "min": 0.0,   "max": 24.0,    "default": 2.0,     "unit": "st"},
            {"id": "mpe_timbre",  "label": "MPE TIMB", "min": 0.0,   "max": 100.0,   "default": 60.0,    "unit": "%"},
            {"id": "mpe_press",   "label": "MPE PRES", "min": 0.0,   "max": 100.0,   "default": 65.0,    "unit": "%"},
            {"id": "vel_sens",    "label": "VEL SENS", "min": 0.0,   "max": 100.0,   "default": 85.0,    "unit": "%"},
            {"id": "choke",       "label": "CHOKE",    "min": 0,     "max": 3,       "default": 0,       "unit": "",  "integer": True},
            {"id": "width",       "label": "WIDTH",    "min": 0.0,   "max": 100.0,   "default": 50.0,    "unit": "%"},
            {"id": "hypno_morph", "label": "HYPNO",    "min": 0.0,   "max": 100.0,   "default": 0.0,     "unit": "%"},
            {"id": "reset",       "label": "RESET",    "min": 0,     "max": 1,       "default": 0,       "unit": "",  "integer": True},
        ),
    },
)

DRUM_EDITOR_PARAM_SPEC: Dict[str, Dict[str, Any]] = {
    p["id"]: p for pg in DRUM_EDITOR_PAGES for p in pg["params"]
}
DRUM_EDITOR_DEFAULTS: Dict[str, Any] = {
    pid: spec["default"] for pid, spec in DRUM_EDITOR_PARAM_SPEC.items()
}

# Drum Kit Preset Catalog (10 studio kits: MPE + Classic Non-MPE)
DRUM_KIT_CATALOG: Tuple[Dict[str, Any], ...] = (
    {"id": "modern_club",        "name": "Modern Club",                "mpe": True},
    {"id": "trap_808",           "name": "Trap 808",                   "mpe": True},
    {"id": "organic_lofi",       "name": "Organic Lo-Fi",              "mpe": True},
    {"id": "industrial_tech",    "name": "Industrial Tech",            "mpe": True},
    {"id": "classic_909_trance", "name": "Classic 909 Trance [Classic]","mpe": False},
    {"id": "classic_808_electro","name": "Classic 808 Electro [Classic]","mpe": False},
    {"id": "deep_house_groove",  "name": "Deep House Groove [Classic]", "mpe": False},
    {"id": "liquid_dnb_break",   "name": "Liquid DnB Break",           "mpe": True},
    {"id": "psytrance_punch",    "name": "Psytrance Punch [Classic]",  "mpe": False},
    {"id": "synthwave_linn",     "name": "Synthwave Linn [Classic]",   "mpe": False},
)

# Synth Patch Catalog (40 studio patches across 4 categories: 20 MPE + 20 Classic Non-MPE)
SYNTH_PATCH_CATALOG: Dict[str, Tuple[Dict[str, Any], ...]] = {
    "bass": (
        {"id": "sub_808_glide",      "name": "Sub 808 Glide",               "mpe": True},
        {"id": "reese_neuro",        "name": "Reese Neuro",                 "mpe": True},
        {"id": "acid_squelch",       "name": "Acid Squelch",                "mpe": True},
        {"id": "fm_pluck_bass",      "name": "FM Pluck Bass",               "mpe": True},
        {"id": "warm_analog_bass",   "name": "Warm Analog Bass",            "mpe": True},
        {"id": "moog_sub_punch",     "name": "Moog Sub Punch [Classic]",    "mpe": False},
        {"id": "house_organ_bass",   "name": "House Organ Bass [Classic]",  "mpe": False},
        {"id": "trance_rolling_saw", "name": "Trance Rolling Saw [Classic]","mpe": False},
        {"id": "juno_106_bass",      "name": "Juno 106 Bass [Classic]",     "mpe": False},
        {"id": "donk_fm_bass",       "name": "Donk FM Club Bass [Classic]", "mpe": False},
    ),
    "lead": (
        {"id": "silk_saw_lead",      "name": "Silk Saw Lead",               "mpe": True},
        {"id": "hyper_supersaw",     "name": "Hyper Supersaw",              "mpe": True},
        {"id": "expressive_brass",   "name": "Expressive Brass",            "mpe": True},
        {"id": "liquid_acid_lead",   "name": "Liquid Acid Lead",            "mpe": True},
        {"id": "vocal_formant_lead", "name": "Vocal Formant Lead",          "mpe": True},
        {"id": "trance_anthem_pluck","name": "Trance Anthem Pluck [Classic]","mpe": False},
        {"id": "festival_bigroom_saw","name": "Festival Bigroom Saw [Classic]","mpe": False},
        {"id": "retro_chiptune_lead","name": "Retro 8-Bit Chiptune [Classic]","mpe": False},
        {"id": "classic_mono_square","name": "Classic Mono Square [Classic]","mpe": False},
        {"id": "acid_arp_stab",      "name": "Acid Arp Stab [Classic]",     "mpe": False},
    ),
    "pad": (
        {"id": "nebula_shimmer",     "name": "Nebula Shimmer",              "mpe": True},
        {"id": "tape_drift_pad",     "name": "Tape Drift Pad",              "mpe": True},
        {"id": "glass_choir",        "name": "Glass Choir",                 "mpe": True},
        {"id": "hypno_drone",        "name": "Hypno Drone",                 "mpe": True},
        {"id": "arctic_subcloud",    "name": "Arctic Subcloud",             "mpe": True},
        {"id": "juno_warm_strings",  "name": "Juno Warm Strings [Classic]", "mpe": False},
        {"id": "trance_gate_pad",    "name": "Trance Gate Pad [Classic]",   "mpe": False},
        {"id": "euphoric_air_pad",   "name": "Euphoric Air Pad [Classic]",  "mpe": False},
        {"id": "dark_techno_texture","name": "Dark Techno Texture [Classic]","mpe": False},
        {"id": "subliminal_fifths",  "name": "Subliminal Fifths [Classic]", "mpe": False},
    ),
    "strings_keys": (
        {"id": "cinematic_strings",  "name": "Cinematic Strings",           "mpe": True},
        {"id": "chamber_cello",      "name": "Chamber Cello",               "mpe": True},
        {"id": "warm_rhodes",        "name": "Warm Rhodes",                 "mpe": True},
        {"id": "felt_lofi_piano",    "name": "Felt Lo-Fi Piano",            "mpe": True},
        {"id": "crystal_harp",       "name": "Crystal Harp",                "mpe": True},
        {"id": "house_m1_piano",     "name": "House M1 Piano [Classic]",    "mpe": False},
        {"id": "fm_epiano",          "name": "FM Tine Electric Piano [Classic]","mpe": False},
        {"id": "classic_clavinet",   "name": "Classic Clavinet [Classic]",  "mpe": False},
        {"id": "church_pipe_organ",  "name": "Church Pipe Organ [Classic]", "mpe": False},
        {"id": "staccato_strings",   "name": "Staccato Strings [Classic]",  "mpe": False},
    ),
}
SYNTH_CATEGORY_COLORS: Dict[str, str] = {
    "bass": "violet",
    "lead": "cyan",
    "pad": "cobalt",
    "strings_keys": "emerald",
}
SYNTH_CATEGORY_SHORT: Dict[str, str] = {
    "bass": "BASS",
    "lead": "LEAD",
    "pad": "PAD",
    "strings_keys": "STR/KEY",
}
SYNTH_PATCH_BY_ID: Dict[str, Tuple[str, int, Dict[str, str]]] = {
    p["id"]: (cat, idx, p)
    for cat, patches in SYNTH_PATCH_CATALOG.items()
    for idx, p in enumerate(patches)
}

NOTE_NAME_TO_SEMITONE: Dict[str, int] = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3,
    "E": 4, "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8,
    "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}
_NOTE_NAMES_SHARP: Tuple[str, ...] = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
SCALE_INTERVALS: Dict[str, Tuple[int, ...]] = {
    "minor": (0, 2, 3, 5, 7, 8, 10),
    "major": (0, 2, 4, 5, 7, 9, 11),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "lydian": (0, 2, 4, 6, 7, 9, 11),
    "mixolydian": (0, 2, 4, 5, 7, 9, 10),
    "harmonic_minor": (0, 2, 3, 5, 7, 8, 11),
    "melodic_minor": (0, 2, 3, 5, 7, 9, 11),
    "pentatonic_minor": (0, 3, 5, 7, 10),
    "pentatonic_major": (0, 2, 4, 7, 9),
    "blues": (0, 3, 5, 6, 7, 10),
    "chromatic": (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11),
}


def midi_note_to_name(midi_note: int) -> str:
    n = max(0, min(127, int(midi_note)))
    return f"{_NOTE_NAMES_SHARP[n % 12]}{(n // 12) - 1}"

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

# 11 Context-Aware Push 3 Modes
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
    "visualizer",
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
    "visualizer": "visualizer",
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
    "visualizer": {"role": "viz_hue",       "label": "RAINBOW HUE",  "bipolar": False, "spring": False},
}

TOUCH_STRIP_ROLE_CONFIG: Dict[str, Dict[str, Any]] = {
    cfg["role"]: dict(cfg) for cfg in TOUCH_STRIP_MODE_MAP.values()
}

TOUCH_STRIP_OVERRIDES: Tuple[str, ...] = (
    "auto",
    "master_filter",
    "crossfader",
    "fx_morph_z",
    "tape_speed",
    "mod_wheel",
    "repeat_swing",
    "pitch_bend",
    "review_amount",
    "master_vol",
    "scene_xfade",
    "viz_hue",
)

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


# ── Multi-Slot Hardware Looper Engine (8..32 Slots + Per-Track Smart FX + Master DJ FX) ──

LOOPER_TRACK_FX_SPECS: Tuple[dict, ...] = (
    {"id": "smart_eq",     "label": "SMART EQ",  "min": -1.0, "max": 1.0, "default": 0.0, "bipolar": True},
    {"id": "smart_comp",   "label": "SMART CMP", "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "drive",        "label": "DRIVE",     "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "filter",       "label": "FILTER",    "min": -1.0, "max": 1.0, "default": 0.0, "bipolar": True},
    {"id": "width",        "label": "WIDTH",     "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "smart_delay",  "label": "SMART DLY", "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "smart_reverb", "label": "SMART REV", "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "pump",         "label": "PUMP",      "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
)

LOOPER_MASTER_FX_SPECS: Tuple[dict, ...] = (
    {"id": "filter",  "label": "FILTER", "min": -1.0, "max": 1.0, "default": 0.0, "bipolar": True},
    {"id": "reverb",  "label": "REVERB", "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "delay",   "label": "DELAY",  "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "pump",    "label": "PUMP",   "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "trance",  "label": "TRANCE", "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "drive",   "label": "DRIVE",  "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "crush",   "label": "LO-FI",  "min": 0.0,  "max": 1.0, "default": 0.0, "bipolar": False},
    {"id": "width",   "label": "WIDTH",  "min": -1.0, "max": 1.0, "default": 0.0, "bipolar": True},
)


def _default_track_fx() -> Dict[str, float]:
    return {sp["id"]: float(sp["default"]) for sp in LOOPER_TRACK_FX_SPECS}


def _default_master_fx() -> Dict[str, float]:
    return {sp["id"]: float(sp["default"]) for sp in LOOPER_MASTER_FX_SPECS}


@dataclass
class LooperSlot:
    slot: int
    name: str
    state: str = "empty"        # empty | armed | recording | overdubbing | playing | muted | stopped
    bars: int = 4
    multiplier: int = 1         # freeform integer multiple of master_duration_s (1x, 2x, 3x, 4x...)
    duration_s: Optional[float] = None
    phase: float = 0.0          # 0.0 .. 1.0 around the loop ring
    level: float = 0.85         # 0.0 .. 1.0
    feedback: float = 0.90      # 0.0 .. 1.0
    filter: float = 0.50        # 0.0 (LP) .. 0.5 (flat) .. 1.0 (HP)
    speed: float = 1.0          # 0.5, 1.0, 2.0
    layers: int = 0
    has_audio: bool = False
    input_source: Optional[str] = None  # optional per-slot override (drums|synth|input_1|input_2|stereo_1_2|daw_bus|all)
    source_label: Optional[str] = None  # e.g. "DRUMS", "BASS: Sub 808 Glide", "IN 1"
    reverse: bool = False
    fx: Dict[str, float] = field(default_factory=_default_track_fx)
    fx_bypass: bool = False
    rec_start_ts: Optional[float] = field(default=None, repr=False)
    undo_stack: List[dict] = field(default_factory=list, repr=False)

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "bars": self.bars,
            "multiplier": self.multiplier,
            "duration_s": self.duration_s,
            "layers": self.layers,
            "has_audio": self.has_audio,
            "level": self.level,
            "feedback": self.feedback,
            "input_source": self.input_source,
            "source_label": self.source_label,
            "reverse": self.reverse,
            "fx": dict(self.fx),
            "fx_bypass": self.fx_bypass,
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
            "multiplier": self.multiplier,
            "duration_s": round(self.duration_s, 4) if self.duration_s is not None else None,
            "phase": round(self.phase, 4),
            "level": round(self.level, 3),
            "feedback": round(self.feedback, 3),
            "filter": round(self.filter, 3),
            "speed": self.speed,
            "layers": self.layers,
            "has_audio": self.has_audio,
            "input_source": self.input_source,
            "source_label": self.source_label,
            "reverse": self.reverse,
            "fx": {k: round(float(v), 3) for k, v in self.fx.items()},
            "fx_bypass": bool(self.fx_bypass),
            "can_undo": len(self.undo_stack) > 0,
            "led_color": color,
            "led_anim": anim,
        }


class PushLooperEngine:
    """8-slot Ditto/Boss-style hardware Looper engine supporting Grid BPM & Freeform Master-Loop timing."""

    DEFAULT_NAMES = (
        "LOOP 1", "LOOP 2", "LOOP 3", "LOOP 4",
        "LOOP 5", "LOOP 6", "LOOP 7", "LOOP 8",
    )

    MAX_SLOTS = 32

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._event_cond = threading.Condition(self._lock)
        self.slots: List[LooperSlot] = [
            LooperSlot(slot=i, name=self.DEFAULT_NAMES[i]) for i in range(8)
        ]
        self.slot_offset: int = 0
        self.selected_slot: int = 0
        self._last_undo_slot: Optional[int] = None
        self._clear_all_undo_stack: List[dict] = []
        self.default_bars: int = 4
        self.default_multiplier: int = 1
        self.quantize: str = "1 Bar"   # Off | 1 Beat | 1 Bar | 2 Bars
        self.tempo: float = 120.0
        self.timing_mode: str = "grid"              # grid | freeform
        self.master_duration_s: Optional[float] = None
        self.freeform_bpm: Optional[float] = None
        self._master_slot: Optional[int] = None
        self._master_origin_ts: Optional[float] = None
        self.input_source: str = "drums"            # drums | synth | input_1 | input_2 | stereo_1_2 | all | daw_bus
        self.cycle_order: str = "rec_play_overdub"  # rec_play_overdub | rec_overdub_play
        self.input_gain: float = 1.0                # 0.0 .. 2.0
        self.monitor_input: bool = True
        self.fx_mode: str = "none"                  # none | track | master
        self.master_fx: Dict[str, float] = _default_master_fx()
        self.master_fx_bypass: bool = False
        self.running_since: float = time.monotonic()

    @staticmethod
    def estimate_freeform_bpm(duration_s: float) -> float:
        """Auto-estimate implied musical BPM (~70..165 BPM) from a freeform master loop length."""
        if duration_s <= 0.05:
            return 120.0
        best_bpm = 120.0
        best_err = float("inf")
        for beats in (1, 2, 4, 8, 16, 32, 64):
            bpm = (beats / duration_s) * 60.0
            if 70.0 <= bpm <= 165.0:
                err = abs(bpm - 118.0)
                if err < best_err:
                    best_err = err
                    best_bpm = bpm
        if best_err == float("inf"):
            bpm = (4.0 / duration_s) * 60.0
            while bpm < 75.0:
                bpm *= 2.0
            while bpm > 150.0:
                bpm *= 0.5
            best_bpm = bpm
        return round(best_bpm, 2)

    def _reset_freeform_if_empty(self) -> None:
        if not any(sl.has_audio for sl in self.slots):
            self.master_duration_s = None
            self.freeform_bpm = None
            self._master_slot = None
            self._master_origin_ts = None

    def _push_undo(self, s: LooperSlot) -> None:
        s.undo_stack.append(s.snapshot())
        if len(s.undo_stack) > 16:
            s.undo_stack.pop(0)
        self._last_undo_slot = s.slot

    def _slot(self, slot_idx: int) -> LooperSlot:
        idx = max(0, min(len(self.slots) - 1, int(slot_idx)))
        return self.slots[idx]

    def visible_slot_index(self, col: int) -> int:
        c = max(0, min(7, int(col)))
        return max(0, min(len(self.slots) - 1, self.slot_offset + c))

    def page_right(self, *, input_source: str = "input_1", source_label: str = "IN 1") -> dict:
        """Reveal one more loop track at a time (up to 32), defaulting new tracks to live audio input."""
        with self._lock:
            created = False
            if self.slot_offset + 8 >= len(self.slots) and len(self.slots) < self.MAX_SLOTS:
                new_idx = len(self.slots)
                new_slot = LooperSlot(
                    slot=new_idx,
                    name=f"LOOP {new_idx + 1}",
                    bars=self.default_bars,
                    input_source=input_source,
                    source_label=source_label,
                )
                self.slots.append(new_slot)
                created = True
            max_off = max(0, len(self.slots) - 8)
            self.slot_offset = min(max_off, self.slot_offset + 1)
            self.selected_slot = min(len(self.slots) - 1, self.slot_offset + 7)
            return {
                "slot_offset": self.slot_offset,
                "slot_count": len(self.slots),
                "selected_slot": self.selected_slot,
                "created": created,
                "new_slot": self.slots[self.selected_slot].to_dict(),
            }

    def page_left(self) -> dict:
        """Slide the 8-track hardware window back left by one track."""
        with self._lock:
            self.slot_offset = max(0, self.slot_offset - 1)
            if self.selected_slot > self.slot_offset + 7:
                self.selected_slot = self.slot_offset + 7
            return {
                "slot_offset": self.slot_offset,
                "slot_count": len(self.slots),
                "selected_slot": self.selected_slot,
                "created": False,
            }

    def trigger(self, slot_idx: int, *, now: Optional[float] = None) -> dict:
        """One-button Ditto/Boss pad cycle respecting cycle_order & grid/freeform timing."""
        t_now = time.monotonic() if now is None else float(now)
        with self._lock:
            s = self._slot(slot_idx)
            self.selected_slot = s.slot
            self._push_undo(s)
            if s.state == "empty":
                s.state = "recording"
                s.bars = self.default_bars
                s.multiplier = 1 if self.master_duration_s is None else max(1, int(self.default_multiplier))
                s.phase = 0.0
                s.has_audio = True
                s.layers = 1
                s.rec_start_ts = t_now
            elif s.state == "armed":
                s.state = "recording"
                s.phase = 0.0
                s.has_audio = True
                s.layers = max(1, s.layers)
                s.rec_start_ts = t_now
            elif s.state == "recording":
                if self.timing_mode == "freeform":
                    elapsed = max(0.05, t_now - (s.rec_start_ts if s.rec_start_ts is not None else t_now))
                    if self.master_duration_s is None:
                        self.master_duration_s = round(elapsed, 4)
                        self.freeform_bpm = self.estimate_freeform_bpm(self.master_duration_s)
                        self._master_slot = s.slot
                        self._master_origin_ts = t_now
                        s.multiplier = 1
                        s.duration_s = self.master_duration_s
                    else:
                        if elapsed >= self.master_duration_s * 0.5:
                            mult = max(1, int(round(elapsed / self.master_duration_s)))
                        else:
                            mult = max(1, int(self.default_multiplier))
                        s.multiplier = mult
                        s.duration_s = round(self.master_duration_s * mult, 4)
                s.rec_start_ts = None
                if self.cycle_order == "rec_overdub_play":
                    s.state = "overdubbing"
                    s.layers += 1
                else:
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
                    s.rec_start_ts = t_now
            return s.to_dict()

    def stop_slot(self, slot_idx: int, *, restore_layers: Optional[int] = None) -> dict:
        """Stop a single loop slot while keeping its recorded audio (Ditto/Boss double-tap Stop)."""
        with self._lock:
            s = self._slot(slot_idx)
            self.selected_slot = s.slot
            self._push_undo(s)
            if restore_layers is not None and restore_layers > 0:
                s.layers = int(restore_layers)
            s.rec_start_ts = None
            if s.has_audio:
                s.state = "stopped"
            else:
                s.state = "empty"
            return s.to_dict()

    def hold_clear(self, slot_idx: int) -> dict:
        """Clear/delete a loop slot via Ditto/Boss press-and-hold (>= 0.65s)."""
        return self.clear(slot_idx)

    def set_timing_mode(self, mode: str) -> dict:
        m = str(mode or "").strip().lower()
        if m not in LOOPER_TIMING_MODES:
            raise ValueError(f"Invalid looper timing_mode '{mode}'. Valid: {', '.join(LOOPER_TIMING_MODES)}")
        with self._lock:
            self.timing_mode = m
            return self.to_dict()

    def set_multiplier(self, multiplier: int, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            mult = max(1, min(16, int(multiplier)))
            self.default_multiplier = mult
            if slot_idx is not None:
                s = self._slot(slot_idx)
                s.multiplier = mult
                if self.master_duration_s is not None:
                    s.duration_s = round(self.master_duration_s * mult, 4)
                return s.to_dict()
            return self.to_dict()

    def set_input_source(
        self,
        source: str,
        slot_idx: Optional[int] = None,
        *,
        source_label: Optional[str] = None,
    ) -> dict:
        src = str(source or "").strip().lower()
        if src not in LOOPER_INPUT_SOURCES:
            raise ValueError(f"Invalid looper input_source '{source}'. Valid: {', '.join(LOOPER_INPUT_SOURCES)}")
        default_labels = {
            "drums": "DRUMS",
            "synth": "SYNTH",
            "input_1": "IN 1",
            "input_2": "IN 2",
            "stereo_1_2": "ST 1+2",
            "daw_bus": "DAW BUS",
            "all": "ALL",
        }
        with self._lock:
            if slot_idx is not None:
                s = self._slot(slot_idx)
                s.input_source = src
                s.source_label = source_label if source_label is not None else default_labels.get(src, src.upper())
                return s.to_dict()
            self.input_source = src
            return self.to_dict()

    def apply_live_rig(self) -> List[dict]:
        """Preset 8-slot live performance rig: L1-L2 drums, L3-L4 synth, L5 IN1, L6 IN2, L7 ST1+2, L8 ALL."""
        rig = (
            ("drums", "DRUMS"),
            ("drums", "DRUMS"),
            ("synth", "SYNTH"),
            ("synth", "SYNTH"),
            ("input_1", "IN 1"),
            ("input_2", "IN 2"),
            ("stereo_1_2", "ST 1+2"),
            ("all", "ALL"),
        )
        with self._lock:
            for idx, (src, lbl) in enumerate(rig):
                self.slots[idx].input_source = src
                self.slots[idx].source_label = lbl
            return [s.to_dict() for s in self.slots]

    def set_cycle_order(self, order: str) -> dict:
        o = str(order or "").strip().lower()
        if o not in LOOPER_CYCLE_ORDERS:
            raise ValueError(f"Invalid looper cycle_order '{order}'. Valid: {', '.join(LOOPER_CYCLE_ORDERS)}")
        with self._lock:
            self.cycle_order = o
            return self.to_dict()

    def set_input_gain(self, gain: float) -> dict:
        with self._lock:
            self.input_gain = round(max(0.0, min(2.0, float(gain))), 3)
            return self.to_dict()

    def set_monitor_input(self, monitor: bool) -> dict:
        with self._lock:
            self.monitor_input = bool(monitor)
            return self.to_dict()

    def toggle_reverse(self, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            s = self._slot(self.selected_slot if slot_idx is None else slot_idx)
            self.selected_slot = s.slot
            self._push_undo(s)
            s.reverse = not s.reverse
            return s.to_dict()

    def arm(self, slot_idx: int) -> dict:
        with self._lock:
            s = self._slot(slot_idx)
            self.selected_slot = s.slot
            if s.has_audio:
                # Existing loop: ARM toggles overdub layering on top instead of stopping/deleting!
                if s.state == "overdubbing":
                    s.state = "playing"
                    return s.to_dict()
                if s.state == "recording":
                    s.state = "playing"
                    return s.to_dict()
                self._push_undo(s)
                s.state = "overdubbing"
                s.layers = max(1, s.layers) + 1
                return s.to_dict()
            self._push_undo(s)
            s.state = "empty" if s.state == "armed" else "armed"
            return s.to_dict()

    def set_state(self, slot_idx: int, new_state: str) -> dict:
        with self._lock:
            req_idx = max(0, min(self.MAX_SLOTS - 1, int(slot_idx)))
            while len(self.slots) <= req_idx:
                ni = len(self.slots)
                self.slots.append(LooperSlot(slot=ni, name=f"LOOP {ni + 1}", bars=self.default_bars, input_source="input_1", source_label="IN 1"))
            s = self._slot(req_idx)
            self.selected_slot = s.slot
            if new_state not in ("empty", "armed", "recording", "overdubbing", "playing", "muted", "stopped"):
                raise ValueError(f"Invalid looper state: {new_state}")
            self._push_undo(s)
            s.state = new_state
            if new_state == "empty":
                s.has_audio = False
                s.layers = 0
                s.phase = 0.0
                s.multiplier = 1
                s.duration_s = None
                s.rec_start_ts = None
                self._reset_freeform_if_empty()
            elif new_state in ("recording", "overdubbing"):
                s.has_audio = True
                s.layers = max(1, s.layers + (1 if new_state == "overdubbing" else 0))
                if new_state == "recording":
                    s.rec_start_ts = time.monotonic()
            return s.to_dict()

    def toggle_mute(self, slot_idx: int) -> dict:
        with self._lock:
            s = self._slot(slot_idx)
            self.selected_slot = s.slot
            if not s.has_audio:
                return s.to_dict()
            self._push_undo(s)
            s.state = "playing" if s.state == "muted" else "muted"
            return s.to_dict()

    def clear(self, slot_idx: int) -> dict:
        with self._lock:
            s = self._slot(slot_idx)
            self.selected_slot = s.slot
            self._push_undo(s)
            s.state = "empty"
            s.has_audio = False
            s.layers = 0
            s.phase = 0.0
            s.multiplier = 1
            s.duration_s = None
            s.rec_start_ts = None
            s.reverse = False
            self._reset_freeform_if_empty()
            return s.to_dict()

    def clear_all(self) -> List[dict]:
        """Clear every loop slot and reset freeform master_duration_s & freeform_bpm (undoable)."""
        with self._lock:
            if any(s.has_audio for s in self.slots):
                self._clear_all_undo_stack.append({
                    "slots": [s.snapshot() for s in self.slots],
                    "master_duration_s": self.master_duration_s,
                    "freeform_bpm": self.freeform_bpm,
                })
                if len(self._clear_all_undo_stack) > 8:
                    self._clear_all_undo_stack.pop(0)
            for s in self.slots:
                self._push_undo(s)
                s.state = "empty"
                s.has_audio = False
                s.layers = 0
                s.phase = 0.0
                s.multiplier = 1
                s.duration_s = None
                s.rec_start_ts = None
                s.reverse = False
            self.master_duration_s = None
            self.freeform_bpm = None
            self._master_slot = None
            self._master_origin_ts = None
            return [s.to_dict() for s in self.slots]

    @staticmethod
    def _apply_snapshot(s: LooperSlot, prev: dict) -> None:
        s.state = prev["state"]
        s.bars = prev["bars"]
        s.layers = prev["layers"]
        s.has_audio = prev["has_audio"]
        s.level = prev["level"]
        s.feedback = prev["feedback"]
        if "multiplier" in prev:
            s.multiplier = int(prev["multiplier"])
        if "duration_s" in prev:
            s.duration_s = prev["duration_s"]
        if "input_source" in prev:
            s.input_source = prev["input_source"]
        if "source_label" in prev:
            s.source_label = prev["source_label"]
        if "reverse" in prev:
            s.reverse = bool(prev["reverse"])
        if "fx" in prev and isinstance(prev["fx"], dict):
            s.fx = {sp["id"]: float(prev["fx"].get(sp["id"], sp["default"])) for sp in LOOPER_TRACK_FX_SPECS}
        if "fx_bypass" in prev:
            s.fx_bypass = bool(prev["fx_bypass"])

    def undo(self, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            if slot_idx is None and self._clear_all_undo_stack and not any(sl.has_audio for sl in self.slots):
                bundle = self._clear_all_undo_stack.pop()
                for idx_i, snap in enumerate(bundle["slots"]):
                    if idx_i < len(self.slots):
                        self._apply_snapshot(self.slots[idx_i], snap)
                        if self.slots[idx_i].undo_stack:
                            self.slots[idx_i].undo_stack.pop()
                self.master_duration_s = bundle.get("master_duration_s")
                self.freeform_bpm = bundle.get("freeform_bpm")
                return self._slot(self.selected_slot).to_dict()
            s = self._slot(self.selected_slot if slot_idx is None else slot_idx)
            if not s.undo_stack and slot_idx is None and self._last_undo_slot is not None:
                cand = self._slot(self._last_undo_slot)
                if cand.undo_stack:
                    s = cand
                    self.selected_slot = s.slot
            if s.undo_stack:
                prev = s.undo_stack.pop()
                self._apply_snapshot(s, prev)
            return s.to_dict()

    def stop_all(self) -> List[dict]:
        with self._lock:
            for s in self.slots:
                s.rec_start_ts = None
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
                s = self._slot(slot_idx)
                s.bars = b
                return s.to_dict()
            return self.to_dict()

    def adjust_level(self, slot_idx: int, delta: float) -> dict:
        with self._lock:
            s = self._slot(slot_idx)
            s.level = max(0.0, min(1.0, s.level + float(delta)))
            return s.to_dict()

    def set_fx_mode(self, mode: str, *, toggle: bool = False) -> dict:
        m = str(mode or "none").strip().lower()
        if m not in ("none", "track", "master"):
            m = "none"
        with self._lock:
            if toggle and self.fx_mode == m:
                self.fx_mode = "none"
            else:
                self.fx_mode = m
            s = self._slot(self.selected_slot)
            return {
                "fx_mode": self.fx_mode,
                "selected_slot": self.selected_slot,
                "slot_fx": dict(s.fx),
                "slot_fx_bypass": bool(s.fx_bypass),
                "master_fx": dict(self.master_fx),
                "master_fx_bypass": bool(self.master_fx_bypass),
            }

    def adjust_track_fx(
        self,
        slot_idx: int,
        param: Any,
        *,
        delta: Optional[float] = None,
        value: Optional[float] = None,
    ) -> dict:
        with self._lock:
            s = self._slot(slot_idx)
            self.selected_slot = s.slot
            spec = None
            if isinstance(param, int) and 0 <= param < len(LOOPER_TRACK_FX_SPECS):
                spec = LOOPER_TRACK_FX_SPECS[param]
            else:
                p_str = str(param or "").strip().lower()
                for sp in LOOPER_TRACK_FX_SPECS:
                    if sp["id"] == p_str:
                        spec = sp
                        break
            if spec is None:
                return {"slot": s.slot, "fx": dict(s.fx), "fx_bypass": bool(s.fx_bypass)}
            lo, hi = float(spec["min"]), float(spec["max"])
            pid = spec["id"]
            if value is not None:
                nv = max(lo, min(hi, float(value)))
            else:
                span = hi - lo
                nv = max(lo, min(hi, float(s.fx.get(pid, spec["default"])) + float(delta or 0.0) * span))
            s.fx[pid] = round(nv, 4)
            s.fx_bypass = False
            return {"slot": s.slot, "param": pid, "value": s.fx[pid], "fx": dict(s.fx), "fx_bypass": bool(s.fx_bypass)}

    def toggle_track_fx_bypass(self, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            s = self._slot(self.selected_slot if slot_idx is None else slot_idx)
            s.fx_bypass = not bool(s.fx_bypass)
            return {"slot": s.slot, "fx": dict(s.fx), "fx_bypass": bool(s.fx_bypass)}

    def reset_track_fx(self, slot_idx: Optional[int] = None) -> dict:
        with self._lock:
            s = self._slot(self.selected_slot if slot_idx is None else slot_idx)
            s.fx = _default_track_fx()
            s.fx_bypass = False
            return {"slot": s.slot, "fx": dict(s.fx), "fx_bypass": False}

    def adjust_master_fx(
        self,
        param: Any,
        *,
        delta: Optional[float] = None,
        value: Optional[float] = None,
    ) -> dict:
        with self._lock:
            spec = None
            if isinstance(param, int) and 0 <= param < len(LOOPER_MASTER_FX_SPECS):
                spec = LOOPER_MASTER_FX_SPECS[param]
            else:
                p_str = str(param or "").strip().lower()
                for sp in LOOPER_MASTER_FX_SPECS:
                    if sp["id"] == p_str:
                        spec = sp
                        break
            if spec is None:
                return {"master_fx": dict(self.master_fx), "master_fx_bypass": bool(self.master_fx_bypass)}
            lo, hi = float(spec["min"]), float(spec["max"])
            pid = spec["id"]
            if value is not None:
                nv = max(lo, min(hi, float(value)))
            else:
                span = hi - lo
                nv = max(lo, min(hi, float(self.master_fx.get(pid, spec["default"])) + float(delta or 0.0) * span))
            self.master_fx[pid] = round(nv, 4)
            self.master_fx_bypass = False
            return {"param": pid, "value": self.master_fx[pid], "master_fx": dict(self.master_fx), "master_fx_bypass": bool(self.master_fx_bypass)}

    def toggle_master_fx_bypass(self) -> dict:
        with self._lock:
            self.master_fx_bypass = not bool(self.master_fx_bypass)
            return {"master_fx": dict(self.master_fx), "master_fx_bypass": bool(self.master_fx_bypass)}

    def reset_master_fx(self, *, drop_only: bool = False) -> dict:
        with self._lock:
            if drop_only:
                for k in ("filter", "reverb", "delay", "trance"):
                    self.master_fx[k] = 0.0
            else:
                self.master_fx = _default_master_fx()
            self.master_fx_bypass = False
            return {"master_fx": dict(self.master_fx), "master_fx_bypass": False, "drop_only": drop_only}

    def tick_phase(self, beat_pos: Optional[float] = None, tempo: Optional[float] = None) -> None:
        with self._lock:
            if tempo is not None and tempo >= 30:
                self.tempo = float(tempo)
            now = time.monotonic()
            if self.timing_mode == "freeform":
                for s in self.slots:
                    if s.state in ("recording", "overdubbing", "playing", "muted"):
                        if self.master_duration_s is not None and self.master_duration_s > 0.05:
                            origin = self._master_origin_ts if self._master_origin_ts is not None else self.running_since
                            total_dur = max(0.05, self.master_duration_s * max(1, int(s.multiplier)))
                            raw_phase = (((now - origin) * s.speed) % total_dur) / total_dur
                        elif s.rec_start_ts is not None:
                            raw_phase = ((now - s.rec_start_ts) % 4.0) / 4.0
                        else:
                            raw_phase = 0.0
                        s.phase = (1.0 - raw_phase) if s.reverse else raw_phase
                return

            if beat_pos is None:
                elapsed = now - self.running_since
                beat_pos = elapsed * (self.tempo / 60.0)
            for s in self.slots:
                if s.state in ("recording", "overdubbing", "playing", "muted"):
                    total_beats = max(1.0, float(s.bars) * 4.0)
                    raw_phase = (float(beat_pos) * s.speed % total_beats) / total_beats
                    s.phase = (1.0 - raw_phase) if s.reverse else raw_phase

    def to_dict(self) -> dict:
        with self._lock:
            vis = self.slots[self.slot_offset : self.slot_offset + 8]
            return {
                "selected_slot": self.selected_slot,
                "slot_offset": self.slot_offset,
                "slot_count": len(self.slots),
                "default_bars": self.default_bars,
                "default_multiplier": self.default_multiplier,
                "quantize": self.quantize,
                "tempo": self.tempo,
                "timing_mode": self.timing_mode,
                "timing_modes": list(LOOPER_TIMING_MODES),
                "master_duration_s": round(self.master_duration_s, 4) if self.master_duration_s is not None else None,
                "freeform_bpm": round(self.freeform_bpm, 2) if self.freeform_bpm is not None else None,
                "input_source": self.input_source,
                "cycle_order": self.cycle_order,
                "fx_mode": self.fx_mode,
                "master_fx": {k: round(float(v), 3) for k, v in self.master_fx.items()},
                "master_fx_bypass": bool(self.master_fx_bypass),
                "input_gain": round(self.input_gain, 3),
                "monitor_input": self.monitor_input,
                "input_sources": list(LOOPER_INPUT_SOURCES),
                "cycle_orders": list(LOOPER_CYCLE_ORDERS),
                "slots": [s.to_dict() for s in self.slots],
                "visible_slots": [s.to_dict() for s in vis],
            }


# ── macOS CoreMIDI ctypes Backend (Zero Third-Party Dependencies) ────────────

def _color_to_led_name(color: Optional[str], fallback: str = "cobalt") -> str:
    """Map a semantic LED name or #rrggbb hex string to the closest Push 3 LED_COLOR_INDEX key."""
    if not color:
        return fallback
    raw = str(color).strip().lower()
    if raw in LED_COLOR_INDEX:
        return raw
    if raw.startswith("#") and len(raw) == 7:
        try:
            r = int(raw[1:3], 16)
            g = int(raw[3:5], 16)
            b = int(raw[5:7], 16)
        except ValueError:
            return fallback
        best_name = fallback
        best_dist = 10**9
        for name, idx in LED_COLOR_INDEX.items():
            if name in ("off", "dim_white"):
                continue
            pr, pg, pb = LED_PALETTE_RGB.get(idx, (0, 0, 0))
            dist = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
            if dist < best_dist:
                best_dist = dist
                best_name = name
        return best_name
    return fallback


def _winmm_list_ports() -> Tuple[List[str], List[str]]:
    """Enumerate Windows MIDI input & output device names via ctypes.windll.winmm."""
    if sys.platform != "win32":
        return ([], [])
    try:
        winmm = ctypes.windll.winmm  # type: ignore[attr-defined]
    except Exception:
        return ([], [])

    class _MIDIINCAPSW(ctypes.Structure):
        _fields_ = [
            ("wMid", ctypes.c_uint16),
            ("wPid", ctypes.c_uint16),
            ("vDriverVersion", ctypes.c_uint32),
            ("szPname", ctypes.c_wchar * 32),
            ("dwSupport", ctypes.c_uint32),
        ]

    class _MIDIOUTCAPSW(ctypes.Structure):
        _fields_ = [
            ("wMid", ctypes.c_uint16),
            ("wPid", ctypes.c_uint16),
            ("vDriverVersion", ctypes.c_uint32),
            ("szPname", ctypes.c_wchar * 32),
            ("wTechnology", ctypes.c_uint16),
            ("wVoices", ctypes.c_uint16),
            ("wNotes", ctypes.c_uint16),
            ("wChannelMask", ctypes.c_uint16),
            ("dwSupport", ctypes.c_uint32),
        ]

    ins: List[str] = []
    outs: List[str] = []
    try:
        n_in = int(winmm.midiInGetNumDevs())
        for i in range(n_in):
            caps = _MIDIINCAPSW()
            if winmm.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0 and caps.szPname:
                ins.append(str(caps.szPname))
    except Exception:
        pass
    try:
        n_out = int(winmm.midiOutGetNumDevs())
        for i in range(n_out):
            caps = _MIDIOUTCAPSW()
            if winmm.midiOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0 and caps.szPname:
                outs.append(str(caps.szPname))
    except Exception:
        pass
    return (ins, outs)


def _rtmidi_or_mido_list_ports() -> Tuple[str, List[str], List[str]]:
    """Cross-platform port enumeration fallback via python-rtmidi or mido."""
    try:
        import rtmidi  # type: ignore
        mi = rtmidi.MidiIn()
        mo = rtmidi.MidiOut()
        ins = [str(p) for p in mi.get_ports() if p]
        outs = [str(p) for p in mo.get_ports() if p]
        try:
            mi.delete()
            mo.delete()
        except Exception:
            pass
        return ("rtmidi", ins, outs)
    except Exception:
        pass
    try:
        import mido  # type: ignore
        ins = [str(p) for p in mido.get_input_names() if p]
        outs = [str(p) for p in mido.get_output_names() if p]
        return ("mido", ins, outs)
    except Exception:
        pass
    return ("virtual", [], [])


class CoreMidiPortDiscovery:
    """Cross-platform MIDI port scanner (CoreMIDI on macOS, WinMM/rtmidi/mido fallback on Windows/Linux)."""

    PUSH_PORT_KEYWORDS = ("ableton push 3", "ableton push 2", "push 3", "push 2")
    VIRTUAL_PORT_EXCLUDES = (
        "iac driver",
        "iac ",
        "virtual out",
        "virtual in",
        "ableton live",
        "network ",
        "session 1",
        "hypnomix",
        "midi monitor",
        "bluetooth",
    )

    @classmethod
    def is_virtual_daw_port(cls, name: str) -> bool:
        low = (name or "").strip().lower()
        return any(ex in low for ex in cls.VIRTUAL_PORT_EXCLUDES)

    @classmethod
    def classify_port_kind(cls, name: str, *, include_virtual: bool = False) -> Optional[str]:
        low = (name or "").strip().lower()
        if not low:
            return None
        if "push 3" in low and (
            "port 3" in low
            or "external" in low
            or "din" in low
            or "usb host" in low
            or "trs" in low
        ):
            return "push3_ext"
        if "push 3" in low:
            return "push3"
        if "push 2" in low:
            return "push2"
        if not include_virtual and cls.is_virtual_daw_port(name):
            return None
        return "external_midi"

    def __init__(self) -> None:
        self._cm = None
        self._cf = None
        self.backend: str = "virtual"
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
                self.backend = "coremidi"
            except Exception:
                self._cm = None
                self._cf = None
        elif sys.platform == "win32":
            self.backend = "winmm"
        else:
            self.backend = "rtmidi"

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

    def list_ports(self, *, include_virtual: bool = False) -> Dict[str, List[str]]:
        if self._cm:
            ins = [self._obj_name(self._cm.MIDIGetSource(i)) for i in range(self._cm.MIDIGetNumberOfSources())]
            outs = [self._obj_name(self._cm.MIDIGetDestination(i)) for i in range(self._cm.MIDIGetNumberOfDestinations())]
            ins = [n for n in ins if n]
            outs = [n for n in outs if n]
        else:
            bk, ins, outs = _rtmidi_or_mido_list_ports()
            if not ins and not outs and sys.platform == "win32":
                ins, outs = _winmm_list_ports()
                self.backend = "winmm"
            else:
                self.backend = bk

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

        p_ins = [n for n in ins if self.classify_port_kind(n) in ("push3", "push2")]
        p_outs = [n for n in outs if self.classify_port_kind(n) in ("push3", "push2")]
        p3_ext_ins = [n for n in ins if self.classify_port_kind(n) == "push3_ext"]
        ext_ins = [
            n for n in ins
            if self.classify_port_kind(n, include_virtual=include_virtual) == "external_midi"
        ]

        p_ins.sort(key=_rank)
        p_outs.sort(key=_rank)
        return {
            "inputs": ins,
            "outputs": outs,
            "push_inputs": p_ins,
            "push_outputs": p_outs,
            "push3_ext_inputs": p3_ext_ins,
            "external_inputs": ext_ins,
        }

    def list_detected_controllers(
        self,
        *,
        connected_in: Optional[str] = None,
        connected_out: Optional[str] = None,
        connected_external: Optional[List[str]] = None,
        include_virtual: bool = False,
    ) -> List[Dict[str, Any]]:
        ports = self.list_ports(include_virtual=include_virtual)
        ext_set = set(connected_external or [])
        by_name: Dict[str, Dict[str, Any]] = {}
        for name in ports["inputs"]:
            kind = self.classify_port_kind(name, include_virtual=include_virtual)
            if not kind:
                continue
            entry = by_name.setdefault(
                name,
                {"name": name, "kind": kind, "input": None, "output": None, "connected": False},
            )
            entry["input"] = name
        for name in ports["outputs"]:
            kind = self.classify_port_kind(name, include_virtual=include_virtual)
            if not kind:
                continue
            entry = by_name.setdefault(
                name,
                {"name": name, "kind": kind, "input": None, "output": None, "connected": False},
            )
            entry["output"] = name
        kind_order = {"push3": 0, "push2": 1, "push3_ext": 2, "external_midi": 3}
        out: List[Dict[str, Any]] = []
        for entry in by_name.values():
            entry["connected"] = bool(
                (entry["input"] and (entry["input"] == connected_in or entry["input"] in ext_set))
                or (entry["output"] and entry["output"] == connected_out)
            )
            out.append(entry)
        out.sort(key=lambda c: (kind_order.get(c["kind"], 9), c["name"].lower()))
        return out


class CoreMidiTransport:
    """Zero-dependency macOS CoreMIDI bidirectional I/O for Push 3 / Push 2 + external controllers.

    Supports:
      - Primary Push 3 Port 1 (or Push 2) bidirectional MIDI & SysEx I/O
      - Automatic extra CoreMIDI input sources for Ableton Push 3 Port 3 (USB-A Host / TRS MIDI
        pass-through) and physical external USB MIDI knob controllers (excluding virtual DAW ports
        like DAW virtual out/in or IAC unless explicitly opted in)
      - Tagging every incoming MIDI message with (source_name, is_external) via CoreMIDI connRefCon
    """

    def __init__(self, on_message: Optional[Callable[..., None]] = None) -> None:
        self._on_message = on_message
        self._cm = None
        self._cf = None
        self._client = ctypes.c_uint32(0)
        self._out_port = ctypes.c_uint32(0)
        self._in_port = ctypes.c_uint32(0)
        self._src_ep = ctypes.c_uint32(0)
        self._dst_ep = ctypes.c_uint32(0)
        self._connected_name: Optional[str] = None
        self._source_meta: Dict[int, Tuple[int, str, bool]] = {}
        self._external_sources: List[Dict[str, Any]] = []
        self._read_proc_ref = None  # prevent GC of ctypes callback
        self._lock = threading.RLock()
        self._event_cond = threading.Condition(self._lock)
        self.backend: str = "virtual"
        self._rtmidi_in: Any = None
        self._rtmidi_out: Any = None
        self._rtmidi_ext_ins: List[Any] = []
        self._mido_in: Any = None
        self._mido_out: Any = None
        self._winmm: Any = None
        self._winmm_out = ctypes.c_void_p(0)
        self._winmm_in = ctypes.c_void_p(0)
        self._winmm_cb_ref = None
        self._init_frameworks()

    def _init_frameworks(self) -> None:
        if sys.platform != "darwin":
            # Cross-platform MIDI fallback: try python-rtmidi -> mido -> Windows WinMM (ctypes.windll.winmm)
            try:
                import rtmidi  # type: ignore
                _ = rtmidi.MidiIn
                self.backend = "rtmidi"
                return
            except Exception:
                pass
            try:
                import mido  # type: ignore
                _ = mido.open_input
                self.backend = "mido"
                return
            except Exception:
                pass
            if sys.platform == "win32":
                try:
                    self._winmm = ctypes.windll.winmm  # type: ignore[attr-defined]
                    self.backend = "winmm"
                    return
                except Exception:
                    self._winmm = None
            self.backend = "virtual"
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
            self.backend = "coremidi"
        except Exception:
            self._cm = None
            self._cf = None
            self.backend = "virtual"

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
        return bool(
            self._dst_ep.value
            or self._src_ep.value
            or self._external_sources
            or self._rtmidi_in is not None
            or self._rtmidi_out is not None
            or self._mido_in is not None
            or self._mido_out is not None
            or self._winmm_out.value
            or self._winmm_in.value
        )

    @property
    def connected_external_names(self) -> List[str]:
        with self._lock:
            return [s["name"] for s in self._external_sources]

    def _open_cross_platform(
        self,
        preferred_name: Optional[str] = None,
        *,
        include_virtual: bool = False,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Open Push / external MIDI ports using rtmidi, mido, or Windows WinMM when not on macOS."""
        def _pick_idx(names: List[str]) -> Tuple[Optional[int], Optional[str]]:
            cands = []
            for idx, nm in enumerate(names):
                if preferred_name and nm == preferred_name:
                    return (idx, nm)
                kind = CoreMidiPortDiscovery.classify_port_kind(nm)
                if kind in ("push3", "push2"):
                    low = nm.lower()
                    p3 = 0 if kind == "push3" else 1
                    pr = 0 if ("port 1" in low or "live port" in low) else (1 if ("port 2" in low or "user port" in low) else 2)
                    cands.append(((p3, pr, low), idx, nm))
            if cands:
                cands.sort(key=lambda x: x[0])
                return (cands[0][1], cands[0][2])
            return (None, None)

        if self.backend == "rtmidi":
            try:
                import rtmidi  # type: ignore
                mi = rtmidi.MidiIn()
                mo = rtmidi.MidiOut()
                in_names = [str(p) for p in mi.get_ports()]
                out_names = [str(p) for p in mo.get_ports()]
                si, sname = _pick_idx(in_names)
                di, dname = _pick_idx(out_names)
                if si is not None:
                    mi.ignore_types(sysex=False, timing=True, active_sense=True)
                    mi.open_port(si)
                    if self._on_message is not None:
                        mi.set_callback(lambda msg_t, _d=None: self._dispatch_raw_bytes(bytes(msg_t[0]), source_name=sname, is_external=False))
                    self._rtmidi_in = mi
                else:
                    mi.delete()
                if di is not None:
                    mo.open_port(di)
                    self._rtmidi_out = mo
                else:
                    mo.delete()
                # Also open external MIDI input ports (e.g., Push 3 Port 3 / USB knob boxes)
                for idx, nm in enumerate(in_names):
                    if idx == si:
                        continue
                    kind = CoreMidiPortDiscovery.classify_port_kind(nm, include_virtual=include_virtual)
                    if kind in ("push3_ext", "external_midi"):
                        try:
                            emi = rtmidi.MidiIn()
                            emi.ignore_types(sysex=False, timing=True, active_sense=True)
                            emi.open_port(idx)
                            if self._on_message is not None:
                                emi.set_callback(lambda msg_t, _d=None, _nm=nm: self._dispatch_raw_bytes(bytes(msg_t[0]), source_name=_nm, is_external=True))
                            self._rtmidi_ext_ins.append(emi)
                            self._external_sources.append({"ep": idx, "name": nm, "kind": kind})
                        except Exception:
                            pass
                self._connected_name = sname or dname
                return (sname, dname)
            except Exception:
                return (None, None)

        if self.backend == "mido":
            try:
                import mido  # type: ignore
                in_names = [str(p) for p in mido.get_input_names()]
                out_names = [str(p) for p in mido.get_output_names()]
                _, sname = _pick_idx(in_names)
                _, dname = _pick_idx(out_names)
                if sname:
                    cb = (lambda msg: self._dispatch_raw_bytes(bytes(msg.bytes()), source_name=sname, is_external=False)) if self._on_message else None
                    self._mido_in = mido.open_input(sname, callback=cb)
                if dname:
                    self._mido_out = mido.open_output(dname)
                self._connected_name = sname or dname
                return (sname, dname)
            except Exception:
                return (None, None)

        if self.backend == "winmm" and self._winmm is not None:
            in_names, out_names = _winmm_list_ports()
            si, sname = _pick_idx(in_names)
            di, dname = _pick_idx(out_names)
            if di is not None:
                hout = ctypes.c_void_p(0)
                if self._winmm.midiOutOpen(ctypes.byref(hout), di, 0, 0, 0) == 0:
                    self._winmm_out = hout
            if si is not None and self._on_message is not None:
                CALLBACK_FUNCTION = 0x30000
                MIM_DATA = 0x3C3
                WINMM_CB = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong) if hasattr(ctypes, "WINFUNCTYPE") else ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong)

                def _win_cb(_h, msg, _inst, p1, _p2):
                    if msg == MIM_DATA:
                        raw = bytes([p1 & 0xFF, (p1 >> 8) & 0xFF, (p1 >> 16) & 0xFF])
                        self._dispatch_raw_bytes(raw, source_name=sname, is_external=False)

                self._winmm_cb_ref = WINMM_CB(_win_cb)
                hin = ctypes.c_void_p(0)
                if self._winmm.midiInOpen(ctypes.byref(hin), si, self._winmm_cb_ref, 0, CALLBACK_FUNCTION) == 0:
                    self._winmm.midiInStart(hin)
                    self._winmm_in = hin
            self._connected_name = sname or dname
            return (sname, dname)

        return (None, None)

    def open(
        self,
        preferred_name: Optional[str] = None,
        *,
        include_virtual: bool = False,
    ) -> Tuple[Optional[str], Optional[str]]:
        if not self._cm or not self._cf:
            with self._lock:
                self.close()
                return self._open_cross_platform(preferred_name, include_virtual=include_virtual)
        with self._lock:
            self.close()

            # Discover primary Push 3 Port 1 (or Push 2) endpoints
            def _pick_primary(count_fn, get_fn):
                cands = []
                for i in range(count_fn()):
                    ep = get_fn(i)
                    nm = self._ep_name(ep)
                    if not nm:
                        continue
                    if preferred_name and nm == preferred_name:
                        return (ep, nm)
                    kind = CoreMidiPortDiscovery.classify_port_kind(nm)
                    if kind in ("push3", "push2"):
                        low = nm.lower()
                        p3 = 0 if kind == "push3" else 1
                        pr = 0 if ("port 1" in low or "live port" in low) else (1 if ("port 2" in low or "user port" in low) else 2)
                        cands.append(((p3, pr, low), ep, nm))
                if cands:
                    cands.sort(key=lambda x: x[0])
                    return (cands[0][1], cands[0][2])
                return (0, None)

            src_ep, src_name = _pick_primary(self._cm.MIDIGetNumberOfSources, self._cm.MIDIGetSource)
            dst_ep, dst_name = _pick_primary(self._cm.MIDIGetNumberOfDestinations, self._cm.MIDIGetDestination)

            # Discover additional external input sources: Push 3 Port 3 + physical external USB MIDI controllers
            ext_candidates: List[Tuple[int, str, str]] = []
            for i in range(self._cm.MIDIGetNumberOfSources()):
                ep = self._cm.MIDIGetSource(i)
                if not ep or ep == src_ep:
                    continue
                nm = self._ep_name(ep)
                if not nm:
                    continue
                kind = CoreMidiPortDiscovery.classify_port_kind(nm, include_virtual=include_virtual)
                if kind in ("push3_ext", "external_midi"):
                    ext_candidates.append((ep, nm, kind))

            if not src_ep and not dst_ep and not ext_candidates:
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

            if (src_ep or ext_candidates) and self._on_message is not None:
                READ_PROC = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

                def _read_cb(pktlist_ptr, _read_refcon, src_refcon):
                    try:
                        src_id = int(src_refcon or 0)
                        meta = self._source_meta.get(src_id)
                        cb_source = meta[1] if meta else self._connected_name
                        cb_is_ext = meta[2] if meta else False
                        for raw in _parse_midi_packet_list(pktlist_ptr):
                            self._dispatch_raw_bytes(raw, source_name=cb_source, is_external=cb_is_ext)
                    except Exception:
                        pass

                self._read_proc_ref = READ_PROC(_read_cb)
                iname = self._cfstr("HypnoMixPush3In")
                if self._cm.MIDIInputPortCreate(self._client, iname, self._read_proc_ref, None, ctypes.byref(self._in_port)) == 0:
                    next_id = 1
                    if src_ep:
                        self._source_meta[next_id] = (int(src_ep), src_name or "Ableton Push 3 Port 1", False)
                        if self._cm.MIDIPortConnectSource(self._in_port, src_ep, ctypes.c_void_p(next_id)) == 0:
                            self._src_ep = ctypes.c_uint32(src_ep)
                            next_id += 1
                        else:
                            self._source_meta.pop(next_id, None)
                    for ext_ep, ext_name, ext_kind in ext_candidates:
                        self._source_meta[next_id] = (int(ext_ep), ext_name, True)
                        if self._cm.MIDIPortConnectSource(self._in_port, ext_ep, ctypes.c_void_p(next_id)) == 0:
                            self._external_sources.append({"ep": int(ext_ep), "name": ext_name, "kind": ext_kind})
                            next_id += 1
                        else:
                            self._source_meta.pop(next_id, None)
                self._cf.CFRelease(iname)

            self._connected_name = src_name or dst_name
            return (src_name, dst_name)

    def _deliver(self, msg: bytes, source_name: Optional[str], is_external: bool) -> None:
        if self._on_message is None:
            return
        try:
            self._on_message(msg, source_name=source_name, is_external=is_external)
        except TypeError:
            self._on_message(msg)

    def _dispatch_raw_bytes(
        self,
        raw: bytes,
        *,
        source_name: Optional[str] = None,
        is_external: bool = False,
    ) -> None:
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
                    self._deliver(raw[i:], source_name, is_external)
                    return
                self._deliver(raw[i:end + 1], source_name, is_external)
                i = end + 1
            elif st & 0x80:
                hi = st & 0xF0
                msg_len = 2 if hi in (0xC0, 0xD0) else (1 if st >= 0xF8 else 3)
                if i + msg_len <= n:
                    self._deliver(raw[i:i + msg_len], source_name, is_external)
                i += msg_len
            else:
                i += 1

    def send(self, raw: bytes) -> bool:
        data = bytes(raw)
        if not data:
            return False
        with self._lock:
            if self._rtmidi_out is not None:
                try:
                    self._rtmidi_out.send_message(list(data))
                    return True
                except Exception:
                    return False
            if self._mido_out is not None:
                try:
                    import mido  # type: ignore
                    self._mido_out.send(mido.Message.from_bytes(list(data)))
                    return True
                except Exception:
                    return False
            if self._winmm is not None and self._winmm_out.value:
                try:
                    if len(data) <= 3 and data[0] != 0xF0:
                        packed = data[0] | ((data[1] if len(data) > 1 else 0) << 8) | ((data[2] if len(data) > 2 else 0) << 16)
                        return self._winmm.midiOutShortMsg(self._winmm_out, packed) == 0
                except Exception:
                    return False
            if not self._cm or not self._out_port.value or not self._dst_ep.value:
                return False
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
            if self._rtmidi_in is not None:
                try:
                    self._rtmidi_in.close_port()
                    self._rtmidi_in.delete()
                except Exception:
                    pass
                self._rtmidi_in = None
            if self._rtmidi_out is not None:
                try:
                    self._rtmidi_out.close_port()
                    self._rtmidi_out.delete()
                except Exception:
                    pass
                self._rtmidi_out = None
            for emi in self._rtmidi_ext_ins:
                try:
                    emi.close_port()
                    emi.delete()
                except Exception:
                    pass
            self._rtmidi_ext_ins.clear()
            if self._mido_in is not None:
                try:
                    self._mido_in.close()
                except Exception:
                    pass
                self._mido_in = None
            if self._mido_out is not None:
                try:
                    self._mido_out.close()
                except Exception:
                    pass
                self._mido_out = None
            if self._winmm is not None:
                if self._winmm_in.value:
                    try:
                        self._winmm.midiInStop(self._winmm_in)
                        self._winmm.midiInClose(self._winmm_in)
                    except Exception:
                        pass
                    self._winmm_in = ctypes.c_void_p(0)
                if self._winmm_out.value:
                    try:
                        self._winmm.midiOutClose(self._winmm_out)
                    except Exception:
                        pass
                    self._winmm_out = ctypes.c_void_p(0)
            if self._cm:
                if self._in_port.value:
                    for ep, _nm, _ext in list(self._source_meta.values()):
                        if ep:
                            try:
                                self._cm.MIDIPortDisconnectSource(self._in_port, ctypes.c_uint32(ep))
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
            self._source_meta.clear()
            self._external_sources.clear()
            self._connected_name = None


# ── Custom User Mapping Store ────────────────────────────────────────────────

DEFAULT_CUSTOM_MAPPINGS: Dict[str, Any] = {
    "encoders": {},    # e.g. "pedalboard:0": {"target": "param", "label": "...", "sensitivity": 1.0}
    "pads": {},        # e.g. "dj:7,0": {"action": "roll_4", "color": "cyan", "momentary": True}
    "external_cc": {}, # e.g. "cc:0:21": {"encoder": 0, "mode": "pedalboard"}
    "auto_switch_modes": True,
    "encoder_sensitivity": 1.0,
    "pad_velocity_curve": "linear",
    "mpe_enabled": True,
    "mpe_pitch_bend_range": 48,
}


def _midi_packet_step(length: int, arch: Optional[str] = None) -> int:
    """Return byte stride to the next CoreMIDI MIDIPacket (CoreMIDI/MIDIServices.h).

    On arm64/aarch64, MIDIPacketNext rounds up to a 4-byte boundary: ((10 + length + 3) & ~3).
    On x86_64 (Intel Mac), MIDIPacketNext advances unaligned by 10 + length.
    """
    machine = (platform.machine() if arch is None else str(arch)).strip().lower()
    step = 10 + int(length)
    if machine in ("x86_64", "amd64", "i386", "i686", "x86"):
        return step
    return (step + 3) & ~3


def _parse_midi_packet_list(pktlist_ptr: int, arch: Optional[str] = None) -> List[bytes]:
    """Extract raw MIDI byte slices from a CoreMIDI MIDIPacketList pointer."""
    if not pktlist_ptr:
        return []
    out: List[bytes] = []
    num_pkts = ctypes.c_uint32.from_address(pktlist_ptr).value
    addr = pktlist_ptr + 4
    for _ in range(min(num_pkts, 64)):
        length = ctypes.c_uint16.from_address(addr + 8).value
        if 0 < length <= 512:
            out.append(ctypes.string_at(addr + 10, length))
        addr += _midi_packet_step(length, arch=arch)
    return out


def _default_mappings_path() -> Path:
    """push3_mappings.json in the HypnoMix profile folder: it follows HYPNOMIX_HOME like every other setting (a test
    or a second profile never reads or overwrites the person's own Push mappings)."""
    return Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser() / "push3_mappings.json"


def load_custom_mappings(path: Optional[Path] = None) -> Dict[str, Any]:
    target = Path(path) if path else _default_mappings_path()
    merged = json.loads(json.dumps(DEFAULT_CUSTOM_MAPPINGS))
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged.update(data)
        except Exception:
            pass
    try:
        pbr = merged.get("mpe_pitch_bend_range", 48)
        if isinstance(pbr, bool) or not math.isfinite(float(pbr)):
            raise ValueError("invalid mpe_pitch_bend_range")
        merged["mpe_pitch_bend_range"] = max(1, min(96, int(pbr)))
    except (TypeError, ValueError, OverflowError):
        merged["mpe_pitch_bend_range"] = 48
    try:
        sens = merged.get("encoder_sensitivity", 1.0)
        if isinstance(sens, bool) or not math.isfinite(float(sens)) or float(sens) <= 0:
            raise ValueError("invalid encoder_sensitivity")
        merged["encoder_sensitivity"] = float(sens)
    except (TypeError, ValueError, OverflowError):
        merged["encoder_sensitivity"] = 1.0
    return merged


def save_custom_mappings(mappings: Dict[str, Any], path: Optional[Path] = None) -> Dict[str, Any]:
    target = Path(path) if path else _default_mappings_path()
    clean = json.loads(json.dumps(DEFAULT_CUSTOM_MAPPINGS))
    if isinstance(mappings, dict):
        for k in ("auto_switch_modes", "encoder_sensitivity", "pad_velocity_curve", "mpe_enabled", "mpe_pitch_bend_range"):
            if k in mappings:
                clean[k] = mappings[k]
        if isinstance(mappings.get("encoders"), dict):
            clean["encoders"] = dict(mappings["encoders"])
        if isinstance(mappings.get("pads"), dict):
            clean["pads"] = dict(mappings["pads"])
        if isinstance(mappings.get("external_cc"), dict):
            clean["external_cc"] = dict(mappings["external_cc"])
    try:                                    # whole or not at all: a cut-off file would read as "no mappings"
        from hypnomix.core import atomic
        atomic.write_text(target, json.dumps(clean, indent=2) + "\n", backup=False)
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
        self._event_cond = threading.Condition(self._lock)
        self._port_scanner = CoreMidiPortDiscovery()
        self._midi_out_sink = midi_out_sink
        self._mappings_path = mappings_path
        self.mappings: Dict[str, Any] = load_custom_mappings(mappings_path)

        self.mode: str = "pedalboard"
        self.layout: str = "pedalboard"
        self.looper_sublayout: str = "drums"  # drums | synth | pure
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

        # Live Session clip grid & Mixer track states synced from Studio / Engine
        self.session_grid: Dict[str, Any] = {
            "tracks": [],
            "track_offset": 0,
            "scene_offset": 0,
        }
        self.mixer_tracks: List[Dict[str, Any]] = []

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

        # Feature 1: Pedalboard Board/Close-Up/Parallel/Options state
        self.pedalboard_state: Dict[str, Any] = {
            "view": "single",         # single | board | closeup
            "parallel_split": False,
            "parallel_mix": 0.5,
            "preset_index": 0,
            "dry_wet": 1.0,
            "options_open": False,
            "options_index": 0,
            "device_enabled": True,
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
            "override": "auto",       # auto | explicit role name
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

        # Feature 6: Rainbow Visualizer Mode state
        self.visualizer_state: Dict[str, Any] = {
            "style": "spectrum",
            "styles": ["spectrum", "spiral", "plasma", "vu", "ripple"],
            "gain": 0.78,
            "decay": 0.62,
            "hue_shift": 0.0,
            "saturation": 1.0,
            "speed": 0.55,
            "pad_bright": 1.0,
            "mirror": False,
            "bands": [0.45, 0.72, 0.88, 0.65, 0.76, 0.58, 0.42, 0.30],
            "ripples": [],
        }

        # Feature 7: External Knob Controller state (Push 3 Port 3 + Direct USB MIDI)
        self.external_state: Dict[str, Any] = {
            "enabled": True,
            "learn_active": False,
            "learn_target": None,
            "last_cc": None,
            "cc_map": dict(self.mappings.get("external_cc") or {}),
            "mode": "auto",           # auto | learn | off
            "relative_mode": False,
        }
        self._ext_source_bank: Dict[str, Tuple[int, int, str]] = {}
        self._ext_prev_cc: Dict[Tuple[str, int, int], int] = {}

        # Hardware transport & button LED mirror state
        self.transport_state: Dict[str, Any] = {
            "playing": False,
            "recording": False,
            "metronome": False,
            "mute": False,
            "solo": False,
            "automation": False,
            "accent": False,
            "fixed_length": False,
            "lock": False,
        }
        self.button_leds: Dict[str, Dict[str, Any]] = {}

        # Feature 8: Click-and-Hold Drum Pad Sound Editor state (3 pages x 8 knobs)
        self.drum_pad_overrides: Dict[str, Dict[str, Any]] = {}
        self.drum_editor_state: Dict[str, Any] = {
            "active": False,
            "pad_id": "kick_808",
            "pad_label": "808 SUB",
            "row": 0,
            "col": 0,
            "page": 0,
            "page_names": [pg["name"] for pg in DRUM_EDITOR_PAGES],
            "kit": "modern_club",
            "params": dict(DRUM_EDITOR_DEFAULTS),
        }
        self._drum_hold_start: Dict[Tuple[int, int], float] = {}
        self._drum_hold_opened: set[Tuple[int, int]] = set()
        self._drum_last_hit_at: Dict[Tuple[int, int], float] = {}

        # Feature 9: Scale-Locked MPE Synth Keyboard & 40-Patch State
        self.synth_state: Dict[str, Any] = {
            "category": "bass",
            "patch_id": "sub_808_glide",
            "patch_name": "Sub 808 Glide",
            "patch_index": 0,
            "root": "A",
            "scale": "minor",
            "in_key": True,
            "octave": 3,
            "editor_open": False,
            "editor_page": 0,
            "scale_menu_open": False,
        }
        self._scale_enc_acc: Dict[int, int] = {}

        # Ditto/Boss Looper pad gesture state (Tap / Double-Tap / Hold >= 0.65s)
        self._looper_press_ts: Dict[int, float] = {}
        self._looper_last_release_ts: Dict[int, float] = {}
        self._looper_press_action: Dict[int, str] = {}
        self._looper_pre_tap_layers: Dict[int, int] = {}
        self._looper_hold_slot: Optional[int] = None

        # Outbound MIDI log, live diagnostics (last 16 MIDI msgs), & inbound event queue
        self._tx_queue: Deque[bytes] = deque(maxlen=512)
        self._recent_midi: Deque[dict] = deque(maxlen=16)
        self._events: Deque[dict] = deque(maxlen=256)
        self._event_seq: int = 0
        self._connected_in: Optional[str] = None
        self._connected_out: Optional[str] = None
        self._connected_external_ins: List[str] = []
        self._coremidi: Optional[CoreMidiTransport] = None
        self._mido_in = None
        self._mido_out = None

        self.refresh_led_grid()

    def connect_hardware(self, *, include_virtual: bool = False) -> Dict[str, Any]:
        """Open bidirectional CoreMIDI connection to Push 3 / Push 2 + external MIDI controllers."""
        with self._lock:
            if self._coremidi is None:
                self._coremidi = CoreMidiTransport(on_message=self.handle_midi_message)
            midi_transport = self._coremidi
            src_name, dst_name = midi_transport.open(include_virtual=include_virtual)
            self._connected_in = src_name
            self._connected_out = dst_name
            self._connected_external_ins = list(self._coremidi.connected_external_names)
            return {
                "connected": bool(src_name or dst_name or self._connected_external_ins),
                "push_input": src_name,
                "push_output": dst_name,
                "external_inputs": list(self._connected_external_ins),
                "controllers": self.list_detected_controllers(include_virtual=include_virtual),
            }

    def close_hardware(self) -> None:
        with self._lock:
            if self._coremidi is not None:
                self._coremidi.close()
            self._connected_in = None
            self._connected_out = None
            self._connected_external_ins = []

    def list_detected_controllers(self, *, include_virtual: bool = False) -> List[Dict[str, Any]]:
        """Return detected MIDI controllers: [{name, kind, input, output, connected}]."""
        with self._lock:
            return self._port_scanner.list_detected_controllers(
                connected_in=self._connected_in,
                connected_out=self._connected_out,
                connected_external=self._connected_external_ins,
                include_virtual=include_virtual,
            )

    def _emit_event(self, kind: str, **payload: Any) -> dict:
        with self._event_cond:
            self._event_seq += 1
            ev = {"seq": self._event_seq, "ts": round(time.time(), 4), "kind": kind, "mode": self.mode}
            ev.update(payload)
            self._events.append(ev)
            self._event_cond.notify_all()
            return ev

    def drain_events(self, since_seq: int = 0) -> List[dict]:
        with self._lock:
            return [e for e in self._events if e["seq"] > since_seq]

    def wait_for_events(self, since_seq: int = 0, timeout: float = 15.0) -> List[dict]:
        """Block until a new event arrives (or timeout), waking immediately on CoreMIDI input."""
        deadline = time.monotonic() + max(0.05, float(timeout))
        with self._event_cond:
            while self._event_seq <= since_seq:
                # If a pad hold timer is active, wake quickly so hold-to-edit/clear still fires promptly
                has_holds = bool(self._looper_press_ts or self._drum_hold_start)
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._event_cond.wait(timeout=min(rem, 0.08 if has_holds else rem))
                if has_holds:
                    self.check_looper_holds()
                    if self._event_seq > since_seq:
                        break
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
                "connected": bool(self._connected_in or self._connected_out or self._connected_external_ins),
                "push_input": self._connected_in,
                "push_output": self._connected_out,
                "push3_ext_inputs": ports.get("push3_ext_inputs", []),
                "external_inputs": ports.get("external_inputs", []),
                "all_inputs": ports["inputs"],
                "all_outputs": ports["outputs"],
                "controllers": self.list_detected_controllers(),
            }

    def initialize_hardware_handshake(self) -> List[bytes]:
        """Send Push 3 / Push 2 Live-port (Port 1) + LED palette + brightness + MPE + LEDs init SysEx."""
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
            self.push_button_leds_to_hardware()
        return msgs

    def _sync_touch_strip_for_mode(self) -> None:
        override = str(self.touch_strip.get("override") or "auto").lower()
        if override != "auto" and override in TOUCH_STRIP_ROLE_CONFIG:
            cfg = TOUCH_STRIP_ROLE_CONFIG[override]
        else:
            cfg = TOUCH_STRIP_MODE_MAP.get(self.mode, TOUCH_STRIP_MODE_MAP["pedalboard"])
        self.touch_strip["role"] = cfg["role"]
        self.touch_strip["label"] = cfg["label"]
        self.touch_strip["bipolar"] = bool(cfg["bipolar"])
        self.touch_strip["spring"] = bool(cfg["spring"])
        if cfg["bipolar"] and not (-1.0 <= float(self.touch_strip["value"]) <= 1.0):
            self.touch_strip["value"] = 0.0
        self.send_midi(build_sysex_touch_strip_config(cfg["bipolar"], cfg["spring"]))

    def set_touch_strip_override(self, override: str) -> Dict[str, Any]:
        ov = str(override or "auto").strip().lower()
        if ov != "auto" and ov not in TOUCH_STRIP_ROLE_CONFIG:
            raise ValueError(f"Unknown touch_strip override '{override}'. Valid: {', '.join(TOUCH_STRIP_OVERRIDES)}")
        with self._lock:
            self.touch_strip["override"] = ov
            self._sync_touch_strip_for_mode()
            return dict(self.touch_strip)

    def set_touch_strip(self, value: float, *, touched: Optional[bool] = None) -> dict:
        if isinstance(value, bool):
            raise ValueError("touch_strip value must be a finite number")
        try:
            fv = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("touch_strip value must be a finite number") from None
        if not math.isfinite(fv):
            raise ValueError("touch_strip value must be a finite number")
        with self._lock:
            if touched is not None:
                self.touch_strip["touched"] = bool(touched)
            bipolar = bool(self.touch_strip["bipolar"])
            v = max(-1.0, min(1.0, fv)) if bipolar else max(0.0, min(1.0, fv))
            self.touch_strip["value"] = round(v, 4)
            role = self.touch_strip["role"]
            if role == "tape_speed":
                speed = round(2.0 ** v, 2)
                for s in self.looper.slots:
                    s.speed = speed
            elif role == "fx_morph_z":
                self.morph_state["z"] = round(max(0.0, min(1.0, v)), 4)
            elif role == "review_amount":
                self.review_state["amount"] = int(round(max(0.0, min(1.0, v)) * 100))
            elif role == "repeat_swing":
                self.drummer_state["swing"] = round(max(0.0, min(1.0, v)) * 75.0, 1)
            elif role == "viz_hue":
                self.visualizer_state["hue_shift"] = round(max(0.0, min(1.0, v)), 4)
                self.refresh_led_grid()
            return self._emit_event("touch_strip", value=self.touch_strip["value"], role=role, touched=self.touch_strip["touched"])

    def set_external_mode(self, mode: str) -> Dict[str, Any]:
        m = str(mode or "auto").strip().lower()
        if m not in EXTERNAL_MODES:
            raise ValueError(f"Invalid external mode '{mode}'. Valid: {', '.join(EXTERNAL_MODES)}")
        with self._lock:
            self.external_state["mode"] = m
            self.external_state["enabled"] = (m != "off")
            self.external_state["learn_active"] = (m == "learn")
            return dict(self.external_state)

    def get_options_summary(self) -> Dict[str, Any]:
        with self._lock:
            pb = self.pedalboard_state
            ext_mode = str(self.external_state.get("mode") or ("learn" if self.external_state.get("learn_active") else ("auto" if self.external_state.get("enabled", True) else "off")))
            items = [
                {"index": 0, "id": "view", "label": "VIEW", "value": str(pb["view"]).upper()},
                {"index": 1, "id": "bypass", "label": "PEDAL", "value": "ON" if pb.get("device_enabled", True) else "BYP"},
                {"index": 2, "id": "preset_index", "label": "PRESET", "value": f"#{int(pb.get('preset_index', 0)) + 1}"},
                {"index": 3, "id": "parallel_split", "label": "SPLIT", "value": "PAR" if pb.get("parallel_split") else "SER"},
                {"index": 4, "id": "dry_wet", "label": "DRY/WET", "value": f"{int(round(float(pb.get('dry_wet', 1.0)) * 100))}%"},
                {"index": 5, "id": "touch_strip", "label": "STRIP", "value": str(self.touch_strip.get("override", "auto")).upper()[:9]},
                {"index": 6, "id": "looper_input", "label": "LOOP IN", "value": str(self.looper.input_source).upper()[:9]},
                {"index": 7, "id": "external_knobs", "label": "EXT KNOB", "value": ext_mode.upper()},
            ]
            return {
                "options_open": bool(pb.get("options_open", False)),
                "options_index": int(pb.get("options_index", 0)),
                "view": pb["view"],
                "device_enabled": bool(pb.get("device_enabled", True)),
                "preset_index": int(pb.get("preset_index", 0)),
                "parallel_split": bool(pb.get("parallel_split", False)),
                "parallel_mix": float(pb.get("parallel_mix", 0.5)),
                "dry_wet": float(pb.get("dry_wet", 1.0)),
                "touch_strip_override": str(self.touch_strip.get("override", "auto")),
                "looper_input": self.looper.input_source,
                "external_mode": ext_mode,
                "items": items,
            }

    def apply_option_encoder(self, enc_idx: int, steps: int, delta_norm: float) -> dict:
        """Apply an encoder turn (0..7) directly to the on-screen Setup/Options Menu."""
        direction = 1 if steps > 0 else -1
        with self._lock:
            self.pedalboard_state["options_index"] = enc_idx
            option_name = ""
            val_out: Any = None
            extra: Dict[str, Any] = {}
            if enc_idx == 0:
                option_name = "view"
                cur = str(self.pedalboard_state.get("view") or "single")
                idx = PEDALBOARD_VIEWS.index(cur) if cur in PEDALBOARD_VIEWS else 0
                nxt = PEDALBOARD_VIEWS[(idx + direction) % len(PEDALBOARD_VIEWS)]
                self.pedalboard_state["view"] = nxt
                val_out = nxt
            elif enc_idx == 1:
                option_name = "bypass"
                enabled = (steps > 0)
                self.pedalboard_state["device_enabled"] = enabled
                val_out = not enabled
                extra = {
                    "bypass": not enabled,
                    "device_enabled": enabled,
                    "device_idx": self.selected_device_idx,
                    "action": "bypass",
                }
            elif enc_idx == 2:
                option_name = "preset_index"
                nxt_p = max(0, min(63, int(self.pedalboard_state.get("preset_index", 0)) + direction))
                self.pedalboard_state["preset_index"] = nxt_p
                val_out = nxt_p
            elif enc_idx == 3:
                option_name = "parallel_split"
                ps = (steps > 0)
                self.pedalboard_state["parallel_split"] = ps
                val_out = ps
            elif enc_idx == 4:
                option_name = "dry_wet"
                dw = round(max(0.0, min(1.0, float(self.pedalboard_state.get("dry_wet", 1.0)) + delta_norm)), 3)
                self.pedalboard_state["dry_wet"] = dw
                val_out = dw
            elif enc_idx == 5:
                option_name = "touch_strip"
                cur_ov = str(self.touch_strip.get("override") or "auto")
                idx = TOUCH_STRIP_OVERRIDES.index(cur_ov) if cur_ov in TOUCH_STRIP_OVERRIDES else 0
                nxt_ov = TOUCH_STRIP_OVERRIDES[(idx + direction) % len(TOUCH_STRIP_OVERRIDES)]
                self.set_touch_strip_override(nxt_ov)
                val_out = nxt_ov
            elif enc_idx == 6:
                option_name = "looper_input"
                cur_in = self.looper.input_source
                idx = LOOPER_INPUT_SOURCES.index(cur_in) if cur_in in LOOPER_INPUT_SOURCES else 0
                nxt_in = LOOPER_INPUT_SOURCES[(idx + direction) % len(LOOPER_INPUT_SOURCES)]
                self.looper.set_input_source(nxt_in)
                self.refresh_led_grid()
                val_out = nxt_in
            else:
                option_name = "external_knobs"
                cur_m = str(self.external_state.get("mode") or "auto")
                idx = EXTERNAL_MODES.index(cur_m) if cur_m in EXTERNAL_MODES else 0
                nxt_m = EXTERNAL_MODES[(idx + direction) % len(EXTERNAL_MODES)]
                self.set_external_mode(nxt_m)
                val_out = nxt_m
            self.push_button_leds_to_hardware()
            return self._emit_event(
                "options_change",
                encoder=enc_idx,
                option=option_name,
                value=val_out,
                steps=steps,
                options=self.get_options_summary(),
                **extra,
            )

    def _sync_layout_from_mode(self) -> None:
        if self.mode == "looper":
            self.layout = f"looper_{self.looper_sublayout}"
        elif self.mode == "mpe":
            self.layout = "mpe_synth"
        else:
            self.layout = self.mode

    def set_layout(self, layout_name: str, *, looper_sublayout: Optional[str] = None) -> str:
        """Switch Push 3 hardware layout across all 13 layouts (looper_drums, looper_synth, looper_pure, mpe_synth, etc.)."""
        if layout_name is not None and not isinstance(layout_name, str):
            raise ValueError("layout must be a string")
        sub: Optional[str] = None
        if looper_sublayout is not None:
            if not isinstance(looper_sublayout, str):
                raise ValueError("looper_sublayout must be a string")
            sub_clean = looper_sublayout.strip().lower()
            if sub_clean:
                if sub_clean not in LOOPER_SUBLAYOUTS:
                    raise ValueError(
                        f"Unknown looper_sublayout '{looper_sublayout}'. Valid: {', '.join(LOOPER_SUBLAYOUTS)}"
                    )
                sub = sub_clean

        l = str(layout_name or "").strip().lower()
        if not l and sub is not None:
            l = f"looper_{sub}"
        elif l == "looper":
            l = f"looper_{sub or self.looper_sublayout}"
        elif l.startswith("looper_") and sub is not None:
            l = f"looper_{sub}"
        if l not in PUSH_LAYOUTS:
            raise ValueError(f"Unknown Push 3 layout '{layout_name}'. Valid: {', '.join(PUSH_LAYOUTS)}")
        with self._lock:
            prev_layout = self.layout
            prev_mode = self.mode
            prev_sub = self.looper_sublayout
            if l == "looper_drums":
                self.mode = "looper"
                self.looper_sublayout = "drums"
            elif l == "looper_synth":
                self.mode = "looper"
                self.looper_sublayout = "synth"
            elif l == "looper_pure":
                self.mode = "looper"
                self.looper_sublayout = "pure"
            elif l == "mpe_synth":
                self.mode = "mpe"
                if sub is not None:
                    self.looper_sublayout = sub
            else:
                self.mode = l
                if sub is not None:
                    self.looper_sublayout = sub
            self.layout = l
            if self.mode != prev_mode:
                self.bank = 0
                self._sync_touch_strip_for_mode()
            self.refresh_led_grid()
            self.push_led_grid_to_hardware()
            self.push_button_leds_to_hardware()
            if self.layout != prev_layout or self.mode != prev_mode or self.looper_sublayout != prev_sub:
                self._emit_event(
                    "layout_change",
                    layout=self.layout,
                    target_mode=self.mode,
                    looper_sublayout=self.looper_sublayout,
                )
            return self.layout

    # ── Click-and-Hold Drum Pad Sound Editor ─────────────────────────────────

    def get_drum_pad_params(self, pad_id: str) -> Dict[str, Any]:
        params = dict(DRUM_EDITOR_DEFAULTS)
        ov = self.drum_pad_overrides.get(pad_id)
        if isinstance(ov, dict):
            params.update(ov)
        return params

    def get_drum_pad_overrides(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self.drum_pad_overrides.items()}

    def open_drum_editor(
        self,
        *,
        pad_id: Optional[str] = None,
        row: Optional[int] = None,
        col: Optional[int] = None,
        page: Optional[int] = None,
    ) -> dict:
        with self._lock:
            spec: Optional[Dict[str, Any]] = None
            r_use, c_use = 0, 0
            if pad_id is not None and str(pad_id) in LOOPER_MPE_DRUM_BY_ID:
                r_use, c_use, spec = LOOPER_MPE_DRUM_BY_ID[str(pad_id)]
            elif row is not None and col is not None and (int(row), int(col)) in LOOPER_MPE_DRUM_PADS:
                r_use, c_use = int(row), int(col)
                spec = LOOPER_MPE_DRUM_PADS[(r_use, c_use)]
            else:
                cur_id = str(self.drum_editor_state.get("pad_id") or "kick_808")
                r_use, c_use, spec = LOOPER_MPE_DRUM_BY_ID.get(cur_id, (0, 0, LOOPER_MPE_DRUM_PADS[(0, 0)]))

            pid = spec["drum"]
            if page is not None:
                self.drum_editor_state["page"] = max(0, min(len(DRUM_EDITOR_PAGES) - 1, int(page)))
            self.drum_editor_state["active"] = True
            self.drum_editor_state["pad_id"] = pid
            self.drum_editor_state["pad_label"] = spec["label"]
            self.drum_editor_state["row"] = r_use
            self.drum_editor_state["col"] = c_use
            self.drum_editor_state["params"] = self.get_drum_pad_params(pid)
            self.push_button_leds_to_hardware()
            return self._emit_event(
                "drum_editor_open",
                pad_id=pid,
                pad_label=spec["label"],
                row=r_use,
                col=c_use,
                page=self.drum_editor_state["page"],
                kit=self.drum_editor_state["kit"],
                params=dict(self.drum_editor_state["params"]),
            )

    def close_drum_editor(self) -> dict:
        with self._lock:
            was_pad = self.drum_editor_state.get("pad_id")
            self.drum_editor_state["active"] = False
            self.push_button_leds_to_hardware()
            return self._emit_event("drum_editor_close", pad_id=was_pad)

    def set_drum_editor_page(self, page: int) -> dict:
        with self._lock:
            pg = max(0, min(len(DRUM_EDITOR_PAGES) - 1, int(page)))
            self.drum_editor_state["page"] = pg
            self.push_button_leds_to_hardware()
            return self._emit_event(
                "drum_editor_page",
                page=pg,
                page_name=DRUM_EDITOR_PAGES[pg]["name"],
                pad_id=self.drum_editor_state["pad_id"],
            )

    def reset_drum_pad(self, pad_id: Optional[str] = None) -> dict:
        with self._lock:
            pid = str(pad_id or self.drum_editor_state.get("pad_id") or "kick_808")
            self.drum_pad_overrides.pop(pid, None)
            if self.drum_editor_state.get("pad_id") == pid:
                self.drum_editor_state["params"] = dict(DRUM_EDITOR_DEFAULTS)
            return self._emit_event("drum_editor_reset", pad_id=pid, params=dict(DRUM_EDITOR_DEFAULTS))

    def set_drum_editor_param(
        self,
        param_id: str,
        value: Any,
        *,
        pad_id: Optional[str] = None,
    ) -> dict:
        pid_param = str(param_id or "").strip().lower()
        if pid_param not in DRUM_EDITOR_PARAM_SPEC:
            raise ValueError(f"Unknown drum editor parameter '{param_id}'")
        if isinstance(value, bool):
            raise ValueError(f"drum editor parameter '{param_id}' value must be a finite number")
        try:
            fv = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"drum editor parameter '{param_id}' value must be a finite number") from None
        if not math.isfinite(fv):
            raise ValueError(f"drum editor parameter '{param_id}' value must be a finite number")
        spec = DRUM_EDITOR_PARAM_SPEC[pid_param]
        with self._lock:
            target_pad = str(pad_id or self.drum_editor_state.get("pad_id") or "kick_808")
            if pid_param == "reset" and fv >= 0.5:
                return self.reset_drum_pad(target_pad)
            lo = float(spec["min"])
            hi = float(spec["max"])
            clamped = max(lo, min(hi, fv))
            val_clean: Any = int(round(clamped)) if spec.get("integer") else round(clamped, 2)
            ov = self.drum_pad_overrides.setdefault(target_pad, {})
            ov[pid_param] = val_clean
            if self.drum_editor_state.get("pad_id") == target_pad:
                self.drum_editor_state["params"][pid_param] = val_clean
            return self._emit_event(
                "drum_editor_param",
                pad_id=target_pad,
                pad_label=self.drum_editor_state.get("pad_label", target_pad),
                page=int(self.drum_editor_state.get("page", 0)),
                param=pid_param,
                value=val_clean,
                params=self.get_drum_pad_params(target_pad),
            )

    def apply_drum_editor_encoder(self, enc_idx: int, steps: int, delta_norm: float) -> dict:
        with self._lock:
            page = max(0, min(len(DRUM_EDITOR_PAGES) - 1, int(self.drum_editor_state.get("page", 0))))
            p_spec = DRUM_EDITOR_PAGES[page]["params"][max(0, min(7, int(enc_idx)))]
            param_id = p_spec["id"]
            pid = str(self.drum_editor_state.get("pad_id") or "kick_808")
            cur_params = self.get_drum_pad_params(pid)
            cur_val = float(cur_params.get(param_id, p_spec["default"]))
            lo = float(p_spec["min"])
            hi = float(p_spec["max"])
            if param_id == "reset":
                if steps > 0:
                    return self.reset_drum_pad(pid)
                return self._emit_event("drum_editor_param", pad_id=pid, page=page, encoder=enc_idx, param="reset", value=0, params=cur_params)
            if p_spec.get("integer"):
                new_val = max(lo, min(hi, cur_val + (1 if steps > 0 else -1)))
            elif param_id == "filter_freq":
                # Smooth musical log-frequency sweep across 80..18000 Hz
                factor = 2.0 ** (delta_norm * 4.0)
                new_val = max(lo, min(hi, cur_val * factor))
            else:
                new_val = max(lo, min(hi, cur_val + delta_norm * (hi - lo)))
            ev = self.set_drum_editor_param(param_id, new_val, pad_id=pid)
            ev["encoder"] = enc_idx
            ev["steps"] = steps
            return ev

    # ── MPE Synth Patch, Scale & Push 3 4ths Keyboard Math ───────────────────

    def get_active_source_label(self) -> str:
        src = self.looper.input_source
        if src == "drums":
            return "DRUMS"
        if src == "synth":
            cat = str(self.synth_state.get("category") or "bass")
            c_short = SYNTH_CATEGORY_SHORT.get(cat, cat.upper())
            return f"{c_short}: {self.synth_state.get('patch_name', 'Synth')}"
        return {
            "input_1": "IN 1",
            "input_2": "IN 2",
            "stereo_1_2": "ST 1+2",
            "daw_bus": "DAW BUS",
            "all": "ALL",
        }.get(src, src.upper())

    def select_synth_category(self, category: str, *, patch_index: Optional[int] = None) -> dict:
        cat = str(category or "").strip().lower()
        if cat not in SYNTH_PATCH_CATALOG:
            raise ValueError(f"Unknown synth category '{category}'. Valid: {', '.join(SYNTH_PATCH_CATALOG)}")
        with self._lock:
            patches = SYNTH_PATCH_CATALOG[cat]
            idx = 0 if patch_index is None else (int(patch_index) % len(patches))
            p = patches[idx]
            self.synth_state["category"] = cat
            self.synth_state["patch_index"] = idx
            self.synth_state["patch_id"] = p["id"]
            self.synth_state["patch_name"] = p["name"]
            # Auto-fit octave into bass range (oct 1: A1=55Hz..G3=196Hz) vs melodic range (oct 3)
            if cat == "bass" and int(self.synth_state.get("octave", 3)) > 1:
                self.synth_state["octave"] = 1
            elif cat != "bass" and int(self.synth_state.get("octave", 3)) < 2:
                self.synth_state["octave"] = 3
            self.refresh_led_grid()
            return self._emit_event(
                "synth_patch",
                category=cat,
                patch_id=p["id"],
                patch_name=p["name"],
                patch_index=idx,
                mpe=bool(p.get("mpe", True)),
                octave=int(self.synth_state["octave"]),
            )

    def select_synth_patch(
        self,
        patch_id: Optional[str] = None,
        *,
        category: Optional[str] = None,
        patch_index: Optional[int] = None,
    ) -> dict:
        with self._lock:
            if patch_id is not None:
                pid = str(patch_id).strip().lower()
                if pid not in SYNTH_PATCH_BY_ID:
                    raise ValueError(f"Unknown synth patch_id '{patch_id}'")
                cat, idx, p = SYNTH_PATCH_BY_ID[pid]
                self.synth_state["category"] = cat
                self.synth_state["patch_index"] = idx
                self.synth_state["patch_id"] = p["id"]
                self.synth_state["patch_name"] = p["name"]
                if cat == "bass" and int(self.synth_state.get("octave", 3)) > 1:
                    self.synth_state["octave"] = 1
                elif cat != "bass" and int(self.synth_state.get("octave", 3)) < 2:
                    self.synth_state["octave"] = 3
                self.refresh_led_grid()
                return self._emit_event(
                    "synth_patch",
                    category=cat,
                    patch_id=p["id"],
                    patch_name=p["name"],
                    patch_index=idx,
                    mpe=bool(p.get("mpe", True)),
                    octave=int(self.synth_state["octave"]),
                )
            cat_use = str(category or self.synth_state.get("category") or "bass").strip().lower()
            idx_use = int(self.synth_state.get("patch_index", 0) if patch_index is None else patch_index)
            return self.select_synth_category(cat_use, patch_index=idx_use)

    def cycle_synth_patch(self, step: int = 1, *, across_all: bool = False) -> dict:
        with self._lock:
            if across_all:
                flat = [p["id"] for patches in SYNTH_PATCH_CATALOG.values() for p in patches]
                cur_id = str(self.synth_state.get("patch_id") or flat[0])
                cur_i = flat.index(cur_id) if cur_id in flat else 0
                nxt_id = flat[(cur_i + int(step)) % len(flat)]
                return self.select_synth_patch(nxt_id)
            cat = str(self.synth_state.get("category") or "bass")
            patches = SYNTH_PATCH_CATALOG.get(cat, SYNTH_PATCH_CATALOG["bass"])
            nxt = (int(self.synth_state.get("patch_index", 0)) + int(step)) % len(patches)
            return self.select_synth_category(cat, patch_index=nxt)

    def cycle_drum_kit(self, step: int = 1) -> dict:
        with self._lock:
            cur_id = str(self.drum_editor_state.get("kit") or self.drummer_state.get("kit") or DRUM_KIT_CATALOG[0]["id"])
            ids = [k["id"] for k in DRUM_KIT_CATALOG]
            cur_i = ids.index(cur_id) if cur_id in ids else 0
            nxt_kit = DRUM_KIT_CATALOG[(cur_i + int(step)) % len(DRUM_KIT_CATALOG)]
            self.drum_editor_state["kit"] = nxt_kit["id"]
            self.drummer_state["kit"] = nxt_kit["id"]
            self.refresh_led_grid()
            return self._emit_event(
                "drum_editor_kit",
                kit=nxt_kit["id"],
                kit_name=nxt_kit["name"],
                mpe=bool(nxt_kit.get("mpe", True)),
            )

    def set_synth_scale(
        self,
        *,
        root: Optional[str] = None,
        scale: Optional[str] = None,
        in_key: Optional[bool] = None,
    ) -> dict:
        with self._lock:
            if root is not None:
                r_norm = str(root).strip()
                r_key = r_norm[0].upper() + r_norm[1:] if r_norm else "A"
                if r_key not in NOTE_NAME_TO_SEMITONE:
                    raise ValueError(f"Unknown root note '{root}'")
                self.synth_state["root"] = r_key
                self.mpe_state["scale_root"] = r_key
            if scale is not None:
                sc = str(scale).strip().lower().replace(" ", "_")
                if sc not in SCALE_INTERVALS:
                    raise ValueError(f"Unknown scale '{scale}'. Valid: {', '.join(SCALE_INTERVALS)}")
                self.synth_state["scale"] = sc
                self.mpe_state["scale_name"] = sc.replace("_", " ").title()
            if in_key is not None:
                self.synth_state["in_key"] = bool(in_key)
            self.refresh_led_grid()
            return self._emit_event(
                "synth_scale",
                root=self.synth_state["root"],
                scale=self.synth_state["scale"],
                in_key=self.synth_state["in_key"],
            )

    def set_synth_octave(self, octave: int) -> dict:
        with self._lock:
            oct_v = max(0, min(7, int(octave)))
            self.synth_state["octave"] = oct_v
            self.mpe_state["octave"] = oct_v
            self.refresh_led_grid()
            return self._emit_event("synth_octave", octave=oct_v)

    def toggle_synth_editor(
        self,
        *,
        editor_open: Optional[bool] = None,
        editor_page: Optional[int] = None,
    ) -> dict:
        with self._lock:
            if editor_open is None:
                self.synth_state["editor_open"] = not bool(self.synth_state.get("editor_open", False))
            else:
                self.synth_state["editor_open"] = bool(editor_open)
            if editor_page is not None:
                self.synth_state["editor_page"] = max(0, min(3, int(editor_page)))
            return self._emit_event(
                "synth_editor",
                editor_open=self.synth_state["editor_open"],
                editor_page=self.synth_state["editor_page"],
            )

    def synth_pad_to_note(self, row: int, col: int) -> Tuple[int, bool, bool, int]:
        """Map (row, col) on Push 3 4th-interval keyboard -> (midi_note, is_root, in_scale, degree_idx)."""
        root = str(self.synth_state.get("root") or "A")
        root_semi = NOTE_NAME_TO_SEMITONE.get(root, 9)
        scale_name = str(self.synth_state.get("scale") or "minor").lower()
        intervals = SCALE_INTERVALS.get(scale_name, SCALE_INTERVALS["minor"])
        octave = int(self.synth_state.get("octave", 3))
        in_key = bool(self.synth_state.get("in_key", True))
        base_midi = (octave + 1) * 12 + root_semi

        if in_key:
            degree = row * 3 + col
            n_deg = len(intervals)
            oct_off, deg_idx = divmod(degree, n_deg)
            midi_note = max(0, min(127, base_midi + oct_off * 12 + intervals[deg_idx]))
            return (midi_note, deg_idx == 0, True, deg_idx)

        semi_off = row * 5 + col
        midi_note = max(0, min(127, base_midi + semi_off))
        rel = semi_off % 12
        is_root = (rel == 0)
        in_scale = (rel in intervals)
        deg_idx = intervals.index(rel) if in_scale else -1
        return (midi_note, is_root, in_scale, deg_idx)

    def set_mode(self, mode: str, *, manual: bool = True) -> str:
        m = str(mode or "").strip().lower()
        if m not in PUSH_MODES:
            raise ValueError(f"Unknown Push 3 mode '{mode}'. Valid: {', '.join(PUSH_MODES)}")
        with self._lock:
            changed = (self.mode != m)
            if self.drum_editor_state.get("active"):
                self.drum_editor_state["active"] = False
                self._emit_event("drum_editor_close", pad_id=self.drum_editor_state.get("pad_id"))
            self.mode = m
            self._sync_layout_from_mode()
            if manual:
                self.bank = 0
            self._sync_touch_strip_for_mode()
            self.refresh_led_grid()
            self.push_led_grid_to_hardware()
            self.push_button_leds_to_hardware()
            if changed:
                self._emit_event("mode_change", target_mode=m, layout=self.layout, manual=manual)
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
                self._sync_layout_from_mode()
                self.bank = 0
                self._sync_touch_strip_for_mode()
                self.refresh_led_grid()
                self.push_led_grid_to_hardware()
                self.push_button_leds_to_hardware()
                self._emit_event("mode_change", target_mode=mapped, layout=self.layout, manual=False, view=v)
            return self.mode

    def update_mappings(self, patch: Dict[str, Any]) -> Dict[str, Any]:
        if patch is None:
            patch = {}
        if not isinstance(patch, dict):
            raise ValueError("mappings patch must be a JSON object")
        with self._lock:
            merged = dict(self.mappings)
            for k, v in patch.items():
                if k in ("encoders", "pads", "external_cc"):
                    if not isinstance(v, dict):
                        raise ValueError(f"mappings.{k} must be a JSON object")
                    merged[k] = dict(merged.get(k) or {})
                    merged[k].update(v)
                elif k == "mpe_pitch_bend_range":
                    if isinstance(v, bool):
                        raise ValueError("mpe_pitch_bend_range must be an integer")
                    try:
                        fv = float(v)
                    except (TypeError, ValueError, OverflowError):
                        raise ValueError("mpe_pitch_bend_range must be an integer") from None
                    if not math.isfinite(fv) or isinstance(v, str) and not v.strip().lstrip("+-").isdigit():
                        raise ValueError("mpe_pitch_bend_range must be an integer")
                    merged[k] = max(1, min(96, int(fv)))
                elif k == "encoder_sensitivity":
                    if isinstance(v, bool):
                        raise ValueError("encoder_sensitivity must be a positive finite number")
                    try:
                        fv = float(v)
                    except (TypeError, ValueError, OverflowError):
                        raise ValueError("encoder_sensitivity must be a positive finite number") from None
                    if not math.isfinite(fv) or fv <= 0:
                        raise ValueError("encoder_sensitivity must be a positive finite number")
                    merged[k] = fv
                else:
                    merged[k] = v
            pbr = int(merged.get("mpe_pitch_bend_range", 48))
            self.mappings = save_custom_mappings(merged, self._mappings_path)
            self.auto_switch = bool(self.mappings.get("auto_switch_modes", True))
            self.mpe_state["enabled"] = bool(self.mappings.get("mpe_enabled", True))
            self.mpe_state["pitch_bend_range"] = pbr
            self.external_state["cc_map"] = dict(self.mappings.get("external_cc") or {})
            self.refresh_led_grid()
            return dict(self.mappings)

    def reset_mappings(self) -> Dict[str, Any]:
        with self._lock:
            self.mappings = save_custom_mappings(DEFAULT_CUSTOM_MAPPINGS, self._mappings_path)
            self.auto_switch = True
            self.external_state["cc_map"] = {}
            self.refresh_led_grid()
            return dict(self.mappings)

    def set_external_cc_map(self, cc_map: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            merged = dict(self.mappings)
            merged["external_cc"] = dict(cc_map or {})
            self.mappings = save_custom_mappings(merged, self._mappings_path)
            self.external_state["cc_map"] = dict(self.mappings.get("external_cc") or {})
            return dict(self.external_state["cc_map"])

    # ── Core MIDI Message Parser & External Knob Controller Router ───────────

    def _record_recent_midi(
        self,
        b: bytes,
        status: int,
        msg_type: int,
        channel: int,
        source_name: str,
        is_external: bool,
    ) -> None:
        entry: Dict[str, Any] = {
            "ts": round(time.time(), 4),
            "bytes": list(b[:16]),
            "hex": " ".join(f"{x:02X}" for x in b[:16]),
            "status": int(status),
            "channel": int(channel),
            "source": source_name,
            "is_external": bool(is_external),
        }
        if msg_type == 0xB0 and len(b) >= 3:
            entry["cc"] = int(b[1] & 0x7F)
            entry["value"] = int(b[2] & 0x7F)
        elif msg_type in (0x90, 0x80) and len(b) >= 3:
            entry["note"] = int(b[1] & 0x7F)
            entry["velocity"] = 0 if msg_type == 0x80 else int(b[2] & 0x7F)
        self._recent_midi.append(entry)

    def _resolve_external_bank_encoder(self, cc: int, source_name: str) -> Optional[Tuple[int, str]]:
        """Auto-map standard 8-knob external CC banks (1..8, 16..23, 21..28, 71..78, 14..21) -> enc 0..7."""
        # Non-overlapping unambiguous banks first
        if 1 <= cc <= 8:
            return (cc - 1, "cc_1_8")
        if 71 <= cc <= 78:
            return (cc - 71, "cc_71_78")
        # Source-sticky disambiguation for overlapping 14..21 / 16..23 / 21..28 knob banks
        if cc in (14, 15):
            self._ext_source_bank[source_name] = (14, 21, "cc_14_21")
            return (cc - 14, "cc_14_21")
        if 24 <= cc <= 28:
            self._ext_source_bank[source_name] = (21, 28, "cc_21_28")
            return (cc - 21, "cc_21_28")
        sticky = self._ext_source_bank.get(source_name)
        if sticky is not None and sticky[0] <= cc <= sticky[1]:
            return (cc - sticky[0], sticky[2])
        if 16 <= cc <= 23:
            return (cc - 16, "cc_16_23")
        if 21 <= cc <= 28:
            return (cc - 21, "cc_21_28")
        if 14 <= cc <= 21:
            return (cc - 14, "cc_14_21")
        return None

    @staticmethod
    def _extract_encoder_index(target: Any) -> Optional[int]:
        if isinstance(target, int):
            return max(0, min(7, target))
        if isinstance(target, dict):
            if "encoder" in target and target["encoder"] is not None:
                try:
                    return max(0, min(7, int(target["encoder"])))
                except (TypeError, ValueError):
                    return None
            if "target" in target:
                return Push3MidiBridge._extract_encoder_index(target["target"])
        if isinstance(target, str):
            s = target.strip().lower()
            if s.startswith("encoder:"):
                s = s.split(":", 1)[1]
            elif s.startswith("enc:"):
                s = s.split(":", 1)[1]
            elif s.startswith("enc"):
                s = s[3:]
            if s.isdigit():
                return max(0, min(7, int(s)))
        return None

    def _normalize_learn_target(self, target: Any) -> Dict[str, Any]:
        if target is None:
            enc = self.last_touched_encoder if self.last_touched_encoder is not None else 0
            return {"encoder": int(enc), "mode": self.mode}
        if isinstance(target, dict):
            out = dict(target)
            enc = self._extract_encoder_index(out)
            if enc is not None and "encoder" not in out:
                out["encoder"] = enc
            return out
        if isinstance(target, int):
            return {"encoder": max(0, min(7, target)), "mode": self.mode}
        s = str(target)
        enc = self._extract_encoder_index(s)
        binding: Dict[str, Any] = {"target": s, "mode": self.mode}
        if enc is not None:
            binding["encoder"] = enc
        return binding

    def _apply_scale_menu_encoder(self, enc_idx: int, steps: int) -> dict:
        """Adjust Root / Scale / In-Key / Octave while the Push 3 Scale Selector LCD screen is open."""
        direction = 1 if steps > 0 else -1
        # Gentle detent accumulator on continuous encoders so twisting feels crisp and controlled
        acc = self._scale_enc_acc.get(enc_idx, 0) + steps
        if abs(acc) < 2 and enc_idx in (0, 1, 2, 3):
            self._scale_enc_acc[enc_idx] = acc
            return self._emit_event(
                "synth_scale",
                root=self.synth_state["root"],
                scale=self.synth_state["scale"],
                in_key=self.synth_state["in_key"],
                octave=self.synth_state["octave"],
                scale_menu_open=bool(self.synth_state.get("scale_menu_open", False)),
            )
        step_dir = 1 if acc > 0 else -1
        self._scale_enc_acc[enc_idx] = 0
        if enc_idx == 0:
            cur_r = str(self.synth_state.get("root") or "A")
            idx_r = _NOTE_NAMES_SHARP.index(cur_r) if cur_r in _NOTE_NAMES_SHARP else 9
            self.synth_state["root"] = _NOTE_NAMES_SHARP[(idx_r + step_dir) % len(_NOTE_NAMES_SHARP)]
        elif enc_idx == 1:
            scales = list(SCALE_INTERVALS.keys())
            cur_s = str(self.synth_state.get("scale") or "minor")
            idx_s = scales.index(cur_s) if cur_s in scales else 0
            self.synth_state["scale"] = scales[(idx_s + step_dir) % len(scales)]
        elif enc_idx == 2:
            self.synth_state["in_key"] = (step_dir > 0)
        elif enc_idx == 3:
            nxt_oct = max(0, min(7, int(self.synth_state.get("octave", 3)) + step_dir))
            self.synth_state["octave"] = nxt_oct
            self.mpe_state["octave"] = nxt_oct
        self.refresh_led_grid()
        self.push_led_grid_to_hardware()
        self.push_button_leds_to_hardware()
        return self._emit_event(
            "synth_scale",
            root=self.synth_state["root"],
            scale=self.synth_state["scale"],
            in_key=self.synth_state["in_key"],
            octave=self.synth_state["octave"],
            scale_menu_open=bool(self.synth_state.get("scale_menu_open", False)),
        )

    def _handle_scale_menu_button(self, *, upper: bool, idx: int) -> dict:
        """Handle Push 3 Upper (C..B + Close) & Lower (favorite scales + In-Key + Close) display buttons."""
        if idx == 7:
            self.synth_state["scale_menu_open"] = False
            self.push_button_leds_to_hardware()
            return self._emit_event(
                "synth_scale_menu",
                open=False,
                root=self.synth_state["root"],
                scale=self.synth_state["scale"],
                in_key=self.synth_state["in_key"],
                octave=self.synth_state["octave"],
            )
        if upper:
            # Upper buttons 0..6 = C, D, E, F, G, A, B (tapping active natural toggles its # sharp!)
            naturals = ("C", "D", "E", "F", "G", "A", "B")
            sharps = {"C": "C#", "D": "D#", "F": "F#", "G": "G#", "A": "A#"}
            if 0 <= idx < len(naturals):
                base = naturals[idx]
                cur = str(self.synth_state.get("root") or "A")
                if cur == base and base in sharps:
                    self.synth_state["root"] = sharps[base]
                else:
                    self.synth_state["root"] = base
        else:
            # Lower buttons 0..4 = top 5 scales, 5 = Next Scale, 6 = In-Key/Chromatic toggle
            fav_scales = ("minor", "major", "dorian", "pentatonic_minor", "harmonic_minor")
            if 0 <= idx < len(fav_scales):
                self.synth_state["scale"] = fav_scales[idx]
            elif idx == 5:
                scales = list(SCALE_INTERVALS.keys())
                cur_s = str(self.synth_state.get("scale") or "minor")
                idx_s = scales.index(cur_s) if cur_s in scales else 0
                self.synth_state["scale"] = scales[(idx_s + 1) % len(scales)]
            elif idx == 6:
                self.synth_state["in_key"] = not bool(self.synth_state.get("in_key", True))
        self.refresh_led_grid()
        self.push_led_grid_to_hardware()
        self.push_button_leds_to_hardware()
        return self._emit_event(
            "synth_scale",
            root=self.synth_state["root"],
            scale=self.synth_state["scale"],
            in_key=self.synth_state["in_key"],
            octave=self.synth_state["octave"],
            scale_menu_open=True,
        )

    def _apply_visualizer_encoder(self, enc_idx: int, steps: int, delta_norm: float) -> None:
        direction = 1 if steps > 0 else -1
        viz = self.visualizer_state
        if enc_idx == 0:
            styles = list(viz.get("styles") or ["spectrum", "spiral", "plasma", "vu", "ripple"])
            cur = str(viz.get("style") or "spectrum")
            idx = styles.index(cur) if cur in styles else 0
            viz["style"] = styles[(idx + direction) % len(styles)]
        elif enc_idx == 1:
            viz["gain"] = round(max(0.1, min(2.0, float(viz.get("gain", 0.78)) + delta_norm * 1.5)), 3)
        elif enc_idx == 2:
            viz["decay"] = round(max(0.05, min(0.99, float(viz.get("decay", 0.62)) + delta_norm)), 3)
        elif enc_idx == 3:
            viz["hue_shift"] = round((float(viz.get("hue_shift", 0.0)) + delta_norm) % 1.0, 4)
        elif enc_idx == 4:
            viz["saturation"] = round(max(0.0, min(1.0, float(viz.get("saturation", 1.0)) + delta_norm)), 3)
        elif enc_idx == 5:
            viz["speed"] = round(max(0.0, min(1.0, float(viz.get("speed", 0.55)) + delta_norm)), 3)
        elif enc_idx == 6:
            viz["pad_bright"] = round(max(0.1, min(1.0, float(viz.get("pad_bright", 1.0)) + delta_norm)), 3)
        elif enc_idx == 7:
            viz["mirror"] = (steps > 0)
        self.refresh_led_grid()

    def _apply_visualizer_absolute(self, enc_idx: int, norm: float) -> None:
        v = max(0.0, min(1.0, float(norm)))
        viz = self.visualizer_state
        if enc_idx == 0:
            styles = list(viz.get("styles") or ["spectrum", "spiral", "plasma", "vu", "ripple"])
            idx = min(len(styles) - 1, int(v * len(styles)))
            viz["style"] = styles[idx]
        elif enc_idx == 1:
            viz["gain"] = round(0.1 + v * 1.9, 3)
        elif enc_idx == 2:
            viz["decay"] = round(0.05 + v * 0.94, 3)
        elif enc_idx == 3:
            viz["hue_shift"] = round(v, 4)
        elif enc_idx == 4:
            viz["saturation"] = round(v, 3)
        elif enc_idx == 5:
            viz["speed"] = round(v, 3)
        elif enc_idx == 6:
            viz["pad_bright"] = round(0.1 + v * 0.9, 3)
        elif enc_idx == 7:
            viz["mirror"] = (v >= 0.5)
        self.refresh_led_grid()

    def _handle_external_midi(
        self,
        b: bytes,
        msg_type: int,
        channel: int,
        source_name: str,
    ) -> Optional[dict]:
        """Handle incoming MIDI from Ableton Push 3 Port 3 or direct external USB MIDI controllers."""
        if msg_type == 0xB0 and len(b) >= 3:
            cc = b[1] & 0x7F
            val = b[2] & 0x7F
            cc_key = f"cc:{channel}:{cc}"
            norm = round(val / 127.0, 4)
            self.external_state["last_cc"] = {
                "key": cc_key,
                "channel": channel,
                "cc": cc,
                "value": val,
                "norm": norm,
                "source": source_name,
                "ts": round(time.time(), 4),
            }
            if not self.external_state.get("enabled", True):
                return None

            # 1. MIDI Learn active: bind incoming external CC to learn_target (or active encoder)
            if self.external_state.get("learn_active"):
                binding = self._normalize_learn_target(self.external_state.get("learn_target"))
                cc_map = dict(self.external_state.get("cc_map") or {})
                cc_map[cc_key] = binding
                self.external_state["cc_map"] = cc_map
                self.external_state["learn_active"] = False
                self.external_state["learn_target"] = None
                self.external_state["mode"] = "auto" if self.external_state.get("enabled", True) else "off"
                self.set_external_cc_map(cc_map)
                return self._emit_event(
                    "external_learned",
                    key=cc_key,
                    channel=channel,
                    cc=cc,
                    target=binding,
                    source=source_name,
                )

            # 2. Explicit mapping or auto-mapped standard 8-knob bank
            cc_map = self.external_state.get("cc_map") or {}
            mapped = cc_map.get(cc_key)
            if mapped is None:
                mapped = cc_map.get(f"cc:*:{cc}")

            bank_name: Optional[str] = None
            enc_idx: Optional[int] = None
            is_relative = bool(self.external_state.get("relative_mode", False))

            if mapped is not None:
                enc_idx = self._extract_encoder_index(mapped)
                if isinstance(mapped, dict) and "relative" in mapped:
                    is_relative = bool(mapped["relative"])
                bank_name = "mapped"
            else:
                auto = self._resolve_external_bank_encoder(cc, source_name)
                if auto is not None:
                    enc_idx, bank_name = auto

            if enc_idx is None and mapped is None:
                return self._emit_event(
                    "external_cc",
                    cc=cc,
                    channel=channel,
                    raw_value=val,
                    value=norm,
                    source=source_name,
                )

            if is_relative:
                steps = decode_relative_encoder(val)
                if steps == 0:
                    return None
                sens = float(self.mappings.get("encoder_sensitivity", 1.0))
                fine = 0.25 if self.shift_held else 1.0
                delta = round(steps * 0.0055 * sens * fine, 5)
                if enc_idx is not None:
                    if self.pedalboard_state.get("options_open"):
                        return self.apply_option_encoder(enc_idx, steps, delta)
                    if self.mode == "looper":
                        self.looper.adjust_level(enc_idx, delta)
                    elif self.mode == "visualizer":
                        self._apply_visualizer_encoder(enc_idx, steps, delta)
                return self._emit_event(
                    "external_knob",
                    encoder=enc_idx,
                    cc=cc,
                    channel=channel,
                    raw_value=val,
                    value=None,
                    absolute=False,
                    relative=True,
                    steps=steps,
                    delta=delta,
                    bank=self.bank,
                    cc_bank=bank_name,
                    source=source_name,
                    mapped=mapped,
                )

            prev_key = (source_name, channel, cc)
            prev_val = self._ext_prev_cc.get(prev_key)
            self._ext_prev_cc[prev_key] = val
            delta = round((val - prev_val) / 127.0, 4) if prev_val is not None else 0.0

            if enc_idx is not None:
                if self.mode == "looper":
                    self.looper.slots[enc_idx].level = norm
                elif self.mode == "visualizer":
                    self._apply_visualizer_absolute(enc_idx, norm)
                elif self.mode == "review" and enc_idx == 0:
                    amt = int(round(norm * 100))
                    self.review_state["amount"] = amt
                    if self.review_state["findings"]:
                        idx_f = max(0, min(len(self.review_state["findings"]) - 1, int(self.review_state["index"])))
                        self.review_state["findings"][idx_f]["amount"] = amt

            return self._emit_event(
                "external_knob",
                encoder=enc_idx,
                cc=cc,
                channel=channel,
                raw_value=val,
                value=norm,
                absolute=True,
                relative=False,
                steps=0,
                delta=delta,
                bank=self.bank,
                cc_bank=bank_name,
                source=source_name,
                mapped=mapped,
            )

        if msg_type in (0x90, 0x80) and len(b) >= 3:
            note = b[1] & 0x7F
            vel = 0 if msg_type == 0x80 else (b[2] & 0x7F)
            return self._emit_event(
                "external_note",
                note=note,
                velocity=vel,
                pressed=(vel > 0),
                channel=channel,
                source=source_name,
            )

        return None

    def handle_midi_message(
        self,
        raw: bytes,
        *,
        source_name: Optional[str] = None,
        is_external: Optional[bool] = None,
    ) -> Optional[dict]:
        """Parse an incoming Push 3 / Push 2 or external MIDI packet and emit normalized DAW event."""
        if not raw:
            return None
        b = bytes(raw)
        status = b[0]
        msg_type = status & 0xF0
        channel = status & 0x0F

        if is_external is None:
            if source_name:
                kind = CoreMidiPortDiscovery.classify_port_kind(source_name, include_virtual=True)
                ext_flag = kind in ("push3_ext", "external_midi")
            else:
                ext_flag = False
        else:
            ext_flag = bool(is_external)

        src_label = source_name or (self._connected_in or ("external" if ext_flag else "push3"))

        with self._lock:
            self._record_recent_midi(b, status, msg_type, channel, src_label, ext_flag)

            if ext_flag:
                return self._handle_external_midi(b, msg_type, channel, src_label)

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

                # 1b. Push 3 Browse/Preset Scroll (CC 70), Jog Wheel (CC 80), Tempo (CC 14), Swing (CC 15), Master (CC 79)
                if channel == 0 and cc in (ENCODER_PRESET_CC, ENCODER_JOG_CC, ENCODER_TEMPO_CC, ENCODER_SWING_CC, ENCODER_MASTER_CC):
                    steps = decode_relative_encoder(val)
                    if steps == 0:
                        return None
                    fine = 0.25 if self.shift_held else 1.0
                    if cc in (ENCODER_PRESET_CC, ENCODER_JOG_CC):
                        if self.synth_state.get("scale_menu_open"):
                            scales = list(SCALE_INTERVALS.keys())
                            cur_s = str(self.synth_state.get("scale") or "minor")
                            idx_s = scales.index(cur_s) if cur_s in scales else 0
                            self.synth_state["scale"] = scales[(idx_s + (1 if steps > 0 else -1)) % len(scales)]
                            self.refresh_led_grid()
                            self.push_led_grid_to_hardware()
                            self.push_button_leds_to_hardware()
                            return self._emit_event(
                                "synth_scale",
                                root=self.synth_state["root"],
                                scale=self.synth_state["scale"],
                                in_key=self.synth_state["in_key"],
                                octave=self.synth_state["octave"],
                                scale_menu_open=True,
                            )
                        if self.pedalboard_state.get("options_open"):
                            self.pedalboard_state["options_index"] = (
                                int(self.pedalboard_state.get("options_index", 0)) + (1 if steps > 0 else -1)
                            ) % 8
                            self.push_button_leds_to_hardware()
                        elif self.mode in ("looper", "mpe", "drummer"):
                            step_dir = 1 if steps > 0 else -1
                            is_drums = (
                                self.mode == "drummer"
                                or self.drum_editor_state.get("active")
                                or (self.mode == "looper" and self.looper_sublayout == "drums")
                                or (self.mode == "looper" and self.looper_sublayout == "pure" and self.looper.input_source == "drums")
                            )
                            if is_drums:
                                return self.cycle_drum_kit(step_dir)
                            return self.cycle_synth_patch(step_dir, across_all=self.shift_held)
                        return self._emit_event(
                            "jog_wheel",
                            cc=cc,
                            steps=steps,
                            delta=round(steps * fine, 4),
                            fine=self.shift_held,
                            options_open=bool(self.pedalboard_state.get("options_open", False)),
                            options_index=int(self.pedalboard_state.get("options_index", 0)),
                        )
                    if cc == ENCODER_TEMPO_CC:
                        delta_bpm = round(steps * (0.1 if self.shift_held else 1.0), 2)
                        self.looper.tempo = round(max(30.0, min(300.0, float(self.looper.tempo) + delta_bpm)), 2)
                        return self._emit_event(
                            "tempo_encoder",
                            cc=cc,
                            steps=steps,
                            delta_bpm=delta_bpm,
                            tempo=self.looper.tempo,
                            fine=self.shift_held,
                        )
                    if cc == ENCODER_SWING_CC:
                        # Left-side Push 3 scroll encoder: in Looper / MPE / Drummer modes, twists cleanly through
                        # active Drum Kit or Synth Presets (Shift + turn scrolls across all 40 synth presets!).
                        if self.mode in ("looper", "mpe", "drummer"):
                            step_dir = 1 if steps > 0 else -1
                            if self.mode == "drummer" or (self.mode == "looper" and self.looper_sublayout == "drums") or self.drum_editor_state.get("active"):
                                return self.cycle_drum_kit(step_dir)
                            return self.cycle_synth_patch(step_dir, across_all=self.shift_held)
                        delta_sw = round(steps * (0.5 if self.shift_held else 2.0), 1)
                        self.drummer_state["swing"] = round(
                            max(0.0, min(75.0, float(self.drummer_state.get("swing", 18.0)) + delta_sw)), 1
                        )
                        return self._emit_event(
                            "swing_encoder",
                            cc=cc,
                            steps=steps,
                            swing=self.drummer_state["swing"],
                            fine=self.shift_held,
                        )
                    # Master encoder (CC 79)
                    sens = float(self.mappings.get("encoder_sensitivity", 1.0))
                    delta_m = round(steps * 0.0055 * sens * fine, 5)
                    return self._emit_event(
                        "master_encoder",
                        cc=cc,
                        steps=steps,
                        delta=delta_m,
                        fine=self.shift_held,
                    )

                # 2. 8 Endless Touch Encoders (CC 71..78 on channel 0)
                if cc in ENCODER_CCS and channel == 0:
                    enc_idx = cc - 71
                    steps = decode_relative_encoder(val)
                    if steps == 0:
                        return None
                    sens = float(self.mappings.get("encoder_sensitivity", 1.0))
                    fine = 0.25 if self.shift_held else 1.0
                    delta_norm = steps * 0.0055 * sens * fine
                    # On-Screen Setup/Options Menu takes priority over normal encoders 0..7
                    if self.pedalboard_state.get("options_open"):
                        return self.apply_option_encoder(enc_idx, steps, delta_norm)
                    # Push 3 Scale Selector LCD screen takes priority when open
                    if self.synth_state.get("scale_menu_open"):
                        return self._apply_scale_menu_encoder(enc_idx, steps)
                    # Click-and-Hold Drum Pad Sound Editor takes priority when active
                    if self.drum_editor_state.get("active"):
                        return self.apply_drum_editor_encoder(enc_idx, steps, delta_norm)
                    custom_key = f"{self.mode}:{enc_idx}"
                    custom = (self.mappings.get("encoders") or {}).get(custom_key) or (self.mappings.get("encoders") or {}).get(f"*:{enc_idx}")
                    if self.mode == "looper":
                        if self.looper.fx_mode == "track":
                            res = self.looper.adjust_track_fx(self.looper.selected_slot, enc_idx, delta=delta_norm)
                            return self._emit_event("looper_track_fx", encoder=enc_idx, **res)
                        if self.looper.fx_mode == "master":
                            res = self.looper.adjust_master_fx(enc_idx, delta=delta_norm)
                            return self._emit_event("looper_master_fx", encoder=enc_idx, **res)
                        self.looper.adjust_level(self.looper.visible_slot_index(enc_idx), delta_norm)
                    elif self.mode == "visualizer":
                        self._apply_visualizer_encoder(enc_idx, steps, delta_norm)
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

                # 3. Upper display buttons (CC 20..27) -> device/slot/mode/options/scale/drum-editor select
                if cc in UPPER_DISPLAY_BUTTON_CCS and val > 0:
                    idx = cc - 20
                    if self.pedalboard_state.get("options_open"):
                        self.pedalboard_state["options_index"] = idx
                        return self.apply_option_encoder(idx, 1, 0.1)
                    if self.synth_state.get("scale_menu_open"):
                        return self._handle_scale_menu_button(upper=True, idx=idx)
                    if self.drum_editor_state.get("active"):
                        if idx in (0, 1, 2):
                            return self.set_drum_editor_page(idx)
                        if idx == 7:
                            return self.close_drum_editor()
                        return self._emit_event("upper_button", index=idx)
                    if self.shift_held and idx < len(PUSH_MODES):
                        self.set_mode(PUSH_MODES[idx], manual=True)
                        return self._emit_event("mode_button", index=idx, target_mode=self.mode)
                    if self.mode == "looper" and self.looper.fx_mode == "track":
                        actual_slot = self.looper.visible_slot_index(idx)
                        self.looper.selected_slot = actual_slot
                        s_sel = self.looper._slot(actual_slot)
                        self.push_button_leds_to_hardware()
                        return self._emit_event(
                            "looper_fx_mode",
                            fx_mode="track",
                            selected_slot=actual_slot,
                            slot_fx=dict(s_sel.fx),
                            slot_fx_bypass=bool(s_sel.fx_bypass),
                            master_fx=dict(self.looper.master_fx),
                            master_fx_bypass=bool(self.looper.master_fx_bypass),
                        )
                    if self.mode == "looper" and idx == 4:
                        nxt_tm = "freeform" if self.looper.timing_mode == "grid" else "grid"
                        self.looper.set_timing_mode(nxt_tm)
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_timing_mode", timing_mode=self.looper.timing_mode)
                    self.selected_device_idx = idx
                    self.push_button_leds_to_hardware()
                    return self._emit_event("upper_button", index=idx)

                # 4. Lower display buttons (CC 102..109) -> track/bypass/mute/scale
                if cc in LOWER_DISPLAY_BUTTON_CCS and val > 0:
                    idx = cc - 102
                    if self.synth_state.get("scale_menu_open"):
                        return self._handle_scale_menu_button(upper=False, idx=idx)
                    if self.mode == "looper":
                        if self.looper.fx_mode == "track":
                            if idx == 0:
                                res = self.looper.toggle_track_fx_bypass()
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_track_fx", **res)
                            if idx == 1:
                                res = self.looper.reset_track_fx()
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_track_fx", **res)
                            if idx == 2:
                                res = self.looper.set_fx_mode("master")
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_fx_mode", **res)
                            if idx == 7:
                                res = self.looper.set_fx_mode("none")
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_fx_mode", **res)
                            return self._emit_event("lower_button", index=idx)
                        if self.looper.fx_mode == "master":
                            if idx == 0:
                                res = self.looper.toggle_master_fx_bypass()
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_master_fx", **res)
                            if idx == 1:
                                res = self.looper.reset_master_fx()
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_master_fx", **res)
                            if idx == 2:
                                res = self.looper.set_fx_mode("track")
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_fx_mode", **res)
                            if idx == 3:
                                res = self.looper.reset_master_fx(drop_only=True)
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_master_fx", **res)
                            if idx == 7:
                                res = self.looper.set_fx_mode("none")
                                self.push_button_leds_to_hardware()
                                return self._emit_event("looper_fx_mode", **res)
                            return self._emit_event("lower_button", index=idx)
                        actual_slot = self.looper.visible_slot_index(idx)
                        slot_d = self.looper.toggle_mute(actual_slot)
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_mute", slot=actual_slot, slot_state=slot_d)
                    self.selected_track_idx = idx
                    self.push_button_leds_to_hardware()
                    return self._emit_event("lower_button", index=idx)

                # 5. Shift key
                if cc == 49:
                    self.shift_held = val > 0
                    self.push_button_leds_to_hardware()
                    return self._emit_event("button", button="shift", pressed=self.shift_held)

                # 6. Mode / Transport / Navigation / Setup buttons
                btn_name = BUTTON_CCS.get(cc)
                if btn_name and val > 0:
                    if btn_name == "setup":
                        self.pedalboard_state["options_open"] = not bool(self.pedalboard_state.get("options_open", False))
                        self.push_button_leds_to_hardware()
                        return self._emit_event(
                            "options_toggle",
                            button="setup",
                            options_open=self.pedalboard_state["options_open"],
                            options_index=self.pedalboard_state["options_index"],
                            options=self.get_options_summary(),
                        )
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
                        if self.drum_editor_state.get("active"):
                            self.close_drum_editor()
                        self.set_mode("looper", manual=True)
                    elif btn_name == "add_device" and self.mode == "looper":
                        res = self.looper.set_fx_mode("track", toggle=True)
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_fx_mode", button="add_device", **res)
                    elif btn_name == "master" and self.mode == "looper":
                        res = self.looper.set_fx_mode("master", toggle=True)
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_fx_mode", button="master", **res)
                    elif btn_name in ("layout", "clip"):
                        if self.mode == "pedalboard":
                            cur_v = str(self.pedalboard_state.get("view") or "single")
                            idx_v = PEDALBOARD_VIEWS.index(cur_v) if cur_v in PEDALBOARD_VIEWS else 0
                            nxt_v = PEDALBOARD_VIEWS[(idx_v + 1) % len(PEDALBOARD_VIEWS)]
                            self.pedalboard_state["view"] = nxt_v
                            self.push_button_leds_to_hardware()
                            return self._emit_event("pedalboard_view", view=nxt_v, button=btn_name)
                        if btn_name == "layout":
                            nxt = PUSH_MODES[(PUSH_MODES.index(self.mode) + 1) % len(PUSH_MODES)]
                            self.set_mode(nxt, manual=True)
                    elif btn_name == "page_left":
                        if self.mode == "pedalboard" and self.shift_held:
                            return self._emit_event("device_reorder", direction=-1, device_idx=self.selected_device_idx)
                        if self.mode == "review" and self.review_state["findings"]:
                            self.review_state["index"] = (int(self.review_state["index"]) - 1) % len(self.review_state["findings"])
                            return self._emit_event("review_select", index=self.review_state["index"])
                        if self.mode == "looper":
                            pg = self.looper.page_left()
                            self.refresh_led_grid()
                            self.push_led_grid_to_hardware()
                            self.push_button_leds_to_hardware()
                            return self._emit_event("looper_page", direction="left", **pg)
                        self.bank = max(0, self.bank - 1)
                        self.push_button_leds_to_hardware()
                    elif btn_name == "page_right":
                        if self.mode == "pedalboard" and self.shift_held:
                            return self._emit_event("device_reorder", direction=1, device_idx=self.selected_device_idx)
                        if self.mode == "review" and self.review_state["findings"]:
                            self.review_state["index"] = (int(self.review_state["index"]) + 1) % len(self.review_state["findings"])
                            return self._emit_event("review_select", index=self.review_state["index"])
                        if self.mode == "looper":
                            hw_src = self.looper.input_source if self.looper.input_source in ("input_1", "input_2", "stereo_1_2") else "input_1"
                            hw_lbl = {"input_1": "IN 1", "input_2": "IN 2", "stereo_1_2": "ST 1+2"}.get(hw_src, "IN 1")
                            pg = self.looper.page_right(input_source=hw_src, source_label=hw_lbl)
                            self.refresh_led_grid()
                            self.push_led_grid_to_hardware()
                            self.push_button_leds_to_hardware()
                            return self._emit_event("looper_page", direction="right", **pg)
                        self.bank = min(7, self.bank + 1)
                        self.push_button_leds_to_hardware()
                    elif btn_name == "octave_up":
                        nxt_oct = min(7, int(self.mpe_state["octave"]) + 1)
                        self.mpe_state["octave"] = nxt_oct
                        self.synth_state["octave"] = nxt_oct
                        self.refresh_led_grid()
                    elif btn_name == "octave_down":
                        nxt_oct = max(0, int(self.mpe_state["octave"]) - 1)
                        self.mpe_state["octave"] = nxt_oct
                        self.synth_state["octave"] = nxt_oct
                        self.refresh_led_grid()
                    elif btn_name == "scale":
                        self.synth_state["scale_menu_open"] = not bool(self.synth_state.get("scale_menu_open", False))
                        if self.synth_state["scale_menu_open"] and self.drum_editor_state.get("active"):
                            self.drum_editor_state["active"] = False
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event(
                            "synth_scale_menu",
                            open=bool(self.synth_state["scale_menu_open"]),
                            root=self.synth_state["root"],
                            scale=self.synth_state["scale"],
                            in_key=self.synth_state["in_key"],
                            octave=self.synth_state["octave"],
                        )
                    elif btn_name == "quantize" and self.mode == "looper":
                        nxt_tm = "freeform" if self.looper.timing_mode == "grid" else "grid"
                        self.looper.set_timing_mode(nxt_tm)
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_timing_mode", timing_mode=self.looper.timing_mode)
                    elif btn_name == "delete" and self.drum_editor_state.get("active"):
                        return self.close_drum_editor()
                    elif btn_name == "delete" and self.shift_held and self.mode == "looper":
                        slots = self.looper.clear_all()
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_clear_all", slots=slots)
                    elif btn_name == "undo":
                        if self.drum_editor_state.get("active"):
                            return self.close_drum_editor()
                        if self.mode == "looper":
                            slot_d = self.looper.undo()
                            self.refresh_led_grid()
                            self.push_button_leds_to_hardware()
                            return self._emit_event("looper_undo", slot_state=slot_d)
                    elif btn_name == "play":
                        self.transport_state["playing"] = not bool(self.transport_state["playing"])
                        self.push_button_leds_to_hardware()
                    elif btn_name == "record":
                        self.transport_state["recording"] = not bool(self.transport_state["recording"])
                        self.push_button_leds_to_hardware()
                    elif btn_name in ("metronome", "mute", "solo", "automation", "fixed_length", "lock", "accent"):
                        self.transport_state[btn_name] = not bool(self.transport_state.get(btn_name, False))
                        self.push_button_leds_to_hardware()
                    elif btn_name in ("left", "right") and self.pedalboard_state.get("options_open"):
                        step_dir = 1 if btn_name == "right" else -1
                        self.pedalboard_state["options_index"] = (int(self.pedalboard_state["options_index"]) + step_dir) % 8
                        self.push_button_leds_to_hardware()
                    return self._emit_event(
                        "button",
                        button=btn_name,
                        pressed=True,
                        bank=self.bank,
                        transport=dict(self.transport_state),
                    )

        return None

    # ── Ditto/Boss Hardware Looper Pad State Machine ─────────────────────────

    def _looper_handle_ditto_pad(self, col: int, pressed: bool) -> dict:
        """One-button Ditto/Boss pad state machine:
        - Single Tap (<0.65s): Empty -> Rec -> Play -> Overdub -> Play (or cycle_order)
        - Double-Tap (<=0.32s): Stop keeping audio
        - Press-and-Hold (>=0.65s): Clear / delete slot
        """
        now = time.monotonic()
        if pressed:
            self._looper_press_ts[col] = now
            self._looper_hold_slot = col
            prev_rel = self._looper_last_release_ts.get(col)
            slot_obj = self.looper.slots[col]
            if (
                prev_rel is not None
                and (now - prev_rel) <= LOOPER_DOUBLE_TAP_SEC
                and slot_obj.has_audio
                and slot_obj.state != "stopped"
            ):
                restore_layers = self._looper_pre_tap_layers.pop(col, None)
                sd = self.looper.stop_slot(col, restore_layers=restore_layers)
                self._looper_last_release_ts.pop(col, None)
                self._looper_press_action[col] = "double_tap_stop"
                self.refresh_led_grid()
                self.push_button_leds_to_hardware()
                return self._emit_event("looper_stop", slot=col, slot_state=sd, gesture="double_tap")

            self._looper_pre_tap_layers[col] = slot_obj.layers
            # Auto-stamp empty loop slot with current active instrument/input source
            if slot_obj.state == "empty" and slot_obj.input_source is None:
                slot_obj.input_source = self.looper.input_source
                slot_obj.source_label = self.get_active_source_label()
            sd = self.looper.trigger(col)
            self._looper_press_action[col] = "trigger"
            self.refresh_led_grid()
            self.push_button_leds_to_hardware()
            return self._emit_event("looper_trigger", slot=col, slot_state=sd, gesture="tap")

        # Release (Note Off)
        t0 = self._looper_press_ts.pop(col, None)
        if self._looper_hold_slot == col:
            self._looper_hold_slot = None
        prev_action = self._looper_press_action.pop(col, None)
        held_sec = (now - t0) if t0 is not None else 0.0

        if prev_action == "hold_cleared":
            return self._emit_event(
                "looper_pad_release",
                slot=col,
                held_sec=round(held_sec, 3),
                gesture="hold_cleared",
                slot_state=self.looper.slots[col].to_dict(),
            )

        if held_sec >= LOOPER_HOLD_CLEAR_SEC:
            self._looper_last_release_ts.pop(col, None)
            self._looper_pre_tap_layers.pop(col, None)
            sd = self.looper.hold_clear(col)
            self.refresh_led_grid()
            self.push_button_leds_to_hardware()
            return self._emit_event(
                "looper_clear",
                slot=col,
                slot_state=sd,
                gesture="hold",
                held_sec=round(held_sec, 3),
            )

        if prev_action != "double_tap_stop":
            self._looper_last_release_ts[col] = now
        return self._emit_event(
            "looper_pad_release",
            slot=col,
            held_sec=round(held_sec, 3),
            gesture="tap_release",
            slot_state=self.looper.slots[col].to_dict(),
        )

    def check_looper_holds(self) -> List[dict]:
        """Fire live press-and-hold clear (>= 0.65s) for Looper slots & Drum Pad hold-to-edit (>= 0.45s)."""
        now = time.monotonic()
        fired: List[dict] = []
        with self._lock:
            for col, t0 in list(self._looper_press_ts.items()):
                held_sec = now - t0
                if held_sec >= LOOPER_HOLD_CLEAR_SEC and self._looper_press_action.get(col) != "hold_cleared":
                    self._looper_press_action[col] = "hold_cleared"
                    self._looper_last_release_ts.pop(col, None)
                    self._looper_pre_tap_layers.pop(col, None)
                    sd = self.looper.hold_clear(col)
                    self.refresh_led_grid()
                    self.push_led_grid_to_hardware()
                    self.push_button_leds_to_hardware()
                    fired.append(
                        self._emit_event(
                            "looper_clear",
                            slot=col,
                            slot_state=sd,
                            gesture="hold",
                            held_sec=round(held_sec, 3),
                        )
                    )
            for (dr, dc), t0 in list(self._drum_hold_start.items()):
                if (dr, dc) not in self._drum_hold_opened and (now - t0) >= DRUM_HOLD_EDIT_SEC:
                    self._drum_hold_opened.add((dr, dc))
                    fired.append(self.open_drum_editor(row=dr, col=dc))
        return fired

    def update_session_grid(
        self,
        tracks: List[Dict[str, Any]],
        *,
        track_offset: int = 0,
        scene_offset: int = 0,
    ) -> dict:
        """Sync live Session View clip slots/colors/play-state + Mixer states onto Push 3 pads."""
        with self._lock:
            clean: List[Dict[str, Any]] = []
            for item in (tracks or []):
                if not isinstance(item, dict):
                    continue
                slots_in = item.get("slots") if isinstance(item.get("slots"), list) else []
                clean_slots = []
                for s in slots_in:
                    if not isinstance(s, dict):
                        clean_slots.append({"empty": True, "state": "empty", "name": "", "color": None})
                    else:
                        clean_slots.append({
                            "empty": bool(s.get("empty", s.get("state") == "empty")),
                            "state": str(s.get("state") or ("empty" if s.get("empty") else "stopped")).lower(),
                            "name": str(s.get("name") or ""),
                            "color": s.get("color"),
                        })
                clean.append({
                    "id": str(item.get("id") or ""),
                    "name": str(item.get("name") or ""),
                    "color": item.get("color"),
                    "mute": bool(item.get("mute", False)),
                    "solo": bool(item.get("solo", False)),
                    "arm": bool(item.get("arm", False)),
                    "selected": bool(item.get("selected", False)),
                    "faderDb": float(item.get("faderDb", 0.0) or 0.0),
                    "level": float(item.get("level", 0.0) or 0.0),
                    "slots": clean_slots,
                })
            self.session_grid = {
                "tracks": clean,
                "track_offset": max(0, int(track_offset)),
                "scene_offset": max(0, int(scene_offset)),
            }
            self.mixer_tracks = clean
            self.refresh_led_grid()
            return dict(self.session_grid)

    def update_mixer_tracks(self, tracks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sync live Mixer track mute/solo/arm/select states onto Push 3 Mixer pads."""
        self.update_session_grid(tracks)
        return list(self.mixer_tracks)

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
            # Rows 0, 1, 2 (lower 24 pads): depends on looper_sublayout ("drums" | "synth" | "pure")
            if row in (0, 1, 2):
                if self.looper_sublayout == "drums":
                    kit_spec = LOOPER_MPE_DRUM_PADS[(row, col)]
                    pad_id = kit_spec["drum"]
                    now = time.monotonic()
                    self.refresh_led_grid()
                    c_name = self.pad_led_grid[row][col]
                    self.send_midi(build_pad_led_message(row, col, LED_COLOR_INDEX.get(c_name, 0), LED_CH_SOLID))
                    if pressed:
                        prev_hit = self._drum_last_hit_at.get((row, col))
                        if prev_hit is not None and (now - prev_hit) < DRUM_RETRIGGER_DEBOUNCE_SEC:
                            return None
                        self._drum_last_hit_at[(row, col)] = now
                        self._drum_hold_start[(row, col)] = now
                        self._drum_hold_opened.discard((row, col))
                        return self._emit_event(
                            "looper_drum",
                            drum=pad_id,
                            label=kit_spec["label"],
                            note=kit_spec["note"],
                            group=kit_spec["group"],
                            velocity=vel,
                            pressed=True,
                            row=row,
                            col=col,
                            params=self.get_drum_pad_params(pad_id),
                        )
                    t0 = self._drum_hold_start.pop((row, col), None)
                    already_opened = (row, col) in self._drum_hold_opened
                    self._drum_hold_opened.discard((row, col))
                    ev_rel = self._emit_event(
                        "looper_drum",
                        drum=pad_id,
                        label=kit_spec["label"],
                        note=kit_spec["note"],
                        group=kit_spec["group"],
                        velocity=vel,
                        pressed=False,
                        row=row,
                        col=col,
                    )
                    if t0 is not None and not already_opened and (now - t0) >= DRUM_HOLD_EDIT_SEC:
                        return self.open_drum_editor(row=row, col=col)
                    return ev_rel

                if self.looper_sublayout == "synth":
                    midi_note, is_root, in_scale, _deg = self.synth_pad_to_note(row, col)
                    if pressed:
                        self.mpe_state["last_note"] = midi_note
                        self.mpe_state["velocity"] = vel
                    self.refresh_led_grid()
                    c_name = self.pad_led_grid[row][col]
                    self.send_midi(build_pad_led_message(row, col, LED_COLOR_INDEX.get(c_name, 0), LED_CH_SOLID))
                    return self._emit_event(
                        "synth_note",
                        note=midi_note,
                        velocity=vel,
                        pressed=pressed,
                        row=row,
                        col=col,
                        channel=channel,
                        patch_id=self.synth_state["patch_id"],
                        patch_name=self.synth_state["patch_name"],
                        category=self.synth_state["category"],
                        is_root=is_root,
                        in_scale=in_scale,
                    )

                # looper_sublayout == "pure": Row 2 = Reverse/Half-Speed, Row 1 = Per-Slot Input Lock, Row 0 = Presets/Rig
                if pressed:
                    if row == 2:
                        s_cur = self.looper.slots[col]
                        if not s_cur.reverse and s_cur.speed == 1.0:
                            s_cur.reverse = True
                        elif s_cur.reverse:
                            s_cur.reverse = False
                            s_cur.speed = 0.5
                        else:
                            s_cur.reverse = False
                            s_cur.speed = 1.0
                        self.refresh_led_grid()
                        return self._emit_event(
                            "looper_slot_fx",
                            slot=col,
                            reverse=s_cur.reverse,
                            speed=s_cur.speed,
                            slot_state=s_cur.to_dict(),
                        )
                    if row == 1:
                        cycle_srcs = ("drums", "synth", "input_1", "input_2", "stereo_1_2", "all")
                        cur_src = self.looper.slots[col].input_source
                        idx_s = (cycle_srcs.index(cur_src) + 1) % len(cycle_srcs) if cur_src in cycle_srcs else 0
                        nxt_src = cycle_srcs[idx_s]
                        sd = self.looper.set_input_source(nxt_src, slot_idx=col)
                        self.refresh_led_grid()
                        return self._emit_event(
                            "looper_slot_source",
                            slot=col,
                            input_source=nxt_src,
                            source_label=sd["source_label"],
                            slot_state=sd,
                        )
                    if row == 0:
                        if col == 0:
                            slots = self.looper.apply_live_rig()
                            self.refresh_led_grid()
                            return self._emit_event("looper_live_rig", slots=slots)
                        if col == 1:
                            nxt_tm = "freeform" if self.looper.timing_mode == "grid" else "grid"
                            self.looper.set_timing_mode(nxt_tm)
                            self.refresh_led_grid()
                            return self._emit_event("looper_timing_mode", timing_mode=self.looper.timing_mode)
                        if col == 2:
                            nxt_ord = "rec_overdub_play" if self.looper.cycle_order == "rec_play_overdub" else "rec_play_overdub"
                            self.looper.set_cycle_order(nxt_ord)
                            self.refresh_led_grid()
                            return self._emit_event("looper_cycle_order", cycle_order=self.looper.cycle_order)
                        if col == 3:
                            self.looper.set_monitor_input(not self.looper.monitor_input)
                            self.refresh_led_grid()
                            return self._emit_event("looper_monitor", monitor_input=self.looper.monitor_input)
                        if col == 4:
                            self.set_layout("looper_drums")
                            return self._emit_event("layout_change", layout=self.layout, looper_sublayout=self.looper_sublayout)
                        if col == 5:
                            self.set_layout("looper_synth")
                            return self._emit_event("layout_change", layout=self.layout, looper_sublayout=self.looper_sublayout)
                        if col == 6:
                            sd = self.looper.undo()
                            self.refresh_led_grid()
                            return self._emit_event("looper_undo", slot_state=sd)
                        if col == 7:
                            slots = self.looper.clear_all()
                            self.refresh_led_grid()
                            return self._emit_event("looper_clear_all", slots=slots)
                return self._emit_event("looper_pad", row=row, col=col, velocity=vel, pressed=pressed)

            # Row 7 = 8 visible Ditto/Boss Loop Slots (L1..L8 or paged window L(off+1)..L(off+8))
            if row == 7:
                return self._looper_handle_ditto_pad(self.looper.visible_slot_index(col), pressed)
            if pressed:
                # Row 6 = Arm visible Loop Slots (hold Arm + tap Row 3 Source to lock slot input_source)
                if row == 6:
                    actual_slot = self.looper.visible_slot_index(col)
                    sd = self.looper.arm(actual_slot)
                    self.refresh_led_grid()
                    self.push_button_leds_to_hardware()
                    return self._emit_event("looper_arm", slot=actual_slot, slot_state=sd)
                # Row 5 = Mute visible Loop Slots
                if row == 5:
                    actual_slot = self.looper.visible_slot_index(col)
                    sd = self.looper.toggle_mute(actual_slot)
                    self.refresh_led_grid()
                    self.push_button_leds_to_hardware()
                    return self._emit_event("looper_mute", slot=actual_slot, slot_state=sd)
                # Row 4 = Bar / Multiplier & Clear Controls (1B/1x, 2B/2x, 4B/4x, 8B/8x, CLEAR SEL, UNDO, METRO, STOP ALL)
                if row == 4:
                    bar_mult_choices = {0: 1, 1: 2, 2: 4, 3: 8}
                    if col in bar_mult_choices:
                        val_bm = bar_mult_choices[col]
                        if self.looper.timing_mode == "freeform":
                            self.looper.set_multiplier(val_bm)
                            self.refresh_led_grid()
                            return self._emit_event("looper_multiplier", multiplier=val_bm)
                        self.looper.set_bars(val_bm)
                        self.refresh_led_grid()
                        return self._emit_event("looper_bars", bars=val_bm)
                    if col == 4:
                        sd = self.looper.clear(self.looper.selected_slot)
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_clear", slot=self.looper.selected_slot, slot_state=sd)
                    if col == 5:
                        sd = self.looper.undo()
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_undo", slot_state=sd)
                    if col == 6:
                        self.transport_state["metronome"] = not bool(self.transport_state.get("metronome", False))
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_metronome", metronome=self.transport_state["metronome"])
                    if col == 7:
                        slots = self.looper.stop_all()
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event("looper_stop_all", slots=slots)
                # Row 3 = 1-Tap Live Instrument & Input Source Switcher:
                # (3,0) DRUMS | (3,1) BASS | (3,2) LEAD | (3,3) PAD | (3,4) STR/KEY | (3,5) IN 1 | (3,6) IN 2 | (3,7) ST 1+2
                if row == 3:
                    synth_cols = {1: "bass", 2: "lead", 3: "pad", 4: "strings_keys"}
                    hw_in_cols = {5: ("input_1", "IN 1"), 6: ("input_2", "IN 2"), 7: ("stereo_1_2", "ST 1+2")}
                    held_arms = [i for i in range(8) if self.pad_pressed[6][i]]

                    if held_arms:
                        # Hold Arm Pad (Row 6, slot i) + Tap Row 3 Source Pad -> Lock slot[i].input_source!
                        if col == 0:
                            src_id, src_lbl = "drums", "DRUMS"
                        elif col in synth_cols:
                            cat = synth_cols[col]
                            self.select_synth_category(cat)
                            src_id = "synth"
                            src_lbl = f"{SYNTH_CATEGORY_SHORT[cat]}: {self.synth_state['patch_name']}"
                        else:
                            src_id, src_lbl = hw_in_cols[col]
                        last_sd = None
                        for arm_i in held_arms:
                            last_sd = self.looper.set_input_source(src_id, slot_idx=arm_i, source_label=src_lbl)
                        self.refresh_led_grid()
                        self.push_button_leds_to_hardware()
                        return self._emit_event(
                            "looper_slot_source",
                            slot=held_arms[-1],
                            slots=held_arms,
                            input_source=src_id,
                            source_label=src_lbl,
                            slot_state=last_sd,
                        )

                    if col == 0:
                        self.looper_sublayout = "drums"
                        self.layout = "looper_drums"
                        self.looper.set_input_source("drums")
                        self.refresh_led_grid()
                        self.push_led_grid_to_hardware()
                        return self._emit_event(
                            "looper_source",
                            source="drums",
                            input_source="drums",
                            source_label="DRUMS",
                            looper_sublayout="drums",
                            layout=self.layout,
                        )
                    if col in synth_cols:
                        cat = synth_cols[col]
                        if self.looper_sublayout == "synth" and self.synth_state.get("category") == cat:
                            self.cycle_synth_patch(1)
                        else:
                            self.looper_sublayout = "synth"
                            self.layout = "looper_synth"
                            self.select_synth_category(cat)
                        self.looper.set_input_source("synth")
                        self.refresh_led_grid()
                        self.push_led_grid_to_hardware()
                        return self._emit_event(
                            "looper_source",
                            source="synth",
                            input_source="synth",
                            source_label=self.get_active_source_label(),
                            looper_sublayout="synth",
                            layout=self.layout,
                            category=self.synth_state["category"],
                            patch_id=self.synth_state["patch_id"],
                            patch_name=self.synth_state["patch_name"],
                            patch_index=self.synth_state["patch_index"],
                            octave=int(self.synth_state["octave"]),
                        )
                    if col in hw_in_cols:
                        src_id, src_lbl = hw_in_cols[col]
                        self.looper.set_input_source(src_id)
                        self.refresh_led_grid()
                        return self._emit_event(
                            "looper_source",
                            source=src_id,
                            input_source=src_id,
                            source_label=src_lbl,
                            looper_sublayout=self.looper_sublayout,
                            layout=self.layout,
                        )
            return self._emit_event("looper_pad", row=row, col=col, velocity=vel, pressed=pressed)

        if self.mode == "visualizer":
            if pressed:
                now = time.monotonic()
                hue_off = int(round(float(self.visualizer_state.get("hue_shift", 0.0)) * 8)) % 8
                ripples = list(self.visualizer_state.get("ripples") or [])
                ripples.append({
                    "row": row,
                    "col": col,
                    "vel": vel,
                    "ts": round(now, 4),
                    "color": RAINBOW_PALETTE[(col + hue_off) % 8],
                })
                self.visualizer_state["ripples"] = ripples[-12:]
                bands = list(self.visualizer_state.get("bands") or [0.45] * 8)
                while len(bands) < 8:
                    bands.append(0.3)
                bands[col] = round(min(1.0, max(float(bands[col]), vel / 127.0)), 4)
                self.visualizer_state["bands"] = bands[:8]
                self.refresh_led_grid()
                return self._emit_event(
                    "visualizer_ripple",
                    row=row,
                    col=col,
                    velocity=vel,
                    pressed=True,
                    ripples=len(self.visualizer_state["ripples"]),
                )
            return self._emit_event("visualizer_pad", row=row, col=col, velocity=vel, pressed=False)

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

        if self.mode == "mpe":
            midi_note, is_root, in_scale, _deg = self.synth_pad_to_note(row, col)
            if pressed:
                self.mpe_state["last_note"] = midi_note
                self.mpe_state["velocity"] = vel
            self.refresh_led_grid()
            c_name = self.pad_led_grid[row][col]
            self.send_midi(build_pad_led_message(row, col, LED_COLOR_INDEX.get(c_name, 0), LED_CH_SOLID))
            return self._emit_event(
                "synth_note",
                note=midi_note,
                velocity=vel,
                pressed=pressed,
                row=row,
                col=col,
                channel=channel,
                patch_id=self.synth_state["patch_id"],
                patch_name=self.synth_state["patch_name"],
                category=self.synth_state["category"],
                is_root=is_root,
                in_scale=in_scale,
            )

        if self.mode == "session":
            t_off = int(self.session_grid.get("track_offset", 0))
            s_off = int(self.session_grid.get("scene_offset", 0))
            track_idx = t_off + col
            slot_idx = s_off + (7 - row)
            tracks = self.session_grid.get("tracks") or []
            tr = tracks[track_idx] if 0 <= track_idx < len(tracks) else None
            track_id = tr.get("id") if isinstance(tr, dict) else None
            slots = (tr.get("slots") or []) if isinstance(tr, dict) else []
            slot = slots[slot_idx] if 0 <= slot_idx < len(slots) else None
            action = "release"
            if pressed:
                if isinstance(slot, dict) and slot.get("state") in ("playing", "queued", "launching", "recording", "overdubbing"):
                    action = "stop"
                    slot["state"] = "stopped"
                elif not isinstance(slot, dict) or slot.get("empty", True):
                    if isinstance(tr, dict) and tr.get("arm"):
                        action = "record"
                        if isinstance(slot, dict):
                            slot["empty"] = False
                            slot["state"] = "recording"
                    else:
                        action = "stop"
                else:
                    action = "launch"
                    slot["state"] = "playing"
                self.refresh_led_grid()
            return self._emit_event(
                "session_pad",
                row=row,
                col=col,
                track_idx=track_idx,
                slot_idx=slot_idx,
                track_id=track_id,
                action=action,
                velocity=vel,
                pressed=pressed,
                channel=channel,
            )

        if self.mode == "mixer":
            tracks = self.mixer_tracks or []
            tr = tracks[col] if 0 <= col < len(tracks) else None
            track_id = tr.get("id") if isinstance(tr, dict) else None
            action = "pad"
            new_val: Any = None
            if pressed:
                if row == 7:
                    action = "select"
                    self.selected_track_idx = col
                    for ti, item in enumerate(tracks):
                        if isinstance(item, dict):
                            item["selected"] = (ti == col)
                    new_val = col
                elif row == 2:
                    action = "mute"
                    if isinstance(tr, dict):
                        tr["mute"] = not bool(tr.get("mute", False))
                        new_val = tr["mute"]
                elif row == 1:
                    action = "solo"
                    if isinstance(tr, dict):
                        tr["solo"] = not bool(tr.get("solo", False))
                        new_val = tr["solo"]
                elif row == 0:
                    action = "arm"
                    if isinstance(tr, dict):
                        tr["arm"] = not bool(tr.get("arm", False))
                        new_val = tr["arm"]
                self.refresh_led_grid()
            return self._emit_event(
                "mixer_pad",
                row=row,
                col=col,
                track_idx=col,
                track_id=track_id,
                action=action,
                value=new_val,
                velocity=vel,
                pressed=pressed,
                channel=channel,
            )

        if self.mode == "pedalboard":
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

    # ── 8x8 RGB Pad LED Grid & Hardware Button LED Computation ───────────────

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
            # Rows 7..5: 8 visible Loop Slots (L(off+1)..L(off+8) Trigger, Arm, Mute)
            vis_slots = self.looper.slots[self.looper.slot_offset : self.looper.slot_offset + 8]
            for c, s in enumerate(vis_slots):
                color, a = s.led_color_and_anim()
                grid[7][c] = color
                anim[7][c] = a
                grid[6][c] = "amber" if s.state == "overdubbing" else ("red" if s.state == "armed" else "dim_white")
                anim[6][c] = LED_CH_PULSE_QUARTER if s.state in ("armed", "overdubbing") else LED_CH_SOLID
                grid[5][c] = "cobalt" if s.state == "muted" else ("slate" if s.has_audio else "off")
            # Row 4: Bar / Multiplier & Clear Controls (1B/1x, 2B/2x, 4B/4x, 8B/8x, CLEAR SEL, UNDO, METRO, STOP ALL)
            bm_vals = (1, 2, 4, 8)
            active_bm = self.looper.default_multiplier if self.looper.timing_mode == "freeform" else self.looper.default_bars
            for c, bm_v in enumerate(bm_vals):
                grid[4][c] = "amber" if active_bm == bm_v else "dim_white"
            sel_slot = self.looper._slot(self.looper.selected_slot)
            grid[4][4] = "crimson" if sel_slot.has_audio else "dim_white"
            grid[4][5] = "yellow"
            grid[4][6] = "amber" if self.transport_state.get("metronome") else "dim_white"
            grid[4][7] = "crimson"
            # Row 3: 1-Tap Live Instrument & Input Source Switcher
            # (3,0) DRUMS | (3,1) BASS | (3,2) LEAD | (3,3) PAD | (3,4) STR/KEY | (3,5) IN 1 | (3,6) IN 2 | (3,7) ST 1+2
            is_drums_act = (self.looper.input_source == "drums" or self.looper_sublayout == "drums")
            is_synth_act = (self.looper.input_source == "synth" or self.looper_sublayout == "synth")
            cur_cat = str(self.synth_state.get("category") or "bass")
            grid[3][0] = "crimson" if is_drums_act else "dim_white"
            grid[3][1] = "violet" if (is_synth_act and cur_cat == "bass") else "dim_white"
            grid[3][2] = "cyan" if (is_synth_act and cur_cat == "lead") else "dim_white"
            grid[3][3] = "cobalt" if (is_synth_act and cur_cat == "pad") else "dim_white"
            grid[3][4] = "emerald" if (is_synth_act and cur_cat == "strings_keys") else "dim_white"
            grid[3][5] = "green" if self.looper.input_source == "input_1" else "dim_white"
            grid[3][6] = "amber" if self.looper.input_source == "input_2" else "dim_white"
            grid[3][7] = "teal" if self.looper.input_source == "stereo_1_2" else "dim_white"

            # Rows 2, 1, 0: Sublayout-dependent ("drums" | "synth" | "pure")
            if self.looper_sublayout == "drums":
                for (r_k, c_k), spec in LOOPER_MPE_DRUM_PADS.items():
                    if self.pad_pressed[r_k][c_k]:
                        grid[r_k][c_k] = "white"
                    elif (
                        self.drum_editor_state.get("active")
                        and self.drum_editor_state.get("row") == r_k
                        and self.drum_editor_state.get("col") == c_k
                    ):
                        grid[r_k][c_k] = spec["color"]
                        anim[r_k][c_k] = LED_CH_PULSE_QUARTER
                    else:
                        grid[r_k][c_k] = spec["color"]
            elif self.looper_sublayout == "synth":
                root_col = SYNTH_CATEGORY_COLORS.get(cur_cat, "violet")
                for r_s in range(3):
                    for c_s in range(8):
                        _n, is_root, in_scale, deg_idx = self.synth_pad_to_note(r_s, c_s)
                        if self.pad_pressed[r_s][c_s]:
                            grid[r_s][c_s] = "amber"
                        elif is_root:
                            grid[r_s][c_s] = root_col
                        elif in_scale:
                            grid[r_s][c_s] = "teal" if deg_idx == 4 else "white"
                        else:
                            grid[r_s][c_s] = "dim_white"
            else:  # looper_pure
                src_colors = {
                    "drums": "crimson",
                    "synth": "violet",
                    "input_1": "green",
                    "input_2": "amber",
                    "stereo_1_2": "teal",
                    "daw_bus": "cobalt",
                    "all": "white",
                }
                for c, s in enumerate(self.looper.slots):
                    grid[2][c] = "magenta" if s.reverse else ("cyan" if s.speed < 1.0 else "dim_white")
                    grid[1][c] = src_colors.get(s.input_source or "", "dim_white")
                any_audio = any(sl.has_audio for sl in self.looper.slots)
                grid[0][0] = "brass"
                grid[0][1] = "emerald" if self.looper.timing_mode == "freeform" else "cobalt"
                grid[0][2] = "amber" if self.looper.cycle_order == "rec_overdub_play" else "emerald"
                grid[0][3] = "green" if self.looper.monitor_input else "dim_white"
                grid[0][4] = "crimson"
                grid[0][5] = "violet"
                grid[0][6] = "yellow"
                grid[0][7] = "red" if any_audio else "dim_white"

        elif self.mode == "visualizer":
            viz = self.visualizer_state
            style = str(viz.get("style") or "spectrum").lower()
            hue_off = int(round(float(viz.get("hue_shift", 0.0)) * 8)) % 8
            gain = max(0.1, min(2.0, float(viz.get("gain", 0.78))))
            speed = max(0.0, min(1.0, float(viz.get("speed", 0.55))))
            mirror = bool(viz.get("mirror", False))
            raw_bands = list(viz.get("bands") or [0.45, 0.72, 0.88, 0.65, 0.76, 0.58, 0.42, 0.30])
            bands = [max(0.0, min(1.0, float(raw_bands[i]))) if i < len(raw_bands) else 0.35 for i in range(8)]
            now = time.monotonic()
            phase = now * (1.2 + speed * 4.5)
            # Prune old ripples (> 2.5s)
            active_ripples = [
                rp for rp in (viz.get("ripples") or [])
                if isinstance(rp, dict) and (now - float(rp.get("ts", 0.0))) <= 2.5
            ][-8:]
            viz["ripples"] = active_ripples

            for r in range(8):
                for c in range(8):
                    col_idx = (7 - c) if mirror else c
                    if style == "spiral":
                        dy = r - 3.5
                        dx = col_idx - 3.5
                        ang = (math.atan2(dy, dx) + math.pi) / (2.0 * math.pi)
                        dist = math.hypot(dx, dy)
                        idx = int(ang * 8.0 + dist * 0.9 + phase * 0.6 + hue_off) % 8
                        grid[r][c] = RAINBOW_PALETTE[idx]
                    elif style == "plasma":
                        v = (
                            math.sin(col_idx * 0.75 + phase)
                            + math.sin(r * 0.75 - phase * 0.8)
                            + math.sin((col_idx + r) * 0.5 + phase * 0.6)
                        )
                        idx = int(round(((v + 3.0) / 6.0) * 8.0) + hue_off) % 8
                        grid[r][c] = RAINBOW_PALETTE[idx]
                    elif style == "vu":
                        h = bands[col_idx] * gain
                        lit = max(1, min(8, int(round(h * 8))))
                        if r < lit:
                            vu_pal = ("emerald", "emerald", "lime", "yellow", "yellow", "orange", "orange", "crimson")
                            grid[r][c] = vu_pal[r]
                            if r == lit - 1 and h >= 0.85:
                                anim[r][c] = LED_CH_PULSE_QUARTER
                        else:
                            grid[r][c] = "cobalt" if (c % 2 == 0) else "violet"
                    elif style == "ripple":
                        if active_ripples:
                            rp = active_ripples[-1]
                            dist = math.hypot(r - float(rp.get("row", 3.5)), c - float(rp.get("col", 3.5)))
                            age = max(0.0, now - float(rp.get("ts", now)))
                            wave = dist - age * (3.5 + speed * 4.0)
                        else:
                            dist = math.hypot(r - 3.5, c - 3.5)
                            wave = dist - phase
                        idx = int(round(wave * 1.4) + hue_off) % 8
                        grid[r][c] = RAINBOW_PALETTE[idx]
                    else:  # spectrum
                        h = bands[col_idx] * gain
                        lit = max(1, min(8, int(round(h * 8))))
                        if r < lit:
                            grid[r][c] = RAINBOW_PALETTE[(col_idx + hue_off) % 8]
                            if r == lit - 1 and h >= 0.8:
                                anim[r][c] = LED_CH_PULSE_QUARTER
                        else:
                            grid[r][c] = RAINBOW_PALETTE[(col_idx + hue_off + 4) % 8]

                    # Overlay live ripple rings across any visualizer style
                    for rp in active_ripples:
                        age = max(0.0, now - float(rp.get("ts", now)))
                        ring_r = age * (3.5 + speed * 4.0)
                        dist = math.hypot(r - float(rp.get("row", 0)), c - float(rp.get("col", 0)))
                        if abs(dist - ring_r) < 0.75:
                            grid[r][c] = RAINBOW_PALETTE[(int(round(dist)) + hue_off) % 8]
                            anim[r][c] = LED_CH_PULSE_QUARTER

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
            # Full 64-pad Scale-Locked MPE Synth keyboard (Push 3 4ths layout)
            cur_cat = str(self.synth_state.get("category") or "bass")
            root_col = SYNTH_CATEGORY_COLORS.get(cur_cat, "violet")
            for r in range(8):
                for c in range(8):
                    _n, is_root, in_scale, deg_idx = self.synth_pad_to_note(r, c)
                    if self.pad_pressed[r][c]:
                        grid[r][c] = "amber"
                    elif is_root:
                        grid[r][c] = root_col
                    elif in_scale:
                        grid[r][c] = "teal" if deg_idx == 4 else "white"
                    else:
                        grid[r][c] = "dim_white"

        elif self.mode == "mixer":
            # 8 columns = 8 mixer tracks; row 7 = track select, rows 3..6 = level meter, row 2 = Mute, row 1 = Solo, row 0 = Arm
            track_cols = ("crimson", "amber", "yellow", "emerald", "cyan", "cobalt", "violet", "magenta")
            tracks = self.mixer_tracks or []
            if tracks:
                for c in range(8):
                    if c >= len(tracks):
                        continue
                    tr = tracks[c]
                    tcol = _color_to_led_name(tr.get("color"), track_cols[c])
                    grid[7][c] = "white" if tr.get("selected") or c == self.selected_track_idx else tcol
                    grid[2][c] = "amber" if tr.get("mute") else "dim_white"
                    grid[1][c] = "cyan" if tr.get("solo") else "dim_white"
                    grid[0][c] = "crimson" if tr.get("arm") else "dim_white"
                    lvl = max(0.0, min(1.0, float(tr.get("level", 0.0) or 0.0)))
                    lit_rows = int(round(lvl * 4.0))
                    for mr in range(lit_rows):
                        grid[3 + mr][c] = "crimson" if mr == 3 else ("amber" if mr == 2 else "emerald")
            else:
                for c in range(8):
                    grid[7][c] = track_cols[c]
                    grid[2][c] = "amber"
                    grid[1][c] = "cyan"
                    grid[0][c] = "crimson"

        elif self.mode == "session":
            # 8x8 real Session clip grid (row 7 = Scene 1 down to row 0 = Scene 8; cols 0..7 = Tracks)
            track_cols = ("crimson", "amber", "yellow", "emerald", "cyan", "cobalt", "violet", "magenta")
            tracks = self.session_grid.get("tracks") or []
            t_off = int(self.session_grid.get("track_offset", 0))
            s_off = int(self.session_grid.get("scene_offset", 0))
            if tracks:
                for c in range(8):
                    ti = t_off + c
                    if ti >= len(tracks):
                        continue
                    tr = tracks[ti]
                    tcol = _color_to_led_name(tr.get("color"), track_cols[c])
                    slots = tr.get("slots") or []
                    for r in range(8):
                        si = s_off + (7 - r)
                        slot = slots[si] if si < len(slots) else None
                        if not isinstance(slot, dict) or slot.get("empty", True):
                            grid[r][c] = "crimson" if tr.get("arm") else "off"
                        else:
                            st_s = str(slot.get("state") or "stopped").lower()
                            if st_s == "playing":
                                grid[r][c] = "green"
                                anim[r][c] = LED_CH_PULSE_QUARTER
                            elif st_s in ("queued", "launching"):
                                grid[r][c] = "lime"
                                anim[r][c] = LED_CH_BLINK_FAST
                            elif st_s in ("recording", "overdubbing"):
                                grid[r][c] = "red"
                                anim[r][c] = LED_CH_BLINK_FAST
                            elif st_s == "stopping":
                                grid[r][c] = "amber"
                                anim[r][c] = LED_CH_BLINK_FAST
                            else:
                                grid[r][c] = _color_to_led_name(slot.get("color"), tcol)
            else:
                for r in range(8):
                    for c in range(8):
                        grid[r][c] = "off"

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

    def push_button_leds_to_hardware(self, transport_state: Optional[Dict[str, Any]] = None) -> int:
        """Sync Ableton-Live-parity Push 3 physical button LEDs (Transport, Mode, Setup, Upper/Lower LCD)."""
        with self._lock:
            if isinstance(transport_state, dict):
                for k in ("playing", "recording", "metronome", "mute", "solo", "automation", "accent", "fixed_length", "lock"):
                    if k in transport_state:
                        self.transport_state[k] = bool(transport_state[k])

            ts = self.transport_state
            playing = bool(ts.get("playing", False))
            looper_rec = any(s.state in ("recording", "overdubbing") for s in self.looper.slots)
            recording = bool(ts.get("recording", False) or looper_rec)
            options_open = bool(self.pedalboard_state.get("options_open", False))
            pb_view = str(self.pedalboard_state.get("view") or "single")

            btn_specs: Dict[int, Tuple[str, int]] = {
                # Transport & Recording
                BUTTON_NAME_TO_CC["play"]: ("green" if playing else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["record"]: ("red" if recording else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["metronome"]: (
                    "amber" if ts.get("metronome") else "dim_white",
                    LED_CH_PULSE_QUARTER if (ts.get("metronome") and playing) else LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["automation"]: ("red" if ts.get("automation") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["fixed_length"]: ("amber" if ts.get("fixed_length") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["tap_tempo"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["capture"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["new"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["duplicate"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["quantize"]: (
                    ("emerald" if self.looper.timing_mode == "freeform" else "cobalt") if self.mode == "looper" else "dim_white",
                    LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["double_loop"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["delete"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["undo"]: (
                    "amber" if (self.mode == "looper" and len(self.looper.slots[self.looper.selected_slot].undo_stack) > 0) else "dim_white",
                    LED_CH_SOLID,
                ),
                # Track / Mix / Utility
                BUTTON_NAME_TO_CC["mute"]: ("amber" if ts.get("mute") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["solo"]: ("cobalt" if ts.get("solo") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["lock"]: ("cyan" if ts.get("lock") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["accent"]: ("amber" if ts.get("accent") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["stop_clip"]: ("dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["master"]: ("dim_white", LED_CH_SOLID),
                # Setup / Options & View Layout
                BUTTON_NAME_TO_CC["setup"]: (
                    "white" if options_open else "dim_white",
                    LED_CH_PULSE_QUARTER if options_open else LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["layout"]: (
                    "cyan" if pb_view == "board" else ("amber" if pb_view == "closeup" else "dim_white"),
                    LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["clip"]: (
                    "amber" if (self.mode == "pedalboard" and pb_view == "closeup") else "dim_white",
                    LED_CH_SOLID,
                ),
                # Active Mode buttons
                BUTTON_NAME_TO_CC["device"]: ("white" if self.mode == "pedalboard" else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["mix"]: ("white" if self.mode == "mixer" else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["session"]: ("white" if self.mode == "session" else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["note"]: ("white" if self.mode in ("mpe", "drummer") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["user"]: ("white" if self.mode in ("dj", "morph", "visualizer") else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["repeat"]: ("white" if self.mode == "looper" else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["add_device"]: (
                    "cyan" if (self.mode == "looper" and self.looper.fx_mode == "track") else ("white" if self.mode == "looper" else "dim_white"),
                    LED_CH_PULSE_QUARTER if (self.mode == "looper" and self.looper.fx_mode == "track") else LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["master"]: (
                    "magenta" if (self.mode == "looper" and self.looper.fx_mode == "master") else ("white" if self.mode == "looper" else "dim_white"),
                    LED_CH_PULSE_QUARTER if (self.mode == "looper" and self.looper.fx_mode == "master") else LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["browse"]: ("white" if self.mode == "review" else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["convert"]: ("white" if self.mode == "modular" else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["scale"]: (
                    "cyan" if self.synth_state.get("scale_menu_open") else ("cobalt" if self.mode == "mpe" else "dim_white"),
                    LED_CH_PULSE_QUARTER if self.synth_state.get("scale_menu_open") else LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["shift"]: ("white" if self.shift_held else "dim_white", LED_CH_SOLID),
                BUTTON_NAME_TO_CC["page_left"]: (
                    "white" if (self.looper.slot_offset > 0 if self.mode == "looper" else self.bank > 0) else "dim_white",
                    LED_CH_SOLID,
                ),
                BUTTON_NAME_TO_CC["page_right"]: (
                    "emerald" if (self.mode == "looper" and len(self.looper.slots) < self.looper.MAX_SLOTS) else ("white" if self.bank < 7 else "dim_white"),
                    LED_CH_SOLID,
                ),
            }

            # Upper LCD Buttons (CC 20..27)
            drum_ed_open = bool(self.drum_editor_state.get("active", False))
            drum_ed_page = int(self.drum_editor_state.get("page", 0))
            scale_open = bool(self.synth_state.get("scale_menu_open", False))
            for i, cc in enumerate(UPPER_DISPLAY_BUTTON_CCS):
                if options_open:
                    c_name = "white" if i == int(self.pedalboard_state.get("options_index", 0)) else "cyan"
                    c_anim = LED_CH_SOLID
                elif scale_open:
                    naturals = ("C", "D", "E", "F", "G", "A", "B")
                    cur_r = str(self.synth_state.get("root") or "A")
                    if i == 7:
                        c_name = "crimson"
                    elif i < 7 and cur_r.startswith(naturals[i]):
                        c_name = "violet" if "#" in cur_r else "cyan"
                    else:
                        c_name = "dim_white"
                    c_anim = LED_CH_SOLID
                elif drum_ed_open:
                    if i in (0, 1, 2):
                        c_name = "white" if i == drum_ed_page else "amber"
                    elif i == 7:
                        c_name = "crimson"
                    else:
                        c_name = "dim_white"
                    c_anim = LED_CH_SOLID
                elif self.mode == "looper":
                    if self.looper.fx_mode == "track":
                        vis_s = self.looper.visible_slot_index(i)
                        c_name = "cyan" if vis_s == self.looper.selected_slot else "dim_white"
                        c_anim = LED_CH_SOLID
                    elif self.looper.fx_mode == "master":
                        c_name = "magenta"
                        c_anim = LED_CH_SOLID
                    else:
                        c_name, c_anim = self.looper._slot(self.looper.visible_slot_index(i)).led_color_and_anim()
                elif self.mode == "visualizer":
                    c_name = RAINBOW_PALETTE[i % 8]
                    c_anim = LED_CH_SOLID
                else:
                    c_name = "white" if i == self.selected_device_idx else "dim_white"
                    c_anim = LED_CH_SOLID
                btn_specs[cc] = (c_name, c_anim)

            # Lower LCD Buttons (CC 102..109)
            for i, cc in enumerate(LOWER_DISPLAY_BUTTON_CCS):
                if scale_open:
                    fav_scales = ("minor", "major", "dorian", "pentatonic_minor", "harmonic_minor")
                    cur_s = str(self.synth_state.get("scale") or "minor")
                    if i < 5:
                        c_name = "cyan" if cur_s == fav_scales[i] else "dim_white"
                    elif i == 5:
                        c_name = "amber"
                    elif i == 6:
                        c_name = "emerald" if self.synth_state.get("in_key", True) else "violet"
                    else:
                        c_name = "crimson"
                    c_anim = LED_CH_SOLID
                elif self.mode == "looper":
                    if self.looper.fx_mode in ("track", "master"):
                        byp = self.looper.master_fx_bypass if self.looper.fx_mode == "master" else self.looper._slot(self.looper.selected_slot).fx_bypass
                        if i == 0:
                            c_name, c_anim = ("crimson" if byp else "emerald"), LED_CH_SOLID
                        elif i == 1:
                            c_name, c_anim = "amber", LED_CH_SOLID
                        elif i == 2:
                            c_name, c_anim = ("cyan" if self.looper.fx_mode == "master" else "magenta"), LED_CH_SOLID
                        elif i == 3 and self.looper.fx_mode == "master":
                            c_name, c_anim = "orange", LED_CH_SOLID
                        elif i == 7:
                            c_name, c_anim = "crimson", LED_CH_SOLID
                        else:
                            c_name, c_anim = "dim_white", LED_CH_SOLID
                    else:
                        sl = self.looper._slot(self.looper.visible_slot_index(i))
                        if sl.state == "muted":
                            c_name, c_anim = "cobalt", LED_CH_PULSE_QUARTER
                        elif sl.state == "playing":
                            c_name, c_anim = "green", LED_CH_SOLID
                        elif sl.state == "recording":
                            c_name, c_anim = "red", LED_CH_SOLID
                        elif sl.state == "overdubbing":
                            c_name, c_anim = "amber", LED_CH_SOLID
                        else:
                            c_name, c_anim = "dim_white", LED_CH_SOLID
                else:
                    c_name = "amber" if i == self.selected_track_idx else "dim_white"
                    c_anim = LED_CH_SOLID
                btn_specs[cc] = (c_name, c_anim)

            sent = 0
            leds_snapshot: Dict[str, Dict[str, Any]] = {}
            for cc, (cname, canim) in btn_specs.items():
                idx = LED_COLOR_INDEX.get(cname, 0)
                self.send_midi(build_button_led_message(cc, idx, canim))
                key = BUTTON_CCS.get(cc, f"cc_{cc}")
                leds_snapshot[key] = {"cc": cc, "color": cname, "index": idx, "anim": canim}
                sent += 1
            self.button_leds = leds_snapshot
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
                        if self.looper.timing_mode == "freeform":
                            bm_lbls = ("1×", "2×", "4×", "8×")
                        else:
                            bm_lbls = ("1B", "2B", "4B", "8B")
                        label = (*bm_lbls, "CLR SEL", "UNDO", "METRO", "STOP ALL")[c]
                    elif r == 3:
                        label = ("DRUMS", "BASS", "LEAD", "PAD", "STR/KEY", "IN 1", "IN 2", "ST 1+2")[c]
                    elif self.looper_sublayout == "drums" and (r, c) in LOOPER_MPE_DRUM_PADS:
                        label = LOOPER_MPE_DRUM_PADS[(r, c)]["label"]
                    elif self.looper_sublayout == "synth" and r in (0, 1, 2):
                        n_s, _ir, _is, _d = self.synth_pad_to_note(r, c)
                        label = midi_note_to_name(n_s)
                    elif self.looper_sublayout == "pure":
                        if r == 2:
                            sl_p = self.looper.slots[c]
                            label = "REV" if sl_p.reverse else ("0.5×" if sl_p.speed < 1.0 else "1×")
                        elif r == 1:
                            sl_p = self.looper.slots[c]
                            label = (sl_p.source_label or sl_p.input_source or "AUTO")[:8].upper()
                        elif r == 0:
                            tm_lbl = "FREE" if self.looper.timing_mode == "freeform" else "GRID"
                            ord_lbl = "R→O" if self.looper.cycle_order == "rec_overdub_play" else "R→P"
                            mon_lbl = "MON ON" if self.looper.monitor_input else "MON IN"
                            label = ("LIVE RIG", tm_lbl, ord_lbl, mon_lbl, "DRUMS", "SYNTH", "UNDO", "CLR ALL")[c]
                elif self.mode == "mpe":
                    n_m, _ir, _is, _d = self.synth_pad_to_note(r, c)
                    label = midi_note_to_name(n_m)
                elif self.mode == "visualizer":
                    if r == 7:
                        label = ("SPEC", "SPIR", "PLAS", "VU", "RIPP", "GAIN", "HUE", "MIRR")[c]
                    elif r == 0:
                        bands = self.visualizer_state.get("bands") or []
                        bv = int(round(float(bands[c]) * 100)) if c < len(bands) else 0
                        label = f"B{c + 1} {bv}%"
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
                elif self.mode == "session":
                    tracks = self.session_grid.get("tracks") or []
                    ti = int(self.session_grid.get("track_offset", 0)) + c
                    si = int(self.session_grid.get("scene_offset", 0)) + (7 - r)
                    if ti < len(tracks):
                        slots = tracks[ti].get("slots") or []
                        slot = slots[si] if si < len(slots) else None
                        if isinstance(slot, dict) and not slot.get("empty", True):
                            label = (str(slot.get("name") or f"S{si + 1}"))[:7]
                elif self.mode == "mixer":
                    tracks = self.mixer_tracks or []
                    if r == 7:
                        label = (str(tracks[c].get("name") or f"T{c + 1}") if c < len(tracks) else f"T{c + 1}")[:7]
                    elif r == 2:
                        label = "MUTE"
                    elif r == 1:
                        label = "SOLO"
                    elif r == 0:
                        label = "ARM"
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
                "layout": self.layout,
                "available_layouts": list(PUSH_LAYOUTS),
                "looper_sublayout": self.looper_sublayout,
                "auto_switch": self.auto_switch,
                "bank": self.bank,
                "selected_device_idx": self.selected_device_idx,
                "selected_track_idx": self.selected_track_idx,
                "shift_held": self.shift_held,
                "touched_encoders": list(self.touched_encoders),
                "last_touched_encoder": self.last_touched_encoder,
                "active_dj_fx": sorted(self.active_dj_fx),
                "mpe": dict(self.mpe_state),
                "synth": {
                    **self.synth_state,
                    "categories": list(SYNTH_PATCH_CATALOG.keys()),
                    "category_patches": list(SYNTH_PATCH_CATALOG.get(str(self.synth_state.get("category") or "bass"), ())),
                },
                "drum_editor": {
                    **self.drum_editor_state,
                    "page_names": list(self.drum_editor_state["page_names"]),
                    "params": dict(self.drum_editor_state["params"]),
                    "pages": [
                        {"page": pg["page"], "name": pg["name"], "params": [dict(p) for p in pg["params"]]}
                        for pg in DRUM_EDITOR_PAGES
                    ],
                },
                "looper": self.looper.to_dict(),
                "pedalboard": dict(self.pedalboard_state),
                "options": self.get_options_summary(),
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
                "visualizer": {
                    **self.visualizer_state,
                    "styles": list(self.visualizer_state["styles"]),
                    "bands": list(self.visualizer_state["bands"]),
                    "ripples": list(self.visualizer_state["ripples"]),
                },
                "external": {
                    **self.external_state,
                    "cc_map": dict(self.external_state["cc_map"]),
                },
                "controllers": self.list_detected_controllers(),
                "transport": dict(self.transport_state),
                "recent_midi": list(self._recent_midi),
                "midi_in": self._connected_in,
                "midi_out": self._connected_out,
                "external_midi_inputs": list(self._connected_external_ins),
                "mappings": dict(self.mappings),
                "led_grid": self.get_led_grid_payload(),
                "event_seq": self._event_seq,
            }
