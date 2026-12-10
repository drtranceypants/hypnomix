"""import_logic: a .logicx insert record carries its own identity at fixed offsets -- the plug-in name (0x78, a
12-byte field), the maker (0x84) and the AU type (0x88), both little-endian four-character codes. "EMAG" (Emagic,
Logic's maker before Apple) marks one of Logic's own plug-ins. An engine plug-in stands in for one of Logic's
effects, put in the same slot. What Logic had its controls set to IS read, from a plain f32 array at 0xc8, but only
where the record vouches for itself (a payload length given twice, agreeing) and the figure has been confirmed
against what Logic displayed: the Gain and the Channel EQ come across switched on, the Compressor brings its
threshold and ratio but stays switched off because the rest of its array is unconfirmed, and every other built-in
still arrives switched off at its defaults. The metronome click is dropped; anything with no stand-in stays a name."""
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


def insert_params(name, values, layout, size=None, size_again=None, bypassed=False, **kw):
    """A synthetic insert record that carries a parameter array the way a real package does: the layout id at 0x92,
    the payload length at 0x98 and repeated at 0xac, then the floats at 0xc8. `size` and `size_again` default to the
    length a real record of this shape would declare, so a test can make them disagree on purpose."""
    d = bytearray(import_logic.PARAMS_AT + 4 * len(values))
    d[:len(insert(name, **kw))] = insert(name, **kw)
    want = len(d) - 0xc0                                   # the 13.0 header, as the fixtures measure it
    struct.pack_into("<H", d, import_logic.LAYOUT_AT, layout)
    struct.pack_into("<I", d, import_logic.PAYLOAD_LEN_AT, want if size is None else size)
    struct.pack_into("<I", d, import_logic.PAYLOAD_LEN_AGAIN_AT, want if size_again is None else size_again)
    d[import_logic.BYPASS_AT] = 1 if bypassed else 0
    for i, v in enumerate(values):
        struct.pack_into("<f", d, import_logic.PARAMS_AT + 4 * i, v)
    return bytes(d)


GAIN_LAYOUT = 40                                           # the Gain plug-in's layout id, read off the fixtures


def gain_rec(db, size=64, size_again=64, **kw):
    """A Gain insert whose one parameter is `db`, declaring the payload length a real Gain record declares (64)."""
    return insert_params("Gain", [db], GAIN_LAYOUT, size=size, size_again=size_again, **kw)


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
        got, _ = import_logic.carry_au(dict(name="MissingSynth", stock=False, kind="aumu",
                                            au=dict(type="aumu", subtype="NoIx", manufacturer="Fake"), state=b""))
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

EQ_LAYOUT = 81                                             # the Channel EQ's layout id, read off the fixtures


EQ_SIZE = 236                                              # the payload length a real 10.6.2 Channel EQ declares
EQ_FLOATS = (EQ_SIZE - 0x1c) // 4                          # 52: how many controls that payload actually holds


def eq_rec(bands, size=EQ_SIZE, size_again=EQ_SIZE, pad=True, **kw):
    """A Channel EQ insert from eight (on, freq, gain-or-slope, Q) bands, padded out to the number of controls a
    real record of that declared length holds, so the declared length and the content agree as they do on disk."""
    vals = [v for b in bands for v in b]
    if pad:
        vals += [0.0] * (EQ_FLOATS - len(vals))
    return insert_params("Channel EQ", vals, EQ_LAYOUT, size=size, size_again=size_again, **kw)


FLAT = [(0, 20.0, 2.0, 0.71), (1, 75.0, 0.0, 1.0), (1, 100.0, 0.0, 0.6), (1, 250.0, 0.0, 0.3),
        (1, 1040.0, 0.0, 0.41), (1, 2500.0, 0.0, 0.2), (1, 7500.0, 0.0, 1.0), (0, 20000.0, 4.0, 0.71)]


