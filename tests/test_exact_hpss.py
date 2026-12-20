"""HPSS with threaded exact median filters (ears/key.py hpss / percussive_whole / harmonic_whole) must give librosa's
own answer to the last bit, everywhere it replaced librosa:

  session/names.py   the track-naming measurement (scan's names group, `hypnomix name`)
  create/chords.py   the chord reader's front end (lead sheet, chords, tune --chords, harmony)
  create/feel.py     the drums out of a full mix (feel, lead sheet, pulse)
  create/loopbox.py  the harmonic part of a loop before its pitch classes

OLD = librosa.decompose.hpss / librosa.effects.percussive / librosa.effects.harmonic, as the modules called them before.
The median filters were about half of each of those steps; timings are printed, never asserted.

Why a CI Mac once gave a different answer on a 0.05 s clip (2.1.2): scipy's median filter (1.17, 1.18) reads the element
just before the array when an axis is 2 or 3 long (key._scipy_reads_outside), so librosa's own hpss of a 2- or 3-frame
spectrogram depends on whatever is in memory there, sometimes NaN. The comparisons below give librosa a scipy whose edges
are padded first (scipy_with_edges_fixed) for those shapes only; everywhere else librosa runs untouched."""
from __future__ import annotations

import contextlib
import inspect
import platform
import sys
import threading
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


OFF = ("the threaded HPSS is off in 2.1.2 (a CI Mac once gave a different answer on a 0.05 s clip); "
       "compared with itself, librosa would pass")
# where FAST_HPSS was on in 2.1.2 (and would be again): the fast-vs-librosa comparisons run there with it switched on
APPLE_SILICON = sys.platform == "darwin" and platform.machine() == "arm64"
NOT_APPLE = "the threaded HPSS is proven against librosa on Apple-silicon Macs only (key.FAST_HPSS)"


def definition(S, axis, w=31):
    """The median of every window of w along `axis`, the edges mirrored as scipy's "reflect" says (c b a | a b c | c b a),
    by full sort: slow and plain, the answer _median31 must give."""
    from numpy.lib.stride_tricks import sliding_window_view
    r = w // 2
    pad = [(0, 0)] * S.ndim
    pad[axis] = (r, r)
    return np.sort(sliding_window_view(np.pad(S, pad, mode="symmetric"), w, axis=axis), axis=-1)[..., r]


