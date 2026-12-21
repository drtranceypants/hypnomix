"""Remix Mode benchmark (tools/remix_bench.py) and the chord fixes it measured.

* MIDI chord reading: Remix Mode read nothing from MIDI tracks (a missing label helper raised inside a silent
  `except`, so every MIDI song got the genre's stock progression), a chord held over two bars read as a rest in the
  second bar, and a chord change in the middle of a bar was lost.
* Pad colour tones: the pad's added 7th/9th could be a note the song never plays (F# on G in C major, D# and F# on
  E in A minor), and a borrowed chord could take a second out-of-key note (Bb on Ab, Eb on Fm in C major).
* Wobble bass: on a bar with a mid-bar chord change, its long "call" note rang 0.35 beats into the next chord.
* Sections: read from the song's harmony loudness (audio) or a fixed template (MIDI), never from its drums, so
  drops landed off the song's own loud parts.
* Audio chord reading: the key lock snapped every chord and bass note into the song's key, so a borrowed Ab or Bb in
  C major read as Fm and Gm (its bass as A and B), and the F before a key change read as Dm.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:  # run directly, this checkout's hypnomix is the one imported
    sys.path.insert(0, str(ROOT))

from hypnomix.app import daw_remix as DR  # noqa: E402


def _load_bench():
    spec = importlib.util.spec_from_file_location("hx_remix_bench", ROOT / "tools" / "remix_bench.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


RB = _load_bench()


def _song(name):
    return next(s for s in RB.SONGS if s["name"] == name)


def _analyze_midi(name):
    return DR.analyze_song(RB.analyze_request(_song(name), "midi"))


class TestMidiChordReading(unittest.TestCase):
    def test_midi_chords_are_read_not_replaced_by_a_stock_progression(self):
        res = _analyze_midi("borrowed_chords")
        self.assertEqual(res["source"], "midi")
        self.assertTrue(res["detected_from_audio"])
        self.assertEqual(res["chords"][:8], ["C", "Ab", "Bb", "C", "F", "Fm", "C", "G"])

    def test_a_chord_held_over_two_bars_is_read_in_both(self):
        res = _analyze_midi("slow_harmony")
        self.assertEqual(res["chords"][:8], ["Dm", "Dm", "Bb", "Bb", "F", "F", "C", "C"])
        self.assertNotIn("Rest", res["chords"])

    def test_a_chord_change_in_the_middle_of_a_bar_is_kept(self):
        res = _analyze_midi("half_bar_changes")
        labels = [h["label"] for h in res["half_bar_chords"][:8]]
        self.assertEqual(labels, ["Em", "C", "G", "D", "Em", "C", "G", "D"])
        self.assertEqual([h["start_beat"] for h in res["half_bar_chords"][:3]], [0.0, 2.0, 4.0])

    def test_a_passing_note_or_a_stab_never_splits_a_bar(self):
        notes = []
        for b in range(8):
            for p in (48, 60, 64, 67):  # C bass + C triad, whole bar
                notes.append({"pitch": p, "start": b * 4.0, "dur": 4.0, "vel": 90})
            notes.append({"pitch": 65, "start": b * 4.0 + 2.5, "dur": 0.5, "vel": 90})  # passing F
        notes.append({"pitch": 62, "start": 33.0, "dur": 0.25, "vel": 90})  # a short stab past the end
        res = DR.analyze_song({"bpm": 120, "bars": 8, "cap_bars": True, "harmonic_midi_notes": notes})
        self.assertEqual(res["chords"], ["C"] * 8)
        self.assertEqual({h["label"] for h in res["half_bar_chords"]}, {"C"})


class TestPadColourTones(unittest.TestCase):
    C_MAJOR = {0, 2, 4, 5, 7, 9, 11}
    A_MINOR = {9, 11, 0, 2, 4, 5, 7}

    @staticmethod
    def _pcs(pitches):
        return {p % 12 for p in pitches}

    def test_g_in_c_major_gets_a_dominant_seventh_not_f_sharp(self):
        bc = {"root_pc": 7, "quality": "maj", "tones": [7, 11, 2]}
        pcs = self._pcs(DR._open_spread_voicing_from_bar_chord(bc, True, 1, self.C_MAJOR))
        self.assertNotIn(6, pcs)
        self.assertIn(5, pcs)

    def test_e_major_in_a_minor_has_no_d_sharp_or_f_sharp(self):
        bc = {"root_pc": 4, "quality": "maj", "tones": [4, 8, 11]}
        pcs = self._pcs(DR._open_spread_voicing_from_bar_chord(bc, True, 2, self.A_MINOR | {8}))
        self.assertFalse(pcs & {3, 6})
        self.assertIn(2, pcs)  # E7

    def test_a_colour_the_song_plays_nearby_stays(self):
        # Ab (bVI) in C major: its 9th Bb is outside the key but the song's own Bb chord plays it next bar.
        bc = {"root_pc": 8, "quality": "maj", "tones": [8, 0, 3]}
        pcs = self._pcs(DR._open_spread_voicing_from_bar_chord(bc, True, 1, self.C_MAJOR | {10, 2, 5}))
        self.assertIn(10, pcs)

    def test_unchecked_voicing_is_unchanged(self):
        bc = {"root_pc": 7, "quality": "maj", "tones": [7, 11, 2]}
        self.assertEqual(DR._open_spread_voicing_from_bar_chord(bc, True, 1), [55, 62, 71, 78, 81, 83])

    def test_built_pad_follows_the_rule(self):
        res = DR.analyze_song(RB.analyze_request(_song("minor_major_v"), "midi"))
        plan = DR.build_remix(RB.build_request(res["blueprint"]))
        pad = next(t for t in plan["tracks"] if t["role"] == "pad")
        # bar 2 is E major: no D# or F# in the pad there
        bar2 = {n["pitch"] % 12 for n in pad["notes"] if 8.0 <= n["start"] < 12.0}
        self.assertTrue(bar2)
        self.assertFalse(bar2 & {3, 6})

    @staticmethod
    def _pad_pcs(name):
        res = DR.analyze_song(RB.analyze_request(_song(name), "midi"))
        plan = DR.build_remix(RB.build_request(res["blueprint"]))
        pad = next(t for t in plan["tracks"] if t["role"] == "pad")
        return lambda b: {n["pitch"] % 12 for n in pad["notes"] if 4.0 * b <= n["start"] < 4.0 * b + 4.0}

    def test_a_borrowed_chord_adds_no_second_out_of_key_note(self):
        bar = self._pad_pcs("borrowed_chords")
        # bar 1 is Ab (Ab C Eb), bar 5 is Fm (F Ab C): no Bb on the Ab, no Eb on the Fm
        self.assertTrue(bar(1) and bar(5))
        self.assertNotIn(10, bar(1))
        self.assertNotIn(3, bar(5))
        self.assertIn(7, bar(1))  # Abmaj7: its G is in C major

    def test_e7_between_dm_and_am_keeps_its_d(self):
        self.assertIn(2, self._pad_pcs("minor_major_v")(2))


class TestWobbleStopsAtMidBarChange(unittest.TestCase):
    def test_no_wobble_note_rings_into_the_next_half_bar_chord(self):
        res = _analyze_midi("half_bar_changes")
        plan = DR.build_remix(RB.build_request(res["blueprint"]))
        halves = res["blueprint"]["half_bar_chords"]
        wob = next(t for t in plan["tracks"] if t["role"] == "wobble_bass")
        crossing = []
        for n in wob["notes"]:
            st, en = float(n["start"]), float(n["start"]) + float(n["dur"])
            h = int(st // 2.0)
            if h + 1 < len(halves) and en > (h + 1) * 2.0 + 1e-6:
                if (halves[h]["root_pc"], halves[h]["quality"]) != (halves[h + 1]["root_pc"], halves[h + 1]["quality"]):
                    crossing.append((st, en))
        self.assertTrue(wob["notes"])
        self.assertEqual(crossing, [])


class TestSectionsFromDrums(unittest.TestCase):
    @staticmethod
    def _roles(sections):
        return [(s["role"], s["start_bar"], s["end_bar"]) for s in sections]

    def test_the_drop_is_where_the_drums_are_busiest(self):
        res = _analyze_midi("diatonic_pop")
        self.assertEqual(self._roles(res["blueprint"]["sections"]), [
            ("intro", 0, 4), ("verse", 4, 12), ("buildup", 12, 16), ("drop", 16, 24), ("breakdown", 24, 28),
            ("outro", 28, 32)])

    def test_two_drops_are_both_found(self):
        res = _analyze_midi("minor_major_v")
        drops = [(s["start_bar"], s["end_bar"]) for s in res["blueprint"]["sections"] if s["role"] == "drop"]
        self.assertEqual(drops, [(12, 20), (24, 28)])

    def test_bars_before_the_drums_come_in_are_the_intro(self):
        res = _analyze_midi("slow_harmony")  # 8 bars with no drums, then 8 light, 8 full, 8 light
        roles = self._roles(res["blueprint"]["sections"])
        self.assertEqual(roles[0], ("intro", 0, 8))
        self.assertIn(("drop", 16, 24), roles)

    def test_a_song_without_drums_keeps_its_old_section_map(self):
        body = RB.analyze_request(_song("diatonic_pop"), "midi")
        body.pop("drum_midi_notes")
        res = DR.analyze_song(body)
        self.assertEqual(res["blueprint"]["sections"], DR._build_default_sections(32))

    def test_caller_sections_still_win(self):
        body = RB.analyze_request(_song("diatonic_pop"), "midi")
        body["sections"] = [{"role": "drop", "start_bar": 0, "end_bar": 32}]
        res = DR.analyze_song(body)
        self.assertEqual([s["role"] for s in res["blueprint"]["sections"]], ["drop"])


class TestRemixBenchmark(unittest.TestCase):
    """The benchmark's MIDI half (about 2 s): guards the numbers this ratchet reached."""

    @classmethod
    def setUpClass(cls):
        cls.res = RB.run(["midi"])

    def test_every_song_is_scored(self):
        self.assertEqual(len(self.res["songs"]), len(RB.SONGS))

    def test_midi_summary_holds(self):
        s = self.res["summary"]["midi"]
        self.assertEqual(s["chord_acc"], 1.0)
        self.assertLessEqual(s["out_of_key"], 0.01)
        self.assertLessEqual(s["clash"], 0.001)
        self.assertLessEqual(s["chord_lag"], 0.01)
        self.assertLessEqual(s["section_err"], 0.01)
        self.assertGreaterEqual(s["drop_iou"], 0.99)

    def test_metrics_score_a_known_case(self):
        segs = [(0.0, 4.0, 0, (0, 4, 7), "C"), (4.0, 8.0, 7, (7, 11, 2), "G")]
        notes = [{"pitch": 48, "start": 0.0, "dur": 8.0}]  # C held over the G bar
        bad, tot = RB.clash_share(notes, segs)
        self.assertEqual((bad, tot), (4.0, 8.0))
        colour = [{"pitch": 71, "start": 0.0, "dur": 4.0}]  # B: the major 7th of C, a colour tone
        self.assertEqual(RB.clash_share(colour, segs, allow_colors=True), (0.0, 4.0))
        self.assertEqual(RB.clash_share(colour, segs), (4.0, 4.0))
        lag, cnt = RB.chord_lag(notes, segs, roots_only=True)
        self.assertEqual((lag, cnt), (4.0, 1))



