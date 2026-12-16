"""Quick Mix & Master: the HypnoMix plug-ins worth adding to each track and to Main, each one a tick the person can
clear before Apply puts the rest into the open HypnoMix Studio session (hypnomix/app/dawreview.py serves these routes).

  recommendations(srv, d, source)   -> {tracks: [{track, engine_track, role, plugins: [{id, name, why, settings,
                                       checked}]}], master: {...same...} | None, count, applied}
  save_unchecked(d, items)          the ticks that were cleared, kept in the scan folder (recs-state.json) so a
                                    reload or a rescan of the same scan folder shows them as the person left them
  apply(srv, body)                  adds the ticked plug-ins to the running session: a snapshot first, then each
                                    plug-in before the fader (EQ, then compressor, then de-esser; on Main EQ, compressor,
                                    then the limiter last), at gentle settings; the steps that undo it are kept
                                    (recs-applied.json) so one click takes all of them away again
  undo(srv, body)                   removes what the last Apply added

Only HypnoMix's own plug-ins and the ones HypnoMix Studio ships with are offered: the advice comes from
hypnomix/session/plugrecs.py (what each track's role and the scan call for, minus what a switched-on device on the
track already does), and each open job is answered with the in-house plug-in that does it. Nothing here touches the
person's own plug-ins, and a plug-in already on the track is never added a second time.
"""
import re
import time
from pathlib import Path

STATE_FILE = "recs-state.json"            # {"unchecked": [{"track": ..., "id": ...}]}
APPLIED_FILE = "recs-applied.json"        # what the last Apply added, with the steps that undo it

# job -> the in-house plug-in that answers it. `pid` is the id the engine adds it by; `match` finds one already on a
# track; `values` are the gentle starting settings by control label (a control this engine lacks is simply skipped).
CATALOGUE = {
    "eq": dict(id="studio-eq", name="Studio EQ", pid="lv2:urn:ardour:a-eq", match=("ace eq", "a-eq", "hypnomix eq", "eq8"),
               what="a 4-band EQ"),
    "compressor": dict(id="studio-compressor", name="Studio Compressor", pid="lv2:urn:ardour:a-comp#stereo",
                       match=("ace compressor", "a-comp", "hypnomix compressor"), what="a compressor"),
    "deess": dict(id="hypnomix-deesser", name="HypnoMix De-esser", pid="lv2:urn:hypnomix:deess",
                  match=("hypnomix de-ess", "hypnomix deess", "hx-deess", "urn:hypnomix:deess"), what="a de-esser"),
    "limiter": dict(id="hypnomix-limiter", name="HypnoMix Limiter", pid="lv2:urn:hypnomix:limiter",
                    match=("hypnomix limiter", "hx-limiter", "urn:hypnomix:limiter"), what="a limiter"),
    "saturator": dict(id="hypnomix-saturator", name="HypnoMix Saturator", pid="lv2:urn:hypnomix:saturator",
                      match=("hypnomix saturator", "hx-saturator", "urn:hypnomix:saturator"), what="a saturator"),
    "utility": dict(id="hypnomix-utility", name="HypnoMix Utility", pid="lv2:urn:hypnomix:utility",
                    match=("hypnomix utility", "hx-utility", "urn:hypnomix:utility"), what="a utility"),
}
# What the engine ships was checked in its LV2 sources (hx-saturator, hx-utility, hx-deess, hx-limiter, hx-multiband,
# hx-filter, hx-chorus, hx-reverb, ...). There is no insertable de-hiss, smooth or Entrancer there (those are tools or
# a Live device), so a hiss finding stays advice in the report and is not offered as a ticked plug-in.
ORDER = ("eq", "saturator", "compressor", "deess", "utility", "limiter")          # the signal flow: tone, level, S sounds, then the ceiling
VOCAL = ("lead vocal", "harmony")
JOB_WHY = {
    "eq": "A gentle EQ is there to shape the tone; it starts flat, so nothing changes until you move it.",
    "compressor": "A light compressor evens out the level.",
    "deess": "A de-esser softens harsh S sounds.",
    "limiter": "A limiter keeps the loudest peaks under the ceiling.",
    "saturator": "The scan found this thin or dull: a touch of soft saturation adds warmth and body.",
    "utility": "The scan found a stereo or phase problem: this keeps the lows centred and checks the width.",
}
# Findings that call for a plug-in the shared plan does not name: (job, pattern over the finding's text)
EXTRA_NEEDS = [
    ("saturator", re.compile(r"\b(thin|dull|lifeless|lacks? (warmth|body|air)|no (warmth|body))\b", re.I)),
    ("utility", re.compile(r"phase|mono compat|wide bass|bass .{0,12}(wide|stereo)|too wide", re.I)),
]
MAIN_NAMES = {"", "main", "master", "mix", "main out", "master out"}


