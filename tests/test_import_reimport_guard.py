"""Importing a project that was already imported offers the earlier sessions first (daw.existing_imports)."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


class ReimportGuard(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name).resolve()
        env = {"HOME": str(self.d / "home"), "HYPNOMIX_HOME": str(self.d / "hm"), "HYPNOMIX_APP_HOME": str(self.d / "app"),
               "HYPNOMIX_DISKCARE": "off"}
        (self.d / "home" / "Documents").mkdir(parents=True)
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.t.cleanup)
        self.src = self.d / "home" / "Documents" / "Shiv.als"
        self.src.write_bytes(b"x")
        from hypnomix.app import daw
        self.daw = daw
        c = mock.patch.object(daw, "_conf", return_value={})
        c.start()
        self.addCleanup(c.stop)

    def session(self, folder, name, age=0, note=True, report=False):
        f = self.d / "home" / folder
        f.mkdir(parents=True, exist_ok=True)
        s = f / f"{name}.ardour"
        s.write_text("<Session/>", encoding="utf-8")
        t = time.time() - age
        os.utime(s, (t, t))
        if note:
            self.daw.write_import_source(s, self.src)
        if report:
            (f / "IMPORT-REPORT.md").write_text(f"# Import report\n\nMade by `hypnomix als2ardour` from `{self.src}` (read only; nothing was written next to it).\n", encoding="utf-8")
        return s

    def test_1_sidecar_found_and_snapshots_filtered_and_ordered(self):
        self.session("Shiv (HypnoMix)", "Shiv (HypnoMix)", age=500)
        a = self.session("Shiv (HypnoMix) 2", "Shiv (HypnoMix) 2", age=300)
        b = self.session("Shiv (HypnoMix) 2", "snap", age=10, note=False)
        for junk in ("x.ardour.bak", "y.pending", "z.autosave.ardour", "2026-12-01T10.20.30.ardour", "w.bak.ardour"):
            (a.parent / junk).write_text("x", encoding="utf-8")
        ex = self.daw.existing_imports(str(self.src))
        self.assertEqual([Path(e["folder"]).name for e in ex], ["Shiv (HypnoMix) 2", "Shiv (HypnoMix)"])
        self.assertEqual([x["name"] for x in ex[0]["sessions"]], ["snap", "Shiv (HypnoMix) 2"])
        self.assertEqual(ex[0]["sessions"][0]["path"], str(b))

    def test_2_found_from_import_report_without_sidecar(self):
        self.session("Shiv (HypnoMix)", "Shiv (HypnoMix)", note=False, report=True)
        ex = self.daw.existing_imports(str(self.src))
        self.assertEqual(len(ex), 1)

    def test_3_other_source_not_matched(self):
        self.session("Other (HypnoMix)", "Other", note=False)
        (self.d / "home" / "Other (HypnoMix)" / "IMPORT-REPORT.md").write_text("Made by `hypnomix als2ardour` from `/x/Other.als` (read only", encoding="utf-8")
        self.assertEqual(self.daw.existing_imports(str(self.src)), [])

    def test_4_post_needs_choice_then_reimport_bypasses(self):
        self.session("Shiv (HypnoMix)", "Shiv (HypnoMix)")
        with mock.patch.object(self.daw, "import_start", return_value={"job": "j"}) as start:
            code, r = self.daw.handle_post("/api/daw/import", {"path": str(self.src)})
            self.assertEqual(code, 200)
            self.assertTrue(r["needs_choice"])
            self.assertEqual(len(r["existing"][0]["sessions"]), 1)
            start.assert_not_called()
            code, r = self.daw.handle_post("/api/daw/import", {"path": str(self.src), "reimport": True})
            self.assertEqual(r, {"job": "j"})
            start.assert_called_once()

    def test_5_no_match_starts_import(self):
        with mock.patch.object(self.daw, "import_start", return_value={"job": "j"}) as start:
            self.assertEqual(self.daw.handle_post("/api/daw/import", {"path": str(self.src)})[1], {"job": "j"})
            start.assert_called_once()

    def test_6_sidecar_written_by_job(self):
        out = self.d / "home" / "New (HypnoMix)"
        out.mkdir()
        f = out / "New.ardour"
        f.write_text("<Session/>", encoding="utf-8")
        with mock.patch("hypnomix.project.import_project.convert", return_value=(f, out / "IMPORT-REPORT.md", "ok")):
            job = self.daw.import_start(str(self.src), str(out))
            for _ in range(100):
                if self.daw.import_status(job["job"])["state"] != "running":
                    break
                time.sleep(0.05)
        d = json.loads((out / "import-source.json").read_text(encoding="utf-8"))
        self.assertEqual(d["source"], str(self.src))


if __name__ == "__main__":
    unittest.main()
