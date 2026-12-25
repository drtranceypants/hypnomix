"""Custom MIDI Instrument & FX Device Builder for HypnoDAW.

Powers BOTH entry points with one quality-first, schema-grounded engine:
  1. Natural language in the AI Assistant (``studio_control`` actions ``custom_device_plan`` / ``custom_device_build``)
  2. The ``+ Custom Instrument / FX`` guided modal in the DAW UI (``/api/daw/custom-device/*``)

Design principles:
  - **Quality-first generative patch building:** Starts from curated sound-design archetypes,
    dynamically queries ``hypnomix.store.ai_registry`` for top-rated (``>= 4.6★``, ``popularity >= 80``)
    Store upgrades that genuinely improve sonic quality, lets the user decline for instant built-in speed,
    grounds every parameter write against live ``plugin_get_description`` ranges, wraps the chain into an
    8-Macro Rack, verifies audibility/headroom, and saves the custom device into ``daw_chains`` so it acts
    like a reusable user instrument/FX plugin.
  - **Hardware controller auto-mapping ready:** Every custom device exposes 8 musical Macro Knobs with
    clean labels and safe min/max ranges so Push 2/3 and major MIDI controllers auto-bind via Blue-Hand
    focus follow + DJ Mode context switching.
"""
from __future__ import annotations

import copy
import re
from typing import Any

from hypnomix.app import surge_wtscript as SWT
from hypnomix.store import ai_registry as AIR

# Common built-in Ardour / Hypno Suite device unique IDs
_ACE_EQ = "urn:ardour:a-eq"
_ACE_COMP = "urn:ardour:a-comp#stereo"
_ACE_REVERB = "urn:ardour:a-reverb"
_ACE_DELAY = "urn:ardour:a-delay"
_HYPNOBASS = "urn:hypnomix:bass"
_HYPNO_DUBSTEP = "HypnoMix Dubstep"
_HYPNO_ENTRANCER = "The Entrancer"
_HYPNO_HYPNOTIZER = "urn:hypnomix:hypnotizer"
_HYPNO_SAMPLER = "urn:hypnomix:sampler"
_HYPNO_RACK = "urn:hypnomix:rack"


def _macro(idx: int, name: str, device: str, param: str, lo: float, hi: float, default: float, unit: str = "%") -> dict[str, Any]:
    return {
        "index": idx,
        "name": name,
        "target_device": device,
        "target_param": param,
        "min": lo,
        "max": hi,
        "default": default,
        "unit": unit,
    }


def _dev(name: str, unique_id: str, params: dict[str, Any], fmt: str = "lv2", role: str = "fx") -> dict[str, Any]:
    return {
        "name": name,
        "unique_id": unique_id,
        "format": fmt,
        "role": role,
        "bypassed": False,
        "params": params,
    }


# 2-bar audition patterns (semitone offsets from root note, beat start, duration, velocity)
AUDITION_PATTERNS: dict[str, list[dict[str, Any]]] = {
    "dubstep_bass": [
        {"offset": 0, "beat": 0.0, "dur": 1.75, "vel": 118},
        {"offset": 0, "beat": 2.0, "dur": 0.75, "vel": 112},
        {"offset": 3, "beat": 3.0, "dur": 0.75, "vel": 115},
        {"offset": 0, "beat": 4.0, "dur": 1.5, "vel": 120},
        {"offset": 5, "beat": 5.5, "dur": 0.5, "vel": 110},
        {"offset": 3, "beat": 6.0, "dur": 1.0, "vel": 114},
        {"offset": -2, "beat": 7.0, "dur": 0.85, "vel": 116},
    ],
    "analog_chords": [
        {"offset": 0, "beat": 0.0, "dur": 3.75, "vel": 96},
        {"offset": 3, "beat": 0.0, "dur": 3.75, "vel": 90},
        {"offset": 7, "beat": 0.0, "dur": 3.75, "vel": 92},
        {"offset": 10, "beat": 0.0, "dur": 3.75, "vel": 86},
        {"offset": -4, "beat": 4.0, "dur": 3.75, "vel": 94},
        {"offset": 0, "beat": 4.0, "dur": 3.75, "vel": 90},
        {"offset": 3, "beat": 4.0, "dur": 3.75, "vel": 88},
        {"offset": 7, "beat": 4.0, "dur": 3.75, "vel": 86},
    ],
    "acid_line": [
        {"offset": 0, "beat": 0.0, "dur": 0.4, "vel": 115},
        {"offset": 0, "beat": 0.75, "dur": 0.35, "vel": 92},
        {"offset": 12, "beat": 1.5, "dur": 0.45, "vel": 122},
        {"offset": 7, "beat": 2.25, "dur": 0.45, "vel": 100},
        {"offset": 3, "beat": 3.0, "dur": 0.6, "vel": 110},
        {"offset": 0, "beat": 4.0, "dur": 0.45, "vel": 118},
        {"offset": 10, "beat": 5.0, "dur": 0.45, "vel": 112},
        {"offset": 7, "beat": 6.0, "dur": 0.45, "vel": 102},
        {"offset": 5, "beat": 7.0, "dur": 0.7, "vel": 116},
    ],
    "lead_arp": [
        {"offset": 0, "beat": 0.0, "dur": 0.45, "vel": 105},
        {"offset": 3, "beat": 0.5, "dur": 0.45, "vel": 98},
        {"offset": 7, "beat": 1.0, "dur": 0.45, "vel": 104},
        {"offset": 12, "beat": 1.5, "dur": 0.9, "vel": 112},
        {"offset": 10, "beat": 2.5, "dur": 0.45, "vel": 100},
        {"offset": 7, "beat": 3.0, "dur": 0.9, "vel": 106},
        {"offset": 5, "beat": 4.0, "dur": 0.45, "vel": 102},
        {"offset": 7, "beat": 4.5, "dur": 0.45, "vel": 100},
        {"offset": 12, "beat": 5.0, "dur": 0.9, "vel": 114},
        {"offset": 15, "beat": 6.0, "dur": 1.75, "vel": 116},
    ],
    "drums_groove": [
        {"offset": 0, "beat": 0.0, "dur": 0.25, "vel": 118},   # Kick C1 (36)
        {"offset": 6, "beat": 0.5, "dur": 0.2, "vel": 82},     # Closed hat F#1 (42)
        {"offset": 2, "beat": 1.0, "dur": 0.25, "vel": 108},   # Snare D1 (38)
        {"offset": 6, "beat": 1.5, "dur": 0.2, "vel": 88},
        {"offset": 0, "beat": 2.0, "dur": 0.25, "vel": 115},
        {"offset": 0, "beat": 2.5, "dur": 0.25, "vel": 98},
        {"offset": 2, "beat": 3.0, "dur": 0.25, "vel": 112},
        {"offset": 10, "beat": 3.5, "dur": 0.35, "vel": 92},   # Open hat A#1 (46)
    ],
}

ROOT_MIDI = {
    "c": 48, "c#": 49, "db": 49, "d": 50, "d#": 51, "eb": 51,
    "e": 52, "f": 53, "f#": 54, "gb": 54, "g": 55, "g#": 56, "ab": 56,
    "a": 57, "a#": 58, "bb": 58, "b": 59,
}


