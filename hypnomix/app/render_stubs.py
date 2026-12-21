"""Plug-ins that did nothing in a headless render: loaded as a bypassed stub, and the sampler filter that is Off.

The headless engine keeps a blocklist of plug-ins that hung or crashed it, and its watchdog bypasses a plug-in that
stalls. A plug-in on that list is left out of a session the engine opens (an empty placeholder takes its place), so
every move on it is skipped without a sound. On
2026-12-20 ACE EQ and a mastering plug-in loaded that way in every headless render and nobody noticed for hours. This module asks
the engine which plug-ins are stubs, keeps the ones on the render path (a track that is not muted, a bus, the master),
and writes one plain sentence naming each one. A render that could not ask says so: it never quietly skips the check.

Every function takes `call(tool, args) -> dict` (raising on an engine error), so tests drive it with fake answers.
"""
from __future__ import annotations

import re
from typing import Any, Callable

Call = Callable[[str, dict], Any]

_HANG_RE = re.compile(r"hung|hang|watchdog|stall", re.I)
_CRASH_RE = re.compile(r"crash", re.I)
_SAMPLER_RE = re.compile(r"sampler", re.I)


def _s(v: Any) -> str:
    return str(v).strip() if v is not None else ""


def _entries(res: Any, *keys: str) -> list[dict]:
    """The list an engine answer holds under the first of `keys` (or the answer itself when it is a list)."""
    if isinstance(res, list):
        return [x for x in res if isinstance(x, dict)]
    if isinstance(res, dict):
        for k in keys:
            v = res.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _why(reason: Any, bypassed: bool) -> str:
    r = _s(reason)
    if _HANG_RE.search(r):
        return "it hung the audio thread earlier"
    if _CRASH_RE.search(r):
        return "it crashed the engine during an earlier load"
    if bypassed:
        return "the engine's watchdog switched it off"
    return "it is on the engine's blocklist"


def stub_catalog(call: Call) -> dict[str, Any]:
    """{"stubs": [{id, name, reason, why}], "error": str|None}: every plug-in the engine holds off (blocklist plus the
    watchdog's bypassed list). An engine without the tools, or one that fails, gives error text and no stubs."""
    stubs: list[dict] = []
    errors: list[str] = []
    asked = 0
    try:
        bl = call("plugin_blocklist", {"action": "list"})
        asked += 1
        for e in _entries(bl, "entries", "blocklist", "plugins"):
            stubs.append({"id": _s(e.get("id")), "name": _s(e.get("name")), "reason": _s(e.get("reason")),
                          "why": _why(e.get("reason"), False)})
    except Exception as exc:  # noqa: BLE001 - any failure means "could not check", said out loud
        errors.append(f"plugin_blocklist: {exc}")
    try:
        st = call("plugin_scan_status", {})
        asked += 1
        for e in _entries(st, "bypassed"):
            stubs.append({"id": _s(e.get("id")), "name": _s(e.get("name")), "reason": _s(e.get("reason")),
                          "why": _why(e.get("reason"), True)})
    except Exception as exc:  # noqa: BLE001
        errors.append(f"plugin_scan_status: {exc}")
    return {"stubs": stubs, "error": ("; ".join(errors) if errors and not asked else None),
            "partial": "; ".join(errors) if errors and asked else None}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _matches(stub: dict, plugin: dict) -> bool:
    uid = _s(plugin.get("uniqueId") or plugin.get("unique_id") or plugin.get("id"))
    sid = _s(stub.get("id"))
    if sid and uid and (sid == uid or sid.endswith(uid) or uid.endswith(sid)):
        return True
    pn = _norm(_s(plugin.get("displayName") or plugin.get("name")))
    sn = _norm(_s(stub.get("name")))
    if sn and pn and sn == pn:
        return True
    # an id such as "vst3:ACE EQ" names the plug-in after its last colon
    tail = _norm(sid.split(":")[-1]) if sid else ""
    return bool(tail and pn and tail == pn)


