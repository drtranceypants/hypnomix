"""HypnoDAW · Groove Drummer Backend, Audio-to-Kit Slicer, Preset SFZ Builder & Engine Applier.

Routes (wired into server.py / daw.py):
  GET  /api/daw/groove_drummer/presets          -> styles, arrangement templates, kit_presets, defaults, GM map
  POST /api/daw/groove_drummer/analyze_seed     -> extract Groove DNA from MIDI notes, .mid file, or audio loop
                                                   (and slice one-shot WAV + .sfz kit when slice_kit=True)
  POST /api/daw/groove_drummer/slice_audio_kit  -> slice recorded audio loop into GM drum WAVs + .sfz + Groove DNA
  POST /api/daw/groove_drummer/generate         -> generate multi-section humanized drums + turnarounds with
                                                   seed_mode (none | selected_clip | midi_clip | audio_clip),
                                                   kit_mode (sliced_from_audio | new_kit | current_kit), and
                                                   kit_preset (studio_acoustic | tight_indie_dry | dusty_boombap |
                                                   warm_club | vintage_70s), and optionally apply to HypnoDAW.
"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

from hypnomix.session import groove_drummer as GD

SFIZZ_URI = "http://sfztools.github.io/sfizz"
SFIZZ_PROP_URI = "http://sfztools.github.io/sfizz:sfzfile"
FLUIDSYNTH_URI = "urn:ardour:a-fluidsynth"

VALID_SEED_MODES = frozenset({"none", "selected_clip", "midi_clip", "audio_clip"})
VALID_KIT_MODES = frozenset({"sliced_from_audio", "new_kit", "current_kit"})
MAX_SMF_BYTES = 16 * 1024 * 1024     # a seed .mid is a few KB; anything larger is not read into memory


def _opt_float(value: Any, lo: float | None = None, hi: float | None = None) -> float | None:
    """A number the page sent, or None when it is missing, empty, not a number, NaN or infinity (the generator then
    uses the style's own value). Kept inside [lo, hi] when given."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(f):
        return None
    if lo is not None:
        f = max(lo, f)
    if hi is not None:
        f = min(hi, f)
    return f


def _opt_bpm(value: Any) -> float | None:
    f = _opt_float(value)
    return max(20.0, min(400.0, f)) if f is not None and f > 0 else None


def _opt_secs(start: Any, end: Any) -> tuple[float | None, float | None]:
    """(start_sec, end_sec) of a selection: never negative, and an end that is not after the start means "to the end"."""
    a, b = _opt_float(start, 0.0), _opt_float(end, 0.0)
    if b is not None and b <= (a or 0.0):
        b = None
    return a, b


def _home_root() -> Path:
    home = os.environ.get("HYPNOMIX_HOME", "").strip()
    return Path(home).expanduser() if home else Path("~/.hypnomix").expanduser()


def _safe_output_dir(raw: Any, session: str | Path | None) -> Path:
    """A kit folder named by the caller: only inside the open session's folder or HypnoMix's own folder (a path
    with `..` or one that points elsewhere is refused, so slicing never writes WAVs into an arbitrary folder)."""
    try:
        want = Path(str(raw)).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise ValueError("the kit folder could not be used") from None
    for root in (_session_folder(session), _home_root()):
        if root is None:
            continue
        try:
            want.relative_to(root.resolve())
            return want
        except (OSError, ValueError):
            continue
    raise ValueError("the kit folder must be inside the session folder")


def _session_folder(session: str | Path | None = None) -> Path | None:
    if not session:
        return None
    try:
        p = Path(str(session)).expanduser()
        sdir = p.parent if (p.suffix.lower() == ".ardour" or p.is_file()) else p
        return sdir if sdir.is_dir() else None
    except (OSError, RuntimeError, ValueError):     # a ~name that is no user, or a path the system will not take
        return None


def _samples_root_dir(session: str | Path | None = None) -> Path:
    sdir = _session_folder(session)
    if sdir is not None:
        return sdir / "Samples"
    return _home_root() / "sounds" / "Samples"


def _preset_kit_dir(kit_preset: str, session: str | Path | None = None) -> Path:
    pid = GD.resolve_kit_preset_id(kit_preset)
    sdir = _session_folder(session)
    if sdir is not None:
        return sdir / "Samples" / f"GrooveDrummer_Kit_{pid}"
    return _home_root() / "sounds" / "groove_drummer_kits" / pid


def _sliced_kit_dir(source_name: str, session: str | Path | None = None) -> Path:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(source_name or "AudioSeed")).strip("_")[:40] or "AudioSeed"
    return _samples_root_dir(session) / f"GrooveDrummer_{slug}"


