"""import_logic: a .logicx strip that does not feed the main output holds the id of the bus it feeds at @0x5c, and the
strip that bus arrives on holds the same id at @0x5e -- that is how a summing stack's children reach their parent. The
parent becomes a bus here, keeping its own fader and plug-ins, and its children feed it instead of the master. Which
strip is a bus is not read from the package: a row is taken as the destination only when it holds no regions of its own
AND is the one row whose @0x5e matches, so a project this reader cannot be sure about is reported, not guessed at."""
import os
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tests import _isolate  # noqa: F401  (the test home)
from tests.test_import_project import auco, envi, make_logic, rec
from hypnomix.project import import_logic, import_project

FIXTURES = Path(os.environ["LOGIC_AB_FIXTURES"]) if os.environ.get("LOGIC_AB_FIXTURES") else None
need_fixtures = unittest.skipUnless(FIXTURES is not None and FIXTURES.is_dir(),
                                   "set LOGIC_AB_FIXTURES to the folder holding the Logic A/B fixture projects to "
                                   "run the checks that read a real .logicx package")

BUS = 7                                   # any bus id; only "the same number at both offsets" matters


def third_row(name, fader=90.0, out=0, src=0, **kw):
    """A third track row, its mixer strip and its environment object: Envi group 0x60 is channel 3 -> strip index 2."""
    return [rec("Envi", envi(name, 3), group=0x60),
            rec("AuCO", auco(name, fader, out=out, src=src, **kw), group=0x24, index=2),
            rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x60) + bytes(45))]


class Base(unittest.TestCase):
    """Build a synthetic .logicx and read it: which track became a bus, and which track points at it."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def read(self, **kw):
        return import_logic.Reader(make_logic(self.tmp / "in", **kw)).read()


class PairTest(Base):
    """The reader's own view: which track became a bus, and which track points at it."""

    def stacked(self, **parent):
        """Bass feeds BUS; a third, empty row takes BUS in."""
        return self.read(strips=[rec("AuCO", auco("Audio 1", 90.0, out=BUS), group=0x24, index=0),
                                 rec("AuCO", auco("Audio 2", 90.0), group=0x24, index=1)],
                         extra=third_row("Sum 1", src=BUS, **parent))

    def test_the_row_the_bus_arrives_on_becomes_a_bus_and_the_other_row_feeds_it(self):
        tracks = {t["name"]: t for t in self.stacked()["tracks"]}
        self.assertEqual(tracks["Sum 1"]["kind"], "bus")
        self.assertEqual(tracks["Bass"]["output"], tracks["Sum 1"]["key"])
        self.assertIsNone(tracks["Pad"].get("output"))        # a strip at the main output is left alone
        self.assertEqual(tracks["Sum 1"].get("output"), None)

    def test_the_bus_keeps_its_own_fader(self):
        # The parent's level has to stay on the parent: folding it into the children would invent their faders.
        got = {t["name"]: t for t in self.stacked(fader=90 * 10 ** (-12 / 40))["tracks"]}
        self.assertAlmostEqual(got["Sum 1"]["volume"], 10 ** (-12 / 20), places=4)

    def test_the_report_names_the_buses_and_how_many_tracks_feed_them(self):
        line = [x for x in self.stacked()["not_carried"] if "feed another track" in x]
        self.assertEqual(len(line), 1)
        self.assertIn("Sum 1", line[0])
        self.assertIn("1 track(s)", line[0])

    def test_output_routing_is_no_longer_listed_as_not_carried(self):
        self.assertFalse([x for x in self.read()["not_carried"] if "buses and output routing" in x])

    def test_a_project_with_no_routing_gains_no_bus_and_says_nothing_at_all(self):
        # Every ordinary track holds 0 at @0x5c, the main output. Reading that as a bus id would warn about each one.
        got = self.read()
        self.assertEqual([t["name"] for t in got["tracks"] if t["kind"] == "bus"], [])
        self.assertFalse([x for x in got["not_carried"] if "feed another track" in x])
        self.assertFalse([w for w in got["warnings"] if "feed a bus" in w])
        self.assertFalse([n for t in got["tracks"] for n in t["notes"] if "could not match" in n])


