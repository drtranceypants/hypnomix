"""degrade: every stage is checked by measurement on synthetic audio built in a temp folder (no audio is stored in the repository).

Nothing here judges how the wear sounds; it checks wobble depth and rate, the high-frequency roll-off, the noise floor that was added,
dropout count, length and depth, effective bit depth, aliasing, the print's speed and pitch, lengths, levels, peaks and determinism.
"""
import contextlib
import io
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.core import dsp                                  # noqa: E402
from hypnomix.create import CreateError, audio, out as O, params as P, rng as R, sheet as S, degrade as D  # noqa: E402

SR = 44100
STAGE_SWITCHES = ("saturation", "pump", "wobble", "tone", "band_limit", "dropouts", "crush", "narrow", "hiss", "hum", "crackle")
OFF = {k: False for k in STAGE_SWITCHES}
_SONG = {}


def song():
    if "s" not in _SONG:
        _SONG["s"] = F.song(bars=8, bpm=120.0)
    return _SONG["s"]


def V(preset=None, **kw):
    """Resolved settings with every stage OFF except the ones the test names."""
    base = dict(OFF)
    base.update(kw)
    return P.resolve(base, D.PARAMS, D.PRESETS, preset)


def sine(f, sec, amp=0.3, ch=2, sr=SR):
    t = np.arange(int(sec * sr)) / sr
    return np.repeat((amp * np.sin(2 * np.pi * f * t))[:, None], ch, axis=1).astype(np.float32)


def noise(sec, amp=0.1, ch=2, seed=5, sr=SR):
    return (np.random.default_rng(seed).standard_normal((int(sec * sr), ch)) * amp).astype(np.float32)


def gain_db_at(x_in, x_out, f, sr=SR, nperseg=8192):
    """The measured gain of a stage at f, from the power spectra of a noise in and out (Welch, both channels)."""
    from scipy.signal import welch
    fi, pi = welch(x_in[:, 0].astype(np.float64), sr, nperseg=nperseg)
    fo, po = welch(x_out[:, 0].astype(np.float64), sr, nperseg=nperseg)
    k = np.argmin(np.abs(fi - f))
    lo, hi = max(0, k - 2), k + 3
    return 10 * math.log10(po[lo:hi].mean() / pi[lo:hi].mean())


def freq_by_zero_crossings(x, sr=SR):
    """The frequency of a clean tone, from the interpolated upward zero crossings (accurate to a few thousandths of a cent)."""
    x = np.asarray(x, np.float64)
    idx = np.where((x[:-1] < 0) & (x[1:] >= 0))[0]
    pos = idx - x[idx] / (x[idx + 1] - x[idx])
    return (len(pos) - 1) * sr / (pos[-1] - pos[0])


def cents(f, f0):
    return 1200.0 * math.log2(f / f0)


def spec_peak(x, sr, lo, hi):
    """The frequency and magnitude of the biggest FFT line between lo and hi Hz (zero-padded, parabolic peak)."""
    n = len(x)
    w = np.hanning(n)
    nfft = 1 << int(math.ceil(math.log2(n * 4)))
    sp = np.abs(np.fft.rfft(x * w, nfft))
    fr = np.fft.rfftfreq(nfft, 1.0 / sr)
    m = (fr >= lo) & (fr <= hi)
    k = np.argmax(np.where(m, sp, 0))
    a, b, c = sp[k - 1], sp[k], sp[k + 1]
    d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    return float((k + d) * sr / nfft), float(b)


