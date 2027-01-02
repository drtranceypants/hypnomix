"""HypnoDAW countermelody generation, installed-plugin auto-pick, and Scala tuning routes.

100% clean-room original MIT Python module (to be wired into ``hypnomix/app/daw.py``).
Routes:
  - ``handle_generate(body)``     -> generates a voice-led countermelody / accompaniment clip,
                                     auto-picks an actually installed instrument (or falls back
                                     honestly to built-in ``ACE Fluid Synth`` / ``HypnoBass``
                                     with ``installed: False``), and attaches optional Scala
                                     microtuning metadata.
  - ``handle_scala_parse(body)``  -> parses Scala ``.scl`` text or returns a built-in tuning
                                     preset together with its frequency table and 14-bit MPE
                                     pitch-bend map.
"""
from __future__ import annotations

import math
import re
from typing import Any

from hypnomix.app import daw_plugins as DP
from hypnomix.create import countermelody as CM
from hypnomix.create import scala_tuning as ST

_NON_INSTRUMENT_WHAT: tuple[str, ...] = (
    "reverb",
    "delay",
    "echo",
    "compressor",
    "limiter",
    "maximiser",
    "expander",
    "gate",
    "de-esser",
    "eq",
    "filter",
    "waveshaper",
    "distortion",
    "saturation",
    "chorus",
    "flanger",
    "phaser",
    "tremolo",
    "vibrato",
    "modulation",
    "pitch shifter",
    "pitch correction",
    "stereo",
    "panner",
    "widener",
    "utility",
    "gain",
    "meter",
    "analyser",
    "analyzer",
    "tuner",
    "vocoder",
    "amp",
    "pedalboard",
    "harmonizer",
    "mastering",
    "channel strip",
    "vocal",
    "noise",
    "oscilloscope",
    "spectrogram",
    "timecode",
    "capture",
    "switch",
    "routing",
    "mute",
    "downmix",
    "crossfade",
    "midi effect",
    "midi monitor",
    "midi chord",
    "midi scale",
    "midi note",
    "midi velocity",
    "midi pitch",
    "midi random",
    "midi echo",
    "midi cc",
    "mpe expression",
    "microtonal midi",
    "arpeggiator",
    "looper",
    "multi-fx",
    "multi-effect",
    "effect collection",
    "modular effect",
    "bass mono-maker",
    "drum bus",
    "bus fx",
    "phrase-end",
    "slicer",
    "transcription",
    "plug-in host",
    "patching environment",
    "tone generator",
    "sine tone",
    "phone tones",
)

_DRUM_WORDS: tuple[str, ...] = (
    "drum",
    "drums",
    "drumkit",
    "percussion",
    "kick",
    "hi-hat",
    "hihat",
    "snare",
    "cymbal",
)

_INSTRUMENT_WHAT_HINTS: tuple[str, ...] = (
    "synth",
    "piano",
    "keys",
    "keyboard",
    "organ",
    "strings",
    "pad",
    "pluck",
    "soundfont",
    "sampler",
    "sample instrument",
    "instrument",
    "bass synth",
    "wind",
    "bell",
    "mallet",
    "harp",
    "guitar",
    "brass",
    "choir",
)

