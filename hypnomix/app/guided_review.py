"""Guided Review (2.3.0): Review as a full-window guided chat by default.

What runs, and when:
  quick_listen      reads the scan that was already made, ranks its findings, measures the bounce's loudness and true peak, and
                    takes a snapshot: fingerprints of the project's tracks and a copy of the bounce (not of its stems)
  start_deep_scan   a background job: `hypnomix scan` as a separate low-priority program for the checks the first scan left
                    out. It waits while you record or daw.lock is held, can be paused and cancelled, and what it finds on a
                    track you edited meanwhile is measured again, or marked as not checked again (app/guided_hooks.py)
  ask_listener      the cloud Listener, on the loudest part of the bounce, only after the person's click on the same card that
                    every listen asks with (what is sent, to whom, the cost). Never by itself
  cards             the findings one at a time; A/B clips only where `hypnomix ab` made them
  Taste Memory      an event for each Approve, Skip, Change, Undo and chosen side

Guided Review and the Advanced layout share the scan folder, its findings and decisions.json, so switching never loses
work. People who used HypnoMix before keep the Advanced layout with a one-time "Try guided Review" note.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import threading
import time
from urllib.parse import quote, urlencode
import uuid

from hypnomix.app import guided_hooks as GH
from hypnomix.core import atomic

_LOCK = threading.RLock()
_SESSIONS: dict[str, tuple] = {}        # guided_review.json's path -> (its size and time, the session read from it)
_JOBS_BY_ID: dict[str, dict] = {}       # job_id -> {id, dir, mode, label, started_at, job, published}: the jobs of this program

LAYOUT_MODES = ("guided", "advanced")
DEEPER_MODES = ("quick_mix", "repair", "mastering")
SEVERITY_WEIGHT = {"high": 3.0, "medium": 2.0, "med": 2.0, "low": 1.0, "info": 0.5}
AGREEMENT_BOOST = 1.45
UNVERIFIED_LISTENER_FACTOR = 0.55
TASTE_LESS_FACTOR = 0.72
TASTE_MORE_FACTOR = 1.12
HUMAN_DRIFT_MIN_PCT = 1.5
STATE_LOCK_S = 15.0                     # how long one writer of guided_review.json waits for another
# findings about one moment (a click, a late hit): two of them are the same only when they are at the same moment
_POINT_KINDS = frozenset({"clicks", "edges", "timing", "vocalign", "breaths", "tune"})
# how close two places must be to be one: a moment, a stretch of audio (seconds, then bars; a beat is 0.25 of a bar)
SAME_SPOT = {"s": 0.05, "bar": 0.01}
SAME_SPAN = {"s": 2.5, "bar": 0.25}
STALE_NOT_CHECKED = "This track changed since the snapshot and was not measured again: scan again to be sure."
LISTEN_QUESTION = (
    "List at most five problems worth fixing in this excerpt, the most important first. One line for each, exactly in this "
    "form: NOTE | m:ss | the instrument or voice | high, medium or low | the problem | a gentle fix. Times count from the "
    "start of the excerpt. Write nothing else.")

_DEEP_TOOLS = frozenset({"tune", "timing", "vocalign", "clicks", "breaths", "dehiss", "deess", "qc", "translate", "master"})
_TOOL_SUBJECT = {
    "tune": "tuning", "pitch": "tuning", "timing": "timing", "align": "timing", "vocalign": "timing",
    "tempomap": "timing", "tempomap_follow": "timing",
    "vocallevel": "vocals", "deess": "vocals", "breaths": "vocals", "voices": "harmonies", "harmony": "harmonies",
    "masking": "vocals", "smooth": "brightness", "harsh": "brightness", "tonal": "brightness",
    "devices": "compression", "sidechain": "compression", "duck": "reverb", "reverb": "reverb", "delay": "delay",
    "measure": "compression", "qc": "compression", "translate": "compression", "master": "compression",
    "cliplevel": "vocals", "dehiss": "noise", "clicks": "noise", "edges": "timing", "distortion": "compression",
    "bass": "bass", "drums": "drums", "guitars": "guitars", "keys": "keys",
}
_FIRST_SESSION_WHY = {
    "vocallevel": "Evens out quiet or loud vocal phrases without flattening your singing.",
    "deess": "Softens sharp 's' sounds only when they poke out, leaving the rest of the vocal bright.",
    "breaths": "Turns loud breaths down gently between lines instead of cutting them to silence.",
    "masking": "Carves a small pocket in a competing instrument so the lead stays clear.",
    "tune": "Nudges only off-pitch note centres toward the song's chords; vibrato and slides stay untouched.",
    "timing": "Nudges only the hits that trip the groove, keeping the human push and pull.",
    "tempomap_follow": "Fits the DAW grid to your playing's natural tempo drift — your audio is never stretched.",
    "compression": "Controls loud jumps so the mix feels steady without squashing dynamics.",
    "measure": "Checks loudness and true peak so streaming platforms and codecs don't clip your song.",
    "qc": "Checks headroom, phase, and clipping before you export.",
    "dehiss": "Reduces background hiss during gaps without dulling the instrument.",
    "clicks": "Smooths short clicks and edit pops at clip boundaries.",
    "edges": "Fixes fades or clip cuts that clipped the start of a word or hit.",
    "voices": "Balances harmonies slightly under the lead voice so the melody stays clear.",
    "cliplevel": "Brings quiet or hot clips closer to the track's normal level before plug-ins hit them.",
}


def _home_dir(home: Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    env = os.environ.get("HYPNOMIX_HOME")
    if env:
        return Path(env).expanduser()
    try:
        from hypnomix.core import paths
        return Path(paths.HOME).expanduser()
    except Exception:
        return Path("~/.hypnomix").expanduser()


def _layout_path(home: Path | None = None) -> Path:
    return _home_dir(home) / "review_layout.json"


def _has_existing_user_footprint(home: Path | None = None) -> bool:
    """True when this person has used HypnoMix before: preferences or a memory of theirs, or a scan in the app's scan folder.
    setup.json is not a sign of that: the installer writes it."""
    h = _home_dir(home)
    if any((h / name).is_file() for name in ("prefs.json", "prefs.toml", "memory.json")):
        return True
    try:
        from hypnomix.app import server as S
        return any(p.is_file() for p in (Path(S.work()) / "scan").glob("*/findings.json"))
    except OSError:
        return False


def settle_layout(home: Path | None = None) -> None:
    """Called when the app starts: write down, once, whether this person is new. Without it a new person's own first scan
    would make them look like an earlier user, and Review would open in the other layout the next time."""
    p = _layout_path(home)
    if p.exists():
        return
    pref = get_layout_pref(home=home)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_json(p, {"layout": pref["layout"], "explicit": False, "existing_user": pref["existing_user"],
                              "dismissed_try_note": False}, indent=1)
    except OSError:
        pass                                             # asked again at the next start


def get_layout_pref(home: Path | None = None, has_legacy_state: bool = False) -> dict:
    """Per-person Review layout preference.
    New users default to 'guided'. Existing users keep 'advanced' with a one-time 'Try guided Review' note.
    """
    p = _layout_path(home)
    raw = atomic.load_json(p, None, warn=False) if p.is_file() else None
    if isinstance(raw, dict) and raw.get("layout") in LAYOUT_MODES:
        dismissed = bool(raw.get("dismissed_try_note", False))
        explicit = bool(raw.get("explicit", True))
        return {
            "layout": raw["layout"],
            "explicit": explicit,
            "existing_user": bool(raw.get("existing_user", False)),
            "show_try_note": (raw["layout"] == "advanced" and not dismissed and not explicit),
            "dismissed_try_note": dismissed,
        }
    existing = bool(has_legacy_state) or _has_existing_user_footprint(home)
    if existing:
        return {
            "layout": "advanced",
            "explicit": False,
            "existing_user": True,
            "show_try_note": True,
            "dismissed_try_note": False,
        }
    return {
        "layout": "guided",
        "explicit": False,
        "existing_user": False,
        "show_try_note": False,
        "dismissed_try_note": False,
    }


def set_layout_pref(layout: str | None = None, *, home: Path | None = None, dismiss_try_note: bool | None = None,
                    existing_user: bool | None = None) -> dict:
    """Persist per-person Review layout preference ('guided' | 'advanced') and/or dismiss the one-time note."""
    cur = get_layout_pref(home=home)
    chosen = cur["layout"] if layout is None else str(layout).strip().lower()
    if chosen not in LAYOUT_MODES:
        raise ValueError("layout must be 'guided' or 'advanced'")
    explicit = True if layout is not None else cur["explicit"]
    dismissed = cur["dismissed_try_note"] if dismiss_try_note is None else bool(dismiss_try_note)
    if chosen == "guided":
        dismissed = True
    doc = {
        "layout": chosen,
        "explicit": explicit,
        "existing_user": cur["existing_user"] if existing_user is None else bool(existing_user),
        "dismissed_try_note": dismissed,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    p = _layout_path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_json(p, doc, indent=1)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return get_layout_pref(home=home)


# ---------------------------------------------------------------- Listener status & excerpt helper
def listener_status() -> dict:
    """Is the optional Listener ready to hear a song: one is chosen, and it has its key (or runs on this computer)."""
    try:
        from hypnomix.app import chat as CH
        from hypnomix.ears import critique as L
        conf = CH.load_conf()
        listen = conf.get("listen") or {}
        prov = str(listen.get("provider") or "").strip()
        model = str((listen.get("models") or {}).get(prov) or "").strip()
        if prov in L.LISTENERS:
            if L.LISTENERS[prov].get("local") or L.listener(prov)[3]:
                lbl = L.LISTENERS[prov].get("label") or prov
                return {"configured": True, "provider": prov, "model": model or L.LISTENERS[prov].get("model", ""),
                        "label": lbl, "note": f"Listener ready ({lbl})."}
            return {"configured": False, "provider": prov, "model": model,
                    "label": L.LISTENERS[prov].get("label") or prov,
                    "note": "Local scan only — a Listener is chosen, but no key is saved for it yet.",
                    "offer_setup": True}
    except Exception:
        pass
    return {"configured": False, "provider": "", "model": "", "label": "",
            "note": "Local scan only — no Listener is set up.", "offer_setup": True}


def pick_loudest_excerpt(audio_path: Path, max_seconds: float = 45.0) -> tuple[float, float]:
    """Find the loudest 30–60 s excerpt (usually the chorus) in an audio file for a fast Listener pass."""
    try:
        import numpy as np
        import soundfile as sf
        info = sf.info(str(audio_path))
        dur = float(info.duration or 0.0)
        if dur <= 0:
            return 0.0, 0.0
        win = min(max(30.0, min(60.0, float(max_seconds))), dur)
        if dur <= win + 1.0:
            return 0.0, round(dur, 2)
        sr = int(info.samplerate or 44100)
        hop_s = 2.0
        best_rms, best_t = -1.0, 0.0
        with sf.SoundFile(str(audio_path)) as fh:
            block = int(sr * hop_s)
            energies = []
            while True:
                data = fh.read(block, dtype="float32", always_2d=True)
                if len(data) == 0:
                    break
                energies.append(float(np.sqrt(np.mean(data * data))))
        win_hops = max(1, int(round(win / hop_s)))
        for i in range(max(1, len(energies) - win_hops + 1)):
            score = sum(energies[i:i + win_hops]) / win_hops
            if score > best_rms:
                best_rms, best_t = score, i * hop_s
        return round(best_t, 2), round(min(dur, best_t + win), 2)
    except Exception:
        return 0.0, float(max_seconds)


# ---------------------------------------------------------------- Ranking, Merge, Dedup & Taste Memory
def _norm_sev(v) -> str:
    s = str(v or "medium").strip().lower()
    if s in ("high", "bad", "error", "critical"):
        return "high"
    if s in ("med", "medium", "warn", "warning"):
        return "medium"
    if s in ("low", "minor"):
        return "low"
    return "info"


def _clamp01(v, default=0.75) -> float:
    try:
        n = float(v)
        if n != n:
            return default
        if n > 1.0 and n <= 100.0:
            n = n / 100.0
        return max(0.05, min(1.0, n))
    except (TypeError, ValueError):
        return default


def _infer_fix_kind(raw: dict) -> str:
    tool = str(raw.get("tool") or "").strip().lower()
    kind = str(raw.get("kind") or raw.get("fix_kind") or "").strip().lower()
    blob = " ".join(str(raw.get(k) or "") for k in ("tool", "kind", "fix_kind", "title", "problem", "fix", "why")).lower()
    if "tempomap" in blob or "tempo drift" in blob or "follows it" in blob:
        return "tempomap_follow"
    if tool in ("vocallevel", "deess", "breaths", "masking", "tune", "timing", "vocalign", "dehiss",
                "clicks", "edges", "voices", "cliplevel", "measure", "qc", "translate", "smooth", "harsh"):
        return tool
    if "compress" in blob or "pumping" in blob or "limiter" in blob or "dynamics" in blob:
        return "compression"
    if "reverb" in blob or "wet" in blob or "wash" in blob or "muddy room" in blob:
        return "reverb"
    if "sibilan" in blob or "de-ess" in blob or "deess" in blob or "harsh s" in blob:
        return "deess"
    if "mask" in blob or "clash" in blob or "mud" in blob or "fight" in blob:
        return "masking"
    if "pitch" in blob or "flat" in blob or "sharp" in blob or "out of tune" in blob:
        return "tune"
    if "timing" in blob or "late" in blob or "early" in blob or "off beat" in blob:
        return "timing"
    if "true peak" in blob or "dbtp" in blob or "clipping" in blob or "lufs" in blob or "loudness" in blob:
        return "measure"
    if "hiss" in blob or "noise" in blob or "hum" in blob:
        return "dehiss"
    if "click" in blob or "pop" in blob or "crackle" in blob:
        return "clicks"
    if "breath" in blob:
        return "breaths"
    if "vocal" in blob and ("level" in blob or "loud" in blob or "quiet" in blob or "buried" in blob):
        return "vocallevel"
    if "bass" in blob or "low end" in blob or "sub" in blob:
        return "bass"
    return kind or tool or "mix"


def _infer_subject(fix_kind: str, track: str = "", text: str = "") -> str:
    if fix_kind in _TOOL_SUBJECT:
        return _TOOL_SUBJECT[fix_kind]
    try:
        from hypnomix.store import taste_memory as TM
        s = TM.role_subject(track) or TM.role_subject(text)
        if s:
            return s
    except Exception:
        pass
    return fix_kind or "fix"


def _format_where(raw: dict) -> str:
    if raw.get("where"):
        return str(raw["where"]).strip()
    bits = []
    tr = str(raw.get("engine_track") or raw.get("track") or "").strip()
    if tr:
        bits.append(tr)
    rng = raw.get("range")
    if isinstance(rng, dict) and rng.get("from") is not None and rng.get("to") is not None:
        bits.append(f"{_fmt_clock(rng['from'])}–{_fmt_clock(rng['to'])}")
    elif raw.get("at_s") is not None:
        bits.append(_fmt_clock(raw["at_s"]))
    elif raw.get("bar"):
        bits.append(f"bar {raw['bar']}")
    elif raw.get("bars"):
        b = raw["bars"]
        bits.append(f"bars {b[0]}–{b[-1]}" if isinstance(b, (list, tuple)) and len(b) >= 2 else f"bar {b}")
    return " · ".join(bits) or "Whole song"


def _fmt_clock(sec) -> str:
    try:
        s = max(0, int(round(float(sec))))
        m, r = divmod(s, 60)
        return f"{m}:{r:02d}"
    except (TypeError, ValueError):
        return "0:00"


def _extract_range(raw: dict) -> dict | None:
    rng = raw.get("range")
    if isinstance(rng, dict) and rng.get("from") is not None and rng.get("to") is not None:
        try:
            a, b = float(rng["from"]), float(rng["to"])
            if b > a >= 0:
                return {"from": round(a, 2), "to": round(b, 2)}
        except (TypeError, ValueError):
            pass
    if raw.get("at_s") is not None:
        try:
            at = max(0.0, float(raw["at_s"]))
            return {"from": round(max(0.0, at - 2.0), 2), "to": round(at + 6.0, 2)}
        except (TypeError, ValueError):
            pass
    return None


_COMMAND = re.compile(r"`[^`]*(?:hypnomix |fix DIR|--)[^`]*`")
_PLAIN_FIX = {
    "voices": "Turns the higher parts down a little, only where they cover the part below them. The lead is never turned down, and nothing is turned up.",
    "translate": "How the mix holds up on a phone, in mono and on small speakers. The Advanced layout shows the whole check.",
    "qc": "The checks a finished file has to pass before a release. The Advanced layout lists each one.",
}


def _plain_title(raw: dict, track: str) -> str:
    """The scan's words as a headline: whose problem it is, and a capital first."""
    said = str(raw.get("title") or "").strip()
    if said:
        return said
    text = str(raw.get("problem") or raw.get("group_title") or "").strip()
    if str(raw.get("tool") or "").lower() == "qc":
        text = "The mix does not pass all release checks yet"
    elif str(raw.get("tool") or "").lower() == "translate" and text.lower().startswith("translate of"):
        text = "How the mix holds up on other speakers"
    elif text and track and track.lower() not in ("mix", "vocals", "(whole song)", "(vocal parts)"):
        if text.startswith("fights with "):
            text = f"{track} {text}"
        elif str(raw.get("tool") or "").lower() in ("tune", "timing"):
            text = re.sub(r"^OPTIONAL \([^)]*\)\. ", "(optional) ", text).replace("LOW END: ", "low end, ")
            text = f"{track}: {text}"
    return text[:1].upper() + text[1:]


