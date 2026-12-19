"""als2ardour / import: an installed third-party VST3 or AU plug-in is carried as the same plug-in on the same track, in
its place in the chain, with its saved state (a VST3 as the engine's chunk, an AU as its property list); a plug-in that is
not installed (or a VST2) stays in the report's "rebuild by hand" list; a device switched off comes across inactive."""
import base64
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from tests import _isolate  # noqa: F401  (the test home)
from hypnomix.project import als_devices as AD
from hypnomix.project import als_plugins as AP
from tests.test_als2ardour import make_set
from tests.test_als_devices import A_TRACK, eq8, band, m

PLIST = (b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
         b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<dict>\n\t<key>name</key>\n'
         b'\t<string>Warm</string>\n\t<key>data</key>\n\t<data>\n\tAAEC\n\t</data>\n</dict>\n</plist>\n')
CID = "ABCDEF0123456789ABCDEF0123456789"
FIELDS = "".join(f'<Fields.{i} Value="{int(CID[8 * i:8 * i + 8], 16) - (1 << 32 if int(CID[8 * i], 16) > 7 else 0)}"/>'
                 for i in range(4))


def au_device(on=True, buf=PLIST, sub="NECZ"):
    code = lambda s: int.from_bytes(s.encode("mac_roman"), "big")
    return (f'<AuPluginDevice Id="3"><On><Manual Value="{"true" if on else "false"}"/><AutomationTarget Id="900"/></On>'
            f'<PluginDesc><AuPluginInfo Id="0"><ComponentType Value="{code("aufx")}"/>'
            f'<ComponentSubType Value="{code(sub)}"/><ComponentManufacturer Value="{code("Vend")}"/>'
            f'<Name Value="Sweet EQ"/><Manufacturer Value="Vendor"/><Preset><AuPreset Id="0"><Buffer>'
            f'{buf.hex().upper()}</Buffer></AuPreset></Preset></AuPluginInfo></PluginDesc></AuPluginDevice>')


def vst3_device(on=True, comp=b"COMPSTATE", cont=b"CTRL"):
    return (f'<PluginDevice Id="4"><On><Manual Value="{"true" if on else "false"}"/><AutomationTarget Id="901"/></On>'
            f'<PluginDesc><Vst3PluginInfo Id="0"><Name Value="Big Verb"/><Uid>{FIELDS}</Uid><DeviceType Value="0"/>'
            f'<Preset><Vst3Preset Id="0"><ProcessorState>{comp.hex()}</ProcessorState>'
            f'<ControllerState>{cont.hex()}</ControllerState></Vst3Preset></Preset></Vst3PluginInfo></PluginDesc>'
            f'</PluginDevice>')


VST2 = ('<PluginDevice Id="5"><On><Manual Value="true"/></On><PluginDesc><VstPluginInfo Id="0">'
        '<PlugName Value="Old Comp"/></VstPluginInfo></PluginDesc></PluginDevice>')


def installed(au=True, vst3=True):
    au_hit = (lambda codes: "/Library/Audio/Plug-Ins/Components/Sweet.component") if au else (lambda codes: None)
    v3_hit = (lambda cid, name: ("/Library/Audio/Plug-Ins/VST3/Big.vst3", "class id")) if vst3 else \
        (lambda cid, name: None)
    return mock.patch.multiple(AP, au_installed=au_hit, vst3_installed=v3_hit)


def convert(devs, **inst):
    from hypnomix.project import als2ardour as A
    td = tempfile.TemporaryDirectory()
    d = Path(td.name)
    als = make_set(d, extra=A_TRACK.format(devs=devs, path=d / "vox.wav"))
    out = d / "Demo (HypnoMix)"
    with installed(**inst):
        A.convert(als, out, log=lambda *x: None)
    sess = next(out.glob("*.ardour"))
    rep = (out / "IMPORT-REPORT.md").read_text(encoding="utf-8")
    rt = next(r for r in ET.parse(sess).getroot().iter("Route") if r.get("name") == "Extra")
    return td, rt, rep


def plugins(rt):
    return [p for p in rt.findall("Processor") if p.get("type") in ("vst3", "audiounit")]


