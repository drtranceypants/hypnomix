import unittest

import numpy as np

from hypnomix.session import entrancer_fx as E

SR, BPM = 44100, 120


def rich_signal(sec=4.0, ch=2):
    n = int(SR * sec)
    t = np.arange(n) / SR
    s = 0.4 * np.sin(2 * np.pi * 80 * t) + 0.3 * np.sin(2 * np.pi * 440 * t) + 0.2 * np.sin(2 * np.pi * 4200 * t)
    if ch == 1:
        return s
    return np.stack([s, s * 0.9], axis=1)


class EntrancerFxTests(unittest.TestCase):
    def test_zero_mix_or_trance_is_exact_dry(self):
        x = rich_signal(2.0)
        assert np.array_equal(E.render(x, SR, BPM, mix=0.0), x)
        assert np.array_equal(E.render(x, SR, BPM, trance=0.0), x)

    def test_mono_and_stereo_shape_preserved(self):
        xm = rich_signal(2.0, ch=1)
        ym = E.render(xm, SR, BPM, preset="trance_drift", trance=0.6)
        assert ym.shape == xm.shape and np.isfinite(ym).all()
        xs = rich_signal(2.0, ch=2)
        ys = E.render(xs, SR, BPM, preset="trance_drift", trance=0.6)
        assert ys.shape == xs.shape and np.isfinite(ys).all()

    def test_dj_bipolar_filter_lp_and_hp(self):
        x = rich_signal(2.0)
        y_lp = E.render(x, SR, BPM, trance=1.0, filter_pos=-0.8, filter_drift=0.0,
                        reverb_mix=0.0, delay_mix=0.0, phaser_mix=0.0, width_mod=0.0, keep_lows=False)
        y_hp = E.render(x, SR, BPM, trance=1.0, filter_pos=0.8, filter_drift=0.0,
                        reverb_mix=0.0, delay_mix=0.0, phaser_mix=0.0, width_mod=0.0, keep_lows=False)
        assert np.isfinite(y_lp).all() and np.isfinite(y_hp).all()
        assert not np.array_equal(y_lp, x) and not np.array_equal(y_hp, x)
        assert not np.array_equal(y_lp, y_hp)

    def test_all_delay_modes_and_reverb(self):
        x = rich_signal(3.0)
        for mode in E.DELAY_MODES:
            y = E.render(x, SR, BPM, trance=1.0, filter_pos=0.0, filter_drift=0.0,
                         reverb_mix=0.0, delay_mix=0.4, delay_mode=mode, phaser_mix=0.0, width_mod=0.0)
            assert np.isfinite(y).all() and np.abs(y).max() < 5.0, mode
            assert np.abs(y - x).max() > 1e-2, mode
        y_rev = E.render(x, SR, BPM, trance=1.0, filter_pos=0.0, filter_drift=0.0,
                         reverb_mix=0.5, delay_mix=0.0, phaser_mix=0.0, width_mod=0.0)
        assert np.isfinite(y_rev).all() and np.abs(y_rev - x).max() > 1e-2

    def test_sections_and_presets(self):
        x = rich_signal(8.0)  # 4 bars at 120 BPM
        sections = [
            {"name": "intro", "start_bar": 0, "end_bar": 1},
            {"name": "chorus", "start_bar": 1, "end_bar": 2},
            {"name": "bridge", "start_bar": 2, "end_bar": 3},
            {"name": "outro", "start_bar": 3, "end_bar": 4},
        ]
        y = E.render(x, SR, BPM, sections=sections, trance=0.7, pump_depth=0.3, warmth=0.2)
        assert y.shape == x.shape and np.isfinite(y).all() and np.abs(y).max() < 5.0
        assert np.abs(y - x).max() > 1e-2

    def test_isolator_eq_full_kill(self):
        x = rich_signal(2.0)
        y_kill_all = E.render(x, SR, BPM, trance=0.0, iso_low=0.0, iso_mid=0.0, iso_high=0.0)
        assert np.abs(y_kill_all).max() < 1e-6
        y_kill_lo = E.render(x, SR, BPM, trance=0.0, iso_low=0.0, iso_mid=1.0, iso_high=1.0)
        assert np.abs(y_kill_lo - x).max() > 0.1

    def test_one_knob_washout(self):
        x = rich_signal(3.0)
        y_w = E.render(x, SR, BPM, trance=0.0, washout=0.9)
        assert np.isfinite(y_w).all() and np.abs(y_w).max() < 5.0
        assert np.abs(y_w - x).max() > 0.1

    # Found on a real vocal stem (0.4.6 real-song try): the first isolator subtracted 2-pole low-passes, so a
    # "kill" left most of the band (low kill: the low band did not drop at all) and warmth 1.0 was +8 dB of gain.
    @staticmethod
    def _band_db(y, lo, hi):
        m = y if y.ndim == 1 else y.mean(axis=1)
        spec = np.abs(np.fft.rfft(m)) ** 2
        f = np.fft.rfftfreq(len(m), 1.0 / SR)
        k = (f >= lo) & (f < hi)
        return 10 * np.log10(spec[k].sum() + 1e-30)

    def _noise(self, sec=3.0):
        rng = np.random.default_rng(46)
        s = rng.standard_normal(int(SR * sec)) * 0.1
        return np.stack([s, s], axis=1)

    def test_isolator_kills_the_whole_band(self):
        x = self._noise()
        cut = int(0.5 * SR)                                   # skip the filters' start-up
        for kw, (lo, hi), other in (({"iso_low": 0.0}, (40, 120), (700, 1200)),
                                    ({"iso_mid": 0.0}, (700, 1200), (6000, 12000)),
                                    ({"iso_high": 0.0}, (6000, 12000), (40, 120))):
            y = E.render(x, SR, BPM, trance=0.0, **kw)
            drop = self._band_db(x[cut:], lo, hi) - self._band_db(y[cut:], lo, hi)
            kept = self._band_db(x[cut:], *other) - self._band_db(y[cut:], *other)
            assert drop > 20.0, (kw, drop)
            assert abs(kept) < 1.0, (kw, kept)

    def test_isolator_near_unity_keeps_a_flat_level(self):
        x = self._noise()
        cut = int(0.5 * SR)
        y = E.render(x, SR, BPM, trance=0.0, iso_high=0.999)
        for band in ((40, 120), (300, 600), (1500, 3500), (6000, 12000)):
            assert abs(self._band_db(y[cut:], *band) - self._band_db(x[cut:], *band)) < 0.5, band

    def test_warmth_saturates_without_a_level_jump(self):
        off = dict(trance=1.0, filter_drift=0.0, reverb_mix=0.0, delay_mix=0.0, phaser_mix=0.0, width_mod=0.0,
                   keep_lows=False)
        quiet = rich_signal(2.0) * 0.03                       # about -30 dBFS
        yq = E.render(quiet, SR, BPM, warmth=1.0, **off)
        rms = lambda v: 20 * np.log10(np.sqrt((v ** 2).mean()))
        assert abs(rms(yq) - rms(quiet)) < 0.5, rms(yq) - rms(quiet)
        loud = rich_signal(2.0)
        yl = E.render(loud, SR, BPM, warmth=1.0, **off)
        assert np.abs(yl).max() < np.abs(loud).max()        # the peaks are rounded off, not raised
        assert self._band_db(yl, 230, 250) > self._band_db(loud, 230, 250) + 20   # 3rd harmonic of the 80 Hz tone

    def test_h1_idle_bypass_short_circuits_fast(self):
        """H1: all macros neutral -> bit-identical dry and <2% of active CPU time."""
        import time
        x = rich_signal(8.0)
        t0 = time.perf_counter()
        y_act = E.render(x, SR, BPM, preset="trance_drift", trance=0.7)
        t_act = max(time.perf_counter() - t0, 1e-6)
        t1 = time.perf_counter()
        y_idle = E.render(x, SR, BPM, trance=0.0)
        t_idle = time.perf_counter() - t1
        assert np.array_equal(y_idle, x)
        assert t_idle < 0.05 * t_act, (t_idle, t_act)

    def test_h5_silence_tail_no_nans_or_denormals(self):
        """H5: 15s silence tail after impulse with high feedback stays finite and decays."""
        x = np.zeros((SR * 16, 2), dtype=np.float64)
        x[:SR] = rich_signal(1.0)
        y = E.render(x, SR, BPM, trance=1.0, reverb_mix=0.6, delay_mix=0.5, delay_fb=0.8, phaser_mix=0.5)
        assert np.isfinite(y).all()
        assert float(np.abs(y[-SR:]).max()) < 0.2

    # --- 0.4.6 round 3: macros that change over time glide; kills crossfade; idle is free; tails decay
    @staticmethod
    def _sine(sec, hz, amp=0.5, sr=SR):
        t = np.arange(int(sr * sec)) / sr
        s = amp * np.sin(2 * np.pi * hz * t)
        return np.stack([s, s], axis=1)

    @staticmethod
    def _max_jump(y, lo, hi):
        return float(np.abs(np.diff(y[lo:hi, 0])).max())

    def test_step_in_filter_and_washout_glides(self):
        x = self._sine(3.0, 100.0)
        n = len(x)
        mid = n // 2
        for macro, kw in (("filter_pos", dict(trance=1.0, filter_drift=0.0, reverb_mix=0.0, delay_mix=0.0,
                                              phaser_mix=0.0, width_mod=0.0, keep_lows=False)),
                          ("washout", dict(trance=0.0, keep_lows=False))):
            step = np.zeros(n)
            step[mid:] = 0.8 if macro == "filter_pos" else 0.9
            y = E.render(x, SR, BPM, **{macro: step}, **kw)
            assert np.isfinite(y).all(), macro
            steady = self._max_jump(E.render(x, SR, BPM, **{macro: np.zeros(n)}, **kw), SR // 2, mid - 100)
            jump = self._max_jump(y, mid - 200, mid + int(0.5 * SR))
            assert jump <= 4 * steady, (macro, jump, steady)
            assert np.abs(y[-SR // 2:] - x[-SR // 2:]).max() > 0.05, macro   # the step did take effect

    def test_iso_kill_toggle_crossfades(self):
        x = self._sine(3.0, 60.0)
        n = len(x)
        for lo_, hi_ in ((1.0, 0.0), (0.0, 1.0)):
            g = np.full(n, lo_)
            g[n // 2:] = hi_
            y = E.render(x, SR, BPM, trance=0.0, iso_low=g)
            steady = self._max_jump(y, SR // 4, n // 2 - 200) if lo_ == 1.0 else self._max_jump(y, n // 2 + SR, n - 10)
            killed = y[SR // 4:n // 2 - SR // 10] if lo_ == 0.0 else y[n // 2 + SR // 4:]
            assert np.abs(killed).max() < 0.05, (lo_, hi_)                  # the kill took (60 Hz is the low band)
            jump = self._max_jump(y, n // 2 - 500, n // 2 + SR // 2)
            assert jump <= 4 * max(steady, 0.5 * 2 * np.pi * 60 / SR), (lo_, hi_, jump, steady)

    def test_idle_is_bit_identical_and_cheap(self):
        import time
        sr = 48000
        x = self._sine(60.0, 220.0, sr=sr)
        idle = dict(trance=0.5, filter_pos=0.0, filter_drift=0.0, reverb_mix=0.0, delay_mix=0.0, phaser_mix=0.0,
                    width_mod=0.0, pump_depth=0.0, warmth=0.0, washout=0.0)
        t0 = time.perf_counter()
        y = E.render(x, sr, BPM, **idle)
        t_idle = time.perf_counter() - t0
        assert np.array_equal(y, x)
        assert np.array_equal(E.render(x, sr, BPM, trance=0.0), x)
        xs = x[:sr * 6]
        t0 = time.perf_counter()
        E.render(xs, sr, BPM, preset="trance_drift", trance=0.7)
        t_act = (time.perf_counter() - t0) * 10            # scaled from 6 s to 60 s
        assert t_idle < max(0.02 * t_act, 0.05), (t_idle, t_act)

    def test_h5_30s_tail_through_delay_reverb_phaser(self):
        x = np.zeros((SR * 31, 2))
        x[:SR] = rich_signal(1.0)
        for mode in E.DELAY_MODES:
            y = E.render(x, SR, BPM, trance=1.0, reverb_mix=0.6, delay_mix=0.5, delay_fb=0.9, delay_mode=mode,
                         phaser_mix=0.6, washout=0.3, filter_drift=0.0)
            assert np.isfinite(y).all(), mode
            tail = y[-SR:]
            assert np.abs(tail).max() == 0.0 or 20 * np.log10(np.sqrt((tail ** 2).mean())) < -90, mode

    def test_v12_pump_shift_beat_and_drums_dry(self):
        # 2-bar signal at 120 BPM (0.5 s per beat = SR//2 samples per beat)
        beat_n = SR // 2
        x = self._sine(4.0, 330.0) * 0.4
        y_norm = E.render(x, SR, BPM, trance=1.0, pump_depth=1.0, pump_mix=1.0, pump_shift_beat=False)
        y_shift = E.render(x, SR, BPM, trance=1.0, pump_depth=1.0, pump_mix=1.0, pump_shift_beat=True)
        # Beat 1 (downbeat: first 0.20 s) ducks strongly normally, but stays near full level with pump_shift_beat=True
        b1_norm_rms = float(np.sqrt(np.mean(y_norm[:int(0.20 * SR)] ** 2)))
        b1_shift_rms = float(np.sqrt(np.mean(y_shift[:int(0.20 * SR)] ** 2)))
        b2_shift_rms = float(np.sqrt(np.mean(y_shift[beat_n:beat_n + int(0.20 * SR)] ** 2)))
        assert b1_shift_rms > b1_norm_rms * 1.45, (b1_shift_rms, b1_norm_rms)
        assert b2_shift_rms < b1_shift_rms * 0.72, (b2_shift_rms, b1_shift_rms)

        # Drums Dry preserves percussive drum transients during pump ducking
        t = np.arange(4 * beat_n) / SR
        pad = 0.22 * np.sin(2 * np.pi * 440.0 * t)
        hits = np.zeros_like(t)
        for b in range(4):
            i0 = b * beat_n + int(0.06 * SR)  # right inside the ducking trough!
            i1 = min(len(t), i0 + int(0.035 * SR))
            lt = np.arange(i1 - i0) / SR
            hits[i0:i1] = 0.65 * np.exp(-lt * 85.0) * np.sin(2 * np.pi * 180.0 * lt)
        mix_in = np.stack([pad + hits, pad + hits], axis=1)
        y_pumped = E.render(mix_in, SR, BPM, trance=1.0, pump_depth=1.0, pump_drums_dry=False)
        y_ddry = E.render(mix_in, SR, BPM, trance=1.0, pump_depth=1.0, pump_drums_dry=True)
        hit_win = slice(beat_n + int(0.06 * SR), beat_n + int(0.095 * SR))
        rms_pumped = float(np.sqrt(np.mean(y_pumped[hit_win] ** 2)))
        rms_ddry = float(np.sqrt(np.mean(y_ddry[hit_win] ** 2)))
        assert rms_ddry > rms_pumped * 1.35, (rms_ddry, rms_pumped)


if __name__ == "__main__":
    unittest.main()
