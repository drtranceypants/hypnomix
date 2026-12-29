"""HypnoDAW · split the stems of many clips or files, one after another.

The split itself is hypnomix/app/daw_stems.py, unchanged: this is the queue in front of it. A batch belongs to the app, not
to the page: it goes on through a reload, and what was finished is kept through a restart (one small file for each batch in
<app folder>/stem-batches). The card in the chat, with Pause and Cancel, is a chat_jobs job.

  POST /api/daw/separate-stems/batch            {items: [...], mode, session_dir}   start (or add to the running queue)
                                                {..., check: true}                  only say what it would need
  GET  /api/daw/separate-stems/batch[?id=]      the batches that are not settled yet, or one of them
  POST /api/daw/separate-stems/batch/<action>   {id, item?}: pause, resume, cancel, retry, dismiss,
                                                claim (this page puts the finished stems into the song) and placed
                                                (more: true while it goes on with the next clip)

An item: {path, paths?, name?, clip_id?, track_id?, source_offset_s?, length_s?, start_beat?, clip_role?, mode?}. A path that is a
folder stands for the audio files in it. The page puts the stems on tracks (js/stem_batch.js), as one Undo.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
import uuid
from pathlib import Path

from hypnomix.app import daw_stems as DS

MAX_ITEMS = 200
KEEP_DAYS = 14                       # a batch nobody came back to; its stems stay in the song's folder
CLAIM_S = 15 * 60.0                  # how long one page may take to put the stems into the song before another may try
SPARE_BYTES = 500_000_000            # always left free on the disk
STEM_BYTES_PER_S = 44100 * 2 * 4     # a stem is written as 44.1 kHz stereo, 32-bit float
OPEN = ("run", "paused")

_LOCK = threading.RLock()
_TURN = threading.Lock()             # one split at a time, also with two songs in the queue
_BATCHES: dict[str, dict] = {}
_LOADED: list = []                   # the folder the batches were read from
_CLOSING = threading.Event()


class NeedsExtra(RuntimeError):
    """The splitting models are not installed."""


# ---------- kept on disk ----------
def _folder():
    from hypnomix.app import server as S
    return S.work() / "stem-batches"


def _save(b):
    from hypnomix.core import atomic
    try:
        atomic.write_text(_folder() / f"{b['id']}.json", json.dumps(b, indent=1), backup=False)
    except OSError:
        pass                         # a full disk stops nothing: only a restart would not know this batch


def _forget(b):
    _BATCHES.pop(b["id"], None)
    try:
        (_folder() / f"{b['id']}.json").unlink()
    except OSError:
        pass


def _load():
    """The batches an earlier run of the app left, once. One that was still going is `stopped`: it goes on only when asked.
    A file that is not a whole batch (damaged, or written by hand) is dropped: one bad file never stops the others loading."""
    with _LOCK:
        d = _folder()
        if _LOADED == [d]:
            return
        _LOADED[:] = [d]
        _BATCHES.clear()
        try:
            files = sorted(d.glob("*.json"))
        except OSError:
            files = []
        for f in files:
            try:
                b = json.loads(f.read_text(encoding="utf-8"))
                old = time.time() - float(b["created"]) > KEEP_DAYS * 86400
                if not (f.stem == b["id"] and isinstance(b["state"], str) and isinstance(b["items"], list)
                        and all(isinstance(it, dict) and isinstance(it.get("state"), str) for it in b["items"])):
                    raise ValueError("not a whole batch")       # an explicit check: `python -O` drops an assert
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                old = True
            if old:
                try:
                    f.unlink()
                except OSError:
                    pass
                continue
            for k, v in (("session_dir", ""), ("mode", ""), ("error", ""), ("job", ""), ("left", None)):
                b.setdefault(k, v)
            if b["state"] in OPEN:
                b["state"] = "stopped"
            for it in b["items"]:
                for k, v in _ITEM_DEFAULTS.items():             # a field an older version did not write: view() reads them all
                    it.setdefault(k, list(v) if isinstance(v, list) else v)
                if it["state"] == "running":
                    it.update(state="waiting", pct=0)
            b.update(claim=None, earlier=True)
            _BATCHES[b["id"]] = b
            if b.get("session_dir"):
                DS.sweep_unfinished(Path(b["session_dir"]) / "stems")


_ITEM_DEFAULTS = dict(id="", name="Clip", clip_id="", track_id="", start_beat=None, clip_role="", mode="4stem", path="", paths=[],
                      offset_s=0.0, length_s=None, skip_stage1=False, seconds=0.0, pct=0, error="", stems=[], placed=False)


# ---------- what a clip needs ----------
def _seconds(path):
    """How long an audio file is. Unknown (a format only the splitter reads): a guess from its size that is never too low."""
    shape = DS._wav_shape(Path(path))
    if shape:
        return shape[0]
    try:
        return Path(path).stat().st_size / 12000.0       # as if it were a 96 kbit/s file
    except OSError:
        return 0.0


def _room(it):
    """Bytes one split needs: its stems, the copy the song makes of each, and the files in between."""
    spec = DS.STEM_MODES[it["mode"]]
    one = it["seconds"] * STEM_BYTES_PER_S
    between = 4 if spec.get("cascade_from") and not it["skip_stage1"] else 0
    return int(one * (2 * len(spec["roles"]) + between + 1))


def _free(folder):
    from hypnomix.core.tmp import _free as free
    return free(folder)


def _size(n):
    from hypnomix.core.tmp import gb
    return gb(n)


def _same_source(it):
    """Items with another answer here cannot be the same audio (nothing is read yet)."""
    try:
        sizes = [Path(p).stat().st_size for p in it["paths"]]
    except OSError:
        sizes = [it["id"]]
    return (it["mode"], it["skip_stage1"], round(it["offset_s"], 3), round(it["length_s"] or 0, 3), sizes)


def _digest(it):
    h = hashlib.sha256()
    for p in it["paths"]:
        with open(p, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        h.update(b"|")
    return h.hexdigest()


def _folder_files(folder):
    out = sorted((p for p in folder.iterdir()
                  if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in DS.AUDIO_EXTENSIONS),
                 key=lambda p: p.name.casefold())
    if not out:
        raise DS.PathValidationError(f"there are no audio files in the folder {folder.name}")
    return out


def _text(v, limit=120):
    return re.sub(r"\s+", " ", v).strip()[:limit] if isinstance(v, str) else ""


def _number(v):
    try:
        v = float(v)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _item(raw, mode, sdir, engine):
    """One line of the queue. Its file is looked up now, so a clip without one says so in the list and stops nothing."""
    path = raw.get("path")
    it = dict(id=uuid.uuid4().hex[:8], name=_text(raw.get("name")), clip_id=_text(raw.get("clip_id")),
              track_id=_text(raw.get("track_id")), start_beat=_number(raw.get("start_beat")), clip_role=_text(raw.get("clip_role")),
              mode=_text(raw.get("mode")).lower() or mode, path=str(path or ""), paths=[], offset_s=0.0, length_s=None, skip_stage1=False,
              seconds=0.0, state="waiting", pct=0, error="", stems=[], placed=False)
    it["name"] = it["name"] or Path(it["path"]).stem or "Clip"
    if it["mode"] not in DS.STEM_MODES:
        raise DS.PathValidationError(f"unknown way to split: {it['mode']}")
    it["skip_stage1"] = bool(it["clip_role"]) and it["clip_role"] == DS.STEM_MODES[it["mode"]].get("stage1_role")
    try:
        src = DS.resolve_audio_path(path, session_dir=sdir, engine=engine)
        part = DS._requested_clip_part(raw, src, sdir, engine) or {}
        it["paths"] = [str(p) for p in part.get("paths") or [src]]
        it["path"] = str(src)
        it["offset_s"], it["length_s"] = float(part.get("offset_s") or 0.0), part.get("length_s")
        left = max(0.0, _seconds(src) - it["offset_s"])
        it["seconds"] = round(min(left, it["length_s"]) if it["length_s"] else left, 3)
    except (DS.PathValidationError, DS.AudioNotFoundError, OSError) as e:
        it.update(state="failed", error=_plain(e, it))
    return it


def _items(body, sdir, engine):
    raws = body.get("items")
    if not isinstance(raws, list) or not raws or not all(isinstance(r, dict) for r in raws):
        raise DS.PathValidationError("choose at least one audio clip or file")
    mode = _text(body.get("mode")).lower() or "4stem"
    out = []
    for raw in raws:
        p = DS._expand(str(raw.get("path") or ""), "path")     # "~nosuchuser/a.wav" is a bad request, not a crash
        if p.is_absolute() and ".." not in p.parts and p.is_dir():
            files = _folder_files(p)
            if len(out) + len(files) > MAX_ITEMS:               # said before a single file of a big folder is read
                raise DS.PathValidationError(f"that is more than {MAX_ITEMS} clips: split them in smaller groups")
            out += [_item({"path": str(f), "start_beat": raw.get("start_beat")}, mode, sdir, engine) for f in files]
        else:
            out.append(_item(raw, mode, sdir, engine))
        if len(out) > MAX_ITEMS:
            raise DS.PathValidationError(f"that is more than {MAX_ITEMS} clips: split them in smaller groups")
    return out


def _plain(e, it):
    s = str(e).strip() or type(e).__name__
    s = re.sub(r"^Stem separation (?:failed|error): ", "", s)
    said = re.match(r"stems-split failed \((.*)\)$", s, re.S)     # the splitter's last lines: its progress says nothing here
    if said:
        lines = [x for x in said[1].split(" | ") if not re.match(r"\s*segment\s+\d+", x)]
        s = "the splitter stopped: " + re.sub(r"^error: ", "", " · ".join(lines)) if lines else "the splitter stopped before it was done"
    if isinstance(e, DS.AudioNotFoundError):
        s = "its audio file is not there any more"
    return s[:1].upper() + s[1:300]


def _missing(modes):
    """Why the models for one of `modes` cannot run here, or ""."""
    if DS.active_backend(fresh=True) == "none":
        return DS.missing_extra_message(min(modes, key=lambda m: (DS.STEM_MODES[m].get("stage") != 2, m)))   # the one that needs most
    for m in modes:
        if DS.STEM_MODES[m].get("stage") == 2:
            why = DS._stage2_unavailable_reason(m)
            if why:
                return why
    return ""


def _needs(items, sdir):
    """{need, free, enough, message}: the room on the disk for everything that is still to be split."""
    seen, need = [], 0
    for it in items:
        if it["state"] in ("waiting", "running"):
            key = _same_source(it)
            stems = len(DS.STEM_MODES[it["mode"]]["roles"])
            need += _room(it) if key not in seen else int(it["seconds"] * STEM_BYTES_PER_S * stems)    # only the song's copies
            seen.append(key)
    folder = sdir or (Path(items[0]["path"]).parent if items else Path.home())
    free = _free(folder)
    enough = free is None or need + SPARE_BYTES <= free
    n = sum(1 for it in items if it["state"] in ("waiting", "running"))
    what = "this clip" if n == 1 else f"these {n} clips"
    return dict(need=need, free=free, enough=enough, need_text=_size(need), free_text=_size(free) if free is not None else "",
                message="" if enough else
                f"Splitting {what} needs about {_size(need + SPARE_BYTES)} of free space, and this disk has {_size(free)} left. "
                "Free up some space, or choose fewer clips. Nothing was changed.")


# ---------- the queue ----------
def _count(b, *states):
    return sum(1 for it in b["items"] if it["state"] in states)


def _pct(b):
    """How far the whole batch is, by the length of its clips."""
    whole = sum(max(1.0, it["seconds"]) for it in b["items"]) or 1.0
    done = sum(max(1.0, it["seconds"]) * (it["pct"] / 100.0 if it["state"] in ("waiting", "running") else 1.0) for it in b["items"])
    return round(100.0 * done / whole, 1)


def _job(b):
    from hypnomix.app import chat_jobs as J
    return J.JOBS.get(b.get("job") or "") or _QUIET.get(b.get("job") or "")


_QUIET: dict = {}                    # jobs without a card: the chat could not be opened


def view(b):
    j = _job(b)
    state = b["state"]
    if state == "run" and j is not None and j.state == "paused":
        state = "paused"
    out = {k: b.get(k) for k in ("id", "created", "session_dir", "mode", "error", "job")}
    out.update(ok=True, state=state, pct=_pct(b), left=b.get("left"), total=len(b["items"]),
               done=_count(b, "done"), failed=_count(b, "failed"), waiting=_count(b, "waiting"),
               stopping=bool(j is not None and j.cancelled and b["state"] in OPEN),
               missing_ml=bool(b.get("missing_ml")), earlier=bool(b.get("earlier")),
               to_place=sum(1 for it in b["items"] if it["state"] == "done" and not it["placed"]),
               items=[{k: it[k] for k in ("id", "name", "clip_id", "track_id", "start_beat", "clip_role", "mode", "path",
                                          "offset_s", "length_s", "seconds", "state", "pct", "error", "stems", "placed")} for it in b["items"]])
    return out


def _settled(b):
    """Nothing left to do or to tell: every stem is in the song and nothing failed."""
    return b["state"] not in OPEN and all(it["placed"] or it["state"] == "cancelled" for it in b["items"])


def _split(b, it, job, rate):
    """Split one item (it is `running`). Its stems, or an exception with words for the person."""
    twins = [o for o in b["items"] if o is not it and o["state"] == "done" and _same_source(o) == _same_source(it)]
    if twins:
        mine = _digest(it)
        for o in twins:
            if all(Path(st["path"]).is_file() for st in o["stems"]) and _digest(o) == mine:
                return [dict(st, name=f"{it['name']} · {st['label']}") for st in o["stems"]]
    sdir = Path(b["session_dir"]) if b["session_dir"] else None
    room = _needs([it], sdir)
    if not room["enough"]:
        raise RuntimeError(f"The disk is too full for this one: it needs about {_size(room['need'] + SPARE_BYTES)} and "
                           f"{_size(room['free'])} is left")
    whole = len(it["paths"]) == 1 and not it["offset_s"] and not it["length_s"]
    part = None if whole else dict(paths=[Path(p) for p in it["paths"]], offset_s=it["offset_s"], length_s=it["length_s"])
    s = DS.start_separation_job(it["path"], mode=it["mode"], session_dir=sdir, clip_name=it["name"],
                                skip_stage1=it["skip_stage1"], **({"clip_part": part} if part else {}))
    jid, t0, told = s["job_id"], time.monotonic(), None
    try:
        while s["status"] in ("queued", "running"):
            if job.cancelled or _CLOSING.is_set():
                DS.cancel_job(jid)
            time.sleep(0.15)
            s = DS.get_job_status(jid) or dict(s, status="error", error="The split was lost")
            with _LOCK:
                it["pct"] = round(100 * float(s.get("progress") or 0))
            b["left"] = _left(b, it, rate, time.monotonic() - t0)
            now = (it["pct"], b["left"], job.state)
            if now != told:                              # every word goes to the chat's card: only when there is news
                told = now
                _tell(b, it, job)
    finally:
        end = time.monotonic() + 30                      # its half files are gone when its thread is: only then the next one
        while jid in DS._CANCEL_EVENTS and time.monotonic() < end:
            time.sleep(0.05)
    if s["status"] == "done":
        rate.append((time.monotonic() - t0, max(1.0, it["seconds"])))
        return s["stems"]
    if s.get("missing_ml"):
        raise NeedsExtra(s.get("error") or DS.missing_extra_message(it["mode"]))
    raise RuntimeError(s.get("error") or "The split did not work")


def _left(b, it, rate, spent):
    """Seconds to go, from how long the finished clips took; None before the first is done."""
    if not rate:
        return None
    per = sum(t for t, _ in rate) / sum(n for _, n in rate)
    todo = sum(max(1.0, o["seconds"]) for o in b["items"] if o["state"] == "waiting")
    return round(per * todo + max(0.0, per * max(1.0, it["seconds"]) - spent))


def _tell(b, it, job):
    n = len(b["items"]) - _count(b, "waiting")
    paused = job.state == "paused"
    job.progress(_pct(b), left=b.get("left"), note=f"{n} of {len(b['items'])} · {it['name']}" + (" · pausing after this one" if paused else ""))


def _end_line(b):
    done, failed = _count(b, "done"), _count(b, "failed")
    line = f"The stems of {done} clip{'s are' if done != 1 else ' are'} ready" if done else "No stems were made"
    if failed:
        names = [it["name"] for it in b["items"] if it["state"] == "failed"]
        line += f". {failed} did not work: {', '.join(names[:3])}{' and more' if failed > 3 else ''}"
    return line


def _take_turn(job):
    """Wait for the one split at a time; another song's splits go first. Pause and Cancel are heard while waiting."""
    while True:
        job.check()
        if _TURN.acquire(timeout=0.2):
            return True


