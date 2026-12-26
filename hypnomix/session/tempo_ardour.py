"""`hypnomix tempomap --follow` and `hypnomix breathe` on a HypnoDAW session: the tempo map they make, written as
tempo points (project/ardour_automation.py) into the open engine (--engine [URL], tempo_set_points: one undo step, and
one more for each new meter) or into a NEW .ardour snapshot in the session's folder (--apply NEW.ardour).

In HypnoDAW an audio region keeps its time when the tempo map changes, unless it follows the tempo (Follow
tempo, on an engine with live warp): then the engine re-places and re-stretches it with the map, heard at once, and
undo puts it back exactly. MIDI and regions placed in music time follow the bars. So:
  tempomap --follow   the bar grid follows a take played without a click; the take stays exactly as played (it must
                      not itself follow the tempo). One tempo a bar (or a beat, --per beat), a bar or more of steady
                      lead-in so the take's first bar line lands on a bar line; bar lines then land on the take's
                      within a millisecond or so. Other regions that follow the tempo stretch with the new map
  tempomap --conform  the take follows the grid: live warp anchors on its bar lines (or beats, --per beat), written
                      into the open engine (--engine, an engine with live warp), heard at once, one undo step. Bar
                      lines only keep the feel inside each bar exactly as played
  breathe             the grid (and MIDI) breathe: each section a little faster or slower, a ramp into it (the
                      --glide beats, a HypnoDAW ramp: linear per beat, as the plan is). Audio regions that
                      follow the tempo breathe with it; a region that keeps its time would not, so a session with such
                      regions needs --grid-only to say that is what you want
A region that follows the tempo is re-placed only by the engine, so a map is written into a new snapshot (--apply)
only when no region follows the tempo.
"""
import math
import sys
from pathlib import Path

import numpy as np

from hypnomix.project import ardour_automation as AA
from hypnomix.project import ardour_warp as AW


def is_session(src):
    from hypnomix import project as PJ
    src = Path(src)
    return (src.is_dir() and PJ.ardour_session(src) is not None) or src.suffix.lower() == ".ardour"


def take(src, track, which):
    """(project, track, clip) for the take on `track`."""
    from hypnomix import project as PJ
    from hypnomix.workflow import vocallevel_project as VP
    p = PJ.load(src)
    if not track:
        sys.exit("give the track the take is on: --track NAME")
    t = VP.find_track(p, track, prefix=True)
    if t is None:
        sys.exit(f"no track called {track!r} (the tracks are: {', '.join(x.name for x in p.tracks)})")
    clips = [c for c in t.clips if c.take is not None and c.take.path is not None]
    if not clips:
        sys.exit(f"no audio regions on {t.name!r}")
    if len(clips) > 1 and which is None:
        sys.exit(f"{t.name!r} has {len(clips)} regions: say which with --clip N (1 = first)")
    if which and not 1 <= which <= len(clips):       # --clip 5 of 2 raised IndexError; --clip -1 took the last one
        sys.exit(f"{t.name!r} has {len(clips)} region(s): --clip 1 to {len(clips)}")
    c = clips[(which or 1) - 1]
    if not Path(c.take.path).exists():
        sys.exit(f"audio file not found: {c.take.path}")
    return p, t, c


def _writer(a, p):
    """'engine' (the open engine, checked to have this session) or the snapshot path to write."""
    if getattr(a, "engine", None) is not None and a.apply:
        sys.exit("choose one: --engine (into the open session) or --apply NEW.ardour (a new snapshot)")
    if getattr(a, "engine", None) is not None:
        return "engine"
    if not a.apply:
        return None
    out = Path(a.apply)
    if out.suffix.lower() != ".ardour":
        sys.exit("--apply writes a new snapshot of this session: give it a name ending in .ardour")
    if str(out.parent) in ("", "."):
        out = Path(p.path).parent / out.name
    if out.resolve().parent != Path(p.path).resolve().parent:
        sys.exit(f"--apply: a snapshot lives in its session's folder: give a name only, or a path in {Path(p.path).parent}")
    if out.exists():
        sys.exit(f"{out.name} already exists: choose a new name (nothing is ever overwritten)")
    return out


