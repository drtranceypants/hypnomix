"""Tests for the optional local stylesheet and script of the DAW page (<HypnoMix home>/studio/)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hypnomix.app import daw as DW


class PersonalFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"HYPNOMIX_HOME": str(self.home)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def page(self):
        return DW.page("tok", "n1").decode("utf-8")

    def test_nothing_loads_when_absent(self):
        html = self.page()
        self.assertNotIn("personal/", html)
        self.assertEqual(DW.handle_get("/daw/personal/personal.css", {}, "tok")[0], 404)
        self.assertEqual(DW.handle_get("/daw/personal/personal.js", {}, "tok")[0], 404)

    def test_files_load_last_when_present(self):
        (self.home / "studio").mkdir()
        (self.home / "studio" / "personal.css").write_text("body{color:red}", encoding="utf-8")
        (self.home / "studio" / "personal.js").write_text("window.X=1;", encoding="utf-8")
        html = self.page()
        css = html.index('href="personal/personal.css"')
        self.assertGreater(css, html.rindex('rel="stylesheet" href="css/'))
        self.assertLess(css, html.index("</head>"))
        js = html.index('<script src="personal/personal.js"></script>')
        self.assertGreater(js, html.rindex('<script src="js/'))
        code, body, ctype = DW.handle_get("/daw/personal/personal.css", {}, "tok")[:3]
        self.assertEqual((code, body), (200, b"body{color:red}"))
        self.assertIn("text/css", ctype)
        code, body, ctype = DW.handle_get("/daw/personal/personal.js", {}, "tok")[:3]
        self.assertEqual((code, body), (200, b"window.X=1;"))
        self.assertIn("javascript", ctype)

    def test_traversal_and_other_files_refused(self):
        (self.home / "studio").mkdir()
        (self.home / "studio" / "personal.css").write_text("x", encoding="utf-8")
        (self.home / "studio" / "other.css").write_text("secret", encoding="utf-8")
        (self.home / "prefs.json").write_text("{}", encoding="utf-8")
        for p in ("/daw/personal/other.css", "/daw/personal/../prefs.json", "/daw/personal/..%2Fprefs.json",
                  "/daw/personal/studio/personal.css", "/daw/personal/", "/daw/personal/./personal.css"):
            self.assertEqual(DW.handle_get(p, {}, "tok")[0], 404, p)


if __name__ == "__main__":
    unittest.main()
