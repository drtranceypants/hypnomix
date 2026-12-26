"""HypnoMix Studio · Generative Music Backend (/api/daw/generate).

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
import importlib.util
import math
import os
import random
from pathlib import Path
from typing import Any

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


def _gen_drums(bars: int, style_id: str, energy: float, swing: float, rng: random.Random, variant: int) -> list[dict[str, Any]]:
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

    return notes


def _gen_bass(bars: int, root_pc: int, ivs: list[int], prog: list[int], style_id: str, energy: float, swing: float, rng: random.Random, variant: int) -> list[dict[str, Any]]:
    notes: list[dict[str, Any]] = []
    vel_scale = 0.78 + 0.28 * energy
    for b in range(bars):
        deg = prog[b % len(prog)]
        o = b * 4.0
        r_note = _degree_midi(root_pc, ivs, deg, 2)
        fifth = _degree_midi(root_pc, ivs, deg + 4, 2)
        oct_up = r_note + 12 if r_note + 12 <= 64 else r_note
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
    return notes


def _gen_chords(bars: int, root_pc: int, ivs: list[int], prog: list[int], seventh: bool, style_id: str, energy: float, swing: float, rng: random.Random, variant: int, is_pad: bool = False) -> list[dict[str, Any]]:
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
    return notes


def _gen_melody_or_arp(bars: int, root_pc: int, ivs: list[int], prog: list[int], instrument: str, energy: float, swing: float, rng: random.Random, variant: int) -> list[dict[str, Any]]:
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
    return notes


def _build_track(instrument: str, bars: int, root_pc: int, ivs: list[int], prog: list[int], style_id: str, energy: float, swing: float, rng: random.Random, variant: int) -> dict[str, Any]:
    meta = INSTRUMENT_META.get(instrument, INSTRUMENT_META["chords"])
    seventh = STYLES.get(style_id, STYLES["indie"])["seventh"]
    if instrument == "drums":
        notes = _gen_drums(bars, style_id, energy, swing, rng, variant)
    elif instrument == "bass":
        notes = _gen_bass(bars, root_pc, ivs, prog, style_id, energy, swing, rng, variant)
    elif instrument in ("chords", "pad", "strings"):
        notes = _gen_chords(bars, root_pc, ivs, prog, seventh, style_id, energy, swing, rng, variant, is_pad=(instrument in ("pad", "strings")))
    else:
        notes = _gen_melody_or_arp(bars, root_pc, ivs, prog, instrument, energy, swing, rng, variant)
    return {
        "instrument": instrument,
        "name": meta["name"],
        "color": meta["color"],
        "plugin": meta["plugin"],
        "kind": "midi",
        "notes": notes,
    }


def _detect_local_model(name: str, pkg: str) -> bool:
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

    ace_flash = _detect_local_model("ace-music-v1-flash", "transformers") or _detect_local_model("ace-flash", "transformers")
    ace_step = _detect_local_model("ace-step-1.5", "acestep") or _detect_local_model("ace-step", "acestep")
    tangoflux = _detect_local_model("tangoflux", "tangoflux") or _detect_local_model("tango-flux", "tangoflux")
    musicgen = _detect_local_model("musicgen", "audiocraft")
    stable_audio = _detect_local_model("stable-audio", "stable_audio_tools")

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
            "id": "ace-music-v1-flash",
            "name": "ACE Music V1 Flash (Local Generative AI)",
            "kind": "local-audio",
            "ready": ace_flash,
            "tag": "ready" if ace_flash else "optional · install in Store / Setup → Extras",
            "desc": "Ultra-fast open-weight local music generator by ACE-Music (local-only; code Apache-2.0, weights ACE Community License) with editable ABC-notation Score-First MIDI sketch export (~/.hypnomix/models/ace-music-v1-flash).",
            "supports_abc_midi": True,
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
            "desc": "Melody- and rhythm-conditioned local audio loop & instrument overdub model (~2.8 GB weights in ~/.hypnomix/models/musicgen).",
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
    ]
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
            _build_track(inst, bars, root_pc, ivs, prog, style_id, energy, swing, rng, vi)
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
        if eng_info and not eng_info["ready"]:
            note = f"{eng_info['name']} is not installed/configured yet — generated editable MIDI + Studio Synth takes in {root_name} {scale_name} at {bpm:.0f} BPM so you can audition and edit right away."
        elif eng_info:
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


def abc_to_midi_sketch(abc_text: str) -> dict[str, Any]:
    """Convert an ACE Music V1 Flash ABC-notation score into editable HypnoDAW MIDI clips."""
    from hypnomix.create.abc_midi import score_to_midi_clips

    return score_to_midi_clips(abc_text)