def run_cli(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        D.main([str(a) for a in argv])
    return buf.getvalue()


class Tmp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def wav(self, name, y, sr=SR):
        p = self.tmp / name
        sf.write(str(p), y, sr, subtype="PCM_24")
        return p


# ================================================================ tables and settings
class TablesTest(unittest.TestCase):
    def test_tables_are_sound(self):
        self.assertEqual(P.check_tables(D.PARAMS, D.PRESETS), [])

    def test_the_named_starting_points_exist_and_each_names_what_it_does(self):
        self.assertEqual(
            set(D.PRESETS),
            {
                "worn-cassette", "blown-tape", "dusty-record", "thin-radio",
                "crushed-low-bit", "slowed-print", "april-base-redline", "22-over-soon-varispeed",
            },
        )
        for name, pr in D.PRESETS.items():
            self.assertTrue(pr["_desc"], name)
            r = P.resolve({}, D.PARAMS, D.PRESETS, name)
            self.assertEqual(r.preset, name)

    def test_every_preset_sets_every_stage_switch_so_it_is_complete(self):
        for name, pr in D.PRESETS.items():
            for sw in STAGE_SWITCHES:
                self.assertIn(sw, pr, f"{name} leaves {sw} to chance")

    def test_the_defaults_are_the_worn_cassette_numbers(self):
        d = P.resolve({}, D.PARAMS, D.PRESETS)
        c = P.resolve({}, D.PARAMS, D.PRESETS, "worn-cassette")
        for k in D.PARAMS:
            self.assertEqual(d[k], c[k], k)

    def test_a_preset_only_fills_what_was_left_alone(self):
        r = P.resolve({"drive": 0.4}, D.PARAMS, D.PRESETS, "blown-tape")
        self.assertEqual(r["drive"], 0.4)
        self.assertEqual(r["hiss_db"], -48.0)

    def test_amount_scales_every_stage(self):
        v = P.resolve({}, D.PARAMS, D.PRESETS, "blown-tape")
        full, half, zero = D.effective(v, SR), D.effective(dict(v, amount=0.5), SR), D.effective(dict(v, amount=0.0), SR)
        self.assertAlmostEqual(half["wow_cents"], full["wow_cents"] / 2)
        self.assertAlmostEqual(half["drive"], full["drive"] / 2)
        self.assertAlmostEqual(half["pump_db"], full["pump_db"] / 2)
        self.assertAlmostEqual(half["dropout_rate"], full["dropout_rate"] / 2)
        self.assertAlmostEqual(half["hiss_db"], full["hiss_db"] - 6.0206, places=3)
        self.assertGreater(half["hf_loss_hz"], full["hf_loss_hz"])               # a milder roll-off sits higher
        self.assertLess(half["hf_loss_hz"], 0.45 * SR)
        self.assertAlmostEqual(half["width"], 1.0 + (0.7 - 1.0) * 0.5)
        self.assertEqual([k for k, on in zero["on"].items() if on], [])
        c = P.resolve({}, D.PARAMS, D.PRESETS, "crushed-low-bit")
        self.assertAlmostEqual(D.effective(dict(c, amount=0.5), SR)["crush_bits"], 16.0)

    def test_slow_by_percent_or_cents_not_both(self):
        self.assertAlmostEqual(D.slow_cents_of(V(slow_cents=25.0)), 25.0)
        self.assertAlmostEqual(D.slow_cents_of(V(slow_percent=5.0)), -1200 * math.log2(0.95), places=6)
        with self.assertRaises(CreateError) as cm:
            D.slow_cents_of(V(slow_cents=25.0, slow_percent=2.0))
        self.assertIn("not both", str(cm.exception))


# ================================================================ the engines, stage by stage
class FracReadTest(unittest.TestCase):
    def test_whole_positions_return_the_audio_exactly(self):
        x = noise(0.2, 0.3)
        self.assertTrue(np.allclose(D.frac_read(x.astype(np.float64), np.arange(len(x))), x, atol=1e-12))

    def test_a_fractional_delay_keeps_the_top_end(self):
        x = noise(3.0, 0.2).astype(np.float64)
        y = D.frac_read(x, np.arange(len(x)) - 0.37)
        for f in (500, 3000, 8000, 12000):
            self.assertLess(abs(gain_db_at(x, y, f)), 0.35, f)

    def test_edges_repeat_the_first_and_last_sample(self):
        x = np.linspace(0.5, 1.0, 50)[:, None]
        y = D.frac_read(x, np.array([-40.0, 90.0]))
        self.assertAlmostEqual(float(y[0, 0]), 0.5)
        self.assertAlmostEqual(float(y[1, 0]), 1.0)


class WobbleTest(unittest.TestCase):
    def instantaneous_cents(self, y, f0):
        from scipy.signal import hilbert
        a = hilbert(y.astype(np.float64))
        ph = np.unwrap(np.angle(a))
        f = np.diff(ph) * SR / (2 * np.pi)
        return 1200.0 * np.log2(np.maximum(f, 1.0) / f0)

    def test_wow_rate_and_depth_are_recovered_from_a_pilot_tone(self):
        sec = 40
        x = sine(1000.0, sec)[:, 0:1]
        pos, info = D.wobble_positions(len(x), SR, 12.0, 0.8, 0.0, 9.0, seed=1, take=1)
        y = D.frac_read(x.astype(np.float64), pos)[:, 0]
        dev = self.instantaneous_cents(y, 1000.0)[SR:-SR]
        dev = dev - dev.mean()
        n = len(dev)
        sp = np.abs(np.fft.rfft(dev * np.hanning(n))) * 2.0 / (np.hanning(n).sum())
        fr = np.fft.rfftfreq(n, 1.0 / SR)
        k = np.argmax(np.where(fr < 4.0, sp, 0))
        self.assertLess(abs(fr[k] - 0.8), 0.05)                                  # the rate
        main = 12.0 / (1.0 + D.SEC_RATIO)
        self.assertLess(abs(sp[k] - main) / main, 0.15)                          # the depth of the main swing
        self.assertLessEqual(float(np.max(np.abs(dev))), 12.0 * 1.12)            # never beyond the cents asked for (a little for the measure)
        self.assertGreater(float(np.max(np.abs(dev))), 12.0 * 0.7)

    def test_flutter_rate_and_depth(self):
        x = sine(1000.0, 20)[:, 0:1]
        pos, _ = D.wobble_positions(len(x), SR, 0.0, 0.8, 4.0, 9.0, seed=2, take=1)
        y = D.frac_read(x.astype(np.float64), pos)[:, 0]
        dev = self.instantaneous_cents(y, 1000.0)[SR:-SR]
        dev = dev - dev.mean()
        n = len(dev)
        sp = np.abs(np.fft.rfft(dev * np.hanning(n))) * 2.0 / np.hanning(n).sum()
        fr = np.fft.rfftfreq(n, 1.0 / SR)
        k = np.argmax(np.where(fr < 30.0, sp, 0))
        self.assertLess(abs(fr[k] - 9.0), 0.1)
        main = 4.0 / (1.0 + D.SEC_RATIO)
        self.assertLess(abs(sp[k] - main) / main, 0.15)

    def test_the_timing_offset_is_only_four_steady_lines_never_drift(self):
        """No random drift: the offset's spectrum is the four sine components and nothing else (no 1/f, no filtered noise)."""
        n = 60 * SR
        pos, info = D.wobble_positions(n, SR, 10.0, 0.7, 3.0, 8.0, seed=3, take=1)
        off = pos - np.arange(n)
        sp = np.abs(np.fft.rfft(off * np.hanning(n))) ** 2
        fr = np.fft.rfftfreq(n, 1.0 / SR)
        lines = [c["hz"] for c in info["components"]]
        self.assertEqual(len(lines), 4)
        near = np.zeros(len(fr), bool)
        for f in lines:
            near |= np.abs(fr - f) < 0.2
        self.assertLess(sp[~near].sum() / sp.sum(), 1e-3)

    def test_the_wobble_is_centred_and_the_report_says_how_far_it_moves_timing(self):
        n = 40 * SR
        pos, info = D.wobble_positions(n, SR, 14.0, 0.7, 4.0, 8.0, seed=4, take=1)
        off = pos - np.arange(n)
        self.assertAlmostEqual(info["peak_timing_ms"], float(np.max(np.abs(off)) / SR * 1000.0), places=6)
        self.assertLess(abs(float(off.mean())) / SR * 1000.0, 0.15)             # centred: earlier as often as later
        self.assertLess(info["peak_timing_ms"], 3.0)                            # within the looseness of a played part

    def test_the_wobble_stage_keeps_length_and_level(self):
        x = sine(1000.0, 3.0)
        y, info = D.process(x, SR, V(wobble=True, match=False), 1, 1)
        self.assertEqual(len(y), len(x))
        self.assertLess(abs(dsp.db(np.sqrt(np.mean(y ** 2))) - dsp.db(np.sqrt(np.mean(x ** 2)))), 0.1)

    def test_the_seed_and_take_change_the_phases(self):
        a = D.wobble_positions(SR, SR, 10.0, 0.8, 2.0, 9.0, 1, 1)[0]
        b = D.wobble_positions(SR, SR, 10.0, 0.8, 2.0, 9.0, 2, 1)[0]
        c = D.wobble_positions(SR, SR, 10.0, 0.8, 2.0, 9.0, 1, 2)[0]
        self.assertFalse(np.allclose(a, b))
        self.assertFalse(np.allclose(a, c))
        self.assertTrue(np.array_equal(a, D.wobble_positions(SR, SR, 10.0, 0.8, 2.0, 9.0, 1, 1)[0]))


class ToneTest(unittest.TestCase):
    def test_high_frequency_roll_off_is_twelve_db_per_octave_from_the_corner(self):
        x = noise(8.0, 0.1)
        y, _ = D.process(x, SR, V(tone=True, hf_loss_hz=4000.0, head_bump_db=0.0, low_cut_hz=0.0, match=False), 1, 1)
        self.assertLess(abs(gain_db_at(x, y, 1000)), 0.6)
        self.assertLess(abs(gain_db_at(x, y, 4000) + 3.0), 1.0)
        self.assertLess(abs(gain_db_at(x, y, 8000) + 12.3), 1.5)
        self.assertLess(gain_db_at(x, y, 16000), -22.0)

    def test_head_bump_sits_at_its_frequency(self):
        x = noise(10.0, 0.1)
        y, _ = D.process(x, SR, V(tone=True, hf_loss_hz=20000.0, head_bump_db=4.0, bump_hz=80.0, low_cut_hz=0.0, match=False), 1, 1)
        self.assertLess(abs(gain_db_at(x, y, 80, nperseg=16384) - 4.0), 0.7)
        self.assertLess(abs(gain_db_at(x, y, 2000)), 0.3)

    def test_low_cut(self):
        x = noise(8.0, 0.1)
        y, _ = D.process(x, SR, V(tone=True, hf_loss_hz=20000.0, head_bump_db=0.0, low_cut_hz=100.0, match=False), 1, 1)
        self.assertLess(gain_db_at(x, y, 25, nperseg=16384), -20.0)
        self.assertLess(abs(gain_db_at(x, y, 1000)), 0.3)

    def test_band_limit_cuts_both_ends_steeply(self):
        x = noise(8.0, 0.1)
        y, _ = D.process(x, SR, V(band_limit=True, band_low_hz=300.0, band_high_hz=3400.0, band_honk_db=0.0, match=False), 1, 1)
        self.assertLess(gain_db_at(x, y, 100), -30.0)
        self.assertLess(abs(gain_db_at(x, y, 300) + 3.0), 1.2)
        self.assertLess(abs(gain_db_at(x, y, 1000)), 0.6)
        self.assertLess(abs(gain_db_at(x, y, 3400) + 3.0), 1.2)
        self.assertLess(gain_db_at(x, y, 10000), -30.0)

    def test_the_honk_lifts_the_middle(self):
        x = noise(8.0, 0.1)
        y, _ = D.process(x, SR, V(band_limit=True, band_low_hz=100.0, band_high_hz=12000.0, band_honk_db=6.0, match=False), 1, 1)
        self.assertGreater(gain_db_at(x, y, 1200), 4.5)


class SaturationTest(unittest.TestCase):
    def distortion_db(self, y, f, sr=SR):
        """Everything that is not the fundamental, in dB under it."""
        y = y[:, 0].astype(np.float64)
        sp = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2
        fr = np.fft.rfftfreq(len(y), 1.0 / sr)
        near = np.abs(fr - f) < 60
        return 10 * math.log10(sp[~near].sum() / sp[near].sum())

    def test_drive_zero_is_clean(self):
        x = sine(1000.0, 1.0)
        self.assertTrue(np.array_equal(D.saturate(x.astype(np.float64), 0.0), x.astype(np.float64)))

    def test_more_drive_makes_more_harmonics(self):
        x = sine(1000.0, 2.0, 0.5)
        lo = self.distortion_db(D.saturate(x.astype(np.float64), 0.2), 1000)
        hi = self.distortion_db(D.saturate(x.astype(np.float64), 0.8), 1000)
        self.assertGreater(hi, lo + 6.0)

    def test_the_third_harmonic_appears_for_a_symmetric_curve(self):
        x = sine(1000.0, 2.0, 0.5)
        y = D.saturate(x.astype(np.float64), 0.6)
        fr, mag = spec_peak(y[:, 0], SR, 2900, 3100)
        _, fund = spec_peak(y[:, 0], SR, 900, 1100)
        self.assertGreater(20 * math.log10(mag / fund), -40.0)
        self.assertLess(20 * math.log10(spec_peak(y[:, 0], SR, 1900, 2100)[1] / fund), -70.0)      # no even harmonics

    def test_oversampling_keeps_the_aliases_out(self):
        """A 9 kHz tone's third harmonic (27 kHz) folds to 17.1 kHz at 44.1 kHz; at twice the rate it is filtered away."""
        x = sine(9000.0, 2.0, 0.5).astype(np.float64)
        _, fund = spec_peak(D.saturate(x, 0.5, oversample=True)[:, 0], SR, 8900, 9100)
        _, plain = spec_peak(D.saturate(x, 0.5, oversample=False)[:, 0], SR, 17000, 17200)
        _, over = spec_peak(D.saturate(x, 0.5, oversample=True)[:, 0], SR, 17000, 17200)
        self.assertGreater(20 * math.log10(plain / fund), -45.0)
        self.assertLess(20 * math.log10(over / fund), -70.0)


class PumpTest(unittest.TestCase):
    def test_the_loud_parts_are_pushed_down_and_the_level_swells_back(self):
        n = 6 * SR
        x = noise(6.0, 0.01, ch=1)
        for k in range(5):
            a = int((0.5 + k * 1.0) * SR)
            x[a:a + SR // 10, 0] += 0.8 * np.sin(2 * np.pi * 440 * np.arange(SR // 10) / SR)
        y, gr = D.pump(x.astype(np.float64), SR, 8.0, 5.0, 150.0)
        self.assertGreater(-gr.min(), 5.0)
        self.assertLess(-gr.min(), 12.0)
        end = int(0.6 * SR)
        self.assertLess(-gr[end + int(0.45 * SR)], 1.0)                         # three releases later it is back
        self.assertGreater(-gr[end + int(0.02 * SR)], 3.0)                      # right after the hit it is still down
        self.assertEqual(len(y), len(x))

    def test_silence_is_left_alone(self):
        x = np.zeros((SR, 2))
        y, gr = D.pump(x, SR, 6.0, 5.0, 100.0)
        self.assertTrue(np.array_equal(y, x))


class DropoutTest(unittest.TestCase):
    def envelope_db(self, y, win=int(0.01 * SR)):
        e = np.sqrt(np.convolve(y.astype(np.float64) ** 2, np.ones(win) / win, mode="same"))
        return 20 * np.log10(np.maximum(e, 1e-9))

    def test_count_length_depth_and_place_are_as_planned(self):
        x = sine(1000.0, 30.0, 0.3, ch=1)
        v = V(dropouts=True, dropout_rate=14.0, dropout_ms=100.0, dropout_db=12.0, dropout_dull_hz=12000.0, match=False)
        y, info = D.process(x, SR, v, 3, 1)
        planned = info["dropouts"]
        self.assertGreaterEqual(len(planned), 3)
        env = self.envelope_db(y[:, 0]) - self.envelope_db(x[:, 0])
        low = env < -4.0
        starts = np.where(low[1:] & ~low[:-1])[0]
        self.assertEqual(len(starts), len(planned))                              # the count
        for ev, a in zip(planned, starts):
            self.assertLess(abs(a / SR - ev["start_sec"]), 0.04)                 # the place (the fade-in is not counted)
            seg = env[int(ev["start_sec"] * SR):int((ev["start_sec"] + ev["length_ms"] / 1000.0) * SR)]
            self.assertLess(abs(seg.min() + ev["depth_db"]), 2.5)                # the depth
        lens = []
        i = 0
        while i < len(low):
            if low[i]:
                j = i
                while j < len(low) and low[j]:
                    j += 1
                lens.append((j - i) / SR * 1000.0)
                i = j
            else:
                i += 1
        for ev, L in zip(planned, lens):
            self.assertGreater(L, ev["length_ms"] * 0.45)                        # the length (the edges are soft)
            self.assertLess(L, ev["length_ms"] * 1.1)

    def test_the_count_follows_the_rate_over_a_long_stretch(self):
        n = 600 * SR
        counts = [len(D.plan_dropouts(n, SR, 3.0, 100.0, 10.0, R.rng(s, 1, 0, "dropouts"))) for s in range(1, 41)]
        self.assertLess(abs(np.mean(counts) - 30.0) / 30.0, 0.05)                # 3 a minute for 10 minutes
        self.assertEqual(D.plan_dropouts(n, SR, 0.0, 100.0, 10.0, R.rng(1, 1, 0, "dropouts")), [])

    def test_they_never_overlap_and_stay_inside_the_audio(self):
        ev = D.plan_dropouts(20 * SR, SR, 90.0, 200.0, 10.0, R.rng(1, 1, 0, "dropouts"))
        self.assertGreater(len(ev), 5)
        for a, b in zip(ev, ev[1:]):
            self.assertLess(a["start"] + a["length"], b["start"])
        self.assertLessEqual(ev[-1]["start"] + ev[-1]["length"], 20 * SR)

    def test_the_tone_is_duller_inside(self):
        x = noise(20.0, 0.1, ch=1)
        v = V(dropouts=True, dropout_rate=12.0, dropout_ms=300.0, dropout_db=3.0, dropout_dull_hz=1500.0, match=False)
        y, info = D.process(x, SR, v, 5, 1)
        ev = max(info["dropouts"], key=lambda d: d["length_ms"])
        a = int((ev["start_sec"] + ev["length_ms"] / 2000.0 - 0.05) * SR)
        seg_y, seg_x = y[a:a + int(0.1 * SR), 0].astype(np.float64), x[a:a + int(0.1 * SR), 0].astype(np.float64)

        def hf_to_lf(z):
            sp = np.abs(np.fft.rfft(z * np.hanning(len(z)))) ** 2
            fr = np.fft.rfftfreq(len(z), 1.0 / SR)
            return sp[fr > 6000].sum() / sp[(fr > 200) & (fr < 1000)].sum()
        self.assertLess(hf_to_lf(seg_y), hf_to_lf(seg_x) * 0.1)

    def test_nothing_between_dropouts_changes(self):
        x = sine(1000.0, 10.0, 0.3, ch=1)
        y, info = D.process(x, SR, V(dropouts=True, dropout_rate=12.0, match=False), 2, 1)
        mask = np.ones(len(x), bool)
        for ev in info["dropouts"]:
            mask[int(ev["start_sec"] * SR) - 100:int((ev["start_sec"] + ev["length_ms"] / 1000.0) * SR) + 100] = False
        self.assertTrue(np.allclose(y[mask], x[mask], atol=1e-6))


class NoiseBedsTest(unittest.TestCase):
    def silence(self, sec=4.0, ch=2):
        return np.zeros((int(sec * SR), ch), np.float32)

    def test_silence_in_with_the_beds_off_is_silence(self):
        for preset in D.PRESETS:
            v = P.resolve(dict(hiss=False, hum=False, crackle=False, dropouts=True, wobble=True, saturation=True, tone=True,
                               pump=True), D.PARAMS, D.PRESETS, preset)
            y, info = D.process(self.silence(2.0), SR, v, 1, 1)
            self.assertEqual(float(np.max(np.abs(y))), 0.0, preset)

    def test_the_hiss_floor_is_the_level_asked_for(self):
        for level in (-70.0, -56.0, -40.0):
            y, info = D.process(self.silence(), SR, V(hiss=True, hiss_db=level), 1, 1)
            self.assertLess(abs(D.rms_db(y) - level), 0.15, level)
            self.assertLess(abs(info["bed_rms_db"] - level), 0.15)

    def test_amount_lowers_the_floor(self):
        y, _ = D.process(self.silence(), SR, V(hiss=True, hiss_db=-50.0, amount=0.5), 1, 1)
        self.assertLess(abs(D.rms_db(y) - (-50.0 - 6.02)), 0.2)
        y0, _ = D.process(self.silence(), SR, V(hiss=True, hiss_db=-50.0, amount=0.0), 1, 1)
        self.assertEqual(float(np.max(np.abs(y0))), 0.0)

    def test_hiss_is_rolled_off_at_the_top_and_white_between_channels(self):
        y, _ = D.process(self.silence(8.0), SR, V(hiss=True, hiss_db=-40.0, hiss_top_hz=6000.0), 1, 1)
        from scipy.signal import welch
        fr, p = welch(y[:, 0].astype(np.float64), SR, nperseg=4096)
        lo = p[(fr > 2000) & (fr < 3000)].mean()
        self.assertLess(10 * math.log10(p[(fr > 12000) & (fr < 14000)].mean() / lo), -18.0)
        self.assertLess(abs(float(np.corrcoef(y[:, 0], y[:, 1])[0, 1])), 0.02)                  # independent channels

    def test_hum_sits_at_its_frequency_and_level(self):
        for hz in (50.0, 60.0):
            y, _ = D.process(self.silence(6.0), SR, V(hum=True, hum_hz=hz, hum_db=-50.0), 1, 1)
            self.assertLess(abs(D.rms_db(y) + 50.0), 0.2)
            f, _ = spec_peak(y[:, 0], SR, 30, 80)
            self.assertLess(abs(f - hz), 0.1)
            f2, m2 = spec_peak(y[:, 0], SR, 2 * hz - 3, 2 * hz + 3)
            _, m1 = spec_peak(y[:, 0], SR, hz - 3, hz + 3)
            self.assertLess(abs(20 * math.log10(m2 / m1) - 20 * math.log10(0.5)), 1.0)           # the second harmonic

    def test_crackle_rate_and_level(self):
        y, info = D.process(self.silence(20.0), SR, V(crackle=True, crackle_rate=15.0, crackle_db=-30.0), 4, 1)
        expect = 15.0 * 20.0 * 2
        self.assertLess(abs(info["crackle_clicks"] - expect) / expect, 0.15)                     # Poisson count
        typical = 10 ** (-30.0 / 20)
        self.assertLessEqual(float(np.max(np.abs(y))), typical * D.CRACKLE_CAP * 1.05)
        self.assertLess(abs(float(y.mean())), 1e-4)                                              # no DC
        x = y[:, 0]
        peaks = np.where((np.abs(x) > 0.25 * typical) & (np.abs(x) >= np.abs(np.roll(x, 1))) & (np.abs(x) > np.abs(np.roll(x, -1))))[0]
        per_channel = info["crackle_clicks"] / 2.0
        self.assertGreater(len(peaks), 0.6 * per_channel)
        self.assertLess(len(peaks), 1.1 * per_channel)

    def test_crackle_rate_zero_is_silent(self):
        y, info = D.process(self.silence(2.0), SR, V(crackle=True, crackle_rate=0.0), 1, 1)
        self.assertEqual(float(np.max(np.abs(y))), 0.0)

    def test_a_heavy_drive_does_not_turn_the_hiss_up_with_the_level_match(self):
        """The match moves the worn signal, not the beds: the hiss stays at the level asked for, measured in the audio itself."""
        x = noise(8.0, 0.03)
        kw = dict(saturation=True, drive=0.95)
        with_hiss, info = D.process(x, SR, V(hiss=True, hiss_db=-48.0, **kw), 3, 1)
        without, info0 = D.process(x, SR, V(hiss=False, **kw), 3, 1)
        self.assertGreater(info["level_gain_db"], 5.0)                                          # the drive really did make it quieter
        self.assertLess(abs(info["bed_rms_db"] + 48.0), 0.3)
        self.assertLess(abs(D.rms_db(with_hiss - without) + 48.0), 0.5)                         # measured from the two files
        lin = dsp.lufs(x.astype(np.float64), SR)
        self.assertLess(abs(dsp.lufs(with_hiss.astype(np.float64), SR) - lin), 0.1)             # and the sum is still level-matched

    def test_the_beds_keep_their_level_with_a_wet_blend_too(self):
        x = noise(6.0, 0.03)
        y, info = D.process(x, SR, V(hiss=True, hiss_db=-45.0, wet=0.5), 3, 1)
        self.assertLess(abs(info["bed_rms_db"] - (-45.0 - 6.02)), 0.3)                           # half of it is in the mix

    def test_worn_cassette_on_silence_is_only_the_hiss(self):
        y, info = D.process(self.silence(5.0), SR, P.resolve({}, D.PARAMS, D.PRESETS), 1, 1)
        self.assertLess(abs(D.rms_db(y) - (-56.0)), 0.15)
        self.assertEqual(info["stages_on"].count("hiss"), 1)


class CrushTest(unittest.TestCase):
    def fit_bits(self, y, x_ideal, amp):
        """Effective bits from the error against the ideal sine: SNR = 6.02 b + 1.76 + 20 log10(amp)."""
        err = y.astype(np.float64) - x_ideal.astype(np.float64)
        snr = 10 * math.log10(np.mean(x_ideal.astype(np.float64) ** 2) / np.mean(err ** 2))
        return (snr - 1.76 - 20 * math.log10(amp)) / 6.02

    def test_the_levels_and_effective_bit_depth_are_as_asked(self):
        x = sine(997.0, 2.0, 0.8, ch=1)
        for bits in (4, 8, 12):
            y, _ = D.process(x, SR, V(crush=True, crush_bits=float(bits), crush_rate_hz=96000.0, match=False), 1, 1)
            levels = len(np.unique(y))
            self.assertLessEqual(levels, 2 ** bits)
            self.assertGreaterEqual(levels, int(0.7 * 0.8 * 2 ** bits))
            self.assertLess(abs(self.fit_bits(y[:, 0], x[:, 0], 0.8) - bits), 0.6, bits)

    def test_dither_trades_distortion_for_noise(self):
        x = sine(997.0, 2.0, 0.8, ch=1)
        y, _ = D.process(x, SR, V(crush=True, crush_bits=8.0, crush_rate_hz=96000.0, crush_smooth=True, match=False), 1, 1)
        eff = self.fit_bits(y[:, 0], x[:, 0], 0.8)
        self.assertGreater(eff, 6.6)                                                             # a little under 8: the dither adds noise
        self.assertLess(eff, 7.6)

    def test_amount_halves_the_distance_to_24_bits(self):
        x = sine(997.0, 1.0, 0.8, ch=1)
        y, info = D.process(x, SR, V(crush=True, crush_bits=8.0, crush_rate_hz=96000.0, amount=0.5, match=False), 1, 1)
        self.assertAlmostEqual(info["effective"]["crush_bits"], 16.0)
        self.assertGreater(len(np.unique(y)), 2 ** 9)

    def test_sample_and_hold_has_the_steps_of_the_lower_rate(self):
        x = noise(1.0, 0.2, ch=1)
        y, _ = D.process(x, SR, V(crush=True, crush_bits=24.0, crush_rate_hz=SR / 4.0, match=False), 1, 1)
        y = y[:, 0]
        for k in range(0, 4000, 4):
            self.assertTrue(np.all(y[k:k + 4] == y[k]))
        self.assertEqual(float(y[8]), float(x[8, 0]))

    def test_aliasing_is_there_without_smoothing_and_gone_with_it(self):
        x = sine(9000.0, 2.0, 0.5, ch=1)
        rate = 12000.0
        raw, _ = D.process(x, SR, V(crush=True, crush_bits=24.0, crush_rate_hz=rate, crush_smooth=False, match=False), 1, 1)
        smooth, _ = D.process(x, SR, V(crush=True, crush_bits=24.0, crush_rate_hz=rate, crush_smooth=True, match=False), 1, 1)
        _, ref = spec_peak(x[:, 0], SR, 8900, 9100)
        alias = 3000.0                                                                           # 12 000 - 9 000
        _, a_raw = spec_peak(raw[:, 0], SR, alias - 100, alias + 100)
        _, a_smooth = spec_peak(smooth[:, 0], SR, alias - 100, alias + 100)
        self.assertGreater(20 * math.log10(a_raw / ref), -8.0)
        self.assertLess(20 * math.log10(a_smooth / ref), -45.0)

    def test_smoothing_keeps_what_is_below_half_the_new_rate(self):
        x = sine(2000.0, 1.0, 0.5, ch=1)
        y, _ = D.process(x, SR, V(crush=True, crush_bits=24.0, crush_rate_hz=12000.0, crush_smooth=True, match=False), 1, 1)
        self.assertLess(abs(D.rms_db(y) - D.rms_db(x)), 1.5)

    def test_jitter_changes_the_steps_but_stays_deterministic(self):
        x = noise(1.0, 0.2, ch=1)
        v = dict(crush=True, crush_bits=24.0, crush_rate_hz=11025.0, match=False)
        a, _ = D.process(x, SR, V(crush_jitter=0.0, **v), 1, 1)
        b, _ = D.process(x, SR, V(crush_jitter=0.8, **v), 1, 1)
        c, _ = D.process(x, SR, V(crush_jitter=0.8, **v), 1, 1)
        self.assertFalse(np.array_equal(a, b))
        self.assertTrue(np.array_equal(b, c))


class NarrowTest(unittest.TestCase):
    def test_width_zero_is_mono_and_keeps_the_middle(self):
        x = noise(1.0, 0.08)
        y, _ = D.process(x, SR, V(narrow=True, width=0.0, match=False), 1, 1)
        self.assertTrue(np.allclose(y[:, 0], y[:, 1]))
        self.assertTrue(np.allclose(y[:, 0] * 2, x[:, 0] + x[:, 1], atol=1e-6))

    def test_half_width_halves_the_side(self):
        x = noise(1.0, 0.08)
        y, _ = D.process(x, SR, V(narrow=True, width=0.5, match=False), 1, 1)
        self.assertTrue(np.allclose(y[:, 0] - y[:, 1], 0.5 * (x[:, 0] - x[:, 1]), atol=1e-6))

    def test_a_mono_file_is_left_alone(self):
        x = noise(1.0, 0.08, ch=1)
        y, _ = D.process(x, SR, V(narrow=True, width=0.0, match=False), 1, 1)
        self.assertTrue(np.allclose(y, x, atol=1e-6))


# ================================================================ the print
class PrintTest(unittest.TestCase):
    def test_resample_to_gives_the_exact_length_and_scales_the_pitch(self):
        x = sine(1000.0, 10.0, 0.3, ch=1).astype(np.float64)
        n_out = int(round(len(x) / 2 ** (-30.0 / 1200)))
        y = D.resample_to(x, SR, n_out)
        self.assertEqual(len(y), n_out)
        f = freq_by_zero_crossings(y[:, 0])
        self.assertLess(abs(cents(f, 1000.0) - (-30.0)), 0.01)                  # the speed ratio, to a hundredth of a cent

    def test_the_slowed_length_is_the_ratio_of_cents_exactly(self):
        for cents_ in (10.0, 40.0, 100.0):
            x = sine(1000.0, 10.0, 0.3)
            y, info = D.process(x, SR, V(slow_cents=cents_, keep_slow=True, match=False), 1, 1)
            ratio = len(y) / float(len(x))
            self.assertLess(abs(1200 * math.log2(ratio) - cents_), 0.01)
            self.assertEqual(len(y), info["print"]["slowed_samples"])
            self.assertAlmostEqual(info["seconds"], len(y) / SR, places=6)
            self.assertLess(abs(cents(freq_by_zero_crossings(y[:, 0]), 1000.0) + cents_), 0.05)   # and the pitch is that much lower

    def test_percent_slows_the_speed_by_that_percent(self):
        x = sine(1000.0, 10.0, 0.3)
        y, _ = D.process(x, SR, V(slow_percent=5.0, keep_slow=True, match=False), 1, 1)
        self.assertLess(abs(len(y) / len(x) - 1 / 0.95), 2e-6)

    def test_returned_to_pitch_it_keeps_the_pitch_and_the_exact_length(self):
        x = sine(1000.0, 10.0, 0.3)
        y, info = D.process(x, SR, V(slow_cents=40.0, match=False), 1, 1)
        self.assertEqual(len(y), len(x))
        self.assertLess(abs(cents(freq_by_zero_crossings(y[SR:-SR, 0]), 1000.0)), 0.05)
        self.assertEqual(info["print"]["kept"], "pitch")

    def test_the_print_stays_in_time_with_the_source(self):
        n = 8 * SR
        x = np.zeros((n, 1), np.float32)
        spots = [int(s * SR) for s in (0.5, 2.25, 4.0, 6.5)]
        for s in spots:
            x[s:s + 3, 0] = [0.6, 0.9, 0.6]
        y, _ = D.process(x, SR, V(slow_cents=60.0, match=False), 1, 1)
        for s in spots:
            seg = np.abs(y[s - 200:s + 200, 0])
            self.assertLessEqual(abs(int(np.argmax(seg)) - 200 - 1), 2)

    def test_the_wear_sits_at_the_slow_speed_then_comes_up_with_the_return(self):
        """A 50 Hz hum made while slowed by 100 cents is 50 x 2^(100/1200) = 52.97 Hz after the return."""
        x = np.zeros((6 * SR, 2), np.float32)
        y, _ = D.process(x, SR, V(slow_cents=100.0, hum=True, hum_hz=50.0, hum_db=-40.0, match=False), 1, 1)
        self.assertEqual(len(y), len(x))
        f, _ = spec_peak(y[:, 0], SR, 40, 70)
        self.assertLess(abs(f - 50.0 * 2 ** (100.0 / 1200)), 0.08)

    def test_amount_scales_the_slowing(self):
        x = sine(1000.0, 4.0, 0.3)
        y, info = D.process(x, SR, V(slow_cents=40.0, keep_slow=True, amount=0.5, match=False), 1, 1)
        self.assertLess(abs(1200 * math.log2(len(y) / len(x)) - 20.0), 0.01)

    @unittest.skipUnless(audio.rubberband_path(), "Rubber Band is not installed")
    def test_keep_length_stays_lower_in_pitch_and_the_same_length(self):
        x = sine(1000.0, 8.0, 0.3)
        y, info = D.process(x, SR, V(slow_cents=50.0, keep_length=True, match=False), 1, 1)
        self.assertEqual(len(y), len(x))
        self.assertLess(abs(cents(freq_by_zero_crossings(y[SR:-SR, 0]), 1000.0) + 50.0), 2.0)

    def test_keep_length_works_without_rubber_band_too(self):
        import os
        from unittest import mock
        x = sine(1000.0, 4.0, 0.3)
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            y, _ = D.process(x, SR, V(slow_cents=50.0, keep_length=True, match=False), 1, 1)
        self.assertEqual(len(y), len(x))
        self.assertLess(abs(cents(freq_by_zero_crossings(y[SR:-SR, 0]), 1000.0) + 50.0), 4.0)

    def test_the_slow_modes_refuse_what_cannot_work(self):
        x = sine(1000.0, 1.0)
        for kw, word in ((dict(keep_slow=True), "need a print"), (dict(keep_length=True), "need a print"),
                         (dict(slow_cents=20.0, keep_slow=True, keep_length=True), "not both"),
                         (dict(slow_cents=20.0, keep_slow=True, wet=0.5), "--wet 1")):
            with self.assertRaises(CreateError) as cm:
                D.process(x, SR, V(**kw), 1, 1)
            self.assertIn(word, str(cm.exception))


# ================================================================ the whole job
class ProcessTest(unittest.TestCase):
    def test_every_preset_keeps_the_length_matches_loudness_and_stays_under_the_ceiling(self):
        x = song().mix[: 12 * SR]
        lin = dsp.lufs(x.astype(np.float64), SR)
        for name in D.PRESETS:
            y, info = D.process(x, SR, P.resolve({}, D.PARAMS, D.PRESETS, name), 1, 1)
            self.assertEqual(len(y), len(x), name)
            self.assertEqual(y.dtype, np.float32)
            self.assertTrue(np.isfinite(y).all(), name)
            self.assertLessEqual(audio.true_peak_db(y, SR), -1.0 + 0.02, name)
            self.assertLess(abs(dsp.lufs(y.astype(np.float64), SR) - lin), 0.2, name)
            self.assertGreater(len(info["stages_on"]), 0, name)

    def test_odd_lengths_rates_and_channel_counts_come_out_exact(self):
        for sr, ch, n in ((22050, 1, 22050 * 2 + 37), (48000, 2, 48000 + 5), (16000, 2, 16000 * 3 + 1), (44100, 1, 300)):
            x = np.random.default_rng(3).standard_normal((n, ch)).astype(np.float32) * 0.05
            for name in D.PRESETS:
                y, _ = D.process(x, sr, P.resolve({}, D.PARAMS, D.PRESETS, name), 1, 1)
                self.assertEqual(y.shape, x.shape, f"{name} {sr} {ch} {n}")
                self.assertTrue(np.isfinite(y).all())
            y, _ = D.process(x, sr, V(slow_cents=30.0), 1, 1)
            self.assertEqual(len(y), n)
            y, info = D.process(x, sr, V(slow_cents=30.0, keep_slow=True), 1, 1)
            self.assertEqual(len(y), info["print"]["slowed_samples"])

    def test_amount_zero_changes_nothing(self):
        x = song().mix[: 6 * SR]
        y, info = D.process(x, SR, P.resolve({"amount": 0.0}, D.PARAMS, D.PRESETS, "blown-tape"), 1, 1)
        self.assertLess(float(np.max(np.abs(y - x))), 1e-6)
        self.assertEqual(info["stages_on"], [])

    def test_wet_blends_with_the_source(self):
        x = song().mix[: 6 * SR]
        v = dict(tone=True, hf_loss_hz=3000.0, head_bump_db=0.0, low_cut_hz=0.0, match=False)
        dry, _ = D.process(x, SR, V(wet=0.0, **v), 1, 1)
        half, _ = D.process(x, SR, V(wet=0.5, **v), 1, 1)
        full, _ = D.process(x, SR, V(wet=1.0, **v), 1, 1)
        self.assertLess(float(np.max(np.abs(dry - x))), 1e-6)
        self.assertLess(float(np.max(np.abs(half - (0.5 * x + 0.5 * full)))), 1e-5)

    def test_a_hot_source_is_brought_under_the_ceiling(self):
        x = sine(1000.0, 3.0, 0.999)
        y, info = D.process(x, SR, V(tone=True, hf_loss_hz=20000.0, head_bump_db=0.0, low_cut_hz=0.0), 1, 1)
        self.assertLessEqual(audio.true_peak_db(y, SR), -0.98)
        self.assertLessEqual(info["true_peak_db"], -0.98)

    def test_the_level_match_can_be_switched_off(self):
        x = noise(6.0, 0.05)
        y, info = D.process(x, SR, V(tone=True, hf_loss_hz=1500.0, head_bump_db=0.0, low_cut_hz=0.0, match=False), 1, 1)
        self.assertEqual(info["level_gain_db"], 0.0)
        self.assertLess(dsp.lufs(y.astype(np.float64), SR), dsp.lufs(x.astype(np.float64), SR) - 1.0)

    def test_same_seed_same_bytes_and_other_seeds_differ(self):
        x = song().mix[: 5 * SR]
        v = P.resolve({"dropout_rate": 20.0}, D.PARAMS, D.PRESETS, "blown-tape")
        a, _ = D.process(x, SR, v, 7, 1)
        b, _ = D.process(x, SR, v, 7, 1)
        c, _ = D.process(x, SR, v, 8, 1)
        d, _ = D.process(x, SR, v, 7, 2)
        self.assertEqual(O.audio_hash(a), O.audio_hash(b))
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))
        self.assertFalse(np.array_equal(a, d))

    def test_damaged_samples_do_not_get_into_the_result(self):
        x = noise(1.0, 0.05)
        x[100, 0], x[200, 1] = np.nan, np.inf
        y, _ = D.process(x, SR, P.resolve({}, D.PARAMS, D.PRESETS, "blown-tape"), 1, 1)
        self.assertTrue(np.isfinite(y).all())

    def test_tiny_files_come_out_exact(self):
        for n in (1, 2, 17, 64, 65):
            for name in D.PRESETS:
                x = noise(1.0, 0.1)[:n]
                y, _ = D.process(x, SR, P.resolve({"slow_cents": 20.0}, D.PARAMS, D.PRESETS, name), 1, 1)
                self.assertEqual(len(y), n)
                self.assertTrue(np.isfinite(y).all())

    def test_mono_stereo_and_a_flat_array_are_all_accepted(self):
        x = noise(1.0, 0.1, ch=1)
        y, _ = D.process(x[:, 0], SR, V(tone=True), 1, 1)
        self.assertEqual(y.shape, (len(x), 1))

    def test_a_silent_file_with_every_stage_on_does_not_blow_up(self):
        v = P.resolve({"pump": True, "crackle": True, "hum": True, "crush": True, "narrow": True, "band_limit": True, "slow_cents": 20.0},
                      D.PARAMS, D.PRESETS)
        y, info = D.process(np.zeros((SR, 2), np.float32), SR, v, 1, 1)
        self.assertTrue(np.isfinite(y).all())
        self.assertEqual(len(y), SR)


