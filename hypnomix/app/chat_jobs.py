"""Long work started from the chat: a card with a percentage, a chip above the box, Pause and Cancel, and one line at the end.
A job belongs to the app, not to the page or to one chat: it goes on through a page reload and a new chat.

  j = start("Making three versions", run, pausable=True)      run(job) works on a thread of its own and calls:
      job.check()                        often. Waits while the job is paused; raises Cancelled once Cancel was pressed.
      job.progress(40, left=90, note="Version 2 of 3")         percent, seconds left (None: not known), a few words
      return "Three versions are ready"  the one line said at the end; or job.finish(line, ask="...") where `ask` is a
                                         message that starts one model turn (a feature asks for it; never by itself)
  pause(id), resume(id), cancel(id), running() -> what the chips show. POST /api/chat/job {id, action} does the same.

A run that raises says so on the card in plain words. Nothing a job made is deleted here: run() cleans up when it is cancelled
(catch Cancelled, tidy, raise it again).
"""
from __future__ import annotations

import threading
import time
import uuid

KEEP_LAST = 20                                       # ended jobs kept for status(); the chat keeps their cards anyway
JOBS: dict = {}
_LOCK = threading.RLock()
REV = [0]                                            # grows with every change: the live stream watches it


ENDED = {"done": "done", "failed": "failed", "cancelled": "expired"}      # a job's end -> its card's state


class Cancelled(Exception):
    """Cancel was pressed: tidy up and let it through."""


def _chat():
    from hypnomix.app import chat
    return chat


class Job:
    def __init__(self, label, pausable):
        self.id = uuid.uuid4().hex[:8]
        self.label, self.pausable = label, bool(pausable)
        self.state, self.pct, self.left, self.note = "run", None, None, ""
        self.line, self.ask, self.view = "", "", None
        self.card = None
        self.t0 = time.time()
        self._go = threading.Event()
        self._go.set()
        self._stop = False
        self.ended = threading.Event()

    # ---- called by run()
    def check(self):
        while not self._go.wait(0.5):
            if self._stop:
                break
        if self._stop:
            raise Cancelled()

    @property
    def cancelled(self):
        return self._stop

    def progress(self, pct=None, left=None, note=None):
        with _LOCK:
            if self.state not in ("run", "paused"):
                return
            if pct is not None:
                self.pct = max(0, min(100, float(pct)))
            self.left = None if left is None else max(0, float(left))
            if note is not None:
                self.note = str(note)[:200]
        self._show(quiet=True)

    def finish(self, line="", ask=""):
        """The line said at the end, when run() has more to do after it is known. ask: a message that starts a model turn."""
        self.line, self.ask = str(line or ""), str(ask or "")

    # ---- what is on screen
    def view_of(self):
        return dict(id=self.id, card=self.card, label=self.label, state=self.state, pct=self.pct, left=self.left,
                    note=self.note, pausable=self.pausable)

    def _data(self):
        return dict(job=self.id, pct=self.pct, left=self.left, state=self.state, note=self.note)

    def _actions(self):
        out = []
        if self.pausable:
            out.append(dict(id="resume", label="Go on", style="primary") if self.state == "paused" else dict(id="pause", label="Pause"))
        return out + [dict(id="cancel", label="Cancel", style="danger")]

    def _show(self, quiet=False, **more):
        from hypnomix.app import chat_cards as K
        with _LOCK:
            REV[0] += 1
        if self.card:
            K.update(self.card, data=self._data(), quiet=quiet, **more)
        _chat().ping()

    def _end(self, state, line):
        with _LOCK:
            self.state, self.left = state, None
            if state == "done":
                self.pct = 100
        self.line = line
        self._show(state=ENDED[state], actions=[], result=line)
        self.ended.set()


def start(label, run, pausable=False, view=None):
    """Start run(job) -> the Job. Its card is put into the chat that is open now."""
    from hypnomix.app import chat_cards as K
    CH = _chat()
    j = Job(K.line(label, "the job's name"), pausable)
    j.view = view
    with _LOCK:
        JOBS[j.id] = j
        for old in [k for k, x in JOBS.items() if x.ended.is_set()][:-KEEP_LAST]:
            JOBS.pop(old, None)
        REV[0] += 1
    j.card = K.add("job", j.label, j._data(), j._actions())

    def go():
        try:
            out = run(j)
            if j._stop:
                raise Cancelled()
            line, state = K.line(j.line or (out if isinstance(out, str) else "") or f"{j.label}: done", "the line"), "done"
        except Cancelled:
            line, state = f"{j.label}: cancelled", "cancelled"
        except Exception as e:                       # said in the chat, never lost on a thread
            line, state = K.line(f"{j.label}: it did not work ({e or type(e).__name__})", "the line"), "failed"
        j._end(state, line)
        if state != "cancelled":                     # whoever cancelled it knows; the card says so too
            CH.say("note", line, job=j.id)
            CH.tell_model(f"The job '{j.label}' ended: {line}")
        if state == "done" and j.ask:
            try:
                from hypnomix.app import chat_queue as Q
                Q.add(j.ask, j.view, own=False)
            except (ValueError, RuntimeError) as e:
                CH.say("note", f"The assistant could not go on from here: {e}")
    threading.Thread(target=go, daemon=True, name="hypnomix-chat-job").start()
    return j


def _live(jid):
    j = JOBS.get(str(jid or ""))
    if j is None or j.state not in ("run", "paused"):
        raise ValueError("That job has ended.")
    return j


def pause(jid):
    j = _live(jid)
    if not j.pausable:
        raise ValueError("This one cannot be paused.")
    j.state = "paused"
    j._go.clear()
    j._show(state="open", actions=j._actions())


def resume(jid):
    j = _live(jid)
    j.state = "run"
    j._go.set()
    j._show(state="open", actions=j._actions())


def cancel(jid):
    j = _live(jid)
    j._stop = True
    j.note = "Stopping…"
    j._go.set()
    j._show(state="busy", actions=[])


def press(jid, action):
    fn = {"pause": pause, "resume": resume, "cancel": cancel}.get(action)
    if fn is None:
        raise ValueError("A job can be paused, resumed or cancelled.")
    fn(jid)


def running():
    """The jobs under way, oldest first: the chips above the box."""
    with _LOCK:
        return [j.view_of() for j in JOBS.values() if j.state in ("run", "paused")]


def refresh(item):
    """A job card in a chat that was opened again: what its job did meanwhile -> False when the job is not of this run."""
    j = JOBS.get(str((item.get("data") or {}).get("job") or ""))
    if j is None:
        return False
    item["data"] = dict(item["data"], **j._data())
    if j.state in ("run", "paused"):
        item.update(state="busy" if j._stop else "open", actions=[] if j._stop else j._actions())
    else:
        item.update(state=ENDED[j.state], actions=[], result=j.line)
    return True


def status(jid):
    j = JOBS.get(str(jid or ""))
    return j.view_of() if j else None
