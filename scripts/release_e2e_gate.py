#!/usr/bin/env python3
"""HypnoMix Studio Pre-Release End-to-End Quality Gate (Layers 1-5).

Runs real, unmocked verification against an installed/packaged HypnoMix engine and DAW UI
in a strictly isolated scratch HOME so real user preferences and plug-in caches are never mutated:
  Layer 1 — UI -> Engine Wiring & Syntax Gate (Clip Gain before!=after, Clip Mute, D&D, search, dedupe, CSS)
  Layer 2 — Audio-Proof Regression Gate (real engine renders: Clip Gain -12 dB == -12 dB RMS, Mute == silence)
  Layer 3 — Native Plug-in & Windowing Matrix (VST3/AU editor open/close + zero new macOS crash reports)
  Layer 4 — Packaging & Binary Hygiene Gate (otool -L zero hardcoded home paths, codesign verify)
  Layer 5 — Transport & Session Stress Gate (rapid locate/play/stop soak without crashes)

Usage:
  python3 scripts/release_e2e_gate.py [--engine /path/to/hypnomix-engine] [--plugins name1,name2]
"""
from __future__ import annotations
import argparse
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DAW_JS = ROOT / "hypnomix" / "app" / "daw" / "js"


def _real_home() -> Path:
    if sys.platform != "win32":
        try:
            import pwd
            return Path(pwd.getpwuid(os.getuid()).pw_dir)
        except Exception:
            pass
    return Path.home()


def _default_engine() -> Path:
    eng_root = _real_home() / ".hypnomix" / "engine"
    for ver in ("0.6.2", "0.6.1", "0.6.0", "0.5.2", "0.5.1", "0.5.0"):
        cand = eng_root / ver / "bin" / "hypnomix-engine"
        if cand.is_file():
            return cand
    return eng_root / "0.6.2" / "bin" / "hypnomix-engine"


REAL_HOME = _real_home()
CRASH_DIR = REAL_HOME / "Library" / "Logs" / "DiagnosticReports"


def _write_test_wav(path: Path, sr: int = 48000, secs: float = 2.0, freq: float = 440.0, amp: float = 0.25):
    n = int(sr * secs)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            env = min(1.0, i / (0.01 * sr), (n - 1 - i) / (0.01 * sr))
            s = int(max(-32767, min(32767, round(32767.0 * amp * env * math.sin(2.0 * math.pi * freq * i / sr)))))
            frames += struct.pack("<hh", s, s)
        wf.writeframes(bytes(frames))


def _wav_rms_db(path: Path, skip_s: float = 0.1, dur_s: float = 1.5) -> float:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        n = wf.getnframes()
        raw = wf.readframes(n)
    if sw == 2:
        vals = struct.unpack(f"<{n * ch}h", raw)
        scale = 32768.0
    elif sw == 3:
        vals = []
        for i in range(0, len(raw), 3):
            b = raw[i:i + 3]
            v = int.from_bytes(b + (b"\xff" if b[2] & 0x80 else b"\x00"), "little", signed=True)
            vals.append(v)
        scale = 8388608.0
    elif sw == 4:
        vals = struct.unpack(f"<{n * ch}f", raw)
        scale = 1.0
    else:
        raise RuntimeError(f"Unsupported WAV sample width: {sw}")
    i0 = min(len(vals), int(skip_s * sr) * ch)
    i1 = min(len(vals), int((skip_s + dur_s) * sr) * ch)
    seg = vals[i0:i1]
    if not seg:
        return -240.0
    ms = sum((v / scale) ** 2 for v in seg) / len(seg)
    return -240.0 if ms <= 1e-24 else 10.0 * math.log10(ms)


