"""Custom MIDI Instrument & FX Device Builder for HypnoDAW.

Powers BOTH entry points with one quality-first, schema-grounded engine:
  1. Natural language in the AI Assistant (``studio_control`` actions ``custom_device_plan`` / ``custom_device_build``)
  2. The ``+ Custom Instrument / FX`` guided modal in the DAW UI (``/api/daw/custom-device/*``)

Design principles:
  - **Quality-first generative patch building:** Starts from curated sound-design archetypes,
    dynamically queries ``hypnomix.store.ai_registry`` offline for top-rated (``>= 4.6★``,
    ``popularity >= 80``) free Store upgrades that genuinely improve sonic quality, lets the user
    decline for instant built-in speed (100% offline), builds only from plug-ins every HypnoDAW engine
    has, grounds every parameter write against live ``plugin_get_description`` ranges, wraps the
    chain into a rack with 8 engine macros (read back with ``macro_list``), and only then saves the
    custom device into ``daw_chains``. A failed build removes what it made (see ``build_custom_device``).
  - Controller auto-mapping was taken out of this release: it never reached the engine's macros.
"""
from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

from hypnomix.app import surge_wtscript as SWT
from hypnomix.store import ai_registry as AIR

# Built-in HypnoDAW & Hypno Suite device unique IDs
_ACE_EQ = "urn:ardour:a-eq"
_ACE_COMP = "urn:ardour:a-comp#stereo"
_ACE_REVERB = "urn:ardour:a-reverb"
_ACE_DELAY = "urn:ardour:a-delay"
_HYPNOBASS = "urn:hypnomix:bass"
_HYPNO_SAMPLER = "urn:hypnomix:sampler"
# Built into every HypnoDAW engine (read back from a real headless engine's plugin_list_available, 2026-12-21):
_HYPNO_SYNTH = "urn:hypnomix:synth"
_HYPNO_FILTER = "urn:hypnomix:filter"
_HYPNO_DRIVE = "urn:hypnomix:drive"
_HYPNO_MULTIBAND = "urn:hypnomix:multiband"
_HYPNO_DELAY = "urn:hypnomix:delay"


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
        "description": "Heavy talking dubstep bass with mono sub protection, synced wobble filter, vowel formant growl, multiband punch, and dub throw delay.",
        "keywords": ("dubstep", "growl", "wobble", "wub", "brostep", "yoi", "riddim", "tearout", "filthy", "dirty bass"),
        "store_tags": ("wavetable", "fm", "distortion", "ott", "synth"),
        "store_feature": "custom_instrument",
        "mpe_patch": "dubstep_growl",
        "root_octave_shift": -12,
        "audition_pattern": "dubstep_bass",
        "dj_mode_rack": "dubstep",
        "devices": [
            _dev("HypnoBass", _HYPNOBASS, {"Drive": 0.48, "Sub": 0.72, "Cutoff": 0.62, "Resonance": 0.35}, fmt="clap", role="instrument"),
            _dev("Hypnomix Filter", _HYPNO_FILTER, {"Frequency": 900.0, "Resonance": 3.0, "LFO Amount": 2.4, "LFO Sync": 1, "Mix": 100.0}, fmt="lv2", role="fx"),
            _dev("Hypnomix Drive", _HYPNO_DRIVE, {"Drive": 16.0, "Tone": 2.0, "Dry/Wet": 70.0}, fmt="lv2", role="fx"),
            _dev("HypnoMix Multiband", _HYPNO_MULTIBAND, {"Amount": 60.0}, fmt="lv2", role="fx"),
            _dev("ACE EQ", _ACE_EQ, {"High Pass": 1, "High Pass Frequency": 30.0, "Frequency 1": 55.0, "Gain 1": 1.5, "Frequency 3": 2400.0, "Gain 3": 2.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Wobble Depth", "Hypnomix Filter", "LFO Amount", 0.0, 4.0, 2.4, ""),
            _macro(1, "Filter Cutoff", "HypnoBass", "Cutoff", 0.12, 0.95, 0.62),
            _macro(2, "Growl Sweep", "Hypnomix Filter", "Frequency", 200.0, 6000.0, 900.0, "Hz"),
            _macro(3, "Grit", "Hypnomix Drive", "Drive", 0.0, 36.0, 16.0, "dB"),
            _macro(4, "OTT Squash", "HypnoMix Multiband", "Amount", 0.0, 100.0, 60.0),
            _macro(5, "Sub Weight", "HypnoBass", "Sub", 0.2, 0.95, 0.60),
            _macro(6, "Growl Peak", "Hypnomix Filter", "Resonance", 0.7, 8.0, 3.0, ""),
            _macro(7, "Mid Bite", "ACE EQ", "Gain 3", -3.0, 6.0, 2.0, "dB"),
        ],
        "target_metrics": {"min_rms_db": -36.0, "max_peak_db": -0.5, "want_sub": True},
    },
    {
        "id": "classic_analog_synth",
        "name": "Classic Analog Poly Synth",
        "kind": "instrument_rack",
        "category": "synth",
        "description": "Warm 80s analog polysynth with lush chorus width, musical low-pass filter sweep, gentle tape warmth, and plate space.",
        "keywords": ("classic synth", "analog", "poly", "polysynth", "80s", "synthwave", "retro", "warm synth", "vintage synth"),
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
        "id": "warm_chorus_pad",
        "name": "Warm Analog Chorus Pad",
        "kind": "instrument_rack",
        "category": "synth",
        "description": "Wide, dreamy analog pad with silky high-pass cleanup, dotted-eighth echoes, and cavernous hall reverb.",
        "keywords": ("pad", "chorus pad", "lush", "dreamy", "atmos", "atmosphere", "ambient", "evolving", "shoegaze", "washy", "cinema"),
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
        "keywords": ("acid", "303", "squelch", "techno bass", "psy", "trance bass", "resonant bass"),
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
        "keywords": ("fm", "electric piano", "ep", "keys", "bell", "glassy", "piano", "clav", "organ"),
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
            _dev("HypnoMix Sampler", _HYPNO_SAMPLER, {}, fmt="lv2", role="instrument"),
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
            _dev("Hypnomix Filter", _HYPNO_FILTER, {"Frequency": 1100.0, "Resonance": 2.5, "LFO Amount": 2.0, "LFO Sync": 1, "Mix": 100.0}, fmt="lv2", role="fx"),
            _dev("Hypnomix Drive", _HYPNO_DRIVE, {"Drive": 12.0, "Tone": 1.5, "Dry/Wet": 60.0}, fmt="lv2", role="fx"),
            _dev("HypnoMix Multiband", _HYPNO_MULTIBAND, {"Amount": 55.0}, fmt="lv2", role="fx"),
            _dev("HypnoMix Delay", _HYPNO_DELAY, {"Tempo Sync": 1, "Feedback": 30.0, "Dry/Wet": 14.0}, fmt="lv2", role="fx"),
        ],
        "macros": [
            _macro(0, "Wobble Depth", "Hypnomix Filter", "LFO Amount", 0.0, 4.0, 2.0, ""),
            _macro(1, "Growl Sweep", "Hypnomix Filter", "Frequency", 200.0, 8000.0, 1100.0, "Hz"),
            _macro(2, "Growl Peak", "Hypnomix Filter", "Resonance", 0.7, 8.0, 2.5, ""),
            _macro(3, "Grit", "Hypnomix Drive", "Drive", 0.0, 36.0, 12.0, "dB"),
            _macro(4, "Grit Tone", "Hypnomix Drive", "Tone", -6.0, 9.0, 1.5, "dB"),
            _macro(5, "OTT Squash", "HypnoMix Multiband", "Amount", 0.0, 100.0, 55.0),
            _macro(6, "Dub Throw", "HypnoMix Delay", "Dry/Wet", 0.0, 60.0, 14.0),
            _macro(7, "Echo Tail", "HypnoMix Delay", "Feedback", 0.0, 80.0, 30.0),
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

# The archetypes were first written for "HypnoBass" (0..1 knobs), which no HypnoDAW engine has. Every one of them now
# plays the engine's own HypnoMix Synth, its knobs turned into that synth's real units (read from plugin_get_description
# on a real engine: Filter Cutoff 20-20000 Hz on a log scale, Filter Resonance 0-0.96, Filter Drive 0-24 dB, Sub Osc
# 0-100 %), so every value and every macro range is one the engine accepts as it is.
_SYNTH_NAME = "HypnoMix Synth"
_HYPNOBASS_TO_SYNTH = {
    "Cutoff": ("Filter Cutoff", lambda f: round(20.0 * (1000.0 ** max(0.0, min(1.0, f))), 1), "Hz"),
    "Resonance": ("Filter Resonance", lambda f: round(0.96 * max(0.0, min(1.0, f)), 3), ""),
    "Drive": ("Filter Drive", lambda f: round(24.0 * max(0.0, min(1.0, f)), 2), "dB"),
    "Sub": ("Sub Osc", lambda f: round(100.0 * max(0.0, min(1.0, f)), 1), "%"),
}


def _ground_on_builtin_synth(arch: dict[str, Any]) -> None:
    for d in arch["devices"]:
        if d.get("unique_id") != _HYPNOBASS:
            continue
        d.update(name=_SYNTH_NAME, unique_id=_HYPNO_SYNTH, format="lv2")
        d["params"] = {_HYPNOBASS_TO_SYNTH[k][0]: _HYPNOBASS_TO_SYNTH[k][1](float(v)) for k, v in d["params"].items()}
    for m in arch["macros"]:
        if m.get("target_device") != "HypnoBass":
            continue
        nm, conv, unit = _HYPNOBASS_TO_SYNTH[m["target_param"]]
        m.update(target_device=_SYNTH_NAME, target_param=nm, min=conv(m["min"]), max=conv(m["max"]),
                 default=conv(m["default"]), unit=unit)


for _a in ARCHETYPES:
    _ground_on_builtin_synth(_a)
del _a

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
    """Adjust archetype parameter defaults subtly to honor descriptive words like dark/bright/dirty/wet.
    Values are in each plug-in's own units (HypnoMix Synth's Filter Cutoff in Hz, drives in dB)."""
    p = str(prompt or "").lower()
    for dev in arch["devices"]:
        params = dev.get("params") or {}
        is_delay = "delay" in str(dev.get("name") or "").lower()
        if any(w in p for w in ("dark", "warm", "mellow", "soft", "muted")):
            if "Filter Cutoff" in params:
                params["Filter Cutoff"] = round(max(200.0, float(params["Filter Cutoff"]) * 0.55), 1)
            if "Gain H" in params:
                params["Gain H"] = round(max(-6.0, float(params["Gain H"]) - 2.0), 2)
        if any(w in p for w in ("bright", "crispy", "sharp", "sparkly", "airy", "glassy")):
            if "Filter Cutoff" in params:
                params["Filter Cutoff"] = round(min(16000.0, float(params["Filter Cutoff"]) * 1.8), 1)
            if "Gain H" in params:
                params["Gain H"] = round(min(5.0, float(params["Gain H"]) + 1.8), 2)
        if any(w in p for w in ("dirty", "filthy", "heavy", "aggressive", "distorted", "gritty", "crunchy")):
            if "Filter Drive" in params:
                params["Filter Drive"] = round(min(21.0, float(params["Filter Drive"]) + 4.3), 2)
            if "Drive" in params:
                params["Drive"] = round(min(36.0, float(params["Drive"]) + 6.0), 1)
        if any(w in p for w in ("huge", "washy", "cavern", "spacious", "dreamy", "ambient", "wet")):
            if "Blend" in params:
                params["Blend"] = round(min(0.68, float(params["Blend"]) + 0.16), 3)
            if is_delay and "Dry/Wet" in params:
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


def _surge_script(prompt: str, name: str, arch: dict[str, Any], store_rec: dict[str, Any]) -> dict[str, Any] | None:
    """The Surge XT wavetable script that goes with this instrument, as a preview: nothing is written here.

    None for an effect, and when Surge XT is neither installed nor offered nor asked for."""
    if arch["kind"] != "instrument_rack":
        return None
    status = SWT.surge_status()
    asked = re.search(r"\b(surge|wavetables?|wtscript)\b", str(prompt or "").lower())
    offered = any(o.get("id") == SWT.STORE_ID for o in store_rec.get("recommended") or [])
    if status["state"] == "missing" and not (asked or offered):
        return None
    style = SWT.select_wtscript_style(str(prompt or "")[:SWT.MAX_PROMPT], otherwise=arch["name"])["id"]
    made = SWT.generate_surge_wtscript(prompt, name=name, style=style)
    made.pop("wtscript_xml")
    return dict(made, surge=status, styles=SWT.list_wtscript_styles(),
                store_install_supported=bool(store_rec.get("store_install_supported", False)))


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
    platform: str | None = None,
    min_store_rating: float = AIR.DEFAULT_MIN_RATING,
    min_store_popularity: int = AIR.DEFAULT_MIN_POPULARITY,
    catalogue_path: str | None = None,
) -> dict[str, Any]:
    """Create a complete, inspectable custom instrument/FX build plan with quality-gated Store offers."""
    arch = _select_archetype(prompt, kind=kind, archetype_id=archetype_id)
    _apply_prompt_modifiers(arch, prompt)
    custom_name = str(name or "").strip() or _derive_custom_name(prompt, arch)
    fast_mode = str(quality_priority).lower() == "fast"

    # Dynamically query the local Store catalogue (offline) for top-rated free upgrades
    want_mpe = any(
        bool(c.get("hasMpe")) or "push" in str(c.get("name", "")).lower()
        for c in (connected_controllers or ())
        if isinstance(c, dict)
    )
    if fast_mode:
        store_rec: dict[str, Any] = {
            "ok": True,
            "store_version": "",
            "store_install_supported": False,
            "platform_note": "",
            "quality_gate": {"min_rating": float(min_store_rating), "min_popularity": int(min_store_popularity)},
            "recommended": [],
            "already_installed_matches": [],
        }
    else:
        store_rec = AIR.recommend_for_intent(
            f"{prompt} {arch['name']}",
            feature=arch.get("store_feature", "custom_instrument"),
            extra_tags=arch.get("store_tags"),
            installed_names=installed_plugins,
            platform=platform,
            min_rating=min_store_rating,
            min_popularity=min_store_popularity,
            want_mpe=want_mpe,
            limit=3,
            catalogue_path=catalogue_path,
        )

    # An installed high-rated synth (Surge XT, OB-Xd ...) is only OFFERED: its knobs are not HypnoMix Synth's, so
    # swapping it in silently would leave the macros pointing at nothing and load it at its own default patch.
    devices = copy.deepcopy(arch["devices"])
    upgraded_with_installed = None
    installed_instrument_options = []
    if arch["kind"] == "instrument_rack" and not fast_mode:
        installed_instrument_options = [
            str(m["name"]) for m in store_rec.get("already_installed_matches") or []
            if m.get("kind") in ("synth", "instrument") and float(m.get("rating") or 0) >= 4.5 and m.get("name")
        ]

    store_offers = [o for o in (store_rec.get("recommended") or []) if o.get("installable") and not o.get("paid")]
    should_prompt_store = bool(store_offers) and not fast_mode and bool(store_rec.get("store_install_supported", True))

    audition = generate_audition_notes(
        arch.get("audition_pattern"),
        key=key,
        root_octave_shift=int(arch.get("root_octave_shift") or 0),
    )

    return {
        "ok": True,
        "name": custom_name,
        "kind": arch["kind"],
        "category": arch["category"],
        "archetype_id": arch["id"],
        "description": arch["description"],
        "prompt": str(prompt or ""),
        "quality_priority": "fast" if fast_mode else "quality",
        "devices": devices,
        "macros": arch["macros"],
        "mpe_patch": arch.get("mpe_patch"),
        "dj_mode_rack": arch.get("dj_mode_rack", "entrancer"),
        "audition_notes": audition,
        "bpm": float(bpm or 128.0),
        "key": str(key or "C minor"),
        "upgraded_with_installed": upgraded_with_installed,
        "installed_instrument_options": installed_instrument_options,
        "store_upgrade": {
            "prompt_user": should_prompt_store,
            "store_install_supported": bool(store_rec.get("store_install_supported", False)),
            "platform_note": str(store_rec.get("platform_note") or ""),
            "quality_gate": store_rec["quality_gate"],
            "store_version": store_rec["store_version"],
            "offers": store_offers,
            "already_installed": store_rec.get("already_installed_matches") or [],
            "decline_option": "Build immediately with built-in / installed tools",
        },
        "surge_wtscript": None if fast_mode else _surge_script(prompt, custom_name, arch, store_rec),
        "target_metrics": arch.get("target_metrics") or {},
    }


def verify_and_refine_metrics(metrics: dict[str, Any], target_metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    """Quality-first sanity check on a rendered audition bounce (detects silence, clipping, headroom)."""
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


def _resolve_engine_plugin(available: list[dict[str, Any]] | None, dev: dict[str, Any]) -> dict[str, Any] | None:
    """The engine's own catalogue entry for a planned device: by unique id first, then by exact name."""
    uid = str(dev.get("unique_id") or "").strip().lower()
    name = str(dev.get("name") or "").strip().lower()
    by_name = None
    for p in (available or ()):
        if not isinstance(p, dict):
            continue
        p_uid = str(p.get("uniqueId") or "").strip().lower()
        if uid and p_uid == uid:
            return p
        if by_name is None and name and str(p.get("name") or "").strip().lower() == name:
            by_name = p
    return by_name


BUILD_DEADLINE_SEC = 90.0       # one build, all its engine calls together (a hung plug-in must not hold it for minutes)
ROLLBACK_SEC = 30.0             # removing what a failed build made gets its own time
CALL_TIMEOUT_SEC = 20.0


class BuildFailed(Exception):
    """A build that did not finish. Whatever it made on the engine has been removed (see report["cleanup"])."""

    def __init__(self, message: str, report: dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


def _engine_call(engine: Any, tool: str, args: dict[str, Any] | None = None, *, deadline: float | None = None) -> dict[str, Any]:
    """One engine tool call -> its structured reply (always a dict). Raises RuntimeError in plain words."""
    timeout = CALL_TIMEOUT_SEC
    if deadline is not None:
        left = deadline - time.monotonic()
        if left <= 0:
            raise RuntimeError("the engine took too long (a plug-in may be stuck loading)")
        timeout = max(1.0, min(CALL_TIMEOUT_SEC, left))
    try:
        r = engine.call("tools/call", {"name": tool, "arguments": args or {}}, timeout=timeout)
    except Exception as e:
        raise RuntimeError(f"{tool}: {e}") from e
    if r is None:
        r = {}
    if not isinstance(r, dict):
        raise RuntimeError(f"{tool}: the engine gave an answer HypnoMix could not read")
    if r.get("isError"):
        txt = "\n".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))
        raise RuntimeError(f"{tool}: {txt or 'failed'}")
    sc = r.get("structuredContent")
    if sc is None:
        txt = "\n".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))
        try:
            sc = json.loads(txt) if txt.strip() else {}
        except ValueError:
            sc = {"text": txt}
    if not isinstance(sc, dict):
        raise RuntimeError(f"{tool}: the engine gave an answer HypnoMix could not read")
    return sc


