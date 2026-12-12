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


class CriticFixes(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.dir = Path(self._td.name)

    def write(self, y, name="c.wav"):
        p = self.dir / name
        sf.write(str(p), y, SR, subtype="FLOAT")
        return p

    # 3: a nudge near the start of the clip or span
    def test_negative_nudge_near_the_start_is_refused_not_rendered_wrong(self):
        for t0, ms in ((0.05, -80), (0.02, -30), (0.0, -10)):
            with self.assertRaises(ValueError, msg=(t0, ms)):
                TA.validate_edits([{"t0": t0, "t1": t0 + 0.5, "nudge_ms": ms}], 2.0)
        TA.validate_edits([{"t0": 0.5, "t1": 1.0, "nudge_ms": -80}], 2.0)
        TA.validate_edits([{"t0": 0.2, "t1": 1.0, "nudge_ms": -40}], 2.0)
        # a span starting at 10 s: the person's clip starts there, so the first note may not reach back past it
        with self.assertRaises(ValueError):
            TA.validate_edits([{"t0": 10.05, "t1": 10.5, "nudge_ms": -80, "guard_t": 10.0}], 20.0)

    def test_the_time_map_is_always_monotonic_when_a_nudge_is_accepted(self):
        rng = np.random.default_rng(3)
        for _ in range(500):
            t0 = float(rng.uniform(0, 2)); t1 = t0 + float(rng.uniform(0.03, 1.0))
            ms = float(rng.uniform(-80, 80)); guard = float(rng.uniform(0, t0))
            try:
                a, d = TA.nudge_plan(t0, t1, ms, guard)
            except ValueError:
                continue
            self.assertGreaterEqual(a, guard - 1e-9)
            self.assertTrue(0 <= (t0 - a) and (t0 - a) + d > 0 and (t1 - a) > (t0 - a) + d, (t0, t1, ms, guard))

    # 4: neighbours
    def test_a_nudge_never_reaches_into_the_note_before(self):
        with self.assertRaises(ValueError):                         # touching halves: no room in front
            TA.validate_edits([{"t0": 1.0, "t1": 1.5, "shift_cents": 20}, {"t0": 1.5, "t1": 2.0, "shift_cents": 20, "nudge_ms": -60}], 3.0)
        y = np.concatenate([np.zeros(int(0.5 * SR)), tone(60, 0.5), np.zeros(int(0.2 * SR)), tone(64, 0.5), np.zeros(int(0.3 * SR))])
        p = self.write(y)
        out = self.dir / "o.wav"
        r = TA.apply_note_edits(p, out, [{"t0": 0.5, "t1": 1.0, "shift_cents": 10}, {"t0": 1.2, "t1": 1.7, "shift_cents": 10, "nudge_ms": -60}], verify=False)
        z, _ = sf.read(str(out))
        z = z if z.ndim == 1 else z.mean(1)
        self.assertEqual(r["nudge_dropped"], 0)
        self.assertEqual(r["clicks"], 0, r)
        self.assertAlmostEqual(onset_time(z[int(1.0 * SR):]) + 1.0, 1.14, delta=0.02)

    def test_overlapping_pitch_envelopes_never_add_past_the_cap(self):
        seen = []
        real = TA._shift_rubberband
        TA._shift_rubberband = lambda yy, sr, curve: seen.append(float(np.abs(curve).max())) or yy
        self.addCleanup(setattr, TA, "_shift_rubberband", real)
        p = self.write(np.concatenate([tone(60, 2.0), np.zeros(SR // 2)]))
        TA.apply_note_edits(p, self.dir / "o.wav", [{"t0": 0.2, "t1": 1.0, "shift_cents": 25}, {"t0": 1.0, "t1": 1.8, "shift_cents": 25, "gain_db": 1}], engine="rubberband", verify=False)
        self.assertTrue(seen and max(seen) <= 25.0 + 1e-9, seen)

    # 7: no pitch change without Rubber Band; timing edges are checked
    def test_fallback_keeps_the_pitch_of_a_short_nudged_note(self):
        y = np.concatenate([np.zeros(int(0.5 * SR)), tone(69, 0.15, 0.4), np.zeros(int(0.6 * SR))])
        p = self.write(y)
        real = TA._rubberband_ok
        TA._rubberband_ok = lambda: False
        self.addCleanup(setattr, TA, "_rubberband_ok", real)
        r = TA.apply_note_edits(p, self.dir / "o.wav", [{"t0": 0.5, "t1": 0.65, "nudge_ms": 80, "guard_t": 0.0}], verify=False)
        z, _ = sf.read(str(self.dir / "o.wav"))
        z = z if z.ndim == 1 else z.mean(1)
        seg = z[int(0.59 * SR):int(0.64 * SR)]
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 16))
        peak = np.argmax(spec) * SR / (1 << 16)
        self.assertAlmostEqual(peak, 440.0, delta=8.0)               # a stretch would have moved it by over an octave
        self.assertEqual(r["clicks"], 0, r)

    def test_timing_edges_are_reported_to_the_click_check(self):
        y = np.concatenate([np.zeros(int(0.5 * SR)), tone(60, 0.6), np.zeros(int(0.4 * SR))])
        out, done, edges = TA._apply_timing(y[:, None], SR, [(0.5, 1.1, 40.0, 0.0)])
        self.assertEqual(len(done), 1)
        self.assertEqual(len(edges), 2)

    # randomised: pitch, nudge, split halves and neighbours on a sweep
    def random_sets(self, rb, count, with_pitch):
        dur = 6.0
        t = np.arange(int(dur * SR)) / SR
        sweep = 0.3 * np.sin(2 * np.pi * (200 * t + (600 / (2 * dur)) * t ** 2))         # 200 -> 800 Hz
        p = self.write(sweep[:, None] if False else sweep, "sweep.wav")
        real = TA._rubberband_ok
        if not rb:
            TA._rubberband_ok = lambda: False
            self.addCleanup(setattr, TA, "_rubberband_ok", real)
        rng = np.random.default_rng(int(os.environ.get("TA_SEED", 0)) + (11 if rb else 12))
        for k in range(count):
            edits, t0 = [], float(rng.uniform(0.2, 0.6))
            while t0 < dur - 0.6 and len(edits) < 6:
                ln = float(rng.uniform(0.12, 0.7))
                t1 = min(t0 + ln, dur - 0.1)
                pieces = [(t0, t1)]
                if rng.random() < 0.35 and t1 - t0 > 0.1:                   # a split: two touching halves
                    m = t0 + float(rng.uniform(0.04, t1 - t0 - 0.04))
                    pieces = [(t0, m), (m, t1)]
                for (a, b) in pieces:
                    e = {"t0": round(a, 4), "t1": round(b, 4)}
                    if with_pitch and rng.random() < 0.6:
                        e["shift_cents"] = float(rng.uniform(-25, 25))
                    if rng.random() < 0.6:
                        e["nudge_ms"] = float(rng.uniform(-80, 80))
                    if rng.random() < 0.3:
                        e["gain_db"] = float(rng.uniform(-4, 4))
                    edits.append(e)
                t0 = t1 + float(rng.choice([0.0, 0.0, 0.05, 0.12, 0.3]))
            ok = []
            prev = 0.0
            for e in edits:                                                  # what the editor would send: drop nudges it would refuse
                e = dict(e)
                try:
                    TA.validate_edits(ok + [e], dur)
                except ValueError:
                    e.pop("nudge_ms", None)
                    TA.validate_edits(ok + [e], dur)
                ok.append(e)
            out = self.dir / f"r{rb}{k}.wav"
            r = TA.apply_note_edits(p, out, ok, verify=False)
            z, sr = sf.read(str(out))
            self.assertEqual(len(z), len(sweep))
            self.assertFalse(np.isnan(z).any())
            self.assertLessEqual(float(np.abs(z).max()), 1.0)
            self.assertEqual(r["clicks"], 0, (k, ok, r))
            for q in r.get("notes", []):
                self.assertLessEqual(abs(q["asked_cents"]), 25.0)
            # the time map of every accepted nudge is monotonic
            gprev = 0.0
            for e in ok:
                if e.get("nudge_ms"):
                    a, d = TA.nudge_plan(e["t0"], e["t1"], e["nudge_ms"], max(gprev, 0.0))
                    self.assertTrue(e["t0"] - a + d > 0 and e["t1"] - a > e["t0"] - a + d)
                gprev = e["t1"]
            self.assertEqual(r["nudge_dropped"], 0, (ok, r))

    @unittest.skipUnless(TA._rubberband_ok(), "Rubber Band is not installed")
    def test_random_edit_sets_with_rubber_band(self):
        self.random_sets(True, 8, True)

    def test_random_edit_sets_with_the_crossfaded_fallback(self):
        self.random_sets(False, 10, False)


if __name__ == "__main__":
    unittest.main()
