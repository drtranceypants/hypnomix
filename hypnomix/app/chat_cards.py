"""Cards in the one chat: a question, an A/B, a list of fixes, a job, a file, slices. The contract other parts build on
(the page's half, and the same text with examples: docs/plans/chat-component.md).

ITEMS. Everything in a chat is an item with `id` (never reused in that chat) and `rev`. `rev` is one number for the whole
chat that grows with every change, so "what changed since R?" is "every item with rev > R". Items are only ever added at
the end; an item changes in place and is sent again whole, so a page that applies one twice, or missed ten, is still right.
  GET /api/chat/state?since=N&rev=R -> {run, rev, total, items: [new ones, from place N], changed: [older ones, rev > R], ...}
  A page that meets another `run`, or a smaller `total` than it has, reads everything again (since=0, no rev kept).
  {"kind": "thinking", id, rev, "text", "done", "ms"}
  {"kind": "tool", id, rev, "name", "label", "state": "run|ok|fail|stopped", "ms", "detail", "progress"}
  {"kind": "card", id, rev, "card": "<type>", "v": 1, "title", "state": "open|busy|done|failed|expired",
   "data": {...}, "actions": [{"id", "label", "style": "primary|quiet|danger", "key"}], "result": "one line"}
  "user", "assistant", "ask", "note" and "error" are as they were. An assistant item with `live` is still being written.

MAKING A CARD (server only; a model can only ask for one through a tool that checks its fields):
  register(type, on_action, validate)      once per type. validate(data) -> the data to keep, or ValueError in plain words.
                                           on_action(card, action, value) -> None, or the fields to change (see update).
  add(type, title, data, actions, on_action=None) -> id      on_action here is for this one card; it is gone after a restart.
  update(id, state=, title=, data=, actions=, result=, quiet=False)   data is merged. quiet: only a progress number moved,
                                           so a press made on the card as it was a moment ago still counts.
  get(id) -> a copy, or None

PRESSING. POST /api/chat/card {id, action, value, rev} -> {ok, card, why}. A press counts once: the card goes to "busy" before
on_action runs, and a press on a card that is no longer open, or that was changed since the page drew it, does nothing and is
answered with the card as it is now. on_action runs on its own thread; the answer comes back at once when it is quick. The card stays "busy" until on_action
returns a `state` (or update() sets one): "open" to be pressed again, "done" or "failed" with a `result`.

A CARD IS NEVER A WAY AROUND THE APPROVAL. on_action may open a page, start a job, answer the chat. To change the person's
session it calls change(engine_tool, arguments): that goes through the same approval card, the same digest and the same
checks as when the model proposes it, and it is refused while the assistant is working.
"""
from __future__ import annotations

import copy
import re
import threading
import uuid

STATES = ("open", "busy", "done", "failed", "expired")
STYLES = ("primary", "quiet", "danger")
MAX_ACTIONS, MAX_ROWS, MAX_LINE, MAX_TEXT = 6, 200, 200, 600
QUICK = 0.4                          # seconds a press waits for on_action before it is answered with a busy card

TYPES: dict = {}                     # type -> (on_action, validate)
_ONE: dict = {}                      # card id -> its own on_action (this run of the app only)


def _chat():
    from hypnomix.app import chat
    return chat


# ---------------------------------------------------------------- checking what a card holds
def line(v, what, limit=MAX_LINE, need=True):
    """One line of plain text, or ValueError."""
    if v is None:
        v = ""
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        raise ValueError(f"{what} must be text")
    s = re.sub(r"\s+", " ", str(v)).strip()
    if need and not s:
        raise ValueError(f"{what} is missing")
    return s if len(s) <= limit else s[:limit - 1].rstrip() + "…"


def number(v, what, lo=None, hi=None, need=False):
    if v is None and not need:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"{what} must be a number")
    if lo is not None and v < lo:
        return lo
    if hi is not None and v > hi:
        return hi
    return v


def _dict(v, what):
    if not isinstance(v, dict):
        raise ValueError(f"{what} must be a set of named values")
    return v


def _extra(data, known):
    """What a feature adds for itself (an id, a path) is kept beside the checked fields."""
    return {k: v for k, v in data.items() if k not in known}


