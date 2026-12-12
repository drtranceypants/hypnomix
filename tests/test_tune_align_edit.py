"""Tune & Align editing (backend): edited note boundaries are validated, touching edits merge, a start-time nudge moves
only that note's start (and stays +-80 ms), "Allow bigger moves" raises the pitch cap only when asked, and "Align to"
pulls note starts part of the way toward a guide (near onsets only, halfway)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

os.environ.setdefault("HYPNOMIX_NO_CACHE", "1")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_tune_align as TA   # noqa: E402

SR = 44100


def tone(midi, dur, amp=0.3):
    t = np.arange(int(dur * SR)) / SR
    y = amp * np.sin(2 * np.pi * 440 * 2 ** ((midi - 69) / 12) * t)
    return y * np.minimum(1, np.minimum(t / 0.01, (dur - t) / 0.02))


def onset_time(y, thr=0.05):
    return float(np.argmax(np.abs(y) > thr)) / SR


class Validate(unittest.TestCase):
    def test_accepts_sorted_separate_notes(self):
        self.assertTrue(TA.validate_edits([{"t0": 0.1, "t1": 0.5}, {"t0": 0.5, "t1": 1.0}], 2.0))

    def test_refuses_bad_boundaries_with_plain_sentences(self):
        bad = [
            ([{"t0": 0.5, "t1": 0.1}], "ends before"),
            ([{"t0": 0.1, "t1": 0.12}], "shorter than 30 ms"),
            ([{"t0": 1.9, "t1": 2.5}], "outside the clip"),
            ([{"t0": -0.5, "t1": 0.5}], "outside the clip"),
            ([{"t0": 0.6, "t1": 0.9}, {"t0": 0.1, "t1": 0.5}], "out of order"),
            ([{"t0": 0.1, "t1": 0.6}, {"t0": 0.4, "t1": 0.9}], "overlaps"),
            ([{"t0": 0.1, "t1": 0.6, "nudge_ms": 90}], "most is 80 ms"),
            ([{"t0": 0.1, "t1": 0.14, "nudge_ms": 40}], "shorter than 30 ms"),
        ]
        for edits, word in bad:
            with self.assertRaises(ValueError, msg=str(edits)) as cm:
                TA.validate_edits(edits, 2.0)
            self.assertIn(word, str(cm.exception))

    def test_touching_split_edits_merge_into_one(self):
        m = TA.merge_touching([{"t0": 0.0, "t1": 0.5, "shift_cents": -10}, {"t0": 0.5, "t1": 1.0, "shift_cents": -10},
                               {"t0": 1.0, "t1": 1.5, "shift_cents": 8}])
        self.assertEqual([(e["t0"], e["t1"], e["shift_cents"]) for e in m], [(0.0, 1.0, -10.0), (1.0, 1.5, 8.0)])


class Render(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.dir = Path(self._td.name)

    def clip(self):
        y = np.concatenate([np.zeros(int(0.5 * SR)), tone(60, 1.0), np.zeros(int(0.4 * SR)), tone(64, 1.0), np.zeros(int(0.3 * SR))])
        p = self.dir / "c.wav"
        sf.write(str(p), y, SR, subtype="FLOAT")
        return p, y

    def test_apply_refuses_overlapping_edits_and_bigger_moves_unless_asked(self):
        p, _ = self.clip()
        with self.assertRaises(ValueError):
            TA.apply_note_edits(p, self.dir / "o.wav", [{"t0": 0.5, "t1": 1.5, "shift_cents": 10}, {"t0": 1.0, "t1": 2.0, "shift_cents": 10}], verify=False)
        with self.assertRaises(ValueError):
            TA.apply_note_edits(p, self.dir / "o.wav", [{"t0": 0.5, "t1": 1.5, "shift_cents": 60}], verify=False)
        r = TA.apply_note_edits(p, self.dir / "o.wav", [{"t0": 0.5, "t1": 1.5, "shift_cents": 60}], verify=False, allow_bigger=True)
        self.assertEqual(r["budget"]["max_shift_cents"], TA.BIG_SHIFT_C)
        with self.assertRaises(ValueError):
            TA.apply_note_edits(p, self.dir / "o2.wav", [{"t0": 0.5, "t1": 1.5, "shift_cents": 150}], verify=False, allow_bigger=True)

    def test_nudge_moves_only_that_notes_start_and_keeps_length(self):
        p, y = self.clip()
        for engine_rb in (True, False):
            real = TA._rubberband_ok
            if not engine_rb:
                TA._rubberband_ok = lambda: False
            try:
                out = self.dir / f"n{engine_rb}.wav"
                r = TA.apply_note_edits(p, out, [{"t0": 0.5, "t1": 1.5, "nudge_ms": 60}, {"t0": 1.9, "t1": 2.9}], verify=False)
            finally:
                TA._rubberband_ok = real
            z, _ = sf.read(str(out))
            z = z.reshape(len(z), -1).mean(1) if z.ndim > 1 else z
            self.assertEqual(len(z), len(y))
            self.assertEqual(r["nudged"], 1)
            self.assertEqual(r["clicks"], 0, r)
            self.assertAlmostEqual(onset_time(z[:int(1.0 * SR)]), 0.56, delta=0.02)
            self.assertAlmostEqual(onset_time(z[int(1.7 * SR):]) + 1.7, 1.9, delta=0.03)   # the second note stayed put
            self.assertLess(float(np.abs(z[:int(0.3 * SR)]).max()), 1e-3)                 # nothing leaked before

    def test_nudge_earlier_and_with_pitch(self):
        p, y = self.clip()
        out = self.dir / "e.wav"
        r = TA.apply_note_edits(p, out, [{"t0": 0.5, "t1": 1.5, "nudge_ms": -50, "shift_cents": -12}], verify=False)
        z, _ = sf.read(str(out))
        z = z if z.ndim == 1 else z.mean(1)
        self.assertAlmostEqual(onset_time(z[:int(1.0 * SR)]), 0.45, delta=0.02)
        self.assertEqual(r["clicks"], 0)

    def test_one_note_preview_with_nudge(self):
        p, _ = self.clip()
        rep = TA.preview(p, [{"t0": 0.5, "t1": 1.5, "nudge_ms": 40}, {"t0": 1.9, "t1": 2.9, "shift_cents": 5}], 0.4, 1.4)
        self.assertEqual(rep["edits_applied"], 1)
        z, _ = sf.read(rep["out"])
        self.assertAlmostEqual(len(z) / SR, 1.0, delta=0.01)


class Align(unittest.TestCase):
    def test_pulls_halfway_only_near_onsets(self):
        notes = [{"id": "a", "t0": 1.00}, {"id": "b", "t0": 2.00}, {"id": "c", "t0": 3.00}, {"id": "d", "t0": 4.00}]
        guide = [1.04, 2.07, 2.995, 3.9]       # +40 ms, +70 ms (too far), -5 ms, -100 ms (too far)
        got = {s["id"]: s for s in TA.align_suggestions(notes, guide)}
        self.assertEqual(set(got), {"a"}.union({"c"}) if abs(0.005) >= 0.004 else {"a"})
        self.assertAlmostEqual(got["a"]["nudge_ms"], 20.0, delta=0.1)           # halfway, never the full 40
        self.assertAlmostEqual(got["c"]["nudge_ms"], -2.5, delta=0.1)

    def test_offset_and_cap_and_empty(self):
        s = TA.align_suggestions([{"id": "a", "t0": 5.0}], [1.0], offset_s=4.05)
        self.assertAlmostEqual(s[0]["nudge_ms"], 25.0, delta=0.1)
        self.assertEqual(TA.align_suggestions([{"id": "a", "t0": 5.0}], []), [])
        self.assertLessEqual(abs(TA.align_suggestions([{"id": "a", "t0": 1.0}], [1.058])[0]["nudge_ms"]), TA.MAX_NUDGE_MS)

    def test_guide_onsets_find_note_starts_and_route_works(self):
        with tempfile.TemporaryDirectory() as td:
            y = np.concatenate([np.zeros(int(0.5 * SR)), tone(60, 0.5), np.zeros(int(0.5 * SR)), tone(67, 0.5), np.zeros(int(0.3 * SR))])
            g = Path(td) / "g.wav"
            sf.write(str(g), y, SR, subtype="FLOAT")
            on = TA.guide_onsets(g)
            self.assertTrue(any(abs(t - 0.5) < 0.05 for t in on) and any(abs(t - 1.5) < 0.05 for t in on), on)
            r = TA._route_align({"guide": str(g), "notes": [{"id": "x", "t0": 0.54}, {"id": "y", "t0": 1.5}], "offset_s": 0.0})
            ids = {s["id"] for s in r["suggestions"]}
            self.assertIn("x", ids)
            self.assertEqual(r["fraction"], 0.5)


if __name__ == "__main__":
    unittest.main()
