"""Backend API for Desktop v2.3.0 Arrange Tempo Map (D3-c & D3-d):
  - Empty-project first-file analysis & existing-project non-destructive probe
  - Cached tempo_evidence.Evidence + sub-second tempo_solve.solve(ev, fixes)
  - --click / --unsure-click A/B preview rendering + chat A/B card (via chat_cards.add)
  - Causal real-time tempo follower controls (tight/relaxed, lock/freeze, record tempo map)

Routes (all under /api/daw/tempo-map/, authenticated by server.py):
  POST /api/daw/tempo-map/first-file     analyse first dropped file(s) for an empty project
  POST /api/daw/tempo-map/probe          lightweight BPM + sample-rate probe for existing-project drops
  POST /api/daw/tempo-map/analyze        compute & cache Evidence, run tempo_solve.solve
  POST /api/daw/tempo-map/solve          sub-second re-solve from cached Evidence + fixes
  POST /api/daw/tempo-map/click-preview  render dry / click / unsure-click WAVs + optional chat A/B card
  GET  /api/daw/tempo-map/audio          stream a rendered preview WAV from temp dir only
  POST /api/daw/tempo-map/live/start     start/reset CausalFollower (feel: tight|relaxed)
  POST /api/daw/tempo-map/live/config    update feel or lock/freeze state live
  POST /api/daw/tempo-map/live/feed      feed audio samples (or a file in causal blocks) to follower
  POST /api/daw/tempo-map/live/record    toggle recording followed tempo or export recorded tempo map
  POST /api/daw/tempo-map/live/stop      stop live follower
  GET  /api/daw/tempo-map/live/state     current follower state & recorded tempo curve
"""
from __future__ import annotations

import collections
import hashlib
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

import numpy as np
import soundfile as sf

from hypnomix.session import tempo_evidence as TE
from hypnomix.session import tempo_follow as TF
from hypnomix.session import tempo_solve as TS

AUDIO_EXTS = frozenset({
    ".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a", ".aac", ".opus", ".caf", ".w64",
})

_CACHE_LOCK = threading.Lock()
_EVIDENCE_CACHE: collections.OrderedDict[str, dict] = collections.OrderedDict()
_MAX_CACHE = 12

_PREVIEW_LOCK = threading.Lock()
_PREVIEW_DIRS: list[Path] = []
_MAX_PREVIEW_DIRS = 8
_PREVIEW_PREFIX = "hypnomix-tempomap-preview-"

_LIVE_LOCK = threading.Lock()
_LIVE: dict = {
    "active": False,
    "feel": "tight",
    "frozen": False,
    "recording": False,
    "follower": None,
    "recorded_curve": [],
    "recorded_beats": [],
    "started_at": 0.0,
}


def _resolve_audio_path(raw, session_dir=None) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("choose an audio file first")
    s = raw.strip()
    if not re.search(r"[/\\]", s):
        try:
            from hypnomix.app import daw as _dw
            s = str(_dw._resolve_audio_to_midi_path(s, session_dir=session_dir))
        except (OSError, ValueError):
            pass
    p = Path(s)
    if not p.is_absolute():
        raise ValueError("audio file path must be absolute")
    if p.suffix.lower() not in AUDIO_EXTS:
        raise ValueError("choose an audio file (WAV, AIFF, FLAC, MP3, OGG or M4A)")
    if not p.is_file():
        raise FileNotFoundError(f"audio file not found: {p.name}")
    return p.resolve()


