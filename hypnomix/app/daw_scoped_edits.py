"""Bar-marked scoped AI edits for HypnoDAW.

Provides a clean-room, non-destructive workflow for Ask AI About Selection:
- Scope normalization: ``moment`` (default: selected tracks + marked bars),
  ``track`` (selected tracks across full song), and ``song`` (explicit user opt-in only).
- Dry-lane reach check: compares session snapshots before and after an AI edit and
  flags any change outside allowed tracks or marked bar boundaries (with mono-note
  release-tail tolerance at the boundary).
- Before/After & Try 3 variant ledger: stores lightweight snapshots in memory and
  optionally in an atomic scratch JSON file confined strictly inside the session folder.
- HTTP route handlers (``handle_get`` / ``handle_post``) ready to mount in ``daw.py``.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

VALID_SCOPES = ("moment", "track", "song")
MAX_VARIANTS = 3
MAX_UNDONE = 20
DEFAULT_BEATS_PER_BAR = 4.0
DEFAULT_TAIL_TOLERANCE_BEATS = 0.5
_EPS = 1e-6

_SCRATCH_DIR_NAME = ".hypnomix"
_SCRATCH_FILE_NAME = "scoped_edits.json"

_EPHEMERAL_SESSION_KEYS = frozenset({
    "dirty", "meter", "meters", "playhead", "transport", "timestamp",
    "updated_at", "selection", "ui", "view", "scroll", "zoom",
})
_EPHEMERAL_TRACK_KEYS = frozenset({
    "meter", "meters", "selected", "height", "expanded", "dirty",
    "timestamp", "ui", "armed_preview",
})
_EPHEMERAL_CLIP_KEYS = frozenset({
    "selected", "dirty", "ui", "waveform", "peaks", "timestamp",
})
_EPHEMERAL_NOTE_KEYS = frozenset({
    "selected", "ui",
})
_SESSION_PARAM_KEYS = ("tempo", "key", "scale", "meter", "sig", "time_signature")
_TRACK_GLOBAL_PARAM_KEYS = ("name", "faderDb", "fader_db", "gain", "pan", "mute", "solo", "arm", "devices", "sends")

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
_MARK_ID_PREFIX = "mark"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_text(value: Any, max_len: int = 160) -> str:
    text = re.sub(r"[\r\n\t]+", " ", str(value or "")).strip()
    return text[:max_len]


def _to_float(value: Any, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num or num in (float("inf"), float("-inf")):
        return default
    return num


def _to_int(value: Any, default: int | None = None) -> int | None:
    if value is None or value == "":
        return default
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _unique_strings(items: Any, *, field: str = "id") -> list[str]:
    if items is None:
        return []
    if isinstance(items, str):
        items = [s.strip() for s in items.split(",") if s.strip()]
    elif not isinstance(items, (list, tuple, set)):
        items = [items]
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, dict):
            raw = item.get(field)
            if raw is None and field == "id":
                raw = item.get("track_id")
        else:
            raw = item
        s = _clean_text(raw, 96)
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def normalize_scope(spec: Any = None) -> dict[str, Any]:
    """Normalize and validate a scoped-edit contract.

    Supported modes:
    - ``moment`` (default): selected tracks + marked bar range only.
    - ``track``: selected tracks across the full song.
    - ``song``: whole song, allowed only with explicit user opt-in
      (``explicit_opt_in=True``, ``song_opt_in=True``, or ``confirm_song=True``).
    """
    if spec is None:
        raw: dict[str, Any] = {}
    elif isinstance(spec, str):
        raw = {"mode": spec}
    elif isinstance(spec, dict):
        raw = dict(spec)
    else:
        raise ValueError("scope must be an object or scope mode name")

    mode_raw = str(raw.get("mode") or raw.get("scope") or "moment").strip().lower()
    if mode_raw not in VALID_SCOPES:
        raise ValueError(f"Unsupported scope mode '{mode_raw}'. Expected one of: {', '.join(VALID_SCOPES)}")

    explicit_opt_in = bool(
        raw.get("explicit_opt_in")
        or raw.get("song_opt_in")
        or raw.get("confirm_song")
    )
    if mode_raw == "song" and not explicit_opt_in:
        raise ValueError("Whole-song scope requires explicit user opt-in (explicit_opt_in=True)")

    beats_per_bar = _to_float(raw.get("beats_per_bar"), DEFAULT_BEATS_PER_BAR)
    if beats_per_bar <= 0.0 or beats_per_bar > 32.0:
        raise ValueError("beats_per_bar must be between 0 and 32")

    tail_tol = _to_float(raw.get("tail_tolerance_beats"), DEFAULT_TAIL_TOLERANCE_BEATS)
    if tail_tol < 0.0 or tail_tol > beats_per_bar:
        raise ValueError("tail_tolerance_beats must be between 0 and one bar")

    track_ids = _unique_strings(raw.get("track_ids") if raw.get("track_ids") is not None else raw.get("tracks"), field="id")
    if not track_ids and raw.get("track_id"):
        track_ids = _unique_strings([raw.get("track_id")], field="id")

    track_names = _unique_strings(raw.get("track_names"), field="name")
    if not track_names and isinstance(raw.get("tracks"), list):
        track_names = _unique_strings(
            [t.get("name") for t in raw["tracks"] if isinstance(t, dict) and t.get("name")],
            field="name",
        )
    if not track_names and raw.get("track_name"):
        track_names = _unique_strings([raw.get("track_name")], field="name")

    start_bar: int | None = _to_int(raw.get("start_bar"))
    end_bar: int | None = _to_int(raw.get("end_bar"))
    start_beat_raw = raw.get("start_beat")
    end_beat_raw = raw.get("end_beat")

    start_beat: float | None = None
    end_beat: float | None = None

    if mode_raw == "moment":
        if start_bar is None and start_beat_raw is not None:
            sb_f = max(0.0, _to_float(start_beat_raw, 0.0))
            start_bar = int(sb_f // beats_per_bar) + 1
        if start_bar is None:
            start_bar = 1
        if start_bar < 1:
            raise ValueError("start_bar must be >= 1")

        if end_bar is None and end_beat_raw is not None:
            eb_f = max(0.0, _to_float(end_beat_raw, beats_per_bar))
            end_bar = max(start_bar, int((eb_f - _EPS) // beats_per_bar) + 1)
        if end_bar is None:
            end_bar = start_bar
        if end_bar < start_bar:
            raise ValueError("end_bar must be >= start_bar")

        start_beat = (
            max(0.0, _to_float(start_beat_raw, (start_bar - 1) * beats_per_bar))
            if start_beat_raw is not None
            else (start_bar - 1) * beats_per_bar
        )
        end_beat = (
            _to_float(end_beat_raw, end_bar * beats_per_bar)
            if end_beat_raw is not None
            else end_bar * beats_per_bar
        )
        if end_beat <= start_beat:
            raise ValueError("end_beat must be greater than start_beat")
    else:
        if start_bar is not None and start_bar < 1:
            raise ValueError("start_bar must be >= 1")
        if end_bar is not None and start_bar is not None and end_bar < start_bar:
            raise ValueError("end_bar must be >= start_bar")
        if start_beat_raw is not None:
            start_beat = max(0.0, _to_float(start_beat_raw, 0.0))
        if end_beat_raw is not None:
            end_beat = max(0.0, _to_float(end_beat_raw, 0.0))

    if mode_raw == "song":
        label = "Whole Song (explicit opt-in)"
    elif mode_raw == "track":
        t_desc = ", ".join(track_names or track_ids) if (track_names or track_ids) else "Selected tracks"
        label = f"Track · {t_desc}"
    else:
        bar_desc = f"Bar {start_bar}" if start_bar == end_bar else f"Bars {start_bar}-{end_bar}"
        t_desc = ", ".join(track_names or track_ids) if (track_names or track_ids) else "Marked section"
        label = f"Moment · {bar_desc} · {t_desc}"

    return {
        "mode": mode_raw,
        "track_ids": track_ids,
        "track_names": track_names,
        "start_bar": start_bar,
        "end_bar": end_bar,
        "start_beat": round(start_beat, 6) if start_beat is not None else None,
        "end_beat": round(end_beat, 6) if end_beat is not None else None,
        "beats_per_bar": round(beats_per_bar, 6),
        "tail_tolerance_beats": round(tail_tol, 6),
        "explicit_opt_in": explicit_opt_in if mode_raw == "song" else False,
        "label": label,
    }


def _strip_ephemeral(obj: Any, ephemeral_keys: frozenset[str]) -> Any:
    if isinstance(obj, dict):
        return {
            k: _round_primitives(v)
            for k, v in obj.items()
            if k not in ephemeral_keys
        }
    return _round_primitives(obj)


def _round_primitives(obj: Any) -> Any:
    if isinstance(obj, float):
        return round(obj, 6)
    if isinstance(obj, dict):
        return {k: _round_primitives(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_round_primitives(v) for v in obj]
    return obj


def _lightweight_snapshot(state: Any) -> dict[str, Any]:
    """Return a clean, deep-copied, JSON-safe snapshot of session state."""
    if not isinstance(state, dict):
        return {"tracks": []}
    out: dict[str, Any] = {}
    for k, v in state.items():
        if k in _EPHEMERAL_SESSION_KEYS:
            continue
        if k == "tracks" and isinstance(v, list):
            tracks_clean = []
            for tr in v:
                if not isinstance(tr, dict):
                    continue
                tcopy = {tk: copy.deepcopy(tv) for tk, tv in tr.items() if tk not in _EPHEMERAL_TRACK_KEYS}
                if isinstance(tcopy.get("clips"), list):
                    clips_clean = []
                    for clip in tcopy["clips"]:
                        if not isinstance(clip, dict):
                            continue
                        ccopy = {ck: copy.deepcopy(cv) for ck, cv in clip.items() if ck not in _EPHEMERAL_CLIP_KEYS}
                        if isinstance(ccopy.get("notes"), list):
                            ccopy["notes"] = [
                                {nk: nv for nk, nv in n.items() if nk not in _EPHEMERAL_NOTE_KEYS}
                                for n in ccopy["notes"]
                                if isinstance(n, dict)
                            ]
                        clips_clean.append(ccopy)
                    tcopy["clips"] = clips_clean
                tracks_clean.append(tcopy)
            out["tracks"] = tracks_clean
        else:
            out[k] = copy.deepcopy(v)
    if "tracks" not in out:
        out["tracks"] = []
    return out


def _canonical_json(obj: Any) -> str:
    return json.dumps(_round_primitives(obj), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _state_fingerprint(state: Any) -> str:
    snap = _lightweight_snapshot(state)
    return hashlib.sha256(_canonical_json(snap).encode("utf-8")).hexdigest()


def _track_key(track: dict[str, Any], index: int) -> str:
    tid = track.get("id")
    if tid is not None and str(tid).strip():
        return str(tid).strip()
    name = track.get("name")
    if name is not None and str(name).strip():
        return f"name:{str(name).strip()}"
    return f"idx:{index}"


def _clip_key(clip: dict[str, Any], index: int) -> str:
    cid = clip.get("id")
    if cid is not None and str(cid).strip():
        return str(cid).strip()
    return f"clip_idx:{index}"


def _clip_bounds(clip: dict[str, Any], beats_per_bar: float) -> tuple[float, float]:
    start = _to_float(clip.get("start"), 0.0)
    length = _to_float(clip.get("len", clip.get("length", clip.get("dur"))), beats_per_bar)
    if length < 0.0:
        length = 0.0
    return start, start + length


def _note_abs_span(note: dict[str, Any], clip_start: float) -> tuple[float, float]:
    if "t" in note:
        onset = clip_start + _to_float(note.get("t"), 0.0)
    elif "local_start" in note:
        onset = clip_start + _to_float(note.get("local_start"), 0.0)
    elif "start" in note:
        # In HypnoDAW clips, note.start is relative to clip start when note.t is absent
        onset = clip_start + _to_float(note.get("start"), 0.0)
    else:
        onset = clip_start
    dur = max(0.0, _to_float(note.get("len", note.get("dur", note.get("duration"))), 0.25))
    return onset, onset + dur


def _note_identity(note: dict[str, Any], clip_start: float) -> tuple[Any, ...]:
    onset, end = _note_abs_span(note, clip_start)
    pitch = _to_int(note.get("pitch", note.get("n")), 60)
    vel = _to_int(note.get("vel", note.get("velocity", note.get("v"))), 100)
    chan = _to_int(note.get("channel"), 1)
    return (round(onset, 5), round(end, 5), pitch, vel, chan)


def _beat_to_bar(beat: float, beats_per_bar: float) -> int:
    return max(1, int(max(0.0, beat) // beats_per_bar) + 1)


def _track_is_allowed(track: dict[str, Any], scope: dict[str, Any]) -> bool:
    mode = scope["mode"]
    if mode == "song":
        return True
    allowed_ids = set(scope.get("track_ids") or [])
    allowed_names = {n.lower() for n in (scope.get("track_names") or [])}
    if not allowed_ids and not allowed_names:
        # Moment scope over a bar range with no track filter allows editing any track inside those bars;
        # Track scope with no tracks specified is overly broad so default to disallowing edits unless specified.
        return mode == "moment"
    tid = str(track.get("id") or "").strip()
    tname = str(track.get("name") or "").strip().lower()
    return (bool(tid) and tid in allowed_ids) or (bool(tname) and tname in allowed_names)


def _automation_points(track: dict[str, Any]) -> list[tuple[str, float, float]]:
    pts: list[tuple[str, float, float]] = []
    auto = track.get("automation")
    if isinstance(auto, dict):
        for param, entries in sorted(auto.items()):
            if not isinstance(entries, list):
                continue
            for p in entries:
                if isinstance(p, dict):
                    b = _to_float(p.get("beat", p.get("t", p.get("x"))), 0.0)
                    val = _to_float(p.get("value", p.get("v", p.get("y"))), 0.0)
                    pts.append((str(param), round(b, 5), round(val, 5)))
    elif isinstance(auto, list):
        for idx, lane in enumerate(auto):
            if not isinstance(lane, dict):
                continue
            param = str(lane.get("param") or lane.get("name") or f"lane_{idx}")
            for p in lane.get("points") or []:
                if isinstance(p, dict):
                    b = _to_float(p.get("beat", p.get("t", p.get("x"))), 0.0)
                    val = _to_float(p.get("value", p.get("v", p.get("y"))), 0.0)
                    pts.append((param, round(b, 5), round(val, 5)))
    return sorted(pts)


def _check_midi_notes_in_range(
    before_notes: list[dict[str, Any]],
    after_notes: list[dict[str, Any]],
    clip_start: float,
    start_beat: float,
    end_beat: float,
    tail_tol: float,
    beats_per_bar: float,
    track_id: str,
    track_name: str,
    clip_label: str,
) -> list[dict[str, Any]]:
    violations: list[dict[str, Any]] = []
    before_set = [_note_identity(n, clip_start) for n in before_notes if isinstance(n, dict)]
    after_set = [_note_identity(n, clip_start) for n in after_notes if isinstance(n, dict)]

    # Multiset diff: match identical notes one-to-one so duplicates are accounted for accurately.
    before_remaining = list(before_set)
    added_or_changed: list[tuple[Any, ...]] = []
    for item in after_set:
        if item in before_remaining:
            before_remaining.remove(item)
        else:
            added_or_changed.append(item)
    removed_or_changed = before_remaining

    # Allow clean mono-note release-tail handoff when a pre-existing note that starts
    # before start_beat has its tail trimmed right at start_beat (same onset/pitch/vel/ch).
    unmatched_removed = list(removed_or_changed)
    unmatched_added: list[tuple[Any, ...]] = []
    for item in added_or_changed:
        onset, end, pitch, vel, chan = item
        matched_handoff = False
        if onset < start_beat - _EPS and abs(end - start_beat) <= tail_tol + _EPS:
            for rem in unmatched_removed:
                r_onset, r_end, r_pitch, r_vel, r_chan = rem
                if (
                    abs(r_onset - onset) <= _EPS
                    and r_pitch == pitch
                    and r_vel == vel
                    and r_chan == chan
                    and r_end >= start_beat - _EPS
                    and r_end <= start_beat + tail_tol + _EPS
                ):
                    unmatched_removed.remove(rem)
                    matched_handoff = True
                    break
        if not matched_handoff:
            unmatched_added.append(item)

    for onset, end, pitch, _vel, _chan in unmatched_removed:
        if onset < start_beat - _EPS or onset >= end_beat - _EPS:
            violations.append({
                "kind": "midi_out_of_range",
                "track_id": track_id,
                "track_name": track_name,
                "bar": _beat_to_bar(onset, beats_per_bar),
                "beat": round(onset, 4),
                "detail": (
                    f"Removed or altered MIDI note (pitch {pitch}) at Bar "
                    f"{_beat_to_bar(onset, beats_per_bar)} in '{clip_label}' outside marked bars."
                ),
            })

    for onset, end, pitch, _vel, _chan in unmatched_added:
        if onset < start_beat - _EPS or onset >= end_beat - _EPS:
            violations.append({
                "kind": "midi_out_of_range",
                "track_id": track_id,
                "track_name": track_name,
                "bar": _beat_to_bar(onset, beats_per_bar),
                "beat": round(onset, 4),
                "detail": (
                    f"Added or altered MIDI note (pitch {pitch}) at Bar "
                    f"{_beat_to_bar(onset, beats_per_bar)} in '{clip_label}' outside marked bars."
                ),
            })
        elif end > end_beat + tail_tol + _EPS:
            violations.append({
                "kind": "midi_out_of_range",
                "track_id": track_id,
                "track_name": track_name,
                "bar": _beat_to_bar(end, beats_per_bar),
                "beat": round(end, 4),
                "detail": (
                    f"MIDI note (pitch {pitch}) in '{clip_label}' extends past Bar "
                    f"{_beat_to_bar(end_beat - _EPS, beats_per_bar)} beyond release-tail tolerance."
                ),
            })

    return violations


def check_scope_reach(
    before_state: dict[str, Any] | None,
    after_state: dict[str, Any] | None,
    scope_spec: Any,
) -> dict[str, Any]:
    """Verify that all edits between ``before_state`` and ``after_state`` respect ``scope_spec``.

    Returns ``{"ok": bool, "mode": str, "violations": [...], "changed_tracks": [...], "summary": str}``.
    """
    scope = normalize_scope(scope_spec)
    before = _lightweight_snapshot(before_state)
    after = _lightweight_snapshot(after_state)
    mode = scope["mode"]
    beats_per_bar = scope["beats_per_bar"]
    tail_tol = scope["tail_tolerance_beats"]

    before_tracks = {_track_key(t, i): t for i, t in enumerate(before.get("tracks") or [])}
    after_tracks = {_track_key(t, i): t for i, t in enumerate(after.get("tracks") or [])}

    changed_tracks: list[str] = []
    for key in sorted(set(before_tracks) | set(after_tracks)):
        if _canonical_json(before_tracks.get(key)) != _canonical_json(after_tracks.get(key)):
            tr = after_tracks.get(key) or before_tracks.get(key) or {}
            changed_tracks.append(str(tr.get("id") or tr.get("name") or key))

    if mode == "song":
        return {
            "ok": True,
            "mode": "song",
            "violations": [],
            "changed_tracks": changed_tracks,
            "summary": "Whole-song scope active (explicit opt-in) — all session changes permitted.",
        }

    violations: list[dict[str, Any]] = []

    # 1. Session-wide parameters cannot change in moment or track scope.
    for skey in _SESSION_PARAM_KEYS:
        if _canonical_json(before.get(skey)) != _canonical_json(after.get(skey)):
            violations.append({
                "kind": "session_param",
                "track_id": "",
                "track_name": "Session",
                "bar": None,
                "beat": None,
                "detail": f"Session parameter '{skey}' changed outside whole-song scope.",
            })

    # 2. Check added, removed, or modified tracks.
    for key in sorted(set(before_tracks) | set(after_tracks)):
        bt = before_tracks.get(key)
        at = after_tracks.get(key)
        if _canonical_json(bt) == _canonical_json(at):
            continue

        ref_track = at or bt or {}
        tid = str(ref_track.get("id") or key)
        tname = str(ref_track.get("name") or tid)

        if bt is None:
            if not _track_is_allowed(at, scope):
                violations.append({
                    "kind": "track_added",
                    "track_id": tid,
                    "track_name": tname,
                    "bar": None,
                    "beat": None,
                    "detail": f"Added track '{tname}' outside allowed {mode} scope.",
                })
                continue
            if mode == "moment":
                start_beat = scope["start_beat"]
                end_beat = scope["end_beat"]
                for ci, clip in enumerate(at.get("clips") or []):
                    cs, ce = _clip_bounds(clip, beats_per_bar)
                    if cs < start_beat - _EPS or ce > end_beat + tail_tol + _EPS:
                        violations.append({
                            "kind": "clip_out_of_range",
                            "track_id": tid,
                            "track_name": tname,
                            "bar": _beat_to_bar(cs if cs < start_beat else ce, beats_per_bar),
                            "beat": round(cs if cs < start_beat else ce, 4),
                            "detail": f"Clip '{clip.get('name') or _clip_key(clip, ci)}' on '{tname}' extends outside marked bars.",
                        })
            continue

        if at is None:
            violations.append({
                "kind": "track_removed",
                "track_id": tid,
                "track_name": tname,
                "bar": None,
                "beat": None,
                "detail": f"Removed track '{tname}' outside allowed {mode} scope.",
            })
            continue

        if not _track_is_allowed(at, scope):
            violations.append({
                "kind": "track_out_of_scope",
                "track_id": tid,
                "track_name": tname,
                "bar": None,
                "beat": None,
                "detail": f"Modified track '{tname}' which is outside the selected {mode} scope.",
            })
            continue

        # In track scope, any edit inside an allowed track is permitted.
        if mode == "track":
            continue

        # Moment scope on an allowed track: verify every change stays inside [start_beat, end_beat].
        start_beat = scope["start_beat"]
        end_beat = scope["end_beat"]

        # 2a. Track-wide parameters affect the entire timeline, so flag changes during moment scope.
        for pkey in _TRACK_GLOBAL_PARAM_KEYS:
            if _canonical_json(bt.get(pkey)) != _canonical_json(at.get(pkey)):
                violations.append({
                    "kind": "track_param_out_of_scope",
                    "track_id": tid,
                    "track_name": tname,
                    "bar": None,
                    "beat": None,
                    "detail": f"Track-wide parameter '{pkey}' on '{tname}' changed during a bar-marked moment edit.",
                })

        # 2b. Clips & MIDI notes.
        b_clips = {_clip_key(c, i): c for i, c in enumerate(bt.get("clips") or []) if isinstance(c, dict)}
        a_clips = {_clip_key(c, i): c for i, c in enumerate(at.get("clips") or []) if isinstance(c, dict)}

        for ckey in sorted(set(b_clips) | set(a_clips)):
            bc = b_clips.get(ckey)
            ac = a_clips.get(ckey)
            if _canonical_json(bc) == _canonical_json(ac):
                continue

            ref_clip = ac or bc or {}
            cname = str(ref_clip.get("name") or ckey)

            if bc is None:
                cs, ce = _clip_bounds(ac, beats_per_bar)
                if cs < start_beat - _EPS or ce > end_beat + tail_tol + _EPS:
                    violations.append({
                        "kind": "clip_out_of_range",
                        "track_id": tid,
                        "track_name": tname,
                        "bar": _beat_to_bar(cs if cs < start_beat else ce, beats_per_bar),
                        "beat": round(cs if cs < start_beat else ce, 4),
                        "detail": f"Added clip '{cname}' on '{tname}' extends outside Bars {scope['start_bar']}-{scope['end_bar']}.",
                    })
                continue

            if ac is None:
                cs, ce = _clip_bounds(bc, beats_per_bar)
                if cs < start_beat - _EPS or ce > end_beat + tail_tol + _EPS:
                    violations.append({
                        "kind": "clip_out_of_range",
                        "track_id": tid,
                        "track_name": tname,
                        "bar": _beat_to_bar(cs if cs < start_beat else ce, beats_per_bar),
                        "beat": round(cs if cs < start_beat else ce, 4),
                        "detail": f"Removed clip '{cname}' on '{tname}' that reached outside Bars {scope['start_bar']}-{scope['end_bar']}.",
                    })
                continue

            b_start, b_end = _clip_bounds(bc, beats_per_bar)
            a_start, a_end = _clip_bounds(ac, beats_per_bar)

            # Clip completely outside the marked range cannot be touched at all.
            if (b_end <= start_beat + _EPS or b_start >= end_beat - _EPS) and (
                a_end <= start_beat + _EPS or a_start >= end_beat - _EPS
            ):
                bad_beat = a_start if a_start >= end_beat - _EPS else b_start
                violations.append({
                    "kind": "clip_out_of_range",
                    "track_id": tid,
                    "track_name": tname,
                    "bar": _beat_to_bar(bad_beat, beats_per_bar),
                    "beat": round(bad_beat, 4),
                    "detail": (
                        f"Modified clip '{cname}' on '{tname}' at Bar "
                        f"{_beat_to_bar(bad_beat, beats_per_bar)} outside Bars {scope['start_bar']}-{scope['end_bar']}."
                    ),
                })
                continue

            # If clip bounds themselves changed outside marked bars, flag it.
            if (abs(b_start - a_start) > _EPS and (b_start < start_beat - _EPS or a_start < start_beat - _EPS)) or (
                abs(b_end - a_end) > _EPS and (b_end > end_beat + tail_tol + _EPS or a_end > end_beat + tail_tol + _EPS)
            ):
                violations.append({
                    "kind": "clip_out_of_range",
                    "track_id": tid,
                    "track_name": tname,
                    "bar": _beat_to_bar(a_start, beats_per_bar),
                    "beat": round(a_start, 4),
                    "detail": f"Moved or resized clip '{cname}' on '{tname}' outside Bars {scope['start_bar']}-{scope['end_bar']}.",
                })

            # Non-note properties changed on a clip extending outside the marked bar range.
            bc_no_notes = {k: v for k, v in bc.items() if k != "notes"}
            ac_no_notes = {k: v for k, v in ac.items() if k != "notes"}
            if _canonical_json(bc_no_notes) != _canonical_json(ac_no_notes):
                if a_start < start_beat - _EPS or a_end > end_beat + tail_tol + _EPS:
                    violations.append({
                        "kind": "clip_out_of_range",
                        "track_id": tid,
                        "track_name": tname,
                        "bar": _beat_to_bar(a_start, beats_per_bar),
                        "beat": round(a_start, 4),
                        "detail": (
                            f"Changed whole-clip properties on '{cname}' ('{tname}') "
                            f"which spans beyond Bars {scope['start_bar']}-{scope['end_bar']}."
                        ),
                    })

            # Note-level diff (allows editing inside a longer MIDI clip as long as only marked-bar notes change).
            if isinstance(bc.get("notes"), list) or isinstance(ac.get("notes"), list):
                violations.extend(
                    _check_midi_notes_in_range(
                        bc.get("notes") or [],
                        ac.get("notes") or [],
                        a_start,
                        start_beat,
                        end_beat,
                        tail_tol,
                        beats_per_bar,
                        tid,
                        tname,
                        cname,
                    )
                )

        # 2c. Automation lanes on allowed track.
        b_auto = _automation_points(bt)
        a_auto = _automation_points(at)
        if b_auto != a_auto:
            b_rem = list(b_auto)
            diff_pts: list[tuple[str, float, float]] = []
            for pt in a_auto:
                if pt in b_rem:
                    b_rem.remove(pt)
                else:
                    diff_pts.append(pt)
            diff_pts.extend(b_rem)
            for param, beat, _val in diff_pts:
                if beat < start_beat - _EPS or beat > end_beat + tail_tol + _EPS:
                    violations.append({
                        "kind": "automation_out_of_range",
                        "track_id": tid,
                        "track_name": tname,
                        "bar": _beat_to_bar(beat, beats_per_bar),
                        "beat": round(beat, 4),
                        "detail": (
                            f"Automation '{param}' on '{tname}' changed at Bar "
                            f"{_beat_to_bar(beat, beats_per_bar)} outside Bars {scope['start_bar']}-{scope['end_bar']}."
                        ),
                    })

    ok = len(violations) == 0
    if ok:
        summary = f"Scope clean — all edits stayed inside {scope['label']}."
    else:
        count = len(violations)
        noun = "change" if count == 1 else "changes"
        summary = f"{count} out-of-scope {noun} detected: {violations[0]['detail']}"

    return {
        "ok": ok,
        "mode": mode,
        "violations": violations,
        "changed_tracks": changed_tracks,
        "summary": summary,
    }


def _confine_session_scratch_path(session_dir: str | Path, allowed_root: str | Path | None = None) -> Path:
    """Resolve the scratch JSON path safely inside ``session_dir`` with zero traversal."""
    raw_str = str(session_dir or "")
    if not raw_str.strip() or "\x00" in raw_str:
        raise ValueError("Invalid session_dir")

    # Reject explicit traversal segments before resolution.
    raw_parts = Path(raw_str).parts
    if ".." in raw_parts:
        raise ValueError("Path traversal is not permitted in session_dir")

    base = Path(raw_str).expanduser().resolve()
    if allowed_root is not None:
        root = Path(allowed_root).expanduser().resolve()
        try:
            base.relative_to(root)
        except ValueError as exc:
            raise ValueError("session_dir escapes allowed workspace root") from exc

    scratch_dir = base / _SCRATCH_DIR_NAME
    if scratch_dir.is_symlink():
        raise ValueError("Refusing symlinked scratch directory inside session folder")

    target = (scratch_dir / _SCRATCH_FILE_NAME)
    if target.is_symlink():
        raise ValueError("Refusing symlinked scoped-edit scratch file")

    resolved_target = target.resolve()
    try:
        resolved_target.relative_to(base)
    except ValueError as exc:
        raise ValueError("Scratch path escaped session folder") from exc

    return resolved_target


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".scoped_edits_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        payload = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True).encode("utf-8")
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _variant_public(v: dict[str, Any], *, include_state: bool = False) -> dict[str, Any]:
    out = {
        "slot": v["slot"],
        "label": v["label"],
        "summary": v.get("summary") or "",
        "state_hash": v["state_hash"],
        "reach_check": copy.deepcopy(v.get("reach_check")),
        "created_at": v.get("created_at") or "",
    }
    if include_state:
        out["state"] = copy.deepcopy(v.get("state"))
    return out


class ScopedEditStore:
    """In-memory + atomic session-scratch ledger for bar-marked scoped AI edits."""

    def __init__(
        self,
        session_dir: str | Path | None = None,
        *,
        session_id: str = "default",
        allowed_root: str | Path | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.session_id = _clean_text(session_id or "default", 96) or "default"
        self.allowed_root = Path(allowed_root).expanduser().resolve() if allowed_root is not None else None
        self.scratch_path: Path | None = None
        if session_dir is not None and str(session_dir).strip():
            self.scratch_path = _confine_session_scratch_path(session_dir, allowed_root=self.allowed_root)
        self._data: dict[str, Any] = {
            "version": 1,
            "session_id": self.session_id,
            "active": None,
            "undone": [],
        }
        self._load_if_present()

    def _load_if_present(self) -> None:
        if self.scratch_path is None or not self.scratch_path.is_file():
            return
        try:
            loaded = json.loads(self.scratch_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if isinstance(loaded, dict):
            self._data["active"] = loaded.get("active") if isinstance(loaded.get("active"), dict) else None
            undone = loaded.get("undone")
            self._data["undone"] = list(undone[-MAX_UNDONE:]) if isinstance(undone, list) else []

    def _persist(self) -> None:
        if self.scratch_path is None:
            return
        _atomic_write_json(self.scratch_path, self._data)

    def begin(
        self,
        scope: Any,
        before_state: dict[str, Any] | None,
        *,
        mark_id: str | None = None,
        prompt: str = "",
        try_three: bool = False,
    ) -> dict[str, Any]:
        """Start a new bar-marked edit session and capture the non-destructive Before snapshot."""
        norm_scope = normalize_scope(scope)
        before_snap = _lightweight_snapshot(before_state)
        before_hash = _state_fingerprint(before_snap)

        if mark_id is not None and str(mark_id).strip():
            mid = str(mark_id).strip()
            if not _SAFE_ID_RE.match(mid):
                raise ValueError("mark_id contains invalid characters")
        else:
            mid = f"{_MARK_ID_PREFIX}_{int(time.time() * 1000)}_{secrets.token_hex(3)}"

        now = _utc_now()
        with self._lock:
            self._data["active"] = {
                "mark_id": mid,
                "prompt": _clean_text(prompt, 400),
                "scope": norm_scope,
                "try_three": bool(try_three),
                "created_at": now,
                "updated_at": now,
                "before": before_snap,
                "before_hash": before_hash,
                "current": copy.deepcopy(before_snap),
                "ab_mode": "before",
                "active_variant": None,
                "variants": [],
                "reach_check": None,
            }
            self._persist()
            return {
                "ok": True,
                "mark_id": mid,
                "prompt": self._data["active"]["prompt"],
                "scope": copy.deepcopy(norm_scope),
                "try_three": bool(try_three),
                "ab_mode": "before",
                "active_variant": None,
                "variants": [],
                "reach_check": None,
                "undone": copy.deepcopy(self._data["undone"]),
            }

    def verify(
        self,
        after_state: dict[str, Any] | None,
        *,
        mark_id: str | None = None,
        variant_slot: int | None = None,
        label: str | None = None,
        summary: str = "",
    ) -> tuple[int, dict[str, Any]]:
        """Run reach check on ``after_state``, reject duplicate/unchanged takes, and store variant 1..3."""
        after_snap = _lightweight_snapshot(after_state)
        after_hash = _state_fingerprint(after_snap)

        with self._lock:
            active = self._data.get("active")
            if not isinstance(active, dict):
                return 404, {"ok": False, "error": "No active scoped edit mark. Call begin first."}
            if mark_id and str(mark_id).strip() != active["mark_id"]:
                return 409, {
                    "ok": False,
                    "error": f"Active mark is '{active['mark_id']}', not '{mark_id}'.",
                }

            if after_hash == active["before_hash"]:
                return 409, {
                    "ok": False,
                    "duplicate": True,
                    "reason": "unchanged",
                    "mark_id": active["mark_id"],
                    "error": "Candidate made no changes compared to the Before snapshot.",
                }

            variants: list[dict[str, Any]] = active["variants"]
            for existing in variants:
                if existing["state_hash"] == after_hash:
                    return 409, {
                        "ok": False,
                        "duplicate": True,
                        "reason": "duplicate_variant",
                        "existing_slot": existing["slot"],
                        "mark_id": active["mark_id"],
                        "error": f"Candidate duplicates Variation {existing['slot']}.",
                    }

            if variant_slot is not None:
                slot = _to_int(variant_slot)
                if slot is None or slot < 1 or slot > MAX_VARIANTS:
                    raise ValueError(f"variant_slot must be between 1 and {MAX_VARIANTS}")
            else:
                used_slots = {v["slot"] for v in variants}
                free_slots = [s for s in range(1, MAX_VARIANTS + 1) if s not in used_slots]
                if not free_slots:
                    return 409, {
                        "ok": False,
                        "reason": "variants_full",
                        "mark_id": active["mark_id"],
                        "error": f"All {MAX_VARIANTS} variation slots are filled. Pass variant_slot 1..{MAX_VARIANTS} to replace one.",
                    }
                slot = free_slots[0]

            reach = check_scope_reach(active["before"], after_snap, active["scope"])
            now = _utc_now()
            entry = {
                "slot": slot,
                "label": _clean_text(label or f"Take {slot}", 48) or f"Take {slot}",
                "summary": _clean_text(summary, 240),
                "state": after_snap,
                "state_hash": after_hash,
                "reach_check": reach,
                "created_at": now,
            }

            variants = [v for v in variants if v["slot"] != slot]
            variants.append(entry)
            variants.sort(key=lambda item: item["slot"])
            active["variants"] = variants
            active["current"] = copy.deepcopy(after_snap)
            active["ab_mode"] = "after"
            active["active_variant"] = slot
            active["reach_check"] = reach
            active["updated_at"] = now
            self._persist()

            return 200, {
                "ok": True,
                "mark_id": active["mark_id"],
                "slot": slot,
                "variant": _variant_public(entry),
                "variants": [_variant_public(v) for v in variants],
                "ab_mode": "after",
                "active_variant": slot,
                "reach_check": copy.deepcopy(reach),
                "scope": copy.deepcopy(active["scope"]),
            }

    def toggle_ab(
        self,
        *,
        mode: str | None = None,
        variant_slot: int | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Flip between Before and the active After candidate (or select variation slot 1..3)."""
        with self._lock:
            active = self._data.get("active")
            if not isinstance(active, dict):
                return 404, {"ok": False, "error": "No active scoped edit mark to A/B compare."}

            variants: list[dict[str, Any]] = active["variants"]

            if variant_slot is not None:
                slot = _to_int(variant_slot)
                if slot is None or slot < 1 or slot > MAX_VARIANTS:
                    raise ValueError(f"variant_slot must be between 1 and {MAX_VARIANTS}")
                chosen = next((v for v in variants if v["slot"] == slot), None)
                if chosen is None:
                    return 404, {"ok": False, "error": f"Variation {slot} has not been recorded yet."}
                active["active_variant"] = slot
                active["ab_mode"] = "after"
                active["current"] = copy.deepcopy(chosen["state"])
                active["reach_check"] = copy.deepcopy(chosen["reach_check"])
                active["updated_at"] = _utc_now()
                self._persist()
                return 200, {
                    "ok": True,
                    "mark_id": active["mark_id"],
                    "ab_mode": "after",
                    "active_variant": slot,
                    "state": copy.deepcopy(active["current"]),
                    "reach_check": copy.deepcopy(active["reach_check"]),
                    "variants": [_variant_public(v) for v in variants],
                    "scope": copy.deepcopy(active["scope"]),
                }

            target_mode = str(mode or "").strip().lower()
            if target_mode and target_mode not in ("before", "after"):
                raise ValueError("mode must be 'before' or 'after'")
            if not target_mode:
                target_mode = "before" if active["ab_mode"] == "after" else "after"

            if target_mode == "before":
                active["ab_mode"] = "before"
                active["current"] = copy.deepcopy(active["before"])
            else:
                if not variants:
                    return 409, {
                        "ok": False,
                        "mark_id": active["mark_id"],
                        "ab_mode": "before",
                        "error": "No After candidate has been verified yet.",
                    }
                slot = active.get("active_variant")
                chosen = next((v for v in variants if v["slot"] == slot), None) or variants[-1]
                active["active_variant"] = chosen["slot"]
                active["ab_mode"] = "after"
                active["current"] = copy.deepcopy(chosen["state"])
                active["reach_check"] = copy.deepcopy(chosen["reach_check"])

            active["updated_at"] = _utc_now()
            self._persist()
            return 200, {
                "ok": True,
                "mark_id": active["mark_id"],
                "ab_mode": active["ab_mode"],
                "active_variant": active["active_variant"],
                "state": copy.deepcopy(active["current"]),
                "reach_check": copy.deepcopy(active["reach_check"]),
                "variants": [_variant_public(v) for v in variants],
                "scope": copy.deepcopy(active["scope"]),
            }

    def reject(self, *, reason: str = "", summary: str = "") -> tuple[int, dict[str, Any]]:
        """Restore the Before snapshot in one step and record the rejected edit into ``undone``."""
        with self._lock:
            active = self._data.get("active")
            if not isinstance(active, dict):
                return 404, {"ok": False, "error": "No active scoped edit mark to take back."}

            before_snap = copy.deepcopy(active["before"])
            scope = active["scope"]
            active_slot = active.get("active_variant")
            chosen = next((v for v in active["variants"] if v["slot"] == active_slot), None)
            chosen_summary = (chosen or {}).get("summary") or ""
            entry_summary = _clean_text(summary or chosen_summary or active.get("prompt") or scope.get("label"), 200)

            undone_entry = {
                "mark_id": active["mark_id"],
                "prompt": active.get("prompt") or "",
                "summary": entry_summary,
                "reason": _clean_text(reason or "rejected by producer", 160),
                "scope_mode": scope["mode"],
                "bars": (
                    [scope["start_bar"], scope["end_bar"]]
                    if scope.get("start_bar") is not None and scope.get("end_bar") is not None
                    else None
                ),
                "tracks": list(scope.get("track_names") or scope.get("track_ids") or []),
                "rejected_at": _utc_now(),
            }
            undone = list(self._data.get("undone") or [])
            undone.append(undone_entry)
            self._data["undone"] = undone[-MAX_UNDONE:]
            self._data["active"] = None
            self._persist()

            return 200, {
                "ok": True,
                "restored": True,
                "mark_id": undone_entry["mark_id"],
                "state": before_snap,
                "undone_entry": copy.deepcopy(undone_entry),
                "undone": copy.deepcopy(self._data["undone"]),
            }

    def status(self, *, include_state: bool = False) -> dict[str, Any]:
        """Return current active mark, scope, A/B mode, variants, reach check, and recent undone log."""
        with self._lock:
            active = self._data.get("active")
            undone = copy.deepcopy(self._data.get("undone") or [])
            if not isinstance(active, dict):
                return {
                    "ok": True,
                    "active": False,
                    "mark_id": None,
                    "prompt": "",
                    "scope": None,
                    "try_three": False,
                    "ab_mode": "before",
                    "active_variant": None,
                    "variants": [],
                    "reach_check": None,
                    "undone": undone,
                    "has_before": False,
                }
            res: dict[str, Any] = {
                "ok": True,
                "active": True,
                "mark_id": active["mark_id"],
                "prompt": active.get("prompt") or "",
                "scope": copy.deepcopy(active["scope"]),
                "try_three": bool(active.get("try_three")),
                "ab_mode": active["ab_mode"],
                "active_variant": active.get("active_variant"),
                "variants": [_variant_public(v, include_state=include_state) for v in active["variants"]],
                "reach_check": copy.deepcopy(active.get("reach_check")),
                "undone": undone,
                "has_before": True,
            }
            if include_state:
                res["state"] = copy.deepcopy(active.get("current"))
                res["before"] = copy.deepcopy(active.get("before"))
            return res