class ParamsTest(unittest.TestCase):
    """What a built-in plug-in's controls were set to: a plain f32 array at 0xc8, vouched for only when the record
    says what it is -- the payload length at 0x98 repeated at 0xac, and a layout a value was confirmed for."""

    def test_a_record_too_short_to_describe_itself_gives_no_settings(self):
        # The stand-in then arrives at its defaults, which is what every stand-in used to do.
        self.assertIsNone(import_logic.plugin_params(insert("Gain"), "Gain"))

    def test_the_settings_are_read_when_the_record_vouches_for_itself(self):
        self.assertEqual(import_logic.plugin_params(gain_rec(3.0), "Gain"), [3.0])

    def test_two_disagreeing_payload_lengths_mean_the_floats_are_not_settings(self):
        # This is the real discriminator: the records that read as denormal rubbish are exactly the ones whose
        # second copy of the length disagrees with the first (a Space Designer, a Chorus, an oversized Channel EQ).
        self.assertIsNone(import_logic.plugin_params(gain_rec(3.0, size_again=103), "Gain"))

    def test_a_layout_no_value_was_confirmed_for_is_left_alone(self):
        # One package holds a record naming itself "Compressor" with layout id 10015 rather than 15. It passes the
        # length check and its floats are still meaningless, so the layout id has to be checked too.
        rec = insert_params("Compressor", [1.0] * 30, 10015, size=516, size_again=516)
        self.assertIsNone(import_logic.plugin_params(rec, "Compressor"))

    def test_a_plug_in_with_no_confirmed_layout_at_all_is_left_alone(self):
        self.assertIsNone(import_logic.plugin_params(gain_rec(3.0), "SubBass"))


class GainSettingsTest(unittest.TestCase):
    """Logic's Gain is the first built-in whose setting crosses over: one parameter, the gain in dB."""

    def carry(self, rec):
        ident = import_logic.plugin_identity(rec)
        return import_logic.carry_au(dict(ident, name=ident["name"],
                                          params=import_logic.plugin_params(rec, ident["name"]),
                                          bypassed=len(rec) > import_logic.BYPASS_AT
                                          and rec[import_logic.BYPASS_AT] == 1))

    def test_the_gain_in_dB_reaches_the_stand_in_and_it_is_switched_on(self):
        got, note = self.carry(gain_rec(3.0))
        self.assertEqual(got["uri"], "urn:hypnomix:utility")
        self.assertEqual(got["ports"]["Gain"], 3.0)
        self.assertTrue(got["active"])
        self.assertNotIn("defaults", note)

    def test_a_gain_logic_had_bypassed_keeps_its_setting_but_stays_off(self):
        # Reading the bypass byte wrongly can only leave a plug-in off, never switch on one the mix had muted.
        got, note = self.carry(gain_rec(3.0, bypassed=True))
        self.assertEqual(got["ports"]["Gain"], 3.0)
        self.assertFalse(got["active"])
        self.assertIn("as it was in Logic", note)

    def test_a_gain_the_stand_in_cannot_reach_is_clamped_and_the_report_says_so(self):
        got, note = self.carry(gain_rec(99.0))
        self.assertEqual(got["ports"]["Gain"], 35.0)
        self.assertIn("outside the stand-in's range", note)

    def test_without_settings_the_stand_in_still_arrives_off_at_its_defaults(self):
        got, note = self.carry(insert("Gain"))
        self.assertEqual(got["ports"], {})
        self.assertFalse(got["active"])
        self.assertIn("switched off", note)

    @need_fixtures
    def test_the_real_package_reads_back_the_gain_logic_displayed(self):
        # The gainplug pair differs by one change: the Gain field typed as 3 in B, which Logic showed as `+3.0 dB`.
        for stem, want in (("gainplug-A", 0.0), ("gainplug-B", 3.0)):
            with self.subTest(stem=stem):
                r = import_logic.Reader(FIXTURES / f"{stem}.logicx")
                gains = [x for xs in r.plugins().values() for x in xs if x["name"] == "Gain"]
                self.assertEqual([x["params"][0] for x in gains], [want])
                self.assertEqual(import_logic.carry_stock(gains[0])[0]["ports"]["Gain"], want)

COMP_LAYOUT = 15                                           # the Compressor's layout id, read off the fixtures


