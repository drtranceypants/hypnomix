"""import_logic: a .logicx insert record carries its own identity at fixed offsets -- the plug-in name (0x78, a
12-byte field), the maker (0x84) and the AU type (0x88), both little-endian four-character codes. "EMAG" (Emagic,
Logic's maker before Apple) marks one of Logic's own plug-ins. An engine plug-in stands in for one of Logic's
effects, put in the same slot SWITCHED OFF and at its defaults, because where Logic keeps a built-in plug-in's
settings is not read; the metronome click is dropped; anything with no stand-in stays a name."""
import os
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tests import _isolate  # noqa: F401  (the test home)
from hypnomix.project import import_logic

# The Logic A/B fixture projects are real Logic packages built one change at a time. They hold audio and are far too
# big for the repository, and the test run deliberately moves HOME away from the person's own folders, so they are
# opted into by name: set LOGIC_AB_FIXTURES to the folder that holds them (see the fixture notes beside them).
FIXTURES = Path(os.environ["LOGIC_AB_FIXTURES"]) if os.environ.get("LOGIC_AB_FIXTURES") else None
need_fixtures = unittest.skipUnless(FIXTURES is not None and FIXTURES.is_dir(),
                                    "set LOGIC_AB_FIXTURES to the folder holding the Logic A/B fixture projects to "
                                    "run the checks that read a real .logicx package")


def _store(code):
    """A four-character code the way the record holds it: reversed, and all zero when there is none."""
    return (code.encode()[::-1] + bytes(4))[:4] if code else bytes(4)


def insert(name, vendor="EMAG", kind="", position=0, preset="#default.pst"):
    """A synthetic insert record: the head `plugins()` matches on, the preset name, then the three fixed fields.
    `vendor` and `kind` are given the right way round and stored reversed, the way Logic stores them."""
    d = bytearray(0x90)
    d[0], d[1], d[4] = 0x08, 0x01, 0x01
    struct.pack_into("<H", d, 6, position)
    d[0x0e:0x0e + len(preset)] = preset.encode()
    cut = name.encode()[:import_logic.NAME_LEN - 1]
    d[import_logic.NAME_AT:import_logic.NAME_AT + len(cut)] = cut
    d[import_logic.VENDOR_AT:import_logic.VENDOR_AT + 4] = _store(vendor)
    d[import_logic.KIND_AT:import_logic.KIND_AT + 4] = _store(kind)
    return bytes(d)


class IdentityTest(unittest.TestCase):
    def test_name_maker_and_type_come_from_the_fixed_fields(self):
        x = import_logic.plugin_identity(insert("Channel EQ"))
        self.assertEqual((x["name"], x["vendor"], x["kind"], x["stock"]), ("Channel EQ", "EMAG", "", True))
        self.assertEqual(x["preset"], "#default.pst")

    def test_a_third_party_effect_and_an_instrument_are_told_apart(self):
        fx = import_logic.plugin_identity(insert("Voxtastic 9", vendor="iZtp", kind="aufx"))
        inst = import_logic.plugin_identity(insert("Equator2", vendor="Roli", kind="aumu"))
        self.assertEqual((fx["vendor"], fx["kind"], fx["stock"]), ("iZtp", "aufx", False))
        self.assertEqual((inst["vendor"], inst["kind"], inst["stock"]), ("Roli", "aumu", False))

    def test_the_name_field_holds_eleven_characters_so_a_longer_name_is_cut(self):
        # Logic's own missing-plug-in dialog shows the same cut, to the same eleven characters.
        self.assertEqual(import_logic.plugin_identity(insert("Voxtastic 9 Elements"))["name"], "Voxtastic 9")

    def test_a_record_too_short_to_hold_the_fields_reads_as_unknown_not_as_stock(self):
        x = import_logic.plugin_identity(bytes(0x20))
        self.assertEqual((x["name"], x["vendor"], x["stock"]), ("", "", False))

    def test_a_name_field_that_is_not_text_reads_as_unknown_so_the_caller_can_fall_back(self):
        d = bytearray(insert("Compressor"))
        d[import_logic.NAME_AT:import_logic.NAME_AT + 4] = b"\xff\xfe\x01\x02"
        self.assertEqual(import_logic.plugin_identity(bytes(d))["name"], "")

    def test_a_field_that_is_not_text_reads_as_unknown(self):
        self.assertEqual(import_logic.plugin_identity(insert("x", vendor="\x00\x01\x02\x03"))["vendor"], "")


