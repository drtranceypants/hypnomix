"""release_gate._compute_true_peak_dbtp measures only the blocks that can hold the peak. The answer must be the
float the old every-block loop gave, for every input (exact equality, not approximately)."""
from __future__ import annotations

import unittest
from unittest import mock

import numpy as np
from scipy.signal import resample_poly

from hypnomix.ears import release_gate as rg


def _old_true_peak(data):
    """Verbatim copy of the function before the screen was added."""
    n = len(data)
    if n == 0:
        return -120.0
    margin = 64
    peak = 0.0
    for s in range(0, n, rg.BLOCK):
        e = min(n, s + rg.BLOCK)
        a = max(0, s - margin)
        b = min(n, e + margin)
        up = resample_poly(np.asarray(data[a:b], dtype=np.float64), 4, 1, axis=0)
        lo = (s - a) * 4
        hi = lo + (e - s) * 4
        peak = max(peak, float(np.max(np.abs(up[lo:hi]))))
    return rg._lin_to_db(peak)


class TruePeakFast(unittest.TestCase):
    def setUp(self):
        # small blocks so a few seconds of audio cover many blocks and every edge
        p1 = mock.patch.object(rg, "BLOCK", 1 << 15)
        p2 = mock.patch.object(rg, "_TP_SCREEN_MIN", 1 << 10)
        p1.start(); p2.start()
        self.addCleanup(p1.stop); self.addCleanup(p2.stop)

    def check(self, data, name=""):
        got, want = rg._compute_true_peak_dbtp(data), _old_true_peak(data)
        self.assertEqual(got, want, f"{name}: {got!r} != {want!r}")
        # and the linear peak itself, before the dB conversion could hide a one-ulp difference
        with mock.patch.object(rg, "_lin_to_db", lambda v, floor_db=-120.0: v):
            self.assertEqual(rg._compute_true_peak_dbtp(data), _old_true_peak(data), f"{name}: linear")
        return got

    def test_taps_match_resample_poly(self):
        taps = rg._tp_taps()
        self.assertIsNotNone(taps)
        w, d = taps
        self.assertLessEqual(d, 16)
        self.assertEqual(w.shape, (2 * d + 1, 4))

    def test_random_noise_mono_and_stereo(self):
        rng = np.random.default_rng(1)
        for name, x in {
            "stereo": rng.standard_normal((300_001, 2)) * 0.2,
            "mono 2d": rng.standard_normal((200_000, 1)) * 0.3,
            "mono 1d": rng.standard_normal(150_003) * 0.3,
            "float32": (rng.standard_normal((220_000, 2)) * 0.25).astype(np.float32),
        }.items():
            self.check(x, name)

    def test_near_nyquist_sine_with_intersample_overs(self):
        sr = 48000
        t = np.arange(sr * 3)
        for f, ph in ((11025.0, np.pi / 4), (23999.0, 0.3), (17000.0, 1.1), (12000.0, np.pi / 4)):
            x = 0.9 * np.sin(2 * np.pi * f * t / sr + ph)
            got = self.check(np.stack([x, 0.5 * x], axis=1), f"sine {f}")
            self.assertGreater(got, 20 * np.log10(0.9) - 1e-9)

    def test_clipped_square_and_ties(self):
        sr = 48000
        t = np.arange(sr * 3)
        sq = np.where(np.sin(2 * np.pi * 997 * t / sr) >= 0, 0.99, -0.99)
        self.check(np.stack([sq, sq], axis=1), "square")
        rng = np.random.default_rng(2)
        self.check(np.clip(rng.standard_normal((200_000, 2)) * 0.8, -0.95, 0.95), "hard clipped noise")
        self.check(np.full((100_000, 2), 0.5), "dc")
        self.check(np.tile([0.7, -0.7, 0.7, -0.7], (50_000, 2)).reshape(-1, 2)[:200_000], "alternating")

    def test_silence_and_tiny_inputs(self):
        self.assertEqual(rg._compute_true_peak_dbtp(np.zeros((0, 2))), -120.0)
        self.check(np.zeros((300_000, 2)), "silence")
        for n in (1, 2, 5, 63, 64, 65, 200, 1023, 1024, 1025, 4097):
            rng = np.random.default_rng(n)
            self.check(rng.standard_normal((n, 2)) * 0.5, f"n={n}")
        x = np.zeros((100_000, 2)); x[77_777, 1] = 1e-30
        self.check(x, "tiny impulse")
        x = np.zeros((100_000, 2)); x[0, 0] = 0.8; x[-1, 1] = -0.9
        self.check(x, "edge samples")

    def test_loud_transient_in_one_block_quiet_rest(self):
        rng = np.random.default_rng(3)
        for pos in (0, 32767, 32768, 32769, 150_001, 299_990):
            x = rng.standard_normal((300_000, 2)) * 0.01
            x[pos : pos + 3, 0] = [0.4, -0.9, 0.85]
            x[pos : pos + 2, 1] = [-0.2, 0.3]
            self.check(x[: max(len(x), 1)], f"transient at {pos}")

    def test_peak_straddling_a_block_boundary(self):
        b = rg.BLOCK
        t = np.arange(4 * b + 123)
        x = 0.8 * np.sin(2 * np.pi * 0.37 * t + 0.2)
        x[b - 1 : b + 1] *= 1.2
        self.check(np.stack([x, -x], axis=1), "boundary")

    def test_non_finite_keeps_old_behaviour(self):
        rng = np.random.default_rng(4)
        for bad in (np.nan, np.inf, -np.inf):
            x = rng.standard_normal((120_000, 2)) * 0.3
            x[70_000, 1] = bad
            got, want = rg._compute_true_peak_dbtp(x), _old_true_peak(x)
            self.assertTrue(got == want or (got != got and want != want), f"{bad}: {got} vs {want}")

    def test_huge_and_denormal_levels(self):
        rng = np.random.default_rng(5)
        self.check(rng.standard_normal((100_000, 2)) * 1e-250, "1e-250")
        self.check(rng.standard_normal((100_000, 2)) * 1e150, "1e150")

    def test_screen_skips_most_blocks_of_a_quiet_song_with_one_loud_spot(self):
        rng = np.random.default_rng(6)
        x = rng.standard_normal((400_000, 2)) * 0.02
        x[250_000:250_050] += rng.standard_normal((50, 2)) * 0.5
        starts = rg._true_peak_candidate_blocks(x, rg._tp_taps())
        self.assertIsNotNone(starts)
        self.assertLessEqual(len(starts), 2)
        self.assertIn((250_000 // rg.BLOCK) * rg.BLOCK, starts)
        self.check(x, "loud spot")

    def test_unusable_taps_fall_back_to_every_block(self):
        rng = np.random.default_rng(7)
        x = rng.standard_normal((100_000, 2)) * 0.3
        with mock.patch.object(rg, "_tp_taps", return_value=None):
            self.assertEqual(rg._compute_true_peak_dbtp(x), _old_true_peak(x))


if __name__ == "__main__":
    unittest.main()