_ROLE_KEYWORDS: dict[str, tuple[tuple[str, float], ...]] = {
    "countermelody": (
        ("pluck", 6.5),
        ("keys", 6.0),
        ("piano", 6.0),
        ("strings", 5.5),
        ("mallet", 5.5),
        ("bell", 5.0),
        ("wind", 5.0),
        ("physical-modelling", 5.0),
        ("fm synth", 4.8),
        ("hybrid synth", 4.5),
        ("dual-osc", 4.5),
        ("analog-style synth", 4.0),
        ("wavetable synth", 4.0),
        ("additive synth", 4.0),
        ("soundfont", 4.0),
        ("sampler", 3.5),
        ("synth", 3.2),
        ("instrument", 2.0),
    ),
    "bass_counterpoint": (
        ("hypnobass", 9.0),
        ("bass synth", 8.5),
        ("sub bass", 8.5),
        ("bass", 7.5),
        ("sub", 6.5),
        ("808", 6.0),
        ("mono analog", 5.8),
        ("mono", 4.5),
        ("analog-style synth", 4.5),
        ("fm synth", 4.2),
        ("wavetable synth", 4.0),
        ("dual-osc", 3.8),
        ("hybrid synth", 3.6),
        ("synth", 3.0),
        ("soundfont", 2.2),
        ("instrument", 1.5),
    ),
    "arp_pad": (
        ("pad", 7.5),
        ("ambient", 6.5),
        ("drone", 6.0),
        ("wavetable", 5.5),
        ("hybrid synth", 5.2),
        ("spectral synth", 5.0),
        ("additive synth", 4.8),
        ("analog-style synth", 4.5),
        ("dual-osc", 4.2),
        ("keys", 4.0),
        ("strings", 4.0),
        ("synth", 3.5),
        ("soundfont", 2.8),
        ("sampler", 2.6),
        ("instrument", 1.8),
    ),
    "harmony_3rd": (
        ("keys", 6.5),
        ("piano", 6.5),
        ("strings", 6.0),
        ("organ", 5.5),
        ("choir", 5.5),
        ("pad", 4.8),
        ("soundfont", 4.5),
        ("sample instrument", 4.5),
        ("sampler", 4.0),
        ("hybrid synth", 3.8),
        ("analog-style synth", 3.6),
        ("dual-osc", 3.6),
        ("fm synth", 3.4),
        ("synth", 3.0),
        ("instrument", 2.0),
    ),
}

_BUILTIN_FALLBACKS: dict[str, dict[str, Any]] = {
    "bass_counterpoint": {
        "name": "HypnoBass",
        "pluginId": "",
        "uniqueId": "",
        "typeLabel": "Built-in",
        "what": "MPE bass synth",
        "source": "builtin_fallback",
        "installed": False,
        "builtin_fallback": True,
        "mpe": DP.NATIVE_PLUGINS["HypnoBass"]["mpe"],
    },
    "countermelody": {
        "name": "ACE Fluid Synth",
        "pluginId": "",
        "uniqueId": "",
        "typeLabel": "Built-in",
        "what": "SoundFont player",
        "source": "builtin_fallback",
        "installed": False,
        "builtin_fallback": True,
        "mpe": DP.MPE_NOTES["ACE Fluid Synth"],
    },
    "harmony_3rd": {
        "name": "ACE Fluid Synth",
        "pluginId": "",
        "uniqueId": "",
        "typeLabel": "Built-in",
        "what": "SoundFont player",
        "source": "builtin_fallback",
        "installed": False,
        "builtin_fallback": True,
        "mpe": DP.MPE_NOTES["ACE Fluid Synth"],
    },
    "arp_pad": {
        "name": "ACE Fluid Synth",
        "pluginId": "",
        "uniqueId": "",
        "typeLabel": "Built-in",
        "what": "SoundFont player",
        "source": "builtin_fallback",
        "installed": False,
        "builtin_fallback": True,
        "mpe": DP.MPE_NOTES["ACE Fluid Synth"],
    },
}