def clean_actions(actions):
    out, seen = [], set()
    for a in actions or []:
        a = _dict(a, "an action")
        i = line(a.get("id"), "an action's id", 40)
        if i in seen:
            raise ValueError(f"two actions are called {i}")
        seen.add(i)
        d = dict(id=i, label=line(a.get("label"), "an action's label", 60),
                 style=a.get("style") if a.get("style") in STYLES else "quiet")
        if a.get("key"):
            d["key"] = line(a["key"], "an action's key", 12)
        if a.get("title"):
            d["title"] = line(a["title"], "an action's title")
        out.append(d)
    if len(out) > MAX_ACTIONS:
        raise ValueError(f"a card has at most {MAX_ACTIONS} actions")
    return out


def _choices(data):
    opts = []
    raw = data.get("options")
    most = 5 if data.get("reply") == "attachments_batch" else 4         # of those each page shows the ones it can do
    if not isinstance(raw, list) or not 2 <= len(raw) <= most:
        raise ValueError("a question has 2 to 4 options")
    for n, o in enumerate(raw, 1):
        o = _dict(o, "an option")
        opts.append(dict(_extra(o, ("id", "label", "why", "recommended")), id=line(o.get("id") or f"o{n}", "an option's id", 40),
                         label=line(o.get("label"), "an option's label", 80),
                         why=line(o.get("why"), "an option's explanation", need=False), recommended=bool(o.get("recommended"))))
    if len({o["id"] for o in opts}) != len(opts) or len({o["label"].lower() for o in opts}) != len(opts):
        raise ValueError("two options are the same")
    if sum(o["recommended"] for o in opts) > 1:
        raise ValueError("only one option can be the recommended one")
    return dict(_extra(data, ("question", "options", "other")), question=line(data.get("question"), "the question", 300),
                options=opts, other=data.get("other", True) is not False)


def _ab(data):
    out = _extra(data, ("a", "b", "matched", "range"))
    for side in ("a", "b"):
        s = _dict(data.get(side), f"side {side.upper()}")
        out[side] = dict(_extra(s, ("label", "note")), label=line(s.get("label"), f"side {side.upper()}'s label", 80),
                         note=line(s.get("note"), "a side's note", need=False))
    out["matched"] = line(data.get("matched"), "the note on loudness", need=False)
    r = data.get("range")
    if r is not None:
        r = _dict(r, "the time range")
        a, b = number(r.get("from"), "the start", 0, need=True), number(r.get("to"), "the end", 0, need=True)
        if b <= a:
            raise ValueError("the time range ends before it starts")
        out["range"] = {"from": a, "to": b}
    return out


def _fixlist(data):
    rows = []
    for n, r in enumerate((data.get("rows") if isinstance(data.get("rows"), list) else [])[:MAX_ROWS], 1):
        r = _dict(r, "a row")
        rows.append(dict(_extra(r, ("id", "what", "where", "sure", "state")), id=line(r.get("id") or f"r{n}", "a row's id", 80),
                         what=line(r.get("what"), "what a row is about"), where=line(r.get("where"), "where", need=False),
                         sure=line(r.get("sure"), "how sure", 40, need=False), state=line(r.get("state"), "a row's state", 40, need=False)))
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("two rows have the same id")
    return dict(_extra(data, ("rows",)), rows=rows)


def _job(data):
    return dict(_extra(data, ("job", "pct", "left", "state", "note")), job=line(data.get("job"), "the job", 40, need=False),
                pct=number(data.get("pct"), "the percentage", 0, 100), left=number(data.get("left"), "the time left", 0),
                state=line(data.get("state") or "run", "the job's state", 20), note=line(data.get("note"), "the job's note", need=False))


def _peaks(v):
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > 4000:
        raise ValueError("a waveform is a list of at most 4,000 numbers from 0 to 1")
    return [round(float(number(x, "a waveform value", 0, 1, need=True)), 3) for x in v]


def _file(data):
    return dict(_extra(data, ("name", "seconds", "peaks", "url")), name=line(data.get("name"), "the file's name"),
                seconds=number(data.get("seconds"), "the length", 0), peaks=_peaks(data.get("peaks")), url=_url(data.get("url")))


