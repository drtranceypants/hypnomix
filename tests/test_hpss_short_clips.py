"""A clip only 2 or 3 analysis frames long (about 23 to 70 ms) gets one harmonic/percussive split, the same every run.

scipy's median filter (1.17, 1.18) reads memory just before the array when an axis is 2 or 3 long
(hypnomix.ears.key._scipy_reads_outside), so librosa's own hpss of such a clip depends on whatever lies there: another
answer each run, or NaN. These tests put chosen values there (NaN, a huge number) the way that memory would, and check
the answer does not move. hpss() and the callers that split short audio (the scan's track namer, the chord reader) must
give the defined answer for every value there, and librosa's own answer for every other shape."""
from __future__ import annotations

import contextlib
import platform
import sys
import unittest
from unittest import mock

import numpy as np

from tests.test_exact_hpss import scipy_with_edges_fixed

FILLS = (np.nan, 1e9, -1e9, 0.0)


@contextlib.contextmanager
def scipy_reading(fill):
    """librosa's hpss with scipy's median filter run on a copy of the array that has one row of `fill` just before it in
    memory, where scipy reads on an axis 2 or 3 long: what a real run sees, with the value chosen. Shapes scipy does not
    read outside of give scipy's own answer."""
    import scipy.ndimage
    import librosa.decompose
    from hypnomix.ears.key import _scipy_reads_outside
    real = scipy.ndimage.median_filter

    def reading(S, size=None, mode="reflect", output=None, **kw):
        S = np.asarray(S)
        if (mode != "reflect" or kw or S.ndim != 2 or S.size == 0
                or not any(k > 1 and _scipy_reads_outside(S.shape[a], k) for a, k in enumerate(size or ()))):
            return real(S, size=size, mode=mode, output=output, **kw)
        row = S.shape[1]
        buf = np.full(S.size + row, fill, dtype=S.dtype)
        buf[row:] = S.ravel()
        return real(buf[row:].reshape(S.shape), size=size, mode=mode, output=output)

    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(scipy.ndimage, "median_filter", reading))
        if hasattr(librosa.decompose, "median_filter"):
            st.enter_context(mock.patch.object(librosa.decompose, "median_filter", reading))
        yield


def spectrogram(frames, complex_=False, seed=3):
    rng = np.random.default_rng(seed)
    S = rng.random((1025, frames)) ** 3
    if complex_:
        S = S * np.exp(2j * np.pi * rng.random(S.shape))
    return S.astype(np.complex64 if complex_ else np.float32)


APPLE_SILICON = sys.platform == "darwin" and platform.machine() == "arm64"

class ShortClipsSplitTheSameEveryRun(unittest.TestCase):
    def assertSamePair(self, a, b, what):
        for x, y in zip(a, b):
            self.assertTrue(np.array_equal(x, y), what)

    def test_scipy_really_reads_there(self):
        """The trap is real: librosa's own split of a 2- or 3-frame spectrogram changes with what lies before it."""
        import librosa
        for frames, seed in ((2, 0), (3, 1)):
            S = spectrogram(frames, seed=seed)
            runs = []
            for fill in FILLS:
                with scipy_reading(fill):
                    runs.append(librosa.decompose.hpss(S)[0])
            self.assertTrue(any(not np.array_equal(r, runs[0], equal_nan=True) for r in runs[1:]), f"{frames} frames")

    def test_hpss_of_two_and_three_frames_is_the_defined_split_whatever_lies_before_it(self):
        import librosa
        from hypnomix.ears.key import _hpss_style, hpss
        if _hpss_style(librosa) is None:
            self.skipTest("a librosa whose hpss steps are not followed keeps librosa's own answer")
        for frames in (2, 3):
            for complex_ in (False, True):
                for margin in (1.0, 2.0, 3.0, (1.0, 3.0)):
                    S = spectrogram(frames, complex_)
                    with scipy_with_edges_fixed():
                        want = librosa.decompose.hpss(S, margin=margin)
                    first = None
                    for fill in FILLS:
                        with scipy_reading(fill):
                            got = hpss(S, margin=margin)
                        what = f"{frames} frames, complex {complex_}, margin {margin}, {fill} before it"
                        self.assertTrue(all(np.isfinite(g).all() for g in got), what)
                        # the same answer whatever lies before it, to the last bit, on every computer
                        first = got if first is None else first
                        self.assertSamePair(got, first, what)
                        if APPLE_SILICON:
                            self.assertSamePair(got, want, what)
                        else:   # other CPUs can round librosa's soft mask a bit differently (test_exact_hpss.py)
                            for g, w in zip(got, want):
                                self.assertTrue(np.allclose(g, w, rtol=1e-12, atol=0.0), what)

    def test_every_other_shape_is_still_librosas_own(self):
        import librosa
        from hypnomix.ears.key import hpss
        for frames in (1, 4, 5, 40):
            for margin in (1.0, 3.0):
                S = spectrogram(frames)
                self.assertSamePair(hpss(S, margin=margin), librosa.decompose.hpss(S, margin=margin),
                                    f"{frames} frames, margin {margin}")

    def test_the_scan_names_a_tiny_clip_the_same_every_run(self):
        """The scan's track namer measures how percussive a track is from the split of its loud frames: a clip of
        about 27 ms is 2 frames."""
        import librosa
        from hypnomix.ears.key import _hpss_style
        from hypnomix.session import names
        if _hpss_style(librosa) is None:
            self.skipTest("a librosa whose hpss steps are not followed keeps librosa's own answer")
        for seed in (2, 3, 5):                      # with librosa's own split, NaN before the array made seeds 2 and 3 NaN
            rng = np.random.default_rng(seed)
            y = (rng.normal(0, 0.3, 1200) * np.hanning(1200)).astype(np.float32)
            runs = []
            for fill in FILLS:
                with scipy_reading(fill):
                    runs.append(names._audio_features(y, 44100))
            for r in runs:
                self.assertTrue(np.isfinite(r["perc"]), f"seed {seed}: {r['perc']}")
                self.assertEqual(r, runs[0], f"seed {seed}")

    def test_the_chord_reader_reads_a_tiny_clip_the_same_every_run(self):
        import librosa
        from hypnomix.ears.key import _hpss_style
        from hypnomix.create import chords
        if _hpss_style(librosa) is None:
            self.skipTest("a librosa whose hpss steps are not followed keeps librosa's own answer")
        t = np.arange(1100) / chords.AUDIO_SR                  # 50 ms: 3 frames
        for f0 in (110.0, 220.0):                           # with librosa's own split, NaN before it made 220 Hz NaN
            y = (0.3 * np.sin(2 * np.pi * f0 * t) + 0.2 * np.sin(2 * np.pi * f0 * 1.26 * t)).astype(np.float32)
            runs = []
            for fill in FILLS:
                with scipy_reading(fill):
                    runs.append(chords.audio_frontend(y, use_tuning=False))
            for r in runs:
                self.assertEqual(sorted(r), sorted(runs[0]))
                for k in ("ch", "bs", "en"):
                    self.assertTrue(np.isfinite(r[k]).all(), f"{f0} Hz, {k}")
                    self.assertTrue(np.array_equal(r[k], runs[0][k]), f"{f0} Hz, {k}")


if __name__ == "__main__":
    unittest.main()
