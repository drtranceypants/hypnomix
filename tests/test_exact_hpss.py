"""HPSS with threaded exact median filters (ears/key.py hpss / percussive_whole / harmonic_whole) must give librosa's
own answer to the last bit, everywhere it replaced librosa:

  session/names.py   the track-naming measurement (scan's names group, `hypnomix name`)
  create/chords.py   the chord reader's front end (lead sheet, chords, tune --chords, harmony)
  create/feel.py     the drums out of a full mix (feel, lead sheet, pulse)
  create/loopbox.py  the harmonic part of a loop before its pitch classes

OLD = librosa.decompose.hpss / librosa.effects.percussive / librosa.effects.harmonic, as the modules called them before.
The median filters were about half of each of those steps; timings are printed, never asserted."""
from __future__ import annotations

import inspect
import time
import unittest
from unittest import mock

import numpy as np

SR = 22050


def song(dtype=np.float32, seconds=12.0, sr=SR, seed=3):
    """Chords that move, a bass line, clicks and a little noise: something for both halves of HPSS."""
    t = np.arange(int(seconds * sr)) / sr
    rng = np.random.default_rng(seed)
    y = np.zeros_like(t)
    for k, root in enumerate((220.0, 174.6, 261.6, 196.0)):
        a, b = int(k * len(t) / 4), int((k + 1) * len(t) / 4)
        y[a:b] = sum(0.15 * np.sin(2 * np.pi * root * r * t[a:b]) for r in (1, 1.26, 1.5))
    y += 0.2 * np.sin(2 * np.pi * 55 * t)
    for k in range(0, len(t) - 300, sr // 4):
        y[k:k + 300] += rng.normal(0, 0.5, 300) * np.exp(-np.arange(300) / 60)
    y += rng.normal(0, 0.005, len(t))
    return y.astype(dtype)


class HpssIsLibrosas(unittest.TestCase):
    def assertSame(self, mine, theirs, what):
        self.assertEqual(len(mine), len(theirs))
        for m, t in zip(mine, theirs):
            self.assertEqual(m.dtype, t.dtype, what)
            self.assertTrue(np.array_equal(m, t, equal_nan=True), f"{what}: not the same values")

    def test_an_unknown_librosa_or_another_platform_gets_librosas_own_hpss(self):
        from unittest import mock
        import librosa
        from hypnomix.ears import key
        S = np.abs(librosa.stft(song(seconds=1.0)))
        sentinel = (np.zeros(1), np.zeros(1))
        with mock.patch.object(librosa.decompose, "hpss", return_value=sentinel) as theirs:
            with mock.patch.object(key, "FAST_HPSS", False):
                self.assertIs(key.hpss(S), sentinel)
            with mock.patch.object(key, "FAST_HPSS", True), mock.patch.object(key, "_hpss_style_cache", [None]):
                self.assertIs(key.hpss(S), sentinel)
            with mock.patch.object(key, "FAST_HPSS", True), mock.patch.object(key, "_hpss_style_cache", ["1.0"]):
                self.assertIs(key.hpss(S, kernel_size=(11, 31)), sentinel)    # a (harmonic, percussive) pair
            self.assertEqual(theirs.call_count, 3)

    def test_spectrograms_of_every_kind_and_margin(self):
        import librosa
        from hypnomix.ears.key import hpss
        y = song()
        D = librosa.stft(y)
        C = np.abs(librosa.cqt(y, sr=SR, hop_length=512, n_bins=84))
        cases = {"complex64 stft": D, "magnitude float32": np.abs(D), "magnitude float64": np.abs(D).astype(np.float64),
                 "cqt magnitude": C}
        for name, S in cases.items():
            for margin in (1.0, 3.0, (1.0, 5.0), (2.0, 1.0)):
                self.assertSame(hpss(S, margin=margin), librosa.decompose.hpss(S, margin=margin), f"{name}, margin {margin}")

    def test_tiny_and_odd_shapes_mirror_the_edges_as_scipy_does(self):
        import librosa
        from hypnomix.ears.key import hpss
        rng = np.random.default_rng(5)
        for rows in (1, 3, 15, 16, 31, 40):
            for cols in (1, 3, 7, 15, 16, 17, 31, 32, 45):
                S = np.abs(rng.normal(0, 1, (rows, cols))).astype(np.float32)
                S[::3, ::2] = 0.0                                   # zeros and ties
                self.assertSame(hpss(S), librosa.decompose.hpss(S), f"{rows}x{cols}")
                self.assertSame(hpss(S, margin=3.0), librosa.decompose.hpss(S, margin=3.0), f"{rows}x{cols}, margin 3")

    def test_two_frames_get_the_mirrored_median_scipy_means(self):
        """An axis only 2 long is where scipy (1.17) reads past the array: the same values give different answers
        with different memory around them, so librosa's answer is not one answer there. Ours is the plain
        definition, the median of the edge mirrored as "reflect" says (b a | a b | b a ...), every time."""
        from hypnomix.ears.key import _median31
        rng = np.random.default_rng(5)
        for shape, axis in (((2, 16), 0), ((2, 16), 1), ((16, 2), 1), ((2, 2), 0)):
            S = np.abs(rng.normal(0, 1, shape)).astype(np.float32)
            pad = [(0, 0), (0, 0)]
            pad[axis] = (15, 15)
            P = np.pad(S, pad, mode="symmetric")
            want = np.empty_like(S)
            for idx in np.ndindex(S.shape):
                lo = list(idx)
                win = P[lo[0]:lo[0] + 31, lo[1]] if axis == 0 else P[lo[0], lo[1]:lo[1] + 31]
                want[idx] = np.sort(win)[15]
            self.assertTrue(np.array_equal(_median31(S, axis), want), f"{shape} along {axis}")

    def test_silence_and_constants(self):
        import librosa
        from hypnomix.ears.key import hpss
        for S in (np.zeros((64, 80), np.float32), np.ones((64, 80), np.float32)):
            for margin in (1.0, 3.0):
                self.assertSame(hpss(S, margin=margin), librosa.decompose.hpss(S, margin=margin), f"constant {S.flat[0]}")

    def test_nan_and_odd_requests_are_left_to_librosa(self):
        import librosa
        from hypnomix.ears import key as K
        S = np.abs(np.random.default_rng(1).normal(0, 1, (40, 60))).astype(np.float32)
        S[3, 4] = np.nan
        with mock.patch.object(K, "_median31", side_effect=AssertionError("must not be used")):
            self.assertSame(K.hpss(S), librosa.decompose.hpss(S), "NaN")
            S3 = np.abs(np.random.default_rng(1).normal(0, 1, (2, 40, 60))).astype(np.float32)
            self.assertSame(K.hpss(S3), librosa.decompose.hpss(S3), "3-D")
            S2 = S3[0]
            self.assertSame(K.hpss(S2, kernel_size=30), librosa.decompose.hpss(S2, kernel_size=30), "even kernel")
            with self.assertRaises(librosa.ParameterError):
                K.hpss(S2, margin=0.5)

    def test_percussive_whole_is_librosas(self):
        import librosa
        from hypnomix.ears.key import percussive_whole
        for dtype in (np.float32, np.float64):
            for seconds in (12.0, 0.05):                            # a song, and a blip shorter than the median's reach
                y = song(dtype, seconds)
                for margin in (1.0, 2.0):
                    mine, theirs = percussive_whole(y, margin=margin), librosa.effects.percussive(y, margin=margin)
                    self.assertSame((mine,), (theirs,), f"{dtype.__name__}, {seconds} s, margin {margin}")

    def test_speed_is_printed(self):
        import librosa
        from hypnomix.ears.key import hpss
        S = np.abs(librosa.stft(song(seconds=60.0)))
        t0 = time.perf_counter(); librosa.decompose.hpss(S); t1 = time.perf_counter(); hpss(S); t2 = time.perf_counter()
        print(f"\nhpss on {S.shape}: librosa {t1 - t0:.2f} s, threaded exact {t2 - t1:.2f} s")


class TheCallersGiveTheOldAnswer(unittest.TestCase):
    """Each caller, run once as it is and once with librosa's own HPSS put back: the same output."""

    def test_track_naming_features(self):
        import librosa
        from hypnomix.ears import key as K
        from hypnomix.session import names as NM
        y = np.tile(song(seconds=6.0), 3)
        new = NM._audio_features(y, SR)
        with mock.patch.object(K, "hpss", side_effect=lambda S, **kw: librosa.decompose.hpss(S, **kw)):
            old = NM._audio_features(y, SR)
        self.assertEqual(new, old)
        self.assertIn("hpss(S)", inspect.getsource(NM._audio_features))
        self.assertNotIn("librosa.decompose.hpss", inspect.getsource(NM._audio_features))

    def test_chord_front_end(self):
        import librosa
        from hypnomix.create import chords as CH
        from hypnomix.ears import key as K
        y = song(np.float32, 10.0)
        new = CH.audio_frontend(y)
        with mock.patch.object(K, "hpss", side_effect=lambda S, **kw: librosa.decompose.hpss(S, **kw)):
            old = CH.audio_frontend(y)
        self.assertEqual(set(new), set(old))
        for k in new:
            self.assertTrue(np.array_equal(np.asarray(new[k]), np.asarray(old[k])), k)
        self.assertNotIn("librosa.decompose.hpss", inspect.getsource(CH.audio_frontend))

    def test_drums_out_of_a_mix(self):
        import librosa
        from hypnomix.create import feel as FE
        y = song(np.float64, 8.0, sr=44100)
        new, sr_new = FE._percussive(y, 44100)
        y2 = librosa.resample(y.astype(np.float32), orig_sr=44100, target_sr=SR)
        old = librosa.effects.percussive(y2, margin=2.0).astype(np.float64)
        self.assertEqual(sr_new, SR)
        self.assertTrue(np.array_equal(new, old))

    def test_loop_pitch_classes(self):
        import librosa
        from hypnomix.create import loopbox as LB
        from hypnomix.ears import key as K
        z = song(np.float32, 6.0)
        new = LB._cqt_pc(z, 0.5)
        with mock.patch.object(K, "harmonic_whole", side_effect=lambda y, margin: librosa.effects.harmonic(y, margin=margin)):
            old = LB._cqt_pc(z, 0.5)
        for a, b in zip(new, old):
            self.assertTrue(np.array_equal(np.asarray(a), np.asarray(b)))
        self.assertNotIn("librosa.effects.harmonic", inspect.getsource(LB._cqt_pc))


if __name__ == "__main__":
    unittest.main()