# Curated high-craft Sound-Design Archetypes (Instruments + Custom FX Racks)
ARCHETYPES: list[dict[str, Any]] = [
    {
        "id": "dubstep_growl",
        "name": "Dubstep Growl Bass",
        "kind": "instrument_rack",
        "category": "bass",
        "description": "Heavy talking dubstep bass with mono sub protection, synced wobble filter, vowel formant growl, OTT punch, and dub throw delay.",
        "keywords": ("dubstep", "growl", "wobble", "wub", "skrillex", "excision", "brostep", "yoi", "riddim", "tearout", "filthy", "dirty bass"),
        "store_tags": ("wavetable", "fm", "distortion", "ott", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "dubstep_growl",
        "root_octave_shift": -12,
        "audition_pattern": "dubstep_bass",
        "dj_mode_rack": "dubstep",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.48, "Sub": 0.72, "Cutoff": 0.62, "Resonance": 0.35}, fmt="clap", role="instrument"),
            _dev("HypnoMix Dubstep", _HYPNO_DUBSTEP, {"Wobble": 0.85, "Formant": 0.78, "Vowel": 0.45, "Grit": 0.55, "OTT": 0.68, "Sub Weight": 0.6, "Dub Delay": 0.16, "Mix": 1.0}, fmt="lua", role="fx"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 30.0, "Frequency 1": 55.0, "Gain 1": 1.5, "Frequency 3": 2400.0, "Gain 3": 2.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Wobble Rate", "HypnoMix Dubstep", "Wobble", 0.0, 1.0, 0.75),
            _macro(1, "Filter Cutoff", "HypnoBass", "Cutoff", 0.12, 0.95, 0.62),
            _macro(2, "Vowel / Growl", "HypnoMix Dubstep", "Vowel", 0.0, 1.0, 0.45),
            _macro(3, "Grit / Fold", "HypnoMix Dubstep", "Grit", 0.0, 0.9, 0.55),
            _macro(4, "OTT Squash", "HypnoMix Dubstep", "OTT", 0.0, 0.92, 0.68),
            _macro(5, "Sub Weight", "HypnoMix Dubstep", "Sub Weight", 0.2, 0.95, 0.60),
            _macro(6, "Comb / Metal", "HypnoMix Dubstep", "Comb", 0.0, 0.85, 0.15),
            _macro(7, "Dub Throw", "HypnoMix Dubstep", "Dub Delay", 0.0, 0.65, 0.16),
        ],
        "target_metrics": {"min_rms_db": -36.0, "max_peak_db": -0.5, "want_sub": True},
    },
    {
        "id": "classic_analog_synth",
        "name": "Classic Analog Poly Synth",
        "kind": "instrument_rack",
        "category": "synth",
        "description": "Warm 80s analog polysynth with lush chorus width, musical low-pass filter sweep, gentle tape warmth, and plate space.",
        "keywords": ("classic synth", "analog", "poly", "polysynth", "brass synth", "80s", "synthwave", "retro", "warm synth", "vintage synth"),
        "store_tags": ("analog", "subtractive", "chorus", "tape", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "analog_brass",
        "root_octave_shift": 0,
        "audition_pattern": "analog_chords",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.22, "Sub": 0.25, "Cutoff": 0.68, "Resonance": 0.22}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 110.0, "Frequency 2": 320.0, "Gain 2": 1.2, "Frequency H": 9000.0, "Gain H": 1.5}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 8, "Dotted": 1, "Dry/Wet": 18.0, "Feedback": 32.0, "LPF": 5500.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.24, "Room size": 0.68}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Filter Cutoff", "HypnoBass", "Cutoff", 0.15, 0.96, 0.68),
            _macro(1, "Resonance", "HypnoBass", "Resonance", 0.0, 0.78, 0.22),
            _macro(2, "Analog Drive", "HypnoBass", "Drive", 0.0, 0.75, 0.22),
            _macro(3, "Sub Body", "HypnoBass", "Sub", 0.0, 0.85, 0.25),
            _macro(4, "High Air", "ACE EQ", "Gain H", -4.0, 6.0, 1.5, "dB"),
            _macro(5, "Warm Mid", "ACE EQ", "Gain 2", -4.0, 5.0, 1.2, "dB"),
            _macro(6, "Echo Mix", "ACE Delay", "Dry/Wet", 0.0, 55.0, 18.0),
            _macro(7, "Space Reverb", "ACE Reverb", "Blend", 0.0, 0.7, 0.24),
        ],
        "target_metrics": {"min_rms_db": -38.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "juno_warm_pad",
        "name": "Warm Juno Chorus Pad",
        "kind": "instrument_rack",
        "category": "synth",
        "description": "Wide, dreamy analog pad with silky high-pass cleanup, dotted-eighth echoes, and cavernous hall reverb.",
        "keywords": ("juno", "pad", "lush", "dreamy", "atmos", "atmosphere", "ambient", "evolving", "shoegaze", "washy", "cinema"),
        "store_tags": ("analog", "chorus", "reverb", "mpe", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "velvet_pad",
        "root_octave_shift": 0,
        "audition_pattern": "analog_chords",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.15, "Sub": 0.2, "Cutoff": 0.54, "Resonance": 0.18}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 180.0, "Frequency 3": 2600.0, "Gain 3": -1.2, "Frequency H": 10000.0, "Gain H": 1.8}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 8, "Dotted": 1, "Dry/Wet": 24.0, "Feedback": 38.0, "LPF": 4800.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.42, "Room size": 0.85}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Brightness", "HypnoBass", "Cutoff", 0.15, 0.92, 0.54),
            _macro(1, "Filter Peak", "HypnoBass", "Resonance", 0.0, 0.65, 0.18),
            _macro(2, "Tape Warmth", "HypnoBass", "Drive", 0.0, 0.6, 0.15),
            _macro(3, "Low Cut", "ACE EQ", "High Pass Frequency", 80.0, 420.0, 180.0, "Hz"),
            _macro(4, "Shimmer Air", "ACE EQ", "Gain H", -3.0, 6.0, 1.8, "dB"),
            _macro(5, "Echo Mix", "ACE Delay", "Dry/Wet", 0.0, 60.0, 24.0),
            _macro(6, "Room Size", "ACE Reverb", "Room size", 0.3, 0.98, 0.85),
            _macro(7, "Reverb Wash", "ACE Reverb", "Blend", 0.05, 0.8, 0.42),
        ],
        "target_metrics": {"min_rms_db": -40.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "acid_303_bass",
        "name": "Acid 303 Squelch Bass",
        "kind": "instrument_rack",
        "category": "bass",
        "description": "Resonant squelchy acid bassline with aggressive filter sweep, tube overdrive, and tight tempo-synced slap delay.",
        "keywords": ("acid", "303", "squelch", "tb-303", "tb303", "techno bass", "psy", "trance bass", "resonant bass"),
        "store_tags": ("analog", "subtractive", "filter", "distortion", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "acid_303",
        "root_octave_shift": -12,
        "audition_pattern": "acid_line",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.62, "Sub": 0.45, "Cutoff": 0.46, "Resonance": 0.72}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 38.0, "Frequency 3": 1800.0, "Gain 3": 2.5}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 16, "Dotted": 0, "Dry/Wet": 16.0, "Feedback": 28.0, "LPF": 5000.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Cutoff Sweep", "HypnoBass", "Cutoff", 0.1, 0.95, 0.46),
            _macro(1, "Acid Squelch", "HypnoBass", "Resonance", 0.15, 0.9, 0.72),
            _macro(2, "Overdrive", "HypnoBass", "Drive", 0.0, 0.92, 0.62),
            _macro(3, "Sub Anchor", "HypnoBass", "Sub", 0.0, 0.85, 0.45),
            _macro(4, "Bite 1.8k", "ACE EQ", "Gain 3", -3.0, 6.0, 2.5, "dB"),
            _macro(5, "Delay Mix", "ACE Delay", "Dry/Wet", 0.0, 50.0, 16.0),
            _macro(6, "Delay Fdbk", "ACE Delay", "Feedback", 0.0, 72.0, 28.0),
            _macro(7, "Delay Tone", "ACE Delay", "LPF", 1200.0, 10000.0, 5000.0, "Hz"),
        ],
        "target_metrics": {"min_rms_db": -36.0, "max_peak_db": -0.5, "want_sub": True},
    },
    {
        "id": "reese_neuro_bass",
        "name": "Dark Reese / Neuro Bass",
        "kind": "instrument_rack",
        "category": "bass",
        "description": "Thick detuned Reese bass with sub-split protection, phased movement, midrange crunch, and firm bus compression.",
        "keywords": ("reese", "neuro", "dnb", "drum and bass", "liquid bass", "dark bass", "moving bass", "sub bass"),
        "store_tags": ("wavetable", "subtractive", "distortion", "filter", "chorus", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "reese_sub",
        "root_octave_shift": -12,
        "audition_pattern": "dubstep_bass",
        "dj_mode_rack": "dubstep",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.44, "Sub": 0.78, "Cutoff": 0.52, "Resonance": 0.34}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 28.0, "Frequency 1": 52.0, "Gain 1": 1.8, "Frequency 2": 280.0, "Gain 2": -1.5, "Frequency 3": 1400.0, "Gain 3": 2.2}, fmt="lv2", role="fx"),
            _dev("ACE Compressor (stereo)", _ACE_COMP, {"Attack": 15.0, "Release": 90.0, "Ratio": 4.0, "Threshold": -16.0, "Makeup": 2.5, "Mix": 100.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Filter Motion", "HypnoBass", "Cutoff", 0.12, 0.92, 0.52),
            _macro(1, "Notch Peak", "HypnoBass", "Resonance", 0.0, 0.8, 0.34),
            _macro(2, "Neuro Grit", "HypnoBass", "Drive", 0.0, 0.9, 0.44),
            _macro(3, "Sub Weight", "HypnoBass", "Sub", 0.2, 0.95, 0.78),
            _macro(4, "Mud Cut", "ACE EQ", "Gain 2", -6.0, 2.0, -1.5, "dB"),
            _macro(5, "Mid Snarl", "ACE EQ", "Gain 3", -2.0, 6.0, 2.2, "dB"),
            _macro(6, "Comp Drive", "ACE Compressor (stereo)", "Threshold", -28.0, -6.0, -16.0, "dB"),
            _macro(7, "Makeup", "ACE Compressor (stereo)", "Makeup", 0.0, 8.0, 2.5, "dB"),
        ],
        "target_metrics": {"min_rms_db": -36.0, "max_peak_db": -0.5, "want_sub": True},
    },
    {
        "id": "trance_supersaw",
        "name": "Euphoric Trance Supersaw",
        "kind": "instrument_rack",
        "category": "synth",
        "description": "Anthemic wide supersaw lead/chords with crisp high shelf, dotted-eighth ping-pong feel, and euphoric hall tail.",
        "keywords": ("supersaw", "trance", "euphoric", "edm lead", "festival", "anthem", "pluck", "arp", "uplifting", "lead synth"),
        "store_tags": ("wavetable", "subtractive", "reverb", "delay", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "euphoric_lead",
        "root_octave_shift": 0,
        "audition_pattern": "lead_arp",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.28, "Sub": 0.15, "Cutoff": 0.78, "Resonance": 0.2}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 160.0, "Frequency H": 8500.0, "Gain H": 2.5}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 8, "Dotted": 1, "Dry/Wet": 26.0, "Feedback": 42.0, "LPF": 6800.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.34, "Room size": 0.82}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Saw Cutoff", "HypnoBass", "Cutoff", 0.18, 0.98, 0.78),
            _macro(1, "Resonance", "HypnoBass", "Resonance", 0.0, 0.72, 0.2),
            _macro(2, "Saturate", "HypnoBass", "Drive", 0.0, 0.75, 0.28),
            _macro(3, "Low Cut", "ACE EQ", "High Pass Frequency", 80.0, 380.0, 160.0, "Hz"),
            _macro(4, "Bright Air", "ACE EQ", "Gain H", -2.0, 6.0, 2.5, "dB"),
            _macro(5, "Dotted Echo", "ACE Delay", "Dry/Wet", 0.0, 60.0, 26.0),
            _macro(6, "Echo Tail", "ACE Delay", "Feedback", 0.0, 75.0, 42.0),
            _macro(7, "Hall Reverb", "ACE Reverb", "Blend", 0.0, 0.75, 0.34),
        ],
        "target_metrics": {"min_rms_db": -36.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "fm_electric_keys",
        "name": "Glassy FM Electric Keys",
        "kind": "instrument_rack",
        "category": "keys",
        "description": "Bell-bright FM electric piano & keys with smooth dynamics, warm midrange polish, and stereo studio room.",
        "keywords": ("fm", "dx", "six operator", "rhodes", "electric piano", "ep", "keys", "bell", "glassy", "piano", "clav", "organ"),
        "store_tags": ("fm", "piano", "sfz", "chorus", "reverb", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "glass_keys",
        "root_octave_shift": 0,
        "audition_pattern": "analog_chords",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.12, "Sub": 0.1, "Cutoff": 0.72, "Resonance": 0.16}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 90.0, "Frequency 2": 350.0, "Gain 2": -1.0, "Frequency H": 7500.0, "Gain H": 2.0}, fmt="lv2", role="fx"),
            _dev("ACE Compressor (stereo)", _ACE_COMP, {"Attack": 18.0, "Release": 140.0, "Ratio": 2.5, "Threshold": -20.0, "Makeup": 2.0, "Mix": 100.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.22, "Room size": 0.58}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Bell Tone", "HypnoBass", "Cutoff", 0.2, 0.96, 0.72),
            _macro(1, "Tine Bite", "HypnoBass", "Resonance", 0.0, 0.65, 0.16),
            _macro(2, "Amp Warmth", "HypnoBass", "Drive", 0.0, 0.65, 0.12),
            _macro(3, "Boxiness", "ACE EQ", "Gain 2", -5.0, 3.0, -1.0, "dB"),
            _macro(4, "Sparkle", "ACE EQ", "Gain H", -3.0, 6.0, 2.0, "dB"),
            _macro(5, "Dynamics", "ACE Compressor (stereo)", "Threshold", -30.0, -8.0, -20.0, "dB"),
            _macro(6, "Room Size", "ACE Reverb", "Room size", 0.2, 0.9, 0.58),
            _macro(7, "Space Mix", "ACE Reverb", "Blend", 0.0, 0.65, 0.22),
        ],
        "target_metrics": {"min_rms_db": -38.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "lofi_tape_keys",
        "name": "Dusty Lo-Fi Tape Keys",
        "kind": "instrument_rack",
        "category": "keys",
        "description": "Warm rolled-off lo-fi keys with soft tape saturation, gentle compression, and cozy vintage room.",
        "keywords": ("lofi", "lo-fi", "chillhop", "dusty", "tape keys", "nostalgic", "wobbly", "cassette", "vinyl"),
        "store_tags": ("tape", "saturation", "piano", "sfz", "reverb", "filter"),
        "store_feature": "custom_instrument",
        "mpe_patch": "felt_keys",
        "root_octave_shift": 0,
        "audition_pattern": "analog_chords",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.36, "Sub": 0.15, "Cutoff": 0.42, "Resonance": 0.14}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 120.0, "Frequency 2": 420.0, "Gain 2": 1.5, "Frequency H": 4200.0, "Gain H": -3.5}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 4, "Dotted": 0, "Dry/Wet": 16.0, "Feedback": 30.0, "LPF": 2800.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.25, "Room size": 0.52}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Tape Dark", "HypnoBass", "Cutoff", 0.15, 0.85, 0.42),
            _macro(1, "Tape Sat", "HypnoBass", "Drive", 0.05, 0.8, 0.36),
            _macro(2, "Warmth 420", "ACE EQ", "Gain 2", -3.0, 5.0, 1.5, "dB"),
            _macro(3, "High Roll", "ACE EQ", "Gain H", -8.0, 2.0, -3.5, "dB"),
            _macro(4, "Low Cut", "ACE EQ", "High Pass Frequency", 60.0, 320.0, 120.0, "Hz"),
            _macro(5, "Tape Echo", "ACE Delay", "Dry/Wet", 0.0, 50.0, 16.0),
            _macro(6, "Echo Dark", "ACE Delay", "LPF", 1000.0, 6500.0, 2800.0, "Hz"),
            _macro(7, "Cozy Room", "ACE Reverb", "Blend", 0.0, 0.65, 0.25),
        ],
        "target_metrics": {"min_rms_db": -38.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "sub_808_bass",
        "name": "Punchy Trap 808 Sub",
        "kind": "instrument_rack",
        "category": "bass",
        "description": "Chest-rattling 808 sub bass with controllable harmonic saturation so it cuts through laptop & phone speakers.",
        "keywords": ("808", "trap", "hip hop bass", "sub", "boom", "drill", "glide bass", "kick bass"),
        "store_tags": ("kick", "distortion", "saturation", "synth", "compressor"),
        "store_feature": "custom_instrument",
        "mpe_patch": "sub_808",
        "root_octave_shift": -12,
        "audition_pattern": "dubstep_bass",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.4, "Sub": 0.9, "Cutoff": 0.38, "Resonance": 0.12}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 26.0, "Frequency 1": 50.0, "Gain 1": 2.0, "Frequency 2": 180.0, "Gain 2": 1.2}, fmt="lv2", role="fx"),
            _dev("ACE Compressor (stereo)", _ACE_COMP, {"Attack": 18.0, "Release": 85.0, "Ratio": 4.0, "Threshold": -15.0, "Makeup": 2.0, "Mix": 100.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "808 Drive", "HypnoBass", "Drive", 0.0, 0.9, 0.4),
            _macro(1, "Sub Level", "HypnoBass", "Sub", 0.3, 1.0, 0.9),
            _macro(2, "Tone LPF", "HypnoBass", "Cutoff", 0.12, 0.85, 0.38),
            _macro(3, "Punch Peak", "HypnoBass", "Resonance", 0.0, 0.55, 0.12),
            _macro(4, "50Hz Weight", "ACE EQ", "Gain 1", -3.0, 5.0, 2.0, "dB"),
            _macro(5, "Phone Cut", "ACE EQ", "Gain 2", -3.0, 5.0, 1.2, "dB"),
            _macro(6, "Punch Comp", "ACE Compressor (stereo)", "Threshold", -26.0, -6.0, -15.0, "dB"),
            _macro(7, "Output Gain", "ACE Compressor (stereo)", "Makeup", 0.0, 7.0, 2.0, "dB"),
        ],
        "target_metrics": {"min_rms_db": -36.0, "max_peak_db": -0.5, "want_sub": True},
    },
    {
        "id": "custom_drum_kit",
        "name": "Punchy Custom Drum Kit",
        "kind": "instrument_rack",
        "category": "drums",
        "description": "Playable MIDI drum sampler with parallel bus glue compression and low/high punch shaping.",
        "keywords": ("drum kit", "drums", "percussion", "beat", "kick", "snare", "kit", "drum machine", "909"),
        "store_tags": ("drums", "kick", "sampler", "one-shots", "compressor"),
        "store_feature": "drums",
        "mpe_patch": None,
        "root_octave_shift": -12,
        "audition_pattern": "drums_groove",
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("HypnoMix Sampler", _HYPNO_SAMPLER, {}, fmt="clap", role="instrument"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 30.0, "Frequency 1": 62.0, "Gain 1": 1.8, "Frequency 2": 380.0, "Gain 2": -1.8, "Frequency 4": 5500.0, "Gain 4": 1.8}, fmt="lv2", role="fx"),
            _dev("ACE Compressor (stereo)", _ACE_COMP, {"Attack": 25.0, "Release": 95.0, "Ratio": 4.0, "Threshold": -16.0, "Makeup": 2.5, "Mix": 65.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Kick Punch", "ACE EQ", "Gain 1", -4.0, 6.0, 1.8, "dB"),
            _macro(1, "Boxy Cut", "ACE EQ", "Gain 2", -6.0, 3.0, -1.8, "dB"),
            _macro(2, "Snare Snap", "ACE EQ", "Gain 4", -4.0, 6.0, 1.8, "dB"),
            _macro(3, "Glue Comp", "ACE Compressor (stereo)", "Threshold", -28.0, -4.0, -16.0, "dB"),
            _macro(4, "Parallel Mix", "ACE Compressor (stereo)", "Mix", 0.0, 100.0, 65.0),
            _macro(5, "Attack Punch", "ACE Compressor (stereo)", "Attack", 5.0, 50.0, 25.0, "ms"),
            _macro(6, "Release", "ACE Compressor (stereo)", "Release", 40.0, 220.0, 95.0, "ms"),
            _macro(7, "Bus Makeup", "ACE Compressor (stereo)", "Makeup", 0.0, 8.0, 2.5, "dB"),
        ],
        "target_metrics": {"min_rms_db": -38.0, "max_peak_db": -0.5, "want_sub": True},
    },
    {
        "id": "dubstep_fx_rack",
        "name": "Dubstep Wobble & Growl FX Rack",
        "kind": "fx_rack",
        "category": "fx",
        "description": "Drop onto any bass, synth, or vocal track to transform it into a rhythmic dubstep growl with 8 live performance macros.",
        "keywords": ("dubstep fx", "wobble effect", "growl effect", "bass fx", "ott rack", "transform bass"),
        "store_tags": ("distortion", "filter", "ott", "compressor", "delay"),
        "store_feature": "custom_fx",
        "mpe_patch": None,
        "root_octave_shift": 0,
        "audition_pattern": None,
        "dj_mode_rack": "dubstep",
        "devices": [
            _dev("HypnoMix Dubstep", _HYPNO_DUBSTEP, {"Wobble": 0.85, "Formant": 0.6, "Vowel": 0.4, "Grit": 0.5, "OTT": 0.6, "Sub Weight": 0.55, "Dub Delay": 0.16, "Mix": 1.0}, fmt="lua", role="fx"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 30.0, "Frequency 3": 2200.0, "Gain 3": 1.5}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Wobble Depth", "HypnoMix Dubstep", "Wobble", 0.0, 1.0, 0.85),
            _macro(1, "Formant", "HypnoMix Dubstep", "Formant", 0.0, 1.0, 0.60),
            _macro(2, "Vowel Sweep", "HypnoMix Dubstep", "Vowel", 0.0, 1.0, 0.40),
            _macro(3, "Tube Grit", "HypnoMix Dubstep", "Grit", 0.0, 0.92, 0.50),
            _macro(4, "OTT Squash", "HypnoMix Dubstep", "OTT", 0.0, 0.92, 0.60),
            _macro(5, "Sub Protect", "HypnoMix Dubstep", "Sub Weight", 0.0, 1.0, 0.55),
            _macro(6, "Dub Throw", "HypnoMix Dubstep", "Dub Delay", 0.0, 0.7, 0.16),
            _macro(7, "Dry / Wet", "HypnoMix Dubstep", "Mix", 0.0, 1.0, 1.0),
        ],
        "target_metrics": {"min_rms_db": -40.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "vocal_space_fx_rack",
        "name": "Lush Vocal & Shimmer FX Rack",
        "kind": "fx_rack",
        "category": "vocal",
        "description": "Studio vocal polish with high-pass clarity, smooth opto-style compression, dotted-eighth echoes, and wide space.",
        "keywords": ("vocal fx", "vocal chain", "vocal effect", "shimmer fx", "reverb rack", "space effect", "delay rack", "dreamy fx"),
        "store_tags": ("reverb", "delay", "compressor", "eq", "saturation"),
        "store_feature": "custom_fx",
        "mpe_patch": None,
        "root_octave_shift": 0,
        "audition_pattern": None,
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 95.0, "Frequency 2": 260.0, "Gain 2": -1.2, "Frequency H": 10000.0, "Gain H": 2.2}, fmt="lv2", role="fx"),
            _dev("ACE Compressor (stereo)", _ACE_COMP, {"Attack": 10.0, "Release": 115.0, "Ratio": 3.0, "Threshold": -18.0, "Makeup": 3.0, "Mix": 100.0}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 8, "Dotted": 1, "Dry/Wet": 20.0, "Feedback": 34.0, "LPF": 5200.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.26, "Room size": 0.74}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Low Cut", "ACE EQ", "High Pass Frequency", 60.0, 220.0, 95.0, "Hz"),
            _macro(1, "Air Lift", "ACE EQ", "Gain H", -3.0, 6.0, 2.2, "dB"),
            _macro(2, "Comp Level", "ACE Compressor (stereo)", "Threshold", -30.0, -8.0, -18.0, "dB"),
            _macro(3, "Comp Mix", "ACE Compressor (stereo)", "Mix", 0.0, 100.0, 100.0),
            _macro(4, "Delay Mix", "ACE Delay", "Dry/Wet", 0.0, 60.0, 20.0),
            _macro(5, "Delay Fdbk", "ACE Delay", "Feedback", 0.0, 75.0, 34.0),
            _macro(6, "Room Size", "ACE Reverb", "Room size", 0.25, 0.96, 0.74),
            _macro(7, "Reverb Mix", "ACE Reverb", "Blend", 0.0, 0.75, 0.26),
        ],
        "target_metrics": {"min_rms_db": -40.0, "max_peak_db": -0.5, "want_sub": False},
    },
    {
        "id": "lofi_tape_fx_rack",
        "name": "Vintage Lo-Fi Tape FX Rack",
        "kind": "fx_rack",
        "category": "fx",
        "description": "Instant warm cassette vibe for any instrument or loop: band-limited tone, tape delay, and cozy room.",
        "keywords": ("lofi fx", "lo-fi fx", "tape fx", "vintage fx", "cassette fx", "warmth fx", "saturation rack"),
        "store_tags": ("tape", "saturation", "filter", "delay", "reverb"),
        "store_feature": "custom_fx",
        "mpe_patch": None,
        "root_octave_shift": 0,
        "audition_pattern": None,
        "dj_mode_rack": "entrancer",
        "devices": [
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 130.0, "Frequency 2": 450.0, "Gain 2": 1.8, "Frequency H": 4000.0, "Gain H": -4.0}, fmt="lv2", role="fx"),
            _dev("ACE Compressor (stereo)", _ACE_COMP, {"Attack": 14.0, "Release": 150.0, "Ratio": 3.0, "Threshold": -20.0, "Makeup": 2.5, "Mix": 85.0}, fmt="lv2", role="fx"),
            _dev("ACE Delay", _ACE_DELAY, {"Sync BPM": 1, "Divisor": 4, "Dotted": 0, "Dry/Wet": 18.0, "Feedback": 30.0, "LPF": 2600.0}, fmt="lv2", role="fx"),
            _dev("ACE Reverb", _ACE_REVERB, {"Blend": 0.22, "Room size": 0.50}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Low Cut", "ACE EQ", "High Pass Frequency", 60.0, 320.0, 130.0, "Hz"),
            _macro(1, "Tape Warmth", "ACE EQ", "Gain 2", -3.0, 6.0, 1.8, "dB"),
            _macro(2, "High Roll", "ACE EQ", "Gain H", -9.0, 2.0, -4.0, "dB"),
            _macro(3, "Squash", "ACE Compressor (stereo)", "Threshold", -30.0, -8.0, -20.0, "dB"),
            _macro(4, "Comp Blend", "ACE Compressor (stereo)", "Mix", 0.0, 100.0, 85.0),
            _macro(5, "Tape Echo", "ACE Delay", "Dry/Wet", 0.0, 55.0, 18.0),
            _macro(6, "Echo Tone", "ACE Delay", "LPF", 900.0, 6500.0, 2600.0, "Hz"),
            _macro(7, "Room", "ACE Reverb", "Blend", 0.0, 0.65, 0.22),
        ],
        "target_metrics": {"min_rms_db": -40.0, "max_peak_db": -0.5, "want_sub": False},
    },
]

