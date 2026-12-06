"""The Create foundation: params, notes, timemap, smf, sheet, rng, synth, audio, out, and the shared fixture song.

Everything is synthesised in temporary folders; no audio is stored in the repository.
"""
import argparse
import io
import json
import math
import os
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.create import CreateError, audio, notes as N, out as O, params as P, rng as R, sheet as S, smf, synth  # noqa: E402
from hypnomix.create.timemap import TimeMap                    # noqa: E402
from hypnomix.session import beats as B                        # noqa: E402

_SONGS = {}


def song(**kw):
    key = json.dumps(kw, sort_keys=True)
    if key not in _SONGS:
        _SONGS[key] = F.song(**kw)
    return _SONGS[key]


class Tmp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()


# ================================================================ params
PARAMS = {
    "density": P.Param(0.5, 0.0, 1.0, 0.05, "float", "how busy"),
    "octave": P.Param(3, 1, 6, 1, "int", "the octave", unit="oct"),
    "style": P.Param("steady", kind="choice", choices=("steady", "pushed"), help="how it moves"),
    "ghosts": P.Param(True, kind="bool", help="quiet extra notes"),
}
PRESETS = {"sparse": {"density": 0.2, "ghosts": False, "_desc": "few notes"}, "high": {"octave": 5}}


class ParamsTest(unittest.TestCase):
    def parse(self, argv):
        ap = argparse.ArgumentParser()
        P.add_args(ap, PARAMS, PRESETS)
        return ap.parse_args(argv)

    def test_defaults_and_options(self):
        v = P.resolve(self.parse([]), PARAMS, PRESETS)
        self.assertEqual(dict(v), {"density": 0.5, "octave": 3, "style": "steady", "ghosts": True})
        self.assertEqual(v.clipped, [])
        v = P.resolve(self.parse(["--density", "0.9", "--octave", "4", "--style", "pushed", "--no-ghosts"]), PARAMS, PRESETS)
        self.assertEqual(dict(v), {"density": 0.9, "octave": 4, "style": "pushed", "ghosts": False})
        self.assertEqual(v.given, {"density", "octave", "style", "ghosts"})
        self.assertIsInstance(v["octave"], int)

    def test_preset_fills_only_what_was_left_alone(self):
        v = P.resolve(self.parse(["--preset", "sparse", "--density", "0.7"]), PARAMS, PRESETS)
        self.assertEqual(v["density"], 0.7)                       # the person's value wins
        self.assertIs(v["ghosts"], False)                         # the preset fills this one
        self.assertEqual(v.from_preset, {"ghosts": False})
        self.assertIn("preset sparse", "\n".join(v.report()))
        self.assertEqual(P.resolve({}, PARAMS, PRESETS, preset="high")["octave"], 5)

    def test_out_of_range_is_clipped_and_reported(self):
        v = P.resolve(self.parse(["--density", "1.7", "--octave", "0"]), PARAMS, PRESETS)
        self.assertEqual((v["density"], v["octave"]), (1.0, 1))
        self.assertEqual(len(v.clipped), 2)
        self.assertIn("density 1.7 is above 1", v.clipped[0])
        self.assertTrue(any("note:" in line for line in v.report()))

    def test_errors_are_one_sentence(self):
        with self.assertRaises(CreateError) as c:
            P.resolve({}, PARAMS, PRESETS, preset="nope")
        self.assertIn("unknown preset 'nope'", str(c.exception))
        with self.assertRaises(CreateError):
            P.from_dict({"style": "wild"}, PARAMS)
        with self.assertRaises(CreateError) as c:
            P.from_dict({"bogus": 1}, PARAMS)
        self.assertIn("bogus", str(c.exception))
        with self.assertRaises(SystemExit):
            P.resolve({"density": "abc"}, PARAMS)
        self.assertEqual(P.from_dict({"density": "0.25", "ghosts": "off"}, PARAMS)["ghosts"], False)

    def test_describe_is_json(self):
        d = P.describe(PARAMS)
        json.dumps(d)
        self.assertEqual([x["name"] for x in d], list(PARAMS))
        self.assertEqual(set(d[0]), {"name", "default", "min", "max", "step", "kind", "help", "unit", "choices"})
        self.assertEqual(d[2]["choices"], ["steady", "pushed"])
        pr = P.describe_presets(PRESETS)
        self.assertEqual(pr[0], {"name": "sparse", "desc": "few notes", "values": {"density": 0.2, "ghosts": False}})

    def test_tables_are_checked(self):
        self.assertEqual(P.check_tables(PARAMS, PRESETS), [])
        bad = P.check_tables(PARAMS, {"x": {"density": 3.0}, "y": {"nothing": 1}})
        self.assertEqual(len(bad), 2)
        self.assertTrue(P.check_tables({"a": P.Param(5.0, 0.0, 1.0, kind="float", help="h")}))

    def test_help_text_survives_percent_signs(self):
        ap = argparse.ArgumentParser()
        P.add_args(ap, {"depth": P.Param(10.0, 0.0, 100.0, kind="float", help="how deep, in %")}, None)
        self.assertIn("how deep", ap.format_help())


# ================================================================ notes
class NotesTest(unittest.TestCase):
    def test_slot_grid_is_exact(self):
        self.assertEqual((N.slots(0.25), N.slots(1 / 3), N.slots(0.5)), (3, 4, 6))
        self.assertEqual(N.to_beats(4), 1 / 3)
        self.assertEqual([N.to_beats(N.slots(b / 12)) for b in range(24)], [b / 12 for b in range(24)])

    def test_bar_grid_with_a_short_bar(self):
        g = N.BarGrid([4, 4, 3, 4])
        self.assertEqual([g.start(b) for b in (1, 2, 3, 4, 5)], [0, 4, 8, 11, 15])
        self.assertEqual(g.locate(9.5), (3, 1.5))
        self.assertEqual(g.locate(11), (4, 0))
        self.assertEqual(g.locate(15.5), (5, 0.5))                # past the end: bars of the last length go on
        self.assertEqual(g.locate(-1.0), (0, 3.0))
        self.assertEqual(g.bars_of(7.5, 11.5), [2, 3, 4])
        self.assertEqual(g.length(3), 3)
        self.assertEqual(N.BarGrid(4, n_bars=8).end, 32)
        self.assertEqual(g.slot_beat(3, 18), 9.5)

    def test_notes_and_parts_round_trip(self):
        part = N.Part("Bass", "bass", [N.Note(0, 1, 40, 90), N.Note(1.5, 0.5, 43, 70, 2, "ghost")], {"seed": 3})
        back = N.from_json(json.dumps(N.to_json([part])))
        self.assertEqual(back[0].notes, part.notes)
        self.assertEqual((back[0].name, back[0].role, back[0].meta), ("Bass", "bass", {"seed": 3}))
        self.assertEqual(N.notes_hash(part), N.notes_hash(back))
        part.notes[0].vel = 91
        self.assertNotEqual(N.notes_hash(part), N.notes_hash(back))
        self.assertTrue(N.Part("x", "drums").is_drum and not N.Part("x", "bass").is_drum)

    def test_names(self):
        self.assertEqual((N.pitch_name(60), N.pitch_name(61), N.midi_pitch("A3"), N.midi_pitch("Bb2")), ("C4", "C#4", 57, 46))

    def test_transpose_clamp_deoverlap(self):
        ns = [N.Note(0, 2, 60, 80), N.Note(1, 2, 60, 80), N.Note(1.5, 1, 64, 80)]
        self.assertEqual([n.pitch for n in N.transpose(ns, 2)], [62, 62, 66])
        d = N.deoverlap(ns, "same_pitch")
        self.assertEqual([(n.start_beat, n.length_beat) for n in d if n.pitch == 60], [(0, 1), (1, 2)])
        m = N.deoverlap(ns, "mono")
        self.assertEqual([(n.start_beat, round(n.length_beat, 3)) for n in m], [(0, 1), (1, 0.5), (1.5, 1)])
        c = N.clamp_range([N.Note(0, 1, 30, 80), N.Note(0, 1, 100, 80)], 40, 70)
        self.assertTrue(all(40 <= n.pitch <= 70 for n in c))
        self.assertEqual(N.clamp_range([N.Note(0, 1, 30, 80)], 40, 70, fold=False), [])
        self.assertEqual(len(N.deoverlap([N.Note(0, 1, 60, 80), N.Note(0, 1, 60, 80)])), 1)

    def test_lock_keeps_old_bars_and_cuts_held_notes(self):
        g = N.BarGrid(4, n_bars=4)
        old = [N.Note(b * 4.0, 1, 40, 100, tag="old") for b in range(4)]
        new = [N.Note(b * 4.0, 1, 50, 100, tag="new") for b in range(4)] + [N.Note(3.0, 3.0, 52, 90)]
        out = N.keep_locked_bars(new, old, [2, 3], g)
        self.assertEqual([(n.start_beat, n.tag) for n in out if n.pitch in (40, 50)],
                         [(0.0, "new"), (4.0, "old"), (8.0, "old"), (12.0, "new")])
        held = [n for n in out if n.pitch == 52][0]
        self.assertEqual(held.end, 4.0)                           # cut where locked bar 2 begins
        self.assertEqual(len(N.in_bars(out, g, 2, 3)), 2)
        self.assertEqual(len(N.keep_locked_bars(new, old, [], g)), len(new))


# ================================================================ timemap
class TimeMapTest(Tmp):
    def test_constant(self):
        t = TimeMap.constant(120)
        self.assertEqual((t.sec(8), t.beat(4.0), t.bpm_at(100)), (4.0, 8.0, 120.0))
        np.testing.assert_allclose(t.sec(np.array([0, 1, 2])), [0, 0.5, 1.0])
        self.assertEqual(t.bar_beat(3), 8)
        self.assertEqual(t.bar_of(9.5), (3, 1.5))
        self.assertEqual(TimeMap.constant(100, start_sec=2.0).sec(0), 2.0)

    def test_ramp_matches_the_sets_own_conversion(self):
        pts = [(0, 90), (16, 90), (48, 120), (60, 120), (60, 100), (80, 100)]
        t = TimeMap.from_points(pts)
        beats = np.array([-3.0, 0, 5, 16, 20, 30, 48, 55, 60, 70, 80, 100])
        np.testing.assert_allclose(t.sec(beats), B.beat_seconds(pts, 90, beats), atol=1e-9)
        np.testing.assert_allclose(t.beat(t.sec(beats)), beats, atol=1e-9)
        self.assertEqual(float(t.bpm_at(32)), 105.0)
        self.assertEqual((float(t.bpm_at(59.999)), float(t.bpm_at(60.0))), (120.0, 100.0))   # a step: the new tempo from its beat
        self.assertIn("ramp", t.describe())
        self.assertFalse(t.is_constant)

    def test_a_straight_ramp_is_monotone_and_invertible(self):
        t = TimeMap.from_points([(0, 80), (64, 140)])
        b = np.linspace(-4, 70, 500)
        s = t.sec(b)
        self.assertTrue(np.all(np.diff(s) > 0))
        np.testing.assert_allclose(t.beat(s), b, atol=1e-9)

    def test_bar_times_follow_a_wandering_take(self):
        bars = [1.0, 3.0, 5.1, 7.0, 8.9]
        t = TimeMap.from_bar_times(bars, 4)
        self.assertEqual(float(t.sec(0)), 1.0)
        np.testing.assert_allclose(t.sec([0, 4, 8, 12, 16]), bars)
        self.assertAlmostEqual(float(t.sec(2)), 2.0)              # steady inside a bar
        self.assertAlmostEqual(float(t.bpm_at(0)), 120.0)
        self.assertAlmostEqual(float(t.bpm_at(4)), 4 * 60 / 2.1, places=6)
        self.assertEqual(t.kind, "bars")
        with self.assertRaises(CreateError):
            TimeMap.from_bar_times([1.0, 1.0, 2.0])
        with self.assertRaises(CreateError):
            TimeMap.from_bar_times([1.0])

    def test_milliseconds_use_the_local_tempo(self):
        t = TimeMap.from_steps([(0, 60), (8, 120)])
        self.assertAlmostEqual(t.ms_to_beats(10, 0), 0.01)       # 10 ms at 60 BPM
        self.assertAlmostEqual(t.ms_to_beats(10, 10), 0.02)      # 10 ms at 120 BPM
        self.assertAlmostEqual(t.beats_to_ms(0.02, 10), 10.0)
        np.testing.assert_allclose(t.ms_to_beats(np.array([10.0, 20.0]), 10), [0.02, 0.04])

    def test_odd_bars(self):
        t = TimeMap.constant(120, beats_per_bar=[4, 4, 3, 4])
        self.assertEqual([t.bar_beat(b) for b in (1, 3, 4, 5, 6)], [0, 8, 11, 15, 19])
        self.assertEqual(t.bar_of(12.0), (4, 1.0))
        self.assertEqual(t.bar_times(2), [0.0, 2.0, 4.0])

    def test_tempo_events_keep_the_file_on_time(self):
        t = TimeMap.from_points([(0, 80), (32, 120)])
        ev = t.tempo_events(32)
        self.assertGreater(len(ev), 10)
        self.assertEqual(ev[0][0], 0.0)
        self.assertEqual(TimeMap.constant(100).tempo_events(64), [(0.0, 100.0)])
        # replay the steps: the time at every whole beat is within a millisecond of the map
        beats = np.arange(0, 33, 1.0)
        secs, cur, t0, b0 = [], ev[0][1], 0.0, 0.0
        idx = 1
        for b in beats:
            while idx < len(ev) and ev[idx][0] <= b:
                t0 += (ev[idx][0] - b0) * 60 / cur
                b0, cur = ev[idx][0], ev[idx][1]
                idx += 1
            secs.append(t0 + (b - b0) * 60 / cur)
        self.assertLess(np.abs(np.array(secs) - t.sec(beats)).max(), 0.001)

    def test_json_round_trip(self):
        t = TimeMap.from_points([(0, 80), (32, 120)], 1.5)
        u = TimeMap.from_json(json.loads(json.dumps(t.to_json())))
        np.testing.assert_allclose(u.sec([0, 7, 40]), t.sec([0, 7, 40]))

    def test_from_a_live_set_reads_its_tempo_automation(self):
        s = song(bars=8, bpm=90, tempo_ramp=(90, 120))
        als = s.write_als(self.tmp / "set")
        t = TimeMap.from_source(als)
        np.testing.assert_allclose(t.sec([0, 8, 16, 32]), s.timemap.sec([0, 8, 16, 32]), atol=1e-6)
        self.assertEqual(t.notes, [])
        flat = song(bars=8, bpm=100)
        t2 = TimeMap.from_source(flat.write_als(self.tmp / "flat"))
        self.assertTrue(t2.is_constant and t2.head_bpm == 100.0)

    def test_from_a_reaper_project_follows_its_tempo_points(self):
        s = song(bars=8, bpm=90, tempo_ramp=(90, 120))
        t = TimeMap.from_source(s.write_rpp(self.tmp / "rpp"))
        self.assertFalse(t.is_constant)                                   # one steady tempo used to be all it gave
        self.assertEqual(float(t.bpm_at(0)), 90.0)
        self.assertEqual(t.notes, [])
        beats = np.arange(0, 33, 1.0)
        self.assertLess(np.abs(t.sec(beats) - s.timemap.sec(beats)).max(), 0.0005)       # the same bar lines as the Live set's ramp
        steady = TimeMap.from_source(song(bars=8, bpm=100).write_rpp(self.tmp / "rpp2"))
        self.assertEqual(steady.notes, [])
        self.assertTrue(steady.is_constant)

    RPP = ['<REAPER_PROJECT 0.1 "7.27/macOS-arm64" 1764000000', "  RIPPLE 0", "  TEMPO {tempo}", "  PLAYRATE 1 0 0.25 4",
           "  SAMPLERATE 44100 0 0", '  RECORD_PATH "" ""', "{env}", ">"]

    def rpp(self, tempo="120 4 4", points=(), name="p.rpp"):
        env = ""
        if points:
            env = "\n".join(["  <TEMPOENVEX"] + [f"    PT {' '.join(str(x) for x in p)}" for p in points] + ["  >"])
        path = self.tmp / name
        path.write_text("\n".join(self.RPP).format(tempo=tempo, env=env) + "\n", encoding="utf-8")
        return path

    def test_a_reaper_tempo_map_with_holds_and_ramps_is_followed_to_a_fraction_of_a_millisecond(self):
        from hypnomix.project import rpp, rpp_midi
        pts = [(0, 90, 0), (20, 110, 1), (30, 110, 0), (40, 70, 0), (50, 140, 1)]       # a ramp, a hold, a ramp down, a hold
        path = self.rpp("100 4 4", pts)
        t = TimeMap.from_source(path)
        truth = rpp_midi.Tempo.from_root(rpp.load(path))               # the rules read back from REAPER 7.86
        qn = np.linspace(0, 140, 561)
        err = np.array([abs(float(t.sec(q)) - truth.sec(q)) for q in qn])
        self.assertLess(err.max(), 0.0005, err.max())
        for s_ in (5.0, 19.9, 20.1, 35.0, 49.0, 80.0):                 # and the other way: seconds to beats
            self.assertAlmostEqual(float(t.beat(s_)), truth.qn(s_), places=2)
        self.assertEqual(t.notes, [])
        self.assertFalse(t.is_constant)

    def test_a_long_or_steep_reaper_ramp_stays_within_a_twentieth_of_a_millisecond(self):
        from hypnomix.project import rpp, rpp_midi
        wobble = [(i * 0.5, 100 + 30 * math.sin(i * 0.3), 0) for i in range(400)]
        for name, pts in (("long", [(0, 60, 0), (300, 180, 0)]), ("short and fast", [(0, 60, 0), (5, 200, 0)]),
                          ("steep", [(0, 40, 0), (2, 300, 0)]), ("down", [(0, 240, 0), (20, 30, 0)]), ("wobble", wobble)):
            path = self.rpp("100 4 4", pts, name=f"{name.replace(' ', '_')}.rpp")
            t = TimeMap.from_source(path)
            truth = rpp_midi.Tempo.from_root(rpp.load(path))
            secs = np.linspace(0, pts[-1][0], 2001)
            err = max(abs(float(t.sec(truth.qn(s_))) - s_) for s_ in secs)
            self.assertLess(err, 5e-5, (name, err))                                  # the first version was 1.3 to 2.0 ms off here
            back = max(abs(float(t.beat(s_)) - truth.qn(s_)) for s_ in secs[::40])
            self.assertLess(back, 5e-4, (name, back))
            self.assertTrue(np.all(np.diff(t.ks) > 0))

    def test_a_reaper_project_holds_its_first_tempo_back_to_time_zero(self):
        from hypnomix.project import rpp, rpp_midi
        path = self.rpp("100 4 4", [(4, 120, 1), (12, 90, 1)])
        t = TimeMap.from_source(path)
        truth = rpp_midi.Tempo.from_root(rpp.load(path))
        for q in (0.0, 3.0, 8.0, 20.0, 40.0):
            self.assertAlmostEqual(float(t.sec(q)), truth.sec(q), places=3)

    def test_a_reaper_project_in_seven_eight_or_six_eight_has_bars_of_its_own_length(self):
        for tempo, bar, meter in (("120 7 8", 3.5, (7, 8)), ("120 6 8", 3.0, (6, 8)), ("120 3 4", 3.0, (3, 4)), ("120 6 4", 6.0, (6, 4)),
                                  ("120 4 4", 4.0, (4, 4)), ("120 5 8", 2.5, (5, 8))):
            t = TimeMap.from_source(self.rpp(tempo, name=f"m{tempo.replace(' ', '_')}.rpp"))
            self.assertEqual(t.bar_beat(2), bar, tempo)
            self.assertEqual(t.bar_beat(5), 4 * bar, tempo)
            self.assertEqual(t.meter, meter, tempo)
            self.assertAlmostEqual(t.bar_sec(3), 2 * bar * 0.5, places=6)          # bars at the tempo, as quarter notes per minute
            says = [n for n in t.notes if "could not be checked" in n]
            self.assertEqual(len(says), 1 if meter[1] == 8 else 0, (tempo, t.notes))
            if says:                                                              # it says plainly what it assumed
                self.assertIn("quarter notes per minute", says[0])
                self.assertIn(f"{meter[0]}/{meter[1]}", says[0])
        self.assertTrue(TimeMap.from_source(self.rpp("120 7 8", [(0, 100, 0), (30, 140, 0)], name="r78.rpp")).bar_beat(2) == 3.5)

    def test_a_reaper_project_that_changes_its_time_signature_says_so(self):
        path = self.rpp("120 4 4", [(0, 120, 0, 262148), (10, 120, 0, 524295)])        # 4/4, then 7/8 at 10 s (num + 65536 * den)
        t = TimeMap.from_source(path)
        self.assertTrue(any("changes its time signature" in n and "7/8" in n for n in t.notes), t.notes)
        self.assertEqual(t.meter, (4, 4))
        same = TimeMap.from_source(self.rpp("120 4 4", [(0, 120, 0, 262148), (10, 100, 0, 262148)], name="same.rpp"))
        self.assertEqual(same.notes, [])

    def test_a_six_eight_sheet_keeps_its_meter_in_the_time_map_and_in_the_midi_file(self):
        sh = S.new_sheet("six", 100, "6/8", "C", "C G Am F")
        tm = S.timemap(sh)
        self.assertEqual((tm.meter, tm.bar_beat(2)), ((6, 8), 3.0))
        data = smf.smf_bytes([N.Part("p", "pad", [N.Note(0, 1, 60, 80)])], tm, meter=tm.meter)
        self.assertIn(bytes([0xFF, 0x58, 0x04, 6, 3, 24, 8]), data)                 # 6/8: numerator 6, denominator 2**3

    def test_from_an_ardour_session(self):
        import test_ardour
        (self.tmp / "Song.ardour").write_text(test_ardour.SESSION, encoding="utf-8")
        for src in (self.tmp / "Song.ardour", self.tmp):
            t = TimeMap.from_source(src)
            self.assertTrue(t.is_constant and t.head_bpm == 85.0)
            self.assertEqual(t.meter, (3, 4))

    def test_an_ardour_session_in_six_eight_has_bars_of_three_quarter_notes(self):
        import test_ardour
        (self.tmp / "Song.ardour").write_text(test_ardour.SESSION.replace('note-value="4" divisions-per-bar="3"',
                                                                          'note-value="8" divisions-per-bar="6"'), encoding="utf-8")
        t = TimeMap.from_source(self.tmp / "Song.ardour")
        self.assertEqual((t.meter, t.bar_beat(2)), ((6, 8), 3.0))
        self.assertTrue(any("6/8" in n and "quarter notes" in n for n in t.notes), t.notes)

    def test_from_audio_gives_bar_lines(self):
        s = song(bars=8, bpm=100)
        wavs = s.write_wavs(self.tmp / "wav")
        t = TimeMap.from_source(wavs["mix"])
        self.assertEqual(t.kind, "bars")
        self.assertGreaterEqual(len(t.kb), 4)
        self.assertTrue(any("bar lines follow the recording" in n for n in t.notes))
        with self.assertRaises(CreateError):
            TimeMap.from_source(self.tmp / "missing.wav")


