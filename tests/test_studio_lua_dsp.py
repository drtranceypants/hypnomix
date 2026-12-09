#!/usr/bin/env python3
"""Integration and parity tests for HypnoMix Studio's bundled Lua DSP plug-ins
(HypnoMix Entrancer and HypnoMix Turnaround).

Runs static bundling/metadata checks unconditionally and, when a local Studio engine kit
is installed (~/.hypnomix/engine/<ver> or HYPNOMIX_ENGINE), boots a fresh isolated
scratch copy of the engine on the headless Dummy backend (-b "None (Dummy)") to verify:
  1. sync_studio_scripts() installs both scripts into <kit>/share/scripts/.
  2. plugin_list_available lists both HypnoMix Entrancer and HypnoMix Turnaround.
  3. plugin_add_by_plugin_id + plugin_get_description expose the expected parameter indices.
  4. plugin_set_parameter_by_index_value(Washout: 0 -> 1) measurably alters RMS and spectrum
     across a 4-bar test tone render.
  5. HypnoMix Turnaround renders the same seeded fills as hypnomix.session.turnaround_fx
     on a fixed 4-bar loop (verified through the Studio engine's own embedded Lua runtime).
"""
import json
import math
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_plugins
from hypnomix.ardour import LUA_DSP_DIR, LUA_FILES, sync_studio_scripts
from hypnomix.session import turnaround_fx


ENTRANCER_EXPECTED_PARAMS = [
    "Trance Amount",
    "Filter Pos (-LP/+HP)",
    "Filter Resonance",
    "Filter Drift",
    "Drift Bars",
    "Reverb Wash",
    "Reverb Size",
    "Delay Mix",
    "Delay Mode",
    "Delay Division",
    "Delay Feedback",
    "Slow Phaser",
    "Width Breathe",
    "Trance Pump",
    "Warmth",
    "Washout",
    "Keep Lows (120 Hz)",
    "Wet/Dry Mix",
    "Tempo (BPM)",
    "Saturation",
    "Distortion",
    "Reverb Mode",
    "Iso Low (dB)",
    "Iso Mid (dB)",
    "Iso High (dB)",
    "Kill Low",
    "Kill Mid",
    "Kill High",
    "Filter Wet/Dry",
    "Phaser Stages",
    "Pump Rate",
    "Saturation Mode",
    "Distortion Mode",
    "Pump Shift +1 Beat",
    "Pump Drums Dry",
    "Pump Auto Beat",
    "Trance Gate",
    "Gate Mode",
]

TURNAROUND_EXPECTED_PARAMS = [
    "Phrase",
    "Where",
    "Grow (2x / 4x)",
    "Chance",
    "Level",
    "Seed",
    "Evolve",
    "Offset",
    "Keep Lows (<150 Hz)",
    "Wet Mix",
    "Fill Now",
    "Weight: Repeat",
    "Weight: Roll",
    "Weight: Reverse",
    "Weight: Tape Stop",
    "Weight: Half-Time",
    "Weight: Drop",
    "Weight: Filter Sweep",
    "Weight: Gate",
    "Weight: Crush",
    "Weight: Echo",
    "Weight: Rearrange",
    "Preset",
    "Tempo (BPM)",
    "Weight: Tape Echo",
    "Weight: Ping-Pong",
    "Weight: Dub",
    "Weight: Spiral",
    "Weight: Backspin",
    "Weight: Scratch",
    "Weight: Jet",
    "Mode",
]


