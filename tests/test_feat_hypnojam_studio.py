"""Tests for Embedded Zero-Daemon HypnoJam (Magenta RealTime 3) Studio Track.

Covers:
  - Backend discovery (`find_daemon_binary`, `find_weights_dir`, loopback URL)
  - All `/api/daw/hypnojam/*` GET & POST routes
  - Strict HTTP 400 validation (NaN, Inf, wrong types, bools, out-of-range role/sliders)
  - Daemon supervision (managed auto-start/stop/shutdown vs external daemon preservation)
  - Graceful unavailable state (non-Apple-Silicon, missing binary, missing weights)
  - 1-click zero-feedback DAW Jam & Record Setup via mocked engine MCP & Demo offline fallback
  - Frontend `hypnojam.js` Node runtime checks (`open`, `close`, `Escape`, Demo `addJamTrack`, `setConfig`, triggers)
  - `hypnojam.css` WCAG AA (>= 4.5:1) contrast verification across dark, light, paper, psychedelic themes
"""
from __future__ import annotations

import http.server
import json
import math
import os
import re
import shutil
import socketserver
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw_hypnojam as DHJ
from hypnomix.core import tools
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

REPO_ROOT = Path(__file__).resolve().parent.parent
HYPNOJAM_JS = REPO_ROOT / "hypnomix" / "app" / "daw" / "js" / "hypnojam.js"
HYPNOJAM_CSS = REPO_ROOT / "hypnomix" / "app" / "daw" / "css" / "hypnojam.css"


class _MockDaemonServer:
    """Ephemeral loopback HTTP server emulating hypnomix-mrt3d."""

    def __init__(self, legacy_only: bool = False):
        self.legacy_only = legacy_only
        self.requests: list[tuple[str, str, dict]] = []
        self.state = {
            "state": "running",
            "pid": 42424,
            "role": 2,
            "prompt": "tight organic acoustic drums following my groove",
            "role_strength": 3.6,
            "audio_follow": 0.6,
            "style_strength": 1.4,
            "creativity": 1.0,
            "temperature": 1.0,
            "busy_ms": 28.4,
            "frame_ms": 34.2,
            "frames_generated": 120,
            "resync_events": 0,
            "text_encoder_status": 2,
        }
        self._server = None
        self._thread = None
        self.port = 0

    def __enter__(self):
        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                del fmt, args

            def _send(self, code: int, payload: dict):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parent.requests.append(("GET", self.path, {}))
                if self.path == "/status":
                    self._send(200, parent.state)
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                cl = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(cl).decode("utf-8") if cl > 0 else "{}"
                body = json.loads(raw or "{}")
                parent.requests.append(("POST", self.path, body))

                if self.path == "/config":
                    if parent.legacy_only:
                        self._send(404, {"error": "not found"})
                        return
                    for k in ("prompt", "role", "role_strength", "audio_follow", "style_strength", "creativity", "temperature"):
                        if k in body:
                            parent.state[k] = body[k]
                    self._send(200, {"ok": True, "applied": body})
                    return

                if self.path == "/reset":
                    if parent.legacy_only:
                        self._send(404, {"error": "not found"})
                        return
                    parent.state["frames_generated"] = 0
                    self._send(200, {"ok": True, "reset": True})
                    return

                if self.path == "/prompt":
                    parent.state["prompt"] = str(body.get("text") or "")
                    self._send(200, {"ok": True, "prompt": parent.state["prompt"]})
                    return

                if self.path == "/params":
                    if "role" in body:
                        parent.state["role"] = int(body["role"])
                    if "cfg_role" in body:
                        parent.state["role_strength"] = float(body["cfg_role"])
                    if "cfg_audio" in body:
                        parent.state["audio_follow"] = float(body["cfg_audio"])
                    if "cfg_style" in body:
                        parent.state["style_strength"] = float(body["cfg_style"])
                    if "temperature" in body:
                        parent.state["temperature"] = float(body["temperature"])
                    self._send(200, {"ok": True})
                    return

                self._send(404, {"error": "not found"})

        class ReusableTCPServer(socketserver.TCPServer):
            allow_reuse_address = True

        self._server = ReusableTCPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        del exc_type, exc, tb
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class _FakeProc:
    """Fake Popen process for testing Studio-managed supervision without spawning real binaries."""

    def __init__(self, pid: int = 9001):
        self.pid = pid
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        del timeout
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


class _FakeEngine:
    """Mock HypnoDAW engine supporting MCP tools/call for zero-feedback setup tests."""

    def __init__(self, tracks=None, plugins=None, connected: bool = True):
        self._connected = connected
        self.tracks = list(tracks) if tracks is not None else [
            {"id": "1", "name": "Master", "type": "master_bus"},
            {"id": "2", "name": "Guitar", "type": "audio_track"},
            {"id": "3", "name": "Keys", "type": "midi_track"},
        ]
        self.plugins = list(plugins) if plugins is not None else [
            {"name": "HypnoJam", "uniqueId": "com.hypnomix.hypnojam", "type": "CLAP"},
        ]
        self.track_plugins: dict[str, list[dict]] = {}
        self.calls: list[tuple[str, dict]] = []
        self._next_id = 10

    def connected(self) -> bool:
        return self._connected

    def call(self, method: str, params=None, timeout=None):
        del timeout
        assert method == "tools/call", f"Unexpected MCP method: {method}"
        name = params["name"]
        args = params.get("arguments") or {}
        self.calls.append((name, args))

        if name == "tracks_list":
            return {"structuredContent": {"tracks": list(self.tracks)}}

        if name == "tracks_add":
            tid = str(self._next_id)
            self._next_id += 1
            tr = {"id": tid, "name": args.get("name", f"Track {tid}"), "type": "audio_track"}
            self.tracks.append(tr)
            return {"structuredContent": {"tracks": [tr]}}

        if name == "buses_add":
            bid = str(self._next_id)
            self._next_id += 1
            bus = {"id": bid, "name": args.get("name", f"Bus {bid}"), "type": "audio_bus"}
            self.tracks.append(bus)
            return {"structuredContent": {"buses": [bus]}}

        if name == "track_get_info":
            tid = str(args.get("id"))
            return {"structuredContent": {"id": tid, "plugins": list(self.track_plugins.get(tid, []))}}

        if name == "plugin_list_available":
            return {"structuredContent": {"plugins": list(self.plugins)}}

        if name == "plugin_rescan":
            return {"structuredContent": {"ok": True}}

        if name == "plugin_add_by_unique_id":
            tid = str(args.get("id"))
            self.track_plugins.setdefault(tid, []).append({"name": "HypnoJam", "uniqueId": args.get("uniqueId")})
            return {"structuredContent": {"ok": True}}

        if name == "plugin_set_parameter_by_index_value":
            return {"structuredContent": {"ok": True}}

        if name == "track_add_send":
            return {"structuredContent": {"ok": True}}

        if name == "track_get_io":
            tid = str(args.get("track_id"))
            return {"structuredContent": {"output_ports": [f"bus_{tid}/out_1", f"bus_{tid}/out_2"]}}

        if name in ("track_connect_input", "track_set_monitoring", "track_set_rec_enable"):
            return {"structuredContent": {"ok": True}}

        raise AssertionError(f"Unhandled mock MCP tool: {name}")


