#!/usr/bin/env python3
"""Check that a Live set written by a tool is structurally sound BEFORE anyone opens it in Live.

  hypnomix check NEW.als [--against ORIGINAL.als] [--json OUT.json]

What it checks (errors make the exit code 1; warnings don't):
  file        it is gzipped XML with an <Ableton> root and a version
  ids         every automation / modulation target id is unique and below NextPointeeId (Live refuses or
              mis-wires a set with duplicate ids); children that carry an Id are unique among their siblings
  envelopes   every automation envelope points at a target that exists; its points are in time order
  clips       end after start; warp markers in increasing order (seconds and beats), at least two on a
              warped clip; fades not negative and not longer than the clip; no two clips overlapping on a track
  audio       every referenced audio file is found (warning: a missing file is the person's to locate)
  --against   the same Live version wrote both; the same tracks in the same order; NextPointeeId did not
              go down; which tracks changed their clip count (warning)

It cannot prove Live will open the set: only Live can. It catches the ways a script usually breaks one.
`hypnomix fix` runs it on every set it writes.
It reads Live sets (.als) only. Given a REAPER project or a HypnoMix Studio session it says so in one sentence: `fix` reads
those back itself after writing them and lists any problem in fix-log.md.
"""
import argparse, gzip, json, math, os, re, sys, zlib
from hypnomix.core.gz import read_gz
import xml.etree.ElementTree as ET
from pathlib import Path

_POINTEE_RE = re.compile(r"Targets?(?:\.\d+)?$")


def is_pointee(tag):
    return tag == "Pointee" or bool(_POINTEE_RE.search(tag))


def load_root(path):
    try:
        raw = read_gz(path)
    except FileNotFoundError:
        return None, f"no such file: {path}"
    except IsADirectoryError:
        return None, f"{path} is a folder, not a Live set (.als file)"
    except OSError as e:
        if os.path.isdir(path):                   # Windows opens a folder with "permission denied", not IsADirectoryError
            return None, f"{path} is a folder, not a Live set (.als file)"
        return None, f"not a gzip file ({e})"
    except ValueError as e:                       # unpacks past the size cap
        return None, str(e)
    except (EOFError, zlib.error) as e:           # a set that stops before its end, or with damaged bytes in it: the very
        return None, f"the file is cut short or damaged and cannot be unpacked ({e})"   # file this check exists to catch
    try:
        return ET.fromstring(raw), None
    except ET.ParseError as e:
        return None, f"the XML does not parse ({e})"


def track_name(t):
    n = t.find("./Name/EffectiveName")
    return (n.get("Value") if n is not None else None) or t.tag     # always text: the messages join these


_WHOLE_RE = re.compile(r"-?[0-9]+\Z")


def _whole(text, signed=False):
    """The whole number `text` spells in plain digits (with a minus sign when `signed`), else None. Stricter than
    str.isdigit(), which also says yes to characters int() refuses ("²"), and then the check itself would crash on
    the damaged value it is here to report."""
    text = text or ""
    if not _WHOLE_RE.match(text) or (text.startswith("-") and not signed):
        return None
    return int(text)


def _real(text):
    """The finite number `text` spells, else None (missing, not a number, NaN, an infinity)."""
    try:
        f = float(text)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def all_tracks(root):
    ts = root.find(".//Tracks")
    return list(ts) if ts is not None else []


