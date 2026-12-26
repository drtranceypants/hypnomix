"""Cross-session/cross-project AI memory, chat archive, and bundled skills/docs loader for HypnoDAW.

Everything stays local on the user's computer:
- User & project memory: <HYPNOMIX_HOME>/memory.json (and human-readable memory.md)
- What the person did, and the lessons from it: <HYPNOMIX_HOME>/memory/ (hypnomix/store/taste_memory.py)
- Past chat archive:     <songs folder>/assistant/chats/<id>.json
- Bundled skills & docs: repo checkout (skills/, docs/, agents/) or installed wheel (hypnomix/app/wiki/)
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

from hypnomix.store import taste_memory as TM

MEMORY_SCHEMA_VERSION = 2
MAX_GLOBAL_MEMORIES = 80
MAX_PROJECT_MEMORIES = 30
MAX_PROPOSALS = 20
MAX_AGENT_PROPOSALS = 8           # of those 20: another program can never push the app's own out of the list
MAX_MEMORY_CHARS = 500
MAX_MEMORY_PROMPT_CHARS = 3500
MAX_ARCHIVED_CHATS = 120
GUIDE_CHUNK_CHARS = 12_000
MIN_FORGET_CHARS = 3

VALID_CATEGORIES = ("taste", "preference", "workflow", "gear", "plugin", "genre", "project", "general")

# Curated order for key docs shown in the static knowledge index
CURATED_DOCS = (
    ("HUMAN-FIRST.md", "Human-feel philosophy and musical guardrails"),
    ("LESSONS.md", "Real-world mixing/production mistakes to avoid"),
    ("WORKFLOW.md", "End-to-end song review, fix, and mastering workflow"),
    ("MASTERING.md", "Loudness, true-peak, streaming, and mastering targets"),
    ("CREATE.md", "Rule-based MIDI part generation (drums, bass, chords, pads, hooks)"),
    ("PITCH.md", "Gentle chord-aware vocal tuning guidelines"),
    ("ALIGN.md", "Vocal stack and timing alignment guidelines"),
    ("TEMPO.md", "Tempo map and elastic audio / warp guidance"),
    ("PLUGINS.md", "Plugin chains, Hypno Suite, and third-party VST3/AU/CLAP tips"),
    ("LIVE.md", "Ableton Live bridge and .als workflow"),
    ("REAPER.md", "REAPER bridge and .rpp workflow"),
    ("LOGIC.md", "Logic import workflow"),
    ("LIBRARY.md", "Sample library, kits, and SoundFonts"),
    ("GUIDE.md", "Complete HypnoDAW & HypnoMix user guide"),
)

_CHAT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,40}$")
_scrub = TM.scrub


def _mem_lock(home: Path | None = None):
    """One writer at a time, whichever program it is: the app, the command line, `hypnomix mcp`."""
    return TM.lock(Path(home) if home is not None else _home_dir())


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _home_dir() -> Path:
    env = os.environ.get("HYPNOMIX_HOME")
    if env:
        return Path(env).expanduser()
    try:
        from hypnomix.core.paths import HOME
        return Path(HOME).expanduser()
    except Exception:
        return Path("~/.hypnomix").expanduser()


def memory_json_path(home: Path | None = None) -> Path:
    return (Path(home) if home is not None else _home_dir()) / "memory.json"


def memory_md_path(home: Path | None = None) -> Path:
    return (Path(home) if home is not None else _home_dir()) / "memory.md"


def _atomic_write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{uuid.uuid4().hex[:6]}.tmp")
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        try:
            from hypnomix.core.atomic import replace as atomic_replace
            atomic_replace(tmp, path)
        except Exception:
            os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _app_version() -> str:
    try:
        import hypnomix
        return str(getattr(hypnomix, "__version__", "") or "")
    except Exception:
        return ""


def _empty_memory() -> dict:
    return {
        "schema_version": MEMORY_SCHEMA_VERSION,
        "app_version": _app_version(),
        "updated_at": _now_iso(),
        "global": [],
        "projects": {},
        "proposals": [],
    }


def _clean_entry(raw: object, project: str = "") -> dict | None:
    if not isinstance(raw, dict):
        return None
    text = _scrub(str(raw.get("text") or "")).strip()
    if not text:
        return None
    cat = str(raw.get("category") or "general").strip().lower()
    if cat not in VALID_CATEGORIES:
        cat = "general"
    # A note added by hand without an id gets one made from its text, so it is the same on every load and the
    # Memory tab's forget (by id) finds it. A random one changed on each read and the note could not be removed.
    # A global note keeps the id derived from its text alone (people's saved ids must keep working). A project note
    # adds its project name, so the same text saved globally and in a project does not share one id.
    seed = (project + "\n" + text) if project else text
    mid = str(raw.get("id") or "").strip() or ("mem_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8])
    try:
        sv = int(raw.get("schema_version") or MEMORY_SCHEMA_VERSION)
    except (TypeError, ValueError):
        sv = MEMORY_SCHEMA_VERSION
    return {
        "id": mid,
        "category": cat,
        "text": text[:MAX_MEMORY_CHARS],
        "source": "user" if raw.get("source") == "user" else "assistant",
        "schema_version": sv,
        "app_version": str(raw.get("app_version") or _app_version()),
        "updated_at": str(raw.get("updated_at") or _now_iso()),
    }


def _clean_proposal(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    text = _scrub(str(raw.get("text") or "")).strip()
    if not text:
        return None
    cat = str(raw.get("category") or "preference").strip().lower()
    if cat not in VALID_CATEGORIES:
        cat = "preference"
    pid = str(raw.get("id") or "").strip() or ("prop_" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:8])
    proj = str(raw.get("project") or "").strip()[:120]
    reason = _scrub(str(raw.get("reason") or "")).strip()[:240]
    out = {
        "id": pid,
        "category": "project" if proj else cat,
        "project": proj,
        "text": text[:MAX_MEMORY_CHARS],
        "reason": reason,
        "created_at": str(raw.get("created_at") or _now_iso()),
    }
    if raw.get("source") == "agent":
        out["source"] = "agent"
    if raw.get("lesson"):
        out["lesson"] = str(raw["lesson"])[:300]
    return out


def _unique_ids(out: dict) -> None:
    """Make every note id unique across the global list and all projects, in place. The first note keeping an id is left
    alone; a later copy (hand-written duplicates in memory.json) gets a new id derived from its scope, text and the old
    id, so it is the same on every load. forget by id must never hit two notes."""
    seen: set[str] = set()
    scopes = [("", out["global"])] + list(out["projects"].items())
    for proj, items in scopes:
        for e in items:
            mid = e["id"]
            if mid.lower() in seen:
                n = 0
                while True:
                    seed = f"{proj}\n{e['text']}\n{mid}" + (f"\n{n}" if n else "")
                    mid = "mem_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
                    if mid.lower() not in seen:
                        break
                    n += 1
                e["id"] = mid
            seen.add(mid.lower())


def load_memory(home: Path | None = None) -> dict:
    """Load persistent user/project memory from <HYPNOMIX_HOME>/memory.json."""
    p = memory_json_path(home)
    if not p.exists():
        return _empty_memory()
    try:
        raw = json.loads(p.read_text(encoding="utf-8-sig"))     # -sig: a file saved by an editor that adds a BOM still reads
    except OSError as e:
        return dict(_empty_memory(), unread=str(e))             # not empty, only not readable now: save_memory keeps it
    except ValueError:
        raw = None
    if not isinstance(raw, dict):
        _set_aside(p)
        return _empty_memory()
    out = _empty_memory()
    out["updated_at"] = str(raw.get("updated_at") or out["updated_at"])
    glob = raw.get("global")
    if isinstance(glob, list):
        out["global"] = [e for e in (_clean_entry(x) for x in glob) if e is not None][:MAX_GLOBAL_MEMORIES]
    projs = raw.get("projects")
    if isinstance(projs, dict):
        for k, v in projs.items():
            key = str(k or "").strip()[:120]
            if not key or not isinstance(v, list):
                continue
            cleaned = [e for e in (_clean_entry(x, key) for x in v) if e is not None][:MAX_PROJECT_MEMORIES]
            if cleaned:
                out["projects"][key] = cleaned
    _unique_ids(out)
    props = raw.get("proposals")
    if isinstance(props, list):
        out["proposals"] = [p for p in (_clean_proposal(x) for x in props) if p is not None][:MAX_PROPOSALS]
    return out


def _set_aside(p: Path) -> None:
    """A memory.json that can't be read (a half-finished hand edit, a damaged disk) is renamed, never overwritten: the next
    save starts a fresh file and the old notes stay on disk next to it (memory.corrupt-<time>.json) to be put back by hand."""
    try:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        os.replace(p, p.with_name(f"memory.corrupt-{stamp}-{uuid.uuid4().hex[:4]}.json"))
    except OSError:
        pass


def _render_memory_md(mem: dict) -> str:
    lines = [
        "# HypnoDAW AI Memory",
        "",
        "Saved automatically across sessions and projects. Everything stays local on your computer.",
        "",
        "## Global Tastes, Preferences & Habits",
    ]
    if mem["global"]:
        for e in mem["global"]:
            lines.append(f"- [{e['category']}] {e['text']}")
    else:
        lines.append("- _(none saved yet)_")
    if mem["projects"]:
        lines.append("")
        lines.append("## Project Notes")
        for proj, items in sorted(mem["projects"].items()):
            lines.append(f"### {proj}")
            for e in items:
                lines.append(f"- {e['text']}")
    if mem.get("proposals"):
        lines.append("")
        lines.append("## Pending Learning Proposals (Awaiting Approval)")
        for pr in mem["proposals"]:
            scope = f"project: {pr['project']}" if pr.get("project") else pr.get("category", "preference")
            reason = f" — {pr['reason']}" if pr.get("reason") else ""
            lines.append(f"- [{scope}] {pr['text']}{reason} (`{pr['id']}`)")
    lines.append("")
    return "\n".join(lines)


def save_memory(mem: dict, home: Path | None = None) -> dict:
    if mem.get("unread"):                       # what is in the file was never seen: writing now would erase it
        raise OSError(f"Your saved notes could not be read just now, so nothing was changed. Please try again. ({mem['unread']})")
    mem["schema_version"] = MEMORY_SCHEMA_VERSION
    mem["app_version"] = _app_version()
    mem["updated_at"] = _now_iso()
    mem.setdefault("proposals", [])
    _atomic_write_private(memory_json_path(home), json.dumps(mem, indent=2, ensure_ascii=False))
    try:
        _atomic_write_private(memory_md_path(home), _render_memory_md(mem))
    except OSError:
        pass
    return mem


def remember(
    text: str,
    category: str = "preference",
    project: str = "",
    source: str = "assistant",
    home: Path | None = None,
) -> dict:
    """Save a taste, preference, workflow habit, or project note across sessions."""
    clean_text = _scrub(str(text or "")).strip()[:MAX_MEMORY_CHARS]
    if not clean_text:
        raise ValueError("memory text cannot be empty")
    cat = str(category or "preference").strip().lower()
    if cat not in VALID_CATEGORIES:
        cat = "general"
    proj = str(project or "").strip()[:120]
    with _mem_lock(home):
        mem = load_memory(home)
        entry = _add_entry(mem, clean_text, cat, proj, source)
        save_memory(mem, home)
    said = TM.read_words(clean_text) if source == "user" else []
    norm = hashlib.sha1(" ".join(clean_text.lower().split()).encode("utf-8")).hexdigest()[:12]
    for subject, direction in said or [("", "")]:
        learn("note", subject, direction, words=clean_text, source="person" if source == "user" else "assistant",
              where="note", project=proj, signal=f"note:{norm}", ref=entry["id"], home=home)
    return entry


# ---------------------------------------------------------------- what the person did (hypnomix/store/taste_memory.py)
def learn(kind: str, subject: str = "", value: object = "", home: Path | None = None, **more) -> dict | None:
    """Record one thing that happened, and ask about a lesson when there is a new one. Called from the middle of an undo, a
    rating, a review click: whatever goes wrong here (a full disk, a busy file) must never disturb that, so nothing is raised."""
    try:
        h = Path(home) if home is not None else _home_dir()
        with TM.lock(h, timeout=1.0):
            ev = TM.record(kind, subject, value, home=h, **more)
            if ev is not None and ev["source"] == "person" and ev["value"] in TM.DIRECTIONS:
                sync_lessons(h)
        return ev
    except Exception:
        return None


def learn_words(kind: str, words: str, home: Path | None = None, value: object = "", subject: str = "", **more) -> list[dict]:
    """The person's own sentence: one event for each thing it plainly says ("bass too loud" -> bass, less), else one that
    keeps the words. Only for what the person typed, never for a model's text, a file or a tool's answer."""
    said = TM.read_words(words)
    got = [learn(kind, s, d, words=words, home=home, **more) for s, d in said]
    if not said or value != "":
        got.append(learn(kind, subject, value, words="" if said else words, home=home, **more))
    return [e for e in got if e]


STARTS = {"timing": "taste.timing_amount", "tuning": "taste.tuning_amount"}


def _start_amount(x: dict, prefs: dict) -> tuple[int, int] | None:
    """(where timing or tuning fixes start now, where this lesson would start them), None when it moves nothing. A lesson
    about one project only is not a preference for all of them."""
    from hypnomix.workflow import prefs as P
    if x["subject"] not in STARTS or x["project"]:
        return None
    now = P.get(prefs, STARTS[x["subject"]])
    at = 100 if now is None or isinstance(now, bool) else int(round(float(now)))
    new = min(at, max(25, at - 25)) if x["direction"] == "less" else min(100, at + 25)
    return None if new == at else (at, new)


def _sync_starts(home: Path | None) -> None:
    """Timing and tuning fixes start at a saved preference already (`hypnomix prefs`, the amount slider): a lesson in use
    moves that one value, and it goes back when the lesson is gone and nobody has changed it since."""
    from hypnomix.workflow import prefs as P
    path = (Path(home) if home is not None else _home_dir()) / "preferences.json"
    now = {x["key"]: x for x in TM.used(home=home) if x["subject"] in STARTS and not x["project"]}
    table = TM.starts(home)
    if set(now) == set(table):
        return
    prefs = P.load(path)
    for key in [k for k in table if k not in now]:
        e = table.pop(key)
        if P.get(prefs, e["pref"]) == e["set"]:
            P.put(prefs, e["pref"], e["was"])
    for key in [k for k in now if k not in table]:
        pref, move = STARTS[now[key]["subject"]], _start_amount(now[key], prefs)
        if move:
            table[key] = {"pref": pref, "was": P.get(prefs, pref), "set": move[1]}
            P.put(prefs, pref, move[1])
    P.save(prefs, path)
    TM.set_starts(table, home)


def sync_lessons(home: Path | None = None) -> None:
    """Lessons in use move the starting amounts. With "Use what you learn without asking me" off, new ones become proposals that
    wait for the person's OK, and a proposal whose lesson no longer holds goes away."""
    with _mem_lock(home):
        waiting = TM.waiting(home)
        _sync_starts(home)
        mem = load_memory(home)
        old, before = mem["proposals"], json.dumps(mem["proposals"])
        keys = {x["key"]: x for x in waiting}
        props = [p for p in old if not p.get("lesson") or p["lesson"] in keys]
        have = {p.get("lesson"): p for p in props}
        for key, x in keys.items():
            reason = f"You showed this {TM.times(x['count'])}, last on {x['last'][:10]}. It only moves where the app starts."
            if x["subject"] in STARTS:
                from hypnomix.workflow import prefs as P
                move = _start_amount(x, P.load((Path(home) if home is not None else _home_dir()) / "preferences.json"))
                if move:
                    reason += f" Fixes would start at {move[1]}% instead of {move[0]}%."
            if key in have:
                have[key]["reason"] = reason
                continue
            props.append({"id": "prop_" + uuid.uuid4().hex[:8], "category": "project" if x["project"] else "taste",
                          "project": x["project"], "text": TM.lesson_text(x), "reason": reason, "created_at": _now_iso(),
                          "lesson": key})
        props = _cap_proposals(props)
        if json.dumps(props) != before:
            mem["proposals"] = props
            save_memory(mem, home)