class KeepLockedTest(unittest.TestCase):
    def test_the_protected_bars_are_the_source_exactly(self):
        s = song()
        x = s.mix
        y, _ = D.process(x, SR, P.resolve({}, D.PARAMS, D.PRESETS, "blown-tape"), 1, 1)
        res = D.keep_locked_bars(y, x, s.timemap, SR, [3, 4], n_bars=s.bars)
        a, z = audio.bars_to_samples(s.timemap, 3, 4, SR)
        self.assertTrue(np.array_equal(res[a:z], x[a:z]))
        far = slice(audio.bars_to_samples(s.timemap, 7, 7, SR)[0], audio.bars_to_samples(s.timemap, 7, 7, SR)[1])
        self.assertTrue(np.array_equal(res[far], y[far]))
        self.assertFalse(np.array_equal(y[a:z], x[a:z]))
        self.assertEqual(len(res), len(y))

    def test_the_edges_are_short_equal_power_fades(self):
        s = song()
        x = sine(200.0, len(s.mix) / SR, 0.3)[: len(s.mix)]
        y = np.zeros_like(x) + 0.05
        res = D.keep_locked_bars(y, x, s.timemap, SR, [3, 3], fade_ms=10.0, n_bars=s.bars)
        a, z = audio.bars_to_samples(s.timemap, 3, 3, SR)
        f = int(round(0.010 * SR))
        self.assertTrue(np.array_equal(res[a - f - 1], y[a - f - 1]))
        self.assertTrue(np.array_equal(res[a], x[a]))
        step = np.abs(np.diff(res[a - f - 5:a + 5, 0]))
        self.assertLess(float(step.max()), 0.02)                                                 # no click at the join


