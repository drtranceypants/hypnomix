"""What Guided Review really runs (app/guided_review.py decides what to do with it).

  source_of(scan)         the song a scan was made from: the project or audio file, its bounce, its options
  tracks_of(path)         a fingerprint of every track and region of a project, read from the saved file
  bounce_metrics(path)    integrated loudness and true peak of a bounce (EBU R128, read by ffmpeg from the file)
  busy_reason()           why a background scan has to wait: a recording in HypnoDAW, or a held daw.lock
  deep_scan(...)          `hypnomix scan` as a separate low-priority program, into a folder of its own
  remeasure(...)          the same check again on the project as it is now
  jobs on disk            <work>/guided-jobs/<id>.json, so another program can say how a scan is getting on

The project file and its recordings are only ever read, never written. The bounce is read from the snapshot's own copy.
A project is NOT copied: the recordings it points to live beside it, so a copy somewhere else would not find them. What
changed since the snapshot is found by comparing fingerprints, and looked at again before it is suggested.

daw.lock: a script that drives a DAW can keep other work away with an (empty) file at <HypnoMix home>/daw.lock, or at the
path in HYPNOMIX_DAW_LOCK. A background scan waits while it is there and was touched in the last 5 minutes.

  python -m hypnomix.app.guided_hooks --job ID --dir SCAN --mode MODE     the detached worker `review start --background` starts
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

from hypnomix.core import atomic

LOCK_FRESH_S = 300.0                    # a daw.lock nobody touched for longer was forgotten, not held
KEEP_JOBS = 40
COPY_CHUNK = 1 << 20
MODE_GROUPS = {
    "quick_mix": ("mix", "devices", "effects", "stems"),
    "repair": ("clips", "timing", "vocals", "recordings", "noise"),
    "mastering": ("mix",),
}
GROUP_WORDS = {
    "names": "track names", "files": "files", "clips": "clip edits", "timing": "timing", "vocals": "vocals", "effects": "effects",
    "devices": "devices", "mix": "the mix", "recordings": "the recordings", "noise": "noise", "intent": "leftovers in the project",
    "structure": "the project's structure", "stems": "parts that get in each other's way", "mpe": "expressive MIDI",
}


# ---------------------------------------------------------------- the song behind a scan
def source_of(scan_dir):
    """What a scan was made from -> {path, kind, mix, ref, key, backing, changed, groups_done}.
    kind: 'als' | 'project' (REAPER, HypnoDAW, a session export) | 'folder' | 'file' | '' (unknown or gone)."""
    from hypnomix.app import server as S
    from hypnomix.workflow import scan as SC
    sd = Path(scan_dir)
    meta = S.read_scan_json(sd)
    kept = S.read_json(sd / "app-scan.json", {}) or {}
    doc = S.read_json(sd / "findings.json", {}) or {}
    raw = kept.get("source") or meta.get("set") or doc.get("set") or ""

    def audio(k):
        p = Path(str(kept.get(k) or meta.get(k) or "")).expanduser()
        return p if str(p) != "." and p.is_file() else None
    out = {"path": None, "named": str(raw), "kind": "", "mix": audio("mix"), "ref": audio("ref"), "backing": audio("backing"),
           "key": str(kept.get("key") or meta.get("key") or ""), "changed": False,
           "groups_done": [g for g in SC.ALL_GROUPS if (sd / f"{g}.json").is_file()]}
    parts = S.read_json(sd / "stems.json", {}) or {}
    if any("skipped (add --deep" in str(n) for n in parts.get("notes") or []):
        out["groups_done"] = [g for g in out["groups_done"] if g != "stems"]        # written, but the parts were not compared
    p = Path(str(raw)).expanduser() if raw else None
    if p is None or not p.exists():
        return out
    from hypnomix import project as PJ
    daw = PJ.daw_of(p)
    out["path"] = p
    out["kind"] = "als" if daw == "live" else "project" if daw else "folder" if p.is_dir() else "file"
    if out["kind"] == "file" and out["mix"] is None:
        out["mix"] = p                                       # a scanned audio file IS the bounce
    was = meta.get("set_mtime")
    if isinstance(was, (int, float)):
        out["changed"] = abs(project_file(p).stat().st_mtime - float(was)) > 1.0 if daw == "ardour" and p.is_dir() \
            else abs(p.stat().st_mtime - float(was)) > 1.0
    return out


def project_file(path):
    """The file whose time says when a project was last saved (a HypnoDAW session may be given as its folder)."""
    from hypnomix import project as PJ
    p = Path(path)
    if p.is_dir():
        return PJ.ardour_session(p) or PJ.session_info_file(p) or p
    return p


def _plain(o):
    """`o` as plain values only, so that the same project gives the same fingerprint every time it is read."""
    if o is None or isinstance(o, (str, int, float, bool)):
        return o
    if isinstance(o, dict):
        return {str(k): _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(x) for x in o]
    return str(o) if isinstance(o, Path) else type(o).__name__


def _digest(o, n=16):
    return hashlib.sha256(json.dumps(_plain(o), sort_keys=True).encode("utf-8")).hexdigest()[:n]


def _file_mark(path):
    try:
        st = Path(path).stat()
        return [str(path), st.st_size, st.st_mtime_ns]
    except (OSError, TypeError, ValueError):
        return [str(path or ""), "missing"]


def tracks_of(path):
    """[{name, hash, regions: [{id, start, end, hash}]}] of a saved project or a folder of recordings, or None when it
    cannot be read. A region's fingerprint holds its place, gain, fades and the recording it plays (path, size, time)."""
    from hypnomix import project as PJ
    if path is None:
        return None
    p = Path(path)
    try:
        if PJ.daw_of(p) is None:
            files = sorted(p.iterdir()) if p.is_dir() else [p]
            from hypnomix.workflow import scan as SC
            return [{"name": f.name, "hash": _digest(_file_mark(f)), "regions": []} for f in files
                    if f.is_file() and f.suffix.lower() in SC.AUDIO_EXT and not f.name.startswith(".")]
        out = []
        for t in PJ.load(p).tracks:
            regions = []
            for n, c in enumerate(t.clips):
                k = c.take
                mark = [c.name, c.start, c.length, c.gain, c.fade_in, c.fade_out, c.muted, c.stretch_markers, c.warp, c.envelope,
                        [k.offset, k.gain, k.rate, k.section, k.stretch] if k is not None else None,
                        _file_mark(c.path) if c.path else None]
                regions.append({"id": f"{n}", "start": round(float(c.start), 3), "end": round(float(c.end), 3), "hash": _digest(mark, 12)})
            head = [t.name, t.kind, t.volume, t.pan, t.muted, t.polarity, t.active,
                    [[d.name, d.on, d.params] for d in t.devices], t.envelopes, regions]
            out.append({"name": t.name, "hash": _digest(head), "regions": regions})
        return out
    except Exception:                       # damaged, being saved right now, a kind that cannot be read: no fingerprint
        return None


