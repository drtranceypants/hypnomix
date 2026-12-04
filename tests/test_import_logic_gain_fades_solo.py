"""import_logic: a .logicx placement carries its region's own gain (a signed byte of dB @0x34) and its two fades
(u16 milliseconds, fade-out @0x48 and fade-in @0x4c), and a mixer strip carries solo (bit 0 of @0x58) as well as
mute (bit 0 of @0x5a). Both flag bytes are read bit by bit: soloing one track in Logic writes 0x02 into @0x5a on
every other strip -- "muted because another track is soloed" -- so a whole-byte test would import the rest of the
mix muted. The offsets come from A/B pairs of real packages; the fixture notes beside them hold the measurements."""
import os
import tempfile
import unittest
from pathlib import Path

from tests import _isolate  # noqa: F401  (the test home)
from tests.test_import_project import SR, auco, aufl, aurg, envi, make_logic, place, plugin, rec, tempo_ev
from hypnomix.project import ardour, import_project


class RegionTest(unittest.TestCase):
    """What a placement's own gain and fades do to the written session."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def session(self, places, **kw):
        b = make_logic(self.tmp / "in", places=places, **kw)
        f, rep, _ = import_project.convert(b, self.tmp / "out", log=lambda *a: None)
        return ardour.read(f), rep.read_text(encoding="utf-8")

    def gain_of(self, p, track="Bass"):
        """A region's gain, where the session keeps it: scale-amplitude, which reads back on the take."""
        return p.track(track).clips[0].takes[0].gain

    def test_a_regions_gain_is_carried_as_the_decibels_it_holds(self):
        # +6 dB in Logic's region inspector is the byte 6: the session takes a linear gain.
        p, _ = self.session(place(2880, 1, 0, 1, gain=6))
        self.assertAlmostEqual(self.gain_of(p), 10 ** (6 / 20), places=4)

    def test_a_negative_gain_byte_reads_as_a_cut_not_as_a_huge_boost(self):
        # The byte is signed: 250 is -6 dB, not +250. A real project's gains sit in 0..9 and 243..255.
        p, _ = self.session(place(2880, 1, 0, 1, gain=-6))
        self.assertAlmostEqual(self.gain_of(p), 10 ** (-6 / 20), places=4)
        self.assertLess(self.gain_of(p), 1.0)

    def test_the_two_fades_are_carried_in_seconds(self):
        p, _ = self.session(place(2880, 1, 0, 1, fade_in=500, fade_out=1000))
        c = p.track("Bass").clips[0]
        self.assertAlmostEqual(c.fade_in, 0.5, places=3)
        self.assertAlmostEqual(c.fade_out, 1.0, places=3)

    def test_a_fade_longer_than_the_region_is_cut_to_it_rather_than_silencing_it(self):
        # A real project held a 34 s fade-in; the region it was on is far shorter.
        p, _ = self.session(place(2880, 1, 0, 1, fade_in=34463))
        c = p.track("Bass").clips[0]
        self.assertGreater(c.fade_in, 0.0)
        self.assertLessEqual(c.fade_in, c.length + 1e-6)

    def test_a_loop_fades_in_on_its_first_pass_and_out_on_its_last_only(self):
        # Unrolled passes must not fade in and out all through the loop: the fades belong to the whole region.
        p, _ = self.session(place(0, 2, 4, 0, loop=8 * 960, fade_in=200, fade_out=300))
        clips = sorted(p.track("Pad").clips, key=lambda c: c.start)
        self.assertGreater(len(clips), 1)                      # it really did unroll
        self.assertAlmostEqual(clips[0].fade_in, 0.2, places=3)
        self.assertEqual([c.fade_in for c in clips[1:]], [0.0] * (len(clips) - 1))
        self.assertAlmostEqual(clips[-1].fade_out, 0.3, places=3)
        self.assertEqual([c.fade_out for c in clips[:-1]], [0.0] * (len(clips) - 1))

    def test_a_placement_with_no_gain_or_fades_is_left_alone(self):
        p, _ = self.session(place(2880, 1, 0, 1))
        c = p.track("Bass").clips[0]
        self.assertEqual((c.takes[0].gain, c.fade_in, c.fade_out), (1.0, 0.0, 0.0))

    def test_the_report_no_longer_calls_region_gain_and_fades_uncarried(self):
        _, report = self.session(place(2880, 1, 0, 1, gain=3))
        self.assertNotIn("region gain and fades", report)