# ================================================================ smf
class SmfTest(Tmp):
    def parts(self):
        drums = N.Part("Drums", "drums", [N.Note(0, 0.25, 36, 100), N.Note(1, 0.25, 38, 90), N.Note(0.5, 0.1, 42, 60)])
        bass = N.Part("Bass", "bass", [N.Note(0, 1, 40, 100), N.Note(1.0, 0.5, 43, 80), N.Note(2.5, 1.5, 45, 70, chan=2)])
        return [drums, bass]

    def test_round_trip(self):
        f = smf.write_smf(self.tmp / "a.mid", self.parts(), TimeMap.constant(100), meter=(4, 4), markers=[(4, "chorus")], name="x")
        parts, tm, meter = smf.read_smf(f)
        self.assertEqual(meter, (4, 4))
        self.assertEqual([p.name for p in parts], ["Drums", "Bass"])
        self.assertTrue(parts[0].is_drum and parts[0].role == "drums")
        self.assertEqual(parts[1].role, "bass")
        for a, b in zip(self.parts(), parts):
            self.assertEqual(sorted((n.pitch, n.vel) for n in a.notes), sorted((n.pitch, n.vel) for n in b.notes))
            for x, y in zip(sorted(a.notes, key=lambda n: (n.start_beat, n.pitch)), sorted(b.notes, key=lambda n: (n.start_beat, n.pitch))):
                self.assertAlmostEqual(x.start_beat, y.start_beat, places=6)
                self.assertAlmostEqual(x.length_beat, y.length_beat, places=6)
        self.assertAlmostEqual(float(tm.bpm_at(0)), 100.0, places=3)
        self.assertEqual(tm.markers, [(4.0, "chorus")])

    def test_channels_ticks_and_ordering(self):
        f = smf.write_smf(self.tmp / "b.mid", [N.Part("D", "drums", [N.Note(0, 0.5, 36, 0), N.Note(0, 1e-5, 38, 200)]),
                                                N.Part("K", "keys", [N.Note(0, 1, 60, 90, chan=9), N.Note(1, 1, 60, 90), N.Note(2, 1, 62, 90, chan=3)])],
                          TimeMap.constant(120))
        data = f.read_bytes()
        self.assertEqual(data[:4], b"MThd")
        self.assertEqual(struct.unpack(">HHH", data[8:14]), (1, 3, 480))
        parts, tm, _ = smf.read_smf(f)
        drums = parts[0]
        self.assertEqual({n.chan for n in drums.notes}, {9})
        self.assertEqual(sorted(n.vel for n in drums.notes), [1, 127])        # clamped to 1-127
        self.assertTrue(all(n.length_beat >= 1 / 480 - 1e-9 for n in drums.notes))
        keys = parts[1]
        self.assertEqual(sorted({n.chan for n in keys.notes}), [0, 3])         # a pitched part never uses channel 10
        # note-off before note-on at the same tick: pitch 60 ends at tick 480 and starts again at tick 480
        raw = f.read_bytes()
        starts = [i for i in range(len(raw)) if raw[i:i + 4] == b"MTrk"]
        evs = smf._parse_track(raw, starts[2] + 8, len(raw))
        at = [(t, k) for t, k, pl in evs if t == 480 and k in ("on", "off") and pl[1] == 60]
        self.assertEqual(at, [(480, "off"), (480, "on")])

    def test_same_pitch_overlap_is_cut(self):
        f = smf.write_smf(self.tmp / "c.mid", [N.Part("K", "keys", [N.Note(0, 3, 60, 90), N.Note(1, 1, 60, 90)])], TimeMap.constant(120))
        parts, _, _ = smf.read_smf(f)
        ns = sorted(parts[0].notes, key=lambda n: n.start_beat)
        self.assertEqual([(n.start_beat, round(n.length_beat, 4)) for n in ns], [(0.0, 1.0), (1.0, 1.0)])

    def test_tempo_ramp_survives(self):
        tm = TimeMap.from_points([(0, 80), (32, 120)])
        f = smf.write_smf(self.tmp / "r.mid", [N.Part("K", "keys", [N.Note(b, 0.5, 60, 90) for b in range(0, 32, 2)])], tm)
        parts, tm2, _ = smf.read_smf(f)
        beats = np.array([n.start_beat for n in parts[0].notes])
        self.assertLess(np.abs(tm2.sec(beats) - tm.sec(beats)).max(), 0.002)

    def test_meter_and_meter_changes(self):
        tm = TimeMap.constant(120, beats_per_bar=[4, 4, 3, 3, 4])
        f = smf.write_smf(self.tmp / "m.mid", [N.Part("K", "keys", [N.Note(0, 1, 60, 90), N.Note(18, 1, 60, 90)])], tm, meter=(4, 4))
        parts, tm2, meter = smf.read_smf(f)
        self.assertEqual(meter, (4, 4))
        self.assertEqual([tm2.bar_beat(b) for b in (1, 2, 3, 4, 5, 6)], [0, 4, 8, 11, 14, 18])
        g = smf.write_smf(self.tmp / "m2.mid", [N.Part("K", "keys", [N.Note(0, 1, 60, 90)])], TimeMap.constant(90, beats_per_bar=3), meter=(3, 4))
        self.assertEqual(smf.read_smf(g)[2], (3, 4))

    def test_reads_running_status_format_0_and_other_division(self):
        trk = (b"\x00\xff\x51\x03\x07\xa1\x20"            # 120 BPM
               b"\x00\xff\x58\x04\x03\x02\x18\x08"        # 3/4
               b"\x00\x90\x3c\x64"                        # note on, channel 1
               b"\x60\x40\x50"                            # running status: note on 0x40 vel 0x50 (delta 96)
               b"\x60\x3c\x00"                            # running status: note on vel 0 = note off for 0x3c (delta 96)
               b"\x00\x99\x24\x7f"                        # drum note on, channel 10
               b"\x30\x24\x00"                            # running status: off
               b"\x30\x80\x40\x00"                        # explicit note off
               b"\x00\xff\x2f\x00")
        data = b"MThd" + struct.pack(">IHHH", 6, 0, 1, 96) + b"MTrk" + struct.pack(">I", len(trk)) + trk
        f = self.tmp / "f0.mid"
        f.write_bytes(data)
        parts, tm, meter = smf.read_smf(f)
        self.assertEqual(meter, (3, 4))
        self.assertEqual(tm.beats_per_bar, 3)
        self.assertEqual(float(tm.bpm_at(0)), 120.0)
        self.assertEqual(sorted(p.name for p in parts), ["Channel 1", "Channel 10"])
        by = {p.name: p for p in parts}
        self.assertTrue(by["Channel 10"].is_drum)
        ns = sorted(by["Channel 1"].notes, key=lambda n: n.start_beat)
        self.assertEqual([(n.pitch, n.vel, n.start_beat, n.length_beat) for n in ns], [(60, 100, 0.0, 2.0), (64, 80, 1.0, 2.0)])

    def test_bad_files_end_in_a_sentence(self):
        f = self.tmp / "no.mid"
        f.write_bytes(b"not midi at all")
        with self.assertRaises(CreateError) as c:
            smf.read_smf(f)
        self.assertIn("not a MIDI file", str(c.exception))
        g = self.tmp / "smpte.mid"
        g.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 0, 1, 0xE728) + b"MTrk" + struct.pack(">I", 4) + b"\x00\xff\x2f\x00")
        with self.assertRaises(CreateError) as c:
            smf.read_smf(g)
        self.assertIn("SMPTE", str(c.exception))
        with self.assertRaises(CreateError):
            smf.read_smf(self.tmp / "missing.mid")

    def test_never_replaces_a_file(self):
        f = smf.write_smf(self.tmp / "d.mid", self.parts(), TimeMap.constant(100))
        with self.assertRaises(CreateError):
            smf.write_smf(f, self.parts(), TimeMap.constant(100))
        self.assertEqual(smf.smf_bytes(self.parts(), TimeMap.constant(100)), f.read_bytes())    # same input, same bytes

    def test_vlq(self):
        self.assertEqual([smf.vlq(n) for n in (0, 127, 128, 16383, 2097151)],
                         [b"\x00", b"\x7f", b"\x81\x00", b"\xff\x7f", b"\xff\xff\x7f"])


# ================================================================ sheet
class ChordTest(unittest.TestCase):
    def test_parser_and_printer(self):
        cases = {"C": (0, "maj"), "Am": (9, "min"), "G7": (7, "7"), "Fmaj7": (5, "maj7"), "Dm7": (2, "min7"), "Asus2": (9, "sus2"),
                 "Esus4": (4, "sus4"), "Bdim": (11, "dim"), "Caug": (0, "aug"), "Gadd9": (7, "add9"), "F#m": (6, "min"), "Bb": (10, "maj"),
                 "CM7": (0, "maj7"), "Em7": (4, "min7")}
        for text, (root, q) in cases.items():
            c = S.parse_chord(text)
            self.assertEqual((c["root_pc"], c["quality"]), (root, q), text)
            self.assertEqual(S.parse_chord(c["label"])["label"], c["label"])
        self.assertEqual(S.parse_chord("Am7/G")["bass_pc"], 7)
        self.assertEqual(S.parse_chord("C/E")["label"], "C/E")
        self.assertEqual(S.parse_chord("Am")["pcs"], [9, 0, 4])
        self.assertEqual(S.parse_chord("Cadd9")["pcs"], [0, 4, 7, 2])
        self.assertEqual(S.parse_chord("C/Bb")["pcs"], [0, 4, 7, 10])
        self.assertEqual(S.parse_chord("N.C.")["root_pc"], None)
        self.assertEqual(S.chord_label(10, "maj"), "A#")
        self.assertEqual(S.chord_label(10, "min7", 3, flats=True), "Bbm7/Eb")
        self.assertEqual(S.transpose_label("Am7", 3), "Cm7")
        for bad in ("H", "Cfoo", "C/", "", "C/H"):
            with self.assertRaises(CreateError):
                S.parse_chord(bad)

    def test_chord_text(self):
        self.assertEqual(S.parse_chords_text("Am F C G"), [[(0, 48, "Am")], [(0, 48, "F")], [(0, 48, "C")], [(0, 48, "G")]])
        self.assertEqual(S.parse_chords_text("| Am . F . | C |"), [[(0, 24, "Am"), (24, 24, "F")], [(0, 48, "C")]])
        self.assertEqual(S.parse_chords_text("| Am . . . | % | G7 Dm |"),
                         [[(0, 48, "Am")], [(0, 48, "Am")], [(0, 24, "G7"), (24, 24, "Dm")]])
        self.assertEqual(S.parse_chords_text("| C D E |", 3), [[(0, 12, "C"), (12, 12, "D"), (24, 12, "E")]])
        with self.assertRaises(CreateError) as c:
            S.parse_chords_text("Am Xm")
        self.assertIn("bar 2", str(c.exception))
        with self.assertRaises(CreateError):
            S.parse_chords_text("")

    def test_keys_and_scales(self):
        self.assertEqual(S.scale_pcs("A minor"), [9, 11, 0, 2, 4, 5, 7])
        self.assertEqual(S.scale_pcs("C dorian"), [0, 2, 3, 5, 7, 9, 10])
        self.assertEqual(S.parse_key("Bb")["name"], "Bb major")
        self.assertEqual(S.parse_key("F#m")["mode"], "minor")
        self.assertEqual(S.parse_key((9, "minor"))["tonic"], 9)
        with self.assertRaises(CreateError):
            S.parse_key("H minor")
        with self.assertRaises(CreateError):
            S.parse_key("A spooky")

    def test_swing(self):
        self.assertEqual((S.swung(0.0, 0.6), S.swung(0.5, 0.6), S.swung(1.0, 0.6)), (0.0, 0.6, 1.0))
        self.assertAlmostEqual(S.swung(0.25, 0.6), 0.3)
        for p in (0.0, 0.1, 0.25, 0.5, 0.75, 0.9):
            self.assertAlmostEqual(S.unswung(S.swung(p, 0.62), 0.62), p)
        self.assertEqual(S.swung(0.5, 0.5), 0.5)


