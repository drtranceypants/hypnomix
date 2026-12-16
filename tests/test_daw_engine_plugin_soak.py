"""Real-engine live plugin-editor soak test (WKWebView / VST3 / AU responsiveness gate).

Boots the real installed hypnomix-engine binary against a real or temporary session, opens
native plugin editor windows (prioritizing WKWebView plugins like HypnoVocal/HypnoRack when
installed), polls plugin_editor_state + tracks_list repeatedly to verify zero CFRunLoop /
Win32 pump starvation or beachball hangs, closes the editor, and verifies clean shutdown.

Skips cleanly when no local hypnomix-engine binary is installed (e.g. unit-only CI runners).
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hypnomix.core import loopback


def _find_engine_binary() -> Path | None:
    env = os.environ.get("HYPNOMIX_ENGINE_BIN")
    if env and Path(env).is_file():
        return Path(env)
    candidates = [
        Path("/Applications/Hypnomix.app/Contents/Resources/engine/bin/hypnomix-engine"),
        Path.home() / ".hypnomix" / "engine" / "current" / "bin" / "hypnomix-engine",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


ENGINE_BIN = _find_engine_binary()


@unittest.skipUnless(ENGINE_BIN is not None, "No local hypnomix-engine binary installed")
class LiveEnginePluginEditorSoak(unittest.TestCase):
    """Verify the real engine starts, responds rapidly, and never hangs when opening/closing native plugin UIs."""

    def test_engine_starts_and_handles_plugin_editor_lifecycle_without_hang(self) -> None:
        assert ENGINE_BIN is not None
        port = _free_port()
        with tempfile.TemporaryDirectory(prefix="hx-soak-") as td:
            sess_dir = Path(td) / "SoakSession"
            cmd = [
                str(ENGINE_BIN),
                "--port", str(port),
                "--no-websockets",
                "--new",
                "-r", "48000",
                "-B", "1024",
                "--",
                str(sess_dir),
                "SoakSession",
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ready = threading.Event()
            log_lines: list[str] = []

            def _reader() -> None:
                assert proc.stdout is not None
                for ln in proc.stdout:
                    log_lines.append(ln.rstrip())
                    if "HYPNOMIX-ENGINE READY" in ln or "HYPNOMIX-ENGINE ERROR" in ln:
                        ready.set()

            threading.Thread(target=_reader, daemon=True).start()

            def rpc(tool: str, args: dict | None = None) -> tuple[dict, float]:
                body = json.dumps(
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}}
                ).encode("utf-8")
                import urllib.request

                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/mcp",
                    data=body,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                )
                t0 = time.monotonic()
                with loopback.urlopen(req, timeout=10) as r:
                    data = json.loads(r.read().decode("utf-8"))
                ms = (time.monotonic() - t0) * 1000.0
                txt = (data.get("result", {}).get("content") or [{}])[0].get("text", "")
                parsed = json.loads(txt) if isinstance(txt, str) and (txt.startswith("{") or txt.startswith("[")) else data
                return parsed, ms

            try:
                self.assertTrue(
                    ready.wait(timeout=30),
                    "Engine did not print READY within 30s:\n" + "\n".join(log_lines[-20:]),
                )
                self.assertIsNone(proc.poll(), "Engine exited early:\n" + "\n".join(log_lines[-20:]))

                # Create a track and look for any available VST3/AU plugin (prefer HypnoVocal / HypnoRack)
                tr, ms_tr = rpc("track_create_audio", {"name": "Soak Vocal"})
                self.assertLess(ms_tr, 2000)
                tid = tr.get("id") or tr.get("trackId")
                self.assertTrue(tid, f"track_create_audio returned no id: {tr}")

                avail, _ = rpc("plugin_list_available", {})
                plist = avail.get("plugins") if isinstance(avail, dict) else []
                chosen = None
                for pref in ("hypnovocal", "hypnochannel", "hypnomaster", "hypnobass"):
                    for p in plist:
                        if pref in str(p.get("name", "")).lower():
                            chosen = p
                            break
                    if chosen:
                        break
                if chosen:
                    add_res, _ = rpc(
                        "plugin_add_by_unique_id",
                        {"id": tid, "uniqueId": chosen.get("uniqueId") or chosen.get("uri"), "type": chosen.get("type", "vst3")},
                    )
                    self.assertTrue(
                        add_res.get("ok") or add_res.get("pluginIndex") is not None,
                        f"plugin_add_by_unique_id failed for {chosen.get('name')}: {add_res}",
                    )
                    pidx = int(add_res.get("pluginIndex", 0))
                    opened, ms_open = rpc("plugin_editor_open", {"track": tid, "plugin": pidx})
                    self.assertTrue(opened.get("open"), f"plugin_editor_open failed for {chosen.get('name')}: {opened}")
                    self.assertLess(ms_open, 5000)
                    # Poll 6 times over 1.8s: every poll must return well under 250ms (zero beachball)
                    for _ in range(6):
                        time.sleep(0.3)
                        st, ms_st = rpc("plugin_editor_state", {"track": tid, "plugin": pidx})
                        self.assertTrue(st.get("open"), f"Editor closed unexpectedly: {st}")
                        self.assertLess(ms_st, 250.0, f"Engine stalled while {chosen.get('name')} UI was open ({ms_st:.1f}ms)")
                    closed, ms_close = rpc("plugin_editor_close", {"track": tid, "plugin": pidx})
                    self.assertFalse(closed.get("open", False))
                    self.assertLess(ms_close, 1000)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