ARCHETYPE_BY_ID = {a["id"]: a for a in ARCHETYPES}


def list_archetypes(kind: str | None = None) -> list[dict[str, Any]]:
    out = []
    want_k = str(kind or "").strip().lower()
    for a in ARCHETYPES:
        if want_k in ("instrument", "instrument_rack") and a["kind"] != "instrument_rack":
            continue
        if want_k in ("fx", "effect", "fx_rack") and a["kind"] != "fx_rack":
            continue
        out.append({
            "id": a["id"],
            "name": a["name"],
            "kind": a["kind"],
            "category": a["category"],
            "description": a["description"],
            "macros": [m["name"] for m in a["macros"]],
            "dj_mode_rack": a.get("dj_mode_rack", "entrancer"),
        })
    return out


def _select_archetype(prompt: str, kind: str = "auto", archetype_id: str | None = None) -> dict[str, Any]:
    if archetype_id and archetype_id in ARCHETYPE_BY_ID:
        return copy.deepcopy(ARCHETYPE_BY_ID[archetype_id])

    p_low = str(prompt or "").strip().lower()
    want_k = str(kind or "auto").strip().lower()
    if want_k in ("auto", ""):
        if any(w in p_low for w in ("effect", "fx rack", "fx chain", "reverb rack", "vocal chain", "distortion rack", "filter rack")) and not any(w in p_low for w in ("synth", "instrument", "midi", "bass patch", "keys", "pad")):
            want_k = "fx_rack"
        else:
            want_k = "instrument_rack"
    elif want_k in ("instrument", "midi", "synth"):
        want_k = "instrument_rack"
    elif want_k in ("fx", "effect"):
        want_k = "fx_rack"

    pool = [a for a in ARCHETYPES if a["kind"] == want_k] or list(ARCHETYPES)
    best = pool[0]
    best_score = -1.0
    p_toks = set(re.findall(r"[a-z0-9]+", p_low))
    for a in pool:
        s = 0.0
        for kw in a["keywords"]:
            if kw in p_low:
                s += 12.0 if " " in kw else 8.0
        for tg in a.get("store_tags") or ():
            if tg in p_toks:
                s += 3.0
        if a["category"] in p_toks:
            s += 4.0
        if s > best_score:
            best_score = s
            best = a
    return copy.deepcopy(best)