def _cap_proposals(props: list[dict]) -> list[dict]:
    """At most MAX_PROPOSALS, the oldest go first, and no more than MAX_AGENT_PROPOSALS of them from other programs."""
    extra = max(0, sum(1 for p in props if p.get("source") == "agent") - MAX_AGENT_PROPOSALS)
    out = []
    for p in props:
        if p.get("source") == "agent" and extra:
            extra -= 1
            continue
        out.append(p)
    return out[-MAX_PROPOSALS:]


def _add_entry(mem: dict, clean_text: str, cat: str, proj: str, source: str) -> dict:
    """Add (or refresh) one note in mem, in place. The caller holds the lock and saves."""
    norm = re.sub(r"\s+", " ", clean_text.lower())
    bucket = mem["projects"].setdefault(proj, []) if proj else mem["global"]
    cap = MAX_PROJECT_MEMORIES if proj else MAX_GLOBAL_MEMORIES
    existing = next((e for e in bucket if re.sub(r"\s+", " ", e["text"].lower()) == norm), None)
    if existing is not None:
        existing["text"] = clean_text
        existing["category"] = "project" if proj else cat
        existing["source"] = "user" if source == "user" else "assistant"
        existing["schema_version"] = MEMORY_SCHEMA_VERSION
        existing["app_version"] = _app_version()
        existing["updated_at"] = _now_iso()
        entry = existing
    else:
        entry = {
            "id": "mem_" + uuid.uuid4().hex[:8],
            "category": "project" if proj else cat,
            "text": clean_text,
            "source": "user" if source == "user" else "assistant",
            "schema_version": MEMORY_SCHEMA_VERSION,
            "app_version": _app_version(),
            "updated_at": _now_iso(),
        }
        bucket.append(entry)
        if len(bucket) > cap:
            del bucket[:-cap]
    return entry


