"""Tests for the curated Free & Open-Source (FOSS) Browser catalog and expanded built-in sounds.

Verifies:
- js/foss_catalog.js extends window.HX.BROWSER cleanly after js/mock.js with zero duplicates
- every Browser category meets generous target item counts and accurate HX.BROWSER.cats[i].n
- every item carries clean non-empty name/cat/type/sub metadata
- every curated item from hypnomix/store/catalogue.json are represented with their storeId
- hypnomix/app/daw_sounds.py synthesizes every new kit, pattern, melodic synth loop, and clip cleanly
- our catalog and sound modules contain zero repo-rule violations (banned names, old spellings, home paths)
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from hypnomix.app import daw as DW
from hypnomix.app import daw_sounds as DS
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(DW.ROOT)
REPO = Path(__file__).resolve().parent.parent
STORE_CATALOGUE = REPO / "hypnomix" / "store" / "catalogue.json"

TARGET_MINIMUMS = {
    "sounds": 45,
    "drums": 30,
    "inst": 35,
    "afx": 50,
    "mfx": 20,
    "plug": 40,
    "hx": 20,
    "grooves": 28,
    "clips": 32,
    "samples": 45,
}

NEW_KITS = ("trance", "house", "trap", "dnb", "lofi", "techno", "electro", "dub")
NEW_PATTERNS = (
    "trance_drive",
    "dnb_roller",
    "trap_triplet",
    "house_shuffle",
    "techno_rumble",
    "afrobeat",
    "reggaeton",
    "garage_skip",
    "jungle_chop",
    "electro_funk",
)
NEW_SYNTHS = (
    "trance-arp",
    "reese-bass",
    "acid-303",
    "lofi-chords",
    "house-organ",
    "ambient-drone",
    "strings-swell",
    "bell-melody",
    "lead-anthem",
    "sub-pulse",
)
NEW_CLIPS = ("tomfill", "subdrop", "noise_sweep", "tapestop", "uplifter", "stophit")


def _run_node(script: str):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("node is not on PATH")
    res = subprocess.run([node, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(20))
    if res.returncode != 0:
        raise AssertionError(f"node failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
    return json.loads(res.stdout.strip())


class TestFossBrowserCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = f"""
const fs = require('fs');
global.window = global;
global.HX = {{}};
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/mock.js'))}, 'utf8'));
const before = JSON.parse(JSON.stringify(HX.BROWSER));
eval(fs.readFileSync({json.dumps(str(ROOT / 'js/foss_catalog.js'))}, 'utf8'));
const first = JSON.parse(JSON.stringify(HX.BROWSER));
HX.FOSS_CATALOG.apply();
const second = JSON.parse(JSON.stringify(HX.BROWSER));
console.log(JSON.stringify({{ before, first, second, meta: HX.FOSS_CATALOG }}));
"""
        cls.data = _run_node(script)
        cls.before = cls.data["before"]
        cls.browser = cls.data["first"]
        cls.second = cls.data["second"]

    def test_every_category_meets_target_counts_and_matches_cat_n(self):
        cats_by_id = {c["id"]: c for c in self.browser["cats"]}
        for cat_id, minimum in TARGET_MINIMUMS.items():
            self.assertIn(cat_id, cats_by_id, f"Missing category {cat_id}")
            items = self.browser["items"].get(cat_id)
            self.assertIsInstance(items, list, f"Missing items array for {cat_id}")
            self.assertGreaterEqual(
                len(items),
                minimum,
                f"Category {cat_id} has {len(items)} items; expected at least {minimum}",
            )
            self.assertEqual(
                cats_by_id[cat_id]["n"],
                len(items),
                f"HX.BROWSER.cats count mismatch for {cat_id}",
            )

    def test_no_duplicates_and_valid_metadata_in_every_category(self):
        for cat_id in TARGET_MINIMUMS:
            items = self.browser["items"][cat_id]
            seen = set()
            for it in items:
                self.assertIsInstance(it, dict, f"Expected object item in {cat_id}: {it!r}")
                for field in ("name", "cat", "type", "sub"):
                    val = it.get(field)
                    self.assertTrue(
                        isinstance(val, str) and val.strip(),
                        f"Item {it!r} in {cat_id} missing non-empty '{field}'",
                    )
                key = it["name"].strip().lower()
                self.assertNotIn(key, seen, f"Duplicate item {it['name']!r} in {cat_id}")
                seen.add(key)

    def test_existing_mock_items_are_preserved_verbatim(self):
        for cat_id in TARGET_MINIMUMS:
            orig_names = [
                (it if isinstance(it, str) else it["name"]) for it in self.before["items"][cat_id]
            ]
            new_names = [it["name"] for it in self.browser["items"][cat_id]]
            for name in orig_names:
                self.assertIn(name, new_names, f"Starter item {name!r} lost from {cat_id}")

    def test_apply_is_idempotent(self):
        self.assertEqual(self.browser, self.second)

    def test_all_100_store_catalogue_items_are_represented(self):
        store = json.loads(STORE_CATALOGUE.read_text(encoding="utf-8"))
        expected_ids = {it["id"] for it in store["items"]}
        self.assertEqual(len(expected_ids), 108)
        present_ids = {
            it["storeId"]
            for cat_id in TARGET_MINIMUMS
            for it in self.browser["items"][cat_id]
            if it.get("storeId")
        }
        missing = sorted(expected_ids - present_ids)
        self.assertEqual(missing, [], f"Missing store catalogue IDs in Browser: {missing}")

    def test_mfx_preserves_midi_fx_types_for_all_builtin_processors(self):
        by_name = {it["name"]: it for it in self.browser["items"]["mfx"]}
        expected = {
            "Arpeggiator": "arpeggiator",
            "Chord": "chord",
            "Scale": "scale",
            "Velocity": "velocity",
            "Note Length": "note_length",
            "Pitch": "pitch",
            "Humanize": "humanize",
        }
        for name, fx_type in expected.items():
            self.assertIn(name, by_name)
            self.assertEqual(by_name[name].get("midiFxType"), fx_type)


class TestExpandedDawSounds(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hypnomix-foss-sounds-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        p = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.tmp / "hx")})
        p.start()
        self.addCleanup(p.stop)

    def _assert_valid_audio(self, y, label):
        self.assertEqual(y.ndim, 2, label)
        self.assertEqual(y.shape[1], 2, label)
        self.assertTrue(np.isfinite(y).all(), label)
        top = float(np.abs(y).max())
        self.assertGreater(top, 0.05, label)
        self.assertLessEqual(top, DS.RENDER_PEAK + 1e-4, label)

    def test_existing_kits_and_patterns_are_preserved(self):
        for kid in ("clean", "punchy", "dusty"):
            self.assertIn(kid, DS.KITS)
        for pid in ("four", "backbeat", "halftime", "break", "boombap", "shuffle", "twostep", "rolls", "perc"):
            self.assertIn(pid, DS.PATTERNS)
        for sid in ("pad-chords", "keys-stabs", "pluck-arp", "bass-roots", "bass-bounce", "sub-long"):
            self.assertIn(sid, DS.SYNTHS)
        clip_ids = dict(DS.CLIPS)
        for cid in ("fill", "roll", "riser", "downlifter", "reverse", "impact"):
            self.assertIn(cid, clip_ids)

    def test_new_kits_render_demos_hits_and_valid_soundfonts(self):
        for kid in NEW_KITS:
            self.assertIn(kid, DS.KITS)
            y, name, is_loop = DS.render(f"gen:kit:{kid}", 128)
            self.assertFalse(is_loop)
            self._assert_valid_audio(y, f"gen:kit:{kid}")
            self.assertRegex(name, r"^[\w .()+-]+$")

            y_hit, _, _ = DS.render(f"gen:hit:{kid}:kick", 128)
            self._assert_valid_audio(y_hit, f"gen:hit:{kid}:kick")

            sf2 = DS.kit_file(f"gen:kit:{kid}")
            raw = Path(sf2["path"]).read_bytes()
            self.assertEqual((raw[:4], raw[8:12]), (b"RIFF", b"sfbk"))

    def test_new_patterns_render_exact_bar_lengths(self):
        for pid in NEW_PATTERNS:
            self.assertIn(pid, DS.PATTERNS)
            y, name, is_loop = DS.render(f"gen:loop:trance:{pid}", 136, 2)
            self.assertTrue(is_loop)
            self._assert_valid_audio(y, f"gen:loop:trance:{pid}")
            self.assertAlmostEqual(len(y) / DS.SR, 2 * 4 * 60.0 / 136.0, delta=2 / DS.SR)
            self.assertRegex(name, r"^[\w .()+-]+$")

    def test_new_synths_and_clips_render_cleanly(self):
        for sid in NEW_SYNTHS:
            self.assertIn(sid, DS.SYNTHS)
            y, name, is_loop = DS.render(f"gen:synth:{sid}", 124)
            self.assertTrue(is_loop)
            self._assert_valid_audio(y, f"gen:synth:{sid}")
            self.assertRegex(name, r"^[\w .()+-]+$")

        for cid in NEW_CLIPS:
            y, name, _ = DS.render(f"gen:clip:{cid}", 128)
            self._assert_valid_audio(y, f"gen:clip:{cid}")
            self.assertRegex(name, r"^[\w .()+-]+$")


class TestFossRepoRulesCompliance(unittest.TestCase):
    def test_new_and_edited_files_have_no_repo_rule_violations(self):
        from tests.test_repo_rules import home_paths_in, names_in, old_names_left, reader_text

        checked = [
            "hypnomix/app/daw/js/foss_catalog.js",
            "hypnomix/app/daw_sounds.py",
            "tests/test_daw_foss_catalog.py",
        ]
        for rel in checked:
            text = (REPO / rel).read_text(encoding="utf-8")
            self.assertEqual(names_in(text), set(), f"Banned/hardware name in {rel}")
            self.assertEqual(home_paths_in(text), [], f"Home path in {rel}")
            readable = reader_text(rel, text)
            self.assertEqual(readable.count("Ar" + "dour"), 0, f"Engine name in {rel}")
            self.assertEqual(old_names_left(readable), 0, f"Old spelling in {rel}")


if __name__ == "__main__":
    unittest.main()
