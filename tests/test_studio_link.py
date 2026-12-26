"""Studio Link (hypnomix/app/studio_link.py): off until switched on, nothing but its own routes on the second server, no
way in without a pairing code or a token, and the open session read and changed truthfully.

The stand-in engine answers with the shapes a real engine 0.5.0 gave (recorded on its silent backend), including what is
easy to get wrong: mute, solo and the transport change a moment AFTER the engine says yes, silence is null, and pan runs from
0 (right) to 1 (left). The last class repeats the round trip against a real engine when HYPNOMIX_LIVE_ENGINE names one."""
import contextlib
import http.client
import io
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hypnomix.app import access as AC
from hypnomix.app import server as S
from hypnomix.app import studio_link as SL
from hypnomix.core.tools import stop_process
from tests import test_daw_meters as TDM
from tests._fixtures import new_folder

ENGINE = os.environ.get("HYPNOMIX_LIVE_ENGINE", "")
MAP = {"tempos": [{"time": 0.0, "sample": 0, "bbt": {"bar": 1, "beat": 1, "ticks": 0}, "quarters": 0.0, "bpm": 120.0, "bpmEnd": 120.0,
                   "ramped": False, "noteType": 4, "quarterBpm": 120.0}],
       "meters": [{"time": 0.0, "bbt": {"bar": 1, "beat": 1, "ticks": 0}, "divisionsPerBar": 4, "noteValue": 4}], "bbtMarkers": []}


class FakeEngine:
    LAG = 0.05                       # the real engine applies these a moment after it answers

    def __init__(self):
        self.mode, self.up, self.busy, self.calls, self.refuse = "engine", True, False, [], set()
        self.rolling, self.sample, self.later = False, 180000, []
        self.routes = [{"id": "23", "name": "Master", "type": "bus", "db": 0.0, "pan": 0.5, "mute": False, "solo": False, "peak": -3.0},
                       {"id": "117", "name": "Drums", "type": "audio_track", "db": -3.0, "pan": 0.5, "mute": False, "solo": False, "peak": -8.25},
                       {"id": "187", "name": "Click", "type": "midi_track", "db": -193.0, "pan": None, "mute": False, "solo": False, "peak": None}]

    def connected(self):
        return self.up

    def url(self):
        return "http://127.0.0.1:9/mcp"

    def unsaved(self):
        return any(tool.startswith("track_set") for tool, _ in self.calls)

    def call(self, *a, **k):
        return {}                    # no meter stream

    def after(self, change):
        self.later.append((time.monotonic() + self.LAG, change))

    def rpc(self, payload, timeout=8.0):
        if self.busy:
            return 502, b'{"jsonrpc": "2.0", "id": null, "error": {"code": -32000, "message": "engine unreachable at /secret/path"}}'
        for due, change in [x for x in self.later if x[0] <= time.monotonic()]:
            change()
        self.later = [x for x in self.later if x[0] > time.monotonic()]
        return 200, json.dumps([self.one(m) for m in payload]).encode()

    def one(self, m):
        tool, a = m["params"]["name"], m["params"]["arguments"]
        self.calls.append((tool, a))
        r = next((r for r in self.routes if r["id"] == a.get("id")), None)
        if tool in self.refuse or ("id" in a and r is None):
            return {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32602, "message": "no: /secret/path"}}
        at = {"rolling": self.rolling, "sample": self.sample, "state": "rolling" if self.rolling else "stopped", "bpm": 120}
        d = {}
        if tool == "session_get_info":
            d = {"sessionName": "Blue Room", "sampleRate": 48000, "transport": at}
        elif tool == "transport_get_state":
            d = at
        elif tool == "tempo_get_map":
            d = MAP
        elif tool == "tracks_list":
            d = {"tracks": [{k: x[k] for k in ("id", "name", "type")} | {"hidden": False} for x in self.routes]}
        elif tool == "track_get_info":
            d = {"id": r["id"], "name": r["name"], "fader": {"db": r["db"]}, "pan": None if r["pan"] is None else {"position": r["pan"]},
                 "mute": r["mute"], "solo": r["solo"]}
        elif tool == "meters_get":
            d = {"routes": [{"id": x["id"], "peakDb": x["peak"]} for x in self.routes[1:]], "master": {"id": "23", "peakDb": -3.0, "rmsDb": -6.0}}
        elif tool == "track_set_fader_db":
            r["db"] = a["db"]
        elif tool == "track_set_pan":
            r["pan"] = a["position"]
        elif tool in ("track_set_mute", "track_set_solo"):
            self.after(lambda: r.__setitem__(tool[len("track_set_"):], a["value"]))
        elif tool in ("transport_play", "transport_stop"):
            self.after(lambda: setattr(self, "rolling", tool == "transport_play"))
        elif tool == "transport_goto_start":                       # it is there first, stopped, and goes on playing after
            was, self.rolling, self.sample = self.rolling, False, 0
            self.after(lambda: setattr(self, "rolling", was))
        return {"jsonrpc": "2.0", "id": m["id"], "result": {"structuredContent": d}}

    def writes(self):
        return [c for c in self.calls if "_set_" in c[0] or c[0] in ("transport_play", "transport_stop", "transport_goto_start")]


