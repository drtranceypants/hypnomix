"""Layer 2 Pre-Deployment QA Gate: Real Live `hypnomix-engine` Audio-Truth & Round-Trip Suite.

Boots a REAL isolated `hypnomix-engine` process on the Dummy backend (`None (Dummy)`) in a temp
directory and verifies Engine 0.6.0 MCP contracts AND measured WAV audio truth end-to-end:
  - Time Ops (`session_insert_time`, `session_delete_time`) sample-exact shift + undo.
  - Track Delay (`track_set_delay` with `ms`) + save/reopen persistence.
  - Clip Gain Envelope (`+12 dB` = `3.981` linear) accepted and raises rendered RMS by ~+12 dB.
  - Clip Pitch Transpose (`region_set_pitch` +12 st) doubles FFT peak frequency (440 Hz -> ~880 Hz).
  - EQ Eight (`urn:hypnomix:eq8`) M/S mode boosts Side > +8 dB while Mid delta stays < 0.5 dB.
  - All 10 new Engine 0.6.0 C99 LV2 plug-ins discovered, instantiated, render finite non-NaN audio,
    and `urn:hypnomix:tuner` tracks 440 Hz +/- 2 Hz.
  - All 8 real-time Lua MIDI FX (`hx_midi_*`) discovered with `category == "midi_effect"` and
    loadable pre-instrument on a MIDI track.
  - 16 Macros + Macro Variations + Randomize + Real-Time Modulators (`mod_add` LFO + Env Follower)
    + save/reopen persistence.
  - Parallel Rack Chains (`rack_add_chain`, `rack_set_chain_selector`) + save/reopen persistence.
  - Export Audio Truth (`mono: true` 1-ch WAV, `sample_rate: 44100` on 48 kHz session,
    `stems_export` with `tap: "via_master"`).
  - Control Surfaces (`surface_list`), MIDI Comping (`comp_range` on MIDI track), Track Flatten
    (`track_flatten`), Note Chance & VelRange (`midi_note_edit` + `midi_note_list`), 64 Scenes +
    `scene_set_tempo` + `scene_set_follow_action`, and clean SIGTERM shutdown (exit 0).

Engine binary discovery:
  - Uses `HYPNOMIX_TEST_ENGINE` (or `HYPNOMIX_E2E_ENGINE`) when set.
  - When `HYPNOMIX_REQUIRE_LIVE_QA=1`, also searches sibling `../hypnomix-daw-v060` build tree
    and `~/.hypnomix/engine/*/{bin,lib}/hypnomix-engine`, and FAILS loudly if not found.
  - When neither `HYPNOMIX_TEST_ENGINE` nor `HYPNOMIX_REQUIRE_LIVE_QA=1` is set (e.g., GitHub
    Actions `tests.yml` runners without the C++ engine binary), skips cleanly with a clear reason.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import wave
from pathlib import Path

from tests import _isolate

try:
    import numpy as _np
except ImportError:
    _np = None

REPO = Path(__file__).resolve().parents[1]

NEW_V060_LV2_URIS = (
    "urn:hypnomix:delay",
    "urn:hypnomix:eq8",
    "urn:hypnomix:tuner",
    "urn:hypnomix:conv",
    "urn:hypnomix:shifter",
    "urn:hypnomix:autopan",
    "urn:hypnomix:drumbuss",
    "urn:hypnomix:looper",
    "urn:hypnomix:synth",
    "urn:hypnomix:vocoder",
)

NEW_V060_LUA_MIDI_FX = (
    "HypnoMix MIDI CC",
    "HypnoMix MIDI Echo",
    "HypnoMix Microtuner",
    "HypnoMix MPE Control",
    "HypnoMix Note Length",
    "HypnoMix Pitch",
    "HypnoMix Random",
    "HypnoMix Velocity",
)


def _is_exec(p: Path) -> bool:
    return p.is_file() and (sys.platform == "win32" or os.access(p, os.X_OK))


def _locate_engine_binary() -> Path | None:
    for env_key in (_isolate.TEST_ENGINE, "HYPNOMIX_E2E_ENGINE"):
        raw = os.environ.get(env_key)
        if raw:
            cand = Path(raw).expanduser()
            if _is_exec(cand):
                return cand

    if os.environ.get("HYPNOMIX_REQUIRE_LIVE_QA") != "1":
        return None

    # Auto-discover sibling v0.6.0 build tree first, then installed ~/.hypnomix/engine kits
    for sib in ("hypnomix-daw-v060", "hypnomix-daw"):
        top = REPO.parent / sib
        dev_launcher = top / "hypnomix" / "engine" / "engine-dev"
        waf_env = top / "build" / "gtk2_ardour" / "ardev_common_waf.sh"
        if _is_exec(dev_launcher) and waf_env.is_file():
            return dev_launcher
        raw_bin = top / "build" / "hypnomix" / "engine" / "hypnomix-engine"
        if _is_exec(raw_bin):
            return raw_bin

    return None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _build_tree_env(engine_bin: Path, base_env: dict[str, str]) -> dict[str, str]:
    """If launching raw build/hypnomix/engine/hypnomix-engine directly, populate build-tree paths."""
    env = dict(base_env)
    parts = engine_bin.resolve().parts
    if len(parts) >= 4 and parts[-4:-1] == ("build", "hypnomix", "engine"):
        top = engine_bin.resolve().parents[3]
        libs = top / "build" / "libs"
        if libs.is_dir():
            surf_dirs = [str(p) for p in sorted((libs / "surfaces").glob("*")) if p.is_dir()]
            back_dirs = [str(p) for p in sorted((libs / "backends").glob("*")) if p.is_dir()]
            lv2_dirs = [str(p) for p in (libs / "plugins", top / "libs" / "plugins") if p.is_dir()]
            env.setdefault("ARDOUR_DLL_PATH", str(libs))
            env.setdefault("ARDOUR_SURFACES_PATH", ":".join(surf_dirs))
            env.setdefault("ARDOUR_BACKEND_PATH", ":".join(back_dirs))
            env.setdefault("ARDOUR_PANNER_PATH", str(libs / "panners"))
            env.setdefault("ARDOUR_DATA_PATH", f"{top / 'share'}:{top / 'build'}:{top / 'gtk2_ardour'}:{top / 'build' / 'gtk2_ardour'}")
            env.setdefault("ARDOUR_CONFIG_PATH", f"{top}:{top / 'gtk2_ardour'}:{top / 'build'}:{top / 'build' / 'gtk2_ardour'}")
            env.setdefault("ARDOUR_EXPORT_FORMATS_PATH", str(top / "share" / "export"))
            env.setdefault("ARDOUR_MCP_PATH", str(top / "share" / "mcp"))
            if lv2_dirs:
                prev_lv2 = env.get("LV2_PATH", "")
                env["LV2_PATH"] = ":".join(lv2_dirs + ([prev_lv2] if prev_lv2 else []))
    return env


def _write_stereo_wav(path: Path, sr: int, secs: float, fn_l, fn_r) -> Path:
    n = int(round(sr * secs))
    fade = max(1, int(0.005 * sr))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            env = 1.0
            if i < fade:
                env = i / float(fade)
            elif i > n - 1 - fade:
                env = max(0.0, (n - 1 - i) / float(fade))
            t = i / float(sr)
            lv = max(-1.0, min(1.0, float(fn_l(t)) * env))
            rv = max(-1.0, min(1.0, float(fn_r(t)) * env))
            buf += struct.pack("<hh", int(round(lv * 32767.0)), int(round(rv * 32767.0)))
        wf.writeframes(bytes(buf))
    return path


def _read_wav_channels(path: Path) -> tuple[int, int, int, list[list[float]]]:
    """Read PCM WAV (16/24/32-bit) into (sample_rate, n_channels, sampwidth, [ch0_floats, ...])."""
    with wave.open(str(path), "rb") as wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    channels: list[list[float]] = [[] for _ in range(nch)]
    if sw == 2:
        total = len(raw) // 2
        vals = struct.unpack(f"<{total}h", raw)
        for ch in range(nch):
            channels[ch] = [v / 32768.0 for v in vals[ch::nch]]
    elif sw == 3:
        frame_bytes = 3 * nch
        for off in range(0, len(raw) - frame_bytes + 1, frame_bytes):
            for ch in range(nch):
                b = raw[off + ch * 3:off + (ch + 1) * 3]
                val = b[0] | (b[1] << 8) | (b[2] << 16)
                if val & 0x800000:
                    val -= 0x1000000
                channels[ch].append(val / 8388608.0)
    elif sw == 4:
        total = len(raw) // 4
        vals = struct.unpack(f"<{total}i", raw)
        for ch in range(nch):
            channels[ch] = [v / 2147483648.0 for v in vals[ch::nch]]
    else:
        raise ValueError(f"Unsupported WAV sample width: {sw}")
    return sr, nch, sw, channels


def _slice_steady(samples: list[float], sr: int, skip_sec: float = 0.25, dur_sec: float = 0.8) -> list[float]:
    s0 = min(max(0, int(skip_sec * sr)), max(0, len(samples) - 1))
    s1 = min(len(samples), s0 + int(dur_sec * sr))
    return samples[s0:s1]


def _rms(samples: list[float]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(x * x for x in samples) / float(len(samples)))


def _rms_db(samples: list[float]) -> float:
    r = _rms(samples)
    return 20.0 * math.log10(max(r, 1e-12))


def _all_finite(channels: list[list[float]]) -> bool:
    return bool(channels) and all(
        len(ch) > 0 and all(math.isfinite(x) for x in ch)
        for ch in channels
    )


def _fft_peak_hz(samples: list[float], sr: int, min_hz: float = 60.0, max_hz: float = 4000.0) -> float:
    """Compute dominant FFT peak frequency in Hz (numpy rfft + parabolic interp, with stdlib Goertzel fallback)."""
    n = min(len(samples), 32768)
    if n < 512:
        return 0.0
    seg = samples[:n]
    if _np is not None:
        arr = _np.asarray(seg, dtype=_np.float64)
        arr = arr - _np.mean(arr)
        win = _np.hanning(len(arr))
        spec = _np.abs(_np.fft.rfft(arr * win))
        freqs = _np.fft.rfftfreq(len(arr), d=1.0 / float(sr))
        lo = int(_np.searchsorted(freqs, min_hz))
        hi = int(_np.searchsorted(freqs, max_hz))
        if hi <= lo:
            return 0.0
        k = lo + int(_np.argmax(spec[lo:hi]))
        if 0 < k < len(spec) - 1:
            a, b, c = spec[k - 1], spec[k], spec[k + 1]
            denom = a - 2.0 * b + c
            delta = 0.5 * (a - c) / denom if abs(denom) > 1e-12 else 0.0
            return float((k + delta) * sr / len(arr))
        return float(freqs[k])

    # Pure-Python Goertzel coarse-to-fine peak search (exact, zero external deps)
    def _goertzel_power(freq_hz: float) -> float:
        w = 2.0 * math.pi * freq_hz / float(sr)
        coeff = 2.0 * math.cos(w)
        s1 = 0.0
        s2 = 0.0
        for x in seg[:4096]:
            s0 = x + coeff * s1 - s2
            s2 = s1
            s1 = s0
        return s1 * s1 + s2 * s2 - coeff * s1 * s2

    best_f = min_hz
    best_p = -1.0
    f = min_hz
    while f <= max_hz:
        p = _goertzel_power(f)
        if p > best_p:
            best_p, best_f = p, f
        f += 10.0
    for step in (2.0, 0.25):
        lo_f = max(min_hz, best_f - step * 6.0)
        hi_f = min(max_hz, best_f + step * 6.0)
        f = lo_f
        while f <= hi_f:
            p = _goertzel_power(f)
            if p > best_p:
                best_p, best_f = p, f
            f += step
    return best_f


class _LiveEngineHarness:
    """Manages an isolated `hypnomix-engine` subprocess on Dummy backend with strict MCP RPC."""

    def __init__(self, engine_bin: Path, scratch: Path) -> None:
        self.engine_bin = engine_bin
        self.scratch = scratch
        self.port = _pick_free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self.proc: subprocess.Popen | None = None
        self.req_id = 0
        self.stdout_path: Path | None = None
        self.stderr_path: Path | None = None
        self._out_fp = None
        self._err_fp = None

    def start(self, session_dir: Path, session_name: str, is_new: bool = True, tag: str = "run1") -> None:
        self.port = _pick_free_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        fake_home = self.scratch / "home"
        hx_home = self.scratch / "hxhome"
        hx_work = self.scratch / "hxwork"
        for d in (fake_home, hx_home, hx_work):
            d.mkdir(parents=True, exist_ok=True)

        env = {k: v for k, v in os.environ.items() if not k.startswith("HYPNOMIX_")}
        env.update({
            "HOME": str(fake_home),
            "USERPROFILE": str(fake_home),
            "HYPNOMIX_HOME": str(hx_home),
            "HYPNOMIX_APP_HOME": str(hx_work),
            "HYPNOMIX_USER_HOME": str(fake_home),
            "HYPNOMIX_DISKCARE": "off",
        })
        env = _build_tree_env(self.engine_bin, env)

        cmd = [
            str(self.engine_bin),
            "--backend", "None (Dummy)",
            "--port", str(self.port),
            "--no-websockets",
        ]
        if is_new:
            cmd.append("--new")
        cmd.extend(["--", str(session_dir), session_name])
        if sys.platform == "win32" and str(self.engine_bin).lower().endswith((".cmd", ".bat")):
            cmd = ["cmd.exe", "/c"] + cmd

        self.stdout_path = self.scratch / f"engine_{tag}.out"
        self.stderr_path = self.scratch / f"engine_{tag}.err"
        self._out_fp = open(self.stdout_path, "w", encoding="utf-8", errors="replace")
        self._err_fp = open(self.stderr_path, "w", encoding="utf-8", errors="replace")

        kwargs = {"stdout": self._out_fp, "stderr": self._err_fp, "env": env}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self.proc = subprocess.Popen(cmd, **kwargs)

        deadline = time.time() + 90.0
        while time.time() < deadline:
            if self.proc.poll() is not None:
                err_tail = self.stderr_path.read_text(encoding="utf-8", errors="replace")[-1200:]
                out_tail = self.stdout_path.read_text(encoding="utf-8", errors="replace")[-600:]
                raise RuntimeError(
                    f"hypnomix-engine exited early (rc={self.proc.returncode}):\nSTDOUT:\n{out_tail}\nSTDERR:\n{err_tail}"
                )
            try:
                self.call("session_get_info", {}, timeout=5.0)
                return
            except Exception:
                time.sleep(0.25)
        raise RuntimeError(f"hypnomix-engine did not become ready on port {self.port} within 90s")

    def stop(self) -> tuple[int, str]:
        """Terminate cleanly with SIGTERM and return (exit_code, stdout_text)."""
        rc = 0
        if self.proc is not None:
            if self.proc.poll() is None:
                if sys.platform == "win32":
                    self.proc.terminate()
                else:
                    self.proc.send_signal(signal.SIGTERM)
                try:
                    rc = int(self.proc.wait(timeout=20))
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    rc = int(self.proc.wait(timeout=5))
            else:
                rc = int(self.proc.returncode or 0)
            self.proc = None
        for fp in (self._out_fp, self._err_fp):
            if fp is not None:
                try:
                    fp.close()
                except Exception:
                    pass
        self._out_fp = None
        self._err_fp = None
        out_txt = self.stdout_path.read_text(encoding="utf-8", errors="replace") if self.stdout_path and self.stdout_path.is_file() else ""
        return rc, out_txt

    def raw(self, tool: str, args: dict | None = None, timeout: float = 60.0) -> dict:
        self.req_id += 1
        payload = json.dumps({
            "jsonrpc": "2.0",
            "id": self.req_id,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args or {}},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def call(self, tool: str, args: dict | None = None, timeout: float = 60.0) -> dict:
        body = self.raw(tool, args, timeout=timeout)
        if "error" in body:
            raise AssertionError(f"JSON-RPC error on {tool}({args}): {body['error']}")
        res = body.get("result") or {}
        if res.get("isError"):
            raise AssertionError(f"MCP tool error on {tool}({args}): {res.get('content')}")
        return res.get("structuredContent", res)


def _find_param_index(desc: dict, *substrings: str) -> tuple[int, dict]:
    for idx, p in enumerate(desc.get("parameters", [])):
        lbl = (p.get("label") or p.get("name") or "").lower()
        if all(s.lower() in lbl for s in substrings):
            return int(p.get("index", idx)), p
    raise AssertionError(f"Parameter matching {substrings!r} not found in {[p.get('label') for p in desc.get('parameters', [])]}")


class TestLiveEngineAudioTruthAndRoundTrip(unittest.TestCase):
    """Layer 2: End-to-end live `hypnomix-engine` DSP, audio-truth, and persistence gate."""

    def test_live_engine_v060_audio_truth_and_round_trip(self) -> None:
        engine_bin = _locate_engine_binary()
        if engine_bin is None:
            if os.environ.get("HYPNOMIX_REQUIRE_LIVE_QA") == "1":
                self.fail(
                    "HYPNOMIX_REQUIRE_LIVE_QA=1 set, but no hypnomix-engine binary was found "
                    "(set HYPNOMIX_TEST_ENGINE or build hypnomix-daw-v060)"
                )
            self.skipTest(_isolate.NO_ENGINE)

        tmp_base = "/tmp" if sys.platform != "win32" and Path("/tmp").is_dir() else None
        scratch = Path(tempfile.mkdtemp(prefix="hx-audio-truth-", dir=tmp_base))
        sess_dir = scratch / "AudioTruthSession"
        eng = _LiveEngineHarness(engine_bin, scratch)

        try:
            # 0. Boot isolated engine on Dummy backend and create fresh session
            eng.start(sess_dir, "AudioTruthSession", is_new=True, tag="open1")
            sinfo = eng.call("session_get_info")
            sr = int(sinfo.get("sampleRate", 48000))
            self.assertEqual(sr, 48000, f"expected 48000 Hz session sample rate, got {sr}")

            # Write test WAVs:
            # (a) 440 Hz stereo sine at -18 dBFS (amp=0.125) so +12 dB envelope stays headroom-safe!
            sine440 = _write_stereo_wav(
                scratch / "sine440.wav",
                sr=sr,
                secs=2.0,
                fn_l=lambda t: 0.125 * math.sin(2.0 * math.pi * 440.0 * t),
                fn_r=lambda t: 0.125 * math.sin(2.0 * math.pi * 440.0 * t),
            )
            # (b) Stereo M/S test tone at 1000 Hz: Mid = 0.25, Side = 0.08 -> L = 0.33, R = 0.17
            ms_wav = _write_stereo_wav(
                scratch / "ms1000.wav",
                sr=sr,
                secs=2.0,
                fn_l=lambda t: 0.33 * math.sin(2.0 * math.pi * 1000.0 * t),
                fn_r=lambda t: 0.17 * math.sin(2.0 * math.pi * 1000.0 * t),
            )

            # Create tracks
            eng.call("tracks_add", {"type": "audio", "name": "Sine440", "count": 1})
            eng.call("tracks_add", {"type": "audio", "name": "MSAudio", "count": 1})
            eng.call("tracks_add", {"type": "audio", "name": "FXAudit", "count": 1})
            eng.call("tracks_add", {"type": "midi", "name": "MidiLead", "count": 1})
            tracks = eng.call("tracks_list")["tracks"]
            tid_sine = str(next(t["id"] for t in tracks if t["name"] == "Sine440"))
            tid_ms = str(next(t["id"] for t in tracks if t["name"] == "MSAudio"))
            tid_fx = str(next(t["id"] for t in tracks if t["name"] == "FXAudit"))
            tid_midi = str(next(t["id"] for t in tracks if t["name"] == "MidiLead"))

            imp_sine = eng.call("session_import_audio", {"paths": [str(sine440)], "mode": "to_track", "track_id": tid_sine, "position_samples": 0})
            regs_s0 = eng.call("track_get_regions", {"id": tid_sine}).get("regions", [])
            self.assertTrue(regs_s0, f"no region after session_import_audio on Sine440: {imp_sine}")
            reg_sine = str(regs_s0[0].get("regionId") or regs_s0[0].get("id"))
            imp_ms = eng.call("session_import_audio", {"paths": [str(ms_wav)], "mode": "to_track", "track_id": tid_ms, "position_samples": 0})
            regs_ms0 = eng.call("track_get_regions", {"id": tid_ms}).get("regions", [])
            self.assertTrue(regs_ms0, f"no region after session_import_audio on MSAudio: {imp_ms}")

            # Mute MSAudio & FXAudit during Sine440 solo-free audio truth bounces
            eng.call("track_set_mute", {"id": tid_ms, "value": True})
            eng.call("track_set_mute", {"id": tid_fx, "value": True})

            # Create 1-bar MIDI clip on MidiLead
            mr = eng.call("midi_region_add_samples", {"trackId": tid_midi, "startSample": 0, "endSample": sr * 2, "name": "Bar1Midi"})
            mreg_id = str((mr.get("created") or {}).get("regionId") or mr.get("regionId") or (mr.get("region") or {}).get("id") or mr.get("id"))
            eng.call("midi_note_add_region_beat", {"regionId": mreg_id, "note": 60, "velocity": 100, "regionBeat": 0, "lengthBeats": 1})
            eng.call("midi_note_add_region_beat", {"regionId": mreg_id, "note": 64, "velocity": 96, "regionBeat": 1, "lengthBeats": 1})
            eng.call("midi_note_add_region_beat", {"regionId": mreg_id, "note": 67, "velocity": 92, "regionBeat": 2, "lengthBeats": 1})

            # ---- 1. Time Ops (session_insert_time, session_delete_time) + Undo ----
            shift = sr // 2
            eng.call("session_insert_time", {"at_sample": 0, "length_samples": shift})
            regs_shifted = eng.call("track_get_regions", {"id": tid_sine}).get("regions", [])
            pos_shifted = int(regs_shifted[0].get("positionSamples", regs_shifted[0].get("startSample", -1)))
            self.assertEqual(pos_shifted, shift, f"expected clip start={shift} after insert_time, got {regs_shifted[0]}")

            eng.call("session_undo")
            regs_undone = eng.call("track_get_regions", {"id": tid_sine}).get("regions", [])
            pos_undone = int(regs_undone[0].get("positionSamples", regs_undone[0].get("startSample", -1)))
            self.assertEqual(pos_undone, 0, f"undo did not restore exact sample position 0: {regs_undone[0]}")

            eng.call("session_insert_time", {"at_sample": 0, "length_samples": shift})
            eng.call("session_delete_time", {"start_sample": 0, "end_sample": shift})
            regs_del = eng.call("track_get_regions", {"id": tid_sine}).get("regions", [])
            pos_del = int(regs_del[0].get("positionSamples", regs_del[0].get("startSample", -1)))
            self.assertEqual(pos_del, 0, f"session_delete_time did not restore exact sample position 0: {regs_del[0]}")
            reg_sine = str(regs_del[0].get("regionId", regs_del[0].get("id", reg_sine)))

            # ---- 2. Track Delay (track_set_delay with `ms`) ----
            d_res = eng.call("track_set_delay", {"id": tid_sine, "ms": 14.5})
            self.assertAlmostEqual(float(d_res.get("delayMs", 0.0)), 14.5, delta=0.05)

            # ---- 3. Clip Gain Envelope (+12 dB = 3.98 linear) raises rendered RMS by ~12 dB ----
            dry_sine_wav = scratch / "bounce_dry_sine.wav"
            eng.call("session_export_mix", {
                "path": str(dry_sine_wav), "start_samples": 0, "end_samples": sr * 2,
                "bit_depth": 16, "wait_ms": 30000,
            })
            dry_sr, _, _, dry_ch = _read_wav_channels(dry_sine_wav)
            dry_seg = _slice_steady(dry_ch[0], dry_sr, skip_sec=0.3, dur_sec=0.8)
            dry_db = _rms_db(dry_seg)
            dry_hz = _fft_peak_hz(dry_seg, dry_sr)
            self.assertAlmostEqual(dry_hz, 440.0, delta=10.0, msg=f"baseline bounce freq={dry_hz:.1f} Hz")

            env_res = eng.call("region_set_envelope", {
                "region_id": reg_sine,
                "points": [[0, 3.98107], [sr * 2, 3.98107]],
            })
            self.assertTrue(env_res.get("envelopeActive"), f"region_set_envelope rejected +12 dB: {env_res}")

            boost_wav = scratch / "bounce_boost_12db.wav"
            eng.call("session_export_mix", {
                "path": str(boost_wav), "start_samples": 0, "end_samples": sr * 2,
                "bit_depth": 16, "wait_ms": 30000,
            })
            b_sr, _, _, b_ch = _read_wav_channels(boost_wav)
            boost_db = _rms_db(_slice_steady(b_ch[0], b_sr, skip_sec=0.3, dur_sec=0.8))
            gain_delta = boost_db - dry_db
            self.assertGreaterEqual(gain_delta, 10.5, f"+12 dB clip envelope delta too small: {gain_delta:.2f} dB")
            self.assertLessEqual(gain_delta, 13.5, f"+12 dB clip envelope delta too large: {gain_delta:.2f} dB")
            # Reset envelope
            eng.call("region_set_envelope", {"region_id": reg_sine, "points": []})

            # ---- 4. Clip Pitch Transpose (region_set_pitch +12 st -> 880 Hz +/- 25 Hz) ----
            p_res = eng.call("region_set_pitch", {
                "region_id": reg_sine, "semitones": 12, "cents": 0, "mode": "complex",
            })
            reg_sine = str(p_res.get("regionId", reg_sine))
            pitched_wav = scratch / "bounce_pitched_oct.wav"
            eng.call("session_export_mix", {
                "path": str(pitched_wav), "start_samples": 0, "end_samples": sr * 2,
                "bit_depth": 16, "wait_ms": 30000,
            })
            p_sr, _, _, p_ch = _read_wav_channels(pitched_wav)
            p_seg = _slice_steady(p_ch[0], p_sr, skip_sec=0.3, dur_sec=0.8)
            p_hz = _fft_peak_hz(p_seg, p_sr)
            p_rms = _rms(p_seg)
            self.assertGreater(p_rms, 0.02, "pitched complex bounce was silent")
            self.assertAlmostEqual(p_hz, 880.0, delta=25.0, msg=f"+12 st FFT peak was {p_hz:.1f} Hz (expected 880 +/- 25 Hz)")
            # Also verify complex_pro enables RubberBand OptionFormantPreserved (distinct envelope at 880 Hz)
            p_pro = eng.call("region_set_pitch", {
                "region_id": reg_sine, "semitones": 12, "cents": 0, "mode": "complex_pro", "formants": 85,
            })
            reg_sine = str(p_pro.get("regionId", reg_sine))
            pro_wav = scratch / "bounce_pitched_pro.wav"
            eng.call("session_export_mix", {
                "path": str(pro_wav), "start_samples": 0, "end_samples": sr * 2,
                "bit_depth": 16, "wait_ms": 30000,
            })
            pro_sr, _, _, pro_ch = _read_wav_channels(pro_wav)
            pro_seg = _slice_steady(pro_ch[0], pro_sr, skip_sec=0.3, dur_sec=0.8)
            self.assertAlmostEqual(_fft_peak_hz(pro_seg, pro_sr), 880.0, delta=25.0)
            self.assertLess(_rms(pro_seg), p_rms * 0.5, "complex_pro did not apply formant preservation")
            wc = eng.call("region_clear_warp", {"region_id": reg_sine})
            reg_sine = str(wc.get("regionId", reg_sine))

            # ---- 5. EQ Eight (urn:hypnomix:eq8) M/S Mode Audio Truth ----
            eng.call("track_set_mute", {"id": tid_sine, "value": True})
            eng.call("track_set_mute", {"id": tid_ms, "value": False})

            ms_dry_wav = scratch / "bounce_ms_dry.wav"
            eng.call("session_export_mix", {
                "path": str(ms_dry_wav), "start_samples": 0, "end_samples": sr * 2,
                "bit_depth": 16, "wait_ms": 30000,
            })
            ms_sr, ms_nch, _, ms_ch0 = _read_wav_channels(ms_dry_wav)
            self.assertEqual(ms_nch, 2)
            l0 = _slice_steady(ms_ch0[0], ms_sr, skip_sec=0.3, dur_sec=0.8)
            r0 = _slice_steady(ms_ch0[1], ms_sr, skip_sec=0.3, dur_sec=0.8)
            mid0_db = _rms_db([(a + b) * 0.5 for a, b in zip(l0, r0)])
            side0_db = _rms_db([(a - b) * 0.5 for a, b in zip(l0, r0)])

            avail_all = eng.call("plugin_list_available", {}).get("plugins", [])
            by_uri = {str(p.get("uniqueId") or p.get("pluginId") or p.get("uri") or ""): p for p in avail_all}
            # Also index by pluginId for matching
            for p in avail_all:
                pid = str(p.get("pluginId") or "")
                if pid:
                    by_uri[pid] = p

            eq8_info = by_uri.get("urn:hypnomix:eq8")
            self.assertIsNotNone(eq8_info, "urn:hypnomix:eq8 missing from plugin_list_available")
            add_eq8 = eng.call("plugin_add_by_plugin_id", {"id": tid_ms, "pluginId": eq8_info["pluginId"]})
            eq8_idx = int(add_eq8.get("pluginIndex", add_eq8.get("index", 0)))
            eq8_desc = eng.call("plugin_get_description", {"id": tid_ms, "pluginIndex": eq8_idx})

            p_chan_mode, _ = _find_param_index(eq8_desc, "channel mode")
            p_b4_on, _ = _find_param_index(eq8_desc, "band 4", "on")
            p_b4_type, _ = _find_param_index(eq8_desc, "band 4", "type")
            p_b4_freq, _ = _find_param_index(eq8_desc, "band 4", "freq")
            p_b4_gain, _ = _find_param_index(eq8_desc, "band 4", "gain")
            p_b4_ch, _ = _find_param_index(eq8_desc, "band 4", "channel")

            for pidx, val in (
                (p_chan_mode, 2.0),   # M/S mode
                (p_b4_on, 1.0),
                (p_b4_type, 3.0),     # Bell
                (p_b4_freq, 1000.0),
                (p_b4_gain, 12.0),    # +12 dB Side boost
                (p_b4_ch, 2.0),       # R / Side
            ):
                eng.call("plugin_set_parameter_by_index_value", {
                    "id": tid_ms, "pluginIndex": eq8_idx, "parameterIndex": pidx, "value": val,
                })

            ms_wet_wav = scratch / "bounce_ms_wet.wav"
            eng.call("session_export_mix", {
                "path": str(ms_wet_wav), "start_samples": 0, "end_samples": sr * 2,
                "bit_depth": 16, "wait_ms": 30000,
            })
            _, _, _, ms_ch1 = _read_wav_channels(ms_wet_wav)
            l1 = _slice_steady(ms_ch1[0], ms_sr, skip_sec=0.3, dur_sec=0.8)
            r1 = _slice_steady(ms_ch1[1], ms_sr, skip_sec=0.3, dur_sec=0.8)
            mid1_db = _rms_db([(a + b) * 0.5 for a, b in zip(l1, r1)])
            side1_db = _rms_db([(a - b) * 0.5 for a, b in zip(l1, r1)])

            self.assertLess(
                abs(mid1_db - mid0_db),
                0.5,
                f"EQ Eight M/S Side boost leaked into Mid: delta={mid1_db - mid0_db:+.2f} dB",
            )
            self.assertGreater(
                side1_db - side0_db,
                8.0,
                f"EQ Eight M/S Side +12 dB boost too weak: delta={side1_db - side0_db:+.2f} dB",
            )

            # ---- 6. All 10 New Engine 0.6.0 C99 LV2 Plug-ins + Tuner 440 Hz Truth ----
            eng.call("track_set_mute", {"id": tid_ms, "value": True})
            eng.call("track_set_mute", {"id": tid_sine, "value": False})
            eng.call("track_set_mute", {"id": tid_fx, "value": False})
            eng.call("session_import_audio", {"paths": [str(sine440)], "mode": "to_track", "track_id": tid_fx, "position_samples": 0})

            missing_lv2 = [u for u in NEW_V060_LV2_URIS if u not in by_uri]
            self.assertEqual(missing_lv2, [], f"Missing Engine 0.6.0 C99 LV2 plug-ins: {missing_lv2}")

            for uri in NEW_V060_LV2_URIS:
                target_tid = tid_midi if uri == "urn:hypnomix:synth" else tid_fx
                added = eng.call("plugin_add_by_plugin_id", {"id": target_tid, "pluginId": by_uri[uri]["pluginId"]})
                pidx = int(added.get("pluginIndex", added.get("index", 0)))
                self.assertGreaterEqual(pidx, 0)

                if uri == "urn:hypnomix:tuner":
                    # Put tuner on Sine440 and roll transport so YIN tracks 440 Hz
                    tuner_add = eng.call("plugin_add_by_plugin_id", {"id": tid_sine, "pluginId": by_uri[uri]["pluginId"]})
                    tuner_idx = int(tuner_add.get("pluginIndex", tuner_add.get("index", 0)))
                    eng.call("transport_locate_sample", {"sample": 0})
                    eng.call("transport_play")
                    measured_hz = 0.0
                    for _ in range(25):
                        time.sleep(0.08)
                        tdesc = eng.call("plugin_get_description", {"id": tid_sine, "pluginIndex": tuner_idx})
                        _, fp = _find_param_index(tdesc, "frequency")
                        measured_hz = float(fp.get("currentValue", 0.0))
                        if 438.0 <= measured_hz <= 442.0:
                            break
                    eng.call("transport_stop")
                    self.assertAlmostEqual(
                        measured_hz,
                        440.0,
                        delta=2.0,
                        msg=f"hx-tuner failed to track 440 Hz sine (reported {measured_hz:.2f} Hz)",
                    )
                    eng.call("plugin_remove", {"id": tid_sine, "pluginIndex": tuner_idx})

                # Bounce short finite non-NaN check with this plugin active
                plug_wav = scratch / f"plug_{uri.split(':')[-1]}.wav"
                eng.call("session_export_mix", {
                    "path": str(plug_wav), "start_samples": 0, "end_samples": sr // 2,
                    "bit_depth": 16, "wait_ms": 30000,
                })
                _, _, _, pch = _read_wav_channels(plug_wav)
                self.assertTrue(_all_finite(pch), f"Non-finite audio rendered with {uri}")
                eng.call("plugin_remove", {"id": target_tid, "pluginIndex": pidx})

            # ---- 7. All 8 Real-Time Lua MIDI FX (hx_midi_*) ----
            lua_plugins = eng.call("plugin_list_available", {"type": "lua"}).get("plugins", [])
            lua_by_name = {p.get("name"): p for p in lua_plugins}
            for fx_name in NEW_V060_LUA_MIDI_FX:
                p = lua_by_name.get(fx_name)
                self.assertIsNotNone(p, f"Lua MIDI FX {fx_name!r} missing from plugin_list_available")
                self.assertEqual(
                    p.get("category"),
                    "midi_effect",
                    f"{fx_name!r} category expected 'midi_effect', got {p.get('category')!r}",
                )

            # Load synth instrument on MidiLead, then load all 8 Lua MIDI FX pre-instrument (position: 0)
            eng.call("plugin_add_by_plugin_id", {"id": tid_midi, "pluginId": by_uri["urn:hypnomix:synth"]["pluginId"]})
            for fx_name in reversed(NEW_V060_LUA_MIDI_FX):
                eng.call("plugin_add_by_plugin_id", {
                    "id": tid_midi, "pluginId": lua_by_name[fx_name]["pluginId"], "position": 0,
                })
            midi_info = eng.call("track_get_info", {"id": tid_midi})
            midi_plug_names = [p.get("name") for p in sorted(midi_info.get("plugins", []), key=lambda x: x.get("index", 0))]
            self.assertEqual(
                midi_plug_names[:len(NEW_V060_LUA_MIDI_FX)],
                list(NEW_V060_LUA_MIDI_FX),
                f"Lua MIDI FX not loaded pre-instrument in order: {midi_plug_names}",
            )

            # ---- 8. 16 Macros + Variations + Randomize + RT Modulators (LFO + Env Follower) ----
            # Add EQ Eight to FXAudit for macro & modulator target
            add_eq_fx = eng.call("plugin_add_by_plugin_id", {"id": tid_fx, "pluginId": by_uri["urn:hypnomix:eq8"]["pluginId"]})
            eq_fx_idx = int(add_eq_fx.get("pluginIndex", add_eq_fx.get("index", 0)))
            eq_fx_desc = eng.call("plugin_get_description", {"id": tid_fx, "pluginIndex": eq_fx_idx})
            out_gain_idx, _ = _find_param_index(eq_fx_desc, "output gain")

            ml = eng.call("macro_list", {"track_id": tid_fx})
            self.assertEqual(len(ml.get("macros", [])), 16, "macro_list must expose 16 macros")

            eng.call("macro_map", {
                "track_id": tid_fx, "macro_index": 15,
                "plugin_index": eq_fx_idx, "parameter_index": out_gain_idx, "min": -12.0, "max": 12.0,
            })
            eng.call("macro_set", {"track_id": tid_fx, "macro_index": 15, "value": 0.25, "name": "Macro16"})
            eng.call("macro_variation_save", {"track_id": tid_fx, "name": "SceneA"})
            eng.call("macro_set", {"track_id": tid_fx, "macro_index": 15, "value": 0.75})
            eng.call("macro_variation_recall", {"track_id": tid_fx, "name": "SceneA"})

            desc_recalled = eng.call("plugin_get_description", {"id": tid_fx, "pluginIndex": eq_fx_idx})
            recalled_v = float(next(p["currentValue"] for p in desc_recalled["parameters"] if int(p["index"]) == out_gain_idx))
            self.assertAlmostEqual(recalled_v, -6.0, delta=0.2)

            rand_res = eng.call("macro_randomize", {"track_id": tid_fx, "seed": 123})
            self.assertGreaterEqual(int(rand_res.get("randomizedCount", 0)), 1)
            eng.call("session_undo")

            lfo = eng.call("mod_add", {
                "track_id": tid_fx, "type": "lfo", "name": "QaLFO",
                "waveform": "sine", "rate_hz": 5.0, "depth": 1.0, "offset": 0.0,
            })
            envf = eng.call("mod_add", {
                "track_id": tid_fx, "type": "env_follower", "name": "QaEnv",
                "attack_ms": 2.0, "release_ms": 60.0, "gain": 2.0, "sensitivity": 1.0,
            })
            eng.call("mod_map", {
                "track_id": tid_fx, "mod_index": lfo["index"],
                "target_track_id": tid_fx, "plugin_index": eq_fx_idx, "parameter_index": out_gain_idx,
                "min": -8.0, "max": 8.0, "depth": 1.0,
            })
            eng.call("transport_locate_sample", {"sample": 0})
            eng.call("transport_play")
            env_samples = []
            for _ in range(8):
                time.sleep(0.08)
                mlist = eng.call("mod_list", {"track_id": tid_fx}).get("modulators", [])
                ef = next(m for m in mlist if m["index"] == envf["index"])
                env_samples.append(float(ef.get("currentValue", 0.0)))
            eng.call("transport_stop")
            self.assertGreater(max(env_samples), 0.02, f"RT Env Follower did not read audio: {env_samples}")

            # ---- 9. Parallel Rack Chains (rack_add_chain, rack_set_chain_selector) ----
            prack = eng.call("rack_create", {"track_id": tid_ms, "name": "QaParallel", "parallel": True})
            rack_id = prack["rackId"]
            ch1 = eng.call("rack_add_chain", {"rack_id": rack_id, "name": "Dry", "chain_lo": 0, "chain_hi": 63, "fade_hi": 16})
            ch2 = eng.call("rack_add_chain", {"rack_id": rack_id, "name": "Wet", "chain_lo": 48, "chain_hi": 127, "fade_lo": 16})
            self.assertTrue(ch1.get("busId") and ch2.get("busId") and ch1["busId"] != ch2["busId"])
            sel_mid = eng.call("rack_set_chain_selector", {"rack_id": rack_id, "selector": 56.0})
            weights = {c["chainId"]: float(c["selectorWeight"]) for c in sel_mid.get("chains", [])}
            self.assertTrue(0.1 < weights[ch1["chainId"]] < 0.9 and 0.1 < weights[ch2["chainId"]] < 0.9, weights)

            # ---- 10. Export Audio Truth (mono, 44.1 kHz resample, stems via_master) ----
            eng.call("track_set_mute", {"id": tid_fx, "value": True})
            eng.call("track_set_mute", {"id": tid_sine, "value": False})

            mono_wav = scratch / "export_mono.wav"
            eng.call("session_export_mix", {
                "path": str(mono_wav), "start_samples": 0, "end_samples": sr,
                "bit_depth": 16, "mono": True, "wait_ms": 30000,
            })
            m_sr, m_nch, _, m_ch = _read_wav_channels(mono_wav)
            self.assertEqual(m_nch, 1, f"mono=true wrote {m_nch} channels")
            self.assertTrue(_all_finite(m_ch) and _rms(m_ch[0]) > 0.01)

            sr441_wav = scratch / "export_44100.wav"
            eng.call("session_export_mix", {
                "path": str(sr441_wav), "start_samples": 0, "end_samples": sr,
                "bit_depth": 16, "sample_rate": 44100, "wait_ms": 30000,
            })
            r_sr, _, _, r_ch = _read_wav_channels(sr441_wav)
            self.assertEqual(r_sr, 44100, f"sample_rate=44100 wrote {r_sr} Hz")
            self.assertTrue(_all_finite(r_ch) and _rms(r_ch[0]) > 0.01)

            stems_dir = scratch / "stems_via_master"
            stems_dir.mkdir()
            stems_res = eng.call("stems_export", {
                "tracks": [tid_sine], "tap": "via_master", "folder": str(stems_dir),
                "bit_depth": 16, "start_samples": 0, "end_samples": sr, "wait_ms": 30000,
            })
            self.assertEqual(stems_res.get("state"), "done", f"stems_export failed: {stems_res}")
            stem_files = sorted(stems_dir.glob("*.wav"))
            self.assertTrue(stem_files, "stems_export(via_master) produced no WAV files")
            _, _, _, st_ch = _read_wav_channels(stem_files[0])
            self.assertTrue(_all_finite(st_ch) and _rms(st_ch[0]) > 0.01, "via_master stem was silent or non-finite")

            # ---- 11. Control Surfaces, MIDI Comping, Track Flatten, Note Chance/VelRange, 64 Scenes ----
            surfs = eng.call("surface_list").get("surfaces", [])
            self.assertGreaterEqual(len(surfs), 3, f"expected >= 3 control surfaces, got {surfs}")

            # MIDI Comping (comp_range on MIDI track)
            pl0 = eng.call("playlist_list", {"track_id": tid_midi})
            comp_pl = str(pl0.get("activePlaylistId") or next(p["id"] for p in pl0["playlists"] if p.get("active")))
            take_pl_res = eng.call("playlist_new", {"track_id": tid_midi, "name": "MidiLead.take 1", "select": True})
            take_pl = str(take_pl_res.get("playlistId") or take_pl_res["id"])
            mr_take = eng.call("midi_region_add_samples", {"trackId": tid_midi, "startSample": 0, "endSample": sr * 2, "name": "Take1"})
            take_reg_id = str((mr_take.get("created") or {}).get("regionId") or mr_take.get("regionId") or (mr_take.get("region") or {}).get("id") or mr_take.get("id"))
            eng.call("midi_note_add_region_beat", {"regionId": take_reg_id, "note": 72, "velocity": 110, "regionBeat": 0.5, "lengthBeats": 1})
            eng.call("playlist_select", {"track_id": tid_midi, "playlist_id": comp_pl})
            comp_res = eng.call("comp_range", {
                "track_id": tid_midi, "take_playlist_id": take_pl,
                "start_sample": sr // 4, "end_sample": sr, "xfade_ms": 5.0,
            })
            self.assertGreaterEqual(len(comp_res.get("addedRegionIds", comp_res.get("added", []))), 1, f"MIDI comp_range failed: {comp_res}")

            # Track Flatten on dedicated audio track with an insert FX
            eng.call("tracks_add", {"type": "audio", "name": "FlattenMe", "count": 1})
            tid_flat = str(next(t["id"] for t in eng.call("tracks_list")["tracks"] if t["name"] == "FlattenMe"))
            eng.call("session_import_audio", {"paths": [str(sine440)], "mode": "to_track", "track_id": tid_flat, "position_samples": 0})
            eng.call("plugin_add_by_plugin_id", {"id": tid_flat, "pluginId": by_uri["urn:hypnomix:delay"]["pluginId"]})
            flat_res = eng.call("track_flatten", {"track_id": tid_flat})
            self.assertTrue(flat_res.get("flattened"), f"track_flatten failed: {flat_res}")
            self.assertEqual(len(eng.call("track_get_info", {"id": tid_flat}).get("plugins", [])), 0)

            # Note Chance & VelRange
            notes = eng.call("midi_note_list", {"regionId": mreg_id}).get("notes", [])
            n0_id = notes[0]["noteId"]
            eng.call("midi_note_edit", {
                "regionId": mreg_id,
                "edits": [{"noteId": n0_id, "probability": 0.4, "vel_range": -18}],
            })
            notes_after = eng.call("midi_note_list", {"regionId": mreg_id}).get("notes", [])
            n0 = next(n for n in notes_after if n["noteId"] == n0_id)
            self.assertAlmostEqual(float(n0.get("probability", 1.0)), 0.4, delta=0.01)
            self.assertEqual(int(n0.get("velRange", 0)), -18)

            # 64 Scenes + scene_set_tempo + scene_set_follow_action
            sc_list = eng.call("scene/list")
            self.assertEqual(int(sc_list.get("count", 0)), 64, "Session View must support 64 scenes")
            eng.call("scene_set_tempo", {"scene": 5, "bpm": 134.0, "meter_num": 4, "meter_den": 4})
            eng.call("scene_set_follow_action", {
                "scene": 5, "action": "next", "action2": "again", "probability": 30,
                "bars": 2, "beats": 0, "sixteenths": 0, "target_scene": 6,
            })

            # ---- 12. Save, Clean SIGTERM Shutdown (exit 0), Reopen & Persistence Verification ----
            eng.call("session_save")
            rc1, out1 = eng.stop()
            if sys.platform != "win32":
                self.assertEqual(rc1, 0, f"clean SIGTERM shutdown expected exit 0, got {rc1}\n{out1}")
                self.assertRegex(out1, r"HYPNOMIX-ENGINE STOPPED")

            eng.start(sess_dir, "AudioTruthSession", is_new=False, tag="reopen")

            # Verify Track Delay persisted
            sine_info2 = eng.call("track_get_info", {"id": tid_sine})
            self.assertAlmostEqual(float(sine_info2.get("delayMs", 0.0)), 14.5, delta=0.05)

            # Verify Macro Variations & RT Modulators persisted
            vnames2 = [v["name"] for v in eng.call("macro_variation_list", {"track_id": tid_fx}).get("variations", [])]
            self.assertIn("SceneA", vnames2)
            mods2 = eng.call("mod_list", {"track_id": tid_fx}).get("modulators", [])
            self.assertGreaterEqual(len(mods2), 2, f"RT modulators did not persist across reopen: {mods2}")

            # Verify Parallel Rack persisted
            racks2 = eng.call("rack_list", {"track_id": tid_ms}).get("racks", [])
            self.assertTrue(
                any(r.get("name") == "QaParallel" and len(r.get("chains", [])) == 2 for r in racks2),
                f"Parallel rack did not persist across reopen: {racks2}",
            )

            # Verify MIDI Note Chance & VelRange persisted
            notes2 = eng.call("midi_note_list", {"regionId": mreg_id}).get("notes", [])
            self.assertTrue(
                any(abs(float(n.get("probability", 1.0)) - 0.4) < 0.02 and int(n.get("velRange", 0)) == -18 for n in notes2),
                f"MIDI note probability/velRange did not persist: {notes2}",
            )

            # Verify Scene Tempo & Follow Action persisted
            sc5 = eng.call("scene/list")["scenes"][5]
            self.assertAlmostEqual(float(sc5.get("bpm") or 0.0), 134.0, delta=0.05)
            self.assertEqual((sc5.get("followAction") or {}).get("action"), "next")

            rc2, out2 = eng.stop()
            if sys.platform != "win32":
                self.assertEqual(rc2, 0, f"second clean SIGTERM shutdown expected exit 0, got {rc2}\n{out2}")
        finally:
            try:
                eng.stop()
            except Exception:
                pass
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