def check(path, against=None, renamed=None, reordered=False, added=(), removed=(), allow_removed=False):
    """Returns (errors, warnings, facts). Empty errors = structurally sound."""
    err, warn, facts = [], [], {}
    info = facts.setdefault("changes", [])          # expected changes (reorder, renames, approved removals)
    root, problem = load_root(path)
    if root is None:
        return [problem], [], {}
    if root.tag != "Ableton":
        err.append(f"root element is <{root.tag}>, not <Ableton>")
    facts["creator"], facts["minor"] = root.get("Creator"), root.get("MinorVersion")
    if not facts["minor"]:
        err.append("no MinorVersion on the root element")

    # ---- pointee ids
    npi = root.find(".//NextPointeeId")
    next_id = _whole(npi.get("Value")) if npi is not None else None
    facts["next_pointee_id"] = next_id
    seen, dup = {}, set()
    for e in root.iter():
        i = _whole(e.get("Id")) if is_pointee(e.tag) else None
        if i is not None:
            if i in seen:
                dup.add(i)
            seen[i] = e.tag
    if dup:
        err.append(f"{len(dup)} duplicate pointee/target ids (e.g. {sorted(dup)[:5]})")
    if next_id is None:
        err.append("NextPointeeId is missing")
    elif seen and max(seen) >= next_id:
        err.append(f"a pointee/target id ({max(seen)}) is not below NextPointeeId ({next_id}): new ids would collide")
    facts["targets"] = len(seen)

    # ---- sibling ids
    bad_sib = 0
    example = ""
    for parent in root.iter():
        ids = {}
        for c in parent:
            if c.get("Id") is not None:
                k = (c.tag, c.get("Id"))
                if k in ids:
                    bad_sib += 1
                    example = example or f"<{c.tag} Id={c.get('Id')}> twice inside <{parent.tag}>"
                ids[k] = 1
    if bad_sib:
        err.append(f"{bad_sib} elements share an Id with a sibling ({example})")

    # ---- envelopes
    n_env = 0
    for env in root.iter("AutomationEnvelope"):
        n_env += 1
        pid = env.find("./EnvelopeTarget/PointeeId")
        if pid is None or _whole(pid.get("Value"), signed=True) is None:
            err.append("an automation envelope has no target id")
            continue
        if _whole(pid.get("Value"), signed=True) not in seen:
            err.append(f"an automation envelope points at id {pid.get('Value')}, which no control has")
        ev = env.find("./Automation/Events")
        raw_times = [x.get("Time") for x in ev if x.get("Time") is not None] if ev is not None else []
        times = [t for t in (_real(x) for x in raw_times) if t is not None]
        vals = [x.get("Value") for x in ev if x.get("Value") is not None] if ev is not None else []
        if len(times) != len(raw_times):
            err.append(f"an automation point has a time that is not a number (target id {pid.get('Value')})")
        if any(t < -63072000.0 - 1e-6 or t > 1e7 for t in times):
            err.append(f"an automation point has a time Live refuses (before the envelope's start point or far past "
                       f"the song; Live: \"First automation event has invalid time\") (target id {pid.get('Value')})")
        elif times and abs(times[0] + 63072000.0) > 1e-6:
            warn.append(f"an automation envelope does not start with Live's default point (target id {pid.get('Value')})")
        if any(b < a - 1e-9 for a, b in zip(times, times[1:])):
            err.append(f"automation points out of time order (target id {pid.get('Value')})")
        for v in vals:
            try:
                if not math.isfinite(float(v)):
                    err.append(f"an automation point is not a number (target id {pid.get('Value')})")
                    break
            except ValueError:
                pass  # booleans and enums are stored as text
    facts["envelopes"] = n_env

    # ---- clips
    n_clips = 0
    per_track = {}
    for t in all_tracks(root):
        name = track_name(t)
        spans = []
        for c in t.findall(".//ArrangerAutomation/Events/AudioClip"):
            n_clips += 1
            g = lambda p: (c.find(p).get("Value") if c.find(p) is not None else None)
            s, e = _real(g("./CurrentStart")), _real(g("./CurrentEnd"))
            if s is None or e is None:              # missing, text, or NaN / an infinity (which float() accepts)
                err.append(f"{name}: a clip has no start or end (or one that is not a number)")
                continue
            at = f"{name} @ beat {s:g}"
            tm = c.get("Time")
            if tm is not None:
                tmv = _real(tm)
                if tmv is None:
                    err.append(f"{at}: the clip's Time ({tm}) is not a number")
                elif abs(tmv - s) > 1e-6:
                    warn.append(f"{at}: the clip's Time ({tmv:g}) is not its start; Live keeps them equal")
            if e <= s:
                err.append(f"{at}: clip ends before it starts")
            spans.append((s, e))
            wm_raw = c.findall("./WarpMarkers/WarpMarker")                      # the clip's own markers only
            wm = [(_real(w.get("SecTime")), _real(w.get("BeatTime"))) for w in wm_raw]
            if any(a is None or b is None for a, b in wm):
                err.append(f"{at}: a warp marker has a time that is not a number")
                wm = [(a, b) for a, b in wm if a is not None and b is not None]
            if g("./IsWarped") == "true":
                if len(wm) < 2:
                    err.append(f"{at}: warped clip with fewer than two warp markers")
                if any(b[0] <= a[0] or b[1] <= a[1] for a, b in zip(wm, wm[1:])):
                    err.append(f"{at}: warp markers are not in increasing order (audio would play backwards or stall)")
            for lab, p in (("fade in", "./Fades/FadeInLength"), ("fade out", "./Fades/FadeOutLength")):
                fv = g(p)
                if fv is not None:
                    fv = _real(fv)
                    if fv is None:
                        err.append(f"{at}: {lab} is not a number")
                    elif fv < 0:
                        err.append(f"{at}: negative {lab}")
                    elif fv > (e - s) + 1e-6:
                        warn.append(f"{at}: {lab} is longer than the clip")
            sv = g("./SampleVolume")
            if sv is not None and not (0 <= (_real(sv) if _real(sv) is not None else -1.0) < 1000):
                err.append(f"{at}: clip gain {sv} is out of range")
        spans.sort()
        for (s0, e0), (s1, e1) in zip(spans, spans[1:]):
            if s1 < e0 - 1e-6:
                warn.append(f"{name}: clips overlap around beat {s1:g}")
                break
        per_track[name] = len(spans)
    facts["audio_clips"], facts["tracks"] = n_clips, len(per_track)

    # ---- audio files
    try:
        from hypnomix.session import refs
        _, missing, _ = refs.check(str(path), root=root)       # the set is already parsed: no second read of it
        n = sum(len(v) for v in missing.values())
        if n:
            warn.append(f"{n} audio files are not found from this location (Live will ask you to locate them)")
    except Exception as e:  # the reference check is a courtesy here
        warn.append(f"audio references not checked ({e})")

    # ---- against the original
    if against:
        r0, p0 = load_root(against)
        if r0 is None:
            warn.append(f"could not read the original to compare ({p0})")
        else:
            if r0.get("MinorVersion") != root.get("MinorVersion") or r0.get("Creator") != root.get("Creator"):
                err.append(f"version changed: {r0.get('Creator')} → {root.get('Creator')}")
            # tracks are matched by id: a new order or a new name on the same track is an expected change from
            # `order` / `name` (reported as info); a track that vanished or appeared is an error unless allowed
            ren = renamed or {}
            t0 = [(t.get("Id"), t.tag, track_name(t)) for t in all_tracks(r0)]
            t1 = [(t.get("Id"), t.tag, track_name(t)) for t in all_tracks(root)]
            if all(i for i, _, _ in t0 + t1) and len({i for i, _, _ in t1}) == len(t1):
                d0, d1 = {i: (g, n) for i, g, n in t0}, {i: (g, n) for i, g, n in t1}
                gone = [d0[i][1] for i, _, _ in t0 if i not in d1]
                new_ = [d1[i][1] for i, _, _ in t1 if i not in d0]
                bad_gone = [n for n in gone if not (allow_removed or n in set(removed))]
                bad_new = [n for n in new_ if n not in set(added)]
                if bad_gone:
                    err.append(f"track(s) missing from the new set: {', '.join(bad_gone[:8])} "
                               "(if they were retired or merged on purpose: --allow-removed)")
                elif gone:
                    info.append(f"{len(gone)} track(s) removed as asked: {', '.join(gone[:8])}{'…' if len(gone) > 8 else ''}")
                if bad_new:
                    err.append(f"track(s) that are not in the original: {', '.join(bad_new[:8])}")
                elif new_:
                    info.append(f"{len(new_)} track(s) added: {', '.join(new_[:8])}")
                kind = [d0[i][1] for i in d0 if i in d1 and d0[i][0] != d1[i][0]]
                if kind:
                    err.append(f"track type changed on: {', '.join(kind[:8])}")
                rn = [(d0[i][1], d1[i][1]) for i in d0 if i in d1 and d0[i][1] != d1[i][1]]
                if rn:
                    info.append(f"{len(rn)} track(s) renamed: " + ", ".join(f"{a} → {b}" for a, b in rn[:8])
                                + ("…" if len(rn) > 8 else ""))
                    odd = [f"{a} → {b}" for a, b in rn if a in ren and ren[a] != b]
                    if odd:
                        warn.append(f"renamed differently from what was approved: {', '.join(odd[:6])}")
                kept0 = [i for i, _, _ in t0 if i in d1]
                if kept0 != [i for i, _, _ in t1 if i in d0]:
                    info.append("track order changed (same tracks, new order; sends and routing follow the ids)")
            else:                                     # no usable ids: compare by type and name, as before
                a = [(g, ren.get(n, n)) for _, g, n in t0]
                b = [x for x in ((g, n) for _, g, n in t1) if x[1] not in set(added)]
                if (sorted(a) != sorted(b)) if reordered else (a != b):
                    err.append(f"the track list changed ({len(a)} → {len(b)} tracks, or their order or names)")
            n0 = r0.find(".//NextPointeeId")
            old_next = _whole(n0.get("Value"), signed=True) if n0 is not None else None
            if old_next is not None and next_id is not None and next_id < old_next:
                err.append("NextPointeeId went down")
            cnt = lambda t: len(t.findall(".//ArrangerAutomation/Events/AudioClip"))
            old = {t.get("Id") or track_name(t): cnt(t) for t in all_tracks(r0)}
            moved = [f"{track_name(t)} ({old[k]} → {cnt(t)})" for t in all_tracks(root)
                     for k in [t.get("Id") or track_name(t)] if k in old and old[k] != cnt(t)]
            if moved:
                warn.append("clip count changed on: " + ", ".join(moved[:6]))
    return err, warn, facts