def bounce_metrics(path):
    """{true_peak_dbtp, integrated_lufs} of a bounce, measured now, or {} when it cannot be (no file, no ffmpeg)."""
    if not path or not Path(path).is_file():
        return {}
    try:
        from hypnomix.ears import measure as M
        m = M.ffmpeg_ebur128(path)
    except Exception:
        return {}
    return {k: m[k] for k in ("true_peak_dbtp", "integrated_lufs") if isinstance(m.get(k), (int, float))}


def copy_in_pieces(src, dst):
    """Copy a file a piece at a time, under a temporary name until it is whole. OSError when it cannot be."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    try:
        with open(src, "rb") as a, open(part, "wb") as b:
            shutil.copyfileobj(a, b, COPY_CHUNK)
        atomic.replace(part, dst)
    except OSError:
        try:
            part.unlink()
        except OSError:
            pass
        raise
    return dst


# ---------------------------------------------------------------- when to wait
def lock_path():
    raw = os.environ.get("HYPNOMIX_DAW_LOCK")
    if raw:
        return Path(raw).expanduser()
    return Path(os.environ.get("HYPNOMIX_HOME", "~/.hypnomix")).expanduser() / "daw.lock"


def lock_held(path):
    try:
        return path is not None and (time.time() - Path(path).stat().st_mtime) < LOCK_FRESH_S
    except OSError:
        return False


def is_recording():
    """True while HypnoDAW's engine, connected to this app, is recording (or Follow Live is). The command line has no
    engine connection of its own: there, only daw.lock is known."""
    try:
        from hypnomix.app import daw_tempo_map as TMAP
        if TMAP._LIVE.get("active") and TMAP._LIVE.get("recording"):
            return True
        from hypnomix.app import chat as CH, daw as DW
        if not DW.ENGINE.connected():
            return False
        st = CH._engine_read("transport_get_state", {}, timeout=2) or {}
        return bool(st.get("rolling") and st.get("recordEnabled"))
    except Exception:
        return False


def busy_reason(is_recording_fn=None, lock=None):
    """'' when a background scan may run, else why it waits, in words for the job's note."""
    if (is_recording_fn or is_recording)():
        return "Waiting: you are recording"
    if lock_held(lock):
        return f"Waiting: another program is using the DAW ({Path(lock).name})"
    return ""