class TestBorrowedChordsFromAudio(unittest.TestCase):
    """The audio key lock keeps a chord from outside the key only when the bass plays its root and its notes match
    clearly; a stray bass glitch is still snapped into the key."""

    SR = 22050

    @classmethod
    def _read(cls, song, bass_override=None):
        from hypnomix.app import daw_harmonic as DH

        stems = RB.synth_stems(song, cls.SR)
        bass = stems["Bass"]
        if bass_override is not None:
            bass = bass_override(bass)
        return DH.analyze_harmony_subbar(stems["Keys"] + bass, bass, cls.SR, bpm=song["bpm"])

    @classmethod
    def setUpClass(cls):
        cls.borrowed = cls._read({
            "name": "t_borrowed", "key": [(0, "C", "major")], "bpm": 120.0,
            "chart": [("C", 4), ("Ab", 4), ("Bb", 4), ("C", 4), ("F", 4), ("Fm", 4), ("C", 4), ("G", 4)],
            "sections": [("verse", 8, 0)],
        })

    def test_borrowed_chords_are_read(self):
        self.assertEqual(self.borrowed["root"], "C")
        self.assertEqual([c["label"] for c in self.borrowed["bar_chords"]][:8],
                         ["C", "Ab", "Bb", "C", "F", "Fm", "C", "G"])

    def test_the_bass_keeps_the_borrowed_roots(self):
        pcs = [c.get("bass_pc") for c in self.borrowed["half_bar_chords"]]
        self.assertEqual(pcs[2:6], [8, 8, 10, 10])
        notes = [(round(n["start"]), n["pitch"] % 12) for n in self.borrowed["bass_midi_notes"]]
        self.assertIn((4, 8), notes)
        self.assertIn((8, 10), notes)

    def test_a_stray_bass_note_is_still_snapped_into_the_key(self):
        import numpy as np

        song = {"name": "t_glitch", "key": [(0, "Bb", "minor")], "bpm": 120.0,
                "chart": [("Bbm", 4), ("Gb", 4), ("Bbm", 4), ("Eb" + "m", 4)], "sections": [("verse", 8, 0)]}
        spb = 60.0 / song["bpm"]

        def glitch(bass):
            # bar 2's first half: the bass plays B natural, half a step off the song's Bb
            i0, i1 = int(8 * spb * self.SR), int(10 * spb * self.SR)
            out = bass.copy()
            t = np.arange(i1 - i0) / self.SR
            f = 440.0 * 2.0 ** ((47 - 69) / 12.0)
            out[i0:i1] = (0.30 * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t))).astype(out.dtype)
            return out

        res = self._read(song, glitch)
        scale = {10, 0, 1, 3, 5, 6, 8}
        self.assertNotEqual(res["half_bar_chords"][4]["root_pc"], 11)  # never read as a B chord
        self.assertIn(res["half_bar_chords"][4]["bass_pc"], scale)
        self.assertTrue(all(n["pitch"] % 12 in scale for n in res["bass_midi_notes"]))


if __name__ == "__main__":
    unittest.main()
