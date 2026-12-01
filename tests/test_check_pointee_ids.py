"""Shared pointee ID detection (`check.is_pointee`), validation in `check.py`, and renumbering across ALS cloners."""
import copy
import gzip
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.app import probe as P
from hypnomix.session import borrow as BR
from hypnomix.session import check as C
from hypnomix.session import colour as CL
from hypnomix.session import variations as V
from hypnomix.studio import comp as CM
from hypnomix.workflow import abset as AB


def _midi_track_xml(tid, name, base=100, extra_dev="", clip_name="Take", speaker="true", sends=1):
    """Build a Live 12 MidiTrack with ControllerTargets.N, AutomationTarget, ModulationTarget, Pointee, and PointeeId."""
    send_holders = "".join(
        f'<TrackSendHolder Id="{i}"><Send><Manual Value="0.5"/>'
        f'<MidiControllerRange><Min Value="0.0003"/></MidiControllerRange>'
        f'<AutomationTarget Id="{base + 20 + i * 2}"/>'
        f'<ModulationTarget Id="{base + 21 + i * 2}"/>'
        f'<Pointee Id="{base + 40 + i}"/>'
        f'</Send></TrackSendHolder>'
        for i in range(sends)
    )
    return (
        f'<MidiTrack Id="{tid}">'
        f'<Name><EffectiveName Value="{name}"/><UserName Value="{name}"/></Name>'
        f'<TrackGroupId Value="-1"/>'
        f'<AutomationEnvelopes><Envelopes>'
        f'<AutomationEnvelope Id="0">'
        f'<EnvelopeTarget><PointeeId Value="{base + 12}"/></EnvelopeTarget>'
        f'<Automation><Events><FloatEvent Id="0" Time="-63072000" Value="0"/></Events></Automation>'
        f'</AutomationEnvelope>'
        f'</Envelopes></AutomationEnvelopes>'
        f'<DeviceChain>'
        f'<AudioOutputRouting><Target Value="AudioOut/Main"/><UpperDisplayString Value="Main"/><LowerDisplayString Value=""/></AudioOutputRouting>'
        f'<Mixer>'
        f'<Volume><Manual Value="1"/><AutomationTarget Id="{base}"/><ModulationTarget Id="{base + 1}"/></Volume>'
        f'<Speaker><Manual Value="{speaker}"/><AutomationTarget Id="{base + 2}"/></Speaker>'
        f'<Sends>{send_holders}</Sends>'
        f'</Mixer>'
        f'<MainSequencer>'
        f'<Pointee Id="{base + 3}"/>'
        f'<ClipSlotList><ClipSlot Id="0"><ClipSlot><Value/></ClipSlot></ClipSlot></ClipSlotList>'
        f'<ClipTimeable><ArrangerAutomation><Events>'
        f'<MidiClip Id="0" Time="0"><Name Value="{clip_name}"/><CurrentStart Value="0"/><CurrentEnd Value="8"/></MidiClip>'
        f'</Events></ArrangerAutomation></ClipTimeable>'
        f'<MidiControllers>'
        f'<ControllerTargets.0 Id="{base + 10}"/>'
        f'<ControllerTargets.1 Id="{base + 11}"/>'
        f'<ControllerTargets.12 Id="{base + 12}"/>'
        f'</MidiControllers>'
        f'</MainSequencer>'
        f'<DeviceChain><Devices>{extra_dev}</Devices></DeviceChain>'
        f'</DeviceChain>'
        f'</MidiTrack>'
    )


def _set_xml(*tracks, next_pointee_id=1000, main_devs="", returns=0):
    rets = "".join(f'<ReturnTrack Id="{90 + i}"><Name><EffectiveName Value="R{i}"/></Name></ReturnTrack>' for i in range(returns))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Ableton MajorVersion="5" MinorVersion="12.0_12402" Creator="Ableton Live 12.4">'
        f'<LiveSet><NextPointeeId Value="{next_pointee_id}"/>'
        f'<Tracks>{"".join(tracks)}{rets}</Tracks>'
        '<MainTrack><Name><EffectiveName Value="Main"/></Name>'
        '<AutomationEnvelopes><Envelopes/></AutomationEnvelopes>'
        f'<DeviceChain><Mixer/><DeviceChain><Devices>{main_devs}</Devices></DeviceChain></DeviceChain>'
        '</MainTrack></LiveSet></Ableton>'
    )