def ensure_groove_drummer_kit(kit_id_or_char: str = "studio_acoustic", session: str | Path | None = None) -> dict[str, Any]:
    """Build or reuse a multi-velocity stereo WAV + `.sfz` (+ `.sf2` fallback) built-in kit preset."""
    pid = GD.resolve_kit_preset_id(kit_id_or_char)
    out_dir = _preset_kit_dir(pid, session=session)
    return GD.build_kit_preset_sfz(pid, out_dir)


# ---------------------------------------------------------------------------
# Standard MIDI File (.mid) Reader for Seed Analysis & Export Writer
# ---------------------------------------------------------------------------
def _read_vlq(data: bytes, pos: int) -> tuple[int, int]:
    val = 0
    for _ in range(4):                       # a variable-length number is at most 4 bytes; a damaged file could
        if pos >= len(data):                 # otherwise chain continuation bytes into one enormous number
            break
        b = data[pos]
        pos += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, pos


def _parse_smf_notes(path: Path) -> tuple[list[dict[str, Any]], float, float]:
    """Lightweight Standard MIDI File (.mid) reader returning `(notes, max_beat, bpm)`."""
    if path.stat().st_size > MAX_SMF_BYTES:
        raise ValueError("that MIDI file is too large to read as a drum seed")
    raw = path.read_bytes()
    if len(raw) < 18 or raw[:4] != b"MThd":
        raise ValueError("not a valid Standard MIDI File (.mid)")
    hdr_len = int.from_bytes(raw[4:8], "big")
    tpq = int.from_bytes(raw[12:14], "big")
    if tpq <= 0 or (tpq & 0x8000):
        tpq = 480
    pos = 8 + hdr_len
    notes: list[dict[str, Any]] = []
    bpm = 120.0
    max_beat = 0.0

    while pos + 8 <= len(raw):
        chunk_id = raw[pos : pos + 4]
        chunk_len = int.from_bytes(raw[pos + 4 : pos + 8], "big")
        pos += 8
        end = min(len(raw), pos + chunk_len)
        if chunk_id != b"MTrk":
            pos = end
            continue
        t_ticks = 0
        running = 0
        active: dict[tuple[int, int], tuple[int, int]] = {}
        p = pos
        while p < end:
            delta, p = _read_vlq(raw, p)
            t_ticks += delta
            if p >= end:
                break
            st = raw[p]
            if st == 0xFF:
                p += 1
                if p >= end:
                    break
                mtype = raw[p]
                p += 1
                mlen, p = _read_vlq(raw, p)
                mdata = raw[p : p + mlen]
                p += mlen
                if mtype == 0x51 and len(mdata) == 3:
                    usec = int.from_bytes(mdata, "big")
                    if usec > 0 and 20.0 <= 60_000_000.0 / usec <= 400.0:     # a tempo no song has is not believed
                        bpm = round(60_000_000.0 / usec, 2)
                continue
            if st in (0xF0, 0xF7):
                p += 1
                slen, p = _read_vlq(raw, p)
                p += slen
                continue
            if st & 0x80:
                running = st
                p += 1
            else:
                st = running
            cmd = st & 0xF0
            ch = st & 0x0F
            if cmd in (0xC0, 0xD0):
                p += 1
                continue
            if p + 1 >= end:
                break
            d1, d2 = raw[p], raw[p + 1]
            p += 2
            if cmd == 0x90 and d2 > 0:
                active[(ch, d1)] = (t_ticks, d2)
            elif cmd == 0x80 or (cmd == 0x90 and d2 == 0):
                prev = active.pop((ch, d1), None)
                if prev is not None:
                    on_t, vel = prev
                    sb = on_t / float(tpq)
                    dur = max(0.05, (t_ticks - on_t) / float(tpq))
                    max_beat = max(max_beat, sb + dur)
                    notes.append({"pitch": d1, "start_time": sb, "duration": dur, "velocity": vel})
        pos = end
    return notes, max_beat, bpm


