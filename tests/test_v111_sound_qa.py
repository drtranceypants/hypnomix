"""Measurement-driven Sound QA tests for HypnoMix 1.1.1 (Goal E — Sound).

Covers all five measured audio dimensions:
  1. Default levels (no clipping on a fresh project or demo session)
  2. Fades on clip start/stop and click/pop discontinuities
  3. Metronome / click level, accent, and envelope cleanliness
  4. Preview audio (ab, hear, browser previews, teacher demos)
  5. Render quality (pitch accuracy, timing/sample-rate drift, true-peak safety)
"""
from __future__ import annotations

import io
import math
import os
import shutil
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

from hypnomix.app import daw_demo_edm as EDM
from hypnomix.app import daw_sounds as DS
from hypnomix.app import teach_audio as TA
from hypnomix.core import dsp
from hypnomix.create import audio as CA
from hypnomix.create import hear as HMod
from hypnomix.create import leadsheet as LS
from hypnomix.create import notes as NMod
from hypnomix.create import part as CPart
from hypnomix.create import synth
from hypnomix.create import timemap as TM
from hypnomix.ears import clicks as EClicks
from hypnomix.engineer import master as EM
from hypnomix.project import ardour as AR
from hypnomix.project import model as PM
from hypnomix.studio import demo as SDemo
from hypnomix.workflow import ab as AB


