#!/usr/bin/env python3
"""Regression suite for DJ knob extreme-sweep headroom, DC stability, and click-free smoothing.

Exercises both:
  1. Offline rendering in ``hypnomix.session.entrancer_fx`` across every section preset,
     mode enum, simultaneous 0% / 100% extreme setting, rapid parameter sweep, isolator
     unity crossing / kill toggle, and instant washout drop on a pure low-frequency stereo
     chord (110 + 220 + 440 Hz) and a punchy drum-and-bass loop.
  2. Real headless ``hypnomix-engine`` execution (when a local Studio engine kit is
     available) with ``HypnoMix Entrancer`` mounted on ``Master`` and on a live-recorded
     track while sweeping DJ parameters via ``plugin_set_parameter_by_index_value`` and
     dense automation curves.
"""
import json
import math
import os
import pwd
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

from hypnomix.ardour import LUA_FILES, sync_studio_scripts
from hypnomix.session import entrancer_fx


EXPECTED_33_PARAMS = [
    "Trance Amount",
    "Filter Pos (-LP/+HP)",
    "Filter Resonance",
    "Filter Drift",
    "Drift Bars",
    "Reverb Wash",
    "Reverb Size",
    "Delay Mix",
    "Delay Mode",
    "Delay Division",
    "Delay Feedback",
    "Slow Phaser",
    "Width Breathe",
    "Trance Pump",
    "Warmth",
    "Washout",
    "Keep Lows (120 Hz)",
    "Wet/Dry Mix",
    "Tempo (BPM)",
    "Saturation",
    "Distortion",
    "Reverb Mode",
    "Iso Low (dB)",
    "Iso Mid (dB)",
    "Iso High (dB)",
    "Kill Low",
    "Kill Mid",
    "Kill High",
    "Filter Wet/Dry",
    "Phaser Stages",
    "Pump Rate",
    "Saturation Mode",
    "Distortion Mode",
]


def _find_engine_kit():
    """Locate an installed Studio engine kit even when tests isolate HOME."""
    candidates = []
    env_bin = os.environ.get("HYPNOMIX_ENGINE")
    if env_bin:
        p = Path(env_bin)
        if p.is_file() and p.parent.name == "bin":
            candidates.append(p.parent.parent)
    roots = [Path.home() / ".hypnomix" / "engine"]
    try:
        pw_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        roots.append(pw_home / ".hypnomix" / "engine")
    except Exception:
        pass
    for base in roots:
        if base.is_dir():
            for child in sorted(base.iterdir(), reverse=True):
                if child.is_dir() and (child / "bin" / "hypnomix-engine").is_file():
                    candidates.append(child)
    for kit in candidates:
        if (kit / "bin" / "hypnomix-engine").is_file() and (
            (kit / "ADDON.json").is_file()
            or ((kit / "COPYING").is_file() and (kit / "SOURCE.txt").is_file())
        ):
            return kit
    return None


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _McpClient:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}/mcp"
        self._id = 0

    def rpc(self, method, params=None, timeout=60.0):
        self._id += 1
        body = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            body["params"] = params
        req = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
        if raw.startswith("event:") or "\ndata:" in raw or raw.startswith("data:"):
            lines = [ln[5:].strip() for ln in raw.splitlines() if ln.startswith("data:")]
            msg = json.loads(lines[-1])
        else:
            msg = json.loads(raw)
        if msg.get("error"):
            raise RuntimeError(f"MCP error ({method}): {msg['error']}")
        return msg.get("result")

    def tool(self, name, arguments=None, timeout=90.0):
        res = self.rpc("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        if res and res.get("isError"):
            raise RuntimeError(f"MCP tool error ({name}): {res}")
        content = (res or {}).get("content") or []
        joined = "\n".join(c.get("text", "") for c in content if c.get("type") == "text")
        try:
            return json.loads(joined)
        except Exception:
            return joined


def _make_pure_chord(sr=48000, dur_s=3.0, amp=0.45):
    """Continuous stereo low-frequency sine chord (110 + 220 + 440 Hz).

    Uses pure odd-symmetric sine sums with a 1.7 ms inter-channel delay so any
    symmetric waveshaper produces zero intrinsic even-harmonic DC bias while
    preserving stereo width, and any single-sample click or zipper step stands out
    sharply in the 2nd finite difference ``|y[n] - 2*y[n-1] + y[n-2]|``.
    """
    n = int(round(dur_s * sr))
    t_l = np.arange(n, dtype=np.float64) / sr
    t_r = t_l - 0.0017
    sig_l = amp * (
        0.50 * np.sin(2.0 * np.pi * 110.0 * t_l)
        + 0.32 * np.sin(2.0 * np.pi * 220.0 * t_l)
        + 0.18 * np.sin(2.0 * np.pi * 440.0 * t_l)
    )
    sig_r = amp * (
        0.50 * np.sin(2.0 * np.pi * 110.0 * t_r)
        + 0.32 * np.sin(2.0 * np.pi * 220.0 * t_r)
        + 0.18 * np.sin(2.0 * np.pi * 440.0 * t_r)
    )
    fade = min(int(0.025 * sr), n // 8)
    if fade > 0:
        env = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade))
        w = np.ones(n, dtype=np.float64)
        w[:fade] = env
        w[-fade:] = env[::-1]
        sig_l *= w
        sig_r *= w
    return np.stack([sig_l, sig_r], axis=1)