class RefuseToGuessTest(Base):
    """Where the destination is not certain the track feeds the master and the report says so -- a wrong guess would
    route it into a silent track, which is worse than the too-loud level it would have replaced."""

    def test_a_row_that_holds_regions_is_never_taken_as_the_destination(self):
        # @0x5e is the physical input number on an audio strip, so a track RECORDING from input 7 collides with a
        # track whose output feeds bus 7. The one with regions of its own is not a bus.
        got = {t["name"]: t for t in self.read(
            strips=[rec("AuCO", auco("Audio 1", 90.0, out=BUS), group=0x24, index=0),
                    rec("AuCO", auco("Audio 2", 90.0, src=BUS), group=0x24, index=1)])["tracks"]}
        self.assertEqual(got["Pad"]["kind"], "audio")          # Pad holds a region: it is a track, not a bus
        self.assertIsNone(got["Bass"].get("output"))

    def test_two_rows_that_could_both_be_the_destination_are_refused(self):
        got = self.read(strips=[rec("AuCO", auco("Audio 1", 90.0, out=BUS), group=0x24, index=0),
                                rec("AuCO", auco("Audio 2", 90.0, src=BUS), group=0x24, index=1)],
                        places=b"",                            # no regions anywhere: both rows are empty
                        extra=third_row("Sum 1", src=BUS))
        by = {t["name"]: t for t in got["tracks"]}
        self.assertIsNone(by["Bass"].get("output"))
        self.assertEqual([t["name"] for t in got["tracks"] if t["kind"] == "bus"], [])

    def test_an_unmatched_output_is_warned_about_and_the_track_says_so(self):
        got = self.read(strips=[rec("AuCO", auco("Audio 1", 90.0, out=BUS), group=0x24, index=0),
                                rec("AuCO", auco("Audio 2", 90.0), group=0x24, index=1)])
        bass = next(t for t in got["tracks"] if t["name"] == "Bass")
        self.assertIsNone(bass.get("output"))
        self.assertTrue([n for n in bass["notes"] if "could not match" in n])
        self.assertTrue([w for w in got["warnings"] if "WITHOUT whatever that bus did" in w])

    def test_a_strip_with_nothing_assigned_at_either_offset_is_not_routed(self):
        got = {t["name"]: t for t in self.read(
            strips=[rec("AuCO", auco("Audio 1", 90.0, out=0xffff), group=0x24, index=0),
                    rec("AuCO", auco("Audio 2", 90.0), group=0x24, index=1)],
            extra=third_row("Sum 1", src=0xffff))["tracks"]}
        self.assertIsNone(got["Bass"].get("output"))
        self.assertEqual(got["Sum 1"]["kind"], "audio")


