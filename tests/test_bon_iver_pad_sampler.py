"""Tests for Bon Iver Clip-to-Pad Sampler Instrument engine, DAW endpoints, and create presets."""
from __future__ import annotations

import base64
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from hypnomix.app import daw
from hypnomix.create import audio as A, chop, degrade, granulate, pad_sampler as PS


def _make_musical_clip(path: Path, sr: int = 44100, sec: float = 4.0) -> Path:
    """Synthesize a 4-second rhythmic harmonic clip (guitar-like plucks) for deterministic testing."""
    n = int(sr * sec)
    y = np.zeros((n, 2), dtype=np.float32)
    freqs = (220.0, 277.18, 329.63, 440.0, 329.63, 277.18, 246.94, 220.0)
    step = n // len(freqs)
    for i, f in enumerate(freqs):
        s = i * step
        e = min(n, s + step)
        lt = np.arange(e - s, dtype=np.float32) / sr
        env = np.exp(-lt * 5.0) * np.minimum(1.0, lt / 0.005)
        sig = (0.5 * np.sin(2 * math.pi * f * lt) + 0.25 * np.sin(4 * math.pi * f * lt)) * env
        y[s:e, 0] += sig * (0.85 if i % 2 == 0 else 0.65)
        y[s:e, 1] += sig * (0.65 if i % 2 == 0 else 0.85)
    y = A.peak_guard(y, ceiling_db=-2.0, sr=sr).astype(np.float32)
    return A.save(path, y, sr, bits=24, overwrite=True)


class TestBonIverPadSampler(unittest.TestCase):
    def test_build_pad_instrument_all_flavors(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            src = _make_musical_clip(tmp_path / "src.wav")
            for flavor in PS.PAD_FLAVORS.keys():
                with self.subTest(flavor=flavor):
                    manifest = PS.build_pad_instrument(
                        src, tmp_path / f"out_{flavor}", flavor=flavor, bpm=120.0, clip_name="Test Guitar"
                    )
                    self.assertIs(manifest["ok"], True)
                    self.assertEqual(manifest["flavor"], flavor)
                    self.assertEqual(len(manifest["pads"]), 16)
                    lines = [ln for ln in manifest["zonesText"].splitlines() if ln.strip()]
                    self.assertEqual(len(lines), 16)

                    for i, pad in enumerate(manifest["pads"]):
                        self.assertEqual(pad["note"], 36 + i)
                        p = Path(pad["path"])
                        self.assertTrue(p.is_file())
                        y, sr = A.load(p, dtype=np.float32)
                        self.assertEqual(sr, 44100)
                        self.assertTrue(np.all(np.isfinite(y)))
                        self.assertGreater(float(np.max(np.abs(y))), 1e-3)
                        self.assertLessEqual(float(np.max(np.abs(y))), 1.0)
                        fields = lines[i].split("|")
                        self.assertEqual(len(fields), 14)
                        self.assertEqual(int(fields[1]), 36 + i)
                        self.assertEqual(int(fields[2]), 36 + i)
                        self.assertEqual(int(fields[3]), 36 + i)

    def test_daw_endpoints_pad_flavors_and_slice_from_path_and_samples(self):
        code, body = daw.handle_get("/api/daw/pad-flavors", {}, "")
        self.assertEqual(code, 200)
        self.assertIs(body["ok"], True)
        ids = {f["id"] for f in body["flavors"]}
        self.assertTrue(
            {"op1-varispeed", "messina-harmony", "cavern-delay", "broken-tape", "micro-stutter", "clean-chops"} <= ids
        )

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            src = _make_musical_clip(tmp_path / "loop.wav")
            code, res = daw.slice_pad_instrument_post({
                "path": str(src),
                "flavor": "op1-varispeed",
                "bpm": 120.0,
                "clip_name": "Live Loop",
                "session_dir": str(tmp_path),
            })
            self.assertEqual(code, 200)
            self.assertIs(res["ok"], True)
            self.assertEqual(len(res["pads"]), 16)
            self.assertTrue(Path(res["outDir"]).is_dir())

            y, sr = A.load(src, dtype=np.float32)
            code2, res2 = daw.slice_pad_instrument_post({
                "samples": y[:, 0].tolist(),
                "sr": sr,
                "flavor": "messina-harmony",
                "bpm": 120.0,
                "clip_name": "Looper Slot 1",
                "session_dir": str(tmp_path),
            })
            self.assertEqual(code2, 200)
            self.assertIs(res2["ok"], True)
            self.assertEqual(len(res2["pads"]), 16)

            code_bad, _ = daw.slice_pad_instrument_post({"path": str(src), "flavor": "nonexistent"})
            self.assertEqual(code_bad, 400)

            pcm = np.clip(y * 32767.0, -32768, 32767).astype("<i2")
            b64 = base64.b64encode(pcm.tobytes()).decode("ascii")
            code_b64, res_b64 = daw.slice_pad_instrument_post({
                "samples_b64": b64,
                "channels": 2,
                "sr": sr,
                "flavor": "cavern-delay",
                "bpm": 120.0,
                "base_note": 120,
                "clip_name": "Stereo Looper",
            })
            self.assertEqual(code_b64, 200)
            self.assertIs(res_b64["ok"], True)
            self.assertLessEqual(max(p["note"] for p in res_b64["pads"]), 127)

            code_nan, _ = daw.slice_pad_instrument_post({"path": str(src), "bpm": "abc"})
            self.assertEqual(code_nan, 400)
            code_inf, _ = daw.slice_pad_instrument_post({"path": str(src), "bpm": float("inf")})
            self.assertEqual(code_inf, 400)

            silent = np.zeros((sr, 2), dtype=np.float32)
            silent_path = A.save(tmp_path / "silent.wav", silent, sr, bits=24, overwrite=True)
            code_sil, _ = daw.slice_pad_instrument_post({"path": str(silent_path), "flavor": "clean-chops"})
            self.assertEqual(code_sil, 400)

    def test_bon_iver_create_presets_registered(self):
        self.assertIn("bon-iver-op1", chop.PRESETS)
        self.assertIn("bon-iver-varispeed", chop.PRESETS)
        self.assertIn("april-base-redline", degrade.PRESETS)
        self.assertIn("22-over-soon-varispeed", degrade.PRESETS)
        self.assertIn("bon-iver-micro-glitch", granulate.PRESETS)
        self.assertIn("33-god-prism-cloud", granulate.PRESETS)

    def test_js_syntax_slice_midi_and_looper_view(self):
        app_js = Path(daw.__file__).resolve().parent / "daw" / "js"
        for name in ("slice_midi.js", "looper_view.js"):
            r = subprocess.run(["node", "--check", str(app_js / name)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"node --check failed on {name}: {r.stderr}")


if __name__ == "__main__":
    unittest.main()
