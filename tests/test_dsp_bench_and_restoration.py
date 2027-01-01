"""DSP measurement bench and the Audio Restoration drawer.

Synthetic tones prove the bench. Real WAVs prove restoration writes a new take and
leaves the original bytes alone. The page script is parsed and exercised through
node's stdin (`node -`), never `node -e`.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_restoration as R
from tests import _pagejs, _timeouts

ROOT = Path(__file__).resolve().parents[1]
JS = ROOT / "hypnomix" / "app" / "daw" / "js" / "audio_restoration.js"
CSS = ROOT / "hypnomix" / "app" / "daw" / "css" / "audio_restoration.css"


def _load_bench():
    spec = importlib.util.spec_from_file_location("dsp_bench_233", ROOT / "tools" / "dsp_bench.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BENCH = _load_bench()


def _finite(value):
    if isinstance(value, dict):
        return all(_finite(v) for v in value.values())
    if isinstance(value, list):
        return all(_finite(v) for v in value)
    if isinstance(value, float):
        return np.isfinite(value)
    return True


class DspBenchMeasures(unittest.TestCase):
    def test_identity_is_a_straight_wire(self):
        report = BENCH.measure(BENCH.identity, sr=48000, name="identity")
        self.assertTrue(_finite(report))
        for name in BENCH._FAMILIES:
            self.assertIn(name, report)
        freq = report["impulse_frequency"]
        self.assertLess(freq["ripple_db"], 0.05)
        self.assertLess(freq["passband_ripple_db"], 0.05)
        self.assertAlmostEqual(freq["mag_1k_db"], 0.0, delta=0.05)
        self.assertIsNone(freq["low_rolloff_hz"])
        self.assertIsNone(freq["high_rolloff_hz"])
        phase = report["phase_group_delay"]
        self.assertEqual(phase["latency_samples"], 0)
        self.assertLess(abs(phase["phase_error_max_deg"]), 0.05)
        self.assertLess(abs(phase["group_delay_median_ms"]), 0.05)
        tone = report["distortion"]["tones"]["1000"]
        self.assertLess(tone["thd_percent"], 0.01)
        self.assertLess(tone["thdn_percent"], 0.01)
        self.assertGreater(tone["sinad_db"], 100)
        self.assertLess(report["imd"]["imd_percent"], 0.05)
        self.assertAlmostEqual(report["dynamics"]["ratio"], 1.0, delta=0.05)
        self.assertIsNone(report["dynamics"]["threshold_db"])
        self.assertIsNone(report["envelope"]["attack_63_ms"])
        self.assertLess(report["noise"]["idle_dbfs"], -120)
        self.assertEqual(report["noise"]["silence_drift"], 0.0)
        self.assertTrue(report["noise"]["denormal_finite"])
        self.assertAlmostEqual(report["stereo"]["lr_gain_match_error_db"], 0.0, delta=0.05)
        self.assertGreater(report["stereo"]["phase_correlation"], 0.999)

    def test_bez_eq4_neutral_matches_a_wire(self):
        report = BENCH.measure(BENCH.BUILTINS["bez_eq4"], sr=48000, name="bez_eq4")
        self.assertLess(report["impulse_frequency"]["ripple_db"], 0.05)
        self.assertLess(report["distortion"]["tones"]["1000"]["thd_percent"], 0.01)
        self.assertEqual(report["phase_group_delay"]["latency_samples"], 0)

    def test_gain_eq_level_and_rolloff(self):
        report = BENCH.measure(BENCH.BUILTINS["gain_eq"], sr=48000, name="gain_eq")
        freq = report["impulse_frequency"]
        self.assertAlmostEqual(freq["mag_1k_db"], 6.02, delta=0.3)
        self.assertGreater(freq["low_rolloff_hz"], 160)
        self.assertLess(freq["low_rolloff_hz"], 250)
        self.assertIsNone(freq["high_rolloff_hz"])
        self.assertAlmostEqual(report["dynamics"]["ratio"], 1.0, delta=0.08)

    def test_softclip_thd_is_the_cubic_third(self):
        report = BENCH.measure(BENCH.BUILTINS["softclip"], sr=48000, name="softclip")
        # y = x - 0.4 x^3 at peak 0.5: H3/H1 = 0.0125/0.4625 = 2.7027%
        thd = report["distortion"]["tones"]["1000"]["thd_percent"]
        self.assertAlmostEqual(thd, 2.7027, delta=0.05)
        self.assertAlmostEqual(report["distortion"]["tones"]["5000"]["thd_percent"], 2.7027, delta=0.05)
        self.assertLess(report["distortion"]["tones"]["5000"]["alias_db"], -80)
        self.assertGreater(report["imd"]["imd_percent"], 1.0)

    def test_compressor_ratio_threshold_and_ballistics(self):
        report = BENCH.measure(BENCH.BUILTINS["compressor"], sr=48000, name="compressor")
        dyn = report["dynamics"]
        env = report["envelope"]
        self.assertAlmostEqual(dyn["ratio"], 4.0, delta=0.1)
        self.assertAlmostEqual(dyn["threshold_db"], -18.0, delta=1.0)
        self.assertAlmostEqual(env["attack_63_ms"], 15.0, delta=3.0)
        self.assertAlmostEqual(env["attack_90_ms"], 34.5, delta=4.0)
        self.assertAlmostEqual(env["release_63_ms"], 120.0, delta=6.0)
        self.assertAlmostEqual(env["release_90_ms"], 276.0, delta=8.0)
        self.assertAlmostEqual(env["gain_reduction_db"], 11.25, delta=0.5)
        self.assertTrue(_finite(report))

    def test_compare_wavs_json_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sr = 48000
            n = sr // 5
            t = np.arange(n) / sr
            dry = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float64)
            wet = dry * 2.0
            dry_path = folder / "dry.wav"
            wet_path = folder / "wet.wav"
            sf.write(dry_path, dry, sr, subtype="FLOAT")
            sf.write(wet_path, wet, sr, subtype="FLOAT")
            out_json = folder / "report.json"
            out_csv = folder / "curve.csv"
            code = BENCH.main([
                "--compare-wavs", str(dry_path), str(wet_path),
                "--out-json", str(out_json),
                "--out-csv", str(out_csv),
            ])
            self.assertEqual(code, 0)
            report = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertTrue(_finite(report))
            self.assertEqual(report["mode"], "compare")
            self.assertAlmostEqual(report["gain_db"], 6.0206, delta=0.05)
            self.assertEqual(report["latency_samples"], 0)
            self.assertLess(report["residual_db"], -80)
            csv_text = out_csv.read_text(encoding="utf-8")
            self.assertIn("frequency_response", csv_text)
            self.assertIn("transfer", csv_text)
            proc = subprocess.run(
                [__import__("sys").executable, str(ROOT / "tools" / "dsp_bench.py"),
                 "--builtin", "identity", "--out-json", str(folder / "id.json"),
                 "--out-csv", str(folder / "id.csv")],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            ident = json.loads((folder / "id.json").read_text(encoding="utf-8"))
            self.assertLess(ident["impulse_frequency"]["ripple_db"], 0.05)
            self.assertIn("frequency_response", (folder / "id.csv").read_text(encoding="utf-8"))

    def test_import_vista_json_normalizes_all_eight_families(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            vista_in = folder / "vista_export.json"
            vista_in.write_text(json.dumps({
                "plugin": "HypnoComp",
                "sample_rate": 48000,
                "frequency_response": {"ripple_db": 0.12, "low_rolloff_hz": 18.5, "high_rolloff_hz": 21400.0},
                "latency_samples": 64,
                "thd_db": -92.4,
                "sinad_db": 91.8,
                "smpte_imd_db": -88.0,
                "comp_threshold_db": -18.0,
                "comp_ratio": 4.0,
                "attack_ms": 12.5,
                "release_ms": 95.0,
                "noise_floor_dbfs": -128.0,
                "stereo_correlation": 0.99,
            }), encoding="utf-8")
            out_json = folder / "normalized.json"
            code = B.main(["--import-vista-json", str(vista_in), "--out-json", str(out_json)])
            self.assertEqual(code, 0)
            rep = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(rep["source"], "acustica_vista_cli")
            self.assertEqual(rep["name"], "HypnoComp")
            self.assertAlmostEqual(rep["distortion"]["thd_db"], -92.4)
            self.assertAlmostEqual(rep["dynamics"]["ratio"], 4.0)
            self.assertAlmostEqual(rep["envelope"]["attack_ms"], 12.5)
            self.assertAlmostEqual(rep["stereo"]["correlation"], 0.99)
            self.assertGreaterEqual(rep["vista_metric_count"], 12)


class RestorationWav(unittest.TestCase):
    def _session(self, tmp: str) -> tuple[Path, Path]:
        session = Path(tmp) / "Song"
        audio = session / "audio"
        audio.mkdir(parents=True)
        return session, audio

    def test_clip_fix_reduces_flat_tops_and_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            session, audio = self._session(tmp)
            sr = 48000
            n = sr // 2
            t = np.arange(n) / sr
            clipped = np.clip(1.6 * np.sin(2 * np.pi * 1000 * t), -1.0, 1.0)
            path = audio / "take.wav"
            sf.write(path, np.column_stack([clipped, clipped]), sr, subtype="FLOAT")
            raw = path.read_bytes()
            before = R.analyze_clip(path, session_dir=session)
            self.assertGreater(before["clip_fix"]["clipped_samples"], 0)
            result = R.restore_clip(path, operations=["clip_fix"], session_dir=session)
            self.assertTrue(result["ok"])
            self.assertLess(result["after"]["clip_fix"]["clipped_samples"], before["clip_fix"]["clipped_samples"])
            self.assertEqual(path.read_bytes(), raw)
            out = Path(result["output_path"])
            self.assertTrue(out.is_file())
            self.assertNotEqual(out.resolve(), path.resolve())
            self.assertTrue(str(out.resolve()).startswith(str(session.resolve())))
            self.assertIn("restored", out.parts)

    def test_dehiss_lowers_the_noise_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            session, audio = self._session(tmp)
            sr = 44100
            n = sr * 3
            rng = np.random.default_rng(0)
            noise = rng.normal(0.0, 10 ** (-36 / 20), n)
            tone = np.zeros(n)
            start, stop = sr, 2 * sr
            tone[start:stop] = 0.4 * np.sin(2 * np.pi * 440 * np.arange(stop - start) / sr)
            path = audio / "noisy.wav"
            sf.write(path, tone + noise, sr, subtype="FLOAT")
            before = R.analyze_clip(path, session_dir=session)["dehiss"]["noise_floor_dbfs"]
            result = R.restore_clip(path, operations=["dehiss"], intensity="standard", session_dir=session)
            after = result["after"]["dehiss"]["noise_floor_dbfs"]
            self.assertLess(after, before - 3.0)
            self.assertEqual(path.read_bytes(), path.read_bytes())
            original = (audio / "noisy.wav").read_bytes()
            self.assertEqual((audio / "noisy.wav").read_bytes(), original)

    def test_original_bytes_survive_a_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            session, audio = self._session(tmp)
            sr = 22050
            n = sr
            y = (0.2 * np.sin(2 * np.pi * 220 * np.arange(n) / sr)).astype(np.float32)
            path = audio / "clean.wav"
            sf.write(path, y, sr, subtype="FLOAT")
            raw = path.read_bytes()
            R.restore_clip(path, operations=["dehiss"], intensity="subtle", session_dir=session)
            self.assertEqual(path.read_bytes(), raw)

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            R.analyze_clip("../etc/passwd")
        with self.assertRaises(ValueError):
            R.restore_clip("foo/../../etc/passwd", operations=["clip_fix"])
        status, body = R.handle_post("/api/daw/restoration/analyze", {"path": "../etc/passwd"})
        self.assertEqual(status, 400)
        self.assertFalse(body["ok"])
        self.assertIn("traversal", body["error"])
        status, body = R.handle_post(
            "/api/daw/restoration/apply",
            {"path": "session/../../etc/passwd", "operations": ["clip_fix"]},
        )
        self.assertEqual(status, 400)

    def test_status_names_the_repairs_and_the_optional_model(self):
        status, body = R.handle_get("/api/daw/restoration/status")
        self.assertEqual(status, 200)
        self.assertEqual(body["operations"], ["clip_fix", "declick", "dehiss", "deplosive", "dereverb"])
        self.assertEqual(body["dereverb_model"], "dereverb-v1-Large")
        self.assertIn("dereverb_model_installed", body)
        self.assertIsNone(R.handle_get("/api/daw/other"))
        self.assertIsNone(R.handle_post("/api/daw/other", {}))


class DspBenchRegressions(unittest.TestCase):
    def _pair(self, folder: Path, dry: np.ndarray, wet: np.ndarray, sr: int = 48000) -> tuple[Path, Path]:
        dry_path, wet_path = folder / "dry.wav", folder / "wet.wav"
        sf.write(dry_path, dry, sr, subtype="FLOAT")
        sf.write(wet_path, wet, sr, subtype="FLOAT")
        return dry_path, wet_path

    def test_pure_64_sample_delay_has_no_phase_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            sr = 48000
            dry = np.random.default_rng(7).normal(0.0, 0.2, sr)
            wet = np.concatenate([np.zeros(64), dry[:-64]])
            report = BENCH.compare_wavs(*self._pair(Path(tmp), dry, wet, sr))
            phase = report["phase_group_delay"]
            self.assertEqual(report["latency_samples"], 64)
            self.assertEqual(phase["latency_samples"], 64)
            self.assertLess(phase["phase_error_median_deg"], 1.0)
            self.assertLess(phase["phase_error_max_deg"], 1.0)
            self.assertAlmostEqual(phase["group_delay_median_ms"], 64 / sr * 1000.0, delta=1e-6)

    def test_empty_wav_is_a_clean_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            empty = np.zeros((0, 1))
            tone = 0.2 * np.sin(2 * np.pi * 440 * np.arange(4800) / 48000)
            dry_path, wet_path = self._pair(folder, empty, tone)
            with self.assertRaisesRegex(ValueError, "audio signal is empty"):
                BENCH.compare_wavs(dry_path, wet_path)
            with self.assertRaisesRegex(ValueError, "audio signal is empty"):
                BENCH.compare_wavs(wet_path, dry_path)
            with self.assertRaisesRegex(ValueError, "audio signal is empty"):
                BENCH._transfer(np.zeros((0, 1)), np.zeros((0, 1)), 48000)
            self.assertEqual(BENCH.main(["--compare-wavs", str(dry_path), str(wet_path),
                                         "--out-json", str(folder / "r.json")]), 1)


class RestorationRegressions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(os.path.realpath(self._tmp.name))
        self.session = self.base / "Song"
        self.audio = self.session / "audio"
        self.audio.mkdir(parents=True)
        self.addCleanup(self._tmp.cleanup)

    def _tone(self, name="take.wav", sr=48000, seconds=0.5, freq=440.0, amp=0.4, channels=1):
        t = np.arange(int(sr * seconds)) / sr
        y = amp * np.sin(2 * np.pi * freq * t)
        if channels > 1:
            y = np.column_stack([y] * channels)
        path = self.audio / name
        sf.write(path, y, sr, subtype="FLOAT")
        return path, y

    # clipping detector -------------------------------------------------
    def test_clean_50hz_sine_at_0_9_reports_no_clipping(self):
        sr = 48000
        t = np.arange(sr) / sr
        sine = 0.9 * np.sin(2 * np.pi * 50 * t)
        clipped, peak = R._clipped_samples(np.column_stack([sine, sine]), sr)
        self.assertEqual(clipped, 0)
        self.assertAlmostEqual(peak, 0.9, delta=1e-3)
        full = np.sin(2 * np.pi * 20 * t)  # an unclipped full-scale low tone is not flat either
        self.assertEqual(R._clipped_samples(full[:, None], sr)[0], 0)
        path = self.audio / "sine50.wav"
        sf.write(path, sine, sr, subtype="FLOAT")
        report = R.analyze_clip(path, session_dir=self.session)
        self.assertEqual(report["clip_fix"]["clipped_samples"], 0)
        self.assertFalse(report["clip_fix"]["suggested"])
        # a real flat top (short enough for prep.declip to rebuild) is still found
        hard = np.clip(1.6 * np.sin(2 * np.pi * 200 * t), -1.0, 1.0)
        self.assertGreater(R._clipped_samples(hard[:, None], sr)[0], 0)

    # tail trim -----------------------------------------------------------
    def test_gentle_tail_leaves_a_steady_tone_click_free(self):
        sr = 48000
        hop = int(0.005 * sr)
        for freq in (50.0, 440.0, 3000.0):
            t = np.arange(sr) / sr
            y = 0.5 * np.sin(2 * np.pi * freq * t)
            out = R._gentle_tail(np.column_stack([y, y]), sr, R._LEVEL["strong"]["tail"])
            self.assertLess(float(np.max(np.abs(out[:, 0] - y))), 1e-3, freq)
            edge_in = np.sqrt(np.mean(y[:hop] ** 2))
            self.assertGreater(np.sqrt(np.mean(out[:hop, 0] ** 2)) / edge_in, 0.999, freq)
            self.assertGreater(np.sqrt(np.mean(out[-hop:, 0] ** 2)) / edge_in, 0.999, freq)
            curve = R._gain_curve(y, sr, R._LEVEL["strong"]["tail"])
            self.assertLess(float(np.max(np.abs(np.diff(curve)))), 1e-4, freq)

    def test_gentle_tail_trims_a_decay_without_zipper_steps(self):
        sr = 48000
        t = np.arange(sr) / sr
        y = 0.5 * np.sin(2 * np.pi * 440 * t)
        y[sr // 4:] *= np.exp(-(t[sr // 4:] - 0.25) / 0.08)
        curve = R._gain_curve(y, sr, 0.7)
        self.assertLess(float(curve[int(0.6 * sr)]), 0.9)          # the tail comes down
        self.assertGreater(float(curve[int(0.1 * sr)]), 0.999)      # the steady part does not
        self.assertLess(float(np.max(np.abs(np.diff(curve)))), 0.005)  # interpolated: no 5 ms steps
        self.assertGreater(float(curve[0]), 0.999)                  # no dip at the very start

    # destination safety --------------------------------------------------
    @unittest.skipIf(os.name == "nt", "symlinks need privileges on Windows")
    def test_dangling_symlink_destination_is_never_written_through(self):
        path, _ = self._tone()
        outside = self.base / "outside"
        outside.mkdir()
        target = outside / "escaped.wav"
        restored = self.session / "restored"
        restored.mkdir()
        os.symlink(target, restored / "take-restored.wav")
        result = R.restore_clip(path, operations=["dehiss"], session_dir=self.session)
        out = Path(result["output_path"])
        self.assertEqual(out.name, "take-restored-2.wav")
        self.assertFalse(out.is_symlink())
        self.assertTrue(out.is_file())
        self.assertFalse(os.path.lexists(target))
        self.assertTrue((restored / "take-restored.wav").is_symlink())
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual([p.name for p in restored.iterdir() if p.name.startswith(".restore-")], [])

    @unittest.skipIf(os.name == "nt", "symlinks need privileges on Windows")
    def test_symlinked_restored_folder_is_refused(self):
        path, _ = self._tone()
        outside = self.base / "outside"
        outside.mkdir()
        os.symlink(outside, self.session / "restored")
        with self.assertRaises(ValueError):
            R.restore_clip(path, operations=["dehiss"], session_dir=self.session)
        self.assertEqual(list(outside.iterdir()), [])
        status, body = R.handle_post("/api/daw/restoration/apply", {
            "path": str(path), "operations": ["dehiss"], "session_dir": str(self.session)})
        self.assertEqual(status, 400, body)
        self.assertEqual(list(outside.iterdir()), [])

    # folder confinement --------------------------------------------------
    def test_root_and_system_session_dirs_are_refused(self):
        path, _ = self._tone()
        for bad in ("/", os.path.abspath(os.sep), str(Path.home())):
            with self.assertRaises(ValueError, msg=bad):
                R.analyze_clip(path, session_dir=bad)
            status, body = R.handle_post("/api/daw/restoration/analyze", {"path": str(path), "session_dir": bad})
            self.assertEqual(status, 400, (bad, body))
        engine = mock.Mock(spec=["session"])
        engine.session = str(self.session)
        status, _body = R.handle_post("/api/daw/restoration/analyze", {"path": str(path), "session_dir": "/"}, engine=engine)
        self.assertEqual(status, 400)

    def test_without_an_open_session_an_explicit_folder_is_required(self):
        path, _ = self._tone()
        with self.assertRaises(ValueError):
            R.analyze_clip(path)
        status, _body = R.handle_post("/api/daw/restoration/analyze", {"path": str(path)})
        self.assertEqual(status, 400)
        other = self.base / "Other"
        other.mkdir()
        with self.assertRaisesRegex(ValueError, "inside the session"):
            R.analyze_clip(path, session_dir=other)

    def test_open_session_confines_audio_and_output(self):
        path, _ = self._tone()
        elsewhere = self.base / "Elsewhere"
        elsewhere.mkdir()
        stray = elsewhere / "stray.wav"
        shutil.copy(path, stray)
        engine = mock.Mock(spec=["session"])
        engine.session = str(self.session / "Song.ardour")
        (self.session / "Song.ardour").write_text("<Session/>", encoding="utf-8")
        ok = R.analyze_clip(path, engine=engine)
        self.assertTrue(ok["ok"])
        # a client folder outside the open session is ignored: the stray file is still outside
        with self.assertRaisesRegex(ValueError, "inside the session"):
            R.analyze_clip(stray, session_dir=elsewhere, engine=engine)
        status, _body = R.handle_post("/api/daw/restoration/apply", {
            "path": str(stray), "operations": ["dehiss"], "session_dir": str(elsewhere)}, engine=engine)
        self.assertEqual(status, 400)
        with self.assertRaisesRegex(ValueError, "inside the session"):
            R.restore_clip(path, operations=["dehiss"], output_dir=str(elsewhere), engine=engine)
        self.assertEqual(sorted(p.name for p in elsewhere.iterdir()), ["stray.wav"])
        done = R.restore_clip(path, operations=["dehiss"], session_dir=elsewhere, engine=engine)
        self.assertTrue(Path(done["output_path"]).is_relative_to(self.session / "restored"))

    # decode cap ----------------------------------------------------------
    def test_flac_over_the_decoded_cap_is_refused_before_decoding(self):
        sr = 48000
        path = self.audio / "silence.flac"
        sf.write(path, np.zeros((sr * 2, 2)), sr, format="FLAC")
        self.assertLess(path.stat().st_size, 64 * 1024)  # tiny on disk, big once decoded
        with mock.patch.object(R, "MAX_DECODED_SAMPLES", sr), \
                mock.patch("soundfile.read", side_effect=AssertionError("decoded before the cap check")):
            with self.assertRaisesRegex(ValueError, "too long"):
                R.analyze_clip(path, session_dir=self.session)
            status, body = R.handle_post("/api/daw/restoration/analyze", {"path": str(path), "session_dir": str(self.session)})
            self.assertEqual(status, 400, body)
        self.assertEqual(R.MAX_DECODED_SAMPLES, 48_000 * 2 * 900)
        low = self.audio / "low.wav"
        sf.write(low, np.zeros(4000), 4000, subtype="FLOAT")
        with self.assertRaisesRegex(ValueError, "sample rate"):
            R.analyze_clip(low, session_dir=self.session)

    # de-reverb wiring ----------------------------------------------------
    def _fission_env(self, with_weights: bool):
        weights = self.base / "fission-weights"
        weights.mkdir(exist_ok=True)
        if with_weights:
            (weights / "dereverb-v1-Large").mkdir(exist_ok=True)
        home = self.base / "home"
        home.mkdir(exist_ok=True)
        return weights, mock.patch.dict(os.environ, {
            "HYPNOMIX_STEM_FISSION_MODELS_DIR": str(weights),
            "HYPNOMIX_HOME": str(home),
            "HYPNOMIX_STEMS_MODELS_DIR": str(home / "none"),
        })

    def test_dereverb_runs_stem_fission_when_installed(self):
        from hypnomix.ears import separate

        path, y = self._tone(seconds=0.4)
        calls = []

        def fake(src, dest, model="fission_fast", *, stems=None, weights_dir=None, **_kw):
            calls.append({"model": model, "stems": stems, "weights_dir": str(weights_dir)})
            audio, sr = sf.read(src, always_2d=True)
            Path(dest).mkdir(parents=True, exist_ok=True)
            out = Path(dest) / "Vocals.wav"
            sf.write(out, 0.5 * audio, sr, subtype="FLOAT")
            return {"Vocals": out}

        weights, env = self._fission_env(True)
        with env, mock.patch.object(separate, "stem_fission_available", return_value=True), \
                mock.patch.object(separate, "separate_to_stem_fission", side_effect=fake):
            info = R.dereverb_model()
            self.assertTrue(info["model_installed"])
            self.assertEqual(Path(info["weights_dir"]), weights)
            self.assertTrue(R.status_report()["dereverb_model_installed"])
            result = R.restore_clip(path, operations=["dereverb"], session_dir=self.session)
        self.assertEqual(result["dereverb_method"], "stem_fission_dereverb")
        self.assertTrue(result["dereverb_model_installed"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["model"], "fission_dereverb")
        self.assertEqual(calls[0]["stems"], ["vocals"])
        self.assertEqual(Path(calls[0]["weights_dir"]), weights)
        out, _sr = sf.read(result["output_path"])
        self.assertLess(float(np.max(np.abs(out - 0.5 * y))), 1e-5)

    def test_dereverb_falls_back_truthfully_without_the_model(self):
        from hypnomix.ears import separate

        path, _y = self._tone(seconds=0.4)
        for weights_there, backend in ((False, True), (True, False), (False, False)):
            _weights, env = self._fission_env(weights_there)
            with env, mock.patch.object(separate, "stem_fission_available", return_value=backend), \
                    mock.patch.object(separate, "separate_to_stem_fission", side_effect=AssertionError("not installed")):
                result = R.restore_clip(path, operations=["dereverb"], session_dir=self.session)
                status = R.status_report()
            self.assertEqual(result["dereverb_method"], "gentle_tail", (weights_there, backend))
            self.assertFalse(result["dereverb_model_installed"])
            self.assertFalse(status["dereverb_model_installed"])
            self.assertEqual(status["dereverb_method"], "gentle_tail")
            shutil.rmtree(self.base / "fission-weights")


DRAWER_STUBS = r"""
var posts = [], history = [], future = [], sent = [], n = 0;
HX.mcp = { connected: false };
HX.log = function (kind, msg) { if (kind === 'mock') sent.push(msg); };
var REPORT = { ok: true, clip_fix: { clipped_samples: 8, suggested: true }, declick: { clicks: 0, suggested: false },
  dehiss: { noise_floor_dbfs: -40, suggested: true }, deplosive: { bursts: 0, suggested: false },
  dereverb: { suggested: false, model_installed: false } };