def write_tempo_and_meters_file(p, pts, meters):
    """Write both `<Tempos>` and `<Meters>` into a HypnoDAW (7.0+) session snapshot (supports meter changes and x/8)."""
    import xml.etree.ElementTree as ET
    from hypnomix.project import ardour as AR
    root = p.native
    if AR.session_version(root) < 7000:
        raise ValueError("this session was saved by an older HypnoDAW (before 7.0): open and save it in HypnoDAW first")
    tm = root.find("TempoMap")
    if tm is None:
        raise ValueError("the session has no tempo map")
    mt = tm.find("MusicTimes")
    if mt is not None and len(mt):
        raise ValueError("the session has BBT markers: write its tempo map by hand")
    scps = int(AR.num(tm.get("superclocks-per-second"), 282240000)) or 282240000
    tempos = tm.find("Tempos")
    if tempos is None:
        tempos = ET.SubElement(tm, "Tempos")
    for old in list(tempos):
        tempos.remove(old)
    meters_list = list(meters) if meters else [dict(beat=0.0, bar=1, num=4, den=4)]
    at = AA.seconds(pts, [x["beat"] for x in pts])

    def bbt_at(q):
        cur = meters_list[0]
        for m in meters_list:
            if m["beat"] <= q + 1e-6:
                cur = m
            else:
                break
        qpb = cur["num"] * 4.0 / cur["den"]
        dq = max(0.0, q - cur["beat"])
        bars_add = int(math.floor(dq / qpb + 1e-6))
        rem_q = dq - bars_add * qpb
        beat_in_bar = int(round(rem_q * cur["den"] / 4.0)) + 1
        return f"{cur['bar'] + bars_add}|{beat_in_bar}|0"

    for i, (x, sec) in enumerate(zip(pts, at)):
        ramp = i + 1 < len(pts) and abs(x["bpm_end"] - x["bpm"]) > 1e-6
        omega = 0.0
        if ramp:
            q = pts[i + 1]["beat"] - x["beat"]
            s0, s1 = scps * 60.0 / x["bpm"], scps * 60.0 / x["bpm_end"]
            omega = (1.0 / s1 - 1.0 / s0) / q if q > 0 else 0.0
        q_whole = int(math.floor(x["beat"] + 1e-6))
        q_ticks = int(round((x["beat"] - q_whole) * AA.TICKS))
        ET.SubElement(tempos, "Tempo", {
            "npm": f"{x['bpm']:.12g}", "enpm": f"{(x['bpm_end'] if ramp else x['bpm']):.12g}", "note-type": "4",
            "type": "Ramped" if ramp else "Constant", "locked-to-meter": "0", "continuing": "0", "active": "1",
            "sclock": str(int(round(sec * scps))), "quarters": f"{q_whole}:{q_ticks}", "bbt": bbt_at(x["beat"]),
            "omega": repr(omega) if ramp else "0"})

    ms_el = tm.find("Meters")
    if ms_el is None:
        ms_el = ET.SubElement(tm, "Meters")
    for old in list(ms_el):
        ms_el.remove(old)
    m_secs = AA.seconds(pts, [m["beat"] for m in meters_list])
    for m, sec in zip(meters_list, m_secs):
        q_whole = int(math.floor(m["beat"] + 1e-6))
        q_ticks = int(round((m["beat"] - q_whole) * AA.TICKS))
        ET.SubElement(ms_el, "Meter", {
            "note-value": str(int(m["den"])), "divisions-per-bar": str(int(m["num"])),
            "sclock": str(int(round(sec * scps))), "quarters": f"{q_whole}:{q_ticks}",
            "bbt": f"{int(m['bar'])}|1|0"})
    p.tempo = pts[0]["bpm"]
    p.tempo_changes = len(pts)
    return len(pts)


