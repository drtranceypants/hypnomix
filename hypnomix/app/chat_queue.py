"""Messages written while the assistant still works. They wait on the server, so two pages show the same queue and a reload
loses none; each can be changed, taken back or sent now. When a turn ends well the first one goes; after Stop or an error the
queue is held, so nothing is sent into a conversation the person has just broken off (their next message lets it go on).

  add(text, view) -> sent at once when nothing is under way, else queued        edit(id, text)   remove(id)   clear()
  send_now(id)    -> stops the answer under way and goes on with this one
  resend(text, view) -> the last message again, as it is now written: the answer it got is put away, not deleted
  side_change(engine_tool, arguments) -> a change a card asks for, as a turn of its own without a model
  POST /api/chat/queue {op: add|edit|remove|send_now|clear|resend, id, text, view}
"""
from __future__ import annotations

import time
import uuid

MAX = 20


def _chat():
    from hypnomix.app import chat
    return chat


def working():
    """A turn is under way, or the next queued message is just being handed over."""
    C = _chat().CHAT
    return bool(C["busy"] or C.get("next"))


def view():
    """The queue as a page shows it (LOCK is held by whoever asks)."""
    C = _chat().CHAT
    return dict(items=[{k: q[k] for k in ("id", "text")} for q in C["queue"]], held=bool(C["queue"]) and not working())


def _words(text):
    text = str(text or "").strip()
    if not text:
        raise ValueError("write something first")
    return text


def _find(qid):
    q = next((q for q in _chat().CHAT["queue"] if q["id"] == qid), None)
    if q is None:
        raise ValueError("that message was already sent")
    return q


def add(text, view=None, own=True, spoken=False):
    """own: these are the person's own words (a card's answer or a job's follow-up is not learned from)."""
    CH = _chat()
    item = dict(id="q" + uuid.uuid4().hex[:8], text=CH.scrub(_words(text)), view=view, own=bool(own), spoken=bool(spoken))
    with CH.LOCK:
        if working():
            if len(CH.CHAT["queue"]) >= MAX:
                raise ValueError(f"{MAX} messages are waiting already")
            CH.CHAT["queue"].append(item)
            CH.ping()
            return dict(ok=True, queued=item["id"])
        CH.CHAT["next"] = item                     # nobody else starts a turn before this one is under way
    deliver(item)
    return dict(ok=True, queued=None)


def edit(qid, text):
    CH = _chat()
    with CH.LOCK:
        _find(qid)["text"] = CH.scrub(_words(text))
        CH.ping()


def remove(qid):
    """Take a message back -> its text, for the box."""
    CH = _chat()
    with CH.LOCK:
        q = _find(qid)
        CH.CHAT["queue"].remove(q)
        CH.ping()
        return q["text"]


def clear():
    CH = _chat()
    with CH.LOCK:
        CH.CHAT["queue"], CH.CHAT["queue_go"] = [], ""
        CH.ping()


def send_now(qid):
    CH = _chat()
    with CH.LOCK:
        q = _find(qid)
        if not working():
            CH.CHAT["queue"].remove(q)
            CH.CHAT["next"] = q
        else:
            CH.CHAT["queue"].remove(q)
            CH.CHAT["queue"].insert(0, q)          # it is next, whatever ends the answer under way
            CH.CHAT["queue_go"] = qid
            q = None
        CH.ping()
    if q is not None:
        deliver(q)
    elif CH.CHAT["busy"]:
        CH.halt()


def take_next(ok):
    """A turn has just ended (LOCK is held): the message that goes now, or None."""
    C = _chat().CHAT
    go, C["queue_go"] = C["queue_go"], ""
    if not C["queue"] or not (ok or go):
        return None
    C["next"] = C["queue"].pop(0)
    return C["next"]


def deliver(item):
    """Start the turn of a message that was taken (CHAT["next"]). If it cannot start, it is back at the front of the queue."""
    CH = _chat()
    try:
        CH.send(item["text"], item.get("view"), taken=item)
    except Exception:
        with CH.LOCK:
            if CH.CHAT.get("next") is item:
                CH.CHAT["next"] = None
        raise
    if item.get("own"):
        from hypnomix.app import taste_signals as SIG
        SIG.said(item["text"], CH.CHAT.get("id"), CH._current_project_name(),
                 where="voice" if item.get("spoken") else "chat")     # their own words, typed or spoken


