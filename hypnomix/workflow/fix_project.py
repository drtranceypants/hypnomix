"""`hypnomix fix` for a REAPER project: approved findings into ONE new .rpp next to the original.

Called by `fix` when the scan was of an .rpp. In one pass, on the parsed project:

  clicks  a short item fade (never shortens a fade that is there)
  cuts    short fades either side of the cut, and a volume ease on the track that takes part of the jump away and
          returns to normal (note `method=item` sets the item's volume instead; `amount=0.3`, `ease-ms=500`)
  spikes  a quick dip in the track's volume envelope over the burst (note `amount=` scales it)
  devices a ReaComp's suggested threshold, ratio, attack and release written as its own floats (the rest of its
          state byte for byte); an approval at an amount moves each setting that share of the way
  tune    each take file the track plays is pitch-corrected into <project>/Tuned/ (a new file, never over one) and
          added to its items as a NEW TAKE, made active. Your comp stays exactly as it was (positions, edges, fades,
          volumes); the original take is still on every item: switch takes to A/B.

Safety: every approved finding is found again in the project by its item (GUID, else track + position); if it is
not there it is skipped and reported. The new file is read back and checked (same tracks, folders, items, positions
and lengths; takes only added); a failing file is renamed "(BROKEN, do not open)". Afterwards the clip checks run
again on the new project and say which approved problems are no longer measured.

REAPER can stay open; open the new .rpp when it is written (File > Open, or drag it in).
"""
import json
import os
import shutil
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.core import atomic as AT
from hypnomix.project import rpp_edit as E


def _kv(dec, f):
    d = dec.get(f["id"])            # an older decisions file holds the bare word ("approve"): no note, no settings
    note = (d.get("note") if isinstance(d, dict) else "") or ""
    return dict(x.split("=", 1) for x in str(note).replace(",", " ").split() if "=" in x)


def apply_edits(p, items, dec, log, failed, skipped):
    """Apply each approved finding's edit to the loaded project p. Returns the ids applied."""
    done = []
    orig = list(p.tracks)                      # tracks as they were scanned (order and names change below)
    timing = [(f, f["edit"]) for f in items if (f.get("edit") or {}).get("op") == "timing"]
    if timing:                                 # stretch markers, all of one item's nudges together
        from hypnomix.workflow import timing_project as TP
        ok, skip = TP.apply(p, timing)
        skipped += skip
        done += ok
        for f, ed in timing:
            if f["id"] in ok:
                log.append(f"- {f['id']}: {f['track']} @ {f['where']}: nudged {ed['move'] * 1000:+.0f} ms (stretch markers)")
        items = [f for f in items if (f.get("edit") or {}).get("op") != "timing"]
    rank = {"sidechain": 0, "reacomp": 0, "edges": 0, "fade": 0, "cut": 1, "dip": 1, "stack": 2, "order": 3, "rename": 4,
            "colour": 5}                # colour copies last: after the reorder (which lists every scanned track) and renames
    for f in sorted(items, key=lambda f: (rank.get((f.get("edit") or {}).get("op"), 1), f["id"])):
        n_log = len(log)
        try:
            _apply_one(p, f, dec, orig, log, failed, skipped, done)
        except (KeyError, TypeError, IndexError, AttributeError) as e:
            # this finding's saved edit is incomplete (an older or hand-edited scan): said for this one, the rest go on
            failed.append(f"{f['id']}: its saved edit could not be read ({e.__class__.__name__}: {e}): not written"
                          + ("" if len(log) == n_log else " in full; check this one by ear in the new project")
                          + ". Scan again to refresh it")
    return done