# ---------------------------------------------------------------- running a real scan
class Found(list):
    """The findings of a background scan, and what it did: `groups` that ran, `failed` ones, `why` when nothing could run,
    `changed` when the project was saved again after the first scan."""
    groups: tuple = ()
    failed: tuple = ()
    why: str = ""
    changed: bool = False


def groups_for(src, mode):
    """The checks a background scan runs for this source and mode, in the scan's own names."""
    from hypnomix.workflow import scan as SC, scan_project as SP
    mine = {"als": SC.GROUPS, "project": SP.GROUPS, "folder": SC.FOLDER_GROUPS, "file": SC.FILE_GROUPS}.get(src["kind"], [])
    if mode in MODE_GROUPS:
        want = [g for g in mine if g in MODE_GROUPS[mode]]
    elif src["changed"]:
        want = list(mine)                                    # saved again since the scan: every check, on the song as it is now
    else:                                                    # what the first scan left out
        want = [g for g in mine if g not in src["groups_done"]]
    if src["mix"] is None and src["kind"] in ("als", "project"):
        want = [g for g in want if g != "mix"]               # there is no bounce to measure
    return want


def _suspend(p, stop):
    """Hold (or let go of) a scan and everything it started. False where the system cannot (Windows)."""
    if os.name == "nt":
        return False
    try:
        os.killpg(p.pid, signal.SIGSTOP if stop else signal.SIGCONT)
        return True
    except (ProcessLookupError, PermissionError, OSError):
        return False


def _paused(job):
    go = getattr(job, "_go", None)
    return go is not None and not go.is_set()


def run_scan(source, groups, out, job, *, mix=None, ref=None, backing=None, key="", deep=False, hold=None, lo=10, hi=80, words=""):
    """`hypnomix scan SOURCE --only …` into `out`, as its own low-priority program -> its findings.json. Held while the job is
    paused or `hold()` gives a reason; ended, with everything it started, when the job is cancelled. RuntimeError when it fails."""
    from hypnomix.app import server as S
    argv = ["scan", str(source), "--out", str(out), "--jobs", "2"]
    for g in groups:
        argv += ["--only", g]
    for flag, v in (("--mix", mix), ("--ref", ref), ("--backing", backing), ("--key", key)):
        if v:
            argv += [flag, str(v)]
    if deep:
        argv.append("--deep")
    p = S.popen_job(argv, low=True)
    _RUNNING.add(p)
    lines: queue.Queue = queue.Queue()

    def read():
        with p.stdout:
            for ln in p.stdout:
                lines.put(ln.rstrip())
        lines.put(None)
    threading.Thread(target=read, daemon=True, name="hypnomix-guided-scan").start()
    done, last, held, why, looked, ended = [], [], False, "", 0.0, False

    def note():
        left = [GROUP_WORDS.get(g, g) for g in groups if g not in done]
        text = f"Checking {', '.join(left[:3])}{'…' if len(left) > 3 else ''}" if left else "Putting the findings together"
        job.progress(lo + (hi - lo) * len(done) / max(1, len(groups)), note=f"{words}{text} ({len(done)} of {len(groups)} done)")
    note()
    try:
        while not ended:
            if getattr(job, "cancelled", False):
                job.check()                                  # raises Cancelled
            if hold is not None and time.monotonic() - looked > 1.0:
                why, looked = hold(), time.monotonic()
            want = bool(why) or _paused(job)
            if want != held:
                _suspend(p, want)
                held = want
                if want and why:
                    job.progress(note=why)
                elif not want:
                    note()
            try:
                ln = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            while True:
                if ln is None:
                    ended = True
                    break
                m = re.match(r"^\s{1,4}([a-z]+)\s+\d+ findings\s+\(", ln)
                if m and m[1] in groups and m[1] not in done:
                    done.append(m[1])
                    note()
                if ln.strip():
                    last = (last + [ln.strip()])[-5:]
                try:
                    ln = lines.get_nowait()
                except queue.Empty:
                    break
        code = p.wait()
        _RUNNING.discard(p)
    except BaseException:
        S.kill_tree(p)
        _suspend(p, False)                                   # a held program only ends once it may go on
        try:
            p.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
                p.wait(timeout=2.0)
            except (OSError, subprocess.SubprocessError):
                pass
        except OSError:
            pass
        _RUNNING.discard(p)
        raise
    doc = atomic.load_json(Path(out) / "findings.json", None, warn=False)
    if code != 0 or not isinstance(doc, dict):
        raise RuntimeError((last[-1] if last else f"the scan ended with code {code}")[:200])
    return doc


