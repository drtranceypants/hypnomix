"""`hypnomix audit` on a REAPER project (.rpp): ReaEQ bands, stacked ReaLimits, bypassed ReaComp, whole FX chain off,
doubled dynamics on a folder and its child, faders above +3 dB, sends at 0 dB, and unread plug-ins (JS, ReaGate).
Everything is synthetic, in temporary folders; nothing opens REAPER."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix import project as PJ
from hypnomix.project import rpp_edit as E
from hypnomix.session import audit as AU
from tests.test_reaper_devices import chain, item, jsfx, reacomp, reaeq, reagate, track, write_project


def realimit(bypass="0 0 0"):
    return (f'      BYPASS {bypass}\n'
            '      <VST "VST: ReaLimit (Cockos)" realimit.vst.dylib 0 "" 1919249517<56535472656C6D7265616C696D697400> ""\n'
            '        AAAQAAAA\n      >\n'
            '      FXID {55555555-5555-5555-5555-555555555555}\n')


def bypassed_reacomp():
    return reacomp().replace("BYPASS 0 0 0", "BYPASS 1 0 0", 1)


def set_reaeq_bands(path, track_name, bands):
    p = PJ.load(path)
    st = E.ReaEQ(p.track(track_name).devices[0].native)
    st.bands = [dict(type=t, on=on, freq=float(f), gain=E.lin(g), bw=float(bw), flag=1)
                for t, on, f, g, bw in bands]
    st.write()
    tmp = path.with_name(path.stem + " tmp.rpp")
    E.save(p, tmp)
    os.replace(tmp, path)


class AuditReaper(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_flags_written_to_audit_file(self):
        proj = write_project(self.dir / "proj", [
            track("11111111-1111-1111-1111-111111111111", "Vocal Bus", bus="1 1",
                  extra=chain(reacomp())),
            track("22222222-2222-2222-2222-222222222222", "Lead Vocal", item("Audio/vox.wav"),
                  vol=E.lin(5.0), bus="2 -1",
                  extra=chain(reaeq(), realimit(), realimit(), bypassed_reacomp(), reacomp())),
            track("33333333-3333-3333-3333-333333333333", "Verb",
                  extra="    AUXRECV 1 0 1.0 0 0 0 0 0 0 -1:U 0\n"),
        ], name="Demo")
        set_reaeq_bands(proj, "Lead Vocal", [
            (8, True, 1000.0, 6.0, 1.0),    # +6 dB bell
            (1, True, 900.0, 2.5, 1.0),     # high shelf at 900 Hz
        ])
        out_root = self.dir / "out"
        with mock.patch.object(AU, "out_dir", lambda sub: (out_root / sub).mkdir(parents=True, exist_ok=True) or (out_root / sub)):
            with mock.patch.object(sys, "argv", ["audit", str(proj), "--name", "Demo"]):
                AU.main()
        md = (out_root / "audit" / "Demo.md").read_text(encoding="utf-8")
        self.assertIn("ReaEQ band 1 bell 1000 Hz +6.0 dB", md)
        self.assertIn("ReaEQ band 2 is a HIGH shelf at 900 Hz, +2.5 dB", md)
        self.assertIn("2 limiter/maximizer instances before the master", md)
        self.assertIn("Limiting before the master limiter (stacked)", md)
        self.assertIn("bypassed `ReaComp (Cockos)` left in the chain", md)
        self.assertIn("Lead Vocal and its group Vocal Bus both run `ReaComp` (double processing)", md)
        self.assertIn("Lead Vocal: fader at +5.0 dB", md)
        self.assertIn("Lead Vocal: send to Verb at 0 dB (full)", md)

    def test_clean_project_gives_no_flags_and_js_is_listed_as_not_read(self):
        proj = write_project(self.dir / "clean", [
            track("11111111-1111-1111-1111-111111111111", "Lead Vocal", item("Audio/vox.wav"),
                  extra=chain(reaeq(), jsfx(), reagate())),
        ], name="Clean")
        set_reaeq_bands(proj, "Lead Vocal", [
            (4, True, 90.0, 0.0, 1.0),
            (8, True, 500.0, -1.5, 1.0),
        ])
        chains, flags, nlim = AU.audit(proj)
        self.assertEqual(flags, [])
        self.assertEqual(nlim, 0)
        self.assertIn("Saturation [not read]", chains["Lead Vocal"]["chain"])
        self.assertIn("ReaGate (Cockos) [not read]", chains["Lead Vocal"]["chain"])

    def test_whole_fx_chain_off_is_flagged_once(self):
        tr = track("11111111-1111-1111-1111-111111111111", "Lead Vocal", item("Audio/vox.wav"),
                   extra=chain(reacomp(), reaeq())).replace("    FX 1\n", "    FX 0\n", 1)
        proj = write_project(self.dir / "off", [tr], name="ChainOff")
        _, flags, nlim = AU.audit(proj)
        self.assertEqual(nlim, 0)
        self.assertEqual(len(flags), 1, flags)
        self.assertIn("whole FX chain is switched off (2 plug-ins)", flags[0])

    def test_damaged_reaeq_is_listed_as_not_read(self):
        import base64
        proj = write_project(self.dir / "bad", [
            track("11111111-1111-1111-1111-111111111111", "Lead Vocal", item("Audio/vox.wav"), extra=chain(reaeq())),
        ], name="Bad")
        lines = proj.read_text(encoding="utf-8").split("\n")
        i = next(k for k, ln in enumerate(lines) if "<VST" in ln and "ReaEQ" in ln) + 1
        head = lines[i].strip()
        lines[i] = lines[i].replace(head, base64.b64encode(base64.b64decode(head)[:14]).decode())
        proj.write_text("\n".join(lines), encoding="utf-8")
        chains, flags, _ = AU.audit(proj)
        self.assertEqual(flags, [])
        self.assertEqual(chains["Lead Vocal"]["chain"], ["ReaEQ (Cockos) [not read]"])


if __name__ == "__main__":
    unittest.main()
