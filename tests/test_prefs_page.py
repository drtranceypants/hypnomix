"""Tests for r27-qa-prefs-and-app-shell: prefs clearing/validation, tool help cache, Back routing, favicon, header, hints."""
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path


def call(base, path, body=None, token=None, headers=None):
    h = dict(headers or {})
    if token:
        h["X-Hypnomix"] = token
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=h,
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read()
            ct = r.headers.get("Content-Type", "")
            return r.status, (json.loads(raw) if ct.startswith("application/json") else raw), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read() or b"{}"
        try:
            data = json.loads(raw)
        except ValueError:
            data = raw
        return e.code, data, e.headers


class PrefsAndAppShell(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls._old_home = os.environ.get("HYPNOMIX_HOME")
        cls._old_app = os.environ.get("HYPNOMIX_APP_HOME")
        os.environ["HYPNOMIX_HOME"] = str(Path(cls.td.name) / "hm")
        os.environ["HYPNOMIX_APP_HOME"] = str(Path(cls.td.name) / "app")
        from hypnomix.workflow import prefs as P
        cls.P = P
        cls._old_prefs_path = P.PREFS
        P.PREFS = Path(cls.td.name) / "hm" / "preferences.json"
        from hypnomix.app import server as S
        cls.S = S
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(port)
        cls.base = f"http://127.0.0.1:{port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.P.PREFS = cls._old_prefs_path
        if cls._old_home is None:
            os.environ.pop("HYPNOMIX_HOME", None)
        else:
            os.environ["HYPNOMIX_HOME"] = cls._old_home
        if cls._old_app is None:
            os.environ.pop("HYPNOMIX_APP_HOME", None)
        else:
            os.environ["HYPNOMIX_APP_HOME"] = cls._old_app
        cls.td.cleanup()

    def setUp(self):
        if self.P.PREFS.exists():
            self.P.PREFS.unlink()

    def test_m3_clear_answered_select_and_number(self):
        code, res, _ = call(self.base, "/api/prefs", {"review.style": "batch-low", "targets.lufs": "-12"}, self.S.TOKEN)
        self.assertEqual(code, 200)
        self.assertTrue(res.get("saved"))
        _, qs, _ = call(self.base, "/api/prefs")
        by_key = {q["key"]: q["value"] for q in qs}
        self.assertEqual(by_key["review.style"], "batch-low")
        self.assertEqual(by_key["targets.lufs"], -12)

        # Clear both back to unanswered
        code, res, _ = call(self.base, "/api/prefs", {"review.style": "", "targets.lufs": ""}, self.S.TOKEN)
        self.assertEqual(code, 200)
        self.assertTrue(res.get("saved"))
        _, qs, _ = call(self.base, "/api/prefs")
        by_key = {q["key"]: q["value"] for q in qs}
        self.assertIsNone(by_key["review.style"])
        self.assertIsNone(by_key["targets.lufs"])

        from hypnomix.app import ui
        self.assertNotIn("if (el.value !== '' || (el.tagName === 'INPUT' && !el.dataset.num))", ui.PAGE)

    def test_m4_prefs_errors_return_all_and_save_valid(self):
        code, res, _ = call(
            self.base,
            "/api/prefs",
            {"review.style": "batch-low", "targets.lufs": "abc", "targets.true_peak": "99"},
            self.S.TOKEN,
        )
        self.assertEqual(code, 400)
        self.assertIn("errors", res)
        self.assertEqual(len(res["errors"]), 2)
        err_keys = {e["key"] for e in res["errors"]}
        self.assertEqual(err_keys, {"targets.lufs", "targets.true_peak"})
        for e in res["errors"]:
            self.assertTrue(e.get("question"))
            self.assertTrue(e.get("message"))
            self.assertNotIn(e["key"], e["message"])

        # Valid answer must still have been saved
        _, qs, _ = call(self.base, "/api/prefs")
        by_key = {q["key"]: q["value"] for q in qs}
        self.assertEqual(by_key["review.style"], "batch-low")

        from hypnomix.app import ui
        self.assertIn("aria-invalid", ui.PAGE)
        self.assertIn("pref-err", ui.PAGE)

    def test_m9_help_cache_warms_in_background(self):
        self.assertTrue(hasattr(self.S, "warm_help_cache"), "server.warm_help_cache missing")
        self.S._HELP.clear()
        t = self.S.warm_help_cache(cmds=["prefs"])
        t.join(timeout=15)
        self.assertIn("prefs", self.S._HELP)
        self.assertTrue(self.S._HELP["prefs"].strip())

    def test_m13_tools_hash_routing_for_back_button(self):
        from hypnomix.app import ui
        self.assertIn("#tools/", ui.PAGE)
        self.assertIn("v.startsWith('tools/')", ui.PAGE)

    def test_c1_favicon_served_and_linked(self):
        code, page, _ = call(self.base, "/")
        self.assertEqual(code, 200)
        self.assertIn(b'<link rel="icon" href="data:image/svg+xml,', page)
        code, icon, hdrs = call(self.base, "/favicon.ico")
        self.assertEqual(code, 200)
        self.assertIn("image/svg+xml", hdrs.get("Content-Type", ""))
        self.assertIn(b"<svg", icon)

    def test_c2_header_does_not_wrap(self):
        # 0.4.6 (5c3cfbe): the tabs wrap onto a second row instead of scrolling sideways behind a hidden
        # scrollbar, which left Teacher/Live/Tools/Store/Setup unreachable at 1024 px. No tab is ever hidden.
        from hypnomix.app import ui
        self.assertIn("header nav{display:flex;gap:4px;flex-wrap:wrap;", ui.PAGE)
        self.assertNotIn("header nav{display:flex;gap:4px;flex-wrap:nowrap;overflow-x:auto", ui.PAGE)
        # the other header items (version, Report a problem, disk) keep one line too: the nav is what shrinks
        self.assertIn("header>:not(nav){flex-shrink:0;white-space:nowrap}", ui.PAGE)

    def test_c4_free_text_prefs_use_per_question_hint(self):
        from hypnomix.app import ui
        self.assertNotIn('placeholder="names, separated by commas"', ui.PAGE)
        _, qs, _ = call(self.base, "/api/prefs")
        free = [q for q in qs if q.get("options") is None]
        self.assertTrue(free)
        hints = [q.get("hint") for q in free]
        self.assertTrue(all(hints), f"expected hint on every free-text pref: {hints}")
        self.assertGreater(len(set(hints)), 1)


if __name__ == "__main__":
    unittest.main()
