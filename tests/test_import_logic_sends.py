"""import_logic: an aux send's LEVEL is read and reported; the bus it feeds is not, so no send is made.

A send is a 13-byte run in an `AuCU` record of the source strip: `01 <level> 00 00 <slot> 00 00 00 <word> 40`.
The level is encoded exactly like a fader -- the word is 8.24 fixed point -- so the reader's own fader curve
decodes it unchanged. `<level>` is that word's integer part, which gives a cheap validity gate for a run this
short and generic. Which bus a send feeds is NOT decoded: `<slot>` is the destination's bus id plus one in the
version 13.0 fixtures but matches no aux in a real 2021 project saved by a much older version, so the levels are
nothing is routed. These checks pin the decode, the gate, and the fact that nothing is carried.
"""
import math
import os
import struct
import tempfile
import unittest
from pathlib import Path

from tests.test_import_project import auco, envi, make_logic, rec
from hypnomix.project import import_logic

FIXTURES = Path(os.environ["LOGIC_AB_FIXTURES"]) if os.environ.get("LOGIC_AB_FIXTURES") else None
need_fixtures = unittest.skipUnless(FIXTURES is not None and FIXTURES.is_dir(),
                                    "set LOGIC_AB_FIXTURES to the folder holding the Logic A/B fixture projects")


def send(level_db, slot=3, valid=True):
    """One send run, built from a dB figure the way Logic stores it: an 8.24 fixed-point fader word.

    `valid=False` breaks the level byte away from the word's integer part, which is what a chance match on
    these 13 bytes looks like.
    """
    word = int(round(90.0 * 10 ** (level_db / 40.0) * 2 ** 24))
    level = word >> 24
    return (b"\x01" + bytes([level if valid else (level + 7) & 0xff]) + b"\x00\x00" + bytes([slot])
            + b"\x00\x00\x00" + struct.pack("<I", word) + b"\x40")


def aucu(payload, index=0, sub=0):
    return rec("AuCU", bytes(16) + payload, group=0x24, index=index, sub=sub)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.n = 0
        self.addCleanup(self.td.cleanup)

    def build(self, extra):
        self.n += 1                      # a fresh folder per call: make_logic will not write into one twice
        return make_logic(self.tmp / f"in{self.n}", extra=extra)


class DecodeTest(Base):
    def read(self, *extra):
        return import_logic.Reader(self.build(extra)).sends()

    def test_a_send_reads_back_the_level_it_was_built_from(self):
        for db in (-95.0, -24.0, -12.0, -6.0, 0.0, 4.5):
            with self.subTest(db=db):
                got = self.read(aucu(send(db)))
                self.assertAlmostEqual(got[0][0][1], db, places=1)

    def test_the_slot_byte_is_carried_through_untouched(self):
        self.assertEqual(self.read(aucu(send(-12.0, slot=9)))[0], [(9, -12.0)])

    def test_a_run_whose_level_byte_does_not_match_its_word_is_not_a_send(self):
        # The validity gate. Without it this 13-byte pattern would pick up unrelated bytes as a send.
        self.assertEqual(self.read(aucu(send(-12.0, valid=False))), {})

    def test_two_sends_in_one_record_both_come_back_loudest_first(self):
        self.assertEqual(self.read(aucu(send(-24.0, slot=4) + send(-6.0, slot=3)))[0], [(3, -6.0), (4, -24.0)])

    def test_sends_on_separate_records_of_one_strip_are_gathered_together(self):
        got = self.read(aucu(send(-6.0, slot=3), sub=0), aucu(send(-24.0, slot=4), sub=1))
        self.assertEqual(got[0], [(3, -6.0), (4, -24.0)])

    def test_a_send_pulled_all_the_way_down_is_silence_and_not_zero_dB(self):
        # The word is zero only when the send is fully down. Logic shows -inf there, and an untouched new send
        # holds exactly that. Reading it as 0.0 would report a SILENT send at full level -- the worst direction
        # to be wrong in, and what this reader did until the busfive-B fixture showed the zero word.
        got = self.read(aucu(b"\x01\x00\x00\x00\x03\x00\x00\x00\x00\x00\x00\x00\x40"))
        self.assertEqual(got[0], [(3, -math.inf)])

    def test_the_quietest_real_level_is_still_far_above_silence(self):
        # Guards the boundary: a level of 1/2**24 is not zero, so it must not be folded into -inf.
        got = self.read(aucu(b"\x01\x00\x00\x00\x03\x00\x00\x00\x01\x00\x00\x00\x40"))
        self.assertNotEqual(got[0][0][1], -math.inf)
        self.assertLess(got[0][0][1], -200.0)

    def test_a_project_with_no_sends_reads_none(self):
        self.assertEqual(self.read(), {})


