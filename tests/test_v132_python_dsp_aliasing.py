"""HypnoMix v1.3.2 Track B — Locked-style Python DSP & Audio Quality Protocol.

Measures and prints exact dB / dBFS / dBTP metrics for every Python saturator,
clipper, waveshaper, crusher, and limiter stage across core, create, and engineer:
  1. Single-tone aliasing at 3001 Hz and 5001 Hz (48 kHz)
  2. DC offset (< -60 dBFS) across nonlinear and asymmetric stages
  3. Zero clicks/pops check (in-process 2nd-difference detector + external clicks.py / measure.py WAV cross-check)
  4. Block-size / chunk invariance (<= -120 dBFS diff)
  5. Non-finite (NaN/Inf), silence, impulse, +12 dBFS overdrive, and denormal immunity
"""
from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf
from scipy.ndimage import uniform_filter1d

from hypnomix.core import dsp
from hypnomix.create import audio as CA
from hypnomix.create import degrade as DG
from hypnomix.create import params as P
from hypnomix.engineer import devices as DV
from hypnomix.engineer import stages as ST
from hypnomix.session import dubstep_fx as DF

RATE = 48000
SAME_DB = -120.0


def _db(val: float) -> float:
    return 20.0 * math.log10(max(abs(float(val)), 1e-20))


def _tone(hz: float, amp: float = 0.5, seconds: float = 2.0, sr: int = RATE) -> np.ndarray:
    t = np.arange(int(sr * seconds), dtype=np.float64) / float(sr)
    s = amp * np.sin(2.0 * np.pi * hz * t)
    return np.stack([s, s], axis=1)


def _enveloped_programme(seconds: float = 2.5, sr: int = RATE) -> np.ndarray:
    """Smoothly faded multi-tone musical test signal with zero boundary clicks."""
    n = int(sr * seconds)
    t = np.arange(n, dtype=np.float64) / float(sr)
    s = (
        0.24 * np.sin(2.0 * np.pi * 65.0 * t)
        + 0.18 * np.sin(2.0 * np.pi * 220.0 * t)
        + 0.14 * np.sin(2.0 * np.pi * 880.0 * t)
        + 0.10 * np.sin(2.0 * np.pi * 3100.0 * t)
    )
    fade = int(0.025 * sr)
    ramp_in = 0.5 - 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fade))
    ramp_out = 0.5 + 0.5 * np.cos(np.pi * np.linspace(0.0, 1.0, fade))
    s[:fade] *= ramp_in
    s[-fade:] *= ramp_out
    return np.stack([s, np.roll(s, 7) * 0.96], axis=1)


def _alias_db(y: np.ndarray, hz: float, sr: int = RATE) -> float:
    """Loudest non-harmonic spur in 40 Hz..18 kHz relative to the fundamental, last 1.0 s."""
    arr = np.asarray(y, dtype=np.float64)
    if arr.ndim == 2:
        arr = arr[:, 0]
    arr = arr[-sr:]
    window = np.blackman(len(arr))
    spec = np.abs(np.fft.rfft(arr * window))
    per_hz = len(arr) / float(sr)
    centre = int(round(hz * per_hz))
    fundamental = float(spec[max(0, centre - 3):centre + 4].max())
    other = np.ones(len(spec), dtype=bool)
    other[:int(40 * per_hz)] = False
    other[int(18000 * per_hz):] = False
    for k in range(1, int(sr / 2 / hz) + 1):
        at = int(round(k * hz * per_hz))
        other[max(0, at - 12):at + 13] = False
    return _db(float(spec[other].max()) / max(fundamental, 1e-20))


