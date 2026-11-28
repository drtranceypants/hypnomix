"""Tests for `hypnomix tighten` on REAPER (.rpp) projects (and the HypnoMix Studio one-sentence notice)."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix import project
from hypnomix.project import rpp_edit
from hypnomix.session import tighten

SR = 44100


def _click_wav(path, hit_times, dur=4.5, sr=SR, ghosts=()):
    """Generate a mono WAV with crisp percussive clicks at `hit_times` (and quiet ghost hits at `ghosts`)."""
    n = int(dur * sr)
    y = np.zeros(n, dtype=np.float32)
    t = np.arange(int(0.025 * sr)) / sr
    click = (np.sin(2 * np.pi * 1200 * t) * np.exp(-t / 0.004) * 0.85).astype(np.float32)
    for ht in hit_times:
        i = int(round(ht * sr))
        end = min(n, i + len(click))
        if i >= 0 and end > i:
            y[i:end] += click[: end - i]
    for gt in ghosts:
        i = int(round(gt * sr))
        end = min(n, i + len(click))
        if i >= 0 and end > i:
            y[i:end] += click[: end - i] * 0.12
    sf.write(str(path), y, sr, subtype="PCM_24")


def _make_rpp(wav_rel, extra_item="", tempo_map=False):
    tempo_env = (
        "  <TEMPOENVEX\n"
        "    EGUIDSTATE {00000000-0000-0000-0000-000000000000}\n"
        "    ACT 1 -1\n"
        "    PT 0 120 1\n"
        "    PT 2 128 1\n"
        "  >\n"
        if tempo_map
        else "  <TEMPOENVEX\n"
        "    EGUIDSTATE {00000000-0000-0000-0000-000000000000}\n"
        "    ACT 0 -1\n"
        "  >\n"
    )
    return (
        '<REAPER_PROJECT 0.1 "7.86/macOS-arm64" 1764000000\n'
        "  TEMPO 120 4 4\n"
        "  SAMPLERATE 44100 0 0\n"
        f"{tempo_env}"
        "  <TRACK {11111111-1111-1111-1111-111111111111}\n"
        "    NAME Drums\n"
        "    VOLPAN 1 0 -1 -1 1\n"
        "    MUTESOLO 0 0 0\n"
        "    IPHASE 0\n"
        "    ISBUS 0 0\n"
        "    FX 1\n"
        "    <ITEM\n"
        "      POSITION 0\n"
        "      SNAPOFFS 0\n"
        "      LENGTH 4.5\n"
        "      LOOP 0\n"
        "      ALLTAKES 0\n"
        "      FADEIN 1 0 0 1 0 0 0\n"
        "      FADEOUT 1 0 0 1 0 0 0\n"
        "      MUTE 0 0\n"
        "      SEL 0\n"
        "      IGUID {22222222-2222-2222-2222-222222222222}\n"
        "      IID 1\n"
        '      NAME "Drums take 1"\n'
        "      VOLPAN 1 0 1 -1\n"
        "      SOFFS 0\n"
        "      PLAYRATE 1 1 0 -1 0 0.0025\n"
        "      CHANMODE 0\n"
        "      GUID {33333333-3333-3333-3333-333333333333}\n"
        "      <SOURCE WAVE\n"
        f'        FILE "{wav_rel}"\n'
        "      >\n"
        "    >\n"
        f"{extra_item}"
        "  >\n"
        ">\n"
    )


def _run_cli(argv):
    old_argv = sys.argv
    out, err = io.StringIO(), io.StringIO()
    code = 0
    try:
        sys.argv = ["hypnomix tighten", *argv]
        with redirect_stdout(out), redirect_stderr(err):
            tighten.main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    finally:
        sys.argv = old_argv
    return code, out.getvalue(), err.getvalue()


class TestTightenReaper(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        # 120 BPM: quarter notes every 0.5 s.
        # Hits at 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0 s with offsets:
        #   two hits within keep-within (8 ms): 0 ms, +3 ms
        #   six hits pushed 15-30 ms off the grid
        self.grid_times = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0]
        self.offsets_s = [0.000, 0.003, 0.020, -0.025, 0.030, -0.018, 0.028, -0.015]
        self.hit_times = [g + o for g, o in zip(self.grid_times, self.offsets_s)]
        # Quiet ghost hits between beats so all 8 main hits sit above TM.GHOST_PCT (60%)
        ghosts = [0.15 + 0.25 * k for k in range(16) if all(abs((0.15 + 0.25 * k) - h) > 0.08 for h in self.hit_times)]
        self.wav = self.root / "drums.wav"
        _click_wav(self.wav, self.hit_times, dur=4.5, ghosts=ghosts)

    def tearDown(self):
        self.tmp.cleanup()

    def test_apply_stretch_markers_and_bounds(self):
        src = self.root / "Demo.rpp"
        out = self.root / "Demo (tighter).rpp"
        src.write_text(_make_rpp("drums.wav"), encoding="utf-8")
        orig_bytes = src.read_bytes()

        code, stdout, stderr = _run_cli([
            str(src), "--track", "Drums",
            "--strength", "0.5", "--grid", "4",
            "--keep-within", "8", "--max-ms", "12",
            "--apply", str(out),
        ])
        self.assertEqual(code, 0, msg=f"stdout={stdout}\nstderr={stderr}")
        self.assertTrue(out.exists())
        # Source project untouched
        self.assertEqual(src.read_bytes(), orig_bytes)
        # Structure check passes
        self.assertEqual(rpp_edit.check(src, out), [])

        p = project.load(out)
        clip = p.track("Drums").clips[0]
        marks = clip.take.stretch
        self.assertIsNotNone(marks)
        self.assertGreaterEqual(len(marks), 7)

        unmoved, moved = 0, 0
        for tau, src_s in marks:
            grid_t = round(src_s / 0.5) * 0.5
            move_ms = (tau - src_s) * 1000.0
            # Never move more than --max-ms (12 ms)
            self.assertLessEqual(abs(move_ms), 12.0 + 1e-6)
            err_before = src_s - grid_t
            err_after = tau - grid_t
            if abs(err_before) * 1000.0 <= 8.0:
                # Hits within --keep-within stay unmoved
                self.assertAlmostEqual(tau, src_s, places=6)
                unmoved += 1
            else:
                # Moved hits end within (1 - strength) of their error (unless capped by --max-ms)
                expected_move = float(np.clip(-err_before * 0.5, -0.012, 0.012))
                self.assertAlmostEqual(tau - src_s, expected_move, delta=0.001)
                self.assertLess(abs(err_after), abs(err_before))
                moved += 1
        self.assertGreaterEqual(unmoved, 1)
        self.assertGreaterEqual(moved, 4)

    def test_existing_stretch_markers_skipped_and_named(self):
        extra = (
            "    <ITEM\n"
            "      POSITION 4.5\n"
            "      SNAPOFFS 0\n"
            "      LENGTH 4.5\n"
            "      LOOP 0\n"
            "      ALLTAKES 0\n"
            "      FADEIN 1 0 0 1 0 0 0\n"
            "      FADEOUT 1 0 0 1 0 0 0\n"
            "      MUTE 0 0\n"
            "      SEL 0\n"
            "      IGUID {44444444-4444-4444-4444-444444444444}\n"
            "      IID 2\n"
            '      NAME "Already Stretched"\n'
            "      VOLPAN 1 0 1 -1\n"
            "      SOFFS 0\n"
            "      PLAYRATE 1 1 0 -1 0 0.0025\n"
            "      SM 0.5 0.5 + 1.0 1.0\n"
            "      CHANMODE 0\n"
            "      GUID {55555555-5555-5555-5555-555555555555}\n"
            "      <SOURCE WAVE\n"
            '        FILE "drums.wav"\n'
            "      >\n"
            "    >\n"
        )
        src = self.root / "Demo.rpp"
        out = self.root / "Demo (tighter).rpp"
        src.write_text(_make_rpp("drums.wav", extra_item=extra), encoding="utf-8")

        code, stdout, stderr = _run_cli([
            str(src), "--track", "Drums", "--grid", "4", "--apply", str(out),
        ])
        self.assertEqual(code, 0, msg=f"stdout={stdout}\nstderr={stderr}")
        self.assertIn("Already Stretched", stdout)
        self.assertEqual(rpp_edit.check(src, out), [])

    def test_tempo_map_refused(self):
        src = self.root / "Mapped.rpp"
        src.write_text(_make_rpp("drums.wav", tempo_map=True), encoding="utf-8")

        code, stdout, stderr = _run_cli([str(src), "--track", "Drums"])
        self.assertEqual(code, 2)
        self.assertIn("tempo map", (stdout + stderr).lower())

    def test_bad_inputs_refused_in_one_sentence(self):
        src = self.root / "Demo.rpp"
        src.write_text(_make_rpp("drums.wav"), encoding="utf-8")
        (self.root / "sub").mkdir()
        for argv in ([str(self.root / "Missing.rpp"), "--track", "Drums"],
                     [str(src), "--track", "Drums", "--apply", str(self.root / "sub" / "Demo (tighter).rpp")],
                     [str(src), "--track", "Drums", "--apply", str(self.root / "Demo (tighter).als")],
                     [str(src), "--track", "Drums", "--apply", str(src)],
                     [str(src), "--track", "Drums", "--strength", "0.95"]):
            code, stdout, stderr = _run_cli(argv)
            self.assertEqual(code, 2, msg=f"{argv}: stdout={stdout}\nstderr={stderr}")
            self.assertEqual(len(stderr.strip().splitlines()), 1, msg=stderr)
        self.assertFalse((self.root / "sub" / "Demo (tighter).rpp").exists())

    def test_preview_renders_before_and_after(self):
        src = self.root / "Demo.rpp"
        prev = self.root / "preview"
        src.write_text(_make_rpp("drums.wav"), encoding="utf-8")

        code, stdout, stderr = _run_cli([
            str(src), "--track", "Drums", "--grid", "4", "--preview", str(prev),
        ])
        self.assertEqual(code, 0, msg=f"stdout={stdout}\nstderr={stderr}")
        self.assertTrue((prev / "Drums A (as played).wav").exists())
        self.assertTrue((prev / "Drums B (tighter).wav").exists())
        self.assertTrue((prev / "Drums B (tighter) + click.wav").exists())

    def test_ardour_prints_one_sentence(self):
        ard = self.root / "Demo.ardour"
        ard.write_text("<Session/>\n", encoding="utf-8")

        code, stdout, stderr = _run_cli([str(ard), "--track", "Drums"])
        self.assertEqual(code, 0)
        lines = [l for l in stdout.strip().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)
        self.assertIn("warp handles", lines[0].lower())
        self.assertNotIn("ardour", lines[0].lower())


if __name__ == "__main__":
    unittest.main()