def _est_freq(x: np.ndarray, sr: int) -> float:
    """Estimate dominant frequency (Hz) via Hann-windowed zero-padded FFT + parabolic peak."""
    arr = np.asarray(x, dtype=np.float64)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    pad = min(int(0.05 * sr), len(arr) // 8)
    if len(arr) > 2 * pad + 64:
        arr = arr[pad:-pad]
    w = np.hanning(len(arr))
    nfft = 1 << max(18, (len(arr) * 4 - 1).bit_length())
    mag = np.abs(np.fft.rfft(arr * w, n=nfft))
    k = int(np.argmax(mag[1:])) + 1
    if 0 < k < len(mag) - 1:
        a = math.log(float(mag[k - 1]) + 1e-30)
        b = math.log(float(mag[k]) + 1e-30)
        c = math.log(float(mag[k + 1]) + 1e-30)
        denom = a - 2.0 * b + c
        if abs(denom) > 1e-18:
            k = k + 0.5 * (a - c) / denom
    return float(k) * sr / nfft


def _cents_err(f_meas: float, f_ref: float) -> float:
    return 1200.0 * math.log2(max(1e-9, f_meas) / f_ref)


class SoundQATest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hypnomix-v111-sound-qa-")).resolve()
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
        DS._WALKS.clear()
        self.addCleanup(DS._WALKS.clear)

    # ------------------------------------------------------------------ 1. Default levels
    def test_edm_demo_fresh_session_no_clipping_and_has_master_limiter(self):
        ard = EDM.ensure_edm_demo_session(self.tmp / "edm")
        audio_dir = ard.parent / "interchange" / EDM.DEMO_NAME / "audiofiles"
        stems = {}
        sr = EDM.SR
        for p in sorted(audio_dir.glob("*%L.wav")):
            base = p.name[:-6]
            l, sr = sf.read(str(p), dtype="float64")
            r, _ = sf.read(str(audio_dir / f"{base}%R.wav"), dtype="float64")
            st = np.stack([l, r], axis=1)
            stems[base] = st
            self.assertLessEqual(dsp.true_peak(st, sr), -1.0, f"stem {base} exceeds -1.0 dBTP")

        self.assertEqual(len(stems), 7)
        mix_sum = sum(stems.values())
        pk_db = dsp.sample_peak(mix_sum)
        tp4 = dsp.true_peak(mix_sum, sr)
        lu = dsp.lufs(mix_sum, sr)
        clipped = int(np.sum(np.abs(mix_sum) >= 1.0))

        self.assertEqual(clipped, 0, f"EDM demo 7-stem sum clipped {clipped} samples (pk={pk_db:+.2f} dBFS)")
        self.assertLessEqual(pk_db, -1.0, f"EDM demo 7-stem sum too hot: {pk_db:+.2f} dBFS")
        self.assertLessEqual(tp4, -1.0, f"EDM demo 7-stem sum exceeds -1 dBTP: {tp4:+.2f} dBTP")
        self.assertGreaterEqual(lu, -22.0, f"EDM demo 7-stem sum too quiet: {lu:+.2f} LUFS")
        self.assertLessEqual(lu, -11.0, f"EDM demo 7-stem sum too loud: {lu:+.2f} LUFS")

        # Master route must carry a safety limiter (true-peak ceiling)
        tree = ET.parse(ard)
        master_rt = next(
            rt for rt in tree.getroot().findall("./Routes/Route")
            if rt.get("name") == "Master"
        )
        master_plugs = [p.get("name") for p in master_rt.findall("Processor") if p.get("type") == "lv2"]
        self.assertIn("Hypnomix Limiter", master_plugs, f"Master missing limiter: {master_plugs}")

    def test_studio_demo_instrumental_within_true_peak_and_drums_clean_start(self):
        _, folder = SDemo.write_demo(self.tmp / "sdemo", kind="reaper", seed=7)
        inst, sr = sf.read(str(folder / "Instrumental.wav"), always_2d=True, dtype="float64")
        self.assertLessEqual(dsp.true_peak(inst, sr), -1.0, "demo Instrumental.wav exceeds -1.0 dBTP")

        drums, _ = sf.read(str(folder / "Audio" / "Drums.wav"), always_2d=True, dtype="float64")
        self.assertLessEqual(float(np.max(np.abs(drums[0]))), 0.005, "demo Drums.wav starts with abrupt jump")

    # ------------------------------------------------------------------ 2. Fades & clicks
    def test_edm_demo_stems_have_clean_edges_region_fades_and_no_arp_pad_clicks(self):
        ard = EDM.ensure_edm_demo_session(self.tmp / "edm_edges")
        audio_dir = ard.parent / "interchange" / EDM.DEMO_NAME / "audiofiles"
        for p in sorted(audio_dir.glob("*%L.wav")):
            base = p.name[:-6]
            l, sr = sf.read(str(p), dtype="float64")
            r, _ = sf.read(str(audio_dir / f"{base}%R.wav"), dtype="float64")
            st = np.stack([l, r], axis=1)
            self.assertLessEqual(float(np.max(np.abs(st[0]))), 0.002, f"{base} non-zero start")
            self.assertLessEqual(float(np.max(np.abs(st[-1]))), 0.002, f"{base} non-zero end")
            if base in ("Lead_Arp", "Pad_and_Supersaw", "Sub_and_Reese_Bass"):
                cl = EClicks.find_clicks(st.mean(axis=1), sr)
                self.assertEqual(len(cl), 0, f"{base} has {len(cl)} click discontinuities")

        tree = ET.parse(ard)
        pl_regions = tree.getroot().findall("./Playlists/Playlist/Region")
        self.assertEqual(len(pl_regions), 7)
        for rg in pl_regions:
            self.assertEqual(rg.get("fade-in-active"), "1", f"{rg.get('name')} fade-in-active != 1")
            self.assertEqual(rg.get("fade-out-active"), "1", f"{rg.get('name')} fade-out-active != 1")

    def test_daw_sounds_hits_and_non_loop_clips_have_clean_edges(self):
        for kit in ("clean", "punchy", "techno", "dusty"):
            for vid, _ in DS.VOICES:
                h = DS.hit(kit, vid)
                self.assertLessEqual(float(abs(h[0])), 0.001, f"hit {kit}:{vid} non-zero start {h[0]}")
                self.assertLessEqual(float(abs(h[-1])), 0.001, f"hit {kit}:{vid} non-zero end {h[-1]}")
        for item_id in ("gen:kit:clean", "gen:clip:fill", "gen:clip:roll", "gen:clip:tomfill",
                        "gen:clip:stophit", "gen:clip:impact", "gen:clip:subdrop",
                        "gen:clip:riser", "gen:clip:downlifter", "gen:clip:reverse",
                        "gen:clip:tapestop", "gen:clip:uplifter", "gen:clip:noise_sweep"):
            y, _, _ = DS.render(item_id, 128.0)
            self.assertLessEqual(float(np.max(np.abs(y[0]))), 0.002, f"{item_id} non-zero start")
            self.assertLessEqual(float(np.max(np.abs(y[-1]))), 0.002, f"{item_id} non-zero end")

    # ------------------------------------------------------------------ 3. Metronome
    def test_synth_click_clean_envelopes_accent_and_headroom(self):
        tm = TM.TimeMap.constant(120.0, 0.0, 4)
        for sr in (44100, 48000):
            clk = synth.click(tm, 4, sr=sr)
            self.assertLessEqual(dsp.true_peak(clk, sr), -6.0, f"click@{sr} too hot")
            cl = EClicks.find_clicks(clk.mean(axis=1).astype(np.float64), sr)
            self.assertEqual(len(cl), 0, f"click@{sr} has {len(cl)} harsh click discontinuities")

            L = int(0.03 * sr)
            t1 = clk[:L, 0].astype(np.float64)
            i2 = int(round(0.5 * sr))
            t2 = clk[i2:i2 + L, 0].astype(np.float64)

            self.assertLessEqual(abs(float(t1[0])), 1e-6, "beat 1 must start at 0")
            self.assertLessEqual(abs(float(t1[-1])), 1e-4, "beat 1 tail must fade cleanly to 0")
            self.assertLessEqual(abs(float(t2[-1])), 1e-4, "beat 2 tail must fade cleanly to 0")

            accent_db = 20.0 * math.log10(float(np.max(np.abs(t1))) / max(1e-9, float(np.max(np.abs(t2)))))
            self.assertGreaterEqual(accent_db, 2.0, f"beat 1 accent too weak: {accent_db:+.2f} dB")
            self.assertLessEqual(accent_db, 4.5, f"beat 1 accent too extreme: {accent_db:+.2f} dB")

            self.assertLess(abs(_cents_err(_est_freq(t1, sr), 1760.0)), 25.0)
            self.assertLess(abs(_cents_err(_est_freq(t2, sr), 880.0)), 25.0)

    def test_leadsheet_render_click_both_files_under_true_peak_and_faded(self):
        a_ns = types.SimpleNamespace(new="QA Click", chords="Am F C G", form="verse 4", meter="4/4", bpm=120.0, key="A minor")
        p_ls = {"bpm": 120.0, "key": "A minor", "click_db": -14.0}
        sh = LS.new_song(a_ns, p_ls)
        sr = 44100
        t = np.arange(int(8.0 * sr)) / sr
        sig = 0.45 * np.cos(2.0 * np.pi * 220.0 * t) + 0.25 * np.cos(2.0 * np.pi * 330.0 * t)
        song = np.stack([sig, sig], axis=1).astype(np.float32)

        alone, over, _ = LS.render_click(sh, song, p_ls, sr=sr)
        for name, arr in (("click.wav", alone), ("click-with-song.wav", over)):
            self.assertLessEqual(dsp.true_peak(arr, sr), -1.0, f"{name} exceeds -1 dBTP (4x)")
            self.assertLessEqual(CA.true_peak_db(arr, sr), -1.0, f"{name} exceeds -1 dBTP (8x)")
            self.assertLessEqual(float(np.max(np.abs(arr[0]))), 0.002, f"{name} non-zero start")
            self.assertLessEqual(float(np.max(np.abs(arr[-1]))), 0.002, f"{name} non-zero end")

    # ------------------------------------------------------------------ 4. Preview audio
    def test_ab_write_pair_true_peak_guard_and_level_match(self):
        sr = 44100
        n = int(2.0 * sr)
        t = np.arange(n) / sr
        k_idx = np.arange(n)
        # Pathological inter-sample peak signal (sample peak 0.97, 4x true peak ~+2.86 dBTP)
        hot_isp = np.where((k_idx // 2) % 2 == 0, 0.97, -0.97).astype(np.float32)
        hot_music = np.clip(
            1.6 * (0.5 * np.sin(2 * np.pi * 1000 * t + 0.3)
                   + 0.5 * np.sin(2 * np.pi * 5000 * t + 0.7)
                   + 0.4 * np.sin(2 * np.pi * 11025 * t + math.pi / 4)),
            -0.975, 0.975,
        ).astype(np.float32)

        ab_dir = self.tmp / "ab"
        ab_dir.mkdir()
        for fid, sig in (("hot_isp", hot_isp), ("hot_music", hot_music)):
            AB.write_pair(ab_dir, fid, sig, sig * 0.99, sr)
            ya, _ = sf.read(str(ab_dir / f"{fid} A (now).wav"), always_2d=True, dtype="float64")
            yb, _ = sf.read(str(ab_dir / f"{fid} B (fixed).wav"), always_2d=True, dtype="float64")
            self.assertLessEqual(dsp.true_peak(ya, sr), -1.0, f"{fid} A exceeds -1 dBTP")
            self.assertLessEqual(dsp.true_peak(yb, sr), -1.0, f"{fid} B exceeds -1 dBTP")
            # Shared safety attenuation must preserve fair level match between A and B
            self.assertLess(abs(dsp.rms_db(ya) - dsp.rms_db(yb)), 0.05)

        # ab.cut must apply clean start/end fades so preview slices never click at edges
        seg = AB.cut(hot_music, sr, 1.0, 0.5, 0.5)
        self.assertLessEqual(float(np.abs(seg[0])), 0.001)
        self.assertLessEqual(float(np.abs(seg[-1])), 0.001)

    def test_daw_sounds_preview_clean_start_end_and_no_high_sr_aliasing(self):
        # Built-in wrapped loops must not start with a huge pop when previewed
        for item_id in ("gen:synth:pad-chords", "gen:synth:ambient-drone", "gen:loop:clean:four"):
            y, sr = sf.read(io.BytesIO(DS.preview(item_id, 128.0)), always_2d=True, dtype="float64")
            self.assertLessEqual(dsp.true_peak(y, sr), -1.0, f"preview {item_id} > -1 dBTP")
            self.assertLessEqual(float(np.max(np.abs(y[0]))), 0.01, f"preview {item_id} start pop {y[0]}")
            self.assertLessEqual(float(np.max(np.abs(y[-1]))), 0.002, f"preview {item_id} end pop {y[-1]}")

        # External 96 kHz file with 440 Hz + 36 kHz ultrasonic tone must NOT alias to 12 kHz!
        ext_dir = self.tmp / "ext"
        ext_dir.mkdir()
        t96 = np.arange(int(2.0 * 96000)) / 96000.0
        s96 = (0.3 * np.sin(2 * np.pi * 440.0 * t96) + 0.3 * np.sin(2 * np.pi * 36000.0 * t96)).astype(np.float32)
        sf.write(str(ext_dir / "tone96k.wav"), np.stack([s96, s96], axis=1), 96000, subtype="PCM_24")

        t44 = np.arange(int(2.0 * 44100)) / 44100.0
        scos = (0.9 * np.cos(2 * np.pi * 220.0 * t44)).astype(np.float32)
        sf.write(str(ext_dir / "cos44k.wav"), np.stack([scos, scos], axis=1), 44100, subtype="PCM_24")

        with mock.patch.dict(os.environ, {"HYPNOMIX_SOUNDS_OTHER": str(ext_dir)}):
            DS.set_setting("other_apps", True)
            y96, sr96 = sf.read(io.BytesIO(DS.preview("file:ext0|tone96k.wav")), always_2d=True, dtype="float64")
            self.assertLessEqual(sr96, DS.PREVIEW_RATE_MAX)
            spec = np.abs(np.fft.rfft(y96[:, 0] * np.hanning(len(y96))))
            freqs = np.fft.rfftfreq(len(y96), 1.0 / sr96)
            e440 = float(np.max(spec[(freqs > 430) & (freqs < 450)]))
            e12k = float(np.max(spec[(freqs > 11900) & (freqs < 12100)]))
            alias_db = 20.0 * math.log10((e12k + 1e-12) / (e440 + 1e-12))
            self.assertLess(alias_db, -60.0, f"96k->48k preview aliased 36kHz to 12kHz at {alias_db:+.1f} dB")

            ycos, srcos = sf.read(io.BytesIO(DS.preview("file:ext0|cos44k.wav")), always_2d=True, dtype="float64")
            self.assertLessEqual(float(np.max(np.abs(ycos[0]))), 0.01, "external cos44k preview start pop")
            self.assertLessEqual(float(np.max(np.abs(ycos[-1]))), 0.002, "external cos44k preview end pop")
            self.assertLessEqual(dsp.true_peak(ycos, srcos), -1.0)

    def test_teach_audio_all_demos_within_true_peak_and_clean_edges(self):
        for k, entry in sorted(TA.DEMOS.items()):
            ys = TA.render_all(k)
            for item in entry.get("variants", []):
                v = item[0] if isinstance(item, (tuple, list)) else item
                y = ys[v]
                tp4 = dsp.true_peak(y, TA.SR)
                self.assertLessEqual(tp4, -1.0 + 0.02, f"teach_audio {k}:{v} tp4={tp4:+.2f} dBTP")
                self.assertLessEqual(float(np.max(np.abs(y[-1]))), 0.005, f"teach_audio {k}:{v} non-zero end")

    def test_hear_preview_loudness_match_true_peak_and_clean_join(self):
        sr = 44100
        t = np.arange(int(8.0 * sr)) / sr
        sig = 0.35 * np.sin(2 * np.pi * 220 * t) + 0.2 * np.sin(2 * np.pi * 330 * t)
        p_song = self.tmp / "song.wav"
        sf.write(str(p_song), np.stack([sig, sig], axis=1).astype(np.float32), sr, subtype="PCM_24")

        LS.main(["--new", "Hear QA", "--bpm", "120", "--key", "A minor", "--chords", "Am F C G",
                 "--form", "verse 4", "--out", str(self.tmp / "ls")])
        sheet_p = next((self.tmp / "ls").rglob("sheet.json"))
        CPart.main(["--role", "bass", "--sheet", str(sheet_p), "--takes", "1", "--out", str(self.tmp / "part")])
        part_dir = next((self.tmp / "part").iterdir())
        HMod.main(["--from", str(part_dir), "--sheet", str(sheet_p), "--song", str(p_song), "--out", str(self.tmp / "hear")])

        wavs = sorted((self.tmp / "hear").rglob("*.wav"))
        self.assertEqual(len(wavs), 4)
        lufs_vals = []
        for w in wavs:
            y, wsr = sf.read(str(w), always_2d=True, dtype="float64")
            self.assertLessEqual(dsp.true_peak(y, wsr), -1.0 + 0.02, f"{w.name} > -1 dBTP (4x)")
            self.assertLessEqual(CA.true_peak_db(y, wsr), -1.0 + 0.02, f"{w.name} > -1 dBTP (8x)")
            self.assertLessEqual(float(np.max(np.abs(y[0]))), 0.002, f"{w.name} start jump")
            self.assertLessEqual(float(np.max(np.abs(y[-1]))), 0.002, f"{w.name} end jump")
            # Music portion starts after 1-bar count-in (2.0 s = 88200 samples)
            lufs_vals.append(dsp.lufs(y[int(2.0 * wsr):], wsr))
        self.assertLessEqual(max(lufs_vals) - min(lufs_vals), 0.5, f"hear LUFS spread: {lufs_vals}")

    # ------------------------------------------------------------------ 5. Render quality
    def test_render_pitch_timing_and_true_peak_accuracy(self):
        for sr_in, sr_out in ((44100, 48000), (48000, 44100)):
            dur = 4.0
            n = int(dur * sr_in)
            t = np.arange(n) / sr_in
            sine = np.stack([0.5 * np.sin(2 * np.pi * 440.0 * t)] * 2, axis=1)
            p_sine = self.tmp / f"sine_{sr_in}.wav"
            sf.write(str(p_sine), sine, sr_in, subtype="PCM_24")

            imp = np.zeros((n, 2), dtype=np.float64)
            imp_times = [0.5, 1.5, 2.5, 3.5]
            for ti in imp_times:
                imp[int(round(ti * sr_in)), :] = 0.8
            p_imp = self.tmp / f"imp_{sr_in}.wav"
            sf.write(str(p_imp), imp, sr_in, subtype="PCM_24")

            y_rs, rsr = dsp.load(p_sine, sr=sr_out)
            self.assertEqual(rsr, sr_out)
            self.assertEqual(len(y_rs), int(round(dur * sr_out)))
            self.assertLess(abs(_cents_err(_est_freq(y_rs, sr_out), 440.0)), 0.5)

            imp_rs, _ = dsp.load(p_imp, sr=sr_out)
            win = int(0.02 * sr_out)
            for ti in imp_times:
                c = int(round(ti * sr_out))
                idx = (c - win) + int(np.argmax(np.abs(imp_rs[c - win:c + win, 0])))
                self.assertLess(abs(idx / sr_out - ti) * 1000.0, 0.1)

        # Project.render with 44.1 kHz source in 48 kHz project
        tr = PM.Track(index=0, name="Ref", kind="audio", clips=[
            PM.Clip(name="c1", start=0.0, length=4.0,
                    takes=[PM.Take(name="t1", path=self.tmp / "sine_44100.wav", offset=0.0)],
                    gain=1.0, fade_in=0.0, fade_out=0.0)
        ])
        proj = PM.Project(path=self.tmp / "ref.ardour", daw="ardour", tempo=120.0, sample_rate=48000, tracks=[tr])
        yr = proj.render(tr, sr=48000)
        self.assertLess(abs(_cents_err(_est_freq(yr, 48000), 440.0)), 0.5)

        # daw_sounds.place resampling 44.1 -> 48 kHz & 96 kHz
        for rate in (44100, 48000, 96000):
            res = DS.place("gen:synth:sub-long", bpm=120.0, bars=2, rate=rate)
            ys, rsr = sf.read(res["path"], always_2d=True, dtype="float64")
            self.assertEqual(rsr, rate)
            self.assertEqual(len(ys), int(round(2 * 4 * 60.0 / 120.0 * rate)))
            self.assertLess(abs(_cents_err(_est_freq(ys[:int(1.8 * rsr)], rsr), 110.0)), 0.5)
            self.assertLessEqual(dsp.true_peak(ys, rsr), -1.0)

        # engineer.master true-peak & zero pitch shift
        t_m = np.arange(int(6.0 * 48000)) / 48000.0
        rng = np.random.default_rng(42)
        mix = np.stack([
            0.4 * np.sin(2 * np.pi * 440.0 * t_m) + 0.15 * rng.standard_normal(len(t_m)),
            0.4 * np.sin(2 * np.pi * 440.0 * t_m) + 0.15 * rng.standard_normal(len(t_m)),
        ], axis=1)
        p_mix = self.tmp / "mix_in.wav"
        sf.write(str(p_mix), np.clip(mix, -0.95, 0.95), 48000, subtype="PCM_24")
        out_m = self.tmp / "master_out"
        old_argv = sys.argv
        try:
            sys.argv = ["master", str(p_mix), "--out", str(out_m), "--target", "-10", "--ceiling", "-1.0"]
            EM.main()
        finally:
            sys.argv = old_argv
        mwav = next(out_m.rglob("*.wav"))
        ym, msr = sf.read(str(mwav), always_2d=True, dtype="float64")
        self.assertLessEqual(dsp.true_peak(ym, msr), -1.0)
        self.assertLess(abs(_cents_err(_est_freq(ym, msr), 440.0)), 0.5)


if __name__ == "__main__":
    unittest.main()
