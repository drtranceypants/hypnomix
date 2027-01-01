"""HypnoDAW · Generative Music Backend (/api/daw/generate).

Discrete, opt-in composition engine for:
  1. Making a song from scratch (4-stem editable MIDI + studio instrument presets)
  2. Adding a key-, scale-, and tempo-locked instrument part to an existing song
  3. Reporting availability of local open-weight audio models (ACE-Step, MusicGen-Melody,
     Stable Audio Open) and cloud audio APIs (Replicate).

All MIDI generation uses deterministic, music-theory-grounded harmony, voice leading,
scale quantization, and genre groove templates — zero network calls required.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import math
import os
import random
import re
import sys
import time
import uuid
from bisect import bisect_left
from operator import itemgetter
from pathlib import Path
from typing import Any

from hypnomix.app import daw_drum_kits

ROOT_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
ROOT_ALIASES = {
    "C": 0, "C#": 1, "DB": 1, "D": 2, "D#": 3, "EB": 3, "E": 4,
    "F": 5, "F#": 6, "GB": 6, "G": 7, "G#": 8, "AB": 8, "A": 9,
    "A#": 10, "BB": 10, "B": 11,
}

SCALES: dict[str, list[int]] = {
    "Major": [0, 2, 4, 5, 7, 9, 11],
    "Minor": [0, 2, 3, 5, 7, 8, 10],
    "Dorian": [0, 2, 3, 5, 7, 9, 10],
    "Phrygian": [0, 1, 3, 5, 7, 8, 10],
    "Lydian": [0, 2, 4, 6, 7, 9, 11],
    "Mixolydian": [0, 2, 4, 5, 7, 9, 10],
    "Harmonic Minor": [0, 2, 3, 5, 7, 8, 11],
    "Pentatonic Minor": [0, 3, 5, 7, 10],
    "Pentatonic Major": [0, 2, 4, 7, 9],
    "Blues": [0, 3, 5, 6, 7, 10],
}

STYLES: dict[str, dict[str, Any]] = {
    "indie": {
        "label": "Warm Indie Pop",
        "bpm": 96,
        "prog_minor": [0, 5, 2, 6],   # i - VI - III - VII
        "prog_major": [0, 4, 5, 3],   # I - V - vi - IV
        "swing": 0.08,
        "seventh": False,
        "drum_style": "indie",
    },
    "house": {
        "label": "Deep House",
        "bpm": 124,
        "prog_minor": [0, 3, 5, 4],   # i - iv - VI - v
        "prog_major": [0, 5, 3, 4],
        "swing": 0.14,
        "seventh": True,
        "drum_style": "house",
    },
    "lofi": {
        "label": "Lo-Fi Chill",
        "bpm": 82,
        "prog_minor": [1, 4, 0, 5],   # ii - v - i - VI
        "prog_major": [3, 4, 2, 5],   # IV - V - iii - vi
        "swing": 0.24,
        "seventh": True,
        "drum_style": "lofi",
    },
    "trap": {
        "label": "Trap / 808",
        "bpm": 140,
        "prog_minor": [0, 5, 0, 6],   # i - VI - i - VII
        "prog_major": [0, 5, 3, 4],
        "swing": 0.04,
        "seventh": False,
        "drum_style": "trap",
    },
    "synthwave": {
        "label": "Synthwave",
        "bpm": 112,
        "prog_minor": [0, 5, 2, 6],
        "prog_major": [0, 5, 3, 4],
        "swing": 0.0,
        "seventh": False,
        "drum_style": "synthwave",
    },
    "neosoul": {
        "label": "Neo-Soul",
        "bpm": 88,
        "prog_minor": [3, 2, 1, 0],
        "prog_major": [1, 4, 0, 5],
        "swing": 0.28,
        "seventh": True,
        "drum_style": "lofi",
    },
    "ambient": {
        "label": "Ambient / Film",
        "bpm": 76,
        "prog_minor": [0, 5, 3, 6],
        "prog_major": [0, 3, 5, 4],
        "swing": 0.0,
        "seventh": True,
        "drum_style": "ambient",
    },
    "funk": {
        "label": "Funk Groove",
        "bpm": 108,
        "prog_minor": [0, 0, 3, 4],
        "prog_major": [0, 3, 0, 4],
        "swing": 0.18,
        "seventh": True,
        "drum_style": "funk",
    },
    "dubstep": {
        "label": "Melodic Dubstep",
        "bpm": 140,
        "prog_minor": [0, 5, 2, 6],   # i - VI - III - VII
        "prog_major": [0, 4, 5, 3],   # I - V - vi - IV
        "swing": 0.0,
        "seventh": True,
        "drum_style": "dubstep",
    },
}

INSTRUMENT_META: dict[str, dict[str, str]] = {
    "drums":   {"name": "AI Drums",     "color": "#d4845a", "plugin": "Drum Rack · Studio Kit"},
    "bass":    {"name": "AI Bass",      "color": "#5b9a8b", "plugin": "Surge XT · Warm Sub Bass"},
    "chords":  {"name": "AI Keys",      "color": "#7b8fd6", "plugin": "Dexed · Electric Piano"},
    "pad":     {"name": "AI Synth Pad", "color": "#a87fd4", "plugin": "Surge XT · Velvet Pad"},
    "lead":    {"name": "AI Melody",    "color": "#d6a45b", "plugin": "Surge XT · Pluck Lead"},
    "arp":     {"name": "AI Arp",       "color": "#5fb4c8", "plugin": "Surge XT · Analog Arp"},
    "guitar":  {"name": "AI Guitar",    "color": "#c87d68", "plugin": "Sfizz · Clean Strat"},
    "strings": {"name": "AI Strings",   "color": "#8eb87a", "plugin": "Sfizz · Chamber Strings"},
}


def _parse_root(raw: Any) -> tuple[str, int]:
    s = str(raw or "A").strip().upper()
    if s in ROOT_ALIASES:
        pc = ROOT_ALIASES[s]
        return ROOT_NAMES[pc], pc
    return "A", 9


def _parse_scale(raw: Any) -> tuple[str, list[int]]:
    s = str(raw or "Minor").strip()
    for name, ivs in SCALES.items():
        if name.lower() == s.lower():
            return name, ivs
    return "Minor", SCALES["Minor"]


def _is_minor_like(scale_name: str) -> bool:
    return scale_name in ("Minor", "Dorian", "Phrygian", "Harmonic Minor", "Pentatonic Minor", "Blues")


def _degree_midi(root_pc: int, ivs: list[int], degree: int, octave: int) -> int:
    n = len(ivs)
    oct_shift, idx = divmod(degree, n)
    midi = 12 * (octave + 1 + oct_shift) + root_pc + ivs[idx]
    return max(24, min(108, midi))


def _chord_label(root_pc: int, ivs: list[int], degree: int, seventh: bool) -> str:
    n = len(ivs)
    base_pc = (root_pc + ivs[degree % n]) % 12
    third_pc = (root_pc + ivs[(degree + 2) % n]) % 12
    fifth_pc = (root_pc + ivs[(degree + 4) % n]) % 12
    iv3 = (third_pc - base_pc) % 12
    iv5 = (fifth_pc - base_pc) % 12
    name = ROOT_NAMES[base_pc]
    if iv3 == 3 and iv5 == 6:
        qual = "dim"
    elif iv3 == 3:
        qual = "m7" if seventh else "m"
    elif iv3 == 4:
        qual = "maj7" if seventh else ""
    else:
        qual = "sus"
    return f"{name}{qual}"


def _swing_offset(beat_pos: float, swing: float) -> float:
    frac = beat_pos % 0.5
    if abs(frac - 0.25) < 0.02:
        return round(swing * 0.14, 4)
    return 0.0


def _refit_bars(notes: list[dict[str, Any]], bars: int, beats_per_bar: float) -> list[dict[str, Any]]:
    """Re-bar a pattern written in 4-beat bars so it fills bars of ``beats_per_bar`` beats.

    Shorter bars keep the opening of the pattern, with notes trimmed at the bar line.
    Longer bars repeat a 2-beat cell from beat 5 on: the pattern's second half when it
    starts with a hit there, its opening otherwise.
    """
    if beats_per_bar == 4.0:
        return notes
    cells: list[list[tuple[float, dict[str, Any]]]] = [[] for _ in range(bars)]
    for n in notes:
        b = min(bars - 1, int(n["start"] // 4.0))
        cells[b].append((n["start"] - b * 4.0, n))

    out: list[dict[str, Any]] = []
    for b, cell in enumerate(cells):
        placed = [(st, n) for st, n in cell if st < beats_per_bar - 0.01]
        if beats_per_bar > 4.0:
            src = 2.0 if any(2.0 <= st < 2.1 for st, _ in cell) else 0.0
            tail = [(st - src, n) for st, n in cell if src <= st < src + 2.0 and n["pitch"] != 49]
            at = 4.0
            while at < beats_per_bar - 0.01:
                placed.extend((at + st, n) for st, n in tail if at + st < beats_per_bar - 0.01)
                at += 2.0
        for st, n in placed:
            out.append({
                **n,
                "start": round(b * beats_per_bar + st, 4),
                "dur": round(max(0.05, min(n["dur"], beats_per_bar - st)), 4),
            })
    return out


def _gen_drums(bars: int, style_id: str, energy: float, swing: float, rng: random.Random, variant: int, beats_per_bar: float = 4.0) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    ds = STYLES.get(style_id, STYLES["indie"])["drum_style"]
    vel_scale = 0.72 + 0.36 * energy

    def add(pitch: int, start: float, dur: float, vel: int) -> None:
        v = max(24, min(127, int(vel * vel_scale + rng.randint(-6, 6))))
        t = round(max(0.0, start + _swing_offset(start, swing)), 4)
        if t < bars * 4:
            notes.append({"pitch": pitch, "start": t, "dur": round(dur, 4), "vel": v})

    for b in range(bars):
        o = b * 4.0
        is_turn = (b % 4 == 3)
        if b == 0 or (b % 8 == 0 and energy > 0.45):
            add(49, o, 0.5, 92)  # Crash

        if ds == "house":
            for k in range(4):
                add(36, o + k, 0.25, 114)
            add(39, o + 1.0, 0.2, 102)
            add(39, o + 3.0, 0.2, 104)
            for h in range(4):
                add(46, o + h + 0.5, 0.25, 86)
                if energy > 0.5 or variant == 1:
                    add(42, o + h + 0.25, 0.15, 58)
                    add(42, o + h + 0.75, 0.15, 64)
        elif ds == "trap":
            kick_pos = [0.0, 1.5, 2.75] if variant != 2 else [0.0, 2.5]
            for kp in kick_pos:
                add(36, o + kp, 0.3, 116)
            add(38, o + 2.0, 0.25, 110)
            if variant == 1:
                add(39, o + 2.0, 0.2, 86)
            for s in range(8):
                pos = o + s * 0.5
                add(42, pos, 0.15, 76 if s % 2 == 0 else 58)
                if (s in (3, 7) and energy > 0.45) or (is_turn and s == 6):
                    add(42, pos + 0.16, 0.12, 62)
                    add(42, pos + 0.33, 0.12, 68)
        elif ds == "lofi":
            for kp in ([0.0, 1.75, 2.5] if variant == 1 else [0.0, 2.5]):
                add(36, o + kp, 0.3, 98)
            add(38, o + 1.0, 0.25, 92)
            add(38, o + 3.0, 0.25, 96)
            if variant != 2:
                for h in range(8):
                    add(42, o + h * 0.5, 0.18, 66 if h % 2 == 0 else 48)
        elif ds == "funk":
            for kp in [0.0, 0.75, 2.5, 3.25][: (3 if variant == 2 else 4)]:
                add(36, o + kp, 0.25, 110)
            add(38, o + 1.0, 0.22, 108)
            add(38, o + 3.0, 0.22, 110)
            add(38, o + 1.75, 0.15, 52)  # Ghost snare
            add(38, o + 3.75, 0.15, 56)
            for h in range(16):
                if h % 2 == 0 or energy > 0.55:
                    add(42, o + h * 0.25, 0.12, 74 if h % 4 == 0 else 52)
        elif ds == "ambient":
            add(36, o, 0.4, 72)
            if variant != 2:
                add(42, o + 1.0, 0.25, 44)
                add(42, o + 3.0, 0.25, 48)
            if energy > 0.55:
                add(39, o + 2.0, 0.3, 58)
        elif ds == "dubstep":
            # Half-time dubstep: heavy kick on beat 1, big snare+clap on beat 3
            add(36, o, 0.35, 120)
            if variant == 1 or (b % 2 == 1 and energy > 0.5):
                add(36, o + 2.75, 0.25, 102)
            add(38, o + 2.0, 0.3, 118)
            add(39, o + 2.0, 0.25, 96)
            for h in range(8):
                is_open = (h == 6 and energy > 0.5)
                add(46 if is_open else 42, o + h * 0.5, 0.16, 80 if h % 2 == 0 else 60)
            if is_turn and energy > 0.5:
                for fi in range(4):
                    add(38, o + 3.0 + fi * 0.25, 0.18, 86 + fi * 8)
        else:  # indie / synthwave
            kicks = [0.0, 2.0, 2.5] if ds == "synthwave" else [0.0, 1.5, 2.5]
            if variant == 2:
                kicks = [0.0, 2.5]
            for kp in kicks:
                add(36, o + kp, 0.25, 108)
            add(38, o + 1.0, 0.25, 104)
            add(38, o + 3.0, 0.25, 106)
            for h in range(8):
                add(42, o + h * 0.5, 0.18, 78 if h % 2 == 0 else 60)
            if is_turn and energy > 0.4:
                add(38, o + 3.5, 0.2, 86)
                add(38, o + 3.75, 0.2, 94)

    return _refit_bars(notes, bars, beats_per_bar)


BASS_LOW = 28          # E1, the lowest string of a bass
GUITAR_HIGH = 76       # E5: where the melody of an accompanying guitar still sounds full


def _bass_register(pitch: int) -> int:
    """The same note where a bass plays it: from E1 to D#2 (one octave up is left to the octave notes)."""
    return BASS_LOW + (int(pitch) - BASS_LOW) % 12


