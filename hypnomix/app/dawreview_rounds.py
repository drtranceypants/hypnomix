"""Apply All in measured rounds, for HypnoDAW's Review. Nothing listens here unless the caller passes a `listener_fn`
(the app passes none: its Listener is asked on its own, with the person's yes, guided_review.ask_listener).

Replaces blind single-pass "Apply All" stacking with an iterative closed-loop
production pipeline that respects the artist's genre, dynamics, and mix intent:

  1. Baseline measurement ("Before") + automatic pre-review snapshot.
  2. Round 1 (Technical / Surgical): clicks, fades, clipping, severe masking at
     conservative musical strength -> render representative excerpt -> Critic Gate.
  3. Round 2 (Musical Balance & Rollback Guard): if Round 1 caused any regression
     (over-thinning, over-compression, harshness, hot true peak, phase drop, or
     listener critic flags), automatically dial back or revert the offending
     category before applying gentle musical polish (vocal rides, light dynamics,
     subtle mixer trims) -> render & Critic Gate.
  4. Round 3 (Final Measured Check): verify True Peak <= -1.0 dBTP,
     intact dynamics/warmth, stereo/mono translation, and audible improvement
     over Before. Gently protect Master headroom if needed and save snapshot.
"""
from __future__ import annotations

import math
import re
import threading
import time
from typing import Any, Callable


_APPLY_ITERATIVE_LOCK = threading.Lock()


# Genre-aware dynamic floors (minimum healthy crest factor in dB before flagging
# over-compression) and warmth protection tolerances.
GENRE_PROFILES: dict[str, dict[str, float]] = {
    "indie_folk": {"min_crest_db": 8.5, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.1, "target_tp_dbtp": -1.0},
    "acoustic":   {"min_crest_db": 9.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.0, "target_tp_dbtp": -1.0},
    "folk":       {"min_crest_db": 9.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.0, "target_tp_dbtp": -1.0},
    "indie":      {"min_crest_db": 8.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.3, "target_tp_dbtp": -1.0},
    "jazz":       {"min_crest_db": 10.0, "max_crest_drop_db": 2.0, "max_lowmid_drop_db": 2.0, "target_tp_dbtp": -1.0},
    "rock":       {"min_crest_db": 7.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.5, "target_tp_dbtp": -1.0},
    "pop":        {"min_crest_db": 6.5, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.5, "target_tp_dbtp": -1.0},
    "hiphop":     {"min_crest_db": 6.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.2, "target_tp_dbtp": -1.0},
    "rnb":        {"min_crest_db": 6.8, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.2, "target_tp_dbtp": -1.0},
    "house":      {"min_crest_db": 5.5, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.6, "target_tp_dbtp": -1.0},
    "techno":     {"min_crest_db": 5.2, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.8, "target_tp_dbtp": -1.0},
    "trance":     {"min_crest_db": 5.5, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.6, "target_tp_dbtp": -1.0},
    "edm":        {"min_crest_db": 5.5, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.8, "target_tp_dbtp": -1.0},
    "country":    {"min_crest_db": 8.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.2, "target_tp_dbtp": -1.0},
    "default":    {"min_crest_db": 7.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.4, "target_tp_dbtp": -1.0},
}

_BAND_RANGES: tuple[tuple[str, float, float], ...] = (
    ("sub", 20.0, 60.0),
    ("low", 60.0, 180.0),
    ("low_mid", 180.0, 500.0),
    ("mid", 500.0, 2000.0),
    ("presence", 2000.0, 6000.0),
    ("air", 6000.0, 16000.0),
)


def resolve_genre_profile(genre: str | None) -> tuple[str, dict[str, float]]:
    raw = str(genre or "").strip().lower()
    g_us = raw.replace("&", "").replace("-", "_").replace(" ", "_")
    g_us = re.sub(r"_+", "_", g_us).strip("_")
    g_compact = g_us.replace("_", "")
    for key in GENRE_PROFILES:
        if key == "default":
            continue
        if key == g_us or key.replace("_", "") == g_compact:
            return key, dict(GENRE_PROFILES[key])
    for key in sorted((k for k in GENRE_PROFILES if k != "default"), key=len, reverse=True):
        if key in g_us or key.replace("_", "") in g_compact:
            return key, dict(GENRE_PROFILES[key])
    return "default", dict(GENRE_PROFILES["default"])


def detect_genre_from_metrics(
    metrics: dict[str, Any],
    track_names: list[str] | None = None,
) -> tuple[str, str]:
    """Infer a genre profile from baseline audio metrics & track names when user picks Auto-detect."""
    names_blob = " ".join(str(n or "").lower() for n in (track_names or ()))
    crest = metrics.get("crest_factor_db")
    crest_f = float(crest) if isinstance(crest, (int, float)) and math.isfinite(float(crest)) else 9.0
    bands = band_energies_6(metrics)
    sub_vs_mid = (bands.get("sub", -30.0) - bands.get("mid", -20.0)) if bands else -6.0

    # Track-name instrumentation clues + acoustic/dynamic signature
    if any(k in names_blob for k in ("808", "trap", "hihat", "hi-hat", "rap", "breakbeat")) and sub_vs_mid > -4.0:
        return "hiphop", "heavy sub energy + beat-driven track names"
    if any(k in names_blob for k in ("supersaw", "sub bass", "drop", "trance", "techno", "house", "dubstep", "arp")):
        return "edm", "electronic synth/club instrumentation"
    if any(k in names_blob for k in ("fiddle", "banjo", "pedal steel", "steel guitar", "country")):
        return "country", "country instrumentation"
    if any(k in names_blob for k in ("upright bass", "sax", "horn", "brass", "rhodes", "jazz")) and crest_f >= 10.5:
        return "jazz", "wide natural dynamics + jazz/acoustic horns"
    if any(k in names_blob for k in ("acoustic", "violin", "cello", "harmonium", "felt piano", "mandolin")) and crest_f >= 9.0:
        return "folk", "open dynamics + acoustic/chamber instrumentation"

    # Pure audio-based fallback when track names are generic (e.g. Audio 1, Audio 2)
    if crest_f >= 11.0 and sub_vs_mid < -5.0:
        return "acoustic", f"wide natural dynamics (crest {crest_f:.1f} dB)"
    if sub_vs_mid > -1.5 and crest_f <= 7.2:
        return "edm", f"dense sub-bass + tight club dynamics (crest {crest_f:.1f} dB)"
    if sub_vs_mid > -2.5 and crest_f <= 8.2:
        return "hiphop", f"strong low-end weight + modern punch (crest {crest_f:.1f} dB)"
    if crest_f >= 8.5:
        return "indie", f"organic band dynamics (crest {crest_f:.1f} dB)"
    return "pop", f"balanced modern dynamics (crest {crest_f:.1f} dB)"


