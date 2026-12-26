"""What the app hears in a song and writes for "Make a part" (ai_guide.py), and how it checks a take (ai_judge.py).
Every sound is made here."""
import math
import random
import unittest

import numpy as np

from hypnomix.app import ai_guide as G
from hypnomix.app import ai_judge as J

SR = 48000
SONG = [(9, "min"), (5, "maj"), (0, "maj"), (7, "maj")]                 # Am F C G, a bar each


def song(bpm=100.0, bars=8, late=0.0, per=4):
    """Chords, a bass note and a click on every beat; the off-beat click is `late` seconds late."""
    n = int(bars * per * 60 / bpm * SR)
    y, t = np.zeros(n), np.arange(n) / SR
    for b in range(bars):
        r, q = SONG[b % 4]
        a, e = int(b * per * 60 / bpm * SR), int((b + 1) * per * 60 / bpm * SR)
        for m in (36 + r, 60 + r, 60 + r + (4 if q == "maj" else 3), 67 + r):
            y[a:e] += 0.1 * np.sin(2 * np.pi * 440 * 2 ** ((m - 69) / 12) * t[:e - a])
    click = np.random.default_rng(1).uniform(-1, 1, 2400) * np.exp(-np.arange(2400) / 300) * 0.6
    for k in range(bars * per * 2):
        a = int((k * 30 / bpm + (late if k % 2 else 0.0)) * SR)
        y[a:a + 2400] += click[:max(0, min(2400, n - a))]
    return np.stack([y, y], axis=1)


class HearingTests(unittest.TestCase):
    def test_chords_and_key(self):
        y, g = song(), G.Grid(100)
        self.assertEqual(G.key_of(y, 0.0, g), "A minor")
        got = G.chords(y, 0.0, g, "A minor")
        self.assertEqual([got[2 * b] for b in range(8)], SONG * 2)

    def test_a_stretch_that_does_not_start_at_the_beginning(self):
        g, spb = G.Grid(100), 0.6
        y = song()[int(8 * spb * SR):]                                  # from bar 3 on
        got = G.chords(y, 8 * spb, g, "A minor")
        self.assertEqual([got[4], got[6]], SONG[2:])

    def test_the_players_feel(self):
        sits, near = G.pocket(song(late=0.02), 0.0, G.Grid(100))
        self.assertLess(abs(sits[0]), 0.008)
        self.assertAlmostEqual(sits[2], 0.02, delta=0.008)
        self.assertGreater(near, 0.9)

    def test_silence(self):
        quiet, g = np.zeros((SR * 8, 2)), G.Grid(120)
        self.assertIsNone(G.key_of(quiet, 0.0, g))
        self.assertEqual(set(G.chords(quiet, 0.0, g, "C major").values()), {(0, "maj"), (7, "maj"), (9, "min"), (5, "maj")})
        self.assertIsNone(G.pocket(quiet, 0.0, g)[1])

    def test_a_grid_with_a_tempo_map(self):
        t = [1.0, 1.5, 2.1, 2.8]
        g = G.Grid(120, 4, 2, t)
        for i, s in enumerate(t):
            self.assertAlmostEqual(g.sec(2 + i), s)
            self.assertAlmostEqual(g.beat(s), 2 + i)
        self.assertAlmostEqual(g.sec(0), 0.0)
        self.assertAlmostEqual(g.beat(g.sec(9.3)), 9.3)
        for bad in ([1.0], [1.0, 0.5, 2.0], [0.0, float("nan"), 1.0], None):
            self.assertIsNone(G.Grid(120, 4, 0, bad).times)