def _check_plan(plan: Any) -> dict[str, Any]:
    """A plan sent by the window or the Assistant -> the same plan, or ValueError in plain words (a 400, never a 500)."""
    if not isinstance(plan, dict):
        raise ValueError("The build plan is missing. Make a new plan and try again.")
    if plan.get("kind") not in ("instrument_rack", "fx_rack"):
        raise ValueError("The build plan does not say whether it is an instrument or an effect. Make a new plan and try again.")
    devs = plan.get("devices")
    if not isinstance(devs, list) or not devs or not all(isinstance(d, dict) and str(d.get("name") or "").strip() for d in devs):
        raise ValueError("The build plan has no devices. Make a new plan and try again.")
    if plan["kind"] == "instrument_rack" and not any(d.get("role") == "instrument" for d in devs):
        raise ValueError("This instrument plan has no instrument in it. Make a new plan and try again.")
    macros = plan.get("macros") or []
    if not isinstance(macros, list) or not all(isinstance(m, dict) for m in macros):
        raise ValueError("The build plan's knobs are not readable. Make a new plan and try again.")
    if not str(plan.get("name") or "").strip():
        raise ValueError("The build plan has no name. Give it a name and try again.")
    return plan


def _save_plan_to_library(plan: dict[str, Any]) -> dict[str, Any]:
    """Save (or update: same name and kind as an earlier AI custom device) the plan in the FX Chains Library."""
    from hypnomix.app import daw_chains as FXC
    body = {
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
    }
    want = str(plan["name"]).strip().lower()
    for c in (FXC.list_chains().get("chains") or []):
        if (not c.get("builtin") and str(c.get("name") or "").strip().lower() == want
                and c.get("kind") == plan["kind"] and "ai-custom" in (c.get("tags") or [])):
            body["id"] = c["id"]                     # building it again updates it, never stacks copies
            break
    return FXC.save_chain(body)