def pick_smart_excerpt_window(engine: Any, default_len: float = 20.0) -> tuple[float, float]:
    """Pick a representative excerpt window: active loop (>=8s), offset playhead, or 20s body around 35%."""
    from hypnomix.app import dawreview as DR
    try:
        sinfo = DR._tool(engine, "session_get_info") or {}
        if not isinstance(sinfo, dict):
            sinfo = {}
        sr = int(sinfo.get("sampleRate") or 48000)
        if sr <= 0:
            sr = 48000

        def _fnum(v: Any) -> float | None:
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                return float(v)
            return None

        # 1. Active loop range >= 8s -> [loopStart, min(loopEnd, loopStart + 25.0)]
        loop_obj = sinfo.get("loop") if isinstance(sinfo.get("loop"), dict) else {}
        loop_enabled = sinfo.get("loopEnabled") if "loopEnabled" in sinfo else loop_obj.get("enabled")
        ls = _fnum(sinfo.get("loopStart"))
        le = _fnum(sinfo.get("loopEnd"))
        if ls is None or le is None:
            ls_samp = _fnum(sinfo.get("loopStartSample") or loop_obj.get("startSample"))
            le_samp = _fnum(sinfo.get("loopEndSample") or loop_obj.get("endSample"))
            if ls_samp is not None and le_samp is not None:
                ls, le = ls_samp / float(sr), le_samp / float(sr)
        if (ls is None or le is None) and loop_obj:
            ls = _fnum(loop_obj.get("startSec") if "startSec" in loop_obj else loop_obj.get("start"))
            le = _fnum(loop_obj.get("endSec") if "endSec" in loop_obj else loop_obj.get("end"))

        markers_raw: list[dict[str, Any]] | None = None
        if (ls is None or le is None) and loop_enabled is not False:
            try:
                ml = DR._tool(engine, "markers_list")
                if isinstance(ml, dict):
                    markers_raw = [m for m in (ml.get("markers") or []) if isinstance(m, dict)]
                elif isinstance(ml, list):
                    markers_raw = [m for m in ml if isinstance(m, dict)]
            except Exception:
                markers_raw = []
            for mk in markers_raw or ():
                if mk.get("isAutoLoop") or "IsAutoLoop" in str(mk.get("flags") or ""):
                    ms = _fnum(mk.get("startSample"))
                    me = _fnum(mk.get("endSample"))
                    if ms is not None and me is not None:
                        ls, le = ms / float(sr), me / float(sr)
                        break

        if loop_enabled is not False and ls is not None and le is not None and ls >= 0.0 and (le - ls) >= 8.0:
            return round(ls, 2), round(min(le, ls + 25.0), 2)

        # 2. Session duration (from session_get_info or markers_list)
        sess_start = 0.0
        dur_s = _fnum(
            sinfo.get("duration_sec")
            or sinfo.get("durationSec")
            or sinfo.get("sessionDurationSec")
            or sinfo.get("duration")
        )
        if dur_s is None:
            es = _fnum(sinfo.get("endSample") or sinfo.get("sessionEndSample") or sinfo.get("lengthSamples"))
            ss = _fnum(sinfo.get("startSample") or sinfo.get("sessionStartSample")) or 0.0
            if es is not None and es > ss:
                sess_start = max(0.0, ss / float(sr))
                dur_s = (es - ss) / float(sr)
        if dur_s is None:
            if markers_raw is None:
                try:
                    ml = DR._tool(engine, "markers_list")
                    if isinstance(ml, dict):
                        markers_raw = [m for m in (ml.get("markers") or []) if isinstance(m, dict)]
                    elif isinstance(ml, list):
                        markers_raw = [m for m in ml if isinstance(m, dict)]
                except Exception:
                    markers_raw = []
            for mk in markers_raw or ():
                if mk.get("isSessionRange") or "IsSessionRange" in str(mk.get("flags") or "") or str(mk.get("name") or "").lower() == "session":
                    ms = _fnum(mk.get("startSample")) or 0.0
                    me = _fnum(mk.get("endSample"))
                    if me is not None and me > ms:
                        sess_start = max(0.0, ms / float(sr))
                        dur_s = (me - ms) / float(sr)
                        break

        tr = sinfo.get("transport") or {}
        pos_s = float(tr.get("sample") or 0) / float(sr)
        if pos_s >= 10.0 and (dur_s is None or pos_s < sess_start + dur_s):
            # Playhead is already positioned inside the song (e.g., Bar 1113 on offset sessions)
            return round(pos_s, 2), round(pos_s + float(default_len), 2)

        if dur_s is not None and dur_s > 0.0:
            if dur_s < 25.0:
                win_len = min(dur_s, float(default_len))
                return round(sess_start, 2), round(sess_start + win_len, 2)
            win_len = 20.0 if default_len == 20.0 else float(default_len)
            target_s = sess_start + 0.35 * dur_s
            if target_s + win_len > sess_start + dur_s:
                target_s = max(sess_start, sess_start + dur_s - win_len)
            if sess_start == 0.0 and dur_s >= 35.0 and target_s < 15.0:
                target_s = min(15.0, dur_s - win_len)
            return round(target_s, 2), round(min(sess_start + dur_s, target_s + win_len), 2)
    except Exception:
        pass
    return 0.0, float(default_len)


def _unwrap_metrics(payload: Any) -> tuple[dict[str, Any], bool]:
    if not isinstance(payload, dict):
        return {}, False
    if payload.get("ok") is False or payload.get("error"):
        return {}, False
    m = payload.get("metrics") if isinstance(payload.get("metrics"), dict) else payload
    if not isinstance(m, dict):
        return {}, False
    return m, True


def band_energies_6(metrics: dict[str, Any]) -> dict[str, float]:
    """Collapse a ``render_and_measure`` spectrum (32-band list or 6-band dict) into 6 mixing bands (dB)."""
    m, ok = _unwrap_metrics(metrics)
    if not ok:
        return {}
    spec = m.get("spectral_balance") or m.get("spectrum") or m.get("spectral_bands")
    if isinstance(spec, dict) and spec:
        aliases = {
            "sub": "sub",
            "low": "low",
            "low_mid": "low_mid",
            "low-mid": "low_mid",
            "lowmid": "low_mid",
            "mid": "mid",
            "presence": "presence",
            "high_mid": "presence",
            "air": "air",
            "high": "air",
        }
        out: dict[str, float] = {}
        for k, v in spec.items():
            canon = aliases.get(str(k or "").strip().lower())
            if canon and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                out[canon] = round(float(v), 2)
        return out
    if not isinstance(spec, list) or not spec:
        return {}
    buckets: dict[str, list[float]] = {name: [] for name, _, _ in _BAND_RANGES}
    for row in spec:
        if not isinstance(row, dict):
            continue
        hz = row.get("center_hz") or row.get("hz") or row.get("freq_hz")
        db = row.get("db") if row.get("db") is not None else row.get("level_db")
        if hz is None or db is None:
            continue
        try:
            hz_f = float(hz)
            db_f = float(db)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(hz_f) and math.isfinite(db_f)):
            continue
        for name, lo, hi in _BAND_RANGES:
            if lo <= hz_f < hi:
                buckets[name].append(db_f)
                break
    return {
        name: round(sum(vals) / len(vals), 2)
        for name, vals in buckets.items()
        if vals
    }


def finding_category(finding: dict[str, Any]) -> str:
    """Return canonical fix category for rollback/dial-back grouping."""
    ed = finding.get("edit") if isinstance(finding.get("edit"), dict) else {}
    fx = finding.get("fix") if isinstance(finding.get("fix"), dict) else {}
    action = str(fx.get("action") or ed.get("op") or "").lower()
    tool = str(finding.get("tool") or "").lower()
    if tool in ("tune", "align") or action in ("tune", "timing"):
        return "tune_align"
    if action in ("fade", "dip"):
        return "cleanup"
    if action in ("cut", "masking") and (fx.get("hz") is not None or isinstance(finding.get("eq"), dict)):
        return "eq"
    if action in ("ace-comp", "comp", "compress"):
        return "dynamics"
    if action == "vocallevel" or "vocal" in tool:
        return "vocal_ride"
    if action == "mixer":
        return "mixer"
    return action or "other"