class WritingTests(unittest.TestCase):
    def notes(self, part, words="", per=4.0, bars=8, seed=1, sits=None):
        g = G.Grid(100, per)
        harmony = {k: SONG[(k // 2) % 4] for k in range(bars * 2)}
        return g, G.write(part, words, 0.0, g.sec(bars * per), g, harmony, sits or {}, random.Random(seed))

    def test_every_part_in_every_meter_stays_in_its_range_and_in_the_key(self):
        scale = {9, 11, 0, 2, 4, 5, 7}
        for part in ("bass",) + G.CHORD_PARTS:
            for words in ("", "sustained", "gentle arpeggios", "short stabs", "funky 16th notes"):
                for per in (2.0, 3.0, 4.0, 5.0, 7.0):
                    for seed in range(3):
                        g, got = self.notes(part, words, per, seed=seed)
                        self.assertTrue(got, (part, words, per))
                        lo, hi = G.RANGES[part]
                        for a, l, n, v in got:
                            self.assertTrue(lo - 1 <= n <= hi + 13, (part, n))
                            self.assertIn(n % 12, scale)
                            self.assertTrue(l > 0 and 0 < v <= 1)

    def test_a_bass_plays_one_note_at_a_time_and_the_chords_root(self):
        g, got = self.notes("bass")
        for (a, l, _, _), (b, _, _, _) in zip(got, got[1:]):
            self.assertLessEqual(a + l, b + 1e-6)
        for bar in range(8):
            first = min((n for n in got if abs(g.beat(n[0]) - bar * 4) < 0.1), default=None)
            self.assertIsNotNone(first)
            self.assertEqual(first[2] % 12, SONG[bar % 4][0])

    def test_the_notes_sit_where_the_players_sit(self):
        g, got = self.notes("drums", sits={0: 0.0, 1: 0.0, 2: 0.03, 3: 0.0})
        off = [n[0] - g.sec(round(g.beat(n[0]) * 2) / 2) for n in got if round(g.beat(n[0]) * 4) % 4 == 2]
        self.assertAlmostEqual(float(np.median(off)), 0.03, delta=0.006)

    def test_the_words_choose_the_pattern(self):
        self.assertEqual(G.feel("guitar", "clean guitar, gentle arpeggios"), "arp")
        self.assertEqual(G.feel("keyboard", "sustained chords"), "long")
        self.assertEqual(G.feel("bass", "funky 16th notes"), "busy")
        self.assertEqual(G.feel("drums", "four on the floor house"), "house")
        self.assertEqual(G.feel("percussion", "congas"), "percussion")
        self.assertEqual(G.feel("bass", "warm"), "normal")

    def test_every_part_can_be_played(self):
        for part in ("drums", "percussion", "bass", "fx") + G.CHORD_PARTS:
            g, got = self.notes(part, bars=2)
            y = G.play(part, got, 0.0, 5 * SR)
            self.assertEqual(y.shape, (5 * SR, 2))
            self.assertTrue(np.isfinite(y).all())
            self.assertAlmostEqual(float(np.abs(y).max()), 0.7, delta=0.01)

    def test_the_strings_of_the_guitar_are_in_tune(self):
        for midi in (47, 59, 71):
            y = G._string(midi, 1.5)
            s = np.abs(np.fft.rfft(y * np.hanning(len(y)), 8 * len(y)))
            f = np.fft.rfftfreq(8 * len(y), 1 / SR)
            hz = 440 * 2 ** ((midi - 69) / 12)
            near = (f > hz * 0.9) & (f < hz * 1.1)
            self.assertLess(abs(1200 * math.log2(f[near][s[near].argmax()] / hz)), 12)


class CheckTests(unittest.TestCase):
    """The app's own sounds stand in for good and bad takes."""

    def guide(self, part, words="", seed=1, shift=0):
        g = G.Grid(100)
        harmony = {k: SONG[(k // 2) % 4] for k in range(-2, 20)}
        if shift:
            harmony = {k: ((r + shift) % 12, q) for k, (r, q) in harmony.items()}
        return G.play(part, G.write(part, words, 0.0, 19.2, g, harmony, {}, random.Random(seed)), 0.0, int(19.2 * SR))

    def test_the_right_instrument_passes(self):
        for part in ("drums", "bass", "keyboard"):                      # the guide's guitar is too plain to pass for one
            y = self.guide(part)
            r = J.check(y, part, y, "A minor")
            self.assertIsNone(r["why"], (part, r))

    def test_the_wrong_instrument_does_not(self):
        bass, drums = self.guide("bass"), self.guide("drums")
        self.assertEqual(J.check(drums, "bass", bass, "A minor")["why"], "instrument")
        self.assertEqual(J.check(bass + drums, "bass", bass, "A minor")["why"], "instrument")
        self.assertEqual(J.check(bass, "drums", drums, "A minor")["why"], "instrument")
        self.assertEqual(J.check(drums, "keyboard", self.guide("keyboard"), "A minor")["why"], "instrument")

    def test_late_is_measured_and_another_rhythm_is_refused(self):
        y = self.guide("drums")
        late = np.concatenate([np.zeros((1440, 2), np.float32), y])[:len(y)]            # 30 ms
        r = J.check(late, "drums", y, None)
        self.assertIsNone(r["why"])
        self.assertAlmostEqual(r["late_s"], 0.03, delta=0.006)
        half = np.concatenate([np.zeros((int(0.15 * SR), 2), np.float32), y])[:len(y)]
        self.assertEqual(J.check(half, "drums", y, None)["why"], "beat")

    def test_key_gap_silence_and_broken_numbers(self):
        y = self.guide("keyboard", "sustained")
        self.assertEqual(J.check(self.guide("keyboard", "sustained", shift=6), "keyboard", y, "A minor")["why"], "key")
        gap = y.copy()
        gap[int(6 * SR):int(11 * SR)] = 0
        self.assertEqual(J.check(gap, "keyboard", y, "A minor")["why"], "gap")
        self.assertEqual(J.check(y * 0, "keyboard", y, "A minor")["why"], "silent")
        self.assertEqual(J.check(y * np.nan, "keyboard", y, "A minor")["why"], "broken")

    def test_loudness_does_not_change_the_answer(self):
        y = self.guide("guitar")
        a, b = J.shares(y), J.shares(y * 0.05)
        for k in a:
            self.assertAlmostEqual(a[k], b[k], delta=0.02)


if __name__ == "__main__":
    unittest.main()
