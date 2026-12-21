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

    def test_06_sudden_plus_10db_step_is_listen_without_reference_and_fails_check_5_with_one(self) -> None:
        # Changed with the listen/advisory contract: without a reference a level jump cannot be told
        # from a planned build, so it becomes a listen note (check #5 advisory), not a failure.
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
        self.assertNotIn(3, rep_no_ref["failed_checks"])
        self.assertNotIn(5, rep_no_ref["failed_checks"])
        c5 = rep_no_ref["checks_by_name"]["sudden_volume_jumps"]
        self.assertFalse(c5["ok"])
        self.assertTrue(c5["advisory"])
        self.assertFalse(any(f.startswith("[#5 ") for f in rep_no_ref["failures"]))
        jumps = [it for it in rep_no_ref["listen"] if it["id"] == 5]
        self.assertEqual(len(jumps), 1)
        self.assertAlmostEqual(jumps[0]["time_s"], 6.0, delta=1.0)

        # Fails (hard) against the flat clean reference
        rep_vs_clean_ref = evaluate_audio_release_gate(
            jump_path, reference_path=self.clean_mix_path, profile="master"
        )
        self.assertIn(5, rep_vs_clean_ref["failed_checks"])
        self.assertFalse(rep_vs_clean_ref["checks_by_name"]["sudden_volume_jumps"]["advisory"])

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

    def test_08_28hz_compressor_warble_is_listen_without_reference_and_fails_check_7_with_one(self) -> None:
        # Changed with the new detector: a compressor/limiter warble moves the gain of the whole mix, so it
        # shows up as the same 28 Hz modulation on every partial; the AM is applied to the whole mix (the old
        # test added one warbling note on top of the clean mix, which music itself also does by beating).
        # Without a reference the finding is a listen note; with the clean reference it is a hard failure.
        n = len(self.clean_mix)
        t = np.arange(n, dtype=np.float64) / float(self.sr)
        am_flutter = 1.0 + 0.32 * np.sin(2.0 * np.pi * 28.0 * t)
        warbled_mix = self.clean_mix * 0.8 * am_flutter[:, None]
        warble_path = self._write_wav("compressor_warble_28hz.wav", warbled_mix, self.sr)

        rep = evaluate_audio_release_gate(warble_path, profile="master")
        self.assertTrue(rep["ok"], msg=rep["failures"])
        self.assertNotIn(7, rep["failed_checks"])
        c7 = rep["checks_by_name"]["compressor_warble_flutter"]
        self.assertFalse(c7["ok"])
        self.assertTrue(c7["advisory"])
        self.assertGreaterEqual(c7["metrics"]["max_modulation_index"], 0.2)
        self.assertAlmostEqual(c7["metrics"]["worst_mod_freq_hz"], 28.0, delta=2.0)
        self.assertTrue(any(it["id"] == 7 for it in rep["listen"]))

        rep_ref = evaluate_audio_release_gate(warble_path, reference_path=self.clean_mix_path, profile="master")
        self.assertIn(7, rep_ref["failed_checks"])
        self.assertFalse(rep_ref["checks_by_name"]["compressor_warble_flutter"]["advisory"])

        # The clean mix's own partials beat against each other but share no modulation: no finding at all
        clean = evaluate_audio_release_gate(self.clean_mix_path, profile="master")
        self.assertTrue(clean["checks_by_name"]["compressor_warble_flutter"]["ok"])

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
            text=True, encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertIn("Audio Release Gate [PASS]", proc.stdout)

    # ------------------------------------------------------------------------------------------
    # Report contract and injected faults (synthetic audio only)
    # ------------------------------------------------------------------------------------------

    def _gain_step(self, start_s: float, end_s: float, gain: float, base: float = 1.0) -> np.ndarray:
        n = len(self.clean_mix)
        g = np.full(n, base, dtype=np.float64)
        s0, s1 = int(start_s * self.sr), int(end_s * self.sr)
        r = int(0.01 * self.sr)
        g[s0:s1] = base * gain
        g[s0 : s0 + r] = np.linspace(base, base * gain, r)
        g[s1 - r : s1] = np.linspace(base * gain, base, r)
        return self.clean_mix * g[:, None]

    def _peaking_eq(self, f0: float, gain_db: float, q: float = 1.0) -> np.ndarray:
        a_gain = 10.0 ** (gain_db / 40.0)
        w0 = 2.0 * np.pi * f0 / self.sr
        alpha = np.sin(w0) / (2.0 * q)
        b = np.array([1.0 + alpha * a_gain, -2.0 * np.cos(w0), 1.0 - alpha * a_gain])
        a = np.array([1.0 + alpha / a_gain, -2.0 * np.cos(w0), 1.0 - alpha / a_gain])
        sos = np.concatenate([b / a[0], a / a[0]])[None, :]
        return sosfilt(sos, self.clean_mix, axis=0)

    def test_12_report_contract_fields(self) -> None:
        names = [
            "sample_rate_and_duration", "silence_and_automation_mutes", "clicks_clipping_and_true_peak",
            "loudness_and_crest", "sudden_volume_jumps", "tonal_balance_corridor", "compressor_warble_flutter",
            "stereo_phase_and_mono_compat", "vocal_snr_and_anti_acapella", "intro_outro_envelope",
        ]
        rep = evaluate_audio_release_gate(self.clean_mix_path, profile="master")
        self.assertIs(rep["full_gate"], True)
        self.assertEqual(rep["checks_run"], names)
        self.assertEqual([c["name"] for c in rep["checks"]], names)
        self.assertEqual(rep["listen"], [])
        for key in ("sr", "channels", "frames", "duration_s", "integrated_lufs", "sample_peak_dbfs", "true_peak_dbtp",
                    "crest_factor_db", "low_end_crest_db", "lr_correlation", "lr_correlation_below_150hz",
                    "mono_folddown_loss_db"):
            self.assertIn(key, rep["metrics"])
        for c in rep["checks"]:
            self.assertIsInstance(c["advisory"], bool)
            self.assertIsInstance(c["listen"], list)
        # No reference: the jump, warble and estimated-vocal checks can only advise
        by_name = rep["checks_by_name"]
        self.assertTrue(by_name["sudden_volume_jumps"]["advisory"])
        self.assertTrue(by_name["compressor_warble_flutter"]["advisory"])
        self.assertTrue(by_name["vocal_snr_and_anti_acapella"]["advisory"])
        self.assertFalse(by_name["clicks_clipping_and_true_peak"]["advisory"])
        rep_ref = evaluate_audio_release_gate(self.clean_mix_path, reference_path=self.clean_mix_path, profile="master")
        self.assertTrue(rep_ref["ok"], msg=rep_ref["failures"])
        self.assertFalse(rep_ref["checks_by_name"]["sudden_volume_jumps"]["advisory"])
        self.assertFalse(rep_ref["checks_by_name"]["compressor_warble_flutter"]["advisory"])

        # Mixed report: hard findings fail the gate; advisory findings only produce listen notes
        quiet_intro = np.concatenate([np.zeros((int(5.0 * self.sr), 2)), self.clean_mix])
        mixed = quiet_intro.copy()
        mixed[:, 1] = -mixed[:, 1]
        mixed_path = self._write_wav("contract_mixed.wav", mixed, self.sr)
        rep_mixed = evaluate_audio_release_gate(mixed_path, profile="master")
        self.assertFalse(rep_mixed["ok"])
        self.assertIn(8, rep_mixed["failed_checks"])
        self.assertNotIn(2, rep_mixed["failed_checks"])
        c2 = rep_mixed["checks_by_name"]["silence_and_automation_mutes"]
        self.assertFalse(c2["ok"])
        self.assertTrue(c2["advisory"])
        self.assertTrue(all(not f.startswith("[#2 ") for f in rep_mixed["failures"]))
        self.assertTrue(any(f.startswith("[#8 ") for f in rep_mixed["failures"]))
        self.assertLessEqual(len(rep_mixed["listen"]), 8)
        for item in rep_mixed["listen"]:
            self.assertEqual(set(item), {"check", "id", "time_s", "note"})
            self.assertIn(item["check"], names)
            self.assertEqual(names[item["id"] - 1], item["check"])
            self.assertIsInstance(item["note"], str)
            self.assertTrue(item["time_s"] is None or isinstance(item["time_s"], float))
        intro = [it for it in rep_mixed["listen"] if it["id"] == 2]
        self.assertEqual(len(intro), 1)
        self.assertEqual(intro[0]["time_s"], 0.0)
        # The same long quiet intro is a hard failure against a reference that starts on time
        intro_path = self._write_wav("contract_quiet_intro.wav", quiet_intro, self.sr)
        rep_intro_ref = evaluate_audio_release_gate(intro_path, reference_path=self.clean_mix_path, profile="remix")
        self.assertIn(2, rep_intro_ref["failed_checks"])
        human = subprocess.run(
            [sys.executable, "-m", "hypnomix.ears.release_gate", str(intro_path)],
            cwd=str(Path(__file__).resolve().parents[1]), capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(human.returncode, 0, msg=human.stdout + human.stderr)
        self.assertIn("[LISTEN] #02", human.stdout)
        self.assertIn("Listen for:", human.stdout)

    def test_13_injected_boost_into_hard_clip_fails_check_3(self) -> None:
        clipped = np.clip(self.clean_mix * 10.0 ** (4.0 / 20.0), -1.0, 1.0)
        rep = evaluate_audio_release_gate(self._write_wav("inj_a_clip.wav", clipped, self.sr), profile="master")
        self.assertIn(3, rep["failed_checks"])
        self.assertGreater(rep["checks_by_name"]["clicks_clipping_and_true_peak"]["metrics"]["clipped_runs_ge3"], 0)

    def test_14_injected_1p5s_digital_mute_fails_check_2_without_reference(self) -> None:
        muted = self.clean_mix.copy()
        s0 = int(5.03 * self.sr)  # off the analysis grid on purpose
        muted[s0 : s0 + int(1.5 * self.sr)] = 0.0
        rep = evaluate_audio_release_gate(self._write_wav("inj_b_mute.wav", muted, self.sr), profile="master")
        self.assertIn(2, rep["failed_checks"])
        spans = rep["checks_by_name"]["silence_and_automation_mutes"]["metrics"]["mid_song_blackouts"]
        self.assertEqual(len(spans), 1)
        self.assertAlmostEqual(spans[0]["start_s"], 5.03, delta=0.05)

    def test_15_injected_single_sample_spikes_fail_check_3_but_waveform_edges_do_not(self) -> None:
        spiky = self.clean_mix.copy()
        n = len(spiky)
        pos = np.sort(np.random.default_rng(5).integers(int(0.15 * n), int(0.85 * n), 10))
        spiky[pos, :] += 0.5
        rep = evaluate_audio_release_gate(self._write_wav("inj_c_spikes.wav", spiky, self.sr), profile="master")
        self.assertIn(3, rep["failed_checks"])
        self.assertEqual(rep["checks_by_name"]["clicks_clipping_and_true_peak"]["metrics"]["click_count"], 10)

        # A raw (non-band-limited) sawtooth resets in one sample every cycle: a step, not a click.
        t = np.arange(n, dtype=np.float64) / float(self.sr)
        saw = 0.12 * (2.0 * ((37.0 * t) % 1.0) - 1.0)
        env = _smooth_song_envelope(n, self.sr)
        with_saw = self.clean_mix * 0.8 + (saw * env)[:, None]
        rep_saw = evaluate_audio_release_gate(self._write_wav("saw_edges.wav", with_saw, self.sr), profile="master")
        c3 = rep_saw["checks_by_name"]["clicks_clipping_and_true_peak"]
        self.assertEqual(c3["metrics"]["click_count"], 0, msg=c3["reasons"])

    def test_16_injected_right_channel_polarity_flip_fails_check_8(self) -> None:
        flipped = self.clean_mix.copy()
        flipped[:, 1] = -flipped[:, 1]
        rep = evaluate_audio_release_gate(self._write_wav("inj_d_polarity.wav", flipped, self.sr), profile="master")
        self.assertIn(8, rep["failed_checks"])
        self.assertLess(rep["checks_by_name"]["stereo_phase_and_mono_compat"]["metrics"]["lr_correlation"], 0.0)

    def test_17_injected_peaking_eq_boosts_fail_check_6_against_reference(self) -> None:
        # Scaled down so the boost cannot trip the true-peak ceiling: this isolates check #6.
        harsh = self._peaking_eq(3500.0, 8.0) * 0.6
        muddy = self._peaking_eq(350.0, 7.0) * 0.6
        ref = self._write_wav("inj_ef_ref.wav", self.clean_mix * 0.6, self.sr)
        for label, audio, band in (("e", harsh, "harshness_2500_5500"), ("f", muddy, "low_mid_mud_250_500")):
            path = self._write_wav(f"inj_{label}_eq.wav", audio, self.sr)
            rep = evaluate_audio_release_gate(path, reference_path=ref, profile="master")
            self.assertIn(6, rep["failed_checks"], msg=label)
            self.assertNotIn(3, rep["failed_checks"], msg=label)
            dev = rep["checks_by_name"]["tonal_balance_corridor"]["metrics"]["deviation_vs_reference_db"]
            self.assertGreater(dev[band], 3.0, msg=label)
        # A remix may change its tone on purpose: the move vs the reference is a listen note there
        # (the +7 dB low-mid boost still fails the remix, through the absolute mud ceiling)
        rep_remix = evaluate_audio_release_gate(
            self._write_wav("inj_e_eq_remix.wav", harsh, self.sr), reference_path=ref, profile="remix"
        )
        self.assertNotIn(6, rep_remix["failed_checks"])
        self.assertTrue(any(it["id"] == 6 for it in rep_remix["listen"]))
        # +7 dB of low-mid boost on this already warm mix also leaves the no-reference corridor
        rep_mud = evaluate_audio_release_gate(self._write_wav("inj_f_eq_noref.wav", muddy, self.sr), profile="master")
        self.assertIn(6, rep_mud["failed_checks"])

    def test_18_injected_6db_gain_step_fails_check_5_with_reference_and_is_listen_without(self) -> None:
        stepped = self._gain_step(4.3, 8.3, 2.0, base=0.5)
        step_path = self._write_wav("inj_g_step.wav", stepped, self.sr)
        ref = self._write_wav("inj_g_ref.wav", self.clean_mix * 0.5, self.sr)

        rep_ref = evaluate_audio_release_gate(step_path, reference_path=ref, profile="master")
        self.assertIn(5, rep_ref["failed_checks"])
        jumps = rep_ref["checks_by_name"]["sudden_volume_jumps"]["metrics"]["flagged_jumps"]
        self.assertTrue(any(abs(j["time_s"] - 4.3) <= 1.0 and j["jump_db"] > 4.5 for j in jumps), msg=jumps)
        self.assertTrue(any(abs(j["time_s"] - 8.3) <= 1.0 and j["jump_db"] < -4.5 for j in jumps), msg=jumps)

        rep = evaluate_audio_release_gate(step_path, profile="master")
        self.assertNotIn(5, rep["failed_checks"])
        notes = [it for it in rep["listen"] if it["id"] == 5]
        self.assertEqual(len(notes), 1)
        self.assertAlmostEqual(notes[0]["time_s"], 4.3, delta=1.0)

        self_ref = evaluate_audio_release_gate(step_path, reference_path=step_path, profile="master")
        self.assertTrue(self_ref["checks_by_name"]["sudden_volume_jumps"]["ok"])

    def test_19_injected_30hz_gain_pumping_burst_is_listen_without_reference_and_hard_with_one(self) -> None:
        pumped = self.clean_mix.copy()
        s0, m = int(7.3 * self.sr), int(0.3 * self.sr)
        tt = np.arange(m, dtype=np.float64) / float(self.sr)
        gain_db = -6.0 * (0.5 - 0.5 * np.cos(2.0 * np.pi * 30.0 * tt))
        pumped[s0 : s0 + m] *= (10.0 ** (gain_db / 20.0))[:, None]
        path = self._write_wav("inj_h_pumping.wav", pumped, self.sr)

        rep = evaluate_audio_release_gate(path, profile="master")
        self.assertTrue(rep["ok"], msg=rep["failures"])
        notes = [it for it in rep["listen"] if it["id"] == 7]
        self.assertEqual(len(notes), 1)
        self.assertAlmostEqual(notes[0]["time_s"], 7.45, delta=0.4)

        rep_ref = evaluate_audio_release_gate(path, reference_path=self.clean_mix_path, profile="master")
        self.assertIn(7, rep_ref["failed_checks"])

    def test_20_musical_build_without_reference_is_listen_not_failure(self) -> None:
        # Quiet backing for the first bar, then the vocal and the full band come in on the downbeat.
        n = len(self.clean_mix)
        s = int(3.0 * self.sr)
        r = int(0.01 * self.sr)
        back_gain = np.ones(n)
        back_gain[: s - r] = 10.0 ** (-12.0 / 20.0)
        back_gain[s - r : s] = np.linspace(10.0 ** (-12.0 / 20.0), 1.0, r)
        vox_gain = np.zeros(n)
        vox_gain[s:] = 1.0
        build = self.clean_backing * back_gain[:, None] + self.clean_vocal * vox_gain[:, None]
        rep = evaluate_audio_release_gate(self._write_wav("musical_build.wav", build, self.sr), profile="master")
        self.assertTrue(rep["ok"], msg=rep["failures"])
        self.assertEqual(rep["failed_checks"], [])
        self.assertEqual(rep["failures"], [])
        c5 = rep["checks_by_name"]["sudden_volume_jumps"]
        self.assertFalse(c5["ok"])
        self.assertTrue(c5["advisory"])
        notes = [it for it in rep["listen"] if it["id"] == 5]
        self.assertEqual(len(notes), 1)
        self.assertAlmostEqual(notes[0]["time_s"], 3.0, delta=1.0)

        # A staircase of four +6 dB steps: still no failure, and one check never floods the listen list
        stairs = np.ones(n) * 10.0 ** (-24.0 / 20.0)
        for k, t0 in enumerate((2.5, 4.5, 6.5, 8.5)):
            stairs[int(t0 * self.sr):] = 10.0 ** ((-24.0 + 6.0 * (k + 1)) / 20.0)
        stairs = np.convolve(stairs, np.ones(r) / r, mode="same")
        rep_stairs = evaluate_audio_release_gate(
            self._write_wav("staircase.wav", self.clean_mix * stairs[:, None], self.sr), profile="master"
        )
        self.assertNotIn(5, rep_stairs["failed_checks"])
        notes = [it for it in rep_stairs["listen"] if it["id"] == 5]
        self.assertGreaterEqual(len(notes), 2)
        self.assertLessEqual(len(notes), 3)
        self.assertLessEqual(len(rep_stairs["listen"]), 8)


class ReleaseGateEdgeFiles(unittest.TestCase):
    """2.1.2 ratchet: each of these failed on the 2.1.1 gate."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="test_release_gate_edges_")
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _wav(self, name, x, sr=48000):
        p = self.dir / name
        sf.write(str(p), x, sr, subtype="FLOAT")
        return str(p)

    def test_six_and_eight_channel_files_get_a_report_not_a_crash(self):
        rng = np.random.default_rng(1)
        for ch in (6, 8):
            rep = evaluate_audio_release_gate(self._wav(f"surround{ch}.wav", (rng.standard_normal((48000 * 5, ch)) * 0.1).astype("float32")))
            self.assertIn("ok", rep)
            self.assertEqual(rep["metrics"]["channels"], ch)

    def test_an_empty_file_is_reported_as_empty(self):
        for shape in ((0, 2), (0,)):
            rep = evaluate_audio_release_gate(self._wav("empty.wav", np.zeros(shape, dtype="float32")))
            self.assertFalse(rep["ok"])
            self.assertIn(1, rep["failed_checks"])

    def test_short_clip_loudness_is_k_weighted(self):
        import pyloudnorm as pyln
        from hypnomix.ears import release_gate as RG
        sr = 48000
        t = np.arange(int(0.41 * sr)) / sr
        x = (0.3 * np.sin(2 * np.pi * 60 * t) + 0.1 * np.sin(2 * np.pi * 3000 * t)).astype("float32")
        x = np.stack([x, x], axis=1)
        want = pyln.Meter(sr).integrated_loudness(x.astype("float64"))
        got = RG._integrated_lufs(RG._Track(x, sr))
        self.assertAlmostEqual(got, want, delta=0.2)

    def test_one_check_never_fills_the_whole_listen_list(self):
        sr = 48000
        t = np.arange(60 * sr) / sr
        x = 0.2 * np.sin(2 * np.pi * 1000 * t) * (1 + 0.3 * np.sin(2 * np.pi * 3 * t)) \
            + 0.05 * np.sin(2 * np.pi * 100 * t) * ((t % 4) < 0.5)
        rep = evaluate_audio_release_gate(self._wav("acap.wav", np.stack([x, x], axis=1).astype("float32"), sr))
        from hypnomix.ears.release_gate import PER_CHECK_LISTEN_CAP
        per = {}
        for it in rep["listen"]:
            per[it["id"]] = per.get(it["id"], 0) + 1
        self.assertTrue(all(v <= PER_CHECK_LISTEN_CAP for v in per.values()), per)


class ReleaseGateClicksAtTheEdges(unittest.TestCase):
    """1221 ratchet: a click in the first or last 3 ms of a file was never found (no room for the impulse test)."""

    def _song(self, sr=48000, secs=4.0):
        t = np.arange(int(secs * sr)) / sr
        return 0.2 * np.sin(2 * np.pi * 220 * t)

    def test_a_click_in_the_first_and_last_milliseconds_is_found(self):
        from hypnomix.ears import release_gate as RG
        sr = 48000
        for pos in (1, 5, 48, 100, -2, -6, -48, -100):     # 0.02 ms .. 2 ms from an edge
            x = self._song(sr)
            x[pos] += 0.3
            count, times, _ = RG._detect_clicks(np.stack([x, x], axis=1).astype("float32"), sr)
            self.assertEqual(count, 1, f"click at sample {pos}")
            want = (pos % len(x)) / sr
            self.assertAlmostEqual(times[0], want, delta=0.002)

    def test_a_clean_song_that_starts_and_ends_loud_has_no_click(self):
        from hypnomix.ears import release_gate as RG
        sr = 48000
        t = np.arange(sr) / sr
        rng = np.random.default_rng(7)
        for x in (0.8 * np.sin(2 * np.pi * 6000 * t + 1.0), 0.3 * rng.standard_normal(sr)):
            count, _, _ = RG._detect_clicks(np.stack([x, x], axis=1).astype("float32"), sr)
            self.assertEqual(count, 0)

    def test_the_gate_fails_a_render_with_a_click_at_its_start(self):
        sr = 48000
        x = self._song(sr, 6.0)
        x[24] += 0.3                                         # 0.5 ms in
        with tempfile.TemporaryDirectory(prefix="test_release_gate_edge_click_") as d:
            path = Path(d) / "pop.wav"
            sf.write(str(path), np.stack([x, x], axis=1).astype("float32"), sr, subtype="FLOAT")
            rep = evaluate_audio_release_gate(str(path), profile="remix")
        self.assertIn(3, rep["failed_checks"])


class ReleaseGateCliExitCodes(unittest.TestCase):
    """1221 ratchet: a file the gate could not check exited 1, the same as a mix that failed a check."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="test_release_gate_cli_")
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, argv):
        buf = io.StringIO()
        err = io.StringIO()
        from contextlib import redirect_stderr
        with redirect_stdout(buf), redirect_stderr(err):
            rc = release_gate_cli(argv)
        return rc, buf.getvalue(), err.getvalue()

    def test_a_missing_file_is_an_error_not_a_failed_mix(self):
        rc, out, _ = self._run([str(self.dir / "no such mix.wav"), "--json"])
        self.assertEqual(rc, 2)
        rep = json.loads(out)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["status"], "ERROR")
        self.assertTrue(rep["error"])

    def test_a_file_that_is_not_audio_is_an_error_with_words(self):
        bad = self.dir / "notes.wav"
        bad.write_text("this is not audio\r\n", encoding="utf-8")
        rc, out, err = self._run([str(bad)])
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertIn("could not check", err)

    def test_a_failed_check_still_exits_1(self):
        sr = 48000
        t = np.arange(6 * sr) / sr
        x = 0.3 * np.sin(2 * np.pi * 220 * t)
        path = self.dir / "polarity.wav"
        sf.write(str(path), np.stack([x, -x], axis=1).astype("float32"), sr, subtype="FLOAT")
        rc, out, _ = self._run([str(path), "--json"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out)["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