def _plain_fix(raw: dict) -> str:
    """What the fix does, for a person: the scan's own words also speak to an assistant and to the command line."""
    said = str(raw.get("why") or "").strip()
    if said:
        return said
    tool, text = str(raw.get("tool") or "").lower(), str(raw.get("fix") or raw.get("problem") or "").strip()
    if tool in _PLAIN_FIX and (tool != "voices" or _COMMAND.search(text)):
        return _PLAIN_FIX[tool]
    if tool == "masking":
        text = re.sub(r" \(bell, Q [\d.]+\)| on the DAW's own EQ", "", text.split(": written as")[0])
    elif tool == "order":
        text = text.split(" ON BY DEFAULT")[0]
    elif tool == "tune":
        text = re.sub(r"\b1 notes\b", "1 note", text)
    text = re.sub(r",? (?:or|with) `[^`]*(?:hypnomix |--)[^`]*`", "", text)
    if _COMMAND.search(text):
        if tool == "measure":
            text = "Set the loudness on the Final Limiter when you are happy with the mix."
        else:
            text = " ".join(x for x in re.split(r"(?<=[.;]) ", text) if not _COMMAND.search(x)).strip(" ;")
    return text[:1].upper() + text[1:]


def normalize_scan_finding(raw: dict, idx: int = 0, scan_pass: str = "quick") -> dict:
    """Convert a local scan finding into the unified Guided Review schema."""
    fid = str(raw.get("id") or f"scan-{idx + 1}").strip()
    fix_kind = _infer_fix_kind(raw)
    track = str(raw.get("engine_track") or raw.get("track") or "").strip()
    sev = _norm_sev(raw.get("severity") or raw.get("sev"))
    conf = _clamp01(raw.get("confidence"), 0.85 if sev == "high" else 0.78)
    aud = _clamp01(raw.get("audibility"), 0.9 if sev == "high" else 0.75 if sev == "medium" else 0.55)
    title = _plain_title(raw, track) or fix_kind.replace("_", " ").title()
    if len(title) > 120:
        title = title[:117].rstrip() + "…"
    why = _plain_fix(raw)
    if not why:
        why = _FIRST_SESSION_WHY.get(fix_kind, "Suggested based on local audio measurement.")
    needs_deep = bool(raw.get("needs_deeper_scan"))
    deeper_mode = str(raw.get("deeper_mode") or "").strip()
    if not needs_deep and scan_pass == "quick" and (fix_kind in _DEEP_TOOLS or str(raw.get("tool") or "").lower() in _DEEP_TOOLS):
        needs_deep = True
    if needs_deep and not deeper_mode:
        deeper_mode = "mastering" if fix_kind in ("measure", "qc", "translate", "master") else "repair"
    subj = _infer_subject(fix_kind, track, f"{title} {raw.get('why') or raw.get('fix') or why}")
    return {
        "id": fid,
        "title": title,
        "why": why,
        "where": _format_where(raw),
        "source": "scan",
        "severity": sev,
        "confidence": round(conf, 3),
        "audibility": round(aud, 3),
        "fix_kind": fix_kind,
        "subject": subj,
        "needs_deeper_scan": needs_deep,
        "deeper_mode": deeper_mode,
        "verified": True,
        "badge": "",
        "track": track,
        "at_s": raw.get("at_s"),
        "range": _extract_range(raw),
        "ab": raw.get("ab") if isinstance(raw.get("ab"), dict) else None,
        "state": "open",
        "amount": raw.get("default_amount"),
        "note": "",
        "stale": False,
        "stale_note": "",
        "added_at": float(raw.get("added_at") or time.time()),
        "scan_pass": scan_pass,
        "human_drift": raw.get("human_drift"),
        "taste_note": "",
        "score": 0.0,
        "raw": copy.deepcopy(raw),
    }


def normalize_listener_note(raw, idx: int = 0) -> dict:
    """Convert a Listener finding (dict or plain sentence) into the unified schema, unverified until checked locally."""
    if isinstance(raw, str):
        raw = {"title": raw.strip(), "why": raw.strip()}
    raw = dict(raw or {})
    fid = str(raw.get("id") or f"listener-{idx + 1}").strip()
    fix_kind = _infer_fix_kind(raw)
    track = str(raw.get("track") or raw.get("engine_track") or "").strip()
    sev = _norm_sev(raw.get("severity") or raw.get("sev") or "medium")
    conf = _clamp01(raw.get("confidence"), 0.72)
    aud = _clamp01(raw.get("audibility"), 0.8)
    title = str(raw.get("title") or raw.get("problem") or raw.get("note") or "Listener note").strip()
    if len(title) > 120:
        title = title[:117].rstrip() + "…"
    why = str(raw.get("why") or raw.get("fix") or raw.get("note") or title).strip()
    subj = _infer_subject(fix_kind, track, f"{title} {why}")
    return {
        "id": fid,
        "title": title,
        "why": why,
        "where": _format_where(raw),
        "source": "listener",
        "severity": sev,
        "confidence": round(conf, 3),
        "audibility": round(aud, 3),
        "fix_kind": fix_kind,
        "subject": subj,
        "needs_deeper_scan": bool(raw.get("needs_deeper_scan", False)),
        "deeper_mode": str(raw.get("deeper_mode") or ""),
        "verified": False,
        "badge": "heard, not measured",
        "track": track,
        "at_s": raw.get("at_s"),
        "range": _extract_range(raw),
        "ab": None,
        "state": "open",
        "amount": None,
        "note": "",
        "stale": False,
        "stale_note": "",
        "added_at": float(raw.get("added_at") or time.time()),
        "scan_pass": "quick",
        "human_drift": None,
        "taste_note": "",
        "score": 0.0,
        "raw": copy.deepcopy(raw),
    }


def _tracks_match(a: str, b: str) -> bool:
    ta, tb = str(a or "").strip().lower(), str(b or "").strip().lower()
    if not ta or not tb:
        return True
    if ta == tb or ta in tb or tb in ta:
        return True
    try:
        from hypnomix.store import taste_memory as TM
        ra, rb = TM.role_subject(ta), TM.role_subject(tb)
        return bool(ra and rb and ra == rb)
    except Exception:
        return False