# ================================================================ the command
class CommandTest(Tmp):
    def setUp(self):
        super().setUp()
        s = song()
        self.s = s
        self.src = self.wav("take one.wav", s.mix[: 8 * SR])
        self.src_hash = O.file_hash(self.src)

    def test_report_first_writes_nothing(self):
        d = self.tmp / "outdir"
        text = run_cli(self.src, "--preset", "blown-tape")
        self.assertIn("Report only: nothing was written", text)
        self.assertIn("exactly the source's length", text)
        self.assertIn("Nothing here was judged by ear", text)
        self.assertFalse(d.exists())
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["take one.wav"])
        self.assertEqual(O.file_hash(self.src), self.src_hash)

    def test_out_writes_new_files_with_provenance_and_a_manifest(self):
        d = self.tmp / "o"
        text = run_cli(self.src, "--preset", "dusty-record", "--out", d)
        folder = d / "degrade-1"
        wav = folder / "take_one-degraded-take1.wav"
        self.assertTrue(wav.is_file(), text)
        for n in (wav.name + ".prov.json", "take_one-degraded-take1.events.json", "take_one-degraded-take1.events.json.prov.json", "manifest.json"):
            self.assertTrue((folder / n).is_file(), n)
        info = sf.info(str(wav))
        self.assertEqual((info.samplerate, info.subtype, info.frames), (SR, "PCM_24", 8 * SR))
        prov = json.loads((folder / (wav.name + ".prov.json")).read_text(encoding="utf-8"))
        self.assertEqual(prov["made_by"], "made by rule, no AI model")
        self.assertEqual(prov["params"]["preset"] if "preset" in prov["params"] else "", "")
        man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(man["command"], "degrade")
        self.assertEqual(len(man["takes"]), 1)
        ev = json.loads((folder / "take_one-degraded-take1.events.json").read_text(encoding="utf-8"))
        self.assertTrue(ev["exact_length"])
        self.assertEqual(ev["samples"], 8 * SR)
        self.assertEqual(O.file_hash(self.src), self.src_hash)
        self.assertNotIn("/Users", (folder / "manifest.json").read_text(encoding="utf-8"))
        run_cli(self.src, "--out", d)
        self.assertTrue((d / "degrade-2").is_dir())                                              # a second run never touches the first
        self.assertEqual(O.file_hash(wav), O.file_hash(d / "degrade-1" / wav.name))

    def test_takes_are_different_and_the_same_seed_is_the_same_file(self):
        d = self.tmp / "o"
        run_cli(self.src, "--takes", 3, "--out", d, "--seed", 5)
        run_cli(self.src, "--takes", 3, "--out", d, "--seed", 5)
        a = [sf.read(str(d / "degrade-1" / f"take_one-degraded-take{n}.wav"))[0] for n in (1, 2, 3)]
        self.assertFalse(np.array_equal(a[0], a[1]))
        self.assertFalse(np.array_equal(a[1], a[2]))
        for n in (1, 2, 3):
            self.assertEqual(O.file_hash(d / "degrade-1" / f"take_one-degraded-take{n}.wav"),
                             O.file_hash(d / "degrade-2" / f"take_one-degraded-take{n}.wav"))

    def test_json_output(self):
        text = run_cli(self.src, "--json", "--preset", "thin-radio")
        j = json.loads(text)
        self.assertTrue(j["report_only"])
        self.assertEqual(j["results"][0]["exact_length"], True)
        self.assertIn("narrow", j["results"][0]["stages_on"])

    def test_keep_slow_says_the_new_length(self):
        text = run_cli(self.src, "--preset", "slowed-print", "--slow-cents", 100, "--keep-slow")
        self.assertIn("NEW length", text)
        self.assertIn("left slowed", text)
        self.assertNotIn("exactly the source's length", text)

    def test_the_report_names_each_stage_in_plain_words(self):
        text = run_cli(self.src, "--preset", "blown-tape", "--crackle", "--hum", "--crush")
        for word in ("pump", "saturation", "wobble", "tone", "dropouts", "crush", "narrow", "hiss", "hum", "crackle", "timing moves at most"):
            self.assertIn(word, text)

    def test_errors_are_one_plain_sentence(self):
        cases = [([str(self.tmp / "nope.wav")], "nope.wav"),
                 ([self.src, "--slow-cents", "20", "--slow-percent", "2"], "not both"),
                 ([self.src, "--preset", "nothing-like-it"], "unknown preset"),
                 ([self.src, "--protect", "2"], "lead sheet"),
                 ([self.src, "--lock", "2", "--sheet", self.tmp / "x.json"], "")]
        for argv, word in cases:
            with self.assertRaises(SystemExit) as cm:
                run_cli(*argv)
            self.assertTrue(str(cm.exception), argv)
            self.assertIn(word, str(cm.exception))
            self.assertIsInstance(cm.exception, CreateError) if word else None
        txt = self.tmp / "notes.txt"
        txt.write_text("not audio", encoding="utf-8")
        with self.assertRaises(SystemExit):
            run_cli(txt)

    def test_a_file_that_is_too_long_is_refused(self):
        long = self.tmp / "long.wav"
        with sf.SoundFile(str(long), "w", 8000, 1, "PCM_16") as f:
            for _ in range(int(16 * 60 // 10) + 1):
                f.write(np.zeros(8000 * 10, np.float32))
        with self.assertRaises(SystemExit) as cm:
            run_cli(long)
        self.assertIn("minutes", str(cm.exception))

    def test_protect_keeps_those_bars_bit_identical(self):
        sheet = self.tmp / "sheet.json"
        S.save(sheet, self.s.sheet)
        d = self.tmp / "o"
        run_cli(self.src, "--preset", "blown-tape", "--sheet", sheet, "--protect", "2,3", "--out", d)
        res = sf.read(str(d / "degrade-1" / "take_one-degraded-take1.wav"), dtype="float32")[0]
        src = sf.read(str(self.src), dtype="float32")[0]
        a, z = audio.bars_to_samples(self.s.timemap, 2, 3, SR)
        self.assertTrue(np.array_equal(res[a:z], src[a:z]))
        b0 = audio.bars_to_samples(self.s.timemap, 4, 4, SR)[0] + 5000
        self.assertFalse(np.array_equal(res[b0:b0 + 2000], src[b0:b0 + 2000]))
        with self.assertRaises(SystemExit) as cm:
            run_cli(self.src, "--sheet", sheet, "--protect", "99")
        self.assertIn("8 bars", str(cm.exception))

    def test_lock_keeps_bars_from_the_previous_take(self):
        sheet = self.tmp / "sheet.json"
        S.save(sheet, self.s.sheet)
        d = self.tmp / "o"
        with self.assertRaises(SystemExit) as cm:
            run_cli(self.src, "--sheet", sheet, "--lock", "2", "--out", d)
        self.assertIn("no earlier", str(cm.exception))
        with self.assertRaises(SystemExit) as cm:
            run_cli(self.src, "--sheet", sheet, "--lock", "2")
        self.assertIn("--out", str(cm.exception))
        run_cli(self.src, "--preset", "blown-tape", "--sheet", sheet, "--out", d, "--seed", 1)
        text = run_cli(self.src, "--preset", "blown-tape", "--sheet", sheet, "--out", d, "--seed", 2, "--lock", "3-4")
        self.assertNotIn("no bars were kept", text)
        self.assertIn("bars kept: 3-4", text)
        first = sf.read(str(d / "degrade-1" / "take_one-degraded-take1.wav"), dtype="float32")[0]
        second = sf.read(str(d / "degrade-2" / "take_one-degraded-take1.wav"), dtype="float32")[0]
        a, z = audio.bars_to_samples(self.s.timemap, 3, 4, SR)
        self.assertTrue(np.array_equal(second[a:z], first[a:z]))
        b0 = audio.bars_to_samples(self.s.timemap, 2, 2, SR)[0] + 5000
        self.assertFalse(np.array_equal(second[b0:b0 + 2000], first[b0:b0 + 2000]))

    def test_a_hand_typed_percent_beats_a_presets_cents(self):
        text = run_cli(self.src, "--preset", "slowed-print", "--slow-percent", "2", "--json")
        j = json.loads(text)
        self.assertAlmostEqual(j["results"][0]["print"]["cents"], -1200 * math.log2(0.98), places=4)
        j = json.loads(run_cli(self.src, "--preset", "slowed-print", "--slow-cents", "60", "--json"))
        self.assertAlmostEqual(j["results"][0]["print"]["cents"], 60.0, places=4)

    def test_a_wobble_looser_than_the_players_is_warned_about(self):
        import copy
        sh = copy.deepcopy(self.s.sheet)
        for r in sh["feel"]["roles"].values():
            r["jitter_ms"] = 0.1
        sheet = self.tmp / "tight.json"
        S.save(sheet, sh)
        text = run_cli(self.src, "--sheet", sheet, "--wow-cents", "30")
        self.assertIn("more than three times your players' own measured looseness", text)
        text = run_cli(self.src, "--sheet", sheet, "--no-wobble")
        self.assertNotIn("looseness", text)
        plain = self.tmp / "plain.json"
        S.save(plain, self.s.sheet)                                                              # nothing measured: nothing to compare with
        self.assertNotIn("looseness", run_cli(self.src, "--sheet", plain, "--wow-cents", "30"))

    def test_the_cli_knows_the_command_and_its_help_is_the_docstring(self):
        names = [n for _, cmds in cli.GROUPS for n, _, _ in cmds]
        self.assertIn("degrade", names)
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stdout(io.StringIO()) as buf:
            D.main(["-h"])
        self.assertEqual(cm.exception.code, 0)
        h = buf.getvalue()
        for word in ("WHAT IT NEVER DOES", "--slow-cents", "--keep-slow", "--wet", "--amount", "worn-cassette", "blown-tape", "dusty-record",
                     "thin-radio", "crushed-low-bit", "slowed-print", "--out", "--seed", "--takes", "--lock", "--json", "--sheet"):
            self.assertIn(word, h)


class RepairTest(Tmp):
    """The checker's findings: kept bars and dropouts, the wet blend and the beds, no extra library, the flag named in errors."""
    DROP_ONLY = ["--no-saturation", "--no-wobble", "--no-tone", "--no-hiss", "--dropout-rate", "90"]

    def dip_db(self, res, src, d):
        """The level of the result against the source over the middle fifth of a dropout (negative: it dipped)."""
        mid = (d["start_sec"] + d["length_ms"] / 2000.0) * SR
        half = max(8, int(d["length_ms"] / 1000.0 * SR * 0.1))
        a, z = int(mid) - half, int(mid) + half
        return D.rms_db(res[a:z]) - D.rms_db(src[a:z])

    def sheeted(self):
        s = song()
        whole = self.wav("whole.wav", s.mix)
        sheet = self.tmp / "sheet.json"
        S.save(sheet, s.sheet)
        return s, whole, sheet

    def test_protect_does_not_report_dropouts_the_file_does_not_have(self):
        s, whole, sheet = self.sheeted()
        d = self.tmp / "o"
        text = run_cli(whole, *self.DROP_ONLY, "--no-match", "--sheet", sheet, "--protect", "2-3", "--out", d)
        ev = json.loads((d / "degrade-1" / "whole-degraded-take1.events.json").read_text(encoding="utf-8"))
        res = sf.read(str(d / "degrade-1" / "whole-degraded-take1.wav"), dtype="float64")[0]
        src = sf.read(str(whole), dtype="float64")[0]
        a, z = audio.bars_to_samples(s.timemap, 2, 3, SR)
        gone = ev["dropouts_removed_by_kept_bars"]
        self.assertTrue(gone, "the seed must put at least one dropout inside the kept bars for this test to mean anything")
        self.assertTrue(ev["dropouts"])
        for x in ev["dropouts"]:
            self.assertFalse(a <= x["start_sec"] * SR and (x["start_sec"] + x["length_ms"] / 1000.0) * SR <= z)
            self.assertLess(self.dip_db(res, src, x), -3.0, x)                                    # every one that is listed is in the audio
        for x in gone:
            self.assertGreater(x["start_sec"] * SR, a - 1)
            self.assertLess(abs(self.dip_db(res, src, x)), 0.01)                                  # and the removed ones are not
        self.assertIn(f"{len(gone)} more fell in the bars kept clean", text)
        # the same seed with nothing kept clean places the sum of the two
        plain, info = D.process(src.astype(np.float32), SR, P.resolve(dict(OFF, dropouts=True, dropout_rate=90.0, match=False), D.PARAMS, D.PRESETS), 1, 1)
        self.assertEqual(len(info["dropouts"]), len(ev["dropouts"]) + len(gone))

    def test_protect_matches_the_loudness_with_the_kept_bars_in_place(self):
        s, whole, sheet = self.sheeted()
        d = self.tmp / "o"
        text = run_cli(whole, "--preset", "blown-tape", "--sheet", sheet, "--protect", "2-5", "--out", d, "--json")
        res = sf.read(str(d / "degrade-1" / "whole-degraded-take1.wav"), dtype="float64")[0]
        src = sf.read(str(whole), dtype="float64")[0]
        self.assertLess(abs(dsp.lufs(res, SR) - dsp.lufs(src, SR)), 0.1)
        self.assertLess(audio.true_peak_db(res.astype(np.float32), SR), -0.99)

    def test_the_wet_blend_says_the_hiss_level_that_is_in_the_file(self):
        sil = self.wav("sil.wav", np.zeros((SR * 4, 2), np.float32))
        flags = ["--no-saturation", "--no-wobble", "--no-tone", "--no-dropouts", "--hiss-db", "-50"]
        d = self.tmp / "o"
        text = run_cli(sil, *flags, "--wet", "0.5", "--out", d)
        self.assertIn("-50.0 dBFS RMS (-56.0 in the result", text)
        self.assertIn("--wet 0.50 lowers the beds", text)
        res = sf.read(str(d / "degrade-1" / "sil-degraded-take1.wav"), dtype="float64")[0]
        self.assertLess(abs(D.rms_db(res) - (-56.02)), 0.15)                                      # what the text says is what the file has
        self.assertNotIn("in the result", run_cli(sil, *flags))
        self.assertIn("lowers them too", D.__doc__)
        self.assertIn("lowers the hiss, hum and crackle", D.PARAMS["wet"].help)

    def test_no_extra_library_is_needed_for_the_resampling_or_the_oversampling(self):
        import unittest.mock as mock
        src = (Path(__file__).resolve().parents[1] / "hypnomix" / "create" / "degrade.py").read_text(encoding="utf-8")
        self.assertNotIn("soxr", src)
        x = sine(1000.0, 3.0, 0.3)
        with mock.patch.dict(sys.modules, {"soxr": None}):                                         # importing it would now fail
            y, info = D.process(x, SR, V(saturation=True, drive=0.5, slow_cents=50.0), 1, 1)
        self.assertEqual(len(y), len(x))
        self.assertLess(abs(cents(freq_by_zero_crossings(y[SR // 2:-SR // 2, 0]), 1000.0)), 0.5)

    def test_bar_errors_name_the_option_that_was_typed(self):
        s, whole, sheet = self.sheeted()
        for argv, flag, other in ((["--protect", "abc"], "--protect", "--lock"), (["--protect", "0"], "--protect", "--lock"),
                                  (["--lock", "abc"], "--lock", "--protect")):
            with self.assertRaises(SystemExit) as cm:
                run_cli(whole, "--sheet", sheet, *argv)
            self.assertIn(flag, str(cm.exception))
            self.assertNotIn(other, str(cm.exception))

    def test_the_dropout_places_are_on_the_clock_of_the_file_after_a_print(self):
        x = sine(440.0, 20.0, 0.3, ch=1)
        y, info = D.process(x, SR, V(dropouts=True, dropout_rate=60.0, slow_cents=100.0, match=False), 2, 1)
        self.assertEqual(len(y), len(x))
        self.assertGreaterEqual(len(info["dropouts"]), 5)
        for d in info["dropouts"]:
            self.assertLess(self.dip_db(y.astype(np.float64), x.astype(np.float64), d), -3.0, d)


class WordsTest(unittest.TestCase):
    def test_no_product_artist_or_computer_names_in_the_tool_its_tests_or_its_article(self):
        root = Path(__file__).resolve().parents[1]
        files = [root / "hypnomix" / "create" / "degrade.py", Path(__file__), root / "hypnomix" / "app" / "wiki" / "articles" / "30-degrade.html"]
        for f in files:                                  # names are fingerprints in create_fixtures (never text here); see F.names_in
            hit = F.names_in(f.read_text(encoding="utf-8"), paths=f.suffix != ".py" or f.name == "degrade.py")
            self.assertIsNone(hit, f"{f.name}: {hit}")

    def test_the_article_exists_names_the_command_and_has_the_header(self):
        art = (Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "wiki" / "articles" / "30-degrade.html").read_text(encoding="utf-8")
        self.assertIn("<code>degrade</code>", art)
        self.assertIn("group: Workshop", art)
        for k in ("title:", "sub:", "teaser:"):
            self.assertIn(k, art.split("-->")[0])


if __name__ == "__main__":
    unittest.main()