def classify_finding_tier(finding: dict[str, Any]) -> str:
    """Classify a finding into Round 1 ('technical'), Round 2 ('musical'), or 'manual'."""
    cat = finding_category(finding)
    if cat == "tune_align":
        return "manual"
    if cat in ("cleanup", "eq"):
        return "technical"
    return "musical"


_CLAUSE_SPLIT_RE = re.compile(
    r"[.;!?\n\u2014\u2013,-]+|\b(?:but|though|however|yet|while|and)\b",
    re.I,
)
_NEGATION_RE = re.compile(
    r"\b(?:not|no|no longer|never|without|zero|free of|free from|isn't|isnt|aren't|arent|"
    r"wasn't|wasnt|weren't|werent|don't|dont|doesn't|doesnt|didn't|didnt|neither|nor|"
    r"hardly|barely|cleared|removed|fixed|eliminated|resolved)\b",
    re.I,
)


_LISTENER_FAIL_RE = re.compile(
    r"^\s*(?:listen(?:er|ing)(?:\s+critic)?\s+)?(?:unavailable|error|timed?\s*out|timeout|quota|failed|failure|rate[- ]limit|could not|couldn't|no response)\b"
    r"|\b(?:listener|listening)\s+(?:unavailable|failed|error)\b"
    r"|\bapi\s+error\b|\bquota\s+(?:exceeded|exhausted)\b",
    re.I,
)


def normalize_listener_result(res: Any) -> tuple[str, bool]:
    """Return (notes, heard). Accepts {"ok": bool, "notes": str}, a plain string, or None.

    A listener only counts as having heard the render when it reported success and
    returned some notes; error/timeout/quota text never counts.
    """
    if res is None:
        return "", False
    if isinstance(res, dict):
        notes = str(res.get("notes") or "").strip()
        ok = bool(res.get("ok")) and bool(notes)
        if ok and _LISTENER_FAIL_RE.search(notes):
            ok = False
        return (notes if ok else ""), ok
    notes = str(res).strip()
    if not notes or _LISTENER_FAIL_RE.search(notes):
        return "", False
    return notes, True


def _ledger_lock(srv: Any, d: Any):
    """The same lock the rest of the review code takes for ledger/decision writes."""
    from contextlib import ExitStack
    from hypnomix.core import atomic
    stack = ExitStack()
    lk = getattr(srv, "DEC_LOCK", None)
    if lk is not None:
        stack.enter_context(lk)
    stack.enter_context(atomic.decisions_lock(d))
    return stack


def _read_fader_db(info: Any) -> float | None:
    """Master fader dB from track info, or None when it isn't there (never guess 0 dB)."""
    fader = info.get("fader") if isinstance(info, dict) else None
    v = fader.get("db") if isinstance(fader, dict) else None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
        return float(v)
    return None


def _short_reason(exc: Any) -> str:
    t = " ".join(str(exc).split())
    return (t[:120].rstrip() + "...") if len(t) > 120 else (t or "the render did not finish")


def _undo_master_trim(engine: Any, master_id: str, delta_db: float) -> bool:
    """Undo a master trim relative to the fader's current level; skip if it can't be read."""
    try:
        from hypnomix.app import dawreview as DR
        info = DR._tool(engine, "track_get_info", {"id": str(master_id)}) or {}
        cur = _read_fader_db(info)
        if cur is None:
            return False
        DR._tool(engine, "track_set_fader_db", {"id": str(master_id), "db": round(cur - float(delta_db), 2)})
        return True
    except Exception:
        return False


def parse_listener_flags(listener_notes: str | None) -> list[str]:
    """Extract actionable mix-critic flags from plain-English listening agent notes."""
    txt = str(listener_notes or "").lower()
    if not txt.strip():
        return []
    flags: list[str] = []
    checks = (
        ("over_thinned", ("too thin", "thinning", "lost warmth", "lacks warmth", "hollow", "scooped", "over-cut")),
        ("over_compressed", ("over-compressed", "overcompressed", "squashed", "pumping", "lifeless", "crushed dynamics", "too compressed")),
        ("harsh_presence", ("harsh", "brittle", "piercing", "sibilant", "too bright", "fatiguing")),
        ("vocal_buried", ("vocal buried", "vocals too quiet", "lost the vocal", "vocals sit too low", "hard to hear the vocal")),
        ("muddy_lowmid", ("muddy", "boxy", "boomy", "buildup in the low", "mud buildup")),
        ("over_processed", ("over-processed", "overprocessed", "unnatural", "artificial", "lost the vibe", "fought the mix")),
    )
    for flag, phrases in checks:
        matched_positive = False
        for p in phrases:
            pat = re.compile(r"(?<!\w)" + re.escape(p) + r"(?!\w)")
            for m in pat.finditer(txt):
                win_start = max(0, m.start() - 64)
                rel_start = m.start() - win_start
                window = txt[win_start : m.end()]
                clause_offset = 0
                for sp in _CLAUSE_SPLIT_RE.finditer(window):
                    if sp.start() < rel_start:
                        clause_offset = sp.end() if sp.end() <= rel_start else rel_start
                local_clause = txt[win_start + clause_offset : m.start()]
                # A negation only cancels a flag when it sits within ~6 words before it (the clause split bounds the reach).
                near = " ".join(local_clause.split()[-6:])
                if not _NEGATION_RE.search(near):
                    matched_positive = True
                    break
            if matched_positive:
                break
        if matched_positive:
            flags.append(flag)
    return flags


_parse_listener_flags = parse_listener_flags