def _is_master(t: dict) -> bool:
    return bool(t.get("isMaster")) or _s(t.get("name")).lower() in ("master", "main")


def on_render_path(call: Call) -> dict[str, Any]:
    """{"rows": [{track, plugin, plugin_info, is_master}], "error": str|None, "lists_missing": bool}: every plug-in on a
    track that is heard (not muted; with a solo on, only soloed tracks, buses and the master). The engine does not say
    which output a track feeds, so a track is taken to reach the master unless it is muted.

    A plug-in the engine refused when it opened the session (blocklisted or not installed) is not in "plugins": the
    engine keeps a placeholder that does nothing. Engines after 0.6.1 list those as "missingPlugins"; they come back as
    rows whose plugin has "missing": True. "lists_missing" says whether the engine reported that list at all."""
    try:
        tl = _entries(call("tracks_list", {"includeHidden": True}), "tracks")
    except Exception as exc:  # noqa: BLE001
        return {"rows": [], "error": f"tracks_list: {exc}", "lists_missing": False}
    infos: list[tuple[dict, dict]] = []
    for t in tl:
        tid = _s(t.get("id") or t.get("trackId"))
        if not tid:
            continue
        try:
            ti = call("track_get_info", {"id": tid}) or {}
        except Exception as exc:  # noqa: BLE001
            return {"rows": [], "error": f"track_get_info {tid}: {exc}", "lists_missing": False}
        infos.append((t, ti if isinstance(ti, dict) else {}))
    soloing = any(bool(ti.get("solo") or t.get("solo")) for t, ti in infos)
    lists_missing = any(isinstance(ti.get("missingPlugins"), list) for _t, ti in infos)
    rows: list[dict] = []
    for t, ti in infos:
        master = _is_master(t) or _is_master(ti)
        bus = bool(t.get("isBus") or ti.get("isBus") or "bus" in _s(t.get("routeType") or t.get("type")).lower())
        muted = bool(ti.get("mute") or ti.get("muted") or t.get("mute") or t.get("muted"))
        if muted and not master:
            continue
        if soloing and not (master or bus or ti.get("solo") or t.get("solo")):
            continue
        name = _s(ti.get("name") or t.get("name")) or f"track {_s(t.get('id') or t.get('trackId'))}"
        for pl in ti.get("plugins") or t.get("plugins") or []:
            if isinstance(pl, dict):
                rows.append({"track": name, "track_id": _s(t.get("id") or t.get("trackId")), "plugin": pl,
                             "is_master": master})
        for mp in ti.get("missingPlugins") or []:
            if isinstance(mp, dict):
                rows.append({"track": name, "track_id": _s(t.get("id") or t.get("trackId")),
                             "plugin": dict(mp, missing=True), "is_master": master})
    return {"rows": rows, "error": None, "lists_missing": lists_missing}


def _with_unique_id(call: Call, row: dict, cache: dict, errors: list[str]) -> dict:
    """The plug-in entry with its uniqueId. track_get_info does not list it (engine 0.6.1), and a blocklist entry is only
    an id ("urn:ardour:a-eq"), so it is read from plugin_get_description: {"plugin": {"uniqueId": ...}, ...}."""
    pl = row["plugin"]
    if _s(pl.get("uniqueId") or pl.get("unique_id")):
        return pl
    key = (row["track_id"], pl.get("index"))
    if key not in cache:
        cache[key] = ""
        try:
            d = call("plugin_get_description", {"id": row["track_id"], "pluginIndex": pl.get("index", 0)}) or {}
            if isinstance(d, dict):
                cache[key] = _s((d.get("plugin") or {}).get("uniqueId") or d.get("uniqueId"))
        except Exception as exc:  # noqa: BLE001 - this plug-in is then matched by name only, and the report says so
            errors.append(f"plugin_get_description {row['track']}: {exc}")
    return dict(pl, uniqueId=cache[key]) if cache[key] else pl


