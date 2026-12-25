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
        if can_live and buf:
            result = _engine_call(engine, "audio_set_device", {"bufferSize": int(buf)})
            applied = True
        return {"ok": True, "mode": mode, "recommendation": rec, "applied_live": applied, "engine_result": result}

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
        return {"ok": True, "taste": DI.taste_status()}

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

        # Resolve plugin uniqueId/name from engine's plugin_list
        aliases = HYPNO_PLUGIN_ALIASES.get(plugin_req.lower(), (plugin_req,))
        search_res = _engine_call(engine, "plugin_list", {"search": aliases[0]}) or {}
        plist = search_res.get("plugins") if isinstance(search_res, dict) else (search_res or [])
        chosen = None
        for cand in plist:
            nm = str(cand.get("name") or "").lower()
            uid = str(cand.get("uniqueId") or "").lower()
            if any(a.lower() in nm or a.lower() == uid for a in aliases):
                chosen = cand
                break
        if chosen is None and plist:
            chosen = plist[0]

        added, errors = [], []
        preset_name = str(p.get("preset") or "").strip()
        for tr in matched:
            tid = str(tr["id"])
            add_args: dict[str, Any] = {"id": tid}
            if chosen and chosen.get("uniqueId"):
                add_args["uniqueId"] = chosen["uniqueId"]
                if chosen.get("type"):
                    add_args["type"] = chosen["type"]
            else:
                add_args["name"] = aliases[0]
            try:
                res = _engine_call(engine, "plugin_add", add_args)
                entry = {"track_id": tid, "track_name": tr.get("name"), "plugin": (chosen or {}).get("name") or aliases[0]}
                if preset_name and isinstance(res, dict) and res.get("pluginIndex") is not None:
                    try:
                        _engine_call(engine, "plugin_load_preset", {
                            "id": tid, "pluginIndex": int(res["pluginIndex"]), "preset": preset_name,
                        })
                        entry["preset"] = preset_name
                    except Exception as pe:
                        entry["preset_note"] = str(pe)
                added.append(entry)
            except Exception as e:
                errors.append({"track_id": tid, "track_name": tr.get("name"), "error": str(e)})
        return {"ok": len(added) > 0, "added": added, "errors": errors}

    # ── Remix Version Snapshots & Cross-Version Copy/Paste ──
    if act == "remix_versions_list":
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.list_versions(p.get("session_path") or p.get("session_dir"))

    if act == "remix_version_create":
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.create_version(
            p.get("session_path") or p.get("session_dir"),
            name=str(p.get("name") or "New Remix Version"),
            base_version=p.get("base_version"),
            lean=bool(p.get("lean", True)),
        )

    if act == "remix_version_switch":
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.switch_version(
            p.get("session_path") or p.get("session_dir"),
            version_id=str(p.get("version_id") or p.get("name") or ""),
        )

    if act == "remix_layout_mode":
        from hypnomix.app import daw_remix_snapshots as DRS
        mode = str(p.get("mode") or "single").strip().lower()
        return DRS.set_layout_mode(p.get("session_path") or p.get("session_dir"), mode=mode)

    if act == "remix_copy_track":
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.copy_to_clipboard(p)

    if act == "remix_paste_track":
        from hypnomix.app import daw_remix_snapshots as DRS
        return DRS.paste_from_clipboard(p)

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

    if act == "engine_call_tool":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        from hypnomix.app import daw_assist as DA
        tname = str(p.get("tool") or p.get("name") or "").strip()
        if not tname:
            raise ValueError("engine_call_tool requires 'tool' (exact engine MCP tool name)")
        if tname in DA.NEVER_OFFERED:
            raise ValueError(f"{tname!r} is an internal app-only tool and cannot be called from chat")
        targs = p.get("arguments") if isinstance(p.get("arguments"), dict) else {}
        res = _engine_call(engine, tname, targs)
        return {"ok": True, "tool": tname, "result": res}

    # ── Batched DAW Execution (run_batch) ──
    if act == "run_batch":
        if not engine.connected():
            raise RuntimeError("engine is not connected")
        import time as _time
        from hypnomix.app import daw_assist as DA
        steps = p.get("steps") or p.get("calls")
        if not isinstance(steps, list) or not steps:
            raise ValueError("run_batch requires a non-empty 'steps' list of {tool, arguments}")
        if len(steps) > 24:
            raise ValueError("run_batch allows at most 24 steps per call")
        continue_on_error = bool(p.get("continue_on_error", False))
        t0 = _time.perf_counter()
        results = []
        failed = 0
        for idx, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ValueError(f"run_batch step {idx} must be an object")
            tname = str(step.get("tool") or step.get("name") or "").strip()
            if not tname:
                raise ValueError(f"run_batch step {idx} missing 'tool'")
            if tname in DA.NEVER_OFFERED:
                raise ValueError(f"{tname!r} is an internal app-only tool and cannot be called from chat")
            targs = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
            st0 = _time.perf_counter()
            try:
                res = _engine_call(engine, tname, targs)
                results.append({"index": idx, "tool": tname, "ok": True,
                                "ms": round((_time.perf_counter() - st0) * 1000.0, 2), "result": res})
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

    # ── Dynamic Store AI Tool Recommendations (rating >= 4.6, popularity >= 80) ──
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
            min_rating=float(p.get("min_rating") or AIR.DEFAULT_MIN_RATING),
            min_popularity=int(p.get("min_popularity") or AIR.DEFAULT_MIN_POPULARITY),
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
        return DCD.build_custom_device(
            p,
            engine=engine,
            save_to_library=bool(p.get("save_to_library", True)),
        )

    if act == "custom_device_wtscript":
        from hypnomix.app import surge_wtscript as SWT
        return SWT.generate_surge_wtscript(
            str(p.get("prompt") or ""),
            name=p.get("name"),
            style=p.get("style"),
            frames=int(p.get("frames") or SWT.DEFAULT_FRAMES),
            hq=p.get("hq"),
            custom_lua=p.get("custom_lua"),
            save=bool(p.get("save", True)),
            output_dir=p.get("output_dir"),
        )

    raise ValueError(f"unhandled action: {act}")
