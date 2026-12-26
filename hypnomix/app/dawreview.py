"""The DAW view's Review: the HypnoMix loop (scan, review, apply) on the session open in the HypnoDAW engine.

  POST /api/dawreview/scan     {save?}: bounce the mix into the scan folder (session_export_mix + export_status), then
                               `hypnomix scan SESSION.ardour --mix` through the app's job runner (one job at a time;
                               GET /api/job shows its progress). The scan reads the SAVED session file, so with
                               unsaved changes in the engine the route answers 409 {"error": "unsaved", "dirty": true}
                               and does nothing, unless the body says "save": true (the person's own "Save and scan":
                               session_save first, in place, as a step the job log shows). A session with nothing
                               unsaved is not saved again. If the session is changed while the mix is bounced, the
                               scan stops with a sentence saying so (the findings would not match the mix).
  GET  /api/dawreview/state    the open session, its scan folder (if it was scanned) and what Apply would write
  GET  /api/dawreview/findings ?dir=   the scan's findings and decisions (as /api/review), each with where it is in
                               seconds (`at_s`), the engine track it is on (`engine_track`) and what Apply does with it
  GET  /api/dawreview/evidence ?dir=&id=   short-term level of the finding's track (the scan's render, or the
                               recording it names) and of the bounced mix around the spot, their 1/6-octave spectra
                               over the finding's span (cached in the scan's evidence-spectrum.json) and the problem
                               band in Hz (`band`, null when the finding names no frequencies)
  POST /api/dawreview/decide   {dir, id, decision: approve|skip|change|clear, note, amount}: the same decisions.json
                               as `hypnomix fix --decide` and the Songs review
  POST /api/dawreview/recs_save|recs_apply|recs_undo   the Recommended plug-ins checklist (every scan mode) (hypnomix/app/dawrecs.py)
  POST /api/dawreview/apply    {dir}: `hypnomix fix SCAN --approved --out "<snapshot> (HypnoMix).ardour"` in the
                               session folder (a new snapshot; the original is never written)
  POST /api/dawreview/abset    {dir}: `hypnomix abset SCAN --out "<snapshot> (A-B).ardour"` (workflow/abset_ardour.py): one
                               new snapshot with every proposed fix as a B the view switches over MCP; ab_ardour.json
  GET  /api/dawreview/abstate  ?dir=   that A/B session (its items, match_db) and whether the engine has it open
  GET  /api/dawreview/ab-pairs ?path=  the whole-song A | B pairs of that snapshot (hypnomix/project/ardour_ab.py); Apply All
                               adds a muted "<track> (A)" twin of every track it changed
  POST /api/dawreview/blind    {dir, id, picked: X|Y, was: A|B}: one blind choice into the scan's blind.json
  POST /api/dawreview/ab       {dir, id}: `hypnomix ab SCAN --ids ID` (the before / after pair, where `ab` can build
                               one for a HypnoDAW session: repaired recordings; clip and mixer moves it cannot yet)

Opening the new snapshot is the engine supervisor's own `POST /api/daw/open`, after the person's click.
Nothing here changes or saves the open session without the person's click: a scan saves it only when its request says
"save": true, which the view sends only after asking. Apply writes ONE new snapshot file, whole or not at all.
"""
import json
import math
import re
import time
from pathlib import Path

WRITTEN = ("fade", "cut", "dip", "timing", "mixer", "mpe-discrete", "ace-comp", "ace-sidechain", "masking")      # what fix_ardour writes into the new snapshot
MIX_NAME = "mix (engine bounce).wav"
_GRID = {}
_BAR_TIMES = {}      # session -> beats -> seconds, for one whose tempo changes or whose first bar is short (None: count from the tempo)
_MEDIA_IDX = {}


def _session_media_index(source):
    """Map track names and source audio filenames to (Path, first_clip_start_sec, track_name), cached by mtime."""
    if not source:
        return {}, {}
    p = Path(source)
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        key = (str(p), 0)
    if key in _MEDIA_IDX:
        return _MEDIA_IDX[key]
    by_track, by_file = {}, {}
    try:
        from hypnomix import project as PJ
        pr = PJ.load(p)
        for t in getattr(pr, "tracks", []) or []:
            tname = getattr(t, "name", "") or ""
            for c in getattr(t, "clips", []) or []:
                tk = getattr(c, "take", None)
                tp = getattr(tk, "path", None) if tk is not None else None
                if not tp:
                    continue
                ap = Path(tp)
                if not ap.is_file():
                    continue
                st = float(getattr(c, "start", 0.0) or 0.0)
                tl = tname.lower()
                if tl and (tl not in by_track or st < by_track[tl][1]):
                    by_track[tl] = (ap, st, tname)
                for k in (ap.name.lower(), ap.stem.lower(), re.sub(r"%[LR]$|-[LR]$", "", ap.stem, flags=re.IGNORECASE).lower()):
                    if k and (k not in by_file or st < by_file[k][1]):
                        by_file[k] = (ap, st, tname)
    except (Exception, SystemExit):     # the reader stops with SystemExit on a session it cannot read
        pass
    try:
        inter = p.parent / "interchange"
        if inter.is_dir():
            for af in inter.glob("*/audiofiles/*"):
                if af.is_file() and af.suffix.lower() in (".wav", ".flac", ".aif", ".aiff", ".ogg", ".mp3"):
                    for k in (af.name.lower(), af.stem.lower(), re.sub(r"%[LR]$|-[LR]$", "", af.stem, flags=re.IGNORECASE).lower()):
                        by_file.setdefault(k, (af, 0.0, None))
    except Exception:
        pass
    for old in [k for k in _MEDIA_IDX if k[0] == key[0]]:   # one entry per session: every save made a new one
        _MEDIA_IDX.pop(old, None)
    while len(_MEDIA_IDX) >= 8:
        _MEDIA_IDX.pop(next(iter(_MEDIA_IDX)), None)
    _MEDIA_IDX[key] = (by_track, by_file)
    return by_track, by_file


def _lookup_media(source, track, eng_track=None):
    """Find (audio_path, first_start_sec, matched_track_name) for a finding's track or recording name."""
    by_track, by_file = _session_media_index(source)
    for cand in (eng_track, track):
        if not cand or str(cand).strip().lower() in ("", "mix", "(whole song)", "(vocal parts)"):
            continue
        s = str(cand).strip()
        sl = s.lower()
        if sl in by_track:
            return by_track[sl]
        if sl in by_file:
            return by_file[sl]
        stem = re.sub(r"%[LR]$|-[LR]$", "", Path(s).stem if Path(s).suffix else s, flags=re.IGNORECASE).lower()
        if stem in by_track:
            return by_track[stem]
        if stem in by_file:
            return by_file[stem]
    return None, None, None


def render_stub_report(engine):
    """{"lines": [str], "stubs": [str]}: what to tell about plug-ins that did nothing in a render just made (a stub the
    engine loaded switched off, or a sampler whose filter is Off under cutoff automation). A check that cannot be made
    is one of the lines: the render stands, but it never quietly skips the check."""
    from hypnomix.app import render_stubs as RS

    def call(name, args):
        return _tool(engine, name, args, timeout=15.0)

    lines, stubs = [], []
    try:
        res = RS.check_render_stubs(call)
        lines += RS.render_report_lines(res)
        stubs = RS.stub_names(res)
    except Exception as exc:                                    # never fails the render itself
        lines.append(RS.could_not_check_text(exc))
    try:
        lines += RS.sampler_filter_warnings(call)["warnings"]
    except Exception:
        pass
    return {"lines": lines, "stubs": stubs}


def _tool(engine, name, args=None, timeout=8.0):
    """One engine tool call -> its structured result (RuntimeError with the engine's message on an error)."""
    r = engine.call("tools/call", {"name": name, "arguments": args or {}}, timeout=timeout) or {}
    if r.get("isError"):
        raise RuntimeError(((r.get("content") or [{}])[0].get("text")) or f"{name} failed")
    if "structuredContent" in r:
        return r["structuredContent"]
    try:
        return json.loads(r["content"][0]["text"])
    except Exception:
        return {}


def _engine():
    from hypnomix.app import daw as DW
    return DW.ENGINE


def open_session(engine=None):
    """The .ardour file the engine has open (asks the engine; falls back to what the app started it on)."""
    engine = engine or _engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it (Engine at the top right) and open a session")
    try:
        snaps = _tool(engine, "session_list_snapshots")
        cur = next((s for s in snaps.get("snapshots", []) if isinstance(s, dict) and s.get("current")), None)
        if cur and cur.get("file"):
            return Path(cur["file"]), bool(snaps.get("dirty"))
    except RuntimeError:
        pass
    if engine.session:
        return Path(engine.session), False
    raise RuntimeError("the engine has no saved session open (press Save in the Studio tab once, then scan)")


def scan_folder(srv, session):
    return srv.work() / "scan" / srv.safe(f"{session.stem} (DAW)")


def out_for(session):
    """`<snapshot> (HypnoMix).ardour` beside it; numbered when that exists (nothing is ever overwritten)."""
    base = re.sub(r" \(hypnomix(?: \d+)?\)$", "", session.stem, flags=re.IGNORECASE)
    out = session.parent / f"{base} (HypnoMix).ardour"
    n = 2
    while out.exists():
        out = session.parent / f"{base} (HypnoMix {n}).ardour"
        n += 1
    return out


# ---------------------------------------------------------------- scan
class Unsaved(RuntimeError):
    """The session has changes that are not in its file: a scan would read a different song than the bounce plays."""


def bounce_levels(mix, analysis):
    """The bounce's loudness and true peak as one line, measured the way the scan measures it (ffmpeg's EBU R128
    figures, which the findings quote), 1 decimal. Falls back to the engine's own figures when ffmpeg is not there."""
    from hypnomix.ears import measure
    m = measure.ffmpeg_ebur128(mix)
    tp, lufs = m.get("true_peak_dbtp"), m.get("integrated_lufs")
    if tp is None or lufs is None:
        tp, lufs = analysis.get("truePeakDb"), analysis.get("integratedLufs")
    f = lambda v, s="": "?" if not isinstance(v, (int, float)) else f"{v:{s}.1f}"
    return f"true peak {f(tp, '+')} dBTP, {f(lufs)} LUFS"


def _export_mix_args(engine, mix, session=None):
    """Arguments for session_export_mix: ask for 32-bit float when the engine's tool schema offers it, and bound the range when holding regions exist."""
    args = {"path": str(mix)}
    tools = []
    if hasattr(engine, "tools"):
        try:
            tools = engine.tools() or []
        except Exception:
            tools = []
    tool = next((t for t in tools if isinstance(t, dict) and t.get("name") == "session_export_mix"), None)
    props = ((tool or {}).get("inputSchema") or {}).get("properties") or (tool or {}).get("properties") or {}
    bd = props.get("bit_depth")
    if isinstance(bd, dict):
        enum = bd.get("enum")
        if (isinstance(enum, list) and 32 in enum) or (enum is None and bd.get("type") == "integer"):
            args["bit_depth"] = 32
    sf_prop = props.get("sample_format")
    if isinstance(sf_prop, dict) and isinstance(sf_prop.get("enum"), list):
        for cand in ("float32", "f32", "float"):
            if cand in sf_prop["enum"]:
                args["sample_format"] = cand
                break
    if session is not None:
        try:
            import xml.etree.ElementTree as ET
            from hypnomix.project import ardour
            sp = Path(session)
            if sp.is_file():
                raw_xml = sp.read_text(encoding="utf-8", errors="replace")
                end_samples = 0
                if ardour.HOLD_REGION_PREFIX in raw_xml:
                    end_samples = ardour.session_end_samples(sp)
                elif "Filler (Outside Loop)" in raw_xml:
                    # Do not bounce unreferenced/post-loop filler parked past the song end marker
                    root = ET.fromstring(raw_xml)
                    sr = int(root.attrib.get("sample-rate") or 44100)
                    for loc in root.findall("./Locations/Location"):
                        if (loc.attrib.get("name") or "").strip() == "Filler (Outside Loop)":
                            st_val = str(loc.attrib.get("start") or "").strip()
                            # the session's own tempo map: a beat-time marker after a tempo change lands where
                            # the engine puts it, and the session's own superclock rate is used for audio time
                            clock = ardour.tempo_map(root, sr, ardour.session_version(root), [])[0]
                            end_samples = max(0, int(round(clock.pos(st_val) * sr)))
                            break
                if end_samples > 0 and (not props or "end_samples" in props):
                    if not props or "start_samples" in props:
                        args["start_samples"] = 0
                    args["end_samples"] = end_samples
        except (Exception, SystemExit):     # the range is only a refinement: the bounce goes on without it
            pass
    return args


def _has_full_scale_runs(mix, min_run=3, thresh=0.9999):
    """True when the bounced audio file contains runs of >= min_run consecutive full-scale samples."""
    try:
        import numpy as np
        import soundfile as sf
        with sf.SoundFile(str(mix)) as fh:
            tail = None
            while True:
                blk = fh.read(65536, dtype="float32", always_2d=True)
                if not len(blk):
                    return False
                hot = np.abs(blk) >= thresh
                if tail is not None:
                    hot = np.vstack([tail, hot])
                for ch in range(hot.shape[1]):
                    col = hot[:, ch]
                    if col.sum() >= min_run:
                        # check for min_run consecutive True values
                        cs = np.cumsum(col, dtype=np.int32)
                        cs[min_run:] = cs[min_run:] - cs[:-min_run]
                        if np.any(cs[min_run - 1:] >= min_run):
                            return True
                tail = hot[-(min_run - 1):] if min_run > 1 else None
    except Exception:
        return False


def _is_float_file(mix):
    """True when the bounce was written as floating point (it then keeps peaks above 0 dBFS unclipped)."""
    try:
        import soundfile as sf
        return str(sf.info(str(mix)).subtype).upper() in ("FLOAT", "DOUBLE")
    except Exception:
        return False


def bounce_clip_warning(mix, analysis):
    """Plain warning line when the engine's analysis or the written bounce file shows clipping, else ''.
    A floating-point bounce is not clipped by the export, so its line says so instead (see bounce_clipped)."""
    tp = (analysis or {}).get("truePeakDb")
    if isinstance(tp, (int, float)) and tp > 0.0:
        if _is_float_file(mix):
            return (f"warning: the mix goes about {tp:.1f} dB over 0 dBTP. The scan measured it unclipped, but a 16- or "
                    "24-bit export or an MP3 of it will clip. Lower the Master fader or a bus, then scan again.")
        return (f"warning: the mix clips by about {tp:.1f} dB, so levels and true peaks were measured on a clipped "
                "copy. Lower the Master fader or a bus, then scan again.")
    if _has_full_scale_runs(mix):
        return ("warning: the mix clips (runs of full-scale samples), so levels and true peaks were measured on a "
                "clipped copy. Lower the Master fader or a bus, then scan again.")
    return ""


SILENT_DBFS = -90.0


def _bounce_peak_dbfs(mix):
    """The bounced file's sample peak in dBFS (-inf for digital silence), or None when it cannot be read."""
    try:
        import numpy as np
        import soundfile as sf
        peak = 0.0
        with sf.SoundFile(str(mix)) as fh:
            if fh.frames <= 0:
                return float("-inf")
            for blk in fh.blocks(blocksize=65536, dtype="float32", always_2d=True):
                if len(blk):
                    peak = max(peak, float(np.max(np.abs(blk))))
        return 20.0 * math.log10(peak) if peak > 0 else float("-inf")
    except Exception:
        return None