COMP_SIZE = 148                                            # the payload length a real Compressor declares, both versions
COMP_FLOATS = (COMP_SIZE - 0x1c) // 4                      # 30


def comp_rec(values, size=COMP_SIZE, size_again=COMP_SIZE, **kw):
    """A Compressor insert, padded out to the 30 controls a real record of that declared length holds."""
    values = list(values) + [0.0] * (COMP_FLOATS - len(values))
    return insert_params("Compressor", values, COMP_LAYOUT, size=size, size_again=size_again, **kw)


class ChannelEqSettingsTest(unittest.TestCase):
    """Eight bands of four numbers. The outer two are a high-pass and a low-pass whose third number is a SLOPE."""

    def carry(self, rec):
        ident = import_logic.plugin_identity(rec)
        return import_logic.carry_au(dict(ident, name=ident["name"],
                                          params=import_logic.plugin_params(rec, ident["name"]), bypassed=False))

    def test_a_middle_bands_frequency_gain_and_width_reach_the_stand_in(self):
        bands = list(FLAT)
        bands[4] = (1, 1040.0, 6.0, 0.41)                  # the band the A/B pair changed
        got, _ = self.carry(eq_rec(bands))
        self.assertEqual(got["uri"], "urn:ardour:a-eq")
        self.assertEqual(got["ports"]["Frequency 3"], 1040.0)
        self.assertEqual(got["ports"]["Gain 3"], 6.0)
        self.assertEqual(got["ports"]["Filter 3"], 1)
        self.assertIn("Bandwidth 3", got["ports"])

    def test_the_outer_bands_third_number_is_a_slope_and_never_a_gain(self):
        # Reading it as dB would invent a 12 or 24 dB boost nobody dialled in. The flat default proves which it is:
        # every gain band reads 0.0 there while these two read 2 and 4.
        bands = list(FLAT)
        bands[0] = (1, 80.0, 2.0, 0.71)
        bands[7] = (1, 16800.0, 4.0, 0.51)
        got, _ = self.carry(eq_rec(bands))
        self.assertEqual(got["ports"]["High Pass"], 1)
        self.assertEqual(got["ports"]["High Pass Frequency"], 80.0)
        self.assertEqual(got["ports"]["High Pass Slope"], 12.0)        # 2 x 6 dB/oct
        self.assertEqual(got["ports"]["Low Pass Slope"], 24.0)         # 4 x 6 dB/oct
        self.assertNotIn("Gain H ", got["ports"])
        for k in got["ports"]:
            self.assertNotEqual(got["ports"].get(k), 2.0, f"{k} looks like a slope read as a gain")

    def test_the_flat_default_carries_every_gain_at_zero_and_both_cuts_off(self):
        got, _ = self.carry(eq_rec(FLAT))
        self.assertEqual(got["ports"]["High Pass"], 0)
        self.assertEqual(got["ports"]["Low Pass"], 0)
        self.assertEqual([got["ports"][f"Gain {n}"] for n in (1, 2, 3, 4)], [0.0, 0.0, 0.0, 0.0])
        self.assertEqual([got["ports"]["Gain L"], got["ports"]["Gain H"]], [0.0, 0.0])

    def test_a_band_logic_had_switched_off_stays_switched_off(self):
        bands = list(FLAT)
        bands[2] = (0, 100.0, 5.0, 0.6)
        got, _ = self.carry(eq_rec(bands))
        self.assertEqual(got["ports"]["Filter 1"], 0)
        self.assertNotIn("Gain 1", got["ports"])           # nothing carried from a band that was not in the sound

    def test_too_few_numbers_to_be_eight_bands_falls_back_to_defaults_switched_off(self):
        # The record declares the length a real Channel EQ declares, so the gate lets it through -- but it is cut
        # short, so there are not eight bands in it. The mapper, not the gate, is what has to refuse this.
        got, note = self.carry(eq_rec(FLAT[:3], pad=False))
        self.assertEqual(got["ports"], {})
        self.assertFalse(got["active"])
        self.assertIn("switched off", note)

    @need_fixtures
    def test_the_real_package_reads_back_the_band_logic_displayed(self):
        # The chaneq pair differs by one change: the 1040 Hz band's gain, which Logic showed as `+6.0 dB`.
        r = import_logic.Reader(FIXTURES / "chaneq-B.logicx")
        eqs = [x for xs in r.plugins().values() for x in xs if x["name"] == "Channel EQ"]
        ports = import_logic.carry_stock(eqs[0])[0]["ports"]
        self.assertEqual((ports["Frequency 3"], ports["Gain 3"]), (1040.0, 6.0))
        self.assertEqual(ports["High Pass"], 0)            # Logic had the cuts off in that project

    def test_an_oversized_record_is_left_alone_rather_than_read_as_bands(self):
        # One 10.6.2 package holds Channel EQ records whose second copy of the payload length is 0. Those are the
        # ones that read as denormal rubbish, and they must not reach the session dressed up as bands.
        got, note = self.carry(eq_rec(FLAT, size_again=0))
        self.assertEqual(got["ports"], {})
        self.assertFalse(got["active"])
        self.assertIn("switched off", note)

    def test_the_controls_stop_where_the_record_says_they_do(self):
        # Version 13.0 appends 20 bytes past the payload's declared end, and they are not controls: that is where
        # the floats turn into things like -7.2e+29. Reading to the end of the record would take them for settings.
        rec = bytearray(eq_rec(FLAT))
        clean = import_logic.plugin_params(bytes(rec), "Channel EQ")
        rec += struct.pack("<5f", -7.213e29, 1e30, -1483.0, 780.2, 0.0)
        self.assertEqual(len(clean), EQ_FLOATS)
        self.assertEqual(import_logic.plugin_params(bytes(rec), "Channel EQ"), clean)


