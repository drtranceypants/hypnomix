"""Unit tests for the MIT Airwindows BezEQ4 tone-shaping EQ port in hypnomix.core.dsp."""

import math
import unittest

import numpy as np

from hypnomix.core.dsp import bez_eq4


class TestBezEQ4(unittest.TestCase):
    def test_unity_defaults_passthrough(self):
        sr = 48000
        t = np.arange(2048) / sr
        stereo = np.column_stack([0.3 * np.sin(2 * np.pi * 220 * t), 0.2 * np.cos(2 * np.pi * 1000 * t)])
        out = bez_eq4(stereo, sr)
        self.assertEqual(out.shape, stereo.shape)
        np.testing.assert_allclose(out, stereo)

    def test_mono_and_empty_inputs(self):
        empty = np.zeros((0,), dtype=np.float64)
        self.assertEqual(bez_eq4(empty, 44100).shape, (0,))

        sr = 44100
        t = np.arange(4096) / sr
        mono = 0.25 * np.sin(2 * np.pi * 100 * t)
        out = bez_eq4(mono, sr, bass=0.8)
        self.assertEqual(out.shape, mono.shape)
        self.assertTrue(np.all(np.isfinite(out)))

    def test_bass_and_high_shaping_curves(self):
        sr = 48000
        t = np.arange(sr // 2) / sr
        low = 0.25 * np.sin(2 * np.pi * 80.0 * t)
        high = 0.25 * np.sin(2 * np.pi * 10000.0 * t)
        stereo = np.column_stack([low, high])

        bass_boost = bez_eq4(stereo, sr, bass=0.9)
        low_db = 20.0 * math.log10(np.sqrt(np.mean(bass_boost[4000:, 0] ** 2)) / np.sqrt(np.mean(low[4000:] ** 2)))
        hi_db = 20.0 * math.log10(np.sqrt(np.mean(bass_boost[4000:, 1] ** 2)) / np.sqrt(np.mean(high[4000:] ** 2)))
        self.assertGreater(low_db, 4.0)
        self.assertLess(abs(hi_db), 0.5)

        high_boost = bez_eq4(stereo, sr, high=0.9)
        low_db2 = 20.0 * math.log10(np.sqrt(np.mean(high_boost[4000:, 0] ** 2)) / np.sqrt(np.mean(low[4000:] ** 2)))
        hi_db2 = 20.0 * math.log10(np.sqrt(np.mean(high_boost[4000:, 1] ** 2)) / np.sqrt(np.mean(high[4000:] ** 2)))
        self.assertGreater(hi_db2, low_db2 + 6.0)


if __name__ == "__main__":
    unittest.main()