def _derive_custom_name(prompt: str, arch: dict[str, Any]) -> str:
    txt = re.sub(r"\s+", " ", str(prompt or "").strip())
    if not txt:
        return arch["name"]
    # Strip boilerplate verbs so "create a heavy dubstep growl bass" -> "Heavy Dubstep Growl Bass"
    cleaned = re.sub(
        r"^(please\s+)?(create|build|make|design|generate|give\s+me)\s+(me\s+)?(a|an|some|my|custom)?\s*",
        "",
        txt,
        flags=re.IGNORECASE,
    ).strip(" .!?,;:-")
    if not cleaned:
        return arch["name"]
    words = cleaned.split()[:6]
    titled = " ".join(w.upper() if w.lower() in ("fx", "fm", "eq", "ott", "808", "303", "909", "midi", "dj") else w.capitalize() for w in words)
    return titled[:64]


def _apply_prompt_modifiers(arch: dict[str, Any], prompt: str) -> None:
    """Adjust archetype parameter defaults subtly to honor descriptive words like dark/bright/dirty/wet."""
    p = str(prompt or "").lower()
    for dev in arch["devices"]:
        params = dev.get("params") or {}
        if any(w in p for w in ("dark", "warm", "mellow", "soft", "muted")):
            if "Cutoff" in params:
                params["Cutoff"] = round(max(0.18, float(params["Cutoff"]) - 0.16), 3)
            if "Gain H" in params:
                params["Gain H"] = round(max(-6.0, float(params["Gain H"]) - 2.0), 2)
        if any(w in p for w in ("bright", "crispy", "sharp", "sparkly", "airy", "glassy")):
            if "Cutoff" in params:
                params["Cutoff"] = round(min(0.95, float(params["Cutoff"]) + 0.14), 3)
            if "Gain H" in params:
                params["Gain H"] = round(min(5.0, float(params["Gain H"]) + 1.8), 2)
        if any(w in p for w in ("dirty", "filthy", "heavy", "aggressive", "distorted", "gritty", "crunchy")):
            if "Drive" in params:
                params["Drive"] = round(min(0.88, float(params["Drive"]) + 0.18), 3)
            if "Grit" in params:
                params["Grit"] = round(min(0.88, float(params["Grit"]) + 0.18), 3)
        if any(w in p for w in ("huge", "washy", "cavern", "spacious", "dreamy", "ambient", "wet")):
            if "Blend" in params:
                params["Blend"] = round(min(0.68, float(params["Blend"]) + 0.16), 3)
            if "Dry/Wet" in params:
                params["Dry/Wet"] = round(min(48.0, float(params["Dry/Wet"]) + 10.0), 1)
        if any(w in p for w in ("dry", "tight", "punchy", "clean")):
            if "Blend" in params:
                params["Blend"] = round(max(0.05, float(params["Blend"]) - 0.12), 3)


