"""Regression tests for thread-local HTTP/1.1 keep-alive pooling in hypnomix.app.daw.post_json."""
import http.client
import http.server
import json
import socket
import sys
import threading
import time
import unittest
from unittest import mock

from hypnomix.app import daw as DW


def _clear_thread_pool():
    conns = getattr(DW._mcp_conn_pool, "conns", None)
    if conns:
        for conn in list(conns.values()):
            try:
                conn.close()
            except Exception:
                pass
        conns.clear()


class _KeepAliveHTTPServer(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, handler_cls):
        self.lock = threading.Lock()
        self.requests = []          # [(client_port, path, body_bytes, headers_dict), ...]
        self.plans = []             # optional list of per-request behavior dicts
        self.socket_closed = threading.Event()
        self.request_recorded = threading.Event()
        super().__init__(server_address, handler_cls)

    def server_bind(self):
        # Avoid reverse DNS lookups on loopback tests.
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def next_plan(self):
        with self.lock:
            return self.plans.pop(0) if self.plans else {}

    def record(self, entry):
        with self.lock:
            self.requests.append(entry)
        self.request_recorded.set()

    def shutdown_request(self, request):
        super().shutdown_request(request)
        self.socket_closed.set()

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class _KeepAliveHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        hdrs = {k.lower(): v for k, v in self.headers.items()}
        self.server.record((self.client_address[1], self.path, body, hdrs))
        plan = self.server.next_plan()

        delay = plan.get("delay")
        if delay:
            ev = plan.get("release_event")
            if ev is not None:
                ev.wait(timeout=delay)
            else:
                time.sleep(delay)

        if plan.get("drop_before_headers"):
            self.close_connection = True
            return

        if plan.get("truncate"):
            self.wfile.write(b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nhello")
            self.wfile.flush()
            self.close_connection = True
            return

        if plan.get("http10"):
            resp_body = plan.get("body", b'{"ok":true}')
            extra = b"Keep-Alive: timeout=5\r\n" if plan.get("http10_keepalive") else b""
            self.wfile.write(
                b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n"
                + extra
                + f"Content-Length: {len(resp_body)}\r\n\r\n".encode()
                + resp_body
            )
            self.wfile.flush()
            if not plan.get("http10_keepalive"):
                self.close_connection = True
            return

        status = plan.get("status", 200)
        resp_body = plan.get("body")
        if resp_body is None:
            resp_body = json.dumps({"ok": True, "path": self.path, "echo": json.loads(body or b"null")}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(resp_body)))
        if "conn_header" in plan:
            self.send_header("Connection", plan["conn_header"])
        self.end_headers()
        self.wfile.write(resp_body)
        self.wfile.flush()

        if plan.get("silent_close"):
            # Close the socket after answering without sending Connection: close.
            self.close_connection = True


