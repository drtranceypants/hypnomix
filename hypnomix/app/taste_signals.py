"""Where the app tells Taste Memory what the person did: one function per place, each called with one line from there.

All of them go through ai_memory.learn, which never raises: a full disk or a busy file must not stop an undo or a decision.
They are called from the routes the person's own clicks arrive at, not from the functions the Assistant's tools share with
them, so nothing the Assistant does by itself is taken for the person's taste.

Undoing a timing or tuning step says "less of that". Any other undo, a skip, a star without words say only that this one
result was not it: they are kept, and they lead to no lesson.
"""

from __future__ import annotations

import functools
import hashlib
import re
from pathlib import Path

from hypnomix.app import ai_memory as AM
from hypnomix.store import taste_memory as TM

# the line the workspace adds under a message ("[Listening: … at 1:24]"): the app's words, not the person's
_APP_LINE = re.compile(r"\n*^\[Listening: [^\n]*\][ \t]*$", re.M)
TOOL_SUBJECT = {"tune": "tuning", "timing": "timing", "align": "timing", "vocalign": "timing"}
REMIX_STEP_DB = 2.0
REMIX_ROLES = {
    "bass": ("sub_bass", "wobble_bass"), "drums": ("drums",), "pads": ("pad", "reverse_pad", "strings_swells"),
    "guitars": ("guitar_chops", "reverse_guitar"), "vocals": ("vocal_chops",), "effects": ("fx",),
}


def quiet(fn):
    """Whatever goes wrong while noting something, the action it belongs to goes on."""
    @functools.wraps(fn)
    def run(*a, **kw):
        try:
            return fn(*a, **kw)
        except Exception:
            return None
    return run


def _hash(*parts: object) -> str:
    return hashlib.sha1("\n".join(str(p) for p in parts).encode("utf-8", "replace")).hexdigest()[:12]


@quiet
def said(text, chat_id="", project="", where="chat"):
    """The person's own message to the Assistant (typed or spoken). Kept only when it plainly says something about the sound."""
    from hypnomix.app import guidance as GD
    text = _APP_LINE.sub("", str(text or ""))
    if GD.heard(text, str(chat_id or ""), project):
        return
    if TM.read_words(text):
        AM.learn_words("note", str(text), where=str(where or "chat"), project=project, signal=f"chat:{chat_id}")


@quiet
def dropped_audio_action(action, name="", project="", att_id=""):
    """Record what the person usually chooses when dropping audio into chat (reference, import, sampler, scan, remix)."""
    act = str(action or "").strip().lower()
    if not act:
        return
    AM.learn("choice", "dropped_audio", act, where="chat", project=project, about=str(name or ""),
             signal=f"drop:{_hash(project, att_id or name, act)}")


@quiet
def undid_turn(changes, turn_id="", project=""):
    """Undo of what the Assistant did in its last turn."""
    titles = [str(c.get("title") or c.get("tool") or "") for c in changes or []]
    subjects = {TM.role_subject(t) for t in titles} - {""}
    subject = next(iter(subjects)) if len(subjects) == 1 else "assistant change"
    AM.learn("undo", subject, "less" if subject in AM.STARTS else "", where="chat", project=project, about="; ".join(titles),
             signal=f"turn:{turn_id}")


@quiet
def own_change(summary, turn_id="", project=""):
    """The person changed something by hand after the Assistant's edit."""
    AM.learn("own_change", TM.role_subject(summary) or "session", where="session", project=project, about=str(summary),
             signal=f"turn:{turn_id}")


_ROLE_TO_SUBJECT = {r: subj for subj, roles in REMIX_ROLES.items() for r in roles}
_ROLE_TO_SUBJECT.update({"beat_shifted": "guitars", "keys": "keys", "bass": "bass", "guitars": "guitars", "vocals": "vocals"})


@quiet
def fader_moved(role, delta_db, track_name="", project="", signal="", home=None):
    """The person moved an added part's fader after the app placed it: a move of at least 1.5 dB is a Taste Memory signal."""
    d = float(delta_db)
    if abs(d) < 1.5:
        return
    subject = _ROLE_TO_SUBJECT.get(str(role or "").lower()) or TM.role_subject(str(track_name or role or ""))
    if not subject:
        return
    way = "more" if d > 0 else "less"
    about = f"{track_name or role} ({d:+.1f} dB)".strip()
    AM.learn("own_change", subject, way, home=home, where="fader", project=project, about=about,
             signal=signal or f"fader:{_hash(project, track_name or role)}")


def _findings(d):
    from hypnomix.core import atomic
    doc = atomic.load_json(Path(d) / "findings.json", {}, warn=False)
    return {f.get("id"): f for f in (doc or {}).get("findings") or [] if isinstance(f, dict)}


def _subject(f):
    return TOOL_SUBJECT.get(str(f.get("tool")), str(f.get("tool") or "fix"))


@quiet
def decided(d, ids, decision, note="", amount=None):
    """Approve, skip or change in the review. An amount away from where the slider started says which way."""
    from hypnomix.workflow import oversight as O
    known, name = _findings(d), Path(d).name
    kind = {"approve": "accept", "skip": "reject", "change": "own_change"}.get(decision)
    if kind is None:
        return
    seen = set()
    for fid in ids if isinstance(ids, list) else [ids]:
        f = known.get(fid) or {}
        subject = _subject(f)
        way = ""
        if amount is not None and decision != "skip" and subject in AM.STARTS:
            start = O.default_amount(f)
            way = "less" if float(amount) < start else "more" if float(amount) > start else ""
        if (subject, way) in seen:                # one click on forty clicks-and-pops is one line, not forty
            continue
        seen.add((subject, way))
        AM.learn(kind, subject, way or str(decision), where="review", project=name, about=str(fid),
                 signal=f"review:{_hash(d)}:{subject}")
    if note and str(note).strip():
        AM.learn_words("note", str(note), where="review", project=name, signal=f"review:{_hash(d)}:note")