def _gen_bass(bars: int, root_pc: int, ivs: list[int], prog: list[int], style_id: str, energy: float, swing: float, rng: random.Random, variant: int, beats_per_bar: float = 4.0) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    vel_scale = 0.78 + 0.28 * energy
    for b in range(bars):
        deg = prog[b % len(prog)]
        o = b * 4.0
        r_note = _bass_register(_degree_midi(root_pc, ivs, deg, 2))
        fifth = _bass_register(_degree_midi(root_pc, ivs, deg + 4, 2))
        oct_up = r_note + 12
        if style_id == "house":
            pattern = [(0.5, 0.4, r_note), (1.5, 0.4, r_note), (2.25, 0.45, fifth), (3.5, 0.4, oct_up if variant == 1 else r_note)]
        elif style_id == "trap":
            pattern = [(0.0, 1.4, r_note), (1.5, 1.1, r_note), (2.75, 1.0, fifth if variant == 1 else r_note)]
        elif style_id == "synthwave":
            pattern = [(i * 0.5, 0.42, oct_up if (variant == 1 and i % 2 == 1) else r_note) for i in range(8)]
        elif style_id == "ambient":
            pattern = [(0.0, 3.8, r_note)]
        elif style_id == "dubstep":
            # Half-time sub + wobble phrasing
            if variant == 1:
                pattern = [(0.0, 1.4, r_note), (1.5, 0.45, fifth), (2.0, 1.4, r_note), (3.5, 0.4, oct_up)]
            else:
                pattern = [(0.0, 1.85, r_note), (2.0, 1.85, fifth if b % 2 == 1 else r_note)]
        else:
            if variant == 2:
                pattern = [(0.0, 1.8, r_note), (2.5, 1.3, fifth)]
            elif variant == 1:
                pattern = [(0.0, 0.9, r_note), (1.5, 0.7, r_note), (2.5, 0.7, fifth), (3.5, 0.45, oct_up)]
            else:
                pattern = [(0.0, 1.4, r_note), (1.5, 0.9, r_note), (2.5, 1.2, fifth if b % 2 == 1 else r_note)]
        for st, dur, pitch in pattern:
            t = round(o + st + _swing_offset(st, swing), 4)
            v = max(36, min(124, int(98 * vel_scale + rng.randint(-5, 5))))
            notes.append({"pitch": pitch, "start": t, "dur": round(dur, 4), "vel": v})
    return _refit_bars(notes, bars, beats_per_bar)


def _gen_chords(bars: int, root_pc: int, ivs: list[int], prog: list[int], seventh: bool, style_id: str, energy: float, swing: float, rng: random.Random, variant: int, is_pad: bool = False, beats_per_bar: float = 4.0) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    vel_base = 74 if is_pad else 86
    vel_scale = 0.78 + 0.28 * energy
    for b in range(bars):
        deg = prog[b % len(prog)]
        o = b * 4.0
        chord_degs = [deg, deg + 2, deg + 4] + ([deg + 6] if seventh else [])
        pitches = []
        for cd in chord_degs:
            p = _degree_midi(root_pc, ivs, cd, 3)
            while p < 50:
                p += 12
            while p > 74:
                p -= 12
            pitches.append(p)
        pitches = sorted(set(pitches))

        if is_pad or style_id == "ambient":
            hits = [(0.0, 3.85)]
        elif style_id == "house":
            hits = [(0.0, 0.45), (0.75, 0.4), (1.5, 0.55), (2.5, 0.45), (3.25, 0.4)] if variant != 2 else [(0.0, 1.5), (2.0, 1.6)]
        elif style_id == "funk":
            hits = [(0.5, 0.3), (1.5, 0.35), (2.25, 0.25), (3.5, 0.35)]
        elif style_id in ("lofi", "neosoul"):
            hits = [(0.0, 1.85), (2.0, 1.85)] if variant != 1 else [(0.0, 1.4), (1.5, 1.1), (2.75, 1.1)]
        else:
            hits = [(0.0, 1.8), (2.0, 1.8)] if variant == 0 else ([(0.0, 0.9), (1.0, 0.9), (2.0, 0.9), (3.0, 0.9)] if variant == 1 else [(0.0, 3.7)])

        for st, dur in hits:
            for idx, p in enumerate(pitches):
                strum = idx * 0.015 if style_id in ("lofi", "neosoul", "indie") else 0.0
                t = round(o + st + strum + _swing_offset(st, swing), 4)
                v = max(32, min(122, int(vel_base * vel_scale + rng.randint(-6, 6))))
                notes.append({"pitch": p, "start": t, "dur": round(dur, 4), "vel": v})
    return _refit_bars(notes, bars, beats_per_bar)


def _gen_melody_or_arp(bars: int, root_pc: int, ivs: list[int], prog: list[int], instrument: str, energy: float, swing: float, rng: random.Random, variant: int, beats_per_bar: float = 4.0) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    vel_scale = 0.78 + 0.28 * energy
    for b in range(bars):
        deg = prog[b % len(prog)]
        o = b * 4.0
        chord_tones = [deg, deg + 2, deg + 4, deg + 7]
        if instrument == "arp":
            step = 0.25 if (energy > 0.55 and variant != 2) else 0.5
            count = int(4.0 / step)
            for i in range(count):
                cd = chord_tones[i % len(chord_tones)] if variant != 1 else chord_tones[(i * 2) % len(chord_tones)]
                p = _degree_midi(root_pc, ivs, cd, 4)
                t = round(o + i * step + _swing_offset(i * step, swing), 4)
                v = max(40, min(118, int((84 if i % 4 == 0 else 68) * vel_scale + rng.randint(-5, 5))))
                notes.append({"pitch": p, "start": t, "dur": round(step * 0.82, 4), "vel": v})
        elif instrument == "guitar":
            # Syncopated rhythmic guitar motif locked to chord tones
            slots = [(0.0, 0.45, 0), (0.75, 0.35, 1), (1.5, 0.45, 2), (2.5, 0.5, 1), (3.25, 0.45, 3)]
            if variant == 2:
                slots = [(0.0, 0.9, 0), (1.5, 0.8, 2), (2.5, 1.1, 1)]
            for st, dur, ci in slots:
                p = _degree_midi(root_pc, ivs, chord_tones[ci % len(chord_tones)], 4)
                while p > GUITAR_HIGH:
                    p -= 12
                t = round(o + st + _swing_offset(st, swing), 4)
                v = max(42, min(120, int(86 * vel_scale + rng.randint(-6, 6))))
                notes.append({"pitch": p, "start": t, "dur": round(dur, 4), "vel": v})
        else:
            # Melodic hook: phrase across 2-bar arch, resting naturally on bar ends
            slots = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5]
            density = 0.45 + 0.38 * energy - (0.12 if variant == 2 else 0.0)
            last_deg = deg + 2
            for idx, st in enumerate(slots):
                if b % 2 == 1 and idx >= 6:
                    continue  # leave breath at end of 2-bar phrase
                if idx != 0 and rng.random() > density:
                    continue
                if idx in (0, 4):
                    cur_deg = rng.choice(chord_tones[:3])
                else:
                    step_move = rng.choice([-2, -1, 0, 1, 2])
                    cur_deg = last_deg + step_move
                last_deg = cur_deg
                p = _degree_midi(root_pc, ivs, cur_deg, 4)
                dur = 0.75 if (idx in (0, 4) or variant == 2) else 0.42
                t = round(o + st + _swing_offset(st, swing), 4)
                v = max(44, min(122, int((92 if idx in (0, 4) else 76) * vel_scale + rng.randint(-6, 6))))
                notes.append({"pitch": p, "start": t, "dur": round(dur, 4), "vel": v})
    return _refit_bars(notes, bars, beats_per_bar)