def _reset_module_state():
    DHJ.shutdown()
    with DHJ._LOCK:
        DHJ._CONFIG.clear()
        DHJ._CONFIG.update(DHJ.DEFAULT_CONFIG)
        DHJ._LAST_ERROR = ""
        DHJ._LEGACY_DAEMON_API = False


class HypnoJamBackendTests(unittest.TestCase):
    def setUp(self):
        _reset_module_state()

    def tearDown(self):
        _reset_module_state()

    def test_discovery_and_unavailable_states_never_crash(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fake_bin = td_path / "hypnomix-mrt3d"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_bin.chmod(0o755)

            empty_weights = td_path / "empty_weights"
            empty_weights.mkdir()
            valid_weights = td_path / "valid_weights"
            (valid_weights / "models" / "mrt3_base").mkdir(parents=True)
            (valid_weights / "models" / "mrt3_base" / "mrt3_base.mlxfn").write_bytes(b"weights")

            # Non-Apple-Silicon without CUDA/Vulkan GPU -> structured unavailable status without crashing
            with mock.patch.dict(os.environ, {
                "HYPNOMIX_MRT3D_BIN": str(fake_bin),
                "HYPNOMIX_MRT3_WEIGHTS": str(valid_weights),
                "HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19991",
            }, clear=False), mock.patch.object(DHJ, "is_apple_silicon", return_value=False), \
                 mock.patch.object(DHJ, "has_cuda_gpu", return_value=False), \
                 mock.patch.object(DHJ, "has_vulkan_gpu", return_value=False):
                code, st = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code, 200)
                self.assertTrue(st["ok"])
                self.assertFalse(st["available"])
                self.assertFalse(st["running"])
                self.assertIn("Apple Silicon", st["reason"])
                self.assertTrue(st["setup_hint"])

            # Empty weights directory is not falsely accepted
            with mock.patch.dict(os.environ, {
                "HYPNOMIX_MRT3D_BIN": str(fake_bin),
                "HYPNOMIX_MRT3_WEIGHTS": str(empty_weights),
                "HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19991",
            }, clear=False), mock.patch.object(DHJ, "is_apple_silicon", return_value=True), \
                 mock.patch.object(Path, "home", return_value=td_path):
                self.assertIsNone(DHJ.find_weights_dir())
                code, st = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code, 200)
                self.assertFalse(st["available"])
                self.assertIn("weights", st["reason"].lower())

            # Missing binary -> unavailable with clear setup hint
            with mock.patch.dict(os.environ, {
                "HYPNOMIX_MRT3D_BIN": str(td_path / "missing-bin"),
                "HYPNOMIX_MRT3_WEIGHTS": str(valid_weights),
                "HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19991",
            }, clear=False), mock.patch.object(DHJ, "is_apple_silicon", return_value=True), \
                 mock.patch.object(shutil, "which", return_value=None), \
                 mock.patch.object(Path, "home", return_value=td_path):
                self.assertIsNone(DHJ.find_daemon_binary())
                code, st = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code, 200)
                self.assertFalse(st["available"])
                self.assertIn("binary", st["reason"].lower())

            # Non-loopback URL is rejected
            with mock.patch.dict(os.environ, {"HYPNOMIX_MRT3D_URL": "http://example.com:17393"}, clear=False):
                with self.assertRaises(ValueError):
                    DHJ.daemon_base_url()

    def test_without_an_engine_nothing_is_added_and_the_words_are_plain(self):
        from hypnomix import extras as X
        eng = _FakeEngine()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(DHJ, "_probe_daemon", return_value=None), \
                mock.patch.object(DHJ, "find_daemon_binary", return_value=None), \
                mock.patch.object(DHJ, "find_mrt_generate_binary", return_value=None), \
                mock.patch.object(DHJ, "find_weights_dir", return_value=None), \
                mock.patch.object(DHJ, "is_apple_silicon", return_value=True), \
                mock.patch.object(X, "_platform_key", return_value=("darwin", "arm64")), \
                mock.patch.object(Path, "home", return_value=Path(td)):
            before = json.dumps(DHJ.list_tracks(engine=eng))
            code, res = DHJ.handle_post("/api/daw/hypnojam/setup", {"source_track": "all_music", "arm_record": True}, engine=eng)
            self.assertEqual((code, res["ok"]), (409, False))
            self.assertIn("Nothing was added to your song", res["error"])
            self.assertEqual(json.dumps(DHJ.list_tracks(engine=eng)), before)
            st = DHJ.get_status()
            self.assertIn("needs a download", st["reason"])
            self.assertIn("Setup > Extras", st["setup_hint"])
            self.assertNotIn("HYPNOMIX_", st["reason"] + st["setup_hint"])

        # Unsupported hardware points to Groove Drummer instead of a download
        with tempfile.TemporaryDirectory() as td, mock.patch.object(DHJ, "_probe_daemon", return_value=None), \
                mock.patch.object(DHJ, "is_apple_silicon", return_value=False), \
                mock.patch.object(DHJ, "has_cuda_gpu", return_value=False), \
                mock.patch.object(DHJ, "has_vulkan_gpu", return_value=False), \
                mock.patch.object(Path, "home", return_value=Path(td)):
            st = DHJ.get_status()
            self.assertFalse(st["available"])
            self.assertIn("Groove Drummer", st["setup_hint"])

    def test_offline_render_accompaniment_and_silent_guide_routing(self):
        eng = _FakeEngine()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mrt_bin = td_path / "bin" / "mrt-generate"
            mrt_bin.parent.mkdir(parents=True)
            mrt_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            mrt_bin.chmod(0o755)
            mdir = td_path / "models" / "mrt3"
            mdir.mkdir(parents=True)
            (mdir / "magenta-realtime-3-base-Q4_K_M.gguf").write_bytes(b"GGUF")
            (mdir / "spectrostream-mrt3-F32.gguf").write_bytes(b"GGUF")
            in_wav = td_path / "guide_chords.wav"
            in_wav.write_bytes(b"RIFF-FAKE-WAV")

            captured_cmd: list[str] = []

            def fake_run(cmd, **kwargs):
                del kwargs
                captured_cmd[:] = list(cmd)
                # Write output WAV at cmd[5] (--wav MODEL CODEC INPUT OUTPUT)
                Path(cmd[5]).write_bytes(b"RIFF-OUT-WAV")
                return mock.Mock(returncode=0, stdout="ok", stderr="")

            env = {
                "HYPNOMIX_HOME": str(td_path),
                "HYPNOMIX_MRT_GENERATE_BIN": str(mrt_bin),
                "HYPNOMIX_MRT3_WEIGHTS": str(mdir),
                "HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19991",
            }
            with mock.patch.dict(os.environ, env, clear=False), \
                    mock.patch.object(DHJ, "is_apple_silicon", return_value=True), \
                    mock.patch.object(DHJ, "_probe_daemon", return_value=None), \
                    mock.patch.object(DHJ, "find_daemon_binary", return_value=None), \
                    mock.patch.object(subprocess, "run", side_effect=fake_run):
                # Status exposes offline_available=True and compute_backend=metal
                code, st = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code, 200)
                self.assertTrue(st["available"])
                self.assertTrue(st["offline_available"])
                self.assertFalse(st["live_available"])
                self.assertEqual(st["backend"], "ggml")
                self.assertEqual(st["compute_backend"], "metal")

                # Validation checks
                c400, _ = DHJ.handle_post("/api/daw/hypnojam/render", {})
                self.assertEqual(c400, 400)
                c404, _ = DHJ.handle_post("/api/daw/hypnojam/render", {"input_path": str(td_path / "missing.wav")})
                self.assertEqual(c404, 404)
                c400b, _ = DHJ.handle_post("/api/daw/hypnojam/render", {"input_path": str(in_wav), "prime_bars": 99})
                self.assertEqual(c400b, 400)

                # Valid offline render with silent_guide + bar-aligned priming
                code, r = DHJ.handle_post("/api/daw/hypnojam/render", {
                    "input_path": str(in_wav),
                    "role": 2,
                    "silent_guide": True,
                    "prime_bars": 2,
                    "prime_bpm": 124.0,
                    "beats_per_bar": 4,
                    "seed": 7,
                })
                self.assertEqual(code, 200, r)
                self.assertTrue(r["ok"])
                self.assertTrue(r["silent_guide"])
                self.assertEqual(r["compute_backend"], "metal")
                self.assertEqual(r["role_cli"], "drums")
                self.assertTrue(Path(r["output_path"]).is_file())
                self.assertNotEqual(Path(r["output_path"]).resolve(), in_wav.resolve())
                self.assertIn("--backend", captured_cmd)
                self.assertEqual(captured_cmd[captured_cmd.index("--backend") + 1], "metal")
                self.assertEqual(captured_cmd[captured_cmd.index("--prime-bars") + 1], "2")
                self.assertEqual(captured_cmd[captured_cmd.index("--prime-bpm") + 1], "124.00")

                # Silent Guide Track routing in live MCP setup sends pre-fader (postFader=False) & silences guide track
                code, setup_res = DHJ.handle_post("/api/daw/hypnojam/setup", {
                    "source_track": "guide",
                    "silent_guide": True,
                    "arm_record": True,
                    "auto_start": False,
                }, engine=eng)
                self.assertEqual(code, 200, setup_res)
                self.assertTrue(setup_res["ok"])
                self.assertTrue(setup_res["silent_guide"])
                send_calls = [c for c in eng.calls if c[0] == "track_add_send"]
                self.assertTrue(send_calls)
                self.assertFalse(send_calls[-1][1]["postFader"])
                self.assertTrue(any("HypnoJam Guide" in s for s in setup_res["steps"]))
                self.assertTrue(any("Silent Guide" in s for s in setup_res["steps"]))

                # MRT2 MIDI-to-audio: 409 before MRT2 checkpoint is present
                c409, r409 = DHJ.handle_post("/api/daw/hypnojam/generate", {"seconds": 6.0})
                self.assertEqual(c409, 409)
                self.assertIn("MRT2", r409["error"])

                # Place MRT2 checkpoint -> mrt2_available=True and POST /api/daw/hypnojam/generate succeeds
                (mdir / "magenta-realtime-2-base-Q8_0.gguf").write_bytes(b"GGUF-MRT2")
                code_st2, st2 = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code_st2, 200)
                self.assertTrue(st2["mrt2_available"])

                # Validation checks for /generate
                self.assertEqual(DHJ.handle_post("/api/daw/hypnojam/generate", {"seconds": 999})[0], 400)
                self.assertEqual(DHJ.handle_post("/api/daw/hypnojam/generate", {"drums": "loud"})[0], 400)
                self.assertEqual(
                    DHJ.handle_post("/api/daw/hypnojam/generate", {"notes": [{"start": 0, "duration": 0.5, "pitch": 200}]})[0],
                    400,
                )

                mrt2_cmd: list[str] = []
                notes_seen: list[str] = []

                def fake_run_mrt2(cmd, **kwargs):
                    del kwargs
                    mrt2_cmd[:] = list(cmd)
                    # --generate MRT2 CODEC OUTPUT ...
                    Path(cmd[4]).write_bytes(b"RIFF-MRT2-WAV")
                    if "--notes" in cmd:
                        nf = Path(cmd[cmd.index("--notes") + 1])
                        notes_seen.append(nf.read_text(encoding="utf-8"))
                    return mock.Mock(returncode=0, stdout="ok", stderr="")

                with mock.patch.object(subprocess, "run", side_effect=fake_run_mrt2):
                    g_code, g_res = DHJ.handle_post("/api/daw/hypnojam/generate", {
                        "seconds": 8.0,
                        "drums": "on",
                        "notes_only": True,
                        "note_onsets": True,
                        "notes": [
                            {"start": 0.0, "duration": 0.5, "pitch": 60},
                            {"start": 0.5, "duration": 0.5, "pitch": 64},
                        ],
                        "continue_path": str(in_wav),
                        "seed": 11,
                    })
                self.assertEqual(g_code, 200, g_res)
                self.assertTrue(g_res["ok"])
                self.assertEqual(g_res["note_count"], 2)
                self.assertEqual(g_res["drums"], "on")
                self.assertTrue(Path(g_res["output_path"]).is_file())
                self.assertIn("--generate", mrt2_cmd)
                self.assertIn("--notes-only", mrt2_cmd)
                self.assertIn("--note-onsets", mrt2_cmd)
                self.assertIn("--continue", mrt2_cmd)
                self.assertEqual(len(notes_seen), 1)
                self.assertIn("0.0000 0.5000 60", notes_seen[0])
                # Temp notes file cleaned up after run
                self.assertFalse(Path(mrt2_cmd[mrt2_cmd.index("--notes") + 1]).exists())

    def test_a_jam_is_only_suggested_where_it_can_play(self):
        root = Path(DHJ.__file__).parent
        self.assertIn("HX.hypnoJam.canPlay()) add('jam'", (root / "daw/js/assistant.js").read_text(encoding="utf-8"))
        suggest = (root / "daw/js/chat_suggest.js").read_text(encoding="utf-8")
        self.assertEqual(suggest.count("jamReady() && {"), suggest.count("_jam'"))
        self.assertNotIn("btnToolHypnoJam", (root / "setup.js").read_text(encoding="utf-8"), "the page of what it can do promises a jam")

    def test_managed_start_stop_and_external_daemon_preservation(self):
        with tempfile.TemporaryDirectory() as td, _MockDaemonServer() as srv:
            td_path = Path(td)
            fake_bin = td_path / "hypnomix-mrt3d"
            fake_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            fake_bin.chmod(0o755)
            valid_weights = td_path / "weights"
            (valid_weights / "models" / "mrt3_base").mkdir(parents=True)
            (valid_weights / "models" / "mrt3_base" / "mrt3_base.mlxfn").write_bytes(b"ok")
            (valid_weights / "resources").mkdir(parents=True)

            env = {
                "HYPNOMIX_MRT3D_BIN": str(fake_bin),
                "HYPNOMIX_MRT3_WEIGHTS": str(valid_weights),
                "HYPNOMIX_MRT3D_URL": srv.url,
                "HYPNOMIX_HOME": str(td_path / "hm"),
            }

            # 1. Already-running external daemon -> reused with managed=False, stop NEVER kills it
            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(DHJ, "is_apple_silicon", return_value=True):
                code, st = DHJ.handle_post("/api/daw/hypnojam/start", {"prompt": "deep analog synth bass", "role": 1})
                self.assertEqual(code, 200)
                self.assertTrue(st["running"])
                self.assertFalse(st["managed"])
                self.assertEqual(st["busy_ms"], 28.4)
                self.assertEqual(st["prompt"], "deep analog synth bass")

                code_stop, st_stop = DHJ.handle_post("/api/daw/hypnojam/stop", {})
                self.assertEqual(code_stop, 200)
                self.assertFalse(st_stop["stopped"])
                self.assertTrue(st_stop["running"])
                self.assertFalse(DHJ.shutdown())

            # 2. Managed auto-spawn when daemon is not yet running -> starts, tracks managed=True, stops cleanly
            fake_proc = _FakeProc(pid=54321)
            probe_calls = {"n": 0}
            real_probe = DHJ._probe_daemon

            def staged_probe(timeout=0.8):
                probe_calls["n"] += 1
                if probe_calls["n"] == 1:
                    return None  # Not running before spawn
                return real_probe(timeout=timeout)

            with mock.patch.dict(os.environ, env, clear=False), \
                 mock.patch.object(DHJ, "is_apple_silicon", return_value=True), \
                 mock.patch.object(DHJ, "_probe_daemon", side_effect=staged_probe), \
                 mock.patch.object(subprocess, "Popen", return_value=fake_proc) as popen_mock:
                code, st = DHJ.handle_post("/api/daw/hypnojam/start", {"prompt": "warm Rhodes chords", "role": 3})
                self.assertEqual(code, 200)
                self.assertTrue(st["running"])
                self.assertTrue(st["managed"])
                popen_mock.assert_called_once()
                spawn_cmd = popen_mock.call_args[0][0]
                self.assertEqual(spawn_cmd[0], str(fake_bin))
                self.assertIn("--port", spawn_cmd)
                self.assertIn(str(srv.port), spawn_cmd)
                self.assertIn("--prompt", spawn_cmd)
                self.assertIn("warm Rhodes chords", spawn_cmd)
                self.assertIn("--role", spawn_cmd)
                self.assertIn("--model-dir", spawn_cmd)

                # Stop terminates the managed process cleanly
                code_stop, st_stop = DHJ.handle_post("/api/daw/hypnojam/stop", {})
                self.assertEqual(code_stop, 200)
                self.assertTrue(st_stop["stopped"])
                self.assertTrue(fake_proc.terminated)
                self.assertFalse(st_stop["managed"])

    def test_config_validation_400_and_daemon_forwarding(self):
        with _MockDaemonServer() as srv, mock.patch.dict(os.environ, {"HYPNOMIX_MRT3D_URL": srv.url}, clear=False):
            # Valid config forwards cleanly to POST /config
            code, res = DHJ.handle_post("/api/daw/hypnojam/config", {
                "prompt": "breakbeat jungle drums",
                "role": 2,
                "role_strength": 4.2,
                "audio_follow": 1.25,
                "style_strength": 2.0,
                "creativity": 1.15,
            })
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertTrue(res["applied"])
            self.assertEqual(res["config"]["temperature"], 1.15)
            self.assertEqual(res["config"]["creativity"], 1.15)
            self.assertTrue(any(m == "POST" and p == "/config" for m, p, _ in srv.requests))

            # Reset forwards to POST /reset
            code_r, res_r = DHJ.handle_post("/api/daw/hypnojam/reset", {})
            self.assertEqual(code_r, 200)
            self.assertTrue(res_r["reset"])
            self.assertTrue(any(m == "POST" and p == "/reset" for m, p, _ in srv.requests))

            # Every invalid payload must return HTTP 400
            bad_payloads = [
                {"temperature": float("nan")},
                {"temperature": float("inf")},
                {"audio_follow": float("-inf")},
                {"role_strength": "high"},
                {"style_strength": True},
                {"creativity": -0.5},
                {"temperature": 9.9},
                {"role": -1},
                {"role": 8},
                {"role": 1.5},
                {"role": True},
                {"role": "drums"},
                {"prompt": 12345},
                "not-a-dict",
                [1, 2, 3],
            ]
            for bad in bad_payloads:
                bcode, bres = DHJ.handle_post("/api/daw/hypnojam/config", bad)
                self.assertEqual(bcode, 400, f"Expected 400 for payload {bad!r}, got {bcode}: {bres}")
                self.assertFalse(bres["ok"])

            # Invalid start params also return 400
            scode, _ = DHJ.handle_post("/api/daw/hypnojam/start", {"role": 99})
            self.assertEqual(scode, 400)
            scode2, _ = DHJ.handle_post("/api/daw/hypnojam/start", {"prompt": 42})
            self.assertEqual(scode2, 400)

        # Legacy daemon fallback (/config -> 404 => /prompt + /params, /reset -> 404 => /params paused toggle)
        with _MockDaemonServer(legacy_only=True) as legacy_srv, \
             mock.patch.dict(os.environ, {"HYPNOMIX_MRT3D_URL": legacy_srv.url}, clear=False):
            code, res = DHJ.handle_post("/api/daw/hypnojam/config", {
                "prompt": "ambient shimmer pads",
                "role": 3,
                "audio_follow": 1.1,
            })
            self.assertEqual(code, 200)
            self.assertTrue(res["applied"])
            paths = [p for m, p, _ in legacy_srv.requests if m == "POST"]
            self.assertIn("/config", paths)
            self.assertIn("/prompt", paths)
            self.assertIn("/params", paths)

            code_r, res_r = DHJ.handle_post("/api/daw/hypnojam/reset", {})
            self.assertEqual(code_r, 200)
            self.assertTrue(res_r["reset"])

    def test_tracks_and_zero_feedback_mcp_setup_sequence(self):
        fake_eng = _FakeEngine()

        # 1. GET /api/daw/hypnojam/tracks filters Master out
        code_t, res_t = DHJ.handle_get("/api/daw/hypnojam/tracks", engine=fake_eng)
        self.assertEqual(code_t, 200)
        self.assertTrue(res_t["connected"])
        names = [t["name"] for t in res_t["tracks"]]
        self.assertEqual(names, ["Guitar", "Keys"])
        self.assertNotIn("Master", names)

        # Disconnected engine -> empty list without error
        code_off, res_off = DHJ.handle_get("/api/daw/hypnojam/tracks", engine=_FakeEngine(connected=False))
        self.assertEqual(code_off, 200)
        self.assertFalse(res_off["connected"])
        self.assertEqual(res_off["tracks"], [])

        # 2. Live zero-feedback setup (all_music + arm_record=True)
        with mock.patch.dict(os.environ, {"HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19992"}, clear=False), \
             mock.patch.object(DHJ, "is_apple_silicon", return_value=False):
            code_s, res_s = DHJ.handle_post(
                "/api/daw/hypnojam/setup",
                {"source_track": "all_music", "arm_record": True, "role": 2, "prompt": "tight organic acoustic drums following my groove", "auto_start": False},
                engine=fake_eng,
            )

        self.assertEqual(code_s, 200)
        self.assertTrue(res_s["ok"])
        self.assertTrue(res_s["connected"])
        self.assertFalse(res_s["demo"])
        self.assertTrue(res_s["plugin_inserted"])
        self.assertEqual(res_s["sends_added"], 2)
        self.assertTrue(res_s["armed"])
        self.assertEqual(res_s["source_ids"], ["2", "3"])

        # Verify exact zero-feedback plugin params: Wet=1.0 (idx 2), Dry=0.0 (idx 3), Input Source=Sidechain 1.0 (idx 4)
        param_calls = {
            args["parameterIndex"]: args["value"]
            for tool_name, args in fake_eng.calls
            if tool_name == "plugin_set_parameter_by_index_value"
        }
        self.assertEqual(param_calls.get(DHJ.PARAM_WET_MIX), 1.0)
        self.assertEqual(param_calls.get(DHJ.PARAM_DRY_MIX), 0.0)
        self.assertEqual(param_calls.get(DHJ.PARAM_INPUT_SOURCE), 1.0)
        self.assertEqual(param_calls.get(DHJ.PARAM_ROLE), 2.0)

        # Verify sends never feed from Master, HypnoJam AI, or HypnoJam Rec
        send_sources = [args["id"] for tool_name, args in fake_eng.calls if tool_name == "track_add_send"]
        self.assertEqual(send_sources, ["2", "3"])
        self.assertNotIn(res_s["ai_bus_id"], send_sources)
        self.assertNotIn(res_s["rec_track_id"], send_sources)

        # Verify Rec track was wired from HypnoJam AI, monitoring set to disk, and armed
        connect_calls = [args for tool_name, args in fake_eng.calls if tool_name == "track_connect_input"]
        self.assertEqual(len(connect_calls), 2)
        self.assertTrue(all(c["track_id"] == res_s["rec_track_id"] and c["exclusive"] for c in connect_calls))
        mon_calls = [args for tool_name, args in fake_eng.calls if tool_name == "track_set_monitoring"]
        self.assertTrue(any(m["track_id"] == res_s["rec_track_id"] and m["mode"] == "disk" for m in mon_calls))
        arm_calls = [args for tool_name, args in fake_eng.calls if tool_name == "track_set_rec_enable"]
        self.assertTrue(any(a["id"] == res_s["rec_track_id"] and a["value"] is True for a in arm_calls))

        # 3. Re-running setup is idempotent (reuses HypnoJam AI, plugin, and HypnoJam Rec)
        prev_len = len(fake_eng.tracks)
        with mock.patch.object(DHJ, "is_apple_silicon", return_value=False):
            code_s2, res_s2 = DHJ.handle_post(
                "/api/daw/hypnojam/setup",
                {"source_track": "all_music", "arm_record": True, "auto_start": False},
                engine=fake_eng,
            )
        self.assertEqual(code_s2, 200)
        self.assertEqual(len(fake_eng.tracks), prev_len)
        self.assertEqual(res_s2["ai_bus_id"], res_s["ai_bus_id"])
        self.assertEqual(res_s2["rec_track_id"], res_s["rec_track_id"])

        # 4. Feedback protection: targeting HypnoJam AI as source returns HTTP 400
        code_fb, res_fb = DHJ.handle_post(
            "/api/daw/hypnojam/setup",
            {"source_track": res_s["ai_bus_id"], "auto_start": False},
            engine=fake_eng,
        )
        self.assertEqual(code_fb, 400)
        self.assertIn("feedback", res_fb["error"].lower())

        # 5. 'new' source track creates Jam Input
        code_new, res_new = DHJ.handle_post(
            "/api/daw/hypnojam/setup",
            {"source_track": "new", "arm_record": False, "auto_start": False},
            engine=fake_eng,
        )
        self.assertEqual(code_new, 200)
        self.assertTrue(any(t["name"] == "Jam Input" for t in fake_eng.tracks))
        self.assertIsNone(res_new["rec_track_id"])

        # 6. Offline / Demo response when engine is not connected
        code_demo, res_demo = DHJ.handle_post(
            "/api/daw/hypnojam/setup",
            {"source_track": "all_music", "arm_record": True, "auto_start": False},
            engine=_FakeEngine(connected=False),
        )
        self.assertEqual(code_demo, 200)
        self.assertTrue(res_demo["ok"])
        self.assertFalse(res_demo["connected"])
        self.assertTrue(res_demo["demo"])
        self.assertEqual(res_demo["ai_bus_id"], "hypnojam_ai")
        self.assertEqual(res_demo["rec_track_id"], "hypnojam_rec")

        # 7. Unknown route returns 404, non-hypnojam path returns None
        self.assertEqual(DHJ.handle_get("/api/daw/hypnojam/nope")[0], 404)
        self.assertEqual(DHJ.handle_post("/api/daw/hypnojam/nope", {})[0], 404)
        self.assertIsNone(DHJ.handle_get("/api/daw/other"))
        self.assertIsNone(DHJ.handle_post("/api/daw/other", {}))


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    def rel_lum(rgb):
        vals = []
        for ch in rgb:
            c = ch / 255.0
            vals.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
        return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]

    l1 = rel_lum(_hex_to_rgb(fg_hex))
    l2 = rel_lum(_hex_to_rgb(bg_hex))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


