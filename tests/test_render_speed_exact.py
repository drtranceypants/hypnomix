"""The remix render made faster: the sweeping low-pass within rounding of scipy's own design, the shimmer reverb and
the pad's voices bit for bit.

Before: `signal.butter(2, ...)` for every 256-sample block (about 4,200 calls in a 36 s render, most of the filter's
time). Now `_butter2_lowpass_sos` follows scipy's steps for every block together. A coefficient can differ from scipy's
in the last bit (tolerance: 1e-15 relative); the filtered audio stays within 1e-12 of the per-block scipy design (more
than 200 dB under the signal). The reverb filters its four delay lines in one call each and works out the modulated
delays once, not per block: the same numbers, compared here with the reverb as it was. The pad works out a note's
seven voices on threads and adds them in voice order: the same as one after the other. The 4x oversampling of the
limiter resamples the two channels side by side: the same numbers as scipy's stereo call.
"""
from __future__ import annotations
import math
import time
import unittest
from unittest import mock

import numpy as np
from scipy import signal

from tests import _isolate  # noqa: F401  (a scratch HYPNOMIX_HOME)
from hypnomix.app import daw_render as R

_sos_filter_stereo = R._sos_filter_stereo        # what the reference reverb below calls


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


def _shimmer_reference(
    stereo: np.ndarray,
    sr: int,
    wet_curve: np.ndarray,
    drop_cut_samples: list[int] | None = None,
) -> np.ndarray:
    """hypnomix.app.daw_render._shimmer_plate_reverb as it was before 2.1.2 (line by line, block by block)."""
    if not np.all(np.isfinite(stereo)):
        stereo = np.nan_to_num(stereo, nan=0.0, posinf=0.0, neginf=0.0)
    if not np.all(np.isfinite(wet_curve)):
        wet_curve = np.nan_to_num(wet_curve, nan=0.0, posinf=0.0, neginf=0.0)
    n = stereo.shape[0]
    if n == 0:
        return stereo.copy()

    # Prime-ish delay lengths in samples (~29, 37, 43, 53 ms) for dense, metallic-free plate tail
    base_delays = [
        max(64, int(round(0.0293 * sr))),
        max(64, int(round(0.0371 * sr))),
        max(64, int(round(0.0439 * sr))),
        max(64, int(round(0.0537 * sr))),
    ]
    block = 256
    mod_scale = float(sr) / 48000.0
    buf_len = max(base_delays) + block + max(32, int(math.ceil(8.0 * mod_scale)) + 16)
    lines = np.zeros((4, buf_len), dtype=np.float64)
    write_pos = 0

    # Pre-damp input + 20 Hz 1st-order DC blocker so reverb tail is silky warm and never builds DC
    nyq = 0.5 * sr
    sos_pre = signal.butter(2, min(4200.0 / nyq, 0.9), btype="lowpass", output="sos")
    pre_in = _sos_filter_stereo(stereo, sos_pre)
    dc_r = math.exp(-2.0 * math.pi * 20.0 / float(sr))
    dc_g = 0.5 * (1.0 + dc_r)
    dc_b = np.array([dc_g, -dc_g], dtype=np.float64)
    dc_a = np.array([1.0, -dc_r], dtype=np.float64)
    pre_in[:, 0] = signal.lfilter(dc_b, dc_a, pre_in[:, 0])
    pre_in[:, 1] = signal.lfilter(dc_b, dc_a, pre_in[:, 1])

    # Sort drop cut points
    cuts = sorted(int(c) for c in (drop_cut_samples or []) if 0 < int(c) < n)
    cut_idx = 0

    wet_out = np.zeros((n, 2), dtype=np.float64)
    # 4x4 normalized Hadamard feedback matrix (energy-preserving orthogonal mixing)
    H = 0.5 * np.array([
        [1.0,  1.0,  1.0,  1.0],
        [1.0, -1.0,  1.0, -1.0],
        [1.0,  1.0, -1.0, -1.0],
        [1.0, -1.0, -1.0,  1.0],
    ], dtype=np.float64)

    # 1-pole damping + DC-blocker state per delay line (SR-scaled pole radius matches 48 kHz centroid)
    lp_state = np.zeros(4, dtype=np.float64)
    dc_zi = np.zeros((4, 1), dtype=np.float64)
    damp_a = 0.42 ** (48000.0 / float(sr))
    b_damp = np.array([1.0 - damp_a], dtype=np.float64)
    a_damp = np.array([1.0, -damp_a], dtype=np.float64)
    fb_gain = 0.78

    for start in range(0, n, block):
        end = min(n, start + block)
        blen = end - start

        # Hard-cut reverb tail right at Drop Beat 1!
        while cut_idx < len(cuts) and cuts[cut_idx] < end:
            lines.fill(0.0)
            lp_state.fill(0.0)
            dc_zi.fill(0.0)
            cut_idx += 1

        # Read 4 delayed blocks with continuous fractional linear interpolation on modulated taps 1 & 3
        idx_i = np.arange(blen, dtype=np.int64)
        idx_f = idx_i.astype(np.float64)
        t_vec = (start + idx_f) / float(sr)
        mod1_vec = 4.0 * mod_scale * np.sin(2.0 * math.pi * 0.43 * t_vec)
        mod3_vec = 5.0 * mod_scale * np.cos(2.0 * math.pi * 0.31 * t_vec)
        delay_vecs = (
            np.full(blen, float(base_delays[0]), dtype=np.float64),
            np.maximum(32.0, float(base_delays[1]) + mod1_vec),
            np.full(blen, float(base_delays[2]), dtype=np.float64),
            np.maximum(32.0, float(base_delays[3]) + mod3_vec),
        )

        read_vecs = np.empty((4, blen), dtype=np.float64)
        for ch in range(4):
            fpos = (write_pos + idx_f - delay_vecs[ch]) % buf_len
            f_floor = np.floor(fpos)
            i0 = f_floor.astype(np.int64) % buf_len
            i1 = (i0 + 1) % buf_len
            frac = fpos - f_floor
            read_vecs[ch] = (1.0 - frac) * lines[ch, i0] + frac * lines[ch, i1]

        # Apply Hadamard feedback mixing + warm SR-scaled damping + feedback DC blocker
        mixed = H @ read_vecs
        damped = np.empty_like(mixed)
        for ch in range(4):
            prev = lp_state[ch]
            d_ch, _ = signal.lfilter(b_damp, a_damp, mixed[ch], zi=np.array([prev * damp_a]))
            lp_state[ch] = float(d_ch[-1]) if blen > 0 else prev
            damped[ch], dc_zi[ch] = signal.lfilter(dc_b, dc_a, d_ch, zi=dc_zi[ch])

        in_l = pre_in[start:end, 0]
        in_r = pre_in[start:end, 1]
        in_mid = 0.5 * (in_l + in_r)
        in_side = 0.5 * (in_l - in_r)

        wpos = (write_pos + idx_i) % buf_len
        lines[0, wpos] = in_l * 0.5 + fb_gain * damped[0]
        lines[1, wpos] = in_r * 0.5 + fb_gain * damped[1]
        lines[2, wpos] = in_mid * 0.5 + fb_gain * damped[2]
        lines[3, wpos] = in_side * 0.5 + fb_gain * damped[3]

        wet_out[start:end, 0] = 0.5 * (read_vecs[0] + read_vecs[2])
        wet_out[start:end, 1] = 0.5 * (read_vecs[1] - read_vecs[3])

        write_pos = (write_pos + blen) % buf_len

    # Subtle shimmer sheen (octave-up harmonic whisper blended at 8% into wet)
    shimmer = np.tanh(wet_out * 1.4) * 0.08
    wet_total = wet_out + shimmer

    # Apply smooth drop-cut fade (2 ms) right at cut points so zero clicks occur
    fade_n = max(1, int(0.002 * sr))
    for c in cuts:
        f0 = max(0, c - fade_n)
        if c > f0:
            ramp = np.linspace(1.0, 0.0, c - f0, dtype=np.float64)[:, None]
            wet_total[f0:c] *= ramp

    w = np.clip(wet_curve, 0.0, 0.85)[:, None]
    return stereo * (1.0 - 0.35 * w) + wet_total * w