def write(a, p, pts, bpb, what, meters=None):
    """The tempo points (and optional meter changes) into the engine or a new snapshot; 0 when written."""
    where = _writer(a, p)
    if where is None:
        print("\nnothing written: add --engine (the open session) or --apply \"NEW.ardour\".")
        return 0
    moving = AA.music_time_regions(p)
    if moving:
        print(f"  note: {len(moving)} region(s) placed in music time follow the bars: "
              + ", ".join(f"{t} ({r})" for t, r in moving[:6]) + (" …" if len(moving) > 6 else ""))
    fol, fixed = AW.following(p)
    if fol and where != "engine":
        sys.exit(f"nothing written: {len(fol)} audio region(s) follow the tempo, and only the engine re-places them with "
                 "a new map: write it into the open session with --engine")
    if fol:
        print(f"  note: {len(fol)} audio region(s) follow the tempo and stretch with the new map (heard at once; undo "
              f"puts them back exactly); {len(fixed)} keep their time")
    has_meters = bool(meters and (len(meters) > 1 or (meters[0]["num"], meters[0]["den"]) != (bpb, 4)))
    if where == "engine":
        from hypnomix.project import ardour_groups as AG
        try:
            eng = AG.Engine(a.engine or None)
            if not eng.has("tempo_get_map", "tempo_set_points"):
                sys.exit(f"the engine at {eng.url} does not answer, or has no tempo map tools (an older HypnoMix "
                         f"engine); {AG.WHERE_URL}")
            AG.require_open(eng, p.path)
            if has_meters and not eng.has("tempo_set_meter"):
                raise ValueError("this engine cannot change the meter, and the map needs it")
            r = AA.write_tempo_engine(eng, pts, bpb, meters if has_meters else None) or {}
            back = eng.call("tempo_get_map", {})
        except (AG.EngineError, ValueError) as e:
            sys.exit(f"nothing written: {e}")
        n = len(back.get("tempos") or [])
        moved = r.get("followRegions") or [] if isinstance(r, dict) else []
        far = sum(1 for x in moved if isinstance(x, dict) and x.get("outOfRange"))
        steps = int(r.get("undoSteps") or 1) if isinstance(r, dict) else 1
        took = "one undo step" if steps == 1 else (f"{steps} undo steps, one for each new time signature and one for the "
                                                   f"tempos (undo {steps} times to take it all back)")
        print(f"wrote {what} into the open session: {n} tempo point(s), "
              f"{sum(1 for x in back.get('tempos') or [] if x.get('ramped'))} ramp(s), {took}. {AG.APP_NOTICES}."
              + (f"\n  {len(moved)} region(s) that follow the tempo were re-placed and re-stretched" if moved else "")
              + (f"; {far} of them stretch past the engine's range (check them by ear)" if far else ""))
        return 0
    from hypnomix.project import ardour_edit as AE
    try:
        if has_meters:
            write_tempo_and_meters_file(p, pts, meters)
        else:
            AA.write_tempo_file(p, pts, bpb)
    except ValueError as e:
        sys.exit(f"nothing written: {e}")
    AE.save(p, where)
    errs = AE.check(p.path, where, tempo=True)
    if errs:
        from hypnomix.project import rpp
        bad = rpp.free_name(where.with_name(where.stem + " (BROKEN, do not open).ardour.txt"))     # never over an earlier one
        where.replace(bad)
        print(f"check FAILED: the written snapshot is not sound. Renamed to {bad.name}; keep using the original.")
        for e in errs:
            print(f"  {e}")
        return 1
    print(f"wrote {where}: {what}, {len(pts)} tempo point(s), "
          f"{sum(1 for x in pts if abs(x['bpm_end'] - x['bpm']) > 1e-6)} ramp(s)"
          + (f", {len(meters)} meter(s)" if has_meters else "") + "; structure check OK")
    return 0


def lead_in(lead, num, den, bpm):
    """What comes before the first bar line of the music, `lead` seconds into the song: (bars, their meter (num, den),
    their tempo). Whole bars at about the tempo of the music where they fit. Music that starts at once has no room for a
    whole bar (one bar in 0.3 s would be 800 BPM): then the first bar is a short one, a few beats or a part of a beat."""
    if lead <= 0.01:
        return 0, (num, den), bpm
    whole = num * 4.0 / den
    bars = max(1, int(round(lead * bpm / 60.0 / whole)))
    while bars * whole * 60.0 / lead < 20.0:
        bars += 1
    while bars > 1 and bars * whole * 60.0 / lead > 400.0:
        bars -= 1
    v = bars * whole * 60.0 / lead
    if v <= 400.0:
        return bars, (num, den), v
    for d in (den, 8, 16, 32, 64):
        if d < den:
            continue
        n = min(num - 1 if d == den else 1, max(1, int(round(lead * bpm / 60.0 * d / 4.0))))
        v = n * 240.0 / d / lead
        if n and v <= 400.0:
            return 1, (n, d), v
    return 0, (num, den), bpm


