"""Tests for Track W1: PhaseIt v1.0 Apache-2.0 ONNX inference & beat-grid integration."""
from __future__ import annotations

import hashlib
import io
import math
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix import extras as X
from hypnomix.session import phaseit_grid as PG

ROOT = Path(__file__).resolve().parents[1]


def _synth_oscillators(
    bpm: float,
    meter: int,
    duration_s: float,
    fps: float = PG.DEFAULT_FPS,
) -> tuple[np.ndarray, np.ndarray]:
    """Build synthetic unit-circle beat and bar complex oscillators at constant tempo."""
    n = int(round(duration_s * fps))
    t = np.arange(n, dtype=np.float64) / fps
    beat_hz = bpm / 60.0
    phase_beat = 2.0 * math.pi * beat_hz * t
    phase_bar = 2.0 * math.pi * (beat_hz / float(meter)) * t
    z1 = np.exp(1j * phase_beat).astype(np.complex64)
    z_bar = np.exp(1j * phase_bar).astype(np.complex64)
    return z1, z_bar


class _FakeOrtOutput:
    def __init__(self, name: str):
        self.name = name


class _FakeResp:
    def __init__(self, data: bytes):
        self._bio = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data))}

    def read(self, n: int = -1) -> bytes:
        return self._bio.read(n)

    def __enter__(self) -> "_FakeResp":
        return self

    def __exit__(self, *args) -> bool:
        return False


class TestNormalizeWaveform(unittest.TestCase):
    def test_silence_empty_and_nonfinite(self):
        self.assertEqual(PG.normalize_waveform(np.zeros(0, dtype=np.float32)).size, 0)
        zeros = PG.normalize_waveform(np.zeros(1024, dtype=np.float32))
        self.assertEqual(zeros.dtype, np.float32)
        self.assertTrue(np.all(zeros == 0.0))

        weird = np.array([np.nan, np.inf, -np.inf, 0.0], dtype=np.float32)
        out = PG.normalize_waveform(weird)
        self.assertTrue(np.isfinite(out).all())
        self.assertTrue(np.all(out == 0.0))

    def test_active_region_rms_target_and_gain_cap(self):
        sr = PG.SAMPLE_RATE
        t = np.arange(sr, dtype=np.float32) / sr
        tone = 0.08 * np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
        # Pad with 2 seconds of silence on each side; active-region RMS must ignore silence
        padded = np.concatenate([np.zeros(sr * 2, dtype=np.float32), tone, np.zeros(sr * 2, dtype=np.float32)])
        normed = PG.normalize_waveform(padded)
        self.assertEqual(normed.dtype, np.float32)

        active = normed[sr * 2 : sr * 3]
        active_rms = float(np.sqrt(np.mean(active.astype(np.float64) ** 2)))
        expected_rms = 10.0 ** (PG.TARGET_RMS_DB / 20.0)
        self.assertAlmostEqual(active_rms, expected_rms, places=2)

        # Very quiet signal must hit the 30.0x gain cap rather than blowing up noise
        tiny = 1e-4 * np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
        capped = PG.normalize_waveform(tiny)
        self.assertAlmostEqual(float(np.max(np.abs(capped))), 30.0 * 1e-4, places=5)

    def test_soft_clip_ceiling_at_or_below_one(self):
        # High-crest signal: low active RMS + huge spikes -> gain drives spikes way above 0.98
        x = np.full(4000, 0.02, dtype=np.float32)
        x[100] = 2.0
        x[200] = -3.5
        y = PG.normalize_waveform(x)
        self.assertTrue(np.isfinite(y).all())
        self.assertLessEqual(float(np.max(np.abs(y))), 1.0)
        self.assertGreater(float(y[100]), 0.98)
        self.assertLess(float(y[200]), -0.98)