def bounce_silence_warning(mix, analysis):
    """Plain warning line when the bounce is silent (or as good as: under -90 dBFS), else ''. A silent bounce makes
    every mix finding meaningless, and the usual causes are in the session, not the scan. Read from the file when it
    can be read; otherwise from the engine's own true-peak figure."""
    peak = _bounce_peak_dbfs(mix)
    if peak is None:
        tp = (analysis or {}).get("truePeakDb")
        if not isinstance(tp, (int, float)) or not (tp <= SILENT_DBFS):
            return ""
    elif peak > SILENT_DBFS:
        return ""
    return ("warning: the bounce is silent, so the mix findings mean nothing; check the Master is not muted or turned "
            "all the way down, that no track is soloed by mistake (a solo silences every other track), that the "
            "tracks' audio files are found, and that the song has audio inside the session range, then scan again")


def _mix_duration_str(mix):
    """Mix length from the bounced audio file as 'm:ss' (or 'h:mm:ss'), or None if unreadable."""
    try:
        import soundfile as sf
        sec = int(round(float(sf.info(str(mix)).duration)))
        if sec < 0:
            return None
        m, s = divmod(sec, 60)
        if m >= 60:
            h, m = divmod(m, 60)
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m}:{s:02d}"
    except Exception:
        return None


def _is_true_peak_finding(f):
    """True when a finding is about mix true peak, loudness targets, or clipping on the bounced mix."""
    if str(f.get("tool") or "").lower() in ("measure", "qc", "translate"):
        return True
    blob = " ".join(str(f.get(k) or "") for k in ("id", "kind", "problem")).lower()
    return any(tok in blob for tok in ("true peak", "true_peak", "dbtp", "clipping"))


_VALID_PITCH_ROLES = frozenset(("vocals", "strings", "brass", "guitar", "bass", "keys", "all"))
_VALID_TIMING_ROLES = frozenset(("drums", "bass", "melodic", "vocals", "all"))
_VALID_SCAN_MODES = frozenset(("quick", "quick_mix", "mastering"))


def _map_song_sections(session, meta, say=None, timeout=15.0):
    """Store the song's unique sections for Auto Scenes in the scan's daw-session.json: song_sections (the unique
    scenes), arrangement_order (every section in playback order -> scene_index), song_sections_tempo /
    _sample_rate / _version (daw_scenes.ENGINE_VERSION: an older map is not trusted). Bounded by `timeout`
    seconds so huge multi-take sessions never stall the scan on older laptops. Never fails the scan."""
    import threading
    box = {}
    def _run():
        try:
            from hypnomix.app import daw_scenes as DS
            box["res"] = DS.detect_unique_scenes(session, max_scenes=12)
            box["ver"] = DS.ENGINE_VERSION
        except Exception:
            pass
    t = threading.Thread(target=_run, name="hypnomix-map-sections", daemon=True)
    t.start()
    t.join(timeout=timeout)
    if t.is_alive():
        if say:
            say("skipped Auto Scenes section map (session is large; continuing directly to mix scan)")
        return meta
    sc_res = box.get("res")
    if sc_res and sc_res.get("scenes"):
        meta["song_sections"] = sc_res["scenes"]
        meta["arrangement_order"] = sc_res.get("arrangement_order") or []
        meta["song_sections_tempo"] = sc_res.get("tempo")
        meta["song_sections_sample_rate"] = sc_res.get("sample_rate")
        meta["song_sections_version"] = box.get("ver")
        if say:
            say(f"mapped {len(sc_res['scenes'])} unique song sections "
                f"({len(meta['arrangement_order'])} in arrangement order) for Auto Scenes")
    return meta


def start_scan(srv, save=True, only=None, options=None, scan_mode=None, intake=None):
    """Start the scan job. A session with unsaved changes is saved first when `save` (the route passes only the
    person's explicit "save": true; the Assistant's scan_session passes the default, after its card, which says it saves,
    was approved); with save False it raises Unsaved and nothing is done. When `only` is a list of scan groups
    without 'mix', the slow full mix bounce is skipped. When `scan_mode` is 'quick_mix', slow review/repair checks
    (pitch, timing, clicks, recordings, hygiene) are skipped in favor of mixing/mastering checks."""
    engine = _engine()
    try:                                # a value the Assistant's Hear it is trying is put back first: never saved, never bounced
        from hypnomix.app import chat as _chat
        _chat.preview_end("the session is being scanned")
    except ImportError:
        pass
    session, reported = open_session(engine)
    dirty = bool(reported or getattr(engine, "dirty", False))
    if dirty and not save:
        raise Unsaved("unsaved")
    d = scan_folder(srv, session)
    mix = d / MIX_NAME
    job = srv.JOB
    seen = {}

    def say(line):                      # steps done here, not commands: they say what they did in the job's log
        job["log"].append(line)         # (looked up when said: run_job starts the job with a fresh log)

    def save():
        _tool(engine, "session_save", {}, timeout=60)
        say(f"saved {session.name} (you chose Save and scan)")
        seen["edits"] = getattr(engine, "_edits", None)

    def bounce():
        seen.setdefault("edits", getattr(engine, "_edits", None))
        d.mkdir(parents=True, exist_ok=True)
        t_start = time.time()
        r = _tool(engine, "session_export_mix", _export_mix_args(engine, mix, session=session), timeout=30)
        jid, t0 = r.get("jobId"), time.time()
        poll_errs = 0
        try:
            while r.get("state") == "running":
                if job.get("stopped"):
                    raise RuntimeError("the bounce was stopped")
                if not jid:
                    raise RuntimeError("the engine started the bounce but gave no job to follow: restart the engine "
                                       "and scan again")
                if time.time() - t0 > 1800:
                    raise RuntimeError("the bounce took longer than 30 minutes")
                time.sleep(1.5)
                try:
                    r = _tool(engine, "export_status", {"job_id": jid}, timeout=20)
                    poll_errs = 0
                except Exception as pe:
                    poll_errs += 1
                    if poll_errs >= 6:
                        raise pe
                    continue
                job["step"] = f"Bouncing the mix · {round(100 * float(r.get('progress') or 0))}%"
        except Exception:
            try:
                _tool(engine, "export_cancel", {"job_id": jid}, timeout=5)
            except Exception:
                pass
            raise
        if r.get("state") != "done" or not mix.exists():
            raise RuntimeError(f"the bounce failed: {r.get('error') or r.get('state')}")
        try:                            # a mix left from an earlier scan is not this bounce (2 s: FAT/exFAT time steps)
            stale = mix.stat().st_mtime < t_start - 2.0
        except OSError:
            stale = False
        if stale:
            raise RuntimeError("the bounce failed: the engine said it finished but wrote no new mix file "
                               "(is the disk full or the scan folder read-only?)")
        if seen.get("edits") is not None and getattr(engine, "_edits", None) != seen["edits"]:
            mix.unlink()
            raise RuntimeError("the session was changed while the mix was bounced, so the scan would not match it: "
                               "scan again when you have finished editing")
        a = r.get("analysis") or {}
        elapsed = float(r.get("elapsedSeconds", 0) or 0)
        dur_s = _mix_duration_str(mix)
        timing = f"mix {dur_s}, rendered in {elapsed:.0f} s" if dur_s else f"rendered in {elapsed:.0f} s"
        say(f"bounced the mix → {mix.name} ({timing}; {bounce_levels(mix, a)})")
        clip_warn = bounce_clip_warning(mix, a)
        if clip_warn:
            say(clip_warn)
        silent_warn = bounce_silence_warning(mix, a)
        if silent_warn:
            say(silent_warn)
        stub_info = render_stub_report(engine)      # a plug-in the engine held off did nothing in this bounce: say so
        for line in stub_info["lines"]:
            say(line)
        from hypnomix.core import atomic
        meta = dict(session=str(session), mix=str(mix), when=time.time(), scan_mode=resolved_mode)
        if stub_info["lines"]:
            meta["render_warnings"] = stub_info["lines"]
            meta["stubbed_plugins"] = stub_info["stubs"]
        if only_clean:
            meta["only"] = only_clean
        _map_song_sections(session, meta, say)
        if resolved_mode == "quick_mix":
            say("quick mix & master scan — skipped slow repair checks (pitch, timing, clicks, breaths); focusing on mix balance, loudness, EQ & compression")
        if clip_warn:
            meta["clip_warning"] = clip_warn
            meta["bounce_clipped"] = "clipped copy" in clip_warn
        if silent_warn:
            meta["silent_warning"] = silent_warn
            meta["bounce_silent"] = True
        atomic.write_json(d / "daw-session.json", meta)

    from hypnomix.workflow import scan_project as _SP
    valid_groups = set(_SP.GROUPS)
    mode_clean = str(scan_mode).strip().lower() if isinstance(scan_mode, str) else ""
    if mode_clean not in _VALID_SCAN_MODES:
        mode_clean = ""
    only_clean = []
    if isinstance(only, (list, tuple)):
        only_clean = [str(g).strip().lower() for g in only if str(g).strip().lower() in valid_groups]
        only_clean = list(dict.fromkeys(only_clean))
    if mode_clean == "quick_mix" and not only_clean:
        only_clean = list(_SP.QUICK_MIX_GROUPS)
    need_mix_bounce = (not only_clean) or ("mix" in only_clean)
    if mode_clean:
        resolved_mode = mode_clean
    elif not need_mix_bounce:
        resolved_mode = "quick"
    elif only_clean and set(only_clean).issubset(set(_SP.QUICK_MIX_GROUPS)):
        resolved_mode = "quick_mix"
    else:
        resolved_mode = "mastering"

    opts = options if isinstance(options, dict) else {}
    pitch_roles = [str(r).strip().lower() for r in (opts.get("pitch_roles") or []) if str(r).strip().lower() in _VALID_PITCH_ROLES]
    pitch_roles = list(dict.fromkeys(pitch_roles))
    pitch_tracks = [str(t).strip() for t in (opts.get("pitch_tracks") or []) if str(t).strip()]
    pitch_tracks = list(dict.fromkeys(pitch_tracks))
    timing_roles = [str(r).strip().lower() for r in (opts.get("timing_roles") or []) if str(r).strip().lower() in _VALID_TIMING_ROLES]
    timing_roles = list(dict.fromkeys(timing_roles))

    scan_cmd = ["scan", str(session), "--out", str(d)]
    if need_mix_bounce:
        scan_cmd += ["--mix", str(mix)]
    for g in only_clean:
        scan_cmd += ["--only", g]
    if resolved_mode == "quick_mix":
        scan_cmd.append("--quick-mix")      # also leaves out the small-speaker translation check (the slowest of the mix tools)
    for pr in pitch_roles:
        scan_cmd += ["--pitch-roles", pr]
    for pt in pitch_tracks:
        scan_cmd += ["--pitch-track", pt]
    for tr in timing_roles:
        scan_cmd += ["--timing-roles", tr]
    if intake is not None:          # the intake's answers: the scan folder keeps them (intake.json), the scan gets --like
        from hypnomix.app import dawintake as _IN
        scan_cmd += _IN.scan_args(intake["answers"], need_mix_bounce)

    def write_meta_no_bounce():
        from hypnomix.core import atomic
        d.mkdir(parents=True, exist_ok=True)
        meta = dict(session=str(session), mix=str(mix) if mix.exists() else "", when=time.time(),
                    only=only_clean, scan_mode="quick")
        atomic.write_json(d / "daw-session.json", meta)
        say("quick scan — skipped full mix bounce (run Mastering Scan when ready for final loudness & true-peak review)")

    if intake is not None:
        from hypnomix.app import dawintake as _IN
        _IN.write_intake(d, intake["answers"], intake.get("simple"))
    steps = ([("Saving the session", save, True)] if dirty else []) + (
        [("Bouncing the mix", bounce, True)] if need_mix_bounce else [("Preparing quick scan", write_meta_no_bounce, True)]
    ) + [
        ("Scanning (changes nothing)", scan_cmd, True),
    ]
    srv.run_job("scan", f"Review: {session.name}", steps, d)
    return {"job": job["id"], "dir": str(d), "session": str(session), "only": only_clean,
            "scan_mode": resolved_mode}


# ---------------------------------------------------------------- findings
def _grid(source):
    """(tempo, beats per bar, track names) of a session, cached by its mtime."""
    p = Path(source)
    try:
        key = (str(p), p.stat().st_mtime)
    except OSError:
        key = (str(p), 0)
    if key not in _GRID:
        for old in [k for k in _GRID if k[0] == key[0]]:    # one entry per session: every save made a new one
            _GRID.pop(old, None)
        while len(_GRID) >= 8:
            _GRID.pop(next(iter(_GRID)), None)
        try:
            from hypnomix import project as PJ
            pr = PJ.load(p)
            _GRID[key] = (pr.tempo or 120.0, pr.beats_per_bar or 4, [t.name for t in pr.tracks])
            _BAR_TIMES[key[0]] = pr.seconds_at if pr.clock or pr.lead_in else None
        except (Exception, SystemExit):     # the reader stops with SystemExit on a session it cannot read
            _GRID[key] = (120.0, 4, [])
            _BAR_TIMES[key[0]] = None
    return _GRID[key]


def _clock(s):
    """'0:22.37' or '1:02:03.5' -> seconds."""
    parts = str(s).split(":")
    try:
        return sum(float(x) * 60 ** i for i, x in enumerate(reversed(parts)))
    except ValueError:
        return None


def seconds_of(f, tempo, bpb, bar_time=None):
    """Where a finding is, in seconds from the session start, or None (a whole-take or whole-song finding).
    bar_time: beats -> seconds in a session whose tempo changes or whose first bar is short (Project.seconds_at)."""
    e = f.get("edit") if isinstance(f.get("edit"), dict) else {}
    for k in ("t0", "t", "start"):
        if isinstance(e.get(k), (int, float)):
            return float(e[k])
    if isinstance(f.get("t"), (int, float)):
        return float(f["t"])
    w = str(f.get("where") or "")
    m = re.search(r"\((-?\d+(?:\.\d+)?) s\)", w)
    if m:
        return float(m.group(1))
    m = re.match(r"\s*(\d+(?::\d{1,2}){1,2}(?:\.\d+)?)", w)    # a clock time ("5:42", "1:02:03.5"), not a bar
    if m:
        return _clock(m.group(1))
    m = re.match(r"\s*(?:bars?\s+)?(\d+)(?:\.(\d+))?", w)
    if m and not w.startswith("whole") and not re.match(r"\s*[\d.]+\s*k?Hz\b", w):      # "887 Hz" is a tone, not bar 887
        beats = (int(m.group(1)) - 1) * bpb + (int(m.group(2)) - 1 if m.group(2) else 0)
        return bar_time(beats) if bar_time else beats * 60.0 / tempo
    notes = f.get("flagged_notes") or []
    if notes and notes[0].get("time"):
        return _clock(notes[0]["time"])
    return None


def engine_track(name, names):
    """The session track a finding is on: its name, or the track a recording ("Vocals%L.wav") belongs to."""
    n = str(name or "")
    low = {x.lower(): x for x in names}
    if n.lower() in low:
        return low[n.lower()]
    stem = re.sub(r"%[LR]$|-[LR]$", "", Path(n).stem if Path(n).suffix else n)
    return low.get(stem.lower())