_RUNNING: set = set()                   # the scans of this program: they end with it


@atexit.register
def _end_scans():
    from hypnomix.app import server as S
    for p in list(_RUNNING):
        S.kill_tree(p)
        _suspend(p, False)


def _rmtree_retry(path, attempts=30, delay=0.05):
    """Remove a scratch folder, retrying briefly while a terminated subprocess tree releases file handles on Windows."""
    p = Path(path)
    for i in range(max(1, int(attempts))):
        if not p.exists():
            return
        try:
            shutil.rmtree(p)
            return
        except FileNotFoundError:
            return
        except OSError:
            if i + 1 < attempts:
                time.sleep(delay)
    shutil.rmtree(p, ignore_errors=True)


def _failed(doc, groups):
    notes = [str(n) for n in doc.get("notes") or []]
    return tuple(g for g in groups if any(n.startswith(f"{g}: failed (") for n in notes))


def deep_scan(scan_dir, snapshot, job, mode="deep", hold=None):
    """The background scan itself -> Found. Nothing is made up: with no song to read it says why and finds nothing."""
    src = source_of(scan_dir)
    bounce = Path(snapshot["bounce_path"]) if (snapshot or {}).get("bounce_path") else None
    bounce = bounce if bounce and bounce.is_file() else None
    out = Found()
    if src["kind"] == "" and bounce:                         # the project is gone, its bounce is still here
        src.update(path=bounce, kind="file", mix=bounce, groups_done=[])
    if src["kind"] == "":
        out.why = f"the song it was made from is not there any more ({Path(src['named']).name})" if src["named"] \
            else "this scan does not say which song it was made from"
        return out
    if src["kind"] == "file":
        if bounce is None:
            out.why = (snapshot or {}).get("bounce_error") or "the audio file could not be copied for the scan"
            return out
        src["path"] = bounce
    elif src["mix"] is not None and bounce is None:
        src["mix"] = None                                    # never the live bounce: it may be written again while it is read
    groups = groups_for(src, mode)
    if not groups:
        out.why = "it needs a bounce of the mix, and this scan has none" if mode == "mastering" else "the first scan already ran every check"
        return out
    project = src["kind"] in ("als", "project")
    work = Path(scan_dir) / "guided_deep" / uuid.uuid4().hex[:8]
    try:
        doc = run_scan(src["path"], groups, work, job, mix=bounce if project and src["mix"] else None,
                       ref=src["ref"] if project else None, backing=src["backing"] if project else None,
                       key=src["key"] if project else "", deep=project and "stems" in groups, hold=hold)
    finally:
        _rmtree_retry(work)
    out.extend(f for f in doc.get("findings") or [] if isinstance(f, dict))
    out.groups, out.failed, out.changed = tuple(groups), _failed(doc, groups), src["changed"]
    return out


