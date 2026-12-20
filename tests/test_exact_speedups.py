"""Three speed-ups that must never change a decision, each proved against the old way on the same input:

1. studio/stacktime.py: the warp's repeat search and macro_phrase_align's envelope match use an FFT screen and
   recompute exactly, with the direct dot product, every output a decision could depend on.
2. app/daw_sample_flip.py: sample-pad window scoring screens in float32, re-scores the contenders in float64.
3. app/daw_harmonic.py: HPSS through ears/key.py (threaded median filters, blocks) instead of librosa's.

OLD = the code path the module had before (the FFT switch turned off; the float64 reference function; librosa).
Timings are printed, not asserted."""
from __future__ import annotations

import contextlib
import time
import unittest
from unittest import mock

import numpy as np

from hypnomix.studio import stacktime as ST
from hypnomix.app import daw_sample_flip as SF
from hypnomix.app import daw_harmonic as DH
from tests.test_stacktime import voice

SR = 22050


@contextlib.contextmanager
def old_correlation():
    old = ST._FFT_MIN_WORK
    ST._FFT_MIN_WORK = 10 ** 18
    try:
        yield
    finally:
        ST._FFT_MIN_WORK = old


@contextlib.contextmanager
def fft_everywhere():
    old = ST._FFT_MIN_WORK
    ST._FFT_MIN_WORK = 1
    try:
        yield
    finally:
        ST._FFT_MIN_WORK = old


