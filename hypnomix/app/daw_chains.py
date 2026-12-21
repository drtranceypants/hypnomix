"""The FX chain and plug-in preset library: whole effect chains a person can save from a track, use again on another
track, and share as a JSON bundle.

    list_chains()                 the factory starter chains plus every saved user chain
    save_chain(body)              save (or, with an existing user id, update) one chain -> the stored chain
    delete_chain(id)              remove one user chain (factory chains cannot be removed)
    export_chains(ids|None)       a bundle {format, version, chains} of the chosen (or all) user chains
    import_chains(bundle)         add every valid chain of a bundle as a new user chain -> {imported, skipped}
    handle(method, path, body)    the REST routes /api/daw/fx-chains[...] -> (status, body) or None

Each user chain is one small JSON file in <app home>/fx_chains/ (HYPNOMIX_APP_HOME, default ~/Documents/Hypnomix),
written atomically (temporary file, then os.replace). Ids are checked against a strict pattern before they ever
touch a path, so no id can reach outside that folder. Everything a client sends is cleaned and size-capped.

A chain:  {id, name, category, tags, description, builtin, devices: [{name, unique_id, format, bypassed, params}]}
  params: {parameter name: number | bool | short string}. The engine side (loading the chain onto a track) is the
  page's job, through the existing plugin_add_by_unique_id / plugin parameter tools.
"""
import json
import math
import os
import re
import secrets
import threading
import time
from pathlib import Path

from hypnomix.core import atomic

BUNDLE_FORMAT = "hypnomix-fx-chains"
BUNDLE_VERSION = 1
CATEGORIES = ("vocal", "drums", "bass", "keys", "synth", "guitar", "bus", "master", "fx", "other")
KINDS = ("fx_chain", "instrument_rack", "fx_rack")
FORMATS = ("lv2", "vst3", "vst", "au", "clap", "lua", "builtin", "unknown")

MAX_NAME = 80
MAX_DESC = 400
MAX_TAGS = 12
MAX_TAG = 32
MAX_DEVICES = 32
MAX_PARAMS = 256
MAX_PARAM_KEY = 96
MAX_STR_VALUE = 256
MAX_UNIQUE_ID = 512
MAX_CHAIN_BYTES = 256 * 1024          # one stored chain file
MAX_USER_CHAINS = 500
MAX_IMPORT = 100