class SessionTest(unittest.TestCase):
    """The written session: a child has to feed its bus ONLY, and the bus has to carry the level."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def test_the_child_feeds_the_bus_and_not_the_master_and_the_bus_feeds_the_master(self):
        b = make_logic(self.tmp / "in",
                       strips=[rec("AuCO", auco("Audio 1", 90.0, out=BUS), group=0x24, index=0),
                               rec("AuCO", auco("Audio 2", 90.0), group=0x24, index=1)],
                       extra=third_row("Sum 1", src=BUS))
        f, rep, _ = import_project.convert(b, self.tmp / "out", log=lambda *a: None)
        root = ET.parse(f).getroot()
        feeds = {}
        for rt in root.iter("Route"):
            io = rt.find('IO[@direction="Output"]')
            feeds[rt.get("name")] = sorted({c.get("other").split("/")[0] for c in io.iter("Connection")}) \
                if io is not None else []
        self.assertEqual(feeds["Bass"], ["Sum 1"])             # only the bus: not the master as well
        self.assertEqual(feeds["Sum 1"], ["Master"])
        self.assertEqual(feeds["Pad"], ["Master"])


class FixtureTest(unittest.TestCase):
    """The real pair: sumstack-A has two tracks at the main output, sumstack-B is the same file with one change --
    Audio 1 folded into a summing stack, which Logic named "Sum 1" itself and left Audio 2 alone."""

    def read(self, stem):
        return import_logic.Reader(FIXTURES / stem).read()

    @need_fixtures
    def test_before_the_stack_no_track_feeds_another(self):
        got = self.read("sumstack-A.logicx")
        self.assertEqual([t["name"] for t in got["tracks"] if t["kind"] == "bus"], [])
        self.assertFalse([t for t in got["tracks"] if t.get("output")])

    @need_fixtures
    def test_after_the_stack_the_stacked_track_feeds_the_parent_and_the_other_does_not(self):
        got = {t["name"]: t for t in self.read("sumstack-B.logicx")["tracks"]}
        self.assertEqual(got["Sum 1"]["kind"], "bus")
        self.assertEqual(got["Audio 1"]["output"], got["Sum 1"]["key"])
        self.assertIsNone(got["Audio 2"].get("output"))

    @need_fixtures
    def test_the_control_pair_shows_the_field_is_output_routing_and_not_stacking(self):
        # routeout-B is routeout-A (byte-identical to sumstack-A) with ONE change: Audio 2's output slot set to
        # Bus 1, no stack and no new track row. The same two ids move, so the field is the output destination.
        a, b = import_logic.Reader(FIXTURES / "routeout-A.logicx"), import_logic.Reader(FIXTURES / "routeout-B.logicx")
        sa, sb = a.strips(), b.strips()
        self.assertEqual((sa[1]["out"], sa[7]["src"]), (0, 0xffff))      # before: main output, nothing arriving
        self.assertEqual((sb[1]["out"], sb[7]["src"]), (1, 1))           # after: the same id at both ends

    @need_fixtures
    def test_a_bus_with_no_track_row_is_refused_and_warned_about(self):
        # Logic made the Bus 1 aux a channel strip but NOT a track row, so there is no row to become a bus here.
        got = self.read("routeout-B.logicx")
        self.assertEqual([t["name"] for t in got["tracks"] if t["kind"] == "bus"], [])
        self.assertIsNone(next(t for t in got["tracks"] if t["name"] == "Audio 2").get("output"))
        self.assertTrue([w for w in got["warnings"] if "not a track row of its own" in w])

    @need_fixtures
    def test_an_aux_send_does_not_shift_the_offsets_this_reader_reads(self):
        # A send grows the source strip's AuCO by 36 bytes, inserted at +0x98 -- BELOW every field this reader
        # reads (the last is the fader at +0x74), so none of them moves. (@0x84 also flips 0 -> 1 on the strip that
        # has the send; nothing is read there.) auxsend-B is auxsend-A with one send on Audio 1 (strip 0), no other
        # change. Moving the two routing offsets into the inserted block turns both of these red.
        a = import_logic.Reader(FIXTURES / "auxsend-A.logicx").strips()
        b = import_logic.Reader(FIXTURES / "auxsend-B.logicx").strips()
        self.assertEqual(a[0], b[0])

    @need_fixtures
    def test_an_aux_send_is_not_mistaken_for_output_routing(self):
        # The send leaves the track's own output alone, so no track becomes a bus and nothing is routed or warned
        # about: a send is reported as not carried, which is a separate line.
        got = self.read("auxsend-B.logicx")
        self.assertEqual([t["name"] for t in got["tracks"] if t["kind"] == "bus"], [])
        self.assertFalse([t for t in got["tracks"] if t.get("output")])
        self.assertFalse([w for w in got["warnings"] if "feed a bus" in w])


class MasterStripTest(Base):
    """An environment object's mixer strip number is a u16. Read as one byte the master's number (269 and 322 in the
    packages looked at) wraps onto whatever bus sits at that index, and the master row reports that bus's fader."""

    def test_a_strip_number_past_255_finds_its_own_strip_and_not_the_one_the_low_byte_points_at(self):
        # Strip 300 is the "master" here; strip 44 (300 & 0xff, minus one) is a decoy at a different level.
        strips = [rec("AuCO", auco("Decoy", 90.0), group=0x24, index=44),
                  rec("AuCO", auco("Master", 90 * 10 ** (-6 / 40)), group=0x24, index=300)]
        got = self.read(strips=strips, extra=[rec("Envi", envi("Master", 301), group=0x60),
                                             rec("Trak", bytes([1]) + bytes(7) + struct.pack("<I", 0x60) + bytes(45))])
        master = next(t for t in got["tracks"] if t["name"] == "Master")
        self.assertAlmostEqual(master["volume"], 10 ** (-6 / 20), places=4)

    @need_fixtures
    def test_the_master_row_reads_the_master_strip_in_a_real_package(self):
        # masterfader-B is its A with one change: the Master fader typed to -6 dB, every other strip left at 0.
        rd = import_logic.Reader(FIXTURES / "masterfader-B.logicx")
        name, number = next(v for v in rd.channels().values() if v[0] == "Master")
        self.assertGreater(number, 255)                        # the number the old one-byte read truncated
        self.assertEqual(rd.strips()[number - 1]["name"], "Master")
        at_zero = import_logic.Reader(FIXTURES / "masterfader-A.logicx").strips()[number - 1]["fader"]
        # -5.98 dB, not -6.00: the fader curve this reader uses is that precise, which is this check's limit.
        self.assertAlmostEqual(import_logic.fader_gain(rd.strips()[number - 1]["fader"])
                               / import_logic.fader_gain(at_zero), 10 ** (-6 / 20), places=2)

    @need_fixtures
    def test_the_main_output_strip_is_a_different_record_from_the_master(self):
        # stereoout-B typed -6 dB into Stereo Out instead, so the two pairs must move different records.
        a, b = (import_logic.Reader(FIXTURES / f"stereoout-{x}.logicx") for x in "AB")
        _, out = next(v for v in b.channels().values() if v[0] == "Stereo Out")
        _, mst = next(v for v in b.channels().values() if v[0] == "Master")
        self.assertNotEqual(out, mst)
        self.assertNotEqual(b.strips()[out - 1]["fader"], a.strips()[out - 1]["fader"])
        self.assertEqual(b.strips()[mst - 1]["fader"], a.strips()[mst - 1]["fader"])


if __name__ == "__main__":
    unittest.main()
