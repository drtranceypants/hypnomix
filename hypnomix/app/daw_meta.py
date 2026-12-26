"""DAW mode: what the engine's MCP tools do not report yet, read from the session file the engine has open.

The engine's tools give the tempo (session_get_info) but not the time signature or the track colours. The saved
`.ardour` file has them: the time signature (the TempoMap's first Meter) and each route's colour (PresentationInfo
`color`, RGBA; 0 = none chosen).
It is the *saved* state: a colour set since the last save is known to the page that set it, not to this file.
Read only; cached by the file's modification time.

The engine keeps no colour for a clip. HypnoDAW keeps those itself, in a small file in the song's folder
(COLOURS_FILE), so that they are there on another computer and in another browser.
"""
import json
import math
import re
import threading
import xml.etree.ElementTree as ET
from pathlib import Path

COLOURS_FILE = ".hypnomix-clip-colors.json"        # {clip (region) id: "#rrggbb"}
_COLOURS_MAX = 20000
_COLOURS_LOCK = threading.Lock()

_CACHE = {}
_CACHE_MAX = 32                                    # sessions remembered: one is open at a time


def _colour(v):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    if n == 0:
        return None
    return "#%06x" % ((n >> 8) & 0xFFFFFF)          # Ardour stores 0xRRGGBBAA


def read(path):
    """{tempo, meter: [beats, note], colors: {route id: '#rrggbb'}, saved: mtime}"""
    p = Path(str(path)).expanduser()
    if p.is_dir():
        snaps = sorted(p.glob("*.ardour"))
        p = next((s for s in snaps if s.stem == p.name), snaps[0] if snaps else p)
    if not p.is_file():
        raise ValueError(f"no session file at {p}")
    mt = p.stat().st_mtime
    hit = _CACHE.get(str(p))
    if hit and hit[0] == mt:
        return dict(hit[1], colors=dict(hit[1]["colors"]))    # a copy: the cached answer is shared between requests
    root = ET.parse(p).getroot()
    out = {"session": str(p), "saved": mt, "tempo": None, "meter": None, "colors": {}}
    t = root.find(".//TempoMap//Tempo")
    if t is not None:
        try:
            bpm = float(t.get("npm") or t.get("note-types-per-minute") or 0)
            out["tempo"] = bpm if math.isfinite(bpm) and bpm > 0 else None    # "inf"/"nan" would break the page's JSON
        except ValueError:
            pass
    m = root.find(".//TempoMap//Meter")
    if m is not None:
        try:
            beats, note = int(float(m.get("divisions-per-bar"))), int(float(m.get("note-value")))
            if 1 <= beats <= 64 and 1 <= note <= 64:          # 0 or a negative from a damaged file: no meter
                out["meter"] = [beats, note]
        except (TypeError, ValueError, OverflowError):     # OverflowError: "inf" in a damaged file
            pass
    for r in root.iter("Route"):
        pi = r.find("PresentationInfo")
        c = _colour(pi.get("color")) if pi is not None else None
        if c and r.get("id"):
            out["colors"][r.get("id")] = c
    if len(_CACHE) >= _CACHE_MAX and str(p) not in _CACHE:
        _CACHE.clear()
    _CACHE[str(p)] = (mt, out)
    return dict(out, colors=dict(out["colors"]))


def _folder(path):
    p = Path(str(path)).expanduser()
    return p.parent if p.is_file() or p.suffix.lower() == ".ardour" else p


def _clean_colours(d, none_too=False):
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else ()):
        if not re.fullmatch(r"[0-9]{1,20}", str(k)):
            continue
        if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            out[str(k)] = v.lower()
        elif v is None and none_too:
            out[str(k)] = None
    return out


def clip_colours(path):
    """The colours chosen for clips of this song: {region id: '#rrggbb'}; {} when there are none."""
    try:
        return _clean_colours(json.loads((_folder(path) / COLOURS_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def set_clip_colours(path, changes):
    """Keep these colours with the song; None takes one away. Raises OSError when the folder can't be written."""
    from hypnomix.core import atomic
    changes, folder = _clean_colours(changes, none_too=True), _folder(path)
    with _COLOURS_LOCK:
        have = clip_colours(path)
        now = {k: v for k, v in dict(have, **changes).items() if v}
        if len(now) > _COLOURS_MAX:
            raise ValueError("too many clip colours")
        if now != have:
            atomic.write_json(folder / COLOURS_FILE, now, indent=0, sort_keys=True)
        return now


def forget_unsaved_clip_colours(path):
    """When a song is opened: drop the colours of clips that no saved version of it has. The engine gives the ids of clips
    that were never saved to other clips later, and those must not take over a colour."""
    from hypnomix.core import atomic
    folder = _folder(path)
    with _COLOURS_LOCK:
        have = clip_colours(path)
        if not have:
            return
        ids = set()
        try:
            for f in [*folder.glob("*.ardour"), *folder.glob("*.pending")]:
                ids.update(re.findall(r'<Region [^>]*?\bid="([0-9]+)"', f.read_text(encoding="utf-8", errors="replace")))
            if ids and set(have) - ids:
                atomic.write_json(folder / COLOURS_FILE, {k: v for k, v in have.items() if k in ids}, indent=0, sort_keys=True)
        except OSError:
            pass