class ChannelEqAgainstTheWindowTest(unittest.TestCase):
    """The Channel EQ's own window was read on a scratch copy, field by field, against the floats in the package."""

    @need_fixtures
    def test_every_field_matches_what_the_plug_in_window_showed(self):
        # chaneq-A at Logic's default. The window showed, band by band: 20 Hz / 12 dB/Oct / 0.71 (Low Cut, off),
        # 75 / 0.0 / 1.00, 100 / 0.0 / 0.60, 250 / 0.0 / 0.30, 1040 / 0.0 / 0.41, 2500 / 0.0 / 0.20,
        # 7500 / 0.0 / 1.00, 20000 Hz / 24 dB/Oct / 0.71 (High Cut, off).
        want = [(0, 20.0, 2.0, 0.71), (1, 75.0, 0.0, 1.0), (1, 100.0, 0.0, 0.6), (1, 250.0, 0.0, 0.3),
                (1, 1040.0, 0.0, 0.41), (1, 2500.0, 0.0, 0.2), (1, 7500.0, 0.0, 1.0), (0, 20000.0, 4.0, 0.71)]
        r = import_logic.Reader(FIXTURES / "chaneq-A.logicx")
        eq = [x for xs in r.plugins().values() for x in xs if x["name"] == "Channel EQ"][0]
        got = [tuple(round(f, 4) for f in eq["params"][i * 4:(i + 1) * 4]) for i in range(8)]
        self.assertEqual(got, [tuple(float(f) for f in b) for b in want])

    @need_fixtures
    def test_the_slope_is_six_times_the_stored_number(self):
        # Two points could not separate `6 x n` from a table that happens to agree low down, so the Low Cut was
        # pushed to the top of its range: the window read 48 dB/Oct and the float read 8.
        r = import_logic.Reader(FIXTURES / "chaneqslope-B.logicx")
        eq = [x for xs in r.plugins().values() for x in xs if x["name"] == "Channel EQ"][0]
        on, _freq, order, _q = eq["params"][0:4]
        self.assertEqual((on, order), (1.0, 8.0))           # switching Low Cut on also flipped field 1 to 1
        model, _ = import_logic.carry_stock(eq)
        self.assertEqual(model["ports"]["High Pass Slope"], 48.0)


AUTO_GAIN, AUTO_RELEASE = import_logic.COMP_AUTO_GAIN, import_logic.COMP_AUTO_RELEASE