def main():
    ap = argparse.ArgumentParser(prog="hypnomix check", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("als")
    ap.add_argument("--against", metavar="ORIGINAL.als", help="the set this one was written from")
    ap.add_argument("--json", metavar="OUT.json")
    ap.add_argument("--allow-removed", action="store_true",
                    help="tracks were retired or merged on purpose (order --retire-off, consolidate): missing tracks are info")
    a = ap.parse_args()
    from hypnomix.core import args as A
    A.live_set_only(a.als, "check")                 # a REAPER / Ardour project is not "an error in a Live set"
    if a.against:
        A.live_set_only(a.against, "check")
    err, warn, facts = check(a.als, a.against, allow_removed=a.allow_removed)
    if a.json:
        from hypnomix.core import atomic
        atomic.write_text(a.json, json.dumps(dict(set=str(a.als), ok=not err, errors=err, warnings=warn, facts=facts), indent=1),
                          backup=False)     # whole or not at all: other tools read this to decide whether to go on
    name = Path(a.als).name
    print(f"{name}: {facts.get('creator') or '?'}; {facts.get('tracks', 0)} tracks, {facts.get('audio_clips', 0)} "
          f"audio clips, {facts.get('envelopes', 0)} automation envelopes, {facts.get('targets', 0)} targets")
    for e in err:
        print(f"  ERROR   {e}")
    for w in warn:
        print(f"  warning {w}")
    for c in facts.get("changes", []):
        print(f"  info    {c}")
    if err:
        print(f"\n{len(err)} error(s): do NOT open this set in Live. Keep the original and report the errors.")
        sys.exit(1)
    print("\nstructure OK" + (f" ({len(warn)} warning(s))" if warn else "")
          + ". Only Live can confirm it opens: keep the original until it has.")


if __name__ == "__main__":
    main()