class ShimmerReverb(unittest.TestCase):
    def test_the_reverb_is_the_same_bit_for_bit(self):
        rng = np.random.default_rng(4)
        for sr in (44100, 48000, 22050):
            for n in (sr * 3 + 77, 300, 256, 1):
                x = rng.standard_normal((n, 2)) * 0.2
                wet = np.clip(0.3 + 0.2 * np.sin(np.arange(n) / sr), 0, 0.82)
                for cuts in (None, [n // 3, n // 2], [0, n + 5]):
                    with self.subTest(sr=sr, n=n, cuts=cuts):
                        want = _shimmer_reference(x, sr, wet_curve=wet, drop_cut_samples=cuts)
                        got = R._shimmer_plate_reverb(x, sr, wet_curve=wet, drop_cut_samples=cuts)
                        self.assertTrue(np.array_equal(got, want))

    def test_speed(self):
        sr = 48000
        x = np.random.default_rng(6).standard_normal((sr * 10, 2)) * 0.2
        wet = np.full(len(x), 0.4)
        best = {}
        for _ in range(2):
            for name, fn in (("before", _shimmer_reference), ("now", R._shimmer_plate_reverb)):
                t = time.perf_counter()
                fn(x, sr, wet_curve=wet)
                best[name] = min(best.get(name, 1e9), time.perf_counter() - t)
        print(f"\nshimmer reverb, 10 s: before {best['before']:.2f} s, now {best['now']:.2f} s")


class PadVoices(unittest.TestCase):
    def test_threaded_voices_are_the_one_by_one_pad(self):
        rng = np.random.default_rng(3)
        notes = [{"start": b * 4.0 + k * 0.5, "dur": float(rng.choice([0.25, 1.0, 4.0, 40.0])),
                  "pitch": int(48 + rng.integers(0, 24)), "vel": int(rng.integers(1, 128))}
                 for b in range(6) for k in range(3)]
        for sr in (44100, 48000):
            n = int(6 * 4 * 60 / 140 * sr)
            with self.subTest(sr=sr):
                with mock.patch.object(R.os, "cpu_count", return_value=1):           # no pool: a plain loop
                    want = R._synth_atmospheric_pad(notes, n, sr, 140.0, {}, [n // 3])
                got = R._synth_atmospheric_pad(notes, n, sr, 140.0, {}, [n // 3])
                self.assertTrue(np.array_equal(got, want))
                self.assertGreater(np.abs(got).max(), 0.0)


class Oversampling(unittest.TestCase):
    def test_side_by_side_channels_are_scipys_stereo_call(self):
        rng = np.random.default_rng(8)
        for n in (48000 * 3 + 7, 48000, 1000, 3):
            for dtype in (np.float64, np.float32):
                x = rng.standard_normal((n, 2)).astype(dtype)
                for up, down in ((4, 1), (1, 4)):
                    with self.subTest(n=n, dtype=dtype.__name__, up=up, down=down):
                        want = signal.resample_poly(x, up, down, axis=0)
                        got = R._resample_poly_stereo(x, up, down)
                        self.assertEqual(got.dtype, want.dtype)
                        self.assertTrue(np.array_equal(got, want))
        mono = rng.standard_normal(60000)
        self.assertTrue(np.array_equal(R._resample_poly_stereo(mono, 4, 1), signal.resample_poly(mono, 4, 1, axis=0)))

    def test_the_limiter_is_unchanged(self):
        rng = np.random.default_rng(9)
        plain = lambda x, up, down: signal.resample_poly(x, up, down, axis=0)       # noqa: E731
        for sr in (44100, 48000):
            x = rng.standard_normal((sr * 4 + 5, 2)) * 0.6
            x[sr: sr + 400] = 1.4
            for gain in (0.2, 1.0, 3.0):
                with self.subTest(sr=sr, gain=gain):
                    got = R._soft_ceiling_limiter(x * gain, sr=sr)
                    with mock.patch.object(R, "_resample_poly_stereo", plain):
                        want = R._soft_ceiling_limiter(x * gain, sr=sr)
                    self.assertTrue(np.array_equal(got, want))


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


class PartsSideBySide(unittest.TestCase):
    """2.1.3: the five remix parts are made and levelled side by side (R.RENDER_THREADS threads). Each part is a pure
    function of its notes (the drums and risers share one random generator, so they stay on one thread in that order),
    so the stems are the one-by-one stems bit for bit."""

    def _render(self, threads, host=True):
        import tempfile
        from pathlib import Path
        import soundfile as sf
        from hypnomix.app import daw_remix as DR
        bpm, bars = 140.0, 6
        sections = [{"role": "buildup", "label": "Buildup", "start_bar": 0, "end_bar": 2, "bars": 2, "start_beat": 0.0,
                     "end_beat": 8.0},
                    {"role": "drop", "label": "Drop", "start_bar": 2, "end_bar": 6, "bars": 4, "start_beat": 8.0,
                     "end_beat": 24.0}]
        remix = DR.build_remix({"genre": "dubstep", "substyle": "melodic_chill", "root": "A", "scale": "Minor",
                                "bpm": bpm, "bars": bars, "sections": sections})
        with tempfile.TemporaryDirectory(prefix="test_render_parts_") as td:
            kw = {}
            if host:
                sr = 48000
                t = np.arange(int(bars * 4 * 60 / bpm * sr)) / sr
                x = 0.2 * np.sin(2 * np.pi * 220.0 * t) * (1 + 0.5 * np.sin(2 * np.pi * 0.5 * t))
                sf.write(str(Path(td) / "host.wav"), np.stack([x, 0.9 * x], 1), sr, subtype="FLOAT")
                kw["host_audio_path"] = str(Path(td) / "host.wav")
            with mock.patch.object(R, "RENDER_THREADS", threads, create=True):
                res = R.render_remix_stems(remix=remix, out_dir=str(Path(td) / "stems"), sr=48000, **kw)
            stems = {st["role"]: sf.read(st["path"], dtype="float64")[0] for st in res["stems"]}
            meta = [{k: v for k, v in st.items() if k != "path"} for st in res["stems"]]
        return stems, meta, res.get("host_lufs")

    def test_side_by_side_stems_are_the_one_by_one_stems(self):
        for host in (True, False):
            with self.subTest(host=host):
                want, want_meta, want_lufs = self._render(1, host)
                got, got_meta, got_lufs = self._render(5, host)
                self.assertEqual(list(got), list(want))
                for role in want:
                    self.assertTrue(np.array_equal(got[role], want[role]), role)
                    self.assertGreater(np.abs(got[role]).max(), 0.0, role)
                self.assertEqual(got_meta, want_meta)
                self.assertEqual(got_lufs, want_lufs)

    def test_the_parts_are_made_side_by_side(self):
        """Fails on the render before 2.1.3: every part was made on the caller's thread, one after another."""
        import threading
        seen, lock = {}, threading.Lock()

        def spy(name, fn):
            def run(*a, **k):
                with lock:
                    seen.setdefault(name, threading.get_ident())
                return fn(*a, **k)
            return run

        names = ("_synth_atmospheric_pad", "_synth_wobble_bass", "_synth_mono_sub_bass", "unmask_stem_stft")
        with mock.patch.multiple(R, **{n: spy(n, getattr(R, n)) for n in names}):
            self._render(5, True)
        self.assertEqual(set(seen), set(names))
        self.assertNotIn(threading.get_ident(), seen.values())

    def test_an_error_is_the_first_parts_as_one_by_one(self):
        boom = {"_synth_wobble_bass": mock.Mock(side_effect=RuntimeError("wobble")),
                "_synth_atmospheric_pad": mock.Mock(side_effect=RuntimeError("pad"))}
        for threads in (1, 5):
            with self.subTest(threads=threads), mock.patch.multiple(R, **boom):
                with self.assertRaisesRegex(RuntimeError, "wobble"):
                    self._render(threads, False)


class LoudnessFromManyThreads(unittest.TestCase):
    """2.1.3: Remix levels its parts on threads, and pyloudnorm turns warnings off and on again around its maths with
    warnings.catch_warnings(), which changes one list for the whole program. Two parts measured at the same moment
    could leave RuntimeWarnings switched off for good (or, with warnings raised as errors, fall back to the rough RMS
    figure). measure_lufs lets one thread at a time into pyloudnorm."""

    def test_measuring_from_many_threads_leaves_the_warning_filters_as_they_were(self):
        import threading
        import warnings
        import sys
        x = np.random.default_rng(7).standard_normal((48000 * 4, 2)) * 0.1
        want = R.measure_lufs(x, 48000)
        old_switch = sys.getswitchinterval()
        sys.setswitchinterval(1e-6)                 # switch threads often, as a loaded machine does
        self.addCleanup(sys.setswitchinterval, old_switch)
        with warnings.catch_warnings():
            warnings.simplefilter("default")
            before = list(warnings.filters)
            got, start = [], threading.Barrier(8)

            def work():
                start.wait()
                for _ in range(15):
                    got.append(R.measure_lufs(x, 48000))

            threads = [threading.Thread(target=work) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            after = list(warnings.filters)
        self.assertEqual(after, before)
        self.assertEqual(set(got), {want})


class LongRemixesLevelOnePartAtATime(unittest.TestCase):
    """Levelling a part runs a 4x oversampled limiter over all of it. Five 4-minute parts levelled at once would want
    several GB together, so only parts that fit BLEND_MEMORY_BUDGET are levelled side by side."""

    def test_a_short_render_levels_its_parts_side_by_side(self):
        with mock.patch.object(R, "RENDER_THREADS", 5):
            self.assertEqual(R._blend_threads(int(30 * 48000)), 4)
            self.assertEqual(R._blend_threads(int(8 * 48000)), 5)

    def test_a_four_minute_render_levels_one_part_at_a_time(self):
        with mock.patch.object(R, "RENDER_THREADS", 5):
            self.assertEqual(R._blend_threads(int(240 * 48000)), 1)

    def test_auto_blend_stems_uses_that_many_threads(self):
        seen = []
        real = R._run_jobs

        def spy(jobs, order, threads=None):
            seen.append(threads)
            return real(jobs, order, threads=threads)

        x = np.random.default_rng(3).standard_normal((48000, 2)) * 0.05
        with mock.patch.object(R, "RENDER_THREADS", 5), mock.patch.object(R, "BLEND_MEMORY_BUDGET", 48000 * 2 * 8 * 24 * 2), \
                mock.patch.object(R, "_run_jobs", spy):
            R.auto_blend_stems({"pad": x.copy(), "drums": x.copy(), "fx": x.copy()}, host_audio=None, sr=48000)
        self.assertEqual(seen, [2, 2])
