#!/usr/bin/env python3
"""Does this `ace-server` start and answer? Needs no model.

  python3 packaging/acestep/smoke.py bin/acestep/ace-server [--expect Metal]

--help must print the options the app uses. Then it starts on 127.0.0.1 with a stand-in file (a GGUF header that only says
"I am a language model", so nothing is loaded), and must answer /health, refuse a job it has no model for, and end when
asked. With --expect, that word must be in what it prints about the devices it found.
"""
import argparse
import json
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

OPTIONS = ("--models", "--host", "--port", "--max-seq", "--max-batch", "--vae-chunk", "--no-batch-cfg")


def tiny_gguf(path, arch=b"acestep-lm"):
    key = b"general.architecture"
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", len(key)) + key + struct.pack("<I", 8)
                     + struct.pack("<Q", len(arch)) + arch + b"\0" * 64)


def call(url, data=None):
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}), timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("program")
    ap.add_argument("--expect")
    a = ap.parse_args()
    exe = str(Path(a.program).resolve())
    h = subprocess.run([exe, "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    text = h.stdout.decode("utf-8", "replace")
    missing = [o for o in OPTIONS if o not in text]
    if missing:
        sys.exit("--help does not name %s:\n%s" % (missing, text))
    with tempfile.TemporaryDirectory() as d:
        models = Path(d) / "models"
        models.mkdir()
        tiny_gguf(models / "stand-in.gguf")
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        log = Path(d) / "log.txt"
        with open(log, "wb") as f:
            p = subprocess.Popen([exe, "--models", ".", "--host", "127.0.0.1", "--port", str(port)], cwd=str(models),
                                 stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        try:
            ok = None
            for _ in range(240):
                if p.poll() is not None:
                    break
                try:
                    ok = call("http://127.0.0.1:%d/health" % port)
                    break
                except OSError:
                    time.sleep(0.25)
            said = log.read_text(encoding="utf-8", errors="replace")
            print(said)
            if not ok or ok[0] != 200 or json.loads(ok[1].decode()).get("status") != "ok":
                sys.exit("no answer from /health (exit %s)" % p.poll())
            code, body = call("http://127.0.0.1:%d/synth" % port, b'{"caption":"x"}')
            if code != 501:
                sys.exit("a job without a model gave %s: %s" % (code, body[:200]))
            if a.expect and a.expect.lower() not in said.lower():
                sys.exit("nothing about %s in its output" % a.expect)
        finally:
            p.terminate()
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                sys.exit("it did not end when asked")
    print("ok: --help, /health, a refused job, and a clean end")


if __name__ == "__main__":
    main()