class EngineClient:
    def __init__(self, engine_bin: Path, sess_dir: Path, sess_name: str, port: int = 56992,
                 new: bool = True, copy_plugin_cache: bool = False):
        self.port = port
        self.url = f"http://127.0.0.1:{port}/mcp"
        self._iso = Path(tempfile.mkdtemp(prefix="hx-e2e-iso-"))
        fake_home = self._iso / "home"
        fake_home.mkdir(parents=True, exist_ok=True)
        if copy_plugin_cache and sys.platform == "darwin":
            src_cache = REAL_HOME / "Library/Caches/Hypnomix9"
            if src_cache.is_dir():
                dst_cache = fake_home / "Library/Caches/Hypnomix9"
                dst_cache.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(src_cache, dst_cache, dirs_exist_ok=True)
        env = dict(os.environ)
        env.update({
            "HOME": str(fake_home),
            "HYPNOMIX_HOME": str(self._iso / "hxhome"),
            "HYPNOMIX_APP_HOME": str(self._iso / "hxwork"),
            "HYPNOMIX_USER_HOME": str(fake_home),
            "HYPNOMIX_DISKCARE": "off",
            "OPENBLAS_NUM_THREADS": "1",
        })
        cmd = [str(engine_bin), "--port", str(port), "--no-websockets", "-b", "None (Dummy)"]
        if new:
            cmd.append("--new")
        cmd += ["--", str(sess_dir), sess_name]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        self._id = 0

    def wait_ready(self, timeout_s: float = 45.0):
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            if self.proc.poll() is not None:
                out = self.proc.stdout.read() if self.proc.stdout else ""
                raise RuntimeError(f"hypnomix-engine exited early ({self.proc.returncode}): {out[-800:]}")
            try:
                r = self._raw("tools/list", {})
                if "result" in r:
                    return
            except Exception:
                time.sleep(0.3)
        raise RuntimeError("Timed out waiting for hypnomix-engine MCP server")

    def _raw(self, method: str, params: dict, timeout: float = 30.0) -> dict:
        self._id += 1
        req = urllib.request.Request(
            self.url,
            data=json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    def call(self, tool: str, args: dict, timeout: float = 30.0) -> dict:
        r = self._raw("tools/call", {"name": tool, "arguments": args}, timeout=timeout)
        if "error" in r:
            raise RuntimeError(f"{tool} failed: {r['error']}")
        res = r.get("result") or {}
        if res.get("isError"):
            raise RuntimeError(f"{tool} returned error: {res}")
        return res.get("structuredContent") or {}

    def export_wav(self, out_path: Path, timeout_s: float = 60.0):
        st = self.call("session_export_mix", {"path": str(out_path)})
        jid = st["jobId"]
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            time.sleep(0.4)
            cur = self.call("export_status", {"jobId": jid})
            if cur.get("state") != "running":
                if cur.get("state") != "done":
                    raise RuntimeError(f"Export failed: {cur}")
                return cur
        raise RuntimeError("Timed out waiting for export")

    def close(self):
        rc = self.proc.poll()
        if rc is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=3)
                except Exception:
                    pass
        else:
            # Engine died unexpectedly before close(); negative returncode on POSIX indicates fatal signal (e.g. -11 SIGSEGV)
            if rc < 0 or rc in (134, 138, 139):
                raise RuntimeError(f"hypnomix-engine exited abnormally before shutdown (exit code {rc})")
        if self.proc.stdout:
            self.proc.stdout.close()
        shutil.rmtree(self._iso, ignore_errors=True)


def layer1_ui_wiring():
    """Layer 1: JS syntax + Clip Gain slider before!=after + Clip Mute + Plugin D&D + Search + Dedupe + CSS."""
    js_targets = (
        "devices.js", "browser.js", "live.js", "store.js", "clips.js", "push_bridge.js", "looper_audio.js",
        "hypnojam.js", "stem_separate.js", "slice_midi.js", "looper_view.js", "controller_companion.js", "warp_ui.js",
        "app.js", "assistant.js", "layout_mode.js", "emulator.js", "emulator_behaviors.js",
    )
    checked = 0
    for name in js_targets:
        p = DAW_JS / name
        if p.exists():
            subprocess.check_call(["node", "--check", str(p)])
            checked += 1
    subprocess.check_call(
        [sys.executable, "-m", "unittest", "tests.test_daw_live_e2e_controls.DawUiWiringRegressionTest", "-q"],
        cwd=str(ROOT),
    )
    return f"PASS ({checked} JS files syntax-checked + Clip Gain/Mute/D&D/Search/Dedupe/CSS wiring verified)"


