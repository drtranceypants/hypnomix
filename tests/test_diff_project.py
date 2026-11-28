"""`hypnomix diff` on REAPER projects (.rpp) and HypnoMix Studio sessions (.ardour).

Everything is synthetic, in temporary folders; nothing here opens REAPER or HypnoMix Studio.
Run from the repo root:  python -m unittest tests.test_diff_project
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from hypnomix import project as PJ
from hypnomix.project import ardour_edit as AE
from hypnomix.project import rpp_edit as RE
from hypnomix.session import diff as D
from hypnomix.session import diff_project as DP
from hypnomix.workflow import sidechain_project as SCP
from tests.test_reaper_devices import chain, reacomp, reaeq, track as dev_track, write_project
from tests.test_scan_parity import TWO_ITEMS, make_ardour, make_rpp


def _run_cli(*args):
    out, err, old_argv = io.StringIO(), io.StringIO(), sys.argv
    sys.argv = ["diff", *map(str, args)]
    code = 0
    msg = ""
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                D.main()
            except SystemExit as e:
                if isinstance(e.code, int):
                    code = e.code
                else:                       # SystemExit("text") ends the real program with exit code 1
                    code = 1
                    msg = str(e.code)
    finally:
        sys.argv = old_argv
    return code, out.getvalue(), msg or err.getvalue()


class TestDiffReaper(unittest.TestCase):
    def test_identical_rpp_is_empty(self):
        with tempfile.TemporaryDirectory() as td:
            a = make_rpp(td, TWO_ITEMS, name="A")
            b = Path(td) / "B.rpp"
            b.write_text(a.read_text(encoding="utf-8"), encoding="utf-8")
            self.assertEqual(DP.diff(a, b), [])

    def test_rpp_edits_exact(self):
        with tempfile.TemporaryDirectory() as td:
            a = make_rpp(td, TWO_ITEMS, name="Before")
            p = PJ.load(a)
            tr = p.track("Guitar")
            RE.fade(tr.clips[0], "in", 0.05)
            RE.item_volume(tr.clips[1], -3.0)
            RE.rename(tr, "Lead Guitar")
            b = Path(td) / "After.rpp"
            RE.save(p, b)

            before_files = set(Path(td).iterdir())
            rows = DP.diff(a, b)
            self.assertEqual(set(Path(td).iterdir()), before_files)  # read-only

            whats = [(r["track"], r["what"]) for r in rows]
            self.assertEqual(
                whats,
                [
                    ("Lead Guitar", "renamed"),
                    ("Lead Guitar", "fade in (take 1)"),
                    ("Lead Guitar", "clip gain (take 2)"),
                ],
            )

    def test_rpp_takes_stretch_and_automation(self):
        with tempfile.TemporaryDirectory() as td:
            a = make_rpp(td, TWO_ITEMS, name="Before")
            p = PJ.load(a)
            tr = p.track("Guitar")
            RE.add_take(tr.clips[0], Path(td) / "Audio" / "gtr.wav", name="take 2")
            RE.set_stretch(tr.clips[1], [(0.0, 0.0), (0.5, 0.45), (1.0, 1.0)])
            RE.dip(tr, 0.5, 1.5, -3.0)
            b = Path(td) / "After.rpp"
            RE.save(p, b)

            rows = DP.diff(a, b)
            whats = [r["what"] for r in rows]
            self.assertIn("takes added (take 1)", whats)
            self.assertIn("stretch markers (take 2)", whats)
            self.assertIn("automation added: Volume", whats)
            self.assertEqual(len(rows), 3)

    def test_rpp_reacomp_and_reaeq_params(self):
        with tempfile.TemporaryDirectory() as td:
            tr_txt = dev_track(
                "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                "Vox",
                extra=chain(reacomp(), reaeq()),
            )
            a = write_project(td, [tr_txt], name="Before")
            p = PJ.load(a)
            tr = p.track("Vox")
            st = SCP.State(tr.devices[0].native)
            st.vals[SCP.P["thresh"]] = float(10 ** (-18.0 / 20))
            st.write()
            RE.add_reaeq_cut(tr, 80.0, -3.0, 1.0)
            b = Path(td) / "After.rpp"
            RE.save(p, b)

            rows = DP.diff(a, b)
            whats = [r["what"] for r in rows]
            self.assertIn("ReaComp (Cockos): threshold", whats)
            self.assertTrue(any(w.startswith("ReaEQ (Cockos):") for w in whats))


class TestDiffArdour(unittest.TestCase):
    def test_identical_ardour_is_empty(self):
        with tempfile.TemporaryDirectory() as td:
            s = make_ardour(td, name="Demo")
            self.assertEqual(DP.diff(s, s), [])

    def test_ardour_edits_exact_and_json_cli(self):
        with tempfile.TemporaryDirectory() as td:
            s = make_ardour(td, name="Demo")
            orig = s / "Demo.ardour"
            p = PJ.load(orig)
            lead = p.track("Lead")
            gtr = p.track("Guitar")
            AE.fader(gtr, -3.0)
            AE.mute(lead, True)
            AE.fade(p, lead.clips[0], "in", 0.25)
            AE.region_gain(lead.clips[0], -2.0)
            edited = s / "Demo-fixed.ardour"
            AE.save(p, edited)

            out_json = Path(td) / "diff.json"
            code, stdout, _ = _run_cli(orig, edited, "--json", out_json)
            self.assertEqual(code, 0)
            self.assertIn("Demo.ardour → Demo-fixed.ardour", stdout)

            data = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(set(data.keys()), {"old", "new", "changes"})
            whats = [(r["track"], r["what"]) for r in data["changes"]]
            self.assertEqual(
                whats,
                [
                    ("Lead", "track muted"),
                    ("Lead", f"clip gain ({lead.clips[0].name})"),
                    ("Lead", f"fade in ({lead.clips[0].name})"),
                    ("Guitar", "fader"),
                ],
            )


class TestDiffMixedKinds(unittest.TestCase):
    def test_mixed_kinds_refused_with_exit_2(self):
        with tempfile.TemporaryDirectory() as td:
            rpp = make_rpp(td, TWO_ITEMS, name="Demo")
            ard = make_ardour(td, name="Demo")
            als = Path(td) / "Demo.als"
            als.write_bytes(b"")

            code1, _, msg1 = _run_cli(als, rpp)
            self.assertEqual(code1, 2)
            self.assertIn("same kind", msg1)
            self.assertEqual(len(msg1.strip().splitlines()), 1)

            code2, _, msg2 = _run_cli(rpp, ard)
            self.assertEqual(code2, 2)
            self.assertIn("same kind", msg2)
            self.assertEqual(len(msg2.strip().splitlines()), 1)

            code3, _, msg3 = _run_cli(Path(td) / "Demo.txt", rpp)
            self.assertEqual(code3, 2)
            self.assertIn("not a project HypnoMix can read", msg3)


if __name__ == "__main__":
    unittest.main()