def forget(query_or_id: str, project: str = "", home: Path | None = None) -> int:
    """Remove a note by id, or the one note a phrase matches. Returns count removed (see forget_detail)."""
    return forget_detail(query_or_id, project=project, home=home)["removed"]


def forget_detail(query_or_id: str, project: str = "", home: Path | None = None, by_id: bool = False,
                  only_look: bool = False) -> dict:
    """Remove a note by exact id, or by a phrase that matches exactly one note.

    A phrase that matches more than one note removes nothing: forget("the") used to delete every note containing
    "the". The matches come back so the caller can ask which one. With by_id=True only an exact id counts. only_look: remove
    nothing, say in matches what it would be.
    Returns {"removed": n, "matches": [{"id", "text", "project"}]}.
    """
    needle = str(query_or_id or "").strip().lower()
    out = {"removed": 0, "matches": []}
    if not needle:
        return out
    proj = str(project or "").strip()

    with _mem_lock(home):
        mem = load_memory(home)
        if not proj:
            scopes = [("", mem["global"])] + [(k, v) for k, v in mem["projects"].items()]
        elif proj in mem["projects"]:
            scopes = [(proj, mem["projects"][proj])]
        else:
            scopes = []
        hits = [(k, e) for k, items in scopes for e in items if e["id"].lower() == needle]
        if len(hits) > 1:
            # Ids are made unique on load, so this is only a safety net: never remove two notes by one id.
            out["matches"] = [{"id": e["id"], "text": e["text"], "project": k} for k, e in hits]
            return out
        if not hits and not by_id and len(needle) >= MIN_FORGET_CHARS:
            # A phrase of one or two letters ("a", "e") would match nearly every note: only an exact id then.
            hits = [(k, e) for k, items in scopes for e in items if needle in e["text"].lower()]
            if len(hits) > 1:
                out["matches"] = [{"id": e["id"], "text": e["text"], "project": k} for k, e in hits]
                return out
        if only_look:
            out["matches"] = [{"id": e["id"], "text": e["text"], "project": k} for k, e in hits]
        if not hits or only_look:
            return out
        gone = {id(e) for _, e in hits}
        mem["global"] = [e for e in mem["global"] if id(e) not in gone]
        for k in list(mem["projects"].keys()):
            mem["projects"][k] = [e for e in mem["projects"][k] if id(e) not in gone]
            if not mem["projects"][k]:
                del mem["projects"][k]
        out["removed"] = len(hits)
        save_memory(mem, home)
        for _, e in hits:
            TM.forget(ref=e["id"], home=home)
        sync_lessons(home)
    return out