# ---------------------------------------------------------------- Module store registry & HTTP route handlers
_STORES_LOCK = threading.RLock()
_STORES: dict[str, ScopedEditStore] = {}


def _query_param(path: str, query: dict[str, Any] | None, key: str) -> str:
    val: Any = None
    if isinstance(query, dict) and key in query:
        val = query.get(key)
    elif "?" in str(path or ""):
        val = parse_qs(urlsplit(str(path)).query).get(key)
    if isinstance(val, (list, tuple)):
        val = val[0] if val else None
    return str(val).strip() if val is not None else ""


def _resolve_session_dir(explicit: Any, engine: Any = None) -> str | None:
    if explicit and str(explicit).strip():
        return str(explicit).strip()
    if engine is not None:
        sess = getattr(engine, "session", None)
        if sess:
            return str(sess)
    return None


def get_store(
    session_dir: str | Path | None = None,
    *,
    session_id: str | None = None,
    allowed_root: str | Path | None = None,
) -> ScopedEditStore:
    """Return the cached :class:`ScopedEditStore` for a session folder or in-memory session id."""
    if session_dir is not None and str(session_dir).strip():
        scratch = _confine_session_scratch_path(session_dir, allowed_root=allowed_root)
        cache_key = f"dir:{scratch}"
        sid = session_id or scratch.parent.parent.name or "default"
    else:
        sid = _clean_text(session_id or "default", 96) or "default"
        cache_key = f"mem:{sid}"

    with _STORES_LOCK:
        store = _STORES.get(cache_key)
        if store is None:
            store = ScopedEditStore(session_dir=session_dir, session_id=sid, allowed_root=allowed_root)
            _STORES[cache_key] = store
        return store


