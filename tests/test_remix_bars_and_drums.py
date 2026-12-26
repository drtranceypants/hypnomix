"""What a remix hears of the drums, and on which bars its sections sit."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

import numpy as np

from hypnomix.app import daw_remix as DR
from hypnomix.session.part_levels import section_bars
from hypnomix.studio.audio_to_midi import drum_hits
from tests import _timeouts

ROOT = Path(__file__).resolve().parent.parent
SR = 22050


def _kick(level=0.9):
    t = np.arange(int(0.35 * SR)) / SR
    return level * np.sin(2 * np.pi * np.cumsum(48 + 120 * np.exp(-t * 38)) / SR) * np.exp(-t * 9)


def _snare(level=0.6, seed=1):
    t = np.arange(int(0.22 * SR)) / SR
    noise = np.random.default_rng(seed).standard_normal(t.size)
    return level * (0.5 * noise * np.exp(-t * 22) + 0.5 * np.sin(2 * np.pi * 185 * t) * np.exp(-t * 30))


def _hat(level=0.12, seed=2):
    t = np.arange(int(0.05 * SR)) / SR
    return level * np.diff(np.random.default_rng(seed).standard_normal(t.size), prepend=0) * np.exp(-t * 85)


def _play(hits, seconds):
    y = np.zeros(int(seconds * SR) + SR)
    for at, sound in hits:
        i = int(at * SR)
        y[i:i + sound.size] += sound
    return y


class DrumReader(unittest.TestCase):
    def near(self, found, wanted, what, tolerance=0.03):
        self.assertEqual(len(found), len(wanted), f"{what}: heard {[round(x, 2) for x in found]}")
        for f, w in zip(found, wanted):
            self.assertAlmostEqual(f, w, delta=tolerance, msg=what)

    def test_the_demo_songs_kit_is_heard_as_it_is_played(self):
        from hypnomix.studio import demo
        heard = drum_hits(demo.drums(np.random.default_rng(7)), demo.SR)
        # kick on 1 and 3 and once more in every second bar, snare on 2 and 4, hats on every eighth; 16 bars
        self.assertEqual({k: len(v) for k, v in heard.items()}, {"kicks": 40, "snares": 32, "hats": 128})
        for bar in range(16):
            beats = [(t / demo.BEAT) % 4 for t in heard["snares"][2 * bar:2 * bar + 2]]
            self.assertAlmostEqual(beats[0], 1.0, delta=0.2)
            self.assertAlmostEqual(beats[1], 3.0, delta=0.2)

    def test_quiet_kicks_after_a_loud_first_one_count(self):
        at = [i * 0.5 for i in range(16)]
        heard = drum_hits(_play([(t, _kick(0.95 if i == 0 else 0.45)) for i, t in enumerate(at)], 8), SR)
        self.near(heard["kicks"], at, "kicks")
        self.assertEqual(heard["snares"], [], "a kick alone is no snare")

    def test_a_snare_on_top_of_a_kick_is_both(self):
        beats = [i * 0.5 for i in range(16)]
        hits = [(t, _kick()) for t in beats] + [(t, _snare()) for t in beats[1::2]]
        heard = drum_hits(_play(hits, 8), SR)
        self.near(heard["kicks"], beats, "kicks")
        self.near(heard["snares"], beats[1::2], "snares")

    def test_ghost_notes_are_no_snares_to_write_on(self):
        beats = [i * 0.5 for i in range(16)]
        hits = ([(t, _kick()) for t in beats[::2]] + [(t, _snare()) for t in beats[1::2]]
                + [(t + 0.25, _snare(0.12, 5)) for t in beats[1::2]] + [(t, _hat()) for t in beats])
        heard = drum_hits(_play(hits, 8), SR)
        self.near(heard["snares"], beats[1::2], "snares")

    def test_a_clip_of_one_drum_alone_has_no_other_drum_in_it(self):
        def alone(sound):
            heard = drum_hits(_play([(k * 0.5, sound) for k in range(8)], 4), SR)
            return tuple(len(heard[v]) for v in ("kicks", "snares", "hats"))
        self.assertEqual(alone(_kick())[:2], (8, 0))
        self.assertEqual(alone(_snare())[:2], (0, 8), "a snare's body is not a kick")
        self.assertEqual(alone(_hat()), (0, 0, 8), "a hi-hat's rattle is not a snare")

    def test_silence_and_a_held_note_have_no_drums(self):
        self.assertEqual(drum_hits(np.zeros(SR), SR), {"kicks": [], "snares": [], "hats": []})
        t = np.arange(4 * SR) / SR
        held = drum_hits(0.4 * np.sin(2 * np.pi * 220 * t) * np.minimum(1, t / 0.2) * np.minimum(1, (t[-1] - t) / 0.2), SR)
        self.assertLessEqual(len(held["kicks"]) + len(held["snares"]), 1)


class BesideADrummer(unittest.TestCase):
    def test_hats_lead_into_the_drop_where_the_roll_was(self):
        sections = [{"role": "buildup", "start_bar": 0, "end_bar": 2}, {"role": "drop", "start_bar": 2, "end_bar": 4}]
        roll = [{"pitch": 38, "start": i * 0.25, "dur": 0.1, "vel": 100} for i in range(32)]
        drop = [{"pitch": p, "start": 8.0 + b, "dur": 0.2, "vel": 100} for b in range(8) for p in (42, 38 if b % 2 else 36)]
        hat_in = [{"pitch": 42, "start": 0.0, "dur": 0.1, "vel": 60}]
        out = DR._light_beat(roll + drop + hat_in, sections)
        before = [n for n in out if n["start"] < 8.0]
        self.assertEqual({n["pitch"] for n in before}, {42}, "no roll over the drummer")
        steps = [n for n in before if n["start"] >= 4.0]
        self.assertGreaterEqual(len(steps), 5)
        self.assertGreater(steps[-1]["vel"], steps[0]["vel"], "they rise")
        self.assertLess(max(n["start"] for n in before), 7.0 + 1e-6, "the last beat before the drop stays open")
        self.assertEqual([n["start"] for n in out], sorted(n["start"] for n in out))
        self.assertTrue(all(n["vel"] < 100 for n in out if n["pitch"] in (36, 38)), "kick and snare only lean on theirs")

    def test_a_build_up_without_a_beat_stays_without_one(self):
        sections = [{"role": "buildup", "start_bar": 0, "end_bar": 2}, {"role": "drop", "start_bar": 2, "end_bar": 4}]
        self.assertEqual(DR._light_beat([{"pitch": 38, "start": 1.0, "dur": 0.1, "vel": 100}], sections), [])


class SectionBars(unittest.TestCase):
    def test_both_ways_to_count(self):
        ours = {"start_bar": 4, "end_bar": 8, "bars": 4, "start_beat": 16.0, "end_beat": 32.0}
        ruler = {"start_bar": 5, "end_bar": 8, "bars": 4, "start_beat": 16.0, "end_beat": 32.0}
        by_hand = {"start_bar": 5, "end_bar": 8}
        for section in (ours, ruler, by_hand):
            self.assertEqual(section_bars(section), (4, 8), section)
        self.assertEqual(section_bars({"start_beat": 8, "bars": 2}), (2, 4))
        self.assertEqual(section_bars({}), (0, 4))
        self.assertEqual(section_bars({"start_bar": 3, "end_bar": 1}), (2, 3), "never empty")

    def test_every_arrangement_counts_the_same_way(self):
        song = [{"role": r, "label": r.title(), "start_bar": a, "end_bar": b, "bars": b - a, "start_beat": a * 4.0,
                 "end_beat": b * 4.0, "energy": e}
                for r, a, b, e in (("intro", 0, 4, .3), ("verse", 4, 12, .5), ("buildup", 12, 16, .7), ("drop", 16, 28, 1.0),
                                   ("outro", 28, 32, .3))]
        for asked in ({"structure_mode": "keep_structure"}, {"structure_mode": "rearrange_structure"},
                      {"structure_mode": "club_extended"}, {"structure_mode": "keep_structure", "add_buildups": False},
                      {"structure_mode": "rearrange_structure", "length_mode": "shorter"},
                      {"structure_mode": "rearrange_structure", "length_mode": "longer"}):
            with self.subTest(asked):
                plan = DR.build_remix(dict({"genre": "house", "bpm": 120, "bars": 32, "sections": [dict(s) for s in song]}, **asked))
                self.assertTrue(plan["ok"], plan)
                at = 0
                for s in plan["sections"]:
                    self.assertEqual((s["start_bar"], s["start_beat"]), (at, at * 4), s)
                    self.assertEqual((s["bars"], s["end_beat"]), (s["end_bar"] - s["start_bar"], s["end_bar"] * 4), s)
                    self.assertEqual(section_bars(s), (s["start_bar"], s["end_bar"]))
                    at = s["end_bar"]
                self.assertEqual(at, plan["bars"])

    def test_a_list_by_hand_keeps_its_bars_and_names(self):
        by_hand = [{"name": "Verse", "role": "verse", "start_bar": 1, "end_bar": 8, "bars": 8},
                   {"name": "Big Chorus", "role": "chorus", "start_bar": 9, "end_bar": 16, "bars": 8}]
        no_length = [{k: v for k, v in s.items() if k != "bars"} for s in by_hand]
        from_zero = [dict(by_hand[0], start_bar=0, end_bar=8), dict(by_hand[1], start_bar=8, end_bar=16)]
        for rows in (by_hand, no_length, from_zero):
            got = DR._normalize_sections(rows, 16)
            self.assertEqual([(s["label"], s["start_bar"], s["end_bar"], s["start_beat"]) for s in got],
                             [("Verse", 0, 8, 0.0), ("Big Chorus", 8, 16, 32.0)], rows)

    def test_the_levels_change_on_the_sections_own_bars(self):
        from hypnomix.session import part_levels as PL
        self.assertEqual(PL._sections([{"label": "Verse", "start_bar": 0, "end_bar": 4, "start_beat": 0.0, "end_beat": 16.0},
                                       {"label": "Drop", "start_bar": 4, "end_bar": 8, "start_beat": 16.0, "end_beat": 32.0}], 8),
                         [("Verse", 0, 4), ("Drop", 4, 8)])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_page_counts_like_the_server(self):
        rows = [{"start_bar": 4, "end_bar": 8, "bars": 4, "start_beat": 16.0, "end_beat": 32.0, "label": "Verse"},
                {"start_bar": 5, "end_bar": 8, "bars": 4, "start_beat": 16.0, "end_beat": 32.0, "name": "Chorus"},
                {"start_bar": 5, "end_bar": 8, "role": "drop"}, {"start_beat": 8, "bars": 2}, {}, {"start_bar": 3, "end_bar": 1}]
        js = ("global.window = {}; require(process.argv[1]);"
              "console.log(JSON.stringify(JSON.parse(process.argv[2]).map((s, i) => window.HX.songParts.section(s, i))));")
        out = subprocess.run(["node", "-e", js, str(ROOT / "hypnomix/app/daw/js/song_parts.js"), json.dumps(rows)],
                             capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(60))
        self.assertEqual(out.returncode, 0, out.stderr)
        got = json.loads(out.stdout)
        self.assertEqual([(g["first"], g["first"] + g["bars"]) for g in got], [section_bars(r) for r in rows])
        self.assertEqual([(g["from"], g["to"]) for g in got], [(a * 4, b * 4) for a, b in map(section_bars, rows)])
        self.assertEqual([g["name"] for g in got], ["Verse", "Chorus", "Drop", "Section 4", "Section 5", "Section 6"])


if __name__ == "__main__":
    unittest.main()
