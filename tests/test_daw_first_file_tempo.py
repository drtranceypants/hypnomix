"""The tempo of the first files dropped into an empty song (app/daw_tempo_map.py: handle_first_file, _choose_best_first_file,
_click_of), with small synthetic recordings made here: drums at 96 quarter notes a minute, a click, a pad.

Stems recorded to a click must give a steady 96 and bar 1 on the first kick; drums that drag a little keep following
the drummer unless another part of the song keeps one tempo (session/tempo_grid.py on_click), and a file that starts exactly
on a beat starts on a bar line (on_bar_one). The pure bar and beat logic is in test_tempo_grid.py."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_tempo_map as TM

SR = 22050
BPM = 96.0
BEAT = 60.0 / BPM


def hit(kind, n):
    t = np.arange(n) / SR
    if kind == "kick":
        return np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 40)) * t) * np.exp(-t * 18)
    noise = np.random.default_rng(1).standard_normal(n)
    return noise * np.exp(-t * (22 if kind == "snare" else 90)) * (0.7 if kind == "snare" else 0.25)


def drums(seconds, lead=0.0, late=None, parts=("kick", "snare", "hat")):
    """Kick on 1 and 3, snare on 2 and 4, hats on the eighths. `late(k)` is how late the k-th eighth is played, in seconds."""
    y = np.zeros(int((seconds + lead) * SR) + SR)
    n, t, beat = int(0.25 * SR), lead, 0
    while t < seconds + lead - 0.3:
        for half in (0, 1):
            at = t + half * BEAT / 2 + (late(beat * 2 + half) if late else 0.0)
            kind = ("kick" if beat % 4 in (0, 2) else "snare") if half == 0 else "hat"
            if kind in parts:
                s = int(at * SR)
                y[s:s + n] += hit(kind, n)
        t, beat = t + BEAT, beat + 1
    return (y / np.max(np.abs(y)) * 0.8).astype("float32")


def clicks(bpm, seconds):
    """A click on every beat, a higher one on every fourth."""
    y = np.zeros(int(seconds * SR) + SR)
    n, step = int(0.03 * SR), 60.0 / bpm
    for i in range(int((seconds - 0.1) / step)):
        f = 1800 if i % 4 == 0 else 1200
        s = int(i * step * SR)
        y[s:s + n] += np.sin(2 * np.pi * f * np.arange(n) / SR) * np.exp(-np.arange(n) / SR * 150)
    return (y * 0.8).astype("float32")


def drags(k):
    """The drummer drags by 60 ms through eight bars in the middle."""
    return 0.06 if 48 <= k < 80 else 0.0


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-firstfile-")
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name).resolve()

    def wav(self, name, data):
        p = self.dir / name
        sf.write(str(p), data, SR)
        return p

    def first(self, *files, **more):
        body = {"paths": [str(p) for p in files]} if len(files) > 1 else {"path": str(files[0])}
        return TM.handle_first_file({**body, **more})


class SteadyStems(Base):
    def test_drums_recorded_to_a_click_give_a_steady_96_with_bar_one_at_the_start(self):
        out = self.first(self.wav("drums.wav", drums(26)))
        self.assertEqual((out["bpm"], out["steady"], out["mode"], out["meter"]), (96.0, True, "steady", [4, 4]))
        self.assertAlmostEqual(out["bar1_s"], 0.0, delta=0.02)
        self.assertEqual(out["wander_pct"], 0.0)

    def test_the_map_for_the_engine_has_one_tempo_and_one_meter(self):
        out = self.first(self.wav("drums.wav", drums(26)))
        self.assertEqual(len(out["daw_points"]), 1)
        self.assertEqual((out["daw_points"][0]["bpm"], out["daw_points"][0]["bar"], out["daw_points"][0]["beat"]), (96.0, 1, 1))
        self.assertEqual([(p["bar"], p["beat"], p["bpm"]) for p in out["engine_points"]], [(1, 1, 96.0)])
        self.assertEqual(out["engine_meters"], [{"bar": 1, "divisions_per_bar": 4, "note_value": 4}])

    def test_every_stem_of_the_set_alone_gives_the_same_tempo(self):
        for parts in (("kick",), ("snare",), ("kick", "snare"), ("kick", "snare", "hat")):
            with self.subTest(parts=parts):
                out = self.first(self.wav("-".join(parts) + ".wav", drums(26, parts=parts)))
                self.assertAlmostEqual(out["bpm"], 96.0, delta=0.05)
                self.assertTrue(out["steady"])

    def test_a_click_alone_is_96_and_bar_one_is_its_first_click(self):
        out = self.first(self.wav("click.wav", clicks(96, 20)))
        self.assertEqual((out["bpm"], out["steady"], out["meter"]), (96.0, True, [4, 4]))
        self.assertAlmostEqual(out["bar1_s"], 0.0, delta=0.02)

    def test_several_files_dropped_together_the_most_rhythmic_one_is_used(self):
        pad = 0.3 * np.sin(2 * np.pi * 220 * np.arange(int(8 * SR)) / SR).astype("float32")
        files = [self.wav("pad.wav", pad), self.wav("drums.wav", drums(26)), self.wav("tone.wav", clicks(96, 3))]
        out = self.first(*files)
        self.assertEqual((out["chosen_name"], out["file_count"], out["bpm"]), ("drums.wav", 3, 96.0))
        self.assertEqual(Path(out["chosen_path"]).name, "drums.wav")

    def test_the_answer_is_the_same_when_asked_again(self):
        p = self.wav("drums.wav", drums(26))
        a, b = self.first(p), self.first(p)
        self.assertEqual((a["bpm"], a["bar1_s"], a["key"]), (b["bpm"], b["bar1_s"], b["key"]))

    def test_a_longer_song_does_not_change_the_tempo(self):
        out = self.first(self.wav("long.wav", drums(60)))
        self.assertEqual((out["bpm"], out["steady"]), (96.0, True))
        self.assertAlmostEqual(out["duration_s"], sf.info(str(self.dir / "long.wav")).duration, delta=0.01)


class BarOneIsTheFirstKick(Base):
    def test_a_file_that_starts_a_little_before_its_first_kick_has_bar_one_there(self):
        for lead in (0.3125, 1.0):
            with self.subTest(lead=lead):
                out = self.first(self.wav(f"lead{lead}.wav", drums(26, lead=lead)))
                self.assertEqual((out["bpm"], out["steady"]), (96.0, True))
                self.assertAlmostEqual(out["bar1_s"], lead, delta=0.03)

    def test_a_file_that_starts_exactly_on_a_beat_of_its_pulse_starts_on_a_bar_line(self):
        # the first kick is two beats in, the file starts on a beat: bounces and stems are cut on a bar line (on_bar_one)
        out = self.first(self.wav("two-beats.wav", drums(26, lead=2 * BEAT)))
        self.assertEqual(out["bpm"], 96.0)
        self.assertAlmostEqual(out["bar1_s"], 0.0, delta=0.02)
        self.assertIn("The file starts exactly on a beat, so bar 1 starts with it.", out["reasons"])

    def test_a_file_that_starts_off_the_beat_gets_no_such_reason(self):
        out = self.first(self.wav("off.wav", drums(26, lead=0.3125)))
        self.assertNotIn("The file starts exactly on a beat, so bar 1 starts with it.", out["reasons"])


class DraggingDrums(Base):
    def test_drums_that_drag_a_little_are_followed_and_not_called_steady(self):
        out = self.first(self.wav("drag.wav", drums(30, late=drags)))
        self.assertFalse(out["steady"])
        self.assertEqual(out["mode"], "follow")
        self.assertAlmostEqual(out["bpm"], 96.0, delta=0.6)
        self.assertGreater(out["wander_pct"], 0.5)
        self.assertGreater(len(out["daw_points"]), 1)

    def test_a_part_that_keeps_the_click_gives_the_song_its_steady_grid(self):
        drag, click = self.wav("drag.wav", drums(30, late=drags)), self.wav("click.wav", clicks(96, 12))
        out = self.first(drag, click)
        self.assertEqual(out["chosen_name"], "drag.wav")
        self.assertEqual((out["bpm"], out["steady"], out["mode"], out["wander_pct"]), (96.0, True, "steady", 0.0))
        self.assertAlmostEqual(out["bar1_s"], 0.0, delta=0.02)
        self.assertEqual(len(out["daw_points"]), 1)
        self.assertTrue(any("keep one tempo, 96.00 BPM" in r for r in out["reasons"]), out["reasons"])

    def test_the_order_of_the_files_does_not_matter(self):
        drag, click = self.wav("drag.wav", drums(30, late=drags)), self.wav("click.wav", clicks(96, 12))
        a, b = self.first(drag, click), self.first(click, drag)
        self.assertEqual((a["chosen_name"], a["bpm"], a["steady"]), (b["chosen_name"], b["bpm"], b["steady"]))

    def test_a_click_at_twice_the_tempo_counts_too(self):
        drag, click = self.wav("drag.wav", drums(30, late=drags)), self.wav("double.wav", clicks(192, 12))
        out = self.first(drag, click)
        self.assertEqual((out["bpm"], out["steady"]), (96.0, True))

    def test_a_part_at_another_tempo_changes_nothing(self):
        drag, other = self.wav("drag.wav", drums(30, late=drags)), self.wav("other.wav", clicks(110, 12))
        alone = self.first(drag)
        out = self.first(drag, other)
        self.assertFalse(out["steady"])
        self.assertEqual((out["bpm"], out["wander_pct"]), (alone["bpm"], alone["wander_pct"]))

    def test_a_steady_first_file_is_not_given_another_grid(self):
        steady, click = self.wav("steady.wav", drums(26)), self.wav("click.wav", clicks(96, 12))
        out = self.first(steady, click)
        self.assertEqual((out["chosen_name"], out["bpm"], out["steady"]), ("steady.wav", 96.0, True))
        self.assertFalse(any("keep one tempo" in r for r in out["reasons"]))


class ClickOf(Base):
    def test_a_part_with_one_tempo_gives_it_and_where_a_beat_is(self):
        bpm, beat = TM._click_of([self.wav("click.wav", clicks(96, 12))])
        self.assertEqual(bpm, 96.0)
        off = beat % BEAT                                  # a beat of the click is a whole number of beats from zero
        self.assertLess(min(off, BEAT - off), 0.03)

    def test_nobody_can_tell_gives_none(self):
        pad = 0.3 * np.sin(2 * np.pi * 220 * np.arange(int(8 * SR)) / SR).astype("float32")
        self.assertIsNone(TM._click_of([]))
        self.assertIsNone(TM._click_of([self.wav("pad.wav", pad)]))
        self.assertIsNone(TM._click_of([self.wav("drag.wav", drums(30, late=drags))]))

    def test_a_part_with_too_few_beats_gives_none(self):
        self.assertIsNone(TM._click_of([self.wav("short.wav", clicks(96, 6))]))

    def test_a_file_that_cannot_be_read_is_skipped(self):
        bad = self.dir / "bad.wav"
        bad.write_bytes(b"not audio at all")
        click = self.wav("click.wav", clicks(96, 12))
        self.assertEqual(TM._click_of([bad, click])[0], 96.0)
        self.assertIsNone(TM._click_of([bad]))

    def test_only_the_first_three_parts_are_looked_at(self):
        pad = 0.3 * np.sin(2 * np.pi * 220 * np.arange(int(8 * SR)) / SR).astype("float32")
        pads = [self.wav(f"pad{i}.wav", pad * (1 + i / 10)) for i in range(3)]
        click = self.wav("click.wav", clicks(96, 12))
        self.assertIsNone(TM._click_of(pads + [click]))
        self.assertEqual(TM._click_of(pads[:2] + [click])[0], 96.0)


class ChoosingTheFirstFile(Base):
    def setUp(self):
        super().setUp()
        pad = 0.3 * np.sin(2 * np.pi * 220 * np.arange(int(8 * SR)) / SR).astype("float32")
        self.pad = self.wav("pad.wav", pad)
        self.drums = self.wav("drums.wav", drums(26))
        self.click = self.wav("click.wav", clicks(96, 12))

    def test_one_file_is_the_one(self):
        chosen, key, entry = TM._choose_best_first_file([self.pad])
        self.assertEqual(chosen, self.pad)
        self.assertEqual(entry["name"], "pad.wav")
        self.assertTrue(key)

    def test_the_long_rhythmic_file_beats_a_pad_and_a_short_click(self):
        chosen, _, entry = TM._choose_best_first_file([self.pad, self.click, self.drums])
        self.assertEqual(chosen, self.drums)
        self.assertEqual(Path(entry["path"]), self.drums)

    def test_the_others_are_ranked_most_rhythmic_first(self):
        rank = []
        TM._choose_best_first_file([self.pad, self.click, self.drums], rank)
        self.assertEqual(rank, [self.click, self.pad])

    def test_a_file_that_cannot_be_read_does_not_stop_the_others(self):
        bad = self.dir / "bad.wav"
        bad.write_bytes(b"not audio at all")
        rank = []
        chosen, _, _ = TM._choose_best_first_file([bad, self.drums], rank)
        self.assertEqual(chosen, self.drums)
        self.assertEqual(rank, [])                   # (a file that could not be read is not ranked)


class RefusedRequests(Base):
    def test_nothing_chosen_is_a_plain_error(self):
        with self.assertRaisesRegex(ValueError, "choose an audio file"):
            TM.handle_first_file({})

    def test_a_missing_file_is_not_found(self):
        with self.assertRaises(FileNotFoundError):
            TM.handle_first_file({"path": str(self.dir / "nothing.wav")})


if __name__ == "__main__":
    unittest.main()
