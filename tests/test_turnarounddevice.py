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

from hypnomix.app import turnarounddevice as TD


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


class TurnaroundDeviceTests(unittest.TestCase):
    def test_build_writes_new_name_and_lowercase_js(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / TD.DEVICE_NAME
            od = TD.build(out, tpl)
            self.assertEqual(od, out)
            amxd = out / "HypnoMix Turnaround.amxd"
            js = out / "hypnomix_turnaround.js"
            self.assertTrue(amxd.is_file())
            self.assertTrue(js.is_file())
            js_text = js.read_text(encoding="utf-8")
            self.assertIn("HypnoMix Turnaround", js_text)
            amxd_bytes = amxd.read_bytes()
            self.assertIn(b"HypnoMix Turnaround", amxd_bytes)
            self.assertIn(b"hypnomix_turnaround.js", amxd_bytes)

    def test_both_name_lookup(self):
        self.assertTrue(TD.is_turnaround_device("HypnoMix Turnaround"))
        self.assertTrue(TD.is_turnaround_device("Hypnomix Turnaround"))
        self.assertTrue(TD.is_turnaround_device("HypnoMix Turnaround.amxd"))
        self.assertTrue(TD.is_turnaround_device("Hypnomix Turnaround.amxd"))
        self.assertFalse(TD.is_turnaround_device("Turnaround"))
        self.assertFalse(TD.is_turnaround_device("Other Device"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Legacy name in User Library
            lib_old = root / "lib_old"
            old_amxd = lib_old / "Presets" / "Audio Effects" / "Max Audio Effect" / TD.OLD_DEVICE_NAME / TD.OLD_DEVICE_FILE
            old_amxd.parent.mkdir(parents=True)
            old_amxd.write_bytes(b"old")
            self.assertTrue(os.path.samefile(TD.find_turnaround_device(lib_old), old_amxd))

            # New name in User Library
            lib_new = root / "lib_new"
            new_amxd = lib_new / "Presets" / "Audio Effects" / "Max Audio Effect" / TD.DEVICE_NAME / TD.DEVICE_FILE
            new_amxd.parent.mkdir(parents=True)
            new_amxd.write_bytes(b"new")
            self.assertTrue(os.path.samefile(TD.find_turnaround_device(lib_new), new_amxd))

    def test_case_insensitive_folder_renames_in_place_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            parent = root / "Max Audio Effect"
            old_dir = parent / TD.OLD_DEVICE_NAME
            old_dir.mkdir(parents=True)
            old_amxd = old_dir / TD.OLD_DEVICE_FILE
            old_amxd.write_bytes(b"legacy")

            new_dir = parent / TD.DEVICE_NAME
            fs_case_insensitive = new_dir.exists() and os.path.samefile(old_dir, new_dir)
            if not fs_case_insensitive:
                # Simulate a case-insensitive filesystem on a case-sensitive host
                with mock.patch.object(TD, "_same_path", return_value=True):
                    TD.build(new_dir, tpl)
                self.assertTrue((new_dir / TD.DEVICE_FILE).is_file())
                return

            # Native case-insensitive FS (e.g. macOS default APFS)
            TD.build(new_dir, tpl)
            entries = os.listdir(parent)
            self.assertIn(TD.DEVICE_NAME, entries)
            file_entries = os.listdir(new_dir)
            self.assertIn(TD.DEVICE_FILE, file_entries)
            self.assertIn(TD.JS_FILE, file_entries)

    def test_case_sensitive_keeps_old_copy_and_prints_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            lib = root / "User Library"
            mae = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
            old_dir = mae / TD.OLD_DEVICE_NAME
            old_dir.mkdir(parents=True)
            old_amxd = old_dir / TD.OLD_DEVICE_FILE
            old_amxd.write_bytes(b"legacy-set-device")

            # Force case-sensitive branch even when running on macOS
            with mock.patch.object(TD, "_same_path", return_value=False), \
                 mock.patch("hypnomix.install.user_library", return_value=lib), \
                 mock.patch.object(sys, "argv", ["hypnomix turnarounddevice", "--template", str(tpl)]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    TD.main()
            out = buf.getvalue()
            self.assertIn("HypnoMix Turnaround.amxd", out)
            self.assertIn("so saved Live sets still open", out)
            self.assertTrue(old_dir.exists())
            self.assertTrue(old_amxd.exists())

    def test_missing_template_does_not_mutate_legacy_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "User Library"
            mae = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
            old_dir = mae / TD.OLD_DEVICE_NAME
            old_dir.mkdir(parents=True)
            with mock.patch("hypnomix.install.user_library", return_value=lib), \
                 mock.patch.object(sys, "argv", ["hypnomix turnarounddevice", "--template", str(root / "missing.amxd")]):
                with self.assertRaises(SystemExit):
                    TD.main()
            self.assertIn(TD.OLD_DEVICE_NAME, os.listdir(mae))


if __name__ == "__main__":
    unittest.main()