def clear_memory(home: Path | None = None) -> None:
    with _mem_lock(home):
        save_memory(_empty_memory(), home)
        TM.clear(home)
        _sync_starts(home)


def propose_learning(
    text: str,
    category: str = "preference",
    project: str = "",
    reason: str = "",
    home: Path | None = None,
    source: str = "assistant",
) -> dict:
    """Queue an opt-in /learn preference or workflow suggestion for the producer to approve."""
    clean_text = _scrub(str(text or "")).strip()[:MAX_MEMORY_CHARS]
    if not clean_text:
        raise ValueError("proposal text cannot be empty")
    cat = str(category or "preference").strip().lower()
    if cat not in VALID_CATEGORIES:
        cat = "preference"
    proj = str(project or "").strip()[:120]
    clean_reason = _scrub(str(reason or "")).strip()[:240]
    norm = re.sub(r"\s+", " ", clean_text.lower())

    with _mem_lock(home):
        mem = load_memory(home)
        props = mem.setdefault("proposals", [])
        existing = next(
            (p for p in props if re.sub(r"\s+", " ", p["text"].lower()) == norm and p.get("project", "") == proj),
            None,
        )
        if existing is not None:
            existing["text"] = clean_text
            existing["category"] = "project" if proj else cat
            if clean_reason:
                existing["reason"] = clean_reason
            prop = existing
        else:
            prop = {
                "id": "prop_" + uuid.uuid4().hex[:8],
                "category": "project" if proj else cat,
                "project": proj,
                "text": clean_text,
                "reason": clean_reason,
                "created_at": _now_iso(),
            }
            if source == "agent":
                prop["source"] = "agent"
            props.append(prop)
            mem["proposals"] = _cap_proposals(props)
        save_memory(mem, home)
    return prop


def list_proposals(home: Path | None = None) -> list[dict]:
    return list(load_memory(home).get("proposals") or [])


def approve_learning(proposal_id: str, home: Path | None = None) -> dict | None:
    """Promote a pending /learn proposal into persistent global or project memory."""
    pid = str(proposal_id or "").strip().lower()
    if not pid:
        return None
    target = None
    with _mem_lock(home):
        mem = load_memory(home)
        props = mem.get("proposals") or []
        kept = []
        for p in props:
            if target is None and p.get("id", "").lower() == pid:
                target = p
            else:
                kept.append(p)
        if target is None:
            return None
        mem["proposals"] = kept
        if target.get("lesson"):              # a lesson is not a note: the yes is kept with the lessons
            ok = TM.approve(target["lesson"], home)
            save_memory(mem, home)
            _sync_starts(home)
            return {"id": target["lesson"], "category": target["category"], "text": target["text"], "lesson": True} if ok else None
        # one load, one save: the proposal leaves the list and the note joins memory together, or neither happens
        cat = str(target.get("category") or "preference").strip().lower()
        entry = _add_entry(mem, target["text"], cat if cat in VALID_CATEGORIES else "general",
                           str(target.get("project") or "").strip()[:120], "user")
        save_memory(mem, home)
    return entry


def dismiss_learning(proposal_id: str, home: Path | None = None) -> bool:
    """Remove a pending /learn proposal without saving it to memory."""
    pid = str(proposal_id or "").strip().lower()
    if not pid:
        return False
    with _mem_lock(home):
        mem = load_memory(home)
        props = mem.get("proposals") or []
        kept = [p for p in props if p.get("id", "").lower() != pid]
        if len(kept) == len(props):
            return False
        mem["proposals"] = kept
        for p in props:
            if p.get("lesson") and p.get("id", "").lower() == pid:
                TM.dismiss(p["lesson"], home)
        save_memory(mem, home)
    return True


def decide_lesson(key: str, yes: bool, home: Path | None = None) -> bool:
    """The person's yes or no to a lesson, from the tab. A no also stops a lesson that was in use."""
    with _mem_lock(home):
        ok = TM.approve(key, home) if yes else True
        if not yes:
            TM.dismiss(key, home)
        sync_lessons(home)
    return ok


def forget_events(ids: list | tuple = (), key: str = "", home: Path | None = None) -> int:
    """Forget what the person did (one event, or everything behind a lesson), in every file that holds it: the record, the
    notes it came from, the proposal it led to and the rating kept with the human-feel profile."""
    h = Path(home) if home is not None else _home_dir()
    with _mem_lock(home):
        subject, _, rest = key.partition("|")
        project = rest.partition("|")[2]
        gone = [e for e in TM.events(home) if e["id"] in {str(i) for i in ids} or
                (key and e["subject"] == subject and e["value"] in TM.DIRECTIONS and (not project or e["project"] == project))]
        # what a click said about two things sits in two events with the same words: both go
        both = {(e["signal"], e["words"]) for e in gone if e["words"]}
        n = TM.forget([e["id"] for e in TM.events(home) if e in gone or (e["signal"], e["words"]) in both], key=key, home=home)
        refs = {e["ref"] for e in gone if e["ref"]}
        if refs:
            mem = load_memory(home)
            mem["global"] = [e for e in mem["global"] if e["id"] not in refs]
            mem["projects"] = {k: kept for k, v in mem["projects"].items() if (kept := [e for e in v if e["id"] not in refs])}
            save_memory(mem, home)
        sync_lessons(home)
    if any(r.startswith("fb_") for r in refs):
        from hypnomix.store import human_profile as HP
        HP.forget_feedback(refs, base_dir=h)
    return n


