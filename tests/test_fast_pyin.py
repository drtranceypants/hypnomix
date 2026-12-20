"""pYIN with its candidate step done for all frames at once gives librosa's own numbers, bit for bit."""
import os
import time
import types
import unittest
from unittest import mock

import numpy as np

from tests import _isolate  # noqa: F401  (a scratch HYPNOMIX_HOME)

SR = 22050


def _signals():
    rng = np.random.default_rng(7)
    t = np.arange(int(SR * 2.0)) / SR
    vib = 220 * 2 ** (0.4 / 12 * np.sin(2 * np.pi * 5.5 * t))          # a sung note with vibrato
    voice = sum(np.sin(2 * np.pi * k * np.cumsum(vib) / SR) / k for k in range(1, 8))
    voice *= np.minimum(1, t / 0.2) * (t < 1.6)                         # a fade in, then silence
    clicks = np.zeros_like(t)
    clicks[:: SR // 8] = 1.0
    chord = sum(np.sin(2 * np.pi * f * t) for f in (261.6, 329.6, 392.0))
    return {
        "voice": (0.3 * voice).astype(np.float32),
        "noise": (0.1 * rng.standard_normal(len(t))).astype(np.float32),
        "silence": np.zeros(len(t), np.float32),
        "tone": (0.5 * np.sin(2 * np.pi * 440 * t)).astype(np.float32),
        "chord": (0.2 * chord).astype(np.float32),
        "clicks": clicks.astype(np.float32),
        "short": (0.5 * np.sin(2 * np.pi * 330 * t[: SR // 10])).astype(np.float32),
        "voice in noise": (0.3 * voice + 0.05 * rng.standard_normal(len(t))).astype(np.float32),
    }


class FastPyin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import hypnomix  # noqa: F401  (installs the swap)
        import librosa
        import librosa.core.pitch as P
        from hypnomix.core import fastpyin as F
        cls.librosa, cls.P, cls.F = librosa, P, F
        cur = getattr(P, F._NAME)
        cls.plain = staticmethod(getattr(cur, "_hypnomix_plain", cur))
        if not getattr(cur, "_hypnomix_fast", False):
            raise unittest.SkipTest(f"librosa {librosa.__version__}'s helper is not one fastpyin knows: it keeps its own")
        cls.fast = staticmethod(cur)

    def _use(self, fn):
        setattr(self.P, self.F._NAME, fn)

    def tearDown(self):
        self._use(self.fast)

    def _pyin(self, y, **kw):
        args = dict(fmin=65, fmax=1100, sr=SR, frame_length=2048, hop_length=256)
        args.update(kw)
        return self.librosa.pyin(y, **args)

    def _same(self, a, b):
        return all(np.array_equal(x, z, equal_nan=True) for x, z in zip(a, b))

    def test_the_swap_is_on_for_the_librosa_the_app_ships(self):
        self.assertIn(self.F.fingerprint(self.plain), self.F.KNOWN)
        self.assertTrue(getattr(self.P, self.F._NAME)._hypnomix_fast)

    def test_pyin_gives_librosas_answer_on_every_kind_of_sound(self):
        for name, y in _signals().items():
            for kw in ({}, {"hop_length": 220, "fmin": 80, "fmax": 900}, {"center": False}, {"beta_parameters": (1, 18)}):
                with self.subTest(sound=name, **{k: str(v) for k, v in kw.items()}):
                    self._use(self.plain)
                    a = self._pyin(y, **kw)
                    self._use(self.fast)
                    before = self.F._STATS["fast"]
                    b = self._pyin(y, **kw)
                    self.assertGreater(self.F._STATS["fast"], before)          # the fast one really ran
                    self.assertTrue(self._same(a, b))

    def test_the_helper_gives_librosas_arrays(self):
        calls = []

        def record(*args):
            calls.append(args)
            return self.plain(*args)

        self._use(record)
        for y in _signals().values():
            self._pyin(y)
        self.assertGreater(len(calls), 5)
        for args in calls:
            self.assertTrue(self._same(self.plain(*args), self.fast(*args)))

    def test_blocks_of_frames_change_nothing(self):
        calls = []
        self._use(lambda *a: calls.append(a) or self.plain(*a))
        self._pyin(np.tile(_signals()["voice in noise"], 3))
        want = self.plain(*calls[0])
        for block in (1, 7, 64, 10 ** 6):
            with self.subTest(block=block), mock.patch.object(self.F, "BLOCK", block):
                self.assertTrue(self._same(want, self.fast(*calls[0])))

    def test_ties_and_odd_values_in_the_yin_curves(self):
        calls = []
        self._use(lambda *a: calls.append(a) or self.plain(*a))
        self._pyin(_signals()["voice"])
        args = list(calls[0])
        rng = np.random.default_rng(1)
        frames = args[0]
        for kind in ("ties", "nan", "flat", "one frame", "two lags"):
            yf = frames.copy()
            if kind == "ties":
                yf = np.round(rng.random(yf.shape) * 4) / 4                 # many equal troughs and heights
            elif kind == "nan":
                yf[rng.random(yf.shape) < 0.01] = np.nan
            elif kind == "flat":
                yf[:] = 0.5
            elif kind == "one frame":
                yf = yf[:, :1].copy()
            else:
                yf = yf[:2].copy()
            a = list(args)
            a[0] = yf
            if self.F.KNOWN[self.F.fingerprint(self.plain)] == "0.11":      # 0.11 hands in the parabolic shifts too
                a[1] = args[1][: yf.shape[0], : yf.shape[1]]
            with self.subTest(kind=kind):
                self.assertTrue(self._same(self.plain(*a), self.fast(*a)))

    def test_numpy_localmin_is_librosas(self):
        import librosa
        import numpy as np
        from hypnomix.core.fastpyin import localmin0
        rng = np.random.default_rng(11)
        for rows in (2, 3, 4, 17, 400):
            for cols in (1, 5, 64):
                for dtype in (np.float32, np.float64):
                    x = rng.integers(0, 4, (rows, cols)).astype(dtype)          # many ties
                    x[rng.random(x.shape) < 0.05] = np.nan
                    x[rng.random(x.shape) < 0.05] = np.inf
                    want = librosa.util.localmin(x, axis=0)
                    self.assertTrue(np.array_equal(localmin0(np, x), want), (rows, cols, dtype))
                    wide = rng.normal(size=(rows, cols * 3)).astype(dtype)[:, ::3]   # a strided view, as blocks are
                    self.assertTrue(np.array_equal(localmin0(np, wide), librosa.util.localmin(wide, axis=0)))

    def test_anything_unusual_goes_to_librosa(self):
        calls = []
        self._use(lambda *a: calls.append(a) or self.plain(*a))
        self._pyin(_signals()["tone"])
        a = list(calls[0])
        a[0] = a[0][:1].copy()                                              # a single lag: librosa's own business
        if self.F.KNOWN[self.F.fingerprint(self.plain)] == "0.11":
            a[1] = a[1][:1]
        before = self.F._STATS["plain"]
        try:
            want = self.plain(*a)
        except Exception as e:                                              # whatever librosa does, the same
            with self.assertRaises(type(e)):
                self.fast(*a)
        else:
            self.assertTrue(self._same(want, self.fast(*a)))
        self.assertEqual(self.F._STATS["plain"], before + 1)

    def test_an_unknown_helper_or_the_switch_keeps_librosas_own(self):
        def other(*a):                  # not a helper fastpyin was written against
            return a
        mod = types.SimpleNamespace(**{"util": self.librosa.util, "__pyin_helper": other})
        self.assertFalse(self.F.patch(mod))
        self.assertIs(getattr(mod, "__pyin_helper"), other)
        mod2 = types.SimpleNamespace(**{"util": self.librosa.util, "__pyin_helper": self.plain})
        with mock.patch.dict(os.environ, {"HYPNOMIX_FAST_PYIN": "0"}):
            self.assertFalse(self.F.patch(mod2))
        self.assertIs(getattr(mod2, "__pyin_helper"), self.plain)
        self.assertTrue(self.F.patch(mod2))
        self.assertTrue(getattr(mod2, "__pyin_helper")._hypnomix_fast)
        self.F.unpatch(mod2)
        self.assertIs(getattr(mod2, "__pyin_helper"), self.plain)

    def test_speed(self):
        y = np.tile(_signals()["voice in noise"], 8)                         # 16 s
        best = {}
        for _ in range(2):
            for name, fn in (("librosa", self.plain), ("fast", self.fast)):
                self._use(fn)
                t = time.perf_counter()
                self._pyin(y)
                best[name] = min(best.get(name, 1e9), time.perf_counter() - t)
        print(f"\npyin on 16 s: librosa's helper {best['librosa']:.2f} s, all frames at once {best['fast']:.2f} s")


if __name__ == "__main__":
    unittest.main()
