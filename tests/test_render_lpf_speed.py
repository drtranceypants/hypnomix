"""The remix render's sweeping low-pass designs all its blocks' filters at once: within rounding of scipy's own design.

Before: `signal.butter(2, ...)` for every 256-sample block (about 4,200 calls in a 36 s render, most of the filter's
time). Now `_butter2_lowpass_sos` follows scipy's steps for every block together. A coefficient can differ from scipy's
in the last bit (tolerance: 1e-15 relative); the filtered audio stays within 1e-12 of the per-block scipy design (more
than 200 dB under the signal).
"""
import time
import unittest

import numpy as np
from scipy import signal

from tests import _isolate  # noqa: F401  (a scratch HYPNOMIX_HOME)
from hypnomix.app import daw_render as R


def _per_block_scipy(stereo, cutoff_hz, sr, block_size=256):
    """The filter as it was: signal.butter for every block."""
    n = stereo.shape[0]
    out = np.empty((n, 2), dtype=np.float64)
    nyq = 0.5 * sr
    zl = np.zeros((1, 2))
    zr = np.zeros((1, 2))
    for start in range(0, n, block_size):
        end = min(n, start + block_size)
        fc = float(np.mean(cutoff_hz[start:end]))
        fc = max(40.0, min(fc, nyq * 0.92))
        sos = signal.butter(2, fc / nyq, btype="lowpass", output="sos")
        out[start:end, 0], zl = signal.sosfilt(sos, stereo[start:end, 0], zi=zl)
        out[start:end, 1], zr = signal.sosfilt(sos, stereo[start:end, 1], zi=zr)
    return out


class SweepingLowPass(unittest.TestCase):
    def test_the_design_is_scipys_within_rounding(self):
        rng = np.random.default_rng(1)
        wn = np.concatenate([rng.uniform(40 / 24000, 0.92, 20000), np.linspace(40 / 22050, 0.92, 5000), [0.5, 0.92]])
        ref = np.array([signal.butter(2, w, btype="lowpass", output="sos")[0] for w in wn])
        got = R._butter2_lowpass_sos(wn)
        self.assertEqual(got.shape, ref.shape)
        self.assertTrue(np.all(got[:, 3] == 1.0))
        rel = np.abs(got - ref) / np.maximum(np.abs(ref), 1e-300)
        self.assertLess(rel.max(), 1e-15)

    def test_the_audio_is_the_per_block_scipy_filters_within_1e_12(self):
        rng = np.random.default_rng(2)
        for sr in (44100, 48000):
            n = sr * 6
            t = np.arange(n) / sr
            sweep = np.clip(900 + 600 * np.sin(2 * np.pi * 0.25 * t) + 80 * np.sin(2 * np.pi * 5 * t), 220, 1600)
            cases = {
                "noise, wobbling cutoff": (rng.standard_normal((n, 2)) * 0.3, sweep),
                "tone, cutoff below 40 Hz and above the top (both clamped)": (
                    np.stack([np.sin(2 * np.pi * 110 * t)] * 2, axis=1), np.where(t < 3, 5.0, sr)),
                "silence": (np.zeros((n, 2)), sweep),
                "shorter than a block": (rng.standard_normal((100, 2)), sweep[:100]),
                "a NaN in the cutoff": (rng.standard_normal((n, 2)), np.where(t < 1, np.nan, sweep)),
            }
            for name, (x, cut) in cases.items():
                for block in (64, 256, 1000):
                    with self.subTest(sr=sr, case=name, block=block):
                        want = _per_block_scipy(x, cut, sr, block)
                        got = R._time_varying_lpf_stereo(x, cut, sr, block_size=block)
                        self.assertEqual(got.shape, want.shape)
                        self.assertTrue(np.isfinite(got).all())
                        self.assertLessEqual(np.abs(got - want).max(), 1e-12)

    def test_speed(self):
        sr = 44100
        n = sr * 12
        x = np.random.default_rng(3).standard_normal((n, 2)) * 0.3
        cut = np.clip(900 + 600 * np.sin(2 * np.pi * 0.25 * np.arange(n) / sr), 220, 1600)
        best = {}
        for _ in range(2):
            for name, fn in (("per block", _per_block_scipy), ("at once", R._time_varying_lpf_stereo)):
                t = time.perf_counter()
                fn(x, cut, sr)
                best[name] = min(best.get(name, 1e9), time.perf_counter() - t)
        print(f"\nsweeping low-pass, 12 s: butter per block {best['per block']:.2f} s, all at once {best['at once']:.2f} s")


if __name__ == "__main__":
    unittest.main()
