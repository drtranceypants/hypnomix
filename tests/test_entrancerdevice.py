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
    def test_build_writes_amxd_and_chain_js_with_native_msp_dsp_and_zero_gen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / ED.DEVICE_NAME
            od = ED.build(out, tpl)
            self.assertEqual(od, out)
            amxd = out / "HypnoMix Entrancer.amxd"
            chain_js = out / ED.CHAIN_JS_FILE
            self.assertTrue(amxd.is_file())
            self.assertTrue(chain_js.is_file())
            amxd_bytes = amxd.read_bytes()
            self.assertIn(b"HypnoMix Entrancer", amxd_bytes)

            _, patch = D.read_amxd(amxd)
            boxes = patch["patcher"]["boxes"]
            by_id = {b["box"]["id"]: b["box"] for b in boxes}

            # Strictly ZERO gen~ or codebox objects anywhere in HypnoMix Entrancer.amxd
            for b in boxes:
                bx = b["box"]
                self.assertNotIn("gen~", str(bx.get("text", "")))
                self.assertNotEqual(bx.get("maxclass"), "codebox")

            # Core native MSP DSP objects present and wired
            texts = [str(b["box"].get("text", "")) for b in boxes]
            for msp_prefix in (
                "cross~ 250.", "cross~ 2500.", "cross~ 120.", "cross~ 130.",
                "svf~ 20000. 0.25", "svf~ 18. 0.25", "svf~ 4800. 0.2",
                "overdrive~", "tanh~", "allpass~", "tapin~ 6000", "tapout~",
                "onepole~", "phasor~ 4n @lock 1", "line~ 1.",
                f"js {ED.CHAIN_JS_FILE}",
            ):
                self.assertTrue(any(t.startswith(msp_prefix) for t in texts), f"missing {msp_prefix}")

            # Reset and Unfold Chain buttons present
            self.assertIn("e-reset", by_id)
            self.assertIn("e-unfold", by_id)
            self.assertEqual(by_id["e-unfold"]["text"], "Unfold Chain")

            # All controls present with expected parameter names (including Washout & Keep Lows)
            expected_params = [
                "filter_pos", "filter_wet", "reverb_mix", "delay_mode", "delay_div", "delay_mix", "washout",
                "phaser_mix", "width_mod", "pump_depth", "warmth", "wet", "keep_lows",
            ]
            for param in expected_params:
                self.assertIn(f"c-{param}", by_id)
                self.assertIn(f"c-{param}-p", by_id)
                self.assertEqual(by_id[f"c-{param}-p"]["text"], f"prepend {param}")

    def test_saturation_and_warmth_run_at_twice_the_rate_except_in_tube_mode(self):
        """Tape and Console Warmth, and Warmth with either, go through the 2x path; the dry signals take the same
        allpass; everything else keeps the original objects."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            _, patch = D.read_amxd(ED.build(root / "out", tpl) / ED.DEVICE_FILE)
        text = {b["box"]["id"]: b["box"].get("text", "") for b in patch["patcher"]["boxes"]}
        feeds = {}
        for l in patch["patcher"]["lines"]:
            src, dst = l["patchline"]["source"], l["patchline"]["destination"]
            feeds.setdefault((dst[0], dst[1]), []).append((src[0], src[1]))

        def into(box, inlet=0):
            (source,) = feeds[(box, inlet)]
            return source

        for ch, n in (("l", 0), ("r", 1)):
            # each pick is off + (on - off) * flag, and the stage after it is fed by the pick
            for pick, after, off, flag in ((f"sat-sh-{ch}", f"sat-dc-{ch}", f"sat-th-{ch}", "sat-x2-ln"),
                                           (f"sat-dr-{ch}", f"sat-dg-{ch}", f"flt-out-{ch}", "sat-x2-ln"),
                                           (f"wrm-sh-{ch}", f"wrm-tr-{ch}", f"wrm-th-{ch}", "wrm-x2-ln"),
                                           (f"wrm-dr-{ch}", f"wrm-dg-{ch}", f"bus-pmp-{ch}", "wrm-x2-ln")):
                with self.subTest(pick=pick):
                    self.assertEqual(into(after)[0], f"{pick}-s")
                    self.assertEqual(into(f"{pick}-s")[0], off)
                    self.assertEqual(into(f"{pick}-d", 1)[0], off)
                    self.assertEqual(into(f"{pick}-m", 1)[0], flag)
            # the master dry passes one allpass for each stage that is running at twice the rate
            self.assertEqual(into(f"mst-dg-{ch}")[0], f"mst-wrm-{ch}-s")
            self.assertEqual(into(f"mst-wrm-{ch}-s")[0], f"mst-sat-{ch}-s")
            self.assertEqual(into(f"mst-sat-{ch}-s"), ("obj-1", n))
            # up through both allpasses, the curve twice, and down through the other one of the pair
            for branch, up, down in (("0", "ua", "db"), ("1", "ub", "da")):
                self.assertEqual(into(f"sat-2x-{ch}-{down}")[0], f"sat-2x-{ch}-{branch}-th")
                self.assertEqual(into(f"sat-2x-{ch}-{branch}-b")[0], f"sat-2x-{ch}-{up}")
                self.assertEqual(into(f"wrm-2x-{ch}-{down}")[0], f"wrm-2x-{ch}-{branch}-th")
            coefs = [text[f"sat-2x-{ch}-{k}"].split()[1] for k in ("ua", "ub", "da", "db")]
            self.assertEqual(coefs[0], coefs[2])
            self.assertEqual(coefs[1], coefs[3])
            self.assertNotEqual(coefs[0], coefs[1])
        for flag in ("sat-x2", "wrm-x2"):
            self.assertEqual(text[f"{flag}-ex"], "expr ($i1 != 1) && ($f2 > 0.)")
            self.assertEqual(into(f"{flag}-pak", 0)[0], "c-sat_mode-val")

    def test_name_lookup(self):
        self.assertTrue(ED.is_entrancer_device("HypnoMix Entrancer"))
        self.assertTrue(ED.is_entrancer_device("HypnoMix Entrancer.amxd"))
        self.assertFalse(ED.is_entrancer_device("Entrancer"))
        self.assertFalse(ED.is_entrancer_device("Other Device"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib_new = root / "lib_new"
            new_amxd = lib_new / "Presets" / "Audio Effects" / "Max Audio Effect" / ED.DEVICE_NAME / ED.DEVICE_FILE
            new_amxd.parent.mkdir(parents=True)
            new_amxd.write_bytes(b"new")
            self.assertTrue(os.path.samefile(ED.find_entrancer_device(lib_new), new_amxd))

    def test_missing_template_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / "User Library"
            with mock.patch("hypnomix.install.user_library", return_value=lib), \
                 mock.patch.object(sys, "argv", ["hypnomix entrancerdevice", "--template", str(root / "missing.amxd")]):
                with self.assertRaises(SystemExit):
                    ED.main()

    def test_cli_registers_entrancerdevice(self):
        from hypnomix import cli
        self.assertIn("entrancerdevice", cli.COMMANDS)
        self.assertEqual(cli.COMMANDS["entrancerdevice"][0], "hypnomix.app.entrancerdevice")

    def test_legacy_copy_handles_device_name_without_nameerror(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / ED.DEVICE_NAME
            out.mkdir(parents=True)
            (out / ED.DEVICE_FILE).write_bytes(b"amxd")
            self.assertIsNone(ED._legacy_copy(out))
            self.assertIsNone(ED.OLD_DEVICE_NAME)
            self.assertIsNone(ED.OLD_DEVICE_FILE)

    def test_drop_button_wired_to_washout_dial_and_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / ED.DEVICE_NAME
            ED.build(out, tpl)
            _, patch = D.read_amxd(out / ED.DEVICE_FILE)
            boxes = {b["box"]["id"]: b["box"] for b in patch["patcher"]["boxes"]}
            edges = {
                (l["patchline"]["source"][0], l["patchline"]["source"][1],
                 l["patchline"]["destination"][0], l["patchline"]["destination"][1])
                for l in patch["patcher"]["lines"]
            }

            # Zero gen~ box in patcher; Drop control has no prepend drop
            self.assertNotIn("e-gen", boxes)
            self.assertNotIn("c-drop-p", boxes)

            # Follow c-drop -> d-trig (route bang) -> [0: d-go | 1: d-trig-one (sel 1) -> d-go] -> d-play-gate (gate 2 1)
            self.assertIn(("c-drop", 0, "d-trig", 0), edges)
            self.assertEqual(boxes["d-trig"]["text"], "route bang")
            self.assertIn(("d-trig", 0, "d-go", 0), edges)
            self.assertIn(("d-trig", 1, "d-trig-one", 0), edges)
            self.assertEqual(boxes["d-trig-one"]["text"], "sel 1")
            self.assertIn(("d-trig-one", 0, "d-go", 0), edges)
            self.assertIn(("d-go", 0, "d-play-gate", 1), edges)
            self.assertEqual(boxes["d-play-gate"]["text"], "gate 2 1")

            # Transport playing state (plugsync~ outlet 0) routes stopped (1) vs playing (2)
            self.assertIn(("e-sync", 0, "d-play-idx", 0), edges)
            self.assertEqual(boxes["d-play-idx"]["text"], "+ 1")
            self.assertIn(("d-play-idx", 0, "d-play-gate", 0), edges)

            # Stopped path: immediate reset via d-fire -> d-zero (0.) -> c-washout
            self.assertIn(("d-play-gate", 0, "d-fire", 0), edges)

            # Playing path: arm d-arm-gate, wait for plugsync~ beat-1 or bar change, then fire
            self.assertIn(("d-play-gate", 1, "d-arm-msg", 0), edges)
            self.assertEqual(boxes["d-arm-msg"]["text"], "1")
            self.assertIn(("d-arm-msg", 0, "d-arm-gate", 0), edges)
            self.assertEqual(boxes["d-arm-gate"]["text"], "gate 1 0")
            self.assertIn(("e-sync", 2, "d-beat-chg", 0), edges)
            self.assertIn(("d-beat-chg", 0, "d-beat-one", 0), edges)
            self.assertEqual(boxes["d-beat-one"]["text"], "sel 1")
            self.assertIn(("d-beat-one", 0, "d-arm-gate", 1), edges)
            self.assertIn(("e-sync", 1, "d-bar-chg", 0), edges)
            self.assertIn(("d-bar-chg", 0, "d-bar-bang", 0), edges)
            self.assertIn(("d-bar-bang", 0, "d-arm-gate", 1), edges)
            self.assertIn(("d-arm-gate", 0, "d-fire", 0), edges)

            # Disarm on stop transition (plugsync~ outlet 0 -> change 0 outlet 2 -> 0 -> d-arm-gate)
            self.assertIn(("e-sync", 0, "d-play-chg", 0), edges)
            self.assertIn(("d-play-chg", 2, "d-disarm-msg", 0), edges)
            self.assertEqual(boxes["d-disarm-msg"]["text"], "0")
            self.assertIn(("d-disarm-msg", 0, "d-arm-gate", 0), edges)

            # Fire path: disarms gate, drives c-washout live.dial to 0., resets c-drop silently, and flows to gen~
            self.assertEqual(boxes["d-fire"]["text"], "t b 0")
            self.assertIn(("d-fire", 1, "d-arm-gate", 0), edges)
            self.assertIn(("d-fire", 0, "d-zero", 0), edges)
            self.assertEqual(boxes["d-zero"]["text"], "0.")
            self.assertIn(("d-zero", 0, "c-washout", 0), edges)
            self.assertIn(("d-fire", 0, "d-reset-delay", 0), edges)
            self.assertEqual(boxes["d-reset-delay"]["text"], "delay 20")
            self.assertIn(("d-reset-delay", 0, "d-reset-defer", 0), edges)
            self.assertEqual(boxes["d-reset-defer"]["text"], "deferlow")
            self.assertIn(("d-reset-defer", 0, "d-reset-btn", 0), edges)
            self.assertEqual(boxes["d-reset-btn"]["text"], "set 0")
            self.assertIn(("d-reset-btn", 0, "c-drop", 0), edges)
            self.assertIn(("c-washout", 0, "c-washout-m", 0), edges)
            self.assertIn(("c-washout-m", 0, "c-washout-val", 0), edges)
            self.assertIn(("c-washout-val", 0, "wash-pk", 0), edges)
            self.assertIn(("c-washout-m", 0, "c-washout-p", 0), edges)
            self.assertIn(("c-washout-p", 0, "e-chain-js", 0), edges)

    def test_presentation_rects_do_not_overlap_and_fit_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tpl = _write_fake_template(root / "Max Audio Effect.amxd")
            out = root / "Max Audio Effect" / ED.DEVICE_NAME
            ED.build(out, tpl)
            _, patch = D.read_amxd(out / ED.DEVICE_FILE)
            pres = [
                (b["box"]["id"], b["box"]["presentation_rect"])
                for b in patch["patcher"]["boxes"]
                if b["box"].get("presentation") == 1 and "presentation_rect" in b["box"]
            ]
            self.assertGreater(len(pres), 12)
            for bid, (x, y, w, h) in pres:
                self.assertGreaterEqual(x, 0.0, f"{bid} x<0")
                self.assertGreaterEqual(y, 0.0, f"{bid} y<0")
                self.assertLessEqual(x + w, ED.W, f"{bid} exceeds width {ED.W}")
                self.assertLessEqual(y + h, ED.H, f"{bid} exceeds height {ED.H}")
            for i in range(len(pres)):
                id1, (x1, y1, w1, h1) = pres[i]
                for j in range(i + 1, len(pres)):
                    id2, (x2, y2, w2, h2) = pres[j]
                    overlaps = (x1 < x2 + w2) and (x2 < x1 + w1) and (y1 < y2 + h2) and (y2 < y1 + h1)
                    self.assertFalse(overlaps, f"presentation rects overlap: {id1} {pres[i][1]} vs {id2} {pres[j][1]}")


if __name__ == "__main__":
    unittest.main()
