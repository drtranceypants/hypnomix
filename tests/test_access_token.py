"""Private access token and shared-computer protection for the local HypnoMix app server."""
import ast
import json
import os
import re
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hypnomix.app import access as AC
from hypnomix.app import daw_meters as DM
from hypnomix.app import server as S


def _call(base, path, body=None, token=None, headers=None):
    h = dict(headers or {})
    if token:
        h["X-Hypnomix"] = token
    if body is not None:
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers=h,
        method="POST" if body is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            raw = r.read()
            ctype = r.headers.get("Content-Type", "")
            return r.status, (json.loads(raw) if ctype.startswith("application/json") else raw), r.headers
    except urllib.error.HTTPError as e:
        raw = e.read() or b"{}"
        try:
            data = json.loads(raw)
        except ValueError:
            data = raw
        return e.code, data, e.headers


_PREFIX_SAMPLES = {
    "/audio/": "/audio/demo-scan/clip.wav",
    "/api/dawreview/": "/api/dawreview/state",
    "/api/store/": "/api/store/catalog",
    "/api/wiki/": "/api/wiki/article",
    "/api/teacher/": "/api/teacher/state",
    "/api/master/chain": "/api/master/chain/list",
    "/api/align/": "/api/align/status",
    "/daw/": "/daw/js/live.js",
    "/wiki/assets/": "/wiki/assets/songs.jpg",
}