def _write_als(path, root_or_xml):
    if isinstance(root_or_xml, ET.Element):
        raw = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root_or_xml, encoding="utf-8")
    else:
        raw = root_or_xml.encode("utf-8")
    with gzip.open(path, "wb") as fh:
        fh.write(raw)
    return path


def _collect_pointee_ids(root):
    return [int(e.get("Id")) for e in root.iter() if C.is_pointee(e.tag) and (e.get("Id") or "").isdigit()]


class IsPointeePredicate(unittest.TestCase):
    def test_matches_targets_indexed_targets_and_pointee(self):
        for tag in (
            "Pointee",
            "AutomationTarget",
            "ModulationTarget",
            "ControllerTargets.0",
            "ControllerTargets.12",
            "ControllerTargets.127",
            "ModulationTargets.3",
            "MacroControlTarget",
            "ControllerTargets",
        ):
            self.assertTrue(C.is_pointee(tag), f"expected is_pointee({tag!r}) to be True")

    def test_rejects_non_pointee_tags(self):
        for tag in (
            "",
            "AudioTrack",
            "MidiTrack",
            "PointeeId",
            "NextPointeeId",
            "MidiControllers",
            "ControllerTargetName",
            "ControllerTargets.abc",
            "TargetGroup",
        ):
            self.assertFalse(C.is_pointee(tag), f"expected is_pointee({tag!r}) to be False")


class CheckPointeeValidation(unittest.TestCase):
    def test_clean_midi_set_with_controller_targets_passes(self):
        with tempfile.TemporaryDirectory() as td:
            als = _write_als(Path(td) / "clean.als", _set_xml(_midi_track_xml(1, "Pad", base=100), next_pointee_id=500))
            err, _, facts = C.check(als)
            self.assertEqual(err, [], err)
            self.assertEqual(facts["targets"], len(_collect_pointee_ids(ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100), next_pointee_id=500)))))

    def test_duplicate_controller_targets_id_is_rejected(self):
        # Two MidiTracks sharing ControllerTargets.12 Id=112
        t1 = _midi_track_xml(1, "Pad 1", base=100)
        t2 = _midi_track_xml(2, "Pad 2", base=200).replace('ControllerTargets.12 Id="212"', 'ControllerTargets.12 Id="112"')
        with tempfile.TemporaryDirectory() as td:
            als = _write_als(Path(td) / "dup_ct.als", _set_xml(t1, t2, next_pointee_id=500))
            err, _, _ = C.check(als)
            self.assertTrue(any("duplicate" in e and "112" in e for e in err), err)
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.session.check", str(als)],
                capture_output=True, text=True, timeout=30, encoding="utf-8",
            )
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertNotIn("structure OK", r.stdout)

    def test_cross_tag_duplicate_controller_target_and_automation_target_is_rejected(self):
        t1 = _midi_track_xml(1, "Pad", base=100).replace('ControllerTargets.12 Id="112"', 'ControllerTargets.12 Id="100"')
        with tempfile.TemporaryDirectory() as td:
            als = _write_als(Path(td) / "cross_dup.als", _set_xml(t1, next_pointee_id=500))
            err, _, _ = C.check(als)
            self.assertTrue(any("duplicate" in e and "100" in e for e in err), err)

    def test_controller_targets_id_at_or_above_next_pointee_id_is_rejected(self):
        for bad_id in (500, 501):
            t1 = _midi_track_xml(1, "Pad", base=100).replace('ControllerTargets.12 Id="112"', f'ControllerTargets.12 Id="{bad_id}"')
            with tempfile.TemporaryDirectory() as td:
                als = _write_als(Path(td) / f"high_{bad_id}.als", _set_xml(t1, next_pointee_id=500))
                err, _, _ = C.check(als)
                self.assertTrue(any("NextPointeeId" in e and str(bad_id) in e for e in err), err)