def _run(b, job):
    from hypnomix.app.chat_jobs import Cancelled
    rate = []
    state = "done"
    held = False
    try:
        held = _take_turn(job)
        while True:
            if job.state == "paused":                    # a paused batch does not keep another song's batch waiting
                _TURN.release()
                held = False
                held = _take_turn(job)
            job.check()
            with _LOCK:
                it = next((x for x in b["items"] if x["state"] == "waiting"), None)
                if it is None or _CLOSING.is_set():
                    b["state"] = "stopped" if it is not None else "done"    # under the lock: a clip added now starts a new run
                    state = b["state"]
                    break
                it.update(state="running", pct=0, error="")
                _save(b)
            _tell(b, it, job)
            try:
                stems = _split(b, it, job, rate)
                with _LOCK:
                    it.update(state="done", pct=100, stems=stems, placed=False)
            except Exception as e:                       # one bad file never stops the rest
                with _LOCK:
                    if _CLOSING.is_set() or job.cancelled:
                        it.update(state="waiting", pct=0)
                    elif isinstance(e, NeedsExtra):      # ... but every other one would say the same
                        it.update(state="waiting", pct=0)
                        b.update(error=str(e), missing_ml=True, state="stopped")
                        raise
                    else:
                        it.update(state="failed", pct=0, error=_plain(e, it))
            with _LOCK:
                _save(b)
    except Cancelled:
        state = "cancelled"
        with _LOCK:
            for it in b["items"]:
                if it["state"] in ("waiting", "running"):
                    it.update(state="cancelled", pct=0)
        raise
    except NeedsExtra:
        state = "stopped"
        raise
    except BaseException as e:
        state = "stopped"
        b["error"] = _plain(e, {})
        raise
    finally:
        if held:
            _TURN.release()
        with _LOCK:
            if b["job"] == job.id:                       # else: a retry has started it again already
                for it in b["items"]:
                    if it["state"] == "running":         # stopped before its split ended: it waits for Resume, never stuck
                        it.update(state="waiting", pct=0)
                b["state"], b["left"] = state, None
                if state == "cancelled" and not _count(b, "done", "failed"):
                    _forget(b)
                else:
                    _save(b)
    return _end_line(b)


