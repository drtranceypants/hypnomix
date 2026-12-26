"""Stand-in for `ace-server` (acestep.cpp): the same calls, answers and log lines, no model. Started by the tests as
`python fake_ace_server.py --models . --host 127.0.0.1 --port N`, like the program.

The caption steers it: "SLOW" runs until it is cancelled (or 60 s), "STUCK" does not end after a cancel, "BROKEN" fails
with an error line, "HOLE" leaves the middle silent, "SILENT" returns silence, "ONCE-SILENT" returns silence only for the first job. A cover plays what it
was given (the guide of a new part, the clip of a remix), unless the words say "RUMBLE" or "OFFKEY": then it is one wrong note. GET /seen (not
part of the real program) returns what was asked.
"""
import argparse
import io
import json
import re
import socketserver
import sys
import threading
import time
import urllib.parse
import wave
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """Without asking for this computer's name, which takes over half a minute on GitHub's Macs (see tests/_isolate.py)."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

JOBS, SEEN, LOCK = {}, [], threading.Lock()
SR = 48000
NOTES = (146.83, 164.81, 196.0, 130.81)        # D, E, G, C: in A minor, and none of them in the tests' source sound


def say(line):
    print(line, flush=True)


def parts_of(body, ctype):
    mark = b"--" + re.search(r'boundary="?([^";]+)', ctype).group(1).encode()
    out = {}
    for piece in (b"\r\n" + body).split(b"\r\n" + mark)[1:]:
        if piece[:2] == b"--":
            break
        head, _, data = piece.partition(b"\r\n\r\n")
        out[re.search(rb'name="([^"]+)"', head).group(1).decode()] = data
    return out


def tone(frames, hz, amp):
    """A sawtooth, 16-bit stereo (the real program sends floats; the reader takes both)."""
    a = array("h", bytes(4 * frames))
    if amp:
        for i in range(frames):
            a[2 * i] = a[2 * i + 1] = int(amp * (2 * ((i * hz / SR) % 1.0) - 1))
    if sys.byteorder == "big":
        a.byteswap()
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(a.tobytes())
    return b.getvalue()


def work(jid, req, frames, sound=None):
    job, cap = JOBS[jid], req.get("caption", "")
    steps = 600 if "SLOW" in cap or "STUCK" in cap else int(req.get("inference_steps", 8))
    for i in range(steps):
        if job["cancel"] and "STUCK" not in cap:
            say("[Server] Job %s cancelled" % jid)
            job["status"] = "cancelled"
            return
        say("[DiT] Step %d/%d t=0.5" % (i + 1, steps))
        time.sleep(0.1 if steps == 600 else 0.001)
    if "BROKEN" in cap:
        say("[DiT] FATAL: out of memory")
        job["status"] = "failed"
        return
    say("[VAE-Decode] tile 1/1")
    silent = "SILENT" in cap and not ("ONCE-SILENT" in cap and jid != "1")
    wrong = next((hz for word, hz in (("RUMBLE", 47), ("OFFKEY", 155.56)) if word in cap), None)
    n = int(req.get("synth_batch_size", 1))
    if "HOLE" in cap and sound:                      # three seconds of silence in the middle
        at = 44 + (len(sound) - 44) // 8 * 4 - 6 * SR
        sound = sound[:at] + bytes(12 * SR) + sound[at + 12 * SR:]
    if req.get("task_type", "").startswith("cover") and sound and not wrong and not silent:
        job["wavs"] = [sound] * n
    else:
        job["wavs"] = [tone(frames, wrong or NOTES[i % 4], 0 if silent else 16000) for i in range(n)]
    job["status"] = "done"


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, data, ctype="application/json", code=200):
        data = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def ask(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}

    def do_GET(self):
        path, q = self.ask()
        if path == "/health":
            return self.send({"status": "ok"})
        if path == "/seen":
            return self.send(SEEN)
        job = JOBS.get(q.get("id"))
        if path != "/job" or job is None:
            return self.send({"error": "Not found"}, code=404)
        if "result" not in q:
            return self.send({"status": job["status"]})
        b = b"ace-batch-boundary"
        out = []
        for w in job["wavs"]:
            out += [b"--", b, b"\r\nContent-Type: audio/wav\r\n\r\n", w, b"\r\n--", b,
                    b"\r\nContent-Type: application/octet-stream\r\nContent-Disposition: form-data; name=\"latent\"\r\n\r\n",
                    b"RIFF\r\n\r\nnot audio", b"\r\n"]
        self.send(b"".join(out + [b"--", b, b"--\r\n"]), "multipart/mixed; boundary=" + b.decode())

    def do_POST(self):
        path, q = self.ask()
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if path == "/job" and q.get("id") in JOBS and "cancel" in q:
            JOBS[q["id"]]["cancel"] = True
            return self.send({"status": "ok"})
        if path != "/synth":
            return self.send({"error": "Not found"}, code=404)
        ctype = self.headers.get("Content-Type", "")
        parts = parts_of(body, ctype) if ctype.startswith("multipart/") else {"request": body}
        req = json.loads(parts["request"].decode("utf-8"))
        if "REFUSE" in req.get("caption", ""):
            return self.send({"error": "Invalid request"}, code=400)
        frames = int(float(req.get("duration") or 5) * SR)
        if "audio" in parts:
            with wave.open(io.BytesIO(parts["audio"])) as w:
                frames = w.getnframes()
        # the program works in blocks of 1920 samples and rounds up
        frames = -(-frames // 1920) * 1920
        with LOCK:
            jid = str(len(JOBS) + 1)
            JOBS[jid] = {"status": "running", "cancel": False, "wavs": []}
            SEEN.append({"request": req, "parts": sorted(parts), "frames": frames})
        threading.Thread(target=work, args=(jid, req, frames, parts.get("audio")), daemon=True).start()
        self.send({"id": jid})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    a, _ = ap.parse_known_args()
    say("[Server] Listening on %s:%d" % (a.host, a.port))
    Server((a.host, a.port), H).serve_forever()