def check_render_stubs(call: Call) -> dict[str, Any]:
    """Ask the engine which plug-ins are stubs and keep the ones on the render path.

    -> {"checked": bool, "stubs": [{"name", "track", "why", "id"}], "message": str, "error": str|None}
    `message` is "" when nothing was found, the warning when something was, and the could-not-check line when the
    engine could not be asked."""
    cat = stub_catalog(call)
    if cat["error"]:
        return {"checked": False, "stubs": [], "error": cat["error"], "message": could_not_check_text(cat["error"])}
    # always walk the tracks: a plug-in that is simply not installed leaves a placeholder with no blocklist entry
    path = on_render_path(call)
    if path["error"]:
        return {"checked": False, "stubs": [], "error": path["error"], "message": could_not_check_text(path["error"])}
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()
    uid_cache: dict = {}
    desc_errors: list[str] = []
    matched_ids: set = set()
    for row in path["rows"]:
        pl = _with_unique_id(call, row, uid_cache, desc_errors)
        hit = next((s for s in cat["stubs"] if _matches(s, pl)), None)
        missing = bool(pl.get("missing"))
        flagged = missing or bool(pl.get("stub") or pl.get("isStub") or pl.get("loadedAsStub"))
        if not hit and not flagged:
            continue
        name = _s(pl.get("displayName") or pl.get("name")) or (hit or {}).get("name") or "a plug-in"
        key = (row["track"], name)
        if key in seen:
            continue
        seen.add(key)
        if hit:
            why = hit["why"]
        elif missing and _s(pl.get("reason")):
            why = _why(pl.get("reason"), False)
        elif missing:
            why = "it is not installed or did not load, so the engine kept an empty placeholder"
        else:
            why = "the engine loaded it switched off"
        found.append({"name": name, "track": "Master" if row["is_master"] else row["track"], "why": why,
                      "id": (hit or {}).get("id") or _s(pl.get("uniqueId"))})
        if hit:
            matched_ids.add(hit.get("id"))
    message = stub_warning_text(found)
    partial = "; ".join(x for x in [cat.get("partial")] + list(dict.fromkeys(desc_errors))[:3] if x) or None
    if partial:
        message = (message + " " if message else "") + f"Only part of the plug-in check could be made ({partial})."
    # Engine 0.6.1 and older drop a blocklisted plug-in from a reopened session without listing it anywhere, so a
    # blocklist entry that matched nothing may still be a plug-in this session lost. Say so instead of passing quietly.
    unseen = [s for s in cat["stubs"] if s.get("id") not in matched_ids]
    if unseen and not path.get("lists_missing"):
        n = len({s.get("id") for s in unseen})
        message = (message + " " if message else "") + (
            f"This engine version cannot list plug-ins it left out when it opened the session. Its blocklist holds {n} "
            f"plug-in{'s' if n != 1 else ''}; if this session uses {'any of them' if n != 1 else 'it'}, "
            f"{'they' if n != 1 else 'it'} did nothing in this render. Update the HypnoMix Studio engine for a full check.")
    return {"checked": True, "stubs": found, "error": partial, "message": message,
            "unverified": sorted({_s(s.get("id")) for s in unseen}) if not path.get("lists_missing") else []}


def stub_warning_text(stubs: list[dict]) -> str:
    """The plain, prominent warning for a render report ("" when there is none)."""
    if not stubs:
        return ""
    parts = [f"{s['name']} on {s['track']} ({s['why']})" for s in stubs]
    n = len(stubs)
    return (f"WARNING: {n} plug-in{'s' if n != 1 else ''} did nothing in this render (loaded switched off): "
            + ", ".join(parts) + ". Every move on "
            + ("them" if n != 1 else "it") + " was skipped, so this render does not sound as the session does.")


def could_not_check_text(error: Any) -> str:
    return ("Could not check whether any plug-in loaded switched off in this render "
            f"({_s(error) or 'the engine did not answer'}). A plug-in the engine holds off would have done nothing.")


