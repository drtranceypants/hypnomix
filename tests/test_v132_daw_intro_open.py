"""Tests for the simplified Studio intro screen, immediate New Project (auto_name), and Open Existing Session popup."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW
from tests import _timeouts  # how long a Node.js script may run here (longer on CI)

ROOT = Path(__file__).resolve().parent.parent


class AutoNameAndStudioScanTests(unittest.TestCase):
    def test_next_session_name_avoids_existing_folders(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            self.assertEqual(DW._next_session_name(d, "Untitled"), "Untitled")
            (d / "Untitled").mkdir()
            self.assertEqual(DW._next_session_name(d, "Untitled"), "Untitled 2")
            (d / "Untitled 2").mkdir()
            self.assertEqual(DW._next_session_name(d, "Untitled"), "Untitled 3")

    def test_api_daw_new_auto_name_picks_free_name_in_default_sessions_dir(self):
        with tempfile.TemporaryDirectory() as td:
            sessions = Path(td) / "HypnoMix"
            sessions.mkdir()
            (sessions / "Untitled").mkdir()
            captured = {}

            def fake_new(folder, name, template=None):
                captured["folder"] = folder
                captured["name"] = name
                return {"connected": True, "state": "running", "pid": 1234}

            with mock.patch.object(DW, "default_sessions_dir", lambda: sessions), \
                 mock.patch.object(DW.ENGINE, "new_session", side_effect=fake_new), \
                 mock.patch.object(DW.ENGINE, "unsaved", lambda: False):
                code, res = DW.handle_post("/api/daw/new", {"auto_name": True, "name": "Untitled"})
            self.assertEqual(code, 200)
            self.assertTrue(res["connected"])
            self.assertEqual(Path(captured["folder"]).resolve(), sessions.resolve())
            self.assertEqual(captured["name"], "Untitled 2")

    def test_external_projects_scan_with_include_studio_finds_ardour_and_other_daws(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            studio_dir = base / "HypnoMix"
            song_a = studio_dir / "MyTrack"
            song_a.mkdir(parents=True)
            (song_a / "MyTrack.ardour").write_text("<Session/>", encoding="utf-8")
            other = base / "OtherProjects"
            other.mkdir()
            (other / "Beat.als").write_bytes(b"fake")
            (other / "Sketch.rpp").write_text("<REAPER_PROJECT/>", encoding="utf-8")

            with mock.patch.object(DW, "default_sessions_dir", lambda: studio_dir), \
                 mock.patch.object(DW, "external_projects_dir", lambda: base / "ext"), \
                 mock.patch.object(DW, "external_projects_file", lambda: base / "ext.json"):
                code, res = DW.external_projects_handle({"action": "scan", "folder": str(base), "include_studio": True})
            self.assertEqual(code, 200)
            names = {p["name"] for p in res["projects"]}
            self.assertIn("MyTrack", names)
            self.assertIn("Beat", names)
            self.assertIn("Sketch", names)


class DawIntroAndOpenPopupFrontendTests(unittest.TestCase):
    def test_app_js_parses_and_wires_intro_and_open_existing_dialog(self):
        app_js = ROOT / "hypnomix" / "app" / "daw" / "js" / "app.js"
        node = shutil.which("node")
        if node:
            r = subprocess.run([node, "--check", str(app_js)], capture_output=True, text=True, encoding="utf-8", timeout=_timeouts.scaled(30))
            self.assertEqual(r.returncode, 0, r.stderr)
        src = app_js.read_text(encoding="utf-8")
        for token in (
            "btnIntroNew",
            "btnIntroOpen",
            "HX.startQuickNewProject",
            "HX.openExistingSessionDialog",
            "btnScanLocalProjects",
            "btnBrowseSessionFile",
            "hxOpenDropZone",
            "include_studio: true",
            "auto_name: true",
        ):
            self.assertIn(token, src)
        css = (ROOT / "hypnomix" / "app" / "daw" / "css" / "live.css").read_text(encoding="utf-8")
        for cls in (".noeng-hero", ".hx-open-dlg", ".hx-open-drop", ".hx-open-item"):
            self.assertIn(cls, css)


if __name__ == "__main__":
    unittest.main()