def evaluate_round_metrics(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    genre: str | None = None,
    listener_notes: str | None = None,
) -> dict[str, Any]:
    """Multi-axis critic evaluating whether a review pass improved the mix safely.

    Checks True Peak headroom, dynamic range (Crest Factor) preservation,
    low/low-mid warmth preservation, upper-mid harshness, stereo/mono phase
    compatibility, and any natural-language listener critic flags.
    """
    genre_key, prof = resolve_genre_profile(genre)
    before_m, before_ok = _unwrap_metrics(before)
    after_m, after_ok = _unwrap_metrics(after)

    def _f(d: dict[str, Any], *keys: str, default: float | None = None) -> float | None:
        for k in keys:
            v = d.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                return float(v)
        return default

    tp_b = _f(before_m, "true_peak_dbtp", "true_peak")
    tp_a = _f(after_m, "true_peak_dbtp", "true_peak")
    crest_b = _f(before_m, "crest_factor_db", "crest_db")
    crest_a = _f(after_m, "crest_factor_db", "crest_db")
    corr_b = _f(before_m, "stereo_correlation", "phase_correlation")
    corr_a = _f(after_m, "stereo_correlation", "phase_correlation")
    lufs_b = _f(before_m, "integrated_lufs", "lufs")
    lufs_a = _f(after_m, "integrated_lufs", "lufs")
    clicks_b = _f(before_m, "click_count", "clicks")
    clicks_a = _f(after_m, "click_count", "clicks")
    listener_notes, used_listener = normalize_listener_result(listener_notes)

    bands_b = band_energies_6(before_m)
    bands_a = band_energies_6(after_m)

    if not after_ok or (before and not before_ok) or lufs_a is None or tp_a is None:
        return {
            "verdict": "unmeasured",
            "release_ready": False,
            "measured_pass": False,
            "score": 0.0,
            "issue": "could_not_measure",
            "genre": genre_key,
            "used_listener": used_listener,
            "scorecard": [],
            "regressions": [{
                "code": "could_not_measure",
                "detail": "Could not measure audio metrics (missing LUFS or true peak)",
                "severity": "high",
            }],
            "improvements": [],
            "dial_back_categories": [],
            "bands_before": bands_b,
            "bands_after": bands_a,
        }

    regressions: list[dict[str, Any]] = []
    improvements: list[str] = []
    dial_back_categories: list[str] = []

    score = 84.0

    # 1. True Peak headroom check (flag if > -0.8 dBTP AND worsened vs before, or no before)
    if tp_a > -0.8 and (tp_b is None or tp_a > tp_b):
        regressions.append({
            "code": "true_peak_hot",
            "detail": f"True peak is hot at {tp_a:+.2f} dBTP (target <= {prof['target_tp_dbtp']:+.1f} dBTP)",
            "severity": "high",
        })
        dial_back_categories.extend(["mixer", "dynamics"])
        score -= 22.0
    elif tp_b is not None and tp_b > -1.0 and tp_a <= -1.0:
        improvements.append(f"True peak tamed from {tp_b:+.2f} to {tp_a:+.2f} dBTP")
        score += 6.0

    # 2. Dynamic range / over-compression check (preserves artist feel)
    if crest_b is not None and crest_a is not None:
        crest_drop = crest_b - crest_a
        if crest_drop > 2.5 or crest_drop > prof["max_crest_drop_db"] or (crest_a < prof["min_crest_db"] and crest_drop > 1.2):
            regressions.append({
                "code": "over_compressed",
                "detail": f"Dynamics compressed too hard (crest {crest_b:.1f} -> {crest_a:.1f} dB, drop {crest_drop:.1f} dB)",
                "severity": "high",
            })
            dial_back_categories.append("dynamics")
            score -= 18.0
        elif abs(crest_drop) <= 1.8:
            improvements.append(f"Natural dynamics preserved (crest {crest_a:.1f} dB)")
            score += 3.0

    # 3. Spectral warmth, harshness & relative per-band shift (> 3.5 dB)
    if bands_b and bands_a:
        shifted_bands = [
            (bname, bands_a[bname] - bands_b[bname])
            for bname in bands_b
            if bname in bands_a and abs(bands_a[bname] - bands_b[bname]) > 3.5
        ]
        if shifted_bands:
            worst_band, worst_delta = max(shifted_bands, key=lambda x: abs(x[1]))
            regressions.append({
                "code": "spectral_shift",
                "detail": f"Spectral balance '{worst_band}' shifted {worst_delta:+.1f} dB (> 3.5 dB limit)",
                "severity": "high" if abs(worst_delta) > 4.5 else "medium",
            })
            dial_back_categories.append("eq")
            score -= 14.0

    if bands_b and bands_a and "mid" in bands_b and "mid" in bands_a:
        low_warm_b = ((bands_b.get("low", bands_b["mid"]) + bands_b.get("low_mid", bands_b["mid"])) / 2.0) - bands_b["mid"]
        low_warm_a = ((bands_a.get("low", bands_a["mid"]) + bands_a.get("low_mid", bands_a["mid"])) / 2.0) - bands_a["mid"]
        warmth_drop = low_warm_b - low_warm_a
        if warmth_drop > prof["max_lowmid_drop_db"]:
            regressions.append({
                "code": "over_thinned",
                "detail": f"Low/low-mid warmth thinned by {warmth_drop:.1f} dB relative to mids",
                "severity": "high",
            })
            dial_back_categories.append("eq")
            score -= 16.0

        pres_b = bands_b.get("presence", bands_b["mid"]) - bands_b["mid"]
        pres_a = bands_a.get("presence", bands_a["mid"]) - bands_a["mid"]
        pres_jump = pres_a - pres_b
        if pres_jump > 2.2:
            regressions.append({
                "code": "harsh_presence",
                "detail": f"Upper-mid presence jumped {pres_jump:+.1f} dB relative to mids",
                "severity": "medium",
            })
            dial_back_categories.extend(["eq", "mixer"])
            score -= 12.0

    # 4. Stereo / mono phase check
    if corr_a is not None:
        if corr_a < 0.15 or (corr_b is not None and (corr_b - corr_a) > 0.15):
            regressions.append({
                "code": "phase_risk",
                "detail": f"Stereo correlation dropped to {corr_a:+.2f} (mono compatibility risk)",
                "severity": "medium",
            })
            dial_back_categories.append("eq")
            score -= 12.0
        elif corr_a >= 0.45:
            improvements.append(f"Solid mono/stereo translation (correlation {corr_a:+.2f})")
            score += 2.0

    # 5. Loudness sanity (never accidentally collapse overall level by > 4 dB)
    if lufs_b is not None and lufs_a is not None:
        lufs_drop = lufs_b - lufs_a
        if lufs_drop > 4.0:
            regressions.append({
                "code": "level_collapse",
                "detail": f"Mix loudness dropped {lufs_drop:.1f} LU ({lufs_b:.1f} -> {lufs_a:.1f} LUFS)",
                "severity": "medium",
            })
            dial_back_categories.extend(["mixer", "eq"])
            score -= 10.0

    # 5b. Per-channel click / pop regression gate
    # Allow normal count jitter: a regression needs a real margin over "before".
    _click_margin = max(2.0, 0.10 * float(clicks_b or 0))
    if clicks_a is not None and ((clicks_b is not None and clicks_a > clicks_b + _click_margin) or (clicks_b is None and clicks_a > _click_margin)):
        regressions.append({
            "code": "clicks_introduced",
            "detail": f"Click/pop count increased ({int(clicks_b or 0)} -> {int(clicks_a)})",
            "severity": "high",
        })
        dial_back_categories.extend(["cleanup", "dynamics", "eq"])
        score -= 20.0
    elif clicks_a is not None and clicks_a == 0 and clicks_b is not None and clicks_b > 0:
        improvements.append(f"Clicks resolved ({int(clicks_b)} -> 0)")
        score += 4.0

    # 6. Multimodal listening agent flags (when configured)
    for flag in parse_listener_flags(listener_notes):
        if flag == "over_thinned":
            regressions.append({"code": flag, "detail": "Listening critic flagged thinness / lost warmth", "severity": "high"})
            dial_back_categories.append("eq")
            score -= 14.0
        elif flag == "over_compressed":
            regressions.append({"code": flag, "detail": "Listening critic flagged over-compression / squashed feel", "severity": "high"})
            dial_back_categories.append("dynamics")
            score -= 14.0
        elif flag == "harsh_presence":
            regressions.append({"code": flag, "detail": "Listening critic flagged harshness / brightness", "severity": "medium"})
            dial_back_categories.extend(["eq", "mixer"])
            score -= 10.0
        elif flag == "vocal_buried":
            regressions.append({"code": flag, "detail": "Listening critic flagged buried vocals", "severity": "medium"})
            dial_back_categories.append("vocal_ride")
            score -= 10.0
        elif flag == "muddy_lowmid":
            regressions.append({"code": flag, "detail": "Listening critic flagged muddy / boxy low-mid buildup", "severity": "medium"})
            dial_back_categories.extend(["eq", "mixer"])
            score -= 10.0
        elif flag == "over_processed":
            regressions.append({"code": flag, "detail": "Listening critic flagged over-processing vs artist vibe", "severity": "high"})
            dial_back_categories.extend(["eq", "dynamics"])
            score -= 16.0

    dial_back_categories = list(dict.fromkeys(dial_back_categories))
    score = max(0.0, min(100.0, round(score, 1)))
    has_high = any(r.get("severity") == "high" for r in regressions)
    if has_high:
        verdict = "regression"
    elif regressions:
        verdict = "needs_refinement"
    else:
        verdict = "release_ready"

    reg_codes = {r.get("code") for r in regressions}
    scorecard = [
        {
            "label": "Loudness",
            "before": f"{lufs_b:.1f} LUFS" if lufs_b is not None else "n/a",
            "after": f"{lufs_a:.1f} LUFS" if lufs_a is not None else "n/a",
            "ok": "level_collapse" not in reg_codes,
        },
        {
            "label": "True Peak",
            "before": f"{tp_b:+.1f} dBTP" if tp_b is not None else "n/a",
            "after": f"{tp_a:+.1f} dBTP" if tp_a is not None else "n/a",
            "ok": "true_peak_hot" not in reg_codes,
        },
        {
            "label": "Dynamics",
            "before": f"{crest_b:.1f} dB" if crest_b is not None else "n/a",
            "after": f"{crest_a:.1f} dB" if crest_a is not None else "n/a",
            "ok": (None if (crest_b is None or crest_a is None) else "over_compressed" not in reg_codes),
        },
        {
            "label": "Stereo Phase",
            "before": f"{corr_b:+.2f}" if corr_b is not None else "n/a",
            "after": f"{corr_a:+.2f}" if corr_a is not None else "n/a",
            "ok": (None if (corr_b is None or corr_a is None) else "phase_risk" not in reg_codes),
        },
        {
            "label": "Tonal Balance",
            "before": f"{bands_b['low_mid']:.0f} dB LM" if (bands_b and "low_mid" in bands_b) else "n/a",
            "after": (
                f"{bands_a['low_mid']:.0f} dB LM"
                if (bands_a and "low_mid" in bands_a)
                else ("n/a" if not ({"spectral_shift", "over_thinned", "harsh_presence"} & reg_codes) else "shifted")
            ),
            "ok": (
                False if ({"spectral_shift", "over_thinned", "harsh_presence"} & reg_codes)
                else (True if (bands_a and "low_mid" in bands_a) else None)
            ),
        },
        {
            "label": "Clicks",
            "before": str(int(clicks_b)) if clicks_b is not None else "n/a",
            "after": str(int(clicks_a)) if clicks_a is not None else "n/a",
            "ok": (None if clicks_a is None else "clicks_introduced" not in reg_codes),
        },
    ]

    return {
        "verdict": verdict,
        "release_ready": verdict == "release_ready" and used_listener,
        "measured_pass": verdict == "release_ready",
        "score": score,
        "genre": genre_key,
        "used_listener": used_listener,
        "scorecard": scorecard,
        "regressions": regressions,
        "improvements": improvements,
        "dial_back_categories": dial_back_categories,
        "bands_before": bands_b,
        "bands_after": bands_a,
    }


