"""Read the open .logicx project live, and make small approved mixer moves in it (beta).

  hypnomix logic status            is the DAW running, which project, which permissions are missing
  hypnomix logic read              tracks (fader dB, pan, mute, solo), tempo and markers, beside the saved file's values
                                   with every disagreement flagged (--no-file: the live read only; --file PATH: another
                                   copy of the project)
      --plugins                    also each track's insert chain (the DAW may show its mixer to read them)
      --params                     also the readable parameters of stock inserts (opens and closes plug-in windows)
  hypnomix logic set TRACK --db -1.5 | --to-db -6 | --pan -0.2 | --mute on|off
                                   one move on one track: shows the move, asks (or needs --yes once the person said yes),
                                   writes it, reads it back and says State A (written and read back), B (not verified:
                                   look in the DAW) or C (failed, nothing written). TRACK: a name or the track's number

Every command takes --json, and --server PATH (or HYPNOMIX_LOGIC_MCP) for the server binary.

How it works: HypnoMix starts the logic-pro-mcp server (MIT, by its own authors; built separately, see
`hypnomix logic status`) as its own child process and asks it over stdio. The server works the DAW through the macOS
accessibility interface, so it needs Accessibility, Automation (the DAW and System Events) and keyboard-event posting
for the program that starts it (System Settings → Privacy & Security). Nothing is saved: a move changes the open
project only, like moving the fader by hand, and the person saves (or not). Only fader, pan and mute can be written in
this phase; a fader move is at most 3 dB and a pan move at most 0.25 of the way to one side, per run. Each run prints
the command that puts the value back. dB follow the DAW's fader law as measured (0.1 dB steps above -6 dB); pan is
shown as the DAW shows it (C, 12 L, 30 R). Mute can fall back to typing keystrokes, so it is refused unless the DAW is
the app in front (HypnoMix never brings it forward); fader and pan use the accessibility interface only.
"""
import argparse
import json
import math
import sys
from pathlib import Path

from hypnomix.engineer.automation_rules import LINE_DB
from hypnomix.logic import client as C
from hypnomix.logic.client import Logic, LogicError

MAX_FADER_MOVE_DB = LINE_DB     # the same limit as a fader line move anywhere in HypnoMix
MAX_PAN_MOVE = 0.25             # of the -1..+1 range per run
EXIT_UNVERIFIED = 2


def _db(d):
    if d is None:
        return "?"
    return "-inf" if math.isinf(d) else f"{d:+.1f} dB"


def _pan(p):
    """-1..+1 -> the DAW's own pan reading: C, or 1..64 L / 1..63 R."""
    return "?" if p is None else C.pan_label(C.unit_to_pan_value(p))


def find(tracks, ref):
    """The one track `ref` names: a 1-based number, or a name (exact, then ignoring case). Raises LogicError."""
    s = str(ref).strip()
    if s.isascii() and s.isdigit():                       # isdigit alone also takes characters int() refuses ("²")
        hits = [t for t in tracks if t.index == int(s) - 1]
    else:
        hits = [t for t in tracks if t.name == s] or [t for t in tracks if t.name.lower() == s.lower()]
    if not hits:
        raise LogicError(f"no track {s!r} in the live read (tracks: {', '.join(t.name for t in tracks[:20])})")
    if len(hits) > 1:
        raise LogicError(f"{len(hits)} tracks are called {s!r}: use the track's number ("
                         + ", ".join(str(t.index + 1) for t in hits) + ")")
    return hits[0]