def layer2_audio_proof(engine_bin: Path):
    """Layer 2: Real engine audio-proof test for Clip Gain (-12 dB) and Clip Mute (silence)."""
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        tone = td_p / "tone440.wav"
        _write_test_wav(tone, sr=48000, secs=2.0, freq=440.0, amp=0.25)
        sess_dir = td_p / "audio_proof"
        eng = EngineClient(engine_bin, sess_dir, "audio_proof", port=56992, new=True)
        try:
            eng.wait_ready()
            imp = eng.call("session_import_audio", {"paths": [str(tone)]}, timeout=60.0)
            rid = None
            for item in (imp.get("imported") or imp.get("regions") or []):
                if isinstance(item, dict) and (item.get("regionId") or item.get("region_id") or item.get("id")):
                    rid = item.get("regionId") or item.get("region_id") or item.get("id")
                    break
            if not rid:
                trks = eng.call("tracks_list", {}).get("tracks", [])
                audio_trk = next((t for t in trks if t.get("name") != "Master" and t.get("kind") != "master"), None)
                if not audio_trk:
                    raise RuntimeError(f"No imported audio track found: {imp}")
                regs = eng.call("regions_list", {"track_id": audio_trk["id"]}).get("regions", [])
                if not regs:
                    raise RuntimeError(f"No imported region on track {audio_trk['id']}: {imp}")
                rid = regs[0]["id"]

            wav_base = td_p / "base.wav"
            eng.export_wav(wav_base)
            rms_base = _wav_rms_db(wav_base)
            if rms_base < -40.0:
                raise RuntimeError(f"Baseline render unexpectedly silent: {rms_base:.1f} dB")

            eng.call("region_set_gain_db", {"regionId": rid, "db": -12.0})
            wav_gain = td_p / "gain12.wav"
            eng.export_wav(wav_gain)
            rms_gain = _wav_rms_db(wav_gain)
            delta = rms_gain - rms_base
            if not (-13.0 <= delta <= -11.0):
                raise RuntimeError(f"Clip gain -12 dB produced {delta:+.2f} dB delta (expected -12 +/- 1 dB)")

            eng.call("region_mute", {"region_id": rid, "muted": True})
            wav_mute = td_p / "muted.wav"
            eng.export_wav(wav_mute)
            rms_mute = _wav_rms_db(wav_mute)
            if rms_mute > -90.0:
                raise RuntimeError(f"Muted clip still audible at {rms_mute:.1f} dB")

            return f"PASS (base={rms_base:+.1f} dB, -12dB={rms_gain:+.1f} dB [delta={delta:+.2f} dB], muted={rms_mute:+.1f} dB)"
        finally:
            eng.close()


def layer3_plugin_editors(engine_bin: Path, plugin_names: list[str] | None = None):
    """Layer 3: Native VST3/AU editor open/close matrix + zero new macOS crash reports."""
    before_crashes = set(CRASH_DIR.glob("hypnomix-engine*")) if CRASH_DIR.is_dir() else set()
    with tempfile.TemporaryDirectory() as td:
        sess_dir = Path(td) / "editor_matrix"
        eng = EngineClient(engine_bin, sess_dir, "editor_matrix", port=56993, new=True, copy_plugin_cache=True)
        try:
            eng.wait_ready()
            trks = eng.call("tracks_list", {}).get("tracks", [])
            mid = next(t["id"] for t in trks if t.get("name") == "Master" or t.get("kind") == "master")
            avail = eng.call("plugin_list_available", {}).get("plugins", [])
            wanted = {n.strip().lower() for n in (plugin_names or []) if n.strip()}
            if wanted:
                targets = [
                    p for p in avail
                    if (p.get("name") or "").strip().lower() in wanted
                    and p.get("status") not in ("failed", "blocklisted")
                ]
            else:
                # Default: prefer HypnoMix native plugins + up to 4 installed VST3/AU stereo effects
                hypno = [
                    p for p in avail
                    if (p.get("name") or "").strip().lower().startswith("hypno")
                    and not p.get("isInstrument")
                    and p.get("status") not in ("failed", "blocklisted")
                ]
                third_party = [
                    p for p in avail
                    if str(p.get("typeLabel") or p.get("type") or "").upper() in ("VST3", "AU")
                    and not p.get("isInstrument")
                    and p.get("status") not in ("failed", "blocklisted")
                    and p not in hypno
                ]
                targets = hypno[:4] + third_party[:2]
            tested = []
            for idx, p in enumerate(targets[:6]):
                lbl = f"{p['name']} ({p.get('typeLabel') or p.get('type')})"
                add = eng.call("plugin_add_by_plugin_id", {"id": mid, "pluginId": p["pluginId"]})
                pidx = add.get("pluginIndex", add.get("index", idx))
                op = eng.call("plugin_editor_open", {"track": mid, "plugin": pidx})
                if op.get("open"):
                    if op.get("width", 0) < 100 or op.get("height", 0) < 100:
                        raise RuntimeError(f"Editor opened with invalid dimensions for {lbl}: {op}")
                    time.sleep(0.4)
                    cl = eng.call("plugin_editor_close", {"track": mid, "plugin": pidx})
                    if cl.get("open"):
                        raise RuntimeError(f"Editor did not close for {lbl}: {cl}")
                    tested.append(f"{lbl} {op['width']}x{op['height']}")
            if targets and not tested:
                raise RuntimeError(f"0 of {min(len(targets), 6)} target plug-in editors opened successfully")
            if not targets:
                raise RuntimeError("No target plug-ins available for Layer 3 editor verification")
        finally:
            eng.close()
    after_crashes = set(CRASH_DIR.glob("hypnomix-engine*")) if CRASH_DIR.is_dir() else set()
    new_crashes = sorted(p.name for p in (after_crashes - before_crashes))
    if new_crashes:
        raise RuntimeError(f"New hypnomix-engine crash reports generated: {new_crashes}")
    return f"PASS ({len(tested)} native editors opened/closed cleanly, 0 crash reports: {', '.join(tested[:4])})"


