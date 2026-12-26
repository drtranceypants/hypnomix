"""`hypnomix fix` for an Ardour session: approved findings into ONE new .ardour snapshot beside the original.

Called by `fix` when the scan was of an .ardour session. In one pass, on the parsed session:

  clicks  a short region fade (never shortens a fade that is there), written as a curve (note `shape=linear|power|slow`)
  cuts    short fades either side of the cut, and the region after it starts `amount` of the jump quieter and eases
          back to normal (a gain envelope on that region; note `method=item` sets the region gain instead;
          `amount=0.3`, `ease-ms=500`)
  spikes  a quick dip in the gain envelope of the region(s) over the burst (note `amount=` scales it)
  mixer   a finding may carry a `mixer` edit: fader (dB), pan (-1..+1) and mute on a route
  mpe     the MPE glide fix: Discrete interpolation for a MIDI source's bend, channel pressure and CC 74 lists
          (all 16 channels, and per-note pressure where the clip has it), so values hold instead of gliding
  colour  an approved colour proposal: a new switched-off track with HypnoDAW's own plug-ins and trimmed
          regions for those bars (note `amount=0..1` scales it)

Everything else (track names and order, vocal stacks, timing, sidechain, tuning) stays by hand for an Ardour session.

Where the file goes: next to the original, inside the same session folder, as a new snapshot (`Song (fixed).ardour`).
Ardour keeps its snapshots the same way, and finds a session's audio from the session folder
(interchange/<session>/audiofiles), which the new file shares with the original. Nothing else is copied or moved.

Safety: every approved finding is found again by its region id (else track + position); if it is not there it is
skipped and reported. The new file is read back and checked (see ardour_edit.check): same tracks, folders, regions,
positions and lengths; ids unique; fade and envelope times well-formed; regions inside their files; and nothing
outside the approved edits differs. A failing file is renamed "(BROKEN, do not open)".

Written and re-read by HypnoMix; not yet opened in Ardour.
"""
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.project import ardour_edit as E
from hypnomix.project import mpe as MP
from hypnomix.workflow.fix_project import _kv, verify_clips


def _find_route(p, name, route_id=None):
    if route_id is not None:
        tr = next((t for t in p.tracks if t.route_id == route_id), None)
        if tr is not None:
            return tr
    return next((t for t in p.tracks if t.name == name), None)


def _find_ace_comp(tr, ed):
    """The ACE Compressor the scan judged: by its plug-in id (an id that is gone is not guessed at), else, for a
    finding without one, by its place in the chain. Anything that is not an ACE Compressor is never written."""
    from hypnomix.workflow import sidechain_project as SCP
    pid = ed.get("plugin_id")
    dev = None
    if pid is not None:
        dev = next((d for d in tr.devices if d.native is not None and d.native.get("id") == str(pid)), None)
    elif ed.get("fx") is not None and 0 <= ed["fx"] < len(tr.devices):
        dev = tr.devices[ed["fx"]]
    if dev is None or dev.native is None or not SCP.is_ace_comp(dev):
        return None, None
    return dev, dev.native.get("id")


def _apply_ace_controls(tr, pid, dev, values, optional=()):
    """Write `values` onto the ACE Compressor's controls. Refuses (raises ValueError) before changing anything if
    any control plays automation or cannot be written. Controls in `optional` are skipped when an older session
    lacks them."""
    to_write = []
    for k, v in values.items():
        if k in optional and k not in dev.params:
            continue
        why = E.plugin_control_refusal(tr, pid, k)
        if why:
            raise ValueError(why)
        to_write.append((k, v))
    for k, v in to_write:
        E.set_plugin_control(tr, pid, k, v)
    return to_write


def can_write_vocallevel(f):
    """True when a vocallevel finding carries a single audio-track phrase ride we can write into .ardour."""
    if f.get("tool") != "vocallevel":
        return False
    t0, t1, ch = f.get("t0"), f.get("t1"), f.get("change_db")
    if not (isinstance(t0, (int, float)) and not isinstance(t0, bool)
            and isinstance(t1, (int, float)) and not isinstance(t1, bool)
            and isinstance(ch, (int, float)) and not isinstance(ch, bool)):
        return False
    if float(t1) <= float(t0) or abs(float(ch)) <= 0.01:
        return False
    return str(f.get("track") or "").strip().lower() not in ("", "vocals", "mix", "(whole song)", "(vocal parts)")


