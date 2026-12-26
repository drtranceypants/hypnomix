"""Tests for closed-loop render_and_measure, plugin auto-scan, audio-to-midi path
resolution, Chat Assistant tool, DAW/Server route wiring & token enforcement,
Studio HTML wiring, and Wiki documentation."""
import http.client
import json
import math
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

REPO = Path(__file__).resolve().parent.parent


def _write_pcm16_wav(path, audio, sr=48000):
    arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    nch = arr.shape[1]
    pcm = np.clip(np.round(arr * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())
    return Path(path)


def _sine(freq_hz, dur_s, sr=48000, amp=0.5):
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / float(sr)
    return amp * np.sin(2.0 * math.pi * freq_hz * t)


def _http_req(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    hdrs = {"Host": f"127.0.0.1:{port}"}
    if headers:
        hdrs.update(headers)
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
        hdrs["Content-Length"] = str(len(raw))
    elif method == "POST":
        raw = b"{}"
        hdrs.setdefault("Content-Type", "application/json")
        hdrs["Content-Length"] = str(len(raw))
    conn.request(method, path, body=raw, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    try:
        parsed = json.loads(data.decode("utf-8")) if data else None
    except ValueError:
        parsed = data
    return resp.status, parsed


class _FakeExportEngine:
    """Minimal mock engine supporting session_get_info and session_export_mix."""

    def __init__(self, audio, sr=48000, bpm=120.0, connected=True, async_polls=0):
        self._audio = np.asarray(audio, dtype=np.float64)
        self._sr = int(sr)
        self._bpm = float(bpm)
        self._connected = connected
        self._async_polls = int(async_polls)
        self.calls = []
        self.written_paths = []
        self._poll_count = 0

    def connected(self):
        return self._connected

    def tools(self):
        return [
            {
                "name": "session_get_info",
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "session_export_mix",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "bit_depth": {"type": "integer", "enum": [16, 24, 32]},
                        "start_samples": {"type": "integer"},
                        "end_samples": {"type": "integer"},
                    },
                },
            },
            {
                "name": "export_status",
                "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}},
            },
        ]

    def call(self, method, params=None, timeout=None):
        params = params or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        self.calls.append((name, dict(args)))
        if name == "session_get_info":
            return {
                "structuredContent": {
                    "sessionName": "TestSong",
                    "sampleRate": self._sr,
                    "tempoBpm": self._bpm,
                }
            }
        if name == "session_export_mix":
            out_path = Path(args["path"])
            self.written_paths.append(out_path)
            lo = int(args.get("start_samples") or 0)
            hi = int(args.get("end_samples") or len(self._audio))
            seg = self._audio[lo:hi]
            if len(seg) == 0:
                seg = self._audio
            _write_pcm16_wav(out_path, seg, sr=self._sr)
            if self._async_polls > 0:
                self._poll_count = 0
                return {"structuredContent": {"state": "running", "jobId": "job-1"}}
            return {"structuredContent": {"state": "done", "path": str(out_path)}}
        if name == "export_status":
            self._poll_count += 1
            if self._poll_count < self._async_polls:
                return {"structuredContent": {"state": "running", "progress": 0.5}}
            return {"structuredContent": {"state": "done", "progress": 1.0}}
        return {"isError": True, "content": [{"type": "text", "text": f"unknown tool {name}"}]}


class TestMeasureAudioArrayAndRender(unittest.TestCase):
    def test_calibrated_stereo_sine_metrics_and_32_band_spectrum(self):
        from hypnomix.app import daw_measure_render as DMR

        sr = 48000
        s = _sine(1000.0, 4.0, sr=sr, amp=0.5)  # -6.02 dBFS peak, -9.03 dBFS RMS
        stereo = np.column_stack([s, s])
        m = DMR.measure_audio_array(stereo, sr)

        self.assertAlmostEqual(m["integrated_lufs"], -6.055, delta=0.35)
        self.assertAlmostEqual(m["short_term_max_lufs"], -6.055, delta=0.35)
        self.assertAlmostEqual(m["momentary_max_lufs"], -6.055, delta=0.35)
        self.assertAlmostEqual(m["true_peak_dbtp"], -6.02, delta=0.25)
        self.assertAlmostEqual(m["sample_peak_dbfs"], -6.02, delta=0.1)
        self.assertAlmostEqual(m["rms_dbfs"], -9.03, delta=0.1)
        self.assertAlmostEqual(m["crest_factor_db"], 3.01, delta=0.2)
        self.assertAlmostEqual(m["stereo_correlation"], 1.0, delta=0.01)
        self.assertLess(m["dc_offset_dbfs"], -80.0)
        self.assertAlmostEqual(m["duration_sec"], 4.0, delta=0.01)
        self.assertEqual(m["sample_rate"], sr)
        self.assertEqual(m["channels"], 2)

        bands = m["spectral_balance"]
        self.assertEqual(len(bands), 32)
        self.assertAlmostEqual(bands[0]["low_hz"], 20.0, delta=0.5)
        self.assertAlmostEqual(bands[-1]["high_hz"], 20000.0, delta=1.0)
        for i in range(1, len(bands)):
            self.assertGreater(bands[i]["center_hz"], bands[i - 1]["center_hz"])
        # 1 kHz band must dominate distant bands
        peak_band = max(bands, key=lambda b: b["db"])
        self.assertLessEqual(peak_band["low_hz"], 1000.0)
        self.assertGreaterEqual(peak_band["high_hz"], 1000.0)
        self.assertGreater(peak_band["db"], -12.0)
        self.assertLess(bands[0]["db"], peak_band["db"] - 40.0)
        self.assertLess(bands[-1]["db"], peak_band["db"] - 40.0)

    def test_out_of_phase_correlation_and_dc_offset(self):
        from hypnomix.app import daw_measure_render as DMR

        sr = 48000
        s = _sine(1000.0, 1.5, sr=sr, amp=0.5)
        oop = np.column_stack([s, -s])
        m_oop = DMR.measure_audio_array(oop, sr)
        self.assertAlmostEqual(m_oop["stereo_correlation"], -1.0, delta=0.01)
        # Spectrum must still see 1 kHz energy even when L = -R
        peak_band = max(m_oop["spectral_balance"], key=lambda b: b["db"])
        self.assertGreater(peak_band["db"], -12.0)

        # DC offset of +0.1 = -20.0 dBFS
        dc_sig = np.column_stack([s * 0.2 + 0.1, s * 0.2 + 0.1])
        m_dc = DMR.measure_audio_array(dc_sig, sr)
        self.assertAlmostEqual(m_dc["dc_offset_dbfs"], -20.0, delta=0.25)

    def test_render_and_measure_wav_file_and_engine_bounce_cleanup(self):
        from hypnomix.app import daw_measure_render as DMR

        sr = 48000
        s = _sine(440.0, 2.0, sr=sr, amp=0.25)
        stereo = np.column_stack([s, s])

        with tempfile.TemporaryDirectory() as td:
            wav = _write_pcm16_wav(Path(td) / "mix.wav", stereo, sr=sr)
            code, res = DMR.render_and_measure({"wav_path": str(wav), "start_sec": 0.25, "end_sec": 1.25})
            self.assertEqual(code, 200, res)
            self.assertTrue(res["ok"])
            self.assertEqual(res["source"], "wav_file")
            self.assertAlmostEqual(res["metrics"]["duration_sec"], 1.0, delta=0.02)
            self.assertEqual(len(res["metrics"]["spectral_balance"]), 32)

        eng = _FakeExportEngine(stereo, sr=sr, bpm=120.0, async_polls=2)
        code2, res2 = DMR.render_and_measure({"start_sec": 0.0, "end_sec": 1.5}, engine=eng)
        self.assertEqual(code2, 200, res2)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["source"], "engine_bounce")
        self.assertAlmostEqual(res2["metrics"]["duration_sec"], 1.5, delta=0.02)
        self.assertEqual(len(eng.written_paths), 1)
        # Temporary scratch bounce must be cleaned up in finally:
        self.assertFalse(eng.written_paths[0].exists())

    def test_bars_of_a_song_whose_tempo_and_meter_change_are_its_own_bars(self):
        """Bars 3 to 5 used to be counted at the tempo of the playhead, so another part of the song was measured."""
        from hypnomix.app import daw_measure_render as DMR

        class _Mapped(_FakeExportEngine):
            def call(self, method, params=None, timeout=None):
                if (params or {}).get("name") == "tempo_get_map":        # 120 BPM in 4/4, then 60 BPM in 3/4 from bar 3
                    return {"structuredContent": {
                        "tempos": [{"quarters": 0, "time": 0, "bpm": 120.0}, {"quarters": 8, "time": 4.0, "bpm": 60.0}],
                        "meters": [{"bbt": {"bar": 1}, "divisionsPerBar": 4, "noteValue": 4},
                                   {"bbt": {"bar": 3}, "divisionsPerBar": 3, "noteValue": 4}]}}
                return super().call(method, params, timeout)

        eng = _Mapped(_sine(220.0, 12.0), sr=48000, bpm=120.0)
        code, res = DMR.render_and_measure({"start_bar": 3, "end_bar": 5}, engine=eng)
        self.assertEqual(code, 200, res)
        self.assertEqual(res["range"]["start_sec"], 4.0)
        self.assertAlmostEqual(res["range"]["end_sec"], 10.0, delta=0.02)
        code, res = DMR.render_and_measure({"start_bar": 3, "end_bar": 5, "bpm": 120, "beats_per_bar": 4}, engine=eng)
        self.assertAlmostEqual(res["range"]["end_sec"], 8.0, delta=0.02)      # a tempo said by the caller still counts

    def test_render_and_measure_invalid_bounds_and_missing_source_return_400(self):
        from hypnomix.app import daw_measure_render as DMR

        bad_bodies = [
            {"start_sec": -1.0},
            {"start_sec": 5.0, "end_sec": 2.0},
            {"start_sec": 2.0, "end_sec": 2.0},
            {"start_sec": float("nan")},
            {"end_sec": float("inf")},
            {"start_sec": float("-inf")},
            {"start_sec": "not-a-number"},
            {"start_sec": True},
            {"duration_sec": 0.0},
            {"duration_sec": -5.0},
            {"duration_sec": float("inf")},
            {"start_bar": 0},
            {"start_bar": 5, "end_bar": 3},
            {"end_bar": float("nan")},
            {"duration_sec": 9999.0},
        ]
        for body in bad_bodies:
            code, res = DMR.render_and_measure(body, engine=None)
            self.assertEqual(code, 400, (body, code, res))
            self.assertFalse(res.get("ok", True))
            self.assertIn("error", res)

        # Neither wav_path nor connected engine -> clean 400
        code_no_src, res_no_src = DMR.render_and_measure({}, engine=None)
        self.assertEqual(code_no_src, 400)
        self.assertIn("error", res_no_src)

        disconn = _FakeExportEngine(np.zeros((4800, 2)), connected=False)
        code_disc, res_disc = DMR.render_and_measure({}, engine=disconn)
        self.assertEqual(code_disc, 400)
        self.assertIn("error", res_disc)


