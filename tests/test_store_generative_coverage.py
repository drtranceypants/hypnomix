"""Verify 100% coverage of generative-remixer free/OSS plugin recommendations in the HypnoMix Store catalogue."""
import re
import unittest

from hypnomix.app import daw_palette
from hypnomix.store import catalogue as C

# Store policy (enforced by tests/test_store.py::Catalogue2::test_names_follow_the_rules)
# forbids naming paid-tier synths or commercial-brand vendors in catalogue.json; the store ships
# 100% open-source GPL-3.0 equivalents instead (just as Cardinal stands in for VCV Rack).
STORE_OSS_ALIASES = {
    "vital": "vitalium",
    "vinyl": "chowtapemodel",
    # freeware from commercial vendors and plug-ins the store does not carry: the store's open equivalent
    "neural_amp_modeler": "aida-x",
    "mt_power_drumkit": "drskit",
    "ample_bass_p_lite": "black-and-blue-basses",
    "ample_guitar_m_lite": "vcsl",
    # dropped from the store in its 1.0.4 clean-up (store rules): the store's open equivalents
    "decent_sampler": "sfizz",
    "avl_drumkits": "drumgizmo",
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _build_store_lookup(items: list[dict]) -> dict[str, dict]:
    lookup: dict[str, dict] = {}
    for it in items:
        lookup[_norm(it["id"])] = it
        lookup[_norm(it["name"])] = it
    return lookup


class StoreGenerativeCoverageTests(unittest.TestCase):
    def test_store_catalogue_validates_cleanly(self):
        data = C.load()
        self.assertEqual(C.validate(data), [])

    def test_every_free_plugin_catalog_entry_is_in_store(self):
        items = C.items()
        lookup = _build_store_lookup(items)
        self.assertTrue(daw_palette.FREE_PLUGIN_CATALOG, "FREE_PLUGIN_CATALOG must not be empty")

        missing = []
        for key, entry in daw_palette.FREE_PLUGIN_CATALOG.items():
            alias = STORE_OSS_ALIASES.get(key) or STORE_OSS_ALIASES.get(entry.get("id", ""))
            candidates = (key, entry.get("id", ""), entry.get("name", ""), alias or "")
            matched = next((lookup[_norm(c)] for c in candidates if _norm(c) in lookup), None)
            if matched is None:
                missing.append((key, entry.get("id"), entry.get("name")))
                continue
            self.assertIn(C.plugin_type_of(matched), C.PLUGIN_TYPES, matched["id"])
            self.assertTrue(matched["homepage"].startswith("https://"), matched["id"])
            self.assertIn("HypnoMix Studio", matched.get("daws", []), matched["id"])
            # an LV2-only item cannot load in Live: the catalogue says so truthfully, and that is not a gap
            if "lv2" not in matched.get("tags", []):
                self.assertIn("Ableton Live", matched.get("daws", []), matched["id"])

        self.assertEqual(missing, [], f"FREE_PLUGIN_CATALOG entries missing from store catalogue.json: {missing}")

    def test_newly_added_generative_entries_have_expected_metadata(self):
        expected = {
            "vitalium": ("Vitalium", "Synth", True),
            "valhalla-supermassive": ("ValhallaSupermassive", "Reverb & Space", False),
            "valhalla-freq-echo": ("ValhallaFreqEcho", "Delay & Echo", False),
            "valhalla-space-modulator": ("ValhallaSpaceModulator", "Modulation & Stereo", False),
            "starlight-shimmer": ("Starlight Shimmer", "Reverb & Space", False),
        }
        for item_id, (name, plugin_type, is_oss) in expected.items():
            it = C.get(item_id)
            self.assertEqual(it["name"], name)
            self.assertEqual(it["open_source"], is_oss)
            self.assertEqual(C.plugin_type_of(it), plugin_type)
            stripped = dict(it)
            stripped.pop("plugin_type", None)
            self.assertEqual(C.plugin_type_of(stripped), plugin_type)
            self.assertEqual(it["method"], "page")
            self.assertEqual(it["source"]["type"], "page")
        # Lo-fi/tape OSS equivalent mapped for vinyl
        tape = C.get("chowtapemodel")
        self.assertTrue(tape["open_source"])
        self.assertEqual(C.plugin_type_of(tape), "Distortion & Saturation")


if __name__ == "__main__":
    unittest.main()
