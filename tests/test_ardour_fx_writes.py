"""HypnoMix Studio (.ardour) FX writes: devices (ACE Compressor with amount blend), sidechain (ACE Compressor),
automated-control refusal, and masking cuts (ACE EQ free bell band, refusal when none is free). Synthetic sessions."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf

from hypnomix import project as PJ
from hypnomix.engineer import masking
from hypnomix.project import ardour_edit as E
from hypnomix.workflow import devices_project as DP
from hypnomix.workflow import fix_ardour as FA
from hypnomix.workflow import sidechain_project as SCP
from tests.test_ardour_devices3 import comp, ctl, keys_audio, one_track_session
from tests.test_ardour_groups import Fixture, SR


def ace_eq_full(pid, bands=None, auto_band=None):
    """An ACE EQ with all four bell bands' controls. `bands` = {n: (on, freq, gain, bw)}."""
    bands = bands or {}
    body = ctl("Enable", 1, 23) + ctl("Filter L", 0, 17) + ctl("Filter H", 0, 22)
    auto = ""
    for n in (1, 2, 3, 4):
        on, freq, gain, bw = bands.get(n, (0, 300 * n, 0.0, 1.0))
        base_p = 2 + (n - 1) * 3
        body += (ctl(f"Frequency {n}", freq, base_p) + ctl(f"Gain {n}", gain, base_p + 1)
                 + ctl(f"Bandwidth {n}", bw, base_p + 2) + ctl(f"Filter {n}", on, 17 + n))
        if auto_band == n:
            auto += (f'<Automation><AutomationList id="{9000 + n}" automation-id="parameter-{base_p + 1}" '
                     f'state="Play"><events>a0 0\n</events></AutomationList></Automation>')
    return f'<Processor id="{pid}" name="ACE EQ" active="1" type="lv2" unique-id="urn:ardour:a-eq"><lv2/>{auto}{body}</Processor>'


COMP_SYMBOLS = {"Attack": "att", "Release": "rel", "Knee": "kn", "Ratio": "rat", "Threshold": "thr", "Makeup": "mak",
                "Sidechain": "sidech", "Enable": "enable"}


def with_ports(xml, symbols=COMP_SYMBOLS, symbol_attr=True):
    """The plug-in as the DAW saves it: each Controllable names its LV2 port symbol, and the <lv2> state node keeps
    every control again as <Port symbol=.. value=..> (applied after the Controllables when a session opens)."""
    import re
    ports = ""
    for name, sym in symbols.items():
        m = re.search(rf'<Controllable name="{name}" value="([^"]*)"', xml)
        if m:
            ports += f'<Port symbol="{sym}" value="{m.group(1)}"/>'
            if symbol_attr:
                xml = xml.replace(f'<Controllable name="{name}" ', f'<Controllable name="{name}" symbol="{sym}" ', 1)
    return xml.replace("<lv2/>", f"<lv2>{ports}</lv2>", 1)


def port_value(path, track, symbol):
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    rt = next(r for r in root.iter("Route") if r.get("name") == track)
    return float(next(pt for pt in rt.iter("Port") if pt.get("symbol") == symbol).get("value"))