class TestChatRenderAndMeasureTool(unittest.TestCase):
    def test_tool_registered_and_executes_read_only_without_approval(self):
        from hypnomix.app import chat as CH

        names = [t["name"] for t in CH.TOOLS]
        self.assertIn("daw_render_and_measure", names)

        atools = CH.anthropic_tools()
        entry = next(t for t in atools if t["name"] == "daw_render_and_measure")
        self.assertTrue(entry["strict"])
        self.assertLessEqual(len(entry["description"]), 215)
        for p in entry["input_schema"]["properties"].values():
            self.assertLessEqual(len(p["description"]), 115)

        sr = 48000
        s = _sine(1000.0, 1.5, sr=sr, amp=0.5)
        with tempfile.TemporaryDirectory() as td:
            wav = _write_pcm16_wav(Path(td) / "check.wav", np.column_stack([s, s]), sr=sr)
            with mock.patch.object(CH, "ask_ok", side_effect=AssertionError("must be read-only")):
                out = CH.tool("daw_render_and_measure", {"start_sec": 0, "end_sec": 0, "wav_path": str(wav)})
        self.assertIn("integrated_lufs", out)
        # Unwrap <file-data> fence
        inner = out.split("\n", 1)[1].rsplit("\n", 1)[0]
        payload = json.loads(inner)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["source"], "wav_file")
        self.assertEqual(len(payload["metrics"]["spectral_balance"]), 32)

        # Invalid bounds return error text without raising
        err_out = CH.tool("daw_render_and_measure", {"start_sec": 10, "end_sec": 2, "wav_path": ""})
        self.assertTrue(err_out.startswith("error:"))