class SheetTest(Tmp):
    def new(self):
        return S.new_sheet("Demo", 100, "4/4", "A minor", "Am F C G", "intro 4, verse 8, chorus 8@0.9, verse 4")

    def test_new_sheet_is_sound(self):
        sh = self.new()
        self.assertEqual(S.validate(sh), [])
        self.assertTrue(sh["approved"])
        self.assertEqual((S.n_bars(sh), S.total_beats(sh)), (24, 96))
        self.assertEqual([s["id"] for s in sh["sections"]], ["intro", "verse1", "chorus", "verse2"])
        self.assertEqual(S.section_of(sh, 14)["id"], "chorus")
        self.assertEqual(S.energy_at(sh, 14), 0.9)
        self.assertEqual(S.energy_at(sh, 2), 0.3)
        self.assertEqual(S.key_at(sh, 3), {"tonic": 9, "mode": "minor", "conf": 1.0, "name": "A minor"})
        self.assertEqual([S.chord_at(sh, b)["label"] for b in (0, 3.99, 4, 8, 12.5, 16)], ["Am", "Am", "F", "C", "G", "Am"])
        c = S.chord_at(sh, 4.5)
        self.assertEqual((c["root_pc"], c["quality"], c["pcs"], c["bass_pc"], c["conf"]), (5, "maj", [5, 9, 0], 5, 1.0))
        self.assertIsNone(S.chord_at(sh, 96)["root_pc"])
        self.assertIsNone(S.chord_at(sh, -1)["root_pc"])
        self.assertAlmostEqual(sh["bars"][1]["t0"], 2.4)
        self.assertEqual(S.bar_of(sh, 9.5), (3, 1.5))
        self.assertEqual(S.beat_of(sh, 3, 1.5), 9.5)
        self.assertEqual(len(S.chord_spans(sh)), 24)

    def test_chords_inside_a_bar_and_odd_meter(self):
        sh = S.new_sheet("X", 90, "6/8", "Bb", "| Bb . . Gm | Eb . F/A . | % | C7 |", "verse 4")
        self.assertEqual(S.validate(sh), [])
        self.assertEqual(sh["bars"][0]["beats"], 3.0)
        self.assertEqual([S.chord_at(sh, b)["label"] for b in (0.5, 2.5, 3.5, 5.0, 6.5, 9.5)], ["Bb", "Gm", "Eb", "F/A", "Eb", "C7"])
        self.assertEqual(S.chord_at(sh, 5.5)["bass_pc"], 9)

    def test_tempo_map_in_a_sheet(self):
        sh = S.new_sheet("R", [(0, 80), (32, 120)], "4/4", "C", "C G", "verse 8")
        tm = S.timemap(sh)
        self.assertEqual(sh["time"]["kind"], "points")
        self.assertAlmostEqual(sh["bars"][-1]["t1"], float(tm.sec(32)))
        self.assertEqual(S.validate(sh), [])
        self.assertIn("ramp", tm.describe())

    def test_chart(self):
        sh = self.new()
        txt = S.chart(sh)
        self.assertIn("Demo  -  4/4, constant 100 BPM, key A minor, 24 bars, approved", txt)
        self.assertIn("[chorus]  bars 13-20  energy 0.90  (chorus-like)", txt)
        self.assertIn("  1-4  | Am", txt)
        self.assertIn("feel: not measured", txt)
        sh["bars"][2]["chords"][0]["conf"] = 0.4
        sh["approved"] = False
        txt = S.chart(sh)
        self.assertIn("C?", txt)
        self.assertIn("NOT approved", txt)
        self.assertIn("under 60% sure (bars 3)", txt)
        self.assertIn("0:09.6", S.chart(sh, times=True))
        sh["bars"][6]["key"] = S.parse_key("C major")
        self.assertIn("key changes to C major", S.chart(sh))

    def test_ready_rules(self):
        sh = self.new()
        self.assertEqual(S.require_ready(sh), [])
        sh["approved"] = False
        self.assertTrue(S.require_ready(sh))                          # a draft with sure chords goes on, with a warning
        sh["bars"][4]["chords"][0]["conf"] = 0.3
        with self.assertRaises(CreateError) as c:
            S.require_ready(sh)
        self.assertIn("--draft", str(c.exception))
        self.assertIn("bars 5", str(c.exception))
        w = S.require_ready(sh, draft=True)
        self.assertEqual(len(w), 2)
        sh["approved"] = True
        self.assertEqual(S.require_ready(sh), [])
        self.assertEqual(S.readiness(sh)[0], True)

    def test_validate_names_what_is_wrong(self):
        sh = self.new()
        sh["bars"][3]["chords"][0]["label"] = "Hm"
        sh["bars"][5]["beat0"] = 99
        sh["bars"][6]["energy"] = 2
        sh["feel"]["roles"]["kick"] = {"slot_offset_ms": [0.0] * 5, "n": 3}
        msgs = S.validate(sh)
        self.assertTrue(any(m.startswith("bar 4:") and "Hm" in m for m in msgs), msgs)
        self.assertTrue(any(m.startswith("bar 6: starts at beat 99") for m in msgs), msgs)
        self.assertTrue(any("bar 7: energy" in m for m in msgs), msgs)
        self.assertTrue(any("feel kick" in m for m in msgs), msgs)
        self.assertEqual(S.validate({"version": 2}), ["this lead sheet is version 2; this hypnomix reads version 1"])

    def test_save_load_hash(self):
        sh = self.new()
        f = self.tmp / "sheet.json"
        S.save(f, sh)
        back = S.load(f)
        self.assertEqual(back, json.loads(json.dumps(sh)))
        self.assertEqual(S.sheet_hash(back), S.sheet_hash(sh))
        with self.assertRaises(CreateError):
            S.save(f, sh)
        S.save(f, sh, overwrite=True)
        sh2 = json.loads(json.dumps(sh))
        sh2["name"] = "Other"
        self.assertNotEqual(S.sheet_hash(sh2), S.sheet_hash(sh))
        f.write_text("{not json", encoding="utf-8")
        with self.assertRaises(CreateError):
            S.load(f)
        with self.assertRaises(CreateError):
            S.load(self.tmp / "none.json")

    def test_feel_helpers(self):
        sh = song(bars=16, swing=0.58, offsets_ms={"snare": 8.0}).sheet
        r, measured = S.feel_role(sh, "snare")
        self.assertTrue(measured)
        self.assertEqual(S.feel_offset_ms(r, 1.0), 8.0)
        r2, m2 = S.feel_role(sh, "shaker")
        self.assertFalse(m2)
        self.assertEqual((S.feel_offset_ms(r2, 1.5), r2["jitter_ms"]), (0.0, S.DEFAULT_JITTER_MS))
        self.assertEqual(S.jitter_cap_ms(sh, "shaker"), S.DEFAULT_JITTER_MS)
        r16 = {"slot_offset_ms": [0.0, 10.0] + [0.0] * 14}
        self.assertEqual(S.feel_offset_ms(r16, 0.25), 10.0)            # sixteenth slots over a 4-beat bar
        self.assertEqual(S.feel_offset_ms(r16, 0.125), 5.0)             # between slots: interpolated
        r12 = {"slot_offset_ms": [float(i) for i in range(12)]}
        self.assertEqual(S.feel_offset_ms(r12, 1.5), 6.0)
        self.assertEqual(S.feel_velocity({"vel_template": [10, 20, 30, 40] * 3}, 0.0), 10.0)
        self.assertEqual(S.default_feel()["source_quality"], "default")

    def test_hits_gaps_and_roles_from_the_fixture(self):
        s = song(bars=16, bpm=100)
        sh = s.sheet
        self.assertEqual([h["beat"] for h in S.hits(sh, "snare")][:3], [17.0, 19.0, 21.0])
        self.assertTrue(all(a["beat"] <= b["beat"] for a, b in zip(S.hits(sh, "hat"), S.hits(sh, "hat")[1:])))
        self.assertEqual({h["role"] for h in S.hits(sh)}, {"kick", "snare", "hat"})
        g = S.gaps(sh)
        self.assertEqual(g, s.truth["vocal"]["gaps"])
        self.assertTrue(all(x["beat1"] - x["beat0"] >= 1.0 for x in g))
        self.assertEqual(S.gaps(self.new()), [])                          # no vocal read: no gaps
        self.assertEqual(S.make_gaps([{"beat0": 4, "beat1": 8}, {"beat0": 10, "beat1": 12}], 16, 1.5),
                         [{"beat0": 0.0, "beat1": 4.0}, {"beat0": 8.0, "beat1": 10.0}, {"beat0": 12.0, "beat1": 16.0}])
        self.assertIn("drums", sh["existing_roles"])


# ================================================================ rng
class RngTest(unittest.TestCase):
    def test_same_arguments_same_numbers(self):
        a, b = R.rng(1, 2, 3, "drums").random(8), R.rng(1, 2, 3, "drums").random(8)
        np.testing.assert_array_equal(a, b)
        self.assertEqual(R.role_hash("drums"), R.role_hash("drums"))

    def test_streams_are_independent(self):
        base = R.rng(1, 1, 3, "drums").random(4)
        for other in (R.rng(2, 1, 3, "drums"), R.rng(1, 2, 3, "drums"), R.rng(1, 1, 4, "drums"), R.rng(1, 1, 3, "bass")):
            self.assertFalse(np.array_equal(base, other.random(4)))
        # re-rolling bar 4 leaves bar 3's stream alone
        first = [R.rng(1, 1, b, "drums").random(3) for b in range(1, 6)]
        again = [R.rng(1, 1, b, "drums").random(3) for b in (1, 2, 3, 5)]
        np.testing.assert_array_equal(first[2], again[2])
        np.testing.assert_array_equal(first[4], again[3])
        self.assertNotEqual(R.take_seed(1, 1), R.take_seed(1, 2))

    def test_jitter_is_white_and_capped(self):
        g = R.rng(5, 1, 0, "hat")
        j = R.jitter_ms(g, 20000, 4.0)
        self.assertLess(abs(float(np.std(j)) - 4.0), 0.15)
        r1 = float(np.corrcoef(j[:-1], j[1:])[0, 1])
        self.assertLess(abs(r1), 0.03)                                    # no correlation from one hit to the next
        self.assertLessEqual(float(np.abs(j).max()), 12.0 + 1e-9)
        self.assertLess(float(np.std(R.jitter_ms(R.rng(5), 20000, 4.0, cap_ms=1.0))), 1.1)
        self.assertEqual(list(R.jitter_ms(R.rng(1), 5, 0.0)), [0.0] * 5)


# ================================================================ synth
class SynthTest(unittest.TestCase):
    def part(self):
        drums = [N.Note(b * 4 + k, 0.1, p, 100) for b in range(8) for k, p in ((0, 36), (1, 38), (2, 36), (3, 38))]
        bass = [N.Note(b * 4 + k, 0.9, 40 + (b % 4), 100) for b in range(8) for k in range(4)]
        pad = [N.Note(b * 4, 3.9, p, 70) for b in range(8) for p in (57, 60, 64)]
        pluck = [N.Note(b * 4 + k * 0.5, 0.4, 69 + (k % 3) * 2, 80) for b in range(8) for k in range(8)]
        return [N.Part("Drums", "drums", drums), N.Part("Bass", "bass", bass), N.Part("Pad", "pad", pad), N.Part("Keys", "pluck", pluck)]

    def test_deterministic_and_exact_length(self):
        tm = TimeMap.constant(100)
        a = synth.render_parts(self.part(), tm, 44100, length_sec=20.0)
        b = synth.render_parts(self.part(), tm, 44100, length_sec=20.0)
        self.assertEqual(a.shape, (882000, 2))
        self.assertEqual(a.dtype, np.float32)
        self.assertEqual(a.tobytes(), b.tobytes())
        self.assertEqual(synth.render_part(self.part()[0], tm, 22050, length_sec=3.0).shape, (66150, 2))

    def test_notes_land_on_the_maps_seconds_through_a_ramp(self):
        tm = TimeMap.from_points([(0, 80), (32, 140)])
        beats = [4.0, 12.0, 20.0, 28.0]
        y = synth.render_part(N.Part("K", "drums", [N.Note(b, 0.1, 36, 120) for b in beats]), tm, 44100, length_sec=float(tm.sec(32)) + 1)
        env = np.abs(y[:, 0])
        for b in beats:
            t = float(tm.sec(b))
            i = int(t * 44100)
            w = env[i - 50:i + 600]
            first = np.argmax(w > 0.02 * env.max()) + i - 50
            self.assertLess(abs(first / 44100 - t), 0.002, b)

    def test_peak_is_safe_and_balance_is_sensible(self):
        y = synth.render_parts(self.part(), TimeMap.constant(100))
        self.assertLessEqual(audio.true_peak_db(y, 44100), -1.0 + 1e-6)
        loud = [N.Part("L", "bass", [N.Note(0, 4, 40, 127), N.Note(0, 4, 40 + 12, 127)])]
        hot = synth.render_parts(loud * 6, TimeMap.constant(100))
        self.assertLessEqual(audio.true_peak_db(hot, 44100), -1.0 + 1e-6)

    def test_32_bars_of_four_parts_is_fast(self):
        drums = [N.Note(b * 4 + k * 0.5, 0.1, 42, 80) for b in range(32) for k in range(8)] + [N.Note(b * 4 + k, 0.2, 36, 110) for b in range(32) for k in (0, 2)]
        parts = [N.Part("D", "drums", drums)] + self.part()[1:]
        parts[1].notes = [N.Note(b * 4 + k, 0.9, 40 + (b % 5), 100) for b in range(32) for k in range(4)]
        parts[2].notes = [N.Note(b * 4, 3.9, p + (b % 3), 70) for b in range(32) for p in (57, 60, 64)]
        parts[3].notes = [N.Note(b * 4 + k * 0.5, 0.4, 69 + (b + k) % 7, 80) for b in range(32) for k in range(8)]
        t0 = time.time()
        y = synth.render_parts(parts, TimeMap.constant(100))
        self.assertLess(time.time() - t0, 8.0)
        self.assertEqual(y.shape[1], 2)

    def test_timbre_and_drum_map(self):
        self.assertEqual(synth.timbre_of(N.Part("x", "drums")), "drums")
        self.assertEqual(synth.timbre_of(N.Part("x", "weird")), "keys")
        self.assertEqual(synth.timbre_of(N.Part("x", "vocal")), "voice")
        self.assertEqual(synth.timbre_of(N.Part("x", "bass", meta={"timbre": "lead"})), "lead")
        tm = TimeMap.constant(120)
        for pitch in (36, 37, 38, 39, 42, 44, 45, 46, 47, 49, 50, 51, 54, 56, 70, 77):
            y = synth.render_part(N.Part("d", "drums", [N.Note(0, 0.1, pitch, 100)]), tm, 44100, length_sec=1.0)
            self.assertGreater(float(np.abs(y).max()), 0.01, pitch)
        for role in ("bass", "pad", "keys", "pluck", "lead", "voice"):
            y = synth.render_part(N.Part("n", role, [N.Note(0, 1, 57, 100)]), tm, 44100, length_sec=2.0)
            self.assertGreater(float(np.abs(y).max()), 0.01, role)
            self.assertTrue(np.all(np.isfinite(y)))

    def test_click(self):
        tm = TimeMap.constant(120, beats_per_bar=[4, 3, 4])
        c = synth.click(tm, 3, 44100)
        env = np.concatenate([[False], np.convolve(np.abs(c[:, 0]), np.ones(300), "same") > 5.0])
        starts = np.flatnonzero(env[1:] & ~env[:-1]) / 44100
        self.assertEqual(len(starts), 11)                                # 4 + 3 + 4 beats
        self.assertAlmostEqual(starts[4], 2.0, delta=0.01)                # bar 2 starts at 2.0 s
        self.assertEqual(synth.click(tm, (2, 3), 22050, length_sec=6.0).shape, (132300, 2))

    def test_mix_over_matches_the_song(self):
        s = song(bars=8, bpm=100)
        sk = synth.render_part(s.parts["Bass"], s.timemap, s.sr, length_sec=s.seconds)
        mixed = synth.mix_over(s.mix, sk, s.sr, -6.0)
        self.assertEqual(mixed.shape, s.mix.shape)
        self.assertGreater(float(np.abs(mixed - s.mix).max()), 0.001)