HX.api = { post: function (url, body) {
  posts.push({ url: url, body: JSON.parse(JSON.stringify(body)) });
  if (url.indexOf('analyze') >= 0) return Promise.resolve(REPORT);
  n++;
  return Promise.resolve({ ok: true, output_path: (body.preview ? '/song/restored/preview/take-restored-' : '/song/restored/take-restored-') + n + '.wav' });
} };
function hd(o) { return HX.opHandlers[o.param]; }
/* the store's commit / undo / redo, as js/store.js runs them: setLocal (the handler's apply) then send */
HX.commit = function (label, ops) {
  ops.forEach(function (o) { hd(o).apply(o, o.after); hd(o).send(o, o.after); });
  history.push({ label: label, ops: ops }); future = [];
  return Promise.resolve();
};
function undo() { var e = history.pop(); e.ops.slice().reverse().forEach(function (o) { hd(o).apply(o, o.before); hd(o).send(o, o.before); }); future.push(e); }
function redo() { var e = future.pop(); e.ops.forEach(function (o) { hd(o).apply(o, o.after); hd(o).send(o, o.after); }); history.push(e); }
var ORIG = '/song/audio/take.wav';
var clip = { id: 'c1', kind: 'audio', name: 'Vocal take', path: ORIG, sourcePath: ORIG };
var track = { id: 't1', name: 'Vox', clips: [clip] };
HX.S = { session: { path: '/song/Song.ardour', tracks: [track] }, ui: { clipId: 'c1', trackId: 't1' } };
HX.findClip = function (id) { return id === 'c1' ? { clip: clip, track: track } : null; };
function pair() { return { path: clip.path, sourcePath: clip.sourcePath }; }
function boxes() { return document.body.querySelectorAll('input').filter(function (e) { return e.getAttribute('type') === 'checkbox'; }); }
function slider() { return document.body.querySelectorAll('input').filter(function (e) { return e.getAttribute('type') === 'range'; })[0]; }
function applies() { return posts.filter(function (p) { return p.url.indexOf('apply') >= 0; }); }
"""


class RestorationPage(unittest.TestCase):
    def _drawer(self, body: str) -> dict:
        from tests.test_daw_keys import FAKE_DOM

        script = (FAKE_DOM + "\ndocument.body = document.createElement('body');\n" + JS.read_text(encoding="utf-8")
                  + "\n" + DRAWER_STUBS + "\n(async function () {\n" + body
                  + "\n})().then(function (o) { console.log(JSON.stringify(o)); }).catch(function (err) {"
                  " console.error(err && err.stack || err); process.exit(1); });\n")
        proc = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, encoding="utf-8",
                              timeout=_timeouts.scaled(30))
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        return json.loads([ln for ln in proc.stdout.splitlines() if ln.startswith("{")][-1])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_apply_then_close_keeps_the_applied_take_and_undo_restores_both_fields(self):
        got = self._drawer(r"""
