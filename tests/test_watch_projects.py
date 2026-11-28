"""`hypnomix watch` for REAPER projects (.rpp) and HypnoMix Studio sessions (.ardour or session folder).

Everything is synthetic, in temporary folders. Run from the repo root:
  python -m unittest tests.test_watch_projects
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from hypnomix.workflow import watch as W
from tests.test_scan_parity import make_ardour, make_rpp

ROOT = Path(__file__).resolve().parent.parent


def run_watch(*args):
    return subprocess.run(
        [sys.executable, "-m", "hypnomix.cli", "watch", *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


class TestWatchProjects(unittest.TestCase):
    def test_rpp_watch_once_and_incremental_clip_rerun(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # Two items with clean 10 ms fades: no click findings initially
            rpp = make_rpp(td / "proj", [(0.5, 1.0, 0.01, "gtr.wav"), (2.0, 1.0, 0.01, "gtr.wav")], name="Demo")
            before_bytes = rpp.read_bytes()
            od = td / "scan-out"

            r1 = run_watch(rpp, "--once", "--out", od)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertTrue((od / "findings.json").exists())
            self.assertTrue((od / "WATCH.md").exists())
            self.assertEqual(rpp.read_bytes(), before_bytes)

            # Record mtimes of non-clip group files before the edit
            m_files = (od / "files.json").stat().st_mtime_ns
            m_intent = (od / "intent.json").stat().st_mtime_ns
            m_struct = (od / "structure.json").stat().st_mtime_ns

            # Remove the fade on the first item only -> click finding should appear in clips
            txt = rpp.read_text(encoding="utf-8")
            updated = txt.replace("FADEIN 1 0.01 0 1 0 0 0", "FADEIN 1 0.0 0 1 0 0 0", 1)
            self.assertNotEqual(txt, updated)
            time.sleep(0.05)
            rpp.write_text(updated, encoding="utf-8")
            after_edit_bytes = rpp.read_bytes()

            r2 = run_watch(rpp, "--once", "--out", od)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertEqual(rpp.read_bytes(), after_edit_bytes)

            # Only clips re-ran; the other quick groups were carried over
            clips_doc = json.loads((od / "clips.json").read_text(encoding="utf-8"))
            self.assertTrue(any(f.get("kind") == "click" and f.get("new") for f in clips_doc["findings"]),
                            clips_doc["findings"])
            for g in ("files", "intent", "structure"):
                doc = json.loads((od / f"{g}.json").read_text(encoding="utf-8"))
                self.assertTrue(any("carried over" in n for n in doc.get("notes", [])), (g, doc.get("notes")))
                self.assertFalse(any(f.get("new") for f in doc.get("findings", [])))

            # WATCH.md has the new click finding appended
            watch_md = (od / "WATCH.md").read_text(encoding="utf-8")
            self.assertIn("clips-1", watch_md)
            self.assertGreaterEqual(watch_md.count("\n## "), 2)

    def test_ardour_session_folder_newest_snapshot_and_incremental(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            sess = make_ardour(td, name="Demo")
            orig = sess / "Demo.ardour"
            # Add Ardour side files that must be ignored
            (sess / "Demo.pending").write_text("pending", encoding="utf-8")
            (sess / "Demo.ardour.bak").write_text("bak", encoding="utf-8")
            (sess / "Demo.history").write_text("history", encoding="utf-8")

            # Add a newer snapshot
            newer = sess / "Demo-v2.ardour"
            time.sleep(0.05)
            newer.write_text(orig.read_text(encoding="utf-8"), encoding="utf-8")

            self.assertEqual(W.watched_file(sess), newer)

            before_orig = orig.read_bytes()
            before_newer = newer.read_bytes()
            od = td / "scan-ardour"

            r1 = run_watch(sess, "--once", "--out", od)
            self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
            self.assertTrue((od / "findings.json").exists())
            self.assertTrue((od / "WATCH.md").exists())
            self.assertEqual(orig.read_bytes(), before_orig)
            self.assertEqual(newer.read_bytes(), before_newer)

            # Change one region's fade in the newest snapshot (shorten fade-in to 0 samples -> click)
            txt = newer.read_text(encoding="utf-8")
            self.assertIn('fade-in-active="1"', txt)
            updated = txt.replace('fade-in-active="1"', 'fade-in-active="0"', 1)
            time.sleep(0.05)
            newer.write_text(updated, encoding="utf-8")
            after_newer = newer.read_bytes()

            r2 = run_watch(sess, "--once", "--out", od)
            self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
            self.assertEqual(newer.read_bytes(), after_newer)
            self.assertEqual(orig.read_bytes(), before_orig)

            for g in ("files", "intent", "structure"):
                doc = json.loads((od / f"{g}.json").read_text(encoding="utf-8"))
                self.assertTrue(any("carried over" in n for n in doc.get("notes", [])), (g, doc.get("notes")))

            watch_md = (od / "WATCH.md").read_text(encoding="utf-8")
            self.assertGreaterEqual(watch_md.count("\n## "), 2)

    def test_a_group_left_out_of_a_since_scan_keeps_its_old_signature(self):
        # a save that only the clips group sees, scanned without clips, must not hide the change from a later scan
        from hypnomix.workflow import scan_project as SP

        def scan(*args):
            return subprocess.run([sys.executable, "-m", "hypnomix.cli", "scan", *map(str, args)], cwd=ROOT,
                                  capture_output=True, text=True, encoding="utf-8", errors="replace")
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rpp = make_rpp(td / "proj", [(0.5, 1.0, 0.01, "gtr.wav")], name="Demo")
            od = td / "scan-out"
            r = scan(rpp, "--only", "files", "--only", "clips", "--out", od)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            first = json.loads((od / "raw" / SP.SIG_FILE).read_text(encoding="utf-8"))
            rpp.write_text(rpp.read_text(encoding="utf-8").replace("FADEIN 1 0.01", "FADEIN 1 0.0", 1), encoding="utf-8")
            r = scan(rpp, "--only", "files", "--since", od, "--out", od)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(json.loads((od / "raw" / SP.SIG_FILE).read_text(encoding="utf-8"))["clips"], first["clips"])
            r = scan(rpp, "--only", "files", "--only", "clips", "--since", od, "--out", od)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("clips     re-run: project changed", r.stdout)

    def test_refuses_non_project_in_one_sentence(self):
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "notes.txt"
            bad.write_text("hello", encoding="utf-8")
            r = run_watch(bad, "--once")
            self.assertEqual(r.returncode, 2)
            lines = [ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1, lines)
            self.assertNotIn("Traceback", r.stderr + r.stdout)


if __name__ == "__main__":
    unittest.main()
