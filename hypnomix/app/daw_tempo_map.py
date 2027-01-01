"""Backend API for Desktop v2.3.0 Arrange Tempo Map (D3-c & D3-d):
  - Empty-project first-file analysis & existing-project non-destructive probe
  - Cached tempo_evidence.Evidence + sub-second tempo_solve.solve(ev, fixes)
  - --click / --unsure-click A/B preview rendering + chat A/B card (via chat_cards.add)
  - Causal real-time tempo follower controls (tight/relaxed, lock/freeze, record tempo map)

Routes (all under /api/daw/tempo-map/, authenticated by server.py):
  GET  /api/daw/tempo-map/phaseit/status report PhaseIt v1.0 optional backend readiness
  POST /api/daw/tempo-map/first-file     analyse first dropped file(s) for an empty project
  POST /api/daw/tempo-map/probe          lightweight BPM + sample-rate probe for existing-project drops
  POST /api/daw/tempo-map/analyze        compute & cache Evidence, run tempo_solve.solve (or backend='phaseit')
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
import math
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
from hypnomix.session import tempo_grid as TG
from hypnomix.session import tempo_solve as TS
from hypnomix.session import tempomap as TM

VALID_BACKENDS = TM.VALID_BACKENDS

AUDIO_EXTS = frozenset({
    ".wav", ".wave", ".aif", ".aiff", ".flac", ".mp3", ".ogg", ".m4a", ".aac", ".opus", ".caf", ".w64",
})

_CACHE_LOCK = threading.Lock()
_EVIDENCE_CACHE: collections.OrderedDict[str, dict] = collections.OrderedDict()
_MAX_CACHE = 12

_PREVIEW_LOCK = threading.Lock()
_PREVIEW_DIRS: list[Path] = []
_MAX_PREVIEW_DIRS = 8
_PREVIEW_PREFIX = "hypnomix-tempomap-preview-"      # the same words at mkdtemp below: Disk care's test reads them there
_PREVIEW_FILES = frozenset({"click.wav", "dry.wav", "unsure.wav"})
_ORPHAN_AGE_S = 24 * 3600.0
_SWEPT = False

_LIVE_LOCK = threading.Lock()                          # the live state: held for one block at a time, never for a file
_FEED_LOCK = threading.Lock()                          # one feed at a time (its blocks must not mix with another's); taken before _LIVE_LOCK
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


_CLIPS = ":clips"                                      # a key of clips where they sit: the first one's file alone is not that song


def _entry_of(body: dict) -> tuple[str, dict]:
    """The analysed audio a request goes on with: by its key, or read again from its one file."""
    key = str(body.get("key") or "").strip()
    entry = _cache_get(key) if key else None
    if entry is None:
        if not body.get("path") or key.endswith(_CLIPS):
            raise ValueError("analyze the audio first so the tempo map can re-solve quickly")
        p = _resolve_audio_path(body.get("path"), session_dir=body.get("session_dir") or body.get("session"))
        key, entry = _ensure_single_evidence(p)
    return key, entry


def _file_sig(p: Path) -> str:
    st = p.stat()
    raw = f"file:{p}:{st.st_mtime_ns}:{st.st_size}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _tracks_sig(specs: list[dict], guide: str | None) -> str:
    parts = [f"tracks:{guide or ''}"]
    for c in specs:
        files = ",".join(f"{p}:{p.stat().st_mtime_ns}:{p.stat().st_size}" for p in c["paths"])
        parts.append(f"{c['row']}:{c['name']}:{files}:{c['start']:.4f}:{c['offset']:.4f}:{c['length']:.4f}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16] + _CLIPS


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


def phaseit_status() -> dict:
    """Report optional PhaseIt v1.0 backend readiness without touching the network."""
    try:
        from hypnomix.session import phaseit_grid as PG
        st = PG.phaseit_available()
        if isinstance(st, dict):
            return dict({"ok": True, "available": bool(st.get("ready", False))}, **st)
        return {"ok": True, "available": bool(st), "ready": bool(st)}
    except ImportError:
        return {
            "ok": True,
            "available": False,
            "ready": False,
            "onnxruntime": False,
            "model_present": False,
            "reason": "PhaseIt grid is not installed in this build.",
        }
    except Exception as e:
        return {
            "ok": True,
            "available": False,
            "ready": False,
            "onnxruntime": False,
            "model_present": False,
            "reason": f"PhaseIt grid check failed: {e}",
        }


def _normalize_backend(body: dict) -> str:
    raw = body.get("backend")
    if raw is None or str(raw).strip() == "":
        return "auto"
    val = str(raw).strip().lower()
    if val not in VALID_BACKENDS:
        raise ValueError(f"backend must be one of {', '.join(VALID_BACKENDS)} (got {raw!r})")
    return val


def _should_use_phaseit(backend: str, body: dict) -> bool:
    if backend == "phaseit":
        return True
    if backend == "auto" and bool(body.get("phaseit_opt_in", False)):
        return bool(phaseit_status().get("ready", False))
    return False


def _solve(entry: dict, fixes: list, ev=None) -> dict:
    """tempo_solve on an entry, counted from 0:00 when its audio starts there exactly on a beat (tempo_grid.on_bar_one)."""
    if ev is None and entry.get("ev") is None:
        if entry.get("phaseit_res") is not None and not fixes:
            res = dict(entry["phaseit_res"])
            return res if entry.get("late") else TG.on_bar_one(res)
        if entry.get("tracks"):
            entry["ev"] = TE.from_tracks(entry["tracks"])
        elif entry.get("path"):
            entry["ev"] = TS._evidence_for_file(str(entry["path"]), separate=False)
        else:
            raise ValueError("analyze the audio first so the tempo map can re-solve quickly")
    res = TS.solve(ev if ev is not None else entry["ev"], fixes=fixes)
    res.setdefault("backend", "dsp")
    return res if entry.get("late") else TG.on_bar_one(res)


def _on_session(res: dict) -> dict:
    """The solved map with what puts it on a session (engine_points for tempo_set_points, engine_meters for
    tempo_set_meter) and with the bar numbers the session then has: a pickup or an intro before the first downbeat takes
    bars of its own, and so does a free passage."""
    grid = TG.build(res)
    real = [b for b in (res.get("bars") or []) if b.get("kind") == "bar"]
    new = {b.get("index"): n for b, n in zip(real, grid["numbers"])}
    pickup = max(1, grid["first_bar"] - 1)
    num = lambda i: new.get(i, pickup if i else i)
    renumber = lambda rows, key="bar": [dict(x, **{key: num(x[key])}) if key in x else dict(x) for x in rows or []]
    out = dict(res)
    out["bars"] = renumber(res.get("bars"), "index")
    for key in ("beats", "meters", "alternatives", "daw_points"):
        out[key] = renumber(res.get(key))
    conf = dict(res.get("confidence") or {})
    conf["unsure_bars"] = [num(i) for i in conf.get("unsure_bars") or []]
    out["confidence"] = conf
    out["engine_points"], out["engine_meters"] = grid["points"], grid["meters"]
    return out


def _pack_solution(key: str, entry: dict, res: dict, fixes: list, solve_ms: float) -> dict:
    out = _on_session(res)
    real_bars = [b for b in out["bars"] if b.get("kind") == "bar"]
    bar1_s = real_bars[0]["start"] if real_bars else (res["beats"][0]["t"] if res.get("beats") else 0.0)
    meter = [real_bars[0]["num"], real_bars[0]["den"]] if real_bars else [4, 4]
    out.update({
        "key": key,
        "path": entry.get("path") or "",
        "name": entry.get("name") or "",
        "bar1_s": round(float(bar1_s), 4),
        "meter": meter,
        "mode": "steady" if TS.is_steady(res) else "follow",
        "fixes": fixes,
        "solve_ms": round(float(solve_ms), 1),
        "backend": str(res.get("backend") or entry.get("backend") or "dsp"),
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


def _seconds_of(item: dict, name: str, lo: float = 0.0) -> float:
    try:
        v = float(item.get(name) or 0.0)
    except (TypeError, ValueError, OverflowError):
        v = math.nan
    if not (-36000.0 <= v <= 360000.0):                  # NaN and infinity fail this too
        raise ValueError(f"{name} must be a number of seconds")
    return max(lo, v)


def _ensure_clips_evidence(items: list, sess, guide=None) -> tuple[str, dict]:
    """Evidence for clips where they sit in the session: [{path, name, start, offset, length, track}], in seconds. The clips
    of one track make one row; `offset` is where in its file a clip begins, `length` 0 is all that follows. `paths` are the
    files of a clip whose channels are kept in a file each, as the engine keeps an imported stereo file."""
    specs = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError("each track entry must be an object")
        files = item.get("paths")
        files = files[:2] if isinstance(files, list) and files else [item.get("path")]
        files = [_resolve_audio_path(f, session_dir=sess) for f in files]
        name = str(item.get("name") or files[0].stem or f"Track {idx + 1}")
        start, offset = _seconds_of(item, "start", lo=-36000.0), _seconds_of(item, "offset")
        length = _seconds_of(item, "length")
        if start < 0:                                    # what would play before 0:00 is not heard
            offset, start, length = offset - start, 0.0, (max(0.01, length + start) if length else 0.0)
        specs.append(dict(paths=files, name=name, start=start, offset=offset, length=length, row=str(item.get("track") or f"#{idx}")))
    key = _tracks_sig(specs, guide)
    entry = _cache_get(key)
    if entry is None:
        rows: dict[str, list] = {}
        for c in specs:
            chans = [TE.read_mono(str(p), start=c["offset"], seconds=c["length"] or None)[0] for p in c["paths"]]
            y = chans[0] if len(chans) == 1 else np.mean([z[:min(map(len, chans))] for z in chans], axis=0, dtype=np.float32)
            rows.setdefault(c["row"], []).append((c["name"], y, c["start"]))
        loaded = []
        for clips in rows.values():
            name, y, at = clips[0]
            if len(clips) > 1:
                at = min(c[2] for c in clips)
                whole = np.zeros(max(int(round((c[2] - at) * TE.SR)) + len(c[1]) for c in clips), dtype=np.float32)
                for _, z, t in clips:
                    a = int(round((t - at) * TE.SR))
                    whole[a:a + len(z)] += z
                y = whole
            loaded.append((name, y, at))
        ev = TE.from_tracks(loaded, guide=guide)
        entry = {
            "ev": ev,
            "path": str(specs[0]["paths"][0]),
            "name": loaded[0][0] if len(loaded) == 1 else f"{len(loaded)} tracks",
            "tracks": loaded,
            "late": min(at for _, _, at in loaded) > 0.001,
            "meta": {"sample_rate": TE.SR, "duration_s": round(ev.dur, 4), "channels": 1},
        }
        _cache_put(key, entry)
    return key, entry


def _choose_best_first_file(paths: list[Path], rank: list | None = None) -> tuple[Path, str, dict]:
    """For multiple files dropped into an empty set, choose the longest / most rhythmic file. rank: gets the others,
    the most rhythmic one first."""
    if len(paths) == 1:
        key, entry = _ensure_single_evidence(paths[0])
        return paths[0], key, entry

    best = None
    scores: list[tuple[float, Path]] = []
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
            scores.append((score, p))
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
    if rank is not None:
        rank += [p for _, p in sorted(scores, key=lambda x: -x[0]) if p != best]
    key, entry = _ensure_single_evidence(best)
    return best, key, entry


def _click_of(others: list[Path]) -> tuple[float, float] | None:
    """The one tempo another part of the song keeps, and where one of its beats is; None: people played without a click, or
    nobody can tell."""
    for p in others[:3]:
        try:
            res = _solve(_ensure_single_evidence(p)[1], [])
        except Exception:                                  # not a part to count by
            continue
        if res.get("steady") and len(res.get("beats") or []) >= 16:
            return float(res["bpm"]), float(res["beats"][0]["t"])
    return None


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
    backend = _normalize_backend(body)
    opt_in = bool(body.get("phaseit_opt_in", False))
    others: list[Path] = []
    chosen, key, entry = _choose_best_first_file(paths, others)
    meta = entry.get("meta") or _audio_meta(chosen)
    starts = body.get("starts")                          # where each file was dropped, in seconds
    at = {"start": starts[paths.index(chosen)]} if isinstance(starts, list) and len(starts) == len(paths) else body
    start = _seconds_of(at, "start")
    if start > 0.001:
        quick = False
        key, entry = _ensure_clips_evidence([{"path": str(chosen), "name": chosen.name, "start": start}], sess)
    t0 = time.perf_counter()
    if _should_use_phaseit(backend, body):
        audio_input = entry["tracks"] if entry.get("tracks") else chosen
        detected = TM.detect_tempo_map(audio_input, backend=backend, phaseit_opt_in=opt_in)
        res = detected["map"]
        if not entry.get("late"):
            res = TG.on_bar_one(res)
    elif quick and entry["ev"].dur > 50.0:
        res = _solve(entry, [], ev=TE.evidence(str(chosen), start=0.0, seconds=45.0))
    else:
        res = _solve(entry, [])
    if others and not res.get("steady") and res.get("backend", "dsp") == "dsp":
        click = _click_of(others)
        if click:
            res = TG.on_click(res, *click)
    solve_ms = (time.perf_counter() - t0) * 1000.0
    packed = _pack_solution(key, entry, res, [], solve_ms)
    return {
        "version": TS.SCHEMA_VERSION,
        "key": key,
        "backend": packed["backend"],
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
    """POST /api/daw/tempo-map/analyze -> compute & cache Evidence, solve tempo map (DSP or optional PhaseIt)."""
    sess = body.get("session_dir") or body.get("session")
    fixes = TS._norm_fixes(body.get("fixes"))
    separate = bool(body.get("separate", False))
    guide = body.get("guide")
    backend = _normalize_backend(body)
    opt_in = bool(body.get("phaseit_opt_in", False))

    raw_tracks = body.get("tracks")
    if _should_use_phaseit(backend, body):
        t0 = time.perf_counter()
        if isinstance(raw_tracks, list) and raw_tracks:
            key, entry = _ensure_clips_evidence(raw_tracks, sess, guide)
            audio_input = entry["tracks"]
        else:
            p = _resolve_audio_path(body.get("path"), session_dir=sess)
            audio_input = p
            key = _file_sig(p) + ":phaseit"
            entry = {
                "ev": None,
                "path": str(p),
                "name": p.name,
                "tracks": None,
                "meta": _audio_meta(p),
                "backend": "phaseit",
            }
        meter_override = None
        for fx in fixes:
            if fx.get("kind") == "meter":
                meter_override = (int(fx["num"]), int(fx["den"]))
        detected = TM.detect_tempo_map(
            audio_input,
            meter=meter_override,
            fixes=fixes or None,
            guide=guide,
            separate=separate,
            backend=backend,
            phaseit_opt_in=opt_in,
        )
        res = detected["map"]
        entry["phaseit_res"] = res
        entry["backend"] = res.get("backend", "dsp")
        _cache_put(key, entry)
        if not entry.get("late"):
            res = TG.on_bar_one(res)
        solve_ms = (time.perf_counter() - t0) * 1000.0
        return _pack_solution(key, entry, res, fixes, solve_ms)

    if isinstance(raw_tracks, list) and raw_tracks:
        key, entry = _ensure_clips_evidence(raw_tracks, sess, guide)
    else:
        p = _resolve_audio_path(body.get("path"), session_dir=sess)
        key, entry = _ensure_single_evidence(p, separate=separate)

    t0 = time.perf_counter()
    res = _solve(entry, fixes)
    solve_ms = (time.perf_counter() - t0) * 1000.0
    return _pack_solution(key, entry, res, fixes, solve_ms)


def handle_solve(body: dict) -> dict:
    """POST /api/daw/tempo-map/solve -> fast sub-second re-solve using cached Evidence + user fixes."""
    key, entry = _entry_of(body)
    fixes = TS._norm_fixes(body.get("fixes"))
    t0 = time.perf_counter()
    res = _solve(entry, fixes)
    solve_ms = (time.perf_counter() - t0) * 1000.0
    return _pack_solution(key, entry, res, fixes, solve_ms)


def _prune_preview_dirs() -> None:
    while len(_PREVIEW_DIRS) > _MAX_PREVIEW_DIRS:
        old = _PREVIEW_DIRS.pop(0)
        shutil.rmtree(old, ignore_errors=True)
    sweep_orphan_previews()


def sweep_orphan_previews(max_age_s: float = _ORPHAN_AGE_S) -> int:
    """Remove preview folders an earlier run of the app left in the temp folder; returns how many went.

    Only a real folder (never a link) directly in the temp folder, with our prefix, owned by this user, holding nothing
    but our own preview WAVs, not one this process made, and untouched for max_age_s: another copy of the app may be
    playing from a newer one."""
    gone = 0
    mine = {str(p) for p in _PREVIEW_DIRS}
    uid = os.getuid() if hasattr(os, "getuid") else None
    try:
        found = list(os.scandir(tempfile.gettempdir()))
    except OSError:
        return 0
    for d in found:
        try:
            if not d.name.startswith(_PREVIEW_PREFIX) or d.path in mine or d.is_symlink() or not d.is_dir(follow_symlinks=False):
                continue
            st = d.stat(follow_symlinks=False)
            if (uid is not None and st.st_uid != uid) or time.time() - st.st_mtime < max_age_s:
                continue
            if not set(os.listdir(d.path)) <= _PREVIEW_FILES:
                continue
            shutil.rmtree(d.path, ignore_errors=True)
            gone += not os.path.exists(d.path)
        except OSError:
            continue
    return gone


def _sweep_once() -> None:
    """The first tempo-map request after the app starts clears what an earlier run left behind."""
    global _SWEPT
    with _PREVIEW_LOCK:
        if not _SWEPT:
            _SWEPT = True
            sweep_orphan_previews()


def preview_audio_file(name: str | None) -> Path | None:
    """Validate a preview audio path strictly inside hypnomix-tempomap-preview-* under tempdir."""
    if not name or not isinstance(name, str):
        return None
    try:
        f = Path(name).resolve()
        tmp = Path(tempfile.gettempdir()).resolve()
        if (
            f.suffix.lower() == ".wav"
            and f.name in _PREVIEW_FILES
            and f.parent.parent == tmp
            and f.parent.name.startswith(_PREVIEW_PREFIX)
            and f.is_file()
        ):
            return f
    except (OSError, ValueError, TypeError):
        pass
    return None


def _parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """(first, last) byte of a single-range header; None to send the whole file (no header, or one RFC 9110 says to
    ignore: another unit, several ranges, not well formed). ValueError when it asks for nothing the file has."""
    m = re.fullmatch(r"\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*", header or "", re.IGNORECASE | re.ASCII)
    if not m or not (m.group(1) or m.group(2)):
        return None
    if not m.group(1):                                # the last n bytes
        n = int(m.group(2))
        if n == 0 or size == 0:
            raise ValueError("range not satisfiable")
        return max(0, size - n), size - 1
    first = int(m.group(1))
    last = int(m.group(2)) if m.group(2) else size - 1
    if m.group(2) and last < first:
        return None
    if first >= size:
        raise ValueError("range not satisfiable")
    return first, min(last, size - 1)


def preview_audio_response(name: str | None, range_header: str | None = None) -> tuple[int, bytes | dict, str, dict]:
    """GET /api/daw/tempo-map/audio -> (status, body, content type, headers), with HTTP Range: 200 whole, 206 a part,
    416 nothing there, 404 not a preview. Only the bytes asked for are read, so seeking in a long preview is cheap."""
    f = preview_audio_file(name)
    if f is None:
        return 404, {"error": "that click preview is gone: press Check with click again"}, "application/json", {}
    with open(f, "rb") as fh:
        size = os.fstat(fh.fileno()).st_size
        try:
            part = _parse_range(range_header, size)
        except ValueError:
            return 416, b"", "audio/wav", {"Accept-Ranges": "bytes", "Content-Range": f"bytes */{size}"}
        if part is None:
            return 200, fh.read(), "audio/wav", {"Accept-Ranges": "bytes"}
        first, last = part
        fh.seek(first)
        return 206, fh.read(last - first + 1), "audio/wav", {
            "Accept-Ranges": "bytes", "Content-Range": f"bytes {first}-{last}/{size}"}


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
    key, entry = _entry_of(body)
    fixes = TS._norm_fixes(body.get("fixes"))
    res = _on_session(_solve(entry, fixes))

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

    td = Path(tempfile.mkdtemp(prefix="hypnomix-tempomap-preview-"))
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
                "engine_points": res["engine_points"],
                "engine_meters": res["engine_meters"],
            }
            if rng:
                card_data["range"] = rng

            def _on_click_card(card, action, value):
                if action == "apply":
                    # the page puts the map on the session, not this: it says there what it did, or why it could not
                    return {"state": "done", "result": "Approved. Arrange puts this tempo map on the open session and says there when it is done."}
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
        "engine_points": res["engine_points"],
        "engine_meters": res["engine_meters"],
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
    return _on_session(res_like)


def _live_number(body: dict, name: str, default: float, lo: float, hi: float) -> float:
    """A finite number in range from the request, or ValueError in plain words (0, NaN and "abc" are not "use the default")."""
    v = body.get(name)
    if v is None:
        return default
    try:
        n = float(v) if not isinstance(v, bool) else math.nan
    except (TypeError, ValueError, OverflowError):
        n = math.nan
    if not (lo <= n <= hi):                           # NaN and infinity fail this too
        raise ValueError(f"{name} must be a number from {lo:g} to {hi:g}")
    return n


def _live_sr(body: dict) -> int:
    return int(_live_number(body, "sr", 44100, 8000, 192000))


def handle_live_start(body: dict) -> dict:
    feel = str(body.get("feel") or "tight").strip().lower()
    if feel not in TF.FEEL_PRESETS:
        raise ValueError("feel must be 'tight' or 'relaxed'")
    sr = _live_sr(body)
    min_bpm = _live_number(body, "min_bpm", 60.0, 20, 400)
    max_bpm = _live_number(body, "max_bpm", 185.0, 20, 400)
    if min_bpm >= max_bpm:
        raise ValueError("min_bpm must be lower than max_bpm")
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


def _feed_block(f: TF.CausalFollower, block: np.ndarray) -> bool:
    """One block into the follower, under the lock; False when it is not the live one any more (started again, stopped)."""
    with _LIVE_LOCK:
        if _LIVE["follower"] is not f or not _LIVE["active"]:
            return False
        n_curve, n_beats = len(f.tempo_curve), len(f.beats)
        f.process(block)
        if _LIVE["recording"]:
            _LIVE["recorded_curve"].extend([round(float(t), 4), round(float(b), 3)] for t, b in f.tempo_curve[n_curve:])
            _LIVE["recorded_beats"].extend(round(float(t), 4) for t in f.beats[n_beats:])
        return True


def handle_live_feed(body: dict) -> dict:
    """Samples, or a whole file, into the follower. The file is read and resampled without the lock and fed block by block,
    so the page's live state, lock and stop are answered while it runs."""
    if not body.get("path") and not isinstance(body.get("samples"), list):
        raise ValueError("pass 'samples' or 'path' to feed the live follower")
    with _FEED_LOCK:
        return _feed(body)