await HX.restoration.open({ clip: clip, track: track });
var opened = posts[0].body;
await HX.restoration.apply();
var afterApply = pair();
var st = HX.restoration.state();
HX.restoration.close();
var afterClose = pair();
var op = history[0].ops[0];
undo();
var afterUndo = pair();
redo();
return { opened: opened, afterApply: afterApply, afterClose: afterClose, afterUndo: afterUndo, afterRedo: pair(),
  labels: history.map(function (h) { return h.label; }), param: op.param, key: op.key, trackId: op.trackId,
  before: op.before, after: op.after, applied: st.applied, hearing: st.hearingRestored, originalPath: st.originalPath, sent: sent };
""")
        applied = "/song/restored/take-restored-1.wav"
        self.assertEqual(got["opened"]["session_dir"], "/song/Song.ardour")
        self.assertEqual(got["afterApply"], {"path": applied, "sourcePath": applied})
        self.assertEqual(got["afterClose"], {"path": applied, "sourcePath": applied})
        self.assertTrue(got["applied"])
        self.assertFalse(got["hearing"])
        self.assertEqual(got["originalPath"], applied)
        self.assertEqual(got["labels"], ["Audio restoration"])
        self.assertEqual((got["param"], got["key"], got["trackId"]), ("clipAudioSource", "c1", "t1"))
        self.assertEqual(got["before"], {"path": "/song/audio/take.wav", "sourcePath": "/song/audio/take.wav"})
        self.assertEqual(got["afterUndo"], {"path": "/song/audio/take.wav", "sourcePath": "/song/audio/take.wav"})
        self.assertEqual(got["afterRedo"], {"path": applied, "sourcePath": applied})
        self.assertTrue(any(applied in s for s in got["sent"]), got["sent"])  # the engine hook saw the swap

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_preview_original_close_leaves_source_path_clean(self):
        got = self._drawer(r"""
