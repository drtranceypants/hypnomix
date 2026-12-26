"""What the app's own server gives the workspace: its files, what the guided setup found on this computer (never a key or a
path), the arguments and the answer on a tool row (never a key, never endless), and the line about the version being heard."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests import _isolate

SAVED = "made-up-for-this-test-and-no-real-one"          # stands in for a saved key


class WorkspaceServerTests(unittest.TestCase):
    def setUp(self):
        from hypnomix.app import chat as CH, cli_provider as CP, server as S, setup as SU
        self.CH, self.SU, self.S = CH, SU, S
        self.td = tempfile.TemporaryDirectory(prefix="hypnomix-workspace-")
        self.addCleanup(self.td.cleanup)
        home = Path(self.td.name)
        cli = dict(id="claude", name="Claude Code", available=True, login_cmd="claude", path="/private/place/claude")
        for p in (mock.patch.object(CH, "CONF", home / "ai.json"), mock.patch.object(SU, "STATE", home / "setup.json"),
                  mock.patch.dict(os.environ, {"HYPNOMIX_APP_HOME": str(home), "HYPNOMIX_HOME": str(home / "h")}),
                  mock.patch.object(CP, "detect_clis", lambda *a, **k: [dict(cli)]),
                  mock.patch.object(SU, "live_status", lambda: dict(installed=False, where="/private/place", ableton=True, teach_ready=False)),
                  mock.patch.object(SU, "reaper_status", lambda: dict(found=False, running=False))):
            p.start()
            self.addCleanup(p.stop)
        _isolate.fresh_chat()
        self.addCleanup(_isolate.fresh_chat)

    def serve(self, handler):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), None)
        srv.RequestHandlerClass = handler if isinstance(handler, type) else handler(srv.server_address[1])
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def ollama(self, body):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                raw = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass
        return self.serve(H) + "/api/tags"

    def test_the_files_of_the_workspace_are_served(self):
        base = self.serve(self.S.make_handler)
        for name in self.S.WORKSPACE_FILES:
            with urllib.request.urlopen(base + name, timeout=10) as r:
                kind = "text/css" if name.endswith(".css") else "text/javascript"
                self.assertTrue(r.headers["Content-Type"].startswith(kind), name)
                self.assertEqual(r.read(), (Path(self.S.__file__).parent / name[1:]).read_bytes(), name)

    def test_what_was_found_needs_the_page_and_carries_no_key_and_no_path(self):
        self.CH.update_settings({"provider": "openai", "key": SAVED})
        base = self.serve(self.S.make_handler)
        from hypnomix.app import access as AC
        with mock.patch.object(AC, "ask_code_enabled", lambda: True), self.assertRaises(urllib.error.HTTPError) as no:
            urllib.request.urlopen(base + "/api/setup/found", timeout=10)      # "Ask for a code" is on: like every other data route
        self.assertEqual(no.exception.code, 403)
        no.exception.close()
        with mock.patch.object(self.SU, "OLLAMA_URL", self.ollama('{"models": [{"name": "llama3:8b"}, {"name": "nomic-embed-text"}]}')):
            code, got = self.SU.handle_get("/api/setup/found", {})
        self.assertEqual(code, 200)
        self.assertEqual(got["ollama"], dict(found=True, running=True, models=["llama3:8b"]))
        self.assertEqual([k["id"] for k in got["keys"]], ["openai"])
        self.assertEqual(got["clis"], [dict(id="claude", name="Claude Code", available=True, login="claude")])
        self.assertTrue(got["daws"]["live"])
        text = json.dumps(got)
        for private in (SAVED, SAVED[-8:], "/private/place", self.td.name):
            self.assertNotIn(private, text)

    def test_ollama_that_does_not_answer_or_answers_nonsense_offers_no_model(self):
        for body in ("not json", "[]", '{"models": null}', '{"models": [1, {"name": ""}]}'):
            with mock.patch.object(self.SU, "OLLAMA_URL", self.ollama(body)):
                got = self.SU.ollama_status()
            self.assertEqual(got["models"], [], body)
            self.assertEqual(got["running"], body != "not json", body)
        with mock.patch.object(self.SU, "OLLAMA_URL", "http://127.0.0.1:9/api/tags"):
            self.assertFalse(self.SU.ollama_status()["running"])

    def test_a_tool_row_keeps_its_arguments_and_answer_without_a_key_and_cut(self):
        self.CH.update_settings({"provider": "openai", "key": SAVED})
        whole = f"found {SAVED} " + "x" * 9000
        with mock.patch.object(self.CH, "tool", lambda name, inp: whole):
            self.CH.run_tool("read_file", {"path": "/a/" + SAVED, "offset": 0})
        row = [i for i in self.CH.CHAT["items"] if i["kind"] == "tool"][-1]
        self.assertNotIn(SAVED, json.dumps(row))
        self.assertIn('"offset": 0', row["input"])
        self.assertTrue(row["output"].startswith("found "))
        self.assertLess(len(row["output"]), self.CH.TOOL_SHOWN_OUT + 60)
        self.assertIn("more characters", row["output"])

    def test_the_line_about_the_version_being_heard_is_not_the_persons_taste(self):
        from hypnomix.app import guidance as GD, taste_signals as SIG
        heard = []
        with mock.patch.object(GD, "heard", lambda text, *a: heard.append(text) or True):
            SIG.said("the vocal is too loud\n\n[Listening: Too Much Bass · Remix A · v2 at 1:24]", "c")
            SIG.said("I like [Listening: x] as a word", "c")
        self.assertEqual(heard, ["the vocal is too loud", "I like [Listening: x] as a word"])


if __name__ == "__main__":
    unittest.main()