class Base(unittest.TestCase):
    """Studio Link switched on for this computer's loopback address, on a free port, with everything saved in a temp folder."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path = Path(td.name) / "private" / "studio-link.json"
        self.engine = FakeEngine()
        self.studio = self.make()
        self.studio.set_on(True)
        self.addCleanup(lambda: self.studio.stop())
        self.port = int(self.studio.status()["addresses"][0].rsplit(":", 1)[1])

    def make(self):
        return SL.StudioLink(0, S._READ_WATCHDOG, path=self.path, engine=self.engine, addresses=lambda: ["127.0.0.1"])

    def call(self, method, route, body=None, token=None, headers=None, raw=None, base=SL.BASE, port=None):
        c = http.client.HTTPConnection("127.0.0.1", port or self.port, timeout=10)
        h = dict(headers or {})
        if token:
            h["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        if data is not None:
            h.setdefault("Content-Type", "application/json")
        try:
            c.request(method, base + route, data, {k: v for k, v in h.items() if v is not None})
            r = c.getresponse()
            out = r.read()
        finally:
            c.close()
        self.assertEqual(r.getheader("Content-Type"), "application/json; charset=utf-8")
        return r.status, json.loads(out)

    def pair(self, device="Test phone"):
        code, answer = self.call("POST", "pair", {"code": self.studio.pairing.new_code(), "device": device})
        self.assertEqual(code, 200, answer)
        return answer["token"]

    def refused(self, answer, status):
        self.assertEqual(answer[0], status, answer)
        self.assertEqual(list(answer[1]), ["error"])
        self.assertNotIn("/secret", answer[1]["error"])


class OffByDefault(unittest.TestCase):
    def test_the_app_listens_on_loopback_only_until_it_is_switched_on(self):
        """The real app, started as people start it: every server it starts is on 127.0.0.1, and Studio Link says off."""
        td = str(new_folder())
        self.addCleanup(shutil.rmtree, td, ignore_errors=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = dict(os.environ, HOME=td, USERPROFILE=td, HYPNOMIX_HOME=f"{td}/hx", HYPNOMIX_APP_HOME=f"{td}/songs", HYPNOMIX_DAW="0")
        code = ("import sys, socketserver\n"
                "real = socketserver.TCPServer.server_bind\n"
                "def bind(self):\n    real(self); print('BOUND', self.server_address[0], file=sys.stderr, flush=True)\n"
                "socketserver.TCPServer.server_bind = bind\n"
                "from hypnomix.app import server\n"
                f"sys.argv = ['app', '--no-open', '--port', '{port}']\nserver.main()\n")
        log = Path(td) / "log"
        with open(log, "wb") as f:
            p = subprocess.Popen([sys.executable, "-c", code], cwd=Path(S.__file__).parents[2], env=env, stdout=f, stderr=f)
        try:
            token = Path(td) / "hx" / f"app-token-{port}"
            end = time.time() + 60
            while not (token.exists() and b"HypnoMix app:" in log.read_bytes()) and time.time() < end and p.poll() is None:
                time.sleep(0.1)
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            c.request("GET", "/api/studio-link", headers={"X-Hypnomix": token.read_text(encoding="utf-8").strip()})
            st = json.loads(c.getresponse().read())
            c.close()
            self.assertEqual((st["on"], st["addresses"], st["code"], st["devices"]), (False, [], None, []))
        finally:
            stop_process(p)         # on Windows the python of a venv is a wrapper: what is behind it holds the log
        text = log.read_text(encoding="utf-8")
        self.assertEqual({x.split()[1] for x in text.splitlines() if x.startswith("BOUND")}, {"127.0.0.1"}, text)      # and the probes' UDP
        self.assertNotIn("Studio Link", text)

    def test_the_flag_takes_only_a_private_address(self):
        for bad in ("0.0.0.0", "8.8.8.8", "127.0.0.1", "::", "example.com", ""):
            err = io.StringIO()
            with mock.patch.object(sys, "argv", ["app", "--no-open", "--studio-link", bad]), contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit):
                    S.main()
            self.assertIn("private", err.getvalue(), bad)

    def test_which_addresses_count_as_private(self):
        for good in ("10.1.2.3", "172.16.0.1", "172.31.9.9", "192.168.1.20", "169.254.3.4", "100.64.0.1", "100.127.255.254"):
            self.assertTrue(SL.shareable(good), good)
        for bad in ("0.0.0.0", "127.0.0.1", "8.8.8.8", "172.32.0.1", "100.63.0.1", "100.128.0.1", "192.169.0.1", "255.255.255.255", "fe80::1", "x"):
            self.assertFalse(SL.shareable(bad), bad)
        for a in SL.own_addresses():
            self.assertTrue(SL.shareable(a), a)

    def test_a_saved_file_that_makes_no_sense_means_off_and_nobody_paired(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.json"
            for text in ("", "{", "[]", '{"on": true}', '{"on": 1, "devices": []}', '{"on": true, "devices": [{"id": "a", "name": "b", "paired": 1, "sha256": ""}]}'):
                p.write_text(text, encoding="utf-8")
                pairing = SL.Pairing(p)
                self.assertEqual((pairing.on, pairing.devices()), (False, []), text)


class WhoGetsIn(Base):
    def test_hello_says_who_it_is_and_nothing_about_the_session(self):
        code, d = self.call("GET", "hello")
        self.assertEqual(code, 200)
        self.assertEqual(set(d), {"product", "version", "link_version", "name"})
        self.assertEqual(d["link_version"], 1)
        self.assertEqual(self.engine.calls, [])

    def test_without_a_valid_token_every_other_route_is_401_and_reaches_nothing(self):
        token = self.pair()
        for headers in ({}, {"Authorization": "Bearer "}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {token}"},
                        {"Authorization": token}, {"Authorization": f"Bearer {token}x"}, {"X-Hypnomix": S.TOKEN}, {"Cookie": f"token={token}"}):
            for method, route in (("GET", "state"), ("POST", "transport"), ("POST", "track"), ("POST", "unpair")):
                self.refused(self.call(method, route, {"action": "play"} if method == "POST" else None, headers=headers), 401)
        self.assertEqual(self.engine.calls, [])

    def test_the_token_in_the_address_does_not_count(self):
        self.refused(self.call("GET", f"state?token={self.pair()}"), 401)

    def test_a_code_works_once(self):
        code = self.studio.pairing.new_code()
        self.assertEqual(self.call("POST", "pair", {"code": code, "device": "A"})[0], 200)
        self.assertIsNone(self.studio.status()["code"])
        self.refused(self.call("POST", "pair", {"code": code, "device": "B"}), 403)

    def test_a_code_expires_and_there_is_none_until_one_is_asked_for(self):
        now = [1000.0]
        self.studio.pairing._now = lambda: now[0]
        self.refused(self.call("POST", "pair", {"code": "000000", "device": "A"}), 403)
        code = self.studio.pairing.new_code()
        now[0] += SL.CODE_SECONDS
        self.refused(self.call("POST", "pair", {"code": code, "device": "A"}), 403)

    def test_five_wrong_codes_close_the_door_for_a_minute_even_to_the_right_one(self):
        now = [1000.0]
        self.studio.pairing._now = lambda: now[0]
        code = self.studio.pairing.new_code()
        wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
        for _ in range(5):
            self.refused(self.call("POST", "pair", {"code": wrong, "device": "A"}), 403)
        self.refused(self.call("POST", "pair", {"code": code, "device": "A"}), 429)
        now[0] += SL.WRONG_WINDOW
        self.assertEqual(self.call("POST", "pair", {"code": code, "device": "A"})[0], 200)

    def test_a_guesser_cannot_keep_the_owner_out(self):
        pairing, now = self.studio.pairing, [1000.0]
        pairing._now = lambda: now[0]
        with self.assertRaises(SL.Refused):                        # no code is out: nothing to guess, nothing counted
            pairing.pair("000000", "A", "10.0.0.66")
        self.assertEqual(pairing._wrong, {})
        code = pairing.new_code()
        wrong = f"{(int(code) + 1) % 10 ** 6:06d}"

        def guess(address, code=wrong):
            with self.assertRaises(SL.Refused) as r:
                pairing.pair(code, "A", address)
            return r.exception.status
        self.assertEqual([guess("10.0.0.66") for _ in range(7)], [403] * 5 + [429] * 2)
        self.assertEqual(guess("10.0.0.66", code), 429)
        self.assertTrue(pairing.pair(code, "The owner", "10.0.0.7"))      # another address is not held back
        pairing.new_code()                                         # and a new code starts afresh for everyone
        self.assertEqual(guess("10.0.0.66", "000000" if pairing.code()[0] != "000000" else "000001"), 403)

    def test_a_code_ends_after_fifty_wrong_ones_from_anywhere(self):
        pairing = self.studio.pairing
        code = pairing.new_code()
        wrong = f"{(int(code) + 1) % 10 ** 6:06d}"
        for i in range(SL.WRONG_TOTAL):
            self.assertIsNotNone(pairing.code(), i)
            with self.assertRaises(SL.Refused):
                pairing.pair(wrong, "A", f"10.0.0.{i}")
        self.assertIsNone(pairing.code())
        with self.assertRaises(SL.Refused):
            pairing.pair(code, "A", "10.0.0.200")
        self.assertTrue(pairing.pair(pairing.new_code(), "A", "10.0.0.200"))

    def test_codes_and_tokens_are_compared_in_constant_time(self):
        token = self.pair()
        with mock.patch.object(SL.hmac, "compare_digest", wraps=SL.hmac.compare_digest) as same:
            self.call("GET", "state", token=token)
            self.assertEqual(same.call_count, 1)
            self.call("POST", "pair", {"code": "123456", "device": "A"})
            self.assertEqual(same.call_count, 2)

    def test_only_a_hash_of_the_token_is_kept_in_a_file_only_the_owner_can_read(self):
        token = self.pair("Test\nphone")
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn(token, text)
        self.assertEqual(self.studio.status()["devices"][0]["name"], "Test phone")
        self.assertNotIn("sha256", json.dumps(self.studio.status()))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_paired_device_stays_paired_after_a_restart_and_a_forgotten_one_does_not(self):
        kept, dropped = self.pair("Kept"), self.pair("Dropped")
        gone = next(d["id"] for d in self.studio.status()["devices"] if d["name"] == "Dropped")
        self.assertEqual(SL.handle_post(self.studio, "/api/studio-link/forget", {"id": gone})[0], 200)
        self.refused(self.call("GET", "state", token=dropped), 401)
        self.studio.stop()
        self.studio = self.make()
        self.assertTrue(self.studio.pairing.on)
        self.studio.start()
        port = int(self.studio.status()["addresses"][0].rsplit(":", 1)[1])
        self.assertEqual(self.call("GET", "state", token=kept, port=port)[0], 200)
        self.refused(self.call("GET", "state", token=dropped, port=port), 401)

    def test_unpair_ends_the_token(self):
        token = self.pair()
        self.assertEqual(self.call("POST", "unpair", {}, token=token), (200, {"unpaired": True}))
        self.refused(self.call("GET", "state", token=token), 401)

    def test_a_pairing_that_cannot_be_saved_is_not_given_out(self):
        with mock.patch.object(SL.AC, "_write_owner_only", side_effect=OSError(28, "No space left")):
            self.refused(self.call("POST", "pair", {"code": self.studio.pairing.new_code(), "device": "A"}), 503)
        self.assertEqual(self.studio.status()["devices"], [])

    def test_no_other_route_of_the_app_is_there(self):
        token = self.pair()
        for path in ("/", "/daw/", "/api/state", "/api/prefs", "/api/studio-link", "/mcp", "/api/link/v1", "/api/link/v1/", "/api/link/v1/state/",
                     "/api/link/v2/state", "/api/link/v1/../../state", "/api/link/v1/%73tate"):
            for method in ("GET", "POST"):
                self.refused(self.call(method, path, token=token, base=""), 404)

    def test_browsers_and_foreign_hosts_are_refused(self):
        token = self.pair()
        for h in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "same-origin"}, {"Host": "evil.example"},
                  {"Host": "evil.example:8791"}, {"Host": "10.0.0.9"}, {"Host": "local"[:0]}, {"Host": "a.ts.net.evil.example"}):
            self.refused(self.call("GET", "hello", headers=h), 403)
            self.refused(self.call("GET", "state", token=token, headers=h), 403)
        for host in ("127.0.0.1", "studio-mac", "Studio-Mac.local:8791", "mac.tail1234.ts.net"):
            self.assertEqual(self.call("GET", "hello", headers={"Host": host})[0], 200, host)

    def test_a_caller_from_a_public_address_is_dropped(self):
        server = next(iter(self.studio._servers.values()))
        self.assertFalse(server.verify_request(None, ("8.8.8.8", 5)))
        self.assertTrue(server.verify_request(None, ("192.168.1.7", 5)))
        self.assertTrue(server.verify_request(None, ("100.100.1.1", 5)))


class BadRequests(Base):
    def test_malformed_bodies_are_refused_and_change_nothing(self):
        token = self.pair()
        for raw in (b"", b"{", b"[]", b"null", b"3", b'{"action": "play", "action": "stop"}', b'{"action": NaN}', b"\xff\xfe", b'"play"', b"[" * 4000):
            self.refused(self.call("POST", "transport", raw=raw, token=token), 400)
            self.refused(self.call("POST", "track", raw=raw, token=token), 400)
            self.refused(self.call("POST", "pair", raw=raw), 400)
        for body in ({}, {"action": "record"}, {"action": 1}, {"action": ["play"]}, {"action": "play", "x": 1}):
            self.refused(self.call("POST", "transport", body, token=token), 400)
        for body in ({}, {"id": "117"}, {"id": 117, "mute": True}, {"id": "117", "gain_db": "0"}, {"id": "117", "gain_db": True}, {"id": "117", "gain_db": 6.01},
                     {"id": "117", "gain_db": -120.5}, {"id": "117", "gain_db": 10 ** 400}, {"id": "117", "pan": 1.1}, {"id": "117", "mute": 1},
                     {"id": "117", "solo": None}, {"id": "117", "mute": True, "name": "x"}, {"id": "117", "gain_db": -1, "pan": 9}):
            self.refused(self.call("POST", "track", body, token=token), 400)
        for body in ({"code": "12345", "device": "A"}, {"code": 123456, "device": "A"}, {"code": "12345६", "device": "A"}, {"code": "123456"},
                     {"code": "123456", "device": ""}, {"code": "123456", "device": "x" * 65}, {"code": "123456", "device": "A", "x": 1}):
            self.refused(self.call("POST", "pair", body), 400)
        self.assertEqual(self.engine.writes(), [])

    def test_a_body_must_say_it_is_json(self):
        token, code = self.pair(), self.studio.pairing.new_code()
        for kind in (None, "", "text/plain", "application/x-www-form-urlencoded", "multipart/form-data", "text/json", "application/jsonp"):
            h = {"Content-Type": kind}
            self.refused(self.call("POST", "pair", {"code": code, "device": "A"}, headers=h), 415)
            self.refused(self.call("POST", "transport", {"action": "play"}, token=token, headers=h), 415)
            self.refused(self.call("POST", "track", {"id": "117", "mute": True}, token=token, headers=h), 415)
            self.refused(self.call("POST", "unpair", {}, token=token, headers=h), 415)
        self.assertEqual(self.engine.writes(), [])
        self.assertEqual(self.call("POST", "transport", {"action": "play"}, token=token, headers={"Content-Type": "Application/JSON; charset=utf-8"})[0], 200)
        self.assertEqual(self.call("POST", "unpair", token=token)[0], 200)      # nothing sent, nothing to name

    def test_half_a_character_pair_breaks_nothing(self):
        lone = "\ud800"
        token = self.pair("Phone " + lone)
        self.assertEqual(self.studio.status()["devices"][0]["name"], "Phone")
        self.refused(self.call("POST", "track", {"id": lone, "mute": True}, token=token), 404)
        self.refused(self.call("POST", "transport", {"action": lone}, token=token), 400)
        self.refused(self.call("POST", "pair", {"code": lone * 6, "device": "A"}), 400)
        self.refused(self.call("POST", "track", {"id": "117", lone: 1}, token=token), 400)
        self.engine.routes[1]["name"] = "Drums " + lone
        time.sleep(1.1)
        d = self.call("GET", "state", token=token)[1]
        self.assertEqual(d["tracks"][0]["name"], "Drums ?")

    def test_too_large_is_413_and_a_wrong_method_405(self):
        token = self.pair()
        self.refused(self.call("POST", "track", raw=b" " * (SL.MAX_BODY + 1), token=token), 413)
        self.refused(self.call("POST", "transport", raw=b" " * 300_000, token=token), 413)
        for method, route in (("GET", "transport"), ("POST", "state"), ("GET", "pair"), ("DELETE", "track"), ("PUT", "hello"), ("TRACE", "hello")):
            self.refused(self.call(method, route, token=token), 405)

    def test_odd_framing_is_refused_and_the_connection_is_not_reused(self):
        token = self.pair()
        auth = f"POST /api/link/v1/transport HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {token}\r\n"
        body = '{"action": "play"}'
        hidden = f"GET /api/link/v1/state HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {token}\r\n\r\n"
        for head in ("Transfer-Encoding: chunked\r\n", "", f"Content-Length: {len(body)}\r\nContent-Length: 3\r\n", "Content-Length: -1\r\n",
                     "Content-Length: +5\r\n", f"Content-Length: {len(body)}\r\nTransfer-Encoding: chunked\r\n"):
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
                s.sendall((auth + head + "\r\n" + body + hidden).encode())
                got = b""
                while chunk := s.recv(65536):
                    got += chunk
            self.assertTrue(got.startswith(b"HTTP/1.1 400 "), (head, got))
            self.assertEqual(got.count(b"HTTP/1.1 "), 1, head)
        self.assertEqual(self.engine.writes(), [])

    def test_a_request_that_never_ends_is_cut_off(self):
        with mock.patch.object(SL, "READ_SECONDS", 0.3), socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
            s.sendall(b"GET /api/link/v1/hello HTTP/1.1\r\n")
            began = time.monotonic()
            self.assertEqual(s.recv(100), b"")
            self.assertLess(time.monotonic() - began, 5)

    def test_only_so_many_connections_at_once(self):
        held = [socket.create_connection(("127.0.0.1", self.port), timeout=10) for _ in range(SL.MAX_CONNECTIONS)]
        try:
            time.sleep(0.3)
            with socket.create_connection(("127.0.0.1", self.port), timeout=10) as s:
                self.assertEqual(s.recv(10), b"")
        finally:
            for s in held:
                s.close()
        end = time.time() + 5
        while time.time() < end:                                   # room again once they hang up
            try:
                if self.call("GET", "hello")[0] == 200:
                    return
            except (OSError, http.client.HTTPException):
                time.sleep(0.05)
        self.fail("no room after the others left")


class TheSession(Base):
    def test_the_state_of_the_open_session(self):
        code, d = self.call("GET", "state", token=self.pair())
        self.assertEqual(code, 200)
        self.assertEqual(d["session"], {"name": "Blue Room", "sample_rate": 48000.0, "dirty": False})
        self.assertEqual(d["transport"], {"rolling": False, "bpm": 120.0, "bar": 2, "beat": 4})      # 3.75 s at 120 in 4/4
        self.assertIsNone(d["meters"])                             # no meter stream: loudness is not known, and not guessed
        self.assertEqual(d["tracks"], [                            # the master is not a track; silence is -120, no pan is null
            {"id": "117", "name": "Drums", "gain_db": -3.0, "pan": 0.0, "mute": False, "solo": False, "peak_db": -8.25},
            {"id": "187", "name": "Click", "gain_db": -120.0, "pan": None, "mute": False, "solo": False, "peak_db": -120.0}])

    def test_no_session(self):
        token = self.pair()
        self.engine.up = False
        self.assertEqual(self.call("GET", "state", token=token),
                         (200, {"rev": 0, "session": None, "transport": None, "meters": None, "tracks": []}))
        self.refused(self.call("POST", "transport", {"action": "play"}, token=token), 409)
        self.refused(self.call("POST", "track", {"id": "117", "mute": True}, token=token), 409)

    def test_an_engine_too_busy_to_answer_gives_unknowns_never_old_numbers(self):
        token = self.pair()
        self.call("GET", "state", token=token)
        self.engine.busy = True
        time.sleep(0.6)
        d = self.call("GET", "state", token=token)[1]
        self.assertEqual(d["session"], {"name": "Blue Room", "sample_rate": None, "dirty": None})
        self.assertEqual(set(d["transport"].values()), {None})
        self.assertEqual((d["meters"], d["tracks"]), (None, []))
        self.refused(self.call("POST", "transport", {"action": "play"}, token=token), 409)

    def test_play_stop_and_return_answer_with_what_became_true(self):
        token = self.pair()
        d = self.call("POST", "transport", {"action": "play"}, token=token)[1]
        self.assertEqual((d["transport"]["rolling"], d["rev"]), (True, 1))
        d = self.call("POST", "transport", {"action": "play"}, token=token)[1]        # already playing: nothing is sent
        self.assertEqual((d["transport"]["rolling"], d["rev"]), (True, 1))
        d = self.call("POST", "transport", {"action": "return"}, token=token)[1]
        self.assertEqual((d["transport"]["rolling"], d["transport"]["bar"], d["transport"]["beat"], d["rev"]), (True, 1, 1, 2))
        d = self.call("POST", "transport", {"action": "stop"}, token=token)[1]
        self.assertEqual((d["transport"]["rolling"], d["rev"]), (False, 3))
        self.assertEqual([c[0] for c in self.engine.writes()], ["transport_play", "transport_goto_start", "transport_stop"])

    def test_track_changes_reach_the_engine_in_its_own_units(self):
        token = self.pair()
        code, d = self.call("POST", "track", {"id": "117", "gain_db": -6.5, "pan": -0.5, "mute": True, "solo": True}, token=token)
        self.assertEqual(code, 200)
        self.assertEqual(d["tracks"][0], {"id": "117", "name": "Drums", "gain_db": -6.5, "pan": -0.5, "mute": True, "solo": True, "peak_db": -8.25})
        self.assertEqual((d["rev"], d["session"]["dirty"]), (1, True))
        self.assertEqual(self.engine.routes[1]["pan"], 0.75)       # left of the middle: the engine counts from the right
        self.call("POST", "track", {"id": "117", "gain_db": -120}, token=token)
        self.assertEqual(self.engine.routes[1]["db"], -193.0)
        before = len(self.engine.writes())
        d = self.call("POST", "track", {"id": "117", "mute": True}, token=token)[1]    # as it is already: nothing is sent
        self.assertEqual((len(self.engine.writes()), d["rev"]), (before, 2))

    def test_what_the_desktops_undo_gets_of_a_change(self):
        """A finger's drag is one change with the value from before it; a mute is one of its own (js/store.js phoneEdits)."""
        token, clock = self.pair(), [100.0]
        old, SL.EDITS = SL.EDITS, SL.Edits(now=lambda: clock[0])
        self.addCleanup(setattr, SL, "EDITS", old)
        send = lambda **body: self.assertEqual(self.call("POST", "track", dict(body, id="117"), token=token)[0], 200)
        for db in (-4, -5.5, -120):
            send(gain_db=db)
            clock[0] += 1.5
        send(mute=True)
        send(mute=False)
        send(pan=-0.5)
        clock[0] += 5
        send(pan=0.25)
        self.refused(self.call("POST", "track", {"id": "999", "mute": True}, token=token), 404)
        got = [(e["n"], e["id"], e["key"], e["before"], e["after"]) for e in SL.phone_edits()]
        self.assertEqual(got, [(1, "117", "gain_db", -3.0, -193.0), (2, "117", "mute", False, True), (3, "117", "mute", True, False),
                               (4, "117", "pan", 0.0, -0.5), (5, "117", "pan", -0.5, 0.25)])
        for i in range(100):
            SL.EDITS.add("117", "mute", bool(i % 2), not i % 2)
        self.assertEqual((len(SL.EDITS.list()), SL.EDITS.list()[-1]["n"]), (64, 105))

    def test_a_change_that_cannot_be_made_changes_nothing(self):
        token = self.pair()
        self.refused(self.call("POST", "track", {"id": "999", "mute": True}, token=token), 404)
        self.refused(self.call("POST", "track", {"id": "23", "gain_db": -6}, token=token), 404)        # the master is not offered
        self.refused(self.call("POST", "track", {"id": "187", "gain_db": -6, "pan": 0.5}, token=token), 400)     # it has no pan
        self.assertEqual(self.engine.writes(), [])
        self.engine.refuse = {"transport_play"}                    # an export is running
        self.refused(self.call("POST", "transport", {"action": "play"}, token=token), 409)
        self.engine.refuse = {"track_set_mute"}
        self.refused(self.call("POST", "track", {"id": "117", "mute": True}, token=token), 409)
        self.assertEqual(self.call("GET", "state", token=token)[1]["rev"], 0)

    def test_many_devices_asking_at_once_are_one_question_to_the_engine(self):
        token = self.pair()
        self.studio.desktop.state()
        self.engine.calls.clear()
        self.studio.desktop._until = time.monotonic() + 5
        for _ in range(10):
            self.assertEqual(self.call("GET", "state", token=token)[0], 200)
        self.assertEqual(self.engine.calls, [])

    def test_loudness_comes_from_the_meter_stream_with_a_true_crest(self):
        frame = {"type": "meters", "master": {"id": "23", "peakDb": [-6.02, -7.0], "rmsDb": [-9.03, -9.5], "shortTermLufs": -6.02,
                                              "integratedLufs": None, "truePeakDb": -5.9},          # a -6 dB sine, as the engine measured it
                 "routes": [{"id": "117", "peakDb": [-9.0, -8.0]}, {"id": "187", "peakDb": [None, None]}]}
        with mock.patch.object(self.studio.desktop.loudness, "latest", return_value=frame):
            d = self.call("GET", "state", token=self.pair())[1]
        self.assertEqual(d["meters"], {"integrated_lufs": None, "short_term_lufs": -6.02, "true_peak_dbtp": -5.9, "crest_db": 3.01})
        self.assertEqual([t["peak_db"] for t in d["tracks"]], [-8.0, -120.0])

    def test_the_stream_is_read_while_someone_asks_and_never_after(self):
        stream = TDM.FakeStream()
        engine, loud = TDM.FakeEngine(stream), SL.Loudness()
        self.addCleanup(stream.sock.close)
        end = time.time() + 10
        while loud.latest(engine) is None and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(loud.latest(engine)["master"]["momentaryLufs"], -14.0)
        with mock.patch.object(engine, "url", return_value="http://127.0.0.1:10/mcp"):
            self.assertIsNone(loud.latest(engine))                 # another engine: that frame is not its
        reader = loud._thread
        loud.stop()
        self.assertIsNone(loud.latest(engine))
        reader.join(10)
        self.assertFalse(reader.is_alive())

    def test_bar_and_beat(self):
        at = lambda seconds, m=MAP: SL.bar_and_beat(m, seconds * 48000, 48000)
        self.assertEqual([at(0), at(0.49), at(0.5), at(2), at(3.99)], [(1, 1), (1, 1), (1, 2), (2, 1), (2, 4)])
        change = {"tempos": MAP["tempos"] + [dict(MAP["tempos"][0], time=4.0, bbt={"bar": 3, "beat": 1, "ticks": 0}, quarterBpm=60.0)],
                  "meters": MAP["meters"] + [{"time": 8.0, "bbt": {"bar": 4, "beat": 1, "ticks": 0}, "divisionsPerBar": 6, "noteValue": 8}]}
        self.assertEqual([at(3.5, change), at(4, change), at(7, change), at(8, change), at(8.5, change), at(11, change)],
                         [(2, 4), (3, 1), (3, 4), (4, 1), (4, 2), (5, 1)])
        ramp = {"tempos": [dict(MAP["tempos"][0], ramped=True)], "meters": MAP["meters"]}
        for m in (ramp, dict(MAP, bbtMarkers=[{}]), {}, {"tempos": [{}], "meters": [{}]}, dict(MAP, tempos=[dict(MAP["tempos"][0], time=9.0)])):
            self.assertEqual(at(1, m), (None, None))
        self.assertEqual(SL.bar_and_beat(MAP, None, 48000), (None, None))