def _find_engine_kit():
    """Find an installed Studio engine kit (outside isolated test HOME if needed)."""
    candidates = []
    env_bin = os.environ.get("HYPNOMIX_ENGINE")
    if env_bin:
        p = Path(env_bin)
        if p.is_file() and p.parent.name == "bin":
            candidates.append(p.parent.parent)
    for base in (Path.home() / ".hypnomix" / "engine", Path("/Users") / os.environ.get("USER", "") / ".hypnomix" / "engine"):
        if base.is_dir():
            for child in sorted(base.iterdir(), reverse=True):
                if child.is_dir() and (child / "bin" / "hypnomix-engine").is_file():
                    candidates.append(child)
    for kit in candidates:
        if (kit / "bin" / "hypnomix-engine").is_file() and (
            (kit / "ADDON.json").is_file() or ((kit / "COPYING").is_file() and (kit / "SOURCE.txt").is_file())
        ):
            return kit
    return None


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _McpClient:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}/mcp"
        self._id = 0

    def rpc(self, method, params=None, timeout=60.0):
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            body["params"] = params
        req = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        if raw.startswith("event:") or "\ndata:" in raw or raw.startswith("data:"):
            lines = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")]
            msg = json.loads(lines[-1])
        else:
            msg = json.loads(raw)
        if msg.get("error"):
            raise RuntimeError(f"MCP error ({method}): {msg['error']}")
        return msg.get("result")

    def tool(self, name, arguments=None, timeout=90.0):
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        if res and res.get("isError"):
            raise RuntimeError(f"MCP tool error ({name}): {res}")
        content = (res or {}).get("content") or []
        joined = "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
        try:
            return json.loads(joined)
        except Exception:
            return joined


def _analyze_tone(wav_path):
    x, sr = sf.read(str(wav_path), always_2d=True)
    rms = float(np.sqrt(np.mean(x ** 2)) + 1e-12)
    mono = np.mean(x, axis=1)
    seg = mono[sr * 2:] if len(mono) > sr * 3 else mono
    mag = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    freqs = np.fft.rfftfreq(len(seg), 1.0 / sr)
    power = mag ** 2
    tot = float(np.sum(power) + 1e-20)
    low_ratio = float(np.sum(power[freqs < 250.0]) / tot)
    centroid = float(np.sum(freqs * mag) / (np.sum(mag) + 1e-20))
    return 20.0 * math.log10(rms), low_ratio, centroid


def _best_lag_corr(a, b, max_lag=4):
    best_c = -2.0
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            x, y = a[lag:], b[:len(a) - lag]
        else:
            x, y = a[:len(a) + lag], b[-lag:]
        if np.std(x) < 1e-6 or np.std(y) < 1e-6:
            continue
        c = float(np.corrcoef(x, y)[0, 1])
        if c > best_c:
            best_c = c
    return best_c


class TestStudioLuaDspStatic(unittest.TestCase):
    def test_both_lua_files_listed_and_use_host_tempo(self):
        self.assertIn("hypnomix_entrancer.lua", LUA_FILES)
        self.assertIn("hypnomix_turnaround.lua", LUA_FILES)
        for fname in LUA_FILES:
            src = (LUA_DSP_DIR / fname).read_text(encoding="utf-8")
            self.assertIn("time.tempo", src, f"{fname} must prefer exact time.tempo over tick-quantized dbeat")

    def test_parameter_tables_and_stock_registration(self):
        ent_path = LUA_DSP_DIR / "hypnomix_entrancer.lua"
        ent_meta = daw_plugins.lua_script(ent_path)
        self.assertIsNotNone(ent_meta)
        self.assertEqual(len(ENTRANCER_EXPECTED_PARAMS), 38)
        ent_names = [ent_meta["params"][str(i)]["name"] for i in range(len(ENTRANCER_EXPECTED_PARAMS))]
        self.assertEqual(ent_names, ENTRANCER_EXPECTED_PARAMS)
        self.assertEqual(ent_meta["params"]["34"]["name"], "Pump Drums Dry")
        self.assertEqual(ent_meta["params"]["34"]["def"], 0)
        self.assertEqual(ent_meta["params"]["35"]["name"], "Pump Auto Beat")
        self.assertEqual(ent_meta["params"]["35"]["def"], 0)
        raw_params = daw_plugins._lua_table(ent_path.read_text(encoding="utf-8"), "dsp_params")
        self.assertIsNotNone(raw_params)
        self.assertEqual(raw_params[34]["default"], 0)
        self.assertIs(raw_params[34]["toggled"], True)
        self.assertEqual(raw_params[35]["default"], 0)
        self.assertIs(raw_params[35]["toggled"], True)
        self.assertEqual(daw_plugins.describe({"name": "HypnoMix Entrancer", "type": "lua"}), ("hypnotic bus FX", "stock"))

        trn_meta = daw_plugins.lua_script(LUA_DSP_DIR / "hypnomix_turnaround.lua")
        self.assertIsNotNone(trn_meta)
        trn_names = [trn_meta["params"][str(i)]["name"] for i in range(len(TURNAROUND_EXPECTED_PARAMS))]
        self.assertEqual(trn_names, TURNAROUND_EXPECTED_PARAMS)
        self.assertEqual(len(trn_meta["presets"]), 16)
        self.assertEqual(daw_plugins.describe({"name": "HypnoMix Turnaround", "type": "lua"}), ("phrase-end fills", "stock"))


