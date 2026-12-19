"""Review click gate, scorecard and listener honesty (measure_render, dawreview_rounds, scan_project)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_measure_render as DMR
from hypnomix.app import dawreview_rounds as DRR
from hypnomix.workflow import scan_project as SP


def _noise(sr, secs=2.0, db=-40.0, ch=2, seed=1):
    rng = np.random.default_rng(seed)
    return rng.standard_normal((int(sr * secs), ch)) * (10 ** (db / 20.0))


def _drums(sr, secs=4.0):
    rng = np.random.default_rng(3)
    n = int(sr * secs)
    y = np.zeros(n)
    t = np.arange(int(0.25 * sr)) / sr
    kick = 0.8 * np.sin(2 * np.pi * (50 + 80 * np.exp(-t * 30)) * t) * np.exp(-t * 12)
    snare = 0.5 * rng.standard_normal(len(t)) * np.exp(-t * 25)
    for k in range(int(secs * 2)):
        i = int(k * 0.5 * sr)
        part = kick if k % 2 == 0 else snare
        m = min(len(part), n - i)
        y[i:i + m] += part[:m]
    return np.stack([y, y], axis=1)


def _m(clicks, **kw):
    base = {"integrated_lufs": -14.0, "true_peak_dbtp": -1.5, "click_count": clicks}
    base.update(kw)
    return {"ok": True, "metrics": base}


def _has_click_reg(ev):
    return any(r["code"] == "clicks_introduced" for r in ev["regressions"])


class ClickDetectorTests(unittest.TestCase):
    def test_gain_change_is_not_new_clicks(self):
        sr = 48000
        y = _drums(sr) + _noise(sr, 4.0, -50.0)
        g = 10 ** (1.0 / 20.0)
        b = DMR._count_clicks_per_channel(y, sr)
        a = DMR._count_clicks_per_channel(y * g, sr)
        self.assertFalse(_has_click_reg(DRR.evaluate_round_metrics(_m(b), _m(a))))

    def test_step_over_noise_detected_at_rates(self):
        for sr in (22050, 44100, 48000):
            y = _noise(sr)
            y[sr:, :] += 0.3
            self.assertGreaterEqual(DMR._count_clicks_per_channel(y, sr), 1, f"sr={sr}")

    def test_out_of_phase_click_detected(self):
        sr = 44100
        y = _noise(sr)
        y[sr, 0] += 0.3
        y[sr, 1] -= 0.3
        self.assertGreaterEqual(DMR._count_clicks_per_channel(y, sr), 1)

    def test_clean_noise_has_no_clicks(self):
        self.assertEqual(DMR._count_clicks_per_channel(_noise(48000), 48000), 0)

    def test_drum_pattern_same_before_after_no_regression(self):
        sr = 48000
        y = _drums(sr)
        b = DMR._count_clicks_per_channel(y, sr)
        a = DMR._count_clicks_per_channel(y.copy(), sr)
        self.assertFalse(_has_click_reg(DRR.evaluate_round_metrics(_m(b), _m(a))))

    def test_margin_needed_for_regression(self):
        self.assertFalse(_has_click_reg(DRR.evaluate_round_metrics(_m(20), _m(22))))
        self.assertTrue(_has_click_reg(DRR.evaluate_round_metrics(_m(20), _m(30))))


class ScorecardTests(unittest.TestCase):
    def test_unmeasured_metrics_are_none(self):
        ev = DRR.evaluate_round_metrics(_m(0), _m(0))
        card = {c["label"]: c for c in ev["scorecard"]}
        for label in ("Dynamics", "Stereo Phase", "Tonal Balance"):
            self.assertIsNone(card[label]["ok"], label)
            self.assertEqual(card[label]["after"], "n/a", label)
        self.assertIs(card["Loudness"]["ok"], True)
        bare = {"ok": True, "metrics": {"integrated_lufs": -14.0, "true_peak_dbtp": -1.5}}
        ev = DRR.evaluate_round_metrics(bare, bare)
        self.assertIsNone({c["label"]: c for c in ev["scorecard"]}["Clicks"]["ok"])


class ListenerHonestyTests(unittest.TestCase):
    def test_error_text_is_not_heard(self):
        for bad in ("Listener unavailable: API error 429", "Error: timeout", "quota exceeded",
                    {"ok": False, "notes": "Sounds fine"}, {"ok": True, "notes": ""}, "", None):
            ev = DRR.evaluate_round_metrics(_m(0), _m(0), listener_notes=bad)
            self.assertFalse(ev["used_listener"], bad)
            self.assertFalse(ev["release_ready"], bad)
            self.assertTrue(ev["measured_pass"], bad)

    def test_real_listener_counts(self):
        for good in ({"ok": True, "notes": "Clean and balanced."}, "Clean and balanced."):
            ev = DRR.evaluate_round_metrics(_m(0), _m(0), listener_notes=good)
            self.assertTrue(ev["used_listener"])
            self.assertTrue(ev["release_ready"])

    def test_final_round_unheard_not_release_ready(self):
        def listener(_m, rnd):
            if rnd >= 3:
                return {"ok": False, "notes": "Listener unavailable: API error 429"}
            return {"ok": True, "notes": "Clean and balanced."}

        clean = _m(0, crest_factor_db=9.8, stereo_correlation=0.73, true_peak_dbtp=-1.3)
        hot = _m(0, crest_factor_db=9.8, stereo_correlation=0.73, true_peak_dbtp=-0.2)
        findings = [{"id": "eq-1", "track": "Guitar", "fix": {"action": "cut", "hz": 280, "db": -3.0}, "handling": "written"}]
        with tempfile.TemporaryDirectory() as td:
            scan_dir = Path(td)
            eng = mock.MagicMock()
            eng.connected.return_value = True
            with (
                mock.patch("hypnomix.app.dawreview._resolve_scan_dir", return_value=scan_dir),
                mock.patch("hypnomix.app.dawreview._engine", return_value=eng),
                mock.patch("hypnomix.app.dawreview._tool", return_value={}),
                mock.patch("hypnomix.app.dawreview.apply_live", return_value={"ok": True, "applied": [{"id": "eq-1", "strength": 80}], "skipped": [], "errors": []}),
                mock.patch("hypnomix.workflow.review.load", return_value=({"findings": findings}, {}, None)),
            ):
                seq = iter([clean, hot])
                res = DRR.apply_all_iterative(
                    None, {"dir": str(scan_dir), "max_rounds": 3},
                    measure_fn=lambda *_a: next(seq, clean), listener_fn=listener)
        self.assertEqual(res["rounds"][-1]["phase"], "Final Measured Check")
        self.assertFalse(res["release_ready"])
        self.assertFalse(res["used_listener"])
        self.assertNotIn("Release-Ready", res["summary"])


class VocalNameTests(unittest.TestCase):
    def test_matrix(self):
        yes = ["Vocals", "Backing Vocals", "Harmony 1", "BGVs", "Vox2", "Lead_Vox", "Lead Vocal", "Choir", "Vox"]
        no = ["Lead Guitar", "Lead Synth", "Harmonica", "Guitar", "Bass", "Piano", "Keys", "Kick", "Drums"]
        for n in yes:
            self.assertTrue(SP._looks_vocal_name(n), n)
        for n in no:
            self.assertFalse(SP._looks_vocal_name(n), n)


class WordingTests(unittest.TestCase):
    def test_no_release_ready_button_labels(self):
        js = ROOT / "hypnomix/app/daw/js"
        for name in ("review_intake.js", "review.js"):
            txt = (js / name).read_text(encoding="utf-8")
            self.assertNotRegex(txt, r"(?i)make it release-ready")
            self.assertNotIn("passes · Release-Ready", txt)
        for line in (js / "review.js").read_text(encoding="utf-8").splitlines():
            if "Release-Ready" in line:
                self.assertTrue("used_listener" in line or "replace(" in line, line)
        self.assertNotIn("Verification Gate", (ROOT / "hypnomix/app/dawreview_rounds.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