class TurningItOff(Base):
    def test_off_closes_the_port_and_the_connections_that_are_open(self):
        token, code = self.pair(), self.studio.pairing.new_code()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/api/link/v1/state", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(c.getresponse().read()[:1], b"{")
        before = c.sock
        self.assertIsNotNone(before)                               # kept open for the next request
        self.studio.set_on(False)
        self.assertEqual(before.recv(10), b"")
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", self.port), timeout=2).close()
        st = self.studio.status()
        self.assertEqual((st["on"], st["addresses"], st["code"]), (False, [], None))
        self.assertEqual(len(st["devices"]), 1)                    # paired still, for when it is on again
        self.assertFalse(self.make().pairing.on)
        self.assertNotIn(code, self.path.read_text(encoding="utf-8"))
        end = time.time() + 5
        while time.time() < end and any(t.name in ("studio-link", "studio-link-meters") for t in threading.enumerate()):
            time.sleep(0.05)
        self.assertEqual([t.name for t in threading.enumerate() if t.name in ("studio-link", "studio-link-meters")], [])
        self.studio.stop()                                         # a second time is fine

    def test_it_follows_this_computers_addresses(self):
        self.studio.addresses = lambda: []
        with mock.patch.object(SL, "WATCH_SECONDS", 0.05):
            self.studio.stop()
            self.studio.start()
            self.assertEqual(self.studio.status()["addresses"], [])
            self.assertIn("not on a local network", self.studio.status()["problem"])
            self.studio.addresses = lambda: ["127.0.0.1"]
            end = time.time() + 5
            while not self.studio.status()["addresses"] and time.time() < end:
                time.sleep(0.02)
            st = self.studio.status()
            self.assertEqual((len(st["addresses"]), st["problem"]), (1, ""))
            self.studio.addresses = lambda: []
            while self.studio.status()["addresses"] and time.time() < end:
                time.sleep(0.02)
            self.assertEqual(self.studio.status()["addresses"], [])

    def test_a_port_that_is_taken_is_said_so(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            other = SL.StudioLink(s.getsockname()[1], S._READ_WATCHDOG, path=self.path, engine=self.engine, addresses=lambda: ["127.0.0.1"])
            other.start()
            self.addCleanup(other.stop)
            self.assertIn("Could not listen", other.status()["problem"])


class ThePage(unittest.TestCase):
    """The switch lives on the app's own this-computer-only server."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), S.make_handler(0))
        self.port = srv.server_address[1]
        srv.RequestHandlerClass = S.make_handler(self.port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.studio = SL.StudioLink(0, S._READ_WATCHDOG, path=Path(td.name) / "s.json", engine=FakeEngine(), addresses=lambda: ["127.0.0.1"])
        self.addCleanup(self.studio.stop)
        p = mock.patch.dict(SL._LINKS, {self.port: self.studio})
        p.start()
        self.addCleanup(p.stop)

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, None if body is None else json.dumps(body), headers or {})
        r = c.getresponse()
        return r.status, r.read().decode(), r

    def test_the_code_is_only_shown_to_the_owner(self):
        self.studio.start()
        code = self.studio.pairing.new_code()
        with mock.patch.object(AC, "ask_code_enabled", return_value=False):
            status, text, _ = self.call("GET", "/api/studio-link")
        self.assertEqual(status, 403)
        self.assertNotIn(code, text)
        for path in ("/api/studio-link", "/api/studio-link/code", "/api/studio-link/forget"):
            self.assertEqual(self.call("POST", path, {"on": False})[0], 403)
        self.assertTrue(self.studio.running)
        status, text, _ = self.call("GET", "/api/studio-link", headers={"X-Hypnomix": S.TOKEN})
        self.assertEqual((status, json.loads(text)["code"]), (200, code))

    def test_the_buttons(self):
        h = {"X-Hypnomix": S.TOKEN}
        self.assertEqual(self.call("POST", "/api/studio-link/code", {}, h)[0], 409)      # off
        for bad in ({}, {"on": 1}, {"on": "true"}, {"on": True, "x": 1}):
            self.assertEqual(self.call("POST", "/api/studio-link", bad, h)[0], 400)
        self.assertFalse(self.studio.running)
        st = json.loads(self.call("POST", "/api/studio-link", {"on": True}, h)[1])
        self.assertTrue(st["on"])
        st = json.loads(self.call("POST", "/api/studio-link/code", {}, h)[1])
        self.assertRegex(st["code"], r"^[0-9]{6}$")
        self.studio.pairing.pair(st["code"], "Phone")
        device = json.loads(self.call("GET", "/api/studio-link", headers=h)[1])["devices"][0]
        self.assertEqual(self.call("POST", "/api/studio-link/forget", {"id": "nobody"}, h)[0], 404)
        self.assertEqual(json.loads(self.call("POST", "/api/studio-link/forget", {"id": device["id"]}, h)[1])["devices"], [])
        self.assertFalse(json.loads(self.call("POST", "/api/studio-link", {"on": False}, h)[1])["on"])

    def test_the_page_and_the_unlock_page_before_it(self):
        with mock.patch.object(AC, "ask_code_enabled", return_value=False):
            status, page, r = self.call("GET", "/studio-link")
        self.assertEqual(status, 200)
        nonce = page.split('<script nonce="')[1].split('"')[0]
        self.assertIn(f"'nonce-{nonce}'", r.getheader("Content-Security-Policy"))
        self.assertIn("HttpOnly", r.getheader("Set-Cookie"))
        self.assertIn("not encrypted", page)
        with mock.patch.object(AC, "ask_code_enabled", return_value=True), contextlib.redirect_stdout(io.StringIO()):
            status, page, _ = self.call("GET", "/studio-link")
        self.assertIn("Access code", page)
        self.assertNotIn(S.TOKEN, page)

    def test_the_link_routes_are_not_on_the_apps_own_server(self):
        self.assertNotEqual(self.call("GET", "/api/link/v1/hello")[0], 200)
        self.assertEqual(self.call("GET", "/studio-link", headers={"Host": "192.168.1.5"})[0], 403)


@unittest.skipUnless(ENGINE and os.access(ENGINE, os.X_OK), "SKIPPED: no HypnoMix engine to run, so Studio Link was NOT run against one: set HYPNOMIX_LIVE_ENGINE")
class LiveEngine(Base):
    """The same round trip with a real engine on its silent backend, playing a tone from a new session in a temp folder."""

    def setUp(self):
        import math
        import struct
        import wave
        from hypnomix.app import daw as DW
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        env = mock.patch.dict(os.environ, {"HOME": td.name, "HYPNOMIX_HOME": f"{td.name}/hx"})
        env.start()
        self.addCleanup(env.stop)
        super().setUp()
        with mock.patch.object(DW, "extra_args", return_value=["--backend", "None (Dummy)"]):
            self.engine = DW.Engine(binary=ENGINE)
            self.addCleanup(self.engine.shutdown)
            self.engine.start(new=(f"{td.name}/song", "Blue Room"))
        self.assertTrue(self.engine.connected(), self.engine.status())
        with wave.open(f"{td.name}/Tone.wav", "wb") as w:
            w.setparams((2, 2, 48000, 0, "NONE", ""))
            w.writeframes(b"".join(struct.pack("<h", int(16384 * math.sin(2 * math.pi * 997 * i / 48000))) * 2 for i in range(48000 * 20)))
        self.engine.call("tools/call", {"name": "session_import_audio", "arguments": {"paths": [f"{td.name}/Tone.wav"]}}, timeout=60)
        self.studio.desktop._given = self.engine

    def test_the_whole_round_trip(self):
        token = self.pair()
        d = self.call("GET", "state", token=token)[1]
        self.assertEqual(d["session"], {"name": "Blue Room", "sample_rate": 48000.0, "dirty": True})
        self.assertEqual(d["transport"], {"rolling": False, "bpm": 120.0, "bar": 1, "beat": 1})
        self.assertEqual([t["name"] for t in d["tracks"]], ["Tone"])
        track = d["tracks"][0]["id"]
        self.assertTrue(self.call("POST", "transport", {"action": "play"}, token=token)[1]["transport"]["rolling"])
        end = time.time() + 15
        while time.time() < end:
            time.sleep(0.3)
            d = self.call("GET", "state", token=token)[1]
            if d["meters"] and d["meters"]["short_term_lufs"] is not None and d["transport"]["bar"] >= 3:
                break
        self.assertAlmostEqual(d["meters"]["true_peak_dbtp"], -6.0, delta=0.1)
        self.assertAlmostEqual(d["meters"]["crest_db"], 3.0, delta=0.1)           # a sine
        self.assertAlmostEqual(d["meters"]["short_term_lufs"], -6.0, delta=0.5)
        self.assertAlmostEqual(d["tracks"][0]["peak_db"], -6.0, delta=0.1)
        d = self.call("POST", "track", {"id": track, "gain_db": -12.0, "pan": -1.0, "solo": True}, token=token)[1]
        t = d["tracks"][0]
        self.assertAlmostEqual(t["gain_db"], -12.0, places=2)
        self.assertEqual((t["pan"], t["solo"], t["mute"]), (-1.0, True, False))
        self.assertTrue(self.call("POST", "track", {"id": track, "mute": True}, token=token)[1]["tracks"][0]["mute"])
        d = self.call("POST", "transport", {"action": "return"}, token=token)[1]
        self.assertEqual((d["transport"]["rolling"], d["transport"]["bar"]), (True, 1))
        self.assertFalse(self.call("POST", "transport", {"action": "stop"}, token=token)[1]["transport"]["rolling"])
        d = self.call("POST", "transport", {"action": "return"}, token=token)[1]
        self.assertEqual((d["transport"]["bar"], d["transport"]["beat"]), (1, 1))
        self.assertEqual(self.call("POST", "track", {"id": track, "gain_db": -120}, token=token)[1]["tracks"][0]["gain_db"], -120.0)
        self.engine.stop()
        self.assertIsNone(self.call("GET", "state", token=token)[1]["session"])


if __name__ == "__main__":
    unittest.main()