def _compact_metrics(m: dict[str, Any]) -> dict[str, Any]:
    raw, ok = _unwrap_metrics(m)
    src = raw if ok else (m if isinstance(m, dict) else {})
    out = {}
    for k in (
        "integrated_lufs", "short_term_max_lufs", "true_peak_dbtp",
        "sample_peak_dbfs", "crest_factor_db", "stereo_correlation",
        "dc_offset_dbfs", "click_count", "duration_sec",
    ):
        if k in src and src[k] is not None:
            if k == "click_count":
                out[k] = int(src[k])
            else:
                out[k] = round(float(src[k]), 2) if isinstance(src[k], (int, float)) else src[k]
    bands = band_energies_6(src)
    if bands:
        out["bands_db"] = bands
    return out


def _default_measure(engine: Any, start_sec: float, end_sec: float) -> dict[str, Any]:
    from hypnomix.app import daw_measure_render as DMR
    code, res = DMR.render_and_measure(
        {"start_sec": start_sec, "end_sec": end_sec},
        engine=engine,
    )
    if code != 200 or not isinstance(res, dict) or res.get("error") or res.get("ok") is False:
        raise RuntimeError(str((res or {}).get("error") or f"render_and_measure failed ({code})"))
    return res.get("metrics") if isinstance(res.get("metrics"), dict) else res


def apply_all_iterative(
    srv: Any,
    body: dict[str, Any],
    *,
    measure_fn: Callable[[Any, float, float], dict[str, Any]] | None = None,
    listener_fn: Callable[[dict[str, Any], int], str | None] | None = None,
) -> dict[str, Any]:
    """Apply the approved fixes to the open HypnoDAW session in measured rounds.

    Applies fixes in safe tiers (Round 1 technical -> Listen/Measure -> Round 2
    rollback guard + gentle musical polish -> Listen/Measure -> Round 3
    release-ready verification & headroom protection), preserving the artist's
    mix intent and guaranteeing an undoable before/after snapshot.
    """
    if not _APPLY_ITERATIVE_LOCK.acquire(blocking=False):
        return {
            "ok": False,
            "already_running": True,
            "error": "A review apply pass is already running",
        }
    try:
        return _apply_all_iterative_locked(
            srv, body, measure_fn=measure_fn, listener_fn=listener_fn
        )
    finally:
        _APPLY_ITERATIVE_LOCK.release()


