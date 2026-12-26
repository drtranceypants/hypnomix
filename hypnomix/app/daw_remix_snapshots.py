"""HypnoDAW Remix Version Snapshots & Cross-Version Clip/Track Clipboard.

Allows producers to keep unlimited remix versions inside the SAME project folder
(sharing `interchange/` audio files, zero duplicate media, zero app restart) with
only ~25-30 lean tracks loaded per remix version instead of 80+, while supporting
seamless Copy & Paste of audio clips, MIDI regions, and entire tracks (including
plugin chains and 64-pad Push 3 Sampler zones) across remix versions.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
import re
import secrets
import shutil
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

_SKIP_SNAP_TOKENS = (".autosave", ".bak", ".pending", "pre_condense", "before_")
_VALID_LAYOUT_MODES = ("all_in_arrange", "one_at_a_time")
_ROUTE_COUNT_CACHE: dict[tuple[str, int], int | None] = {}
_ROUTE_COUNT_LOCK = threading.Lock()


def _is_inside(child: Path, folder: Path) -> bool:
    """True when `child` is `folder` or below it, after symlinks are resolved. Case-insensitive (macOS volumes)."""
    try:
        c = str(child.resolve()).casefold()
        f = str(folder.resolve()).casefold()
    except OSError:
        return False
    return c == f or c.startswith(f.rstrip(os.sep) + os.sep)


def same_session(a: str | Path | None, b: str | Path | None) -> bool:
    """True when two session paths (folder or .ardour file) mean the same session folder."""
    if not a or not b:
        return False
    def _folder(x: str | Path) -> Path:
        p = Path(str(x)).expanduser()
        return (p.parent if p.is_file() else p).resolve()
    try:
        fa, fb = _folder(a), _folder(b)
    except OSError:
        return False
    return str(fa).casefold() == str(fb).casefold()


def _bad_version_id(raw: str) -> bool:
    return (
        not raw
        or "/" in raw
        or "\\" in raw
        or raw.strip() in (".", "..")              # a name like "Take 2..final" is fine: slashes are refused above
        or "\x00" in raw
        or Path(raw).expanduser().is_absolute()
        or raw.startswith("~")
    )


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(path))
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


TIMETRAVEL_DIR_NAME = ".hypnodaw_timetravel"
TIMETRAVEL_INDEX_FILE = "history.json"
_TT_LOCK = threading.RLock()            # one change of a history file at a time (the app answers requests in threads)

# The audio a snapshot preview may be, and what a browser is told it is.
PREVIEW_MIME_TYPES: dict[str, str] = {
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".aif": "audio/aiff",
    ".aiff": "audio/aiff",
    ".opus": "audio/ogg",
}

# Names Windows keeps for devices: no file may be called that there, whatever comes after the first dot.
_WINDOWS_RESERVED = frozenset(
    ["CON", "PRN", "AUX", "NUL"] + [f"{dev}{n}" for dev in ("COM", "LPT") for n in "123456789¹²³"]
)
_MAX_SNAP_CHARS = 120
_MAX_SNAP_BYTES = 180                   # a file name holds 255 bytes, and temporary copies add to it


class SessionNotFoundError(ValueError):
    """The session folder a request names is not there (HTTP 404)."""


def _clipboard_path(base_dir: Path | None = None) -> Path:
    root = base_dir if base_dir is not None else (Path.home() / ".hypnomix")
    root.mkdir(parents=True, exist_ok=True)
    return root / "remix_clipboard.json"


def _trim_name(text: str, max_chars: int, max_bytes: int) -> str:
    return text[:max_chars].encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore").strip(" ._-")


def sanitize_snapshot_name(name: str) -> str:
    """A version name that is a safe file name on macOS, Windows and Linux.

    Letters, accents and numbers of every script are kept. When other non-ASCII characters (emoji,
    symbols) have to go, a short hash of the whole name is added, always the same for the same name,
    so two different names never become one file.
    """
    raw = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(name or "")).strip())
    kept: list[str] = []
    lost_non_ascii = False
    for ch in raw:
        if ch in " _().-" or (ch.isalnum() if ch.isascii() else unicodedata.category(ch)[0] in "LMN"):
            kept.append(ch)
        elif not ch.isascii():
            lost_non_ascii = True
    clean = _trim_name("".join(kept), _MAX_SNAP_CHARS, _MAX_SNAP_BYTES) or "Remix_Version"
    if lost_non_ascii:
        digest = hashlib.sha256(raw.encode("utf-8", errors="surrogatepass")).hexdigest()[:6]
        clean = f"{_trim_name(clean, _MAX_SNAP_CHARS - 7, _MAX_SNAP_BYTES - 7)}_{digest}"
    if clean.split(".")[0].strip().upper() in _WINDOWS_RESERVED:
        clean = _trim_name(f"Remix_{clean}", _MAX_SNAP_CHARS, _MAX_SNAP_BYTES)
    return clean


def _tool_json(engine: Any, name: str, arguments: dict[str, Any] | None = None, timeout: float = 25.0) -> Any:
    res = engine.call("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout) or {}
    if isinstance(res, dict) and res.get("isError"):
        content = res.get("content") or []
        msg = content[0].get("text", "") if content and isinstance(content[0], dict) else str(res)
        raise RuntimeError(f"{name}: {msg}")
    content = res.get("content") if isinstance(res, dict) else None
    if isinstance(content, list) and content and isinstance(content[0], dict):
        txt = content[0].get("text", "")
        try:
            return json.loads(txt)
        except Exception:
            return txt
    return res


def _count_routes_in_ardour(ardour_path: Path, mtime_ns: int | None = None) -> int | None:
    """Quickly count the tracks (<Route> entries with a playlist) in a snapshot .ardour file without blocking, cached by (path, mtime_ns)."""
    try:
        ns = mtime_ns if mtime_ns is not None else int(ardour_path.stat().st_mtime_ns)
        key = (str(ardour_path), ns)
        with _ROUTE_COUNT_LOCK:
            if key in _ROUTE_COUNT_CACHE:
                return _ROUTE_COUNT_CACHE[key]
        raw = ardour_path.read_text(encoding="utf-8", errors="ignore")
        # the tracks a person sees: the master bus and the returns are routes as well
        count = sum(1 for tag in re.findall(r"<Route\b[^>]*>", raw) if re.search(r'\b(?:audio|midi)-playlist="', tag))
        with _ROUTE_COUNT_LOCK:
            if len(_ROUTE_COUNT_CACHE) > 512:
                _ROUTE_COUNT_CACHE.clear()
            _ROUTE_COUNT_CACHE[key] = count
        return count
    except OSError:
        return None


def list_remix_versions(session_path: str | Path | None, engine: Any = None) -> dict[str, Any]:
    """List all Remix Version Snapshots (.ardour files) in the active project folder."""
    sp = Path(str(session_path)).expanduser() if session_path else None
    if sp is None or not sp.exists():
        return {"ok": False, "error": "No open project session", "versions": [], "active": ""}
    folder = sp.parent if sp.is_file() else sp
    active_stem = sp.stem if sp.is_file() else folder.name

    versions: list[dict[str, Any]] = []
    for p in sorted(folder.glob("*.ardour"), key=lambda x: x.stat().st_mtime, reverse=True):
        low = p.name.lower()
        if any(tok in low for tok in _SKIP_SNAP_TOKENS):
            continue
        st = p.stat()
        versions.append({
            "name": p.stem,
            "path": str(p),
            "active": p.stem == active_stem,
            "is_primary": p.stem == folder.name,
            "track_count": _count_routes_in_ardour(p, mtime_ns=int(st.st_mtime_ns)),
            "modified": int(st.st_mtime),
        })

    # Put active snapshot first, then primary, then newest
    versions.sort(key=lambda v: (not v["active"], not v["is_primary"], -v["modified"]))
    return {
        "ok": True,
        "folder": str(folder),
        "active": active_stem,
        "versions": versions,
    }


def create_remix_version(
    engine: Any,
    version_name: str,
    *,
    session_path: str | Path | None = None,
    switch_to: bool = True,
    prune_other_remix_tracks: bool = False,
    keep_track_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new Remix Version Snapshot inside the SAME project folder (zero duplicate audio)."""
    snap_name = sanitize_snapshot_name(version_name)
    # 1. Save current snapshot first so zero edits are lost
    _tool_json(engine, "session_save", {}, timeout=45.0)
    # 2. Save named snapshot in same project folder (and optionally switch to it immediately!)
    _tool_json(
        engine,
        "session_save",
        {"snapshotName": snap_name, "switchToSnapshot": bool(switch_to)},
        timeout=45.0,
    )

    pruned = 0
    if switch_to and prune_other_remix_tracks:
        # Remove unrelated prior-version generated tracks (e.g. V5/V6/V7/V12/V13 tracks) so this
        # version stays lean (~25-30 tracks) while keeping all original song tracks + keep_track_ids!
        keep_set = {str(x) for x in (keep_track_ids or [])}
        tl = _tool_json(engine, "tracks_list", {}) or {}
        tracks = tl.get("tracks", []) if isinstance(tl, dict) else []
        for tr in tracks:
            if not isinstance(tr, dict):
                continue
            tid = str(tr.get("id") or "")
            tname = str(tr.get("name") or "")
            if not tid or tid in keep_set or tr.get("type") not in ("audio", "midi", "audio_track", "midi_track"):
                continue
            # Prune version-tagged tracks from other versions (e.g. "61 V5 ...", "38 V12 ...", "44 V13 ...")
            if re.search(r"\bV\d+\b", tname) and snap_name.lower() not in tname.lower():
                try:
                    _tool_json(engine, "track_remove", {"id": tid}, timeout=15.0)
                    pruned += 1
                except Exception:
                    pass
        if pruned:
            _tool_json(engine, "session_save", {}, timeout=45.0)

    sp = Path(str(session_path)).expanduser() if session_path else None
    folder = (sp.parent if sp and sp.is_file() else sp) if sp else None
    new_path = str(folder / f"{snap_name}.ardour") if folder else ""
    return {
        "ok": True,
        "name": snap_name,
        "path": new_path,
        "switched": bool(switch_to),
        "pruned_tracks": pruned,
    }


