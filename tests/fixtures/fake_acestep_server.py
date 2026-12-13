"""A stand-in for the ACE-Step API server (stdlib only), for the AI Arranger's tests.

    python fake_acestep_server.py --host 127.0.0.1 --port N [--out DIR] [--mode noise|copy|fail]

Mode (the FAKE_ACESTEP_MODE environment variable, or --mode): normal = a 110 Hz sine; noise = white noise;
copy = a copy of the request's src_audio_path; fail = status 2. Results are WAV files the server writes
into --out (a temporary folder by default) and serves under /files/<name>.

    GET  /health                         200 {"status": "ok"}
    GET  /v1/models                      the (fake) model list; the DiT named by ACESTEP_CONFIG_PATH is the active one
    POST /release_task                   stores the request JSON, returns {"data": {"task_id": ...}}
    POST /query_result                   {"task_id_list": "[ids]"} (or a list) -> status 1 + result file URLs
    GET  /files/<name>                   a result WAV
    GET  /requests                       every request received (for tests)
"""
import argparse
import json
import math
import os
import random
import shutil
import struct
import tempfile
import threading
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SR = 44100
STATE = {"requests": {}, "out": None, "mode": "normal", "lock": threading.Lock()}


def write_wav(path, seconds, mode="normal", src=None):
    if mode == "copy" and src and os.path.isfile(src):
        shutil.copyfile(src, path)
        return
    n = int(SR * seconds)
    rnd = random.Random(1)
    frames = bytearray()
    for i in range(n):
        v = rnd.uniform(-0.5, 0.5) if mode == "noise" else 0.5 * math.sin(2 * math.pi * 110 * i / SR)
        frames += struct.pack("<hh", int(v * 32767), int(v * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(frames))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj=None, raw=None, ctype="application/json"):
        body = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"status": "ok"})
        if self.path == "/v1/models":
            dit = os.environ.get("ACESTEP_CONFIG_PATH", "acestep-v15-turbo")
            return self._send(200, {"data": {"models": [{"name": dit, "is_default": True}], "default_model": dit}})
        if self.path == "/requests":
            return self._send(200, STATE["requests"])
        if self.path.startswith("/files/"):
            p = os.path.join(STATE["out"], os.path.basename(self.path))
            if os.path.isfile(p):
                return self._send(200, raw=open(p, "rb").read(), ctype="audio/wav")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        raw = self._body()
        try:
            req = json.loads(raw or b"{}")
        except ValueError:
            req = {}
        if self.path == "/release_task":
            tid = uuid.uuid4().hex[:12]
            with STATE["lock"]:
                STATE["requests"][tid] = req
            return self._send(200, {"data": {"task_id": tid, "status": "queued"}, "code": 200})
        if self.path == "/query_result":
            ids = req.get("task_id_list", [])
            if isinstance(ids, str):
                try:
                    ids = json.loads(ids)
                except ValueError:
                    ids = [ids]
            out = []
            for tid in ids:
                r = STATE["requests"].get(tid)
                if r is None:
                    out.append({"task_id": tid, "status": 2, "result": "[]"})
                    continue
                if STATE["mode"] == "fail":
                    out.append({"task_id": tid, "status": 2, "result": "[]"})
                    continue
                secs = float(r.get("audio_duration") or 10)
                files = []
                for k in range(int(r.get("batch_size") or 1)):
                    name = f"{tid}_{k}.wav"
                    write_wav(os.path.join(STATE["out"], name), secs, STATE["mode"], r.get("src_audio_path"))
                    files.append({"file": f"/files/{name}", "status": 1})
                out.append({"task_id": tid, "status": 1, "result": json.dumps(files)})
            return self._send(200, {"data": out, "code": 200})
        self._send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--mode", default=None)
    ap.add_argument("--lm-model-path", default=None)       # accepted and ignored, like the real launch line
    a, _ = ap.parse_known_args()
    STATE["mode"] = a.mode or os.environ.get("FAKE_ACESTEP_MODE", "normal")
    STATE["out"] = a.out or tempfile.mkdtemp(prefix="fake-acestep-")
    os.makedirs(STATE["out"], exist_ok=True)
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