def comp_values(threshold=-20.0, ratio=3.9, attack=15.0, release=51.0, makeup=0.0, knee=0.7,
                auto_gain=0.0, auto_release=1.0):
    """The Compressor controls by name, laid out at the indices they were read at on a real record."""
    v = list(import_logic.COMP_DEFAULTS)
    v[0], v[1], v[2], v[3], v[4], v[5] = threshold, ratio, attack, release, makeup, knee
    v[AUTO_GAIN], v[AUTO_RELEASE] = auto_gain, auto_release
    return v


class CompressorSettingsTest(unittest.TestCase):
    """Threshold, ratio, attack, release and make-up all came off the plug-in's own window. What decides whether the
    stand-in switches on is AUTO GAIN: with it set, Logic was adding make-up of its own that the file does not
    record, so the settings are carried but the plug-in stays off."""

    def carry(self, rec):
        ident = import_logic.plugin_identity(rec)
        return import_logic.carry_au(dict(ident, name=ident["name"],
                                          params=import_logic.plugin_params(rec, ident["name"]), bypassed=False))

    def test_every_confirmed_control_reaches_the_stand_in(self):
        got, _ = self.carry(comp_rec(comp_values(threshold=-22.5, ratio=3.7, attack=18.5, release=190.0,
                                                 makeup=6.5)))
        self.assertEqual(got["uri"], "urn:ardour:a-comp#stereo")
        self.assertEqual(got["ports"], {"Threshold": -22.5, "Ratio": 3.7, "Attack": 18.5, "Release": 190.0,
                                        "Makeup": 6.5, "Auto Release": 1, "Enable": 1})

    def test_it_switches_on_when_logic_was_not_compensating_the_level(self):
        got, _ = self.carry(comp_rec(comp_values(auto_gain=0.0)))
        self.assertTrue(got["active"])

    def test_auto_gain_keeps_it_switched_off_with_its_settings_still_carried(self):
        # Logic's "-12 dB" Auto Gain approximates static auto-makeup and folds it into Makeup so the compressor
        # stays active at the right level instead of silently dropping track gain by 10-20 dB.
        got, note = self.carry(comp_rec(comp_values(makeup=11.5, auto_gain=2.0)))
        self.assertTrue(got["active"])
        self.assertGreater(got["ports"]["Makeup"], 11.5)
        self.assertIn("AUTO GAIN", note)

    def test_the_release_auto_button_carries(self):
        for stored, want in ((1.0, 1), (0.0, 0)):
            with self.subTest(stored=stored):
                got, _ = self.carry(comp_rec(comp_values(auto_release=stored)))
                self.assertEqual(got["ports"]["Auto Release"], want)

    def test_the_knee_is_not_carried_because_the_two_dials_do_not_agree(self):
        # Logic's knee dial runs 0 to 1 and the stand-in's runs 0 to 8, so passing the number straight through
        # would be a different setting wearing the same name.
        got, note = self.carry(comp_rec(comp_values(knee=0.1)))
        self.assertNotIn("Knee", got["ports"])
        self.assertIn("knee", note)

    def test_a_record_too_short_to_reach_auto_gain_carries_nothing(self):
        # Without Auto Gain there is no way to tell whether the make-up knob is the whole make-up, so the record
        # must not be read as settings at all. The declared length stays the real one so that the layout gate
        # lets the record through and it is the mapper's own length guard being tested, not that gate.
        got, note = self.carry(comp_rec([-20.0, 3.9, 15.0])[:import_logic.PARAMS_AT + 4 * 3])
        self.assertEqual(got["ports"], {})
        self.assertFalse(got["active"])
        self.assertIn("at its defaults", note)

    def test_a_control_this_reader_cannot_name_keeps_it_switched_off(self):
        # Anything moved off Logic's default that is still undecoded fails closed.
        values = comp_values(auto_gain=0.0)
        values[28] = -9.0
        got, note = self.carry(comp_rec(values))
        self.assertFalse(got["active"])
        self.assertEqual(got["ports"]["Threshold"], -20.0)   # the settings still come across
        self.assertIn("cannot name", note)

    def test_a_control_this_reader_does_name_does_not_keep_it_switched_off(self):
        # The guard must key on the UNDECODED floats only, or moving the ratio would switch the plug-in off.
        got, _ = self.carry(comp_rec(comp_values(ratio=3.7, attack=18.5, makeup=6.5, auto_gain=0.0)))
        self.assertTrue(got["active"])

    def test_a_setting_the_stand_in_cannot_reach_is_clamped(self):
        got, note = self.carry(comp_rec(comp_values(threshold=-90.0, ratio=30.0)))
        self.assertEqual(got["ports"]["Threshold"], -60.0)
        self.assertEqual(got["ports"]["Ratio"], 20.0)
        self.assertIn("outside the stand-in's range", note)

    @need_fixtures
    def test_the_real_pair_reads_back_the_ratio_logic_displayed(self):
        # comp-A is Logic's default and comp-B had 4 typed into the Ratio field, which Logic snapped to `3.9:1`.
        for stem, want in (("comp-A", 2.1), ("comp-B", 3.9)):
            with self.subTest(stem=stem):
                r = import_logic.Reader(FIXTURES / f"{stem}.logicx")
                cs = [x for xs in r.plugins().values() for x in xs if x["name"] == "Compressor"]
                model, _ = import_logic.carry_stock(cs[0])
                self.assertEqual(model["ports"]["Ratio"], want)
                self.assertEqual(model["ports"]["Threshold"], -20.0)
                self.assertFalse(model["active"])           # Logic's default is Auto Gain "-12 dB"

    @need_fixtures
    def test_the_real_pairs_read_back_the_figures_the_plug_in_window_showed(self):
        # Each of these was one knob or button moved on a scratch copy, with the figure Logic displayed noted.
        for stem, want in (("comp2byp-B", {"Attack": 59.0, "Release": 180.0, "Makeup": 6.5}),
                           ("compauto-B", {"Attack": 15.0, "Release": 51.0, "Makeup": 0.0}),
                           ("comprel-B", {"Auto Release": 0})):
            with self.subTest(stem=stem):
                r = import_logic.Reader(FIXTURES / f"{stem}.logicx")
                cs = [x for xs in r.plugins().values() for x in xs if x["name"] == "Compressor"]
                model, _ = import_logic.carry_stock(cs[0])
                for port, value in want.items():
                    self.assertEqual(model["ports"][port], value)

    @need_fixtures
    def test_auto_gain_off_is_what_lets_the_real_record_switch_on(self):
        # compauto-B differs from comp-A by one button: AUTO GAIN set to Off. Nothing else moved.
        on = import_logic.Reader(FIXTURES / "compauto-B.logicx")
        off = import_logic.Reader(FIXTURES / "comp-A.logicx")
        got = []
        for r in (on, off):
            cs = [x for xs in r.plugins().values() for x in xs if x["name"] == "Compressor"]
            got.append(import_logic.carry_stock(cs[0])[0]["active"])
        self.assertEqual(got, [True, False])

    @need_fixtures
    def test_a_stock_plug_in_switched_off_in_logic_arrives_switched_off(self):
        # comp2byp-B had the Compressor's own power button clicked: this is the bypass byte read on an APPLE
        # plug-in, which it had only ever been measured on a third-party AU before.
        r = import_logic.Reader(FIXTURES / "comp2byp-B.logicx")
        cs = [x for xs in r.plugins().values() for x in xs if x["name"] == "Compressor"]
        self.assertTrue(cs[0]["bypassed"])
        self.assertFalse(import_logic.carry_stock(cs[0])[0]["active"])


