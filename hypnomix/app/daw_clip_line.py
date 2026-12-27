"""What the engine's tools do not tell of a clip or a track: gain lines, fade shapes, the order of a track's effects.

The engine plays a line that was drawn over a clip, and keeps it with the clip when the clip is cut, trimmed, copied or
opened on another computer, but none of its tools tells the line's points, or how the fades are curved. `POST /api/daw/clip-line` has the engine write
the open song's current state to a file of its own beside the song (as the crash autosave does), reads the line there and
removes the file:

    {"region_id": "129"}  ->  {"ok": true, "active": true, "points": [[0, 1.0], [96000, 0.5]],
                                "fade_in": "linear", "fade_out": "constant_power"}

A point is [samples from the clip's start, linear gain]; a fade has the name region_set_fades knows it by. The song and
its saved file are not changed.

`POST /api/daw/track-chain` {"track_id": "137"} answers the order of a track's effects, sends and fader the same way (no
tool tells whether a send stands before or after an effect), and how many sides of the sound reach its pan:

    {"ok": true, "chain": [["plugin", 0], ["send", 0], ["fader", 0], ["plugin", 1]], "sides": 2}

The numbers are the engine's own (pluginIndex, sendIndex).
"""
from __future__ import annotations

import re
import threading
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

ROUTE = "/api/daw/clip-line"
CHAIN_ROUTE = "/api/daw/track-chain"
SUPERCLOCK = 282240000                   # the engine's time unit: ticks a second ("a35280000" is an eighth of a second)
_ID = re.compile(r"[0-9]{1,20}")
_lock = threading.Lock()


# the gain of each fade half way through it, as the engine writes them
FADES = {"linear": 0.5, "constant_power": 0.707, "symmetric": 0.6, "slow": 0.0972, "fast": 0.0316}


def _points(text: str | None) -> list[tuple[int, float]]:
    out = []
    for line in (text or "").splitlines():
        at, _, gain = line.strip().partition(" ")
        if at.startswith("a") and gain:
            out.append((int(at[1:]), float(gain)))
    return out


def _fade(region: ET.Element, tag: str) -> str:
    """The shape of a fade by its gain half way, or "" when it is none that region_set_fades makes."""
    pts = _points(region.findtext(f"{tag}/AutomationList/events"))
    if len(pts) < 2:
        return ""
    half = (pts[0][0] + pts[-1][0]) / 2
    for (t0, g0), (t1, g1) in zip(pts, pts[1:]):
        if t0 <= half <= t1 and t1 > t0:
            gain = g0 + (g1 - g0) * (half - t0) / (t1 - t0)
            name = min(FADES, key=lambda k: abs(FADES[k] - gain))
            return name if abs(FADES[name] - gain) < 0.02 else ""
    return ""


def line_in(session_file: Path, region_id: str) -> dict[str, Any] | None:
    """The gain line of a region in a session file, or None when the file does not hold the region."""
    rate = 48000.0
    found: ET.Element | None = None
    with open(session_file, "rb") as fh:
        for ev, el in ET.iterparse(fh, events=("start", "end")):
            if ev == "start" and el.tag == "Session":
                rate = float(el.get("sample-rate") or 48000)
            elif ev == "end" and el.tag == "Region" and el.get("id") == region_id:
                if found is None or el.find("Envelope") is not None:
                    found = el                       # the file lists the region twice: the one in the playlist carries its line
    if found is None:
        return None
    active = found.get("envelope-active") == "1"
    points = [[round(at * rate / SUPERCLOCK), gain] for at, gain in _points(found.findtext("Envelope/AutomationList/events"))]
    return {"active": active, "points": points if active else [], "fade_in": _fade(found, "FadeIn"), "fade_out": _fade(found, "FadeOut")}


def chain_in(session_file: Path, track_id: str) -> dict[str, Any] | None:
    """What stands in a track, in its order, and how many sides reach its pan; None when the file has no such track."""
    with open(session_file, "rb") as fh:
        for _, el in ET.iterparse(fh):
            if el.tag != "Route" or el.get("id") != track_id:
                continue
            chain: list[list[Any]] = []
            count = {"plugin": 0, "send": 0}
            sides = len([p for io in el.findall("IO") if io.get("direction") == "Input" for p in io.findall("Port") if p.get("type") == "audio"])
            for p in el.findall("Processor"):
                kind = p.get("type") or ""
                if kind == "amp":
                    chain.append(["fader", 0])
                elif kind in ("send", "intsend"):
                    chain.append(["send", count["send"]])
                    count["send"] += 1
                elif p.find("ConfiguredOutput") is not None:
                    chain.append(["plugin", count["plugin"]])
                    count["plugin"] += 1
                    sides = sum(int(c.get("count") or 0) for c in p.findall("ConfiguredOutput/Channels") if c.get("type") == "audio") or sides
            return {"chain": chain, "sides": sides}
    return None


def handle_post(path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]] | None:
    if path == ROUTE:
        return _read(str((body or {}).get("region_id") or ""), "region_id", "clip", line_in)
    if path == CHAIN_ROUTE:
        return _read(str((body or {}).get("track_id") or ""), "track_id", "track", chain_in)
    return None


def _read(ident: str, key: str, what: str, read: Callable[[Path, str], dict[str, Any] | None]) -> tuple[int, dict[str, Any]]:
    if not _ID.fullmatch(ident):
        return 400, {"ok": False, "error": f"{key} must be the number of a {what}"}
    from hypnomix.app import daw as D
    main = Path(str(D.ENGINE.session)) if D.ENGINE.session else None
    if main is not None and main.is_dir():
        main = D.snapshot(main)
    if main is None or not main.parent.is_dir():
        return 409, {"ok": False, "error": "no song is open"}
    copy = main.parent / f".hypnomix-line-{uuid.uuid4().hex[:8]}.ardour"
    with _lock:
        try:
            res = D.autosave_write(main, copy)
            if not res.get("saved"):
                return 409, {"ok": False, "error": "the engine could not be read just now", "reason": res.get("reason")}
            got = read(copy, ident)
        except (OSError, ValueError, ET.ParseError) as e:
            return 409, {"ok": False, "error": str(e)}
        finally:
            for extra in ("", ".bak", ".pending"):
                Path(str(copy) + extra).unlink(missing_ok=True)
    if got is None:
        return 404, {"ok": False, "error": f"that {what} is not in the song"}
    return 200, {"ok": True, **got}
