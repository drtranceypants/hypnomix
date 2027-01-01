"""HypnoDAW synth patch IPC: a typed, validated JSON patch that the Assistant (or any agent) can read, tweak and save.

One small patch shape covers HypnoBass and HypnoDAW's built-in synths, so an agent can say "darker, slower wobble" as
a partial JSON delta instead of touching a hundred raw parameters:

    {"schema": 1, "id": "acid_303", "name": "Acid Squelch Line", "engine": "hypnobass", "tags": [...],
     "osc":    {"waveform": "saw", "unison": 1, "detune_cents": 0, "sub_level": 0.2, "wt_pos": 0.3, "fm_amount": 0},
     "filter": {"type": "lp", "cutoff_hz": 340, "resonance": 0.8, "drive": 0.5, "env_amount": 0.65},
     "env":    {"attack_ms": 2, "decay_ms": 220, "sustain": 0.3, "release_ms": 90},
     "lfo":    {"rate_hz": 2.0, "sync_div": "1/8", "depth": 0.2, "target": "cutoff", "shape": "sine"},
     "macros": {"macro1": {"value": 0.5, "label": "Squelch", "targets": [{"param": "filter.resonance", "amount": 0.6}]},
                ...macro2..macro4}}

What is here (all pure Python, no audio is made or played):

    validate_patch(patch) -> dict                the patch, normalised: missing fields filled from DEFAULT_PATCH, numbers
                                                 clamped to their range; NaN, Inf, booleans as numbers, unknown keys,
                                                 unknown enum values and oversized payloads raise PatchError
    apply_patch_delta(base, delta) -> (patch, changes)
                                                 a partial tweak on a copy of `base` (never changed), with an exact
                                                 before -> after audit trail: [{"path", "before", "after"}, ...]
    to_hypnobass_params(patch, bpm=140) -> dict  the patch as HypnoBass's own parameter keys (flt.cutoff, env1.atk, ...)
    describe_schema() -> dict                    ranges and enum values, for the Studio drawer and for agents
    BUILTIN_PATCHES                              the curated starter bank (read-only)
    PatchBankStore                               reusable patches saved as HOME/patches/<slug>.json: strict slugs, path
                                                 confinement, O_EXCL|O_NOFOLLOW atomic writes, a count cap (oldest out)
    handle_list / handle_get / handle_tweak / handle_save / handle_delete
                                                 JSON route handlers for daw.py (ROUTES names their paths); each answers
                                                 {"ok": True, ...} or {"ok": False, "error": ..., "status": 4xx}
"""
from __future__ import annotations

import copy
import errno
import json
import math
import os
import re
import secrets
import stat
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from hypnomix.core import paths

PATCH_SCHEMA_VERSION = 1

ROUTES = {
    "list": ("GET", "/api/daw/synth-patches"),
    "get": ("GET", "/api/daw/synth-patches/get"),          # ?id=<patch id>
    "tweak": ("POST", "/api/daw/synth-patches/tweak"),
    "save": ("POST", "/api/daw/synth-patches/save"),
    "delete": ("POST", "/api/daw/synth-patches/delete"),
}

# ---------------------------------------------------------------------------------------------------------------- limits
MAX_PAYLOAD_BYTES = 16 * 1024          # one patch or one delta, as JSON
MAX_BODY_BYTES = 48 * 1024             # one request body (a base patch plus a delta)
MAX_FILE_BYTES = 64 * 1024             # one saved patch file
MAX_NODES = 400                        # dict entries + list items in one payload
MAX_DEPTH = 7
MAX_KEYS = 24                          # keys in any one dict
MAX_STRING = 200
MAX_TAGS = 8
MAX_TAG_LEN = 24
MAX_NAME_LEN = 64
MAX_MACRO_TARGETS = 6
MAX_SAVED = 200                        # saved patches kept; past it the least recently saved one goes

ENGINES = ("hypnobass", "builtin")
WAVEFORMS = ("sine", "triangle", "saw", "square", "pulse", "supersaw", "reese", "fm", "formant", "wavetable")
FILTER_TYPES = ("lp", "bp", "hp", "notch")
LFO_TARGETS = ("cutoff", "pitch", "wt_pos", "amp")
LFO_SHAPES = ("sine", "triangle", "saw", "square", "random")
SYNC_DIVS = ("1/1", "1/2", "1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32")      # HypnoBass's LFO1 Rate menu, in order
MACRO_IDS = ("macro1", "macro2", "macro3", "macro4")