_ID_RE = re.compile(r"^user-[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_LOCK = threading.Lock()


def chains_dir():
    """<app home>/fx_chains (not created here)."""
    return Path(os.environ.get("HYPNOMIX_APP_HOME", "~/Documents/Hypnomix")).expanduser() / "fx_chains"


# ---------------------------------------------------------------- factory starters
def _dev(name, uid, params, fmt="lv2"):
    return {"name": name, "unique_id": uid, "format": fmt, "bypassed": False, "params": params}


_EQ, _COMP, _REVERB, _DELAY = "urn:ardour:a-eq", "urn:ardour:a-comp#stereo", "urn:ardour:a-reverb", "urn:ardour:a-delay"

FACTORY = (
    {"id": "factory-warm-vocal", "name": "Warm Vocal Chain", "category": "vocal", "tags": ["vocal", "warm", "starter"],
     "description": "Clears low rumble, adds a little body and air, evens out the level with gentle compression, "
                    "and puts the voice in a small, soft room. A good first chain for a lead vocal.",
     "devices": [
         _dev("ACE EQ", _EQ, {"High Pass": 1, "High Pass Frequency": 90.0, "Frequency 2": 220.0, "Gain 2": 1.0,
                             "Frequency 3": 3000.0, "Gain 3": -1.0, "Frequency H": 10000.0, "Gain H": 2.0}),
         _dev("ACE Compressor (stereo)", _COMP, {"Attack": 10.0, "Release": 120.0, "Ratio": 3.0, "Threshold": -18.0,
                                                 "Makeup": 3.0, "Mix": 100.0}),
         _dev("ACE Reverb", _REVERB, {"Blend": 0.15, "Room size": 0.5}),
     ]},
    {"id": "factory-punchy-drum-bus", "name": "Punchy Drum Bus", "category": "drums", "tags": ["drums", "bus", "punch", "starter"],
     "description": "Glues a drum group together: a touch of low-end weight and snap, then parallel-style "
                    "compression with a slower attack so the hits still come through.",
     "devices": [
         _dev("ACE EQ", _EQ, {"High Pass": 1, "High Pass Frequency": 30.0, "Frequency 1": 60.0, "Gain 1": 1.5,
                             "Frequency 2": 400.0, "Gain 2": -1.5, "Frequency 4": 5000.0, "Gain 4": 1.5}),
         _dev("ACE Compressor (stereo)", _COMP, {"Attack": 25.0, "Release": 100.0, "Ratio": 4.0, "Threshold": -16.0,
                                                 "Makeup": 2.5, "Mix": 60.0}),
     ]},
    {"id": "factory-clean-acoustic", "name": "Clean Acoustic Polish", "category": "guitar", "tags": ["acoustic", "guitar", "clean", "starter"],
     "description": "For acoustic guitar or piano: trims boominess, lifts the sparkle, and smooths peaks lightly "
                    "so it sits in the mix without sounding squashed.",
     "devices": [
         _dev("ACE EQ", _EQ, {"High Pass": 1, "High Pass Frequency": 80.0, "Frequency 2": 250.0, "Gain 2": -2.0,
                             "Frequency H": 8000.0, "Gain H": 1.5}),
         _dev("ACE Compressor (stereo)", _COMP, {"Attack": 15.0, "Release": 150.0, "Ratio": 2.0, "Threshold": -20.0,
                                                 "Makeup": 1.5, "Mix": 100.0}),
     ]},
    {"id": "factory-wide-synth-pad", "name": "Wide Synth Pad", "category": "synth", "tags": ["synth", "pad", "wide", "starter"],
     "description": "Makes a pad feel big without crowding the low end: cuts lows, adds a tempo-synced delay "
                    "and a large, washy reverb.",
     "devices": [
         _dev("ACE EQ", _EQ, {"High Pass": 1, "High Pass Frequency": 200.0, "Frequency 3": 2500.0, "Gain 3": -1.0}),
         _dev("ACE Delay", _DELAY, {"Sync BPM": 1, "Divisor": 8, "Dotted": 1, "Dry/Wet": 20.0, "Feedback": 30.0,
                                    "LPF": 6000.0}),
         _dev("ACE Reverb", _REVERB, {"Blend": 0.35, "Room size": 0.8}),
     ]},
    {"id": "factory-tight-sub-bass", "name": "Tight Sub Bass", "category": "bass", "tags": ["bass", "sub", "tight", "starter"],
     "description": "Keeps a bass steady and clean: removes sub-sonic rumble, tames boxy mids, and holds the level "
                    "even with firm compression.",
     "devices": [
         _dev("ACE EQ", _EQ, {"High Pass": 1, "High Pass Frequency": 28.0, "Frequency 1": 55.0, "Gain 1": 1.5,
                             "Frequency 2": 300.0, "Gain 2": -2.0}),
         _dev("ACE Compressor (stereo)", _COMP, {"Attack": 20.0, "Release": 80.0, "Ratio": 4.0, "Threshold": -18.0,
                                                 "Makeup": 2.0, "Mix": 100.0}),
     ]},
    {"id": "factory-gentle-master-glue", "name": "Gentle Master Glue", "category": "master", "tags": ["master", "glue", "gentle", "starter"],
     "description": "A light touch for the main output: a tiny bit of air and about 1-2 dB of slow, gentle "
                    "compression to hold the mix together. Finish with a limiter when you are ready to master.",
     "devices": [
         _dev("ACE EQ", _EQ, {"High Pass": 1, "High Pass Frequency": 25.0, "Frequency H": 12000.0, "Gain H": 0.5}),
         _dev("ACE Compressor (stereo)", _COMP, {"Attack": 30.0, "Release": 200.0, "Ratio": 1.5, "Threshold": -12.0,
                                                 "Makeup": 1.0, "Mix": 100.0}),
     ]},
)
_FACTORY_IDS = frozenset(c["id"] for c in FACTORY)


def _factory():
    return [dict(json.loads(json.dumps(c)), builtin=True) for c in FACTORY]


# ---------------------------------------------------------------- cleaning what a client sends
def _text(v, cap, field, required=False):
    if v is None:
        v = ""
    if not isinstance(v, str):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = str(v)
        else:
            raise ValueError(f"{field} must be text")
    v = re.sub(r"\s+", " ", _CTRL.sub("", v)).strip()[:cap].strip()
    if required and not v:
        raise ValueError(f"give the chain a {field}")
    return v


def _param_value(v, key):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        try:
            finite = math.isfinite(float(v))
        except OverflowError:                              # a whole number too large for any control (JSON allows it)
            finite = False
        if not finite:
            raise ValueError(f"parameter {key!r} is not a finite number")
        return v
    if isinstance(v, str):
        if len(v) > MAX_STR_VALUE:
            raise ValueError(f"parameter {key!r} is too long")
        return _CTRL.sub("", v)
    raise ValueError(f"parameter {key!r} must be a number, true/false or short text")


def _device(d, i):
    if not isinstance(d, dict):
        raise ValueError(f"device {i + 1} is not an object")
    name = _text(d.get("name"), MAX_NAME, "device name", required=True)
    uid = _text(d.get("unique_id") or d.get("uniqueId") or "", MAX_UNIQUE_ID, "unique_id")
    fmt = str(d.get("format") or "").strip().lower()
    if fmt not in FORMATS:
        fmt = "unknown" if (fmt or uid) else "builtin"
    params = d.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError(f"device {i + 1}: params must be an object")
    if len(params) > MAX_PARAMS:
        raise ValueError(f"device {i + 1}: too many parameters (the limit is {MAX_PARAMS})")
    clean = {}
    for k, v in params.items():
        key = _text(k, MAX_PARAM_KEY, "parameter name")
        if key:
            clean[key] = _param_value(v, key)
    return {"name": name, "unique_id": uid, "format": fmt, "bypassed": bool(d.get("bypassed")), "params": clean}


def _clean_macros(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for i, m in enumerate(raw[:16]):
        if not isinstance(m, dict):
            continue
        name = _text(m.get("name") or f"Macro {i + 1}", 40, "macro name")
        lo = float(m.get("min", 0.0)) if isinstance(m.get("min"), (int, float)) and not isinstance(m.get("min"), bool) and math.isfinite(float(m.get("min"))) else 0.0
        hi = float(m.get("max", 1.0)) if isinstance(m.get("max"), (int, float)) and not isinstance(m.get("max"), bool) and math.isfinite(float(m.get("max"))) else 1.0
        dflt = float(m.get("default", lo)) if isinstance(m.get("default"), (int, float)) and not isinstance(m.get("default"), bool) and math.isfinite(float(m.get("default"))) else lo
        out.append({
            "index": int(m.get("index")) if isinstance(m.get("index"), int) and not isinstance(m.get("index"), bool) and 0 <= m["index"] < 16 else i,
            "name": name or f"Macro {i + 1}",
            "target_device": _text(m.get("target_device") or "", MAX_NAME, "target_device"),
            "target_param": _text(m.get("target_param") or "", MAX_PARAM_KEY, "target_param"),
            "min": lo,
            "max": hi,
            "default": dflt,
            "unit": _text(m.get("unit") or "%", 12, "unit"),
        })
    return out


def _clean_audition(raw):
    if not isinstance(raw, list):
        return []
    out = []
    for n in raw[:64]:
        if not isinstance(n, dict):
            continue
        try:
            pitch = int(n.get("pitch", 48))
            beat = float(n.get("beat", 0.0))
            dur = float(n.get("duration", 0.5))
            vel = int(n.get("velocity", 100))
        except (TypeError, ValueError):
            continue
        if not (0 <= pitch <= 127 and math.isfinite(beat) and math.isfinite(dur) and 0.0 <= beat <= 64.0 and 0.01 <= dur <= 16.0):
            continue
        out.append({"pitch": pitch, "beat": round(beat, 4), "duration": round(dur, 4), "velocity": max(1, min(127, vel))})
    return out


def _clean(body):
    if not isinstance(body, dict):
        raise ValueError("a chain must be an object")
    devices = body.get("devices")
    if not isinstance(devices, list) or not devices:
        raise ValueError("a chain needs at least one device")
    if len(devices) > MAX_DEVICES:
        raise ValueError(f"a chain holds at most {MAX_DEVICES} devices")
    cat = str(body.get("category") or "").strip().lower()
    kind = str(body.get("kind") or "").strip().lower()
    tags = []
    raw_tags = body.get("tags") if isinstance(body.get("tags"), list) else []
    for t in raw_tags:
        if isinstance(t, str):
            t = _text(t, MAX_TAG, "tag").lower()
            if t and t not in tags:
                tags.append(t)
        if len(tags) >= MAX_TAGS:
            break
    chain = {
        "name": _text(body.get("name"), MAX_NAME, "name", required=True),
        "category": cat if cat in CATEGORIES else "other",
        "tags": tags,
        "description": _text(body.get("description"), MAX_DESC, "description"),
        "devices": [_device(d, i) for i, d in enumerate(devices)],
    }
    if kind in KINDS and kind != "fx_chain":
        chain["kind"] = kind
    macros = _clean_macros(body.get("macros"))
    if macros:
        chain["macros"] = macros
    audition = _clean_audition(body.get("audition_notes"))
    if audition:
        chain["audition_notes"] = audition
    dj_rack = _text(body.get("dj_mode_rack") or "", 32, "dj_mode_rack").lower()
    if dj_rack in ("entrancer", "dubstep"):
        chain["dj_mode_rack"] = dj_rack
    if len(json.dumps(chain, separators=(",", ":")).encode()) > MAX_CHAIN_BYTES:
        raise ValueError(f"that chain is too large to save (the limit is {MAX_CHAIN_BYTES // 1024} KB)")
    return chain


def _check_id(cid):
    if not isinstance(cid, str) or not _ID_RE.match(cid):
        raise ValueError("that is not a saved chain's id")
    return cid


def _new_id(name):
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-") or "chain"
    return f"user-{slug}-{secrets.token_hex(3)}"


def _path(cid):
    d = chains_dir()
    p = d / f"{_check_id(cid)}.json"
    if p.parent != d:                                      # belt and braces: the pattern already rules this out
        raise ValueError("that is not a saved chain's id")
    return p


# ---------------------------------------------------------------- storage
def _read(p):
    try:
        if p.stat().st_size > MAX_CHAIN_BYTES:
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        cid = _check_id(p.stem)
        chain = _clean(data)
    except (OSError, ValueError, UnicodeDecodeError, RecursionError, OverflowError, TypeError, AttributeError):
        return None                                        # a damaged or foreign file is skipped, never fatal
    saved_at = data.get("saved_at") if isinstance(data, dict) else None
    if isinstance(saved_at, bool) or not isinstance(saved_at, (int, float)) or not -1e15 < saved_at < 1e15:
        saved_at = None                                    # (also NaN: it would not survive the trip to the page)
    chain.update(id=cid, builtin=False, saved_at=saved_at)
    return chain


def _user_chains():
    d = chains_dir()
    try:
        if not d.is_dir():
            return []
        files = sorted(d.glob("user-*.json"))
    except OSError:                                        # the folder cannot be listed: the built-in chains still show
        return []
    out = []
    for p in files:
        c = _read(p)
        if c:
            out.append(c)
    return out


def _write(cid, chain):
    d = chains_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = _path(cid)
    stored = dict(chain, id=cid, saved_at=round(time.time(), 3))
    stored.pop("builtin", None)
    tmp = d / f".{cid}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(stored, fh, indent=1, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        atomic.replace(tmp, p)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    return dict(stored, builtin=False)


# ---------------------------------------------------------------- the library
def list_chains():
    users = sorted(_user_chains(), key=lambda c: c["name"].lower())
    return {"chains": _factory() + users, "categories": list(CATEGORIES)}


def save_chain(body):
    """Save one chain. With the id of an existing user chain it is updated in place; any other id (a factory chain's,
    or one not saved yet) saves a new user chain, so factory chains are never overwritten."""
    if not isinstance(body, dict):
        raise ValueError("a chain must be an object")
    want = body.get("id")
    if want is not None and not isinstance(want, str):
        raise ValueError("a chain id must be text")
    if want not in (None, "") and want not in _FACTORY_IDS:
        _check_id(want)
    chain = _clean(body)
    with _LOCK:
        if want and want not in _FACTORY_IDS and _path(want).is_file():
            cid = want
        else:
            d = chains_dir()
            if d.is_dir() and sum(1 for _ in d.glob("user-*.json")) >= MAX_USER_CHAINS:
                raise ValueError(f"the library is full ({MAX_USER_CHAINS} chains): delete some first")
            cid = _new_id(chain["name"])
            while _path(cid).exists():
                cid = _new_id(chain["name"])
        return _write(cid, chain)


def delete_chain(cid):
    if cid in _FACTORY_IDS:
        raise ValueError("factory chains cannot be deleted")
    p = _path(cid)
    with _LOCK:
        try:
            p.unlink()
        except FileNotFoundError:
            raise KeyError(cid) from None
    return {"deleted": cid}


def export_chains(ids=None):
    """A shareable bundle of the chosen user chains (all of them when ids is None or empty). Factory ids may be named
    too: they are exported like any chain."""
    users = {c["id"]: c for c in _user_chains()}
    if ids:
        if not isinstance(ids, list):
            raise ValueError("ids must be a list")
        fac = {c["id"]: c for c in _factory()}
        picked = []
        for i in ids[:MAX_IMPORT * 5]:
            if not isinstance(i, str):                     # a number or an object in the list: not an id (was a 500)
                continue
            c = users.get(i) or fac.get(i)
            if c:
                picked.append(c)
    else:
        picked = sorted(users.values(), key=lambda c: c["name"].lower())
    chains = []
    for c in picked:
        entry = {k: c[k] for k in ("id", "name", "category", "tags", "description", "devices")}
        for opt in ("kind", "macros", "audition_notes", "dj_mode_rack"):
            if opt in c:
                entry[opt] = c[opt]
        chains.append(entry)
    return {"format": BUNDLE_FORMAT, "version": BUNDLE_VERSION, "exported_at": round(time.time(), 3), "chains": chains}


def import_chains(bundle):
    """Add each valid chain of a bundle as a NEW user chain (never overwrites) -> {imported, skipped, chains, errors}."""
    if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
        raise ValueError("that is not a HypnoMix FX chain bundle")
    try:
        version = int(bundle.get("version") or BUNDLE_VERSION)
    except (TypeError, ValueError, OverflowError):         # OverflowError: a version of 1e999 (JSON reads it as inf)
        raise ValueError("that bundle's version cannot be read") from None
    if version > BUNDLE_VERSION:
        raise ValueError("that bundle was made by a newer HypnoMix: update to import it")
    chains = bundle.get("chains")
    if not isinstance(chains, list):
        raise ValueError("that bundle has no chains")
    if len(chains) > MAX_IMPORT:
        raise ValueError(f"a bundle can hold at most {MAX_IMPORT} chains")
    done, errors = [], []
    for i, c in enumerate(chains):
        try:
            if not isinstance(c, dict):
                raise ValueError("not a chain")
            done.append(save_chain({k: v for k, v in c.items() if k != "id"}))
        except ValueError as e:
            errors.append({"index": i, "error": str(e)})
    return {"imported": len(done), "skipped": len(errors), "chains": done, "errors": errors[:20]}


# ---------------------------------------------------------------- REST
ROOT = "/api/daw/fx-chains"


def handle(method, path, body):
    """The routes (the server checks the page's token first):
        GET    /api/daw/fx-chains             -> {chains, categories}
        POST   /api/daw/fx-chains             {name, category, tags, description, devices[, id]} -> {ok, chain}
        DELETE /api/daw/fx-chains/<id>        -> {ok, deleted}
        POST   /api/daw/fx-chains/export      {ids?} -> {ok, bundle}
        POST   /api/daw/fx-chains/import      {bundle} (or the bundle itself) -> {ok, imported, skipped, ...}
    -> (status, body), or None for a path that is not one of these."""
    m = str(method or "").upper()
    if path != ROOT and not path.startswith(ROOT + "/"):
        return None
    body = body if isinstance(body, dict) else {}
    try:
        if m == "GET" and path == ROOT:
            return 200, list_chains()
        if m == "POST" and path == ROOT:
            return 200, {"ok": True, "chain": save_chain(body)}
        if m == "POST" and path == ROOT + "/export":
            return 200, {"ok": True, "bundle": export_chains(body.get("ids"))}
        if m == "POST" and path == ROOT + "/import":
            bundle = body.get("bundle") if isinstance(body.get("bundle"), dict) else body
            return 200, dict(import_chains(bundle), ok=True)
        if m == "DELETE" and path.startswith(ROOT + "/"):
            cid = path[len(ROOT) + 1:]
            return 200, dict(delete_chain(cid), ok=True)
    except KeyError:
        return 404, {"error": "no saved chain has that id"}
    except ValueError as e:
        return 400, {"error": str(e)}
    except OSError as e:
        return 500, {"error": f"the chain library could not be written ({e.strerror or e})"}
    return 404, {"error": "not found"}