def apply_edits(p, items, dec, log, failed, skipped, backups=None):
    from hypnomix.workflow import oversight as O
    done = []
    backed_up = set()
    rank = {"ace-comp": 0, "ace-sidechain": 0, "masking": 0, "fade": 0, "cut": 1, "dip": 1, "timing": 1, "mixer": 2, "mpe-discrete": 3}

    def _backup_once(tr):
        if backups is None or tr is None or tr.name in backed_up:
            return
        info = E.backup_track_playlist(p, tr)
        if info:
            backups[tr.name] = info
            backed_up.add(tr.name)
    for f in sorted(items, key=lambda f: (1 if can_write_vocallevel(f) else rank.get((f.get("edit") or {}).get("op"), 9), f["id"])):
        ed = f.get("edit")
        kv = _kv(dec, f)
        try:
            if can_write_vocallevel(f):
                tr = _find_route(p, f.get("track")) or next(
                    (t for t in p.tracks if t.name.lower() == str(f.get("track") or "").lower()), None
                )
                if tr is None or tr.kind != "audio":
                    skipped.append((f, f"no audio track called '{f.get('track')}' in this session"))
                    continue
                share = O.amount_of(dec.get(f["id"])) / 100.0
                delta_db = float(f["change_db"]) * share
                _backup_once(tr)
                n = E.ride(p, tr, float(f["t0"]), float(f["t1"]), delta_db, ramp=0.05)
                if not n:
                    skipped.append((f, "no sounding audio region is under this vocal phrase any more"))
                    continue
                log.append(f"- {f['id']}: {tr.name} {float(f['t0']):.2f}-{float(f['t1']):.2f} s: vocal ride {delta_db:+.1f} dB in {n} region(s)"
                           + (f" ({share * 100:.0f}% of the way)" if share < 1 else ""))
                done.append(f["id"])
                continue
            if not ed or ed.get("op") not in rank:
                skipped.append((f, "a HypnoDAW session is written for fades, cuts, spikes, timing nudges, mixer moves, "
                                   "ACE Compressor, sidechain, masking cuts and the MPE glide fix only: do this one by hand"))
                continue
            if ed["op"] == "ace-comp":
                from hypnomix.workflow import devices_project as DP
                from hypnomix.workflow import sidechain_project as SCP
                tr = _find_route(p, ed["track"], ed.get("route_id"))
                dev, pid = _find_ace_comp(tr, ed) if tr is not None else (None, None)
                if tr is None or dev is None or pid is None:
                    skipped.append((f, f"the ACE Compressor on '{ed['track']}' is no longer where the scan found it"))
                    continue
                share = O.amount_of(dec.get(f["id"])) / 100.0
                cur = SCP.ace_settings(dev)
                want = DP.blend(cur, ed["settings"], share)
                want["knee"] = cur["knee"] + (ed.get("values", {}).get("Knee", cur["knee"] / 6.0) * 6.0 - cur["knee"]) * share
                vals = SCP.ace_values(want)
                vals.pop("Sidechain", None)
                if "Makeup" in (ed.get("values") or {}):
                    vals["Makeup"] = round(cur.get("makeup_db", 0.0) + (ed["values"]["Makeup"] - cur.get("makeup_db", 0.0)) * share, 2)
                try:
                    written = _apply_ace_controls(tr, pid, dev, vals, optional=("Range", "Auto Release", "Mix", "Makeup"))
                except ValueError as e:
                    skipped.append((f, str(e)))
                    continue
                log.append(f"- {f['id']}: ACE Compressor on {tr.name}: "
                           + ", ".join(f"{k} {v:g}" for k, v in written)
                           + (f" ({share * 100:.0f}% of the way)" if share < 1 else ""))
                done.append(f["id"])
                continue
            if ed["op"] == "ace-sidechain":
                tr = _find_route(p, ed["track"], ed.get("route_id"))
                dev, pid = _find_ace_comp(tr, ed) if tr is not None else (None, None)
                if tr is None or dev is None or pid is None:
                    skipped.append((f, f"the ACE Compressor on '{ed['track']}' is no longer where the scan found it"))
                    continue
                share = O.amount_of(dec.get(f["id"])) / 100.0     # an amount moves each number that share of the way
                vals = {k: (v if k in ("Sidechain", "Auto Release") or k not in dev.params or share >= 1
                            else round(dev.params[k] + (v - dev.params[k]) * share, 2))
                        for k, v in ed["values"].items()}
                try:
                    written = _apply_ace_controls(tr, pid, dev, vals, optional=("Range", "Auto Release", "Mix"))
                except ValueError as e:
                    skipped.append((f, str(e)))
                    continue
                log.append(f"- {f['id']}: ACE Compressor sidechain on {tr.name}: "
                           + ", ".join(f"{k} {v:g}" for k, v in written)
                           + (f" ({share * 100:.0f}% of the way)" if share < 1 else ""))
                done.append(f["id"])
                continue
            if ed["op"] == "masking":
                share = max(O.amount_of(dec.get(f["id"])), 1) / 100.0
                tr = next((t for t in p.tracks if t.name == f["track"]), None)
                if tr is None or tr.kind != "audio":
                    skipped.append((f, f"no audio track called '{f['track']}' in this session (renamed since the scan?)"))
                    continue
                eq = f["eq"]
                msg, why = E.add_ace_eq_cut(tr, eq["freq"], eq["gain_db"] * share, eq["q"])
                if msg:
                    log.append(f"- {f['id']}: {msg}" + (f" ({share * 100:.0f}% of the proposed cut)" if share < 1 else ""))
                    done.append(f["id"])
                else:
                    skipped.append((f, why))
                continue
            if ed["op"] == "mpe-discrete":
                if not any(s.get("id") == ed.get("source") and s.get("type") == "midi" for s in p.native.iter("Source")):
                    skipped.append((f, "its MIDI source is no longer in the session (changed since the scan?)"))
                    continue
                k = MP.write_discrete(p.native, ed["source"], list(ed.get("params") or []))
                log.append(f"- {f['id']}: {f.get('track', '')}: {ed.get('name', '')}: Discrete interpolation for "
                           f"{len(ed.get('params') or [])} bend, pressure and slide lists ({k} changed)")
                done.append(f["id"])
                continue
            if ed["op"] == "mixer":
                tr = p.track(f["track"])
                if tr is None or tr.name != f["track"]:
                    skipped.append((f, "its track is no longer in the session (changed since the scan?)"))
                    continue
                share = O.amount_of(dec.get(f["id"])) / 100.0
                parts = []
                if ed.get("fader_db"):
                    f_db = float(ed["fader_db"]) * share
                    E.fader(tr, f_db)
                    parts.append(f"fader {f_db:+.1f} dB" + (f" ({share * 100:.0f}%)" if share < 1 else ""))
                if ed.get("pan") is not None:
                    E.pan(tr, float(ed["pan"]))
                    parts.append(f"pan {float(ed['pan']):+.2f}")
                if ed.get("mute") is not None:
                    E.mute(tr, bool(ed["mute"]))
                    parts.append("muted" if ed["mute"] else "unmuted")
                log.append(f"- {f['id']}: {tr.name}: " + ", ".join(parts))
                done.append(f["id"])
                continue
            hit = E.locate(p, ed["item"]) if "item" in ed else None
            tr = hit[0] if hit else next((t for t in p.tracks if t.name == f["track"]), None)
            if tr is None or tr.name != f["track"] or (ed["op"] in ("fade", "cut", "timing") and hit is None):
                skipped.append((f, "its region or track is no longer in the session (changed since the scan?)"))
                continue
            share = O.amount_of(dec.get(f["id"])) / 100.0
            shape = kv.get("shape", "linear")
            _backup_once(tr)
            if ed["op"] == "timing" and E.hit_inside_clip(ed.get("t"), hit[1].start):
                skipped.append((f, "the clip holds other hits too, and they would move with it: open it in Tune & Align"))
                continue
            if ed["op"] == "timing":
                move_s = float(ed["move"]) * share
                E.nudge_region(p, hit[1], move_s)
                log.append(f"- {f['id']}: {tr.name} @ {hit[1].start:.3f} s: timing nudge {move_s * 1000:+.1f} ms"
                           + (f" ({share * 100:.0f}% of the way)" if share < 1 else ""))
            elif ed["op"] == "fade":
                fade_s = float(kv["fade-ms"]) / 1000.0 if "fade-ms" in kv else max(0.001, float(ed["seconds"]) * share)
                ch = E.fade(p, hit[1], ed["which"], fade_s, shape)
                log.append(f"- {f['id']}: {tr.name} @ {hit[1].start:.3f} s: fade {ed['which']} "
                           + ("set" if ch else "already long enough, left as it was"))
            elif ed["op"] == "cut":
                prev = E.locate(p, ed["prev"]) if ed.get("prev") else None
                fs = float(kv["fade-ms"]) / 1000.0 if "fade-ms" in kv else max(0.001, float(ed.get("fade", 0.005)) * share)
                cut_amt = float(kv["amount"]) if "amount" in kv else float(ed.get("amount", 0.5)) * share
                if prev:
                    E.fade(p, prev[1], "out", fs, shape)
                E.fade(p, hit[1], "in", fs, shape)
                if kv.get("method") == "item":
                    E.region_gain(hit[1], -ed["size"] * cut_amt)
                    log.append(f"- {f['id']}: {tr.name} @ {ed['t']:.3f} s: region gain {-ed['size'] * cut_amt:+.1f} dB, "
                               f"{fs * 1000:.0f} ms fades at the cut")
                else:
                    ease_s = float(kv.get("ease-ms", ed.get("ease", 0.3) * 1000)) / 1000
                    E.ease(p, hit[1], -ed["size"] * cut_amt, ease_s)
                    log.append(f"- {f['id']}: {tr.name} @ {ed['t']:.3f} s: {-ed['size'] * cut_amt:+.1f} dB at the start of "
                               f"the region, back to normal over {ease_s * 1000:.0f} ms, {fs * 1000:.0f} ms fades at the cut")
            else:
                from hypnomix.session.smooth import PLOSIVE_MAX_DIP, SPIKE_MAX_DIP, VOCAL_SPIKE_MAX_DIP
                raw_db = abs(float(ed["db"]))
                if "amount" not in kv:
                    prob_s = f"{f.get('problem', '')} {f.get('kind', '')}".lower()
                    tr_s = str(tr.name or "").lower()
                    is_plosive = "plosive" in prob_s or "p-pop" in prob_s or "thump" in prob_s
                    is_vox = any(k in tr_s for k in ("vox", "vocal", "lead", "harm", "choir", "sing", "bgv"))
                    cap_db = PLOSIVE_MAX_DIP if is_plosive else (VOCAL_SPIKE_MAX_DIP if is_vox else SPIKE_MAX_DIP)
                    raw_db = min(raw_db, cap_db)
                db = raw_db * (float(kv["amount"]) / 0.5 if "amount" in kv else share)
                n = E.dip(p, tr, ed["t0"], ed["t1"], db, max(0.03, float(ed.get("ramp", 0.03))))
                if not n:
                    skipped.append((f, "no sounding region is under the burst any more"))
                    continue
                log.append(f"- {f['id']}: {tr.name} {ed['t0']:.3f}-{ed['t1']:.3f} s: gain dip {-db:.1f} dB "
                           f"in {n} region(s)")
            done.append(f["id"])
        except ValueError as e:
            failed.append(f"{f['id']}: {e}")
    return done


