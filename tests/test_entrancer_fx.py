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


if __name__ == "__main__":
    unittest.main()
