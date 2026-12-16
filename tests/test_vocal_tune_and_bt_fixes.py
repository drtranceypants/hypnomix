"""Regression tests for vocal-tuning learnings & Bluetooth audio output switching."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw, daw_audio, daw_tune_align as DTA


def _sine_wav(path: Path, freq_hz: float, dur_s: float = 0.6, sr: int = 48000, vib_cents: float = 0.0) -> Path:
    t = np.arange(int(sr * dur_s), dtype=np.float64) / sr
    if vib_cents > 0:
        inst_f = freq_hz * (2.0 ** ((vib_cents * np.sin(2 * math.pi * 5.5 * t)) / 1200.0))
        phase = 2 * math.pi * np.cumsum(inst_f) / sr
    else:
        phase = 2 * math.pi * freq_hz * t
    sig = (0.25 * np.sin(phase)).astype(np.float32)
    env = np.ones_like(sig)
    fade = int(0.02 * sr)
    env[:fade] = np.linspace(0, 1, fade)
    env[-fade:] = np.linspace(1, 0, fade)
    sf.write(str(path), sig * env, sr, subtype="PCM_24")
    return path


class TestVocalTuneAndBtFixes(unittest.TestCase):
    def test_mixed_vocal_bus_warning(self):
        self.assertIsNotNone(DTA.mixed_vocal_bus_warning("02 Vocal Bus (Orig)"))
        self.assertIsNotNone(DTA.mixed_vocal_bus_warning("001_28_V4_Full_Vocals_Harmonies_B001.wav"))
        self.assertIsNotNone(DTA.mixed_vocal_bus_warning("V2_15_Lead_Harmony_Vocals_b25.wav"))
        self.assertIsNone(DTA.mixed_vocal_bus_warning("01 Lead Vocal (Clean)"))
        self.assertIsNone(DTA.mixed_vocal_bus_warning("Demo ref Lead Vocal CLEAN.wav"))
        self.assertIsNone(DTA.mixed_vocal_bus_warning("Gvoxharmony"))
        self.assertIsNone(DTA.mixed_vocal_bus_warning("Vox Harmony 1"))

    def test_slide_std_guard_treats_wide_glides_as_alone(self):
        body = np.linspace(50.0, 53.5, 40)
        self.assertGreaterEqual(DTA._body_std_cents(body), DTA.SLIDE_STD_C)
        steady = np.full(40, 53.85) + np.random.default_rng(0).normal(0, 0.05, 40)
        self.assertLess(DTA._body_std_cents(steady), 20.0)

    def test_flag_harmony_clashes_catches_minor_ninth(self):
        with tempfile.TemporaryDirectory() as td:
            harm_wav = _sine_wav(Path(td) / "Harmony_7.wav", 349.23, dur_s=0.8)
            notes = [{
                "id": "n1", "t0": 0.05, "t1": 0.65, "centre": 53.85, "note": "Gb3",
                "cents_off": -15.0, "abs_cents": 15.0, "suggested_cents": 0.0,
                "action": "ok", "decision": False, "is_breath_or_sibilance": False,
            }]
            flagged = DTA.flag_harmony_clashes(notes, [harm_wav])
            self.assertEqual(flagged, 1)
            self.assertEqual(notes[0]["action"], "ask")
            self.assertIs(notes[0]["decision"], True)
            self.assertEqual(notes[0]["suggest"], "F3")
            self.assertIn("harmony_clash", notes[0]["human_review_reason"])

    def test_allow_bigger_uses_calibrated_vibrato_threshold(self):
        with tempfile.TemporaryDirectory() as td:
            in_wav = _sine_wav(Path(td) / "lead.wav", 185.0, dur_s=0.7, vib_cents=22.0)
            out_wav = Path(td) / "lead_out.wav"
            rep = DTA.apply_note_edits(
                str(in_wav), str(out_wav),
                [{"t0": 0.10, "t1": 0.55, "shift_cents": -82.0, "gain_db": 0.0}],
                keep_formants=True, preserve_vibrato=True, allow_bigger=True,
            )
            self.assertEqual(rep["clicks"], 0)
            self.assertEqual(rep["budget"]["vibrato_keep_min"], DTA.VIBRATO_KEEP_MIN_BIG)
            self.assertIs(rep["ok"], True)

    def test_get_audio_state_exposes_active_output_device(self):
        class FakeEngine:
            state = "running"
            backend = "CoreAudio"
            _active_output_device = "HypnoMix Out (Tesla Cybertruck AAV)"

        with tempfile.TemporaryDirectory() as td:
            st = daw_audio.get_audio_state(FakeEngine(), path=Path(td) / "daw.json")
            self.assertEqual(st["active_output_device"], "Tesla Cybertruck AAV")

    def test_post_audio_triggers_live_swap_when_active_device_fell_back(self):
        """Regression: saved Bluetooth device was offline at boot (fallback to speakers), then user
        connects Bluetooth and clicks Save with live_swap=False -> server MUST still live-swap."""
        with tempfile.TemporaryDirectory() as td:
            conf = Path(td) / "daw.json"
            daw_audio.save_studio_settings({"audio": {"output_device": "Tesla Cybertruck AAV"}}, path=conf)

            called = {}

            def fake_live_swap(cfg):
                called["cfg"] = dict(cfg)
                return True, "", False

            with mock.patch.object(daw.daw_audio, "conf_path", return_value=conf), \
                 mock.patch.object(daw.daw_audio, "resolve_device_compatibility", side_effect=lambda a: (a, [])), \
                 mock.patch.object(daw, "audio_live_swap", side_effect=fake_live_swap), \
                 mock.patch.object(daw.ENGINE, "state", "running"), \
                 mock.patch.object(daw.ENGINE, "_active_output_device", "MacBook Pro Speakers", create=True):
                code, res = daw.handle_post("/api/daw/audio", {
                    "audio": {"output_device": "Tesla Cybertruck AAV", "sample_rate": 44100, "buffer_size": 1024},
                    "live_swap": False,
                    "restart": False,
                })
            self.assertEqual(code, 200)
            self.assertIs(res["swapped_live"], True)
            self.assertEqual(called["cfg"]["output_device"], "Tesla Cybertruck AAV")


if __name__ == "__main__":
    unittest.main()