def switch_remix_version(
    engine: Any,
    target_name_or_path: str,
    *,
    session_path: str | Path | None = None,
) -> dict[str, Any]:
    """Auto-save active snapshot and switch to another Remix Version Snapshot in the same folder."""
    sp = Path(str(session_path)).expanduser() if session_path else None
    folder = (sp.parent if sp and sp.is_file() else sp) if sp else None
    if folder is None or not folder.is_dir():
        raise ValueError("switch_remix_version requires a valid current session folder")
    folder_resolved = folder.resolve()

    raw = str(target_name_or_path or "").strip()
    if not raw:
        raise ValueError("switch_remix_version requires a snapshot name or path")

    # The Remix panel's version menu (and remix_version_list) give each version's full path: accept one only when it is
    # a file directly in the open session's folder (symlinks resolved, case ignored), and go on with its plain name.
    as_path = Path(raw).expanduser()
    if as_path.is_absolute():
        try:
            parent_ok = str(as_path.resolve().parent).casefold() == str(folder_resolved).casefold()
        except OSError:
            parent_ok = False
        if not parent_ok:
            raise ValueError(f"Snapshot path must stay inside the active session folder: {target_name_or_path!r}")
        raw = as_path.name
    if _bad_version_id(raw):
        raise ValueError(f"Snapshot must be a plain version name inside the active session folder: {target_name_or_path!r}")
    cand = folder /(raw if raw.endswith(".ardour") else f"{raw}.ardour")
    cand_resolved = cand.resolve()
    if not _is_inside(cand_resolved, folder_resolved):
        raise ValueError(f"Snapshot path must stay inside the active session folder: {target_name_or_path!r}")
    if cand_resolved.suffix.lower() != ".ardour":
        raise ValueError(f"Snapshot must be a .ardour file: {target_name_or_path!r}")
    if not cand_resolved.is_file():
        return {"ok": False, "error": f"Remix version snapshot not found: {target_name_or_path}"}

    # Save current snapshot before switching so zero edits are lost. If that fails, don't switch.
    if getattr(engine, "state", "") == "running" and engine.connected():
        try:
            saved = _tool_json(engine, "session_save", {}, timeout=45.0)
            if isinstance(saved, dict) and saved.get("ok") is False:
                raise RuntimeError(str(saved.get("error") or "the save was refused"))
        except Exception as exc:
            return {"ok": False, "error": f"Couldn't save your current version first, so I didn't switch: {exc}"}

    st = engine.open(str(cand_resolved))
    ok = isinstance(st, dict) and st.get("state") == "running"
    return {
        "ok": ok,
        "active": cand_resolved.stem,
        "path": str(cand_resolved),
        "state": st,
        "error": "" if ok else str((st or {}).get("error") or "Failed to switch remix version"),
    }