# ---------------------------------------------------------------- tempomap --follow
def follow(a, p, t, clip, m):
    """The bar grid follows the take (it stays as played)."""
    if a.conform and a.follow:
        sys.exit("choose one of --conform and --follow")
    if a.conform:
        if t is None or clip is None:
            sys.exit("--conform on a HypnoDAW session needs --track NAME")
        return conform(a, p, t, clip, m)
    want_write = bool(a.follow or a.apply or getattr(a, "engine", None) is not None)
    if not want_write:
        print("\nnothing written. Add --follow with --engine or --apply NEW.ardour (see -h).")
        return 0
    if m["snapped"] < 0.5 and not a.anyway:
        sys.exit("not written: the tempo map is mostly guesswork (see above). Fix it with --bpm / --half / --double / "
                 "--downbeat, or add --anyway if the click check really sounds right.")
    if p.tempo_changes > 1 and not a.replace_tempo:
        sys.exit("the session already has a tempo map with changes: add --replace-tempo to replace it")
    if clip is not None and (clip.warp or {}).get("follow"):
        sys.exit(f"{t.name!r}: the take follows the tempo, so a map made from it would move it as it is written. Switch "
                 "Follow tempo off for it first (the clip detail in HypnoDAW, or the Assistant)")
    res_map = m.get("map")
    real_bars = [b for b in (res_map.get("bars") or []) if b.get("kind") == "bar"] if res_map else []
    offset_s = (float(clip.start) - float(clip.take.offset)) if (clip is not None and clip.take is not None) else 0.0
    if res_map and real_bars and res_map.get("steady") and len(res_map.get("meters") or []) <= 1:
        bpm0 = round(float(res_map["bpm"]), 2)
        num0, den0 = int(real_bars[0]["num"]), int(real_bars[0]["den"])
        first = next((float(b["start"]) + offset_s for b in real_bars if float(b["start"]) + offset_s >= -0.02), 0.0)
        bars_in, (n1, d1), v1 = lead_in(first if first > 0.02 else 0.0, num0, den0, bpm0)
        q1 = n1 * 4.0 / d1
        if bars_in and (n1, d1) == (num0, den0) and abs(bars_in * q1 * 60.0 / bpm0 - first) < 0.01:
            bars_in = 0                                    # the bars before the music have its tempo: one tempo from the start
        pts = [dict(beat=0, bpm=bpm0, bpm_end=bpm0)]
        meters = [dict(beat=0.0, bar=1, num=num0, den=den0)]
        if bars_in:
            at = bars_in * q1
            pts = [dict(beat=0, bpm=round(v1, 4), bpm_end=round(v1, 4)), dict(beat=at, bpm=bpm0, bpm_end=bpm0)]
            if (n1, d1) != (num0, den0):
                meters = [dict(beat=0.0, bar=1, num=n1, den=d1), dict(beat=at, bar=bars_in + 1, num=num0, den=den0)]
        who = t.name if t is not None else Path(p.path).stem
        print(f"\nfollow: fixed grid — one tempo {bpm0:.2f} BPM ({num0}/{den0})"
              + (f" from bar {bars_in + 1}, where the music starts" if bars_in else "") + "; audio stays exactly as played")
        return write(a, p, pts, num0, f"a steady tempo map ({bpm0:.2f} BPM) for {who}", meters=meters)

    # Rich bar-by-bar map with meter changes when available
    if res_map and len(real_bars) >= 2 and (len(res_map.get("meters") or []) > 1 or real_bars[0]["den"] != 4 or clip is None):
        in_bars = [b for b in real_bars if clip is None or (clip.start - 0.02 <= b["start"] + offset_s <= clip.end + 0.02)]
        if len(in_bars) >= 2:
            num0, den0 = int(in_bars[0]["num"]), int(in_bars[0]["den"])
            lead = float(in_bars[0]["start"] + offset_s)
            bpm0 = float(np.clip(in_bars[0]["bpm"], 20.0, 400.0))
            K, (num0, den0), bpm0 = lead_in(lead if lead > 0.02 else 0.0, num0, den0, bpm0)
            q_cur = K * num0 * 4.0 / den0
            bar_cur = K + 1
            pts = [dict(beat=0.0, bpm=round(bpm0, 4), bpm_end=round(bpm0, 4))] if K else []
            meters = [dict(beat=0.0, bar=1, num=num0, den=den0)]
            prev_m = (num0, den0)
            for b in in_bars:
                num, den = int(b["num"]), int(b["den"])
                qb = num * 4.0 / den
                dur_b = max(0.08, float(b["end"]) - float(b["start"]))
                v = float(np.clip(qb * 60.0 / dur_b, 20.0, 400.0))
                if (num, den) != prev_m:
                    meters.append(dict(beat=round(q_cur, 4), bar=bar_cur, num=num, den=den))
                    prev_m = (num, den)
                if not pts or abs(pts[-1]["bpm"] - v) > 1e-4:
                    pts.append(dict(beat=round(q_cur, 4), bpm=round(v, 4), bpm_end=round(v, 4)))
                q_cur += qb
                bar_cur += 1
            who = t.name if t is not None else Path(p.path).stem
            print(f"\nfollow: {len(in_bars)} bars ({len(pts)} tempo point(s), {len(meters)} meter(s)), "
                  f"{K} bar(s) of lead-in; audio stays exactly as played")
            return write(a, p, pts, num0, f"a tempo map that follows {who}", meters=meters)

    bpb = a.bpb
    beats = np.asarray(m["beats"], dtype=float)
    T = clip.start + (beats - clip.take.offset)                       # where each beat plays in the session
    inside = [i for i in range(m["down"], len(beats), bpb) if clip.start - 0.02 <= T[i] <= clip.end + 0.02]
    if len(inside) < 2:
        sys.exit("fewer than one full bar of the take lies inside the region")
    d, e = inside[0], inside[-1]
    nbars = (e - d) // bpb
    step = bpb if a.per != "beat" else 1
    idx = list(range(d, e + 1, step))
    tempos = [step * 60.0 / (T[j] - T[i]) for i, j in zip(idx[:-1], idx[1:])]
    if not all(20 <= v <= 400 for v in tempos):
        sys.exit("a bar of the take reads outside 20-400 BPM: check the map with --click first")
    lead = float(T[d])
    K, (n1, d1), bpm0 = lead_in(lead, bpb, 4, tempos[0])
    q0 = K * n1 * 4.0 / d1                                            # quarter notes before the take's first bar line
    line = []
    for n, v in enumerate(tempos):
        b0 = n * step
        line += [(b0, line[-1][1])] if line else []
        line += [(b0, v), (b0 + step, v)]
    pts = [dict(x, beat=x["beat"] + q0) for x in AA.from_beats(line, bpb)]
    if K and abs(pts[0]["bpm"] - bpm0) > 1e-6:
        pts.insert(0, dict(beat=0, bpm=bpm0, bpm_end=bpm0))
    pts[0]["beat"] = 0
    meters = [dict(beat=0.0, bar=1, num=n1, den=d1)]
    if (n1, d1) != (bpb, 4):
        meters.append(dict(beat=q0, bar=K + 1, num=bpb, den=4))
    got = np.array(AA.seconds(pts, [q0 + k * bpb for k in range(nbars + 1)]))
    want = T[d:e + 1:bpb][:nbars + 1]
    err = float(np.abs(got - want).max()) * 1000
    print(f"\nfollow: one tempo a {a.per} over {nbars} bars ({min(tempos):.1f} to {max(tempos):.1f} BPM), "
          f"{K} bar(s) of lead-in at {bpm0:.2f} BPM; the take's first bar line is bar {K + 1}; bar lines land within "
          f"{err:.1f} ms of the take's. The take itself stays exactly as played")
    return write(a, p, pts, bpb, f"a tempo map that follows {t.name}", meters=meters)