def _url(v):
    """Where the page can fetch the sound: a path of this app, never another address."""
    s = line(v, "the address", 1000, need=False)
    if s and (not s.startswith("/") or s.startswith("//") or "\\" in s):
        raise ValueError("a sound is played from this app only")
    return s


def _slices(data):
    sec = number(data.get("seconds"), "the length", 0.001, need=True)
    cuts = sorted({round(float(number(c, "a cut", 0, sec, need=True)), 4) for c in data.get("cuts") or []})
    if not cuts:
        raise ValueError("there are no slices")
    if len(cuts) > 512:
        raise ValueError("at most 512 slices")
    return dict(_extra(data, ("name", "seconds", "peaks", "cuts", "url")), name=line(data.get("name"), "the name", need=False),
                seconds=sec, peaks=_peaks(data.get("peaks")), cuts=cuts, url=_url(data.get("url")))


# ---------------------------------------------------------------- the registry and the cards
def register(type, on_action=None, validate=None):
    """Name a card type and say what a press does. The page draws it with HX.chatCards.register(type, ...); a type the
    page does not know is drawn with its title, its result and its actions as plain buttons."""
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", str(type or "")):
        raise ValueError("a card type is a short name in small letters")
    TYPES[type] = (on_action, validate)


def _checked(type, data):
    v = TYPES.get(type, (None, None))[1]
    data = _dict(data if data is not None else {}, "the card's data")
    return _chat().scrub_obj(v(data) if v else dict(data))


def add(type, title, data=None, actions=(), state="open", on_action=None, result=""):
    """Put a card at the end of the chat -> its id. ValueError when the type is not registered or a field is wrong."""
    CH = _chat()
    if type not in TYPES:
        raise ValueError(f"no card is called {type}")
    if state not in STATES:
        raise ValueError("a card is open, busy, done, failed or expired")
    title = CH.scrub(line(title, "the title"))
    item = dict(kind="card", card=type, v=1, title=title, text=title, state=state, data=_checked(type, data),
                actions=CH.scrub_obj(clean_actions(actions)), result=CH.scrub(line(result, "the result", need=False)))
    with CH.LOCK:
        CH.add_item(item)
        item["asked"] = item["rev"]
        if on_action is not None:
            item["mine"] = True                    # its answer lives in this run of the app only (see on_load)
            _ONE[item["id"]] = on_action
    return item["id"]


def _find(cid):
    return next((it for it in _chat().CHAT["items"] if it.get("id") == cid and it.get("kind") == "card"), None)


def get(cid):
    with _chat().LOCK:
        it = _find(cid)
        return copy.deepcopy(it) if it else None


def update(cid, state=None, title=None, data=None, actions=None, result=None, quiet=False):
    """Change a card in place -> True, or False when it is not in this chat any more. data is merged into what is there."""
    CH = _chat()
    with CH.LOCK:
        it = _find(cid)
        if it is None:
            return False
        new = {}
        if state is not None:
            if state not in STATES:
                raise ValueError("a card is open, busy, done, failed or expired")
            new["state"] = state
        if title is not None:
            new["title"] = new["text"] = CH.scrub(line(title, "the title"))
        if data is not None:
            new["data"] = _checked(it["card"], dict(it.get("data") or {}, **_dict(data, "the card's data")))
        if actions is not None:
            new["actions"] = CH.scrub_obj(clean_actions(actions))
        if result is not None:
            new["result"] = CH.scrub(line(result, "the result", need=False))
        if all(it.get(k) == v for k, v in new.items()):
            return True
        it.update(new)
        CH.touch(it)
        if not quiet:
            it["asked"] = it["rev"]
        if it["state"] in ("done", "failed", "expired"):
            _ONE.pop(cid, None)
    return True