def plan(t, a):
    """(control, before, after, lines) for one requested move, or raises LogicError when it is not allowed."""
    if a.db is not None or a.to_db is not None:
        if t.db is None or t.position is None:
            raise LogicError(f"{t.name}: the fader did not read, so a move cannot be measured from it")
        if math.isinf(t.db) or t.position == 0.0:
            raise LogicError(f"{t.name}: the fader reads at the bottom (or did not read); set it by hand first")
        new = t.db + a.db if a.db is not None else a.to_db
        move = new - t.db
        if abs(move) > MAX_FADER_MOVE_DB + 1e-9:
            raise LogicError(f"{t.name}: a {move:+.1f} dB move is more than {MAX_FADER_MOVE_DB:g} dB in one run; "
                             "make it in steps and listen between them")
        if new > C.MAX_DB + 1e-9:
            raise LogicError(f"{t.name}: {_db(new)} is above the top of the fader ({_db(C.MAX_DB)})")
        asked = new
        new = C.raw_to_db(C.db_to_raw(new))                # the nearest step the fader can land on
        move = new - t.db
        lines = [f"{t.name}: fader {_db(t.db)} → {_db(new)} ({move:+.1f} dB"
                 + (", the nearest step the fader takes)" if abs(new - asked) > 0.05 else ")")]
        if C.FADER_LAW_SOURCE != "measured":
            lines.append(f"  dB values use the {C.FADER_LAW_SOURCE} fader law; the write itself is checked on the "
                         f"fader position ({t.position:.3f} → {C.db_to_position(new):.3f})")
        return "volume", t.db, new, lines
    if a.pan is not None:
        if t.pan is None:
            raise LogicError(f"{t.name}: the pan did not read")
        new = C.pan_unit(C.unit_to_pan_value(a.pan))      # the nearest step the DAW's pan can take
        if abs(new - t.pan) > MAX_PAN_MOVE + 1e-9:
            raise LogicError(f"{t.name}: a pan move of {abs(new - t.pan):.2f} is more than {MAX_PAN_MOVE:g} in one run")
        return "pan", t.pan, new, [f"{t.name}: pan {_pan(t.pan)} → {_pan(new)}"]
    if a.mute is not None:
        if C.frontmost_bundle() != C.APP_BUNDLE:          # checked again right before the call (client.OPS)
            raise LogicError(f"mute: {C.KEYS_REFUSED}")
        new = a.mute == "on"
        before = "unread" if t.mute is None else ("on" if t.mute else "off")
        return "mute", t.mute, new, [f"{t.name}: mute {before} → {'on' if new else 'off'}"]
    raise LogicError("say what to change: --db, --to-db, --pan or --mute")


def undo_line(track_ref, control, before):
    q = json.dumps(str(track_ref))
    if control == "volume":
        return None if before is None or math.isinf(before) else f"hypnomix logic set {q} --to-db {before:.2f}"
    if control == "pan":
        return None if before is None else f"hypnomix logic set {q} --pan {before:.3f}"
    return None if before is None else f"hypnomix logic set {q} --mute {'on' if before else 'off'}"