def _number(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def _spot(item: dict) -> tuple | None:
    """Where a finding is, as ("s" | "bar", from, to), or None when it does not say."""
    raw = item.get("raw") if isinstance(item.get("raw"), dict) else {}
    rng = raw.get("range")
    if isinstance(rng, dict):
        a, b = _number(rng.get("from")), _number(rng.get("to"))
        if a is not None and b is not None:
            return "s", a, b
    at = _number(item.get("at_s"))
    if at is not None:
        return "s", at, at
    bars = raw.get("bars") if raw.get("bars") else raw.get("bar")
    nums = [_number(x) for x in (bars if isinstance(bars, (list, tuple)) else [bars])]
    nums = [x for x in nums if x is not None]
    if nums:
        return "bar", min(nums), max(nums)
    from hypnomix.workflow import scan as SC
    unit, nums = SC._position(raw.get("where"))
    return (unit, min(nums), max(nums)) if nums else None


def _same_issue(a: dict, b: dict) -> bool:
    """True only when two scan findings are the same problem in the same place: the same check, on the same track, at the same
    moment. A shared subject ("vocals") is not enough, and neither is a place one of them does not give: when in doubt both
    stay in the list."""
    ra, rb = a.get("raw") or {}, b.get("raw") or {}
    if a["fix_kind"] != b["fix_kind"]:
        return False
    if any(str(ra.get(k) or "").lower() != str(rb.get(k) or "").lower() for k in ("tool", "kind", "device")):
        return False
    if str(a.get("track") or "").strip().lower() != str(b.get("track") or "").strip().lower():
        return False
    sa, sb = _spot(a), _spot(b)
    if sa is None and sb is None:                        # a place only as text ("7.4.10", "113 Hz", or none): the same text
        return a["title"].strip().lower() == b["title"].strip().lower() and a["where"] == b["where"]
    if sa is None or sb is None or sa[0] != sb[0]:
        return False
    tol = (SAME_SPOT if a["fix_kind"] in _POINT_KINDS else SAME_SPAN)[sa[0]]
    return abs(sa[1] - sb[1]) <= tol and abs(sa[2] - sb[2]) <= tol


def _listener_agrees(m: dict, ln: dict) -> bool:
    """True when a Listener's note is about what a finding measured. Its words are added to that finding, never dropped."""
    same_kind = m["fix_kind"] == ln["fix_kind"]
    if not same_kind and (m["subject"] != ln["subject"] or m["subject"] in ("fix", "mix")):
        return False
    if not _tracks_match(m.get("track", ""), ln.get("track", "")):
        return False
    sa, sb = _spot(m), _spot(ln)
    if sa is None or sb is None or sa[0] != sb[0]:
        return same_kind                                 # no common clock: only the very same kind of problem counts
    return max(sa[1], sb[1]) - min(sa[2], sb[2]) <= (10.0 if sa[0] == "s" else 2.0)


def _free_id(want: str, taken) -> str:
    n, fid = 2, want
    while fid in taken:
        fid, n = f"{want}~{n}", n + 1
    return fid


def _overlay_decisions(items: list[dict], dec: dict) -> None:
    """Show each finding as decisions.json has it now, whoever wrote it: this page, the Advanced layout, the command line."""
    for f in items:
        d = dec.get(f.get("id"))
        d = {"decision": d} if isinstance(d, str) else d if isinstance(d, dict) else {}
        if d.get("decision"):
            f["state"] = str(d["decision"])
            if d.get("amount") is not None:
                f["amount"] = d["amount"]
            f["note"] = str(d.get("note") or "")
        elif f.get("state") in ("approve", "skip", "change"):
            f["state"], f["note"] = "open", ""


def _verify_against_metrics(item: dict, metrics: dict | None) -> str:
    """Check a Listener-only note against local mix/track measurements ('Gemini listen before final').
    Returns a short verification line when measured locally, else '' (remains 'heard, not measured')."""
    if not isinstance(metrics, dict) or not metrics:
        return ""
    fk = item.get("fix_kind") or ""
    blob = f"{item.get('title', '')} {item.get('why', '')}".lower()
    tp = metrics.get("true_peak_dbtp")
    lufs = metrics.get("integrated_lufs")
    harsh = metrics.get("harshness_db")
    crest = metrics.get("crest_factor_db")
    low_excess = metrics.get("low_end_excess_db")
    if (fk in ("measure", "qc", "translate") or "peak" in blob or "clip" in blob) and isinstance(tp, (int, float)) and tp > -1.0:
        return f"Confirmed locally: true peak {tp:+.1f} dBTP"
    if (fk in ("measure", "compression") or "loud" in blob or "quiet" in blob) and isinstance(lufs, (int, float)):
        if ("quiet" in blob and lufs < -16.0) or ("loud" in blob and lufs > -8.0):
            return f"Confirmed locally: integrated loudness {lufs:.1f} LUFS"
    if (fk in ("deess", "harsh", "smooth") or "harsh" in blob or "sibilan" in blob or "bright" in blob) and isinstance(harsh, (int, float)) and harsh >= 2.5:
        return f"Confirmed locally: 2–6 kHz build-up +{harsh:.1f} dB"
    if (fk == "compression" or "squash" in blob or "over-compress" in blob or "pump" in blob) and isinstance(crest, (int, float)) and crest < 7.0:
        return f"Confirmed locally: tight crest factor ({crest:.1f} dB)"
    if (fk in ("bass", "masking") or "mud" in blob or "boomy" in blob or "low end" in blob) and isinstance(low_excess, (int, float)) and low_excess >= 2.5:
        return f"Confirmed locally: low-end build-up +{low_excess:.1f} dB"
    return ""


def _taste_multipliers(home: Path | None = None, project: str = "") -> dict[str, tuple[float, str]]:
    """Return {subject: (multiplier, note)} from Taste Memory. Only reorders — never hides findings."""
    out: dict[str, tuple[float, str]] = {}
    try:
        from hypnomix.store import taste_memory as TM
        for les in TM.used(project=project, home=home):
            subj = str(les.get("subject") or "").lower()
            if not subj:
                continue
            if les.get("direction") == "less":
                out[subj] = (TASTE_LESS_FACTOR, f"Lowered: you usually prefer less {subj}.")
            elif les.get("direction") == "more":
                out[subj] = (TASTE_MORE_FACTOR, f"Prioritized: you usually ask for more {subj}.")
        # Also look at repeated guided rejects/skips or accepts even before a formal lesson forms
        reject_counts: dict[str, int] = {}
        accept_counts: dict[str, int] = {}
        for ev in TM.events(home=home):
            if ev.get("source") != "person":
                continue
            if ev.get("project") and project and ev["project"] != project:
                continue
            subj = str(ev.get("subject") or "").lower()
            if not subj:
                continue
            if ev.get("kind") in ("reject", "undo"):
                reject_counts[subj] = reject_counts.get(subj, 0) + 1
            elif ev.get("kind") in ("accept", "ab_choice"):
                accept_counts[subj] = accept_counts.get(subj, 0) + 1
        for subj, n in reject_counts.items():
            if subj not in out and n >= 2 and n > accept_counts.get(subj, 0):
                out[subj] = (TASTE_LESS_FACTOR, f"Lowered: you skipped {subj} {TM.times(n)}.")
        for subj, n in accept_counts.items():
            if subj not in out and n >= 2 and n > reject_counts.get(subj, 0):
                out[subj] = (TASTE_MORE_FACTOR, f"Prioritized: you approved {subj} {TM.times(n)}.")
    except Exception:
        pass
    return out


def _detect_human_tempo_drift(scan_findings: list[dict], local_metrics: dict | None, tempo_drift: float | None) -> float | None:
    """Return tempo drift percentage if human wander >= HUMAN_DRIFT_MIN_PCT, else None."""
    candidates = []
    if isinstance(tempo_drift, (int, float)):
        candidates.append(abs(float(tempo_drift)))
    if isinstance(local_metrics, dict):
        for k in ("tempo_drift_pct", "wander_pct", "bpm_wander_pct"):
            v = local_metrics.get(k)
            if isinstance(v, (int, float)):
                candidates.append(abs(float(v)))
    for f in scan_findings or []:
        for k in ("tempo_drift_pct", "wander_pct", "human_drift"):
            v = f.get(k)
            if isinstance(v, (int, float)):
                candidates.append(abs(float(v)))
    best = max(candidates) if candidates else 0.0
    return round(best, 1) if best >= HUMAN_DRIFT_MIN_PCT else None


def merge_and_rank(scan_findings: list[dict], listener_notes: list | None = None, *,
                   local_metrics: dict | None = None, decisions: dict | None = None,
                   home: Path | None = None, project: str = "", tempo_drift: float | None = None,
                   scan_pass: str = "quick", goals: str = "") -> list[dict]:
    """Merge local scan + Listener findings into one deduplicated, verified, Taste-Memory-ordered list.

    - importance = severity * confidence * audibility
    - `source == 'both'` (scan + listener agree) gets AGREEMENT_BOOST
    - only the same problem in the same place is merged; what was merged into a finding is named in its `also`
    - Unverified listener notes stay marked 'heard, not measured' and are demoted by UNVERIFIED_LISTENER_FACTOR
    - Taste Memory reorders items (never hides them)
    - Human tempo drift surfaces as a human-first grid-follow offer
    """
    dec = decisions if isinstance(decisions, dict) else {}
    merged: list[dict] = []

    # 1. Normalize & deduplicate scan findings
    for idx, raw in enumerate(scan_findings or []):
        if not isinstance(raw, dict):
            continue
        item = raw if (raw.get("source") in ("scan", "listener", "both") and "fix_kind" in raw and "verified" in raw) else normalize_scan_finding(raw, idx, scan_pass=scan_pass)
        item = copy.deepcopy(item)
        item["taste_note"] = ""
        dup = next((m for m in merged if _same_issue(m, item)), None)
        if dup is not None:
            if SEVERITY_WEIGHT.get(item["severity"], 1.0) > SEVERITY_WEIGHT.get(dup["severity"], 1.0):
                dup["severity"] = item["severity"]
            dup["confidence"] = round(max(dup["confidence"], item["confidence"]), 3)
            dup["audibility"] = round(max(dup["audibility"], item["audibility"]), 3)
            if item.get("ab") and not dup.get("ab"):
                dup["ab"] = item["ab"]
            if item["id"] != dup["id"] and item["id"] not in [x["id"] for x in dup.get("also") or []]:
                dup.setdefault("also", []).append({"id": item["id"], "title": item["title"], "where": item["where"]})
            continue
        item["id"] = _free_id(item["id"], {m["id"] for m in merged})     # two findings that share an id are still two findings
        merged.append(item)

    # 2. Merge / verify Listener notes
    for idx, raw in enumerate(listener_notes or []):
        ln = normalize_listener_note(raw, idx)
        agree = [m for m in merged if m["source"] != "listener" and _listener_agrees(m, ln)]
        match = next((m for m in agree if m["fix_kind"] == ln["fix_kind"]), agree[0] if agree else None)
        if match is not None:
            match["source"] = "both"
            match["verified"] = True
            match["badge"] = "Scan + Listener"
            match["confidence"] = round(min(1.0, max(match["confidence"], ln["confidence"]) + 0.08), 3)
            match["audibility"] = round(max(match["audibility"], ln["audibility"]), 3)
            if ln["why"] and ln["why"].lower() not in match["why"].lower():
                match["why"] = f"{match['why']} (Listener also heard: {ln['why']})"
            continue
        # Check against local measurements before ranking high
        verified_note = _verify_against_metrics(ln, local_metrics)
        if verified_note:
            ln["verified"] = True
            ln["badge"] = "Measured"
            ln["why"] = f"{ln['why']} ({verified_note}.)"
        else:
            ln["verified"] = False
            ln["badge"] = "heard, not measured"
        ln["id"] = _free_id(ln["id"], {m["id"] for m in merged})
        merged.append(ln)

    # 3. Surface human tempo drift if detected and not already present
    drift = _detect_human_tempo_drift(scan_findings, local_metrics, tempo_drift)
    if drift is not None and not any(m.get("fix_kind") == "tempomap_follow" for m in merged):
        drift_str = f"{drift:.1f}".rstrip("0").rstrip(".")
        merged.append({
            "id": "tempo-drift-human",
            "title": f"Human tempo drift (±{drift_str}%)",
            "why": f"This song drifts ±{drift_str}% (human); want a grid that follows it? Your audio stays untouched.",
            "where": "Whole song",
            "source": "scan",
            "severity": "medium" if drift < 5.0 else "high",
            "confidence": 0.9,
            "audibility": 0.85,
            "fix_kind": "tempomap_follow",
            "subject": "timing",
            "needs_deeper_scan": False,
            "deeper_mode": "",
            "verified": True,
            "badge": "Human-first",
            "track": "",
            "at_s": None,
            "range": None,
            "ab": None,
            "state": "open",
            "amount": None,
            "note": "",
            "stale": False,
            "stale_note": "",
            "added_at": time.time(),
            "scan_pass": scan_pass,
            "human_drift": drift,
            "taste_note": "",
            "score": 0.0,
            "raw": {"id": "tempo-drift-human", "tool": "tempomap", "human_drift": drift},
        })

    # 4. Score with agreement boost, unverified-listener demotion, Taste Memory, and goals alignment
    taste_map = _taste_multipliers(home=home, project=project)
    goal_words = set(re.findall(r"[a-z]{3,}", str(goals or "").lower()))

    for idx, item in enumerate(merged):
        sev_w = SEVERITY_WEIGHT.get(item["severity"], 1.0)
        score = sev_w * float(item["confidence"]) * float(item["audibility"])
        if item["source"] == "both":
            score *= AGREEMENT_BOOST
        elif item["source"] == "listener" and not item["verified"]:
            score *= UNVERIFIED_LISTENER_FACTOR

        # Taste Memory: reorder only, never hide
        tm_hit = taste_map.get(item["subject"]) or taste_map.get(item["fix_kind"])
        if tm_hit:
            mult, tnote = tm_hit
            score *= mult
            item["taste_note"] = tnote

        # Gentle relevance boost when matching the person's stated goals
        if goal_words:
            blob = f"{item['title']} {item['why']} {item['track']} {item['subject']} {item['fix_kind']}".lower()
            if any(w in blob for w in goal_words):
                score *= 1.15

        item["score"] = round(score, 4)
        item["_ord"] = idx

    _overlay_decisions(merged, dec)
    merged.sort(key=lambda x: (-x["score"], 0 if x["source"] == "both" else 1, 0 if x["verified"] else 1, x["_ord"]))
    for m in merged:
        m.pop("_ord", None)
    return merged


# ---------------------------------------------------------------- Immutable Snapshot & Stale Findings Check
def _hash_file_meta(path: Path | None) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.is_file():
        return ""
    try:
        st = p.stat()
        h = hashlib.sha256()
        h.update(f"{p.name}:{st.st_size}:{int(st.st_mtime_ns)}".encode("utf-8"))
        if st.st_size <= 2_000_000:
            h.update(p.read_bytes())
        return h.hexdigest()[:16]
    except OSError:
        return ""


def _normalize_tracks_state(tracks) -> dict[str, dict]:
    """Build deterministic per-track & per-region fingerprint map from list or dict."""
    out: dict[str, dict] = {}

    def put(name, th, regs):
        was = out.get(name.lower())
        if was:                                          # two tracks with one name: a change to either one counts
            th = hashlib.sha256(f"{was['hash']}+{th}".encode()).hexdigest()[:16]
            regs = was["regions"] + regs
        out[name.lower()] = {"name": name, "hash": th, "regions": regs}
    if isinstance(tracks, dict):
        for k, v in tracks.items():
            name = str(k).strip()
            if not name:
                continue
            if isinstance(v, dict):
                regs = v.get("regions") if isinstance(v.get("regions"), list) else []
                th = str(v.get("hash") or hashlib.sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:16])
                put(name, th, regs)
            else:
                put(name, str(v), [])
    elif isinstance(tracks, list):
        for t in tracks:
            if not isinstance(t, dict):
                continue
            name = str(t.get("name") or t.get("id") or "").strip()
            if not name:
                continue
            regs = t.get("regions") or t.get("clips") or []
            norm_regs = []
            for r in regs:
                if not isinstance(r, dict):
                    continue
                r_start = float(r.get("start_s", r.get("start", 0.0)) or 0.0)
                r_len = float(r.get("len_s", r.get("length", 0.0)) or 0.0)
                r_end = float(r.get("end_s", r.get("end", r_start + r_len)) or (r_start + r_len))
                rh = str(r.get("hash") or hashlib.sha256(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest()[:12])
                norm_regs.append({"id": str(r.get("id") or ""), "start": round(r_start, 3), "end": round(r_end, 3), "hash": rh})
            th = str(t.get("hash") or hashlib.sha256(json.dumps({"name": name, "fader": t.get("faderDb"), "regions": norm_regs}, sort_keys=True, default=str).encode()).hexdigest()[:16])
            put(name, th, norm_regs)
    return out


def create_snapshot(scan_dir: Path, *, session_path: Path | None = None, tracks=None,
                    bounce_path: Path | None = None, previous: dict | None = None) -> dict:
    """What the song is now: a fingerprint of the project file and of each track and region, and a copy of the bounce, so that
    a background scan never reads a file you are writing again. Stems are not copied. When the bounce cannot be copied the
    snapshot has none and says why (`bounce_error`): the live bounce is never used in its place.
    `previous`: an earlier snapshot, whose copy is used again when the bounce has not changed."""
    sd = Path(scan_dir)
    snap_id = "snap_" + uuid.uuid4().hex[:10]
    track_map = _normalize_tracks_state(tracks)

    snap_bounce, bounce_error, mark = "", "", None
    if bounce_path:
        bp = Path(bounce_path)
        mark = GH._file_mark(bp)
        had = (previous or {}).get("bounce_path") or ""
        if had and (previous or {}).get("bounce_mark") == mark and Path(had).is_file():
            snap_bounce = had
        else:
            try:
                snap_bounce = str(GH.copy_in_pieces(bp, sd / "guided_snapshot" / snap_id / bp.name))
            except OSError as e:
                bounce_error = f"the bounce could not be copied ({e.strerror or type(e).__name__})"

    file_hash = _hash_file_meta(session_path)
    snap = {
        "id": snap_id,
        "created_at": time.time(),
        "session_path": str(session_path) if session_path else "",
        "file_hash": file_hash,
        "set_hash": _set_hash(file_hash, track_map),
        "tracks": track_map,
        "bounce_path": snap_bounce,
        "bounce_mark": mark if snap_bounce else None,
        "bounce_error": bounce_error,
    }
    atomic.write_json(sd / "guided_snapshot.json", snap, indent=1)
    return snap


def _set_hash(file_hash: str, track_map: dict) -> str:
    h = hashlib.sha256()
    h.update(file_hash.encode("utf-8"))
    h.update(json.dumps(track_map, sort_keys=True, default=str).encode("utf-8"))
    return h.hexdigest()[:16]


def _take_snapshot(scan_dir: Path, previous: dict | None = None) -> dict:
    """A snapshot of the song this scan was made from, as it is saved on disk now."""
    src = GH.source_of(scan_dir)
    session = GH.project_file(src["path"]) if src["kind"] in ("als", "project") else None
    return create_snapshot(scan_dir, session_path=session, tracks=GH.tracks_of(src["path"]), bounce_path=src["mix"], previous=previous)


def _drop_old_snapshots(scan_dir: Path, keep: str) -> None:
    """Delete the bounce copies of earlier snapshots. Only called while no background scan of this folder is running."""
    root = Path(scan_dir) / "guided_snapshot"
    kept = Path(keep).parent if keep else None
    try:
        for p in root.iterdir():
            if p == kept or not p.name.startswith("snap_"):
                continue
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink()
    except OSError:
        pass
    shutil.rmtree(Path(scan_dir) / "guided_deep", ignore_errors=True)    # left by a scan whose program was ended


def current_session_state(snapshot: dict, *, session_path: Path | None = None, tracks=None) -> dict:
    """Capture current session state in the same shape as snapshot for staleness comparisons."""
    sp = Path(session_path) if session_path else (Path(snapshot["session_path"]) if snapshot.get("session_path") else None)
    file_hash = _hash_file_meta(sp) if sp else snapshot.get("file_hash", "")
    track_map = _normalize_tracks_state(tracks) if tracks is not None else copy.deepcopy(snapshot.get("tracks") or {})
    return {"file_hash": file_hash, "set_hash": _set_hash(file_hash, track_map), "tracks": track_map}


def snapshot_is_stale(snapshot: dict | None, current_state: dict | None) -> bool:
    """True when the session has changed meaningfully since the snapshot was taken."""
    if not snapshot or not current_state:
        return False
    if snapshot.get("set_hash") != current_state.get("set_hash"):
        return True
    return False


def _region_overlaps(regions: list[dict], rng: dict | None, at_s=None) -> list[dict]:
    if not regions:
        return []
    if rng:
        a, b = float(rng["from"]), float(rng["to"])
        return [r for r in regions if not (float(r.get("end", 0.0)) < a or float(r.get("start", 0.0)) > b)]
    if at_s is not None:
        t = float(at_s)
        return [r for r in regions if float(r.get("start", 0.0)) <= t <= float(r.get("end", 0.0)) + 0.5]
    return list(regions)


def check_staleness(finding: dict, snapshot: dict | None, current_state: dict | None,
                    remeasure_fn=None) -> tuple[dict | None, str]:
    """Before proposing a deep-scan finding, verify that the target track/time range still matches the snapshot.

    Returns (finding_or_None, status) where status is 'fresh' | 'updated' | 'dropped'. An updated finding says which: measured
    again by `remeasure_fn`, or changed and not measured again (no `remeasure_fn`, or it returned None: it could not run).
    Never proposes a fix for audio that no longer exists.
    """
    if not snapshot or not current_state:
        return finding, "fresh"
    if snapshot.get("set_hash") == current_state.get("set_hash"):
        return finding, "fresh"

    snap_tracks = snapshot.get("tracks") or {}
    cur_tracks = current_state.get("tracks") or {}
    track_key = str(finding.get("track") or "").strip().lower()

    changed = False
    audio_missing = False

    if track_key and (snap_tracks or cur_tracks):
        st = snap_tracks.get(track_key)
        ct = cur_tracks.get(track_key)
        if st is not None and ct is None:
            # Track was deleted since snapshot -> audio no longer exists
            audio_missing = True
            changed = True
        elif ct is not None:
            # Check specific time range / region overlap when regions exist
            rng = finding.get("range")
            at_s = finding.get("at_s")
            if st is None or st.get("hash") != ct.get("hash"):
                s_regs = _region_overlaps(st.get("regions") or [], rng, at_s) if st else []
                c_regs = _region_overlaps(ct.get("regions") or [], rng, at_s)
                if (rng or at_s is not None) and (st and st.get("regions")) and not c_regs:
                    # Audio in that time range was deleted or moved away
                    audio_missing = True
                    changed = True
                elif s_regs != c_regs or (st and st.get("hash") != ct.get("hash")):
                    changed = True
        else:
            changed = True                               # a track neither fingerprint knows: nothing says it is the same
    else:
        # Whole-song / master finding: changed if set hash changed
        changed = snapshot.get("set_hash") != current_state.get("set_hash")

    if not changed:
        return finding, "fresh"

    if audio_missing:
        return None, "dropped"

    # Re-measure locally on the changed track/range
    res = remeasure_fn(copy.deepcopy(finding), current_state) if callable(remeasure_fn) else None
    if res is not None:                                  # None: it could not be measured again
        if not res or res.get("drop") or res.get("exists") is False:
            return None, "dropped"
        updated = copy.deepcopy(finding)
        for k in ("title", "why", "where", "severity", "confidence", "audibility", "range", "at_s", "raw"):
            if k in res and res[k] is not None:
                updated[k] = res[k]
        updated["stale"] = True
        updated["stale_note"] = str(res.get("stale_note") or "Re-measured after your edit.")
        updated["badge"] = "Re-measured"
        return updated, "updated"

    updated = copy.deepcopy(finding)
    updated["stale"] = True
    updated["stale_note"] = STALE_NOT_CHECKED
    return updated, "updated"


# ---------------------------------------------------------------- Session Storage & Shared Decisions
def _session_file(scan_dir: Path) -> Path:
    return Path(scan_dir) / "guided_review.json"


def _load_decisions(scan_dir: Path) -> dict:
    d = atomic.load_json(Path(scan_dir) / "decisions.json", {}, warn=False)
    return {k: v for k, v in d.items() if v is not None} if isinstance(d, dict) else {}


def _editing(scan_dir: Path):
    """One read-then-write of guided_review.json at a time: this program's threads and any other program."""
    sd = Path(scan_dir)
    return atomic.file_lock(sd / "guided_review.json.lock", timeout=STATE_LOCK_S) if sd.is_dir() else contextlib.nullcontext()


def _load_scan_findings(scan_dir: Path) -> tuple[list[dict], dict]:
    sd = Path(scan_dir)
    doc = atomic.load_json(sd / "findings.json", {}, warn=False)
    if not isinstance(doc, dict):
        doc = {}
    fl = doc.get("findings") if isinstance(doc.get("findings"), list) else []
    meta = atomic.load_json(sd / "daw-session.json", {}, warn=False)
    if not isinstance(meta, dict):
        meta = {}
    return fl, meta


def _into_scan_file(sd: Path, found: list[dict]) -> None:
    """Add what a background scan found to the scan's own list: the Advanced layout shows it and an approved fix can be made.
    The file keeps its age (next to fix-log.md it says which fixes are in the song already)."""
    p = sd / "findings.json"
    doc = atomic.load_json(p, None, warn=False)
    if not isinstance(doc, dict) or not isinstance(doc.get("findings"), list):
        return
    own = {str(x.get("id")) for x in doc["findings"] if isinstance(x, dict)}
    new = [dict(f["raw"], id=f["id"]) for f in found if f["source"] == "scan" and f["id"] not in own and isinstance(f.get("raw"), dict) and f["raw"].get("tool")]
    if not new:
        return
    doc["findings"] += copy.deepcopy(new)
    try:
        was = p.stat().st_mtime_ns
        atomic.write_json(p, doc, default=str)
        os.utime(p, ns=(was, was + 1_000_000))
    except OSError:
        pass                                             # they stay in the guided list


def load_guided_session(scan_dir: Path) -> dict | None:
    """The session as it is now, or None. Read-only: the file is read again when any program has written it, every decision comes
    from decisions.json, and a background scan that is no longer running is not shown as running."""
    p = _session_file(Path(scan_dir))
    try:
        st = p.stat()
    except OSError:
        return None
    key, mark = str(p.resolve()), (st.st_ino, st.st_size, st.st_mtime_ns)
    with _LOCK:
        kept = _SESSIONS.get(key)
    if kept and kept[0] == mark:
        doc = copy.deepcopy(kept[1])
    else:
        doc = atomic.load_json(p, None, warn=False)
        if not isinstance(doc, dict):
            return None
        with _LOCK:
            _SESSIONS[key] = (mark, copy.deepcopy(doc))
    _overlay_decisions(doc.get("findings") or [], _load_decisions(Path(scan_dir)))
    if doc.get("deep_state") == "run":
        job = job_status(doc.get("deep_job_id") or "")
        if job is None or job["state"] not in ("run", "paused"):
            doc["deep_state"] = (job or {}).get("state") or "failed"
            doc["deep_note"] = (job or {}).get("line") or "The background scan stopped before it was finished"
    return doc


def _save_guided_session(scan_dir: Path, sess: dict) -> dict:
    sd = Path(scan_dir)
    sd.mkdir(parents=True, exist_ok=True)
    sess["updated_at"] = time.time()
    atomic.write_json(_session_file(sd), sess, indent=1)
    return sess


def _overall_read(findings: list[dict], song_name: str, listen_info: dict, metrics: dict | None = None) -> str:
    n = len(findings)
    lufs, peak = (metrics or {}).get("integrated_lufs"), (metrics or {}).get("true_peak_dbtp")
    measured = [f"{lufs:.1f} LUFS"] if isinstance(lufs, (int, float)) else []
    measured += [f"true peak {peak:+.1f} dBTP"] if isinstance(peak, (int, float)) else []
    if n == 0:
        parts = [f"I read the scan of {song_name}: it found nothing that needs fixing."]
    else:
        high = sum(1 for f in findings if f["severity"] == "high")
        parts = [f"I read the scan of {song_name}: {n} thing{'s' if n != 1 else ''} to look at" + (f", {high} of high priority" if high else "") + "."]
    if measured:
        parts.append(f"Your bounce measures {', '.join(measured)}.")
    if n:
        parts.append("Start with the biggest impact first: " + "; ".join(f["title"] for f in _card_order(findings)[:3]) + ".")
    else:
        parts.append("Tell me what you want this song to feel like, or drop a reference track to compare.")
    if listen_info.get("ran"):
        parts.append(f"The Listener ({listen_info.get('label') or 'your choice'}) heard the loudest part.")
    elif listen_info.get("configured"):
        parts.append(f"The Listener ({listen_info.get('label') or 'your choice'}) has not heard it: nothing is sent without your click.")
    else:
        parts.append(listen_info.get("note") or "Local scan only: no Listener is set up.")
    return " ".join(parts)


# ---------------------------------------------------------------- Quick Listen + Background Deep Scan
def _scan_mark(scan_dir: Path) -> list:
    return GH._file_mark(Path(scan_dir) / "findings.json")[1:]


def quick_listen(scan_dir: Path, *, session_path: Path | None = None, tracks=None, bounce_path: Path | None = None,
                 scan_findings: list[dict] | None = None, listener_fn=None, local_metrics: dict | None = None,
                 tempo_drift: float | None = None, goals: str = "", home: Path | None = None, project: str = "") -> dict:
    """Open a review of a scan that was already made: take a snapshot of the song, measure its bounce, rank the scan's findings
    and save the session. It does not scan and sends nothing. The song's project, tracks and bounce are found from the scan
    itself unless they are given. Opened again, it keeps what a background scan or the Listener added to this same scan."""
    sd = Path(scan_dir)
    sd.mkdir(parents=True, exist_ok=True)
    before = load_guided_session(sd) or {}
    if session_path is None and tracks is None and bounce_path is None:
        snap = _take_snapshot(sd, before.get("snapshot"))
    else:
        snap = create_snapshot(sd, session_path=session_path, tracks=tracks, bounce_path=bounce_path)
    bounce = snap["bounce_path"]
    metrics = GH.bounce_metrics(bounce) if local_metrics is None else local_metrics

    raw_findings, meta = _load_scan_findings(sd)
    if scan_findings is not None:
        raw_findings = list(scan_findings)
    song_name = project or str(meta.get("song") or meta.get("name") or sd.name or "this song")
    listen_info = listener_status()
    listener_notes = []
    listener_ran = False
    if callable(listener_fn):
        excerpt = pick_loudest_excerpt(Path(bounce)) if bounce else (0.0, 45.0)
        listener_notes = list(listener_fn(sd, excerpt) or [])
        listener_ran = True
        listen_info = dict(listen_info, configured=True, ran=True, excerpt=list(excerpt))

    with _editing(sd):
        before = load_guided_session(sd) or {}
        kept = []
        if before.get("scan_mark") == _scan_mark(sd):
            own = {str(f.get("id")) for f in raw_findings if isinstance(f, dict)}
            kept = [f for f in before.get("findings") or [] if f["id"] not in own and (f.get("source") == "listener" or f.get("scan_pass") != "quick")]
            if (before.get("listener") or {}).get("ran") and not listener_ran:
                listen_info, listener_ran = dict(listen_info, ran=True, excerpt=before["listener"].get("excerpt")), True
        ranked = merge_and_rank(
            raw_findings + kept, listener_notes, local_metrics=metrics, decisions=_load_decisions(sd),
            home=home, project=song_name, tempo_drift=tempo_drift, scan_pass="quick", goals=goals,
        )
        _attach_ab_info(sd, ranked)
        first_session, guide_q = _first_session_help(sd, song_name, goals, home)
        sess = {
            **_empty_session(sd, song_name),
            "goals": str(goals or ""),
            "listener": listen_info,
            "listener_ran": listener_ran,
            "metrics": metrics,
            "overall_read": _overall_read(ranked, song_name, listen_info, metrics),
            "findings": ranked,
            "snapshot": snap,
            "scan_mark": _scan_mark(sd),
            "first_session": first_session,
            "guide_question": guide_q,
        }
        if _active_job(before):                          # a background scan goes on: the new session still shows it
            sess.update({k: v for k, v in before.items() if k.startswith("deep_")})
        else:
            _drop_old_snapshots(sd, bounce)
            if kept:
                sess.update({k: v for k, v in before.items() if k in ("deep_state", "deep_job_id", "deep_note", "deep_added")})
        return _save_guided_session(sd, sess)


def _empty_session(sd: Path, song_name: str) -> dict:
    return {
        "dir": str(sd), "project": song_name, "started_at": time.time(), "goals": "", "references": [], "listener": {},
        "listener_ran": False, "overall_read": "", "findings": [], "shown_ids": [], "batch_size": 3, "cursor": 0, "snapshot": None,
        "deep_job_id": "", "deep_state": "idle", "deep_note": "", "deep_added": 0, "deep_dropped": 0, "deep_updated": 0,
        "first_session": False, "guide_question": None, "card_map": {},           # finding_id -> card_id
    }


def _first_session_help(sd: Path, song_name: str, goals: str, home: Path | None) -> tuple[bool, dict | None]:
    """(is this one of the person's first sessions, at most one question about their taste)."""
    try:
        from hypnomix.app import guidance as GD
        from hypnomix.store import taste_memory as TM
        done = int((TM.guide_state(home).get("done") or {}).get("fix") or 0)
        if done >= GD.GUIDED_SESSIONS:
            return False, None
        return True, GD.next_question("fix", goals or "quick listen review", None,
                                      session=f"guided:{sd.name}", project=song_name, home=home)
    except Exception:
        return False, None


def _ab_manifest(sd: Path) -> dict:
    """The A/B clips `hypnomix ab` made ({finding id: {a, b, matched_db, seconds, note}}, in the scan's ab/ folder)."""
    out = {}
    for p in (sd / "ab_manifest.json", sd / "ab" / "ab.json"):
        m = atomic.load_json(p, {}, warn=False)
        out.update(m if isinstance(m, dict) else {})
    return out


def _attach_ab_info(scan_dir: Path, findings: list[dict]) -> None:
    """Enrich each finding with A/B clip paths or live A/B spec from the scan directory."""
    sd = Path(scan_dir)
    manifest = _ab_manifest(sd)
    ab_live = atomic.load_json(sd / "ab_live.json", {}, warn=False)
    live_items = ab_live.get("items") if isinstance(ab_live, dict) and isinstance(ab_live.get("items"), dict) else {}

    for f in findings:
        fid = f["id"]
        row = manifest.get(fid) if isinstance(manifest.get(fid), dict) else None
        lit = live_items.get(fid) if isinstance(live_items.get(fid), dict) else None
        if row or lit:
            ab = dict(f.get("ab") or {})
            if row:
                ab["a_file"] = row.get("a", "")
                ab["b_file"] = row.get("b", "")
                ab["matched_db"] = row.get("matched_db")
                ab["seconds"] = row.get("seconds", 8)
                ab["note"] = row.get("note", "")
                if row.get("a"):
                    ab["a_url"] = "/audio?" + urlencode({"dir": str(sd), "f": row["a"]}, quote_via=quote)
                if row.get("b"):
                    ab["b_url"] = "/audio?" + urlencode({"dir": str(sd), "f": row["b"]}, quote_via=quote)
            if lit:
                ab["live_parts"] = lit.get("parts") or []
            f["ab"] = ab


def _is_lock_busy(lock_path: Path | None) -> bool:
    """True while daw.lock is held: it exists and was touched in the last 5 minutes."""
    return GH.lock_held(lock_path)


def _active_job(sess: dict | None) -> dict | None:
    """The background scan of this session while it is still going, in this program or another one."""
    jid = (sess or {}).get("deep_job_id")
    st = job_status(jid) if jid else None
    return st if st and st["state"] in ("run", "paused") else None


def _deep_label(mode: str) -> str:
    return "Deep scan" if mode == "deep" else f"Deeper scan ({mode.replace('_', ' ')})"


def _found_again(new: list[dict], have: list[dict]) -> dict[int, str]:
    """{index in `new`: id in `have`} for what a newer scan has found again. The same place first, then the nearest one (a scan of an
    edited song can put it a little elsewhere), each earlier finding for one new one at most: a second click beside a known one is new."""
    from hypnomix.workflow import scan as SC
    out, used = {}, set()

    def far(f, item):                                    # how far apart, None when these are not one thing
        a, b = f.get("raw") or {}, item.get("raw") or {}
        if not b.get("tool") or SC.identity(a) != SC.identity(b):
            return None
        if _spot(f) is None and _spot(item) is None and a.get("where") == b.get("where"):
            return 0.0 if f["id"] == item["id"] or f["title"] == item["title"] else None
        return SC._near(a.get("where"), b.get("where")) if a.get("where") and b.get("where") else 0.0 if _spot(f) == _spot(item) else None
    pairs = sorted((d, i, f["id"]) for i, item in enumerate(new) for f in have if (d := far(f, item)) is not None)
    for _d, i, fid in pairs:
        if i not in out and fid not in used:
            out[i] = fid
            used.add(fid)
    for i, item in enumerate(new):
        if i not in out:
            f = next((f for f in have if _same_issue(f, item)), None)
            if f is not None:
                out[i] = f["id"]
    return out


def _deep_note(sd: Path, jid: str, state: str, note: str) -> None:
    """Write down how a background scan ended, unless another one has started since."""
    try:
        with _editing(sd):
            sess = load_guided_session(sd)
            if sess and sess.get("deep_job_id") == jid:
                sess.update(deep_state=state, deep_note=note, deep_finished_at=time.time())
                _save_guided_session(sd, sess)
    except (OSError, TimeoutError):
        pass                                             # load_guided_session() still says it: the job is not running any more


def start_deep_scan(scan_dir: Path, *, snapshot: dict | None = None, deep_scan_fn=None,
                    state_fn=None, remeasure_fn=None, is_recording_fn=None, lock_path: Path | None = None,
                    home: Path | None = None, post_to_chat: bool = True, mode: str = "deep", job_id: str = "") -> dict:
    """Start a background scan of this song as a job that can be paused and cancelled. One at a time for each scan folder: a
    second call gives the one that is running (`already`).

    It never drives the DAW. The scan is a separate low-priority program (guided_hooks.deep_scan); it waits, for as long as it
    takes, while you record or daw.lock is held. What it finds on a track you edited meanwhile is measured again, and
    something you skipped is not suggested again. Each `*_fn` left out is the real one from guided_hooks.
    """
    from hypnomix.app import chat_jobs as J
    sd = Path(scan_dir)
    label = _deep_label(mode)
    if load_guided_session(sd) is None:
        quick_listen(sd, home=home)
    sess = load_guided_session(sd)
    active = _active_job(sess)
    if active and active["id"] != job_id:
        return _already(sd, sess, active)
    snap = snapshot or (_take_snapshot(sd, sess.get("snapshot")) if GH.source_of(sd)["kind"] else sess.get("snapshot")) or _take_snapshot(sd)
    ready, own = threading.Event(), {}

    def run(job):
        ready.wait()                                     # the session names this job before it can end
        if own.get("off"):
            raise J.Cancelled()
        jid = own["id"]
        try:
            return _deep_run(job, sd, snap, mode, label, home, deep_scan_fn, state_fn, remeasure_fn, is_recording_fn, lock_path)
        except J.Cancelled:
            _deep_note(sd, jid, "cancelled", f"{label}: cancelled")
            raise
        except Exception as e:
            _deep_note(sd, jid, "failed", f"{label}: it did not work ({e or type(e).__name__})")
            raise

    try:
        with _editing(sd):
            sess = load_guided_session(sd) or sess
            active = _active_job(sess)
            if active and active["id"] != job_id:
                return _already(sd, sess, active)
            pausable = os.name != "nt" or callable(deep_scan_fn)
            j = J.start(label, run, pausable=pausable, view="review") if post_to_chat else _start_headless_job(label, run, job_id, pausable)
            own["id"] = j.id
            own["off"] = True                            # until everything below is written down
            info = {"id": j.id, "dir": str(sd), "mode": mode, "label": label, "started_at": time.time(), "job": j}
            with _LOCK:
                _JOBS_BY_ID[j.id] = info
                for old in [k for k, v in _JOBS_BY_ID.items() if v["job"].ended.is_set()][:-GH.KEEP_JOBS]:
                    _JOBS_BY_ID.pop(old)
            sess.update(snapshot=snap, deep_job_id=j.id, deep_state="run", deep_note="", deep_mode=mode)
            _save_guided_session(sd, sess)
            _publish(info)
            own["off"] = False
    finally:
        ready.set()
    return {"job_id": j.id, "label": label, "state": j.state, "dir": str(sd), "mode": mode, "already": False}


def _already(sd: Path, sess: dict, job: dict) -> dict:
    return {"job_id": job["id"], "label": job.get("label") or _deep_label(sess.get("deep_mode") or "deep"), "state": job["state"],
            "dir": str(sd), "mode": job.get("mode") or sess.get("deep_mode") or "deep", "already": True}


def start_background(scan_dir: Path, *, mode: str = "deep", goals: str = "", home: Path | None = None) -> dict:
    """Start the background scan in a program of its own, which goes on after this one ends (`hypnomix review start --background`).
    Its state is kept in <work>/guided-jobs, so `hypnomix review status JOB` and the app both see it."""
    sd = Path(scan_dir)
    if goals or load_guided_session(sd) is None:
        quick_listen(sd, goals=goals, home=home)
    with _editing(sd):                                   # the worker waits for this lock before it writes anything
        sess = load_guided_session(sd)
        active = _active_job(sess)
        if active:
            return _already(sd, sess, active)
        jid = GH.new_job_id()
        pid = GH.spawn_worker(jid, sd, mode)
        GH.write_job({"id": jid, "pid": pid, "dir": str(sd), "mode": mode, "label": _deep_label(mode), "state": "run", "pct": 0,
                      "left": None, "note": "Starting…", "line": "", "started_at": time.time()})
        sess.update(deep_job_id=jid, deep_state="run", deep_note="", deep_mode=mode)
        _save_guided_session(sd, sess)
    return {"job_id": jid, "label": _deep_label(mode), "state": "run", "dir": str(sd), "mode": mode, "already": False}


def run_worker(jid: str, scan_dir: Path, mode: str = "deep") -> None:
    """What the detached program does: the one scan it was started for, until it has ended and that is written down."""
    try:
        start_deep_scan(scan_dir, mode=mode, post_to_chat=False, job_id=jid)
    except Exception as e:
        GH.write_job({"id": jid, "pid": os.getpid(), "dir": str(scan_dir), "mode": mode, "label": _deep_label(mode), "state": "failed",
                      "pct": None, "left": None, "note": "", "line": f"{_deep_label(mode)}: it did not start ({e or type(e).__name__})"})
        raise
    wait_for_job(jid)


def wait_for_job(jid: str) -> dict | None:
    """Wait until a job of this program has ended and its end is written down -> its state."""
    with _LOCK:
        info = _JOBS_BY_ID.get(jid)
    if info:
        job = info["job"]
        try:
            job.ended.wait()
        except KeyboardInterrupt:                        # Ctrl-C stops the scan too, not only this command
            job._stop = True
            job._go.set()
            job.ended.wait(20)
            raise
        finally:
            info["published"].join(20)
    return job_status(jid)


def _publish(info: dict) -> None:
    """Keep this job's state on disk while it runs, at most twice a second, so another program can say how it is getting on."""
    job = info["job"]

    def doc():
        v = dict(job.view_of(), line=job.line, dir=info["dir"], mode=info["mode"], started_at=info["started_at"], pid=os.getpid())
        v.pop("card", None)
        return v

    def keep():
        last = None
        while True:
            ended = job.ended.wait(0.5)
            now = doc()
            if now != last:
                GH.write_job(now)
                last = now
            if ended:
                return
    GH.write_job(doc())
    info["published"] = threading.Thread(target=keep, daemon=True, name="hypnomix-guided-state")
    info["published"].start()


def _deep_run(job, sd: Path, snap: dict, mode: str, label: str, home, deep_scan_fn, state_fn, remeasure_fn, is_recording_fn, lock_path) -> str:
    """The background scan, start to end -> the line said about it. Runs on the job's own thread."""
    lock = lock_path if lock_path is not None else GH.lock_path()

    def hold():
        return GH.busy_reason(is_recording_fn, lock)

    def wait_clear():
        nap = 0.05
        while True:
            job.check()
            why = hold()
            if not why:
                return
            job.progress(job.pct, note=why)
            time.sleep(nap)
            nap = min(1.0, nap * 1.5)

    wait_clear()
    job.progress(5, note="Reading the song…")
    raw_new = (deep_scan_fn(snap, job) or []) if callable(deep_scan_fn) else GH.deep_scan(sd, snap, job, mode=mode, hold=hold)
    ran, failed = tuple(getattr(raw_new, "groups", ())), tuple(getattr(raw_new, "failed", ()))
    not_run = getattr(raw_new, "why", "")
    if ran and len(failed) == len(ran):
        raise RuntimeError("none of the checks could run: " + ", ".join(GH.GROUP_WORDS.get(g, g) for g in failed))

    wait_clear()
    job.progress(85, note="Checking for edits since the snapshot…")
    cur_state = state_fn(snap) if callable(state_fn) else \
        current_session_state(snap, tracks=GH.tracks_of(GH.source_of(sd)["path"]) if snap.get("tracks") else None)
    if not callable(remeasure_fn):
        cache: dict = {}

        def remeasure_fn(f, _state):
            return GH.remeasure(sd, f, job, cache, hold=hold)

    checked_new, dropped_n, updated_n = [], 0, 0
    for idx, raw in enumerate(raw_new):
        job.check()
        if not isinstance(raw, dict):
            continue
        item = raw if ("fix_kind" in raw and "source" in raw and "verified" in raw) else normalize_scan_finding(raw, idx, scan_pass=mode)
        item["added_at"] = time.time()
        item["scan_pass"] = mode
        checked, status = check_staleness(item, snap, cur_state, remeasure_fn=remeasure_fn)
        if status == "dropped" or checked is None:
            dropped_n += 1
            continue
        updated_n += status == "updated"
        checked_new.append(checked)

    job.check()                                          # the last place where Cancel leaves everything as it was
    with _editing(sd):
        latest = load_guided_session(sd) or _empty_session(sd, sd.name)
        dec = _load_decisions(sd)
        have = latest.get("findings") or []
        again = _found_again(checked_new, have)          # there already, decided or not: never suggested a second time
        seen, brand_new, taken = set(again.values()), [], {f["id"] for f in have} | set(dec)
        for i, item in enumerate(checked_new):
            if i in again:
                continue
            if item["id"] in taken:                      # another finding of the first scan has this id
                item["id"] = _free_id(f"deep-{item['id']}", taken)
            taken.add(item["id"])
            brand_new.append(item)
        if getattr(raw_new, "changed", False):
            for f in have:
                if (f.get("raw") or {}).get("group") in set(ran) - set(failed) and f["id"] not in seen and f["source"] != "listener":
                    f["stale"] = True
                    f["stale_note"] = "The newest background scan, of the song as you saved it since, did not find this any more."
        combined = merge_and_rank(have + brand_new, [], decisions=dec, home=home, project=latest.get("project", ""),
                                  scan_pass=mode, goals=latest.get("goals", ""))
        _attach_ab_info(sd, combined)
        kept = {f["id"] for f in combined}
        brand_new = [f for f in brand_new if f["id"] in kept]
        _into_scan_file(sd, brand_new)
        notes = sum(1 for f in brand_new if str((f.get("raw") or {}).get("severity") or "").lower() == "info")
        n = len(brand_new) - notes                       # something to know is not something to fix

        if not_run:
            line = f"{label}: nothing was scanned ({not_run})"
        elif n:
            line = f"{label} done: {n} new {'thing' if n == 1 else 'things'} worth a look"
        else:
            line = f"{label} done: nothing new to add"
        if notes:
            line += f" (and {notes} measurement{'' if notes == 1 else 's'} to read)"
        if dropped_n:
            line += f" ({dropped_n} outdated skipped)"
        if failed:
            line += f" (could not run: {', '.join(GH.GROUP_WORDS.get(g, g) for g in failed)})"
        latest.update(
            findings=combined, deep_state="done", deep_note=line, deep_ran=list(ran), deep_failed=list(failed),
            deep_added=int(latest.get("deep_added") or 0) + len(brand_new), deep_dropped=int(latest.get("deep_dropped") or 0) + dropped_n,
            deep_updated=int(latest.get("deep_updated") or 0) + updated_n, deep_finished_at=time.time(),
        )
        _save_guided_session(sd, latest)
        _drop_old_snapshots(sd, (latest.get("snapshot") or {}).get("bounce_path") or "")
    job.progress(100, note="Finished")
    return line


class _HeadlessJob:
    """The part of chat_jobs.Job a scan needs, for one without a card in the chat (the command line, `post_chat: false`)."""
    def __init__(self, label: str, job_id: str = "", pausable: bool = True):
        self.id = job_id or uuid.uuid4().hex[:8]
        self.label = label
        self.pausable = pausable
        self.state = "run"
        self.pct = 0.0
        self.left = None
        self.note = ""
        self.line = ""
        self._stop = False
        self._go = threading.Event()
        self._go.set()
        self.ended = threading.Event()

    @property
    def cancelled(self):
        return self._stop

    def check(self):
        while not self._go.wait(0.2):
            if self._stop:
                break
        if self._stop:
            from hypnomix.app import chat_jobs as J
            raise J.Cancelled()

    def progress(self, pct=None, left=None, note=None):
        if pct is not None:
            self.pct = max(0.0, min(100.0, float(pct)))
        self.left = left
        if note is not None:
            self.note = str(note)[:200]

    def view_of(self):
        return {"id": self.id, "label": self.label, "state": self.state, "pct": self.pct,
                "left": self.left, "note": self.note, "line": self.line, "pausable": self.pausable}


def _start_headless_job(label: str, run_fn, job_id: str = "", pausable: bool = True) -> _HeadlessJob:
    from hypnomix.app import chat_jobs as J
    j = _HeadlessJob(label, job_id, pausable)

    def go():
        try:
            out = run_fn(j)
            j.line = str(out or f"{label}: done")
            j.state = "done"
            j.pct = 100.0
        except J.Cancelled:
            j.line = f"{label}: cancelled"
            j.state = "cancelled"
        except Exception as e:
            j.line = f"{label}: it did not work ({e or type(e).__name__})"
            j.state = "failed"
        finally:
            j.ended.set()

    threading.Thread(target=go, daemon=True, name="hypnomix-guided-deep").start()
    return j


def job_status(job_id: str) -> dict | None:
    """The state of a background scan: one of this program, or one another program keeps on disk. `controllable`: it can be
    paused and cancelled from the chat of this program."""
    from hypnomix.app import chat_jobs as J
    jid = str(job_id or "")
    live = J.JOBS.get(jid)
    with _LOCK:
        meta = _JOBS_BY_ID.get(jid)
    job = live or (meta or {}).get("job")
    if job is None:
        doc = GH.read_job(jid)
        return dict(doc, pausable=False, controllable=False) if doc else None
    out = dict(job.view_of(), line=job.line, controllable=live is not None and job.state in ("run", "paused"))
    if meta:
        out["dir"], out["mode"] = meta["dir"], meta["mode"]
    return out


def preview_quick_listen(scan_dir: Path, *, project: str = "", home: Path | None = None) -> dict:
    """Strictly read-only Quick Listen view (writes nothing to disk — used by MCP read-only tools)."""
    sd = Path(scan_dir)
    existing = load_guided_session(sd)
    if existing is not None:
        return existing
    raw_findings, meta = _load_scan_findings(sd)
    song_name = project or str(meta.get("song") or meta.get("name") or sd.name or "this song")
    dec = _load_decisions(sd)
    listen_info = listener_status()
    ranked = merge_and_rank(raw_findings, [], decisions=dec, home=home, project=song_name, scan_pass="quick")
    _attach_ab_info(sd, ranked)
    return {
        "dir": str(sd),
        "project": song_name,
        "overall_read": _overall_read(ranked, song_name, listen_info),
        "listener": listen_info,
        "findings": ranked,
        "deep_state": "idle",
        "deep_job_id": "",
        "snapshot": None,
    }


def findings_since(scan_dir: Path, since: float | None = None, *, current_state: dict | None = None,
                   read_only: bool = True) -> dict:
    """The ranked findings (optionally only those added at or after `since`) with staleness flags. Writes nothing: before a review
    was started they are ranked for this answer only."""
    sd = Path(scan_dir)
    sess = preview_quick_listen(sd)
    snap = sess.get("snapshot")
    cur = current_state or (current_session_state(snap) if snap else None)
    snap_stale = snapshot_is_stale(snap, cur)
    items = list(sess.get("findings") or [])
    if since is not None:
        items = [f for f in items if float(f.get("added_at") or 0.0) >= float(since)]
    return {
        "dir": str(sd),
        "project": sess.get("project", ""),
        "snapshot_stale": snap_stale,
        "deep_state": sess.get("deep_state", "idle"),
        "deep_job_id": sess.get("deep_job_id", ""),
        "deep_note": sess.get("deep_note", ""),
        "count": len(items),
        "findings": items,
    }


# ---------------------------------------------------------------- Step-by-Step A/B Cards & Actions
def _made_by(f: dict) -> str:
    """Who makes this fix: 'song' (HypnoDAW, in the open song), 'file' (HypnoDAW, as a repaired recording), 'tune' (the person, in
    Tune & Align), 'hand' (the person), '' when the finding does not say (a Listener's note)."""
    raw = f.get("raw") if isinstance(f.get("raw"), dict) else {}
    if not raw.get("applies"):
        return ""
    from hypnomix.app import dawreview as DR
    if DR.is_tune_align_finding(raw):
        return "tune"
    if raw.get("applies") == "audio":
        return "file"
    return {"written": "song", "file": "file", "manual": "hand", "info": "hand"}.get(DR.handling(raw)[0], "")


_BY_PERSON = ("hand", "tune")
_ON_LIST = {"hand": "On your list: do this one by hand", "tune": "On your list: fix it in Tune & Align"}


def _card_order(findings: list[dict]) -> list[dict]:
    """One at a time, in the order of the ranking, the fixes HypnoDAW can make first: the ones to do by hand come after them."""
    return sorted(findings, key=lambda f: _made_by(f) in _BY_PERSON)


def _ab_card_payload(scan_dir: Path, f: dict, first_session: bool = False) -> tuple[str, dict, list[dict]]:
    ab = f.get("ab") or {}
    mdb, matched = _number(ab.get("matched_db")), ""       # said only when `hypnomix ab` measured both clips
    if mdb is not None and ab.get("a_url") and ab.get("b_url"):
        matched = f"Level-matched ({mdb:+.1f} dB)" if abs(mdb) >= 0.05 else "Level-matched"
    why = f["why"]
    if first_session:
        extra = _FIRST_SESSION_WHY.get(f.get("fix_kind") or "")
        if extra and extra.lower() not in why.lower():
            why = f"{why} — {extra}"
    data = {
        "guided_review": True,
        "scan_dir": str(scan_dir),
        "finding_id": f["id"],
        "fix_kind": f["fix_kind"],
        "subject": f["subject"],
        "source": f["source"],
        "verified": bool(f.get("verified", True)),
        "badge": f.get("badge") or "",
        "why": why,
        "where": f.get("where") or "",
        "needs_deeper_scan": bool(f.get("needs_deeper_scan")),
        "deeper_mode": f.get("deeper_mode") or "",
        "amount": int(f["amount"]) if isinstance(f.get("amount"), (int, float)) else 100,
        "decided": f.get("state") if f.get("state") in ("approve", "skip", "change") else "",
        "a": {"label": "A · Now", "note": f.get("where") or "Original", "url": ab.get("a_url", "")},
        "b": {"label": "B · With fix", "note": f["why"] if len(f["why"]) <= 140 else f["why"][:140].rsplit(" ", 1)[0] + "…", "url": ab.get("b_url", "")},
        "matched": matched,
        "clips": bool(ab.get("a_url") and ab.get("b_url")),
        "made_by": _made_by(f),
        "stale_note": f.get("stale_note") or "",
    }
    if f.get("range"):
        data["range"] = f["range"]
    if f.get("state") == "approve":
        actions = [{"id": "undo", "label": "Undo", "style": "quiet"}]
    else:
        actions = [
            {"id": "approve", "label": "Keep on my list" if data["made_by"] in _BY_PERSON else "Approve", "style": "primary"},
            {"id": "skip", "label": "Skip", "style": "quiet"},
        ]
        if data["made_by"] not in _BY_PERSON:
            actions.append({"id": "change", "label": "Change it", "style": "quiet"})
        if f.get("needs_deeper_scan"):
            actions.append({"id": "deeper", "label": "Run a deeper scan", "style": "quiet"})
    return f["title"], data, actions


def present_ab_card(scan_dir: Path, finding_id: str) -> str | None:
    """Post one ranked finding as an A/B card in the chat."""
    from hypnomix.app import chat_cards as K
    sd = Path(scan_dir)
    with _editing(sd):
        sess = load_guided_session(sd)
        f = _find(sess, finding_id)
        if f is None:
            return None
        title, data, actions = _ab_card_payload(sd, f, first_session=bool(sess.get("first_session")))
        cid = K.add("ab", title, data, actions)
        if finding_id not in sess.setdefault("shown_ids", []):
            sess["shown_ids"].append(finding_id)
        sess.setdefault("card_map", {})[finding_id] = cid
        _save_guided_session(sd, sess)
    return cid


def _find(sess: dict | None, finding_id: str) -> dict | None:
    return next((x for x in (sess or {}).get("findings") or [] if x["id"] == finding_id), None)


def _waiting(sd: Path, sess: dict) -> int:
    """How many approved fixes HypnoDAW can make that are not in the song yet."""
    from hypnomix.app import dawreview as DR
    there = set()
    try:
        there |= set(DR.load_live_applied(sd))
        there |= set(DR.applied_ids((sd / "fix-log.md").read_text(encoding="utf-8", errors="replace")))
    except (OSError, ValueError, TypeError):
        pass
    return sum(1 for f in sess.get("findings") or [] if f.get("state") == "approve" and _made_by(f) in ("song", "file") and f["id"] not in there)


def present_fixlist_card(scan_dir: Path, title: str = "All ranked findings") -> str | None:
    """Post the full ranked list as a `fixlist` card where clicking any row opens its A/B card."""
    from hypnomix.app import chat_cards as K
    sd = Path(scan_dir)
    sess = load_guided_session(sd)
    if not sess:
        return None
    rows = []
    for f in sess.get("findings") or []:
        sure = f.get("badge") or (f"{int(round(f['confidence'] * 100))}% sure" if f.get("confidence") else "")
        rows.append({
            "id": f["id"],
            "what": f["title"],
            "where": f.get("where") or "",
            "sure": sure,
            "state": f.get("state") or "open",
        })
    return K.add("fixlist", title, {"guided_review": True, "scan_dir": str(sd), "rows": rows}, [])


def _present_after_top3_card(scan_dir: Path, sess: dict) -> str | None:
    """After top 3 fixes: 'That's the big stuff. Want to keep going?' with Next 5 / Show everything / I'm done."""
    from hypnomix.app import chat_cards as K
    remaining = [f for f in sess.get("findings") or [] if f["id"] not in set(sess.get("shown_ids") or []) and f.get("state") == "open"]
    opts = []
    if remaining:
        n_next = min(5, len(remaining))
        opts.append({"id": "next5", "label": f"Next {n_next} fixes", "why": "Step through the next highest-impact items one by one", "recommended": True})
    opts.append({"id": "show_all", "label": "Show everything", "why": "Open the full ranked list; click any item to A/B it", "recommended": not remaining})
    opts.append({"id": "done", "label": "I'm done", "why": "Wrap up here. Approved fixes wait at the top of Review until you put them in the song", "recommended": False})
    snap_stale = snapshot_is_stale(sess.get("snapshot"), current_session_state(sess["snapshot"]) if sess.get("snapshot") else None)
    if snap_stale or any(f.get("needs_deeper_scan") for f in sess.get("findings") or []):
        opts.append({"id": "deeper", "label": "Run a deeper scan", "why": "Refresh repair & mastering checks on the latest audio", "recommended": False})
    opts = opts[:4]
    return K.add("choices", "That's the big stuff. Want to keep going?", {
        "question": "That's the big stuff. Want to keep going?",
        "options": opts,
        "other": True,
        "reply": "guided_review",
        "kind": "continue",
        "scan_dir": str(scan_dir),
    })


def post_guided_opening(scan_dir: Path, *, start_deep: bool = True, deep_scan_fn=None,
                        state_fn=None, remeasure_fn=None, is_recording_fn=None,
                        lock_path: Path | None = None, home: Path | None = None) -> dict:
    """Open the Guided Review conversation in the chat: the overall read, the question about the Listener, at most one question about
    taste, the first of the top three findings, and the background scan."""
    from hypnomix.app import chat as CH, chat_cards as K
    sd = Path(scan_dir)
    sess = load_guided_session(sd)
    if sess is None:
        sess = quick_listen(sd, home=home)

    CH.say("assistant", sess["overall_read"])

    listen = sess.get("listener") or {}
    if listen.get("configured") and not listen.get("ran") and (sess.get("snapshot") or {}).get("bounce_path"):
        who = listen.get("label") or "the Listener"
        K.add("choices", "Ask the Listener too?", {
            "question": f"Should {who} listen to the loudest part of your bounce?",
            "options": [
                {"id": "local_only", "label": "Keep it local", "why": "Work from HypnoMix's own measurements; no audio leaves this computer", "recommended": True},
                {"id": "ask_listener", "label": "Ask the Listener", "why": "You see what would be sent and what it costs, and confirm, before anything goes", "recommended": False},
            ],
            "other": False,
            "reply": "guided_review",
            "kind": "listener_ask",
            "scan_dir": str(sd),
        })
    if not listen.get("configured"):
        K.add("choices", "Set up a listener?", {
            "question": "No AI Listener is set up yet — running on local measurements only.",
            "options": [
                {"id": "local_only", "label": "Continue local-only", "why": "Keep using local DSP measurements (no cloud audio sent)", "recommended": True},
                {"id": "setup_listener", "label": "Set up a listener", "why": "Open Listener settings (Gemini or OpenRouter) to add ear-based notes", "recommended": False},
            ],
            "other": False,
            "reply": "guided_review",
            "kind": "listener_setup",
            "scan_dir": str(sd),
        })

    # First-session guided taste question (at most one!)
    gq = sess.get("guide_question")
    if isinstance(gq, dict) and gq.get("options"):
        opts = []
        for o in gq["options"][:3]:
            opts.append({
                "id": o["id"],
                "label": o["label"],
                "why": o.get("does") or "",
                "recommended": o["id"] == gq.get("best"),
            })
        if len(opts) >= 2:
            K.add("choices", gq["ask"], {
                "question": gq["ask"],
                "options": opts,
                "other": True,
                "reply": "guided_review",
                "kind": "taste_question",
                "guide_id": gq["id"],
                "scan_dir": str(sd),
            })

    # Present the first of the top 3 fixes as an A/B card (the rest advance one by one)
    first_card_id = None
    open_items = _card_order([f for f in sess.get("findings") or [] if f.get("state") == "open"])
    if open_items:
        first_card_id = present_ab_card(sd, open_items[0]["id"])

    deep_info = None
    if start_deep:
        deep_info = start_deep_scan(
            sd, snapshot=sess.get("snapshot"), deep_scan_fn=deep_scan_fn,
            state_fn=state_fn, remeasure_fn=remeasure_fn, is_recording_fn=is_recording_fn,
            lock_path=lock_path, home=home, post_to_chat=True,
        )
    return {"session": load_guided_session(sd), "first_card_id": first_card_id, "deep": deep_info}


def record_decision(scan_dir: Path, finding_id: str, action: str, *, amount: int | None = None,
                    note: str = "", words: str = "", source: str = "assistant", actor: str = "person",
                    home: Path | None = None, advance_chat: bool = False) -> dict:
    """Apply Approve / Skip / Change it / Undo for one finding.

    - Writes the shared `decisions.json` (the Advanced layout and `hypnomix fix` read the same file), under its one lock.
    - Records a Taste Memory event (`accept|reject|user_edit|undo`) with the words that were given. actor "agent" (the command
      line, unless told otherwise): kept as an agent's event, which never teaches a lesson about the person.
    """
    from hypnomix.app import taste_signals as SIG
    from hypnomix.workflow import oversight as O
    sd = Path(scan_dir)
    act = str(action or "").strip().lower()
    if act not in ("approve", "apply", "skip", "change", "undo"):
        raise ValueError(f"Unknown action {action!r}: use approve, skip, change, or undo")
    if act == "apply":
        act = "approve"
    if actor not in ("person", "agent"):
        raise ValueError("actor must be person or agent")

    if load_guided_session(sd) is None:
        quick_listen(sd, home=home)
    txt = str(note or (words if act == "change" else "") or "").strip()[:300]
    with _editing(sd), atomic.decisions_lock(sd):
        sess = load_guided_session(sd)
        f = _find(sess, finding_id)
        if f is None:
            raise ValueError(f"Finding {finding_id!r} was not found in this review.")
        dec = _load_decisions(sd)
        ids = [finding_id] + [x["id"] for x in f.get("also") or []]       # the same problem, reported more than once by the scan
        if act == "undo":
            for fid in ids:
                dec.pop(fid, None)
            result_line = "Undone — back to original"
        else:
            entry = O.entry(act, txt, None if amount is None else max(5, min(100, int(amount))),
                            by="agent" if actor == "agent" else None, via=f"guided:{source}")
            heard = _heard_of(sd)
            for fid in ids:
                e, old = dict(entry), dec.get(fid)
                if isinstance(old, dict) and old.get("conflicts"):        # stays visible until it is settled
                    e["conflicts"] = old["conflicts"]
                if heard.get(fid):
                    e["heard"] = heard[fid]
                dec[fid] = e
            pct = f"{entry['amount']}%" if "amount" in entry else ""
            result_line = {
                "approve": _ON_LIST[_made_by(f)] if _made_by(f) in _BY_PERSON else f"Approved at {pct}" if pct else "Approved",
                "skip": "Skipped",
                "change": f"Changed ({pct})" if pct else (f"Changed: {txt}" if txt else "Marked to change"),
            }[act]
            own = {str(x.get("id")) for x in _load_scan_findings(sd)[0] if isinstance(x, dict)}
            if act != "skip" and finding_id not in own:
                result_line += " (noted: it can be put in the song after a new scan)"
        O.save_decisions(sd, dec)
        f["amount"] = None if act == "undo" else dec[finding_id].get("amount", f.get("amount"))
        _overlay_decisions([f], dec)
        _save_guided_session(sd, sess)

    # Record Taste Memory event
    tm_kind, tm_val = {"undo": ("undo", "less"), "approve": ("accept", "more"), "skip": ("reject", "less"),
                       "change": ("user_edit", f"amount:{int(amount)}" if amount is not None else "change")}[act]
    ev = SIG.guided_event(
        tm_kind, finding_id, f.get("fix_kind", ""), tm_val,
        words=str(words or note or ""), source=source, actor=actor,
        project=sess.get("project", ""), subject=f.get("subject", ""),
        home=home,
    )

    next_card_id = None
    if advance_chat and act in ("approve", "skip", "change"):
        shown = set(sess.get("shown_ids") or [])
        target_cap = int(sess.get("batch_size") or 3)
        open_unshown = _card_order([x for x in sess.get("findings") or [] if x["id"] not in shown and x.get("state") == "open"])
        if len(shown) < target_cap and open_unshown:
            next_card_id = present_ab_card(sd, open_unshown[0]["id"])
        elif len(shown) >= target_cap:
            next_card_id = _present_after_top3_card(sd, sess)

    return {
        "ok": True,
        "id": finding_id,
        "action": act,
        "state": f["state"],
        "result": result_line,
        "finding": copy.deepcopy(f),
        "memory_event": ev,
        "next_card_id": next_card_id,
    }


def _heard_of(sd: Path) -> dict:
    from hypnomix.app import server as S
    return S.heard_of(sd)


def ab_info(scan_dir: Path, finding_id: str) -> dict:
    """The A/B of a finding: its clips, how much they were level-matched by (`matched_db`, None when there is nothing to say),
    and what a live A/B in the DAW would switch. Writes nothing."""
    from hypnomix.app import server as S
    sd = Path(scan_dir)
    f = _find(preview_quick_listen(sd), finding_id)
    if f is None:
        raise ValueError(f"Finding {finding_id!r} was not found.")
    live_spec = S.ab_spec(sd, finding_id)
    gain_db, diff_db = S.ab_gain()
    ab = f.get("ab") or {}
    a_path = str(sd / "ab" / ab["a_file"]) if ab.get("a_file") and (sd / "ab" / ab["a_file"]).exists() else (ab.get("a_file") or "")
    b_path = str(sd / "ab" / ab["b_file"]) if ab.get("b_file") and (sd / "ab" / ab["b_file"]).exists() else (ab.get("b_file") or "")
    return {
        "id": finding_id,
        "title": f["title"],
        "where": f.get("where") or "",
        "range": f.get("range"),
        "a_path": a_path,
        "b_path": b_path,
        "a_url": ab.get("a_url", ""),
        "b_url": ab.get("b_url", ""),
        "matched_db": ab["matched_db"] if ab.get("matched_db") is not None else diff_db,
        "live_gain_db": gain_db,
        "live_spec": live_spec,
    }


def record_ab_pick(scan_dir: Path, finding_id: str, side: str, *, match: bool | None = None,
                   pick: bool = False, words: str = "", source: str = "assistant",
                   home: Path | None = None) -> dict:
    """Switch the live A/B to one side. pick: the person chose this side (playing one is not a choice), which Taste Memory keeps
    as an `ab_choice` event."""
    from hypnomix.app import server as S, taste_signals as SIG
    sd = Path(scan_dir)
    s_up = str(side or "A").strip().upper()
    if s_up not in ("A", "B"):
        raise ValueError("side must be 'A' or 'B'")
    S.ab_set_state(finding_id, s_up, match=match)
    gain_db, diff_db = S.ab_gain()
    ev = None
    if pick:
        sess = preview_quick_listen(sd, home=home)
        f = _find(sess, finding_id)
        ev = SIG.guided_event(
            "ab_choice", finding_id, (f or {}).get("fix_kind", ""), s_up,
            words=words, source=source, project=sess.get("project", ""),
            subject=(f or {}).get("subject", ""), home=home,
        )
    return {"ok": True, "id": finding_id, "side": s_up, "gain_db": gain_db, "diff_db": diff_db, "memory_event": ev}


# ---------------------------------------------------------------- the cloud Listener, only after the person's click
_NOTE_LINE = re.compile(r"^\W*NOTE\s*\|\s*(\d+):(\d\d(?:\.\d+)?)\s*\|([^|]*)\|\s*(high|medium|low)\s*\|([^|]+)\|(.+)$", re.I)


def parse_listener_notes(text: str, offset: float = 0.0) -> list[dict]:
    """The findings in a Listener's answer: its lines in the form LISTEN_QUESTION asks for. Times are moved from the excerpt to the
    song. Anything else it wrote is not guessed at (the chat shows the whole answer)."""
    out = []
    for ln in str(text or "").splitlines():
        m = _NOTE_LINE.match(ln.strip())
        if not m:
            continue
        what, fix = m[5].strip(), m[6].strip(" |*")
        at = round(int(m[1]) * 60 + float(m[2]) + offset, 1)
        out.append({"id": "ear-" + hashlib.sha256(f"{at}|{what}".encode()).hexdigest()[:8], "title": what, "why": fix or what,
                    "track": m[3].strip(), "severity": m[4].lower(), "at_s": at, "where": f"{int(at) // 60}:{int(at) % 60:02d}"})
    return out[:8]


def _cut_excerpt(bounce: Path, dst: Path, start: float, end: float) -> None:
    import soundfile as sf
    with sf.SoundFile(str(bounce)) as fh:
        sr = fh.samplerate
        fh.seek(int(start * sr))
        left = int((end - start) * sr)
        with sf.SoundFile(str(dst), "w", samplerate=sr, channels=fh.channels, subtype="PCM_16") as out:
            while left > 0:
                block = fh.read(min(left, 1 << 16), dtype="float32", always_2d=True)
                if not len(block):
                    break
                out.write(block)
                left -= len(block)


def listen_question(sd: Path) -> str:
    """What the Listener is asked: LISTEN_QUESTION and, when this song's questions were answered, what the person wants (the card
    that asks for the yes shows all of it)."""
    from hypnomix.app import dawintake as IN
    wants = [re.sub(r"\s+", " ", str(n)).strip(" .;") for n in IN.read_intake(sd).get("notes") or [] if str(n).strip()]
    return LISTEN_QUESTION + (f" What the person wants for this song: {'; '.join(wants)[:400]}." if wants else "")


def ask_listener(scan_dir: Path) -> str:
    """Let the Listener hear the loudest part of the snapshot's bounce -> what happened, in words. The audio goes only through
    chat.listen_tool, which shows what is sent, to whom and what it costs, and waits for the person's click. Blocks meanwhile."""
    import tempfile
    from hypnomix.app import chat as CH, chat_queue as Q
    sd = Path(scan_dir)
    sess = load_guided_session(sd) or {}
    raw = (sess.get("snapshot") or {}).get("bounce_path") or ""
    if not raw or not Path(raw).is_file():
        return "The Listener was not asked: there is no bounce of this song to send."
    with CH.LOCK:
        if Q.working() or CH.CHAT.get("pending"):
            return "Not sent: the assistant is still working. Try again when it is done."
        CH.CHAT.update(busy=True, stop=False, error="", turn_id=uuid.uuid4().hex[:8])
        CH.ping()
    heard = False
    try:
        with tempfile.TemporaryDirectory(prefix="hypnomix-listen-") as tmp:
            start, end = pick_loudest_excerpt(Path(raw))
            part = Path(tmp) / f"{Path(raw).stem[:60]} - loudest part.wav"
            try:
                _cut_excerpt(Path(raw), part, start, end)
            except Exception as e:
                return f"The Listener was not asked: the loudest part could not be cut out ({type(e).__name__})."
            song = str(sess.get("project") or "").removesuffix(" (DAW)").strip()
            out = str(CH.listen_tool({"audio": str(part), "question": listen_question(sd)},
                                     called=f"The loudest part of {f'“{song}”' if song else 'your song'}") or "")
        text = out.replace(CH.DATA_OPEN, "").replace(CH.DATA_CLOSE, "").strip()
        head, _, answer = text.partition("\n\n")
        heard = out.startswith(CH.DATA_OPEN) and " listened to " in head
        if not heard:
            if text.startswith("The person chose not to send"):
                return "Not sent: you declined, and the audio stayed on this computer."
            return f"The Listener did not hear it: {(text.removeprefix('error:').strip() or 'no answer came back.')[:300]}"
        n = _take_listener_notes(sd, parse_listener_notes(answer, start), (start, end))
        CH.say("note", f"Listener notes on {_clock(start)} to {_clock(end)} (its times count from the start of that part):\n\n{answer.strip()}")
        if not n:
            return "The Listener heard the loudest part. Its notes are above; none of them became a new finding."
        return f"The Listener heard the loudest part: {n} of its notes {'is' if n == 1 else 'are'} in your findings now."
    finally:
        CH.turn_over(heard)


def ask_listener_soon(scan_dir: Path) -> None:
    """ask_listener on a thread of its own (it waits for the click on the card that says what is sent); how it went is said in the chat."""
    from hypnomix.app import chat as CH
    threading.Thread(target=lambda: CH.say("note", ask_listener(scan_dir)), daemon=True, name="hypnomix-guided-listen").start()


def _clock(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def _take_listener_notes(sd: Path, notes: list[dict], excerpt: tuple[float, float]) -> int:
    """Put a Listener's notes into the session, each one once -> how many were new."""
    with _editing(sd):
        sess = load_guided_session(sd)
        if sess is None:
            return 0
        had = set(sess.get("listener_ids") or [])
        fresh = [n for n in notes if n["id"] not in had]
        sess["findings"] = merge_and_rank(sess.get("findings") or [], fresh, local_metrics=sess.get("metrics"), decisions=_load_decisions(sd),
                                          project=sess.get("project", ""), goals=sess.get("goals", ""))
        _attach_ab_info(sd, sess["findings"])
        sess["listener_ids"] = sorted(had | {n["id"] for n in fresh})
        sess["listener_ran"] = True
        sess["listener"] = dict(sess.get("listener") or {}, ran=True, excerpt=list(excerpt))
        _save_guided_session(sd, sess)
    return len(fresh)


# ---------------------------------------------------------------- Card Action Handlers (chat_cards)
def on_ab_card_action(card: dict, action: str, value) -> dict:
    """Handle Approve / Skip / Change it / Undo / Run deeper scan clicks on a Guided Review A/B card."""
    data = card.get("data") or {}
    sd = Path(str(data.get("scan_dir") or ""))
    fid = str(data.get("finding_id") or "")
    if not sd or not fid:
        raise ValueError("This A/B card is missing its scan reference.")

    if action == "deeper":
        mode = str(data.get("deeper_mode") or "quick_mix")
        info = start_deep_scan(sd, mode=mode, post_to_chat=True)
        return {"state": "open", "result": f"{info['label']} is already running" if info["already"] else f"Started: {info['label']}"}

    amount = None
    note = ""
    if action == "change":
        if isinstance(value, dict):
            amount = value.get("amount")
            note = str(value.get("note") or value.get("text") or "").strip()
        elif isinstance(value, (int, float)):
            amount = int(value)
        elif isinstance(value, str):
            m = re.search(r"\b(\d{1,3})\s*%", value)
            if m:
                amount = int(m.group(1))
            note = value.strip()

    res = record_decision(
        sd, fid, action, amount=amount, note=note, words=note,
        source=str(data.get("source_surface") or "assistant"),
        advance_chat=(action in ("approve", "skip", "change")),
    )

    if action == "approve":
        # Keep card open with Undo button so the person can always reverse the decision in one click
        return {
            "state": "open",
            "data": {"decided": "approve"},
            "actions": [{"id": "undo", "label": "Undo", "style": "quiet"}],
            "result": res["result"],
        }
    if action == "undo":
        actions = _ab_card_payload(sd, dict(res["finding"], state="open", needs_deeper_scan=False))[2]
        return {"state": "open", "data": {"decided": ""}, "actions": actions, "result": res["result"]}
    return {"state": "done", "data": {"decided": res["state"]}, "actions": [], "result": res["result"]}


def on_fixlist_card_action(card: dict, action: str, value) -> dict:
    """Clicking any row in a Guided Review `fixlist` card opens that finding as an A/B card."""
    data = card.get("data") or {}
    sd = Path(str(data.get("scan_dir") or ""))
    if action == "open" and value and sd:
        present_ab_card(sd, str(value))
        return {"state": "open", "result": f"Opened {value}"}
    return {"state": "open"}


def on_choice_card_action(card: dict, action: str, value) -> dict:
    """Handle Guided Review `choices` cards (continue after top 3, first-session taste question, listener setup)."""
    from hypnomix.app import chat as CH, chat_cards as K
    data = card.get("data") or {}
    said = K.answer_of(card, action, value)
    sd = Path(str(data.get("scan_dir") or ""))
    kind = str(data.get("kind") or "")
    choice_id = said["id"]

    if kind == "listener_setup":
        if choice_id == "setup_listener":
            CH.say("note", "In Review, choose Advanced and then “Set up a Listener…”: pick Google Gemini or OpenRouter and paste that "
                           "service's key. In HypnoMix it is “Set up a listener” in the Assistant's settings. It hears nothing until you ask it to.")
        return {"state": "done", "data": {"answer": said}, "result": said["label"]}

    if kind == "listener_ask":
        if choice_id == "ask_listener":
            ask_listener_soon(sd)
        return {"state": "done", "data": {"answer": said}, "result": said["label"]}

    if kind == "taste_question":
        gid = str(data.get("guide_id") or "")
        if gid:
            try:
                from hypnomix.app import guidance as GD
                sess = load_guided_session(sd) if sd else None
                GD.answer(gid, choice_id, source="person", project=(sess or {}).get("project", ""),
                          session=f"guided:{sd.name}", where="review")
            except Exception:
                pass
        return {"state": "done", "data": {"answer": said}, "result": said["label"]}

    if kind == "continue" and sd:
        sess = load_guided_session(sd)
        if not sess:
            return {"state": "done", "data": {"answer": said}, "result": said["label"]}
        if choice_id == "next5":
            with _editing(sd):
                sess = load_guided_session(sd) or sess
                sess["batch_size"] = len(sess.get("shown_ids") or []) + 5
                _save_guided_session(sd, sess)
            shown = set(sess.get("shown_ids") or [])
            nxt = next((f for f in _card_order(sess.get("findings") or []) if f["id"] not in shown and f.get("state") == "open"), None)
            if nxt:
                present_ab_card(sd, nxt["id"])
        elif choice_id == "show_all":
            present_fixlist_card(sd, f"All findings ({len(sess.get('findings') or [])})")
        elif choice_id == "deeper":
            start_deep_scan(sd, mode="quick_mix", post_to_chat=True)
        elif choice_id == "done":
            approved = sum(1 for f in sess.get("findings") or [] if f.get("state") == "approve")
            wait = _waiting(sd, sess)
            say = f"Guided Review wrapped up ({approved} fix{'es' if approved != 1 else ''} approved). "
            if wait:
                say += f"{wait} of them {'is' if wait == 1 else 'are'} not in your song yet: use the button at the top of Review. "
            CH.say("note", say + "You can switch to Advanced layout or reopen any item anytime.")
            try:
                from hypnomix.app import guidance as GD
                GD.finished("fix", f"guided:{sd.name}")
            except Exception:
                pass
        return {"state": "done", "data": {"answer": said}, "result": said["label"]}

    return {"state": "done", "data": {"answer": said}, "result": said["label"]}


# ---------------------------------------------------------------- HTTP Routes (wired by server.py)
def _resolve_scan_dir(raw_dir: str | None, *, cli: bool = False) -> Path | None:
    """The scan folder a request names, or the newest scan when it names none. ValueError for any folder that is not a scan of this
    app's: nothing else on the disk is read or written. cli: also a scan `hypnomix scan` made in its own output folder."""
    from hypnomix.app import server as S
    if raw_dir:
        try:
            return S.scan_dir(raw_dir)
        except (ValueError, OSError, RuntimeError):
            if cli:
                from hypnomix.core import paths
                d, root = Path(str(raw_dir)).expanduser().resolve(), (Path(paths.OUT) / "scan").resolve()
                if root in d.parents and (d / "findings.json").is_file():
                    return d
            raise ValueError("not one of this app's scans") from None
    sc = S.scans()
    return Path(sc[0]["dir"]) if sc else None


def handle_get(path: str, q: dict):
    """The GET /api/review/guided/* routes. None of them writes anything."""
    try:
        return _get(path, q)
    except ValueError as e:
        return 400, {"error": str(e)}


def handle_post(path: str, body: dict):
    """The POST /api/review/guided/* routes."""
    try:
        return _post(path, body if isinstance(body, dict) else {})
    except ValueError as e:
        return 400, {"error": str(e)}
    except TimeoutError:
        return 503, {"error": "This review is being written by another program. Try again in a moment."}


def _get(path: str, q: dict):
    if path == "/api/review/guided/state":
        has_legacy = str(q.get("has_legacy") or "").lower() in ("1", "true", "yes")
        pref = get_layout_pref(has_legacy_state=has_legacy)
        sd = _resolve_scan_dir(q.get("dir"))
        sess = load_guided_session(sd) if sd else None
        deep_job = job_status(sess["deep_job_id"]) if (sess and sess.get("deep_job_id")) else None
        snap_stale = False
        if sess and sess.get("snapshot"):
            snap_stale = snapshot_is_stale(sess["snapshot"], current_session_state(sess["snapshot"]))
        return 200, {
            "layout_pref": pref,
            "listener": listener_status(),
            "session": sess,
            "deep_job": deep_job,
            "snapshot_stale": snap_stale,
        }

    if path == "/api/review/guided/findings":
        sd = _resolve_scan_dir(q.get("dir"))
        if not sd:
            return 200, {"dir": "", "count": 0, "findings": [], "snapshot_stale": False}
        since = None
        if q.get("since") not in (None, ""):
            raw_since = q["since"]
            if isinstance(raw_since, bool):
                return 400, {"error": "since must be a unix timestamp"}
            try:
                since = float(raw_since)
            except (TypeError, ValueError, OverflowError):
                return 400, {"error": "since must be a unix timestamp"}
            if not math.isfinite(since):
                return 400, {"error": "since must be a unix timestamp"}
        return 200, findings_since(sd, since=since)

    if path == "/api/review/guided/status":
        jid = str(q.get("job") or "").strip()
        if jid:
            st = job_status(jid)
            if st is None:
                return 404, {"error": f"No guided review job {jid!r}"}
            return 200, st
        sd = _resolve_scan_dir(q.get("dir"))
        sess = load_guided_session(sd) if sd else None
        if sess and sess.get("deep_job_id"):
            return 200, job_status(sess["deep_job_id"]) or {"state": sess.get("deep_state", "idle")}
        return 200, {"state": (sess or {}).get("deep_state", "idle"), "dir": str(sd) if sd else ""}

    if path == "/api/review/guided/ab":
        sd = _resolve_scan_dir(q.get("dir"))
        fid = str(q.get("id") or "").strip()
        if not sd or not fid:
            return 400, {"error": "dir and id are required"}
        try:
            return 200, ab_info(sd, fid)
        except ValueError as e:
            return 404, {"error": str(e)}

    return None


def _post(path: str, body: dict):
    if path == "/api/review/guided/layout":
        try:
            pref = set_layout_pref(
                body.get("layout"),
                dismiss_try_note=body.get("dismiss_try_note"),
                existing_user=body.get("existing_user"),
            )
            return 200, {"ok": True, "layout_pref": pref}
        except ValueError as e:
            return 400, {"error": str(e)}

    if path == "/api/review/guided/start":
        sd = _resolve_scan_dir(body.get("dir"))
        if not sd:
            return 400, {"error": "No scanned song yet — scan a song or pass a scan folder first."}
        goals = str(body.get("goals") or "")
        sess = quick_listen(sd, goals=goals, project=str(body.get("project") or ""))
        post_chat = body.get("post_chat", True) is not False
        start_deep = body.get("background_deep", True) is not False
        if post_chat:
            res = post_guided_opening(sd, start_deep=start_deep)
            return 200, {"ok": True, "session": res["session"], "first_card_id": res["first_card_id"], "deep": res["deep"]}
        deep = start_deep_scan(sd, post_to_chat=False) if start_deep else None
        return 200, {"ok": True, "session": sess, "deep": deep}

    if path == "/api/review/guided/action":
        sd = _resolve_scan_dir(body.get("dir"))
        fid = str(body.get("id") or "").strip()
        act = str(body.get("action") or "").strip()
        if not sd or not fid or not act:
            return 400, {"error": "dir, id, and action are required"}
        amount = body.get("amount")
        if amount is not None:
            if isinstance(amount, bool):
                return 400, {"error": "amount must be a finite number"}
            try:
                amount_f = float(amount)
            except (TypeError, ValueError, OverflowError):
                return 400, {"error": "amount must be a finite number"}
            if not math.isfinite(amount_f):
                return 400, {"error": "amount must be a finite number"}
        try:
            res = record_decision(
                sd, fid, act,
                amount=amount,
                note=str(body.get("note") or ""),
                words=str(body.get("words") or body.get("note") or ""),
                source=str(body.get("source") or "assistant"),
                actor="agent" if body.get("actor") == "agent" else "person",      # a click on the page, unless a program says it is one
                advance_chat=bool(body.get("advance_chat", False)),
            )
            return 200, res
        except ValueError as e:
            return 400, {"error": str(e)}

    if path == "/api/review/guided/ab":
        sd = _resolve_scan_dir(body.get("dir"))
        fid = str(body.get("id") or "").strip()
        if not sd or not fid:
            return 400, {"error": "dir and id are required"}
        try:
            res = record_ab_pick(
                sd, fid, str(body.get("side") or "A"),
                match=body.get("match"),
                pick=bool(body.get("pick", False)),
                words=str(body.get("words") or ""),
                source=str(body.get("source") or "assistant"),
            )
            return 200, res
        except ValueError as e:
            return 400, {"error": str(e)}

    if path == "/api/review/guided/listen":
        if not body.get("dir"):                        # never the newest scan instead: that may be another song
            return 400, {"error": "Scan the song first: the Listener hears the bounce the scan makes."}
        sd = _resolve_scan_dir(body["dir"])
        status = listener_status()
        if not status["configured"]:
            return 409, {"error": status["note"]}
        if not ((load_guided_session(sd) or {}).get("snapshot") or {}).get("bounce_path"):
            sess = quick_listen(sd)
            if not (sess.get("snapshot") or {}).get("bounce_path"):
                return 409, {"error": "This scan made no bounce to listen to. Run Quick Mix & Master or a Full Mastering Scan, then ask."}
        ask_listener_soon(sd)
        return 200, {"ok": True, "line": "The chat shows what would be sent. Nothing goes out until you say yes."}

    if path == "/api/review/guided/deeper":
        sd = _resolve_scan_dir(body.get("dir"))
        mode = str(body.get("mode") or "quick_mix").strip().lower()
        if not sd:
            return 400, {"error": "dir is required"}
        if mode not in DEEPER_MODES:
            return 400, {"error": f"mode must be one of: {', '.join(DEEPER_MODES)}"}
        info = start_deep_scan(sd, mode=mode, post_to_chat=bool(body.get("post_chat", True)))
        return 200, {"ok": True, **info}

    if path == "/api/review/guided/goals":
        sd = _resolve_scan_dir(body.get("dir"))
        if not sd:
            return 400, {"error": "dir is required"}
        if load_guided_session(sd) is None:
            quick_listen(sd)
        with _editing(sd):
            sess = load_guided_session(sd)
            if "goals" in body:
                sess["goals"] = str(body.get("goals") or "")[:600]
            if body.get("reference"):
                ref = str(body["reference"]).strip()[:300]
                if ref and ref not in sess.setdefault("references", []):
                    sess["references"].append(ref)
            # Re-rank findings in light of updated goals (preserving decisions)
            sess["findings"] = merge_and_rank(
                sess.get("findings") or [], [], decisions=_load_decisions(sd),
                project=sess.get("project", ""), goals=sess.get("goals", ""),
            )
            _save_guided_session(sd, sess)
        return 200, {"ok": True, "session": sess}

    return None
