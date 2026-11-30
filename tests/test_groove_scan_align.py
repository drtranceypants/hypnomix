"""Tests for drum-track groove scanning with triplet detection and human-groove alignment."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.session import groove
from hypnomix.studio import vocalign


def _synth_drum_clicks(beat_positions, bpm=120.0, sr=22050, duration_beats=16.0, amps=None):
    """Synthesise crisp percussive drum clicks at exact beat positions."""
    spb = 60.0 / bpm
    n_samples = int(duration_beats * spb * sr)
    y = np.zeros(n_samples, dtype=np.float32)
    click_len = int(0.015 * sr)
    t = np.arange(click_len) / sr
    # Sharp percussive burst (fast attack, quick decay)
    click = (np.sin(2 * np.pi * 1200 * t) + 0.5 * np.sin(2 * np.pi * 240 * t)) * np.exp(-t * 260)
    for i, b in enumerate(beat_positions):
        idx = int(round(b * spb * sr))
        amp = amps[i] if amps is not None else 0.9
        if 0 <= idx and idx + click_len < n_samples:
            y[idx:idx + click_len] += amp * click
    return np.stack([y, y], axis=1), sr


class GrooveScanTripletTest(unittest.TestCase):
    def test_swung_16th_drum_track_extraction(self):
        """Scanning a swung 16th-note drum track extracts the offbeat swing offset and straight feel."""
        bpm = 120.0
        swing_beats = 0.05  # +25 ms at 120 BPM on offbeat 16ths
        beats = []
        for bar in range(4):
            for s in range(16):
                b = bar * 4.0 + s * 0.25 + (swing_beats if s % 2 == 1 else 0.0)
                beats.append(b)
        y, sr = _synth_drum_clicks(beats, bpm=bpm, duration_beats=17.0)
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "drums_swung.wav"
            sf.write(str(wav), y, sr)
            g = groove.extract_from_audio(wav, bpm=bpm, bars=1)
        self.assertEqual(g["feel"], "straight")
        self.assertFalse(g["has_triplets"])
        self.assertGreater(g["swing_ratio"], 0.54)
        odd_med = float(np.median([g["timing"][i] for i in range(1, 16, 2)]))
        even_med = float(np.median([g["timing"][i] for i in range(0, 16, 2)]))
        self.assertGreater(odd_med - even_med, 0.025)

    def test_triplet_drum_track_detected_and_preserved(self):
        """Scanning a triplet-feel drum track detects triplet8 feel and never crushes triplets to straight 16ths."""
        bpm = 120.0
        beats = []
        for bar in range(4):
            for beat_i in range(4):
                base = bar * 4.0 + beat_i
                beats.extend([base, base + 1.0 / 3.0, base + 2.0 / 3.0])
        y, sr = _synth_drum_clicks(beats, bpm=bpm, duration_beats=17.0)
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "drums_triplet.wav"
            sf.write(str(wav), y, sr)
            g = groove.extract_from_audio(wav, bpm=bpm, bars=1)
        self.assertTrue(g["has_triplets"])
        self.assertEqual(g["feel"], "triplet8")
        self.assertIn("triplet_timing", g)
        self.assertEqual(len(g["triplet_timing"]), 12)

        # Applying this groove at timing=1.0 must preserve triplet positions (1/3 and 2/3), not crush to 0.25/0.75
        triplet_notes = [{"beat": 0.0, "velocity": 100},
                         {"beat": 1.0 / 3.0, "velocity": 90},
                         {"beat": 2.0 / 3.0, "velocity": 90}]
        applied = groove.apply(triplet_notes, g, timing=1.0, velocity=0.0)
        self.assertAlmostEqual(applied[1]["beat"], 1.0 / 3.0, delta=0.03)
        self.assertAlmostEqual(applied[2]["beat"], 2.0 / 3.0, delta=0.03)
        # Confirm it did NOT snap to straight 16ths (0.25 / 0.75)
        self.assertGreater(abs(applied[1]["beat"] - 0.25), 0.05)
        self.assertGreater(abs(applied[2]["beat"] - 0.75), 0.05)

    def test_mixed_feel_preserves_triplets(self):
        """A groove with mixed straight 16ths and triplets preserves triplet hits instead of crushing them."""
        notes = []
        for bar in range(4):
            for beat_i in range(4):
                base = bar * 4.0 + beat_i
                # Equal straight-only (0.25, 0.75) and triplet-only (1/3, 2/3) hits
                notes.extend([
                    {"beat": base, "velocity": 110},
                    {"beat": base + 0.25, "velocity": 90},
                    {"beat": base + 1.0 / 3.0, "velocity": 90},
                    {"beat": base + 2.0 / 3.0, "velocity": 90},
                    {"beat": base + 0.75, "velocity": 90},
                ])
        g = groove.extract(notes, bars=1)
        self.assertTrue(g["has_triplets"])
        self.assertEqual(g["feel"], "mixed")
        applied = groove.apply([{"beat": 1.0 / 3.0, "velocity": 100}], g, timing=1.0, velocity=0.0)
        self.assertAlmostEqual(applied[0]["beat"], 1.0 / 3.0, delta=0.02)


class HumanGrooveAlignTest(unittest.TestCase):
    def test_cli_parser_accepts_groove_flags(self):
        """vocalign CLI parser exposes --groove, --groove-from, and --groove-amount."""
        ap = vocalign.build_parser()
        args = ap.parse_args([
            "lead.wav", "dub.wav",
            "--bpm", "120",
            "--groove-from", "drums.wav",
            "--groove-amount", "0.75",
        ])
        self.assertEqual(args.groove_from, "drums.wav")
        self.assertAlmostEqual(args.groove_amount, 0.75)
        self.assertIsNone(args.groove)

        args2 = ap.parse_args(["lead.wav", "dub.wav", "--bpm", "120", "--groove", "my-swing"])
        self.assertEqual(args2.groove, "my-swing")
        self.assertAlmostEqual(args2.groove_amount, 0.5)

    def test_align_to_swung_drum_groove_preserves_swing(self):
        """Aligning a straight track toward a swung human drum groove pulls offbeats toward the swing, not a rigid grid."""
        bpm = 120.0
        swing_beats = 0.06  # +30 ms at 120 BPM on offbeat 16ths
        drum_beats = []
        straight_beats = []
        for bar in range(4):
            for s in range(16):
                drum_beats.append(bar * 4.0 + s * 0.25 + (swing_beats if s % 2 == 1 else 0.0))
                straight_beats.append(bar * 4.0 + s * 0.25)

        y_drum, sr = _synth_drum_clicks(drum_beats, bpm=bpm, duration_beats=17.0)
        y_straight, _ = _synth_drum_clicks(straight_beats, bpm=bpm, duration_beats=17.0)

        with tempfile.TemporaryDirectory() as td:
            drum_wav = Path(td) / "drums.wav"
            track_wav = Path(td) / "straight_part.wav"
            out_dir = Path(td) / "out"
            sf.write(str(drum_wav), y_drum, sr)
            sf.write(str(track_wav), y_straight, sr)

            res = vocalign.align_to_groove(
                track_wav, bpm=bpm, groove_from=drum_wav, groove_amount=1.0, outdir=out_dir
            )
            self.assertIsNotNone(res["out"])
            self.assertTrue(Path(res["out"]).is_file())
            self.assertGreater(res["groove"]["swing_ratio"], 0.55)

            # Extract groove from the aligned output: its offbeat 16ths should now be swung late, not rigid 0.0
            g_after = groove.extract_from_audio(res["out"], bpm=bpm, bars=1)
            odd_after = float(np.median([g_after["timing"][i] for i in range(1, 16, 2)]))
            even_after = float(np.median([g_after["timing"][i] for i in range(0, 16, 2)]))
            self.assertGreater(odd_after - even_after, 0.02)

            # groove_lag on the drum track itself against its own groove should be near 0
            n_frames = int(len(y_drum) / sr / vocalign.FR_S) + 1
            env = vocalign.onset_env(y_drum, sr, n_frames)
            glag = vocalign.groove_lag(env, n_frames, bpm, res["groove"])
            self.assertLess(abs(float(np.median(glag))) * vocalign.FR_S * 1000, 12.0)


if __name__ == "__main__":
    unittest.main()