class PluginCarry(unittest.TestCase):
    def test_vst3_is_carried_with_the_engines_chunk(self):
        td, rt, rep = convert(vst3_device())
        with td:
            (p,) = plugins(rt)
            self.assertEqual((p.get("name"), p.get("unique-id"), p.get("active")), ("Big Verb", CID, "1"))
            raw = base64.b64decode(p.find("vst3/chunk").text)
            self.assertEqual(raw[:4], b"VST3")
            self.assertEqual(struct.unpack("<i", raw[4:8])[0], 1)
            self.assertEqual(raw[8:40].decode(), CID)
            off = struct.unpack("<q", raw[40:48])[0]
            self.assertEqual(raw[48:off], b"COMPSTATECTRL")
            self.assertEqual(raw[off:off + 4], b"List")
            self.assertEqual(struct.unpack("<i", raw[off + 4:off + 8])[0], 2)
            e1 = raw[off + 8:off + 28]
            self.assertEqual((e1[:4], struct.unpack("<qq", e1[4:])), (b"Comp", (48, 9)))
            e2 = raw[off + 28:off + 48]
            self.assertEqual((e2[:4], struct.unpack("<qq", e2[4:])), (b"Cont", (57, 4)))
            self.assertEqual(len(raw), off + 48)
            self.assertIn("## Plug-ins carried", rep)
            self.assertIn("Big Verb (VST) -> carried: VST3, 13 state bytes", rep)
            self.assertIn("carried: VST3, 13 state bytes", rep)

    def test_au_is_carried_with_its_property_list(self):
        td, rt, rep = convert(au_device())
        with td:
            (p,) = plugins(rt)
            self.assertEqual((p.get("type"), p.get("unique-id"), p.get("name")), ("audiounit", "aufx-NECZ-Vend", "Sweet EQ"))
            node = p.find("audiounit")
            (plist,) = list(node)                       # the plist is the first (only) child, no whitespace nodes
            self.assertEqual(plist.tag, "plist")
            self.assertEqual(plist[0].tag, "dict")
            self.assertIsNone(plist.text)
            self.assertEqual([c.text for c in plist[0]][:2], ["name", "Warm"])
            self.assertIn("carried: AU, %d state bytes" % len(PLIST), rep)

    def test_chain_order_is_kept(self):
        td, rt, rep = convert(eq8([band(0, 1, 90)]) + au_device() + vst3_device())
        with td:
            kinds = [(p.get("type"), p.get("name")) for p in rt.findall("Processor")]
            names = [n for t, n in kinds if t in ("lv2", "audiounit", "vst3")]
            self.assertEqual(names, ["ACE EQ", "Sweet EQ", "Big Verb"])
            self.assertLess([t for t, _ in kinds].index("trim"), [t for t, _ in kinds].index("lv2"))

    def test_a_missing_plugin_stays_in_the_report(self):
        td, rt, rep = convert(au_device() + vst3_device(), au=False, vst3=False)
        with td:
            self.assertEqual(plugins(rt), [])
            self.assertIn("Sweet EQ (AU, Vendor) -> NOT carried, rebuild by hand: Sweet EQ (AU aufx-NECZ-Vend) is not "
                          "installed on this computer", rep)
            self.assertIn(f"Big Verb (VST3 {CID}) is not installed", rep)

    def test_vst2_and_unreadable_state_are_not_carried(self):
        td, rt, rep = convert(VST2 + au_device(buf=b"junk"))
        with td:
            self.assertEqual(plugins(rt), [])
            self.assertIn("Old Comp is a VST2 plug-in", rep)
            self.assertIn("not a property list the engine can load", rep)

    def test_no_saved_state_loads_at_defaults(self):
        td, rt, rep = convert(au_device(buf=b"") + vst3_device(comp=b"", cont=b""))
        with td:
            a, v = plugins(rt)
            self.assertEqual(list(a.find("audiounit")), [])
            self.assertEqual(list(v.find("vst3")), [])
            self.assertIn("no saved state, defaults", rep)

    def test_a_switched_off_device_is_inactive(self):
        td, rt, rep = convert(au_device(on=False) + vst3_device(on=False))
        with td:
            self.assertEqual([p.get("active") for p in plugins(rt)], ["0", "0"])
            self.assertIn("carried switched off", rep)

    def test_plan_reads_the_codes(self):
        el = ET.fromstring(au_device())
        with installed():
            p, summary, notes = AP.plan(el)
        self.assertEqual((p.fmt, p.unique_id, p.instrument), ("AU", "aufx-NECZ-Vend", False))
        self.assertTrue(isinstance(p, AD.Plan))


if __name__ == "__main__":
    unittest.main()