GROUP_TITLES = {
    ("vocallevel", "upper-over-melody"): "Harmony Over Lead Vocal",
    ("vocallevel", "vocal-line-jump"): "Vocal Line Level Jumps",
    ("clips", "cut"): "Comp Cut Level Jumps",
    ("smooth", "cut"): "Comp Cut Level Jumps",
    ("clips", "spike"): "Audio Spikes & Bursts",
    ("smooth", "spike"): "Audio Spikes & Bursts",
    ("clips", "click"): "Clip Edge Clicks & Fades",
    ("smooth", "click"): "Clip Edge Clicks & Fades",
    ("edges", "click"): "Clip Edge Clicks & Fades",
    ("edges", "cuts"): "Comp Edge Fades",
    ("devices", "compressor"): "Compressor Settings",
    ("devices", "unknown-level"): "Plug-in Level Notes",
    ("sidechain", None): "Sidechain Ducking",
    ("masking", None): "Frequency Masking Cuts",
    ("voices", "harmony-balance"): "Harmony Balance",
    ("deess", "sibilance"): "Sibilance & De-Essing",
    ("breaths", "breaths"): "Vocal Breaths",
    ("dehiss", None): "Noise & Hiss Floor",
    ("tune", "pitch"): "Pitch & Tuning",
    ("vocalign", "vocal-timing"): "Vocal Stack Timing",
    ("timing", "downbeat"): "Downbeat Timing",
    ("timing", "beat"): "Beat & Pocket Timing",
    ("recording", "quiet"): "Quiet Recordings",
    ("recording", "hot"): "Hot Recordings",
    ("order", "track-order"): "Track Order",
    ("name", "track-name"): "Track Naming",
    ("name", "track-name-question"): "Track Naming",
    ("mpe", "clip-start"): "MPE Expression",
    ("mpe", "glide"): "MPE Expression",
    ("effects", "bypassed"): "Bypassed Effects",
    ("effects", "vocal-fast-release"): "Vocal Compressor Release",
    ("effects", "blocklisted-plugin"): "Blocklisted Plug-ins",
    ("intent", "deliberate?"): "Automation & Mix Intent",
    ("sections", "repeat-level"): "Section Level Balance",
    ("measure", "loudness"): "Loudness & Headroom",
    ("measure", "measure"): "Loudness & Headroom",
    ("qc", "qc"): "Quality & Translation Checks",
    ("translate", "translate"): "Quality & Translation Checks",
    ("key", "key-question"): "Song Key Questions",
}


def group_info(f):
    """(group_key, group_title) so similar findings in the DAW Review are grouped cleanly."""
    tool = str(f.get("tool") or "").strip().lower()
    kind = str(f.get("kind") or "").strip().lower() or None
    title = GROUP_TITLES.get((tool, kind)) or GROUP_TITLES.get((tool, None))
    if title:
        key = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        return key, title
    t_lbl = (tool or "other").title()
    k_lbl = (kind or "check").replace("-", " ").replace("_", " ").title()
    return f"{tool or 'other'}:{kind or tool or 'check'}", f"{t_lbl} · {k_lbl}"


def can_write_vocallevel(f, names=None):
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
    if str(f.get("track") or "").strip().lower() in ("", "vocals", "mix", "(whole song)", "(vocal parts)"):
        return False
    if names:
        return engine_track(f.get("track"), names) is not None
    return True


SEPARATE_WORKFLOW_TOOLS = frozenset({"tune", "vocalign", "timing"})


def is_tune_align_finding(f):
    """True for pitch tuning & timing alignment findings, which run per track in Tune & Align rather than batch Apply All."""
    if not isinstance(f, dict):
        return False
    tool = str(f.get("tool") or "").strip().lower()
    if tool in SEPARATE_WORKFLOW_TOOLS:
        return True
    op = str(((f.get("edit") or {}) if isinstance(f.get("edit"), dict) else {}).get("op") or "").strip().lower()
    return op in ("timing", "tune")


def handling(f, ardour=True, names=None):
    """What Apply does with a finding: (kind, words)."""
    a = f.get("applies")
    if a == "answer":
        return "question", "choose which note or scale fits these bars below"
    if a == "info":
        return "info", "for your information"
    if ardour and can_write_vocallevel(f, names):
        return "written", "Apply writes this vocal ride into the new snapshot"
    if a == "manual":
        return "manual", "by hand: Apply does not change this"
    if f.get("tool") == "tune":
        return "written", "Apply writes tuned takes into the new snapshot (with the original playlist kept for A/B)"
    if a == "audio":
        return "file", "Apply makes a repaired copy of the recording beside it; put it in the session by hand"
    op = (f.get("edit") or {}).get("op")
    if op in WRITTEN:
        return "written", "Apply writes this into the new snapshot"
    return "manual", "a HypnoDAW session is written for fades, cuts, spikes, timing nudges, tuning, mixer moves, compressors, masking cuts and the MPE glide fix only: do this one by hand"


def applied_ids(log):
    """Finding ids a fix run wrote, from fix-log.md: the "- ID: ..." lines outside skipped/failed/code
    sections, plus audio-repair sections headed "### ID <file>: written to ..."."""
    out, in_run, skip_sec, in_code = set(), False, False, False
    for line in (log or "").splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if line.startswith("## fix run"):
            in_run, skip_sec = True, False
        elif line.startswith("###"):
            low = line.lower()
            skip_sec = any(k in low for k in ("skipped", "not applied", "failed", "left as performed"))
            if in_run and not skip_sec:
                m = re.match(r"^### ([\w.:-]+)\s+.*:\s+written\b", line)
                if m and m.group(1).lower() != "tune":
                    out.add(m.group(1))
        elif in_run and not skip_sec:
            m = re.match(r"- ([\w.:-]+): ", line)
            if m and m.group(1).lower() != "snapshot":
                out.add(m.group(1))
    return sorted(out)


def _carry_live_review_to_snapshot(srv, src_dir, out_session):
    """Copy live-applied.json and the review (findings, decisions, A/B tracks, scan, daw-session) to the new
    snapshot's scan folder, so after opening the snapshot the person can still move a live fix's strength or Undo
    it. findings.json's "set" and daw-session.json's "session" point at the new snapshot. Does nothing when no fix
    was applied live, or when both sessions share one scan folder. Never fails the Apply."""
    import shutil
    from hypnomix.core import atomic
    try:
        src_dir, out_session = Path(src_dir), Path(out_session)
        live_state = load_live_applied(src_dir)
        if not live_state:
            return
        dst_dir = scan_folder(srv, out_session)
        if dst_dir.resolve() == src_dir.resolve():
            return
        dst_dir.mkdir(parents=True, exist_ok=True)
        for fn in ("decisions.json", "ab_tracks.json"):
            sp = src_dir / fn
            if sp.is_file():
                shutil.copy2(sp, dst_dir / fn)
        scan_raw = atomic.load_json(src_dir / "scan.json", None, warn=False)
        if isinstance(scan_raw, dict):
            updated_scan = dict(scan_raw, scan_dir=str(dst_dir.resolve()), set=str(out_session))
            if out_session.is_file():
                updated_scan["set_mtime"] = out_session.stat().st_mtime
            atomic.write_json(dst_dir / "scan.json", updated_scan)
        save_live_applied(dst_dir, live_state)
        for fn, key in (("findings.json", "set"), ("daw-session.json", "session")):
            raw = atomic.load_json(src_dir / fn, None, warn=False)
            if isinstance(raw, dict):
                atomic.write_json(dst_dir / fn, dict(raw, **{key: str(out_session)}))
        # Copy fix-log.md AFTER writing findings.json so its mtime >= findings.json's mtime
        # (only when the source fix-log itself is current for the source scan).
        src_fl, src_fi = src_dir / "fix-log.md", src_dir / "findings.json"
        if src_fl.is_file() and (not src_fi.is_file() or src_fl.stat().st_mtime >= src_fi.stat().st_mtime):
            shutil.copyfile(src_fl, dst_dir / "fix-log.md")
    except Exception:
        pass


def live_applied_path(d):
    return Path(d) / "live-applied.json"


def load_live_applied(d):
    from hypnomix.core import atomic
    p = live_applied_path(d)
    if not p.exists():
        alt = Path(d) / "live_applied.json"
        if alt.exists():
            p = alt
    raw = atomic.load_json(p, {}, warn=False)
    return raw if isinstance(raw, dict) else {}


def save_live_applied(d, state):
    from hypnomix.core import atomic
    atomic.write_json(live_applied_path(d), state)


def live_applied_summary(state):
    out = {}
    for fid, entry in (state or {}).items():
        if isinstance(entry, dict):
            out[fid] = {
                "strength": entry.get("strength", 100),
                "summary": entry.get("summary", ""),
                "applied_at": entry.get("applied_at"),
            }
    return out


def findings(srv, d):
    from hypnomix.workflow import oversight as O
    p = srv.review_payload(d, light=True)
    tempo, bpb, names = _grid(p["source"]) if p.get("source") else (120.0, 4, [])
    bar_time = _BAR_TIMES.get(str(Path(p["source"]))) if p.get("source") else None
    from hypnomix.core import atomic
    meta = atomic.load_json(d / "daw-session.json", {}, warn=False)
    meta = meta if isinstance(meta, dict) else {}
    clip_warn = meta.get("clip_warning") or ""
    from hypnomix.app import dawintake as _IN, guided_review as GR       # GR: the words for a person
    ipref = _IN.prefs_for(d)                       # this scan's intake laid over the saved preferences (None: no intake)
    intake = _IN.read_intake(d)
    for f in p["findings"]:
        f["at_s"] = seconds_of(f, tempo, bpb, bar_time)
        f["engine_track"] = engine_track(f.get("track"), names)
        if f["at_s"] is None or not f["engine_track"]:
            _mp, _ms, _mt = _lookup_media(p.get("source"), f.get("track"), f.get("engine_track"))
            if f["at_s"] is None and _ms is not None:
                f["at_s"] = _ms
            if not f["engine_track"] and _mt:
                f["engine_track"] = _mt
        f["plain"], f["plain_fix"] = GR._plain_title(f, f["engine_track"] or str(f.get("track") or "")), GR._plain_fix(f)
        f["handling"], f["handling_text"] = handling(f, names=names)
        if is_tune_align_finding(f):
            f["separate_workflow"] = "tune_align"
            f["handling_text"] = "Pitch & timing edit — excluded from Apply All; open per track in Tune & Align"
        f["group_key"], f["group_title"] = group_info(f)
        f["scalable"] = bool(
            (f["handling"] == "written" and O.scalable(f)[0] and (f.get("edit") or {}).get("op") != "mpe-discrete")
            or (f["handling"] == "file" and (O.scalable(f)[0] or bool(f.get("run"))))
        )
        f["default_amount"] = O.default_amount(f, ipref)
        if f.get("default") == "approve" and f["id"] not in p["decisions"] and f["handling"] != "question":
            f["handling_text"] += " · on by default: Apply counts it as approved unless you skip it"
        if clip_warn and meta.get("bounce_clipped", True) and _is_true_peak_finding(f):
            f["clipped_bounce"] = True
            f["handling_text"] += " · measured on a clipped file"
    fl = d / "fix-log.md"                          # only runs after this scan count (a rescan starts afresh)
    log = fl.read_text(encoding="utf-8") if fl.exists() and fl.stat().st_mtime >= (d / "findings.json").stat().st_mtime else ""
    from hypnomix.store import taste_memory as TM
    p["taste_notes"] = TM.start_notes(p["findings"])       # a lesson in use moved where these start: said, with its undo
    p.update(tempo=tempo, bpb=bpb, mix=meta.get("mix", ""), scanned=meta.get("when"), applied=applied_ids(log),
             clip_warning=clip_warn or meta.get("silent_warning") or "",   # the page's one warning line shows either
             silent_warning=meta.get("silent_warning") or "",
             render_warnings=[str(x) for x in (meta.get("render_warnings") or []) if x],   # plug-ins that did nothing
             live_applied=live_applied_summary(load_live_applied(d)),
             scan_mode=meta.get("scan_mode") or ("mastering" if meta.get("mix") else "quick"))
    from hypnomix.app import dawrecs         # the plug-ins worth adding, each with a tick, in every scan mode
    p["recommendations"] = dawrecs.recommendations(srv, d, p.get("source") or meta.get("session") or "")
    if intake.get("answers"):
        p["intake"] = dict(answers=intake["answers"], simple=bool(intake.get("simple")), strength=intake.get("strength"),
                           notes=intake.get("notes", []))
    return p


