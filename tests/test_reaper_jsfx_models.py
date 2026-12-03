"""REAPER JSFX fixes (Entrancer ceiling and reverb gain, Turnaround presets and buffers, Main true peak and integrated
loudness): static checks on the JSFX text, plus small numeric models of the same arithmetic that read their constants
from the JSFX files, so a changed constant fails here. REAPER itself is not run."""
import math
import re
import unittest
from pathlib import Path

import numpy as np

JSFX = Path(__file__).resolve().parent.parent / "hypnomix" / "reaper" / "jsfx"


def _read(name):
    return (JSFX / name).read_text(encoding="utf-8")


def _code(src):
    return "\n".join(l.split("//", 1)[0] for l in src.splitlines())


def _num(src, name):
    m = re.search(r"^%s\s*=\s*([0-9.eE+-]+);" % re.escape(name), _code(src), re.M)
    assert m, name
    return float(m.group(1))


# ---------------------------------------------------------------------------------------------- Entrancer
def soft_ceiling(x, knee):
    """The JSFX soft_ceiling(), arithmetic for arithmetic."""
    span = 1.0 - knee
    ax = np.abs(x)
    over = np.maximum(ax - knee, 0.0)
    y = np.where(ax > knee, np.minimum(1.0, knee + span * over / (span + over)), ax)
    return np.where(x < 0, -y, y)


def reverb_peak_gain(size, sr=48000, normalise=True):
    """Largest gain, over frequency, of the JSFX reverb send (4 averaged combs, then the 4.5 kHz one-pole)."""
    r_scale = 0.7 + 0.6 * size
    g = 0.62 + 0.24 * size
    d = [max(32, min(16383, math.floor(t * sr * r_scale + 0.5))) for t in (0.0313, 0.0397, 0.0479, 0.0581)]
    f = np.linspace(1, sr / 2, 60000)
    z = np.exp(1j * 2 * np.pi * f / sr)
    h = sum(1 / (1 - g * z ** (-di)) for di in d) * 0.25
    a = 1 - math.exp(-2 * math.pi * 4500 / sr)
    h = h * a / (1 - (1 - a) / z)
    if normalise:
        h = h * (1 - g)
    return float(np.max(np.abs(h)))


class EntrancerFixes(unittest.TestCase):
    def setUp(self):
        self.src = _read("hypnomix_entrancer.jsfx")
        self.code = _code(self.src)

    def test_output_ceiling_present_and_last(self):
        self.assertIn("function soft_ceiling(x)", self.code)
        self.assertIn("spl0 = soft_ceiling(flush_denorm(", self.code)
        self.assertIn("spl1 = soft_ceiling(flush_denorm(", self.code)

    def test_ceiling_is_unity_below_minus_one_db_smooth_and_never_over_zero(self):
        knee = _num(self.src, "CEIL_KNEE")
        self.assertAlmostEqual(20 * math.log10(knee), -1.0, places=6)
        x = np.linspace(-1, 1, 20001) * 0.8912
        self.assertTrue(np.array_equal(soft_ceiling(x, knee), x))          # bit-exact below the knee
        big = np.concatenate([np.linspace(-50, 50, 100001), [1e9, -1e9, 1.0, 0.99999]])
        y = soft_ceiling(big, knee)
        self.assertLessEqual(float(np.max(np.abs(y))), 1.0)
        order = np.argsort(big)
        self.assertTrue(np.all(np.diff(y[order]) >= -1e-15))              # monotone
        e = 1e-7
        slope = (soft_ceiling(np.array([knee + e]), knee) - soft_ceiling(np.array([knee - e]), knee)) / (2 * e)
        self.assertAlmostEqual(float(slope[0]), 1.0, places=4)             # no kink at the join

    def test_reverb_send_is_normalised_and_peaks_under_unity(self):
        self.assertIn("rev_norm = 1.0 - r_fb;", self.code)
        self.assertIn("0.25 * rev_norm * (o0_l + o1_r + o2_l + o3_r)", self.code)
        self.assertIn("0.25 * rev_norm * (o0_r + o1_l + o2_r + o3_l)", self.code)
        for size in (0.1, 0.4, 0.7, 1.0):
            self.assertLessEqual(reverb_peak_gain(size), 1.0 + 1e-9, size)
        # the model sees the old problem: without the normalisation it was far over unity
        self.assertGreater(20 * math.log10(reverb_peak_gain(1.0, normalise=False)), 9.0)
        self.assertGreater(20 * math.log10(reverb_peak_gain(0.7, normalise=False)), 6.0)

    def test_header_no_longer_claims_to_match_the_python_reference(self):
        head = self.src.split("slider1:", 1)[0]
        self.assertNotIn("matching hypnomix/session/entrancer_fx.py", head)
        self.assertIn("not a port", head)

    def test_bar_length_reads_the_time_signature(self):
        self.assertIn("ts_num", self.code)
        self.assertIn("ts_denom", self.code)
        self.assertNotIn("(60.0 / bpm) * 4.0", self.code)