def _session_audio_dir(src, take_path):
    """Best folder inside the HypnoDAW session for a newly tuned WAV (never outside the session)."""
    src_p = Path(src).resolve()
    sess_root = src_p.parent
    take_p = Path(take_path)
    if take_p.parent.is_dir() and sess_root in take_p.resolve().parents:
        return take_p.parent
    inter = next((sess_root / "interchange").glob("*/audiofiles"), None)
    if inter is not None and inter.is_dir():
        return inter
    d = sess_root / "interchange" / src_p.stem / "audiofiles"
    d.mkdir(parents=True, exist_ok=True)
    return d


_UNSET = object()


def _is_readable_file(path):
    if not path:
        return False
    p = Path(path)
    try:
        if not p.is_file():
            return False
        with open(p, "rb"):
            return True
    except OSError:
        return False


def _load_song_chroma(scan, log):
    """Load song chroma once for all tune_items; fall back cleanly to None if the reference is unreadable."""
    from hypnomix.studio import chords as CHD
    chord_src = scan.get("backing") or scan.get("ref")
    if not chord_src or not Path(chord_src).exists():
        return None
    try:
        return CHD.song_harmony(chord_src)
    except Exception as e:
        msg = f"could not read chord reference '{Path(chord_src).name}' ({e}); tuning without chord check"
        log.append(f"- tune: {msg}")
        print(f"tune       note  {msg}")
        return None