class DevicesAndSidechainWrites(unittest.TestCase):
    def _make_session(self, td, procs):
        d = Path(td) / "Demo"
        audio = d / "interchange" / "Demo" / "audiofiles"
        audio.mkdir(parents=True)
        sf.write(audio / "s1.wav", keys_audio(0.5), SR)
        src = d / "Demo.ardour"
        src.write_text(one_track_session(procs), encoding="utf-8")
        render = Path(td) / "Keys.wav"
        sf.write(render, keys_audio(0.5), SR)
        return src, render

    def test_devices_fix_writes_ace_compressor_and_honours_amount_blend(self):
        with tempfile.TemporaryDirectory() as td:
            src, render = self._make_session(td, comp(202, thr=-2, ratio=2, attack=10, release=120, knee=1, makeup=0))
            p = PJ.load(src)
            fs, _ = DP.g_devices(p, SimpleNamespace(files={"Keys": render}), Path(td), None, {"Keys": "keys"})
            c = [f for f in fs if f["kind"] == "compressor"][0]
            self.assertEqual(c["applies"], "set")
            self.assertEqual(c["edit"]["op"], "ace-comp")

            # Full approval (100%)
            out_full = src.with_name("Demo (full).ardour")
            dec_full = {c["id"]: {"decision": "approve", "amount": 100}}
            got, _, failed, skipped = FA.run(Path(td), {}, src, out_full, [c], dec_full, verify=False)
            self.assertEqual(got, out_full)
            self.assertEqual((failed, skipped), ([], []))
            self.assertEqual(E.check(src, out_full), [])
            p_full = PJ.load(out_full)
            dev_full = p_full.track("Keys").devices[0]
            self.assertAlmostEqual(dev_full.params["Threshold"], c["ace"]["values"]["Threshold"], places=1)
            self.assertAlmostEqual(dev_full.params["Ratio"], c["ace"]["values"]["Ratio"], places=1)

            # Half approval (50%): blended halfway between current and suggested
            out_half = src.with_name("Demo (half).ardour")
            dec_half = {c["id"]: {"decision": "approve", "amount": 50}}
            got2, _, failed2, skipped2 = FA.run(Path(td), {}, src, out_half, [c], dec_half, verify=False)
            self.assertEqual(got2, out_half)
            self.assertEqual((failed2, skipped2), ([], []))
            self.assertEqual(E.check(src, out_half), [])
            p_half = PJ.load(out_half)
            dev_half = p_half.track("Keys").devices[0]
            expected_thr = (-2.0 + c["settings"]["threshold_db"]) / 2.0
            self.assertAlmostEqual(dev_half.params["Threshold"], round(expected_thr, 1), places=1)
            self.assertGreater(dev_half.params["Threshold"], dev_full.params["Threshold"])
            self.assertLess(dev_half.params["Threshold"], -2.0)

    def test_automated_control_is_skipped_and_reported(self):
        with tempfile.TemporaryDirectory() as td:
            c_xml = comp(202, thr=-2, ratio=2, attack=10, release=120)
            auto = '<Automation><AutomationList id="9999" automation-id="parameter-4" state="Play"><events>a0 -2\n</events></AutomationList></Automation>'
            c_xml = c_xml.replace("<lv2/>", f"<lv2/>{auto}", 1)
            src, render = self._make_session(td, c_xml)
            p = PJ.load(src)
            fs, _ = DP.g_devices(p, SimpleNamespace(files={"Keys": render}), Path(td), None, {"Keys": "keys"})
            c = [f for f in fs if f["kind"] == "compressor"][0]
            out = src.with_name("Demo (fixed).ardour")
            got, _, failed, skipped = FA.run(Path(td), {}, src, out, [c], {c["id"]: {"decision": "approve"}}, verify=False)
            self.assertIsNone(got)
            self.assertFalse(out.exists())
            self.assertEqual(len(skipped), 1)
            self.assertIn("plays automation", skipped[0][1])

    def test_saved_lv2_ports_are_written_too(self):
        # the DAW applies the plug-in's own <Port> values after the Controllables: a write that left them stale
        # would be lost when the session opens
        with tempfile.TemporaryDirectory() as td:
            src, render = self._make_session(td, with_ports(comp(202, thr=-2, ratio=2, attack=10, release=120)))
            p = PJ.load(src)
            fs, _ = DP.g_devices(p, SimpleNamespace(files={"Keys": render}), Path(td), None, {"Keys": "keys"})
            c = [f for f in fs if f["kind"] == "compressor"][0]
            out = src.with_name("Demo (fixed).ardour")
            got, _, failed, skipped = FA.run(Path(td), {}, src, out, [c], {c["id"]: {"decision": "approve"}}, verify=False)
            self.assertEqual(got, out)
            self.assertEqual((failed, skipped), ([], []))
            self.assertEqual(E.check(src, out), [])
            dev = PJ.load(out).track("Keys").devices[0]
            self.assertAlmostEqual(port_value(out, "Keys", "thr"), dev.params["Threshold"], places=4)
            self.assertAlmostEqual(port_value(out, "Keys", "rat"), dev.params["Ratio"], places=4)
            self.assertNotAlmostEqual(port_value(out, "Keys", "thr"), -2.0, places=1)

    def test_ports_without_a_symbol_to_match_are_refused_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            src, render = self._make_session(td, with_ports(comp(202, thr=-2, ratio=2), symbol_attr=False))
            p = PJ.load(src)
            fs, _ = DP.g_devices(p, SimpleNamespace(files={"Keys": render}), Path(td), None, {"Keys": "keys"})
            c = [f for f in fs if f["kind"] == "compressor"][0]
            out = src.with_name("Demo (fixed).ardour")
            got, _, failed, skipped = FA.run(Path(td), {}, src, out, [c], {c["id"]: {"decision": "approve"}}, verify=False)
            self.assertIsNone(got)
            self.assertFalse(out.exists())
            self.assertIn("which port", skipped[0][1])

    def test_a_compressor_that_is_gone_is_not_guessed_at(self):
        # the scan's plug-in was replaced by another plug-in at the same place: nothing is written into that one
        with tempfile.TemporaryDirectory() as td:
            src, render = self._make_session(td, comp(202, thr=-2, ratio=2, attack=10, release=120))
            p = PJ.load(src)
            fs, _ = DP.g_devices(p, SimpleNamespace(files={"Keys": render}), Path(td), None, {"Keys": "keys"})
            c = [f for f in fs if f["kind"] == "compressor"][0]
            src.write_text(src.read_text(encoding="utf-8").replace('id="202"', 'id="203"'), encoding="utf-8")
            out = src.with_name("Demo (fixed).ardour")
            got, _, failed, skipped = FA.run(Path(td), {}, src, out, [c], {c["id"]: {"decision": "approve"}}, verify=False)
            self.assertIsNone(got)
            self.assertIn("no longer where the scan found it", skipped[0][1])