def write_song_midi_files(song: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """Write per-section `.mid` files + full-song `.mid` into `<out_dir>/midifiles/`."""
    midi_dir = out_dir / "midifiles"
    midi_dir.mkdir(parents=True, exist_ok=True)
    section_files = []
    for clip in song.get("clips", []):
        idx = int(clip["index"]) + 1
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(clip["name"])).strip("_")[:48] or f"Section_{idx}"
        fpath = GD.write_clip_smf(midi_dir / f"{idx:02d}_{slug}.mid", clip)
        section_files.append({"index": clip["index"], "name": clip["name"], "path": str(fpath)})
    full_path = GD.write_song_smf(midi_dir / "00_Full_Arrangement.mid", song)
    return {"full_midi_path": str(full_path), "section_midi_files": section_files}


# ---------------------------------------------------------------------------
# Direct Application to Running HypnoDAW Engine via MCP
# ---------------------------------------------------------------------------
def _notes_to_engine_midi_json(notes: list[dict[str, Any]]) -> dict[str, Any]:
    events = []
    for n in sorted(notes, key=lambda x: (x["start_time"], x["pitch"])):
        st = max(0.0, float(n["start_time"]))
        bar0 = int(math.floor(st / 4.0 + 1e-9))
        rem = max(0.0, st - bar0 * 4.0)
        events.append({
            "bar": bar0 + 1,
            "b": round(1.0 + rem, 5),
            "n": max(0, min(127, int(n["pitch"]))),
            "v": max(1, min(127, int(n["velocity"]))),
            "l": round(max(0.05, float(n["duration"])), 5),
            "channel": 1,
        })
    return {
        "ticks_per_quarter": 1920,
        "time_signature": "4/4",
        "channel_base": "one",
        "midi_events": events,
    }