def _make_drum_bass(sr=48000, bpm=128.0, bars=2):
    """Synthesize a punchy stereo drum-and-bass loop peaking near -1.5 dBFS."""
    beat_s = 60.0 / bpm
    total_beats = bars * 4
    n = int(round(total_beats * beat_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    rng = np.random.default_rng(12801)

    l_ch = np.zeros(n, dtype=np.float64)
    r_ch = np.zeros(n, dtype=np.float64)

    beat_n = int(round(beat_s * sr))
    for b in range(total_beats):
        s0 = b * beat_n
        kn = min(int(0.32 * sr), n - s0)
        if kn > 0:
            kt = np.arange(kn, dtype=np.float64) / sr
            k_phase = 2.0 * np.pi * (52.0 * kt + (98.0 / 28.0) * (1.0 - np.exp(-28.0 * kt)))
            kick = 0.72 * np.sin(k_phase) * np.exp(-9.5 * kt)
            l_ch[s0:s0 + kn] += kick
            r_ch[s0:s0 + kn] += kick

        bs0 = s0 + beat_n // 2
        bn = min(int(0.24 * sr), n - bs0)
        if bn > 0:
            bt = np.arange(bn, dtype=np.float64) / sr
            f0 = 55.0 if (b % 4) < 3 else 65.41
            bass = (
                0.42 * np.sin(2.0 * np.pi * f0 * bt)
                + 0.22 * np.sin(2.0 * np.pi * 2.0 * f0 * bt)
                + 0.11 * np.sin(2.0 * np.pi * 3.0 * f0 * bt)
            ) * np.exp(-4.5 * bt)
            bass *= np.minimum(1.0, bt / 0.006)
            l_ch[bs0:bs0 + bn] += bass * 1.03
            r_ch[bs0:bs0 + bn] += bass * 0.97

        if b % 2 == 1:
            sn = min(int(0.18 * sr), n - s0)
            if sn > 0:
                st = np.arange(sn, dtype=np.float64) / sr
                nz = rng.standard_normal(sn)
                nz = np.convolve(nz, np.ones(6) / 6.0, mode="same")
                snare = (0.28 * nz * np.exp(-22.0 * st) + 0.22 * np.sin(2.0 * np.pi * 190.0 * st) * np.exp(-26.0 * st))
                l_ch[s0:s0 + sn] += snare * 0.96
                r_ch[s0:s0 + sn] += snare * 1.04

    out = np.stack([l_ch, r_ch], axis=1)
    pk = float(np.max(np.abs(out))) + 1e-12
    out *= 0.84 / pk
    fade = min(int(0.015 * sr), n // 16)
    if fade > 0:
        env = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade))
        out[:fade] *= env[:, None]
        out[-fade:] *= env[::-1, None]
    return out


def _measure_signal(y, sr=48000, trim_s=0.15):
    """Return headroom, DC offset, and 2nd-derivative click metrics."""
    y2 = y[:, None] if y.ndim == 1 else y
    finite = bool(np.all(np.isfinite(y2)))
    if not finite:
        return {"finite": False, "peak": float("inf"), "dc": float("inf"), "max_d2": float("inf"), "crest_d2": float("inf")}
    trim = int(round(trim_s * sr))
    seg = y2[trim:len(y2) - trim] if len(y2) > 2 * trim + 64 else y2
    peak = float(np.max(np.abs(y2)))
    dc = float(np.max(np.abs(np.mean(seg, axis=0))))
    d2 = np.abs(seg[2:] - 2.0 * seg[1:-1] + seg[:-2])
    max_d2 = float(np.max(d2)) if len(d2) else 0.0
    med_d2 = float(np.median(d2)) + 1e-9 if len(d2) else 1e-9
    return {
        "finite": finite,
        "peak": peak,
        "dc": dc,
        "max_d2": max_d2,
        "crest_d2": max_d2 / med_d2,
    }


class TestEntrancerFxClickAndExtremes(unittest.TestCase):
    """Offline ``hypnomix.session.entrancer_fx`` extreme-value and rapid-sweep torture suite."""

    @classmethod
    def setUpClass(cls):
        cls.sr = 48000
        cls.bpm = 128.0
        cls.chord = _make_pure_chord(sr=cls.sr, dur_s=3.0, amp=0.45)
        cls.drums = _make_drum_bass(sr=cls.sr, bpm=cls.bpm, bars=2)

    def _assert_clean_chord(self, label, y, max_d2_limit=0.035):
        m = _measure_signal(y, sr=self.sr)
        self.assertTrue(m["finite"], f"{label}: NaN/Inf in output")
        self.assertLessEqual(m["peak"], 1.0, f"{label}: clipped at peak={m['peak']:.4f}")
        self.assertLessEqual(m["dc"], 0.02, f"{label}: excessive DC offset={m['dc']:.5f}")
        self.assertLess(
            m["max_d2"],
            max_d2_limit,
            f"{label}: click discontinuity detected (max_d2={m['max_d2']:.5f}, crest={m['crest_d2']:.1f})",
        )

    def _assert_clean_drums(self, label, y):
        m = _measure_signal(y, sr=self.sr)
        self.assertTrue(m["finite"], f"{label}: NaN/Inf in drum+bass output")
        self.assertLessEqual(m["peak"], 1.0, f"{label}: drum+bass clipped at peak={m['peak']:.4f}")
        self.assertLessEqual(m["dc"], 0.02, f"{label}: drum+bass DC offset={m['dc']:.5f}")

    def test_all_presets_and_modes_are_click_and_clip_free(self):
        for preset in sorted(entrancer_fx.SECTION_PRESETS):
            y = entrancer_fx.render(self.chord, self.sr, self.bpm, preset=preset)
            self._assert_clean_chord(f"preset={preset}", y)
            yd = entrancer_fx.render(self.drums, self.sr, self.bpm, preset=preset)
            self._assert_clean_drums(f"preset={preset}_drums", yd)

        for rmode in entrancer_fx.REVERB_MODES:
            y = entrancer_fx.render(
                self.chord, self.sr, self.bpm,
                trance=1.0, reverb_mix=0.85, reverb_size=0.95, reverb_mode=rmode,
            )
            self._assert_clean_chord(f"reverb_mode={rmode}", y)

        for dmode in entrancer_fx.DELAY_MODES:
            y = entrancer_fx.render(
                self.chord, self.sr, self.bpm,
                trance=1.0, delay_mix=0.85, delay_fb=0.82, delay_mode=dmode,
            )
            self._assert_clean_chord(f"delay_mode={dmode}", y)

        for smode in entrancer_fx.SAT_MODES:
            y = entrancer_fx.render(
                self.chord, self.sr, self.bpm,
                saturation=1.0, saturation_mode=smode,
            )
            self._assert_clean_chord(f"sat_mode={smode}", y)

        for dmode in entrancer_fx.DIST_MODES:
            max_lim = 0.085 if dmode in ("bitcrush", "hard_clip", "fuzz") else 0.045
            y = entrancer_fx.render(
                self.chord, self.sr, self.bpm,
                distortion=1.0, distortion_mode=dmode,
            )
            self._assert_clean_chord(f"dist_mode={dmode}", y, max_d2_limit=max_lim)

    def test_extreme_static_knob_combinations(self):
        extreme_cases = {
            "all_zero": dict(
                trance=0.0, filter_pos=0.0, filter_res=0.0, filter_drift=0.0,
                reverb_mix=0.0, reverb_size=0.0, delay_mix=0.0, delay_fb=0.0,
                phaser_mix=0.0, width_mod=0.0, pump_depth=0.0, warmth=0.0,
                saturation=0.0, distortion=0.0, washout=0.0,
                iso_low=1.0, iso_mid=1.0, iso_high=1.0, mix=1.0,
            ),
            "lp_extreme_res": dict(trance=1.0, filter_pos=-1.0, filter_res=0.85, filter_wet=1.0),
            "hp_extreme_res": dict(trance=1.0, filter_pos=1.0, filter_res=0.85, filter_wet=1.0),
            "washout_max_shimmer": dict(
                trance=1.0, washout=1.0, reverb_mix=1.0, reverb_size=1.0, reverb_mode="shimmer",
            ),
            "delay_max_fb": dict(
                trance=1.0, delay_mix=1.0, delay_fb=0.90, delay_mode="shimmer", delay_div="3/16",
            ),
            "phaser_8stage_width_pump": dict(
                trance=1.0, phaser_mix=1.0, phaser_stages=8, width_mod=1.0, pump_depth=1.0, pump_rate="1/8",
            ),
            "width_mono_collapse": dict(trance=1.0, width_mod=0.0, reverb_mix=0.6, delay_mix=0.5),
            "full_dirt_stack": dict(
                trance=1.0, warmth=1.0, saturation=1.0, saturation_mode="tube",
                distortion=1.0, distortion_mode="tube_drive",
            ),
            "isolator_plus_12db": dict(
                trance=0.5, warmth=0.0, iso_low=3.981, iso_mid=3.981, iso_high=3.981,
            ),
            "isolator_all_killed": dict(trance=0.5, iso_low=0.0, iso_mid=0.0, iso_high=0.0),
            "all_knobs_100_percent": dict(
                trance=1.0, filter_pos=0.45, filter_res=0.85, filter_drift=1.0, filter_wet=1.0,
                reverb_mix=1.0, reverb_size=1.0, reverb_mode="shimmer",
                delay_mix=1.0, delay_fb=0.90, delay_mode="pingpong",
                phaser_mix=1.0, phaser_stages=8, width_mod=1.0,
                pump_depth=1.0, pump_rate="1/8",
                warmth=0.0, saturation=1.0, distortion=1.0, washout=1.0,
                iso_low=3.981, iso_mid=3.981, iso_high=3.981, mix=1.0,
            ),
        }
        for name, kw in extreme_cases.items():
            yc = entrancer_fx.render(self.chord, self.sr, self.bpm, **kw)
            self._assert_clean_chord(f"extreme_{name}_chord", yc, max_d2_limit=0.05)
            yd = entrancer_fx.render(self.drums, self.sr, self.bpm, **kw)
            self._assert_clean_drums(f"extreme_{name}_drums", yd)

    def test_rapid_automation_sweeps_and_kill_toggles_click_free(self):
        n = len(self.chord)
        t_sec = np.arange(n, dtype=np.float64) / self.sr
        def curve(pts):
            return np.interp(t_sec, [p[0] for p in pts], [p[1] for p in pts])

        tri_bi = curve([(0.0, -1.0), (1.5, 1.0), (3.0, -1.0)])
        tri_uni = curve([(0.0, 0.0), (1.5, 1.0), (3.0, 0.0)])
        drop_snap = curve([(0.0, 0.0), (1.4, 1.0), (1.4005, 0.0), (3.0, 0.0)])
        kill_steps = curve([
            (0.0, 1.0), (0.6, 1.0), (0.6005, 0.0),
            (1.2, 0.0), (1.2005, 3.981),
            (1.9, 3.981), (1.9005, 1.0), (3.0, 1.0),
        ])
        sweep_cases = {
            "filter_pos_sweep": dict(trance=1.0, filter_pos=tri_bi, filter_res=0.80, filter_wet=1.0),
            "washout_sweep": dict(trance=0.8, washout=tri_uni),
            "washout_drop_snap": dict(trance=0.8, washout=drop_snap),
            "reverb_sweep": dict(trance=1.0, reverb_mix=tri_uni, reverb_size=0.95, reverb_mode="shimmer"),
            "delay_sweep": dict(trance=1.0, delay_mix=tri_uni, delay_fb=0.85),
            "phaser_sweep": dict(trance=1.0, phaser_mix=tri_uni, phaser_stages=8),
            "pump_sweep": dict(trance=1.0, pump_depth=tri_uni, pump_rate="1/8"),
            "saturation_sweep": dict(trance=1.0, saturation=tri_uni),
            "distortion_sweep": dict(trance=1.0, distortion=tri_uni, distortion_mode="tube_drive"),
            "iso_low_kills_and_boost": dict(trance=0.4, warmth=0.0, iso_low=kill_steps),
            "iso_mid_kills_and_boost": dict(trance=0.4, warmth=0.0, iso_mid=kill_steps),
            "iso_high_kills_and_boost": dict(trance=0.4, warmth=0.0, iso_high=kill_steps),
        }
        for name, kw in sweep_cases.items():
            y = entrancer_fx.render(self.chord, self.sr, self.bpm, **kw)
            self._assert_clean_chord(f"sweep_{name}", y, max_d2_limit=0.04)

    def test_clean_flat_default_and_filter_wet_dry_43_percent_no_dropout(self):
        # Default 'clean_flat' leaves audio untouched until a knob is moved
        y_def = entrancer_fx.render(self.chord, self.sr, self.bpm)
        self.assertLess(float(np.max(np.abs(y_def - self.chord))), 1e-9)

        dry_rms = float(np.sqrt(np.mean(self.chord ** 2)))
        for fpos in (0.0, -0.5, 0.5):
            for fwet in (0.0, 0.25, 0.43, 0.50, 0.75, 1.0):
                y = entrancer_fx.render(
                    self.chord, self.sr, self.bpm,
                    trance=1.0, filter_pos=fpos, filter_res=0.35, filter_wet=fwet, keep_lows=False,
                )
                self._assert_clean_chord(f"fwet_{fwet}_fpos_{fpos}", y)
                rms = float(np.sqrt(np.mean(y ** 2)))
                min_ratio = 0.96 if abs(fpos) < 1e-6 else max(0.03, 0.82 * (1.0 - fwet))
                self.assertGreater(
                    rms / dry_rms,
                    min_ratio,
                    f"Filter Wet/Dry dropped out at filter_wet={fwet}, filter_pos={fpos} (ratio={rms / dry_rms:.3f})",
                )

    def test_delay_drums_only_2bar_and_pump_wet_dry(self):
        # Sustained chord tail after cutoff: Drums Only gates sustained chord much lower than Full Mix
        pad = np.vstack([self.chord, np.zeros((self.sr, 2), dtype=np.float64)])
        y_full = entrancer_fx.render(
            pad, self.sr, self.bpm,
            trance=1.0, delay_mix=0.9, delay_fb=0.55, delay_div="1/4", delay_drums_only=False, mix=1.0,
        )
        y_drums_chord = entrancer_fx.render(
            pad, self.sr, self.bpm,
            trance=1.0, delay_mix=0.9, delay_fb=0.55, delay_div="1/4", delay_drums_only=True, mix=1.0,
        )
        tail_full = float(np.sqrt(np.mean(y_full[len(self.chord) + 2000:] ** 2)))
        tail_drums = float(np.sqrt(np.mean(y_drums_chord[len(self.chord) + 2000:] ** 2)))
        self.assertLess(tail_drums, tail_full * 0.45)

        # 2-bar delay division ('2 bar' & '2/1') and pump_mix run cleanly on drums
        for div in ("2 bar", "2/1"):
            yd = entrancer_fx.render(
                self.drums, self.sr, self.bpm,
                trance=1.0, delay_mix=0.65, delay_fb=0.5, delay_div=div, delay_drums_only=True,
                pump_depth=0.9, pump_mix=0.5,
            )
            self._assert_clean_drums(f"drums_only_{div}", yd)


class TestLiveEngineDjClickAndExtremes(unittest.TestCase):
    """Real headless ``hypnomix-engine`` DJ knob torture and real-time live sweep tests."""

    @classmethod
    def setUpClass(cls):
        cls.src_kit = _find_engine_kit()
        if cls.src_kit is None:
            raise unittest.SkipTest("No local Studio engine kit installed for live DJ DSP torture test")

        cls._td_obj = tempfile.TemporaryDirectory(prefix="hx-test-dj-click-")
        cls.td = Path(cls._td_obj.name)
        cls.kit = cls.td / "engine" / cls.src_kit.name
        shutil.copytree(cls.src_kit, cls.kit, symlinks=True)

        for fname in LUA_FILES:
            p = cls.kit / "share" / "scripts" / fname
            if p.exists():
                p.unlink()
        sync_studio_scripts(cls.kit)

        home = cls.td / "home"
        home.mkdir()
        cls.port = _free_port()
        env = dict(os.environ)
        env["HOME"] = str(home)
        env["HYPNOMIX_HOME"] = str(home / ".hypnomix")
        env["HYPNOMIX_APP_HOME"] = str(home / ".hypnomix-app")
        env["HYPNOMIX_DISKCARE"] = "off"

        cls.proc = subprocess.Popen(
            [
                str(cls.kit / "bin" / "hypnomix-engine"),
                "-b", "None (Dummy)",
                "--no-websockets",
                "-r", "48000",
                "-B", "256",
                "-p", str(cls.port),
                "--new",
                "--", str(cls.td / "sess"), "dj_click_qa",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )
        ready = False
        deadline = time.time() + 30.0
        while time.time() < deadline:
            ln = cls.proc.stdout.readline()
            if not ln:
                break
            if "HYPNOMIX-ENGINE READY" in ln:
                ready = True
                break
            if "HYPNOMIX-ENGINE ERROR" in ln:
                cls.tearDownClass()
                raise RuntimeError(ln.strip())
        if not ready:
            cls.tearDownClass()
            raise RuntimeError("Headless Studio engine did not become ready")

        cls.cli = _McpClient(cls.port)
        cls.cli.rpc("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "test_dj_click_and_extremes", "version": "1"},
        })

        cls.sr = 48000
        cls.dur_s = 3.0
        cls.n_samples = int(round(cls.dur_s * cls.sr))

        chord = _make_pure_chord(sr=cls.sr, dur_s=cls.dur_s, amp=0.45)
        drums = _make_drum_bass(sr=cls.sr, bpm=128.0, bars=2)
        cls.chord_wav = cls.td / "chord.wav"
        cls.drums_wav = cls.td / "drums.wav"
        sf.write(str(cls.chord_wav), chord, cls.sr, subtype="FLOAT")
        sf.write(str(cls.drums_wav), drums, cls.sr, subtype="FLOAT")

        avail = cls.cli.tool("plugin_list_available", {"search": "HypnoMix Entrancer"})
        by_name = {p["name"]: p for p in avail.get("plugins") or []}
        cls.ent_plugin_id = by_name["HypnoMix Entrancer"]["pluginId"]

        tracks = cls.cli.tool("tracks_list", {"includeHidden": True})
        cls.master_id = next(
            r["id"] for r in tracks["tracks"] if r.get("isMaster") or r["name"] == "Master"
        )

        tr_c = cls.cli.tool("tracks_add", {
            "type": "audio", "count": 1, "name": "ChordSrc", "inputChannels": 2, "outputChannels": 2,
        })
        cls.chord_tid = tr_c["created"]["routes"][0]["id"]
        cls.cli.tool("session_import_audio", {
            "paths": [str(cls.chord_wav)], "mode": "to_track", "track_id": cls.chord_tid, "position_samples": 0,
        })

        tr_d = cls.cli.tool("tracks_add", {
            "type": "audio", "count": 1, "name": "DrumSrc", "inputChannels": 2, "outputChannels": 2,
        })
        cls.drum_tid = tr_d["created"]["routes"][0]["id"]
        cls.cli.tool("session_import_audio", {
            "paths": [str(cls.drums_wav)], "mode": "to_track", "track_id": cls.drum_tid, "position_samples": 0,
        })
        cls.cli.tool("track_set_mute", {"id": cls.drum_tid, "value": True})

        added = cls.cli.tool("plugin_add_by_plugin_id", {
            "id": cls.master_id, "pluginId": cls.ent_plugin_id, "position": 0, "enabled": True,
        })
        cls.master_pidx = added["pluginIndex"]
        cls.desc = cls.cli.tool("plugin_get_description", {"id": cls.master_id, "pluginIndex": cls.master_pidx})
        cls.defaults = {p["index"]: float(p["default"]) for p in cls.desc["parameters"]}
        auto_list = cls.cli.tool("automation_list", {"track_id": cls.master_id})["controls"]
        cls.ctrl_by_param = {
            c["parameterIndex"]: c["control"]
            for c in auto_list
            if c.get("kind") == "plugin" and c.get("pluginIndex") == cls.master_pidx
        }
        cls._dirty_params = set(cls.defaults.keys())
        cls._dirty_auto = set()

    @classmethod
    def tearDownClass(cls):
        proc = getattr(cls, "proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        td_obj = getattr(cls, "_td_obj", None)
        if td_obj is not None:
            td_obj.cleanup()

    def _set_master_param(self, idx, val):
        self.cli.tool("plugin_set_parameter_by_index_value", {
            "id": self.master_id,
            "pluginIndex": self.master_pidx,
            "parameterIndex": int(idx),
            "value": float(val),
        })
        self._dirty_params.add(int(idx))

    def _reset_master_entrancer(self):
        for idx in sorted(self._dirty_auto):
            self.cli.tool("automation_set_state", {
                "track_id": self.master_id,
                "control": self.ctrl_by_param[idx],
                "state": "manual",
            })
        self._dirty_auto.clear()
        for idx in sorted(self._dirty_params):
            self.cli.tool("plugin_set_parameter_by_index_value", {
                "id": self.master_id,
                "pluginIndex": self.master_pidx,
                "parameterIndex": idx,
                "value": float(self.defaults[idx]),
            })
        self._dirty_params.clear()

    def _export_master(self, tag, end_samples=None):
        out_wav = self.td / f"export_{tag}.wav"
        if out_wav.exists():
            out_wav.unlink()
        self.cli.tool("session_export_mix", {
            "path": str(out_wav),
            "format": "wav",
            "start_samples": 0,
            "end_samples": int(end_samples or self.n_samples),
            "bit_depth": 24,
            "wait_ms": 60000,
        })
        y, _ = sf.read(str(out_wav), dtype="float64", always_2d=True)
        return y

    def test_01_all_33_parameters_exposed_on_master(self):
        labels = [p["label"] for p in self.desc["parameters"]]
        self.assertEqual(labels, EXPECTED_33_PARAMS)
        self.assertEqual(len(self.ctrl_by_param), 33)

    def test_02_continuous_dj_sweeps_and_kills_on_master_click_free(self):
        self.cli.tool("track_set_mute", {"id": self.chord_tid, "value": False})
        self.cli.tool("track_set_mute", {"id": self.drum_tid, "value": True})

        sweep_specs = [
            ("filter_pos_extreme", 1, {0: 1.0, 2: 0.80, 28: 1.0}, [(0.0, -1.0), (1.5, 1.0), (3.0, -1.0)]),
            ("reverb_size_modulation", 6, {0: 1.0, 5: 0.85, 21: 2.0}, [(0.0, 0.1), (1.5, 1.0), (3.0, 0.1)]),
            ("delay_mix_reengage", 7, {0: 1.0, 10: 0.82}, [(0.0, 0.75), (0.75, 0.75), (0.80, 0.0), (2.0, 0.0), (2.05, 0.75), (3.0, 0.75)]),
            ("phaser_8stage_sweep", 11, {0: 1.0, 29: 8.0}, [(0.0, 0.0), (1.5, 1.0), (3.0, 0.0)]),
            ("trance_pump_sweep", 13, {0: 1.0, 30: 1.0}, [(0.0, 0.0), (1.5, 1.0), (3.0, 0.0)]),
            ("washout_drop_snap", 15, {0: 0.8}, [(0.0, 0.0), (1.45, 1.0), (1.451, 0.0), (3.0, 0.0)]),
            ("saturation_sweep", 19, {0: 1.0}, [(0.0, 0.0), (1.5, 1.0), (3.0, 0.0)]),
            ("distortion_sweep", 20, {0: 1.0, 32: 0.0}, [(0.0, 0.0), (1.5, 1.0), (3.0, 0.0)]),
            ("iso_low_unity_crossing", 22, {0: 0.3}, [(0.0, -24.0), (1.0, 0.0), (2.0, 12.0), (3.0, -12.0)]),
            ("kill_low_toggle", 25, {0: 0.3}, [(0.0, 0.0), (0.75, 0.0), (0.751, 1.0), (1.75, 1.0), (1.751, 0.0), (3.0, 0.0)]),
            ("kill_mid_toggle", 26, {0: 0.3}, [(0.0, 0.0), (0.75, 0.0), (0.751, 1.0), (1.75, 1.0), (1.751, 0.0), (3.0, 0.0)]),
            ("kill_high_toggle", 27, {0: 0.3}, [(0.0, 0.0), (0.75, 0.0), (0.751, 1.0), (1.75, 1.0), (1.751, 0.0), (3.0, 0.0)]),
        ]

        for name, param_idx, prereqs, pts in sweep_specs:
            self._reset_master_entrancer()
            for k, v in prereqs.items():
                self._set_master_param(k, v)
            self.cli.tool("automation_write", {
                "track_id": self.master_id,
                "control": self.ctrl_by_param[param_idx],
                "points": [{"time": float(t), "value": float(v)} for t, v in pts],
                "mode": "replace_all",
                "curve": "linear",
                "state": "play",
                "guard": False,
                "force": True,
            })
            self._dirty_auto.add(param_idx)
            self._dirty_params.add(param_idx)
            y = self._export_master(name)
            m = _measure_signal(y, sr=self.sr)
            self.assertTrue(m["finite"], f"{name}: NaN/Inf in Master export")
            self.assertLess(m["peak"], 0.98, f"{name}: Master export clipped (peak={m['peak']:.4f})")
            self.assertLessEqual(m["dc"], 0.02, f"{name}: excessive DC offset={m['dc']:.5f}")
            self.assertLess(
                m["max_d2"],
                0.025,
                f"{name}: rhythmic/step click detected (max_d2={m['max_d2']:.5f}, crest={m['crest_d2']:.1f})",
            )

    def test_03_simultaneous_0_and_100_percent_extremes_chord_and_drums(self):
        all_zero = {
            0: 0.0, 1: 0.0, 2: 0.0, 3: 0.0, 5: 0.0, 6: 0.1, 7: 0.0, 10: 0.0,
            11: 0.0, 12: 0.0, 13: 0.0, 14: 0.0, 15: 0.0, 17: 1.0, 19: 0.0, 20: 0.0,
            22: 0.0, 23: 0.0, 24: 0.0, 25: 0.0, 26: 0.0, 27: 0.0, 28: 0.0,
        }
        all_max = {
            0: 1.0, 1: 0.45, 2: 0.85, 3: 1.0, 5: 1.0, 6: 1.0, 7: 1.0, 10: 0.90,
            11: 1.0, 12: 1.0, 13: 1.0, 14: 1.0, 15: 1.0, 17: 1.0, 19: 1.0, 20: 1.0,
            21: 2.0, 22: 12.0, 23: 12.0, 24: 12.0, 28: 1.0, 29: 8.0, 30: 1.0, 31: 1.0, 32: 0.0,
        }

        for src_label, chord_mute, drum_mute, end_n in (
            ("chord", False, True, self.n_samples),
            ("drums", True, False, int(round(2 * 4 * (60.0 / 128.0) * self.sr))),
        ):
            self.cli.tool("track_set_mute", {"id": self.chord_tid, "value": chord_mute})
            self.cli.tool("track_set_mute", {"id": self.drum_tid, "value": drum_mute})
            for ext_name, vals in (("all_zero", all_zero), ("all_max", all_max)):
                self._reset_master_entrancer()
                for idx, val in vals.items():
                    self._set_master_param(idx, val)
                y = self._export_master(f"{ext_name}_{src_label}", end_samples=end_n)
                m = _measure_signal(y, sr=self.sr)
                self.assertTrue(m["finite"], f"{ext_name}_{src_label}: NaN/Inf")
                self.assertLess(m["peak"], 0.98, f"{ext_name}_{src_label}: clipped at peak={m['peak']:.4f}")
                self.assertLessEqual(m["dc"], 0.02, f"{ext_name}_{src_label}: DC={m['dc']:.5f}")
                if src_label == "chord":
                    self.assertLess(m["max_d2"], 0.03, f"{ext_name}_chord: click max_d2={m['max_d2']:.5f}")

    def test_04_realtime_live_mcp_knob_sweep_while_recording(self):
        self._reset_master_entrancer()
        self.cli.tool("track_set_mute", {"id": self.chord_tid, "value": True})
        self.cli.tool("track_set_mute", {"id": self.drum_tid, "value": True})

        live_chord = _make_pure_chord(sr=self.sr, dur_s=3.4, amp=0.42)
        live_wav = self.td / "live_chord.wav"
        sf.write(str(live_wav), live_chord, self.sr, subtype="FLOAT")

        tr_live = self.cli.tool("tracks_add", {
            "type": "audio", "count": 1, "name": "LiveDjSrc", "inputChannels": 2, "outputChannels": 2,
        })
        live_tid = tr_live["created"]["routes"][0]["id"]
        self.cli.tool("session_import_audio", {
            "paths": [str(live_wav)], "mode": "to_track", "track_id": live_tid, "position_samples": 0,
        })
        added = self.cli.tool("plugin_add_by_plugin_id", {
            "id": live_tid, "pluginId": self.ent_plugin_id, "position": 0, "enabled": True,
        })
        live_pidx = added["pluginIndex"]

        tr_rec = self.cli.tool("tracks_add", {
            "type": "audio", "count": 1, "name": "LiveDjRec", "inputChannels": 2, "outputChannels": 2,
        })
        rec_tid = tr_rec["created"]["routes"][0]["id"]
        self.cli.tool("track_set_mute", {"id": rec_tid, "value": True})
        self.cli.tool("track_connect_input", {
            "track_id": rec_tid, "channel": 0, "port": "hypnomix:LiveDjSrc/audio_out 1", "exclusive": True,
        })
        self.cli.tool("track_connect_input", {
            "track_id": rec_tid, "channel": 1, "port": "hypnomix:LiveDjSrc/audio_out 2", "exclusive": True,
        })

        self.cli.tool("plugin_set_parameter_by_index_value", {
            "id": live_tid, "pluginIndex": live_pidx, "parameterIndex": 0, "value": 1.0,
        })
        self.cli.tool("plugin_set_parameter_by_index_value", {
            "id": live_tid, "pluginIndex": live_pidx, "parameterIndex": 2, "value": 0.72,
        })

        self.cli.tool("transport_locate_sample", {"sample": 0})
        self.cli.tool("track_set_rec_enable", {"id": rec_tid, "value": True})
        self.cli.tool("transport_set_record_enable", {"enabled": True})
        self.cli.tool("transport_play", {})

        t0 = time.time()
        step = 0
        while time.time() - t0 < 2.4:
            ph = (time.time() - t0) / 2.4
            fpos = math.sin(2.0 * math.pi * 1.5 * ph)
            wash = 0.5 - 0.5 * math.cos(2.0 * math.pi * ph)
            iso_l = 12.0 * math.sin(2.0 * math.pi * ph)
            idx, val = ((1, fpos), (15, wash), (22, iso_l), (7, wash * 0.8), (19, wash * 0.9))[step % 5]
            self.cli.tool("plugin_set_parameter_by_index_value", {
                "id": live_tid, "pluginIndex": live_pidx, "parameterIndex": idx, "value": float(val),
            })
            step += 1
            time.sleep(0.016)

        self.cli.tool("transport_stop", {})
        self.cli.tool("track_set_rec_enable", {"id": rec_tid, "value": False})
        self.cli.tool("transport_set_record_enable", {"enabled": False})
        time.sleep(0.25)

        wavs = sorted((self.td / "sess" / "interchange").rglob("*LiveDjRec*.wav"))
        self.assertGreaterEqual(len(wavs), 2, "Expected stereo recorded WAV files from real-time playback sweep")
        yl, _ = sf.read(str(wavs[-2]), dtype="float64", always_2d=False)
        yr, _ = sf.read(str(wavs[-1]), dtype="float64", always_2d=False)
        ml = min(len(yl), len(yr))
        y_rec = np.stack([yl[:ml], yr[:ml]], axis=1)
        self.assertGreater(len(y_rec), int(1.5 * self.sr))
        m = _measure_signal(y_rec, sr=self.sr, trim_s=0.25)
        self.assertTrue(m["finite"], "NaN/Inf in live-recorded DJ sweep")
        self.assertLess(m["peak"], 0.98, f"Clipping in live-recorded DJ sweep (peak={m['peak']:.4f})")
        self.assertLessEqual(m["dc"], 0.02, f"DC offset in live-recorded DJ sweep (dc={m['dc']:.5f})")
        self.assertLess(
            m["max_d2"],
            0.02,
            f"Click spike in live-recorded 60 Hz MCP sweep (max_d2={m['max_d2']:.5f}, crest={m['crest_d2']:.1f})",
        )

    def test_05_live_filter_wet_dry_43_percent_and_dubstep_wah_drums_delay(self):
        self.cli.tool("track_set_mute", {"id": self.chord_tid, "value": False})
        self.cli.tool("track_set_mute", {"id": self.drum_tid, "value": True})

        # Verify default 'clean_flat' param defaults on Master (0% effects, 0.15 unity stereo width, 1.0 filter wet)
        self.assertAlmostEqual(self.defaults[0], 0.0, places=4)
        self.assertAlmostEqual(self.defaults[1], 0.0, places=4)
        self.assertAlmostEqual(self.defaults[12], 0.15, places=4)
        self.assertAlmostEqual(self.defaults[19], 0.0, places=4)
        self.assertAlmostEqual(self.defaults[20], 0.0, places=4)
        self.assertAlmostEqual(self.defaults[28], 1.0, places=4)

        self._reset_master_entrancer()
        y_flat = self._export_master("clean_flat_default")
        dry_rms = float(np.sqrt(np.mean(y_flat[int(0.2 * self.sr):-int(0.2 * self.sr)] ** 2)))
        self.assertGreater(dry_rms, 0.12)

        # Verify DJ Filter Wet/Dry across 0.0, 0.25, 0.43, 0.50, 0.75, 1.0 at Flat and ±0.5 NEVER cuts off dry
        for fpos in (0.0, -0.5, 0.5):
            for fwet in (0.0, 0.25, 0.43, 0.50, 0.75, 1.0):
                self._reset_master_entrancer()
                self._set_master_param(0, 1.0)
                self._set_master_param(1, fpos)
                self._set_master_param(2, 0.35)
                self._set_master_param(16, 0.0)
                self._set_master_param(28, fwet)
                y = self._export_master(f"fwet_{int(fwet * 100)}_fpos_{fpos}")
                m = _measure_signal(y, sr=self.sr)
                self.assertTrue(m["finite"])
                self.assertLess(m["peak"], 0.98)
                seg_rms = float(np.sqrt(np.mean(y[int(0.2 * self.sr):-int(0.2 * self.sr)] ** 2)))
                min_ratio = 0.96 if abs(fpos) < 1e-6 else max(0.03, 0.82 * (1.0 - fwet))
                self.assertGreater(
                    seg_rms / dry_rms,
                    min_ratio,
                    f"Live engine Filter Wet/Dry dropped out at fwet={fwet}, fpos={fpos} (ratio={seg_rms / dry_rms:.3f})",
                )

        # Verify Delay Drums Only (mode 8) + 2-bar sync (div 6), Dubstep Wobble (0.125), Wah (100.25), Vowel (200.0833)
        for label, cfg in (
            ("delay_drums_2bar", {0: 1.0, 7: 0.75, 8: 8.0, 9: 6.0, 10: 0.55}),
            ("dubstep_wobble_1_8", {0: 0.9, 1: -0.3, 2: 0.65, 3: 0.8, 4: 0.125, 28: 1.0}),
            ("wah_bandpass", {0: 0.85, 1: 0.05, 2: 0.65, 3: 0.75, 4: 100.25, 28: 1.0}),
            ("talking_vowel", {0: 0.88, 1: 0.0, 2: 0.68, 3: 0.8, 4: 200.0833, 28: 1.0}),
        ):
            self._reset_master_entrancer()
            for idx, val in cfg.items():
                self._set_master_param(idx, val)
            y = self._export_master(label)
            m = _measure_signal(y, sr=self.sr)
            self.assertTrue(m["finite"], f"{label}: NaN/Inf")
            self.assertLess(m["peak"], 0.98, f"{label}: clipped at peak={m['peak']:.4f}")
            self.assertLess(m["max_d2"], 0.03, f"{label}: click max_d2={m['max_d2']:.5f}")


if __name__ == "__main__":
    unittest.main()
