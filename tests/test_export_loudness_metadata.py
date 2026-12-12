"""Tests for Streaming Loudness Targets (LUFS), True-Peak Ceiling, and Release Metadata in Export."""
from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.app import daw


class ExportLoudnessAndMetadataTest(unittest.TestCase):
    def _make_stereo_wav(self, path: Path, sr: int = 48000, secs: float = 2.0, amp: float = 0.08):
        t = np.arange(int(sr * secs), dtype=np.float64) / sr
        sig = amp * (0.7 * np.sin(2.0 * math.pi * 440.0 * t) + 0.3 * np.sin(2.0 * math.pi * 1000.0 * t))
        y = np.column_stack([sig, sig * 0.95])
        sf.write(str(path), y, sr, subtype="PCM_24")

    def test_lufs_target_and_true_peak_ceiling_on_wav(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mix.wav"
            self._make_stereo_wav(p, amp=0.05)
            code, resp = daw.export_finalize_handle({
                "format": "wav",
                "final_path": str(p),
                "target_lufs": -14.0,
                "true_peak_db": -1.0,
                "metadata": {
                    "title": "Midnight Signal",
                    "artist": "Dr. Trance",
                    "album": "HypnoDAW Sessions",
                    "bpm": "128",
                    "key": "F minor",
                    "isrc": "US-HYP-26-00001",
                },
            })
            self.assertEqual(code, 200)
            self.assertTrue(resp["ok"])
            self.assertIn("loudness", resp)
            ld = resp["loudness"]
            self.assertAlmostEqual(ld["output_lufs"], -14.0, delta=0.6)
            self.assertLessEqual(ld["true_peak_db"], -0.95)

            y_out, _ = sf.read(str(p), always_2d=True, dtype="float64")
            peak_db = 20.0 * math.log10(max(1e-9, float(np.max(np.abs(y_out)))))
            self.assertLessEqual(peak_db, -0.95)

    def test_club_loudness_target_enforces_true_peak_ceiling(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "club.wav"
            self._make_stereo_wav(p, amp=0.4)
            code, resp = daw.export_finalize_handle({
                "format": "wav",
                "final_path": str(p),
                "target_lufs": -9.0,
                "true_peak_db": -0.5,
            })
            self.assertEqual(code, 200)
            self.assertTrue(resp["ok"])
            self.assertLessEqual(resp["loudness"]["true_peak_db"], -0.45)

    def test_flac_export_embeds_metadata_tags(self):
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg/ffprobe not installed")
        with tempfile.TemporaryDirectory() as td:
            bounce = Path(td) / ".song.bounce.wav"
            final = Path(td) / "song.flac"
            self._make_stereo_wav(bounce, amp=0.1)
            code, resp = daw.export_finalize_handle({
                "format": "flac",
                "wav_path": str(bounce),
                "final_path": str(final),
                "bit_depth": 24,
                "target_lufs": -16.0,
                "true_peak_db": -1.0,
                "metadata": {"title": "Deep Horizon", "artist": "HypnoDAW"},
            })
            self.assertEqual(code, 200)
            self.assertTrue(final.is_file())
            probe = subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format_tags=title,artist", "-of", "default=noprint_wrappers=1", str(final)],
                text=True,
                encoding="utf-8",
            )
            self.assertIn("Deep Horizon", probe)
            self.assertIn("HypnoDAW", probe)

    def test_invalid_lufs_and_ceiling_rejected(self):
        with self.assertRaises(ValueError):
            daw._parse_lufs_target(0)
        with self.assertRaises(ValueError):
            daw._parse_lufs_target(-2.0)
        with self.assertRaises(ValueError):
            daw._parse_lufs_target(-50.0)
        with self.assertRaises(ValueError):
            daw._parse_true_peak_ceiling(1.0)
        self.assertIsNone(daw._parse_lufs_target("off"))
        self.assertIsNone(daw._parse_lufs_target(False))
        self.assertEqual(daw._parse_lufs_target("-14"), -14.0)

    def test_high_crest_transient_signal_respects_true_peak_ceiling(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "transient.wav"
            sr = 48000
            n = sr * 2
            sig = np.full(n, 0.02, dtype=np.float64) * np.sin(2.0 * math.pi * 220.0 * np.arange(n) / sr)
            # Inject sharp 0.95 amplitude drum transients every 0.25s (high crest factor)
            for k in range(0, n, sr // 4):
                sig[k:k + 40] = 0.95 * np.exp(-np.arange(min(40, n - k)) / 8.0)
            y = np.column_stack([sig, sig])
            sf.write(str(p), y, sr, subtype="PCM_24")
            code, resp = daw.export_finalize_handle({
                "format": "wav",
                "final_path": str(p),
                "target_lufs": -14.0,
                "true_peak_db": -1.0,
            })
            self.assertEqual(code, 200)
            self.assertLessEqual(resp["loudness"]["true_peak_db"], -0.95)


if __name__ == "__main__":
    unittest.main()