# ---------------------------------------------------------------------------------------------- Turnaround
class TurnaroundFixes(unittest.TestCase):
    def setUp(self):
        self.src = _read("hypnomix_turnaround.jsfx")
        self.code = _code(self.src)
        self.init = self.code.split("@init", 1)[1].split("@slider", 1)[0]
        self.slider = self.code.split("@slider", 1)[1].split("@block", 1)[0]

    def test_preset_not_reapplied_on_load(self):
        self.assertIn("last_preset = preset;", self.init)
        self.assertNotIn("last_preset = 0;", self.code)
        self.assertIn("preset != last_preset", self.slider)

    def test_preset_refreshes_the_sliders_with_the_right_mask(self):
        m = re.search(r"sliderchange\((\d+)\);", self.slider)
        self.assertIsNotNone(m)
        apply_src = self.code.split("function apply_preset(p)", 1)[1].split("function update_lp150", 1)[0]
        written = set()
        names = {}
        for n, name in re.findall(r"^slider(\d+):(\w+)=", self.src, re.M):
            names[name] = int(n)
        for name in re.findall(r"\b([a-z_0-9]+)\s*=\s*[0-9.]+;", apply_src):
            written.add(names[name])
        mask = sum(1 << (n - 1) for n in written)
        self.assertEqual(int(m.group(1)), mask)
        self.assertLess(self.slider.index("apply_preset(preset)"), self.slider.index("sliderchange("))

    def test_buffers_come_from_srate_and_a_stated_tempo_floor(self):
        self.assertEqual(_num(self.src, "TA_MIN_BPM"), 40)
        self.assertIn("buf_n = ceil(max(srate, 8000) * 8 * 60 / TA_MIN_BPM);", self.init)
        self.assertIn("ebuf_n = ceil(max(srate, 8000) * 1.6);", self.init)
        self.assertNotIn("524288", self.code)
        self.assertNotIn("131072", self.code)
        self.assertIn("clamp(dl, 0, buf_n - 4)", self.code)

    def test_buffers_hold_reverse_and_rearrange_at_the_floor_for_every_rate(self):
        floor = _num(self.src, "TA_MIN_BPM")
        for sr in (44100, 48000, 96000, 192000):
            buf_n = math.ceil(max(sr, 8000) * 8 * 60 / floor)
            spb = sr * 60 / floor
            need = 4 * spb + 8 * spb / 4          # one 4/4 bar back plus the longest segment (reverse / rearrange -8)
            self.assertGreater(buf_n - 4, need, sr)
            ebuf_n = math.ceil(max(sr, 8000) * 1.6)
            self.assertGreater(ebuf_n - 2, 3 * spb / 4, sr)      # the 3/16 echo
        # memory: the default JSFX limit is 8M slots
        sr = 192000
        total = 2 * math.ceil(sr * 8 * 60 / floor) + 2 * math.ceil(sr * 1.6) + 1000
        self.assertLess(total, 8 * 1024 * 1024)

    def test_bar_length_reads_the_time_signature(self):
        self.assertIn("ts_num", self.code)
        self.assertIn("ts_denom", self.code)
        self.assertIn("bar = stp * steps_bar;", self.code)
        self.assertIn("cyc = max(1, floor(phrase)) * steps_bar;", self.code)
        self.assertNotIn("* 16;\nrel", self.code)


