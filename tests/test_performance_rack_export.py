"""Unit tests for the Live Performance Rack (.adg) exporter and upgraded HypnoMix Entrancer (.amxd)."""
import gzip
import io
import json
import re
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path

from hypnomix.app import device as D
from hypnomix.app import entrancerdevice as ED
from hypnomix.app import performance_rack_export as PRE
from tests.test_entrancer_plugins import _gen_block_scope_leaks
from tests.test_repo_rules import home_paths_in

EXPECTED_MACROS = [
    "DJ Filter",
    "Filter Wet",
    "Resonance",
    "LFO Drift",
    "Washout",
    "Reverb Mix",
    "Reverb Size",
    "Shimmer",
    "Delay Mix",
    "Delay FB",
    "Phaser",
    "Stereo Width",
    "Pump 1/4",
    "Saturation",
    "Distortion",
    "Dry/Wet",
]

EXPECTED_VARIATIONS = [
    "Clean Flat (Reset)",
    "Trance Drift",
    "Euphoric Shimmer",
    "Deep House Warm",
    "Berlin Warehouse",
    "Dub Echo Wash",
    "Velvet Shoegaze",
]


class TestPerformanceRackAdgExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adg_bytes = PRE.build_performance_rack_adg()
        cls.xml_text = gzip.decompress(cls.adg_bytes).decode("utf-8")
        cls.root = ET.fromstring(cls.xml_text)
        cls.gdp = cls.root.find("GroupDevicePreset")
        cls.grp = cls.gdp.find("Device/AudioEffectGroupDevice")

    def test_adg_is_valid_gzip_and_live_group_device_preset_xml(self):
        self.assertEqual(self.adg_bytes[:2], b"\x1f\x8b")
        self.assertTrue(self.xml_text.startswith('<?xml version="1.0" encoding="UTF-8"?>'))
        self.assertEqual(self.root.tag, "Ableton")
        self.assertEqual(self.root.attrib.get("MajorVersion"), "5")
        self.assertIsNotNone(self.gdp)
        self.assertIsNotNone(self.grp)
        self.assertEqual(self.grp.find("UserName").attrib.get("Value"), "HypnoMix Performance Rack")
        self.assertEqual(self.grp.find("NumVisibleMacroControls").attrib.get("Value"), "16")
        self.assertEqual(self.grp.find("AreMacroControlsVisible").attrib.get("Value"), "true")
        self.assertEqual(self.grp.find("AreMacroVariationsControlsVisible").attrib.get("Value"), "true")
        self.assertEqual(home_paths_in(self.xml_text), [])

    def test_all_16_macros_and_filter_wet_default_70_percent(self):
        names = [self.grp.find(f"MacroDisplayNames.{i}").attrib["Value"] for i in range(16)]
        self.assertEqual(names, EXPECTED_MACROS)

        for i in range(16):
            mc = self.grp.find(f"MacroControls.{i}")
            md = self.grp.find(f"MacroDefaults.{i}")
            col = self.grp.find(f"MacroColor.{i}")
            self.assertIsNotNone(mc)
            self.assertIsNotNone(md)
            self.assertIsNotNone(col)
            val = float(mc.find("Manual").attrib["Value"])
            dval = float(md.attrib["Value"])
            self.assertAlmostEqual(val, dval, places=4)
            self.assertGreaterEqual(val, 0.0)
            self.assertLessEqual(val, 127.0)

        # DJ Filter defaults to center (63.5 = 50% -> 0% bipolar flat)
        self.assertAlmostEqual(float(self.grp.find("MacroDefaults.0").attrib["Value"]), 63.5, places=3)
        # Filter Wet defaults to 70% (0.70 * 127 = 88.9)
        filter_wet_val = float(self.grp.find("MacroDefaults.1").attrib["Value"])
        self.assertAlmostEqual(filter_wet_val / 127.0, 0.70, places=3)

    def test_macro_variations_presets_and_clean_flat_reset(self):
        snaps = self.grp.findall("MacroVariations/MacroSnapshots/MacroSnapshot")
        snap_names = [s.find("SnapshotName").attrib["Value"] for s in snaps]
        self.assertEqual(snap_names, EXPECTED_VARIATIONS)

        clean_snap = snaps[0]
        self.assertEqual(clean_snap.find("SnapshotName").attrib["Value"], "Clean Flat (Reset)")
        self.assertAlmostEqual(float(clean_snap.find("MacroValues.0").attrib["Value"]), 63.5, places=3)
        self.assertAlmostEqual(float(clean_snap.find("MacroValues.1").attrib["Value"]) / 127.0, 0.70, places=3)

        for snap in snaps:
            for i in range(16):
                has_val = snap.find(f"MacroHasValue.{i}").attrib["Value"]
                val = float(snap.find(f"MacroValues.{i}").attrib["Value"])
                self.assertEqual(has_val, "true")
                self.assertGreaterEqual(val, 0.0)
                self.assertLessEqual(val, 127.0)

    def test_child_stock_devices_and_all_16_outer_macros_mapped(self):
        branches = self.gdp.findall("BranchPresets/AudioEffectBranchPreset")
        self.assertEqual(len(branches), 2)
        wet_branch, dry_branch = branches[0], branches[1]
        self.assertEqual(wet_branch.find("Name").attrib["Value"], "Performance FX")
        self.assertEqual(dry_branch.find("Name").attrib["Value"], "Dry")

        # Collect all stock device tags across outer and nested DJ filter branches
        device_tags = {el.tag for el in self.gdp.findall(".//AbletonDevicePreset/Device/*")}
        for expected_tag in (
            "FilterEQ3",
            "AutoFilter",
            "Saturator",
            "Overdrive",
            "PhaserNew",
            "StereoGain",
            "Delay",
            "Hybrid",
            "Reverb",
            "Compressor2",
            "AutoPan",
            "AudioBranchMixerDevice",
        ):
            self.assertIn(expected_tag, device_tags)

        # Verify every outer Macro 0..15 is mapped via KeyMidi (Channel 16, NoteOrController 0..15)
        outer_mapped = set()
        cs_km = self.grp.find("ChainSelector/KeyMidi/NoteOrController")
        if cs_km is not None:
            outer_mapped.add(int(cs_km.attrib["Value"]))

        for child in wet_branch.find("DevicePresets"):
            if child.tag == "GroupDevicePreset":
                inner_grp = child.find("Device/AudioEffectGroupDevice")
                for m_i in range(16):
                    km = inner_grp.find(f"MacroControls.{m_i}/KeyMidi/NoteOrController")
                    if km is not None:
                        outer_mapped.add(int(km.attrib["Value"]))
            elif child.tag == "AbletonDevicePreset":
                for km in child.findall(".//KeyMidi"):
                    self.assertEqual(km.find("Channel").attrib["Value"], "16")
                    outer_mapped.add(int(km.find("NoteOrController").attrib["Value"]))

        self.assertEqual(outer_mapped, set(range(16)))