def _num(v: Any) -> float:
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    f = float(v)
    if f != f or f in (float("inf"), float("-inf")):
        raise ValueError("not a finite number")
    return f


def _macro_position(m: dict[str, Any]) -> float:
    lo, hi = _num(m.get("min", 0.0)), _num(m.get("max", 1.0))
    d = _num(m.get("default", lo))
    return 0.0 if hi == lo else round(max(0.0, min(1.0, (d - lo) / (hi - lo))), 4)


def _summary(report: dict[str, Any]) -> str:
    devs = report.get("added_devices") or []
    macs = report.get("mapped_macros") or []
    n_dev = sum(1 for d in devs if d.get("loaded"))
    n_mac = sum(1 for m in macs if m.get("mapped"))
    return (f"{n_dev} of {report.get('planned_devices', len(devs))} devices loaded, "
            f"{n_mac} of {report.get('planned_macros', len(macs))} knobs connected")


def build_custom_device(
    params: dict[str, Any],
    *,
    engine: Any = None,
    save_to_library: bool = True,
) -> dict[str, Any]:
    """Build a custom instrument or FX rack on the engine, then save it to the Library.

    Order: check every device exists on the engine, make the track (instrument: always a new MIDI track; effect: the
    track named by track_id, which is required), load the devices, set their values, group them in a rack and map the 8
    macros. Only when all of that worked is it saved to the Library. Any failure removes what this build made and
    raises BuildFailed (the route answers 422 with the plain reason and what was cleaned up)."""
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

    if isinstance(params.get("macros"), list) and params["macros"]:
        plan = dict(plan, macros=params["macros"])
    if isinstance(params.get("devices"), list) and params["devices"]:
        plan = dict(plan, devices=params["devices"])
    if params.get("name"):
        plan = dict(plan, name=str(params["name"]).strip()[:80])
    plan = _check_plan(plan)
    macros = list(plan.get("macros") or [])[:8]

    if engine is None or not engine.connected():
        saved_chain = _save_plan_to_library(plan) if save_to_library else None
        return {
            "ok": True,
            "built": False,
            "applied_to_engine": False,
            "offline_note": ("HypnoDAW's engine is not running, so nothing was put on a track. "
                             + ("The device is saved in your Library: load it from there once the engine runs."
                                if save_to_library else "")).strip(),
            "plan": plan,
            "saved_chain": saved_chain,
            "track_id": None,
            "added_devices": [],
            "mapped_macros": [],
        }

    kind = plan["kind"]
    track_id = str(params.get("track_id") or "").strip() if kind == "fx_rack" else ""
    if kind == "fx_rack" and not track_id:
        raise ValueError("Pick the track for this effect first, then build it again.")

    deadline = time.monotonic() + BUILD_DEADLINE_SEC

    def call(tool: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        return _engine_call(engine, tool, args, deadline=deadline)

    report: dict[str, Any] = {
        "planned_devices": len(plan["devices"]),
        "planned_macros": len(macros),
        "added_devices": [],
        "mapped_macros": [],
        "skipped_params": [],
        "cleanup": [],
    }
    made: dict[str, Any] = {"track": None, "plugins": [], "rack": None, "maps": []}

    def fail(reason: str) -> BuildFailed:
        report["cleanup"] = _undo_build(engine, made, track_id)
        left = [c for c in report["cleanup"] if not c.get("ok")]
        tail = ("Nothing was left behind." if not left else
                "HypnoMix could not remove everything it made: " + "; ".join(c["what"] for c in left) + ". Delete it by hand.")
        return BuildFailed(f"Not built: {reason} ({_summary(report)}). {tail}", report)

    # 1. every device must be on this engine, or nothing is made at all
    try:
        av = call("plugin_list_available", {})
    except RuntimeError as e:
        raise BuildFailed(f"Not built: {e}. Nothing was changed.", report) from e
    available = av.get("plugins") if isinstance(av.get("plugins"), list) else []
    resolved = [_resolve_engine_plugin(available, d) for d in plan["devices"]]
    missing = [d["name"] for d, r in zip(plan["devices"], resolved) if not r or not r.get("uniqueId") or not r.get("type")]
    if missing:
        raise BuildFailed(f"Not built: HypnoDAW's engine does not have {', '.join(missing)}. Nothing was changed.", report)

    try:
        if kind == "fx_rack":
            info = call("track_get_info", {"id": track_id})
            if not str(info.get("id") or ""):
                raise ValueError("That track is gone. Pick the track for this effect again.")
            busy = [m.get("index") for m in (call("macro_list", {"track_id": track_id}).get("macros") or [])
                    if isinstance(m, dict) and m.get("targets")]
            if busy:
                raise ValueError("This track's Macro knobs are already in use. Build the effect on another track, "
                                 "or clear its macros first.")
    except RuntimeError as e:
        raise BuildFailed(f"Not built: {e}. Nothing was changed.", report) from e

    try:
        # 2. the track and its devices
        device_index: dict[str, int] = {}
        device_params: dict[str, dict[str, dict[str, Any]]] = {}
        for dv, res in zip(plan["devices"], resolved):
            if kind == "instrument_rack" and dv.get("role") == "instrument" and made["track"] is None:
                r = call("track_add_midi", {"name": plan["name"], "instrument": res["uniqueId"]})
                tid = str(r.get("trackId") or r.get("track_id") or r.get("id") or "")
                if not tid:
                    raise RuntimeError("the engine did not make the new MIDI track")
                made["track"] = track_id = tid
                inst = r.get("instrument") if isinstance(r.get("instrument"), dict) else {}
                p_idx = inst.get("pluginIndex")
            else:
                if not track_id:
                    raise RuntimeError("the instrument has to come first in the plan")
                if str(res.get("type")).lower() == "lua":
                    r = call("plugin_add_by_plugin_id", {"id": track_id, "pluginId": res.get("pluginId") or ("lua:" + res["uniqueId"])})
                else:
                    r = call("plugin_add_by_unique_id", {"id": track_id, "uniqueId": res["uniqueId"], "type": res["type"]})
                p_idx = r.get("pluginIndex")
                if isinstance(p_idx, int) and not isinstance(p_idx, bool):
                    made["plugins"].append(p_idx)
            if not isinstance(p_idx, int) or isinstance(p_idx, bool) or p_idx < 0:
                report["added_devices"].append({"name": dv["name"], "loaded": False})
                raise RuntimeError(f"{dv['name']} did not load")
            device_index[dv["name"].lower()] = p_idx
            desc = call("plugin_get_description", {"id": track_id, "pluginIndex": p_idx})
            plist = desc.get("parameters") if isinstance(desc.get("parameters"), list) else []
            pmap = {str(q.get("label") or "").lower(): q for q in plist if isinstance(q, dict) and q.get("isInput") is not False}
            device_params[dv["name"].lower()] = pmap
            applied: dict[str, float] = {}
            for pk, pv in (dv.get("params") or {}).items():
                q = pmap.get(str(pk).lower())
                if q is None or not isinstance(q.get("index"), int):
                    report["skipped_params"].append(f"{dv['name']}: {pk} (no such knob)")
                    continue
                try:
                    val = _num(pv)
                except (TypeError, ValueError):
                    report["skipped_params"].append(f"{dv['name']}: {pk} (not a number)")
                    continue
                lo, hi = q.get("lower"), q.get("upper")
                if isinstance(lo, (int, float)) and val < lo:
                    val = float(lo)
                if isinstance(hi, (int, float)) and val > hi:
                    val = float(hi)
                call("plugin_set_parameter_by_index_value",
                     {"id": track_id, "pluginIndex": p_idx, "parameterIndex": q["index"], "value": val})
                applied[str(pk)] = val
            report["added_devices"].append({"name": res.get("name") or dv["name"], "pluginIndex": p_idx, "loaded": True,
                                            "applied_params": applied})

        # 3. one rack around them
        rk = call("rack_create", {"track_id": track_id, "name": plan["name"],
                                  "plugin_indices": [d["pluginIndex"] for d in report["added_devices"]]})
        made["rack"] = str(rk.get("rackId") or rk.get("rack_id") or "") or None
        if not made["rack"]:
            raise RuntimeError("the engine did not make the rack")

        # 4. the 8 macros, each on its real parameter, in that parameter's own units
        for i, m in enumerate(macros):
            idx = int(m.get("index", i))
            entry: dict[str, Any] = {"index": idx, "name": m.get("name"), "mapped": False}
            report["mapped_macros"].append(entry)
            p_idx = device_index.get(str(m.get("target_device") or "").lower())
            q = (device_params.get(str(m.get("target_device") or "").lower()) or {}).get(str(m.get("target_param") or "").lower())
            if p_idx is None or q is None:
                raise RuntimeError(f"knob {idx + 1} ({m.get('name')}) has no {m.get('target_param')} on {m.get('target_device')}")
            mp = call("macro_map", {"track_id": track_id, "macro_index": idx, "plugin_index": p_idx,
                                    "parameter_index": q["index"], "min": _num(m.get("min", 0.0)),
                                    "max": _num(m.get("max", 1.0))})
            mid = str(mp.get("mappingId") or "")
            if not mid:
                raise RuntimeError(f"knob {idx + 1} ({m.get('name')}) was not connected")
            made["maps"].append((idx, mid))
            entry.update(mapped=True, mapping_id=mid, plugin_index=p_idx, parameter_index=q["index"])
        for i, m in enumerate(macros):
            call("macro_set", {"track_id": track_id, "macro_index": int(m.get("index", i)),
                               "value": _macro_position(m), "name": str(m.get("name") or f"Macro {i + 1}")[:40]})

        # 5. read it back with the engine's own calls: every knob must list its target
        listed = {int(x.get("index")): x for x in (call("macro_list", {"track_id": track_id}).get("macros") or [])
                  if isinstance(x, dict) and isinstance(x.get("index"), int)}
        for e in report["mapped_macros"]:
            tg = (listed.get(e["index"]) or {}).get("targets") or []
            if not any(isinstance(t, dict) and t.get("mappingId") == e.get("mapping_id") for t in tg):
                e["mapped"] = False
                raise RuntimeError(f"knob {e['index'] + 1} ({e['name']}) does not show its target when read back")
    except BuildFailed:
        raise
    except Exception as e:
        raise fail(str(e)) from e

    saved_chain, library_note = None, ""
    if save_to_library:
        try:
            saved_chain = _save_plan_to_library(plan)
        except Exception as e:                  # the device is on the track already: say so (a "failed" would make the
            library_note = f"Built, but not saved to your Library: {e}"   # user build it again and stack tracks)
    return {
        "ok": True,
        "built": True,
        "library_note": library_note,
        "applied_to_engine": True,
        "summary": _summary(report),
        "track_id": track_id,
        "created_track": made["track"] is not None,
        "rack_id": made["rack"],
        "plan": plan,
        "saved_chain": saved_chain,
        "added_devices": report["added_devices"],
        "mapped_macros": report["mapped_macros"],
        "skipped_params": report["skipped_params"],
    }


def _undo_build(engine: Any, made: dict[str, Any], track_id: str) -> list[dict[str, Any]]:
    """Remove what a failed build made: its new track, or (on the user's own track) its knob mappings, rack and
    plug-ins, newest first. -> one {"what", "ok"} per step."""
    deadline = time.monotonic() + ROLLBACK_SEC
    steps: list[dict[str, Any]] = []

    def step(what: str, tool: str, args: dict[str, Any]) -> None:
        try:
            _engine_call(engine, tool, args, deadline=deadline)
            steps.append({"what": what, "ok": True})
        except Exception as e:
            steps.append({"what": what, "ok": False, "error": str(e)})

    if made.get("track"):
        step("the new track", "track_remove", {"track_id": made["track"], "confirm": True})
        return steps
    for idx, mid in reversed(made.get("maps") or []):
        step(f"knob {idx + 1}'s mapping", "macro_unmap", {"track_id": track_id, "macro_index": idx, "mapping_id": mid})
    if made.get("rack"):
        step("the rack", "rack_delete", {"rack_id": made["rack"], "keep_plugins": True, "confirm": True})
    for p_idx in sorted(made.get("plugins") or [], reverse=True):
        step(f"plug-in {p_idx + 1}", "plugin_remove", {"id": track_id, "pluginIndex": p_idx})
    return steps


# ---------------------------------------------------------------- REST Routes
ROOT = "/api/daw/custom-device"


def _installed_names(engine: Any) -> list[str]:
    if engine is None or not engine.connected():
        return []
    try:
        av = _engine_call(engine, "plugin_list_available", {})
    except Exception:
        return []
    plist = av.get("plugins") if isinstance(av.get("plugins"), list) else []
    return [str(p.get("name") or "") for p in plist if isinstance(p, dict) and p.get("name")]


def handle(method: str, path: str, body: Any = None, *, engine: Any = None) -> tuple[int, dict[str, Any]] | None:
    m = str(method or "").upper()
    if path != ROOT and not path.startswith(ROOT + "/"):
        return None
    b = body if isinstance(body, dict) else {}
    try:
        if m == "GET" and path == ROOT + "/archetypes":
            return 200, {"ok": True, "archetypes": list_archetypes(b.get("kind"))}
        if path == ROOT + "/store-recommend":
            # the platform is this computer's, never one the page or the Assistant names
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
            installed = list(b.get("installed_plugins") or []) or _installed_names(engine)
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
        if m == "POST" and path == ROOT + "/wtscript":
            # The page picks a style and a name. It cannot send Lua or name a folder: see surge_wtscript.py.
            make = SWT.save_surge_wtscript if b.get("save") is True else SWT.generate_surge_wtscript
            return 200, make(b.get("prompt"), name=b.get("name"), style=b.get("style"), frames=b.get("frames"),
                             hq=b.get("hq") is True)
        if m == "POST" and path == ROOT + "/build":
            res = build_custom_device(
                b,
                engine=engine,
                save_to_library=bool(b.get("save_to_library", True)),
            )
            return 200, res
    except BuildFailed as e:
        return 422, dict({"ok": False, "built": False, "error": str(e)}, **e.report)
    except SWT.SurgeNotReady as e:
        return 422, {"ok": False, "error": str(e), "surge": e.status}
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:
        return 500, {"ok": False, "error": str(e)}
    return 404, {"ok": False, "error": "not found"}