def set_layout_mode(
    session_path: str | Path | None = None,
    *,
    mode: str = "one_at_a_time",
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate and persist Remix Version layout mode ('all_in_arrange' or 'one_at_a_time')."""
    clean_mode = str(mode or "").strip().lower()
    if clean_mode not in _VALID_LAYOUT_MODES:
        raise ValueError(f"Invalid remix layout mode {mode!r}; expected one of {_VALID_LAYOUT_MODES}")
    sp = Path(str(session_path)).expanduser() if session_path else None
    folder = (sp.parent if sp and sp.is_file() else sp) if sp else None
    if folder is not None and folder.is_dir():
        state_path = folder / ".hypnomix_remix_layout.json"
    else:
        state_path = _clipboard_path(base_dir).parent / "remix_layout.json"
    payload = {
        "mode": clean_mode,
        "session_path": str(sp) if sp else "",
        "updated_at": int(time.time()),
    }
    _atomic_write_json(state_path, payload)
    return {
        "ok": True,
        "mode": clean_mode,
        "session_path": str(sp) if sp else "",
        "state_path": str(state_path),
    }


# ---------------------------------------------------------------------------
# Cross-Version Persistent Clip & Track Clipboard
# ---------------------------------------------------------------------------


def load_clipboard(base_dir: Path | None = None) -> dict[str, Any]:
    p = _clipboard_path(base_dir)
    if not p.is_file():
        return {"ok": True, "empty": True, "items": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data["ok"] = True
            data["empty"] = len(data["items"]) == 0
            return data
    except Exception:
        pass
    return {"ok": True, "empty": True, "items": []}


def save_clipboard(payload: dict[str, Any], base_dir: Path | None = None) -> dict[str, Any]:
    p = _clipboard_path(base_dir)
    out = dict(payload)
    out["updated_at"] = int(time.time())
    _atomic_write_json(p, out)
    out["ok"] = True
    out["empty"] = len(out.get("items") or []) == 0
    return out


def copy_from_session(
    engine: Any,
    *,
    kind: str = "track",
    track_id: str | None = None,
    region_id: str | None = None,
    source_version: str = "",
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Copy a full track (with plugins, 64-pad sampler zones, fader/pan, and regions) or a single
    audio/MIDI clip into the persistent Cross-Version Clipboard."""
    k = str(kind or "track").strip().lower()
    if k not in ("track", "clip", "region"):
        k = "track"
    if not track_id:
        return {"ok": False, "error": "track_id is required to copy"}

    info = _tool_json(engine, "track_get_info", {"id": str(track_id)}) or {}
    regs_res = _tool_json(engine, "track_get_regions", {"id": str(track_id)}) or {}
    regs = regs_res.get("regions", []) if isinstance(regs_res, dict) else []

    if k in ("clip", "region") and region_id:
        regs = [r for r in regs if str(r.get("regionId") or r.get("id")) == str(region_id)]
        if not regs:
            return {"ok": False, "error": f"Region {region_id} not found on track {track_id}"}

    serialized_regs: list[dict[str, Any]] = []
    for rg in regs:
        rtype = str(rg.get("type") or info.get("type") or "audio").lower()
        bbt = rg.get("startBbt") or {}
        ebbt = rg.get("endBbt") or {}
        entry: dict[str, Any] = {
            "name": str(rg.get("name") or "Clip"),
            "type": rtype,
            "start_bar": int(bbt.get("bars") or 1),
            "start_beat": int(bbt.get("beats") or 1),
            "end_bar": int(ebbt.get("bars") or (int(bbt.get("bars") or 1) + 4)),
            "end_beat": int(ebbt.get("beats") or 1),
            "start_sample": int(rg.get("startSample") or 0),
            "length_samples": int(rg.get("lengthSamples") or 0),
            "offset_samples": int(rg.get("offsetSamples") or rg.get("startOffsetSamples") or 0),
            "gain_db": rg.get("gainDb") if rg.get("gainDb") is not None else rg.get("gain_db"),
            "source_files": list(rg.get("sourceFiles") or []),
        }
        if rtype == "midi":
            try:
                mj = _tool_json(engine, "midi_note_get_json", {"regionId": str(rg.get("regionId") or rg.get("id"))})
                if isinstance(mj, dict) and isinstance(mj.get("midi"), dict):
                    entry["midi"] = mj["midi"]
            except Exception:
                pass
        serialized_regs.append(entry)

    # Capture plugin chain + 64-pad sampler zones if copying a full track
    plugins_out: list[dict[str, Any]] = []
    if k == "track":
        for idx, pl in enumerate(info.get("plugins") or []):
            if not isinstance(pl, dict):
                continue
            p_rec: dict[str, Any] = {
                "index": idx,
                "name": str(pl.get("name") or ""),
                "uniqueId": str(pl.get("uniqueId") or pl.get("unique_id") or ""),
                "type": str(pl.get("type") or "lv2").lower(),
                "enabled": bool(pl.get("enabled", True)),
            }
            if "sampler" in p_rec["name"].lower() or "sampler" in p_rec["uniqueId"].lower():
                try:
                    prop = _tool_json(
                        engine,
                        "plugin_get_property",
                        {"trackId": str(track_id), "pluginIndex": idx, "propertyUri": "urn:hypnomix:sampler:zones"},
                    )
                    if isinstance(prop, dict) and prop.get("value"):
                        p_rec["sampler_zones"] = prop["value"]
                except Exception:
                    pass
            plugins_out.append(p_rec)

    fader_obj = info.get("fader")
    fader_db = (
        fader_obj.get("db")
        if isinstance(fader_obj, dict) and fader_obj.get("db") is not None
        else (info.get("faderDb") if "faderDb" in info else info.get("gain_db"))
    )
    pan_obj = info.get("pan")
    pan_pos = (
        pan_obj.get("position")
        if isinstance(pan_obj, dict) and pan_obj.get("position") is not None
        else (info.get("panPosition") if "panPosition" in info else info.get("pan"))
    )
    item = {
        "kind": "clip" if k in ("clip", "region") else "track",
        "source_version": str(source_version or ""),
        "track_name": str(info.get("name") or f"Track {track_id}"),
        "track_type": str(info.get("type") or "audio").lower(),
        "fader_db": fader_db,
        "pan": pan_pos,
        "plugins": plugins_out,
        "regions": serialized_regs,
    }
    return save_clipboard(
        {
            "source_version": str(source_version or ""),
            "summary": (
                f"{item['track_name']} ({len(serialized_regs)} clips)"
                if item["kind"] == "track"
                else f"{serialized_regs[0]['name']} from {item['track_name']}"
            ),
            "items": [item],
        },
        base_dir=base_dir,
    )


def paste_into_session(
    engine: Any,
    *,
    target_track_id: str | None = None,
    target_bar: int | None = None,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Paste the persistent Cross-Version Clipboard (track or clip) into the currently open snapshot."""
    cb = load_clipboard(base_dir=base_dir)
    items = cb.get("items") or []
    if not items:
        return {"ok": False, "error": "Cross-version clipboard is empty"}

    item = items[0]
    kind = item.get("kind") or "track"
    track_type = item.get("track_type") or "audio"
    dest_tid = str(target_track_id) if target_track_id else None
    created_track = False

    if kind == "track" or not dest_tid:
        base_name = str(item.get("track_name") or "Pasted Track")
        src_v = str(item.get("source_version") or "").strip()
        new_name = f"{base_name} ({src_v})" if (src_v and src_v not in base_name) else base_name
        _tool_json(
            engine,
            "tracks_add",
            {"type": track_type, "count": 1, "name": new_name, "insert": "end"},
        )
        tl = _tool_json(engine, "tracks_list", {}) or {}
        tracks = tl.get("tracks", []) if isinstance(tl, dict) else []
        for tr in reversed(tracks):
            if isinstance(tr, dict) and tr.get("name") == new_name:
                dest_tid = str(tr["id"])
                created_track = True
                break
        if not dest_tid:
            return {"ok": False, "error": f"Failed to create pasted track '{new_name}'"}

        fader_val = item.get("fader_db")
        if fader_val is None and isinstance(item.get("fader"), dict):
            fader_val = item["fader"].get("db")
        if fader_val is None:
            fader_val = item.get("faderDb")
        if fader_val is not None:
            try:
                _tool_json(engine, "track_set_fader_db", {"id": dest_tid, "db": float(fader_val)})
            except Exception:
                pass

        pan_val = item.get("pan")
        if isinstance(pan_val, dict):
            pan_val = pan_val.get("position")
        if pan_val is None:
            pan_val = item.get("pan_position")
        if pan_val is not None:
            try:
                _tool_json(engine, "track_set_pan", {"id": dest_tid, "position": float(pan_val)})
            except Exception:
                pass

        for idx, pl in enumerate(item.get("plugins") or []):
            uid = str(pl.get("uniqueId") or "")
            if not uid:
                continue
            try:
                _tool_json(
                    engine,
                    "plugin_add_by_unique_id",
                    {
                        "id": dest_tid,
                        "uniqueId": uid,
                        "type": str(pl.get("type") or "lv2"),
                        "position": idx,
                        "enabled": bool(pl.get("enabled", True)),
                    },
                )
                if pl.get("sampler_zones"):
                    _tool_json(
                        engine,
                        "plugin_set_property",
                        {
                            "trackId": dest_tid,
                            "pluginIndex": idx,
                            "propertyUri": "urn:hypnomix:sampler:zones",
                            "value": str(pl["sampler_zones"]),
                            "valueType": "string",
                        },
                    )
            except Exception:
                pass

    pasted_regions = 0
    regs = item.get("regions") or []
    first_bar = min((int(r.get("start_bar") or 1) for r in regs), default=1)
    bar_shift = (int(target_bar) - first_bar) if target_bar is not None else 0

    def bar_sample(bar: float) -> int:
        """Where a bar of this song starts, in samples: by its tempo map, or by its one tempo."""
        return int(round(ruler.bar_seconds(bar) * sr)) if ruler is not None else int(round((bar - 1) * bar_sec * sr))

    ruler, sr, bar_sec = None, 48000, 2.0
    if bar_shift != 0 or any(rg.get("start_sample") is None for rg in regs):
        bpm, ts_num, ts_den = 120.0, 4.0, 4.0
        try:
            sinfo = _tool_json(engine, "session_get_info", {}) or {}
            if isinstance(sinfo, dict):
                if sinfo.get("sampleRate"):
                    sr = int(sinfo["sampleRate"])
                if sinfo.get("tempoBpm"):
                    bpm = float(sinfo["tempoBpm"])
                ts = sinfo.get("timeSignature") if isinstance(sinfo.get("timeSignature"), dict) else {}
                if ts.get("numerator"):
                    ts_num = float(ts["numerator"])
                if ts.get("denominator"):
                    ts_den = float(ts["denominator"])
        except Exception:
            pass
        bar_sec = (60.0 / max(1.0, bpm)) * (ts_num * 4.0 / max(1.0, ts_den))
        from hypnomix.app import daw_midi_clip_length as MCL
        try:                                               # tempoBpm is only the tempo at the playhead
            ruler = MCL.ruler(_tool_json(engine, "tempo_get_map", {}))
        except Exception:
            ruler = None

    for rg in regs:
        rtype = str(rg.get("type") or track_type).lower()
        sb = max(1, int(rg.get("start_bar") or 1) + bar_shift)
        eb = max(sb + 1, int(rg.get("end_bar") or (sb + 4)) + bar_shift)
        if rtype == "midi" and isinstance(rg.get("midi"), dict):
            _tool_json(
                engine,
                "midi_note_import_json_to_new_region_bbt",
                {
                    "trackId": dest_tid,
                    "name": str(rg.get("name") or "Pasted MIDI"),
                    "startBar": sb,
                    "startBeat": int(rg.get("start_beat") or 1),
                    "endBar": eb,
                    "endBeat": int(rg.get("end_beat") or 1),
                    "midi": rg["midi"],
                },
            )
            pasted_regions += 1
        elif rg.get("source_files"):
            src_paths = [str(p) for p in rg["source_files"] if Path(str(p)).is_file()]
            if src_paths:
                if rg.get("start_sample") is not None:
                    was = max(1, int(rg.get("start_bar") or 1))      # as far into its bar as it was
                    shift = bar_sample(was + bar_shift) - bar_sample(was) if bar_shift else 0
                    pos_samples = max(0, int(rg["start_sample"]) + shift)
                else:
                    pos_samples = max(0, bar_sample(sb))
                imp_args: dict[str, Any] = {
                    "paths": src_paths,
                    "mode": "to_track",
                    "track_id": dest_tid,
                    "position_samples": pos_samples,
                    "names": [str(rg.get("name") or "Pasted Clip")],
                }
                if rg.get("offset_samples"):
                    imp_args["offset_samples"] = int(rg["offset_samples"])
                if rg.get("length_samples"):
                    imp_args["length_samples"] = int(rg["length_samples"])
                if rg.get("gain_db") is not None:
                    imp_args["gain_db"] = float(rg["gain_db"])
                imp_res = _tool_json(
                    engine,
                    "session_import_audio",
                    imp_args,
                    timeout=60.0,
                )
                new_rid = None
                if isinstance(imp_res, dict):
                    new_rid = imp_res.get("regionId") or imp_res.get("region_id")
                    if not new_rid and isinstance(imp_res.get("regionIds"), list) and imp_res["regionIds"]:
                        new_rid = imp_res["regionIds"][0]
                if new_rid:
                    if rg.get("length_samples"):
                        try:
                            _tool_json(engine, "region_resize_samples", {
                                "regionId": str(new_rid),
                                "startSample": pos_samples,
                                "endSample": pos_samples + int(rg["length_samples"]),
                            })
                        except Exception:
                            pass
                    if rg.get("gain_db") is not None:
                        try:
                            _tool_json(engine, "region_set_gain_db", {
                                "regionId": str(new_rid),
                                "db": float(rg["gain_db"]),
                            })
                        except Exception:
                            pass
                pasted_regions += 1

    return {
        "ok": True,
        "track_id": dest_tid,
        "created_track": created_track,
        "pasted_regions": pasted_regions,
        "summary": cb.get("summary") or "",
    }


# ---------------------------------------------------------------------------
# Time Travel Visual Version History (Human-First Auto-Snapshots & Branching)
# ---------------------------------------------------------------------------


def _has_traversal_segment(raw: str) -> bool:
    if "\x00" in raw:
        return True
    return any(part == ".." for part in re.split(r"[/\\]", raw))


def _format_12h_timestamp(ts: float) -> str:
    """Format epoch seconds as cross-platform 12-hour regular time (e.g., '3:45 PM')."""
    try:
        dt = datetime.fromtimestamp(float(ts))
    except (OSError, OverflowError, ValueError, TypeError):
        dt = datetime.now()
    hour = dt.hour % 12 or 12
    ampm = "PM" if dt.hour >= 12 else "AM"
    return f"{hour}:{dt.minute:02d} {ampm}"


def _cow_copy(src: Path, dst: Path) -> str:
    """Copy a file preferring zero-byte CoW clone (APFS/reflink), else shutil.copy2."""
    try:
        from hypnomix.core.cow import clone_or_copy
        return clone_or_copy(src, dst)
    except Exception:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
        return "copied"


# A song that was never saved has no folder, so it has no history yet. The page shows these words as they are: plain
# language, no parameter names. A program calling the API can go by the 400 and `code`.
_TT_UNSAVED = "Save your song first to track live Time Travel milestones."
_TT_UNSAVED_SNAPSHOT = "Save your song first to capture a live Time Travel milestone."


def _tt_unsaved(error: str = _TT_UNSAVED) -> tuple[int, dict[str, Any]]:
    """The answer to a request with no ``session_dir`` while no saved session is open."""
    return 400, {"ok": False, "code": "session_unsaved", "error": error}


def _resolve_timetravel_folder(session_dir: str | Path) -> tuple[Path, Path | None]:
    """Resolve a session directory (or .ardour file path) safely to (folder, active_ardour).

    Read-only: nothing is created here. Raises ValueError for an empty, relative or ``..`` path and
    SessionNotFoundError when there is no such folder.
    """
    raw = str(session_dir or "").strip()
    if not raw:
        raise ValueError(_TT_UNSAVED)
    if _has_traversal_segment(raw):
        raise ValueError("The song's folder path can't contain '..'. Open the song again from its folder.")
    try:
        p = Path(raw).expanduser()
    except RuntimeError as exc:                     # "~name" for a user this computer does not have
        raise ValueError(f"The song's folder can't be found: {exc}") from None
    if not p.is_absolute():
        raise ValueError("The full path of the song's folder is needed.")
    if p.is_file():
        folder = p.parent.resolve()
        active_ardour = p.resolve() if p.suffix.lower() == ".ardour" else None
        return folder, active_ardour
    if not p.is_dir():
        raise SessionNotFoundError(f"session folder not found: {p.name or p}")
    folder = p.resolve()
    primary = folder / f"{folder.name}.ardour"
    if primary.is_file():
        return folder, primary
    candidates = [
        cand for cand in sorted(folder.glob("*.ardour"), key=lambda x: x.stat().st_mtime, reverse=True)
        if not any(tok in cand.name.lower() for tok in _SKIP_SNAP_TOKENS)
    ]
    return folder, (candidates[0] if candidates else None)


def _load_timetravel_index(folder: Path) -> dict[str, Any]:
    """Read the version history of `folder` (empty when there is none yet). Creates nothing."""
    idx_path = folder / TIMETRAVEL_DIR_NAME / TIMETRAVEL_INDEX_FILE
    try:
        raw = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.is_file() else None
        if isinstance(raw, dict) and isinstance(raw.get("snapshots"), list):
            raw.setdefault("schema_version", 1)
            raw.setdefault("active_id", None)
            raw["snapshots"] = [s for s in raw["snapshots"] if isinstance(s, dict) and s.get("id")]
            return raw
    except Exception:
        pass
    return {"schema_version": 1, "active_id": None, "snapshots": []}


def _save_timetravel_index(folder: Path, index: dict[str, Any]) -> None:
    root = folder / TIMETRAVEL_DIR_NAME
    root.mkdir(parents=True, exist_ok=True)
    idx_path = root / TIMETRAVEL_INDEX_FILE
    tmp_path = idx_path.with_name(f".{TIMETRAVEL_INDEX_FILE}.{os.getpid()}_{secrets.token_hex(4)}.tmp")
    tmp_path.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(str(tmp_path), str(idx_path))


def _find_snapshot(folder: Path, snapshot_id: str) -> dict[str, Any] | None:
    return next((s for s in _load_timetravel_index(folder)["snapshots"] if s.get("id") == snapshot_id), None)


def _set_active_snapshot(folder: Path, snapshot_id: str) -> None:
    with _TT_LOCK:
        index = _load_timetravel_index(folder)
        index["active_id"] = snapshot_id
        _save_timetravel_index(folder, index)


def _safe_rel_under(folder: Path, relpath: str | None) -> Path | None:
    if not relpath or not isinstance(relpath, str):
        return None
    if _has_traversal_segment(relpath):
        return None
    cand = (folder / Path(relpath)).resolve()
    folder_res = folder.resolve()
    if cand == folder_res or folder_res in cand.parents:
        return cand
    return None


def _parse_edits_count(raw: Any) -> int:
    """A whole number of edits, 0 or more (None: 0). Anything else (a list, 1e400, NaN, -1, 2.5) is a ValueError."""
    if raw is None:
        return 0
    try:
        if isinstance(raw, (bool, list, tuple, dict, set)):
            raise TypeError
        n = int(raw)
        if n < 0 or (isinstance(raw, float) and raw != n):
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise ValueError("human_edits_count must be a whole number, 0 or more") from None
    return n


def _check_preview_source(raw: Any) -> Path | None:
    """The preview audio file to keep with a snapshot, or None when none was given or it is not there (any more).
    A path that is not audio is a ValueError, whether or not the file exists."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, (str, Path)):
        raise ValueError("preview_wav_path must be text")
    text = str(raw).strip()
    if not text:
        return None
    if _has_traversal_segment(text):
        raise ValueError("invalid preview_wav_path: directory traversal ('..') is not allowed")
    try:
        p = Path(text).expanduser()
    except RuntimeError as exc:
        raise ValueError(f"invalid preview_wav_path: {exc}") from None
    # the link's own name and what it points at must both be audio
    if p.suffix.lower() not in PREVIEW_MIME_TYPES or p.resolve().suffix.lower() not in PREVIEW_MIME_TYPES:
        raise ValueError(f"preview_wav_path must be an audio file ({', '.join(PREVIEW_MIME_TYPES)})")
    return p if p.is_file() else None


def _engine_live(engine: Any) -> bool:
    """True when a running engine holds the session, so its unsaved edits exist only in its memory."""
    if engine is None:
        return False
    state = getattr(engine, "state", None)
    if isinstance(state, str) and state not in ("running", "attached"):
        return False
    connected = getattr(engine, "connected", None)
    return bool(connected()) if callable(connected) else state in ("running", "attached")


def _save_live_session(engine: Any) -> str | None:
    """Write the live engine's edits to the session file. None when saved (or no engine is running), else why not."""
    try:
        if not _engine_live(engine):
            return None
        if callable(getattr(type(engine), "save", None)):
            engine.save()                           # the app's own Save: also ends a trial value and clears "unsaved"
        else:
            _tool_json(engine, "session_save", {}, timeout=45.0)
    except Exception as exc:
        return str(exc).strip() or type(exc).__name__
    return None


def _save_failed(what: str, why: str) -> dict[str, Any]:
    return {"ok": False, "code": "save_failed", "error": f"{what}: the open session could not be saved first ({why})"}


def _engine_session_file(engine: Any, folder: Path) -> Path | None:
    """The .ardour file the live engine has open, when it is one of this folder's."""
    try:
        sess = getattr(engine, "session", None) if _engine_live(engine) else None
        if not isinstance(sess, (str, Path)) or not str(sess):
            return None
        p = Path(sess).expanduser().resolve()
        return p if p.suffix.lower() == ".ardour" and p.is_file() and p.parent == folder else None
    except Exception:
        return None


def _open_in_engine(engine: Any, path: Path) -> tuple[Any, str | None]:
    """Open `path` in the engine: (its status, None), or (its status, why it did not open)."""
    try:
        st = engine.open(str(path))
    except Exception as exc:
        return None, str(exc).strip() or type(exc).__name__
    if isinstance(st, dict):
        if st.get("state") in ("failed", "crashed", "exited", "stopped"):
            return st, str(st.get("error") or "the engine did not open the session")
        now_open = st.get("session")
        # a refused session makes the engine reopen the one before it, and that status says "running"
        if isinstance(now_open, str) and now_open and Path(now_open).resolve() != path.resolve():
            return st, str(st.get("notice") or st.get("error") or f"the engine kept {Path(now_open).name} open")
    return st, None


def _replace_file(src: Path, dst: Path) -> None:
    """Put a copy of `src` in place of `dst` in one step: `dst` is never half-written."""
    tmp = dst.with_name(f".{dst.name}.restore_{secrets.token_hex(4)}.tmp")
    try:
        _cow_copy(src, tmp)
        os.replace(str(tmp), str(dst))
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def create_timetravel_snapshot(
    session_dir: str | Path,
    trigger: str,
    summary: str,
    human_edits_count: int = 0,
    preview_wav_path: str | Path | None = None,
    *,
    parent_id: str | None = None,
    is_branch: bool = False,
    branch_name: str | None = None,
    state_data: dict[str, Any] | None = None,
    ardour_path: str | Path | None = None,
    engine: Any = None,
    make_active: bool = True,
) -> dict[str, Any]:
    """Capture a non-destructive Time Travel snapshot inside ``session_dir``.

    Stores metadata (``timestamp``, ``trigger``, ``summary``, ``parent_id``,
    ``preview_relpath``, ``is_branch``) plus optional CoW copies of the session
    ``.ardour`` file and preview WAV so human work is always preserved.

    With a running ``engine`` its session is saved first, because the edits made since the last save
    are not in the file yet; if that fails nothing is captured and ``ok`` is False. Bad input is a
    ValueError, raised before anything is saved or written.
    """
    folder, _ = _resolve_timetravel_folder(session_dir)
    edits_n = _parse_edits_count(human_edits_count)
    src_prev = _check_preview_source(preview_wav_path)

    why = _save_live_session(engine)
    if why:
        return _save_failed("Snapshot not taken", why)

    active_ardour: Path | None = None
    if ardour_path is not None:
        ap = Path(str(ardour_path)).expanduser()
        if ap.is_file():
            active_ardour = ap.resolve()
    if active_ardour is None:                       # looked up after the save, which may have made the file
        active_ardour = _engine_session_file(engine, folder) or _resolve_timetravel_folder(session_dir)[1]

    now = time.time()
    snap_id = f"tt_{int(now * 1000)}_{secrets.token_hex(3)}"
    tt_root = folder / TIMETRAVEL_DIR_NAME
    states_dir = tt_root / "states"
    previews_dir = tt_root / "previews"
    states_dir.mkdir(parents=True, exist_ok=True)

    session_snap_rel: str | None = None
    if active_ardour is not None and active_ardour.is_file():
        _cow_copy(active_ardour, states_dir / f"{snap_id}.ardour")
        session_snap_rel = f"{TIMETRAVEL_DIR_NAME}/states/{snap_id}.ardour"

    state_rel: str | None = None
    if isinstance(state_data, dict):
        dest_state = states_dir / f"{snap_id}.json"
        dest_state.write_text(json.dumps(state_data, indent=2, ensure_ascii=False), encoding="utf-8")
        state_rel = f"{TIMETRAVEL_DIR_NAME}/states/{snap_id}.json"

    preview_rel: str | None = None
    if src_prev is not None:
        previews_dir.mkdir(parents=True, exist_ok=True)
        ext = src_prev.suffix.lower()
        _cow_copy(src_prev, previews_dir / f"{snap_id}{ext}")
        preview_rel = f"{TIMETRAVEL_DIR_NAME}/previews/{snap_id}{ext}"

    with _TT_LOCK:
        index = _load_timetravel_index(folder)
        snapshots: list[dict[str, Any]] = index["snapshots"]
        resolved_parent = str(parent_id) if parent_id else None
        if resolved_parent is None:
            if index.get("active_id"):
                resolved_parent = str(index["active_id"])
            elif snapshots:
                resolved_parent = str(snapshots[-1]["id"])

        record: dict[str, Any] = {
            "id": snap_id,
            "timestamp": now,
            "timestamp_12h": _format_12h_timestamp(now),
            "trigger": str(trigger or "manual").strip() or "manual",
            "summary": str(summary or "Session Snapshot").strip() or "Session Snapshot",
            "human_edits_count": edits_n,
            "parent_id": resolved_parent,
            "preview_relpath": preview_rel,
            "is_branch": bool(is_branch),
            "branch_name": str(branch_name).strip() if branch_name else None,
            "session_snapshot_relpath": session_snap_rel,
            # which version file this is a copy of, so a restore goes back into that one and no other
            "session_file": active_ardour.name if session_snap_rel and active_ardour else None,
            "state_relpath": state_rel,
        }
        snapshots.append(record)
        if make_active:
            index["active_id"] = snap_id
        _save_timetravel_index(folder, index)
    return {
        "ok": True,
        "snapshot": dict(record),
        "active_id": index["active_id"],
        "count": len(snapshots),
    }


def list_timetravel_snapshots(session_dir: str | Path) -> dict[str, Any]:
    """List Time Travel snapshots for ``session_dir`` (newest first). Read-only: creates no folder or file."""
    folder, _ = _resolve_timetravel_folder(session_dir)
    index = _load_timetravel_index(folder)
    snaps = [dict(s) for s in reversed(index["snapshots"])]
    return {
        "ok": True,
        "folder": str(folder),
        "active_id": index.get("active_id"),
        "snapshots": snaps,
        "count": len(snaps),
    }


def resolve_timetravel_preview_bytes_or_path(
    session_dir: str | Path,
    snapshot_id: str,
) -> tuple[Path, str] | None:
    """The preview audio of a snapshot as ``(path, mime_type)``, ready to stream, or None when it has none.

    Only an audio file that really lies inside ``.hypnodaw_timetravel/`` is given back, whatever the
    history file says. Raises ValueError (SessionNotFoundError for a missing folder) like the list.
    """
    folder, _ = _resolve_timetravel_folder(session_dir)
    target = _find_snapshot(folder, snapshot_id)
    p = _safe_rel_under(folder, target.get("preview_relpath")) if target else None
    if p is None or (folder / TIMETRAVEL_DIR_NAME) not in p.parents or not p.is_file():
        return None
    mime = PREVIEW_MIME_TYPES.get(p.suffix.lower())
    return (p, mime) if mime else None


def resolve_timetravel_preview(session_dir: str | Path, snapshot_id: str) -> Path | None:
    """Resolve the absolute preview audio path for a Time Travel snapshot, or None."""
    found = resolve_timetravel_preview_bytes_or_path(session_dir, snapshot_id)
    return found[0] if found else None


def restore_snapshot(
    session_dir: str | Path,
    snapshot_id: str,
    *,
    engine: Any = None,
) -> dict[str, Any]:
    """Restore a Time Travel snapshot, ALWAYS auto-backing up current state first.

    Human work is never lost: a running engine is saved first (if that fails, nothing is changed and
    ``ok`` is False), then a ``pre_restore_backup`` snapshot of the file about to be replaced is
    recorded. If the running engine cannot open the restored session, the file is put back.
    """
    folder, _ = _resolve_timetravel_folder(session_dir)
    target = _find_snapshot(folder, snapshot_id)
    if target is None:
        return {"ok": False, "code": "not_found", "error": f"Time Travel snapshot not found: {snapshot_id}"}
    snap_ardour = _safe_rel_under(folder, target.get("session_snapshot_relpath"))
    snap_state = _safe_rel_under(folder, target.get("state_relpath"))
    has_ardour = snap_ardour is not None and snap_ardour.is_file()
    has_state = snap_state is not None and snap_state.is_file()
    if not has_ardour and (target.get("session_snapshot_relpath") or not has_state):
        return {"ok": False, "code": "source_missing",
                "error": "This version has no saved session file to go back to. Nothing was changed."}

    # 1. The edits still in the engine's memory go to the file first: without them the backup would miss work.
    was_live = False
    try:
        was_live = _engine_live(engine)
    except Exception:
        pass                                        # said by the save just below
    why = _save_live_session(engine)
    if why:
        return _save_failed("Nothing was restored", why)

    active_ardour = _engine_session_file(engine, folder) or _resolve_timetravel_folder(session_dir)[1]
    dest: Path | None = active_ardour
    if has_ardour:
        name = target.get("session_file")
        if isinstance(name, str) and name.lower().endswith(".ardour") and not re.search(r"[/\\\x00]", name):
            dest = folder / name
        elif dest is None:
            dest = folder / f"{folder.name}.ardour"
    dest_existed = dest is not None and dest.is_file()

    # 2. Mandatory pre-restore auto-backup of the file about to be replaced
    # (going back to such a backup: its own name goes in, not the whole sentence once more inside the sentence)
    said, head = str(target.get("summary") or snapshot_id), "Auto-backup before restoring "
    title = f"'{said}'" if not said.startswith(head) else said[len(head):]
    if said.startswith(head + "'"):
        title = f"the backup made before {title}"
    backup_res = create_timetravel_snapshot(
        folder,
        trigger="pre_restore_backup",
        summary=f"Auto-backup before restoring {title}",
        human_edits_count=0,
        ardour_path=dest if dest_existed else active_ardour,
        make_active=False,
    )
    backup = backup_res["snapshot"]

    # 3. Restore the session file
    if has_ardour and dest is not None:
        _replace_file(snap_ardour, dest)

    restored_state: dict[str, Any] | None = None
    if has_state:
        try:
            restored_state = json.loads(snap_state.read_text(encoding="utf-8"))
        except Exception:
            restored_state = None

    engine_state: Any = None
    engine_error: str | None = None
    if engine is not None and has_ardour and dest is not None:
        engine_state, engine_error = _open_in_engine(engine, dest)
        if engine_error and was_live:
            # The person would go on in the old session while the file says another: put the file back.
            kept = _safe_rel_under(folder, backup.get("session_snapshot_relpath"))
            if dest_existed and kept is not None and kept.is_file():
                _replace_file(kept, dest)
            elif not dest_existed:
                dest.unlink()
            reopen = active_ardour or dest
            try:
                if not _engine_live(engine) and reopen.is_file():
                    engine.open(str(reopen))
            except Exception:
                pass
            return {
                "ok": False,
                "code": "engine_open_failed",
                "error": f"The engine could not open that version ({engine_error}). Your session file was put back as it was.",
                "backup_snapshot": backup,
                "active_id": backup_res["active_id"],
                "engine_state": engine_state,
            }

    # 4. Only now is the restored snapshot the active one
    _set_active_snapshot(folder, target["id"])

    res: dict[str, Any] = {
        "ok": True,
        "restored": dict(target),
        "backup_snapshot": backup,
        "active_id": target["id"],
        "restored_path": str(dest) if dest else None,
        "restored_state": restored_state,
        "engine_state": engine_state,
    }
    if engine_error:
        res["engine_error"] = engine_error
    return res


def branch_snapshot(
    session_dir: str | Path,
    snapshot_id: str,
    new_name: str,
    *,
    engine: Any = None,
    switch_to_branch: bool = False,
    switch_to: bool = False,
) -> dict[str, Any]:
    """Create a non-destructive new branch version from an existing Time Travel snapshot.

    The person stays where they are (``active_id`` does not move) unless ``switch_to_branch`` is set
    (``switch_to`` is its older name). A snapshot whose session file is missing cannot be branched:
    no stand-in session is ever written.
    """
    switch = bool(switch_to_branch or switch_to)
    folder, _ = _resolve_timetravel_folder(session_dir)
    target = _find_snapshot(folder, snapshot_id)
    if target is None:
        return {"ok": False, "code": "not_found", "error": f"Time Travel snapshot not found: {snapshot_id}"}

    src_ardour = _safe_rel_under(folder, target.get("session_snapshot_relpath"))
    if src_ardour is None or not src_ardour.is_file():
        return {"ok": False, "code": "source_missing", "error": "Source session .ardour file not found"}

    if switch:                                      # opening the branch closes the session that is open now
        why = _save_live_session(engine)
        if why:
            return _save_failed("Branch not made", why)

    base_name = sanitize_snapshot_name(new_name)
    final_name = base_name
    branch_ardour = folder / f"{final_name}.ardour"
    suffix = 2
    while branch_ardour.exists():
        final_name = f"{base_name}_{suffix}"
        branch_ardour = folder / f"{final_name}.ardour"
        suffix += 1
    _cow_copy(src_ardour, branch_ardour)

    parent_state: dict[str, Any] | None = None
    parent_state_p = _safe_rel_under(folder, target.get("state_relpath"))
    if parent_state_p is not None and parent_state_p.is_file():
        try:
            parent_state = json.loads(parent_state_p.read_text(encoding="utf-8"))
        except Exception:
            parent_state = None

    created = create_timetravel_snapshot(
        folder,
        trigger="branch",
        summary=f"Branch '{final_name}' from {target.get('summary', snapshot_id)}",
        human_edits_count=0,
        preview_wav_path=resolve_timetravel_preview(folder, snapshot_id),   # the parent's preview goes along
        parent_id=snapshot_id,
        is_branch=True,
        branch_name=final_name,
        state_data=parent_state,
        ardour_path=branch_ardour,
        make_active=False,
    )

    active_id = created["active_id"]
    engine_state: Any = None
    engine_error: str | None = None
    if switch:
        if engine is not None:
            engine_state, engine_error = _open_in_engine(engine, branch_ardour)
        if engine_error is None:
            active_id = created["snapshot"]["id"]
            _set_active_snapshot(folder, active_id)

    res: dict[str, Any] = {
        "ok": True,
        "branch": created["snapshot"],
        "branch_name": final_name,
        "branch_path": str(branch_ardour),
        "parent_id": snapshot_id,
        "active_id": active_id,
        "switched": bool(switch and engine is not None and engine_error is None),
        "engine_state": engine_state,
    }
    if engine_error:
        res["engine_error"] = engine_error
    return res


def _tt_query_param(path: str, query: dict[str, Any] | None, key: str) -> str:
    val: Any = None
    if isinstance(query, dict) and key in query:
        val = query.get(key)
    elif "?" in path:
        val = parse_qs(urlsplit(path).query).get(key)
    if isinstance(val, (list, tuple)):
        val = val[0] if val else None
    return str(val).strip() if val is not None else ""


def _resolve_session_from_request(
    session_dir_raw: str | None,
    engine: Any = None,
) -> str | Path | None:
    if session_dir_raw and str(session_dir_raw).strip():
        return str(session_dir_raw).strip()
    if engine is not None:
        sess = getattr(engine, "session", None)
        if sess:
            return sess
    return None


def _tt_status(res: dict[str, Any]) -> int:
    """The HTTP status of a Time Travel result: 200, 404 (nothing there to use) or 409 (the engine refused)."""
    if res.get("ok"):
        return 200
    return 404 if res.get("code") in ("not_found", "source_missing") else 409


def _tt_error(exc: Exception) -> tuple[int, dict[str, Any]]:
    if isinstance(exc, SessionNotFoundError):
        return 404, {"ok": False, "error": str(exc)}
    if isinstance(exc, ValueError):
        return 400, {"ok": False, "error": str(exc)}
    return 500, {"ok": False, "error": f"The version history could not be read or written: {exc}"}


def handle_timetravel_get(
    path: str,
    query: dict[str, Any] | None = None,
    engine: Any = None,
) -> tuple[int, dict[str, Any]] | None:
    """HTTP GET handler for Time Travel routes (wire into ``daw.py``).

    Routes:
      - ``GET /api/daw/timetravel/list?session_dir=...``
      - ``GET /api/daw/timetravel/preview?session_dir=...&snapshot_id=...`` (says where the audio is;
        to send the audio itself, use :func:`resolve_timetravel_preview_bytes_or_path`)
    """
    clean = urlsplit(str(path or "")).path
    if clean not in ("/api/daw/timetravel/list", "/api/daw/timetravel/preview"):
        return None

    sdir = _resolve_session_from_request(_tt_query_param(path, query, "session_dir"), engine=engine)
    if not sdir:
        return _tt_unsaved()

    try:
        if clean == "/api/daw/timetravel/list":
            return 200, list_timetravel_snapshots(sdir)

        snap_id = _tt_query_param(path, query, "snapshot_id") or _tt_query_param(path, query, "id")
        if not snap_id:
            return 400, {"ok": False, "error": "snapshot_id is required"}
        found = resolve_timetravel_preview_bytes_or_path(sdir, snap_id)
        if found is None:
            return 404, {"ok": False, "error": f"No preview audio found for snapshot: {snap_id}"}
        return 200, {"ok": True, "snapshot_id": snap_id, "path": str(found[0]), "mime_type": found[1]}
    except (ValueError, OSError) as exc:
        return _tt_error(exc)


def handle_timetravel_post(
    path: str,
    body: dict[str, Any] | None = None,
    engine: Any = None,
) -> tuple[int, dict[str, Any]] | None:
    """HTTP POST handler for Time Travel routes (wire into ``daw.py``).

    Routes:
      - ``POST /api/daw/timetravel/snapshot``
      - ``POST /api/daw/timetravel/restore``
      - ``POST /api/daw/timetravel/branch``
    """
    clean = urlsplit(str(path or "")).path
    if clean not in (
        "/api/daw/timetravel/snapshot",
        "/api/daw/timetravel/restore",
        "/api/daw/timetravel/branch",
    ):
        return None

    if body is not None and not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}
    payload = body or {}
    sdir = _resolve_session_from_request(payload.get("session_dir"), engine=engine)
    if not sdir:
        return _tt_unsaved(_TT_UNSAVED_SNAPSHOT if clean == "/api/daw/timetravel/snapshot" else _TT_UNSAVED)

    try:
        if clean == "/api/daw/timetravel/snapshot":
            res = create_timetravel_snapshot(
                sdir,
                trigger=str(payload.get("trigger") or "manual"),
                summary=str(payload.get("summary") or "Session Snapshot"),
                human_edits_count=payload.get("human_edits_count"),
                preview_wav_path=payload.get("preview_wav_path"),
                parent_id=payload.get("parent_id"),
                is_branch=bool(payload.get("is_branch", False)),
                branch_name=payload.get("branch_name"),
                state_data=payload.get("state_data") if isinstance(payload.get("state_data"), dict) else None,
                engine=engine,
            )
            return _tt_status(res), res

        snap_id = str(payload.get("snapshot_id") or payload.get("id") or "").strip()
        if not snap_id:
            return 400, {"ok": False, "error": "snapshot_id is required"}

        if clean == "/api/daw/timetravel/restore":
            res = restore_snapshot(sdir, snap_id, engine=engine)
            return _tt_status(res), res

        new_name = str(payload.get("new_name") or payload.get("name") or "").strip()
        if not new_name:
            return 400, {"ok": False, "error": "new_name is required"}
        res = branch_snapshot(
            sdir,
            snap_id,
            new_name,
            engine=engine,
            switch_to_branch=payload.get("switch_to_branch") is True or payload.get("switch_to") is True,
        )
        return _tt_status(res), res
    except (ValueError, OSError) as exc:
        return _tt_error(exc)
