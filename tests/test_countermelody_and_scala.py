"""TDD tests for clean-room Scala .scl microtuning, countermelody generation, and plugin auto-pick."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from hypnomix.app import daw_countermelody as DCM
from hypnomix.create import countermelody as CM
from hypnomix.create import scala_tuning as ST


class ScalaParsingTests(unittest.TestCase):
    def test_parse_12tet_cents_and_comments(self):
        scl = """! 12tet custom test
        ! another comment line
        12-Tone Equal Test
        12
        ! pitch list below
        100.0 ! minor 2nd
        200.0 major 2nd
        300.0
        400.0
        500.0
        600.0
        700.0 perfect fifth
        800.0
        900.0
        1000.0
        1100.0
        1200.0 ! octave
        """
        scale = ST.parse_scl(scl, name="test_12tet")
        self.assertEqual(scale.name, "test_12tet")
        self.assertEqual(scale.description, "12-Tone Equal Test")
        self.assertEqual(scale.count, 12)
        self.assertAlmostEqual(scale.entries[0].cents, 100.0, places=6)
        self.assertEqual(scale.entries[0].comment, "minor 2nd")
        self.assertEqual(scale.entries[1].comment, "major 2nd")
        self.assertEqual(scale.entries[6].comment, "perfect fifth")
        self.assertAlmostEqual(scale.period_cents, 1200.0, places=6)
        self.assertAlmostEqual(scale.period_ratio, 2.0, places=6)

    def test_parse_just_intonation_ratios_and_bare_integer(self):
        scl = """! 5-limit triad scale
        Simple Just Pentatonic
        5
        9/8 major second
        5/4 major third ! pure 5:4
        3/2 perfect fifth
        5/3 major sixth
        2 octave as bare integer
        """
        scale = ST.parse_scl(scl, name="ji5")
        self.assertEqual(scale.count, 5)
        self.assertTrue(all(e.is_ratio for e in scale.entries))
        self.assertAlmostEqual(scale.entries[1].ratio, 5.0 / 4.0, places=9)
        self.assertAlmostEqual(scale.entries[2].ratio, 3.0 / 2.0, places=9)
        self.assertAlmostEqual(scale.entries[4].ratio, 2.0, places=9)
        self.assertIn("major third", scale.entries[1].comment)
        self.assertIn("pure 5:4", scale.entries[1].comment)

    def test_parse_allows_blank_description_line(self):
        scl = "! comment\n\n2\n700.0\n1200.0\n"
        scale = ST.parse_scl(scl)
        self.assertEqual(scale.description, "")
        self.assertEqual(scale.count, 2)

    def test_builtin_presets_all_valid(self):
        expected = {"12tet", "just_5limit", "pythagorean", "bohlen_pierce", "quarter_tone_24"}
        listed = {p["id"] for p in ST.list_presets()}
        self.assertEqual(listed, expected)

        self.assertEqual(ST.get_preset_scale("12tet").count, 12)
        self.assertEqual(ST.get_preset_scale("12-tet").name, "12tet")
        self.assertEqual(ST.get_preset_scale("just_5limit").count, 12)
        self.assertEqual(ST.get_preset_scale("pythagorean").count, 12)
        self.assertEqual(ST.get_preset_scale("bohlen_pierce").count, 13)
        self.assertAlmostEqual(ST.get_preset_scale("bohlen_pierce").period_ratio, 3.0, places=9)
        self.assertEqual(ST.get_preset_scale("quarter_tone_24").count, 24)
        self.assertAlmostEqual(ST.get_preset_scale("quarter_tone_24").entries[0].cents, 50.0, places=6)

        with self.assertRaises(ValueError):
            ST.get_preset_scale("unknown_scale_xyz")

    def test_parse_scl_file_utf8_and_size_limit(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "just.scl"
            p.write_text(ST.PRESET_SCL_TEXTS["just_5limit"], encoding="utf-8")
            scale = ST.parse_scl_file(p)
            self.assertEqual(scale.name, "just")
            self.assertEqual(scale.count, 12)

            big = Path(td) / "huge.scl"
            big.write_text("!" + ("x" * (ST.MAX_SCL_BYTES + 128)) + "\nDesc\n1\n1200.0\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ST.parse_scl_file(big)

    def test_rejects_malformed_and_unsafe_inputs(self):
        bad_cases = [
            # Oversized
            "!" + ("a" * (ST.MAX_SCL_BYTES + 10)) + "\nDesc\n1\n1200.0\n",
            # Zero count
            "Zero\n0\n",
            # Too many notes (> 128)
            "Huge\n129\n" + "\n".join(f"{i * 10.0}" for i in range(1, 130)),
            # Non-integer count
            "Bad count\ntwelve\n100.0\n",
            # Count mismatch (too few)
            "Mismatch\n3\n100.0\n200.0\n",
            # Count mismatch (too many)
            "Mismatch\n2\n100.0\n200.0\n300.0\n",
            # Zero ratio denominator
            "Div zero\n1\n3/0\n",
            # Zero ratio numerator
            "Zero num\n1\n0/1\n",
            # Negative ratio
            "Neg ratio\n1\n-3/2\n",
            # Negative denominator
            "Neg den\n1\n3/-2\n",
            # Sub-unison or unison ratio
            "Unison\n1\n1/1\n",
            "Below unison\n1\n3/4\n",
            # Zero and negative cents
            "Zero cents\n1\n0.0\n",
            "Neg cents\n1\n-100.0\n",
            # NaN and Inf
            "NaN cents\n1\nNaN\n",
            "Inf cents\n1\ninf\n",
            "Neg inf\n1\n-inf\n",
            # Non-monotonic (decreasing)
            "Non mono\n2\n700.0\n600.0\n",
            # Non-monotonic (duplicate)
            "Dup step\n2\n500.0\n500.0\n",
            # Corrupt line
            "Corrupt\n1\nnot_a_pitch\n",
            # NUL byte
            "Nul\x00\n1\n1200.0\n",
            # Empty
            "",
        ]
        for idx, scl in enumerate(bad_cases):
            with self.subTest(case=idx):
                with self.assertRaises(ValueError):
                    ST.parse_scl(scl)


class ScalaFrequencyAndPitchBendTests(unittest.TestCase):
    def test_just_intonation_exact_ratios(self):
        ji = ST.get_preset_scale("just_5limit")
        c4_hz = ST.midi_note_to_hz(60, ji, root_midi=60, root_hz=261.6255653)
        e4_hz = ST.midi_note_to_hz(64, ji, root_midi=60, root_hz=261.6255653)
        g4_hz = ST.midi_note_to_hz(67, ji, root_midi=60, root_hz=261.6255653)
        c5_hz = ST.midi_note_to_hz(72, ji, root_midi=60, root_hz=261.6255653)
        c3_hz = ST.midi_note_to_hz(48, ji, root_midi=60, root_hz=261.6255653)

        self.assertAlmostEqual(e4_hz / c4_hz, 1.25, delta=1e-6)
        self.assertAlmostEqual(g4_hz / c4_hz, 1.5, delta=1e-6)
        self.assertAlmostEqual(c5_hz / c4_hz, 2.0, delta=1e-6)
        self.assertAlmostEqual(c3_hz / c4_hz, 0.5, delta=1e-6)

    def test_bohlen_pierce_tritave_and_quarter_tone(self):
        bp = ST.get_preset_scale("bohlen_pierce")
        c4 = ST.midi_note_to_hz(60, bp)
        tritave = ST.midi_note_to_hz(73, bp)  # 13 steps = 3/1 tritave
        self.assertAlmostEqual(tritave / c4, 3.0, delta=1e-6)

        qt = ST.get_preset_scale("quarter_tone_24")
        c4_q = ST.midi_note_to_hz(60, qt)
        oct_q = ST.midi_note_to_hz(84, qt)  # 24 steps = 2/1 octave
        self.assertAlmostEqual(oct_q / c4_q, 2.0, delta=1e-6)
        pb_step1 = ST.midi_note_to_pitch_bend(61, qt, bend_range_semitones=2.0, root_midi=60)
        self.assertAlmostEqual(abs(pb_step1["cents_offset"]), 50.0, places=4)

    def test_12tet_pitch_bend_is_exact_center_8192(self):
        tet = ST.get_preset_scale("12tet")
        for note in range(36, 97):
            pb = ST.midi_note_to_pitch_bend(note, tet, bend_range_semitones=2.0, root_midi=60)
            self.assertEqual(pb["nearest_midi"], note)
            self.assertEqual(pb["cents_offset"], 0.0)
            self.assertEqual(pb["bend_14bit"], 8192)
            self.assertGreater(pb["hz"], 0.0)

    def test_just_intonation_pitch_bend_direction(self):
        ji = ST.get_preset_scale("just_5limit")
        # Major 3rd (5/4 = 386.3137c) is ~13.6863c flat of 12-TET 400c.
        pb_e4 = ST.midi_note_to_pitch_bend(64, ji, bend_range_semitones=2.0, root_midi=60)
        self.assertEqual(pb_e4["nearest_midi"], 64)
        self.assertAlmostEqual(pb_e4["cents_offset"], -13.6863, places=3)
        self.assertLess(pb_e4["bend_14bit"], 8192)

        # Perfect 5th (3/2 = 701.9550c) is ~1.9550c sharp of 12-TET 700c.
        pb_g4 = ST.midi_note_to_pitch_bend(67, ji, bend_range_semitones=2.0, root_midi=60)
        self.assertEqual(pb_g4["nearest_midi"], 67)
        self.assertAlmostEqual(pb_g4["cents_offset"], 1.9550, places=3)
        self.assertGreater(pb_g4["bend_14bit"], 8192)

    def test_invalid_midi_or_params_raise_value_error(self):
        tet = ST.get_preset_scale("12tet")
        for bad_note in (-1, 128, True, "60"):
            with self.assertRaises(ValueError):
                ST.midi_note_to_hz(bad_note, tet)  # type: ignore[arg-type]
        for bad_hz in (0.0, -440.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                ST.midi_note_to_hz(60, tet, root_hz=bad_hz)
        for bad_range in (0.0, -2.0, float("nan")):
            with self.assertRaises(ValueError):
                ST.midi_note_to_pitch_bend(60, tet, bend_range_semitones=bad_range)


class CountermelodyGenerationTests(unittest.TestCase):
    def setUp(self):
        # Expressive 4-bar C major melody with sustained notes, rests, and rising/falling contour.
        self.melody = [
            {"pitch": 67, "start_beat": 0.0, "duration_beats": 2.0, "velocity": 96},   # G4 held
            {"pitch": 69, "start_beat": 3.0, "duration_beats": 1.0, "velocity": 92},   # A4 (after 1-beat rest)
            {"pitch": 71, "start_beat": 4.0, "duration_beats": 2.0, "velocity": 98},   # B4 held
            {"pitch": 72, "start_beat": 7.0, "duration_beats": 1.0, "velocity": 100},  # C5 (after 1-beat rest)
            {"pitch": 71, "start_beat": 8.0, "duration_beats": 2.0, "velocity": 94},   # B4 descending
            {"pitch": 69, "start_beat": 10.5, "duration_beats": 1.5, "velocity": 90},  # A4
            {"pitch": 67, "start_beat": 12.0, "duration_beats": 2.5, "velocity": 92},  # G4 held
            {"pitch": 64, "start_beat": 15.0, "duration_beats": 1.0, "velocity": 88},  # E4
        ]
        self.chords = ["C", "G", "Am", "F"]

    def _assert_note_invariants(self, notes: list[dict]):
        self.assertGreater(len(notes), 0)
        for n in notes:
            self.assertIsInstance(n["pitch"], int)
            self.assertGreaterEqual(n["pitch"], 0)
            self.assertLessEqual(n["pitch"], 127)
            self.assertTrue(math.isfinite(n["start_beat"]))
            self.assertGreaterEqual(n["start_beat"], 0.0)
            self.assertTrue(math.isfinite(n["duration_beats"]))
            self.assertGreater(n["duration_beats"], 0.0)
            self.assertIsInstance(n["velocity"], int)
            self.assertGreaterEqual(n["velocity"], 1)
            self.assertLessEqual(n["velocity"], 127)

    def test_all_four_roles_produce_valid_distinct_parts(self):
        outputs = {}
        for role in CM.VALID_ROLES:
            res = CM.generate_countermelody(
                self.melody,
                chords=self.chords,
                key="C",
                scale="Major",
                role=role,
            )
            self.assertEqual(res["role"], role)
            self.assertEqual(res["key"], "C Major")
            self._assert_note_invariants(res["notes"])
            outputs[role] = res

        # Bass counterpoint stays strictly within MIDI 36..55 and anchors chord roots.
        bass_notes = outputs["bass_counterpoint"]["notes"]
        for n in bass_notes:
            self.assertGreaterEqual(n["pitch"], 36)
            self.assertLessEqual(n["pitch"], 55)
        downbeat_pcs = {
            round(n["start_beat"]): n["pitch"] % 12
            for n in bass_notes
            if abs(n["start_beat"] % 4.0) < 1e-4
        }
        self.assertEqual(downbeat_pcs[0], 0)   # C
        self.assertEqual(downbeat_pcs[4], 7)   # G
        self.assertEqual(downbeat_pcs[8], 9)   # A
        self.assertEqual(downbeat_pcs[12], 5)  # F

        # Harmony 3rd tracks melody in diatonic 3rds/6ths.
        harm_notes = outputs["harmony_3rd"]["notes"]
        self.assertEqual(len(harm_notes), len(self.melody))
        for m, h in zip(self.melody, harm_notes):
            iv = abs(m["pitch"] - h["pitch"]) % 12
            self.assertIn(iv, (3, 4, 8, 9), f"Expected 3rd or 6th, got {iv} semitones")

        # Arp pad stays strictly on active chord tones.
        chord_pcs_by_bar = {0: {0, 4, 7}, 1: {7, 11, 2}, 2: {9, 0, 4}, 3: {5, 9, 0}}
        for n in outputs["arp_pad"]["notes"]:
            bar = int(n["start_beat"] // 4.0)
            self.assertIn(n["pitch"] % 12, chord_pcs_by_bar[bar])

    def test_countermelody_contrary_motion_and_complementary_rhythm(self):
        res = CM.generate_countermelody(
            self.melody,
            chords=self.chords,
            key="C",
            scale="Major",
            role="countermelody",
        )
        notes = res["notes"]
        self._assert_note_invariants(notes)

        # Complementary rhythm: most countermelody onsets should answer sustains/rests, not collide on melody attacks.
        self.assertGreaterEqual(res["stats"]["complementary_onset_ratio"], 0.6)

        # Contrary / oblique motion bias over rising/falling melody contour.
        self.assertGreater(res["stats"]["contrary_motion_ratio"] + res["stats"]["oblique_motion_ratio"], 0.5)
        self.assertGreater(res["stats"]["contrary_motion_ratio"], 0.0)

        # Register separation: median of melody is ~69, so countermelody sits cleanly below without unison collisions.
        for n in notes:
            self.assertLessEqual(n["pitch"], 74)
            self.assertGreaterEqual(n["pitch"], 48)

    def test_determinism_identical_runs(self):
        a = CM.generate_countermelody(self.melody, chords=self.chords, key="C", scale="Major", role="countermelody", seed=7)
        b = CM.generate_countermelody(self.melody, chords=self.chords, key="C", scale="Major", role="countermelody", seed=7)
        self.assertEqual(a, b)

    def test_scala_microtuning_metadata_attached(self):
        ji = ST.get_preset_scale("just_5limit")
        res = CM.generate_countermelody(
            self.melody,
            chords=self.chords,
            key="C",
            scale="Major",
            role="countermelody",
            scala_scale=ji,
        )
        self.assertIsNotNone(res["tuning"])
        self.assertEqual(res["tuning"]["name"], "just_5limit")
        for n in res["notes"]:
            self.assertIn("cents_offset", n)
            self.assertIn("hz", n)
            self.assertIn("bend_14bit", n)
            self.assertIn("nearest_midi", n)
            self.assertGreater(n["hz"], 0.0)
            self.assertGreaterEqual(n["bend_14bit"], 0)
            self.assertLessEqual(n["bend_14bit"], 16383)

    def test_empty_malformed_and_huge_input_safety(self):
        # Empty melody returns empty notes cleanly.
        empty_res = CM.generate_countermelody([], key="A minor", role="countermelody")
        self.assertEqual(empty_res["notes"], [])
        self.assertTrue(empty_res["warnings"])

        # Malformed entries and non-finite timings are sanitized/skipped without crashing.
        dirty = [
            None,
            "not a note",
            {"pitch": 64, "start_beat": float("nan"), "duration_beats": 1.0, "velocity": 80},
            {"pitch": 64, "start_beat": 0.0, "duration_beats": float("inf"), "velocity": 80},
            {"pitch": 64, "start_beat": 1.0, "duration_beats": -2.0, "velocity": 80},
            {"pitch": 200, "start_beat": -0.5, "duration_beats": 2.0, "velocity": 999},  # clamped cleanly
            {"pitch": 67, "start_beat": 2.0, "duration_beats": 2.0, "velocity": 90},
        ]
        res = CM.generate_countermelody(dirty, key="C", scale="Major", role="countermelody")  # type: ignore[arg-type]
        self._assert_note_invariants(res["notes"])
        self.assertTrue(any("Skipped" in w for w in res["warnings"]))

        # Exceeding MAX_INPUT_NOTES raises ValueError cleanly.
        huge = [{"pitch": 60, "start_beat": i * 0.25, "duration_beats": 0.25, "velocity": 80} for i in range(CM.MAX_INPUT_NOTES + 1)]
        with self.assertRaises(ValueError):
            CM.generate_countermelody(huge, key="C", scale="Major", role="countermelody")

        # Unknown role raises ValueError.
        with self.assertRaises(ValueError):
            CM.generate_countermelody(self.melody, role="lead_kazoo")


class InstalledPluginAutoPickTests(unittest.TestCase):
    def setUp(self):
        # Realistic engine plugin_list_available fixture using only open-source/native/generic names.
        self.installed = [
            {"name": "ACE Reverb", "pluginId": "p1", "uniqueId": "urn:ace:reverb", "typeLabel": "LV2", "category": "Reverb", "isInstrument": False},
            {"name": "AVL Drumkits", "pluginId": "p2", "uniqueId": "urn:avl:drums", "typeLabel": "LV2", "category": "Instrument", "isInstrument": True},
            {"name": "HypnoBass", "pluginId": "p3", "uniqueId": "urn:hx:bass", "typeLabel": "CLAP", "category": "Instrument", "isInstrument": True},
            {"name": "Surge XT", "pluginId": "p4", "uniqueId": "urn:surge:xt", "typeLabel": "VST3", "category": "Instrument|Synth", "isInstrument": True},
            {"name": "Warm Keys Pluck", "pluginId": "p5", "uniqueId": "urn:test:keys", "typeLabel": "VST3", "category": "Instrument", "isInstrument": True},
            {"name": "Velvet Pad Synth", "pluginId": "p6", "uniqueId": "urn:test:pad", "typeLabel": "AU", "category": "Instrument", "isInstrument": True},
            {"name": "Hypnomix Bass Mono", "pluginId": "p7", "uniqueId": "urn:hx:bassmono", "typeLabel": "LV2", "category": "Utility", "isInstrument": False},
        ]

    def test_picks_role_appropriate_installed_instruments(self):
        cm_pick = DCM.pick_installed_instrument("countermelody", self.installed)
        self.assertTrue(cm_pick["matched_installed"])
        self.assertTrue(cm_pick["plugin"]["installed"])
        self.assertEqual(cm_pick["plugin"]["name"], "Warm Keys Pluck")
        self.assertEqual(cm_pick["role"], "countermelody")
        self.assertTrue(cm_pick["candidates"])

        bass_pick = DCM.pick_installed_instrument("bass_counterpoint", self.installed)
        self.assertTrue(bass_pick["matched_installed"])
        self.assertTrue(bass_pick["plugin"]["installed"])
        self.assertEqual(bass_pick["plugin"]["name"], "HypnoBass")

        pad_pick = DCM.pick_installed_instrument("arp_pad", self.installed)
        self.assertTrue(pad_pick["matched_installed"])
        self.assertTrue(pad_pick["plugin"]["installed"])
        self.assertEqual(pad_pick["plugin"]["name"], "Velvet Pad Synth")

        harm_pick = DCM.pick_installed_instrument("harmony_3rd", self.installed)
        self.assertTrue(harm_pick["matched_installed"])
        self.assertTrue(harm_pick["plugin"]["installed"])
        self.assertEqual(harm_pick["plugin"]["name"], "Warm Keys Pluck")

        # Never picks FX, utilities, or drum kits.
        for pick in (cm_pick, bass_pick, pad_pick, harm_pick):
            cand_names = {c["name"] for c in pick["candidates"]}
            self.assertNotIn("ACE Reverb", cand_names)
            self.assertNotIn("AVL Drumkits", cand_names)
            self.assertNotIn("Hypnomix Bass Mono", cand_names)

    def test_honest_builtin_fallback_when_none_installed(self):
        fx_and_drums_only = [
            {"name": "ACE Reverb", "pluginId": "p1", "typeLabel": "LV2", "isInstrument": False},
            {"name": "AVL Drumkits", "pluginId": "p2", "typeLabel": "LV2", "isInstrument": True},
        ]
        for plugin_list in (None, [], fx_and_drums_only):
            cm_fb = DCM.pick_installed_instrument("countermelody", plugin_list)
            self.assertFalse(cm_fb["matched_installed"])
            self.assertFalse(cm_fb["plugin"]["installed"])
            self.assertEqual(cm_fb["plugin"]["name"], "ACE Fluid Synth")
            self.assertEqual(cm_fb["candidates"], [])

            bass_fb = DCM.pick_installed_instrument("bass_counterpoint", plugin_list)
            self.assertFalse(bass_fb["matched_installed"])
            self.assertFalse(bass_fb["plugin"]["installed"])
            self.assertEqual(bass_fb["plugin"]["name"], "HypnoBass")
            self.assertEqual(bass_fb["candidates"], [])

    def test_unknown_role_rejected(self):
        with self.assertRaises(ValueError):
            DCM.pick_installed_instrument("not_a_role", self.installed)


class DawCountermelodyRouteContractTests(unittest.TestCase):
    def test_handle_generate_success_with_scala_and_installed_plugins(self):
        body = {
            "melody_notes": [
                {"pitch": 67, "start_beat": 0.0, "duration_beats": 2.0, "velocity": 95},
                {"pitch": 69, "start_beat": 3.0, "duration_beats": 1.0, "velocity": 90},
                {"pitch": 72, "start_beat": 4.0, "duration_beats": 3.0, "velocity": 98},
            ],
            "chords": ["C", "G"],
            "key": "C",
            "scale": "Major",
            "role": "countermelody",
            "tuning_preset": "just_5limit",
            "installed_plugins": [
                {"name": "Surge XT", "pluginId": "p-surge", "uniqueId": "urn:surge", "typeLabel": "VST3", "isInstrument": True},
            ],
        }
        status, payload = DCM.handle_generate(body)
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertIn("clip", payload)
        self.assertEqual(payload["clip"]["notes"], payload["notes"])
        self.assertGreater(len(payload["notes"]), 0)
        self.assertTrue(payload["instrument"]["matched_installed"])
        self.assertEqual(payload["instrument"]["plugin"]["name"], "Surge XT")
        self.assertEqual(payload["tuning"]["name"], "just_5limit")
        self.assertIn("cents_offset", payload["notes"][0])
        self.assertIn("hz", payload["notes"][0])

    def test_handle_generate_fallback_and_validation_errors(self):
        status, payload = DCM.handle_generate(
            {
                "notes": [{"pitch": 64, "start_beat": 0.0, "duration_beats": 2.0, "velocity": 90}],
                "role": "bass_counterpoint",
            }
        )
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["instrument"]["matched_installed"])
        self.assertFalse(payload["instrument"]["plugin"]["installed"])
        self.assertEqual(payload["instrument"]["plugin"]["name"], "HypnoBass")

        # Invalid body / missing notes / invalid role / corrupt scl_text.
        for bad_body in (
            "not-a-dict",
            {},
            {"notes": "bad"},
            {"notes": [], "role": "bad_role"},
            {"notes": [], "scl_text": "bad\n1\n3/0\n"},
            {"notes": [{"pitch": 60, "start_beat": 0, "duration_beats": 1}] * (CM.MAX_INPUT_NOTES + 1)},
        ):
            code, err = DCM.handle_generate(bad_body)  # type: ignore[arg-type]
            self.assertEqual(code, 400)
            self.assertFalse(err["ok"])
            self.assertIn("error", err)

    def test_handle_scala_parse_preset_and_custom_scl(self):
        code, res = DCM.handle_scala_parse({"preset": "just_5limit", "low_midi": 60, "high_midi": 72})
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["scale"]["name"], "just_5limit")
        self.assertEqual(len(res["frequency_table"]), 13)
        c4 = res["pitch_bend_map"]["60"]["hz"]
        g4 = res["pitch_bend_map"]["67"]["hz"]
        c5 = res["pitch_bend_map"]["72"]["hz"]
        self.assertAlmostEqual(g4 / c4, 1.5, delta=1e-5)
        self.assertAlmostEqual(c5 / c4, 2.0, delta=1e-5)

        code2, res2 = DCM.handle_scala_parse({"scl_text": ST.PRESET_SCL_TEXTS["12tet"], "low_midi": 60, "high_midi": 64})
        self.assertEqual(code2, 200)
        self.assertTrue(res2["ok"])
        for note_key in ("60", "61", "62", "63", "64"):
            self.assertEqual(res2["pitch_bend_map"][note_key]["bend_14bit"], 8192)

        code3, res3 = DCM.handle_scala_parse({"list_presets": True})
        self.assertEqual(code3, 200)
        self.assertEqual(len(res3["presets"]), 5)

        for bad in ("nope", {}, {"preset": "nope"}, {"scl_text": "Bad\n1\n-100.0\n"}, {"preset": "12tet", "low_midi": 80, "high_midi": 60}):
            c, e = DCM.handle_scala_parse(bad)  # type: ignore[arg-type]
            self.assertEqual(c, 400)
            self.assertFalse(e["ok"])


if __name__ == "__main__":
    unittest.main()
