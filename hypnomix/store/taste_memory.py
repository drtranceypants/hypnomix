"""Taste Memory: what the person said and did about the music, and the lessons that follow from it.

Two small files in <HYPNOMIX_HOME>/memory, readable by this account only, never sent anywhere by this module:
  events.jsonl   one line per thing that happened (a rating, an undo, a sentence in the chat), oldest first
  state.json     the switches, the lessons the person said yes or no to, and counts of events too old to keep; also which
                 lines of the starting taste are off, and how many sessions of each kind are finished (app/guidance)

An event says who it came from. Only "person" can teach the app. What the Assistant writes ("assistant") and what comes in
through another program ("agent": `hypnomix memory`, `hypnomix mcp`) is kept as a record and counts for nothing.

Lessons are worked out from the events each time, never stored: a subject (bass, reverb, timing...) and a direction (less,
more). One signal is a guess, two independent ones the same way are a lesson. Signals that contradict each other are mixed,
and neither is used, until the two newest agree again. Everything with the same `signal` name (one chat, one click, one
remix) is one signal, however many events it left. When every signal is about one project, the lesson is only for that
project.

A lesson is used right away while "Use what you learn without asking me" is on (it is, until the person switches it off);
else only after their yes (approve). Their no (dismiss) holds against everything known at that moment: only two new signals
bring the lesson back, never the old ones. All a lesson may do is move a starting value.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import uuid

from hypnomix.core import atomic

SCHEMA_VERSION = 1
MAX_EVENTS = 2000                 # above this the oldest quarter is rolled into counts
MAX_WORDS = 500
LOCK_SECONDS = 5.0

SOURCES = ("person", "assistant", "agent")
KINDS = ("note", "rating", "choice", "ab_choice", "accept", "reject", "undo", "own_change", "user_edit")
DIRECTIONS = ("less", "more")
SETTINGS = {"remember": True, "cloud": True, "auto": True, "guide": True}

_SECRET_RE = re.compile(
    r"(?:sk-(?:ant-|proj-|or-v1-)?[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{16,})"
)


def scrub(text: object) -> str:
    return _SECRET_RE.sub("[redacted]", str(text or ""))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _home(home: Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    env = os.environ.get("HYPNOMIX_HOME")
    if env:
        return Path(env).expanduser()
    from hypnomix.core import paths
    return Path(paths.HOME).expanduser()


def folder(home: Path | None = None) -> Path:
    return _home(home) / "memory"


def events_path(home: Path | None = None) -> Path:
    return folder(home) / "events.jsonl"


def state_path(home: Path | None = None) -> Path:
    return folder(home) / "state.json"


def lock(home: Path | None = None, timeout: float | None = None):
    """The one lock for everything the memory keeps: this module's files and ai_memory's memory.json."""
    return atomic.file_lock(folder(home) / ".lock", LOCK_SECONDS if timeout is None else timeout)


def write_private(path: Path, text: str) -> None:
    """Whole or not at all, readable by this account only, and no ".bak": what the person forgot must not stay in one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        atomic.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- switches, and the person's yes or no to a lesson
def _load_state(home: Path | None = None) -> dict:
    out = {"schema_version": SCHEMA_VERSION, "settings": dict(SETTINGS), "approved": {}, "dismissed": {}, "rolled": {},
           "starts": {}, "first_off": {}, "guide": {}}
    p = state_path(home)
    if not p.exists():
        return out
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("not a table")
    except (OSError, ValueError):
        # The switches can't be read, so nobody knows what the person chose: everything off until they choose again.
        out["settings"] = {k: False for k in SETTINGS}
        out["damaged"] = True
        return out
    got = raw.get("settings")
    if isinstance(got, dict):
        for k in SETTINGS:
            if isinstance(got.get(k), bool):
                out["settings"][k] = got[k]
    for k in ("approved", "dismissed", "rolled", "starts", "first_off", "guide"):
        if isinstance(raw.get(k), dict):
            out[k] = {str(a): b for a, b in raw[k].items()}
    return out


def _save_state(st: dict, home: Path | None = None) -> None:
    st = {k: v for k, v in st.items() if k != "damaged"}
    write_private(state_path(home), json.dumps(st, indent=1, ensure_ascii=False))


def starts(home: Path | None = None) -> dict:
    """{lesson key: {"pref", "was", "set"}}: the saved preferences a lesson moved, so they can be put back."""
    return _load_state(home)["starts"]


