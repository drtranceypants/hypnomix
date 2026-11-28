"""Stack timing engine (studio/stacktime.py) on synthetic stacks with known timing: syllable onsets, matching that
survives a missed onset and a part that drops out, spread reduction, late cut-offs, a smooth warp, no clicks,
no pitch wobble, and the take itself wherever nothing moves."""
import unittest
import numpy as np
from hypnomix.studio import stacktime as ST

SR = 22050
VOWELS = [(700, 1200), (300, 2300), (500, 900), (400, 2000), (600, 1700)]      # formant pairs: a i o e ae


def voice(f0, times, n_s, cons=True, seed=0, dur=None, ends=None, vowels=None):
    """A sung line: one harmonic note per time (its own vowel colour, 20 ms attack), a short noise consonant before
    each, a gap after. `ends` overrides where notes stop."""
    rng = np.random.default_rng(seed)
    y = np.zeros(int(n_s * SR))
    t = np.arange(len(y)) / SR
    ph = 2 * np.pi * np.cumsum(f0 * (1 + 0.004 * np.sin(2 * np.pi * 5.5 * t))) / SR
    for k, t0 in enumerate(times):
        nxt = times[k + 1] if k + 1 < len(times) else n_s - 0.2
        t1 = ends[k] if ends else (t0 + dur if dur else nxt - 0.09)
        i0, i1 = int(t0 * SR), int(t1 * SR)
        env = np.zeros(len(y))
        a, r = int(0.02 * SR), int(0.04 * SR)
        env[i0:i0 + a] = np.linspace(0, 1, a)
        env[i0 + a:i1] = 1.0
        env[i1:i1 + r] = np.linspace(1, 0, r)
        f1, f2 = (vowels or VOWELS)[k % 5]
        s = np.zeros(len(y))
        for h in range(1, 20):
            f = f0 * h
            if f > 5000:
                break
            g = 1.0 / (1 + ((f - f1) / 150) ** 2) + 0.7 / (1 + ((f - f2) / 200) ** 2) + 0.03
            s += g * np.sin(h * ph)
        y += 0.2 * env * s
        if cons:
            c0 = i0 - int(0.035 * SR)
            nz = np.diff(rng.standard_normal(int(0.03 * SR) + 1)) * 0.05
            y[c0:c0 + len(nz)] += nz * np.hanning(len(nz))
    return (y + 1e-5 * rng.standard_normal(len(y)))[:, None]


def stack(offsets, base=None, n_s=8.0, f0s=(196.0, 247.0, 294.0, 392.0), **kw):
    """offsets[p][k] = seconds part p sings syllable k late. -> {name: samples}, base times."""
    base = np.arange(0.6, n_s - 0.8, 0.45) if base is None else np.asarray(base)
    out = {}
    for p, f0 in enumerate(f0s[:len(offsets)]):
        out[f"p{p}"] = voice(f0, list(base + np.asarray(offsets[p])), n_s, seed=p, **kw)
    return out, base


def true_spread(audio, base, n_parts):
    """Mean |onset - syllable median| (ms) from re-detected onsets nearest each true syllable."""
    T = []
    for p in audio:
        on = np.array([t for t, _ in ST.find_onsets(ST.cues(audio[p], SR))])
        T.append([on[np.argmin(np.abs(on - b))] if len(on) and np.min(np.abs(on - b)) < 0.2 else np.nan for b in base])
    T = np.array(T)
    return float(np.nanmean(np.abs(T - np.nanmedian(T, axis=0))) * 1000), T


def offs(n_parts, n_syl, scale, seed=3):
    rng = np.random.default_rng(seed)
    o = rng.uniform(-scale, scale, (n_parts, n_syl))
    return o - np.median(o, axis=0)


class Detect(unittest.TestCase):
    def test_every_syllable_onset_is_found_within_a_few_ms(self):
        base = np.arange(0.6, 7.0, 0.45)
        y = voice(220.0, list(base), 8.0)
        on = np.array([t for t, _ in ST.find_onsets(ST.cues(y, SR))])
        self.assertEqual(len(on), len(base))
        d = on - base
        self.assertLess(np.ptp(d), 0.008)                    # the same point of every attack
        self.assertLess(abs(np.median(d)), 0.03)

    def test_cut_offs_are_found(self):
        y = voice(220.0, [1.0, 3.0], 5.0, ends=[2.0, 4.2])
        rel = [t for t, _ in ST.find_releases(ST.cues(y, SR))]
        self.assertEqual(len(rel), 2)
        self.assertAlmostEqual(rel[0], 2.0, delta=0.05)
        self.assertAlmostEqual(rel[1], 4.2, delta=0.05)