def _engine_call(engine: Any, tool: str, args: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    try:
        rpc_fn = getattr(engine, "rpc", None)
        if callable(rpc_fn):
            code, raw = rpc_fn(payload)
        else:
            code, raw = engine.call(payload)
        res = (json.loads(raw or b"{}") or {}).get("result") or {}
        if code != 200 or res.get("isError"):
            return False, res
        sc = res.get("structuredContent")
        if sc is None:
            txt = "".join(c.get("text", "") for c in (res.get("content") or []) if isinstance(c, dict))
            try:
                sc = json.loads(txt) if txt else {}
            except ValueError:
                sc = {"text": txt}
        return True, (sc if isinstance(sc, dict) else {})
    except Exception as exc:
        return False, {"error": str(exc)}


def apply_song_to_engine(
    song: dict[str, Any],
    kit_info: dict[str, Any] | None,
    kit_mode: str = "new_kit",
    target_track_id: str | None = None,
    sync_tempo: bool = False,
) -> dict[str, Any]:
    """Create (or reuse for `current_kit`) a MIDI drum track on the live HypnoDAW engine,
    load `sfizz` with the `.sfz` kit when `kit_mode` is `sliced_from_audio` or `new_kit` (falling back
    to `a-fluidsynth` + `.sf2`), import all section MIDI clips, and place section locators."""
    from hypnomix.app import daw as DW

    eng = DW.ENGINE
    if not eng.connected():
        return {"applied": False, "reason": "engine not connected"}

    avail_tools = {str(t.get("name")) for t in (eng.tools() or []) if isinstance(t, dict)}
    kit_label = (kit_info or {}).get("label") or GD.STYLES[song["style"]]["label"]
    track_name = f"Groove Drummer ({kit_label})"[:48]
    notes_log: list[str] = []

    tempo_set = False
    if sync_tempo and "tempo_set_points" in avail_tools:
        tempo_set, _ = _engine_call(eng, "tempo_set_points", {"mode": "replace-all", "points": [{"bar": 1, "beat": 1.0, "bpm": song["bpm"]}]})

    track_id = str(target_track_id or "").strip() if kit_mode == "current_kit" else ""
    proc_id = None

    if not track_id:
        want_inst = SFIZZ_URI if (kit_mode != "current_kit" and kit_info) else None
        if "track_add_midi" in avail_tools:
            args_tm: dict[str, Any] = {"name": track_name}
            if want_inst:
                args_tm["instrument"] = want_inst
            ok, res = _engine_call(eng, "track_add_midi", args_tm)
            if ok:
                trk = res.get("track") if isinstance(res.get("track"), dict) else {}
                inst = res.get("instrument") if isinstance(res.get("instrument"), dict) else {}
                track_id = str(res.get("trackId") or res.get("track_id") or res.get("id") or trk.get("id") or "")
                proc_id = (res.get("processor_id") or res.get("processorId")
                           or inst.get("processorId") or inst.get("processor_id"))
        if not track_id and "tracks_add" in avail_tools:
            ok, res = _engine_call(eng, "tracks_add", {"type": "midi", "count": 1, "name": track_name})
            if ok:
                created = res.get("created") if isinstance(res.get("created"), dict) else {}
                routes = created.get("routes") if isinstance(created.get("routes"), list) else []
                ids = res.get("ids") if isinstance(res.get("ids"), list) else []
                track_id = str(
                    res.get("id")
                    or (ids[0] if ids else None)
                    or (routes[0].get("id") if routes and isinstance(routes[0], dict) else "")
                    or ""
                )
        if track_id and "route_set_output_auto" in avail_tools:
            # Ensure the AI drum track routes directly to Master (separate from existing groups) so it passes through DJ Mode's Master FX chain
            _engine_call(eng, "route_set_output_auto", {"route_id": track_id})

        if not track_id:
            return {"applied": False, "reason": "could not create MIDI track in engine", "tempo_set": tempo_set}

        if "track_rename" in avail_tools:
            _engine_call(eng, "track_rename", {"id": track_id, "newName": track_name})
        if "track_set_color" in avail_tools:
            _engine_call(eng, "track_set_color", {"track_id": track_id, "color": "#d4845a"})
        if "track_set_fader_db" in avail_tools:
            _engine_call(eng, "track_set_fader_db", {"id": track_id, "db": -3.5})

    # Load SFZ kit (either sliced_from_audio or new_kit preset) unless kit_mode == "current_kit"
    kit_loaded = (kit_mode == "current_kit")
    if kit_mode != "current_kit" and kit_info and kit_info.get("sfz_path"):
        if "plugin_add_by_unique_id" in avail_tools and proc_id is None:
            ok_p, _ = _engine_call(
                eng,
                "plugin_add_by_unique_id",
                {"id": track_id, "uniqueId": SFIZZ_URI, "type": "lv2", "position": 0, "enabled": True},
            )
            if ok_p:
                proc_id = 0

        if proc_id is not None:
            if "plugin_set_property" in avail_tools:
                ok_sfz, _ = _engine_call(
                    eng,
                    "plugin_set_property",
                    {
                        "id": track_id,
                        "trackId": track_id,
                        "pluginIndex": 0,
                        "propertyUri": SFIZZ_PROP_URI,
                        "value": kit_info["sfz_path"],
                        "valueType": "path",
                    },
                )
                kit_loaded = ok_sfz
            if not kit_loaded and "plugin_set_file" in avail_tools:
                ok_sfz, _ = _engine_call(
                    eng,
                    "plugin_set_file",
                    {"id": track_id, "pluginIndex": 0, "property": SFIZZ_PROP_URI, "path": kit_info["sfz_path"]},
                )
                kit_loaded = ok_sfz
            if kit_loaded:
                notes_log.append(f"Loaded sfizz with {kit_info['label']} (.sfz)")

        if not kit_loaded and kit_info.get("sf2_path") and "instrument_set" in avail_tools and "sf2_load" in avail_tools:
            ok_i, r_i = _engine_call(eng, "instrument_set", {"track_id": track_id, "instrument": FLUIDSYNTH_URI})
            if ok_i:
                inst = r_i.get("instrument") if isinstance(r_i.get("instrument"), dict) else {}
                pid = inst.get("processorId") or inst.get("processor_id") or r_i.get("processorId") or r_i.get("processor_id")
                arg_sf2 = {"track_id": track_id, "path": kit_info["sf2_path"]}
                if pid is not None:
                    arg_sf2["processor_id"] = str(pid)
                ok_s, _ = _engine_call(eng, "sf2_load", arg_sf2)
                if ok_s:
                    kit_loaded = True
                    notes_log.append(f"Loaded a-fluidsynth with {kit_info['label']} (.sf2)")

    # Import section MIDI clips onto the timeline
    regions_created = 0
    for clip in song.get("clips", []):
        start_bar = int(clip["start_bar"])
        end_bar = start_bar + int(clip["bars"])
        midi_json = _notes_to_engine_midi_json(clip["notes"])
        if "midi_note_import_json_to_new_region_bbt" in avail_tools:
            ok_r, _ = _engine_call(
                eng,
                "midi_note_import_json_to_new_region_bbt",
                {
                    "trackId": track_id,
                    "name": clip["name"],
                    "startBar": start_bar,
                    "startBeat": 1.0,
                    "endBar": end_bar,
                    "endBeat": 1.0,
                    "midi": midi_json,
                },
            )
            if ok_r:
                regions_created += 1
                continue
        if "midi_region_add_bbt" in avail_tools and "midi_note_import_json_into_region" in avail_tools:
            ok_reg, r_reg = _engine_call(
                eng,
                "midi_region_add_bbt",
                {
                    "trackId": track_id,
                    "name": clip["name"],
                    "startBar": start_bar,
                    "startBeat": 1.0,
                    "endBar": end_bar,
                    "endBeat": 1.0,
                },
            )
            reg_id = r_reg.get("regionId") or r_reg.get("id")
            if ok_reg and reg_id:
                ok_imp, _ = _engine_call(
                    eng,
                    "midi_note_import_json_into_region",
                    {"regionId": str(reg_id), "name": clip["name"], "midi": midi_json},
                )
                if ok_imp:
                    regions_created += 1

    markers_created = 0
    if "markers_add" in avail_tools:
        for loc in song.get("locators", []):
            ok_m, _ = _engine_call(
                eng,
                "markers_add",
                {"name": loc["name"], "type": "section", "bar": int(loc["bar"]), "beat": 1.0},
            )
            if ok_m:
                markers_created += 1

    # "applied" is what the page reads to say the drums are in the session: with clips to place and none placed
    # (the engine has no import tool, or every import failed) it is not, and the page then builds them itself.
    placed = regions_created > 0 or not song.get("clips")
    out = {
        "applied": placed,
        "tempo_set": tempo_set,                       # the page keeps it: a file dropped later never replaces it
        "track_id": track_id,
        "track_name": track_name,
        "kit_mode": kit_mode,
        "kit_loaded": kit_loaded,
        "regions_created": regions_created,
        "markers_created": markers_created,
        "notes": notes_log,
    }
    if not placed:
        out["reason"] = "the engine did not take the drum clips"
    return out


# ---------------------------------------------------------------------------
# HTTP Route Handlers
# ---------------------------------------------------------------------------
def _resolve_session(session: str | Path | None) -> str | Path | None:
    if session is not None:
        return session
    try:
        from hypnomix.app import daw as DW
        return DW.session_ref()
    except Exception:
        return None


def handle_get(path: str, q: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]] | None:
    if path == "/api/daw/groove_drummer/presets":
        cat = GD.presets_catalogue()
        try:
            from hypnomix.app import daw as DW
            cat["engine_connected"] = bool(DW.ENGINE.connected())
        except Exception:
            cat["engine_connected"] = False
        return 200, {"ok": True, **cat}
    return None