def set_starts(table: dict, home: Path | None = None) -> None:
    with lock(home):
        st = _load_state(home)
        st["starts"] = table
        _save_state(st, home)


def first_off(home: Path | None = None) -> set:
    """The lines of the app's starting taste (store/human_first) the person switched off."""
    return set(_load_state(home)["first_off"])


def set_first(line: str, on: bool, home: Path | None = None) -> None:
    with lock(home):
        st = _load_state(home)
        if on:
            st["first_off"].pop(line, None)
        else:
            st["first_off"][line] = _now()
        _save_state(st, home)


def guide_state(home: Path | None = None) -> dict:
    """What app/guidance keeps here: finished sessions per kind and what was asked in the open ones. Counts and ids only."""
    return _load_state(home)["guide"]


def change_guide(fn, home: Path | None = None) -> dict:
    """fn(table) changes the table in place, under the lock."""
    with lock(home):
        st = _load_state(home)
        fn(st["guide"])
        _save_state(st, home)
    return st["guide"]


def settings(home: Path | None = None) -> dict:
    return _load_state(home)["settings"]


def set_setting(name: str, on: object, home: Path | None = None) -> dict:
    if name not in SETTINGS:
        raise ValueError(f"unknown switch {name!r}")
    if not isinstance(on, bool):
        raise ValueError("a switch is true or false")
    with lock(home):
        st = _load_state(home)
        if st.get("damaged"):                     # what the person had undone can't be read either: nothing old comes back
            for x in lessons(home):
                if x["state"] == "lesson":
                    st["dismissed"][_way(x["key"])] = _counts(events(home), {}, x["subject"], x["direction"])
        st["settings"][name] = on
        _save_state(st, home)
    return st["settings"]