def _apply_all_iterative_locked(
    srv: Any,
    body: dict[str, Any],
    *,
    measure_fn: Callable[[Any, float, float], dict[str, Any]] | None = None,
    listener_fn: Callable[[dict[str, Any], int], str | None] | None = None,
) -> dict[str, Any]:
    from hypnomix.app import dawreview as DR
    from hypnomix.workflow import review as R

    t_start = time.time()
    d = DR._resolve_scan_dir(srv, body)
    engine = DR._engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")
    DR.ensure_pristine(srv, d)             # the original for A | B, before the rounds change (and save) anything

    max_rounds_raw = body.get("max_rounds")
    if max_rounds_raw is None:
        try:
            from hypnomix.app import dawintake as _IN
            intake_pref = _IN.prefs_for(d) or {}
            max_rounds_raw = intake_pref.get("critic_rounds")
        except Exception:
            max_rounds_raw = None
    max_rounds = max(1, min(4, int(max_rounds_raw or 3)))
    preserve_vibe = bool(body.get("preserve_vibe", True))
    start_sec = float(body.get("start_sec") or 0.0)
    end_sec = float(body.get("end_sec") or 0.0)
    if end_sec <= start_sec:
        if start_sec > 0.0:
            end_sec = start_sec + 20.0
        else:
            start_sec, end_sec = pick_smart_excerpt_window(engine, default_len=20.0)

    genre = str(body.get("genre") or "").strip()
    if not genre:
        try:
            from hypnomix.app import dawintake as _IN
            intake = _IN.prefs_for(d) or {}
            genre = str(intake.get("genre") or intake.get("style") or "")
        except Exception:
            genre = ""

    data, dec, _ = R.load(d)
    by_id = {x["id"]: x for x in data.get("findings") or []}
    ids_in = body.get("ids")
    if isinstance(ids_in, list) and ids_in:
        candidate_ids = [str(i) for i in dict.fromkeys(ids_in) if str(i) in by_id]
    else:
        live_now = DR.load_live_applied(d)
        candidate_ids = [
            f["id"]
            for f in (data.get("findings") or [])
            if f["id"] not in live_now
            and (
                (dec.get(f["id"], {}).get("decision") == "approve")
                or (f["id"] not in dec and f.get("applies") not in ("info", "answer"))
            )
            and classify_finding_tier(f) != "manual"
        ]

    if not candidate_ids:
        return {
            "ok": True,
            "dir": str(d),
            "release_ready": True,
            "rounds": [],
            "applied": [],
            "applied_ids": [],
            "dialed_back_ids": [],
            "reverted_ids": [],
            "summary": "No open automatic fixes to apply (pitch/timing fixes stay manual in Tune & Align).",
        }

    # 0. Pre-flight safety snapshot (abort before mutating tracks if it fails)
    try:
        snap_res = DR._tool(engine, "session_quick_snapshot", {"switchToSnapshot": False})
    except Exception as exc:
        return {
            "ok": False,
            "dir": str(d),
            "error": f"Pre-flight safety snapshot failed: {exc}",
        }
    if isinstance(snap_res, dict) and (snap_res.get("ok") is False or snap_res.get("error")):
        return {
            "ok": False,
            "dir": str(d),
            "error": f"Pre-flight safety snapshot failed: {snap_res.get('error') or 'snapshot failed'}",
        }

    # Undo any previous master trim from the fix ledger so reruns never stack trims.
    # The entry leaves the ledger only once the undo worked; it is kept so an abort can put it back.
    prev_trim_restore: dict[str, Any] | None = None
    try:
        with _ledger_lock(srv, d):
            prev_live = DR.load_live_applied(d)
            prev_trim = prev_live.get("__master_trim__") if isinstance(prev_live, dict) else None
            if isinstance(prev_trim, dict):
                prev_id = prev_trim.get("master_id")
                prev_delta = prev_trim.get("master_trim_delta_db")
                undone_prev = False
                if prev_id is not None and isinstance(prev_delta, (int, float)):
                    undone_prev = _undo_master_trim(engine, str(prev_id), float(prev_delta))
                    if undone_prev:
                        prev_trim_restore = {"entry": dict(prev_trim), "id": str(prev_id), "delta": float(prev_delta)}
                elif prev_trim.get("undo_ops"):
                    # Old-format entry (absolute undo steps): replay it the way Undo does.
                    try:
                        DR._exec_undo_ops(engine, prev_trim.get("undo_ops"), prev_live, exclude_fid="__master_trim__")
                        undone_prev = True
                    except Exception:
                        undone_prev = False
                if undone_prev:
                    prev_live.pop("__master_trim__", None)
                    DR.save_live_applied(d, prev_live)
    except Exception:
        pass

    def _restore_prev_trim() -> str | None:
        """Put the previous run's master trim back (and in the ledger). Returns a problem text or None."""
        if not prev_trim_restore:
            return None
        mid, delta = prev_trim_restore["id"], prev_trim_restore["delta"]
        try:
            from hypnomix.app import dawreview as _DR
            cur = _read_fader_db(_DR._tool(engine, "track_get_info", {"id": mid}) or {})
            if cur is None:
                return "the earlier master level change could not be put back"
            _DR._tool(engine, "track_set_fader_db", {"id": mid, "db": round(cur + delta, 2)})
            with _ledger_lock(srv, d):
                led = DR.load_live_applied(d)
                if not isinstance(led, dict):
                    led = {}
                led["__master_trim__"] = prev_trim_restore["entry"]
                DR.save_live_applied(d, led)
        except Exception:
            return "the earlier master level change could not be put back"
        return None

    meas = measure_fn or _default_measure
    try:
        before_raw = meas(engine, start_sec, end_sec)
    except Exception as exc:
        problem = _restore_prev_trim()
        msg = f"Couldn't measure your mix before changing anything: {_short_reason(exc)}"
        if problem:
            msg += f" Also, {problem}."
        return {"ok": False, "dir": str(d), "measured_pass": False, "release_ready": False,
                "verdict": "unmeasured", "unmeasured_round": 0, "reverted_ids": [], "rounds": [],
                "error": msg, "summary": msg}
    before_compact = _compact_metrics(before_raw)

    genre_auto_reason = ""
    if not genre:
        try:
            tracks_meta = (DR._tool(engine, "tracks_list", {"includeHidden": False}) or {}).get("tracks") or []
            tnames = [str(t.get("name") or "") for t in tracks_meta]
        except Exception:
            tnames = []
        genre, genre_auto_reason = detect_genre_from_metrics(before_raw, tnames)

    tier1_ids = [fid for fid in candidate_ids if classify_finding_tier(by_id[fid]) == "technical"]
    tier2_ids = [fid for fid in candidate_ids if classify_finding_tier(by_id[fid]) == "musical"]

    rounds_log: list[dict[str, Any]] = []
    all_applied: list[str] = []
    applied_rows_by_id: dict[str, dict[str, Any]] = {}
    dialed_back_ids: list[str] = []
    reverted_ids: list[str] = []
    applied_strengths: dict[str, int] = {}

    def _run_round_apply(fids: list[str], strength_pct: int) -> dict[str, Any]:
        if not fids:
            return {"applied": [], "skipped": [], "errors": []}
        res = DR.apply_live(srv, {"dir": str(d), "ids": fids, "strength": strength_pct})
        for row in res.get("applied") or []:
            fid = row.get("id")
            if fid:
                if fid not in all_applied:
                    all_applied.append(fid)
                applied_rows_by_id[fid] = dict(row)
                applied_strengths[fid] = int(round(float(row.get("strength") or strength_pct)))
        return res

    dial_problems: list[str] = []

    def _took(res: Any, key: str, fid: str) -> bool:
        """Did apply_live ("applied") or undo_live ("undone") report this fix as done?"""
        r = res if isinstance(res, dict) else {}
        bad = {str(e.get("id")) for e in (r.get("errors") or []) if isinstance(e, dict)}
        rows = r.get(key)
        if isinstance(rows, list):
            return fid in {str(x.get("id") if isinstance(x, dict) else x) for x in rows}
        return fid not in bad

    def _note_dial_problem(fid: str, what: str) -> None:
        f = by_id.get(fid) or {}
        text = f"{f.get('title') or f.get('track') or fid}: {what}"
        if text not in dial_problems:
            dial_problems.append(text)

    def _dial_back_categories(cats: list[str], round_idx: int) -> tuple[list[str], list[str]]:
        """Dial back offending categories to 45% strength; if already dialed back, revert them."""
        dialed, reverted = [], []
        cat_set = set(cats)
        affected = [
            fid for fid in list(all_applied)
            if fid in by_id and finding_category(by_id[fid]) in cat_set
        ]
        for fid in affected:
            cur_s = applied_strengths.get(fid, 80)
            if cur_s > 50 and round_idx < max_rounds:
                new_s = max(45, int(round(cur_s * 0.5)))
                res = DR.apply_live(srv, {"dir": str(d), "ids": [fid], "strength": new_s})
                if not _took(res, "applied", fid):   # it didn't take: say so, never count it as dialled back
                    _note_dial_problem(fid, "couldn't turn it down")
                    continue
                applied_strengths[fid] = new_s
                if fid in applied_rows_by_id:
                    applied_rows_by_id[fid]["strength"] = new_s
                dialed.append(fid)
                if fid not in dialed_back_ids:
                    dialed_back_ids.append(fid)
            else:
                res = DR.undo_live(srv, {"dir": str(d), "ids": [fid]})
                if not _took(res, "undone", fid):
                    _note_dial_problem(fid, "couldn't take it back")
                    continue
                if fid in all_applied:
                    all_applied.remove(fid)
                applied_rows_by_id.pop(fid, None)
                applied_strengths.pop(fid, None)
                reverted.append(fid)
                if fid not in reverted_ids:
                    reverted_ids.append(fid)
        return dialed, reverted

    master_trim_state: dict[str, Any] = {"id": None, "delta": 0.0}

    def _post_measure(round_idx: int) -> tuple[dict[str, Any], str, bool]:
        """Render + measure, then ask the listener. Any failure raises (the caller aborts the run)."""
        m = meas(engine, start_sec, end_sec)
        notes, heard = normalize_listener_result(listener_fn(m, round_idx) if listener_fn else None)
        return m, notes, heard

    def _abort_unmeasured(round_idx: int, exc: Any = None) -> dict[str, Any]:
        """The render could not be measured: put the mix back the way this run found it."""
        problems: list[str] = []
        undone_ids: list[str] = list(all_applied)
        if all_applied:
            ids = list(all_applied)
            try:
                res = DR.undo_live(srv, {"dir": str(d), "ids": ids})
                res = res if isinstance(res, dict) else {}
                errs = res.get("errors") or []
                bad = {str(e.get("id")) for e in errs if isinstance(e, dict)}
                if isinstance(res.get("undone"), list):
                    done = {str(i) for i in res["undone"]}
                else:
                    done = {i for i in ids if i not in bad}
                undone_ids = [i for i in ids if i in done]
                left = [i for i in ids if i not in done]
                for i in left:
                    f = by_id.get(i) or {}
                    problems.append(str(f.get("title") or f.get("track") or i))
            except Exception as e:
                undone_ids = []
                problems.append(f"the fixes could not be taken back ({_short_reason(e)})")
        if master_trim_state["id"] and master_trim_state["delta"]:
            if _undo_master_trim(engine, master_trim_state["id"], master_trim_state["delta"]):
                try:
                    with _ledger_lock(srv, d):
                        led = DR.load_live_applied(d)
                        if isinstance(led, dict) and led.pop("__master_trim__", None) is not None:
                            DR.save_live_applied(d, led)
                except Exception:
                    pass
            else:
                problems.append("the master level change")
        prev_problem = _restore_prev_trim()
        if prev_problem:
            problems.append(prev_problem)
        reason = _short_reason(exc) if exc is not None else ""
        msg = "Couldn't measure the new render, so I put your mix back the way it was."
        if problems:
            msg = ("Couldn't measure the new render. I tried to put your mix back the way it was, "
                   "but some changes may remain: " + "; ".join(problems) + ".")
        if reason:
            msg += f" Reason: {reason}"
        return {
            "ok": False,
            "dir": str(d),
            "measured_pass": False,
            "release_ready": False,
            "verdict": "unmeasured",
            "unmeasured_round": round_idx,
            "reverted_ids": undone_ids,
            "rounds": rounds_log,
            "error": msg,
            "summary": msg,
        }

    # ── Round 1: Technical / Surgical Pass (conservative 80% strength) ──
    r1_strength = 80 if preserve_vibe else 95
    r1_ids = tier1_ids if tier1_ids else tier2_ids
    r1_used_tier2 = not bool(tier1_ids)
    r1_res = _run_round_apply(r1_ids, r1_strength)
    try:
        r1_meas, r1_notes, r1_heard = _post_measure(1)
    except Exception as exc:
        return _abort_unmeasured(1, exc)
    r1_eval = evaluate_round_metrics(before_raw, r1_meas, genre=genre, listener_notes=r1_notes)
    if r1_eval["verdict"] == "unmeasured":
        return _abort_unmeasured(1)
    r1_dialed, r1_reverted = [], []
    if not r1_eval["measured_pass"] and r1_eval["dial_back_categories"]:
        r1_dialed, r1_reverted = _dial_back_categories(r1_eval["dial_back_categories"], 1)

    rounds_log.append({
        "round": 1,
        "phase": "Technical & Surgical Foundation",
        "strength_pct": r1_strength,
        "applied_count": len(r1_res.get("applied") or []),
        "metrics": _compact_metrics(r1_meas),
        "verdict": r1_eval["verdict"],
        "score": r1_eval["score"],
        "improvements": r1_eval["improvements"],
        "regressions": r1_eval["regressions"],
        "dialed_back_ids": r1_dialed,
        "reverted_ids": r1_reverted,
        "listener_notes": r1_notes,
                "listener_ok": r1_heard,
    })

    last_meas = r1_meas
    last_eval = r1_eval

    # ── Round 2: Gentle Musical Balance & Refinement ──
    if max_rounds >= 2:
        r2_ids = [] if r1_used_tier2 else tier2_ids
        r2_strength = 75 if preserve_vibe else 90
        r2_res = _run_round_apply(r2_ids, r2_strength) if r2_ids else {"applied": []}
        if r2_ids or r1_dialed or r1_reverted:
            try:
                r2_meas, r2_notes, r2_heard = _post_measure(2)
            except Exception as exc:
                return _abort_unmeasured(2, exc)
            r2_eval = evaluate_round_metrics(before_raw, r2_meas, genre=genre, listener_notes=r2_notes)
            if r2_eval["verdict"] == "unmeasured":
                return _abort_unmeasured(2)
            r2_dialed, r2_reverted = [], []
            if not r2_eval["measured_pass"] and r2_eval["dial_back_categories"]:
                r2_dialed, r2_reverted = _dial_back_categories(r2_eval["dial_back_categories"], 2)
            rounds_log.append({
                "round": 2,
                "phase": "Musical Balance & Vibe Preservation",
                "strength_pct": r2_strength,
                "applied_count": len(r2_res.get("applied") or []),
                "metrics": _compact_metrics(r2_meas),
                "verdict": r2_eval["verdict"],
                "score": r2_eval["score"],
                "improvements": r2_eval["improvements"],
                "regressions": r2_eval["regressions"],
                "dialed_back_ids": r2_dialed,
                "reverted_ids": r2_reverted,
                "listener_notes": r2_notes,
                "listener_ok": r2_heard,
            })
            last_meas = r2_meas
            last_eval = r2_eval

    # ── Round 3: Final Measured Check & Master Headroom Guard ──
    master_trim_db = 0.0
    master_trim_before_db: float | None = None
    master_trim_note = ""
    if max_rounds >= 3:
        last_m_unwrapped, _ = _unwrap_metrics(last_meas)
        tp_now = last_m_unwrapped.get("true_peak_dbtp")
        if tp_now is None:
            tp_now = last_m_unwrapped.get("true_peak")
        need_trim = isinstance(tp_now, (int, float)) and tp_now > -1.0
        # Fast-path: if Round 2 already converged release-ready with safe True Peak & no pending dial-backs, skip redundant bounce
        r2_had_adjustments = bool(rounds_log and (rounds_log[-1].get("dialed_back_ids") or rounds_log[-1].get("reverted_ids")))
        if last_eval["measured_pass"] and not need_trim and not r2_had_adjustments and max_rounds == 3:
            rounds_log.append({
                "round": 3,
                "phase": "Final Measured Check (Fast Pass)",
                "strength_pct": None,
                "applied_count": 0,
                "master_trim_db": 0.0,
                "metrics": _compact_metrics(last_meas),
                "verdict": last_eval["verdict"],
                "score": last_eval["score"],
                "improvements": last_eval["improvements"],
                "regressions": [],
                "dialed_back_ids": [],
                "reverted_ids": [],
                "listener_notes": "",
                "listener_ok": bool(last_eval.get("used_listener")),
            })
        else:
            if need_trim:
                trim_needed = round(-1.1 - float(tp_now), 2)
                try:
                    tracks = (DR._tool(engine, "tracks_list", {"includeHidden": False}) or {}).get("tracks") or []
                    master = next((t for t in tracks if str(t.get("name", "")).lower() == "master"), None)
                    if master:
                        m_info = DR._tool(engine, "track_get_info", {"id": str(master["id"])}) or {}
                        cur_db = _read_fader_db(m_info)
                        if cur_db is None:
                            master_trim_note = "Master trim skipped: couldn't read the master fader level."
                        else:
                            new_db = max(-12.0, round(cur_db + trim_needed, 2))
                            DR._tool(engine, "track_set_fader_db", {"id": str(master["id"]), "db": new_db})
                            master_trim_db = round(new_db - cur_db, 2)
                            if master_trim_db != 0.0:
                                master_trim_before_db = cur_db
                                master_trim_state["id"] = str(master["id"])
                                master_trim_state["delta"] = master_trim_db
                                try:
                                    # Delta ledger: undo applies -delta to whatever the fader is now,
                                    # so a move the user made later is never overwritten. No absolute
                                    # undo_ops are stored on purpose.
                                    with _ledger_lock(srv, d):
                                        ledger = DR.load_live_applied(d)
                                        if not isinstance(ledger, dict):
                                            ledger = {}
                                        ledger["__master_trim__"] = {
                                            "strength": 100,
                                            "applied_at": time.time(),
                                            "summary": f"Master fader trim {master_trim_db:+.2f} dB (from {cur_db:+.2f} dB)",
                                            "master_trim_before_db": cur_db,
                                            "master_trim_delta_db": master_trim_db,
                                            "master_id": str(master["id"]),
                                        }
                                        DR.save_live_applied(d, ledger)
                                except Exception:
                                    pass
                except Exception:
                    pass
            try:
                r3_meas, r3_notes, r3_heard = _post_measure(3)
            except Exception as exc:
                return _abort_unmeasured(3, exc)
            r3_eval = evaluate_round_metrics(before_raw, r3_meas, genre=genre, listener_notes=r3_notes)
            if r3_eval["verdict"] == "unmeasured":
                return _abort_unmeasured(3)
            if not r3_eval["measured_pass"] and r3_eval["dial_back_categories"]:
                r3_dialed, r3_reverted = _dial_back_categories(r3_eval["dial_back_categories"], 3)
                # The dialled-back render is new audio: ask the listener again; stale notes never count.
                try:
                    r3_meas, r3_notes, r3_heard = _post_measure(3)
                except Exception as exc:
                    return _abort_unmeasured(3, exc)
                r3_eval = evaluate_round_metrics(before_raw, r3_meas, genre=genre, listener_notes=r3_notes)
                if r3_eval["verdict"] == "unmeasured":
                    return _abort_unmeasured(3)
            else:
                r3_dialed, r3_reverted = [], []
            rounds_log.append({
                "round": 3,
                "phase": "Final Measured Check",
                "strength_pct": None,
                "applied_count": 0,
                "master_trim_db": master_trim_db,
                "metrics": _compact_metrics(r3_meas),
                "verdict": r3_eval["verdict"],
                "score": r3_eval["score"],
                "improvements": r3_eval["improvements"],
                "regressions": r3_eval["regressions"],
                "dialed_back_ids": r3_dialed,
                "reverted_ids": r3_reverted,
                "listener_notes": r3_notes,
                "listener_ok": r3_heard,
            })
            last_meas = r3_meas
            last_eval = r3_eval

    # Save clean post-review snapshot
    try:
        DR._tool(engine, "session_save")
        DR._tool(engine, "session_quick_snapshot", {"switchToSnapshot": False})
    except Exception:
        pass

    after_compact = _compact_metrics(last_meas)
    live_state = DR.load_live_applied(d)
    _, dec_now, _ = R.load(d)

    used_listener = bool(last_eval.get("used_listener"))
    measured_pass = bool(last_eval.get("measured_pass"))
    if measured_pass:
        status_word = (
            "Listening Critic + Measured: Release-Ready"
            if used_listener
            else "Measured: Pass — no regressions"
        )
    else:
        status_word = "Refined (review notes)"
    round_word = "listening round" if used_listener else "measured round"
    parts = [
        f"{status_word} after {len(rounds_log)} {round_word}{'s' if len(rounds_log) != 1 else ''}: "
        f"{len(all_applied)} fix{'es' if len(all_applied) != 1 else ''} kept",
    ]
    if dialed_back_ids:
        parts.append(f"{len(dialed_back_ids)} dialed back to protect vibe")
    if reverted_ids:
        parts.append(f"{len(reverted_ids)} auto-reverted")
    if master_trim_note:
        parts.append(master_trim_note)
    if dial_problems:
        parts.append("still as applied (" + "; ".join(dial_problems[:3]) + ")")
    if master_trim_db:
        parts.append(f"Master trimmed {master_trim_db:+.1f} dB for -1.0 dBTP ceiling")

    return {
        "ok": True,
        "dir": str(d),
        "release_ready": bool(last_eval["release_ready"]),
        "measured_pass": measured_pass,
        "used_listener": used_listener,
        "scorecard": last_eval.get("scorecard") or [],
        "verdict": last_eval["verdict"],
        "score": last_eval["score"],
        "genre": last_eval["genre"],
        "genre_auto_reason": genre_auto_reason,
        "excerpt_sec": [round(start_sec, 2), round(end_sec, 2)],
        "elapsed_sec": round(time.time() - t_start, 2),
        "before_metrics": before_compact,
        "after_metrics": after_compact,
        "rounds": rounds_log,
        "applied": [applied_rows_by_id[fid] for fid in all_applied if fid in applied_rows_by_id],
        "applied_ids": all_applied,
        "dialed_back_ids": dialed_back_ids,
        "reverted_ids": reverted_ids,
        "dial_back_problems": dial_problems,
        "master_trim_db": master_trim_db,
        "master_trim_before_db": master_trim_before_db,
        "live_applied": DR.live_applied_summary(live_state),
        "decisions": dec_now,
        "summary": " · ".join(parts),
    }