class TestUpgradedEntrancerAmxdAndInstaller(unittest.TestCase):
    def test_amxd_binary_header_controls_presets_and_gen_dsp(self):
        raw = ED.build_amxd_bytes()
        self.assertEqual(raw[:4], b"ampf")
        self.assertIn(b"ptch", raw[:64])
        ptch_idx = raw.index(b"ptch")
        body_len = struct.unpack_from("<I", raw, ptch_idx + 4)[0]
        self.assertEqual(ptch_idx + 8 + body_len, len(raw))
        patch = json.loads(raw[ptch_idx + 8:ptch_idx + 8 + body_len].rstrip(b"\x00").decode("utf-8"))

        boxes = {b["box"]["id"]: b["box"] for b in patch["patcher"]["boxes"]}
        # Filter Wet slider defaults to 70%
        fwet_val = boxes["c-filter_wet"]["saved_attribute_attributes"]["valueof"]
        self.assertEqual(fwet_val["parameter_initial"], [70.0])

        # Master Preset menu + per-effect mode menus + 3-band isolator & kills present
        for cid in (
            "c-master_preset", "c-filter_pos", "c-filter_wet", "c-filter_res", "c-filter_drift", "c-filter_mode",
            "c-reverb_mix", "c-reverb_size", "c-reverb_mode", "c-shimmer", "c-shimmer_mode",
            "c-delay_mix", "c-delay_fb", "c-delay_mode", "c-delay_div",
            "c-phaser_mix", "c-phaser_stages", "c-width_mod", "c-pump_depth", "c-pump_rate",
            "c-saturation", "c-sat_mode", "c-distortion", "c-dist_mode",
            "c-washout", "c-iso_low", "c-iso_mid", "c-iso_high",
            "c-kill_low", "c-kill_mid", "c-kill_high", "c-keep_lows", "c-drop", "c-wet",
        ):
            self.assertIn(cid, boxes)

        preset_enum = boxes["c-master_preset"]["saved_attribute_attributes"]["valueof"]["parameter_enum"]
        for vname in EXPECTED_VARIATIONS:
            self.assertIn(vname, preset_enum)

        # Native MSP DSP checks: ZERO gen~ boxes, Unfold Chain + Reset buttons present
        self.assertNotIn("e-gen", boxes)
        for bx in boxes.values():
            self.assertNotIn("gen~", str(bx.get("text", "")))
        self.assertIn("e-unfold", boxes)
        self.assertIn("e-reset", boxes)
        self.assertIn("e-chain-js", boxes)

        # Reference math spec checks remain clean
        code = ED.gen_code()
        self.assertIn("Param filter_wet(0.7, min=0, max=1);", code)
        self.assertIn("20000 * pow(24 / 20000", code)
        self.assertIn("20 * pow(6800 / 20", code)
        self.assertEqual(_gen_block_scope_leaks(code), set())

    def test_install_performance_rack_writes_adgs_and_subfolder_amxd_without_bare_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            lib = Path(td) / "User Library"
            m4l = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
            m4l.mkdir(parents=True)
            stale_bare = m4l / "HypnoMix Entrancer.amxd"
            stale_bare.write_bytes(b"stale")

            buf = io.StringIO()
            with redirect_stdout(buf):
                paths = PRE.main(["--out", str(lib)])

            expected_adg = lib / "Presets" / "Audio Effects" / "Audio Effect Rack" / "HypnoMix Performance Rack.adg"
            expected_entrancer_adg = lib / "Presets" / "Audio Effects" / "Audio Effect Rack" / "HypnoMix Entrancer Rack.adg"
            expected_amxd = m4l / "HypnoMix Entrancer" / "HypnoMix Entrancer.amxd"
            expected_js = m4l / "HypnoMix Entrancer" / ED.CHAIN_JS_FILE
            self.assertEqual(paths["adg"], expected_adg)
            self.assertEqual(paths["entrancer_adg"], expected_entrancer_adg)
            self.assertEqual(paths["amxd"], expected_amxd)
            self.assertEqual(paths["js"], expected_js)
            self.assertTrue(expected_adg.is_file())
            self.assertTrue(expected_entrancer_adg.is_file())
            self.assertTrue(expected_amxd.is_file())
            self.assertTrue(expected_js.is_file())
            self.assertFalse(stale_bare.exists(), "stale bare .amxd outside subfolder must be removed")

            # Validate installed files decompress/parse cleanly
            root = ET.fromstring(gzip.decompress(expected_adg.read_bytes()))
            self.assertEqual(root.tag, "Ableton")
            root2 = ET.fromstring(gzip.decompress(expected_entrancer_adg.read_bytes()))
            self.assertEqual(root2.find("GroupDevicePreset/Device/AudioEffectGroupDevice/UserName").attrib["Value"],
                             "HypnoMix Entrancer Rack")
            head, patch = D.read_amxd(expected_amxd)
            self.assertTrue(head.startswith(b"ampf"))
            self.assertEqual(patch["patcher"]["devicewidth"], float(ED.W))


if __name__ == "__main__":
    unittest.main()
