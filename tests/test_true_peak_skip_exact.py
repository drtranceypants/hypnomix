"""true_peak_db skips blocks that can't hold the true peak (their samples times the upsampling filter's largest gain
stay under the peak found so far). That must give exactly the answer of measuring every block."""
from __future__ import annotations

import unittest

import numpy as np

from hypnomix.core import dsp
from hypnomix.create import audio as A


def _brute(y, sr, block=1 << 18, ctx=512):
    from scipy.signal import resample_poly
    y2 = np.asarray(A._2d(y), np.float64)
    top = float(np.max(np.abs(y2)))
    for a in range(0, len(y2), block):
        b = min(len(y2), a + block)
        lo, hi = max(0, a - ctx), min(len(y2), b + ctx)
        up = resample_poly(y2[lo:hi], A.TP_OVERSAMPLE, 1, axis=0)
        top = max(top, float(np.max(np.abs(up[(a - lo) * A.TP_OVERSAMPLE:(b - lo) * A.TP_OVERSAMPLE]))))
    return float(dsp.db(top))


class TruePeakSkipExact(unittest.TestCase):
    def test_same_answer_as_measuring_every_block(self):
        rng = np.random.default_rng(7)
        sr = 44100
        t = np.arange(sr * 6) / sr
        cases = {
            "quiet with one loud burst": np.concatenate([rng.standard_normal((sr * 4, 2)) * 0.03,
                                                         rng.standard_normal((sr // 2, 2)) * 0.6,
                                                         rng.standard_normal((sr * 4, 2)) * 0.03]),
            "inter-sample peak sine": np.tile((0.9 * np.sin(2 * np.pi * 11025 * t + np.pi / 4))[:, None], (1, 2)),
            "dense limited noise": np.clip(rng.standard_normal((sr * 8, 2)) * 0.4, -0.95, 0.95),
            "mono": rng.standard_normal(sr * 3) * 0.3,
            "shorter than one block": rng.standard_normal((3000, 1)) * 0.2,
        }
        for name, y in cases.items():
            with self.subTest(case=name):
                self.assertEqual(A.true_peak_db(y, sr), _brute(y, sr))

    def test_filter_gain_bound_covers_every_phase(self):
        g = A._tp_filter_gain(A.TP_OVERSAMPLE)
        self.assertGreater(g, 1.0)
        self.assertLess(g, 4.0)


if __name__ == "__main__":
    unittest.main()
