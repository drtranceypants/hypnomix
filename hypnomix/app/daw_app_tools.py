"""Full-control Studio operator tool for HypnoDAW's built-in AI Agent.

Exposes every HypnoDAW app-level feature, setting, Review/Undo pipeline,
Hypno Suite plugin chain helper, Remix Version Snapshot manager, Audio
device/buffer optimizer, and universal engine MCP bridge through a single
clean ``studio_control(action, params)`` tool so users can control anything
in HypnoDAW via natural language chat.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


READ_ONLY_ACTIONS: frozenset[str] = frozenset({
    "list_actions",
    "audio_get_settings",
    "review_taste_status",
    "remix_versions_list",
    "session_list_recent",
    "engine_list_all_tools",
    "mix_check",
    "lyrics_get",
    "lyrics_find",
    "lyrics_scan",
    "store_recommend_tools",
    "custom_device_plan",
})

MUTATING_ACTIONS: frozenset[str] = frozenset({
    "audio_auto_optimize",
    "audio_set_device",
    "review_apply_iterative",
    "review_apply_live",
    "review_undo_live",
    "plugin_add_hypno_chain",
    "custom_device_build",
    "custom_device_wtscript",
    "remix_version_create",
    "remix_version_switch",
    "remix_layout_mode",
    "remix_copy_track",
    "remix_paste_track",
    "session_save",
    "session_snapshot",
    "session_undo",
    "session_redo",
    "engine_call_tool",
    "run_batch",
    "align_midi_to_audio",
    "lyrics_save",
    "lyrics_export",
})

ALL_ACTIONS: frozenset[str] = READ_ONLY_ACTIONS | MUTATING_ACTIONS

# Canonical Hypno Suite plugin names/aliases -> search tokens for engine plugin_list
HYPNO_PLUGIN_ALIASES: dict[str, tuple[str, ...]] = {
    "hypnochannel": ("HypnoChannel", "urn:hypnomix:channel"),
    "hypnomaster": ("HypnoMaster", "urn:hypnomix:master"),
    "hypnovocal": ("HypnoVocal", "urn:hypnomix:vocal"),
    "hypnobalance": ("HypnoBalance", "urn:hypnomix:balance"),
    "hypnobass": ("HypnoBass", "urn:hypnomix:bass"),
    "hypnorack": ("HypnoRack", "urn:hypnomix:rack"),
    "hypnojam": ("HypnoJam", "urn:hypnomix:jam"),
    "the hypnotizer": ("The Hypnotizer", "urn:hypnomix:hypnotizer"),
    "hypnotizer": ("The Hypnotizer", "urn:hypnomix:hypnotizer"),
    "hypnomix delay": ("HypnoMix Delay", "urn:hypnomix:delay"),
    "hypnomix eq8": ("HypnoMix EQ8", "urn:hypnomix:eq8"),
    "hypnomix sampler": ("HypnoMix Sampler", "urn:hypnomix:sampler"),
}

_ROLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "drums": ("drum", "kick", "snare", "hat", "perc", "kit", "beat", "break", "clap", "tom", "cymbal"),
    "bass": ("bass", "808", "sub"),
    "vocals": ("vox", "voc", "vocal", "lead", "harm", "choir", "bgv", "dub", "adlib"),
    "guitars": ("gtr", "guitar", "acoustic", "elec"),
    "keys": ("piano", "keys", "rhodes", "organ", "synth", "pad", "harmonium", "strings", "violin"),
    "master": ("master",),
}


def is_read_only(action: str) -> bool:
    return str(action or "").strip().lower() in READ_ONLY_ACTIONS


def parse_params(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return {}
        parsed = json.loads(s)
        if not isinstance(parsed, dict):
            raise ValueError("params must decode to a JSON object")
        return parsed
    raise ValueError("params must be a JSON object or JSON object string")


def _remix_anchor(engine: Any, p: dict[str, Any]) -> tuple[Any, dict[str, Any] | None]:
    """The session folder remix-version tools may touch: always the engine's open session.

    A session_path/session_dir coming from the assistant's params is never trusted; if it points anywhere other
    than the open session, the call is refused."""
    sp = getattr(engine, "session", None)
    asked = p.get("session_path") or p.get("session_dir")
    if asked:
        from hypnomix.app import daw_remix_snapshots as DRS
        if not sp or not DRS.same_session(asked, sp):
            return None, {"ok": False, "error": "I can only work on the session that's open in HypnoDAW right now, "
                                                "so I didn't touch that other folder."}
    return sp, None


def _engine_call(engine: Any, name: str, arguments: dict[str, Any] | None = None, timeout: float = 20.0) -> Any:
    r = engine.call("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout) or {}
    if r.get("isError"):
        txt = "\n".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))
        raise RuntimeError(txt or f"{name} returned an error")
    sc = r.get("structuredContent")
    if sc is not None:
        return sc
    txt = "\n".join(c.get("text", "") for c in (r.get("content") or []) if isinstance(c, dict))
    try:
        return json.loads(txt)
    except ValueError:
        return {"text": txt}


def _match_tracks_for_target(tracks: list[dict[str, Any]], target: Any) -> list[dict[str, Any]]:
    """Resolve track target: explicit track_ids/names, 'master', 'all_audio', or role name."""
    if isinstance(target, list):
        want = {str(x).strip().lower() for x in target if str(x).strip()}
        return [
            t for t in tracks
            if str(t.get("id", "")).lower() in want or str(t.get("name", "")).lower() in want
        ]
    tok = str(target or "").strip().lower()
    if not tok:
        return []
    if tok == "master":
        return [t for t in tracks if str(t.get("name", "")).lower() == "master"]
    if tok in ("all_audio", "all_tracks", "all"):
        return [t for t in tracks if t.get("type") == "audio_track"]
    if tok in _ROLE_KEYWORDS:
        kws = _ROLE_KEYWORDS[tok]
        return [
            t for t in tracks
            if t.get("type") in ("audio_track", "midi_track", "bus")
            and str(t.get("name", "")).lower() != "master"
            and any(k in str(t.get("name", "")).lower() for k in kws)
        ]
    # Substring or exact ID/name match
    return [
        t for t in tracks
        if str(t.get("id", "")).lower() == tok or tok in str(t.get("name", "")).lower()
    ]


def execute(
    action: str,
    params: dict[str, Any] | str | None = None,
    *,
    engine: Any = None,
    srv: Any = None,
) -> dict[str, Any]:
    """Execute one full-control Studio action and return a structured dict."""
    act = str(action or "").strip().lower()
    if act not in ALL_ACTIONS:
        raise ValueError(f"unknown studio_control action {action!r}; allowed: {', '.join(sorted(ALL_ACTIONS))}")
    p = parse_params(params)

    if act == "list_actions":
        return {
            "ok": True,
            "read_only": sorted(READ_ONLY_ACTIONS),
            "mutating": sorted(MUTATING_ACTIONS),
        }

    # Resolve live engine & server lazily so unit tests can inject mocks
    if engine is None:
        from hypnomix.app import daw as DW
        engine = DW.ENGINE
    if srv is None:
        from hypnomix.app import server as S
        srv = S

    # ── Audio & Hardware Settings ──
    if act == "audio_get_settings":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        info = _engine_call(engine, "audio_get_device")
        from hypnomix.app import daw_audio as DAUD
        kw = dict(
            session_sample_rate=info.get("sessionSampleRate"),
            output_device=str(info.get("outputDevice") or ""),
            current_sample_rate=info.get("sampleRate"),
        )
        rec_rec = DAUD.recommend_audio_profile(mode="recording", **kw)
        rec_mix = DAUD.recommend_audio_profile(mode="mixing", **kw)
        return {"ok": True, "current": info, "recommended_recording": rec_rec, "recommended_mixing": rec_mix}

    if act == "audio_auto_optimize":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        mode = str(p.get("mode") or "mixing").strip().lower()
        info = _engine_call(engine, "audio_get_device")
        from hypnomix.app import daw_audio as DAUD
        rec = DAUD.recommend_audio_profile(
            mode=mode,
            session_sample_rate=info.get("sessionSampleRate"),
            output_device=str(info.get("outputDevice") or ""),
            current_sample_rate=info.get("sampleRate"),
        )
        applied = False
        result = None
        can_live = bool(info.get("canChangeBufferSizeLive", True)) and not rec.get("requires_session_reload")
        buf = rec.get("buffer_size")
        prev_buf = info.get("bufferSize")
        undo_call = None
        if can_live and buf:
            result = _engine_call(engine, "audio_set_device", {"bufferSize": int(buf)})
            applied = True
            if prev_buf is not None:
                undo_call = {"tool": "audio_set_device", "args": {"bufferSize": int(prev_buf)}}
        return {
            "ok": True,
            "mode": mode,
            "recommendation": rec,
            "applied_live": applied,
            "engine_result": result,
            "undo_kind": "back" if undo_call else "none",
            "undo_call": undo_call,
        }

    if act == "audio_set_device":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        args = {}
        for k_in, k_out in (
            ("output_device", "outputDevice"), ("outputDevice", "outputDevice"),
            ("input_device", "inputDevice"), ("inputDevice", "inputDevice"),
            ("buffer_size", "bufferSize"), ("bufferSize", "bufferSize"),
            ("sample_rate", "sampleRate"), ("sampleRate", "sampleRate"),
        ):
            if k_in in p and p[k_in] is not None:
                args[k_out] = p[k_in]
        if not args:
            raise ValueError("audio_set_device requires at least one of output_device, input_device, buffer_size, sample_rate")
        res = _engine_call(engine, "audio_set_device", args)
        return {"ok": True, "result": res}

    # ── Review, Multi-Round Apply All, Undo & Taste ──
    if act == "review_taste_status":
        from hypnomix.app import dawintake as DI
        return {"ok": True, "taste": DI.taste_view()}

    if act == "review_apply_iterative":
        from hypnomix.app import dawreview_rounds as DRR
        return DRR.apply_all_iterative(srv, p)

    if act == "review_apply_live":
        from hypnomix.app import dawreview as DR
        return DR.apply_live(srv, p)

    if act == "review_undo_live":
        from hypnomix.app import dawreview as DR
        return DR.undo_live(srv, p)

    # ── Hypno Suite Batch Plugin Insertion ──
    if act == "plugin_add_hypno_chain":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        plugin_req = str(p.get("plugin") or "HypnoChannel").strip()
        target = p.get("tracks") if p.get("tracks") is not None else p.get("target")
        if not target:
            target = "master" if "master" in plugin_req.lower() else "all_audio"
        tracks_res = _engine_call(engine, "tracks_list", {"includeHidden": False}) or {}
        tracks = tracks_res.get("tracks") if isinstance(tracks_res, dict) else (tracks_res or [])
        matched = _match_tracks_for_target(tracks, target)
        if not matched:
            return {"ok": False, "error": f"No tracks matched target {target!r}", "added": []}

        # Resolve plugin uniqueId/name from the engine's plug-in list (exact/canonical match only)
        aliases = HYPNO_PLUGIN_ALIASES.get(plugin_req.lower(), (plugin_req,))
        alias_l = {a.lower() for a in aliases}
        search_res = _engine_call(engine, "plugin_list_available", {"search": aliases[0]}) or {}
        plist = search_res.get("plugins") if isinstance(search_res, dict) else (search_res or [])
        chosen = None
        for cand in plist:
            if not isinstance(cand, dict):
                continue
            nm = str(cand.get("name") or "").strip().lower()
            nm_base = nm.split("(", 1)[0].strip() if "(" in nm else nm
            uid = str(cand.get("uniqueId") or cand.get("unique_id") or "").strip().lower()
            if nm in alias_l or nm_base in alias_l or (uid and uid in alias_l):
                chosen = cand
                break
        if chosen is None:
            return {
                "ok": False,
                "error": f"Plugin {plugin_req!r} not found in engine plug-in list (no exact/canonical match)",
                "added": [],
                "skipped": [],
                "errors": [],
            }

        chosen_name = str(chosen.get("name") or aliases[0]).strip()
        chosen_uid = str(chosen.get("uniqueId") or chosen.get("unique_id") or "").strip()
        added, skipped, errors = [], [], []
        preset_name = str(p.get("preset") or "").strip()
        for tr in matched:
            tid = str(tr["id"])
            try:
                tinfo = _engine_call(engine, "track_get_info", {"id": tid}) or {}
                existing = (tinfo.get("plugins") or []) if isinstance(tinfo, dict) else []
            except Exception:
                existing = []
            already = False
            for ep in existing:
                if not isinstance(ep, dict):
                    continue
                ep_uid = str(ep.get("uniqueId") or ep.get("unique_id") or "").strip().lower()
                ep_nm = str(ep.get("name") or "").strip().lower()
                if (chosen_uid and ep_uid == chosen_uid.lower()) or (chosen_name and ep_nm == chosen_name.lower()):
                    already = True
                    break
            if already:
                skipped.append({"track_id": tid, "track_name": tr.get("name"), "reason": "already_present"})
                continue

            try:
                if chosen.get("pluginId"):
                    res = _engine_call(engine, "plugin_add_by_plugin_id", {"id": tid, "pluginId": str(chosen["pluginId"])})
                else:
                    res = _engine_call(engine, "plugin_add_by_unique_id", {"id": tid, "uniqueId": chosen_uid, "type": str(chosen.get("type") or "")})
                entry = {"track_id": tid, "track_name": tr.get("name"), "plugin": chosen_name}
                if preset_name and isinstance(res, dict) and res.get("pluginIndex") is not None:
                    try:
                        _engine_call(engine, "plugin_load_preset", {
                            "track_id": tid, "processor_id": str(int(res["pluginIndex"])), "preset": preset_name,
                        })
                        entry["preset"] = preset_name
                    except Exception as pe:
                        entry["preset_note"] = str(pe)
                added.append(entry)
            except Exception as e:
                errors.append({"track_id": tid, "track_name": tr.get("name"), "error": str(e)})
        return {"ok": len(added) > 0 or (len(skipped) > 0 and not errors), "added": added, "skipped": skipped, "errors": errors}

    # ── Remix Version Snapshots & Cross-Version Copy/Paste ──
    if act == "remix_versions_list":
        from hypnomix.app import daw_remix_snapshots as DRS
        sp, refused = _remix_anchor(engine, p)
        if refused:
            return refused
        return DRS.list_remix_versions(sp, engine=engine)

    if act == "remix_version_create":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        from hypnomix.app import daw_remix_snapshots as DRS
        sp, refused = _remix_anchor(engine, p)
        if refused:
            return refused
        return DRS.create_remix_version(
            engine,
            str(p.get("name") or "New Remix Version"),
            session_path=sp,
            switch_to=bool(p.get("switch_to", True)),
            prune_other_remix_tracks=bool(p.get("prune_other_remix_tracks", p.get("lean", False))),
            keep_track_ids=p.get("keep_track_ids"),
        )

    if act == "remix_version_switch":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        from hypnomix.app import daw_remix_snapshots as DRS
        sp, refused = _remix_anchor(engine, p)
        if refused:
            return refused
        target = str(p.get("version_id") or p.get("path") or p.get("name") or "").strip()
        if not target:
            raise ValueError("remix_version_switch requires 'version_id', 'name', or 'path'")
        return DRS.switch_remix_version(engine, target, session_path=sp)

    if act == "remix_layout_mode":
        from hypnomix.app import daw_remix_snapshots as DRS
        sp, refused = _remix_anchor(engine, p)
        if refused:
            return refused
        mode = str(p.get("mode") or "one_at_a_time").strip().lower()
        return DRS.set_layout_mode(sp, mode=mode)

    if act == "remix_copy_track":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.copy_from_session(
            engine,
            kind=str(p.get("kind") or "track"),
            track_id=p.get("track_id") or p.get("id"),
            region_id=p.get("region_id"),
            source_version=str(p.get("source_version") or ""),
        )

    if act == "remix_paste_track":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.paste_into_session(
            engine,
            target_track_id=p.get("target_track_id") or p.get("track_id"),
            target_bar=p.get("target_bar"),
        )

    # ── Session Management ──
    if act == "session_list_recent":
        music_dir = Path.home() / "Music" / "HypnoMix"
        projects = []
        if music_dir.exists():
            for child in sorted(music_dir.iterdir()):
                if child.is_dir():
                    ards = sorted(f.name for f in child.glob("*.ardour") if not f.name.endswith(".autosave.ardour"))
                    if ards:
                        projects.append({"folder": child.name, "snapshots": ards[:10]})
        return {"ok": True, "projects": projects}

    if act == "session_save":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        return {"ok": True, "result": _engine_call(engine, "session_save")}

    if act == "session_snapshot":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        return {"ok": True, "result": _engine_call(engine, "session_quick_snapshot", {
            "switchToSnapshot": bool(p.get("switch", False)),
        })}

    if act == "session_undo":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        steps = max(1, min(20, int(p.get("steps") or 1)))
        results = [_engine_call(engine, "session_undo") for _ in range(steps)]
        return {"ok": True, "undone_steps": steps, "last": results[-1]}

    if act == "session_redo":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        steps = max(1, min(20, int(p.get("steps") or 1)))
        results = [_engine_call(engine, "session_redo") for _ in range(steps)]
        return {"ok": True, "redone_steps": steps, "last": results[-1]}

    # ── Universal Engine MCP Escape Hatch ──
    if act == "engine_list_all_tools":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        from hypnomix.app import daw_assist as DA
        q = str(p.get("search") or "").strip().lower()
        tools = [
            {"name": t.get("name"), "description": str(t.get("description") or "")[:120]}
            for t in (engine.tools() or [])
            if t.get("name") and t.get("name") not in DA.NEVER_OFFERED
            and (not q or q in str(t.get("name")).lower() or q in str(t.get("description") or "").lower())
        ]
        return {"ok": True, "count": len(tools), "tools": tools}

    def _validate_and_prepare_step(tname: str, targs: dict[str, Any], allow_destructive: bool,
                                   compute_undo: bool = True) -> tuple[str, dict[str, Any] | None]:
        from hypnomix.app import daw_assist as DA
        from hypnomix.app import chat as _CH
        if tname in DA.NEVER_OFFERED:
            raise ValueError(f"{tname!r} is an internal app-only tool and cannot be called from chat")
        if tname in ("session_export_mix", "track_bounce"):
            prob = DA.export_problem(targs)
            if prob:
                raise ValueError(prob)
        prob = DA.page_command_problem(tname, targs, lambda rn, ra: _engine_call(engine, rn, ra, timeout=10.0))
        if prob:
            raise ValueError(prob)
        is_dest = (
            tname in _CH.DESTRUCTIVE_DAW_TOOLS
            or bool(_CH._DESTRUCTIVE_NAME_RE.search(tname))
        )
        if is_dest and not allow_destructive and _CH.autonomy_mode() != "never_ask":
            raise ValueError(f"{tname!r} is a destructive/save/export tool and requires user approval")
        uk, _ = DA.undo_info(tname)
        uc = None
        if uk == "back" and compute_undo:
            try:
                from hypnomix.app import measure_mix as MM
                def _read(rn, ra):
                    return _engine_call(engine, rn, ra, timeout=10.0)
                tup = MM.undo_for(_read, tname, targs)
                if isinstance(tup, (tuple, list)) and len(tup) == 2 and tup[0]:
                    uc = {"tool": str(tup[0]), "args": dict(tup[1] or {})}
            except Exception:
                uc = None
        return uk, uc

    allow_dest = bool(p.get("_approved"))

    if act == "engine_call_tool":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        tname = str(p.get("tool") or p.get("name") or "").strip()
        if not tname:
            raise ValueError("engine_call_tool requires 'tool' (exact engine MCP tool name)")
        targs = p.get("arguments") if isinstance(p.get("arguments"), dict) else {}
        uk, uc = _validate_and_prepare_step(tname, targs, allow_dest)
        res = _engine_call(engine, tname, targs)
        undo_entry = {"tool": tname, "title": tname, "undo_kind": uk, "undo_call": uc}
        return {"ok": True, "tool": tname, "result": res, "undo_kind": uk, "undo_call": uc, "undo_entries": [undo_entry]}

    # ── Batched DAW Execution (run_batch) ──
    if act == "run_batch":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        import time as _time
        steps = p.get("steps") or p.get("calls")
        if not isinstance(steps, list) or not steps:
            raise ValueError("run_batch requires a non-empty 'steps' list of {tool, arguments}")
        if len(steps) > 24:
            raise ValueError("run_batch allows at most 24 steps per call")
        prepared: list[tuple[int, str, dict[str, Any]]] = []
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ValueError(f"run_batch step {idx} must be an object")
            tname = str(step.get("tool") or step.get("name") or "").strip()
            if not tname:
                raise ValueError(f"run_batch step {idx} missing 'tool'")
            targs = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
            _validate_and_prepare_step(tname, targs, allow_dest, compute_undo=False)
            prepared.append((idx, tname, targs))

        continue_on_error = bool(p.get("continue_on_error", False))
        t0 = _time.perf_counter()
        results = []
        undo_entries = []
        failed = 0
        for idx, tname, targs in prepared:
            st0 = _time.perf_counter()
            try:
                uk, uc = _validate_and_prepare_step(tname, targs, allow_dest)
                res = _engine_call(engine, tname, targs)
                results.append({"index": idx, "tool": tname, "ok": True,
                                "ms": round((_time.perf_counter() - st0) * 1000.0, 2), "result": res})
                undo_entries.append({"tool": tname, "title": tname, "undo_kind": uk, "undo_call": uc})
            except Exception as exc:
                failed += 1
                results.append({"index": idx, "tool": tname, "ok": False,
                                "ms": round((_time.perf_counter() - st0) * 1000.0, 2), "error": str(exc)})
                if not continue_on_error:
                    break
        return {
            "ok": failed == 0,
            "completed": len(results) - failed,
            "failed": failed,
            "total_ms": round((_time.perf_counter() - t0) * 1000.0, 2),
            "results": results,
            "undo_entries": undo_entries,
        }

    # ── 100% Local Mix Check (Peak/RMS, Crest, Stereo Correlation, Octave Bands) ──
    if act == "mix_check":
        from hypnomix.app import daw_local_tools as DLT
        audio_path = p.get("audio_path") or p.get("path") or p.get("file")
        if not audio_path:
            raise ValueError("mix_check requires 'audio_path' (path to WAV/FLAC/AIFF file)")
        return DLT.run_mix_check(
            audio_path,
            start_sec=float(p["start_sec"]) if p.get("start_sec") is not None else None,
            end_sec=float(p["end_sec"]) if p.get("end_sec") is not None else None,
        )

    # ── 100% Local Align MIDI to Audio ──
    if act == "align_midi_to_audio":
        from hypnomix.app import daw_local_tools as DLT
        audio_path = p.get("audio_path") or p.get("path") or p.get("file")
        notes = p.get("notes")
        if not audio_path:
            raise ValueError("align_midi_to_audio requires 'audio_path'")
        if not isinstance(notes, list):
            raise ValueError("align_midi_to_audio requires 'notes' (list of MIDI note dicts)")
        return DLT.align_midi_to_audio(
            audio_path,
            notes,
            bpm=float(p.get("bpm") or 120.0),
            max_shift_ms=float(p.get("max_shift_ms") or 80.0),
            strength=float(p.get("strength") if p.get("strength") is not None else 1.0),
        )

    # ── Session Lyrics: scan, inspect, search by lyric phrase, edit/save, export .txt ──
    if act in ("lyrics_get", "lyrics_find", "lyrics_scan", "lyrics_save", "lyrics_export"):
        from hypnomix.app import daw_lyrics as DLY
        sp, err = _remix_anchor(engine, p)
        if err:
            return err
        sess_dir = Path(str(sp)).parent if (sp and Path(str(sp)).is_file()) else (Path(str(sp)) if sp else None)

        if act == "lyrics_get":
            if not sess_dir or not sess_dir.is_dir():
                return {"ok": False, "error": "open a HypnoDAW session first"}
            data = DLY.load(sess_dir)
            return {"ok": True, "count": len(data.get("lines") or []), **data}

        if act == "lyrics_find":
            query = str(p.get("query") or p.get("lyric") or p.get("text") or "").strip()
            if not query:
                raise ValueError("lyrics_find requires 'query' (a lyric word or phrase to locate)")
            lines = p.get("lines")
            if lines is None:
                if not sess_dir or not sess_dir.is_dir():
                    return {"ok": False, "error": "open a HypnoDAW session first"}
                lines = DLY.load(sess_dir).get("lines") or []
            matches = DLY.find_lyrics(lines, query, limit=int(p.get("limit") or 8))
            return {"ok": True, "query": query, "count": len(matches), "matches": matches}

        if act == "lyrics_scan":
            audio_path = p.get("audio_path") or p.get("path")
            if not audio_path and sess_dir and sess_dir.is_dir():
                found = DLY.find_session_vocal_audio(sess_dir)
                if found:
                    audio_path = str(found)
            if not audio_path:
                return {"ok": False, "error": "no vocal audio file found; pass 'audio_path' or open a session with audio"}
            bpm = float(p.get("bpm") or 120.0)
            bpb = int(p.get("beats_per_bar") or 4)
            res = DLY.scan_lyrics_from_audio(
                audio_path,
                bpm=bpm,
                beats_per_bar=bpb,
                language=str(p.get("language") or "en"),
                lyrics_text=p.get("lyrics_text"),
                allow_asr=bool(p.get("allow_asr", True)),
            )
            if sess_dir and sess_dir.is_dir() and bool(p.get("save", True)) and DLY.load(sess_dir).get("lines"):
                # a scan runs without a yes, so it never takes the place of lyrics that are there (somebody may have put them right)
                res["saved"] = False
                res["note"] = "This song has lyrics already, and they were left as they are. lyrics_save replaces them, after the person's yes."
            elif sess_dir and sess_dir.is_dir() and bool(p.get("save", True)):
                saved = DLY.save(
                    sess_dir,
                    res["lines"],
                    bpm=bpm,
                    beats_per_bar=bpb,
                    source=res.get("source") or "scan",
                    language=res.get("language") or "en",
                    audio_file=res.get("audio_file") or Path(str(audio_path)).name,
                )
                res["lines"] = saved["lines"]
                res["saved"] = True
            return {"ok": True, "count": len(res.get("lines") or []), **res}

        if act == "lyrics_save":
            if not sess_dir or not sess_dir.is_dir():
                return {"ok": False, "error": "open a HypnoDAW session first"}
            bpm = float(p.get("bpm") or 120.0)
            bpb = int(p.get("beats_per_bar") or 4)
            lines = p.get("lines")
            if lines is None and isinstance(p.get("text"), str):
                lines = DLY.parse_lyrics_text(p["text"], bpm=bpm, beats_per_bar=bpb)
            saved = DLY.save(sess_dir, lines or [], bpm=bpm, beats_per_bar=bpb, source="manual")
            return {"ok": True, "count": len(saved.get("lines") or []), **saved}

        if act == "lyrics_export":
            folder = str(p.get("folder") or "~/Music/HypnoMix Exports")
            name = str(p.get("name") or p.get("filename") or "Untitled_lyrics.txt")
            raw_text = p.get("text") if isinstance(p.get("text"), str) else None
            lines = p.get("lines")
            if raw_text is None and lines is None and sess_dir and sess_dir.is_dir():
                lines = DLY.load(sess_dir).get("lines") or []
            return DLY.export_lyrics_txt(
                folder,
                name,
                lines=lines,
                raw_text=raw_text,
                include_timestamps=bool(p.get("include_timestamps", False)),
                title=str(p.get("title") or ""),
            )

    # ── Dynamic Store AI Tool Recommendations (our picks and the top of our list, free & available) ──
    if act == "store_recommend_tools":
        from hypnomix.store import ai_registry as AIR
        installed = list(p.get("installed_plugins") or [])
        if not installed and engine is not None and engine.connected():
            try:
                av = _engine_call(engine, "plugin_list_available") or {}
                plist = av.get("plugins") if isinstance(av, dict) else (av or [])
                installed = [str(x.get("name") or "") for x in plist if isinstance(x, dict) and x.get("name")]
            except Exception:
                pass
        return AIR.recommend_for_intent(
            str(p.get("prompt") or ""),
            feature=str(p.get("feature") or "custom_instrument"),
            installed_names=installed,
            min_order=int(p.get("min_order") or AIR.DEFAULT_MIN_ORDER),
            want_mpe=bool(p.get("want_mpe", False)),
            limit=int(p.get("limit") or 3),
        )

    # ── Custom MIDI Instrument / FX Device Planner & Builder ──
    if act == "custom_device_plan":
        from hypnomix.app import daw_custom_device as DCD
        installed = list(p.get("installed_plugins") or [])
        if not installed and engine is not None and engine.connected():
            try:
                av = _engine_call(engine, "plugin_list_available") or {}
                plist = av.get("plugins") if isinstance(av, dict) else (av or [])
                installed = [str(x.get("name") or "") for x in plist if isinstance(x, dict) and x.get("name")]
            except Exception:
                pass
        return DCD.plan_custom_device(
            str(p.get("prompt") or ""),
            kind=str(p.get("kind") or "auto"),
            archetype_id=p.get("archetype_id"),
            name=p.get("name"),
            installed_plugins=installed,
            connected_controllers=p.get("connected_controllers"),
            quality_priority=str(p.get("quality_priority") or "quality"),
            bpm=float(p.get("bpm") or 128.0),
            key=str(p.get("key") or "C minor"),
        )

    if act == "custom_device_build":
        from hypnomix.app import daw_custom_device as DCD
        try:
            return DCD.build_custom_device(
                p,
                engine=engine,
                save_to_library=bool(p.get("save_to_library", True)),
            )
        except DCD.BuildFailed as e:          # nothing was kept on the engine: say so plainly, never "built"
            return dict({"ok": False, "built": False, "error": str(e)}, **e.report)

    if act == "custom_device_wtscript":       # writes one new file, so it runs only after the person said yes
        from hypnomix.app import surge_wtscript as SWT
        try:
            made = SWT.save_surge_wtscript(p.get("prompt"), name=p.get("name"), style=p.get("style"),
                                           frames=p.get("frames"), hq=p.get("hq") is True)
        except SWT.SurgeNotReady as e:
            return {"ok": False, "error": str(e), "surge": e.status}
        return {k: v for k, v in made.items() if k not in ("lua", "wtscript_xml")}

    raise ValueError(f"unhandled action: {act}")