class ReportTest(Base):
    """What a person is actually told: the levels, on the track, and that nothing was sent."""

    def read(self, *extra):
        return import_logic.Reader(self.build(extra)).read()

    def test_the_track_says_the_level_and_says_it_is_not_carried(self):
        got = self.read(aucu(send(-12.0)))
        note = next(n for t in got["tracks"] for n in t["notes"] if "aux send" in n)
        self.assertIn("-12.0 dB", note)
        self.assertIn("NOT carried", note)

    def test_a_silent_send_is_reported_as_silent_not_as_a_level(self):
        note = next(n for t in self.read(aucu(b"\x01\x00\x00\x00\x03\x00\x00\x00\x00\x00\x00\x00\x40"))["tracks"]
                    for n in t["notes"] if "aux send" in n)
        self.assertIn("silent", note)
        self.assertNotIn("+0.0 dB", note)

    def test_the_project_warns_that_the_song_will_sound_drier(self):
        got = self.read(aucu(send(-12.0)))
        self.assertTrue([w for w in got["warnings"] if "drier" in w])

    def test_a_send_never_becomes_a_bus_or_a_route(self):
        # The whole point of reporting rather than carrying: nothing is wired up from a send.
        got = self.read(aucu(send(-12.0)))
        self.assertEqual([t["name"] for t in got["tracks"] if t["kind"] == "bus"], [])
        self.assertFalse([t for t in got["tracks"] if t.get("output")])
        self.assertFalse([t for t in got["tracks"] if t.get("sends")])

    def test_a_project_with_no_sends_says_nothing_about_them(self):
        got = self.read()
        self.assertFalse([n for t in got["tracks"] for n in t["notes"] if "aux send" in n])
        self.assertFalse([w for w in got["warnings"] if "drier" in w])


class FixtureTest(unittest.TestCase):
    """The real packages, against the figures Logic itself displayed."""

    @need_fixtures
    def test_each_fixture_reads_back_the_level_logic_showed(self):
        for stem, want in (("sendlevel-A", -95.0), ("sendlevel-B", -12.0), ("sendlevel-C", -6.0)):
            with self.subTest(stem=stem):
                got = import_logic.Reader(FIXTURES / f"{stem}.logicx").sends()
                self.assertAlmostEqual(got[0][0][1], want, places=1)

    @need_fixtures
    def test_the_two_send_fixture_reads_both_levels_on_one_strip(self):
        got = import_logic.Reader(FIXTURES / "twosend-B.logicx").sends()
        self.assertEqual([db for _, db in got[0]], [-6.0, -24.0])

    @need_fixtures
    def test_an_untouched_new_send_reads_as_silence_in_the_real_package(self):
        # busfive-B holds one send whose knob was never moved: the Mixer shows -inf and the word is zero.
        # This is also why -95.0 is NOT the default -- that fixture's knob had been moved.
        got = import_logic.Reader(FIXTURES / "busfive-B.logicx").sends()
        self.assertEqual(got[0], [(6, -math.inf)])

    @need_fixtures
    def test_the_slot_byte_is_the_destination_bus_id_plus_one(self):
        # Three buses, one non-adjacent, each read independently from the destination aux's own bus id at
        # @0x5e: Bus 2 -> slot 3, Bus 3 -> slot 4, Bus 5 -> slot 6. A positional slot would read 3 every time.
        for stem, strip_of_aux in (("auxsend-B", 7), ("twosend-B", 8), ("busfive-B", 7)):
            with self.subTest(stem=stem):
                r = import_logic.Reader(FIXTURES / f"{stem}.logicx")
                bus = r.strips()[strip_of_aux]["src"]
                slots = [slot for v in r.sends().values() for slot, _ in v]
                self.assertIn(bus + 1, slots)

    @need_fixtures
    def test_a_project_with_no_send_has_no_send_shaped_record_at_all(self):
        self.assertEqual(import_logic.Reader(FIXTURES / "auxsend-A.logicx").sends(), {})

    @need_fixtures
    def test_the_level_byte_mirrors_the_word_on_every_hit_of_every_fixture(self):
        # The gate is only worth having if real sends always pass it. They do, across both A/B sides.
        for stem in ("sendlevel-A", "sendlevel-B", "sendlevel-C", "twosend-A", "twosend-B"):
            with self.subTest(stem=stem):
                r = import_logic.Reader(FIXTURES / f"{stem}.logicx")
                raw = sum(len(import_logic.SEND_RE.findall(x.data)) for x in r.recs if x.tag == "AuCU")
                self.assertEqual(sum(len(v) for v in r.sends().values()), raw)