def tune_takes(p, f, key, scan, sd, dec, log, failed, backups=None, answers=None, src=None, song_ch=_UNSET):
    """Pitch-correct every audio take file played by this track's regions in a HypnoDAW session.
    Writes new non-overwriting '(tuned).wav' files into the session's audiofiles folder, backs up the track's
    playlist as '(Before Fix)', clones each `<Source>` with a fresh ID, and repoints the track's active regions."""
    import soundfile as sf
    from hypnomix.studio import chords as CHD
    from hypnomix.workflow import oversight as O
    from hypnomix.workflow.fix import hx, last_line, safe_name, take_scales

    tr = _find_route(p, f.get("track")) or next(
        (t for t in p.tracks if t.name.lower() == str(f.get("track") or "").lower()), None
    )
    if tr is None or tr.kind != "audio":
        failed.append(f"{f['id']}: audio track '{f.get('track')}' is no longer in the session")
        return 0

    from hypnomix.app import daw_tune_align as _DTA
    bus_warn = _DTA.mixed_vocal_bus_warning(tr.name)
    if bus_warn:
        failed.append(f"{f['id']}: skipped '{tr.name}': {bus_warn}")
        print(f"tune       REFUSED  {tr.name}: mixed vocal + harmony bus")
        return 0

    sd_p = Path(sd) if sd else None
    key_json = (sd_p / "raw" / "key.json") if sd_p is not None else None
    eff_key = (key or "").strip()
    by_section = False
    if eff_key and eff_key != "sections":
        base_key_flags = ["--key", eff_key]
    elif key_json is not None and key_json.exists():
        by_section = True
        base_key_flags = None
    elif (scan.get("key") or "").strip():
        base_key_flags = ["--key", str(scan["key"]).strip()]
    elif (f.get("key") or "").strip():
        base_key_flags = ["--key", str(f["key"]).strip()]
    else:
        failed.append(f"{f['id']}: not tuned: no key detected or confirmed (pass --key \"<key>\")")
        print(f"tune       REFUSED  {f.get('track')}: no key available")
        return 0

    if song_ch is _UNSET:
        song_ch = _load_song_chroma(scan, log)
    ref_flags = ["--ref", scan["ref"]] if _is_readable_file(scan.get("ref")) else []
    amt = O.effective_amount(f, dec.get(f["id"]))
    amt_flags = O.amount_flags("tune", amt)

    # Collect sounding audio regions grouped by (take_path) -> {orig_sid: [clips]}
    srcs_map = {}
    for s_el in p.native.findall("./Sources/Source"):
        sid = s_el.get("id")
        if sid is not None:
            srcs_map[sid] = s_el
    from hypnomix.project import ardour as AR
    resolved = AR.sources(p.native, Path(src or p.path).parent)

    by_path = {}
    for c in tr.clips:
        if c.muted or c.kind != "audio" or c.native is None:
            continue
        i = 0
        while c.native.get(f"source-{i}") is not None:
            sid = c.native.get(f"source-{i}")
            info = resolved.get(sid)
            if info and info[0] == "audio" and info[1] is not None:
                tp = Path(info[1])
                by_path.setdefault(tp, {}).setdefault(sid, []).append(c)
            i += 1
    if not by_path:
        failed.append(f"{f['id']}: {tr.name} has no sounding audio regions to tune")
        return 0

    work_dir = (sd_p / "raw" / "tune_work") if sd_p is not None else (Path(src or p.path).parent / ".tune_work")
    work_dir.mkdir(parents=True, exist_ok=True)
    ans_list = list(answers or ())

    backed_up = False
    n_tuned = 0
    for take_path, sid_clips in by_path.items():
        if not take_path.exists():
            failed.append(f"{f['id']}: take file not found: {take_path.name}")
            continue
        audio_dir = _session_audio_dir(src or p.path, take_path)
        dest, k = audio_dir / f"{safe_name(take_path.stem)} (tuned).wav", 1
        while dest.exists():
            k += 1
            dest = audio_dir / f"{safe_name(take_path.stem)} (tuned {k}).wav"
        sfx = "" if k == 1 else f" {k}"

        all_clips = []
        seen_ids = set()
        for clist in sid_clips.values():
            for c in clist:
                if id(c) not in seen_ids:
                    seen_ids.add(id(c))
                    all_clips.append(c)
        spans = [
            (c.start, c.end, c.take.offset, c.take.offset + c.length * (getattr(c.take, "rate", 1.0) or 1.0))
            for c in all_clips
        ]

        if song_ch is not None:
            npz = work_dir / f"{safe_name(take_path.stem)} (chords{sfx}).npz"
            CHD.save(npz, CHD.take_time(song_ch, spans, int(sf.info(str(take_path)).duration / CHD.HOP_S) + 1))
            chord_flags = ["--chords", npz]
        else:
            chord_flags = ["--no-chord-check"]

        if by_section:
            tk_json = work_dir / f"{safe_name(take_path.stem)} (key map{sfx}).json"
            secs_t = take_scales(key_json, spans, tk_json)
            from hypnomix.studio.tune import _pc
            uns = [x for x in secs_t if x.get("unsure") and x.get("disputed")]

            def _about(ans):
                bars, _, note = ans.rpartition("=")
                if bars:
                    return any(x["bars"] == bars.strip() for x in uns)
                if note.strip().lower() == "both":
                    return bool(uns)
                return any(_pc(note.strip()) in {_pc(n) for d_ in x["disputed"] for n in d_.split(",")} for x in uns)

            take_key = ["--scales", tk_json] + [y for ans in ans_list if _about(ans) for y in ("--answer", ans)]
        else:
            take_key = list(base_key_flags)

        code, txt = hx("tune", take_path, dest, *take_key, *chord_flags, *ref_flags, *amt_flags)
        ok = code == 0 and dest.exists()
        if ok:      # the humanity budget: shrink once, else leave the take as performed
            from hypnomix.workflow import humanity_gate as HG
            def _again(pct, dest=dest, take_key=take_key):
                c2, _t = hx("tune", take_path, dest, *take_key, *chord_flags, *ref_flags, *O.amount_flags("tune", pct))
                return c2 == 0 and dest.exists()
            keep, hl = HG.gate(take_path, dest, amt, _again, track=tr.name)
            txt += "\n" + "\n".join(hl)
            for hline in hl:
                print("           " + hline)
            if not keep:
                log += [f"### tune {tr.name}, take {take_path.name}: {HG.LEFT}", "", "```", txt.strip()[-1200:], "```", ""]
                continue
        log += [f"### tune {tr.name}, take {take_path.name}: {'written ' + dest.name if ok else 'FAILED'}", "",
                "```", txt.strip()[-1200:], "```", ""]
        if not ok:
            failed.append(f"{f['id']}: tune failed on take {take_path.name}: {last_line(txt)}")
            continue

        if not backed_up and backups is not None:
            info_b = E.backup_track_playlist(p, tr)
            if info_b:
                backups[tr.name] = info_b
            backed_up = True

        for orig_sid, clist in sid_clips.items():
            new_sid = E.add_tuned_source(p, orig_sid, dest.name)
            for c in clist:
                E.repoint_region_source(c, orig_sid, new_sid)
        n_tuned += 1
        log.append(f"- {f['id']}: {tr.name}: tuned {take_path.name} -> {dest.name} ({len(all_clips)} region(s), {amt}%)")
        print(f"tune       ok  {tr.name}: {take_path.name} -> {dest.name} ({len(all_clips)} region(s), {amt}%)")
    return n_tuned