class HypnoJamFrontendAndCssTests(unittest.TestCase):
    def test_css_wcag_aa_contrast_across_four_themes_and_safari_rules(self):
        css = HYPNOJAM_CSS.read_text(encoding="utf-8")

        # Safari 15.6.1: -webkit-user-select immediately before every user-select: none
        lines = [l.strip() for l in css.splitlines() if l.strip()]
        for idx, line in enumerate(lines):
            if line.startswith("user-select:"):
                self.assertGreater(idx, 0)
                self.assertTrue(
                    lines[idx - 1].startswith("-webkit-user-select:"),
                    f"Missing -webkit-user-select before {line} at line {idx + 1}",
                )

        # Parse per-theme variables for dark, light, paper, psychedelic
        theme_blocks = {
            "dark": re.search(r'\[data-theme="dark"\]\s*\{([^}]*)\}', css, re.S),
            "light": re.search(r'\[data-theme="light"\]\s*\{([^}]*)\}', css, re.S),
            "paper": re.search(r'\[data-theme="paper"\]\s*\{([^}]*)\}', css, re.S),
            "psychedelic": re.search(r'\[data-theme="psychedelic"\]\s*\{([^}]*)\}', css, re.S),
        }
        for theme, match in theme_blocks.items():
            self.assertIsNotNone(match, f"Missing CSS block for theme {theme}")
            vars_map = dict(re.findall(r"(--hj-[a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\s*;", match.group(1)))
            pairs = [
                ("--hj-tx", "--hj-panel-bg"),
                ("--hj-tx", "--hj-card-bg"),
                ("--hj-tx", "--hj-input-bg"),
                ("--hj-tx-muted", "--hj-card-bg"),
                ("--hj-badge-tx", "--hj-badge-bg"),
                ("--hj-chip-tx", "--hj-chip-bg"),
                ("--hj-cta-tx", "--hj-cta-bg"),
                ("--hj-ok-tx", "--hj-ok-bg"),
                ("--hj-warn-tx", "--hj-warn-bg"),
                ("--hj-bad-tx", "--hj-bad-bg"),
            ]
            for fg_var, bg_var in pairs:
                self.assertIn(fg_var, vars_map, f"{theme} missing {fg_var}")
                self.assertIn(bg_var, vars_map, f"{theme} missing {bg_var}")
                ratio = _contrast_ratio(vars_map[fg_var], vars_map[bg_var])
                self.assertGreaterEqual(
                    ratio,
                    4.5,
                    f"WCAG AA contrast failure in {theme}: {fg_var} ({vars_map[fg_var]}) on "
                    f"{bg_var} ({vars_map[bg_var]}) = {ratio:.2f}:1 < 4.5:1",
                )

    @unittest.skipUnless(shutil.which("node"), "node is required for JS runtime checks")
    def test_hypnojam_js_syntax_and_node_runtime_behavior(self):
        node = shutil.which("node")
        chk = subprocess.run(
            [node, "--check", str(HYPNOJAM_JS)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(15),
            **tools.no_window_kwargs(),
        )
        self.assertEqual(chk.returncode, 0, chk.stderr)

        # Ensure Safari 15.6.1 JS bans are respected
        js_src = HYPNOJAM_JS.read_text(encoding="utf-8")
        self.assertNotIn("Object.hasOwn", js_src)
        self.assertNotIn(".at(", js_src)

        harness = r"""
const fs = require('fs');
const src = fs.readFileSync(process.argv[2], 'utf8');

const docL = {};
function El(tag) {
  this.tagName = String(tag || 'div').toUpperCase();
  this.nodeType = 1;
  this.id = '';
  this.cls = [];
  this.attrs = {};
  this.kids = [];
  this.parent = null;
  this.L = {};
  this.hidden = false;
  this.disabled = false;
  this.checked = false;
  this.value = '';
  this.textContent = '';
  const self = this;
  this.classList = {
    add: function () { for (let i = 0; i < arguments.length; i++) if (self.cls.indexOf(arguments[i]) < 0) self.cls.push(arguments[i]); },
    remove: function () { for (let i = 0; i < arguments.length; i++) { const j = self.cls.indexOf(arguments[i]); if (j >= 0) self.cls.splice(j, 1); } },
    contains: function (c) { return self.cls.indexOf(c) >= 0; },
    toggle: function (c, on) { if (on === undefined) on = !this.contains(c); if (on) this.add(c); else this.remove(c); return on; },
  };
}
Object.defineProperty(El.prototype, 'className', {
  get: function () { return this.cls.join(' '); },
  set: function (v) { this.cls = String(v || '').split(/\s+/).filter(Boolean); },
});
El.prototype.appendChild = function (k) { if (k) { k.parent = this; this.kids.push(k); } return k; };
El.prototype.append = function () { for (let i = 0; i < arguments.length; i++) this.appendChild(arguments[i]); };
El.prototype.replaceChildren = function () { this.kids = []; };
El.prototype.setAttribute = function (k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); if (k === 'hidden') this.hidden = true; };
El.prototype.getAttribute = function (k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; };
El.prototype.addEventListener = function (t, f) { (this.L[t] = this.L[t] || []).push(f); };
El.prototype.focus = function () { document.activeElement = this; };
El.prototype.closest = function (sel) {
  const wantIds = sel.split(',').map((s) => s.trim()).filter((s) => s[0] === '#').map((s) => s.slice(1));
  for (let n = this; n; n = n.parent) {
    if (n.id && wantIds.indexOf(n.id) >= 0) return n;
  }
  return null;
};
El.prototype.fire = function (t, e) {
  e = e || {};
  e.target = e.target || this;
  e.type = t;
  e.preventDefault = function () { e.defaultPrevented = true; };
  e.stopPropagation = function () { e._stopped = true; };
  for (let n = this; n && !e._stopped; n = n.parent) {
    (n.L[t] || []).forEach((fn) => fn(e));
  }
  if (!e._stopped) (docL[t] || []).forEach((fn) => fn(e));
  return e;
};
El.prototype.all = function (out) {
  out = out || [];
  for (let i = 0; i < this.kids.length; i++) {
    const k = this.kids[i];
    out.push(k);
    if (k.all) k.all(out);
  }
  return out;
};

const body = new El('body');
const btnTop = new El('button'); btnTop.setAttribute('id', 'btnTopHypnoJam'); body.appendChild(btnTop);
const btnCreate = new El('button'); btnCreate.setAttribute('id', 'btnCreateHypnoJam'); body.appendChild(btnCreate);

global.window = global;
global.HX_TOKEN = 'test-tok';
global.document = {
  readyState: 'complete',
  activeElement: null,
  body: body,
  createElement: (tag) => new El(tag),
  createTextNode: (txt) => ({ nodeType: 3, textContent: String(txt) }),
  getElementById: (id) => {
    const nodes = body.all();
    for (let i = 0; i < nodes.length; i++) if (nodes[i].id === id) return nodes[i];
    return null;
  },
  addEventListener: (t, f) => { (docL[t] = docL[t] || []).push(f); },
};

const fetchCalls = [];
global.fetch = (url, opts) => {
  fetchCalls.push({ url, method: (opts && opts.method) || 'GET', body: opts && opts.body ? JSON.parse(opts.body) : null });
  if (url === '/api/daw/hypnojam/status') {
    return Promise.resolve({
      ok: true, status: 200,
      json: () => Promise.resolve({
        ok: true, available: true, running: false, managed: false, state: 'standby',
        prompt: 'tight organic acoustic drums following my groove', role: 2,
      }),
    });
  }
  if (url === '/api/daw/hypnojam/tracks') {
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, connected: false, tracks: [] }) });
  }
  if (url === '/api/daw/hypnojam/config') {
    const b = JSON.parse(opts.body);
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, applied: false, running: false, config: b }) });
  }
  if (url === '/api/daw/hypnojam/setup') {
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, connected: false, demo: true, steps: ['demo'] }) });
  }
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true }) });
};

const emitted = [];
const toasts = [];
global.HX = {
  S: {
    session: {
      tracks: [
        { id: 't1', name: 'Lead Guitar', kind: 'audio', sends: [], devices: [], clips: [] },
        { id: 't2', name: 'Warm Keys', kind: 'midi', sends: [], devices: [], clips: [] },
      ],
    },
  },
  mcp: { connected: false },
  on: () => {},
  emit: (ev) => emitted.push(ev),
  toast: (m) => toasts.push(m),
  select: () => {},
  renderArrangeHeaders: () => {},
  mountMixer: () => {},
  mountSession: () => {},
  arrange: { dirty: false },
};

eval(src);

(async () => {
  const api = window.HX.hypnoJam;
  const kept = {};
  global.localStorage = { getItem: (k) => (k in kept ? kept[k] : null), setItem: (k, v) => { kept[k] = String(v); }, removeItem: (k) => { delete kept[k]; } };
  const canBeforeAsked = api.canPlay();
  const apiKeys = Object.keys(api).sort();

  // Trigger click opens drawer
  btnTop.fire('click', {});
  const openedState = api.getState();
  const drawer = document.getElementById('hypnoJamDrawer');
  const drawerVisibleAfterOpen = !!drawer && drawer.hidden === false;

  // Escape closes drawer
  body.fire('keydown', { key: 'Escape' });
  const closedByEsc = api.getState().open === false && drawer.hidden === true;

  // Re-open via API and verify close()
  api.open();
  const reopened = api.getState().open === true;
  api.close();
  const closedByApi = api.getState().open === false;

  // setConfig valid + invalid (NaN)
  const cfgOk = await api.setConfig({
    role: 1,
    prompt: 'deep analog synth bass',
    audio_follow: 1.5,
    role_strength: 4.0,
    style_strength: 2.1,
    creativity: 1.2,
  });
  const cfgBadNan = await api.setConfig({ creativity: NaN });
  const cfgBadRole = await api.setConfig({ role: 9 });
  const afterCfg = api.getState();

  // Demo addJamTrack creates HypnoJam AI + HypnoJam Rec idempotently
  const demo1 = await api.addJamTrack({ sourceTrack: 'all_music', recordJam: true });
  const trackNames1 = HX.S.session.tracks.map((t) => t.name);
  const demo2 = await api.addJamTrack({ sourceTrack: 'all_music', recordJam: true });
  const trackNames2 = HX.S.session.tracks.map((t) => t.name);

  const aiTr = HX.S.session.tracks.find((t) => t.name === 'HypnoJam AI');
  const recTr = HX.S.session.tracks.find((t) => t.name === 'HypnoJam Rec');
  const gtrTr = HX.S.session.tracks.find((t) => t.name === 'Lead Guitar');

  const allText = drawer.all().map((n) => n.textContent || '').join(' | ');

  console.log(JSON.stringify({
    apiKeys,
    opened: openedState.open,
    drawerVisibleAfterOpen,
    closedByEsc,
    reopened,
    closedByApi,
    can: [canBeforeAsked, api.canPlay()],
    cfgOk: cfgOk.ok,
    cfgBadNanOk: cfgBadNan.ok,
    cfgBadRoleOk: cfgBadRole.ok,
    afterCfgRole: afterCfg.role,
    afterCfgPrompt: afterCfg.prompt,
    afterCfgAudioFollow: afterCfg.audio_follow,
    demo1Ok: demo1.ok && demo1.demo,
    trackNames1,
    trackNames2,
    aiKind: aiTr && aiTr.kind,
    aiDevName: aiTr && aiTr.devices[0] && aiTr.devices[0].name,
    recArmed: recTr && recTr.arm,
    recMon: recTr && recTr.monitor,
    gtrSentToAi: !!(gtrTr && gtrTr.sends.some((s) => s.name === 'HypnoJam AI')),
    hasHeadline: allText.indexOf('Follows Human Tempo') >= 0 && allText.indexOf('Magenta RealTime 3') >= 0,
    hasCta: allText.indexOf('+ Add AI Jam Track & Wire Recording') >= 0,
    emittedSessionLight: emitted.indexOf('session-light') >= 0,
    fetchPaths: fetchCalls.map((c) => c.method + ' ' + c.url),
  }));
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
"""
        with tempfile.TemporaryDirectory() as td:
            runner_path = Path(td) / "run_hj.js"
            runner_path.write_text(harness, encoding="utf-8")
            proc = subprocess.run(
                [node, str(runner_path), str(HYPNOJAM_JS)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=_timeouts.scaled(20),
                **tools.no_window_kwargs(),
            )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout.strip().splitlines()[-1])

        self.assertEqual(
            data["apiKeys"],
            ["addJamTrack", "canPlay", "close", "getState", "open", "refresh", "setConfig", "toggle"],
        )
        self.assertEqual(data["can"], [False, True])        # a jam is suggested only after an engine was found, not before anybody asked
        self.assertTrue(data["opened"])
        self.assertTrue(data["drawerVisibleAfterOpen"])
        self.assertTrue(data["closedByEsc"])
        self.assertTrue(data["reopened"])
        self.assertTrue(data["closedByApi"])
        self.assertTrue(data["cfgOk"])
        self.assertFalse(data["cfgBadNanOk"])
        self.assertFalse(data["cfgBadRoleOk"])
        self.assertEqual(data["afterCfgRole"], 1)
        self.assertEqual(data["afterCfgPrompt"], "deep analog synth bass")
        self.assertEqual(data["afterCfgAudioFollow"], 1.5)
        self.assertTrue(data["demo1Ok"])
        self.assertEqual(data["trackNames1"], ["Lead Guitar", "Warm Keys", "HypnoJam AI", "HypnoJam Rec"])
        self.assertEqual(data["trackNames2"], data["trackNames1"])  # idempotent
        self.assertEqual(data["aiKind"], "bus")
        self.assertIn("HypnoJam", data["aiDevName"])
        self.assertTrue(data["recArmed"])
        self.assertEqual(data["recMon"], "disk")
        self.assertTrue(data["gtrSentToAi"])
        self.assertTrue(data["hasHeadline"])
        self.assertTrue(data["hasCta"])
        self.assertTrue(data["emittedSessionLight"])
        self.assertIn("POST /api/daw/hypnojam/config", data["fetchPaths"])
        self.assertIn("POST /api/daw/hypnojam/setup", data["fetchPaths"])

    def test_ggml_cuda_backend_discovery_and_gguf_weights(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ggml_bin = td_path / "hypnomix-mrt3d-ggml"
            ggml_bin.write_text("#!/bin/sh\n", encoding="utf-8")
            ggml_bin.chmod(0o755)
            gguf_dir = td_path / "models" / "mrt3"
            gguf_dir.mkdir(parents=True)
            (gguf_dir / "magenta-realtime-3-base-Q4_K_M.gguf").write_bytes(b"GGUF")

            # Windows/Linux NVIDIA CUDA >= 8GB enables ggml backend + GGUF weights
            with mock.patch.dict(os.environ, {
                "HYPNOMIX_HOME": str(td_path),
                "HYPNOMIX_MRT3D_BIN": str(ggml_bin),
                "HYPNOMIX_MRT3_WEIGHTS": "",
                "HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19991",
            }, clear=False), mock.patch.object(DHJ, "is_apple_silicon", return_value=False), \
                 mock.patch.object(DHJ, "has_cuda_gpu", return_value=True), \
                 mock.patch.object(Path, "home", return_value=td_path):
                code, st = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code, 200)
                self.assertEqual(st["backend"], "ggml")
                self.assertTrue(st["available"])
                self.assertEqual(st["weights_dir"], str(gguf_dir))

            # Without Apple Silicon or CUDA/Vulkan GPU, stays cleanly unavailable
            with mock.patch.dict(os.environ, {
                "HYPNOMIX_HOME": str(td_path),
                "HYPNOMIX_MRT3D_BIN": str(ggml_bin),
                "HYPNOMIX_MRT3D_URL": "http://127.0.0.1:19991",
            }, clear=False), mock.patch.object(DHJ, "is_apple_silicon", return_value=False), \
                 mock.patch.object(DHJ, "has_cuda_gpu", return_value=False), \
                 mock.patch.object(DHJ, "has_vulkan_gpu", return_value=False):
                code, st = DHJ.handle_get("/api/daw/hypnojam/status")
                self.assertEqual(code, 200)
                self.assertEqual(st["backend"], "unsupported")
                self.assertFalse(st["available"])

    def test_owned_files_pass_repo_rules(self):
        from tests.test_repo_rules import home_paths_in, names_in, old_names_left, reader_text

        under_name = "".join(map(chr, (65, 114, 100, 111, 117, 114)))
        owned = [
            "hypnomix/app/daw_hypnojam.py",
            "hypnomix/app/daw/js/hypnojam.js",
            "hypnomix/app/daw/css/hypnojam.css",
            "tests/test_feat_hypnojam_studio.py",
        ]
        for rel in owned:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertEqual(names_in(text), set(), f"banned name found in {rel}")
            self.assertEqual(home_paths_in(text), [], f"personal home path found in {rel}")
            self.assertNotIn(under_name.lower(), text.lower(), f"disallowed engine name in {rel}")
            rtxt = reader_text(rel, text)
            self.assertEqual(old_names_left(rtxt), 0, f"legacy spelling found in {rel}")


if __name__ == "__main__":
    unittest.main()
