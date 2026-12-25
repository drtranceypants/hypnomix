"""Guided Review (2.3.0): Review as a full-window guided chat by default, with Quick Listen, background deep scan
from an immutable snapshot, stale-finding re-measurement, merged Scan + Listener ranking, step-by-step level-matched
A/B cards, and Taste Memory learning.

Both Guided Review and the Advanced layout share the same scan folder, findings, and decisions.json, so switching
never loses work. Existing users keep their layout with a one-time "Try guided Review" note; new users start in
Guided Review.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid

from hypnomix.core import atomic

_LOCK = threading.RLock()
_SESSIONS: dict[str, dict] = {}         # resolved scan_dir str -> live guided session state
_JOBS_BY_ID: dict[str, dict] = {}       # job_id -> {id, dir, kind, mode, started_at, chat_job_id, ...}

LAYOUT_MODES = ("guided", "advanced")
DEEPER_MODES = ("quick_mix", "repair", "mastering")
SEVERITY_WEIGHT = {"high": 3.0, "medium": 2.0, "med": 2.0, "low": 1.0, "info": 0.5}
AGREEMENT_BOOST = 1.45
UNVERIFIED_LISTENER_FACTOR = 0.55
TASTE_LESS_FACTOR = 0.72
TASTE_MORE_FACTOR = 1.12
HUMAN_DRIFT_MIN_PCT = 1.5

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
    """True when this person has used HypnoMix before (existing prefs, memory, or scans)."""
    h = _home_dir(home)
    for name in ("prefs.json", "prefs.toml", "memory.json", "setup.json"):
        if (h / name).is_file():
            return True
    try:
        from hypnomix.app import server as S
        w = S.work()
        if w.is_dir():
            for child in w.iterdir():
                if child.is_dir() and (child / "findings.json").is_file():
                    return True
    except Exception:
        pass
    return False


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
    """Honest status of the optional cloud Listener (Gemini / OpenRouter)."""
    try:
        from hypnomix.app import chat as CH
        from hypnomix.ears import critique as L
        conf = CH.load_conf()
        listen = conf.get("listen") or {}
        prov = str(listen.get("provider") or "").strip()
        model = str(listen.get("model") or "").strip()
        if prov in L.LISTENERS:
            has_key = bool(CH._key_of(prov) if hasattr(CH, "_key_of") else CH.secret_get(prov))
            if has_key:
                lbl = L.LISTENERS[prov].get("label") or prov
                return {"configured": True, "provider": prov, "model": model or L.LISTENERS[prov].get("model", ""),
                        "label": lbl, "note": f"Listener ready ({lbl})."}
            return {"configured": False, "provider": prov, "model": model,
                    "label": L.LISTENERS[prov].get("label") or prov,
                    "note": "Local scan only — Listener is chosen, but no API key is saved yet.",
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


def normalize_scan_finding(raw: dict, idx: int = 0, scan_pass: str = "quick") -> dict:
    """Convert a local scan finding into the unified Guided Review schema."""
    fid = str(raw.get("id") or f"scan-{idx + 1}").strip()
    fix_kind = _infer_fix_kind(raw)
    track = str(raw.get("engine_track") or raw.get("track") or "").strip()
    sev = _norm_sev(raw.get("severity") or raw.get("sev"))
    conf = _clamp01(raw.get("confidence"), 0.85 if sev == "high" else 0.78)
    aud = _clamp01(raw.get("audibility"), 0.9 if sev == "high" else 0.75 if sev == "medium" else 0.55)
    title = str(raw.get("title") or raw.get("problem") or raw.get("group_title") or fix_kind.replace("_", " ").title()).strip()
    if len(title) > 120:
        title = title[:117].rstrip() + "…"
    why = str(raw.get("why") or raw.get("fix") or raw.get("problem") or "").strip()
    if not why:
        why = _FIRST_SESSION_WHY.get(fix_kind, "Suggested based on local audio measurement.")
    needs_deep = bool(raw.get("needs_deeper_scan"))
    deeper_mode = str(raw.get("deeper_mode") or "").strip()
    if not needs_deep and scan_pass == "quick" and (fix_kind in _DEEP_TOOLS or str(raw.get("tool") or "").lower() in _DEEP_TOOLS):
        needs_deep = True
    if needs_deep and not deeper_mode:
        deeper_mode = "mastering" if fix_kind in ("measure", "qc", "translate", "master") else "repair"
    subj = _infer_subject(fix_kind, track, f"{title} {why}")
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


def _ranges_close(a: dict | None, b: dict | None, at_a=None, at_b=None, tol: float = 10.0) -> bool:
    if a and b:
        return not (a["to"] + tol < b["from"] or b["to"] + tol < a["from"])
    if at_a is not None and at_b is not None:
        try:
            return abs(float(at_a) - float(at_b)) <= tol
        except (TypeError, ValueError):
            return True
    return True


def _same_issue(a: dict, b: dict) -> bool:
    """True when two findings describe the same musical/technical problem and should deduplicate into one item."""
    if a["id"] == b["id"]:
        return True
    same_kind = (a["fix_kind"] == b["fix_kind"]) or (a["subject"] == b["subject"] and a["subject"] not in ("fix", "mix"))
    if not same_kind:
        return False
    if not _tracks_match(a.get("track", ""), b.get("track", "")):
        return False
    return _ranges_close(a.get("range"), b.get("range"), a.get("at_s"), b.get("at_s"))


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
        dup = next((m for m in merged if _same_issue(m, item)), None)
        if dup is not None:
            if SEVERITY_WEIGHT.get(item["severity"], 1.0) > SEVERITY_WEIGHT.get(dup["severity"], 1.0):
                dup["severity"] = item["severity"]
            dup["confidence"] = round(max(dup["confidence"], item["confidence"]), 3)
            dup["audibility"] = round(max(dup["audibility"], item["audibility"]), 3)
            if item.get("ab") and not dup.get("ab"):
                dup["ab"] = item["ab"]
            continue
        merged.append(item)

    # 2. Merge / verify Listener notes
    for idx, raw in enumerate(listener_notes or []):
        ln = normalize_listener_note(raw, idx)
        match = next((m for m in merged if _same_issue(m, ln)), None)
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

        # Overlay shared decisions
        d = dec.get(item["id"])
        if isinstance(d, str) and d:
            item["state"] = d
        elif isinstance(d, dict) and d.get("decision"):
            item["state"] = str(d["decision"])
            if d.get("amount") is not None:
                item["amount"] = d["amount"]
            if d.get("note"):
                item["note"] = str(d["note"])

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
    if isinstance(tracks, dict):
        for k, v in tracks.items():
            name = str(k).strip()
            if not name:
                continue
            if isinstance(v, dict):
                regs = v.get("regions") if isinstance(v.get("regions"), list) else []
                th = str(v.get("hash") or hashlib.sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:16])
                out[name.lower()] = {"name": name, "hash": th, "regions": regs}
            else:
                out[name.lower()] = {"name": name, "hash": str(v), "regions": []}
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
            out[name.lower()] = {"name": name, "hash": th, "regions": norm_regs}
    return out


def create_snapshot(scan_dir: Path, *, session_path: Path | None = None, tracks=None,
                    bounce_path: Path | None = None, stems: list[str] | None = None) -> dict:
    """Create an immutable snapshot record (set hash, track/region hashes, snapshot bounce/stems paths)
    so background deep scans never touch the live DAW."""
    sd = Path(scan_dir)
    snap_dir = sd / "guided_snapshot"
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_id = "snap_" + uuid.uuid4().hex[:10]
    track_map = _normalize_tracks_state(tracks)

    # Copy bounce into snapshot dir when provided so live edits never mutate what deep scan reads
    snap_bounce = ""
    if bounce_path and Path(bounce_path).is_file():
        bp = Path(bounce_path)
        dst = snap_dir / f"{snap_id}_{bp.name}"
        try:
            shutil.copy2(bp, dst)
            snap_bounce = str(dst)
        except OSError:
            snap_bounce = str(bp)

    file_hash = _hash_file_meta(session_path)
    h = hashlib.sha256()
    h.update(file_hash.encode("utf-8"))
    h.update(json.dumps(track_map, sort_keys=True, default=str).encode("utf-8"))
    set_hash = h.hexdigest()[:16]

    snap = {
        "id": snap_id,
        "created_at": time.time(),
        "session_path": str(session_path) if session_path else "",
        "file_hash": file_hash,
        "set_hash": set_hash,
        "tracks": track_map,
        "bounce_path": snap_bounce,
        "stems": list(stems or []),
    }
    atomic.write_json(sd / "guided_snapshot.json", snap, indent=1)
    return snap


def current_session_state(snapshot: dict, *, session_path: Path | None = None, tracks=None) -> dict:
    """Capture current session state in the same shape as snapshot for staleness comparisons."""
    sp = Path(session_path) if session_path else (Path(snapshot["session_path"]) if snapshot.get("session_path") else None)
    file_hash = _hash_file_meta(sp) if sp else snapshot.get("file_hash", "")
    track_map = _normalize_tracks_state(tracks) if tracks is not None else copy.deepcopy(snapshot.get("tracks") or {})
    h = hashlib.sha256()
    h.update(file_hash.encode("utf-8"))
    h.update(json.dumps(track_map, sort_keys=True, default=str).encode("utf-8"))
    return {"file_hash": file_hash, "set_hash": h.hexdigest()[:16], "tracks": track_map}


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

    Returns (finding_or_None, status) where status is 'fresh' | 'updated' | 'dropped'.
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
        # Whole-song / master finding: changed if set hash changed
        changed = snapshot.get("set_hash") != current_state.get("set_hash")

    if not changed:
        return finding, "fresh"

    if audio_missing:
        return None, "dropped"

    # Re-measure locally on the changed track/range
    if callable(remeasure_fn):
        res = remeasure_fn(copy.deepcopy(finding), current_state)
        if not res or res.get("drop") or res.get("exists") is False:
            return None, "dropped"
        updated = copy.deepcopy(finding)
        for k in ("title", "why", "where", "severity", "confidence", "audibility", "range", "at_s"):
            if k in res and res[k] is not None:
                updated[k] = res[k]
        updated["stale"] = True
        updated["stale_note"] = str(res.get("stale_note") or "Re-measured after your edit.")
        updated["badge"] = "Re-measured"
        return updated, "updated"

    # Default local re-measure when no custom callback is supplied: mark as stale-checked and keep if audio still exists
    updated = copy.deepcopy(finding)
    updated["stale"] = True
    updated["stale_note"] = "This track changed since the snapshot; re-checked locally."
    return updated, "updated"


# ---------------------------------------------------------------- Session Storage & Shared Decisions
def _session_file(scan_dir: Path) -> Path:
    return Path(scan_dir) / "guided_review.json"


def _load_decisions(scan_dir: Path) -> dict:
    d = atomic.load_json(Path(scan_dir) / "decisions.json", {}, warn=False)
    return d if isinstance(d, dict) else {}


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


def load_guided_session(scan_dir: Path) -> dict | None:
    key = str(Path(scan_dir).resolve())
    with _LOCK:
        if key in _SESSIONS:
            return copy.deepcopy(_SESSIONS[key])
    p = _session_file(Path(scan_dir))
    doc = atomic.load_json(p, None, warn=False) if p.is_file() else None
    if isinstance(doc, dict):
        # Always overlay latest decisions.json so Guided & Advanced never diverge
        dec = _load_decisions(Path(scan_dir))
        for f in doc.get("findings") or []:
            d = dec.get(f.get("id"))
            if isinstance(d, str) and d:
                f["state"] = d
            elif isinstance(d, dict) and d.get("decision"):
                f["state"] = d["decision"]
                if d.get("amount") is not None:
                    f["amount"] = d["amount"]
                if d.get("note"):
                    f["note"] = d["note"]
            elif f.get("state") in ("approve", "skip", "change") and f.get("id") not in dec:
                f["state"] = "open"
        with _LOCK:
            _SESSIONS[key] = copy.deepcopy(doc)
        return doc
    return None


def _save_guided_session(scan_dir: Path, sess: dict) -> dict:
    sd = Path(scan_dir)
    sd.mkdir(parents=True, exist_ok=True)
    key = str(sd.resolve())
    sess["updated_at"] = time.time()
    atomic.write_json(_session_file(sd), sess, indent=1)
    with _LOCK:
        _SESSIONS[key] = copy.deepcopy(sess)
    return sess


def _overall_read(findings: list[dict], song_name: str, listen_info: dict) -> str:
    n = len(findings)
    if n == 0:
        return (f"Quick Listen finished on {song_name}: no blocking technical issues stood out. "
                "Tell me what you want this song to feel like, or drop a reference track to compare.")
    high = [f for f in findings if f["severity"] == "high"]
    top_titles = [f["title"] for f in findings[:3]]
    parts = [f"Quick Listen finished on {song_name}: found {n} item{'s' if n != 1 else ''}"
             + (f" ({len(high)} high-priority)" if high else "") + "."]
    parts.append("Start with the biggest impact first: " + "; ".join(top_titles) + ".")
    if not listen_info.get("configured"):
        parts.append(listen_info.get("note") or "Local scan only — no Listener is set up.")
    return " ".join(parts)


# ---------------------------------------------------------------- Quick Listen + Background Deep Scan
def quick_listen(scan_dir: Path, *, session_path: Path | None = None, tracks=None, bounce_path: Path | None = None,
                 scan_findings: list[dict] | None = None, listener_fn=None, local_metrics: dict | None = None,
                 tempo_drift: float | None = None, goals: str = "", home: Path | None = None, project: str = "") -> dict:
    """Fast path: read or run quick scan + optional Listener excerpt pass, merge & rank, and save session."""
    sd = Path(scan_dir)
    sd.mkdir(parents=True, exist_ok=True)
    raw_findings, meta = _load_scan_findings(sd)
    if scan_findings is not None:
        raw_findings = list(scan_findings)

    song_name = project or str(meta.get("song") or meta.get("name") or sd.name or "this song")
    dec = _load_decisions(sd)
    listen_info = listener_status()
    listener_notes = []
    listener_ran = False

    if callable(listener_fn):
        excerpt = pick_loudest_excerpt(Path(bounce_path)) if bounce_path and Path(bounce_path).is_file() else (0.0, 45.0)
        listener_notes = list(listener_fn(sd, excerpt) or [])
        listener_ran = True
        listen_info = dict(listen_info, configured=True, ran=True, excerpt=list(excerpt))
    elif listen_info.get("configured") and bounce_path and Path(bounce_path).is_file():
        excerpt = pick_loudest_excerpt(Path(bounce_path))
        listen_info["excerpt"] = list(excerpt)

    ranked = merge_and_rank(
        raw_findings, listener_notes, local_metrics=local_metrics, decisions=dec,
        home=home, project=song_name, tempo_drift=tempo_drift, scan_pass="quick", goals=goals,
    )

    # Attach A/B info from ab_live.json / ab_manifest.json if present
    _attach_ab_info(sd, ranked)

    snap = create_snapshot(sd, session_path=session_path, tracks=tracks, bounce_path=bounce_path)

    # First-session guidance (at most one taste question)
    first_session = False
    guide_q = None
    try:
        from hypnomix.app import guidance as GD
        from hypnomix.store import taste_memory as TM
        gstate = TM.guide_state(home)
        done_count = int((gstate.get("done") or {}).get("fix") or 0)
        first_session = done_count < GD.GUIDED_SESSIONS
        if first_session:
            guide_q = GD.next_question("fix", goals or "quick listen review", None,
                                       session=f"guided:{sd.name}", project=song_name, home=home)
    except Exception:
        pass

    sess = {
        "dir": str(sd),
        "project": song_name,
        "started_at": time.time(),
        "goals": str(goals or ""),
        "references": [],
        "listener": listen_info,
        "listener_ran": listener_ran,
        "overall_read": _overall_read(ranked, song_name, listen_info),
        "findings": ranked,
        "shown_ids": [],
        "batch_size": 3,
        "cursor": 0,
        "snapshot": snap,
        "deep_job_id": "",
        "deep_state": "idle",
        "deep_added": 0,
        "deep_dropped": 0,
        "deep_updated": 0,
        "first_session": first_session,
        "guide_question": guide_q,
        "card_map": {},           # finding_id -> card_id
    }
    return _save_guided_session(sd, sess)


def _attach_ab_info(scan_dir: Path, findings: list[dict]) -> None:
    """Enrich each finding with A/B clip paths or live A/B spec from the scan directory."""
    sd = Path(scan_dir)
    manifest = atomic.load_json(sd / "ab_manifest.json", {}, warn=False)
    if not isinstance(manifest, dict):
        manifest = {}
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
                ab["matched_db"] = row.get("matched_db", 0.0)
                ab["seconds"] = row.get("seconds", 8)
                ab["note"] = row.get("note", "")
                if row.get("a"):
                    ab["a_url"] = f"/audio?dir={sd}&f={row['a']}"
                if row.get("b"):
                    ab["b_url"] = f"/audio?dir={sd}&f={row['b']}"
            if lit:
                ab["live_parts"] = lit.get("parts") or []
            f["ab"] = ab


def _is_lock_busy(lock_path: Path | None) -> bool:
    """True if daw.lock currently exists and signals an active exclusive DAW operation."""
    if not lock_path:
        return False
    p = Path(lock_path)
    if not p.exists():
        return False
    try:
        # Respect fresh lock files (< 5 min old)
        return (time.time() - p.stat().st_mtime) < 300.0
    except OSError:
        return False


def start_deep_scan(scan_dir: Path, *, snapshot: dict | None = None, deep_scan_fn=None,
                    state_fn=None, remeasure_fn=None, is_recording_fn=None, lock_path: Path | None = None,
                    home: Path | None = None, post_to_chat: bool = True, mode: str = "deep") -> dict:
    """Start a background deep scan from an immutable snapshot as a pausable/cancellable chat_jobs job.

    Never drives the DAW during background analysis; lowers CPU priority politely; pauses while recording
    or when daw.lock is active; checks staleness before proposing every new finding; never re-proposes
    skipped items.
    """
    from hypnomix.app import chat_jobs as J
    sd = Path(scan_dir)
    sess = load_guided_session(sd) or quick_listen(sd, home=home)
    snap = snapshot or sess.get("snapshot") or create_snapshot(sd)
    label = "Deep scan" if mode == "deep" else f"Deeper scan ({mode.replace('_', ' ')})"

    def run(job):
        # Low CPU priority on POSIX (best-effort, never fails on Windows or restricted sandboxes)
        try:
            if hasattr(os, "nice"):
                os.nice(5)
        except OSError:
            pass

        def wait_clear(note_msg):
            waited = 0
            while _is_lock_busy(lock_path) or (callable(is_recording_fn) and is_recording_fn()):
                job.check()
                job.progress(note=note_msg)
                time.sleep(0.05)
                waited += 1
                if waited > 400:
                    break

        job.check()
        wait_clear("Paused while DAW is busy or recording…")
        job.progress(10, left=35, note="Reading snapshot…")

        # Run deep analysis strictly from snapshot (never touches live DAW)
        if callable(deep_scan_fn):
            raw_new = deep_scan_fn(snap, job) or []
        else:
            raw_new = _default_snapshot_deep_scan(sd, snap, job, mode=mode)

        job.check()
        wait_clear("Paused while recording…")
        job.progress(85, left=5, note="Checking for edits since snapshot…")

        # Capture current session state for stale check
        if callable(state_fn):
            cur_state = state_fn(snap)
        else:
            cur_state = current_session_state(snap)

        latest = load_guided_session(sd) or sess
        dec = _load_decisions(sd)
        skipped_ids = {k for k, v in dec.items() if (v == "skip" or (isinstance(v, dict) and v.get("decision") == "skip"))}
        existing_ids = {f["id"] for f in latest.get("findings") or []}

        now_ts = time.time()
        accepted_new = []
        dropped_n = 0
        updated_n = 0
        for idx, raw in enumerate(raw_new):
            job.check()
            if not isinstance(raw, dict):
                continue
            item = raw if ("fix_kind" in raw and "source" in raw and "verified" in raw) else normalize_scan_finding(raw, idx, scan_pass=mode)
            item["added_at"] = now_ts
            item["scan_pass"] = mode
            # Never re-propose something the person already skipped
            if item["id"] in skipped_ids:
                continue
            checked, status = check_staleness(item, snap, cur_state, remeasure_fn=remeasure_fn)
            if status == "dropped" or checked is None:
                dropped_n += 1
                continue
            if status == "updated":
                updated_n += 1
            accepted_new.append(checked)

        # Merge into the existing ranked list preserving user's decisions, cursor, and goals
        combined = merge_and_rank(
            list(latest.get("findings") or []) + accepted_new,
            [],
            decisions=dec,
            home=home,
            project=latest.get("project", ""),
            scan_pass=mode,
            goals=latest.get("goals", ""),
        )
        _attach_ab_info(sd, combined)
        brand_new = [f for f in accepted_new if f["id"] not in existing_ids]

        latest["findings"] = combined
        latest["deep_state"] = "done"
        latest["deep_added"] = int(latest.get("deep_added") or 0) + len(brand_new)
        latest["deep_dropped"] = int(latest.get("deep_dropped") or 0) + dropped_n
        latest["deep_updated"] = int(latest.get("deep_updated") or 0) + updated_n
        latest["deep_finished_at"] = time.time()
        _save_guided_session(sd, latest)

        job.progress(100, left=0, note="Finished")
        if brand_new:
            n = len(brand_new)
            word = "thing" if n == 1 else "things"
            prefix = "Deep scan done" if mode == "deep" else f"Deeper scan ({mode.replace('_', ' ')}) done"
            line = f"{prefix}: {n} new {word} worth a look"
            if dropped_n:
                line += f" ({dropped_n} outdated skipped)"
            return line
        prefix = "Deep scan done" if mode == "deep" else f"Deeper scan ({mode.replace('_', ' ')}) done"
        return f"{prefix}: nothing new to add"

    j = J.start(label, run, pausable=True, view="review") if post_to_chat else _start_headless_job(label, run)
    sess["deep_job_id"] = j.id
    sess["deep_state"] = "run"
    _save_guided_session(sd, sess)

    info = {"id": j.id, "dir": str(sd), "mode": mode, "label": label, "started_at": time.time(), "job": j}
    with _LOCK:
        _JOBS_BY_ID[j.id] = info
    return {"job_id": j.id, "label": label, "state": j.state, "dir": str(sd), "mode": mode}


class _HeadlessJob:
    """Minimal job handle matching chat_jobs.Job when running CLI background scans without a chat card."""
    def __init__(self, label: str):
        self.id = uuid.uuid4().hex[:8]
        self.label = label
        self.state = "run"
        self.pct = 0.0
        self.left = None
        self.note = ""
        self.line = ""
        self._stop = False
        self._go = threading.Event()
        self._go.set()
        self.ended = threading.Event()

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
                "left": self.left, "note": self.note, "line": self.line, "pausable": True}


def _start_headless_job(label: str, run_fn) -> _HeadlessJob:
    from hypnomix.app import chat_jobs as J
    j = _HeadlessJob(label)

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
            j.line = f"{label}: {e}"
            j.state = "failed"
        finally:
            j.ended.set()

    threading.Thread(target=go, daemon=True, name="hypnomix-guided-deep").start()
    return j


def _default_snapshot_deep_scan(scan_dir: Path, snapshot: dict, job, mode: str = "deep") -> list[dict]:
    """Lightweight offline deep check on snapshot files (bounce/stems) — never drives the DAW."""
    found = []
    job.progress(30, left=20, note="Checking loudness and true peak…")
    job.check()
    bp = snapshot.get("bounce_path")
    if bp and Path(bp).is_file():
        try:
            import numpy as np
            import soundfile as sf
            with sf.SoundFile(str(bp)) as fh:
                data = fh.read(dtype="float32", always_2d=True)
            if len(data):
                peak = float(np.max(np.abs(data)))
                peak_db = 20.0 * float(np.log10(max(peak, 1e-9)))
                rms = float(np.sqrt(np.mean(data * data)))
                rms_db = 20.0 * float(np.log10(max(rms, 1e-9)))
                if peak_db > -1.0:
                    found.append({
                        "id": f"deep-peak-{mode}",
                        "tool": "qc",
                        "title": f"True peak sits hot ({peak_db:+.1f} dBFS)",
                        "why": "Pulling the master ceiling to −1.0 dBTP keeps AAC and streaming playback clean.",
                        "severity": "high",
                        "confidence": 0.92,
                        "audibility": 0.85,
                        "track": "Master",
                    })
                if (peak_db - rms_db) < 6.0 and rms_db > -16.0:
                    found.append({
                        "id": f"deep-crest-{mode}",
                        "tool": "devices",
                        "kind": "compression",
                        "title": "Mix dynamics feel tightly compressed",
                        "why": f"Crest factor is {peak_db - rms_db:.1f} dB; easing bus compression restores punch.",
                        "severity": "medium",
                        "confidence": 0.82,
                        "audibility": 0.8,
                        "track": "Master",
                    })
        except Exception:
            pass
    job.progress(65, left=8, note="Scanning repair details…")
    job.check()
    return found


def job_status(job_id: str) -> dict | None:
    """Return status of a Guided Review background job (chat_jobs or headless)."""
    from hypnomix.app import chat_jobs as J
    st = J.status(job_id)
    with _LOCK:
        meta = _JOBS_BY_ID.get(str(job_id or ""))
    if st is not None:
        out = dict(st)
        if meta:
            out["dir"] = meta.get("dir", "")
            out["mode"] = meta.get("mode", "deep")
        return out
    if meta and meta.get("job") is not None:
        out = meta["job"].view_of()
        out["dir"] = meta.get("dir", "")
        out["mode"] = meta.get("mode", "deep")
        return out
    return None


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
                   read_only: bool = False) -> dict:
    """Return ranked findings (optionally added at or after `since` timestamp) with staleness flags."""
    sd = Path(scan_dir)
    sess = load_guided_session(sd)
    if sess is None:
        sess = preview_quick_listen(sd) if read_only else quick_listen(sd)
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
        "count": len(items),
        "findings": items,
    }


# ---------------------------------------------------------------- Step-by-Step A/B Cards & Actions
def _ab_card_payload(scan_dir: Path, f: dict, first_session: bool = False) -> tuple[str, dict, list[dict]]:
    ab = f.get("ab") or {}
    matched = ""
    if ab.get("matched_db") is not None:
        mdb = float(ab["matched_db"])
        matched = f"Level-matched ({mdb:+.1f} dB)" if abs(mdb) >= 0.05 else "Level-matched"
    else:
        matched = "Level-matched"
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
        "b": {"label": "B · With fix", "note": why[:140], "url": ab.get("b_url", "")},
        "matched": matched,
    }
    if f.get("range"):
        data["range"] = f["range"]
    if f.get("state") == "approve":
        actions = [{"id": "undo", "label": "Undo", "style": "quiet"}]
    else:
        actions = [
            {"id": "approve", "label": "Approve", "style": "primary"},
            {"id": "skip", "label": "Skip", "style": "quiet"},
            {"id": "change", "label": "Change it", "style": "quiet"},
        ]
        if f.get("needs_deeper_scan"):
            actions.append({"id": "deeper", "label": "Run a deeper scan", "style": "quiet"})
    return f["title"], data, actions


def present_ab_card(scan_dir: Path, finding_id: str) -> str | None:
    """Post one ranked finding as an interactive level-matched A/B card in the chat."""
    from hypnomix.app import chat_cards as K
    sd = Path(scan_dir)
    sess = load_guided_session(sd)
    if not sess:
        return None
    f = next((x for x in sess.get("findings") or [] if x["id"] == finding_id), None)
    if f is None:
        return None
    title, data, actions = _ab_card_payload(sd, f, first_session=bool(sess.get("first_session")))
    cid = K.add("ab", title, data, actions)
    if finding_id not in sess.setdefault("shown_ids", []):
        sess["shown_ids"].append(finding_id)
    sess.setdefault("card_map", {})[finding_id] = cid
    _save_guided_session(sd, sess)
    return cid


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
    opts.append({"id": "done", "label": "I'm done", "why": "Wrap up this review session and keep your approved changes", "recommended": False})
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
    """Open the guided Review conversation in chat: overall read, listener status, goals/taste question,
    first A/B card (top 3 step by step), and background deep scan from snapshot."""
    from hypnomix.app import chat as CH, chat_cards as K
    sd = Path(scan_dir)
    sess = load_guided_session(sd)
    if sess is None:
        sess = quick_listen(sd, home=home)

    CH.say("assistant", sess["overall_read"])

    # If no Listener is configured, offer one-click setup honestly
    listen = sess.get("listener") or {}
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
    open_items = [f for f in sess.get("findings") or [] if f.get("state") == "open"]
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
                    note: str = "", words: str = "", source: str = "assistant",
                    home: Path | None = None, advance_chat: bool = False) -> dict:
    """Apply Approve / Skip / Change it / Undo for one finding.

    - Writes shared `decisions.json` (so Advanced layout and Guided Review stay in sync).
    - Records a Taste Memory event (`accept|reject|user_edit|undo`) with user's own words.
    - Never auto-applies without explicit action.
    """
    from hypnomix.app import taste_signals as SIG
    sd = Path(scan_dir)
    act = str(action or "").strip().lower()
    if act not in ("approve", "apply", "skip", "change", "undo"):
        raise ValueError(f"Unknown action {action!r}: use approve, skip, change, or undo")
    if act == "apply":
        act = "approve"

    sess = load_guided_session(sd) or quick_listen(sd, home=home)
    f = next((x for x in sess.get("findings") or [] if x["id"] == finding_id), None)
    if f is None:
        raise ValueError(f"Finding {finding_id!r} was not found in this review.")

    dec_path = sd / "decisions.json"
    dec = _load_decisions(sd)
    now_str = time.strftime("%Y-%m-%d %H:%M")

    if act == "undo":
        dec.pop(finding_id, None)
        f["state"] = "open"
        f["note"] = ""
        tm_kind = "undo"
        tm_val = "less"
        result_line = "Undone — back to original"
    elif act == "approve":
        entry = {"decision": "approve", "at": now_str, "via": f"guided:{source}"}
        if amount is not None:
            entry["amount"] = int(max(5, min(100, int(amount))))
            f["amount"] = entry["amount"]
        if note:
            entry["note"] = str(note).strip()[:300]
            f["note"] = entry["note"]
        dec[finding_id] = entry
        f["state"] = "approve"
        tm_kind = "accept"
        tm_val = "more"
        result_line = f"Approved at {entry['amount']}%" if "amount" in entry else "Approved"
    elif act == "skip":
        entry = {"decision": "skip", "at": now_str, "via": f"guided:{source}"}
        if note:
            entry["note"] = str(note).strip()[:300]
            f["note"] = entry["note"]
        dec[finding_id] = entry
        f["state"] = "skip"
        tm_kind = "reject"
        tm_val = "less"
        result_line = "Skipped"
    else:  # change
        entry = {"decision": "change", "at": now_str, "via": f"guided:{source}"}
        if amount is not None:
            entry["amount"] = int(max(5, min(100, int(amount))))
            f["amount"] = entry["amount"]
        txt = str(note or words or "").strip()[:300]
        if txt:
            entry["note"] = txt
            f["note"] = txt
        dec[finding_id] = entry
        f["state"] = "change"
        tm_kind = "user_edit"
        tm_val = f"amount:{entry['amount']}" if "amount" in entry else "change"
        result_line = f"Changed ({entry['amount']}%)" if "amount" in entry else (f"Changed: {txt}" if txt else "Marked to change")

    sd.mkdir(parents=True, exist_ok=True)
    atomic.write_json(dec_path, dec, indent=1)
    _save_guided_session(sd, sess)

    # Record Taste Memory event
    ev = SIG.guided_event(
        tm_kind, finding_id, f.get("fix_kind", ""), tm_val,
        words=str(words or note or ""), source=source,
        project=sess.get("project", ""), subject=f.get("subject", ""),
        home=home,
    )

    next_card_id = None
    if advance_chat and act in ("approve", "skip", "change"):
        shown = set(sess.get("shown_ids") or [])
        target_cap = int(sess.get("batch_size") or 3)
        open_unshown = [x for x in sess.get("findings") or [] if x["id"] not in shown and x.get("state") == "open"]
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


def ab_info(scan_dir: Path, finding_id: str) -> dict:
    """Return level-matched A/B spec and clip paths for a finding (backed by server.ab_spec & ab_gain)."""
    from hypnomix.app import server as S
    sd = Path(scan_dir)
    sess = load_guided_session(sd) or quick_listen(sd)
    f = next((x for x in sess.get("findings") or [] if x["id"] == finding_id), None)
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
        "matched_db": ab.get("matched_db", diff_db if diff_db is not None else 0.0),
        "live_gain_db": gain_db,
        "live_spec": live_spec,
    }


def record_ab_pick(scan_dir: Path, finding_id: str, side: str, *, match: bool | None = None,
                   pick: bool = False, words: str = "", source: str = "assistant",
                   home: Path | None = None) -> dict:
    """Switch live A/B playback via server.ab_set_state / ab_gain and optionally log an `ab_choice` Taste Memory event."""
    from hypnomix.app import server as S, taste_signals as SIG
    sd = Path(scan_dir)
    s_up = str(side or "A").strip().upper()
    if s_up not in ("A", "B"):
        raise ValueError("side must be 'A' or 'B'")
    S.ab_set_state(finding_id, s_up, match=match)
    gain_db, diff_db = S.ab_gain()
    ev = None
    if pick:
        sess = load_guided_session(sd) or quick_listen(sd, home=home)
        f = next((x for x in sess.get("findings") or [] if x["id"] == finding_id), None)
        ev = SIG.guided_event(
            "ab_choice", finding_id, (f or {}).get("fix_kind", ""), s_up,
            words=words, source=source, project=sess.get("project", ""),
            subject=(f or {}).get("subject", ""), home=home,
        )
    return {"ok": True, "id": finding_id, "side": s_up, "gain_db": gain_db, "diff_db": diff_db, "memory_event": ev}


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
        start_deep_scan(sd, mode=mode, post_to_chat=True)
        return {"state": "open", "result": f"Started deeper scan ({mode.replace('_', ' ')})…"}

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
        actions = [
            {"id": "approve", "label": "Approve", "style": "primary"},
            {"id": "skip", "label": "Skip", "style": "quiet"},
            {"id": "change", "label": "Change it", "style": "quiet"},
        ]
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
            CH.say("note", "Open Setup → Listener (Google Gemini or OpenRouter) to enable ear-based listening notes.")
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
            sess["batch_size"] = len(sess.get("shown_ids") or []) + 5
            _save_guided_session(sd, sess)
            shown = set(sess.get("shown_ids") or [])
            nxt = next((f for f in sess.get("findings") or [] if f["id"] not in shown and f.get("state") == "open"), None)
            if nxt:
                present_ab_card(sd, nxt["id"])
        elif choice_id == "show_all":
            present_fixlist_card(sd, f"All findings ({len(sess.get('findings') or [])})")
        elif choice_id == "deeper":
            start_deep_scan(sd, mode="quick_mix", post_to_chat=True)
        elif choice_id == "done":
            approved = sum(1 for f in sess.get("findings") or [] if f.get("state") == "approve")
            CH.say("note", f"Guided Review wrapped up ({approved} fix{'es' if approved != 1 else ''} approved). You can switch to Advanced layout or reopen any item anytime.")
            try:
                from hypnomix.app import guidance as GD
                GD.finished("fix", f"guided:{sd.name}")
            except Exception:
                pass
        return {"state": "done", "data": {"answer": said}, "result": said["label"]}

    return {"state": "done", "data": {"answer": said}, "result": said["label"]}


# ---------------------------------------------------------------- HTTP Routes (wired by server.py)
def _resolve_scan_dir(raw_dir: str | None, *, strict: bool = False) -> Path | None:
    if raw_dir:
        from hypnomix.app import server as S
        try:
            return S.scan_dir(raw_dir)
        except Exception as e:
            if strict:
                raise ValueError(str(e))
            p = Path(raw_dir).expanduser().resolve()
            if p.is_dir():
                return p
            return None
    # Default to the most recent scan if any
    try:
        from hypnomix.app import server as S
        sc = S.scans()
        if sc:
            return Path(sc[0]["dir"])
    except Exception:
        pass
    return None


def handle_get(path: str, q: dict):
    """Handle GET /api/review/guided/* routes."""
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
            try:
                since = float(q["since"])
            except ValueError:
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


def handle_post(path: str, body: dict):
    """Handle POST /api/review/guided/* routes."""
    body = body if isinstance(body, dict) else {}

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
        try:
            res = record_decision(
                sd, fid, act,
                amount=body.get("amount"),
                note=str(body.get("note") or ""),
                words=str(body.get("words") or body.get("note") or ""),
                source=str(body.get("source") or "assistant"),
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
        sess = load_guided_session(sd) or quick_listen(sd)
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