def generate_audition_notes(pattern_name: str | None, *, key: str = "C minor", root_octave_shift: int = 0) -> list[dict[str, Any]]:
    """Build a 2-bar musical audition MIDI note list transposed to the session's root note."""
    if not pattern_name or pattern_name not in AUDITION_PATTERNS:
        return []
    key_tok = str(key or "C minor").strip().lower().split()[0]
    base_pitch = ROOT_MIDI.get(key_tok, 48) + int(root_octave_shift or 0)
    if pattern_name == "drums_groove":
        base_pitch = 36  # Standard GM kick C1
    out = []
    for n in AUDITION_PATTERNS[pattern_name]:
        pitch = max(24, min(96, base_pitch + int(n["offset"])))
        out.append({
            "pitch": pitch,
            "beat": float(n["beat"]),
            "duration": float(n["dur"]),
            "velocity": int(n["vel"]),
        })
    return out


def plan_custom_device(
    prompt: str,
    *,
    kind: str = "auto",
    archetype_id: str | None = None,
    name: str | None = None,
    installed_plugins: list[str] | tuple[str, ...] | None = None,
    connected_controllers: list[dict[str, Any]] | None = None,
    quality_priority: str = "quality",
    bpm: float = 128.0,
    key: str = "C minor",
    min_store_rating: float = AIR.DEFAULT_MIN_RATING,
    min_store_popularity: int = AIR.DEFAULT_MIN_POPULARITY,
    catalogue_path: str | None = None,
) -> dict[str, Any]:
    """Create a complete, inspectable custom instrument/FX build plan with quality-gated Store offers."""
    arch = _select_archetype(prompt, kind=kind, archetype_id=archetype_id)
    _apply_prompt_modifiers(arch, prompt)
    custom_name = str(name or "").strip() or _derive_custom_name(prompt, arch)

    # Dynamically query the Store for top-rated upgrades matching this request
    want_mpe = any(
        bool(c.get("hasMpe")) or "push" in str(c.get("name", "")).lower()
        for c in (connected_controllers or ())
        if isinstance(c, dict)
    )
    store_rec = AIR.recommend_for_intent(
        f"{prompt} {arch['name']}",
        feature=arch.get("store_feature", "custom_instrument"),
        extra_tags=arch.get("store_tags"),
        installed_names=installed_plugins,
        min_rating=min_store_rating,
        min_popularity=min_store_popularity,
        want_mpe=want_mpe,
        limit=3,
        catalogue_path=catalogue_path,
    )

    # If the user already has a matching high-rated Store synth installed (e.g., Surge XT, OB-Xd, Vitalium),
    # prefer it as the primary instrument when quality_priority == "quality".
    devices = copy.deepcopy(arch["devices"])
    upgraded_with_installed = None
    if arch["kind"] == "instrument_rack" and str(quality_priority).lower() != "fast":
        inst_matches = [
            m for m in store_rec.get("already_installed_matches") or []
            if m.get("kind") in ("synth", "instrument") and float(m.get("rating") or 0) >= 4.5
        ]
        if inst_matches and devices and devices[0].get("role") == "instrument":
            best_inst = inst_matches[0]
            upgraded_with_installed = best_inst["name"]
            devices[0] = _dev(
                best_inst["name"],
                "",
                {},
                fmt=(best_inst.get("formats") or ["vst3"])[0].lower(),
                role="instrument",
            )

    store_offers = store_rec.get("recommended") or []
    should_prompt_store = bool(store_offers) and str(quality_priority).lower() != "fast"

    audition = generate_audition_notes(
        arch.get("audition_pattern"),
        key=key,
        root_octave_shift=int(arch.get("root_octave_shift") or 0),
    )

    # Surge XT 1.4.0 Lua .wtscript generation: attach whenever Surge XT is selected/offered
    # or the prompt explicitly mentions wavetable/surge/wtscript/lua.
    low_prompt = str(prompt or "").lower()
    surge_in_plan = (
        str(upgraded_with_installed or "").lower() == "surge xt"
        or any(str(o.get("id") or "") == "surge-xt" for o in store_offers)
        or any(str(m.get("id") or "") == "surge-xt" for m in (store_rec.get("already_installed_matches") or []))
        or any(k in low_prompt for k in ("surge", "wavetable", "wtscript", "lua"))
    )
    surge_wtscript_spec = None
    if arch["kind"] == "instrument_rack" and surge_in_plan:
        surge_wtscript_spec = SWT.generate_surge_wtscript(
            f"{prompt} {arch['name']}",
            name=custom_name,
            save=False,
        )

    return {
        "ok": True,
        "name": custom_name,
        "kind": arch["kind"],
        "category": arch["category"],
        "archetype_id": arch["id"],
        "description": arch["description"],
        "prompt": str(prompt or ""),
        "quality_priority": "fast" if str(quality_priority).lower() == "fast" else "quality",
        "devices": devices,
        "macros": arch["macros"],
        "mpe_patch": arch.get("mpe_patch"),
        "dj_mode_rack": arch.get("dj_mode_rack", "entrancer"),
        "audition_notes": audition,
        "bpm": float(bpm or 128.0),
        "key": str(key or "C minor"),
        "upgraded_with_installed": upgraded_with_installed,
        "surge_wtscript": surge_wtscript_spec,
        "store_upgrade": {
            "prompt_user": should_prompt_store,
            "quality_gate": store_rec["quality_gate"],
            "store_version": store_rec["store_version"],
            "offers": store_offers,
            "already_installed": store_rec.get("already_installed_matches") or [],
            "decline_option": "Build immediately with built-in / installed tools",
        },
        "target_metrics": arch.get("target_metrics") or {},
    }