def signals(sr=SR, n_s=6.0):
    """name -> (n, 1) float64: real-ish singing, tones, chords, noise, clicks, silence, constants, periodic ties."""
    n = int(n_s * sr)
    t = np.arange(n) / sr
    rng = np.random.default_rng(7)
    out = {}
    out["voice"] = voice(220.0, list(np.arange(0.4, n_s - 0.6, 0.45)), n_s)
    out["sine"] = np.sin(2 * np.pi * 220 * t)[:, None]
    out["chord"] = sum(np.sin(2 * np.pi * f * t) for f in (220, 277.18, 329.63))[:, None] * 0.3
    out["noise"] = rng.standard_normal((n, 1)) * 0.2
    clicks = np.zeros((n, 1))
    clicks[::sr // 8] = 1.0
    out["clicks"] = clicks                                          # exactly periodic: equal peaks everywhere
    out["silence"] = np.zeros((n, 1))
    out["constant"] = np.full((n, 1), 0.25)
    sq = np.sign(np.sin(2 * np.pi * 100 * t))[:, None] * 0.3        # square wave: flat-topped ties
    out["square"] = sq
    gated = np.sin(2 * np.pi * 330 * t)[:, None] * (np.sin(2 * np.pi * 0.7 * t) > 0)[:, None]
    out["gated_sine_with_zeros"] = gated
    out["tone_in_noise"] = out["sine"] * 0.1 + rng.standard_normal((n, 1)) * 0.001
    return out


def plans(n_s, sr_seed):
    rng = np.random.default_rng(sr_seed)
    k = int(n_s / ST.FR_S) + 1
    return {
        "walk": np.clip(np.cumsum(rng.normal(0, 0.6, k)), -12, 12),
        "steps": np.repeat(rng.uniform(-9, 9, k // 40 + 1), 40)[:k],
        "ramp": np.linspace(-8, 8, k),
        "sine": 6 * np.sin(np.arange(k) / 17.0),
    }


class WarpIdentical(unittest.TestCase):
    def check(self, y, o, sr=SR, **kw):
        with old_correlation():
            a, ma = ST.warp(y, sr, o, detail=True, **kw)
        b, mb = ST.warp(y, sr, o, detail=True, **kw)
        c, mc = None, None
        with fft_everywhere():
            c, mc = ST.warp(y, sr, o, detail=True, **kw)
        for got, mg in ((b, mb), (c, mc)):
            self.assertTrue(np.array_equal(a, got))
            self.assertTrue(np.array_equal(ma, mg))

    def test_every_signal_and_plan(self):
        for name, y in signals().items():
            for pname, o in plans(6.0, 3).items():
                with self.subTest(signal=name, plan=pname):
                    self.check(y, o)

    def test_other_search_settings_and_rates(self):
        y = signals()["voice"]
        o = plans(6.0, 5)["walk"]
        for kw in (dict(search_s=0.004), dict(search_s=0.03, debt_s=0.02), dict(frame_s=0.02), dict(debt_s=0.08)):
            with self.subTest(**kw):
                self.check(y, o, **kw)
        for sr in (16000, 44100):
            with self.subTest(sr=sr):
                s = signals(sr, 3.0)
                self.check(s["voice"], plans(3.0, 9)["steps"], sr=sr)
                self.check(s["clicks"], plans(3.0, 9)["walk"], sr=sr)

    def test_float32_input_stays_on_the_direct_path(self):
        y = signals()["voice"].astype(np.float32)
        self.check(y, plans(6.0, 2)["walk"])

    def test_corr_decide_matches_the_rule_on_ties_and_near_ties(self):
        rng = np.random.default_rng(11)
        base = np.sin(np.arange(1500) * 0.31)
        cases = [
            np.tile(base[:100], 40),                                   # exactly periodic: tied peaks
            np.sin(np.arange(4000) * 0.05),
            rng.standard_normal(4000),
            np.zeros(4000) + 1e-3 * rng.standard_normal(4000),
            np.concatenate([np.zeros(1500), rng.standard_normal(1000), np.zeros(1500)]),
        ]
        for k, seg in enumerate(cases):
            ref = np.ascontiguousarray(seg[500:1500]) if k != 3 else np.ascontiguousarray(seg[500:1500] + 0.5)
            m, n_out = len(ref), len(seg) - len(ref) + 1
            cs = np.concatenate([[0.0], np.cumsum(seg * seg)])
            en = cs[m:m + n_out] - cs[:n_out]
            den = np.sqrt(np.maximum(en * float(ref @ ref), 1e-20))
            direct = np.correlate(seg, ref, "valid")
            for forced in (True, False):
                with fft_everywhere():
                    num = ST._corr_decide(seg, ref, den, forced, 0.7, 0.05)
                ncc_n, ncc_d = num / den, direct / den
                self.assertEqual(int(np.argmax(ncc_n)), int(np.argmax(ncc_d)))
                if not forced:
                    def ok(ncc):
                        top = float(ncc.max())
                        o = ncc >= max(0.7, top - 0.05)
                        o[1:-1] &= (ncc[1:-1] >= ncc[:-2]) & (ncc[1:-1] >= ncc[2:])
                        o[0] = o[-1] = False
                        return o
                    self.assertTrue(np.array_equal(ok(ncc_n), ok(ncc_d)))

    def test_timing_report(self):
        sr = 44100
        n_s = 90.0
        s = signals(sr, 3.0)["voice"]
        y = np.tile(s, (int(n_s // 3), 1))
        o = np.clip(np.cumsum(np.random.default_rng(1).normal(0, 0.6, int(n_s / ST.FR_S) + 1)), -12, 12)
        with old_correlation():
            t = time.perf_counter()
            a = ST.warp(y, sr, o)
            t_old = time.perf_counter() - t
        t = time.perf_counter()
        b = ST.warp(y, sr, o)
        t_new = time.perf_counter() - t
        print(f"\n[speedup] stacktime.warp {n_s:.0f} s @ {sr}: old {t_old:.2f} s, new {t_new:.2f} s ({t_old / t_new:.1f}x)")
        self.assertTrue(np.array_equal(a, b))


class MacroPhraseIdentical(unittest.TestCase):
    def stack(self, shift_s, n_s=14.0, sr=SR):
        times = [0.5, 2.6, 5.0, 7.4, 9.9]
        lead = voice(220.0, times, n_s, dur=1.4, ends=None)
        late = voice(294.0, [t + shift_s for t in times], n_s, dur=1.4, seed=1)
        return {"lead": lead, "bv": late}

    def check(self, audio, sr=SR, **kw):
        with old_correlation():
            a, ma = ST.macro_phrase_align(audio, sr, "lead", **kw)
        for ctx in (contextlib.nullcontext, fft_everywhere):
            with ctx():
                b, mb = ST.macro_phrase_align(audio, sr, "lead", **kw)
            self.assertEqual(ma, mb)
            for p in a:
                self.assertTrue(np.array_equal(a[p], b[p]))

    def test_shifted_stacks(self):
        for sh in (0.0, 0.08, 0.2, -0.15, 0.45, -0.6):
            with self.subTest(shift=sh):
                self.check(self.stack(sh))

    def test_other_signals_and_ties(self):
        s = signals(SR, 8.0)
        for name in ("sine", "chord", "noise", "clicks", "silence", "constant", "square", "gated_sine_with_zeros"):
            with self.subTest(signal=name):
                self.check({"lead": s[name], "bv": np.roll(s[name], int(0.1 * SR), axis=0)})
                self.check({"lead": s[name], "bv": s["voice"]}, min_corr=0.0, min_gain=0.0, min_shift_s=0.0)
        with self.subTest("all-zero part"):
            self.check({"lead": s["voice"], "bv": np.zeros_like(s["voice"])})

    def test_dots_decide_matches_argmax_and_zero(self):
        rng = np.random.default_rng(5)
        for kind in ("rand", "periodic", "const", "zeros_mix"):
            n_ek = 300
            er = {"rand": rng.random(2500), "periodic": np.tile(rng.random(50), 50),
                  "const": np.ones(2500), "zeros_mix": np.concatenate([np.zeros(1000), rng.random(500), np.zeros(1000)])}[kind]
            ek = np.ascontiguousarray(er[700:700 + n_ek] + (0.0 if kind != "const" else 0.0))
            n_pos = len(er) - n_ek + 1
            cs = np.concatenate([[0.0], np.cumsum(er * er)])
            den = np.sqrt(np.maximum(cs[n_ek:] - cs[:-n_ek], 1e-12)) * float(np.linalg.norm(ek) or 1.0)
            pen = 0.06 * np.abs(np.arange(n_pos) - 700) * 0.005
            direct = np.correlate(er, ek, mode="valid")
            for zero_i in (0, 700, n_pos - 1):
                with fft_everywhere():
                    d = ST._dots_decide(er, ek, den, pen, zero_i)
                best_d = int(np.argmax(direct / den - pen))
                best_n = int(np.argmax(d / den - pen))
                self.assertEqual(best_d, best_n)
                self.assertEqual(direct[best_d], d[best_n])
                self.assertEqual(direct[zero_i], d[zero_i])

    def test_timing_report(self):
        n_s = 120.0
        times = list(np.arange(0.5, n_s - 3, 2.4))
        lead = voice(220.0, times, n_s, dur=1.4)
        late = voice(294.0, [t + 0.2 for t in times], n_s, dur=1.4, seed=1)
        audio = {"lead": lead, "bv": late}
        with old_correlation():
            t = time.perf_counter()
            a, ma = ST.macro_phrase_align(audio, SR, "lead")
            t_old = time.perf_counter() - t
        t = time.perf_counter()
        b, mb = ST.macro_phrase_align(audio, SR, "lead")
        t_new = time.perf_counter() - t
        print(f"\n[speedup] stacktime.macro_phrase_align {n_s:.0f} s: old {t_old * 1000:.0f} ms, new {t_new * 1000:.0f} ms ({t_old / t_new:.2f}x)")
        self.assertEqual(ma, mb)


class PadWindowsIdentical(unittest.TestCase):
    def check(self, y32, win_n, hop_n):
        y64 = SF._to_stereo_f64(y32)
        old = SF._top_pad_windows_exact(y64, win_n, hop_n)
        self.assertEqual(old, SF._top_pad_windows(y64, win_n, hop_n, y32 if y32.ndim == 2 and y32.shape[1] >= 2 else None))
        self.assertEqual(old, SF._top_pad_windows(y64, win_n, hop_n, None))

    def test_signals(self):
        sr = 22050
        rng = np.random.default_rng(3)
        n = sr * 40
        t = np.arange(n) / sr
        base = {
            "noise": rng.standard_normal((n, 2)) * 0.1,
            "swell": (np.sin(2 * np.pi * 110 * t) * (0.01 + t / t[-1]))[:, None] * np.ones((1, 2)),
            "silence": np.zeros((n, 2)),
            "constant": np.full((n, 2), 0.1),                       # every window tied
            "periodic": np.tile(rng.standard_normal((sr // 2, 2)), (80, 1)) * 0.2,       # tied windows to the last bit
            "mono": rng.standard_normal((n, 1)) * 0.1,
            "quiet": rng.standard_normal((n, 2)) * 1e-4,            # on the 2e-4 bar
            "bar": rng.standard_normal((n, 2)) * 2e-4,
            "clicks": np.zeros((n, 2)),
            "tiny": rng.standard_normal((n, 2)) * 1e-30,
            "three_ch": rng.standard_normal((n, 3)) * 0.1,
        }
        base["clicks"][::sr * 2] = 0.9
        for name, y in base.items():
            y = y.astype(np.float32)
            for win_n, hop_n in ((sr, sr), (2 * sr, sr), (sr // 4, sr // 4), (3 * sr, 2 * sr), (sr // 2, sr // 16)):
                with self.subTest(signal=name, win=win_n, hop=hop_n):
                    self.check(y, win_n, hop_n)

    def test_near_tie_windows(self):
        sr = 8000
        rng = np.random.default_rng(1)
        for k in range(30):
            n_win = 24
            unit = rng.standard_normal((sr, 2))
            gains = 0.3 * (1 + rng.choice([0.0, 1e-7, -1e-7, 1e-5, 1e-6, 1e-4], n_win))
            y = np.concatenate([unit * g for g in gains]).astype(np.float32)      # windows equal or within 1e-7 of each other
            self.check(y, sr, sr)

    def test_non_finite_falls_back(self):
        y = np.random.default_rng(2).standard_normal((44100 * 20, 2)).astype(np.float32) * 0.1
        y[1000, 0] = np.nan
        y[44100 * 5, 1] = np.inf
        self.check(y, 44100, 44100)

    def test_timing_report(self):
        sr = 44100
        y = (np.random.default_rng(0).standard_normal((180 * sr, 2)) * 0.1).astype(np.float32)
        y64 = SF._to_stereo_f64(y)
        win, hop = 2 * sr // 2, sr // 4
        t = time.perf_counter()
        a = SF._top_pad_windows_exact(y64, win, hop)
        t_old = time.perf_counter() - t
        t = time.perf_counter()
        b = SF._top_pad_windows(y64, win, hop, y)
        t_new = time.perf_counter() - t
        print(f"\n[speedup] sample-pad window scoring 180 s @ {sr}, hop 0.25 s: old {t_old * 1000:.0f} ms, new {t_new * 1000:.0f} ms ({t_old / t_new:.2f}x)")
        self.assertEqual(a, b)


def _librosa_harmonic(y, margin=3, n_fft=2048, block_s=60.0, sr=22050):
    import librosa
    return librosa.effects.harmonic(y, margin=margin)


class HarmonicIdentical(unittest.TestCase):
    def test_key_harmonic_is_librosa_to_the_last_bit(self):
        from hypnomix.ears import key
        rng = np.random.default_rng(0)
        sr = 22050
        for sr_arg in (8000, 22050, 44100, 96000):
            n_s = 140 if sr_arg == 22050 else 70
            t = np.arange(n_s * sr) / sr
            for dt in (np.float32, np.float64):
                sig = (0.3 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 330 * t) * (np.sin(t * 2) > 0)
                       + 0.1 * rng.standard_normal(len(t)) * (np.sin(t * 7) > 0.9)).astype(dt)
                with self.subTest(sr=sr_arg, dtype=dt.__name__):
                    a = _librosa_harmonic(sig, margin=2.0)
                    b = key.harmonic(sig, margin=2.0, sr=sr_arg)
                    self.assertEqual(a.dtype, b.dtype)
                    self.assertTrue(np.array_equal(a, b))

    def test_short_noise_clicks_and_silence(self):
        from hypnomix.ears import key
        rng = np.random.default_rng(4)
        cases = [rng.standard_normal(4096), rng.standard_normal(30000) * 0.1, np.zeros(10000),
                 np.pad(np.ones(1), (5000, 5000)), np.sin(np.arange(50000) * 0.2), np.full(9000, 0.2)]
        for k, y in enumerate(cases):
            for dt in (np.float32, np.float64):
                with self.subTest(case=k, dtype=dt.__name__):
                    self.assertTrue(np.array_equal(_librosa_harmonic(y.astype(dt), margin=2.0), key.harmonic(y.astype(dt), margin=2.0, sr=SR)))

    def test_analysis_labels_are_identical(self):
        from tests.test_daw_harmonic import _synth_chord_segment, _synth_bass_segment
        bpm = 120.0
        bar = 4 * 60.0 / bpm
        prog = [[48, 52, 55], [53, 57, 60], [43, 47, 50, 53], [45, 48, 52]]
        harm = np.concatenate([_synth_chord_segment(c, bar, with_click=True) for c in prog * 2])
        bass = np.concatenate([_synth_bass_segment(c[0] - 12, bar) for c in prog * 2])
        rng = np.random.default_rng(1)
        noise = (rng.standard_normal(len(harm)) * 0.05).astype(np.float32)
        for name, h, b in (("chords", harm, bass), ("chords_no_bass", harm, None), ("noise", noise, None),
                           ("chords+noise", harm + noise, bass), ("silence", np.zeros(SR * 8, np.float32), None)):
            with self.subTest(name):
                new = DH.analyze_harmony_subbar(h, b, sr=SR, bpm=bpm, bars=8, cap_bars=False)
                with mock.patch("hypnomix.ears.key.harmonic", _librosa_harmonic):
                    old = DH.analyze_harmony_subbar(h, b, sr=SR, bpm=bpm, bars=8, cap_bars=False)
                self.assertEqual(repr(old), repr(new))

    def test_timing_report(self):
        from hypnomix.ears import key
        import librosa
        sr = 44100
        t = np.arange(150 * sr) / sr
        y = (0.3 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 330 * t) * (np.sin(t * 2) > 0)).astype(np.float32)
        t0 = time.perf_counter()
        a = librosa.effects.harmonic(y, margin=2.0)
        t1 = time.perf_counter()
        b = key.harmonic(y, margin=2.0, sr=sr)
        t2 = time.perf_counter()
        print(f"\n[speedup] HPSS harmonic 150 s @ {sr}: librosa {t1 - t0:.1f} s, ears.key {t2 - t1:.1f} s ({(t1 - t0) / (t2 - t1):.1f}x)")
        self.assertTrue(np.array_equal(a, b))


if __name__ == "__main__":
    unittest.main()
