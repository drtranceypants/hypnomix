"""HypnoDAW Remix Version Snapshots & Cross-Version Clip/Track Clipboard.

Allows producers to keep unlimited remix versions inside the SAME project folder
(sharing `interchange/` audio files, zero duplicate media, zero app restart) with
only ~25-30 lean tracks loaded per remix version instead of 80+, while supporting
seamless Copy & Paste of audio clips, MIDI regions, and entire tracks (including
plugin chains and 64-pad Push 3 Sampler zones) across remix versions.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_SAFE_SNAP_RE = re.compile(r"[^A-Za-z0-9 _().-]+")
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


def _clipboard_path(base_dir: Path | None = None) -> Path:
    root = base_dir if base_dir is not None else (Path.home() / ".hypnomix")
    root.mkdir(parents=True, exist_ok=True)
    return root / "remix_clipboard.json"


def sanitize_snapshot_name(name: str) -> str:
    clean = _SAFE_SNAP_RE.sub("", str(name or "").strip()).strip(" ._-")
    return clean[:120] or "Remix_Version"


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
    """Quickly count <Route> entries in a snapshot .ardour file without blocking, cached by (path, mtime_ns)."""
    try:
        ns = mtime_ns if mtime_ns is not None else int(ardour_path.stat().st_mtime_ns)
        key = (str(ardour_path), ns)
        with _ROUTE_COUNT_LOCK:
            if key in _ROUTE_COUNT_CACHE:
                return _ROUTE_COUNT_CACHE[key]
        raw = ardour_path.read_text(encoding="utf-8", errors="ignore")
        count = len(re.findall(r"<Route\b", raw))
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

    shift_samples = 0
    bar_samples = 0
    if bar_shift != 0 or any(rg.get("start_sample") is None for rg in regs):
        sr, bpm, ts_num, ts_den = 48000, 120.0, 4.0, 4.0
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
        bar_samples = int(round(bar_sec * sr))
        shift_samples = int(round(bar_shift * bar_sec * sr))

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
                    pos_samples = max(0, int(rg["start_sample"]) + shift_samples)
                else:
                    pos_samples = max(0, (sb - 1) * bar_samples)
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