def _feed(body: dict) -> dict:
    path, samples = body.get("path"), body.get("samples")
    with _LIVE_LOCK:
        f: TF.CausalFollower | None = _LIVE.get("follower")
        if not _LIVE["active"] or f is None:
            feel = str(body.get("feel") or _LIVE.get("feel") or "tight").strip().lower()
            if feel not in TF.FEEL_PRESETS:
                raise ValueError("feel must be 'tight' or 'relaxed'")
            f = TF.CausalFollower(sr=_live_sr(body), feel=feel)
            _LIVE.update({"follower": f, "active": True, "feel": feel})
        n_curve = len(f.tempo_curve)

    if path:
        block_size = int(_live_number(body, "block_size", 512, 1, 1 << 20))
        block_size = max(128, min(4096, block_size))
        p = _resolve_audio_path(path, session_dir=body.get("session_dir"))
        y, sr = sf.read(str(p), always_2d=True, dtype="float32")
        mono = np.nan_to_num(y.mean(axis=1), nan=0.0, posinf=0.0, neginf=0.0)
        if sr != f.sr and len(mono):
            from scipy.signal import resample_poly
            g = int(np.gcd(int(sr), int(f.sr)))
            mono = resample_poly(mono, int(f.sr) // g, int(sr) // g).astype(np.float32)
        blocks = (mono[a:a + block_size] for a in range(0, len(mono), block_size))
    else:
        blocks = iter([np.nan_to_num(np.asarray(samples, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)])

    live = True
    for block in blocks:
        live = _feed_block(f, block)
        if not live:
            break
    with _LIVE_LOCK:
        if live and _LIVE["follower"] is f and _LIVE["recording"] and len(f.tempo_curve) == n_curve:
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
    _sweep_once()
    try:
        if method == "GET":
            if path == "/api/daw/tempo-map/live/state":
                return 200, handle_live_state()
            if path == "/api/daw/tempo-map/phaseit/status":
                return 200, phaseit_status()
            return 404, {"error": "not found"}
        if method == "POST":
            if path in ("/api/daw/tempo-map/phaseit/status", "/api/daw/tempo-map/live/state"):
                return 405, {"ok": False, "error": f"use GET for {path}"}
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
        if isinstance(e, RuntimeError) and ("phaseit" in str(e).lower() or "onnxruntime" in str(e).lower()):
            return 400, {"error": str(e)}
        if isinstance(e, (OSError, RuntimeError, EOFError)) or type(e).__module__.startswith(("soundfile", "audioread", "librosa")):
            return 400, {"error": f"that audio file could not be read ({str(e)[:160] or type(e).__name__})"}
        raise