def taste_view(home: Path | None = None) -> dict:
    """What the Memory & Tastes tab shows beside the notes."""
    from hypnomix.store import human_first as HF
    evs = TM.events(home)
    keep = ("id", "t", "source", "where", "project", "kind", "subject", "about", "value", "words")
    return {
        "lessons": [dict({k: x[k] for k in ("key", "subject", "direction", "state", "count", "less", "more", "project", "last",
                                            "approved", "undone", "used")},
                         text=TM.lesson_text(x), evidence=[{k: e[k] for k in keep} for e in x["evidence"][-20:]])
                    for x in TM.lessons(home)],
        "events": [{k: e[k] for k in keep} for e in evs[-60:]][::-1], "event_count": len(evs),
        "settings": TM.settings(home),
        "first": HF.view(home),
    }


def tab_view(home: Path | None = None) -> dict:
    """Notes, proposals, lessons, the record and the switches: everything the Memory & Tastes tab draws."""
    return dict(load_memory(home), **taste_view(home))


def tab_post(act: str, body: dict, home: Path | None = None) -> dict | None:
    """What the tab can do beside adding and forgetting a note. None for an action it does not know."""
    if act == "edit":
        return {"ok": True, "entry": edit_note(str(body.get("id") or ""), body.get("text") or "", home)}
    if act == "decide_lesson":
        return {"ok": decide_lesson(str(body.get("key") or ""), body.get("yes") is True, home)}
    if act == "forget_lesson":
        return {"ok": True, "removed": forget_events(key=str(body.get("key") or ""), home=home)}
    if act == "forget_event":
        return {"ok": True, "removed": forget_events([str(body.get("id") or "")], home=home)}
    if act == "setting":
        if not isinstance(body.get("on"), bool):
            raise ValueError("on must be true or false")
        TM.set_setting(str(body.get("name") or ""), body["on"], home)
        sync_lessons(home)
        return {"ok": True}
    if act == "first":
        from hypnomix.store import human_first as HF
        if not isinstance(body.get("on"), bool):
            raise ValueError("on must be true or false")
        return {"ok": True, "first": HF.switch(str(body.get("id") or ""), body["on"], home)}
    if act == "guide_next":
        from hypnomix.app import guidance as GD
        q = GD.next_question(
            str(body.get("kind") or "remix"), str(body.get("request") or ""), body.get("context"),
            session=str(body.get("session") or ""), project=str(body.get("project") or ""),
            mark=body.get("mark") is not False, home=home,
        )
        return {"ok": True, "question": q}
    if act == "guide_answer":
        from hypnomix.app import guidance as GD
        res = GD.answer(
            str(body.get("id") or ""), str(body.get("choice") or ""), source="person",
            project=str(body.get("project") or ""), session=str(body.get("session") or ""),
            where=str(body.get("where") or "app"), home=home,
        )
        return {"ok": True, "result": res}
    if act == "guide_finished":
        from hypnomix.app import guidance as GD
        n = GD.finished(str(body.get("kind") or "remix"), str(body.get("session") or ""),
                        body.get("has") or (), asked=str(body.get("asked") or ""), home=home)
        return {"ok": True, "sessions": n}
    if act == "guide_told":
        from hypnomix.app import guidance as GD
        GD.told(home)
        return {"ok": True}
    if act == "said":                                    # typed to HypnoDAW's Assistant with no AI connected: their own words, like in the chat
        from hypnomix.app import chat as CH, taste_signals as SIG
        SIG.said(str(body.get("text") or "")[:MAX_MEMORY_CHARS], CH.CHAT.get("id"), CH._current_project_name())
        return {"ok": True}
    if act == "fader_moved":
        from hypnomix.app import taste_signals as SIG
        SIG.fader_moved(body.get("role") or "", body.get("delta_db"), body.get("track_name") or "",
                        project=str(body.get("project") or ""), signal=str(body.get("signal") or ""), home=home)
        return {"ok": True}
    if act == "export":
        return {"ok": True, "name": "HypnoMix - Memory and Tastes.md", "text": export_text(home)}
    return None


def goes_along(home: Path | None = None) -> bool:
    """There is something of the person's in memory_prompt_block: a note, a lesson in use, a starting rule switched off, or a saved taste."""
    h = Path(home) if home is not None else _home_dir()
    mem = load_memory(h)
    return bool(mem["global"] or mem["projects"] or TM.used(home=h) or TM.first_off(h) or _summarize_taste_files(h))


def edit_note(note_id: str, text: str, home: Path | None = None) -> dict:
    """The person rewrites a note: the old words go from the record too, and the new ones are theirs."""
    clean = _scrub(str(text or "")).strip()[:MAX_MEMORY_CHARS]
    if not clean:
        raise ValueError("memory text cannot be empty")
    with _mem_lock(home):
        mem = load_memory(home)
        found = [(k, e) for k, v in [("", mem["global"]), *mem["projects"].items()] for e in v if e["id"] == note_id]
        if not found:
            raise ValueError("that note is gone")
        forget_detail(note_id, home=home, by_id=True)
        return remember(clean, category=found[0][1]["category"], project=found[0][0], source="user", home=home)


def export_text(home: Path | None = None) -> str:
    """Everything the memory holds, as one file a person can read."""
    view = taste_view(home)
    out = [_render_memory_md(load_memory(home)).rstrip(), "", "## What I learned"]
    out += [f"- {x['text']} ({x['state']}, {TM.times(x['count'])}" + (", undone" if x["undone"] else ", used" if x["used"] else "") + ")" for x in view["lessons"]]
    out += ([] if view["lessons"] else ["- _(nothing yet)_"]) + ["", "## What you said and did"]
    for e in TM.events(home):
        what = " ".join(str(x) for x in (e["kind"].replace("_", " "), e["subject"], e["value"]) if x != "")
        out.append(f"- {e['t'][:16].replace('T', ' ')} · {e['source']} · {what}" + (f" · {e['about']}" if e["about"] else "")
                   + (f" · {e['project']}" if e["project"] else "") + (f": {' '.join(e['words'].split())}" if e["words"] else ""))
    return "\n".join(out) + "\n"


