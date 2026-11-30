import io
import json
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from hypnomix.app import device as D
from hypnomix.app import entrancerdevice as ED


def _write_fake_template(path: Path) -> Path:
    patch = {
        "patcher": {
            "fileversion": 1,
            "appversion": {"major": 8, "minor": 6, "revision": 0, "architecture": "x64", "modernui": 1},
            "boxes": [
                {"box": {"id": "obj-1", "maxclass": "newobj", "text": "plugin~", "numinlets": 2, "numoutlets": 2}},
                {"box": {"id": "obj-2", "maxclass": "newobj", "text": "plugout~", "numinlets": 2, "numoutlets": 2}},
            ],
            "lines": [],
        }
    }
    body = json.dumps(patch).encode("utf-8")
    head = b"ampf" + struct.pack("<I", 4) + b"aaaa" + b"meta" + struct.pack("<I", 4) + b"\x00\x00\x00\x00" + b"ptch"
    path.write_bytes(head + struct.pack("<I", len(body)) + body)
    return path


class EntrancerDeviceTests(unittest.TestCase):
    def test_build_writes_amxd_with_all_parameters_and_gen_dsp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / ED.DEVICE_NAME
            od = ED.build(out, tpl)
            self.assertEqual(od, out)
            amxd = out / "HypnoMix Entrancer.amxd"
            self.assertTrue(amxd.is_file())
            amxd_bytes = amxd.read_bytes()
            self.assertIn(b"HypnoMix Entrancer", amxd_bytes)

            _, patch = D.read_amxd(amxd)
            boxes = patch["patcher"]["boxes"]
            by_id = {b["box"]["id"]: b["box"] for b in boxes}

            # All 12 controls present with expected gen~ parameter names (including Washout & Keep Lows)
            expected_params = [
                "filter_pos", "reverb_mix", "delay_mode", "delay_div", "delay_mix", "washout",
                "phaser_mix", "width_mod", "pump_depth", "warmth", "wet", "keep_lows",
            ]
            for param in expected_params:
                self.assertIn(f"c-{param}", by_id)
                self.assertIn(f"c-{param}-p", by_id)
                self.assertEqual(by_id[f"c-{param}-p"]["text"], f"prepend {param}")

            # gen~ codebox contains every Param, idle bypass, and denormal flush
            gen_box = by_id["e-gen"]
            code_boxes = [b["box"] for b in gen_box["patcher"]["boxes"] if b["box"].get("maxclass") == "codebox"]
            self.assertEqual(len(code_boxes), 1)
            code = code_boxes[0]["code"]
            for param in expected_params:
                self.assertIn(f"Param {param}(", code)
            self.assertIn("if (idle)", code)
            self.assertIn("1e-30", code)

    def test_both_name_lookup(self):
        self.assertTrue(ED.is_entrancer_device("HypnoMix Entrancer"))
        self.assertTrue(ED.is_entrancer_device("Hypnomix Entrancer"))
        self.assertTrue(ED.is_entrancer_device("HypnoMix Entrancer.amxd"))
        self.assertTrue(ED.is_entrancer_device("Hypnomix Entrancer.amxd"))
        self.assertFalse(ED.is_entrancer_device("Entrancer"))
        self.assertFalse(ED.is_entrancer_device("Other Device"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib_old = root / "lib_old"
            old_amxd = lib_old / "Presets" / "Audio Effects" / "Max Audio Effect" / ED.OLD_DEVICE_NAME / ED.OLD_DEVICE_FILE
            old_amxd.parent.mkdir(parents=True)
            old_amxd.write_bytes(b"old")
            self.assertTrue(os.path.samefile(ED.find_entrancer_device(lib_old), old_amxd))

            lib_new = root / "lib_new"
            new_amxd = lib_new / "Presets" / "Audio Effects" / "Max Audio Effect" / ED.DEVICE_NAME / ED.DEVICE_FILE
            new_amxd.parent.mkdir(parents=True)
            new_amxd.write_bytes(b"new")
            self.assertTrue(os.path.samefile(ED.find_entrancer_device(lib_new), new_amxd))

    def test_case_insensitive_folder_renames_in_place_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            parent = root / "Max Audio Effect"
            old_dir = parent / ED.OLD_DEVICE_NAME
            old_dir.mkdir(parents=True)
            old_amxd = old_dir / ED.OLD_DEVICE_FILE
            old_amxd.write_bytes(b"legacy")

            new_dir = parent / ED.DEVICE_NAME
            fs_case_insensitive = new_dir.exists() and os.path.samefile(old_dir, new_dir)
            if not fs_case_insensitive:
                with mock.patch.object(ED, "_same_path", return_value=True):
                    ED.build(new_dir, tpl)
                self.assertTrue((new_dir / ED.DEVICE_FILE).is_file())
                return

            ED.build(new_dir, tpl)
            entries = os.listdir(parent)
            self.assertIn(ED.DEVICE_NAME, entries)
            file_entries = os.listdir(new_dir)
            self.assertIn(ED.DEVICE_FILE, file_entries)

    def test_case_sensitive_keeps_old_copy_and_prints_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            lib = root / "User Library"
            mae = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
            old_dir = mae / ED.OLD_DEVICE_NAME
            old_dir.mkdir(parents=True)
            old_amxd = old_dir / ED.OLD_DEVICE_FILE
            old_amxd.write_bytes(b"legacy-set-device")

            with mock.patch.object(ED, "_same_path", return_value=False), \
                 mock.patch("hypnomix.install.user_library", return_value=lib), \
                 mock.patch.object(sys, "argv", ["hypnomix entrancerdevice", "--template", str(tpl)]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    ED.main()
            out = buf.getvalue()
            self.assertIn("HypnoMix Entrancer.amxd", out)
            self.assertIn("so saved Live sets still open", out)
            self.assertTrue(old_dir.exists())
            self.assertTrue(old_amxd.exists())

    def test_missing_template_does_not_mutate_legacy_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "User Library"
            mae = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
            old_dir = mae / ED.OLD_DEVICE_NAME
            old_dir.mkdir(parents=True)
            with mock.patch("hypnomix.install.user_library", return_value=lib), \
                 mock.patch.object(sys, "argv", ["hypnomix entrancerdevice", "--template", str(root / "missing.amxd")]):
                with self.assertRaises(SystemExit):
                    ED.main()
            self.assertIn(ED.OLD_DEVICE_NAME, os.listdir(mae))

    def test_cli_registers_entrancerdevice(self):
        from hypnomix import cli
        self.assertIn("entrancerdevice", cli.COMMANDS)
        self.assertEqual(cli.COMMANDS["entrancerdevice"][0], "hypnomix.app.entrancerdevice")


if __name__ == "__main__":
    unittest.main()
