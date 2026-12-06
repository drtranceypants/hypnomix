"""feel and humanise: measured on the shared synthetic song, whose true offsets, swing, jitter and velocities are known.

Nothing here judges how anything sounds: every check is arithmetic against what the fixture put in.
"""
import io
import json
import math
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import create_fixtures as F                                    # noqa: E402

from hypnomix import cli                                       # noqa: E402
from hypnomix.create import CreateError, audio, feel, humanise, notes as N, params as P, sheet as S, smf  # noqa: E402

_SONGS = {}


def song(**kw):
    key = json.dumps(kw, sort_keys=True, default=str)
    if key not in _SONGS:
        _SONGS[key] = F.song(**kw)
    return _SONGS[key]


class Tmp(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def run_cmd(self, main, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            main(argv)
        return buf.getvalue()

    def wavs(self, s):
        return s.write_wavs(self.tmp / "wavs")


def truth_slot_offsets(s, role):
    """{slot: mean systematic offset} of the fixture's true hits for a role."""
    d = {}
    for h in s.truth["hits"][role]:
        d.setdefault(h["slot"], []).append(h["sys_offset_ms"])
    return {k: float(np.mean(v)) for k, v in d.items()}


# ================================================================ tables, helpers
class TablesTest(unittest.TestCase):
    def test_parameter_tables_are_sound(self):
        self.assertEqual(P.check_tables(feel.PARAMS, feel.PRESETS), [])
        self.assertEqual(P.check_tables(humanise.PARAMS, humanise.PRESETS), [])

    def test_defaults_are_small_stated_and_a_copy(self):
        d = feel.defaults("snare")
        self.assertFalse(d["measured"])
        self.assertEqual(d["slot_offset_ms"], [0.0] * 12)
        self.assertEqual(d["swing"], 0.5)
        self.assertEqual(d["jitter_ms"], S.DEFAULT_JITTER_MS)
        self.assertIn("stated defaults", d["note"])
        d["slot_offset_ms"][0] = 99.0
        self.assertEqual(feel.defaults("snare")["slot_offset_ms"][0], 0.0)
        self.assertEqual(feel.defaults("no such role")["jitter_ms"], S.DEFAULT_JITTER_MS)

    def test_drum_notes_and_parts_find_their_role(self):
        self.assertEqual([feel.drum_role(p) for p in (36, 38, 42, 46, 49, 45)], ["kick", "snare", "hat", "hat", "other", "other"])
        self.assertEqual(feel.role_of_part(N.Part("Bass sketch", "bass")), "bass")
        self.assertEqual(feel.role_of_part(N.Part("Chords", "pluck")), "keys")
        self.assertEqual(feel.role_of_part(N.Part("Warm pad", "")), "pad")


# ================================================================ measuring audio
class FeelAudioTest(Tmp):
    def test_known_offsets_recovered_within_3_ms_with_the_right_sign(self):
        offs = {"kick": -2.0, "snare": 10.0, "hat": -6.0}
        s = song(bars=16, bpm=100.0, swing=0.58, offsets_ms=offs)
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        roles = res["feel"]["roles"]
        for r, want in offs.items():
            self.assertAlmostEqual(roles[r]["offset_ms"], want, delta=3.0, msg=r)
            self.assertEqual(np.sign(roles[r]["offset_ms"]), np.sign(want), r)
            truth = truth_slot_offsets(s, r)
            for k, v in truth.items():
                if roles[r]["slot_n"][k] >= 3:
                    self.assertAlmostEqual(roles[r]["slot_offset_ms"][k], v, delta=3.0, msg=f"{r} slot {k}")
        self.assertAlmostEqual(res["feel"]["swing"], 0.58, delta=0.015)
        for r in ("kick", "snare", "hat"):
            self.assertAlmostEqual(roles[r]["swing"], 0.58, delta=0.015)

    def test_hits_are_found_and_sorted_by_where_their_energy_is(self):
        s = song(bars=16, bpm=100.0)
        y = s.stems["drums"].mean(axis=1).astype(np.float64)
        found = feel.classify_hits(y, s.sr)
        for role, tol_ms, min_recall in (("kick", 6, 1.0), ("snare", 6, 1.0), ("hat", 6, 0.95)):
            truth = np.array([h["sec"] for h in s.truth["hits"][role]])
            det = np.array([h["t"] for h in found[role]])
            truth = truth[truth > 0.01]
            recall = np.mean([np.min(np.abs(det - t)) <= tol_ms / 1000.0 for t in truth])
            precision = np.mean([np.min(np.abs(truth - t)) <= tol_ms / 1000.0 for t in det])
            self.assertGreaterEqual(recall, min_recall, f"{role} recall")
            self.assertGreaterEqual(precision, 0.97, f"{role} precision")
            self.assertTrue(all(0.0 <= h["conf"] <= 1.0 for h in found[role]))
        self.assertLessEqual(len(found["other"]), 2, "the fixture has no tom or cymbal")
        self.assertGreater(np.mean([h["conf"] for h in found["snare"]]), 0.5)

    def test_a_kick_and_a_hat_on_the_same_beat_are_both_found_and_timed_apart(self):
        s = song(bars=16, bpm=100.0, offsets_ms={"kick": 6.0, "hat": -6.0})
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        self.assertAlmostEqual(res["feel"]["roles"]["kick"]["offset_ms"], 6.0, delta=2.0)
        self.assertAlmostEqual(res["feel"]["roles"]["hat"]["offset_ms"], -6.0, delta=2.0)
        self.assertEqual(res["summary"]["kick"]["found"], 30)

    def test_one_instrument_stems_are_timed_in_their_own_band(self):
        offs = {"kick": 4.0, "snare": -7.0, "hat": 3.0}
        s = song(bars=16, bpm=100.0, offsets_ms=offs)
        w = self.wavs(s)
        res = feel.analyse(s.sheet, stems={"kick": w["kick"], "snare": w["snare"], "hat": w["hat"]})
        for r, want in offs.items():
            self.assertAlmostEqual(res["feel"]["roles"][r]["offset_ms"], want, delta=2.0, msg=r)
        self.assertEqual(res["summary"]["kick"]["found"], 30)
        self.assertEqual(res["summary"]["snare"]["found"], 24)
        self.assertEqual(res["summary"]["hat"]["found"], 176)
        self.assertEqual(res["source"], "stem")

    def test_tempo_ramp_recovered(self):
        s = song(bars=16, bpm=100.0, tempo_ramp=(90.0, 110.0), offsets_ms={"snare": 9.0, "hat": -5.0, "kick": 1.0})
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        r = res["feel"]["roles"]
        self.assertAlmostEqual(r["snare"]["offset_ms"], 9.0, delta=3.0)
        self.assertAlmostEqual(r["hat"]["offset_ms"], -5.0, delta=3.0)
        self.assertAlmostEqual(r["kick"]["offset_ms"], 1.0, delta=3.0)

    def test_swing_and_triplet_feel(self):
        for sw in (0.5, 0.62, 0.667):
            s = song(bars=12, bpm=96.0, swing=sw)
            res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
            self.assertAlmostEqual(res["feel"]["swing"], sw, delta=0.012, msg=f"swing {sw}")
            self.assertAlmostEqual(res["feel"]["roles"]["hat"]["swing"], sw, delta=0.012)
        self.assertIn("triplet feel", feel.swing_words(0.667))
        self.assertIn("straight", feel.swing_words(0.5))

    def test_the_songs_own_looseness_is_recovered(self):
        s = song(bars=16, bpm=100.0, jitter_ms=3.0)
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        self.assertAlmostEqual(res["feel"]["looseness_ms"], 3.0, delta=1.2)
        tight = feel.analyse(song(bars=16, bpm=100.0).sheet, drums=self.wavs(song(bars=16, bpm=100.0))["drums"])
        self.assertLess(tight["feel"]["looseness_ms"], 0.8)

    def test_velocity_habit_follows_the_accent_pattern_and_the_energy(self):
        s = song(bars=16, bpm=100.0)
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        hat = res["feel"]["roles"]["hat"]
        vt = hat["vel_template"]
        self.assertGreater(vt[0], vt[6])                # the beat is accented over the "and"
        self.assertGreater(vt[6], vt[3])                # which is accented over the "e"
        self.assertAlmostEqual(vt[3], vt[9], delta=4.0)
        self.assertGreater(hat["energy_slope"], 0.1)    # louder sections play harder
        self.assertEqual(len(hat["vel_template"]), 12)
        self.assertEqual(len(hat["slot_offset_ms"]), 12)

    def test_the_grid_is_the_sheets_not_fitted_to_the_hits(self):
        s = song(bars=16, bpm=100.0, offsets_ms={"kick": 0.0, "snare": 0.0, "hat": 0.0})
        w = self.wavs(s)
        base = feel.analyse(s.sheet, drums=w["drums"])
        self.assertLess(abs(base["feel"]["roles"]["snare"]["offset_ms"]), 1.5)
        late = json.loads(json.dumps(s.sheet))                      # a sheet whose bar lines were read 20 ms late
        late["time"]["start_sec"] = 0.020
        for b in late["bars"]:
            b["t0"] += 0.020
            b["t1"] += 0.020
        moved = feel.analyse(late, drums=w["drums"])
        # the hits are 20 ms EARLY against that grid: nothing was fitted to hide it
        self.assertAlmostEqual(moved["feel"]["roles"]["snare"]["offset_ms"], -20.0, delta=2.0)
        self.assertIn("20 ms", " ".join(moved["notes"]))              # and it says so
        anchored = feel.analyse(late, drums=w["drums"], anchor="all")
        self.assertAlmostEqual(anchored["feel"]["roles"]["snare"]["offset_ms"], 0.0, delta=2.0)
        kicked = feel.analyse(late, drums=w["drums"], anchor="kick")
        self.assertAlmostEqual(kicked["feel"]["roles"]["kick"]["offset_ms"], 0.0, delta=0.5)

    def test_hits_written_to_the_sheet_match_the_true_ones(self):
        s = song(bars=16, bpm=100.0, swing=0.58, offsets_ms={"kick": -2.0, "snare": 10.0, "hat": -6.0})
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        new = feel.apply_to_sheet(s.sheet, res)
        self.assertEqual(S.validate(new), [])
        for role in ("kick", "snare"):
            mine = [h for h in S.hits(new, role) if h["beat"] > 0.05]       # a hat cut off at the file's first sample is no snare
            truth = [h for h in s.truth["hits"][role] if h["grid_beat"] > 0.05]
            self.assertEqual(len(mine), len(truth))
            for m, t in zip(mine, truth):
                self.assertAlmostEqual(m["beat"], t["grid_beat"], delta=0.01, msg=role)
                self.assertAlmostEqual(m["offset_ms"], t["offset_ms"], delta=2.5)
                self.assertTrue(0 < m["strength"] <= 1 and 0 <= m["conf"] <= 1)
        self.assertGreaterEqual(len(S.hits(new, "hat")), 0.95 * len(s.truth["hits"]["hat"]))
        # what the sheet had for other roles (bass, pad, voice) is kept
        for r in ("bass", "pad", "voice"):
            self.assertEqual(new["feel"]["roles"][r], s.sheet["feel"]["roles"][r])
        self.assertTrue(new["feel"]["roles"]["snare"]["n"] > 0)
        self.assertTrue(S.feel_role(new, "snare")[1])
        self.assertEqual(new["feel"]["source_quality"], "measured")

    def test_a_sheet_keeps_what_it_had_when_nothing_new_was_measured(self):
        s = song(bars=16, bpm=100.0)
        res = {"feel": {"roles": {}, "source_quality": "default", "swing": 0.5}, "hits": {"kick": [], "snare": [], "hat": [], "other": []}}
        new = feel.apply_to_sheet(s.sheet, res)
        self.assertEqual(new["feel"]["roles"], s.sheet["feel"]["roles"])
        self.assertEqual(new["feel"]["source_quality"], "measured")
        self.assertEqual(new["hits"], s.sheet["hits"])
        self.assertIsNot(new, s.sheet)

    def test_a_mix_is_rougher_and_keeps_only_what_it_can_trust(self):
        s = song(seconds=20, bpm=100.0, offsets_ms={"kick": 0.0, "snare": 9.0, "hat": -4.0})
        res = feel.analyse(s.sheet, mix=self.wavs(s)["mix"])
        self.assertEqual(res["source"], "mix")
        self.assertIn("full mix", " ".join(res["notes"]))
        self.assertNotEqual(res["feel"]["source_quality"], "measured")
        r = res["feel"]["roles"]
        self.assertIn("snare", r)
        self.assertAlmostEqual(r["snare"]["offset_ms"], 9.0, delta=3.0)
        for role, fr in r.items():                                   # whatever is kept passes the trust rule
            self.assertLessEqual(fr["jitter_ms"], feel.MIX_TRUST["scatter_ms"])
            self.assertGreaterEqual(fr["conf"], feel.MIX_TRUST["conf"])

    def test_thirty_seconds_takes_well_under_five_seconds(self):
        s = song(seconds=30, bpm=100.0)
        path = self.wavs(s)["drums"]
        t = time.time()
        feel.analyse(s.sheet, drums=path)
        dt = time.time() - t
        print(f"\n[feel] 30 s of drums measured in {dt:.2f} s", file=sys.stderr)
        self.assertLess(dt, 5.0)

    def test_slots_follow_the_bars_grid_kind(self):
        ks, pos = feel._slots_for("16", 0.5)
        self.assertEqual(list(ks), [0, 3, 6, 9])
        ks, pos = feel._slots_for("8t", 0.5)
        self.assertEqual(list(ks), [0, 4, 8])
        np.testing.assert_allclose(pos, [0.0, 1 / 3.0, 2 / 3.0])
        ks, _ = feel._slots_for("16t", 0.5)
        self.assertEqual(list(ks), [0, 2, 4, 6, 8, 10])
        ks, pos = feel._slots_for("8t", 0.667)                       # a swung grid already holds the triplet
        self.assertEqual(list(ks), [0, 3, 6, 9])

    def test_triplet_bars_are_measured_on_triplet_slots(self):
        s = song(bars=8, bpm=90.0)
        sheet = json.loads(json.dumps(s.sheet))
        for b in sheet["bars"]:
            b["grid"] = "16t"
        tm = S.timemap(sheet)
        beats, vel = [], []
        for bar in range(8):                                         # six hits a beat on triplet-sixteenth slots, one of them 7 ms late
            for beat in range(4):
                for k, late in ((0, 0.0), (2, 0.0), (4, 7.0), (6, 0.0), (8, 0.0), (10, 0.0)):
                    gb = bar * 4 + beat + k / 12.0
                    beats.append(gb + float(tm.ms_to_beats(late, gb)))
                    vel.append(80)
        roles = {"hat": {"beat": np.array(beats), "vel": np.array(vel, float), "conf": np.ones(len(beats))}}
        res = feel.measure(roles, feel._Grid.from_sheet(sheet))
        h = res["feel"]["roles"]["hat"]
        self.assertAlmostEqual(h["slot_offset_ms"][4], 7.0, delta=0.5)
        self.assertAlmostEqual(h["slot_offset_ms"][0], 0.0, delta=0.5)
        self.assertEqual([k for k in range(12) if h["slot_n"][k] > 0], [0, 2, 4, 6, 8, 10])
        self.assertAlmostEqual(h["swing"], 0.5, delta=0.02)          # on triplet slots, not swung

    def test_triplet_feel_is_found_as_a_swing_of_two_thirds(self):
        s = song(bars=8, bpm=90.0)
        tm = S.timemap(s.sheet)
        beats = []
        for bar in range(8):                                         # an 8th-note triplet feel: hits at 0, 1/3, 2/3 of each beat, the second 6 ms late
            for beat in range(4):
                for pos, late in ((0.0, 0.0), (1 / 3.0, 6.0), (2 / 3.0, 0.0)):
                    gb = bar * 4 + beat + pos
                    beats.append(gb + float(tm.ms_to_beats(late, gb)))
        roles = {"hat": {"beat": np.array(beats), "vel": np.full(len(beats), 80.0), "conf": np.ones(len(beats))}}
        h = feel.measure(roles, feel._Grid.from_sheet(s.sheet))["feel"]["roles"]["hat"]
        self.assertAlmostEqual(h["swing"], 2 / 3.0, delta=0.01)
        self.assertAlmostEqual(h["slot_offset_ms"][3], 6.0, delta=0.5)   # the swung second sixteenth slot is that triplet
        self.assertAlmostEqual(h["slot_offset_ms"][6], 0.0, delta=0.5)

    def test_slots_with_no_hits_are_filled_so_a_lookup_never_pulls_to_zero(self):
        s = song(bars=16, bpm=100.0, offsets_ms={"hat": -6.0})
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        h = res["feel"]["roles"]["hat"]
        for k in range(12):
            self.assertAlmostEqual(h["slot_offset_ms"][k], -6.0, delta=2.0, msg=f"slot {k}")

    def test_the_report_says_it_in_plain_words(self):
        s = song(bars=16, bpm=100.0, swing=0.54, offsets_ms={"snare": 9.0, "hat": -6.0, "kick": 0.0})
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        text = "\n".join(feel.report_lines(res, "drums.wav"))
        self.assertRegex(text, r"the snare sits (8|9) ms behind")
        self.assertRegex(text, r"the hats push (5|6) ms")
        self.assertIn("swing 54 percent", text)
        self.assertIn("white scatter", text)


# ================================================================ measuring notes
class FeelMidiTest(Tmp):
    def test_midi_notes_are_measured_exactly(self):
        s = song(bars=16, bpm=100.0, swing=0.6, offsets_ms={"kick": 0.0, "snare": 8.0, "hat": -4.0, "bass": 2.0})
        f = smf.write_smf(self.tmp / "play.mid", [s.parts["Kick"], s.parts["Snare"], s.parts["Hat"], s.parts["Bass"]], s.timemap)
        res = feel.analyse(s.sheet, midi=f)
        r = res["feel"]["roles"]
        self.assertAlmostEqual(r["snare"]["offset_ms"], 8.0, delta=1.0)
        self.assertAlmostEqual(r["hat"]["offset_ms"], -4.0, delta=1.0)
        self.assertAlmostEqual(r["bass"]["offset_ms"], 2.0, delta=1.0)
        self.assertAlmostEqual(r["kick"]["offset_ms"], 0.0, delta=1.0)
        self.assertAlmostEqual(res["feel"]["swing"], 0.6, delta=0.01)
        self.assertEqual(res["summary"]["snare"]["found"], 24)
        self.assertEqual(res["feel"]["roles"]["kick"]["conf"], 1.0)
        self.assertEqual(res["source"], "midi")

    def test_midi_without_a_sheet_uses_its_own_tempo(self):
        s = song(bars=16, bpm=100.0, offsets_ms={"snare": 8.0, "hat": -4.0})
        f = smf.write_smf(self.tmp / "play.mid", [s.parts["Kick"], s.parts["Snare"], s.parts["Hat"]], s.timemap)
        res = feel.analyse(None, midi=f)
        self.assertAlmostEqual(res["feel"]["roles"]["snare"]["offset_ms"], 8.0, delta=1.0)
        self.assertAlmostEqual(res["feel"]["roles"]["hat"]["offset_ms"], -4.0, delta=1.0)

    def test_velocity_is_the_real_velocity(self):
        s = song(bars=16, bpm=100.0)
        f = smf.write_smf(self.tmp / "play.mid", [s.parts["Kick"], s.parts["Snare"], s.parts["Hat"]], s.timemap)
        res = feel.analyse(s.sheet, midi=f)
        truth = s.sheet["feel"]["roles"]["hat"]["vel_template"]
        mine = res["feel"]["roles"]["hat"]["vel_template"]
        for k in (0, 3, 6, 9):
            self.assertAlmostEqual(mine[k], truth[k], delta=1.0)

    def test_a_chord_counts_once(self):
        p = N.Part("Chords", "keys", [N.Note(0.0, 1.0, 60, 80), N.Note(0.0, 1.0, 64, 90), N.Note(0.0, 1.0, 67, 70)])
        r = feel.midi_roles([p])
        self.assertEqual(len(r["keys"]["beat"]), 1)
        self.assertEqual(r["keys"]["vel"][0], 90.0)


# ================================================================ the command
class FeelCommandTest(Tmp):
    def setUp(self):
        super().setUp()
        self.s = song(bars=12, bpm=100.0, swing=0.55, offsets_ms={"snare": 8.0, "hat": -4.0, "kick": 0.0})
        self.w = self.wavs(self.s)
        self.sheet_path = self.tmp / "sheet.json"
        S.save(self.sheet_path, self.s.sheet)

    def argv(self, *extra):
        return ["--sheet", str(self.sheet_path), "--drums", str(self.w["drums"])] + list(extra)

    def test_report_first_writes_nothing(self):
        before = sorted(p.name for p in self.tmp.iterdir())
        text = self.run_cmd(feel.main, self.argv())
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), before)
        self.assertIn("Report only: nothing was written", text)
        self.assertRegex(text, r"the snare sits (7|8) ms behind")
        self.assertIn("feel.json", text)

    def test_out_writes_new_files_with_provenance_and_a_sound_sheet(self):
        text = self.run_cmd(feel.main, self.argv("--out", str(self.tmp / "o")))
        folder = self.tmp / "o" / "feel-1"
        for name in ("feel.json", "sheet.json", "feel.txt", "manifest.json", "feel.json.prov.json", "sheet.json.prov.json"):
            self.assertTrue((folder / name).is_file(), name)
        sheet = S.load(folder / "sheet.json")
        self.assertTrue(S.feel_role(sheet, "snare")[1])
        self.assertAlmostEqual(S.feel_offset_ms(S.feel_role(sheet, "snare")[0], 1.0), 8.0, delta=2.0)
        doc = json.loads((folder / "feel.json").read_text(encoding="utf-8"))
        self.assertIn("kick", doc["hits"])
        self.assertIn("roles", doc["feel"])
        prov = json.loads((folder / "feel.json.prov.json").read_text(encoding="utf-8"))
        self.assertIn("no AI model", prov["made_by"])
        # the original sheet file is untouched, and a second run makes a second folder
        self.assertEqual(json.loads(self.sheet_path.read_text(encoding="utf-8"))["feel"]["source_quality"], "measured")
        self.run_cmd(feel.main, self.argv("--out", str(self.tmp / "o")))
        self.assertTrue((self.tmp / "o" / "feel-2" / "feel.json").is_file())
        self.assertEqual((folder / "feel.json").read_bytes(), (self.tmp / "o" / "feel-2" / "feel.json").read_bytes())

    def test_the_audio_and_the_input_sheet_are_never_changed(self):
        wav_bytes = Path(self.w["drums"]).read_bytes()
        sheet_bytes = self.sheet_path.read_bytes()
        self.run_cmd(feel.main, self.argv("--out", str(self.tmp / "o")))
        self.assertEqual(Path(self.w["drums"]).read_bytes(), wav_bytes)
        self.assertEqual(self.sheet_path.read_bytes(), sheet_bytes)

    def test_json_output(self):
        text = self.run_cmd(feel.main, self.argv("--json"))
        doc = json.loads(text)
        self.assertEqual(doc["command"], "hypnomix feel")
        self.assertTrue(doc["report_only"])
        self.assertIn("snare", doc["feel"]["roles"])

    def test_it_is_a_registered_command(self):
        names = [n for _, cmds in cli.GROUPS for n, mod, _ in cmds]
        self.assertIn("feel", names)
        self.assertIn("humanise", names)

    def test_audio_without_a_sheet_is_refused_in_one_sentence(self):
        with self.assertRaises(CreateError) as cm:
            feel.main(["--drums", str(self.w["drums"])])
        self.assertIn("--sheet", str(cm.exception))
        self.assertIn("never fits a grid", str(cm.exception))

    def test_nothing_to_measure_and_bad_input(self):
        with self.assertRaises(CreateError):
            feel.main(["--sheet", str(self.sheet_path)])                       # the sheet names no file
        silent = self.tmp / "silent.wav"
        audio.save(silent, np.zeros((44100 * 2, 2), np.float32), 44100)
        with self.assertRaises(CreateError) as cm:
            feel.main(["--sheet", str(self.sheet_path), "--drums", str(silent)])
        self.assertIn("silent", str(cm.exception))
        with self.assertRaises(CreateError):
            feel.main(["--sheet", str(self.sheet_path), "--drums", str(self.tmp / "missing.wav")])
        with self.assertRaises(CreateError):
            feel.main(self.argv("--stem", "kick"))
        with self.assertRaises(CreateError) as cm:
            feel.main(self.argv("--lock", "1-2"))
        self.assertIn("--lock", str(cm.exception))

    def test_out_of_range_options_are_clipped_and_reported(self):
        text = self.run_cmd(feel.main, self.argv("--sensitivity", "3"))
        self.assertIn("sensitivity 3 is above 1", text)

    def test_a_sheet_that_names_its_drum_file_needs_no_option(self):
        sheet = json.loads(self.sheet_path.read_text(encoding="utf-8"))
        sheet["source"]["stems"] = {"drums": "drums.wav"}
        (self.tmp / "sheet2.json").write_text(json.dumps(sheet), encoding="utf-8")
        # the sheet and the wav live in different folders: the path is found next to the sheet
        (self.tmp / "drums.wav").write_bytes(Path(self.w["drums"]).read_bytes())
        text = self.run_cmd(feel.main, ["--sheet", str(self.tmp / "sheet2.json")])
        self.assertRegex(text, r"the snare sits (7|8) ms behind")

    def test_same_seed_same_bytes_and_no_randomness(self):
        a = feel.analyse(self.s.sheet, drums=self.w["drums"])
        b = feel.analyse(self.s.sheet, drums=self.w["drums"])
        self.assertEqual(json.dumps(a["feel"], sort_keys=True), json.dumps(b["feel"], sort_keys=True))


