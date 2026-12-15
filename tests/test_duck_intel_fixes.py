"""Regression tests for macOS 12.7.6 Intel (Duck) fixes in v2.0.5."""
from __future__ import annotations

import math
import time
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw, server
from hypnomix.ears import measure
from hypnomix.engineer import translate


class TestRecentSessionsSpeed(unittest.TestCase):
    def test_broad_user_root_guard(self):
        home = Path.home()
        self.assertTrue(daw._is_broad_user_root(home))
        self.assertTrue(daw._is_broad_user_root(home / "Documents"))
        self.assertTrue(daw._is_broad_user_root(home / "Desktop"))
        self.assertTrue(daw._is_broad_user_root(home / "Music"))
        self.assertFalse(daw._is_broad_user_root(home / "Music" / "HypnoMix" / "MySong"))

    def test_recent_api_cache_and_invalidation(self):
        daw._invalidate_recent_cache()
        with mock.patch.object(daw, "discover_imports", return_value=[]) as m_disc, \
             mock.patch.object(daw, "recent_sessions", return_value=[]) as m_rec, \
             mock.patch.object(daw, "autosave_and_recovery_sessions", return_value=[]) as m_auto:
            c1, p1 = daw.handle_get("/api/daw/recent", {}, None)
            c2, p2 = daw.handle_get("/api/daw/recent", {}, None)
            self.assertEqual(c1, 200)
            self.assertEqual(c2, 200)
            self.assertEqual(m_disc.call_count, 1)
            self.assertEqual(m_rec.call_count, 1)
            self.assertEqual(m_auto.call_count, 1)

            # refresh=1 bypasses cache
            c3, _ = daw.handle_get("/api/daw/recent", {"refresh": ["1"]}, None)
            self.assertEqual(c3, 200)
            self.assertEqual(m_disc.call_count, 2)

            # _invalidate_recent_cache() clears cache
            daw._invalidate_recent_cache()
            c4, _ = daw.handle_get("/api/daw/recent", {}, None)
            self.assertEqual(c4, 200)
            self.assertEqual(m_disc.call_count, 3)


class TestVectorizedMeasureAndScanProgress(unittest.TestCase):
    def test_vectorized_short_term_lufs_matches_pyloudnorm(self):
        import pyloudnorm as pyln

        sr = 48000
        dur = 6
        t = np.arange(sr * dur, dtype=np.float64) / sr
        sig = np.column_stack([
            0.2 * np.sin(2 * math.pi * 220 * t),
            0.2 * np.sin(2 * math.pi * 330 * t),
        ]).astype(np.float32)

        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "tone.wav"
            sf.write(str(wav), sig, sr, subtype="PCM_24")
            t0 = time.monotonic()
            res = measure.measure(str(wav))
            dt = time.monotonic() - t0
            self.assertIn("short_term_lufs", res)
            st = res["short_term_lufs"]
            self.assertGreaterEqual(len(st), 3)

            meter = pyln.Meter(sr)
            win = measure.SHORT_TERM_S * sr
            ref = [round(float(meter.integrated_loudness(sig[i:i + win])), 1)
                   for i in range(0, max(1, len(sig) - win), sr)]
            self.assertEqual(len(st), len(ref))
            for a, b in zip(st, ref):
                self.assertLess(abs(a - b), 0.25, f"vectorized={a} vs ref={b}")
            self.assertLess(dt, 15.0)

    def test_translate_no_codec_skips_codec_peak(self):
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float32) / sr
        sig = np.column_stack([0.15 * np.sin(2 * math.pi * 440 * t), 0.15 * np.sin(2 * math.pi * 440 * t)])
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "mix.wav"
            sf.write(str(wav), sig, sr, subtype="PCM_24")
            with mock.patch.object(translate, "codec_peak") as m_cp:
                res = translate.analyse(str(wav), include_codec=False)
                self.assertEqual(m_cp.call_count, 0)
                self.assertIn("lufs", res)

    def test_job_progress_parses_mix_substeps(self):
        snap = dict(server.JOB)
        try:
            server.JOB.update(
                status="running",
                step="Scanning (changes nothing)",
                step_at=time.time() - 5,
                t0=time.time() - 5,
                log=[
                    "scanning song: mix, recordings → /tmp/out",
                    "  mix · starting loudness, QC & translation",
                    "  mix · release QC done (4 s)",
                ],
                prior={},
            )
            p = server.job_progress()
            self.assertIsNotNone(p)
            self.assertEqual(p["kind"], "scan")
            self.assertEqual(p["substep"], "mix: release QC done (4 s)")
            self.assertEqual(p["substeps_done"], 1)
        finally:
            server.JOB.clear()
            server.JOB.update(snap)


if __name__ == "__main__":
    unittest.main()
