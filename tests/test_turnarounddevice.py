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
from hypnomix.app import turnarounddevice as TD
from hypnomix.session import turnaround_fx as TFX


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

    def test_preset_menu_patchlines_and_values_match_turnaround_fx(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / TD.DEVICE_NAME
            TD.build(out, tpl)
            _, patch = D.read_amxd(out / TD.DEVICE_FILE)
            boxes = {b["box"]["id"]: b["box"] for b in patch["patcher"]["boxes"]}
            edges = {
                (l["patchline"]["source"][0], l["patchline"]["source"][1],
                 l["patchline"]["destination"][0], l["patchline"]["destination"][1])
                for l in patch["patcher"]["lines"]
            }

            # Preset menu starts with Custom (0) + 16 named presets; native MSP (zero gen~)
            preset_box = boxes["c-preset"]
            self.assertEqual(preset_box["maxclass"], "live.menu")
            enum = preset_box["saved_attribute_attributes"]["valueof"]["parameter_enum"]
            self.assertEqual(enum, ["Custom", *TD.PRESET_LABELS])
            self.assertEqual(preset_box["saved_attribute_attributes"]["valueof"]["parameter_initial"], [0])
            self.assertNotIn("c-preset-p", boxes)
            self.assertFalse(any(str(b.get("text", "")).startswith("gen~") for b in boxes.values()))

            # Follow c-preset -> p-in-gate (gate 1 0) -> p-trig (t 1 i 0) -> p-sel (sel 1..16) -> p-msg-k -> p-unpack -> every target dial
            self.assertEqual(boxes["p-in-gate"]["text"], "gate 1 0")
            self.assertIn(("c-preset", 0, "p-in-gate", 1), edges)
            self.assertIn(("p-in-gate", 0, "p-trig", 0), edges)
            self.assertNotIn(("c-preset", 0, "p-trig", 0), edges)
            self.assertEqual(boxes["p-trig"]["text"], "t 1 i 0")
            self.assertIn(("p-trig", 2, "p-gate", 0), edges)  # close custom-revert gate before preset load
            self.assertIn(("p-trig", 1, "p-sel", 0), edges)
            self.assertIn(("p-trig", 0, "p-gate", 0), edges)  # re-open gate after preset load
            self.assertEqual(boxes["p-sel"]["text"], "sel " + " ".join(str(i) for i in range(1, 17)))

            # Initial gate open after Live parameter recall via live.thisdevice -> deferlow -> 1 -> p-in-gate & p-gate
            self.assertEqual(boxes["p-gate"]["text"], "gate 1 0")
            self.assertIn(("t-dev", 0, "p-init-defer", 0), edges)
            self.assertIn(("p-init-defer", 0, "p-init-open", 0), edges)
            self.assertIn(("p-init-open", 0, "p-in-gate", 0), edges)
            self.assertIn(("p-init-open", 0, "p-gate", 0), edges)

            # Map each p-unpack outlet index to its destination control box
            unpack_dests = {}
            for src, so, dst, di in edges:
                if src == "p-unpack" and di == 0:
                    unpack_dests[so] = dst
            self.assertEqual(len(unpack_dests), len(TD.PRESET_TARGET_PARAMS))
            for idx, param in enumerate(TD.PRESET_TARGET_PARAMS):
                self.assertEqual(unpack_dests[idx], f"c-{param}")
                # Every preset-controlled dial reverts c-preset to Custom (0) via p-gate -> set 0
                self.assertIn((f"c-{param}", 0, "p-gate", 1), edges)
            self.assertIn(("p-gate", 0, "p-custom", 0), edges)
            self.assertEqual(boxes["p-custom"]["text"], "set 0")
            self.assertIn(("p-custom", 0, "c-preset", 0), edges)

            # Verify every preset message 1..16 matches turnaround_fx.PRESETS exactly
            cycle_from_idx = {0: 4, 1: 8, 2: 16}
            where_from_idx = {0: 4, 1: 8, 2: 16, 3: 32}
            mode_from_idx = {0: "predictable", 1: "random", 2: "echo_throws"}
            for k, pname in enumerate(TD.PRESET_NAMES, 1):
                mid = f"p-msg-{k}"
                self.assertIn(("p-sel", k - 1, mid, 0), edges)
                self.assertIn((mid, 0, "p-unpack", 0), edges)
                tokens = boxes[mid]["text"].split()
                self.assertEqual(len(tokens), len(TD.PRESET_TARGET_PARAMS))
                sent = {TD.PRESET_TARGET_PARAMS[i]: float(tokens[i]) for i in range(len(tokens))}
                spec = TFX.PRESETS[pname]
                self.assertEqual(cycle_from_idx[int(sent["phrase"])], spec["cycle"])
                self.assertEqual(where_from_idx[int(sent["where"])], spec["where"])
                self.assertEqual(bool(int(sent["grow"])), bool(spec["grow"]))
                self.assertEqual(int(sent["level"]) + 1, spec["level"])
                self.assertAlmostEqual(sent["chance"], spec["chance"] * 100.0, places=2)
                self.assertAlmostEqual(sent["wet"], spec["mix"] * 100.0, places=2)
                self.assertEqual(int(sent["evolve"]), spec["evolve"])
                self.assertEqual(mode_from_idx[int(sent["mode"])], spec["mode"])
                for _, wparam, _, _ in TD.EFFECTS:
                    self.assertEqual(int(sent[wparam]), int(spec["weights"].get(wparam[2:], 0)),
                                     f"{pname}.{wparam}")

    def test_presentation_rects_do_not_overlap_and_fit_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / TD.DEVICE_NAME
            TD.build(out, tpl)
            _, patch = D.read_amxd(out / TD.DEVICE_FILE)
            pres = [
                (b["box"]["id"], b["box"]["presentation_rect"])
                for b in patch["patcher"]["boxes"]
                if b["box"].get("presentation") == 1 and "presentation_rect" in b["box"]
            ]
            self.assertGreater(len(pres), 30)
            for bid, (x, y, w, h) in pres:
                self.assertGreaterEqual(x, 0.0, f"{bid} x<0")
                self.assertGreaterEqual(y, 0.0, f"{bid} y<0")
                self.assertLessEqual(x + w, TD.W, f"{bid} exceeds width {TD.W}")
                self.assertLessEqual(y + h, TD.H, f"{bid} exceeds height {TD.H}")
            for i in range(len(pres)):
                id1, (x1, y1, w1, h1) = pres[i]
                for j in range(i + 1, len(pres)):
                    id2, (x2, y2, w2, h2) = pres[j]
                    overlaps = (x1 < x2 + w2) and (x2 < x1 + w1) and (y1 < y2 + h2) and (y2 < y1 + h1)
                    self.assertFalse(overlaps, f"presentation rects overlap: {id1} {pres[i][1]} vs {id2} {pres[j][1]}")


if __name__ == "__main__":
    unittest.main()