@quiet
def undid_fix(res):
    """Undo of review fixes in the open session (the answer of dawreview.undo_live)."""
    d = Path(res["dir"])
    known = _findings(d)
    for subject in {_subject(known.get(i) or {}) for i in res.get("undone") or []}:
        AM.learn("undo", subject, "less" if subject in AM.STARTS else "", where="review", project=d.name,
                 about=", ".join(i for i in res["undone"] if _subject(known.get(i) or {}) == subject),
                 signal=f"review:{_hash(d)}:{subject}")


@quiet
def chose(what, picked, about="", project="", signal=""):
    """The person kept one side of an A/B (or one take). Playing a side is not a choice and does not come here."""
    AM.learn("choice", what, str(picked), where="ab", project=project, about=str(about), signal=signal or f"choice:{_hash(project, about)}")


@quiet
def guided_event(kind, fix_id, fix_kind="", value="", *, words="", source="assistant", actor="person", project="", subject="", signal="", home=None):
    """Record one Guided Review interaction in Taste Memory (accept|reject|ab_choice|undo|user_edit).

    `source` names the surface ('assistant', 'm4l', 'studio', 'cli'). `actor` says who did it: 'person' for a real click in the
    app, which can teach lessons (the >=2-signals rule), 'agent' for a program, whose events are kept but never teach.
    """
    k = str(kind or "").strip().lower()
    if k not in ("accept", "reject", "ab_choice", "undo", "user_edit"):
        return None
    where = str(source or "assistant").strip().lower()
    if where not in ("assistant", "m4l", "studio", "review", "cli"):
        where = "assistant"
    subj = str(subject or "").strip().lower()
    if not subj:
        fk = str(fix_kind or "").strip().lower()
        subj = TOOL_SUBJECT.get(fk, TM.role_subject(fk) or fk or "fix")
    about = f"{fix_id} ({fix_kind})" if fix_kind else str(fix_id or "")
    sig = signal or f"guided:{_hash(project, fix_id, fix_kind, k)}"
    val = value
    if not val:
        if k in ("reject", "undo"):
            val = "less"
        elif k == "accept":
            val = "more"
        else:
            val = k
    ev = AM.learn(k, subj, val, words=str(words or "").strip(), where=where, project=str(project or ""),
                  about=about, signal=sig, source=actor, home=home)
    if actor == "person" and words and str(words).strip() and TM.read_words(words):
        AM.learn_words("note", str(words).strip(), where=where, project=str(project or ""),
                       about=about, signal=f"{sig}:words", home=home)
    return ev


# what a tag of the Human Feel feedback says about a subject
_TAGS = {"too_robotic": ("timing", "less"), "keep_my_timing": ("timing", "less")}


@quiet
def feedback(entry):
    """A thumb, tags and a note from the Human Feel feedback (store/human_profile.record_feedback)."""
    ctx = entry.get("context") or {}
    about, sig, ref = entry.get("action_id") or "", f"feel:{entry.get('action_id')}", entry.get("id") or ""
    kw = dict(where="human_feel", project=str(ctx.get("project") or ""), about=about, signal=sig, ref=ref)
    AM.learn_words("rating", entry.get("note") or "", value=entry.get("rating") or 0, subject=str(entry.get("tool") or "part"), **kw)
    for tag in entry.get("tags") or []:
        if tag in _TAGS:
            AM.learn("rating", *_TAGS[tag], **kw)


@quiet
def kept_traits(kept, view):
    """Train on my taste: a trait kept or switched off."""
    texts = {t["id"]: t.get("text") or "" for t in (view or {}).get("traits") or []}
    for tid, on in (kept or {}).items():
        if tid in texts:
            AM.learn("accept" if on else "reject", "sound trait", "keep" if on else "forget", where="intake",
                     about=texts[tid], signal=f"trait:{tid}")


def rate(body, project=""):
    """★ 1 to 5 and an optional line, for one remix or one of the Assistant's fixes."""
    what, stars = body.get("what"), body.get("stars")
    if what not in ("remix", "fix"):
        raise ValueError("a rating is for a remix or a fix")
    if isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5:
        raise ValueError("a rating is 1 to 5 stars")
    rid, about = str(body.get("id") or "")[:80], str(body.get("about") or "")[:160]
    signal = f"rate:{what}:{_hash(project)}:{rid or about}"
    before = [e["id"] for e in TM.events() if e["signal"] == signal]
    got = AM.learn_words("rating", str(body.get("words") or "")[:TM.MAX_WORDS], value=stars, subject=what, where=what,
                         project=project, about=about, signal=signal)
    if got and before:                            # stars changed, or a line added to them: the last answer is the answer
        TM.forget(before)                         # only these: the new one may say the same words
        AM.sync_lessons()
    return {"ok": bool(got), "off": not got and not TM.settings()["remember"]}


# ---------------------------------------------------------------- what a lesson in use may move
def remix_start(project=""):
    """({role: dB to add to the fader a remix track starts at}, [{"key", "roles", "text": why, in plain words}]). Empty
    without a lesson in use."""
    faders, why = {}, []
    for x in TM.used(project):
        roles = REMIX_ROLES.get(x["subject"])
        if not roles:
            continue
        step = -REMIX_STEP_DB if x["direction"] == "less" else REMIX_STEP_DB
        faders.update({r: step for r in roles})
        name = "vocal chops" if x["subject"] == "vocals" else x["subject"]
        why.append({"key": x["key"], "roles": list(roles),
                    "text": f"Started with {x['direction']} {name}, because you asked for that {TM.times(x['count'])}."})
    return faders, why