class MidiInstrument(unittest.TestCase):
    def test_an_instrument_on_a_midi_track_gets_audio_outputs_and_loads(self):
        from hypnomix.project import als2ardour as A
        from tests.test_als2ardour import _mixer
        notes = "".join(f'<MidiNoteEvent Time="{b}" Duration="0.5" Velocity="100" OffVelocity="0" NoteId="{i}"/>'
                        for i, b in enumerate((0, 1)))
        inst = au_device().replace("aufx", "aumu").replace('Value="1635083896"', 'Value="1635085685"')
        midi = (f'<MidiTrack Id="30"><Name><EffectiveName Value="Synth"/></Name><Color Value="20"/>'
                f'<TrackGroupId Value="-1"/><AutomationEnvelopes><Envelopes/></AutomationEnvelopes><DeviceChain>'
                f'<MidiOutputRouting><Target Value="MidiOut/None"/></MidiOutputRouting>{_mixer(180)}'
                f'<MainSequencer><ClipTimeable><ArrangerAutomation><Events><MidiClip Id="7" Time="0">'
                f'<CurrentStart Value="0"/><CurrentEnd Value="4"/><Loop><LoopStart Value="0"/><LoopEnd Value="4"/>'
                f'<StartRelative Value="0"/><LoopOn Value="false"/></Loop><Name Value="riff"/><Disabled Value="false"/>'
                f'<Notes><KeyTracks><KeyTrack Id="0"><Notes>{notes}</Notes><MidiKey Value="60"/></KeyTrack></KeyTracks>'
                f'</Notes></MidiClip></Events></ArrangerAutomation></ClipTimeable></MainSequencer>'
                f'<DeviceChain><Devices>{inst}</Devices></DeviceChain></DeviceChain></MidiTrack>')
        with tempfile.TemporaryDirectory() as td, installed():
            d = Path(td)
            als = make_set(d, extra=midi)
            out = d / "Demo (HypnoMix)"
            A.convert(als, out, log=lambda *x: None)
            rt = next(r for r in ET.parse(next(out.glob("*.ardour"))).getroot().iter("Route") if r.get("name") == "Synth")
            (p,) = plugins(rt)
            self.assertEqual(p.get("unique-id"), "aumu-NECZ-Vend")
            outs = next(io for io in rt.findall("IO") if io.get("direction") == "Output")
            self.assertEqual(outs.get("default-type"), "audio")



class Vst3InstallCheck(unittest.TestCase):
    """Bundles without moduleinfo.json: the engine's scan cache names the class id; failing that, carried unverified."""

    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        d = Path(td.name)
        self.plug = d / "VST3"; (self.plug / "Big.vst3" / "Contents").mkdir(parents=True)
        self.cache = d / "cache"; (self.cache / "vst-arm64").mkdir(parents=True)

    def check(self):
        P, C = (str(self.plug),), (str(self.cache),)
        ix, sc, un = AP._vst3_index.__wrapped__, AP._vst3_scanned.__wrapped__, AP._vst3_unindexed.__wrapped__
        with mock.patch.multiple(AP, _vst3_index=lambda: ix(P), _vst3_scanned=lambda: sc(C),
                                 _vst3_unindexed=lambda: un(P)):
            return AP.vst3_installed(CID, "Big Verb")

    def test_engine_scan_cache(self):
        (self.cache / "vst-arm64" / "x.v3i").write_text(
            f'<VST3Cache version="3" bundle="{self.plug / "Big.vst3"}"><VST3Info uid="{CID}" name="Big Verb"/>'
            '</VST3Cache>', encoding="utf-8")
        self.assertEqual(self.check(), (str(self.plug / "Big.vst3"), "engine scan"))

    def test_unverified_when_a_bundle_has_no_moduleinfo(self):
        self.assertEqual(self.check(), (None, "unverified"))

    def test_missing_when_every_bundle_is_indexed(self):
        (self.plug / "Big.vst3" / "Contents" / "moduleinfo.json").write_text('{"Classes": [{"CID": "00"}]}', encoding="utf-8")
        self.assertIsNone(self.check())

    def test_unverified_plugin_is_carried_with_a_note(self):
        with mock.patch.object(AP, "vst3_installed", lambda cid, name: (None, "unverified")):
            p, how, notes = AP.plan(ET.fromstring(vst3_device()))
        self.assertEqual((p.fmt, p.unique_id), ("VST3", CID))
        self.assertTrue(any("moduleinfo.json" in n for n in notes))