# section -> field -> spec. ("float", lo, hi) | ("int", lo, hi) | ("enum", values) | ("div",) a SYNC_DIVS value or None
FIELDS: dict[str, dict[str, tuple]] = {
    "osc": {
        "waveform": ("enum", WAVEFORMS),
        "unison": ("int", 1, 7),
        "detune_cents": ("float", 0.0, 100.0),
        "sub_level": ("float", 0.0, 1.0),
        "wt_pos": ("float", 0.0, 1.0),
        "fm_amount": ("float", 0.0, 1.0),
    },
    "filter": {
        "type": ("enum", FILTER_TYPES),
        "cutoff_hz": ("float", 20.0, 20000.0),
        "resonance": ("float", 0.0, 1.0),
        "drive": ("float", 0.0, 1.0),
        "env_amount": ("float", -1.0, 1.0),
    },
    "env": {
        "attack_ms": ("float", 0.0, 10000.0),
        "decay_ms": ("float", 0.0, 10000.0),
        "sustain": ("float", 0.0, 1.0),
        "release_ms": ("float", 0.0, 10000.0),
    },
    "lfo": {
        "rate_hz": ("float", 0.01, 40.0),
        "sync_div": ("div",),
        "depth": ("float", 0.0, 1.0),
        "target": ("enum", LFO_TARGETS),
        "shape": ("enum", LFO_SHAPES),
    },
}
SECTIONS = tuple(FIELDS) + ("macros",)
TOP_LEVEL = ("schema", "id", "name", "engine", "tags", "description") + SECTIONS
# every numeric leaf a macro may point at ("filter.cutoff_hz", ...)
MACRO_PARAMS = tuple(f"{s}.{k}" for s, f in FIELDS.items() for k, spec in f.items() if spec[0] in ("float", "int"))

DEFAULT_MACROS = {
    "macro1": {"value": 0.5, "label": "Wobble", "targets": [{"param": "lfo.depth", "amount": 0.6}]},
    "macro2": {"value": 0.5, "label": "Growl", "targets": [{"param": "filter.drive", "amount": 0.5}]},
    "macro3": {"value": 0.2, "label": "Space", "targets": [{"param": "env.release_ms", "amount": 0.4}]},
    "macro4": {"value": 0.4, "label": "Grit", "targets": [{"param": "filter.resonance", "amount": 0.4}]},
}

DEFAULT_PATCH: dict[str, Any] = {
    "schema": PATCH_SCHEMA_VERSION,
    "id": "",
    "name": "Init Patch",
    "engine": "hypnobass",
    "tags": [],
    "description": "",
    "osc": {"waveform": "saw", "unison": 1, "detune_cents": 0.0, "sub_level": 0.5, "wt_pos": 0.35, "fm_amount": 0.0},
    "filter": {"type": "lp", "cutoff_hz": 650.0, "resonance": 0.38, "drive": 0.35, "env_amount": 0.25},
    "env": {"attack_ms": 4.0, "decay_ms": 350.0, "sustain": 0.85, "release_ms": 120.0},
    "lfo": {"rate_hz": 2.0, "sync_div": "1/8", "depth": 0.0, "target": "cutoff", "shape": "sine"},
    "macros": copy.deepcopy(DEFAULT_MACROS),
}


class PatchError(ValueError):
    """A patch, a delta or a request that is not acceptable. `status` is the HTTP status a route answers with."""

    status = 400


class PatchNotFound(PatchError):
    status = 404


class BuiltinPresetError(PatchError):
    status = 403