class ClonerPointeeRenumbering(unittest.TestCase):
    def _assert_set_pointees_clean(self, root, expected_min_count):
        ids = _collect_pointee_ids(root)
        self.assertGreaterEqual(len(ids), expected_min_count)
        self.assertEqual(len(ids), len(set(ids)), f"duplicate pointee ids found: {sorted(ids)}")
        npi = int(root.find(".//NextPointeeId").get("Value"))
        self.assertLess(max(ids), npi, f"max pointee id {max(ids)} is not below NextPointeeId {npi}")
        with tempfile.TemporaryDirectory() as td:
            als = _write_als(Path(td) / "cloned.als", root)
            err, _, _ = C.check(als)
            self.assertEqual(err, [], err)

    def test_abset_clones_midi_track_with_controller_targets(self):
        orig = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100, clip_name="Take A"), next_pointee_id=500))
        fixed = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100, clip_name="Take B"), next_pointee_id=500))
        ab = copy.deepcopy(orig)
        orig_ct = {e.get("Id") for e in orig.iter() if e.tag.startswith("ControllerTargets.")}
        ids = AB.Ids(ab)
        AB.build_one(ab, orig, fixed, "fix-1", ids, {})
        tracks = list(ab.find(".//LiveSet/Tracks"))
        self.assertEqual(len(tracks), 2)
        cloned = tracks[1]
        cloned_ct = {e.get("Id") for e in cloned.iter() if e.tag.startswith("ControllerTargets.")}
        self.assertEqual(len(cloned_ct), 3)
        self.assertTrue(orig_ct.isdisjoint(cloned_ct), f"ControllerTargets ids were reused: {orig_ct & cloned_ct}")
        # Internal automation envelope PointeeId remapped to cloned ControllerTargets.12 id
        new_ct12 = cloned.find(".//ControllerTargets.12").get("Id")
        self.assertEqual(cloned.find(".//AutomationEnvelope/EnvelopeTarget/PointeeId").get("Value"), new_ct12)
        self._assert_set_pointees_clean(ab, expected_min_count=18)

    def test_abset_added_midi_track_with_controller_targets(self):
        orig = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100), next_pointee_id=500))
        fixed = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100), _midi_track_xml(2, "Bass", base=100), next_pointee_id=500))
        ab = copy.deepcopy(orig)
        AB.build_one(ab, orig, fixed, "add-1", AB.Ids(ab), {})
        self.assertEqual(len(list(ab.find(".//LiveSet/Tracks"))), 2)
        self._assert_set_pointees_clean(ab, expected_min_count=18)

    def test_borrow_import_track_renumbers_controller_targets_and_cloned_sends(self):
        # Target set already uses base=100 ids AND has 2 returns (source has 1 send -> send holder cloned too)
        root = ET.fromstring(_set_xml(_midi_track_xml(1, "Existing", base=100, sends=2), next_pointee_id=500, returns=2))
        src_track = ET.fromstring(_midi_track_xml(7, "Riff", base=100, sends=1))
        orig_ct = {e.get("Id") for e in src_track.iter() if e.tag.startswith("ControllerTargets.")}
        new = BR.import_track(root, src_track, "Riff (from original)", returns_n=2)
        cloned_ct = {e.get("Id") for e in new.iter() if e.tag.startswith("ControllerTargets.")}
        self.assertEqual(len(cloned_ct), 3)
        self.assertTrue(orig_ct.isdisjoint(cloned_ct))
        self._assert_set_pointees_clean(root, expected_min_count=20)

    def test_comp_clone_comp_track_renumbers_controller_targets(self):
        root = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100), next_pointee_id=500))
        tpl = root.find(".//Tracks/MidiTrack")
        orig_ct = {e.get("Id") for e in tpl.iter() if e.tag.startswith("ControllerTargets.")}
        new, _ = CM._clone_comp_track(root, tpl, "Pad Comp")
        cloned_ct = {e.get("Id") for e in new.iter() if e.tag.startswith("ControllerTargets.")}
        self.assertEqual(len(cloned_ct), 3)
        self.assertTrue(orig_ct.isdisjoint(cloned_ct))
        new_ct12 = new.find(".//ControllerTargets.12").get("Id")
        self.assertEqual(new.find(".//AutomationEnvelope/EnvelopeTarget/PointeeId").get("Value"), new_ct12)
        self._assert_set_pointees_clean(root, expected_min_count=18)

    def test_variations_clone_track_renumbers_controller_targets(self):
        root = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100), next_pointee_id=500))
        tpl = root.find(".//Tracks/MidiTrack")
        orig_ct = {e.get("Id") for e in tpl.iter() if e.tag.startswith("ControllerTargets.")}
        new, _ = V.clone_track(root, tpl, "Pad (variation)")
        cloned_ct = {e.get("Id") for e in new.iter() if e.tag.startswith("ControllerTargets.")}
        self.assertEqual(len(cloned_ct), 3)
        self.assertTrue(orig_ct.isdisjoint(cloned_ct))
        new_ct12 = new.find(".//ControllerTargets.12").get("Id")
        self.assertEqual(new.find(".//AutomationEnvelope/EnvelopeTarget/PointeeId").get("Value"), new_ct12)
        self._assert_set_pointees_clean(root, expected_min_count=18)

    def test_probe_insert_renumbers_controller_targets_on_cloned_device_across_midi_track(self):
        probe_dev = (
            '<MxDeviceAudioEffect Id="0"><UserName Value=""/><Path Value="/x/HypnomixProbe.amxd"/>'
            '<On><AutomationTarget Id="400"/></On>'
            '<Pointee Id="401"/>'
            '<ControllerTargets.0 Id="402"/>'
            '<ControllerTargets.12 Id="403"/>'
            '<EnvelopeTarget><PointeeId Value="403"/></EnvelopeTarget>'
            '</MxDeviceAudioEffect>'
        )
        t1 = _midi_track_xml(1, "Pad 1", base=100, extra_dev=probe_dev)
        t2 = _midi_track_xml(2, "Pad 2", base=200)
        with tempfile.TemporaryDirectory() as td:
            src = _write_als(Path(td) / "Song.als", _set_xml(t1, t2, next_pointee_id=500))
            out, n = P.insert(src)
            self.assertEqual(n, 2)  # Pad 2 + Main
            root = ET.fromstring(gzip.open(out).read())
            devs = root.findall(".//MxDeviceAudioEffect")
            self.assertEqual(len(devs), 3)
            for d in devs[1:]:
                ct12 = d.find("./ControllerTargets.12").get("Id")
                self.assertNotEqual(ct12, "403")
                self.assertEqual(d.find("./EnvelopeTarget/PointeeId").get("Value"), ct12)
            self._assert_set_pointees_clean(root, expected_min_count=26)

    def test_colour_build_device_renumbers_controller_targets(self):
        root = ET.fromstring(_set_xml(_midi_track_xml(1, "Pad", base=100), next_pointee_id=500))
        tpl = ET.fromstring(
            '<Saturator Id="0"><UserName Value=""/>'
            '<On><Manual Value="false"/><AutomationTarget Id="100"/></On>'
            '<Pointee Id="101"/>'
            '<ControllerTargets.0 Id="110"/>'
            '<ControllerTargets.12 Id="112"/>'
            '<EnvelopeTarget><PointeeId Value="112"/></EnvelopeTarget>'
            '</Saturator>'
        )
        d, missing = CL.build_device(root, {"set": {}}, tpl, dev_id=0, label="colour: grit")
        self.assertEqual(missing, [])
        root.find(".//Tracks/MidiTrack/DeviceChain/DeviceChain/Devices").append(d)
        cloned_ct = {e.get("Id") for e in d.iter() if e.tag.startswith("ControllerTargets.")}
        self.assertEqual(len(cloned_ct), 2)
        self.assertTrue({"110", "112"}.isdisjoint(cloned_ct), f"ControllerTargets ids were reused: {cloned_ct}")
        new_ct12 = d.find("./ControllerTargets.12").get("Id")
        self.assertEqual(d.find("./EnvelopeTarget/PointeeId").get("Value"), new_ct12)
        self._assert_set_pointees_clean(root, expected_min_count=13)


if __name__ == "__main__":
    unittest.main()