def gentle_values(job, role):
    """The starting settings of one plug-in, by control label: small moves only."""
    if job == "eq":
        return {"High Pass": 1.0, "High Pass Frequency": 80.0} if role in VOCAL else {}
    if job == "compressor":
        if role == "master":
            return {"Ratio": 1.5, "Threshold": -14.0, "Attack": 30.0, "Release": 200.0}
        return {"Ratio": 2.0, "Threshold": -18.0, "Attack": 15.0, "Release": 120.0}
    if job == "deess":
        return {"Frequency": 6500.0, "Range": 6.0}
    if job == "limiter":
        return {"Ceiling": -1.0, "True Peak": 1.0}
    if job == "saturator":
        return {"Drive": 3.0, "Curve": 0.0, "Mix": 35.0}       # the soft-sine curve is the gentlest
    if job == "utility":
        return {"Bass Mono": 1.0, "Bass Mono Frequency": 120.0}
    return {}


def settings_text(job, role):
    return {
        "eq": "starts flat" + (", with a gentle low cut at 80 Hz" if role in VOCAL else ""),
        "compressor": "ratio 1.5:1, glue" if role == "master" else "ratio 2:1, slow and light",
        "deess": "6.5 kHz, up to 6 dB",
        "limiter": "ceiling -1 dB, true peak on",
        "saturator": "soft curve, 3 dB drive, 35% mix",
        "utility": "bass kept centred below 120 Hz",
    }.get(job, "")


def _one_line(why, n=150):
    s = re.sub(r"\s+", " ", str(why or "")).strip()
    if len(s) <= n:
        return s
    cut = s[:n].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


def _device_has(devices, entry):
    keys = entry["match"]
    return any(any(k in str(n).lower() for k in keys) for n in devices)


def _norm_unchecked(items):
    out, seen = [], set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        t, i = it.get("track"), it.get("id")
        if isinstance(t, str) and isinstance(i, str) and t and i and (t, i) not in seen:
            seen.add((t, i))
            out.append({"track": t, "id": i})
    return out


def load_state(d):
    from hypnomix.core import atomic
    st = atomic.load_json(Path(d) / STATE_FILE, {}, warn=False)
    return {"unchecked": _norm_unchecked((st or {}).get("unchecked") if isinstance(st, dict) else [])}


def save_unchecked(d, items):
    """Keep the cleared ticks of this scan folder (the whole list each time: the page sends what it shows)."""
    from hypnomix.core import atomic
    clean = _norm_unchecked(items)
    atomic.write_json(Path(d) / STATE_FILE, {"unchecked": clean, "saved": time.time()})
    return clean


def _plan(source, d):
    """The plan of hypnomix.session.plugrecs for this session and scan folder (no search for installed plug-ins:
    only the in-house ones are offered, and those do not need it)."""
    from hypnomix import project as PJ
    from hypnomix.session import plugrecs as PR
    proj = PJ.load(Path(source))
    return PR.plan(proj, [], PR.read_roles(d), PR.read_findings(d), with_defaults=None, source=Path(source).name,
                   keep_open=True)