def _summarize_taste_files(home: Path) -> list[str]:
    """Build compact plain-text lines from existing HypnoMix taste/prefs/profile files."""
    lines: list[str] = []

    # 1. review-taste.json (from 'Train on my taste')
    rt_path = home / "review-taste.json"
    if rt_path.exists():
        try:
            rt = json.loads(rt_path.read_text(encoding="utf-8"))
            traits = rt.get("traits") if isinstance(rt, dict) else None
            if isinstance(traits, list):
                kept = [str(t.get("text") or "").strip() for t in traits if isinstance(t, dict) and t.get("keep", True)]
                kept = [x for x in kept if x][:8]
                if kept:
                    lines.append("Learned taste traits: " + "; ".join(kept))
        except Exception:
            pass

    # 2. preferences.json
    pref_path = home / "preferences.json"
    if pref_path.exists():
        try:
            pr = json.loads(pref_path.read_text(encoding="utf-8"))
            if isinstance(pr, dict):
                bits = []
                harm = pr.get("harmony")
                if isinstance(harm, dict) and harm.get("reference"):
                    bits.append(f"harmony alignment={harm['reference']}")
                taste = pr.get("taste")
                if isinstance(taste, dict):
                    for k in ("timing_amount", "tuning_amount", "target_lufs", "genre"):
                        if taste.get(k) not in (None, ""):
                            bits.append(f"{k}={taste[k]}")
                if bits:
                    lines.append("Saved preferences: " + ", ".join(bits))
        except Exception:
            pass

    # 3. taste.json
    taste_path = home / "taste.json"
    if taste_path.exists():
        try:
            tj = json.loads(taste_path.read_text(encoding="utf-8"))
            if isinstance(tj, dict):
                summary = tj.get("summary") or tj.get("notes")
                if isinstance(summary, str) and summary.strip():
                    lines.append("Taste profile: " + summary.strip()[:260])
                elif isinstance(tj.get("targets"), dict):
                    tbits = [f"{k}={v}" for k, v in list(tj["targets"].items())[:6]]
                    if tbits:
                        lines.append("Taste targets: " + ", ".join(tbits))
        except Exception:
            pass

    # 4. profile.md (first ~320 chars if present)
    prof_md = home / "profile.md"
    if prof_md.exists():
        try:
            txt = " ".join(prof_md.read_text(encoding="utf-8").split())
            if txt:
                lines.append("Producer profile: " + txt[:320])
        except Exception:
            pass

    return lines


def memory_prompt_block(project_name: str = "", home: Path | None = None) -> str:
    """Dynamic memory & taste block placed at the TAIL of system_prompt() (preserves static prefix caching)."""
    h = Path(home) if home is not None else _home_dir()
    mem = load_memory(h)
    taste_lines = _summarize_taste_files(h)

    parts = [
        "--- USER MEMORY & TASTE (DYNAMIC) ---",
        "Cross-session memory is enabled by default. You remember this producer's tastes, mixing preferences, "
        "favorite gear/plugins, and project notes across sessions and projects. Whenever the user shares a lasting "
        "taste, genre preference, plugin favorite, workflow rule, or important project goal, call "
        "memory(action='remember', ...) proactively (briefly note what you remembered). Use "
        "memory(action='recall_chats', ...) if they refer to an earlier conversation.",
    ]

    def _fit(lines: list[str], room: int) -> list[str]:
        """Newest lines that fit in room characters, shown oldest first."""
        shown: list[str] = []
        for line in reversed(lines):
            if room - (len(line) + 1) < 0:
                break
            room -= len(line) + 1
            shown.append(line)
        return list(reversed(shown))

    # The block is capped, and the cut falls at its end, where the proposals and their ids sit. So the taste files
    # and proposals are placed first in the budget; project notes then take up to two thirds of the room left
    # (all of it when there are no global notes) and global notes the rest, newest first, each with a line saying
    # how many older notes are left out. Before, only global notes were budgeted and long project notes cut the ids.
    tail: list[str] = []
    if taste_lines:
        tail.append("Saved HypnoMix taste/profile files:")
        for line in taste_lines:
            tail.append(f"- {line}")

    # What another program suggested stays out of the prompt until the person approves it: it could be a web page's words.
    own = [p for p in mem.get("proposals") or [] if p.get("source") != "agent"]
    if own:
        tail.append(f"Pending /learn proposals awaiting user approval ({len(own)}):")
        for pr in own[-5:]:
            scope = f"project:{pr['project']}" if pr.get("project") else pr.get("category", "preference")
            tail.append(f"- [{scope}] {pr['text']} (id={pr['id']})")

    proj = str(project_name or "").strip()
    proj_notes = mem["projects"][proj][-15:] if proj and proj in mem["projects"] else []
    head: list[str] = []
    if not proj_notes and mem["projects"]:
        recent_projs = list(mem["projects"].keys())[-5:]
        head.append("Projects with saved notes: " + ", ".join(recent_projs))

    learned = [f"- {TM.lesson_text(x)} ({TM.times(x['count'])})" for x in reversed(TM.used(proj, home))]
    if learned:
        title = ("Learned from what this producer said and did (starting points only: what they ask for now wins, and you still "
                 "ask about taste. When you start from one, say so in one short line; they can undo it in Memory & Tastes):")
        fits = _fit(learned, min(500, MAX_MEMORY_PROMPT_CHARS - len("\n".join(parts + head + tail)) - len(title) - 2))
        tail.extend([title] + fits if fits else [])

    try:
        from hypnomix.store import human_first as HF
        off_line = HF.prompt_line(h)
        if off_line:
            tail.append(off_line)
    except Exception:
        pass
    try:
        from hypnomix.app import guidance as GD
        g_line = GD.chat_line(proj, h)
        if g_line:
            tail.append(g_line)
    except Exception:
        pass

    # 140 for the global heading and its "older notes" line; the project heading and its line at their real length
    proj_head = f"Remembered notes for current project ({proj}):"
    proj_more = "({n} older project notes not shown: memory(action='list') reads them all)"
    proj_reserve = len(proj_head) + len(proj_more) + 12 if proj_notes else 0
    room = MAX_MEMORY_PROMPT_CHARS - len("\n".join(parts + head + tail)) - 140 - proj_reserve
    room = max(room, 0)
    proj_lines: list[str] = []
    if proj_notes:
        proj_room = room * 2 // 3 if mem["global"] else room
        proj_lines = _fit([f"- {e['text']}" for e in proj_notes], proj_room)
        room -= len("\n".join(proj_lines)) + 1 if proj_lines else 0
        left_p = len(mem["projects"][proj]) - len(proj_lines)
        proj_lines.insert(0, proj_head)
        if left_p > 0:
            proj_lines.append(proj_more.format(n=left_p))

    if mem["global"]:
        shown = _fit([f"- [{e['category']}] {e['text']}" for e in mem["global"][-25:]], room)
        parts.append("Remembered tastes & preferences:")
        parts.extend(shown)
        left = len(mem["global"]) - len(shown)
        if left > 0:
            parts.append(f"({left} older notes not shown: memory(action='list') reads them all)")
    parts.extend(proj_lines + head + tail)

    block = "\n".join(parts)
    if len(block) > MAX_MEMORY_PROMPT_CHARS:
        block = block[: MAX_MEMORY_PROMPT_CHARS - 20].rstrip() + "\n[memory truncated]"
    return block


