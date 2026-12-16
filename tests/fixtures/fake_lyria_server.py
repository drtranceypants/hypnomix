"""A stand-in for the Gemini API's Lyria 4 endpoints (stdlib + numpy/soundfile), for tests/test_ai_lyria.py.

    server = FakeLyria(key="k" * 24); server.url ...; server.close()

    POST /v1beta/interactions          background: {"id", "status": "in_progress"}; completed on a later GET
    GET  /v1beta/interactions/<id>     "in_progress" for the first `polls_pending` GETs overall, then "completed" + steps
    POST /upload/v1beta/files          Files API resumable start -> x-goog-upload-url header
    POST /upload/files/<id>            Files API upload+finalize -> {"file": {"uri", "name"}}

Result audio: the input audio (or, for a chained call, the previous interaction's audio) delayed by `shift_s`
(default 20 ms) plus a quiet 330 Hz sine as the "added part". A chained text containing "Isolate" returns only the
sine, with the same delay. The text "VOCALS" gives HTTP 400 prohibited_content. A wrong x-goog-api-key gives
HTTP 400 API_KEY_INVALID. Every request is appended to `log` (key header replaced by a bool).
"""
import base64
import io
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import soundfile as sf

SR = 48000


def sine(n, freq=330.0, amp=0.1):
    t = np.arange(n) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def wav_bytes(y):
    b = io.BytesIO()
    sf.write(b, y, SR, format="WAV", subtype="PCM_16")
    return b.getvalue()


class FakeLyria:
    def __init__(self, key, shift_s=0.02, polls_pending=1, billing_error=False):
        self.key, self.shift_s, self.polls_pending = key, shift_s, polls_pending
        self.billing_error = billing_error
        self.log, self.interactions, self.files, self.gets = [], {}, {}, 0
        self.fail_status = None          # e.g. {"code": "safety", "message": "x"}: interactions complete as failed
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, headers=None):
                body = json.dumps(obj if obj is not None else {}).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _err(self, code, ecode, msg):
                self._send(code, {"error": {"code": ecode, "message": msg}})

            def _auth(self):
                if self.headers.get("x-goog-api-key") != outer.key:
                    self._err(400, "API_KEY_INVALID", "API key not valid. Please pass a valid API key.")
                    return False
                if outer.billing_error:
                    self._err(403, "PERMISSION_DENIED", "Billing must be enabled for this project.")
                    return False
                return True

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/v1beta/interactions":
                    if not self._auth():
                        return
                    body = json.loads(raw)
                    outer.log.append({"path": self.path, "body": body, "revision": self.headers.get("Api-Revision"),
                                      "has_key": True})
                    texts = [b.get("text", "") for b in body["input"] if b.get("type") == "text"] \
                        if isinstance(body["input"], list) else [body["input"]]
                    if any("VOCALS" in t for t in texts):
                        return self._err(400, "prohibited_content", "vocals found")
                    iid = "int-%s" % uuid.uuid4().hex[:8]
                    outer.interactions[iid] = outer.make(body, texts)
                    return self._send(200, {"id": iid, "status": "in_progress"})
                if self.path == "/upload/v1beta/files":
                    if not self._auth():
                        return
                    outer.log.append({"path": self.path, "upload": "start", "has_key": True})
                    fid = uuid.uuid4().hex[:8]
                    url = "http://127.0.0.1:%d/upload/files/%s" % (outer.srv.server_address[1], fid)
                    return self._send(200, {}, {"x-goog-upload-url": url})
                if self.path.startswith("/upload/files/"):
                    fid = self.path.rsplit("/", 1)[1]
                    outer.log.append({"path": self.path, "upload": "finalize", "bytes": len(raw),
                                      "command": self.headers.get("X-Goog-Upload-Command")})
                    uri = "http://127.0.0.1:%d/v1beta/files/%s" % (outer.srv.server_address[1], fid)
                    outer.files[uri] = raw
                    return self._send(200, {"file": {"uri": uri, "name": "files/" + fid}})
                self.send_error(404)

            def do_GET(self):
                if self.path.startswith("/v1beta/interactions/"):
                    if not self._auth():
                        return
                    iid = self.path.rsplit("/", 1)[1]
                    outer.log.append({"path": self.path, "get": True})
                    outer.gets += 1
                    if iid not in outer.interactions:
                        return self._err(404, "NOT_FOUND", "no such interaction")
                    if outer.gets <= outer.polls_pending:
                        return self._send(200, {"id": iid, "status": "in_progress"})
                    if outer.fail_status:
                        return self._send(200, {"id": iid, "status": "failed", "errors": [outer.fail_status]})
                    y = outer.interactions[iid]
                    step = {"type": "model_output", "content": [
                        {"type": "text", "text": "Song plan"},
                        {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(wav_bytes(y)).decode()}]}
                    return self._send(200, {"id": iid, "status": "completed", "steps": [step]})
                self.send_error(404)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def _input_audio(self, body):
        for b in body["input"] if isinstance(body["input"], list) else []:
            if b.get("type") == "audio":
                raw = base64.b64decode(b["data"]) if "data" in b else self.files[b["uri"]]
                y, _ = sf.read(io.BytesIO(raw), dtype="float32", always_2d=True)
                return y
        return None

    def make(self, body, texts):
        prev = body.get("previous_interaction_id")
        shift = int(round(self.shift_s * SR))
        if prev and any("Isolate" in t for t in texts):
            n = self.interactions[prev].shape[0]
            return np.concatenate([np.zeros((shift, 2), np.float32), np.repeat(sine(n)[:, None], 2, axis=1)])[:n]
        src = self._input_audio(body) if not prev else self.interactions[prev]
        n = src.shape[0]
        add = np.repeat(sine(n)[:, None], 2, axis=1)
        return np.concatenate([np.zeros((shift, 2), np.float32), src + add])[:n]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()