def _card(row, is_main, names, unchecked):
    """One track's (or Main's) card from a plugrecs row, or None when no in-house plug-in is left to offer."""
    role = row.get("role") or ""
    track = row["track"]
    devices = row.get("has") or []
    plugins = []
    jobs = {r["job"]: r for r in (row.get("open_jobs") or row.get("recs") or []) if isinstance(r, dict)}
    for job in ORDER:
        if job not in jobs:
            continue
        entry = CATALOGUE[job]
        if job == "limiter" and not is_main:
            continue
        if job == "deess" and role not in VOCAL:
            continue
        if _device_has(devices, entry):
            continue                       # it is already on the track: never add a second one
        why = jobs[job].get("why") or JOB_WHY[job]
        if job == "eq" and "neutral setting" in why:
            why = JOB_WHY["eq"]
        elif job == "compressor" and "neutral setting" in why:
            why = JOB_WHY["compressor"]
        plugins.append(dict(id=entry["id"], job=job, name=entry["name"], why=_one_line(why),
                            settings=settings_text(job, role), checked=(track, entry["id"]) not in unchecked))
    if not plugins:
        return None
    eng = None
    if not is_main:
        low = {n.lower(): n for n in names}
        eng = low.get(track.lower())
    return dict(track="Main" if is_main else track, engine_track="Master" if is_main else eng, role=role, plugins=plugins)


def _extra_cards(d, doc_rows, names, unchecked, cards):
    """Add what the findings call for beyond the shared plan: saturator (thin or dull) and utility (phase or width).
    `cards` maps a lower-case track name to its card; a track with no card yet gets one."""
    from hypnomix.session import plugrecs as PR
    found = {}
    for f in PR.read_findings(d):
        text = " ".join(str(f.get(k) or "") for k in ("tool", "kind", "problem"))
        t = str(f.get("track") or "").strip()
        is_main = t.lower() in MAIN_NAMES
        for job, rx in EXTRA_NEEDS:
            if rx.search(text):
                found.setdefault(("Main" if is_main else t, job), str(f.get("problem") or "").strip())
    low = {n.lower(): n for n in names}
    roles = PR.read_roles(d)
    for (track, job), problem in found.items():
        is_main = track == "Main"
        if not is_main and track.lower() not in low:
            continue
        card = cards.get(track.lower())
        if card is None:
            role = "master" if is_main else PR.role_of(track, roles.get(track))
            card = dict(track=track, engine_track="Master" if is_main else low[track.lower()], role=role, plugins=[])
            cards[track.lower()] = card
        entry = CATALOGUE[job]
        if any(p["id"] == entry["id"] for p in card["plugins"]):
            continue
        if any(_device_has(r.get("has") or [], entry) for r in doc_rows if str(r.get("track", "")).lower() == track.lower()):
            continue
        why = JOB_WHY[job] + (" (" + _one_line(problem, 70) + ")" if problem else "")
        card["plugins"].append(dict(id=entry["id"], job=job, name=entry["name"], why=_one_line(why, 200),
                                    settings=settings_text(job, card["role"]), checked=(card["track"], entry["id"]) not in unchecked))
        card["plugins"].sort(key=lambda p: ORDER.index(p["job"]))


