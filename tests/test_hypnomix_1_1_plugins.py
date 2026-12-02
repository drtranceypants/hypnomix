import unittest
from pathlib import Path
import numpy as np

from hypnomix.app import daw, entrancerdevice as ED, turnarounddevice as TD

ROOT = Path(__file__).resolve().parent.parent


class TestHypnoMix11Plugins(unittest.TestCase):
    def test_1_studio_hx_effects_persist_and_emit_track_id(self):
        browser_js = (ROOT / "hypnomix/app/daw/js/browser.js").read_text(encoding="utf-8")
        live_js = (ROOT / "hypnomix/app/daw/js/live.js").read_text(encoding="utf-8")
        self.assertIn("HX.emit('devices', t.id)", browser_js)
        self.assertIn("appSide: isHx", browser_js)
        self.assertIn("const appDevs = t.devices.filter((d) => d.appSide)", live_js)
        self.assertIn("pl.map(devFrom).concat(appDevs)", live_js)

    def test_2_entrancerdevice_old_name_and_drop_button(self):
        self.assertIsNone(ED.OLD_DEVICE_NAME)
        self.assertIsNone(ED.OLD_DEVICE_FILE)
        params = [c["param"] for c in ED.controls()]
        self.assertIn("drop", params)
        self.assertNotIn("Param drop(", ED.GEN)
        patch = ED.build_patch({"patcher": {
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "text": "plugin~", "numinlets": 2, "numoutlets": 2}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "text": "plugout~", "numinlets": 2, "numoutlets": 2}},
            ],
            "lines": [],
        }})
        edges = {(l["patchline"]["source"][0], l["patchline"]["destination"][0]) for l in patch["patcher"]["lines"]}
        self.assertIn(("c-drop", "d-trig"), edges)
        self.assertIn(("d-zero", "c-washout"), edges)

    def test_3_dj_mode_connected_to_entrancer_fx(self):
        dj_js = (ROOT / "hypnomix/app/daw/js/dj.js").read_text(encoding="utf-8")
        self.assertIn("connected: false", dj_js)   # no fake "connected" badge before the engine runs the plug-in
        self.assertIn("/api/daw/entrancer", dj_js)
        self.assertIn("#djDrop", dj_js)

        sr = 44100
        t = np.linspace(0, 0.25, sr // 4, endpoint=False)
        sig = np.stack([0.4 * np.sin(2 * np.pi * 220 * t), 0.4 * np.sin(2 * np.pi * 440 * t)], axis=1)
        code, res = daw.entrancer_post({
            "bus": "master",
            "bpm": 124,
            "sr": sr,
            "washout": 0.4,
            "iso_low": 0.8,
            "iso_mid": 1.0,
            "iso_high": 1.1,
            "samples": sig.tolist(),
        })
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertFalse(res["connected"])
        with self.assertRaises(ValueError):
            daw.entrancer_post({"washout": "loud"})
        self.assertIn("samples", res)
        self.assertEqual(len(res["samples"]), len(sig))
        self.assertGreater(res["rms_out"], 0.0)

    def test_4_studio_real_engine_version(self):
        app_js = (ROOT / "hypnomix/app/daw/js/app.js").read_text(encoding="utf-8")
        self.assertIn("HX.realEngineVersion", app_js)
        self.assertIn("raw === '0.1.0'", app_js)

    def test_5_studio_1080p_header_layout(self):
        app_css = (ROOT / "hypnomix/app/daw/css/app.css").read_text(encoding="utf-8")
        self.assertIn("minmax(var(--top-h), auto)", app_css)
        self.assertIn("align-content: flex-start;", app_css)

    def test_6_turnaround_m4l_7_presets(self):
        expected = (
            "subtle_groove", "club_build", "dub_throw", "glitch_hop", "trance_lift", "vinyl_dj", "wild_break",
            "classic_snare_roll", "reverse_suck_back", "tape_stop_drop", "echo_throw_randomizer",
            "ping_pong_scatter", "tape_echo_throws", "spiral_echo_riser", "gate_jet_turn", "four_bar_pocket_fill",
        )
        self.assertEqual(TD.PRESET_NAMES, expected)
        preset_ctrls = [c for c in TD.controls() if c["param"] == "preset"]
        self.assertEqual(len(preset_ctrls), 1)
        self.assertEqual(preset_ctrls[0]["cls"], "live.menu")
        enum = preset_ctrls[0]["sat"]["valueof"]["parameter_enum"]
        self.assertEqual(enum[0], "Custom")
        self.assertEqual(len(enum), 17)
        patch = TD.build_patch({"patcher": {
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "text": "plugin~", "numinlets": 2, "numoutlets": 2}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "text": "plugout~", "numinlets": 2, "numoutlets": 2}},
            ],
            "lines": [],
        }})
        self.assertFalse(any(str(b["box"].get("text", "")).startswith("gen~") for b in patch["patcher"]["boxes"]))
        edges = {(l["patchline"]["source"][0], l["patchline"]["destination"][0]) for l in patch["patcher"]["lines"]}
        self.assertIn(("c-preset", "p-in-gate"), edges)
        self.assertIn(("p-in-gate", "p-trig"), edges)
        self.assertIn(("p-unpack", "c-phrase"), edges)
        self.assertIn(("p-unpack", "c-w_repeat"), edges)
        self.assertIn(("p-custom", "c-preset"), edges)

    def test_7_tempo_follower_renamed_in_studio(self):
        mock_js = (ROOT / "hypnomix/app/daw/js/mock.js").read_text(encoding="utf-8")
        self.assertIn("name: 'HypnoMix Tempo Follower'", mock_js)
        self.assertNotIn("name: 'Tempo Follower'", mock_js)


if __name__ == "__main__":
    unittest.main()
