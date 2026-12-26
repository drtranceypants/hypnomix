"""Swarm 133 Wave 2 regression tests for backend DAW hardening (daw.py, daw_generate.py,
daw_remix.py, daw_vst_render.py, daw_ai_audio.py, and macapp/Hypnomix.swift).
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from pathlib import Path
from unittest import mock

from tests import _isolate  # noqa: F401

from hypnomix.app import daw as DW
from hypnomix.app import daw_ai_audio as DAA
from hypnomix.app import daw_generate as DG
from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_vst_render as DVR
from hypnomix.session import entrancer_fx

REPO = Path(__file__).resolve().parents[1]
_HOST_PATH_CLS = type(REPO)


def _write_silent_wav(path: Path, frames: int = 480) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        wf.writeframes(b"\x00\x00\x00\x00" * frames)


class TestExportPrepareAndFinalizeHardening(unittest.TestCase):
    def test_export_prepare_rejects_overlong_bounce_wav_and_utf8_names(self):
        with tempfile.TemporaryDirectory() as td:
            # 250-char ASCII name produces a 255-char .flac final_path, but a 269-char .bounce.wav temp path
            with self.assertRaises(ValueError):
                DW.export_prepare_handle({"folder": td, "name": "a" * 250, "format": "flac"})

            # 252-char ASCII name + ".wav" = 256 chars (> 255)
            with self.assertRaises(ValueError):
                DW.export_prepare_handle({"folder": td, "name": "b" * 252, "format": "wav"})

            # 90 four-byte UTF-8 characters = 90 chars (< 255), but 360 UTF-8 bytes (> 255)
            with self.assertRaises(ValueError):
                DW.export_prepare_handle({"folder": td, "name": "\U0001F3B5" * 90, "format": "wav"})

            # Normal name succeeds cleanly
            code, res = DW.export_prepare_handle({"folder": td, "name": "Club Mix", "format": "flac"})
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertLessEqual(len(Path(res["wav_path"]).name.encode("utf-8")), 255)
            self.assertLessEqual(len(Path(res["final_path"]).name.encode("utf-8")), 255)

    def test_export_finalize_rejects_non_string_types_and_bad_bit_depth(self):
        with tempfile.TemporaryDirectory() as td:
            bad_payloads = [
                {"wav_path": 123, "final_path": str(Path(td) / "out.flac"), "format": "flac"},
                {"wav_path": ["bad"], "final_path": str(Path(td) / "out.flac"), "format": "flac"},
                {"wav_path": str(Path(td) / ".x.abc123.bounce.wav"), "final_path": 456, "format": "flac"},
                {"wav_path": str(Path(td) / ".x.abc123.bounce.wav"), "final_path": str(Path(td) / "out.flac"), "format": 99},
                {"wav_path": 123, "final_path": str(Path(td) / "out.wav"), "format": "wav"},
                {"wav_path": str(Path(td) / "a.wav"), "final_path": ["bad"], "format": "wav"},
                {"wav_path": str(Path(td) / ".x.abc123.bounce.wav"), "final_path": str(Path(td) / "out.flac"), "format": "flac", "bit_depth": "twentyfour"},
                {"wav_path": str(Path(td) / ".x.abc123.bounce.wav"), "final_path": str(Path(td) / "out.flac"), "format": "flac", "bit_depth": float("inf")},
                {"wav_path": str(Path(td) / ".x.abc123.bounce.wav"), "final_path": str(Path(td) / "out.flac"), "format": "flac", "bit_depth": True},
                {"wav_path": str(Path(td) / ".x.abc123.bounce.wav"), "final_path": str(Path(td) / "out.flac"), "format": "flac", "bit_depth": [24]},
            ]
            for payload in bad_payloads:
                with self.subTest(payload=payload):
                    with self.assertRaises(ValueError):
                        DW.export_finalize_handle(payload)

    def test_export_finalize_enforces_bounce_wav_and_same_directory_boundary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dir_a = root / "a"
            dir_b = root / "b"
            dir_a.mkdir()
            dir_b.mkdir()

            # 1. Arbitrary unrelated .wav file (not a .bounce.wav temp file) must be refused
            unrelated = dir_a / "important_master.wav"
            _write_silent_wav(unrelated)
            with self.assertRaises(ValueError):
                DW.export_finalize_handle({
                    "wav_path": str(unrelated),
                    "final_path": str(dir_a / "important_master.flac"),
                    "format": "flac",
                })
            self.assertTrue(unrelated.exists())

            # 2. Non-hidden foo.bounce.wav (not created by export_prepare_handle) must be refused
            non_hidden = dir_a / "foo.bounce.wav"
            _write_silent_wav(non_hidden)
            with self.assertRaises(ValueError):
                DW.export_finalize_handle({
                    "wav_path": str(non_hidden),
                    "final_path": str(dir_a / "foo.flac"),
                    "format": "flac",
                })
            self.assertTrue(non_hidden.exists())

            # 3. Valid .bounce.wav in dir_a targeting final_path in dir_b must be refused
            bounce_a = dir_a / ".song.123456.bounce.wav"
            _write_silent_wav(bounce_a)
            with self.assertRaises(ValueError):
                DW.export_finalize_handle({
                    "wav_path": str(bounce_a),
                    "final_path": str(dir_b / "song.flac"),
                    "format": "flac",
                })
            self.assertTrue(bounce_a.exists())

            # 4. Valid .bounce.wav targeting non-matching extension must be refused
            with self.assertRaises(ValueError):
                DW.export_finalize_handle({
                    "wav_path": str(bounce_a),
                    "final_path": str(dir_a / "overwrite.txt"),
                    "format": "flac",
                })
            self.assertTrue(bounce_a.exists())

    def test_export_finalize_missing_bounce_wav_returns_404_json_not_500(self):
        from hypnomix.app import server as SV
        from hypnomix.core.serve import LocalServer

        with tempfile.TemporaryDirectory() as td:
            missing_wav = Path(td) / ".missing.abcdef.bounce.wav"
            final_flac = Path(td) / "missing.flac"

            code, body = DW.export_finalize_handle({
                "wav_path": str(missing_wav),
                "final_path": str(final_flac),
                "format": "flac",
            })
            self.assertEqual(code, 404)
            self.assertIn("error", body)

            # Verify through the real HTTP server that it sends HTTP 404 JSON (not 500)
            srv = LocalServer(("127.0.0.1", 0), SV.make_handler(0))
            port = srv.server_address[1]
            srv.RequestHandlerClass = SV.make_handler(port)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/daw/export-finalize",
                    data=json.dumps({
                        "wav_path": str(missing_wav),
                        "final_path": str(final_flac),
                        "format": "flac",
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-Hypnomix": SV.TOKEN},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(cm.exception.code, 404)
                err_payload = json.loads(cm.exception.read().decode("utf-8"))
                self.assertIn("error", err_payload)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_export_finalize_and_stems_ffmpeg_pass_no_window_kwargs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Single-file finalize
            bounce = root / ".track.112233.bounce.wav"
            final = root / "track.flac"
            _write_silent_wav(bounce)

            # Stems finalize
            stems_dir = root / ".stems-aabbccdd"
            stems_dir.mkdir()
            stem_wav = stems_dir / "Bass.wav"
            _write_silent_wav(stem_wav)

            seen_kwargs = []

            def fake_run(cmd, **kwargs):
                seen_kwargs.append(kwargs)
                Path(cmd[-1]).write_bytes(b"fLaC")
                return mock.Mock(returncode=0, stdout="", stderr="")

            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                 mock.patch.object(DW, "_find_ffmpeg", return_value="C:/ffmpeg/ffmpeg.exe"), \
                 mock.patch.object(DW.subprocess, "run", side_effect=fake_run):
                code1, res1 = DW.export_finalize_handle({
                    "wav_path": str(bounce),
                    "final_path": str(final),
                    "format": "flac",
                    "bit_depth": 24,
                })
                code2, res2 = DW.export_finalize_handle({
                    "wav_paths": [str(stem_wav)],
                    "format": "flac",
                    "bit_depth": 24,
                })

            self.assertEqual(code1, 200)
            self.assertTrue(res1["ok"])
            self.assertEqual(code2, 200)
            self.assertTrue(res2["ok"])
            self.assertEqual(len(seen_kwargs), 2)
            for kw in seen_kwargs:
                self.assertEqual(kw.get("creationflags"), 0x08000000)


class TestDawWindowsPlatformHardening(unittest.TestCase):
    def test_engine_env_keeps_windows_plugin_discovery_vars_case_insensitively(self):
        required = {
            "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "SYSTEMDRIVE",
            "HOMEDRIVE", "HOMEPATH", "ALLUSERSPROFILE", "PUBLIC",
            "LOCALAPPDATA", "APPDATA",
        }
        self.assertTrue(required.issubset(DW.ENV_KEEP), f"Missing from ENV_KEEP: {sorted(required - DW.ENV_KEEP)}")

        fake_win_env = {
            "Path": r"C:\Windows\System32",
            "CommonProgramFiles": r"C:\Program Files\Common Files",
            "CommonProgramFiles(x86)": r"C:\Program Files (x86)\Common Files",
            "CommonProgramW6432": r"C:\Program Files\Common Files",
            "ProgramFiles": r"C:\Program Files",
            "ProgramFiles(x86)": r"C:\Program Files (x86)",
            "ProgramData": r"C:\ProgramData",
            "SystemDrive": "C:",
            "HomeDrive": "C:",
            "HomePath": r"\Users\alice",
            "AllUsersProfile": r"C:\ProgramData",
            "Public": r"C:\Users\Public",
            "LocalAppData": r"C:\Users\alice\AppData\Local",
            "AppData": r"C:\Users\alice\AppData\Roaming",
            "hypnomix_engine": r"C:\Tools\hypnomix-engine.exe",
            "OPENAI_API_KEY": "sk-secret-must-not-leak",
            "CustomAuthToken": "tok-secret-must-not-leak",
        }
        with mock.patch.object(DW.os, "name", "nt"), \
             mock.patch.dict(os.environ, fake_win_env, clear=True):
            env = DW.engine_env()

        env_upper = {k.upper() for k in env}
        for k in (
            "Path", "CommonProgramFiles", "CommonProgramFiles(x86)", "CommonProgramW6432",
            "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "SystemDrive",
            "HomeDrive", "HomePath", "AllUsersProfile", "Public",
            "LocalAppData", "AppData", "hypnomix_engine",
        ):
            self.assertIn(k.upper(), env_upper, f"Windows env key {k!r} was dropped by engine_env()")
        self.assertNotIn("OPENAI_API_KEY", env)
        self.assertNotIn("CustomAuthToken", env)

    def test_reveal_path_windows_joins_select_argument_for_spaces(self):
        with tempfile.TemporaryDirectory() as td:
            spaced = Path(td) / "My Mix Folder" / "Final Bounce.wav"
            spaced.parent.mkdir(parents=True)
            spaced.write_bytes(b"RIFF")
            captured = []

            def fake_popen(cmd, **kwargs):
                captured.append((cmd, kwargs))
                return mock.Mock()

            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(DW.os, "name", "nt"), \
                 mock.patch.object(DW, "Path", _HOST_PATH_CLS), \
                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                 mock.patch.object(DW.subprocess, "Popen", side_effect=fake_popen):
                res = DW.reveal_path(str(spaced))

            self.assertTrue(res["ok"])
            self.assertEqual(len(captured), 1)
            cmd, kw = captured[0]
            self.assertEqual(cmd, ["explorer", f"/select,{spaced}"])
            self.assertEqual(kw.get("creationflags"), 0x08000000)

    def test_reveal_on_mac_never_launches_a_bundle_folder(self):
        with tempfile.TemporaryDirectory() as td:
            app = Path(td) / "Some Tool.app"
            app.mkdir()
            plain = Path(td) / "My Song v2.1"                                  # a dot in a plain folder's name
            plain.mkdir()
            captured = []
            with mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(DW.subprocess, "Popen", side_effect=lambda cmd, **kw: captured.append(cmd) or mock.Mock()):
                DW.reveal_path(str(app))
                DW.reveal_path(str(plain))
            self.assertEqual(captured[0], ["open", "-R", str(app)])            # shown in Finder, not run
            self.assertEqual(captured[1], ["open", str(plain)])                # a plain folder still opens
            pkg = Path(td) / "Song.weird"                                      # an unknown package type: it has Contents
            (pkg / "Contents").mkdir(parents=True)
            with mock.patch.object(sys, "platform", "darwin"), \
                 mock.patch.object(DW.subprocess, "Popen", side_effect=lambda cmd, **kw: captured.append(cmd) or mock.Mock()):
                DW.reveal_path(str(pkg))
            self.assertEqual(captured[2], ["open", "-R", str(pkg)])

    def test_extra_args_windows_preserves_backslashes(self):
        raw_args = r'--config C:\Audio\Studio\cfg.ini -b "None (Dummy)"'
        with mock.patch.object(DW.os, "name", "nt"), \
             mock.patch.object(DW, "_conf", return_value={}), \
             mock.patch.dict(os.environ, {"HYPNOMIX_ENGINE_ARGS": raw_args}):
            got = DW.extra_args()
        self.assertIn(r"C:\Audio\Studio\cfg.ini", got)
        self.assertIn("-b", got)
        self.assertIn("None (Dummy)", got)

    def test_engine_signal_windows_attempts_ctrl_break_and_falls_back(self):
        # 1. Graceful signal uses CTRL_BREAK_EVENT when available and succeeds
        p_ok = mock.Mock()
        with mock.patch.object(DW.os, "name", "nt"), \
             mock.patch.object(DW.signal, "CTRL_BREAK_EVENT", 1, create=True):
            DW.Engine._signal(p_ok, signal.SIGTERM)
        p_ok.send_signal.assert_called_once_with(1)
        p_ok.terminate.assert_not_called()
        p_ok.kill.assert_not_called()

        # 2. Graceful signal falls back to terminate() if send_signal fails
        p_fb = mock.Mock()
        p_fb.send_signal.side_effect = OSError("not in console group")
        with mock.patch.object(DW.os, "name", "nt"), \
             mock.patch.object(DW.signal, "CTRL_BREAK_EVENT", 1, create=True):
            DW.Engine._signal(p_fb, signal.SIGTERM)
        p_fb.send_signal.assert_called_once_with(1)
        p_fb.terminate.assert_called_once_with()

        # 3. Graceful signal falls back to terminate() if CTRL_BREAK_EVENT is unavailable
        p_no_attr = mock.Mock()
        with mock.patch.object(DW.os, "name", "nt"), \
             mock.patch.object(DW.signal, "CTRL_BREAK_EVENT", None, create=True):
            DW.Engine._signal(p_no_attr, signal.SIGTERM)
        p_no_attr.send_signal.assert_not_called()
        p_no_attr.terminate.assert_called_once_with()

        # 4. SIGKILL always calls kill()
        p_kill = mock.Mock()
        with mock.patch.object(DW.os, "name", "nt"), \
             mock.patch.object(DW.signal, "CTRL_BREAK_EVENT", 1, create=True):
            DW.Engine._signal(p_kill, getattr(signal, "SIGKILL", 9))
        p_kill.kill.assert_called_once_with()
        p_kill.send_signal.assert_not_called()


class TestEntrancerValidationHardening(unittest.TestCase):
    def setUp(self):
        self._state = dict(DW._ENTRANCER_STATE)
        self._link = dict(DW._ENTRANCER_LINK)

    def tearDown(self):
        DW._ENTRANCER_STATE.clear()
        DW._ENTRANCER_STATE.update(self._state)
        DW._ENTRANCER_LINK.clear()
        DW._ENTRANCER_LINK.update(self._link)

    def test_entrancer_rejects_unknown_preset_delay_mode_delay_div_and_inf_sr(self):
        before = dict(DW._ENTRANCER_STATE)
        bad_bodies = [
            {"preset": "not_a_real_preset", "trance": 0.8},
            {"preset": "<script>alert(1)</script>"},
            {"preset": 123},
            {"delay_mode": "quantum_echo", "trance": 0.5},
            {"delay_mode": 42},
            {"delay_div": "7/13", "trance": 0.5},
            {"delay_div": ["1/8"]},
            {"bus": 123},
            {"samples": [0.0, 0.0], "sr": float("inf")},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    DW.entrancer_post(body)
                self.assertEqual(DW._ENTRANCER_STATE, before)

    def test_entrancer_accepts_valid_presets_delay_modes_and_divs(self):
        for preset in list(entrancer_fx.SECTION_PRESETS.keys()) + ["custom", "", "genre_dubstep", "acid_tunnel"]:
            with self.subTest(preset=preset):
                code, res = DW.entrancer_post({"preset": preset})
                self.assertEqual(code, 200)
                self.assertEqual(res["state"]["preset"], preset)

        for mode in list(entrancer_fx.DELAY_MODES) + ["slap"]:
            with self.subTest(delay_mode=mode):
                code, res = DW.entrancer_post({"delay_mode": mode})
                self.assertEqual(code, 200)
                self.assertEqual(res["state"]["delay_mode"], mode)

        # UI alias "slap" must also succeed during offline render
        code, res = DW.entrancer_post({"delay_mode": "slap", "delay_mix": 0.3, "samples": [[0.1, 0.1]] * 256, "sr": 22050})
        self.assertEqual(code, 200)
        self.assertIn("samples", res)

        for div in entrancer_fx.DELAY_DIVS:
            with self.subTest(delay_div=div):
                code, res = DW.entrancer_post({"delay_div": div})
                self.assertEqual(code, 200)
                self.assertEqual(res["state"]["delay_div"], div)


class TestGenerateAndRemixNumericAndWindowsHardening(unittest.TestCase):
    def test_daw_generate_rejects_nonfinite_and_bad_numeric_inputs(self):
        inf_val = float("inf")
        nan_val = float("nan")
        bad_bodies = [
            {"bars": inf_val},
            {"bars": -inf_val},
            {"bars": nan_val},
            {"bars": None},
            {"bars": "not-a-number"},
            {"bars": True},
            {"bpm": inf_val},
            {"bpm": nan_val},
            {"bpm": None},
            {"bpm": "fast"},
            {"energy": inf_val},
            {"energy": nan_val},
            {"energy": None},
            {"swing": inf_val},
            {"swing": nan_val},
            {"swing": None},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                with self.assertRaises(ValueError):
                    DG.generate(body)

        # Omitting optional numeric fields still succeeds cleanly
        ok = DG.generate({"mode": "part", "instrument": "bass"})
        self.assertTrue(ok["ok"])

    def test_daw_remix_rejects_nonfinite_and_bad_numeric_inputs(self):
        inf_val = float("inf")
        nan_val = float("nan")

        for bad in (
            {"bpm": inf_val},
            {"bpm": nan_val},
            {"bpm": None},
            {"bars": inf_val},
            {"bars": nan_val},
            {"bars": None},
            {"target_bpm": inf_val, "conform_tempo": True},
            {"target_bpm": nan_val, "conform_tempo": True},
            {"target_bpm": None, "conform_tempo": True},
            {"downbeat_offset_sec": inf_val},
            {"downbeat_offset_sec": nan_val},
            {"downbeat_offset_sec": None},
            {"bars": 16, "sections": [{"role": "intro", "start_bar": None, "end_bar": 4}]},
            {"bars": 16, "sections": [{"role": "intro", "start_bar": 0, "end_bar": inf_val}]},
            {"bars": 16, "sections": [{"role": "intro", "start_bar": 0, "end_bar": 4, "energy": nan_val}]},
        ):
            with self.subTest(fn="analyze_song", bad=bad):
                with self.assertRaises(ValueError):
                    DR.analyze_song(bad)

        for bad in (
            {"bars": inf_val},
            {"bpm": nan_val},
            {"preserve_amount": inf_val},
            {"preserve_amount": nan_val},
            {"preserve_amount": None},
            {"filter_sweep_intensity": inf_val},
            {"sidechain_pump": nan_val},
        ):
            with self.subTest(fn="build_remix", bad=bad):
                with self.assertRaises(ValueError):
                    DR.build_remix(bad)

        for bad_sr in (inf_val, -inf_val, nan_val, None, "bad", True):
            with self.subTest(fn="render_blended_stems", sr=bad_sr):
                with self.assertRaises(ValueError):
                    DR.render_blended_stems({"genre": "dubstep", "bars": 4, "sr": bad_sr})

    def test_render_blended_stems_rejects_empty_body_without_rendering(self):
        for empty in ({}, {"daw": "ardour"}, None):
            with self.subTest(body=empty):
                with mock.patch.object(DR, "build_remix", side_effect=AssertionError("must not build on empty body")):
                    with self.assertRaises(ValueError):
                        DR.render_blended_stems(empty)

    def test_scan_synth_palette_discovers_windows_vst3_directories(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cpf = root / "CommonFiles"
            lad = root / "LocalAppData"
            (cpf / "VST3" / "Vital.vst3").mkdir(parents=True)
            (lad / "Programs" / "Common" / "VST3" / "Surge XT.vst3").mkdir(parents=True)
            empty_apps = root / "Apps"
            empty_models = root / "Models"
            empty_apps.mkdir()
            empty_models.mkdir()

            with mock.patch.dict(os.environ, {"COMMONPROGRAMFILES": str(cpf), "LOCALAPPDATA": str(lad)}):
                pal = DR.scan_synth_palette(apps_dir=empty_apps, models_dir=empty_models)

            self.assertIn("Vital", pal["installed_synths"])
            self.assertIn("Surge XT", pal["installed_synths"])

    def test_daw_vst_render_discovers_windows_vst3_paths_including_bassrift(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cpf = root / "CommonFiles"
            lad = root / "LocalAppData"
            vital_p = cpf / "VST3" / "Vital.vst3"
            bassrift_p = cpf / "VST3" / "BassRift.vst3"
            obxd_p = lad / "Programs" / "Common" / "VST3" / "OB-Xd.vst3"
            for p in (vital_p, bassrift_p, obxd_p):
                p.mkdir(parents=True)

            win_paths = {str(vital_p), str(bassrift_p), str(obxd_p)}
            with mock.patch.dict(os.environ, {"COMMONPROGRAMFILES": str(cpf), "LOCALAPPDATA": str(lad)}), \
                 mock.patch.object(DVR.os.path, "exists", side_effect=lambda p: str(p) in win_paths):
                self.assertEqual(DVR.find_plugin_path("vital"), str(vital_p))
                self.assertEqual(DVR.find_plugin_path("bass_rift"), str(bassrift_p))
                self.assertEqual(DVR.find_plugin_path("ob_xd"), str(obxd_p))

            # Ensure bass_rift lookup in _render_vst_role_inprocess no longer hardcodes macOS-only path
            src = (REPO / "hypnomix" / "app" / "daw_vst_render.py").read_text(encoding="utf-8")
            self.assertNotIn('br_path = "/Library/Audio/Plug-Ins/VST3/BassRift.vst3"', src)

    def test_daw_vst_render_and_ai_audio_pass_no_window_kwargs(self):
        # 1. daw_vst_render.find_pedalboard_python
        vst_probe_kw = []
        with tempfile.TemporaryDirectory() as td:
            fake_py = Path(td) / "python.exe"
            fake_py.write_bytes(b"")

            def fake_run(cmd, **kw):
                vst_probe_kw.append(kw)
                return mock.Mock(returncode=0)

            real_import = __import__

            def no_pedalboard(name, *a, **kw):
                if name == "pedalboard":
                    raise ImportError("no pedalboard")
                return real_import(name, *a, **kw)

            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                 mock.patch.object(DVR, "_PEDALBOARD_PYTHONS", (str(fake_py),)), \
                 mock.patch("builtins.__import__", side_effect=no_pedalboard), \
                 mock.patch.object(DVR.subprocess, "run", side_effect=fake_run):
                found = DVR.find_pedalboard_python()
            self.assertEqual(found, str(fake_py))
            self.assertEqual(len(vst_probe_kw), 1)
            self.assertEqual(vst_probe_kw[0].get("creationflags"), 0x08000000)

        # 2. daw_vst_render._render_via_subprocess_worker
        vst_worker_kw = []
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)

            def fake_worker(cmd, **kw):
                vst_worker_kw.append(kw)
                (tdir / "vst_out.json").write_text("{}", encoding="utf-8")
                return mock.Mock(returncode=0)

            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                 mock.patch.object(DVR.subprocess, "run", side_effect=fake_worker):
                DVR._render_via_subprocess_worker("python.exe", {"tracks": [], "target_bpm": 140}, ["pad"], 4.0, 48000, tdir)
            self.assertEqual(len(vst_worker_kw), 1)
            self.assertEqual(vst_worker_kw[0].get("creationflags"), 0x08000000)

        # 3. daw_ai_audio._python_has_module
        ai_probe_kw = []
        with tempfile.TemporaryDirectory() as td:
            fake_py = Path(td) / "python_ml.exe"
            fake_py.write_bytes(b"")

            def fake_ai_probe(cmd, **kw):
                ai_probe_kw.append(kw)
                return mock.Mock(returncode=0)

            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                 mock.patch.object(DAA.subprocess, "run", side_effect=fake_ai_probe):
                self.assertTrue(DAA._python_has_module(str(fake_py), "transformers"))
            self.assertEqual(len(ai_probe_kw), 1)
            self.assertEqual(ai_probe_kw[0].get("creationflags"), 0x08000000)

        # 4. daw_ai_audio.render_local_ai_audio_stem
        ai_run_kw = []
        with tempfile.TemporaryDirectory() as td:
            def fake_ai_run(cmd, **kw):
                ai_run_kw.append(kw)
                raise RuntimeError("stopped after capturing kwargs")

            fake_status = {
                "ok": True,
                "experimental": True,
                "any_ready": True,
                "models_root": td,
                "models": [{"id": "musicgen_melody", "name": "MusicGen-Melody", "installed": True, "python": "python_ml.exe"}],
            }
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True), \
                 mock.patch.object(DAA, "get_local_ai_audio_status", return_value=fake_status), \
                 mock.patch.object(DAA.subprocess, "run", side_effect=fake_ai_run):
                DAA.render_local_ai_audio_stem({"genre": "dubstep", "target_bpm": 140, "bars": 4}, out_dir=td, licence_read=True)
            self.assertEqual(len(ai_run_kw), 1)
            self.assertEqual(ai_run_kw[0].get("creationflags"), 0x08000000)


class TestMusicGenLicenceComesFirst(unittest.TestCase):
    """MusicGen's weights may not be used commercially: the person reads that before anything is downloaded."""

    STATUS = {"ok": True, "experimental": True, "any_ready": True, "models_root": "x",
              "models": [{"id": "musicgen_melody", "name": "MusicGen-Melody", "installed": True, "python": "python_ml"}]}

    def _render(self, td, **kw):
        runs = []

        def fake_run(cmd, **_kw):
            runs.append(cmd)
            raise RuntimeError("stopped before running")

        with mock.patch.object(DAA, "get_local_ai_audio_status", return_value=self.STATUS), \
             mock.patch.object(DAA.subprocess, "run", side_effect=fake_run):
            return DAA.render_local_ai_audio_stem({"genre": "dubstep"}, out_dir=str(Path(td) / "out"), **kw), runs

    def test_nothing_runs_until_the_licence_was_read(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
            for kw in ({}, {"licence_read": False}, {"licence_read": "no"}):
                r, runs = self._render(td, **kw)
                self.assertEqual((r["ok"], r.get("needs_licence"), runs), (False, True, []))
                self.assertIn("may not be used commercially", r["message"])
                self.assertIn("CC-BY-NC-4.0", r["message"])
                self.assertFalse((Path(td) / "out").exists())

    def test_the_fetched_revision_is_pinned_and_named_in_the_notices(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-") as td:
            _r, runs = self._render(td, licence_read=True)
        code = runs[0][2]
        compile(code, "musicgen", "exec")
        self.assertEqual(code.count("from_pretrained("), 2)
        self.assertEqual(code.count(f"from_pretrained('facebook/musicgen-melody', revision='{DAA.MUSICGEN_REVISION}')"), 2)
        notices = (REPO / "THIRD_PARTY.md").read_text(encoding="utf-8")
        self.assertIn(DAA.MUSICGEN_REVISION, notices)
        self.assertIn("MusicGen-Melody**, the model: **CC-BY-NC-4.0, no commercial use**", notices)


class TestMacAppSwiftFallbackPath(unittest.TestCase):
    def test_swift_server_env_fallback_path_includes_sbin(self):
        swift = (REPO / "macapp" / "Hypnomix.swift").read_text(encoding="utf-8")
        self.assertIn('env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"', swift)
        self.assertNotIn('env["PATH"] ?? "/usr/bin:/bin")', swift)


class TestHttpBoundaryStatusCodes(unittest.TestCase):
    """End-to-end HTTP checks proving invalid payloads return clean 400/404 JSON, never 500."""

    def test_http_endpoints_return_400_or_404_never_500(self):
        from hypnomix.app import server as SV
        from hypnomix.core.serve import LocalServer

        with tempfile.TemporaryDirectory() as td:
            unrelated = Path(td) / "unrelated.wav"
            _write_silent_wav(unrelated)
            missing_bounce = Path(td) / ".missing.112233.bounce.wav"
            final_flac = Path(td) / "missing.flac"

            srv = LocalServer(("127.0.0.1", 0), SV.make_handler(0))
            port = srv.server_address[1]
            srv.RequestHandlerClass = SV.make_handler(port)
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                def post_raw(path: str, raw_json: str) -> tuple[int, dict]:
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}{path}",
                        data=raw_json.encode("utf-8"),
                        headers={"Content-Type": "application/json", "X-Hypnomix": SV.TOKEN},
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=5) as r:
                            return r.status, json.loads(r.read().decode("utf-8"))
                    except urllib.error.HTTPError as e:
                        return e.code, json.loads(e.read().decode("utf-8"))

                cases = [
                    ("/api/daw/export-prepare", json.dumps({"folder": td, "name": "a" * 250, "format": "flac"}), 400),
                    ("/api/daw/export-finalize", json.dumps({"wav_path": 123, "final_path": str(final_flac), "format": "flac"}), 400),
                    ("/api/daw/export-finalize", json.dumps({"wav_path": str(unrelated), "final_path": str(final_flac), "format": "flac"}), 400),
                    ("/api/daw/export-finalize", json.dumps({"wav_path": str(missing_bounce), "final_path": str(final_flac), "format": "flac"}), 404),
                    ("/api/daw/entrancer", json.dumps({"preset": "totally_invalid_preset"}), 400),
                    ("/api/daw/generate", '{"bars": 1e309, "daw": "ardour"}', 400),
                    ("/api/daw/remix/render_stems", '{"daw": "ardour"}', 400),
                    ("/api/daw/remix/render_stems", '{"genre": "dubstep", "bars": 4, "sr": 1e309, "daw": "ardour"}', 400),
                ]
                for path, raw_json, expected in cases:
                    with self.subTest(path=path, raw_json=raw_json[:80]):
                        code, payload = post_raw(path, raw_json)
                        self.assertEqual(code, expected, f"{path} returned {code}: {payload}")
                        self.assertIn("error", payload)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
