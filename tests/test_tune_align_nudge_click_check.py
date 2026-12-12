"""Found by the real-engine end-to-end run: a +40 ms nudge on an ordinary sung note was reported as "1 click" (a false
alarm that makes the page say "listen before you keep it"). The nudge slides the note's decaying tail over the quiet gap
after it, so the render there is louder than the original at the same sample; the click check must compare it with the
original over the span the audio was moved from, and must still catch a real jump."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

# never write the pitch cache from these tests; set while this module runs only (an import-time setting leaked into
# every other test the runner loaded in the same process and turned their caches off)
_NO_CACHE_BEFORE = None


def setUpModule():
    global _NO_CACHE_BEFORE
    _NO_CACHE_BEFORE = os.environ.get("HYPNOMIX_NO_CACHE")
    os.environ["HYPNOMIX_NO_CACHE"] = "1"


def tearDownModule():
    if _NO_CACHE_BEFORE is None:
        os.environ.pop("HYPNOMIX_NO_CACHE", None)
    else:
        os.environ["HYPNOMIX_NO_CACHE"] = _NO_CACHE_BEFORE
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_tune_align as TA   # noqa: E402

SR = 44100


def sung(f0=261.63, dur=0.9, cents=0.0):
    t = np.arange(int(dur * SR)) / SR
    f = f0 * 2 ** (cents / 1200) * 2 ** ((12 * np.sin(2 * np.pi * 5.2 * t) * np.minimum(1, t / 0.3)) / 1200)
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = sum((1.0 / h) * np.sin(h * ph) for h in range(1, 7))
    return 0.3 * y * np.minimum(1, np.minimum(t / 0.04, (dur - t) / 0.06)) / np.abs(y).max()


class NudgeClickCheck(unittest.TestCase):
    def render(self, ms, rubberband):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        y = np.concatenate([np.zeros(int(0.12 * SR)), sung(), np.zeros(int(0.4 * SR))])
        src = Path(td.name) / "s.wav"
        sf.write(str(src), y, SR, subtype="PCM_16")
        if not rubberband:
            real = TA._rubberband_ok
            TA._rubberband_ok = lambda: False
            self.addCleanup(setattr, TA, "_rubberband_ok", real)
        elif not TA._rubberband_ok():
            self.skipTest("Rubber Band is not installed")
        # the detected end of a note sits a hair after where its tail dies away
        edits = [{"t0": 0.14, "t1": 0.12 + 0.9 + 0.01, "nudge_ms": ms, "guard_t": 0.0}]
        return TA.apply_note_edits(src, Path(td.name) / "o.wav", edits, verify=False)

    def test_a_plain_nudge_is_not_called_a_click_with_rubberband(self):
        for ms in (40.0, -30.0, 80.0):
            r = self.render(ms, True)
            self.assertEqual(r["nudged"], 1, r)
            self.assertEqual(r["clicks"], 0, (ms, r))
            self.assertTrue(r["ok"], r)

    def test_a_plain_nudge_is_not_called_a_click_without_rubberband(self):
        for ms in (40.0, -30.0):
            r = self.render(ms, False)
            self.assertEqual(r["clicks"], 0, (ms, r))

    def test_a_real_jump_at_a_nudged_join_is_still_counted(self):
        orig = np.zeros((SR, 1))
        orig[:, 0] = 0.01 * np.sin(2 * np.pi * 300 * np.arange(SR) / SR)
        out = orig.copy()
        out[20000:, 0] += 0.4                                    # a step: a real click
        self.assertEqual(TA._clicks(orig, out, SR, [(20000, int(0.04 * SR))]), 1)
        self.assertEqual(TA._clicks(orig, out, SR, [20000]), 1)
        self.assertEqual(TA._clicks(orig, orig.copy(), SR, [(20000, int(0.04 * SR))]), 0)


if __name__ == "__main__":
    unittest.main()
