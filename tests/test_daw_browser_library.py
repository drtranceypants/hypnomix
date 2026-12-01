"""Tests for the enriched built-in / free starter library in the HypnoMix Studio Browser.

Verifies that:
- every Browser folder (afx, mfx, inst, drums, sounds, grooves, clips, samples) is registered
  in HX.BROWSER.cats with accurate item counts
- every required built-in / free / open-source starter item is present with clean cat/type/sub tags
- live.js does not wipe built-in catalog items when the engine connects
- browser.js supports grooves icon and searches object-shaped catalog items cleanly
"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from hypnomix.app import daw as DW

ROOT = Path(DW.ROOT)

REQUIRED_AFX = [
    "ACE EQ",
    "ACE Compressor",
    "ACE Reverb",
    "ACE Delay",
    "ACE High/Low Pass",
    "ACE Expander",
    "ACE Inline Scope",
    "The Entrancer",
    "HypnoMix Turnaround",
    "HypnoMix Tempo Follower",
    "Utility",
    "Saturator",
    "Chorus",
    "Phaser",
    "Limiter",
    "Auto Filter",
]

REQUIRED_MFX = [
    "Arpeggiator",
    "Chord",
    "Scale",
    "Velocity",
    "Note Length",
    "Pitch",
    "Humanize",
]

REQUIRED_INST = [
    "General MIDI Synth",
    "Reasonable Synth",
    "ACE Fluid Synth",
    "Surge XT",
    "Dexed",
    "OB-Xd",
    "Odin 2",
    "sfizz",
    "Decent Sampler",
]

REQUIRED_DRUMS = [
    "AVL Drumkits · Black Pearl",
    "AVL Drumkits · Red Zeppelin",
    "AVL Drumkits · Blonde Bop",
    "808 Kit",
    "909 Kit",
    "Acoustic Boom-Bap",
    "Lo-Fi Dusty Kit",
    "Perc & Shakers",
]

REQUIRED_GROOVES = [
    "MPC 16-Swing 54%",
    "MPC 16-Swing 58%",
    "MPC 16-Swing 62%",
    "Triplet Shuffle",
    "Laid-Back Pocket",
    "Pushing Drive",
    "Dilla Feel",
]

CATEGORIZED_FOLDERS = ["afx", "inst", "drums", "sounds", "grooves", "clips", "samples"]


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=20)
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


class TestDawBrowserLibrary(unittest.TestCase):
    def _load_browser(self):
        script = f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mock.js'))}, 'utf8'));
console.log(JSON.stringify(HX.BROWSER));
"""
        return _run_node(script)

    def test_all_folders_registered_with_accurate_counts(self):
        browser = self._load_browser()
        cats_by_id = {c["id"]: c for c in browser["cats"]}
        for folder in ["sounds", "drums", "inst", "afx", "mfx", "plug", "grooves", "clips", "samples"]:
            self.assertIn(folder, cats_by_id, f"Missing category {folder} in HX.BROWSER.cats")
            self.assertIn(folder, browser["items"], f"Missing items list for {folder}")
            self.assertEqual(
                cats_by_id[folder]["n"],
                len(browser["items"][folder]),
                f"Category count mismatch for {folder}",
            )

    def test_required_builtin_and_free_items_present(self):
        browser = self._load_browser()
        names_of = lambda folder: [
            it if isinstance(it, str) else it["name"] for it in browser["items"][folder]
        ]
        for expected in REQUIRED_AFX:
            self.assertIn(expected, names_of("afx"))
        for expected in REQUIRED_MFX:
            self.assertIn(expected, names_of("mfx"))
        for expected in REQUIRED_INST:
            self.assertIn(expected, names_of("inst"))
        for expected in REQUIRED_DRUMS:
            self.assertIn(expected, names_of("drums"))
        for expected in REQUIRED_GROOVES:
            self.assertIn(expected, names_of("grooves"))
        self.assertGreaterEqual(len(browser["items"]["sounds"]), 10)
        self.assertGreaterEqual(len(browser["items"]["clips"]), 6)
        self.assertGreaterEqual(len(browser["items"]["samples"]), 8)

    def test_categorized_folders_have_clean_cat_type_and_sub_tags(self):
        browser = self._load_browser()
        for folder in CATEGORIZED_FOLDERS:
            items = browser["items"][folder]
            self.assertTrue(len(items) > 0, f"Folder {folder} is empty")
            for it in items:
                self.assertIsInstance(it, dict, f"Expected categorized object in {folder}: {it!r}")
                for field in ("name", "cat", "type", "sub"):
                    self.assertTrue(
                        isinstance(it.get(field), str) and it[field].strip(),
                        f"Item {it!r} in {folder} missing non-empty '{field}'",
                    )

    def test_live_js_preserves_builtin_catalog_on_connect(self):
        live_src = (ROOT / "js/live.js").read_text(encoding="utf-8")
        mock_only_block = live_src.split("MOCK_ONLY = [", 1)[1].split("];", 1)[0]
        for preserved in ("'sounds'", "'drums'", "'clips'", "'samples'", "'grooves'", "'afx'", "'mfx'", "'inst'"):
            self.assertNotIn(preserved, mock_only_block, f"live.js MOCK_ONLY should not wipe {preserved}")
        self.assertIn("mergeBuiltin(mockItems.afx, fx)", live_src)
        self.assertIn("mergeBuiltin(mockItems.inst, inst)", live_src)

    def test_browser_js_handles_grooves_icon_and_object_search(self):
        browser_src = (ROOT / "js/browser.js").read_text(encoding="utf-8")
        self.assertIn("grooves:", browser_src)
        self.assertIn("it._cat", browser_src)
        self.assertIn("(it.cat || '')", browser_src)


if __name__ == "__main__":
    unittest.main()