# ================================================================ humanise
class HumaniseTest(Tmp):
    def measured(self, offs=None, **kw):
        return song(bars=16, bpm=100.0, offsets_ms=offs or {"kick": -2.0, "snare": 8.0, "hat": -4.0, "bass": 2.0}, **kw)

    def delta_ms(self, s, before, after):
        a = sorted(before.notes, key=lambda n: (n.start_beat, n.pitch))
        return np.array([(float(s.timemap.sec(y.start_beat)) - float(s.timemap.sec(x.start_beat))) * 1000.0 for x, y in zip(a, after.notes)])

    def test_amount_zero_moves_nothing_and_changes_no_velocity(self):
        s = self.measured(jitter_ms=3.0)
        for name in ("Kick", "Snare", "Hat", "Bass", "Pad", "Vocal"):
            part = s.grid_parts[name]
            new, log = humanise.apply(part, s.sheet, {"feel": 0}, 7)
            self.assertEqual([(n.start_beat, n.vel, n.pitch) for n in new.notes],
                             [(n.start_beat, n.vel, n.pitch) for n in sorted(part.notes, key=lambda n: (n.start_beat, n.pitch))], name)
            self.assertTrue(all(c["ms"] == 0 for c in log["changes"]))
        # every individual amount at zero is the same
        new, _ = humanise.apply(s.grid_parts["Hat"], s.sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)
        self.assertEqual(len(new.notes), len(s.grid_parts["Hat"].notes))

    def test_notes_carry_the_measured_mean_offset_per_role(self):
        s = self.measured()
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        sheet = feel.apply_to_sheet(s.sheet, res)                                   # the MEASURED feel, not the fixture's own
        for name, want in (("Kick", -2.0), ("Snare", 8.0), ("Hat", -4.0)):
            part = s.grid_parts[name]
            new, _ = humanise.apply(part, sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)
            d = self.delta_ms(s, part, new)
            d = d[1:] if name == "Hat" else d                                        # the first hat cannot go before beat 1
            self.assertAlmostEqual(float(np.mean(d)), want, delta=1.5, msg=name)
        new, _ = humanise.apply(s.grid_parts["Snare"], sheet, {"feel": 0.5, "swing": 0, "jitter": 0, "velocity": 0}, 1)
        self.assertAlmostEqual(float(np.mean(self.delta_ms(s, s.grid_parts["Snare"], new))), 4.0, delta=1.0)

    def test_same_seed_same_notes_and_other_seeds_and_takes_differ(self):
        s = self.measured(jitter_ms=3.0)
        part = s.grid_parts["Hat"]
        a, _ = humanise.apply(part, s.sheet, {"feel": 1.0}, 5)
        b, _ = humanise.apply(part, s.sheet, {"feel": 1.0}, 5)
        c, _ = humanise.apply(part, s.sheet, {"feel": 1.0}, 6)
        d, _ = humanise.apply(part, s.sheet, {"feel": 1.0, "take": 2}, 5)
        self.assertEqual(a.notes, b.notes)
        self.assertNotEqual(a.notes, c.notes)
        self.assertNotEqual(a.notes, d.notes)
        self.assertEqual(N.notes_hash(a), N.notes_hash(b))

    def test_one_bars_jitter_does_not_depend_on_the_other_bars(self):
        s = self.measured(jitter_ms=3.0)
        part = s.grid_parts["Hat"]
        full, log = humanise.apply(part, s.sheet, {"feel": 1.0}, 3)
        grid = S.grid(s.sheet)
        only = N.Part("Hat", "drums", [n for n in part.notes if grid.locate(n.start_beat)[0] == 9], {"drum": True})
        alone, log2 = humanise.apply(only, s.sheet, {"feel": 1.0}, 3)
        a = [c["jitter_ms"] for c in log["changes"] if c["bar"] == 9]
        b = [c["jitter_ms"] for c in log2["changes"]]
        self.assertEqual(a, b)

    def test_jitter_is_white_and_never_larger_than_the_songs_own(self):
        s = self.measured(jitter_ms=3.0)
        part = s.grid_parts["Hat"]
        _, log = humanise.apply(part, s.sheet, {"feel": 1.0, "swing": 0, "jitter": 1.0, "velocity": 0}, 11)
        j = np.array([c["jitter_ms"] for c in log["changes"]])
        self.assertLessEqual(float(np.std(j)), 3.0 + 0.4)                              # sd no larger than the song's own
        self.assertGreater(float(np.std(j)), 1.5)
        self.assertLessEqual(float(np.abs(j).max()), 9.0 + 1e-9)                       # cut at 3 sd
        ac = float(np.corrcoef(j[:-1], j[1:])[0, 1])
        self.assertLess(abs(ac), 0.2, "white jitter has no memory from one note to the next")
        half, log = humanise.apply(part, s.sheet, {"feel": 1.0, "swing": 0, "jitter": 0.5, "velocity": 0}, 11)
        self.assertLess(float(np.std([c["jitter_ms"] for c in log["changes"]])), float(np.std(j)))
        # an instrument that is very loose in the song is still capped at 8 ms of scatter
        loose = {"roles": {"hat": {"slot_offset_ms": [0.0] * 12, "swing": 0.5, "jitter_ms": 25.0, "vel_template": None,
                                   "vel_spread": 8.0, "n": 100}}}
        _, log = humanise.apply(part, loose, {"feel": 1.0, "swing": 0, "jitter": 1.0, "velocity": 0,
                                              "timemap": s.timemap, "grid": S.grid(s.sheet)}, 2)
        self.assertLessEqual(float(np.std([c["jitter_ms"] for c in log["changes"]])), humanise.SD_CAP_MS + 0.6)

    def test_nothing_is_quantised(self):
        s = self.measured(jitter_ms=3.0)
        part = s.parts["Hat"]                                                          # a part that was PLAYED, off the grid
        same, _ = humanise.apply(part, s.sheet, {"feel": 0}, 1)
        self.assertEqual([n.start_beat for n in same.notes], [n.start_beat for n in sorted(part.notes, key=lambda n: (n.start_beat, n.pitch))])
        moved, _ = humanise.apply(part, s.sheet, {"feel": 0.7}, 1)
        on_grid = [abs(n.start_beat * 12 - round(n.start_beat * 12)) < 1e-6 for n in moved.notes]
        self.assertLess(sum(on_grid), len(on_grid) * 0.2, "humanised notes are not snapped to the 12-slot grid")

    def test_swing_pulls_the_offbeat_onto_the_songs_swing(self):
        s = self.measured(offs={"hat": 0.0, "kick": 0.0, "snare": 0.0, "bass": 0.0}, swing=0.6)
        straight = N.Part("Hat", "drums", [N.Note(b + 0.5, 0.1, 42, 90) for b in range(0, 16)] + [N.Note(b, 0.1, 42, 90) for b in range(0, 16)], {"drum": True})
        new, _ = humanise.apply(straight, s.sheet, {"feel": 1.0, "swing": 1.0, "jitter": 0, "velocity": 0}, 1)
        offbeats = [n.start_beat - math.floor(n.start_beat) for n in new.notes if n.start_beat % 1 > 0.1]
        np.testing.assert_allclose(offbeats, [0.6] * 16, atol=1e-6)
        ones = [n.start_beat for n in new.notes if abs(n.start_beat % 1) < 1e-9]
        self.assertEqual(len(ones), 16)                                                  # the beat itself does not move
        half, _ = humanise.apply(straight, s.sheet, {"feel": 0.5, "swing": 1.0, "jitter": 0, "velocity": 0}, 1)
        self.assertAlmostEqual(max(n.start_beat % 1 for n in half.notes), 0.55, places=6)

    def test_velocity_follows_the_template_scaled_by_the_sections_energy(self):
        s = self.measured()
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        sheet = feel.apply_to_sheet(s.sheet, res)
        flat = N.Part("Hat", "drums", [N.Note(float(b), 0.1, 42, 64) for b in range(0, 64)], {"drum": True})
        new, log = humanise.apply(flat, sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 1.0}, 4)
        quiet = [n.vel for n in new.notes if S.energy_at(sheet, int(n.start_beat // 4) + 1) <= 0.35]
        loud = [n.vel for n in new.notes if S.energy_at(sheet, int(n.start_beat // 4) + 1) >= 0.8]
        self.assertGreater(np.mean(loud), np.mean(quiet) + 3)                            # the chorus plays harder than the intro
        self.assertTrue(all(1 <= n.vel <= 127 for n in new.notes))
        tmpl = sheet["feel"]["roles"]["hat"]["vel_template"][0]
        self.assertAlmostEqual(float(np.mean(new.notes and [n.vel for n in new.notes])), tmpl, delta=25)
        keep, _ = humanise.apply(flat, sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 4)
        self.assertEqual({n.vel for n in keep.notes}, {64})

    def test_nothing_measured_uses_the_stated_defaults_and_says_so(self):
        part = N.Part("Chords", "keys", [N.Note(float(b), 1.0, 60, 80) for b in range(16)])
        new, log = humanise.apply(part, None, {"feel": 1.0, "bpm": 100.0}, 1)
        text = "\n".join(log["lines"])
        self.assertIn("no measured feel", text)
        self.assertIn("stated defaults", text)
        self.assertEqual(log["role_feel"], {"keys": "default"})
        self.assertTrue(all(c["habit_ms"] == 0 and c["swing_ms"] == 0 for c in log["changes"]))   # every offset 0, straight
        self.assertLessEqual(max(abs(c["jitter_ms"]) for c in log["changes"]), 3 * S.DEFAULT_JITTER_MS)
        self.assertLessEqual(float(np.std([c["vel_to"] - c["vel_from"] for c in log["changes"]])), 8.0)

    def test_a_pitched_part_uses_its_own_roles_feel_and_role_overrides(self):
        s = self.measured()
        sheet = feel.apply_to_sheet(s.sheet, feel.analyse(s.sheet, drums=self.wavs(s)["drums"]))
        bass, log = humanise.apply(s.grid_parts["Bass"], s.sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)
        self.assertEqual(set(log["role_feel"]), {"bass"})
        self.assertAlmostEqual(float(np.mean(self.delta_ms(s, s.grid_parts["Bass"], bass))), 2.0, delta=0.5)
        forced, log = humanise.apply(s.grid_parts["Bass"], sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0, "role": "snare"}, 1)
        self.assertEqual(set(log["role_feel"]), {"snare"})
        self.assertAlmostEqual(float(np.mean(self.delta_ms(s, s.grid_parts["Bass"], forced))), 8.0, delta=1.5)

    def test_a_drum_part_is_split_by_the_drum_note(self):
        s = self.measured()
        drums = N.merge([s.grid_parts["Kick"], s.grid_parts["Snare"], s.grid_parts["Hat"]], "Drums", "drums")
        drums.meta["drum"] = True
        new, log = humanise.apply(drums, s.sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)
        by = {}
        for c in log["changes"]:
            by.setdefault(c["role"], []).append(c["ms"])
        self.assertEqual(set(by), {"kick", "snare", "hat"})
        self.assertAlmostEqual(float(np.mean(by["snare"])), 8.0, delta=0.1)
        self.assertAlmostEqual(float(np.mean(by["kick"])), -2.0, delta=0.5)
        self.assertEqual(log["summary"]["snare"]["notes"], 24)

    def test_the_part_given_is_not_changed_and_lengths_are_kept(self):
        s = self.measured(jitter_ms=3.0)
        part = s.grid_parts["Bass"]
        copy_ = [(n.start_beat, n.length_beat, n.vel) for n in part.notes]
        new, _ = humanise.apply(part, s.sheet, {"feel": 1.2}, 1)
        self.assertEqual([(n.start_beat, n.length_beat, n.vel) for n in part.notes], copy_)
        self.assertIn("humanised", new.meta)
        self.assertEqual(len(new.notes), len(part.notes))

    def test_a_note_cannot_go_before_the_start_and_overlaps_are_cut(self):
        s = self.measured()
        early = N.Part("Hat", "drums", [N.Note(0.0, 0.1, 42, 90)], {"drum": True})
        new, log = humanise.apply(early, s.sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)
        self.assertEqual(new.notes[0].start_beat, 0.0)
        self.assertTrue(log["changes"][0]["clamped"])
        self.assertIn("could not move earlier", "\n".join(log["lines"]))
        legato = N.Part("Bass", "bass", [N.Note(0.0, 1.0, 40, 90), N.Note(1.0, 1.0, 40, 90), N.Note(2.0, 1.0, 40, 90)])
        new, _ = humanise.apply(legato, s.sheet, {"feel": 1.0, "swing": 0, "jitter": 1.0, "velocity": 0}, 2)
        for a, b in zip(new.notes[:-1], new.notes[1:]):
            self.assertLessEqual(a.end, b.start_beat + 1e-9)

    def test_profile_from_a_feel_json_and_from_a_sheet_agree(self):
        s = self.measured()
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        doc = feel.to_json(res)
        a, _ = humanise.apply(s.grid_parts["Snare"], feel.apply_to_sheet(s.sheet, res), {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)
        b, _ = humanise.apply(s.grid_parts["Snare"], doc, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0, "timemap": s.timemap,
                                                            "grid": S.grid(s.sheet)}, 1)
        np.testing.assert_allclose([n.start_beat for n in a.notes], [n.start_beat for n in b.notes], atol=1e-9)
        with self.assertRaises(CreateError):
            humanise.profile_of({"hello": 1})

    def test_round_trip_what_feel_measures_humanise_gives_back(self):
        """Measure the fixture's drums, give the measured feel to straight MIDI, measure that MIDI: the habits come back."""
        s = self.measured(swing=0.58)
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        sheet = feel.apply_to_sheet(s.sheet, res)
        parts = [humanise.apply(s.grid_parts[n], sheet, {"feel": 1.0, "swing": 0, "jitter": 0, "velocity": 0}, 1)[0]
                 for n in ("Kick", "Snare", "Hat")]
        f = smf.write_smf(self.tmp / "h.mid", parts, s.timemap)
        again = feel.analyse(sheet, midi=f)
        for r in ("kick", "snare", "hat"):
            self.assertAlmostEqual(again["feel"]["roles"][r]["offset_ms"], res["feel"]["roles"][r]["offset_ms"], delta=1.5, msg=r)
        self.assertAlmostEqual(again["feel"]["swing"], 0.58, delta=0.015)


class HumaniseCommandTest(Tmp):
    def setUp(self):
        super().setUp()
        self.s = song(bars=8, bpm=100.0, jitter_ms=3.0, offsets_ms={"snare": 8.0, "hat": -4.0, "kick": 0.0, "bass": 2.0})
        self.sheet_path = self.tmp / "sheet.json"
        S.save(self.sheet_path, self.s.sheet)
        self.mid = smf.write_smf(self.tmp / "in.mid", [self.s.grid_parts["Kick"], self.s.grid_parts["Snare"], self.s.grid_parts["Hat"],
                                                      self.s.grid_parts["Bass"]], self.s.timemap)

    def test_report_first_writes_nothing(self):
        before = sorted(p.name for p in self.tmp.iterdir())
        text = self.run_cmd(humanise.main, [str(self.mid), "--sheet", str(self.sheet_path)])
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), before)
        self.assertIn("Report only", text)
        self.assertIn("snare: 8 notes moved", text)
        self.assertIn("largest moves", text)

    def test_out_writes_takes_a_change_log_and_provenance(self):
        before = self.mid.read_bytes()
        self.run_cmd(humanise.main, [str(self.mid), "--sheet", str(self.sheet_path), "--out", str(self.tmp / "o"), "--takes", "2", "--feel", "1"])
        folder = self.tmp / "o" / "humanise-1"
        for n in ("take-1.mid", "take-2.mid", "take-1-changes.txt", "take-2-changes.txt", "manifest.json", "take-1.mid.prov.json"):
            self.assertTrue((folder / n).is_file(), n)
        self.assertEqual(self.mid.read_bytes(), before)                                  # the input is never touched
        self.assertNotEqual((folder / "take-1.mid").read_bytes(), (folder / "take-2.mid").read_bytes())
        parts, _, _ = smf.read_smf(folder / "take-1.mid")
        orig, _, _ = smf.read_smf(self.mid)
        self.assertEqual(sum(len(p.notes) for p in parts), sum(len(p.notes) for p in orig))
        log = (folder / "take-1-changes.txt").read_text(encoding="utf-8")
        self.assertIn("moved ms", log)
        self.assertIn("snare", log)
        prov = json.loads((folder / "take-1.mid.prov.json").read_text(encoding="utf-8"))
        self.assertEqual(prov["seed"], 1)
        self.assertIn("no AI model", prov["made_by"])

    def test_same_seed_same_bytes_in_two_folders(self):
        for n in ("a", "b"):
            self.run_cmd(humanise.main, [str(self.mid), "--sheet", str(self.sheet_path), "--out", str(self.tmp / n), "--seed", "9"])
        self.assertEqual((self.tmp / "a" / "humanise-1" / "take-1.mid").read_bytes(), (self.tmp / "b" / "humanise-1" / "take-1.mid").read_bytes())
        self.run_cmd(humanise.main, [str(self.mid), "--sheet", str(self.sheet_path), "--out", str(self.tmp / "c"), "--seed", "10"])
        self.assertNotEqual((self.tmp / "a" / "humanise-1" / "take-1.mid").read_bytes(), (self.tmp / "c" / "humanise-1" / "take-1.mid").read_bytes())

    def test_the_written_file_holds_what_the_log_says(self):
        self.run_cmd(humanise.main, [str(self.mid), "--sheet", str(self.sheet_path), "--out", str(self.tmp / "o"), "--feel", "1",
                                     "--jitter", "0", "--swing", "0", "--velocity", "0"])
        parts, tm, _ = smf.read_smf(self.tmp / "o" / "humanise-1" / "take-1.mid")
        orig, _, _ = smf.read_smf(self.mid)
        snare_new = [p for p in parts if "snare" in p.name.lower()][0]
        snare_old = [p for p in orig if "snare" in p.name.lower()][0]
        d = [(float(self.s.timemap.sec(a.start_beat)) - float(self.s.timemap.sec(b.start_beat))) * 1000.0
             for a, b in zip(sorted(snare_new.notes, key=lambda n: n.start_beat), sorted(snare_old.notes, key=lambda n: n.start_beat))]
        self.assertAlmostEqual(float(np.mean(d)), 8.0, delta=1.0)

    def test_lock_keeps_bars_from_the_previous_take(self):
        argv = [str(self.mid), "--sheet", str(self.sheet_path), "--out", str(self.tmp / "o")]
        self.run_cmd(humanise.main, argv + ["--seed", "1"])
        self.run_cmd(humanise.main, argv + ["--seed", "2", "--lock", "2-3"])
        first, _, _ = smf.read_smf(self.tmp / "o" / "humanise-1" / "take-1.mid")
        second, _, _ = smf.read_smf(self.tmp / "o" / "humanise-2" / "take-1.mid")
        grid = S.grid(self.s.sheet)
        hat1 = [p for p in first if "hat" in p.name.lower()][0]
        hat2 = [p for p in second if "hat" in p.name.lower()][0]
        keep = lambda p, bars: [(round(n.start_beat, 4), n.pitch) for n in p.notes if N.bar_of(n, grid) in bars]      # the one bar rule
        self.assertEqual(keep(hat1, (2, 3)), keep(hat2, (2, 3)))
        self.assertNotEqual(keep(hat1, (5, 6)), keep(hat2, (5, 6)))
        with self.assertRaises(CreateError):                                              # no earlier run to keep bars from
            humanise.main([str(self.mid), "--sheet", str(self.sheet_path), "--out", str(self.tmp / "nowhere"), "--lock", "1"])
        with self.assertRaises(CreateError):
            humanise.main([str(self.mid), "--sheet", str(self.sheet_path), "--lock", "99", "--out", str(self.tmp / "o")])

    def test_profile_option_and_defaults_message(self):
        res = feel.analyse(self.s.sheet, drums=self.s.write_wavs(self.tmp / "w")["drums"])
        prof = self.tmp / "feel.json"
        prof.write_text(json.dumps(feel.to_json(res)), encoding="utf-8")
        text = self.run_cmd(humanise.main, [str(self.mid), "--profile", str(prof), "--feel", "1"])
        self.assertIn("feel from the feel profile", text)
        text = self.run_cmd(humanise.main, [str(self.mid)])
        self.assertIn("stated defaults", text)

    def test_amounts_are_clipped_and_reported(self):
        text = self.run_cmd(humanise.main, [str(self.mid), "--sheet", str(self.sheet_path), "--feel", "2"])
        self.assertIn("feel 2 is above 1.5", text)
        self.assertIn("feel 1.5", text)

    def test_bad_input_is_one_sentence(self):
        with self.assertRaises(CreateError):
            humanise.main([str(self.tmp / "missing.mid")])
        bad = self.tmp / "bad.mid"
        bad.write_bytes(b"not midi")
        with self.assertRaises(CreateError):
            humanise.main([str(bad)])
        with self.assertRaises(CreateError):
            humanise.main([str(self.mid), "--profile", str(self.tmp / "nope.json")])

    def test_speed_32_bars(self):
        s = song(bars=32, bpm=120.0, jitter_ms=3.0)
        f = smf.write_smf(self.tmp / "big.mid", [s.grid_parts[n] for n in ("Kick", "Snare", "Hat", "Bass", "Pad")], s.timemap)
        parts, _, _ = smf.read_smf(f)
        t = time.time()
        for p in parts:
            humanise.apply(p, s.sheet, {"feel": 1.0}, 1)
        dt = time.time() - t
        print(f"\n[humanise] 32 bars ({sum(len(p.notes) for p in parts)} notes) humanised in {dt:.3f} s", file=sys.stderr)
        self.assertLess(dt, 3.0)


# ================================================================ repairs: a room, a delay, pitched stems, a mix
def with_room(y, sr, wet, tau, seed=3, length=0.4, color="white"):
    """The drums with a decaying noise tail added (a stand-in for a little room): a noise impulse response with an exponential
    decay of time constant `tau` seconds, scaled so the tail's own peak is `wet` of the dry peak."""
    from scipy import signal as sps
    g = np.random.default_rng(seed)
    n = int(length * sr)
    x = g.standard_normal(n)
    if color == "pink":
        x = sps.lfilter([1.0], [1.0, -0.95], x)
    ir = x * np.exp(-np.arange(n) / sr / tau)
    wetsig = sps.fftconvolve(y, ir / np.abs(ir).max())[:len(y)]
    wetsig *= wet * np.abs(y).max() / np.abs(wetsig).max()
    out = y + wetsig
    return out / np.abs(out).max() * 0.5


class RoomTailTest(Tmp):
    """The checker's finding: a little room reverb on the drum bounce made false kicks and snares, an outvoted swing and no warning."""

    def setUp(self):
        super().setUp()
        self.s = song(bars=32, bpm=100.0, swing=0.58, offsets_ms={"kick": -3.0, "snare": 9.0, "hat": -5.0}, jitter_ms=2.0)
        self.y = self.s.stems["drums"].mean(axis=1).astype(np.float64)
        self.truth = {r: len(self.s.truth["hits"][r]) for r in ("kick", "snare", "hat")}

    def measure(self, y):
        import soundfile as sf
        p = self.tmp / "room.wav"
        sf.write(str(p), y, self.s.sr, subtype="PCM_24")
        return feel.analyse(self.s.sheet, drums=p)

    def test_a_small_room_does_not_change_the_hit_counts_or_the_swing(self):
        for tau, wet, color in ((0.06, 0.10, "white"), (0.09, 0.10, "white"), (0.10, 0.10, "pink")):
            res = self.measure(with_room(self.y, self.s.sr, wet, tau, color=color))
            found = {r: res["summary"][r]["found"] for r in ("kick", "snare", "hat")}
            msg = f"{color} tau {tau} wet {wet}: {found}"
            self.assertEqual(found["kick"], self.truth["kick"], msg)
            self.assertEqual(found["snare"], self.truth["snare"], msg)
            self.assertGreaterEqual(found["hat"], 0.9 * self.truth["hat"], msg)
            self.assertLessEqual(found["hat"], self.truth["hat"], msg)
            self.assertAlmostEqual(res["feel"]["swing"], 0.58, delta=0.012, msg=msg)
            self.assertAlmostEqual(res["feel"]["roles"]["kick"]["offset_ms"], -3.0, delta=2.0, msg=msg)
            self.assertAlmostEqual(res["feel"]["roles"]["snare"]["offset_ms"], 9.0, delta=2.0, msg=msg)

    def test_extra_hits_from_a_room_do_not_outvote_the_hats_on_swing(self):
        """A long, loud tail (tau 0.2 s, 10 percent) still gives kick hits that are not the kick: the song's swing must come from
        the roles whose hits sit together, the kick must not keep a swing of its own that the hats contradict, and the report says so."""
        res = self.measure(with_room(self.y, self.s.sr, 0.10, 0.20))
        self.assertAlmostEqual(res["feel"]["swing"], 0.58, delta=0.012)
        for r, fr in res["feel"]["roles"].items():
            self.assertAlmostEqual(fr["swing"], 0.58, delta=0.02, msg=r)
        self.assertAlmostEqual(res["feel"]["roles"]["kick"]["offset_ms"], -3.0, delta=2.5)
        text = " ".join(res["notes"])
        self.assertTrue("disagrees" in text or "between the slots" in text, text)

    def test_a_heavy_room_that_doubles_the_kick_is_flagged_not_silent(self):
        res = self.measure(with_room(self.y, self.s.sr, 0.25, 0.09))
        self.assertGreater(res["summary"]["kick"]["found"], 1.5 * self.truth["kick"])            # the echoes are counted as hits ...
        text = " ".join(res["notes"])
        self.assertIn("room's tail", text)                                                       # ... and the report says what that looks like
        self.assertTrue("soft" in text or "spread over many slots" in text, text)
        self.assertAlmostEqual(res["feel"]["swing"], 0.58, delta=0.012)
        self.assertAlmostEqual(res["feel"]["roles"]["kick"]["offset_ms"], -3.0, delta=3.0)       # loud hits decide the habit

    def test_a_role_that_is_mostly_background_is_not_used_and_cannot_outvote(self):
        """measure() on hits where the kick has a few true hits and many at random places: it does not set the song's swing."""
        G = feel._Grid.from_sheet(self.s.sheet)
        sw = 0.58

        def beats(slots, bars=32):
            return np.array([b * 4 + beat + S.swung(k / 12.0, sw) for b in range(bars) for beat in range(4) for k in slots])
        hat = beats((0, 3, 6, 9))
        g = np.random.default_rng(5)
        kick = np.sort(np.concatenate([beats((0,))[::4], g.uniform(0, 128, 150)]))
        roles = {"hat": {"beat": hat, "vel": np.full(len(hat), 90.0), "conf": np.ones(len(hat))},
                 "kick": {"beat": kick, "vel": np.full(len(kick), 100.0), "conf": np.ones(len(kick))}}
        res = feel.measure(roles, G, source="drums")
        self.assertAlmostEqual(res["feel"]["swing"], 0.58, delta=0.01)
        self.assertNotIn("kick", res["feel"]["roles"])                                           # 150 of 182 hits are background
        self.assertTrue(res["summary"]["kick"].get("untrusted"))
        self.assertEqual(res["hits"]["kick"], [])                                                # and none of it goes into the sheet
        self.assertIn("kick is not used", " ".join(res["notes"]))

    def test_swing_is_weighted_by_the_hits_that_agree(self):
        G = feel._Grid.from_sheet(self.s.sheet)

        def beats(slots, sw, bars=32):
            return np.array([b * 4 + beat + S.swung(k / 12.0, sw) for b in range(bars) for beat in range(4) for k in slots])
        hat, snare, kick = beats((0, 3, 6, 9), 0.60), beats((0, 6), 0.50), beats((0, 6), 0.50)
        roles = {r: {"beat": b, "vel": np.full(len(b), 90.0), "conf": np.ones(len(b))} for r, b in (("hat", hat), ("snare", snare), ("kick", kick))}
        res = feel.measure(roles, G, source="drums")
        # two roles with 128 off-beat hits each say 50 percent, the hats with 128 say 60: the median is the weighted one, and the
        # disagreement is reported in words instead of passing as one number
        self.assertIn("do not agree on swing", " ".join(res["notes"]))
        self.assertAlmostEqual(res["feel"]["swing"], 0.50, delta=0.01)


class RecordingDelayTest(Tmp):
    def setUp(self):
        super().setUp()
        self.s = song(bars=16, bpm=100.0, swing=0.58, offsets_ms={"kick": -3.0, "snare": 9.0, "hat": -5.0}, jitter_ms=2.0)
        y = self.s.stems["drums"].mean(axis=1)
        self.late = self.tmp / "late.wav"
        import soundfile as sf
        sh = int(0.040 * self.s.sr)                                                         # the bounce starts 40 ms late
        sf.write(str(self.late), np.concatenate([np.zeros(sh), y])[:len(y)], self.s.sr, subtype="PCM_24")
        self.sheet_path = self.tmp / "sheet.json"
        S.save(self.sheet_path, self.s.sheet)

    def test_a_whole_kit_delay_is_taken_out_by_default_and_kept_on_request(self):
        auto = feel.analyse(self.s.sheet, drums=self.late, anchor="auto")
        r = auto["feel"]["roles"]
        self.assertAlmostEqual(auto["feel"]["recording_delay_removed_ms"], 37.0, delta=3.0)
        for role, want in (("kick", -3.0), ("snare", 9.0), ("hat", -5.0)):                   # how the players sit against each other
            self.assertAlmostEqual(r[role]["offset_ms"] - r["hat"]["offset_ms"], want - (-5.0), delta=2.0, msg=role)
        self.assertLess(max(abs(v["offset_ms"]) for v in r.values()), 16.0)
        self.assertIn("recording delay", " ".join(feel.report_lines(auto)))
        self.assertIn("taken out", " ".join(auto["notes"]))
        kept = feel.analyse(self.s.sheet, drums=self.late, anchor="grid")
        self.assertAlmostEqual(kept["feel"]["roles"]["hat"]["offset_ms"], 35.0, delta=3.0)  # asked for the grid exactly: kept, and said
        self.assertIn("delay", " ".join(kept["notes"]))
        self.assertNotIn("recording_delay_removed_ms", kept["feel"])

    def test_the_written_sheet_does_not_carry_the_delay(self):
        self.run_cmd(feel.main, ["--sheet", str(self.sheet_path), "--drums", str(self.late), "--out", str(self.tmp / "o")])
        sheet = S.load(self.tmp / "o" / "feel-1" / "sheet.json")
        for role in ("kick", "snare", "hat"):
            self.assertLess(abs(S.feel_role(sheet, role)[0]["offset_ms"]), 16.0, role)
        self.assertAlmostEqual(sheet["feel"]["recording_delay_removed_ms"], 37.0, delta=3.0)
        hits = S.hits(sheet, "snare")
        self.assertLess(abs(float(np.median([h["offset_ms"] for h in hits]))), 16.0)

    def test_takes_other_than_one_are_refused_for_feel(self):
        with self.assertRaises(CreateError) as cm:
            feel.main(["--sheet", str(self.sheet_path), "--drums", str(self.late), "--takes", "4"])
        self.assertIn("--takes", str(cm.exception))
        self.assertIn("one measurement", str(cm.exception))


class PitchedStemTest(Tmp):
    def test_a_bass_stem_is_timed_at_the_start_of_its_rise_and_named_in_the_report(self):
        for want in (6.0, -5.0):
            s = song(bars=32, bpm=100.0, swing=0.58, offsets_ms={"bass": want})
            res = feel.analyse(s.sheet, stems={"bass": self.wavs(s)["bass"]})
            got = res["feel"]["roles"]["bass"]["offset_ms"]
            self.assertAlmostEqual(got, want, delta=4.0, msg=f"bass {want}")
            self.assertEqual(np.sign(got), np.sign(want))
            self.assertGreaterEqual(res["summary"]["bass"]["found"], 60)                      # of 112 notes: those that rise from a dip
            self.assertLessEqual(res["summary"]["bass"]["found"], 112)
        text = "\n".join(feel.report_lines(res, "bass.wav"))
        self.assertIn("Hits found in bass.wav: bass", text)
        self.assertRegex(text, r"In words: the bass (sits|pushes)")
        self.assertNotIn("no instrument had enough hits", text)
        self.assertIn("floor", " ".join(res["notes"]))                                         # joined notes are not seen: said so

    def test_a_slow_attack_is_not_read_at_half_height(self):
        sr = 44100
        t = np.arange(int(sr * 6.0)) / sr
        y = np.zeros(len(t))
        starts = [0.5 + 0.9 * i for i in range(6)]
        for st in starts:                                                                    # 80 Hz notes with a 30 ms linear attack
            i0, n = int(st * sr), int(0.6 * sr)
            env = np.minimum(1.0, np.arange(n) / (0.030 * sr)) * np.exp(-np.arange(n) / sr * 2.0)
            y[i0:i0 + n] += 0.5 * env * np.sin(2 * np.pi * 80.0 * np.arange(n) / sr)
        hits = feel.stem_hits(y, sr, "bass")
        det = np.array([h["t"] for h in hits])
        self.assertEqual(len(det), 6)
        err = det - np.array(starts)
        self.assertLess(float(np.max(np.abs(err))) * 1000.0, 9.0)           # half height would read about 15 ms late
        self.assertLess(float(np.max(err)) * 1000.0, 9.0)

    def test_pitched_roles_from_midi_are_named_in_the_report_too(self):
        s = song(bars=16, bpm=100.0, offsets_ms={"kick": 0.0, "snare": 8.0, "hat": -4.0, "bass": 6.0})
        f = smf.write_smf(self.tmp / "play.mid", [s.parts["Kick"], s.parts["Snare"], s.parts["Hat"], s.parts["Bass"]], s.timemap)
        text = "\n".join(feel.report_lines(feel.analyse(s.sheet, midi=f), "play.mid"))
        self.assertRegex(text, r"Hits found in play.mid: kick \d+, snare \d+, hat \d+, bass \d+")
        self.assertRegex(text, r"the bass sits [56] ms behind")


class MixHitListTest(Tmp):
    def test_hits_where_the_snare_never_plays_are_left_out_of_a_mixs_hit_list(self):
        import soundfile as sf
        s = song(bars=32, bpm=100.0, swing=0.58, offsets_ms={"kick": -3.0, "snare": 9.0, "hat": -5.0}, jitter_ms=2.0)
        p = self.tmp / "mix.wav"
        sf.write(str(p), s.mix.mean(axis=1), s.sr, subtype="PCM_24")
        res = feel.analyse(s.sheet, mix=p)
        snare = res["hits"]["snare"]
        on_beat = [h for h in snare if int(math.floor(h["beat"] % 4 + 0.15)) in (0, 2)]          # on beats 1 and 3: the snare plays 2 and 4
        self.assertEqual(len(on_beat), 0)
        self.assertGreaterEqual(len(snare), 50)
        self.assertLessEqual(len(snare), 60)
        self.assertTrue(all(h.get("from_mix") for lst in res["hits"].values() for h in lst))
        self.assertIn("does not play", " ".join(res["notes"]))
        # a list read from a mix does not replace the sheet's hit list read from a stem
        new = feel.apply_to_sheet(s.sheet, res)
        self.assertEqual(new["hits"]["snare"], s.sheet["hits"]["snare"])


class HumaniseRepairTest(Tmp):
    """The checker's findings about humanise: velocities overwritten, chords smeared, no warning past the sheet, help that overstated."""

    def measured_sheet(self):
        s = song(bars=16, bpm=100.0, offsets_ms={"kick": -2.0, "snare": 8.0, "hat": -4.0, "bass": 2.0})
        return s, feel.apply_to_sheet(s.sheet, feel.analyse(s.sheet, drums=self.wavs(s)["drums"]))

    @staticmethod
    def snare_with_ghosts(bars=8):
        notes = []
        for b in range(bars):
            notes += [N.Note(b * 4 + 1.0, 0.2, 38, 110), N.Note(b * 4 + 3.0, 0.2, 38, 112),
                      N.Note(b * 4 + 1.5, 0.2, 38, 30), N.Note(b * 4 + 3.25, 0.2, 38, 28)]
        return N.Part("Snare", "drums", notes, {"drum": True})

    def test_the_parts_own_accents_and_ghost_notes_survive_every_amount(self):
        s, sheet = self.measured_sheet()
        self.assertEqual(sheet["feel"]["roles"]["snare"]["slot_n"][1:], [0] * 11)         # only the beat slot was ever measured
        part = self.snare_with_ghosts()
        for amount in (0.7, 1.0, 1.5):
            new, log = humanise.apply(part, sheet, {"feel": amount, "swing": 0, "jitter": 0}, 3)
            ghost = [c["vel_to"] for c in log["changes"] if c["vel_from"] < 40]
            accent = [c["vel_to"] for c in log["changes"] if c["vel_from"] > 100]
            self.assertLess(max(ghost), 0.6 * min(accent), f"feel {amount}: a ghost note stays under the backbeats")
            self.assertLess(abs(np.mean(accent) - 111.0), 0.25 * 111.0, f"feel {amount}: the backbeats keep their level")
            self.assertLess(abs(np.mean(ghost) - 29.0), 0.45 * 29.0, f"feel {amount}: the ghosts keep theirs")

    def test_a_slot_that_was_never_measured_keeps_the_notes_own_velocity(self):
        prof = {"roles": {"snare": {"slot_offset_ms": [0.0] * 12, "swing": 0.5, "jitter_ms": 0.0, "n": 40,
                                    "vel_template": [100.0] + [80.0] * 11, "vel_mean": 80.0, "vel_spread": 0.0, "slot_n": [40] + [0] * 11}}}
        part = N.Part("Snare", "drums", [N.Note(1.0, 0.2, 38, 64), N.Note(1.5, 0.2, 38, 64), N.Note(3.25, 0.2, 38, 90)], {"drum": True})
        full, _ = humanise.apply(part, prof, {"feel": 1.0, "swing": 0, "jitter": 0, "bpm": 100.0}, 1)
        by = {round(n.start_beat, 2): n.vel for n in full.notes}
        self.assertEqual(by[1.0], 80)                    # measured slot: 64 times the measured accent over the role's average (1.25)
        self.assertEqual(by[1.5], 64)                    # never measured: the note's own velocity
        self.assertEqual(by[3.25], 90)
        half, _ = humanise.apply(part, prof, {"feel": 0.5, "swing": 0, "jitter": 0, "bpm": 100.0}, 1)
        self.assertEqual({round(n.start_beat, 2): n.vel for n in half.notes}[1.0], 72)
        self.assertEqual(humanise.vel_ratio(prof["roles"]["snare"], 1.0), (1.25, True))
        self.assertEqual(humanise.vel_ratio(prof["roles"]["snare"], 1.5), (1.0, False))

    def test_a_template_read_from_loudness_is_not_a_midi_velocity(self):
        s, sheet = self.measured_sheet()
        res = feel.analyse(s.sheet, drums=self.wavs(s)["drums"])
        doc = feel.to_json(res)
        self.assertEqual(doc["feel"]["roles"]["kick"]["velocity_from"], "loudness")
        kick = N.Part("Kick", "drums", [N.Note(float(b), 0.2, 36, 100) for b in range(0, 60, 2)], {"drum": True})
        new, log = humanise.apply(kick, doc, {"feel": 1.0, "swing": 0, "jitter": 0, "bpm": 100.0}, 1)
        dv = np.array([c["vel_to"] - c["vel_from"] for c in log["changes"]])
        self.assertLess(abs(float(dv.mean())), 6.0)                                      # it was 14.6 down, and 37 at worst
        self.assertLess(float(np.abs(dv).max()), 25.0)

    def test_the_notes_of_a_chord_move_together(self):
        pad_feel = {"roles": {"pad": {"slot_offset_ms": [0.0] * 12, "swing": 0.5, "jitter_ms": 8.0, "vel_template": None,
                                      "vel_spread": 8.0, "n": 50}}}
        pad = N.Part("Pad", "pad", [N.Note(b * 4.0, 3.5, m, 80) for b in range(30) for m in (48, 52, 55)])
        new, log = humanise.apply(pad, pad_feel, {"feel": 1, "jitter": 1, "velocity": 0, "bpm": 100.0}, 1)
        spreads, firsts = [], []
        for b in range(30):
            st = [n.start_beat for n in new.notes if abs(n.start_beat - b * 4.0) < 0.5]
            self.assertEqual(len(st), 3)
            spreads.append(max(st) - min(st))
            firsts.append(min(st) - b * 4.0)
        self.assertEqual(max(spreads), 0.0)                                              # was a strum of 13 ms on average
        self.assertGreater(float(np.std(firsts)) * 600.0, 2.0)                           # and the chords still differ from one another
        self.assertLessEqual(float(np.std(firsts)) * 600.0, 8.0 + 1.5)
        self.assertIn("together", humanise.__doc__)

    def test_notes_past_the_end_of_the_sheet_are_reported(self):
        s, sheet = self.measured_sheet()
        part = N.Part("Hat", "drums", [N.Note(b + 0.5, 0.1, 42, 90) for b in range(0, 80)], {"drum": True})      # 20 bars against 16
        new, log = humanise.apply(part, sheet, {"feel": 1.0}, 1)
        self.assertEqual(log["past_sheet"]["sheet_bars"], 16)
        self.assertEqual(log["past_sheet"]["notes"], 16)
        self.assertEqual((log["past_sheet"]["first_bar"], log["past_sheet"]["last_bar"]), (17, 20))
        self.assertIn("past the end of the sheet", "\n".join(log["lines"]))
        inside = N.Part("Hat", "drums", [N.Note(b + 0.5, 0.1, 42, 90) for b in range(0, 60)], {"drum": True})
        self.assertEqual(humanise.apply(inside, sheet, {"feel": 1.0}, 1)[1]["past_sheet"]["notes"], 0)

    def test_the_help_says_where_jitter_and_velocity_stop(self):
        jitters = []
        for amount in (1.0, 1.5):
            s, sheet = self.measured_sheet()
            part = N.Part("Hat", "drums", [N.Note(float(b), 0.1, 42, 90) for b in range(0, 64)], {"drum": True})
            _, log = humanise.apply(part, sheet, {"feel": amount, "swing": 0, "jitter": 1.0}, 4)
            jitters.append([c["jitter_ms"] for c in log["changes"]])
        self.assertEqual(jitters[0], jitters[1])                                         # the code: jitter stops growing at feel 1
        self.assertIn("stop growing at 1", humanise.PARAMS["feel"].help)
        self.assertIn("stop growing at 1", humanise.__doc__)

    def test_verbose_prints_every_notes_move_in_the_report(self):
        s = song(bars=8, bpm=100.0, jitter_ms=3.0)
        sheet_path = self.tmp / "sheet.json"
        S.save(sheet_path, s.sheet)
        mid = smf.write_smf(self.tmp / "in.mid", [s.grid_parts["Snare"]], s.timemap)
        quiet = self.run_cmd(humanise.main, [str(mid), "--sheet", str(sheet_path)])
        loud = self.run_cmd(humanise.main, [str(mid), "--sheet", str(sheet_path), "--verbose"])
        n = len(s.grid_parts["Snare"].notes)
        self.assertNotIn("moved ms", quiet)
        self.assertIn("moved ms", loud)
        rows = [l for l in loud.splitlines() if " -> " in l]
        self.assertEqual(len(rows), n)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["in.mid", "sheet.json"])      # still report-first: nothing written


if __name__ == "__main__":
    unittest.main()