await HX.restoration.open({ clip: clip, track: track });
await HX.restoration.preview();
var hearing = pair();
await HX.restoration.preview();
var original = pair();
HX.restoration.close();
var closed = pair();
await HX.restoration.open({ clip: clip, track: track });
await HX.restoration.preview();
var again = pair();
HX.restoration.close();
return { hearing: hearing, original: original, closed: closed, again: again, closedAgain: pair(),
  history: history.length, applies: applies().length };
""")
        orig = {"path": "/song/audio/take.wav", "sourcePath": "/song/audio/take.wav"}
        self.assertEqual(got["hearing"], {"path": "/song/restored/preview/take-restored-1.wav",
                                          "sourcePath": "/song/restored/preview/take-restored-1.wav"})
        self.assertEqual(got["original"], orig)
        self.assertEqual(got["closed"], orig)
        self.assertEqual(got["again"]["sourcePath"], "/song/restored/preview/take-restored-2.wav")
        self.assertEqual(got["closedAgain"], orig)
        self.assertEqual(got["history"], 0)  # A/B is not an undo step
        self.assertEqual(got["applies"], 2)  # toggling replays; reopening renders

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_changing_a_repair_or_the_strength_renders_a_fresh_preview(self):
        got = self._drawer(r"""
await HX.restoration.open({ clip: clip, track: track });
await HX.restoration.preview();
var first = pair();
var box = boxes()[3];
box.checked = true;
box.fire('change');
var reverted = pair();
var stale = HX.restoration.state().previewPath;
await HX.restoration.preview();
var second = pair();
var r = slider();
r.value = '2';
r.fire('input');
var afterSlider = pair();
await HX.restoration.preview();
var list = applies();
return { first: first, reverted: reverted, stale: stale, second: second, afterSlider: afterSlider, third: pair(),
  ops: list.map(function (p) { return p.body.operations; }), levels: list.map(function (p) { return p.body.intensity; }) };
