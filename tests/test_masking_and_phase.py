"""Unit tests for masking return-exclusion, buried-lead detection, and sum-deficit phase cancellation."""
from __future__ import annotations

import unittest
import numpy as np

from hypnomix.engineer import masking as M

SR = 44100


def _stereo(x: np.ndarray) -> np.ndarray:
    return np.column_stack([x, x]).astype(np.float64)


class TestMaskingAndSumDeficit(unittest.TestCase):
    def test_return_stems_are_excluded_from_clashes(self):
        t = np.arange(SR * 4) / SR
        vox = _stereo(0.25 * np.sin(2 * np.pi * 2000.0 * t))
        rev = _stereo(0.22 * np.sin(2 * np.pi * 2000.0 * t))
        self.assertTrue(M.is_return_stem("Vox Reverb"))
        self.assertTrue(M.is_return_stem("Delay Return"))
        self.assertFalse(M.is_return_stem("Lead Vocal"))

        # With default skip_returns=True, vocal vs its own reverb return reports 0 fights
        clashes, _ = M.analyse([("Lead Vocal", vox), ("Vox Reverb", rev)], SR)
        self.assertEqual(clashes, [])

        # Opting out restores pairwise comparison
        clashes_all, _ = M.analyse([("Lead Vocal", vox), ("Vox Reverb", rev)], SR, skip_returns=False)
        self.assertTrue(len(clashes_all) >= 1)

    def test_buried_parts_catches_vocal_under_loud_guitars(self):
        t = np.arange(SR * 4) / SR
        # Vocal sits ~12 dB under guitars at 2 kHz (outside ±6 dB clash window, inside 6–20 dB buried window)
        guitar = _stereo(0.40 * np.sin(2 * np.pi * 2000.0 * t))
        vocal = _stereo(0.10 * np.sin(2 * np.pi * 2000.0 * t))
        role_of = {"Lead Vocal": "lead_vocal", "Guitars": "guitar"}

        clashes, _ = M.analyse([("Lead Vocal", vocal), ("Guitars", guitar)], SR, role_of=role_of)
        self.assertEqual(clashes, [])

        buried = M.buried_parts([("Lead Vocal", vocal), ("Guitars", guitar)], SR, role_of=role_of)
        self.assertTrue(len(buried) >= 1)
        self.assertEqual(buried[0]["quiet"], "Lead Vocal")
        self.assertEqual(buried[0]["loud"], "Guitars")
        self.assertGreaterEqual(buried[0]["median_gap_db"], 10.0)

    def test_sum_deficit_detects_cross_instrument_low_end_phase_cancellation(self):
        t = np.arange(SR * 4) / SR
        rng = np.random.default_rng(7)
        # Broadband uncorrelated mid/high content gives a 0 dB active-band reference,
        # while 60 Hz sub cancels completely between Kick and Bass (opposite polarity).
        sub = 0.35 * np.sin(2 * np.pi * 60.0 * t)
        kick = _stereo(sub + 0.08 * rng.standard_normal(len(t)))
        bass = _stereo(-sub + 0.08 * rng.standard_normal(len(t)))

        res = M.sum_deficit_db([("Kick", kick), ("Bass", bass)], SR)
        cancelled_bands = [b["band"] for b in res["cancelled"]]
        self.assertIn(0, cancelled_bands)  # 40-80 Hz sub band
        self.assertLess(res["bands"][0]["deficit_db"], -10.0)

        # Flipping bass polarity removes the sub cancellation
        res_ok = M.sum_deficit_db([("Kick", kick), ("Bass", _stereo(sub + 0.08 * rng.standard_normal(len(t))))], SR)
        self.assertNotIn(0, [b["band"] for b in res_ok["cancelled"]])

    def test_masking_report_and_scan_stem_findings_include_buried_and_sum_deficit(self):
        from hypnomix.workflow import scan as S
        t = np.arange(SR * 4) / SR
        rng = np.random.default_rng(11)
        # 1) Buried lead vocal under loud guitars at 2 kHz
        guitar = _stereo(0.40 * np.sin(2 * np.pi * 2000.0 * t))
        vocal = _stereo(0.10 * np.sin(2 * np.pi * 2000.0 * t))
        # 2) Opposite-polarity 60 Hz sub between Kick and Bass (cross-track phase cancellation)
        sub = 0.35 * np.sin(2 * np.pi * 60.0 * t)
        kick = _stereo(sub + 0.08 * rng.standard_normal(len(t)))
        bass = _stereo(-sub + 0.08 * rng.standard_normal(len(t)))

        stems = [("Lead Vocal", vocal), ("Guitars", guitar), ("Kick", kick), ("Bass", bass)]
        col, role_of = M.analyse(stems, SR)
        buried = M.buried_parts(stems, SR, role_of=role_of)
        deficit = M.sum_deficit_db(stems, SR)
        md = M.report(col, role_of, buried=buried, deficit=deficit)
        self.assertIn("Buried leads / parts", md)
        self.assertIn("Lead Vocal", md)
        self.assertIn("Sum-deficit phase cancellation", md)
        self.assertIn("40–80 Hz", md)

        findings, _ = S.stem_findings(stems, SR)
        kinds = {(f["id"].split("-")[0], f["kind"]) for f in findings}
        self.assertIn(("buried", "buried"), kinds)
        self.assertTrue(any(f["id"].startswith("phase-sum-") and f["kind"] == "phase" for f in findings), findings)


if __name__ == "__main__":
    unittest.main()
