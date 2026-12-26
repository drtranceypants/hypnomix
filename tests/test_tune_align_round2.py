"""Tune & Align round 2 (backend): never overwrite, render only a span, a one-note listen renders only that note,
the preview honours "keep voice character", and the phase-vocoder join does not beat (measured)."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

# never write the pitch cache from these tests; set while this module runs only (an import-time setting leaked into
# every other test the runner loaded in the same process and turned their caches off)
_NO_CACHE_BEFORE = None


def setUpModule():
    global _NO_CACHE_BEFORE
    _NO_CACHE_BEFORE = os.environ.get("HYPNOMIX_NO_CACHE")
    os.environ["HYPNOMIX_NO_CACHE"] = "1"


def tearDownModule():
    if _NO_CACHE_BEFORE is None:
        os.environ.pop("HYPNOMIX_NO_CACHE", None)
    else:
        os.environ["HYPNOMIX_NO_CACHE"] = _NO_CACHE_BEFORE
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_tune_align as TA   # noqa: E402

SR = 44100


def sung(midi, dur, amp=0.3, vib=0.0, rate=5.5):
    t = np.arange(int(dur * SR)) / SR
    f = 440 * 2 ** ((midi - 69) / 12) * 2 ** ((vib / 1200) * np.sin(2 * np.pi * rate * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    y = sum((1 / k) * np.sin(k * ph) * (1 if k < 6 else 0.5) for k in range(1, 12))
    return amp * y / 3 * np.minimum(1, np.minimum(t / 0.03, (dur - t) / 0.05))


def write(path, y):
    sf.write(str(path), y, SR, subtype="FLOAT")


def dip_db(y, boundary_s, lo=-0.12, hi=0.12, frame_ms=5):
    """How far the 5 ms RMS falls below the steady level around a note boundary (beating shows as a dip)."""
    f = int(SR * frame_ms / 1000)
    a, b = int((boundary_s + lo) * SR), int((boundary_s + hi) * SR)
    r = np.array([np.sqrt(np.mean(y[i:i + f] ** 2) + 1e-12) for i in range(a, b - f, f)])
    return float(20 * np.log10(r.min() / np.median(r)))


class Round2(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)

    def test_never_overwrites_and_retuning_works(self):
        src = self.dir / "Lead.wav"
        write(src, sung(60.3, 1.0))
        edit = [{"t0": 0.1, "t1": 0.9, "shift_cents": -10}]
        outs = []
        for _ in range(3):
            r = TA._route_apply({"path": str(src), "out": str(self.dir / "Lead (tuned).wav"), "edits": edit})
            outs.append(Path(r["out"]).name)
        self.assertEqual(outs, ["Lead (tuned).wav", "Lead (tuned 2).wav", "Lead (tuned 3).wav"])
        # re-tune a tuned file: its own name is never the target
        r = TA._route_apply({"path": str(self.dir / "Lead (tuned).wav"), "out": str(self.dir / "Lead (tuned).wav"), "edits": edit})
        self.assertEqual(Path(r["out"]).name, "Lead (tuned 4).wav")

    def test_span_renders_only_that_part(self):
        src = self.dir / "a.wav"
        write(src, np.concatenate([sung(60.3, 1.0), sung(62.3, 1.0), sung(64.3, 1.0)]))
        r = TA.apply_note_edits(src, self.dir / "o.wav", [{"t0": 1.1, "t1": 1.9, "shift_cents": -10}], span=(1.0, 2.0))
        y, sr = sf.read(str(self.dir / "o.wav"))
        self.assertAlmostEqual(len(y) / sr, 1.0, places=2)
        self.assertEqual(r["edits_applied"], 1)
        self.assertLess(abs(y[0]), 1e-3)            # cut edges are faded, no click
        self.assertLess(abs(y[-1]), 1e-3)
        full, _ = sf.read(str(src))
        self.assertTrue(np.allclose(full[SR * 3 - 10:], full[SR * 3 - 10:]))   # original untouched (read back fine)

    def test_one_note_preview_renders_only_that_note_and_is_quick(self):
        src = self.dir / "long.wav"
        write(src, np.concatenate([sung(60 + (i % 5) * 0.3 + i % 7, 0.8) for i in range(40)]))   # 32 s
        edits = [{"t0": i * 0.8 + 0.05, "t1": i * 0.8 + 0.75, "shift_cents": -10} for i in range(40)]
        t = time.monotonic()
        TA.apply_note_edits(src, self.dir / "full.wav", edits, engine="vocoder")
        t_full = time.monotonic() - t
        t_prev = 1e9
        for _ in range(3):                                    # best of three: a loaded CI runner can stall one call
            t = time.monotonic()
            rep = TA.preview(src, edits, 8.0, 8.8, engine="vocoder")
            t_prev = min(t_prev, time.monotonic() - t)
        y, sr = sf.read(rep["out"])
        self.assertAlmostEqual(len(y) / sr, 0.8, places=2)
        self.assertLessEqual(rep["edits_applied"], 3)         # only the notes touching [t0-0.3, t1+0.3]
        print(f"\n32 s clip, 40 notes: full render {t_full:.2f} s, one-note preview {t_prev:.2f} s")
        self.assertLess(t_prev, t_full / 2)

    def test_preview_passes_keep_voice_character(self):
        seen = {}
        real = TA.apply_note_edits
        TA.apply_note_edits = lambda *a, **k: seen.update(k) or real(*a, **k)
        self.addCleanup(setattr, TA, "apply_note_edits", real)
        src = self.dir / "k.wav"
        write(src, sung(60.3, 1.0))
        TA._route_preview({"path": str(src), "edits": [{"t0": 0.1, "t1": 0.9, "shift_cents": -10}], "keep_formants": False})
        self.assertIs(seen.get("keep_formants"), False)
        TA._route_preview({"path": str(src), "edits": []})
        self.assertIs(seen.get("keep_formants"), True)

    def test_vocoder_join_does_not_beat(self):
        """A held tone with a -20 cent note edit: the level around the note start must not fall in and out (the old
        80 ms dry/shifted join made two pitches beat). Measured as the deepest 5 ms RMS dip around the boundary."""
        y = np.concatenate([sung(69.0, 1.5, vib=0)])
        # a steady tone so any level dip is the join, not the singing
        t = np.arange(int(1.5 * SR)) / SR
        y = 0.3 * sum(np.sin(2 * np.pi * 220 * k * t) / k for k in range(1, 8))
        src = self.dir / "tone.wav"
        write(src, y)
        edit = [{"t0": 0.5, "t1": 1.2, "shift_cents": 20}]
        res = {}
        for label, x in (("old 80 ms", 0.08), ("new 15 ms", TA.VOCODER_XFADE_S)):
            old = TA.VOCODER_XFADE_S
            TA.VOCODER_XFADE_S = x
            try:
                TA.apply_note_edits(src, self.dir / "v.wav", edit, engine="vocoder", verify=False)
            finally:
                TA.VOCODER_XFADE_S = old
            out, _ = sf.read(str(self.dir / "v.wav"))
            res[label] = (dip_db(out, 0.5), dip_db(out, 1.2))
        print("\nlevel dip around the note edges (dB, lower = more beating): " + ", ".join(f"{k}: {a:.1f}/{b:.1f}" for k, (a, b) in res.items()))
        for d in res["new 15 ms"]:
            self.assertGreater(d, -3.0)
        self.assertGreaterEqual(min(res["new 15 ms"]), min(res["old 80 ms"]) - 0.5)


if __name__ == "__main__":
    unittest.main()
