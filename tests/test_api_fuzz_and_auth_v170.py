"""The app's HTTP API under hostile and malformed input: the auth/CSRF matrix and a route fuzz (v1.7.0 ratchet).

The real HypnoMix app server (`python -m hypnomix.app.server`) runs in a child process whose home, hypnomix folders and
temporary folder are all inside one temporary folder (tests/_isolate.py moves this process; the child gets its own).

AUTH / CSRF. Every mutating POST route (every /api/... path named anywhere in hypnomix/app that needs the token,
including the dangerous ones: /api/app/shutdown, /api/diskcare/run, /api/update/download, /api/wiki/publish) is refused
(401/403) without the token, with a wrong token, and with the right token from a foreign Origin (403), and the server is
still up afterwards (a refused shutdown that shut it down fails here).

MALFORMED INPUT. Two layers:
  * transport (all POST routes, the dangerous ones too: these are refused before any route runs): invalid JSON, a JSON
    array / null / number, a non-numeric or negative Content-Length, a body shorter than its Content-Length, a chunked
    body, a body over the 1 MB limit;
  * semantic (every route except the ones in SIDE_EFFECTS, which start programs, reach the network or change the
    computer): {}, wrong field types, '../../etc/passwd', NUL bytes, a 200 KB string, out-of-range numbers.
Each answer must be a clean JSON response (4xx for the transport layer), never HTTP 500, never a Python traceback in the
body, and never slower than SLOW seconds. After every batch GET /daw/ must answer 200 (the API has no /api/ping; the page
route is the cheapest always-public request). Finally the repository's working tree must be exactly as before, and nothing
may appear in the folder that holds the temporary home: every file the server wrote is inside it.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "hypnomix" / "app"
SLOW = 20.0                      # seconds: an answer slower than this is a hang

# Routes whose semantic fuzz would start a program, reach the network, open a window or change the computer.
# Their auth and transport layers are still tested (both refuse before the route runs).
SIDE_EFFECTS = re.compile(
    r"shutdown|quit|restart|diskcare/(?:run|restore|clean)|update/|wiki/(?:publish|edit|settings)|/setup/|/store/"
    r"|reveal|pick|open|launch|engine|render|export|separate|stems|record|play|transport|midi|audio|device|scan|fix|apply"
    r"|retune|/tool|demo|handoff|chat/|voice|listen|speak|probe/|align/run|ab/(?:build|remake)|ableton|reaper|/live/"
    r"|m4l|push|upload|import|bounce|freeze|install|download|delete|remove|autosave|teach|create|generate|groove"
    r"|hypnojam|plugins|looper|/dj|modular|focus|stop|start|connect|sync|report|crash|mcp|send|post_|fetch|refresh"
    r"|youtube|spotify|cloud|share|login|logout|github|gemini|openai|anthropic|key|token|access/unlock|undo|redo"
    r"|/choose")                 # align/choose with no path opens a file dialog and waits for a person
# Real app bugs this fuzz found (v1.7.0 ratchet, Stream B), reported for a fix. Each entry is tolerated only for its
# route, and the test fails when the route answers cleanly again, so the entry must then be deleted.
KNOWN_BUGS = {
    # (all three found on 2026-12-12 are fixed: fx-chains non-text id, sounds/kit non-text id, tune-align preview path)
}
MARK = "hxfuzzmarker-v170"     # a name no real file has: a file called this outside the sandbox is an escape
DANGEROUS = ("/api/app/shutdown", "/api/diskcare/run", "/api/update/download", "/api/wiki/publish")
FOREIGN = "https://evil.example"


def api_paths() -> list[str]:
    """Every literal /api/... path named in hypnomix/app (the server and the handlers it dispatches to)."""
    found = set()
    for p in APP.rglob("*.py"):
        for m in re.finditer(r"""["'](/api/[A-Za-z0-9_./-]+)["']""", p.read_text(encoding="utf-8", errors="replace")):
            path = m.group(1).rstrip("/")
            if not path.endswith((".js", ".json", ".css")) and "//" not in path:
                found.add(path)
    found.update(DANGEROUS)
    return sorted(found)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class AppServer:
    """The real app server in a child process, in an isolated temporary home. Shared with the browser suite."""

    def __init__(self):
        self.td = tempfile.TemporaryDirectory(prefix="hx-api-fuzz-")
        self.root = Path(self.td.name) / "sandbox"          # the parent is ours alone: anything new beside root is an escape
        self.root.mkdir()
        self.home = self.root / "home"
        for d in ("home", "hm", "app", "tmp", "out", "user"):
            (self.root / d).mkdir()
        self.port = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HYPNOMIX_", "ANTHROPIC", "OPENAI", "GEMINI", "GOOGLE_API"))}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), HYPNOMIX_HOME=str(self.root / "hm"),
                   HYPNOMIX_APP_HOME=str(self.root / "app"), HYPNOMIX_USER_HOME=str(self.root / "user"),
                   HYPNOMIX_OUT=str(self.root / "out"), TMPDIR=str(self.root / "tmp"), TEMP=str(self.root / "tmp"),
                   TMP=str(self.root / "tmp"), HYPNOMIX_DAW="0", HYPNOMIX_DISKCARE="off", HYPNOMIX_TESTS_ROOT=str(self.root),
                   HYPNOMIX_UPDATE_URL="http://127.0.0.1:9/none", PYTHONFAULTHANDLER="1", PYTHONIOENCODING="utf-8",
                   NO_PROXY="*", PYTHONPATH=str(ROOT) + os.pathsep + os.environ.get("PYTHONPATH", ""))
        self.log = open(self.root / "server.log", "w+", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-m", "hypnomix.app.server", "--port", str(self.port), "--no-open",
                                      "--no-daw", "--home", str(self.root / "app")],
                                     cwd=str(self.root), env=env, stdout=self.log, stderr=subprocess.STDOUT)
        tok = self.root / "hm" / f"app-token-{self.port}"
        t0 = time.time()
        while time.time() - t0 < 60:
            if self.proc.poll() is not None:
                raise RuntimeError(f"the app server exited ({self.proc.returncode}):\n{self.log_text()}")
            if tok.exists() and tok.read_text(encoding="utf-8").strip():
                try:
                    if self.get("/daw/")[0] == 200:
                        break
                except OSError:
                    pass
            time.sleep(0.2)
        else:
            self.close()
            raise RuntimeError("the app server did not answer within 60 s:\n" + self.log_text())
        self.token = tok.read_text(encoding="utf-8").strip()
        self.base = f"http://127.0.0.1:{self.port}"

    def log_text(self):
        self.log.flush()
        return (self.root / "server.log").read_text(encoding="utf-8", errors="replace")[-4000:]

    def request(self, method, path, body=b"", headers=None, timeout=SLOW):
        last_err = None
        for attempt in range(6):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
            try:
                c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
                h = {"Host": f"127.0.0.1:{self.port}"}
                h.update(headers or {})
                if body is not None and "Content-Length" not in h and "Transfer-Encoding" not in h and method == "POST":
                    h["Content-Length"] = str(len(body))
                for k, v in h.items():
                    c.putheader(k, v)
                c.endheaders()
                if body:
                    try:
                        c.send(body)
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                        pass
                r = c.getresponse()
                return r.status, r.read(), dict(r.getheaders())
            except OSError as e:
                if getattr(e, "winerror", None) == 10048 and attempt < 5:
                    last_err = e
                    time.sleep(0.05 * (attempt + 1))
                    continue
                raise
            finally:
                c.close()
        raise last_err

    def get(self, path, token=False):
        return self.request("GET", path, None, {"X-Hypnomix": self.token} if token else {})

    def post(self, path, body, token=True, headers=None):
        h = {"Content-Type": "application/json"}
        if token:
            h["X-Hypnomix"] = self.token if token is True else token
        h.update(headers or {})
        raw = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        return self.request("POST", path, raw, h)

    def alive(self):
        return self.proc.poll() is None and self.get("/daw/")[0] == 200

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        self.log.close()
        for _ in range(10):                 # Windows lets go of a dead process's folder a moment late (WinError 32/5)
            try:
                self.td.cleanup()
                return
            except OSError:
                time.sleep(0.5)
        shutil.rmtree(self.td.name, ignore_errors=True)