def verify_and_refine_metrics(metrics: dict[str, Any], target_metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    """Quality-first sanity check on a rendered audition bounce (detects silence, clipping, mud, dullness)."""
    tgt = target_metrics or {}
    rms_db = float(metrics.get("rms_db", -20.0))
    peak_db = float(metrics.get("peak_db", -6.0))
    min_rms = float(tgt.get("min_rms_db", -38.0))
    max_peak = float(tgt.get("max_peak_db", -0.5))

    adjustments: list[dict[str, Any]] = []
    status = "pass"
    if rms_db < min_rms:
        status = "refine"
        adjustments.append({"action": "raise_filter_and_gain", "reason": f"Audition too quiet ({rms_db:.1f} dBFS RMS < {min_rms:.1f} dBFS)"})
    if peak_db > max_peak:
        status = "refine"
        adjustments.append({"action": "trim_output_headroom", "reason": f"Audition near clipping ({peak_db:.1f} dBFS peak > {max_peak:.1f} dBFS)"})
    return {
        "status": status,
        "rms_db": rms_db,
        "peak_db": peak_db,
        "adjustments": adjustments,
    }


def _resolve_engine_plugin(available: list[dict[str, Any]], dev: dict[str, Any]) -> dict[str, Any] | None:
    uid = str(dev.get("unique_id") or "").strip().lower()
    name = str(dev.get("name") or "").strip().lower()
    for p in available:
        p_uid = str(p.get("uniqueId") or p.get("unique_id") or "").strip().lower()
        p_nm = str(p.get("name") or "").strip().lower()
        if uid and p_uid == uid:
            return p
        if name and (p_nm == name or name in p_nm):
            return p
    return None


def _engine_call(engine: Any, tool: str, args: dict[str, Any] | None = None) -> Any:
    r = engine.call("tools/call", {"name": tool, "arguments": args or {}}, timeout=20.0) or {}
    if r.get("isError"):
        txt = "\n".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))
        raise RuntimeError(txt or f"{tool} failed")
    sc = r.get("structuredContent")
    if sc is not None:
        return sc
    import json
    txt = "\n".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))
    try:
        return json.loads(txt)
    except ValueError:
        return {"text": txt}