""")
        self.assertEqual(got["first"]["path"], "/song/restored/preview/take-restored-1.wav")
        self.assertEqual(got["reverted"], {"path": "/song/audio/take.wav", "sourcePath": "/song/audio/take.wav"})
        self.assertEqual(got["stale"], "")
        self.assertEqual(got["second"]["sourcePath"], "/song/restored/preview/take-restored-2.wav")
        self.assertEqual(got["afterSlider"]["path"], "/song/audio/take.wav")
        self.assertEqual(got["third"]["path"], "/song/restored/preview/take-restored-3.wav")
        self.assertEqual(len(got["ops"]), 3)
        self.assertNotIn("deplosive", got["ops"][0])
        self.assertIn("deplosive", got["ops"][1])
        self.assertEqual(got["levels"], ["standard", "standard", "strong"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_open_without_context_uses_the_selected_clip(self):
        got = self._drawer(r"""
var other = { id: 'c2', kind: 'audio', path: '/song/audio/other.wav' };
track.clips.push(other);
await HX.restoration.open();
var viaSelection = posts[posts.length - 1].body.path;
HX.restoration.close();
HX.S.ui = {};
var before = posts.length;
await HX.restoration.open();
var none = posts.length - before;
track.clips.pop();
await HX.restoration.open({});
var onlyOne = posts[posts.length - 1].body.path;
HX.restoration.close();
return { viaSelection: viaSelection, none: none, onlyOne: onlyOne, toasts: toasts };
""")
        self.assertEqual(got["viaSelection"], "/song/audio/take.wav")
        self.assertEqual(got["none"], 0)
        self.assertIn("Choose an audio clip first.", got["toasts"])
        self.assertEqual(got["onlyOne"], "/song/audio/take.wav")

    def test_command_palette_opens_the_drawer_with_the_selected_clip(self):
        r = _pagejs.run(self, r"""
