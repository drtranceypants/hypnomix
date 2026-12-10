"""Swarm 133 Wave 2 Fix Worker G: Python DSP & Audio Generator Quality TDD tests.

Pure stdlib unittest suite measuring BEFORE (RED) -> AFTER (GREEN) metrics for:
  1. NaN/Inf poisoning guards across all 7 Python DSP processors
  2. dubstep_fx.py (tube grit DC blocker, SR/block-invariant wobble, 200 Hz mud-dip, SR-scaled allpass)
  3. groove_drummer.py (<= -1.0 dBTP true-peak ceiling & click-free sample-0 start across all 5 kits + fallbacks)
  4. daw_render.py (4x true-peak oversampled limiter with sr param, SR-scaled reverb damp_a, FDN DC blocker,
     fractional tap/chorus interpolation, clean 15 ms pad stem end fade-out across all 4 genres)
  5. degrade.py (clean 5 ms half-cosine end fade-out for thin-radio / blown-tape et al.)
  6. daw_sounds.py (periodic loop wrap smoothing for break/drone loops at 44.1k & 48k)
  7. dsp.py (threshold_for_gr block=32 alignment with compress default)
"""
from __future__ import annotations

import inspect
import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf
from scipy import signal

from hypnomix.app import daw_remix as DREM
from hypnomix.app import daw_render as DREN
from hypnomix.app import daw_sounds as DS
from hypnomix.core import dsp
from hypnomix.create import degrade as DG
from hypnomix.create import params as P
from hypnomix.engineer import stages as ST
from hypnomix.session import dubstep_fx as DF
from hypnomix.session import groove_drummer as GD


def _dbfs(x: float) -> float:
    return 20.0 * math.log10(max(abs(float(x)), 1e-12))


def _band_rms_db(x: np.ndarray, sr: int, lo: float, hi: float) -> float:
    sos = signal.butter(4, [lo / (0.5 * sr), hi / (0.5 * sr)], btype="bandpass", output="sos")
    y = signal.sosfilt(sos, np.asarray(x, dtype=np.float64), axis=0)
    return 10.0 * math.log10(float(np.mean(y ** 2)) + 1e-20)


class PythonDspAudioQualityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hypnomix-swarm133-fixg-")).resolve()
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

    # ------------------------------------------------------------------ 1. NaN/Inf guards
    def test_01_nan_inf_poisoning_guard_all_7_processors(self):
        sr = 48000
        n = sr
        t = np.arange(n, dtype=np.float64) / sr
        sig = np.stack([0.3 * np.sin(2.0 * np.pi * 440.0 * t)] * 2, axis=1)
        i0 = int(0.1 * sr)
        bad = sig.copy()
        bad[i0, 0] = np.nan
        bad[i0 + 1, 1] = np.inf
        bad[i0 + 2, 0] = -np.inf

        out_c, g_c = dsp.compress(bad, sr)
        out_c_sc, g_c_sc = dsp.compress(sig, sr, sidechain=bad)
        out_d, g_d = dsp.deess(bad, sr)
        out_dub = DF.process_dubstep(bad, sr=sr)
        out_dub_dry = DF.process_dubstep(bad, sr=sr, preset="clean_flat")
        out_deq, _ = ST.dyneq(bad, sr, [dict(freq=1000.0, thresh=-20.0, ratio=4.0, q=2.0, range=6.0)])
        out_sat = DG.saturate(bad, 0.5)
        out_rev = DREN._shimmer_plate_reverb(bad, sr, np.full(n, 0.5, dtype=np.float64))
        out_lim = DREN._soft_ceiling_limiter(bad, ceiling_dbfs=-1.0)

        counts = {
            "dsp.compress": int(np.sum(~np.isfinite(out_c))) + int(np.sum(~np.isfinite(g_c))),
            "dsp.compress(sidechain)": int(np.sum(~np.isfinite(out_c_sc))) + int(np.sum(~np.isfinite(g_c_sc))),
            "dsp.deess": int(np.sum(~np.isfinite(out_d))) + int(np.sum(~np.isfinite(g_d))),
            "dubstep_fx.process_dubstep": int(np.sum(~np.isfinite(out_dub))),
            "dubstep_fx.process_dubstep(clean_flat)": int(np.sum(~np.isfinite(out_dub_dry))),
            "stages.dyneq": int(np.sum(~np.isfinite(out_deq))),
            "degrade.saturate": int(np.sum(~np.isfinite(out_sat))),
            "daw_render._shimmer_plate_reverb": int(np.sum(~np.isfinite(out_rev))),
            "daw_render._soft_ceiling_limiter": int(np.sum(~np.isfinite(out_lim))),
        }
        print("\n[METRIC 1] NaN/Inf non-finite counts:", counts)
        for name, cnt in counts.items():
            self.assertEqual(cnt, 0, f"{name} leaked {cnt} non-finite samples")

    # ------------------------------------------------------------------ 2. dubstep_fx.py
    def test_02_dubstep_fx_tube_grit_dc_blocker(self):
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        sig = np.stack([0.5 * np.sin(2.0 * np.pi * 220.0 * t)] * 2, axis=1)
        out = DF.process_dubstep(
            sig,
            sr=sr,
            params={
                "grit": 0.9,
                "grit_mode": "tube",
                "apply_to": "full",
                "wobble": 0.0,
                "formant": 0.0,
                "comb": 0.0,
                "disperser": 0.0,
                "ott": 0.0,
                "pump": 0.0,
                "chop": 0.0,
                "dub_delay": 0.0,
                "cavern": 0.0,
                "width": 0.0,
                "sub_weight": 0.0,
                "mix": 1.0,
                "auto_pump": False,
            },
        )
        dc_full_db = _dbfs(float(np.max(np.abs(np.mean(out, axis=0)))))
        dc_steady_db = _dbfs(float(np.max(np.abs(np.mean(out[int(0.15 * sr):], axis=0)))))
        print(f"\n[METRIC 2a] dubstep tube grit DC: full={dc_full_db:.2f} dBFS, steady(>0.15s)={dc_steady_db:.2f} dBFS")
        self.assertLessEqual(dc_full_db, -70.0, f"tube grit full DC {dc_full_db:.2f} dBFS > -70 dBFS")
        self.assertLessEqual(dc_steady_db, -80.0, f"tube grit steady DC {dc_steady_db:.2f} dBFS > -80 dBFS")

    def test_03_dubstep_fx_wobble_block_and_sr_invariant(self):
        base_params = {
            "wobble": 0.95,
            "wobble_div": "1/16",
            "wobble_res": 0.7,
            "wobble_shape": "saw_down",
            "apply_to": "full",
            "formant": 0.0,
            "grit": 0.0,
            "comb": 0.0,
            "disperser": 0.0,
            "ott": 0.0,
            "pump": 0.0,
            "chop": 0.0,
            "dub_delay": 0.0,
            "cavern": 0.0,
            "width": 0.0,
            "sub_weight": 0.0,
            "mix": 1.0,
            "bpm": 140.0,
            "auto_pump": False,
        }
        # Compare 48 kHz vs 96 kHz (at 96k, fixed 0.35/block doubles slew speed -> large divergence!)
        dur = 1.0
        t48 = np.arange(int(dur * 48000), dtype=np.float64) / 48000.0
        t96 = np.arange(int(dur * 96000), dtype=np.float64) / 96000.0
        # Rich harmonic stack strictly below 6 kHz so 48k and 96k inputs are identical
        x48 = sum(np.sin(2.0 * np.pi * (180.0 * k) * t48) / k for k in range(1, 20)) * 0.25
        x96 = sum(np.sin(2.0 * np.pi * (180.0 * k) * t96) / k for k in range(1, 20)) * 0.25
        y48 = DF.process_dubstep(np.stack([x48, x48], axis=1), sr=48000, params=base_params)
        y96 = DF.process_dubstep(np.stack([x96, x96], axis=1), sr=96000, params=base_params)
        y96_ds = signal.resample_poly(y96.astype(np.float64), 1, 2, axis=0)[: len(y48)]
        diff_sr_db = 20.0 * math.log10(
            float(np.sqrt(np.mean((y48[4800:] - y96_ds[4800:]) ** 2)))
            / max(1e-9, float(np.sqrt(np.mean(y48[4800:] ** 2))))
            + 1e-12
        )
        rms_diff_sr = abs(dsp.rms_db(y48[4800:]) - dsp.rms_db(y96_ds[4800:]))

        # Also compare block=64 vs prime block=17 and block=127 via params["block"]
        y_b64 = DF.process_dubstep(np.stack([x48, x48], axis=1), sr=48000, params={**base_params, "block": 64})
        y_b17 = DF.process_dubstep(np.stack([x48, x48], axis=1), sr=48000, params={**base_params, "block": 17})
        y_b127 = DF.process_dubstep(np.stack([x48, x48], axis=1), sr=48000, params={**base_params, "block": 127})
        rms_b17_diff = abs(dsp.rms_db(y_b64[4800:]) - dsp.rms_db(y_b17[4800:]))
        rms_b127_diff = abs(dsp.rms_db(y_b64[4800:]) - dsp.rms_db(y_b127[4800:]))

        # Verify wobble smoothing formula exists in source (no fixed 0.35 step)
        src = Path(DF.__file__).read_text(encoding="utf-8")
        self.assertNotIn("lfo_smooth += 0.35 * (raw_lfo - lfo_smooth)", src)

        print(
            f"\n[METRIC 2b] dubstep wobble invariance: 48k vs 96k rms_diff={rms_diff_sr:.3f} dB "
            f"(rel_err={diff_sr_db:.2f} dB), b64 vs b17={rms_b17_diff:.3f} dB, b64 vs b127={rms_b127_diff:.3f} dB"
        )
        self.assertLess(rms_diff_sr, 0.35, f"48k vs 96k wobble RMS diverged by {rms_diff_sr:.3f} dB")
        self.assertLess(rms_b17_diff, 0.35, f"block=64 vs block=17 RMS diverged by {rms_b17_diff:.3f} dB")
        self.assertLess(rms_b127_diff, 0.35, f"block=64 vs block=127 RMS diverged by {rms_b127_diff:.3f} dB")

    def test_04_dubstep_fx_200hz_mud_dip_active(self):
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        # Pure 200 Hz sine above sub_split_hz=70 Hz so it flows cleanly through OTT
        sig = np.stack([0.22 * np.sin(2.0 * np.pi * 200.0 * t)] * 2, axis=1)
        out = DF.process_dubstep(
            sig,
            sr=sr,
            params={
                "ott": 1.0,
                "sub_split_hz": 70.0,
                "apply_to": "full",
                "wobble": 0.0,
                "formant": 0.0,
                "grit": 0.0,
                "comb": 0.0,
                "disperser": 0.0,
                "pump": 0.0,
                "chop": 0.0,
                "dub_delay": 0.0,
                "cavern": 0.0,
                "width": 0.0,
                "sub_weight": 0.0,
                "mix": 1.0,
                "auto_pump": False,
            },
        )
        # Recompute exact 3-band OTT recombination WITHOUT the 200 Hz mud dip for apples-to-apples delta
        sos_sub = signal.butter(4, 70.0 / (0.5 * sr), btype="low", output="sos")
        sub_st = signal.sosfilt(sos_sub, sig, axis=0)
        hi = sig - sub_st
        sos_lo = signal.butter(2, 200.0 / (0.5 * sr), btype="low", output="sos")
        sos_hi = signal.butter(2, 2600.0 / (0.5 * sr), btype="high", output="sos")
        b_lo = signal.sosfilt(sos_lo, hi, axis=0)
        b_hi = signal.sosfilt(sos_hi, hi, axis=0)
        b_mid = hi - b_lo - b_hi

        def _ott_ref(band, target, up_r, dn_r, trim):
            env = np.mean(np.abs(band), axis=1)
            win = max(8, int(sr * 0.035))
            env_s = np.maximum(0.0008, np.convolve(env, np.ones(win) / win, mode="same"))
            ratio = target / env_s
            g = np.clip(np.where(ratio > 1.0, ratio ** up_r, ratio ** dn_r), 0.28, 3.0) * trim
            return band * g[:, None]

        sub_mono = 0.5 * (sub_st[:, 0] + sub_st[:, 1])
        ref_no_dip = (
            _ott_ref(b_lo, 0.24, 0.36, 0.58, 0.96)
            + _ott_ref(b_mid, 0.20, 0.42, 0.64, 0.96)
            + _ott_ref(b_hi, 0.16, 0.40, 0.54, 1.12)
            + sub_mono[:, None]
        )
        # Steady-state middle second
        sl = slice(sr // 2, sr + sr // 2)
        dip_db = dsp.rms_db(out[sl]) - dsp.rms_db(ref_no_dip[sl])
        print(f"\n[METRIC 2c] dubstep 200 Hz mud-dip delta vs un-dipped OTT: {dip_db:+.2f} dB")
        self.assertLessEqual(dip_db, -1.8, f"200 Hz mud-dip had no effect ({dip_db:+.2f} dB)")

    def test_05_dubstep_fx_allpass_disperser_sr_scaled(self):
        # Measure phase response of 4-stage disperser at 1500 Hz for sr=48000 vs sr=96000
        phases = {}
        for sr in (48000, 96000):
            t = np.arange(sr, dtype=np.float64) / sr
            f0 = 1500.0
            sig = np.stack([0.25 * np.sin(2.0 * np.pi * f0 * t)] * 2, axis=1)
            out = DF.process_dubstep(
                sig,
                sr=sr,
                params={
                    "disperser": 0.8,
                    "sub_split_hz": 70.0,
                    "apply_to": "full",
                    "wobble": 0.0,
                    "formant": 0.0,
                    "grit": 0.0,
                    "comb": 0.0,
                    "ott": 0.0,
                    "pump": 0.0,
                    "chop": 0.0,
                    "dub_delay": 0.0,
                    "cavern": 0.0,
                    "width": 0.0,
                    "sub_weight": 0.0,
                    "mix": 1.0,
                    "auto_pump": False,
                },
            )
            # Extract phase shift relative to input via quadrature correlation on steady-state second half
            sl = slice(sr // 2, sr)
            c = np.cos(2.0 * np.pi * f0 * t[sl])
            s = np.sin(2.0 * np.pi * f0 * t[sl])
            y = out[sl, 0].astype(np.float64)
            # sin(wt + phi) = sin(wt)cos(phi) + cos(wt)sin(phi)
            re = float(np.mean(y * s)) * 2.0
            im = float(np.mean(y * c)) * 2.0
            phases[sr] = math.atan2(im, re)
        # Wrapped angular difference in [-pi, pi]
        err = abs((phases[96000] - phases[48000] + math.pi) % (2.0 * math.pi) - math.pi)
        print(
            f"\n[METRIC 2d] dubstep disperser phase @ 1500 Hz: 48k={phases[48000]:+.4f} rad, "
            f"96k={phases[96000]:+.4f} rad, err={err:.4f} rad"
        )
        self.assertLess(err, 0.15, f"disperser 48k vs 96k phase mismatch {err:.4f} rad")

    # ------------------------------------------------------------------ 3. groove_drummer.py
    def test_06_groove_drummer_kits_true_peak_safe_and_clickless_start(self):
        worst_tp = (-999.0, "")
        over_m1 = 0
        over_0 = 0
        worst_e0 = (0.0, "")
        e0_clicks = 0
        total_wavs = 0

        for kid in GD.KIT_PRESET_ORDER:
            GD.build_kit_preset_sfz(kid, self.tmp / "kits" / kid)
            for wf in sorted((self.tmp / "kits" / kid / "samples").glob("*.wav")):
                y, wsr = sf.read(str(wf), always_2d=True, dtype="float64")
                tp = dsp.true_peak(y, wsr)
                e0 = float(np.max(np.abs(y[0])))
                total_wavs += 1
                if tp > worst_tp[0]:
                    worst_tp = (tp, f"{kid}/{wf.name}")
                if tp > -1.0:
                    over_m1 += 1
                if tp > 0.0:
                    over_0 += 1
                if e0 > worst_e0[0]:
                    worst_e0 = (e0, f"{kid}/{wf.name}")
                if e0 > 1e-4:
                    e0_clicks += 1

        # Also verify fallback synth WAVs in extract_kit_from_audio_seed
        tiny_seed = np.zeros((GD.KIT_SR, 2), dtype=np.float32)
        tk = np.arange(int(0.1 * GD.KIT_SR), dtype=np.float32) / GD.KIT_SR
        tiny_seed[: len(tk), :] = (0.7 * np.sin(2.0 * np.pi * 60.0 * tk) * np.exp(-tk / 0.04))[:, None]
        sliced = GD.extract_kit_from_audio_seed(tiny_seed, self.tmp / "sliced", sr=GD.KIT_SR, fallback_kit_id="warm_club")
        fb_e0_clicks = 0
        fb_worst_tp = -999.0
        for role in sliced["fallback_roles"]:
            y, wsr = sf.read(sliced["samples"][role], always_2d=True, dtype="float64")
            tp = dsp.true_peak(y, wsr)
            e0 = float(np.max(np.abs(y[0])))
            fb_worst_tp = max(fb_worst_tp, tp)
            if e0 > 1e-4:
                fb_e0_clicks += 1

        print(
            f"\n[METRIC 3] groove_drummer ({total_wavs} preset WAVs): worst_tp={worst_tp[0]:+.2f} dBTP ({worst_tp[1]}), "
            f">0dBTP={over_0}, >-1dBTP={over_m1}, worst_e0={worst_e0[0]:.5f} ({worst_e0[1]}), "
            f"e0>1e-4={e0_clicks}/{total_wavs}; fallbacks: worst_tp={fb_worst_tp:+.2f} dBTP, e0>1e-4={fb_e0_clicks}/{len(sliced['fallback_roles'])}"
        )
        self.assertEqual(total_wavs, 135)
        self.assertLessEqual(worst_tp[0], -1.0, f"preset kit WAV exceeded -1.0 dBTP: {worst_tp}")
        self.assertEqual(over_m1, 0, f"{over_m1} preset WAVs exceeded -1.0 dBTP")
        self.assertEqual(e0_clicks, 0, f"{e0_clicks} preset WAVs have sample-0 click (worst {worst_e0})")
        self.assertLessEqual(fb_worst_tp, -1.0, f"fallback WAV exceeded -1.0 dBTP: {fb_worst_tp:+.2f}")
        self.assertEqual(fb_e0_clicks, 0, f"{fb_e0_clicks} fallback WAVs have sample-0 click")

    # ------------------------------------------------------------------ 4. daw_render.py
    def test_07_daw_render_limiter_4x_true_peak_sr_and_low_aliasing(self):
        sig_params = inspect.signature(DREN._soft_ceiling_limiter).parameters
        self.assertIn("sr", sig_params, "_soft_ceiling_limiter must accept sr parameter")

        # 4a. Pathological ISP [+0.99, +0.99, -0.99, -0.99]
        isp = np.where((np.arange(4800) // 2) % 2 == 0, 0.99, -0.99).astype(np.float64)
        isp_st = np.stack([isp, isp], axis=1)
        lim_isp = DREN._soft_ceiling_limiter(isp_st, ceiling_dbfs=-1.0, sr=48000)
        tp_isp = dsp.true_peak(lim_isp, 48000)

        # 4b. Hot 9 kHz sine aliasing check (3*9k = 27k -> folds to 21 kHz at 48k)
        t = np.arange(48000, dtype=np.float64) / 48000.0
        hot_hf = np.stack([1.8 * np.sin(2.0 * np.pi * 9000.0 * t)] * 2, axis=1)
        lim_hf = DREN._soft_ceiling_limiter(hot_hf, ceiling_dbfs=-1.0, sr=48000)
        seg = lim_hf[4800:-4800, 0]
        w = np.hanning(len(seg))
        sp = np.abs(np.fft.rfft(seg * w)) / (np.sum(w) * 0.5)
        fr = np.fft.rfftfreq(len(seg), 1.0 / 48000.0)
        spur_mask = (fr > 100.0) & (np.abs(fr - 9000.0) > 250.0)
        alias_peak_dbfs = _dbfs(float(np.max(sp[spur_mask])))
        tp_hf = dsp.true_peak(lim_hf, 48000)

        # 4c. 96 kHz operation
        lim_96 = DREN._soft_ceiling_limiter(isp_st, ceiling_dbfs=-1.0, sr=96000)
        tp_96 = dsp.true_peak(lim_96, 96000)

        print(
            f"\n[METRIC 4a] _soft_ceiling_limiter: ISP_4x_TP={tp_isp:+.2f} dBTP, "
            f"9kHz_alias_peak={alias_peak_dbfs:.2f} dBFS, 9kHz_TP={tp_hf:+.2f} dBTP, 96k_ISP_TP={tp_96:+.2f} dBTP"
        )
        self.assertLessEqual(tp_isp, -1.0, f"ISP 4x true peak {tp_isp:+.2f} dBTP > -1.0")
        self.assertLessEqual(tp_hf, -1.0, f"9 kHz 4x true peak {tp_hf:+.2f} dBTP > -1.0")
        self.assertLessEqual(tp_96, -1.0, f"96 kHz ISP 4x true peak {tp_96:+.2f} dBTP > -1.0")
        self.assertLessEqual(alias_peak_dbfs, -60.0, f"limiter aliasing {alias_peak_dbfs:.2f} dBFS > -60 dBFS")

    def test_08_daw_render_reverb_sr_centroid_dc_blocker_and_clickless_mod(self):
        # 4b-i. Spectral centroid invariance 48 kHz vs 96 kHz
        centroids = {}
        for srate in (48000, 96000):
            rng = np.random.default_rng(123)
            burst = np.zeros((int(1.5 * srate), 2), dtype=np.float64)
            raw_n = rng.standard_normal((int(0.2 * srate), 2)) * 0.2
            sos_bl = signal.butter(4, 15000.0 / (0.5 * srate), btype="low", output="sos")
            burst[: int(0.2 * srate)] = signal.sosfilt(sos_bl, raw_n, axis=0)
            rv = DREN._shimmer_plate_reverb(burst, srate, np.full(len(burst), 0.8, dtype=np.float64))
            tail = rv[int(0.25 * srate):, 0]
            sp = np.abs(np.fft.rfft(tail * np.hanning(len(tail))))
            fr = np.fft.rfftfreq(len(tail), 1.0 / srate)
            m = fr <= 20000.0
            centroids[srate] = float(np.sum(fr[m] * sp[m]) / (np.sum(sp[m]) + 1e-12))
        cent_diff_pct = (centroids[96000] - centroids[48000]) / max(1e-9, centroids[48000]) * 100.0

        # 4b-ii. DC +0.5 input must NOT be amplified by FDN feedback loop
        sr = 48000
        dc_in = np.full((sr, 2), 0.5, dtype=np.float64)
        dc_out = DREN._shimmer_plate_reverb(dc_in, sr, np.full(sr, 0.85, dtype=np.float64))
        dc_peak_db = _dbfs(float(np.max(np.abs(dc_out))))
        dc_steady_db = _dbfs(float(np.mean(dc_out[int(0.5 * sr):])))

        # 4b-iii. Modulated tap & chorus click check (pure 440 Hz sine -> HF residual > 6 kHz should be tiny!)
        t = np.arange(sr * 2, dtype=np.float64) / sr
        sine_st = np.stack([0.25 * np.sin(2.0 * np.pi * 440.0 * t)] * 2, axis=1)
        rv_sine = DREN._shimmer_plate_reverb(sine_st, sr, np.full(len(sine_st), 0.8, dtype=np.float64))
        # High-pass above 6 kHz on full signal then slice steady interior (avoids HPF startup step)
        sos_hp6k = signal.butter(4, 6000.0 / (0.5 * sr), btype="high", output="sos")
        hf_rv = signal.sosfilt(sos_hp6k, rv_sine[:, 0])[sr:]
        hf_rv_pk_db = _dbfs(float(np.max(np.abs(hf_rv))))

        # Pad synth chorus click check (sustained single note through _synth_atmospheric_pad -> HF > 6 kHz)
        pad_audio = DREN._synth_atmospheric_pad(
            notes=[{"pitch": 69, "start": 0.0, "dur": 8.0, "vel": 100}],
            n_samples=sr * 3,
            sr=sr,
            bpm=120.0,
            automation={},
            drop_cut_samples=[],
        )
        hf_pad = signal.sosfilt(sos_hp6k, pad_audio[:, 0])[sr // 2 : int(2.5 * sr)]
        hf_pad_pk_db = _dbfs(float(np.max(np.abs(hf_pad))))

        print(
            f"\n[METRIC 4b] reverb: centroid 48k={centroids[48000]:.1f} Hz vs 96k={centroids[96000]:.1f} Hz "
            f"({cent_diff_pct:+.2f}%), DC+0.5 peak={dc_peak_db:+.2f} dBFS steady={dc_steady_db:+.2f} dBFS, "
            f"mod_click_HF_peak={hf_rv_pk_db:.2f} dBFS, pad_chorus_HF_peak={hf_pad_pk_db:.2f} dBFS"
        )
        self.assertLess(abs(cent_diff_pct), 8.0, f"reverb 96k centroid drifted {cent_diff_pct:+.2f}%")
        self.assertLessEqual(dc_peak_db, -5.5, f"reverb amplified DC +0.5 (-6.02 dBFS) to {dc_peak_db:+.2f} dBFS")
        self.assertLessEqual(dc_steady_db, -6.0, f"reverb steady DC amplified to {dc_steady_db:+.2f} dBFS")
        self.assertLess(hf_rv_pk_db, -75.0, f"reverb integer-tap jump clicks at {hf_rv_pk_db:.2f} dBFS")
        self.assertLess(hf_pad_pk_db, -75.0, f"pad chorus integer-tap clicks at {hf_pad_pk_db:.2f} dBFS")

    def test_09_daw_render_pad_stem_clean_end_all_genres(self):
        e1_map = {}
        for sub in ("melodic_chill", "heavy_brostep", "deep_house", "liquid_dnb"):
            rmx = DREM.build_remix({
                "genre": "dubstep",
                "substyle": sub,
                "root": "A",
                "scale": "Minor",
                "bpm": 140.0,
                "bars": 8,
            })
            res = DREN.render_remix_stems(rmx, out_dir=str(self.tmp / "render" / sub), sr=48000)
            pad_p = next(s["path"] for s in res["stems"] if s["role"] == "pad")
            py, _ = sf.read(pad_p, always_2d=True, dtype="float64")
            e1_map[sub] = float(np.max(np.abs(py[-1])))
        print("\n[METRIC 4c] daw_render pad e1 across genres:", {k: round(v, 5) for k, v in e1_map.items()})
        for sub, e1 in e1_map.items():
            self.assertLessEqual(e1, 1e-5, f"pad stem ({sub}) truncated end e1={e1:.5f}")

    # ------------------------------------------------------------------ 5. degrade.py
    def test_10_degrade_clean_end_fadeout(self):
        sr = 44100
        t = np.arange(sr * 3, dtype=np.float64) / sr
        x = np.stack([0.3 * np.sin(2.0 * np.pi * 440.0 * t)] * 2, axis=1).astype(np.float32)
        fade = int(0.02 * sr)
        x[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)[:, None]
        x[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]

        e1_map = {}
        for preset in ("thin-radio", "blown-tape", "worn-cassette", "dusty-record", "slowed-print"):
            y, _ = DG.process(x, sr, P.resolve({}, DG.PARAMS, DG.PRESETS, preset), 1, 1)
            e1_map[preset] = float(np.max(np.abs(y[-1])))
        print("\n[METRIC 5] degrade end e1:", {k: round(v, 5) for k, v in e1_map.items()})
        for preset, e1 in e1_map.items():
            self.assertLessEqual(e1, 1e-5, f"degrade {preset} non-zero end e1={e1:.5f}")

    # ------------------------------------------------------------------ 6. daw_sounds.py
    def test_11_daw_sounds_loop_wrap_smoothing(self):
        items = (
            "gen:loop:techno:break",
            "gen:loop:clean:break",
            "gen:loop:punchy:break",
            "gen:synth:ambient-drone",
        )
        metrics = {}
        for item in items:
            y44, _, is_loop = DS.render(item, 120.0)
            self.assertTrue(is_loop)
            wj44 = float(np.max(np.abs(y44[0] - y44[-1])))
            res48 = DS.place(item, bpm=120.0, rate=48000)
            y48, r48 = sf.read(res48["path"], always_2d=True, dtype="float64")
            self.assertEqual(r48, 48000)
            wj48 = float(np.max(np.abs(y48[0] - y48[-1])))
            metrics[item] = (round(wj44, 5), round(wj48, 5))
        print("\n[METRIC 6] daw_sounds wrap_jump (44.1k, 48k):", metrics)
        for item, (wj44, wj48) in metrics.items():
            self.assertLess(wj44, 0.005, f"{item} wrap_jump@44.1k={wj44:.5f} >= 0.005")
            self.assertLess(wj48, 0.005, f"{item} wrap_jump@48k={wj48:.5f} >= 0.005")

    # ------------------------------------------------------------------ 7. dsp.py threshold_for_gr
    def test_12_dsp_threshold_for_gr_block_alignment(self):
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        # Fast percussive hits: block=256 smears 5.3 ms windows and severely mis-calibrates compress(block=32)
        env = np.exp(-((t % 0.25) / 0.0015))
        y = np.stack([0.8 * np.sin(2.0 * np.pi * 500.0 * t) * env] * 2, axis=1)
        target_gr = 4.0
        th = dsp.threshold_for_gr(y, sr, target_gr_db=target_gr, ratio=4.0, attack_ms=1.0, release_ms=10.0)
        _, g32 = dsp.compress(y, sr, th, 4.0, 1.0, 10.0)  # default block=32
        lvl = dsp.db(np.max(np.abs(y), axis=1))
        active = lvl > lvl.max() - 40.0
        achieved_gr = float(-np.mean(g32[active]))
        err_gr = abs(achieved_gr - target_gr)
        print(
            f"\n[METRIC 7] dsp.threshold_for_gr: target={target_gr:.2f} dB, th={th:.2f} dB, "
            f"achieved_GR@block32={achieved_gr:.2f} dB (err={err_gr:.2f} dB)"
        )
        self.assertLess(err_gr, 0.25, f"threshold_for_gr calibrated GR error {err_gr:.2f} dB >= 0.25 dB")


if __name__ == "__main__":
    unittest.main()