def build_custom_device(
    params: dict[str, Any],
    *,
    engine: Any = None,
    save_to_library: bool = True,
) -> dict[str, Any]:
    """Execute a custom instrument or FX rack plan against the live engine & save to the library."""
    plan = params.get("plan") if isinstance(params.get("plan"), dict) else None
    if plan is None:
        plan = plan_custom_device(
            str(params.get("prompt") or params.get("name") or "Classic Analog Poly Synth"),
            kind=str(params.get("kind") or "auto"),
            archetype_id=params.get("archetype_id"),
            name=params.get("name"),
            installed_plugins=params.get("installed_plugins"),
            quality_priority=str(params.get("quality_priority") or "quality"),
            bpm=float(params.get("bpm") or 128.0),
            key=str(params.get("key") or "C minor"),
        )

    # Allow user-edited macro labels or chosen store synth override
    if isinstance(params.get("macros"), list) and params["macros"]:
        plan = dict(plan, macros=params["macros"])
    if isinstance(params.get("devices"), list) and params["devices"]:
        plan = dict(plan, devices=params["devices"])
    if params.get("name"):
        plan = dict(plan, name=str(params["name"]).strip()[:80])

    saved_chain = None
    if save_to_library:
        from hypnomix.app import daw_chains as FXC
        saved_chain = FXC.save_chain({
            "name": plan["name"],
            "kind": plan["kind"],
            "category": plan.get("category") or ("synth" if plan["kind"] == "instrument_rack" else "fx"),
            "tags": ["ai-custom", plan.get("archetype_id", "custom"), plan.get("category", "synth")],
            "description": plan.get("description") or f"AI custom {plan['kind'].replace('_', ' ')}",
            "devices": [
                {
                    "name": d.get("name") or "Device",
                    "unique_id": d.get("unique_id") or "",
                    "format": d.get("format") or "lv2",
                    "bypassed": bool(d.get("bypassed")),
                    "params": d.get("params") or {},
                }
                for d in plan["devices"]
            ],
            "macros": plan.get("macros") or [],
            "dj_mode_rack": plan.get("dj_mode_rack") or "entrancer",
            "audition_notes": plan.get("audition_notes") or [],
        })

    saved_wtscript = None
    want_save_wt = bool(params.get("save_wtscript", save_to_library)) and (
        bool(plan.get("surge_wtscript"))
        or bool(params.get("custom_lua"))
        or bool(params.get("wtscript_style"))
    )
    if want_save_wt:
        wt_spec = plan.get("surge_wtscript") if isinstance(plan.get("surge_wtscript"), dict) else {}
        saved_wtscript = SWT.generate_surge_wtscript(
            str(params.get("prompt") or plan.get("prompt") or plan["name"]),
            name=str(params.get("wtscript_name") or wt_spec.get("name") or plan["name"]),
            style=params.get("wtscript_style") or wt_spec.get("style"),
            frames=int(params.get("wtscript_frames") or wt_spec.get("frames") or SWT.DEFAULT_FRAMES),
            hq=params.get("wtscript_hq"),
            custom_lua=params.get("custom_lua") or wt_spec.get("lua"),
            save=True,
            output_dir=params.get("wtscript_output_dir"),
        )

    # If no engine connected, return offline/saved result cleanly so the UI can still preview/play MPE WebAudio synth
    if engine is None or not engine.connected():
        return {
            "ok": True,
            "applied_to_engine": False,
            "offline_note": "Engine is not connected — saved custom device to your Library and ready for WebAudio preview.",
            "plan": plan,
            "saved_chain": saved_chain,
            "saved_wtscript": saved_wtscript,
            "track_id": None,
            "added_devices": [],
            "mapped_macros": [],
        }

    # 1. Resolve available engine plugins
    avail_res = _engine_call(engine, "plugin_list_available") or {}
    available = avail_res.get("plugins") if isinstance(avail_res, dict) else (avail_res if isinstance(avail_res, list) else [])

    # 2. Target track: create a new MIDI track for instrument racks (unless track_id provided),
    #    or attach to selected track_id for fx_rack
    track_id = str(params.get("track_id") or "").strip()
    created_track = False
    if plan["kind"] == "instrument_rack" and not track_id:
        tr_res = _engine_call(engine, "track_add_midi", {"name": plan["name"]}) or {}
        track_id = str(tr_res.get("id") or tr_res.get("track_id") or tr_res.get("trackId") or "")
        created_track = bool(track_id)
    if not track_id:
        tracks_res = _engine_call(engine, "tracks_list", {"includeHidden": False}) or {}
        tlist = tracks_res.get("tracks") if isinstance(tracks_res, dict) else (tracks_res or [])
        non_master = [t for t in tlist if str(t.get("name", "")).lower() != "master"]
        if non_master:
            track_id = str(non_master[0].get("id") or "")
    if not track_id:
        raise RuntimeError("No target track available to host the custom device")

    # 3. Insert instrument & FX devices, grounding parameter writes in plugin_get_description
    added_devices: list[dict[str, Any]] = []
    device_index_by_name: dict[str, int] = {}
    device_param_maps: dict[str, dict[str, dict[str, Any]]] = {}

    for dv in plan["devices"]:
        resolved = _resolve_engine_plugin(available, dv)
        p_idx = None
        if dv.get("role") == "instrument" and plan["kind"] == "instrument_rack":
            inst_args: dict[str, Any] = {"track_id": track_id}
            if resolved and resolved.get("uniqueId"):
                inst_args["uniqueId"] = resolved["uniqueId"]
                if resolved.get("type"):
                    inst_args["type"] = resolved["type"]
            elif dv.get("unique_id"):
                inst_args["uniqueId"] = dv["unique_id"]
            else:
                inst_args["name"] = dv["name"]
            try:
                res = _engine_call(engine, "instrument_set", inst_args) or {}
                p_idx = res.get("pluginIndex") if isinstance(res, dict) else 0
                if p_idx is None:
                    p_idx = 0
            except Exception:
                # Fallback to plugin_add_by_unique_id if instrument_set unavailable
                if resolved and resolved.get("uniqueId"):
                    res = _engine_call(engine, "plugin_add_by_unique_id", {"id": track_id, "uniqueId": resolved["uniqueId"]}) or {}
                    p_idx = res.get("pluginIndex", res.get("index"))
        else:
            add_args: dict[str, Any] = {"id": track_id}
            if resolved and resolved.get("uniqueId"):
                add_args["uniqueId"] = resolved["uniqueId"]
                if resolved.get("type"):
                    add_args["type"] = resolved["type"]
                tool_nm = "plugin_add_by_unique_id"
            elif dv.get("unique_id"):
                add_args["uniqueId"] = dv["unique_id"]
                tool_nm = "plugin_add_by_unique_id"
            else:
                add_args["name"] = dv["name"]
                tool_nm = "plugin_add"
            try:
                res = _engine_call(engine, tool_nm, add_args) or {}
                p_idx = res.get("pluginIndex", res.get("index"))
            except Exception:
                p_idx = None

        if p_idx is None:
            added_devices.append({"name": dv["name"], "loaded": False})
            continue

        p_idx_int = int(p_idx)
        device_index_by_name[dv["name"].lower()] = p_idx_int
        applied_params: dict[str, Any] = {}
        try:
            desc = _engine_call(engine, "plugin_get_description", {"id": track_id, "pluginIndex": p_idx_int}) or {}
            plist = desc.get("parameters") or desc.get("params") or []
            pmap = {str(q.get("label") or q.get("name") or "").lower(): q for q in plist if isinstance(q, dict)}
            device_param_maps[dv["name"].lower()] = pmap
            for pk, pv in (dv.get("params") or {}).items():
                q = pmap.get(str(pk).lower())
                if not q or q.get("isInput") is False:
                    continue
                val = 1.0 if pv is True else (0.0 if pv is False else float(pv))
                lo = q.get("lower", q.get("min"))
                hi = q.get("upper", q.get("max"))
                if isinstance(lo, (int, float)) and val < lo:
                    val = float(lo)
                if isinstance(hi, (int, float)) and val > hi:
                    val = float(hi)
                _engine_call(engine, "plugin_set_parameter_by_index_value", {
                    "id": track_id,
                    "pluginIndex": p_idx_int,
                    "parameterIndex": int(q["index"]),
                    "value": val,
                })
                applied_params[pk] = val
        except Exception:
            pass

        added_devices.append({
            "name": (resolved or {}).get("name") or dv["name"],
            "pluginIndex": p_idx_int,
            "loaded": True,
            "applied_params": applied_params,
        })

    # 4. Create Rack & Wire 8 Macros (gracefully degrades if engine lacks rack/macro tools)
    mapped_macros: list[dict[str, Any]] = []
    rack_id = None
    loaded_indices = [d["pluginIndex"] for d in added_devices if d.get("loaded") and d.get("pluginIndex") is not None]
    if loaded_indices:
        try:
            r_res = _engine_call(engine, "rack_create", {
                "track_id": track_id,
                "name": plan["name"],
                "pluginIndices": loaded_indices,
            }) or {}
            rack_id = r_res.get("rack_id") or r_res.get("id")
        except Exception:
            rack_id = None

    for m in (plan.get("macros") or [])[:8]:
        tdev = str(m.get("target_device") or "").lower()
        tpar = str(m.get("target_param") or "").lower()
        p_idx = device_index_by_name.get(tdev)
        q = (device_param_maps.get(tdev) or {}).get(tpar)
        entry = {"index": int(m.get("index", len(mapped_macros))), "name": m.get("name"), "mapped": False}
        if p_idx is not None and q is not None:
            try:
                _engine_call(engine, "macro_map", {
                    "track_id": track_id,
                    "macroIndex": entry["index"],
                    "label": str(m.get("name") or f"Macro {entry['index'] + 1}"),
                    "pluginIndex": p_idx,
                    "parameterIndex": int(q["index"]),
                    "min": float(m.get("min", 0.0)),
                    "max": float(m.get("max", 1.0)),
                })
                entry["mapped"] = True
            except Exception:
                pass
        mapped_macros.append(entry)

    # 5. Optional arm track for immediate MIDI play
    if created_track:
        try:
            _engine_call(engine, "track_set_rec_enable", {"id": track_id, "enabled": True})
        except Exception:
            pass

    return {
        "ok": True,
        "applied_to_engine": True,
        "track_id": track_id,
        "created_track": created_track,
        "rack_id": rack_id,
        "plan": plan,
        "saved_chain": saved_chain,
        "saved_wtscript": saved_wtscript,
        "added_devices": added_devices,
        "mapped_macros": mapped_macros,
    }