def remeasure(scan_dir, finding, job, cache, hold=None):
    """The check that made `finding`, run again on the project as it is now -> what it says there: {"exists": False} when it
    does not find it any more, None when it could not be run (the caller says so; nothing is claimed). One run per check."""
    from hypnomix.workflow import scan as SC
    raw = finding.get("raw") or {}
    group = str(raw.get("group") or "")
    src = source_of(scan_dir)
    if src["kind"] not in ("als", "project", "folder") or not group:
        return None
    if group not in cache:
        cache[group] = None
        work = Path(scan_dir) / "guided_deep" / uuid.uuid4().hex[:8]
        try:
            doc = run_scan(src["path"], [group], work, job, mix=None, ref=src["ref"] if src["kind"] != "folder" else None,
                           deep=src["kind"] != "folder" and group == "stems", hold=hold, lo=86, hi=98, words="You edited this since: ")
            if not _failed(doc, [group]):
                cache[group] = [f for f in doc.get("findings") or [] if isinstance(f, dict)]
        except (RuntimeError, OSError):
            pass
        finally:
            shutil.rmtree(work, ignore_errors=True)
    if cache[group] is None:
        return None
    for f in cache[group]:
        if SC.identity(f) == SC.identity(raw) and SC._near(raw.get("where"), f.get("where")) is not None:
            return {"title": f.get("problem"), "why": f.get("fix") or f.get("problem"), "where": f.get("where"),
                    "severity": f.get("severity"), "raw": f}
    return {"exists": False}


# ---------------------------------------------------------------- jobs on disk
def jobs_dir():
    from hypnomix.app import server as S
    return Path(S.work()) / "guided-jobs"


def new_job_id():
    return "gr" + uuid.uuid4().hex[:8]


def pid_alive(pid):
    from hypnomix.app import engine_addon as EA
    try:
        return bool(EA._pid_alive(int(pid)))
    except (TypeError, ValueError):
        return False


def write_job(doc):
    """Keep a job's state where any program can read it. Never stops the job: a full disk only means nobody else sees it."""
    try:
        d = jobs_dir()
        d.mkdir(parents=True, exist_ok=True)
        atomic.write_text(d / f"{doc['id']}.json", json.dumps(dict(doc, updated_at=time.time()), indent=1), backup=False)
        old = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-KEEP_JOBS]
        for p in old:
            p.unlink()
    except OSError:
        pass


def read_job(jid):
    """A job's state from disk, or None. One whose program is gone without saying how it ended is reported as failed."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(jid or "")):
        return None
    doc = atomic.load_json(jobs_dir() / f"{jid}.json", None, warn=False)
    if not isinstance(doc, dict) or doc.get("id") != jid:
        return None
    if doc.get("state") in ("run", "paused") and not pid_alive(doc.get("pid")):
        doc.update(state="failed", left=None, note="", line=f"{doc.get('label') or 'The scan'}: it stopped before it was finished")
    return doc


def spawn_worker(jid, scan_dir, mode):
    """Start the detached program that runs one background scan and outlives this command -> its process id."""
    from hypnomix.app import server as S
    env = S.cli_env()
    env["HYPNOMIX_APP_HOME"] = str(S.work())                 # the same work folder, wherever this program got it from
    kw = dict(cwd=str(S.work()), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, close_fds=True)
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0)
    else:
        kw["start_new_session"] = True
    p = subprocess.Popen([sys.executable, "-m", "hypnomix.app.guided_hooks", "--job", jid, "--dir", str(scan_dir), "--mode", mode], **kw)
    threading.Thread(target=p.wait, daemon=True).start()     # no zombie while this program is still running
    return p.pid


def main():
    ap = argparse.ArgumentParser(prog="python -m hypnomix.app.guided_hooks", description="The worker of `hypnomix review start --background`.")
    ap.add_argument("--job", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--mode", default="deep")
    a = ap.parse_args()
    from hypnomix.app import guided_review as GR
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(a.job or "")):
        print(f"invalid --job id: {a.job!r}", file=sys.stderr)
        sys.exit(2)
    mode = str(a.mode or "").strip().lower()
    if mode not in (set(GR.DEEPER_MODES) | {"deep"}):
        print(f"invalid --mode: {a.mode!r}", file=sys.stderr)
        sys.exit(2)
    try:
        sd = GR._resolve_scan_dir(a.dir)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    if not sd:
        print("refusing directory: not one of this app's scan folders", file=sys.stderr)
        sys.exit(2)
    GR.run_worker(a.job, sd, mode)


if __name__ == "__main__":
    main()
