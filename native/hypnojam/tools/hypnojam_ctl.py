#!/usr/bin/env python3
"""hypnojam_ctl.py — Start, stop, and control the local HypnoJam MRT3 daemon."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DAEMON_BIN = ROOT / "daemon" / "build" / "hypnomix-mrt3d"
PID_FILE = Path.home() / ".hypnomix" / "hypnomix-mrt3d.pid"
LOG_FILE = Path.home() / ".hypnomix" / "hypnomix-mrt3d.log"
DEFAULT_PORT = 17393


def api_get(port: int, path: str):
    url = f"http://127.0.0.1:{port}{path}"
    with urllib.request.urlopen(url, timeout=2.0) as r:
        return json.loads(r.read().decode("utf-8"))


def api_post(port: int, path: str, payload: dict):
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=2.0) as r:
        return json.loads(r.read().decode("utf-8"))


def cmd_start(args):
    if not DAEMON_BIN.exists():
        print(f"Error: daemon binary not found at {DAEMON_BIN}", file=sys.stderr)
        return 1
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(DAEMON_BIN),
        "--port", str(args.port),
        "--prompt", args.prompt,
        "--role", str(args.role),
    ]
    env = dict(os.environ)
    env.setdefault("HYPNOJAM_TOOLS_DIR", str(ROOT / "tools"))
    if args.foreground:
        return subprocess.call(cmd, env=env)
    with open(LOG_FILE, "ab") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env, start_new_session=True)
    PID_FILE.write_text(str(proc.pid))
    print(f"Started hypnomix-mrt3d (pid={proc.pid}, log={LOG_FILE})")
    print(f"Control panel: http://127.0.0.1:{args.port}/")
    for _ in range(60):
        time.sleep(0.5)
        try:
            st = api_get(args.port, "/status")
            if st.get("state") == "running":
                print(f"Ready! state={st['state']} prompt=\"{st['prompt']}\"")
                return 0
        except Exception:
            if proc.poll() is not None:
                print(f"Daemon exited early with code {proc.returncode}. Check {LOG_FILE}", file=sys.stderr)
                return 1
    print("Daemon is still loading/priming in the background. Run `status` to check.")
    return 0


def cmd_stop(args):
    if PID_FILE.exists():
        pid = int(PID_FILE.read_text().strip())
        try:
            os.kill(pid, signal.SIGTERM)
            print(f"Sent SIGTERM to hypnomix-mrt3d (pid={pid})")
        except ProcessLookupError:
            print(f"Process {pid} already stopped.")
        PID_FILE.unlink(missing_ok=True)
        return 0
    print("No PID file found; checking /status...")
    try:
        st = api_get(args.port, "/status")
        pid = int(st.get("pid", 0))
        if pid > 0:
            os.kill(pid, signal.SIGTERM)
            print(f"Sent SIGTERM to hypnomix-mrt3d (pid={pid})")
            return 0
    except Exception:
        pass
    print("hypnomix-mrt3d does not appear to be running.")
    return 0


def cmd_status(args):
    try:
        st = api_get(args.port, "/status")
        print(json.dumps(st, indent=2))
        return 0
    except Exception as e:
        print(f"hypnomix-mrt3d not reachable on 127.0.0.1:{args.port} ({e})", file=sys.stderr)
        return 1


def cmd_prompt(args):
    text = " ".join(args.text)
    res = api_post(args.port, "/prompt", {"text": text})
    print(json.dumps(res))
    return 0


def cmd_role(args):
    role_map = {
        "auto": -1, "bass": 0, "drums": 1, "other": 2,
        "bass+drums": 3, "bass+other": 4, "drums+other": 5, "all": 6,
    }
    val = role_map.get(args.role.lower())
    if val is None:
        val = int(args.role)
    res = api_post(args.port, "/params", {"role": val})
    print(json.dumps(res))
    return 0


def cmd_ui(args):
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Opening {url}")
    webbrowser.open(url)
    return 0


def main():
    p = argparse.ArgumentParser(description="Control HypnoJam MRT3 accompaniment daemon")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    sub = p.add_subparsers(dest="cmd", required=True)

    s_start = sub.add_parser("start", help="Start hypnomix-mrt3d")
    s_start.add_argument("--prompt", default="deep analog synth bass")
    s_start.add_argument("--role", type=int, default=0, help="-1=Auto, 0=Bass, 1=Drums, 2=Other, 3..6=Combos")
    s_start.add_argument("--foreground", action="store_true")
    s_start.set_defaults(func=cmd_start)

    s_stop = sub.add_parser("stop", help="Stop hypnomix-mrt3d")
    s_stop.set_defaults(func=cmd_stop)

    s_status = sub.add_parser("status", help="Show daemon telemetry JSON")
    s_status.set_defaults(func=cmd_status)

    s_prompt = sub.add_parser("prompt", help="Set custom MusicCoCa style prompt")
    s_prompt.add_argument("text", nargs="+")
    s_prompt.set_defaults(func=cmd_prompt)

    s_role = sub.add_parser("role", help="Set accompaniment role (auto|bass|drums|other|bass+drums|all)")
    s_role.add_argument("role")
    s_role.set_defaults(func=cmd_role)

    s_ui = sub.add_parser("ui", help="Open HypnoJam Web Control Panel in browser")
    s_ui.set_defaults(func=cmd_ui)

    args = p.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