class CrossFormatTwinFallback(unittest.TestCase):
    def test_missing_vst3_falls_back_to_vst3_by_name_or_au_twin(self):
        alt_cid = "11111111222222223333333344444444"
        with mock.patch.object(AP, "vst3_installed", lambda cid, name: ("/VST3/Big.vst3", "class id") if cid == alt_cid else None), \
                mock.patch.object(AP, "_vst3_cid_for_name", lambda name: alt_cid if name == "Big Verb" else None):
            p, _, notes = AP.plan(ET.fromstring(vst3_device()))
        self.assertEqual((p.fmt, p.unique_id), ("VST3", alt_cid))
        self.assertTrue(any("VST3 twin" in n for n in notes))

        au_codes = {"type": "aufx", "subtype": "BVRB", "manufacturer": "Vend"}
        with mock.patch.object(AP, "vst3_installed", lambda cid, name: None), \
                mock.patch.object(AP, "_vst3_cid_for_name", lambda name: None), \
                mock.patch.object(AP, "_au_by_name", lambda: {"big verb": (au_codes, "aufx-BVRB-Vend", False)}), \
                mock.patch.object(AP, "au_installed", lambda codes: "/Comp/Big.component"):
            p2, _, notes2 = AP.plan(ET.fromstring(vst3_device()))
        self.assertEqual((p2.fmt, p2.unique_id), ("AU", "aufx-BVRB-Vend"))
        self.assertTrue(any("AU twin" in n for n in notes2))

    def test_vst2_falls_back_to_installed_vst3_or_au_twin(self):
        alt_cid = "AAAABBBBCCCCDDDDEEEEFFFF00001111"
        with mock.patch.object(AP, "_vst3_cid_for_name", lambda name: alt_cid if name == "Old Comp" else None), \
                mock.patch.object(AP, "vst3_installed", lambda cid, name: ("/VST3/OldComp.vst3", "class id")):
            p, _, notes = AP.plan(ET.fromstring(VST2))
        self.assertEqual((p.fmt, p.unique_id), ("VST3", alt_cid))
        self.assertTrue(any("VST2" in n and "VST3 twin" in n for n in notes))

        au_codes = {"type": "aufx", "subtype": "OCMP", "manufacturer": "Vend"}
        with mock.patch.object(AP, "_vst3_cid_for_name", lambda name: None), \
                mock.patch.object(AP, "_au_by_name", lambda: {"old comp": (au_codes, "aufx-OCMP-Vend", False)}), \
                mock.patch.object(AP, "au_installed", lambda codes: "/Comp/OldComp.component"):
            p2, _, notes2 = AP.plan(ET.fromstring(VST2))
        self.assertEqual((p2.fmt, p2.unique_id), ("AU", "aufx-OCMP-Vend"))
        self.assertTrue(any("VST2" in n and "AU twin" in n for n in notes2))

    def test_au_missing_from_scan_cache_stays_au_with_a_rescan_note(self):
        with mock.patch.object(AP, "au_installed", lambda codes: "/Comp/Sweet.component"), \
                mock.patch.object(AP, "_au_scanned", lambda: frozenset({"aufx-Other-Vend"})):
            p, _, notes = AP.plan(ET.fromstring(au_device()))
        self.assertEqual(p.fmt, "AU")
        self.assertTrue(any("is not in HypnoDAW's plug-in list yet" in n and "rescan plug-ins" in n for n in notes), notes)

    def test_installed_au_never_downgrades_to_vst3_on_stale_au_cache(self):
        # Regression test: Equator2 (aumu-Eqt2-Roli) is installed as AU; even if not yet in _au_scanned(),
        # keep native AU with its full AU plist state instead of downgrading to VST3 twin.
        with mock.patch.object(AP, "au_installed", lambda codes: "/Comp/Equator2.component"), \
                mock.patch.object(AP, "_au_scanned", lambda: frozenset({"aufx-Other-Vend"})), \
                mock.patch.object(AP, "_vst3_twin_for_name", lambda name: "ABCDEF019182FAEB526F6C6945717432"):
            p, _, notes = AP.plan(ET.fromstring(au_device()))
        self.assertEqual(p.fmt, "AU")
        self.assertIsNotNone(p.state)
        self.assertFalse(any("VST3 twin" in n for n in notes))