def act(cid, action, value=None, rev=None):
    """One press -> {ok, card, why}. See PRESSING above."""
    CH = _chat()
    with CH.LOCK:
        it = _find(str(cid or ""))
        if it is None:
            return dict(ok=False, card=None, why="That card is not in this chat any more.")
        now = copy.deepcopy(it)
        if isinstance(rev, bool) or not isinstance(rev, int):
            return dict(ok=False, card=now, why="The press does not say which card it was made on.")
        if it["state"] != "open":
            return dict(ok=False, card=now, why="This was already answered." if it["state"] in ("busy", "done") else "This card is closed.")
        if rev < it.get("asked", 0) or rev > it["rev"]:
            return dict(ok=False, card=now, why="The card has changed since: look at it again.")
        known = next((a for a in it.get("actions") or [] if a["id"] == action), None)
        if known is None and not (it["card"] == "choices" and action in ("choose", "other")) \
                and not (it["card"] == "fixlist" and action == "open"):
            return dict(ok=False, card=now, why="This card has no such action.")
        handler = _ONE.get(it["id"]) or (None if it.get("mine") else TYPES.get(it["card"], (None, None))[0])
        if handler is None:
            it.update(state="expired", result="The part of the app that made this card is not running any more.")
            CH.touch(it)
            it["asked"] = it["rev"]
            return dict(ok=False, card=copy.deepcopy(it), why=it["result"])
        it["state"] = "busy"
        CH.touch(it)
        it["asked"] = busy_at = it["rev"]
        now = copy.deepcopy(it)
    done = threading.Event()
    waits = []

    def go():
        try:
            out = handler(now, action, value)
            if isinstance(out, dict):
                update(cid, **{k: v for k, v in out.items() if k in ("state", "title", "data", "actions", "result", "quiet")})
        except CH.NoAI as e:                        # typed words need an AI, the card's own buttons do not: it stays open
            waits.append(str(e))
            update(cid, state="open")
        except Exception as e:                      # said on the card: a press never ends in silence
            update(cid, state="failed", result=str(e) or "That did not work.")
        finally:
            done.set()
    threading.Thread(target=go, daemon=True, name="hypnomix-card").start()
    done.wait(QUICK)
    card = get(cid)
    if waits:
        return dict(ok=False, card=card, why=waits[0])
    ok = not (card and card["state"] == "failed" and card.get("asked", 0) > busy_at)
    return dict(ok=ok, card=card, why="" if ok else card["result"])


def change(engine_tool, arguments):
    """Change the open session from a card: a short turn without a model, through the same approval, digest and checks as a
    change the assistant proposes -> (True, what the engine said) or (False, why not). It waits for the person's click."""
    from hypnomix.app import chat_queue as Q
    return Q.side_change(engine_tool, arguments)


def on_load(items):
    """A saved chat was opened: what was running is over, and a card whose answer lived in the last run cannot be answered."""
    from hypnomix.app import chat_jobs as J
    for it in items:
        if it.get("kind") != "card":
            continue
        if it.get("card") == "job" and J.refresh(it):         # its job is of this run: the card shows where it is now
            continue
        if it.get("state") == "busy" or (it.get("card") == "job" and it.get("state") == "open"):
            it.update(state="failed", result=it.get("result") or "The app closed while this ran.", actions=[])
        elif it.get("state") == "open" and it.get("mine") and it.get("id") not in _ONE:
            it.update(state="expired", result=it.get("result") or "The app was closed before this was answered.")


# ---------------------------------------------------------------- the card types that come with the chat
def _answered(card, action, value):
    """A question the assistant asked: the answer is the person's next message."""
    reply = card["data"].get("reply")
    if reply == "attachments_batch":
        from hypnomix.app import chat_attachments as CA
        return CA.on_batch_choice(card, action, value)
    if reply == "video_extract":
        from hypnomix.app import chat_attachments as CA
        return CA.on_video_choice(card, action, value)
    if reply == "guided_review":
        from hypnomix.app import guided_review as GR
        return GR.on_choice_card_action(card, action, value)
    if reply != "chat":
        raise ValueError("Nothing in the app is waiting for this answer.")
    said = answer_of(card, action, value)
    from hypnomix.app import chat_queue as Q
    Q.add(said["label"], card["data"].get("view"), own=action == "other")
    return dict(state="done", data=dict(answer=said), result=said["label"])


def answer_of(card, action, value):
    """What was answered on a `choices` card -> {id, label}; ValueError when it is not one of its options."""
    if action == "other":
        if not card["data"].get("other"):
            raise ValueError("Pick one of the options.")
        return dict(id="other", label=line(value, "your answer", MAX_TEXT))
    o = next((o for o in card["data"]["options"] if o["id"] == value), None)
    if action != "choose" or o is None:
        raise ValueError("Pick one of the options.")
    return dict(id=o["id"], label=o["label"])


