#!/usr/bin/env python3
"""Unit test suite for the 10-check pre-delivery audio QA gate (hypnomix/ears/release_gate.py)."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Tuple

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import butter, sosfilt

from hypnomix.ears.release_gate import evaluate_audio_release_gate, main as release_gate_cli


def _raised_cosine_attack_decay(n: int, attack_n: int, decay_tau_n: float) -> np.ndarray:
    """Smooth C^1 envelope (zero 2nd-derivative click discontinuity at onset)."""
    env = np.zeros(n, dtype=np.float64)
    if n == 0:
        return env
    att = min(n, max(2, attack_n))
    env[:att] = 0.5 * (1.0 - np.cos(np.pi * np.arange(att) / float(att)))
    if n > att:
        t_dec = np.arange(n - att, dtype=np.float64)
        env[att:] = np.exp(-t_dec / max(1.0, decay_tau_n))
    return env


def _smooth_song_envelope(n: int, sr: int, fade_in_s: float = 1.2, fade_out_s: float = 1.6) -> np.ndarray:
    """Smooth intro fade-in and outro fade-out reaching clean zero tail (< -70 dBFS in final 100 ms)."""
    env = np.ones(n, dtype=np.float64)
    n_in = min(n // 3, int(round(fade_in_s * sr)))
    n_out = min(n // 3, int(round(fade_out_s * sr)))
    n_tail_zero = min(n_out // 4, int(round(0.12 * sr)))

    if n_in > 1:
        env[:n_in] = 0.5 * (1.0 - np.cos(np.pi * np.arange(n_in) / float(n_in)))
    if n_out > n_tail_zero + 2:
        ramp_len = n_out - n_tail_zero
        fade_curve = 0.5 * (1.0 + np.cos(np.pi * np.arange(ramp_len) / float(ramp_len)))
        env[n - n_out : n - n_tail_zero] = fade_curve
        env[n - n_tail_zero :] = 0.0
    return env


def synthesize_clean_musical_stems(
    sr: int = 44100,
    duration_s: float = 12.0,
    target_lufs: float = -13.0,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build deterministic stereo (mix, vocal_stem, backing_stem) with chords, bass, drums & smooth fades."""
    rng = np.random.default_rng(42)
    n = int(round(duration_s * sr))
    t = np.arange(n, dtype=np.float64) / float(sr)

    # 1. Four-chord stereo progression (Am -> F -> C -> G, 3.0s per bar with smooth 40ms crossfades)
    chords = [
        (220.00, 261.63, 329.63),  # Am
        (174.61, 220.00, 261.63),  # F
        (261.63, 329.63, 392.00),  # C
        (196.00, 246.94, 392.00),  # G
    ]
    bar_s = duration_s / len(chords)
    pad_l = np.zeros(n, dtype=np.float64)
    pad_r = np.zeros(n, dtype=np.float64)
    xfade = int(0.04 * sr)

    for b_idx, triad in enumerate(chords):
        s0 = int(round(b_idx * bar_s * sr))
        s1 = min(n, int(round((b_idx + 1) * bar_s * sr)))
        seg_len = s1 - s0
        if seg_len <= 0:
            continue
        ts = t[s0:s1]
        bar_env = np.ones(seg_len, dtype=np.float64)
        if xfade > 1 and seg_len > 2 * xfade:
            bar_env[:xfade] = 0.5 * (1.0 - np.cos(np.pi * np.arange(xfade) / float(xfade)))
            bar_env[-xfade:] = 0.5 * (1.0 + np.cos(np.pi * np.arange(xfade) / float(xfade)))

        sig_l = np.zeros(seg_len, dtype=np.float64)
        sig_r = np.zeros(seg_len, dtype=np.float64)
        pans = [(0.84, 0.54), (0.58, 0.81), (0.74, 0.67)]
        for idx_n, (note_f, (gl, gr)) in enumerate(zip(triad, pans)):
            ph = idx_n * 1.1
            tone = (
                0.62 * np.sin(2.0 * np.pi * note_f * ts + ph)
                + 0.26 * np.sin(2.0 * np.pi * 2.0 * note_f * ts + ph + 0.4)
                + 0.12 * np.sin(2.0 * np.pi * 3.0 * note_f * ts + ph + 0.9)
            )
            sig_l += gl * tone
            sig_r += gr * tone
        pad_l[s0:s1] += 0.15 * bar_env * sig_l
        pad_r[s0:s1] += 0.15 * bar_env * sig_r

    # 2. Mono-centered rhythmic bassline (55-98 Hz fundamentals + 2nd harmonic) for solid sub + crest
    bass_roots = [55.00, 43.65, 65.41, 49.00]
    bass = np.zeros(n, dtype=np.float64)
    step_s = 0.5  # 120 BPM quarter-note bass pulses
    step_n = int(round(step_s * sr))
    note_env = _raised_cosine_attack_decay(step_n, int(0.008 * sr), 0.22 * sr)
    note_env[-int(0.01 * sr) :] *= np.linspace(1.0, 0.0, int(0.01 * sr))
    for pos in range(0, n - step_n, step_n):
        bar_i = min(len(bass_roots) - 1, int((pos / float(sr)) // bar_s))
        f_b = bass_roots[bar_i]
        tb = np.arange(step_n, dtype=np.float64) / float(sr)
        b_wave = 0.78 * np.sin(2.0 * np.pi * f_b * tb) + 0.32 * np.sin(2.0 * np.pi * 2.0 * f_b * tb + 0.5)
        bass[pos : pos + step_n] += 0.22 * note_env * b_wave

    # 3. Punchy kick & crisp band-limited snare/hi-hat transients (smooth 3ms cosine attack -> zero clicks)
    drums_l = np.zeros(n, dtype=np.float64)
    drums_r = np.zeros(n, dtype=np.float64)
    beat_n = int(round(0.5 * sr))
    kick_len = int(round(0.16 * sr))
    tk = np.arange(kick_len, dtype=np.float64) / float(sr)
    f_inst = 52.0 + 78.0 * np.exp(-tk / 0.024)
    phase_k = 2.0 * np.pi * np.cumsum(f_inst) / float(sr)
    kick_wave = 0.28 * _raised_cosine_attack_decay(kick_len, int(0.003 * sr), 0.050 * sr) * np.sin(phase_k)

    raw_noise = rng.standard_normal(n)
    sos_snare = butter(4, [450.0, 4200.0], btype="bandpass", fs=sr, output="sos")
    sos_hat = butter(4, [5200.0, 11500.0], btype="bandpass", fs=sr, output="sos")
    snare_noise = sosfilt(sos_snare, raw_noise)
    hat_noise = sosfilt(sos_hat, raw_noise)
    snare_len = int(round(0.13 * sr))
    snare_env = _raised_cosine_attack_decay(snare_len, int(0.003 * sr), 0.038 * sr)
    hat_len = int(round(0.06 * sr))
    hat_env = _raised_cosine_attack_decay(hat_len, int(0.0025 * sr), 0.016 * sr)

    for beat_idx, pos in enumerate(range(0, n - kick_len, beat_n)):
        drums_l[pos : pos + kick_len] += kick_wave
        drums_r[pos : pos + kick_len] += kick_wave
        if beat_idx % 2 == 1 and pos + snare_len <= n:
            sn = 0.20 * snare_env * snare_noise[pos : pos + snare_len]
            drums_l[pos : pos + snare_len] += 0.95 * sn
            drums_r[pos : pos + snare_len] += 1.05 * sn
        half = pos + beat_n // 2
        if half + hat_len <= n:
            ht = 0.07 * hat_env * hat_noise[half : half + hat_len]
            drums_l[half : half + hat_len] += 1.10 * ht
            drums_r[half : half + hat_len] += 0.85 * ht

    # 4. Center vocal-range melodic stem (smooth 0.85s phrased notes across 330-523 Hz)
    vocal_mono = np.zeros(n, dtype=np.float64)
    melody_notes = [440.0, 392.0, 349.23, 392.0, 523.25, 493.88, 440.0, 392.0, 329.63, 392.0]
    phrase_n = int(round(1.0 * sr))
    note_dur_n = int(round(0.84 * sr))
    v_att = int(0.035 * sr)
    v_rel = int(0.060 * sr)
    v_env = np.ones(note_dur_n, dtype=np.float64)
    v_env[:v_att] = 0.5 * (1.0 - np.cos(np.pi * np.arange(v_att) / float(v_att)))
    v_env[-v_rel:] = 0.5 * (1.0 + np.cos(np.pi * np.arange(v_rel) / float(v_rel)))

    for m_idx, pos in enumerate(range(int(0.8 * sr), n - phrase_n, phrase_n)):
        f_v = melody_notes[m_idx % len(melody_notes)]
        tv = np.arange(note_dur_n, dtype=np.float64) / float(sr)
        vib = 0.45 * np.sin(2.0 * np.pi * 5.2 * tv)
        v_wave = (
            0.60 * np.sin(2.0 * np.pi * f_v * tv + vib + 0.6)
            + 0.27 * np.sin(2.0 * np.pi * 2.0 * f_v * tv + 2.0 * vib + 1.1)
            + 0.13 * np.sin(2.0 * np.pi * 3.0 * f_v * tv + 3.0 * vib + 1.7)
        )
        vocal_mono[pos : pos + note_dur_n] += 0.24 * v_env * v_wave

    master_env = _smooth_song_envelope(n, sr, fade_in_s=1.2, fade_out_s=1.6)
    backing = np.column_stack([pad_l + bass + drums_l, pad_r + bass + drums_r]) * master_env[:, None]
    vocal = np.column_stack([vocal_mono, vocal_mono]) * master_env[:, None]
    mix = backing + vocal

    # Smooth lookahead peak-envelope limiter keeping True Peak <= -1.2 dBTP while preserving > 11.8 dB crest
    win_lim = max(1, int(0.008 * sr))
    peak_track = np.max(np.abs(mix), axis=1)
    # Smooth envelope via forward/backward moving average
    kernel = np.ones(win_lim, dtype=np.float64) / float(win_lim)
    cur_lufs = float(pyln.Meter(sr).integrated_loudness(mix))
    gain = 10.0 ** ((target_lufs - cur_lufs) / 20.0)
    mix *= gain
    vocal *= gain
    backing *= gain

    ceiling = 0.80  # ~ -1.94 dBFS sample peak -> ~ -1.5 dBTP True Peak
    over = np.maximum(0.0, np.max(np.abs(mix), axis=1) - ceiling)
    if np.any(over > 0):
        # Smooth gain reduction envelope (no fast clicks or 18-45 Hz warble)
        smooth_over = np.convolve(peak_track * gain / ceiling, kernel, mode="same")
        gr = np.minimum(1.0, 1.0 / np.maximum(1.0, smooth_over * 1.08))
        gr = np.convolve(gr, kernel, mode="same")
        # Guarantee hard ceiling after smooth envelope
        mix *= gr[:, None]
        vocal *= gr[:, None]
        backing *= gr[:, None]
        rem_peak = float(np.max(np.abs(mix)))
        if rem_peak > 0.84:
            trim = 0.84 / rem_peak
            mix *= trim
            vocal *= trim
            backing *= trim

    return mix, vocal, backing


class TestAudioReleaseGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir_obj = tempfile.TemporaryDirectory(prefix="test_release_gate_")
        cls.tmpdir = Path(cls.tmpdir_obj.name)
        cls.sr = 44100
        cls.clean_mix, cls.clean_vocal, cls.clean_backing = synthesize_clean_musical_stems(
            sr=cls.sr, duration_s=12.0, target_lufs=-13.0
        )
        cls.clean_mix_path = cls._write_wav("clean_master.wav", cls.clean_mix, cls.sr)
        cls.clean_vocal_path = cls._write_wav("clean_vocal.wav", cls.clean_vocal, cls.sr)
        cls.clean_backing_path = cls._write_wav("clean_backing.wav", cls.clean_backing, cls.sr)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmpdir_obj.cleanup()

    @classmethod
    def _write_wav(cls, name: str, data: np.ndarray, sr: int, subtype: str = "FLOAT") -> Path:
        p = cls.tmpdir / name
        sf.write(str(p), data, sr, subtype=subtype)
        return p

    def test_01_clean_balanced_musical_mix_passes_all_checks(self) -> None:
        report = evaluate_audio_release_gate(self.clean_mix_path, profile="master")
        self.assertTrue(report["ok"], msg=f"Clean mix failed unexpectedly: {report['failures']}")
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(len(report["checks"]), 10)
        self.assertEqual(report["failed_checks"], [])
        for chk in report["checks"]:
            self.assertTrue(chk["ok"], msg=f"Check #{chk['id']} failed: {chk['reasons']}")

        # Also passes with explicit reference + vocal/backing stems
        full_report = evaluate_audio_release_gate(
            self.clean_mix_path,
            reference_path=self.clean_mix_path,
            vocal_stem_path=self.clean_vocal_path,
            backing_stem_path=self.clean_backing_path,
            profile="master",
            expected_duration_s=12.0,
        )
        self.assertTrue(full_report["ok"], msg=f"Full stem+ref evaluation failed: {full_report['failures']}")

        # Premaster profile (-16.5 LUFS, >= 11.5 dB crest, <= -1.0 dBTP)
        premaster_gain = 10.0 ** ((-16.5 - (-13.0)) / 20.0)
        pre_path = self._write_wav("clean_premaster.wav", self.clean_mix * premaster_gain, self.sr)
        pre_report = evaluate_audio_release_gate(pre_path, profile="premaster")
        self.assertTrue(pre_report["ok"], msg=f"Clean premaster failed: {pre_report['failures']}")

    def test_02_sample_rate_mismatch_and_duration_truncation_fail_check_1(self) -> None:
        # 48 kHz header vs 44.1 kHz reference -> detuning mismatch
        sr48_path = self._write_wav("mismatch_48k.wav", self.clean_mix, 48000)
        rep_sr = evaluate_audio_release_gate(sr48_path, reference_path=self.clean_mix_path, profile="master")
        self.assertFalse(rep_sr["ok"])
        self.assertIn(1, rep_sr["failed_checks"])
        self.assertFalse(rep_sr["checks_by_name"]["sample_rate_and_duration"]["ok"])

        # Expected duration mismatch (> ±2.5s)
        rep_dur = evaluate_audio_release_gate(self.clean_mix_path, expected_duration_s=18.0, profile="master")
        self.assertFalse(rep_dur["ok"])
        self.assertIn(1, rep_dur["failed_checks"])

    def test_03_mid_song_minus_70db_mute_blackout_fails_check_2(self) -> None:
        muted = self.clean_mix.copy()
        s0, s1 = int(4.0 * self.sr), int(7.0 * self.sr)  # 3.0s mute inside [10%..88%]
        # Scale down to ~ -70 dBFS inside blackout window
        muted[s0:s1] *= 10.0 ** (-58.0 / 20.0)
        mute_path = self._write_wav("mid_mute_blackout.wav", muted, self.sr)

        rep = evaluate_audio_release_gate(mute_path, reference_path=self.clean_mix_path, profile="master")
        self.assertFalse(rep["ok"])
        self.assertIn(2, rep["failed_checks"])
        c2 = rep["checks_by_name"]["silence_and_automation_mutes"]
        self.assertFalse(c2["ok"])
        self.assertGreaterEqual(len(c2["metrics"]["mid_song_blackouts"]), 1)

        # When --reference also contains the same silence breakdown, check #2 passes
        rep_matched = evaluate_audio_release_gate(mute_path, reference_path=mute_path, profile="master")
        self.assertTrue(rep_matched["checks_by_name"]["silence_and_automation_mutes"]["ok"])

    def test_04_hard_clipping_click_spike_and_nan_fail_check_3(self) -> None:
        # Sub-case A: Hard digital full-scale clipping (>= 3 consecutive full-scale samples)
        clipped = np.clip(self.clean_mix * 3.2, -1.0, 1.0)
        clip_path = self._write_wav("hard_clipped.wav", clipped, self.sr)
        rep_clip = evaluate_audio_release_gate(clip_path, profile="master")
        self.assertFalse(rep_clip["ok"])
        self.assertIn(3, rep_clip["failed_checks"])
        self.assertGreater(rep_clip["checks_by_name"]["clicks_clipping_and_true_peak"]["metrics"]["clipped_runs_ge3"], 0)

        # Sub-case B: Injected single-sample discontinuity click spike well below True Peak ceiling
        clicked = self.clean_mix.copy()
        spike_idx = int(5.23 * self.sr)
        clicked[spike_idx, 0] += 0.35
        click_path = self._write_wav("single_click.wav", clicked, self.sr)
        rep_click = evaluate_audio_release_gate(click_path, profile="master")
        self.assertFalse(rep_click["ok"])
        self.assertIn(3, rep_click["failed_checks"])
        self.assertGreaterEqual(
            rep_click["checks_by_name"]["clicks_clipping_and_true_peak"]["metrics"]["click_count"], 1
        )

        # Sub-case C: Injected NaN sample in FLOAT wav
        nan_audio = self.clean_mix.copy()
        nan_audio[int(3.0 * self.sr), 1] = np.nan
        nan_path = self._write_wav("nan_sample.wav", nan_audio, self.sr, subtype="FLOAT")
        rep_nan = evaluate_audio_release_gate(nan_path, profile="master")
        self.assertFalse(rep_nan["ok"])
        self.assertIn(3, rep_nan["failed_checks"])
        self.assertEqual(
            rep_nan["checks_by_name"]["clicks_clipping_and_true_peak"]["metrics"]["non_finite_samples"], 1
        )

    def test_05_sausage_crushed_crest_fails_check_4(self) -> None:
        # Brickwall soft-clipper crushing crest factor < 6 dB while staying below -0.5 dBTP
        crushed = np.tanh(self.clean_mix * 8.0) * 0.42
        crush_path = self._write_wav("sausage_crushed.wav", crushed, self.sr)
        rep = evaluate_audio_release_gate(crush_path, profile="master")
        self.assertFalse(rep["ok"])
        self.assertIn(4, rep["failed_checks"])
        self.assertFalse(rep["checks_by_name"]["loudness_and_crest"]["ok"])

    def test_06_sudden_plus_10db_unreferenced_step_jump_fails_check_5(self) -> None:
        jumped = self.clean_mix.copy()
        jump_sample = int(6.0 * self.sr)
        ramp = int(0.015 * self.sr)
        # Drop first half by -10 dB and smoothly ramp up to 0 dB across 30ms so peak stays <= -1.5 dBTP
        # and click check #3 stays clean (0 clicks), cleanly isolating sudden volume jump check #5.
        low_g = 10.0 ** (-10.0 / 20.0)
        gain_env = np.ones(len(jumped), dtype=np.float64)
        gain_env[: jump_sample - ramp] = low_g
        t_ramp = np.linspace(0.0, np.pi, 2 * ramp, dtype=np.float64)
        gain_env[jump_sample - ramp : jump_sample + ramp] = low_g + (1.0 - low_g) * 0.5 * (1.0 - np.cos(t_ramp))
        jumped *= gain_env[:, None]
        jump_path = self._write_wav("sudden_jump_10db.wav", jumped, self.sr)

        rep_no_ref = evaluate_audio_release_gate(jump_path, profile="master")
        self.assertFalse(rep_no_ref["ok"])
        self.assertNotIn(3, rep_no_ref["failed_checks"])
        self.assertIn(5, rep_no_ref["failed_checks"])
        self.assertFalse(rep_no_ref["checks_by_name"]["sudden_volume_jumps"]["ok"])

        # Fails against flat clean reference as well
        rep_vs_clean_ref = evaluate_audio_release_gate(
            jump_path, reference_path=self.clean_mix_path, profile="master"
        )
        self.assertIn(5, rep_vs_clean_ref["failed_checks"])

        # Passes check #5 when --reference has the matching +10 dB musical drop
        rep_matched_ref = evaluate_audio_release_gate(jump_path, reference_path=jump_path, profile="master")
        self.assertTrue(rep_matched_ref["checks_by_name"]["sudden_volume_jumps"]["ok"])

    def test_07_extreme_300hz_mud_and_missing_sub_fail_check_6(self) -> None:
        # Sub-case A: Extreme 300 Hz mud boom (+12 dB low-mid resonance overpowering 500-2000 Hz)
        n = len(self.clean_mix)
        t = np.arange(n, dtype=np.float64) / float(self.sr)
        env = _smooth_song_envelope(n, self.sr)
        mud_boom = 0.34 * env * np.sin(2.0 * np.pi * 310.0 * t)
        muddy = self.clean_mix * 0.35 + np.column_stack([mud_boom, mud_boom])
        mud_path = self._write_wav("extreme_300hz_mud.wav", muddy, self.sr)

        rep_mud = evaluate_audio_release_gate(mud_path, profile="master")
        self.assertFalse(rep_mud["ok"])
        self.assertIn(6, rep_mud["failed_checks"])
        self.assertFalse(rep_mud["checks_by_name"]["tonal_balance_corridor"]["ok"])

        # Sub-case B: Missing < 120 Hz sub-bass foundation (steep 220 Hz high-pass filter)
        sos_hp = butter(6, 220.0, btype="highpass", fs=self.sr, output="sos")
        thin_mix = sosfilt(sos_hp, self.clean_mix, axis=0)
        thin_path = self._write_wav("missing_sub_120hz.wav", thin_mix, self.sr)

        rep_thin = evaluate_audio_release_gate(thin_path, profile="master")
        self.assertFalse(rep_thin["ok"])
        self.assertIn(6, rep_thin["failed_checks"])

        # Sub-case C: High-band (7-14 kHz) static hiss burst
        rng = np.random.default_rng(99)
        sos_hiss = butter(4, [7500.0, 13500.0], btype="bandpass", fs=self.sr, output="sos")
        hiss_sig = sosfilt(sos_hiss, rng.standard_normal(n)) * 0.42
        hissy = self.clean_mix.copy()
        h0, h1 = int(4.0 * self.sr), int(5.0 * self.sr)
        hissy[h0:h1, 0] += hiss_sig[h0:h1]
        hissy[h0:h1, 1] += hiss_sig[h0:h1]
        hiss_path = self._write_wav("static_hiss_burst.wav", hissy, self.sr)
        rep_hiss = evaluate_audio_release_gate(hiss_path, profile="master")
        self.assertFalse(rep_hiss["ok"])
        self.assertIn(6, rep_hiss["failed_checks"])

    def test_08_injected_28hz_compressor_warble_am_flutter_fails_check_7(self) -> None:
        n = len(self.clean_mix)
        t = np.arange(n, dtype=np.float64) / float(self.sr)
        env = _smooth_song_envelope(n, self.sr)
        # Sustained vocal-range note (440 Hz + harmonics) with 28 Hz fast-release AM warble flutter
        am_flutter = 1.0 + 0.38 * np.sin(2.0 * np.pi * 28.0 * t)
        warble_note = (
            am_flutter
            * env
            * (0.22 * np.sin(2.0 * np.pi * 440.0 * t) + 0.08 * np.sin(2.0 * np.pi * 880.0 * t))
        )
        warbled_mix = self.clean_mix * 0.45 + np.column_stack([warble_note, warble_note])
        warble_path = self._write_wav("compressor_warble_28hz.wav", warbled_mix, self.sr)

        rep = evaluate_audio_release_gate(warble_path, profile="master")
        self.assertFalse(rep["ok"])
        self.assertIn(7, rep["failed_checks"])
        c7 = rep["checks_by_name"]["compressor_warble_flutter"]
        self.assertFalse(c7["ok"])
        self.assertGreaterEqual(c7["metrics"]["max_modulation_index"], 0.16)

    def test_09_out_of_phase_stereo_fails_check_8(self) -> None:
        out_of_phase = self.clean_mix.copy()
        out_of_phase[:, 1] = -out_of_phase[:, 0]
        oop_path = self._write_wav("out_of_phase_lr.wav", out_of_phase, self.sr)

        rep = evaluate_audio_release_gate(oop_path, profile="master")
        self.assertFalse(rep["ok"])
        self.assertIn(8, rep["failed_checks"])
        c8 = rep["checks_by_name"]["stereo_phase_and_mono_compat"]
        self.assertFalse(c8["ok"])
        self.assertLess(c8["metrics"]["lr_correlation"], 0.0)
        self.assertGreater(c8["metrics"]["mono_folddown_loss_db"], 3.0)

    def test_10_bare_acapella_dropout_and_hard_chopped_ending_fail_checks_9_and_10(self) -> None:
        # Check #9: Bare-acapella dropout (vocal singing at full level while backing drops to -60 dBFS for 4s)
        vox_full = self.clean_vocal.copy()
        n = len(vox_full)
        s0, s1 = int(3.5 * self.sr), int(7.5 * self.sr)
        t_drop = np.arange(s1 - s0, dtype=np.float64) / float(self.sr)
        sustained_vox = 0.16 * (
            0.7 * np.sin(2.0 * np.pi * 440.0 * t_drop) + 0.3 * np.sin(2.0 * np.pi * 880.0 * t_drop)
        )
        vox_full[s0:s1, 0] = sustained_vox
        vox_full[s0:s1, 1] = sustained_vox

        back_drop = self.clean_backing.copy()
        # Attenuate backing in [3.5s..7.5s] (4.0s span) to ~ -60 dBFS
        back_drop[s0:s1] *= 10.0 ** (-48.0 / 20.0)
        mix_drop = vox_full + back_drop

        vox_p = self._write_wav("acapella_vox.wav", vox_full, self.sr)
        back_p = self._write_wav("acapella_back_drop.wav", back_drop, self.sr)
        mix_p = self._write_wav("acapella_mix_drop.wav", mix_drop, self.sr)

        rep_9 = evaluate_audio_release_gate(
            mix_p,
            reference_path=self.clean_mix_path,
            vocal_stem_path=vox_p,
            backing_stem_path=back_p,
            profile="master",
        )
        self.assertFalse(rep_9["ok"])
        self.assertIn(9, rep_9["failed_checks"])
        c9 = rep_9["checks_by_name"]["vocal_snr_and_anti_acapella"]
        self.assertFalse(c9["ok"])
        self.assertGreaterEqual(len(c9["metrics"]["bare_acapella_dropouts"]), 1)

        # Check #9 Sub-case B: Buried vocal (< -9 dB relative to backing across active vocal windows)
        buried_vox = self.clean_vocal * (10.0 ** (-14.0 / 20.0))
        buried_vox_p = self._write_wav("buried_vox.wav", buried_vox, self.sr)
        buried_mix_p = self._write_wav("buried_mix.wav", buried_vox + self.clean_backing, self.sr)
        rep_buried = evaluate_audio_release_gate(
            buried_mix_p,
            vocal_stem_path=buried_vox_p,
            backing_stem_path=self.clean_backing_path,
            profile="master",
        )
        self.assertFalse(rep_buried["ok"])
        self.assertIn(9, rep_buried["failed_checks"])

        # Check #10: Hard-chopped -12 dBFS ending in the final 100 ms
        chopped = self.clean_mix[: int(9.5 * self.sr)].copy()
        tail_n = int(0.25 * self.sr)
        t_tail = np.arange(tail_n, dtype=np.float64) / float(self.sr)
        # -12 dBFS RMS stereo chord abruptly cut off at EOF (RMS = 0.251 -> -12.0 dBFS > -22 dBFS)
        rms_target = 10.0 ** (-12.0 / 20.0)
        hard_tail = rms_target * np.sqrt(2.0) * np.sin(2.0 * np.pi * 330.0 * t_tail)
        chopped[-tail_n:, 0] = hard_tail
        chopped[-tail_n:, 1] = hard_tail
        chop_p = self._write_wav("hard_chopped_minus12dbfs.wav", chopped, self.sr)

        rep_10 = evaluate_audio_release_gate(
            chop_p,
            reference_path=self.clean_mix_path,
            expected_duration_s=9.5,
            profile="master",
        )
        self.assertFalse(rep_10["ok"])
        self.assertIn(10, rep_10["failed_checks"])
        c10 = rep_10["checks_by_name"]["intro_outro_envelope"]
        self.assertFalse(c10["ok"])
        self.assertGreater(c10["metrics"]["final_100ms_dbfs"], -22.0)

    def test_11_cli_json_and_exit_codes(self) -> None:
        buf_pass = io.StringIO()
        with redirect_stdout(buf_pass):
            rc_pass = release_gate_cli([str(self.clean_mix_path), "--profile", "master", "--json"])
        self.assertEqual(rc_pass, 0)
        parsed_pass = json.loads(buf_pass.getvalue())
        self.assertTrue(parsed_pass["ok"])
        self.assertEqual(parsed_pass["status"], "PASS")

        oop = self.clean_mix.copy()
        oop[:, 1] = -oop[:, 0]
        oop_path = self._write_wav("cli_fail_oop.wav", oop, self.sr)
        buf_fail = io.StringIO()
        with redirect_stdout(buf_fail):
            rc_fail = release_gate_cli([str(oop_path), "--profile", "master", "--json"])
        self.assertEqual(rc_fail, 1)
        parsed_fail = json.loads(buf_fail.getvalue())
        self.assertFalse(parsed_fail["ok"])
        self.assertIn(8, parsed_fail["failed_checks"])

        # Real CLI subprocess execution test (human report + exit code 0)
        proc = subprocess.run(
            [sys.executable, "-m", "hypnomix.ears.release_gate", str(self.clean_mix_path), "--profile", "master"],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("Audio Release Gate [PASS]", proc.stdout)


if __name__ == "__main__":
    unittest.main()