# ---------------------------------------------------------------------------------------------- Main / meter
def tp_taps():
    """The 48 taps built in the meter include's @init, then each branch scaled to unity gain at DC."""
    n = np.arange(48)
    x = (n - 24) / 4
    with np.errstate(divide="ignore", invalid="ignore"):
        sinc = np.where(x == 0, 1.0, np.sin(np.pi * x) / (np.pi * x))
    w = 0.42 - 0.5 * np.cos(2 * np.pi * n / 48) + 0.08 * np.cos(4 * np.pi * n / 48)
    h = sinc * w
    for p in range(4):
        h[p::4] /= h[p::4].sum()
    return h


def true_peak_model(x):
    """Sample peak and the 3 in-between phases, as the JSFX computes them (history newest first)."""
    h = tp_taps()
    best = float(np.max(np.abs(x)))
    for p in (1, 2, 3):
        taps = h[p::4]                                  # taps[k] multiplies the sample k places back
        y = np.convolve(x, taps)[: len(x)]
        best = max(best, float(np.max(np.abs(y[12:]))))
    return best


def kweight(x, sr):
    from scipy.signal import lfilter
    k = math.tan(math.pi * 1681.974450955533 / sr); q = 0.7071752369554196
    vh = 10 ** (3.999843853973347 / 20); vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    b = [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]
    a = [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
    y = lfilter(b, a, x, axis=0)
    k = math.tan(math.pi * 38.13547087602444 / sr); q = 0.5003270373238773
    a0 = 1 + k / q + k * k
    return lfilter([1, -2, 1], [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0], y, axis=0)


def integrated_model(y, sr, src):
    """The meter include's integrated loudness: 100 ms blocks, 400 ms windows, a 0.1 LU histogram, both gates."""
    nbins = int(_num_bins(src))
    blk = int(round(0.1 * sr))
    kw = kweight(y, sr)
    nb = len(y) // blk
    ms = np.array([(kw[i * blk:(i + 1) * blk] ** 2).mean(axis=0).sum() for i in range(nb)])
    cnt = np.zeros(nbins); pw = np.zeros(nbins)
    for j in range(3, nb):
        z = ms[j - 3:j + 1].mean()
        lv = -0.691 + 10 * math.log10(z + 1e-18)
        if lv > -70:
            b = min(nbins - 1, math.floor((lv + 70) * 10))
            cnt[b] += 1; pw[b] += z
    if cnt.sum() == 0:
        return -150.0
    gate = -0.691 + 10 * math.log10(pw.sum() / cnt.sum()) - 10
    first = max(0, math.floor((gate + 70) * 10 - 0.5) + 1)
    c, p = cnt[first:].sum(), pw[first:].sum()
    return -0.691 + 10 * math.log10(p / c) if c > 0 else -150.0


def _num_bins(src):
    m = re.search(r"loop\((\d+), c \+= d_hc\[i\]", src)
    assert m
    return m.group(1)


class MainMeterFixes(unittest.TestCase):
    def setUp(self):
        self.meter = _read("hypnomix_meter.jsfx-inc")
        self.main = _read("hypnomix_main.jsfx")
        self.probe = _read("hypnomix_probe.jsfx")

    def test_fir_reads_the_known_intersample_overshoot(self):
        n = np.arange(4800)
        x = np.sin(np.pi / 2 * n + np.pi / 4)               # fs/4 at 45 degrees: every sample is +-0.7071
        self.assertAlmostEqual(float(np.max(np.abs(x))), math.sqrt(0.5), places=6)
        over = 20 * math.log10(true_peak_model(x) / float(np.max(np.abs(x))))
        self.assertAlmostEqual(over, 3.01, delta=0.1)
        # never under the sample peak, and close to the offline 4x resampler on a noisy tone
        rng = np.random.default_rng(3)
        t = np.arange(9600)
        fade = np.minimum(1, np.minimum(t, len(t) - 1 - t) / 2000)           # no start-up edge for the reference to ring on
        y = (0.4 * np.sin(2 * np.pi * 0.23 * t + 1.1) + 0.2 * np.sin(2 * np.pi * 0.31 * t) + 0.01 * rng.standard_normal(len(t))) * fade
        from hypnomix.core import dsp
        ref = dsp.true_peak(y[:, None], 48000)
        got = 20 * math.log10(true_peak_model(y))
        self.assertGreaterEqual(got, 20 * math.log10(float(np.max(np.abs(y)))) - 1e-9)
        self.assertAlmostEqual(got, ref, delta=0.15)

    def test_fir_branches_are_unity_at_dc(self):
        h = tp_taps()
        for p in range(4):
            self.assertAlmostEqual(float(h[p::4].sum()), 1.0, places=12)
        self.assertAlmostEqual(float(h[24]), 1.0, places=9)       # phase 0 is the sample itself

    def test_meter_code_matches_the_model(self):
        code = _code(self.meter)
        self.assertIn("(0.42 - 0.5 * cos(2 * $pi * tp_t / 48) + 0.08 * cos(4 * $pi * tp_t / 48))", code)
        self.assertIn("tp_x = (tp_t - 24) / 4;", code)
        self.assertIn("loop(12, acc += tp_h[ph + 4 * tk] * buf[i + tk]", code)

    def test_integrated_gating_matches_the_offline_meter(self):
        from hypnomix.core import dsp
        sr = 48000
        rng = np.random.default_rng(7)
        parts = []
        for secs, db in ((6, -18), (5, -28), (4, -80), (5, -22), (4, -50)):     # loud, quiet, near-silent, loud, below the relative gate
            seg = rng.standard_normal((int(secs * sr), 2)) * (10 ** (db / 20))
            parts.append(seg)
        y = np.concatenate(parts)
        ref = dsp.lufs(y, sr)
        got = integrated_model(y, sr, self.meter)
        self.assertAlmostEqual(got, ref, delta=0.2)
        # the relative gate matters here: an ungated mean over every block above -70 would differ clearly
        self.assertGreater(abs(got - self._abs_only(y, sr)), 0.3)

    def _abs_only(self, y, sr):
        kw = kweight(y, sr)
        blk = int(0.1 * sr)
        ms = np.array([(kw[i * blk:(i + 1) * blk] ** 2).mean(axis=0).sum() for i in range(len(y) // blk)])
        z = np.array([ms[j - 3:j + 1].mean() for j in range(3, len(ms))])
        z = z[-0.691 + 10 * np.log10(z + 1e-18) > -70]
        return -0.691 + 10 * math.log10(z.mean())

    def test_gate_constants_and_reset(self):
        code = _code(self.meter)
        self.assertIn("- 10;", code)                                  # the relative gate, 10 LU
        self.assertIn("lv > -70", code)                                # the absolute gate
        self.assertIn("d_since >= 4", code)                           # a full 400 ms window
        self.assertIn("(play_state & 1) && d_prevps == 0 ? d_reset_req = 1;", code)
        self.assertIn("d_reset_req ? d_int_reset();", code)
        self.assertIn("d_reset_req = 1;", _code(self.main))           # the button

    def test_main_labels_are_honest(self):
        main = _code(self.main)
        self.assertIn('"true peak %.1f"', main)
        self.assertIn("ui_bar(22, ly + 118, 200, 6, d_tp0", main)
        self.assertIn("target %.1f (integrated)", main)
        self.assertIn("d_int > target + 1", main)
        self.assertNotIn('"peak %.1f"', main)
        self.assertIn("integrated", main)
        # the probe still shows sample peaks and says dBFS
        self.assertIn("PEAK  L / R  (dBFS)", self.probe)
        self.assertIn("tp_on = target != 0", _code(self.meter))

    def test_bridge_values_stay_sample_peaks(self):
        self.assertIn("gmem[o + 2] = pk0; gmem[o + 3] = pk1;", self.meter)


if __name__ == "__main__":
    unittest.main()