class TestPluginAutoScanAndAudioToMidiResolution(unittest.TestCase):
    def test_plugin_search_dirs_macos_and_windows(self):
        from hypnomix.app import daw as DW

        mac_dirs = [p.as_posix() for p in DW.plugin_search_dirs("darwin")]
        self.assertIn("/Library/Audio/Plug-Ins/Components", mac_dirs)
        self.assertIn("/Library/Audio/Plug-Ins/VST3", mac_dirs)
        self.assertIn("/Library/Audio/Plug-Ins/CLAP", mac_dirs)
        self.assertTrue(any(p.endswith("/Library/Audio/Plug-Ins/Components") and p != "/Library/Audio/Plug-Ins/Components" for p in mac_dirs))

        with mock.patch.dict(os.environ, {"CommonProgramFiles": "C:\\Program Files\\Common Files", "LOCALAPPDATA": "C:\\Users\\tester\\AppData\\Local"}):
            win_dirs = [str(p) for p in DW.plugin_search_dirs("win32")]
        self.assertTrue(any("VST3" in p and "Common Files" in p for p in win_dirs))
        self.assertTrue(any("VST3" in p and "AppData" in p for p in win_dirs))

    def test_ensure_macos_au_scanned_detects_new_bundles_even_with_nonempty_au_cache(self):
        from hypnomix.app import daw as DW

        with tempfile.TemporaryDirectory() as td:
            hm = Path(td) / "hm"
            plug_dir = Path(td) / "VST3"
            hm.mkdir()
            plug_dir.mkdir()
            b1 = plug_dir / "ExistingSynth.vst3"
            b1.mkdir()
            old_ts = time.time() - 3600.0
            os.utime(b1, (old_ts, old_ts))

            with mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(hm)}):
                # Record baseline scan after b1
                DW._record_plugin_scan_state({str(b1): old_ts}, scan_ts=old_ts + 10.0)

                # Drop a brand-new plugin bundle after baseline
                b2 = plug_dir / "FreshEffect.vst3"
                b2.mkdir()
                new_ts = time.time()
                os.utime(b2, (new_ts, new_ts))

                eng = DW.Engine(binary="/nonexistent/engine")
                eng.state = "running"
                eng.mode = "engine"
                eng.port = 49998
                eng.dummy = False
                eng.backend = "CoreAudio"

                calls = []
                eng.tools = lambda ttl=None: [{"name": "plugin_scan_status"}, {"name": "plugin_rescan"}]

                def fake_read(url, tool, args):
                    calls.append((tool, dict(args)))
                    if tool == "plugin_scan_status":
                        # AU cache is already non-empty!
                        return {"scanning": False, "scanners": {"au": True}, "counts": {"au": 12, "vst3": 5}}
                    return {"started": True}

                eng._read_tool = fake_read
                with mock.patch.object(DW, "plugin_search_dirs", return_value=[plug_dir]), \
                     mock.patch.object(sys, "platform", "darwin"):
                    started = eng._ensure_macos_au_scanned()
                self.assertTrue(started)
                self.assertIn(("plugin_rescan", {"force": False}), calls)

                # Subsequent check-new with no new plugins does not rescan
                calls.clear()
                with mock.patch.object(DW, "plugin_search_dirs", return_value=[plug_dir]):
                    code1, r1 = DW.check_new_plugins_post({}, engine=eng)
                self.assertEqual(code1, 200)
                self.assertTrue(r1["ok"])
                self.assertEqual(r1["new_plugins"], [])
                self.assertFalse(r1["rescan_started"])

                # Updating mtime of b2 triggers check-new rescan
                b2_updated = new_ts + 5.0
                os.utime(b2, (b2_updated, b2_updated))
                with mock.patch.object(DW, "plugin_search_dirs", return_value=[plug_dir]):
                    code2, r2 = DW.check_new_plugins_post({}, engine=eng)
                self.assertEqual(code2, 200)
                self.assertTrue(r2["ok"])
                self.assertEqual(len(r2["new_plugins"]), 1)
                self.assertEqual(r2["new_plugins"][0]["name"], "FreshEffect.vst3")
                self.assertTrue(r2["rescan_started"])
                self.assertIn(("plugin_rescan", {"force": False}), calls)

    def test_audio_to_midi_post_resolves_session_basenames_and_rejects_traversal(self):
        from hypnomix.app import daw as DW

        sr = 22050
        sig = _sine(440.0, 0.5, sr=sr, amp=0.5)
        with tempfile.TemporaryDirectory() as td:
            sess = Path(td) / "MySong"
            af_dir = sess / "interchange" / "MySong" / "audiofiles"
            audio_dir = sess / "audio"
            af_dir.mkdir(parents=True)
            audio_dir.mkdir(parents=True)
            sess_file = sess / "MySong.ardour"
            sess_file.write_text("<Session/>", encoding="utf-8")

            _write_pcm16_wav(af_dir / "lead_take.wav", sig, sr=sr)
            _write_pcm16_wav(audio_dir / "beat_loop.wav", sig, sr=sr)
            _write_pcm16_wav(sess / "root_clip.wav", sig, sr=sr)
            # File outside session dir that traversal must not reach
            _write_pcm16_wav(Path(td) / "outside.wav", sig, sr=sr)

            # Resolve via explicit session_dir (interchange/*/audiofiles, audio/, root)
            for fname in ("lead_take.wav", "beat_loop.wav", "root_clip.wav"):
                code, body = DW.audio_to_midi_post({
                    "action": "convert",
                    "mode": "melody",
                    "bpm": 120.0,
                    "path": fname,
                    "session_dir": str(sess),
                })
                self.assertEqual(code, 200, (fname, body))
                self.assertTrue(body["ok"])
                self.assertTrue(body["notes"])

            # Resolve via active ENGINE.session when session_dir is omitted
            with mock.patch.object(DW.ENGINE, "session", str(sess_file)):
                code_eng, body_eng = DW.audio_to_midi_post({
                    "action": "convert",
                    "mode": "melody",
                    "bpm": 120.0,
                    "path": "lead_take.wav",
                })
            self.assertEqual(code_eng, 200, body_eng)
            self.assertTrue(body_eng["ok"])

            # Reject .. traversal cleanly with 400
            for bad in ("../outside.wav", "audio/../../outside.wav", "..\\outside.wav"):
                code_bad, body_bad = DW.audio_to_midi_post({
                    "action": "convert",
                    "mode": "melody",
                    "path": bad,
                    "session_dir": str(sess),
                })
                self.assertEqual(code_bad, 400, (bad, body_bad))
                self.assertIn("error", body_bad)

    def test_engine_stop_and_shutdown_call_daw_hypnojam_shutdown_safely(self):
        import hypnomix.app as app_pkg
        from hypnomix.app import daw as DW

        called = []
        fake_hj = types.ModuleType("hypnomix.app.daw_hypnojam")
        fake_hj.shutdown = lambda: called.append("shutdown")
        eng = DW.Engine(binary="/nonexistent/engine")
        with mock.patch.dict(sys.modules, {"hypnomix.app.daw_hypnojam": fake_hj}), \
                mock.patch.object(app_pkg, "daw_hypnojam", fake_hj, create=True):
            eng.stop()
            eng.shutdown()
        self.assertEqual(len(called), 2)

        # Even if daw_hypnojam.shutdown raises, stop/shutdown never propagate
        fake_hj.shutdown = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
        with mock.patch.dict(sys.modules, {"hypnomix.app.daw_hypnojam": fake_hj}), \
                mock.patch.object(app_pkg, "daw_hypnojam", fake_hj, create=True):
            eng.stop()
            eng.shutdown()