def run(sd, scan, src, out, set_items, dec, verify=True, tune_items=None, key=None, answers=None):
    """Returns (out or None, log lines, failed, skipped)."""
    from hypnomix.core import atomic as AT
    log, failed, skipped = [], [], []
    backups = {}
    p = PJ.load(src)
    colour_items = [f for f in set_items if f.get("tool") == "colour"]
    other_items = [f for f in set_items if f.get("tool") != "colour"]
    done = apply_edits(p, other_items, dec, log, failed, skipped, backups=backups)
    added_tracks = []
    if colour_items:
        from hypnomix.session import colour_ardour as CA
        from hypnomix.session import colour as C
        props, ids_want, tweaks, of = [], set(), {}, {}
        for f in colour_items:
            if not f.get("colour"):
                skipped.append((f, "this colour finding has no proposal details (re-run colour --plan)"))
                continue
            c = dict(f["colour"])
            cid = c.setdefault("id", f["id"])
            of[cid] = f
            c.setdefault("octave", "auto")
            kv = _kv(dec, f)
            if "amount" in kv:
                try:
                    amt = float(kv["amount"])
                    if not (0.0 <= amt <= 1.0):
                        raise ValueError("amount must be between 0 and 1")
                    tweaks[cid] = {"amount": amt}
                except ValueError as e:
                    failed.append(f"{f['id']}: {e}")
                    continue
            props.append(c)
            ids_want.add(cid)
        if props:
            added_tracks, cnotes = CA.apply_to_session(p, props, ids_want, tweaks)
            for n in cnotes:
                log.append(f"- {n}")
            for pr in props:                    # only the proposals that really got a track count as written
                if C.track_name(pr) in added_tracks:
                    done.append(of[pr["id"]]["id"])
                else:
                    skipped.append((of[pr["id"]], "its part or its regions in those bars are no longer in the "
                                                  "session (changed since the scan?)"))
    tuned_count = 0
    if tune_items:
        shared_ch = _load_song_chroma(scan, log)
        for f in tune_items:
            n_t = tune_takes(p, f, key, scan, sd, dec, log, failed, backups=backups, answers=answers, src=src, song_ch=shared_ch)
            if n_t:
                tuned_count += n_t
                done.append(f["id"])
    total_requested = len(set_items) + len(tune_items or ())
    print(f"edits      {len(done)} of {total_requested} approved written")
    if not done:
        return None, log, failed, skipped
    has_timing = any(f["id"] in done and (f.get("edit") or {}).get("op") == "timing" for f in set_items)
    has_tuned = tuned_count > 0
    E.save(p, out)
    errs = E.check(src, out, timing=has_timing, backups=bool(backups), added_tracks=added_tracks, tuned=has_tuned)
    if errs:
        bad = out.with_name(out.stem + " (BROKEN, do not open).ardour")
        AT.replace(out, bad)
        failed += [f"structure check: {e}" for e in errs]
        log += ["### structure check: FAILED", ""] + [f"- {e}" for e in errs] + [""]
        print(f"check      FAILED: the written session is not sound. Renamed to {bad.name}; keep using the original.")
        return None, log, failed, skipped
    if backups and sd:
        try:
            AT.write_json(sd / "ab_tracks.json", dict(session=str(out), tracks=backups))
        except Exception:
            pass
    print(f"check      structure OK; wrote {out}")
    changes = E.diff(src, out, timing=has_timing, added_tracks=added_tracks, tuned=has_tuned)
    log += ["### structure check: OK (same tracks, folders, regions, positions and lengths; nothing else differs)", "",
            "### what changed (the new session read back)", ""] + [f"- {c}" for c in changes] + [""]
    print("changed    read back from the new file:")
    for c in changes:
        print(f"           - {c}")
    clip_items = [f for f in set_items if f["id"] in done and f.get("tool") == "clips"]
    if verify and clip_items:
        log += verify_clips(out, sd, clip_items, {})
    return out, log, failed, skipped
