"""Unit tests for hypnomix.session.tempofollower and hypnomix_tempofollower.jsfx."""
from __future__ import annotations

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import cli
from hypnomix.reaper import probes
from hypnomix.session.tempofollower import TempoFollower, main as tf_main


def _synth_click_track(beat_times: list[float], sr: int = 44100, tail_s: float = 0.6) -> np.ndarray:
    """Synthesize a crisp percussive click/kick track at the given beat timestamps."""
    dur = (beat_times[-1] if beat_times else 1.0) + tail_s
    y = np.zeros(int(dur * sr), dtype=np.float32)
    click_len = int(0.035 * sr)
    t = np.arange(click_len, dtype=np.float32) / sr
    hit = (0.75 * np.sin(2.0 * np.pi * 120.0 * t) + 0.25 * np.sin(2.0 * np.pi * 1800.0 * t)) * np.exp(-t * 95.0)
    for bt in beat_times:
        idx = int(round(bt * sr))
        end = min(len(y), idx + click_len)
        if 0 <= idx < len(y):
            y[idx:end] += hit[: end - idx]
    return np.clip(y, -1.0, 1.0)


def _constant_beats(bpm: float, n_beats: int = 24, start_s: float = 0.25) -> list[float]:
    period = 60.0 / bpm
    return [start_s + i * period for i in range(n_beats)]


def _drift_beats(bpm_start: float, bpm_end: float, n_beats: int = 32, start_s: float = 0.25) -> list[float]:
    """Generate beat timestamps whose instantaneous tempo drifts linearly from bpm_start to bpm_end."""
    beats = [start_s]
    for i in range(1, n_beats):
        frac = i / max(1, n_beats - 1)
        bpm_i = bpm_start + frac * (bpm_end - bpm_start)
        beats.append(beats[-1] + 60.0 / bpm_i)
    return beats


class TestTempoFollower(unittest.TestCase):
    def test_constant_tempo_tracking(self) -> None:
        sr = 44100
        for target_bpm in (96.0, 128.0):
            with self.subTest(target_bpm=target_bpm):
                beats = _constant_beats(target_bpm, n_beats=24)
                audio = _synth_click_track(beats, sr=sr)

                tf = TempoFollower(sr=sr, min_bpm=60.0, max_bpm=180.0, smooth=0.35)
                report = tf.process_audio(audio, sr=sr)

                self.assertTrue(report["locked"])
                self.assertGreaterEqual(report["confidence"], 0.5)
                self.assertLessEqual(abs(report["bpm"] - target_bpm), 2.0)
                self.assertLessEqual(abs(report["final_bpm"] - target_bpm), 2.0)
                self.assertGreaterEqual(report["beat_phase"], 0.0)
                self.assertLess(report["beat_phase"], 1.0)
                tmap = tf.export_tempo_map()
                self.assertGreaterEqual(len(tmap), 16)
                self.assertTrue(all(isinstance(pt, tuple) and len(pt) == 2 for pt in tmap))

    def test_accelerating_human_drift_tracking(self) -> None:
        sr = 44100
        beats = _drift_beats(105.0, 132.0, n_beats=32)
        audio = _synth_click_track(beats, sr=sr)

        tf = TempoFollower(sr=sr, min_bpm=60.0, max_bpm=180.0, smooth=0.30)
        report = tf.process_audio(audio, sr=sr)
        tmap = tf.export_tempo_map()

        self.assertGreaterEqual(len(tmap), 20)
        early_bpm = float(np.median([b for _, b in tmap[2:7]]))
        late_bpm = float(np.median([b for _, b in tmap[-5:]]))

        self.assertGreater(late_bpm, early_bpm + 12.0)
        self.assertLessEqual(abs(early_bpm - 107.0), 6.0)
        self.assertLessEqual(abs(late_bpm - 130.0), 6.0)
        self.assertGreater(report["bpm_max_observed"], report["bpm_min_observed"] + 15.0)

    def test_decelerating_human_drift_tracking(self) -> None:
        sr = 44100
        beats = _drift_beats(134.0, 106.0, n_beats=32)
        audio = _synth_click_track(beats, sr=sr)

        tf = TempoFollower(sr=sr, min_bpm=60.0, max_bpm=180.0, smooth=0.30)
        tf.process_audio(audio, sr=sr)
        tmap = tf.export_tempo_map()

        self.assertGreaterEqual(len(tmap), 20)
        early_bpm = float(np.median([b for _, b in tmap[2:7]]))
        late_bpm = float(np.median([b for _, b in tmap[-5:]]))

        self.assertGreater(early_bpm, late_bpm + 12.0)
        self.assertLessEqual(abs(early_bpm - 132.0), 6.0)
        self.assertLessEqual(abs(late_bpm - 108.0), 6.0)

    def test_cli_json_and_out_file(self) -> None:
        sr = 44100
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            wav_path = tmp_path / "drums_120.wav"
            out_path = tmp_path / "tempo_map.json"
            audio = _synth_click_track(_constant_beats(120.0, n_beats=20), sr=sr)
            sf.write(str(wav_path), audio, sr)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = tf_main([
                    str(wav_path),
                    "--min-bpm", "60",
                    "--max-bpm", "180",
                    "--smooth", "0.35",
                    "--json",
                    "--out", str(out_path),
                ])
            self.assertEqual(rc, 0)

            stdout_data = json.loads(buf.getvalue())
            file_data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(stdout_data, file_data)
            self.assertLessEqual(abs(stdout_data["bpm"] - 120.0), 2.0)
            self.assertTrue(stdout_data["locked"])
            self.assertGreaterEqual(len(stdout_data["tempo_map"]), 12)

        all_cmds = {name for _, group in cli.GROUPS for name, _, _ in group}
        self.assertIn("tempofollower", all_cmds)

    def test_jsfx_headers_syntax_and_probes_wiring(self) -> None:
        self.assertIn("hypnomix_tempofollower.jsfx", probes.FILES)
        self.assertEqual(probes.TEMPOFOLLOWER_PATH, "hypnomix/hypnomix_tempofollower.jsfx")

        jsfx_path = probes.JSFX / "hypnomix_tempofollower.jsfx"
        self.assertTrue(jsfx_path.is_file())
        text = jsfx_path.read_text(encoding="utf-8")

        self.assertIsNotNone(re.search(r"^desc:HypnoMix Tempo Follower$", text, re.MULTILINE))
        self.assertIn("in_pin:left input", text)
        self.assertIn("out_pin:left output", text)
        for section in ("@init", "@slider", "@sample", "@gfx"):
            self.assertIn(section, text)
        self.assertIn("slider1:min_bpm=", text)
        self.assertIn("slider2:max_bpm=", text)
        self.assertIn("slider3:smooth=", text)
        self.assertIn("LOCKED", text)
        self.assertIn("TRACKING", text)

        code_lines = [line.split("//", 1)[0] for line in text.splitlines()]
        code = "\n".join(code_lines)
        self.assertEqual(code.count("("), code.count(")"))


if __name__ == "__main__":
    unittest.main()