# ---------------------------------------------------------------- Multi-Chat Archive & Recall
def chats_dir(work: Path) -> Path:
    return Path(work) / "assistant" / "chats"


def _chat_title(items: list[dict], fallback: str = "Untitled chat") -> str:
    for it in items or ():
        if isinstance(it, dict) and it.get("kind") == "user":
            txt = " ".join(str(it.get("text") or "").split()).strip()
            if txt:
                return txt[:72] + ("…" if len(txt) > 72 else "")
    return fallback


def _chat_preview(items: list[dict]) -> str:
    for it in reversed(items or ()):
        if isinstance(it, dict) and it.get("kind") in ("assistant", "user"):
            txt = " ".join(str(it.get("text") or "").split()).strip()
            if txt:
                return txt[:140] + ("…" if len(txt) > 140 else "")
    return ""


def _valid_chat_id(chat_id: str) -> str:
    cid = str(chat_id or "").strip()
    if not _CHAT_ID_RE.match(cid):
        raise ValueError("invalid chat id")
    return cid


def archive_chat(work: Path, chat_state: dict, project: str = "") -> dict | None:
    """Save a snapshot of a non-empty conversation into <work>/assistant/chats/<id>.json."""
    items = chat_state.get("items") or []
    has_real = any(isinstance(it, dict) and it.get("kind") in ("user", "assistant") for it in items)
    if not has_real:
        return None
    cid = str(chat_state.get("id") or "").strip()
    if not _CHAT_ID_RE.match(cid):
        cid = uuid.uuid4().hex[:8]
    cdir = chats_dir(work)
    cdir.mkdir(parents=True, exist_ok=True)
    record = {
        "id": cid,
        "title": _chat_title(items),
        "project": str(project or "").strip()[:120],
        "updated_at": _now_iso(),
        "message_count": sum(1 for it in items if isinstance(it, dict) and it.get("kind") in ("user", "assistant")),
        "preview": _chat_preview(items),
        "provider": chat_state.get("provider"),
        "usage": chat_state.get("usage"),
        "engine_mark": chat_state.get("engine_mark"),
        "items": items,
        "history": chat_state.get("history") or [],
    }
    body = _scrub(json.dumps(record, default=str))
    _atomic_write_private(cdir / f"{cid}.json", body)
    _prune_archives(cdir)
    return {k: record[k] for k in ("id", "title", "project", "updated_at", "message_count", "preview")}