def render_report_lines(result: dict | None) -> list[str]:
    """The lines to put in a render's report or job log: the warning, or the could-not-check note, else none."""
    if not isinstance(result, dict):
        return []
    return [result["message"]] if result.get("message") else []


def stub_names(result: dict | None) -> list[str]:
    """"ACE EQ on Vocal Bus" per stub: the context the Release Gate and the Remix self-check take."""
    if not isinstance(result, dict):
        return []
    return [f"{s['name']} on {s['track']}" for s in result.get("stubs") or []]


# --- a sampler whose filter is Off while its cutoff is automated ------------------------------------------------------

def _label_key(p: dict) -> str:
    return re.sub(r"[^a-z0-9]+", " ", _s(p.get("label") or p.get("name") or p.get("symbol")).lower()).strip()


def sampler_filter_warnings(call: Call) -> dict[str, Any]:
    """{"checked": bool, "warnings": [str], "error": str|None}: a sampler (hx-sampler) whose filter_type is 0 (Off:
    1 LP12, 2 LP24, 3 BP12, 4 HP12, 5 Notch) while its cutoff has automation, which then does nothing."""
    try:
        tl = _entries(call("tracks_list", {"includeHidden": True}), "tracks")
    except Exception as exc:  # noqa: BLE001
        return {"checked": False, "warnings": [], "error": f"tracks_list: {exc}"}
    warnings: list[str] = []
    for t in tl:
        tid = _s(t.get("id") or t.get("trackId"))
        if not tid:
            continue
        try:
            ti = call("track_get_info", {"id": tid}) or {}
            samplers = [pl for pl in (ti.get("plugins") or []) if isinstance(pl, dict)
                        and _SAMPLER_RE.search(_s(pl.get("uniqueId")) + " " + _s(pl.get("displayName") or pl.get("name")))]
            if not samplers:
                continue
            auto = None
            for pl in samplers:
                pix = pl.get("index", 0)
                desc = call("plugin_get_description", {"id": tid, "pluginIndex": pix}) or {}
                params = [p for p in (desc.get("parameters") or []) if isinstance(p, dict)]
                ftype = next((p for p in params if _label_key(p) == "filter type"), None)
                cutoff = next((p for p in params if _label_key(p) in ("filter cutoff", "cutoff")), None)
                if ftype is None or cutoff is None:
                    continue
                try:
                    cur = float(ftype.get("currentValue"))
                except (TypeError, ValueError):
                    continue
                if cur != 0:
                    continue
                if auto is None:
                    auto = call("automation_list", {"track_id": tid}) or {}
                proc = _s(pl.get("processorId") or pl.get("processor_id") or desc.get("processorId")
                          or (desc.get("plugin") or {}).get("processorId"))
                cidx = _s(cutoff.get("index"))
                for c in _entries(auto, "controls"):
                    if c.get("pluginIndex") is not None and c.get("parameterIndex") is not None:
                        # automation_list names the plug-in by its index on the track: another plug-in's parameter
                        # with the same number is not this sampler's cutoff
                        if _s(c.get("pluginIndex")) != _s(pix) or _s(c.get("parameterIndex")) != cidx:
                            continue
                    else:
                        m = re.fullmatch(r"plugin:([^:]+):(\d+)", _s(c.get("control")))
                        if not m or m.group(2) != cidx or (proc and m.group(1) != proc):
                            continue
                    try:
                        n_points = int(c.get("points") or 0)
                    except (TypeError, ValueError):
                        n_points = 0
                    if n_points > 0 and _s(c.get("state")).lower() in ("play", "touch", "latch", "write"):
                        name = _s(ti.get("name") or t.get("name")) or tid
                        warnings.append(
                            f"The sampler on {name} has its filter switched Off, so the cutoff automation on it does "
                            "nothing in this render. Choose a filter type (LP12, LP24, BP12, HP12 or Notch) to hear it.")
        except Exception as exc:  # noqa: BLE001
            return {"checked": False, "warnings": warnings, "error": f"{tid}: {exc}"}
    return {"checked": True, "warnings": warnings, "error": None}
