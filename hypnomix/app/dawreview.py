"""The DAW view's Review: the HypnoMix loop (scan, review, apply) on the session open in the HypnoMix Studio engine.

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
  POST /api/dawreview/apply    {dir}: `hypnomix fix SCAN --approved --out "<snapshot> (HypnoMix).ardour"` in the
                               session folder (a new snapshot; the original is never written)
  POST /api/dawreview/abset    {dir}: `hypnomix abset SCAN --out "<snapshot> (A-B).ardour"` (workflow/abset_ardour.py): one
                               new snapshot with every proposed fix as a B the view switches over MCP; ab_ardour.json
  GET  /api/dawreview/abstate  ?dir=   that A/B session (its items, match_db) and whether the engine has it open
  POST /api/dawreview/blind    {dir, id, picked: X|Y, was: A|B}: one blind choice into the scan's blind.json
  POST /api/dawreview/ab       {dir, id}: `hypnomix ab SCAN --ids ID` (the before / after pair, where `ab` can build
                               one for a HypnoMix Studio session: repaired recordings; clip and mixer moves it cannot yet)

Opening the new snapshot is the engine supervisor's own `POST /api/daw/open`, after the person's click.
Nothing here changes or saves the open session without the person's click: a scan saves it only when its request says
"save": true, which the view sends only after asking. Apply writes ONE new snapshot file, whole or not at all.
"""
import json
import re
import time
from pathlib import Path

WRITTEN = ("fade", "cut", "dip", "mixer", "mpe-discrete")      # what fix_ardour writes into the new snapshot
MIX_NAME = "mix (engine bounce).wav"
_GRID = {}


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
        cur = next((s for s in snaps.get("snapshots", []) if s.get("current")), None)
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


def _export_mix_args(engine, mix):
    """Arguments for session_export_mix: ask for 32-bit float when the engine's tool schema offers it."""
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
            return (f"warning: the mix goes about {tp:.1f} dB over 0 dBTP; the bounce is 32-bit float, so the scan "
                    "measured it unclipped, but a 16- or 24-bit export or an MP3 of it will clip; lower the master "
                    "or a bus and scan again")
        return (f"warning: the mix clips by about {tp:.1f} dB; levels and true-peak findings were measured on a "
                "clipped copy; lower the master or a bus and scan again")
    if _has_full_scale_runs(mix):
        return ("warning: the mix clips (runs of full-scale samples); levels and true-peak findings were measured "
                "on a clipped copy; lower the master or a bus and scan again")
    return ""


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


def start_scan(srv, save=True):
    """Start the scan job. A session with unsaved changes is saved first when `save` (the route passes only the
    person's explicit "save": true; the Assistant's scan_session passes the default, after its card, which says it saves,
    was approved); with save False it raises Unsaved and nothing is done."""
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
        r = _tool(engine, "session_export_mix", _export_mix_args(engine, mix), timeout=30)
        jid, t0 = r.get("jobId"), time.time()
        while r.get("state") == "running":
            if time.time() - t0 > 1800:
                raise RuntimeError("the bounce took longer than 30 minutes")
            time.sleep(1.0)
            r = _tool(engine, "export_status", {"job_id": jid})
            job["step"] = f"Bouncing the mix · {round(100 * float(r.get('progress') or 0))}%"
        if r.get("state") != "done" or not mix.exists():
            raise RuntimeError(f"the bounce failed: {r.get('error') or r.get('state')}")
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
        from hypnomix.core import atomic
        meta = dict(session=str(session), mix=str(mix), when=time.time())
        if clip_warn:
            meta["clip_warning"] = clip_warn
            meta["bounce_clipped"] = "clipped copy" in clip_warn
        atomic.write_json(d / "daw-session.json", meta)

    steps = ([("Saving the session", save, True)] if dirty else []) + [
             ("Bouncing the mix", bounce, True),
             ("Scanning (changes nothing)", ["scan", str(session), "--out", str(d), "--mix", str(mix)], True)]
    srv.run_job("scan", f"Review: {session.name}", steps, d)
    return {"job": job["id"], "dir": str(d), "session": str(session)}


# ---------------------------------------------------------------- findings
def _grid(source):
    """(tempo, beats per bar, track names) of a session, cached by its mtime."""
    p = Path(source)
    key = (str(p), p.stat().st_mtime if p.exists() else 0)
    if key not in _GRID:
        try:
            from hypnomix import project as PJ
            pr = PJ.load(p)
            _GRID[key] = (pr.tempo or 120.0, pr.beats_per_bar or 4, [t.name for t in pr.tracks])
        except Exception:
            _GRID[key] = (120.0, 4, [])
    return _GRID[key]


def _clock(s):
    """'0:22.37' or '1:02:03.5' -> seconds."""
    parts = str(s).split(":")
    try:
        return sum(float(x) * 60 ** i for i, x in enumerate(reversed(parts)))
    except ValueError:
        return None


def seconds_of(f, tempo, bpb):
    """Where a finding is, in seconds from the session start, or None (a whole-take or whole-song finding)."""
    e = f.get("edit") if isinstance(f.get("edit"), dict) else {}
    for k in ("t0", "t", "start"):
        if isinstance(e.get(k), (int, float)):
            return float(e[k])
    w = str(f.get("where") or "")
    m = re.search(r"\((-?\d+(?:\.\d+)?) s\)", w)
    if m:
        return float(m.group(1))
    m = re.match(r"\s*(\d+(?::\d{1,2}){1,2}(?:\.\d+)?)", w)    # a clock time ("5:42", "1:02:03.5"), not a bar
    if m:
        return _clock(m.group(1))
    m = re.match(r"\s*(?:bars?\s+)?(\d+)(?:\.(\d+))?", w)
    if m and not w.startswith("whole"):
        beats = (int(m.group(1)) - 1) * bpb + (int(m.group(2)) - 1 if m.group(2) else 0)
        return beats * 60.0 / tempo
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


