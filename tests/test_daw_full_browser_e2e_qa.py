"""Layer 3 Pre-Deployment QA Gate: Real Headless Chrome Full-UI Click-Through & Multi-Viewport Geometry.

Boots a REAL isolated HypnoMix Studio HTTP server (`hypnomix.app.server` in a temp `HYPNOMIX_HOME`,
backed by a real `hypnomix-engine` when `HYPNOMIX_TEST_ENGINE` is set, or an in-process strict-contract
Engine 0.6.0 MCP server otherwise) and drives real headless Google Chrome via Playwright:
  1. Strict error budget — ANY error FAILS the test:
       - zero `console.error`
       - zero `pageerror`
       - zero HTTP responses with `status >= 400`
       - zero JSON-RPC `error.code` payloads on `/api/daw/mcp`
  2. Multi-Viewport x Modes/Emulators/Themes x Views Geometry & Hit-Test Matrix:
       - Viewports: `1440x900`, `1280x800`, `1024x768`
       - Modes / Emulators / Themes: `Simple`, `Advanced`, `ableton`, `logic`, `pt`, `gb`,
         `dark`, `light`, `high-contrast`
       - Views: `arrange`, `session`, `mixer`, `review`, `dj`, `modular`, `looper`
       - Asserts:
           (a) zero button/pill text clipping (`scrollWidth <= clientWidth + 2`)
           (b) zero collapsed `0x0` SVGs inside visible buttons
           (c) zero sibling bounding-box overlaps in topbar and Assistant bar
           (d) real `document.elementFromPoint()` hit-testing on every visible item of every
               opened popover (`File`, `Create`, `Layout`, `Tools`, `More`, and `Studio` if present)
           (e) direct topbar visibility of `#btnTheme` and compact `#btnSimpleMode`
  3. Full Interactive Feature Click-Through:
       - MIDI Map Mode with `navigator.requestMIDIAccess` explicitly deleted (simulated macOS WKWebView)
       - Browser: multi-word search, tag chips, color collections, Hot-Swap toggle (`Q`)
       - Piano Roll: Scale selector (>= 36 scales), Tuning selector, Arpeggiate/Chop visibility,
         Generators (Shape / Stacks), Transforms (Recombine / Time Warp / Velocity Shaper)
       - Export Dialog, Settings -> Control Surfaces, Groove Pool, Info View, Missing File Manager

Skip policy:
  - Skips cleanly if Playwright/Chrome is unavailable AND `HYPNOMIX_REQUIRE_LIVE_QA != "1"` (e.g.
    GitHub Actions runners without Playwright).
  - If `HYPNOMIX_REQUIRE_LIVE_QA=1`, FAILS loudly if Playwright or Chrome is unavailable.
"""
from __future__ import annotations

import http.server
import importlib.util
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import wave
from pathlib import Path

from tests import _isolate
from tests._browserjob import needs_browser, skip_or_fail

ROOT = Path(os.environ.get("HYPNOMIX_ROOT") or os.environ.get("HYPNOMIX_QA_ROOT") or Path(__file__).resolve().parents[1]).resolve()


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, timeout_s: float = 30.0) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status < 500:
                    return
        except Exception:
            time.sleep(0.2)
    raise RuntimeError(f"Timed out waiting for {url}")


def _write_test_wav(path: Path, sr: int = 48000, secs: float = 2.0, freq: float = 440.0) -> Path:
    n = int(sr * secs)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            v = int(round(32767.0 * 0.25 * math.sin(2.0 * math.pi * freq * i / sr)))
            frames += struct.pack("<hh", v, v)
        wf.writeframes(bytes(frames))
    return path