# ---------------------------------------------------------------- REST Routes
ROOT = "/api/daw/custom-device"


def handle(method: str, path: str, body: Any = None, *, engine: Any = None) -> tuple[int, dict[str, Any]] | None:
    m = str(method or "").upper()
    if path != ROOT and not path.startswith(ROOT + "/"):
        return None
    b = body if isinstance(body, dict) else {}
    try:
        if m == "GET" and path == ROOT + "/archetypes":
            return 200, {"ok": True, "archetypes": list_archetypes(b.get("kind"))}
        if path == ROOT + "/store-recommend":
            res = AIR.recommend_for_intent(
                str(b.get("prompt") or ""),
                feature=str(b.get("feature") or "custom_instrument"),
                installed_names=b.get("installed_plugins"),
                min_rating=float(b.get("min_rating") or AIR.DEFAULT_MIN_RATING),
                min_popularity=int(b.get("min_popularity") or AIR.DEFAULT_MIN_POPULARITY),
                limit=int(b.get("limit") or 3),
            )
            return 200, res
        if m == "POST" and path == ROOT + "/plan":
            installed = list(b.get("installed_plugins") or [])
            if not installed and engine is not None and engine.connected():
                try:
                    av = _engine_call(engine, "plugin_list_available") or {}
                    plist = av.get("plugins") if isinstance(av, dict) else (av or [])
                    installed = [str(p.get("name") or "") for p in plist if isinstance(p, dict) and p.get("name")]
                except Exception:
                    pass
            res = plan_custom_device(
                str(b.get("prompt") or ""),
                kind=str(b.get("kind") or "auto"),
                archetype_id=b.get("archetype_id"),
                name=b.get("name"),
                installed_plugins=installed,
                connected_controllers=b.get("connected_controllers"),
                quality_priority=str(b.get("quality_priority") or "quality"),
                bpm=float(b.get("bpm") or 128.0),
                key=str(b.get("key") or "C minor"),
            )
            return 200, res
        if m == "POST" and path == ROOT + "/build":
            res = build_custom_device(
                b,
                engine=engine,
                save_to_library=bool(b.get("save_to_library", True)),
            )
            return 200, res
        if m == "GET" and path == ROOT + "/wtscript/styles":
            return 200, {"ok": True, "styles": SWT.list_wtscript_styles()}
        if m == "POST" and path == ROOT + "/wtscript":
            res = SWT.generate_surge_wtscript(
                str(b.get("prompt") or ""),
                name=b.get("name"),
                style=b.get("style"),
                frames=int(b.get("frames") or SWT.DEFAULT_FRAMES),
                hq=b.get("hq"),
                custom_lua=b.get("custom_lua"),
                save=bool(b.get("save", False)),
                output_dir=b.get("output_dir"),
            )
            return 200, res
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:
        return 500, {"ok": False, "error": str(e)}
    return 404, {"ok": False, "error": "not found"}