def _bad(code: int, message: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    payload: dict[str, Any] = {"ok": False, "error": message}
    payload.update(extra)
    return code, payload


def _contains_token(haystack: str, needle: str) -> bool:
    if " " in needle or "-" in needle:
        return needle in haystack
    return re.search(rf"\b{re.escape(needle)}\b", haystack) is not None


def _is_melodic_instrument(plugin: dict[str, Any], what: str, nat: dict[str, Any] | None, stock: dict[str, Any] | None) -> bool:
    """Return True iff ``plugin`` is an actual melodic instrument (not FX, utility, MIDI FX, or drums)."""
    if plugin.get("isInstrument") is False:
        return False
    if plugin.get("isAnalyzer") or plugin.get("isUtility"):
        return False

    name_low = str(plugin.get("name") or "").lower()
    cat_low = str(plugin.get("category") or "").lower()
    what_low = what.lower()
    combined = f"{name_low} {what_low} {cat_low}"

    # Never assign drum kits, drum machines, or kick-only synths to melodic/harmonic roles.
    if any(_contains_token(combined, w) for w in _DRUM_WORDS):
        return False

    if nat is not None:
        return nat.get("category") == "Instruments"
    if stock is not None:
        return stock.get("category") == "Instruments"

    # Explicit non-instrument descriptions are excluded even if isInstrument was misreported.
    if any(_contains_token(what_low, bad) for bad in _NON_INSTRUMENT_WHAT):
        return False

    if plugin.get("isInstrument") is True:
        return True

    if any(_contains_token(cat_low, w) for w in ("instrument", "synth", "piano", "sampler", "keys")):
        return True
    if any(_contains_token(what_low, hint) for hint in _INSTRUMENT_WHAT_HINTS):
        return True
    return False


def _score_plugin_for_role(
    plugin: dict[str, Any],
    role: str,
    what: str,
    src: str,
    nat: dict[str, Any] | None,
    stock: dict[str, Any] | None,
) -> tuple[float, list[str]]:
    """Score one installed melodic instrument against ``role`` and return ``(score, matched_terms)``."""
    name_low = str(plugin.get("name") or "").lower()
    cat_low = str(plugin.get("category") or "").lower()
    tags_low = " ".join(str(t).lower() for t in (nat or stock or {}).get("tags", ()))
    desc_low = str((nat or stock or {}).get("description") or "").lower()
    what_low = what.lower()
    haystack = f"{name_low} {what_low} {cat_low} {tags_low} {desc_low}"

    score = 1.0
    matched: list[str] = []
    for kw, weight in _ROLE_KEYWORDS[role]:
        if _contains_token(haystack, kw):
            score += weight
            if kw not in matched:
                matched.append(kw)

    # Extra boost when the plugin's own name directly calls out the role's primary timbre.
    if role == "bass_counterpoint" and any(_contains_token(name_low, k) for k in ("bass", "sub", "808")):
        score += 3.0
    elif role == "countermelody" and any(_contains_token(name_low, k) for k in ("keys", "piano", "pluck", "strings")):
        score += 2.5
    elif role == "arp_pad" and any(_contains_token(name_low, k) for k in ("pad", "ambient", "arp", "wavetable")):
        score += 2.5
    elif role == "harmony_3rd" and any(_contains_token(name_low, k) for k in ("keys", "piano", "strings", "organ", "choir")):
        score += 2.5

    # Small preference for bass role not picking a pure piano/pluck over a bass synth, and
    # non-bass roles not picking a dedicated bass synth over keys/pads/general synths.
    if role != "bass_counterpoint" and _contains_token(f"{name_low} {what_low}", "bass"):
        score -= 2.5

    mpe_note = (
        (nat or {}).get("mpe")
        or (stock or {}).get("mpe")
        or (DP.MPE_NOTES.get(str(plugin.get("name") or "")) if src == "stock" else None)
    )
    if mpe_note and "not mpe" not in mpe_note.lower():
        score += 1.2

    if src in ("native", "store"):
        score += 0.6
    elif src == "stock":
        score += 0.4

    return round(score, 3), matched


def pick_installed_instrument(
    role: str,
    installed_plugins: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Select the best actually installed instrument for ``role``, or fall back honestly.

    Never fabricates an uninstalled plugin as installed: if ``installed_plugins`` is ``None``,
    empty, or contains no eligible melodic instruments, returns ``matched_installed: False``
    and a built-in fallback (``HypnoBass`` for ``bass_counterpoint``, ``ACE Fluid Synth``
    otherwise) explicitly marked with ``installed: False``.
    """
    if not isinstance(role, str) or role.strip().lower() not in CM.VALID_ROLES:
        raise ValueError(f"Unsupported role '{role}'. Valid roles: {', '.join(CM.VALID_ROLES)}")
    norm_role = role.strip().lower()

    scored: list[dict[str, Any]] = []
    if isinstance(installed_plugins, (list, tuple)):
        for raw in installed_plugins:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            what, src = DP.describe(raw)
            nat = DP.native_info(name)
            stock = DP.stock_info(raw)
            if not _is_melodic_instrument(raw, what, nat, stock):
                continue
            score, matched_terms = _score_plugin_for_role(raw, norm_role, what, src, nat, stock)
            mpe_note = (
                (nat or {}).get("mpe")
                or (stock or {}).get("mpe")
                or (DP.MPE_NOTES.get(name) if src == "stock" else None)
            )
            entry: dict[str, Any] = {
                "name": name,
                "pluginId": str(raw.get("pluginId") or ""),
                "uniqueId": str(raw.get("uniqueId") or ""),
                "typeLabel": str(raw.get("typeLabel") or raw.get("type") or ""),
                "what": what,
                "source": src,
                "score": score,
                "installed": True,
                "matched_terms": matched_terms[:4],
            }
            if mpe_note:
                entry["mpe"] = mpe_note
            scored.append(entry)

    if scored:
        scored.sort(key=lambda c: (-c["score"], c["name"].lower(), c["pluginId"]))
        best = dict(scored[0])
        terms = ", ".join(best["matched_terms"]) if best["matched_terms"] else best["what"]
        reason = (
            f"Matched installed instrument '{best['name']}' ({best['what']}) "
            f"for {norm_role} via {terms}."
        )
        return {
            "plugin": best,
            "role": norm_role,
            "reason": reason,
            "matched_installed": True,
            "candidates": scored[:5],
        }

    fallback = dict(_BUILTIN_FALLBACKS[norm_role])
    reason = (
        f"No matching installed instrument found for {norm_role}; "
        f"falling back to built-in {fallback['name']} (installed=False)."
    )
    return {
        "plugin": fallback,
        "role": norm_role,
        "reason": reason,
        "matched_installed": False,
        "candidates": [],
    }


def _parse_int_opt(body: dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    if key not in body or body[key] is None:
        return default
    raw = body[key]
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"{key} must be an integer between {lo} and {hi}")
    if raw < lo or raw > hi:
        raise ValueError(f"{key} must be between {lo} and {hi} (got {raw})")
    return raw


def _parse_float_opt(body: dict[str, Any], key: str, default: float, lo: float, hi: float) -> float:
    if key not in body or body[key] is None:
        return default
    raw = body[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{key} must be a finite number between {lo} and {hi}")
    try:
        val = float(raw)
    except OverflowError as exc:
        raise ValueError(f"{key} must be a finite number between {lo} and {hi}") from exc
    if not math.isfinite(val) or val < lo or val > hi:
        raise ValueError(f"{key} must be between {lo} and {hi} (got {raw})")
    return val


def _resolve_optional_scala(body: dict[str, Any]) -> ST.ScalaScale | None:
    scl_text = body.get("scl_text", body.get("scl"))
    preset = body.get("tuning_preset", body.get("scala_preset"))
    if scl_text is not None and scl_text != "":
        if not isinstance(scl_text, str):
            raise ValueError("scl_text must be a string")
        scale_name = body.get("scale_name") or "custom"
        return ST.parse_scl(scl_text, name=str(scale_name))
    if preset is not None and preset != "":
        if not isinstance(preset, str):
            raise ValueError("tuning_preset must be a string")
        return ST.get_preset_scale(preset)
    return None


def handle_generate(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """POST /api/daw/countermelody/generate handler."""
    if not isinstance(body, dict):
        return _bad(400, "expected a JSON object")

    raw_notes = body.get("melody_notes", body.get("notes", body.get("melody")))
    if raw_notes is None:
        return _bad(400, "melody_notes (or notes) is required")
    if not isinstance(raw_notes, list):
        return _bad(400, "melody_notes must be a list of note objects")

    role = body.get("role", "countermelody")
    if not isinstance(role, str) or role.strip().lower() not in CM.VALID_ROLES:
        return _bad(400, f"unsupported role '{role}'; valid roles: {', '.join(CM.VALID_ROLES)}")

    key = body.get("key")
    if key is not None and not isinstance(key, str):
        return _bad(400, "key must be a string")
    scale_name = body.get("scale")
    if scale_name is not None and not isinstance(scale_name, str):
        return _bad(400, "scale must be a string")

    chords = body.get("chords", body.get("chord_progression"))
    if chords is not None and not isinstance(chords, list):
        return _bad(400, "chords must be a list")

    installed_plugins = body.get("installed_plugins")
    if installed_plugins is not None and not isinstance(installed_plugins, list):
        return _bad(400, "installed_plugins must be a list of plugin objects")

    try:
        beats_per_bar = _parse_float_opt(body, "beats_per_bar", 4.0, 1.0, 16.0)
        seed = _parse_int_opt(body, "seed", 0, -1_000_000, 1_000_000)
        root_midi = _parse_int_opt(body, "root_midi", ST.DEFAULT_ROOT_MIDI, 0, 127)
        root_hz = _parse_float_opt(body, "root_hz", ST.DEFAULT_ROOT_HZ, 1.0, 20_000.0)
        bend_range = _parse_float_opt(body, "bend_range_semitones", 2.0, 0.1, 96.0)
        scala_scale = _resolve_optional_scala(body)

        result = CM.generate_countermelody(
            raw_notes,
            chords=chords,
            key=key,
            scale=scale_name,
            role=role,
            beats_per_bar=beats_per_bar,
            seed=seed,
            scala_scale=scala_scale,
            root_midi=root_midi,
            root_hz=root_hz,
            bend_range_semitones=bend_range,
        )
        instrument = pick_installed_instrument(result["role"], installed_plugins=installed_plugins)
    except ValueError as exc:
        return _bad(400, str(exc))

    clip = {
        "name": f"{result['role'].replace('_', ' ').title()} ({result['key']})",
        "role": result["role"],
        "key": result["key"],
        "scale": result["scale"],
        "beats_per_bar": result["beats_per_bar"],
        "total_beats": result["total_beats"],
        "notes": result["notes"],
    }
    return 200, {
        "ok": True,
        "clip": clip,
        "notes": result["notes"],
        "role": result["role"],
        "key": result["key"],
        "scale": result["scale"],
        "chords": result["chords"],
        "stats": result["stats"],
        "instrument": instrument,
        "tuning": result["tuning"],
        "warnings": result["warnings"],
    }


def handle_scala_parse(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """POST /api/daw/scala/parse handler."""
    if not isinstance(body, dict):
        return _bad(400, "expected a JSON object")

    scl_text = body.get("scl_text", body.get("scl", body.get("text")))
    preset = body.get("preset", body.get("tuning_preset", body.get("scale")))

    if (scl_text is None or scl_text == "") and (preset is None or preset == ""):
        if body.get("list_presets"):
            return 200, {"ok": True, "presets": ST.list_presets()}
        return _bad(400, "provide scl_text or preset", presets=ST.list_presets())

    try:
        root_midi = _parse_int_opt(body, "root_midi", ST.DEFAULT_ROOT_MIDI, 0, 127)
        root_hz = _parse_float_opt(body, "root_hz", ST.DEFAULT_ROOT_HZ, 1.0, 20_000.0)
        bend_range = _parse_float_opt(body, "bend_range_semitones", 2.0, 0.1, 96.0)
        low_midi = _parse_int_opt(body, "low_midi", 36, 0, 127)
        high_midi = _parse_int_opt(body, "high_midi", 96, 0, 127)
        if low_midi > high_midi:
            raise ValueError(f"low_midi ({low_midi}) cannot exceed high_midi ({high_midi})")

        if scl_text is not None and scl_text != "":
            if not isinstance(scl_text, str):
                raise ValueError("scl_text must be a string")
            name = str(body.get("name") or "custom")
            scale = ST.parse_scl(scl_text, name=name)
        else:
            if not isinstance(preset, str):
                raise ValueError("preset must be a string")
            scale = ST.get_preset_scale(preset)

        freq_table = ST.build_tuning_table(
            scale,
            root_midi=root_midi,
            root_hz=root_hz,
            bend_range_semitones=bend_range,
            low_midi=low_midi,
            high_midi=high_midi,
        )
    except ValueError as exc:
        return _bad(400, str(exc))

    pitch_bend_map = {
        str(row["midi_note"]): {
            "nearest_midi": row["nearest_midi"],
            "cents_offset": row["cents_offset"],
            "bend_14bit": row["bend_14bit"],
            "hz": row["hz"],
        }
        for row in freq_table
    }

    return 200, {
        "ok": True,
        "scale": scale.to_dict(),
        "root_midi": root_midi,
        "root_hz": root_hz,
        "bend_range_semitones": bend_range,
        "frequency_table": freq_table,
        "pitch_bend_map": pitch_bend_map,
        "presets": ST.list_presets(),
    }
