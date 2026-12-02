import unittest

import numpy as np

from hypnomix.session import turnaround_fx as T

SR, BPM = 44100, 120
STEP = SR * 60 / BPM / 4          # 5512.5 samples
BAR = int(round(STEP * 16))


def only(*names, **kw):
    w = {n: 0 for n in T.IDS}
    for n in names:
        w[n] = 1
    return dict(weights=w, chance=1.0, **kw)


def tone(n, ch=2):
    t = np.arange(n) / SR
    s = 0.5 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 3100 * t)
    return np.stack([s] * ch, 1) if ch else s



def run_single(effect, x, p=0.1, L_steps=8, first=40, mix=1.0, keep_lows=False, **kw):
    """Force one segment of `effect` by rendering a hand-made pattern."""
    orig = T.pattern
    T.pattern = lambda *a, **k: [{"start": 0, "length": L_steps, "effect": T.IDS[effect], "name": effect, "p": p}]
    try:
        return T.render_window(x, SR, BPM, 0, first, L_steps, 0, 0.0, keep_lows=keep_lows, humanise_ms=0.0, mix=mix, **kw)
    finally:
        T.pattern = orig



class TurnaroundFx(unittest.TestCase):
    def test_rng_golden(self):
        # Park-Miller from s=1: the minimal-standard sequence
        r = T.ParkMiller(1)
        assert [r.rnd() * T._M for _ in range(4)] == [16807, 282475249, 1622650073, 984943658]
        assert T.seed_state(1, 0, 1) == 7920
        assert T.seed_state(42, 3, 2) == 437328          # epoch = 3 // 2 = 1
        assert T.seed_state(5, 9, 0) == T.seed_state(5, 0, 1)   # evolve 0: never
        r = T.ParkMiller(T.seed_state(1, 0, 1))
        got = [r.rnd() for _ in range(5)]
        want = [0.06198484453465084, 0.7792820938766385, 0.3941517846631593, 0.5090448337183543, 0.516520304380227]
        assert np.allclose(got, want, atol=1e-15, rtol=0)


    def test_pattern_golden_and_deterministic(self):
        a = T.pattern(1, 0, 8, 2, None, 0.75, 1)
        assert a == T.pattern(1, 0, 8, 2, None, 0.75, 1)
        assert [(s["start"], s["length"], s["name"]) for s in a] == [(0, 2, "gate"), (6, 2, "drop")]
        assert [(s["start"], s["length"], s["name"]) for s in T.pattern(1, 2, 8, 2, None, 0.75, 1)] == [(0, 8, "tapestop")]
        assert T.pattern(1, 0, 8, 2, None, 0.0, 1) == []


    def test_pattern_tiles_and_respects_weights(self):
        for seed in range(1, 40):
            for fi in range(6):
                for W in (4, 8, 16, 32):
                    segs = T.pattern(seed, fi, W, 3, {"repeat": 0, "roll": 0, "echo": 0, "crush": 5}, 1.0, 1)
                    end = 0
                    for s in segs:
                        assert s["start"] >= end and s["length"] >= 1 and s["start"] + s["length"] <= W
                        assert s["effect"] not in (1, 2, 10)
                        end = s["start"] + s["length"]
                    assert segs and end == W          # the last segment ends exactly at the window end
                    assert all(a["effect"] != b["effect"] for a, b in zip(segs, segs[1:]))


    def test_fill_windows_grow(self):
        w = T.fill_windows(16, 4, 8, True, 4)
        assert [(f, W, b) for f, _, W, b in w] == [(0, 8, 0), (1, 16, 1), (2, 8, 0), (3, 32, 2)]
        assert [first + W for _, first, W, _ in w] == [4 * 16, 8 * 16, 12 * 16, 16 * 16]
        assert all(W == 8 for _, _, W, _ in T.fill_windows(16, 4, 8, False, 4))
        assert T.fill_windows(16, 4, 32, True, 4)[3][2] == 32      # capped


    def test_length_and_chance_zero_exact(self):
        x = tone(SR * 40)
        y = T.render(x, SR, BPM, 0.0, chance=0.0)
        assert y.shape == x.shape and np.array_equal(y, x)
        y = T.render(x[:, 0], SR, BPM, 0.0, seed=2, level=3)
        assert y.shape == (len(x),)
        odd = tone(SR * 40 + 1234)
        assert len(T.render(odd, SR, BPM, 0.0, seed=2, level=3)) == len(odd)


    def test_untouched_outside_windows_and_downbeats(self):
        x = np.random.RandomState(1).randn(SR * 70, 2) * 0.1
        kw = dict(seed=3, level=3, chance=1.0, weights={"echo": 0})
        y = T.render(x, SR, BPM, 0.0, **kw)
        mask = np.zeros(len(x), bool)
        for fi, first, W, _ in T.fill_windows(len(x) // BAR, 4, 8, True, 4):
            a = int(round(first * STEP)); b = int(round((first + W) * STEP))
            mask[a:b] = True
            assert np.array_equal(y[b:b + 50], x[b:b + 50])        # the next downbeat is untouched
        assert not np.array_equal(y[mask], x[mask])
        assert np.array_equal(y[~mask], x[~mask])


    def test_echo_tail_rings_after_window_only_added(self):
        x = np.zeros((SR * 20, 2)); x[:, :] = tone(SR * 20)
        y = T.render(x, SR, BPM, 0.0, **only("echo", seed=1))
        b = int(round(64 * STEP))
        assert np.abs(y[b + 100:b + int(3 * STEP)] - x[b + 100:b + int(3 * STEP)]).max() > 1e-3


    def test_reverse_relationship(self):
        x = np.random.RandomState(2).randn(SR * 12, 1)
        y = run_single("reverse", x, safety_clip=False)     # raw relationship on a hot noise file
        a = int(round(40 * STEP)); L = int(round(48 * STEP)) - a
        mid = np.arange(int(0.01 * SR), L - int(0.01 * SR))
        assert np.allclose(y[a + mid, 0], x[a - BAR + (L - mid), 0])


    def test_rearrange_relationship(self):
        x = np.random.RandomState(3).randn(SR * 12, 1)
        a = int(round(40 * STEP)); L = int(round(48 * STEP)) - a
        mid = np.arange(int(0.01 * SR), L - int(0.01 * SR))
        for p, off in ((0.1, -4), (0.5, -8), (0.9, 4)):
            y = run_single("rearrange", x, p=p, safety_clip=False)
            assert np.allclose(y[a + mid, 0], x[a - BAR + int(round(off * STEP)) + mid, 0])


    def test_repeat_relationship_on_ramp(self):
        x = (np.arange(SR * 12) / (SR * 12.0))[:, None]
        y = run_single("repeat", x, p=0.1)           # 1/8 note = 2 steps
        a = int(round(40 * STEP)); S = int(round(2 * STEP))
        # inside the second slice (clear of the 2 ms restart fades) the output replays the segment start, x0.92
        k = np.arange(int(0.01 * SR), S - int(0.01 * SR))
        assert np.allclose(y[a + S + k, 0], x[a + k, 0] * 0.92, atol=1e-9)
        assert np.allclose(y[a + 2 * S + k, 0], x[a + k, 0] * 0.92 ** 2, atol=1e-9)
        # the first slice is the input itself (apart from the 3 ms fade-in)
        assert np.allclose(y[a + 300:a + S - 300, 0], x[a + 300:a + S - 300, 0])


    def test_tapestop_halftime_drop(self):
        x = (np.arange(SR * 12) / (SR * 12.0))[:, None]
        a = int(round(40 * STEP))
        y = run_single("halftime", x)
        t = np.arange(2000, 5000)
        assert np.allclose(y[a + t, 0], x[a, 0] + 0.5 * t / (SR * 12.0), atol=1e-9)
        y = run_single("tapestop", x)
        assert y[a + 20000, 0] < x[a + 20000, 0]
        y = run_single("drop", x, p=0.9)
        assert np.abs(y[a + 3000:a + 40000]).max() == 0.0


    def test_mix_zero_is_dry(self):
        x = tone(SR * 12)
        assert np.array_equal(run_single("reverse", x, mix=0.0), x)


    def test_no_clicks_on_sine(self):
        n = SR * 70
        t = np.arange(n) / SR
        x = (0.5 * np.sin(2 * np.pi * 100 * t))[:, None]
        base = np.abs(np.diff(x[:, 0])).max()
        for name in ("repeat", "roll", "reverse", "tapestop", "halftime", "drop", "filter", "gate", "rearrange", "echo"):
            y = T.render(x, SR, BPM, 0.0, keep_lows=False, level=3, seed=4, **only(name))
            jump = np.abs(np.diff(y[:, 0])).max()
            assert jump < 0.3 + base, (name, jump)       # no step discontinuities (a full-scale jump would be ~1)
            assert not np.array_equal(y, x), name


    def test_keep_lows_drop_mutes_only_highs(self):
        x = tone(SR * 12)
        y = run_single("drop", x, p=0.9, keep_lows=True)
        lo = T._lowpass_150(x, SR)
        a = int(round(40 * STEP)); b = int(round(48 * STEP))
        assert np.abs(y[a + 2000:b - 2000] - lo[a + 2000:b - 2000]).max() < 1e-9
        assert np.array_equal(y[:a], x[:a]) and np.array_equal(y[b:], x[b:])
        # lows + highs are an exact split: with the effect at mix 0 nothing changes
        assert np.array_equal(run_single("drop", x, p=0.9, keep_lows=True, mix=0.0), x)

    def test_new_effects_off_by_default_and_old_fills_unchanged(self):
        for e in ("tape", "pingpong", "dub", "spiral", "backspin", "scratch", "jet"):
            assert T.DEFAULT_WEIGHTS[T.IDS[e]] == 0
        assert T.pattern(1, 3, 16, 2) == T.pattern(1, 3, 16, 2, weights={k: v for k, v in T.DEFAULT_WEIGHTS.items() if v})

    def test_delays_ring_on_and_stay_bounded(self):
        x = np.zeros((SR * 12, 2)); x[:SR * 12] = tone(SR * 12)
        a, L = int(round(40 * STEP)), int(round(8 * STEP))
        for e in ("tape", "pingpong", "dub", "spiral"):
            for p in (0.1, 0.9):
                y = run_single(e, x, p=p)
                assert np.isfinite(y).all() and np.abs(y).max() < 3.0, e
                assert np.array_equal(y[:a], x[:a]), e                        # nothing before the window
                assert np.abs(y[a + L + 200:a + L + SR] - x[a + L + 200:a + L + SR]).max() > 1e-3, e   # the tail

    def test_pingpong_bounces_left_right(self):
        x = np.zeros((SR * 12, 2)); x[:, 0] = tone(SR * 12, 0)                # input on the left only
        y = run_single("pingpong", x)
        b = int(round(48 * STEP))
        assert np.abs(y[b:b + SR, 1]).max() > 1e-2                              # the right channel gets echoes

    def test_dj_moves_end_on_the_window(self):
        x = np.zeros((SR * 12, 2)); x[:] = tone(SR * 12)
        a, L = int(round(40 * STEP)), int(round(8 * STEP))
        for e in ("backspin", "scratch", "jet"):
            for p in (0.1, 0.9):
                y = run_single(e, x, p=p)
                assert np.isfinite(y).all(), e
                assert np.array_equal(y[:a], x[:a]) and np.array_equal(y[a + L:], x[a + L:]), e
                assert np.abs(y[a:a + L] - x[a:a + L]).max() > 1e-3, e
        y = run_single("backspin", x)                                           # fades to nothing before the downbeat
        assert np.abs(y[a + L - 300:a + L - 140]).max() < 0.05

    def test_v2_effects_off_by_default(self):
        for e in ("pitch_stutter", "gran_freeze", "comb_buzz", "reverb_wash", "reverse_delay", "riser_noise"):
            assert T.DEFAULT_WEIGHTS[T.IDS[e]] == 0

    def test_v2_glitch_and_transition_effects(self):
        x = tone(SR * 12)
        a, L = int(round(40 * STEP)), int(round(8 * STEP))
        for e in ("pitch_stutter", "gran_freeze", "comb_buzz", "riser_noise"):
            for p in (0.1, 0.9):
                y = run_single(e, x, p=p)
                assert np.isfinite(y).all() and np.abs(y).max() < 4.0, e
                assert np.array_equal(y[:a], x[:a]) and np.array_equal(y[a + L:], x[a + L:]), e
                assert np.abs(y[a:a + L] - x[a:a + L]).max() > 1e-3, e

    def test_v2_tail_effects_ring_on(self):
        x = tone(SR * 12)
        a, L = int(round(40 * STEP)), int(round(8 * STEP))
        for e in ("reverb_wash", "reverse_delay"):
            for p in (0.1, 0.9):
                y = run_single(e, x, p=p)
                assert np.isfinite(y).all() and np.abs(y).max() < 4.0, e
                assert np.array_equal(y[:a], x[:a]), e
                assert np.abs(y[a + L + 200:a + L + SR] - x[a + L + 200:a + L + SR]).max() > 1e-3, e

    def test_v2_banks_lock_exclude(self):
        # Lock forces a single effect
        segs = T.pattern(1, 0, 8, 3, chance=1.0, locked_effect="pitch_stutter")
        assert segs and all(s["name"] == "pitch_stutter" for s in segs)
        # Exclude removes an effect
        for seed in range(1, 15):
            segs = T.pattern(seed, 0, 8, 3, chance=1.0, excluded_effects=["repeat", "roll", "reverse"])
            assert all(s["name"] not in ("repeat", "roll", "reverse") for s in segs)
        # Bank weights zeroing delay removes all delay effects
        for seed in range(1, 15):
            segs = T.pattern(seed, 0, 8, 3, chance=1.0, bank_weights={"delay": 0.0, "dj": 0.0, "transition": 0.0})
            assert segs and all(s["effect"] in T.BANKS["glitch"] for s in segs)

    def test_v2_chain_delay_and_duck_downbeat(self):
        x = tone(SR * 12)
        a, L = int(round(40 * STEP)), int(round(8 * STEP))
        y_no_chain = run_single("pitch_stutter", x, p=0.1, chain_delay=False)
        y_chain = run_single("pitch_stutter", x, p=0.1, chain_delay=True, chain_delay_effect="tape", chain_delay_mix=0.6)
        assert np.array_equal(y_no_chain[a + L:], x[a + L:])
        assert np.abs(y_chain[a + L + 200:a + L + SR] - x[a + L + 200:a + L + SR]).max() > 1e-3
        # Downbeat ducking reduces tail right after a+L
        y_duck = run_single("tape", x, p=0.1, duck_downbeat=0.9)
        y_noduck = run_single("tape", x, p=0.1, duck_downbeat=0.0)
        duck_win = slice(a + L + int(0.005 * SR), a + L + int(0.06 * SR))
        assert np.abs(y_duck[duck_win] - x[duck_win]).mean() < 0.5 * np.abs(y_noduck[duck_win] - x[duck_win]).mean()

    def test_v2_intensity_and_keep_lows_hz(self):
        x = tone(SR * 12)
        p_lo = T._params(intensity=0.0)
        p_hi = T._params(intensity=1.0)
        assert p_lo["level"] == 1 and p_hi["level"] == 3
        assert p_lo["chance"] < p_hi["chance"] and p_lo["mix"] < p_hi["mix"]
        y150 = run_single("drop", x, p=0.9, keep_lows=True, keep_lows_hz=150.0)
        y400 = run_single("drop", x, p=0.9, keep_lows=True, keep_lows_hz=400.0)
        assert not np.array_equal(y150, y400)

    def test_reverse_delay_peak_bounded(self):
        """A7: reverse_delay (id 23) on a hot stem must not push output peak above dry peak."""
        n = int(SR * 4.0)
        t = np.arange(n) / SR
        s = 0.98 * np.sin(2 * np.pi * 440 * t)
        x = np.stack([s, s], axis=1)
        y = T.render(x, SR, BPM, cycle=4, where=8, seed=7, chance=1.0, locked_effect=23)
        assert np.isfinite(y).all()
        assert float(np.abs(y).max()) <= float(np.abs(x).max()) + 1e-6

    def test_safety_clip_all_effects_stay_under_ceiling(self):
        """Gentle output safety: every effect at intensity 1.0 on a hot signal peaks under -0.3 dBFS."""
        n = int(SR * 8.0)                                       # 4 bars at 120 BPM
        rng = np.random.default_rng(46)
        t = np.arange(n) / SR
        s = 0.5 * rng.standard_normal(n) + np.sin(2 * np.pi * 220 * t)
        s *= 10 ** (-0.13 / 20) / np.abs(s).max()               # peak -0.13 dBFS
        x = np.stack([s, s * 0.97], axis=1)
        dry_pk = float(np.abs(x).max())
        ceil = 10 ** (-0.3 / 20)
        for name in T.IDS:
            y = T.render(x, SR, BPM, 0.0, intensity=1.0, seed=7, locked_effect=name, chance=1.0, humanise_ms=0.0)
            assert np.isfinite(y).all(), name
            pk = float(np.abs(y).max())
            assert pk <= dry_pk * 10 ** (1 / 20), (name, pk)
            touched = y != x                                   # untouched song audio passes bit-identical
            if touched.any():
                assert float(np.abs(y[touched]).max()) <= ceil + 1e-9, name
            assert np.array_equal(y[~touched], x[~touched]), name

    def test_safety_clip_is_identity_below_the_knee(self):
        v = np.linspace(-T.SAFE_KNEE, T.SAFE_KNEE, 1001)
        assert np.array_equal(T._safety_clip(v), v)
        hot = np.array([0.8, 1.0, 4.0, -4.0])
        c = T._safety_clip(hot)
        assert np.all(np.abs(c) <= T.SAFE_CEIL) and np.all(np.diff(np.abs(c)) >= 0) and c[0] > T.SAFE_KNEE

    def test_h5_silence_tail_no_nans_or_denormals(self):
        """H5: 30 s of silence after a burst through the delay/reverb effects stays finite and decays."""
        n = SR * 31
        x = np.zeros((n, 2))
        x[:SR] = tone(SR)
        for e in ("echo", "tape", "pingpong", "dub", "spiral", "reverb_wash", "reverse_delay"):
            y = run_single(e, x, p=0.9, L_steps=8, first=0, chain_delay=True, chain_delay_mix=0.9)
            assert np.isfinite(y).all(), e
            tail = y[-SR:]
            assert tail.size and (np.abs(tail).max() == 0.0 or 20 * np.log10(np.sqrt((tail ** 2).mean())) < -90), e

    def test_presets_catalog_and_render(self):
        expected = (
            "subtle_groove", "club_build", "dub_throw", "glitch_hop", "trance_lift", "vinyl_dj", "wild_break",
            "classic_snare_roll", "reverse_suck_back", "tape_stop_drop", "echo_throw_randomizer",
            "ping_pong_scatter", "tape_echo_throws", "spiral_echo_riser", "gate_jet_turn", "four_bar_pocket_fill",
        )
        self.assertEqual(tuple(T.PRESETS.keys()), expected)
        x = tone(SR * 18)  # 9 bars at 120 BPM (covers both 4-bar and 8-bar cycles)
        for name, cfg in T.PRESETS.items():
            self.assertTrue(cfg.get("description"), name)
            self.assertIn(cfg["cycle"], (4, 8, 16))
            self.assertTrue(1 <= cfg["where"] <= 32)
            self.assertIn(cfg["level"], (1, 2, 3))
            self.assertTrue(0.0 < cfg["chance"] <= 1.0)
            self.assertTrue(0.0 < cfg["mix"] <= 1.0)
            self.assertTrue(any(v > 0 for v in cfg["weights"].values()), name)
            fills = T.plan(len(x), SR, BPM, 0.0, preset=name, seed=2)
            self.assertTrue(len(fills) >= 1, name)
            y = T.render(x, SR, BPM, 0.0, preset=name, seed=2, humanise_ms=0.0)
            self.assertEqual(y.shape, x.shape)
            self.assertTrue(np.isfinite(y).all(), name)

    def test_preset_unknown_and_overrides(self):
        with self.assertRaises(ValueError):
            T._params(preset="nonexistent_preset")
        p = T._params(preset="dub_throw", cycle=4, mix=0.5, weights={"repeat": 5})
        self.assertEqual(p["cycle"], 4)
        self.assertEqual(p["mix"], 0.5)
        self.assertEqual(p["weights"]["repeat"], 5)
        self.assertGreater(p["weights"]["dub"], 0)
        self.assertEqual(p["grow"], False)

    def test_cli_list_presets_and_preset_flag(self):
        import contextlib, io, sys, tempfile
        from pathlib import Path
        import soundfile as sf

        buf = io.StringIO()
        orig_argv = sys.argv
        try:
            sys.argv = ["hypnomix-turnaround", "fx", "--list-presets"]
            with contextlib.redirect_stdout(buf):
                rc = T.main()
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            for name in T.PRESETS:
                self.assertIn(name, out)

            with tempfile.TemporaryDirectory() as td:
                in_wav = Path(td) / "loop.wav"
                out_wav = Path(td) / "out.wav"
                sf.write(in_wav, tone(SR * 10), SR)
                sys.argv = ["hypnomix-turnaround", "fx", str(in_wav), "--bpm", "120",
                            "--preset", "club_build", "--out", str(out_wav)]
                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    rc2 = T.main()
                self.assertEqual(rc2, 0)
                self.assertTrue(out_wav.is_file())
        finally:
            sys.argv = orig_argv


if __name__ == "__main__":
    unittest.main()
