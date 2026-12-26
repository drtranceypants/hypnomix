"""The HypnoBass sound bank: every sound, clip and DJ chain names real controls and stays inside their range."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HB = ROOT / "native" / "hypnobass"
NEW_SOUNDS = ("Sunburst Acid Roll", "Sunburst Neuro Mid-Rip", "Psy-Dub Round Analog Sub", "Psy-Dub Bubbly Acid",
              "Psy-Dub Spring Tape Siren")


class TestHypnoBassBank(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bank = json.loads((HB / "presets/dist/hb_presets.json").read_text(encoding="utf-8"))
        ui = (HB / "ui/params_gen.js").read_text(encoding="utf-8")
        meta = json.JSONDecoder().raw_decode(ui[ui.index('[\n  {\n    "id": 0'):])[0]
        cls.meta = {m["key"]: m for m in meta}

    def in_range(self, where, key, value):
        self.assertIn(key, self.meta, where)
        m = self.meta[key]
        self.assertTrue(m["min"] <= value <= m["max"], f"{where}: {key} = {value}, allowed {m['min']}..{m['max']}")

    def test_sounds(self):
        names = [(p["pack"], p["name"]) for p in self.bank["presets"]]
        self.assertEqual(len(names), len(set(names)))
        for p in self.bank["presets"]:
            for key, value in p["params"].items():
                self.in_range(p["name"], key, value)

    def test_automation_clips(self):
        ids = [c["id"] for c in self.bank["automationClips"]]
        self.assertEqual(len(ids), len(set(ids)))
        for clip in self.bank["automationClips"]:
            for lane in clip["lanes"]:
                for value in lane["steps"]:
                    self.in_range(clip["name"], lane["param"], value)

    def test_dj_chains(self):
        text = (HB / "presets/djfx_presets.js").read_text(encoding="utf-8")
        chains = re.findall(r'id: "([^"]+)".*?params: \{(.*?)\}', text, re.S)
        self.assertGreater(len(chains), 20)
        self.assertEqual(len(chains), len({c[0] for c in chains}))
        for cid, body in chains:
            for key, value in re.findall(r'"([\w.]+)": (-?[\d.]+)', body):
                self.in_range(cid, key, float(value))

    def test_the_two_copies_of_the_bank_are_the_same(self):
        js = (HB / "presets/dist/hb_presets.js").read_text(encoding="utf-8")
        self.assertEqual(json.JSONDecoder().raw_decode(js[js.index("{"):])[0], self.bank)

    def test_the_app_says_how_many_sounds_there_really_are(self):
        from hypnomix.app import daw_plugins
        n = len(self.bank["presets"])
        text = (HB / "presets/djfx_presets.js").read_text(encoding="utf-8")
        chains = len(re.findall(r'id: "([^"]+)".*?params: \{(.*?)\}', text, re.S))
        card = daw_plugins.NATIVE_PLUGINS["HypnoBass"]
        self.assertEqual(card["presets"], n)
        self.assertIn(f"{n} synth presets, and {chains} DJ FX chains", card["description"])
        store = (ROOT / "hypnomix/store/catalogue.json").read_text(encoding="utf-8")
        self.assertIn(f"{n} synth presets and {chains} DJ FX chains", store)

    @unittest.skipUnless(shutil.which("clang") or shutil.which("cc"), "needs a C compiler")
    def test_the_newest_sounds_are_as_loud_as_the_others_and_do_not_clip(self):
        names = [p["name"] for p in self.bank["presets"]]
        picks = ",".join(str(names.index(n)) for n in NEW_SOUNDS)
        with tempfile.TemporaryDirectory(prefix="hypnomix-hbbank-") as tmp:
            exe = Path(tmp) / "hb_render_wav"
            built = subprocess.run([shutil.which("clang") or shutil.which("cc"), "-std=gnu99", "-O2", f"-I{HB / 'src'}",
                                    str(HB / "tools/hb_render_wav.c"), "-o", str(exe), "-lm"],
                                   capture_output=True, text=True, encoding="utf-8")
            if built.returncode:
                self.skipTest("the renderer does not build with this compiler")
            for style in ("--mpe", "--std"):
                run = subprocess.run([str(exe), str(HB / "presets/dist/hb_presets.json"), "--batch", picks, "--out-dir", tmp,
                                      "--manifest", str(Path(tmp) / "m.json"), style], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(run.returncode, 0, run.stderr)
                rows = re.findall(r"\[\d+\] (.+?)\s*\|.*?Peak:\s*(\S+) dBFS \| RMS:\s*(\S+) dBFS \| DC: (\S+) \| "
                                  r"NonFin: (\d+) \| Clip: (\d+)", run.stdout)
                self.assertEqual([r[0] for r in rows], list(NEW_SOUNDS))
                for name, peak, rms, dc, bad, clip in rows:
                    where = f"{name} {style}"
                    self.assertLess(float(peak), -1.0, where)
                    self.assertTrue(-20.0 < float(rms) < -11.0, f"{where}: {rms}")
                    self.assertLess(abs(float(dc)), 0.001, where)
                    self.assertEqual((bad, clip), ("0", "0"), where)


if __name__ == "__main__":
    unittest.main()