def _build_track(instrument: str, bars: int, root_pc: int, ivs: list[int], prog: list[int], style_id: str, energy: float, swing: float, rng: random.Random, variant: int, beats_per_bar: float = 4.0) -> dict[str, Any]:
    meta = INSTRUMENT_META.get(instrument, INSTRUMENT_META["chords"])
    seventh = STYLES.get(style_id, STYLES["indie"])["seventh"]
    if instrument == "drums":
        notes = _gen_drums(bars, style_id, energy, swing, rng, variant, beats_per_bar=beats_per_bar)
    elif instrument == "bass":
        notes = _gen_bass(bars, root_pc, ivs, prog, style_id, energy, swing, rng, variant, beats_per_bar=beats_per_bar)
    elif instrument in ("chords", "pad", "strings"):
        notes = _gen_chords(bars, root_pc, ivs, prog, seventh, style_id, energy, swing, rng, variant, is_pad=(instrument in ("pad", "strings")), beats_per_bar=beats_per_bar)
    else:
        notes = _gen_melody_or_arp(bars, root_pc, ivs, prog, instrument, energy, swing, rng, variant, beats_per_bar=beats_per_bar)
    return {
        "instrument": instrument,
        "name": meta["name"],
        "color": meta["color"],
        "plugin": meta["plugin"],
        "kind": "midi",
        "notes": notes,
    }


def _detect_local_model(name: str | tuple[str, ...], pkg: str) -> bool:
    base = Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix")
    try:
        base = base.expanduser()
    except RuntimeError:
        pass  # "~name" for a user this computer does not have: use the path as written
    base = base / "models"
    names = [name] if isinstance(name, str) else list(name)
    for n in names:
        models_dir = base / n
        try:
            # A plain file with the model's name, or a folder that cannot be
            # read, means "not installed": it must not crash the status check.
            if models_dir.is_dir() and any(models_dir.iterdir()):
                return True
        except OSError:
            continue
    try:
        return importlib.util.find_spec(pkg) is not None
    except Exception:
        return False


# Which local models are installed is asked on every status poll. The answer is kept for
# MODEL_CACHE_S at most, and dropped at once when a model folder or a Python package folder changes.
MODEL_CACHE_S = 2.0
_LOCAL_MODELS: dict[str, tuple[str, tuple[str, ...]]] = {
    "ace_step": ("acestep", ("ace-step-1.5", "ace-step")),
    "tangoflux": ("tangoflux", ("tangoflux", "tango-flux")),
    "musicgen": ("audiocraft", ("musicgen",)),
    "stable_audio": ("stable_audio_tools", ("stable-audio",)),
    "ace_flash": ("acemusic", ("ace-music-v1-flash",)),
}
_MODEL_FOLDERS = tuple(n for _, names in _LOCAL_MODELS.values() for n in names)
_model_cache: tuple[float, tuple[Any, ...], dict[str, bool]] | None = None


def _mtime_ns(path: Any) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except (OSError, ValueError, TypeError):
        return 0


def _folder_mark(path: str) -> tuple[int, int]:
    """Changes when something is added or taken away. The time alone is not enough: Windows' clock ticks only every
    15 ms or so, and a file written into a folder within the same tick leaves the folder's time as it was."""
    at = _mtime_ns(path)
    try:
        return at, len(os.listdir(path)) if at else 0
    except OSError:
        return at, 0


def _model_signature() -> tuple[Any, ...]:
    home = os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix"
    base = os.path.join(os.path.expanduser(home), "models")
    root = _mtime_ns(base)
    # No models folder means no model folders in it either
    folders = tuple([_folder_mark(os.path.join(base, n)) for n in _MODEL_FOLDERS]) if root else ()
    return (base, root, folders, tuple(map(_mtime_ns, sys.path)), importlib.util.find_spec, _detect_local_model)


def clear_model_cache() -> None:
    """Forget which local models were found (after an install, or in tests)."""
    global _model_cache
    _model_cache = None


def local_models() -> dict[str, bool]:
    """Which optional local music models are installed."""
    global _model_cache
    now, signature, kept = time.monotonic(), _model_signature(), _model_cache
    if kept is not None:
        if now - kept[0] < MODEL_CACHE_S and kept[1] == signature:
            return dict(kept[2])
        if kept[1] != signature:
            importlib.invalidate_caches()   # a package installed a moment ago must be seen now
    found = {key: _detect_local_model(names, pkg) for key, (pkg, names) in _LOCAL_MODELS.items()}
    _model_cache = (now, signature, found)
    return dict(found)


def is_generative_allowed(daw_name: str | None = None) -> tuple[bool, str]:
    """Delegate DAW gating to `daw_remix.is_generative_allowed` (blocks REAPER)."""
    from hypnomix.app import daw_remix as DR
    return DR.is_generative_allowed(daw_name)


def get_status(daw_name: str | None = None) -> dict[str, Any]:
    """Report available generative music engines (MIDI + Local Audio + Cloud Audio)."""
    allowed, active_daw = is_generative_allowed(daw_name)
    gemini_key = bool(os.environ.get("GEMINI_API_KEY"))
    replicate_key = bool(os.environ.get("REPLICATE_API_TOKEN"))
    try:
        from hypnomix.app import chat as CH
        keys = (CH.load_conf() or {}).get("keys") or {}
        if keys.get("gemini"):
            gemini_key = True
        if keys.get("replicate"):
            replicate_key = True
    except Exception:
        pass

    models = local_models()
    ace_step, tangoflux = models["ace_step"], models["tangoflux"]
    musicgen, stable_audio = models["musicgen"], models["stable_audio"]
    ace_flash = bool(models.get("ace_flash"))

    engines = [
        {
            "id": "midi",
            "name": "MIDI + Studio Synth",
            "kind": "local",
            "ready": True,
            "tag": "instant · editable",
            "desc": "Generates editable multi-track or single-instrument MIDI locked to your exact BPM, key, and scale — plays immediately through HypnoMix's FOSS synths & drum kits.",
        },
        {
            "id": "ace-step",
            "name": "ACE-Step 1.5 (Local Audio)",
            "kind": "local-audio",
            "ready": ace_step,
            "tag": "ready" if ace_step else "optional local weights",
            "desc": "Open-weight local audio generator for full songs, remix accompaniment, vocals, and stem inpainting (~3.5 GB weights in ~/.hypnomix/models/ace-step-1.5).",
        },
        {
            "id": "tangoflux",
            "name": "TangoFlux (Local SFX / Risers)",
            "kind": "local-audio",
            "ready": tangoflux,
            "tag": "ready" if tangoflux else "optional local weights",
            "desc": "Fast open-weight local FX generator for risers, impacts, sweeps, and atmospheric transitions (~1.5 GB weights in ~/.hypnomix/models/tangoflux).",
        },
        {
            "id": "musicgen",
            "name": "MusicGen-Melody (Local Audio)",
            "kind": "local-audio",
            "ready": musicgen,
            "tag": "ready" if musicgen else "optional local weights",
            "desc": "Melody- and rhythm-conditioned local audio loop & instrument overdub model (~2.8 GB weights in ~/.hypnomix/models/musicgen). Its weights may not be used commercially (CC-BY-NC-4.0).",
        },
        # Google Lyria is hidden until a real Gemini/Lyria audio call is wired in;
        # listing it showed "cloud · ready" for a path that only ever returned MIDI.
        {
            "id": "stable-audio",
            "name": "Stable Audio Open (Local)",
            "kind": "local-audio",
            "ready": stable_audio,
            "tag": "ready" if stable_audio else "optional local weights",
            "desc": "Open-weight local texture, soundscape, and rhythmic loop generator (~2.4 GB weights in ~/.hypnomix/models/stable-audio).",
        },
        {
            "id": "ace-flash",
            "name": "ACE Music V1 Flash v0.4.4 (Local Audio)",
            "kind": "local-audio",
            "ready": ace_flash,
            "tag": "ready" if ace_flash else "optional local weights",
            "desc": "Fast open-weight local music generator (local-only; code Apache-2.0, weights ACE Community License) with "
                    "cover BPM control, a 20-second reference window, a one-switch instrumental cover, memory fallback "
                    "for smaller GPUs and editable ABC-notation Score-First MIDI sketches (~/.hypnomix/models/ace-music-v1-flash).",
            **ace_flash_v044_capabilities(),
        },
    ]
    # Notes always work. A model of the person's own is only worth naming when it is there: this build does not install one here.
    engines = [e for e in engines if e["ready"]]
    return {
        "allowed": allowed,
        "active_daw": active_daw,
        "disabled_for_daw": None if allowed else "reaper",
        "engines": engines,
        "styles": [{"id": k, "label": v["label"], "bpm": v["bpm"]} for k, v in STYLES.items()],
        "instruments": [{"id": k, **v} for k, v in INSTRUMENT_META.items()],
        "roots": ROOT_NAMES,
        "scales": list(SCALES.keys()),
        "has_gemini_key": gemini_key,
        "has_replicate_key": replicate_key,
    }


def _parse_finite_float(body: dict[str, Any], key: str, default: float, lo: float, hi: float) -> float:
    if key not in body:
        return max(lo, min(hi, float(default)))
    raw = body[key]
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"{key}: must be a finite number")
    try:
        v = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{key}: must be a finite number")
    if not math.isfinite(v):
        raise ValueError(f"{key}: must be a finite number")
    return max(lo, min(hi, v))