# ---------------------------------------------------------------- the record
def _clean_event(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    eid, kind, source = str(raw.get("id") or ""), raw.get("kind"), raw.get("source")
    if not eid or kind not in KINDS or source not in SOURCES:
        return None
    value = raw.get("value")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        value = ""
    return {
        "id": eid[:40], "t": str(raw.get("t") or "")[:30], "source": source, "where": str(raw.get("where") or "")[:40],
        "scope": "project" if raw.get("project") else "global", "project": str(raw.get("project") or "")[:120],
        "kind": kind, "subject": str(raw.get("subject") or "")[:80], "about": str(raw.get("about") or "")[:160],
        "value": value if not isinstance(value, str) else value[:80],
        "words": scrub(raw.get("words"))[:MAX_WORDS], "signal": str(raw.get("signal") or eid)[:200],
        "ref": str(raw.get("ref") or "")[:80],
    }


def events(home: Path | None = None) -> list[dict]:
    """Every event, oldest first. A line that can't be read is passed over."""
    try:
        body = events_path(home).read_bytes()
    except OSError:
        return []
    out = []
    for line in body.split(b"\n"):
        if not line.strip():
            continue
        try:
            ev = _clean_event(json.loads(line.decode("utf-8")))
        except (ValueError, RecursionError):
            continue
        if ev is not None:
            out.append(ev)
    return out


def _dump(evs: list[dict]) -> str:
    return "".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n" for e in evs)


def record(kind: str, subject: str = "", value: object = "", *, words: str = "", source: str = "person", where: str = "",
           project: str = "", about: str = "", signal: str = "", ref: str = "", home: Path | None = None) -> dict | None:
    """Add one event. None when "Remember what I do" is off. `signal`: the click, chat or result it belongs to."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}")
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")
    ev = _clean_event({
        "id": "ev_" + uuid.uuid4().hex[:12], "t": _now(), "source": source, "where": where, "project": str(project or "").strip(),
        "kind": kind, "subject": str(subject or "").strip().lower(), "about": scrub(about).strip(), "value": value,
        "words": scrub(words).strip(), "signal": signal, "ref": ref,
    })
    with lock(home):
        if not settings(home)["remember"]:
            return None
        p = events_path(home)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(p), os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "r+b") as fh:
            size = fh.seek(0, os.SEEK_END)
            cut = False
            if size:                              # a line cut off by a crash stays its own (skipped) line
                fh.seek(size - 1)
                cut = fh.read(1) != b"\n"
                fh.seek(0, os.SEEK_END)
            fh.write((("\n" if cut else "") + _dump([ev])).encode("utf-8"))
        if size > MAX_EVENTS * 150:               # an event is at least this long, so below it there can't be too many
            _roll(home)
    return ev


def _roll(home: Path | None = None) -> None:
    """Too many events: the oldest quarter leaves the file, and what they taught stays as counts. The caller holds the lock."""
    evs = events(home)
    if len(evs) <= MAX_EVENTS:
        return
    # what other programs and the Assistant wrote goes first: they can never push the person's own events out
    theirs = [e["id"] for e in evs if e["source"] != "person"]
    drop = set(theirs[:-(MAX_EVENTS // 4)])
    evs = [e for e in evs if e["id"] not in drop]
    cut = max(0, len(evs) - MAX_EVENTS * 3 // 4)
    st = _load_state(home)
    for (subject, project), sigs in _signals(evs[:cut], st["rolled"]).items():
        n = {d: sum(s["n"] for s in sigs if s["direction"] == d) for d in DIRECTIONS}
        st["rolled"][f"{subject}|{project}"] = dict(n, tail=[[s["direction"], s["t"], s["signal"]] for s in sigs[-2:]])
    write_private(events_path(home), _dump(evs[cut:]))
    _save_state(st, home)


# ---------------------------------------------------------------- lessons
def _way(key: str) -> str:
    """"bass|less" of "bass|less|Song A": a no is about the sound, so the same old signals can't return for another project."""
    return "|".join(key.split("|")[:2])


def _counts(evs: list[dict], rolled: dict, subject: str, direction: str) -> dict:
    """{project: signals that way}: what the evidence for one lesson amounts to now."""
    out = {}
    for (s, project), sigs in _signals(evs, rolled).items():
        n = sum(x["n"] for x in sigs if x["direction"] == direction)
        if s == subject and n:
            out[project] = n
    return out


def _undone(st: dict, key: str, now: dict, project: str) -> bool:
    """The person said no to this one, and fewer than two signals are new since. now: _counts of the lesson."""
    no = st["dismissed"].get(_way(key))
    if not isinstance(no, dict):
        return False
    fresh = sum(max(0, n - (no[p] if isinstance(no.get(p), int) else 0)) for p, n in now.items() if not project or p == project)
    return fresh < 2


def _signals(evs: list[dict], rolled: dict | None = None) -> dict:
    """{(subject, project): [signal, oldest first]} of the person's events that say which way."""
    out: dict = {}
    for key, r in (rolled or {}).items():
        subject, _, project = key.partition("|")
        if not isinstance(r, dict):
            continue
        try:
            n = {d: max(0, int(r.get(d) or 0)) for d in DIRECTIONS}
            tail = [(str(d), str(t), str(s)) for d, t, s in r.get("tail") or [] if d in DIRECTIONS]
        except (TypeError, ValueError):
            continue
        sigs = []
        for d in DIRECTIONS:
            left = n[d] - sum(1 for x in tail if x[0] == d)
            if left > 0:
                sigs.append({"direction": d, "t": "", "signal": f"rolled:{d}", "n": left, "i": -1, "ids": [], "project": project})
        sigs += [{"direction": d, "t": t, "signal": s, "n": 1, "i": -1, "ids": [], "project": project} for d, t, s in tail]
        if sigs:
            out[(subject, project)] = sigs
    for i, ev in enumerate(evs):                  # i: the place in the file; two events can share a second
        if ev["source"] != "person" or ev["value"] not in DIRECTIONS or not ev["subject"]:
            continue
        sigs = out.setdefault((ev["subject"], ev["project"]), [])
        same = next((s for s in sigs if s["signal"] == ev["signal"]), None)
        if same is None:
            sigs.append({"direction": ev["value"], "t": ev["t"], "signal": ev["signal"], "n": 1, "i": i, "ids": [ev["id"]],
                         "project": ev["project"]})
        else:                                     # said again in the same place: the last word counts, once
            sigs.remove(same)
            sigs.append(dict(same, direction=ev["value"], t=ev["t"], i=i, ids=same["ids"] + [ev["id"]]))
    return out


def _judge(sigs: list[dict]) -> dict:
    n = {d: sum(s["n"] for s in sigs if s["direction"] == d) for d in DIRECTIONS}
    last = sigs[-1]["direction"]
    run = 0
    for s in reversed(sigs):
        if s["direction"] != last:
            break
        run += s["n"]
    if all(n.values()):
        state = "lesson" if run >= 2 else "mixed"
    else:
        state = "lesson" if run >= 2 else "guess"
    return {"state": state, "direction": last if state != "mixed" else "", "less": n["less"], "more": n["more"],
            "count": n[last] if state != "mixed" else n["less"] + n["more"]}


def lesson_key(subject: str, direction: str, project: str = "") -> str:
    return f"{subject}|{direction}|{project}"


def lessons(home: Path | None = None) -> list[dict]:
    """Everything the events say, newest first: subject, direction, state (guess, lesson, mixed), count, evidence, and whether
    the person said yes to it (approved) or undid it (undone), and whether the app uses it (used)."""
    evs = events(home)
    st = _load_state(home)
    by_subject: dict = {}
    for (subject, project), sigs in _signals(evs, st["rolled"]).items():
        by_subject.setdefault(subject, {})[project] = sigs
    ev_by_id = {e["id"]: e for e in evs}
    out = []

    def emit(subject, project, sigs, res):
        ids = [i for s in sigs for i in s["ids"]]
        key = lesson_key(subject, res["direction"] or "mixed", project)
        approved = key in st["approved"]
        here: dict = {}
        for sg in sigs:
            if sg["direction"] == res["direction"]:
                here[sg["project"]] = here.get(sg["project"], 0) + sg["n"]
        undone = not approved and _undone(st, key, here, project)
        out.append(dict(res, key=key, subject=subject, project=project, last=max((s["t"] for s in sigs), default=""),
                        ids=ids, evidence=[ev_by_id[i] for i in ids if i in ev_by_id], approved=approved,
                        undone=undone, used=res["state"] == "lesson" and (approved or (st["settings"]["auto"] and not undone))))

    for subject, pools in by_subject.items():
        every = sorted((s for sigs in pools.values() for s in sigs), key=lambda s: (s["i"], s["t"]))
        whole = _judge(every)
        backing = {s["project"] for s in every if not whole["direction"] or s["direction"] == whole["direction"]}
        everywhere = "" in backing or len(backing) > 1
        if everywhere:
            emit(subject, "", every, whole)
        for project, sigs in pools.items():
            if not project:
                continue
            res = _judge(sigs)
            if not everywhere or (res["state"] == "lesson" and res["direction"] != whole["direction"]):
                emit(subject, project, sigs, res)
    out.sort(key=lambda x: (x["last"], x["key"]), reverse=True)
    return out


def approve(key: str, home: Path | None = None) -> bool:
    """The person's yes. True when there is such a lesson now."""
    with lock(home):
        if not any(x["key"] == key and x["state"] == "lesson" for x in lessons(home)):
            return False
        st = _load_state(home)
        st["approved"][key] = _now()
        st["dismissed"].pop(_way(key), None)
        _save_state(st, home)
    return True


def dismiss(key: str, home: Path | None = None) -> None:
    """The person's no, or their undo of a lesson in use: it comes back only after two more signals the same way."""
    with lock(home):
        st = _load_state(home)
        subject, _, rest = key.partition("|")
        way = _way(key)
        st["approved"] = {k: v for k, v in st["approved"].items() if _way(k) != way}
        st["dismissed"][way] = _counts(events(home), st["rolled"], subject, rest.partition("|")[0])
        _save_state(st, home)


def waiting(home: Path | None = None) -> list[dict]:
    """Lessons the person has not answered yet, and that the app does not use."""
    return [x for x in lessons(home) if x["state"] == "lesson" and not x["used"] and not x["undone"]]


def used(project: str = "", home: Path | None = None) -> list[dict]:
    """The lessons the app may start from in this project: in use, still true, the project's own before the general one."""
    try:
        got = [x for x in lessons(home) if x["used"] and x["project"] in ("", project)]
    except OSError:
        return []
    own = {x["subject"] for x in got if x["project"]}
    return [x for x in got if x["project"] or x["subject"] not in own]


def forget(ids: list[str] | tuple[str, ...] = (), *, key: str = "", ref: str = "", home: Path | None = None) -> int:
    """Take events out of the file for good: by id, by the lesson they led to (key), or by what they point to (ref)."""
    gone = {str(i) for i in ids if i}
    with lock(home):
        st = _load_state(home)
        if key:
            subject, _, rest = key.partition("|")
            project = rest.partition("|")[2]
            for k in list(st["rolled"]):
                s, _, p = k.partition("|")
                if s == subject and (not project or p == project):
                    del st["rolled"][k]
            for k in list(st["approved"]):
                s, _, r = k.partition("|")
                if s == subject and r.partition("|")[2] == project:
                    del st["approved"][k]
            hit = lambda e: e["subject"] == subject and e["value"] in DIRECTIONS and (not project or e["project"] == project)  # noqa: E731
        else:
            hit = lambda e: False  # noqa: E731
        evs = events(home)
        keep = [e for e in evs if not (e["id"] in gone or (ref and e["ref"] == ref) or hit(e))]
        if len(keep) != len(evs):
            write_private(events_path(home), _dump(keep))
        if key:
            _save_state(st, home)
        if len(keep) != len(evs):                 # a yes to a lesson whose evidence is gone goes with it
            left = {x["key"] for x in lessons(home) if x["state"] == "lesson"}
            st = _load_state(home)
            st["approved"] = {k: v for k, v in st["approved"].items() if k in left}
        if key or len(keep) != len(evs):          # a no counts what is still there, so new signals are seen as new
            for way, no in list(st["dismissed"].items()):
                subject, _, direction = way.partition("|")
                n = _counts(keep, st["rolled"], subject, direction)
                no = {p: min(v, n[p]) for p, v in no.items() if p in n and isinstance(v, int)} if isinstance(no, dict) else {}
                if no:
                    st["dismissed"][way] = no
                else:
                    del st["dismissed"][way]
            _save_state(st, home)
        return len(evs) - len(keep)


def clear(home: Path | None = None) -> None:
    """Forget every event and every lesson; the switches stay as they are."""
    with lock(home):
        st = _load_state(home)
        st.update(approved={}, dismissed={}, rolled={})
        write_private(events_path(home), "")
        _save_state(st, home)


# ---------------------------------------------------------------- the person's words -> (subject, direction)
SUBJECTS = {
    "bass": ("sub bass", "sub-bass", "subbass", "bass line", "bassline", "low end", "wobble", "bass", "sub", "808"),
    "drums": ("drums", "drum", "kick", "snare", "hi-hats", "hi-hat", "hats", "percussion", "beat"),
    "harmonies": ("backing vocals", "background vocals", "harmonies", "harmony", "backings"),
    "vocals": ("lead vocals", "lead vocal", "vocals", "vocal", "vox", "voice", "singing", "singer"),
    "guitars": ("guitars", "guitar"),
    "keys": ("keyboards", "keyboard", "piano", "keys", "organ"),
    "pads": ("synth pads", "pads", "pad", "strings"),
    "effects": ("risers", "riser", "impacts", "effects", "fx", "sweeps"),
    "reverb": ("reverb", "verb"),
    "delay": ("delays", "delay", "echoes", "echo"),
    "compression": ("compression", "compressor", "pumping", "limiting"),
    "brightness": ("top end", "treble", "highs", "brightness", "high end"),
    "tuning": ("pitch correction", "pitch fix", "tuning"),
    "timing": ("quantizing", "quantize", "quantise", "timing"),
}
_NAMES = {name: subject for subject, names in SUBJECTS.items() for name in names}
_NAME = "(?P<s>" + "|".join(re.escape(n) for n in sorted(_NAMES, key=len, reverse=True)) + ")"
_FILL = r"(?:the |my |that |this |your |added |new |remix |all the )*"
_IS = r"(?: (?:is|are|was|were|sounds?|feels?|sits?|still|just|a|bit|little|way|much|far|really|so))*"
_BIG = r"(?:loud|heavy|boomy|strong|big|much|hot|prominent|dominant|upfront|overpowering|present|tight|robotic|strict|harsh|wet|bright)"
_SMALL = r"(?:quiet|soft|weak|low|thin|small|little|buried|dull|dry|loose|sloppy)"
_RULES = [(re.compile(r"\b" + pat.replace("{N}", _NAME) + r"\b"), d) for pat, d in (
    (_FILL + "{N}" + _IS + r" too " + _BIG, "less"), (r"too (?:much|loud|heavy) " + _FILL + "{N}", "less"),
    (r"(?:less|softer|quieter|lower|reduce|lower the|cut) " + _FILL + "{N}", "less"),
    (r"(?:hate|dislike) " + _FILL + "{N}", "less"),
    (r"(?:turn|bring|pull|take|put) (?:down " + _FILL + "{N}|" + _FILL + "{N2} (?:down|back|lower))", "less"),
    ("{N}" + _IS + r" (?:quieter|softer|lower|down)", "less"),
    (_FILL + "{N}" + _IS + r" too " + _SMALL, "more"), (r"(?:not enough|too little) " + _FILL + "{N}", "more"),
    (r"(?:more|louder|boost|raise) " + _FILL + "{N}", "more"),
    (r"(?:turn|bring|push|put) (?:up " + _FILL + "{N}|" + _FILL + "{N2} up)", "more"),
    ("{N}" + _IS + r" (?:louder|up)", "more"),
) for pat in [pat.replace("{N2}", _NAME.replace("?P<s>", "?P<s2>"))]]
_NOT = re.compile(r"\b(?:not|n't|never|no longer|without|if|whether|unless|used to|instead of|rather than)\b|n't\b")
_QUOTED = re.compile(r"```.*?```|`[^`]*`|\"[^\"]*\"|“[^”]*”|„[^“”]*[“”]", re.S)


def read_words(text: object) -> list[tuple[str, str]]:
    """What a sentence says plainly about the sound: [("bass", "less")] for "the bass is too loud".

    Careful on purpose, because a wrong guess teaches the wrong taste: questions, sentences with a "not" or an "if", quoted
    or pasted text and long messages say nothing here. The words themselves are kept with the event either way."""
    raw = _QUOTED.sub(" ", str(text or ""))
    lines = [x for x in raw.splitlines() if not x.lstrip().startswith((">", "|", "#", "//"))]
    if len(raw) > 600 or len(lines) > 8:
        return []
    found: dict = {}
    for part in re.split(r"(?<=[.!?;\n])\s+|\n|,| but | and (?=(?:the|my|less|more|turn|bring)\b)", "\n".join(lines)):
        s = " ".join(part.lower().replace("’", "'").split())
        if not s or s.endswith("?") or _NOT.search(s) and not re.search(r"\bnot enough\b", s):
            continue
        for rx, direction in _RULES:
            for m in rx.finditer(s):
                name = m.groupdict().get("s") or m.groupdict().get("s2")
                found.setdefault(_NAMES[name], set()).add(direction)
    return [(subject, next(iter(d))) for subject, d in found.items() if len(d) == 1]


def role_subject(name: object) -> str:
    """The subject a track name or role belongs to ("Sub Bass" -> bass), "" when it says nothing."""
    s = re.sub(r"[_\-/]+", " ", str(name or "").lower())
    m = re.search(r"\b" + _NAME + r"\b", s)
    return _NAMES[m.group("s")] if m else ""


# ---------------------------------------------------------------- the same in words
_TIMES = {1: "once", 2: "twice"}


def times(n: int) -> str:
    return _TIMES.get(n, f"{n} times")


def lesson_text(x: dict) -> str:
    where = f" in {x['project']}" if x.get("project") else ""
    if x["state"] == "mixed":
        return f"{x['subject'].capitalize()}{where}: sometimes less, sometimes more"
    verb = {"tuning": ("gentler", "stronger"), "timing": ("looser", "tighter")}.get(x["subject"], ("less", "more"))
    return f"{verb[0 if x['direction'] == 'less' else 1].capitalize()} {x['subject']}{where}"


def start_notes(findings: list[dict], home: Path | None = None) -> list[dict]:
    """[{key, text}]: the lessons that moved where these timing and tuning findings start, in one line each. findings: with the
    default_amount they were given; a song's own answers or a slider the person set since leave nothing to say."""
    tool = {"timing": "timing", "tuning": "tune"}
    mine = {x["key"]: x for x in used(home=home)}
    out = []
    for key, e in starts(home).items():
        x = mine.get(key)
        if x and isinstance(e, dict) and any(f.get("tool") == tool.get(x["subject"]) and f.get("default_amount") == e.get("set") for f in findings):
            out.append({"key": key, "text": f"{x['subject'].capitalize()} fixes start at {e['set']}%, because you chose "
                                            f"{x['direction']} {times(x['count'])}."})
    return out


def digest(project: str = "", home: Path | None = None) -> str:
    """The lessons as a few plain lines, for a person or an agent. Counts and subjects only, never someone's words."""
    lines = []
    for x in lessons(home):
        if x["project"] and project and x["project"] != project:
            continue
        note = ("used as a starting point" if x["used"] else "undone by the person, not used" if x["undone"] and x["state"] == "lesson"
                else "waits for your OK in Memory & Tastes" if x["state"] == "lesson"
                else "one signal so far, only a guess" if x["state"] == "guess" else "signals disagree, not used")
        lines.append(f"- {lesson_text(x)} ({note}; {times(x['count'])}, last {x['last'][:10] or 'long ago'})")
    return "\n".join(lines) or "Nothing learned yet."
