"""HypnoDAW Remix Version Snapshots & Cross-Version Clip/Track Clipboard.

Allows producers to keep unlimited remix versions inside the SAME project folder
(sharing `interchange/` audio files, zero duplicate media, zero app restart) with
only ~25-30 lean tracks loaded per remix version instead of 80+, while supporting
seamless Copy & Paste of audio clips, MIDI regions, and entire tracks (including
plugin chains and 64-pad Push 3 Sampler zones) across remix versions.
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_SAFE_SNAP_RE = re.compile(r"[^A-Za-z0-9 _().-]+")
_SKIP_SNAP_TOKENS = (".autosave", ".bak", ".pending", "pre_condense", "before_")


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


def _count_routes_in_ardour(ardour_path: Path) -> int | None:
    """Quickly count <Route> entries in a snapshot .ardour file without blocking."""
    try:
        raw = ardour_path.read_text(encoding="utf-8", errors="ignore")
        return len(re.findall(r"<Route\b", raw))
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
            "track_count": _count_routes_in_ardour(p),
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
            if not tid or tid in keep_set or tr.get("type") not in ("audio", "midi"):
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
    cand = Path(str(target_name_or_path)).expanduser()
    if not cand.is_file() and folder is not None:
        raw = str(target_name_or_path).strip()
        cand = folder / (raw if raw.endswith(".ardour") else f"{raw}.ardour")
    if not cand.is_file():
        return {"ok": False, "error": f"Remix version snapshot not found: {target_name_or_path}"}

    # Save current snapshot before switching so zero edits are lost
    try:
        if getattr(engine, "state", "") == "running" and engine.connected():
            _tool_json(engine, "session_save", {}, timeout=45.0)
    except Exception:
        pass

    st = engine.open(str(cand))
    ok = isinstance(st, dict) and st.get("state") == "running"
    return {
        "ok": ok,
        "active": cand.stem,
        "path": str(cand),
        "state": st,
        "error": "" if ok else str((st or {}).get("error") or "Failed to switch remix version"),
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
    p.write_text(json.dumps(out, indent=2), encoding="utf-8")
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

    item = {
        "kind": "clip" if k in ("clip", "region") else "track",
        "source_version": str(source_version or ""),
        "track_name": str(info.get("name") or f"Track {track_id}"),
        "track_type": str(info.get("type") or "audio").lower(),
        "fader_db": info.get("faderDb") if "faderDb" in info else info.get("gain_db"),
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

        if item.get("fader_db") is not None:
            try:
                _tool_json(engine, "track_set_fader_db", {"id": dest_tid, "db": float(item["fader_db"])})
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
            src_paths = [p for p in rg["source_files"] if Path(str(p)).is_file()]
            if src_paths:
                _tool_json(
                    engine,
                    "session_import_audio",
                    {
                        "paths": [src_paths[0]],
                        "mode": "to_track",
                        "track_id": dest_tid,
                        "position_samples": int(rg.get("start_sample") or 0),
                        "names": [str(rg.get("name") or "Pasted Clip")],
                    },
                    timeout=60.0,
                )
                pasted_regions += 1

    return {
        "ok": True,
        "track_id": dest_tid,
        "created_track": created_track,
        "pasted_regions": pasted_regions,
        "summary": cb.get("summary") or "",
    }
