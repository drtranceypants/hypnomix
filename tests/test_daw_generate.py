"""Tests for HypnoDAW's discrete opt-in Generative Music Mode (/api/daw/generate)."""
import unittest
from pathlib import Path

from hypnomix.app import daw_generate as DG

DAW_DIR = Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "daw"


class GenerativeMusicBackendTests(unittest.TestCase):
    def test_status_reports_midi_ready_and_all_styles(self):
        st = DG.get_status()
        engines = {e["id"]: e for e in st["engines"]}
        self.assertIn("midi", engines)
        self.assertTrue(engines["midi"]["ready"])
        self.assertTrue(all(e["ready"] for e in st["engines"]))      # a model that is not here is not offered
        # Lyria stays hidden until a real Gemini/Lyria audio call is wired in.
        self.assertNotIn("lyria", engines)
        self.assertGreaterEqual(len(st["styles"]), 8)
        self.assertGreaterEqual(len(st["instruments"]), 8)
        self.assertEqual(len(st["roots"]), 12)

    def test_full_song_generation_returns_three_four_stem_takes_in_scale(self):
        res = DG.generate({
            "mode": "song",
            "engine": "midi",
            "style": "indie",
            "root": "A",
            "scale": "Minor",
            "bpm": 96,
            "bars": 8,
            "prompt": "warm midnight indie groove",
        })
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["takes"]), 3)
        allowed_pcs = {(9 + iv) % 12 for iv in DG.SCALES["Minor"]}
        for take in res["takes"]:
            self.assertEqual(take["bars"], 8)
            self.assertEqual(take["root"], "A")
            self.assertEqual(take["scale"], "Minor")
            self.assertEqual(len(take["tracks"]), 4)
            self.assertEqual(len(take["chords"]), 8)
            for tr in take["tracks"]:
                self.assertGreater(len(tr["notes"]), 0)
                for n in tr["notes"]:
                    self.assertGreaterEqual(n["start"], 0.0)
                    self.assertLess(n["start"], 32.0)
                    self.assertGreater(n["dur"], 0.0)
                    self.assertGreaterEqual(n["vel"], 1)
                    self.assertLessEqual(n["vel"], 127)
                    if tr["instrument"] != "drums":
                        self.assertIn(n["pitch"] % 12, allowed_pcs, f"{tr['instrument']} note {n['pitch']} out of A Minor")

    def test_add_matching_instrument_part_mode(self):
        res = DG.generate({
            "mode": "part",
            "instrument": "bass",
            "style": "house",
            "root": "F#",
            "scale": "Dorian",
            "bpm": 124,
            "bars": 4,
        })
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["takes"]), 3)
        allowed_pcs = {(6 + iv) % 12 for iv in DG.SCALES["Dorian"]}
        for take in res["takes"]:
            self.assertEqual(len(take["tracks"]), 1)
            tr = take["tracks"][0]
            self.assertEqual(tr["instrument"], "bass")
            self.assertGreater(len(tr["notes"]), 0)
            for n in tr["notes"]:
                self.assertIn(n["pitch"] % 12, allowed_pcs)

    def test_uninstalled_audio_engine_falls_back_gracefully_with_note(self):
        res = DG.generate({
            "mode": "part",
            "engine": "ace-step",
            "instrument": "pad",
            "root": "C",
            "scale": "Major",
            "bars": 4,
        })
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["takes"]), 3)
        self.assertEqual(res["engine"], "midi")

    def test_discrete_opt_in_default_off_in_frontend(self):
        html = (DAW_DIR / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="tabCreate" hidden', html)
        self.assertIn('id="viewCreate"', html)
        self.assertIn('src="js/create.js"', html)
        settings_js = (DAW_DIR / "js" / "settings.js").read_text(encoding="utf-8")
        self.assertIn("stGenerativeMusic", settings_js)
        self.assertIn("Generative Music Mode", settings_js)
        app_js = (DAW_DIR / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("HX.getGenerativeMode", app_js)
        self.assertIn("HX.setGenerativeMode", app_js)
        self.assertIn("get('generativeMusicMode', false)", app_js)
        for name in ("settings.js", "gen_sidebar.js"):
            js = (DAW_DIR / "js" / name).read_text(encoding="utf-8")
            for model in ("Stable Audio", "MusicGen", "MIDI-LLM", "TangoFlux", "local_ai_audio"):
                self.assertNotIn(model, js, name)               # models this build does not have are not offered
        create_js = (DAW_DIR / "js" / "create.js").read_text(encoding="utf-8")
        self.assertIn("HX.mountCreate", create_js)
        self.assertIn("HX.openAiPartModal", create_js)


if __name__ == "__main__":
    unittest.main()