class Match(unittest.TestCase):
    def test_known_offsets_are_measured(self):
        o = offs(4, 15, 0.05)
        audio, base = stack(o)
        an = ST.analyse(audio, SR)
        self.assertEqual(len(an["events"]), len(base))
        plans, info = ST.plan_stack(an, 1.0, 1.0, keep_s=0.0)
        rows = [r for r in info["rows"] if r["kind"] == "on"]
        self.assertEqual(len(rows), 4 * len(base))
        for r in rows:                                        # every part's distance from the others, per syllable
            k = int(np.argmin(np.abs(base - r["centre"])))
            mean = np.mean([q["err"] for q in rows if q["centre"] == r["centre"]])
            self.assertAlmostEqual(r["err"] - mean, o[int(r["part"][1])][k] - o[:, k].mean(), delta=0.006)
            lo, hi = np.sort(o[:, k])[[1, 2]]                 # the centre: between the two middle parts
            self.assertTrue(lo - 0.006 <= o[int(r["part"][1])][k] - r["err"] <= hi + 0.006)

    def test_a_missed_onset_does_not_shift_the_rest(self):
        o = offs(4, 15, 0.04)
        audio, base = stack(o)
        keep = [k for k in range(len(base)) if k != 6]       # part 2 does not sing syllable 6 at all
        audio["p2"] = voice(294.0, list(base[keep] + o[2][keep]), 8.0, seed=2, vowels=[VOWELS[k % 5] for k in keep], dur=0.36)
        an = ST.analyse(audio, SR)
        _, info = ST.plan_stack(an, 1.0, 1.0, keep_s=0.0)
        mine = [r for r in info["rows"] if r["part"] == "p2" and r["kind"] == "on"]
        self.assertEqual(len(mine), len(base) - 1)
        for r in mine:
            k = int(np.argmin(np.abs(base - r["centre"])))
            self.assertNotEqual(k, 6)
            lo, hi = np.sort(o[:, k])[[1, 2]]
            self.assertTrue(lo - 0.008 <= o[2][k] - r["err"] <= hi + 0.008, (k, r["err"]))

    def test_a_part_that_drops_out_is_left_exactly_as_it_was_there(self):
        o = offs(4, 15, 0.05)
        audio, base = stack(o)
        half = int(4.0 * SR)
        audio["p3"] = audio["p3"].copy()
        audio["p3"][half:] = 0.0
        out, plans, info = ST.fix(audio, SR, 1.0, 1.0, keep_s=0.005, cap_s=0.15)
        self.assertTrue(np.array_equal(out["p3"][half + SR // 2:], audio["p3"][half + SR // 2:]))
        self.assertFalse(any(r["part"] == "p3" and r["t"] > 4.2 for r in info["rows"]))
        self.assertLess(true_spread({p: out[p] for p in ("p0", "p1", "p2")}, base[base > 4.3], 3)[0], 8.0)


class Fix(unittest.TestCase):
    def setUp(self):
        self.o = offs(4, 15, 0.05)
        self.audio, self.base = stack(self.o)
        self.before = true_spread(self.audio, self.base, 4)[0]

    def test_full_strength_is_tight_and_gentle_is_gentler(self):
        an = ST.analyse(self.audio, SR)
        full, pf, _ = ST.fix(self.audio, SR, 1.0, 1.0, keep_s=0.005, cap_s=0.15, max_stretch=0.35, analysis=an)
        half, ph, _ = ST.fix(self.audio, SR, 0.5, 0.5, keep_s=0.008, cap_s=0.06, analysis=an)
        a_full, a_half = true_spread(full, self.base, 4)[0], true_spread(half, self.base, 4)[0]
        self.assertGreater(self.before, 15.0)
        self.assertLess(a_full, 0.35 * self.before)          # clearly tighter
        self.assertGreater(a_full, 1.0)                      # but not machine-tight: the kept spread stays
        self.assertLess(a_half, 0.8 * self.before)
        self.assertGreater(a_half, a_full + 2.0)
        for p in self.audio:
            self.assertLessEqual(np.abs(ph[p]).max() * ST.FR_S, 0.06 + 1e-9)       # the cap holds

    def test_the_warp_is_smooth_and_attacks_are_not_stretched(self):
        an = ST.analyse(self.audio, SR)
        plans, info = ST.plan_stack(an, 1.0, 1.0, keep_s=0.005, cap_s=0.15, max_stretch=0.35)
        for p, o in plans.items():
            sp = ST.speed_report(an["cues"][p], o)
            self.assertLessEqual(sp["max_stretch"], 0.35 + 0.03)
            self.assertLessEqual(sp["max_jerk"], 0.15)        # no step in speed from one 10 ms frame to the next
            for r in info["rows"]:
                if r["part"] == p and r["kind"] == "on" and not r.get("skipped"):
                    src = (np.arange(len(o)) + o) * ST.FR_S    # the source time each output frame plays
                    i = int(np.argmin(np.abs(src - r["t"])))
                    self.assertLess(np.abs(np.diff(o[i - 1:i + 3])).max(), 0.02)    # flat across the attack

    def test_no_clicks_and_no_new_discontinuity(self):
        out, plans, _ = ST.fix(self.audio, SR, 1.0, 1.0, keep_s=0.005, cap_s=0.15, max_stretch=0.35)
        for p in self.audio:
            self.assertEqual(ST.click_score(self.audio[p], out[p], SR, plans[p]), 0)
            self.assertLessEqual(np.abs(np.diff(out[p][:, 0])).max(), 1.3 * np.abs(np.diff(self.audio[p][:, 0])).max())
            self.assertEqual(len(out[p]), len(self.audio[p]))

    def test_attacks_are_not_doubled(self):
        out, _, _ = ST.fix(self.audio, SR, 1.0, 1.0, keep_s=0.005, cap_s=0.15, max_stretch=0.35)
        for p in self.audio:
            self.assertEqual(len(ST.find_onsets(ST.cues(out[p], SR))), len(ST.find_onsets(ST.cues(self.audio[p], SR))))

    def test_a_stack_already_within_tolerance_is_not_touched(self):
        audio, _ = stack(offs(4, 15, 0.004))
        out, plans, _ = ST.fix(audio, SR, 1.0, 1.0, keep_s=0.008)
        for p in audio:
            self.assertIs(out[p], audio[p])                   # the very same samples
            self.assertEqual(float(np.abs(plans[p]).max()), 0.0)

    def test_only_the_late_part_moves_and_the_rest_stay_bit_identical(self):
        o = np.zeros((4, 15))
        o[1, 4:8] = 0.07                                      # one part late on four syllables
        audio, base = stack(o)
        out, plans, _ = ST.fix(audio, SR, 1.0, 1.0, keep_s=0.008, cap_s=0.15)
        for p in ("p0", "p2", "p3"):
            self.assertIs(out[p], audio[p])
        a, b = int(4.6 * SR), int(7.0 * SR)                   # p1: untouched well away from the late syllables
        self.assertTrue(np.array_equal(out["p1"][b:], audio["p1"][b:]))
        self.assertTrue(np.array_equal(out["p1"][:int(1.5 * SR)], audio["p1"][:int(1.5 * SR)]))
        self.assertLess(true_spread(out, base, 4)[0], 6.0)

    def test_an_unsure_onset_moves_less(self):
        self.assertEqual(ST.soft_move(0.004, 0.008, 1.0, 1.0, 0.03), 0.0)
        self.assertAlmostEqual(ST.soft_move(0.05, 0.008, 1.0, 1.0, 0.03), 0.042)
        self.assertAlmostEqual(ST.soft_move(-0.05, 0.008, 0.1, 0.8, 0.03), -0.042 * 0.8)
        xs = np.linspace(0, 0.08, 400)                        # continuous: no word jumps while its neighbour stays
        ys = np.array([ST.soft_move(x, 0.008, 0.1, 0.8, 0.03) for x in xs])
        self.assertLess(np.abs(np.diff(ys)).max(), 0.0005)
        self.assertTrue(np.all(np.diff(ys) >= -1e-12))


class Ends(unittest.TestCase):
    def test_a_late_cut_off_is_pulled_in(self):
        base = [1.0, 3.2, 5.4]
        ends = [2.4, 4.6, 6.8]
        audio = {f"p{p}": voice(f0, base, 8.0, seed=p, ends=[e + (0.16 if p == 2 else 0.0) for e in ends])
                 for p, f0 in enumerate((196.0, 247.0, 294.0, 392.0))}
        an = ST.analyse(audio, SR)
        self.assertEqual(len(an["release_events"]), 3)
        out, plans, info = ST.fix(audio, SR, 1.0, 1.0, keep_s=0.005, cap_s=0.15, max_stretch=0.35, analysis=an)
        late = [r for r in info["rows"] if r["kind"] == "off" and r["part"] == "p2"]
        self.assertEqual(len(late), 3)
        for r in late:
            self.assertGreater(r["err"], 0.12)
        rel = [t for t, _ in ST.find_releases(ST.cues(out["p2"], SR))]
        for e, r in zip(ends, rel):
            self.assertLess(r - e, 0.07)                      # was 160 ms late
        for p in ("p0", "p1", "p3"):
            self.assertIs(out[p], audio[p])
        off, _, _ = ST.fix(audio, SR, 1.0, 1.0, keep_s=0.005, cap_s=0.15, ends=False, analysis=an)
        self.assertIs(off["p2"], audio["p2"])                 # --no-ends: the cut-offs stay


class Warp(unittest.TestCase):
    def tone(self, f0=180.0, n_s=3.0):
        t = np.arange(int(n_s * SR)) / SR
        y = sum(np.sin(2 * np.pi * f0 * h * t) / h for h in range(1, 9)) * 0.1
        return y[:, None]

    def plan(self, n_s=3.0):
        kn = [[0.5, 0.0, False], [1.0, 0.0, False], [1.6, 0.11, False], [2.5, 0.11, False]]
        return ST.curve(ST.limit_steps(kn, 0.35), int(n_s / ST.FR_S) + 1)

    def test_pitch_does_not_wobble(self):
        y = self.tone()
        out = ST.warp(y, SR, self.plan())[:, 0]
        w = int(0.1 * SR)
        f = []
        for i in range(int(0.3 * SR), len(out) - w - int(0.3 * SR), w // 2):
            seg = out[i:i + w] * np.hanning(w)
            S = np.abs(np.fft.rfft(seg, 8 * w))
            k = int(np.argmax(S[:int(400 * 8 * w / SR)]))
            a, b, c = np.log(S[k - 1:k + 2] + 1e-12)
            f.append((k + 0.5 * (a - c) / (a - 2 * b + c)) * SR / (8 * w))
        cents = 1200 * np.log2(np.array(f) / 180.0)
        self.assertLess(np.abs(cents).max(), 4.0)

    def test_level_stays_even_through_the_stretch(self):
        y = self.tone()
        out = ST.warp(y, SR, self.plan())[:, 0]
        k = int(0.02 * SR)
        m = (len(out) - 2 * k) // k
        rms = np.sqrt((out[k:k + m * k] ** 2).reshape(m, k).mean(axis=1))[5:-5]
        self.assertLess(20 * np.log10(rms.max() / rms.min()), 1.0)

    def test_a_constant_shift_is_a_plain_copy(self):
        y = voice(220.0, [0.5, 1.2, 1.9], 3.0)
        o = np.full(int(3.0 / ST.FR_S) + 1, 4.0)              # everything 40 ms earlier
        out = ST.warp(y, SR, o)
        d = int(0.04 * SR)
        self.assertLess(np.abs(out[SR // 2:2 * SR] - y[SR // 2 + d:2 * SR + d]).max(), 1e-9)

    def test_zero_plan_keeps_the_take_sample_for_sample(self):
        y = np.random.default_rng(2).standard_normal((SR, 1))
        w, same = ST.warp(y, SR, np.full(int(1 / ST.FR_S) + 1, 0.03), detail=True)    # 0.3 ms: no move at all
        self.assertTrue(same.all())
        out, frac = ST.keep_still(y, w, same)
        self.assertEqual(frac, 0.0)
        self.assertTrue(np.array_equal(out, y))

    def test_limit_steps_only_ever_shrinks_moves(self):
        kn = [[0.0, 0.0, False], [0.1, 0.08, False], [0.2, -0.05, False], [0.6, 0.02, True], [0.9, 0.3, False]]
        before = [k[1] for k in kn]
        ST.limit_steps(kn, 0.25)
        g = 0.25 / 1.5
        for b, k in zip(before, kn):
            self.assertLessEqual(abs(k[1]), abs(b) + 1e-9)
        for a, b in zip(kn, kn[1:]):
            if not a[2]:
                self.assertLessEqual(abs(b[1] - a[1]), (b[0] - a[0]) * g / (1 - g) + 1e-6)


if __name__ == "__main__":
    unittest.main()