class SidechainWrite(Fixture):
    def test_sidechain_fix_writes_ace_compressor_and_reads_back(self):
        src = self.dir / "Song.ardour"
        p = PJ.load(src)
        fs = SCP.findings(p, SCP.analyse(p), None)
        self.assertEqual(fs[0]["applies"], "set")
        self.assertEqual(fs[0]["edit"]["op"], "ace-sidechain")
        out = self.dir / "Song (sc).ardour"
        got, _, failed, skipped = FA.run(self.dir, {}, src, out, [fs[0]], {fs[0]["id"]: {"decision": "approve"}}, verify=False)
        self.assertEqual(got, out)
        self.assertEqual((failed, skipped), ([], []))
        self.assertEqual(E.check(src, out), [])
        p2 = PJ.load(out)
        dev = next(d for d in p2.track(fs[0]["track"]).devices if SCP.is_ace_comp(d))
        self.assertAlmostEqual(dev.params["Threshold"], fs[0]["ace"]["values"]["Threshold"], places=1)
        self.assertAlmostEqual(dev.params["Ratio"], fs[0]["ace"]["values"]["Ratio"], places=1)

    def test_sidechain_amount_moves_each_number_that_share_of_the_way(self):
        src = self.dir / "Song.ardour"
        p = PJ.load(src)
        fs = SCP.findings(p, SCP.analyse(p), None)
        cur = next(d for d in p.track(fs[0]["track"]).devices if SCP.is_ace_comp(d)).params
        out = self.dir / "Song (sc half).ardour"
        got, _, failed, skipped = FA.run(self.dir, {}, src, out, [fs[0]],
                                         {fs[0]["id"]: {"decision": "approve", "amount": 50}}, verify=False)
        self.assertEqual(got, out)
        dev = next(d for d in PJ.load(out).track(fs[0]["track"]).devices if SCP.is_ace_comp(d))
        want = fs[0]["ace"]["values"]
        for k in ("Threshold", "Attack", "Release"):
            self.assertAlmostEqual(dev.params[k], round(cur[k] + (want[k] - cur[k]) * 0.5, 2), places=2)
        self.assertEqual(dev.params["Sidechain"], 1.0)


