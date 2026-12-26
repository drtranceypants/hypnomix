"""Auto Scenes in a song people played without a click: its sections start on the bar lines of its tempo map."""
import tempfile
import unittest
from pathlib import Path

from tests import played_song as PS
from hypnomix.app import daw_scenes as DS

SECTIONS = [0, 8, 16, 24, 32]                 # where the made-up song changes, in bars of the music


class PlayedSong(unittest.TestCase):
    def song(self, **k):
        tmp = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(tmp.cleanup)
        return PS.write(Path(tmp.name) / "Song", **k)

    def on_the_bars(self, res, starts):
        got = [o["start"] * 60.0 / res["tempo"] for o in res["arrangement_order"]]
        self.assertEqual(len(got), len(SECTIONS), got)
        for sec, bar in zip(got, SECTIONS):
            self.assertLess(abs(sec - starts[bar]), 0.030, f"bar {bar}: {sec:.3f} s, the bar line is at {starts[bar]:.3f} s")
        self.assertLess(abs(res["arrangement_order"][-1]["end"] * 60.0 / res["tempo"] - starts[-1]), 0.030)
        self.assertEqual([o["bars"] for o in res["arrangement_order"]], [8] * 5)
        self.assertEqual([o["start_bar"] for o in res["arrangement_order"]], [b + 2 for b in SECTIONS])

    def test_sections_start_on_the_bar_lines(self):
        for short in (True, False):
            with self.subTest(short_first_bar=short):
                p, starts = self.song(short=short)
                res = DS.detect_unique_scenes(p, use_cache=False)
                self.assertTrue(res["analyzed_audio"], res)
                self.on_the_bars(res, starts)
                self.assertEqual([o["scene_index"] for o in res["arrangement_order"]], [0, 1, 2, 1, 2])
                self.assertEqual([s["name"] for s in res["scenes"]], ["Intro", "Verse", "Chorus"])

    def test_the_clip_layout_alone_gives_the_same_bars(self):
        for short in (True, False):
            with self.subTest(short_first_bar=short):
                p, starts = self.song(short=short)
                self.on_the_bars(DS._detect_from_arrangement(p, None, 120.0, 12), starts)

    def test_the_slices_are_cut_on_the_bar_lines(self):
        p, starts = self.song()
        res = DS.slice_session_scenes(p)
        self.assertTrue(res["ok"], res)
        for s in res["scenes"]:
            bar = s["start_bar"] - 2
            self.assertLessEqual(abs(s["start_sample"] - starts[bar] * PS.SR), 2)
            self.assertLessEqual(abs(s["samples"] - (starts[bar + s["bars"]] - starts[bar]) * PS.SR), 2)
        self.assertEqual({c["beats"] for c in res["clips"]}, {32.0})        # for the launcher: eight bars of four beats
        # scenes the page sends back (its own beats) are cut at the same places
        again = DS.slice_session_scenes(p, scenes=[{"start": s["start"], "end": s["end"], "name": s["name"]} for s in res["scenes"]],
                                        out_dir=p.parent / "again")
        self.assertEqual([(s["bars"], s["start_sample"], s["samples"]) for s in again["scenes"]],
                         [(s["bars"], s["start_sample"], s["samples"]) for s in res["scenes"]])

    def test_markers_name_the_section_they_stand_at(self):
        starts = PS.bar_starts(40)
        p, _ = self.song(markers=[("Hook", starts[16]), ("Story", starts[24]), ("Last hook", starts[32])])
        marks = DS.extract_session_markers(p)
        self.assertEqual([round(m["bar"], 3) for m in marks], [17.0, 25.0, 33.0])
        self.assertIn("Hook", " ".join(s["name"] for s in DS.detect_unique_scenes(p, use_cache=False)["scenes"]))


if __name__ == "__main__":
    unittest.main()