def layer4_binary_hygiene(engine_bin: Path):
    """Layer 4: Verify zero hardcoded home/Homebrew dylib links and valid codesign across engine kit."""
    kit_root = engine_bin.parent.parent
    bad_refs = []
    bad_sigs = []
    checked = 0
    bad_prefixes = ("/Users/", "/opt/homebrew/", "/usr/local/")
    macho_magics = {
        b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce",
        b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca",
    }
    for f in sorted(kit_root.rglob("*")):
        if not f.is_file() or f.is_symlink():
            continue
        if f.suffix == ".dylib" or f.name in ("hypnomix-engine", "ardour-au-scanner", "ardour-vst3-scanner"):
            try:
                with open(f, "rb") as fh:
                    magic = fh.read(4)
            except OSError:
                continue
            if magic not in macho_magics:
                continue
            checked += 1
            out = subprocess.check_output(["otool", "-L", str(f)], text=True, encoding="utf-8")
            for line in out.splitlines()[1:]:
                dep = line.strip().split(" (")[0]
                if any(dep.startswith(pfx) for pfx in bad_prefixes):
                    bad_refs.append(f"{f.relative_to(kit_root)} -> {dep}")
            r_sig = subprocess.run(
                ["codesign", "--verify", "--strict", str(f)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if r_sig.returncode != 0:
                bad_sigs.append(str(f.relative_to(kit_root)))
    if bad_refs:
        raise RuntimeError(f"Hardcoded home/Homebrew dylib paths found: {bad_refs[:5]}")
    if bad_sigs:
        raise RuntimeError(f"codesign --verify --strict failed on {len(bad_sigs)} binary(ies): {bad_sigs[:5]}")
    return f"PASS ({checked} binaries/dylibs checked: 0 hardcoded home/Homebrew paths, all {checked} codesign valid)"


def layer5_transport_stress(engine_bin: Path):
    """Layer 5: Rapid transport locate/play/stop cycle soak test."""
    with tempfile.TemporaryDirectory() as td:
        sess_dir = Path(td) / "stress_soak"
        eng = EngineClient(engine_bin, sess_dir, "stress_soak", port=56994, new=True)
        try:
            eng.wait_ready()
            for bar in (1, 17, 81, 4, 33, 1):
                eng.call("transport_locate", {"bar": bar, "beat": 1})
                eng.call("transport_play", {})
                time.sleep(0.15)
                eng.call("transport_stop", {})
            if eng.proc.poll() is not None:
                raise RuntimeError(f"Engine crashed during transport stress: rc={eng.proc.returncode}")
            return "PASS (6 rapid locate/play/stop cycles, engine healthy)"
        finally:
            eng.close()


def main():
    ap = argparse.ArgumentParser(description="HypnoMix Studio Pre-Release E2E Quality Gate")
    ap.add_argument("--engine", type=Path, default=_default_engine(), help="Path to hypnomix-engine binary")
    ap.add_argument("--plugins", default="", help="Optional comma-separated plugin names for Layer 3 editor matrix")
    args = ap.parse_args()
    plugin_names = [s.strip() for s in args.plugins.split(",") if s.strip()] if args.plugins else None

    layers = [
        ("Layer 1: UI->Engine Wiring & Syntax", lambda: layer1_ui_wiring()),
        ("Layer 2: Audio-Proof Render Checks", lambda: layer2_audio_proof(args.engine)),
        ("Layer 3: Native Plug-in Editor Matrix", lambda: layer3_plugin_editors(args.engine, plugin_names)),
        ("Layer 4: Packaging & Binary Hygiene", lambda: layer4_binary_hygiene(args.engine)),
        ("Layer 5: Transport Stress Soak", lambda: layer5_transport_stress(args.engine)),
    ]

    failed = 0
    print(f"=== HypnoMix Studio E2E Release Gate (engine: {args.engine}) ===")
    for name, fn in layers:
        t0 = time.time()
        try:
            msg = fn()
            print(f"[OK]   {name} ({time.time() - t0:.1f}s) — {msg}", flush=True)
        except Exception as e:
            failed += 1
            print(f"[FAIL] {name} ({time.time() - t0:.1f}s) — {e}", flush=True)
    print(f"\nSummary: {len(layers) - failed}/{len(layers)} layers passed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