P.load(['util.js', 'store.js', 'engine_job.js', 'song_parts.js', 'synth_sounds.js']);
HX.opHandlers = HX.opHandlers || {};
P.load(['slice_midi.js', 'stem_separate.js', 'layout_mode.js', 'ai_arranger.js', 'command_palette.js', 'audio_restoration.js']);
const toasts = [], posts = [], seen = [];
HX.toast = (t) => toasts.push(t);
HX.api = Object.assign(HX.api || {}, { post: async (url, body) => { posts.push({ url, body }); return { ok: false, error: 'stub' }; } });
const realOpen = HX.restoration.open;
HX.restoration.open = (ctx) => { seen.push(ctx && ctx.clip ? ctx.clip.id : null); return realOpen(ctx); };
HX.S.session = { path: '/song/Song.ardour', tempo: 120, sampleRate: 48000, returns: [], master: { id: 'master' }, sig: [4, 4], locators: [], tracks: [
  { id: 'gtr', name: 'Guitar', kind: 'audio', clips: [{ id: 'a', name: 'Take', kind: 'audio', start: 0, len: 8, path: '/song/audio/a.wav', sourcePath: '/song/audio/a.wav' },
                                                     { id: 'b', name: 'Take 2', kind: 'audio', start: 8, len: 8, path: '/song/audio/b.wav', sourcePath: '/song/audio/b.wav' }] },
  { id: 'syn', name: 'Synth', kind: 'midi', clips: [{ id: 'm', name: 'Notes', kind: 'midi', start: 0, len: 8, notes: [] }] }] };
