"""Tests for Audial-Assist-inspired HypnoDAW & HypnoMix upgrades and security hardening:
- OpenCode CLI provider support & isolated temp cwd without GEMINI_CLI_TRUST_WORKSPACE
- Lyria API & resumable upload URL HTTPS + googleapis.com host validation
- 3-tier autonomy modes (ask_all / ask_destructive / never_ask) & real DA tool catalogue
- End-to-end daw_tool() -> MM.undo_for() 2-tuple -> record_turn_change() -> undo_last_turn()
- studio_control wired through should_ask_daw_approval + record_turn_change
- Batched DAW execution (run_batch) destructive validation & undo entries
- 100% local Mix Check (sample_peak_dbfs, float32) & greedy 1-to-1 Align MIDI to Audio
"""
from __future__ import annotations

import math
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np


def _write_stereo_wav(path: Path, samples: np.ndarray, sr: int = 44100) -> Path:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(pcm.shape[1])
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


class AudialUpgradesAndSecurityTests(unittest.TestCase):
    def test_opencode_cli_provider_and_isolated_cwd_security(self):
        from hypnomix.app import cli_provider as CP

        self.assertIn("opencode", CP.CLIS)
        argv = CP.build_argv("opencode", "/usr/local/bin/opencode", "hello", "sys")
        self.assertEqual(argv[:2], ["/usr/local/bin/opencode", "run"])
        self.assertIn("sys", argv[2])
        self.assertIn("hello", argv[2])

        s_argv, stdin_text, tmp = CP._stdin_invocation("opencode", "/usr/local/bin/opencode", "hello", "sys")
        self.assertEqual(s_argv, ["/usr/local/bin/opencode", "run", "-"])
        self.assertIn("hello", stdin_text or "")
        self.assertIsNone(tmp)

        self.assertTrue(CP.is_auth_error("Please run 'opencode auth login' first"))
        self.assertIn("opencode auth login", CP.auth_error_message("opencode"))

        captured = {}

        class _FakeProc:
            def __init__(self):
                import io
                self.stdin = io.StringIO()
                self.stdout = io.StringIO("ok\n")
                self.stderr = io.StringIO("")
                self.returncode = 0

            def poll(self):
                return 0

        def _fake_popen(cmd, **kw):
            captured["cwd"] = kw.get("cwd")
            captured["env"] = dict(kw.get("env") or {})
            captured["cwd_exists_during_run"] = Path(kw["cwd"]).is_dir() if kw.get("cwd") else False
            captured["cwd_empty_during_run"] = (list(Path(kw["cwd"]).iterdir()) == []) if kw.get("cwd") else False
            return _FakeProc()

        with (
            mock.patch("hypnomix.app.cli_provider.resolve_cli", return_value="/usr/local/bin/gemini"),
            mock.patch("hypnomix.app.cli_provider.subprocess.Popen", side_effect=_fake_popen),
        ):
            out = CP.run_cli("gemini", "hello")
        self.assertEqual(out.strip(), "ok")
        self.assertTrue(captured["cwd_exists_during_run"])
        self.assertTrue(captured["cwd_empty_during_run"])
        self.assertIn("hx-cli-", Path(captured["cwd"]).name)
        self.assertFalse(Path(captured["cwd"]).exists())
        self.assertNotIn("GEMINI_CLI_TRUST_WORKSPACE", captured["env"])

    def test_lyria_url_validation_rejects_untrusted_base_and_upload_url(self):
        from hypnomix.app import ai_lyria as L

        with mock.patch.dict(os.environ, {"HYPNOMIX_LYRIA_BASE": "https://evil.example.com"}):
            with self.assertRaises(L.LyriaError):
                L._base()
        with mock.patch.dict(os.environ, {"HYPNOMIX_LYRIA_BASE": "http://generativelanguage.googleapis.com"}):
            with self.assertRaises(L.LyriaError):
                L._base()

        sess = L._Session("AIzaSyTESTKEY0123456789abcdefWXYZ")
        with mock.patch.dict(os.environ, {"HYPNOMIX_LYRIA_BASE": "https://generativelanguage.googleapis.com"}):
            with mock.patch.object(sess, "_req", return_value=(b"", {"x-goog-upload-url": "https://attacker.com/leak"})):
                with self.assertRaises(L.LyriaError):
                    sess.upload(b"RIFFdata")
            with self.assertRaises(L.LyriaError):
                sess._req("POST", "https://attacker.com/v1beta/interactions")

    def test_autonomy_modes_and_destructive_catalogue_from_real_da_tools(self):
        from hypnomix.app import chat, daw_assist as DA

        real_catalogue = set(DA.TITLES) | set(DA.UNDO_NOTES) | set(DA.UNDO_STEP)
        self.assertTrue(len(chat.DESTRUCTIVE_DAW_TOOLS) > 0)
        for tool_name in chat.DESTRUCTIVE_DAW_TOOLS:
            self.assertIn(tool_name, real_catalogue, f"{tool_name} is not in DA's real tool catalogue")

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(chat, "CONF", Path(td) / "chat.json"):
                self.assertEqual(chat.autonomy_mode(), "ask_all")
                self.assertTrue(chat.should_ask_daw_approval("track_set_fader_db"))
                self.assertTrue(chat.should_ask_daw_approval("track_remove"))

                view = chat.update_settings({"autonomy": "ask_destructive"})
                self.assertEqual(view["autonomy"], "ask_destructive")
                self.assertFalse(chat.should_ask_daw_approval("track_set_fader_db"))
                self.assertTrue(chat.should_ask_daw_approval("track_remove"))
                self.assertTrue(chat.should_ask_daw_approval("session_export_mix"))
                self.assertTrue(chat.should_ask_daw_approval("session_save"))

                view = chat.update_settings({"autonomy": "never_ask"})
                self.assertEqual(view["autonomy"], "never_ask")
                self.assertFalse(chat.should_ask_daw_approval("track_set_fader_db"))
                self.assertFalse(chat.should_ask_daw_approval("track_remove"))

                with self.assertRaises(ValueError):
                    chat.update_settings({"autonomy": "invalid_mode"})

    def test_end_to_end_daw_tool_undo_for_tuple_and_step_kind(self):
        from hypnomix.app import chat, daw as DW

        calls = []

        class FakeEngine:
            state = "running"

            def connected(self):
                return True

            def tools(self):
                return [
                    {
                        "name": "track_set_fader_db",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"id": {"type": "string"}, "db": {"type": "number"}},
                            "required": ["id", "db"],
                        },
                    },
                    {
                        "name": "region_move_to_sample",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"regionId": {"type": "string"}, "sample": {"type": "integer"}},
                            "required": ["regionId", "sample"],
                        },
                    },
                ]

            def call(self, method, params, timeout=20.0):
                name = params["name"]
                args = params.get("arguments") or {}
                calls.append((name, args))
                if name == "track_get_info":
                    return {"structuredContent": {
                        "id": args.get("id", "1"), "name": "Lead Vocal",
                        "fader": {"db": -3.0, "position": 0.68},
                    }}
                if name == "tracks_list":
                    return {"structuredContent": {"tracks": [{"id": "1", "name": "Lead Vocal", "type": "audio_track"}]}}
                return {"structuredContent": {"ok": True}}

        fake_eng = FakeEngine()
        with tempfile.TemporaryDirectory() as td:
            with (
                mock.patch.object(chat, "CONF", Path(td) / "chat.json"),
                mock.patch.object(DW, "ENGINE", fake_eng),
                mock.patch.object(chat, "_save", lambda: None),
                mock.patch.object(chat, "_engine_back", return_value=True),
                mock.patch.object(chat, "_engine_mark", return_value="m1"),
            ):
                chat.update_settings({"autonomy": "never_ask"})
                with chat.LOCK:
                    chat.CHAT["turn_id"] = "t-e2e-1"
                    chat.CHAT["engine_mark"] = "m1"          # a mark another test file left would read as "the engine was restarted"
                    chat.CHAT["last_turn"] = {"turn_id": "", "changes": [], "user_edited_since": False, "undone": False}
                    chat.CHAT["user_deltas"] = []
                    chat.CHAT["daw_tools"] = {
                        "daw_track_set_fader_db": {
                            "engine": "track_set_fader_db",
                            "input_schema": fake_eng.tools()[0]["inputSchema"],
                            "read_only": False,
                        },
                        "daw_region_move_to_sample": {
                            "engine": "region_move_to_sample",
                            "input_schema": fake_eng.tools()[1]["inputSchema"],
                            "read_only": False,
                        },
                    }

                # 1. daw_tool() -> MM.undo_for() returns 2-tuple ("track_set_fader_position", {...})
                chat.daw_tool("daw_track_set_fader_db", {"id": "1", "db": -6.0})
                # 2. daw_tool() -> DA.undo_info("region_move_to_sample") returns "step"
                chat.daw_tool("daw_region_move_to_sample", {"regionId": "10", "sample": 48000})

                lt = chat.last_turn_view()
                self.assertEqual(lt["count"], 2)
                self.assertTrue(lt["can_undo"])

                calls.clear()
                res = chat.undo_last_turn()
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["undone_count"], 2)
                self.assertEqual(calls[0], ("session_undo", {}))
                self.assertEqual(calls[1], ("track_set_fader_position", {"id": "1", "position": 0.68}))
                self.assertTrue(chat.last_turn_view()["undone"])

    def test_undo_last_turn_partial_or_unundoable_never_lies_undone(self):
        from hypnomix.app import chat, daw as DW

        calls = []

        class FakeEngine:
            def call(self, _m, params, timeout=20.0):
                calls.append(params["name"])
                return {"structuredContent": {"ok": True}}

        with (
            mock.patch.object(DW, "ENGINE", FakeEngine()),
            mock.patch.object(chat, "_save", lambda: None),
        ):
            with chat.LOCK:
                chat.CHAT["turn_id"] = "t-partial-1"
                chat.CHAT["last_turn"] = {"turn_id": "", "changes": [], "user_edited_since": False, "undone": False}
            chat.record_turn_change(
                "track_set_fader_db", title="Fader", undo_kind="back",
                undo_call=("track_set_fader_position", {"id": "1", "position": 0.5}),
            )
            chat.record_turn_change("track_reorder", title="Reorder tracks", undo_kind="none", undo_call=None)

            res = chat.undo_last_turn()
            self.assertFalse(res["ok"])
            self.assertEqual(res["status"], "failed")
            self.assertEqual(res["undone_count"], 0)            # newest first: the reorder can't be undone, so it stops there
            self.assertFalse(chat.last_turn_view()["undone"])
            self.assertEqual(calls, [])

            # A save at the end of a turn changes nothing in the session: undo steps past it and takes the fader back.
            with chat.LOCK:
                chat.CHAT["turn_id"] = "t-save-1"
                chat.CHAT["last_turn"] = {"turn_id": "", "changes": [], "user_edited_since": False, "undone": False}
            chat.record_turn_change(
                "track_set_fader_db", title="Fader", undo_kind="back",
                undo_call=("track_set_fader_position", {"id": "1", "position": 0.5}),
            )
            chat.record_turn_change("session_save", title="Save session", undo_kind="none", undo_call=None)
            res = chat.undo_last_turn()
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["undone_count"], 1)
            self.assertEqual(calls, ["track_set_fader_position"])
            self.assertTrue(chat.last_turn_view()["undone"])
            calls.clear()

            # Hand-edit guard still refuses
            with chat.LOCK:
                chat.CHAT["turn_id"] = "t-guard-1"
            chat.record_turn_change(
                "track_set_pan", title="Pan", undo_kind="back",
                undo_call=("track_set_pan", {"id": "2", "position": 0.5}),
            )
            d = chat.mark_user_edit("Moved Lead Vocal fader", category="mixer")
            self.assertTrue(d["user_edited_since"])
            refused = chat.undo_last_turn()
            self.assertFalse(refused["ok"])
            self.assertTrue(refused["refused"])

    def test_studio_control_approval_and_run_batch_destructive_rules(self):
        from hypnomix.app import chat, daw_app_tools as DAT

        seen = []

        class FakeEngine:
            def connected(self):
                return True

            def call(self, _m, params, timeout=20.0):
                name = params["name"]
                seen.append((name, params.get("arguments")))
                if name == "track_get_info":
                    return {"structuredContent": {"id": "1", "fader": {"db": 0.0, "position": 0.75}, "pan": {"position": 0.5}}}
                if name == "boom":
                    return {"isError": True, "content": [{"text": "simulated failure"}]}
                return {"structuredContent": {"ran": name}}

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(chat, "CONF", Path(td) / "chat.json"):
                chat.update_settings({"autonomy": "ask_destructive"})
                # Direct run_batch / engine_call_tool rejects destructive tools when unapproved
                with self.assertRaises(ValueError):
                    DAT.execute("engine_call_tool", {"tool": "track_remove", "arguments": {"id": "1"}}, engine=FakeEngine())
                with self.assertRaises(ValueError):
                    DAT.execute("run_batch", {"steps": [{"tool": "session_save", "arguments": {}}]}, engine=FakeEngine())

                # Non-destructive batch succeeds and captures undo entries
                res = DAT.execute("run_batch", {
                    "steps": [
                        {"tool": "track_set_fader_db", "arguments": {"id": "1", "db": -2.0}},
                        {"tool": "track_set_pan", "arguments": {"id": "1", "position": 0.5}},
                    ]
                }, engine=FakeEngine())
                self.assertTrue(res["ok"])
                self.assertEqual(res["completed"], 2)
                self.assertEqual(res["failed"], 0)
                self.assertEqual(len(res["undo_entries"]), 2)
                self.assertEqual(res["undo_entries"][0]["undo_call"]["tool"], "track_set_fader_position")

                # Stop on error by default
                seen.clear()
                res_err = DAT.execute("run_batch", {
                    "steps": [
                        {"tool": "track_set_fader_db", "arguments": {"id": "1", "db": -2.0}},
                        {"tool": "boom", "arguments": {}},
                        {"tool": "track_set_pan", "arguments": {"id": "1", "position": 0.5}},
                    ]
                }, engine=FakeEngine())
                self.assertFalse(res_err["ok"])
                self.assertEqual(res_err["completed"], 1)
                self.assertEqual(res_err["failed"], 1)

    def test_local_mix_check_sample_peak_and_greedy_one_to_one_midi_align(self):
        from hypnomix.app.daw_local_tools import align_midi_to_audio, run_mix_check

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            sr = 44100
            t = np.arange(sr, dtype=np.float32) / sr
            sig = 0.99 * np.sin(2.0 * math.pi * 250.0 * t)
            stereo = np.stack([sig, -sig], axis=1)
            wav = _write_stereo_wav(td_path / "phase_loud.wav", stereo, sr=sr)

            res = run_mix_check(wav)
            self.assertTrue(res["ok"])
            self.assertGreater(res["sample_peak_dbfs"], -0.3)
            self.assertEqual(res["sample_peak_dbfs"], res["peak_dbfs"])
            self.assertLess(res["stereo_correlation"], -0.9)
            self.assertIn("250 Hz", res["octave_bands_dbfs"])
            self.assertTrue(any("Sample peak" in s for s in res["suggestions"]))
            self.assertFalse(any("True peak" in s for s in res["suggestions"]))

            # Transient clicks at 0.500s and 1.000s
            audio = np.zeros((sr * 2, 2), dtype=np.float32)
            for onset_sec in (0.500, 1.000):
                i = int(onset_sec * sr)
                burst = np.exp(-np.arange(800) / 120.0) * np.sin(2.0 * math.pi * 1200.0 * np.arange(800) / sr)
                audio[i:i + 800, 0] += burst.astype(np.float32)
                audio[i:i + 800, 1] += burst.astype(np.float32)
            clicks_wav = _write_stereo_wav(td_path / "clicks.wav", audio, sr=sr)

            # Two MIDI notes both close to 0.500s (0.505s and 0.525s): greedy 1-to-1 allows only ONE to snap to 0.500s
            notes = [
                {"pitch": 60, "start_sec": 0.525},
                {"pitch": 62, "start_sec": 0.505},
                {"pitch": 64, "start_sec": 0.975},
            ]
            aligned = align_midi_to_audio(clicks_wav, notes, bpm=120.0, max_shift_ms=80.0, strength=1.0)
            self.assertTrue(aligned["ok"])
            self.assertEqual(aligned["matched_notes"], 2)  # 0.505s snapped to 0.500s; 0.525s did NOT double-snap
            self.assertEqual(aligned["notes"][0]["shift_ms"], 0.0)
            self.assertNotEqual(aligned["notes"][1]["shift_ms"], 0.0)
            self.assertNotEqual(aligned["notes"][2]["shift_ms"], 0.0)


if __name__ == "__main__":
    unittest.main()
