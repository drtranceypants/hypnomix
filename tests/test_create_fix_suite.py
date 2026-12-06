"""Fixes found when the whole suite and the two journeys were run together at the end.

  hear   the report names the song's quietest bars as the runs they are ("1-4 and 21-24"), never as one stretch from the
         first quiet bar to the last ("1-24"), which would say the whole song is quiet

Measured on a synthetic song. Nothing here was judged by ear.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix.create import hear                               # noqa: E402


class QuietestBarsAreNamedAsRuns(unittest.TestCase):
    def test_a_quiet_intro_and_a_quiet_outro_are_two_runs(self):
        s = F.song(bars=24, bpm=100.0, form="intro 4, verse 8, chorus 8, outro 4")
        act = [0.0] * 24
        for k in range(12, 16):                                    # the part plays only in bars 13-16 (the chorus)
            act[k] = 5.0
        b0, b1, why = hear.choose_bars(s.sheet, act, 24, "notes")
        self.assertEqual((b0, b1), (13, 16))
        self.assertIn("at its quietest (bars 1-4 and 21-24)", why)
        self.assertNotIn("bars 1-24", why)

    def test_one_quiet_run_is_still_one_range(self):
        s = F.song(bars=16, bpm=100.0, form="intro 4, verse 6, chorus 6")
        act = [0.0] * 16
        for k in range(10, 16):
            act[k] = 5.0
        _, _, why = hear.choose_bars(s.sheet, act, 16, "notes")
        self.assertIn("at its quietest (bars 1-4)", why)


if __name__ == "__main__":
    unittest.main()