class CarryTest(unittest.TestCase):
    def carry(self, name, **kw):
        ident = import_logic.plugin_identity(insert(name, **kw))
        return import_logic.carry_au(dict(ident, name=ident["name"]))

    def test_a_logic_effect_with_a_stand_in_is_carried_switched_off_at_its_defaults(self):
        got, note = self.carry("Compressor")
        self.assertEqual(got, dict(uri="urn:ardour:a-comp#stereo", name="ACE Compressor (stereo)", ports={},
                                   active=False))
        self.assertIn("switched off", note)

    def test_every_stand_in_is_switched_off_and_carries_no_settings(self):
        for name in import_logic.STOCK_STAND_INS:
            got, _ = self.carry(name)
            self.assertFalse(got["active"], name)              # nothing invented is ever switched on
            self.assertEqual(got["ports"], {}, name)

    def test_the_metronome_click_is_dropped_rather_than_carried(self):
        self.assertEqual(self.carry(import_logic.METRONOME), (None, None))

    def test_a_logic_effect_with_no_stand_in_stays_a_name(self):
        # SubBass synthesises an octave below what it is fed. Nothing here does that, and standing something else
        # in would invent a sound the mix never had, so it keeps its name and the report says it was there.
        got, note = self.carry("SubBass")
        self.assertEqual(got, "SubBass (a Logic plug-in with no stand-in here)")
        self.assertIsNone(note)

    def test_the_exciter_stands_in_as_the_saturator(self):
        # Both make harmonics from the signal, so the chain keeps its shape. Like every stand-in it arrives off.
        got, note = self.carry("Exciter")
        self.assertEqual(got, dict(uri="urn:hypnomix:saturator", name="Hypnomix Saturator", ports={}, active=False))
        self.assertIn("switched off", note)

    def test_a_third_party_instrument_that_is_missing_says_it_is_an_instrument(self):
        got, _ = import_logic.carry_au(dict(name="Equator2", stock=False, kind="aumu",
                                            au=dict(type="aumu", subtype="Eqt2", manufacturer="Roli"), state=b""))
        self.assertIn("an instrument", got)
        self.assertIn("not installed", got)


class SessionTest(unittest.TestCase):
    """The stand-in has to reach the written session, switched off and in the slot the insert was in."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)

    def build(self, *inserts):
        """A synthetic .logicx holding these inserts on the first strip -> the written session's root."""
        from tests.test_import_project import make_logic, rec
        from hypnomix.project import import_project
        b = make_logic(self.tmp / "in", name="Stock",
                       extra=[rec("AuCU", d, group=0x24, index=0, sub=6 + i) for i, d in enumerate(inserts)])
        f, rep, _ = import_project.convert(b, self.tmp / "out", log=lambda *a: None)
        return ET.parse(f).getroot(), rep.read_text(encoding="utf-8")

    def test_a_logic_effect_becomes_an_inactive_engine_plug_in_before_the_fader(self):
        root, report = self.build(insert("Compressor"), insert("Channel EQ", position=1))
        route = next(r for r in root.iter("Route") if r.get("name") == "Bass")
        chain = [x for x in route if x.tag == "Processor"]
        got = [(x.get("unique-id"), x.get("active")) for x in chain if x.get("type") == "lv2"]
        self.assertEqual(got, [("urn:ardour:a-comp#stereo", "0"), ("urn:ardour:a-eq", "0")])
        amp = [x.get("type") for x in chain].index("amp")
        self.assertTrue(all(chain.index(x) < amp for x in chain if x.get("type") == "lv2"))
        self.assertIn("switched off", report)

    def test_the_metronome_never_reaches_the_session(self):
        root, _ = self.build(insert(import_logic.METRONOME))
        route = next(r for r in root.iter("Route") if r.get("name") == "Bass")
        self.assertEqual([x for x in route if x.get("type") == "lv2"], [])

    def test_a_logic_effect_with_no_stand_in_is_named_in_the_report_not_put_in_the_chain(self):
        root, report = self.build(insert("SubBass"))
        route = next(r for r in root.iter("Route") if r.get("name") == "Bass")
        self.assertEqual([x for x in route if x.get("type") == "lv2"], [])
        self.assertIn("SubBass", report)

    @need_fixtures
    def test_the_fixture_compressor_lands_as_an_inactive_ace_compressor_before_the_fader(self):
        import tempfile
        from hypnomix.project import import_project
        with tempfile.TemporaryDirectory() as td:
            f, rep, _ = import_project.convert(FIXTURES / "comp-B.logicx", Path(td) / "out", log=lambda *a: None)
            route = next(r for r in ET.parse(f).getroot().iter("Route") if r.get("name") == "Audio 1")
            chain = [p for p in route if p.tag == "Processor"]
            lv2 = [p for p in chain if p.get("unique-id") == "urn:ardour:a-comp#stereo"]
            self.assertEqual([p.get("active") for p in lv2], ["0"])
            self.assertLess(chain.index(lv2[0]), [p.get("type") for p in chain].index("amp"))
            self.assertIn("ACE Compressor", rep.read_text(encoding="utf-8"))


class FixtureNameTest(unittest.TestCase):
    """The fixtures were built one plug-in at a time, so what each holds is known before it is read."""

    def names(self, stem):
        recs = import_logic.Reader(FIXTURES / stem).plugins()
        return sorted(x["name"] for xs in recs.values() for x in xs)

    @need_fixtures
    def test_each_fixture_reads_back_the_plug_in_that_was_put_in_it(self):
        for stem, want in [("comp-B.logicx", "Compressor"), ("chaneq-B.logicx", "Channel EQ"),
                           ("gainplug-B.logicx", "Gain")]:
            self.assertIn(want, self.names(stem), stem)

    @need_fixtures
    def test_logics_own_plug_ins_and_a_third_party_one_are_told_apart_in_a_real_package(self):
        xs = [x for v in import_logic.Reader(FIXTURES / "bypass-B.logicx").plugins().values() for x in v]
        by = {x["name"]: x for x in xs}
        self.assertTrue(by["Klopfgeist"]["stock"])             # Logic's metronome: EMAG
        others = [x for x in xs if not x["stock"]]             # the one third-party AU this pair was built around
        self.assertEqual([x["vendor"] for x in others], ["iZtp"])
        self.assertTrue(others[0]["name"] and others[0]["name"] != "Klopfgeist")


if __name__ == "__main__":
    unittest.main()