def _apply_one(p, f, dec, orig, log, failed, skipped, done):
    """One approved finding's edit on the loaded project p (see apply_edits)."""
    ed = f.get("edit")
    if not ed:
        skipped.append((f, "no project edit recorded for this finding (manual)"))
        return
    kv = _kv(dec, f)
    if ed["op"] == "reacomp":            # a ReaComp on its own track (devices): four floats, the amount scales them
        from hypnomix.workflow import devices_project as DP
        from hypnomix.workflow import oversight as O
        try:
            log.append(DP.apply(p, f, ed, O.amount_of(dec.get(f["id"])) / 100.0))
            done.append(f["id"])
        except ValueError as e:
            skipped.append((f, str(e)))
        return
    if ed["op"] == "sidechain":
        from hypnomix.workflow import sidechain_project as SCP
        try:
            log.append(SCP.apply(p, f, ed))
            done.append(f["id"])
        except ValueError as e:
            skipped.append((f, str(e)))
        return
    if ed["op"] == "masking":            # a bell cut on the track that gives way: a ReaEQ band, the amount scales the dB
        from hypnomix.workflow import oversight as O
        share = max(O.amount_of(dec.get(f["id"])), 1) / 100.0
        # the audio track of that name: a folder (or MIDI) track that shares the name is never taken for it
        tr = next((t for t in p.tracks if t.name == f["track"] and t.kind == "audio"), None)
        if tr is None:
            skipped.append((f, f"no audio track called '{f['track']}' in this project (renamed since the scan?)"))
            return
        eq = f["eq"]
        msg, why = E.add_reaeq_cut(tr, eq["freq"], eq["gain_db"] * share, eq["q"])
        if msg:
            log.append(f"- {f['id']}: {msg}" + (f" ({share * 100:.0f}% of the proposed cut)" if share < 1 else ""))
            done.append(f["id"])
        else:
            skipped.append((f, why))
        return
    if ed["op"] == "colour":
        from hypnomix.session import colour as CO
        prop = dict(ed, id=f["id"], part=getattr(p, "renamed", {}).get(ed["part"], ed["part"]))
        tw = {}
        if "amount" in kv:
            try:
                am = float(kv["amount"])
            except ValueError:
                am = None
            if am is None or not 0.0 <= am <= 1.0:
                skipped.append((f, f"amount={kv['amount']} is not a number from 0 to 1"))
                return
            tw[f["id"]] = {"amount": am}
        added, notes = CO.apply_to_rpp(p, [prop], {f["id"]}, tw)
        if added:
            p.added_tracks = list(getattr(p, "added_tracks", ())) + added
            log += [f"- {n}" for n in notes]
            done.append(f["id"])
        else:
            skipped.append((f, "; ".join(notes) or "colour track not added"))
        return
    if ed["op"] == "stack":
        n_ok = 0
        for m in ed["moves"]:
            hit = E.locate(p, m["item"])
            dst = orig[m["dst"]] if m["dst"] < len(orig) else None
            if hit is None or dst is None:
                skipped.append((f, f"an item at {m['item']['start']:.3f} s is no longer where the scan found it"))
                continue
            E.move_item(hit[0], hit[1], dst, m.get("gain_db", 0.0))
            p.moved = getattr(p, "moved", set()) | {m["item"].get("guid")}
            log.append(f"- {f['id']}: item at {hit[1].start:.3f} s {hit[0].name} → {dst.name}"
                       + (f" (item volume {m['gain_db']:+.1f} dB: same level in the mix)" if abs(m.get("gain_db", 0)) > 0.05 else ""))
            n_ok += 1
        if n_ok:
            done.append(f["id"])
        return
    if ed["op"] == "edges":
        from hypnomix.workflow import edges_project as EP
        try:
            ms = float(kv.get("fade-ms", 10))
        except ValueError:
            skipped.append((f, f"fade-ms={kv['fade-ms']} is not a number"))
            return
        log.append(f"- {f['id']}: {f['kind']} on {f['track']}")
        log += EP.apply_edges(p, f, ms)
        done.append(f["id"])
        return
    if ed["op"] in ("order", "rename"):
        try:
            if ed["op"] == "order":
                E.reorder(p, ed["order"])
                log.append(f"- {f['id']}: tracks reordered: " + ", ".join(t.name for t in p.tracks))
            else:
                t = orig[ed["index"]] if ed["index"] < len(orig) else None
                if t is None or t.name != f["old"]:
                    skipped.append((f, f"track '{f['old']}' is not where the scan found it (renamed since?)"))
                    return
                from hypnomix.workflow import oversight as O
                is_question = f.get("kind") == "track-name-question" or not (f.get("new") or "").strip()
                note = O.name_note(dec.get(f["id"])) if is_question else ""  # commentary on concrete renames is never a track name
                new = note if note and "=" not in note else f["new"]
                if f.get("kind") == "track-name-question" and not note:
                    log.append(f"- {f['id']}: approved without a name from the person; using the guess {new!r}")
                E.rename(t, new)
                p.renamed = {**getattr(p, "renamed", {}), f["old"]: new}
                log.append(f"- {f['id']}: {f['old']} → {new}")
            done.append(f["id"])
        except ValueError as e:
            failed.append(f"{f['id']}: {e}")
        return
    hit = E.locate(p, ed["item"]) if "item" in ed else None
    tr = hit[0] if hit else (p.track(f["track"]) if ed["op"] == "dip" else None)
    if tr is None or tr.name != f["track"]:
        tr = next((t for t in p.tracks if t.name == f["track"]), None)
    if tr is None or (ed["op"] in ("fade", "cut") and hit is None):
        skipped.append((f, "its item or track is no longer in the project (changed since the scan?)"))
        return
    try:
        amount = float(kv.get("amount", ed.get("amount", 0.5)))
        if ed["op"] == "fade":
            ch = E.fade(hit[1], ed["which"], float(kv.get("fade-ms", ed["seconds"] * 1000)) / 1000)
            log.append(f"- {f['id']}: {tr.name} @ {hit[1].start:.3f} s: fade {ed['which']} "
                       + ("set" if ch else "already long enough, left as it was"))
        elif ed["op"] == "cut":
            prev = E.locate(p, ed["prev"]) if ed.get("prev") else None
            fs = float(kv.get("fade-ms", ed.get("fade", 0.005) * 1000)) / 1000
            if prev:
                E.fade(prev[1], "out", fs)
            E.fade(hit[1], "in", fs)
            if kv.get("method") == "item":
                E.item_volume(hit[1], -ed["size"] * amount)
                log.append(f"- {f['id']}: {tr.name} @ {ed['t']:.3f} s: item volume {-ed['size'] * amount:+.1f} dB, "
                           f"{fs * 1000:.0f} ms fades at the cut")
            else:
                ease_s = float(kv.get("ease-ms", ed.get("ease", 0.3) * 1000)) / 1000
                E.ease(tr, ed["t"], ed["size"], amount, ease_s)
                log.append(f"- {f['id']}: {tr.name} @ {ed['t']:.3f} s: ease of {-ed['size'] * amount:+.1f} dB back "
                           f"to normal over {ease_s * 1000:.0f} ms, {fs * 1000:.0f} ms fades at the cut")
        elif ed["op"] == "dip":
            from hypnomix.session.smooth import PLOSIVE_MAX_DIP, SPIKE_MAX_DIP, VOCAL_SPIKE_MAX_DIP
            raw_db = abs(float(ed["db"]))
            if "amount" not in kv:
                prob_s = f"{f.get('problem', '')} {f.get('kind', '')}".lower()
                tr_s = str(tr.name or "").lower()
                is_plosive = "plosive" in prob_s or "p-pop" in prob_s or "thump" in prob_s
                is_vox = any(k in tr_s for k in ("vox", "vocal", "lead", "harm", "choir", "sing", "bgv"))
                cap_db = PLOSIVE_MAX_DIP if is_plosive else (VOCAL_SPIKE_MAX_DIP if is_vox else SPIKE_MAX_DIP)
                raw_db = min(raw_db, cap_db)
            db = raw_db * (amount / 0.5)
            E.dip(tr, ed["t0"], ed["t1"], db, max(0.03, float(ed.get("ramp", 0.03))))
            log.append(f"- {f['id']}: {tr.name} {ed['t0']:.3f}-{ed['t1']:.3f} s: volume dip {-db:.1f} dB")
        else:
            skipped.append((f, f"unknown edit {ed['op']}"))
            return
        done.append(f["id"])
    except ValueError as e:
        failed.append(f"{f['id']}: {e}")