def _prune_archives(cdir: Path) -> None:
    try:
        files = sorted(cdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[MAX_ARCHIVED_CHATS:]:
            try:
                old.unlink()
            except OSError:
                pass
    except OSError:
        pass


def list_archived_chats(work: Path, limit: int = 40) -> list[dict]:
    """Return newest-first metadata for archived conversations."""
    cdir = chats_dir(work)
    if not cdir.is_dir():
        return []
    out = []
    files = sorted(cdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files[: max(1, min(int(limit), MAX_ARCHIVED_CHATS))]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                continue
            out.append({
                "id": str(d.get("id") or f.stem),
                "title": str(d.get("title") or _chat_title(d.get("items") or [])),
                "project": str(d.get("project") or ""),
                "updated_at": str(d.get("updated_at") or ""),
                "message_count": int(d.get("message_count") or 0),
                "preview": str(d.get("preview") or ""),
            })
        except Exception:
            continue
    return out


def load_archived_chat(work: Path, chat_id: str) -> dict:
    cid = _valid_chat_id(chat_id)
    f = chats_dir(work) / f"{cid}.json"
    if not f.is_file():
        raise FileNotFoundError(f"chat {cid} not found")
    d = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(d, dict):
        raise ValueError("corrupt archived chat")
    return d


def delete_archived_chat(work: Path, chat_id: str) -> bool:
    cid = _valid_chat_id(chat_id)
    f = chats_dir(work) / f"{cid}.json"
    if f.is_file():
        f.unlink()
        return True
    return False


def search_archived_chats(work: Path, query: str = "", limit: int = 6) -> list[dict]:
    """Search past chats by keyword (or return most recent chats if query is empty)."""
    cdir = chats_dir(work)
    if not cdir.is_dir():
        return []
    q = str(query or "").strip().lower()
    terms = [t for t in re.split(r"\s+", q) if t]
    hits = []
    files = sorted(cdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                continue
        except Exception:
            continue
        title = str(d.get("title") or "")
        proj = str(d.get("project") or "")
        items = d.get("items") or []
        msgs = [
            f"{it.get('kind')}: {str(it.get('text') or '').strip()}"
            for it in items
            if isinstance(it, dict) and it.get("kind") in ("user", "assistant") and str(it.get("text") or "").strip()
        ]
        blob = "\n".join([title, proj] + msgs).lower()
        if not terms:
            score = 1
            snippet = " | ".join(msgs[-2:])[:360]
        else:
            score = sum(blob.count(t) for t in terms)
            if score <= 0:
                continue
            # Find best matching message snippet
            best_msg = next((m for m in msgs if any(t in m.lower() for t in terms)), msgs[0] if msgs else "")
            snippet = best_msg[:360]
        hits.append({
            "id": str(d.get("id") or f.stem),
            "title": title,
            "project": proj,
            "updated_at": str(d.get("updated_at") or ""),
            "score": score,
            "snippet": snippet,
        })
    if terms:
        hits.sort(key=lambda x: x["score"], reverse=True)
    return hits[: max(1, min(int(limit), 15))]


# ---------------------------------------------------------------- Bundled Skills & .md Guides Loader
def _asset_roots() -> list[Path]:
    """Return candidate roots containing skills/, docs/, agents/ (checkout first, then installed wheel)."""
    here = Path(__file__).resolve()
    roots = []
    repo_root = here.parents[2]
    wiki_root = here.with_name("wiki")
    for r in (repo_root, wiki_root):
        if r.is_dir():
            roots.append(r)
    return roots


def _parse_skill_meta(path: Path) -> tuple[str, str, bool]:
    """Extract (name, short_description, auto_invoke) from a SKILL.md or agent .md file."""
    text = path.read_text(encoding="utf-8", errors="replace")
    name = path.parent.name if path.name.upper() == "SKILL.MD" else path.stem
    desc = ""
    auto_invoke = True
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            fm = parts[1]
            m_name = re.search(r"^name:\s*(.+)$", fm, re.MULTILINE)
            m_desc = re.search(r"^description:\s*(.+)$", fm, re.MULTILINE)
            m_dmi = re.search(r"^disable-model-invocation:\s*(true|yes|1)\s*$", fm, re.MULTILINE | re.IGNORECASE)
            if m_name:
                name = m_name.group(1).strip().strip("\"'")
            if m_desc:
                desc = m_desc.group(1).strip().strip("\"'")
            if m_dmi:
                auto_invoke = False
    if not desc:
        for line in text.splitlines():
            s = line.strip()
            if s and not s.startswith("#") and not s.startswith("---"):
                desc = s
                break
    return name, desc[:180], auto_invoke


def list_skills() -> list[dict]:
    """List all bundled skills (skills/*/SKILL.md) and agents (agents/*.md)."""
    seen: dict[str, dict] = {}
    for root in _asset_roots():
        sdir = root / "skills"
        if sdir.is_dir():
            for p in sorted(sdir.glob("*/SKILL.md")):
                key = p.parent.name
                if key not in seen:
                    name, desc, auto_invoke = _parse_skill_meta(p)
                    seen[key] = {
                        "name": name or key,
                        "slug": key,
                        "kind": "skill",
                        "description": desc,
                        "auto_invoke": auto_invoke,
                        "path": str(p),
                    }
        adir = root / "agents"
        if adir.is_dir():
            for p in sorted(adir.glob("*.md")):
                key = p.stem
                if key not in seen:
                    name, desc, auto_invoke = _parse_skill_meta(p)
                    seen[key] = {
                        "name": name or key,
                        "slug": key,
                        "kind": "agent",
                        "description": desc,
                        "auto_invoke": auto_invoke,
                        "path": str(p),
                    }
    return list(seen.values())


def read_skill(name: str) -> str:
    """Read a bundled skill's SKILL.md (or agent .md) by name or slug."""
    want = str(name or "").strip().lower()
    if not want:
        names = ", ".join(s["slug"] for s in list_skills())
        return f"Available skills: {names}"
    skills = list_skills()
    match = next((s for s in skills if s["slug"].lower() == want or s["name"].lower() == want), None)
    if match is None:
        match = next((s for s in skills if want in s["slug"].lower() or want in s["name"].lower()), None)
    if match is None:
        names = ", ".join(s["slug"] for s in skills)
        return f"Unknown skill {name!r}. Available skills: {names}"
    return Path(match["path"]).read_text(encoding="utf-8", errors="replace")


def list_guides() -> list[dict]:
    """List all bundled Markdown guides and docs."""
    seen: dict[str, dict] = {}
    curated_desc = dict(CURATED_DOCS)
    for root in _asset_roots():
        candidates = []
        for sub in (root, root / "docs", root / "guides", root / "docs" / "guides"):
            if sub.is_dir():
                candidates.extend(sorted(sub.glob("*.md")))
        for p in candidates:
            fname = p.name
            if fname in seen:
                continue
            if fname in curated_desc or p.parent.name == "guides":
                desc = curated_desc.get(fname, "")
                if not desc:
                    _, desc, _ = _parse_skill_meta(p)
                seen[fname] = {"name": fname, "description": desc, "path": str(p)}
    # Order curated docs first, then remaining guides alphabetically
    ordered = [seen[k] for k, _ in CURATED_DOCS if k in seen]
    rest = [v for k, v in sorted(seen.items()) if k not in curated_desc]
    return ordered + rest


def read_guide(name: str, offset: int = 0) -> str:
    """Read a bundled .md guide/doc with pagination."""
    want = str(name or "").strip()
    guides = list_guides()
    if not want:
        return "Available guides: " + ", ".join(g["name"] for g in guides)
    wl = want.lower()
    match = next(
        (g for g in guides if g["name"].lower() == wl or g["name"].lower() == wl + ".md" or Path(g["name"]).stem.lower() == wl),
        None,
    )
    if match is None:
        match = next((g for g in guides if wl in g["name"].lower()), None)
    if match is None:
        return f"Unknown guide {name!r}. Available guides: " + ", ".join(g["name"] for g in guides)
    text = Path(match["path"]).read_text(encoding="utf-8", errors="replace")
    off = max(0, int(offset or 0))
    chunk = text[off : off + GUIDE_CHUNK_CHARS]
    if off + len(chunk) < len(text):
        chunk += f"\n\n[more in {match['name']}: call read_guide(name={match['name']!r}, offset={off + len(chunk)})]"
    return chunk


def skills_and_guides_prompt_index(include_on_demand: bool = False) -> str:
    """Compact static catalog of bundled skills & .md guides for system_prompt().

    Skills with `disable-model-invocation: true` stay out of the default prompt index
    to keep the system prompt lean, while remaining readable via knowledge(action='read_skill').
    """
    skills = list_skills()
    guides = list_guides()
    auto_skills = [s for s in skills if s.get("auto_invoke", True)]
    on_demand = [s for s in skills if not s.get("auto_invoke", True)]
    lines = ["Preloaded skills & guides (load any full workflow with knowledge(action='read_skill'|'read_guide', name=...)):"]
    if auto_skills:
        lines.append("Skills:")
        for s in auto_skills:
            lines.append(f"- {s['slug']}: {s['description']}")
    if on_demand:
        if include_on_demand:
            lines.append("On-demand specialist playbooks:")
            for s in on_demand:
                lines.append(f"- {s['slug']}: {s['description']}")
        else:
            lines.append("On-demand playbooks (load with read_skill): " + ", ".join(s["slug"] for s in on_demand))
    if guides:
        top = guides[:14]
        lines.append("Docs & Guides: " + ", ".join(g["name"] for g in top))
    return "\n".join(lines)