def _go(b):
    """Start (or start again) working through the waiting items of `b`."""
    from hypnomix.app import chat_jobs as J
    ready = threading.Event()

    def run(job):
        ready.wait(10)                                   # `b` knows its job before the first line of it runs
        return _run(b, job)

    b.update(state="run", error="", missing_ml=False, claim=None, earlier=False)
    try:
        j = J.start("Splitting stems", run, pausable=True)
    except Exception:                                    # no chat to put a card in (a folder that cannot be written): split anyway
        from hypnomix.app.guided_review import _start_headless_job
        j = _start_headless_job("Splitting stems", run)
        _QUIET[j.id] = j
    b["job"] = j.id
    _save(b)
    ready.set()
    return b


def start(body, engine=None):
    sdir = DS._normalize_session_dir(session_dir=body.get("session_dir"), engine=engine)
    items = _items(body, sdir, engine)
    missing = _missing({it["mode"] for it in items})
    where = str(sdir) if sdir else ""
    with _LOCK:
        going = next((b for b in _BATCHES.values() if b["state"] in OPEN and b["session_dir"] == where
                      and not (_job(b) is None or _job(b).cancelled)), None)
        if going:                                        # the same clip twice in the queue is a second click, not a wish
            queued = [(o["clip_id"], o["mode"]) for o in going["items"] if o["clip_id"] and o["state"] in ("waiting", "running")]
            items = [it for it in items if (it["clip_id"], it["mode"]) not in queued]
        good = [it for it in items if it["state"] == "waiting"]
        room = _needs((going["items"] if going else []) + items, sdir)
        if body.get("check"):
            return 200, dict(room, ok=True, missing_ml=bool(missing), missing=missing, count=len(items),
                             items=[{k: it[k] for k in ("name", "path", "seconds", "error")} for it in items])
        if missing:
            return 200, dict(ok=False, missing_ml=True, error=missing)
        if not good:
            return 400, dict(ok=False, error=items[0]["error"] if items else "Those clips are in the queue already")
        if not room["enough"]:
            return 200, dict(ok=False, no_room=True, error=room["message"], need=room["need"], free=room["free"])
        if going:
            if len(going["items"]) + len(items) > MAX_ITEMS:   # the running queue has the same limit as one request
                return 400, dict(ok=False, error=f"The queue would have more than {MAX_ITEMS} clips: add them when it is shorter.")
            going["items"] += items
            _save(going)
            return 200, dict(view(going), added=len(items))
        b = dict(id=uuid.uuid4().hex[:12], created=time.time(), session_dir=where, mode=items[0]["mode"], state="run",
                 error="", missing_ml=False, left=None, job="", claim=None, items=items)
        _BATCHES[b["id"]] = b
        return 200, dict(view(_go(b)), added=len(items))


