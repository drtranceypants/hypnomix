"""The effects a style puts on the tracks a song has: only devices of the app, only controls they really have."""
import json
import unittest
from pathlib import Path

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_track_fx as TF

PARTS = {"bass", "drums", "guitar", "keys_pad", "strings", "vocals"}
CONTROLS = json.loads((Path(__file__).parent / "fixtures" / "device_controls_0.6.2.json").read_text(encoding="utf-8"))   # read from the engine
ALL = [{"name": name, "pluginId": plugin_id} for name, plugin_id in TF.DEVICES.values()]


class Styles(unittest.TestCase):
    def test_every_style_has_every_part(self):
        self.assertEqual(set(TF.STYLES), set(DR.GENRE_PROFILES))
        for genre, parts in TF.STYLES.items():
            self.assertEqual(set(parts), PARTS, genre)

    def test_every_control_is_one_the_device_has_and_within_its_range(self):
        for genre in TF.STYLES:
            for part in PARTS:
                for ins in TF.inserts(genre, part, [], ALL):
                    have = CONTROLS[ins["pluginId"]]
                    for p in ins["params"]:
                        self.assertIn(p["match"], have, f"{genre} {part} {ins['plugin_name']}")
                        low, high = have[p["match"]]
                        self.assertTrue(low <= p["value"] <= high, f"{genre} {part} {ins['plugin_name']} {p}")
                    if "level" in ins:
                        self.assertEqual([ins["level"]["min"], ins["level"]["max"]], have[ins["level"]["match"]])

    def test_a_chain_is_short_and_exactly_one_control_sets_its_level(self):
        for genre in TF.STYLES:
            for part in PARTS:
                chain = TF.inserts(genre, part, [], ALL)
                own = [i for i in chain if not ("level" in i and len(i["params"]) == 1)]
                self.assertTrue(1 <= len(own) <= 2, f"{genre} {part}")
                self.assertEqual(sum("level" in i for i in chain), 1, f"{genre} {part}")

    def test_the_level_control_starts_at_what_a_wet_mix_takes_away(self):
        room = TF.inserts("jazz", "strings", [], ALL)                  # a room at 15 %: the dry sound is at 85 %, 1.4 dB less
        self.assertEqual([i["plugin_name"] for i in room], ["Hypnomix Reverb", "Hypnomix Utility"])
        self.assertEqual(room[1]["params"], [{"match": "Gain", "value": 1.4}])

    def test_a_device_that_is_missing_or_already_there_is_left_out(self):
        names = lambda chain: [i["plugin_name"] for i in chain]
        self.assertEqual(names(TF.inserts("rock", "drums", [], ALL)), ["HypnoMix Drum Buss", "Hypnomix Reverb"])
        self.assertEqual(names(TF.inserts("rock", "drums", ["hypnomix reverb"], ALL)), ["HypnoMix Drum Buss"])
        no_reverb = [p for p in ALL if "reverb" not in p["pluginId"]]
        self.assertEqual(names(TF.inserts("rock", "drums", [], no_reverb)), ["HypnoMix Drum Buss"])
        self.assertEqual(TF.inserts("rock", "drums", [], []), [])
        self.assertEqual(TF.inserts("jazz", "strings", ["Hypnomix Reverb"], ALL), [])      # not a Utility on its own

    def test_asking_twice_gives_the_same_settings(self):
        self.assertEqual(TF.inserts("dubstep", "keys_pad", [], ALL), TF.inserts("dubstep", "keys_pad", [], ALL))


class Roles(unittest.TestCase):
    def test_what_people_call_their_tracks(self):
        for name, role in (("Drums", "drums"), ("Keys", "keys_pad"), ("Vocals", "vocals"), ("Lead Vocal", "vocals"), ("Harmonies", "vocals"),
                           ("Bass Drum", "drums"), ("Bass", "bass"), ("808", "bass"), ("Gtr L", "guitar"), ("Violins", "strings"),
                           ("Overheads", "drums"), ("Rhodes", "keys_pad"), ("Track 7", "other"), ("", "other"), ("Embassy", "other")):
            self.assertEqual(TF.role_of(name), role, name)


class Plan(unittest.TestCase):
    def test_a_track_the_name_of_which_says_nothing_is_treated_as_keys(self):
        plan = DR.build_track_fx_transform_plan({"genre": "house", "available_plugins": ALL, "tracks": [{"id": "3", "name": "Track 7", "kind": "audio"}]})
        if plan["tracks_transformed"]:
            self.assertEqual(plan["tracks_transformed"][0]["inserts"], TF.inserts("house", "keys_pad", [], ALL))


if __name__ == "__main__":
    unittest.main()
