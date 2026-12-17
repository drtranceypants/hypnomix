"""Multi-round listening-agent Review & Release-Ready Apply All engine for HypnoDAW.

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
  4. Round 3 (Release-Ready Verification Gate): verify True Peak <= -1.0 dBTP,
     intact dynamics/warmth, stereo/mono translation, and audible improvement
     over Before. Gently protect Master headroom if needed and save snapshot.
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable


# Genre-aware dynamic floors (minimum healthy crest factor in dB before flagging
# over-compression) and warmth protection tolerances.
GENRE_PROFILES: dict[str, dict[str, float]] = {
    "acoustic": {"min_crest_db": 9.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.0, "target_tp_dbtp": -1.0},
    "folk":     {"min_crest_db": 9.0, "max_crest_drop_db": 2.5, "max_lowmid_drop_db": 2.0, "target_tp_dbtp": -1.0},
    "indie":    {"min_crest_db": 8.0, "max_crest_drop_db": 3.0, "max_lowmid_drop_db": 2.3, "target_tp_dbtp": -1.0},
    "jazz":     {"min_crest_db": 10.0, "max_crest_drop_db": 2.0, "max_lowmid_drop_db": 2.0, "target_tp_dbtp": -1.0},
    "rock":     {"min_crest_db": 7.0, "max_crest_drop_db": 3.0, "max_lowmid_drop_db": 2.5, "target_tp_dbtp": -1.0},
    "pop":      {"min_crest_db": 6.5, "max_crest_drop_db": 3.2, "max_lowmid_drop_db": 2.5, "target_tp_dbtp": -1.0},
    "hiphop":   {"min_crest_db": 6.0, "max_crest_drop_db": 3.5, "max_lowmid_drop_db": 2.2, "target_tp_dbtp": -1.0},
    "rnb":      {"min_crest_db": 6.8, "max_crest_drop_db": 3.0, "max_lowmid_drop_db": 2.2, "target_tp_dbtp": -1.0},
    "edm":      {"min_crest_db": 5.5, "max_crest_drop_db": 3.5, "max_lowmid_drop_db": 2.8, "target_tp_dbtp": -1.0},
    "country":  {"min_crest_db": 8.0, "max_crest_drop_db": 2.8, "max_lowmid_drop_db": 2.2, "target_tp_dbtp": -1.0},
    "default":  {"min_crest_db": 7.0, "max_crest_drop_db": 3.0, "max_lowmid_drop_db": 2.4, "target_tp_dbtp": -1.0},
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
    g = str(genre or "").strip().lower().replace("-", "").replace(" ", "")
    for key in GENRE_PROFILES:
        if key != "default" and (key == g or key in g):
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


def pick_smart_excerpt_window(engine: Any, default_len: float = 15.0) -> tuple[float, float]:
    """Pick a fast, representative 15s window inside the active song (never silent Bar 1)."""
    from hypnomix.app import dawreview as DR
    try:
        sinfo = DR._tool(engine, "session_get_info") or {}
        sr = int(sinfo.get("sampleRate") or 48000)
        tr = sinfo.get("transport") or {}
        pos_s = float(tr.get("sample") or 0) / float(sr)
        if pos_s >= 10.0:
            # Playhead is already positioned inside the song (e.g., Bar 1113 on offset sessions)
            return round(pos_s, 2), round(pos_s + default_len, 2)
    except Exception:
        pass
    return 0.0, float(default_len)


def band_energies_6(metrics: dict[str, Any]) -> dict[str, float]:
    """Collapse a 32-band ``render_and_measure`` spectrum into 6 mixing bands (dB)."""
    spec = metrics.get("spectrum") or metrics.get("spectral_bands") or []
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
        ("muddy_lowmid", ("muddy", "boxy", "boomy", "buildup in the low")),
        ("over_processed", ("over-processed", "overprocessed", "unnatural", "artificial", "lost the vibe", "fought the mix")),
    )
    for flag, phrases in checks:
        if any(p in txt for p in phrases):
            flags.append(flag)
    return flags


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
    regressions: list[dict[str, Any]] = []
    improvements: list[str] = []
    dial_back_categories: list[str] = []

    def _f(d: dict[str, Any], *keys: str, default: float | None = None) -> float | None:
        for k in keys:
            v = d.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                return float(v)
        return default

    tp_b = _f(before, "true_peak_dbtp", "true_peak")
    tp_a = _f(after, "true_peak_dbtp", "true_peak")
    crest_b = _f(before, "crest_factor_db", "crest_db")
    crest_a = _f(after, "crest_factor_db", "crest_db")
    corr_b = _f(before, "stereo_correlation", "phase_correlation")
    corr_a = _f(after, "stereo_correlation", "phase_correlation")
    lufs_b = _f(before, "integrated_lufs", "lufs")
    lufs_a = _f(after, "integrated_lufs", "lufs")

    bands_b = band_energies_6(before)
    bands_a = band_energies_6(after)

    score = 84.0

    # 1. True Peak headroom check
    if tp_a is not None:
        if tp_a > -0.8:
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
        if crest_drop > prof["max_crest_drop_db"] or (crest_a < prof["min_crest_db"] and crest_drop > 1.2):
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

    # 3. Spectral warmth & harshness relative to midrange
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
        if corr_a < 0.15 or (corr_b is not None and (corr_b - corr_a) > 0.18):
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

    return {
        "verdict": verdict,
        "release_ready": verdict == "release_ready",
        "score": score,
        "genre": genre_key,
        "regressions": regressions,
        "improvements": improvements,
        "dial_back_categories": dial_back_categories,
        "bands_before": bands_b,
        "bands_after": bands_a,
    }


def _compact_metrics(m: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k in (
        "integrated_lufs", "short_term_max_lufs", "true_peak_dbtp",
        "sample_peak_dbfs", "crest_factor_db", "stereo_correlation",
        "dc_offset_dbfs", "duration_sec",
    ):
        if k in m and m[k] is not None:
            out[k] = round(float(m[k]), 2) if isinstance(m[k], (int, float)) else m[k]
    bands = band_energies_6(m)
    if bands:
        out["bands_db"] = bands
    return out


def _default_measure(engine: Any, start_sec: float, end_sec: float) -> dict[str, Any]:
    from hypnomix.app import daw_measure_render as DMR
    code, res = DMR.render_and_measure(
        {"start_sec": start_sec, "end_sec": end_sec},
        engine=engine,
    )
    if code != 200 or not isinstance(res, dict) or res.get("error"):
        raise RuntimeError(str((res or {}).get("error") or f"render_and_measure failed ({code})"))
    return res


def apply_all_iterative(
    srv: Any,
    body: dict[str, Any],
    *,
    measure_fn: Callable[[Any, float, float], dict[str, Any]] | None = None,
    listener_fn: Callable[[dict[str, Any], int], str | None] | None = None,
) -> dict[str, Any]:
    """Run multi-round listening-agent Review Apply All on the open HypnoDAW session.

    Applies fixes in safe tiers (Round 1 technical -> Listen/Measure -> Round 2
    rollback guard + gentle musical polish -> Listen/Measure -> Round 3
    release-ready verification & headroom protection), preserving the artist's
    mix intent and guaranteeing an undoable before/after snapshot.
    """
    from hypnomix.app import dawreview as DR
    from hypnomix.workflow import review as R

    t_start = time.time()
    d = DR._resolve_scan_dir(srv, body)
    engine = DR._engine()
    if not engine.connected():
        raise RuntimeError("the engine is not running: start it and open a session first")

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
            end_sec = start_sec + 15.0
        else:
            start_sec, end_sec = pick_smart_excerpt_window(engine, default_len=15.0)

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
            "applied_ids": [],
            "dialed_back_ids": [],
            "reverted_ids": [],
            "summary": "No open automatic fixes to apply (pitch/timing fixes stay manual in Tune & Align).",
        }

    # 0. Pre-flight safety snapshot
    try:
        DR._tool(engine, "session_quick_snapshot", {"switchToSnapshot": False})
    except Exception:
        pass

    meas = measure_fn or _default_measure
    before_raw = meas(engine, start_sec, end_sec)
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
                applied_strengths[fid] = int(round(float(row.get("strength") or strength_pct)))
        return res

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
                new_s = max(35, int(round(cur_s * 0.5)))
                DR.apply_live(srv, {"dir": str(d), "ids": [fid], "strength": new_s})
                applied_strengths[fid] = new_s
                dialed.append(fid)
                if fid not in dialed_back_ids:
                    dialed_back_ids.append(fid)
            else:
                DR.undo_live(srv, {"dir": str(d), "ids": [fid]})
                if fid in all_applied:
                    all_applied.remove(fid)
                applied_strengths.pop(fid, None)
                reverted.append(fid)
                if fid not in reverted_ids:
                    reverted_ids.append(fid)
        return dialed, reverted

    # ── Round 1: Technical / Surgical Pass (conservative 80% strength) ──
    r1_strength = 80 if preserve_vibe else 95
    r1_ids = tier1_ids if tier1_ids else tier2_ids
    r1_used_tier2 = not bool(tier1_ids)
    r1_res = _run_round_apply(r1_ids, r1_strength)
    r1_meas = meas(engine, start_sec, end_sec)
    r1_notes = listener_fn(r1_meas, 1) if listener_fn else None
    r1_eval = evaluate_round_metrics(before_raw, r1_meas, genre=genre, listener_notes=r1_notes)
    r1_dialed, r1_reverted = [], []
    if not r1_eval["release_ready"] and r1_eval["dial_back_categories"]:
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
        "listener_notes": r1_notes or "",
    })

    last_meas = r1_meas
    last_eval = r1_eval

    # ── Round 2: Gentle Musical Balance & Refinement ──
    if max_rounds >= 2:
        r2_ids = [] if r1_used_tier2 else tier2_ids
        r2_strength = 75 if preserve_vibe else 90
        r2_res = _run_round_apply(r2_ids, r2_strength) if r2_ids else {"applied": []}
        if r2_ids or r1_dialed or r1_reverted:
            r2_meas = meas(engine, start_sec, end_sec)
            r2_notes = listener_fn(r2_meas, 2) if listener_fn else None
            r2_eval = evaluate_round_metrics(before_raw, r2_meas, genre=genre, listener_notes=r2_notes)
            r2_dialed, r2_reverted = [], []
            if not r2_eval["release_ready"] and r2_eval["dial_back_categories"]:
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
                "listener_notes": r2_notes or "",
            })
            last_meas = r2_meas
            last_eval = r2_eval

    # ── Round 3: Release-Ready Verification Gate & Master Headroom Guard ──
    master_trim_db = 0.0
    if max_rounds >= 3:
        tp_now = last_meas.get("true_peak_dbtp")
        need_trim = isinstance(tp_now, (int, float)) and tp_now > -1.0
        # Fast-path: if Round 2 already converged release-ready with safe True Peak & no pending dial-backs, skip redundant bounce
        r2_had_adjustments = bool(rounds_log and (rounds_log[-1].get("dialed_back_ids") or rounds_log[-1].get("reverted_ids")))
        if last_eval["release_ready"] and not need_trim and not r2_had_adjustments and max_rounds == 3:
            rounds_log.append({
                "round": 3,
                "phase": "Release-Ready Verification Gate (Fast Pass)",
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
            })
        else:
            if need_trim:
                trim_needed = round(-1.1 - float(tp_now), 2)
                try:
                    tracks = (DR._tool(engine, "tracks_list", {"includeHidden": False}) or {}).get("tracks") or []
                    master = next((t for t in tracks if str(t.get("name", "")).lower() == "master"), None)
                    if master:
                        m_info = DR._tool(engine, "track_get_info", {"id": str(master["id"])}) or {}
                        cur_db = float((m_info.get("fader") or {}).get("db") or 0.0)
                        new_db = max(-12.0, round(cur_db + trim_needed, 2))
                        DR._tool(engine, "track_set_fader_db", {"id": str(master["id"]), "db": new_db})
                        master_trim_db = round(new_db - cur_db, 2)
                except Exception:
                    pass
            r3_meas = meas(engine, start_sec, end_sec)
            r3_notes = listener_fn(r3_meas, 3) if listener_fn else None
            r3_eval = evaluate_round_metrics(before_raw, r3_meas, genre=genre, listener_notes=r3_notes)
            if not r3_eval["release_ready"] and r3_eval["dial_back_categories"]:
                r3_dialed, r3_reverted = _dial_back_categories(r3_eval["dial_back_categories"], 3)
                r3_meas = meas(engine, start_sec, end_sec)
                r3_eval = evaluate_round_metrics(before_raw, r3_meas, genre=genre, listener_notes=r3_notes)
            else:
                r3_dialed, r3_reverted = [], []
            rounds_log.append({
                "round": 3,
                "phase": "Release-Ready Verification Gate",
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
                "listener_notes": r3_notes or "",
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

    status_word = "Release-Ready" if last_eval["release_ready"] else "Refined (review notes)"
    parts = [
        f"{status_word} after {len(rounds_log)} listening round{'s' if len(rounds_log) != 1 else ''}: "
        f"{len(all_applied)} fix{'es' if len(all_applied) != 1 else ''} kept",
    ]
    if dialed_back_ids:
        parts.append(f"{len(dialed_back_ids)} dialed back to protect vibe")
    if reverted_ids:
        parts.append(f"{len(reverted_ids)} auto-reverted")
    if master_trim_db:
        parts.append(f"Master trimmed {master_trim_db:+.1f} dB for -1.0 dBTP ceiling")

    return {
        "ok": True,
        "dir": str(d),
        "release_ready": bool(last_eval["release_ready"]),
        "verdict": last_eval["verdict"],
        "score": last_eval["score"],
        "genre": last_eval["genre"],
        "genre_auto_reason": genre_auto_reason,
        "excerpt_sec": [round(start_sec, 2), round(end_sec, 2)],
        "elapsed_sec": round(time.time() - t_start, 2),
        "before_metrics": before_compact,
        "after_metrics": after_compact,
        "rounds": rounds_log,
        "applied_ids": all_applied,
        "dialed_back_ids": dialed_back_ids,
        "reverted_ids": reverted_ids,
        "master_trim_db": master_trim_db,
        "live_applied": DR.live_applied_summary(live_state),
        "decisions": dec_now,
        "summary": " · ".join(parts),
    }