def tune_takes(p, f, key, scan, sd, log, failed, out_dir=None):
    """Pitch-correct every take file this track's items play; add each as a new active take."""
    import soundfile as sf
    from hypnomix.studio import chords as CHD
    from hypnomix.workflow.fix import hx, safe_name
    # of tracks that share the name, the one that plays audio (a folder of the same name holds no takes)
    named = [t for t in p.tracks if t.name == f["track"]]
    tr = next((t for t in named if any(c.kind == "audio" for c in t.clips)), named[0] if named else None)
    if tr is None:
        failed.append(f"{f['id']}: track {f['track']} is no longer in the project")
        return 0
    chord_src = scan.get("backing") or scan.get("ref")
    song_ch = None
    if chord_src and Path(chord_src).exists():
        try:
            song_ch = CHD.song_harmony(chord_src)
        except Exception as e:
            failed.append(f"{f['id']}: not tuned: could not read chord reference '{Path(chord_src).name}' ({e})")
            print(f"tune       REFUSED  {f['track']}: could not read chord reference ({e})")
            return 0
    if song_ch is None:
        failed.append(f"{f['id']}: not tuned: no instrumental or mix in the scan to read the chords from "
                      "(re-scan with --backing INSTRUMENTAL.wav)")
        print(f"tune       REFUSED  {f['track']}: no chord source (scan --backing INSTRUMENTAL.wav)")
        return 0
    by_file = {}
    for c in tr.clips:
        if c.muted or c.kind != "audio" or c.path is None:
            continue
        by_file.setdefault(Path(c.path), []).append(c)
    tdir = Path(out_dir if out_dir is not None else Path(p.path).parent) / "Tuned"
    tdir.mkdir(parents=True, exist_ok=True)
    n = 0
    for take, clips in by_file.items():
        if not take.exists():
            failed.append(f"{f['id']}: take file not found: {take.name}")
            continue
        dest, k = tdir / f"{safe_name(take.stem)} (tuned).wav", 1
        while dest.exists():
            k += 1
            dest = tdir / f"{safe_name(take.stem)} (tuned {k}).wav"
        sec0 = lambda c: (c.take.section[0] if c.take.section else 0.0)
        spans = [(c.start, c.end, sec0(c) + c.take.offset, sec0(c) + c.take.offset + c.length * c.take.rate) for c in clips]
        npz = tdir / f"{safe_name(take.stem)} (chords{'' if k == 1 else f' {k}'}).npz"      # follows the tuned file's number
        try:
            take_len = sf.info(str(take)).duration
        except Exception as e:      # an empty or damaged take: said for this take, the other takes still go on
            failed.append(f"{f['id']}: take {take.name} could not be opened ({e.__class__.__name__}): not tuned")
            continue
        CHD.save(npz, CHD.take_time(song_ch, spans, int(take_len / CHD.HOP_S) + 1))
        code, txt = hx("tune", take, dest, "--key", key, "--chords", npz, *(["--ref", scan["ref"]] if scan.get("ref") else []))
        ok = code == 0 and dest.exists()
        if ok:      # the humanity budget: shrink once, else leave the take as performed
            from hypnomix.workflow import humanity_gate as HG
            from hypnomix.workflow import oversight as O
            def _again(pct, dest=dest):
                c2, _t = hx("tune", take, dest, "--key", key, "--chords", npz, *(["--ref", scan["ref"]] if scan.get("ref") else []),
                            *O.amount_flags("tune", pct))
                return c2 == 0 and dest.exists()
            keep, hl = HG.gate(take, dest, 100, _again, track=f["track"])
            txt += "\n" + "\n".join(hl)
            for hline in hl:
                print("           " + hline)
            if not keep:
                log += [f"### tune {f['track']}, take {take.name}: {HG.LEFT}", "", "```", txt.strip()[-1200:], "```", ""]
                continue
        log += [f"### tune {f['track']}, take {take.name}: {'written ' + dest.name if ok else 'FAILED'}", "",
                "```", txt.strip()[-1200:], "```", ""]
        if not ok:
            from hypnomix.workflow.fix import last_line
            failed.append(f"{f['id']}: tune failed on take {take.name}: {last_line(txt)}")
            continue
        for c in clips:
            E.add_take(c, dest, f"{take.stem} (tuned)")
        n += 1
        print(f"tune       ok  {f['track']}: {take.name} → {dest.name}, a new take on {len(clips)} item(s)")
    return n