def hand_over(item):
    """deliver(), at the end of a turn: nobody is there to be told, so what goes wrong is said in the chat."""
    CH = _chat()
    try:
        deliver(item)
    except Exception as e:
        with CH.LOCK:
            CH.CHAT["queue"].insert(0, item)
        CH.say("error", f"The next message was not sent: {e}")
        CH.ping()


# ---------------------------------------------------------------- the last message, written again
def last_message():
    """The person's last message that still counts -> its item, or None (LOCK is held)."""
    return next((it for it in reversed(_chat().CHAT["items"]) if it.get("kind") == "user" and not it.get("replaced")), None)


def resend(text, view=None):
    """Nothing is deleted: the old message and its answer stay in the saved chat, marked `replaced`, and leave the model's
    conversation. What the old answer changed in the session is still changed, and the model is told so."""
    CH = _chat()
    C = CH.CHAT
    text = CH.scrub(_words(text))
    with CH.LOCK:
        if working():
            raise RuntimeError("stop the answer first, then change your message")
        old = last_message()
        at = next((i for i in range(len(C["history"]) - 1, -1, -1)
                   if C["history"][i].get("role") == "user" and isinstance(C["history"][i].get("content"), str)), None)
        if old is None or at is None or not CH._same_message(C["history"][at]["content"], old["text"]):
            raise ValueError("there is no message of yours to change here")
        start = C["items"].index(old)
        for it in C["items"][start:]:
            if not it.get("replaced"):
                it["replaced"] = old["id"]
                CH.touch(it)
        del C["history"][at:]
        back = list(old.get("deltas") or [])
        lt = C.get("last_turn") or {}
        done = [ch.get("title") or ch.get("tool") for ch in lt.get("changes") or []]
        if done and not lt.get("undone") and lt.get("turn_id") == C.get("turn_id"):
            back.append("Your earlier answer to this message made these changes, and they are still in the session: "
                        + "; ".join(str(d) for d in done[:12]))
        C["user_deltas"] = (back + list(C.get("user_deltas") or []))[-CH.USER_DELTAS_MAX:]
        C["cut"] = False
        C["next"] = item = dict(id="q" + uuid.uuid4().hex[:8], text=text, view=view, own=True)
    deliver(item)


# ---------------------------------------------------------------- a change a card asks for
def side_change(engine_tool, arguments):
    """-> (True, what the engine said) or (False, why not). It is a turn of its own (so "Undo this turn" is for it), it goes
    through chat.daw_tool and so through the approval card, its digest and every check, and it never runs beside an answer."""
    CH = _chat()
    C = CH.CHAT
    if not isinstance(arguments, dict):
        raise ValueError("the change has no arguments")
    with CH.LOCK:
        if working():
            return False, "The assistant is still working. Try again when it is done."
        C.update(busy=True, stop=False, error="", turn_id=uuid.uuid4().hex[:8])
        CH.ping()
    ok = False
    try:
        CH._load_daw_tools()
        name = next((n for n, t in (C.get("daw_tools") or {}).items() if t.get("engine") == engine_tool), None)
        if name is None:
            return False, "That needs the engine, and it is not connected."
        out = CH.run_tool(name, arguments)
        from hypnomix.app import chat_labels as LB
        state, detail = LB.outcome(name, out)
        ok = state == "ok"
        if ok:
            CH.tell_model(f"The person used a card in the chat: {LB.label(name, arguments, C.get('daw_tools'))} ({engine_tool}) was done.")
            return True, detail or "Done"
        return False, detail or "Nothing was changed."
    finally:
        CH.turn_over(ok)


def wait_idle(seconds):
    """For tests and scripts: wait until nothing is under way and nothing is handed over."""
    end = time.time() + seconds
    while working() and time.time() < end:
        time.sleep(0.02)
    return not working()


def post(body):
    """POST /api/chat/queue"""
    op, qid, text = body.get("op"), str(body.get("id") or ""), body.get("text")
    extra = {}
    if op == "add":
        extra = add(text, body.get("view"), spoken=bool(body.get("spoken")))
    elif op == "edit":
        edit(qid, text)
    elif op == "remove":
        extra = dict(text=remove(qid))
    elif op == "send_now":
        send_now(qid)
    elif op == "clear":
        clear()
    elif op == "resend":
        resend(text, body.get("view"))
    else:
        raise ValueError("unknown queue action")
    with _chat().LOCK:
        return dict(dict(ok=True, queue=view()), **extra)