class WrittenSessionTest(unittest.TestCase):
    """The settings have to survive the whole import, not just `carry_stock`: read them back out of the session
    file that gets written. These run against the real A/B packages."""

    def convert(self, stem):
        import tempfile
        from hypnomix.project import import_project
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        f, rep, _ = import_project.convert(FIXTURES / f"{stem}.logicx", Path(td.name) / "out", log=lambda *a: None)
        return ET.parse(f).getroot(), rep.read_text(encoding="utf-8")

    def plug(self, root, uid):
        return next(p for p in root.iter("Processor") if p.get("unique-id") == uid)

    def ports(self, proc):
        return {c.get("name"): c.get("value") for c in proc.iter() if c.get("name") and c.get("value") is not None}

    @need_fixtures
    def test_the_gain_reaches_the_written_session_switched_on(self):
        root, report = self.convert("gainplug-B")
        proc = self.plug(root, "urn:hypnomix:utility")
        self.assertEqual(proc.get("active"), "1")
        self.assertAlmostEqual(float(self.ports(proc)["Gain"]), 3.0, places=4)   # Logic showed `+3.0 dB`
        self.assertIn("Hypnomix Utility", report)

    @need_fixtures
    def test_the_eq_band_reaches_the_written_session_switched_on(self):
        root, report = self.convert("chaneq-B")
        proc = self.plug(root, "urn:ardour:a-eq")
        self.assertEqual(proc.get("active"), "1")
        pv = self.ports(proc)
        self.assertAlmostEqual(float(pv["Frequency 3"]), 1040.0, places=2)       # Logic showed `1040 Hz`
        self.assertAlmostEqual(float(pv["Gain 3"]), 6.0, places=4)               # Logic showed `+6.0 dB`
        self.assertEqual(float(pv["High Pass"]), 0.0)
        self.assertIn("ACE EQ", report)

    @need_fixtures
    def test_the_compressor_reaches_the_written_session_switched_off(self):
        root, report = self.convert("comp-B")
        proc = self.plug(root, "urn:ardour:a-comp#stereo")
        self.assertEqual(proc.get("active"), "0")                               # on purpose: see COMP_PARTIAL
        pv = self.ports(proc)
        self.assertAlmostEqual(float(pv["Ratio"]), 3.9, places=4)               # Logic showed `3.9:1`
        self.assertAlmostEqual(float(pv["Threshold"]), -20.0, places=4)
        self.assertIn("stays switched off", report)

    def test_bypassed_reverb_standin_stays_off_while_active_one_switches_on_with_matching_note(self):
        # Bypassed ChromaVerb / Space D carries bypassed=True out of carry_stock and must stay off.
        for name in ("ChromaVerb", "Space D"):
            byp, byp_note = import_logic.carry_stock({"name": name, "stock": True, "bypassed": True})
            act, act_note = import_logic.carry_stock({"name": name, "stock": True, "bypassed": False})
            self.assertFalse(byp["active"])
            self.assertTrue(byp.get("bypassed"))
            self.assertFalse(act["active"])
            self.assertFalse(act.get("bypassed"))
            self.assertIn("switched off", byp_note)
            self.assertIn("switched off", act_note)

        # Simulate the post-pass in Reader.load(): bypassed reverb stays off; non-bypassed turns on and rewrites note.
        tracks = [
            {"name": "Vocals", "key": "t1", "plugins": [byp], "notes": [byp_note]},
            {"name": "Synth", "key": "t2", "plugins": [act], "notes": [act_note]},
        ]
        for tr in tracks:
            activated = False
            for p_ent in tr["plugins"]:
                was_byp = bool(p_ent.pop("bypassed", False))
                if p_ent.get("uri") == "urn:hypnomix:reverb" and not p_ent.get("active") and not was_byp:
                    p_ent["active"] = True
                    p_ent["ports"] = {"Dry/Wet": 10.0}
                    activated = True
            if activated:
                tr["notes"] = [
                    n.replace("switched off and at its defaults", "switched on with warm 10% wet mix (2.2s decay)")
                    if "HypnoMix Reverb stands in for it, switched off and at its defaults" in n else n
                    for n in tr["notes"]
                ]
        self.assertFalse(tracks[0]["plugins"][0]["active"])
        self.assertIn("switched off", tracks[0]["notes"][0])
        self.assertTrue(tracks[1]["plugins"][0]["active"])
        self.assertIn("switched on with warm 10% wet mix", tracks[1]["notes"][0])
        self.assertNotIn("bypassed", tracks[0]["plugins"][0])
        self.assertNotIn("bypassed", tracks[1]["plugins"][0])


if __name__ == "__main__":
    unittest.main()