def handle_post(path: str, body: dict[str, Any] | None, session: str | Path | None = None) -> tuple[int, dict[str, Any]] | None:
    body = body if isinstance(body, dict) else {}
    session = _resolve_session(session)

    if path in ("/api/daw/groove_drummer/analyze_seed", "/api/daw/groove_drummer/slice_audio_kit"):
        try:
            bpm_val = _opt_bpm(body.get("bpm"))
            loop_bars_f = _opt_float(body.get("loop_bars"), 0.0, 64.0)
            loop_bars_val = int(loop_bars_f) if loop_bars_f and loop_bars_f >= 1 else None
            name_val = str(body.get("name") or "").strip() or None
            want_slice = (
                path == "/api/daw/groove_drummer/slice_audio_kit"
                or bool(body.get("slice_kit", False))
                or str(body.get("kit_mode") or "") == "sliced_from_audio"
            )
            fallback_kit = GD.resolve_kit_preset_id(body.get("kit_preset"))

            if isinstance(body.get("midi_notes"), list) and path != "/api/daw/groove_drummer/slice_audio_kit":
                len_b = _opt_float(body.get("length_beats"), 0.0, 4096.0) or None
                dna = GD.analyze_midi_seed(
                    body["midi_notes"],
                    length_beats=len_b,
                    bpm=bpm_val or 120.0,
                    name=name_val or "Selected MIDI Clip",
                )
                return 200, {"ok": True, "seed_dna": dna, "sliced_kit": None}

            file_raw = str(body.get("audio_path") or body.get("file_path") or "").strip()
            if not file_raw:
                return 400, {"ok": False, "error": "provide either midi_notes or audio_path"}
            fp = Path(file_raw).expanduser()
            if not fp.is_file():
                return 404, {"ok": False, "error": f"file not found: {fp.name}"}

            if fp.suffix.lower() in (".mid", ".midi"):
                notes, max_b, smf_bpm = _parse_smf_notes(fp)
                if not notes:
                    return 400, {"ok": False, "error": f"no notes were found in {fp.name}"}
                dna = GD.analyze_midi_seed(
                    notes,
                    length_beats=max_b,
                    bpm=bpm_val or smf_bpm,
                    name=name_val or fp.stem,
                )
                return 200, {"ok": True, "seed_dna": dna, "sliced_kit": None}

            start_sec, end_sec = _opt_secs(body.get("start_sec"), body.get("end_sec"))
            dna = GD.analyze_audio_seed(
                fp,
                bpm=bpm_val,
                loop_bars=loop_bars_val,
                start_sec=start_sec,
                end_sec=end_sec,
                name=name_val or fp.stem,
            )
            sliced_kit = None
            if want_slice:
                out_dir = (
                    _safe_output_dir(body["output_dir"], session)
                    if body.get("output_dir")
                    else _sliced_kit_dir(name_val or fp.stem, session=session)
                )
                sliced_kit = GD.extract_kit_from_audio_seed(
                    fp,
                    output_dir=out_dir,
                    start_sec=start_sec,
                    end_sec=end_sec,
                    fallback_kit_id=fallback_kit,
                )
            return 200, {"ok": True, "seed_dna": dna, "sliced_kit": sliced_kit}
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    if path == "/api/daw/groove_drummer/generate":
        try:
            seed_mode = str(body.get("seed_mode") or "").strip().lower()
            if seed_mode not in VALID_SEED_MODES:
                seed_mode = "audio_clip" if body.get("audio_path") else (
                    "midi_clip" if (body.get("midi_notes") or body.get("seed_dna")) else "none"
                )

            kit_mode = str(body.get("kit_mode") or "new_kit").strip().lower()
            if kit_mode not in VALID_KIT_MODES:
                kit_mode = "new_kit"

            style_id = str(body.get("style") or "indie_pocket")
            if style_id not in GD.STYLES:
                style_id = "indie_pocket"
            style_spec = GD.STYLES[style_id]
            kit_preset = GD.resolve_kit_preset_id(body.get("kit_preset") or style_spec["kit_character"])

            # Resolve seed_dna if caller passed midi_notes or audio_path directly with seed_mode != "none"
            seed_dna = body.get("seed_dna") if isinstance(body.get("seed_dna"), dict) else None
            audio_fp: Path | None = None
            raw_ap = str(body.get("audio_path") or body.get("file_path") or "").strip()
            if raw_ap:
                cand_fp = Path(raw_ap).expanduser()
                if cand_fp.is_file():
                    audio_fp = cand_fp

            start_sec, end_sec = _opt_secs(body.get("start_sec"), body.get("end_sec"))
            bpm_in = _opt_bpm(body.get("bpm"))
            target_track = str(body.get("target_track_id") or "").strip()
            apply_live = bool(body.get("apply_to_engine", False))
            if kit_mode == "current_kit" and apply_live and not target_track:
                # "keep the current track's kit" with no track chosen made a new track with no instrument at all
                # (silent drums, reported as loaded): give that new track the style's kit instead
                kit_mode = "new_kit"

            if seed_mode == "none":
                seed_dna = None
            elif seed_dna is None:
                if isinstance(body.get("midi_notes"), list) and body["midi_notes"]:
                    len_b = _opt_float(body.get("length_beats"), 0.0, 4096.0) or None
                    seed_dna = GD.analyze_midi_seed(
                        body["midi_notes"],
                        length_beats=len_b,
                        bpm=bpm_in or 120.0,
                        name=str(body.get("seed_name") or "MIDI Seed"),
                    )
                elif audio_fp is not None:
                    if audio_fp.suffix.lower() in (".mid", ".midi"):
                        s_notes, max_b, smf_bpm = _parse_smf_notes(audio_fp)
                        seed_dna = GD.analyze_midi_seed(
                            s_notes,
                            length_beats=max_b,
                            bpm=bpm_in or smf_bpm,
                            name=str(body.get("seed_name") or audio_fp.stem),
                        )
                    else:
                        seed_dna = GD.analyze_audio_seed(
                            audio_fp,
                            bpm=bpm_in,
                            start_sec=start_sec,
                            end_sec=end_sec,
                            name=str(body.get("seed_name") or audio_fp.stem),
                        )

            seed_f = _opt_float(body.get("seed"), -2.0 ** 31, 2.0 ** 31)
            seed_val = 42 if seed_f is None else int(seed_f)
            variation = _opt_float(body.get("variation"), 0.0, 1.0)
            song = GD.generate_song(
                style=style_id,
                bpm=bpm_in,
                arrangement=str(body.get("arrangement") or "full_song"),
                sections=body.get("sections") if isinstance(body.get("sections"), list) else None,
                complexity=_opt_float(body.get("complexity")),
                energy=_opt_float(body.get("energy")),
                swing=_opt_float(body.get("swing")),
                pocket_ms=_opt_float(body.get("pocket_ms")),
                humanize=_opt_float(body.get("humanize")),
                fill_amount=_opt_float(body.get("fill_amount")),
                seed=seed_val,
                seed_dna=seed_dna,
                variation=0.45 if variation is None else variation,
            )

            # Build or slice the requested Drum Kit according to kit_mode!
            if kit_mode == "sliced_from_audio" and audio_fp is not None and audio_fp.suffix.lower() not in (".mid", ".midi"):
                s_dir = _sliced_kit_dir(body.get("seed_name") or audio_fp.stem, session=session)
                kit_info = GD.extract_kit_from_audio_seed(
                    audio_fp,
                    output_dir=s_dir,
                    start_sec=start_sec,
                    end_sec=end_sec,
                    fallback_kit_id=kit_preset,
                )
                midi_out_root = s_dir
            elif kit_mode == "current_kit":
                # Keep current track kit, still write SMF files in preset/cache folder for export/drag-drop
                midi_out_root = _preset_kit_dir(kit_preset, session=session)
                kit_info = {
                    "kit_mode": "current_kit",
                    "kit_id": "current_kit",
                    "label": "Current Track Kit",
                    "sfz_path": "",
                    "sf2_path": "",
                    "output_dir": str(midi_out_root),
                    "wav_count": 0,
                    "samples": {},
                    "gm_samples": {},
                }
            else:
                # kit_mode == "new_kit" (or sliced_from_audio requested without an audio file -> clean fallback to new_kit)
                kit_mode = "new_kit"
                kit_info = ensure_groove_drummer_kit(kit_preset, session=session)
                midi_out_root = Path(kit_info["output_dir"])

            midi_info = write_song_midi_files(song, midi_out_root)

            engine_result = {"applied": False}
            if apply_live:
                engine_result = apply_song_to_engine(
                    song,
                    kit_info,
                    kit_mode=kit_mode,
                    target_track_id=target_track or None,
                    sync_tempo=bool(body.get("sync_tempo", False)),
                )

            return 200, {
                "ok": True,
                "seed_mode": seed_mode,
                "kit_mode": kit_mode,
                "kit_preset": kit_preset,
                "song": song,
                "kit": kit_info,
                "midi_files": midi_info,
                "engine": engine_result,
            }
        except Exception as exc:
            return 400, {"ok": False, "error": str(exc)}

    return None