class TestExtractMultiresMel(unittest.TestCase):
    def test_shape_dtype_finiteness_and_non_negativity(self):
        sr = PG.SAMPLE_RATE
        t = np.arange(sr * 2, dtype=np.float32) / sr
        wav = (0.25 * np.sin(2.0 * np.pi * 220.0 * t) + 0.15 * np.sin(2.0 * np.pi * 880.0 * t)).astype(np.float32)
        mel = PG.extract_multires_mel(wav, sr=sr)
        self.assertEqual(mel.dtype, np.float32)
        self.assertEqual(mel.ndim, 3)
        self.assertEqual(mel.shape[:2], (2, PG.N_MELS))
        # 2.0 s at 50 fps -> 101 frames (1 + 44100 // 441)
        self.assertEqual(mel.shape[2], 1 + (sr * 2) // PG.HOP_LENGTH)
        self.assertTrue(np.isfinite(mel).all())
        self.assertGreaterEqual(float(np.min(mel)), 0.0)
        self.assertGreater(float(np.max(mel)), 0.5)

    def test_resampling_from_44100_and_stereo_downmix(self):
        sr = 44100
        dur = 2.0
        t = np.arange(int(sr * dur), dtype=np.float32) / sr
        left = 0.2 * np.sin(2.0 * np.pi * 330.0 * t)
        right = 0.2 * np.sin(2.0 * np.pi * 660.0 * t)
        stereo = np.stack([left, right], axis=1).astype(np.float32)

        mel = PG.extract_multires_mel(stereo, sr=sr)
        self.assertEqual(mel.dtype, np.float32)
        self.assertEqual(mel.shape[:2], (2, PG.N_MELS))
        expected_frames = 1 + int(round(dur * PG.SAMPLE_RATE)) // PG.HOP_LENGTH
        self.assertAlmostEqual(mel.shape[2], expected_frames, delta=1)
        self.assertTrue(np.isfinite(mel).all())
        self.assertGreaterEqual(float(np.min(mel)), 0.0)

    def test_short_signal_zero_pads_cleanly(self):
        tiny = np.linspace(-0.2, 0.2, 128, dtype=np.float32)
        mel = PG.extract_multires_mel(tiny, sr=PG.SAMPLE_RATE)
        self.assertEqual(mel.shape[:2], (2, PG.N_MELS))
        self.assertGreaterEqual(mel.shape[2], 1)
        self.assertTrue(np.isfinite(mel).all())


class TestDecodePhaseOscillators(unittest.TestCase):
    def test_meters_4_4_3_4_5_4_and_7_8(self):
        cases = [
            (120.0, 4, 2),  # METER_CLASSES[2] == 4
            (96.0, 3, 1),   # METER_CLASSES[1] == 3
            (110.0, 5, 3),  # METER_CLASSES[3] == 5
            (140.0, 7, 5),  # METER_CLASSES[5] == 7 (e.g. 7/8 pulse)
        ]
        for bpm, meter, cls_idx in cases:
            with self.subTest(bpm=bpm, meter=meter):
                z1, z_bar = _synth_oscillators(bpm=bpm, meter=meter, duration_s=12.0)
                logits = np.full((z1.size, len(PG.METER_CLASSES)), -3.0, dtype=np.float32)
                logits[:, cls_idx] = 5.0
                grid = PG.decode_phase_oscillators(z1, z_bar, meter_logits=logits)
                self.assertEqual(grid.meter, meter)
                self.assertGreater(grid.meter_confidence, 0.95)
                self.assertAlmostEqual(grid.bpm_median, bpm, delta=0.5)
                self.assertGreaterEqual(len(grid.beats), 15)
                self.assertGreaterEqual(len(grid.downbeats), 2)
                for b_bpm in grid.bar_bpms:
                    self.assertAlmostEqual(b_bpm, bpm, delta=0.8)

                # Also test inference without meter_logits (beat/bar ratio fallback)
                grid_no_logits = PG.decode_phase_oscillators(z1, z_bar, meter_logits=None)
                self.assertEqual(grid_no_logits.meter, meter)
                self.assertAlmostEqual(grid_no_logits.bpm_median, bpm, delta=0.5)

    def test_tempo_ramp_tracks_increasing_bar_bpms(self):
        fps = PG.DEFAULT_FPS
        dur = 16.0
        n = int(dur * fps)
        t = np.arange(n, dtype=np.float64) / fps
        # Linear tempo ramp from 90 BPM to 150 BPM: integral of (90 + 60*(t/dur))/60 dt
        beats_cum = (90.0 * t + 0.5 * (60.0 / dur) * (t ** 2)) / 60.0
        z1 = np.exp(1j * 2.0 * math.pi * beats_cum).astype(np.complex64)
        z_bar = np.exp(1j * 2.0 * math.pi * (beats_cum / 4.0)).astype(np.complex64)
        logits = np.zeros((n, len(PG.METER_CLASSES)), dtype=np.float32)
        logits[:, 2] = 6.0  # 4/4

        grid = PG.decode_phase_oscillators(z1, z_bar, meter_logits=logits, fps=fps)
        self.assertEqual(grid.meter, 4)
        self.assertGreaterEqual(len(grid.bar_bpms), 5)
        # Every consecutive bar BPM should strictly increase along the ramp
        for earlier, later in zip(grid.bar_bpms, grid.bar_bpms[1:]):
            self.assertLess(earlier, later)
        self.assertLess(grid.bar_bpms[0], 110.0)
        self.assertGreater(grid.bar_bpms[-1], 130.0)

    def test_short_and_empty_arrays(self):
        for arr in (np.array([], dtype=np.complex64), np.array([1.0 + 0j], dtype=np.complex64), np.zeros(20, dtype=np.complex64)):
            grid = PG.decode_phase_oscillators(arr, arr)
            self.assertEqual(grid.beats, [])
            self.assertEqual(grid.downbeats, [])
            self.assertEqual(grid.bpm_median, 0.0)
            self.assertEqual(grid.bar_bpms, [])
            self.assertEqual(grid.backend, "phaseit")


class TestAnalyzeAudio(unittest.TestCase):
    def _write_test_wav(self, path: Path, duration_s: float = 8.0, sr: int = 44100) -> None:
        t = np.arange(int(duration_s * sr), dtype=np.float32) / sr
        left = 0.25 * np.sin(2.0 * np.pi * 220.0 * t)
        right = 0.25 * np.sin(2.0 * np.pi * 440.0 * t)
        sf.write(str(path), np.stack([left, right], axis=1), sr, subtype="PCM_16")

    def test_end_to_end_with_mocked_10_tensor_onnx_session(self):
        captured: dict = {}

        class _FakeInferenceSession:
            def __init__(self, model_path: str, providers=None):
                captured["model_path"] = model_path
                captured["providers"] = list(providers or [])
                self._names = [
                    "phase_beat",
                    "phase_bar",
                    "phase_2bar",
                    "phase_4bar",
                    "phase_half",
                    "beat_logit",
                    "downbeat_logit",
                    "meter_logit",
                    "log_tempo",
                    "tempo_logit",
                ]

            def get_outputs(self):
                return [_FakeOrtOutput(n) for n in self._names]

            def run(self, output_names, feed_dict):
                mel = feed_dict["mel"]
                captured["mel_shape"] = mel.shape
                captured["mel_dtype"] = mel.dtype
                captured["output_names"] = list(output_names)
                t_len = mel.shape[3]
                dur_s = t_len / PG.DEFAULT_FPS
                z1, z_bar = _synth_oscillators(bpm=128.0, meter=5, duration_s=dur_s)
                z1 = z1[:t_len]
                z_bar = z_bar[:t_len]
                pb = np.stack([z1.real, z1.imag], axis=0)[np.newaxis, :, :].astype(np.float32)
                pbar = np.stack([z_bar.real, z_bar.imag], axis=0)[np.newaxis, :, :].astype(np.float32)
                meter_logit = np.full((1, 7, t_len), -4.0, dtype=np.float32)
                meter_logit[:, 3, :] = 6.0  # class 3 -> meter 5
                log_tempo = np.full((1, t_len), math.log(128.0 / 60.0), dtype=np.float32)
                beat_logit = np.full((1, t_len), -2.0, dtype=np.float32)
                beat_logit[:, ::25] = 4.0
                zeros_2 = np.zeros((1, 2, t_len), dtype=np.float32)
                zeros_1 = np.zeros((1, t_len), dtype=np.float32)
                by_name = {
                    "phase_beat": pb,
                    "phase_bar": pbar,
                    "phase_2bar": zeros_2,
                    "phase_4bar": zeros_2,
                    "phase_half": zeros_2,
                    "beat_logit": beat_logit,
                    "downbeat_logit": zeros_1,
                    "meter_logit": meter_logit,
                    "log_tempo": log_tempo,
                    "tempo_logit": zeros_1,
                }
                return [by_name[n] for n in output_names]

        fake_ort = types.ModuleType("onnxruntime")
        fake_ort.InferenceSession = _FakeInferenceSession

        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            wav_p = td_p / "song.wav"
            model_p = td_p / "phaseit.onnx"
            self._write_test_wav(wav_p, duration_s=8.0, sr=44100)
            model_p.write_bytes(b"ONNX" * 512)

            with mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}):
                grid = PG.analyze_audio(wav_p, model_path=model_p, providers=["CPUExecutionProvider"])

        self.assertEqual(captured["providers"], ["CPUExecutionProvider"])
        self.assertEqual(captured["mel_shape"][:3], (1, 2, PG.N_MELS))
        self.assertEqual(captured["mel_dtype"], np.float32)
        self.assertEqual(len(captured["output_names"]), 10)
        self.assertEqual(grid.meter, 5)
        self.assertGreater(grid.meter_confidence, 0.99)
        self.assertAlmostEqual(grid.bpm_median, 128.0, delta=0.5)
        self.assertTrue(any("log_tempo_bpm=128.00" in n for n in grid.notes))
        self.assertTrue(any("beat_logit_peak=" in n for n in grid.notes))

        tmap = grid.to_tempo_map()
        self.assertEqual(
            set(tmap.keys()),
            {"bpm", "meter", "beats", "downbeats", "bar_bpms", "meter_confidence", "backend"},
        )
        self.assertEqual(tmap["backend"], "phaseit")
        self.assertEqual(tmap["meter"], 5)
        self.assertAlmostEqual(tmap["bpm"], grid.bpm_median)

    def test_log_tempo_fallback_when_oscillator_has_no_crossings(self):
        class _FlatSession:
            def __init__(self, model_path: str, providers=None):
                pass

            def get_outputs(self):
                return [_FakeOrtOutput(n) for n in ("phase_beat", "phase_bar", "meter_logit", "log_tempo")]

            def run(self, output_names, feed_dict):
                t_len = feed_dict["mel"].shape[3]
                flat = np.zeros((1, 2, t_len), dtype=np.float32)
                ml = np.zeros((1, 7, t_len), dtype=np.float32)
                ml[:, 2, :] = 5.0
                lt = np.full((1, t_len), math.log(112.5 / 60.0), dtype=np.float32)
                return [flat, flat, ml, lt]

        fake_ort = types.ModuleType("onnxruntime")
        fake_ort.InferenceSession = _FlatSession

        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            wav_p = td_p / "short.wav"
            model_p = td_p / "phaseit.onnx"
            self._write_test_wav(wav_p, duration_s=1.0, sr=22050)
            model_p.write_bytes(b"ONNX" * 512)
            with mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}):
                grid = PG.analyze_audio(wav_p, model_path=model_p)

        self.assertEqual(grid.bpm_median, 112.5)
        self.assertIn("bpm fallback from log_tempo", grid.notes)

    def test_missing_onnxruntime_and_missing_model_raise_runtime_error_without_network(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            wav_p = td_p / "song.wav"
            self._write_test_wav(wav_p, duration_s=1.0, sr=22050)

            with mock.patch.dict(sys.modules, {"onnxruntime": None}), \
                    mock.patch.object(PG.urllib.request, "urlopen", side_effect=AssertionError("network must not be called")):
                with self.assertRaises(RuntimeError) as ctx:
                    PG.analyze_audio(wav_p, model_path=td_p / "phaseit.onnx")
                self.assertIn("onnxruntime", str(ctx.exception))

            fake_ort = types.ModuleType("onnxruntime")
            with mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}), \
                    mock.patch.object(PG.urllib.request, "urlopen", side_effect=AssertionError("network must not be called")):
                with self.assertRaises(RuntimeError) as ctx:
                    PG.analyze_audio(wav_p, model_path=td_p / "missing.onnx")
                self.assertIn("download_phaseit_model", str(ctx.exception))


