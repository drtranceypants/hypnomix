"""The gain line of a clip, read from the engine.

The engine plays a line that was drawn over a clip, and keeps it with the clip when the clip is cut, trimmed, copied or
opened on another computer, but none of its tools tells the line's points. `POST /api/daw/clip-line` has the engine write
the open song's current state to a file of its own beside the song (as the crash autosave does), reads the line there and
removes the file:

    {"region_id": "129"}  ->  {"ok": true, "active": true, "points": [[0, 1.0], [96000, 0.5]]}

A point is [samples from the clip's start, linear gain]. The song and its saved file are not changed.
"""
from __future__ import annotations

import re
import threading
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROUTE = "/api/daw/clip-line"
SUPERCLOCK = 282240000                   # the engine's time unit: ticks a second ("a35280000" is an eighth of a second)
_ID = re.compile(r"[0-9]{1,20}")
_lock = threading.Lock()


def line_in(session_file: Path, region_id: str) -> dict[str, Any] | None:
    """The gain line of a region in a session file, or None when the file does not hold the region."""
    rate = 48000.0
    found: ET.Element | None = None
    for ev, el in ET.iterparse(str(session_file), events=("start", "end")):
        if ev == "start" and el.tag == "Session":
            rate = float(el.get("sample-rate") or 48000)
        elif ev == "end" and el.tag == "Region" and el.get("id") == region_id:
            if found is None or el.find("Envelope") is not None:
                found = el                       # the file lists the region twice: the one in the playlist carries its line
    if found is None:
        return None
    active = found.get("envelope-active") == "1"
    points: list[list[float]] = []
    for line in (found.findtext("Envelope/AutomationList/events") or "").splitlines():
        at, _, gain = line.strip().partition(" ")
        if at.startswith("a") and gain:
            points.append([round(int(at[1:]) * rate / SUPERCLOCK), float(gain)])
    return {"active": active, "points": points if active else []}


def handle_post(path: str, body: dict[str, Any] | None) -> tuple[int, dict[str, Any]] | None:
    if path != ROUTE:
        return None
    region = str((body or {}).get("region_id") or "")
    if not _ID.fullmatch(region):
        return 400, {"ok": False, "error": "region_id must be the number of a clip"}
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
            got = line_in(copy, region)
        except (OSError, ValueError, ET.ParseError) as e:
            return 409, {"ok": False, "error": str(e)}
        finally:
            for extra in ("", ".bak", ".pending"):
                Path(str(copy) + extra).unlink(missing_ok=True)
    if got is None:
        return 404, {"ok": False, "error": "that clip is not in the song"}
    return 200, {"ok": True, **got}
