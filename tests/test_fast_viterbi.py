"""The faster Viterbi for librosa's pitch tracker gives exactly the plain answer (path and log-probability)."""
import os
import unittest

import numpy as np

from tests import _isolate  # noqa: F401  (a scratch HYPNOMIX_HOME)


class FastViterbi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import hypnomix  # noqa: F401  (installs the swap)
        import librosa.sequence as LS
        from hypnomix.core import fastviterbi as F
        cls.LS, cls.F = LS, F
        raw = getattr(LS._viterbi, "_hypnomix_plain", LS._viterbi)
        cls.raw = staticmethod(raw)
        cls.plain = staticmethod(F.exact(raw))       # librosa 1.0 takes a 4th argument (-inf: the exact, full search)

    def _pyin_like(self, n_pitch=60, width=9, T=80, seed=0, sp=0.01):
        LS = self.LS
        rng = np.random.default_rng(seed)
        tr = np.kron(LS.transition_loop(2, 1 - sp), LS.transition_local(n_pitch, width, window="triangle", wrap=False))
        S = tr.shape[0]
        prob = rng.random((S, T)) ** 3
        prob /= prob.sum(0)
        tiny = np.finfo(float).tiny
        return (np.log(prob.T + tiny).copy(), np.log(tr + tiny), np.log(np.ones(S) / S + tiny))

    def test_same_path_and_probability_on_random_pyin_like_input(self):
        for seed in range(6):
            lp, lt, li = self._pyin_like(seed=seed)
            a = self.F.viterbi(lp, lt, li, self.plain)
            b = self.plain(lp, lt, li)
            self.assertTrue(np.array_equal(a[0], b[0]))
            self.assertTrue(np.array_equal(a[1], b[1]))
        self.assertGreater(self.F._STATS["fast"], 0)

    def test_ties_go_to_the_lowest_state(self):
        lp, lt, li = self._pyin_like(T=30)
        lp[:] = lp[0]                                  # every frame alike: many equal sums
        a = self.F.viterbi(lp, lt, li, self.plain)
        b = self.plain(lp, lt, li)
        self.assertTrue(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]))
        lp2 = np.zeros_like(lp)                        # nothing tells the states apart at all
        li2 = np.zeros(lp.shape[1])
        a = self.F.viterbi(lp2, lt, li2, self.plain)
        b = self.plain(lp2, lt, li2)
        self.assertTrue(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]))

    def test_a_dense_matrix_is_left_to_librosa(self):
        rng = np.random.default_rng(3)
        S, T = 12, 20
        lt = np.log(rng.random((S, S)) + 0.01)
        lp = np.log(rng.random((T, S)) + 0.01)
        li = np.log(np.ones(S) / S)
        before = dict(self.F._STATS)
        a = self.F.viterbi(lp, lt, li, self.plain)
        self.assertEqual(self.F._STATS["plain"], before["plain"] + 1)
        b = self.plain(lp, lt, li)
        self.assertTrue(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]))

    def test_pyin_on_a_voice_like_signal_is_identical(self):
        import librosa
        sr = 22050
        t = np.arange(int(sr * 2.5)) / sr
        f = 220 * 2 ** (np.round(np.sin(t * 2.0) * 3) / 12)
        y = (0.4 * np.sin(2 * np.pi * np.cumsum(f) / sr) + 0.05 * np.random.default_rng(0).standard_normal(len(t))).astype(np.float32)
        fast = librosa.pyin(y, fmin=65, fmax=1100, sr=sr, frame_length=2048, hop_length=512)
        librosa.sequence._viterbi = self.raw
        try:
            plain = librosa.pyin(y, fmin=65, fmax=1100, sr=sr, frame_length=2048, hop_length=512)
        finally:
            self.F.patch(self.LS)
        for x, z in zip(fast, plain):
            self.assertTrue(np.array_equal(x, z, equal_nan=True))

    def test_the_way_back(self):
        old = os.environ.get("HYPNOMIX_FAST_VITERBI")
        try:
            os.environ["HYPNOMIX_FAST_VITERBI"] = "0"
            self.assertFalse(self.F.enabled())
            os.environ["HYPNOMIX_FAST_VITERBI"] = "1"
            self.assertTrue(self.F.enabled())
        finally:
            if old is None:
                os.environ.pop("HYPNOMIX_FAST_VITERBI", None)
            else:
                os.environ["HYPNOMIX_FAST_VITERBI"] = old


if __name__ == "__main__":
    unittest.main()
