"""Remix Mode level guards: combined peak ceiling, blend slider, flip stems, labels that match behaviour."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_render as DREN
from hypnomix.app import daw_sample_flip as DSF

SR = 24000


def _stereo(sig):
    return np.stack([sig, sig], axis=1)


def _host(peak, dur=3.0):
    t = np.arange(int(SR * dur)) / SR
    return _stereo(peak * np.sin(2 * np.pi * 600.0 * t))


def _stems(dur=3.0):
    t = np.arange(int(SR * dur)) / SR
    dense = 0.4 * (np.sin(2 * np.pi * 300.0 * t) + np.sin(2 * np.pi * 1200.0 * t))
    return {"drums": _stereo(dense), "pad": _stereo(dense)}


def _blend(host, pct=100.0):
    res = DREN.auto_blend_stems(_stems(), host_audio=host, host_lufs=-14.0, sr=SR, remix_blend_pct=pct)
    summed = sum(v["audio"] for v in res.values())
    return res, summed


def _db(x):
    return 20.0 * math.log10(max(1e-12, x))


class TestCombinedPeakGuard(unittest.TestCase):
    def test_guard_is_continuous_and_floored(self):
        res_a, _ = _blend(_host(0.885))
        res_b, _ = _blend(_host(0.90))
        sa = res_a["drums"]["headroom_scale"]
        sb = res_b["drums"]["headroom_scale"]
        self.assertGreaterEqual(sa, DREN._db_to_lin(-6.0) - 1e-3)
        self.assertGreaterEqual(sb, DREN._db_to_lin(-6.0) - 1e-3)
        self.assertLess(abs(_db(sa) - _db(sb)), 3.0)

    def test_ceiling_met_or_reported(self):
        for pk in (0.885, 0.90, 0.5):
            host = _host(pk)
            res, summed = _blend(host)
            comb = _db(float(np.max(np.abs(host + summed))))
            unmet = any(v.get("ceiling_unmet") for v in res.values())
            self.assertTrue(comb <= -1.0 + 0.05 or unmet, (pk, comb))
            if unmet:
                self.assertTrue(all(v.get("ceiling_message") for v in res.values()))

    def test_host_never_modified(self):
        host = _host(0.90)
        before = host.copy()
        _blend(host)
        self.assertTrue(np.array_equal(host, before))

    def test_blend_150_respects_peak_ceiling(self):
        host = _host(0.6)
        res, summed = _blend(host, 150.0)
        unmet = any(v.get("ceiling_unmet") for v in res.values())
        comb = _db(float(np.max(np.abs(host + summed))))
        self.assertTrue(comb <= -1.0 + 0.05 or unmet, comb)

    def test_zero_blend_is_mute(self):
        res, summed = _blend(_host(0.3), 0.0)
        self.assertEqual(float(np.max(np.abs(summed))), 0.0)
        self.assertEqual(DREN.blend_pct_to_gain(0.0), 0.0)

    def test_sub_band_excludes_12hz(self):
        sr = 48000
        t = np.arange(sr * 2) / sr
        low = _stereo(0.5 * np.sin(2 * np.pi * 12.0 * t))
        mid = _stereo(0.5 * np.sin(2 * np.pi * 60.0 * t))
        self.assertLess(DREN._band_rms_db_active(low, sr, 30.0, 140.0), DREN._band_rms_db_active(mid, sr, 30.0, 140.0) - 25.0)


class TestLabelsMatchBehaviour(unittest.TestCase):
    SECTIONS = [{"name": "Breakdown", "role": "breakdown", "start_bar": 1, "end_bar": 4, "bars": 4}]

    def test_breakdown_fx_only_as_selected(self):
        for style in ("warm_pad_bridge", "arp_drift"):
            plan = DR._build_selective_fx_plan(self.SECTIONS, ["tape_stop"], breakdown_style=style)
            ids = {ev["fx_id"] for ev in plan}
            self.assertNotIn("shimmer_breakdown", ids)
            self.assertNotIn("filter_sweep", ids)
        # "Filter Washout" names its effect: choosing the style is choosing the sweep (and nothing else unselected)
        plan = DR._build_selective_fx_plan(self.SECTIONS, ["tape_stop"], breakdown_style="filter_washout")
        ids = {ev["fx_id"] for ev in plan}
        self.assertIn("filter_sweep", ids)
        self.assertNotIn("shimmer_breakdown", ids)
        plan = DR._build_selective_fx_plan(self.SECTIONS, ["shimmer_breakdown"], breakdown_style="warm_pad_bridge")
        self.assertEqual({ev["fx_id"] for ev in plan}, {"shimmer_breakdown"})

    def test_sample_flip_ceiling_leaves_quiet_signal_alone(self):
        quiet = np.zeros((1000, 2))
        quiet[:, 0] = 0.5 * np.sin(np.linspace(0, 50, 1000))
        quiet[:, 1] = quiet[:, 0]
        out = DSF._knee_ceiling(quiet, 0.88)
        self.assertTrue(np.array_equal(out, quiet))
        loud = quiet * 3.0
        out = DSF._knee_ceiling(loud, 0.88)
        self.assertLessEqual(float(np.max(np.abs(out))), 0.88 + 1e-9)
        small = np.abs(loud) < 0.88 * 0.7
        self.assertTrue(np.array_equal(out[small], loud[small]))


class TestFlipStemGuard(unittest.TestCase):
    def _write(self, path, arr):
        sf.write(str(path), arr.astype("float32"), SR, subtype="PCM_24")

    def test_flip_stems_guarded_with_no_other_stems(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            host = _host(0.6)
            hp = d / "host.wav"
            self._write(hp, host)
            fp = d / "flip.wav"
            self._write(fp, _host(0.7))
            res = {"stems": [{"id": "f", "role": "reverse_pad", "path": str(fp)}],
                   "sample_flip_stems": [{"id": "f", "role": "reverse_pad", "path": str(fp)}]}
            stems = DR._guard_flip_stems(res, res["stems"], 100.0, DREN, str(hp), None, SR)
            out, _ = sf.read(str(fp), dtype="float64", always_2d=True)
            comb = _db(float(np.max(np.abs(host[: len(out)] + out))))
            self.assertTrue(comb <= -1.0 + 0.1 or res.get("ceiling_unmet"), comb)
            self.assertEqual(len(stems), 1)
            self.assertEqual([p.name for p in d.iterdir() if ".tmp-" in p.name], [])

    def test_zero_blend_drops_flip_stems(self):
        with tempfile.TemporaryDirectory() as td:
            fp = Path(td) / "flip.wav"
            self._write(fp, _host(0.3))
            res = {"stems": [{"path": str(fp), "role": "reverse_pad"}], "sample_flip_stems": [{"path": str(fp)}]}
            self.assertEqual(DR._guard_flip_stems(res, res["stems"], 0.0, DREN, None, None, SR), [])
            self.assertEqual(res["sample_flip_stems"], [])

    def test_fades_independent_of_staged_flag(self):
        import inspect
        src = inspect.getsource(DSF.render_sample_flip_stems)
        self.assertNotIn("if honor_intro_outro_fades and staged_intro_outro", src)
        self.assertIn("if staged_intro_outro:", src)


if __name__ == "__main__":
    unittest.main()
