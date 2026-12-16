"""A small client for a local MCP server spoken to over stdio (newline-delimited JSON-RPC 2.0).

    from hypnomix.logic.mcp import Stdio
    with Stdio(["/path/to/server"]) as s:
        s.call("logic_system", {"command": "health", "params": {}})
        s.read("logic://tracks")

Only what HypnoMix needs: initialize, tools/call, resources/read. The server is our child process: it starts with
`open()` (or `with`), ends with `close()`, and nothing else is ever started. Each answer has a deadline; a server that
does not answer in time is stopped and the call raises McpError (a write that timed out is reported as unknown, never
as done, by the caller).
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time

from hypnomix.core import tools

PROTOCOL = "2025-06-18"
CLIENT = {"name": "hypnomix", "version": "1"}


def _spawn_argv(argv, platform=None):
    """Return the argv list for subprocess.Popen; wrap .cmd/.bat with cmd.exe on Windows."""
    plat = sys.platform if platform is None else platform
    args = list(argv)
    if plat == "win32" and args and str(args[0]).lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/c", str(args[0]), *args[1:]]
    return args


class McpError(RuntimeError):
    pass


class Stdio:
    def __init__(self, argv, env=None, timeout=30.0, start_timeout=20.0):
        self.argv = list(argv)
        self.env = env
        self.timeout = float(timeout)
        self.start_timeout = float(start_timeout)
        self.proc = None
        self.info = {}
        self._id = 0
        self._answers = queue.Queue()
        self._stderr = []
        self._threads = []

    # ------------------------------------------------------------ lifecycle
    def open(self):
        if self.proc:
            return self
        try:
            self.proc = subprocess.Popen(_spawn_argv(self.argv), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE,
                                         env=self.env if self.env is not None else os.environ.copy(),
                                         **tools.no_window_kwargs())
        except OSError as e:
            raise McpError(f"could not start {self.argv[0]}: {e}") from None
        # A fresh queue and log for each start: a server opened again must not read the end mark its predecessor left.
        self._answers, self._stderr = queue.Queue(), []
        self._threads = [(threading.Thread(target=self._pump, args=(self.proc, self._answers), daemon=True),
                          self.proc.stdout),
                         (threading.Thread(target=self._drain, args=(self.proc, self._stderr), daemon=True),
                          self.proc.stderr)]
        for t, _ in self._threads:
            t.start()
        try:
            self.info = self.request("initialize",
                                     {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": CLIENT},
                                     timeout=self.start_timeout)
            self.notify("notifications/initialized")
        except BaseException:
            self.close()                                    # a server that would not start is never left running
            raise
        return self

    def close(self):
        p, self.proc = self.proc, None
        if not p:
            return
        threads, self._threads = self._threads, []
        try:
            p.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            if sys.platform == "win32":
                try:
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
                                   **tools.no_window_kwargs())
                except (OSError, subprocess.SubprocessError):
                    pass
            if p.poll() is None:
                try:
                    p.terminate()
                except OSError:
                    pass
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    p.kill()
                except OSError:
                    pass
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        for t, f in threads:
            # The reader holds the pipe's lock while it waits for a line, so closing under it could block for good
            # when something the server started still holds the pipe. Close only once the reader has finished.
            t.join(1.0)
            if t.is_alive():
                continue
            try:
                f.close()
            except (OSError, ValueError):
                pass

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def stderr_tail(self, n=5):
        return "\n".join(self._stderr[-n:])

    # ------------------------------------------------------------ wire
    @staticmethod
    def _pump(p, answers):
        try:
            for line in iter(p.stdout.readline, b""):
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                except (ValueError, RecursionError):
                    continue                                # not JSON-RPC (a log line on stdout): ignored
                if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
                    answers.put(msg)
        except (OSError, ValueError):
            pass                                            # the pipe was closed under the reader
        finally:
            answers.put(None)                               # the server ended

    @staticmethod
    def _drain(p, log):
        try:
            for line in iter(p.stderr.readline, b""):
                log.append(line.decode("utf-8", "replace").rstrip())
                del log[:-50]
        except (OSError, ValueError):
            pass

    def _send(self, msg):
        if not self.proc:
            raise McpError("the server is not running")
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise McpError("the server closed its input" + (f": {self.stderr_tail(2)}" if self._stderr else "")) from None

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def request(self, method, params=None, timeout=None):
        self._id += 1
        rid = self._id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        end = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            left = end - time.monotonic()
            if left <= 0:
                self.close()
                raise McpError(f"no answer to {method} within {timeout or self.timeout:g} s (the server was stopped)")
            try:
                msg = self._answers.get(timeout=left)
            except queue.Empty:
                continue
            if msg is None:
                self._answers.put(None)
                raise McpError("the server ended" + (f": {self.stderr_tail(3)}" if self._stderr else ""))
            if msg.get("id") != rid:
                continue                                    # an answer to an earlier call that timed out
            if "error" in msg:
                e = msg["error"]
                said = (e.get("message") if isinstance(e, dict) else None) or e or "the server reported an error"
                raise McpError(f"{method}: {said}")
            res = msg.get("result")
            return res if isinstance(res, dict) else {}

    # ------------------------------------------------------------ MCP
    def call(self, tool, arguments, timeout=None):
        """tools/call -> the tool's JSON answer (a dict), from structuredContent or the first text block."""
        res = self.request("tools/call", {"name": tool, "arguments": arguments}, timeout=timeout)
        return content_json(res, error_flag=res.get("isError"))

    def read(self, uri, timeout=None):
        """resources/read -> the resource's JSON (a dict or list)."""
        res = self.request("resources/read", {"uri": uri}, timeout=timeout)
        contents = res.get("contents")
        for c in contents if isinstance(contents, list) else []:
            if isinstance(c, dict) and isinstance(c.get("text"), str):
                return _json(c["text"])
        raise McpError(f"{uri}: no text in the answer")


def _json(text):
    try:
        return json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return {"text": text}


def content_json(res, error_flag=False):
    if isinstance(res.get("structuredContent"), dict):
        out = dict(res["structuredContent"])
    else:
        out = None
        content = res.get("content")
        for c in content if isinstance(content, list) else []:
            if isinstance(c, dict) and c.get("type") == "text":
                out = _json(c.get("text", ""))
                break
        if out is None:
            out = {}
        if not isinstance(out, dict):
            out = {"data": out}
    if error_flag:
        out.setdefault("is_error", True)
    return out