def reset_stores() -> None:
    """Clear in-memory store cache (useful in tests)."""
    with _STORES_LOCK:
        _STORES.clear()


_PREFIX = "/api/daw/scoped-edit"


def handle_get(
    path: str,
    q: dict[str, Any] | None = None,
    engine: Any = None,
) -> tuple[int, dict[str, Any]] | None:
    """HTTP GET handler for scoped AI edits (ready to mount in ``daw.py``).

    Routes:
      - ``GET /api/daw/scoped-edit/status``
    """
    clean = urlsplit(str(path or "")).path
    if clean != _PREFIX and not clean.startswith(_PREFIX + "/"):
        return None
    if clean != f"{_PREFIX}/status":
        return 404, {"ok": False, "error": f"Unknown scoped-edit route: {clean}"}

    try:
        sdir = _resolve_session_dir(_query_param(path, q, "session_dir"), engine=engine)
        sid = _query_param(path, q, "session_id") or None
        include_state = _query_param(path, q, "include_state").lower() in ("1", "true", "yes")
        store = get_store(session_dir=sdir, session_id=sid)
        return 200, store.status(include_state=include_state)
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except OSError as exc:
        return 500, {"ok": False, "error": f"Could not read scoped edit status: {exc}"}


def handle_post(
    path: str,
    body: dict[str, Any] | None = None,
    engine: Any = None,
) -> tuple[int, dict[str, Any]] | None:
    """HTTP POST handler for scoped AI edits (ready to mount in ``daw.py``).

    Routes:
      - ``POST /api/daw/scoped-edit/begin``
      - ``POST /api/daw/scoped-edit/verify``
      - ``POST /api/daw/scoped-edit/toggle-ab``
      - ``POST /api/daw/scoped-edit/reject``
    """
    clean = urlsplit(str(path or "")).path
    if clean != _PREFIX and not clean.startswith(_PREFIX + "/"):
        return None

    if body is not None and not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}
    payload = body or {}

    try:
        sdir = _resolve_session_dir(payload.get("session_dir"), engine=engine)
        sid = payload.get("session_id")
        store = get_store(session_dir=sdir, session_id=str(sid) if sid else None)

        if clean == f"{_PREFIX}/begin":
            scope_in = payload.get("scope")
            if scope_in is None:
                # Allow top-level scope fields as convenience.
                scope_in = {
                    k: payload[k]
                    for k in (
                        "mode", "track_ids", "tracks", "track_id", "track_names", "track_name",
                        "start_bar", "end_bar", "start_beat", "end_beat",
                        "beats_per_bar", "tail_tolerance_beats",
                        "explicit_opt_in", "song_opt_in", "confirm_song",
                    )
                    if k in payload
                }
            res = store.begin(
                scope_in,
                payload.get("before_state", payload.get("before")),
                mark_id=payload.get("mark_id"),
                prompt=str(payload.get("prompt") or ""),
                try_three=bool(payload.get("try_three", False)),
            )
            return 200, res

        if clean == f"{_PREFIX}/verify":
            return store.verify(
                payload.get("after_state", payload.get("after")),
                mark_id=payload.get("mark_id"),
                variant_slot=payload.get("variant_slot", payload.get("slot")),
                label=payload.get("label"),
                summary=str(payload.get("summary") or ""),
            )

        if clean == f"{_PREFIX}/toggle-ab":
            return store.toggle_ab(
                mode=payload.get("mode"),
                variant_slot=payload.get("variant_slot", payload.get("slot")),
            )

        if clean == f"{_PREFIX}/reject":
            return store.reject(
                reason=str(payload.get("reason") or ""),
                summary=str(payload.get("summary") or ""),
            )

        return 404, {"ok": False, "error": f"Unknown scoped-edit route: {clean}"}
    except ValueError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except OSError as exc:
        return 500, {"ok": False, "error": f"Could not save scoped edit state: {exc}"}
