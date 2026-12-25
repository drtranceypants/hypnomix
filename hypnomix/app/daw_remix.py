"""HypnoMix Studio · Genre-Extensible Dubstep/EDM Remix Engine & Ableton .als Exporter.

Provides:
  1. Strict DAW gating (`is_generative_allowed`): allowed in HypnoMix Studio ("ardour")
     and Ableton Live ("live"), strictly disabled in REAPER ("reaper").
  2. Declarative `GENRE_PROFILES` registry with Dubstep / EDM (4 sub-styles, default
     `melodic_chill`) enabled in V1, plus coming-soon placeholders for future genres.
  3. Local synth & AI model palette scanner (`scan_synth_palette`).
  4. Song analysis (`analyze_song`) reusing `hypnomix.ears` when audio is given, with
     a fast deterministic fallback when only BPM/key/bars are supplied.
  5. Full remix builder (`build_remix`) emitting editable MIDI tracks, continuous
     automation curves, DAW-tailored synth/FX recommendations, and hybrid/audio AI
     accompaniment plans (with mandatory 120 Hz high-pass for AI bass/accompaniment).
  6. Ableton Live `.als` exporter (`export_ableton_als`) writing valid gzipped Live 12
     XML with tempo, MIDI tracks/notes, Arrangement locators, and `<AutomationEnvelopes>`
     `<FloatEvent>` curves to a new file path (never overwriting originals).
"""
from __future__ import annotations

import contextlib
import gzip
import hashlib
import importlib
import importlib.util
import math
import os
import random
import re
import sys
import tempfile
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from hypnomix.app import daw_generate as DG

try:
    from hypnomix.app import daw_palette as DP
except Exception:  # pragma: no cover - graceful fallback when daw_palette is unavailable
    DP = None  # type: ignore[assignment]

class _LazyModule:
    """Imports a heavy module (librosa / scipy) on first attribute use, so cheap calls such as
    GET /api/daw/remix/status don't pay ~1 s of imports. A module that fails to import acts as
    absent: hasattr() is False, as with the old `DH = None` fallback."""

    def __init__(self, name: str) -> None:
        self._name, self._mod, self._failed = name, None, False

    def __getattr__(self, attr: str) -> Any:
        if self._mod is None and not self._failed:
            try:
                self._mod = importlib.import_module(self._name)
            except Exception:  # pragma: no cover - graceful fallback when the module is unavailable
                self._failed = True
        if self._mod is None:
            raise AttributeError(attr)
        return getattr(self._mod, attr)


DH: Any = _LazyModule("hypnomix.app.daw_harmonic")
from hypnomix.app.scale_snap import quantize_midi_to_scale  # noqa: E402  (light: no audio libraries)

# daw_render (scipy / pyloudnorm) is imported by render_stems on first use
DREN = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# 1. Strict DAW gating
# ---------------------------------------------------------------------------

_DAW_ALIASES: dict[str, str] = {
    "ardour": "ardour",
    "studio": "ardour",
    "hypnomix": "ardour",
    "hypnomix studio": "ardour",
    "hypnomix daw": "ardour",
    "live": "live",
    "ableton": "live",
    "ableton live": "live",
    "reaper": "reaper",
    "other": "other",
}


def _normalize_daw(raw: str | None) -> str:
    if not raw:
        return ""
    low = str(raw).strip().lower()
    return _DAW_ALIASES.get(low, low)


def is_generative_allowed(daw_name: str | None = None) -> tuple[bool, str]:
    """Return `(allowed, active_daw)`.

    Strictly disabled for REAPER (`(False, "reaper")`).
    Allowed for HypnoMix Studio (`"ardour"`), Ableton Live (`"live"`), or unset
    (defaults to `"ardour"`).
    """
    active = _normalize_daw(daw_name)
    if not active:
        try:
            from hypnomix.workflow import prefs as P
            active = _normalize_daw(P.daw())
        except Exception:
            active = ""
    if active == "reaper":
        return False, "reaper"
    return True, active or "ardour"


# ---------------------------------------------------------------------------
# 2. Declarative Genre Registry (V1: Dubstep / EDM + extensible placeholders)
# ---------------------------------------------------------------------------

GENRE_PROFILES: dict[str, dict[str, Any]] = {
    "dubstep": {
        "id": "dubstep",
        "label": "Dubstep / EDM",
        "enabled": True,
        "coming_soon": False,
        "default_substyle": "melodic_chill",
        "default_bpm": 140,
        "bpm_range": [138, 152],
        "swing_pct": 8.0,
        "bass_crossover_hz": 110,
        "voicing_style": "open_spread_7th_9th_sus2",
        "drum_grid": {
            "feel": "half_time",
            "kick_beats": [0.0, 1.5, 3.25],
            "snare_beats": [2.0],
            "hat_subdivision": 16,
            "ghost_perc_vel": [30, 55],
            "pre_drop_vacuum_beats": 1.0,
        },
        "plugin_roles": {
            "drums": ["drums", "sidechain_fx", "color_fx"],
            "sub_bass": ["sub_bass", "filter_fx", "sidechain_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "sidechain_fx", "color_fx"],
            "pad": ["chords_pad", "space_fx", "filter_fx", "sidechain_fx"],
            "fx": ["lead_arp", "space_fx", "filter_fx"],
        },
        "substyles": {
            "melodic_chill": {
                "id": "melodic_chill",
                "label": "Chill / Atmospheric Melodic Dubstep",
                "bpm": 140,
                "half_time": True,
                "description": (
                    "Lush spread 7th/9th pads, ValhallaSupermassive washout-to-hard-cut, "
                    "110 Hz split mono sub + smooth Reese/wobble, 80% original stem preservation."
                ),
                "preserve_default": 0.80,
                "filter_sweep_default": 0.65,
                "sidechain_default": 0.55,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.62,
                "drum_feel": "melodic_halftime",
                "bass_style": "smooth_reese",
                "pad_wash": 0.85,
                "swing_pct": 8.0,
                "bass_crossover_hz": 110,
                "voicing_style": "open_spread_7th_9th_sus2",
            },
            "deep_atmospheric": {
                "id": "deep_atmospheric",
                "label": "Deep / Minimal Dubstep",
                "bpm": 140,
                "half_time": True,
                "description": "Heavy mono sub, sparse rim/snare, dark filter sweeps.",
                "preserve_default": 0.70,
                "filter_sweep_default": 0.75,
                "sidechain_default": 0.50,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 0, 5, 4],
                "prog_major": [0, 5, 3, 4],
                "seventh": False,
                "energy": 0.52,
                "drum_feel": "minimal_deep",
                "bass_style": "deep_sub",
                "pad_wash": 0.70,
                "swing_pct": 6.0,
                "bass_crossover_hz": 110,
                "voicing_style": "open_spread_sus2_5th",
            },
            "future_bass": {
                "id": "future_bass",
                "label": "Future Bass / Melodic Drop",
                "bpm": 145,
                "half_time": True,
                "description": "Supersaw 7th/9th chord swells, sidechain pump, vocal chops.",
                "preserve_default": 0.75,
                "filter_sweep_default": 0.70,
                "sidechain_default": 0.82,
                "wobble_rate_default": "1/8",
                "prog_minor": [5, 6, 0, 2],
                "prog_major": [3, 4, 5, 0],
                "seventh": True,
                "energy": 0.78,
                "drum_feel": "future_bass",
                "bass_style": "supersaw_swell",
                "pad_wash": 0.65,
                "swing_pct": 9.0,
                "bass_crossover_hz": 110,
                "voicing_style": "open_spread_7th_9th_supersaw",
            },
            "heavy_brostep": {
                "id": "heavy_brostep",
                "label": "Heavy / Brostep",
                "bpm": 150,
                "half_time": True,
                "description": "Aggressive mid-bass wobbles/growls, punchy snare, intense drops.",
                "preserve_default": 0.45,
                "filter_sweep_default": 0.90,
                "sidechain_default": 0.85,
                "wobble_rate_default": "dynamic",
                "prog_minor": [0, 0, 5, 6],
                "prog_major": [0, 5, 0, 6],
                "seventh": False,
                "energy": 0.95,
                "drum_feel": "heavy_brostep",
                "bass_style": "aggressive_growl",
                "pad_wash": 0.35,
                "swing_pct": 4.0,
                "bass_crossover_hz": 110,
                "voicing_style": "open_power_sus2",
            },
        },
    },
    "house": {
        "id": "house",
        "label": "House / Deep House",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "deep_house",
        "default_bpm": 124,
        "bpm_range": [118, 128],
        "swing_pct": 12.0,
        "bass_crossover_hz": 100,
        "voicing_style": "jazzy_9th_house_stabs",
        "drum_grid": {
            "feel": "four_on_the_floor",
            "kick_beats": [0.0, 1.0, 2.0, 3.0],
            "snare_beats": [1.0, 3.0],
            "hat_offbeats": [0.5, 1.5, 2.5, 3.5],
            "hat_subdivision": 16,
            "ghost_perc_vel": [32, 58],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "sidechain_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "sidechain_fx"],
            "pad": ["chords_pad", "space_fx", "sidechain_fx"],
            "fx": ["lead_arp", "space_fx", "filter_fx"],
        },
        "substyles": {
            "deep_house": {
                "id": "deep_house",
                "label": "Deep / Melodic House",
                "bpm": 124,
                "half_time": False,
                "preserve_default": 0.78,
                "filter_sweep_default": 0.60,
                "sidechain_default": 0.70,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 5, 3, 4],
                "seventh": True,
                "energy": 0.68,
                "drum_feel": "four_on_the_floor",
                "bass_style": "organ_sub_bounce",
                "pad_wash": 0.72,
            },
        },
    },
    "dnb": {
        "id": "dnb",
        "label": "Drum & Bass",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "liquid_dnb",
        "default_bpm": 174,
        "bpm_range": [168, 178],
        "swing_pct": 4.0,
        "bass_crossover_hz": 110,
        "voicing_style": "liquid_maj7_add9",
        "drum_grid": {
            "feel": "two_step_breakbeat",
            "kick_beats": [0.0, 2.5],
            "snare_beats": [1.0, 3.0],
            "ghost_snare_beats": [1.75, 2.25, 3.75],
            "hat_subdivision": 16,
            "ghost_perc_vel": [35, 60],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "filter_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "color_fx"],
            "pad": ["chords_pad", "space_fx", "sidechain_fx"],
            "fx": ["lead_arp", "space_fx", "filter_fx"],
        },
        "substyles": {
            "liquid_dnb": {
                "id": "liquid_dnb",
                "label": "Liquid Drum & Bass",
                "bpm": 174,
                "half_time": False,
                "preserve_default": 0.75,
                "filter_sweep_default": 0.65,
                "sidechain_default": 0.60,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.80,
                "drum_feel": "two_step_breakbeat",
                "bass_style": "liquid_reese",
                "pad_wash": 0.80,
            },
        },
    },
    "lofi": {
        "id": "lofi",
        "label": "Lo-Fi Chill",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "dusty_chillhop",
        "default_bpm": 82,
        "bpm_range": [70, 92],
        "swing_pct": 22.0,
        "bass_crossover_hz": 90,
        "voicing_style": "dusty_rhodes_m9_11",
        "drum_grid": {
            "feel": "swung_boom_bap",
            "kick_beats": [0.0, 1.75, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [28, 48],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "color_fx", "space_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "dusty_chillhop": {
                "id": "dusty_chillhop",
                "label": "Dusty Chillhop / Study Beats",
                "bpm": 82,
                "half_time": False,
                "preserve_default": 0.82,
                "filter_sweep_default": 0.40,
                "sidechain_default": 0.35,
                "wobble_rate_default": "1/4",
                "prog_minor": [1, 4, 0, 5],
                "prog_major": [1, 4, 0, 5],
                "seventh": True,
                "energy": 0.40,
                "drum_feel": "swung_boom_bap",
                "bass_style": "warm_sine_sub",
                "pad_wash": 0.65,
            },
        },
    },
    "synthwave": {
        "id": "synthwave",
        "label": "Synthwave / Retrowave",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "outrun_night",
        "default_bpm": 112,
        "bpm_range": [96, 122],
        "swing_pct": 2.0,
        "bass_crossover_hz": 100,
        "voicing_style": "analog_poly_sus4_add9",
        "drum_grid": {
            "feel": "gated_80s_drive",
            "kick_beats": [0.0, 1.0, 2.0, 3.0],
            "snare_beats": [1.0, 3.0],
            "tom_fill_beats": [3.25, 3.5, 3.75],
            "hat_subdivision": 16,
            "ghost_perc_vel": [35, 58],
        },
        "plugin_roles": {
            "drums": ["drums", "space_fx", "color_fx"],
            "sub_bass": ["sub_bass", "filter_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "color_fx"],
            "pad": ["chords_pad", "space_fx", "color_fx"],
            "fx": ["lead_arp", "space_fx"],
        },
        "substyles": {
            "outrun_night": {
                "id": "outrun_night",
                "label": "Outrun / Midnight Analog",
                "bpm": 112,
                "half_time": False,
                "preserve_default": 0.72,
                "filter_sweep_default": 0.65,
                "sidechain_default": 0.55,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.72,
                "drum_feel": "gated_80s_drive",
                "bass_style": "rolling_16th_analog",
                "pad_wash": 0.75,
            },
        },
    },
    "trap": {
        "id": "trap",
        "label": "Trap / 808",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "melodic_trap",
        "default_bpm": 140,
        "bpm_range": [130, 160],
        "swing_pct": 6.0,
        "bass_crossover_hz": 95,
        "voicing_style": "dark_minor_bell_triads_7th",
        "drum_grid": {
            "feel": "half_time_808",
            "kick_beats": [0.0, 0.75, 2.5],
            "snare_beats": [2.0],
            "hat_subdivision": 16,
            "hat_roll_subdivision": 32,
            "ghost_perc_vel": [30, 52],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "filter_fx"],
            "pad": ["chords_pad", "space_fx"],
            "fx": ["lead_arp", "space_fx"],
        },
        "substyles": {
            "melodic_trap": {
                "id": "melodic_trap",
                "label": "Melodic / Atmospheric Trap",
                "bpm": 140,
                "half_time": True,
                "preserve_default": 0.75,
                "filter_sweep_default": 0.55,
                "sidechain_default": 0.50,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 5, 4, 5],
                "prog_major": [0, 5, 3, 4],
                "seventh": True,
                "energy": 0.74,
                "drum_feel": "half_time_808",
                "bass_style": "glide_808",
                "pad_wash": 0.68,
            },
        },
    },
    "ambient": {
        "id": "ambient",
        "label": "Ambient / Cinematic",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "cinematic_drift",
        "default_bpm": 76,
        "bpm_range": [60, 90],
        "swing_pct": 0.0,
        "bass_crossover_hz": 80,
        "voicing_style": "cinematic_open_5th_add9",
        "drum_grid": {
            "feel": "sparse_cinematic",
            "kick_beats": [0.0],
            "snare_beats": [],
            "hat_subdivision": 4,
            "ghost_perc_vel": [24, 42],
        },
        "plugin_roles": {
            "drums": ["drums", "space_fx"],
            "sub_bass": ["sub_bass", "filter_fx"],
            "wobble_bass": ["mid_bass", "space_fx"],
            "pad": ["chords_pad", "space_fx", "filter_fx"],
            "fx": ["space_fx", "filter_fx"],
        },
        "substyles": {
            "cinematic_drift": {
                "id": "cinematic_drift",
                "label": "Cinematic / Shimmer Drift",
                "bpm": 76,
                "half_time": True,
                "preserve_default": 0.88,
                "filter_sweep_default": 0.50,
                "sidechain_default": 0.15,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 3, 5, 4],
                "seventh": True,
                "energy": 0.30,
                "drum_feel": "sparse_cinematic",
                "bass_style": "deep_drone_sub",
                "pad_wash": 0.95,
            },
        },
    },
    "rock": {
        "id": "rock",
        "label": "Rock / Classic Rock",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "classic_rock",
        "default_bpm": 120,
        "bpm_range": [95, 145],
        "swing_pct": 2.0,
        "bass_crossover_hz": 100,
        "voicing_style": "open_power_5th_triads",
        "drum_grid": {
            "feel": "rock_backbeat",
            "kick_beats": [0.0, 2.0, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [35, 60],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx", "color_fx"],
            "fx": ["lead_arp", "space_fx"],
        },
        "substyles": {
            "classic_rock": {
                "id": "classic_rock",
                "label": "Classic / Arena Rock",
                "bpm": 120,
                "half_time": False,
                "preserve_default": 0.78,
                "filter_sweep_default": 0.35,
                "sidechain_default": 0.25,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 6, 4],
                "prog_major": [0, 3, 4, 0],
                "seventh": False,
                "energy": 0.80,
                "drum_feel": "rock_backbeat",
                "bass_style": "rock_picked",
                "pad_wash": 0.45,
            },
        },
    },
    "alternative": {
        "id": "alternative",
        "label": "Alternative / Indie Rock",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "indie_alt",
        "default_bpm": 116,
        "bpm_range": [92, 138],
        "swing_pct": 4.0,
        "bass_crossover_hz": 100,
        "voicing_style": "indie_add9_sus2",
        "drum_grid": {
            "feel": "indie_alt",
            "kick_beats": [0.0, 1.5, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [32, 56],
        },
        "plugin_roles": {
            "drums": ["drums", "space_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx", "color_fx"],
            "fx": ["lead_arp", "space_fx"],
        },
        "substyles": {
            "indie_alt": {
                "id": "indie_alt",
                "label": "Indie / Shoegaze Alternative",
                "bpm": 116,
                "half_time": False,
                "preserve_default": 0.80,
                "filter_sweep_default": 0.40,
                "sidechain_default": 0.25,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.72,
                "drum_feel": "indie_alt",
                "bass_style": "indie_driving",
                "pad_wash": 0.70,
            },
        },
    },
    "country": {
        "id": "country",
        "label": "Country / Americana",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "modern_country",
        "default_bpm": 108,
        "bpm_range": [82, 132],
        "swing_pct": 8.0,
        "bass_crossover_hz": 95,
        "voicing_style": "country_open_add9",
        "drum_grid": {
            "feel": "country_train",
            "kick_beats": [0.0, 2.0],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [30, 52],
        },
        "plugin_roles": {
            "drums": ["drums", "space_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "modern_country": {
                "id": "modern_country",
                "label": "Modern Country / Americana",
                "bpm": 108,
                "half_time": False,
                "preserve_default": 0.84,
                "filter_sweep_default": 0.25,
                "sidechain_default": 0.15,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 3, 4, 0],
                "seventh": False,
                "energy": 0.65,
                "drum_feel": "country_train",
                "bass_style": "country_root_fifth",
                "pad_wash": 0.50,
            },
        },
    },
    "jazz": {
        "id": "jazz",
        "label": "Jazz / Swing",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "modern_jazz",
        "default_bpm": 118,
        "bpm_range": [75, 165],
        "swing_pct": 28.0,
        "bass_crossover_hz": 90,
        "voicing_style": "jazz_shell_9th_13th",
        "drum_grid": {
            "feel": "jazz_swing",
            "kick_beats": [0.0, 2.0],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [26, 48],
        },
        "plugin_roles": {
            "drums": ["drums", "space_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx", "color_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "modern_jazz": {
                "id": "modern_jazz",
                "label": "Jazz Trio / Smooth Swing",
                "bpm": 118,
                "half_time": False,
                "preserve_default": 0.82,
                "filter_sweep_default": 0.20,
                "sidechain_default": 0.10,
                "wobble_rate_default": "1/4",
                "prog_minor": [1, 4, 0, 5],
                "prog_major": [1, 4, 0, 5],
                "seventh": True,
                "energy": 0.55,
                "drum_feel": "jazz_swing",
                "bass_style": "jazz_walking",
                "pad_wash": 0.55,
            },
        },
    },
    "pop": {
        "id": "pop",
        "label": "Pop / Modern Pop",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "modern_pop",
        "default_bpm": 118,
        "bpm_range": [95, 132],
        "swing_pct": 4.0,
        "bass_crossover_hz": 100,
        "voicing_style": "glossy_pop_add9",
        "drum_grid": {
            "feel": "modern_pop",
            "kick_beats": [0.0, 1.5, 2.0, 3.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 16,
            "ghost_perc_vel": [32, 54],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "sidechain_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "sidechain_fx"],
            "pad": ["chords_pad", "space_fx", "sidechain_fx"],
            "fx": ["lead_arp", "space_fx"],
        },
        "substyles": {
            "modern_pop": {
                "id": "modern_pop",
                "label": "Radio / Synth Pop",
                "bpm": 118,
                "half_time": False,
                "preserve_default": 0.80,
                "filter_sweep_default": 0.50,
                "sidechain_default": 0.55,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.74,
                "drum_feel": "modern_pop",
                "bass_style": "pop_punch",
                "pad_wash": 0.65,
            },
        },
    },
    "rnb": {
        "id": "rnb",
        "label": "R&B / Neo-Soul",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "neo_soul",
        "default_bpm": 88,
        "bpm_range": [70, 108],
        "swing_pct": 18.0,
        "bass_crossover_hz": 90,
        "voicing_style": "neosoul_m9_11",
        "drum_grid": {
            "feel": "rnb_pocket",
            "kick_beats": [0.0, 1.75, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 16,
            "ghost_perc_vel": [28, 48],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx", "color_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "neo_soul": {
                "id": "neo_soul",
                "label": "Smooth R&B / Neo-Soul",
                "bpm": 88,
                "half_time": False,
                "preserve_default": 0.82,
                "filter_sweep_default": 0.35,
                "sidechain_default": 0.35,
                "wobble_rate_default": "1/4",
                "prog_minor": [1, 4, 0, 5],
                "prog_major": [1, 4, 0, 5],
                "seventh": True,
                "energy": 0.56,
                "drum_feel": "rnb_pocket",
                "bass_style": "rnb_smooth_glide",
                "pad_wash": 0.72,
            },
        },
    },
    "funk": {
        "id": "funk",
        "label": "Funk / Disco",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "groove_funk",
        "default_bpm": 112,
        "bpm_range": [98, 126],
        "swing_pct": 14.0,
        "bass_crossover_hz": 95,
        "voicing_style": "funk_dom9_stabs",
        "drum_grid": {
            "feel": "funk_16th",
            "kick_beats": [0.0, 0.75, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 16,
            "ghost_perc_vel": [32, 56],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "color_fx"],
            "pad": ["chords_pad", "filter_fx", "color_fx"],
            "fx": ["filter_fx", "space_fx"],
        },
        "substyles": {
            "groove_funk": {
                "id": "groove_funk",
                "label": "Pocket Funk / Nu-Disco",
                "bpm": 112,
                "half_time": False,
                "preserve_default": 0.78,
                "filter_sweep_default": 0.55,
                "sidechain_default": 0.45,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 3, 0, 4],
                "prog_major": [0, 3, 4, 3],
                "seventh": True,
                "energy": 0.78,
                "drum_feel": "funk_16th",
                "bass_style": "funk_slap_octave",
                "pad_wash": 0.45,
            },
        },
    },
    "metal": {
        "id": "metal",
        "label": "Metal / Hard Rock",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "modern_metal",
        "default_bpm": 148,
        "bpm_range": [115, 190],
        "swing_pct": 0.0,
        "bass_crossover_hz": 110,
        "voicing_style": "heavy_power_5th",
        "drum_grid": {
            "feel": "metal_double_kick",
            "kick_beats": [0.0, 0.25, 0.5, 2.0, 2.25, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [45, 70],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "color_fx"],
            "fx": ["color_fx", "space_fx"],
        },
        "substyles": {
            "modern_metal": {
                "id": "modern_metal",
                "label": "Modern Metal / Heavy Rock",
                "bpm": 148,
                "half_time": False,
                "preserve_default": 0.76,
                "filter_sweep_default": 0.20,
                "sidechain_default": 0.25,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 6, 1],
                "prog_major": [0, 5, 6, 4],
                "seventh": False,
                "energy": 0.94,
                "drum_feel": "metal_double_kick",
                "bass_style": "metal_chug",
                "pad_wash": 0.30,
            },
        },
    },
    "hiphop": {
        "id": "hiphop",
        "label": "Hip-Hop / Boom-Bap",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "classic_boombap",
        "default_bpm": 92,
        "bpm_range": [78, 106],
        "swing_pct": 16.0,
        "bass_crossover_hz": 90,
        "voicing_style": "boombap_minor7_chops",
        "drum_grid": {
            "feel": "hiphop_boombap",
            "kick_beats": [0.0, 1.75, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [30, 52],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "color_fx", "space_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "classic_boombap": {
                "id": "classic_boombap",
                "label": "Boom-Bap / Modern Hip-Hop",
                "bpm": 92,
                "half_time": False,
                "preserve_default": 0.80,
                "filter_sweep_default": 0.35,
                "sidechain_default": 0.40,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 5, 3, 4],
                "seventh": True,
                "energy": 0.72,
                "drum_feel": "hiphop_boombap",
                "bass_style": "hiphop_808",
                "pad_wash": 0.50,
            },
        },
    },
    "sample_flip": {
        "id": "sample_flip",
        "label": "Sample Flip / Breakbeat",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "psych_breakbeat",
        "default_bpm": 106,
        "bpm_range": [82, 128],
        "swing_pct": 14.0,
        "bass_crossover_hz": 95,
        "voicing_style": "open_spread_7th_9th_sus2",
        "drum_grid": {
            "feel": "hiphop_boombap",
            "kick_beats": [0.0, 1.75, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [32, 56],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx", "color_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "psych_breakbeat": {
                "id": "psych_breakbeat",
                "label": "Psych Breakbeat & Reverse Swells",
                "bpm": 106,
                "half_time": False,
                "preserve_default": 0.78,
                "filter_sweep_default": 0.55,
                "sidechain_default": 0.55,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 5, 3, 4],
                "seventh": True,
                "energy": 0.76,
                "drum_feel": "hiphop_boombap",
                "bass_style": "hiphop_808",
                "pad_wash": 0.68,
            },
            "soul_chop": {
                "id": "soul_chop",
                "label": "Soul & Guitar Sample Chop",
                "bpm": 94,
                "half_time": False,
                "preserve_default": 0.82,
                "filter_sweep_default": 0.40,
                "sidechain_default": 0.45,
                "wobble_rate_default": "1/4",
                "prog_minor": [0, 3, 5, 4],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.68,
                "drum_feel": "hiphop_boombap",
                "bass_style": "hiphop_808",
                "pad_wash": 0.52,
            },
            "lofi_flip": {
                "id": "lofi_flip",
                "label": "Dusty Tape Flip",
                "bpm": 86,
                "half_time": False,
                "preserve_default": 0.84,
                "filter_sweep_default": 0.35,
                "sidechain_default": 0.35,
                "wobble_rate_default": "1/2",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 5, 1, 4],
                "seventh": True,
                "energy": 0.58,
                "drum_feel": "lofi_swing",
                "bass_style": "lofi_sub",
                "pad_wash": 0.72,
            },
        },
    },
    "organic_indie": {
        "id": "organic_indie",
        "label": "Organic Indie Folk",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "organic_only_default": True,
        "default_substyle": "warm_tape_folk",
        "default_bpm": 96,
        "bpm_range": [72, 128],
        "swing_pct": 10.0,
        "bass_crossover_hz": 90,
        "voicing_style": "open_spread_7th_9th_sus2",
        "drum_grid": {
            "feel": "indie_alt",
            "kick_beats": [0.0, 2.5],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 8,
            "ghost_perc_vel": [26, 48],
        },
        "plugin_roles": {
            "drums": ["drums", "color_fx"],
            "sub_bass": ["sub_bass", "color_fx"],
            "wobble_bass": ["mid_bass", "color_fx"],
            "pad": ["chords_pad", "space_fx"],
            "fx": ["space_fx", "color_fx"],
        },
        "substyles": {
            "warm_tape_folk": {
                "id": "warm_tape_folk",
                "label": "Warm Tape Folk & 64-Pad Drum Machine",
                "bpm": 96,
                "half_time": False,
                "preserve_default": 0.88,
                "filter_sweep_default": 0.35,
                "sidechain_default": 0.25,
                "wobble_rate_default": "1/2",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.62,
                "drum_feel": "indie_alt",
                "bass_style": "indie_driving",
                "pad_wash": 0.72,
            },
            "chamber_swell": {
                "id": "chamber_swell",
                "label": "Chamber Strings & Shimmer Tail",
                "bpm": 88,
                "half_time": False,
                "preserve_default": 0.90,
                "filter_sweep_default": 0.30,
                "sidechain_default": 0.18,
                "wobble_rate_default": "1/2",
                "prog_minor": [0, 3, 5, 4],
                "prog_major": [0, 5, 3, 4],
                "seventh": True,
                "energy": 0.54,
                "drum_feel": "indie_alt",
                "bass_style": "indie_driving",
                "pad_wash": 0.82,
            },
        },
    },
    "astral_trance": {
        "id": "astral_trance",
        "label": "Astral Trance",
        "enabled": True,
        "coming_soon": False,
        "status_note": "",
        "default_substyle": "euphoric_astral",
        "default_bpm": 136,
        "bpm_range": [126, 144],
        "swing_pct": 0.0,
        "bass_crossover_hz": 110,
        "voicing_style": "open_spread_7th_9th_sus2",
        "drum_grid": {
            "feel": "four_on_the_floor",
            "kick_beats": [0.0, 1.0, 2.0, 3.0],
            "snare_beats": [1.0, 3.0],
            "hat_subdivision": 16,
            "ghost_perc_vel": [32, 54],
        },
        "plugin_roles": {
            "drums": ["drums", "sidechain_fx"],
            "sub_bass": ["sub_bass", "filter_fx"],
            "wobble_bass": ["mid_bass", "filter_fx", "sidechain_fx"],
            "pad": ["chords_pad", "space_fx", "filter_fx"],
            "fx": ["lead_arp", "space_fx", "filter_fx"],
        },
        "substyles": {
            "euphoric_astral": {
                "id": "euphoric_astral",
                "label": "Euphoric Chord-Locked Arps & Pads",
                "bpm": 136,
                "half_time": False,
                "preserve_default": 0.72,
                "filter_sweep_default": 0.78,
                "sidechain_default": 0.65,
                "wobble_rate_default": "1/16",
                "prog_minor": [0, 5, 2, 6],
                "prog_major": [0, 4, 5, 3],
                "seventh": True,
                "energy": 0.88,
                "drum_feel": "four_on_the_floor",
                "bass_style": "rolling_16th_analog",
                "pad_wash": 0.90,
            },
            "progressive_drift": {
                "id": "progressive_drift",
                "label": "Progressive Astral Washout",
                "bpm": 128,
                "half_time": False,
                "preserve_default": 0.76,
                "filter_sweep_default": 0.72,
                "sidechain_default": 0.55,
                "wobble_rate_default": "1/8",
                "prog_minor": [0, 5, 3, 4],
                "prog_major": [0, 3, 5, 4],
                "seventh": True,
                "energy": 0.80,
                "drum_feel": "four_on_the_floor",
                "bass_style": "rolling_16th_analog",
                "pad_wash": 0.88,
            },
        },
    },
}

ENGINE_MODES = ["daw_native", "hybrid", "audio_accompaniment"]
SPEED_MODES = [
    {
        "id": "fast",
        "label": "Fast · Live Performance",
        "eta": "Seconds",
        "desc": "Instant remix, Session View scenes, and a 16-pad playable sample kit you can launch live on the fly.",
    },
    {
        "id": "medium",
        "label": "Medium · Balanced Studio",
        "eta": "1–3 min",
        "desc": "Balanced remix depth with matched reverb, rising violin/guitar layers, scenes, and clean dynamics.",
    },
    {
        "id": "slow",
        "label": "Slow · Deep Producer Craft",
        "eta": "Deep pass",
        "desc": "Diligent multi-layer production with extended 8–16 bar arcs, turnarounds, risers, breakdowns, and lush hall FX.",
    },
]
REMIX_ITERATION_MODES = [
    {
        "id": "live_performance",
        "label": "Live Looping / Performance",
        "badge": "Instant · Push 3",
        "desc": "Zero-wait live remixing: populates 8 Session View scenes + a 64-pad Push 3 Sampler kit (8 FX'd slices × 8 tracks) with seamless Looper, DJ & Sampler switching.",
    },
    {
        "id": "studio_deep",
        "label": "Studio / Deep Arrangement",
        "badge": "Timeline · Editable",
        "desc": "Builds full-length remix versions sequentially on your existing tracks with dry stems, live editable plug-in chains, DJ section automation, and optional humanized pitch/timing.",
    },
]
HYPNOHARMONY_SMOOTH_PRESET = {
    "mode": 0,                 # HH_MODE_AUTO_SIDECHAIN (safe fallback: 1 = HH_MODE_SCALE_SMART; never silent Vocoder MIDI)
    "fallback_mode": 1,        # HH_MODE_SCALE_SMART
    "lead_level": 1.0,         # Never mute the lead vocal
    "vocoder_synth": 0.0,      # Organic vocal timbre, non-robotic
    "glide_ms": 55.0,
    "humanize": 0.65,
    "pitch_drift_cents": 10.0,
    "time_spread_ms": 16.0,
    "consonant_bypass": 0.85,
    "harm_tuck": 0.55,
    "voice_leading": 1.0,
    "prism_snap": 0.30,
    "automate_harm_level_on": ["chorus", "drop", "swell", "outro"],
}
LOOP_LENGTH_MODES = [
    {"id": 2, "label": "Short Chops (1–2 Bars)", "desc": "Punchy rhythmic sample chops and quick call-and-response flips."},
    {"id": 4, "label": "Phrase Loops (4 Bars)", "desc": "Full lyrical and guitar phrases that evolve every 4 bars."},
    {"id": 8, "label": "Long Arcs (8 Bars)", "desc": "Extended 8-bar guitar, vocal, and violin loops for ever-changing dynamics."},
    {"id": 16, "label": "Cinematic Arcs (16 Bars)", "desc": "Sweeping 16-bar rising/falling violin and melodic phrase loops."},
]
STRUCTURE_MODES = [
    {"id": "keep_structure", "label": "Keep Existing Structure (Play-Along)", "desc": "Your song stays as it is, start to finish. New layers come and go around it."},
    {"id": "rearrange_structure", "label": "Re-Arrange Structure", "desc": "Build a fresh remix arc with dedicated breakdowns, ratchets, and high-impact drops."},
    {"id": "club_extended", "label": "Extended DJ / Club Arc", "desc": "Wrap your song with DJ-friendly 8-bar intro and outro grooves plus double-drop energy."},
]
LENGTH_MODES = [
    {"id": "shorter", "label": "Shorter Cut (~70%)", "desc": "Tight radio/reel edit with faster section transitions."},
    {"id": "same", "label": "Same Length", "desc": "Match your original song length bar for bar."},
    {"id": "longer", "label": "Longer Extended (~135%)", "desc": "Stretch into an extended remix with extra groove and breakdown space."},
]
INSTRUMENT_ROLES = [
    {"id": "vocals", "label": "Vocals & All Harmonies", "default": "keep", "desc": "Keeps lead vocals and every vocal harmony track together at matched levels & reverb."},
    {"id": "guitars", "label": "Guitars / Melodic", "default": "layer_overdub", "desc": "Your guitar stays. Pieces of it can come back reversed, chopped or shifted, under it."},
    {"id": "strings", "label": "Strings / Violin", "default": "layer_overdub", "desc": "Your strings stay. Long rising and falling layers made from them sit under."},
    {"id": "keys_pads", "label": "Keys / Synths / Pads", "default": "layer_overdub", "desc": "Your keys stay. Reversed swells made from them sit under."},
    {"id": "bass", "label": "Bass / Low End", "default": "keep", "desc": "Your bass stays the only bass. Or swap it for a clean sub and a new bassline."},
    {"id": "drums", "label": "Drums & Percussion", "default": "layer_overdub", "desc": "Your drummer stays, with a light beat along with them. Or keep only yours, or play a fresh kit instead."},
]
GENERATION_POLICIES = [
    {"id": "sample_only", "label": "Sample-Flip & Overdub Only", "desc": "Uses only your song's existing audio & MIDI tracks to chop, reverse, and layer fresh textures — zero synthetic instruments."},
    {"id": "hybrid", "label": "Hybrid (Samples + Selected Instruments)", "desc": "Flips and layers your real stems while adding only the new instrument types you explicitly enable."},
    {"id": "full_generative", "label": "Full Generative + Sample-Flip", "desc": "Unlocks generative MIDI instruments, audio synth layers, and sample-flip textures together."},
]
ALLOWED_INSTRUMENT_CATALOG = [
    {"id": "drums", "label": "Drums & Breakbeats", "default": True},
    {"id": "sub_bass", "label": "Sub / 808 Bass", "default": False},
    {"id": "synth_bass", "label": "Synth / Wobble Bass", "default": False},
    {"id": "pads", "label": "Warm Pads & Textures", "default": False},
    {"id": "keys", "label": "Keys & Piano", "default": False},
    {"id": "strings", "label": "Strings / Violin Swells", "default": True},
    {"id": "vocal_chops", "label": "Vocal Chops & Ad-Libs", "default": True},
    {"id": "fx_risers", "label": "Risers, Sweeps & FX", "default": False},
    {"id": "sample_pads", "label": "16-Pad Sample Kit", "default": False},
]
INSTRUMENT_ACTION_VALUES = ("keep", "layer_overdub", "sample_flip", "replace_midi", "replace", "mute")
PLACEMENT_MODES = ("append_after", "overlay_existing")

SELECTIVE_DJ_FX_CATALOG: list[dict[str, Any]] = [
    {
        "id": "washout_riser",
        "label": "Washout Riser",
        "desc": "HPF + hall reverb wash on the final 2 bars of build-ups, hard-cutting dry on drop beat 1.",
        "default": False,
        "moments": ["buildup"],
    },
    {
        "id": "filter_sweep",
        "label": "LP/HP Filter Sweep",
        "desc": "Strategic resonant filter sweeps into breakdowns and opening up into drops.",
        "default": False,
        "moments": ["buildup", "breakdown", "intro"],
    },
    {
        "id": "stutter_gate",
        "label": "Stutter Gate Fill",
        "desc": "Occasional 1/8 → 1/16 rhythmic DJ gate right before drops & chorus entries.",
        "default": False,
        "moments": ["buildup"],
    },
    {
        "id": "tape_stop",
        "label": "Tape Brake Stop",
        "desc": "Short 1–2 beat vinyl/tape slowdown right before a major drop or transition.",
        "default": False,
        "moments": ["buildup"],
    },
    {
        "id": "dub_delay_throws",
        "label": "Dub Delay Throws",
        "desc": "Occasional dotted-1/8 stereo feedback throws on phrase turnarounds (never constant).",
        "default": False,
        "moments": ["verse", "groove", "pre_chorus"],
    },
    {
        "id": "shimmer_breakdown",
        "label": "Breakdown Shimmer",
        "desc": "Cathedral reverb bloom only during breakdowns & intros, ducking cleanly before drops.",
        "default": True,
        "moments": ["breakdown", "intro"],
    },
    {
        "id": "drive_crunch",
        "label": "Drop Drive Swell",
        "desc": "Warm analog saturation push selectively during drop & chorus climaxes.",
        "default": False,
        "moments": ["drop", "chorus"],
    },
    {
        "id": "dubstep_wobble_fill",
        "label": "DJ Wobble Fill",
        "desc": "Brief 1-bar DJ-mode resonant wobble/formant fill on turnarounds & pre-drop fills.",
        "default": False,
        "moments": ["buildup", "verse", "groove"],
    },
]

FX_TARGET_SCOPES: list[dict[str, str]] = [
    {"id": "selected_instruments", "label": "Selected Instruments", "desc": "Apply only to melodic/sample-flip layers (guitars, keys, strings, vocal chops)."},
    {"id": "per_section_smart", "label": "Smart Per-Section", "desc": "Subtle throws on instruments in verses; full-mix sweeps & washouts on build-ups/breakdowns."},
    {"id": "full_track_master", "label": "Full Track / Master", "desc": "DJ-style sweeps, washouts & tape brakes across all remix stems at transitions."},
]

FX_SPARSITY_MODES: list[dict[str, str]] = [
    {"id": "subtle", "label": "Occasional", "desc": "Only major build-ups and breakdowns."},
    {"id": "balanced", "label": "Transitions", "desc": "Build-ups, breakdowns, and phrase turnarounds."},
    {"id": "dramatic", "label": "Dramatic", "desc": "Every section transition + pre-drop stops."},
]

BREAKDOWN_STYLES: list[dict[str, str]] = [
    {"id": "auto_vary", "label": "Auto-Vary Per Version", "desc": "Rotates breakdown texture automatically on each remix version."},
    {"id": "warm_pad_bridge", "label": "Warm Pad & Shimmer Bridge", "desc": "Lush sustained chord pads & shimmer reverb keeping full harmonic support."},
    {"id": "filter_washout", "label": "Filter Washout -> Drop", "desc": "Smooth resonant filter washout rising cleanly into the drop."},
    {"id": "halftime_pocket", "label": "Half-Time Groove Pocket", "desc": "Soft half-time kick, rim & bass pocket under open vocals."},
    {"id": "arp_drift", "label": "Chord-Locked Arp Drift", "desc": "Spacey chord-locked arpeggio pattern floating over a warm pad bed."},
]
BREAKDOWN_STYLE_IDS: tuple[str, ...] = tuple(item["id"] for item in BREAKDOWN_STYLES)
CONCRETE_BREAKDOWN_STYLES: tuple[str, ...] = (
    "warm_pad_bridge",
    "filter_washout",
    "halftime_pocket",
    "arp_drift",
)


def _interpret_custom_prompt(prompt: str) -> Dict[str, Any]:
    """Deterministically extract musical steering hints from a user's Custom Vibe Direction prompt."""
    low = str(prompt or "").strip().lower()
    if not low:
        return {}
    extra_techniques: List[str] = []
    extra_fx: List[str] = []
    variation_delta = 0.0
    reverb_bias = "neutral"

    if any(k in low for k in ("reverse", "swell", "backwards")):
        extra_techniques.append("reverse_pad_swells")
        extra_techniques.append("reverse_guitar_swells")
    if any(k in low for k in ("vocal chop", "chopped vocal", "vox chop")):
        extra_techniques.append("vocal_chops")
    if any(k in low for k in ("string", "violin", "cello", "orchestr")):
        extra_techniques.append("strings_violin_loops")
    if any(k in low for k in ("guitar", "strum", "riff")):
        extra_techniques.append("guitar_chops")
    if any(k in low for k in ("tape", "lofi", "lo-fi", "vinyl", "analog", "warm")):
        extra_techniques.append("tape_flutter")
    if any(k in low for k in ("wide", "stereo", "haas", "pan")):
        extra_techniques.append("beat_shifted_layers")

    if any(k in low for k in ("stutter", "glitch", "gate")):
        extra_fx.append("stutter_gate")
    if any(k in low for k in ("tape stop", "brake", "spin down")):
        extra_fx.append("tape_stop")
    if any(k in low for k in ("dub", "echo", "delay throw")):
        extra_fx.append("dub_delay_throws")
    if any(k in low for k in ("shimmer", "ethereal", "cathedral", "ambient")):
        extra_fx.append("shimmer_breakdown")
    if any(k in low for k in ("washout", "riser", "build")):
        extra_fx.append("washout_riser")
    if any(k in low for k in ("wobble", "dubstep", "growl", "riddim")):
        extra_fx.append("dubstep_wobble_fill")
    if any(k in low for k in ("distort", "saturat", "crunch", "grit")):
        extra_fx.append("drive_crunch")

    if any(k in low for k in ("dry", "tight", "punchy", "intimate")):
        reverb_bias = "dry"
    elif any(k in low for k in ("lush", "cathedral", "ambient", "hall", "shimmer")) or re.search(r"\bwash\b", low):
        reverb_bias = "lush"
        extra_techniques.append("match_reverb_fx")

    if any(k in low for k in ("wild", "experimental", "glitch", "evolving", "chaotic", "creative")):
        variation_delta += 0.15
    elif any(k in low for k in ("subtle", "gentle", "minimal", "clean", "chill")):
        variation_delta -= 0.12

    return {
        "extra_techniques": list(dict.fromkeys(extra_techniques)),
        "extra_selective_fx": list(dict.fromkeys(extra_fx)),
        "variation_delta": round(variation_delta, 2),
        "reverb_bias": reverb_bias,
    }


def _write_wav_atomic(path: str, arr: Any, sr: int, subtype: str | None) -> None:
    """Write a WAV to a temp sibling, then os.replace it over the target."""
    import os
    import soundfile as sf

    tmp = f"{path}.tmp-{os.getpid()}.wav"
    try:
        sf.write(tmp, arr, int(sr), subtype=subtype or "PCM_24")
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _apply_blend_to_local_ai_result(ai_res: Any, blend_pct: float, render_mod: Any, host_audio_path: Any, host_audio_paths: Any, sr: int) -> Any:
    """The local AI engine ignores the blend slider: apply it to its finished stem (0% drops the stem)."""
    if not isinstance(ai_res, dict) or not ai_res.get("ok") or not isinstance(ai_res.get("stems"), list):
        return ai_res
    ai_res["remix_blend_pct"] = round(float(blend_pct), 1)
    if abs(blend_pct - 100.0) <= 0.5:
        return ai_res
    if blend_pct <= 0.0:
        ai_res["stems"] = []
        return ai_res
    import numpy as np
    import soundfile as sf

    gain = render_mod.blend_pct_to_gain(blend_pct)
    for st in ai_res["stems"]:
        pth = st.get("path")
        if not pth or not Path(pth).is_file():
            continue
        info = sf.info(str(pth))
        arr, f_sr = sf.read(str(pth), dtype="float64", always_2d=True)
        arr = arr * gain
        host = None
        if gain > 1.0:
            try:
                host, _ = render_mod._load_and_sum_host_audio(
                    host_audio_paths=host_audio_paths or None,
                    host_audio_path=str(host_audio_path) if host_audio_path else None,
                    sr=int(f_sr), target_len=arr.shape[0],
                )
            except Exception:
                host = None
            if host is not None and host.shape[0] >= arr.shape[0]:
                host = host[: arr.shape[0], : arr.shape[1]] if host.shape[1] >= arr.shape[1] else None
            if host is not None and host.shape == arr.shape:
                sc, unmet, msg = render_mod.peak_guard_scale(host, arr / gain, 1.0, gain)
                arr = (arr / gain) * (sc * gain)
                if unmet:
                    ai_res["ceiling_unmet"] = True
                    ai_res["ceiling_message"] = msg
        _write_wav_atomic(str(pth), arr.astype("float32") if info.channels > 1 else arr[:, 0].astype("float32"), int(f_sr), info.subtype)
        pk = float(np.max(np.abs(arr))) if arr.size else 0.0
        st["peak_dbfs"] = round(20.0 * math.log10(max(1e-12, pk)), 2)
    return ai_res


def _guard_flip_stems(res: dict[str, Any], stems_list: list[dict[str, Any]], blend_pct: float, render_mod: Any, host_audio_path: Any, host_audio_paths: Any, sr: int) -> list[dict[str, Any]]:
    """Blend + combined RMS/peak guard for sample-flip stems over the final stem list (never touches the host)."""
    import numpy as np
    import soundfile as sf

    flips = res.get("sample_flip_stems") or []
    flip_paths = {str(f.get("path") or "") for f in flips}
    if blend_pct <= 0.0:
        res["stems"] = []
        res["sample_flip_stems"] = []
        return []
    blend_gain = render_mod.blend_pct_to_gain(blend_pct)
    flip_arrs: dict[str, Any] = {}
    others: list[Any] = []
    for st in stems_list:
        pth = str(st.get("path") or "")
        if not pth or not Path(pth).is_file():
            continue
        arr, f_sr = sf.read(pth, dtype="float64", always_2d=True)
        if int(f_sr) != int(sr):
            continue
        if arr.shape[1] == 1:
            arr = np.repeat(arr, 2, axis=1)
        arr = arr[:, :2]
        if pth in flip_paths:
            flip_arrs[pth] = arr
        else:
            others.append(arr)
    if not flip_arrs:
        return stems_list
    n = max(a.shape[0] for a in list(flip_arrs.values()) + others)

    def _pad(a):
        return a if a.shape[0] == n else np.pad(a, ((0, n - a.shape[0]), (0, 0)))

    flip_sum = sum(_pad(a) for a in flip_arrs.values()) * blend_gain
    other_sum = sum((_pad(a) for a in others), np.zeros((n, 2)))
    host, host_lufs = render_mod._load_and_sum_host_audio(
        host_audio_paths=host_audio_paths or None,
        host_audio_path=str(host_audio_path) if host_audio_path else None,
        sr=int(sr), target_len=n,
    )
    scale = 1.0
    unmet = False
    msg = ""
    if host is not None and host.shape[0] >= n:
        host = host[:n, :2]
        host_rms_db = render_mod._active_rms_db(host, sr=sr)
        if not np.isfinite(host_rms_db) or host_rms_db < -90.0:
            host_rms_db = float(host_lufs)
        if blend_pct <= 100.0:
            tot_rms = render_mod._active_rms_db(other_sum + flip_sum, sr=sr)
            cap = host_rms_db - 3.0
            if np.isfinite(tot_rms) and tot_rms > cap:
                scale = min(scale, 10.0 ** ((cap - tot_rms) / 20.0))
        # the peak guard sees the other stems as part of the "host" side (they are already final)
        scale, unmet, msg = render_mod.peak_guard_scale(host + other_sum, flip_sum, scale, 1.0)
    total = blend_gain * scale
    if abs(total - 1.0) > 1e-6:
        for fst in flips:
            fp = str(fst.get("path") or "")
            if fp not in flip_arrs:
                continue
            info = sf.info(fp)
            arr, f_sr = sf.read(fp, dtype="float64", always_2d=True)
            arr = arr * total
            out_f = arr[:, 0] if info.channels == 1 else arr
            _write_wav_atomic(fp, out_f.astype("float32"), int(f_sr), info.subtype)
            pk = float(np.max(np.abs(arr))) if arr.size else 0.0
            fst["peak_dbfs"] = round(20.0 * math.log10(max(1e-12, pk)), 2)
    res["sample_flip_headroom_scale"] = round(float(scale), 4)
    if unmet:
        res["ceiling_unmet"] = True
        res["ceiling_message"] = msg
    return stems_list


# ---------------------------------------------------------------------------
# Release Gate judge for HypnoDAW Remix renders (same critic as the HypnoRemix Live device)
# ---------------------------------------------------------------------------

# Where each new remix track's fader starts in HypnoDAW (remix_mode.js keeps the same table as its fallback).
_STEM_FADER_DB_BY_BALANCE: dict[str, dict[str, float]] = {
    "tucked": {"drums": -7.0, "sub_bass": -8.5, "wobble_bass": -7.5},
    "balanced": {"drums": -3.5, "sub_bass": -4.5, "wobble_bass": -4.5},
    "forward": {"drums": -1.5, "sub_bass": -3.0, "wobble_bass": -3.5},
}
_STEM_FADER_DB_FIXED: dict[str, float] = {
    "pad": -6.5, "fx": -6.5, "reverse_pad": -7.5, "reverse_guitar": -6.5, "guitar_chops": -4.5,
    "beat_shifted": -5.5, "vocal_chops": -5.0, "strings_swells": -8.5,
}
_STEM_FADER_DB_DEFAULT = -4.5
JUDGE_MAX_PASSES = 4


def remix_stem_start_fader_db(role: Any, balance: Any = "tucked") -> float:
    """The fader a new remix track starts at, before the critic's bounded moves."""
    r = str(role or "").strip().lower()
    bal = str(balance or "tucked").strip().lower()
    by_bal = _STEM_FADER_DB_BY_BALANCE.get(bal) or _STEM_FADER_DB_BY_BALANCE["forward"]   # as remix_mode.js: else forward
    if r in by_bal:
        return by_bal[r]
    return _STEM_FADER_DB_FIXED.get(r, _STEM_FADER_DB_DEFAULT)


_CRITIC_IMPORT_LOCK = threading.Lock()


def _remix_critic_module() -> Any:
    """The HypnoRemix device's critic (Release Gate + bounded moves). Its file is also copied next to the Live device
    and runs there on its own, so it adds its folder to sys.path when imported: undone here, so the app's import path
    stays as it was. Imported once, always under the lock (the app serves requests on several threads): a module found
    in sys.modules outside it can still be half-imported by another thread."""
    with _CRITIC_IMPORT_LOCK:
        saved = list(sys.path)
        try:
            from hypnomix.app.hypnoremix_m4l import hypnoremix_server as critic
        finally:
            sys.path[:] = saved
    return critic


def remix_stub_check(engine: Any = None) -> dict[str, Any]:
    """Which plug-ins the headless engine holds off (loaded switched off) on the session a Remix run is judged against.
    -> {"checked", "names", "message", "stubs"}. The remix itself is rendered offline and plays no plug-ins, so with no
    engine running there is nothing to ask: that is said in "note", not made a warning. Never raises."""
    from hypnomix.app import daw as DW, daw_measure_render as MR, render_stubs as RS
    eng = engine if engine is not None else DW.ENGINE
    try:
        up = bool(eng.connected())
    except Exception:  # noqa: BLE001
        up = False
    if not up:
        return {"checked": False, "names": [], "stubs": [], "message": "",
                "note": "Plug-ins were not checked: the engine is not running (the remix is rendered offline and plays "
                        "no plug-ins)."}
    try:
        res = RS.check_render_stubs(lambda name, args: MR._engine_tool(eng, name, args, timeout=15.0))
    except Exception as exc:  # noqa: BLE001
        return {"checked": False, "names": [], "stubs": [], "message": RS.could_not_check_text(exc)}
    return {"checked": res["checked"], "names": RS.stub_names(res), "stubs": res["stubs"], "message": res["message"]}


def judge_remix_mix(
    stems_list: list[dict[str, Any]],
    *,
    render_mod: Any,
    host_audio_paths: Any = None,
    host_audio_path: Any = None,
    vocal_paths: Any = None,
    host_mix: Any = None,
    sr: int = 48000,
    balance: Any = "tucked",
    full_song: bool = False,
    max_passes: int = JUDGE_MAX_PASSES,
    stubbed_plugins: list[str] | None = None,
    taste_fader_db: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Judge the remix the way the HypnoRemix device does, but offline: the song plus every remix stem at the fader it
    will get is run through the Release Gate (a section skips the start/end check; a full song runs every check), and
    the critic's moves (half the measured excess, at most 3 dB from the start fader in total) are tried on the mix
    again until it passes or nothing a fader can fix is left. Only the new remix tracks move: the song is never touched.
    Sets st["fader_db"] on every judged stem and returns the gate summary.

    "The song" is the session's own mix as far as the panel can say it: host_mix lists every clip that plays (muted
    tracks, muted clips and tracks a solo leaves out are not sent), each at its place on the timeline, from its trim, for
    its length, at its track fader plus clip gain and pan; clips flagged "vocal" make the vocal part of the vocal check.
    Plug-in effects, sends, buses, fades and automation can't be played here, so the reference is your tracks at their
    faders without their effects. Without host_mix (older callers), the song is host_audio_paths' files summed at unity
    and the vocal is the files listed in vocal_paths: the note in the result says which reference was used."""
    import tempfile

    import numpy as np
    import soundfile as sf

    critic = _remix_critic_module()
    active = [st for st in stems_list if isinstance(st, dict) and st.get("path") and not st.get("muted_by_default")
              and Path(str(st["path"])).is_file()]
    if not active:
        return {"ran": False, "reason": "no stems to judge"}

    arrs: list[Any] = []
    for st in active:
        y, s_sr = sf.read(str(st["path"]), dtype="float32", always_2d=True)
        if y.shape[1] == 1:
            y = np.repeat(y, 2, axis=1)
        y = y[:, :2]
        if int(s_sr) != int(sr):
            from scipy.signal import resample_poly
            g = math.gcd(int(sr), int(s_sr))
            y = resample_poly(y, int(sr) // g, int(s_sr) // g, axis=0).astype("float32")
        arrs.append(y)
    n = max(a.shape[0] for a in arrs)
    if n < int(sr) // 2:
        return {"ran": False, "reason": "The remix stems are empty or too short to judge."}
    arrs = [a if a.shape[0] == n else np.pad(a, ((0, n - a.shape[0]), (0, 0))) for a in arrs]

    # The song is summed in two parts, backing and vocal, so the vocal check's split always matches the mix: before,
    # the renderer's 12-source limit could drop a vocal listed last while its inverse still went into the backing.
    session_mix = isinstance(host_mix, list) and bool(host_mix)
    if session_mix:
        # the session's clips: each says where it plays, from where in its file, at what level, and whether it is vocal
        sources = render_mod._normalize_host_sources(list(host_mix), None)
        if not sources:
            session_mix = False
    if session_mix:
        in_song = [src for src in sources if src.get("vocal")]
        vocal_srcs = in_song
        backing_srcs = [src for src in sources if not src.get("vocal")]
        reference_note = ("Compared with your tracks at their faders, without their effects (plug-ins, sends and "
                          "automation are not played in this check).")
    else:
        sources = render_mod._normalize_host_sources(list(host_audio_paths) if host_audio_paths else None,
                                                     str(host_audio_path) if host_audio_path else None)
        vocal_srcs = render_mod._normalize_host_sources(list(vocal_paths) if vocal_paths else None, None)
        vocal_keys = {str(Path(str(v["path"])).resolve()) for v in vocal_srcs}
        in_song = [src for src in sources if str(Path(str(src["path"])).resolve()) in vocal_keys]
        backing_srcs = None
        reference_note = ("Compared with your song's audio files at full level, without your faders or effects.")

    def _sum(srcs: list[dict[str, Any]]) -> Any:
        total = None
        for i in range(0, len(srcs), 12):                      # the renderer sums at most 12 sources per call
            part, _ = render_mod._load_and_sum_host_audio(     # its loudness is not used here: not measured
                host_audio_paths=[dict(x, path=str(x["path"])) for x in srcs[i:i + 12]],
                host_audio_path=None, sr=int(sr), target_len=n, with_lufs=False)
            if part is not None:
                part = np.asarray(part, dtype=np.float64)[:n, :2]
                if total is None and part.shape == (n, 2) and part.flags.writeable:
                    total = part                               # the first part is the sum's buffer: no second copy
                    total += 0.0                               # exactly what adding it to zeros gave (-0.0 -> 0.0)
                    continue
                if total is None:
                    total = np.zeros((n, 2))
                total[:part.shape[0]] += part
        return total if total is not None else np.zeros((n, 2))

    # the vocal check splits the mix into vocal and backing, so only a vocal that is part of the song is used
    vox = _sum(in_song) if in_song and len(in_song) == len(vocal_srcs) else None
    if backing_srcs is not None:
        host = _sum(backing_srcs if vox is not None else sources)
    else:
        host = _sum([src for src in sources if vox is None or str(Path(str(src["path"])).resolve()) not in vocal_keys])
    if vox is not None:
        host += vox                                          # in place: one full-length float64 copy fewer

    # No full-length temporaries (abs(), astype(), host - vox, the mix itself): the WAVs are written in blocks, the same
    # float64 sums in the same order, so the samples the gate reads are bit for bit what they were.
    block = 1 << 18

    def _peak(x: Any) -> float:
        return max((float(np.max(np.abs(x[i:i + block]))) for i in range(0, x.shape[0], block)), default=0.0)

    def _write_blocks(path: Path, make: Any) -> None:
        with sf.SoundFile(str(path), "w", samplerate=int(sr), channels=2, subtype="FLOAT") as fh:
            for i in range(0, n, block):
                fh.write(np.asarray(make(i, min(n, i + block)), dtype=np.float64).astype("float32"))

    taste = taste_fader_db or {}                 # a lesson in use moves the start; the judge then does its work from there
    # a stem whose fader the person moved is theirs and never moves again; otherwise measured beside the song's own part
    locked = [st.get("user_fader_db") is not None for st in active]
    start = [float(st["user_fader_db"]) if st.get("user_fader_db") is not None else
             float(st["fader_beside_db"]) if st.get("fader_beside_db") is not None else
             float(remix_stem_start_fader_db(st.get("role"), balance)) + taste.get(str(st.get("role")), 0.0) for st in active]
    top = [float(st["fader_top_db"]) if st.get("fader_top_db") is not None else 99.0 for st in active]
    fader = list(start)
    tracks = [{"index": i, "id": str(st.get("role") or f"stem{i}"),
               "name": f"{st.get('role') or ''} {st.get('name') or ''}".strip(),
               "is_remix": True} for i, st in enumerate(active)]
    config = {"gate_profile": "remix", "full_song": bool(full_song), "use_ai_critic": False}
    history: list[dict[str, Any]] = []
    result: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="hypnomix-work-") as td:
        mix_wav, back_wav, vox_wav = Path(td) / "mix.wav", Path(td) / "backing.wav", Path(td) / "vocal.wav"
        data: dict[str, Any] = {}
        stub_list = [str(x) for x in (stubbed_plugins or []) if str(x).strip()]
        if stub_list:
            data["stubbed_plugins"] = stub_list      # the Release Gate says which plug-ins did nothing in the render
        if vox is not None and vox.size and _peak(vox) > 1e-5:
            _write_blocks(vox_wav, lambda a, b: vox[a:b])
            data["vocal_stem_path"] = str(vox_wav)
            data["backing_stem_path"] = str(back_wav)
        if host.size and _peak(host) > 1e-5:
            # the song on its own, once: what it already fails is not the remix's doing, so no remix move chases it
            song_wav = Path(td) / "song.wav"
            _write_blocks(song_wav, lambda a, b: host[a:b])
            kw: dict[str, Any] = {"profile": "remix"}
            if "vocal_stem_path" in data:
                _write_blocks(back_wav, lambda a, b: host[a:b] - vox[a:b])
                kw.update(vocal_stem_path=data["vocal_stem_path"], backing_stem_path=str(back_wav))
            song_gate = critic.evaluate_audio_release_gate(str(song_wav), **kw)
            if not full_song:
                song_gate = critic.gate_as_section(song_gate)
            song_checks = song_gate.get("checks_by_name") or {}
            # compared value by value with the mix (a problem the remix makes more than 1 dB worse is still its to fix)
            data["song_metrics"] = critic.critic_progress(song_checks, song_gate.get("metrics"))

            def _loudness_only(name: str, c: dict[str, Any]) -> bool:
                m = c.get("metrics") or {}
                return name == "loudness_and_crest" and (
                    float(m.get("crest_factor_db", 99.0)) >= float(m.get("min_crest_factor_db", 0.0))
                    and float(m.get("low_end_crest_db", 99.0)) >= float(m.get("min_low_end_crest_db", 0.0)))
            # for the report only (loudness before mastering is the master's job, not a fault of the song)
            data["song_failed_checks"] = sorted(
                n for n, c in song_checks.items()
                if isinstance(c, dict) and not c.get("ok", True) and not c.get("advisory") and not _loudness_only(n, c))
        passes = max(1, int(max_passes))
        for pass_no in range(passes):
            gains = [10.0 ** (f / 20.0) for f in fader]
            with_backing = "backing_stem_path" in data
            with sf.SoundFile(str(mix_wav), "w", samplerate=int(sr), channels=2, subtype="FLOAT") as mfh, \
                    (sf.SoundFile(str(back_wav), "w", samplerate=int(sr), channels=2, subtype="FLOAT")
                     if with_backing else contextlib.nullcontext()) as bfh:
                for lo in range(0, n, block):
                    hi = min(n, lo + block)
                    mix = host[lo:hi].copy()
                    for a, g in zip(arrs, gains):
                        mix += a[lo:hi] * g
                    mfh.write(mix.astype("float32"))
                    if with_backing:
                        bfh.write((mix - vox[lo:hi]).astype("float32"))
            set_info = {"tracks": [dict(t, volume_db=fader[i], baseline_db=start[i]) for i, t in enumerate(tracks)]}
            result = critic.evaluate_and_recommend_mix(set_info, str(mix_wav), config, data)
            if not result.get("ok", True):
                return {"ran": False, "reason": " ".join(result.get("findings") or []) or "The mix could not be judged."}
            data["previous"] = result.get("progress")      # a move that changed nothing is not repeated
            moves = [m for m in (result.get("moves") or []) if 0 <= int(m.get("track_index", -1)) < len(fader)]
            history.append({"verdict": result.get("verdict"),
                            "failed_checks": list((result.get("release_gate") or {}).get("failed_checks") or []),
                            "moves": moves})
            # the last pass only checks: a move made after it would never be heard by the gate it is reported with
            if result.get("verdict") != "refine" or not moves or pass_no == passes - 1:
                break
            for m in moves:
                i = int(m["track_index"])
                if locked[i]:
                    continue
                fader[i] = round(max(start[i] - critic.MAX_TOTAL_MOVE_DB,
                                     min(start[i] + critic.MAX_TOTAL_MOVE_DB, top[i], fader[i] + float(m["delta_db"]))), 2)
    for st, f, f0 in zip(active, fader, start):
        st["fader_db"] = f
        st["fader_start_db"] = f0
    gate = result.get("release_gate") or {}
    return {
        "ran": True,
        # out of passes with moves still asked for: what is left needs a listen
        "verdict": "review" if result.get("verdict") == "refine" else result.get("verdict"),
        "section": not full_song,
        "passes": len(history),
        "findings": list(result.get("findings") or []),
        "failed_checks": list(gate.get("failed_checks") or []),
        "checks_run": list(gate.get("checks_run") or []),
        "full_gate": bool(gate.get("full_gate")),
        "lufs": result.get("lufs"),
        "true_peak_dbtp": result.get("true_peak_dbtp"),
        "fader_db": {str(st.get("role") or i): st["fader_db"] for i, st in enumerate(active)},
        "fader_start_db": {str(st.get("role") or i): st["fader_start_db"] for i, st in enumerate(active)},
        "song_failed_checks": list(data.get("song_failed_checks") or []),
        **({"stubbed_plugins": list(data["stubbed_plugins"])} if data.get("stubbed_plugins") else {}),
        "history": history,
        "reference": "session_mix" if session_mix else "source_files",
        "reference_note": reference_note,
    }


def soft_knee_ceiling(audio: Any, ceiling_lin: float, knee_db: float = 3.0) -> Any:
    """Peaks are rounded off above a knee 3 dB under the ceiling and never pass it; everything under the knee is left
    exactly as it was (a plain tanh over the whole stem also bent the quiet parts and pulled its peaks ~2 dB under)."""
    import numpy as np

    if ceiling_lin <= 0:
        return np.zeros_like(np.asarray(audio, dtype=np.float64))
    if knee_db <= 0:                                  # no knee: a hard clip at the ceiling (never above it)
        return np.clip(np.asarray(audio, dtype=np.float64), -ceiling_lin, ceiling_lin)
    knee = ceiling_lin * 10.0 ** (-knee_db / 20.0)
    span = ceiling_lin - knee
    mag = np.abs(audio)
    over = mag > knee
    if not np.any(over):
        return audio
    out = np.array(audio, dtype=np.float64, copy=True)
    out[over] = np.sign(out[over]) * (knee + span * np.tanh((mag[over] - knee) / span))
    return out


def _build_selective_fx_plan(
    sections: list[dict[str, Any]],
    selective_fx: list[str],
    fx_target_scope: str = "per_section_smart",
    fx_sparsity: str = "balanced",
    breakdown_style: str = "warm_pad_bridge",
) -> list[dict[str, Any]]:
    """Schedule bar-exact, non-constant DJ & transition FX cues aligned to song structure."""
    valid_meta = {item["id"]: item for item in SELECTIVE_DJ_FX_CATALOG}
    chosen = [str(x).strip().lower() for x in (selective_fx or []) if str(x).strip().lower() in valid_meta]
    if not chosen or not sections:
        return []
    scope = str(fx_target_scope or "per_section_smart").strip().lower()
    if scope not in ("selected_instruments", "per_section_smart", "full_track_master"):
        scope = "per_section_smart"
    sparsity = str(fx_sparsity or "balanced").strip().lower()
    if sparsity not in ("subtle", "balanced", "dramatic"):
        sparsity = "balanced"

    inst_roles = ["guitar_chops", "reverse_guitar", "beat_shifted", "reverse_pad", "pad", "keys", "strings_swells", "vocal_chops"]
    all_roles = ["all"]
    wet_scale = 0.78 if sparsity == "subtle" else (1.12 if sparsity == "dramatic" else 1.0)
    events: list[dict[str, Any]] = []

    is_zero_based = any(
        isinstance(s, dict) and s.get("start_bar") is not None and _soft_int(s.get("start_bar"), 1) == 0
        for s in sections
    )

    for idx, sec in enumerate(sections):
        if not isinstance(sec, dict):
            continue
        role = str(sec.get("role") or "groove").strip().lower()
        name = str(sec.get("name") or sec.get("label") or role.title()).strip()
        raw_sb = _soft_int(sec.get("start_bar"), 0 if is_zero_based else 1)
        raw_eb = _soft_int(
            sec.get("end_bar"),
            raw_sb + max(1, _soft_int(sec.get("bars"), 4) or 4) - (0 if is_zero_based else 1),
        )
        if is_zero_based:
            sb = max(1, raw_sb + 1)
            eb = max(sb, raw_eb)
        else:
            sb = max(1, raw_sb)
            eb = max(sb, raw_eb)
        span = eb - sb + 1

        def _roles_for(is_full_moment: bool) -> list[str]:
            if scope == "full_track_master":
                return list(all_roles)
            if scope == "selected_instruments":
                return list(inst_roles)
            return list(all_roles) if is_full_moment else list(inst_roles)

        if role in ("buildup", "pre_chorus", "riser"):
            tail_start = max(sb, eb - (1 if span >= 2 else 0))
            if "washout_riser" in chosen:
                events.append({
                    "fx_id": "washout_riser",
                    "label": "Washout Riser → Hard Cut",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": tail_start,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(True),
                    "peak_wet": round(min(0.85, 0.58 * wet_scale), 2),
                })
            if "filter_sweep" in chosen:
                events.append({
                    "fx_id": "filter_sweep",
                    "label": "Filter Sweep Up",
                    "direction": "up",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": sb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(True),
                    "peak_wet": round(min(0.85, 0.55 * wet_scale), 2),
                })
            if "stutter_gate" in chosen and (sparsity != "subtle" or idx > 0):
                events.append({
                    "fx_id": "stutter_gate",
                    "label": "1/8 → 1/16 Stutter Fill",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": tail_start,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(False),
                    "peak_wet": round(min(0.85, 0.52 * wet_scale), 2),
                })
            if "tape_stop" in chosen:
                events.append({
                    "fx_id": "tape_stop",
                    "label": "Pre-Drop Tape Stop",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": eb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(True),
                    "peak_wet": round(min(0.90, 0.72 * wet_scale), 2),
                })
            if "dubstep_wobble_fill" in chosen and sparsity != "subtle":
                events.append({
                    "fx_id": "dubstep_wobble_fill",
                    "label": "DJ Wobble Fill",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": eb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(False),
                    "peak_wet": round(min(0.85, 0.58 * wet_scale), 2),
                })

        elif role in ("breakdown", "intro", "outro"):
            # "Filter Washout" names its effect, so choosing that style is choosing the sweep; shimmer stays opt-in
            want_filter = ("filter_sweep" in chosen) or (role == "breakdown" and breakdown_style == "filter_washout")
            want_shimmer = "shimmer_breakdown" in chosen
            if want_filter:
                events.append({
                    "fx_id": "filter_sweep",
                    "label": "Filter Washout Sweep" if (role == "breakdown" and breakdown_style == "filter_washout") else "Warm Breakdown Sweep",
                    "direction": "up" if (role == "breakdown" and breakdown_style == "filter_washout") else "down",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": sb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(True),
                    "peak_wet": round(min(0.80, (0.60 if breakdown_style == "filter_washout" else 0.48) * wet_scale), 2),
                })
            if role == "breakdown" and breakdown_style == "filter_washout" and "washout_riser" in chosen:
                events.append({
                    "fx_id": "washout_riser",
                    "label": "Breakdown Washout -> Drop",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": max(sb, eb),
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(True),
                    "peak_wet": round(min(0.85, 0.56 * wet_scale), 2),
                })
            if want_shimmer:
                events.append({
                    "fx_id": "shimmer_breakdown",
                    "label": "Breakdown Shimmer Wash",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": sb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(False),
                    "peak_wet": round(min(0.75, 0.46 * wet_scale), 2),
                })

        elif role in ("verse", "groove") and sparsity in ("balanced", "dramatic"):
            # Turnaround bar only — never the whole verse!
            if "dub_delay_throws" in chosen:
                events.append({
                    "fx_id": "dub_delay_throws",
                    "label": "Turnaround Dub Throw",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": eb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(False),
                    "peak_wet": round(min(0.75, 0.44 * wet_scale), 2),
                })
            if "dubstep_wobble_fill" in chosen and sparsity == "dramatic":
                events.append({
                    "fx_id": "dubstep_wobble_fill",
                    "label": "Turnaround Wobble Fill",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": eb,
                    "end_bar": eb,
                    "target_scope": scope,
                    "target_roles": _roles_for(False),
                    "peak_wet": round(min(0.75, 0.48 * wet_scale), 2),
                })

        elif role in ("drop", "chorus") and sparsity in ("balanced", "dramatic"):
            if "drive_crunch" in chosen:
                events.append({
                    "fx_id": "drive_crunch",
                    "label": "Climax Drive Swell",
                    "section_name": name,
                    "section_role": role,
                    "start_bar": sb,
                    "end_bar": min(eb, sb + 1),
                    "target_scope": scope,
                    "target_roles": _roles_for(False),
                    "peak_wet": round(min(0.70, 0.36 * wet_scale), 2),
                })

    return events
SAMPLE_FLIP_AUDIO_TECHNIQUES = frozenset({
    "reverse_pad_swells",
    "reverse_guitar_swells",
    "guitar_chops",
    "beat_shifted_layers",
    "vocal_chops",
    "strings_violin_loops",
})
DEFAULT_SAMPLE_FLIP_TECHNIQUES = [
    "reverse_pad_swells",
    "reverse_guitar_swells",
    "guitar_chops",
    "beat_shifted_layers",
    "strings_violin_loops",
    "longer_phrase_loops",
    "match_reverb_fx",
    "ratchet_buildups",
    "filter_sweeps",
    "sidechain_pump",
]

# ---------------------------------------------------------------------------
# 3. Local Synth & AI Model Palette Scanner
# ---------------------------------------------------------------------------

_SYNTH_SPECS: list[dict[str, Any]] = [
    {
        "id": "ableton_live_12_suite",
        "name": "Ableton Live 12 Suite",
        "role": "DAW & Native Synths (Wavetable, Operator, Hybrid Reverb)",
        "kind": "daw",
        "patterns": ["ableton live 12 suite", "ableton live 12", "ableton live"],
    },
    {
        "id": "surge_xt",
        "name": "Surge XT",
        "role": "Hybrid wavetable / Reese / wobble synth",
        "kind": "synth",
        "patterns": ["surge xt", "surgext"],
    },
    {
        "id": "equator2",
        "name": "Equator2",
        "role": "Expressive atmospheric pads & MPE textures",
        "kind": "synth",
        "patterns": ["equator2", "equator 2"],
    },
    {
        "id": "vital",
        "name": "Vital",
        "role": "Spectral wavetable bass & wobble synth",
        "kind": "synth",
        "patterns": ["vital"],
    },
    {
        "id": "bassrift",
        "name": "BassRift",
        "role": "Dubstep sub / mid-bass shaper",
        "kind": "fx",
        "patterns": ["bassrift", "bass rift"],
    },
    {
        "id": "supermassive",
        "name": "ValhallaSupermassive",
        "role": "Lush atmospheric reverb & buildup washout",
        "kind": "fx",
        "patterns": ["valhallasupermassive"],
    },
    {
        "id": "filt_r",
        "name": "FILT-R",
        "role": "Resonant filter sweeps & movement",
        "kind": "fx",
        "patterns": ["filt-r", "filtr"],
    },
    {
        "id": "gate_12",
        "name": "GATE-12",
        "role": "Volume shaping & sidechain ducking pump",
        "kind": "fx",
        "patterns": ["gate-12", "gate12"],
    },
]

_AI_MODEL_SPECS: list[dict[str, Any]] = [
    {
        "id": "ace_step_1_5",
        "name": "ACE-Step 1.5",
        "dirs": ["ace-step-1.5", "ace-step"],
        "pkg": "acestep",
        "role": "Full-stem audio accompaniment & remix conditioning",
    },
    {
        "id": "tangoflux",
        "name": "TangoFlux",
        "dirs": ["tangoflux", "tango-flux"],
        "pkg": "tangoflux",
        "role": "Fast local risers, impacts, sweeps & dubstep FX generation",
    },
    {
        "id": "stable_audio_open",
        "name": "Stable Audio Open",
        "dirs": ["stable-audio", "stable-audio-open"],
        "pkg": "stable_audio_tools",
        "role": "Atmospheric textures, soundscapes & rhythmic loops",
    },
    {
        "id": "musicgen_melody",
        "name": "MusicGen-Melody",
        "dirs": ["musicgen", "musicgen-melody"],
        "pkg": "audiocraft",
        "role": "Melody-conditioned audio accompaniment",
    },
]


def _expand_path(raw: Any) -> Path | None:
    """`raw` as a Path with `~` expanded; None when empty.

    "~name" for a user this computer does not have stays as written instead of
    raising RuntimeError (which would fail the whole request).
    """
    text = str(raw or "").strip()
    if not text or "\x00" in text:
        return None
    p = Path(text)
    try:
        return p.expanduser()
    except RuntimeError:
        return p


def _hypnomix_home() -> Path:
    return _expand_path(os.environ.get("HYPNOMIX_HOME")) or (Path.home() / ".hypnomix")


def _safe_entries(directory: Path) -> list[Path]:
    try:
        if directory.exists() and directory.is_dir():
            return list(directory.iterdir())
    except OSError:
        pass
    return []


def _matches_any(name_lower: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if pat in name_lower:
            return True
    return False


def _windows_vst3_dirs() -> list[Path]:
    dirs: list[Path] = []
    cpf = os.environ.get("COMMONPROGRAMFILES") or os.environ.get("CommonProgramFiles")
    if cpf:
        dirs.append(Path(cpf) / "VST3")
    elif sys.platform == "win32" or os.name == "nt":
        dirs.append(Path(r"C:\Program Files\Common Files\VST3"))
    lad = os.environ.get("LOCALAPPDATA") or os.environ.get("LocalAppData")
    if lad:
        dirs.append(Path(lad) / "Programs" / "Common" / "VST3")
    elif sys.platform == "win32" or os.name == "nt":
        dirs.append(Path.home() / "AppData" / "Local" / "Programs" / "Common" / "VST3")
    return dirs


def scan_synth_palette(
    plugin_dirs: list[Path] | None = None,
    apps_dir: Path | None = None,
    models_dir: Path | None = None,
) -> dict[str, Any]:
    """Scan installed macOS & Windows VST3/AU synth/FX plugin folders and `~/.hypnomix/models/`."""
    if plugin_dirs is None:
        plugin_dirs = [
            Path("/Library/Audio/Plug-Ins/VST3"),
            Path.home() / "Library" / "Audio" / "Plug-Ins" / "VST3",
            Path("/Library/Audio/Plug-Ins/Components"),
            *_windows_vst3_dirs(),
        ]
    if apps_dir is None:
        apps_dir = Path("/Applications")
    if models_dir is None:
        models_dir = _hypnomix_home() / "models"

    discovered: list[tuple[str, str, str]] = []  # (name_lower, format, path_str)
    for pdir in plugin_dirs:
        fmt = "AU" if pdir.name.lower() == "components" else "VST3"
        for entry in _safe_entries(pdir):
            discovered.append((entry.name.lower(), fmt, str(entry)))

    for entry in _safe_entries(apps_dir):
        if entry.name.lower().startswith("ableton live"):
            discovered.append((entry.name.lower(), "App", str(entry)))

    synths: list[dict[str, Any]] = []
    installed_synths: list[str] = []
    for spec in _SYNTH_SPECS:
        matched_paths: list[str] = []
        matched_formats: list[str] = []
        for name_lower, fmt, path_str in discovered:
            if _matches_any(name_lower, spec["patterns"]):
                matched_paths.append(path_str)
                if fmt not in matched_formats:
                    matched_formats.append(fmt)
        installed = bool(matched_paths)
        if installed:
            installed_synths.append(spec["name"])
        synths.append({
            "id": spec["id"],
            "name": spec["name"],
            "kind": spec["kind"],
            "role": spec["role"],
            "installed": installed,
            "formats": matched_formats,
            "paths": matched_paths,
        })

    ai_models: list[dict[str, Any]] = []
    ready_models: list[str] = []
    for mspec in _AI_MODEL_SPECS:
        found_path = ""
        ready = False
        for sub in mspec["dirs"]:
            cand = models_dir / sub
            if _safe_entries(cand):
                ready = True
                found_path = str(cand)
                break
        if not ready:
            try:
                if importlib.util.find_spec(mspec["pkg"]) is not None:
                    ready = True
                    found_path = f"python:{mspec['pkg']}"
            except Exception:
                pass
        if ready:
            ready_models.append(mspec["name"])
        ai_models.append({
            "id": mspec["id"],
            "name": mspec["name"],
            "role": mspec["role"],
            "ready": ready,
            "path": found_path or str(models_dir / mspec["dirs"][0]),
        })

    return {
        "synths": synths,
        "ai_models": ai_models,
        "installed_synths": installed_synths,
        "ready_models": ready_models,
        "models_dir": str(models_dir),
    }


def _palette_daw_key(daw_target: str | None) -> str:
    low = str(daw_target or "studio").strip().lower()
    return "live" if low in ("ableton", "live") else "ardour"


def _fallback_palette_report(genre_id: str, daw_target: str) -> dict[str, Any]:
    """Deterministic fallback palette_report when hypnomix.app.daw_palette is unavailable."""
    is_live = _palette_daw_key(daw_target) == "live"
    if is_live:
        selected_chain = {
            "drums": {
                "plugin": "Drum Rack",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Ableton native Drum Rack for layered half-time kick/snare/hats.",
                "preset_hint": "Half-Time Dubstep Kit (Kick beat 1, Layered Snare beat 3)",
            },
            "sub_bass": {
                "plugin": "Operator",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Pure FM sine/sub with clean mono glide in 35-95 Hz range.",
                "preset_hint": "Mono Sine Sub + 45 ms Glide (<110 Hz)",
            },
            "mid_bass": {
                "plugin": "Wavetable",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Dual-oscillator Reese/wobble bass high-passed above 110 Hz.",
                "preset_hint": "Detuned Reese / Sync LFO Wobble (HPF >110 Hz)",
            },
            "chords_pad": {
                "plugin": "Wavetable",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Wide unison supersaw & atmospheric pad for spread 7th/9th chords.",
                "preset_hint": "Warm Unison Supersaw / Atmospheric Pad",
            },
            "lead_arp": {
                "plugin": "Wavetable",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Expressive risers, sweeps & top-line melodic accents.",
                "preset_hint": "Pitch-Sweep Riser & Shimmer Pluck",
            },
            "filter_fx": {
                "plugin": "Auto Filter",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Resonant 180 Hz -> 2400 Hz buildup sweep & drop snap.",
                "preset_hint": "LP24 Buildup Sweep (180-2400 Hz -> Open)",
            },
            "space_fx": {
                "plugin": "Hybrid Reverb",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Shimmering washout tail that hard-cuts to 0.0 on Drop Beat 1.",
                "preset_hint": "Shimmer Washout (0.05 -> 0.72 -> Hard Cut 0.0)",
            },
            "sidechain_fx": {
                "plugin": "Compressor",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Tight -10 dB ducking locked to half-time kick and snare.",
                "preset_hint": "Sidechain Duck -10 dB (Kick 1 & Snare 3)",
            },
        }
    else:
        selected_chain = {
            "drums": {
                "plugin": "Drum Rack · Dubstep Kit",
                "tier": "stock",
                "installed": True,
                "beats_free": False,
                "why": "Built-in HypnoMix Studio SoundFont drum kit for punchy half-time grooves.",
                "preset_hint": "Half-Time Dubstep Kit (Kick beat 1, Layered Snare beat 3)",
            },
            "sub_bass": {
                "plugin": "Surge XT",
                "tier": "free",
                "installed": True,
                "beats_free": False,
                "why": "Clean mono sine + subtle 2nd harmonic saturation in 35-95 Hz range.",
                "preset_hint": "Mono Sine Sub + 45 ms Glide (<110 Hz)",
            },
            "mid_bass": {
                "plugin": "Surge XT",
                "tier": "free",
                "installed": True,
                "beats_free": False,
                "why": "Stereo Reese / wobble wavetable mid-bass high-passed above 110 Hz.",
                "preset_hint": "Detuned Reese / LFO Wobble (HPF >110 Hz)",
            },
            "chords_pad": {
                "plugin": "Equator2",
                "tier": "licensed",
                "installed": True,
                "beats_free": True,
                "why": "Expressive multi-engine atmospheric pads & wide supersaw voicings.",
                "preset_hint": "Atmospheric Wide 7th/9th Pad (HPF >120 Hz)",
            },
            "lead_arp": {
                "plugin": "Surge XT",
                "tier": "free",
                "installed": True,
                "beats_free": False,
                "why": "Pitch-swept risers and impact FX triggers.",
                "preset_hint": "Buildup Pitch Riser & Sub-Impact",
            },
            "filter_fx": {
                "plugin": "FILT-R",
                "tier": "free",
                "installed": True,
                "beats_free": False,
                "why": "Smooth resonant filter sweeps (180 Hz -> 2400 Hz -> open).",
                "preset_hint": "LP24 Buildup Sweep (180-2400 Hz -> Open)",
            },
            "space_fx": {
                "plugin": "ValhallaSupermassive",
                "tier": "free",
                "installed": True,
                "beats_free": False,
                "why": "Lush Scorpio washout send ramping 0.05 -> 0.72 then hard-cutting to 0.0.",
                "preset_hint": "Scorpio Washout (0.05 -> 0.72 -> Hard Cut 0.0)",
            },
            "sidechain_fx": {
                "plugin": "GATE-12",
                "tier": "free",
                "installed": True,
                "beats_free": False,
                "why": "Precision -10 dB volume-shaping ducking aligned to drop kick & snare.",
                "preset_hint": "Half-Time Pump -10 dB (Beats 1 & 3)",
            },
        }
    rec = {
        "genre": genre_id,
        "daw_target": _palette_daw_key(daw_target),
        "selected_chain": selected_chain,
        "licensed_upgrades": [],
        "missing_free_recommendations": [],
        "summary": f"Using default {daw_target} pro sound-design chain for {genre_id}.",
    }
    return {
        "genre": genre_id,
        "daw_target": daw_target,
        "selected_chain": selected_chain,
        "licensed_upgrades": [],
        "missing_free_recommendations": [],
        "summary": rec["summary"],
        "recommendation": rec,
    }


def _build_palette_report(genre_id: str = "dubstep", daw_target: str = "studio") -> dict[str, Any]:
    """Query `hypnomix.app.daw_palette` with graceful fallback and unified keys."""
    mod = DP
    if mod is None:
        try:
            from hypnomix.app import daw_palette as mod  # type: ignore[no-redef]
        except Exception:
            mod = None
    if mod is None or not hasattr(mod, "get_full_palette_report"):
        return _fallback_palette_report(genre_id, daw_target)

    palette_daw = _palette_daw_key(daw_target)
    try:
        raw = mod.get_full_palette_report(genre_id=genre_id, daw_target=palette_daw)
    except Exception:
        return _fallback_palette_report(genre_id, daw_target)

    if not isinstance(raw, dict):
        return _fallback_palette_report(genre_id, daw_target)

    rec = raw.get("recommendation") if isinstance(raw.get("recommendation"), dict) else {}
    selected_chain = rec.get("selected_chain") or raw.get("selected_chain") or {}
    licensed_upgrades = list(rec.get("licensed_upgrades") or raw.get("licensed_upgrades") or [])
    missing_free = list(
        rec.get("missing_free_recommendations")
        or raw.get("missing_free_recommendations")
        or []
    )
    summary = str(rec.get("summary") or raw.get("summary") or "")

    merged = dict(raw)
    merged["genre"] = genre_id
    merged["daw_target"] = daw_target
    merged["selected_chain"] = selected_chain
    merged["licensed_upgrades"] = licensed_upgrades
    merged["missing_free_recommendations"] = missing_free
    merged["summary"] = summary
    if "recommendation" not in merged or not isinstance(merged["recommendation"], dict):
        merged["recommendation"] = {
            "genre": genre_id,
            "daw_target": palette_daw,
            "selected_chain": selected_chain,
            "licensed_upgrades": licensed_upgrades,
            "missing_free_recommendations": missing_free,
            "summary": summary,
        }
    return merged


# ---------------------------------------------------------------------------
# 4. Remix Status
# ---------------------------------------------------------------------------

def _get_technique_catalog() -> list[dict[str, Any]]:
    try:
        from hypnomix.app import daw_sample_flip as DSF
        return list(DSF.TECHNIQUE_CATALOG)
    except Exception:
        return []


def _get_technique_ids() -> frozenset[str]:
    try:
        from hypnomix.app import daw_sample_flip as DSF
        return DSF.TECHNIQUE_IDS
    except Exception:
        return frozenset(DEFAULT_SAMPLE_FLIP_TECHNIQUES)


def get_remix_status(daw_name: str | None = None, genre_id: str | None = None) -> dict[str, Any]:
    """Return full remix capabilities, DAW gate status, genres, and synth palette."""
    allowed, active_daw = is_generative_allowed(daw_name)
    palette = scan_synth_palette()
    daw_target = "ableton" if active_daw == "live" else "studio"
    gid = str(genre_id or START_GENRE[0]).strip().lower()
    if gid not in GENRE_PROFILES:
        gid = START_GENRE[0]
    palette_report = _build_palette_report(gid, daw_target)
    default_sub = GENRE_PROFILES[START_GENRE[0]]["substyles"][START_GENRE[1]]
    start = _start_settings()[0]
    from hypnomix.session import dubstep_synth_styles as DSS
    return {
        "ok": True,
        "allowed": allowed,
        "active_daw": active_daw,
        "disabled_for_daw": None if allowed else "reaper",
        "genres": GENRE_PROFILES,
        "dubstep_styles": DSS.dubstep_style_catalog(),
        "default_genre": START_GENRE[0],
        "default_substyle": START_GENRE[1],
        "start": remix_start(),
        "engines": list(ENGINE_MODES),
        "remix_iteration_modes": list(REMIX_ITERATION_MODES),
        "harmony_preset": dict(HYPNOHARMONY_SMOOTH_PRESET),
        "speed_modes": list(SPEED_MODES),
        "loop_length_modes": list(LOOP_LENGTH_MODES),
        "generation_policies": list(GENERATION_POLICIES),
        "allowed_instrument_catalog": list(ALLOWED_INSTRUMENT_CATALOG),
        "selective_dj_fx": list(SELECTIVE_DJ_FX_CATALOG),
        "fx_target_scopes": list(FX_TARGET_SCOPES),
        "fx_sparsity_modes": list(FX_SPARSITY_MODES),
        "breakdown_styles": list(BREAKDOWN_STYLES),
        "techniques": _get_technique_catalog(),
        "structure_modes": list(STRUCTURE_MODES),
        "length_modes": list(LENGTH_MODES),
        "instrument_roles": list(INSTRUMENT_ROLES),
        "instrument_action_values": list(INSTRUMENT_ACTION_VALUES),
        "placement_modes": list(PLACEMENT_MODES),
        "palette": palette,
        "palette_report": palette_report,
        "defaults": {
            "genre": START_GENRE[0],
            "substyle": START_GENRE[1],
            "dubstep_style": "",
            "dubstep_style_category": DSS.DEFAULT_CATEGORY,
            "engine_mode": "daw_native",
            "speed_mode": "medium",
            "preserve_amount": default_sub["preserve_default"],
            "keep_stems": start["keep_stems"],
            "target_bpm": float(default_sub["bpm"]),
            "conform_tempo": False,
            "drum_groove_mode": start["drum_groove_mode"],
            "auto_sections": True,
            "risers_impacts": True,
            "filter_sweep_intensity": default_sub["filter_sweep_default"],
            "sidechain_pump": default_sub["sidechain_default"],
            "wobble_rate": default_sub["wobble_rate_default"],
            "mpe_enabled": True,
            "grouped_alternatives": True,
            "daw_target": "live" if active_daw == "live" else "studio",
            "structure_mode": start["structure_mode"],
            "length_mode": "same",
            "variation_amount": 0.60,
            "loop_length_bars": 8,
            "match_original_levels_fx": True,
            "add_new_drums": True,
            "add_buildups": True,
            "add_breakdowns": True,
            "techniques": start["techniques"],
            "instrument_actions": start["instrument_actions"],
            "keep_vocal_harmonies": True,
            "placement_mode": start["placement_mode"],
            "add_to_session_scenes": True,
            "generate_sample_pads": False,
            "reference_track_path": "",
            "organic_only": False,
            "honor_intro_outro_fades": True,
            "breakdown_style": "auto_vary",
            "remix_blend_pct": 100.0,
        },
    }


# ---------------------------------------------------------------------------
# 5. Song Analysis
# ---------------------------------------------------------------------------

def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _parse_finite_float(raw: Any, field: str) -> float:
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"{field}: must be a finite number")
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field}: must be a finite number")
    if not math.isfinite(v):
        raise ValueError(f"{field}: must be a finite number")
    return v


def _soft_float(raw: Any, default: float) -> float:
    """`raw` as a finite number, or `default` for None, text, lists, NaN and infinity.

    For optional settings and data passed back from the browser, where a bad
    value should fall back to the default instead of failing the request.
    """
    if raw is None or isinstance(raw, bool):
        return float(default)
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        return float(default)
    return v if math.isfinite(v) else float(default)


def _soft_int(raw: Any, default: int) -> int:
    """`raw` as a whole number (|n| <= 1,000,000), or `default` when it is not one."""
    v = _soft_float(raw, float("nan"))
    if not math.isfinite(v) or abs(v) > 1_000_000:
        return int(default)
    return int(v)


def _remix_bpm(remix: Any) -> float:
    """The remix tempo (40-240 BPM) from a remix dict or its blueprint; 120 when neither has a usable one."""
    remix = remix if isinstance(remix, dict) else {}
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    for raw in (remix.get("target_bpm"), bp.get("target_bpm")):
        v = _soft_float(raw, 0.0)
        if v > 0:
            return max(40.0, min(240.0, v))
    return 120.0


def _soft_pcs(raw: Any) -> list[int]:
    """Pitch classes 0-11 from a list of note numbers, skipping anything that is not a number."""
    out: list[int] = []
    for t in raw if isinstance(raw, (list, tuple)) else []:
        v = _soft_int(t, -1)
        if v >= 0:
            out.append(v % 12)
    return out


def _parse_finite_int(raw: Any, field: str) -> int:
    v = _parse_finite_float(raw, field)
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{field}: must be a finite whole number")


def _norm_unit(raw: Any, default: float, *, field: str = "value", allow_none: bool = True) -> float:
    """Accept either 0.0-1.0 or 0-100 percentage and normalize to [0.0, 1.0]."""
    if raw is None:
        if allow_none:
            return default
        raise ValueError(f"{field}: must be a finite number")
    v = _parse_finite_float(raw, field)
    if v > 1.0:
        v = v / 100.0
    return round(_clamp(v, 0.0, 1.0), 4)


def _resolve_genre_substyle(
    genre_raw: Any,
    substyle_raw: Any,
) -> tuple[str, dict[str, Any], str, dict[str, Any]]:
    genre_id = str(genre_raw or "dubstep").strip().lower()
    if genre_id not in GENRE_PROFILES:
        genre_id = "dubstep"
    genre = GENRE_PROFILES[genre_id]
    if not genre.get("enabled"):
        raise ValueError(
            f"Genre '{genre['label']}' is not enabled yet ({genre.get('status_note', 'coming soon')}). "
            "Use 'dubstep' for V1."
        )
    substyles = genre["substyles"]
    sub_id = str(substyle_raw or genre["default_substyle"]).strip().lower()
    if sub_id not in substyles:
        sub_id = genre["default_substyle"]
    return genre_id, genre, sub_id, substyles[sub_id]


def _build_default_sections(total_bars: int) -> list[dict[str, Any]]:
    """Create contiguous intro/verse/buildup/drop/breakdown/outro sections summing to `total_bars`."""
    total_bars = max(8, int(total_bars))
    if total_bars <= 12:
        specs = [
            ("intro", "Intro", 2, 0.30),
            ("buildup", "Buildup", 2, 0.72),
            ("drop", "Drop", max(2, total_bars - 6), 1.0),
            ("outro", "Outro", 2, 0.25),
        ]
    elif total_bars <= 20:
        intro_b = 2
        verse_b = 2 if total_bars <= 16 else 4
        build_b = 4
        drop_b = max(4, total_bars - (intro_b + verse_b + build_b + 4))
        brk_b = 2
        outro_b = total_bars - (intro_b + verse_b + build_b + drop_b + brk_b)
        specs = [
            ("intro", "Intro", intro_b, 0.30),
            ("verse", "Verse", verse_b, 0.50),
            ("buildup", "Buildup", build_b, 0.78),
            ("drop", "Drop", drop_b, 1.0),
            ("breakdown", "Breakdown", brk_b, 0.42),
            ("outro", "Outro", max(1, outro_b), 0.25),
        ]
    else:
        # Proportional layout for 24, 32, 48, 64+ bars (guarantees >= 4-bar buildup)
        intro_b = max(2, round(total_bars * 0.125))
        verse_b = max(4, round(total_bars * 0.1875))
        build_b = max(4, round(total_bars * 0.125))
        drop_b = max(4, round(total_bars * 0.25))
        brk_b = max(4, round(total_bars * 0.1875))
        used = intro_b + verse_b + build_b + drop_b + brk_b
        outro_b = max(2, total_bars - used)
        # Adjust drop_b if rounding overshot
        diff = (used + outro_b) - total_bars
        if diff != 0:
            drop_b = max(4, drop_b - diff)
        specs = [
            ("intro", "Intro", intro_b, 0.30),
            ("verse", "Verse", verse_b, 0.50),
            ("buildup", "Buildup", build_b, 0.78),
            ("drop", "Drop", drop_b, 1.0),
            ("breakdown", "Breakdown", brk_b, 0.42),
            ("outro", "Outro", outro_b, 0.25),
        ]

    sections: list[dict[str, Any]] = []
    cur = 0
    for idx, (role, label, length, energy) in enumerate(specs):
        if idx == len(specs) - 1:
            end = total_bars
        else:
            end = min(total_bars, cur + max(1, length))
        if end <= cur:
            continue
        sections.append({
            "role": role,
            "label": label,
            "start_bar": cur,
            "end_bar": end,
            "bars": end - cur,
            "start_beat": float(cur * 4),
            "end_beat": float(end * 4),
            "energy": energy,
        })
        cur = end
    return sections


def _normalize_sections(raw_sections: Any, total_bars: int) -> list[dict[str, Any]]:
    if not isinstance(raw_sections, list) or not raw_sections:
        return _build_default_sections(total_bars)
    out: list[dict[str, Any]] = []
    cur = 0
    for idx, s in enumerate(raw_sections):
        if not isinstance(s, dict):
            continue
        role = str(s.get("role") or s.get("type") or "verse").strip().lower()
        if role not in ("intro", "verse", "buildup", "drop", "breakdown", "outro"):
            role = "drop" if "chorus" in role or "drop" in role else "verse"
        start_bar = _parse_finite_int(s["start_bar"], "sections.start_bar") if "start_bar" in s else cur
        if "end_bar" in s:
            end_bar = _parse_finite_int(s["end_bar"], "sections.end_bar")
        else:
            raw_b = s["bars"] if "bars" in s else 4
            end_bar = start_bar + max(1, _parse_finite_int(raw_b, "sections.bars"))
        end_bar = max(start_bar + 1, end_bar)
        energy = (
            _parse_finite_float(s["energy"], "sections.energy")
            if "energy" in s
            else (1.0 if role == "drop" else 0.5)
        )
        out.append({
            "role": role,
            "label": str(s.get("label") or role.title()),
            "start_bar": start_bar,
            "end_bar": end_bar,
            "bars": end_bar - start_bar,
            "start_beat": float(start_bar * 4),
            "end_beat": float(end_bar * 4),
            "energy": energy,
        })
        cur = end_bar
    return out or _build_default_sections(total_bars)


def _chords_for_bars(
    bars: int,
    root_pc: int,
    ivs: list[int],
    scale_name: str,
    substyle: dict[str, Any],
) -> list[str]:
    minor = DG._is_minor_like(scale_name)
    prog = substyle["prog_minor"] if minor else substyle["prog_major"]
    seventh = bool(substyle.get("seventh", True))
    return [DG._chord_label(root_pc, ivs, prog[b % len(prog)], seventh) for b in range(bars)]


def _map_ears_sections(ears_secs: list[dict[str, Any]], total_bars: int) -> list[dict[str, Any]]:
    """Map `hypnomix.ears.sections.analyse()` segments into remix roles."""
    if not ears_secs:
        return _build_default_sections(total_bars)
    n = len(ears_secs)
    mapped: list[dict[str, Any]] = []
    cur = 0
    for i, seg in enumerate(ears_secs):
        bcount = max(1, _soft_int(seg.get("bars"), 4) or 4)
        role_hint = str(seg.get("role") or "").lower()
        if i == 0:
            role = "intro"
        elif i == n - 1 and n >= 3:
            role = "outro"
        elif "chorus" in role_hint:
            role = "drop"
        elif i == 1 and n >= 4:
            role = "verse"
        elif i == 2 and n >= 4:
            role = "buildup"
        elif i > 2 and mapped and mapped[-1]["role"] == "drop":
            role = "breakdown"
        else:
            role = "drop" if i == n // 2 else "verse"
        mapped.append({
            "role": role,
            "label": role.title(),
            "start_bar": cur,
            "end_bar": cur + bcount,
            "bars": bcount,
            "start_beat": float(cur * 4),
            "end_beat": float((cur + bcount) * 4),
            "energy": 1.0 if role == "drop" else (0.78 if role == "buildup" else 0.45),
        })
        cur += bcount
    # Ensure at least one buildup and one drop exist for dubstep structure
    roles = {s["role"] for s in mapped}
    if "drop" not in roles and len(mapped) >= 2:
        mid = len(mapped) // 2
        mapped[mid]["role"] = "drop"
        mapped[mid]["label"] = "Drop"
        mapped[mid]["energy"] = 1.0
    if "buildup" not in roles and len(mapped) >= 3:
        drop_idx = next((i for i, s in enumerate(mapped) if s["role"] == "drop"), 1)
        if drop_idx > 0:
            mapped[drop_idx - 1]["role"] = "buildup"
            mapped[drop_idx - 1]["label"] = "Buildup"
            mapped[drop_idx - 1]["energy"] = 0.78
    return mapped


def _chord_label_from_quality(root_pc: int, quality: str) -> str:
    q = str(quality or "maj").strip().lower()
    if q == "rest":
        return "N.C."
    rname = DG.ROOT_NAMES[int(root_pc) % 12]
    if q == "min":
        return f"{rname}m"
    if q == "sus2":
        return f"{rname}sus2"
    if q == "sus4":
        return f"{rname}sus4"
    if q == "5":
        return f"{rname}5"
    return rname


def _tones_from_quality(root_pc: int, quality: str) -> list[int]:
    q = str(quality or "maj").strip().lower()
    r = int(root_pc) % 12
    if q == "rest":
        return []
    ivs_map = {
        "maj": (0, 4, 7),
        "min": (0, 3, 7),
        "sus2": (0, 2, 7),
        "sus4": (0, 5, 7),
        "5": (0, 7),
    }
    ivs = ivs_map.get(q, (0, 4, 7))
    return [(r + iv) % 12 for iv in ivs]


def _bar_chords_from_metadata(
    bars: int,
    root_pc: int,
    ivs: list[int],
    scale_name: str,
    substyle: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build deterministic `bar_chords` list when operating from metadata only."""
    minor = DG._is_minor_like(scale_name)
    prog = substyle["prog_minor"] if minor else substyle["prog_major"]
    seventh = bool(substyle.get("seventh", True))
    out: list[dict[str, Any]] = []
    for b in range(bars):
        deg = prog[b % len(prog)]
        c_root = (root_pc + ivs[deg % len(ivs)]) % 12
        third_pc = (root_pc + ivs[(deg + 2) % len(ivs)]) % 12
        fifth_pc = (root_pc + ivs[(deg + 4) % len(ivs)]) % 12
        third_iv = (third_pc - c_root) % 12
        quality = "min" if third_iv == 3 else "maj"
        tones = [c_root, third_pc, fifth_pc]
        label = DG._chord_label(root_pc, ivs, deg, seventh)
        out.append({
            "bar": b,
            "root_pc": c_root,
            "quality": quality,
            "label": label,
            "tones": tones,
            "energy": 0.6,
            "confidence": 1.0,
        })
    return out


def _normalize_bar_chords(raw: Any, bars: int) -> list[dict[str, Any]] | None:
    """Validate and normalize caller-supplied `bar_chords`."""
    if not isinstance(raw, list) or not raw:
        return None
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        q = str(item.get("quality") or "maj").strip().lower()
        if q not in ("maj", "min", "sus2", "sus4", "5", "rest"):
            q = "min" if "m" in q and "maj" not in q else "maj"
        r_pc = _soft_int(item.get("root_pc"), 0) % 12
        raw_tones = item.get("tones")
        if q == "rest":
            tones: list[int] = []
        elif isinstance(raw_tones, list) and raw_tones:
            tones = _soft_pcs(raw_tones) or _tones_from_quality(r_pc, q if q in ("maj", "min", "sus2", "sus4", "5") else ("min" if q == "m7" else "maj"))
        else:
            tones = _tones_from_quality(r_pc, q)
        label = str(item.get("label") or _chord_label_from_quality(r_pc, q))
        out.append({
            "bar": _soft_int(item.get("bar"), idx),
            "root_pc": r_pc,
            "quality": q,
            "label": label,
            "tones": tones,
            "energy": round(_soft_float(item.get("energy"), 0.0 if q == "rest" else 0.7), 4),
            "confidence": round(_soft_float(item.get("confidence"), 1.0), 4),
        })
    if not out:
        return None
    # Pad if fewer bars than requested by cycling last chord (or rest)
    while len(out) < bars:
        last = dict(out[-1])
        last["bar"] = len(out)
        out.append(last)
    return out[:bars]


def _half_bar_chords_from_bar_chords(bar_chords: list[dict[str, Any]], bars: int) -> list[dict[str, Any]]:
    """Expand per-bar `bar_chords` into 2-beat `half_bar_chords` (respecting `second_half`)."""
    out: list[dict[str, Any]] = []
    for b in range(bars):
        bc = bar_chords[b] if b < len(bar_chords) else bar_chords[-1]
        second = bc.get("second_half") if isinstance(bc.get("second_half"), dict) else None
        for half_idx in (0, 1):
            src = second if (half_idx == 1 and second is not None) else bc
            h = b * 2 + half_idx
            out.append({
                "half_bar": h,
                "bar": b,
                "half": half_idx,
                "start_beat": round(float(h * 2.0), 4),
                "dur_beats": 2.0,
                "root_pc": _soft_int(src.get("root_pc"), 0) % 12,
                "quality": str(src.get("quality") or "maj").strip().lower(),
                "label": str(src.get("label") or ""),
                "tones": list(src.get("tones") or []),
                "bass_pc": src.get("bass_pc"),
                "energy": round(_soft_float(src.get("energy"), _soft_float(bc.get("energy"), 0.6)), 4),
                "confidence": round(_soft_float(src.get("confidence"), 1.0), 4),
            })
    return out


def _normalize_half_bar_chords(raw: Any, bars: int) -> list[dict[str, Any]] | None:
    """Validate and normalize caller-supplied `half_bar_chords` (2-beat resolution)."""
    if not isinstance(raw, list) or not raw:
        return None
    out: list[dict[str, Any]] = []
    valid_q = ("maj", "min", "sus2", "sus4", "m7", "maj7", "5", "rest")
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        q = str(item.get("quality") or "maj").strip().lower()
        if q not in valid_q:
            q = "min" if "m" in q and "maj" not in q else "maj"
        r_pc = _soft_int(item.get("root_pc"), 0) % 12
        raw_tones = item.get("tones")
        if q == "rest":
            tones: list[int] = []
        elif isinstance(raw_tones, list) and raw_tones:
            tones = _soft_pcs(raw_tones) or _tones_from_quality(r_pc, q if q in ("maj", "min", "sus2", "sus4", "5") else ("min" if q == "m7" else "maj"))
        else:
            q_base = "min" if q == "m7" else ("maj" if q == "maj7" else q)
            tones = _tones_from_quality(r_pc, q_base)
            if q == "m7":
                tones.append((r_pc + 10) % 12)
            elif q == "maj7":
                tones.append((r_pc + 11) % 12)
        label = str(item.get("label") or _chord_label_from_quality(r_pc, q if q not in ("m7", "maj7") else ("min" if q == "m7" else "maj")))
        h_idx = _soft_int(item.get("half_bar"), idx)
        out.append({
            "half_bar": h_idx,
            "bar": _soft_int(item.get("bar"), h_idx // 2),
            "half": _soft_int(item.get("half"), h_idx % 2),
            "start_beat": round(_soft_float(item.get("start_beat"), h_idx * 2.0), 4),
            "dur_beats": round(_soft_float(item.get("dur_beats"), 2.0), 4),
            "root_pc": r_pc,
            "quality": q,
            "label": label,
            "tones": tones,
            "bass_pc": item.get("bass_pc"),
            "energy": round(_soft_float(item.get("energy"), 0.0 if q == "rest" else 0.7), 4),
            "confidence": round(_soft_float(item.get("confidence"), 1.0), 4),
        })
    if not out:
        return None
    target_n = bars * 2
    while len(out) < target_n:
        last = dict(out[-1])
        h_idx = len(out)
        last["half_bar"] = h_idx
        last["bar"] = h_idx // 2
        last["half"] = h_idx % 2
        last["start_beat"] = round(float(h_idx * 2.0), 4)
        out.append(last)
    return out[:target_n]


def _normalize_audio_sources(raw: Any) -> list[dict[str, Any]]:
    """Normalize string/Path or `{path, start_sec, name}` entries to existing files."""
    if not raw:
        return []
    items = raw if isinstance(raw, (list, tuple)) else [raw]
    out: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, (str, Path)):
            p_str = str(item).strip()
            start_sec = 0.0
            name = Path(p_str).stem if p_str else ""
        elif isinstance(item, dict):
            p_str = str(
                item.get("path")
                or item.get("filePath")
                or item.get("sourcePath")
                or item.get("source")
                or ""
            ).strip()
            try:
                start_sec = max(0.0, _soft_float(item.get("start_sec"), 0.0))
            except (TypeError, ValueError):
                start_sec = 0.0
            name = str(item.get("name") or (Path(p_str).stem if p_str else ""))
        else:
            continue
        if not p_str:
            continue
        p = _expand_path(p_str)
        if p is None:
            continue
        try:
            is_file = p.is_file()
        except OSError:
            is_file = False
        if is_file:
            out.append({"path": p, "start_sec": start_sec, "name": name})
    return out


_ARDOUR_SUPERCLOCK_HZ = 282240000.0


def _parse_ardour_time_sec(raw: str | None) -> float | None:
    """Parse a HypnoMix Studio superclock timestamp like 'a5112271920' or 'a5112271920@a0'."""
    if not raw:
        return None
    s = str(raw).strip()
    if s.startswith("a"):
        s = s[1:]
    try:
        return float(int(s)) / _ARDOUR_SUPERCLOCK_HZ
    except (TypeError, ValueError):
        return None


def _extract_ardour_tiled_sources(session_dir: str | Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read a HypnoMix Studio session's `.ardour` playlist so looped regions (e.g. 8-bar
    guitar loops tiled 18x across a 4-minute song) are placed at every real timeline offset.
    Returns `(harmonic_sources, drum_sources)`.
    """
    sdir = _expand_path(session_dir)
    if sdir is None or not sdir.is_dir():
        return [], []

    def _mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0  # deleted between the listing and now (Ardour rewrites its autosave)

    candidates = sorted(
        list(sdir.glob("*.autosave.ardour")) + list(sdir.glob("*.ardour")),
        key=_mtime,
        reverse=True,
    )
    if not candidates:
        return [], []
    audio_dirs = list(sdir.glob("interchange/*/audiofiles"))
    if not audio_dirs:
        return [], []
    audio_dir = audio_dirs[0]

    try:
        root = ET.parse(str(candidates[0])).getroot()
    except Exception:
        return [], []

    src_map: dict[str, Path] = {}
    for src in root.findall(".//Source"):
        sid = src.attrib.get("id")
        sname = src.attrib.get("name")
        if sid and sname:
            # Only the file name: a source name holding a path must not reach
            # outside the session's audio folder.
            cand = audio_dir / Path(sname).name
            if cand.exists():
                src_map[sid] = cand

    harm_primary: list[dict[str, Any]] = []
    harm_fallback: list[dict[str, Any]] = []
    drum_sources: list[dict[str, Any]] = []

    for pl in root.findall(".//Playlist"):
        pl_name = str(pl.attrib.get("name") or "")
        low = pl_name.lower()
        if any(v in low for v in ("vocal", "vox", "harm", "lead", "choir", "sing", "breath", "click", "01_dubstep", "02_mono", "03_melodic", "04_atmospheric", "05_risers")):
            continue
        is_drum = any(d in low for d in ("drum", "kick", "snare", "hat", "perc", "kit", "beat", "tom"))
        is_primary_harm = any(h in low for h in ("bass", "piano", "key", "rhodes", "wurli", "organ", "guitar", "gtr", "acoustic"))
        is_secondary_harm = any(h in low for h in ("synth", "pad", "equator", "string", "chord", "vital", "surge"))

        regs = pl.findall("./Region")
        if not regs:
            continue

        target_list: list[dict[str, Any]] | None = None
        if is_drum:
            target_list = drum_sources
        elif is_primary_harm:
            target_list = harm_primary
        elif is_secondary_harm:
            target_list = harm_fallback
        if target_list is None:
            continue

        for reg in regs[:24]:
            sid = reg.attrib.get("source-0") or reg.attrib.get("master-source-0")
            wav_p = src_map.get(sid or "")
            if wav_p is None:
                continue
            raw_len = reg.attrib.get("length") or ""
            raw_pos = reg.attrib.get("position")
            raw_src_start = reg.attrib.get("start")
            start_sec = 0.0
            length_sec: float | None = None
            src_offset_sec = _parse_ardour_time_sec(raw_src_start) or 0.0
            if "@" in raw_len:
                l_part, p_part = raw_len.split("@", 1)
                length_sec = _parse_ardour_time_sec(l_part)
                parsed_pos = _parse_ardour_time_sec(p_part)
                if parsed_pos is not None:
                    start_sec = parsed_pos
            else:
                length_sec = _parse_ardour_time_sec(raw_len)
                parsed_pos = _parse_ardour_time_sec(raw_pos)
                if parsed_pos is not None:
                    start_sec = parsed_pos
            target_list.append({
                "path": str(wav_p),
                "start_sec": round(max(0.0, start_sec), 4),
                "src_offset_sec": round(max(0.0, src_offset_sec), 4),
                "length_sec": round(length_sec, 4) if length_sec and length_sec > 0 else None,
                "name": pl_name,
                "weight": 0.45 if is_primary_harm else 1.25,  # prevent 5 stacked guitars from drowning out bass/synth stems
            })

    # Combine primary harmonic tracks (Bass/Piano/Guitar) with synth/string beds (e.g. Equator2,
    # Strings) so full-song bass/chord stems aren't discarded when guitars are present.
    harm = (harm_primary[:64] + harm_fallback[:32]) if (harm_primary or harm_fallback) else []
    return harm[:96], drum_sources[:32]


# Latest start (and longest offset) honoured for one audio source: 3 hours.
_MAX_SOURCE_START_SEC = 3.0 * 3600.0


def _load_and_sum_audio(
    sources: list[dict[str, Any]],
    sr: int = 22050,
    max_tracks: int = 96,
) -> tuple[Any, float]:
    """Load and sum audio region sources into mono float32 at `sr` Hz (caches files by path
    so looped regions tiled across a session are loaded from disk only once)."""
    if not sources:
        return None, 0.0
    import numpy as np

    file_cache: dict[str, Any] = {}
    tracks_data: list[tuple[int, Any]] = []
    max_end = 0
    for src in sources[:max_tracks]:
        if not isinstance(src, dict) or not src.get("path"):
            continue
        p = str(src["path"])
        # Finite and at most 3 hours: an infinite or huge start would make
        # int() fail or allocate gigabytes of silence for the mix.
        start_sec = max(0.0, min(_MAX_SOURCE_START_SEC, _soft_float(src.get("start_sec"), 0.0)))
        length_sec = src.get("length_sec")
        y = file_cache.get(p)
        if y is None:
            orig_sr = sr
            try:
                import soundfile as sf

                data, orig_sr = sf.read(p, dtype="float32", always_2d=True)
                if data.size > 0:
                    y = np.mean(data, axis=1, dtype=np.float32)
            except Exception:
                y = None
            if y is None:
                try:
                    import librosa

                    y, orig_sr = librosa.load(p, sr=sr, mono=True)
                    y = np.asarray(y, dtype=np.float32)
                except Exception:
                    continue
            if y is None or y.size == 0:
                continue
            if not math.isfinite(float(np.sum(y))):
                y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
            if orig_sr != sr:
                import librosa

                y = librosa.resample(y, orig_sr=orig_sr, target_sr=sr).astype(np.float32, copy=False)
            file_cache[p] = y
        src_off_sec = max(0.0, min(_MAX_SOURCE_START_SEC, _soft_float(src.get("src_offset_sec"), 0.0)))
        s0 = int(round(src_off_sec * sr))
        if s0 >= y.shape[0]:
            continue  # the region starts past the end of its file: nothing to play
        seg = y[s0:]
        if length_sec is not None:
            len_val = _soft_float(length_sec, 0.0)
            if len_val > 0:
                seg = seg[: max(1, int(round(min(len_val, _MAX_SOURCE_START_SEC) * sr)))]
        if seg.size == 0:
            continue
        w = _soft_float(src.get("weight"), 1.0)
        if w != 1.0:
            seg = seg * w
        offset = max(0, int(round(start_sec * sr)))
        end = offset + int(seg.shape[0])
        if end > max_end:
            max_end = end
        tracks_data.append((offset, seg))

    if not tracks_data or max_end <= 0:
        return None, 0.0

    mix = np.zeros(max_end, dtype=np.float32)
    for offset, y in tracks_data:
        mix[offset : offset + y.shape[0]] += y

    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 1.0:
        mix = mix / peak
    return mix, float(max_end) / float(sr)


# Krumhansl-Schmuckler tonal hierarchy profiles (C=0 .. B=11)
_KS_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
_KS_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)


def _detect_sections_from_energy(
    bar_energies: list[float],
    bars: int,
) -> list[dict[str, Any]]:
    """Derive musical section boundaries (`intro`, `verse`, `buildup`, `drop`, `breakdown`, `outro`)
    from the real per-bar RMS energy curve."""
    if not bar_energies or len(bar_energies) < 8:
        return _build_default_sections(bars)

    e_min = min(bar_energies)
    e_max = max(bar_energies)
    if (e_max - e_min) < 0.12 or e_max < 1e-4:
        return _build_default_sections(bars)

    block_size = 4 if bars >= 16 else 2
    blocks: list[dict[str, Any]] = []
    cur = 0
    while cur < bars:
        end = min(bars, cur + block_size)
        if bars - end > 0 and (bars - end) < max(2, block_size // 2):
            end = bars
        seg_e = sum(bar_energies[cur:end]) / max(1, end - cur)
        blocks.append({"start_bar": cur, "end_bar": end, "energy": round(seg_e, 4)})
        cur = end

    if len(blocks) < 2:
        return _build_default_sections(bars)

    energies = sorted(b["energy"] for b in blocks)
    hi_thresh = max(0.68, energies[int(round(0.65 * (len(energies) - 1)))])
    lo_thresh = min(0.42, energies[int(round(0.30 * (len(energies) - 1)))])

    roles: list[str] = []
    seen_drop = False
    for idx, blk in enumerate(blocks):
        en = blk["energy"]
        if en >= hi_thresh:
            role = "drop"
            seen_drop = True
        elif idx == 0 and en <= max(lo_thresh, 0.50):
            role = "intro"
        elif idx == len(blocks) - 1 and en <= max(lo_thresh, 0.50):
            role = "outro"
        elif seen_drop and en <= max(lo_thresh, 0.50):
            role = "breakdown"
        else:
            role = "verse"
        roles.append(role)

    # Guarantee at least one drop (highest-energy block)
    if "drop" not in roles:
        best_idx = max(range(len(blocks)), key=lambda i: blocks[i]["energy"])
        roles[best_idx] = "drop"

    # Mark the non-drop block immediately preceding each drop as buildup
    for idx in range(1, len(roles)):
        if roles[idx] == "drop" and roles[idx - 1] not in ("drop", "buildup"):
            if idx - 1 == 0 and len(roles) > 2:
                # Keep intro if song has >= 3 blocks, else promote to buildup
                if blocks[0]["energy"] >= 0.35:
                    roles[0] = "buildup"
            else:
                roles[idx - 1] = "buildup"

    # Merge contiguous blocks sharing the same role
    merged: list[dict[str, Any]] = []
    for blk, role in zip(blocks, roles):
        if merged and merged[-1]["role"] == role:
            prev = merged[-1]
            prev_bars = prev["bars"]
            new_bars = blk["end_bar"] - blk["start_bar"]
            prev["end_bar"] = blk["end_bar"]
            prev["bars"] = prev["end_bar"] - prev["start_bar"]
            prev["end_beat"] = float(prev["end_bar"] * 4)
            prev["energy"] = round(
                (prev["energy"] * prev_bars + blk["energy"] * new_bars) / max(1, prev["bars"]),
                4,
            )
        else:
            bcount = blk["end_bar"] - blk["start_bar"]
            merged.append({
                "role": role,
                "label": role.title(),
                "start_bar": blk["start_bar"],
                "end_bar": blk["end_bar"],
                "bars": bcount,
                "start_beat": float(blk["start_bar"] * 4),
                "end_beat": float(blk["end_bar"] * 4),
                "energy": blk["energy"],
            })
    return merged


def _scan_harmonic_audio(
    mix: Any,
    sr: int,
    bpm: float | None,
    explicit_bars: int | None,
    cap_bars: bool = False,
) -> dict[str, Any]:
    """Scan full-song key, bar-by-bar chord progression, and energy sections from mono audio."""
    import librosa
    import numpy as np

    hop = 512
    dur_sec = float(mix.shape[0]) / float(sr)

    # Estimate BPM if caller did not provide one
    if bpm is None:
        try:
            tempo, _ = librosa.beat.beat_track(y=mix, sr=sr)
            t_val = float(np.asarray(tempo).reshape(-1)[0])
            bpm = _clamp(t_val, 40.0, 240.0) if t_val > 0 else 120.0
        except Exception:
            bpm = 120.0

    bar_sec = 4.0 * 60.0 / float(bpm)
    audio_bars = max(1, int(math.ceil(dur_sec / max(1e-6, bar_sec))))
    if explicit_bars is None:
        bars = max(8, min(256, audio_bars))
    elif cap_bars:
        bars = max(4, min(256, int(explicit_bars)))
    else:
        bars = max(int(explicit_bars), min(256, audio_bars))

    # Pad very short audio so CQT never fails
    y_work = mix
    if y_work.shape[0] < 4096:
        y_work = np.pad(y_work, (0, 4096 - y_work.shape[0]), mode="constant")

    chroma = librosa.feature.chroma_cqt(y=y_work, sr=sr, hop_length=hop)
    rms = librosa.feature.rms(y=y_work, frame_length=2048, hop_length=hop)[0]
    n_frames = min(chroma.shape[1], rms.shape[0])
    chroma = chroma[:, :n_frames]
    rms = rms[:n_frames]

    # Global key & scale via Krumhansl-Schmuckler correlation on RMS-weighted chroma
    weights = np.maximum(rms, 0.0)
    if float(np.sum(weights)) > 1e-6:
        global_chroma = np.average(chroma, axis=1, weights=weights)
    else:
        global_chroma = np.mean(chroma, axis=1)

    ks_maj = np.asarray(_KS_MAJOR, dtype=np.float64)
    ks_min = np.asarray(_KS_MINOR, dtype=np.float64)
    gc = np.asarray(global_chroma, dtype=np.float64)
    gc_centered = gc - np.mean(gc)
    gc_norm = float(np.linalg.norm(gc_centered))

    best_corr = -2.0
    best_root = 9  # A
    best_scale = "Minor"
    if gc_norm > 1e-8:
        for r in range(12):
            for prof, sname in ((ks_maj, "Major"), (ks_min, "Minor")):
                rolled = np.roll(prof, r)
                rc = rolled - np.mean(rolled)
                corr = float(np.dot(gc_centered, rc) / (gc_norm * float(np.linalg.norm(rc)) + 1e-12))
                if corr > best_corr:
                    best_corr = corr
                    best_root = r
                    best_scale = sname

    root_pc = best_root
    root_name = DG.ROOT_NAMES[root_pc]
    scale_name = best_scale
    ivs = DG.SCALES[scale_name]
    scale_pcs = {(root_pc + iv) % 12 for iv in ivs}

    # Build 12 x {maj, min, sus2, sus4} L2-normalized templates
    template_specs: list[tuple[int, str, Any, float, list[int]]] = []
    q_defs = (
        ("maj", (0, 4, 7), (1.0, 0.9, 0.9), 0.0),
        ("min", (0, 3, 7), (1.0, 0.9, 0.9), 0.0),
        ("sus2", (0, 2, 7), (1.0, 0.85, 0.9), -0.025),
        ("sus4", (0, 5, 7), (1.0, 0.85, 0.9), -0.025),
    )
    for r in range(12):
        for qname, q_ivs, q_w, prior in q_defs:
            vec = np.zeros(12, dtype=np.float64)
            tones = []
            for iv, w in zip(q_ivs, q_w):
                pc = (r + iv) % 12
                vec[pc] = w
                tones.append(pc)
            vec /= float(np.linalg.norm(vec))
            template_specs.append((r, qname, vec, prior, tones))

    # First pass: compute per-bar RMS
    bar_rms_list: list[float] = []
    bar_frame_ranges: list[tuple[int, int]] = []
    for b in range(bars):
        t0 = b * bar_sec
        t1 = (b + 1) * bar_sec
        f0 = int(librosa.time_to_frames(t0, sr=sr, hop_length=hop))
        f1 = int(librosa.time_to_frames(t1, sr=sr, hop_length=hop))
        f0 = max(0, f0)
        f1 = min(n_frames, max(f0, f1))
        bar_frame_ranges.append((f0, f1))
        if f1 > f0 and t0 < dur_sec:
            bar_rms_list.append(float(np.mean(rms[f0:f1])))
        else:
            bar_rms_list.append(0.0)

    max_bar_rms = max(bar_rms_list) if bar_rms_list else 0.0
    silence_thresh = max(1e-4, 0.06 * max_bar_rms)

    bar_chords: list[dict[str, Any]] = []
    bar_energies: list[float] = []
    prev_chord: tuple[int, str] | None = None

    for b in range(bars):
        f0, f1 = bar_frame_ranges[b]
        b_rms = bar_rms_list[b]
        energy = round(b_rms / max_bar_rms, 4) if max_bar_rms > 1e-6 else 0.0
        bar_energies.append(energy)

        if b_rms < silence_thresh or f1 <= f0:
            bar_chords.append({
                "bar": b,
                "root_pc": root_pc,
                "quality": "rest",
                "label": "N.C.",
                "tones": [],
                "energy": energy,
                "confidence": 1.0,
            })
            prev_chord = None
            continue

        bc = np.mean(chroma[:, f0:f1], axis=1).astype(np.float64)
        bc_norm = float(np.linalg.norm(bc))
        if bc_norm < 1e-8:
            bar_chords.append({
                "bar": b,
                "root_pc": root_pc,
                "quality": "rest",
                "label": "N.C.",
                "tones": [],
                "energy": energy,
                "confidence": 1.0,
            })
            prev_chord = None
            continue
        bc_unit = bc / bc_norm

        best_score = -1e9
        best_raw = 0.0
        best_entry: tuple[int, str, list[int]] = (root_pc, "min" if scale_name == "Minor" else "maj", [])
        for r, qname, vec, prior, tones in template_specs:
            raw_cos = float(np.dot(bc_unit, vec))
            score = raw_cos + prior
            if prev_chord == (r, qname):
                score += 0.035  # subtle continuity bias to avoid mid-phrase jitter
            if set(tones).issubset(scale_pcs):
                score += 0.015  # subtle diatonic tie-breaker
            if score > best_score:
                best_score = score
                best_raw = raw_cos
                best_entry = (r, qname, tones)

        chosen_r, chosen_q, chosen_tones = best_entry
        prev_chord = (chosen_r, chosen_q)
        bar_chords.append({
            "bar": b,
            "root_pc": chosen_r,
            "quality": chosen_q,
            "label": _chord_label_from_quality(chosen_r, chosen_q),
            "tones": list(chosen_tones),
            "energy": energy,
            "confidence": round(float(_clamp(best_raw, 0.0, 1.0)), 4),
        })

    sections = _detect_sections_from_energy(bar_energies, bars)
    return {
        "bpm": round(float(bpm), 2),
        "bars": bars,
        "root": root_name,
        "root_pc": root_pc,
        "scale": scale_name,
        "ivs": ivs,
        "bar_chords": bar_chords,
        "chords": [c["label"] for c in bar_chords],
        "sections": sections,
    }


def _dedup_beat_hits(offsets: list[float], min_gap: float = 0.08) -> list[float]:
    if not offsets:
        return []
    out: list[float] = []
    for pos in sorted(offsets):
        p = round(float(pos), 3)
        if not out or (p - out[-1]) >= min_gap:
            out.append(p)
    return out


def _sections_from_drum_groove(
    drum_groove: dict[str, Any],
    bar_chords: list[dict[str, Any]] | None,
    bars: int,
) -> list[dict[str, Any]] | None:
    """Section map from how busy the song's own drums are bar by bar (kicks, snares, half-weight hats), blended
    with how loud its harmony is (70/30). The drums say where a song lifts and drops far better than chord
    loudness alone. None when the song has no drums to read."""
    rows = drum_groove.get("bars") if isinstance(drum_groove, dict) and drum_groove.get("has_user_drums") else None
    # Only real drums say where a song lifts: drum tracks or drum MIDI. Note attacks counted in a full mix (a
    # drumless ballad read through `audio_path`) are not drums.
    if not isinstance(rows, list) or bars < 8 or drum_groove.get("source") not in ("drum_tracks", "midi"):
        return None
    dens = [0.0] * bars
    # Capped per bar, so a one-bar snare roll or a hat run never outweighs a whole drop's groove. Drum MIDI holds
    # the exact hits (a busy groove is 4 kicks, 4 snares, 8 hats); the audio reader counts onsets per band, about
    # twice that on a busy bar, so its caps are twice as high.
    k_cap, s_cap, h_cap = (4, 4, 8) if drum_groove.get("source") == "midi" else (8, 8, 16)
    for row in rows:
        if not isinstance(row, dict):
            continue
        b = _soft_int(row.get("bar"), -1)
        if 0 <= b < bars:
            dens[b] = (min(k_cap, len(row.get("kicks") or [])) + min(s_cap, len(row.get("snares") or []))
                       + 0.5 * min(h_cap, len(row.get("hats") or [])))
    active = sorted(d for d in dens if d > 0)
    # A count-in or a fill or two is not a drum part to read sections from.
    if len(active) < max(4, bars // 4):
        return None
    # Only a read of the whole song sets its sections. The drum reader loads a few drum regions (and the pages send
    # the first clips of each track), so drums that stop well before the end usually mean the rest was never read:
    # keep the harmony's sections then.
    last_hit = max(i for i, d in enumerate(dens) if d > 0)
    if drum_groove.get("partial") or bars - 1 - last_hit > max(8, bars // 8):
        return None
    # Against the 95th percentile of the bars that have drums (not the single busiest bar), clamped to 1.
    pos = 0.95 * (len(active) - 1)
    lo_i = int(math.floor(pos))
    hi_i = min(len(active) - 1, lo_i + 1)
    d_ref = active[lo_i] + (active[hi_i] - active[lo_i]) * (pos - lo_i)
    if d_ref <= 0:
        return None
    # Squared, so only the song's busiest drumming reads as a drop: a steady groove at 60% of the drop's hits
    # lands at 0.36 (a verse), not at a drop's level.
    energy = [min(1.0, d / d_ref) ** 2 for d in dens]
    if bar_chords:
        harm = [0.0 if str(bc.get("quality") or "").lower() == "rest" else max(0.0, _soft_float(bc.get("energy"), 0.5))
                for bc in bar_chords[:bars]]
        harm += [0.0] * (bars - len(harm))
        h_max = max(harm)
        if h_max > 0:
            energy = [round(0.7 * e + 0.3 * (h / h_max), 4) for e, h in zip(energy, harm)]
    # Drums and harmony at one level all through: nothing to read (the energy reader would give its default layout,
    # not this song's).
    if max(energy) - min(energy) < 0.12:
        return None
    sections = _detect_sections_from_energy(energy, bars)
    # Bars before the drums first come in are the intro, however long (the energy reader only calls the first
    # block an intro): whole blocks only, and never past the first drop.
    block = 4 if bars >= 16 else 2
    lead = next((i for i, d in enumerate(dens) if d > 0), bars)
    lead -= lead % block
    first_drop = min((int(s["start_bar"]) for s in sections if s.get("role") == "drop"), default=bars)
    intro_end = int(sections[0]["end_bar"]) if sections and sections[0].get("role") == "intro" else 0
    if intro_end < lead <= first_drop and lead < bars:
        kept = []
        for sec in sections:
            if int(sec["end_bar"]) <= lead:
                continue
            sec = dict(sec)
            if int(sec["start_bar"]) < lead:
                sec["start_bar"] = lead
                sec["start_beat"] = float(lead * 4)
                sec["bars"] = int(sec["end_bar"]) - lead
            kept.append(sec)
        intro_e = round(sum(energy[:lead]) / max(1, lead), 4)
        sections = [{"role": "intro", "label": "Intro", "start_bar": 0, "end_bar": lead, "bars": lead,
                     "start_beat": 0.0, "end_beat": float(lead * 4), "energy": intro_e}] + kept
    return sections


def _empty_drum_groove() -> dict[str, Any]:
    return {
        "has_user_drums": False,
        "source": "none",
        "total_kicks": 0,
        "total_snares": 0,
        "total_hats": 0,
        "avg_offbeat_shift": 0.0,
        "bars": [],
    }


def _extract_drum_groove(
    drum_sources: list[dict[str, Any]],
    fallback_sources: list[dict[str, Any]],
    bpm: float,
    bars: int,
    sr: int = 22050,
) -> dict[str, Any]:
    """Extract per-bar kick/snare/hat transients and swing feel from drum (or full-mix) audio."""
    sources = drum_sources if drum_sources else fallback_sources
    source_kind = "drum_tracks" if drum_sources else ("full_mix" if fallback_sources else "none")
    if not sources:
        return _empty_drum_groove()

    try:
        import librosa
        import numpy as np
        from scipy.signal import butter, sosfiltfilt
    except Exception:
        return _empty_drum_groove()

    mix, dur_sec = _load_and_sum_audio(sources, sr=sr, max_tracks=6)
    if mix is None or mix.size < 256:
        return _empty_drum_groove()

    total_peak = float(np.max(np.abs(mix)))
    if total_peak < 1e-4:
        return _empty_drum_groove()

    # Pad short clips slightly for stable filtering
    y = mix.astype(np.float64, copy=False)
    if y.size < 2048:
        y = np.pad(y, (0, 2048 - y.size), mode="constant")

    nyq = 0.5 * sr
    sos_low = butter(4, min(150.0 / nyq, 0.99), btype="lowpass", output="sos")
    sos_mid = butter(4, [min(150.0 / nyq, 0.95), min(4000.0 / nyq, 0.99)], btype="bandpass", output="sos")
    sos_high = butter(4, min(5000.0 / nyq, 0.99), btype="highpass", output="sos")

    band_low = sosfiltfilt(sos_low, y).astype(np.float32)
    band_mid = sosfiltfilt(sos_mid, y).astype(np.float32)
    band_high = sosfiltfilt(sos_high, y).astype(np.float32)

    hop = 256
    pad_sec = 0.10
    pad_n = int(round(pad_sec * sr))
    band_hits: dict[str, list[float]] = {"kicks": [], "snares": [], "hats": []}

    for key, band, delta, min_ratio in (
        ("kicks", band_low, 0.14, 0.03),
        ("snares", band_mid, 0.14, 0.03),
        ("hats", band_high, 0.12, 0.025),
    ):
        b_peak = float(np.max(np.abs(band)))
        if b_peak < max(1e-4, min_ratio * total_peak):
            continue
        # Prepend 100 ms silence so transients right at t=0.0 (Bar 1 Beat 1) trigger clean spectral flux
        band_padded = np.pad(band, (pad_n, 0), mode="constant")
        oenv = librosa.onset.onset_strength(y=band_padded, sr=sr, hop_length=hop)
        if oenv.size == 0 or float(np.max(oenv)) < 1e-5:
            continue
        oenv_norm = oenv / (float(np.max(oenv)) + 1e-9)
        frames = librosa.onset.onset_detect(
            onset_envelope=oenv_norm,
            sr=sr,
            hop_length=hop,
            backtrack=False,
            delta=delta,
            wait=max(1, int(round(0.06 * sr / hop))),
            units="frames",
        )
        # Keep only onsets with meaningful relative strength (>= 0.18 of band peak)
        times: list[float] = []
        for fr in frames:
            idx = int(fr)
            if 0 <= idx < oenv_norm.size and float(oenv_norm[idx]) >= 0.18:
                t_raw = float(librosa.frames_to_time(idx, sr=sr, hop_length=hop))
                t_sec = t_raw - pad_sec - hop / sr          # the flux peaks one frame after the hit began
                if -0.05 <= t_sec <= dur_sec + 0.05:
                    times.append(max(0.0, t_sec))
        band_hits[key] = [t * bpm / 60.0 for t in times]

    per_bar: list[dict[str, Any]] = [
        {"bar": b, "kicks": [], "snares": [], "hats": []} for b in range(bars)
    ]
    for key in ("kicks", "snares", "hats"):
        for beat in band_hits[key]:
            if beat < -0.05:
                continue
            b_idx = int(math.floor(max(0.0, beat) / 4.0))
            if 0 <= b_idx < bars:
                off = max(0.0, beat - b_idx * 4.0)
                if off >= 3.96 and b_idx + 1 < bars:
                    # Snap beat that landed 40 ms early for next downbeat
                    per_bar[b_idx + 1][key].append(0.0)
                else:
                    per_bar[b_idx][key].append(min(3.999, off))

    total_kicks = 0
    total_snares = 0
    total_hats = 0
    offbeat_shifts: list[float] = []

    for row in per_bar:
        row["kicks"] = _dedup_beat_hits(row["kicks"], min_gap=0.08)
        row["snares"] = _dedup_beat_hits(row["snares"], min_gap=0.08)
        row["hats"] = _dedup_beat_hits(row["hats"], min_gap=0.06)
        total_kicks += len(row["kicks"])
        total_snares += len(row["snares"])
        total_hats += len(row["hats"])
        # Measure offbeat swing shift (16th offbeats at x.25 / x.75 or 8th offbeats at x.5)
        sample_hits = row["hats"] if row["hats"] else (row["kicks"] + row["snares"])
        for h in sample_hits:
            # Check proximity to 16th offbeats (0.25, 0.75, 1.25, ...)
            frac_half = h % 0.5
            if 0.13 <= frac_half <= 0.37:
                offbeat_shifts.append(frac_half - 0.25)

    avg_shift = (
        float(_clamp(sum(offbeat_shifts) / len(offbeat_shifts), -0.12, 0.12))
        if offbeat_shifts
        else 0.0
    )

    return {
        "has_user_drums": bool(total_kicks > 0 or total_snares > 0),
        "source": source_kind,
        # More regions than the reader loads: the read covers only part of the song.
        "partial": len(sources) > 6,
        "total_kicks": total_kicks,
        "total_snares": total_snares,
        "total_hats": total_hats,
        "avg_offbeat_shift": round(avg_shift, 4),
        "bars": per_bar,
    }


_MIDI_CHORD_SHAPES: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("maj", (0, 4, 7)), ("min", (0, 3, 7)), ("sus2", (0, 2, 7)), ("sus4", (0, 5, 7)),
)
_MIDI_CHORD_SHAPE_MAP: dict[str, tuple[int, ...]] = dict(_MIDI_CHORD_SHAPES)


def analyze_song(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Analyze real audio stems/mix or open-session metadata and return a remix blueprint."""
    body = body if isinstance(body, dict) else {}
    _, _, _, sub = _resolve_genre_substyle(body.get("genre"), body.get("substyle"))

    audio_raw = body.get("audio_path") or body.get("path")
    audio_path = _expand_path(audio_raw) if audio_raw else None
    harmonic_sources = _normalize_audio_sources(body.get("harmonic_paths"))
    drum_sources = _normalize_audio_sources(body.get("drum_paths"))

    # Prefer real `.ardour` playlist region tiling whenever `session_dir` is provided so looped
    # 8-bar guitar/piano/bass regions stay active across the entire song instead of stopping at bar 8.
    session_dir_raw = str(body.get("session_dir") or "").strip()
    if session_dir_raw:
        tiled_harm, tiled_drums = _extract_ardour_tiled_sources(session_dir_raw)
        if tiled_harm:
            harmonic_sources = tiled_harm
        if tiled_drums and not drum_sources:
            drum_sources = tiled_drums

    # Automatic session-directory fallback: prefer Bass, Piano/Keys, and Guitar WAVs first;
    # if none are labelled as such, fall back to any non-vocal, non-drum WAVs.
    if not harmonic_sources and not audio_path and session_dir_raw:
        sdir = _expand_path(session_dir_raw)
        if sdir is not None and sdir.is_dir():
            wavs = sorted(sdir.glob("interchange/*/audiofiles/*.wav")) + sorted(sdir.glob("audiofiles/*.wav"))
            harm_primary: list[dict[str, Any]] = []
            harm_fallback: list[dict[str, Any]] = []
            drum_pick: list[dict[str, Any]] = []
            for wf in wavs:
                wl = wf.name.lower()
                if any(v in wl for v in ("vocal", "vox", "harm", "lead", "choir", "sing", "breath", "click")):
                    continue
                if any(d in wl for d in ("drum", "kick", "snare", "hat", "perc", "kit", "beat", "tom")):
                    if len(drum_pick) < 4:
                        drum_pick.append({"path": str(wf), "start_sec": 0.0, "name": wf.stem})
                elif any(h in wl for h in ("bass", "piano", "key", "rhodes", "wurli", "organ", "guitar", "gtr", "acoustic")):
                    if len(harm_primary) < 6:
                        harm_primary.append({"path": str(wf), "start_sec": 0.0, "name": wf.stem})
                elif len(harm_fallback) < 6:
                    harm_fallback.append({"path": str(wf), "start_sec": 0.0, "name": wf.stem})
            if harm_primary:
                harmonic_sources = harm_primary
            elif harm_fallback:
                harmonic_sources = harm_fallback
            if not drum_sources and drum_pick:
                drum_sources = drum_pick
    fallback_audio_sources = _normalize_audio_sources(audio_raw)

    bpm_present = "bpm" in body
    bpm_in = body.get("bpm")
    bpm: float | None = None
    if bpm_present:
        bpm = _clamp(_parse_finite_float(bpm_in, "bpm"), 40.0, 240.0)

    if "conform_tempo" in body and body["conform_tempo"] is not None:
        conform_tempo = bool(body["conform_tempo"])
    else:
        # Default False when real session BPM or audio files are provided; True otherwise
        conform_tempo = not bool(
            bpm is not None or harmonic_sources or drum_sources or fallback_audio_sources
        )

    root_name, root_pc = DG._parse_root(body.get("root") or "A")
    scale_name, ivs = DG._parse_scale(body.get("scale") or "Minor")

    explicit_bars: int | None = None
    if "bars" in body:
        explicit_bars = max(4, min(256, _parse_finite_int(body["bars"], "bars")))
    bars = explicit_bars if explicit_bars is not None else 32
    cap_bars = bool(body.get("cap_bars", False))

    source = "metadata"
    detected_from_audio = False
    sections: list[dict[str, Any]] | None = None
    bar_chords: list[dict[str, Any]] | None = None
    half_bar_chords: list[dict[str, Any]] | None = None
    downbeat_offset_sec: float = 0.0
    bass_midi_notes: list[dict[str, Any]] = []
    chords: list[str] | None = None

    # 1. Scan real harmonic audio (`harmonic_paths` preferred, else `audio_path`)
    scan_sources = harmonic_sources if harmonic_sources else fallback_audio_sources
    if scan_sources:
        try:
            mix, _dur = _load_and_sum_audio(scan_sources, sr=22050, max_tracks=96)
            if mix is not None and mix.size > 0:
                used_subbar = False
                if DH is not None and hasattr(DH, "analyze_harmony_subbar"):
                    try:
                        # Prefer dedicated bass track if present among harmonic_sources
                        bass_only = [
                            s for s in scan_sources
                            if "bass" in str(s.get("name") or s.get("path") or "").lower()
                        ]
                        y_bass = None
                        if bass_only:
                            y_bass, _ = _load_and_sum_audio(bass_only, sr=22050, max_tracks=2)
                        sub_res = DH.analyze_harmony_subbar(
                            y_harm=mix,
                            y_bass=y_bass,
                            sr=22050,
                            bpm=bpm,
                            bars=explicit_bars,
                            cap_bars=cap_bars,
                        )
                        bpm = float(sub_res["bpm"])
                        bars = int(sub_res["bars"])
                        root_name = str(sub_res["root"])
                        root_pc = int(sub_res["root_pc"])
                        scale_name = str(sub_res["scale"])
                        ivs = list(sub_res["ivs"])
                        bar_chords = list(sub_res["bar_chords"])
                        half_bar_chords = list(sub_res.get("half_bar_chords") or [])
                        downbeat_offset_sec = float(sub_res.get("downbeat_offset_sec") or 0.0)
                        bass_midi_notes = list(sub_res.get("bass_midi_notes") or [])
                        chords = list(sub_res.get("chords") or [c["label"] for c in bar_chords])
                        bar_energies = [float(c.get("energy", 0.5)) for c in bar_chords]
                        sections = _detect_sections_from_energy(bar_energies, bars)
                        source = "audio"
                        detected_from_audio = True
                        used_subbar = True
                    except Exception:
                        used_subbar = False

                if not used_subbar:
                    scanned = _scan_harmonic_audio(
                        mix=mix,
                        sr=22050,
                        bpm=bpm,
                        explicit_bars=explicit_bars,
                        cap_bars=cap_bars,
                    )
                    bpm = float(scanned["bpm"])
                    bars = int(scanned["bars"])
                    root_name = str(scanned["root"])
                    root_pc = int(scanned["root_pc"])
                    scale_name = str(scanned["scale"])
                    ivs = list(scanned["ivs"])
                    bar_chords = scanned["bar_chords"]
                    chords = scanned["chords"]
                    sections = scanned["sections"]
                    source = "audio"
                    detected_from_audio = True
        except Exception:
            source = "metadata"
            detected_from_audio = False

    # 1b. Scan MIDI harmonic tracks (Bass/Piano/Guitar MIDI) if no audio harmonic stems were found
    harm_midi = body.get("harmonic_midi_notes")
    if bar_chords is None and isinstance(harm_midi, list) and harm_midi:
        try:
            max_beat = max(_soft_float(n.get("start"), 0.0) + _soft_float(n.get("dur"), 0.5) for n in harm_midi if isinstance(n, dict))
            midi_bars = max(bars, min(256, int(math.ceil(max_beat / 4.0)))) if not cap_bars else bars
            pc_totals = [0.0] * 12
            # Each note counts in every half bar it sounds in (a chord held over two bars is read in both, not as a
            # rest in the second), weighted by how long it sounds there.
            per_half_chroma: list[list[float]] = [[0.0] * 12 for _ in range(midi_bars * 2)]
            # Per half bar, how long each pitch class is the lowest note sounding (any octave): that note is the
            # chord's root far more often than not, so it breaks the ties a plain note count leaves (E+G sit in
            # both C and Em; Am7 holds all of C).
            per_half_low: list[list[float]] = [[0.0] * 12 for _ in range(midi_bars * 2)]
            half_notes: list[list[tuple[float, float, int]]] = [[] for _ in range(midi_bars * 2)]
            for n in harm_midi:
                if not isinstance(n, dict):
                    continue
                st = max(0.0, _soft_float(n.get("start"), 0.0))
                dur = max(0.0625, _soft_float(n.get("dur"), 0.5))
                vel = max(1.0, _soft_float(n.get("vel"), 96.0)) / 127.0
                pitch = _soft_int(n.get("pitch"), 60)
                pc = pitch % 12
                rate = vel * (1.4 if pitch < 52 else 1.0)  # bass notes anchor root
                b_idx = int(st // 4.0)
                if 0 <= b_idx < midi_bars:
                    pc_totals[pc] += dur * rate
                h_first = int(st // 2.0)
                h_last = min(midi_bars * 2, int(math.ceil((st + dur) / 2.0)))
                for h in range(max(0, h_first), h_last):
                    overlap = min(st + dur, (h + 1) * 2.0) - max(st, h * 2.0)
                    if overlap > 1e-6:
                        per_half_chroma[h][pc] += overlap * rate
                        half_notes[h].append((max(st, h * 2.0), min(st + dur, (h + 1) * 2.0), pitch))
            for h, hn in enumerate(half_notes):
                if not hn:
                    continue
                cuts = sorted({t for a, b, _ in hn for t in (a, b)})
                for a, b in zip(cuts, cuts[1:]):
                    sounding = [p for s0, e0, p in hn if s0 <= a + 1e-9 and e0 >= b - 1e-9]
                    if sounding and b - a > 1e-9:
                        per_half_low[h][min(sounding) % 12] += b - a
            if sum(pc_totals) > 0:
                # Pick global key via best major/minor correlation
                best_k = (0, "Minor", -1e9)
                for r in range(12):
                    for sname, prof in (("Major", _KS_MAJOR), ("Minor", _KS_MINOR)):
                        sc = sum(pc_totals[(r + i) % 12] * prof[i] for i in range(12))
                        if sc > best_k[2]:
                            best_k = (r, sname, sc)
                root_pc = best_k[0]
                root_name = DG.ROOT_NAMES[root_pc]
                scale_name = best_k[1]
                ivs = list(DG.SCALES[scale_name])

                key_pcs_midi = {(root_pc + i) % 12 for i in ivs}

                def _midi_chord_score(vec: list[float], low: list[float], cr: int, q: str) -> float:
                    # Notes inside the chord, less a little for notes outside; plus a root bonus by the share of
                    # time the chord's root is the lowest note, a small sus penalty (a sus4 holds the same notes
                    # as the sus2 a 4th up) and a small tie-break toward chords built from the key.
                    iv_t = _MIDI_CHORD_SHAPE_MAP[q]
                    tot = sum(vec)
                    inside = sum(vec[(cr + t) % 12] for t in iv_t)
                    s_val = inside - 0.15 * (tot - inside)
                    low_tot = sum(low)
                    if low_tot > 1e-9:
                        s_val += 0.15 * tot * (low[cr] / low_tot)
                    if q in ("sus2", "sus4"):
                        s_val -= 0.03 * tot
                    if all((cr + t) % 12 in key_pcs_midi for t in iv_t):
                        s_val += 0.015 * tot
                    return s_val

                def _best_midi_chord(vec: list[float], low: list[float]) -> tuple[int, str]:
                    tot = sum(vec)
                    active = [i for i in range(12) if vec[i] > 0.05 * tot]
                    if len(active) == 1:
                        # One note only (a bass line): that note is the root; the key says major or minor.
                        cr = active[0]
                        in_key = {q: sum((cr + t) % 12 in key_pcs_midi for t in _MIDI_CHORD_SHAPE_MAP[q])
                                  for q in ("maj", "min")}
                        return cr, ("min" if in_key["min"] > in_key["maj"] else "maj")
                    best_c = (root_pc, "min", -1e9)
                    for cr in range(12):
                        for q, _iv in _MIDI_CHORD_SHAPES:
                            s_val = _midi_chord_score(vec, low, cr, q)
                            if s_val > best_c[2]:
                                best_c = (cr, q, s_val)
                    return best_c[0], best_c[1]

                def _midi_chord_entry(b_idx: int, cr: int, q: str, tot: float) -> dict[str, Any]:
                    return {
                        "bar": b_idx, "root_pc": cr, "quality": q,
                        "label": _chord_label_from_quality(cr, q), "tones": _tones_from_quality(cr, q),
                        "energy": round(min(1.0, tot / 6.0), 3), "confidence": 0.9,
                    }

                midi_bar_chords: list[dict[str, Any]] = []
                midi_half_chords: list[dict[str, Any]] = []
                def _half_fields(b_idx: int, half_i: int) -> dict[str, Any]:
                    return {"half_bar": b_idx * 2 + half_i, "half": half_i,
                            "start_beat": float(b_idx * 4 + half_i * 2), "dur_beats": 2.0}

                for b_idx in range(midi_bars):
                    h_vecs = (per_half_chroma[b_idx * 2], per_half_chroma[b_idx * 2 + 1])
                    h_lows = (per_half_low[b_idx * 2], per_half_low[b_idx * 2 + 1])
                    vec = [h_vecs[0][i] + h_vecs[1][i] for i in range(12)]
                    low_vec = [h_lows[0][i] + h_lows[1][i] for i in range(12)]
                    tot = sum(vec)
                    if tot <= 1e-6:
                        rest = {
                            "bar": b_idx, "root_pc": root_pc, "quality": "rest",
                            "label": "Rest", "tones": [], "energy": 0.0, "confidence": 1.0,
                        }
                        midi_bar_chords.append(rest)
                        midi_half_chords.extend([dict(rest, **_half_fields(b_idx, 0)),
                                                 dict(rest, **_half_fields(b_idx, 1))])
                        continue
                    cr, q = _best_midi_chord(vec, low_vec)
                    bar_entry = _midi_chord_entry(b_idx, cr, q, tot)
                    midi_bar_chords.append(bar_entry)
                    # A chord change inside the bar: both halves sound, read differently, and in one of them its own
                    # chord fits clearly better (by a fifth of that half's notes) than the bar's chord. Otherwise both
                    # halves keep the bar's chord, so a passing note or a short stab never splits a bar.
                    halves = [bar_entry, bar_entry]
                    h_tots = (sum(h_vecs[0]), sum(h_vecs[1]))
                    if min(h_tots) > 1e-6:
                        h_reads = [_best_midi_chord(hv, hl) for hv, hl in zip(h_vecs, h_lows)]
                        margins = [
                            (_midi_chord_score(hv, hl, hr[0], hr[1]) - _midi_chord_score(hv, hl, cr, q)) / ht
                            for hv, hl, hr, ht in zip(h_vecs, h_lows, h_reads, h_tots)
                        ]
                        if h_reads[0] != h_reads[1] and max(margins) >= 0.2:
                            halves = [
                                _midi_chord_entry(b_idx, hr[0], hr[1], ht * 2.0) for hr, ht in zip(h_reads, h_tots)
                            ]
                    for half_i, entry in enumerate(halves):
                        h_entry = dict(entry)
                        h_entry["tones"] = list(entry["tones"])
                        h_entry.update(_half_fields(b_idx, half_i))
                        midi_half_chords.append(h_entry)
                # The page sends only the first clips of each MIDI track, so a chord clip that repeats through the
                # song arrives once. When the chords stop well before the song ends, the bars that were read repeat
                # over the rest, instead of leaving the remix silent there. A real ending's few silent bars stay
                # silent.
                sounding = [i for i, bc in enumerate(midi_bar_chords) if bc["quality"] != "rest"]
                if sounding and midi_bars - 1 - sounding[-1] >= max(4, midi_bars // 4):
                    last = sounding[-1]
                    period = int(math.ceil((last + 1) / 4.0)) * 4
                    for b_idx in range(last + 1, midi_bars):
                        src = b_idx % period
                        if src > last:
                            continue
                        bc = dict(midi_bar_chords[src], bar=b_idx, tones=list(midi_bar_chords[src]["tones"]))
                        midi_bar_chords[b_idx] = bc
                        for half_i in (0, 1):
                            h_src = midi_half_chords[src * 2 + half_i]
                            h_entry = dict(h_src, bar=b_idx, tones=list(h_src.get("tones") or []))
                            h_entry.update(_half_fields(b_idx, half_i))
                            midi_half_chords[b_idx * 2 + half_i] = h_entry
                if any(
                    (h0["root_pc"], h0["quality"]) != (h1["root_pc"], h1["quality"])
                    for h0, h1 in zip(midi_half_chords[0::2], midi_half_chords[1::2])
                ):
                    half_bar_chords = midi_half_chords
                bars = midi_bars
                bar_chords = midi_bar_chords
                chords = [bc["label"] for bc in midi_bar_chords]
                source = "midi"
                detected_from_audio = True
        except Exception:
            pass

    if bpm is None:
        bpm = 120.0

    # 2. Extract user drum transients & groove feel (`drum_paths` preferred, else MIDI drums, else `audio_path`)
    drum_groove = _extract_drum_groove(
        drum_sources=drum_sources,
        fallback_sources=fallback_audio_sources,
        bpm=bpm,
        bars=bars,
        sr=22050,
    )
    drum_midi = body.get("drum_midi_notes")
    if not drum_groove.get("has_user_drums") and isinstance(drum_midi, list) and drum_midi:
        per_bar: list[dict[str, Any]] = [{"bar": i, "kicks": [], "snares": [], "hats": []} for i in range(bars)]
        k_cnt = s_cnt = 0
        for n in drum_midi:
            if not isinstance(n, dict):
                continue
            st = max(0.0, _soft_float(n.get("start"), 0.0))
            b_idx = int(st // 4.0) if st < 4.0e6 else -1
            if not (0 <= b_idx < bars):
                continue
            off = round(st % 4.0, 4)
            p = _soft_int(n.get("pitch"), 0)
            if p in (35, 36):
                per_bar[b_idx]["kicks"].append(off)
                k_cnt += 1
            elif p in (37, 38, 39, 40):
                per_bar[b_idx]["snares"].append(off)
                s_cnt += 1
            elif p in (42, 44, 46, 49, 51):
                per_bar[b_idx]["hats"].append(off)
        if k_cnt > 0 or s_cnt > 0:
            drum_groove = {
                "has_user_drums": True,
                "source": "midi",
                "total_kicks": k_cnt,
                "total_snares": s_cnt,
                "avg_offbeat_shift": 0.0,
                "bars": per_bar,
            }

    if not body.get("sections"):
        drum_sections = _sections_from_drum_groove(drum_groove, bar_chords, bars)
        if drum_sections:
            sections = drum_sections

    target_bpm_present = "target_bpm" in body
    target_bpm_in = body.get("target_bpm")
    if target_bpm_present:
        parsed_target_bpm = _clamp(_parse_finite_float(target_bpm_in, "target_bpm"), 60.0, 200.0)
    else:
        parsed_target_bpm = None
    if not conform_tempo:
        target_bpm = float(bpm)
    elif parsed_target_bpm is not None:
        target_bpm = parsed_target_bpm
    else:
        target_bpm = float(sub["bpm"])

    if body.get("sections"):
        sections = _normalize_sections(body["sections"], bars)
        bars = max(bars, sections[-1]["end_bar"])
    elif sections is None:
        sections = _build_default_sections(bars)

    # Caller-provided bar_chords / half_bar_chords / bass_midi_notes override metadata fallback
    if bar_chords is None and body.get("bar_chords"):
        bar_chords = _normalize_bar_chords(body["bar_chords"], bars)
    if bar_chords is None:
        bar_chords = _bar_chords_from_metadata(bars, root_pc, ivs, scale_name, sub)

    if half_bar_chords is None and isinstance(body.get("half_bar_chords"), list) and body["half_bar_chords"]:
        half_bar_chords = _normalize_half_bar_chords(body["half_bar_chords"], bars)
    if not half_bar_chords:
        half_bar_chords = _half_bar_chords_from_bar_chords(bar_chords, bars)

    if not bass_midi_notes and isinstance(body.get("bass_midi_notes"), list):
        bass_midi_notes = [dict(n) for n in body["bass_midi_notes"] if isinstance(n, dict) and "pitch" in n]
    if "downbeat_offset_sec" in body:
        parsed_db = _parse_finite_float(body["downbeat_offset_sec"], "downbeat_offset_sec")
        if downbeat_offset_sec == 0.0:
            downbeat_offset_sec = parsed_db

    if chords is None:
        raw_chords = body.get("chords")
        if isinstance(raw_chords, list) and len(raw_chords) >= bars:
            chords = [str(c) for c in raw_chords[:bars]]
        else:
            chords = [c["label"] for c in bar_chords[:bars]]

    bp = {
        "bpm": round(bpm, 2),
        "target_bpm": round(target_bpm, 2),
        "conform_tempo": conform_tempo,
        "root": root_name,
        "scale": scale_name,
        "bars": bars,
        "sections": sections,
        "chords": chords[:bars],
        "bar_chords": bar_chords[:bars],
        "half_bar_chords": half_bar_chords[: bars * 2],
        "downbeat_offset_sec": round(float(downbeat_offset_sec), 4),
        "bass_midi_notes": bass_midi_notes,
        "detected_from_audio": detected_from_audio,
        "drum_groove": drum_groove,
    }
    return {
        "ok": True,
        "source": source,
        "detected_from_audio": detected_from_audio,
        "audio_path": str(audio_path) if audio_path else None,
        "bar_chords": bp["bar_chords"],
        "half_bar_chords": bp["half_bar_chords"],
        "downbeat_offset_sec": bp["downbeat_offset_sec"],
        "bass_midi_notes": bp["bass_midi_notes"],
        "chords": bp["chords"],
        "drum_groove": drum_groove,
        "bpm": bp["bpm"],
        "target_bpm": bp["target_bpm"],
        "blueprint": bp,
    }


# ---------------------------------------------------------------------------
# 6. Remix Builder (MIDI tracks, automation curves, DAW chains, Hybrid hooks)
# ---------------------------------------------------------------------------

def _section_at_bar(sections: list[dict[str, Any]], bar_idx: int) -> dict[str, Any]:
    for s in sections:
        if s["start_bar"] <= bar_idx < s["end_bar"]:
            return s
    return sections[-1]


def _wobble_steps_per_bar(wobble_rate: str, bar_in_section: int) -> int:
    rate = str(wobble_rate or "1/4").strip().lower()
    if rate == "1/4":
        return 4
    if rate == "1/8":
        return 8
    if rate in ("1/8t", "1/8_triplet", "triplet"):
        return 12
    if rate == "dynamic":
        cycle = [4, 8, 12, 16]
        return cycle[bar_in_section % len(cycle)]
    return 4


def _wobble_lfo_hz(wobble_rate: str, bpm: float, bar_in_section: int) -> float:
    bps = bpm / 60.0
    rate = str(wobble_rate or "1/4").strip().lower()
    if rate == "1/4":
        mult = 1.0
    elif rate == "1/8":
        mult = 2.0
    elif rate in ("1/8t", "1/8_triplet", "triplet"):
        mult = 3.0
    elif rate == "dynamic":
        mult = [1.0, 2.0, 3.0, 4.0][bar_in_section % 4]
    else:
        mult = 1.0
    return round(bps * mult, 3)


def _finalize_notes(notes: list[dict[str, Any]], bars: int) -> list[dict[str, Any]]:
    """Clamp all note starts strictly within [0, bars*4 - 0.125] and sort by (start, pitch)."""
    max_beat = float(max(1, bars) * 4)
    max_start = max(0.0, max_beat - 0.125)
    cleaned: list[dict[str, Any]] = []
    for n in notes:
        start = round(_clamp(float(n["start"]), 0.0, max_start), 4)
        dur = round(max(0.05, min(float(n["dur"]), max_beat - start)), 4)
        pitch = max(0, min(127, int(n["pitch"])))
        vel = max(1, min(127, int(n["vel"])))
        cleaned.append({
            "pitch": pitch,
            "start": start,
            "dur": dur,
            "vel": vel,
        })
    cleaned.sort(key=lambda x: (x["start"], x["pitch"]))
    return cleaned


def _gen_dubstep_drums(
    bars: int,
    sections: list[dict[str, Any]],
    sub: dict[str, Any],
    risers_impacts: bool,
    rng: random.Random,
    drum_groove: dict[str, Any] | None = None,
    drum_groove_mode: str = "match_user_drums",
    breakdown_style: str = "warm_pad_bridge",
) -> list[dict[str, Any]]:
    """Pro half-time & chillstep drums with 4-bar buildup acceleration, 1-beat vacuum,
    and optional `match_user_drums` transient-locked layering."""
    notes: list[dict[str, Any]] = []
    feel = sub["drum_feel"]
    energy = float(sub["energy"])
    swing_pct = float(sub.get("swing_pct", 8.0))
    swing_16 = round((swing_pct / 100.0) * 0.25, 4)  # subtle 16th-note pocket

    use_user_drums = (
        drum_groove_mode == "match_user_drums"
        and isinstance(drum_groove, dict)
        and bool(drum_groove.get("has_user_drums"))
        and isinstance(drum_groove.get("bars"), list)
        and len(drum_groove["bars"]) > 0
    )
    user_bar_map: dict[int, dict[str, Any]] = {}
    if use_user_drums:
        user_shift = float(_clamp(float(drum_groove.get("avg_offbeat_shift") or 0.0), -0.12, 0.12))
        swing_16 = round(user_shift, 4)
        for row in drum_groove["bars"]:
            if isinstance(row, dict) and "bar" in row:
                user_bar_map[int(row["bar"])] = row

    def add(pitch: int, start: float, dur: float, vel: int, jitter: int = 3) -> None:
        v = max(20, min(127, int(vel + (rng.randint(-jitter, jitter) if jitter > 0 else 0))))
        if 0.0 <= start < bars * 4.0:
            notes.append({
                "pitch": pitch,
                "start": round(start, 4),
                "dur": round(max(0.05, dur), 4),
                "vel": v,
            })

    for b in range(bars):
        sec = _section_at_bar(sections, b)
        role = sec["role"]
        o = b * 4.0
        rel_bar = b - sec["start_bar"]
        sec_len = max(1, sec["bars"])

        if role == "drop":
            if rel_bar == 0 and risers_impacts:
                add(49, o, 0.75, 118)  # Drop crash impact

            if use_user_drums:
                urow = user_bar_map.get(b) or {}
                u_kicks = [float(x) for x in (urow.get("kicks") or []) if 0.0 <= float(x) < 4.0]
                u_snares = [float(x) for x in (urow.get("snares") or []) if 0.0 <= float(x) < 4.0]
                # Reinforce user's actual kick beats with sub-punch (no unaligned flams)
                for idx_k, kb in enumerate(u_kicks):
                    add(36, o + kb, 0.32, 122 if idx_k == 0 else 112, jitter=2)
                # Layer big dubstep snare + clap on user's actual snare beats (avoid double-flam)
                for sb in u_snares:
                    add(38, o + sb, 0.30, 118 if feel == "heavy_brostep" else 114, jitter=2)
                    if feel in ("melodic_halftime", "future_bass", "heavy_brostep"):
                        add(39, o + sb, 0.24, 96, jitter=2)
                # Place swung hi-hats & ghost fills in open pockets away from user kicks/snares
                occupied = u_kicks + u_snares
                for i in range(16):
                    pos = i * 0.25 + (swing_16 if i % 2 == 1 else 0.0)
                    if not (0.0 <= pos < 4.0):
                        continue
                    if any(abs(pos - occ) < 0.08 for occ in occupied):
                        continue
                    if feel == "minimal_deep" and i % 4 in (1, 3):
                        continue
                    is_open = (i in (6, 14) and feel != "minimal_deep")
                    hat_vel = 80 if (i % 4 == 0) else (68 if i % 2 == 0 else 54)
                    add(46 if is_open else 42, o + pos, 0.20 if is_open else 0.12, hat_vel)
                # Subtle ghost fills in open 16th pockets matching user swing
                for g_base, g_pitch, g_vel in ((0.75, 37, 40), (1.75, 44, 46), (2.75, 37, 38), (3.75, 54, 48)):
                    g_pos = g_base + swing_16
                    if 0.0 <= g_pos < 4.0 and not any(abs(g_pos - occ) < 0.10 for occ in occupied):
                        clamped_gvel = max(30, min(55, g_vel + rng.randint(-4, 4)))
                        add(g_pitch, o + g_pos, 0.12, clamped_gvel, jitter=0)
                continue

            # Genre-authentic drop grooves for all 7 genres
            if feel == "four_on_the_floor":
                # Deep / Melodic House: 4-on-the-floor kick, clap on 2 & 4, signature offbeat open hats
                for kb in (0.0, 1.0, 2.0, 3.0):
                    add(36, o + kb, 0.30, 118 if kb == 0.0 else 112, jitter=2)
                for cb in (1.0, 3.0):
                    add(39, o + cb, 0.22, 108, jitter=2)
                    add(38, o + cb, 0.20, 84, jitter=2)
                for i in range(16):
                    pos = i * 0.25 + (swing_16 if i % 2 == 1 else 0.0)
                    if i in (2, 6, 10, 14):
                        add(46, o + pos, 0.24, 92)
                    elif i % 2 == 1:
                        add(42, o + pos, 0.10, 56)
                for g_pos, g_vel in ((0.75 + swing_16, 42), (2.75 + swing_16, 46)):
                    add(54, o + g_pos, 0.12, g_vel, jitter=0)
            elif feel == "two_step_breakbeat":
                # Liquid Drum & Bass: classic 2-step kick (0, 2.5), crisp snare (1, 3), ghost snares, 16th hats
                add(36, o + 0.0, 0.26, 120, jitter=2)
                add(36, o + 2.5, 0.24, 112, jitter=2)
                add(38, o + 1.0, 0.24, 118, jitter=2)
                add(38, o + 3.0, 0.24, 118, jitter=2)
                for gs in (1.75, 2.25, 3.75):
                    add(38, o + gs, 0.12, 52, jitter=2)
                for i in range(16):
                    pos = i * 0.25
                    add(46 if i in (2, 10) else 42, o + pos, 0.16 if i in (2, 10) else 0.10, 82 if i % 2 == 0 else 58)
            elif feel == "swung_boom_bap":
                # Lo-Fi Chill: lazy swung boom-bap kick (0, 1.75, 2.5), warm snare/rim (1, 3), dusty swung 8th hats
                add(36, o + 0.0, 0.34, 104, jitter=3)
                add(36, o + 1.75 + swing_16, 0.28, 86, jitter=3)
                add(36, o + 2.5, 0.30, 96, jitter=3)
                add(38, o + 1.0, 0.24, 92, jitter=3)
                add(37, o + 1.0, 0.18, 72, jitter=2)
                add(38, o + 3.0, 0.24, 94, jitter=3)
                for i in range(8):
                    pos = i * 0.5 + (swing_16 * 1.4 if i % 2 == 1 else 0.0)
                    if 0.0 <= pos < 4.0:
                        add(42, o + pos, 0.14, 68 if i % 2 == 0 else 48, jitter=3)
            elif feel == "gated_80s_drive":
                # Synthwave / Retrowave: driving 4-on-the-floor kick, big gated 80s snare (1, 3), tom fills on bar 4
                for kb in (0.0, 1.0, 2.0, 3.0):
                    add(36, o + kb, 0.30, 118, jitter=1)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.30, 116, jitter=1)
                    add(39, o + sb, 0.22, 92, jitter=1)
                for i in range(16):
                    add(46 if i in (2, 10) else 42, o + i * 0.25, 0.14, 78 if i % 4 == 0 else 58)
                if rel_bar % 4 == 3:
                    add(45, o + 3.25, 0.22, 104, jitter=1)
                    add(43, o + 3.50, 0.22, 108, jitter=1)
                    add(41, o + 3.75, 0.24, 114, jitter=1)
            elif feel == "half_time_808":
                # Trap / 808: syncopated 808 kick, half-time snare on beat 3, 16th hats + 32nd-note trap rolls
                add(36, o + 0.0, 0.36, 122, jitter=2)
                add(36, o + 0.75, 0.28, 108, jitter=2)
                add(36, o + 2.5, 0.32, 114, jitter=2)
                add(38, o + 2.0, 0.26, 116, jitter=2)
                add(39, o + 2.0, 0.22, 104, jitter=2)
                for i in range(16):
                    pos = i * 0.25
                    if rel_bar % 2 == 1 and i in (12, 13, 14):
                        # Signature 32nd-note trap hi-hat roll!
                        add(42, o + pos, 0.08, 72)
                        add(42, o + pos + 0.125, 0.08, 64)
                    else:
                        add(46 if i == 6 else 42, o + pos, 0.12, 78 if i % 4 == 0 else 58)
            elif feel == "sparse_cinematic":
                # Ambient / Cinematic: minimal deep cinematic pulse + soft atmospheric shaker/rim
                if rel_bar % 2 == 0:
                    add(36, o + 0.0, 0.45, 84, jitter=2)
                add(54, o + 1.0, 0.20, 38, jitter=2)
                add(54, o + 3.0, 0.20, 42, jitter=2)
                if rel_bar % 4 == 3:
                    add(37, o + 2.0, 0.20, 48, jitter=2)
            elif feel == "rock_backbeat":
                # Classic / Arena Rock: strong kick (0, 2, 2.5), cracking snare (1, 3), 8th hats + bar-4 tom fill
                for kb in (0.0, 2.0, 2.5):
                    add(36, o + kb, 0.30, 118 if kb == 0.0 else 108, jitter=2)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.28, 116, jitter=2)
                for i in range(8):
                    add(46 if i == 6 else 42, o + i * 0.5, 0.16, 84 if i % 2 == 0 else 66)
                if rel_bar % 4 == 3:
                    add(45, o + 3.25, 0.20, 102, jitter=2)
                    add(43, o + 3.50, 0.20, 106, jitter=2)
                    add(41, o + 3.75, 0.22, 112, jitter=2)
            elif feel == "indie_alt":
                # Alternative / Indie: syncopated kick (0, 1.5, 2.5), snare (1, 3) + ghost snare, driving 8th hats
                for kb in (0.0, 1.5, 2.5):
                    add(36, o + kb, 0.28, 112 if kb == 0.0 else 102, jitter=2)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.26, 110, jitter=2)
                add(38, o + 3.75, 0.12, 48, jitter=2)
                for i in range(8):
                    add(46 if i in (2, 6) else 42, o + i * 0.5, 0.16, 78 if i % 2 == 0 else 60)
            elif feel == "country_train":
                # Country / Americana: steady 2-step kick (0, 2), snappy snare backbeat (1, 3) + train-beat ghost brushes
                add(36, o + 0.0, 0.30, 108, jitter=2)
                add(36, o + 2.0, 0.30, 106, jitter=2)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.24, 106, jitter=2)
                for i in range(8):
                    pos = i * 0.5 + (swing_16 if i % 2 == 1 else 0.0)
                    if 0.0 <= pos < 4.0:
                        add(42, o + pos, 0.14, 74 if i % 2 == 0 else 54)
                        if i % 2 == 1:
                            add(38, o + pos, 0.10, 42, jitter=2)
            elif feel == "jazz_swing":
                # Jazz / Swing: classic spang-a-lang ride (51), hi-hat chick on 2 & 4 (44), feathered kick + comping snare
                for rp, rv in ((0.0, 84), (1.0, 88), (1.66, 72), (2.0, 84), (3.0, 88), (3.66, 74)):
                    add(51, o + rp, 0.24, rv, jitter=3)
                add(44, o + 1.0, 0.16, 78, jitter=2)
                add(44, o + 3.0, 0.16, 78, jitter=2)
                add(36, o + 0.0, 0.30, 68, jitter=3)
                add(36, o + 2.0, 0.30, 64, jitter=3)
                if rel_bar % 2 == 1:
                    add(38, o + 2.66, 0.14, 56, jitter=3)
            elif feel == "modern_pop":
                # Modern Pop: crisp syncopated kick, tight snare/clap on 2 & 4, bright 16th hats
                for kb in (0.0, 1.5, 2.0, 3.5):
                    add(36, o + kb, 0.28, 118 if kb in (0.0, 2.0) else 102, jitter=1)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.24, 112, jitter=1)
                    add(39, o + sb, 0.22, 104, jitter=1)
                for i in range(16):
                    add(46 if i in (6, 14) else 42, o + i * 0.25, 0.12, 76 if i % 4 == 0 else 54)
            elif feel == "rnb_pocket":
                # R&B / Neo-Soul: laid-back swung pocket kick, silky snare/rim on 2 & 4, swung 16th hats
                add(36, o + 0.0, 0.34, 110, jitter=3)
                add(36, o + 1.75 + swing_16, 0.28, 92, jitter=3)
                add(36, o + 2.5, 0.30, 104, jitter=3)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.24, 98, jitter=2)
                    add(37, o + sb, 0.18, 76, jitter=2)
                for i in range(8):
                    pos = i * 0.5 + (swing_16 * 1.3 if i % 2 == 1 else 0.0)
                    if 0.0 <= pos < 4.0:
                        add(42, o + pos, 0.14, 68 if i % 2 == 0 else 46)
            elif feel == "funk_16th":
                # Funk / Disco: syncopated 16th pocket kick, tight snare on 2 & 4 + ghost notes, 16th hats
                for kb in (0.0, 0.75, 2.5):
                    add(36, o + kb, 0.28, 118 if kb == 0.0 else 108, jitter=2)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.24, 114, jitter=2)
                for gs in (1.75, 2.25, 3.75):
                    add(38, o + gs, 0.10, 48, jitter=2)
                for i in range(16):
                    pos = i * 0.25 + (swing_16 if i % 2 == 1 else 0.0)
                    add(46 if i in (6, 14) else 42, o + pos, 0.12, 82 if i % 4 == 0 else 56)
            elif feel == "metal_double_kick":
                # Metal / Hard Rock: driving double-kick bursts, aggressive snare (1, 3), crash/open hats
                for kb in (0.0, 0.25, 0.5, 2.0, 2.25, 2.5):
                    add(36, o + kb, 0.22, 122 if kb in (0.0, 2.0) else 112, jitter=1)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.28, 124, jitter=1)
                for i in range(8):
                    add(49 if (i == 0 and rel_bar % 2 == 0) else 46, o + i * 0.5, 0.22, 96 if i % 2 == 0 else 82)
            elif feel == "hiphop_boombap":
                # Hip-Hop / Boom-Bap: heavy swung kick (0, 1.75, 2.5), punchy boom-bap snare (1, 3), swung hats
                add(36, o + 0.0, 0.34, 120, jitter=2)
                add(36, o + 1.75 + swing_16, 0.28, 102, jitter=2)
                add(36, o + 2.5, 0.32, 114, jitter=2)
                for sb in (1.0, 3.0):
                    add(38, o + sb, 0.26, 116, jitter=2)
                for i in range(8):
                    pos = i * 0.5 + (swing_16 * 1.2 if i % 2 == 1 else 0.0)
                    if 0.0 <= pos < 4.0:
                        add(42, o + pos, 0.14, 76 if i % 2 == 0 else 54)
            else:
                # Dubstep half-time kick on beat 1 (0.0) + syncopated ghost kick (1.5 or 3.25)
                add(36, o, 0.35, 122, jitter=2)
                if feel == "heavy_brostep":
                    add(36, o + 1.5, 0.25, 108)
                    if rel_bar % 2 == 1:
                        add(36, o + 3.25, 0.22, 104)
                elif feel == "future_bass":
                    add(36, o + 1.5, 0.25, 102)
                    add(36, o + 3.25, 0.22, 98)
                elif feel == "minimal_deep":
                    if rel_bar % 2 == 1:
                        add(36, o + 3.25, 0.22, 92)
                else:  # melodic_halftime
                    if rel_bar % 2 == 0:
                        add(36, o + 1.5, 0.24, 94)
                    else:
                        add(36, o + 3.25, 0.24, 96)

                # Big layered Snare (38) + Clap (39) EXCLUSIVELY on beat 3 (2.0)
                add(38, o + 2.0, 0.30, 120 if feel == "heavy_brostep" else 114, jitter=2)
                if feel in ("melodic_halftime", "future_bass", "heavy_brostep"):
                    add(39, o + 2.0, 0.25, 98, jitter=2)

                # Swung 16th closed (42) / open (46) hi-hats
                for i in range(16):
                    if feel == "minimal_deep" and i % 4 in (1, 3):
                        continue
                    if feel == "melodic_halftime" and i in (1, 9):
                        continue  # leave breathing room right after kick/snare transient
                    pos = i * 0.25 + (swing_16 if i % 2 == 1 else 0.0)
                    is_open = (i in (6, 14) and feel != "minimal_deep")
                    hat_vel = 84 if (i % 4 == 0) else (72 if i % 2 == 0 else 56)
                    add(46 if is_open else 42, o + pos, 0.22 if is_open else 0.12, hat_vel)

                # Subtle ghost percussion (vel strictly 30-55) for liquid/chillstep pocket
                for g_pos, g_pitch, g_vel in (
                    (0.75 + swing_16, 37, 40),
                    (1.75 + swing_16, 44, 46),
                    (2.75 + swing_16, 37, 38),
                    (3.75 + swing_16, 54, 48),
                ):
                    if feel == "minimal_deep" and g_pos > 2.5:
                        continue
                    clamped_gvel = max(30, min(55, g_vel + rng.randint(-4, 4)))
                    add(g_pitch, o + g_pos, 0.12, clamped_gvel, jitter=0)

        elif role == "buildup":
            # 4-Bar Buildup Acceleration:
            #   Bars 1-2 (bars_left >= 2): half-time feel with rising snare
            #   Bar 3    (bars_left == 1): 8th-note snare build
            #   Bar 4    (bars_left == 0): 16th -> 32nd snare roll (vel 55->125)
            #                              + 1-BEAT PRE-DROP VACUUM on beat 4 [3.0, 4.0)
            bars_left = sec_len - 1 - rel_bar
            if bars_left >= 2:
                # Bars 1-2: half-time kick on 1, snare on 3, rising velocity
                vel_s = int(58 + 14 * (rel_bar / max(1, sec_len - 2)))
                add(36, o, 0.28, 96, jitter=2)
                add(38, o + 2.0, 0.22, vel_s, jitter=0)
                for h in range(8):
                    add(42, o + h * 0.5, 0.12, 54 + h * 2, jitter=2)
            elif bars_left == 1:
                # Bar 3: 8th-note snare build (step = 0.5, vel 72 -> 96)
                add(36, o, 0.24, 98, jitter=2)
                add(36, o + 2.0, 0.24, 100, jitter=2)
                for i in range(8):
                    pos = i * 0.5
                    vel_s = int(72 + (24 * i / 7.0))
                    add(38, o + pos, 0.18, vel_s, jitter=0)
            else:
                # Bar 4 (final bar): beats 0..2 = 16th roll, beat 2..3 = 32nd roll,
                # beat 3..4 = STRICT 1-BEAT PRE-DROP VACUUM (silent!)
                for i in range(8):
                    pos = i * 0.25
                    vel_s = int(96 + (16 * i / 7.0))
                    add(38, o + pos, 0.14, vel_s, jitter=0)
                for i in range(8):
                    pos = 2.0 + i * 0.125
                    vel_s = int(113 + (12 * i / 7.0))
                    add(38, o + pos, 0.09, min(125, vel_s), jitter=0)
                # Beat 3.0..4.0 intentionally empty (pre-drop vacuum)

        elif role in ("verse", "breakdown"):
            if use_user_drums:
                urow = user_bar_map.get(b) or {}
                u_kicks = [float(x) for x in (urow.get("kicks") or []) if 0.0 <= float(x) < 4.0]
                u_snares = [float(x) for x in (urow.get("snares") or []) if 0.0 <= float(x) < 4.0]
                for kb in u_kicks:
                    add(36, o + kb, 0.28, int(84 * energy + 20))
                if role == "verse":
                    for sb in u_snares:
                        add(37 if feel == "minimal_deep" else 38, o + sb, 0.22, 82)
                    occupied = u_kicks + u_snares
                    for h in (0.5, 1.5, 2.5, 3.5):
                        h_pos = h + swing_16
                        if 0.0 <= h_pos < 4.0 and not any(abs(h_pos - occ) < 0.08 for occ in occupied):
                            add(42, o + h_pos, 0.15, 56)
                elif role == "breakdown" and breakdown_style == "halftime_pocket":
                    add(37, o + (u_snares[0] if u_snares else 2.0), 0.20, 72)
                    for h in (0.5, 1.5, 2.5, 3.5):
                        add(42, o + h + swing_16, 0.14, 46)
                elif rel_bar % 2 == 0 and u_snares:
                    add(37, o + u_snares[0], 0.20, 62)
                continue

            # Sparse atmospheric groove (or half-time pocket during breakdown)
            add(36, o, 0.30, int(84 * energy + 20))
            if role == "verse":
                add(37 if feel == "minimal_deep" else 38, o + 2.0, 0.22, 82)
                for h in (0.5, 1.5, 2.5, 3.5):
                    add(42, o + h + swing_16, 0.15, 56)
                add(37, o + 3.75, 0.12, 38, jitter=0)
            elif role == "breakdown" and breakdown_style == "halftime_pocket":
                add(37, o + 2.0, 0.20, 72)
                for h in (0.5, 1.5, 2.5, 3.5):
                    add(42, o + h + swing_16, 0.14, 46)
            elif rel_bar % 2 == 0:
                add(37, o + 2.0, 0.20, 62)

        else:  # intro / outro
            if role == "intro" and rel_bar >= sec_len // 2:
                add(42, o + 1.0, 0.15, 46)
                add(42, o + 3.0, 0.15, 50)
            elif role == "outro" and rel_bar == 0:
                add(36, o, 0.35, 76)

    return _finalize_notes(notes, bars)


def _clamp_sub_pitch(pitch: int) -> int:
    """Keep mono sub-bass strictly in octave 1-2 (MIDI 26..42 => 36.7-92.5 Hz, within 35-95 Hz)."""
    while pitch < 26:
        pitch += 12
    while pitch > 42:
        pitch -= 12
    return pitch


def _gen_mono_sub_bass(
    bars: int,
    sections: list[dict[str, Any]],
    root_pc: int,
    ivs: list[int],
    prog: list[int],
    sub: dict[str, Any],
    rng: random.Random,
    bar_chords: list[dict[str, Any]] | None = None,
    half_bar_chords: list[dict[str, Any]] | None = None,
    bass_midi_notes: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Pure mono legato sub-bass in 35-95 Hz range (MIDI 26-42), absent in buildups/vacuum/rests.

    Follows `half_bar_chords` at 2-beat resolution when present, and anchors directly to
    extracted `bass_midi_notes` when available.
    """
    notes: list[dict[str, Any]] = []

    # Index direct bassline notes by half-bar (2 beats) when present
    bass_by_half: dict[int, int] = {}
    if isinstance(bass_midi_notes, list) and bass_midi_notes:
        for bn in bass_midi_notes:
            if not isinstance(bn, dict) or "pitch" not in bn:
                continue
            st = float(bn.get("start", 0.0))
            dur = max(0.25, float(bn.get("dur", 2.0)))
            bpitch = _clamp_sub_pitch(int(bn["pitch"]))
            h_start = max(0, int(math.floor(st / 2.0)))
            h_end = max(h_start + 1, int(math.ceil((st + dur - 1e-4) / 2.0)))
            for h in range(h_start, min(bars * 2, h_end)):
                bass_by_half.setdefault(h, bpitch)

    for b in range(bars):
        sec = _section_at_bar(sections, b)
        role = sec["role"]
        if role in ("buildup", "intro"):
            continue  # Keep low end clean before drop (and silent through pre-drop vacuum)

        o = b * 4.0
        h0_idx = b * 2
        h1_idx = b * 2 + 1
        hb0 = half_bar_chords[h0_idx] if (half_bar_chords and h0_idx < len(half_bar_chords)) else None
        hb1 = half_bar_chords[h1_idx] if (half_bar_chords and h1_idx < len(half_bar_chords)) else None

        # Detect if this bar has a half-bar chord change, half-bar rest, or direct bassline pitch change
        b0_direct = bass_by_half.get(h0_idx)
        b1_direct = bass_by_half.get(h1_idx)

        def _hb_pitch(hb: dict[str, Any] | None, direct_p: int | None) -> int | None:
            if hb is not None and str(hb.get("quality") or "").lower() == "rest":
                return None
            if direct_p is not None:
                return direct_p
            if hb is not None:
                return _clamp_sub_pitch(24 + (int(hb["root_pc"]) % 12))
            return None

        has_half_diff = False
        if hb0 is not None and hb1 is not None:
            q0 = str(hb0.get("quality") or "").lower()
            q1 = str(hb1.get("quality") or "").lower()
            p0_check = _hb_pitch(hb0, b0_direct)
            p1_check = _hb_pitch(hb1, b1_direct)
            if (q0 != q1) or (_soft_int(hb0.get("root_pc"), 0) % 12 != _soft_int(hb1.get("root_pc"), 0) % 12) or (p0_check != p1_check):
                has_half_diff = True
        elif b0_direct is not None or b1_direct is not None:
            if b0_direct != b1_direct:
                has_half_diff = True

        if has_half_diff:
            p0 = _hb_pitch(hb0, b0_direct)
            p1 = _hb_pitch(hb1, b1_direct)
            vel_base = 116 if role == "drop" else (86 + rng.randint(-3, 3) if role in ("verse", "breakdown") else 74)
            if role == "outro" and b != sec["start_bar"]:
                continue
            if p0 is not None:
                notes.append({"pitch": p0, "start": round(o, 4), "dur": 1.96, "vel": vel_base})
            if p1 is not None:
                notes.append({"pitch": p1, "start": round(o + 2.0, 4), "dur": 1.96, "vel": max(64, vel_base - 4)})
            continue

        if bar_chords and b < len(bar_chords):
            bc = bar_chords[b]
            if str(bc.get("quality") or "").lower() == "rest":
                continue
            c_root = int(bc["root_pc"]) % 12
            pitch = b0_direct if b0_direct is not None else _clamp_sub_pitch(24 + c_root)
            glide_p = _clamp_sub_pitch(24 + ((c_root + 7) % 12))
            next_b = b + 1
            next_sec = _section_at_bar(sections, next_b) if next_b < bars else None
            next_pitch = pitch
            if next_b < bars and next_b < len(bar_chords):
                nbc = bar_chords[next_b]
                if str(nbc.get("quality") or "").lower() != "rest":
                    next_pitch = bass_by_half.get(next_b * 2, _clamp_sub_pitch(24 + (int(nbc["root_pc"]) % 12)))
        else:
            deg = prog[b % len(prog)]
            pitch = b0_direct if b0_direct is not None else _clamp_sub_pitch(DG._degree_midi(root_pc, ivs, deg, 1))
            glide_p = _clamp_sub_pitch(DG._degree_midi(root_pc, ivs, deg + 4, 1))
            next_b = b + 1
            next_sec = _section_at_bar(sections, next_b) if next_b < bars else None
            next_deg = prog[next_b % len(prog)] if next_b < bars else deg
            next_pitch = bass_by_half.get(next_b * 2, _clamp_sub_pitch(DG._degree_midi(root_pc, ivs, next_deg, 1)))

        if role == "drop":
            # Clean mono legato root notes with subtle glide transition into next chord
            if next_sec and next_sec["role"] == "drop" and next_pitch != pitch:
                # 3.5-beat sustained root + 0.48-beat clean passing glide note (strictly mono)
                notes.append({"pitch": pitch, "start": round(o, 4), "dur": 3.48, "vel": 116})
                notes.append({"pitch": glide_p, "start": round(o + 3.5, 4), "dur": 0.48, "vel": 106})
            else:
                notes.append({"pitch": pitch, "start": round(o, 4), "dur": 1.96, "vel": 116})
                notes.append({"pitch": pitch, "start": round(o + 2.0, 4), "dur": 1.96, "vel": 112})
        elif role in ("verse", "breakdown"):
            notes.append({"pitch": pitch, "start": round(o, 4), "dur": 3.92, "vel": 86 + rng.randint(-3, 3)})
        elif role == "outro" and b == sec["start_bar"]:
            notes.append({"pitch": pitch, "start": round(o, 4), "dur": 3.80, "vel": 74})
    return _finalize_notes(notes, bars)


def _wobble_pitches_from_chord(bc: dict[str, Any]) -> tuple[int, int, int, int]:
    c_root = int(bc["root_pc"]) % 12
    q = str(bc.get("quality") or "maj").strip().lower()
    q_base = "min" if q == "m7" else ("maj" if q == "maj7" else q)
    c_tones = _soft_pcs(bc.get("tones")) or _tones_from_quality(c_root, q_base)
    base_p = 48 + c_root
    while base_p < 48:
        base_p += 12
    while base_p > 60:
        base_p -= 12
    third_pc = c_tones[1] if len(c_tones) >= 2 else (c_root + 3) % 12
    fifth_pc = c_tones[2] if len(c_tones) >= 3 else (c_root + 7) % 12
    third_p = 48 + third_pc
    while third_p <= base_p:
        third_p += 12
    third_p = min(72, third_p)
    fifth_p = 48 + fifth_pc
    while fifth_p <= base_p:
        fifth_p += 12
    fifth_p = min(72, fifth_p)
    oct_p = min(74, base_p + 12)
    return base_p, third_p, fifth_p, oct_p


def _gen_wobble_bass(
    bars: int,
    sections: list[dict[str, Any]],
    root_pc: int,
    ivs: list[int],
    prog: list[int],
    sub: dict[str, Any],
    wobble_rate: str,
    rng: random.Random,
    bar_chords: list[dict[str, Any]] | None = None,
    half_bar_chords: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """High-passed (>110 Hz) Reese / wobble mid-bass with syncopated call-and-response & pre-drop rest.

    Follows `half_bar_chords` at 2-beat resolution when present so half-bar chord changes are tracked accurately.
    """
    notes: list[dict[str, Any]] = []
    bass_style = sub["bass_style"]

    for b in range(bars):
        sec = _section_at_bar(sections, b)
        role = sec["role"]
        # Let full songs breathe during the intro — wobble bass enters AFTER the intro (bar 8+)!
        if role == "intro" or (bars >= 24 and b < 8):
            continue
        if role not in ("drop", "buildup", "verse", "breakdown", "outro"):
            continue
        o = b * 4.0
        rel_bar = b - sec["start_bar"]

        hb0 = half_bar_chords[b * 2] if (half_bar_chords and b * 2 < len(half_bar_chords)) else None
        hb1 = half_bar_chords[b * 2 + 1] if (half_bar_chords and b * 2 + 1 < len(half_bar_chords)) else None
        has_half_diff = (
            hb0 is not None
            and hb1 is not None
            and (
                (_soft_int(hb0.get("root_pc"), 0) % 12 != _soft_int(hb1.get("root_pc"), 0) % 12)
                or (str(hb0.get("quality") or "").lower() != str(hb1.get("quality") or "").lower())
            )
        )

        if has_half_diff and hb0 is not None and hb1 is not None:
            q0 = str(hb0.get("quality") or "").lower()
            q1 = str(hb1.get("quality") or "").lower()
            if q0 == "rest" and q1 == "rest":
                continue
            p0_set = _wobble_pitches_from_chord(hb0) if q0 != "rest" else None
            p1_set = _wobble_pitches_from_chord(hb1) if q1 != "rest" else None
            vel_base = 104 if role == "drop" else (86 if role == "buildup" else 76)
            # Clean 4-bar Call-and-Response phrasing (long sustained notes broken up by
            # fast triplet & turnaround fills with micro-gaps of silence — zero mid-note slicing!)
            bar_in_phrase = b % 4
            if bar_in_phrase == 1 and p0_set is not None:
                # The call stops at the mid-bar chord change (it used to ring 0.35 beats into the next chord).
                notes.append({"pitch": p0_set[0], "start": round(o, 4), "dur": 1.92, "vel": vel_base})
                fill_p = (p1_set[2] if (p1_set and len(p1_set) > 2) else (p1_set[0] if p1_set else p0_set[0]))
                notes.append({"pitch": fill_p, "start": round(o + 2.75, 4), "dur": 1.10, "vel": min(124, vel_base + 12), "voice": "triplet_wub"})
            elif bar_in_phrase == 3 and p0_set is not None:
                notes.append({"pitch": p0_set[0], "start": round(o, 4), "dur": 1.90, "vel": vel_base})
                turn_p = (p1_set[0] if p1_set else p0_set[0])
                notes.append({"pitch": turn_p, "start": round(o + 2.25, 4), "dur": 1.25, "vel": min(126, vel_base + 14), "voice": "bright_turn"})
            else:
                if p0_set is not None:
                    notes.append({"pitch": p0_set[0], "start": round(o, 4), "dur": 1.92, "vel": vel_base})
                if p1_set is not None:
                    notes.append({"pitch": p1_set[0], "start": round(o + 2.0, 4), "dur": 1.60, "vel": vel_base})
            continue

        if bar_chords and b < len(bar_chords):
            bc = bar_chords[b]
            if str(bc.get("quality") or "").lower() == "rest":
                continue
            base_p, third_p, fifth_p, oct_p = _wobble_pitches_from_chord(bc)
        else:
            deg = prog[b % len(prog)]
            base_p = DG._degree_midi(root_pc, ivs, deg, 2)
            while base_p < 48:  # >= C3 (~130.8 Hz), cleanly above 110 Hz crossover
                base_p += 12
            while base_p > 60:
                base_p -= 12
            third_p = min(72, DG._degree_midi(root_pc, ivs, deg + 2, 2))
            while third_p < base_p:
                third_p += 12
            fifth_p = min(72, DG._degree_midi(root_pc, ivs, deg + 4, 2))
            while fifth_p < base_p:
                fifth_p += 12
            oct_p = min(74, base_p + 12)

        bar_in_phrase = b % 4
        if role in ("verse", "breakdown", "intro", "outro"):
            if bar_in_phrase == 1:
                notes.append({"pitch": base_p, "start": round(o, 4), "dur": 2.35, "vel": 78})
                notes.append({"pitch": fifth_p, "start": round(o + 2.75, 4), "dur": 1.10, "vel": 88, "voice": "triplet_wub"})
            elif bar_in_phrase == 3:
                notes.append({"pitch": base_p, "start": round(o, 4), "dur": 1.90, "vel": 78})
                notes.append({"pitch": base_p, "start": round(o + 2.25, 4), "dur": 1.25, "vel": 92, "voice": "bright_turn"})
            else:
                notes.append({"pitch": base_p, "start": round(o, 4), "dur": 3.55, "vel": 78})
            continue
        if role == "buildup":
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 3.55 if rel_bar < sec["bars"] - 1 else 2.75, "vel": 88})
            continue

        steps = _wobble_steps_per_bar(wobble_rate, rel_bar)
        step_dur = 4.0 / steps
        if bass_style == "smooth_reese":
            # 4-bar Call-and-Response: long sustained Reese calls answered by fast triplet & turnaround fills
            if bar_in_phrase == 1:
                notes.append({"pitch": base_p, "start": round(o, 4), "dur": 2.35, "vel": 106})
                notes.append({"pitch": fifth_p, "start": round(o + 2.75, 4), "dur": 1.10, "vel": 116, "voice": "triplet_wub"})
            elif bar_in_phrase == 3:
                notes.append({"pitch": base_p, "start": round(o, 4), "dur": 1.90, "vel": 106})
                notes.append({"pitch": base_p, "start": round(o + 2.25, 4), "dur": 1.25, "vel": 118, "voice": "bright_turn"})
            else:
                notes.append({"pitch": base_p, "start": round(o, 4), "dur": 3.55, "vel": 106})
        elif bass_style == "deep_sub":
            # Minimal mid-bass call-and-response stabs on beat 1 & 2.5
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 0.85, "vel": 92})
            notes.append({"pitch": fifth_p, "start": round(o + 2.5, 4), "dur": 0.65, "vel": 90})
            if rel_bar % 2 == 1:
                notes.append({"pitch": base_p, "start": round(o + 3.5, 4), "dur": 0.35, "vel": 86})
        elif bass_style == "supersaw_swell":
            # Future bass syncopated swells on beat 1, 1.5, 2.5, 3.5
            for st, dur, p, vel in [
                (0.0, 1.35, base_p, 108),
                (1.5, 0.45, fifth_p, 98),
                (2.5, 0.95, base_p, 106),
                (3.5, 0.42, oct_p, 102),
            ]:
                notes.append({"pitch": p, "start": round(o + st, 4), "dur": dur, "vel": vel})
        elif bass_style == "organ_sub_bounce":
            # Deep House bouncy syncopated bass pluck
            for st, dur, p, vel in [
                (0.0, 0.65, base_p, 108),
                (0.75, 0.60, base_p, 96),
                (1.5, 0.45, fifth_p, 102),
                (2.5, 0.65, base_p, 104),
                (3.25, 0.55, oct_p if bar_in_phrase == 3 else fifth_p, 100),
            ]:
                notes.append({"pitch": p, "start": round(o + st, 4), "dur": dur, "vel": vel})
        elif bass_style == "liquid_reese":
            # Liquid Drum & Bass smooth flowing Reese glide
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 3.85 if bar_in_phrase < 3 else 2.5, "vel": 106})
            if bar_in_phrase == 3:
                notes.append({"pitch": fifth_p, "start": round(o + 2.5, 4), "dur": 1.35, "vel": 102})
        elif bass_style == "warm_sine_sub":
            # Lo-Fi Chill warm relaxed jazzy bass
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 2.4, "vel": 82})
            notes.append({"pitch": fifth_p, "start": round(o + 2.5, 4), "dur": 1.35, "vel": 76})
        elif bass_style == "rolling_16th_analog":
            # Synthwave driving 8th-note analog bass with octave bounce
            for i in range(8):
                p = oct_p if (i % 2 == 1) else base_p
                notes.append({"pitch": p, "start": round(o + i * 0.5, 4), "dur": 0.42, "vel": 104 if i % 2 == 0 else 92})
        elif bass_style == "glide_808":
            # Trap syncopated 808 glide pattern locked to kick
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 0.70, "vel": 116})
            notes.append({"pitch": base_p, "start": round(o + 0.75, 4), "dur": 1.65, "vel": 108})
            notes.append({"pitch": fifth_p if bar_in_phrase == 3 else base_p, "start": round(o + 2.5, 4), "dur": 1.35, "vel": 112})
        elif bass_style == "deep_drone_sub":
            # Ambient cinematic lush drone bass
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 3.95, "vel": 72})
        elif bass_style in ("rock_picked", "indie_driving"):
            # Driving 8th-note rock / indie electric bass with root-5th turnaround
            for i in range(8):
                p = fifth_p if (bar_in_phrase == 3 and i >= 6) else base_p
                notes.append({"pitch": p, "start": round(o + i * 0.5, 4), "dur": 0.44, "vel": 106 if i % 2 == 0 else 94})
        elif bass_style == "country_root_fifth":
            # Classic Country alternating root (beat 1) -> 5th (beat 3) two-beat bass
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 1.85, "vel": 100})
            notes.append({"pitch": fifth_p, "start": round(o + 2.0, 4), "dur": 1.85, "vel": 96})
        elif bass_style == "jazz_walking":
            # Walking quarter-note jazz upright bassline (root -> 3rd -> 5th -> chromatic approach)
            walk = [base_p, third_p, fifth_p, max(36, base_p - 1 if bar_in_phrase % 2 == 0 else fifth_p + 2)]
            for i, p in enumerate(walk):
                notes.append({"pitch": p, "start": round(o + i * 1.0, 4), "dur": 0.90, "vel": 92 if i in (0, 2) else 84})
        elif bass_style == "pop_punch":
            # Crisp syncopated modern pop bass
            for st, dur, p, vel in [(0.0, 1.35, base_p, 108), (1.5, 0.45, fifth_p, 96), (2.0, 1.35, base_p, 106), (3.5, 0.45, oct_p, 100)]:
                notes.append({"pitch": p, "start": round(o + st, 4), "dur": dur, "vel": vel})
        elif bass_style == "rnb_smooth_glide":
            # Smooth Neo-Soul / R&B pocket bass with subtle 5th pickup
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 2.35, "vel": 98})
            notes.append({"pitch": fifth_p, "start": round(o + 2.5, 4), "dur": 1.35, "vel": 92})
        elif bass_style == "funk_slap_octave":
            # Syncopated slap/pop octave funk bassline
            for st, dur, p, vel in [(0.0, 0.45, base_p, 114), (0.75, 0.35, oct_p, 106), (1.5, 0.40, fifth_p, 102), (2.5, 0.45, base_p, 112), (3.25, 0.35, oct_p, 108)]:
                notes.append({"pitch": p, "start": round(o + st, 4), "dur": dur, "vel": vel})
        elif bass_style == "metal_chug":
            # Heavy palm-muted 8th-note chug locked to double kick
            for i in range(8):
                notes.append({"pitch": base_p, "start": round(o + i * 0.5, 4), "dur": 0.40, "vel": 118 if i in (0, 4) else 106})
        elif bass_style == "hiphop_808":
            # Punchy Boom-Bap / Hip-Hop bass locked to kick
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 1.65, "vel": 112})
            notes.append({"pitch": base_p, "start": round(o + 1.75, 4), "dur": 0.65, "vel": 98})
            notes.append({"pitch": fifth_p if bar_in_phrase == 3 else base_p, "start": round(o + 2.5, 4), "dur": 1.35, "vel": 108})
        else:  # aggressive_growl
            # Call-and-response wobble phrase locking to dynamic LFO steps
            notes.append({"pitch": base_p, "start": round(o, 4), "dur": 0.90, "vel": 118})
            for i in range(steps):
                pos = i * step_dur
                if pos < 1.0:
                    continue
                if pos == 2.0 and rng.random() < 0.35:
                    continue  # breathe around snare hit
                p = oct_p if (i % 4 == 3) else (fifth_p if i % 4 == 1 else base_p)
                vel = max(72, min(126, 114 - (i % 2) * 8 + rng.randint(-3, 3)))
                notes.append({
                    "pitch": p,
                    "start": round(o + pos, 4),
                    "dur": round(step_dur * 0.82, 4),
                    "vel": vel,
                })
    return _finalize_notes(notes, bars)


def _open_spread_voicing(
    root_pc: int,
    ivs: list[int],
    deg: int,
    seventh: bool,
    bar_idx: int,
) -> list[int]:
    """Build an open spread 7th/9th/sus2 voicing spanning 2-3 octaves (>= 24 semitones).

    Layout:
      - Low anchor (45..56): root (above 110 Hz sub crossover)
      - Low-mid anchor (52..63): open 5th
      - Mid guide tones (60..73): 3rd (or sus2 on alternating bars) + 7th
      - Upper color (72..83): 9th / sus2 extension
      - +1 octave top-line melody (76..88): expressive upper melody voice
    """
    low_root = DG._degree_midi(root_pc, ivs, deg, 2)
    while low_root < 45:
        low_root += 12
    while low_root > 56:
        low_root -= 12

    low_fifth = DG._degree_midi(root_pc, ivs, deg + 4, 2)
    while low_fifth <= low_root + 4:
        low_fifth += 12
    while low_fifth > 65:
        low_fifth -= 12

    use_sus2 = (not seventh) or (bar_idx % 4 == 2)
    mid_color_deg = deg + 1 if use_sus2 else deg + 2
    mid_guide = DG._degree_midi(root_pc, ivs, mid_color_deg, 3)
    while mid_guide <= low_fifth + 1:
        mid_guide += 12
    while mid_guide > 73:
        mid_guide -= 12

    upper_guide = DG._degree_midi(root_pc, ivs, deg + (6 if seventh else 4), 3)
    while upper_guide <= mid_guide + 1:
        upper_guide += 12
    while upper_guide > 78:
        upper_guide -= 12

    ninth = DG._degree_midi(root_pc, ivs, deg + 1, 4)
    while ninth <= upper_guide + 1:
        ninth += 12
    while ninth > 84:
        ninth -= 12

    # +1 octave top-line melody voice (ensures >= 2-octave spread from low_root)
    top_deg = [deg, deg + 2, deg + 4, deg + 1][bar_idx % 4]
    top_line = DG._degree_midi(root_pc, ivs, top_deg, 5)
    while top_line < low_root + 24:
        top_line += 12
    while top_line > 89:
        top_line -= 12

    return sorted(set([low_root, low_fifth, mid_guide, upper_guide, ninth, top_line]))


def _nearby_chord_tones(
    bar_chords: list[dict[str, Any]] | None,
    half_bar_chords: list[dict[str, Any]] | None,
    bar_idx: int,
    radius: int = 4,
) -> set[int]:
    """Pitch classes the song's own chords play within `radius` bars of `bar_idx` (rests skipped)."""
    pcs: set[int] = set()
    for src, per_bar in ((bar_chords, 1), (half_bar_chords, 2)):
        if not src:
            continue
        lo = max(0, (bar_idx - radius) * per_bar)
        hi = min(len(src), (bar_idx + radius + 1) * per_bar)
        for item in src[lo:hi]:
            if not isinstance(item, dict) or str(item.get("quality") or "").lower() == "rest":
                continue
            pcs.update(_soft_pcs(item.get("tones")))
    return pcs


def _color_pc(candidates: list[int], allowed: set[int] | None) -> int | None:
    """First colour tone the song allows (in its key, or played by a nearby chord); every candidate when unchecked."""
    for pc in candidates:
        if allowed is None or pc % 12 in allowed:
            return pc % 12
    return None


def _open_spread_voicing_from_bar_chord(
    bc: dict[str, Any],
    seventh: bool,
    bar_idx: int,
    allowed_colors: set[int] | None = None,
) -> list[int]:
    """Build an open spread 5-6 note voicing locked strictly to `bar_chords[bar_idx]`.

    `allowed_colors`, when given, is the set of pitch classes an added 7th or 9th may use: the song's key plus the
    notes its own chords play nearby. A colour tone outside it (F# on G in C major, D# and F# on E in A minor) gives
    way to the other 7th (G7, E7) or is left out, so the pad never adds a note the song itself never plays.
    """
    c_root = int(bc["root_pc"]) % 12
    q = str(bc.get("quality") or "maj").strip().lower()
    q_base = "min" if q == "m7" else ("maj" if q == "maj7" else q)
    tones = _soft_pcs(bc.get("tones")) or _tones_from_quality(c_root, q_base)

    low_root = 48 + c_root
    while low_root < 45:
        low_root += 12
    while low_root > 56:
        low_root -= 12

    fifth_pc = tones[2] if len(tones) >= 3 else (c_root + 7) % 12
    low_fifth = 48 + fifth_pc
    while low_fifth <= low_root + 4:
        low_fifth += 12
    while low_fifth > 65:
        low_fifth -= 12

    mid_pc = tones[1] if len(tones) >= 2 else fifth_pc
    mid_guide = 60 + mid_pc
    while mid_guide <= low_fifth + 1:
        mid_guide += 12
    while mid_guide > 73:
        mid_guide -= 12

    if seventh and q in ("maj", "min"):
        # Major chords may fall back to the dominant 7th; a minor chord keeps its minor 7th or none (never m(maj7)).
        sev_cands = [c_root + 11, c_root + 10] if q == "maj" else [c_root + 10]
        sev_found = _color_pc(sev_cands, allowed_colors)
        sev_pc = c_root if sev_found is None else sev_found
    else:
        sev_pc = c_root
    upper_guide = 60 + sev_pc
    while upper_guide <= mid_guide + 1:
        upper_guide += 12
    while upper_guide > 78:
        upper_guide -= 12

    ninth_pc = (c_root + 2) % 12 if q != "sus4" else mid_pc
    if allowed_colors is not None and ninth_pc not in tones and ninth_pc not in allowed_colors:
        ninth_pc = fifth_pc
    ninth = 72 + ninth_pc
    while ninth <= upper_guide + 1:
        ninth += 12
    while ninth > 84:
        ninth -= 12

    top_pc = tones[bar_idx % len(tones)]
    top_line = 72 + top_pc
    while top_line < low_root + 24:
        top_line += 12
    while top_line > 89:
        top_line -= 12

    return sorted(set([low_root, low_fifth, mid_guide, upper_guide, ninth, top_line]))


def _gen_atmospheric_pad(
    bars: int,
    sections: list[dict[str, Any]],
    root_pc: int,
    ivs: list[int],
    prog: list[int],
    sub: dict[str, Any],
    bar_chords: list[dict[str, Any]] | None = None,
    half_bar_chords: list[dict[str, Any]] | None = None,
    breakdown_style: str = "warm_pad_bridge",
) -> list[dict[str, Any]]:
    """Open spread 7th/9th/sus2 chord voicings with 10-20 ms upward strum & velocity shaping.

    Follows `half_bar_chords` at 2-beat resolution when a bar contains a half-bar chord change.
    """
    notes: list[dict[str, Any]] = []
    seventh = bool(sub.get("seventh", True))
    wash = float(sub.get("pad_wash", 0.7))
    strum_step = 0.03  # ~12.8 ms upward stagger at 140 BPM (within 0.025-0.05 beat spec)

    def add_strummed_chord(
        pitches: list[int],
        start_beat: float,
        dur_beats: float,
        base_vel: int,
    ) -> None:
        n_v = max(1, len(pitches))
        # Expressive velocity curve: warm anchor -> balanced mids -> singing top-line
        vel_offsets = [-10, -4, 0, 3, 7, 12]
        for idx, p in enumerate(pitches):
            st = start_beat + idx * strum_step
            d = max(0.25, dur_beats - idx * strum_step)
            off = vel_offsets[min(idx, len(vel_offsets) - 1)]
            if idx == n_v - 1:
                off = 12  # emphasize +1 octave top-line
            v = max(32, min(124, base_vel + off))
            notes.append({
                "pitch": p,
                "start": round(st, 4),
                "dur": round(d, 4),
                "vel": v,
            })

    key_pcs = {(int(root_pc) + int(iv)) % 12 for iv in ivs}

    def colors_at(bar_idx: int, chord: dict[str, Any]) -> set[int] | None:
        if not bar_chords and not half_bar_chords:
            return None
        if set(_soft_pcs(chord.get("tones"))) <= key_pcs:
            return key_pcs | _nearby_chord_tones(bar_chords, half_bar_chords, bar_idx)
        # A chord from outside the key (a borrowed Ab in C) only takes a colour that is in the key and that the
        # chord just before or after it plays (E7 between Dm and Am in A minor), so it never adds a second out-of-key
        # note of its own.
        return key_pcs & _nearby_chord_tones(bar_chords, half_bar_chords, bar_idx, radius=1)

    for b in range(bars):
        sec = _section_at_bar(sections, b)
        role = sec["role"]
        rel_bar = b - sec["start_bar"]
        sec_len = max(1, sec["bars"])
        o = b * 4.0

        hb0 = half_bar_chords[b * 2] if (half_bar_chords and b * 2 < len(half_bar_chords)) else None
        hb1 = half_bar_chords[b * 2 + 1] if (half_bar_chords and b * 2 + 1 < len(half_bar_chords)) else None
        has_half_diff = (
            hb0 is not None
            and hb1 is not None
            and (
                (_soft_int(hb0.get("root_pc"), 0) % 12 != _soft_int(hb1.get("root_pc"), 0) % 12)
                or (str(hb0.get("quality") or "").lower() != str(hb1.get("quality") or "").lower())
            )
        )

        if has_half_diff and hb0 is not None and hb1 is not None:
            if role in ("intro", "verse", "breakdown", "outro"):
                base_vel = int(62 + 18 * wash)
                if role == "intro":
                    base_vel = max(50, base_vel - 8)
                elif role == "outro":
                    base_vel = max(46, base_vel - 10)
            elif role == "buildup":
                prog_ratio = (rel_bar + 1) / sec_len
                base_vel = int(72 + 26 * prog_ratio)
            elif role == "drop":
                if wash >= 0.55 or sub["bass_style"] == "supersaw_swell":
                    base_vel = int(84 if sub["bass_style"] == "supersaw_swell" else 74)
                elif rel_bar % 2 == 0:
                    base_vel = 68
                else:
                    continue
            else:
                base_vel = 70

            for half_idx, hb in ((0, hb0), (1, hb1)):
                if str(hb.get("quality") or "").lower() == "rest":
                    continue
                hp = _open_spread_voicing_from_bar_chord(hb, seventh, b * 2 + half_idx, colors_at(b, hb))
                if role == "buildup" and rel_bar == sec_len - 1:
                    hp = sorted(set(min(92, p + 12 if idx == 0 else p) for idx, p in enumerate(hp)))
                add_strummed_chord(hp, o + half_idx * 2.0, 1.88, base_vel)
            continue

        if bar_chords and b < len(bar_chords):
            bc = bar_chords[b]
            if str(bc.get("quality") or "").lower() == "rest":
                continue
            pitches = _open_spread_voicing_from_bar_chord(bc, seventh, b, colors_at(b, bc))
        else:
            deg = prog[b % len(prog)]
            pitches = _open_spread_voicing(root_pc, ivs, deg, seventh, b)

        if role in ("intro", "verse", "breakdown", "outro"):
            base_vel = int(62 + 18 * wash)
            if role == "intro":
                base_vel = max(50, base_vel - 8)
            elif role == "outro":
                base_vel = max(46, base_vel - 10)
            elif role == "breakdown":
                if breakdown_style == "warm_pad_bridge":
                    base_vel = min(96, base_vel + 8)
                elif breakdown_style == "filter_washout":
                    base_vel = min(96, base_vel + rel_bar * 4)
                elif breakdown_style == "halftime_pocket":
                    add_strummed_chord(pitches, o, 1.88, max(56, base_vel))
                    add_strummed_chord(pitches, o + 2.0, 1.88, max(54, base_vel - 4))
                    continue
                elif breakdown_style == "arp_drift":
                    add_strummed_chord(pitches[:3], o, 3.88, max(54, base_vel - 4))
                    arp_pool = pitches if len(pitches) >= 3 else (pitches + [p + 12 for p in pitches])
                    for step_i in range(8):
                        ap = arp_pool[step_i % len(arp_pool)]
                        notes.append({
                            "pitch": min(96, ap + (12 if step_i % 4 == 3 else 0)),
                            "start": round(o + step_i * 0.5, 4),
                            "dur": 0.42,
                            "vel": min(110, max(56, base_vel + (8 if step_i % 2 == 0 else -4))),
                        })
                    continue
            add_strummed_chord(pitches, o, 3.88, base_vel)
        elif role == "buildup":
            # Swelling high-energy spread tension across buildup into washout tail
            prog_ratio = (rel_bar + 1) / sec_len
            base_vel = int(72 + 26 * prog_ratio)
            # Lift low anchor slightly on final buildup bar so low end clears for drop
            build_pitches = [p + 12 if (rel_bar == sec_len - 1 and idx == 0) else p for idx, p in enumerate(pitches)]
            build_pitches = sorted(set(min(92, p) for p in build_pitches))
            add_strummed_chord(build_pitches, o, 3.85, base_vel)
        elif role == "drop":
            # Lush sidechained drop supersaw spread chords (strongest on melodic_chill & future_bass)
            if wash >= 0.55 or sub["bass_style"] == "supersaw_swell":
                base_vel = int(84 if sub["bass_style"] == "supersaw_swell" else 74)
                add_strummed_chord(pitches, o, 3.82, base_vel)
            elif rel_bar % 2 == 0:
                # Heavy brostep gets punchy atmospheric accent stabs on even bars
                add_strummed_chord(pitches[1:], o, 1.85, 68)

    return _finalize_notes(notes, bars)


def _gen_risers_fx(
    bars: int,
    sections: list[dict[str, Any]],
    root_pc: int,
    risers_impacts: bool,
) -> list[dict[str, Any]]:
    """Ascending riser notes across buildups and sub-drop impacts on drop downbeats."""
    if not risers_impacts:
        return []
    notes: list[dict[str, Any]] = []
    root_hi = 60 + root_pc
    for sec in sections:
        role = sec["role"]
        if role == "buildup":
            start_beat = sec["start_beat"]
            dur_beats = max(2.0, sec["end_beat"] - start_beat - 0.125)
            # Long pitch-sweep riser trigger + ascending tonal swell
            notes.append({"pitch": root_hi, "start": round(start_beat, 4), "dur": round(dur_beats, 4), "vel": 100})
            steps = max(2, sec["bars"] * 2)
            for i in range(steps):
                t = start_beat + i * (dur_beats / steps)
                p = min(96, root_hi + i)
                v = min(124, int(62 + 60 * (i / max(1, steps - 1))))
                notes.append({"pitch": p, "start": round(t, 4), "dur": 0.4, "vel": v})
        elif role == "drop":
            # Sub-drop / white-noise impact trigger on drop beat 1
            notes.append({"pitch": 36 + root_pc, "start": round(sec["start_beat"], 4), "dur": 2.0, "vel": 124})
    return _finalize_notes(notes, bars)


def _dedup_sorted_curve(pts: list[tuple[float, float]]) -> list[dict[str, float]]:
    """Sort breakpoints by beat, deduplicating identical beats (keeping latest value)."""
    pts_sorted = sorted(pts, key=lambda x: x[0])
    out: list[dict[str, float]] = []
    for beat, val in pts_sorted:
        b = round(max(0.0, float(beat)), 4)
        v = round(float(val), 4)
        if out and abs(out[-1]["beat"] - b) < 1e-4:
            out[-1]["value"] = v
        else:
            out.append({"beat": b, "value": v})
    return out


def _gen_automation_curves(
    bars: int,
    sections: list[dict[str, Any]],
    sub: dict[str, Any],
    target_bpm: float,
    filter_sweep_intensity: float,
    sidechain_pump: float,
    wobble_rate: str,
    risers_impacts: bool,
    drum_groove: dict[str, Any] | None = None,
    drum_groove_mode: str = "match_user_drums",
) -> dict[str, list[dict[str, float]]]:
    """Generate pro washout-to-hard-cut automation curves aligned to exact section boundaries.

    - `filter_cutoff_hz`: sweeps smoothly 180 Hz -> 2400 Hz across buildups, snaps open on Drop Beat 1.
    - `reverb_wash_send`: ramps 0.05 -> 0.72 across buildups (ValhallaSupermassive Scorpio / Hybrid Reverb),
      then HARD-CUTS to 0.0 on Drop Beat 1!
    - `sidechain_duck_db`: tight -10 dB ducking aligned to drop kick & snare (locked to real user
      kick/snare beats when `drum_groove_mode == "match_user_drums"` and user drums are present).
    - `riser_gain` & `wobble_lfo_rate`: aligned to exact section boundaries + drop syncopation.
    """
    total_beats = float(bars * 4)
    filt: list[tuple[float, float]] = []
    wash: list[tuple[float, float]] = []
    duck: list[tuple[float, float]] = []
    wobble: list[tuple[float, float]] = []
    riser: list[tuple[float, float]] = []

    use_user_sc = (
        drum_groove_mode == "match_user_drums"
        and isinstance(drum_groove, dict)
        and bool(drum_groove.get("has_user_drums"))
        and isinstance(drum_groove.get("bars"), list)
        and len(drum_groove["bars"]) > 0
    )
    user_bar_map: dict[int, dict[str, Any]] = {}
    if use_user_sc:
        for row in drum_groove["bars"]:
            if isinstance(row, dict) and "bar" in row:
                user_bar_map[int(row["bar"])] = row

    low_cut = round(180.0 + (1.0 - filter_sweep_intensity) * 140.0, 2)
    mid_cut = round(1400.0 + (1.0 - filter_sweep_intensity) * 1200.0, 2)
    hi_cut = round(14000.0 + filter_sweep_intensity * 4500.0, 2)
    pad_wash = float(sub.get("pad_wash", 0.7))

    # Tight -10 dB sidechain ducking at default pump, smoothly scaled for user slider
    default_pump = max(0.05, float(sub.get("sidechain_default", 0.55)))
    if sidechain_pump <= 0.0:
        peak_duck = 0.0
    else:
        ratio = _clamp(sidechain_pump / default_pump, 0.25, 1.35)
        peak_duck = round(-10.0 * ratio, 3)

    for sec in sections:
        s0 = float(sec["start_beat"])
        s1 = float(sec["end_beat"])
        role = sec["role"]
        span = max(0.5, s1 - s0)

        if role == "intro":
            filt.extend([(s0, low_cut), (s1 - 0.05, mid_cut)])
            wash.extend([(s0, round(0.45 * pad_wash, 3)), (s1 - 0.05, round(0.35 * pad_wash, 3))])
            duck.extend([(s0, 0.0), (s1 - 0.05, 0.0)])
            wobble.append((s0, _wobble_lfo_hz(wobble_rate, target_bpm, 0)))
            riser.extend([(s0, 0.0), (s1 - 0.05, 0.0)])

        elif role == "verse":
            filt.extend([(s0, mid_cut), (s1 - 0.05, round(mid_cut * 1.15, 2))])
            wash.extend([(s0, round(0.28 * pad_wash, 3)), (s1 - 0.05, round(0.32 * pad_wash, 3))])
            duck.extend([(s0, round(-3.0 * sidechain_pump, 3)), (s1 - 0.05, round(-3.0 * sidechain_pump, 3))])
            wobble.append((s0, _wobble_lfo_hz(wobble_rate, target_bpm, 0)))
            riser.extend([(s0, 0.0), (s1 - 0.05, 0.0)])

        elif role == "buildup":
            # Smooth buildup sweep: 180 Hz -> 2400 Hz
            q1 = s0 + span * 0.25
            q2 = s0 + span * 0.50
            q3 = s0 + span * 0.75
            pre_cut = max(s0 + 0.05, s1 - 0.01)
            filt.extend([
                (s0, 180.0),
                (q1, 460.0),
                (q2, 980.0),
                (q3, 1680.0),
                (pre_cut, 2400.0),
            ])
            # Washout ramp: 0.05 -> 0.72 across buildup (hangs through 1-beat pre-drop vacuum!)
            wash.extend([
                (s0, 0.05),
                (q2, 0.32),
                (q3, 0.56),
                (pre_cut, 0.72),
            ])
            duck.extend([(s0, 0.0), (pre_cut, 0.0)])
            wobble.extend([
                (s0, _wobble_lfo_hz(wobble_rate, target_bpm, 0)),
                (q2, _wobble_lfo_hz(wobble_rate, target_bpm, 1)),
            ])
            if risers_impacts:
                riser.extend([(s0, 0.05), (q2, 0.52), (pre_cut, 1.0)])
            else:
                riser.extend([(s0, 0.0), (pre_cut, 0.0)])

        elif role == "drop":
            # Snap filter wide open & HARD-CUT reverb washout to 0.0 on Drop Beat 1!
            filt.extend([(s0, hi_cut), (s1 - 0.05, round(hi_cut * 0.94, 2))])
            wash.extend([
                (s0, 0.0),
                (min(s1 - 0.05, s0 + 4.0), round(0.08 * pad_wash, 3)),
                (s1 - 0.05, round(0.14 * pad_wash, 3)),
            ])
            riser.extend([(s0, 0.0), (s1 - 0.05, 0.0)])
            # Tight -10 dB sidechain ducking on drop kick & snare (or exact user kick/snare beats)
            snare_duck = round(peak_duck * 0.85, 3)
            for b in range(sec["start_bar"], sec["end_bar"]):
                bo = float(b * 4)
                rel = b - sec["start_bar"]
                wobble.append((bo, _wobble_lfo_hz(wobble_rate, target_bpm, rel)))
                # Syncopated mid-bar LFO rate switch on beat 2.5 for call-and-response motion
                wobble.append((bo + 2.5, _wobble_lfo_hz(wobble_rate, target_bpm, rel + 1)))
                if use_user_sc:
                    urow = user_bar_map.get(b) or {}
                    u_events: list[tuple[float, float]] = []
                    for kb in urow.get("kicks") or []:
                        kf = float(kb)
                        if 0.0 <= kf < 4.0:
                            u_events.append((bo + kf, peak_duck))
                    for sb in urow.get("snares") or []:
                        sf_v = float(sb)
                        if 0.0 <= sf_v < 4.0:
                            u_events.append((bo + sf_v, snare_duck))
                    u_events.sort(key=lambda x: x[0])
                    if u_events:
                        for idx_e, (ev_beat, ev_val) in enumerate(u_events):
                            next_b = u_events[idx_e + 1][0] if idx_e + 1 < len(u_events) else (bo + 4.0)
                            rel_t = min(ev_beat + 0.375, max(ev_beat + 0.05, next_b - 0.02))
                            duck.append((ev_beat, ev_val))
                            duck.append((rel_t, 0.0))
                        continue
                duck.extend([
                    (bo, peak_duck),
                    (bo + 0.375, 0.0),
                    (bo + 2.0, snare_duck),
                    (bo + 2.375, 0.0),
                ])

        elif role == "breakdown":
            filt.extend([(s0, round(mid_cut * 0.85, 2)), (s1 - 0.05, round(low_cut * 1.4, 2))])
            wash.extend([(s0, round(0.68 * pad_wash, 3)), (s1 - 0.05, round(0.58 * pad_wash, 3))])
            duck.extend([(s0, 0.0), (s1 - 0.05, 0.0)])
            wobble.append((s0, _wobble_lfo_hz(wobble_rate, target_bpm, 0)))
            riser.extend([(s0, 0.0), (s1 - 0.05, 0.0)])

        else:  # outro
            filt.extend([(s0, round(mid_cut * 0.8, 2)), (s1, low_cut)])
            wash.extend([(s0, round(0.55 * pad_wash, 3)), (s1, round(0.75 * pad_wash, 3))])
            duck.extend([(s0, 0.0), (s1, 0.0)])
            wobble.append((s0, _wobble_lfo_hz(wobble_rate, target_bpm, 0)))
            riser.extend([(s0, 0.0), (s1, 0.0)])

    # Ensure every curve terminates cleanly at total_beats
    for curve in (filt, wash, duck, wobble, riser):
        if not curve:
            curve.append((0.0, 0.0))
        if curve[-1][0] < total_beats:
            curve.append((total_beats, curve[-1][1]))

    return {
        "filter_cutoff_hz": _dedup_sorted_curve(filt),
        "reverb_wash_send": _dedup_sorted_curve(wash),
        "sidechain_duck_db": _dedup_sorted_curve(duck),
        "wobble_lfo_rate": _dedup_sorted_curve(wobble),
        "riser_gain": _dedup_sorted_curve(riser),
    }


def _device_recommendations(daw_target: str, sub: dict[str, Any]) -> dict[str, list[str]]:
    target = str(daw_target or "studio").strip().lower()
    if target in ("ableton", "live"):
        return {
            "Dubstep Drums": ["Drum Rack", "Compressor"],
            "Mono Sub-Bass": ["Operator", "Auto Filter", "Compressor"],
            "Melodic Wobble Bass": ["Wavetable", "Auto Filter", "Compressor"],
            "Atmospheric Pad": ["Wavetable", "Hybrid Reverb", "Auto Filter", "Compressor"],
            "Risers & FX": ["Wavetable", "Auto Filter", "Hybrid Reverb"],
        }
    return {
        "Dubstep Drums": ["Drum Rack · Dubstep Kit", "GATE-12"],
        "Mono Sub-Bass": ["Surge XT", "FILT-R", "GATE-12"],
        "Melodic Wobble Bass": ["Surge XT", "FILT-R", "GATE-12"],
        "Atmospheric Pad": ["Equator2", "ValhallaSupermassive", "FILT-R", "GATE-12"],
        "Risers & FX": ["Surge XT", "ValhallaSupermassive", "FILT-R"],
    }


_TRACK_PALETTE_ROLES: dict[str, list[str]] = {
    "Dubstep Drums": ["drums", "sidechain_fx", "color_fx"],
    "Mono Sub-Bass": ["sub_bass", "filter_fx", "sidechain_fx"],
    "Melodic Wobble Bass": ["mid_bass", "filter_fx", "sidechain_fx", "color_fx"],
    "Atmospheric Pad": ["chords_pad", "space_fx", "filter_fx", "sidechain_fx"],
    "Risers & FX": ["lead_arp", "space_fx", "filter_fx"],
}

_DEFAULT_TRACK_PRESET_HINTS: dict[str, dict[str, str]] = {
    "Dubstep Drums": {
        "role_guide": "Half-time kick beat 1 + syncopated ghost (1.5/3.25), layered snare beat 3, swung 16th hats",
    },
    "Mono Sub-Bass": {
        "role_guide": "Pure mono legato sub (35-95 Hz, <110 Hz crossover), 45 ms glide, silent on pre-drop vacuum",
    },
    "Melodic Wobble Bass": {
        "role_guide": "High-pass >110 Hz, stereo Reese/wobble call-and-response (beats 1 & 2.5), rest on pre-drop vacuum",
    },
    "Atmospheric Pad": {
        "role_guide": "Open spread 7th/9th/sus2 across 2-3 octaves, 10-20 ms strum, HPF >120 Hz, washout-to-hard-cut",
    },
    "Risers & FX": {
        "role_guide": "Ascending buildup pitch riser into 1-beat pre-drop vacuum, sub-impact on Drop Beat 1",
    },
}


def _resolve_track_devices_and_hints(
    daw_target: str,
    sub: dict[str, Any],
    palette_report: dict[str, Any],
) -> tuple[dict[str, list[str]], dict[str, dict[str, str]]]:
    """Map each track's `devices` and `preset_hints` from the user's best installed plugins."""
    defaults = _device_recommendations(daw_target, sub)
    selected_chain = palette_report.get("selected_chain")
    if not isinstance(selected_chain, dict):
        rec = palette_report.get("recommendation")
        selected_chain = rec.get("selected_chain", {}) if isinstance(rec, dict) else {}

    devices_map: dict[str, list[str]] = {}
    hints_map: dict[str, dict[str, str]] = {}

    for track_name, default_devs in defaults.items():
        chain_roles = _TRACK_PALETTE_ROLES.get(track_name, [])
        picked: list[str] = []
        hints: dict[str, str] = dict(_DEFAULT_TRACK_PRESET_HINTS.get(track_name, {}))

        # 1. Prioritize best installed plugins selected by daw_palette for this track's roles
        for role_key in chain_roles:
            entry = selected_chain.get(role_key)
            if not isinstance(entry, dict):
                continue
            pname = str(entry.get("plugin") or "").strip()
            if pname and pname not in picked:
                picked.append(pname)
            phint = str(entry.get("preset_hint") or entry.get("why") or "").strip()
            if pname and phint:
                hints[pname] = phint

        # 2. Ensure baseline DAW-appropriate chain items are included without duplicates
        for dname in default_devs:
            if dname not in picked:
                picked.append(dname)

        devices_map[track_name] = picked
        hints_map[track_name] = hints

    return devices_map, hints_map


def _build_audio_accompaniment_plan(
    engine_mode: str,
    palette: dict[str, Any],
    sub: dict[str, Any],
    root_name: str,
    scale_name: str,
    target_bpm: float,
    risers_impacts: bool,
) -> dict[str, Any]:
    if engine_mode == "daw_native":
        return {
            "requested_mode": "daw_native",
            "active_model": None,
            "ready_models": palette["ready_models"],
            "fallback_to_daw_native": False,
            "highpass_hz": 120,
            "assets": [],
            "note": "Pure DAW-native editable MIDI + synth/FX chain.",
        }

    models_by_id = {m["id"]: m for m in palette["ai_models"]}
    if engine_mode == "hybrid":
        preferred = ["tangoflux", "stable_audio_open", "ace_step_1_5"]
    else:
        preferred = ["ace_step_1_5", "stable_audio_open", "tangoflux"]

    active = next((models_by_id[mid] for mid in preferred if models_by_id.get(mid, {}).get("ready")), None)
    fallback = active is None

    assets: list[dict[str, Any]] = []
    if engine_mode == "hybrid":
        if risers_impacts:
            assets.append({
                "kind": "riser_impact_fx",
                "model": active["name"] if active else "TangoFlux",
                "prompt": f"{sub['label']} buildup riser and sub-impact FX at {target_bpm:.0f} BPM",
                "highpass_hz": 120,
                "status": "ready_to_render" if not fallback else "fallback_daw_native",
            })
        assets.append({
            "kind": "atmospheric_texture",
            "model": active["name"] if active else "Stable Audio Open",
            "prompt": f"Lush atmospheric pad texture in {root_name} {scale_name} at {target_bpm:.0f} BPM",
            "highpass_hz": 120,
            "status": "ready_to_render" if not fallback else "fallback_daw_native",
        })
    else:  # audio_accompaniment
        assets.append({
            "kind": "ai_accompaniment_stem",
            "model": active["name"] if active else "ACE-Step 1.5",
            "prompt": (
                f"{sub['label']} accompaniment stem in {root_name} {scale_name} "
                f"at {target_bpm:.0f} BPM, half-time feel, high-passed above 120 Hz for clean mono sub"
            ),
            "highpass_hz": 120,
            "status": "ready_to_render" if not fallback else "fallback_daw_native",
        })

    if fallback:
        note = (
            f"No local AI weights found for {engine_mode} mode in {palette['models_dir']} "
            "— fell back cleanly to DAW-native MIDI + synth/FX tracks (120 Hz high-pass reserved for AI stems)."
        )
    else:
        note = (
            f"Prepared {engine_mode} plan using local {active['name']} weights "
            "(all AI accompaniment/bass assets high-passed at 120 Hz to protect mono sub-bass)."
        )

    return {
        "requested_mode": engine_mode,
        "active_model": active["name"] if active else None,
        "ready_models": palette["ready_models"],
        "fallback_to_daw_native": fallback,
        "highpass_hz": 120,
        "assets": assets,
        "note": note,
    }


def _apply_mpe_to_tracks(tracks: list[dict[str, Any]], sections: list[dict[str, Any]]) -> None:
    """Attach MPE Lower-Zone member channels (2..16) and per-note Equator2 expression curves.

    Applies to expressive melodic/bass/FX tracks (Atmospheric Pad, Melodic Wobble Bass, Risers & FX).
    Keeps Drums (ch 10) and Mono Sub-Bass (ch 1, strict mono) non-MPE.
    """
    mpe_roles = {"pad", "wobble_bass", "fx"}
    for tr in tracks:
        role = str(tr.get("role") or "")
        if role not in mpe_roles:
            continue
        notes = tr.get("notes") or []
        if not notes:
            continue
        tr["mpe"] = {
            "enabled": True,
            "zone": "lower",
            "members": 15,
            "member_bend_range": 48,
            "global_bend_range": 2,
            "target_synth": "Equator2",
        }
        # Round-robin MPE Lower-Zone member channels 2..16 (15 independent voices)
        ch_end: dict[int, float] = {ch: -1.0 for ch in range(2, 17)}
        rr = 0
        for idx, note in enumerate(notes):
            start = float(note.get("start", 0.0))
            dur = max(0.0625, float(note.get("dur", 0.5)))
            # Pick a free member channel (released before this note starts), else least-recently-used
            chosen = None
            for offset in range(15):
                cand = 2 + ((rr + offset) % 15)
                if ch_end[cand] <= start + 1e-4:
                    chosen = cand
                    rr = (rr + offset + 1) % 15
                    break
            if chosen is None:
                chosen = min(ch_end, key=lambda c: ch_end[c])
            ch_end[chosen] = start + dur
            note["channel"] = chosen

            if role == "pad":
                # Expressive atmospheric Equator2 chord bloom: subtle voice detune + CC74 timbre + pressure swell
                drift = round(((idx % 3) - 1) * 0.08, 3)
                note["mpe"] = {
                    "bend": [{"t": 0.0, "v": 0.0}, {"t": 0.5, "v": drift}, {"t": 1.0, "v": 0.0}],
                    "slide": [{"t": 0.0, "v": 34}, {"t": 0.6, "v": 98}, {"t": 1.0, "v": 62}],
                    "pressure": [{"t": 0.0, "v": 22}, {"t": 0.45, "v": 106}, {"t": 1.0, "v": 40}],
                }
            elif role == "wobble_bass":
                # Dubstep MPE bass slide: -2 st pitch glide into note + CC74 wobble morph + pressure pump
                note["mpe"] = {
                    "bend": [{"t": 0.0, "v": -2.0}, {"t": 0.15, "v": 0.0}, {"t": 0.85, "v": 0.0}, {"t": 1.0, "v": -0.5}],
                    "slide": [{"t": 0.0, "v": 24}, {"t": 0.25, "v": 118}, {"t": 0.5, "v": 36}, {"t": 0.75, "v": 112}, {"t": 1.0, "v": 28}],
                    "pressure": [{"t": 0.0, "v": 45}, {"t": 0.35, "v": 122}, {"t": 1.0, "v": 32}],
                }
            else:  # fx / risers
                # Continuous +12 st upward MPE riser bend + full CC74 brightness & pressure sweep
                note["mpe"] = {
                    "bend": [{"t": 0.0, "v": 0.0}, {"t": 0.5, "v": 5.0}, {"t": 1.0, "v": 12.0}],
                    "slide": [{"t": 0.0, "v": 12}, {"t": 1.0, "v": 127}],
                    "pressure": [{"t": 0.0, "v": 16}, {"t": 1.0, "v": 127}],
                }


def _attach_track_options(
    tracks: list[dict[str, Any]],
    palette_report: dict[str, Any] | None,
    grouped_alternatives: bool,
) -> None:
    """Attach ranked synth/plugin options per component so each can become a foldable Group Track.

    Option 0 is selected/unmuted by default (best installed plugin for that role);
    options 1..2 are muted alternatives so the producer can A/B synths with one click.
    """
    installed_names: list[str] = []
    if isinstance(palette_report, dict):
        for bucket in ("licensed_installed", "free_installed"):
            for item in palette_report.get(bucket) or []:
                nm = item.get("name") if isinstance(item, dict) else str(item)
                if nm and nm not in installed_names:
                    installed_names.append(nm)

    def _pick_options(preferred: list[str], limit: int = 3) -> list[dict[str, Any]]:
        chosen: list[str] = []
        low_inst = {n.lower(): n for n in installed_names}
        for p in preferred:
            pl = p.lower()
            if pl.startswith("gen:kit:"):
                if p not in chosen:
                    chosen.append(p)
                continue
            for lk, orig in low_inst.items():
                if pl in lk or lk in pl:
                    if orig not in chosen:
                        chosen.append(orig)
                    break
            if len(chosen) >= limit:
                break
        if not chosen:
            chosen = preferred[:1]
        max_n = limit if grouped_alternatives else 1
        out = []
        for idx, name in enumerate(chosen[:max_n]):
            label = name.replace("gen:kit:", "").title() + " Kit" if name.startswith("gen:kit:") else name
            out.append({
                "index": idx,
                "instrument": name,
                "label": label,
                "selected": idx == 0,
                "muted": idx > 0,
            })
        return out

    # Put instant-sound synths (Vital, Surge XT, OB-Xd, Six Sines, Dexed) FIRST so Option 0 (ACTIVE)
    # always plays immediately out of the box; Equator2 sits right underneath as a muted MPE alternative
    # (freshly inserted Equator2 VST3 instances stay silent until a preset is picked in its UI).
    role_prefs = {
        "drums": ["gen:kit:dub", "ROLI Studio Drums", "gen:kit:punchy", "Bloom Drum Percussion", "gen:kit:clean"],
        "sub_bass": ["Vital", "Surge XT", "Six Sines", "OB-Xd", "Dexed"],
        "wobble_bass": ["Vital", "Surge XT", "OB-Xd", "Dexed", "Equator2", "Six Sines"],
        "pad": ["Vital", "Surge XT", "OB-Xd", "Equator2", "Dexed"],
        "fx": ["Vital", "Surge XT", "OB-Xd", "Equator2", "Dexed"],
    }
    for tr in tracks:
        role = str(tr.get("role") or "pad")
        prefs = role_prefs.get(role, ["Vital", "Surge XT", "OB-Xd", "Equator2", "Dexed"])
        opts = _pick_options(prefs, limit=5 if grouped_alternatives else 1)
        tr["group_name"] = f"AI · {tr.get('name', 'Track')}"
        tr["options"] = opts


def _normalize_techniques(raw: Any, genre_id: str) -> list[str]:
    valid = _get_technique_ids()
    if raw is None:
        return list(DEFAULT_SAMPLE_FLIP_TECHNIQUES) if genre_id == "sample_flip" else []
    out: list[str] = []
    if isinstance(raw, dict):
        for k, v in raw.items():
            kid = str(k).strip().lower()
            if bool(v) and kid in valid and kid not in out:
                out.append(kid)
    elif isinstance(raw, (list, tuple, set)):
        for item in raw:
            kid = str(item).strip().lower()
            if kid in valid and kid not in out:
                out.append(kid)
    return out


def _normalize_instrument_actions(raw: Any, keep_vocal_harmonies: bool = True) -> dict[str, str]:
    defaults = {r["id"]: r["default"] for r in INSTRUMENT_ROLES}
    if not isinstance(raw, dict):
        return defaults
    out = dict(defaults)
    for k, v in raw.items():
        role = str(k).strip().lower()
        act = str(v).strip().lower()
        if role in out and act in INSTRUMENT_ACTION_VALUES:
            out[role] = act
    if keep_vocal_harmonies and out.get("vocals") == "mute":
        # Respect explicit mute only if user specifically muted vocals
        pass
    return out


def _resize_bar_list(items: list[Any] | None, target_len: int) -> list[Any]:
    if not isinstance(items, list) or not items or target_len <= 0:
        return list(items or [])
    if len(items) == target_len:
        return list(items)
    if len(items) > target_len:
        return list(items[:target_len])
    out = list(items)
    while len(out) < target_len:
        out.append(items[len(out) % len(items)])
    return out


def _apply_structure_and_length(
    sections: list[dict[str, Any]],
    bars: int,
    structure_mode: str,
    length_mode: str,
    add_buildups: bool,
    add_breakdowns: bool,
) -> tuple[list[dict[str, Any]], int]:
    """Adjust arrangement sections & total bar count according to Remix Mode options."""
    base_bars = max(4, int(bars))
    if length_mode == "shorter":
        target_bars = max(8, int(round((base_bars * 0.68) / 4.0)) * 4)
        if target_bars >= base_bars and base_bars >= 12:
            target_bars = max(8, base_bars - 4)
    elif length_mode == "longer":
        target_bars = min(256, max(base_bars + 4, int(round((base_bars * 1.35) / 4.0)) * 4))
    else:
        target_bars = base_bars

    # Fast-path exact preservation when nothing changes structure/length/dynamics
    if structure_mode == "keep_structure" and target_bars == base_bars and add_buildups and add_breakdowns:
        return [dict(s) for s in sections], target_bars

    def _finalize(specs: list[tuple[str, str, int, float]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        cur = 1
        for name, role, length, energy in specs:
            if cur > target_bars:
                break
            eb = min(target_bars, cur + max(1, int(length)) - 1)
            r = role
            if not add_buildups and r == "buildup":
                r = "groove"
                name = name.replace("Buildup", "Groove").replace("Build", "Groove")
            if not add_breakdowns and r == "breakdown":
                r = "drop"
                name = name.replace("Breakdown", "Drop")
            n_b = eb - cur + 1
            out.append({
                "name": name,
                "role": r,
                "start_bar": cur,
                "end_bar": eb,
                "bars": n_b,
                "start_beat": (cur - 1) * 4,
                "end_beat": eb * 4,
                "energy": round(float(energy), 2),
            })
            cur = eb + 1
        if out and out[-1]["end_bar"] < target_bars:
            out[-1]["end_bar"] = target_bars
            out[-1]["bars"] = out[-1]["end_bar"] - out[-1]["start_bar"] + 1
            out[-1]["end_beat"] = target_bars * 4
        return out

    if structure_mode == "keep_structure":
        # Proportionally scale existing section spans to target_bars while honoring section order
        src = [s for s in (sections or []) if isinstance(s, dict)] or [
            {"name": "Main", "role": "drop", "bars": base_bars, "energy": 0.8}
        ]
        total_src = max(1, sum(max(1, _soft_int(s.get("bars"), 4) or 4) for s in src))
        specs: list[tuple[str, str, int, float]] = []
        used = 0
        for idx, s in enumerate(src):
            rem_secs = len(src) - idx - 1
            if rem_secs == 0:
                nb = max(1, target_bars - used)
            else:
                share = max(1, _soft_int(s.get("bars"), 4) or 4) / total_src
                nb = max(2, int(round((target_bars * share) / 2.0)) * 2)
                nb = min(nb, max(1, target_bars - used - rem_secs * 2))
            used += nb
            specs.append((
                str(s.get("name") or f"Section {idx + 1}"),
                str(s.get("role") or "groove"),
                nb,
                _soft_float(s.get("energy"), 0.72) or 0.72,
            ))
        return _finalize(specs), target_bars

    if structure_mode == "club_extended":
        # Wrap with 8-bar DJ intro and 8-bar DJ outro (scaled down for very short songs)
        dj_edge = 8 if target_bars >= 32 else max(4, target_bars // 4)
        mid = max(4, target_bars - 2 * dj_edge)
        b1 = max(2, min(4, mid // 6))
        d1 = max(4, (mid - b1 * 2) // 2)
        brk = max(2, min(8, mid - b1 * 2 - d1))
        d2 = max(4, mid - b1 * 2 - d1 - brk)
        specs = [
            ("DJ Intro", "intro", dj_edge, 0.35),
            ("Buildup 1", "buildup", b1, 0.68),
            ("Main Drop 1", "drop", d1, 0.94),
            ("Breakdown", "breakdown", brk, 0.32),
            ("Buildup 2", "buildup", b1, 0.76),
            ("Final Drop", "drop", d2, 0.98),
            ("DJ Outro", "outro", dj_edge, 0.30),
        ]
        return _finalize(specs), target_bars

    # "rearrange_structure": energetic breakdown/buildup/drop remix arc
    if target_bars <= 12:
        specs = [
            ("Intro Flip", "intro", max(2, target_bars // 4), 0.40),
            ("Buildup", "buildup", max(2, target_bars // 4), 0.72),
            ("Main Drop", "drop", max(4, target_bars - 2 * max(2, target_bars // 4)), 0.95),
        ]
    else:
        u = max(4, (target_bars // 8) // 2 * 2 or 4)
        intro = min(u, max(4, target_bars // 8))
        b1 = min(4, max(2, target_bars // 12))
        d1 = max(4, int(round(target_bars * 0.25 / 4.0)) * 4)
        brk = max(4, int(round(target_bars * 0.16 / 4.0)) * 4)
        b2 = min(4, max(2, target_bars // 12))
        outro = max(4, min(8, target_bars // 8))
        d2 = max(4, target_bars - (intro + b1 + d1 + brk + b2 + outro))
        specs = [
            ("Sample Intro", "intro", intro, 0.38),
            ("Riser Buildup", "buildup", b1, 0.70),
            ("Breakbeat Drop 1", "drop", d1, 0.92),
            ("Half-Time Breakdown", "breakdown", brk, 0.34),
            ("Ratchet Buildup", "buildup", b2, 0.78),
            ("Climax Drop 2", "drop", d2, 0.98),
            ("Reverse Swell Outro", "outro", outro, 0.28),
        ]
    return _finalize(specs), target_bars


def _build_play_along_dropout_plan(
    sections: list[dict[str, Any]],
    add_buildups: bool = True,
    add_breakdowns: bool = True,
    breakdown_style: str = "warm_pad_bridge",
) -> list[dict[str, Any]]:
    """Build strategic carve windows for 'Keep Existing Structure (Play-Along)' mode.

    Keeps the original song's vocals, harmonies, and chord/pad backing support intact (never
    stripping breakdowns to naked bare-acapella silence) while gently opening space at
    breakdowns and turnarounds so transitions pop.
    """
    if not sections:
        return []
    windows: list[dict[str, Any]] = []
    for idx, sec in enumerate(sections):
        if not isinstance(sec, dict):
            continue
        sb = max(1, _soft_int(sec.get("start_bar"), 1) or 1)
        eb = max(sb, _soft_int(sec.get("end_bar"), sb) or sb)
        n_bars = eb - sb + 1
        role = str(sec.get("role") or "groove").lower()
        name = str(sec.get("name") or f"Section {idx + 1}")
        if add_breakdowns and role in ("breakdown", "bridge") and n_bars >= 4:
            # Gentle pocket carve only — never drop backing tracks to bare-acapella silence
            if breakdown_style == "halftime_pocket":
                gain_db, roles_t = -4.0, ["drums"]
            elif breakdown_style == "arp_drift":
                gain_db, roles_t = -5.0, ["drums", "bass"]
            else:
                gain_db, roles_t = -5.5, ["drums", "bass"]
            windows.append({
                "kind": "breakdown_carve",
                "breakdown_style": breakdown_style,
                "section": name,
                "start_bar": sb,
                "end_bar": eb,
                "gain_db": gain_db,
                "target_roles": roles_t,
                "reason": "Open gentle pocket for vocals & harmonies while keeping warm harmonic pad/arp support.",
            })
        elif add_buildups and role == "buildup" and n_bars >= 2:
            windows.append({
                "kind": "pre_drop_dead_stop",
                "section": name,
                "start_bar": eb,
                "end_bar": eb,
                "start_beat_in_bar": 2.0,
                "duration_beats": 2.0,
                "gain_db": -24.0,
                "target_roles": ["drums", "bass", "original_band"],
                "reason": "2-beat dead stop before the drop so the chorus/climax hits hard.",
            })
        elif add_buildups and idx + 1 < len(sections):
            nxt_role = str(sections[idx + 1].get("role") or "").lower()
            if nxt_role in ("drop", "chorus") and n_bars >= 4:
                windows.append({
                    "kind": "turnaround_lift",
                    "section": name,
                    "start_bar": eb,
                    "end_bar": eb,
                    "start_beat_in_bar": 2.0,
                    "duration_beats": 2.0,
                    "gain_db": -14.0,
                    "target_roles": ["drums"],
                    "reason": "Brief turnaround lift allowing reverse swells to lead into the chorus.",
                })
    return windows


def _half_bar_tone_sets(
    half_bar_chords: list[dict[str, Any]] | None,
    bar_chords: list[dict[str, Any]] | None,
) -> list[set[int]]:
    """The chord tones (pitch classes) of every half bar: from the half-bar chords, else each bar's chord twice."""
    rows: list[dict[str, Any]] = []
    if isinstance(half_bar_chords, list) and half_bar_chords:
        rows = [r if isinstance(r, dict) else {} for r in half_bar_chords]
    elif isinstance(bar_chords, list) and bar_chords:
        for r in bar_chords:
            rows.extend([r if isinstance(r, dict) else {}] * 2)
    out: list[set[int]] = []
    for r in rows:
        tones = r.get("tones") if str(r.get("quality") or "").lower() != "rest" else None
        out.append({_soft_int(t, 0) % 12 for t in tones} if isinstance(tones, (list, tuple)) else set())
    return out


def _note_in_chord_tones(note: dict[str, Any], pc: int, half_tones: list[set[int]]) -> bool:
    """True when `pc` is a chord tone in every half bar the note sounds in (2 beats a half bar)."""
    st = max(0.0, _soft_float(note.get("start"), 0.0))
    end = st + max(0.0, _soft_float(note.get("dur"), 0.0))
    first = int(st // 2.0)
    last = max(first, int(math.ceil(end / 2.0 - 1e-6)) - 1)
    if first >= len(half_tones):
        return False
    return all(pc in half_tones[h] for h in range(first, min(last, len(half_tones) - 1) + 1))


START_GENRE = ("sample_flip", "psych_breakbeat")          # made of the song's own audio: what a remix is when no style is named
_STYLE_PARTS = ("pads", "fx_risers")                      # what a style somebody asked for by name brings with it
_BASS_PARTS = ("sub_bass", "synth_bass")


def _start_settings(project: Any = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(the settings a remix starts from, what moved them): the app's starting taste (store/human_first), then what the
    person taught the app and chose before. A memory that can't be read never stops a remix: then it is the table alone."""
    from hypnomix.store import human_first as HF
    try:
        out = HF.settings()
        from hypnomix.app import guidance as GD
        moved = GD.remix_moves(project if isinstance(project, str) else None)
    except Exception:
        out, moved = HF.settings(all_on=True), []
    import copy
    said = []
    for m in moved:
        before = copy.deepcopy(out)
        _lay_over(out, m["sets"])
        if out != before:                                 # an answer that is what the app does anyway needs no line
            said.append(m)
    return out, said


def _lay_over(out: dict[str, Any], sets: dict[str, Any]) -> None:
    for k, v in sets.items():
        if k == "allow":                                  # parts to let in, beside those that already are
            out["allowed_new_instruments"] += [x for x in v if x not in out["allowed_new_instruments"]]
        elif k == "without":
            out["allowed_new_instruments"] = [x for x in out["allowed_new_instruments"] if x not in v]
            out["techniques"] = [x for x in out["techniques"] if x not in v]
        elif isinstance(v, dict):
            out[k] = dict(out.get(k) or {}, **v)
        else:
            out[k] = v


def remix_start(project: Any = None) -> dict[str, Any]:
    """What Remix Mode opens with: every setting it starts from, and one line for each that is the person's own."""
    settings, moved = _start_settings(project)
    news = ""
    try:
        from hypnomix.app import guidance as GD
        news = GD.news()
    except Exception:
        pass
    return {"settings": settings, "yours": [m["text"] for m in moved], "news": news}


def _with_start(body: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The request with everything it does not say filled in from the start. What it does say always wins."""
    from hypnomix.session import dubstep_synth_styles as DSS

    start, moved = _start_settings(body.get("project_name"))
    out = dict(body)
    dub_spec = DSS.get_dubstep_style(body.get("dubstep_style"))
    raw_genre = str(body.get("genre") or "").strip()
    if not raw_genre:
        if dub_spec is not None:
            out["genre"] = "dubstep"
            out["substyle"] = body.get("substyle") or "melodic_chill"
            raw_genre = "dubstep"
        else:
            out["genre"], sub = START_GENRE
            out["substyle"] = body.get("substyle") or sub
    asked = {str(k).lower(): str(v).lower() for k, v in body["instrument_actions"].items()} \
        if isinstance(body.get("instrument_actions"), dict) else {}
    kept = body.get("keep_stems") if isinstance(body.get("keep_stems"), dict) else {}
    for role in ("bass", "drums"):                        # the older way of asking for the same thing
        if role not in asked and kept.get(role) is False:
            asked[role] = "replace"
    if dub_spec is not None:
        if dub_spec.category == DSS.CATEGORY_BASS_ONLY:
            # Human-first: bass only, keep user's own drums unless explicitly overridden
            if "drums" not in asked:
                asked["drums"] = "keep"
            if "bass" not in asked:
                asked["bass"] = "layer_overdub"
        else:
            # Explicit opt-in whole new drop: built-in half-time drums + HypnoBass + stacked riser
            if "drums" not in asked:
                asked["drums"] = "replace"
            if "bass" not in asked:
                asked["bass"] = "replace"
    actions = dict(start["instrument_actions"], **asked)
    out["instrument_actions"] = actions
    gone = ("replace", "replace_midi", "mute")
    out["keep_stems"] = dict({"vocals": actions["vocals"] not in gone, "other": True, "bass": actions["bass"] not in gone,
                              "drums": actions["drums"] not in gone}, **kept)
    if not isinstance(body.get("allowed_new_instruments"), list):
        allowed = list(start["allowed_new_instruments"])
        if dub_spec is not None:
            if dub_spec.category == DSS.CATEGORY_BASS_ONLY:
                allowed = [x for x in allowed if x != "drums"]
                allowed += [x for x in _BASS_PARTS if x not in allowed]
            else:
                for x in ("drums", "sub_bass", "synth_bass", "fx_risers"):
                    if x not in allowed:
                        allowed.append(x)
        else:
            if raw_genre and raw_genre.lower() not in ("sample_flip", "organic_indie"):
                allowed += [x for x in _STYLE_PARTS if x not in allowed]
            if actions["bass"] not in ("keep", "mute"):
                allowed += [x for x in _BASS_PARTS if x not in allowed]
        out["allowed_new_instruments"] = allowed
    if body.get("techniques") is None and str(out["genre"]).strip().lower() == "sample_flip":
        out["techniques"] = start["techniques"]
    for k in ("structure_mode", "selective_fx", "fx_sparsity", "drum_groove_mode", "humanized_pitch_timing", "companion_balance",
              "placement_mode", "follow_players", "level_rule", "use_separated_stems"):
        if body.get(k) is None:
            out[k] = start[k]
    if body.get("follow_players") is None and out.get("drum_groove_mode") == "ai_sets_groove":
        out["follow_players"] = False
    return out, moved


def build_remix(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """The remix plan. What the request leaves open starts from the app's starting taste, the person's lessons and their
    earlier answers; `plan["start"]` says so in three plain lines, and names each one that was used."""
    asked = body if isinstance(body, dict) else {}
    full, moved = _with_start(asked)
    plan = _build_remix_plan(full)
    plan["follow_players"] = bool(full["follow_players"])
    plan["level_rule"] = str(full["level_rule"])
    plan["use_separated_stems"] = bool(full["use_separated_stems"])
    parts = asked.get("song_parts")
    has = {str(x).strip().lower() for x in parts} & set(_PART_WORDS) if isinstance(parts, list) else None
    yours = [m for m in moved if _in_plan(plan, m["sets"])]
    plan["start"] = {"says": _plan_says(plan, has or None), "yours": [m["text"] for m in yours]}
    if plan.get("daw_target") == "ableton":       # notes and automation only: there is no fader to start anywhere
        return plan
    try:
        from hypnomix.store import taste_memory as TM
        if not (TM.events_path().exists() or TM.state_path().exists()):          # nothing learned yet
            return plan
        from hypnomix.app import chat as CH, taste_signals as SIG
        project = asked.get("project_name")
        faders, why = SIG.remix_start(project if isinstance(project, str) else CH._current_project_name())
    except Exception:                             # a memory that can't be read never stops a remix
        return plan
    if faders:
        here = {t.get("role") for t in plan.get("tracks") or []}
        plan["taste"] = {"fader_db": faders, "why": why, "notes": [{"key": w["key"], "text": w["text"]} for w in why if here & set(w["roles"])]}
        said = {n["key"] for n in plan["taste"]["notes"]}
        plan["start"]["yours"] = [m["text"] for m in yours if m["key"] not in said]          # each lesson is named once
    return plan


def _in_plan(plan: dict[str, Any], sets: dict[str, Any]) -> bool:
    """Whether this plan really does what a lesson or an earlier answer asks for: only then it is named."""
    for k, v in sets.items():
        if k == "allow":
            if not set(v) <= set(plan.get("allowed_new_instruments") or []):
                return False
        elif k == "without":
            if set(v) & {*(plan.get("allowed_new_instruments") or []), *(plan.get("techniques") or [])}:
                return False
        elif isinstance(v, dict):
            if any((plan.get(k) or {}).get(a) != b for a, b in v.items()):
                return False
        elif plan.get(k) != v:
            return False
    return True


_PART_WORDS = {"vocals": "voice", "guitars": "guitar", "strings": "strings", "keys_pads": "keys", "bass": "bass", "drums": "drums"}


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def _plan_says(plan: dict[str, Any], has: set[str] | None = None) -> list[str]:
    """The plan in three plain lines, read from the finished plan, so they can't promise what it does not do.
    has: the parts the song is known to have; None when nobody said, and then none is named."""
    acts = {r: a for r, a in plan["instrument_actions"].items() if has is None or r in has}
    out = [w for r, w in _PART_WORDS.items() if acts.get(r) in ("replace", "replace_midi")]
    off = [w for r, w in _PART_WORDS.items() if acts.get(r) == "mute"]
    if not out and not off:
        first = "Your song stays as it is: every part of it is kept and heard"
    else:
        first = "Your song stays, but " + _and([f"your {_and(x)} {how}" for x, how in ((out, "are replaced" if len(out) > 1 or out == ["drums"] else "is replaced"),
                                                                                      (off, "are left out" if len(off) > 1 or off == ["drums"] else "is left out")) if x])
    first += "." if plan["structure_mode"] == "keep_structure" else ", and its sections are put in a new order."
    live = {t["role"] for t in plan["tracks"] if not t.get("muted_by_default")}
    new = []
    if "drums" in live:
        light = acts.get("drums") == "layer_overdub" and plan["drum_groove"].get("has_user_drums")
        follows = plan.get("played_beats") is not None
        new.append(("a light beat" if light else "a new beat") + (" that follows " + ("your drummer" if light else "your playing") if follows else ""))
    if live & {"sub_bass", "wobble_bass"}:
        new.append("a new bass")
    techs = set(plan["techniques"])
    own = [w for w, r, ts in (("guitar", "guitars", {"reverse_guitar_swells", "guitar_chops", "beat_shifted_layers"}),
                              ("keys", "keys_pads", {"reverse_pad_swells"}), ("strings", "strings", {"strings_violin_loops"}),
                              ("voice", "vocals", {"vocal_chops"})) if techs & ts and acts.get(r) != "mute"]
    if has is not None:
        own = [w for w in own if w in {_PART_WORDS[r] for r in has if r in _PART_WORDS}]
        if own:
            new.append("pieces of your own " + _and(own))
    elif own:
        new.append("pieces of your own recording")
    if "pad" in live:
        new.append("a soft pad")
    level = ", level with your parts or a little under them" if plan["level_rule"] == "beside" else ""
    second = f"New around it: {_and(new)}{level}." if new else "Nothing new is added yet: choose a layer below."
    third = [] if live & {"sub_bass", "wobble_bass"} else ["No second bass"]
    if plan["fx_sparsity"] == "subtle":
        third.append("few effects" if third else "Few effects")
    where = "The original stays in its place, one click away." if plan["placement_mode"] == "append_after" else \
        "The new layers are tracks of their own: mute them and you hear the original."
    return [first, second, (_and(third) + ". " if third else "") + where]


def played_beats(groove: Any, bars: int, onsets: Any = None) -> list[float] | None:
    """Where the players really put each beat of the song: one position per beat (and one past the end), in beats of the
    session's steady tempo. None when there is nothing to follow. THE one place new parts take their timing from, so a
    better tempo map only has to replace the inside of this function.

    It walks from beat to beat through the drummer's own hits: each beat is looked for where the last ones say it should
    be, and moves to the hit that is there. A beat nobody played keeps the pace of the beats around it. Without a drummer
    it walks through `onsets`, the notes of another part, and only trusts them when most beats have one."""
    rows = groove.get("bars") if isinstance(groove, dict) and groove.get("has_user_drums") else None
    hits: list[tuple[float, float]] = []
    for row in rows or []:
        if isinstance(row, dict):
            base = 4.0 * _soft_int(row.get("bar"), 0)
            for key, weight in (("kicks", 1.0), ("snares", 1.0), ("hats", 0.6)):
                hits += [(base + _soft_float(x, 0.0), weight) for x in row.get(key) or []]
    drummer = bool(hits)
    if not drummer:
        hits = [(float(x), 1.0) for x in (onsets if onsets is not None else [])]
    hits.sort()
    if len(hits) < 8:
        return None
    pace, at, out, i0, found = 1.0, -1.0, [], 0, 0
    for beat in range(4 * int(bars) + 1):
        want = at + pace
        while i0 < len(hits) and hits[i0][0] < want - 0.23:
            i0 += 1
        best, miss = None, 0.0
        for x, w in hits[i0:i0 + 12]:
            if x > want + 0.23:
                break
            score = w * (1.0 - abs(x - want) / 0.23)
            if best is None or score > best:
                best, miss = score, x - want
        at = max(want + (miss if best is not None else 0.0), (out[-1] + 0.5) if out else 0.0)
        if best is not None:
            found += 1
            if beat:
                pace = min(1.12, max(0.88, pace + 0.12 * miss))
        out.append(round(at, 4))
    return out if drummer or found >= 0.7 * min(len(out), 1 + hits[-1][0]) else None


def _part_onsets(body: dict[str, Any], bpm: float) -> list[float]:
    """Where the notes of the first of the song's other parts begin, in beats: what there is to follow without a drummer."""
    for src in _normalize_audio_sources(body.get("harmonic_paths"))[:1]:
        try:
            import librosa
            y, _ = _load_and_sum_audio([src], sr=22050, max_tracks=1)
            if y is None or len(y) < 4096:
                return []
            env = librosa.onset.onset_strength(y=y, sr=22050, hop_length=256)
            at = librosa.onset.onset_detect(onset_envelope=env, sr=22050, hop_length=256, units="frames")
            return [max(0.0, (float(f) - 1.0) * 256 / 22050) * bpm / 60.0 for f in at]
        except Exception:                                 # no timing to follow is not a reason to stop
            return []
    return []


def _to_song_beats(groove: dict[str, Any], played: list[float], bars: int) -> dict[str, Any]:
    """The drummer's hits counted in their own beats, so bar 40 of the pattern is bar 40 of the song however far they drifted."""
    rows = [{"bar": b, "kicks": [], "snares": [], "hats": []} for b in range(bars)]
    for row in groove["bars"]:
        for key in ("kicks", "snares", "hats"):
            for x in row.get(key) or []:
                beat = _interp(4.0 * _soft_int(row.get("bar"), 0) + _soft_float(x, 0.0), played, None)
                b = int((beat + 0.02) // 4.0)
                if 0 <= b < bars:
                    rows[b][key].append(round(max(0.0, beat - 4.0 * b), 4))
    return dict(groove, bars=rows)


def _interp(x: float, played: list[float], back: Any = True) -> float:
    """back=True: song beat -> where it was played. back=None: the other way round. Past the ends the pace goes on."""
    import bisect
    if back:
        i = max(0, min(len(played) - 2, int(x)))
        return played[i] + (x - i) * (played[i + 1] - played[i])
    i = max(0, min(len(played) - 2, bisect.bisect_right(played, x) - 1))
    return i + (x - played[i]) / max(1e-6, played[i + 1] - played[i])


def _ride_players(notes: list[dict[str, Any]], played: list[float]) -> None:
    """Move every note from the counted beat to where the players put that beat. Lengths stretch with it."""
    end = 4.0 * (len(played) // 4)
    for n in notes:
        a, b = _interp(float(n["start"]), played), _interp(float(n["start"]) + float(n["dur"]), played)
        n["start"] = round(max(0.0, min(end - 0.125, a)), 4)
        n["dur"] = round(max(0.05, min(b, end) - n["start"]), 4)


_KICKS, _SNARES = (35, 36), (38, 39, 40)


def _light_beat(notes: list[dict[str, Any]], sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A beat that plays along with a drummer instead of over them: hats and small percussion stay; kick and snare only lean
    on theirs, softly, in the loud sections; no rolls, no crash."""
    out = []
    for n in notes:
        loud = _section_at_bar(sections, int(float(n["start"]) // 4))["role"] in ("drop", "chorus")
        p = int(n["pitch"])
        if p in _KICKS or p in (37, *_SNARES):
            if not loud or p == 39:
                continue
            n = dict(n, vel=max(1, int(n["vel"] * (0.62 if p in _KICKS else 0.55))))
        elif p in (41, 43, 45, 47, 49, 57):
            continue
        else:
            n = dict(n, vel=max(1, min(127, int(n["vel"] * 0.95))))
        out.append(n)
    return out


def _taste_faders(taste: Any) -> dict[str, float]:
    """The lessons' part of a plan that came back from the page: known roles, small moves."""
    table = taste.get("fader_db") if isinstance(taste, dict) else None
    return {str(r): max(-6.0, min(6.0, float(v))) for r, v in (table if isinstance(table, dict) else {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)}


def _build_remix_plan(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Generate editable MIDI tracks, automation curves, synth chains, and AI plan."""
    from hypnomix.session import dubstep_synth_styles as DSS

    body = body if isinstance(body, dict) else {}
    dubstep_style_spec = DSS.get_dubstep_style(body.get("dubstep_style"))
    genre_id, genre_meta, sub_id, sub = _resolve_genre_substyle(
        body.get("genre") or ("dubstep" if dubstep_style_spec is not None else None),
        body.get("substyle"),
    )
    if dubstep_style_spec is not None and dubstep_style_spec.drum_kit:
        sub = dict(sub, drum_feel=dubstep_style_spec.drum_kit)

    engine_mode = str(body.get("engine_mode") or "daw_native").strip().lower()
    if engine_mode not in ENGINE_MODES:
        engine_mode = "daw_native"

    preserve_amount = (
        _norm_unit(body["preserve_amount"], sub["preserve_default"], field="preserve_amount", allow_none=False)
        if "preserve_amount" in body
        else sub["preserve_default"]
    )
    raw_keep = body.get("keep_stems") if isinstance(body.get("keep_stems"), dict) else {}
    keep_stems = {
        "vocals": bool(raw_keep.get("vocals", True)),
        "other": bool(raw_keep.get("other", True)),
        "bass": bool(raw_keep.get("bass", True)),
        "drums": bool(raw_keep.get("drums", True)),
    }

    # Remix Mode extended controls (100% backwards-compatible defaults)
    speed_mode = str(body.get("speed_mode") or "medium").strip().lower()
    if speed_mode not in ("fast", "medium", "slow"):
        speed_mode = "medium"

    structure_mode = str(body.get("structure_mode") or "keep_structure").strip().lower()
    if structure_mode not in {m["id"] for m in STRUCTURE_MODES}:
        structure_mode = "keep_structure"

    length_mode = str(body.get("length_mode") or "same").strip().lower()
    if length_mode not in {m["id"] for m in LENGTH_MODES}:
        length_mode = "same"

    variation_explicit = "variation_amount" in body and body["variation_amount"] is not None
    default_var = 0.45 if speed_mode == "fast" else (0.78 if speed_mode == "slow" else 0.60)
    variation_amount = (
        _norm_unit(body["variation_amount"], default_var, field="variation_amount", allow_none=False)
        if variation_explicit
        else default_var
    )

    raw_loop_bars = body.get("loop_length_bars")
    if raw_loop_bars is None:
        loop_length_bars = 4 if speed_mode == "fast" else (12 if speed_mode == "slow" else 8)
    else:
        try:
            loop_length_bars = max(2, min(16, int(raw_loop_bars)))
        except (TypeError, ValueError):
            loop_length_bars = 8
    match_original_levels_fx = bool(body.get("match_original_levels_fx", True))
    generate_sample_pads = bool(
        body.get("generate_sample_pads")
        if "generate_sample_pads" in body and body["generate_sample_pads"] is not None
        else (speed_mode == "fast")
    )
    reference_track_path = str(body.get("reference_track_path") or "").strip()
    reference_profile: dict[str, Any] | None = None
    if reference_track_path:
        try:
            from hypnomix.app import daw_sample_flip as DSF
            reference_profile = DSF.analyze_reference_track(reference_track_path)
        except Exception as exc:
            reference_profile = {"ok": False, "path": reference_track_path, "error": str(exc)}

    valid_policy_ids = {p["id"] for p in GENERATION_POLICIES}
    generation_policy = str(body.get("generation_policy") or "hybrid").strip().lower()
    if generation_policy not in valid_policy_ids:
        generation_policy = "hybrid"
    valid_inst_ids = [item["id"] for item in ALLOWED_INSTRUMENT_CATALOG]
    valid_inst_set = set(valid_inst_ids)
    raw_allowed_inst = body.get("allowed_new_instruments")
    if isinstance(raw_allowed_inst, list):
        allowed_new_instruments = [str(x).strip().lower() for x in raw_allowed_inst if str(x).strip().lower() in valid_inst_set]
    else:
        allowed_new_instruments = [item["id"] for item in ALLOWED_INSTRUMENT_CATALOG if item.get("default", True)]

    if "organic_only" in body and body["organic_only"] is not None:
        organic_only = bool(body["organic_only"])
    elif "add_synth_instruments" in body and body["add_synth_instruments"] is not None:
        organic_only = not bool(body["add_synth_instruments"])
    else:
        organic_only = bool(genre_meta.get("organic_only_default", False))
    add_synth_instruments = not organic_only

    if generation_policy == "sample_only" or organic_only:
        allow_generative_midi = False
        add_new_drums = False
        if generation_policy == "sample_only":
            allowed_new_instruments = []
    else:
        allow_generative_midi = bool(body.get("allow_generative_midi", True))
        default_add_drums = (
            False
            if (dubstep_style_spec is not None and dubstep_style_spec.category == DSS.CATEGORY_BASS_ONLY)
            else True
        )
        add_new_drums = bool(body.get("add_new_drums", default_add_drums))
        if generation_policy == "hybrid" and "drums" not in allowed_new_instruments and "percussion" not in allowed_new_instruments:
            add_new_drums = False

    honor_intro_outro_fades = bool(body.get("honor_intro_outro_fades", True))
    breakdown_style = str(body.get("breakdown_style") or "auto_vary").strip().lower()
    if breakdown_style not in BREAKDOWN_STYLE_IDS:
        breakdown_style = "auto_vary"
    remix_blend_pct = max(0.0, min(150.0, _soft_float(body.get("remix_blend_pct"), 100.0)))

    end_to_end_mix_master = bool(body.get("end_to_end_mix_master", False))
    mix_master_plan: dict[str, Any] | None = None
    if end_to_end_mix_master:
        mix_master_plan = {
            "enabled": True,
            "target_lufs": -10.5 if speed_mode != "fast" else -11.5,
            "true_peak_db": -1.0,
            "steps": [
                "gain_stage_and_lufs_calibrate",
                "vocal_and_harmony_presence_balance",
                "low_end_sub_kick_mono_phase_check",
                "bus_glue_compression_and_tonal_tilt",
                "true_peak_limiting_and_zero_click_verify",
            ],
        }

    add_buildups = bool(body.get("add_buildups", True))
    add_breakdowns = bool(body.get("add_breakdowns", True))
    keep_vocal_harmonies = bool(body.get("keep_vocal_harmonies", True))
    techniques = _normalize_techniques(body.get("techniques"), genre_id)
    instrument_actions = _normalize_instrument_actions(
        body.get("instrument_actions"), keep_vocal_harmonies=keep_vocal_harmonies
    )
    untouched_track_ids = [
        str(tid) for tid in (body.get("untouched_track_ids") or []) if str(tid).strip()
    ]
    valid_override_vals = set(INSTRUMENT_ACTION_VALUES) | {"lock"}
    raw_overrides = body.get("track_overrides") if isinstance(body.get("track_overrides"), dict) else {}
    track_overrides: dict[str, str] = {}
    for raw_tid, raw_act in raw_overrides.items():
        tid_s = str(raw_tid).strip()
        act_s = str(raw_act or "").strip().lower()
        if tid_s and act_s in valid_override_vals:
            track_overrides[tid_s] = act_s
            if act_s == "lock" and tid_s not in untouched_track_ids:
                untouched_track_ids.append(tid_s)
    placement_mode = str(body.get("placement_mode") or "append_after").strip().lower()
    if placement_mode not in PLACEMENT_MODES:
        placement_mode = "append_after"
    start_bar = max(1, _soft_int(body.get("start_bar"), 1))
    remix_version = max(1, _soft_int(body.get("remix_version"), 1))
    resolved_breakdown_style = (
        CONCRETE_BREAKDOWN_STYLES[(remix_version - 1) % len(CONCRETE_BREAKDOWN_STYLES)]
        if breakdown_style == "auto_vary"
        else breakdown_style
    )
    add_to_session_scenes = bool(body.get("add_to_session_scenes", True))

    if "conform_tempo" in body and body["conform_tempo"] is not None:
        conform_tempo = bool(body["conform_tempo"])
    else:
        conform_tempo = not bool(
            body.get("bpm") is not None
            or body.get("harmonic_paths")
            or body.get("drum_paths")
            or body.get("audio_path")
        )

    drum_groove_mode = str(body.get("drum_groove_mode") or "match_user_drums").strip().lower()
    if drum_groove_mode not in ("match_user_drums", "ai_sets_groove"):
        drum_groove_mode = "match_user_drums"

    auto_sections = bool(body.get("auto_sections", True))
    risers_impacts = bool(body.get("risers_impacts", True)) and add_buildups
    ref_ok = isinstance(reference_profile, dict) and bool(reference_profile.get("ok"))
    default_filter_eff = (
        float(reference_profile["suggested_filter_sweep"])
        if ref_ok and "suggested_filter_sweep" in reference_profile
        else sub["filter_sweep_default"]
    )
    default_pump_eff = (
        float(reference_profile["suggested_sidechain_pump"])
        if ref_ok and "suggested_sidechain_pump" in reference_profile
        else sub["sidechain_default"]
    )
    filter_sweep_intensity = (
        _norm_unit(
            body["filter_sweep_intensity"],
            default_filter_eff,
            field="filter_sweep_intensity",
            allow_none=False,
        )
        if "filter_sweep_intensity" in body
        else default_filter_eff
    )
    if "filter_sweeps" in (body.get("techniques") if isinstance(body.get("techniques"), dict) else {}) and not body["techniques"]["filter_sweeps"]:
        filter_sweep_intensity = 0.0
    sidechain_pump = (
        _norm_unit(body["sidechain_pump"], default_pump_eff, field="sidechain_pump", allow_none=False)
        if "sidechain_pump" in body
        else default_pump_eff
    )
    if "sidechain_pump" in (body.get("techniques") if isinstance(body.get("techniques"), dict) else {}) and not body["techniques"]["sidechain_pump"]:
        sidechain_pump = 0.0
    wobble_rate = str(
        body.get("wobble_rate")
        or (dubstep_style_spec.wobble_rate if dubstep_style_spec is not None else sub["wobble_rate_default"])
    ).strip()

    daw_target_raw = str(body.get("daw_target") or "studio").strip().lower()
    daw_target = "ableton" if daw_target_raw in ("ableton", "live") else "studio"

    # Reuse analyze_song for blueprint normalization (preserving audio scan, half_bar_chords & bassline)
    analyze_req: dict[str, Any] = {
        "audio_path": body.get("audio_path"),
        "harmonic_paths": body.get("harmonic_paths"),
        "drum_paths": body.get("drum_paths"),
        "session_dir": body.get("session_dir"),
        "conform_tempo": conform_tempo,
        "root": body.get("root"),
        "scale": body.get("scale"),
        "cap_bars": body.get("cap_bars", False),
        "genre": genre_id,
        "substyle": sub_id,
        "sections": body.get("sections") if not auto_sections or body.get("sections") else None,
        "chords": body.get("chords"),
        "bar_chords": body.get("bar_chords"),
        "half_bar_chords": body.get("half_bar_chords"),
        "bass_midi_notes": body.get("bass_midi_notes"),
    }
    for num_k in ("bpm", "target_bpm", "bars", "downbeat_offset_sec"):
        if num_k in body:
            analyze_req[num_k] = body[num_k]
    analysis = analyze_song(analyze_req)
    bp = analysis["blueprint"]
    target_bpm = float(bp["target_bpm"])
    root_name, root_pc = DG._parse_root(bp["root"])
    scale_name, ivs = DG._parse_scale(bp["scale"])
    bars = int(bp["bars"])
    sections = bp["sections"]
    chords = bp["chords"]

    # Apply Remix Mode structure / length / buildup / breakdown overrides cleanly
    sections, bars = _apply_structure_and_length(
        sections=sections,
        bars=bars,
        structure_mode=structure_mode,
        length_mode=length_mode,
        add_buildups=add_buildups,
        add_breakdowns=add_breakdowns,
    )
    if bars != int(bp["bars"]) or structure_mode != "keep_structure":
        bp["bars"] = bars
        bp["sections"] = sections
        bp["chords"] = _resize_bar_list(bp.get("chords"), bars)
        chords = bp["chords"]
        if bp.get("bar_chords"):
            bp["bar_chords"] = _resize_bar_list(bp["bar_chords"], bars)
        if bp.get("half_bar_chords"):
            bp["half_bar_chords"] = _resize_bar_list(bp["half_bar_chords"], bars * 2)

    # Use explicit caller or audio-scanned `bar_chords` / `half_bar_chords` / `bass_midi_notes`
    has_real_bar_chords = bool(body.get("bar_chords")) or bool(body.get("half_bar_chords")) or bool(bp.get("detected_from_audio"))
    bar_chords_for_gen = bp.get("bar_chords") if has_real_bar_chords else None
    half_bar_chords_for_gen = bp.get("half_bar_chords") if has_real_bar_chords else None
    bass_midi_for_gen = bp.get("bass_midi_notes") if (bool(body.get("bass_midi_notes")) or bool(bp.get("detected_from_audio"))) else None

    # Use caller-supplied `drum_groove` if present, else the audio-extracted groove
    if isinstance(body.get("drum_groove"), dict) and body["drum_groove"]:
        drum_groove = dict(body["drum_groove"])
        bp["drum_groove"] = drum_groove
    else:
        drum_groove = bp.get("drum_groove") or _empty_drum_groove()

    minor = DG._is_minor_like(scale_name)
    prog = list(sub["prog_minor"] if minor else sub["prog_major"])

    custom_prompt = str(body.get("custom_prompt") or "").strip()[:500]
    prompt_steering = _interpret_custom_prompt(custom_prompt)
    if prompt_steering:
        for t_id in prompt_steering.get("extra_techniques", []):
            if t_id not in techniques:
                techniques.append(t_id)
        if prompt_steering.get("variation_delta"):
            variation_amount = max(0.1, min(1.0, round(variation_amount + float(prompt_steering["variation_delta"]), 2)))
            variation_explicit = True
        if prompt_steering.get("reverb_bias") == "dry" and "match_original_levels_fx" not in body:
            match_original_levels_fx = False
        elif prompt_steering.get("reverb_bias") == "lush":
            match_original_levels_fx = True

    base_seed = f"{genre_id}|{sub_id}|{root_name}|{scale_name}|{bars}|{target_bpm:.1f}|{wobble_rate}|{drum_groove_mode}"
    if variation_explicit or remix_version > 1 or structure_mode != "keep_structure":
        base_seed = f"{base_seed}|v={variation_amount:.2f}|rv={remix_version}|sm={structure_mode}"
    seed_str = str(body.get("seed") or base_seed)
    seed_int = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:12], 16)
    rng = random.Random(seed_int)

    palette_report = _build_palette_report(genre_id, daw_target)
    devices_map, hints_map = _resolve_track_devices_and_hints(daw_target, sub, palette_report)
    crossover_hz = int(sub.get("bass_crossover_hz", genre_meta.get("bass_crossover_hz", 110)))

    played = None
    if body.get("follow_players"):
        played = played_beats(drum_groove, bars, None if drum_groove.get("has_user_drums") else
                              _part_onsets(body, float(bp.get("bpm") or target_bpm)))
    song_groove = _to_song_beats(drum_groove, played, bars) if played and drum_groove.get("has_user_drums") else drum_groove
    drum_notes = _gen_dubstep_drums(
        bars=bars,
        sections=sections,
        sub=sub,
        risers_impacts=risers_impacts,
        rng=rng,
        drum_groove=song_groove,
        drum_groove_mode=drum_groove_mode,
        breakdown_style=resolved_breakdown_style,
    )
    if instrument_actions.get("drums") == "layer_overdub" and drum_groove.get("has_user_drums"):
        drum_notes = _light_beat(drum_notes, sections)

    _GENRE_TRACK_NAMES: dict[str, tuple[str, str]] = {
        "dubstep": ("Dubstep Drums", "Melodic Wobble Bass"),
        "house": ("House Drums", "Deep House Bass"),
        "dnb": ("DnB Breakbeat", "Liquid Reese Bass"),
        "lofi": ("Lo-Fi Kit", "Warm Lo-Fi Bass"),
        "synthwave": ("Synthwave Drums", "Analog Outrun Bass"),
        "trap": ("Trap Drums", "808 Glide Bass"),
        "ambient": ("Ambient Perc", "Cinematic Drone Bass"),
        "rock": ("Rock Drums", "Rock Electric Bass"),
        "alternative": ("Alternative Drums", "Indie Driving Bass"),
        "country": ("Country Kit", "Country Bass"),
        "jazz": ("Jazz Swing Kit", "Walking Jazz Bass"),
        "pop": ("Pop Drums", "Modern Pop Bass"),
        "rnb": ("R&B Pocket Kit", "Neo-Soul Bass"),
        "funk": ("Funk Groove Kit", "Slap Octave Bass"),
        "metal": ("Metal Double-Kick Kit", "Heavy Chug Bass"),
        "hiphop": ("Hip-Hop Boom-Bap Kit", "Hip-Hop Bass"),
        "sample_flip": ("Sample-Flip Breakbeat", "Sub + Fuzz Bass"),
        "organic_indie": ("Tape Kit & Micro-Samples", "Warm Upright Bass"),
        "astral_trance": ("Astral Four-on-Floor Kit", "Rolling Trance Bass"),
    }
    drums_track_name, bass_track_name = _GENRE_TRACK_NAMES.get(genre_id, ("Dubstep Drums", "Melodic Wobble Bass"))

    tracks: list[dict[str, Any]] = [
        {
            "id": "dubstep_drums",
            "name": drums_track_name,
            "kind": "midi",
            "role": "drums",
            "color": "#d4845a",
            "drum_groove_mode": drum_groove_mode,
            "devices": devices_map["Dubstep Drums"],
            "preset_hints": hints_map["Dubstep Drums"],
            "notes": drum_notes,
        },
        {
            "id": "mono_sub_bass",
            "name": "Mono Sub-Bass",
            "kind": "midi",
            "role": "sub_bass",
            "color": "#4f8f82",
            "mono": True,
            "crossover_hz": crossover_hz,
            "lowpass_hz": crossover_hz,
            "freq_range_hz": [35, 95],
            "glide_ms": 45,
            "devices": devices_map["Mono Sub-Bass"],
            "preset_hints": hints_map["Mono Sub-Bass"],
            "notes": _gen_mono_sub_bass(
                bars,
                sections,
                root_pc,
                ivs,
                prog,
                sub,
                rng,
                bar_chords=bar_chords_for_gen,
                half_bar_chords=half_bar_chords_for_gen,
                bass_midi_notes=bass_midi_for_gen,
            ),
        },
        {
            "id": "melodic_wobble_bass",
            "name": bass_track_name,
            "kind": "midi",
            "role": "wobble_bass",
            "color": "#7b6bd6",
            "mono": False,
            "crossover_hz": crossover_hz,
            "highpass_hz": crossover_hz,
            "stereo_width": "wide",
            "devices": devices_map["Melodic Wobble Bass"],
            "preset_hints": hints_map["Melodic Wobble Bass"],
            "notes": _gen_wobble_bass(
                bars,
                sections,
                root_pc,
                ivs,
                prog,
                sub,
                wobble_rate,
                rng,
                bar_chords=bar_chords_for_gen,
                half_bar_chords=half_bar_chords_for_gen,
            ),
        },
        {
            "id": "atmospheric_pad",
            "name": "Atmospheric Pad",
            "kind": "midi",
            "role": "pad",
            "color": "#a87fd4",
            "voicing_style": str(sub.get("voicing_style", "open_spread_7th_9th_sus2")),
            "highpass_hz": 120,
            "devices": devices_map["Atmospheric Pad"],
            "preset_hints": hints_map["Atmospheric Pad"],
            "notes": _gen_atmospheric_pad(
                bars,
                sections,
                root_pc,
                ivs,
                prog,
                sub,
                bar_chords=bar_chords_for_gen,
                half_bar_chords=half_bar_chords_for_gen,
                breakdown_style=resolved_breakdown_style,
            ),
        },
        {
            "id": "risers_fx",
            "name": "Risers & FX",
            "kind": "midi",
            "role": "fx",
            "color": "#d6a45b",
            "devices": devices_map["Risers & FX"],
            "preset_hints": hints_map["Risers & FX"],
            "notes": _gen_risers_fx(bars, sections, root_pc, risers_impacts),
        },
    ]

    # Strict diatonic key-lock: quantize audio-detected melodic notes to `(root_pc, ivs)` so
    # stray half-step pitch glitches (like B natural in Bb Minor) are impossible, while
    # respecting explicit caller-supplied `bar_chords` / `half_bar_chords` (e.g. borrowed chords).
    caller_explicit_chords = bool(body.get("bar_chords")) or bool(body.get("half_bar_chords"))
    strict_key_lock = bool(body.get("strict_key_lock", not caller_explicit_chords))
    # The snap is plain arithmetic (scale_snap): reaching it through DH loaded librosa and scipy.signal on the
    # first Generate, ~2 s here and well over 8 s on a busy computer, for a plan that has no audio at all.
    if strict_key_lock:
        # The chords the analysis read and kept (an Ab or a Bb in C major it checked against the bass) are not
        # stray notes: each note may keep the tones of the chord under it, every half bar it sounds in, as well as
        # the key's. Without real chords there is nothing to keep, and every note is snapped as before.
        half_tones = _half_bar_tone_sets(half_bar_chords_for_gen, bar_chords_for_gen) if has_real_bar_chords else []
        key_pcs_lock = {(root_pc + int(i)) % 12 for i in ivs}
        for tr in tracks:
            if tr.get("role") in ("sub_bass", "wobble_bass", "pad"):
                for n in tr.get("notes") or []:
                    if isinstance(n, dict) and "pitch" in n:
                        pc_n = int(n["pitch"]) % 12
                        if pc_n not in key_pcs_lock and half_tones and _note_in_chord_tones(n, pc_n, half_tones):
                            continue
                        q_p = quantize_midi_to_scale(int(n["pitch"]), root_pc, ivs)
                        if tr.get("role") == "sub_bass":
                            q_p = _clamp_sub_pitch(q_p)
                        n["pitch"] = q_p

    if played:                                    # after the key lock: it reads the counted beats
        for tr in tracks:
            _ride_players(tr.get("notes") or [], played)

    # Respect preserve_host_drums / add_new_drums / instrument_actions / generation_policy mute states
    preserve_host_drums = bool(body.get("preserve_host_drums", False))
    mute_ai_drums = preserve_host_drums or (not add_new_drums) or (instrument_actions.get("drums") in ("keep", "mute"))
    mute_ai_bass = instrument_actions.get("bass") in ("keep", "mute")
    mute_ai_pad = instrument_actions.get("keys_pads") == "mute"
    role_to_allow = {
        "drums": "drums",
        "sub_bass": "sub_bass",
        "wobble_bass": "synth_bass",
        "pad": "pads",
        "fx": "fx_risers",
    }
    allowed_inst_set = set(allowed_new_instruments)
    for tr in tracks:
        role = tr.get("role")
        if generation_policy == "sample_only" or (not allow_generative_midi):
            tr["muted_by_default"] = True
            continue
        if generation_policy == "hybrid":
            mapped_key = role_to_allow.get(role)
            if mapped_key and mapped_key not in allowed_inst_set:
                tr["muted_by_default"] = True
                continue
        if role == "drums" and mute_ai_drums:
            tr["muted_by_default"] = True
        elif role in ("sub_bass", "wobble_bass") and mute_ai_bass:
            tr["muted_by_default"] = True
        elif role == "pad" and mute_ai_pad:
            tr["muted_by_default"] = True
        elif role == "fx" and (not add_buildups):
            tr["muted_by_default"] = True

    mpe_enabled = bool(body.get("mpe_enabled", True))
    if mpe_enabled:
        _apply_mpe_to_tracks(tracks, sections)

    grouped_alternatives = bool(body.get("grouped_alternatives", True))
    _attach_track_options(tracks, palette_report, grouped_alternatives)

    # Strictly pin selected dubstep styles to HypnoBass + HypnoDAW built-in drums (zero third-party synths/loops)
    if dubstep_style_spec is not None:
        hb_hint = f"HypnoBass · {DSS.HYPNOBASS_PACK} · {dubstep_style_spec.hypnobass_preset}"
        for tr in tracks:
            role = tr.get("role")
            if role == "sub_bass":
                tr["devices"] = ["HypnoBass"]
                tr["preset_hints"] = [hb_hint]
                tr["options"] = [{
                    "name": "HypnoBass",
                    "uri": "vst3:717367CF5F4A6D5D998D97AE23DC353D",
                    "label": f"Option 1 · HypnoBass ({dubstep_style_spec.hypnobass_preset})",
                    "selected": True,
                    "muted": False,
                }]
                tr["dubstep_style"] = dubstep_style_spec.key
                tr["hypnobass_pack"] = DSS.HYPNOBASS_PACK
                tr["hypnobass_preset"] = dubstep_style_spec.hypnobass_preset
                tr["automation_clip"] = dubstep_style_spec.automation_clip
            elif role == "wobble_bass":
                tr["devices"] = ["HypnoBass", "HypnoMix Dubstep"]
                tr["preset_hints"] = [hb_hint, f"HypnoMix Dubstep · {dubstep_style_spec.fx_preset}"]
                tr["options"] = [{
                    "name": "HypnoBass",
                    "uri": "vst3:717367CF5F4A6D5D998D97AE23DC353D",
                    "label": f"Option 1 · HypnoBass ({dubstep_style_spec.hypnobass_preset})",
                    "selected": True,
                    "muted": False,
                }]
                tr["dubstep_style"] = dubstep_style_spec.key
                tr["hypnobass_pack"] = DSS.HYPNOBASS_PACK
                tr["hypnobass_preset"] = dubstep_style_spec.hypnobass_preset
                tr["automation_clip"] = dubstep_style_spec.automation_clip
                tr["fx_preset"] = dubstep_style_spec.fx_preset
            elif role == "drums":
                kit = dubstep_style_spec.drum_kit or "half_time"
                tr["devices"] = ["HypnoDAW Built-In Drums"]
                tr["preset_hints"] = [f"HypnoDAW Built-In Drums · {kit}"]
                tr["options"] = [{
                    "name": "HypnoDAW Built-In Drums",
                    "uri": f"gen:kit:{kit}",
                    "label": f"Option 1 · HypnoDAW Built-In Drums ({kit})",
                    "selected": True,
                    "muted": False,
                }]
                tr["dubstep_style"] = dubstep_style_spec.key
            elif role == "pad":
                tr["devices"] = ["HypnoMix Synth"]
                tr["preset_hints"] = ["HypnoMix Synth · soft chord pad"]
                tr["options"] = [{
                    "name": "HypnoMix Synth",
                    "uri": "lv2:urn:hypnomix:synth",
                    "label": "Option 1 · HypnoMix Synth (soft chord pad)",
                    "selected": True,
                    "muted": False,
                }]
                tr["dubstep_style"] = dubstep_style_spec.key
            elif role == "fx":
                tr["devices"] = ["HypnoDAW Built-In Riser & Impact"]
                tr["preset_hints"] = [
                    "4-bar stacked riser + 1.5-beat pause before the drop"
                    if dubstep_style_spec.has_riser
                    else "Built-in transition accents"
                ]
                tr["options"] = [{
                    "name": "HypnoDAW Built-In Riser & Impact",
                    "uri": "builtin:hypnodaw:riser",
                    "label": "Option 1 · HypnoDAW Built-In Riser & Impact",
                    "selected": True,
                    "muted": False,
                }]
                tr["dubstep_style"] = dubstep_style_spec.key
        devices_map = {
            "Dubstep Drums": ["HypnoDAW Built-In Drums"],
            "Mono Sub-Bass": ["HypnoBass"],
            "Melodic Wobble Bass": ["HypnoBass", "HypnoMix Dubstep"],
            "Atmospheric Pad": ["HypnoMix Synth"],
            "Risers & FX": ["HypnoDAW Built-In Riser & Impact"],
        }
        hints_map = {
            "Dubstep Drums": [f"HypnoDAW Built-In Drums · {dubstep_style_spec.drum_kit or 'half_time'}"],
            "Mono Sub-Bass": [hb_hint],
            "Melodic Wobble Bass": [hb_hint, f"HypnoMix Dubstep · {dubstep_style_spec.fx_preset}"],
            "Atmospheric Pad": ["HypnoMix Synth · soft chord pad"],
            "Risers & FX": [
                "4-bar stacked riser + 1.5-beat pause before the drop"
                if dubstep_style_spec.has_riser
                else "Built-in transition accents"
            ],
        }

    automation = _gen_automation_curves(
        bars=bars,
        sections=sections,
        sub=sub,
        target_bpm=target_bpm,
        filter_sweep_intensity=filter_sweep_intensity,
        sidechain_pump=sidechain_pump,
        wobble_rate=wobble_rate,
        risers_impacts=risers_impacts,
        drum_groove=drum_groove,
        drum_groove_mode=drum_groove_mode,
    )
    if dubstep_style_spec is not None:
        drop_bar_idx = DSS._find_drop_bar(sections, bars)
        rhythm_pts = DSS.build_style_automation_curve(
            dubstep_style_spec.key,
            bpm=target_bpm,
            n_bars=bars,
            drop_bar=drop_bar_idx,
        )
        automation["dubstep_rhythm_curve"] = [
            {
                "time_sec": t_sec,
                "beat": round(t_sec * target_bpm / 60.0, 4),
                "value": val,
            }
            for t_sec, val in rhythm_pts
        ]

    user_drum_align_plan: dict[str, Any] | None = None
    if drum_groove_mode == "ai_sets_groove":
        drop_secs = [s for s in sections if s["role"] == "drop"]
        target_kick_beats = sorted(
            {round(float(n["start"]), 4) for n in drum_notes if int(n["pitch"]) == 36}
        )
        target_snare_beats = sorted(
            {round(float(n["start"]), 4) for n in drum_notes if int(n["pitch"]) == 38}
        )
        user_drum_align_plan = {
            "mode": "ai_sets_groove",
            "target_bpm": round(target_bpm, 2),
            "action": "align_and_carve_user_drums",
            "hpf_hz_during_drop": 180,
            "duck_db_during_drop": -6.0,
            "drop_sections": [
                {
                    "start_bar": s["start_bar"],
                    "end_bar": s["end_bar"],
                    "start_beat": s["start_beat"],
                    "end_beat": s["end_beat"],
                }
                for s in drop_secs
            ],
            "target_kick_beats": target_kick_beats,
            "target_snare_beats": target_snare_beats,
            "summary": (
                f"AI sets a fresh {sub['label']} groove at {target_bpm:.0f} BPM; "
                f"high-pass user drums at 180 Hz and duck -6.0 dB during "
                f"{len(drop_secs)} drop section(s) so user drums never clash or flam."
            ),
        }

    palette = scan_synth_palette()
    audio_plan = _build_audio_accompaniment_plan(
        engine_mode=engine_mode,
        palette=palette,
        sub=sub,
        root_name=root_name,
        scale_name=scale_name,
        target_bpm=target_bpm,
        risers_impacts=risers_impacts,
    )

    dropout_plan = (
        _build_play_along_dropout_plan(
            sections,
            add_buildups=add_buildups,
            add_breakdowns=add_breakdowns,
            breakdown_style=resolved_breakdown_style,
        )
        if structure_mode == "keep_structure"
        else []
    )
    # a pocket is only cut into a part the person gave up: what stays is heard all the way through
    given_up = {r for r in ("drums", "bass") if instrument_actions.get(r) in ("replace", "replace_midi", "mute")}
    dropout_plan = [dict(w, target_roles=[r for r in w["target_roles"] if r in given_up]) for w in dropout_plan
                    if given_up & set(w["target_roles"])]

    raw_sel_fx = body.get("selective_fx")
    if isinstance(raw_sel_fx, list):
        selective_fx = [str(x).strip().lower() for x in raw_sel_fx if str(x).strip()]
    else:
        selective_fx = [item["id"] for item in SELECTIVE_DJ_FX_CATALOG if item.get("default", False)]
    fx_target_scope = str(body.get("fx_target_scope") or "per_section_smart").strip().lower()
    if fx_target_scope not in ("selected_instruments", "per_section_smart", "full_track_master"):
        fx_target_scope = "per_section_smart"
    fx_sparsity = str(body.get("fx_sparsity") or "subtle").strip().lower()
    if fx_sparsity not in ("subtle", "balanced", "dramatic"):
        fx_sparsity = "subtle"
    preserve_editable_tracks = bool(body.get("preserve_editable_tracks", True))
    build_on_existing_tracks = bool(body.get("build_on_existing_tracks", True))
    staged_intro_outro = bool(body.get("staged_intro_outro", True))
    sparse_micro_samples = bool(body.get("sparse_micro_samples", True))
    humanized_pitch_timing = bool(body.get("humanized_pitch_timing", False))
    remix_mode = str(body.get("remix_mode") or "studio_deep").strip().lower()
    if remix_mode not in ("live_performance", "studio_deep"):
        remix_mode = "studio_deep"
    raw_pad_count = body.get("sampler_pad_count")
    try:
        parsed_pad_count = int(raw_pad_count) if raw_pad_count not in (None, "") else None
    except (TypeError, ValueError):
        parsed_pad_count = None
    if parsed_pad_count is not None:
        sampler_pad_count = 64 if parsed_pad_count >= 32 else 16
    else:
        # Always default to a 64-pad Push 3 instrument so melodic & rhythmic micro-samples
        # are playable on Push 3 as an editable MIDI Sampler instead of rendered audio clips.
        sampler_pad_count = 64
    micro_samples_as_midi_sampler = bool(body.get("micro_samples_as_midi_sampler", True))
    gentle_vocal_harmony_balance = bool(body.get("gentle_vocal_harmony_balance", True))
    if remix_mode == "live_performance":
        generate_sample_pads = True
        add_to_session_scenes = True
    elif micro_samples_as_midi_sampler:
        generate_sample_pads = True
    companion_balance = str(body.get("companion_balance") or "tucked").strip().lower()
    if companion_balance not in ("tucked", "balanced", "replace"):
        companion_balance = "tucked"
    if prompt_steering and not (isinstance(raw_sel_fx, list) and len(raw_sel_fx) == 0):
        for fx_id in prompt_steering.get("extra_selective_fx", []):
            if fx_id not in selective_fx:
                selective_fx.append(fx_id)
    selective_fx_plan = _build_selective_fx_plan(
        sections=sections,
        selective_fx=selective_fx,
        fx_target_scope=fx_target_scope,
        fx_sparsity=fx_sparsity,
        breakdown_style=resolved_breakdown_style,
    )

    return {
        "ok": True,
        "genre": genre_id,
        "genre_label": genre_meta["label"],
        "substyle": sub_id,
        "substyle_label": dubstep_style_spec.label if dubstep_style_spec is not None else sub["label"],
        "dubstep_style": dubstep_style_spec.key if dubstep_style_spec is not None else "",
        "dubstep_style_spec": DSS.style_to_dict(dubstep_style_spec) if dubstep_style_spec is not None else None,
        "predrop_pause_beats": dubstep_style_spec.predrop_pause_beats if dubstep_style_spec is not None else 0.0,
        "sound_sources": list(dubstep_style_spec.sound_sources) if dubstep_style_spec is not None else [],
        "engine_mode": engine_mode,
        "speed_mode": speed_mode,
        "daw_target": daw_target,
        "drum_groove_mode": drum_groove_mode,
        "bars": bars,
        "target_bpm": target_bpm,
        "sections": sections,
        "dropout_plan": dropout_plan,
        "selective_fx": selective_fx,
        "fx_target_scope": fx_target_scope,
        "fx_sparsity": fx_sparsity,
        "selective_fx_plan": selective_fx_plan,
        "preserve_editable_tracks": preserve_editable_tracks,
        "build_on_existing_tracks": build_on_existing_tracks,
        "staged_intro_outro": staged_intro_outro,
        "sparse_micro_samples": sparse_micro_samples,
        "micro_samples_as_midi_sampler": micro_samples_as_midi_sampler,
        "gentle_vocal_harmony_balance": gentle_vocal_harmony_balance,
        "track_group_plan": [
            "Original Vocals",
            "Backing Harmonies",
            "Drums & Bass",
            "Guitars / Instruments",
            "Remix FX",
        ],
        "humanized_pitch_timing": humanized_pitch_timing,
        "remix_mode": remix_mode,
        "sampler_pad_count": sampler_pad_count,
        "harmony_preset": dict(HYPNOHARMONY_SMOOTH_PRESET),
        "companion_balance": companion_balance,
        "custom_prompt": custom_prompt,
        "prompt_steering": prompt_steering,
        "blueprint": bp,
        "bar_chords": bp["bar_chords"],
        "half_bar_chords": bp["half_bar_chords"],
        "downbeat_offset_sec": bp["downbeat_offset_sec"],
        "bass_midi_notes": bp["bass_midi_notes"],
        "drum_groove": drum_groove,
        "played_beats": played,
        "user_drum_align_plan": user_drum_align_plan,
        "structure_mode": structure_mode,
        "length_mode": length_mode,
        "variation_amount": variation_amount,
        "loop_length_bars": loop_length_bars,
        "match_original_levels_fx": match_original_levels_fx,
        "generation_policy": generation_policy,
        "allow_generative_midi": allow_generative_midi,
        "allowed_new_instruments": allowed_new_instruments,
        "organic_only": organic_only,
        "add_synth_instruments": add_synth_instruments,
        "honor_intro_outro_fades": honor_intro_outro_fades,
        "breakdown_style": breakdown_style,
        "resolved_breakdown_style": resolved_breakdown_style,
        "remix_blend_pct": round(remix_blend_pct, 1),
        "end_to_end_mix_master": end_to_end_mix_master,
        "mix_master_plan": mix_master_plan,
        "add_new_drums": add_new_drums,
        "add_buildups": add_buildups,
        "add_breakdowns": add_breakdowns,
        "techniques": techniques,
        "instrument_actions": instrument_actions,
        "keep_vocal_harmonies": keep_vocal_harmonies,
        "untouched_track_ids": untouched_track_ids,
        "track_overrides": track_overrides,
        "placement_mode": placement_mode,
        "start_bar": start_bar,
        "remix_version": remix_version,
        "add_to_session_scenes": add_to_session_scenes,
        "generate_sample_pads": generate_sample_pads,
        "reference_track_path": reference_track_path,
        "reference_profile": reference_profile,
        "preferences": {
            "preserve_amount": preserve_amount,
            "keep_stems": keep_stems,
            "target_bpm": target_bpm,
            "conform_tempo": conform_tempo,
            "drum_groove_mode": drum_groove_mode,
            "auto_sections": auto_sections,
            "risers_impacts": risers_impacts,
            "filter_sweep_intensity": filter_sweep_intensity,
            "sidechain_pump": sidechain_pump,
            "wobble_rate": wobble_rate,
            "mpe_enabled": mpe_enabled,
            "grouped_alternatives": grouped_alternatives,
            "speed_mode": speed_mode,
            "structure_mode": structure_mode,
            "length_mode": length_mode,
            "variation_amount": variation_amount,
            "loop_length_bars": loop_length_bars,
            "match_original_levels_fx": match_original_levels_fx,
            "generation_policy": generation_policy,
        "allow_generative_midi": allow_generative_midi,
        "allowed_new_instruments": allowed_new_instruments,
        "organic_only": organic_only,
        "add_synth_instruments": add_synth_instruments,
        "honor_intro_outro_fades": honor_intro_outro_fades,
        "breakdown_style": breakdown_style,
        "resolved_breakdown_style": resolved_breakdown_style,
        "remix_blend_pct": round(remix_blend_pct, 1),
        "end_to_end_mix_master": end_to_end_mix_master,
        "mix_master_plan": mix_master_plan,
        "add_new_drums": add_new_drums,
            "add_buildups": add_buildups,
            "add_breakdowns": add_breakdowns,
            "techniques": techniques,
            "instrument_actions": instrument_actions,
            "keep_vocal_harmonies": keep_vocal_harmonies,
            "untouched_track_ids": untouched_track_ids,
        "track_overrides": track_overrides,
            "placement_mode": placement_mode,
            "start_bar": start_bar,
            "remix_version": remix_version,
            "add_to_session_scenes": add_to_session_scenes,
            "generate_sample_pads": generate_sample_pads,
            "reference_track_path": reference_track_path,
            "remix_mode": remix_mode,
            "sampler_pad_count": sampler_pad_count,
            "preserve_editable_tracks": preserve_editable_tracks,
            "build_on_existing_tracks": build_on_existing_tracks,
            "staged_intro_outro": staged_intro_outro,
            "sparse_micro_samples": sparse_micro_samples,
            "humanized_pitch_timing": humanized_pitch_timing,
            "companion_balance": companion_balance,
            "custom_prompt": custom_prompt,
            "dubstep_style": dubstep_style_spec.key if dubstep_style_spec is not None else "",
        },
        "tracks": tracks,
        "automation": automation,
        "devices": devices_map,
        "preset_hints": hints_map,
        "palette_report": palette_report,
        "audio_accompaniment": audio_plan,
        "chords": chords,
    }


# ---------------------------------------------------------------------------
# 7. Ableton Live .als Exporter (valid gzipped Live 12 XML)
# ---------------------------------------------------------------------------

def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "HypnoMix_Remix")).strip("_")
    return slug or "HypnoMix_Remix"


def _unique_output_path(requested: str | Path | None, song_name: str, source_als: str | None = None) -> Path:
    """Resolve a new `.als` output path, never overwriting an existing file."""
    if requested:
        p = _expand_path(requested) or Path(str(requested))
        if p.suffix.lower() != ".als":
            p = p.with_suffix(".als")
    else:
        slug = _safe_slug(song_name)
        base_dir = Path.home() / "Desktop" / "HypnoMix" / slug
        p = base_dir / f"{slug}_dubstep_remix.als"

    p.parent.mkdir(parents=True, exist_ok=True)
    src_p = _expand_path(source_als) if source_als else None
    src_resolved = src_p.resolve() if src_p is not None else None

    if not p.exists() and (src_resolved is None or p.resolve() != src_resolved):
        return p

    stem = p.stem
    for idx in range(1, 1000):
        cand = p.with_name(f"{stem}_{idx}.als")
        if not cand.exists() and (src_resolved is None or cand.resolve() != src_resolved):
            return cand
    raise RuntimeError(f"Could not find an unused output path near {p}")


class _IdGen:
    def __init__(self, start: int = 100) -> None:
        self._n = start

    def next(self) -> str:
        val = str(self._n)
        self._n += 1
        return val

    @property
    def current(self) -> int:
        return self._n


def _sub_val(parent: ET.Element, tag: str, value: Any) -> ET.Element:
    el = ET.SubElement(parent, tag)
    el.set("Value", str(value))
    return el


def _build_automation_envelope(
    envelopes_el: ET.Element,
    env_id: int,
    pointee_id: str,
    curve: list[dict[str, float]],
) -> int:
    """Append an `<AutomationEnvelope>` with `<FloatEvent>` points. Returns point count."""
    env = ET.SubElement(envelopes_el, "AutomationEnvelope", {"Id": str(env_id)})
    etarget = ET.SubElement(env, "EnvelopeTarget")
    _sub_val(etarget, "PointeeId", pointee_id)
    auto = ET.SubElement(env, "Automation")
    events = ET.SubElement(auto, "Events")
    for idx, pt in enumerate(curve):
        ET.SubElement(
            events,
            "FloatEvent",
            {
                "Id": str(idx),
                "Time": f"{float(pt['beat']):.4f}",
                "Value": f"{float(pt['value']):.4f}",
            },
        )
    return len(curve)


def _build_midi_track_xml(
    tracks_el: ET.Element,
    track_idx: int,
    track: dict[str, Any],
    total_beats: float,
    automation: dict[str, list[dict[str, float]]],
    idgen: _IdGen,
) -> int:
    """Build one Ableton `<MidiTrack>` with notes, devices, and automation envelopes."""
    mt = ET.SubElement(tracks_el, "MidiTrack", {"Id": str(track_idx + 1)})
    name_el = ET.SubElement(mt, "Name")
    _sub_val(name_el, "EffectiveName", track["name"])
    _sub_val(name_el, "UserName", track["name"])
    _sub_val(mt, "Color", str((track_idx * 7) % 69))
    _sub_val(mt, "TrackGroupId", "-1")

    # Allocate AutomationTarget IDs for mixer & device parameters
    vol_at_id = idgen.next()
    pan_at_id = idgen.next()
    send_at_id = idgen.next()
    cutoff_at_id = idgen.next()

    auto_envelopes = ET.SubElement(mt, "AutomationEnvelopes")
    envelopes_el = ET.SubElement(auto_envelopes, "Envelopes")

    auto_points = 0
    env_idx = 0
    role = track.get("role", "")

    # Attach relevant automation curves to each track
    if role in ("wobble_bass", "pad", "sub_bass") and automation.get("filter_cutoff_hz"):
        auto_points += _build_automation_envelope(
            envelopes_el, env_idx, cutoff_at_id, automation["filter_cutoff_hz"]
        )
        env_idx += 1

    if role in ("pad", "wobble_bass", "fx") and automation.get("reverb_wash_send"):
        auto_points += _build_automation_envelope(
            envelopes_el, env_idx, send_at_id, automation["reverb_wash_send"]
        )
        env_idx += 1

    if role == "fx" and automation.get("riser_gain"):
        auto_points += _build_automation_envelope(
            envelopes_el, env_idx, vol_at_id, automation["riser_gain"]
        )
        env_idx += 1

    if role in ("pad", "wobble_bass") and automation.get("sidechain_duck_db"):
        # Convert dB ducking curve to linear gain (0.0..1.0) on track volume
        lin_curve = [
            {"beat": pt["beat"], "value": round(10.0 ** (float(pt["value"]) / 20.0), 4)}
            for pt in automation["sidechain_duck_db"]
        ]
        auto_points += _build_automation_envelope(
            envelopes_el, env_idx, vol_at_id, lin_curve
        )
        env_idx += 1

    # DeviceChain
    dc = ET.SubElement(mt, "DeviceChain")
    main_seq = ET.SubElement(dc, "MainSequencer")
    clip_timeable = ET.SubElement(main_seq, "ClipTimeable")
    arr_auto = ET.SubElement(clip_timeable, "ArrangerAutomation")
    clip_events = ET.SubElement(arr_auto, "Events")

    # Single arrangement MidiClip spanning [0, total_beats]
    mclip = ET.SubElement(clip_events, "MidiClip", {"Id": "0", "Time": "0"})
    _sub_val(mclip, "CurrentStart", "0")
    _sub_val(mclip, "CurrentEnd", f"{total_beats:.4f}")
    _sub_val(mclip, "Name", track["name"])
    _sub_val(mclip, "Disabled", "false")
    loop_el = ET.SubElement(mclip, "Loop")
    _sub_val(loop_el, "LoopStart", "0")
    _sub_val(loop_el, "LoopEnd", f"{total_beats:.4f}")
    _sub_val(loop_el, "StartRelative", "0")
    _sub_val(loop_el, "LoopOn", "false")

    notes_container = ET.SubElement(mclip, "Notes")
    key_tracks = ET.SubElement(notes_container, "KeyTracks")
    by_pitch: dict[int, list[dict[str, Any]]] = {}
    for n in track.get("notes") or []:
        p = max(0, min(127, int(n["pitch"])))
        by_pitch.setdefault(p, []).append(n)

    note_id = 1
    for kt_idx, pitch in enumerate(sorted(by_pitch.keys())):
        kt = ET.SubElement(key_tracks, "KeyTrack", {"Id": str(kt_idx)})
        kt_notes = ET.SubElement(kt, "Notes")
        for n in sorted(by_pitch[pitch], key=lambda x: float(x["start"])):
            ET.SubElement(
                kt_notes,
                "MidiNoteEvent",
                {
                    "Time": f"{float(n['start']):.4f}",
                    "Duration": f"{float(n['dur']):.4f}",
                    "Velocity": str(max(1, min(127, int(n.get("vel", 100))))),
                    "VelocityDeviation": "0",
                    "OffVelocity": "64",
                    "Probability": "1",
                    "IsEnabled": "true",
                    "NoteId": str(note_id),
                },
            )
            note_id += 1
        _sub_val(kt, "MidiKey", str(pitch))

    # Mixer
    mixer = ET.SubElement(dc, "Mixer")
    speaker = ET.SubElement(mixer, "Speaker")
    _sub_val(speaker, "Manual", "true")
    vol = ET.SubElement(mixer, "Volume")
    _sub_val(vol, "Manual", "0.85")
    ET.SubElement(vol, "AutomationTarget", {"Id": vol_at_id})
    pan = ET.SubElement(mixer, "Pan")
    _sub_val(pan, "Manual", "0")
    ET.SubElement(pan, "AutomationTarget", {"Id": pan_at_id})
    sends = ET.SubElement(mixer, "Sends")
    sh = ET.SubElement(sends, "TrackSendHolder", {"Id": "0"})
    send = ET.SubElement(sh, "Send")
    _sub_val(send, "Manual", "0.0")
    ET.SubElement(send, "AutomationTarget", {"Id": send_at_id})

    # Inner DeviceChain with AutoFilter (exposing Cutoff AutomationTarget)
    inner_dc = ET.SubElement(dc, "DeviceChain")
    devs = ET.SubElement(inner_dc, "Devices")
    af = ET.SubElement(devs, "AutoFilter", {"Id": "0"})
    _sub_val(af, "UserName", "Auto Filter")
    af_on = ET.SubElement(af, "On")
    _sub_val(af_on, "Manual", "true")
    cutoff = ET.SubElement(af, "Cutoff")
    _sub_val(cutoff, "Manual", "12000")
    ET.SubElement(cutoff, "AutomationTarget", {"Id": cutoff_at_id})

    return auto_points


def export_ableton_als(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Generate a valid gzipped Ableton Live `.als` XML file with MIDI, locators, and automation."""
    body = body if isinstance(body, dict) else {}

    # Accept a pre-built remix payload or build one on the fly
    if body.get("tracks") and body.get("blueprint") and body.get("automation"):
        remix = body
    else:
        build_req = dict(body)
        build_req["daw_target"] = "ableton"
        remix = build_remix(build_req)

    bp = remix["blueprint"]
    raw_bpm = bp["target_bpm"] if "target_bpm" in bp else (bp["bpm"] if "bpm" in bp else 140.0)
    bpm = _clamp(_parse_finite_float(raw_bpm, "bpm"), 40.0, 240.0)
    bars = max(4, min(256, _parse_finite_int(bp["bars"] if "bars" in bp else 32, "bars")))
    total_beats = float(bars * 4)
    sections = bp.get("sections") or _build_default_sections(bars)
    tracks = remix.get("tracks") or []
    automation = remix.get("automation") or {}

    song_name = str(body.get("song_name") or body.get("title") or "HypnoMix_Dubstep_Remix")
    out_path = _unique_output_path(
        requested=body.get("output_path") or body.get("path"),
        song_name=song_name,
        source_als=body.get("source_als"),
    )

    idgen = _IdGen(start=100)
    root = ET.Element(
        "Ableton",
        {
            "MajorVersion": "5",
            "MinorVersion": "12.0_12049",
            "SchemaChangeCount": "3",
            "Creator": "Ableton Live 12.0",
            "Revision": "",
        },
    )
    live_set = ET.SubElement(root, "LiveSet")
    next_pid_el = ET.SubElement(live_set, "NextPointeeId", {"Value": "100"})

    # Arrangement Locators (Intro / Verse / Buildup / Drop / Breakdown / Outro)
    locators_wrap = ET.SubElement(live_set, "Locators")
    locators = ET.SubElement(locators_wrap, "Locators")
    for idx, sec in enumerate(sections):
        loc = ET.SubElement(locators, "Locator", {"Id": str(idx)})
        _sub_val(loc, "Time", f"{float(sec['start_beat']):.4f}")
        _sub_val(loc, "Name", sec.get("label") or sec.get("role", "Section").title())
        _sub_val(loc, "Annotation", sec.get("role", ""))
        _sub_val(loc, "IsSongStart", "true" if idx == 0 else "false")

    # MIDI Tracks + Automation Envelopes
    tracks_el = ET.SubElement(live_set, "Tracks")
    total_auto_points = 0
    for idx, track in enumerate(tracks):
        total_auto_points += _build_midi_track_xml(
            tracks_el=tracks_el,
            track_idx=idx,
            track=track,
            total_beats=total_beats,
            automation=automation,
            idgen=idgen,
        )

    # MainTrack with Tempo & 4/4 Time Signature
    main_track = ET.SubElement(live_set, "MainTrack")
    mt_dc = ET.SubElement(main_track, "DeviceChain")
    mt_mixer = ET.SubElement(mt_dc, "Mixer")
    tempo_el = ET.SubElement(mt_mixer, "Tempo")
    _sub_val(tempo_el, "Manual", f"{bpm:.2f}")
    ts_wrap = ET.SubElement(mt_mixer, "TimeSignatures")
    rts = ET.SubElement(ts_wrap, "RemoteableTimeSignature", {"Id": "0"})
    _sub_val(rts, "Numerator", "4")
    _sub_val(rts, "Denominator", "4")

    next_pid_el.set("Value", str(idgen.current + 10))

    from hypnomix.session import liveversion as LV
    LV.guard_write(root)                          # refuses a set saved by a Live newer than the newest tested
    xml_bytes = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    # Write next to the target and rename into place: a crash or a full disk
    # mid-write must never leave a half-written set that Live cannot open.
    from hypnomix.core.atomic import replace as atomic_replace

    out_path = Path(out_path)
    tmp_path = out_path.with_name(f".{out_path.name}.{os.getpid()}.tmp")
    try:
        with gzip.open(tmp_path, "wb") as gz:
            gz.write(xml_bytes)
        atomic_replace(tmp_path, out_path)
    finally:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass

    return {
        "ok": True,
        "path": str(out_path),
        "tracks_written": len(tracks),
        "automation_points": total_auto_points,
        "locators_written": len(sections),
        "bpm": round(bpm, 2),
        "daw_target": "live",
    }


# ---------------------------------------------------------------------------
# 8. V4 Studio-Grade Headless Stem Renderer & LUFS Auto-Blender Bridge
# ---------------------------------------------------------------------------

_RENDER_STEMS_TRIGGER_KEYS = (
    "remix", "tracks", "genre", "substyle", "dubstep_style", "bpm", "target_bpm", "bars",
    "root", "scale", "audio_path", "host_audio_path", "host_audio_paths",
    "harmonic_paths", "drum_paths", "vocal_paths", "session_dir", "out_dir", "output_dir",
)


_SPLIT_FOLDER = re.compile(r"_[a-z0-9]+(?:_[a-z0-9]+)*_[0-9a-f]{6,16}$", re.I)


def separated_stem(path: Any) -> bool:
    """Whether this file came out of the app's stem separation (`stems/<song>_<mode>_<id>/Vocals.wav`)."""
    p = Path(str(path))
    try:
        if any(p.parent.glob("_source_original.*")):
            return True
    except OSError:
        pass
    return p.parent.parent.name.lower() == "stems" and bool(_SPLIT_FOLDER.search(p.parent.name))


def _played_for_render(remix: dict[str, Any]) -> list[float] | None:
    """The played beats of a plan when moving audio by them is worth it: a song that keeps to the click is left alone."""
    raw = remix.get("played_beats")
    if not isinstance(raw, list) or len(raw) < 8:
        return None
    got = [_soft_float(x, -1.0) for x in raw]
    if got[0] < 0 or any(b <= a for a, b in zip(got, got[1:])):
        return None
    src, target = _soft_float((remix.get("blueprint") or {}).get("bpm"), 0.0), _remix_bpm(remix)
    if src > 0 and abs(src - target) > 0.01:              # the remix plays at another tempo: nothing to line up with
        return None
    off = sorted(abs(x - i) for i, x in enumerate(got))
    return got if off[int(0.9 * (len(off) - 1))] * 60.0 / target > 0.012 else None


def _move_beats(y: Any, sr: int, bpm: float, beats_from: list[float], beats_to: list[float]) -> Any:
    """The audio with each beat of `beats_from` moved to the same beat of `beats_to`. Pitch stays, attacks are not doubled."""
    import numpy as np
    from hypnomix.studio import stacktime as ST
    t = np.arange(int(math.ceil(len(y) / sr / ST.FR_S)) + 1) * ST.FR_S
    a, b = np.asarray(beats_from) * 60.0 / bpm, np.asarray(beats_to) * 60.0 / bpm
    return ST.warp(y, sr, (np.interp(t, b, a, right=a[-1]) + np.maximum(0.0, t - b[-1]) - t) / ST.FR_S)


def _on_the_count(paths: list[str], played: list[float], bpm: float, sr: int, folder: Any, vocals: set[str]) -> dict[str, str]:
    """Copies of the song's own files, moved from where they were played onto the counted beats, so a piece cut at bar 40
    starts at bar 40. One file per kind and every voice: those are the ones the sample flips read."""
    import soundfile as sf
    from hypnomix.app import daw_sample_flip as DSF
    out: dict[str, str] = {}
    kinds: set[str] = set()
    limit = played[-1] * 60.0 / bpm + 2.0
    for i, p in enumerate(dict.fromkeys(paths)):
        kind = "vocals" if p in vocals else DSF._classify_stem_path(p)
        if (kind != "vocals" and kind in kinds) or not Path(p).is_file():
            continue
        try:
            rate = sf.info(p).samplerate
            y, rate = sf.read(p, dtype="float64", always_2d=True, frames=int(limit * rate))
        except (OSError, RuntimeError):
            continue
        kinds.add(kind)
        dest = Path(folder) / str(i) / (Path(p).stem + ".wav")
        dest.parent.mkdir(parents=True)
        sf.write(str(dest), _move_beats(y, rate, bpm, played, list(range(len(played)))), rate, subtype="FLOAT")
        out[p] = str(dest)
    return out


def _as_played(paths: list[str], played: list[float], bpm: float) -> None:
    """The pieces cut on the counted beats, back to where the players put those beats."""
    import soundfile as sf
    for p in paths:
        info = sf.info(str(p))
        y, rate = sf.read(str(p), dtype="float64", always_2d=True)
        y = _move_beats(y, rate, bpm, list(range(len(played))), played)
        _write_wav_atomic(p, (y[:, 0] if info.channels == 1 else y).astype("float32"), rate, info.subtype)


def _ride_micro(notes: Any, played: list[float] | None) -> None:
    for n in notes if played and isinstance(notes, list) else []:
        a = _soft_float(n.get("start_beat"), 0.0)
        b = _interp(a + _soft_float(n.get("length_beats"), 0.25), played)
        n["start_beat"] = round(max(0.0, _interp(a, played)), 4)
        n["length_beats"] = round(max(0.05, b - n["start_beat"]), 4)


FADER_MAX_DB = 6.0
_UNDER_BY_BALANCE = {"tucked": 2.0, "balanced": 1.0, "forward": 0.0}


def _level_beside(stems: list[dict[str, Any]], body: dict[str, Any], remix: dict[str, Any], host_paths: list[Any],
                  host_path: Any, render_mod: Any, sr: int) -> dict[str, Any]:
    """Set every new stem level with the song's own part of its kind, or a little under it (session/part_levels.py): its
    start fader and the most it may become go on the stem, the small moves from section to section into its audio."""
    import numpy as np
    import soundfile as sf
    from hypnomix.app import daw_sample_flip as DSF
    from hypnomix.session import part_levels as PL
    bpm = _remix_bpm(remix)
    bar_s = 4.0 * 60.0 / bpm
    bars = max(1, _soft_int(remix.get("bars"), 0) or 16)
    n = int(round(bars * bar_s * sr))
    mix = body.get("host_mix") if isinstance(body.get("host_mix"), list) and body["host_mix"] else None
    vocal = {str(p) for p in body.get("vocal_paths") or []}
    entries = mix or [x if isinstance(x, dict) else {"path": str(x)} for x in [*host_paths, *([host_path] if host_path else [])]]
    by_part: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for x in entries:
        src = str(x.get("path") or (x.get("paths") or [""])[0] or "")
        role = str(x.get("role") or "")
        if role not in _PART_WORDS:
            role = "vocals" if x.get("vocal") or src in vocal else DSF._classify_stem_path(src)
        name = str(x.get("name") or "").strip()[:60]
        by_part.setdefault((role, f"your {name}" if name else ""), []).append(x)
    own = []
    for (role, name), xs in by_part.items():
        total = None
        for i in range(0, len(xs), 12):
            part, _ = render_mod._load_and_sum_host_audio(host_audio_paths=xs[i:i + 12], host_audio_path=None, sr=int(sr),
                                                          target_len=n, with_lufs=False)
            if part is not None:
                total = part[:n] if total is None else total + part[:n]
        if total is not None and float(np.max(np.abs(total))) > 1e-5:
            own.append({"role": role, "name": name, "profile": PL.profile(total, sr, bar_s, bars)})
    if not own:
        return {}
    if len(own) == 1 and own[0]["role"] == "other":       # the whole song in one file: not a part of any kind
        own[0].update(role="song", name="")
    audio, loud, quiet = {}, {}, {}
    for st in stems:
        role = str(st.get("role") or "")
        if role and st.get("path") and role not in audio and Path(str(st["path"])).is_file():
            y, rate = sf.read(str(st["path"]), dtype="float32", always_2d=True)
            audio[role] = (y, rate)
            (quiet if st.get("muted_by_default") else loud)[role] = PL.profile(y, rate, bar_s, bars)
    base = _UNDER_BY_BALANCE.get(str(body.get("companion_balance") or remix.get("companion_balance") or "tucked"), 0.0)
    taste = _taste_faders(remix.get("taste"))
    under = {r: base - taste.get(r, 0.0) for r in audio}
    sections = remix.get("sections") or (remix.get("blueprint") or {}).get("sections") or []
    got = PL.place(loud, own, sections, under) if loud else {}
    for role, prof in quiet.items():                      # switched off for now: ready at the right level if it is switched on
        got.update(PL.place({role: prof}, own, sections, under))
    for st in stems:
        role = str(st.get("role") or "")
        if role not in got:
            continue
        r, (y, rate) = got[role], audio[role]
        out = PL.ride(y, rate, bar_s, r["sections"])
        extra = max(0.0, r["gain_db"] - FADER_MAX_DB)     # what the fader has no room for goes into the file
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        extra = min(extra, -0.3 - 20.0 * math.log10(max(1e-9, peak))) if peak * 10 ** (extra / 20.0) > 0.966 else extra
        if out is not y or extra:
            info = sf.info(str(st["path"]))
            out = out * np.float32(10.0 ** (extra / 20.0))
            _write_wav_atomic(st["path"], out[:, 0] if info.channels == 1 else out, rate, info.subtype)
        st["fader_beside_db"] = round(max(-60.0, min(FADER_MAX_DB, r["gain_db"] - extra)), 2)
        st["fader_top_db"] = round(max(st["fader_beside_db"], min(FADER_MAX_DB, r["ceiling_db"] - extra)), 2)
        st["level_words"] = r["words"]
        if st.get("user_fader_db") is None:
            st["fader_db"] = st["fader_beside_db"]            # until the Release Gate has judged it
    return got


def render_blended_stems(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Render 5 studio-grade, LUFS-matched & STFT-unmasked stereo WAV stems in one call.

    Accepts either a pre-built `remix` payload (`body["remix"]` or `body` containing
    `tracks` + `automation`) or builds a remix on the fly via `build_remix(body)`.
    """
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    if not any(body.get(k) not in (None, "", [], {}) for k in _RENDER_STEMS_TRIGGER_KEYS):
        raise ValueError("render_stems requires a remix payload or build parameters")

    sr = max(16000, min(96000, _parse_finite_int(body["sr"], "sr"))) if "sr" in body else 48000

    if DREN is None:
        from hypnomix.app import daw_render as render_mod
    else:
        render_mod = DREN

    # 1. Resolve or build remix payload
    if isinstance(body.get("remix"), dict) and body["remix"].get("tracks"):
        remix = body["remix"]
    elif body.get("tracks") and body.get("automation"):
        remix = body
    else:
        remix = build_remix(body)

    # 2. Gather host song audio paths for real integrated LUFS + STFT spectral unmasking
    host_audio_paths: list[Any] = []
    if isinstance(body.get("host_audio_paths"), list):
        host_audio_paths.extend(body["host_audio_paths"])
    if not host_audio_paths:
        for key in ("harmonic_paths", "drum_paths", "vocal_paths"):
            vals = body.get(key)
            if isinstance(vals, list):
                host_audio_paths.extend(vals)

    host_audio_path = body.get("host_audio_path") or body.get("audio_path")
    session_dir_raw = str(body.get("session_dir") or "").strip()
    if not host_audio_paths and not host_audio_path and session_dir_raw:
        sdir = _expand_path(session_dir_raw)
        if sdir is not None and sdir.is_dir():
            wavs = sorted(sdir.glob("interchange/*/audiofiles/*.wav")) + sorted(sdir.glob("audiofiles/*.wav"))
            for wf in wavs:
                wl = wf.name.lower()
                if any(skip in wl for skip in ("dubstep_drums", "mono_sub_bass", "melodic_wobble", "atmospheric_pad", "risers_fx", "click")):
                    continue
                if separated_stem(wf):
                    continue
                host_audio_paths.append(str(wf))
                if len(host_audio_paths) >= 12:
                    break

    out_dir = body.get("out_dir") or body.get("output_dir")
    render_engine = str(body.get("render_engine") or "vst3").strip().lower()
    remix_blend_pct_eff = max(
        0.0,
        min(
            150.0,
            _soft_float(
                body.get("remix_blend_pct")
                if body.get("remix_blend_pct") is not None
                else remix.get("remix_blend_pct", 100.0),
                100.0,
            ),
        ),
    )

    if render_engine in ("local_ai", "local_ai_audio", "ai_audio"):
        from hypnomix.app import daw_ai_audio as DAA

        allow_sep = bool(body.get("use_separated_stems", remix.get("use_separated_stems", False)))
        ai_src = str(host_audio_path) if host_audio_path and (allow_sep or not separated_stem(host_audio_path)) else None
        if ai_src is None:
            ai_src = next((str(p) for p in host_audio_paths if p and (allow_sep or not separated_stem(p))), None)
        ai_res = DAA.render_local_ai_audio_stem(
            remix=remix,
            host_audio_path=ai_src,
            model_id=str(body.get("ai_model_id") or "musicgen_melody"),
            out_dir=str(out_dir) if out_dir else None,
            sr=sr,
        )
        return _apply_blend_to_local_ai_result(ai_res, remix_blend_pct_eff, render_mod, host_audio_path, host_audio_paths, sr)

    from hypnomix.session import dubstep_synth_styles as DSS

    dubstep_style_key = str(body.get("dubstep_style") or remix.get("dubstep_style") or "").strip()
    dubstep_style_spec = DSS.get_dubstep_style(dubstep_style_key)

    res: dict[str, Any] | None = None
    # Dubstep styles play strictly via HypnoBass + built-in app drums (never third-party VST3 synths)
    if dubstep_style_spec is None and render_engine in ("vst3", "vst", "vst3_pedalboard", "vst_stems"):
        try:
            from hypnomix.app import daw_vst_render as DVR

            res = DVR.render_vst_blended_stems(
                remix=remix,
                host_audio_paths=host_audio_paths or None,
                host_audio_path=str(host_audio_path) if host_audio_path else None,
                out_dir=str(out_dir) if out_dir else None,
                sr=sr,
                remix_blend_pct=remix_blend_pct_eff,
            )
        except Exception:
            res = None

    if res is None:
        res = render_mod.render_remix_stems(
            remix=remix,
            host_audio_paths=host_audio_paths or None,
            host_audio_path=str(host_audio_path) if host_audio_path else None,
            out_dir=str(out_dir) if out_dir else None,
            sr=sr,
            remix_blend_pct=remix_blend_pct_eff,
        )

    # Propagate muted_by_default flags from remix tracks onto rendered stems
    stems_list = res.get("stems") if isinstance(res, dict) and isinstance(res.get("stems"), list) else []
    muted_roles = {
        str(tr.get("role") or "")
        for tr in (remix.get("tracks") or [])
        if isinstance(tr, dict) and tr.get("muted_by_default")
    }
    if muted_roles:
        for st in stems_list:
            if isinstance(st, dict) and str(st.get("role") or "") in muted_roles:
                st["muted_by_default"] = True

    # Render requested sample-flip & reverse-swell stems (preserving ALL vocal harmonies)
    raw_techs = body.get("techniques") if "techniques" in body else remix.get("techniques")
    genre_id_eff = str(remix.get("genre") or body.get("genre") or "dubstep").strip().lower()
    active_techs = _normalize_techniques(raw_techs, genre_id_eff)
    wants_flip_stems = any(t in SAMPLE_FLIP_AUDIO_TECHNIQUES for t in active_techs)

    # the folder the stems are in (the renderers name it `stem_dir`); never Path(""), which is the server's own folder
    # (the one-step Remix sends no out_dir, so its sample flips were written there and HypnoDAW got empty tracks)
    stem_out_dir = None
    if isinstance(res, dict):
        raw_stem_dir = res.get("out_dir") or res.get("stem_dir") or out_dir
        if raw_stem_dir:
            stem_out_dir = Path(str(raw_stem_dir))
        elif stems_list and isinstance(stems_list[0], dict) and stems_list[0].get("path"):
            stem_out_dir = Path(str(stems_list[0]["path"])).parent

    if wants_flip_stems and stem_out_dir is not None:
        try:
            import soundfile as sf
            from hypnomix.app import daw_sample_flip as DSF

            all_host_paths: list[str] = [str(p) for p in host_audio_paths if p]
            if host_audio_path and str(host_audio_path) not in all_host_paths:
                all_host_paths.append(str(host_audio_path))
            # Always include any explicit vocal/harmony paths supplied in body
            explicit_vocal_paths: list[str] = []
            for vk in ("vocal_paths", "harmony_paths"):
                for vp in (body.get(vk) or []):
                    if vp:
                        vp_s = str(vp)
                        if vp_s not in explicit_vocal_paths:
                            explicit_vocal_paths.append(vp_s)
                        if vp_s not in all_host_paths:
                            all_host_paths.append(vp_s)

            fallback_rendered: dict[str, Any] = {}
            for st in stems_list:
                if isinstance(st, dict) and st.get("role") == "pad" and st.get("path"):
                    try:
                        pad_wav, _ = sf.read(str(st["path"]), dtype="float32", always_2d=True)
                        fallback_rendered["pad"] = pad_wav
                    except Exception:
                        pass
                    break

            inst_actions = (
                body.get("instrument_actions")
                if isinstance(body.get("instrument_actions"), dict)
                else remix.get("instrument_actions")
            )
            var_amt = _soft_float(
                body.get("variation_amount")
                if body.get("variation_amount") is not None
                else remix.get("variation_amount", 0.60),
                0.60,
            )
            if var_amt > 1.0:
                var_amt = var_amt / 100.0
            var_amt = max(0.0, min(1.0, var_amt))

            speed_eff = str(body.get("speed_mode") or remix.get("speed_mode") or "medium").strip().lower()
            loop_bars_eff = _soft_int(body.get("loop_length_bars"), 0) or _soft_int(remix.get("loop_length_bars"), 0) or 8
            match_fx_eff = bool(
                body.get("match_original_levels_fx")
                if "match_original_levels_fx" in body
                else remix.get("match_original_levels_fx", True)
            )
            ref_prof_eff = remix.get("reference_profile")
            if not ref_prof_eff and body.get("reference_track_path"):
                ref_prof_eff = DSF.analyze_reference_track(str(body.get("reference_track_path")))

            gen_policy_pre = str(body.get("generation_policy") or remix.get("generation_policy") or "hybrid").strip().lower()
            staged_io_eff = bool(
                body.get("staged_intro_outro")
                if "staged_intro_outro" in body
                else remix.get("staged_intro_outro", True)
            )
            honor_io_eff = bool(
                body.get("honor_intro_outro_fades")
                if "honor_intro_outro_fades" in body
                else remix.get("honor_intro_outro_fades", True)
            )
            sparse_micro_eff = bool(
                body.get("sparse_micro_samples")
                if "sparse_micro_samples" in body
                else remix.get("sparse_micro_samples", True)
            )
            if not bool(body.get("use_separated_stems", remix.get("use_separated_stems", False))):
                own = [p for p in all_host_paths if not separated_stem(p)]
                res["separated_left_out"] = len(all_host_paths) - len(own)
                all_host_paths, explicit_vocal_paths = own, [p for p in explicit_vocal_paths if not separated_stem(p)]
            played = _played_for_render(remix)
            grid_dir = tempfile.TemporaryDirectory(prefix="hypnomix-work-") if played else contextlib.nullcontext()
            with grid_dir as gd:
                if played:                                # cut on the counted beats, then set back to where they were played
                    moved = _on_the_count([*explicit_vocal_paths, *all_host_paths], played, _remix_bpm(remix), sr, gd,
                                          set(explicit_vocal_paths))
                    all_host_paths = [moved[p] for p in all_host_paths if p in moved]
                    explicit_vocal_paths = [moved[p] for p in explicit_vocal_paths if p in moved]
                flip_stems = []
                if all_host_paths or explicit_vocal_paths or fallback_rendered:
                    flip_stems = DSF.render_sample_flip_stems(
                        remix=remix,
                        techniques=active_techs,
                        out_dir=stem_out_dir,
                        host_audio_paths=all_host_paths or None,
                        vocal_paths=explicit_vocal_paths or None,
                        rendered_stems=None if gen_policy_pre == "sample_only" else (fallback_rendered or None),
                        instrument_actions=inst_actions if isinstance(inst_actions, dict) else None,
                        variation_amount=var_amt,
                        sr=sr,
                        loop_length_bars=loop_bars_eff,
                        match_original_levels_fx=match_fx_eff,
                        speed_mode=speed_eff,
                        reference_profile=ref_prof_eff if isinstance(ref_prof_eff, dict) else None,
                        staged_intro_outro=staged_io_eff,
                        sparse_micro_samples=sparse_micro_eff,
                        honor_intro_outro_fades=honor_io_eff,
                    )
                if played:
                    _as_played([st["path"] for st in flip_stems], played, _remix_bpm(remix))
            if flip_stems:
                stems_list.extend(flip_stems)
                res["stems"] = stems_list
                res["sample_flip_stems"] = flip_stems
        except Exception as exc:
            if isinstance(res, dict):
                res["sample_flip_warning"] = str(exc)

    # Strictly enforce user's generation_policy, organic_only & allowed_new_instruments choices
    organic_only_eff = bool(
        body.get("organic_only")
        if "organic_only" in body
        else (not bool(body["add_synth_instruments"]) if "add_synth_instruments" in body else remix.get("organic_only", False))
    )
    gen_policy = str(body.get("generation_policy") or remix.get("generation_policy") or "hybrid").strip().lower()
    raw_allowed = body.get("allowed_new_instruments") if "allowed_new_instruments" in body else remix.get("allowed_new_instruments")
    # In sample_only or organic_only, ignore hidden hybrid instrument chips; in hybrid/full, honour explicit list even if empty []
    allowed_set = (
        {str(x).strip().lower() for x in raw_allowed}
        if (gen_policy != "sample_only" and not organic_only_eff and isinstance(raw_allowed, (list, tuple, set)))
        else None
    )
    sample_flip_roles = {"reverse_pad", "reverse_guitar", "guitar_chops", "beat_shifted", "vocal_chops", "strings_swells"}
    role_to_allowed_key = {
        "drums": "drums",
        "sub_bass": "sub_bass",
        "wobble_bass": "synth_bass",
        "pad": "pads",
        "keys": "keys",
        "strings_swells": "strings",
        "vocal_chops": "vocal_chops",
        "fx": "fx_risers",
        "reverse_guitar": "guitars",
        "guitar_chops": "guitars",
        "beat_shifted": "guitars",
    }
    if stems_list:
        filtered_stems: list[dict[str, Any]] = []
        for st in stems_list:
            role = str(st.get("role") or "").lower()
            if (gen_policy == "sample_only" or organic_only_eff) and role not in sample_flip_roles:
                continue
            if allowed_set is not None:
                mapped = role_to_allowed_key.get(role)
                if mapped and mapped != "guitars" and mapped not in allowed_set:
                    continue
            filtered_stems.append(st)
        stems_list = filtered_stems
        if isinstance(res, dict):
            res["stems"] = stems_list
            if isinstance(res.get("sample_flip_stems"), list):
                kept_paths = {str(s.get("path") or "") for s in stems_list}
                res["sample_flip_stems"] = [s for s in res["sample_flip_stems"] if str(s.get("path") or "") in kept_paths]

    # Apply chosen dubstep synth style (HypnoBass FX + rhythmic automation curve, plus
    # 4-bar stacked riser and 1.5-beat pre-drop pause for explicit opt-in full_drop styles)
    if dubstep_style_spec is not None and stems_list:
        bp_ds = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
        root_name_ds = str(bp_ds.get("root") or body.get("root") or "A")
        try:
            _, root_pc_ds = DG._parse_root(root_name_ds)
        except Exception:
            root_pc_ds = 9
        dubstep_applied = DSS.apply_dubstep_style_to_stems(
            stems_list=stems_list,
            style_key=dubstep_style_spec.key,
            bpm=_remix_bpm(remix),
            bars=max(1, _soft_int(remix.get("bars"), 0) or _soft_int(bp_ds.get("bars"), 0) or 16),
            sr=sr,
            sections=remix.get("sections") or bp_ds.get("sections"),
            root_midi=36 + int(root_pc_ds),
            out_dir=stem_out_dir,
        )
        if isinstance(res, dict):
            res["stems"] = stems_list
            res["dubstep_style"] = dubstep_style_spec.key
            res["dubstep_style_applied"] = dubstep_applied
            res["sound_sources"] = list(dubstep_style_spec.sound_sources)

    # Sample-flip stems join the combined guard: blend slider, then RMS / -1 dBFS peak ceiling over the final list.
    if isinstance(res, dict) and isinstance(res.get("sample_flip_stems"), list) and res["sample_flip_stems"]:
        try:
            stems_list = _guard_flip_stems(
                res, stems_list, remix_blend_pct_eff, render_mod, host_audio_path, host_audio_paths, sr
            )
        except Exception as exc:
            res["sample_flip_guard_warning"] = str(exc)
    elif remix_blend_pct_eff <= 0.0 and isinstance(res, dict):
        stems_list = []
        res["stems"] = []

    # Apply selective structure-aware DJ & transition FX ONLY inside scheduled transition windows
    sel_fx_plan = body.get("selective_fx_plan") if isinstance(body.get("selective_fx_plan"), list) else remix.get("selective_fx_plan")
    if sel_fx_plan is None and isinstance(body.get("selective_fx"), list):
        sel_fx_plan = _build_selective_fx_plan(
            sections=remix.get("sections") or (remix.get("blueprint") or {}).get("sections") or [],
            selective_fx=body.get("selective_fx") or [],
            fx_target_scope=str(body.get("fx_target_scope") or remix.get("fx_target_scope") or "per_section_smart"),
            fx_sparsity=str(body.get("fx_sparsity") or remix.get("fx_sparsity") or "balanced"),
        )
    selective_fx_applied = 0
    if sel_fx_plan and stems_list:
        try:
            import soundfile as sf
            from hypnomix.app import daw_sample_flip as DSF

            bpm_fx = _remix_bpm(remix)
            for st in stems_list:
                if st.get("selective_fx_applied"):
                    continue
                p = st.get("path")
                if not p or not Path(p).is_file():
                    continue
                try:
                    info_in = sf.info(str(p))
                    audio_in, srate_in = sf.read(str(p), always_2d=True)
                    if audio_in.size == 0:
                        continue
                    proc_audio = DSF.apply_selective_structure_fx(
                        audio_in,
                        sr=int(srate_in),
                        bpm=bpm_fx,
                        fx_events=sel_fx_plan,
                        stem_role=str(st.get("role") or ""),
                    )
                    if audio_in.shape[1] == 1:
                        proc_out = proc_audio[:, 0].astype("float32")
                    else:
                        proc_out = proc_audio.astype("float32")
                    sub_out = getattr(info_in, "subtype", None) or "PCM_24"
                    sf.write(str(p), proc_out, int(srate_in), subtype=sub_out)
                    st["selective_fx_applied"] = True
                    selective_fx_applied += 1
                except Exception as stem_exc:
                    if isinstance(res, dict):
                        res["selective_fx_warning"] = str(stem_exc)
        except Exception as exc:
            if isinstance(res, dict):
                res["selective_fx_warning"] = str(exc)

    if isinstance(res, dict):
        res["selective_fx_plan"] = sel_fx_plan or []
        res["selective_fx_applied"] = selective_fx_applied

    if stems_list and str(body.get("level_rule") or remix.get("level_rule") or "beside") == "beside":
        try:
            res["levels"] = _level_beside(stems_list, body, remix, host_audio_paths, host_audio_path, render_mod, sr)
        except Exception as exc:                          # the table of start faders is still there
            res["levels_warning"] = str(exc)

    # Optionally slice all rendered stems into bar-exact Session View scenes
    speed_eff_top = str(body.get("speed_mode") or remix.get("speed_mode") or "medium").strip().lower()
    wants_scenes = bool(
        body.get("add_to_session_scenes")
        if "add_to_session_scenes" in body
        else remix.get("add_to_session_scenes", speed_eff_top == "fast")
    )
    if wants_scenes and stem_out_dir is not None and stems_list:
        try:
            from hypnomix.app import daw_sample_flip as DSF

            rv = max(1, _soft_int(body.get("remix_version"), 0) or _soft_int(remix.get("remix_version"), 0) or 1)
            bpm_eff = _remix_bpm(remix)
            secs_eff = remix.get("sections") or (remix.get("blueprint") or {}).get("sections") or []
            active_stems_for_scenes = [s for s in stems_list if not s.get("muted_by_default")]
            res["scenes"] = DSF.slice_stems_to_scenes(
                stems=active_stems_for_scenes,
                sections=secs_eff,
                bpm=bpm_eff,
                sr=sr,
                out_dir=stem_out_dir,
                version_prefix=f"R{rv}",
            )
        except Exception as exc:
            if isinstance(res, dict):
                res["scenes"] = []
                res["scenes_warning"] = str(exc)

    # Always build a playable 64-pad Push 3 MIDI Sampler instrument for melodic & rhythmic
    # micro-samples (varispeed/glitch/microsample pad hits + editable MIDI notes, not audio clips).
    micro_as_midi = bool(
        body.get("micro_samples_as_midi_sampler")
        if "micro_samples_as_midi_sampler" in body
        else remix.get("micro_samples_as_midi_sampler", True)
    )
    has_micro_tech = bool({"guitar_chops", "vocal_chops"} & {str(t).strip().lower() for t in (active_techs or [])})
    wants_pads = bool(
        body.get("generate_sample_pads")
        if "generate_sample_pads" in body
        else remix.get("generate_sample_pads", True)
    ) or (micro_as_midi and has_micro_tech)
    if wants_pads and stem_out_dir is not None and stems_list:
        try:
            from hypnomix.app import daw_sample_flip as DSF

            rv = max(1, _soft_int(body.get("remix_version"), 0) or _soft_int(remix.get("remix_version"), 0) or 1)
            bpm_eff = _remix_bpm(remix)
            pad_cap = max(16, min(64, _soft_int(body.get("sampler_pad_count"), 0) or _soft_int(remix.get("sampler_pad_count"), 0) or 64))
            active_stems_for_pads = [s for s in stems_list if not s.get("muted_by_default")]
            pads_64 = DSF.extract_sample_pad_slices(
                stems=active_stems_for_pads,
                bpm=bpm_eff,
                sr=sr,
                out_dir=stem_out_dir,
                max_pads=pad_cap,
                version_prefix=f"R{rv}",
            )
            res["sample_pads"] = pads_64
            res["micro_samples_as_midi_sampler"] = micro_as_midi
            if micro_as_midi and pads_64:
                bars_eff = max(4, _soft_int(remix.get("bars"), 0) or _soft_int((remix.get("blueprint") or {}).get("bars"), 0) or 16)
                secs_eff = remix.get("sections") or (remix.get("blueprint") or {}).get("sections") or []
                var_eff = _soft_float(body.get("variation_amount"), _soft_float(remix.get("variation_amount"), 0.65))
                if var_eff > 1.0:
                    var_eff = var_eff / 100.0
                sparse_eff = bool(body.get("sparse_micro_samples", remix.get("sparse_micro_samples", True)))
                res["microsample_midi_notes"] = DSF.build_microsample_midi_sequence(
                    pads=pads_64,
                    bpm=bpm_eff,
                    bars=bars_eff,
                    sections=secs_eff,
                    variation=var_eff,
                    sparse=sparse_eff,
                )
                _ride_micro(res["microsample_midi_notes"], _played_for_render(remix))
                for st in stems_list:
                    if str(st.get("role") or "").lower() in ("guitar_chops", "vocal_chops"):
                        st["midi_sampler_preferred"] = True
        except Exception as exc:
            if isinstance(res, dict):
                res["sample_pads"] = []
                res["sample_pads_warning"] = str(exc)

    if isinstance(res, dict):
        res["techniques"] = active_techs
        res["speed_mode"] = speed_eff_top
        res["generation_policy"] = gen_policy
        res["allow_generative_midi"] = bool(
            body.get("allow_generative_midi", remix.get("allow_generative_midi", gen_policy != "sample_only"))
        )
        e2e_master = bool(body.get("end_to_end_mix_master", remix.get("end_to_end_mix_master", False)))
        res["end_to_end_mix_master"] = e2e_master
        if e2e_master:
            stems_mastered = 0
            ceiling_lin = 10.0 ** (-1.0 / 20.0)  # -1.0 dBFS ceiling
            if stems_list:
                try:
                    import numpy as np
                    import soundfile as sf

                    for st in stems_list:
                        p = st.get("path")
                        if not p or not Path(p).is_file():
                            continue
                        info_m = sf.info(str(p))
                        audio, srate = sf.read(str(p), always_2d=True)
                        if audio.size == 0:
                            continue
                        # DC-block + soft-knee peak ceiling at -1.0 dBFS
                        audio = audio.astype(np.float64, copy=False)
                        audio = audio - np.mean(audio, axis=0, keepdims=True)
                        peak = float(np.max(np.abs(audio)))
                        if peak > ceiling_lin:
                            audio = soft_knee_ceiling(audio, ceiling_lin)
                        out_audio = audio[:, 0] if info_m.channels == 1 else audio
                        sf.write(str(p), out_audio.astype(np.float32), int(srate), subtype=info_m.subtype or "PCM_24")
                        st["mastered"] = True
                        stems_mastered += 1
                except Exception:
                    pass
            res["mix_master_plan"] = {
                "enabled": True,
                "applied": stems_mastered > 0,
                "stems_mastered": stems_mastered,
                "target_lufs": -10.5 if speed_eff_top != "fast" else -11.5,
                "true_peak_db": -1.0,
                "steps": [
                    "gain_stage_and_lufs_calibrate",
                    "vocal_and_harmony_presence_balance",
                    "low_end_sub_kick_mono_phase_check",
                    "bus_glue_compression_and_tonal_tilt",
                    "true_peak_limiting_and_zero_click_verify",
                ],
            }
        res["match_original_levels_fx"] = bool(
            body.get("match_original_levels_fx", remix.get("match_original_levels_fx", True))
        )
        res["loop_length_bars"] = _soft_int(body.get("loop_length_bars"), 0) or _soft_int(remix.get("loop_length_bars"), 0) or 8
        res["keep_vocal_harmonies"] = bool(
            body.get("keep_vocal_harmonies", remix.get("keep_vocal_harmonies", True))
        )
        res["placement_mode"] = str(
            body.get("placement_mode") or remix.get("placement_mode") or "append_after"
        )
        res["remix_version"] = max(1, _soft_int(body.get("remix_version"), 0) or _soft_int(remix.get("remix_version"), 0) or 1)
        res["organic_only"] = organic_only_eff
        res["honor_intro_outro_fades"] = bool(body.get("honor_intro_outro_fades", remix.get("honor_intro_outro_fades", True)))
        res["breakdown_style"] = str(body.get("breakdown_style") or remix.get("breakdown_style") or "auto_vary")
        res["remix_blend_pct"] = round(remix_blend_pct_eff, 1)
        if remix.get("dropout_plan") is not None:
            res["dropout_plan"] = remix.get("dropout_plan")
        if remix.get("reference_profile") is not None:
            res["reference_profile"] = remix.get("reference_profile")
        # The finished stems are judged like a HypnoRemix capture: song + stems at their faders through the Release
        # Gate, then the critic's bounded fader moves, offline, so the panel adds the remix already balanced.
        stub_names: list[str] = []
        if stems_list and body.get("judge_mix", True) is not False:
            stub_check = remix_stub_check()
            res["stub_check"] = stub_check
            if stub_check.get("message"):
                res.setdefault("render_warnings", []).append(stub_check["message"])
            stub_names = list(stub_check.get("names") or [])
            try:
                res["release_gate"] = judge_remix_mix(
                    stems_list, render_mod=render_mod, host_audio_paths=host_audio_paths or None,
                    host_audio_path=host_audio_path,
                    vocal_paths=body.get("vocal_paths") if isinstance(body.get("vocal_paths"), list) else None,
                    host_mix=[x for x in body["host_mix"] if not (isinstance(x, dict) and x.get("replaced"))]
                    if isinstance(body.get("host_mix"), list) else None,
                    sr=sr, balance=body.get("companion_balance") or remix.get("companion_balance") or "tucked",
                    full_song=bool(body.get("full_song")), stubbed_plugins=stub_names,
                    taste_fader_db=_taste_faders(remix.get("taste")))
            except Exception as exc:
                res["release_gate"] = {"ran": False, "reason": f"Release Gate could not run: {exc}"}
    return res


# ---------------------------------------------------------------------------
# Transform Existing Tracks (Insert Genre-Tailored FX Chains, No New Tracks)
# ---------------------------------------------------------------------------

_GENERATED_TRACK_SKIP_TOKENS = (
    "dubstep drums",
    "house drums",
    "dnb breakbeat",
    "lo-fi kit",
    "synthwave drums",
    "trap drums",
    "ambient perc",
    "mono sub-bass",
    "melodic wobble bass",
    "deep house bass",
    "liquid reese bass",
    "warm lo-fi bass",
    "analog outrun bass",
    "808 glide bass",
    "cinematic drone bass",
    "atmospheric pad",
    "risers & fx",
    "master",
    "monitor",
    "auditioner",
    "click",
)


def _classify_existing_track_role(name: str) -> str | None:
    """Classify an existing user track into a musical role, or None if it should be skipped."""
    low = str(name or "").strip().lower()
    if not low or any(tok in low for tok in _GENERATED_TRACK_SKIP_TOKENS):
        return None
    if re.search(r"\b(bass|808|sub)\b", low):
        return "bass"
    if re.search(r"\b(drum|kick|snare|hat|kit|perc|beat|break|tom|cymbal)\b", low):
        return "drums"
    if re.search(r"\b(vox|vocal|voice|lead vox|bgv|harm|sing|choir)\b", low):
        return "vocals"
    if re.search(r"\b(guitar|gtr|acoustic|electric|riff|strum|pluck)\b", low):
        return "guitar"
    if re.search(r"\b(string|violin|cello|viola|orch)\b", low):
        return "strings"
    if re.search(r"\b(key|piano|rhodes|synth|pad|organ|equator|ep|wurl|arp|bell|lead)\b", low):
        return "keys_pad"
    return "other"


# Priority FX recipes per (genre, instrument_role):
# Each entry: {"candidates": [plugin name substrings], "why": str, "params": [{"match": str, "value": float|str}]}
_FX_TRANSFORM_RECIPES: dict[str, dict[str, list[dict[str, Any]]]] = {
    "dubstep": {
        "bass": [
            {
                "candidates": ["BassRift", "Surge XT Effects", "FILT-R", "wolf-shaper", "ACE Compressor"],
                "why": "Splits <150 Hz mono sub and applies tempo-synced dubstep wobble + fold saturation to your real bass.",
                "params": [
                    {"match": "freq_split", "value": 150.0},
                    {"match": "enable_flow", "value": 100.0},
                    {"match": "type_flow", "value": 3.0},      # WOBBLE
                    {"match": "amount_flow", "value": 68.0},
                    {"match": "enable_heat", "value": 100.0},
                    {"match": "type_heat", "value": 2.0},      # FOLD
                    {"match": "amount_heat", "value": 45.0},
                    {"match": "mono_safe_bass", "value": 100.0},
                    {"match": "demud_merge", "value": 40.0},
                    {"match": "maximize_merge", "value": 45.0},
                ],
            },
            {
                "candidates": ["GATE-12", "FILT-R", "ACE EQ"],
                "why": "Adds rhythmic half-time sidechain pump & tight transient carve for dubstep drop energy.",
                "params": [],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Dragonfly", "ACE Reverb"],
                "why": "Transforms dry guitars into lush, cinematic melodic dubstep atmosphere.",
                "params": [{"match": "mix", "value": 0.28}],
            },
            {
                "candidates": ["GATE-12", "FILT-R", "ACE Compressor"],
                "why": "Carves rhythmic half-time sidechain breathing room around the dubstep kick & snare.",
                "params": [],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Dragonfly", "ACE Reverb"],
                "why": "Expands keys/pads into wide, shimmering melodic dubstep wash.",
                "params": [{"match": "mix", "value": 0.35}],
            },
        ],
        "strings": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Dragonfly", "ACE Reverb"],
                "why": "Adds dramatic cinematic dubstep depth to strings.",
                "params": [{"match": "mix", "value": 0.32}],
            },
        ],
        "vocals": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Dragonfly", "ACE Reverb"],
                "why": "Adds ethereal dubstep vocal space & tail throws without muddying the dry vocal.",
                "params": [{"match": "mix", "value": 0.22}],
            },
        ],
        "drums": [
            {
                "candidates": ["wolf-shaper", "ACE Compressor"],
                "why": "Snaps drum transients forward for heavy half-time dubstep punch.",
                "params": [],
            },
        ],
    },
    "house": {
        "bass": [
            {
                "candidates": ["BassRift", "FILT-R", "Surge XT Effects", "ACE Compressor"],
                "why": "Locks sub mono while adding warm deep-house tube drive and lush stereo chorus above 150 Hz.",
                "params": [
                    {"match": "freq_split", "value": 150.0},
                    {"match": "enable_flow", "value": 100.0},
                    {"match": "type_flow", "value": 0.0},      # CHORUS
                    {"match": "amount_flow", "value": 34.0},
                    {"match": "enable_heat", "value": 100.0},
                    {"match": "type_heat", "value": 0.0},      # TUBE
                    {"match": "amount_heat", "value": 32.0},
                    {"match": "mono_safe_bass", "value": 100.0},
                    {"match": "demud_merge", "value": 35.0},
                ],
            },
            {
                "candidates": ["GATE-12", "ACE Compressor"],
                "why": "Classic 4-on-the-floor deep house sidechain pump.",
                "params": [],
            },
        ],
        "guitar": [
            {
                "candidates": ["FILT-R", "GATE-12", "ValhallaSupermassive", "ACE EQ"],
                "why": "Warm resonant filter + 4-on-the-floor house groove pump.",
                "params": [],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["GATE-12", "ValhallaSupermassive", "ACE Reverb"],
                "why": "Pumping deep-house chord wash.",
                "params": [{"match": "mix", "value": 0.26}],
            },
        ],
        "drums": [
            {
                "candidates": ["ACE Compressor"],
                "why": "Tightens house kick/clap groove and club punch.",
                "params": [],
            },
        ],
    },
    "dnb": {
        "bass": [
            {
                "candidates": ["BassRift", "Surge XT Effects", "FILT-R", "wolf-shaper"],
                "why": "Turns your existing bass into a swirling Liquid/Neuro DnB Reese with phased movement & fold drive.",
                "params": [
                    {"match": "freq_split", "value": 160.0},
                    {"match": "enable_flow", "value": 100.0},
                    {"match": "type_flow", "value": 2.0},      # PHASE
                    {"match": "amount_flow", "value": 52.0},
                    {"match": "enable_heat", "value": 100.0},
                    {"match": "type_heat", "value": 2.0},      # FOLD
                    {"match": "amount_heat", "value": 42.0},
                    {"match": "mono_safe_bass", "value": 100.0},
                    {"match": "demud_merge", "value": 42.0},
                ],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Dragonfly", "ACE Reverb"],
                "why": "Liquid DnB wide atmospheric sheen.",
                "params": [{"match": "mix", "value": 0.30}],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "ACE Reverb"],
                "why": "Lush Liquid DnB pad atmosphere.",
                "params": [{"match": "mix", "value": 0.36}],
            },
        ],
        "drums": [
            {
                "candidates": ["ACE Compressor"],
                "why": "Sharpens crisp 2-step breakbeat snare & kick snap.",
                "params": [],
            },
        ],
    },
    "lofi": {
        "bass": [
            {
                "candidates": ["BassRift", "FILT-R", "ACE EQ"],
                "why": "Warms and gently rounds your bass for cozy dusty Lo-Fi chillhop.",
                "params": [
                    {"match": "enable_heat", "value": 100.0},
                    {"match": "type_heat", "value": 0.0},      # TUBE
                    {"match": "amount_heat", "value": 26.0},
                    {"match": "lp_merge", "value": 1800.0},
                    {"match": "mono_safe_bass", "value": 100.0},
                ],
            },
        ],
        "guitar": [
            {
                "candidates": ["FILT-R", "ValhallaSupermassive", "Surge XT Effects", "ACE EQ"],
                "why": "Rolls off harsh highs for warm vintage vinyl/tape Lo-Fi tone.",
                "params": [],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["FILT-R", "ValhallaSupermassive", "ACE Reverb"],
                "why": "Dusty warm Lo-Fi chillhop room & tone shaping.",
                "params": [{"match": "mix", "value": 0.24}],
            },
        ],
        "drums": [
            {
                "candidates": ["wolf-shaper", "ACE Compressor"],
                "why": "Soft tape-style saturation and boom-bap glue.",
                "params": [],
            },
        ],
    },
    "synthwave": {
        "bass": [
            {
                "candidates": ["BassRift", "Surge XT Effects", "FILT-R"],
                "why": "Adds 80s analog chorus thickness & warm tube drive to your bass.",
                "params": [
                    {"match": "enable_flow", "value": 100.0},
                    {"match": "type_flow", "value": 0.0},      # CHORUS
                    {"match": "amount_flow", "value": 42.0},
                    {"match": "enable_heat", "value": 100.0},
                    {"match": "type_heat", "value": 0.0},      # TUBE
                    {"match": "amount_heat", "value": 36.0},
                    {"match": "mono_safe_bass", "value": 100.0},
                ],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Surge XT Effects", "ACE Reverb"],
                "why": "Big neon 80s chorus & cavernous outrun reverb.",
                "params": [{"match": "mix", "value": 0.34}],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "ACE Reverb"],
                "why": "Lush midnight 80s retrowave shimmer.",
                "params": [{"match": "mix", "value": 0.38}],
            },
        ],
        "drums": [
            {
                "candidates": ["ValhallaSupermassive", "ACE Reverb"],
                "why": "Classic 80s big gated snare/drum room.",
                "params": [{"match": "mix", "value": 0.22}],
            },
        ],
    },
    "trap": {
        "bass": [
            {
                "candidates": ["BassRift", "Bass XXL", "wolf-shaper", "ACE Compressor"],
                "why": "Supercharges your bass with saturated 808 tube punch, safe mono sub & maximizer.",
                "params": [
                    {"match": "freq_split", "value": 140.0},
                    {"match": "enable_heat", "value": 100.0},
                    {"match": "type_heat", "value": 0.0},      # TUBE
                    {"match": "amount_heat", "value": 48.0},
                    {"match": "enhance_safe_bass", "value": 65.0},
                    {"match": "mono_safe_bass", "value": 100.0},
                    {"match": "maximize_merge", "value": 55.0},
                ],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "ACE Reverb"],
                "why": "Dark, moody atmospheric trap guitar space.",
                "params": [{"match": "mix", "value": 0.30}],
            },
        ],
        "vocals": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "ACE Reverb"],
                "why": "Atmospheric melodic-trap vocal space.",
                "params": [{"match": "mix", "value": 0.24}],
            },
        ],
        "drums": [
            {
                "candidates": ["wolf-shaper", "ACE Compressor"],
                "why": "Hard-hitting trap kick/snare transient snap.",
                "params": [],
            },
        ],
    },
    "hiphop": {
        "bass": [
            {
                "candidates": ["BassRift", "Bass XXL", "wolf-shaper", "ACE Compressor"],
                "why": "Adds warm punchy boom-bap / 808 tube weight and mono-safe low end.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 38.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["FILT-R", "ValhallaSupermassive", "ACE EQ"],
                "why": "Warm sampled-style tone shaping for Hip-Hop / Boom-Bap.",
                "params": [],
            },
        ],
        "drums": [
            {
                "candidates": ["Transient Shaper", "wolf-shaper", "ACE Compressor"],
                "why": "Classic dusty boom-bap drum smack and glue.",
                "params": [],
            },
        ],
    },
    "rock": {
        "bass": [
            {
                "candidates": ["BassRift", "Neural Amp Modeler", "wolf-shaper", "ACE Compressor"],
                "why": "Adds gritty amp-like rock tube growl while keeping low end tight and mono.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 42.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["Neural Amp Modeler", "wolf-shaper", "ValhallaSupermassive", "ACE Compressor"],
                "why": "Adds classic rock amp saturation, crunch, and arena room depth.",
                "params": [{"match": "mix", "value": 0.22}],
            },
        ],
        "drums": [
            {
                "candidates": ["Transient Shaper", "ACE Compressor", "ValhallaSupermassive"],
                "why": "Punches up acoustic rock kick/snare snap with tight room glue.",
                "params": [],
            },
        ],
    },
    "alternative": {
        "bass": [
            {
                "candidates": ["BassRift", "wolf-shaper", "ACE Compressor"],
                "why": "Adds warm indie overdrive and crisp midrange pick definition.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 34.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "Surge XT Effects", "ACE Reverb"],
                "why": "Adds lush indie/shoegaze chorus and atmospheric spring/hall wash.",
                "params": [{"match": "mix", "value": 0.34}],
            },
        ],
        "drums": [
            {
                "candidates": ["Transient Shaper", "ACE Compressor"],
                "why": "Tight, dry-to-roomy indie rock drum punch.",
                "params": [],
            },
        ],
    },
    "country": {
        "bass": [
            {
                "candidates": ["BassRift", "ACE Compressor", "ACE EQ"],
                "why": "Clean, warm, round country bass leveling with gentle tube warmth.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 20.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Dragonfly", "ACE Reverb", "ACE Compressor"],
                "why": "Warm Nashville slapback/plate shimmer and acoustic sparkle.",
                "params": [{"match": "mix", "value": 0.22}],
            },
        ],
        "vocals": [
            {
                "candidates": ["ValhallaSupermassive", "Dragonfly", "ACE Reverb"],
                "why": "Natural warm plate reverb for upfront country vocals.",
                "params": [{"match": "mix", "value": 0.18}],
            },
        ],
        "drums": [
            {
                "candidates": ["ACE Compressor", "Dragonfly", "ValhallaSupermassive"],
                "why": "Warm Nashville drum bus glue and natural wood room.",
                "params": [],
            },
        ],
    },
    "jazz": {
        "bass": [
            {
                "candidates": ["ACE Compressor", "BassRift", "ACE EQ"],
                "why": "Warm acoustic upright-style low-end leveling and wood resonance.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 14.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["Dragonfly", "ValhallaSupermassive", "ACE Reverb"],
                "why": "Intimate warm jazz club room ambience.",
                "params": [{"match": "mix", "value": 0.20}],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["Dragonfly", "ValhallaSupermassive", "ACE Reverb"],
                "why": "Warm jazz club room for piano/Rhodes comping.",
                "params": [{"match": "mix", "value": 0.22}],
            },
        ],
        "drums": [
            {
                "candidates": ["Dragonfly", "ACE Compressor", "ValhallaSupermassive"],
                "why": "Intimate warm jazz club acoustic drum room.",
                "params": [{"match": "mix", "value": 0.18}],
            },
        ],
    },
    "pop": {
        "bass": [
            {
                "candidates": ["BassRift", "GATE-12", "ACE Compressor"],
                "why": "Radio-ready tight mono sub + clean pop bass presence.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 28.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "GATE-12", "ACE Compressor"],
                "why": "Glossy modern pop width and clean rhythmic pocket.",
                "params": [{"match": "mix", "value": 0.24}],
            },
        ],
        "vocals": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "ACE Reverb"],
                "why": "Bright modern pop vocal sheen & air.",
                "params": [{"match": "mix", "value": 0.20}],
            },
        ],
        "drums": [
            {
                "candidates": ["Transient Shaper", "ACE Compressor"],
                "why": "Crisp radio-ready modern pop drum punch.",
                "params": [],
            },
        ],
    },
    "rnb": {
        "bass": [
            {
                "candidates": ["BassRift", "ACE Compressor"],
                "why": "Silky, deep neo-soul warm low end with smooth mono foundation.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 24.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["ValhallaSupermassive", "Surge XT Effects", "ACE Reverb"],
                "why": "Lush neo-soul chorus & silky stereo room.",
                "params": [{"match": "mix", "value": 0.30}],
            },
        ],
        "guitar": [
            {
                "candidates": ["ValhallaSupermassive", "Surge XT Effects", "ACE Reverb"],
                "why": "Warm glassy R&B guitar chorus & space.",
                "params": [{"match": "mix", "value": 0.26}],
            },
        ],
        "drums": [
            {
                "candidates": ["ACE Compressor", "wolf-shaper"],
                "why": "Silky laid-back neo-soul drum pocket glue.",
                "params": [],
            },
        ],
    },
    "funk": {
        "bass": [
            {
                "candidates": ["BassRift", "FILT-R", "ACE Compressor"],
                "why": "Tight, punchy funk bass compression + resonant envelope bite.",
                "params": [{"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 0.0}, {"match": "amount_heat", "value": 30.0}, {"match": "mono_safe_bass", "value": 100.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["FILT-R", "Surge XT Effects", "ACE Compressor"],
                "why": "Funky auto-filter / phaser groove & crisp 16th-note transient snap.",
                "params": [],
            },
        ],
        "drums": [
            {
                "candidates": ["Transient Shaper", "ACE Compressor"],
                "why": "Tight dry pocket funk drum snap.",
                "params": [],
            },
        ],
    },
    "metal": {
        "bass": [
            {
                "candidates": ["BassRift", "Neural Amp Modeler", "wolf-shaper"],
                "why": "Split-band metal bass grit: clean mono sub + aggressive distorted top clank.",
                "params": [{"match": "freq_split", "value": 180.0}, {"match": "enable_heat", "value": 100.0}, {"match": "type_heat", "value": 2.0}, {"match": "amount_heat", "value": 58.0}, {"match": "mono_safe_bass", "value": 100.0}, {"match": "demud_merge", "value": 45.0}],
            },
        ],
        "guitar": [
            {
                "candidates": ["Neural Amp Modeler", "wolf-shaper", "FILT-R", "ACE Compressor", "ACE EQ"],
                "why": "High-gain metal amp saturation and tight midrange aggression.",
                "params": [],
            },
        ],
        "drums": [
            {
                "candidates": ["Transient Shaper", "wolf-shaper", "ACE Compressor"],
                "why": "Explosive modern metal kick click and snare crack.",
                "params": [],
            },
        ],
    },
    "ambient": {
        "bass": [
            {
                "candidates": ["ValhallaSupermassive", "Starlight", "BassRift", "ACE Reverb"],
                "why": "Blends your bass into a deep, enveloping cinematic ambient drone.",
                "params": [{"match": "mix", "value": 0.32}],
            },
        ],
        "guitar": [
            {
                "candidates": ["Starlight", "ValhallaSupermassive", "Dragonfly", "ACE Reverb"],
                "why": "Transforms guitars into massive, infinite cinematic shimmer clouds.",
                "params": [{"match": "mix", "value": 0.52}],
            },
        ],
        "keys_pad": [
            {
                "candidates": ["Starlight", "ValhallaSupermassive", "Dragonfly", "ACE Reverb"],
                "why": "Expansive cinematic shimmer & ambient drift.",
                "params": [{"match": "mix", "value": 0.55}],
            },
        ],
        "strings": [
            {
                "candidates": ["Starlight", "ValhallaSupermassive", "Dragonfly", "ACE Reverb"],
                "why": "Orchestral cinematic hall & shimmer wash.",
                "params": [{"match": "mix", "value": 0.48}],
            },
        ],
        "vocals": [
            {
                "candidates": ["Starlight", "ValhallaSupermassive", "ACE Reverb"],
                "why": "Dreamy ethereal ambient vocal halo.",
                "params": [{"match": "mix", "value": 0.38}],
            },
        ],
    },
}


def _match_available_plugin(candidates: list[str], available: list[dict[str, Any]]) -> dict[str, Any] | None:
    for cand in candidates:
        cl = cand.lower()
        for pl in available:
            pname = str(pl.get("name") or "").lower()
            if cl in pname:
                return pl
    return None


def build_track_fx_transform_plan(body: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build a genre-tailored FX plugin insert plan for existing session tracks (no new tracks created).

    Works across all 7 genres (`dubstep`, `house`, `dnb`, `lofi`, `synthwave`, `trap`, `ambient`)
    and matches against the user's actually-installed plugins.
    """
    body = body if isinstance(body, dict) else {}
    genre_id = str(body.get("genre") or "dubstep").strip().lower()
    if genre_id not in GENRE_PROFILES:
        genre_id = "dubstep"
    g_spec = GENRE_PROFILES[genre_id]
    recipes_for_genre = _FX_TRANSFORM_RECIPES.get(genre_id, _FX_TRANSFORM_RECIPES["dubstep"])

    raw_tracks = body.get("tracks") if isinstance(body.get("tracks"), list) else []
    available = body.get("available_plugins") if isinstance(body.get("available_plugins"), list) else []

    tracks_out: list[dict[str, Any]] = []
    total_inserts = 0

    for tr in raw_tracks:
        if not isinstance(tr, dict):
            continue
        tid = str(tr.get("id") or "")
        tname = str(tr.get("name") or "").strip()
        tkind = str(tr.get("kind") or "audio").strip().lower()
        if tkind in ("bus", "master", "return", "folder"):
            continue
        role = _classify_existing_track_role(tname)
        if not role:
            continue

        existing_devs = {str(d).lower() for d in (tr.get("devices") or [])}
        slots = recipes_for_genre.get(role) or recipes_for_genre.get("keys_pad") or recipes_for_genre.get("guitar") or []
        inserts: list[dict[str, Any]] = []
        used_names: set[str] = set()

        for slot in slots:
            matched = _match_available_plugin(slot["candidates"], available)
            if matched is None:
                continue
            pname = str(matched.get("name") or "")
            pl_low = pname.lower()
            if pl_low in used_names or any(pl_low in ex for ex in existing_devs):
                continue
            used_names.add(pl_low)
            inserts.append({
                "plugin_name": pname,
                "pluginId": matched.get("pluginId") or "",
                "uniqueId": matched.get("uniqueId") or "",
                "type": matched.get("type") or "",
                "why": slot["why"],
                "params": list(slot.get("params") or []),
            })
            total_inserts += 1

        if inserts:
            tracks_out.append({
                "track_id": tid,
                "track_name": tname,
                "role": role,
                "inserts": inserts,
            })

    return {
        "ok": True,
        "genre": genre_id,
        "genre_label": g_spec["label"],
        "tracks_transformed": tracks_out,
        "total_tracks": len(tracks_out),
        "total_inserts": total_inserts,
    }