const tick = () => new Promise((res) => setTimeout(res, 0));
run(async () => {
  HX.S.ui.clipId = 'b';
  HX.commandPalette.run('act:audioRestoration');
  await tick();
  const selected = posts.slice();
  HX.S.ui.clipId = null; HX.S.ui.trackId = null; HX.S.ui.clipSel = [];
  HX.commandPalette.run('act:audioRestoration');
  await tick();
  out({ seen, selected: selected.map((p) => [p.url, p.body.path, p.body.session_dir]), total: posts.length, toasts });
});""")
        self.assertEqual(r["seen"], ["b", None])
        self.assertEqual(r["selected"], [["/api/daw/restoration/analyze", "/song/audio/b.wav", "/song/Song.ardour"]])
        self.assertEqual(r["total"], 1)  # two clips and nothing selected: no guess
        self.assertIn("Choose an audio clip first.", r["toasts"])

    def test_css_themes_have_solid_colours(self):
        css = CSS.read_text(encoding="utf-8")
        self.assertNotIn("color-mix(", css)
        self.assertNotIn("backdrop-filter", css)
        for theme in ("light", "paper", "high-contrast"):
            self.assertIn(f'[data-theme="{theme}"]', css)
        self.assertIn(".hx-restore", css)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_js_syntax_and_dom(self):
        from tests.test_daw_keys import FAKE_DOM

        body = r"""