class MaskingArdourWrite(unittest.TestCase):
    def _session(self, td, procs):
        d = Path(td) / "Demo"
        audio = d / "interchange" / "Demo" / "audiofiles"
        audio.mkdir(parents=True)
        sf.write(audio / "s1.wav", keys_audio(0.5), SR)
        src = d / "Demo.ardour"
        src.write_text(one_track_session(procs), encoding="utf-8")
        return src

    def test_masking_apply_writes_free_ace_eq_bell_band(self):
        with tempfile.TemporaryDirectory() as td:
            eq_xml = ace_eq_full(301, bands={1: (1, 100.0, -3.0, 1.0), 2: (0, 1000.0, 0.0, 1.0)})
            src = self._session(td, eq_xml)
            out = src.with_name("Demo (cut).ardour")
            fj = Path(td) / "findings.json"
            fj.write_text(json.dumps(dict(findings=[dict(
                id="mask-1", tool="masking", track="Keys",
                eq=dict(freq=450.0, gain_db=-3.0, q=1.4, keep="Lead"))])), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "masking", str(src), "--apply", str(out),
                 "--findings", str(fj), "--ids", "mask-1"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(out.exists())
            self.assertEqual(E.check(src, out), [])
            p2 = PJ.load(out)
            eq = p2.track("Keys").devices[0]
            self.assertEqual(len(p2.track("Keys").devices), 1)
            # Band 1 untouched, band 2 written
            self.assertAlmostEqual(eq.params["Gain 1"], -3.0)
            self.assertAlmostEqual(eq.params["Filter 2"], 1.0)
            self.assertAlmostEqual(eq.params["Frequency 2"], 450.0)
            self.assertAlmostEqual(eq.params["Gain 2"], -3.0)

    def test_masking_apply_refuses_a_snapshot_outside_the_session_folder(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._session(td, ace_eq_full(301))
            out = Path(td) / "Demo (cut).ardour"
            fj = Path(td) / "findings.json"
            fj.write_text(json.dumps(dict(findings=[dict(
                id="mask-1", tool="masking", track="Keys",
                eq=dict(freq=450.0, gain_db=-3.0, q=1.4, keep="Lead"))])), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-m", "hypnomix.cli", "masking", str(src), "--apply", str(out),
                 "--findings", str(fj), "--ids", "mask-1"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("same session folder", r.stderr)
            self.assertFalse(out.exists())

    def test_masking_refuses_when_no_band_is_free_and_never_adds_plugin(self):
        with tempfile.TemporaryDirectory() as td:
            used = {n: (1, 100.0 * n, -2.0, 1.0) for n in (1, 2, 3, 4)}
            src = self._session(td, ace_eq_full(301, bands=used))
            out = src.with_name("Demo (cut).ardour")
            items = [dict(id="mask-1", track="Keys", eq=dict(freq=2000.0, gain_db=-2.0, q=1.4, keep="Lead"))]
            lines, skipped, done = masking.write_ardour(src, out, items, 1.0)
            self.assertEqual(done, [])
            self.assertFalse(out.exists())
            self.assertEqual(len(skipped), 1)
            self.assertIn("no free bell band", skipped[0][1])

    def test_masking_refuses_when_no_ace_eq_on_track(self):
        with tempfile.TemporaryDirectory() as td:
            src = self._session(td, "")
            out = src.with_name("Demo (cut).ardour")
            items = [dict(id="mask-1", track="Keys", eq=dict(freq=2000.0, gain_db=-2.0, q=1.4, keep="Lead"))]
            lines, skipped, done = masking.write_ardour(src, out, items, 1.0)
            self.assertEqual(done, [])
            self.assertFalse(out.exists())
            self.assertIn("no active ACE EQ", skipped[0][1])


if __name__ == "__main__":
    unittest.main()