def handling(f, ardour=True):
    """What Apply does with a finding: (kind, words)."""
    a = f.get("applies")
    if a == "answer":
        return "question", "a question for you: answer it in Preferences or the Songs review"
    if a == "info":
        return "info", "for your information"
    if a == "manual":
        return "manual", "by hand: Apply does not change this"
    if f.get("tool") == "tune":
        return "blocked", "tuning is not written into a HypnoMix Studio session yet: tune by hand (Approve is off)"
    if a == "audio":
        return "file", "Apply makes a repaired copy of the recording beside it; put it in the session by hand"
    op = (f.get("edit") or {}).get("op")
    if op in WRITTEN:
        return "written", "Apply writes this into the new snapshot"
    return "manual", "a HypnoMix Studio session is written for fades, cuts, spikes, mixer moves and the MPE glide fix only: do this one by hand"


def applied_ids(log):
    """Finding ids a fix run wrote, from fix-log.md: the "- ID: ..." lines before a run's first ### section."""
    out, head = set(), False
    for line in (log or "").splitlines():
        if line.startswith("## fix run"):
            head = True
        elif line.startswith("###"):
            head = False
        elif head:
            m = re.match(r"- ([\w.-]+): ", line)
            if m:
                out.add(m.group(1))
    return sorted(out)


def findings(srv, d):
    p = srv.review_payload(d, light=True)
    tempo, bpb, names = _grid(p["source"]) if p.get("source") else (120.0, 4, [])
    from hypnomix.core import atomic
    meta = atomic.load_json(d / "daw-session.json", {}, warn=False)
    meta = meta if isinstance(meta, dict) else {}
    clip_warn = meta.get("clip_warning") or ""
    for f in p["findings"]:
        f["at_s"] = seconds_of(f, tempo, bpb)
        f["engine_track"] = engine_track(f.get("track"), names)
        f["handling"], f["handling_text"] = handling(f)
        if f.get("default") == "approve" and f["id"] not in p["decisions"] and f["handling"] != "question":
            f["handling_text"] += " · on by default: Apply counts it as approved unless you skip it"
        if clip_warn and meta.get("bounce_clipped", True) and _is_true_peak_finding(f):
            f["clipped_bounce"] = True
            f["handling_text"] += " · measured on a clipped file"
    fl = d / "fix-log.md"                          # only runs after this scan count (a rescan starts afresh)
    log = fl.read_text(encoding="utf-8") if fl.exists() and fl.stat().st_mtime >= (d / "findings.json").stat().st_mtime else ""
    p.update(tempo=tempo, bpb=bpb, mix=meta.get("mix", ""), scanned=meta.get("when"), applied=applied_ids(log),
             clip_warning=clip_warn)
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
def handle_get(srv, path, q):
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
        return 200, dict(connected=True, session=str(session), dirty=dirty, dir=str(d) if has else "",
                         scanned=has, out=out_for(session).name, ab_session=ab_of)
    if path == "/api/dawreview/findings":
        return 200, findings(srv, srv.scan_dir(srv.need(q, "dir")))
    if path == "/api/dawreview/evidence":
        return 200, evidence(srv, srv.scan_dir(srv.need(q, "dir")), srv.need(q, "id"))
    if path == "/api/dawreview/abstate":
        return 200, ab_state(srv.scan_dir(srv.need(q, "dir")))
    return None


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
    """The scan's A/B session for HypnoMix Studio (ab_ardour.json), and whether the engine has it open."""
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


def handle_post(srv, path, body):
    """The POST routes (the server has checked the page's token); every field is checked before anything is done."""
    if path == "/api/dawreview/scan":
        try:
            return 200, start_scan(srv, body.get("save") is True)
        except Unsaved:
            return 409, {"error": "unsaved", "dirty": True}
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
            if decision == "approve" and handling(f)[0] in ("blocked", "question", "info"):
                raise ValueError(handling(f)[1])
        return 200, srv.record_one(d, fid, decision, note[:2000], amount=amt, by=by, via="DAW view")
    if path == "/api/dawreview/apply":
        from hypnomix.core import atomic
        d = srv.scan_dir(srv.need(body, "dir"))
        meta = atomic.load_json(d / "findings.json", {}, warn=False) or {}
        source = Path(str(meta.get("set") or ""))
        if source.suffix.lower() != ".ardour":
            raise ValueError("this scan is not of a HypnoMix Studio session")
        out = out_for(source)
        argv = ["fix", str(d), "--approved", "--out", str(out)]
        srv.run_job("fix", f"Applying approved fixes: {source.name}", [("Writing a new snapshot", argv, True)], d, [source.parent])
        return 200, {"job": srv.JOB["id"], "out": str(out)}
    if path == "/api/dawreview/ab":
        d = srv.scan_dir(srv.need(body, "dir"))
        fid = srv.need(body, "id")
        if not re.fullmatch(r"[\w.:-]{1,200}", fid):
            raise ValueError("id is not a finding id")
        srv.run_job("abset", f"A/B: {fid}", [("Building the before / after pair", ["ab", str(d), "--ids", fid], True)], d)
        return 200, {"job": srv.JOB["id"]}
    if path == "/api/dawreview/abset":
        from hypnomix.core import atomic
        d = srv.scan_dir(srv.need(body, "dir"))
        meta = atomic.load_json(d / "findings.json", {}, warn=False) or {}
        source = Path(str(meta.get("set") or ""))
        if source.suffix.lower() != ".ardour":
            raise ValueError("this scan is not of a HypnoMix Studio session")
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
        return 200, {"choices": AA.save_blind(d, fid, picked, was)}
    return None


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