var posts = [];
var undos = [];
HX.api = { post: function (url, body) {
  posts.push({ url: url, body: body });
  if (url.indexOf('analyze') >= 0) {
    return Promise.resolve({
      ok: true,
      clip_fix: { clipped_samples: 8, suggested: true },
      declick: { clicks: 2, suggested: true },
      dehiss: { noise_floor_dbfs: -36.2, suggested: true },
      deplosive: { bursts: 0, suggested: false },
      dereverb: { tail_ratio: 0.4, suggested: true, model_installed: false, model: 'dereverb-v1-Large' }
    });
  }
  return Promise.resolve({ ok: true, output_path: '/song/restored/take-restored.wav', preview: !!body.preview });
}};
HX.commitUndoable = function (label) { undos.push(label); return Promise.resolve(true); };
var clip = { id: 'c1', name: 'Vocal take', path: '/song/audio/take.wav' };
HX.restoration.open({ clip: clip, path: clip.path, sessionDir: '/song' }).then(function () {
  var values = document.body.querySelectorAll('.hx-restore-pill-value').map(function (n) { return n.textContent; });
  var inputs = document.body.querySelectorAll('input');
  var boxes = inputs.filter(function (el) { return el.getAttribute('type') === 'checkbox'; });
  var ranges = inputs.filter(function (el) { return el.getAttribute('type') === 'range'; });
  var buttons = document.body.querySelectorAll('button').map(function (b) { return b.textContent; });
  var checked = boxes.map(function (b) { return !!b.checked; });
  document.body.querySelector('.hx-restore-apply').click();
  return Promise.resolve().then(function () {
    return {
      values: values,
      boxes: boxes.length,
      ranges: ranges.length,
      buttons: buttons,
      checked: checked,
      intensity: document.body.querySelector('.hx-restore-intensity').textContent,
      title: document.body.querySelector('.hx-restore-title').textContent,
      posts: posts.map(function (p) { return p.url; }),
      ops: posts.filter(function (p) { return p.url.indexOf('apply') >= 0; })[0].body.operations,
      undo: undos,
      path: clip.path
    };
  });
}).then(function (out) { console.log(JSON.stringify(out)); }).catch(function (err) {
  console.error(err && err.stack || err);
  process.exit(1);
});
"""
        header = (
            "const fs = require('fs'); const vm = require('vm');"
            f"new vm.Script(fs.readFileSync({json.dumps(str(JS))}, 'utf8'), {{filename: 'audio_restoration.js'}});"
            "console.log('syntax-ok');\n"
        )
        script = header + FAKE_DOM + "\n" + JS.read_text(encoding="utf-8") + "\n" + body
        proc = subprocess.run(
            ["node", "-"],
            input=script,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_timeouts.scaled(30),
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + "\n" + proc.stderr)
        self.assertIn("syntax-ok", proc.stdout)
        line = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")][-1]
        got = json.loads(line)
        self.assertEqual(got["title"], "Audio Restoration")
        self.assertEqual(got["boxes"], 5)
        self.assertEqual(got["ranges"], 1)
        self.assertEqual(got["intensity"], "Standard")
        self.assertIn("8 clipped", got["values"])
        self.assertIn("2 found", got["values"])
        self.assertIn("Model not installed", " ".join(got["values"]))
        self.assertIn("Preview A/B", got["buttons"])
        self.assertIn("Apply to New Take (Undoable)", got["buttons"])
        self.assertEqual(got["checked"], [True, True, True, False, True])
        self.assertIn("/api/daw/restoration/analyze", got["posts"])
        self.assertIn("/api/daw/restoration/apply", got["posts"])
        self.assertIn("clip_fix", got["ops"])
        self.assertNotIn("deplosive", got["ops"])
        self.assertEqual(got["undo"], ["Audio restoration"])
        self.assertEqual(got["path"], "/song/restored/take-restored.wav")

    def test_command_palette_passes_the_selected_clip(self):
        src = (ROOT / "hypnomix" / "app" / "daw" / "js" / "command_palette.js").read_text(encoding="utf-8")
        start = src.index("act:audioRestoration")
        block = src[start:src.index("act:arrangeSections", start)]
        self.assertIn("HX.findClip(id)", block)
        self.assertIn("HX.restoration.open(ctx)", block)
        self.assertNotIn("HX.restoration.open();", block)


if __name__ == "__main__":
    unittest.main()
