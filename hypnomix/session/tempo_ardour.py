"""`hypnomix tempomap --follow` and `hypnomix breathe` on a HypnoMix Studio session: the tempo map they make, written as
tempo points (project/ardour_automation.py) into the open engine (--engine [URL], tempo_set_points: one undo step)
or into a NEW .ardour snapshot in the session's folder (--apply NEW.ardour).

In HypnoMix Studio an audio region keeps its time when the tempo map changes, unless it follows the tempo (Follow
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
                      --glide beats, a HypnoMix Studio ramp: linear per beat, as the plan is). Audio regions that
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


def write(a, p, pts, bpb, what):
    """The tempo points into the engine or a new snapshot; 0 when written."""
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
    if where == "engine":
        from hypnomix.project import ardour_groups as AG
        try:
            eng = AG.Engine(a.engine or None)
            if not eng.has("tempo_get_map", "tempo_set_points"):
                sys.exit(f"the engine at {eng.url} does not answer, or has no tempo map tools (an older HypnoMix "
                         f"engine); {AG.WHERE_URL}")
            AG.require_open(eng, p.path)
            r = AA.write_tempo_engine(eng, pts, bpb) or {}
            back = eng.call("tempo_get_map", {})
        except (AG.EngineError, ValueError) as e:
            sys.exit(f"nothing written: {e}")
        n = len(back.get("tempos") or [])
        moved = r.get("followRegions") or [] if isinstance(r, dict) else []
        far = sum(1 for x in moved if isinstance(x, dict) and x.get("outOfRange"))
        print(f"wrote {what} into the open session: {n} tempo point(s), "
              f"{sum(1 for x in back.get('tempos') or [] if x.get('ramped'))} ramp(s), one undo step. {AG.APP_NOTICES}."
              + (f"\n  {len(moved)} region(s) that follow the tempo were re-placed and re-stretched" if moved else "")
              + (f"; {far} of them stretch past the engine's range (check them by ear)" if far else ""))
        return 0
    from hypnomix.project import ardour_edit as AE
    try:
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
          f"{sum(1 for x in pts if abs(x['bpm_end'] - x['bpm']) > 1e-6)} ramp(s); structure check OK")
    return 0


# ---------------------------------------------------------------- tempomap --follow
def follow(a, p, t, clip, m):
    """The bar grid follows the take (it stays as played)."""
    if a.conform and a.follow:
        sys.exit("choose one of --conform and --follow")
    if a.conform:
        return conform(a, p, t, clip, m)
    if not a.follow:
        print("\nnothing written. Add --follow with --engine or --apply NEW.ardour (see -h).")
        return 0
    if m["snapped"] < 0.5 and not a.anyway:
        sys.exit("not written: the tempo map is mostly guesswork (see above). Fix it with --bpm / --half / --double / "
                 "--downbeat, or add --anyway if the click check really sounds right.")
    if p.tempo_changes > 1 and not a.replace_tempo:
        sys.exit("the session already has a tempo map with changes: add --replace-tempo to replace it")
    if (clip.warp or {}).get("follow"):
        sys.exit(f"{t.name!r}: the take follows the tempo, so a map made from it would move it as it is written. Switch "
                 "Follow tempo off for it first (the clip detail in HypnoMix Studio, or the Assistant)")
    bpb = a.bpb
    beats = np.asarray(m["beats"], dtype=float)
    T = clip.start + (beats - clip.take.offset)                       # where each beat plays in the session
    inside = [i for i in range(m["down"], len(beats), bpb) if clip.start - 0.02 <= T[i] <= clip.end + 0.02]
    if len(inside) < 2:
        sys.exit("fewer than one full bar of the take lies inside the region")
    d, e = inside[0], inside[-1]
    nbars = (e - d) // bpb
    step = bpb if a.per == "bar" else 1
    idx = list(range(d, e + 1, step))
    tempos = [step * 60.0 / (T[j] - T[i]) for i, j in zip(idx[:-1], idx[1:])]
    if not all(20 <= v <= 400 for v in tempos):
        sys.exit("a bar of the take reads outside 20-400 BPM: check the map with --click first")
    lead = float(T[d])
    K, bpm0 = 0, tempos[0]
    if lead > 0.01:
        K = max(1, int(round(lead / (bpb * 60.0 / tempos[0]))))
        while K > 1 and K * bpb * 60.0 / lead > 400:
            K -= 1
        bpm0 = K * bpb * 60.0 / lead
        while bpm0 < 20:
            K += 1
            bpm0 = K * bpb * 60.0 / lead
    line = [(0.0, bpm0)]
    for n, v in enumerate(tempos):
        b0 = K * bpb + n * step
        line += [(b0, line[-1][1]), (b0, v), (b0 + step, v)]
    pts = AA.from_beats(line, bpb)
    got = np.array(AA.seconds(pts, [K * bpb + k * bpb for k in range(nbars + 1)]))
    want = T[d:e + 1:bpb][:nbars + 1]
    err = float(np.abs(got - want).max()) * 1000
    print(f"\nfollow: one tempo a {a.per} over {nbars} bars ({min(tempos):.1f} to {max(tempos):.1f} BPM), "
          f"{K} bar(s) of lead-in at {bpm0:.2f} BPM; the take's first bar line is bar {K + 1}; bar lines land within "
          f"{err:.1f} ms of the take's. The take itself stays exactly as played")
    return write(a, p, pts, bpb, f"a tempo map that follows {t.name}")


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
            sys.exit("the open session has unsaved changes: save it in HypnoMix Studio first, so the take read here is "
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
                 "the tempo (Follow tempo in HypnoMix Studio's clip detail, on an engine with live warp) or add "
                 "--grid-only to write the tempo map anyway.")
    return write(a, p, pts, bpb, "the breathing tempo map")
