"""The HypnoBass sound bank: every sound, clip and DJ chain names real controls and stays inside their range."""
import json
import re
import unittest
from pathlib import Path

HB = Path(__file__).resolve().parents[1] / "native" / "hypnobass"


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


if __name__ == "__main__":
    unittest.main()
