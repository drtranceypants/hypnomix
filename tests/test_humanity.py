"""The humanity budget (hypnomix humanity): an over-flattened vibrato fails, a gentle centre shift passes, a quantised drum
loop fails timing, a nudged single hit passes; and the fix gate's shrink-then-leave-out rule."""
import unittest

import numpy as np

from hypnomix.ears import humanity as H

SR = 44100


def voice(cents_shift=0.0, vib_depth=40.0, seed=1):
    """Four 1.2 s notes (A3 C4 E4 D4) with a 5.5 Hz vibrato (peak to peak `vib_depth` cents) and a little jitter."""
    rng = np.random.default_rng(seed)
    out = []
    for m in (57, 60, 64, 62):
        t = np.arange(int(1.2 * SR)) / SR
        jit = np.convolve(rng.standard_normal(len(t)), np.ones(300) / 300, "same") * 4.0   # cents, fast wobble
        c = cents_shift + (vib_depth / 2) * np.sin(2 * np.pi * 5.5 * t + 0.5) + jit
        f = 440 * 2 ** ((m - 69 + c / 100) / 12)
        ph = 2 * np.pi * np.cumsum(f) / SR
        env = np.minimum(1, np.minimum(t / 0.03, (t[-1] - t) / 0.03 + 0.0))
        out.append(0.25 * env * sum(h * np.sin((i + 1) * ph) for i, h in enumerate((1.0, 0.5, 0.25))))
        out.append(np.zeros(int(0.15 * SR)))
    return np.concatenate(out).astype(np.float32)


def drums(jitter_ms, seed=3, bars=8, bpm=120.0, nudge=None):
    """Hi-hat-like clicks on every 16th (louder on beats), each `jitter_ms` (std) off the grid."""
    rng = np.random.default_rng(seed)
    step = 15.0 / bpm
    n = bars * 16
    y = np.zeros(int((n * step + 1) * SR), np.float32)
    k = np.arange(int(0.02 * SR))
    burst = (np.random.default_rng(9).standard_normal(len(k)) * np.exp(-k / (0.004 * SR))).astype(np.float32)
    dev = rng.normal(0, jitter_ms / 1000, n) if jitter_ms else np.zeros(n)
    dev = np.clip(dev, -0.04, 0.04)
    if nudge is not None:
        dev = nudge(dev)
    for i in range(n):
        s = int((0.5 + i * step + dev[i]) * SR)
        y[s:s + len(k)] += burst * (0.8 if i % 4 == 0 else 0.5)
    return y


class Vocal(unittest.TestCase):
    def test_over_flattened_vibrato_fails(self):
        r = H.check(voice(), voice(vib_depth=6.0), SR, "vocal")
        self.assertFalse(r["ok"])
        self.assertFalse(next(i for i in r["items"] if i["name"] == "vibrato")["ok"])
        self.assertIn("FAIL", H.text(r))

    def test_gentle_centre_shift_passes(self):
        r = H.check(voice(), voice(cents_shift=-18.0), SR, "vocal")
        self.assertTrue(r["ok"], H.text(r))
        self.assertIn("PASS", H.text(r))


class Instrument(unittest.TestCase):
    def test_quantised_loop_fails_timing(self):
        r = H.check(drums(14), drums(0), SR, "instrument", bpm=120)
        self.assertFalse(r["ok"], H.text(r))

    def test_one_nudged_hit_passes(self):
        def nudge(d):
            d = d.copy()
            d[37] *= 0.5
            return d
        r = H.check(drums(14), drums(14, nudge=nudge), SR, "instrument", bpm=120)
        self.assertTrue(r["ok"], H.text(r))


class Mix(unittest.TestCase):
    def test_crest_change_fails_unless_radio_polish(self):
        rng = np.random.default_rng(2)
        x = (rng.standard_normal(SR * 30) * 0.1).astype(np.float32)
        x[::4000] *= 6                                        # peaks
        y = np.clip(x * 3, -0.35, 0.35)                       # squashed
        self.assertFalse(H.check(x, y, SR, "mix")["ok"])
        self.assertTrue(H.check(x, y, SR, "mix", radio=True)["ok"])
        self.assertTrue(H.check(x, x * 0.9, SR, "mix")["ok"])


class Gate(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        import soundfile as sf
        self.td = tempfile.TemporaryDirectory()
        self.d = Path(self.td.name)
        self.take, self.dest = self.d / "take.wav", self.d / "take (tuned).wav"
        sf.write(self.take, voice(), SR)
        self.sf = sf

    def tearDown(self):
        self.td.cleanup()

    def test_shrinks_once_then_keeps(self):
        from hypnomix.workflow import humanity_gate as HG
        self.sf.write(self.dest, voice(vib_depth=6.0), SR)
        calls = []
        def again(pct):
            calls.append(pct)
            self.sf.write(self.dest, voice(cents_shift=-10.0), SR)
            return True
        keep, lines = HG.gate(self.take, self.dest, 100, again, on=True)
        self.assertTrue(keep)
        self.assertEqual(calls, [50])
        self.assertTrue(self.dest.exists())

    def test_still_failing_is_left_as_performed(self):
        from hypnomix.workflow import humanity_gate as HG
        HG.LEFT_OUT[:] = []
        self.sf.write(self.dest, voice(vib_depth=6.0), SR)
        keep, lines = HG.gate(self.take, self.dest, 80, lambda pct: self.sf.write(self.dest, voice(vib_depth=8.0), SR) or True,
                              on=True, track="Lead")
        self.assertFalse(keep)
        self.assertFalse(self.dest.exists())
        self.assertEqual(HG.LEFT_OUT, [("Lead", "take.wav")])
        self.assertIn("cost too much feel", lines[-1])

    def test_off_never_measures(self):
        from hypnomix.workflow import humanity_gate as HG
        self.sf.write(self.dest, voice(vib_depth=6.0), SR)
        self.assertEqual(HG.gate(self.take, self.dest, 100, lambda p: self.fail("re-run"), on=False), (True, []))
        HG.FORCE_OFF = True
        try:
            self.assertFalse(HG.enabled())
        finally:
            HG.FORCE_OFF = False


if __name__ == "__main__":
    unittest.main()