def _env(path, t0, t1, points=320):
    """Short-term level (dBFS, RMS) of an audio file between t0 and t1 seconds, as `points` values."""
    import numpy as np
    import soundfile as sf
    info = sf.info(str(path))
    sr = info.samplerate
    a, b = max(0, int(t0 * sr)), min(info.frames, int(t1 * sr))
    if b <= a:
        return []
    step = max(1, (b - a) // points)
    if b - a > sr * 60:                     # long spans: read in blocks, keep one window per point
        out = []
        with sf.SoundFile(str(path)) as fh:
            for i in range(points):
                s = a + i * (b - a) // points
                fh.seek(s)
                y = fh.read(min(step, 4096), dtype="float32", always_2d=True)
                out.append(float(20 * np.log10(np.sqrt(np.mean(np.square(y))) + 1e-9)) if len(y) else -120.0)
        return [round(max(-90.0, v), 1) for v in out]
    y, _ = sf.read(str(path), start=a, stop=b, dtype="float32", always_2d=True)
    y = y.mean(1)
    n = len(y) // step
    y = y[: n * step].reshape(n, step)
    v = 20 * np.log10(np.sqrt(np.mean(np.square(y), axis=1)) + 1e-9)
    return [round(max(-90.0, float(x)), 1) for x in v]


_SPEC_FREQS = [round(1000.0 * (2.0 ** (k / 6.0)), 1) for k in range(-34, 26)
               if 20.0 <= 1000.0 * (2.0 ** (k / 6.0)) <= 20000.0]


def _spectrum(path, t0, t1):
    """Average 1/6-octave spectrum (20 Hz–20 kHz, dBFS) of an audio file between t0 and t1 seconds, numpy only."""
    import numpy as np
    import soundfile as sf
    info = sf.info(str(path))
    sr = info.samplerate
    a, b = max(0, int(t0 * sr)), min(info.frames, int(t1 * sr))
    if b <= a:
        return []
    n_fft = 16384
    span_n = b - a
    max_frames = 32
    frames = []
    if span_n > sr * 20:
        with sf.SoundFile(str(path)) as fh:
            for i in range(max_frames):
                s = a + int(i * max(0, span_n - n_fft) / max(1, max_frames - 1))
                fh.seek(s)
                y = fh.read(n_fft, dtype="float32", always_2d=True).mean(1)
                if len(y) < n_fft:
                    y = np.pad(y, (0, n_fft - len(y)))
                frames.append(y)
    else:
        y, _ = sf.read(str(path), start=a, stop=b, dtype="float32", always_2d=True)
        y = y.mean(1)
        if len(y) <= n_fft:
            frames.append(np.pad(y, (0, n_fft - len(y))))
        else:
            hop = max(n_fft // 2, (len(y) - n_fft) // max(1, max_frames - 1))
            for s in range(0, len(y) - n_fft + 1, hop):
                frames.append(y[s:s + n_fft])
                if len(frames) >= max_frames:
                    break
    w = np.hanning(n_fft).astype(np.float32)
    X = np.fft.rfft(np.stack(frames) * w, axis=1)
    P = np.mean(X.real ** 2 + X.imag ** 2, axis=0) * (2.0 / (float(w.sum()) ** 2))
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    half = 2.0 ** (1.0 / 12.0)
    out = []
    for fc in _SPEC_FREQS:
        lo, hi = fc / half, fc * half
        mask = (freqs >= lo) & (freqs < hi)
        if np.any(mask):
            e = float(P[mask].sum())
        else:
            idx = int(np.argmin(np.abs(freqs - fc)))
            e = float(P[idx])
        out.append(round(max(-90.0, float(10.0 * np.log10(e + 1e-12))), 1))
    return out


def _cached_spectrum(d, path, t0, t1):
    """Cache 1/6-octave spectra next to the scan (invalidated when the audio file's mtime or size changes)."""
    from hypnomix.core import atomic
    st = path.stat()
    key = f"{path.name}|{st.st_mtime_ns}|{st.st_size}|{t0:.3f}|{t1:.3f}"
    cp = Path(d) / "evidence-spectrum.json"
    cache = atomic.load_json(cp, {}, warn=False)
    cache = cache if isinstance(cache, dict) else {}
    if key in cache and isinstance(cache[key], list) and len(cache[key]) == len(_SPEC_FREQS):
        return cache[key]
    vals = _spectrum(path, t0, t1)
    if vals:
        cache[key] = vals
        try:
            atomic.write_json(cp, cache)
        except OSError:
            pass
    return vals


def _parse_hz(val, unit):
    v = float(val)
    return v * 1000.0 if unit and unit.lower().startswith("k") else v


def finding_band(f):
    """Frequency range [lo, hi] in Hz to highlight for a finding, or None when it is not frequency-specific."""
    b = f.get("band")
    if isinstance(b, (list, tuple)) and len(b) == 2 and all(isinstance(x, (int, float)) for x in b):
        return [round(max(20.0, float(b[0])), 1), round(min(20000.0, float(b[1])), 1)]
    text = " ".join(str(f.get(k) or "") for k in ("problem", "where", "fix"))
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(k)?(?:hz)?\s*(?:–|-|to)\s*(\d+(?:\.\d+)?)\s*(k)?(?:hz)?", text, re.I):
        if not (m.group(2) or m.group(4) or "hz" in m.group(0).lower()):
            continue                                # a range with no Hz in it ('Vox 2-3', bars, times): look on
        u2 = m.group(4) or ""
        u1 = m.group(2) or (u2 if float(m.group(1)) < 30 and u2 else "")
        lo, hi = _parse_hz(m.group(1), u1), _parse_hz(m.group(3), u2)
        if 20.0 <= lo < hi <= 20000.0:
            return [round(lo, 1), round(hi, 1)]
    m = re.search(r"below\s+(\d+(?:\.\d+)?)\s*(k)?hz", text, re.I)
    if m:
        hi = _parse_hz(m.group(1), m.group(2))
        if 20.0 < hi <= 20000.0:
            return [20.0, round(hi, 1)]
    eq = f.get("eq") if isinstance(f.get("eq"), dict) else {}
    if isinstance(eq.get("freq"), (int, float)) and eq["freq"] > 0:
        fc = float(eq["freq"])
        q = max(0.3, float(eq.get("q") or 1.4))
        r = (1.0 + 1.0 / (4.0 * q * q)) ** 0.5 + 1.0 / (2.0 * q)
        return [round(max(20.0, fc / r), 1), round(min(20000.0, fc * r), 1)]
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k)?hz\b", str(f.get("where") or ""), re.I)
    if m:
        fc = _parse_hz(m.group(1), m.group(2))
        if 20.0 <= fc <= 20000.0:
            return [round(max(20.0, fc / 1.414), 1), round(min(20000.0, fc * 1.414), 1)]
    tag = " ".join(str(f.get(k) or "").lower() for k in ("tool", "kind", "problem"))
    if re.search(r"de-?ess|\bess\b|sibilan|harsh", tag):
        return [4000.0, 10000.0]
    if any(w in tag for w in ("mud", "boxy", "boxiness", "lowmid")):
        return [160.0, 500.0]
    if any(w in tag for w in ("low end", "low-end", "low_end", "sub bass", "rumble", "eq-lowcut", "highpass")):
        return [20.0, 120.0]
    if any(w in tag for w in ("dehiss", "hiss")):
        return [6000.0, 20000.0]
    return None


def evidence(srv, d, fid):
    p = findings(srv, d)
    f = next((x for x in p["findings"] if x["id"] == fid), None)
    if f is None:
        raise ValueError(f"unknown id: {fid}")
    src = None
    run = f.get("run") or []
    if len(run) > 1 and Path(str(run[1])).is_file():
        src = Path(run[1])
    elif f.get("input") and Path(f["input"]).is_file():
        src = Path(f["input"])
    elif f.get("track") not in (None, "", "mix"):
        r = d / "raw" / "renders" / f"{srv.safe(f['engine_track'] or f['track'])}.wav"
        src = r if r.exists() else None
        if src is None:
            _mp, _, _ = _lookup_media(p.get("source"), f.get("track"), f.get("engine_track"))
            if _mp is not None and _mp.is_file():
                src = _mp
    mix = Path(p["mix"]) if p.get("mix") and Path(p["mix"]).exists() else None
    import soundfile as sf
    ref = src or mix
    if ref is None:
        return dict(id=fid, curves=[], spectrum=None, band=finding_band(f), note="no audio to show for this finding")
    dur = sf.info(str(ref)).duration
    at = f.get("at_s")
    e = f.get("edit") or {}
    if at is None or at >= dur:
        t0, t1, span = 0.0, dur, None
        st0, st1 = 0.0, dur
    else:
        end = float(e["t1"]) if isinstance(e.get("t1"), (int, float)) else at
        t0, t1, span = max(0.0, at - 3.0), min(dur, end + 3.0), [at, end]
        st0, st1 = (at, min(dur, end)) if end > at + 0.05 else (max(0.0, at - 2.0), min(dur, at + 2.0))
    curves, spec_curves = [], []
    if src:
        lbl = f.get("engine_track") or src.stem
        curves.append(dict(label=lbl, values=_env(src, t0, t1)))
        spec_curves.append(dict(label=lbl, values=_cached_spectrum(d, src, st0, st1)))
    if mix:
        curves.append(dict(label="mix", values=_env(mix, t0, t1)))
        spec_curves.append(dict(label="mix", values=_cached_spectrum(d, mix, st0, st1)))
    spectrum = dict(freqs=_SPEC_FREQS, t0=round(st0, 3), t1=round(st1, 3), curves=spec_curves) if spec_curves else None
    return dict(id=fid, t0=round(t0, 3), t1=round(t1, 3), span=span, curves=curves,
                spectrum=spectrum, band=finding_band(f),
                source=str(src or mix), note="short-term level (RMS, dBFS)")


# ---------------------------------------------------------------- routes
PRISTINE_NOTE = "ab-original.json"


def ensure_pristine(srv, d):
    """Keep a copy of the session file as it is BEFORE the first live fix or plug-in add of this review, in the scan
    folder (a unique name; the person's own files are never touched). Apply All's A | B twins are copied from it.
    Taken once: later live fixes find it already there."""
    import shutil
    from hypnomix.core import atomic
    try:
        d = Path(d)
        meta = atomic.load_json(d / "findings.json", {}, warn=False) or {}
        source = Path(str(meta.get("set") or ""))
        if source.suffix.lower() != ".ardour" or not source.is_file():
            return None
        note = atomic.load_json(d / PRISTINE_NOTE, {}, warn=False) or {}
        if note.get("source") == str(source) and Path(str(note.get("copy") or "")).is_file():
            return Path(note["copy"])
        dst = d / f"ab-original-{time.time_ns()}.ardour"
        shutil.copyfile(source, dst)
        atomic.write_json(d / PRISTINE_NOTE, {"source": str(source), "copy": str(dst)})
        return dst
    except Exception:
        return None


def pristine_for(d, source):
    """The saved pre-fix copy of `source` for this scan folder, or None."""
    from hypnomix.core import atomic
    try:
        note = atomic.load_json(Path(d) / PRISTINE_NOTE, {}, warn=False) or {}
        c = Path(str(note.get("copy") or ""))
        if note.get("source") == str(source) and c.is_file():
            return c
    except Exception:
        pass
    return None


def clear_pristine(d):
    from hypnomix.core import atomic
    try:
        note = atomic.load_json(Path(d) / PRISTINE_NOTE, {}, warn=False) or {}
        if note.get("copy"):
            Path(str(note["copy"])).unlink(missing_ok=True)
        (Path(d) / PRISTINE_NOTE).unlink(missing_ok=True)
    except Exception:
        pass


def ab_twin_step(srv, source, out, d=None):
    """A job step: add the A twins (the original tracks, muted) to the snapshot Apply All wrote, for the Arrange A | B switch.
    The original side is the pre-fix copy taken before the first live fix or plug-in add, when there is one: by now
    `source` may have been saved with the live fixes in it."""
    def _go():
        from hypnomix.project import ardour_ab as AB
        if not Path(out).is_file():
            return
        orig = (pristine_for(d, source) if d is not None else None) or source
        pairs = AB.add_ab_twins(orig, out)
        if d is not None:
            clear_pristine(d)
        srv.JOB["log"].append(f"A/B: {len(pairs)} track(s) can be switched between your original and the fixed version in Arrange"
                              if pairs else "A/B: no track changed, so nothing to switch")
    return ("Adding the original tracks for A/B", _go, False)


def handle_get(srv, path, q):
    if path == "/api/dawreview/intake":            # the intake's pre-filled answers (this song's, else the remembered ones)
        from hypnomix.app import dawintake as IN
        try:
            session, _dirty = open_session()
        except RuntimeError:
            session = None
        guess, why = IN.guess_genre(session) if session else ("", "")
        a = IN.prefilled(session, guess) if session else IN.remembered()
        return 200, dict(answers=a, suggest=IN.genre_suggestion(q.get("genre") or a.get("genre") or guess), genre_guess=guess, genre_why=why, genres=IN.GENRES, taste=IN.taste_view(),
                         session=session.name if session else "")
    if path == "/api/dawreview/taste":
        from hypnomix.app import dawintake as IN
        return 200, IN.taste_view()
    if path == "/api/dawreview/state":
        try:
            session, dirty = open_session()
        except RuntimeError as e:
            return 200, dict(connected=False, error=str(e))
        d = scan_folder(srv, session)
        has = (d / "findings.json").exists()
        ab_of = ""
        if not has:                                   # the A/B snapshot of a scanned session: review that scan
            o = ab_original(srv, session)
            if o is not None:
                d, has, ab_of = o, True, str(session)
        live_map = live_applied_summary(load_live_applied(d)) if has else {}
        ab_tracks = {}
        if has:
            from hypnomix.core import atomic as _at
            ab_raw = _at.load_json(d / "ab_tracks.json", {}, warn=False) or {}
            if isinstance(ab_raw.get("tracks"), dict):
                ab_tracks = ab_raw["tracks"]
        return 200, dict(connected=True, session=str(session), dirty=dirty, dir=str(d) if has else "",
                         scanned=has, out=out_for(session).name, ab_session=ab_of, live_applied=live_map,
                         ab_tracks=ab_tracks)
    if path == "/api/dawreview/findings":
        return 200, findings(srv, srv.scan_dir(srv.need(q, "dir")))
    if path == "/api/dawreview/evidence":
        return 200, evidence(srv, srv.scan_dir(srv.need(q, "dir")), srv.need(q, "id"))
    if path == "/api/dawreview/abstate":
        return 200, ab_state(srv.scan_dir(srv.need(q, "dir")))
    if path == "/api/dawreview/ab-pairs":
        return 200, ab_pairs(srv.need(q, "path"))
    return None


def ab_pairs(session_path):
    """The A | B pairs of an open snapshot ({"pairs": [{b_id, b_name, a_id, a_name}]}; empty when it has none)."""
    from hypnomix.core import atomic
    from hypnomix.project import ardour_ab as AB
    p = Path(str(session_path))
    if p.suffix.lower() != ".ardour":
        return {"pairs": []}
    data = atomic.load_json(AB.pairs_path(p), {}, warn=False) or {}
    pairs = [x for x in (data.get("pairs") or []) if isinstance(x, dict) and x.get("b_name") and x.get("a_name")]
    return {"pairs": pairs}


def ab_original(srv, session):
    """The scan folder whose A/B snapshot this session is ("Song (A-B).ardour" -> the scan of "Song"), or None."""
    m = re.match(r"(.*) \(A-B\)(?: \d+)?$", Path(session).stem)
    if not m:
        return None
    d = scan_folder(srv, Path(session).with_name(m.group(1) + ".ardour"))
    from hypnomix.workflow import abset_ardour as AA
    spec = AA.load(d, session) if (d / "findings.json").exists() else None
    return d if spec else None


def ab_state(d):
    """The scan's A/B session for HypnoDAW (ab_ardour.json), and whether the engine has it open."""
    from hypnomix.workflow import abset_ardour as AA
    spec = AA.load(d)
    if not spec:
        return dict(built=False)
    try:
        cur, _ = open_session()
        mine = AA.load(d, cur)                     # an earlier (numbered) build open in the engine: that one's switches
        if mine:
            spec = mine
        is_open = Path(cur).resolve() == Path(spec["session"]).resolve()
    except (RuntimeError, OSError, KeyError):
        is_open = False
    blind = {}
    try:
        from hypnomix.core import atomic
        blind = atomic.load_json(Path(d) / "blind.json", {}, warn=False) or {}
    except Exception:
        pass
    return dict(built=True, open=is_open, session=spec.get("session"), original=spec.get("original"),
                exists=Path(spec.get("session") or "").exists(), items=spec.get("items", {}),
                level_match=spec.get("level_match", ""), blind={k: v for k, v in blind.items() if isinstance(v, list)})


DECIDE = ("approve", "skip", "change", "clear")


def _is_abc_candidate(f):
    """True for scale/chord questions or vocal/harmony tuning findings where Dry + 2 note options can be auditioned."""
    if not isinstance(f, dict):
        return False
    if f.get("applies") == "answer" or f.get("kind") == "key-question":
        return True
    if str(f.get("tool") or "").lower() == "tune":
        return True
    return False


def _abc_labels(f):
    """Return (label_b, label_c, semitone_b, semitone_c) for an A/B/C audition."""
    notes = [str(x).strip() for x in (f.get("notes") or []) if str(x).strip()]
    if len(notes) >= 2:
        return f"B · {notes[0]}", f"C · {notes[1]}", -1.0, 1.0
    m = re.search(r"\b([A-G][#b]?)\s+vs\.?\s+([A-G][#b]?)\b", f"{f.get('problem', '')} {f.get('fix', '')}", re.I)
    if m:
        return f"B · {m.group(1)}", f"C · {m.group(2)}", -1.0, 1.0
    return "B · Lower note (-1 st)", "C · Upper note (+1 st)", -1.0, 1.0


def _first_bar_sec(f, tempo, bpb, bar_time=None):
    """Start time in seconds for a key-question's first bar range (e.g. '17-24'), else at_s or 0.0. bar_time: see seconds_of."""
    bars = f.get("bars") or []
    if bars:
        m = re.match(r"^\s*(\d+)", str(bars[0]))
        if m:
            bar1 = max(1, int(m.group(1)))
            beats = (bar1 - 1) * float(bpb or 4)
            return max(0.0, bar_time(beats)) if bar_time else beats * 60.0 / float(tempo or 120.0)
    if isinstance(f.get("at_s"), (int, float)):
        return max(0.0, float(f["at_s"]))
    return 0.0


def _pitch_shift_array(y, sr, semitones):
    """Shift stereo/mono float32 audio by `semitones` without changing duration (librosa phase vocoder fallback)."""
    import numpy as np
    if abs(semitones) < 1e-4:
        return y.copy()
    try:
        import librosa
        if y.ndim == 2:
            cols = [librosa.effects.pitch_shift(y[:, ch].astype(np.float32), sr=sr, n_steps=float(semitones)) for ch in range(y.shape[1])]
            n = min(len(y), min(len(c) for c in cols))
            return np.stack([c[:n] for c in cols], axis=1).astype(np.float32)
        out = librosa.effects.pitch_shift(y.astype(np.float32), sr=sr, n_steps=float(semitones))
        return out[:len(y)].astype(np.float32)
    except Exception:
        # Lightweight fallback: resample-based shift + trim/pad so preview never fails
        from scipy.signal import resample
        ratio = 2.0 ** (float(semitones) / 12.0)
        n = y.shape[0]
        m = max(16, int(round(n / ratio)))
        shifted = resample(y, m, axis=0).astype(np.float32)
        if m >= n:
            return shifted[:n]
        pad = np.zeros((n - m,) + y.shape[1:], dtype=np.float32)
        return np.concatenate([shifted, pad], axis=0)


def _build_abc_preview(srv, d, fid):
    """Build level-matched A (Dry), B (Note 1), C (Note 2) preview WAVs for a scale/chord or vocal tuning finding."""
    import numpy as np
    import soundfile as sf
    from hypnomix.core import atomic

    p = findings(srv, d)
    f = next((x for x in p["findings"] if x["id"] == fid), None)
    if f is None:
        raise RuntimeError(f"unknown finding id: {fid}")

    # Pick the best vocal / track audio file for this finding
    src = None
    run = f.get("run") or []
    if len(run) > 1 and Path(str(run[1])).is_file():
        src = Path(run[1])
    elif f.get("input") and Path(f["input"]).is_file():
        src = Path(f["input"])
    if src is None and f.get("track") not in (None, "", "mix", "(whole song)", "(vocal parts)"):
        r = d / "raw" / "renders" / f"{srv.safe(f.get('engine_track') or f.get('track'))}.wav"
        if r.is_file():
            src = r
        else:
            mp, _, _ = _lookup_media(p.get("source"), f.get("track"), f.get("engine_track"))
            if mp is not None and mp.is_file():
                src = mp
    if src is None:
        # For whole-song key questions, prefer a vocal/harmony render if present, else mix, else first track audio
        renders_dir = d / "raw" / "renders"
        if renders_dir.is_dir():
            wavs = sorted(renders_dir.glob("*.wav"))
            voc = next((w for w in wavs if re.search(r"voc|vox|lead|harm|sing|backing", w.stem, re.I)), None)
            src = voc or (wavs[0] if wavs else None)
    if src is None and p.get("mix") and Path(p["mix"]).is_file():
        src = Path(p["mix"])
    if src is None:
        by_track, by_file = _session_media_index(p.get("source"))
        for k, (ap, _, _) in by_track.items():
            if re.search(r"voc|vox|lead|harm|sing", k, re.I) and ap.is_file():
                src = ap
                break
        if src is None and by_track:
            src = next((ap for ap, _, _ in by_track.values() if ap.is_file()), None)
        if src is None and by_file:
            src = next((ap for ap, _, _ in by_file.values() if ap.is_file()), None)
    if src is None or not src.is_file():
        raise RuntimeError("no audio found in this session to build an A/B/C preview")

    info = sf.info(str(src))
    sr = info.samplerate
    dur = float(info.duration)
    t_center = _first_bar_sec(f, p.get("tempo"), p.get("bpb"),
                              _BAR_TIMES.get(str(Path(p["source"]))) if p.get("source") else None)
    t0 = max(0.0, min(max(0.0, dur - 8.0), t_center))
    t1 = min(dur, t0 + 8.0)
    if t1 - t0 < 1.0:
        t0, t1 = 0.0, min(dur, 8.0)

    s0, s1 = int(round(t0 * sr)), int(round(t1 * sr))
    with sf.SoundFile(str(src)) as fh:
        fh.seek(s0)
        dry = fh.read(max(1, s1 - s0), dtype="float32", always_2d=True)

    # Gentle 20 ms edge fades so loops/playback never click
    fade = min(int(0.02 * sr), dry.shape[0] // 4)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)[:, None]
        dry[:fade] *= ramp
        dry[-fade:] *= ramp[::-1]

    lbl_b, lbl_c, st_b, st_c = _abc_labels(f)
    wet_b = _pitch_shift_array(dry, sr, st_b)
    wet_c = _pitch_shift_array(dry, sr, st_c)

    # Match RMS loudness of B and C to A (dry) so comparison is fair
    rms_a = float(np.sqrt(np.mean(dry ** 2)) + 1e-9)
    for arr in (wet_b, wet_c):
        rms_x = float(np.sqrt(np.mean(arr ** 2)) + 1e-9)
        if rms_x > 1e-6:
            arr *= min(2.0, rms_a / rms_x)
        np.clip(arr, -0.99, 0.99, out=arr)

    ab_dir = d / "ab"
    ab_dir.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r'[\\/:*?"<>|]', "-", str(fid))
    fa = f"{safe_id} A (dry).wav"
    fb = f"{safe_id} B (opt1).wav"
    fc = f"{safe_id} C (opt2).wav"
    sf.write(ab_dir / fa, dry, sr, subtype="PCM_24")
    sf.write(ab_dir / fb, wet_b, sr, subtype="PCM_24")
    sf.write(ab_dir / fc, wet_c, sr, subtype="PCM_24")

    idx_path = ab_dir / "ab.json"
    idx = atomic.load_json(idx_path, {}, warn=False) or {}
    idx[fid] = dict(
        a=fa, b=fb, c=fc,
        label_a="A · Dry", label_b=lbl_b, label_c=lbl_c,
        seconds=round(dry.shape[0] / float(sr), 1),
        matched_db=0.0,
        abc=True,
        note=f"{src.name} ({t0:.1f}–{t1:.1f} s)",
    )
    atomic.write_json(idx_path, idx)
    srv.JOB["log"].append(f"built A/B/C preview for {fid}: A · Dry / {lbl_b} / {lbl_c} ({idx[fid]['seconds']} s)")


def handle_post(srv, path, body):
    """The POST routes (the server has checked the page's token); every field is checked before anything is done."""
    from hypnomix.app import taste_signals as SIG
    if path.startswith("/api/dawreview/taste/"):
        from hypnomix.app import dawintake as IN
        try:
            if path == "/api/dawreview/taste/train":
                return 200, IN.start_training(srv, body.get("files"))
            if path == "/api/dawreview/taste/keep":
                view = IN.set_kept(body.get("kept"))
                SIG.kept_traits(body.get("kept"), view)
                return 200, view
            if path == "/api/dawreview/taste/forget":
                IN.forget_taste()
                return 200, IN.taste_view()
        except RuntimeError as e:                    # a job is already running
            return 409, {"error": str(e)}
        except ValueError as e:
            return 400, {"error": str(e)}
    if path == "/api/dawreview/scan":
        try:
            only = body.get("only")
            if only is not None and not isinstance(only, list):
                raise ValueError("only must be a list of scan groups")
            options = body.get("options")
            if options is not None and not isinstance(options, dict):
                raise ValueError("options must be an object")
            scan_mode = body.get("scan_mode")
            if scan_mode is not None and not isinstance(scan_mode, str):
                raise ValueError("scan_mode must be a string")
            intake = None
            if body.get("intake") is not None:
                from hypnomix.app import dawintake as IN
                if not isinstance(body["intake"], dict):
                    raise ValueError("intake must be an object")
                simple = body["intake"].get("simple") is True
                answers = IN.resolve(body["intake"].get("answers") or {}, simple)
                intake = dict(answers=answers, simple=simple)
                if scan_mode is None and answers["scan_type"] in IN.SCAN_TYPES:
                    scan_mode = answers["scan_type"]
            r = start_scan(srv, body.get("save") is True, only=only, options=options, scan_mode=scan_mode, intake=intake)
            try:                                         # a new scan is a new "original" for A | B
                clear_pristine(scan_folder(srv, open_session()[0]))
            except Exception:
                pass
            if intake is not None:                       # remembered only once the scan has really started
                IN.save(r["session"], intake["answers"], intake["simple"])
            return 200, r
        except Unsaved:
            return 409, {"error": "unsaved", "dirty": True}
    if path == "/api/dawreview/recs_save":                 # the ticks the person cleared (kept per scan folder)
        from hypnomix.app import dawrecs
        d = srv.scan_dir(srv.need(body, "dir"))
        items = body.get("unchecked")
        if not isinstance(items, list):
            raise ValueError("unchecked must be a list of {track, id}")
        ticked = body.get("ticked")
        return 200, {"ok": True, "unchecked": dawrecs.save_unchecked(d, items, ticked if isinstance(ticked, list) else None)}
    if path == "/api/dawreview/recs_apply":                 # add the ticked plug-ins to the open session
        from hypnomix.app import dawrecs
        return 200, dawrecs.apply(srv, body)
    if path == "/api/dawreview/recs_undo":
        from hypnomix.app import dawrecs
        return 200, dawrecs.undo(srv, body)
    if path == "/api/dawreview/decide":
        from hypnomix.workflow import review as R
        from hypnomix.workflow import oversight as O
        d = srv.scan_dir(srv.need(body, "dir"))
        fid, decision = srv.need(body, "id", "decision")
        if decision not in DECIDE:
            raise ValueError(f"decision must be one of {', '.join(DECIDE)}")
        note = body.get("note", "")
        if not isinstance(note, str):
            raise ValueError("note must be text")
        by = body.get("by") or None
        if by is not None and not isinstance(by, str):
            raise ValueError("by must be text")
        amt = body.get("amount")
        amt = None if amt in (None, "") else srv.whole(amt, "amount", 0, 100)
        srv.decisions_ok(d)
        from hypnomix.core import atomic
        with srv.DEC_LOCK, atomic.decisions_lock(d):         # the same lock as `fix --decide` and the review page
            data, dec, _ = R.load(d)
            f = next((x for x in data["findings"] if x["id"] == fid), None)
            if f is None:
                raise ValueError(f"unknown id: {fid}")
            if decision == "clear":
                if dec.pop(fid, None) is not None:
                    O.save_decisions(d, dec)                # through core/atomic.py, the last good copy kept
                return 200, {}
            names = _grid(data.get("set"))[2] if data.get("set") else None
            h_kind, h_text = handling(f, names=names)
            # a question is approved only with its answer (the chosen note or scale) in the note
            if decision == "approve" and (h_kind in ("blocked", "info") or (h_kind == "question" and not note.strip())):
                raise ValueError(h_text)
        done = srv.record_one(d, fid, decision, note[:2000], amount=amt, by=by, via="DAW view")
        SIG.decided(d, fid, decision, note, amt)
        return 200, done
    if path == "/api/dawreview/decide_batch":
        from hypnomix.workflow import review as R
        from hypnomix.workflow import oversight as O
        from hypnomix.core import atomic
        d = srv.scan_dir(srv.need(body, "dir"))
        by = body.get("by") or None
        if by is not None and not isinstance(by, str):
            raise ValueError("by must be text")
        ops = []
        if "items" in body and body["items"] is not None:
            items_in = body["items"]
            if not isinstance(items_in, list) or not (1 <= len(items_in) <= 5000):
                raise ValueError("items must be a list of 1 to 5000 items")
            top_note = body.get("note", "")
            if not isinstance(top_note, str):
                raise ValueError("note must be text")
            for it in items_in:
                if not isinstance(it, dict):
                    raise ValueError("each item must be an object")
                fid, dec_v = it.get("id"), it.get("decision")
                if not isinstance(fid, str) or not fid:
                    raise ValueError("each item id must be text")
                if dec_v not in DECIDE:
                    raise ValueError(f"decision must be one of {', '.join(DECIDE)}")
                note = it.get("note", top_note)
                if not isinstance(note, str):
                    raise ValueError("note must be text")
                amt = it.get("amount")
                amt = None if amt in (None, "") else srv.whole(amt, "amount", 0, 100)
                ops.append((fid, dec_v, note, amt))
        else:
            ids_in = body.get("ids")
            if not isinstance(ids_in, list) or not (1 <= len(ids_in) <= 5000) or not all(isinstance(i, str) and i for i in ids_in):
                raise ValueError("ids must be a list of 1 to 5000 finding ids")
            dec_v = srv.need(body, "decision")
            if dec_v not in DECIDE:
                raise ValueError(f"decision must be one of {', '.join(DECIDE)}")
            note = body.get("note", "")
            if not isinstance(note, str):
                raise ValueError("note must be text")
            amt = body.get("amount")
            amt = None if amt in (None, "") else srv.whole(amt, "amount", 0, 100)
            for fid in dict.fromkeys(ids_in):
                ops.append((fid, dec_v, note, amt))
        srv.decisions_ok(d)
        updated_ids, skipped_ids = [], []
        changed = False
        with srv.DEC_LOCK, atomic.decisions_lock(d):
            data, dec, _ = R.load(d)
            names = _grid(data.get("set"))[2] if data.get("set") else None
            by_id = {x["id"]: x for x in data["findings"]}
            for fid, _, _, _ in ops:
                if fid not in by_id:
                    raise ValueError(f"unknown id: {fid}")
            heard = srv.heard_of(d) if hasattr(srv, "heard_of") else {}
            for fid, dec_v, note, amt in ops:
                f = by_id[fid]
                if dec_v == "clear":
                    if dec.pop(fid, None) is not None:
                        changed = True
                    updated_ids.append(fid)
                    continue
                hk_b = handling(f, names=names)[0]
                if dec_v == "approve" and (hk_b in ("blocked", "info") or (hk_b == "question" and not note.strip())):
                    skipped_ids.append(fid)
                    continue
                old = dec.get(fid) if isinstance(dec.get(fid), dict) else {}
                e = O.entry(dec_v, note[:2000], amount=amt, by=by, via="DAW group")
                if old.get("conflicts"):
                    e["conflicts"] = old["conflicts"]
                h = heard.get(fid) or old.get("heard")
                if h:
                    e["heard"] = h
                dec[fid] = e
                updated_ids.append(fid)
                changed = True
            if changed:
                O.save_decisions(d, dec)
        updated_ids = list(dict.fromkeys(updated_ids))
        skipped_ids = list(dict.fromkeys(skipped_ids))
        for how in dict.fromkeys(op[1:] for op in ops):
            SIG.decided(d, [op[0] for op in ops if op[1:] == how and op[0] in updated_ids], *how)
        return 200, {"updated": updated_ids, "skipped_ids": skipped_ids,
                     "entries": {i: dec[i] for i in updated_ids if i in dec}}
    if path == "/api/dawreview/apply":
        from hypnomix.core import atomic
        from hypnomix.workflow import oversight as O
        d = srv.scan_dir(srv.need(body, "dir"))
        f_json = d / "findings.json"
        meta = atomic.load_json(f_json, {}, warn=False) or {}
        source = Path(str(meta.get("set") or ""))
        if source.suffix.lower() != ".ardour":
            raise ValueError("this scan is not of a HypnoDAW session")
        out = out_for(source)
        scan_meta = atomic.load_json(d / "scan.json", {}, warn=False) or {}
        scan_mtime = scan_meta.get("set_mtime")
        stale_ok = bool(body.get("stale_ok"))
        if not stale_ok and source.is_file():
            if f_json.is_file() and source.stat().st_mtime > f_json.stat().st_mtime + 0.05:
                stale_ok = True
            elif isinstance(scan_mtime, (int, float)) and abs(source.stat().st_mtime - float(scan_mtime)) > 1.0:
                stale_ok = True

        if "strength" in body and body.get("strength") not in (None, ""):
            explicit_pct, _ = _normalize_strength(body.get("strength"))
            amt_val = int(round(explicit_pct))
            srv.decisions_ok(d)
            with srv.DEC_LOCK, atomic.decisions_lock(d):
                dec_s = O.load_decisions(d)
                changed_s = False
                for f in (meta.get("findings") or []):
                    fid = str(f.get("id") or "")
                    if not fid or not O.scalable(f)[0]:
                        continue
                    cur_d = dec_s.get(fid) if isinstance(dec_s.get(fid), dict) else None
                    if cur_d and cur_d.get("decision") == "approve":
                        if cur_d.get("amount") != amt_val:
                            cur_d["amount"] = amt_val
                            changed_s = True
                    elif cur_d is None and f.get("default") == "approve" and f.get("applies") not in ("info", "answer"):
                        dec_s[fid] = O.entry("approve", "", amount=amt_val, via="DAW strength")
                        changed_s = True
                if changed_s:
                    O.save_decisions(d, dec_s)

        include_tune_align = bool(body.get("include_tune_align"))
        fl_path, fi_path = d / "fix-log.md", d / "findings.json"
        already_applied = set()
        if fl_path.is_file() and (not fi_path.is_file() or fl_path.stat().st_mtime >= fi_path.stat().st_mtime):
            already_applied = set(applied_ids(fl_path.read_text(encoding="utf-8", errors="replace")))
        live_state = load_live_applied(d)
        if live_state:
            dec = O.load_decisions(d)
            names = _grid(source)[2] if source.is_file() else None
            live_ids = {str(k) for k in live_state.keys()}
            remaining_ids, approved_live_ids = [], []
            for f in (meta.get("findings") or []):
                fid = str(f.get("id") or "")
                if not fid:
                    continue
                if not include_tune_align and is_tune_align_finding(f):
                    continue
                d_val = O.decision_of(dec, fid)
                is_app = d_val == "approve" or (
                    d_val not in ("skip", "change")
                    and f.get("default") == "approve"
                    and f.get("applies") not in ("info", "answer")
                )
                if not is_app:
                    continue
                hk = handling(f, names=names)[0]
                if hk in ("written", "file"):
                    if fid in live_ids:
                        approved_live_ids.append(fid)
                    elif fid not in already_applied:
                        remaining_ids.append(fid)

            if approved_live_ids or not remaining_ids:
                def _flush_live_session():
                    eng = _engine()
                    if eng and eng.connected():
                        try:
                            cur_s, cur_dirty = open_session(eng)
                            if cur_dirty and cur_s.resolve() == source.resolve():
                                _tool(eng, "session_save", {}, timeout=60)
                                srv.JOB["log"].append(f"saved {source.name} before writing snapshot")
                        except Exception:
                            pass

                def _write_live_snapshot():
                    import xml.etree.ElementTree as ET
                    _flush_live_session()
                    if not source.is_file():
                        raise RuntimeError(f"session file not found: {source.name}")
                    wrote_ok = False
                    try:
                        from hypnomix import project as PJ
                        from hypnomix.project import ardour_edit as AE
                        p = PJ.load(source)
                        AE.save(p, out)
                        errs = AE.check(source, out)
                        if errs:
                            out.unlink(missing_ok=True)
                            raise RuntimeError("; ".join(errs))
                        wrote_ok = True
                    except Exception:
                        if not wrote_ok:
                            tree = ET.parse(source)
                            tree.getroot().set("name", out.stem)
                            tmp = out.with_name(f".{out.name}.{time.time_ns()}.tmp")
                            try:
                                tree.write(tmp, encoding="UTF-8", xml_declaration=True)
                                tmp.replace(out)
                            except BaseException:
                                tmp.unlink(missing_ok=True)
                                raise
                    done_ids = approved_live_ids or sorted(live_ids)
                    fl = d / "fix-log.md"
                    log_entry = [
                        f"\n## fix run {time.strftime('%Y-%m-%d %H:%M')}",
                        "",
                        "approved: " + ", ".join(done_ids),
                        "",
                    ] + [f"- {fid}: live-applied fix saved into snapshot {out.name}" for fid in done_ids] + [""]
                    prev_log = fl.read_text(encoding="utf-8") if fl.exists() else ""
                    atomic.write_text(fl, prev_log + "\n".join(log_entry))
                    _carry_live_review_to_snapshot(srv, d, out)
                    srv.JOB["log"].append(f"check      structure OK; wrote {out.name} ({len(done_ids)} live fix(es) saved)")

                if remaining_ids:
                    argv = ["fix", str(d), "--approve", ",".join(remaining_ids), "--out", str(out)]
                    if stale_ok:
                        argv.append("--stale-ok")

                    def _ensure_snapshot_written():
                        if not out.is_file():
                            _write_live_snapshot()
                        else:
                            _carry_live_review_to_snapshot(srv, d, out)

                    if approved_live_ids:
                        _flush_live_session()
                    # When live fixes are also being saved, step 1 stays optional so a partial-failure
                    # exit code (e.g. 1 skipped tune take after wiring 26 repaired recordings) still runs
                    # _ensure_snapshot_written to carry live-applied review state into the new snapshot.
                    steps = [("Writing a new snapshot", argv, not approved_live_ids)]
                    if approved_live_ids:
                        steps.append(("Finalizing snapshot", _ensure_snapshot_written, True))
                    steps.append(ab_twin_step(srv, source, out, d))
                    srv.run_job("fix", f"Applying approved fixes: {source.name}", steps, d, [source.parent])
                    return 200, {"job": srv.JOB["id"], "out": str(out)}

                srv.run_job("fix", f"Applying approved fixes: {source.name}",
                            [("Writing a new snapshot", _write_live_snapshot, True), ab_twin_step(srv, source, out, d)], d, [source.parent])
                return 200, {"job": srv.JOB["id"], "out": str(out)}

        if not include_tune_align or already_applied:
            dec = O.load_decisions(d)
            names = _grid(source)[2] if source.is_file() else None
            mix_ids, skipped_ta, skipped_applied = [], [], []
            for f in (meta.get("findings") or []):
                fid = str(f.get("id") or "")
                if not fid:
                    continue
                d_val = O.decision_of(dec, fid)
                is_app = d_val == "approve" or (
                    d_val not in ("skip", "change")
                    and f.get("default") == "approve"
                    and f.get("applies") not in ("info", "answer")
                )
                if not is_app:
                    continue
                if not include_tune_align and is_tune_align_finding(f):
                    skipped_ta.append(fid)
                    continue
                if fid in already_applied:
                    skipped_applied.append(fid)
                    continue
                if handling(f, names=names)[0] in ("written", "file"):
                    mix_ids.append(fid)
            if skipped_ta or skipped_applied:
                if not mix_ids:
                    if skipped_ta and not skipped_applied:
                        raise ValueError("Pitch & timing fixes run per track in Tune & Align — open the track in Tune & Align instead of Apply All")
                    raise ValueError("All approved fixes are already applied in the current snapshot.")
                argv = ["fix", str(d), "--approve", ",".join(mix_ids), "--out", str(out)]
            else:
                argv = ["fix", str(d), "--approved", "--out", str(out)]
        else:
            argv = ["fix", str(d), "--approved", "--out", str(out)]
        if stale_ok:
            argv.append("--stale-ok")
        srv.run_job("fix", f"Applying approved fixes: {source.name}", [("Writing a new snapshot", argv, True), ab_twin_step(srv, source, out, d)], d, [source.parent])
        return 200, {"job": srv.JOB["id"], "out": str(out)}
    if path == "/api/dawreview/track_ab":
        from hypnomix.core import atomic as _at
        d = srv.scan_dir(srv.need(body, "dir"))
        track_name = srv.need(body, "track")
        side = str(body.get("side") or "A").upper()
        if side not in ("A", "B"):
            raise ValueError("side must be 'A' or 'B'")
        ab_raw = _at.load_json(d / "ab_tracks.json", {}, warn=False) or {}
        info = (ab_raw.get("tracks") or {}).get(track_name)
        if not info:
            raise ValueError(f"no in-session backup playlist recorded for track '{track_name}'")
        pl_name = info["before_name"] if side == "A" else info["after_name"]
        engine = _engine()
        rows = _tool(engine, "tracks_list", {"includeHidden": True}, timeout=15) or {}
        tid = next((str(t["id"]) for t in (rows.get("tracks") or []) if t.get("name") == track_name), None)
        if tid is None:
            raise ValueError(f"the open song has no track named '{track_name}'")
        _tool(engine, "ab_use_playlist", {"track_id": tid, "playlist_name": pl_name}, timeout=15)
        return 200, dict(ok=True, track=track_name, side=side, playlist=pl_name)
    if path == "/api/dawreview/ab":
        d = srv.scan_dir(srv.need(body, "dir"))
        fid = srv.need(body, "id")
        if not re.fullmatch(r"[\w.:-]{1,200}", fid):
            raise ValueError("id is not a finding id")
        p = findings(srv, d)
        f = next((x for x in p["findings"] if x["id"] == fid), None)
        if _is_abc_candidate(f):
            srv.run_job("abset", f"A/B/C: {fid}", [("Building A / B / C audition (dry + both notes)", lambda: _build_abc_preview(srv, d, fid), True)], d)
        else:
            srv.run_job("abset", f"A/B: {fid}", [("Building the before / after pair", ["ab", str(d), "--ids", fid], True)], d)
        return 200, {"job": srv.JOB["id"]}
    if path == "/api/dawreview/abset":
        from hypnomix.core import atomic
        d = srv.scan_dir(srv.need(body, "dir"))
        meta = atomic.load_json(d / "findings.json", {}, warn=False) or {}
        source = Path(str(meta.get("set") or ""))
        if source.suffix.lower() != ".ardour":
            raise ValueError("this scan is not of a HypnoDAW session")
        out = ab_out_for(source)
        srv.run_job("abset", f"A/B session: {source.name}",
                    [("Building the A/B snapshot (every proposed fix as a B)", ["abset", str(d), "--out", str(out)], True)],
                    d, [source.parent])
        return 200, {"job": srv.JOB["id"], "out": str(out)}
    if path == "/api/dawreview/blind":
        from hypnomix.workflow import abset_ardour as AA
        d = srv.scan_dir(srv.need(body, "dir"))
        fid, picked, was = srv.need(body, "id", "picked", "was")
        if not all(isinstance(v, str) for v in (fid, picked, was)):
            raise ValueError("id, picked and was are text")
        if not re.fullmatch(r"[\w.:-]{1,200}", fid):
            raise ValueError("id is not a finding id")
        if picked not in ("X", "Y") or was not in ("A", "B"):
            raise ValueError("picked must be X or Y, and was A or B")
        spec = AA.load(d) or {}
        if fid not in (spec.get("items") or {}) and not any(fid in (b.get("items") or {}) for b in (spec.get("builds") or {}).values()
                                                            if isinstance(b, dict)):
            raise ValueError("that finding is not in this scan's A/B session")
        got = AA.save_blind(d, fid, picked, was)
        SIG.chose("fix", was, fid, Path(d).name)              # picked with the names hidden: this side, and not the other
        return 200, {"choices": got}
    if path == "/api/dawreview/apply_live":
        return 200, apply_live(srv, body)
    if path == "/api/dawreview/apply_all_iterative":
        from hypnomix.app import dawreview_rounds as DRR
        return 200, DRR.apply_all_iterative(srv, body or {})
    if path == "/api/dawreview/undo_live":
        res = undo_live(srv, body)
        SIG.undid_fix(res)
        return 200, res
    return None


# ---------------------------------------------------------------- live apply & undo (zero engine restart)
def _resolve_scan_dir(srv, body):
    raw = (body or {}).get("dir")
    if isinstance(raw, str) and raw.strip():
        return srv.scan_dir(raw)
    session, _ = open_session()
    d = scan_folder(srv, session)
    if (d / "findings.json").exists():
        return d
    o = ab_original(srv, session)
    if o is not None:
        return o
    raise ValueError("this session has not been scanned yet")


def _normalize_strength(val, default_pct=100.0):
    if val is None or val == "":
        pct = float(default_pct)
    else:
        if isinstance(val, bool):
            raise ValueError("strength must be a number")
        try:
            v = float(val)
        except (TypeError, ValueError):
            raise ValueError("strength must be a number")
        if not math.isfinite(v) or v < 0.0 or v > 100.0:
            raise ValueError("strength must be between 0 and 100")
        pct = round(v * 100.0, 2) if 0.0 < v <= 1.0 else float(v)
    return round(pct, 2), max(0.0, min(1.0, pct / 100.0))


def _avail_tool_names(engine):
    if hasattr(engine, "tools"):
        try:
            return {t.get("name") for t in (engine.tools() or []) if isinstance(t, dict) and t.get("name")}
        except Exception:
            pass
    return set()


def _exec_undo_ops(engine, undo_ops, live_state=None, exclude_fid=None):
    """Execute stored undo operations in reverse order against the running engine."""
    for op in reversed(undo_ops or []):
        tool = op.get("tool") or op.get("op")
        args = dict(op.get("arguments") or op.get("args") or {})
        if not tool:
            continue
        _tool(engine, tool, args, timeout=15.0)
        if tool == "plugin_remove" and live_state and "id" in args and "pluginIndex" in args:
            tid = str(args["id"])
            removed_idx = int(args["pluginIndex"])
            for fid, entry in live_state.items():
                if fid == exclude_fid or not isinstance(entry, dict):
                    continue
                for uop in entry.get("undo_ops") or []:
                    uargs = uop.get("arguments") or uop.get("args")
                    if isinstance(uargs, dict) and str(uargs.get("id", "")) == tid and "pluginIndex" in uargs:
                        try:
                            if int(uargs["pluginIndex"]) > removed_idx:
                                uargs["pluginIndex"] = int(uargs["pluginIndex"]) - 1
                        except (TypeError, ValueError):
                            pass


def _find_track_for_finding(f, tracks):
    names = [t.get("name", "") for t in tracks if t.get("name")]
    want = engine_track(f.get("track"), names) or f.get("engine_track") or f.get("track")
    if not want:
        return None
    wlow = str(want).strip().lower()
    for t in tracks:
        if str(t.get("name", "")).strip().lower() == wlow:
            return t
    return None


def _regions_for_track(engine, tid, reg_cache):
    if tid not in reg_cache:
        r = _tool(engine, "track_get_regions", {"id": str(tid)}) or {}
        reg_cache[tid] = [x for x in (r.get("regions") or []) if not x.get("hidden") and not x.get("muted")]
    return reg_cache[tid]


def _region_info(engine, rid, info_cache):
    rid = str(rid)
    if rid not in info_cache:
        info_cache[rid] = _tool(engine, "region_get_info", {"regionId": rid}) or {}
    return info_cache[rid]


def _xml_envelope_points(session_path, rid, sr):
    """Fallback reader for pre-existing region envelope points from the saved .ardour XML."""
    try:
        if not session_path or not Path(session_path).is_file():
            return []
        from hypnomix import project as PJ
        pr = PJ.load(Path(session_path))
        for tr in pr.tracks:
            for cl in tr.clips:
                if cl.native is not None and str(cl.native.get("id") or "") == str(rid):
                    return [[int(round(float(t) * sr)), float(v)] for t, v in (cl.envelope or [])]
    except (Exception, SystemExit):
        pass
    return []


def _get_region_envelope(info, rid, length_samples, env_cache, session_path, sr):
    if rid in env_cache:
        return [list(pt) for pt in env_cache[rid]]
    pts = info.get("envelopePoints")
    if not isinstance(pts, list):
        pts = info.get("points")
    if isinstance(pts, list) and pts:
        out = [[int(round(float(p[0]))), max(0.0, min(2.0, float(p[1])))] for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
        if out:
            out.sort(key=lambda x: x[0])
            return out
    if info.get("envelopeActive"):
        xml_pts = _xml_envelope_points(session_path, rid, sr)
        if xml_pts:
            return xml_pts
    return [[0, 1.0], [int(length_samples), 1.0]]


def _merge_envelope_points(existing_pts, length_samples, seg_start, seg_end, ramp_samples, factor_fn):
    pts = [list(p) for p in (existing_pts or [])]
    if not pts:
        pts = [[0, 1.0], [int(length_samples), 1.0]]
    pts.sort(key=lambda x: x[0])
    if pts[0][0] > 0:
        pts.insert(0, [0, pts[0][1]])
    if pts[-1][0] < length_samples:
        pts.append([int(length_samples), pts[-1][1]])

    def base(s):
        if s <= pts[0][0]:
            return pts[0][1]
        for (s0, v0), (s1, v1) in zip(pts, pts[1:]):
            if s0 <= s <= s1:
                return v0 if s1 == s0 else v0 + (v1 - v0) * (s - s0) / float(s1 - s0)
        return pts[-1][1]

    a0 = max(0, int(seg_start) - int(ramp_samples))
    a1 = max(0, min(int(length_samples), int(seg_start)))
    b0 = max(0, min(int(length_samples), int(seg_end)))
    b1 = min(int(length_samples), int(seg_end) + int(ramp_samples))
    knots = sorted({0, a0, a1, b0, b1, int(length_samples)})

    merged = {}
    for s, v in pts:
        si = int(round(s))
        val = float(v)
        if a0 < si < b1:
            val = val * factor_fn(si)
        merged[si] = round(max(0.0, min(2.0, val)), 6)
    for k in knots:
        val = base(k) * factor_fn(k)
        merged[int(k)] = round(max(0.0, min(2.0, val)), 6)
    return [[s, merged[s]] for s in sorted(merged)]


def _matching_regions(regions, t0_s, t1_s, sr, item=None):
    if isinstance(item, dict) and item.get("guid"):
        guid = str(item["guid"])
        exact = [r for r in regions if str(r.get("regionId") or "") == guid]
        if exact:
            return exact
    a_samp = int(round(t0_s * sr))
    b_samp = int(round(t1_s * sr))
    hits = []
    for r in regions:
        if r.get("type") not in (None, "audio"):
            continue
        rs = int(r.get("startSample") or 0)
        rlen = int(r.get("lengthSamples") or 0)
        re_ = int(r.get("endSample") or (rs + rlen))
        if re_ > a_samp and rs < b_samp:
            hits.append(r)
    if not hits and isinstance(item, dict) and isinstance(item.get("start"), (int, float)):
        want_s = int(round(float(item["start"]) * sr))
        hits = [r for r in regions if abs(int(r.get("startSample") or 0) - want_s) < max(48, int(0.02 * sr))]
    return hits


def _apply_timing_live(engine, f, tr, regions, sr, frac):
    ed = f.get("edit") if isinstance(f.get("edit"), dict) else {}
    move_s = float(ed.get("move") or 0.0) * frac
    if abs(move_s) < 1e-6:
        return None, "timing nudge is 0 ms at this strength"
    at_s = f.get("at_s") if isinstance(f.get("at_s"), (int, float)) else float(ed.get("t") or 0.0)
    hits = _matching_regions(regions, max(0.0, at_s - 0.05), at_s + 0.05, sr, item=ed.get("item"))
    if not hits:
        return None, "no matching audio region found on track"
    r = hits[0]
    rid = str(r.get("regionId") or "")
    if not rid:
        return None, "region has no id"
    orig_samp = int(r.get("startSample") or 0)
    from hypnomix.project.ardour_edit import hit_inside_clip
    if hit_inside_clip(at_s, orig_samp / sr):
        return None, "the clip holds other hits too, and they would move with it: open it in Tune & Align"
    new_samp = max(0, orig_samp + int(round(move_s * sr)))
    _tool(engine, "region_move_to_sample", {"regionId": rid, "sample": new_samp})
    r["startSample"] = new_samp
    undo_ops = [{"tool": "region_move_to_sample", "args": {"regionId": rid, "sample": orig_samp}}]
    return f"timing nudge {move_s * 1000:+.1f} ms on {tr['name']}", undo_ops


def _apply_fade_live(engine, f, tr, regions, sr, frac, info_cache):
    ed = f.get("edit") if isinstance(f.get("edit"), dict) else {}
    fx = f.get("fix") if isinstance(f.get("fix"), dict) else {}
    which = str(ed.get("which") or fx.get("which") or "in").lower()
    sec = ed.get("seconds") if ed.get("seconds") is not None else fx.get("seconds")
    if sec is None:
        ms_val = ed.get("ms") if ed.get("ms") is not None else (fx.get("ms") if fx.get("ms") is not None else (ed.get("fade_ms") if ed.get("fade_ms") is not None else fx.get("fade_ms")))
        if ms_val is not None:
            sec = float(ms_val) / 1000.0
    if sec is None:
        sec = 0.015
    fade_s = max(0.001, float(sec) * frac)
    at_s = f.get("at_s") if isinstance(f.get("at_s"), (int, float)) else 0.0
    hits = _matching_regions(regions, max(0.0, at_s - 0.05), at_s + 0.05, sr, item=ed.get("item"))
    if not hits:
        return None, "no matching audio region found on track"
    r = hits[0]
    rid = str(r["regionId"])
    info = _region_info(engine, rid, info_cache)
    rlen = int(info.get("lengthSamples") or r.get("lengthSamples") or 1)
    prev_in = int(info.get("fadeInSamples") or 64) if info.get("fadeInActive", True) else 0
    prev_out = int(info.get("fadeOutSamples") or 64) if info.get("fadeOutActive", True) else 0
    want_samples = min(rlen, max(1, int(round(fade_s * sr))))
    new_in = max(prev_in, want_samples) if which in ("in", "both") else prev_in
    new_out = max(prev_out, want_samples) if which in ("out", "both") else prev_out
    shape = str(ed.get("shape") or fx.get("shape") or "linear")
    if shape not in ("linear", "fast", "slow", "constant_power", "symmetric"):
        shape = "linear"
    _tool(engine, "region_set_fades", {
        "region_id": rid, "fade_in_samples": new_in, "fade_out_samples": new_out, "shape": shape,
    })
    info_cache[rid] = dict(info, fadeInSamples=new_in, fadeOutSamples=new_out, fadeInActive=True, fadeOutActive=True)
    undo_ops = [{"tool": "region_set_fades", "arguments": {
        "region_id": rid, "fade_in_samples": prev_in, "fade_out_samples": prev_out,
    }}]
    return f"{tr['name']}: fade {which} {fade_s * 1000:.0f} ms", undo_ops


def _apply_envelope_gain_live(engine, tr, regions, sr, t0, t1, delta_db, ramp_s, info_cache, env_cache, session_path, label):
    ramp_s = max(0.005, float(ramp_s))
    hits = _matching_regions(regions, t0 - ramp_s, t1 + ramp_s, sr)
    if not hits:
        return None, "no sounding audio region under this spot"
    lin_gain = max(0.0, min(2.0, 10.0 ** (float(delta_db) / 20.0)))
    ramp_samples = max(1, int(round(ramp_s * sr)))
    undo_ops = []
    for r in hits:
        rid = str(r["regionId"])
        info = _region_info(engine, rid, info_cache)
        rstart = int(info.get("startSample") or r.get("startSample") or 0)
        rlen = int(info.get("lengthSamples") or r.get("lengthSamples") or 1)
        prev_pts = _get_region_envelope(info, rid, rlen, env_cache, session_path, sr)
        seg_a = int(round(t0 * sr)) - rstart
        seg_b = int(round(t1 * sr)) - rstart
        a0 = max(0, seg_a - ramp_samples)
        a1 = max(0, min(rlen, seg_a))
        b0 = max(0, min(rlen, seg_b))
        b1 = min(rlen, seg_b + ramp_samples)

        def factor(s, a0=a0, a1=a1, b0=b0, b1=b1, g=lin_gain):
            if s <= a0 or s >= b1:
                return 1.0
            if s < a1 and a1 > a0:
                return 1.0 + (g - 1.0) * (s - a0) / float(a1 - a0)
            if s <= b0:
                return g
            if b1 > b0:
                return g + (1.0 - g) * (s - b0) / float(b1 - b0)
            return 1.0

        new_pts = _merge_envelope_points(prev_pts, rlen, seg_a, seg_b, ramp_samples, factor)
        _tool(engine, "region_set_envelope", {"region_id": rid, "points": new_pts})
        env_cache[rid] = new_pts
        info_cache[rid] = dict(info, envelopeActive=True, envelopePoints=new_pts)
        undo_ops.append({"tool": "region_set_envelope", "arguments": {"region_id": rid, "points": prev_pts}})
    return f"{tr['name']}: {label} {delta_db:+.1f} dB in {len(hits)} region(s)", undo_ops


def _apply_cut_comp_live(engine, f, tr, regions, sr, frac, info_cache, env_cache, session_path):
    ed = f.get("edit") or {}
    item = ed.get("item")
    prev = ed.get("prev")
    hits = _matching_regions(regions, float(ed.get("t", 0.0)), float(ed.get("t", 0.0)) + 0.1, sr, item=item)
    if not hits:
        return None, "its region is no longer on the track"
    r = hits[0]
    rid = str(r["regionId"])
    info = _region_info(engine, rid, info_cache)
    rlen = int(info.get("lengthSamples") or r.get("lengthSamples") or 1)
    prev_in = int(info.get("fadeInSamples") or 64) if info.get("fadeInActive", True) else 0
    prev_out = int(info.get("fadeOutSamples") or 64) if info.get("fadeOutActive", True) else 0
    fade_s = max(0.001, float(ed.get("fade", 0.005)) * frac)
    want_in = min(rlen, max(prev_in, int(round(fade_s * sr))))
    undo_ops = []
    if prev:
        phits = _matching_regions(regions, max(0.0, float(ed.get("t", 0.0)) - 0.1), float(ed.get("t", 0.0)), sr, item=prev)
        if phits:
            pr = phits[0]
            prid = str(pr["regionId"])
            pinfo = _region_info(engine, prid, info_cache)
            plen = int(pinfo.get("lengthSamples") or pr.get("lengthSamples") or 1)
            p_in = int(pinfo.get("fadeInSamples") or 64) if pinfo.get("fadeInActive", True) else 0
            p_out = int(pinfo.get("fadeOutSamples") or 64) if pinfo.get("fadeOutActive", True) else 0
            want_pout = min(plen, max(p_out, int(round(fade_s * sr))))
            _tool(engine, "region_set_fades", {"region_id": prid, "fade_in_samples": p_in, "fade_out_samples": want_pout, "shape": "linear"})
            info_cache[prid] = dict(pinfo, fadeOutSamples=want_pout, fadeOutActive=True)
            undo_ops.append({"tool": "region_set_fades", "arguments": {"region_id": prid, "fade_in_samples": p_in, "fade_out_samples": p_out}})
    _tool(engine, "region_set_fades", {"region_id": rid, "fade_in_samples": want_in, "fade_out_samples": prev_out, "shape": "linear"})
    info_cache[rid] = dict(info, fadeInSamples=want_in, fadeInActive=True)
    undo_ops.append({"tool": "region_set_fades", "arguments": {"region_id": rid, "fade_in_samples": prev_in, "fade_out_samples": prev_out}})

    ease_s = float(ed.get("ease", 0.3))
    cut_amt = float(ed.get("amount", 0.5)) * frac
    off_db = -float(ed.get("size", 0.0)) * cut_amt
    if abs(off_db) > 0.05 and ease_s > 0:
        prev_pts = _get_region_envelope(info, rid, rlen, env_cache, session_path, sr)
        ease_samp = min(rlen, max(1, int(round(ease_s * sr))))

        def ease_fn(s, es=ease_samp, db=off_db):
            return 1.0 if s >= es else (10.0 ** ((db * (es - s) / float(es)) / 20.0))

        new_pts = _merge_envelope_points(prev_pts, rlen, 0, 0, ease_samp, ease_fn)
        _tool(engine, "region_set_envelope", {"region_id": rid, "points": new_pts})
        env_cache[rid] = new_pts
        info_cache[rid] = dict(info_cache[rid], envelopeActive=True, envelopePoints=new_pts)
        undo_ops.append({"tool": "region_set_envelope", "arguments": {"region_id": rid, "points": prev_pts}})
    return f"{tr['name']}: cut eased {off_db:+.1f} dB, {fade_s * 1000:.0f} ms fades", undo_ops


def _apply_eq_cut_live(engine, tr, hz, db, q, frac, avail_tools):
    tid = str(tr["id"])
    hz = min(20000.0, max(20.0, float(hz)))
    cut_db = min(20.0, max(-20.0, -abs(float(db)) * frac))
    q = max(0.1, float(q or 1.4))
    bw = min(4.0, max(0.1, 2.0 / math.log(2.0) * math.asinh(1.0 / (2.0 * q))))

    ti = _tool(engine, "track_get_info", {"id": tid}) or {}
    plugins = ti.get("plugins") or []
    eq = next((p for p in plugins if any(k in (str(p.get("name", "")) + " " + str(p.get("displayName", "")) + " " + str(p.get("uniqueId", ""))).lower()
                                         for k in ("ace eq", "a-eq", "hypnomix eq", "eq8"))), None)
    added = False
    if eq is None:
        if "plugin_add" in avail_tools and "plugin_add_by_plugin_id" not in avail_tools:
            res = _tool(engine, "plugin_add", {"id": tid, "uri": "urn:ardour:a-eq", "pluginId": "lv2:urn:ardour:a-eq"}) or {}
        else:
            try:
                res = _tool(engine, "plugin_add_by_plugin_id", {"id": tid, "pluginId": "lv2:urn:ardour:a-eq"}) or {}
            except RuntimeError:
                try:
                    res = _tool(engine, "plugin_add_by_unique_id", {"id": tid, "uniqueId": "urn:ardour:a-eq", "type": "lv2"}) or {}
                except RuntimeError:
                    res = _tool(engine, "plugin_add", {"id": tid, "uri": "urn:ardour:a-eq"}) or {}
        pix = res.get("pluginIndex")
        if pix is None:
            ti2 = _tool(engine, "track_get_info", {"id": tid}) or {}
            pls2 = ti2.get("plugins") or []
            eq2 = next((p for p in reversed(pls2) if "eq" in str(p.get("name", "")).lower()), None)
            if eq2 is None:
                return None, "could not locate added EQ plug-in"
            pix = eq2["index"]
        added = True
    else:
        pix = eq["index"]

    if "plugin_get_params" in avail_tools and "plugin_get_description" not in avail_tools:
        desc = _tool(engine, "plugin_get_params", {"id": tid, "pluginIndex": pix}) or {}
    else:
        try:
            desc = _tool(engine, "plugin_get_description", {"id": tid, "pluginIndex": pix}) or {}
        except RuntimeError:
            desc = _tool(engine, "plugin_get_params", {"id": tid, "pluginIndex": pix}) or {}

    params = desc.get("parameters") or desc.get("params") or []
    by_lbl = {str(p.get("label") or p.get("name") or ""): p for p in params if isinstance(p, dict)}

    set_tool = "plugin_set_param" if ("plugin_set_param" in avail_tools and "plugin_set_parameter_by_index_value" not in avail_tools) else "plugin_set_parameter_by_index_value"

    band = None
    reused_gain = 0.0
    for n in (1, 2, 3, 4):
        f_p = by_lbl.get(f"Frequency {n}")
        g_p = by_lbl.get(f"Gain {n}")
        on_p = by_lbl.get(f"Filter {n}")
        if on_p and float(on_p.get("currentValue", 0)) > 0.5 and f_p and g_p:
            fc = float(f_p.get("currentValue", 0))
            gc = float(g_p.get("currentValue", 0))
            if gc < -0.5 and fc > 0 and abs(math.log2(fc / hz)) < 0.35:
                band = n
                reused_gain = gc
                break
    if band is None:
        for n in (1, 2, 3, 4):
            on_p = by_lbl.get(f"Filter {n}")
            g_p = by_lbl.get(f"Gain {n}")
            if (not on_p or float(on_p.get("currentValue", 0)) < 0.5) or (g_p and abs(float(g_p.get("currentValue", 0))) < 0.05):
                band = n
                break
    if band is None:
        return None, f"no free bell band on EQ on '{tr['name']}'"

    target_gain = max(-20.0, min(20.0, reused_gain + cut_db))
    updates = [
        (f"Frequency {band}", round(hz, 1)),
        (f"Gain {band}", round(target_gain, 2)),
        (f"Bandwidth {band}", round(bw, 3)),
        (f"Filter {band}", 1.0),
        ("Enable", 1.0),
    ]
    if added:
        undo_ops = [{"tool": "plugin_remove", "arguments": {"id": tid, "pluginIndex": pix}}]
    else:
        undo_ops = []
        for nm, _ in updates:
            p = by_lbl.get(nm)
            if p is not None and p.get("index") is not None and p.get("currentValue") is not None:
                undo_ops.append({"tool": set_tool, "arguments": {
                    "id": tid, "pluginIndex": pix, "parameterIndex": p["index"], "value": float(p["currentValue"]),
                }})

    band_keys = {f"Frequency {band}", f"Gain {band}"}
    applied_params = 0
    applied_band_params = 0
    for nm, val in updates:
        p = by_lbl.get(nm)
        if p is not None and p.get("index") is not None:
            _tool(engine, set_tool, {"id": tid, "pluginIndex": pix, "parameterIndex": p["index"], "value": float(val)})
            applied_params += 1
            if nm in band_keys:
                applied_band_params += 1
    if applied_params == 0 or applied_band_params == 0:
        if added:
            try:
                _tool(engine, "plugin_remove", {"id": tid, "pluginIndex": pix})
            except Exception:
                pass
        return None, f"no matching EQ band parameters found on '{tr['name']}'"
    return f"{tr['name']}: EQ band {band} {target_gain:+.1f} dB @ {hz:.0f} Hz", undo_ops


def _apply_ace_comp_live(engine, f, tr, frac, avail_tools):
    ed = f.get("edit") if isinstance(f.get("edit"), dict) else {}
    ace = f.get("ace") if isinstance(f.get("ace"), dict) else {}
    vals = ed.get("values") or ace.get("values") or {}
    if not isinstance(vals, dict) or not vals:
        return None, "no compressor parameters in finding"
    tid = str(tr["id"])
    ti = _tool(engine, "track_get_info", {"id": tid}) or {}
    plugins = ti.get("plugins") or []
    want_ix = ed.get("fx") if ed.get("fx") is not None else ace.get("plugin_index")
    pix = None
    if want_ix is not None:
        for p in plugins:
            if p.get("index") == int(want_ix) and "compressor" in str(p.get("displayName") or p.get("name") or "").lower():
                pix = int(want_ix)
                break
    if pix is None:
        for p in plugins:
            if "ace compressor" in str(p.get("displayName") or p.get("name") or "").lower():
                pix = p.get("index")
                break
    if pix is None:
        return None, f"no ACE Compressor found on '{tr['name']}'"
    desc = _tool(engine, "plugin_get_description", {"id": tid, "pluginIndex": pix}) or {}
    by_lbl = {str(p.get("label") or "").strip(): p for p in (desc.get("parameters") or []) if p.get("isInput") and p.get("isControl")}
    set_tool = "plugin_set_parameter_by_index_value" if "plugin_set_parameter_by_index_value" in avail_tools else "plugin/set_parameter"
    undo_ops, changed = [], []
    for lbl, target_raw in vals.items():
        p = by_lbl.get(lbl)
        if p is None or p.get("index") is None:
            continue
        cur_v = float(p.get("currentValue", target_raw))
        tgt_v = float(target_raw)
        new_v = cur_v + (tgt_v - cur_v) * frac
        if p.get("lower") is not None and p.get("upper") is not None:
            new_v = max(float(p["lower"]), min(float(p["upper"]), new_v))
        undo_ops.append({"tool": set_tool, "arguments": {"id": tid, "pluginIndex": pix, "parameterIndex": p["index"], "value": cur_v}})
        _tool(engine, set_tool, {"id": tid, "pluginIndex": pix, "parameterIndex": p["index"], "value": round(new_v, 3)})
        changed.append(f"{lbl} {new_v:.1f}")
    if not changed:
        return None, f"no matching ACE Compressor controls on '{tr['name']}'"
    return f"{tr['name']}: ACE Compressor ({', '.join(changed)})", undo_ops


def _apply_mixer_live(engine, f, tr, frac):
    ed = f.get("edit") or {}
    tid = str(tr["id"])
    ti = _tool(engine, "track_get_info", {"id": tid}) or {}
    undo_ops = []
    parts = []
    if ed.get("fader_db"):
        cur_db = float((ti.get("fader") or {}).get("db", 0.0))
        new_db = max(-193.0, min(6.0, cur_db + float(ed["fader_db"]) * frac))
        _tool(engine, "track_set_fader_db", {"id": tid, "db": new_db})
        undo_ops.append({"tool": "track_set_fader_db", "arguments": {"id": tid, "db": cur_db}})
        parts.append(f"fader {float(ed['fader_db']) * frac:+.1f} dB")
    if ed.get("pan") is not None:
        cur_pos = float((ti.get("pan") or {}).get("position", 0.5))
        new_pos = max(0.0, min(1.0, (1.0 - float(ed["pan"])) / 2.0))
        _tool(engine, "track_set_pan", {"id": tid, "position": new_pos})
        undo_ops.append({"tool": "track_set_pan", "arguments": {"id": tid, "position": cur_pos}})
        parts.append(f"pan {float(ed['pan']):+.2f}")
    if ed.get("mute") is not None:
        cur_mute = bool(ti.get("mute", False))
        _tool(engine, "track_set_mute", {"id": tid, "value": bool(ed["mute"])})
        undo_ops.append({"tool": "track_set_mute", "arguments": {"id": tid, "value": cur_mute}})
        parts.append("muted" if ed["mute"] else "unmuted")
    if not undo_ops:
        return None, "no mixer parameter to change"
    return f"{tr['name']}: " + ", ".join(parts), undo_ops


def apply_live(srv, body):
    from hypnomix.workflow import oversight as O, review as R
    from hypnomix.core import atomic
    d = _resolve_scan_dir(srv, body)
    engine = _engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")
    ensure_pristine(srv, d)                    # the original for A | B, before this fix changes (and saves) anything

    sinfo = _tool(engine, "session_get_info") or {}
    sr = int(sinfo.get("sampleRate") or 48000)
    tracks = (_tool(engine, "tracks_list", {"includeHidden": False}) or {}).get("tracks") or []
    avail_tools = _avail_tool_names(engine)

    with srv.DEC_LOCK, atomic.decisions_lock(d):
        data, dec, _ = R.load(d)
        session_path = data.get("set") or ""
        names = [t.get("name", "") for t in tracks if t.get("name")]
        by_id = {x["id"]: x for x in data["findings"]}
        live_state = load_live_applied(d)
        from hypnomix.app import dawintake as _IN
        _ipref = _IN.prefs_for(d)              # the intake's amounts for tuning and timing (None: the saved preferences)

        ids_in = body.get("ids")
        explicit_ids = isinstance(ids_in, list) and len(ids_in) > 0
        if explicit_ids:
            target_ids = list(dict.fromkeys(str(i) for i in ids_in if isinstance(i, str) and i))
            for fid in target_ids:
                if fid not in by_id:
                    raise ValueError(f"unknown id: {fid}")
        else:
            target_ids = [
                f["id"] for f in data["findings"]
                if (dec.get(f["id"], {}).get("decision") == "approve"
                    or (f.get("default") == "approve" and f["id"] not in dec and f.get("applies") not in ("info", "answer")))
                and f["id"] not in live_state
            ]

        has_strength = "strength" in body and body.get("strength") not in (None, "")
        explicit_pct, explicit_frac = _normalize_strength(body.get("strength")) if has_strength else (None, None)
        force = bool(body.get("force"))

        reg_cache, info_cache, env_cache = {}, {}, {}
        applied, skipped, errors = [], [], []
        dec_changed = False

        for fid in target_ids:
            f = by_id[fid]
            hk, htext = handling(f, names=names)
            if hk in ("blocked", "question", "info"):
                skipped.append({"id": fid, "reason": htext})
                continue
            if explicit_ids:
                cur_d = dec.get(fid) if isinstance(dec.get(fid), dict) else {}
                if cur_d.get("decision") == "skip" and not force:
                    skipped.append({"id": fid, "reason": "skipped by user decision"})
                    continue
                if cur_d.get("decision") not in ("approve", "skip", "change"):
                    amt_val = int(round(explicit_pct)) if has_strength else int(round(O.default_amount(f, _ipref)))
                    dec[fid] = O.entry("approve", "", amount=amt_val, via="DAW live")
                    dec_changed = True
                elif has_strength and cur_d.get("decision") == "approve":
                    cur_d["amount"] = int(round(explicit_pct))
                    dec_changed = True

            if has_strength:
                pct, frac = explicit_pct, explicit_frac
            else:
                pct, frac = _normalize_strength(O.amount_of(dec.get(fid), default=O.default_amount(f, _ipref)))

            if fid in live_state:
                try:
                    _exec_undo_ops(engine, live_state[fid].get("undo_ops"), live_state, exclude_fid=fid)
                    live_state.pop(fid, None)
                    info_cache.clear()
                    env_cache.clear()
                except Exception as e:
                    errors.append({"id": fid, "reason": f"could not revert previous live edit: {e}"})
                    continue

            ed = f.get("edit") if isinstance(f.get("edit"), dict) else {}
            fx = f.get("fix") if isinstance(f.get("fix"), dict) else {}
            action = str(fx.get("action") or ed.get("op") or "").lower()
            if can_write_vocallevel(f, names=names) or action == "vocallevel":
                action = "vocallevel"

            tr = _find_track_for_finding(f, tracks)
            if tr is None:
                skipped.append({"id": fid, "reason": f"track '{f.get('track') or '?'}' not found in live engine"})
                continue

            try:
                if action == "fade":
                    regions = _regions_for_track(engine, tr["id"], reg_cache)
                    summary, undo_ops = _apply_fade_live(engine, f, tr, regions, sr, frac, info_cache)
                elif action == "dip":
                    from hypnomix.session.smooth import PLOSIVE_MAX_DIP, SPIKE_MAX_DIP, VOCAL_SPIKE_MAX_DIP
                    regions = _regions_for_track(engine, tr["id"], reg_cache)
                    t0 = float(ed.get("t0") if ed.get("t0") is not None else fx.get("t0", 0.0))
                    t1 = float(ed.get("t1") if ed.get("t1") is not None else fx.get("t1", t0 + 0.1))
                    raw_db = abs(float(ed.get("db") if ed.get("db") is not None else fx.get("db", 1.5)))
                    prob_s = f"{f.get('problem', '')} {f.get('kind', '')}".lower()
                    tr_s = str(f.get("track") or tr.get("name") or "").lower()
                    is_plosive = "plosive" in prob_s or "p-pop" in prob_s or "thump" in prob_s
                    is_vox = any(k in tr_s for k in ("vox", "vocal", "lead", "harm", "choir", "sing", "bgv"))
                    cap_db = PLOSIVE_MAX_DIP if is_plosive else (VOCAL_SPIKE_MAX_DIP if is_vox else SPIKE_MAX_DIP)
                    db = -min(raw_db, cap_db) * frac
                    ramp = max(0.03, float(ed.get("ramp") if ed.get("ramp") is not None else fx.get("ramp", 0.03)))
                    summary, undo_ops = _apply_envelope_gain_live(
                        engine, tr, regions, sr, t0, t1, db, ramp, info_cache, env_cache, session_path, "gain dip"
                    )
                elif action == "vocallevel":
                    regions = _regions_for_track(engine, tr["id"], reg_cache)
                    t0 = float(f.get("t0") if f.get("t0") is not None else fx.get("t0", 0.0))
                    t1 = float(f.get("t1") if f.get("t1") is not None else fx.get("t1", t0 + 0.5))
                    ch_db = float(f.get("change_db") if f.get("change_db") is not None else fx.get("change_db", fx.get("db", 0.0))) * frac
                    ramp = float(fx.get("ramp", 0.04))
                    summary, undo_ops = _apply_envelope_gain_live(
                        engine, tr, regions, sr, t0, t1, ch_db, ramp, info_cache, env_cache, session_path, "vocal ride"
                    )
                elif (fx.get("action") == "cut" or action == "masking") and (
                    fx.get("hz") is not None or isinstance(f.get("eq"), dict)
                ):
                    eq_obj = f.get("eq") if isinstance(f.get("eq"), dict) else {}
                    hz = fx.get("hz") if fx.get("hz") is not None else eq_obj.get("freq", 1000.0)
                    db = fx.get("db") if fx.get("db") is not None else eq_obj.get("gain_db", -3.0)
                    q = fx.get("q") if fx.get("q") is not None else eq_obj.get("q", 1.4)
                    summary, undo_ops = _apply_eq_cut_live(engine, tr, hz, db, q, frac, avail_tools)
                elif action == "cut" and ed.get("op") == "cut":
                    regions = _regions_for_track(engine, tr["id"], reg_cache)
                    summary, undo_ops = _apply_cut_comp_live(engine, f, tr, regions, sr, frac, info_cache, env_cache, session_path)
                elif action == "ace-comp" or ed.get("op") == "ace-comp":
                    summary, undo_ops = _apply_ace_comp_live(engine, f, tr, frac, avail_tools)
                elif action == "timing" or ed.get("op") == "timing":
                    regions = _regions_for_track(engine, tr["id"], reg_cache)
                    summary, undo_ops = _apply_timing_live(engine, f, tr, regions, sr, frac)
                elif f.get("tool") == "tune":
                    summary, undo_ops = None, "tuning writes tuned audio files into a snapshot (handled by Apply All / Save Snapshot)"
                elif action == "mixer":
                    summary, undo_ops = _apply_mixer_live(engine, f, tr, frac)
                else:
                    summary, undo_ops = None, f"'{action or hk}' cannot be applied live yet (use Save Snapshot or edit by hand)"

                if not summary:
                    skipped.append({"id": fid, "reason": str(undo_ops)})
                    continue
                live_state[fid] = {
                    "strength": pct,
                    "applied_at": time.time(),
                    "summary": summary,
                    "undo_ops": undo_ops,
                }
                applied.append({"id": fid, "strength": pct, "summary": summary, "track": tr["name"]})
            except Exception as e:
                errors.append({"id": fid, "reason": str(e)})

        if dec_changed:
            O.save_decisions(d, dec)
        save_live_applied(d, live_state)

    return {
        "ok": True,
        "dir": str(d),
        "applied": applied,
        "skipped": skipped,
        "errors": errors,
        "live_applied": live_applied_summary(live_state),
        "decisions": dec,
    }


def undo_live(srv, body):
    from hypnomix.core import atomic
    d = _resolve_scan_dir(srv, body)
    engine = _engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")

    with srv.DEC_LOCK, atomic.decisions_lock(d):
        live_state = load_live_applied(d)
        if body.get("all") is True:
            target_ids = list(live_state.keys())
        else:
            ids_in = body.get("ids")
            if not isinstance(ids_in, list) or not ids_in:
                raise ValueError("provide ids or all: true")
            target_ids = [str(i) for i in ids_in if str(i) in live_state]

        undone, errors = [], []
        for fid in reversed(target_ids):
            entry = live_state.get(fid)
            if not isinstance(entry, dict):
                continue
            try:
                _exec_undo_ops(engine, entry.get("undo_ops"), live_state, exclude_fid=fid)
                delta = entry.get("master_trim_delta_db")
                if not entry.get("undo_ops") and entry.get("master_id") is not None and isinstance(delta, (int, float)):
                    # Review's master trim is stored as a change (dB), undone relative to where the fader is now.
                    from hypnomix.app import dawreview_rounds as DRR
                    if not DRR._undo_master_trim(engine, str(entry["master_id"]), float(delta)):
                        raise RuntimeError("couldn't read the master fader, so the master trim was left as it is")
                live_state.pop(fid, None)
                undone.append(fid)
            except Exception as e:
                errors.append({"id": fid, "reason": str(e)})
        save_live_applied(d, live_state)

    return {
        "ok": True,
        "dir": str(d),
        "undone": undone,
        "errors": errors,
        "live_applied": live_applied_summary(live_state),
    }


def ab_out_for(session):
    """"<snapshot> (A-B).ardour" beside it, numbered when that name is taken (nothing is overwritten)."""
    s = Path(session)
    base = re.sub(r" \(A-B\)( \d+)?$", "", s.stem)
    out = s.with_name(f"{base} (A-B).ardour")
    n = 2
    while out.exists():
        out = s.with_name(f"{base} (A-B) {n}.ardour")
        n += 1
    return out
