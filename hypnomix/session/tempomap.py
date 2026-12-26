#!/usr/bin/env python3
"""Map the tempo of a song or take played without a click (mix, bounce, or multitrack Live / HypnoDAW / REAPER project).

  hypnomix tempomap SONG.wav [--click CHECK.wav] [--unsure-click UNSURE.wav] [--json OUT.json]
  hypnomix tempomap SET.als [--track "Drums" | --guide "Drums"] --follow --apply "SET (tempo map).als"
  hypnomix tempomap SET.als --track "Drums" --conform --apply "SET (conformed).als" [--preview OUT.wav]
  hypnomix tempomap SESSION.ardour [--track "Drums" | --guide "Drums"] --follow (--engine [URL] | --apply "NEW.ardour")
  hypnomix tempomap SESSION.ardour --track "Drums" --conform --engine [URL] [--warp-mode crisp]
  hypnomix tempomap PROJECT.rpp [--track "Drums" | --guide "Drums"] --follow --apply "PROJECT (tempo map).rpp"
  hypnomix tempomap SONG.wav --live [--feel tight|relaxed] [--json OUT.json]

Follows human tempo changes (drift, section changes, accelerando/ritardando, fermatas, free-time passages,
meter changes, odd bars, pickups, 3/4, 6/8, 7/8). Fixed-grid songs get one tempo exact to 0.01 BPM.

Check it by ear first: --click writes the audio with a click on every beat (high click = bar line, silent in
free time), and --unsure-click writes a short file with only the low-confidence spots. Correct with
--downbeat SECONDS, --double, --half, --meter N/D, --bpm or --fixes JSON before applying.

Modes when writing to a project (--follow is the default when --apply or --engine is given):
  --follow    the DAW's bar grid follows the players; audio is never stretched (human-first).
  --conform   warp / stretch markers put one take onto the project's steady grid.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.core import args as A
from hypnomix.session import beats as B, tempo_evidence as TE, tempo_solve as TS


def _parse_meter(text):
    if not text or str(text).strip().lower() == "auto":
        return None
    parts = str(text).strip().split("/")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"meter must be 'auto' or NUM/DEN such as 4/4, 3/4, 6/8 (got {text!r})")
    num, den = int(parts[0]), int(parts[1])
    if not (1 <= num <= 32 and den in (1, 2, 4, 8, 16)):
        raise ValueError(f"unsupported meter {num}/{den}")
    return (num, den)


def describe(m, name):
    res = m.get("map")
    bars = m["bars"]
    if res:
        real_bars = [b for b in res["bars"] if b["kind"] == "bar"]
        print(f"{name}: {len(res['beats'])} beats, {len(real_bars)} full bars, {res['duration']:.1f} s")
        if res["steady"]:
            print(f"  tempo: fixed grid at {res['bpm']:.2f} BPM (one steady tempo)")
        else:
            print(f"  tempo: median {res['bpm']:.1f} BPM; bars range {res['bpm_lo']:.1f} to {res['bpm_hi']:.1f} "
                  f"(wanders {res['wander_pct']:.1f}% between slow and fast bars; resolution: {res['resolution']})")
        print(f"  {m['snapped'] * 100:.0f}% of beats sit on a real hit; confidence: beats {res['confidence']['beats'] * 100:.0f}%, "
              f"bars {res['confidence']['bars'] * 100:.0f}%")
        if res["meters"]:
            if len(res["meters"]) == 1:
                mt = res["meters"][0]
                print(f"  meter: {mt['num']}/{mt['den']}")
            else:
                txt = ", ".join(f"{mt['num']}/{mt['den']} (bar {mt['bar']})" for mt in res["meters"][:6])
                print(f"  meters: {txt}")
        if res["free"]:
            ftxt = ", ".join(f"{f['start']:.1f}–{f['end']:.1f} s ({f['reason']})" for f in res["free"][:5])
            print(f"  free time: {ftxt}")
        if len(res.get("tracks") or []) > 1:
            ttxt = ", ".join(f"{tr['name']} ({tr['weight']:.2f})" for tr in res["tracks"][:6])
            print(f"  tracks used: {ttxt}")
        unsure = res["confidence"].get("unsure_bars") or []
        if unsure:
            print(f"  unsure bars ({len(unsure)}): {', '.join(str(i) for i in unsure[:10])}"
                  + (" …" if len(unsure) > 10 else "") + " — check with --click or --unsure-click")
        for alt in (res.get("alternatives") or [])[:3]:
            print(f"    bar {alt['bar']} ({alt['t']:.2f} s): {alt['current']} ({alt['sure'] * 100:.0f}% sure); "
                  f"second best: {alt['alternative']}")
        for rline in res.get("reasons") or []:
            print(f"  · {rline}")
    else:
        print(f"{name}: {len(m['beats'])} beats, {max(0, len(bars) - 1)} full bars, {m['duration']:.1f} s")
        print(f"  tempo: median {m['bpm']:.1f} BPM; bars range {m['lo']:.1f} to {m['hi']:.1f} "
              f"(wanders {m['wander_pct']:.1f}% between the slow and fast bars)")
        print(f"  {m['snapped'] * 100:.0f}% of beats sit on a real hit; the rest are filled in between hits")
    if m["snapped"] < 0.5:
        print("  !! fewer than half the beats sit on a hit: this map is mostly guesswork. The take may not be "
              "rhythmic enough to follow (sustained notes, a voice), or the tempo was read wrong: try --bpm, "
              "--half or --double, and check with --click before using it.")
    if len(m["bar_bpm"]):
        n = len(m["bar_bpm"])
        step = max(1, n // 16)
        print("  bar: BPM   " + "  ".join(f"{i + 1}:{m['bar_bpm'][i]:.0f}" for i in range(0, n, step)))


def one_clip(root, track, which):
    from hypnomix.session import automation as aa
    t = aa.find_track(root, track)
    clips = B.clips_of(t)
    if not clips:
        sys.exit(f"no audio clips in the Arrangement on {track!r}")
    if len(clips) > 1 and which is None:
        sys.exit(f"{track!r} has {len(clips)} clips: say which with --clip N (1 = first)")
    if which and not 1 <= which <= len(clips):
        sys.exit(f"{track!r} has {len(clips)} clip(s): --clip 1 to {len(clips)}")
    c = clips[(which or 1) - 1]
    return t, c, clips


def _als_tracks_audio(root, src_parent, tempo):
    """Collect [(track_name, mono_at_SR, start_sec)] for every active audio track in a Live set."""
    from hypnomix.session import smooth as sm
    out = []
    for tr in root.find(".//Tracks") or []:
        if tr.tag != "AudioTrack":
            continue
        spk = tr.find("./DeviceChain/Mixer/Speaker/Manual")
        if spk is not None and spk.get("Value") == "false":
            continue
        name = (tr.find("./Name/EffectiveName").get("Value") if tr.find("./Name/EffectiveName") is not None else "Track")
        clips = B.clips_of(tr)
        segs = []
        for c in clips:
            ci = sm.clip_info(c, src_parent, tempo)
            if not ci["path"].exists():
                continue
            start_s = float(ci["start"]) * 60.0 / tempo
            dur_s = max(0.1, (float(ci["end"]) - float(ci["start"])) * 60.0 / tempo)
            y, _ = TE.read_mono(ci["path"], seconds=dur_s)
            segs.append((start_s, y))
        if not segs:
            continue
        end_n = max(int(round(s * TE.SR)) + len(y) for s, y in segs)
        buf = np.zeros(end_n, dtype=np.float32)
        for s, y in segs:
            a = int(round(max(0.0, s) * TE.SR))
            buf[a:a + len(y)] += y
        if np.any(buf != 0):
            out.append((name, buf, 0.0))
    return out


def _load_audio_for_click(audio_or_tracks):
    if isinstance(audio_or_tracks, (list, tuple)):
        n = max(int(round(at * TE.SR)) + len(y) for _, y, at in audio_or_tracks)
        mix = np.zeros(n, dtype=np.float32)
        for _, y, at in audio_or_tracks:
            a = int(round(at * TE.SR))
            mix[a:a + len(y)] += y
        top = float(np.abs(mix).max())
        if top > 0.9:
            mix = mix * (0.9 / top)
        return mix[:, None], TE.SR
    return B.load(audio_or_tracks)


def _guide_name(guide, audio, label):
    """The guide as the project spells it. A name that is not there ends the command: the map would come from all the
    tracks, and nobody would know."""
    if guide is None or not isinstance(audio, (list, tuple)):
        return guide
    names = [t[0] for t in audio]
    same = [n for n in names if n == guide] or [n for n in names if n.casefold() == guide.casefold()]
    if not same:
        sys.exit(f"no track named {guide!r} with audio in {label}. The tracks: {', '.join(dict.fromkeys(names))}")
    return same[0]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hypnomix tempomap", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="an audio file, or a Live set (.als), HypnoDAW session (.ardour) or REAPER project (.rpp)")
    ap.add_argument("--track", help="one track to map (omit to map the whole project from its rhythmic tracks)")
    ap.add_argument("--guide", help="in a multitrack project, name the track that leads the tempo")
    ap.add_argument("--clip", type=int)
    ap.add_argument("--bpb", type=int, default=None, help="beats per bar (optional; prefer --meter)")
    ap.add_argument("--meter", default="auto", help="time signature: 'auto' (default) or NUM/DEN such as 4/4, 3/4, 6/8, 7/8")
    ap.add_argument("--free-time", choices=("auto", "off"), default="auto", help="detect free-time / rubato passages (default: auto)")
    ap.add_argument("--bpm", type=A.number(20, 400), help="a hint for the tempo")
    ap.add_argument("--downbeat", type=float, metavar="SECONDS", help="where a bar line is, in seconds into the file")
    ap.add_argument("--double", action="store_true", help="the beat is twice as fast as found")
    ap.add_argument("--half", action="store_true", help="the beat is half as fast as found")
    ap.add_argument("--fixes", metavar="JSON", help="path to JSON list of corrections (one/bar/beat/taps/scale/meter/free)")
    ap.add_argument("--separate", action="store_true", help="use optional stem separation purely for measuring a mix (never in the song)")
    ap.add_argument("--live", action="store_true", help="run the causal real-time tempo follower over the audio instead of offline mapping")
    ap.add_argument("--feel", choices=("tight", "relaxed"), default="tight", help="with --live: tight or relaxed follow")
    ap.add_argument("--click", metavar="OUT.wav", help="write the audio with a click on every beat (high = bar line, silent in free time)")
    ap.add_argument("--unsure-click", metavar="OUT.wav", help="write a second short check file with only the low-confidence spots")
    ap.add_argument("--json", metavar="OUT.json")
    ap.add_argument("--conform", action="store_true", help="warp / stretch the take onto the project's steady grid")
    ap.add_argument("--follow", action="store_true", help="make the project's grid follow the players (default when applying)")
    ap.add_argument("--per", choices=("auto", "bar", "beat"), default="auto", help="tempo point spacing: auto (default), bar, or beat")
    ap.add_argument("--set-tempo", action="store_true", help="with --conform: also set the set's tempo to the take's median")
    ap.add_argument("--warp-mode", choices=("crisp", "mixed", "smooth"), default="crisp",
                    help="HypnoDAW --conform: crisp (drums), mixed (guitars/keys/bass), or smooth (vocals/pads)")
    ap.add_argument("--replace-tempo", action="store_true", help="with --follow: replace tempo automation that is already there")
    ap.add_argument("--preview", metavar="OUT.wav", help="with --conform: render the conformed take with a click, without Live")
    ap.add_argument("--anyway", action="store_true", help="use a tempo map that looks unreliable")
    ap.add_argument("--apply", metavar="NEW_PROJECT")
    ap.add_argument("--engine", nargs="?", const="", metavar="URL",
                    help="HypnoDAW: write the tempo map into the open HypnoMix engine (one undo step, and one more for each new time signature)")
    from hypnomix.session import liveversion as LV
    LV.add_force_flag(ap)
    a = ap.parse_args(argv)

    if a.bpb is not None and a.bpb < 1:
        ap.error("--bpb must be 1 or more")
    try:
        meter = _parse_meter(a.meter)
    except ValueError as e:
        ap.error(str(e))
    if meter is None and a.bpb is not None:
        meter = (a.bpb, 4)

    src = Path(a.source)
    if a.live:
        from hypnomix.session import tempo_follow as TF
        rep = TF.follow_file(str(src), feel=a.feel)
        print(f"{src.name} (live follow, {a.feel}): {rep['bpm']:.1f} BPM median, {len(rep['beats'])} beats, "
              f"locked {rep['locked_pct']:.0f}% of the time")
        if a.json:
            Path(a.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
        return 0

    fixes = []
    if a.fixes:
        try:
            fixes = TS._norm_fixes(json.loads(Path(a.fixes).read_text(encoding="utf-8")))
        except FileNotFoundError:
            sys.exit(f"There is no file {a.fixes}: --fixes wants the .json file with your corrections.")
        except (OSError, ValueError, TypeError, KeyError, IndexError):
            sys.exit(f"Can't read {a.fixes} as corrections: --fixes wants a .json file, for example "
                     '{"meter": [3, 4], "bpm": 92}.')

    mult = 2.0 if a.double else 0.5 if a.half else 1.0
    suf = src.suffix.lower()
    is_set = suf == ".als"
    is_rpp = suf == ".rpp"
    from hypnomix.session import tempo_ardour as TA
    is_ardour = not is_set and not is_rpp and TA.is_session(src)

    audio = src
    label = src.name
    proj = t = clip = tree = root = ci = clips = None
    tempo = 120.0

    if is_ardour:
        if a.track:
            proj, t, clip = TA.take(src, a.track, a.clip)
            audio = Path(clip.take.path)
            label = audio.name
        else:
            from hypnomix import project as PJ
            from hypnomix.session import tempo_reaper as TR
            proj = PJ.load(src)
            tracks = TR.project_tracks_audio(proj)
            if not tracks:
                sys.exit("no active audio regions found in this session")
            audio = tracks
            label = Path(proj.path).name
    elif is_rpp:
        from hypnomix import project as PJ
        from hypnomix.session import tempo_reaper as TR
        proj = PJ.load(src)
        if a.track:
            tr = proj.track(a.track)
            if tr is None:
                sys.exit(f"no track named {a.track!r} in {src.name}")
            r_clips = [c for c in tr.clips if not c.muted and c.take is not None and c.take.path is not None]
            if not r_clips:
                sys.exit(f"no active audio items on {tr.name!r}")
            if len(r_clips) > 1 and a.clip is None:
                sys.exit(f"{tr.name!r} has {len(r_clips)} items: say which with --clip N (1 = first)")
            clip = r_clips[(a.clip or 1) - 1]
            audio = Path(clip.take.path)
            label = audio.name
        else:
            tracks = TR.project_tracks_audio(proj)
            if not tracks:
                sys.exit(f"no active audio items found in {src.name}")
            audio = tracks
            label = src.name
    elif is_set:
        from hypnomix.session import automation as aa, smooth as sm
        tree = aa.load(src)
        root = tree.getroot()
        tempo = B.set_tempo(root)
        if a.track:
            t, clip, clips = one_clip(root, a.track, a.clip)
            ci = sm.clip_info(clip, src.parent, tempo)
            audio = ci["path"]
            if not audio.exists():
                sys.exit(f"audio file not found: {audio}")
            label = audio.name
        else:
            tracks = _als_tracks_audio(root, src.parent, tempo)
            if not tracks:
                sys.exit("give the track the take is on: --track NAME (no readable audio clips found)")
            audio = tracks
            label = src.name

    a.guide = _guide_name(a.guide, audio, label)
    try:
        m = B.track(audio, bpb=a.bpb, bpm=a.bpm, downbeat=a.downbeat, mult=mult,
                    meter=meter, fixes=fixes or None, guide=a.guide, separate=bool(a.separate))
    except ValueError as e:
        sys.exit(str(e))
    res = m["map"]
    if a.free_time == "off" and res.get("free"):
        res["free"] = []
        res["bars"] = [b for b in res["bars"] if b["kind"] != "free"]
    describe(m, label)

    beats = m["beats"]
    bpb = m["bpb"]
    if a.bpb is None:
        a.bpb = bpb

    if a.click:
        y, sr = _load_audio_for_click(audio)
        y = y + B.click_track_from_map(len(y), sr, res)[:, None]
        sf.write(a.click, y, sr, subtype="PCM_24")
        print(f"click check → {a.click}  (high click = bar line, silent in free time)")
    if a.unsure_click:
        y, sr = _load_audio_for_click(audio)
        uy, spots = B.unsure_spots_audio(y, sr, res)
        sf.write(a.unsure_click, uy, sr, subtype="PCM_24")
        if spots:
            print(f"unsure spots ({len(spots)}) → {a.unsure_click}")
        else:
            print(f"no unsure spots found (wrote silent marker → {a.unsure_click})")
    if a.json:
        payload = dict(res)
        payload.update(
            file=str(src if isinstance(audio, (list, tuple)) else audio),
            bpb=bpb,
            bar_bpm=[round(float(x), 2) for x in m["bar_bpm"]],
            downbeat_sure=round(m["downbeat_sure"], 2),
        )
        Path(a.json).write_text(json.dumps(payload, indent=1), encoding="utf-8")

    if is_ardour:
        rc = TA.follow(a, proj, t, clip, m)
        if rc:
            sys.exit(rc)
        return rc
    if is_rpp:
        if not (a.follow or a.conform or a.apply):
            print("\nnothing written. Add --follow (or --conform) with --apply NEW.rpp (see -h).")
            return 0
        from hypnomix.session import tempo_reaper as TR
        return TR.apply_reaper(a, src, res, clip=clip)
    if not is_set:
        if a.conform or a.follow or a.apply:
            sys.exit("--conform / --follow need a Live set (.als), HypnoDAW song (.ardour) or REAPER project (.rpp)")
        return 0

    # Live .als write
    if a.conform and a.follow:
        sys.exit("choose one of --conform and --follow")
    do_conform = bool(a.conform)
    do_follow = bool(a.follow or (a.apply and not do_conform))
    if not (do_conform or do_follow):
        print("\nnothing written. Add --follow or --conform with --apply NEW.als (see -h).")
        return 0
    if m["snapped"] < 0.5 and not a.anyway:
        sys.exit("not written: the tempo map is mostly guesswork (see above). Fix it with --bpm / --half / --double / "
                 "--downbeat, or add --anyway if the click check really sounds right.")

    if clip is None:
        # Whole-set follow on a multitrack Live set: write tempo & meter automation, leave all clips as played
        if do_conform:
            sys.exit("--conform on a Live set needs --track NAME")
        if len(B.tempo_points(root)) > 0 and not a.replace_tempo:
            sys.exit("the set already has tempo automation: add --replace-tempo to replace it")
        real_bars = [b for b in res["bars"] if b["kind"] == "bar"]
        if not real_bars:
            sys.exit("no full bars found to write into the set")
        if TS.is_steady(res) and len(res["meters"]) <= 1:
            bpm_val = round(float(res["bpm"]), 2)
            B.main_track(root).find("./DeviceChain/Mixer/Tempo/Manual").set("Value", repr(bpm_val))
            B.write_tempo_points(root, [(0.0, bpm_val)])
            B.write_meter_changes(root, [(0.0, real_bars[0]["num"], real_bars[0]["den"])])
            print(f"\nfollow: fixed grid — one tempo {bpm_val:.2f} BPM ({real_bars[0]['num']}/{real_bars[0]['den']})")
        else:
            pts, mchanges, q_cur = [], [], 0.0
            prev_m = None
            for b in real_bars:
                num, den = int(b["num"]), int(b["den"])
                qb = num * 4.0 / den
                v = float(np.clip(qb * 60.0 / max(0.08, float(b["end"]) - float(b["start"])), 20.0, 999.0))
                if (num, den) != prev_m:
                    mchanges.append((q_cur, num, den))
                    prev_m = (num, den)
                if pts:
                    pts.append((q_cur, pts[-1][1]))
                pts.append((q_cur, v))
                pts.append((q_cur + qb, v))
                q_cur += qb
            B.write_tempo_points(root, pts)
            B.write_meter_changes(root, mchanges)
            print(f"\nfollow: tempo automation over {len(real_bars)} bars, {len(mchanges)} meter(s)")
        if not a.apply:
            print("\nnothing written: add --apply \"NEW.als\".")
            return 0
        B.finish(tree, src, a.apply)
        return 0

    from hypnomix.session import smooth as sm
    f0, f1 = (float(x) for x in sm.file_seconds(ci, np.array([ci["start"], ci["end"] - 1e-6]), tempo))
    if ci["loop_on"]:
        f0, f1 = 0.0, m["duration"]
    down = [i for i in range(m["down"], len(beats), bpb)]
    inside = [i for i in down if beats[i] >= f0 - 0.02 and beats[i] <= f1 + 0.02]
    if len(inside) < 2:
        sys.exit("fewer than one full bar of the take lies inside the clip")
    d, e = inside[0], inside[-1]
    nbars = (e - d) // bpb
    S = math.ceil(ci["start"] / bpb - 1e-6) * bpb
    E = S + nbars * bpb
    for o in clips:
        if o is clip:
            continue
        os_, oe = float(o.find("./CurrentStart").get("Value")), float(o.find("./CurrentEnd").get("Value"))
        if os_ < E - 1e-6 and oe > S + 1e-6:
            sys.exit(f"the take would run from beat {S:g} to {E:g} and overlap another clip on the track: "
                     "move the take to its own track first")
    played = bpb * 60.0 * nbars / (beats[e] - beats[d])
    print(f"\nthe take: {nbars} full bars from {beats[d]:.2f} s to {beats[e]:.2f} s of the file, played at "
          f"{played:.1f} BPM on average; the set is at {tempo:g} BPM")

    per_eff = "bar" if a.per == "auto" and res["resolution"] in ("bar", "steady") else ("beat" if a.per == "beat" else "bar")

    if do_conform:
        if a.set_tempo:
            new_t = round(m["bpm"], 2 if res["steady"] else 1)
            B.main_track(root).find("./DeviceChain/Mixer/Tempo/Manual").set("Value", repr(new_t))
            if not B.tempo_points(root) and B.tempo_env(root) is not None:
                B.write_tempo_points(root, [(0.0, new_t)])
                ev_el = B.tempo_env(root).find("./Automation/Events")
                ev_el.remove(list(ev_el)[-1])
            print(f"set tempo {tempo:g} → {new_t:g} BPM")
            tempo = new_t
        period = float(np.median(np.diff(beats)))
        pre = bpb * math.ceil((d + beats[0] / period + 1) / bpb)
        step = bpb if per_eff == "bar" else 1
        idx = [i for i in range(d % step, len(beats), step)]
        pairs = [(float(beats[i]), float(pre + (i - d))) for i in idx]
        B.set_markers(clip, pairs)
        was_warped = clip.find("./IsWarped").get("Value") == "true"
        clip.find("./IsWarped").set("Value", "true")
        if not was_warped:
            B.set_val(clip, "./WarpMode", "0")
        B.set_region(clip, float(pre), float(pre + (e - d)))
        stretch = (tempo / played - 1) * 100
        print(f"conform: {len(pairs)} warp markers (one per {per_eff}); the take plays {abs(stretch):.1f}% "
              f"{'faster' if stretch > 0 else 'slower'} than played"
              + ("" if abs(stretch) < 8 else "  ← a big stretch: consider --set-tempo so the set sits at the take's tempo"))
        if a.preview:
            y, sr = B.load(audio)
            spb = 60.0 / tempo
            out = B.warp_render(y, sr, [(s, b * spb) for s, b in pairs])
            grid = np.arange(0, len(out) / sr, spb)
            out = out + B.click_track(len(out), sr, grid, 0, bpb)[:, None]
            sf.write(a.preview, out, sr, subtype="PCM_24")
            print(f"preview (take on a steady {tempo:g} BPM click) → {a.preview}")
    else:
        if len(B.tempo_points(root)) > 0 and not a.replace_tempo:
            sys.exit("the set already has tempo automation: add --replace-tempo to replace it")
        real_bars = [b for b in res["bars"] if b["kind"] == "bar"]
        in_bars = [b for b in real_bars if b["start"] >= f0 - 0.02 and b["start"] <= f1 + 0.02]
        if TS.is_steady(res) and len(res["meters"]) <= 1:
            bpm_val = round(float(res["bpm"]), 2)
            B.main_track(root).find("./DeviceChain/Mixer/Tempo/Manual").set("Value", repr(bpm_val))
            B.write_tempo_points(root, [(0.0, bpm_val)])
            if in_bars:
                B.write_meter_changes(root, [(0.0, in_bars[0]["num"], in_bars[0]["den"])])
            B.set_markers(clip, [(0.0, 0.0), (0.03125 * 60.0 / bpm_val, 0.03125)])
            clip.find("./IsWarped").set("Value", "false")
            B.set_region(clip, float(beats[d]), float(beats[e]))
            print(f"follow: fixed grid — one tempo {bpm_val:.2f} BPM (no tempo-point clutter); take left unwarped")
        else:
            step = bpb if per_eff == "bar" else 1
            idx = list(range(d, e + 1, step))
            pts = []
            for n, (i, j) in enumerate(zip(idx[:-1], idx[1:])):
                v = step * 60.0 / (beats[j] - beats[i])
                b0 = S + n * step
                if pts:
                    pts.append((b0, pts[-1][1]))
                pts.append((b0, v))
                pts.append((b0 + step, v))
            try:
                B.write_tempo_points(root, pts)
            except ValueError as ex:
                sys.exit(str(ex))
            # Write meter changes if detected
            if in_bars:
                mchanges, q_cur, prev_m = [], S, None
                for b in in_bars:
                    m_cur = (int(b["num"]), int(b["den"]))
                    if m_cur != prev_m:
                        mchanges.append((q_cur, m_cur[0], m_cur[1]))
                        prev_m = m_cur
                    q_cur += m_cur[0] * 4.0 / m_cur[1]
                if len(mchanges) > 1 or (mchanges and mchanges[0][1:] != (4, 4)):
                    B.write_meter_changes(root, mchanges)
            B.set_markers(clip, [(0.0, 0.0), (0.03125 * 60.0 / tempo, 0.03125)])
            clip.find("./IsWarped").set("Value", "false")
            B.set_region(clip, float(beats[d]), float(beats[e]))
            got = B.beat_seconds(pts, tempo, S + np.arange(0, nbars + 1) * bpb)
            want = beats[d:e + 1:bpb] - beats[d]
            err = float(np.abs((got - got[0]) - want).max()) * 1000
            others = sum(len(B.clips_of(x)) for x in root.find(".//Tracks") if x.tag == "AudioTrack") - 1
            print(f"follow: tempo automation with one value per {per_eff} over {nbars} bars "
                  f"({min(v for _, v in pts):.1f} to {max(v for _, v in pts):.1f} BPM); bar lines land within "
                  f"{err:.1f} ms of the take's")
            if others > 0:
                print(f"  note: {others} other audio clips are in this set. Warped ones will follow the new tempo; "
                      "unwarped ones keep their speed.")
    clip.find("./CurrentStart").set("Value", repr(float(S)))
    clip.find("./CurrentEnd").set("Value", repr(float(E)))
    clip.set("Time", repr(float(S)))
    ev_el = t.find("./DeviceChain/MainSequencer/Sample/ArrangerAutomation/Events")
    kids = sorted(ev_el, key=lambda c: float(c.get("Time") or 0))
    for k in list(ev_el):
        ev_el.remove(k)
    ev_el.extend(kids)
    print(f"the take now runs from bar {S // bpb + 1:g} to bar {E // bpb + 1:g}; audio before its first bar line "
          "is hidden, not deleted (drag the clip's left edge to get it back)")
    if not a.apply:
        print("\nnothing written: add --apply \"NEW.als\".")
        return 0
    B.finish(tree, src, a.apply)
    return 0


if __name__ == "__main__":
    main()