def _parse_finite_int(body: dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    if key not in body:
        return max(lo, min(hi, int(default)))
    raw = body[key]
    if raw is None or isinstance(raw, bool):
        raise ValueError(f"{key}: must be a finite whole number")
    try:
        v = float(raw)
        if not math.isfinite(v):
            raise ValueError(f"{key}: must be a finite whole number")
        n = int(v)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{key}: must be a finite whole number")
    return max(lo, min(hi, n))


def generate(body: dict[str, Any]) -> dict[str, Any]:
    """Generate 3 musical takes (full song stems, matching instrument part, or MIDI loop)."""
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")

    mode = str(body.get("mode") or "song").strip().lower()
    if mode not in ("song", "part", "pattern"):
        mode = "song"
    engine = str(body.get("engine") or "midi").strip().lower()
    prompt = str(body.get("prompt") or "").strip()[:500]
    style_id = str(body.get("style") or "indie").strip().lower()
    if style_id not in STYLES:
        style_id = "indie"
    style = STYLES[style_id]

    root_name, root_pc = _parse_root(body.get("root"))
    scale_name, ivs = _parse_scale(body.get("scale"))
    bpm = _parse_finite_float(body, "bpm", float(style["bpm"]), 50.0, 200.0)
    bars = _parse_finite_int(body, "bars", 8 if mode == "song" else 4, 2, 32)
    energy = _parse_finite_float(body, "energy", 0.65, 0.0, 1.0)
    swing = _parse_finite_float(body, "swing", float(style["swing"]), 0.0, 0.6)
    beats_per_bar = _parse_finite_float(body, "beats_per_bar", 4.0, 1.0, 16.0)

    instrument = str(body.get("instrument") or "bass").strip().lower()
    if instrument not in INSTRUMENT_META:
        instrument = "bass"

    seed_base = str(body.get("seed") or f"{prompt}|{mode}|{style_id}|{root_name}|{scale_name}|{bars}|{instrument}|{energy:.2f}")
    minor = _is_minor_like(scale_name)
    base_prog = list(style["prog_minor"] if minor else style["prog_major"])
    seventh = style["seventh"]

    take_specs = [
        ("A", "Core Groove", base_prog),
        ("B", "Syncopated Lift", base_prog[:2] + [base_prog[3], base_prog[2]]),
        ("C", "Sparse / Open", [base_prog[0], base_prog[0], base_prog[2], base_prog[3]]),
    ]

    if mode == "song":
        insts = ["drums", "bass", "chords", "pad" if style_id == "ambient" else "lead"]
    elif mode == "pattern":
        insts = [instrument if body.get("instrument") else "chords"]
    else:
        insts = [instrument]

    takes = []
    for vi, (code, label, prog) in enumerate(take_specs):
        h = int(hashlib.sha256(f"{seed_base}|{vi}".encode("utf-8")).hexdigest()[:12], 16)
        rng = random.Random(h)
        chords = [_chord_label(root_pc, ivs, prog[b % len(prog)], seventh) for b in range(bars)]
        tracks = [
            _build_track(inst, bars, root_pc, ivs, prog, style_id, energy, swing, rng, vi, beats_per_bar=beats_per_bar)
            for inst in insts
        ]
        takes.append({
            "id": f"take_{code.lower()}",
            "label": f"Take {code} · {label}",
            "bpm": round(bpm, 2),
            "root": root_name,
            "scale": scale_name,
            "bars": bars,
            "chords": chords,
            "tracks": tracks,
        })

    note = ""
    effective_engine = "midi"
    if engine != "midi":
        st = get_status()
        eng_info = next((e for e in st["engines"] if e["id"] == engine), None)
        if not eng_info:
            note = f"These are notes you can edit, played by the built-in instruments, in {root_name} {scale_name} at {bpm:.0f} BPM."
        else:
            note = f"Prepared {root_name} {scale_name} ({bpm:.0f} BPM) editable MIDI blueprint ready for {eng_info['name']} or Studio Synth playback."

    return {
        "ok": True,
        "mode": mode,
        "engine": effective_engine,
        "requested_engine": engine,
        "prompt": prompt,
        "style": style_id,
        "bpm": round(bpm, 2),
        "root": root_name,
        "scale": scale_name,
        "bars": bars,
        "note": note,
        "takes": takes,
    }


# ---------------------------------------------------------------------------
# Selection-Based AI Stem & Sample Generation (Human-First, Non-Destructive)
# ---------------------------------------------------------------------------

SELECTION_ROLES: dict[str, dict[str, str]] = {
    "drums":       {"label": "Drums",       "instrument": "drums",       "name": "AI Drums",       "color": "#d4845a", "plugin": "Drum Rack · Studio Kit"},
    "bass":        {"label": "Bass",        "instrument": "bass",        "name": "AI Bass",        "color": "#5b9a8b", "plugin": "Surge XT · Warm Sub Bass"},
    "guitar":      {"label": "Guitar",      "instrument": "guitar",      "name": "AI Guitar",      "color": "#c87d68", "plugin": "Sfizz · Clean Strat"},
    "keys":        {"label": "Keys",        "instrument": "chords",      "name": "AI Keys",        "color": "#7b8fd6", "plugin": "Dexed · Electric Piano"},
    "synth":       {"label": "Synth",       "instrument": "pad",         "name": "AI Synth",       "color": "#a87fd4", "plugin": "Surge XT · Velvet Pad"},
    "percussion":  {"label": "Percussion",  "instrument": "percussion",  "name": "AI Percussion",  "color": "#c99a5b", "plugin": "Drum Rack · Organic Percussion"},
    "sample_loop": {"label": "Sample Loop", "instrument": "sample_loop", "name": "AI Sample Loop", "color": "#5fb4c8", "plugin": "HypnoSampler · Slicer Loop"},
    "one_shot":    {"label": "One-Shot",    "instrument": "one_shot",    "name": "AI One-Shot",    "color": "#cf72b2", "plugin": "HypnoSampler · One-Shot"},
}

# the beat a style plays -> its drum kit (app/daw_drum_kits.py), the same one a whole remix in that style gets
_STYLE_BEAT: dict[str, str] = {
    "indie": "indie_alt", "lofi": "lofi_swing", "neosoul": "rnb_pocket", "house": "four_on_the_floor", "funk": "funk_16th",
    "trap": "half_time_808", "synthwave": "gated_80s_drive", "ambient": "sparse_cinematic", "dubstep": "melodic_halftime",
}

_SELECTION_ROLE_ALIASES: dict[str, str] = {
    "drums": "drums",
    "drum": "drums",
    "kit": "drums",
    "bass": "bass",
    "sub": "bass",
    "guitar": "guitar",
    "keys": "keys",
    "chords": "keys",
    "piano": "keys",
    "rhodes": "keys",
    "synth": "synth",
    "pad": "synth",
    "lead": "synth",
    "arp": "synth",
    "percussion": "percussion",
    "perc": "percussion",
    "shaker": "percussion",
    "sample_loop": "sample_loop",
    "sample loop": "sample_loop",
    "sample-loop": "sample_loop",
    "loop": "sample_loop",
    "one_shot": "one_shot",
    "one-shot": "one_shot",
    "one shot": "one_shot",
    "oneshot": "one_shot",
    "hit": "one_shot",
}


def _parse_selection_role(raw: Any) -> str:
    cleaned = str(raw or "drums").strip().lower()
    if cleaned in _SELECTION_ROLE_ALIASES:
        return _SELECTION_ROLE_ALIASES[cleaned]
    norm = cleaned.replace("-", "_").replace(" ", "_")
    if norm in _SELECTION_ROLE_ALIASES:
        return _SELECTION_ROLE_ALIASES[norm]
    raise ValueError(
        "role must be one of: " + ", ".join(v["label"] for v in SELECTION_ROLES.values())
    )


def _gen_percussion(
    bars: int,
    energy: float,
    swing: float,
    rng: random.Random,
    variant: int,
    beats_per_bar: float = 4.0,
) -> list[dict[str, Any]]:
    """Organic shaker, rim, tambourine, and conga groove locked to the pocket."""
    notes: list[dict[str, Any]] = []
    vel_scale = 0.72 + 0.34 * energy
    for b in range(bars):
        o = b * 4.0
        # Subtle 8th-note shaker pulse (or 16ths on higher energy/variant 1)
        step = 0.25 if (energy > 0.65 and variant == 1) else 0.5
        count = int(4.0 / step)
        for i in range(count):
            pos = i * step
            accent = 76 if (i % 2 == 0) else 50
            t = round(o + pos + _swing_offset(pos, swing), 4)
            v = max(24, min(120, int(accent * vel_scale + rng.randint(-6, 6))))
            notes.append({"pitch": 70, "start": t, "dur": 0.14, "vel": v})  # Maracas / Shaker
        # Syncopated rim / woodblock / conga accents
        accents = [(1.5, 37, 74), (2.75, 63, 78)] if variant != 2 else [(1.5, 37, 68)]
        if variant == 1:
            accents.append((3.5, 64, 72))
        for pos, pitch, vel in accents:
            t = round(o + pos + _swing_offset(pos, swing), 4)
            v = max(28, min(122, int(vel * vel_scale + rng.randint(-5, 5))))
            notes.append({"pitch": pitch, "start": t, "dur": 0.2, "vel": v})
    return _refit_bars(notes, bars, beats_per_bar)


def _gen_sample_loop(
    bars: int,
    root_pc: int,
    ivs: list[int],
    prog: list[int],
    energy: float,
    swing: float,
    rng: random.Random,
    variant: int,
    beats_per_bar: float = 4.0,
) -> list[dict[str, Any]]:
    """Sliced melodic/rhythmic sample-flip trigger pattern locked to bar harmony."""
    notes: list[dict[str, Any]] = []
    vel_scale = 0.78 + 0.28 * energy
    patterns = [
        [(0.0, 0.9, 0), (1.0, 0.45, 2), (1.5, 0.9, 1), (2.5, 0.7, 3), (3.25, 0.65, 2)],
        [(0.0, 0.45, 0), (0.75, 0.45, 1), (1.5, 0.45, 2), (2.0, 0.9, 0), (3.0, 0.45, 3), (3.5, 0.45, 2)],
        [(0.0, 1.8, 0), (2.0, 1.4, 2)],
    ]
    pat = patterns[variant % len(patterns)]
    for b in range(bars):
        deg = prog[b % len(prog)]
        o = b * 4.0
        chord_tones = [deg, deg + 2, deg + 4, deg + 7]
        for st, dur, ci in pat:
            p = _degree_midi(root_pc, ivs, chord_tones[ci % len(chord_tones)], 3)
            t = round(o + st + _swing_offset(st, swing), 4)
            v = max(40, min(122, int(92 * vel_scale + rng.randint(-6, 6))))
            notes.append({"pitch": p, "start": t, "dur": round(dur, 4), "vel": v})
    return _refit_bars(notes, bars, beats_per_bar)


def _gen_one_shot(
    bars: int,
    root_pc: int,
    ivs: list[int],
    prog: list[int],
    energy: float,
    rng: random.Random,
    variant: int,
    beats_per_bar: float = 4.0,
) -> list[dict[str, Any]]:
    """Punctuated one-shot accent hit(s) on phrase boundaries."""
    notes: list[dict[str, Any]] = []
    vel_base = int(96 + 20 * energy)
    deg = prog[0]
    root_pitch = _degree_midi(root_pc, ivs, deg, 3)
    fifth_pitch = _degree_midi(root_pc, ivs, deg + 4, 3)
    length = bars * beats_per_bar
    # The last beat of the selection carries a pickup in take B; the other takes let the hit ring
    pickup = round(length - 1.0, 4) if variant == 1 and length >= 2.0 else None
    # Primary impact / stab on bar 1 beat 1, ringing until the pickup or the end
    notes.append({
        "pitch": root_pitch,
        "start": 0.0,
        "dur": round(pickup if pickup is not None else length, 4),
        "vel": max(48, min(126, vel_base + rng.randint(-4, 4))),
    })
    if pickup is not None:
        notes.append({
            "pitch": fifth_pitch,
            "start": pickup,
            "dur": 0.9,
            "vel": max(42, min(122, vel_base - 10 + rng.randint(-4, 4))),
        })
    return notes


# Words a musician may type, by the change they ask for. "blast" and "double-time" go one step further than "busy".
_INTENT_WORDS: dict[str, str] = {
    "sparse": r"sparse(?:ly|r)?|minimal(?:ist|istic)?|brush(?:es|ed)?|simpler?|spacious|stripped",
    "busy": r"bus(?:y|ier)|driving|blast(?:s|ing)?|double[- ]?time|dense(?:r)?|relentless|frantic",
    "syncopated": r"syncopat(?:ed|ion)|funk(?:y|ier)?|pocket|loose(?:r)?|laid[- ]back|off[- ]?beats?",
    "warm": r"warm(?:er|th)?|soft(?:er|ly)?|mellow(?:er)?|gentle(?:r)?|quiet(?:er)?",
    "bright": r"bright(?:er)?|aggressive(?:ly)?|punch(?:y|ier)|loud(?:er)?|hard[- ]hitting",
    "live_room": r"raw|live[- ]?room|room(?:y|ier)?|unpolished",
}
_INTENT_RE = {k: re.compile(rf"\b(?:{v})\b") for k, v in _INTENT_WORDS.items()}
_DOUBLE_RE = re.compile(r"\b(?:blast(?:s|ing)?|double[- ]?time)\b")
# "less busy", "not too bright", "don't make it loud": up to three words before the style word
_NEGATED_RE = re.compile(r"\b(?:less|not|no|without|avoid|never|don'?t|isn'?t|too|fewer)(?:\s+[\w'-]+){0,2}\s*$")
_OPPOSITE = {"sparse": "busy", "busy": "sparse", "warm": "bright", "bright": "warm"}


def _parse_prompt_intent(prompt: str) -> dict[str, Any]:
    """Read style words from the musician's prompt into numbers that shape the notes.

    Only the typed prompt is read. Learned feedback reaches the notes as numbers through
    ``dsp_params`` instead: its wording ("less busy", "pocket") is on in nearly every
    profile and would otherwise count twice.
    """
    score = dict.fromkeys(_INTENT_WORDS, 0)
    matched: list[str] = []
    double = False
    text = prompt.lower().replace("\u2019", "'")
    for clause in re.split(r"[,.;:|\n]|\b(?:and|but)\b", text):
        for intent, rx in _INTENT_RE.items():
            for m in rx.finditer(clause):
                target: str | None = intent
                if _NEGATED_RE.search(clause[:m.start()]):
                    target = _OPPOSITE.get(intent)
                if target is None:
                    continue
                score[target] += 1
                double = double or (target == intent == "busy" and bool(_DOUBLE_RE.fullmatch(m.group())))
                if target not in matched:
                    matched.append(target)
    density = max(-1, min(1, score["busy"] - score["sparse"]))
    return {
        "matched": matched,
        "density": 2 if density == 1 and double else density,   # -1 sparse, 1 busy, 2 double-time
        "tone": max(-1, min(1, score["bright"] - score["warm"])),   # -1 warm/soft, 1 bright/hard
        "syncopated": score["syncopated"] > 0,
        "live_room": score["live_room"] > 0,
    }


_PERCUSSIVE_ROLES = ("drums", "percussion")
_BY_START = itemgetter("start")
_BY_START_PITCH = itemgetter("start", "pitch")


def _dedupe_notes(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sorted by time, without a second hit of one pitch on (nearly) the same spot."""
    out: list[dict[str, Any]] = []
    last: dict[int, float] = {}
    for n in sorted(notes, key=_BY_START_PITCH):
        start, pitch = n["start"], n["pitch"]
        if start - last.get(pitch, -1.0) >= 0.06:
            last[pitch] = start
            out.append(n)
    return out


def _shape_notes_to_intent(
    notes: list[dict[str, Any]],
    intent: dict[str, Any],
    *,
    role_id: str,
    bars: int,
    beats_per_bar: float,
    rng: random.Random,
) -> list[dict[str, Any]]:
    """Turn the parsed prompt into density, accent, velocity, length and register changes."""
    percussive = role_id in _PERCUSSIVE_ROLES
    density, tone = intent["density"], intent["tone"]
    length = bars * beats_per_bar
    out = [dict(n) for n in notes]

    def in_bar(n: dict[str, Any]) -> float:
        return n["start"] % beats_per_bar

    def on_beat(n: dict[str, Any]) -> bool:
        pos = in_bar(n)
        return abs(pos - round(pos)) < 0.05

    if density < 0:
        # Keep the beats, each bar's first note, and only a few of the notes in between
        firsts: dict[int, dict[str, Any]] = {}
        for n in sorted(out, key=lambda n: n["start"]):
            firsts.setdefault(int(n["start"] // beats_per_bar), n)
        out = [
            n for n in out
            if on_beat(n) or n is firsts[int(n["start"] // beats_per_bar)] or rng.random() < 0.2
        ]
        if percussive:
            # Hats and shaker every second beat, so kick and snare carry the time
            out = [n for n in out if n["pitch"] not in (42, 46, 70) or round(in_bar(n)) % 2 == 0]
    elif density > 0:
        step = 0.25 if density > 1 else 0.5
        if role_id == "one_shot":
            hit = out[0]
            out = [
                {**hit, "start": round(b * beats_per_bar, 4), "dur": round(beats_per_bar, 4)}
                for b in range(bars)
            ] + out[1:]
        elif percussive:
            fill = 70 if role_id == "percussion" else 42
            for i in range(math.ceil(length / 0.25 - 1e-6)):
                t = i * 0.25
                out.append({"pitch": fill, "start": t, "dur": 0.12, "vel": 78 if i % 4 == 0 else 60})
                if density > 1 and role_id == "drums":
                    # Blast beat: kick and snare trade 16th notes
                    out.append({"pitch": 38 if i % 2 else 36, "start": t, "dur": 0.12, "vel": 108})
        else:
            split: list[dict[str, Any]] = []
            for n in out:
                reps = max(1, int(n["dur"] / step + 0.25))
                for r in range(reps):
                    split.append({
                        **n,
                        "start": round(n["start"] + r * step, 4),
                        "dur": round(step * 0.85, 4) if reps > 1 else n["dur"],
                        "vel": n["vel"] - (8 if r % 2 else 0),
                    })
            out = split

    if intent["syncopated"] and role_id != "one_shot":
        if percussive:
            ghost = 38 if role_id == "drums" else 63
            for b in range(bars):
                for pos in (0.75, 1.75, 2.75, 3.75):
                    if pos < beats_per_bar and rng.random() < (0.4 if density < 0 else 0.8):
                        out.append({"pitch": ghost, "start": b * beats_per_bar + pos, "dur": 0.12, "vel": 50})
        else:
            # Anticipate odd beats by a 16th; bar downbeats stay put
            for n in out:
                if on_beat(n) and round(in_bar(n)) % 2 == 1:
                    n["start"] = round(n["start"] - 0.25, 4)
        for n in out:
            if not on_beat(n) and n["vel"] > 55:
                n["vel"] += 12

    vel_mult = {-1: 0.78, 0: 1.0, 1: 1.1, 2: 1.16}[density] * {-1: 0.84, 0: 1.0, 1: 1.14}[tone]
    ceiling = 92 if tone < 0 else 127
    for n in out:
        vel = round(n["vel"] * vel_mult)
        n["vel"] = 20 if vel < 20 else ceiling if vel > ceiling else vel
        if tone > 0:
            n["dur"] = round(max(0.05, n["dur"] * 0.7), 4)
        elif tone < 0:
            if role_id == "drums":
                n["pitch"] = {49: 51, 46: 42}.get(n["pitch"], n["pitch"])   # ride and closed hat are gentler
            elif not percussive and role_id != "bass" and n["pitch"] > 64:
                n["pitch"] -= 12
    return _dedupe_notes([n for n in out if n["start"] < length])


def _fill_trailing_beats(
    notes: list[dict[str, Any]],
    thinned: list[dict[str, Any]],
    *,
    role_id: str,
    bars: int,
    beats_per_bar: float,
) -> list[dict[str, Any]]:
    """Make sure the last beat of every bar still sounds after thinning.

    A thinned-out note from that beat comes back first; otherwise the bar's last pitched
    note is held to the bar line, or drums get one soft hat.
    """
    percussive = role_id in _PERCUSSIVE_ROLES
    # `notes` and `thinned` come in time order, so each bar is found by bisection instead of a full scan
    out = list(notes)
    starts = [n["start"] for n in out]
    spare_starts = [n["start"] for n in thinned]
    added: list[dict[str, Any]] = []
    passed, sounding_until = 0, 0.0   # how far the notes before this beat ring on
    for b in range(bars):
        end = (b + 1) * beats_per_bar
        beat = max(b * beats_per_bar, end - 1.0)
        first = bisect_left(starts, beat - 0.06)
        if first < len(starts) and starts[first] < end - 0.01:
            continue
        if not percussive:
            for n in out[passed:first]:
                sounding_until = max(sounding_until, n["start"] + n["dur"])
            passed = max(passed, first)
            if sounding_until > beat + 0.05:
                continue
        if any(
            n["start"] < end - 0.01
            and (n["start"] >= beat - 0.06 or (not percussive and n["start"] + n["dur"] > beat + 0.05))
            for n in added
        ):
            continue
        i = bisect_left(spare_starts, beat - 0.01)
        if i < len(spare_starts) and spare_starts[i] < end - 0.01:
            spare = thinned[i]
            added.append({**spare, "vel": max(24, int(spare["vel"] * 0.85))})
            continue
        if percussive:
            added.append({"pitch": 70 if role_id == "percussion" else 42, "start": round(beat, 4), "dur": 0.15, "vel": 44})
            continue
        # Hold the last pitched note before the beat (the first of a chord, as written)
        before = bisect_left(starts, beat)
        k = bisect_left(starts, starts[before - 1]) if before else -1
        late = max((n for n in added if n["start"] < beat), key=_BY_START, default=None)
        if late is not None and (k < 0 or late["start"] > starts[k]):
            late["dur"] = round(end - late["start"], 4)
        elif k >= 0:
            out[k] = {**out[k], "dur": round(end - starts[k], 4)}
    return sorted(out + added, key=_BY_START_PITCH)


def _chord_at(bar_chords: list[dict[str, Any]], beat: float) -> dict[str, Any]:
    """The song's chord at a beat of the selection. `bar_chords` counts bars of four beats; one that changes in the middle
    has a `second_half`. Where nothing sounds, the chord before it goes on."""
    b = min(len(bar_chords) - 1, max(0, int(beat // 4.0)))
    half = beat - b * 4.0 >= 2.0 - 0.02
    for k in range(b, -1, -1):
        bc = bar_chords[k]
        second = bc.get("second_half") if (half or k < b) else None
        for c in (second, bc):
            if isinstance(c, dict) and c.get("tones"):
                return c
    return next((c for c in bar_chords if c.get("tones")), {})


def _song_chords(raw: Any, beats: float) -> list[dict[str, Any]] | None:
    """The chords the page heard in the selected bars, or None when it heard none."""
    if not isinstance(raw, list) or not raw:
        return None
    from hypnomix.app.daw_remix import _normalize_bar_chords

    n = max(1, math.ceil(beats / 4.0 - 1e-6))
    raw = [c for c in raw[:256] if isinstance(c, dict)]
    chords = _normalize_bar_chords(raw, n)
    if not chords or not any(c.get("tones") for c in chords):
        return None
    for c, heard in zip(chords, raw):
        half = _normalize_bar_chords([heard.get("second_half")], 1)
        if half and half[0].get("tones"):
            c["second_half"] = half[0]
    return chords


def _near(pitch: int, pcs: list[int]) -> int:
    """The nearest pitch whose name is one of `pcs` (downwards when two are as near)."""
    return min((pitch + d for d in range(-6, 7) if (pitch + d) % 12 in pcs), key=lambda p: (abs(p - pitch), p), default=pitch)


def _fit_to_song_chords(notes: list[dict[str, Any]], chords: list[dict[str, Any]], *, prog: list[int], root_pc: int,
                        ivs: list[int], role_id: str, beats_per_bar: float) -> list[dict[str, Any]]:
    """Move a part written over the style's own progression onto the chords the song has there: its root notes become the
    song's root, its thirds the song's third (or what stands in its place), its fifths the fifth. The rhythm stays."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[float, int]] = set()
    size = len(ivs)
    split: list[dict[str, Any]] = []         # a held note ends where the song's chord changes, and the next one begins there
    for n in notes:
        st, end = n["start"], n["start"] + n["dur"]
        while role_id != "one_shot":
            turn = 2.0 * (math.floor(st / 2.0 + 0.02) + 1)
            while turn < end - 0.25 and _chord_at(chords, turn) is _chord_at(chords, st):
                turn += 2.0
            if turn >= end - 0.25:
                break
            split.append({**n, "start": st, "dur": round(turn - st, 4)})
            st = turn
        split.append({**n, "start": st, "dur": round(end - st, 4)})
    for n in sorted(split, key=_BY_START_PITCH):
        bar = int(n["start"] / beats_per_bar + 1e-6)
        deg = prog[0] if role_id == "one_shot" else prog[bar % len(prog)]
        chord = _chord_at(chords, n["start"])
        tones = [int(t) % 12 for t in chord.get("tones") or []]
        root = int(chord.get("root_pc", tones[0] if tones else 0)) % 12
        if not tones:
            out.append(n)
            continue
        if root not in tones:
            tones.insert(0, root)
        rest = sorted((t for t in tones if t != root), key=lambda t: (t - root) % 12)
        fifth = next((t for t in rest if (t - root) % 12 in (6, 7, 8)), root)
        third = next((t for t in rest if t != fifth), fifth)
        # what a note was in the chord it was written over -> what it is in the song's
        now = {(root_pc + ivs[(deg + k) % size]) % 12: v for k, v in ((4, fifth), (2, third), (0, root))}
        pc = n["pitch"] % 12
        if role_id == "bass":
            pitch = _bass_register(now.get(pc, root)) + (12 if n["pitch"] >= BASS_LOW + 12 else 0)
        else:
            pitch = _near(n["pitch"], [now[pc]] if pc in now else tones)
            while pitch > (84 if role_id == "sample_loop" else GUITAR_HIGH):
                pitch -= 12
        at = (round(n["start"], 1), pitch)
        if at in seen:
            continue                         # a four-note chord on three notes: no note twice
        seen.add(at)
        out.append({**n, "pitch": max(0, min(127, pitch))})
    return out


def _song_timing(raw: Any, beats: float) -> list[tuple[float, float]]:
    """Where the song's drums really hit in the selected bars: [(sixteenth, how many beats late)], [] when there is too
    little to go by. `raw` is the drum_groove of daw_remix.analyze_song, counted from the first selected bar."""
    if not isinstance(raw, dict) or not isinstance(raw.get("bars"), list):
        return []
    late: dict[float, list[float]] = {}
    for i, row in enumerate(raw["bars"][:256]):
        if not isinstance(row, dict):
            continue
        for key in ("kicks", "snares", "hats"):
            for h in row.get(key) or []:
                if isinstance(h, bool) or not isinstance(h, (int, float)) or not math.isfinite(h):
                    continue
                at = i * 4.0 + float(h)
                slot = round(at * 4.0) / 4.0
                if at < beats and abs(at - slot) <= 0.11:
                    late.setdefault(slot, []).append(at - slot)
    out = [(slot, sorted(v)[len(v) // 2]) for slot, v in sorted(late.items())]
    return out if len(out) >= 4 else []


def _on_song_timing(at: float, timing: list[tuple[float, float]]) -> float:
    """A written position where the song's own players put it: on their hit when one is there, between two of them
    as late as they are."""
    slot = round(at * 4.0) / 4.0
    own = at - slot                          # a strum or the style's swing
    k = bisect_left(timing, (slot, -9.0))
    if k < len(timing) and timing[k][0] == slot:
        swung = 0.0 < own <= 0.09 and round(slot * 4) % 2 == 1
        return slot + timing[k][1] + (0.0 if swung else own)
    before, after = timing[max(0, k - 1)], timing[min(k, len(timing) - 1)]
    span = after[0] - before[0]
    share = min(1.0, max(0.0, (slot - before[0]) / span)) if span > 0 else 0.0
    return at + before[1] + (after[1] - before[1]) * share


def _apply_human_guidance_to_notes(
    notes: list[dict[str, Any]],
    guidance: dict[str, Any],
    *,
    bpm: float,
    rng: random.Random,
    start_beat_offset: float,
    length_beats: float,
    follow_human_groove: bool,
    beats_per_bar: float = 4.0,
    role_id: str = "drums",
    intent: dict[str, Any] | None = None,
    song_timing: list[tuple[float, float]] | None = None,
    order: random.Random | None = None,
) -> list[dict[str, Any]]:
    """Apply learned HumanFeelProfile DSP/timing/density parameters non-destructively.
    `song_timing`: where the song's drums hit (_song_timing); `order` decides which notes go first when a part is thinned."""
    intent = intent or {"density": 0, "tone": 0, "syncopated": False}
    dsp = guidance.get("dsp_params") if isinstance(guidance.get("dsp_params"), dict) else {}
    density_cap = float(dsp.get("density_cap", 1.0))
    humanize_ms = float(dsp.get("humanize_ms", 12.0)) if follow_human_groove else 0.0
    vel_jitter = int(dsp.get("velocity_jitter", 8))
    dynamics_preserve = float(dsp.get("dynamics_preserve", 0.85))
    beat_sec = 60.0 / max(20.0, float(bpm))
    if intent["tone"] > 0:
        humanize_ms *= 0.5   # bright and punchy parts sit tighter
    if intent.get("live_room"):
        # Raw live-room feel: slightly wider natural velocity swings and looser room pocket
        humanize_ms = max(humanize_ms * 1.4, 14.0) if follow_human_groove else 10.0
        vel_jitter = int(round(vel_jitter * 1.35)) + 3
    max_jitter_beats = (humanize_ms / 1000.0) / beat_sec
    # A syncopated pocket sits a touch behind the beat; downbeats stay where they are
    lay_back_beats = (0.012 / beat_sec) if intent["syncopated"] else 0.0
    # Learned "warmer tone" feedback (0-3 dB) also takes the hardest hits down
    vel_ceiling = int(127 - 7 * max(0.0, float(dsp.get("warmth_tilt_db", 0.0))))

    # How closely the part follows the song's drums: the Human Feel slider, plus what the feedback asked for
    follow = max(0.0, min(1.0, float(dsp.get("timing_drift_follow", 1.0))))
    if song_timing:
        max_jitter_beats *= 0.3      # the song's own timing does the work
    draw = rng.random
    inside = [n for n in sorted(notes, key=_BY_START) if 0.0 <= n["start"] < length_beats]
    thinned: list[dict[str, Any]] = []
    if density_cap < 0.99:
        # Honor learned density_cap (e.g. from too_busy / more_space feedback) while always keeping bar downbeats,
        # beat 5 of longer bars and the first note, so grooves stay grounded. A lower cap always means fewer notes:
        # the same notes go first, the ones on beats 2 and 4 last.
        shuffle = order or rng
        loose = []
        for i, raw in enumerate(inside):
            bar_pos = raw["start"] % beats_per_bar
            backbeat = abs(bar_pos - 1.0) < 0.05 or abs(bar_pos - 3.0) < 0.05
            rank = shuffle.random() - (0.12 if backbeat else 0.0)
            if i and not (bar_pos < 0.05 or abs(bar_pos - 4.0) < 0.05):
                loose.append((rank, i))
        out = {i for _, i in sorted(loose)[max(0, math.floor(len(loose) * max(0.0, density_cap) + 0.5)):]}
        thinned = [n for i, n in enumerate(inside) if i in out]
        inside = [n for i, n in enumerate(inside) if i not in out]
    kept = inside

    kept = _fill_trailing_beats(
        kept, thinned, role_id=role_id, bars=max(1, round(length_beats / beats_per_bar)), beats_per_bar=beats_per_bar
    )

    adapted: list[dict[str, Any]] = []
    last_start = max(0.0, length_beats - 0.05)
    # Velocity moves by a whole number from -dyn_span to dyn_span. Drawing the bits here gives exactly
    # what rng.randint() gives, without its three nested calls for every note.
    dyn_span = max(0, int(round(vel_jitter * (0.6 + 0.5 * dynamics_preserve))))
    dyn_width = 2 * dyn_span + 1
    dyn_bits, bits = dyn_width.bit_length(), rng.getrandbits
    # Downbeats stay tighter in the pocket; subdivisions breathe more
    tight = max_jitter_beats * 0.45
    for raw in kept:
        local_st = raw["start"]
        is_downbeat = local_st % beats_per_bar < 0.05
        if song_timing:
            local_st += (_on_song_timing(local_st, song_timing) - local_st) * follow
        if not is_downbeat:
            local_st += lay_back_beats
        if max_jitter_beats > 0.0:
            reach = tight if is_downbeat else max_jitter_beats
            local_st += -reach + (reach + reach) * draw()   # rng.uniform(-reach, reach)
        if local_st < 0.0:
            local_st = 0.0
        elif local_st > last_start:
            local_st = last_start

        vel = int(raw["vel"])
        if follow_human_groove or intent.get("live_room"):
            step = bits(dyn_bits)
            while step >= dyn_width:
                step = bits(dyn_bits)
            vel += step - dyn_span
        vel = 20 if vel < 20 else vel_ceiling if vel > vel_ceiling else vel

        dur = max(0.05, min(raw["dur"], length_beats - local_st))
        adapted.append({
            "pitch": int(raw["pitch"]),
            "start": round(start_beat_offset + local_st, 4),
            "local_start": round(local_st, 4),
            "dur": round(dur, 4),
            "vel": vel,
        })
    return adapted


def generate_selection_part(
    body: dict[str, Any],
    *,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Generate 1-3 non-destructive AI take lanes (+ companion MIDI) for a bar selection.

    Always injects learned guidance from ``HumanFeelProfile.compute_prompt_guidance()``
    and NEVER overwrites human tracks. ``base_dir`` is for Python callers only: the
    profile folder is never read from ``body``.
    """
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")

    start_bar = _parse_finite_int(body, "start_bar", 1, 1, 999)
    default_end = start_bar + 3
    end_bar = _parse_finite_int(body, "end_bar", default_end, start_bar, start_bar + 63)
    bars = max(1, (end_bar - start_bar) + 1)

    role_id = _parse_selection_role(body.get("role"))
    role_meta = SELECTION_ROLES[role_id]

    genre_raw = body.get("genre_preset") or body.get("style") or "indie"
    genre_id = str(genre_raw).strip().lower()
    if genre_id not in STYLES:
        genre_id = "indie"
    style = STYLES[genre_id]

    prompt = str(body.get("prompt") or "").strip()[:500]
    num_takes = _parse_finite_int(body, "num_takes", 3, 1, 3)
    follow_human_groove = bool(body.get("follow_human_groove", True))
    include_midi = bool(body.get("include_midi", True))

    root_name, root_pc = _parse_root(body.get("root"))
    scale_name, ivs = _parse_scale(body.get("scale"))
    bpm = _parse_finite_float(body, "bpm", float(style["bpm"]), 40.0, 220.0)
    beats_per_bar = _parse_finite_float(body, "beats_per_bar", 4.0, 1.0, 16.0)
    energy = _parse_finite_float(body, "energy", 0.65, 0.0, 1.0)
    base_swing = _parse_finite_float(body, "swing", float(style["swing"]), 0.0, 0.6)

    # Load Human-First profile guidance (isolated per artist/project)
    from hypnomix.store.human_profile import HumanFeelProfile

    artist_id = str(body.get("artist_id") or "default")
    project_id = str(body.get("project_id") or "default")
    profile = HumanFeelProfile(
        artist_id=artist_id,
        project_id=project_id,
        base_dir=base_dir,
    )
    guidance = profile.compute_prompt_guidance(tool="selection_generate", role=role_id)
    dsp = guidance.get("dsp_params") or {}

    # Blend learned human swing with genre swing when following human groove
    effective_swing = (
        round(min(0.6, max(base_swing, float(dsp.get("swing_amount", base_swing)))), 4)
        if follow_human_groove
        else round(base_swing, 4)
    )
    intent = _parse_prompt_intent(prompt)
    if intent["syncopated"]:
        effective_swing = round(min(0.6, effective_swing + 0.12), 4)
    effective_prompt_parts = [p for p in (prompt, guidance.get("prompt_suffix") or "") if p]
    effective_prompt = " | ".join(effective_prompt_parts)

    start_beat = round((start_bar - 1) * beats_per_bar, 4)
    length_beats = round(bars * beats_per_bar, 4)
    end_beat = round(start_beat + length_beats, 4)

    minor = _is_minor_like(scale_name)
    base_prog = list(style["prog_minor"] if minor else style["prog_major"])
    seventh = bool(style["seventh"])
    # What the page heard in these bars of the song: its chords, and where its drums hit
    song_chords = _song_chords(body.get("bar_chords"), length_beats) if role_id not in ("drums", "percussion") else None
    song_timing = _song_timing(body.get("drum_groove"), length_beats) if follow_human_groove else []

    take_specs = [
        ("A", "Human Pocket", base_prog),
        ("B", "Syncopated Lift", base_prog[:2] + [base_prog[3], base_prog[2]]),
        ("C", "Open / Sparse", [base_prog[0], base_prog[0], base_prog[2], base_prog[3]]),
    ][:num_takes]

    seed_base = str(
        body.get("seed")
        or f"sel|{start_bar}-{end_bar}|{role_id}|{genre_id}|{root_name}|{scale_name}|{prompt}|{guidance.get('feedback_count', 0)}"
    )
    action_id = f"selgen_{uuid.uuid4().hex[:10]}"

    take_lanes: list[dict[str, Any]] = []
    for vi, (code, label, prog) in enumerate(take_specs):
        h_val = int(hashlib.sha256(f"{seed_base}|{prompt}|{vi}".encode("utf-8", "replace")).hexdigest()[:12], 16)
        rng = random.Random(h_val)

        if role_id == "percussion":
            raw_notes = _gen_percussion(bars, energy, effective_swing, rng, vi, beats_per_bar)
        elif role_id == "sample_loop":
            raw_notes = _gen_sample_loop(bars, root_pc, ivs, prog, energy, effective_swing, rng, vi, beats_per_bar)
        elif role_id == "one_shot":
            raw_notes = _gen_one_shot(bars, root_pc, ivs, prog, energy, rng, vi, beats_per_bar)
        else:
            tr = _build_track(
                role_meta["instrument"],
                bars,
                root_pc,
                ivs,
                prog,
                genre_id,
                energy,
                effective_swing,
                rng,
                vi,
                beats_per_bar=beats_per_bar,
            )
            raw_notes = list(tr["notes"])

        if song_chords:
            raw_notes = _fit_to_song_chords(
                raw_notes, song_chords, prog=prog, root_pc=root_pc, ivs=ivs, role_id=role_id, beats_per_bar=beats_per_bar
            )

        if intent["matched"]:
            raw_notes = _shape_notes_to_intent(
                raw_notes, intent, role_id=role_id, bars=bars, beats_per_bar=beats_per_bar, rng=rng
            )

        notes = _apply_human_guidance_to_notes(
            raw_notes,
            guidance,
            bpm=bpm,
            rng=rng,
            start_beat_offset=start_beat,
            length_beats=length_beats,
            follow_human_groove=follow_human_groove,
            beats_per_bar=beats_per_bar,
            role_id=role_id,
            intent=intent,
            song_timing=song_timing,
            order=random.Random(f"thin|{start_bar}-{end_bar}|{role_id}|{vi}"),
        )
        if song_chords:
            chords = [str(_chord_at(song_chords, b * beats_per_bar).get("label") or "") for b in range(bars)]
        else:
            labels = [_chord_label(root_pc, ivs, degree, seventh) for degree in prog[:bars]]
            chords = [labels[b % len(prog)] for b in range(bars)]
        lane_name = f"{role_meta['name']} · Bars {start_bar}–{end_bar} · Take {code}"

        # The notes are in this response: nothing is left to fetch or transcribe
        companion_midi: dict[str, Any] = {
            "included": include_midi,
            "ready": include_midi,
            "track_name": lane_name,
            "notes": notes if include_midi else [],
        }
        if include_midi:
            companion_midi.update({
                "format": "note_list",
                "editable": True,
                "start_beat": start_beat,
                "length_beats": length_beats,
                "note_count": len(notes),
            })

        track_payload = {
            "instrument": role_meta["instrument"],
            "role": role_id,
            "name": lane_name,
            "color": role_meta["color"],
            "plugin": role_meta["plugin"],
            "kind": "midi",
            "start_beat": start_beat,
            "length_beats": length_beats,
            "notes": notes,
        }
        if role_id in ("drums", "percussion"):
            track_payload["drum_kit"] = daw_drum_kits.kit_for(genre_id, _STYLE_BEAT.get(genre_id))

        take_lanes.append({
            "id": f"lane_{code.lower()}",
            "lane_index": vi + 1,
            "label": f"Take {code} · {label}",
            "lane_name": lane_name,
            "non_destructive": True,
            "overwrite_human_tracks": False,
            "target_mode": "new_take_lane",
            "start_bar": start_bar,
            "end_bar": end_bar,
            "start_beat": start_beat,
            "end_beat": end_beat,
            "bars": bars,
            "bpm": round(bpm, 2),
            "root": root_name,
            "scale": scale_name,
            "chords": chords,
            "note_count": len(notes),
            "track": track_payload,
            "tracks": [track_payload],
            "companion_midi": companion_midi,
        })

    return {
        "ok": True,
        "action_id": action_id,
        "non_destructive": True,
        "overwrite_human_tracks": False,
        "target_mode": "new_take_lane",
        "selection": {
            "start_bar": start_bar,
            "end_bar": end_bar,
            "bars": bars,
            "start_beat": start_beat,
            "end_beat": end_beat,
            "beats_per_bar": beats_per_bar,
        },
        "source_track_id": body.get("source_track_id"),
        "source_track_name": body.get("source_track_name"),
        "role": role_id,
        "role_label": role_meta["label"],
        "genre_preset": genre_id,
        "bpm": round(bpm, 2),
        "root": root_name,
        "scale": scale_name,
        "num_takes": num_takes,
        "follow_human_groove": follow_human_groove,
        "followed": {"chords": bool(song_chords), "groove": bool(song_timing)},
        "include_midi": include_midi,
        "prompt": prompt,
        "effective_prompt": effective_prompt,
        "prompt_intent": intent,
        "human_guidance": guidance,
        "take_lanes": take_lanes,
        "takes": take_lanes,
    }


def get_selection_roles() -> list[dict[str, str]]:
    """Return all supported selection-generation roles for UI selectors."""
    return [{"id": k, **v} for k, v in SELECTION_ROLES.items()]


def handle_get(path: str, query: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]] | None:
    """Dispatch GET /api/daw/generate/selection* helper routes."""
    del query
    if path == "/api/daw/generate/selection/roles":
        return 200, {
            "ok": True,
            "roles": get_selection_roles(),
            "genres": [{"id": k, "label": v["label"], "bpm": v["bpm"]} for k, v in STYLES.items()],
        }
    return None


def handle_post(
    path: str,
    body: Any,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch POST /api/daw/generate/selection route."""
    if path == "/api/daw/generate/selection":
        try:
            return 200, generate_selection_part(body if isinstance(body, dict) else {}, base_dir=base_dir)
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
    return None


# ---------------------------------------------------------------- ACE Music V1 Flash v0.4.4: Score-First MIDI + cover options

ACE_FLASH_V044_VERSION = "0.4.4"
ACE_FLASH_COVER_BPM_RANGE = (40.0, 240.0)          # ACE Music V1 Flash v0.4.4's cover BPM control
ACE_FLASH_REF_WINDOW_DEFAULT_S = 20.0              # the 20-second vocal / style reference window
ACE_FLASH_REF_WINDOW_RANGE = (1.0, 60.0)
ACE_FLASH_REF_START_MAX_S = 24 * 3600.0            # a start past a day is a mistake, not a song
ACE_FLASH_VRAM_FULL_GB = 12.0
ACE_FLASH_VRAM_REDUCED_GB = 6.0
_PROMPT_SCAN_CHARS = 2000
_PROMPT_BPM_RE = re.compile(
    r"(?<![\w.])(\d{1,3}(?:\.\d{1,2})?)\s*-?\s*bpm\b"      # "124 BPM", "124bpm", "124-bpm"
    r"|\bbpm\s*[:=]?\s*(\d{1,3}(?:\.\d{1,2})?)(?![\w.])",  # "BPM: 124", "bpm=124"
    re.IGNORECASE,
)
_TRUE_WORDS = frozenset({"1", "true", "yes", "on", "y", "instrumental"})
_FALSE_WORDS = frozenset({"0", "false", "no", "off", "n", "", "vocals"})


def ace_flash_v044_capabilities() -> dict[str, Any]:
    """The ACE Music V1 Flash v0.4.4 flags shown on the `ace-flash` engine card."""
    return {
        "ace_flash_v044": True,
        "model_version": ACE_FLASH_V044_VERSION,
        "supports_abc_midi": True,
        "supports_cover_bpm": True,
        "supports_ref_window_20s": True,
        "supports_instrumental_cover": True,
        "cover_bpm_range": list(ACE_FLASH_COVER_BPM_RANGE),
        "ref_window_default_sec": ACE_FLASH_REF_WINDOW_DEFAULT_S,
        "license_note": "Local-only: check the ACE Community License before any hosted use.",
    }


def _clamp_bpm(v: float) -> float:
    lo, hi = ACE_FLASH_COVER_BPM_RANGE
    return round(max(lo, min(hi, float(v))), 2)


def bpm_from_prompt(prompt: Any) -> float | None:
    """A tempo the prompt names ("124 BPM", "124bpm", "bpm: 124"), clamped to the cover BPM range; else None."""
    if not isinstance(prompt, str) or not prompt:
        return None
    m = _PROMPT_BPM_RE.search(prompt[:_PROMPT_SCAN_CHARS])
    if not m:
        return None
    v = float(m.group(1) or m.group(2))
    if not math.isfinite(v) or v <= 0:
        return None
    return _clamp_bpm(v)


def _parse_switch(body: dict[str, Any], key: str, default: bool) -> bool:
    if key not in body or body[key] is None:
        return default
    raw = body[key]
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and math.isfinite(raw) and raw in (0, 1):
        return bool(raw)
    if isinstance(raw, str) and raw.strip().lower() in _TRUE_WORDS | _FALSE_WORDS:
        return raw.strip().lower() in _TRUE_WORDS
    raise ValueError(f"{key}: must be true or false")


def vram_fallback_tier(vram_gb: float | None) -> dict[str, Any]:
    """Which ACE Music V1 Flash v0.4.4 memory tier fits this GPU, and why, in one honest sentence.

    ``full`` at 12 GB or more, ``reduced`` from 6 GB up to 12 GB, ``cpu_offload`` under 6 GB.
    An unknown or unreadable amount (None, a bool, not a finite number, negative) is treated as the safest tier.
    """
    v: float | None
    if vram_gb is None or isinstance(vram_gb, bool):
        v = None
    else:
        try:
            v = float(vram_gb)
        except (TypeError, ValueError, OverflowError):
            v = None
        if v is not None and (not math.isfinite(v) or v < 0):
            v = None
    if v is None:
        return {
            "tier": "cpu_offload",
            "vram_gb": None,
            "settings": {"batch_size": 1, "precision": "fp16", "cpu_offload": True},
            "message": "The GPU memory could not be read, so the safest setting is used: parts of the model wait in "
                       "system memory and move to the GPU when needed. A cover takes longer this way.",
        }
    shown = f"{v:g} GB"
    if v >= ACE_FLASH_VRAM_FULL_GB:
        return {
            "tier": "full",
            "vram_gb": v,
            "settings": {"batch_size": 2, "precision": "bf16", "cpu_offload": False},
            "message": f"{shown} of GPU memory is enough for full settings (12 GB or more), so nothing is reduced.",
        }
    if v >= ACE_FLASH_VRAM_REDUCED_GB:
        return {
            "tier": "reduced",
            "vram_gb": v,
            "settings": {"batch_size": 1, "precision": "fp16", "cpu_offload": False},
            "message": f"{shown} of GPU memory is under the 12 GB full settings need, so reduced settings are used "
                       "(one take at a time, half precision) to fit in memory. A cover takes longer.",
        }
    return {
        "tier": "cpu_offload",
        "vram_gb": v,
        "settings": {"batch_size": 1, "precision": "fp16", "cpu_offload": True},
        "message": f"{shown} of GPU memory is under the 6 GB reduced settings need, so parts of the model wait in "
                   "system memory and move to the GPU when needed. A cover takes noticeably longer.",
    }


def ace_flash_v044_cover_options(body: dict[str, Any]) -> dict[str, Any]:
    """Build ACE Music V1 Flash v0.4.4 cover options from a request body.

    * ``cover_bpm``: an explicit number, else a tempo named in ``prompt`` ("124 BPM" / "124bpm"), clamped to
      40-240; None when neither gives one (the cover keeps the reference's tempo).
    * ``ref_start_sec`` / ``ref_duration_sec``: the vocal / style reference window (20 s by default, 1-60 s).
    * ``instrumental``: one switch that turns the cover into an instrumental (False by default).
    * ``vram``: :func:`vram_fallback_tier` for ``vram_gb`` when given.

    A value that is there but is not a number (or not a switch) raises ValueError, as the other parsers here do.
    """
    body = body if isinstance(body, dict) else {}
    cover_bpm: float | None = None
    source: str | None = None
    raw_bpm = body.get("cover_bpm")
    if raw_bpm is not None and not (isinstance(raw_bpm, str) and not raw_bpm.strip()):
        lo, hi = ACE_FLASH_COVER_BPM_RANGE
        cover_bpm = round(_parse_finite_float({"cover_bpm": raw_bpm}, "cover_bpm", 120.0, lo, hi), 2)
        source = "explicit"
    else:
        cover_bpm = bpm_from_prompt(body.get("prompt"))
        if cover_bpm is not None:
            source = "prompt"
    ref_start = _parse_finite_float(body, "ref_start_sec", 0.0, 0.0, ACE_FLASH_REF_START_MAX_S) \
        if body.get("ref_start_sec") is not None else 0.0
    ref_dur = _parse_finite_float(body, "ref_duration_sec", ACE_FLASH_REF_WINDOW_DEFAULT_S, *ACE_FLASH_REF_WINDOW_RANGE) \
        if body.get("ref_duration_sec") is not None else ACE_FLASH_REF_WINDOW_DEFAULT_S
    instrumental = _parse_switch(body, "instrumental", False)
    return {
        "engine": "ace-flash",
        "model_version": ACE_FLASH_V044_VERSION,
        "cover_bpm": cover_bpm,
        "cover_bpm_source": source,
        "ref_start_sec": round(ref_start, 3),
        "ref_duration_sec": round(ref_dur, 3),
        "ref_end_sec": round(ref_start + ref_dur, 3),
        "instrumental": instrumental,
        "vram": vram_fallback_tier(body.get("vram_gb")),
    }


def abc_to_midi_sketch(abc_text: str, *, max_chars: int | None = None) -> dict[str, Any]:
    """Convert an ACE Music V1 Flash ABC-notation score into editable HypnoDAW MIDI clips (Melody and Chords).

    Text longer than `hypnomix.create.abc_midi.MAX_ABC_CHARS` (or `max_chars`, when smaller) is cut and says so.
    """
    from hypnomix.create import abc_midi

    if not isinstance(abc_text, str):
        return {"ok": False, "error": "abc_text: must be ABC-notation text", "clips": [],
                "license_note": abc_midi.LICENSE_NOTE}
    limit = abc_midi.MAX_ABC_CHARS
    if isinstance(max_chars, int) and not isinstance(max_chars, bool):
        limit = max(0, min(limit, max_chars))
    return abc_midi.score_to_midi_clips(abc_text, max_chars=limit)