@contextlib.contextmanager
def scipy_with_edges_fixed():
    """librosa's hpss with scipy's median filter mended only where scipy reads outside the array (an axis 2 or 3 long):
    there the array is padded by its own mirror first, so scipy's own sort sees only real values. Every other call goes
    to scipy untouched."""
    import scipy.ndimage
    import librosa.decompose
    from hypnomix.ears.key import _scipy_reads_outside
    real = scipy.ndimage.median_filter

    def mended(S, size=None, mode="reflect", output=None, **kw):
        S = np.asarray(S)
        axes = [a for a, k in enumerate(size or ()) if k > 1 and _scipy_reads_outside(S.shape[a], k)]
        if mode != "reflect" or not axes or kw:
            return real(S, size=size, mode=mode, output=output, **kw)
        pad = [(0, 0)] * S.ndim
        for a in axes:
            pad[a] = (size[a] // 2, size[a] // 2)
        got = real(np.pad(S, pad, mode="symmetric"), size=size, mode="reflect")
        got = got[tuple(slice(p, p + n) for (p, _), n in zip(pad, S.shape))]
        if output is None:
            return got
        output[...] = got
        return output

    with contextlib.ExitStack() as st:
        st.enter_context(mock.patch.object(scipy.ndimage, "median_filter", mended))          # librosa 1.0 imports it in hpss
        if hasattr(librosa.decompose, "median_filter"):                                     # 0.10 / 0.11 at module level
            st.enter_context(mock.patch.object(librosa.decompose, "median_filter", mended))
        yield


@contextlib.contextmanager
def fast_hpss_on():
    from hypnomix.ears import key
    with mock.patch.object(key, "FAST_HPSS", True):
        yield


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

    @unittest.skipUnless(APPLE_SILICON, NOT_APPLE)
    def test_spectrograms_of_every_kind_and_margin(self):
        import librosa
        from hypnomix.ears.key import hpss
        y = song()
        D = librosa.stft(y)
        C = np.abs(librosa.cqt(y, sr=SR, hop_length=512, n_bins=84))
        cases = {"complex64 stft": D, "magnitude float32": np.abs(D), "magnitude float64": np.abs(D).astype(np.float64),
                 "cqt magnitude": C}
        with fast_hpss_on():
            for name, S in cases.items():
                for margin in (1.0, 3.0, (1.0, 5.0), (2.0, 1.0)):
                    self.assertSame(hpss(S, margin=margin), librosa.decompose.hpss(S, margin=margin),
                                    f"{name}, margin {margin}")

    @unittest.skipUnless(APPLE_SILICON, NOT_APPLE)
    def test_tiny_and_odd_shapes_mirror_the_edges_as_scipy_does(self):
        import librosa
        from hypnomix.ears.key import hpss
        rng = np.random.default_rng(5)
        for rows in (1, 3, 15, 16, 31, 40):
            for cols in (1, 3, 7, 15, 16, 17, 31, 32, 45):
                S = np.abs(rng.normal(0, 1, (rows, cols))).astype(np.float32)
                S[::3, ::2] = 0.0                                   # zeros and ties
                with fast_hpss_on():
                    mine, mine3 = hpss(S), hpss(S, margin=3.0)
                with scipy_with_edges_fixed():                      # rows or cols of 3: scipy alone is not one answer
                    theirs, theirs3 = librosa.decompose.hpss(S), librosa.decompose.hpss(S, margin=3.0)
                self.assertSame(mine, theirs, f"{rows}x{cols}")
                self.assertSame(mine3, theirs3, f"{rows}x{cols}, margin 3")

    def test_two_frames_get_the_mirrored_median_scipy_means(self):
        """An axis only 2 long is where scipy (1.17, 1.18) reads before the array: the same values give different
        answers with different memory around them, so librosa's answer is not one answer there. Ours is the plain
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

    @unittest.skipUnless(APPLE_SILICON, NOT_APPLE)
    def test_percussive_whole_is_librosas(self):
        import librosa
        from hypnomix.ears.key import percussive_whole
        for dtype in (np.float32, np.float64):
            for seconds in (12.0, 0.05):                            # a song, and a blip shorter than the median's reach
                y = song(dtype, seconds)
                for margin in (1.0, 2.0):
                    with fast_hpss_on():
                        mine = percussive_whole(y, margin=margin)
                    with scipy_with_edges_fixed():                  # 0.05 s is 3 frames: the CI failure of 2.1.2
                        theirs = librosa.effects.percussive(y, margin=margin)
                    self.assertSame((mine,), (theirs,), f"{dtype.__name__}, {seconds} s, margin {margin}")

    def test_the_scipy_edge_guard_covers_every_short_axis_where_scipy_reads_outside(self):
        """The 2.1.2 CI failure, made certain: a value placed just before the array (the row before, in a bigger
        array) changes scipy's median on an axis 2 or 3 long. _scipy_reads_outside must name every length where it
        does (checked against kernels of 5 to 63), and _median31 must not read it at any length."""
        from scipy.ndimage import median_filter
        from hypnomix.ears.key import _median31, _scipy_reads_outside
        rng = np.random.default_rng(11)
        for w in (5, 15, 31, 63):
            for n in range(1, 20):
                for axis in (0, 1):
                    for fill in (np.nan, 1e9, -1e9):
                        if axis == 0:
                            A = rng.random((n + 1, 6)); A[0] = fill; S = A[1:]
                        else:
                            A = rng.random((6, n + 1)); A[:, 0] = fill; S = A[:, 1:]
                        want = definition(S, axis, w)
                        what = f"axis {n} long, window {w}, along {axis}, {fill} before it"
                        self.assertTrue(np.array_equal(_median31(S, axis, w), want), what)
                        if not _scipy_reads_outside(n, w):
                            size = [1, 1]
                            size[axis] = w
                            self.assertTrue(np.array_equal(median_filter(S, size=size, mode="reflect"), want),
                                            f"scipy reads outside where the guard says it does not: {what}")

    def test_median31_is_scipys_on_every_shape_scipy_answers(self):
        """Empty, 1-long and short axes, both float types, C and Fortran order, strided views, ties, infinities, and
        what goes to scipy itself (a NaN, an even window, other types): the same as scipy, to the last bit. 2.1.2 raised
        ValueError on an empty axis and gave a different answer where there was a NaN."""
        from scipy.ndimage import median_filter
        from hypnomix.ears.key import _median31, _scipy_reads_outside
        rng = np.random.default_rng(12)

        def same(S, axis, what, w=31):
            size = [1, 1]
            size[axis] = w
            want, got = median_filter(S, size=size, mode="reflect"), _median31(S, axis, w)
            self.assertEqual((got.dtype, got.shape), (want.dtype, want.shape), what)
            self.assertTrue(np.array_equal(got, want, equal_nan=True), what)

        for dtype in (np.float32, np.float64):
            for rows in (0, 1, 2, 3, 4, 5, 16, 17, 33):
                for cols in (0, 1, 2, 3, 4, 5, 16, 17, 33):
                    for axis in (0, 1):
                        if _scipy_reads_outside((rows, cols)[axis]):
                            continue                                # scipy is not one answer there (test above)
                        S = rng.random((rows, cols)).astype(dtype)
                        what = f"{dtype.__name__} {rows}x{cols} along {axis}"
                        same(S, axis, what)
                        same(np.asfortranarray(S), axis, what + ", Fortran order")
                        same(rng.random((2 * rows + 1, 3 * cols + 2)).astype(dtype)[1::2, 2::3], axis, what + ", view")
                        if S.size:
                            T = S.copy(); T[S > 0.6] = 0.25                                   # ties
                            T.flat[::7] = np.inf; T.flat[3::11] = -np.inf
                            same(T, axis, what + ", ties and infinities")
                            T = S.copy(); T.flat[::5] = np.nan
                            same(T, axis, what + ", NaN")
        S = rng.random((20, 40))
        same(S, 1, "even window", w=30)
        same((S * 100).astype(np.int32), 0, "int32")
        for shape, axis in (((1025, 2600), 1), ((1025, 600), 0), ((7, 40000), 1)):     # jobs that do not divide evenly
            same(rng.random(shape).astype(np.float32), axis, f"{shape} along {axis}")

    def test_median31_is_the_same_every_time_under_load_and_from_many_threads(self):
        """The 2.1.2 suspicion: a race in the worker threads. Four callers at once while four more threads keep the CPU
        busy, every answer checked against scipy, every output fully written (none of np.empty_like's leftovers)."""
        from scipy.ndimage import median_filter
        from hypnomix.ears.key import _median31
        rng = np.random.default_rng(13)
        cases = []
        for shape in ((1025, 4), (1025, 22), (1025, 431), (84, 500), (1, 40)):
            for dtype in (np.float32, np.float64):
                S = rng.random(shape).astype(dtype)
                cases += [(S, 1, median_filter(S, size=(1, 31), mode="reflect")),
                          (S, 0, median_filter(S, size=(31, 1), mode="reflect"))]
        stop, wrong, done = threading.Event(), [], []

        def busy():
            a = np.random.default_rng(0).random((200, 200))
            while not stop.is_set():
                a @ a
                np.sort(a, axis=None)

        def caller(seed):
            pick = np.random.default_rng(seed)
            for _ in range(15):
                S, axis, want = cases[pick.integers(len(cases))]
                got = _median31(S, axis)
                done.append(1)
                if not np.array_equal(got, want):
                    wrong.append((S.shape, S.dtype, axis))

        loaders = [threading.Thread(target=busy) for _ in range(4)]
        callers = [threading.Thread(target=caller, args=(k,)) for k in range(4)]
        for t in loaders + callers:
            t.start()
        for t in callers:
            t.join()
        stop.set()
        for t in loaders:
            t.join()
        self.assertEqual(len(done), 60)
        self.assertEqual(wrong, [])

    def test_the_librosa_check_is_worked_out_once_when_threads_ask_together(self):
        """_hpss_style fills a module-level cache; eight threads asking at once must work it out once and agree."""
        from hypnomix.ears import key
        from hypnomix.core import fastpyin
        import librosa
        real, calls = fastpyin.fingerprint, []

        def slow(fn):
            calls.append(fn)
            time.sleep(0.02)                                        # widen the window two threads could both enter
            return real(fn)

        cache, answers, go = [], [], threading.Barrier(8)

        def ask():
            go.wait()
            answers.append(key._hpss_style(librosa))

        with mock.patch.object(key, "_hpss_style_cache", cache), mock.patch.object(fastpyin, "fingerprint", slow):
            threads = [threading.Thread(target=ask) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(cache), 1)
        self.assertEqual(len(calls), 2)                             # hpss and softmask, once each
        self.assertEqual(len(set(answers)), 1)

    @unittest.skipUnless(__import__('hypnomix.ears.key', fromlist=['K']).FAST_HPSS, OFF)
    def test_speed_is_printed(self):
        import librosa
        from hypnomix.ears.key import hpss
        S = np.abs(librosa.stft(song(seconds=60.0)))
        t0 = time.perf_counter(); librosa.decompose.hpss(S); t1 = time.perf_counter(); hpss(S); t2 = time.perf_counter()
        print(f"\nhpss on {S.shape}: librosa {t1 - t0:.2f} s, threaded exact {t2 - t1:.2f} s")


if __name__ == "__main__":
    unittest.main()