# ================================================================ audio
class AudioTest(Tmp):
    def test_files(self):
        y = (np.sin(np.arange(44100) * 0.05)[:, None] * 0.3 * np.ones((1, 2))).astype(np.float32)
        f = audio.save(self.tmp / "a.wav", y, 44100)
        back, sr = audio.load(f)
        self.assertEqual((sr, back.shape, back.dtype), (44100, (44100, 2), np.float32))
        self.assertLess(float(np.abs(back - y).max()), 1e-5)
        with self.assertRaises(CreateError):
            audio.save(f, y, 44100)
        m, _ = audio.load(f, mono=True)
        self.assertEqual(m.shape, (44100, 1))
        r, sr2 = audio.load(f, sr=22050)
        self.assertEqual((sr2, len(r)), (22050, 22050))
        with self.assertRaises(audio.AudioReadError) as c:
            audio.load(self.tmp / "nothing.wav")
        self.assertIn("no such file", str(c.exception))
        self.assertEqual(audio.fit(y, 10).shape, (10, 2))
        self.assertEqual(audio.fit(y, 50000).shape, (50000, 2))
        self.assertEqual(audio.as_stereo(y[:, :1]).shape, (44100, 2))

    def test_place_at_a_fractional_position(self):
        n = 400
        t = np.arange(200)
        seg = (np.sin(2 * np.pi * t / 40.0) * np.hanning(200)).astype(np.float64)[:, None]
        for pos in (50.0, 50.25, 50.5, 50.8):
            buf = np.zeros((n, 1))
            audio.place(buf, seg, pos)
            x = np.arange(n)
            centroid = float((x * buf[:, 0] ** 2).sum() / (buf[:, 0] ** 2).sum())
            ref = np.zeros((n, 1))
            audio.place(ref, seg, 50.0)
            c0 = float((x * ref[:, 0] ** 2).sum() / (ref[:, 0] ** 2).sum())
            self.assertAlmostEqual(centroid - c0, pos - 50.0, delta=0.03)
            self.assertAlmostEqual(float((buf ** 2).sum() / (ref ** 2).sum()), 1.0, delta=0.02)

    def test_place_fades_gain_edges_and_channels(self):
        buf = np.zeros((1000, 2), np.float32)
        audio.place(buf, np.ones((500, 1)), 100, fade_in=50, fade_out=50, gain=0.5)
        self.assertEqual(buf.shape, (1000, 2))
        self.assertLess(abs(float(buf[100, 0])), 0.01)                     # starts from silence
        self.assertAlmostEqual(float(buf[300, 0]), 0.5, places=5)
        self.assertLess(abs(float(buf[599, 0])), 0.01)                     # ends in silence
        self.assertEqual(float(buf[99, 0]), 0.0)
        self.assertEqual(float(buf[600, 0]), 0.0)
        buf2 = np.zeros((100, 2))
        audio.place(buf2, np.ones((50, 2)), 80)                            # runs past the end: cut
        audio.place(buf2, np.ones((50, 2)), -30.5)                         # starts before the start: cut
        self.assertAlmostEqual(float(buf2[10, 0]), 1.0, places=1)
        self.assertGreater(float(buf2[99, 0]), 0.99)
        mono = np.zeros((100, 1))
        audio.place(mono, np.ones((10, 2)), 5)
        self.assertEqual(float(mono[7, 0]), 1.0)

    def test_equal_power_crossfade(self):
        rs = np.random.default_rng(3)
        a, b = rs.standard_normal((20000, 1)), rs.standard_normal((20000, 1))
        x = audio.equal_power_xfade(a, b)
        p = (x ** 2).reshape(20, -1).mean(axis=1)
        self.assertLess(float(np.abs(p - 1.0).max()), 0.15)                # constant power through the fade
        j = audio.crossfade_join(np.ones((1000, 1)), np.ones((1000, 1)) * 0.5, 100)
        self.assertEqual(len(j), 1900)
        self.assertEqual(float(j[0, 0]), 1.0)
        self.assertEqual(float(j[-1, 0]), 0.5)

    def test_loudness_and_peak(self):
        s = song(bars=8, bpm=100)
        quiet = s.mix * 0.1
        out, g = audio.loudness_match(quiet, s.mix, s.sr)
        from hypnomix.core import dsp
        self.assertLess(abs(dsp.lufs(out.astype(np.float64), s.sr) - dsp.lufs(s.mix.astype(np.float64), s.sr)), 0.1)
        self.assertAlmostEqual(g, 20.0, delta=0.5)
        z, gz = audio.loudness_match(np.zeros((1000, 2)), s.mix, s.sr)
        self.assertEqual((float(np.abs(z).max()), gz), (0.0, 0.0))
        hot = np.clip(s.mix * 6.0, -4, 4)
        guarded = audio.peak_guard(hot, -1.0, s.sr)
        self.assertLessEqual(audio.true_peak_db(guarded, s.sr), -1.0 + 1e-6)
        self.assertEqual((guarded.shape, guarded.dtype), (hot.shape, hot.dtype))
        self.assertTrue(np.array_equal(audio.peak_guard(s.mix, -1.0, s.sr), s.mix))   # already safe: untouched
        y, rep = audio.finish(hot, s.sr, ref=s.mix)
        self.assertLessEqual(rep["true_peak_db"], -1.0 + 1e-6)
        self.assertEqual(set(rep), {"gain_db", "true_peak_db", "limited", "lufs"})
        mono = audio.peak_guard(hot[:, 0], -3.0, s.sr)
        self.assertEqual(mono.shape, hot[:, 0].shape)

    def test_bars_and_beats_to_samples_follow_the_map(self):
        tm = TimeMap.from_points([(0, 80), (32, 120)], start_sec=0.5)
        a, b = audio.bars_to_samples(tm, 2, 3, 44100)
        self.assertEqual(a, int(round(float(tm.sec(4)) * 44100)))
        self.assertEqual(b, int(round(float(tm.sec(12)) * 44100)))
        self.assertEqual(audio.beats_to_samples(tm, 0, 4, 1000), (500, int(round(float(tm.sec(4)) * 1000))))

    def test_stretch_and_pitch_with_and_without_rubberband(self):
        sr = 22050
        t = np.arange(sr * 2) / sr
        y = (np.sin(2 * np.pi * 220 * t)[:, None] * 0.5).astype(np.float32)
        for use_rb in (True, False):
            env = {} if use_rb else {"HYPNOMIX_NO_RUBBERBAND": "1"}
            if use_rb and not audio.rubberband_path():
                continue
            with mock.patch.dict(os.environ, env):
                self.assertEqual(bool(audio.rubberband_path()), use_rb)
                st = audio.stretch_to(y, sr, 3.0)
                self.assertEqual(st.shape, (3 * sr, 1))
                self.assertGreater(float(np.abs(st).max()), 0.2)
                sh = audio.pitch_shift(y, sr, 12.0, keep_formant=True)
                self.assertEqual(sh.shape, y.shape)
                spec = np.abs(np.fft.rfft(sh[sr // 2: sr // 2 + sr, 0] * np.hanning(sr)))
                self.assertAlmostEqual(float(np.argmax(spec)), 440.0, delta=8.0)
                self.assertEqual(audio.pitch_shift(y, sr, 0.0).shape, y.shape)
        self.assertIn("Rubber Band", audio.engine_note())
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            self.assertIn("switched off", audio.engine_note())
            self.assertNotIn("not installed", audio.engine_note())

    def test_onset_slices_tile_the_audio(self):
        s = song(bars=4, bpm=100)
        d = s.stems["drums"]
        sl = audio.onset_slices(d, s.sr)
        self.assertGreater(len(sl), 8)
        self.assertEqual(sl[0][0], 0)
        self.assertEqual(sl[-1][1], len(d))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(sl[:-1], sl[1:])))
        self.assertTrue(all(b - a >= int(0.05 * s.sr) - 1 for a, b in sl[:-1]))

    def test_feedback_loop_echoes_decay_and_never_run_away(self):
        sr = 8000
        x = np.zeros((sr, 1))
        x[0, 0] = 1.0
        wet, info = audio.feedback_loop(x, sr, 0.1, 0.5)
        self.assertEqual(info["feedback_used"], 0.5)
        peaks = [float(wet[int(k * 0.1 * sr), 0]) for k in (1, 2, 3, 4)]
        np.testing.assert_allclose(peaks, [1.0, 0.5, 0.25, 0.125], atol=2e-3)
        self.assertGreater(len(wet), sr)                                    # includes the tail
        self.assertLess(abs(float(wet[int(0.15 * sr), 0])), 1e-3)
        loud = np.random.default_rng(1).standard_normal((sr * 2, 2)) * 0.5
        wet2, info2 = audio.feedback_loop(loud, sr, [0.05, 0.07], 3.0, length=sr * 6)
        self.assertTrue(info2["capped"])
        self.assertEqual(info2["feedback_used"], audio.GAIN_CAP)
        self.assertEqual(wet2.shape, (sr * 6, 2))
        self.assertTrue(np.all(np.isfinite(wet2)))
        self.assertLess(float(np.abs(wet2).max()), 25.0)                    # bounded: gain below 1 plus the soft limiter
        late = float(np.abs(wet2[-sr:]).max())
        self.assertLess(late, float(np.abs(wet2[sr:sr * 2]).max()))         # and it decays

    def test_feedback_loop_filter_cross_and_modulation(self):
        from scipy.signal import butter
        sr = 8000
        x = np.zeros((sr, 2))
        x[0, 0] = 1.0
        sos = butter(1, 800, "low", fs=sr, output="sos")
        dark, _ = audio.feedback_loop(x, sr, 0.1, 0.6, loop_sos=sos)
        bright, _ = audio.feedback_loop(x, sr, 0.1, 0.6)
        hf = lambda w: float((np.abs(np.fft.rfft(w[:, 0])[int(1500 * len(w) / sr):]) ** 2).sum())
        self.assertLess(hf(dark), 0.5 * hf(bright))                          # the loop filter darkens every repeat
        ping, _ = audio.feedback_loop(x, sr, 0.1, 0.6, cross=1.0)
        self.assertGreater(float(np.abs(ping[int(0.1 * sr), 1])), 0.9)    # the first repeat lands in the right channel
        self.assertLess(float(np.abs(ping[int(0.1 * sr), 0])), 0.05)
        mod = np.sin(np.arange(sr * 2) * 0.01) * 4.0
        m, info = audio.feedback_loop(x[:, :1], sr, 0.1, 0.5, mod=mod, length=sr * 2)
        self.assertEqual(m.shape, (sr * 2, 1))
        self.assertLessEqual(info["block"], int(0.1 * sr) - 4)
        with self.assertRaises(CreateError):
            audio.feedback_loop(x, sr, 0.001, 0.5)
        self.assertEqual(audio.block_size([800, 1200], 4.0), 793)

    def test_allpass_loop_matches_its_difference_equation(self):
        x = np.random.default_rng(2).standard_normal((600, 1))
        D, g = 37, 0.6
        y = audio.allpass_loop(x, D, g)
        w = np.zeros(600 + D)
        ref = np.zeros(600)
        for n in range(600):                                                 # w[n] = x[n] + g w[n-D]; y[n] = -g w[n] + w[n-D]
            w[n + D] = x[n, 0] + g * w[n]
            ref[n] = -g * w[n + D] + w[n]
        np.testing.assert_allclose(y[:, 0], ref, atol=1e-5)
        long = np.random.default_rng(3).standard_normal((40000, 1))
        p = float((audio.allpass_loop(long, 97, 0.7) ** 2).mean() / (long ** 2).mean())
        self.assertAlmostEqual(p, 1.0, delta=0.05)                           # an all-pass keeps the power

    def test_soft_limit_and_frac_read(self):
        v = np.array([0.0, 0.5, 0.8, 1.5, 10.0, -10.0])
        o = audio.soft_limit(v)
        self.assertEqual(list(o[:3]), [0.0, 0.5, 0.8])
        self.assertTrue(np.all(np.abs(o) <= 1.0))
        self.assertGreater(o[3], 0.8)
        buf = np.arange(10, dtype=float)
        np.testing.assert_allclose(audio.frac_read(buf, np.array([2.5, 3.0, 7.25])), [2.5, 3.0, 7.25], atol=1e-9)
        self.assertEqual(float(audio.frac_read(buf, np.array([-5.0]))[0]), 0.0)


# ================================================================ out
class OutTest(Tmp):
    def run_(self, out=None, takes=2, seed=1, lock="", now="2026-01-31", as_json=False, sheet=None, draft=False):
        ap = argparse.ArgumentParser()
        O.common_args(ap, takes=4)
        argv = ["--seed", str(seed), "--takes", str(takes)]
        if out:
            argv += ["--out", str(out)]
        if lock:
            argv += ["--lock", lock]
        if as_json:
            argv += ["--json"]
        if sheet:
            argv += ["--sheet", str(sheet)]
        if draft:
            argv += ["--draft"]
        a = ap.parse_args(argv)
        buf = io.StringIO()
        r = O.Run.from_args("drums", a, P.resolve({}, PARAMS, PRESETS), now=now)
        r.stream = buf
        return r, buf

    def make(self, r, tm, vel=100):
        for t in r.take_numbers():
            part = N.Part("Drums", "drums", [N.Note(0, 0.2, 36, vel), N.Note(1 + t * 0.01, 0.2, 38, 90)])
            r.write_mid(f"take-{t}.mid", [part], tm, take=t)
            r.write_wav(f"take-{t}.wav", np.sin(np.arange(4410) * 0.1 * t)[:, None] * 0.3 * np.ones((1, 2)), 44100, take=t)

    def test_common_options(self):
        ap = argparse.ArgumentParser()
        O.common_args(ap)
        a = ap.parse_args([])
        self.assertEqual((a.out, a.seed, a.takes, a.lock, a.json, a.sheet, a.draft), (None, 1, 4, "", False, None, False))
        self.assertEqual(O.common_args(argparse.ArgumentParser(), takes=1).parse_args([]).takes, 1)
        ap = O.parser("drums", "the help text", PARAMS, PRESETS)
        a = ap.parse_args(["--density", "0.3", "--preset", "high", "--takes", "2"])
        self.assertEqual((a.density, a.takes, a.preset), (0.3, 2, "high"))
        self.assertIn("the help text", ap.format_help())
        self.assertIn("--out", ap.format_help())
        self.assertEqual(O.parse_lock("3,4,9-12"), [3, 4, 9, 10, 11, 12])
        self.assertEqual((O.parse_lock(""), O.parse_lock(None), O.parse_lock(" 5 , 2-3 , 3")), ([], [], [2, 3, 5]))
        for bad in ("a", "3-1", "0", "1-"):
            with self.assertRaises(CreateError):
                O.parse_lock(bad)

    def test_report_first_writes_nothing(self):
        r, buf = self.run_()
        self.assertTrue(r.report_only and not r.writing)
        self.make(r, TimeMap.constant(100))
        r.say("a chart goes here")
        s = r.finish()
        out = buf.getvalue()
        self.assertIn("Report only: nothing was written", out)
        self.assertIn("take-1.mid", out)
        self.assertIn("a chart goes here", out)
        self.assertIn("Settings", out)
        self.assertTrue(s["report_only"])
        self.assertEqual(list(self.tmp.iterdir()), [])
        self.assertEqual(len(s["files"]), 4)
        self.assertTrue(all(not f["written"] for f in s["files"]))

    def test_writing_makes_a_numbered_folder_with_provenance_and_a_manifest(self):
        out = self.tmp / "out"
        sh = song(bars=8, bpm=100).sheet
        sf = self.tmp / "sheet.json"
        S.save(sf, sh)
        r, buf = self.run_(out, sheet=sf)
        r.load_sheet()
        self.make(r, r.timemap())
        r.warn("a note")
        s = r.finish()
        folder = out / "drums-1"
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(names, sorted(["manifest.json", "take-1.mid", "take-1.mid.prov.json", "take-1.wav", "take-1.wav.prov.json",
                                        "take-2.mid", "take-2.mid.prov.json", "take-2.wav", "take-2.wav.prov.json"]))
        prov = json.loads((folder / "take-1.mid.prov.json").read_text(encoding="utf-8"))
        self.assertEqual((prov["command"], prov["seed"], prov["take"], prov["made_by"], prov["date"]),
                         ("hypnomix drums", 1, 1, "made by rule, no AI model", "2026-01-31"))
        self.assertEqual(prov["lead_sheet_hash"], S.sheet_hash(sh))
        self.assertEqual(prov["lead_sheet"], "sheet.json")
        self.assertEqual(prov["output_hash"], O.file_hash(folder / "take-1.mid"))
        self.assertEqual(prov["params"]["octave"], 3)
        man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((man["tool"], man["seed"], man["takes_requested"], man["warnings"]), ("hypnomix drums", 1, 2, ["a note"]))         # the real command, never "hypnomix create drums"
        self.assertEqual(prov["tool"], "hypnomix drums")
        self.assertEqual([t["n"] for t in man["takes"]], [1, 2])
        self.assertEqual([f["name"] for f in man["takes"][0]["files"]], ["take-1.mid", "take-1.wav"])
        self.assertFalse(man["takes"][0]["kept"])
        self.assertNotEqual(man["takes"][0]["hash"], man["takes"][1]["hash"])
        self.assertNotIn(str(self.tmp), json.dumps(man) + json.dumps(prov))          # no absolute path of this computer
        self.assertIn(f"Wrote 4 files", buf.getvalue())
        # a second run goes to drums-2 and leaves drums-1 alone
        before = (folder / "take-1.mid").read_bytes()
        r2, _ = self.run_(out, sheet=sf)
        r2.load_sheet()
        self.make(r2, r2.timemap())
        r2.finish()
        self.assertTrue((out / "drums-2" / "take-1.mid").is_file())
        self.assertEqual((folder / "take-1.mid").read_bytes(), before)

    def test_same_seed_same_bytes(self):
        tm = TimeMap.constant(100)
        digests = []
        for k in range(2):
            r, _ = self.run_(self.tmp / f"o{k}")
            self.make(r, tm)
            r.finish()
            f = self.tmp / f"o{k}" / "drums-1"
            digests.append({p.name: p.read_bytes() for p in sorted(f.iterdir())})
        self.assertEqual(digests[0], digests[1])

    def test_never_over_a_file_and_names_are_plain(self):
        r, _ = self.run_(self.tmp / "o")
        r.write_text("a.txt", "x", take=1, encoding="utf-8")
        with self.assertRaises(CreateError):
            r.write_text("a.txt", "y", take=1, encoding="utf-8")
        with self.assertRaises(CreateError):
            r.write_text("../escape.txt", "y", encoding="utf-8")
        (self.tmp / "afile").write_text("x", encoding="utf-8")
        with self.assertRaises(CreateError):
            self.run_(self.tmp / "afile")

    def test_json_output(self):
        r, buf = self.run_(as_json=True)
        r.say("hidden in json")
        self.make(r, TimeMap.constant(100))
        r.finish(extra={"counts": {"kick": np.int64(3)}})
        doc = json.loads(buf.getvalue())
        self.assertEqual((doc["command"], doc["seed"], doc["takes"], doc["report_only"]), ("hypnomix drums", 1, 2, True))
        self.assertEqual(doc["counts"], {"kick": 3})
        self.assertEqual(doc["params"]["style"], "steady")

    def test_kept_flags_previous_take_and_lock_source(self):
        out = self.tmp / "o"
        r, _ = self.run_(out, takes=3)
        self.make(r, TimeMap.constant(100))
        r.finish()
        folder = out / "drums-1"
        O.mark_kept(folder, [2])
        self.assertTrue(O.load_manifest(folder)["takes"][1]["kept"])
        self.assertTrue((folder / "manifest.json.bak").is_file())
        with self.assertRaises(CreateError):
            O.mark_kept(folder, [9])
        r2, _ = self.run_(out, lock="1-2")
        prev = r2.previous()
        self.assertEqual((prev["folder"].name, prev["take"]), ("drums-1", 2))
        parts = r2.need_lock_source()
        self.assertAlmostEqual(parts[0].notes[1].start_beat, 1.02, delta=1 / 480)   # take 2's note, as the kept one
        self.assertTrue(parts[0].is_drum)
        r3, _ = self.run_(lock="1")
        with self.assertRaises(CreateError) as c:
            r3.need_lock_source()
        self.assertIn("--out", str(c.exception))
        r4, _ = self.run_(self.tmp / "empty", lock="1")
        with self.assertRaises(CreateError) as c:
            r4.need_lock_source()
        self.assertIn("make one first", str(c.exception))
        self.assertIsNone(self.run_()[0].need_lock_source())

    def test_the_sheet_gate(self):
        sh = song(bars=8, bpm=100).sheet
        sh = json.loads(json.dumps(sh))
        sh["approved"] = False
        sh["bars"][1]["chords"][0]["conf"] = 0.2
        sf = self.tmp / "s.json"
        S.save(sf, sh)
        r, _ = self.run_(sheet=sf)
        with self.assertRaises(CreateError):
            r.load_sheet()
        r2, buf = self.run_(sheet=sf, draft=True)
        r2.load_sheet()
        self.assertTrue(any("--draft" in w for w in r2.warnings))
        with self.assertRaises(CreateError):
            self.run_()[0].load_sheet()
        self.assertIsNone(self.run_()[0].load_sheet(required=False))

    def test_preview_shows_a_drum_grid_and_note_lists(self):
        s = song(bars=8, bpm=100)
        grid = S.grid(s.sheet)
        txt = O.preview([s.grid_parts["Kick"], s.grid_parts["Bass"]], grid, 5, 6, sheet=s.sheet)
        self.assertIn("bar 5  Am", txt)
        self.assertIn("kick", txt)
        self.assertIn("|X...|....|X...|....|", txt.replace(" ", ""))
        self.assertIn("bar 5 Am:", txt)
        self.assertIn("(X hard, x medium, o soft)", txt)
        trip = N.Part("T", "drums", [N.Note(1 / 3, 0.1, 38, 100)])
        self.assertIn("|", O.preview([trip], N.BarGrid(4, n_bars=1)))


# ================================================================ the fixture itself
class FixtureTest(Tmp):
    def test_truth_is_consistent(self):
        s = song(bars=16, bpm=100, swing=0.58, jitter_ms=1.5, offsets_ms={"snare": 9.0, "hat": -5.0})
        self.assertEqual(S.validate(s.sheet), [])
        self.assertEqual(s.truth["chords"][:5], ["Am", "F", "C", "G", "Am"])
        self.assertEqual(s.truth["key"]["name"], "A minor")
        np.testing.assert_allclose(s.stems["drums"] + s.stems["bass"] + s.stems["pad"] + s.stems["vocal"], s.mix, atol=1e-6)
        np.testing.assert_allclose(s.drum_stems["kick"] + s.drum_stems["snare"] + s.drum_stems["hat"], s.stems["drums"], atol=1e-6)
        self.assertLessEqual(audio.true_peak_db(s.mix, s.sr), -1.0)
        self.assertEqual(len(s.mix), int(round(s.seconds * s.sr)))
        # intro has no kick, the chorus has the extra kick and sixteenth hats
        kicks = s.truth["hits"]["kick"]
        self.assertTrue(all(h["bar"] >= 5 for h in kicks))
        hat_bars = {}
        for h in s.truth["hits"]["hat"]:
            hat_bars[h["bar"]] = hat_bars.get(h["bar"], 0) + 1
        self.assertEqual((hat_bars[1], hat_bars[5], hat_bars[11]), (8, 8, 16))
        # known offsets: every snare is 9 ms late plus its jitter; the sheet's feel carries the systematic part
        sn = s.truth["hits"]["snare"]
        self.assertTrue(all(abs(h["offset_ms"] - 9.0) <= 4.5 for h in sn))
        self.assertEqual(s.sheet["feel"]["roles"]["snare"]["slot_offset_ms"][0], 9.0)
        self.assertEqual(s.sheet["feel"]["roles"]["hat"]["swing"], 0.58)
        self.assertAlmostEqual(sum(h["offset_ms"] for h in sn) / len(sn), 9.0, delta=1.5)
        # swing: off-beat hats sit at 0.58 of the beat
        offbeat = [h for h in s.truth["hits"]["hat"] if h["slot"] == 6][0]
        self.assertAlmostEqual(offbeat["grid_beat"] % 1.0, 0.58)
        # vocal: known pitches are chord tones, the fourth bar of each four rests
        self.assertTrue(s.truth["vocal"]["notes"])
        sung = {int(n["beat0"] // 4) + 1 for n in s.truth["vocal"]["notes"]}
        self.assertTrue(8 not in sung and 5 in sung and 6 in sung and 7 in sung)
        for n in s.truth["vocal"]["notes"][:6]:
            self.assertIn(n["pitch"] % 12, S.chord_at(s.sheet, n["beat0"])["pcs"])

    def test_drums_are_rendered_where_the_truth_says(self):
        s = song(bars=8, bpm=120, jitter_ms=2.0, offsets_ms={"snare": 12.0})
        env = np.abs(s.drum_stems["snare"][:, 0])
        top = env.max()
        for h in s.truth["hits"]["snare"][:6]:
            i = int(h["sec"] * s.sr)
            w = env[i - 100:i + 800]
            first = (np.argmax(w > 0.03 * top) + i - 100) / s.sr
            self.assertLess(abs(first - h["sec"]), 0.0015)

    def test_tempo_ramp_and_key_change(self):
        s = song(bars=16, bpm=90, tempo_ramp=(90, 120), key_change=(9, "C major", "C G Am F"))
        self.assertFalse(s.timemap.is_constant)
        self.assertEqual(S.validate(s.sheet), [])
        self.assertEqual(s.sheet["time"]["kind"], "points")
        self.assertEqual(s.truth["keys"][0]["name"], "A minor")
        self.assertEqual(s.truth["keys"][8]["name"], "C major")
        self.assertEqual(s.truth["chords"][8:12], ["C", "G", "Am", "F"])
        bt = s.truth["bar_t0"]
        self.assertTrue(all(np.diff(np.diff(bt)) < 0))                       # every bar shorter than the one before
        self.assertIn("key changes to C major", S.chart(s.sheet))

    def test_by_seconds_and_speed(self):
        t0 = time.time()
        s = F.song(seconds=60, bpm=120)
        self.assertGreaterEqual(s.bars, 30)
        s32 = F.song(bars=32, bpm=100)
        self.assertLess(time.time() - t0, 12.0)
        self.assertEqual(s32.bars, 32)

    def test_same_seed_same_audio(self):
        a = F.song(bars=4, bpm=100, jitter_ms=2.0, seed=3)
        b = F.song(bars=4, bpm=100, jitter_ms=2.0, seed=3)
        c = F.song(bars=4, bpm=100, jitter_ms=2.0, seed=4)
        self.assertEqual(a.mix.tobytes(), b.mix.tobytes())
        self.assertNotEqual(a.mix.tobytes(), c.mix.tobytes())

    def test_files_open_in_the_projects_readers(self):
        from hypnomix import project
        s = song(bars=8, bpm=100)
        als = s.write_als(self.tmp / "set")
        p = project.load(als)
        self.assertEqual((p.daw, p.tempo, len(p.audio_tracks())), ("live", 100.0, 4))
        self.assertEqual(p.missing(), [])
        rpp = s.write_rpp(self.tmp / "rp")
        q = project.load(rpp)
        self.assertEqual((q.daw, q.tempo, len(q.audio_tracks())), ("reaper", 100.0, 4))
        self.assertEqual(q.missing(), [])
        wavs = s.write_wavs(self.tmp / "w")
        self.assertEqual(set(wavs), {"mix", "drums", "bass", "pad", "vocal", "kick", "snare", "hat"})
        y, sr = audio.load(wavs["mix"])
        self.assertEqual((sr, len(y)), (s.sr, len(s.mix)))


# ================================================================ the command list
# ================================================================ repairs found by the independent check
def _true_peak_8x(y, sr=44100):
    from scipy.signal import resample_poly
    return float(20 * math.log10(np.max(np.abs(resample_poly(np.asarray(y, np.float64), 8, 1, axis=0))) + 1e-12))


class RepairSynthAudioTest(Tmp):
    def test_a_single_part_is_guarded_and_safe_to_save(self):
        tm = TimeMap.constant(100)
        hard = N.Part("s", "drums", [N.Note(0, 0.25, 38, 100), N.Note(1, 0.25, 38, 127)])
        y = synth.render_part(hard, tm)
        self.assertLessEqual(audio.true_peak_db(y, 44100), -1.0 + 0.02)
        raw = synth.render_part(hard, tm, guard=False)
        self.assertGreater(audio.true_peak_db(raw, 44100), -1.0)                       # the guard is what made it safe
        audio.save(self.tmp / "one.wav", y, 44100)                                       # and it saves without a word
        loud = N.Part("c", "drums", [N.Note(i * 0.25, 0.2, 39, 127) for i in range(8)] + [N.Note(0, 0.2, 38, 127)])
        self.assertLessEqual(audio.true_peak_db(synth.render_part(loud, tm), 44100), -0.97)
        # the fixture's own snare part, played at full gain
        sn = song(bars=16).parts["Snare"]
        self.assertLessEqual(audio.true_peak_db(synth.render_part(sn, song(bars=16).timemap), 44100), -0.97)
        # a quiet part is not touched by the guard
        q = N.Part("q", "bass", [N.Note(0, 1, 40, 60)])
        self.assertTrue(np.array_equal(synth.render_part(q, tm), synth.render_part(q, tm, guard=False)))
        # render_parts still guards the mix as a whole
        mix = synth.render_parts([hard, loud], tm)
        self.assertLessEqual(audio.true_peak_db(mix, 44100), -0.97)

    def test_save_refuses_audio_that_the_file_would_clip(self):
        hot = np.ones((100, 2)) * 1.3
        with self.assertRaises(CreateError) as c:
            audio.save(self.tmp / "hot.wav", hot, 44100)
        self.assertIn("clip", str(c.exception))
        self.assertFalse((self.tmp / "hot.wav").exists())
        audio.save(self.tmp / "hot2.wav", hot, 44100, bits=32, allow_over=True)
        self.assertTrue((self.tmp / "hot2.wav").exists())
        guarded = audio.peak_guard(np.clip(np.random.default_rng(3).normal(0, 1.0, (44100, 2)), -3, 3), -1.0, 44100)
        audio.save(self.tmp / "guarded.wav", guarded, 44100)
        with self.assertRaises(CreateError) as c:
            audio.save(self.tmp / "b.wav", np.zeros((10, 2)), 44100, bits=12)
        self.assertIn("16, 24 or 32", str(c.exception))
        with self.assertRaises(CreateError):
            audio.save(self.tmp / "guarded.wav", np.zeros((10, 2)), 44100)               # an existing file is never replaced

    def test_audio_errors_are_plain_sentences(self):
        txt = self.tmp / "fake.wav"
        txt.write_text("this is not audio", encoding="utf-8")
        js = self.tmp / "sheet.json"
        js.write_text("{}", encoding="utf-8")
        for bad in (self.tmp / "missing.wav", self.tmp, txt, js):
            with self.assertRaises(CreateError) as c:
                audio.load(bad)
            self.assertIsInstance(c.exception, audio.AudioReadError)
            self.assertTrue(str(c.exception).startswith("can't read"))
        from hypnomix.core import dsp
        with self.assertRaises(dsp.AudioReadError):                                   # old code that catches dsp's error still works
            audio.load(txt)
        with self.assertRaises(CreateError) as c:
            TimeMap.from_source(txt)
        self.assertIn("fake.wav", str(c.exception))

    def test_bars_to_samples_refuses_bars_that_are_not_there(self):
        tm = TimeMap.constant(120)
        self.assertEqual(audio.bars_to_samples(tm, 1, 2, 44100), (0, 4 * 44100))
        for a, b, n in ((5, 2, None), (0, 3, None), (-1, 2, None), (30, 40, 32), (1, 33, 32)):
            with self.assertRaises(CreateError):
                audio.bars_to_samples(tm, a, b, 44100, n_bars=n)
        self.assertEqual(audio.bars_to_samples(tm, 31, 32, 44100, n_bars=32)[0], 30 * 2 * 44100)
        sh = song(bars=8, bpm=100).sheet
        stm = S.timemap(sh)
        self.assertEqual(stm.n_bars, 8)
        with self.assertRaises(CreateError) as c:
            audio.bars_to_samples(stm, 5, 9, 44100)
        self.assertIn("8 bars", str(c.exception))
        bt = TimeMap.from_bar_times([0, 2, 4, 6, 8], 4)
        self.assertEqual(bt.n_bars, 4)
        with self.assertRaises(CreateError):
            audio.bars_to_samples(bt, 3, 5, 44100)

    def test_onset_slices_start_at_or_before_the_hit(self):
        for stem, key, bpm in (("kick", "kick", 110), ("kick", "kick", 140), ("snare", "snare", 110), ("hat", "hat", 110)):
            s = song(bars=16, bpm=bpm, jitter_ms=1.0)
            y = s.drum_stems[stem]
            sl = audio.onset_slices(y, s.sr)
            starts = np.array([a for a, _ in sl], float) / s.sr
            self.assertEqual(sl[-1][1], len(y))
            self.assertTrue(all(a[1] == b[0] for a, b in zip(sl[:-1], sl[1:])))
            late, early, found = [], [], 0
            hits_ = [h for h in s.truth["hits"][key] if h["sec"] > 0.05]            # not the one played before the audio starts
            for h in hits_:
                d = starts - h["sec"]
                near = d[(d > -0.012) & (d < 0.006)]
                if len(near):
                    found += 1
                    late.append(float(near.max()))
                    early.append(float(near.min()))
            self.assertGreater(found, 0.9 * len(hits_))
            self.assertLess(max(late), 0.0003, f"{stem}: a slice starts after its hit")     # at most 0.3 ms after (float rounding)
            self.assertGreater(min(early), -0.010)                                           # and not far before

    def test_peak_guard_holds_a_hot_noisy_signal_at_the_ceiling_by_an_8x_check(self):
        y = np.clip(2 * np.random.default_rng(1).standard_normal((132300, 2)), -5, 5)
        g = audio.peak_guard(y, -1.0, 44100)
        self.assertLessEqual(_true_peak_8x(g), -1.0 + 1e-3)
        self.assertLessEqual(audio.true_peak_db(g, 44100), -1.0 + 1e-3)
        sine = np.sin(2 * np.pi * 11025 * np.arange(44100) / 44100 + 0.7)[:, None] * np.array([[1.4, 1.2]])
        self.assertLessEqual(_true_peak_8x(audio.peak_guard(sine, -1.0, 44100)), -1.0 + 1e-3)
        self.assertEqual(audio.true_peak_db(np.zeros((100, 2)), 44100), -120.0)
        # blocks do not change the answer
        long = np.random.default_rng(2).normal(0, 0.2, (600000, 2))
        self.assertAlmostEqual(audio.true_peak_db(long, 44100), _true_peak_8x(long), delta=0.02)

    def test_place_into_a_one_dimensional_buffer(self):
        buf = np.zeros(1000)
        seg = np.ones((100, 1))
        out = audio.place(buf, seg, 10.5)
        self.assertIs(out, buf)
        self.assertGreater(buf[60], 0.9)
        self.assertEqual(float(buf[:9].sum()), 0.0)
        st = np.ones((100, 2))
        audio.place(np.zeros(1000), st, 3)                                              # a stereo segment into a mono buffer

    def test_engine_note_says_why(self):
        with mock.patch.dict(os.environ, {"HYPNOMIX_NO_RUBBERBAND": "1"}):
            self.assertIn("switched off", audio.engine_note())


class RepairFilesTest(Tmp):
    def run_(self, out=None, lock="", sheet=None, takes=1):
        ap = argparse.ArgumentParser()
        O.common_args(ap, takes=4)
        argv = ["--takes", str(takes)]
        for k, v in (("--out", out), ("--lock", lock), ("--sheet", sheet)):
            if v:
                argv += [k, str(v)]
        r = O.Run.from_args("drums", ap.parse_args(argv), {}, now="2026-01-31")
        r.stream = io.StringIO()
        return r

    def test_an_output_that_cannot_be_made_is_one_sentence(self):
        (self.tmp / "afile").write_text("x", encoding="utf-8")
        r = self.run_(self.tmp / "afile" / "deeper")
        with self.assertRaises(CreateError) as c:
            r.write_text("a.txt", "x", take=1, encoding="utf-8")
        self.assertIn("can't make a folder", str(c.exception))
        self.assertTrue(isinstance(c.exception, SystemExit))
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            ro = self.tmp / "ro"
            ro.mkdir()
            ro.chmod(0o500)
            try:
                with self.assertRaises(CreateError) as c2:
                    self.run_(ro / "x").write_text("a.txt", "x", take=1, encoding="utf-8")
                self.assertNotIn("Traceback", str(c2.exception))
                full = self.tmp / "ro2"
                full.mkdir()
                r2 = self.run_(full)
                r2.folder()
                (full / "drums-1").chmod(0o500)
                with self.assertRaises(CreateError) as c3:
                    r2.write_text("a.txt", "x", take=1, encoding="utf-8")
                self.assertIn("can't write", str(c3.exception))
            finally:
                ro.chmod(0o700)
                if (self.tmp / "ro2" / "drums-1").exists():
                    (self.tmp / "ro2" / "drums-1").chmod(0o700)

    def test_a_cut_or_damaged_midi_file_is_one_sentence(self):
        parts = [N.Part("Bass", "bass", [N.Note(i * 0.5, 0.4, 40 + i % 5, 90) for i in range(12)]),
                 N.Part("Drums", "drums", [N.Note(i, 0.2, 36, 100) for i in range(8)])]
        data = smf.smf_bytes(parts, TimeMap.constant(100))
        f = self.tmp / "cut.mid"
        seen = 0
        for n in range(1, len(data)):
            f.write_bytes(data[:n])
            try:
                smf.read_smf(f)
            except CreateError as e:
                seen += 1
                self.assertTrue(len(str(e)) > 15 and "Traceback" not in str(e))
            # anything else (IndexError, struct.error) would fail the test
        self.assertGreater(seen, 10)
        # a length that claims more than the file holds, and a damaged meta event
        f.write_bytes(data[:14] + b"MTrk" + struct.pack(">I", 999999) + b"\x00\xff\x51\x03\x07")
        try:
            tm = smf.read_smf(f)[1]
            self.assertTrue(any("cut short" in n for n in tm.notes))
        except CreateError:
            pass
        f.write_bytes(data[:-4])                                                         # the last track loses its end
        try:
            self.assertTrue(any("cut short" in n for n in smf.read_smf(f)[1].notes))
        except CreateError:
            pass
        f.write_bytes(data[:14] + b"MTrk" + struct.pack(">I", 8) + b"\x00\xff\x51\x03\x00\x00\x00\x00")   # a tempo of zero
        with self.assertRaises(CreateError):
            smf.read_smf(f)

    def test_lock_must_name_bars_of_the_song(self):
        sf = self.tmp / "s.json"
        S.save(sf, song(bars=8, bpm=100).sheet)
        r = self.run_(self.tmp / "o", lock="3,99", sheet=sf)
        with self.assertRaises(CreateError) as c:
            r.load_sheet()
        self.assertIn("bar 99", str(c.exception))
        self.assertIn("8 bars", str(c.exception))
        ok = self.run_(self.tmp / "o", lock="3,8", sheet=sf)
        ok.load_sheet()
        with self.assertRaises(CreateError):
            ok.check_bars([9])
        ok.check_bars([1, 8])
        # a lock that nothing read is said out loud
        ok.say("x")
        ok.finish()
        self.assertTrue(any("no bars were kept" in w for w in ok.warnings))
        used = self.run_(self.tmp / "o2", lock="3", sheet=sf)
        used.load_sheet()
        with self.assertRaises(CreateError):
            used.need_lock_source()                                                       # no earlier run: a plain sentence
        none = self.run_(self.tmp / "o3", sheet=sf)
        none.load_sheet()
        none.finish()
        self.assertFalse(any("no bars were kept" in w for w in none.warnings))

    def test_notes_the_file_must_change_are_reported(self):
        parts = [N.Part("Bass", "bass", [N.Note(0, 1, N.transpose([N.Note(0, 1, 126, 90)], 5)[0].pitch, 90), N.Note(1, 1, -3, 90),
                                          N.Note(-0.01, 0.5, 60, 130)])]
        msgs = smf.check_notes(parts)
        self.assertEqual(len(msgs), 3)
        self.assertTrue(any("pitch outside 0-127" in m for m in msgs))
        self.assertTrue(any("velocity" in m for m in msgs))
        self.assertTrue(any("before beat 0" in m for m in msgs))
        r = self.run_()
        r.write_mid("a.mid", parts, TimeMap.constant(100), take=1)
        self.assertEqual(len(r.warnings), 3)
        self.assertEqual(smf.check_notes([N.Part("ok", "bass", [N.Note(0, 1, 40, 90)])]), [])


class RepairSheetTest(unittest.TestCase):
    def test_a_sheet_with_no_chords_is_refused(self):
        sh = json.loads(json.dumps(song(bars=8, bpm=100).sheet))
        self.assertEqual(S.require_ready(sh), [])
        for b in sh["bars"]:
            b["chords"] = []
        self.assertEqual(S.validate(sh), [])
        for draft in (False, True):
            with self.assertRaises(CreateError) as c:
                S.require_ready(sh, draft)
            self.assertIn("no chords", str(c.exception))
        ok, msgs = S.readiness(sh)
        self.assertFalse(ok)
        self.assertTrue(any("no chords" in m for m in msgs))
        self.assertEqual(S.require_ready(sh, need_chords=False), [])                      # a tool that never reads chords
        self.assertIn("no chords", S.chart(sh))
        # all N.C. is the same as none
        for b in sh["bars"]:
            b["chords"] = [S.make_chord(0, 48, "N.C.")]
        with self.assertRaises(CreateError):
            S.require_ready(sh)

    def test_many_bars_without_a_chord_are_warned_about(self):
        sh = json.loads(json.dumps(song(bars=9, bpm=100).sheet))
        for b in sh["bars"][:2]:
            b["chords"] = []
        self.assertEqual(S.require_ready(sh), [])                                         # 2 of 9: fine
        for b in sh["bars"][2:5]:
            b["chords"] = []
        w = S.require_ready(sh)
        self.assertEqual(len(w), 1)
        self.assertIn("5 of the 9 bars have no chord", w[0])

    def test_the_run_refuses_a_sheet_with_no_chords_unless_told_not_to_mind(self):
        sh = json.loads(json.dumps(song(bars=8, bpm=100).sheet))
        for b in sh["bars"]:
            b["chords"] = []
        with tempfile.TemporaryDirectory() as td:
            sf = Path(td) / "s.json"
            S.save(sf, sh)
            ap = argparse.ArgumentParser()
            O.common_args(ap)
            a = ap.parse_args(["--sheet", str(sf), "--draft"])
            with self.assertRaises(CreateError):
                O.Run.from_args("drums", a, {}).load_sheet()
            O.Run.from_args("drums", a, {}).load_sheet(need_chords=False)

    def test_the_meter_is_checked(self):
        for bad in ((4, 0), (0, 4), (-3, 4), (4, 3), (4.5, 4), (4,), None, "4/0", "0/4", (33, 4), (4, 64), (True, 4), "four"):
            with self.assertRaises(CreateError, msg=repr(bad)):
                S.new_sheet("T", 100, bad, "C", "C F")
        for good, bpb in (((4, 4), 4.0), ("3/4", 3.0), ((6, 8), 3.0), ((7.0, 8), 3.5), ((5, 4), 5.0), ((2, 2), 4.0), (np.int64(4), None)):
            if bpb is None:
                continue
            sh = S.new_sheet("T", 100, good, "C", "C F")
            self.assertAlmostEqual(sh["bars"][0]["beats"], bpb)
            self.assertEqual(S.validate(sh), [])

    def test_a_typed_key_keeps_its_spelling(self):
        for text, name in (("Eb minor", "Eb minor"), ("C# minor", "C# minor"), ("F# major", "F# major"), ("Db major", "Db major"),
                           ("Gb major", "Gb major"), ("D# minor", "D# minor"), ("bb minor", "Bb minor"), ("A minor", "A minor"),
                           ("Ab", "Ab major"), ("C dorian", "C dorian")):
            self.assertEqual(S.parse_key(text)["name"], name, text)
        sh = S.new_sheet("T", 100, (4, 4), "Eb minor", "Ebm Abm Bb Db")
        self.assertIn("key Eb minor", S.chart(sh))
        self.assertEqual(S.key_at(sh, 1)["name"], "Eb minor")
        self.assertIn("key F# major", S.chart(S.new_sheet("T", 100, (4, 4), "F# major", "F# B")))
        # a key that comes from a number gets the usual name; flats follow the real key signature
        self.assertEqual([S.key_name(t, "minor") for t in (3, 1, 6, 8, 10)], ["Eb minor", "C# minor", "F# minor", "G# minor", "Bb minor"])
        self.assertEqual([S.key_name(t, "major") for t in (1, 3, 6, 8, 10)], ["Db major", "Eb major", "F# major", "Ab major", "Bb major"])
        self.assertTrue(S.key_flats(3, "minor"))                                           # Eb minor: six flats
        self.assertFalse(S.key_flats(9, "minor"))
        self.assertTrue(S.key_flats(2, "dorian") is False and S.key_flats(7, "dorian") is True)
        # a key dict with a stale name does not keep the wrong spelling
        k = dict(S.parse_key("Eb minor"), tonic=5)
        self.assertEqual(S.parse_key(k)["name"], "F minor")

    def test_the_form_is_checked(self):
        for bad in ("verse 8 chorus 8", "verse2 8", "verse 8 9", "8 verse"):
            with self.assertRaises(CreateError, msg=bad) as c:
                S.parse_form(bad)
        with self.assertRaises(CreateError) as c:
            S.parse_form("verse 8 chorus 8")
        self.assertIn("between commas", str(c.exception))
        self.assertEqual([(n, b) for n, b, _ in S.parse_form("intro 4, pre-chorus 8, chorus 8@0.9")],
                         [("intro", 4), ("pre-chorus", 8), ("chorus", 8)])
        sh = S.new_sheet("K", 100, (4, 4), "C", "C F G Am C F G Am", "verse 4")
        self.assertEqual(len(sh["bars"]), 4)
        self.assertEqual(len(sh["questions"]), 1)
        self.assertIn("4 bars of chords were not used", sh["questions"][0])
        self.assertIn("question:", S.chart(sh))
        sh2 = S.new_sheet("K", 100, (4, 4), "C", "C F G Am", "verse 8")                   # fewer chords than bars: they repeat
        self.assertEqual(sh2["questions"], [])
        self.assertEqual(S.new_sheet("K", 100, (4, 4), "C", "C F G Am")["questions"], [])


class RepairRngTest(unittest.TestCase):
    def test_cap_limits_the_standard_deviation_not_each_value(self):
        g = R.rng(1, 1, 1, "x")
        v = R.jitter_ms(g, 100000, 3.0, cap_ms=4.0)
        self.assertAlmostEqual(float(v.std()), 3.0, delta=0.05)                            # sd 3 is under the cap of 4: untouched
        self.assertLessEqual(float(np.abs(v).max()), 9.0 + 1e-9)                           # values stay within 3 sd
        w = R.jitter_ms(R.rng(1, 1, 1, "x"), 100000, 8.0, cap_ms=2.0)
        self.assertAlmostEqual(float(w.std()), 2.0, delta=0.05)                            # sd 8 is cut to the cap of 2
        self.assertLessEqual(float(np.abs(w).max()), 6.0 + 1e-9)
        self.assertIn("STANDARD DEVIATION", R.__doc__)



# ================================================================ the end-to-end repairs
class IntendedPositionTest(unittest.TestCase):
    """Which bar is this note in? One answer: the bar of its intended position, never the bar before for a downbeat played early."""

    G = N.BarGrid(4, n_bars=8)

    def test_a_downbeat_played_early_belongs_to_its_own_bar(self):
        early = N.Note(7.996, 1.0, 52, 90, grid=8.0)                  # what the feel layer makes of a downbeat
        read_back = N.Note(7.996, 1.0, 52, 90)                        # the same note read back from a MIDI file
        for n in (early, read_back):
            self.assertEqual(N.bar_of(n, self.G), 3, n)
            self.assertEqual(N.beat_in_bar(n, self.G), 0.0)
            self.assertEqual(N.in_bars([n], self.G, 3), [n])
            self.assertEqual(N.in_bars([n], self.G, 2), [])
        self.assertEqual(N.bar_of(N.Note(7.5, 0.25, 60, 80), self.G), 2)             # a note really late in bar 2 stays in bar 2
        self.assertEqual(N.bar_of(N.Note(8.004, 1, 60, 80), self.G), 3)
        self.assertEqual(N.bar_of(N.Note(7.917, 0.0833, 60, 80), self.G), 2)         # the last slot of a triplet grid is still bar 2

    def test_the_intended_position_wins_over_a_start_far_from_it(self):
        n = N.Note(7.917, 1.0, 52, 90, grid=8.0)                       # 50 ms early at 100 BPM: further than any rounding would forgive
        self.assertEqual(N.bar_of(n, self.G), 3)
        self.assertEqual(N.bar_of(n.copy(grid=None), self.G), 2)       # without it the start decides
        self.assertEqual(N.bar_of(N.Note(4.01, 1, 60, 80, grid=4.0), self.G), 2)

    def test_the_slot_survives_copies_moves_and_json(self):
        n = N.Note(3.98, 1.0, 52, 90, grid=4.0)
        self.assertEqual(n.at, 4.0)
        self.assertEqual(N.Note(3.98, 1.0, 52, 90).at, 3.98)
        self.assertEqual(n.copy(vel=50).grid, 4.0)
        m = n.moved(8.0, 2)
        self.assertEqual((m.start_beat, m.grid, m.pitch), (11.98, 12.0, 54))
        self.assertEqual(N.Note.from_json(json.loads(json.dumps(n.to_json()))), n)
        self.assertNotIn("grid", N.Note(1, 1, 60, 80).to_json())
        self.assertEqual(N.notes_hash([N.Part("p", "pad", [n])]), N.notes_hash([N.Part("p", "pad", [n.copy(grid=None)])]))

    def test_the_feel_layer_keeps_the_slot_so_a_locked_bar_keeps_its_downbeat(self):
        import copy
        from hypnomix.create import humanise
        sh = copy.deepcopy(song(bars=8, bpm=100).sheet)
        rf = sh["feel"]["roles"]["bass"]
        rf["slot_offset_ms"] = [-20.0] * len(rf["slot_offset_ms"])                  # a player who leans 20 ms early
        part = N.Part("b", "bass", [N.Note(4.0 * k, 2.0, 40, 90) for k in range(8)])
        newp, _ = humanise.apply(part, sh, {"feel": 1.0, "role": "bass"}, seed=3)
        g = S.grid(sh)
        self.assertTrue(all(n.start_beat < n.grid - 0.02 for n in newp.notes[1:]), [(n.start_beat, n.grid) for n in newp.notes])
        self.assertEqual([N.bar_of(n, g) for n in newp.notes], list(range(1, 9)))      # every note stays in the bar it was made for
        for bar in range(1, 9):
            self.assertEqual(len(N.in_bars(newp.notes, g, bar)), 1, bar)
        old = [n.copy(grid=None) for n in newp.notes]                                  # what a MIDI file gives back
        new = [n.copy(vel=60) for n in newp.notes]
        out = N.keep_locked_bars(new, old, [3], g)
        self.assertEqual([n.vel for n in out if N.bar_of(n, g) == 3], [old[2].vel])   # bar 3 is the old take's, and not empty
        self.assertNotEqual(old[2].vel, 60)
        self.assertEqual(sorted(N.bar_of(n, g) for n in out), list(range(1, 9)))

    def test_the_lock_keeps_the_notes_played_a_hair_early(self):
        old = [N.Note(7.996, 4.0, 52, 90), N.Note(8.5, 0.5, 55, 91), N.Note(1.0, 1.0, 60, 92)]          # from a MIDI file: no slot kept
        new = [N.Note(7.998, 4.0, 52, 70, grid=8.0), N.Note(8.5, 0.5, 55, 71, grid=8.5), N.Note(1.0, 1.0, 60, 72, grid=1.0)]
        out = N.keep_locked_bars(new, old, [3], self.G)
        self.assertEqual(sorted((n.pitch, n.vel) for n in out if N.bar_of(n, self.G) == 3), [(52, 90), (55, 91)])
        self.assertEqual([n.vel for n in out if N.bar_of(n, self.G) == 1], [72])
        # a held note of an unlocked bar still ends where the locked bar starts
        held = N.keep_locked_bars([N.Note(4.0, 8.0, 40, 80, grid=4.0)], [], [3], self.G)
        self.assertEqual((held[0].start_beat, held[0].end), (4.0, 8.0))

    def test_the_window_is_a_stretch_of_time_so_a_fast_song_keeps_a_downbeat_played_30_ms_early(self):
        # 30 ms is 0.085 beat at 170 BPM (more than the 0.06-beat floor) and 0.05 beat at 100 BPM
        for bpm, ms, want_tol in ((170.0, 30.0, 0.125), (100.0, 30.0, 0.075), (60.0, 30.0, N.GRID_TOLERANCE)):
            sh = song(bars=8, bpm=bpm).sheet
            g = S.grid(sh)
            self.assertAlmostEqual(g.tolerance(3), want_tol, places=9)
            early = 12.0 - ms / 1000.0 * bpm / 60.0                      # the bar-4 downbeat, `ms` early, as a MIDI file gives it back
            n = N.Note(early, 1.0, 31, 90)                              # no intended position
            self.assertEqual(N.bar_of(n, g), 4, (bpm, n))
            self.assertEqual(N.beat_in_bar(n, g), 0.0)
            self.assertEqual(N.in_bars([n], g, 4), [n])
            self.assertEqual(N.in_bars([n], g, 3), [])
        # a grid that does not know its tempo keeps the old 0.06-beat floor, so the same note is the bar before
        g170 = N.BarGrid(4, n_bars=8)
        self.assertEqual(N.bar_of(N.Note(12.0 - 0.085, 1.0, 31, 90), g170), 3)
        self.assertEqual(N.bar_of(N.Note(12.0 - 0.085, 1.0, 31, 90), N.BarGrid(4, n_bars=8, sec_per_beat=60.0 / 170.0)), 4)
        self.assertEqual(N.bar_of(N.Note(12.0 - 0.085, 1.0, 31, 90), N.BarGrid(4, n_bars=8).follow_tempo(TimeMap.constant(170.0))), 4)

    def test_the_window_never_reaches_a_real_slot_of_the_bar_before(self):
        g = S.grid(song(bars=8, bpm=200.0).sheet)                       # 45 ms is 0.15 beat here: the cap holds it under 0.125
        self.assertEqual(g.tolerance(2), N.MAX_TOLERANCE)
        self.assertEqual(N.bar_of(N.Note(8.0 - 1.0 / 6.0, 0.1, 60, 80), g), 2)      # the last triplet sixteenth of bar 2 stays in bar 2
        self.assertEqual(N.bar_of(N.Note(8.0 - 0.12, 0.1, 60, 80), g), 3)
        self.assertEqual(N.last_bar([N.Note(28.0, 4.1, 50, 80)], g), 8)             # ends 0.1 beat past the song's end: still bar 8

    def test_a_tempo_map_gives_each_bar_its_own_window(self):
        sh = song(bars=8, bpm=100.0, tempo_ramp=(60.0, 180.0)).sheet
        g = S.grid(sh)
        tols = [g.tolerance(b) for b in range(1, 9)]
        self.assertEqual(tols, sorted(tols))
        self.assertGreater(tols[-1], tols[0] + 0.03)

    def test_a_locked_bar_keeps_its_early_downbeat_at_170_bpm(self):
        import copy
        from hypnomix.create import humanise
        sh = copy.deepcopy(song(bars=8, bpm=170.0).sheet)
        rf = sh["feel"]["roles"]["bass"]
        rf["slot_offset_ms"] = [-30.0] * len(rf["slot_offset_ms"])
        g = S.grid(sh)
        part = N.Part("b", "bass", [N.Note(4.0 * k, 2.0, 40 + k, 90) for k in range(8)])
        newp, _ = humanise.apply(part, sh, {"feel": 1.0, "role": "bass"}, seed=3)
        old = [n.copy(grid=None) for n in newp.notes]                                   # what the MIDI file of the first take gives back
        self.assertTrue(all(n.start_beat < 4.0 * k - 0.07 for k, n in enumerate(old) if k), [n.start_beat for n in old])
        self.assertEqual([N.bar_of(n, g) for n in old], list(range(1, 9)))
        new = [n.copy(vel=50) for n in newp.notes]
        out = N.keep_locked_bars(new, old, [4], g)
        self.assertEqual([n.vel for n in out if N.bar_of(n, g) == 4], [old[3].vel])      # bar 4 is the old take's downbeat, not empty
        self.assertEqual(sorted(N.bar_of(n, g) for n in out), list(range(1, 9)))

    def test_a_chart_never_prints_the_downbeat_as_beat_five_of_the_bar_before(self):
        g = N.BarGrid(4, n_bars=4)
        part = N.Part("hook", "lead", [N.Note(0.0, 1, 72, 80), N.Note(3.00417, 1, 69, 80), N.Note(3.99792, 1, 72, 80),
                                       N.Note(7.99583, 1, 74, 80, grid=8.0), N.Note(9.5, 0.5, 67, 80, grid=9.5)])
        text = O.preview([part], g)
        self.assertNotIn("4.99", text)
        self.assertNotIn("3.99", text)
        self.assertIn("bar 1: C5@1 A4@4", text)                                       # 3.00417 is beat 4 of bar 1
        self.assertIn("bar 2: C5@1", text)                                            # 3.99792 is the downbeat of bar 2
        self.assertIn("bar 3: D5@1 G4@2.5", text)                                     # 7.99583 (slot 8.0) is the downbeat of bar 3
        odd = N.BarGrid(3.5, n_bars=3)                                                 # a 7/8 bar: no beat 4.5 of the bar before either
        text78 = O.preview([N.Part("p", "pad", [N.Note(3.4985, 1, 53, 80)])], odd)
        self.assertIn("bar 2: F3@1", text78)
        d = N.Part("d", "drums", [N.Note(0, 0.1, 36, 100), N.Note(3.99, 0.1, 36, 100), N.Note(4.0, 0.1, 38, 100)])
        kick_bar2 = [l for l in O.preview([d], N.BarGrid(4, n_bars=2)).splitlines() if "kick" in l]
        self.assertTrue(kick_bar2[1].split("|")[1].startswith("X"), kick_bar2)           # the kick played early is the first step of bar 2

    def test_the_last_bar_of_a_part_does_not_count_a_few_milliseconds_over_the_line(self):
        g = N.BarGrid(4, n_bars=20)
        self.assertEqual(N.last_bar([N.Note(76.0, 4.004, 50, 80)], g), 20)           # ends 4 ms past the song's end: still bar 20
        self.assertEqual(N.last_bar([N.Note(76.0, 4.5, 50, 80)], g), 21)
        self.assertEqual(N.last_bar([], g), 0)


class SongEndTest(Tmp):
    def run_(self, sheet, out=None):
        ap = O.parser("pad", "x", takes=1)
        argv = ["--sheet", str(sheet)] + (["--out", str(out)] if out else [])
        r = O.Run.from_args("pad", ap.parse_args(argv), {}, now="2026-01-31")
        r.stream = io.StringIO()
        r.load_sheet()
        return r

    def test_a_part_never_runs_past_the_last_bar_of_the_sheet(self):
        sh = song(bars=4, bpm=120).sheet                                               # 16 beats
        S.save(self.tmp / "sheet.json", sh)
        r = self.run_(self.tmp / "sheet.json", self.tmp / "o")
        tm = r.timemap()
        part = N.Part("Pad", "pad", [N.Note(0, 4, 60, 80), N.Note(15.0, 1.081, 62, 80), N.Note(16.0, 1, 64, 80), N.Note(17, 1, 65, 80)])
        kept = r.clip([part])
        self.assertEqual(len(part.notes), 4)                                            # the part given is not changed
        self.assertEqual([n.pitch for n in kept[0].notes], [60, 62])
        self.assertEqual(kept[0].notes[1].end, 16.0)
        path = r.write_mid("take-1.mid", [part], tm, take=1)
        back = smf.read_smf(path)[0][0]
        self.assertEqual(sorted(n.pitch for n in back.notes), [60, 62])
        self.assertLessEqual(max(n.end for n in back.notes), 16.0 + 1e-6)
        self.assertTrue(any("left out" in w for w in r.warnings), r.warnings)

    def test_a_few_milliseconds_over_the_end_is_cut_quietly(self):
        sh = song(bars=4, bpm=120).sheet
        S.save(self.tmp / "sheet.json", sh)
        r = self.run_(self.tmp / "sheet.json", self.tmp / "o")
        out = r.clip([N.Part("Pad", "pad", [N.Note(12.0, 4.004, 60, 80)])])
        self.assertEqual(out[0].notes[0].end, 16.0)
        self.assertEqual(r.warnings, [])

    def test_without_a_sheet_the_parts_come_back_as_they_are(self):
        r = O.Run("drums", {}, None, 1, 1, [], False, None, False, "2026-01-31", io.StringIO())
        p = N.Part("p", "pad", [N.Note(100, 10, 60, 80)])
        self.assertEqual(r.clip([p])[0].notes, p.notes)
        self.assertIsNone(r.song_end_beat())


class WriterTest(Tmp):
    """One audio writer: 24-bit by default, float on request, and the same bytes every time."""

    def run_(self, **kw):
        r = O.Run("drums", {}, self.tmp / "o", 1, 1, [], False, None, False, "2026-01-31", io.StringIO(), **kw)
        return r

    @staticmethod
    def peak_clock(path):
        data = Path(path).read_bytes()
        i = data.index(b"PEAK")
        return struct.unpack("<I", data[i + 12:i + 16])[0]

    def test_audio_is_24_bit_by_default_float_on_request_and_16_when_a_tool_asks(self):
        import soundfile as sf
        y = (np.sin(np.arange(4410) * 0.05) * 0.4)[:, None] * np.ones((1, 2))
        r = self.run_()
        paths = {}
        for name, kw, want in (("a.wav", {}, "PCM_24"), ("b.wav", {"bits": 16}, "PCM_16"), ("c.wav", {"bits": 32}, "FLOAT"),
                               ("d.wav", {"bits": 24}, "PCM_24")):
            paths[name] = r.write_wav(name, y, 44100, **kw)
            self.assertEqual(sf.info(str(paths[name])).subtype, want, name)
        f = self.run_(keep_float=True)
        self.assertEqual(sf.info(str(f.write_wav("e.wav", y, 44100))).subtype, "FLOAT")
        self.assertEqual(sf.info(str(f.write_wav("g.wav", y, 44100, bits=24))).subtype, "FLOAT")        # --float turns 24 into float
        self.assertEqual(sf.info(str(f.write_wav("h.wav", y, 44100, bits=16))).subtype, "PCM_16")       # a depth chosen by name stays
        self.assertLess(paths["a.wav"].stat().st_size, (f.folder() / "e.wav").stat().st_size)

    def test_a_sketch_ends_on_silence_drums_included(self):
        tm = TimeMap.constant(120)
        for role, notes in (("drums", [N.Note(1.9, 0.5, 49, 120)]), ("pad", [N.Note(0, 8, 60, 90)]), ("bass", [N.Note(0, 8, 40, 90)])):
            y = synth.render_part(N.Part("p", role, notes), tm, length_sec=1.0)
            self.assertEqual(len(y), 44100)
            self.assertGreater(float(np.abs(y[-2000:-400]).max()), 0.01, role)           # it was still sounding when the buffer ended
            self.assertLess(float(np.abs(y[-1]).max()), 1e-6, role)
            self.assertLess(float(np.abs(y[-20:]).max()), 0.2 * float(np.abs(y[-2000:-400]).max()), role)    # and it fell away
        two = synth.render_parts([N.Part("a", "drums", [N.Note(1.9, 0.5, 49, 120)]), N.Part("b", "pad", [N.Note(0, 8, 60, 90)])],
                                 tm, length_sec=1.0)
        self.assertLess(float(np.abs(two[-1]).max()), 1e-6)

    def test_a_float_file_does_not_carry_the_clock_so_the_bytes_repeat(self):
        y = (np.sin(np.arange(4410) * 0.05) * 0.4)[:, None] * np.ones((1, 2))
        a = audio.save(self.tmp / "a.wav", y, 44100, 32)
        time.sleep(1.1)                                              # the clock is whole seconds: let one tick pass
        b = audio.save(self.tmp / "b.wav", y, 44100, 32)
        self.assertEqual(self.peak_clock(a), 0)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        import soundfile as sf
        back, sr = sf.read(str(a), dtype="float32", always_2d=True)    # nothing but the four bytes changed
        np.testing.assert_allclose(back, y.astype(np.float32), atol=1e-7)
        for bits in (16, 24):
            p = audio.save(self.tmp / f"p{bits}.wav", y, 44100, bits)
            self.assertNotIn(b"PEAK", p.read_bytes())

    def test_askpart_writes_its_sketch_as_24_bit_pcm_or_float_like_every_tool(self):
        import contextlib
        import soundfile as sf
        from hypnomix.create import askpart
        S.save(self.tmp / "sheet.json", song(bars=4, bpm=120).sheet)
        for extra, want in (([], "PCM_24"), (["--float"], "FLOAT")):
            dest = self.tmp / f"ask{len(extra)}"
            with contextlib.redirect_stdout(io.StringIO()):
                askpart.main(["--sheet", str(self.tmp / "sheet.json"), "--request", json.dumps({"role": "bass", "takes": 1}),
                              "--draft", "--out", str(dest)] + extra)
            wavs = sorted(dest.rglob("*.wav"))
            self.assertEqual([w.name for w in wavs], ["take-1-sketch.wav"])
            self.assertEqual(sf.info(str(wavs[0])).subtype, want)

    def test_the_same_seed_gives_the_same_bytes_for_chop_stack_granulate_and_reverb(self):
        import contextlib
        from hypnomix.create import chop, granulate, reverb, stack
        s = song(bars=6, bpm=120)
        w = s.write_wavs(self.tmp / "wav")
        S.save(self.tmp / "sheet.json", s.sheet)

        def tree(folder):
            return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(Path(folder).rglob("*")) if p.is_file()}

        for name, mod, src, extra in (("chop", chop, w["mix"], []), ("chop", chop, w["mix"], ["--float"]),
                                      ("stack", stack, w["vocal"], []), ("granulate", granulate, w["mix"], []),
                                      ("reverb", reverb, w["mix"], ["--float"]), ("reverb", reverb, w["mix"], [])):
            trees = []
            for k in (1, 2):
                dest = self.tmp / f"{name}{'f' if extra else ''}{k}"
                with contextlib.redirect_stdout(io.StringIO()):
                    mod.main([str(src), "--sheet", str(self.tmp / "sheet.json"), "--out", str(dest), "--takes", "1"] + extra)
                trees.append(tree(dest / f"{name}-1"))
                if k == 1:
                    time.sleep(1.05)                                 # a clock in any file would show now
            self.assertEqual(sorted(trees[0]), sorted(trees[1]), (name, extra))
            for f in trees[0]:
                self.assertEqual(trees[0][f], trees[1][f], f"{name} {extra}: {f} differs between two runs with the same seed")
            self.assertGreaterEqual(sum(1 for f in trees[0] if f.endswith(".wav")), 1)


class OptionsTest(unittest.TestCase):
    """A command cannot use some standard options: it says so the same way everywhere."""

    ARGS = {"seed": ["--seed", "7"], "takes": ["--takes", "3"], "lock": ["--lock", "2"], "draft": ["--draft"], "float": ["--float"]}

    def test_every_command_in_the_table_refuses_what_it_cannot_use_in_one_sentence(self):
        self.assertTrue(O.UNUSED)
        for cmd, opts in O.UNUSED.items():
            for opt in opts:
                ap = O.parser(cmd, "the help text", takes=1)
                with self.assertRaises(CreateError) as cm:
                    ap.parse_args(self.ARGS[opt])
                msg = str(cm.exception)
                self.assertTrue(msg.startswith(f"hypnomix {cmd} takes no --{opt}: "), msg)
                self.assertNotIn("\n", msg)
                self.assertIsInstance(cm.exception, SystemExit)
                self.assertNotIn(f"--{opt}", ap.format_help().split("Workshop options")[1], f"{cmd}: --{opt} is still in -h")
            others = [o for o in ("seed", "takes", "lock", "draft", "float") if o not in opts]
            for opt in others:                                                   # everything else is accepted
                O.parser(cmd, "the help text", takes=1).parse_args(self.ARGS[opt])

    def test_draft_with_no_lead_sheet_says_it_changed_nothing(self):
        for draft, sheet in ((True, None), (False, None)):
            r = O.Run("reverb", {}, None, 1, 1, (), False, sheet, draft, "2026-01-31", io.StringIO())
            r.finish()
            self.assertEqual(any("--draft was given but no lead sheet" in w for w in r.warnings), draft)
        sh = song(bars=4, bpm=100).sheet
        r = O.Run("reverb", {}, None, 1, 1, (), False, None, True, "2026-01-31", io.StringIO())
        r.use_sheet(sh)
        r.finish()
        self.assertEqual(r.warnings, [])                                    # a sheet was read: the option had its use

    def test_the_default_is_not_a_refusal(self):
        a = O.parser("feel", "x", takes=1).parse_args(["--takes", "1", "--seed", "1"])
        self.assertEqual((a.takes, a.seed), (1, 1))

    def test_a_command_can_declare_its_own_with_its_own_reason(self):
        ap = O.parser("mytool", "x", unused={"takes": "it has one answer only", "--lock": ""})
        with self.assertRaises(CreateError) as cm:
            ap.parse_args(["--takes", "2"])
        self.assertEqual(str(cm.exception), "hypnomix mytool takes no --takes: it has one answer only")
        with self.assertRaises(CreateError) as cm:
            ap.parse_args(["--lock", "3"])
        self.assertIn("takes no --lock", str(cm.exception))
        self.assertEqual(O.parser("mytool", "x", takes=4).parse_args(["--takes", "9"]).takes, 9)       # not in the table: all used
        with self.assertRaises(ValueError):
            O.parser("mytool", "x", unused=("colour",))

    def test_the_real_commands_say_it_the_same_way(self):
        for argv, cmd, opt in ((["feel", "--takes", "2"], "feel", "takes"), (["feel", "--lock", "1"], "feel", "lock"),
                               (["chords", "--takes", "3"], "chords", "takes"), (["hear", "--seed", "3"], "hear", "seed"),
                               (["hear", "--lock", "1"], "hear", "lock"), (["hear", "--draft"], "hear", "draft"),
                               (["leadsheet", "--takes", "2"], "leadsheet", "takes"), (["recipe", "--lock", "1"], "recipe", "lock"),
                               (["chords", "--seed", "5"], "chords", "seed"), (["feel", "--seed", "5"], "feel", "seed"),
                               (["leadsheet", "--seed", "5"], "leadsheet", "seed")):
            with self.assertRaises(SystemExit) as cm:
                cli.main(argv)
            self.assertTrue(str(cm.exception).startswith(f"hypnomix {cmd} takes no --{opt}: "), (argv, str(cm.exception)))

    def test_a_failed_create_command_with_json_prints_json(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf), self.assertRaises(SystemExit) as cm:
            cli.main(["feel", "--takes", "2", "--json"])
        self.assertEqual(cm.exception.code, 1)
        d = json.loads(buf.getvalue())
        self.assertEqual((d["command"], d["ok"]), ("hypnomix feel", False))
        self.assertIn("takes no --takes", d["error"])

    def test_hear_names_its_folder_from_and_still_takes_the_old_spelling_unlisted(self):
        from hypnomix.create import hear
        with tempfile.TemporaryDirectory() as td:
            S.save(Path(td) / "sheet.json", song(bars=4, bpm=100).sheet)
            for flag in ("--from", "--takes"):                    # --takes FOLDER is the old spelling: it works for one more release
                with self.assertRaises(SystemExit) as cm:
                    cli.main(["hear", flag, str(Path(td) / "nowhere"), "--sheet", str(Path(td) / "sheet.json")])
                self.assertIn("--from nowhere: that is not a folder", str(cm.exception), flag)
        text = io.StringIO()
        with mock.patch("sys.stdout", text), self.assertRaises(SystemExit):
            hear.main(["-h"])
        h = text.getvalue()
        self.assertIn("--from FOLDER", h)
        self.assertNotIn("--takes", h.split("Workshop options")[1])
        self.assertNotIn("--seed", h.split("Workshop options")[1])


class StartUpTest(unittest.TestCase):
    def test_a_create_command_loads_no_heavy_library_to_print_its_help(self):
        import subprocess
        names = [n for _, cmds in cli.GROUPS if _.startswith("Workshop") for n, _, _ in cmds]
        code = ("import importlib, sys; mods = %r\n"
                "for m in mods: importlib.import_module('hypnomix.create.' + m)\n"
                "print(sorted(x for x in ('scipy.signal', 'scipy.ndimage', 'scipy.stats', 'scipy.interpolate', 'scipy.optimize',"
                " 'librosa', 'numba', 'sklearn') if x in sys.modules))" % names)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(Path(__file__).resolve().parents[1]), encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertEqual(r.stdout.strip(), "[]", "a heavy library is imported at the top of a Workshop command: -h pays for it")

    def test_every_create_command_prints_its_help_quickly(self):
        import subprocess
        names = [n for _, cmds in cli.GROUPS if _.startswith("Workshop") for n, _, _ in cmds]
        slow = []
        for n in names:
            t0 = time.time()
            r = subprocess.run([sys.executable, "-m", "hypnomix.cli", n, "-h"], capture_output=True, text=True,
                               cwd=str(Path(__file__).resolve().parents[1]), encoding="utf-8")
            self.assertEqual(r.returncode, 0, n)
            self.assertIn("usage:", r.stdout, n)
            if time.time() - t0 > 1.5:                                 # half a second on a quiet computer; room for a busy one
                slow.append((n, round(time.time() - t0, 2)))
        self.assertEqual(slow, [])

    def test_the_lazy_module_imports_on_first_use(self):
        from hypnomix.create import lazy_module
        m = lazy_module("math")
        self.assertIn("lazy module", repr(m))
        self.assertEqual(m.sqrt(16), 4.0)


class NamesTest(unittest.TestCase):
    def test_ordinary_words_pass_and_a_name_still_fails(self):
        import hashlib
        import test_lessons as L
        self.assertIsNone(F.names_in("a few steady sine waves, a chord boss, a lexicon of cut points and a pedal board"))
        probe = "zz made-up brand"
        fp = hashlib.sha256(probe.encode()).hexdigest()[:12]
        L.BANNED.add(fp)
        try:
            self.assertEqual(F.names_in("Put the ZZ Made-Up Brand on it."), "ZZ Made-Up Brand")
            self.assertIsNone(F.names_in("Put a compressor on it."))
        finally:
            L.BANNED.discard(fp)
        self.assertIsNotNone(F.names_in("see " + "/Us" + "ers/someone/song.wav"))
        self.assertIsNone(F.names_in("see /tmp/song.wav and C:\\songs"))

    def test_no_create_file_names_a_product_an_artist_a_person_or_this_computer(self):
        root = Path(__file__).resolve().parents[1]
        files = (sorted((root / "hypnomix" / "create").glob("*.py")) + sorted((root / "hypnomix" / "create" / "data").glob("*"))
                 + sorted((root / "hypnomix" / "app" / "wiki" / "articles").glob("30-*.html"))
                 + sorted((root / "tests").glob("test_create_*.py")) + [root / "tests" / "create_fixtures.py",
                                                                         root / "docs" / "CREATE.md", root / "hypnomix" / "app" / "create_api.py",
                                                                         root / "hypnomix" / "app" / "create.js"])
        for f in files:
            text = f.read_text(encoding="utf-8")
            hit = F.names_in(text, paths=not f.name.startswith(("test_", "create_fixtures")))     # a test may say what path it refuses
            self.assertIsNone(hit, f"{f.name}: {hit}")

    def test_no_test_writes_a_name_in_pieces_or_backwards(self):
        """The rule is: no name in plain text in a test, not even split or reversed. Every string a test file builds is read the way
        the Python parser sees it (pieces joined, the text reversed too) and run through F.names_in, and the two usual ways round it
        are refused by shape: a lowercase word written as two literals joined with +, and a list of words reversed on the fly."""
        root = Path(__file__).resolve().parent
        for f in sorted(root.glob("test_create_*.py")) + [root / "create_fixtures.py"]:
            self.assertEqual(self.name_trouble(f.read_text(encoding="utf-8")), [], f.name)

    @staticmethod
    def name_trouble(source):
        """What in a Python test file hides a name: [(line, what)]."""
        import ast
        tree = ast.parse(source)
        found = []

        def word(x):
            return isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.isalpha() and x.value.islower()

        def text(x):
            return isinstance(x, ast.Constant) and isinstance(x.value, str)

        def is_reverse(x):                                            # x[::-1]
            return (isinstance(x, ast.Subscript) and isinstance(x.slice, ast.Slice) and isinstance(x.slice.step, ast.UnaryOp)
                    and isinstance(x.slice.step.op, ast.USub))

        wordlists = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, (ast.List, ast.Tuple))
                     and sum(text(e) for e in n.value.elts) >= 3 for t in n.targets if isinstance(t, ast.Name)}   # names of lists of strings

        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                if word(node.left) and word(node.right):
                    found.append((line, "a lowercase word written as two pieces joined with +"))
                parts, cur = [], node
                while isinstance(cur, ast.BinOp) and isinstance(cur.op, ast.Add):          # "ab" + "cd" + "ef": the chain as one string
                    parts.append(cur.right)
                    cur = cur.left
                parts.append(cur)
                if all(text(p) for p in parts):
                    s = "".join(p.value for p in reversed(parts))
                    if F.names_in(s, paths=False):
                        found.append((line, "a name written in pieces"))
            if isinstance(node, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
                it = node.generators[0].iter
                if (isinstance(it, (ast.List, ast.Tuple)) and sum(text(x) for x in it.elts) >= 3) or \
                        (isinstance(it, ast.Name) and it.id in wordlists):
                    for sub in ast.walk(node.elt):
                        if is_reverse(sub):
                            found.append((line, "a list of words reversed on the fly"))
            if is_reverse(node) and text(node.value) and F.names_in(node.value.value[::-1], paths=False):
                found.append((line, "a name in a string (reversed)"))
            if text(node) and len(node.value) >= 3 and F.names_in(node.value, paths=False):
                found.append((line, "a name in a string"))
        return found

    def test_the_guard_sees_pieces_reversed_lists_and_reversed_strings(self):
        import hashlib
        import test_lessons as L
        probe = "zz made-up brand"
        fp = hashlib.sha256(probe.encode()).hexdigest()[:12]
        L.BANNED.add(fp)
        try:
            self.assertEqual(self.name_trouble("x = 'ab' + 'cd'\n")[0][1], "a lowercase word written as two pieces joined with +")
            self.assertEqual(self.name_trouble("y = [w[::-1] for w in ['a', 'b', 'c']]\n")[0][1], "a list of words reversed on the fly")
            self.assertEqual(self.name_trouble("z = 'dnarb pu-edam zz'[::-1]\n")[0][1], "a name in a string (reversed)")
            self.assertEqual(self.name_trouble("wl = ['a', 'b', 'c']\ny = [w[::-1] for w in wl]\n")[0][1], "a list of words reversed on the fly")
            self.assertEqual(self.name_trouble("rows = [1, 2, 3]\ny = [r[::-1] for r in rows]\n"), [])
            self.assertEqual(self.name_trouble("z = 'zz made-up' + ' brand'\n")[0][1], "a name written in pieces")
            self.assertEqual(self.name_trouble("z = 'zz made-up brand'\n")[0][1], "a name in a string")
        finally:
            L.BANNED.discard(fp)
        self.assertEqual(self.name_trouble("n = 'a' + str(3)\nm = 'two words' + ' more words'\nk = [w for w in 'abc']\n"), [])


class CliTest(unittest.TestCase):
    def test_the_create_group_is_registered(self):
        names = ["chords", "feel", "humanise", "leadsheet", "drums", "part", "hear", "land", "loopbox", "chop", "granulate",
                 "sampler", "reverb", "echo", "degrade", "stack", "pulse", "recipe"]
        group = [g for g in cli.GROUPS if g[0].startswith("Workshop")]
        self.assertEqual(len(group), 1)
        self.assertEqual([n for n, _, _ in group[0][1]], names)
        allnames = [n for _, c in cli.GROUPS for n, _, _ in c]
        self.assertEqual(len(allnames), len(set(allnames)))
        for n, mod, desc in group[0][1]:
            self.assertEqual(mod, f"hypnomix.create.{n}")
            self.assertTrue(desc and len(desc) < 260, n)
        self.assertIn("Workshop: new parts, textures and effects from your own song", cli.usage())

    def test_the_article_names_every_command(self):
        art = (Path(__file__).resolve().parents[1] / "hypnomix" / "app" / "wiki" / "articles" / "30-create.html").read_text(encoding="utf-8")
        for n, _, _ in [g for g in cli.GROUPS if g[0].startswith("Workshop")][0][1]:
            self.assertIn(f"<code>{n}</code>", art)
        self.assertIn("group: Workshop", art)

if __name__ == "__main__":
    unittest.main()