class TestStudioLuaDspEngine(unittest.TestCase):
    """Live headless verification using a fresh isolated scratch copy of the Studio engine kit."""

    @classmethod
    def setUpClass(cls):
        cls.src_kit = _find_engine_kit()
        if cls.src_kit is None:
            raise unittest.SkipTest("No installed Studio engine kit found for live Lua DSP verification")

        cls._td_obj = tempfile.TemporaryDirectory(prefix="hx-test-studio-lua-")
        cls.td = Path(cls._td_obj.name)
        cls.kit = cls.td / "engine" / cls.src_kit.name
        shutil.copytree(cls.src_kit, cls.kit, symlinks=True)

        # Strip scripts first so we prove sync_studio_scripts() performs the real installation
        for fname in LUA_FILES:
            p = cls.kit / "share" / "scripts" / fname
            if p.exists():
                p.unlink()
        synced = sync_studio_scripts(cls.kit)
        assert synced == cls.kit / "share" / "scripts"

        home = cls.td / "home"
        home.mkdir()
        cls.port = _free_port()
        env = dict(os.environ)
        env["HOME"] = str(home)
        env["HYPNOMIX_HOME"] = str(home / ".hypnomix")
        env["HYPNOMIX_APP_HOME"] = str(home / ".hypnomix-app")
        env["HYPNOMIX_DISKCARE"] = "off"

        cls.proc = subprocess.Popen(
            [
                str(cls.kit / "bin" / "hypnomix-engine"),
                "-b", "None (Dummy)",
                "--no-websockets",
                "-r", "48000",
                "-B", "256",
                "-p", str(cls.port),
                "--new",
                "--", str(cls.td / "sess"), "demo",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        ready = False
        deadline = time.time() + 30.0
        while time.time() < deadline:
            ln = cls.proc.stdout.readline()
            if not ln:
                break
            if "HYPNOMIX-ENGINE READY" in ln:
                ready = True
                break
            if "HYPNOMIX-ENGINE ERROR" in ln:
                cls.tearDownClass()
                raise RuntimeError(ln.strip())
        if not ready:
            cls.tearDownClass()
            raise RuntimeError("Isolated Studio engine did not become ready")

        cls.cli = _McpClient(cls.port)
        cls.cli.rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "test_studio_lua_dsp", "version": "1"},
        })

    @classmethod
    def tearDownClass(cls):
        proc = getattr(cls, "proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        td_obj = getattr(cls, "_td_obj", None)
        if td_obj is not None:
            td_obj.cleanup()

    def test_entrancer_discovery_params_and_washout_render(self):
        avail = self.cli.tool("plugin_list_available", {"search": "HypnoMix"})
        by_name = {p["name"]: p for p in avail.get("plugins") or []}
        self.assertIn("HypnoMix Entrancer", by_name)
        self.assertIn("HypnoMix Turnaround", by_name)
        ent = by_name["HypnoMix Entrancer"]
        self.assertEqual(ent["type"], "lua")

        # 4-bar 120 BPM broadband stereo tone (48 kHz = 384,000 samples)
        sr, bpm, bars = 48000, 120.0, 4
        n = int(round(bars * 4.0 * 60.0 / bpm * sr))
        t = np.arange(n, dtype=np.float64) / sr
        sig = (
            0.35 * np.sin(2 * np.pi * 80.0 * t)
            + 0.20 * np.sin(2 * np.pi * 220.0 * t)
            + 0.14 * np.sin(2 * np.pi * 330.0 * t)
            + 0.10 * np.sin(2 * np.pi * 440.0 * t)
            + 0.08 * np.sin(2 * np.pi * 880.0 * t)
            + 0.06 * np.sin(2 * np.pi * 1760.0 * t)
        )
        tone_wav = self.td / "tone.wav"
        sf.write(str(tone_wav), np.stack([sig, sig], axis=1) * 0.5, sr, subtype="PCM_24")

        tr = self.cli.tool("tracks_add", {
            "type": "audio", "count": 1, "name": "EntrancerVerify",
            "inputChannels": 2, "outputChannels": 2,
        })
        tid = tr["created"]["routes"][0]["id"]
        self.cli.tool("session_import_audio", {
            "paths": [str(tone_wav)], "mode": "to_track",
            "track_id": tid, "position_samples": 0,
        })
        added = self.cli.tool("plugin_add_by_plugin_id", {
            "id": tid, "pluginId": ent["pluginId"], "position": 0, "enabled": True,
        })
        pidx = added["pluginIndex"]
        desc = self.cli.tool("plugin_get_description", {"id": tid, "pluginIndex": pidx})
        labels = [p["label"] for p in desc["parameters"]]
        self.assertEqual(labels, ENTRANCER_EXPECTED_PARAMS)
        wash_idx = labels.index("Washout")
        self.assertEqual(wash_idx, 15)

        out0 = self.td / "wash0.wav"
        self.cli.tool("plugin_set_parameter_by_index_value", {
            "id": tid, "pluginIndex": pidx, "parameterIndex": wash_idx, "value": 0.0,
        })
        self.cli.tool("track_bounce", {
            "track_id": tid, "path": str(out0),
            "start_samples": 0, "end_samples": n, "bit_depth": 24, "wait_ms": 60000,
        })

        out1 = self.td / "wash1.wav"
        self.cli.tool("plugin_set_parameter_by_index_value", {
            "id": tid, "pluginIndex": pidx, "parameterIndex": wash_idx, "value": 1.0,
        })
        self.cli.tool("track_bounce", {
            "track_id": tid, "path": str(out1),
            "start_samples": 0, "end_samples": n, "bit_depth": 24, "wait_ms": 60000,
        })

        rms0, low0, cen0 = _analyze_tone(out0)
        rms1, low1, cen1 = _analyze_tone(out1)
        self.assertLess(rms1, rms0 - 4.0, f"Washout=1 should reduce RMS significantly ({rms0:.2f} -> {rms1:.2f} dBFS)")
        self.assertGreater(low0, 0.60)
        self.assertLess(low1, 0.10, f"Washout=1 should sweep away sub/low band ({low0:.3f} -> {low1:.3f})")
        self.assertGreater(cen1, cen0 + 500.0, f"Washout=1 should lift spectral centroid ({cen0:.1f} -> {cen1:.1f} Hz)")

    def test_turnaround_lua_matches_turnaround_fx_same_seed(self):
        avail = self.cli.tool("plugin_list_available", {"search": "HypnoMix Turnaround"})
        trn = next(p for p in avail["plugins"] if p["name"] == "HypnoMix Turnaround")
        self.assertEqual(trn["type"], "lua")

        sr, bpm, bars = 48000, 120.0, 4
        step_n = int(round((60.0 / bpm / 4.0) * sr))  # 6000 samples
        n = bars * 16 * step_n
        loop = np.zeros((n, 2), dtype=np.float64)
        for st in range(bars * 16):
            i0, i1 = st * step_n, (st + 1) * step_n
            t = np.arange(i1 - i0, dtype=np.float64) / sr
            freq = 220.0 + (st % 16) * 55.0
            tone = 0.45 * np.exp(-t * 18.0) * np.sin(2 * np.pi * freq * t)
            loop[i0:i1, 0] = tone
            loop[i0:i1, 1] = tone * 0.92
        loop_wav = self.td / "loop.wav"
        sf.write(str(loop_wav), loop, sr, subtype="PCM_24")

        tr = self.cli.tool("tracks_add", {
            "type": "audio", "count": 1, "name": "TurnaroundVerify",
            "inputChannels": 2, "outputChannels": 2,
        })
        tid = tr["created"]["routes"][0]["id"]
        self.cli.tool("session_import_audio", {
            "paths": [str(loop_wav)], "mode": "to_track",
            "track_id": tid, "position_samples": 0,
        })
        added = self.cli.tool("plugin_add_by_plugin_id", {
            "id": tid, "pluginId": trn["pluginId"], "position": 0, "enabled": True,
        })
        pidx = added["pluginIndex"]
        desc = self.cli.tool("plugin_get_description", {"id": tid, "pluginIndex": pidx})
        labels = [p["label"] for p in desc["parameters"]]
        self.assertEqual(labels, TURNAROUND_EXPECTED_PARAMS)
        pmap = {lbl: idx for idx, lbl in enumerate(labels)}

        for lbl, val in [
            ("Phrase", 4), ("Where", 8), ("Grow (2x / 4x)", 1), ("Chance", 1.0),
            ("Level", 2), ("Seed", 42), ("Evolve", 1), ("Offset", 0),
            ("Keep Lows (<150 Hz)", 0), ("Wet Mix", 1.0), ("Mode", 1),
        ]:
            self.cli.tool("plugin_set_parameter_by_index_value", {
                "id": tid, "pluginIndex": pidx, "parameterIndex": pmap[lbl], "value": float(val),
            })

        out_wav = self.td / "turnaround_lua.wav"
        self.cli.tool("track_bounce", {
            "track_id": tid, "path": str(out_wav),
            "start_samples": 0, "end_samples": n, "bit_depth": 24, "wait_ms": 60000,
        })
        lua_out, _ = sf.read(str(out_wav), always_2d=True)
        py_out = turnaround_fx.render(
            loop, sr, bpm=bpm, cycle=4, where=8, level=2, seed=42,
            chance=1.0, evolve=1, grow=True, keep_lows=False, mix=1.0, humanise_ms=0.0,
        )

        # Pre-fill region stays dry
        pre_corr = _best_lag_corr(lua_out[step_n:56 * step_n, 0], loop[step_n:56 * step_n, 0], max_lag=0)
        self.assertGreater(pre_corr, 0.9999)

        # Fill window (steps 56..63, seed=42 -> reverse 4 steps + rearrange +4 4 steps) matches turnaround_fx.py
        freqs = np.fft.rfftfreq(step_n, 1.0 / sr)
        for st in range(56, 64):
            s0, s1 = st * step_n, (st + 1) * step_n
            f_py = freqs[np.argmax(np.abs(np.fft.rfft(py_out[s0:s1, 0])))]
            f_lua = freqs[np.argmax(np.abs(np.fft.rfft(lua_out[s0:s1, 0])))]
            self.assertAlmostEqual(f_lua, f_py, delta=16.0, msg=f"step {st} dominant freq mismatch")
            corr = _best_lag_corr(lua_out[s0:s1, 0], py_out[s0:s1, 0], max_lag=4)
            self.assertGreater(corr, 0.99, f"step {st} waveform correlation too low: {corr:.4f}")


if __name__ == "__main__":
    unittest.main()