class TestDownloadAndReadiness(unittest.TestCase):
    def test_download_atomic_write_and_sha256_pass(self):
        payload = b"PHASEIT-ONNX-TEST-BYTES" * 128
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            with mock.patch.object(PG, "PHASEIT_ONNX_SHA256", digest), \
                    mock.patch.object(PG.urllib.request, "urlopen", return_value=_FakeResp(payload)):
                out = PG.download_phaseit_model(dest_dir=td_p, verify_sha256=True)
            self.assertEqual(out, td_p / "phaseit.onnx")
            self.assertEqual(out.read_bytes(), payload)
            # No leftover partial temp files
            self.assertEqual(list(td_p.glob("*.partial")), [])

    def test_v100_pin_nan_meter_sr_cap_and_symlink_download_refusal(self):
        self.assertIn("/resolve/v1.0.0/phaseit.onnx", PG.PHASEIT_ONNX_URL)
        with self.assertRaises(ValueError):
            PG.extract_multires_mel(np.zeros(64, dtype=np.float32), sr=1)
        z1, z_bar = _synth_oscillators(bpm=120.0, meter=4, duration_s=4.0)
        nan_logits = np.full((len(z1), 7), np.nan, dtype=np.float32)
        grid = PG.decode_phase_oscillators(z1, z_bar, meter_logits=nan_logits)
        self.assertEqual(grid.meter, 4)
        self.assertEqual(grid.meter_confidence, 0.0)
        self.assertTrue(math.isfinite(grid.meter_confidence))
        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            target = td_p / "other.bin"
            target.write_bytes(b"keep")
            (td_p / "phaseit.onnx").symlink_to(target)
            with self.assertRaises(ValueError):
                PG.download_phaseit_model(dest_dir=td_p)
            self.assertEqual(target.read_bytes(), b"keep")

    def test_download_sha256_mismatch_rejects_and_cleans_up(self):
        payload = b"CORRUPTED-BYTES"
        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            with mock.patch.object(PG.urllib.request, "urlopen", return_value=_FakeResp(payload)):
                with self.assertRaises(ValueError) as ctx:
                    PG.download_phaseit_model(dest_dir=td_p, verify_sha256=True)
            self.assertIn("SHA-256 mismatch", str(ctx.exception))
            self.assertFalse((td_p / "phaseit.onnx").exists())
            self.assertEqual(list(td_p.iterdir()), [])

    def test_phaseit_available_zero_network_and_extras_metadata(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-phaseit-") as td:
            td_p = Path(td)
            fake_ort = types.ModuleType("onnxruntime")
            with mock.patch.dict("os.environ", {"HYPNOMIX_HOME": str(td_p), "HYPNOMIX_PHASEIT_MODEL_DIR": ""}, clear=False), \
                    mock.patch.dict(sys.modules, {"onnxruntime": fake_ort}), \
                    mock.patch.object(PG.urllib.request, "urlopen", side_effect=AssertionError("zero network on status")):
                self.assertEqual(PG.phaseit_model_dir(), td_p / "models" / "phaseit")
                st0 = PG.phaseit_available()
                self.assertFalse(st0["ready"])
                self.assertTrue(st0["onnxruntime"])
                self.assertFalse(st0["model_present"])
                self.assertEqual(st0["license"], "Apache-2.0")

                mp = PG.phaseit_model_path()
                mp.parent.mkdir(parents=True, exist_ok=True)
                mp.write_bytes(b"X" * 2048)
                st1 = PG.phaseit_available()
                self.assertTrue(st1["ready"])
                self.assertTrue(st1["model_present"])

            # Override via HYPNOMIX_PHASEIT_MODEL_DIR
            custom_dir = td_p / "custom_phaseit"
            with mock.patch.dict("os.environ", {"HYPNOMIX_PHASEIT_MODEL_DIR": str(custom_dir)}, clear=False):
                self.assertEqual(PG.phaseit_model_dir(), custom_dir)

        # Extras & pyproject wiring
        self.assertIn("phaseit", X.EXTRAS)
        meta = X.EXTRAS["phaseit"]
        self.assertEqual(meta["modules"], ["onnxruntime"])
        self.assertIn("Apache-2.0", meta["license"])
        self.assertIn("78.5 MB", meta["size"])
        self.assertIn("never auto-downloads", meta["what"])

        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r'(?m)^phaseit\s*=\s*\["onnxruntime"\]')

    def test_to_tempo_map_contract_returns_independent_copies(self):
        grid = PG.PhaseItGrid(
            beats=[0.5, 1.0, 1.5, 2.0],
            downbeats=[0.5, 2.5],
            bpm_median=120.0,
            bar_bpms=[120.0],
            meter=4,
            meter_confidence=0.98,
        )
        tm = grid.to_tempo_map()
        self.assertEqual(
            tm,
            {
                "bpm": 120.0,
                "meter": 4,
                "beats": [0.5, 1.0, 1.5, 2.0],
                "downbeats": [0.5, 2.5],
                "bar_bpms": [120.0],
                "meter_confidence": 0.98,
                "backend": "phaseit",
            },
        )
        tm["beats"].append(99.0)
        self.assertEqual(grid.beats, [0.5, 1.0, 1.5, 2.0])


if __name__ == "__main__":
    unittest.main()