def _again(b, ids=None):
    """Put failed items (all, or those in `ids`) and everything that still waits back to work."""
    with _LOCK:
        for it in b["items"]:
            if it["state"] == "failed" and (ids is None or it["id"] in ids):
                it.update(state="waiting", pct=0, error="")
        if b["state"] not in OPEN and _count(b, "waiting"):
            missing = _missing({it["mode"] for it in b["items"] if it["state"] == "waiting"})
            if missing:
                b.update(state="stopped", error=missing, missing_ml=True)
                _save(b)
                return 200, dict(ok=False, missing_ml=True, error=missing)
            _go(b)
    return 200, view(b)


def act(action, body):
    from hypnomix.app import chat_jobs as J
    with _LOCK:
        b = _BATCHES.get(str(body.get("id") or ""))
        if b is None and action == "placed":                 # its last clip came in: nothing was left to remember
            return 200, dict(ok=True)
        if b is None:
            return 404, dict(ok=False, error="That list of splits is gone.")
        ids = [str(x) for x in body["items"]] if isinstance(body.get("items"), list) else None
        j = _job(b)
        going = b["state"] in OPEN and j is not None
        if action == "retry":
            return _again(b, [str(body["item"])] if body.get("item") else ids)
        if action == "resume" and not going:
            return _again(b, [])
        if action in ("pause", "resume", "cancel") and going:
            if j.id in J.JOBS:
                try:
                    J.press(j.id, action)
                except ValueError:
                    pass                                 # it ended a moment ago
            elif action == "cancel":
                j._stop = True
                j._go.set()
            else:
                j.state = "paused" if action == "pause" else "run"
                (j._go.clear if action == "pause" else j._go.set)()
            return 200, view(b)
        if action == "cancel" and b["state"] == "stopped":     # it was not going on any more: only its finished stems are left
            for it in b["items"]:
                if it["state"] == "waiting":
                    it["state"] = "cancelled"
            b.update(state="cancelled", error="", missing_ml=False)
            _forget(b) if _settled(b) else _save(b)
            return 200, view(b)
        if action == "claim":
            who, held = str(body.get("page") or ""), b.get("claim")
            if going:
                return 409, dict(ok=False, error="The splits are still going.")
            if held and held[0] != who and time.time() - held[1] < CLAIM_S:
                return 200, dict(ok=True, mine=False)
            b["claim"] = [who, time.time()]
            return 200, dict(view(b), mine=True)
        if action == "placed":
            for it in b["items"]:
                if it["state"] == "done" and (ids is None or it["id"] in ids):
                    it["placed"] = True
            if not body.get("more"):
                b["claim"] = None
            elif b.get("claim"):                             # this page goes on with the next clip
                b["claim"][1] = time.time()
            if _settled(b):
                _forget(b)
            else:
                _save(b)
            return 200, view(b)
        if action == "dismiss":
            if going:
                return 409, dict(ok=False, error="The splits are still going.")
            _forget(b)
            return 200, dict(ok=True)
    return 400 if action in ("pause", "cancel") else 404, dict(ok=False, error="That does not fit what the splits are doing now.")


def shutdown(wait_s=5.0):
    """The app is closing: no half files stay, and the batch can go on when the app is open again."""
    _CLOSING.set()
    DS.stop_all(wait_s)


# ---------- the addresses ----------
def handle_get(batch_id=""):
    _load()
    with _LOCK:
        if batch_id:
            b = _BATCHES.get(batch_id)
            return (200, view(b)) if b else (404, dict(ok=False, error="That list of splits is gone."))
        return 200, dict(ok=True, batches=[view(b) for b in sorted(_BATCHES.values(), key=lambda b: b["created"])])


def handle_post(path, body, engine=None):
    if body is not None and not isinstance(body, dict):
        return 400, dict(ok=False, error="request body must be a JSON object")
    _load()
    action = path[len("/api/daw/separate-stems/batch"):].strip("/")
    try:
        return act(action, body or {}) if action else start(body or {}, engine)
    except (DS.PathValidationError, DS.AudioNotFoundError) as e:
        return 400, dict(ok=False, error=_plain(e, {}) if not isinstance(e, DS.AudioNotFoundError) else str(e))
    except OSError as e:
        return 400, dict(ok=False, error=(e.strerror or str(e)))