def _dc_dbfs(y: np.ndarray, sr: int = RATE) -> float:
    arr = np.asarray(y, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    tail = arr[-sr:] if len(arr) >= sr else arr
    return _db(float(np.max(np.abs(np.mean(tail, axis=0)))))


def _detect_clicks(y: np.ndarray, sr: int = RATE) -> list[tuple[int, float]]:
    """Same 2nd-difference click detector as ears/clicks.py."""
    mono = np.asarray(y, dtype=np.float64)
    if mono.ndim == 2:
        mono = mono.mean(axis=1)
    d2 = np.abs(np.diff(mono, 2))
    loc = np.sqrt(uniform_filter1d(d2 ** 2, max(1, int(0.01 * sr)))) + 1e-6
    score = d2 / loc
    hits = np.flatnonzero((score > 12.0) & (d2 > 0.01))
    ev: list[list[float]] = []
    for h in hits:
        if not ev or h - ev[-1][0] > sr * 0.005:
            ev.append([int(h), float(d2[h])])
        elif d2[h] > ev[-1][1]:
            ev[-1][1] = float(d2[h])
    return [(int(e[0]), float(e[1])) for e in ev]


class PythonDspAliasingAndQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hx-v132-pydsp-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = {
            "HYPNOMIX_HOME": str(self.tmp / "hx"),
            "HYPNOMIX_APP_HOME": str(self.tmp / "app"),
            "HYPNOMIX_USER_HOME": str(self.tmp / "u"),
            "HYPNOMIX_DAW_UPLOADS": str(self.tmp / "up"),
            "HYPNOMIX_SOUNDS_OTHER": "",
            "HYPNOMIX_PLUGIN_FOLDERS": "",
            "HYPNOMIX_DISKCARE": "off",
        }
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    # ------------------------------------------------------------ 1. Aliasing @ 3001 Hz & 5001 Hz
    def test_01_single_tone_aliasing_all_python_saturators_and_limiters(self):
        x3 = _tone(3001.0, amp=0.5)
        x5 = _tone(5001.0, amp=0.5)

        # (name, fn, limit_3001_db, limit_5001_db) — locked thresholds with ~3-5 dB margin
        cases = [
            ("dsp.saturate(3dB, mix=1.0)", lambda x: dsp.saturate(x, drive_db=3.0, mix=1.0), -110.0, -100.0),
            ("dsp.saturate(6dB, mix=1.0)", lambda x: dsp.saturate(x, drive_db=6.0, mix=1.0), -110.0, -100.0),
            ("dsp.saturate(12dB, mix=1.0)", lambda x: dsp.saturate(x, drive_db=12.0, mix=1.0), -110.0, -100.0),
            ("dsp.saturate(4dB, mix=0.35)", lambda x: dsp.saturate(x, drive_db=4.0, mix=0.35), -110.0, -100.0),
            ("dsp.limit(-1dBTP, +6dB in)", lambda x: dsp.limit(x * dsp.undb(12.0), RATE, ceiling_dbtp=-1.0)[0], -72.0, -70.0),
            ("degrade.saturate(0.3, os=True)", lambda x: DG.saturate(x, 0.3, oversample=True), -110.0, -100.0),
            ("degrade.saturate(0.85, os=True)", lambda x: DG.saturate(x, 0.85, oversample=True), -110.0, -95.0),
            ("degrade.saturate(1.0, os=True)", lambda x: DG.saturate(x, 1.0, oversample=True), -105.0, -74.0),
            (
                "degrade.crush(smooth=True, 24b, 16k)",
                lambda x: DG.crush(x, RATE, 24.0, 16000.0, True, 0.0, np.random.default_rng(1)),
                -115.0,
                -78.0,
            ),
            (
                "degrade.crush(smooth=True, 12b, 16k)",
                lambda x: DG.crush(x, RATE, 12.0, 16000.0, True, 0.0, np.random.default_rng(1)),
                -90.0,
                -78.0,
            ),
            ("stages.clipper(punch, -6dB)", lambda x: ST.clipper(x * 2.0, RATE, -6.0, mode="punch")[0], -82.0, -62.0),
            ("stages.clipper(loud, -6dB)", lambda x: ST.clipper(x * 2.0, RATE, -6.0, mode="loud")[0], -95.0, -76.0),
        ]

        rows = []
        for name, fn, lim3, lim5 in cases:
            t0 = time.perf_counter()
            y3 = fn(x3)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            y5 = fn(x5)
            a3 = _alias_db(y3, 3001.0)
            a5 = _alias_db(y5, 5001.0)
            dc3 = _dc_dbfs(y3)
            rows.append((name, a3, a5, dc3, dt_ms))
            with self.subTest(stage=name):
                self.assertTrue(np.isfinite(y3).all() and np.isfinite(y5).all(), f"{name} produced non-finite output")
                self.assertLessEqual(a3, lim3, f"{name}: 3001 Hz alias {a3:.2f} dB > {lim3:.1f} dB")
                self.assertLessEqual(a5, lim5, f"{name}: 5001 Hz alias {a5:.2f} dB > {lim5:.1f} dB")
                self.assertLessEqual(dc3, -60.0, f"{name}: DC {dc3:.2f} dBFS > -60 dBFS")

        # Audit offline simulation models (devices.simulate_hx_saturator & audio.soft_limit) and print metrics
        sim_models = [
            ("devices.sim_hx_sat(soft_sine, +12dB)", lambda x: DV.simulate_hx_saturator(x, {"on": True, "params": {"Curve": 0, "Drive": 12.0, "Output": 0.0, "Mix": 100.0}})[0]),
            ("devices.sim_hx_sat(analog, +12dB)", lambda x: DV.simulate_hx_saturator(x, {"on": True, "params": {"Curve": 1, "Drive": 12.0, "Output": 0.0, "Mix": 100.0}})[0]),
            ("devices.sim_hx_sat(hard, +12dB)", lambda x: DV.simulate_hx_saturator(x, {"on": True, "params": {"Curve": 2, "Drive": 12.0, "Output": 0.0, "Mix": 100.0}})[0]),
            ("audio.soft_limit(0.8, 1.0, +6dB)", lambda x: CA.soft_limit(x * 4.0, thresh=0.8, ceiling=1.0)),
        ]
        print("\n[V132 PYTHON DSP ALIASING TABLE @ 48 kHz]")
        for name, a3, a5, dc3, dt_ms in rows:
            print(f"  {name:38s} | 3001Hz={a3:7.2f} dB | 5001Hz={a5:7.2f} dB | DC={dc3:7.2f} dBFS | {dt_ms:5.1f} ms")
        for name, fn in sim_models:
            y3, y5 = fn(x3), fn(x5)
            a3, a5, dc3 = _alias_db(y3, 3001.0), _alias_db(y5, 5001.0), _dc_dbfs(y3)
            print(f"  [audit] {name:30s} | 3001Hz={a3:7.2f} dB | 5001Hz={a5:7.2f} dB | DC={dc3:7.2f} dBFS")
            self.assertTrue(np.isfinite(y3).all() and np.isfinite(y5).all())
            self.assertLessEqual(dc3, -60.0, f"{name}: DC {dc3:.2f} dBFS > -60 dBFS")

    # ------------------------------------------------------------ 2. DC Offset on Nonlinear & Asymmetric Stages
    def test_02_dc_offset_below_minus_60_dbfs(self):
        x = _tone(220.0, amp=0.5, seconds=2.0)
        stages_map = {
            "dsp.saturate(12dB)": dsp.saturate(x, drive_db=12.0, mix=1.0),
            "dsp.limit(-1dBTP)": dsp.limit(x * 3.0, RATE, ceiling_dbtp=-1.0)[0],
            "degrade.saturate(0.95)": DG.saturate(x, 0.95, oversample=True),
            "degrade.crush(smooth=True)": DG.crush(x, RATE, 12.0, 16000.0, True, 0.0, np.random.default_rng(7)),
            "stages.clipper(punch)": ST.clipper(x * 2.5, RATE, -6.0, mode="punch")[0],
            "stages.clipper(loud)": ST.clipper(x * 2.5, RATE, -6.0, mode="loud")[0],
            "dubstep_fx(tube_asymmetric)": DF.process_dubstep(
                x,
                sr=RATE,
                params={
                    "grit": 0.95, "grit_mode": "tube", "apply_to": "full",
                    "wobble": 0.0, "formant": 0.0, "comb": 0.0, "disperser": 0.0,
                    "ott": 0.0, "pump": 0.0, "chop": 0.0, "dub_delay": 0.0,
                    "cavern": 0.0, "width": 0.0, "sub_weight": 0.0, "mix": 1.0,
                    "auto_pump": False,
                },
            ),
        }
        metrics = {k: round(_dc_dbfs(v), 2) for k, v in stages_map.items()}
        print("\n[V132 DC OFFSET dBFS]", metrics)
        for name, dc_val in metrics.items():
            self.assertLess(dc_val, -60.0, f"{name} DC offset {dc_val:.2f} dBFS >= -60 dBFS")

    # ------------------------------------------------------------ 3. Zero Clicks + WAV Cross-Check
    def test_03_zero_clicks_and_external_wav_qa_crosscheck(self):
        prog = _enveloped_programme(seconds=3.5, sr=RATE)
        degrade_clean_v = P.resolve(
            {"dropouts": False, "crackle": False, "hiss": False, "hum": False},
            DG.PARAMS,
            DG.PRESETS,
            "blown-tape",
        )
        deg_out, _ = DG.process(prog.astype(np.float32), RATE, degrade_clean_v, seed=1, take=1)
        renders = {
            "dsp_saturate_12db.wav": dsp.saturate(prog, drive_db=12.0, mix=1.0) * 0.7,
            "dsp_limit_m1dbtp.wav": dsp.limit(prog * 3.5, RATE, ceiling_dbtp=-1.0)[0],
            "degrade_saturate_085.wav": DG.saturate(prog, 0.85, oversample=True),
            "degrade_blown_tape_nobeds.wav": deg_out.astype(np.float64),
            "stages_clipper_punch.wav": ST.clipper(prog * 2.0, RATE, -6.0, mode="punch")[0],
            "stages_clipper_loud.wav": ST.clipper(prog * 2.0, RATE, -6.0, mode="loud")[0],
        }

        wav_paths: list[Path] = []
        click_counts: dict[str, int] = {}
        tp_map: dict[str, float] = {}
        for fname, arr in renders.items():
            p = self.tmp / fname
            dsp.save(p, arr, RATE, bits=24)
            wav_paths.append(p)
            y_read, sr_read = sf.read(str(p), always_2d=True, dtype="float64")
            self.assertEqual(sr_read, RATE)
            clicks = _detect_clicks(y_read, RATE)
            click_counts[fname] = len(clicks)
            tp_map[fname] = round(dsp.true_peak(y_read, RATE), 2)

        print("\n[V132 CLICK COUNTS]", click_counts, "TP_dBTP=", tp_map)
        for fname, cnt in click_counts.items():
            self.assertEqual(cnt, 0, f"{fname} had {cnt} clicks")
        self.assertLessEqual(tp_map["dsp_limit_m1dbtp.wav"], -1.0)
        self.assertLessEqual(tp_map["degrade_blown_tape_nobeds.wav"], -1.0)

        # Cross-check rendered WAVs with external ears/clicks.py and ears/measure.py when available
        sibling_root = Path(__file__).resolve().parents[2] / "ai-producer"
        ai_root = sibling_root if sibling_root.is_dir() else (Path.home() / "ai-producer")
        ext_py = ai_root / ".venv" / "bin" / "python"
        clicks_py = ai_root / "ears" / "clicks.py"
        measure_py = ai_root / "ears" / "measure.py"
        if ext_py.is_file() and clicks_py.is_file():
            r_clk = subprocess.run(
                [str(ext_py), str(clicks_py), *[str(p) for p in wav_paths]],
                capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(r_clk.returncode, 0, r_clk.stderr)
            print("\n[V132 ears/clicks.py]\n" + r_clk.stdout.strip())
            for fname in renders:
                m = re.search(rf"{re.escape(fname)}:\s+(\d+)\s+clicks", r_clk.stdout)
                self.assertIsNotNone(m, f"missing clicks.py output for {fname}")
                self.assertEqual(int(m.group(1)), 0, f"ears/clicks.py reported clicks in {fname}: {r_clk.stdout}")
        if ext_py.is_file() and measure_py.is_file():
            meas_out = self.tmp / "measure"
            r_meas = subprocess.run(
                [str(ext_py), str(measure_py), str(self.tmp / "dsp_limit_m1dbtp.wav"),
                 str(self.tmp / "degrade_blown_tape_nobeds.wav"), "--out", str(meas_out)],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
            )
            self.assertEqual(r_meas.returncode, 0, r_meas.stderr)
            print("\n[V132 ears/measure.py]\n" + r_meas.stdout.strip())
            for stem in ("dsp_limit_m1dbtp", "degrade_blown_tape_nobeds"):
                self.assertTrue(
                    (meas_out / f"{stem}.json").is_file(),
                    f"measure.py did not write {stem}.json; stderr={r_meas.stderr}",
                )

    # ------------------------------------------------------------ 4. Block-Size / Chunk Invariance
    def test_04_block_and_chunk_invariance(self):
        prog = _enveloped_programme(seconds=1.5, sr=RATE)

        # 4a. dsp.saturate across prime/odd chunk sizes
        ref_sat = dsp.saturate(prog, drive_db=9.0, mix=1.0, block=1 << 18)
        diffs = {}
        for blk in (1009, 4099, 16381):
            alt = dsp.saturate(prog, drive_db=9.0, mix=1.0, block=blk)
            diffs[f"dsp.saturate(blk={blk})"] = round(_db(float(np.max(np.abs(ref_sat - alt)))), 2)

        # 4b. degrade.saturate across prime/odd chunk sizes (4x and 8x paths)
        for drv in (0.3, 0.85):
            ref_dg = DG.saturate(prog, drv, oversample=True, block=1 << 20)
            for blk in (4099, 16381):
                alt = DG.saturate(prog, drv, oversample=True, block=blk)
                diffs[f"degrade.saturate(drv={drv},blk={blk})"] = round(_db(float(np.max(np.abs(ref_dg - alt)))), 2)

        # 4c. stages._os_map / stages.clipper across chunk boundaries
        t_lin = float(dsp.undb(-6.0))
        k_lin = t_lin * float(dsp.undb(-3.0))

        def _clip_curve(u):
            a = np.abs(u)
            soft = k_lin + (t_lin - k_lin) * np.tanh((a - k_lin) / (t_lin - k_lin))
            return np.where(a > k_lin, np.sign(u) * soft, u)

        hot = prog * 2.5
        ref_os = ST._os_map(hot, _clip_curve, factor=4, chunk_s=10.0, sr=RATE)
        alt_os = ST._os_map(hot, _clip_curve, factor=4, chunk_s=0.37, sr=RATE)
        diffs["stages._os_map(chunk_s=0.37)"] = round(_db(float(np.max(np.abs(ref_os - alt_os)))), 2)

        # 4d. dsp.limit long-buffer (>20s) chunked true-peak boundary continuity & ceiling
        long_sig = np.tile(prog, (9, 1)) * 2.5  # 22.5s crosses 20.0s chunk boundary cleanly
        lim_long, gr_long = dsp.limit(long_sig, RATE, ceiling_dbtp=-1.0)
        tp_long = dsp.true_peak(lim_long, RATE)
        seam = int(20.0 * RATE)
        seam_clicks = _detect_clicks(lim_long[seam - 4800:seam + 4800], RATE)
        self.assertTrue(np.isfinite(lim_long).all() and np.isfinite(gr_long).all())
        self.assertLessEqual(tp_long, -1.0, f"long chunked dsp.limit TP {tp_long:.2f} > -1.0 dBTP")
        self.assertEqual(len(seam_clicks), 0, f"dsp.limit chunk seam had {len(seam_clicks)} clicks")

        print(f"\n[V132 BLOCK/CHUNK INVARIANCE dBFS] {diffs}; limit_22.5s_TP={tp_long:.2f} dBTP, seam_clicks={len(seam_clicks)}")
        for name, dval in diffs.items():
            self.assertLessEqual(dval, SAME_DB, f"{name} chunk diff {dval:.2f} dB > {SAME_DB} dB")

    # ------------------------------------------------------------ 5. Non-finite, Impulse, Silence, Overdrive, Denormals
    def test_05_nonfinite_silence_impulse_overdrive_and_denormals(self):
        n = RATE
        silence = np.zeros((n, 2), dtype=np.float64)
        impulse = np.zeros((n, 2), dtype=np.float64)
        impulse[1000, :] = 1.0
        overdrive = _tone(1000.0, amp=4.0, seconds=1.0)  # +12 dBFS overdrive
        denorm64 = np.full((n, 2), np.finfo(np.float64).tiny * 0.25, dtype=np.float64)
        denorm32 = np.full((n, 2), np.finfo(np.float32).tiny * 0.25, dtype=np.float64)
        poisoned = _tone(440.0, amp=0.3, seconds=1.0)
        poisoned[500, 0] = np.nan
        poisoned[501, 1] = np.inf
        poisoned[502, 0] = -np.inf

        procs = {
            "dsp.saturate": lambda a: dsp.saturate(a, drive_db=12.0, mix=1.0),
            "dsp.limit": lambda a: dsp.limit(a, RATE, ceiling_dbtp=-1.0)[0],
            "dsp.compress": lambda a: dsp.compress(a, RATE)[0],
            "dsp.deess": lambda a: dsp.deess(a, RATE)[0],
            "degrade.saturate": lambda a: DG.saturate(a, 0.85, oversample=True),
            "degrade.crush(smooth)": lambda a: DG.crush(a, RATE, 12.0, 16000.0, True, 0.0, np.random.default_rng(1)),
            "degrade.pump": lambda a: DG.pump(a, RATE, 6.0, 5.0, 150.0)[0],
            "degrade.process": lambda a: DG.process(
                a.astype(np.float32),
                RATE,
                P.resolve({"hiss": False, "hum": False, "crackle": False}, DG.PARAMS, DG.PRESETS, "blown-tape"),
                1,
                1,
            )[0],
        }

        summary = {}
        for name, fn in procs.items():
            for tag, sig in (
                ("silence", silence),
                ("impulse", impulse),
                ("overdrive_+12dBFS", overdrive),
                ("denorm64", denorm64),
                ("denorm32", denorm32),
                ("nan_inf", poisoned),
            ):
                t0 = time.perf_counter()
                out = fn(sig)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                nonfin = int(np.sum(~np.isfinite(out)))
                self.assertEqual(nonfin, 0, f"{name} ({tag}) leaked {nonfin} non-finite samples")
                if tag == "silence":
                    if name == "degrade.crush(smooth)":
                        # 12-bit smooth crush adds ±1 LSB TPDF dither (1 / 2048 = 0.00048828125)
                        self.assertLessEqual(float(np.max(np.abs(out))), (1.0 / 2048.0) + 1e-9, f"{name} silence dither out of range")
                    else:
                        self.assertLessEqual(float(np.max(np.abs(out))), 1e-12, f"{name} silence not silent")
                if tag == "overdrive_+12dBFS" and name in ("dsp.limit", "degrade.process"):
                    tp = dsp.true_peak(np.asarray(out, dtype=np.float64), RATE)
                    self.assertLessEqual(tp, -1.0, f"{name} +12 dBFS overdrive TP {tp:.2f} > -1.0 dBTP")
                if tag == "denorm64":
                    summary[name] = round(dt_ms, 2)

        print("\n[V132 STRESS/DENORMAL IMMUNITY denorm64_ms]", summary)


if __name__ == "__main__":
    unittest.main()