def _file_sig(p: Path) -> str:
    st = p.stat()
    raw = f"file:{p}:{st.st_mtime_ns}:{st.st_size}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _tracks_sig(track_specs: list[tuple[str, Path, float]], guide: str | None) -> str:
    parts = [f"tracks:{guide or ''}"]
    for name, p, start in track_specs:
        st = p.stat()
        parts.append(f"{name}:{p}:{st.st_mtime_ns}:{st.st_size}:{round(start, 4)}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _cache_put(key: str, entry: dict) -> None:
    with _CACHE_LOCK:
        _EVIDENCE_CACHE[key] = entry
        _EVIDENCE_CACHE.move_to_end(key)
        while len(_EVIDENCE_CACHE) > _MAX_CACHE:
            _EVIDENCE_CACHE.popitem(last=False)


def _cache_get(key: str) -> dict | None:
    with _CACHE_LOCK:
        entry = _EVIDENCE_CACHE.get(key)
        if entry is not None:
            _EVIDENCE_CACHE.move_to_end(key)
        return entry


def clear_cache() -> None:
    """Clear the cached Evidence objects (used in tests)."""
    with _CACHE_LOCK:
        _EVIDENCE_CACHE.clear()


def _audio_meta(p: Path) -> dict:
    try:
        info = sf.info(str(p))
        return {
            "sample_rate": int(info.samplerate) if info.samplerate else 44100,
            "duration_s": round(float(info.frames) / float(info.samplerate), 4) if info.samplerate else 0.0,
            "channels": int(info.channels) if info.channels else 1,
        }
    except Exception:
        return {"sample_rate": 0, "duration_s": 0.0, "channels": 0}


def _to_engine_points_and_meters(res: dict) -> tuple[list[dict], list[dict]]:
    """Convert tempo_solve result into engine-ready tempo_set_points & tempo_set_meter payloads."""
    daw_pts = list(res.get("daw_points") or [])
    real_bars = [b for b in (res.get("bars") or []) if b.get("kind") == "bar"]
    steady = TS.is_steady(res)
    bpm = float(res.get("bpm") or 120.0)
    meters_in = list(res.get("meters") or [])

    engine_meters: list[dict] = []
    for m in meters_in:
        bar_i = max(1, int(m.get("bar") or 1))
        num = max(1, min(99, int(m.get("num") or 4)))
        den = int(m.get("den") or 4)
        if den not in (1, 2, 4, 8, 16):
            den = 4
        if not engine_meters or (engine_meters[-1]["divisions_per_bar"], engine_meters[-1]["note_value"]) != (num, den):
            engine_meters.append({"bar": bar_i, "divisions_per_bar": num, "note_value": den})
    if not engine_meters:
        if real_bars:
            engine_meters = [{
                "bar": 1,
                "divisions_per_bar": max(1, int(real_bars[0].get("num") or 4)),
                "note_value": int(real_bars[0].get("den") or 4),
            }]
        else:
            engine_meters = [{"bar": 1, "divisions_per_bar": 4, "note_value": 4}]

    if steady and len(engine_meters) <= 1:
        return [{"bar": 1, "beat": 1, "bpm": round(max(20.0, min(400.0, bpm)), 2)}], engine_meters

    engine_points: list[dict] = []
    seen_pos: set[tuple[int, int]] = set()
    for pt in daw_pts:
        bar_i = max(1, int(pt.get("bar") or 1))
        beat_i = max(1, int(pt.get("beat") or 1))
        val = round(max(20.0, min(400.0, float(pt.get("bpm") or bpm))), 2)
        if (bar_i, beat_i) in seen_pos:
            continue
        seen_pos.add((bar_i, beat_i))
        item = {"bar": bar_i, "beat": beat_i, "bpm": val, "time": round(float(pt.get("t") or 0.0), 4)}
        if pt.get("ramp"):
            item["ramped"] = True
        engine_points.append(item)

    if not engine_points:
        engine_points = [{"bar": 1, "beat": 1, "bpm": round(max(20.0, min(400.0, bpm)), 2)}]
    elif engine_points[0]["bar"] > 1 or engine_points[0]["beat"] > 1:
        engine_points.insert(0, {"bar": 1, "beat": 1, "bpm": engine_points[0]["bpm"], "time": 0.0})

    # Fill bpm_end on ramped segments for smooth DAW playback
    for i in range(len(engine_points) - 1):
        if engine_points[i].get("ramped"):
            engine_points[i]["bpm_end"] = engine_points[i + 1]["bpm"]
    if engine_points:
        engine_points[-1].pop("ramped", None)
        engine_points[-1].pop("bpm_end", None)

    return engine_points, engine_meters


def _pack_solution(key: str, entry: dict, res: dict, fixes: list, solve_ms: float) -> dict:
    engine_points, engine_meters = _to_engine_points_and_meters(res)
    real_bars = [b for b in (res.get("bars") or []) if b.get("kind") == "bar"]
    bar1_s = real_bars[0]["start"] if real_bars else (res["beats"][0]["t"] if res.get("beats") else 0.0)
    meter = [real_bars[0]["num"], real_bars[0]["den"]] if real_bars else [4, 4]
    out = dict(res)
    out.update({
        "key": key,
        "path": entry.get("path") or "",
        "name": entry.get("name") or "",
        "bar1_s": round(float(bar1_s), 4),
        "meter": meter,
        "mode": "steady" if TS.is_steady(res) else "follow",
        "fixes": fixes,
        "solve_ms": round(float(solve_ms), 1),
        "engine_points": engine_points,
        "engine_meters": engine_meters,
    })
    return out


def _ensure_single_evidence(path: Path, separate: bool = False) -> tuple[str, dict]:
    sig = _file_sig(path) + (":sep" if separate else "")
    entry = _cache_get(sig)
    if entry is None:
        ev = TS._evidence_for_file(str(path), separate=separate)
        meta = _audio_meta(path)
        entry = {
            "ev": ev,
            "path": str(path),
            "name": path.name,
            "tracks": None,
            "meta": meta,
        }
        _cache_put(sig, entry)
    return sig, entry


def _choose_best_first_file(paths: list[Path]) -> tuple[Path, str, dict]:
    """For multiple files dropped into an empty set, choose the longest / most rhythmic file."""
    if len(paths) == 1:
        key, entry = _ensure_single_evidence(paths[0])
        return paths[0], key, entry

    best = None
    best_score = -1.0
    errors = []
    for p in paths:
        try:
            y, dur = TE.read_mono(str(p), start=0.0, seconds=60.0)
            c = TE.curves(y)
            r_share = TE.rhythm_share(c) if len(y) >= TE.SR // 5 else 0.0
            meta = _audio_meta(p)
            full_dur = meta["duration_s"] or dur
            # Weight both rhythm clarity and length so drums/rhythm tracks beat a short pad or tiny one-shot
            score = max(0.5, full_dur) * (0.20 + r_share)
            if score > best_score:
                best_score = score
                best = p
        except Exception as e:
            errors.append(f"{p.name}: {e}")
            meta = _audio_meta(p)
            fallback_score = meta["duration_s"] * 0.05
            if fallback_score > best_score:
                best_score = fallback_score
                best = p
    if best is None:
        raise ValueError(errors[0] if errors else "could not read any dropped audio file")
    key, entry = _ensure_single_evidence(best)
    return best, key, entry


# ------------------------------------------------------------------ route handlers
def handle_first_file(body: dict) -> dict:
    """POST /api/daw/tempo-map/first-file -> summary + full tempo map for empty-project drop."""
    sess = body.get("session_dir") or body.get("session")
    raw_paths = body.get("paths")
    if isinstance(raw_paths, list) and raw_paths:
        paths = [_resolve_audio_path(p, session_dir=sess) for p in raw_paths]
    else:
        paths = [_resolve_audio_path(body.get("path"), session_dir=sess)]

    quick = bool(body.get("quick", False))
    chosen, key, entry = _choose_best_first_file(paths)
    t0 = time.perf_counter()
    if quick and entry["ev"].dur > 50.0:
        ev_q = TE.evidence(str(chosen), start=0.0, seconds=45.0)
        res = TS.solve(ev_q)
    else:
        res = TS.solve(entry["ev"])
    solve_ms = (time.perf_counter() - t0) * 1000.0
    packed = _pack_solution(key, entry, res, [], solve_ms)
    meta = entry.get("meta") or _audio_meta(chosen)
    return {
        "version": TS.SCHEMA_VERSION,
        "key": key,
        "chosen_path": str(chosen),
        "chosen_name": chosen.name,
        "file_count": len(paths),
        "quick": quick,
        "bpm": packed["bpm"],
        "meter": packed["meter"],
        "bar1_s": packed["bar1_s"],
        "steady": packed["steady"],
        "mode": packed["mode"],
        "wander_pct": packed["wander_pct"],
        "resolution": packed["resolution"],
        "confidence": packed["confidence"],
        "reasons": packed["reasons"],
        "sample_rate": meta["sample_rate"],
        "duration_s": meta["duration_s"],
        "channels": meta["channels"],
        "daw_points": packed["daw_points"],
        "engine_points": packed["engine_points"],
        "engine_meters": packed["engine_meters"],
        "solve_ms": packed["solve_ms"],
        "map": packed,
    }


def handle_probe(body: dict) -> dict:
    """POST /api/daw/tempo-map/probe -> non-destructive BPM + sample-rate check for existing-project drops."""
    sess = body.get("session_dir") or body.get("session")
    p = _resolve_audio_path(body.get("path"), session_dir=sess)
    meta = _audio_meta(p)
    out = {
        "path": str(p),
        "name": p.name,
        "sample_rate": meta["sample_rate"],
        "duration_s": meta["duration_s"],
        "channels": meta["channels"],
        "bpm": None,
        "steady": None,
        "confidence": None,
    }
    if body.get("detect_bpm", True) and meta["duration_s"] >= 2.0:
        try:
            ff = TS.first_file(str(p), quick=True)
            out["bpm"] = ff.get("bpm")
            out["steady"] = ff.get("steady")
            out["confidence"] = ff.get("confidence")
        except ValueError:
            pass
    return out


def handle_analyze(body: dict) -> dict:
    """POST /api/daw/tempo-map/analyze -> compute & cache Evidence, solve tempo map."""
    sess = body.get("session_dir") or body.get("session")
    fixes = TS._norm_fixes(body.get("fixes"))
    separate = bool(body.get("separate", False))
    guide = body.get("guide")

    raw_tracks = body.get("tracks")
    if isinstance(raw_tracks, list) and raw_tracks:
        specs = []
        for idx, item in enumerate(raw_tracks):
            if not isinstance(item, dict):
                raise ValueError("each track entry must be an object")
            tp = _resolve_audio_path(item.get("path"), session_dir=sess)
            tname = str(item.get("name") or tp.stem or f"Track {idx + 1}")
            tstart = max(0.0, float(item.get("start") or 0.0))
            specs.append((tname, tp, tstart))
        key = _tracks_sig(specs, guide)
        entry = _cache_get(key)
        if entry is None:
            loaded = []
            for tname, tp, tstart in specs:
                y, _ = TE.read_mono(str(tp))
                loaded.append((tname, y, tstart))
            ev = TE.from_tracks(loaded, guide=guide)
            entry = {
                "ev": ev,
                "path": str(specs[0][1]),
                "name": specs[0][0] if len(specs) == 1 else f"{len(specs)} tracks",
                "tracks": loaded,
                "meta": {"sample_rate": TE.SR, "duration_s": round(ev.dur, 4), "channels": 1},
            }
            _cache_put(key, entry)
    else:
        p = _resolve_audio_path(body.get("path"), session_dir=sess)
        key, entry = _ensure_single_evidence(p, separate=separate)

    t0 = time.perf_counter()
    res = TS.solve(entry["ev"], fixes=fixes)
    solve_ms = (time.perf_counter() - t0) * 1000.0
    return _pack_solution(key, entry, res, fixes, solve_ms)


def handle_solve(body: dict) -> dict:
    """POST /api/daw/tempo-map/solve -> fast sub-second re-solve using cached Evidence + user fixes."""
    key = str(body.get("key") or "").strip()
    entry = _cache_get(key) if key else None
    if entry is None:
        if body.get("path"):
            sess = body.get("session_dir") or body.get("session")
            p = _resolve_audio_path(body.get("path"), session_dir=sess)
            key, entry = _ensure_single_evidence(p)
        else:
            raise ValueError("analyze the audio first so the tempo map can re-solve quickly")
    fixes = TS._norm_fixes(body.get("fixes"))
    t0 = time.perf_counter()
    res = TS.solve(entry["ev"], fixes=fixes)
    solve_ms = (time.perf_counter() - t0) * 1000.0
    return _pack_solution(key, entry, res, fixes, solve_ms)


def _prune_preview_dirs() -> None:
    while len(_PREVIEW_DIRS) > _MAX_PREVIEW_DIRS:
        old = _PREVIEW_DIRS.pop(0)
        shutil.rmtree(old, ignore_errors=True)


def preview_audio_file(name: str | None) -> Path | None:
    """Validate a preview audio path strictly inside hypnomix-tempomap-preview-* under tempdir."""
    if not name or not isinstance(name, str):
        return None
    try:
        f = Path(name).resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
        if (
            f.suffix.lower() == ".wav"
            and f.name in ("click.wav", "dry.wav", "unsure.wav")
            and f.parent.parent == tmp
            and f.parent.name.startswith(_PREVIEW_PREFIX)
            and f.is_file()
        ):
            return f
    except (OSError, ValueError, TypeError):
        pass
    return None


def _audio_url(f: Path) -> str:
    return "/api/daw/tempo-map/audio?f=" + quote(str(f), safe="")


def _fallback_click_and_unsure(y: np.ndarray, sr: int, res: dict, level: float = 0.35):
    """Pure-numpy click renderer (matches beats.click_track_from_map) used when librosa is absent."""
    n = len(y)
    click = np.zeros(n, dtype=np.float32)
    L = max(1, int(0.018 * sr))
    t_env = np.arange(L, dtype=np.float32) / float(sr)
    env = np.exp(-t_env * 160.0)
    hi = (level * 1.15 * np.sin(2.0 * np.pi * 1650.0 * t_env) * env).astype(np.float32)
    lo = (level * 0.80 * np.sin(2.0 * np.pi * 980.0 * t_env) * env).astype(np.float32)
    free = res.get("free") or []
    for bt in res.get("beats") or []:
        ts = float(bt.get("t") or 0.0)
        if any(f["start"] < ts < f["end"] for f in free):
            continue
        i0 = int(round(ts * sr))
        if 0 <= i0 < n:
            s = hi if bt.get("beat") == 1 else lo
            m = min(L, n - i0)
            click[i0:i0 + m] += s[:m]
    spots = [
        {"bar": b["index"], "start": b["start"], "end": b["end"], "sure": b["sure"]}
        for b in (res.get("bars") or [])
        if b.get("kind") == "bar" and float(b.get("sure", 1.0)) < 0.68
    ]
    if not spots:
        return click, np.zeros((max(1, int(0.2 * sr)), y.shape[1] if y.ndim == 2 else 1), dtype=np.float32), []
    parts = []
    gap = np.zeros((int(0.25 * sr), y.shape[1]), dtype=np.float32)
    for sp in spots[:12]:
        a = max(0, int((sp["start"] - 1.0) * sr))
        z = min(n, int((sp["end"] + 1.0) * sr))
        if z > a:
            parts.append(np.clip(y[a:z] + click[a:z, None], -0.99, 0.99))
            parts.append(gap)
    return click, (np.concatenate(parts, axis=0) if parts else gap), spots


def handle_click_preview(body: dict) -> dict:
    """POST /api/daw/tempo-map/click-preview -> render dry, --click, and --unsure-click WAVs + optional chat A/B card."""
    key = str(body.get("key") or "").strip()
    entry = _cache_get(key) if key else None
    if entry is None:
        sess = body.get("session_dir") or body.get("session")
        p = _resolve_audio_path(body.get("path"), session_dir=sess)
        key, entry = _ensure_single_evidence(p)

    fixes = TS._norm_fixes(body.get("fixes"))
    res = TS.solve(entry["ev"], fixes=fixes)
    engine_points, engine_meters = _to_engine_points_and_meters(res)

    if entry.get("tracks"):
        tracks = entry["tracks"]
        n = max(int(round(at * TE.SR)) + len(y) for _, y, at in tracks)
        mix = np.zeros(n, dtype=np.float32)
        for _, y, at in tracks:
            a = int(round(at * TE.SR))
            mix[a:a + len(y)] += y
        top = float(np.abs(mix).max())
        if top > 0.9:
            mix = mix * (0.9 / top)
        y = mix[:, None]
        sr = TE.SR
    else:
        y_raw, sr = sf.read(str(entry["path"]), always_2d=True, dtype="float32")
        y = np.nan_to_num(y_raw, nan=0.0, posinf=0.0, neginf=0.0)

    level = float(body.get("level", 0.35))
    level = max(0.05, min(0.8, level))
    try:
        from hypnomix.session import beats as B
        click = B.click_track_from_map(len(y), sr, res, level=level)
        y_unsure, spots = B.unsure_spots_audio(y, sr, res, level=level)
    except ImportError:
        click, y_unsure, spots = _fallback_click_and_unsure(y, sr, res, level=level)
    y_click = np.clip(y + click[:, None], -0.99, 0.99)

    td = Path(tempfile.mkdtemp(prefix=_PREVIEW_PREFIX))
    with _PREVIEW_LOCK:
        _PREVIEW_DIRS.append(td)
        _prune_preview_dirs()

    dry_f = td / "dry.wav"
    click_f = td / "click.wav"
    sf.write(str(dry_f), y, sr, subtype="PCM_16")
    sf.write(str(click_f), y_click, sr, subtype="PCM_16")

    unsure_url = ""
    if spots:
        unsure_f = td / "unsure.wav"
        sf.write(str(unsure_f), y_unsure, sr, subtype="PCM_16")
        unsure_url = _audio_url(unsure_f)

    dry_url = _audio_url(dry_f)
    click_url = _audio_url(click_f)

    card_id = None
    if body.get("post_card", True):
        try:
            from hypnomix.app import chat_cards as CC
            bpm = res.get("bpm") or 0
            steady = TS.is_steady(res)
            b_note = f"{bpm:.2f} BPM fixed grid" if steady else f"~{bpm:.1f} BPM (follows the playing, {res.get('wander_pct', 0):.1f}% drift)"
            if spots:
                b_note += f" · {len(spots)} unsure spot{'s' if len(spots) != 1 else ''}"
            dur = float(res.get("duration") or (len(y) / float(sr)))
            rng = {"from": 0.0, "to": round(min(dur, 45.0), 2)} if dur > 0.2 else None
            card_data = {
                "a": {"label": "A · Audio only", "note": entry.get("name") or "Original audio", "url": dry_url, "path": entry.get("path") or ""},
                "b": {"label": "B · With click check", "note": b_note, "url": click_url, "path": str(click_f)},
                "matched": "High click = bar 1 · silent in free time",
                "key": key,
                "path": entry.get("path") or "",
                "name": entry.get("name") or "Tempo map",
                "seconds": round(dur, 3),
                "bpm": bpm,
                "steady": steady,
                "unsure_url": unsure_url,
                "unsure_spots": spots,
                "engine_points": engine_points,
                "engine_meters": engine_meters,
            }
            if rng:
                card_data["range"] = rng

            def _on_click_card(card, action, value):
                if action == "apply":
                    return {"state": "done", "result": "Approved — applying the tempo map in Arrange."}
                if action == "keep_editing":
                    return {"state": "done", "result": "Kept open in Arrange — drag a bar line or tap a section to refine it."}
                return {"state": "done", "result": "Cancelled — session tempo unchanged."}

            card_id = CC.add(
                "ab",
                "Does the click sit right?",
                data=card_data,
                actions=[
                    {"id": "apply", "label": "Apply tempo map", "style": "primary"},
                    {"id": "keep_editing", "label": "Keep editing", "style": "quiet"},
                    {"id": "cancel", "label": "Cancel", "style": "quiet"},
                ],
                on_action=_on_click_card,
            )
        except Exception:
            card_id = None

    return {
        "key": key,
        "name": entry.get("name") or "",
        "bpm": res.get("bpm"),
        "steady": TS.is_steady(res),
        "dry_url": dry_url,
        "click_url": click_url,
        "unsure_url": unsure_url,
        "unsure_spots": spots,
        "card_id": card_id,
        "engine_points": engine_points,
        "engine_meters": engine_meters,
    }


# ------------------------------------------------------------------ live follow (CausalFollower)
def _live_snapshot(extra: dict | None = None) -> dict:
    f: TF.CausalFollower | None = _LIVE.get("follower")
    st = f.state() if f is not None else {
        "time_s": 0.0,
        "bpm": 120.0,
        "raw_bpm": 120.0,
        "phase": 0.0,
        "confidence": 0.0,
        "locked": False,
        "frozen": bool(_LIVE.get("frozen", False)),
        "beat": False,
        "onset": False,
    }
    out = {
        "active": bool(_LIVE["active"]),
        "feel": _LIVE["feel"],
        "frozen": bool(f.frozen if f is not None else _LIVE["frozen"]),
        "recording": bool(_LIVE["recording"]),
        "state": st,
        "beats_count": len(f.beats) if f is not None else 0,
        "recorded_count": len(_LIVE["recorded_curve"]),
        "tempo_curve": list(_LIVE["recorded_curve"][-240:]),
    }
    if extra:
        out.update(extra)
    return out


def _recorded_to_tempo_map(curve: list[list[float]], beats: list[float]) -> dict:
    """Convert a live-recorded (time_s, bpm) trace into a clean tempo map for later overdubs."""
    if not curve:
        return {
            "bpm": 120.0,
            "steady": True,
            "bars": [],
            "beats": [],
            "tempo_curve": [],
            "daw_points": [{"t": 0.0, "bar": 1, "beat": 1, "bpm": 120.0, "num": 4, "den": 4, "ramp": False}],
            "engine_points": [{"bar": 1, "beat": 1, "bpm": 120.0}],
            "engine_meters": [{"bar": 1, "divisions_per_bar": 4, "note_value": 4}],
        }

    times = np.array([p[0] for p in curve], dtype=float)
    bpms = np.array([p[1] for p in curve], dtype=float)
    med_bpm = round(float(np.median(bpms)), 2)
    t_end = float(times[-1])

    # Downsample to bar-spaced points (~4 beats apart) so the DAW tempo map stays smooth and editable
    bar_pts = []
    bars_out = []
    t_cur = float(times[0])
    bar_idx = 1
    while t_cur <= t_end + 1e-6:
        b_at = float(np.interp(t_cur, times, bpms))
        b_at = round(max(20.0, min(400.0, b_at)), 2)
        bar_dur = 4.0 * 60.0 / max(20.0, b_at)
        bar_pts.append({"t": round(t_cur, 4), "bar": bar_idx, "beat": 1, "bpm": b_at, "num": 4, "den": 4, "ramp": False})
        bars_out.append({
            "index": bar_idx,
            "start": round(t_cur, 4),
            "end": round(t_cur + bar_dur, 4),
            "num": 4,
            "den": 4,
            "bpm": b_at,
            "sure": 0.85,
            "kind": "bar",
            "style": "live",
            "resolution": "bar",
            "runner_up": None,
        })
        t_cur += bar_dur
        bar_idx += 1
        if bar_idx > 2000:
            break

    lo_bpm = round(float(np.min(bpms)), 2)
    hi_bpm = round(float(np.max(bpms)), 2)
    wander_pct = round(float((np.percentile(bpms, 95) - np.percentile(bpms, 5)) / max(med_bpm, 1.0) * 100.0), 2) if len(bpms) >= 2 else 0.0
    steady = wander_pct < 0.8

    out_beats = [
        {"t": round(float(bt), 4), "bar": (i // 4) + 1, "beat": (i % 4) + 1, "sure": 0.85, "on_hit": True, "pinned": False}
        for i, bt in enumerate(beats)
    ]
    res_like = {
        "version": TS.SCHEMA_VERSION,
        "duration": round(t_end, 4),
        "bpm": med_bpm,
        "bpm_lo": lo_bpm,
        "bpm_hi": hi_bpm,
        "wander_pct": wander_pct,
        "steady": steady,
        "resolution": "steady" if steady else "bar",
        "beats": out_beats,
        "bars": bars_out,
        "meters": [{"start": bars_out[0]["start"] if bars_out else 0.0, "bar": 1, "num": 4, "den": 4, "sure": 0.9}],
        "free": [],
        "confidence": {"beats": 0.85, "bars": 0.85, "unsure_bars": []},
        "tempo_curve": [{"t": p["t"], "bpm": p["bpm"], "resolution": "bar"} for p in bar_pts],
        "daw_points": bar_pts,
        "alternatives": [],
        "reasons": [f"Recorded from Follow Live ({_LIVE['feel']}): median {med_bpm:.1f} BPM, {len(bars_out)} bars."],
    }
    ep, em = _to_engine_points_and_meters(res_like)
    res_like["engine_points"] = ep
    res_like["engine_meters"] = em
    return res_like


def handle_live_start(body: dict) -> dict:
    feel = str(body.get("feel") or "tight").strip().lower()
    if feel not in TF.FEEL_PRESETS:
        raise ValueError("feel must be 'tight' or 'relaxed'")
    sr = int(body.get("sr") or 44100)
    min_bpm = float(body.get("min_bpm") or 60.0)
    max_bpm = float(body.get("max_bpm") or 185.0)
    with _LIVE_LOCK:
        f = TF.CausalFollower(sr=sr, min_bpm=min_bpm, max_bpm=max_bpm, feel=feel)
        _LIVE.update({
            "active": True,
            "feel": feel,
            "frozen": False,
            "recording": bool(body.get("recording", False)),
            "follower": f,
            "recorded_curve": [],
            "recorded_beats": [],
            "started_at": time.time(),
        })
        return _live_snapshot()


def handle_live_config(body: dict) -> dict:
    with _LIVE_LOCK:
        f: TF.CausalFollower | None = _LIVE.get("follower")
        if "feel" in body and body["feel"] is not None:
            feel = str(body["feel"]).strip().lower()
            if feel not in TF.FEEL_PRESETS:
                raise ValueError("feel must be 'tight' or 'relaxed'")
            _LIVE["feel"] = feel
            if f is not None:
                f.set_feel(feel)
        if "frozen" in body and body["frozen"] is not None:
            fr = bool(body["frozen"])
            _LIVE["frozen"] = fr
            if f is not None:
                f.freeze(fr)
        if "recording" in body and body["recording"] is not None:
            _LIVE["recording"] = bool(body["recording"])
        return _live_snapshot()


def handle_live_feed(body: dict) -> dict:
    with _LIVE_LOCK:
        f: TF.CausalFollower | None = _LIVE.get("follower")
        if not _LIVE["active"] or f is None:
            feel = str(body.get("feel") or _LIVE.get("feel") or "tight")
            sr = int(body.get("sr") or 44100)
            f = TF.CausalFollower(sr=sr, feel=feel)
            _LIVE["follower"] = f
            _LIVE["active"] = True
            _LIVE["feel"] = feel

        prev_curve_len = len(f.tempo_curve)
        prev_beats_len = len(f.beats)

        if body.get("path"):
            p = _resolve_audio_path(body.get("path"), session_dir=body.get("session_dir"))
            y, sr = sf.read(str(p), always_2d=True, dtype="float32")
            mono = np.nan_to_num(y.mean(axis=1), nan=0.0, posinf=0.0, neginf=0.0)
            if sr != f.sr and len(mono):
                from scipy.signal import resample_poly
                g = int(np.gcd(int(sr), int(f.sr)))
                mono = resample_poly(mono, int(f.sr) // g, int(sr) // g).astype(np.float32)
            block_size = max(128, min(4096, int(body.get("block_size") or 512)))
            for a in range(0, len(mono), block_size):
                f.process(mono[a:a + block_size])
        elif isinstance(body.get("samples"), list):
            arr = np.asarray(body["samples"], dtype=np.float32)
            f.process(arr)
        else:
            raise ValueError("pass 'samples' or 'path' to feed the live follower")

        if _LIVE["recording"]:
            for t_c, b_c in f.tempo_curve[prev_curve_len:]:
                _LIVE["recorded_curve"].append([round(float(t_c), 4), round(float(b_c), 3)])
            for bt in f.beats[prev_beats_len:]:
                _LIVE["recorded_beats"].append(round(float(bt), 4))
            if len(f.tempo_curve) == prev_curve_len:
                _LIVE["recorded_curve"].append([round(float(f.time_s), 4), round(float(f.bpm), 3)])
        return _live_snapshot()


def handle_live_record(body: dict) -> dict:
    action = str(body.get("action") or "").strip().lower()
    with _LIVE_LOCK:
        f: TF.CausalFollower | None = _LIVE.get("follower")
        if action == "start" or (not action and body.get("recording") is True):
            _LIVE["recording"] = True
            if body.get("reset", True):
                _LIVE["recorded_curve"] = []
                _LIVE["recorded_beats"] = []
                if f is not None and f.tempo_curve:
                    _LIVE["recorded_curve"].append([round(float(f.time_s), 4), round(float(f.bpm), 3)])
            return _live_snapshot()
        if action == "stop" or (not action and body.get("recording") is False):
            _LIVE["recording"] = False
            curve = list(_LIVE["recorded_curve"]) or ([[t, b] for t, b in f.tempo_curve] if f else [])
            beats = list(_LIVE["recorded_beats"]) or (list(f.beats) if f else [])
            return _live_snapshot({"recorded_map": _recorded_to_tempo_map(curve, beats)})
        if action == "to_map":
            curve = list(_LIVE["recorded_curve"]) or ([[t, b] for t, b in f.tempo_curve] if f else [])
            beats = list(_LIVE["recorded_beats"]) or (list(f.beats) if f else [])
            return _live_snapshot({"recorded_map": _recorded_to_tempo_map(curve, beats)})
        raise ValueError("record action must be 'start', 'stop', or 'to_map'")


def handle_live_stop(body: dict) -> dict:
    with _LIVE_LOCK:
        f: TF.CausalFollower | None = _LIVE.get("follower")
        curve = list(_LIVE["recorded_curve"]) or ([[t, b] for t, b in f.tempo_curve] if f else [])
        beats = list(_LIVE["recorded_beats"]) or (list(f.beats) if f else [])
        _LIVE["active"] = False
        _LIVE["recording"] = False
        recorded_map = _recorded_to_tempo_map(curve, beats) if curve else None
        return _live_snapshot({"recorded_map": recorded_map})


def handle_live_state() -> dict:
    with _LIVE_LOCK:
        return _live_snapshot()


# ------------------------------------------------------------------ unified HTTP dispatcher
def handle(method: str, path: str, body: dict | None = None):
    """Handle GET/POST /api/daw/tempo-map/* -> (status, payload) or None."""
    if not path.startswith("/api/daw/tempo-map/"):
        return None
    body = body if isinstance(body, dict) else {}
    try:
        if method == "GET":
            if path == "/api/daw/tempo-map/live/state":
                return 200, handle_live_state()
            return 404, {"error": "not found"}
        if method == "POST":
            if path == "/api/daw/tempo-map/first-file":
                return 200, handle_first_file(body)
            if path == "/api/daw/tempo-map/probe":
                return 200, handle_probe(body)
            if path == "/api/daw/tempo-map/analyze":
                return 200, handle_analyze(body)
            if path == "/api/daw/tempo-map/solve":
                return 200, handle_solve(body)
            if path == "/api/daw/tempo-map/click-preview":
                return 200, handle_click_preview(body)
            if path == "/api/daw/tempo-map/live/start":
                return 200, handle_live_start(body)
            if path == "/api/daw/tempo-map/live/config":
                return 200, handle_live_config(body)
            if path == "/api/daw/tempo-map/live/feed":
                return 200, handle_live_feed(body)
            if path == "/api/daw/tempo-map/live/record":
                return 200, handle_live_record(body)
            if path == "/api/daw/tempo-map/live/stop":
                return 200, handle_live_stop(body)
            return 404, {"error": "not found"}
        return 405, {"error": "method not allowed"}
    except (KeyError, TypeError, ValueError, FileNotFoundError) as e:
        return 400, {"error": str(e) or type(e).__name__}
    except Exception as e:
        if isinstance(e, (OSError, RuntimeError, EOFError)) or type(e).__module__.startswith(("soundfile", "audioread", "librosa")):
            return 400, {"error": f"that audio file could not be read ({str(e)[:160] or type(e).__name__})"}
        raise