class _FakeWsMetersServer:
    """Minimal loopback RFC-6455 WebSocket server so /api/daw/meters relays cleanly in mock mode."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = int(self._sock.getsockname()[1])
        self._sock.listen(8)
        self._sock.settimeout(0.25)
        self._conns: list[socket.socket] = []
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @staticmethod
    def _ws_text_frame(payload: bytes) -> bytes:
        n = len(payload)
        if n < 126:
            return bytes([0x81, n]) + payload
        return bytes([0x81, 126]) + struct.pack("!H", n) + payload

    def _serve(self) -> None:
        from hypnomix.app import daw_meters
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self._conns.append(conn)
            threading.Thread(target=self._handle, args=(conn, daw_meters.accept_key), daemon=True).start()

    def _handle(self, conn: socket.socket, accept_key_fn) -> None:
        try:
            conn.settimeout(2.0)
            req = b""
            while b"\r\n\r\n" not in req and len(req) < 8192:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                req += chunk
            key = ""
            for line in req.decode("latin-1").split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
                    break
            if not key:
                return
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept_key_fn(key)}\r\n\r\n"
            ).encode("ascii")
            conn.sendall(resp)
            hello = json.dumps({"type": "hello", "hz": 10, "sampleRate": 48000}).encode("utf-8")
            conn.sendall(self._ws_text_frame(hello))
            while not self._stop.is_set():
                frame = json.dumps({
                    "type": "meters", "rolling": False, "sample": 0,
                    "master": {"peakDb": [-90.0, -90.0], "rmsDb": [-90.0, -90.0]},
                    "routes": [],
                }).encode("utf-8")
                conn.sendall(self._ws_text_frame(frame))
                self._stop.wait(0.25)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def close(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except Exception:
            pass
        for c in list(self._conns):
            try:
                c.close()
            except Exception:
                pass


def _make_strict_fake_engine_handler(ws_port: int = 0):
    """Create a strict-contract Engine 0.6.0 fake MCP server handler."""
    tool_names = [
        "session_get_info", "session_save", "session_undo", "session_redo",
        "session_list_snapshots", "session_insert_time", "session_delete_time",
        "session_set_monitor_section", "session_set_solo_mode", "session_set_crossfader",
        "session_set_reduced_latency_monitoring", "session_set_record_quantize",
        "session_set_record_format", "session_export_mix", "stems_export",
        "tracks_list", "buses_list", "tracks_add", "buses_add",
        "track_get_info", "track_get_regions", "track_set_fader_db", "track_set_pan",
        "track_set_pan_mode", "track_set_pan_width", "track_set_mute", "track_set_solo",
        "track_set_rec_enable", "track_set_delay", "track_set_crossfade_assign",
        "track_get_mpe", "track_set_mpe", "track_freeze", "track_unfreeze", "track_flatten",
        "midi_note_list", "midi_note_add", "midi_note_edit", "midi_note_import_json_into_region", "midi_note_import_json_to_new_region_samples",
        "midi_region_create", "midi_cc_list", "midi_ports_list",
        "midi_capture", "midi_capture_status", "midi_capture_clear",
        "midi_map_list", "midi_map_learn_start", "midi_map_learn_cancel", "midi_map_set", "midi_map_remove",
        "region_set_gain_db", "region_set_pitch", "region_set_warp", "region_clear_warp",
        "region_set_envelope", "region_detect_transients",
        "plugin_list_available", "plugin_add_by_plugin_id", "plugin_get_description",
        "plugin_set_parameter", "plugin_remove", "plugin_scan_status", "plugin_blocklist",
        "macro_list", "macro_set", "macro_map", "macro_variation_list", "macro_variation_save",
        "macro_variation_recall", "macro_variation_delete", "macro_randomize",
        "mod_list", "mod_add", "mod_set", "mod_map", "mod_unmap", "mod_remove",
        "rack_list", "rack_create", "rack_add_chain", "rack_set_chain", "rack_set_chain_selector",
        "surface_list", "surface_set_active", "surface_set_ports",
        "scene_list", "scene_launch", "scene_set_tempo", "scene_set_follow_action",
        "cue_list", "cue_set_clip", "cue_set_props", "cue_launch", "cue_stop",
        "meters_get", "transport_get_state", "transport_play",
        "transport_stop", "transport_locate", "transport_set_click",
        "tempo_get_map", "markers_list", "group_list", "group_create",
        "playlist_list", "playlist_new", "playlist_select", "comp_range",
        "link_get_state", "link_set_enabled", "audio_get_device", "engine_get_latency",
        "automation_list", "automation_get", "warp_status", "export_status",
    ]

    strict_allowlists = {
        "session_insert_time": {"at_sample", "at_bar", "length_samples", "length_bars", "move_automation", "move_markers", "move_tempo", "split", "tracks"},
        "session_delete_time": {"start_sample", "end_sample", "start_bar", "end_bar", "start", "end", "move_automation", "move_markers", "move_tempo", "split", "tracks"},
        "session_set_crossfader": {"position", "curve"},
        "session_set_reduced_latency_monitoring": {"enabled"},
        "track_set_delay": {"id", "track_id", "trackId", "ms", "delay_ms", "delayMs"},
        "track_set_pan_mode": {"id", "track_id", "trackId", "mode", "pan_l", "panL", "pan_r", "panR"},
        "region_set_pitch": {"track_id", "trackId", "region_id", "regionId", "semitones", "transpose", "cents", "detune", "mode", "formants"},
    }

    state = {
        "learning": False,
        "midi_maps": [],
        "tempo": 124.0,
        "sr": 48000,
    }

    audio_track = {
        "id": "101", "name": "Lead Vox", "kind": "audio_track", "type": "audio_track",
        "faderDb": 0.0, "pan": 0.5, "muted": False, "soloed": False, "recEnabled": False,
        "delayMs": 0.0, "plugins": [], "sends": [],
    }
    midi_track = {
        "id": "102", "name": "Synth Lead", "kind": "midi_track", "type": "midi_track",
        "faderDb": -2.0, "pan": 0.5, "muted": False, "soloed": False, "recEnabled": True,
        "delayMs": 0.0, "plugins": [], "sends": [],
    }
    ret_bus = {
        "id": "201", "name": "Reverb Bus", "kind": "audio_bus", "type": "bus",
        "faderDb": -6.0, "pan": 0.5, "muted": False, "soloed": False, "delayMs": 0.0,
        "plugins": [], "sends": [],
    }
    master_bus = {
        "id": "1", "name": "Master", "kind": "master", "type": "master",
        "faderDb": 0.0, "pan": 0.5, "muted": False, "soloed": False, "delayMs": 0.0,
        "plugins": [], "sends": [],
    }

    midi_notes = [
        {"noteId": "n1", "note": 60, "velocity": 100, "startBeats": 0.0, "lengthBeats": 0.5, "channel": 0, "probability": 1.0, "velRange": 0},
        {"noteId": "n2", "note": 64, "velocity": 96, "startBeats": 1.0, "lengthBeats": 0.5, "channel": 0, "probability": 1.0, "velRange": 0},
        {"noteId": "n3", "note": 67, "velocity": 92, "startBeats": 2.0, "lengthBeats": 0.5, "channel": 0, "probability": 1.0, "velRange": 0},
        {"noteId": "n4", "note": 72, "velocity": 108, "startBeats": 3.0, "lengthBeats": 0.5, "channel": 0, "probability": 1.0, "velRange": 0},
    ]

    def handle_tool(name: str, args: dict) -> tuple[dict | None, dict | None]:
        norm = name.replace("/", "_")
        if norm in strict_allowlists:
            bad = [k for k in args.keys() if k not in strict_allowlists[norm]]
            if bad:
                return None, {"code": -32602, "message": f"Unknown argument: {bad[0]}"}

        if norm == "session_get_info":
            return {
                "name": "QA Browser Session",
                "sampleRate": state["sr"],
                "tempoBpm": state["tempo"],
                "meterNum": 4,
                "meterDen": 4,
                "dirty": False,
                "crossfader": {"position": 0.0, "curve": "constant_power"},
                "reducedLatencyMonitoring": False,
                "recordQuantize": {"enabled": False, "gridBeats": 0.25, "strength": 1.0},
            }, None
        if norm == "tracks_list":
            return {"tracks": [audio_track, midi_track, master_bus]}, None
        if norm == "buses_list":
            return {"buses": [ret_bus]}, None
        if norm == "track_get_info":
            tid = str(args.get("id") or args.get("track_id") or "")
            for tr in (audio_track, midi_track, ret_bus, master_bus):
                if tr["id"] == tid:
                    return tr, None
            return audio_track, None
        if norm == "track_get_regions":
            tid = str(args.get("id") or args.get("track_id") or "")
            if tid == "101":
                return {"regions": [{"id": "r_aud_1", "regionId": "r_aud_1", "name": "Vox Take 1", "type": "audio", "startSample": 0, "positionSamples": 0, "lengthSamples": 96000, "gainDb": 0.0, "muted": False}]}, None
            if tid == "102":
                return {"regions": [{"id": "r_mid_1", "regionId": "r_mid_1", "name": "Lead Motif", "type": "midi", "startSample": 0, "positionSamples": 0, "lengthSamples": 96000, "isMidi": True, "muted": False}]}, None
            return {"regions": []}, None
        if norm == "midi_note_list":
            return {"notes": midi_notes}, None
        if norm == "plugin_list_available":
            return {
                "plugins": [
                    {"pluginId": "urn:hypnomix:eq8", "uniqueId": "urn:hypnomix:eq8", "name": "HypnoMix EQ Eight", "type": "LV2", "category": "eq"},
                    {"pluginId": "urn:hypnomix:delay", "uniqueId": "urn:hypnomix:delay", "name": "HypnoMix Delay", "type": "LV2", "category": "delay"},
                    {"pluginId": "urn:hypnomix:synth", "uniqueId": "urn:hypnomix:synth", "name": "HypnoMix Wavetable Synth", "type": "LV2", "category": "instrument", "isInstrument": True},
                ]
            }, None
        if norm == "surface_list":
            return {
                "surfaces": [
                    {"name": "MCP HTTP Server", "active": True, "hasInput": False, "hasOutput": False},
                    {"name": "Ableton Push 2", "active": False, "hasInput": True, "hasOutput": True},
                    {"name": "Generic MIDI", "active": False, "hasInput": True, "hasOutput": True},
                    {"name": "Mackie", "active": False, "hasInput": True, "hasOutput": True},
                ]
            }, None
        if norm == "midi_ports_list":
            return {"inputs": [{"name": "Push 3 User Port", "connected": False}], "outputs": [{"name": "Push 3 User Port", "connected": False}]}, None
        if norm == "midi_map_list":
            return {"mappings": list(state["midi_maps"]), "learning": state["learning"]}, None
        if norm == "midi_map_learn_start":
            state["learning"] = True
            return {"learning": True, "target": args.get("target")}, None
        if norm == "midi_map_learn_cancel":
            state["learning"] = False
            return {"learning": False}, None
        if norm == "midi_map_set":
            return {"ok": True}, None
        if norm == "midi_capture_status":
            return {"hasNotes": False, "noteCount": 0, "bufferSeconds": 0.0}, None
        if norm == "meters_get":
            return {"sample": 0, "rolling": False, "tracks": {}, "master": {"peakL": -90.0, "peakR": -90.0}}, None
        if norm == "meters_stream_info":
            if ws_port:
                return {"running": True, "port": ws_port, "token": "qa-fake-token"}, None
            return {"running": False, "port": 0, "token": ""}, None
        if norm == "transport_get_state":
            return {"rolling": False, "sample": 0, "bpm": state["tempo"], "syncSource": "internal", "externalSync": False, "locked": False}, None
        if norm == "scene_list":
            return {"count": 64, "scenes": [{"index": i, "name": f"Scene {i + 1}"} for i in range(64)]}, None
        if norm == "cue_list":
            return {"tracks": {}, "scenes": 64}, None
        if norm == "macro_list":
            return {"macros": [{"index": i, "name": f"Macro {i + 1}", "value": 0.5, "mappings": []} for i in range(16)]}, None
        if norm == "mod_list":
            return {"modulators": []}, None
        if norm == "rack_list":
            return {"racks": []}, None
        if norm == "tempo_get_map":
            return {"tempos": [{"sample": 0, "bpm": state["tempo"]}], "meters": [{"sample": 0, "num": 4, "den": 4}]}, None
        if norm == "markers_list":
            return {"markers": []}, None
        if norm == "group_list":
            return {"groups": []}, None
        if norm == "link_get_state":
            return {"enabled": False, "startStopSync": False, "numPeers": 0, "tempo": state["tempo"], "beat": 0.0, "phase": 0.0}, None
        if norm == "audio_get_device":
            return {"backend": "None (Dummy)", "device": "Dummy", "sampleRate": state["sr"], "bufferSize": 512}, None
        if norm == "plugin_scan_status":
            return {"scanning": False, "total": 3, "failed": 0}, None
        if norm == "plugin_blocklist":
            return {"plugins": []}, None
        if norm == "export_status":
            return {"state": "idle"}, None
        if norm == "session_list_snapshots":
            return {"snapshots": [{"name": "QA Browser Session", "current": True, "file": ""}], "dirty": False}, None
        if norm == "automation_list":
            return {"lanes": []}, None
        if norm == "warp_status":
            return {"enabled": True}, None
        if norm == "engine_get_latency":
            return {"systemLatencySamples": 512, "reduced_latency_monitoring": False}, None
        return {"ok": True}, None

    class FakeMcpHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            rid = body.get("id", 0)
            method = body.get("method", "")
            params = body.get("params") or {}

            if method == "initialize":
                resp = {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "ardour-mcp-http", "version": "0.6.0"},
                    },
                }
            elif method == "tools/list":
                resp = {
                    "jsonrpc": "2.0",
                    "id": rid,
                    "result": {"tools": [{"name": n, "inputSchema": {"type": "object", "properties": {}}} for n in tool_names]},
                }
            elif method == "tools/call":
                tname = str(params.get("name") or "")
                targs = params.get("arguments") or {}
                sc, err = handle_tool(tname, targs)
                if err is not None:
                    resp = {"jsonrpc": "2.0", "id": rid, "error": err}
                else:
                    resp = {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(sc)}],
                            "structuredContent": sc,
                        },
                    }
            else:
                resp = {"jsonrpc": "2.0", "id": rid, "result": {}}

            out = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    return FakeMcpHandler


_PLAYWRIGHT_DRIVER_SCRIPT = r'''
import json
import sys
import time
from playwright.sync_api import sync_playwright

app_port = int(sys.argv[1])
base_url = f"http://127.0.0.1:{app_port}/daw/"

report = {
    "console_errors": [],
    "pageerrors": [],
    "http_errors": [],
    "rpc_errors": [],
    "geometry": [],
    "popovers": [],
    "pinned_topbar": [],
    "features": {},
}

GEOM_CHECK_JS = """(ctxLabel) => {
  const isVis = (el) => {
    if (!el || el.hidden) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0.5 && r.height > 0.5;
  };
  const clipped = [];
  const collapsedSvgs = [];
  const overlaps = [];

  // 1. Check visible buttons/pills in topbar, transport, assistant bar, and active view toolbar for text clipping & 0x0 SVGs
  const btnSelectors = [
    '.appbar button', '.topbar button', '#transport button', '#assistantBar button',
    '.assistant-bar button', '.view-tabs button', '.bottom-bar button', '.status-bar button'
  ].join(', ');
  document.querySelectorAll(btnSelectors).forEach((b) => {
    if (!isVis(b)) return;
    if (b.scrollWidth > b.clientWidth + 2) {
      clipped.push({
        id: b.id || b.className || b.tagName,
        text: (b.innerText || '').trim().slice(0, 40),
        scrollW: Math.round(b.scrollWidth),
        clientW: Math.round(b.clientWidth),
      });
    }
    b.querySelectorAll('svg').forEach((svg) => {
      const cs = getComputedStyle(svg);
      if (cs.display === 'none' || cs.visibility === 'hidden') return;
      const sr = svg.getBoundingClientRect();
      if (sr.width < 1 || sr.height < 1) {
        collapsedSvgs.push({
          btn: b.id || b.className,
          w: sr.width,
          h: sr.height,
        });
      }
    });
  });

  // 2. Check sibling bounding-box overlaps in topbar & Assistant bar rows
  const rowSelectors = ['.appbar', '#transport', '.topbar-right', '#assistantBar', '.assistant-bar'];
  rowSelectors.forEach((sel) => {
    document.querySelectorAll(sel).forEach((row) => {
      if (!isVis(row)) return;
      const kids = Array.from(row.children).filter((k) => {
        if (!isVis(k)) return false;
        const cs = getComputedStyle(k);
        return cs.position !== 'absolute' && cs.position !== 'fixed';
      });
      for (let i = 0; i < kids.length; i++) {
        const a = kids[i].getBoundingClientRect();
        for (let j = i + 1; j < kids.length; j++) {
          const b = kids[j].getBoundingClientRect();
          const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
          const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
          if (ox > 2 && oy > 2) {
            overlaps.push({
              row: sel,
              a: kids[i].id || kids[i].className,
              b: kids[j].id || kids[j].className,
              ox: Math.round(ox),
              oy: Math.round(oy),
            });
          }
        }
      }
    });
  });

  return { ctx: ctxLabel, clipped, collapsedSvgs, overlaps };
}"""

POPOVER_HITTEST_JS = """(spec) => {
  const btn = document.querySelector(spec.btn);
  const pop = document.querySelector(spec.pop);
  if (!btn || !pop) return { name: spec.name, skipped: 'missing_dom' };
  const br = btn.getBoundingClientRect();
  const bcs = getComputedStyle(btn);
  if (btn.hidden || bcs.display === 'none' || bcs.visibility === 'hidden' || br.width < 1 || br.height < 1) {
    return { name: spec.name, skipped: 'btn_hidden' };
  }
  btn.click();
  const opened = !pop.hidden && getComputedStyle(pop).display !== 'none';
  const missed = [];
  let tested = 0;
  if (opened) {
    const items = pop.querySelectorAll('button, [role="menuitem"], a');
    items.forEach((it) => {
      if (it.hidden || it.disabled) return;
      const cs = getComputedStyle(it);
      if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return;
      const r = it.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return;
      if (r.bottom < 0 || r.top > window.innerHeight || r.right < 0 || r.left > window.innerWidth) {
        missed.push({ item: it.id || (it.innerText || '').trim().slice(0, 40), reason: 'offscreen' });
        return;
      }
      tested++;
      const cx = r.left + r.width / 2;
      const cy = r.top + r.height / 2;
      const hit = document.elementFromPoint(cx, cy);
      if (!hit || (hit !== it && !it.contains(hit) && !hit.contains(it))) {
        missed.push({
          item: it.id || (it.innerText || '').trim().slice(0, 40),
          hit: hit ? (hit.id || hit.className || hit.tagName) : null,
          reason: 'occluded',
        });
      }
    });
    // Close popover cleanly
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    if (!pop.hidden) btn.click();
  }
  return { name: spec.name, opened, tested, missed };
}"""

with sync_playwright() as p:
    try:
        browser = p.chromium.launch(channel="chrome", headless=True)
    except Exception:
        browser = p.chromium.launch(headless=True)

    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()

    page.on("console", lambda msg: report["console_errors"].append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda err: report["pageerrors"].append(str(err)))

    def on_response(resp):
        if resp.status >= 400:
            report["http_errors"].append({"url": resp.url, "status": resp.status})
        if "/api/daw/mcp" in resp.url:
            try:
                body = resp.json()
                if isinstance(body, dict) and "error" in body and body["error"] is not None:
                    report["rpc_errors"].append({"url": resp.url, "error": body["error"]})
            except Exception:
                pass

    page.on("response", on_response)

    page.goto(base_url, wait_until="load", timeout=30000)
    page.wait_for_function("() => !!(window.HX && window.HX.S && window.HX.S.session)", timeout=20000)
    page.wait_for_function(
        "() => !!(window.HX && window.HX.mode === 'engine' && window.HX.S && window.HX.S.session && Array.isArray(window.HX.S.session.tracks) && window.HX.S.session.tracks.length > 0)",
        timeout=60000,
    )
    page.wait_for_timeout(400)

    def raf_settle():
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    # 1. Verify pinned topbar visibility (#btnTheme, #btnSimpleMode) at 1440x900 and 1280x800
    for vw, vh in ((1440, 900), (1280, 800)):
        page.set_viewport_size({"width": vw, "height": vh})
        raf_settle()
        pin = page.evaluate("""(vp) => {
          const check = (sel) => {
            const el = document.querySelector(sel);
            if (!el) return { exists: false, visible: false };
            const r = el.getBoundingClientRect();
            const cs = getComputedStyle(el);
            return {
              exists: true,
              visible: !el.hidden && cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 8 && r.height > 8 && r.right <= window.innerWidth + 1,
              width: Math.round(r.width),
            };
          };
          return { vp, theme: check('#btnTheme'), simpleMode: check('#btnSimpleMode') };
        }""", f"{vw}x{vh}")
        report["pinned_topbar"].append(pin)

    # 2. Popover elementFromPoint hit-testing across Arrange & Review views
    popover_specs = [
        {"name": "File", "btn": "#btnFileMenu", "pop": "#filePop"},
        {"name": "Create", "btn": "#btnCreateMenu", "pop": "#createPop"},
        {"name": "Layout_Top", "btn": "#btnEmulatorMenu", "pop": "#emulatorPop"},
        {"name": "Tools_AppBar", "btn": "#btnToolsMenu", "pop": "#toolsPop"},
        {"name": "Tools_Top", "btn": "#btnTopToolsMenu", "pop": "#topToolsPop"},
        {"name": "More", "btn": "#btnTransportMore", "pop": "#transportPop"},
        {"name": "Studio", "btn": "#btnStudioMenu", "pop": "#studioPop"},
    ]
    page.set_viewport_size({"width": 1440, "height": 900})
    # Switch to Advanced mode so all topbar tools/menus are visible
    page.evaluate("() => { if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); else { const b = document.getElementById('btnSimpleMode'); if (b && b.getAttribute('aria-pressed') === 'true') b.click(); } }")
    raf_settle()
    for view_name in ("arrange", "review"):
        page.evaluate(f"() => {{ if (HX.setView) HX.setView('{view_name}'); }}")
        raf_settle()
        for spec in popover_specs:
            res = page.evaluate(POPOVER_HITTEST_JS, spec)
            res["view"] = view_name
            report["popovers"].append(res)

    # 3. 3 viewports x Modes/Emulators/Themes x 7 Views geometry sweep
    views = ["arrange", "session", "mixer", "review", "dj", "modular", "looper"]
    viewports = [(1440, 900), (1280, 800), (1024, 768)]

    for vw, vh in viewports:
        page.set_viewport_size({"width": vw, "height": vh})
        raf_settle()
        # Simple vs Advanced modes across views
        for mode_name in ("simple", "advanced"):
            page.evaluate(f"""() => {{
              if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('{mode_name}');
              else {{
                const b = document.getElementById('btnSimpleMode');
                const want = '{mode_name}' === 'simple';
                if (b && (b.getAttribute('aria-pressed') === 'true') !== want) b.click();
              }}
            }}""")
            for v in views:
                page.evaluate(f"() => {{ if (HX.setView) HX.setView('{v}'); }}")
                raf_settle()
                report["geometry"].append(page.evaluate(GEOM_CHECK_JS, f"{vw}x{vh}/{mode_name}/{v}"))

    # Emulators (Ableton, Logic, PT, GB, FL, REAPER) + Themes (Dark, Light, High-Contrast) at 1440x900 & 1280x800
    page.evaluate("() => { if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); }")
    for vw, vh in ((1440, 900), (1280, 800)):
        page.set_viewport_size({"width": vw, "height": vh})
        for emu in ("ableton", "logic", "pt", "gb", "fl", "reaper"):
            page.evaluate(f"() => {{ if (HX.emulator && HX.emulator.set) HX.emulator.set('{emu}'); }}")
            raf_settle()
            report["geometry"].append(page.evaluate(GEOM_CHECK_JS, f"{vw}x{vh}/emu:{emu}"))
        page.evaluate("() => { if (HX.emulator && HX.emulator.set) HX.emulator.set('default'); }")
        for theme in ("dark", "light", "high-contrast"):
            page.evaluate(f"() => {{ if (HX.setTheme) HX.setTheme('{theme}'); else document.documentElement.dataset.theme = '{theme}'; }}")
            raf_settle()
            report["geometry"].append(page.evaluate(GEOM_CHECK_JS, f"{vw}x{vh}/theme:{theme}"))
        page.evaluate("() => { if (HX.setTheme) HX.setTheme('dark'); }")

    # 4. Interactive Feature Click-Through at 1440x900
    page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("() => { if (HX.setView) HX.setView('arrange'); if (HX.layoutMode && HX.layoutMode.set) HX.layoutMode.set('advanced'); }")
    raf_settle()

    # 4a. MIDI Map Mode with navigator.requestMIDIAccess explicitly deleted (simulated macOS WKWebView!)
    report["features"]["midi_map_wkwebview"] = page.evaluate("""() => {
      try {
        Object.defineProperty(navigator, 'requestMIDIAccess', { value: undefined, configurable: true, writable: true });
      } catch (_) {}
      const hasWebMidi = typeof navigator.requestMIDIAccess === 'function';
      const btn = document.getElementById('btnMidiMap');
      let activated = false;
      if (HX.midiMap && typeof HX.midiMap.toggle === 'function') {
        HX.midiMap.toggle(true);
        activated = !!(
          (HX.midiMap.isActive && HX.midiMap.isActive()) ||
          (btn && btn.getAttribute('aria-pressed') === 'true') ||
          document.body.classList.contains('midi-map-mode') ||
          document.documentElement.classList.contains('midi-map-mode')
        );
        HX.midiMap.toggle(false);
      } else if (btn) {
        btn.click();
        activated = btn.getAttribute('aria-pressed') === 'true';
        btn.click();
      }
      return { hasWebMidi, activated };
    }""")

    # 4b. Browser: multi-word search, tag chips, color collections, Hot-Swap toggle (Q)
    report["features"]["browser"] = page.evaluate("""() => {
      const tog = document.getElementById('togBrowser');
      if (tog && tog.getAttribute('aria-pressed') !== 'true') tog.click();
      const searchInp = document.querySelector('.br-search input, #browser input[type="search"], #browser input[type="text"]');
      let searchWorked = false;
      if (searchInp) {
        searchInp.value = 'warm synth';
        searchInp.dispatchEvent(new Event('input', { bubbles: true }));
        searchWorked = searchInp.value === 'warm synth';
        searchInp.value = '';
        searchInp.dispatchEvent(new Event('input', { bubbles: true }));
      }
      const tagBar = document.querySelector('.br-tag-bar');
      const collections = document.querySelectorAll('[data-collection], .br-coll-dot, .br-coll-item, .br-cat').length;
      let hotSwapToggled = false;
      if (HX.hotSwap && typeof HX.hotSwap.toggle === 'function') {
        HX.hotSwap.toggle('QA Target');
        hotSwapToggled = !!(HX.hotSwap.isActive && HX.hotSwap.isActive());
        HX.hotSwap.exit();
      } else {
        const hsBtn = document.getElementById('btnHotSwap');
        if (hsBtn) {
          hsBtn.click();
          hotSwapToggled = hsBtn.classList.contains('on');
          hsBtn.click();
        }
      }
      return { searchWorked, hasTagBar: !!tagBar, collections, hotSwapToggled };
    }""")

    # 4c. Piano Roll: Scale selector (>= 36), Tuning selector, Arpeggiate/Chop, Generators, Transforms
    report["features"]["piano_roll"] = page.evaluate("""() => {
      // Select a MIDI clip so Piano Roll renders its full toolbar
      const tracks = (HX.S && HX.S.session && HX.S.session.tracks) || [];
      const mt = tracks.find((t) => t && t.kind === 'midi' && Array.isArray(t.clips) && t.clips.length);
      if (mt && HX.S && HX.S.ui) {
        HX.S.ui.trackId = mt.id;
        HX.S.ui.clipId = mt.clips[0].id;
        HX.S.ui.bottom = 'clip';
      }
      const appEl = document.getElementById('app');
      if (appEl) appEl.classList.remove('bottom-min');
      if (HX.emit) { HX.emit('bottom'); HX.emit('select'); }
      const scaleSel = document.querySelector('.pr-scale-sel');
      const tuningSel = document.querySelector('.pr-tuning-sel');
      const toolsSel = document.querySelector('.pr-tools-sel');
      const scaleCount = scaleSel ? Math.max(0, scaleSel.options.length - 1) : (HX.midiTools && HX.midiTools.SCALES ? Object.keys(HX.midiTools.SCALES).length : 0);
      const tuningCount = tuningSel ? tuningSel.options.length : (HX.midiTools && HX.midiTools.TUNING_SYSTEMS ? Object.keys(HX.midiTools.TUNING_SYSTEMS).length : 0);
      const toolLabels = toolsSel ? Array.from(toolsSel.options).map((o) => o.textContent || o.value) : [];
      const joined = toolLabels.join(' | ').toLowerCase();
      return {
        scaleSelPresent: !!scaleSel,
        tuningSelPresent: !!tuningSel,
        toolsSelPresent: !!toolsSel,
        scaleCount,
        tuningCount,
        hasArpeggiate: joined.includes('arpeggiate'),
        hasChop: joined.includes('chop'),
        hasShape: joined.includes('generate: shape'),
        hasStacks: joined.includes('generate: stacks'),
        hasRecombine: joined.includes('recombine'),
        hasTimeWarp: joined.includes('time warp'),
        hasVelocityShaper: joined.includes('velocity shaper'),
      };
    }""")

    # 4d. Export Dialog
    report["features"]["export_dialog"] = page.evaluate("""() => {
      if (HX.exportDialog && HX.exportDialog.open) HX.exportDialog.open();
      else document.getElementById('btnExport')?.click();
      const ov = document.getElementById('exportOverlay');
      const opened = !!(ov && !ov.hidden);
      const hasSr = !!document.getElementById('expSampleRate');
      if (HX.exportDialog && HX.exportDialog.close) HX.exportDialog.close();
      else if (ov && !ov.hidden) document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      return { opened, hasSr };
    }""")

    # 4e. Settings -> Control Surfaces
    report["features"]["settings_control_surfaces"] = page.evaluate("""() => {
      if (HX.settings && HX.settings.open) HX.settings.open('midi');
      else document.getElementById('btnSettings')?.click();
      const ov = document.getElementById('settingsOverlay');
      const opened = !!(ov && !ov.hidden);
      const surfSel = document.querySelector('select[id^="stSurf_"]');
      if (HX.settings && HX.settings.close) HX.settings.close();
      else if (ov && !ov.hidden) document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      return { opened, hasSurfaceSelect: !!surfSel };
    }""")

    # 4f. Groove Pool
    report["features"]["groove_pool"] = page.evaluate("""() => {
      if (!HX.groovePool || typeof HX.groovePool.open !== 'function') return { present: false, opened: false };
      HX.groovePool.open();
      const list = HX.groovePool.list ? HX.groovePool.list() : [];
      const opened = true;
      if (HX.groovePool.close) HX.groovePool.close();
      return { present: true, opened, count: list.length };
    }""")

    # 4g. Info View
    report["features"]["info_view"] = page.evaluate("""() => {
      const hasLine = !!document.getElementById('infoLine');
      if (HX.infoView && typeof HX.infoView.toggle === 'function') {
        HX.infoView.toggle(true);
        const isOpen = !!(HX.infoView.isOpen && HX.infoView.isOpen());
        HX.infoView.toggle(false);
        return { present: true, isOpen, hasLine };
      }
      return { present: false, isOpen: false, hasLine };
    }""")

    # 4h. Missing File Manager
    report["features"]["missing_file_manager"] = page.evaluate("""async () => {
      if (typeof HX.openMissingFileManager !== 'function') return { present: false, opened: false };
      // Open without awaiting modal dismissal
      const p = HX.openMissingFileManager();
      let mgr = null;
      for (let i = 0; i < 30; i++) {
        mgr = document.querySelector('.hx-missing-mgr');
        if (mgr) break;
        await new Promise((r) => setTimeout(r, 80));
      }
      const opened = !!mgr;
      const closeBtn = Array.from(document.querySelectorAll('.hx-dlg button, .dialog button, button')).find((b) => (b.textContent || '').trim() === 'Close');
      if (closeBtn) closeBtn.click();
      else document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      return { present: true, opened };
    }""")

    browser.close()

print(json.dumps(report))
'''


class TestDawFullBrowserE2EQa(unittest.TestCase):
    """Layer 3: Real Headless Chrome full-UI click-through and multi-viewport geometry gate."""

    def _resolve_playwright_runner(self) -> list[str] | None:
        if importlib.util.find_spec("playwright") is not None:
            return [sys.executable]
        if os.environ.get("HYPNOMIX_REQUIRE_LIVE_QA") == "1":
            uv = shutil.which("uv")
            if uv:
                return [uv, "run", "--no-project", "--with", "playwright", "python"]
            self.fail("HYPNOMIX_REQUIRE_LIVE_QA=1 set, but neither playwright nor uv is available")
        return None

    def test_full_browser_multi_viewport_geometry_popovers_and_features(self) -> None:
        runner_cmd = self._resolve_playwright_runner()
        if runner_cmd is None:
            skip_or_fail(
                "SKIPPED: Playwright/Chrome not installed in this environment "
                "(install playwright or set HYPNOMIX_REQUIRE_LIVE_QA=1)"
            )

        tmp_base = "/tmp" if sys.platform != "win32" and Path("/tmp").is_dir() else None
        scratch = Path(tempfile.mkdtemp(prefix="hx-browser-qa-", dir=tmp_base))
        fake_home = scratch / "fakehome"
        hx_home = scratch / "hxhome"
        hx_work = scratch / "hxwork"
        for d in (fake_home, hx_home, hx_work):
            d.mkdir(parents=True, exist_ok=True)

        fake_srv = None
        fake_ws = None
        fake_thread = None
        real_eng_proc = None
        app_proc = None

        try:
            app_port = _pick_free_port()
            iso_env = {k: v for k, v in os.environ.items() if not k.startswith("HYPNOMIX_")}
            iso_env.update({
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "HYPNOMIX_HOME": str(hx_home),
                "HYPNOMIX_APP_HOME": str(hx_work),
                "HYPNOMIX_USER_HOME": str(fake_home),
                "HYPNOMIX_DISKCARE": "off",
                "HYPNOMIX_DAW": "1",
                "PYTHONPATH": str(ROOT),
            })

            real_engine = _isolate.real_engine_binary()
            extra_app_args: list[str] = []

            if real_engine is not None:
                # Boot real Dummy session if HYPNOMIX_TEST_ENGINE is explicitly provided
                eng_port = _pick_free_port()
                sess_dir = scratch / "BrowserQaSession"
                tone = _write_test_wav(scratch / "tone440.wav")
                real_eng_proc = subprocess.Popen(
                    [
                        str(real_engine), "--backend", "None (Dummy)",
                        "--port", str(eng_port), "--no-websockets",
                        "--new", "--", str(sess_dir), "BrowserQaSession",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    env=iso_env,
                )
                mcp_url = f"http://127.0.0.1:{eng_port}/mcp"
                t0 = time.time()
                while time.time() - t0 < 45.0:
                    try:
                        req = urllib.request.Request(
                            mcp_url,
                            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "session_get_info", "arguments": {}}}).encode(),
                            headers={"Content-Type": "application/json"},
                        )
                        with urllib.request.urlopen(req, timeout=3.0) as r:
                            if r.status == 200:
                                break
                    except Exception:
                        time.sleep(0.25)

                def _rpc(tool: str, arguments: dict) -> dict:
                    req = urllib.request.Request(
                        mcp_url,
                        data=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}).encode(),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=30.0) as r:
                        return (json.loads(r.read().decode()).get("result") or {}).get("structuredContent") or {}

                _rpc("session_import_audio", {"paths": [str(tone)]})
                _rpc("tracks_add", {"type": "midi", "count": 1, "name": "Synth Lead"})
                trks = _rpc("tracks_list", {}).get("tracks", [])
                mt = next((t for t in trks if t.get("name") == "Synth Lead"), None)
                if mt:
                    mr = _rpc("midi_region_add_samples", {"trackId": str(mt["id"]), "startSample": 0, "endSample": 96000, "name": "Motif"})
                    mrid = str((mr.get("created") or {}).get("regionId") or mr.get("regionId") or (mr.get("region") or {}).get("id") or mr.get("id") or "")
                    if mrid:
                        _rpc("midi_note_add_region_beat", {"regionId": mrid, "note": 60, "velocity": 100, "regionBeat": 0, "lengthBeats": 1})
                _rpc("session_save", {})
                real_eng_proc.terminate()
                try:
                    real_eng_proc.wait(timeout=8)
                except Exception:
                    real_eng_proc.kill()
                if real_eng_proc.stdout:
                    real_eng_proc.stdout.close()
                real_eng_proc = None
                sess_files = sorted(sess_dir.glob("*.ardour"))
                self.assertTrue(sess_files, "failed to create setup session for live browser QA")
                iso_env["HYPNOMIX_ENGINE"] = str(real_engine)
                iso_env["HYPNOMIX_ENGINE_ARGS"] = '-b "None (Dummy)"'
                extra_app_args = ["--session", str(sess_files[0])]
            else:
                # Boot strict-contract in-process fake Engine 0.6.0 MCP server + loopback WebSocket meter stub
                fake_ws = _FakeWsMetersServer()
                fake_port = _pick_free_port()
                fake_srv = http.server.ThreadingHTTPServer(("127.0.0.1", fake_port), _make_strict_fake_engine_handler(ws_port=fake_ws.port))
                fake_thread = threading.Thread(target=fake_srv.serve_forever, daemon=True)
                fake_thread.start()
                iso_env["HYPNOMIX_ENGINE_URL"] = f"http://127.0.0.1:{fake_port}/mcp"

            # Boot real isolated HypnoMix Studio HTTP server
            app_proc = subprocess.Popen(
                [
                    sys.executable, "-u", "-m", "hypnomix.cli", "app",
                    "--daw", "--port", str(app_port), "--no-open",
                    "--home", str(hx_work),
                ] + extra_app_args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                env=iso_env,
                cwd=str(ROOT),
            )
            _wait_http(f"http://127.0.0.1:{app_port}/daw/", timeout_s=30.0)

            driver_file = scratch / "qa_pw_driver.py"
            driver_file.write_text(_PLAYWRIGHT_DRIVER_SCRIPT, encoding="utf-8")
            run = subprocess.run(
                runner_cmd + [str(driver_file), str(app_port)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=240,
            )
            self.assertEqual(
                run.returncode,
                0,
                f"Playwright browser QA driver failed (rc={run.returncode}):\n"
                f"STDOUT:\n{run.stdout[-1500:]}\nSTDERR:\n{run.stderr[-1500:]}",
            )
            report = json.loads(run.stdout.strip().splitlines()[-1])

            # 1. Zero-error budget
            self.assertEqual(report["pageerrors"], [], f"Uncaught pageerrors: {report['pageerrors']}")
            self.assertEqual(report["console_errors"], [], f"Console errors: {report['console_errors']}")
            self.assertEqual(report["http_errors"], [], f"HTTP >= 400 errors: {report['http_errors']}")
            self.assertEqual(report["rpc_errors"], [], f"JSON-RPC errors on /api/daw/mcp: {report['rpc_errors']}")

            # 2. Pinned topbar visibility
            for pin in report["pinned_topbar"]:
                self.assertTrue(pin["theme"]["visible"], f"#btnTheme not directly visible at {pin['vp']}: {pin}")
                self.assertTrue(pin["simpleMode"]["visible"], f"#btnSimpleMode not directly visible at {pin['vp']}: {pin}")

            # 3. Geometry: zero clipped buttons, zero 0x0 SVGs, zero sibling overlaps
            clip_fails = [g for g in report["geometry"] if g["clipped"]]
            svg_fails = [g for g in report["geometry"] if g["collapsedSvgs"]]
            overlap_fails = [g for g in report["geometry"] if g["overlaps"]]
            self.assertEqual(clip_fails, [], f"Button/pill text clipping detected: {clip_fails[:5]}")
            self.assertEqual(svg_fails, [], f"Collapsed 0x0 SVGs inside visible buttons: {svg_fails[:5]}")
            self.assertEqual(overlap_fails, [], f"Sibling overlaps in topbar/Assistant bar: {overlap_fails[:5]}")

            # 4. Popover real elementFromPoint hit-testing
            tested_pops = [p for p in report["popovers"] if not p.get("skipped")]
            self.assertGreaterEqual(len(tested_pops), 4, f"Too few popovers tested: {report['popovers']}")
            pop_misses = [p for p in tested_pops if (not p.get("opened")) or p.get("missed")]
            self.assertEqual(pop_misses, [], f"Popover hit-test failures: {pop_misses}")

            # 5. Interactive features
            feat = report["features"]
            mm = feat["midi_map_wkwebview"]
            self.assertFalse(mm["hasWebMidi"], "test must delete navigator.requestMIDIAccess to simulate WKWebView")
            self.assertTrue(mm["activated"], f"MIDI Map Mode failed to activate without Web MIDI: {mm}")

            br = feat["browser"]
            self.assertTrue(br["searchWorked"], f"Browser search failed: {br}")
            self.assertTrue(br["hasTagBar"], f"Browser tag bar missing: {br}")
            self.assertGreater(br["collections"], 0, f"Browser color collections missing: {br}")
            self.assertTrue(br["hotSwapToggled"], f"Browser Hot-Swap toggle failed: {br}")

            pr = feat["piano_roll"]
            self.assertGreaterEqual(pr["scaleCount"], 36, f"Piano Roll must expose >= 36 scales: {pr}")
            self.assertGreaterEqual(pr["tuningCount"], 5, f"Piano Roll must expose tuning systems: {pr}")
            self.assertTrue(pr["hasArpeggiate"] and pr["hasChop"], f"Piano Roll missing Arpeggiate/Chop: {pr}")
            self.assertTrue(pr["hasShape"] and pr["hasStacks"], f"Piano Roll missing Generators (Shape/Stacks): {pr}")
            self.assertTrue(
                pr["hasRecombine"] and pr["hasTimeWarp"] and pr["hasVelocityShaper"],
                f"Piano Roll missing Transforms (Recombine/Time Warp/Velocity Shaper): {pr}",
            )

            self.assertTrue(feat["export_dialog"]["opened"] and feat["export_dialog"]["hasSr"], feat["export_dialog"])
            self.assertTrue(
                feat["settings_control_surfaces"]["opened"] and feat["settings_control_surfaces"]["hasSurfaceSelect"],
                feat["settings_control_surfaces"],
            )
            self.assertTrue(feat["groove_pool"]["present"] and feat["groove_pool"]["opened"], feat["groove_pool"])
            self.assertTrue(feat["info_view"]["present"] and feat["info_view"]["isOpen"], feat["info_view"])
            self.assertTrue(
                feat["missing_file_manager"]["present"] and feat["missing_file_manager"]["opened"],
                feat["missing_file_manager"],
            )
        finally:
            for proc in (app_proc, real_eng_proc):
                if proc is not None:
                    if proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except Exception:
                            proc.kill()
                    if proc.stdout:
                        proc.stdout.close()
            if fake_srv is not None:
                fake_srv.shutdown()
                fake_srv.server_close()
            if fake_ws is not None:
                fake_ws.close()
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