def _discover_server_routes():
    """Enumerate every GET and POST route literal/prefix checked in hypnomix/app/server.py."""
    src = Path(S.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    found = {"GET": set(), "POST": set()}

    def _collect(func_node, method):
        for node in ast.walk(func_node):
            # u.path == "/..." or u.path in ("/...", ...)
            if isinstance(node, ast.Compare):
                left = node.left
                if isinstance(left, ast.Attribute) and left.attr == "path":
                    for comp in node.comparators:
                        if isinstance(comp, ast.Constant) and isinstance(comp.value, str):
                            found[method].add(comp.value)
                        elif isinstance(comp, (ast.Tuple, ast.List, ast.Set)):
                            for elt in comp.elts:
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                    found[method].add(elt.value)
            # u.path.startswith("/...")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "startswith":
                if isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "path":
                    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                        prefix = node.args[0].value
                        sample = _PREFIX_SAMPLES.get(prefix, prefix + ("item" if prefix.endswith("/") else "/item"))
                        found[method].add(sample)

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "do_GET":
            _collect(node, "GET")
        elif isinstance(node, ast.FunctionDef) and node.name == "do_POST":
            _collect(node, "POST")
    return found


class AccessTokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        os.environ["HYPNOMIX_APP_HOME"] = cls.td.name
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        cls.port = cls.srv.server_address[1]
        cls.srv.RequestHandlerClass = S.make_handler(cls.port)
        cls.base = f"http://127.0.0.1:{cls.port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.td.cleanup()
        os.environ.pop("HYPNOMIX_APP_HOME", None)

    def test_every_data_route_refuses_without_token_when_ask_code_is_on(self):
        """Enumerate every GET and POST route from server.py; every data route must return 403 without a token."""
        routes = _discover_server_routes()
        self.assertGreater(len(routes["GET"]), 20)
        self.assertGreater(len(routes["POST"]), 20)

        with mock.patch.object(AC, "ask_code_enabled", return_value=True):
            for path in sorted(routes["GET"]):
                if not AC.route_requires_token("GET", path):
                    continue
                if path == "/api/daw/meters":
                    # WebSocket route: also refuses without token (403)
                    c = DM.Client("127.0.0.1", self.port, "/api/daw/meters", origin=self.base)
                    self.assertEqual(c.status, 403, f"GET {path} did not refuse without token")
                    c.close()
                    continue
                code, _, _ = _call(self.base, path)
                self.assertEqual(code, 403, f"GET {path} returned {code} without token (expected 403)")

            for path in sorted(routes["POST"]):
                if not AC.route_requires_token("POST", path):
                    continue
                code, _, _ = _call(self.base, path, body={})
                self.assertEqual(code, 403, f"POST {path} returned {code} without token (expected 403)")

    def test_unlock_page_never_leaks_token_and_one_time_code_sets_httponly_samesite_strict_cookie(self):
        with mock.patch.object(AC, "ask_code_enabled", return_value=True):
            # Unauthenticated GET / returns the unlock page, never TOKEN, and sets no cookie
            code, page, hdrs = _call(self.base, "/")
            self.assertEqual(code, 200)
            self.assertNotIn(S.TOKEN.encode(), page)
            self.assertIsNone(hdrs.get("Set-Cookie"))
            # macOS-only release: the unlock screen names no Windows paths
            self.assertNotIn(b"Windows", page)
            self.assertNotIn(b"LOCALAPPDATA", page)

            # Wrong code is refused
            code, _, hdrs = _call(self.base, "/api/access/unlock", body={"code": "WRONG-CODE"})
            self.assertEqual(code, 403)
            self.assertIsNone(hdrs.get("Set-Cookie"))

            # Valid one-time code succeeds once and sets HttpOnly; SameSite=Strict cookie
            otc = AC.new_unlock_code()
            code, data, hdrs = _call(self.base, "/api/access/unlock", body={"code": otc})
            self.assertEqual(code, 200)
            self.assertTrue(data.get("unlocked"))
            cookie_hdr = hdrs.get("Set-Cookie", "")
            self.assertIn(f"{AC.COOKIE_NAME}=", cookie_hdr)
            self.assertIn("HttpOnly", cookie_hdr)
            self.assertIn("SameSite=Strict", cookie_hdr)
            self.assertIn("Path=/", cookie_hdr)

            # Replaying the same one-time code is refused
            code2, _, _ = _call(self.base, "/api/access/unlock", body={"code": otc})
            self.assertEqual(code2, 403)

            # The issued cookie unlocks GET / and data routes
            cookie_val = cookie_hdr.split(";", 1)[0]
            code, page2, _ = _call(self.base, "/", headers={"Cookie": cookie_val})
            self.assertEqual(code, 200)
            self.assertIn(S.TOKEN.encode(), page2)
            code, st, _ = _call(self.base, "/api/state", headers={"Cookie": cookie_val})
            self.assertEqual(code, 200)
            self.assertIn("scans", st)

    def test_default_mode_sets_httponly_samesite_strict_cookie_on_page_load(self):
        with mock.patch.object(AC, "ask_code_enabled", return_value=False):
            code, _, hdrs = _call(self.base, "/")
            self.assertEqual(code, 200)
            cookie_hdr = hdrs.get("Set-Cookie", "")
            self.assertIn(f"{AC.COOKIE_NAME}=", cookie_hdr)
            self.assertIn("HttpOnly", cookie_hdr)
            self.assertIn("SameSite=Strict", cookie_hdr)

    def test_token_file_permissions_posix_and_windows(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sub" / "app-token"
            AC.write_token_file("secret-token-123", path=p)
            self.assertEqual(AC.read_token_file(path=p), "secret-token-123")
            if sys.platform != "win32":
                mode = stat.S_IMODE(p.stat().st_mode)
                self.assertEqual(mode, 0o600)
                dir_mode = stat.S_IMODE(p.parent.stat().st_mode)
                self.assertEqual(dir_mode, 0o700)
            AC.remove_token_file(p, "another-copy")             # a copy that is not the file's owner leaves it
            self.assertTrue(p.exists())
            AC.remove_token_file(p, "secret-token-123")
            self.assertFalse(p.exists())

            # Windows ACL tightening uses icacls with /inheritance:r and /grant:r
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.dict(os.environ, {"USERNAME": "testuser"}), \
                 mock.patch("hypnomix.app.access.subprocess.run") as run_mock:
                AC.write_token_file("win-token", path=p)
                run_mock.assert_called_once()
                cmd = run_mock.call_args[0][0]
                self.assertEqual(cmd[0], "icacls")
                self.assertIn("/inheritance:r", cmd)
                self.assertIn("testuser:(R,W)", cmd)

    def test_no_token_in_urls_or_meter_ws_query(self):
        # Meter WebSocket refuses ?t=TOKEN in the URL
        c = DM.Client("127.0.0.1", self.port, f"/api/daw/meters?t={S.TOKEN}", origin=self.base)
        self.assertEqual(c.status, 403)
        body = c.buf                       # the body may come in a later packet than the head: read to the close
        c.sock.settimeout(5)
        while b"URL" not in body:
            chunk = c.sock.recv(4096)
            if not chunk:
                break
            body += chunk
        self.assertIn(b"URL", body)
        c.close()

        # live.js does not put ?t= in the WebSocket URL
        live_js = Path(S.__file__).with_name("daw") / "js" / "live.js"
        self.assertNotIn("/api/daw/meters?t=", live_js.read_text(encoding="utf-8"))

    def test_odd_cookie_from_another_local_program_does_not_hide_the_session(self):
        sid = AC.new_session()
        for raw in (f'a=b c; {AC.COOKIE_NAME}={sid}', f'{{"j":1}}; {AC.COOKIE_NAME}={sid}', f'x="q; {AC.COOKIE_NAME}={sid}'):
            self.assertTrue(AC.is_authorized({"Cookie": raw}, S.TOKEN), raw)
        self.assertFalse(AC.is_authorized({"Cookie": f"{AC.COOKIE_NAME}=nope"}, S.TOKEN))

    def test_sessions_are_capped_and_the_newest_stay(self):
        first = AC.new_session()
        for _ in range(AC.MAX_SESSIONS + 10):
            last = AC.new_session()
        self.assertLessEqual(len(AC._SESSIONS), AC.MAX_SESSIONS)
        self.assertFalse(AC.is_authorized({"Cookie": f"{AC.COOKIE_NAME}={first}"}, S.TOKEN))
        self.assertTrue(AC.is_authorized({"Cookie": f"{AC.COOKIE_NAME}={last}"}, S.TOKEN))

    def test_prefs_has_ask_code_switch(self):
        from hypnomix.workflow import prefs as P
        keys = {q["key"]: q for q in P.QUESTIONS}
        self.assertIn("access.ask_code", keys)
        self.assertEqual(keys["access.ask_code"]["ask"], "Ask for a code when another person on this computer opens HypnoMix")
        self.assertEqual(keys["access.ask_code"]["default"], "off")
        self.assertEqual(set(keys["access.ask_code"]["options"]), {"off", "on"})

    def test_header_auth_on_page_load_issues_session_cookie_and_unlock_page_makes_fresh_code(self):
        AC.reset_unlock_rate_limit()
        with mock.patch.object(AC, "ask_code_enabled", return_value=True):
            # Mac app case: sends X-Hypnomix on first GET / with no cookie -> gets page + Set-Cookie
            code, page, hdrs = _call(self.base, "/", token=S.TOKEN)
            self.assertEqual(code, 200)
            self.assertIn(S.TOKEN.encode(), page)
            cookie_hdr = hdrs.get("Set-Cookie", "")
            self.assertIn(f"{AC.COOKIE_NAME}=", cookie_hdr)
            self.assertIn("HttpOnly", cookie_hdr)
            self.assertIn("SameSite=Strict", cookie_hdr)

            # Subsequent request with that cookie succeeds without X-Hypnomix
            cookie_val = cookie_hdr.split(";", 1)[0]
            code, st, _ = _call(self.base, "/api/state", headers={"Cookie": cookie_val})
            self.assertEqual(code, 200)
            self.assertIn("scans", st)

            # Unauthenticated GET / generates a fresh code and writes it to the owner-only app-code file
            with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}):
                code, upage, _ = _call(self.base, "/")
                self.assertEqual(code, 200)
                self.assertNotIn(S.TOKEN.encode(), upage)
                cp = AC.unlock_code_path(port=self.port)
                self.assertTrue(cp.exists())
                if sys.platform != "win32":
                    self.assertEqual(stat.S_IMODE(cp.stat().st_mode), 0o600)
                fresh = cp.read_text(encoding="utf-8").strip()
                self.assertRegex(fresh, r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
                code, data, hdrs = _call(self.base, "/api/access/unlock", body={"code": fresh})
                self.assertEqual(code, 200)
                self.assertTrue(data.get("unlocked"))
                self.assertIn(f"{AC.COOKIE_NAME}=", hdrs.get("Set-Cookie", ""))

    def test_unlock_rate_limit_blocks_after_five_wrong_guesses(self):
        AC.reset_unlock_rate_limit()
        try:
            for i in range(AC.UNLOCK_MAX_FAILURES - 1):
                code, _, _ = _call(self.base, "/api/access/unlock", body={"code": f"BAD0-000{i}"})
                self.assertEqual(code, 403)
            code, data, _ = _call(self.base, "/api/access/unlock", body={"code": "BAD0-9999"})
            self.assertEqual(code, 429)
            self.assertIn("wait", data.get("error", "").lower())
            # Even a valid code is refused while rate-limited
            otc = AC.new_unlock_code()
            code, _, _ = _call(self.base, "/api/access/unlock", body={"code": otc})
            self.assertEqual(code, 429)
        finally:
            AC.reset_unlock_rate_limit()

    def test_ask_code_enabled_caches_by_mtime_and_fails_closed_on_corrupt_prefs(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "preferences.json"
            # Missing prefs file -> False (default off)
            self.assertFalse(AC.ask_code_enabled(prefs_path=p))

            # Valid prefs file with ask_code=on -> True, and cached on second call
            p.write_text(json.dumps({"access": {"ask_code": "on"}}), encoding="utf-8")
            self.assertTrue(AC.ask_code_enabled(prefs_path=p))
            with mock.patch.object(Path, "read_text", side_effect=AssertionError("should use mtime cache")):
                self.assertTrue(AC.ask_code_enabled(prefs_path=p))

            # Corrupt JSON -> fails closed (True)
            p.write_text("{not valid json", encoding="utf-8")
            self.assertTrue(AC.ask_code_enabled(prefs_path=p))

    def test_per_port_token_files_do_not_collide(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"HYPNOMIX_HOME": td}):
            p1 = AC.write_token_file("tok-default", port=8791)
            p2 = AC.write_token_file("tok-second", port=8799)
            self.assertNotEqual(p1, p2)
            self.assertEqual(p1.name, "app-token")
            self.assertEqual(p2.name, "app-token-8799")
            self.assertEqual(AC.read_token_file(port=8791), "tok-default")
            self.assertEqual(AC.read_token_file(port=8799), "tok-second")
            AC.remove_token_file(token="tok-second", port=8799)
            self.assertFalse(p2.exists())
            self.assertEqual(AC.read_token_file(port=8791), "tok-default")

    def test_switch_off_allows_get_data_routes_but_still_protects_post_data_routes(self):
        with mock.patch.object(AC, "ask_code_enabled", return_value=False):
            code, page, hdrs = _call(self.base, "/")
            self.assertEqual(code, 200)
            self.assertIn(S.TOKEN.encode(), page)
            self.assertIn(f"{AC.COOKIE_NAME}=", hdrs.get("Set-Cookie", ""))

            code, st, _ = _call(self.base, "/api/state")
            self.assertEqual(code, 200)
            self.assertIn("scans", st)

            # POST data routes still require token/cookie even with switch off
            for path in ("/api/decide", "/api/prefs", "/api/probe/start"):
                code, _, _ = _call(self.base, path, body={})
                self.assertEqual(code, 403, f"POST {path} returned {code} without token with switch off")


    def test_after_an_update_the_page_reloads_even_when_the_new_server_refuses_its_old_session(self):
        """With the switch on, the restarted server does not know the tab's cookie: waiting for the new version must
        still reload (onto the unlock page) instead of polling a 403 until it gives up."""
        js = (Path(S.__file__).resolve().parent / "update.js").read_text(encoding="utf-8")
        self.assertIn("s.current === target || (s.error && !s.current)", js)

if __name__ == "__main__":
    unittest.main()