class SoloTest(unittest.TestCase):
    """Mute and solo come from two flag bytes of the strip, each read bit by bit."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def session(self, bass, pad):
        """A package whose two strips hold these (mute byte, solo byte) pairs."""
        strips = [rec("AuCO", auco("Audio 1", 90.0, mute=bass[0], solo=bass[1]), group=0x24, index=0),
                  rec("AuCO", auco("Audio 2", 90.0, mute=pad[0], solo=pad[1]), group=0x24, index=1)]
        b = make_logic(self.tmp / "in", strips=strips)
        f, rep, _ = import_project.convert(b, self.tmp / "out", log=lambda *a: None)
        return ardour.read(f), rep.read_text(encoding="utf-8")

    def test_a_soloed_track_comes_in_soloed(self):
        p, report = self.session(bass=(0x00, 0x01), pad=(0x02, 0x00))
        self.assertTrue(p.track("Bass").solo)
        self.assertFalse(p.track("Pad").solo)

    def test_a_track_muted_only_because_another_is_soloed_does_not_come_in_muted(self):
        # The regression this guards: @0x5a holds 0x02 on every strip that is not the soloed one, so reading the
        # whole byte as the mute imported the rest of the mix muted and left no solo to undo it.
        p, _ = self.session(bass=(0x00, 0x01), pad=(0x02, 0x00))
        self.assertFalse(p.track("Pad").muted)

    def test_a_track_the_person_muted_still_comes_in_muted(self):
        p, _ = self.session(bass=(0x00, 0x00), pad=(0x01, 0x00))
        self.assertTrue(p.track("Pad").muted)

    def test_a_track_both_muted_and_solo_muted_comes_in_muted(self):
        p, _ = self.session(bass=(0x00, 0x01), pad=(0x03, 0x00))
        self.assertTrue(p.track("Pad").muted)

    def test_the_other_bit_of_the_solo_byte_is_not_read_as_a_solo(self):
        # 0x02 at @0x58 turns up on strips of a project with no solo anywhere, so it is not a solo flag.
        p, _ = self.session(bass=(0x00, 0x02), pad=(0x00, 0x00))
        self.assertFalse(p.track("Bass").solo)

    def test_the_report_no_longer_calls_solo_uncarried(self):
        _, report = self.session(bass=(0x00, 0x01), pad=(0x02, 0x00))
        self.assertNotIn("routing, solo,", report)


class CutNotesTest(unittest.TestCase):
    """A MIDI sequence holds kinds other than notes, and not every kind's size is known. The walk stops at the first
    one it cannot step over, so the notes after it are unread -- the report has to say so rather than pass the region
    off as whole. Measured on a real 2021 project: every one of its 11 MIDI regions came in holding ONE note."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def session(self, seq):
        """A package whose one MIDI region plays this sequence payload."""
        from tests.test_import_project import place20, END
        b = make_logic(self.tmp / "in", places=place20(0, 1, 0x40) + END,
                       extra=[rec("EvSq", seq, cls=0x17, group=0x40)])
        f, rep, _ = import_project.convert(b, self.tmp / "out", log=lambda *a: None)
        return ardour.read(f), rep.read_text(encoding="utf-8")

    def test_the_notes_after_an_event_the_walk_cannot_step_over_are_said_to_be_missing(self):
        from tests.test_import_project import note_ev, END
        odd = bytes([0x7b]) + bytes(31)                        # a kind with no known size, between the two notes
        _, report = self.session(note_ev(0, 60, 100, 480) + odd + note_ev(960, 62, 100, 480) + END)
        self.assertIn("ONLY THE NOTES BEFORE IT", report)
        self.assertIn("missing notes", report)
        self.assertIn("1 MIDI sequence(s)", report)       # the one sequence, counted, not a vague note

    def test_a_sequence_the_walk_reads_to_its_end_is_not_called_short(self):
        from tests.test_import_project import note_ev, END
        _, report = self.session(note_ev(0, 60, 100, 480) + note_ev(960, 62, 100, 480) + END)
        self.assertNotIn("ONLY THE NOTES BEFORE IT", report)
        self.assertNotIn("missing notes", report)


# The A/B fixture projects are real packages, built one change at a time, far too big for the repository (they hold
# audio), and the test run moves HOME away from the person's own folders: they are opted into by name, the same way
# the stock-plug-in checks do it.
FIXTURES = Path(os.environ["LOGIC_AB_FIXTURES"]) if os.environ.get("LOGIC_AB_FIXTURES") else None
need_fixtures = unittest.skipUnless(FIXTURES is not None and FIXTURES.is_dir(),
                                    "set LOGIC_AB_FIXTURES to the folder holding the Logic A/B fixture projects to "
                                    "run the checks that read a real .logicx package")


class FixtureTest(unittest.TestCase):
    """The pairs the offsets were measured on, read the whole way through to a written session. Each -A half holds
    the same project with that one change not yet made, so the pair pins the value and not just the field."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def session(self, stem):
        f, _, _ = import_project.convert(FIXTURES / f"{stem}.logicx", self.tmp / stem, log=lambda *a: None)
        return ardour.read(f)

    @need_fixtures
    def test_the_gain_pair_reads_zero_then_the_six_decibels_logic_showed(self):
        self.assertAlmostEqual(self.session("gain6-A").track("Audio 1").clips[0].takes[0].gain, 1.0, places=4)
        self.assertAlmostEqual(self.session("gain6-B").track("Audio 1").clips[0].takes[0].gain,
                               10 ** (6 / 20), places=4)

    @need_fixtures
    def test_the_fade_pairs_read_zero_then_the_milliseconds_logic_showed(self):
        a = self.session("fadein500-A").track("Audio 1").clips[0]
        b = self.session("fadein500-B").track("Audio 1").clips[0]
        self.assertEqual(a.fade_in, 0.0)
        self.assertAlmostEqual(b.fade_in, 0.5, places=3)
        c = self.session("fadeout1000-A").track("Audio 1").clips[0]
        d = self.session("fadeout1000-B").track("Audio 1").clips[0]
        self.assertEqual(c.fade_out, 0.0)
        self.assertAlmostEqual(d.fade_out, 1.0, places=3)

    @need_fixtures
    def test_the_solo_pair_solos_the_one_track_and_leaves_the_rest_unmuted(self):
        # -B is the half where the S button was pressed on the audio track. Every other strip of that package holds
        # the solo-mute flag, so this is the check that those tracks do not come in muted.
        a, b = self.session("solo-A"), self.session("solo-B")
        self.assertFalse(any(t.solo for t in a.tracks))
        self.assertTrue(b.track("Audio 1").solo)
        self.assertFalse(any(t.muted for t in b.tracks))


if __name__ == "__main__":
    unittest.main()
