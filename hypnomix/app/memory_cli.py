"""Taste Memory from a terminal or from another AI program: what the person likes, their notes and the lessons.

  hypnomix memory digest               what is known about this person's taste, in a few lines: read it first
  hypnomix memory lessons              the lessons, with how often each was said
  hypnomix memory list                 the notes and the last things that happened, each with its id
  hypnomix memory search bass          the same, only what holds these words
  hypnomix memory add "Dry vocals"     suggest a note: it waits in Memory & Tastes until the person says yes
  hypnomix memory forget mem_1a2b      take one out for good, by its id

Nothing added here counts as the person's own word: an AI program types here too, and it may have read the words on a web
page. So a note waits for the person's yes in the app, and never makes a lesson. When "Use my notes with cloud AI" is off
in Memory & Tastes, nothing is shown here either, because this command cannot tell who is asking.

--json prints one JSON document. --project NAME stays with one song.
"""

from __future__ import annotations

import argparse
import json
import sys

from hypnomix.app import ai_memory as AM
from hypnomix.store import taste_memory as TM

CLOSED = ("The person keeps their notes in the app: they are not shared with other programs (Memory & Tastes, "
          "\"Use my notes with cloud AI\" is off). Ask them about their taste instead.")
WAITS = "It waits in Memory & Tastes until the person says yes. It is not their word yet, so do not act on it as their taste."
MAX_DIGEST_NOTES = 25
MAX_FOUND = 40


class Closed(Exception):
    """The person switched sharing off."""

    def __init__(self):
        super().__init__(CLOSED)


def _open():
    if not TM.settings()["cloud"]:
        raise Closed


def _notes(project: str = "") -> list[dict]:
    """The approved notes, oldest first: the general ones, and those of the project (of every project without one)."""
    mem = AM.load_memory()
    out = [dict(e, project="") for e in mem["global"]]
    for name, items in mem["projects"].items():
        if not project or name == project:
            out += [dict(e, project=name) for e in items]
    return out


def _note_row(e):
    return {"id": e["id"], "type": "note", "text": e["text"], "category": e["category"], "project": e["project"]}


def _event_row(e):
    what = " ".join(str(x) for x in (e["kind"].replace("_", " "), e["subject"], e["value"], e["about"]) if x != "")
    return {"id": e["id"], "type": "event", "text": what + (f": {e['words']}" if e["words"] else ""), "source": e["source"],
            "project": e["project"], "t": e["t"]}


def _waiting_rows(project: str = "") -> list[dict]:
    """What another program suggested and the person has not answered yet: shown as that, so nobody suggests it twice."""
    return [{"id": p["id"], "type": "waiting", "text": f"{p['text']} (waits for the person's yes)", "project": p.get("project", "")}
            for p in AM.list_proposals() if p.get("source") == "agent" and (not project or p.get("project", "") in ("", project))]


def digest(project: str = "") -> str:
    """What an AI program reads before it starts."""
    from hypnomix.store import human_first as HF
    _open()
    notes = _notes(project)[-MAX_DIGEST_NOTES:] if project else [dict(e, project="") for e in AM.load_memory()["global"]][-MAX_DIGEST_NOTES:]
    out = ["Lessons (from what the person said and did):", TM.digest(project), "", "Notes the person approved:"]
    out += [f"- {e['text']}" + (f" (only {e['project']})" if e["project"] else "") for e in notes] or ["- none yet"]
    off_line = HF.prompt_line()
    if off_line:
        out += ["", off_line]
    files = AM._summarize_taste_files(AM._home_dir())
    if files:
        out += ["", "From their own songs and settings:"] + [f"- {x}" for x in files]
    return "\n".join(out)


def lessons(project: str = "") -> list[dict]:
    _open()
    return [{"key": x["key"], "text": TM.lesson_text(x), "state": x["state"], "count": x["count"], "used": x["used"],
             "undone": x["undone"], "project": x["project"], "last": x["last"]}
            for x in TM.lessons() if not project or x["project"] in ("", project)]