def recommendations(srv, d, source):
    """The checklist of a Quick Mix & Master scan: {tracks, master, count, applied}. [] / None when there is
    nothing to add, and an unreadable session gives an empty list rather than an error (the findings still show)."""
    from hypnomix.core import atomic
    d = Path(d)
    empty = dict(tracks=[], master=None, count=0, applied=bool(load_applied(d)))
    if not source or not Path(source).exists():
        return empty
    try:
        doc = _plan(source, d)
    except (Exception, SystemExit):
        return empty
    names = []
    try:
        from hypnomix.app import dawreview as DR
        names = DR._grid(source)[2]
    except (Exception, SystemExit):
        pass
    if not names:                                  # a Live or REAPER song: the track names of the song itself
        try:
            from hypnomix import project as PJ
            names = [t.name for t in PJ.load(Path(source)).tracks if t.kind not in ("folder", "return", "master")]
        except (Exception, SystemExit):
            names = []
    unchecked = {(u["track"], u["id"]) for u in load_state(d)["unchecked"]}
    tracks, master = [], None
    for row in doc.get("tracks") or []:
        is_main = row.get("kind") == "master"
        card = _card(row, is_main, names, unchecked)
        if card is None:
            continue
        if is_main:
            master = card
        else:
            tracks.append(card)
    cards = {c["track"].lower(): c for c in tracks + ([master] if master else [])}
    try:
        _extra_cards(d, doc.get("tracks") or [], names, unchecked, cards)
    except Exception:
        pass
    master = cards.get("main")
    tracks = [c for k, c in cards.items() if k != "main"]
    n = sum(len(c["plugins"]) for c in tracks) + (len(master["plugins"]) if master else 0)
    return dict(tracks=tracks, master=master, count=n, applied=bool(load_applied(d)))


def load_applied(d):
    from hypnomix.core import atomic
    a = atomic.load_json(Path(d) / APPLIED_FILE, {}, warn=False)
    return a if isinstance(a, dict) and (a.get("items") or a.get("undo_ops")) else {}


# ---------------------------------------------------------------- Apply (the running Studio session)
UNDO_TOOL = "plugin_remove"               # the only engine tool Undo ever runs, whatever recs-applied.json says


def _undo_ops(applied):
    """The undo steps of a saved Apply that are safe to run: only `plugin_remove` with a track id and a plug-in number
    (the file sits in the scan folder, so a step of any other kind in it is ignored rather than sent to the engine)."""
    out = []
    for op in applied.get("undo_ops") or [] if isinstance(applied, dict) else []:
        args = op.get("arguments") if isinstance(op, dict) else None
        if not isinstance(args, dict) or op.get("tool") != UNDO_TOOL:
            continue
        tid, pix = args.get("id"), args.get("pluginIndex")
        if isinstance(tid, (str, int)) and not isinstance(tid, bool) and isinstance(pix, int) \
                and not isinstance(pix, bool) and pix >= 0:
            out.append({"tool": UNDO_TOOL, "arguments": {"id": str(tid), "pluginIndex": pix}})
    return out


def _find_track(tracks, card):
    if card["engine_track"] == "Master":
        return next((t for t in tracks if t.get("isMaster") or str(t.get("name", "")).lower() == "master"), None)
    return next((t for t in tracks if str(t.get("name", "")) == card["engine_track"]), None)


def _set_values(DR, engine, tid, pix, values):
    """Set the gentle values by control label (what the engine describes); a control it lacks is skipped."""
    if not values:
        return
    desc = {}
    try:
        desc = DR._tool(engine, "plugin_get_description", {"id": tid, "pluginIndex": pix}) or {}
    except RuntimeError:
        return
    params = desc.get("parameters") if isinstance(desc, dict) else None
    by_lbl = {str(p.get("label") or "").strip().lower(): p for p in (params if isinstance(params, list) else [])
              if isinstance(p, dict) and p.get("isInput", True) and p.get("index") is not None}
    for lbl, val in values.items():
        p = by_lbl.get(lbl.lower())
        if p is None:
            continue
        v = float(val)
        try:                                # a range the engine gave as text or not at all: set the value as it is
            lo, hi = float(p.get("lower")), float(p.get("upper"))
            if lo <= hi:
                v = max(lo, min(hi, v))
        except (TypeError, ValueError):
            pass
        try:
            DR._tool(engine, "plugin_set_parameter_by_index_value",
                     {"id": tid, "pluginIndex": pix, "parameterIndex": p["index"], "value": v})
        except RuntimeError:
            pass


