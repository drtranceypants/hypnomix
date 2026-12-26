"""Tests for multi-round listening-agent Review (dawreview_rounds), live EQ/skip fixes (dawreview),
and full-control AI Agent (daw_app_tools).
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import dawreview as DR
from hypnomix.app import dawreview_rounds as DRR


def _spec(low=-16.0, low_mid=-14.0, mid=-14.0, presence=-17.0, air=-22.0):
    return [
        {"center_hz": 40.0, "db": low - 2.0},
        {"center_hz": 100.0, "db": low},
        {"center_hz": 300.0, "db": low_mid},
        {"center_hz": 1000.0, "db": mid},
        {"center_hz": 3500.0, "db": presence},
        {"center_hz": 10000.0, "db": air},
    ]


class _FakeEngine:
    def __init__(self, *, existing_plugins=None):
        self.calls = []
        self.existing_plugins = list(existing_plugins or [])

    def connected(self):
        return True

    def tools(self):
        return [
            {"name": "track_set_fader_db", "description": "Set track fader"},
            {"name": "track_set_pan", "description": "Set track pan"},
            {"name": "meters_stream_info", "description": "Internal meter token"},
        ]

    def call(self, _method, params, timeout=20.0):
        name = params["name"]
        args = params.get("arguments") or {}
        self.calls.append((name, args))
        if name == "audio_get_device":
            return {"structuredContent": {
                "outputDevice": "MacBook Pro Speakers", "sampleRate": 48000,
                "sessionSampleRate": 48000, "bufferSize": 128, "canChangeBufferSizeLive": True,
            }}
        if name == "audio_set_device":
            return {"structuredContent": {"ok": True, **args}}
        if name == "tracks_list":
            return {"structuredContent": {"tracks": [
                {"id": "1", "name": "Master", "type": "bus"},
                {"id": "2", "name": "Kick Drum", "type": "audio_track"},
                {"id": "3", "name": "Snare Top", "type": "audio_track"},
                {"id": "4", "name": "Lead Vocal", "type": "audio_track"},
            ]}}
        if name == "track_get_info":
            return {"structuredContent": {
                "id": args.get("id"),
                "name": "Kick Drum",
                "type": "audio_track",
                "fader": {"db": 0.0, "position": 0.75},
                "pan": {"position": 0.5},
                "plugins": self.existing_plugins,
            }}
        if name == "track_get_regions":
            return {"structuredContent": {"regions": []}}
        if name == "plugin_list_available":
            return {"structuredContent": {"plugins": [
                {"name": "HypnoChannel", "uniqueId": "urn:hypnomix:channel", "pluginId": "lv2:urn:hypnomix:channel", "type": "lv2"},
                {"name": "HypnoMaster", "uniqueId": "urn:hypnomix:master", "pluginId": "lv2:urn:hypnomix:master", "type": "lv2"},
                {"name": "Unrelated Compressor", "uniqueId": "urn:other:comp", "pluginId": "lv2:urn:other:comp", "type": "lv2"},
            ]}}
        if name == "plugin_add_by_plugin_id":
            return {"structuredContent": {"ok": True, "pluginIndex": 0}}
        if name == "plugin_load_preset":
            return {"structuredContent": {"ok": True}}
        if name == "session_undo":
            return {"structuredContent": {"ok": True}}
        if name == "session_redo":
            return {"structuredContent": {"ok": True}}
        return {"structuredContent": {"ok": True, "echo": name, "args": args}}


class ReviewRoundsCriticTests(unittest.TestCase):
    def test_evaluate_round_metrics_release_ready_with_nested_render_and_measure_payload(self):
        before = {
            "ok": True,
            "source": "engine_bounce",
            "metrics": {
                "integrated_lufs": -14.2,
                "true_peak_dbtp": -0.4,
                "crest_factor_db": 10.2,
                "stereo_correlation": 0.72,
                "spectral_balance": _spec(),
            },
        }
        after = {
            "ok": True,
            "source": "engine_bounce",
            "metrics": {
                "integrated_lufs": -13.8,
                "true_peak_dbtp": -1.2,
                "crest_factor_db": 9.4,
                "stereo_correlation": 0.74,
                "spectral_balance": _spec(low=-15.8, low_mid=-14.3, mid=-14.0),
            },
        }
        ev = DRR.evaluate_round_metrics(before, after, genre="indie")
        self.assertTrue(ev["measured_pass"])  # measured only: no listener ran
        self.assertEqual(ev["verdict"], "release_ready")
        self.assertEqual(ev["dial_back_categories"], [])
        self.assertGreaterEqual(ev["score"], 85.0)

    def test_evaluate_round_metrics_fails_unmeasured_on_missing_or_error_payload(self):
        before = {"ok": True, "metrics": {"lufs": -14.0, "true_peak_dbtp": -1.2}}
        for bad_after in (
            {},
            {"ok": False, "error": "bounce failed"},
            {"ok": True, "metrics": {"lufs": -14.0}},
            {"ok": True, "metrics": {"true_peak_dbtp": -1.2}},
        ):
            ev = DRR.evaluate_round_metrics(before, bad_after)
            self.assertEqual(ev["verdict"], "unmeasured")
            self.assertEqual(ev["score"], 0.0)
            self.assertFalse(ev["release_ready"])
            self.assertEqual(ev.get("issue"), "could_not_measure")
            self.assertTrue(any(r.get("code") == "could_not_measure" for r in ev["regressions"]))

    def test_evaluate_round_metrics_relative_gates_and_dict_spectral_balance(self):
        before = {
            "ok": True,
            "metrics": {
                "lufs": -14.0,
                "true_peak_dbtp": -1.2,
                "crest_factor_db": 10.5,
                "stereo_correlation": 0.75,
                "spectral_balance": {
                    "sub": -18.0, "low": -14.0, "low_mid": -13.0,
                    "mid": -14.0, "presence": -17.0, "air": -22.0,
                },
            },
        }
        # Clipped + crest drop > 2.5 dB + correlation drop > 0.15 + band shift > 3.5 dB
        after = {
            "ok": True,
            "metrics": {
                "lufs": -11.5,
                "true_peak_dbtp": -0.3,
                "crest_factor_db": 7.4,
                "stereo_correlation": 0.55,
                "spectral_balance": {
                    "sub": -18.0, "low": -18.0, "low_mid": -17.5,
                    "mid": -14.0, "presence": -17.0, "air": -22.0,
                },
            },
        }
        ev = DRR.evaluate_round_metrics(
            before, after, genre="folk",
            listener_notes="Sounds too thin, squashed, and muddy in the low mids.",
        )
        self.assertFalse(ev["release_ready"])
        self.assertEqual(ev["verdict"], "regression")
        self.assertIn("eq", ev["dial_back_categories"])
        self.assertIn("dynamics", ev["dial_back_categories"])
        codes = {r["code"] for r in ev["regressions"]}
        self.assertTrue({"true_peak_hot", "over_compressed", "over_thinned", "phase_risk", "spectral_shift", "muddy_lowmid"} <= codes)

        # True peak > -0.8 dBTP that IMPROVED vs before (-0.2 -> -0.6) must NOT trigger true_peak_hot
        hot_before = {"ok": True, "metrics": {"lufs": -14.0, "true_peak_dbtp": -0.2, "crest_factor_db": 9.0, "stereo_correlation": 0.7}}
        hot_improved = {"ok": True, "metrics": {"lufs": -14.0, "true_peak_dbtp": -0.6, "crest_factor_db": 8.8, "stereo_correlation": 0.7}}
        ev_imp = DRR.evaluate_round_metrics(hot_before, hot_improved)
        self.assertNotIn("true_peak_hot", {r["code"] for r in ev_imp["regressions"]})

    def test_parse_listener_flags_respects_negations_and_muddy_branch(self):
        for clean_note in (
            "The mix is not muddy and no longer muddy at all.",
            "Clean top end, not harsh, without mud, zero clicks.",
            "Vocals sit clearly and are not buried.",
        ):
            self.assertEqual(DRR.parse_listener_flags(clean_note), [], clean_note)

        mixed = DRR.parse_listener_flags("No longer muddy, but still harsh in the upper mids.")
        self.assertNotIn("muddy_lowmid", mixed)
        self.assertIn("harsh_presence", mixed)

        muddy_eval = DRR.evaluate_round_metrics(
            {"integrated_lufs": -14.0, "true_peak_dbtp": -1.5},
            {"integrated_lufs": -13.9, "true_peak_dbtp": -1.4},
            listener_notes="Low mids sound boxy and muddy.",
        )
        self.assertFalse(muddy_eval["release_ready"])
        self.assertIn("muddy_lowmid", {r["code"] for r in muddy_eval["regressions"]})
        self.assertIn("eq", muddy_eval["dial_back_categories"])

    def test_genre_profiles_and_smart_excerpt_window(self):
        for g in ("house", "techno", "rnb", "trance", "indie_folk"):
            key, prof = DRR.resolve_genre_profile(g)
            self.assertEqual(key, g)
            self.assertIn("min_crest_db", prof)
        key_dash, _ = DRR.resolve_genre_profile("indie-folk")
        self.assertEqual(key_dash, "indie_folk")

        # Active loop range >= 8s -> [loopStart, min(loopEnd, loopStart + 25.0)]
        with mock.patch("hypnomix.app.dawreview._tool", return_value={
            "sampleRate": 48000, "loopEnabled": True, "loopStart": 42.0, "loopEnd": 90.0,
        }):
            self.assertEqual(DRR.pick_smart_excerpt_window(mock.MagicMock()), (42.0, 67.0))

        # No active loop, session >= 25s -> 20s window around 35% of duration
        with mock.patch("hypnomix.app.dawreview._tool", return_value={
            "sampleRate": 48000, "duration_sec": 200.0, "transport": {"sample": 0},
        }):
            s0, s1 = DRR.pick_smart_excerpt_window(mock.MagicMock())
            self.assertEqual((s0, s1), (70.0, 90.0))

        # Short song < 25s -> starts at 0
        with mock.patch("hypnomix.app.dawreview._tool", return_value={
            "sampleRate": 48000, "duration_sec": 18.0, "transport": {"sample": 0},
        }):
            self.assertEqual(DRR.pick_smart_excerpt_window(mock.MagicMock()), (0.0, 18.0))

        # Offset playhead (e.g. Bar 1113)
        with mock.patch("hypnomix.app.dawreview._tool", return_value={
            "sampleRate": 48000, "transport": {"sample": 48000 * 3868},
        }):
            self.assertEqual(DRR.pick_smart_excerpt_window(mock.MagicMock(), default_len=15.0), (3868.0, 3883.0))

    def test_a_dial_back_that_fails_is_reported_not_counted(self):
        with tempfile.TemporaryDirectory() as td:
            scan_dir = Path(td) / "scan"
            scan_dir.mkdir()
            findings = [{"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -4.0}, "handling": "written"}]
            before_m = {"ok": True, "metrics": {"integrated_lufs": -14.0, "true_peak_dbtp": -1.2, "crest_factor_db": 10.0,
                                                "stereo_correlation": 0.75, "spectral_balance": _spec(low=-14.0, low_mid=-13.0, mid=-14.0)}}
            thin = {"ok": True, "metrics": {**before_m["metrics"], "spectral_balance": _spec(low=-18.0, low_mid=-17.5, mid=-14.0)}}
            seq = [before_m, thin, thin, thin, thin]
            idx = {"i": 0}

            def fake_measure(_eng, _s, _e):
                m = seq[min(idx["i"], len(seq) - 1)]
                idx["i"] += 1
                return m

            def fake_apply_live(_srv, body):
                if body.get("strength", 80) != 80:       # turning it down fails in the engine
                    return {"ok": True, "applied": [], "skipped": [],
                            "errors": [{"id": f, "reason": "plug-in not found"} for f in body.get("ids", [])]}
                return {"ok": True, "applied": [{"id": f, "strength": 80, "track": "Guitar"} for f in body.get("ids", [])],
                        "skipped": [], "errors": []}

            def fake_tool(_eng, name, args=None, **_kw):
                if name == "tracks_list":
                    return {"tracks": [{"id": "1", "name": "Master", "type": "bus"}]}
                if name == "track_get_info":
                    return {"id": "1", "name": "Master", "fader": {"db": 0.0}}
                return {}

            eng = mock.MagicMock()
            eng.connected.return_value = True
            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
                mock.patch("hypnomix.app.dawreview._engine", return_value=eng),
                mock.patch("hypnomix.app.dawreview._tool", side_effect=fake_tool),
                mock.patch("hypnomix.app.dawreview.apply_live", side_effect=fake_apply_live),
                mock.patch("hypnomix.app.dawreview.undo_live",
                           side_effect=lambda _s, b: {"ok": True, "undone": [],
                                                      "errors": [{"id": i, "reason": "engine busy"} for i in b["ids"]]}),
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
            ):
                res = DRR.apply_all_iterative(None, {"dir": str(scan_dir), "max_rounds": 3}, measure_fn=fake_measure)
            self.assertNotIn("eq-1", res.get("dialed_back_ids", []))
            self.assertNotIn("eq-1", res.get("reverted_ids", []))
            self.assertIn("eq-1", res.get("applied_ids", []))
            self.assertTrue(any("Guitar" in p for p in res.get("dial_back_problems", [])), res.get("dial_back_problems"))
            self.assertIn("still as applied", res.get("summary", ""))

    def test_apply_all_iterative_dials_back_records_applied_and_master_trim(self):
        with tempfile.TemporaryDirectory() as td:
            scan_dir = Path(td) / "scan"
            scan_dir.mkdir()
            findings = [
                {"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -4.0}, "handling": "written"},
                {"id": "vox-1", "track": "Lead Vox", "fix": {"action": "vocallevel", "db": 1.2}, "handling": "written"},
                {"id": "tune-1", "track": "Lead Vox", "tool": "tune", "fix": {"action": "tune"}, "handling": "file"},
            ]
            before_m = {
                "ok": True,
                "metrics": {
                    "integrated_lufs": -14.0, "true_peak_dbtp": -1.2, "crest_factor_db": 10.0,
                    "stereo_correlation": 0.75, "spectral_balance": _spec(low=-14.0, low_mid=-13.0, mid=-14.0),
                },
            }
            # R1 over-thins + hot TP, R2 restores warmth & stays slightly hot (-0.5) so R3 trims Master, R3 gate passes
            meas_seq = [
                before_m,
                {"ok": True, "metrics": {**before_m["metrics"], "spectral_balance": _spec(low=-18.0, low_mid=-17.5, mid=-14.0)}},
                {"ok": True, "metrics": {**before_m["metrics"], "true_peak_dbtp": -0.5, "spectral_balance": _spec(low=-14.4, low_mid=-13.5, mid=-14.0)}},
                {"ok": True, "metrics": {**before_m["metrics"], "true_peak_dbtp": -1.1, "spectral_balance": _spec(low=-14.4, low_mid=-13.5, mid=-14.0)}},
            ]
            idx = {"i": 0}

            def fake_measure(_eng, _s, _e):
                m = meas_seq[min(idx["i"], len(meas_seq) - 1)]
                idx["i"] += 1
                return m

            applied_calls = []
            master_fader = {"db": 0.0}

            def fake_tool(_eng, name, args=None, **_kw):
                if name == "tracks_list":
                    return {"tracks": [{"id": "1", "name": "Master", "type": "bus"}]}
                if name == "track_get_info":
                    return {"id": "1", "name": "Master", "fader": {"db": master_fader["db"]}}
                if name == "track_set_fader_db":
                    master_fader["db"] = float((args or {}).get("db", 0.0))
                    return {"ok": True}
                return {}

            def fake_apply_live(_srv, body):
                applied_calls.append(dict(body))
                return {
                    "ok": True,
                    "applied": [{"id": fid, "strength": body.get("strength", 80), "track": "Guitar"} for fid in body.get("ids", [])],
                    "skipped": [], "errors": [],
                }

            fake_engine = mock.MagicMock()
            fake_engine.connected.return_value = True

            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
                mock.patch("hypnomix.app.dawreview._engine", return_value=fake_engine),
                mock.patch("hypnomix.app.dawreview._tool", side_effect=fake_tool),
                mock.patch("hypnomix.app.dawreview._exec_undo_ops", side_effect=lambda _e, ops, *_a, **_k: fake_tool(_e, ops[0]["tool"], ops[0]["arguments"])),
                mock.patch("hypnomix.app.dawreview.apply_live", side_effect=fake_apply_live),
                mock.patch("hypnomix.app.dawreview.undo_live", return_value={"ok": True}),
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
            ):
                res = DRR.apply_all_iterative(None, {"dir": str(scan_dir), "max_rounds": 3}, measure_fn=fake_measure)
                self.assertTrue(res["ok"])
                self.assertTrue(res["measured_pass"])
                self.assertFalse(res["release_ready"])  # no listener ran
                self.assertIn("eq-1", res["dialed_back_ids"])
                self.assertNotIn("tune-1", res["applied_ids"])
                self.assertTrue(isinstance(res.get("applied"), list) and len(res["applied"]) >= 1)
                # Dial-back floor aligned with 45% docstring
                eq_strengths = [c["strength"] for c in applied_calls if "eq-1" in c.get("ids", [])]
                self.assertEqual(eq_strengths, [80, 45])
                # Master trim recorded in fix ledger with original baseline
                ledger = DR.load_live_applied(scan_dir)
                self.assertIn("__master_trim__", ledger)
                self.assertEqual(ledger["__master_trim__"]["master_trim_before_db"], 0.0)
                trimmed_val = master_fader["db"]
                self.assertAlmostEqual(trimmed_val, -0.6, places=2)

                # Rerun without undoing must restore baseline before measuring & never stack trims
                idx["i"] = 0
                res2 = DRR.apply_all_iterative(None, {"dir": str(scan_dir), "max_rounds": 3, "ids": ["eq-1", "vox-1"]}, measure_fn=fake_measure)
                self.assertTrue(res2["ok"])
                self.assertAlmostEqual(master_fader["db"], trimmed_val, places=2)

    def test_apply_all_iterative_run_lock_and_snapshot_failure_abort(self):
        with tempfile.TemporaryDirectory() as td:
            scan_dir = Path(td) / "scan"
            scan_dir.mkdir()
            findings = [{"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -4.0}, "handling": "written"}]
            fake_engine = mock.MagicMock()
            fake_engine.connected.return_value = True

            # 1. Run lock rejection
            self.assertTrue(DRR._APPLY_ITERATIVE_LOCK.acquire(blocking=False))
            try:
                locked_res = DRR.apply_all_iterative(None, {"dir": str(scan_dir)})
                self.assertFalse(locked_res["ok"])
                self.assertTrue(locked_res.get("already_running"))
            finally:
                DRR._APPLY_ITERATIVE_LOCK.release()

            # 2. Snapshot failure aborts before applying anything
            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
                mock.patch("hypnomix.app.dawreview._engine", return_value=fake_engine),
                mock.patch("hypnomix.app.dawreview._tool", side_effect=RuntimeError("disk full")),
                mock.patch("hypnomix.app.dawreview.apply_live") as apply_mock,
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
            ):
                snap_fail = DRR.apply_all_iterative(None, {"dir": str(scan_dir)})
                self.assertFalse(snap_fail["ok"])
                self.assertIn("snapshot", snap_fail["error"].lower())
                apply_mock.assert_not_called()

    def test_dawreview_eq_param_match_reuse_addition_and_skip_honored(self):
        # 0 parameters matched -> fails honestly (returns None, reason) and removes newly added plugin
        calls = []

        def fake_eq_tool(_eng, name, args=None, **_kw):
            calls.append((name, dict(args or {})))
            if name == "track_get_info":
                return {"id": "2", "name": "Guitar", "plugins": []}
            if name == "plugin_add_by_plugin_id":
                return {"pluginIndex": 0}
            if name == "plugin_get_description":
                return {"parameters": [{"index": 99, "label": "Unrelated", "currentValue": 0.0}]}
            return {}

        with mock.patch("hypnomix.app.dawreview._tool", side_effect=fake_eq_tool):
            summary, reason = DR._apply_eq_cut_live(
                mock.MagicMock(), {"id": "2", "name": "Guitar"}, 250.0, -3.0, 1.4, 1.0,
                {"plugin_add_by_plugin_id", "plugin_get_description", "plugin_set_parameter_by_index_value"},
            )
        self.assertIsNone(summary)
        self.assertIn("no matching EQ", reason)
        self.assertTrue(any(n == "plugin_remove" for n, _ in calls))

        # Reusing an existing band adds to existing gain rather than overwriting
        set_calls = []

        def fake_reuse_tool(_eng, name, args=None, **_kw):
            if name == "track_get_info":
                return {"id": "2", "name": "Guitar", "plugins": [{"index": 0, "name": "HypnoMix EQ8"}]}
            if name == "plugin_get_description":
                return {"parameters": [
                    {"index": 0, "label": "Enable", "currentValue": 1.0},
                    {"index": 1, "label": "Filter 1", "currentValue": 1.0},
                    {"index": 2, "label": "Frequency 1", "currentValue": 260.0},
                    {"index": 3, "label": "Gain 1", "currentValue": -2.0},
                    {"index": 4, "label": "Bandwidth 1", "currentValue": 1.0},
                ]}
            if name == "plugin_set_parameter_by_index_value":
                set_calls.append(dict(args or {}))
            return {}

        with mock.patch("hypnomix.app.dawreview._tool", side_effect=fake_reuse_tool):
            summary2, _ = DR._apply_eq_cut_live(
                mock.MagicMock(), {"id": "2", "name": "Guitar"}, 250.0, -1.5, 1.4, 1.0,
                {"plugin_get_description", "plugin_set_parameter_by_index_value"},
            )
        self.assertIsNotNone(summary2)
        gain_write = next(c for c in set_calls if c["parameterIndex"] == 3)
        self.assertAlmostEqual(gain_write["value"], -3.5, places=2)

    def test_apply_live_honors_skip_unless_force(self):
        with tempfile.TemporaryDirectory() as td:
            scan_dir = Path(td) / "scan"
            scan_dir.mkdir()
            findings = [{"id": "mix-1", "track": "Lead Vocal", "fix": {"action": "mixer"}, "edit": {"op": "mixer", "fader_db": -1.5}, "handling": "written"}]
            dec = {"mix-1": {"decision": "skip", "reason": "", "amount": 100}}
            fake_engine = _FakeEngine()
            fake_srv = mock.MagicMock()
            fake_srv.DEC_LOCK = mock.MagicMock()
            fake_srv.DEC_LOCK.__enter__ = lambda _s: None
            fake_srv.DEC_LOCK.__exit__ = lambda _s, *_a: False

            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
                mock.patch("hypnomix.app.dawreview._engine", return_value=fake_engine),
                mock.patch("hypnomix.app.dawreview._tool", side_effect=lambda _e, n, a=None, **_k: fake_engine.call("tools/call", {"name": n, "arguments": a or {}})["structuredContent"]),
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, dec, None)),
                mock.patch("hypnomix.workflow.oversight.save_decisions"),
            ):
                res_skip = DR.apply_live(fake_srv, {"dir": str(scan_dir), "ids": ["mix-1"]})
                self.assertEqual(res_skip["applied"], [])
                self.assertEqual(res_skip["skipped"][0]["id"], "mix-1")

                res_force = DR.apply_live(fake_srv, {"dir": str(scan_dir), "ids": ["mix-1"], "force": True})
                self.assertEqual(len(res_force["applied"]), 1)

    def test_studio_control_every_action_no_attribute_error_and_exact_plugin_match(self):
        import wave
        import numpy as np
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            folder = td_path / "SongDemo"
            folder.mkdir()
            main_ardour = folder / "SongDemo.ardour"
            main_ardour.write_text("<Session><Routes><Route id='1'/></Routes></Session>", encoding="utf-8")
            (folder / "V2.ardour").write_text("<Session><Routes><Route id='1'/></Routes></Session>", encoding="utf-8")
            wav_path = td_path / "tone.wav"
            t = np.arange(44100, dtype=np.float32) / 44100.0
            pcm = (0.3 * np.sin(2.0 * 3.14159265 * 440.0 * t) * 32767.0).astype(np.int16)
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(pcm.tobytes())

            eng = _FakeEngine()
            eng.state = "running"
            eng.session = str(main_ardour)
            eng.open = lambda path: {"state": "running", "session": str(path)}

            la = DAT.execute("list_actions", {}, engine=eng)
            self.assertTrue(la["ok"])
            all_actions = set(la["read_only"]) | set(la["mutating"])
            self.assertEqual(all_actions, set(DAT.ALL_ACTIONS))

            sample_params = {
                "list_actions": {},
                "audio_get_settings": {},
                "audio_auto_optimize": {"mode": "mixing"},
                "audio_set_device": {"buffer_size": 1024},
                "review_taste_status": {},
                "review_apply_iterative": {"dir": str(td_path)},
                "review_apply_live": {"dir": str(td_path)},
                "review_undo_live": {"dir": str(td_path), "all": True},
                "plugin_add_hypno_chain": {"plugin": "HypnoChannel", "target": "drums", "preset": "Punchy Drums"},
                "remix_versions_list": {"session_path": str(main_ardour)},
                "remix_version_create": {"session_path": str(main_ardour), "name": "V3"},
                "remix_version_switch": {"session_path": str(main_ardour), "version_id": "V2"},
                "remix_layout_mode": {"session_path": str(main_ardour), "mode": "one_at_a_time"},
                "remix_copy_track": {"kind": "track", "track_id": "2"},
                "remix_paste_track": {"target_bar": 1},
                "session_list_recent": {},
                "session_save": {},
                "session_snapshot": {},
                "session_undo": {"steps": 1},
                "session_redo": {"steps": 1},
                "engine_list_all_tools": {},
                "engine_call_tool": {"tool": "track_set_fader_db", "arguments": {"id": "4", "db": -1.5}},
                "run_batch": {"steps": [{"tool": "track_set_fader_db", "arguments": {"id": "4", "db": -1.5}}]},
                "mix_check": {"audio_path": str(wav_path)},
                "align_midi_to_audio": {"audio_path": str(wav_path), "notes": [{"pitch": 60, "start_beats": 1.0}]},
                "lyrics_get": {"session_path": str(main_ardour)},
                "lyrics_find": {"session_path": str(main_ardour), "query": "hello",
                                "lines": [{"text": "hello there", "start_beats": 0.0}]},
                "lyrics_scan": {"session_path": str(main_ardour), "audio_path": str(wav_path),
                                "lyrics_text": "hello there", "allow_asr": False, "save": False},
                "lyrics_save": {"session_path": str(main_ardour), "text": "hello there"},
                "lyrics_export": {"session_path": str(main_ardour), "folder": str(td_path / "lyrics-out"),
                                  "name": "test_lyrics.txt", "text": "hello there"},
                "store_recommend_tools": {"prompt": "warm analog synth", "feature": "custom_instrument"},
                "custom_device_plan": {"prompt": "warm analog synth", "quality_priority": "fast"},
                "custom_device_build": {"prompt": "warm analog synth", "quality_priority": "fast", "save_to_library": False},
                "custom_device_wtscript": {"prompt": "warm pad", "style": "analog_warm_pad"},
            }
            self.assertEqual(set(sample_params), all_actions)

            with (
                mock.patch("hypnomix.app.dawreview_rounds.apply_all_iterative", return_value={"ok": True}),
                mock.patch("hypnomix.app.dawreview.apply_live", return_value={"ok": True, "applied": []}),
                mock.patch("hypnomix.app.dawreview.undo_live", return_value={"ok": True, "undone": []}),
                mock.patch("hypnomix.app.daw_remix_snapshots.copy_from_session", return_value={"ok": True}),
                mock.patch("hypnomix.app.daw_remix_snapshots.paste_into_session", return_value={"ok": True}),
            ):
                for act in sorted(all_actions):
                    res = DAT.execute(act, sample_params[act], engine=eng)
                    self.assertIsInstance(res, dict, act)

            # the plug-in goes on both drum tracks with commands the engine has, and its preset is loaded there
            before = len(eng.calls)
            res = DAT.execute("plugin_add_hypno_chain", sample_params["plugin_add_hypno_chain"], engine=eng)
            self.assertEqual([x.get("preset") for x in res["added"]], ["Punchy Drums"] * 2)
            sent = [c for c in eng.calls[before:] if c[0].startswith("plugin_") and c[0] != "plugin_list_available"]
            self.assertEqual(sent[:2], [
                ("plugin_add_by_plugin_id", {"id": res["added"][0]["track_id"], "pluginId": "lv2:urn:hypnomix:channel"}),
                ("plugin_load_preset", {"track_id": res["added"][0]["track_id"], "processor_id": "0", "preset": "Punchy Drums"}),
            ])

            # Invalid layout mode rejected
            with self.assertRaises(ValueError):
                DAT.execute("remix_layout_mode", {"session_path": str(main_ardour), "mode": "bad_mode"}, engine=eng)

            # Non-matching plugin name must NOT blindly insert plist[0]
            no_match = DAT.execute("plugin_add_hypno_chain", {"plugin": "NonExistentFX", "target": "drums"}, engine=eng)
            self.assertFalse(no_match["ok"])
            self.assertEqual(no_match["added"], [])

            # Duplicate plugin already present on track must be skipped
            eng_dup = _FakeEngine(existing_plugins=[{"name": "HypnoChannel", "uniqueId": "urn:hypnomix:channel"}])
            dup_res = DAT.execute("plugin_add_hypno_chain", {"plugin": "HypnoChannel", "target": "drums"}, engine=eng_dup)
            self.assertEqual(dup_res["added"], [])
            self.assertEqual(len(dup_res["skipped"]), 2)

            # engine_call_tool blocks NEVER_OFFERED
            with self.assertRaises(ValueError):
                DAT.execute("engine_call_tool", {"tool": "meters_stream_info"}, engine=eng)

    def test_dawintake_critic_rounds_validation(self):
        from hypnomix.app import dawintake as DI
        self.assertEqual(DI.DEFAULTS["critic_rounds"], 3)
        self.assertIn("critic_rounds", DI.REMEMBERED)
        self.assertEqual(DI.clean({"critic_rounds": 4})["critic_rounds"], 4)
        self.assertEqual(DI.clean({"critic_rounds": 1})["critic_rounds"], 1)
        with self.assertRaises(ValueError):
            DI.clean({"critic_rounds": 0})
        with self.assertRaises(ValueError):
            DI.clean({"critic_rounds": 5})

    def test_wave4a_clause_split_click_gate_honest_scorecard_and_auth_fix(self):
        # 1. Compound clause split before "and still" / "and very" / "and too" / "and quite"
        self.assertEqual(DRR.parse_listener_flags("no longer muddy and still harsh"), ["harsh_presence"])
        self.assertEqual(DRR.parse_listener_flags("not muddy, and very harsh"), ["harsh_presence"])
        self.assertEqual(DRR.parse_listener_flags("not muddy and too bright"), ["harsh_presence"])
        self.assertEqual(DRR.parse_listener_flags("not muddy and quite squashed"), ["over_compressed"])
        self.assertEqual(DRR.parse_listener_flags("no longer muddy and not harsh"), [])

        # 2. allow_destructive from model args cannot bypass _approved=True
        eng = _FakeEngine()
        eng.state = "running"
        with self.assertRaises(ValueError):
            DAT.execute("engine_call_tool", {"tool": "session_save", "arguments": {}, "allow_destructive": True}, engine=eng)
        ok_res = DAT.execute("engine_call_tool", {"tool": "session_save", "arguments": {}, "_approved": True}, engine=eng)
        self.assertTrue(ok_res["ok"])

        # 3. Per-channel click count in daw_measure_render & click regression gate in evaluate_round_metrics
        from hypnomix.app import daw_measure_render as DMR
        import numpy as np
        sr = 48000
        t = np.arange(sr, dtype=np.float64) / sr
        clean = np.stack([0.2 * np.sin(2.0 * np.pi * 440.0 * t)] * 2, axis=1)
        m_clean = DMR.measure_audio_array(clean, sr)
        self.assertEqual(m_clean["click_count"], 0)
        clicked = clean.copy()
        clicked[sr // 2, 1] += 0.45  # single-channel click pop
        m_click = DMR.measure_audio_array(clicked, sr)
        self.assertGreaterEqual(m_click["click_count"], 1)

        before_m = {
            "ok": True,
            "metrics": {
                "integrated_lufs": -14.2, "true_peak_dbtp": -1.4, "crest_factor_db": 10.0,
                "stereo_correlation": 0.72, "click_count": 0, "spectral_balance": _spec(),
            },
        }
        after_click = {
            "ok": True,
            "metrics": {
                "integrated_lufs": -14.0, "true_peak_dbtp": -1.3, "crest_factor_db": 9.8,
                "stereo_correlation": 0.73, "click_count": 6, "spectral_balance": _spec(),
            },
        }
        ev_click = DRR.evaluate_round_metrics(before_m, after_click)
        self.assertFalse(ev_click["release_ready"])
        self.assertFalse(ev_click["used_listener"])
        self.assertTrue(any(r.get("code") == "clicks_introduced" for r in ev_click["regressions"]))
        self.assertEqual(len(ev_click["scorecard"]), 6)
        clicks_card = next(c for c in ev_click["scorecard"] if c["label"] == "Clicks")
        self.assertFalse(clicks_card["ok"])

        # 4. Honest summary banner: measured-only vs listening critic
        with tempfile.TemporaryDirectory() as td:
            scan_dir = Path(td) / "scan"
            scan_dir.mkdir()
            findings = [{"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -3.0}, "handling": "written"}]
            after_clean = {
                "ok": True,
                "metrics": {
                    "integrated_lufs": -14.0, "true_peak_dbtp": -1.3, "crest_factor_db": 9.8,
                    "stereo_correlation": 0.73, "click_count": 0, "spectral_balance": _spec(),
                },
            }
            fake_engine = mock.MagicMock()
            fake_engine.connected.return_value = True
            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
                mock.patch("hypnomix.app.dawreview._engine", return_value=fake_engine),
                mock.patch("hypnomix.app.dawreview._tool", return_value={}),
                mock.patch("hypnomix.app.dawreview.apply_live", return_value={"ok": True, "applied": [{"id": "eq-1", "strength": 80}], "skipped": [], "errors": []}),
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
            ):
                res_meas = DRR.apply_all_iterative(None, {"dir": str(scan_dir), "max_rounds": 3}, measure_fn=lambda _e, _s, _e2: after_clean)
                self.assertTrue(res_meas["measured_pass"])
                self.assertFalse(res_meas["release_ready"])
                self.assertFalse(res_meas["used_listener"])
                self.assertTrue(res_meas["summary"].startswith("Measured: Pass — no regressions"))
                self.assertEqual(len(res_meas["scorecard"]), 6)

                res_crit = DRR.apply_all_iterative(
                    None, {"dir": str(scan_dir), "max_rounds": 3},
                    measure_fn=lambda _e, _s, _e2: after_clean,
                    listener_fn=lambda _m, _r: {"ok": True, "notes": "Clean and balanced."},
                )
                self.assertTrue(res_crit["release_ready"])
                self.assertTrue(res_crit["used_listener"])
                self.assertTrue(res_crit["summary"].startswith("Listening Critic + Measured: Release-Ready"))

    def test_wave4a_post_import_vocal_warble_and_blocklist_doctor(self):
        from types import SimpleNamespace
        from hypnomix.workflow import scan_project as SP

        with tempfile.TemporaryDirectory() as td:
            bl_path = Path(td) / "plugin_blocklist.txt"
            bl_path.write_text("aufx-BAD1-test\tHung audio thread past watchdog limit\n", encoding="utf-8")

            fast_vox_comp = SimpleNamespace(
                name="ACE Compressor",
                uid="urn:ardour:a-comp",
                on=True,
                params={"Enable": 1.0, "Release": 18.0, "Threshold": -34.0, "Ratio": 4.5, "Auto Release": 0.0, "Mix": 100.0},
                native={"id": "p1"},
                sidechain=[],
            )
            ok_vox_comp = SimpleNamespace(
                name="ACE Compressor",
                uid="urn:ardour:a-comp",
                on=True,
                params={"Enable": 1.0, "Release": 140.0, "Threshold": -34.0, "Ratio": 4.5, "Auto Release": 0.0, "Mix": 100.0},
                native={"id": "p2"},
                sidechain=[],
            )
            blocked_fx = SimpleNamespace(
                name="Bad Reverb",
                uid="aufx-BAD1-test",
                on=True,
                params={},
                native={"id": "p3"},
                sidechain=[],
            )
            proj = SimpleNamespace(
                daw="ardour",
                tracks=[
                    SimpleNamespace(name="Lead Vocal", route_id="r1", devices=[fast_vox_comp, blocked_fx]),
                    SimpleNamespace(name="Harmony Vocal", route_id="r2", devices=[ok_vox_comp]),
                ],
            )
            hits = SP.scan_vocal_warble_and_blocklist(proj, blocklist_path=bl_path)
            kinds = {h["kind"] for h in hits}
            self.assertEqual(kinds, {"vocal-fast-release", "blocklisted-plugin"})
            warble = next(h for h in hits if h["kind"] == "vocal-fast-release")
            self.assertEqual(warble["track"], "Lead Vocal")
            self.assertIn("140 ms", warble["fix"])
            self.assertEqual(warble["settings"]["release"], 140.0)


if __name__ == "__main__":
    unittest.main()