def rows(words: str = "", project: str = "") -> list[dict]:
    """Notes, events and suggestions still waiting, newest last; with words, only those that hold every one of them."""
    _open()
    got = [_note_row(e) for e in _notes(project)]
    got += [_event_row(e) for e in TM.events() if not project or e["project"] in ("", project)]
    got += _waiting_rows(project)
    want = words.lower().split()
    return [r for r in got if all(w in (r["text"] + " " + r["project"]).lower() for w in want)][-MAX_FOUND:]


def add(text: str, category: str = "taste", project: str = "", reason: str = "") -> dict:
    return AM.propose_learning(text, category=category, project=project, reason=reason or "Another program suggested this",
                               source="agent")


def forget(rid: str) -> int:
    """One note, event or suggestion of another program, by its exact id. A question of the app itself (a lesson) is the
    person's to answer, so its id is not taken. What is taken out here never puts a lesson to use: with the signals against it
    gone, one could look true that the person never showed."""
    _open()
    before = {x["key"] for x in TM.lessons() if x["used"]}
    n = _forget(str(rid or "").strip())
    for x in TM.lessons() if n else []:
        if x["used"] and x["key"] not in before:
            AM.decide_lesson(x["key"], False)
    return n


def _forget(rid: str) -> int:
    if rid.startswith("ev_"):
        return AM.forget_events([rid])
    if rid.startswith("prop_"):
        mine = any(p["id"] == rid and p.get("source") == "agent" for p in AM.list_proposals())
        return int(mine and AM.dismiss_learning(rid))
    return AM.forget_detail(rid, by_id=True)["removed"]


def feedback(what: str, stars: int | None, words: str = "", about: str = "", project: str = "") -> bool:
    """A rating another program passes on: kept as a record, and it counts for nothing."""
    return bool(AM.learn("rating", what, stars if stars is not None else "", words=words, about=about, project=project,
                         source="agent", where="agent"))


# ---------------------------------------------------------------- the command
def _parser():
    p = argparse.ArgumentParser(prog="hypnomix memory", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="act", required=True, metavar="add|list|search|forget|digest|lessons")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print one JSON document")
    where = argparse.ArgumentParser(add_help=False)
    where.add_argument("--project", default="", help="one song, by its name")
    a = sub.add_parser("add", parents=[common, where], help="suggest a note; the person says yes or no in the app")
    a.add_argument("text", nargs="+")
    a.add_argument("--category", default="taste", choices=AM.VALID_CATEGORIES)
    a.add_argument("--reason", default="", help="where it comes from, in a few words")
    sub.add_parser("list", parents=[common, where], help="notes and events, with their ids")
    s = sub.add_parser("search", parents=[common, where], help="notes and events that hold these words")
    s.add_argument("words", nargs="+")
    f = sub.add_parser("forget", parents=[common], help="take one out for good, by its id")
    f.add_argument("id")
    sub.add_parser("digest", parents=[common, where], help="the person's taste in a few lines")
    sub.add_parser("lessons", parents=[common, where], help="the lessons, and how often each was said")
    return p


def main(argv=None):
    a = _parser().parse_args(argv)
    out, text = {}, ""
    try:
        if a.act == "add":
            got = add(" ".join(a.text), a.category, a.project, a.reason)
            out, text = {"id": got["id"], "waiting": True}, f"Noted as {got['id']}. {WAITS}"
        elif a.act in ("list", "search"):
            out["found"] = rows(" ".join(a.words) if a.act == "search" else "", a.project)
            text = "\n".join(f"{r['id']}  {r['text']}" + (f"  [{r['project']}]" if r["project"] else "") for r in out["found"]) \
                or "Nothing found."
        elif a.act == "forget":
            out["removed"] = forget(a.id)
            text = "Forgotten." if out["removed"] else "Nothing has that id (hypnomix memory list shows them)."
        elif a.act == "digest":
            out["digest"] = text = digest(a.project)
        else:
            out["lessons"] = lessons(a.project)
            text = TM.digest(a.project)
    except (Closed, ValueError, OSError) as e:
        why = str(e) if not isinstance(e, OSError) else f"could not save or read the memory: {e.strerror or e}"
        print(json.dumps({"ok": False, "error": why}, indent=1) if a.json else why, file=sys.stdout if a.json else sys.stderr)
        return 1
    ok = not (a.act == "forget" and not out["removed"])
    print(json.dumps(dict(ok=ok, **out), indent=1, ensure_ascii=False) if a.json else text)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