def apply(srv, body):
    """Add the ticked plug-ins to the open session as one step. `body`: {dir, unchecked?}: the ticks the page shows
    (saved first); without it the ticks saved for this scan folder are used."""
    from hypnomix.app import dawreview as DR
    from hypnomix.core import atomic
    d = DR._resolve_scan_dir(srv, body)
    if "unchecked" in body:
        if not isinstance(body["unchecked"], list):
            raise ValueError("unchecked must be a list of {track, id}")
        save_unchecked(d, body["unchecked"])
    if load_applied(d):
        raise ValueError("these plug-ins were already added: take them away first (Undo), then apply again")
    engine = DR._engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")
    data = atomic.load_json(d / "findings.json", {}, warn=False)
    source = data.get("set") if isinstance(data, dict) else ""
    source = source if isinstance(source, str) else ""
    recs = recommendations(srv, d, source)
    cards = recs["tracks"] + ([recs["master"]] if recs["master"] else [])
    chosen = [(c, p) for c in cards for p in c["plugins"] if p["checked"]]
    if not chosen:
        return dict(ok=True, dir=str(d), added=[], skipped=[], note="nothing is ticked")
    try:                                    # a backup first: the session as it is, beside the open one
        DR._tool(engine, "session_quick_snapshot", {"switchToSnapshot": False}, timeout=30)
        snap = True
    except RuntimeError:
        snap = False
    tracks = (DR._tool(engine, "tracks_list", {"includeHidden": False}) or {}).get("tracks") or []
    added, skipped, undo_ops, items = [], [], [], []
    for card in cards:
        tr = _find_track(tracks, card)
        picks = [p for p in card["plugins"] if p["checked"]]
        if not picks:
            continue
        if tr is None:
            skipped += [dict(track=card["track"], id=p["id"], reason="the track is not in the open session") for p in picks]
            continue
        tid = str(tr["id"])
        for p in picks:                     # ORDER is already the signal flow: EQ, compressor, de-esser, limiter
            entry = CATALOGUE[p["job"]]
            try:
                info = DR._tool(engine, "track_get_info", {"id": tid}) or {}
                have = [str(x.get("name", "")) + " " + str(x.get("uniqueId", "")) for x in info.get("plugins") or []]
                if _device_has(have, entry):
                    skipped.append(dict(track=card["track"], id=p["id"], reason="already on the track"))
                    continue
                res = DR._tool(engine, "plugin_add_by_plugin_id", {"id": tid, "pluginId": entry["pid"]}, timeout=30) or {}
                pix = res.get("pluginIndex") if isinstance(res, dict) else None
                if isinstance(pix, bool) or not isinstance(pix, int):
                    info2 = DR._tool(engine, "track_get_info", {"id": tid}) or {}
                    pix = len(info2.get("plugins") or []) - 1
                    if pix < len(have):     # the chain did not grow: the last plug-in there is one of the person's own
                        raise RuntimeError("the engine did not add it")
                if pix < 0:
                    raise RuntimeError("the engine did not add it")
                # It is in the session now: note how to take it away BEFORE anything else can fail, so Undo always
                # knows about every plug-in that went in (the file is written after each one for the same reason).
                undo_ops.append({"tool": UNDO_TOOL, "arguments": {"id": tid, "pluginIndex": pix}})
                items.append(dict(track=card["track"], id=p["id"], name=entry["name"], engine_id=tid, plugin_index=pix))
                added.append(dict(track=card["track"], id=p["id"], name=entry["name"]))
                atomic.write_json(d / APPLIED_FILE, dict(when=time.time(), snapshot=snap, items=items, undo_ops=undo_ops))
                try:                        # before the fader, like the rest of the chain; gentle settings after that
                    try:
                        DR._tool(engine, "plugin_set_position", {"id": tid, "pluginIndex": pix, "postFader": False})
                    except RuntimeError:
                        pass
                    _set_values(DR, engine, tid, pix, gentle_values(p["job"], card["role"]))
                except Exception:           # it was added; a setting that would not take is not a reason to lose track of it
                    pass
            except Exception as e:           # one plug-in failing must not undo the others that went in
                skipped.append(dict(track=card["track"], id=p["id"], reason=str(e)))
    return dict(ok=True, dir=str(d), added=added, skipped=skipped, snapshot=snap, applied=bool(items))