# ---------------------------------------------------------------- tempomap --conform
def conform_anchors(beats, down, bpb, per, start, end, offset, tempo):
    """Live warp anchors [(source seconds, session seconds)] that put the take's bar lines (or beats) on the grid of
    one steady tempo: its first full bar inside the region moves to the nearest bar line, every later bar line (or
    beat) to the grid's. Between anchors the take plays as played, stretched evenly; with bar lines only the feel
    inside each bar stays exactly as played. Returns (anchors, first bar index, shift seconds, played BPM)."""
    beats = np.asarray(beats, dtype=float)
    T = start + (beats - offset)                                      # where each beat plays now
    bars = [i for i in range(down, len(beats), bpb) if start + 1e-4 <= T[i] <= end - 1e-4]
    if len(bars) < 2:
        raise ValueError("fewer than one full bar of the take lies inside the region")
    d, e = bars[0], bars[-1]
    spb, bar = 60.0 / tempo, bpb * 60.0 / tempo
    g0 = round(T[d] / bar) * bar
    if g0 < start - 1e-9:
        g0 += bar
    step = bpb if per == "bar" else 1
    idx = list(range(d, e + 1, step))
    anchors = [(float(beats[i]), float(g0 + (i - d) * spb)) for i in idx]
    anchors = [(s, g) for s, g in anchors if start - 1e-9 <= g <= end - 1e-4]
    if len(anchors) < 2:
        raise ValueError("the take's bar lines would move outside the region: trim or move it so a bar of room is left")
    played = bpb * 60.0 * ((e - d) // bpb) / (beats[e] - beats[d])
    return anchors, int(round(g0 / bar)), float(g0 - T[d]), float(played)


def conform(a, p, t, clip, m):
    """The take follows the grid: live warp anchors written into the open engine (one undo step, heard at once)."""
    from hypnomix.project import ardour_groups as AG
    if a.apply or getattr(a, "engine", None) is None:
        sys.exit("--conform warps the take in the open session, heard at once: use --engine (it is not written into "
                 "a snapshot)")
    if m["snapped"] < 0.5 and not a.anyway:
        sys.exit("not written: the tempo map is mostly guesswork (see above). Fix it with --bpm / --half / --double / "
                 "--downbeat, or add --anyway if the click check really sounds right.")
    if clip.warp:
        sys.exit(f"{t.name!r}: the take is warped already ({'follows the tempo' if clip.warp.get('follow') else clip.warp['engine']}): "
                 "clear its warp first (the Assistant), so the bar lines are read from the audio as played")
    if p.tempo_changes > 1:
        sys.exit("--conform puts the take on one steady tempo, and this session has a tempo map with changes: use "
                 "--follow, or make the tempo steady first")
    try:
        anchors, bar0, shift, played = conform_anchors(m["beats"], m["down"], a.bpb, a.per, clip.start, clip.end,
                                                       clip.take.offset, float(p.tempo))
    except ValueError as e:
        sys.exit(f"nothing written: {e}")
    try:
        eng = AG.Engine(a.engine or None)
        schemas = eng.tool_schemas()
        if not AW.live(eng, schemas):
            sys.exit(f"the engine at {eng.url} does not answer, or has no live warp (an older HypnoMix engine): "
                     f"--conform needs it; --follow works without it. {AG.WHERE_URL}")
        if AG.require_open(eng, p.path):
            sys.exit("the open session has unsaved changes: save it in HypnoDAW first, so the take read here is "
                     "the one the engine plays")
        rid, how, r = AW.set_anchors(eng, AW.region_id(clip), anchors, mode=getattr(a, "warp_mode", None) or "crisp",
                                     is_live=True)
    except (AG.EngineError, ValueError) as e:
        sys.exit(f"nothing written: {e}")
    stretch = (float(p.tempo) / played - 1) * 100
    print(f"\nconform: {len(anchors)} live warp anchors (one per {a.per}) on {t.name}; the take plays "
          f"{abs(stretch):.1f}% {'faster' if stretch > 0 else 'slower'} than played, its first full bar on bar "
          f"{bar0 + 1} ({shift * 1000:+.0f} ms). Heard at once (nothing rendered), one undo step; the region keeps its "
          f"place and id. {AG.APP_NOTICES}."
          + ("" if abs(stretch) < 8 else "\n  a big stretch: consider setting the session's tempo near the take's"))
    return 0


# ---------------------------------------------------------------- breathe
def breathe(a, src):
    from hypnomix import project as PJ
    from hypnomix.session import breathe as BR
    from hypnomix.session import beats as B
    p = PJ.load(src)
    tempo, bpb = float(p.tempo), int(round(p.beats_per_bar or 4))
    if p.tempo_changes > 1 and not a.replace_tempo:
        sys.exit("this session already has a tempo map with changes: add --replace-tempo to replace it")
    end = float(np.ceil(p.end() * tempo / 60.0 / bpb) * bpb)
    if end <= 0:
        sys.exit("no regions in the session")
    if a.sections:
        secs, how = BR.from_text(a.sections, bpb), "the sections you gave"
    elif a.mix:
        secs, how = BR.from_mix(a.mix, tempo, bpb), "sections found in the mix (louder = pushed, quieter = relaxed)"
    else:
        secs, how = [], ""
    if not secs:
        sys.exit("no sections to work from: give --sections \"17-32:+1.5, ...\" or pass --mix")
    secs = [(b0, min(b1, end), round(float(np.clip(p_ * a.amount, BR.LO, BR.HI)), 2), n) for b0, b1, p_, n in secs if b0 < end]
    glide = max(1.0, float(round(a.glide)))                           # tempo points sit on beats
    line = BR.build_points(secs, tempo, end, glide, a.ritard, bpb)
    try:
        pts = AA.from_beats(line, bpb)
    except ValueError as e:
        sys.exit(str(e))
    old_len, new_len = end * 60.0 / tempo, AA.seconds(pts, [end])[0]
    print(f"{Path(p.path).name}: {tempo:g} BPM, {end / bpb:.0f} bars; from {how}\n")
    print(f"{'bars':>10}  {'change':>7}  {'tempo':>7}  section")
    for b0, b1, pc, n in secs:
        print(f"{b0 / bpb + 1:>4.0f}-{b1 / bpb:<5.0f}  {pc:>+6.1f}%  {tempo * (1 + pc / 100):>7.2f}  {n}")
    if a.ritard:
        print(f"{'last bar':>10}  {-a.ritard:>+6.1f}%  (slows into the ending)")
    print(f"\nramp into each section over {glide:g} beats; the grid becomes {abs(new_len - old_len):.1f} s "
          f"{'shorter' if new_len < old_len else 'longer'} ({old_len:.1f} → {new_len:.1f} s)")
    audio = sum(1 for t in p.tracks if t.kind == "audio" for c in t.clips if c.take is not None and c.take.path is not None)
    if a.preview:
        if not a.mix:
            sys.exit("--preview needs --mix (the bounce to bend)")
        if Path(a.preview).exists():
            sys.exit(f"{Path(a.preview).name} already exists: choose a new name for --preview (nothing is ever overwritten)")
        import soundfile as sf
        y, sr = B.load(a.mix)
        grid = np.arange(0, min(end, len(y) / sr * tempo / 60.0) + 1e-9, 0.5)
        pairs = list(zip(grid * 60.0 / tempo, B.beat_seconds(line, tempo, grid)))
        sf.write(a.preview, B.warp_render(y, sr, pairs, crisp=False), sr, subtype="PCM_24")
        print(f"\npreview → {a.preview}\n  (the bounce bent along the new tempo: how it breathes when every audio "
              "region follows the tempo; a region that keeps its time does not)")
    fol, fixed = AW.following(p)
    if (a.apply or getattr(a, "engine", None) is not None) and fixed and not a.grid_only:
        sys.exit(f"\nnot written: {len(fixed)} of the {audio} audio region(s) keep their time when the tempo changes, "
                 "so they would not breathe; only the bar grid, MIDI"
                 + (f" and the {len(fol)} region(s) that follow the tempo" if fol else "") + " would. Make them follow "
                 "the tempo (Follow tempo in HypnoDAW's clip detail, on an engine with live warp) or add "
                 "--grid-only to write the tempo map anyway.")
    return write(a, p, pts, bpb, "the breathing tempo map")