class KeepAlivePostJsonTests(unittest.TestCase):
    def setUp(self):
        _clear_thread_pool()
        self.srv = _KeepAliveHTTPServer(("127.0.0.1", 0), _KeepAliveHandler)
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        _clear_thread_pool()
        self.srv.shutdown()
        self.srv.server_close()

    def test_five_consecutive_posts_reuse_single_client_tcp_port(self):
        for i in range(5):
            code, raw = DW.post_json(self.url, {"jsonrpc": "2.0", "id": i, "method": "ping"})
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw)["echo"]["id"], i)

        self.assertEqual(len(self.srv.requests), 5)
        ports = {req[0] for req in self.srv.requests}
        self.assertEqual(len(ports), 1, f"expected 1 reused client TCP port across 5 requests, got {ports}")
        hdrs = self.srv.requests[0][3]
        self.assertEqual(hdrs.get("content-type"), "application/json")
        self.assertEqual(hdrs.get("accept"), "application/json, text/event-stream")
        self.assertEqual(hdrs.get("connection"), "keep-alive")

    def test_stale_idle_socket_reconnects_once_and_succeeds(self):
        self.srv.plans = [{"silent_close": True}, {}, {}]
        self.srv.socket_closed.clear()

        code1, raw1 = DW.post_json(self.url, {"id": 1})
        self.assertEqual(code1, 200)
        self.assertEqual(json.loads(raw1)["echo"]["id"], 1)
        self.assertTrue(self.srv.socket_closed.wait(timeout=2.0), "server did not close idle socket in time")

        code2, raw2 = DW.post_json(self.url, {"id": 2})
        self.assertEqual(code2, 200)
        self.assertEqual(json.loads(raw2)["echo"]["id"], 2)

        code3, raw3 = DW.post_json(self.url, {"id": 3})
        self.assertEqual(code3, 200)
        self.assertEqual(json.loads(raw3)["echo"]["id"], 3)

        self.assertEqual(len(self.srv.requests), 3)
        ports = [req[0] for req in self.srv.requests]
        self.assertNotEqual(ports[0], ports[1])
        self.assertEqual(ports[1], ports[2])

    def test_http_404_503_and_non_loopback_contract(self):
        self.srv.plans = [
            {"status": 404, "body": b'{"error":"not found"}'},
            {"status": 503, "body": b"busy"},
            {"status": 404, "body": b"closed-404", "conn_header": "close"},
            {"status": 200, "body": b"{}"},
        ]

        self.assertEqual(DW.post_json(self.url, {"a": 1}), (404, b'{"error":"not found"}'))
        self.assertEqual(DW.post_json(self.url, {"a": 2}), (503, b"busy"))
        self.assertEqual(DW.post_json(self.url, {"a": 3}), (404, b"closed-404"))
        self.assertEqual(DW.post_json(self.url, {"a": 4}), (200, b"{}"))

        ports = [req[0] for req in self.srv.requests]
        self.assertEqual(ports[0], ports[1])
        self.assertEqual(ports[1], ports[2])
        self.assertNotEqual(ports[2], ports[3])

        with self.assertRaises(ValueError):
            DW.post_json("http://example.invalid/mcp", {})

    def test_monkeypatching_loopback_urlopen_intercepts_post_json(self):
        seen = []

        class _FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"intercepted":true}'

        def fake_urlopen(req, timeout=None):
            seen.append((req.full_url, req.data, timeout))
            return _FakeResp()

        with mock.patch("hypnomix.core.loopback.urlopen", side_effect=fake_urlopen):
            code, raw = DW.post_json(self.url, {"ping": 1}, timeout=3.5)
            self.assertEqual((code, raw), (200, b'{"intercepted":true}'))
            with self.assertRaises(ValueError):
                DW.post_json("http://example.invalid/mcp", {})

        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], self.url)
        self.assertEqual(json.loads(seen[0][1]), {"ping": 1})
        self.assertEqual(seen[0][2], 3.5)
        self.assertEqual(self.srv.requests, [])

        # Non-http scheme also delegates to loopback.urlopen.
        with mock.patch("hypnomix.core.loopback.urlopen", side_effect=fake_urlopen):
            code, raw = DW.post_json(f"https://127.0.0.1:{self.port}/mcp", {"tls": True})
            self.assertEqual((code, raw), (200, b'{"intercepted":true}'))

    def test_connection_close_and_http10_without_keepalive_evict_socket(self):
        self.srv.plans = [
            {"conn_header": "Close"},
            {"http10": True, "body": b'{"v":10}'},
            {"body": b'{"v":11}'},
        ]

        self.assertEqual(DW.post_json(self.url, {"n": 1})[0], 200)
        self.assertEqual(DW.post_json(self.url, {"n": 2}), (200, b'{"v":10}'))
        self.assertEqual(DW.post_json(self.url, {"n": 3}), (200, b'{"v":11}'))

        ports = [req[0] for req in self.srv.requests]
        self.assertEqual(len(set(ports)), 3, f"expected 3 separate connections, got {ports}")

    def test_no_retry_on_fresh_drop_timeout_or_refused(self):
        # 1. Fresh connection immediately closed by server -> never retried.
        accepts = []
        raw_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw_srv.bind(("127.0.0.1", 0))
        raw_srv.listen(4)
        self.addCleanup(raw_srv.close)

        def accept_and_drop():
            while True:
                try:
                    cli, _ = raw_srv.accept()
                except OSError:
                    break
                accepts.append(1)
                cli.close()

        threading.Thread(target=accept_and_drop, daemon=True).start()
        drop_port = raw_srv.getsockname()[1]
        with self.assertRaises((http.client.RemoteDisconnected, ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            DW.post_json(f"http://127.0.0.1:{drop_port}/mcp", {"n": 1}, timeout=1.0)
        self.assertEqual(len(accepts), 1)

        # 2. Pooled connection timing out -> raises TimeoutError with NO retry, and evicts socket.
        release = threading.Event()
        self.addCleanup(release.set)
        self.srv.plans = [
            {},
            {"delay": 2.0, "release_event": release},
            {},
        ]
        self.assertEqual(DW.post_json(self.url, {"n": 1}, timeout=10.0)[0], 200)
        with self.assertRaises((TimeoutError, socket.timeout)):          # socket.timeout is TimeoutError only from Python 3.10
            DW.post_json(self.url, {"n": 2}, timeout=0.5)
        release.set()
        self.assertEqual(len(self.srv.requests), 2)
        self.assertEqual(DW.post_json(self.url, {"n": 3}, timeout=10.0)[0], 200)
        ports = [req[0] for req in self.srv.requests]
        self.assertNotEqual(ports[1], ports[2])

        # 3. Timeout update on reused pooled socket: initial short timeout increases on reuse.
        #    The short one still has to be enough for a plain answer on a busy computer (50 ms was not, on GitHub's Windows).
        self.srv.plans = [{}, {"delay": 1.3}]
        _clear_thread_pool()
        self.assertEqual(DW.post_json(self.url, {"n": 10}, timeout=1.0)[0], 200)
        self.assertEqual(DW.post_json(self.url, {"n": 11}, timeout=10.0)[0], 200)
        self.assertEqual(self.srv.requests[-2][0], self.srv.requests[-1][0])

        # 4. Connection refused raises directly (not retried or wrapped).
        closed_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        closed_srv.bind(("127.0.0.1", 0))
        dead_port = closed_srv.getsockname()[1]
        closed_srv.close()
        # Windows retries a refused connect for about 2 s, so a short timeout can surface as TimeoutError there.
        with self.assertRaises((ConnectionRefusedError, TimeoutError, socket.timeout)):
            DW.post_json(f"http://127.0.0.1:{dead_port}/mcp", {"n": 1}, timeout=5.0)

    def test_stale_pooled_connection_aborted_winerror_10053_retries_once(self):
        # On Windows, sending on a peer-closed keep-alive socket can raise ConnectionAbortedError (WinError 10053).
        self.assertEqual(DW.post_json(self.url, {"n": 1})[0], 200)
        pool = getattr(DW._mcp_conn_pool, "conns", {})
        stale_conn = pool[("127.0.0.1", self.port)]
        with mock.patch.object(DW, "_pooled_sock_is_dead", return_value=False), \
                mock.patch.object(stale_conn, "request", side_effect=ConnectionAbortedError(10053, "aborted")):
            code, raw = DW.post_json(self.url, {"n": 2})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["echo"]["n"], 2)
        ports = [req[0] for req in self.srv.requests]
        self.assertNotEqual(ports[0], ports[1])

    def test_half_read_error_evicts_socket_so_next_call_succeeds(self):
        self.srv.plans = [{}, {"truncate": True}, {}]
        self.assertEqual(DW.post_json(self.url, {"n": 1})[0], 200)
        with self.assertRaises(http.client.IncompleteRead):
            DW.post_json(self.url, {"n": 2})
        code, _ = DW.post_json(self.url, {"n": 3})
        self.assertEqual(code, 200)
        ports = [req[0] for req in self.srv.requests]
        self.assertEqual(ports[0], ports[1])
        self.assertNotEqual(ports[1], ports[2])

    def test_thread_local_isolation_query_strings_and_url_parsing(self):
        thread_ports = []
        errors = []

        def worker(tid):
            try:
                for step in range(2):
                    code, raw = DW.post_json(f"http://127.0.0.1:{self.port}/mcp?t={tid}&s={step}",
                                             bytearray(json.dumps({"tid": tid, "step": step}).encode()))
                    self.assertEqual(code, 200)
                    self.assertEqual(json.loads(raw)["path"], f"/mcp?t={tid}&s={step}")
            except BaseException as exc:
                errors.append(exc)
            finally:
                _clear_thread_pool()

        t1 = threading.Thread(target=worker, args=(1,))
        t2 = threading.Thread(target=worker, args=(2,))
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)
        self.assertEqual(errors, [])
        self.assertEqual(len(self.srv.requests), 4)
        thread_ports = {req[0] for req in self.srv.requests}
        self.assertEqual(len(thread_ports), 2)

        self.assertEqual(DW._parse_loopback_http("http://[::1]:4820/mcp?a=1"), ("::1", 4820, "/mcp?a=1"))
        self.assertEqual(DW._parse_loopback_http("http://localhost"), ("localhost", 80, "/"))
        self.assertIsNone(DW._parse_loopback_http("https://127.0.0.1:4820/mcp"))
        self.assertIsNone(DW._parse_loopback_http("http://127.0.0.1:badport/mcp"))

    def test_no_retry_on_remote_disconnected_after_post_sent(self):
        self.srv.plans = [{}, {"drop_before_headers": True}, {}]

        code1, _ = DW.post_json(self.url, {"n": 1})
        self.assertEqual(code1, 200)

        # Server reads the POST body and drops before writing response bytes -> RemoteDisconnected must NOT retry.
        with self.assertRaises(http.client.RemoteDisconnected):
            DW.post_json(self.url, {"n": 2})

        self.assertEqual(len(self.srv.requests), 2)
        self.assertEqual(json.loads(self.srv.requests[1][2]), {"n": 2})
        ports = [req[0] for req in self.srv.requests]
        self.assertEqual(ports[0], ports[1])

        # Subsequent call opens a fresh socket and succeeds.
        code3, raw3 = DW.post_json(self.url, {"n": 3})
        self.assertEqual(code3, 200)
        self.assertEqual(json.loads(raw3)["echo"]["n"], 3)
        self.assertEqual(len(self.srv.requests), 3)
        self.assertNotEqual(self.srv.requests[1][0], self.srv.requests[2][0])

    def test_retry_once_only_on_broken_pipe_or_connection_reset_during_request_send(self):
        # 1. Reused pooled socket failing during conn.request() with BrokenPipeError / ConnectionResetError retries once.
        for err_cls in (BrokenPipeError, ConnectionResetError):
            _clear_thread_pool()
            with self.srv.lock:
                self.srv.requests.clear()
                self.srv.plans = [{}, {}]

            self.assertEqual(DW.post_json(self.url, {"phase": "warm", "err": err_cls.__name__})[0], 200)
            pooled_conn = DW._mcp_conn_pool.conns[("127.0.0.1", self.port)]
            with mock.patch.object(pooled_conn, "request", side_effect=err_cls("send failed")) as req_mock:
                code, raw = DW.post_json(self.url, {"phase": "retry", "err": err_cls.__name__})
                self.assertEqual(req_mock.call_count, 1)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(raw)["echo"], {"phase": "retry", "err": err_cls.__name__})
            self.assertEqual(len(self.srv.requests), 2)
            self.assertNotEqual(self.srv.requests[0][0], self.srv.requests[1][0])

        # 2. Fresh socket failing during conn.request() never retries.
        _clear_thread_pool()
        with self.srv.lock:
            self.srv.requests.clear()
        with mock.patch("http.client.HTTPConnection.request", side_effect=BrokenPipeError("fresh send failed")) as fresh_req:
            with self.assertRaises(BrokenPipeError):
                DW.post_json(self.url, {"phase": "fresh"})
            self.assertEqual(fresh_req.call_count, 1)
        self.assertEqual(self.srv.requests, [])

        # 3. Reused pooled socket failing inside getresponse() after send never retries and evicts socket.
        for err_cls in (ConnectionResetError, http.client.RemoteDisconnected):
            _clear_thread_pool()
            with self.srv.lock:
                self.srv.requests.clear()
                self.srv.plans = [{}, {}, {}]

            self.assertEqual(DW.post_json(self.url, {"phase": "warm"})[0], 200)
            self.srv.request_recorded.clear()
            pooled_conn = DW._mcp_conn_pool.conns[("127.0.0.1", self.port)]

            def fail_after_server_reads(*args, **kwargs):
                self.assertTrue(self.srv.request_recorded.wait(timeout=2.0), "server did not record POST before getresponse failure")
                raise err_cls("after send")

            with mock.patch.object(pooled_conn, "getresponse", side_effect=fail_after_server_reads) as resp_mock:
                with self.assertRaises(err_cls):
                    DW.post_json(self.url, {"phase": "after_send", "err": err_cls.__name__})
                self.assertEqual(resp_mock.call_count, 1)

            self.assertEqual(len(self.srv.requests), 2)
            self.assertNotIn(("127.0.0.1", self.port), DW._mcp_conn_pool.conns)
            code_next, _ = DW.post_json(self.url, {"phase": "recovered"})
            self.assertEqual(code_next, 200)
            self.assertNotEqual(self.srv.requests[1][0], self.srv.requests[2][0])


if __name__ == "__main__":
    unittest.main()