def undo(srv, body):
    """Take away what the last Apply added (the steps run in reverse, so the plug-in numbers stay right)."""
    from hypnomix.app import dawreview as DR
    d = DR._resolve_scan_dir(srv, body)
    a = load_applied(d)
    if not a:
        return dict(ok=True, dir=str(d), undone=0, errors=[])
    engine = DR._engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")
    from hypnomix.core import atomic
    errors = []
    # the engine numbers a track's plug-ins in order: removing the highest first keeps the lower ones where they were
    ops = sorted(_undo_ops(a), key=lambda o: -o["arguments"]["pluginIndex"])
    done, left = 0, []
    for op in ops:
        try:
            DR._tool(engine, UNDO_TOOL, dict(op["arguments"]), timeout=15)
            done += 1
        except Exception as e:
            errors.append(str(e))
            left.append(op)
    if not left:
        (d / APPLIED_FILE).unlink(missing_ok=True)
    else:
        # Keep only the steps that did not run. A second Undo that ran the finished ones again would take away
        # whatever plug-in now sits at that number: one of the person's own.
        gone = {(o["arguments"]["id"], o["arguments"]["pluginIndex"]) for o in ops} - \
               {(o["arguments"]["id"], o["arguments"]["pluginIndex"]) for o in left}
        items = [i for i in a.get("items") or [] if not (isinstance(i, dict) and
                 (str(i.get("engine_id")), i.get("plugin_index")) in gone)]
        atomic.write_json(d / APPLIED_FILE, dict(a, items=items, undo_ops=left))
    return dict(ok=True, dir=str(d), undone=done, errors=errors)


# ---------------------------------------------------------------- the standalone app (Live and REAPER songs): advice only
HANDOFF_JSON = "plugins-to-add.json"
HANDOFF_MD = "PLUGINS-TO-ADD.md"


def write_ticked(d, source):
    """The ticked plug-ins of a Live or REAPER song, written into this scan's handoff folder as a list (JSON and plain
    sentences). Nothing is added to the song and nothing outside the scan folder is written."""
    from hypnomix.core import atomic
    d = Path(d)
    recs = recommendations(None, d, source)
    cards = recs["tracks"] + ([recs["master"]] if recs["master"] else [])
    rows = [dict(track=c["track"], plugin=p["name"], id=p["id"], why=p["why"], starts=p["settings"])
            for c in cards for p in c["plugins"] if p["checked"]]
    out = d / "handoff"
    out.mkdir(parents=True, exist_ok=True)
    atomic.write_json(out / HANDOFF_JSON, dict(source=Path(source).name, saved=time.time(), ticked=rows))
    lines = ["# Plug-ins to add", "",
             "Your ticked list from the review. HypnoMix did not change your song: these are for you to add by hand "
             "(or to apply in HypnoMix Studio).", ""]
    last = None
    for r in rows:
        if r["track"] != last:
            lines += ["", "## " + r["track"]]
            last = r["track"]
        lines.append("- **%s**: %s%s" % (r["plugin"], r["why"], " Starts: " + r["starts"] + "." if r["starts"] else ""))
    if not rows:
        lines.append("Nothing is ticked.")
    atomic.write_text(out / HANDOFF_MD, "\n".join(lines) + "\n")
    return dict(ok=True, count=len(rows), files=[HANDOFF_MD, HANDOFF_JSON])
