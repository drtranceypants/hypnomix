"""Smooth joins when formant or transpose shifts only part of a take."""
import shutil
import unittest

import numpy as np

from hypnomix.studio import formant

SR = 44100


def harmonic_tone(f0, dur=3.0, sr=SR, channels=1, amp=0.25):
    """Phase-continuous harmonic tone with 5 harmonics."""
    n = int(dur * sr)
    t = np.arange(n, dtype=np.float64) / sr
    y = sum((0.5 ** i) * np.sin(2 * np.pi * (i + 1) * f0 * t) for i in range(5))
    y = (amp * y / np.abs(y).max()).astype(np.float32)
    if channels == 1:
        return y[:, None]
    # slight phase/gain difference between channels for stereo
    y2 = sum((0.5 ** i) * np.sin(2 * np.pi * (i + 1) * f0 * t + 0.3) for i in range(5))
    y2 = (0.9 * amp * y2 / np.abs(y2).max()).astype(np.float32)
    return np.stack([y, y2], axis=1)


def rms_db(x, sr=SR, win_s=0.01):
    """10 ms Gaussian-weighted RMS level in dB (per channel, shape (n, ch))."""
    from scipy.ndimage import gaussian_filter1d
    out = np.empty_like(x, dtype=np.float64)
    for c in range(x.shape[1]):
        p = gaussian_filter1d(x[:, c].astype(np.float64) ** 2, win_s * sr)
        out[:, c] = 10.0 * np.log10(np.maximum(p, 1e-12))
    return out


def edge_slices(sr=SR, a=1.0, b=2.0, margin=0.1):
    return (
        slice(int((a - margin) * sr), int((a + margin) * sr)),
        slice(int((b - margin) * sr), int((b + margin) * sr)),
    )


@unittest.skipUnless(shutil.which("rubberband"), "needs Rubber Band")
class FormantJoins(unittest.TestCase):
    def test_formant_edges_have_no_dip_or_click(self):
        for f0 in (150.0, 440.0):
            for ch in (1, 2):
                src = harmonic_tone(f0, channels=ch)
                out = formant.shift(src, SR, formant=0.5, ranges=[(1.0, 2.0)])
                self.assertEqual(out.shape, src.shape)
                self.assertEqual(out.dtype, src.dtype)
                d = rms_db(out) - rms_db(src)
                for sl in edge_slices():
                    self.assertLess(
                        float(np.abs(d[sl]).max()),
                        1.0,
                        f"level dip/step at edge for {f0} Hz ch={ch}: min={d[sl].min():.2f} dB, max={d[sl].max():.2f} dB",
                    )
                max_in_step = float(np.abs(np.diff(src, axis=0)).max())
                max_out_step = float(np.abs(np.diff(out, axis=0)).max())
                self.assertLessEqual(
                    max_out_step,
                    max_in_step,
                    f"click/step for {f0} Hz ch={ch}: out={max_out_step:.5f} > in={max_in_step:.5f}",
                )

    def test_transpose_edges_stay_within_level(self):
        for f0 in (150.0, 440.0):
            for ch in (1, 2):
                src = harmonic_tone(f0, channels=ch)
                out = formant.shift(src, SR, transpose=1.0, ranges=[(1.0, 2.0)])
                d = rms_db(out) - rms_db(src)
                for sl in edge_slices():
                    self.assertLess(
                        float(np.abs(d[sl]).max()),
                        1.5,
                        f"transpose level dip/step for {f0} Hz ch={ch}: min={d[sl].min():.2f} dB, max={d[sl].max():.2f} dB",
                    )
                # no click at the joins: no step much larger than the input's or the shifted audio's own
                steps = np.abs(np.diff(out, axis=0))
                ref = max(float(np.abs(np.diff(src, axis=0)).max()), float(steps[int(1.1 * SR):int(1.9 * SR)].max()))
                self.assertLessEqual(float(steps.max()), 1.5 * ref, f"transpose click for {f0} Hz ch={ch}")

    def test_bit_identical_outside_ranges(self):
        for f0 in (150.0, 440.0):
            for ch in (1, 2):
                src = harmonic_tone(f0, channels=ch)
                for kw in (dict(formant=0.5), dict(transpose=1.0)):
                    out = formant.shift(src, SR, ranges=[(1.0, 2.0)], **kw)
                    self.assertTrue(np.array_equal(out[:int(0.9 * SR)], src[:int(0.9 * SR)]))
                    self.assertTrue(np.array_equal(out[int(2.1 * SR):], src[int(2.1 * SR):]))

    def test_join_moves_into_quiet_gap_outside_edge(self):
        src = harmonic_tone(220.0, channels=1)
        # Carve a quiet gap 20-55 ms before 1.0 s and 20-55 ms after 2.0 s
        env = np.ones(len(src), dtype=np.float32)
        env[int(0.945 * SR):int(0.980 * SR)] = 0.05  # -26 dB
        env[int(2.020 * SR):int(2.055 * SR)] = 0.05  # -26 dB
        src = src * env[:, None]
        out = formant.shift(src, SR, formant=0.5, ranges=[(1.0, 2.0)])
        self.assertTrue(np.array_equal(out[:int(0.9 * SR)], src[:int(0.9 * SR)]))
        self.assertTrue(np.array_equal(out[int(2.1 * SR):], src[int(2.1 * SR):]))
        # The join should have moved into the quiet gap, so samples at 0.985 s (inside 0.98-1.0) are changed
        self.assertFalse(np.array_equal(out[int(0.985 * SR):int(0.995 * SR)], src[int(0.985 * SR):int(0.995 * SR)]))


if __name__ == "__main__":
    unittest.main()