def _job_press(card, action, value):
    from hypnomix.app import chat_jobs as J
    J.press(card["data"].get("job"), action)
    return None                                     # the job itself moves the card on


def _file_press(card, action, value):
    from hypnomix.app import chat_attachments as CA
    return CA.on_file_card_action(card, action, value)


def _ab_press(card, action, value):
    if (card.get("data") or {}).get("guided_review"):
        from hypnomix.app import guided_review as GR
        return GR.on_ab_card_action(card, action, value)
    raise ValueError("The part of the app that made this card is not running any more.")


def _fixlist_press(card, action, value):
    if (card.get("data") or {}).get("guided_review"):
        from hypnomix.app import guided_review as GR
        return GR.on_fixlist_card_action(card, action, value)
    raise ValueError("The part of the app that made this card is not running any more.")


# ---------------------------------------------------------------- the memory: what the Assistant may only ask for
def memory_card(what, note):
    """what: "undo" (the note was just kept), "forget" or "proposal". The Assistant's tool only puts the card there: text in a song, a file
    name or a web page can fool a model, so what it asks for happens when the person presses."""
    said = " ".join(str(note["text"]).split())
    said = f"“{said[:147]}…”" if len(said) > 148 else f"“{said}”"
    title, actions = {
        "undo": (f"Remembered: {said}", [dict(id="forget", label="Undo")]),
        "forget": (f"Forget this note? {said}", [dict(id="forget", label="Forget it", style="danger"), dict(id="keep", label="Keep it")]),
        "proposal": (f"Remember this from now on? {said}", [dict(id="approve", label="Remember", style="primary"), dict(id="dismiss", label="No")])}[what]
    return add("memory", title, dict(id=str(note["id"]), project=str(note.get("project") or "")), actions)


def _memory_press(card, action, value):
    from hypnomix.app import ai_memory as AM
    nid, project = card["data"]["id"], card["data"].get("project") or ""
    if action == "keep":
        return dict(state="done", result="Kept")
    if action == "forget":
        return dict(state="done", result="Forgotten" if AM.forget_detail(nid, project=project, by_id=True)["removed"] else "It was gone already")
    done = AM.approve_learning(nid) if action == "approve" else AM.dismiss_learning(nid)
    return dict(state="done", result="It was answered already" if not done else "Remembered" if action == "approve" else "Not kept")


register("memory", _memory_press)
register("choices", _answered, _choices)
register("ab", _ab_press, _ab)
register("fixlist", _fixlist_press, _fixlist)
register("job", _job_press, _job)
register("file", _file_press, _file)
register("slices", None, _slices)


# ---------------------------------------------------------------- the one card a model may ask for
ASK_TOOL = dict(
    name="ask_choice",
    description="Ask the person one question with clickable answers, when only they can decide. Then end your reply; they answer next.",
    params={"question": ("string", "one"), "options": ("array", "2-4 of 'Label: reason'; '*' first marks your pick")})


def ask_from_model(inp):
    """The model's request for a question card: its fields are checked, and all the card can do is answer the chat."""
    CH = _chat()
    raw = inp.get("options")
    if not isinstance(raw, list):
        return "error: options must be a list of 2 to 4 lines"
    opts = []
    try:
        for n, o in enumerate(raw, 1):
            text = line(o, "an option", 300)
            label, _, why = text.lstrip("* ").partition(":")
            opts.append(dict(id=f"o{n}", label=label.strip(), why=why.strip(), recommended=text.startswith("*")))
        q = line(inp.get("question"), "the question", 300)
        with CH.LOCK:                               # one open question at a time: an older one the person passed over is closed
            for it in CH.CHAT["items"]:
                if it.get("kind") == "card" and it.get("card") == "choices" and it["state"] == "open" and it["data"].get("reply") == "chat":
                    update(it["id"], state="expired", result="Not answered")
        add("choices", q, dict(question=q, options=opts, reply="chat", view=CH.CHAT.get("view"), ask=uuid.uuid4().hex[:8]))
    except ValueError as e:
        return f"error (nothing was asked): {e}"
    return "The question is on the person's screen with its buttons. End your reply now; their answer comes as their next message."