def run(sd, scan, src, out, set_items, tune_items, dec, key, verify=True):
    """Returns (out or None, log lines, failed, skipped)."""
    log, failed, skipped = [], [], []
    p = PJ.load(src)
    done = apply_edits(p, set_items, dec, log, failed, skipped)
    print(f"edits      {len(done)} of {len(set_items)} approved written" if set_items else "", end="\n" if set_items else "")
    tuned = 0
    for f in tune_items:
        if not key:
            failed.append(f"{f['id']}: not tuned: confirm the key with the person, then pass --key \"<key>\" "
                          f"(the scan estimated {f.get('key')})")
            print(f"tune       REFUSED  {f['track']}: the key is not confirmed (--key)")
            continue
        if key == "sections":
            failed.append(f"{f['id']}: not tuned: tuning the takes needs one key (--key \"<key>\")")
            continue
        tuned += tune_takes(p, f, key, scan, sd, log, failed, out_dir=Path(out).parent)
    if not done and not tuned:
        return None, log, failed, skipped
    if Path(out).resolve().parent != Path(src).resolve().parent and not os.environ.get("HYPNOMIX_AB_SCRATCH"):
        E.repoint_moved_rpp(p.native, Path(src).parent, Path(out).parent)
    E.save(p, out)
    errs = E.check(src, out, trims=any(f.get("tool") == "edges" and f["id"] in done for f in set_items),
                   moved=getattr(p, "moved", set()), added=getattr(p, "added_tracks", ()))
    if errs:
        from hypnomix.project import rpp
        bad = rpp.free_name(out.with_name(out.stem + " (BROKEN, do not open).rpp"))     # never over an earlier one
        AT.replace(out, bad)
        failed += [f"structure check: {e}" for e in errs]
        log += ["### structure check: FAILED", ""] + [f"- {e}" for e in errs] + [""]
        print(f"check      FAILED: the written project is not sound. Renamed to {bad.name}; keep using the original.")
        return None, log, failed, skipped
    print(f"check      structure OK; wrote {out}")
    log += ["### structure check: OK (same tracks, folders, items, positions and lengths)", ""]
    t_items = [f for f in set_items if f["id"] in done and f.get("tool") == "timing"]
    if verify and t_items:
        log += verify_timing(out, sd, t_items, getattr(p, "renamed", {}))
    clip_items = [f for f in set_items if f["id"] in done and f.get("tool") in ("clips", "edges")]
    if verify and clip_items:
        log += verify_clips(out, sd, clip_items, getattr(p, "renamed", {}))
    return out, log, failed, skipped