def git_status():
    """The repository's untracked files (a write by the fuzz shows up here). Edits to tracked files are left out:
    other people may be editing the working tree while this runs, and the server never rewrites its own sources."""
    r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=str(ROOT), capture_output=True,
                       text=True, encoding="utf-8")
    return {ln[3:] for ln in r.stdout.splitlines() if ln.startswith("??")} if r.returncode == 0 else None


class ApiFuzzAndAuth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from tests import _isolate
            _isolate.isolate()
        except Exception:                      # noqa: BLE001  (run as a plain file: the child is isolated anyway)
            pass
        cls.git_before = git_status()
        cls.srv = AppServer()
        cls.parent_before = set(os.listdir(cls.srv.root.parent))
        cls.started = time.time()
        cls.paths = api_paths()

    @classmethod
    def tearDownClass(cls):
        cls.srv.close()

    def assertAlive(self, after):
        self.assertTrue(self.srv.alive(), f"the server stopped answering after {after}:\n{self.srv.log_text()}")

    def clean(self, path, status, raw, what):
        """None if the answer is clean, else one line saying what is wrong."""
        text = raw.decode("utf-8", errors="replace")
        if status >= 500:
            return f"POST {path} {what}: HTTP {status}: {text[:200]!r}"
        if "Traceback (most recent call last)" in text or re.search(r'File "[^"]+\.py", line \d+', text):
            return f"POST {path} {what}: a Python traceback leaked in the answer: {text[:200]!r}"
        if 400 <= status < 500 and status != 404:
            try:
                json.loads(text)
            except ValueError:
                return f"POST {path} {what}: HTTP {status} with a body that is not JSON: {text[:120]!r}"
        return None

    # ------------------------------------------------------------------ auth / CSRF
    def test_there_are_many_routes_and_the_dangerous_ones_are_among_them(self):
        self.assertGreater(len(self.paths), 100, "the route discovery found too few /api/ paths")
        for p in DANGEROUS:
            self.assertIn(p, self.paths)

    def test_mutating_routes_refuse_a_missing_or_wrong_token_and_a_foreign_origin(self):
        from hypnomix.app import access as AC
        bad = []
        guarded = [p for p in self.paths if AC.route_requires_token("POST", p)]
        self.assertGreater(len(guarded), 80)
        for p in guarded:
            for label, kw in (("no token", dict(token=False)), ("wrong token", dict(token="not-the-token")),
                              ("foreign Origin", dict(token=True, headers={"Origin": FOREIGN})),
                              ("cross-site fetch", dict(token=True, headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}))):
                status, raw, _ = self.srv.post(p, {}, **kw)
                if status not in (401, 403):
                    bad.append(f"POST {p} with {label}: HTTP {status} {raw[:100]!r}")
        self.assertAlive("the auth matrix")
        self.assertEqual(bad, [], f"{len(bad)} mutating routes did not refuse:\n" + "\n".join(bad[:60]))

    def test_the_dangerous_routes_are_refused_and_the_server_lives(self):
        for p in DANGEROUS:
            for kw in (dict(token=False), dict(token=True, headers={"Origin": FOREIGN}),
                       dict(token=True, headers={"Host": "evil.example"})):
                status, raw, _ = self.srv.post(p, {"confirm": True, "force": True}, **kw)
                self.assertIn(status, (401, 403), f"POST {p} {kw}: HTTP {status} {raw[:120]!r}")
            self.assertAlive(f"POST {p} without authority")

    def test_device_routes_refuse_a_foreign_origin_even_without_a_token(self):
        """The Max for Live / REAPER routes take no token; local() is what protects them from web pages."""
        from hypnomix.app import access as AC
        open_routes = sorted(set(AC.POST_DEVICE_ROUTES) | set(AC.POST_PUBLIC_ROUTES))
        bad = []
        for p in open_routes:
            for h in ({"Origin": FOREIGN}, {"Host": "evil.example"}, {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}):
                status, raw, _ = self.srv.post(p, {}, token=False, headers=h)
                if status != 403:
                    bad.append(f"POST {p} {h}: HTTP {status} {raw[:80]!r}")
        self.assertEqual(bad, [], "\n".join(bad))

    # ------------------------------------------------------------------ transport-level fuzz (every route)
    def test_malformed_requests_get_a_clean_4xx_on_every_route(self):
        cases = (
            ("invalid JSON", b"{not json", {}),
            ("a JSON array", b"[1, 2]", {}),
            ("JSON null", b"null", {}),
            ("a JSON number", b"7", {}),
            ("a NUL byte", b"\x00", {}),
            ("non-numeric Content-Length", b"{}", {"Content-Length": "abc"}),
            ("negative Content-Length", b"", {"Content-Length": "-5"}),
            ("a chunked body", b"2\r\n{}\r\n0\r\n\r\n", {"Transfer-Encoding": "chunked"}),
            ("a body over the limit", b'{"x":"' + b"A" * 1_000_100 + b'"}', {}),
        )
        bad = []
        for p in self.paths:
            if p in ("/api/daw/upload",):               # takes a raw body of its own (an upload), not JSON
                continue
            for what, body, h in cases:
                hh = {"Content-Type": "application/json", "X-Hypnomix": self.srv.token}
                hh.update(h)
                try:
                    status, raw, _ = self.srv.request("POST", p, body, hh)
                except (socket.timeout, TimeoutError):
                    bad.append(f"POST {p} {what}: no answer within {SLOW:.0f}s")
                    continue
                except (ConnectionError, http.client.HTTPException) as e:
                    if "over the limit" in what:     # it may answer 413 and close before reading the whole body
                        continue
                    # no usable length: the server refuses and closes without reading the body, which Windows may report
                    # to the client as an aborted/reset connection (WinError 10053/10054); the server's liveness is still checked
                    if "Content-Length" in what and isinstance(e, (ConnectionAbortedError, ConnectionResetError)):
                        continue
                    bad.append(f"POST {p} {what}: connection failed: {e!r}")
                    continue
                problem = self.clean(p, status, raw, what)
                if problem:
                    bad.append(problem)
                elif p not in ("/mcp", "/api/daw/push/frame-raw") and not (400 <= status < 500):
                    bad.append(f"POST {p} {what}: HTTP {status}, expected a 4xx refusal: {raw[:100]!r}")
            if p in DANGEROUS:
                self.assertAlive(f"malformed POSTs to {p}")
        self.assertAlive("the transport fuzz")
        self.assertEqual(bad, [], f"{len(bad)} unclean answers:\n" + "\n".join(bad[:80]))

    def test_a_body_shorter_than_its_content_length_is_refused_at_once(self):
        """The client says 40 bytes, sends 2 and closes its side: 400 'the body ended early', not a hang or a 500.
        (The check runs before any route, so three routes stand for all.)"""
        for p in ("/api/prefs", "/api/note", "/api/app/shutdown"):
            with socket.create_connection(("127.0.0.1", self.srv.port), timeout=SLOW) as sk:
                head = (f"POST {p} HTTP/1.1\r\nHost: 127.0.0.1:{self.srv.port}\r\nContent-Type: application/json\r\n"
                        f"X-Hypnomix: {self.srv.token}\r\nContent-Length: 40\r\n\r\n{{}}")
                sk.sendall(head.encode())
                sk.shutdown(socket.SHUT_WR)
                data = b""
                while True:
                    chunk = sk.recv(65536)
                    if not chunk:
                        break
                    data += chunk
            status = int(data.split(b" ", 2)[1]) if data.startswith(b"HTTP/") else 0
            self.assertEqual(status, 400, f"POST {p} with a short body: {data[:300]!r}")
            self.assertIn(b"ended early", data)
        self.assertAlive("short bodies")

    # ------------------------------------------------------------------ semantic fuzz (routes without side effects)
    def test_wrong_and_hostile_field_values_never_crash_a_route(self):
        keys = ("path", "file", "name", "id", "dir", "song", "set", "scan", "value", "amount", "index", "track", "clip",
                "text", "query", "kind", "mode", "url", "session", "folder", "preset", "chain", "decision")
        bodies = (
            ("{}", {}),
            ("path traversal", {k: "../../../../etc/passwd" for k in keys}),
            ("path traversal out of the home", {k: "../../../../" + MARK for k in keys}),
            ("absolute paths", {k: str(Path(tempfile.gettempdir()) / MARK) for k in keys}),
            ("NUL bytes", {k: "x\u0000y" for k in keys}),
            ("wrong types (objects)", {k: {"a": [1, None]} for k in keys}),
            ("wrong types (lists)", {k: [1, "2", None] for k in keys}),
            ("wrong types (numbers)", {k: 1e308 for k in keys}),
            ("negative and huge ints", {k: -(2 ** 63) for k in keys}),
            ("booleans", {k: True for k in keys}),
            ("a 200 KB string", {"text": "A" * 200_000, "name": "B" * 200_000}),
            ("unicode", {k: "\u202e\ud7ff\U0001f3b5" + "e\u0301" * 10 for k in keys}),
        )
        safe = [p for p in self.paths if not SIDE_EFFECTS.search(p)]
        self.assertGreater(len(safe), 20, "too few routes left to fuzz: is SIDE_EFFECTS too wide?")
        bad, slow = [], []
        for p in safe:
            for what, body in bodies:
                t = time.time()
                try:
                    status, raw, _ = self.srv.post(p, body)
                except (socket.timeout, TimeoutError):
                    bad.append(f"POST {p} {what}: no answer within {SLOW:.0f}s")
                    continue
                except (ConnectionError, http.client.HTTPException) as e:
                    bad.append(f"POST {p} {what}: connection failed: {e!r}")
                    continue
                if time.time() - t > 5:
                    slow.append(f"POST {p} {what}: {time.time() - t:.1f}s")
                problem = self.clean(p, status, raw, what)
                if problem:
                    bad.append(problem)
            if self.srv.proc.poll() is not None:
                self.fail(f"the server died during the fuzz of {p}:\n{self.srv.log_text()}")
        self.assertAlive("the semantic fuzz")
        known = {k: [b for b in bad if b.startswith(f"POST {k} ")] for k in KNOWN_BUGS}
        bad = [b for b in bad if not any(b.startswith(f"POST {k} ") for k in KNOWN_BUGS)]
        for k, hits in known.items():
            if hits:
                print(f"\nKNOWN BUG still present, {k}: {KNOWN_BUGS[k]} ({len(hits)} bodies)")
        fixed = [k for k, hits in known.items() if not hits and k in safe]
        self.assertEqual(fixed, [], "these known bugs are fixed: delete them from KNOWN_BUGS")
        if slow:
            print("\nslow answers (over 5 s):\n  " + "\n  ".join(slow))
        self.assertEqual(bad, [], f"{len(bad)} unclean answers from {len(safe)} routes:\n" + "\n".join(bad[:80]))

    def test_zz_nothing_was_written_outside_the_temporary_home(self):
        """Runs last (zz): the repository is unchanged and nothing appeared beside the temporary home."""
        self.assertAlive("the whole suite")
        after = set(os.listdir(self.srv.root.parent))
        new = sorted(after - self.parent_before - {"sandbox"})
        self.assertEqual(new, [], f"files appeared beside the temporary home: {new}")
        if self.git_before is not None:
            new_files = sorted(p for p in git_status() - self.git_before if not p.startswith("tests/"))
            self.assertEqual(new_files, [], "new files appeared in the repository during the fuzz")
        # the fuzz values carry MARK: no file or folder by that name may exist anywhere a traversal could reach
        places = [ROOT, ROOT.parent, Path(tempfile.gettempdir()), Path("/tmp"), self.srv.root.parent.parent]
        if os.environ.get("HX_TESTS_REAL_HOME"):
            real = Path(os.environ["HX_TESTS_REAL_HOME"])
            places += [real, real / ".hypnomix", real / "Documents" / "Hypnomix", real / "Documents"]
        escaped = [str(p / MARK) for p in places if (p / MARK).exists() or (p / (MARK + ".json")).exists()]
        self.assertEqual(escaped, [], "a fuzz value became a file outside the temporary home")


if __name__ == "__main__":
    unittest.main()