# ------------------------------------------------------------------------------------------------------------ validation
def _check_shape(obj: Any, limit: int = MAX_PAYLOAD_BYTES, what: str = "patch") -> None:
    """Refuse a payload that is too big, too deep or not plain JSON (NaN and Inf are refused here too)."""
    count = [0]

    def walk(o: Any, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise PatchError(f"{what} is nested too deeply")
        if isinstance(o, dict):
            if len(o) > MAX_KEYS:
                raise PatchError(f"{what} has a dict with too many keys ({len(o)} > {MAX_KEYS})")
            for k, v in o.items():
                if not isinstance(k, str) or len(k) > 48:
                    raise PatchError(f"{what} has a key that is not a short string")
                count[0] += 1
                walk(v, depth + 1)
        elif isinstance(o, list):
            if len(o) > 32:
                raise PatchError(f"{what} has a list that is too long")
            for v in o:
                count[0] += 1
                walk(v, depth + 1)
        elif isinstance(o, str):
            if len(o) > MAX_STRING:
                raise PatchError(f"{what} has a string longer than {MAX_STRING} characters")
        elif isinstance(o, float):
            if not math.isfinite(o):
                raise PatchError(f"{what} has a number that is not finite")
        elif o is not None and not isinstance(o, (bool, int)):
            raise PatchError(f"{what} holds a value that is not JSON ({type(o).__name__})")
        if count[0] > MAX_NODES:
            raise PatchError(f"{what} is too big")

    walk(obj, 0)
    try:
        size = len(json.dumps(obj, allow_nan=False, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise PatchError(f"{what} is not plain JSON") from exc
    if size > limit:
        raise PatchError(f"{what} is too big ({size} bytes > {limit})")


def _number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PatchError(f"{where} must be a number")
    try:
        f = float(value)
    except OverflowError as exc:
        raise PatchError(f"{where} must be a finite number") from exc
    if not math.isfinite(f):
        raise PatchError(f"{where} must be a finite number")
    return f


def _clean_text(value: Any, where: str, limit: int) -> str:
    if not isinstance(value, str):
        raise PatchError(f"{where} must be a string")
    text = "".join(ch for ch in value if unicodedata.category(ch)[0] != "C").strip()
    return text[:limit]


def _field(section: str, key: str, value: Any) -> Any:
    spec = FIELDS[section][key]
    where = f"{section}.{key}"
    kind = spec[0]
    if kind == "float":
        return round(min(spec[2], max(spec[1], _number(value, where))), 4)
    if kind == "int":
        f = _number(value, where)
        return int(min(spec[2], max(spec[1], round(f))))
    if kind == "enum":
        if not isinstance(value, str) or value not in spec[1]:
            raise PatchError(f"{where} must be one of {', '.join(spec[1])}")
        return value
    if value is None:                                       # "div": free-running (rate_hz) when None
        return None
    if not isinstance(value, str) or value not in SYNC_DIVS:
        raise PatchError(f"{where} must be null or one of {', '.join(SYNC_DIVS)}")
    return value


def _macro(mid: str, value: Any, base: dict) -> dict:
    """One macro: a number sets its value; a dict may set value, label and targets."""
    out = copy.deepcopy(base)
    if isinstance(value, dict):
        extra = set(value) - {"value", "label", "targets"}
        if extra:
            raise PatchError(f"macros.{mid} has unknown keys: {', '.join(sorted(extra))}")
        if "value" in value:
            out["value"] = round(min(1.0, max(0.0, _number(value["value"], f"macros.{mid}.value"))), 4)
        if "label" in value:
            out["label"] = _clean_text(value["label"], f"macros.{mid}.label", 24) or base.get("label", mid)
        if "targets" in value:
            targets = value["targets"]
            if not isinstance(targets, list) or len(targets) > MAX_MACRO_TARGETS:
                raise PatchError(f"macros.{mid}.targets must be a list of at most {MAX_MACRO_TARGETS}")
            clean = []
            for i, t in enumerate(targets):
                if not isinstance(t, dict) or set(t) - {"param", "amount"} or "param" not in t:
                    raise PatchError(f"macros.{mid}.targets[{i}] must be {{param, amount}}")
                if t["param"] not in MACRO_PARAMS:
                    raise PatchError(f"macros.{mid}.targets[{i}].param must be one of {', '.join(MACRO_PARAMS)}")
                amount = _number(t.get("amount", 1.0), f"macros.{mid}.targets[{i}].amount")
                clean.append({"param": t["param"], "amount": round(min(1.0, max(-1.0, amount)), 4)})
            out["targets"] = clean
    else:
        out["value"] = round(min(1.0, max(0.0, _number(value, f"macros.{mid}"))), 4)
    return out


def _merge_into(out: dict, src: dict) -> None:
    """Write the fields of `src` over the normalised patch `out`, checking each one."""
    extra = set(src) - set(TOP_LEVEL)
    if extra:
        raise PatchError(f"unknown patch keys: {', '.join(sorted(extra))}")
    if "schema" in src:
        if isinstance(src["schema"], bool) or src["schema"] != PATCH_SCHEMA_VERSION:
            raise PatchError(f"schema must be {PATCH_SCHEMA_VERSION}")
    if "id" in src:
        out["id"] = "" if src["id"] in (None, "") else _clean_text(src["id"], "id", 48)
    if "name" in src:
        out["name"] = _clean_text(src["name"], "name", MAX_NAME_LEN) or out["name"]
    if "description" in src:
        out["description"] = _clean_text(src["description"], "description", MAX_STRING)
    if "engine" in src:
        if src["engine"] not in ENGINES:
            raise PatchError(f"engine must be one of {', '.join(ENGINES)}")
        out["engine"] = src["engine"]
    if "tags" in src:
        tags = src["tags"]
        if not isinstance(tags, list) or len(tags) > MAX_TAGS:
            raise PatchError(f"tags must be a list of at most {MAX_TAGS} strings")
        clean = []
        for t in tags:
            t = _clean_text(t, "tags", MAX_TAG_LEN)
            if t and t not in clean:
                clean.append(t)
        out["tags"] = clean
    for section in FIELDS:
        if section not in src:
            continue
        body = src[section]
        if not isinstance(body, dict):
            raise PatchError(f"{section} must be an object")
        extra = set(body) - set(FIELDS[section])
        if extra:
            raise PatchError(f"{section} has unknown keys: {', '.join(sorted(extra))}")
        for key, value in body.items():
            out[section][key] = _field(section, key, value)
    if "macros" in src:
        body = src["macros"]
        if not isinstance(body, dict):
            raise PatchError("macros must be an object")
        extra = set(body) - set(MACRO_IDS)
        if extra:
            raise PatchError(f"macros has unknown keys: {', '.join(sorted(extra))} (use macro1..macro4)")
        for mid, value in body.items():
            out["macros"][mid] = _macro(mid, value, out["macros"][mid])


def validate_patch(patch: dict) -> dict:
    """A new, normalised patch from `patch`: every field present, numbers clamped, strings cleaned. Raises PatchError."""
    if not isinstance(patch, dict):
        raise PatchError("a patch must be a JSON object")
    _check_shape(patch)
    out = copy.deepcopy(DEFAULT_PATCH)
    _merge_into(out, patch)
    return out


def _flatten(patch: dict) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key in ("name", "engine", "description"):
        flat[key] = patch[key]
    flat["tags"] = list(patch["tags"])
    for section in FIELDS:
        for key in FIELDS[section]:
            flat[f"{section}.{key}"] = patch[section][key]
    for mid in MACRO_IDS:
        m = patch["macros"][mid]
        flat[f"macros.{mid}.value"] = m["value"]
        flat[f"macros.{mid}.label"] = m["label"]
        flat[f"macros.{mid}.targets"] = copy.deepcopy(m["targets"])
    return flat


def _requested(delta: dict, path: str) -> Any:
    """What the delta asked for at `path`, or a sentinel when it did not name it directly."""
    parts = path.split(".")
    node: Any = delta
    for i, p in enumerate(parts):
        if parts[0] == "macros" and i == 2 and p == "value" and not isinstance(node, dict):
            return node                                     # {"macros": {"macro1": 0.75}}
        if not isinstance(node, dict) or p not in node:
            return _MISSING
        node = node[p]
    return node


_MISSING = object()


def apply_patch_delta(base_patch: dict, delta: dict) -> tuple[dict, list[dict]]:
    """(new patch, changes): `delta` (a partial patch) applied to a copy of `base_patch`, which is never changed.

    changes: [{"path": "filter.cutoff_hz", "before": 650.0, "after": 420.0}, ...] in schema order, only the fields whose
    value really changed; an entry also has "requested" and "clamped": True when a number was pulled into its range.
    `id` and `schema` cannot be changed by a delta.
    """
    if not isinstance(delta, dict):
        raise PatchError("a delta must be a JSON object")
    _check_shape(delta, what="delta")
    if "id" in delta or "schema" in delta:
        raise PatchError("a delta cannot change id or schema")
    before = validate_patch(base_patch)
    after = copy.deepcopy(before)
    _merge_into(after, delta)
    old, new = _flatten(before), _flatten(after)
    changes = []
    for path, was in old.items():
        now = new[path]
        if was == now:
            continue
        entry = {"path": path, "before": copy.deepcopy(was), "after": copy.deepcopy(now)}
        asked = _requested(delta, path)
        if (asked is not _MISSING and isinstance(asked, (int, float)) and not isinstance(asked, bool)
                and float(asked) != float(now)):
            entry["requested"] = asked
            entry["clamped"] = True
        changes.append(entry)
    return after, changes


# ------------------------------------------------------------------------------------------------- HypnoBass param map
_WAVE_TO_WT = {"sine": 0, "triangle": 0, "wavetable": 0, "formant": 1, "square": 4, "saw": 6, "reese": 7,
               "supersaw": 8, "fm": 9, "pulse": 12}
_FILTER_TO_HB = {"lp": 0, "bp": 3, "notch": 7}            # HypnoBass: Ladder LP24, Bandpass 24, Double Notch (no high-pass)
_SHAPE_TO_HB = {"sine": 0, "triangle": 0, "saw": 2, "square": 4, "random": 5}
_DIV_CYCLES_PER_BEAT = (0.25, 0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0)          # SYNC_DIVS, in order


def _clamp(v: float, lo: float, hi: float) -> float:
    return min(hi, max(lo, v))


def to_hypnobass_params(patch: dict, bpm: float = 140.0) -> dict:
    """{"params": {HypnoBass key: value}, "unmapped": [patch paths HypnoBass has no direct control for]}.

    Values are held to HypnoBass's own ranges (cutoff 20..18000 Hz, resonance 0..0.96, envelope times in seconds). A
    free LFO rate is turned into the nearest tempo division at `bpm`, since HypnoBass's LFO1 is tempo-locked.
    """
    p = validate_patch(patch)
    bpm = _clamp(_number(bpm, "bpm"), 20.0, 400.0)
    o, f, e, l = p["osc"], p["filter"], p["env"], p["lfo"]
    unmapped = []
    params: dict[str, float] = {
        "osc1.wt": _WAVE_TO_WT[o["waveform"]],
        "osc1.pos": o["wt_pos"],
        "osc1.uni": o["unison"],
        "osc1.detune": round(_clamp(o["detune_cents"] / 100.0, 0.0, 1.0), 4),
        "sub.level": o["sub_level"],
        "flt.cutoff": round(_clamp(f["cutoff_hz"], 20.0, 18000.0), 2),
        "flt.res": round(f["resonance"] * 0.96, 4),
        "flt.drive": f["drive"],
        "flt.env_amt": f["env_amount"],
        "env1.atk": round(_clamp(e["attack_ms"] / 1000.0, 0.001, 2.0), 4),
        "env1.dec": round(_clamp(e["decay_ms"] / 1000.0, 0.01, 4.0), 4),
        "env1.sus": e["sustain"],
        "env1.rel": round(_clamp(e["release_ms"] / 1000.0, 0.005, 4.0), 4),
        "lfo1.shape": _SHAPE_TO_HB[l["shape"]],
        "lfo1.sync_mode": 1,
        "lfo1.to_cut": l["depth"] if l["target"] == "cutoff" else 0.0,
        "lfo1.to_wt": l["depth"] if l["target"] == "wt_pos" else 0.0,
        "lfo1.to_amp": l["depth"] if l["target"] == "amp" else 0.0,
    }
    params["osc1.warp_mode"] = 1 if o["fm_amount"] > 0 else 0   # FM (Osc2) when > 0, else clean off
    params["osc1.warp_amt"] = o["fm_amount"]
    if f["type"] in _FILTER_TO_HB:
        params["flt.type"] = _FILTER_TO_HB[f["type"]]
    else:
        unmapped.append("filter.type")
    if l["sync_div"] is not None:
        params["lfo1.div"] = SYNC_DIVS.index(l["sync_div"])
    else:
        cpb = l["rate_hz"] * 60.0 / bpm
        params["lfo1.div"] = min(range(len(_DIV_CYCLES_PER_BEAT)), key=lambda i: abs(math.log(_DIV_CYCLES_PER_BEAT[i] / cpb)))
    if l["target"] == "pitch" and l["depth"] > 0:
        unmapped.append("lfo.target")
    for i, mid in enumerate(MACRO_IDS, start=1):
        params[f"macro.{i}"] = p["macros"][mid]["value"]
    return {"params": params, "unmapped": unmapped}


def describe_schema() -> dict:
    """Ranges, enum values and limits of the patch shape, for the Studio drawer and for agents."""
    sections = {}
    for section, fields in FIELDS.items():
        out = {}
        for key, spec in fields.items():
            if spec[0] in ("float", "int"):
                out[key] = {"type": spec[0], "min": spec[1], "max": spec[2]}
            elif spec[0] == "enum":
                out[key] = {"type": "enum", "values": list(spec[1])}
            else:
                out[key] = {"type": "enum", "values": list(SYNC_DIVS), "nullable": True}
        sections[section] = out
    return {
        "version": PATCH_SCHEMA_VERSION,
        "sections": sections,
        "engines": list(ENGINES),
        "macro_ids": list(MACRO_IDS),
        "macro_params": list(MACRO_PARAMS),
        "limits": {"payload_bytes": MAX_PAYLOAD_BYTES, "tags": MAX_TAGS, "name": MAX_NAME_LEN,
                   "macro_targets": MAX_MACRO_TARGETS, "saved": MAX_SAVED},
        "routes": {k: {"method": m, "path": p} for k, (m, p) in ROUTES.items()},
    }


# ------------------------------------------------------------------------------------------------------ built-in bank
def _builtin(pid: str, name: str, description: str, tags: list, osc: dict, flt: dict, env: dict, lfo: dict,
             macros: dict) -> dict:
    return validate_patch({"id": pid, "name": name, "engine": "hypnobass", "tags": tags, "description": description,
                           "osc": osc, "filter": flt, "env": env, "lfo": lfo, "macros": macros})


def _macros(labels: tuple, values: tuple, targets: tuple) -> dict:
    return {mid: {"value": v, "label": lab, "targets": [{"param": p, "amount": a} for p, a in tg]}
            for mid, lab, v, tg in zip(MACRO_IDS, labels, values, targets)}


_BUILTINS = (
    _builtin("warm_sub", "Warm Sub", "Round, clean low end with a touch of drive: sits under any drop.", ["Bass", "Sub"],
             {"waveform": "sine", "unison": 1, "detune_cents": 0, "sub_level": 0.9, "wt_pos": 0.05, "fm_amount": 0},
             {"type": "lp", "cutoff_hz": 190, "resonance": 0.18, "drive": 0.15, "env_amount": 0.25},
             {"attack_ms": 4, "decay_ms": 350, "sustain": 0.85, "release_ms": 120},
             {"rate_hz": 2.0, "sync_div": "1/4", "depth": 0.1, "target": "cutoff", "shape": "sine"},
             _macros(("Body", "Warmth", "Tail", "Drive"), (0.5, 0.4, 0.2, 0.15),
                     ((("osc.sub_level", 0.5),), (("filter.cutoff_hz", 0.4),), (("env.release_ms", 0.5),),
                      (("filter.drive", 0.6),)))),
    _builtin("acid_303", "Acid Squelch Line", "Resonant diode-style squelch with a snappy filter envelope.", ["Acid", "Mono"],
             {"waveform": "saw", "unison": 1, "detune_cents": 0, "sub_level": 0.2, "wt_pos": 0.3, "fm_amount": 0},
             {"type": "lp", "cutoff_hz": 340, "resonance": 0.8, "drive": 0.52, "env_amount": 0.65},
             {"attack_ms": 2, "decay_ms": 220, "sustain": 0.3, "release_ms": 90},
             {"rate_hz": 2.0, "sync_div": "1/16", "depth": 0.15, "target": "cutoff", "shape": "saw"},
             _macros(("Squelch", "Accent", "Decay", "Grit"), (0.6, 0.5, 0.3, 0.5),
                     ((("filter.resonance", 0.6),), (("filter.env_amount", 0.7),), (("env.decay_ms", 0.6),),
                      (("filter.drive", 0.6),)))),
    _builtin("reese_neuro", "Neuro Reese Wall", "Wide detuned reese sweeping through a notch for dark, moving mids.",
             ["Bass", "Reese", "Neuro"],
             {"waveform": "reese", "unison": 5, "detune_cents": 28, "sub_level": 0.72, "wt_pos": 0.48, "fm_amount": 0},
             {"type": "notch", "cutoff_hz": 480, "resonance": 0.72, "drive": 0.4, "env_amount": 0.1},
             {"attack_ms": 8, "decay_ms": 600, "sustain": 0.9, "release_ms": 180},
             {"rate_hz": 0.5, "sync_div": "1/2", "depth": 0.45, "target": "cutoff", "shape": "triangle"},
             _macros(("Width", "Sweep", "Sub", "Bite"), (0.55, 0.45, 0.7, 0.4),
                     ((("osc.detune_cents", 0.6),), (("lfo.depth", 0.7),), (("osc.sub_level", 0.5),),
                      (("filter.resonance", 0.5),)))),
    _builtin("wobble_lfo", "Wobble Bass", "Classic tempo-locked wobble on the cutoff, 1/8 by default.", ["Bass", "Wobble"],
             {"waveform": "square", "unison": 3, "detune_cents": 16, "sub_level": 0.75, "wt_pos": 0.3, "fm_amount": 0.2},
             {"type": "lp", "cutoff_hz": 820, "resonance": 0.5, "drive": 0.45, "env_amount": 0.2},
             {"attack_ms": 3, "decay_ms": 400, "sustain": 0.9, "release_ms": 140},
             {"rate_hz": 4.0, "sync_div": "1/8", "depth": 0.75, "target": "cutoff", "shape": "sine"},
             _macros(("Wobble", "Growl", "Space", "Grit"), (0.75, 0.5, 0.2, 0.4),
                     ((("lfo.depth", 0.8),), (("osc.fm_amount", 0.6),), (("env.release_ms", 0.4),),
                      (("filter.drive", 0.5),)))),
    _builtin("pluck_fm", "FM Glass Pluck", "Short bright FM pluck for arps and hooks.", ["Pluck", "FM"],
             {"waveform": "fm", "unison": 1, "detune_cents": 6, "sub_level": 0.0, "wt_pos": 0.55, "fm_amount": 0.55},
             {"type": "bp", "cutoff_hz": 2400, "resonance": 0.35, "drive": 0.1, "env_amount": 0.5},
             {"attack_ms": 1, "decay_ms": 180, "sustain": 0.0, "release_ms": 160},
             {"rate_hz": 5.0, "sync_div": None, "depth": 0.05, "target": "pitch", "shape": "sine"},
             _macros(("Tone", "Snap", "Tail", "Shine"), (0.5, 0.6, 0.3, 0.4),
                     ((("osc.fm_amount", 0.6),), (("env.decay_ms", -0.5),), (("env.release_ms", 0.6),),
                      (("filter.cutoff_hz", 0.5),)))),
    _builtin("glass_pad", "Glass Pad", "Slow, airy supersaw pad that breathes with a gentle wavetable drift.", ["Pad", "Atmos"],
             {"waveform": "supersaw", "unison": 7, "detune_cents": 34, "sub_level": 0.0, "wt_pos": 0.52, "fm_amount": 0.1},
             {"type": "lp", "cutoff_hz": 3200, "resonance": 0.2, "drive": 0.05, "env_amount": 0.15},
             {"attack_ms": 900, "decay_ms": 1500, "sustain": 0.8, "release_ms": 2400},
             {"rate_hz": 0.2, "sync_div": None, "depth": 0.3, "target": "wt_pos", "shape": "triangle"},
             _macros(("Air", "Drift", "Bloom", "Haze"), (0.5, 0.3, 0.4, 0.2),
                     ((("filter.cutoff_hz", 0.5),), (("lfo.depth", 0.6),), (("env.attack_ms", 0.5),),
                      (("osc.detune_cents", 0.4),)))),
)
BUILTIN_PATCHES: dict[str, dict] = {p["id"]: p for p in _BUILTINS}


def builtin_patch(patch_id: str) -> dict:
    """A copy of a built-in patch (PatchNotFound when there is none)."""
    if patch_id not in BUILTIN_PATCHES:
        raise PatchNotFound(f"no built-in patch {patch_id!r}")
    return copy.deepcopy(BUILTIN_PATCHES[patch_id])


# -------------------------------------------------------------------------------------------------------- saved bank
SLUG_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z")
_FILE_RE = re.compile(r"\A([a-z0-9][a-z0-9_-]{0,47})\.json\Z")
WINDOWS_RESERVED = frozenset({"con", "prn", "aux", "nul", "clock$", "conin$", "conout$"}
                             | {f"com{i}" for i in range(10)} | {f"lpt{i}" for i in range(10)})


def check_patch_id(patch_id: Any) -> str:
    """`patch_id` if it is a safe slug (a-z, 0-9, _ and -, at most 48), else PatchError. No dots, slashes, drive
    letters, backslashes or Windows device names ever reach the file system."""
    if not isinstance(patch_id, str) or not SLUG_RE.fullmatch(patch_id):
        raise PatchError("a patch id is 1-48 of a-z, 0-9, _ and -, starting with a letter or digit")
    if patch_id in WINDOWS_RESERVED:
        raise PatchError(f"{patch_id!r} is a reserved device name on Windows")
    return patch_id


def slugify(name: Any) -> str:
    """A safe patch id made from a human name ("My Warm Bass!" -> "my_warm_bass")."""
    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", text).strip("_-")[:48].strip("_-") or "patch"
    if slug in WINDOWS_RESERVED:
        slug = "patch_" + slug
    if slug in BUILTIN_PATCHES:
        slug = (slug + "_mine")[:48]
    return slug


def _short(path: Path) -> str:
    """A path as a person may see it: the home folder as ~ (never the account name)."""
    text = str(path)
    home = str(Path.home())
    return "~" + text[len(home):] if home and text.startswith(home) else text


class PatchBankStore:
    """Reusable patches that a person or an agent saved, one JSON file each in `root` (default HOME/patches).

    Every id is a strict slug; every file is created with O_CREAT|O_EXCL|O_NOFOLLOW under a random name and renamed
    into place; a symlinked folder or file is refused; only `<slug>.json` regular files inside the folder are read,
    listed or deleted. At most `max_saved` are kept: saving one more removes the least recently saved.
    """

    def __init__(self, root: str | Path | None = None, *, max_saved: int = MAX_SAVED) -> None:
        self._root_arg = Path(root) if root is not None else None
        self.max_saved = max(1, int(max_saved))
        self._lock = threading.RLock()

    @property
    def root(self) -> Path:
        return self._root_arg if self._root_arg is not None else Path(paths.HOME) / "patches"

    # -- the folder and the file paths
    def _folder(self, create: bool) -> Path | None:
        root = self.root
        if os.path.islink(root):
            raise PatchError("the patches folder is a symbolic link; refusing to use it")
        if not root.exists():
            if not create:
                return None
            paths.private_dir(root)
            if os.path.islink(root):
                raise PatchError("the patches folder is a symbolic link; refusing to use it")
        if not root.is_dir():
            raise PatchError("the patches folder is not a folder")
        return root

    def _target(self, root: Path, patch_id: str) -> Path:
        pid = check_patch_id(patch_id)
        target = root / f"{pid}.json"
        if target.parent.resolve() != root.resolve() or target.name != f"{pid}.json":
            raise PatchError("a patch path must stay inside the patches folder")
        return target

    # -- reading
    def _read(self, target: Path) -> dict:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        if os.path.islink(target):
            raise PatchError("refusing a symbolic link in the patches folder")
        try:
            fd = os.open(str(target), flags)
        except FileNotFoundError as exc:
            raise PatchNotFound(f"no saved patch {target.stem!r}") from exc
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise PatchError("refusing a symbolic link in the patches folder") from exc
            raise
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise PatchError("a saved patch must be a regular file")
            if st.st_size > MAX_FILE_BYTES:
                raise PatchError("the saved patch file is too big")
            raw = fh.read(MAX_FILE_BYTES + 1)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise PatchError(f"the saved patch {target.stem!r} is not valid JSON") from exc
        patch = validate_patch(data)
        patch["id"] = target.stem
        return patch

    def load(self, patch_id: str) -> dict:
        with self._lock:
            root = self._folder(create=False)
            if root is None:
                check_patch_id(patch_id)
                raise PatchNotFound(f"no saved patch {patch_id!r}")
            return self._read(self._target(root, patch_id))

    def _entries(self, root: Path) -> list[tuple[str, float]]:
        """(id, modified time) of every `<slug>.json` regular file (never a link) in the folder."""
        out = []
        with os.scandir(root) as it:
            for entry in it:
                m = _FILE_RE.match(entry.name)
                if not m or m.group(1) in WINDOWS_RESERVED or entry.is_symlink():
                    continue
                try:
                    if entry.is_file(follow_symlinks=False):
                        out.append((m.group(1), entry.stat(follow_symlinks=False).st_mtime))
                except OSError:
                    continue
        return out

    def list(self) -> list[dict]:
        """Summaries of the saved patches, by id: [{"id", "name", "engine", "tags", "updated"}]. Unreadable files are
        left out."""
        with self._lock:
            root = self._folder(create=False)
            if root is None:
                return []
            out = []
            for pid, mtime in sorted(self._entries(root)):
                try:
                    p = self._read(root / f"{pid}.json")
                except (PatchError, OSError):
                    continue
                out.append({"id": pid, "name": p["name"], "engine": p["engine"], "tags": p["tags"],
                            "updated": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(mtime))})
            return out

    # -- writing
    def _write_atomic(self, root: Path, target: Path, payload: bytes) -> None:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd, tmp = -1, None
        for _ in range(16):
            cand = root / f".{target.stem}.{secrets.token_hex(6)}.tmp"
            try:
                fd = os.open(str(cand), flags, 0o600)
                tmp = cand
                break
            except FileExistsError:
                continue
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise PatchError("refusing a symbolic link in the patches folder") from exc
                raise
        if fd < 0 or tmp is None:
            raise OSError("could not create a temporary patch file")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            if os.path.islink(target) or os.path.islink(root):
                raise PatchError("refusing a symbolic link in the patches folder")
            os.replace(str(tmp), str(target))
        except BaseException:
            try:
                os.unlink(str(tmp))
            except OSError:
                pass
            raise

    def save(self, patch: dict, *, patch_id: str | None = None, name: str | None = None) -> dict:
        """Save `patch` (validated) as a reusable patch. An explicit `patch_id` must be a safe slug and not a built-in
        id; otherwise the id is made from `name` (or the patch's name). Saving an existing id replaces it.
        Returns {"id", "path", "display_path", "patch", "evicted": [ids removed by the count cap]}."""
        clean = validate_patch(patch)
        if name is not None:
            clean["name"] = _clean_text(name, "name", MAX_NAME_LEN) or clean["name"]
        if patch_id is not None and patch_id != "":
            pid = check_patch_id(patch_id)
            if pid in BUILTIN_PATCHES:
                raise BuiltinPresetError(f"{pid!r} is a built-in patch; save it under another name")
        else:
            pid = slugify(clean["name"])
        clean["id"] = pid
        with self._lock:
            root = self._folder(create=True)
            target = self._target(root, pid)
            if os.path.islink(target):
                raise PatchError("refusing a symbolic link in the patches folder")
            evicted = []
            if not target.exists():
                entries = sorted(self._entries(root), key=lambda e: (e[1], e[0]))
                while len(entries) >= self.max_saved:
                    old, _ = entries.pop(0)
                    try:
                        os.unlink(str(self._target(root, old)))
                        evicted.append(old)
                    except OSError:
                        break
            payload = json.dumps(clean, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if len(payload) > MAX_FILE_BYTES:
                raise PatchError("the patch is too big to save")
            self._write_atomic(root, target, payload)
        return {"id": pid, "path": str(target), "display_path": _short(target), "patch": clean, "evicted": evicted}

    def delete(self, patch_id: str) -> str:
        """Delete a saved patch (never a built-in one, never anything outside the patches folder)."""
        pid = check_patch_id(patch_id)
        if pid in BUILTIN_PATCHES:
            raise BuiltinPresetError(f"{pid!r} is a built-in patch and cannot be deleted")
        with self._lock:
            root = self._folder(create=False)
            if root is None:
                raise PatchNotFound(f"no saved patch {pid!r}")
            target = self._target(root, pid)
            if os.path.islink(target):
                raise PatchError("refusing a symbolic link in the patches folder")
            try:
                st = os.lstat(str(target))
            except FileNotFoundError as exc:
                raise PatchNotFound(f"no saved patch {pid!r}") from exc
            if not stat.S_ISREG(st.st_mode):
                raise PatchError("a saved patch must be a regular file")
            os.unlink(str(target))
        return pid


# ------------------------------------------------------------------------------------------------------- route handlers
_DEFAULT_STORE: PatchBankStore | None = None
_STORE_LOCK = threading.Lock()


def default_store() -> PatchBankStore:
    global _DEFAULT_STORE
    with _STORE_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = PatchBankStore()
        return _DEFAULT_STORE


def _fail(exc: Exception) -> dict:
    if isinstance(exc, PatchError):
        return {"ok": False, "error": str(exc), "status": exc.status}
    return {"ok": False, "error": "the patch bank could not be read or written", "status": 500}


def _body(body: Any) -> dict:
    if not isinstance(body, dict):
        raise PatchError("the request body must be a JSON object")
    _check_shape(body, limit=MAX_BODY_BYTES, what="request")
    return body


def _lookup(patch_id: Any, store: PatchBankStore) -> tuple[dict, bool]:
    pid = check_patch_id(patch_id)
    if pid in BUILTIN_PATCHES:
        return builtin_patch(pid), True
    return store.load(pid), False


def handle_list(store: PatchBankStore | None = None) -> dict:
    """GET: the built-in bank, the saved patches and the schema."""
    store = store or default_store()
    try:
        saved = store.list()
    except (PatchError, OSError) as exc:
        return _fail(exc)
    return {"ok": True, "presets": [copy.deepcopy(p) for p in _BUILTINS], "saved": saved, "schema": describe_schema()}


def handle_get(patch_id: Any, store: PatchBankStore | None = None) -> dict:
    """GET ?id=: one patch, built-in or saved."""
    store = store or default_store()
    try:
        patch, builtin = _lookup(patch_id, store)
    except (PatchError, OSError) as exc:
        return _fail(exc)
    return {"ok": True, "patch": patch, "builtin": builtin, "hypnobass": to_hypnobass_params(patch)}


def handle_tweak(body: Any, store: PatchBankStore | None = None) -> dict:
    """POST {"patch": {...} | "id": "<patch id>", "delta": {...}}: the tweaked patch, the patch before it, and the
    changes (for A/B and undo). Nothing is saved."""
    store = store or default_store()
    try:
        body = _body(body)
        delta = body.get("delta")
        if not isinstance(delta, dict):
            raise PatchError("delta must be an object")
        if isinstance(body.get("patch"), dict):
            base = body["patch"]
        elif body.get("id") is not None or body.get("patch_id") is not None:
            base, _ = _lookup(body.get("id", body.get("patch_id")), store)
        else:
            raise PatchError("give a base patch (patch) or a patch id (id)")
        before = validate_patch(base)
        after, changes = apply_patch_delta(before, delta)
    except (PatchError, OSError) as exc:
        return _fail(exc)
    return {"ok": True, "patch": after, "before": before, "changes": changes, "hypnobass": to_hypnobass_params(after)}


def handle_save(body: Any, store: PatchBankStore | None = None) -> dict:
    """POST {"patch": {...}, "name"?: str, "id"?: slug}: save a reusable patch under HOME/patches."""
    store = store or default_store()
    try:
        body = _body(body)
        patch = body.get("patch")
        if not isinstance(patch, dict):
            raise PatchError("patch must be an object")
        name = body.get("name")
        if name is not None and not isinstance(name, str):
            raise PatchError("name must be a string")
        res = store.save(patch, patch_id=body.get("id"), name=name)
    except (PatchError, OSError) as exc:
        return _fail(exc)
    return {"ok": True, **res}


def handle_delete(body: Any, store: PatchBankStore | None = None) -> dict:
    """POST {"id": slug}: delete a saved patch. Built-in patches are refused (403)."""
    store = store or default_store()
    try:
        body = _body(body)
        deleted = store.delete(body.get("id"))
    except (PatchError, OSError) as exc:
        return _fail(exc)
    return {"ok": True, "deleted": deleted}