class TestLiveServerRoutesAndTokenEnforcement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls._env = mock.patch.dict(os.environ, {
            "HYPNOMIX_APP_HOME": cls._td.name,
            "HYPNOMIX_HOME": cls._td.name,
        })
        cls._env.start()
        from hypnomix.app import server as S
        from hypnomix.core.serve import LocalServer

        cls.S = S
        cls.srv = LocalServer(("127.0.0.1", 0), S.make_handler(0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls._env.stop()
        cls._td.cleanup()

    def test_post_endpoints_require_token_and_local_origin(self):
        tok_hdr = {"X-Hypnomix": self.S.TOKEN}
        new_post_paths = (
            "/api/daw/render-and-measure",
            "/api/daw/plugins/check-new",
            "/api/daw/separate-stems",
            "/api/daw/hypnojam/start",
        )
        for path in new_post_paths:
            # Missing token -> 403
            code, data = _http_req(self.port, "POST", path, {})
            self.assertEqual(code, 403, (path, data))
            # Foreign origin even WITH token -> 403
            code_o, data_o = _http_req(
                self.port, "POST", path, {},
                headers={**tok_hdr, "Origin": "https://evil.example"},
            )
            self.assertEqual(code_o, 403, (path, data_o))

    def test_get_endpoints_enforce_token_when_ask_code_enabled_and_dispatch(self):
        import hypnomix.app as app_pkg
        from hypnomix.app import access as AC

        fake_hj = types.ModuleType("hypnomix.app.daw_hypnojam")
        fake_hj.handle_get = lambda path, q, engine=None: (200, {"ok": True, "route": path, "q": q})
        fake_hj.handle_post = lambda path, body, engine=None: (200, {"ok": True, "route": path, "has_engine": engine is not None})

        fake_stems = types.ModuleType("hypnomix.app.daw_stems")
        fake_stems.handle_get = lambda path, q: (200, {"ok": True, "route": path, "available": True})
        fake_stems.handle_post = lambda path, body, engine=None: (200, {"ok": True, "route": path, "has_engine": engine is not None})

        tok_hdr = {"X-Hypnomix": self.S.TOKEN}
        with mock.patch.dict(sys.modules, {
            "hypnomix.app.daw_hypnojam": fake_hj,
            "hypnomix.app.daw_stems": fake_stems,
        }), mock.patch.object(app_pkg, "daw_hypnojam", fake_hj, create=True), \
                mock.patch.object(app_pkg, "daw_stems", fake_stems, create=True):
            with mock.patch.object(AC, "ask_code_enabled", return_value=True):
                for gp in ("/api/daw/hypnojam/status", "/api/daw/separate-stems/status"):
                    c403, _ = _http_req(self.port, "GET", gp)
                    self.assertEqual(c403, 403, gp)
                    c200, payload = _http_req(self.port, "GET", gp, headers=tok_hdr)
                    self.assertEqual(c200, 200, (gp, payload))
                    self.assertTrue(payload["ok"])
                    self.assertEqual(payload["route"], gp)

            for pp in ("/api/daw/hypnojam/start", "/api/daw/separate-stems"):
                c200, payload = _http_req(self.port, "POST", pp, {"test": 1}, headers=tok_hdr)
                self.assertEqual(c200, 200, (pp, payload))
                self.assertTrue(payload["ok"])
                self.assertTrue(payload["has_engine"])

    def test_authorized_render_and_measure_and_plugins_check_new_over_http(self):
        from hypnomix.app import daw as DW

        tok_hdr = {"X-Hypnomix": self.S.TOKEN}
        sr = 48000
        s = _sine(1000.0, 1.0, sr=sr, amp=0.5)
        with tempfile.TemporaryDirectory() as td:
            wav = _write_pcm16_wav(Path(td) / "http_mix.wav", np.column_stack([s, s]), sr=sr)
            code, data = _http_req(
                self.port, "POST", "/api/daw/render-and-measure",
                {"wav_path": str(wav)}, headers=tok_hdr,
            )
            self.assertEqual(code, 200, data)
            self.assertTrue(data["ok"])
            self.assertEqual(data["source"], "wav_file")
            self.assertEqual(len(data["metrics"]["spectral_balance"]), 32)

            code_bad, data_bad = _http_req(
                self.port, "POST", "/api/daw/render-and-measure",
                {"start_sec": 10, "end_sec": 5}, headers=tok_hdr,
            )
            self.assertEqual(code_bad, 400, data_bad)

            empty_plug = Path(td) / "empty_plugs"
            empty_plug.mkdir()
            with mock.patch.object(DW, "plugin_search_dirs", return_value=[empty_plug]):
                code_p, data_p = _http_req(
                    self.port, "POST", "/api/daw/plugins/check-new",
                    {}, headers=tok_hdr,
                )
            self.assertEqual(code_p, 200, data_p)
            self.assertTrue(data_p["ok"])
            self.assertIsInstance(data_p["new_plugins"], list)
            self.assertIsInstance(data_p["rescan_started"], bool)


class TestStudioHtmlAndWikiWiring(unittest.TestCase):
    def test_index_html_loads_hypnojam_and_stem_separate_and_create_menu_item(self):
        html = (REPO / "hypnomix" / "app" / "daw" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<link rel="stylesheet" href="css/hypnojam.css">', html)
        self.assertIn('<script src="js/hypnojam.js"></script>', html)
        self.assertIn('<script src="js/stem_separate.js"></script>', html)
        # Dependency order: after store.js, util.js, live.js, slice_midi.js
        for dep in ("js/util.js", "js/store.js", "js/live.js", "js/slice_midi.js"):
            self.assertLess(html.index(dep), html.index("js/hypnojam.js"))
            self.assertLess(html.index(dep), html.index("js/stem_separate.js"))
        self.assertLess(html.index("js/hypnojam.js"), html.index("js/app.js"))
        self.assertLess(html.index("js/stem_separate.js"), html.index("js/app.js"))
        # Button inside Create menu
        create_start = html.index('id="createPop"')
        create_end = html.index('id="viewMenuWrap"')
        create_menu = html[create_start:create_end]
        self.assertIn('id="btnCreateHypnoJam"', create_menu)
        self.assertIn("AI Jam Track (HypnoJam)", create_menu)

    def test_wiki_18_daw_documents_new_studio_capabilities(self):
        wiki_html = (REPO / "hypnomix" / "app" / "wiki" / "articles" / "18-daw.html").read_text(encoding="utf-8")
        for phrase in (
            "HypnoJam",
            "Stem Separation",
            "Basic Pitch",
            "MIDI Track Freeze",
            "MPE Move",
            "Auto-Scan",
            "render_and_measure",
        ):
            self.assertIn(phrase, wiki_html, f"18-daw.html missing documentation for {phrase}")


if __name__ == "__main__":
    unittest.main()