def _approve(a, lines):
    if a.yes:
        return True
    if sys.stdin is None or not sys.stdin.isatty():
        if a.json:
            return False
        print("preview only, nothing written: run again with --yes once the person has approved this move")
        return False
    try:
        return input("write this move? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def cmd_status(lg, a):
    out = lg.status()
    if a.json:
        print(json.dumps(out, indent=1, default=str))
        return 0
    print(f"DAW running: {({True: 'yes', False: 'no', None: 'cannot tell'})[out['app_running']]}")
    srv = out.get("server") or {}
    print(f"server: {srv.get('name', '?')} {srv.get('version', '')}".rstrip())
    p = out.get("project") or {}
    if p.get("error"):
        print(f"project: not read ({p['error']})")
    else:
        print(f"project: {p.get('name') or '(none open)'}" + (f", {p['tracks']} tracks" if p.get("tracks") else "")
              + (f", {p['tempo']:g} BPM" if isinstance(p.get("tempo"), (int, float)) else ""))
    miss = out["missing_permissions"]
    if miss:
        who = out.get("principal")
        if not who or who == "another application":
            who = "the app that started hypnomix (your terminal, editor or the HypnoMix app)"
        print(f"permissions missing for {who} (System Settings → Privacy & Security):")
        for what, state in miss:
            print(f"  {what}: {state.replace('_', ' ')}")
        return 1
    if (out.get("permissions") or {}).get("error"):
        print(f"permissions: not read ({out['permissions']['error']})")
        return 1
    print("permissions: all granted")
    return 0


READABLE = (("compressor", ("threshold", "ratio", "knee", "attack", "release", "makeup")), ("gain", ("gain",)))


def _file_project(lg, a):
    if a.no_file:
        return None, None
    path = a.file
    if not path:
        try:
            info = lg.read("logic://project/info")
            d = info.get("data", info) if isinstance(info, dict) else {}
            path = d.get("filePath") if isinstance(d, dict) else None
        except LogicError:
            path = None
    try:
        there = isinstance(path, str) and bool(path) and Path(path).expanduser().is_dir()
    except (OSError, RuntimeError, ValueError):
        there = False
    if not there:
        return None, "no saved project to compare with (never saved, or its path did not read)"
    from hypnomix.project import import_logic
    try:
        return import_logic.read(path), None
    except (SystemExit, Exception) as e:            # a damaged or newer package: the live read still stands
        return None, f"the saved file did not read: {e}"


def cmd_read(lg, a):
    from hypnomix.logic.merge import compare_plugins, merge
    tracks, meta = lg.tracks()
    out = {"tracks": [t.as_dict() for t in tracks], "source": meta, "db_law": C.FADER_LAW_SOURCE}
    try:
        out["tempo"] = lg.tempo()
    except LogicError as e:
        out["tempo"] = {"error": str(e)}
    try:
        out["markers"], _ = lg.markers()
    except LogicError as e:
        out["markers"] = {"error": str(e)}
    project, why = _file_project(lg, a)
    merged = merge(tracks, project, C.FADER_LAW_SOURCE) if project else None
    if merged:
        out["file"] = merged
    elif why:
        out["file"] = {"skipped": why}
    if a.plugins or a.params:
        chains = {}
        file_plugs = {r["index"]: r["file"]["plugins"] for r in (merged or {}).get("tracks", [])}
        for t in tracks:
            try:
                chain, _ = lg.plugins(t.index)
            except LogicError as e:
                chains[str(t.index + 1)] = {"name": t.name, "error": str(e)}
                continue
            if a.params:
                for p in chain:
                    sid = str(p.get("stock_id") or "").lower()
                    names = next((n for k, n in READABLE if k in sid), ())
                    if p.get("ref") and names:
                        p["params"] = lg.params(p["ref"], names)
            chains[str(t.index + 1)] = {"name": t.name, "inserts": chain,
                                        "disagree": compare_plugins(chain, file_plugs.get(t.index))}
        out["plugins"] = chains
    if a.json:
        print(json.dumps(out, indent=1, default=str))
        return 0
    src = meta.get("source")
    print(f"{len(tracks)} tracks (read: {src or '?'}{', ' + meta['reason'] if meta.get('reason') else ''}; "
          f"dB by the {C.FADER_LAW_SOURCE} fader law)")
    by_index = {r["index"]: r for r in (merged or {}).get("tracks", [])}
    for t in tracks:
        flags = ("  MUTED" if t.mute else "") + ("  SOLO" if t.solo else "")
        print(f"{t.index + 1:3d}  {t.name:<28} {_db(t.db):>9}  pan {_pan(t.pan):<7} {t.kind}{flags}")
        for n in t.notes:
            print(f"       note: {n}")
        for d in (by_index.get(t.index) or {}).get("disagree", []):
            print(f"       DIFFERS from the saved file: {d}")
        ch = (out.get("plugins") or {}).get(str(t.index + 1))
        if ch:
            if ch.get("error"):
                print(f"       plug-ins: not read ({ch['error']})")
            for p in ch.get("inserts", []):
                print(f"       insert {p['slot']}: {p['name'] or '(unreadable)'}" + ("  (bypassed)" if p.get("bypassed") else ""))
                for k, v in (p.get("params") or {}).items():
                    print(f"         {k}: {v.get('display') if v.get('display') is not None else v.get('raw')}  [{v.get('status')}]")
            for d in ch.get("disagree", []):
                print(f"       DIFFERS from the saved file: {d}")
    tp = out["tempo"]
    print(f"tempo: {tp.get('bpm'):g} BPM" if isinstance(tp.get("bpm"), float) else f"tempo: not read {tp.get('error', '')}")
    mk = out["markers"]
    if isinstance(mk, dict):
        print(f"markers: not read ({mk['error']})")
    else:
        print("markers: " + (", ".join(f"{m['name']} @ {m['position']}" for m in mk) or "none read"))
    if merged:
        print(f"saved file: {len(merged['tracks'])} of {len(tracks)} tracks paired, "
              f"{merged['disagreements']} disagreement(s)"
              + (f"; only live: {', '.join(merged['only_live'])}" if merged["only_live"] else "")
              + (f"; only in the file (no track header): {', '.join(merged['only_file'])}" if merged["only_file"] else "")
              + (f"; internal, not compared: {', '.join(merged['file_internal'])}" if merged["file_internal"] else "")
              + (f" ({merged['note']})" if merged["disagreements"] else ""))
    elif why:
        print(f"saved file: {why}")
    return 0


def cmd_set(lg, a):
    tracks, _ = lg.tracks()
    t = find(tracks, a.track)
    control, before, new, lines = plan(t, a)
    if not a.json:
        for ln in lines:
            print(ln)
    if not _approve(a, lines):
        if a.json:
            print(json.dumps({"preview": lines, "written": False}, indent=1))
        return 0
    fresh = find(lg.tracks()[0], a.track)            # the DAW may have moved since the preview: refuse a stale move
    now = {"volume": fresh.db, "pan": fresh.pan, "mute": fresh.mute}[control]
    if control == "volume" and (now is None or abs(now - before) > 0.05) or \
       control == "pan" and (now is None or abs(now - before) > 0.01) or control == "mute" and now is not before:
        raise LogicError(f"{t.name}: the {control} changed since the preview; nothing written. Run it again.")
    w = {"volume": lg.write_volume, "pan": lg.write_pan, "mute": lg.write_mute}[control](fresh, new)
    res = w.as_dict()
    res["undo"] = undo_line(a.track, control, before)
    res["preview"] = lines
    if a.json:
        print(json.dumps(res, indent=1, default=str))
    else:
        shown = _db if control == "volume" else _pan if control == "pan" else (lambda v: "?" if v is None else "on" if v else "off")
        if w.ok:
            print(f"State A: written and read back ({control} now {shown(w.after)})")
        elif w.state == "A":
            print(f"State A from the server, but HypnoMix's own read afterwards says {shown(w.after)}: NOT confirmed; "
                  "look in the DAW")
        elif w.state == "B":
            print(f"State B: attempted, NOT verified ({w.reason or 'no reason given'}); look in the DAW before relying on it")
        else:
            print(f"State C: failed, not written ({w.reason or 'no reason given'})")
        if res["undo"] and w.state != "C":
            print(f"to put it back: {res['undo']}")
    if w.ok:
        return 0
    return 1 if w.state == "C" else EXIT_UNVERIFIED


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix logic", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["status", "read", "set"])
    ap.add_argument("track", nargs="?", help="set: a track name or number")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--server", help="the logic-pro-mcp binary (default: HYPNOMIX_LOGIC_MCP, then the usual places)")
    ap.add_argument("--plugins", action="store_true")
    ap.add_argument("--params", action="store_true")
    ap.add_argument("--file", help="read: the saved project to compare with (default: the open one's path)")
    ap.add_argument("--no-file", action="store_true")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--db", type=float, help="set: move the fader by this many dB")
    g.add_argument("--to-db", type=float, help="set: put the fader at this level")
    g.add_argument("--pan", type=float, help="set: pan, -1 (left) .. +1 (right)")
    g.add_argument("--mute", choices=["on", "off"])
    ap.add_argument("--yes", action="store_true", help="set: the person approved this exact move")
    a = ap.parse_args(argv)
    if a.cmd == "set" and not a.track:
        ap.error("set TRACK --db N | --to-db N | --pan N | --mute on|off")
    if a.cmd != "set" and (a.db is not None or a.to_db is not None or a.pan is not None or a.mute or a.yes):
        ap.error("--db, --to-db, --pan, --mute and --yes are for `set`")
    for v in (a.db, a.to_db, a.pan):
        if v is not None and not math.isfinite(v):
            ap.error("values must be finite numbers")
    try:
        with Logic(server=a.server) as lg:
            code = {"status": cmd_status, "read": cmd_read, "set": cmd_set}[a.cmd](lg, a)
    except LogicError as e:
        sys.exit(str(e))
    sys.exit(code)


if __name__ == "__main__":
    main()
