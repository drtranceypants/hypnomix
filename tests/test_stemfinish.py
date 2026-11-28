"""Tests for hypnomix.session.stemfinish (naming, tails, resampling, dither, mono_if_mono, manifest, sum check)."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import soundfile as sf

from hypnomix.session.stemfinish import StemFinishError, finish


def _sine(freq, dur, sr, amp=0.25, channels=2):
    t = np.arange(int(round(dur * sr)), dtype=np.float64) / sr
    s = amp * np.sin(2.0 * np.pi * freq * t)
    if channels == 1:
        return s[:, None]
    return np.column_stack([s, s])


def _write_f32(path: Path, y: np.ndarray, sr: int):
    sf.write(str(path), np.asarray(y, dtype=np.float32), sr, subtype="FLOAT")


class TestStemFinish(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        self.raw = self.root / "raw"
        self.raw.mkdir()

    def tearDown(self):
        self.td.cleanup()

    def test_naming_tokens_and_unsafe_chars(self):
        sr = 44100
        _write_f32(self.raw / "Lead.wav", _sine(440.0, 0.5, sr), sr)
        _write_f32(self.raw / "Drums.wav", _sine(220.0, 0.5, sr), sr)

        out = self.root / "out"
        manifest = finish(self.raw, out, {
            "pattern": "{n:02d}_{song}_{group}_{track}_{mode}",
            "song": "Demo: Song/1",
            "daw": "Studio",
            "tracks": {
                "Lead.wav": {"track": 'Lead? "Main"', "group": "Vox/Lead", "mode": "fx"},
                "Drums.wav": {"track": "Drums*Kit", "group": "Rhythm", "mode": "fader"},
            },
        })

        files = [s["file"] for s in manifest["stems"]]
        self.assertEqual(len(files), 2)
        for name in files:
            self.assertTrue((out / name).is_file())
            for bad in '\\/:*?"<>|':
                self.assertNotIn(bad, name)
        # Sorted raw files: Drums.wav (n=1), Lead.wav (n=2)
        self.assertEqual(files[0], "01_Demo- Song-1_Rhythm_Drums-Kit_fader.wav")
        self.assertEqual(files[1], "02_Demo- Song-1_Vox-Lead_Lead- -Main-_fx.wav")
        self.assertTrue((out / "stems.json").is_file())

    def test_refuses_to_overwrite(self):
        sr = 44100
        _write_f32(self.raw / "Lead.wav", _sine(440.0, 0.5, sr), sr)
        out = self.root / "out"

        finish(self.raw, out, {"pattern": "{track}"})
        with self.assertRaises(StemFinishError):
            finish(self.raw, out, {"pattern": "{track}"})

        # Also refuses if only stems.json exists
        out2 = self.root / "out2"
        out2.mkdir()
        (out2 / "stems.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(StemFinishError):
            finish(self.raw, out2, {"pattern": "{track}"})

    def test_resample_44k1_to_48k_preserves_length_and_pitch(self):
        sr_in = 44100
        sr_out = 48000
        dur = 2.0
        freq = 1000.0
        _write_f32(self.raw / "Tone.wav", _sine(freq, dur, sr_in, amp=0.5), sr_in)

        out = self.root / "out_48k"
        manifest = finish(self.raw, out, {"sample_rate": sr_out, "bit_depth": "32f", "pattern": "{track}"})

        y, sr = sf.read(str(out / "Tone.wav"), always_2d=True)
        self.assertEqual(sr, sr_out)
        self.assertAlmostEqual(len(y) / sr, dur, places=3)

        # FFT peak within 1 Hz of 1000 Hz
        mono = y[:, 0]
        win = np.hanning(len(mono))
        spec = np.abs(np.fft.rfft(mono * win))
        freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
        peak_hz = float(freqs[int(np.argmax(spec))])
        self.assertLess(abs(peak_hz - freq), 1.0)
        self.assertEqual(manifest["sample_rate"], sr_out)

    def test_dither_16bit_tpdf_floor_and_absent_at_32f(self):
        sr = 44100
        silence = np.zeros((sr, 2), dtype=np.float64)
        _write_f32(self.raw / "Quiet.wav", silence, sr)

        out16 = self.root / "out16"
        m16 = finish(self.raw, out16, {"bit_depth": 16, "dither": "tpdf", "pattern": "{track}"})
        y16, _ = sf.read(str(out16 / "Quiet.wav"), always_2d=True)
        rms_db = 20.0 * np.log10(np.sqrt(np.mean(y16 ** 2)) + 1e-20)
        # 16-bit TPDF dither + quantisation RMS is ~ -96.3 dBFS
        self.assertGreater(rms_db, -99.0)
        self.assertLess(rms_db, -93.0)
        self.assertEqual(m16["dither"], "tpdf")
        self.assertEqual(m16["bit_depth"], "16")

        out32 = self.root / "out32"
        m32 = finish(self.raw, out32, {"bit_depth": "32f", "dither": "tpdf", "pattern": "{track}"})
        y32, _ = sf.read(str(out32 / "Quiet.wav"), always_2d=True)
        self.assertEqual(float(np.max(np.abs(y32))), 0.0)
        self.assertEqual(m32["dither"], "none")
        self.assertEqual(m32["bit_depth"], "32f")

    def test_auto_tail_keeps_reverb_and_trims_silence(self):
        sr = 44100
        # 1.0 s tone + 1.5 s exponential decay down to -100 dB + 4.0 s silence = 6.5 s total
        n_tone = sr
        n_decay = int(1.5 * sr)
        n_sil = 4 * sr
        t_tone = np.arange(n_tone) / sr
        tone = 0.5 * np.sin(2.0 * np.pi * 440.0 * t_tone)
        t_dec = np.arange(n_decay) / sr
        env = 0.5 * np.power(10.0, (-100.0 / 20.0) * (t_dec / 1.5))
        decay = env * np.sin(2.0 * np.pi * 440.0 * t_dec)
        sil = np.zeros(n_sil)
        sig = np.concatenate([tone, decay, sil])
        _write_f32(self.raw / "Pad.wav", np.column_stack([sig, sig]), sr)

        out = self.root / "out_tail"
        manifest = finish(self.raw, out, {"tail": "auto", "bit_depth": "32f", "pattern": "{track}"})
        length_s = manifest["stems"][0]["length_s"]
        # Decay crosses -90 dBFS around 1.0 + 1.35 = 2.35 s, plus 1.0 s hold => ~3.35 s
        self.assertGreater(length_s, 2.5)
        self.assertLess(length_s, 4.5)

    def test_mono_if_mono(self):
        sr = 44100
        mono_in_stereo = _sine(330.0, 0.5, sr, amp=0.25, channels=2)
        t = np.arange(int(0.5 * sr)) / sr
        true_stereo = np.column_stack([0.25 * np.sin(2 * np.pi * 330 * t), 0.25 * np.sin(2 * np.pi * 440 * t)])
        _write_f32(self.raw / "Bass.wav", mono_in_stereo, sr)
        _write_f32(self.raw / "Synth.wav", true_stereo, sr)

        out = self.root / "out_mono"
        manifest = finish(self.raw, out, {"mono_if_mono": True, "pattern": "{track}"})
        by_track = {s["track"]: s for s in manifest["stems"]}
        self.assertEqual(by_track["Bass"]["channels"], 1)
        self.assertEqual(by_track["Synth"]["channels"], 2)
        yb, _ = sf.read(str(out / "Bass.wav"), always_2d=True)
        ys, _ = sf.read(str(out / "Synth.wav"), always_2d=True)
        self.assertEqual(yb.shape[1], 1)
        self.assertEqual(ys.shape[1], 2)

    def test_manifest_fields_and_sum_check(self):
        sr = 44100
        lead = _sine(440.0, 1.0, sr, amp=0.2)
        bass = _sine(110.0, 1.0, sr, amp=0.2)
        _write_f32(self.raw / "Lead.wav", lead, sr)
        _write_f32(self.raw / "Bass.wav", bass, sr)

        mix_path = self.root / "mix.wav"
        _write_f32(mix_path, lead + bass, sr)

        out_ok = self.root / "out_ok"
        manifest = finish(self.raw, out_ok, {
            "bit_depth": "32f",
            "mix": mix_path,
            "song": "Demo",
            "daw": "Studio",
            "mode": "fader",
            "pattern": "{track}",
        })

        # Verify stems.json matches returned manifest and has required fields
        disk = json.loads((out_ok / "stems.json").read_text(encoding="utf-8"))
        self.assertEqual(disk, manifest)
        required = {
            "file", "source", "track", "group", "mode", "daw",
            "length_s", "start_offset_s", "sample_rate", "bit_depth",
            "dither", "peak_dbfs", "true_peak_dbtp", "lufs",
        }
        for entry in manifest["stems"]:
            self.assertTrue(required.issubset(entry.keys()))

        self.assertIsNotNone(manifest["sum_check"])
        self.assertTrue(manifest["sum_check"]["adds_up"])
        self.assertLess(manifest["sum_check"]["residual_db"], -50.0)

        # Missing stem fails the sum check
        raw_missing = self.root / "raw_missing"
        raw_missing.mkdir()
        _write_f32(raw_missing / "Lead.wav", lead, sr)
        out_bad = self.root / "out_bad"
        m_bad = finish(raw_missing, out_bad, {"bit_depth": "32f", "mix": mix_path, "pattern": "{track}"})
        self.assertIsNotNone(m_bad["sum_check"])
        self.assertFalse(m_bad["sum_check"]["adds_up"])
        self.assertGreater(m_bad["sum_check"]["residual_db"], -15.0)

    def test_auto_tail_cap_limits_a_steady_noise_floor(self):
        sr = 44100
        rng = np.random.default_rng(1)
        n = 8 * sr
        y = np.zeros((n, 2))
        y[:sr] = _sine(440.0, 1.0, sr, amp=0.5)
        y += 10 ** (-80 / 20) * np.sqrt(2) * rng.standard_normal((n, 1))  # hiss at about -80 dBFS RMS, never below -90
        _write_f32(self.raw / "Lead.wav", y, sr)
        m = finish(self.raw, self.root / "capped", {"tail": "auto", "max_tail_s": 2.0, "bit_depth": "32f"})
        self.assertAlmostEqual(m["stems"][0]["length_s"], 3.0, delta=0.05)
        m = finish(self.raw, self.root / "uncapped", {"tail": "auto", "max_tail_s": 30.0, "bit_depth": "32f"})
        self.assertAlmostEqual(m["stems"][0]["length_s"], 8.0, delta=0.05)

    def test_bad_input_refused_before_writing(self):
        sr = 44100
        _write_f32(self.raw / "Lead.wav", _sine(440.0, 0.5, sr), sr)
        out = self.root / "never"
        with self.assertRaises(StemFinishError):
            finish(self.raw, out, {"mix": str(self.root / "missing.wav")})
        with self.assertRaises(StemFinishError):
            finish(self.raw, out, {"pattern": "{0}-{track}"})
        with self.assertRaises(StemFinishError):
            finish(self.raw, out, {"pattern": "{track.nope}"})
        with self.assertRaises(StemFinishError):
            finish(self.raw, out, {"tail": "later"})
        self.assertFalse(out.exists())

    def test_pattern_collisions_get_numbered_names(self):
        sr = 44100
        _write_f32(self.raw / "a.wav", _sine(440.0, 0.5, sr), sr)
        _write_f32(self.raw / "b.wav", _sine(220.0, 0.5, sr), sr)
        m = finish(self.raw, self.root / "out", {"pattern": "{song}", "song": "Demo"})
        self.assertEqual([s["file"] for s in m["stems"]], ["Demo.wav", "Demo 2.wav"])

    def test_sum_check_with_mix_at_another_rate(self):
        sr = 44100
        a, b = _sine(440.0, 1.0, sr), _sine(660.0, 1.0, sr, amp=0.2)
        _write_f32(self.raw / "a.wav", a, sr)
        _write_f32(self.raw / "b.wav", b, sr)
        from scipy.signal import resample_poly
        mix = self.root / "mix48.wav"
        _write_f32(mix, resample_poly(a + b, 160, 147, axis=0), 48000)
        m = finish(self.raw, self.root / "out", {"mix": str(mix), "bit_depth": "32f"})
        self.assertTrue(m["sum_check"]["adds_up"])

    def test_failed_write_leaves_nothing_behind(self):
        from unittest import mock
        from hypnomix.session import stemfinish
        sr = 44100
        _write_f32(self.raw / "a.wav", _sine(440.0, 0.5, sr), sr)
        _write_f32(self.raw / "b.wav", _sine(220.0, 0.5, sr), sr)
        real = stemfinish._write_stem
        calls = []

        def flaky(path, *a, **k):
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(path, *a, **k)

        out = self.root / "partial"
        with mock.patch.object(stemfinish, "_write_stem", flaky):
            with self.assertRaises(OSError):
                finish(self.raw, out, {})
        self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
