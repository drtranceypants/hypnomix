"""Tests for live DAW import progress, Remote Support import_jobs diagnostics,
and faster warped audio stretching (single stereo Rubber Band pass + R2 on <=4-core CPUs)."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw as DW
from hypnomix.app import remote_support as RS
from hypnomix.project import als2ardour as A

REPO = Path(__file__).resolve().parents[1]


class TestStretchSpeedup(unittest.TestCase):
    def test_stretch_engine_flag_auto_and_env(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPNOMIX_STRETCH_ENGINE", None)
            with mock.patch("os.cpu_count", return_value=4):
                self.assertEqual(A._stretch_engine_flag(), "-2")
            with mock.patch("os.cpu_count", return_value=2):
                self.assertEqual(A._stretch_engine_flag(), "-2")
            with mock.patch("os.cpu_count", return_value=8):
                self.assertEqual(A._stretch_engine_flag(), "-3")
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_ENGINE": "3"}):
            with mock.patch("os.cpu_count", return_value=2):
                self.assertEqual(A._stretch_engine_flag(), "-3")
        with mock.patch.dict(os.environ, {"HYPNOMIX_STRETCH_ENGINE": "2"}):
            with mock.patch("os.cpu_count", return_value=16):
                self.assertEqual(A._stretch_engine_flag(), "-2")

    def test_stereo_warped_clip_stretches_in_single_call(self):
        calls = []

        def fake_stretch(y, sr, k):
            calls.append((y.shape, sr, round(k, 4)))
            return y

        with tempfile.TemporaryDirectory() as td:
            src_wav = Path(td) / "stereo.wav"
            out_dir = Path(td) / "out"
            out_dir.mkdir()
            audio = np.zeros((4410, 2), dtype=np.float32)
            audio[:, 0] = 0.25
            audio[:, 1] = -0.25
            sf.write(str(src_wav), audio, 44100, subtype="FLOAT")

            seen_progress = []
            srcs = A.Sources(out_dir, 44100, [], progress=lambda **kw: seen_progress.append(kw))
            with mock.patch.object(A, "stretch", side_effect=fake_stretch):
                names, secs = srcs.add(src_wav, rate=0.85)
            self.assertEqual(len(names), 2)
            self.assertAlmostEqual(secs, 0.1, places=2)
            # Single stereo call instead of 2 per-channel calls
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], (4410, 2))
            self.assertTrue(any("Stretching stereo.wav" in p.get("detail", "") for p in seen_progress))


class TestImportProgressAndDiagnostics(unittest.TestCase):
    def setUp(self):
        with DW.IMPORT_LOCK:
            self._saved = dict(DW.IMPORT_JOBS)
            DW.IMPORT_JOBS.clear()

    def tearDown(self):
        with DW.IMPORT_LOCK:
            DW.IMPORT_JOBS.clear()
            DW.IMPORT_JOBS.update(self._saved)

    def test_import_status_idle_and_active_lookup(self):
        self.assertEqual(DW.import_status("")["state"], "idle")
        with DW.IMPORT_LOCK:
            DW.IMPORT_JOBS["abc123"] = dict(
                job="abc123", state="running", project="/tmp/Song.als", name="Song.als",
                out="/tmp/Song (HypnoMix)", mode="full", started=time.time() - 12,
                stage="tracks", step=3, total=10, detail="Track 3/10: Drums",
            )
        st = DW.import_status("")
        self.assertEqual(st["job"], "abc123")
        self.assertEqual(st["state"], "running")
        self.assertEqual(st["pct"], 30)
        self.assertEqual(st["detail"], "Track 3/10: Drums")
        self.assertGreaterEqual(st["elapsed_s"], 11)

        diag = RS.collect_diagnostics(engine=None)
        self.assertIn("import_jobs", diag)
        self.assertEqual(len(diag["import_jobs"]), 1)
        self.assertEqual(diag["import_jobs"][0]["detail"], "Track 3/10: Drums")

    def test_ui_has_persistent_import_progress_bar(self):
        app_js = (REPO / "hypnomix/app/daw/js/app.js").read_text(encoding="utf-8")
        app_css = (REPO / "hypnomix/app/daw/css/app.css").read_text(encoding="utf-8")
        self.assertIn("hxImportBar", app_js)
        self.assertIn("_watchImportJob", app_js)
        self.assertIn(".hx-import-prog", app_css)
        self.assertIn("hxImportSweep", app_css)


if __name__ == "__main__":
    unittest.main()