def verify_clips(out, sd, items, renamed=None):
    """Run the clip checks on the new project: which approved problems are no longer measured."""
    import argparse
    from hypnomix.workflow import scan_project as SP
    vd = Path(sd) / "raw" / "verify"
    if vd.exists():
        shutil.rmtree(vd)
    (vd / "raw").mkdir(parents=True)
    p = PJ.load(out)
    a = argparse.Namespace(jobs=4)
    # only the tracks the approved fixes are on are rendered again: the other tracks' level checks say nothing about
    # these fixes, and rendering a whole project a second time is the slow part on a small machine
    mine = {(renamed or {}).get(f["track"], f["track"]) for f in items}
    R = SP.Renders(p, vd).build(SP.render_jobs(4), only=mine)
    import numpy as np
    import soundfile as sf
    for name, path in R.files.items():          # renders are raw clips: put the volume envelope on, as heard
        tr_ = p.track(name)
        env = tr_.envelopes.get("Volume")
        if env:
            from hypnomix.project.model import envelope_at
            y, sr = sf.read(str(path), dtype="float32")
            fader = "Volume" in getattr(tr_, "fader_envelopes", ())
            for i in range(0, len(y), 1 << 20):         # a block at a time: no full-length float64 time axis
                j = min(len(y), i + (1 << 20))
                y[i:j] = y[i:j] * envelope_at(env, np.arange(i, j) / sr, fader)
            SP.Renders._put(path, y)
            del y
    vox = {(renamed or {}).get(f["track"], f["track"]) for f in items if f.get("tool") == "edges"}
    now, _ = SP.g_clips(p, R, vd, a, sorted(vox))
    left = {(f["track"], f["kind"], f["where"]): f for f in now}
    key = lambda f: ((renamed or {}).get(f["track"], f["track"]), f["kind"], f["where"])
    still = [f for f in items if key(f) in left]
    sizes = []
    for f in still:
        g = left[key(f)]
        old_ = next((float(x) for x in __import__("re").findall(r"([+-]?\d+(?:\.\d+)?) dB", f["problem"])), None)
        new_ = next((float(x) for x in __import__("re").findall(r"([+-]?\d+(?:\.\d+)?) dB", g["problem"])), None)
        sizes.append(f"{f['id']} {old_:+.1f} → {new_:+.1f} dB" if old_ is not None and new_ is not None else f["id"])
    line = (f"- clips: {len(items) - len(still)} of {len(items)} approved problems no longer measured"
            + (f"; smaller but still measured: {', '.join(sizes)} (a gentle fix by design: listen there, and approve "
               "again with a note like `amount=0.8` for more)" if still else ""))
    print("verify     " + line[2:])
    AT.write_text(Path(sd) / "raw" / "verify.json",
                  json.dumps({"still": still, "found": now, "tracks": sorted(mine)}, indent=1, default=str), backup=False)
    return ["### verify (the new project, measured again)", "", line, ""]


