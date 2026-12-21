"""Three-mode project import helper: full rebuild, wet/effected stems, and dry stems.

Builds stems-only HypnoMix Studio sessions from any supported project format by
first constructing the full reconstructed session in a temporary directory, then
rendering each audio or instrument-bearing MIDI track either through headless
`hypnomix-engine` (`stems_export`) or a deterministic pure-Python offline
renderer, and finally writing a clean stereo-audio-track session with
`IMPORT-REPORT.md`.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.core import atomic, loopback, tools

IMPORT_MODES = ("full", "stems-dry", "stems-wet")

_MODE_ALIASES = {
    "": "full",
    "full": "full",
    "stems-dry": "stems-dry",
    "dry": "stems-dry",
    "stems_dry": "stems-dry",
    "stems-wet": "stems-wet",
    "wet": "stems-wet",
    "stems_wet": "stems-wet",
    "effected": "stems-wet",
}

_PLUGIN_PROC_TYPES = frozenset({
    "lv2", "vst3", "lxvst", "macvst", "mac-vst", "windows-vst", "vst", "audiounit", "luaproc",
})
_INSTRUMENT_PROC_TYPES = frozenset({
    "lv2", "vst3", "lxvst", "macvst", "mac-vst", "windows-vst", "vst", "audiounit",
})

SCPS = 282240000


def normalize_mode(mode: str | None) -> str:
    """Normalize import mode aliases to 'full', 'stems-dry', or 'stems-wet'."""
    if mode is None:
        return "full"
    if not isinstance(mode, str):
        raise ValueError(f"invalid import mode: {mode!r} (expected full, stems-wet, or stems-dry)")
    key = mode.strip().lower()
    if key in _MODE_ALIASES:
        return _MODE_ALIASES[key]
    raise ValueError(f"invalid import mode: {mode!r} (expected full, stems-wet, or stems-dry)")


def find_engine_binary() -> Path | None:
    """Locate a runnable headless `hypnomix-engine` binary, or None."""
    if os.environ.get("HYPNOMIX_STEM_NO_ENGINE") == "1":
        return None
    for env_key in ("HYPNOMIX_ENGINE", "HYPNOMIX_LIVE_ENGINE"):
        raw = os.environ.get(env_key)
        if raw:
            p = Path(raw).expanduser()
            if p.is_file() and os.access(p, os.X_OK):
                return p
    try:
        from hypnomix.app import daw
        b = daw.ENGINE.binary()
        if b is not None and b.is_file() and os.access(b, os.X_OK):
            return b
    except Exception:
        pass
    exe_name = "hypnomix-engine.exe" if sys.platform == "win32" else "hypnomix-engine"
    engine_dir = Path("~/.hypnomix/engine").expanduser()
    if engine_dir.is_dir():
        for ver_dir in sorted(engine_dir.iterdir(), reverse=True):
            cand = ver_dir / "bin" / exe_name
            if cand.is_file() and os.access(cand, os.X_OK):
                return cand
    return None


def _parse_sclock(val: str | None, sr: int, default: int = 0) -> int:
    if not val:
        return default
    s = val.strip()
    if s.startswith("a"):
        try:
            return int(round(int(s[1:]) * sr / float(SCPS)))
        except ValueError:
            return default
    try:
        return int(round(float(s)))
    except ValueError:
        return default


def _parse_time_samples(val: str | None, sr: int, clock=None, default: int = 0) -> int:
    if not val:
        return default
    s = val.strip()
    if s.startswith("a"):
        return _parse_sclock(s, sr, default)
    if s.startswith("b") and clock is not None:
        return int(round(clock.pos(s) * sr))
    return _parse_sclock(s, sr, default)


def _parse_len_pos_samples(val: str | None, sr: int, clock=None) -> tuple[int, int]:
    if not val:
        return 0, 0
    s = val.strip()
    if "@" in s:
        d_str, p_str = s.split("@", 1)
        if clock is not None and (d_str.startswith("b") or p_str.startswith("b")):
            dur_s, pos_s = clock.cnt(s)
            return max(0, int(round(dur_s * sr))), max(0, int(round(pos_s * sr)))
        return max(0, _parse_sclock(d_str, sr, 0)), max(0, _parse_sclock(p_str, sr, 0))
    return max(0, _parse_time_samples(s, sr, clock, 0)), 0


def _route_gain_and_auto(rt: ET.Element, sr: int, clock) -> tuple[float, list[tuple[int, float]]]:
    gain = 1.0
    auto_pts: list[tuple[int, float]] = []
    for proc in rt.findall("Processor"):
        if proc.get("type") == "amp":
            ctrl = proc.find("./Controllable[@name='gaincontrol']")
            if ctrl is not None and ctrl.get("value") is not None:
                try:
                    gain = float(ctrl.get("value"))
                except ValueError:
                    gain = 1.0
            al = proc.find("./Automation/AutomationList[@automation-id='gain']")
            if al is not None and al.get("state") == "Play":
                ev = al.find("events")
                if ev is not None and ev.text:
                    for line in ev.text.splitlines():
                        parts = line.strip().split()
                        if len(parts) >= 2:
                            try:
                                sx = _parse_time_samples(parts[0], sr, clock, 0)
                                sv = float(parts[1])
                                if math.isfinite(sv):
                                    auto_pts.append((sx, max(0.0, min(2.0, sv))))
                            except ValueError:
                                pass
            break
    auto_pts.sort(key=lambda p: p[0])
    return gain, auto_pts


def _route_pan(rt: ET.Element) -> float:
    pn = rt.find("./Pannable/Controllable[@name='pan-azimuth']")
    if pn is not None and pn.get("value") is not None:
        try:
            v = float(pn.get("value"))
            return max(0.0, min(1.0, v)) if math.isfinite(v) else 0.5
        except ValueError:
            pass
    return 0.5


def _parse_session_info(ardour_path: Path):
    """Parse full session XML and identify leaf tracks to export as stems."""
    from hypnomix.project import ardour

    tree = ET.parse(ardour_path)
    root = tree.getroot()
    sr = int(root.get("sample-rate") or 48000)
    ver = ardour.session_version(root)
    clock, bpm, _, _ = ardour.tempo_map(root, sr, ver, [])

    range_end_samples = sr
    locs = root.find("Locations")
    if locs is not None:
        for loc in locs.findall("Location"):
            flags = loc.get("flags") or ""
            if "IsSessionRange" in flags or loc.get("name") == "session":
                range_end_samples = max(range_end_samples, _parse_time_samples(loc.get("end"), sr, clock, sr))

    has_holding = False
    region_end_samples = sr
    playlists_el = root.find("Playlists")
    if playlists_el is not None:
        for pl in playlists_el.findall("Playlist"):
            for rg in pl.findall("Region"):
                if ardour.is_holding_region_name(rg.get("name")):
                    has_holding = True
                    continue
                if rg.get("muted") == "1":
                    continue
                rlen, rpos = _parse_len_pos_samples(rg.get("length"), sr, clock)
                region_end_samples = max(region_end_samples, rpos + rlen)
    end_samples = region_end_samples if has_holding else max(range_end_samples, region_end_samples)

    candidates = []
    routes_el = root.find("Routes")
    if routes_el is not None:
        for rt in routes_el.findall("Route"):
            pi = rt.find("PresentationInfo")
            flags = (pi.get("flags") if pi is not None else "") or ""
            flag_set = {f.strip() for f in flags.split(",") if f.strip()}
            if "MasterOut" in flag_set or "MonitorOut" in flag_set or "AudioBus" in flag_set:
                continue
            if "AudioTrack" in flag_set:
                kind = "audio"
            elif "MidiTrack" in flag_set:
                kind = "midi"
            else:
                continue

            name = rt.get("name") or "Track"
            mm = rt.find("MuteMaster")
            muted = mm is not None and mm.get("muted") == "1"
            if name.endswith(" (simple)") and muted:
                continue

            if kind == "midi":
                has_audio_out = False
                for io_el in rt.findall("IO"):
                    if io_el.get("direction") == "Output":
                        for port in io_el.findall("Port"):
                            if port.get("type") == "audio":
                                has_audio_out = True
                                break
                if not has_audio_out:
                    continue

            active_plugins = []
            all_plugins = []
            for proc in rt.findall("Processor"):
                ptype = (proc.get("type") or "").lower()
                if ptype in _PLUGIN_PROC_TYPES:
                    pname = proc.get("name") or ptype
                    all_plugins.append(pname)
                    if proc.get("active", "1") == "1":
                        active_plugins.append(pname)

            gain, gain_auto = _route_gain_and_auto(rt, sr, clock)
            pan = _route_pan(rt)
            playlist_id = rt.get("audio-playlist") or rt.get("midi-playlist") or ""
            candidates.append({
                "rid": rt.get("id") or "",
                "name": name,
                "color": (pi.get("color") if pi is not None else "0") or "0",
                "route_group": rt.get("route_group") or "",
                "kind": kind,
                "muted": muted,
                "active_plugins": active_plugins,
                "all_plugins": all_plugins,
                "gain": gain,
                "gain_auto": gain_auto,
                "pan": pan,
                "playlist_id": playlist_id,
                "force_unmute": False,
            })

    unmuted = [t for t in candidates if not t["muted"]]
    if unmuted:
        stem_tracks = unmuted
    else:
        stem_tracks = [dict(t, force_unmute=True) for t in candidates]

    return {
        "tree": tree,
        "root": root,
        "sr": sr,
        "bpm": bpm,
        "clock": clock,
        "end_samples": int(end_samples),
        "stem_tracks": stem_tracks,
        "skipped_muted": [t["name"] for t in candidates if t["muted"]] if unmuted else [],
    }


def _prepare_dry_session_xml(ardour_path: Path, stem_tracks: list[dict]) -> None:
    """Bypass plugins and internal sends in temp session XML for dry stem export."""
    tree = ET.parse(ardour_path)
    root = tree.getroot()
    unmute_ids = {t["rid"] for t in stem_tracks if t.get("force_unmute")}
    routes_el = root.find("Routes")
    if routes_el is not None:
        for rt in routes_el.findall("Route"):
            rid = rt.get("id") or ""
            if rid in unmute_ids:
                mm = rt.find("MuteMaster")
                if mm is not None:
                    mm.set("muted", "0")
            pi = rt.find("PresentationInfo")
            flags = (pi.get("flags") if pi is not None else "") or ""
            flag_set = {f.strip() for f in flags.split(",") if f.strip()}
            if "AudioTrack" in flag_set:
                for proc in rt.findall("Processor"):
                    ptype = (proc.get("type") or "").lower()
                    if ptype in _PLUGIN_PROC_TYPES or ptype == "intsend":
                        proc.set("active", "0")
            elif "MidiTrack" in flag_set:
                kept_inst = False
                for proc in rt.findall("Processor"):
                    ptype = (proc.get("type") or "").lower()
                    if ptype == "intsend":
                        proc.set("active", "0")
                    elif ptype in _INSTRUMENT_PROC_TYPES and not kept_inst:
                        proc.set("active", "1")
                        kept_inst = True
                    elif ptype in _PLUGIN_PROC_TYPES:
                        proc.set("active", "0")
    atomic.write_text(
        ardour_path,
        '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n",
        backup=False,
    )


def _prepare_wet_unmute_xml(ardour_path: Path, stem_tracks: list[dict]) -> None:
    """If all tracks were muted and fell back to unmuted, clear MuteMaster in temp XML."""
    unmute_ids = {t["rid"] for t in stem_tracks if t.get("force_unmute")}
    if not unmute_ids:
        return
    tree = ET.parse(ardour_path)
    root = tree.getroot()
    routes_el = root.find("Routes")
    if routes_el is not None:
        for rt in routes_el.findall("Route"):
            if (rt.get("id") or "") in unmute_ids:
                mm = rt.find("MuteMaster")
                if mm is not None:
                    mm.set("muted", "0")
    atomic.write_text(
        ardour_path,
        '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n",
        backup=False,
    )


def _decode_mcp_reply(raw: bytes) -> dict:
    text = (raw or b"").decode("utf-8", "replace").strip()
    if text.startswith(("event:", "data:")):
        lines = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
        text = lines[-1] if lines else "{}"
    return json.loads(text) if text else {}


def _mcp_call(url: str, method: str, params: dict, req_id: int, timeout: float = 60.0) -> dict:
    payload = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
    )
    try:
        with loopback.urlopen(req, timeout=timeout) as resp:
            data = _decode_mcp_reply(resp.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"MCP HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from e
    if "error" in data:
        raise RuntimeError(f"MCP error: {data['error']}")
    return data.get("result") or {}


def _mcp_tool(url: str, name: str, arguments: dict, req_id: int, timeout: float = 60.0) -> dict:
    res = _mcp_call(url, "tools/call", {"name": name, "arguments": arguments}, req_id, timeout=timeout)
    if res.get("isError"):
        msg = ""
        for item in res.get("content") or []:
            if isinstance(item, dict) and item.get("text"):
                msg += item["text"]
        raise RuntimeError(msg or f"{name} failed")
    for item in res.get("content") or []:
        if isinstance(item, dict) and item.get("text"):
            try:
                return json.loads(item["text"])
            except ValueError:
                return {"text": item["text"]}
    return {}


def _safe_stem_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "Track")).strip(" .")
    return cleaned or "Track"


def _match_exported_stems(stems_dir: Path, stem_tracks: list[dict], result: dict) -> list[Path] | None:
    """Resolve one rendered WAV file per track in `stem_tracks` from `stems_dir`."""
    files_field = result.get("files") or result.get("stems") or result.get("outputs")
    if isinstance(files_field, list) and len(files_field) == len(stem_tracks):
        paths = []
        for item in files_field:
            p_str = item.get("path") if isinstance(item, dict) else str(item)
            p = Path(p_str)
            if not p.is_absolute():
                p = stems_dir / p
            if not p.is_file():
                paths = []
                break
            paths.append(p)
        if len(paths) == len(stem_tracks):
            return paths

    wavs = sorted(p for p in stems_dir.iterdir() if p.is_file() and p.suffix.lower() == ".wav")
    if len(wavs) < len(stem_tracks):
        return None
    remaining = list(wavs)
    matched: list[Path] = []
    for idx, tr in enumerate(stem_tracks):
        safe = _safe_stem_filename(tr["name"]).lower()
        prefixes = (f"{idx + 1:02d}_{safe}", f"{idx + 1}_{safe}", f"{idx + 1:02d}_", f"{idx + 1}_")
        hit = None
        for pref in prefixes:
            for cand in remaining:
                if cand.stem.lower().startswith(pref):
                    hit = cand
                    break
            if hit is not None:
                break
        if hit is None:
            for cand in remaining:
                if safe and safe in cand.stem.lower():
                    hit = cand
                    break
        if hit is None:
            return None
        remaining.remove(hit)
        matched.append(hit)
    return matched


def _render_via_engine(
    engine_bin: Path,
    ardour_file: Path,
    stems_dir: Path,
    stem_tracks: list[dict],
    mode: str,
    end_samples: int,
    log,
    notes: list[str] | None = None,
) -> list[Path] | None:
    """Launch headless hypnomix-engine and export stems via MCP `stems_export`. In wet mode `notes` collects the plain
    warnings about plug-ins that did nothing in the render (loaded switched off), for the import report."""
    from hypnomix.app import daw

    if mode == "stems-dry":
        _prepare_dry_session_xml(ardour_file, stem_tracks)
    else:
        _prepare_wet_unmute_xml(ardour_file, stem_tracks)

    port = daw.free_port()
    argv = [
        str(engine_bin),
        "--backend", "None (Dummy)",
        "--port", str(port),
        "--no-websockets",
        str(ardour_file.parent),
        ardour_file.stem,
    ]
    kw = dict(
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        env=daw.engine_env(),
        cwd=str(ardour_file.parent),
        **tools.no_window_kwargs(),
    )
    proc = subprocess.Popen(argv, **kw)
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        tool_names: set = set()
        answered_at: list = []

        def _answers() -> bool:
            _mcp_call(url, "initialize", {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "hypnomix-stem-import", "version": "1"},
            }, 1, timeout=2.0)
            tl = _mcp_call(url, "tools/list", {}, 2, timeout=3.0)
            tool_names.clear()
            tool_names.update(t.get("name") for t in (tl.get("tools") or []) if isinstance(t, dict))
            if "stems_export" in tool_names:
                return True
            # it answers but lists no stems_export (an older engine): stop waiting a minute after its first answer
            if not answered_at:
                answered_at.append(time.monotonic())
            return time.monotonic() - answered_at[0] >= 60.0

        # a busy computer can take more than a minute to start it: keep waiting while the process lives (up to 5 min)
        def _say(line: str) -> None:
            if not answered_at:                  # an engine that already answered is not "still starting"
                log(f"stem_import: {line}")

        ready, why = daw.wait_engine_ready(proc, _answers, say=_say)
        if ready and "stems_export" not in tool_names:
            log("stem_import: this engine has no stems_export tool; using offline renderer")
            return None
        if not ready:
            if proc.poll() is not None:
                log(f"stem_import: headless engine exited early ({proc.returncode}); using offline renderer")
            else:
                log(f"stem_import: headless engine MCP did not become ready ({why}); using offline renderer")
            return None

        if mode == "stems-dry":
            args = {
                "tracks": [t["rid"] for t in stem_tracks],
                "tap": "pre_fader",
                "folder": str(stems_dir),
                "name_pattern": "{index}_{name}",
                "bit_depth": 32,
                "start_samples": 0,
                "end_samples": int(end_samples),
                "wait_ms": 600000,
            }
        else:
            args = {
                "tracks": [t["rid"] for t in stem_tracks],
                "tap": "via_master",
                "include_master_chain": False,
                "folder": str(stems_dir),
                "name_pattern": "{index}_{name}",
                "bit_depth": 32,
                "tail_seconds": 1.0,
                "start_samples": 0,
                "end_samples": int(end_samples),
                "wait_ms": 600000,
            }
        res = _mcp_tool(url, "stems_export", args, 3, timeout=620.0)
        jid = res.get("jobId") or res.get("job_id")
        if res.get("state") == "running" and jid:
            t0 = time.monotonic()
            while res.get("state") == "running":
                if time.monotonic() - t0 > 600.0:
                    log("stem_import: stems_export timed out; using offline renderer")
                    return None
                time.sleep(0.5)
                res = _mcp_tool(url, "export_status", {"job_id": jid}, 4, timeout=15.0)
                jobs = res.get("jobs")
                if isinstance(jobs, list):
                    match = next((j for j in jobs if j.get("jobId") == jid or j.get("job_id") == jid), None)
                    if match is not None:
                        res = match
        if res.get("state") in ("error", "failed"):
            log(f"stem_import: stems_export failed ({res.get('error')}); using offline renderer")
            return None
        matched = _match_exported_stems(stems_dir, stem_tracks, res)
        if matched is None:
            log("stem_import: stems_export did not produce expected WAV files; using offline renderer")
            return None
        for p in matched:
            sf.info(str(p))
        if notes is not None and mode != "stems-dry":     # dry stems print no plug-ins: nothing to have skipped
            from hypnomix.app import render_stubs as RS

            def _call(name: str, a: dict) -> dict:
                return _mcp_tool(url, name, a, 10, timeout=15.0)
            try:
                notes += RS.render_report_lines(RS.check_render_stubs(_call))
            except Exception as exc:                      # the stems stand: the report says the check was not made
                notes.append(RS.could_not_check_text(exc))
            for line in notes:
                log(f"stem_import: {line}")
        return matched
    except Exception as e:
        log(f"stem_import: headless engine export failed ({e}); using offline renderer")
        return None
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def _parse_alist_points(al: ET.Element | None, sr: int, clock) -> list[tuple[int, float]]:
    if al is None:
        return []
    ev = al.find("events")
    if ev is None or not ev.text:
        return []
    pts: list[tuple[int, float]] = []
    for line in ev.text.splitlines():
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        try:
            x = _parse_time_samples(parts[0], sr, clock, 0)
            y = float(parts[1])
            if math.isfinite(y):
                pts.append((x, y))
        except ValueError:
            continue
    pts.sort(key=lambda p: p[0])
    return pts


def _resample_audio(y: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or len(y) == 0:
        return y
    new_len = max(1, int(round(len(y) * dst_sr / float(src_sr))))
    x_old = np.linspace(0.0, 1.0, len(y), endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    if y.ndim == 1:
        return np.interp(x_new, x_old, y).astype(np.float64)
    cols = [np.interp(x_new, x_old, y[:, c]) for c in range(y.shape[1])]
    return np.stack(cols, axis=1).astype(np.float64)


def _drum_voice_for_pitch(pitch: int) -> str:
    mapping = {
        35: "kick", 36: "kick",
        37: "rim",
        38: "snare", 40: "snare",
        39: "clap",
        41: "toml", 43: "toml", 45: "toml",
        47: "tomh", 48: "tomh", 50: "tomh",
        42: "hat", 44: "hat",
        46: "ohat", 51: "ohat",
        49: "crash", 57: "crash", 59: "crash",
        53: "rim", 69: "shaker", 70: "shaker", 82: "shaker",
    }
    if pitch in mapping:
        return mapping[pitch]
    return "hat" if pitch >= 42 else "kick"


def _render_audio_playlist(
    pl: ET.Element,
    sources_map: dict[str, str],
    audio_dir: Path,
    sr: int,
    clock,
    total_len: int,
) -> np.ndarray:
    buf = np.zeros((total_len, 2), dtype=np.float64)
    audio_cache: dict[str, np.ndarray] = {}

    def load_mono(fname: str) -> np.ndarray | None:
        if fname in audio_cache:
            return audio_cache[fname]
        p = audio_dir / fname
        if not p.is_file():
            return None
        data, file_sr = sf.read(str(p), dtype="float64", always_2d=True)
        mono = data[:, 0]
        if file_sr != sr:
            mono = _resample_audio(mono, file_sr, sr)
        audio_cache[fname] = mono
        return mono

    from hypnomix.project.ardour import is_holding_region_name

    for rg in pl.findall("Region"):
        if is_holding_region_name(rg.get("name")) or rg.get("muted") == "1":
            continue
        reg_len, reg_pos = _parse_len_pos_samples(rg.get("length"), sr, clock)
        if reg_len <= 0 or reg_pos >= total_len:
            continue
        src_start = max(0, _parse_time_samples(rg.get("start"), sr, clock, 0))
        sid0 = rg.get("source-0")
        sid1 = rg.get("source-1")
        if not sid0 or sid0 not in sources_map:
            continue
        ch0 = load_mono(sources_map[sid0])
        if ch0 is None or src_start >= len(ch0):
            continue
        if sid1 and sid1 in sources_map:
            ch1 = load_mono(sources_map[sid1])
            if ch1 is None:
                ch1 = ch0
        else:
            ch1 = ch0

        avail = min(reg_len, len(ch0) - src_start, len(ch1) - src_start, total_len - reg_pos)
        if avail <= 0:
            continue
        seg = np.stack([ch0[src_start:src_start + avail], ch1[src_start:src_start + avail]], axis=1).copy()

        try:
            scale = float(rg.get("scale-amplitude") or 1.0)
        except ValueError:
            scale = 1.0
        if not math.isfinite(scale):
            scale = 1.0
        seg *= scale

        gain_curve = np.ones(avail, dtype=np.float64)
        if rg.get("envelope-active", "0") == "1":
            env_el = rg.find("Envelope")
            if env_el is not None and env_el.get("default") != "yes":
                pts = _parse_alist_points(env_el.find("AutomationList"), sr, clock)
                if pts:
                    xs = np.array([p[0] for p in pts], dtype=np.float64)
                    ys = np.array([max(0.0, min(2.0, p[1])) for p in pts], dtype=np.float64)
                    gain_curve *= np.interp(np.arange(avail, dtype=np.float64), xs, ys)

        if rg.get("fade-in-active", "0") == "1":
            fi_el = rg.find("FadeIn")
            if fi_el is not None and fi_el.get("default") != "yes":
                pts = _parse_alist_points(fi_el.find("AutomationList"), sr, clock)
                if pts and pts[-1][0] > 0:
                    fi_len = min(avail, max(1, pts[-1][0]))
                    xs = np.array([p[0] for p in pts], dtype=np.float64)
                    ys = np.array([max(0.0, min(1.0, p[1])) for p in pts], dtype=np.float64)
                    gain_curve[:fi_len] *= np.interp(np.arange(fi_len, dtype=np.float64), xs, ys)

        if rg.get("fade-out-active", "0") == "1":
            fo_el = rg.find("FadeOut")
            if fo_el is not None and fo_el.get("default") != "yes":
                pts = _parse_alist_points(fo_el.find("AutomationList"), sr, clock)
                if pts and pts[-1][0] > 0:
                    fo_total = pts[-1][0]
                    fo_start = max(0, reg_len - fo_total)
                    xs = np.array([p[0] for p in pts], dtype=np.float64)
                    ys = np.array([max(0.0, min(1.0, p[1])) for p in pts], dtype=np.float64)
                    idx = np.arange(avail, dtype=np.float64) - fo_start
                    mask = idx >= 0
                    if np.any(mask):
                        gain_curve[mask] *= np.interp(idx[mask], xs, ys)

        seg *= gain_curve[:, None]
        buf[reg_pos:reg_pos + avail] += seg
    return buf


def _extract_midi_notes(smf) -> list[tuple[float, float, int, int, int]]:
    """Return [(start_beats, dur_beats, channel, key, velocity)] from Smf."""
    ppq = float(smf.ppq or 480)
    active: dict[tuple[int, int], list[tuple[int, int]]] = {}
    notes: list[tuple[float, float, int, int, int]] = []
    max_tick = 0
    for tick, kind, ch, a, v in smf.events:
        max_tick = max(max_tick, tick)
        if kind == "on" and v > 0:
            active.setdefault((ch, a), []).append((tick, v))
        elif kind == "off" or (kind == "on" and v == 0):
            stack = active.get((ch, a))
            if stack:
                t0, vel = stack.pop(0)
                dur = max(1, tick - t0) / ppq
                notes.append((t0 / ppq, dur, ch, a, vel))
    for (ch, key), stack in active.items():
        for t0, vel in stack:
            dur = max(0.125, (max_tick - t0) / ppq if max_tick > t0 else 0.25)
            notes.append((t0 / ppq, dur, ch, key, vel))
    return notes


def _render_midi_playlist(
    pl: ET.Element,
    tr_name: str,
    sources_map: dict[str, str],
    midi_dir: Path,
    sr: int,
    clock,
    total_len: int,
) -> np.ndarray:
    from hypnomix.app import daw_sounds
    from hypnomix.project import drum_kit, mpe

    buf = np.zeros((total_len, 2), dtype=np.float64)
    is_drum_name = bool(drum_kit.DRUM_RE.search(tr_name or ""))
    note_cache: dict[tuple, np.ndarray] = {}

    from hypnomix.project.ardour import is_holding_region_name

    for rg in pl.findall("Region"):
        if is_holding_region_name(rg.get("name")) or rg.get("muted") == "1":
            continue
        sid0 = rg.get("source-0")
        if not sid0 or sid0 not in sources_map:
            continue
        mid_path = midi_dir / sources_map[sid0]
        if not mid_path.is_file():
            continue
        try:
            smf = mpe.read_smf(mid_path)
        except Exception:
            continue

        dur_s, pos_s = clock.cnt(rg.get("length") or "b0@b0")
        reg_start_s = clock.pos(rg.get("start") or "b0")
        pos_beat = clock.s_to_beats(pos_s)
        off_beat = clock.s_to_beats(reg_start_s)
        end_s = pos_s + dur_s

        for nb, ndur, ch, key, vel in _extract_midi_notes(smf):
            rel_beat = nb - off_beat
            if rel_beat < -1e-6:
                continue
            note_s = clock.beats_to_s(pos_beat + rel_beat)
            if note_s >= end_s + 1e-6:
                continue
            note_end_s = clock.beats_to_s(pos_beat + rel_beat + ndur)
            note_dur_s = max(0.05, min(4.0, note_end_s - note_s))
            at = int(round(note_s * sr))
            if at < 0 or at >= total_len:
                continue

            amp = (vel / 127.0) * 0.4
            if is_drum_name or ch == 9:
                voice = _drum_voice_for_pitch(key)
                ckey = ("drum", voice)
                snd = note_cache.get(ckey)
                if snd is None:
                    mono = daw_sounds.hit("clean", voice).astype(np.float64)
                    if sr != daw_sounds.SR:
                        mono = _resample_audio(mono, daw_sounds.SR, sr)
                    snd = np.stack([mono, mono], axis=1)
                    note_cache[ckey] = snd
            else:
                qdur = round(note_dur_s, 2)
                ckey = ("keys", key, qdur)
                snd = note_cache.get(ckey)
                if snd is None:
                    st = daw_sounds._note("keys", key, qdur).astype(np.float64)
                    if sr != daw_sounds.SR:
                        st = _resample_audio(st, daw_sounds.SR, sr)
                    snd = st
                    note_cache[ckey] = snd

            n_copy = min(len(snd), total_len - at)
            if n_copy > 0:
                buf[at:at + n_copy] += snd[:n_copy] * amp
    return buf


def _apply_als_stock_devices(
    als_path: Path,
    tr_name: str,
    route_group: str,
    y: np.ndarray,
    sr: int,
    spb: float,
    als_cache: dict,
) -> np.ndarray:
    """Apply HypnoMix stock device models for `.als` tracks (and parent group) in wet fallback mode."""
    try:
        from hypnomix.project import als2ardour as A
        from hypnomix.session import liveversion as LV
        from hypnomix.session import plugrender as PR
    except Exception:
        return y

    if "root" not in als_cache:
        root = A.load_xml(als_path)
        ver = LV.version_of(root)
        als_cache["root"] = root
        als_cache["live_major"] = ver[0] if ver else None
        tracks_el = root.find("./LiveSet/Tracks")
        als_cache["tracks"] = list(tracks_el) if tracks_el is not None else []

    def run_chain_for(target_name: str, audio: np.ndarray) -> np.ndarray:
        if not target_name:
            return audio
        for t in als_cache["tracks"]:
            nm = A._v(t, "./Name/EffectiveName", str, "")
            if nm == target_name or A.legal(nm) == target_name:
                for info in PR.chain_of(t):
                    if info.get("on") and info.get("kind") == "stock":
                        audio, _ = PR.run_stock(
                            info, audio, sr, None, spb=spb, live_major=als_cache["live_major"]
                        )
                break
        return audio

    y = run_chain_for(tr_name, y)
    if route_group:
        y = run_chain_for(route_group, y)
    return y


def _apply_wet_mixer(y: np.ndarray, tr: dict, sr: int) -> np.ndarray:
    """Apply fader gain / automation and constant-power stereo pan."""
    n = len(y)
    if tr["gain_auto"]:
        xs = np.array([p[0] for p in tr["gain_auto"]], dtype=np.float64)
        ys = np.array([p[1] for p in tr["gain_auto"]], dtype=np.float64)
        gain_arr = np.interp(np.arange(n, dtype=np.float64), xs, ys)[:, None]
    else:
        gain_arr = tr["gain"]
    angle = max(0.0, min(1.0, tr["pan"])) * (math.pi / 2.0)
    gl = math.cos(angle) * math.sqrt(2.0)
    gr = math.sin(angle) * math.sqrt(2.0)
    out = y * gain_arr
    out[:, 0] *= gl
    out[:, 1] *= gr
    return out


def _render_offline_fallback(
    project_path: Path,
    kind: str,
    full_ardour: Path,
    info: dict,
    stems_dir: Path,
    mode: str,
) -> list[Path]:
    """Pure-Python deterministic stem renderer used when headless engine is absent or fails."""
    root = info["root"]
    sr = info["sr"]
    clock = info["clock"]
    bpm = info["bpm"]
    spb = 60.0 / max(20.0, float(bpm or 120.0))
    total_len = max(sr, info["end_samples"] + (sr if mode == "stems-wet" else 0))

    sess_name = root.get("name") or full_ardour.stem
    audio_dir = full_ardour.parent / "interchange" / sess_name / "audiofiles"
    midi_dir = full_ardour.parent / "interchange" / sess_name / "midifiles"

    sources_map: dict[str, str] = {}
    sources_el = root.find("Sources")
    if sources_el is not None:
        for s in sources_el.findall("Source"):
            sid, sname = s.get("id"), s.get("name")
            if sid and sname:
                sources_map[sid] = sname

    playlists_map: dict[str, ET.Element] = {}
    playlists_el = root.find("Playlists")
    if playlists_el is not None:
        for pl in playlists_el.findall("Playlist"):
            pid = pl.get("id")
            if pid:
                playlists_map[pid] = pl

    als_cache: dict = {}
    out_paths: list[Path] = []
    for idx, tr in enumerate(info["stem_tracks"]):
        pl = playlists_map.get(tr["playlist_id"])
        if pl is None:
            y = np.zeros((total_len, 2), dtype=np.float64)
        elif tr["kind"] == "audio":
            y = _render_audio_playlist(pl, sources_map, audio_dir, sr, clock, total_len)
        else:
            y = _render_midi_playlist(pl, tr["name"], sources_map, midi_dir, sr, clock, total_len)

        if mode == "stems-wet":
            if kind == "live":
                y = _apply_als_stock_devices(project_path, tr["name"], tr["route_group"], y, sr, spb, als_cache)
            y = _apply_wet_mixer(y, tr, sr)

        safe = _safe_stem_filename(tr["name"])
        stem_path = stems_dir / f"{idx + 1:02d}_{safe}.wav"
        sf.write(str(stem_path), y.astype(np.float32), sr, subtype="FLOAT")
        out_paths.append(stem_path)
    return out_paths


def _copy_tempo_and_locations(src_root: ET.Element, dst_root: ET.Element, ids, max_samples: int, sr: int) -> None:
    """Copy TempoMap and non-session-range Locations from `src_root`, updating session range."""
    tm = src_root.find("TempoMap")
    if tm is not None:
        dst_root.append(ET.fromstring(ET.tostring(tm, encoding="unicode")))

    locs_dst = dst_root.find("Locations")
    locs_src = src_root.find("Locations")
    end_a = f"a{int(round(max(max_samples, sr) * SCPS / float(sr)))}"
    if locs_src is not None:
        for loc in locs_src.findall("Location"):
            flags = loc.get("flags") or ""
            if "IsSessionRange" in flags or loc.get("name") == "session":
                continue
            cloned = ET.fromstring(ET.tostring(loc, encoding="unicode"))
            cloned.set("id", ids())
            locs_dst.append(cloned)
    ET.SubElement(locs_dst, "Location", {
        "id": ids(),
        "name": "session",
        "start": "a0",
        "end": end_a,
        "flags": "IsSessionRange",
        "locked": "0",
        "timestamp": "0",
        "cue": "0",
    })


def _write_stems_session(
    project_path: Path,
    kind: str,
    mode: str,
    out_resolved: Path,
    src_info: dict,
    stem_wavs: list[Path],
    used_engine: bool,
    render_notes: list[str] | None = None,
) -> tuple[Path, Path, str]:
    """Write the clean stems-only HypnoMix Studio session to `out_resolved` and verify read-back."""
    from hypnomix.project import als2ardour as A
    from hypnomix.project import ardour

    sr = src_info["sr"]
    stem_tracks = src_info["stem_tracks"]
    existed = out_resolved.exists()
    made: list[Path] = []

    try:
        if existed:
            tmp = out_resolved / f".hypnomix-tmp-{os.getpid()}"
        else:
            up = out_resolved.parent
            while not up.exists():
                made.append(up)
                up = up.parent
            out_resolved.parent.mkdir(parents=True, exist_ok=True)
            tmp = out_resolved.parent / f".{out_resolved.name}.tmp-{os.getpid()}"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir()
    except OSError as e:
        A._remove_empty(made)
        raise SystemExit(f"{out_resolved}: cannot be created here ({e.strerror or e}); choose a folder you can write to") from e

    sess_name = out_resolved.name
    try:
        audio_dir = tmp / "interchange" / sess_name / "audiofiles"
        midi_dir = tmp / "interchange" / sess_name / "midifiles"
        for d in (audio_dir, midi_dir, tmp / "analysis", tmp / "dead", tmp / "export",
                  tmp / "externals", tmp / "peaks", tmp / "plugins"):
            d.mkdir(parents=True, exist_ok=True)

        ids = A.Ids()
        root = ET.Element("Session", {
            "version": "7004",
            "sample-rate": str(sr),
            "name": sess_name,
            "uuid": str(uuid.uuid4()),
            "session-range-is-free": "1",
        })
        A.sub(root, "ProgramVersion", created_with=f"hypnomix stem_import ({mode})", modified_with="hypnomix stem_import")
        cfg = A.sub(root, "Config")
        A.sub(cfg, "Option", name="use-region-fades", value=1)
        A.sub(cfg, "Option", name="native-file-data-format", value="FormatFloat")
        A.sub(cfg, "Option", name="native-file-header-format", value="WAVE")
        A.sub(root, "Metadata")
        sources_el = A.sub(root, "Sources")
        regions_el = A.sub(root, "Regions")
        A.sub(root, "Locations")
        A.sub(root, "Bundles")
        A.sub(root, "VCAManager")
        routes_el = A.sub(root, "Routes")
        playlists_el = A.sub(root, "Playlists")
        A.sub(root, "UnusedPlaylists")
        A.sub(root, "RouteGroups")

        def write_route(name: str, is_master: bool, order: int, color: str, playlist_id: str | None, inputs: dict | None):
            rid = ids()
            attrs = {
                "version": "7004",
                "id": rid,
                "name": name,
                "default-type": "audio",
                "strict-io": "1" if is_master else "0",
                "active": "1",
                "denormal-protection": "0",
                "meter-point": "MeterOutput" if is_master else "MeterPostFader",
                "disk-io-point": "DiskIOPreFader",
                "meter-type": "MeterK14" if is_master else "MeterPeak",
            }
            if is_master:
                attrs["volume-applies-to-output"] = "1"
            else:
                attrs["audio-playlist"] = playlist_id or ""
                attrs["alignment-choice"] = "Automatic"
                attrs["mode"] = "Normal"
            rt = ET.SubElement(routes_el, "Route", attrs)
            A.sub(rt, "PresentationInfo", order=order,
                  flags="MasterOut,OrderSet" if is_master else "AudioTrack,OrderSet", color=color)
            A.sub(rt, "Controllable", name="solo", id=ids(), flags="Toggle,RealTime", value=0,
                  self_solo=0, soloed_by_upstream=0, soloed_by_downstream=0)
            A.sub(rt, "Controllable", name="solo-iso", id=ids(), flags="Toggle,RealTime", value=0, solo_isolated=0)
            A.sub(rt, "Controllable", name="solo-safe", id=ids(), flags="Toggle", value=0, solo_safe=0)

            io_in = A.sub(rt, "IO", name=name, id=ids(), direction="Input", default_type="audio")
            for ch in range(2):
                p = A.sub(io_in, "Port", name=f"{name}/audio_in {ch + 1}", type="audio", direction="Input")
                for other in (inputs or {}).get(ch, []):
                    A.sub(p, "Connection", other=other)

            io_out = A.sub(rt, "IO", name=name, id=ids(), direction="Output", default_type="audio")
            for ch in range(2):
                p = A.sub(io_out, "Port", name=f"{name}/audio_out {ch + 1}", type="audio", direction="Output")
                if not is_master:
                    A.sub(p, "Connection", other=f"Master/audio_in {ch + 1}")

            A.sub(rt, "MuteMaster", mute_point="PostFader,Listen,Main,SurroundSend", muted=0)
            A.sub(rt, "Controllable", name="mute", id=ids(), flags="Toggle,RealTime", value=0)
            A.sub(rt, "Controllable", name="phase", id=ids(), flags="Toggle", value=0, phase_invert="00")
            au = A.sub(rt, "Automation")
            A.alist(au, ids, "mute", None, "Discrete", play=True)

            pn = A.sub(rt, "Pannable")
            A.sub(pn, "Controllable", name="pan-azimuth", id=ids(), flags="", value="0.5")
            A.sub(pn, "Controllable", name="pan-width", id=ids(), flags="", value=1)
            A.alist(A.sub(pn, "Automation"), ids, "pan-azimuth", None, "Linear", play=True)

            if not is_master:
                A.sub(rt, "Processor", id=ids(), name=f"recorder:{name}", active=1, user_latency=0,
                      use_user_latency=0, type="diskwriter", record_safe=0)
                A.sub(rt, "Processor", id=ids(), name=f"player:{name}", active=1, user_latency=0,
                      use_user_latency=0, type="diskreader")
            A.sub(rt, "Processor", id=ids(), name="Polarity", active=1, user_latency=0, use_user_latency=0, type="polarity")
            tp = A.sub(rt, "Processor", id=ids(), name="Amp", active=1, user_latency=0, use_user_latency=0, type="trim")
            A.alist(A.sub(tp, "Automation"), ids, "trim", None, "Logarithmic")
            A.sub(tp, "Controllable", name="trimcontrol", id=ids(), flags="GainLike", value=1)
            amp = A.sub(rt, "Processor", id=ids(), name="Amp", active=1, user_latency=0, use_user_latency=0, type="amp")
            A.alist(A.sub(amp, "Automation"), ids, "gain", None, "Exponential", play=True)
            A.sub(amp, "Controllable", name="gaincontrol", id=ids(), flags="GainLike", value=1)
            A.sub(rt, "Processor", id=ids(), name=f"meter-{name}", active=1, user_latency=0, use_user_latency=0, type="meter")
            mo = A.sub(rt, "Processor", id=ids(), name=name, active=1, user_latency=0, use_user_latency=0,
                       own_input=1, own_output=0, output=name, type="main-outs", role="Main")
            A.sub(mo, "PannerShell", bypassed=0, user_panner="", linked_to_route=1)
            A.sub(rt, "Slavable")
            if not is_master:
                A.sub(rt, "Controllable", name="monitor", id=ids(), flags="RealTime", value=0, monitoring="")
                A.sub(rt, "Controllable", name="rec-safe", id=ids(), flags="Toggle,RealTime", value=0)
                A.sub(rt, "Controllable", name="rec-enable", id=ids(), flags="Toggle,RealTime", value=0)
            return rid

        used_names = {"master"}
        used_files: set[str] = set()
        track_records = []
        max_samples = sr

        master_inputs = {0: [], 1: []}
        for tr in stem_tracks:
            base = A.legal(tr["name"])
            cand, n = base, 2
            while cand.lower() in used_names:
                cand, n = f"{base} {n}", n + 1
            used_names.add(cand.lower())
            tr_copy = dict(tr, clean_name=cand)
            track_records.append(tr_copy)
            master_inputs[0].append(f"{cand}/audio_out 1")
            master_inputs[1].append(f"{cand}/audio_out 2")

        write_route("Master", True, 0, "0", None, master_inputs)

        for order, (tr, wav_path) in enumerate(zip(track_records, stem_wavs), 1):
            data, file_sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
            if file_sr != sr:
                data = _resample_audio(data.astype(np.float64), file_sr, sr).astype(np.float32)
            if data.shape[1] == 1:
                data = np.repeat(data, 2, axis=1)
            elif data.shape[1] > 2:
                data = data[:, :2]

            n_samples = max(1, len(data))
            if len(data) == 0:
                data = np.zeros((1, 2), dtype=np.float32)
            max_samples = max(max_samples, n_samples)

            stem_base = A.short_stem(re.sub(r'[^\w ().-]', "-", tr["clean_name"]).strip() or "Stem")
            base_unique, n = stem_base, 2
            while f"{base_unique}%L.wav".lower() in used_files:
                base_unique = A.short_stem(f"{stem_base} {n}")
                n += 1
            fn_l, fn_r = f"{base_unique}%L.wav", f"{base_unique}%R.wav"
            used_files.add(fn_l.lower())
            used_files.add(fn_r.lower())

            sf.write(str(audio_dir / fn_l), data[:, 0], sr, subtype="FLOAT")
            sf.write(str(audio_dir / fn_r), data[:, 1], sr, subtype="FLOAT")

            sid_l, sid_r = ids(), ids()
            A.sub(sources_el, "Source", name=fn_l, take_id="", type="audio", flags="", id=sid_l,
                  natural_position="a0", channel=0, origin="", gain=1)
            A.sub(sources_el, "Source", name=fn_r, take_id="", type="audio", flags="", id=sid_r,
                  natural_position="a0", channel=0, origin="", gain=1)

            len_a = f"a{int(round(n_samples * SCPS / float(sr)))}"
            wf_rg = ET.SubElement(regions_el, "Region", {
                "name": tr["clean_name"],
                "muted": "0",
                "opaque": "1",
                "locked": "0",
                "video-locked": "0",
                "automatic": "0",
                "whole-file": "1",
                "import": "0",
                "external": "0",
                "sync-marked": "0",
                "left-of-split": "0",
                "right-of-split": "0",
                "hidden": "0",
                "position-locked": "0",
                "valid-transients": "0",
                "start": "a0",
                "length": f"{len_a}@a0",
                "sync-position": "a0",
                "ancestral-start": "a0",
                "ancestral-length": "a0@a0",
                "stretch": "1",
                "shift": "1",
                "layering-index": "0",
                "tags": "",
                "contents": "0",
                "rgroup": "0",
                "envelope-active": "0",
                "default-fade-in": "0",
                "default-fade-out": "0",
                "fade-in-active": "1",
                "fade-out-active": "1",
                "fade-before-fx": "0",
                "scale-amplitude": "1",
                "id": ids(),
                "type": "audio",
                "first-edit": "nothing",
                "source-0": sid_l,
                "master-source-0": sid_l,
                "source-1": sid_r,
                "master-source-1": sid_r,
                "channels": "2",
            })
            _ = wf_rg

            pl_id = ids()
            rid = write_route(tr["clean_name"], False, order, tr["color"], pl_id, None)
            pl = A.sub(playlists_el, "Playlist", id=pl_id, name=f"{tr['clean_name']}.1", type="audio",
                       orig_track_id=rid, pgroup_id="", shared_with_ids="", frozen=0, combine_ops=0)
            pl_rg = ET.SubElement(pl, "Region", {
                "name": tr["clean_name"],
                "muted": "0",
                "opaque": "1",
                "locked": "0",
                "video-locked": "0",
                "automatic": "0",
                "whole-file": "0",
                "import": "0",
                "external": "0",
                "sync-marked": "0",
                "left-of-split": "0",
                "right-of-split": "0",
                "hidden": "0",
                "position-locked": "0",
                "valid-transients": "0",
                "start": "a0",
                "length": f"{len_a}@a0",
                "sync-position": "a0",
                "ancestral-start": "a0",
                "ancestral-length": "a0@a0",
                "stretch": "1",
                "shift": "1",
                "layering-index": str(order - 1),
                "tags": "",
                "contents": "0",
                "rgroup": "0",
                "envelope-active": "0",
                "default-fade-in": "0",
                "default-fade-out": "0",
                "fade-in-active": "0",
                "fade-out-active": "0",
                "fade-before-fx": "0",
                "scale-amplitude": "1",
                "id": ids(),
                "type": "audio",
                "first-edit": "nothing",
                "source-0": sid_l,
                "master-source-0": sid_l,
                "source-1": sid_r,
                "master-source-1": sid_r,
                "channels": "2",
            })
            A.sub(pl_rg, "Envelope", default="yes")
            A.sub(pl_rg, "FadeIn", default="yes")
            A.sub(pl_rg, "FadeOut", default="yes")
            tr["stem_files"] = (fn_l, fn_r)
            tr["stem_samples"] = n_samples

        _copy_tempo_and_locations(src_info["root"], root, ids, max_samples, sr)
        root.set("id-counter", str(ids.n + 1))
        root.set("name-counter", "1")
        root.set("event-counter", "0")
        root.set("vca-counter", "1")

        tmp_ardour = tmp / f"{sess_name}.ardour"
        atomic.write_text(
            tmp_ardour,
            '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n",
            backup=False,
        )

        rb = ardour.read(tmp_ardour)
        rb_tracks = [t for t in rb.tracks if t.name != "Master"]
        rb_clips = sum(len(t.clips) for t in rb_tracks)
        if len(rb_tracks) != len(track_records) or rb_clips < len(track_records):
            raise ValueError(
                f"expected {len(track_records)} track(s) and >= {len(track_records)} clip(s), "
                f"got {len(rb_tracks)} track(s) and {rb_clips} clip(s)"
            )

        mode_title = (
            "Stems Only — Dry (plugins & track faders bypassed)"
            if mode == "stems-dry"
            else "Stems Only — Wet / Effected (plugins, faders & sends printed)"
        )
        renderer_label = "headless HypnoMix engine (stems_export)" if used_engine else "offline Python stem renderer"
        lines = [
            f"# Import report: {project_path.name} -> {sess_name}.ardour",
            "",
            f"- **Import mode:** {mode_title}",
            f"- **Source project:** `{project_path.name}` ({kind}, read only)",
            f"- **Sample rate:** {sr} Hz",
            f"- **Stems rendered:** {len(track_records)} stereo audio track(s) via {renderer_label}",
            f"- **Read back:** {len(rb_tracks)} track(s) and {rb_clips} clip(s) verified by HypnoMix's session reader.",
            "",
            "## Stems",
            "",
            "| # | Track | Source Kind | Duration | Plug-ins (" + ("Bypassed" if mode == "stems-dry" else "Printed") + ") | Audio Files |",
            "|---|---|---|---|---|---|",
        ]
        for idx, tr in enumerate(track_records, 1):
            dur_s = tr["stem_samples"] / float(sr)
            plugs = ", ".join(tr["active_plugins"]) if tr["active_plugins"] else "none"
            if tr["active_plugins"]:
                plug_note = f"{plugs} ({'bypassed' if mode == 'stems-dry' else 'printed'})"
            else:
                plug_note = "none"
            files_cell = f"`{tr['stem_files'][0]}`, `{tr['stem_files'][1]}`"
            lines.append(f"| {idx} | {tr['clean_name']} | {tr['kind']} | {dur_s:.2f} s | {plug_note} | {files_cell} |")
        if render_notes:
            lines += ["", "## Warnings", "", *[f"- {n}" for n in render_notes]]
        if src_info["skipped_muted"]:
            lines += ["", "## Muted tracks skipped", "", *[f"- {n}" for n in src_info["skipped_muted"]]]
        lines.append("")
        atomic.write_text(tmp / "IMPORT-REPORT.md", "\n".join(lines), backup=False)

        if existed:
            A._move_up(tmp, out_resolved)
        else:
            os.replace(tmp, out_resolved)
    except BaseException as e:
        shutil.rmtree(tmp, ignore_errors=True)
        A._remove_empty(made)
        if isinstance(e, (SystemExit, KeyboardInterrupt)):
            raise
        raise SystemExit(f"{project_path.name}: could not write stems session ({type(e).__name__}: {e})") from e

    final_ardour = out_resolved / f"{sess_name}.ardour"
    final_report = out_resolved / "IMPORT-REPORT.md"
    mode_short = "Dry stems" if mode == "stems-dry" else "Wet / Effected stems"
    summary = f"{mode_short}: {len(track_records)} audio stem track(s) at {sr} Hz"
    return final_ardour, final_report, summary


def convert_stems(project, out, mode="stems-wet", sr=None, kind=None, log=print, allow_outside=False,
                  session_info=None):
    """Build a full reconstructed session temporarily, render dry or wet stems, and write a clean stems-only session.
    `session_info`: a session-info text export to add to a .ptx or .aaf, as in a full import. The stems are rendered
    from the full session it fills in, and that session's tempo and markers are carried into the stems session."""
    from hypnomix.project import import_project, importer

    mode = normalize_mode(mode)
    if mode not in ("stems-dry", "stems-wet"):
        raise ValueError(f"convert_stems expects stems-dry or stems-wet, got {mode!r}")

    project_path = Path(project).expanduser().resolve()
    if not project_path.exists():
        raise SystemExit(f"{project_path}: no such project")
    kind = kind or import_project.kind_of(project_path)
    if kind is None:
        raise SystemExit(
            f"{project_path.name}: not a project this can import. It reads: "
            + ", ".join(import_project.KINDS.values()) + " (see `hypnomix import --help`)"
        )
    if kind == "logicx" and not project_path.is_dir():
        raise SystemExit(f"{project_path.name}: a .logicx project is a folder (package)")
    if kind == "band":
        import zipfile as _zf
        if not project_path.is_dir() and not (project_path.is_file() and _zf.is_zipfile(project_path)):
            raise SystemExit(f"{project_path.name}: a .band project is a folder (package) or zipped .band archive")
    if kind not in ("logicx", "band") and not project_path.is_file():
        what = "a folder" if project_path.is_dir() else "not a regular file"
        raise SystemExit(f"{project_path.name}: not a {import_project.KINDS[kind]} ({what})")

    guard = import_project.guard_of(project_path, kind)
    out_resolved = importer.check_out(out, guard, sr)

    tmp_root = Path(tempfile.mkdtemp(prefix="hypnomix-stem-import-"))
    try:
        tmp_full = tmp_root / "FullSession"
        full_ardour, _, _ = import_project.convert(
            project_path,
            tmp_full,
            sr=sr,
            kind=kind,
            log=log,
            allow_outside=allow_outside,
            mode="full",
            session_info=session_info,
        )
        info = _parse_session_info(full_ardour)
        if not info["stem_tracks"]:
            raise SystemExit(f"{project_path.name}: no audio or instrument tracks to render as stems")

        stems_dir = tmp_root / "stems"
        stems_dir.mkdir(parents=True, exist_ok=True)

        engine_bin = find_engine_binary()
        used_engine = False
        stem_wavs = None
        render_notes: list[str] = []
        if engine_bin is not None:
            stem_wavs = _render_via_engine(
                engine_bin,
                full_ardour,
                stems_dir,
                info["stem_tracks"],
                mode,
                info["end_samples"],
                log,
                render_notes,
            )
            used_engine = stem_wavs is not None
        if stem_wavs is None:
            stem_wavs = _render_offline_fallback(
                project_path,
                kind,
                full_ardour,
                info,
                stems_dir,
                mode,
            )

        return _write_stems_session(
            project_path,
            kind,
            mode,
            out_resolved,
            info,
            stem_wavs,
            used_engine,
            render_notes if used_engine else None,
        )
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)