def verify_timing(out, sd, items, renamed=None):
    """Run the timing check again on the new project (hits read through the new stretch markers)."""
    from hypnomix.project import load
    from hypnomix.workflow import timing_project as TP
    p = load(out)
    ro = items[0]["edit"].get("roles") or {}
    rn = lambda xs: [(renamed or {}).get(t, t) for t in xs]
    tracks = rn(ro.get("tracks") or sorted({f["track"] for f in items}))
    tr, issues, notes = TP.analyse(p, tracks, False, rn(ro.get("melodic", [])), rn(ro.get("bass", [])),
                                   rn(ro.get("drums", [])))
    from hypnomix.workflow.fix import timing_still, where_beats
    # a nudge moves the hit, so its position text is not the same any more: pair each approved hit with the nearest
    # remaining one on its track instead of comparing the text
    still = timing_still([(f["id"], (renamed or {}).get(f["track"], f["track"]), where_beats(f["where"])) for f in items],
                         [(i["track"], where_beats(TP.TM.where(i["beat"]))) for i in issues])
    line = (f"- timing: {len(items) - len(still)} of {len(items)} approved hits no longer out of time"
            + (f"; still measured: {', '.join(still)} (a partial move by design: listen there)" if still else ""))
    print("verify     " + line[2:])
    return ["### verify timing (the new project, measured again)", "", line, ""]
