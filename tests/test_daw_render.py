"""Tests for hypnomix.app.daw_render (V4 Studio Synth Renderer, LUFS Auto-Blender & STFT Unmasker)."""
from __future__ import annotations

import tempfile
import unittest
import math
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy import signal

from hypnomix.app import daw_remix as DR
from hypnomix.app import daw_render as DREN


def _band_rms_db(audio: np.ndarray, sr: int, f_lo: float, f_hi: float) -> float:
    """Measure RMS energy (dB) of stereo/mono audio within [f_lo, f_hi] Hz."""
    mono = np.mean(audio, axis=1) if audio.ndim == 2 else audio
    nyq = 0.5 * sr
    sos = signal.butter(4, [f_lo / nyq, f_hi / nyq], btype="bandpass", output="sos")
    band = signal.sosfilt(sos, mono.astype(np.float64))
    rms = float(np.sqrt(np.mean(band ** 2)))
    return 20.0 * math.log10(max(1e-12, rms))


def _make_calibrated_host_wav(
    path: Path,
    dur_sec: float,
    target_lufs: float = -18.0,
    sr: int = 48000,
    freqs_hz: tuple[float, ...] = (220.0, 440.0, 1200.0, 2400.0),
) -> float:
    """Write a stereo WAV calibrated via pyloudnorm to exact `target_lufs`."""
    n = int(round(dur_sec * sr))
    t = np.arange(n, dtype=np.float64) / sr
    sig = np.zeros(n, dtype=np.float64)
    for idx, f in enumerate(freqs_hz):
        sig += (1.0 / (1.0 + 0.3 * idx)) * np.sin(2.0 * np.pi * f * t)
    stereo = np.stack([sig, sig], axis=1)
    meter = pyln.Meter(sr)
    cur_lufs = float(meter.integrated_loudness(stereo))
    gain = 10.0 ** ((target_lufs - cur_lufs) / 20.0)
    stereo = np.clip(stereo * gain, -0.95, 0.95)
    sf.write(str(path), stereo.astype(np.float32), sr, subtype="PCM_24")
    return float(meter.integrated_loudness(stereo))


class DawRenderTests(unittest.TestCase):
    def _tmp(self):
        td = tempfile.TemporaryDirectory(prefix="hypnomix-")
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def _setattr(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def _setenv(self, name, value):
        p = mock.patch.dict(os.environ, {name: value})
        p.start()
        self.addCleanup(p.stop)

    def test_render_remix_stems_five_non_silent_lufs_matched_and_peak_safe(self):
        tmp_path = self._tmp()
        """Verify all 5 WAVs are non-silent, LUFS-matched strictly below a -18 LUFS host song,
        never exceed -1.0 dBFS peak, and respect mono-sub / stereo-pad / LPF rules."""
        sr = 48000
        bpm = 140.0
        bars = 12
        sections = [
            {"role": "buildup", "label": "Buildup", "start_bar": 0, "end_bar": 4, "bars": 4, "start_beat": 0.0, "end_beat": 16.0},
            {"role": "drop", "label": "Drop", "start_bar": 4, "end_bar": 12, "bars": 8, "start_beat": 16.0, "end_beat": 48.0},
        ]
        remix = DR.build_remix({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "root": "A",
            "scale": "Minor",
            "bpm": bpm,
            "bars": bars,
            "sections": sections,
        })

        dur_sec = bars * 4.0 * 60.0 / bpm
        host_wav = tmp_path / "host_minus18.wav"
        measured_host = _make_calibrated_host_wav(host_wav, dur_sec=dur_sec, target_lufs=-18.0, sr=sr)
        assert abs(measured_host - (-18.0)) < 0.3

        out_dir = tmp_path / "rendered_stems"
        res = DREN.render_remix_stems(
            remix=remix,
            host_audio_path=str(host_wav),
            out_dir=str(out_dir),
            sr=sr,
        )

        assert res["ok"] is True
        assert Path(res["stem_dir"]) == out_dir
        assert not [f.name for f in out_dir.iterdir() if "dubstep" in f.name or "wobble" in f.name]   # the same files serve every style
        assert abs(res["host_lufs"] - (-18.0)) < 0.5
        assert res["unmasked"] is True
        assert len(res["stems"]) == 5

        meter = pyln.Meter(sr)
        expected_roles = {"drums", "sub_bass", "wobble_bass", "pad", "fx"}
        seen_roles = set()

        for st in res["stems"]:
            role = st["role"]
            seen_roles.add(role)
            wav_path = Path(st["path"])
            assert wav_path.is_file(), f"Missing rendered WAV for {role}"

            data, file_sr = sf.read(str(wav_path), dtype="float64", always_2d=True)
            assert file_sr == sr
            assert data.shape[1] == 2
            assert data.shape[0] >= int(dur_sec * sr) - 16

            peak = float(np.max(np.abs(data)))
            rms = float(np.sqrt(np.mean(data ** 2)))
            assert peak > 0.005, f"Stem {role} appears silent (peak={peak})"
            assert rms > 1e-4, f"Stem {role} RMS too low (rms={rms})"

            peak_dbfs = 20.0 * math.log10(peak)
            assert peak_dbfs <= -1.0, f"Stem {role} exceeded -1.0 dBFS ceiling ({peak_dbfs:.2f} dBFS)"
            assert st["peak_dbfs"] <= -1.0

            # Re-measure integrated LUFS independently via pyloudnorm
            indep_lufs = float(meter.integrated_loudness(data))
            assert math.isfinite(indep_lufs)
            # Every stem must sit strictly below the -18 LUFS host song!
            assert indep_lufs < res["host_lufs"] - 4.0, (
                f"Stem {role} ({indep_lufs:.2f} LUFS) is not strictly below host ({res['host_lufs']:.2f} LUFS)"
            )
            assert st["lufs"] < res["host_lufs"] - 4.0

            if role == "sub_bass":
                # Strictly mono L == R and strictly low-passed (<110 Hz dominates >250 Hz)
                assert np.allclose(data[:, 0], data[:, 1], atol=1e-4)
                sub_db = _band_rms_db(data, sr, 30.0, 110.0)
                hi_db = _band_rms_db(data, sr, 250.0, 4000.0)
                assert sub_db > hi_db + 18.0, f"Sub-bass not cleanly LPF'd: sub={sub_db:.1f} dB, hi={hi_db:.1f} dB"

            if role in ("pad", "wobble_bass"):
                # Genuinely stereo width (L and R differ)
                diff_rms = float(np.sqrt(np.mean((data[:, 0] - data[:, 1]) ** 2)))
                assert diff_rms > 1e-4, f"Expected stereo width on {role}"

        assert seen_roles == expected_roles

    def test_stft_unmasking_reduces_1_to_4khz_pad_energy_when_host_vocal_tone_present(self):
        tmp_path = self._tmp()
        """Verify STFT spectral unmasking reduces 1-4 kHz pad energy when a host vocal/midrange tone is active."""
        sr = 48000
        dur_sec = 4.0
        n = int(sr * dur_sec)
        t = np.arange(n, dtype=np.float64) / sr

        # Rich broadband pad test signal spanning 220 Hz .. 3600 Hz
        pad_l = (
            0.35 * np.sin(2.0 * np.pi * 220.0 * t)
            + 0.30 * np.sin(2.0 * np.pi * 1500.0 * t)
            + 0.25 * np.sin(2.0 * np.pi * 2800.0 * t)
        )
        pad_r = (
            0.35 * np.sin(2.0 * np.pi * 221.0 * t + 0.4)
            + 0.30 * np.sin(2.0 * np.pi * 1504.0 * t + 0.8)
            + 0.25 * np.sin(2.0 * np.pi * 2805.0 * t + 1.1)
        )
        pad_stereo = np.stack([pad_l, pad_r], axis=1)

        # Host vocal/midrange tone active in 1-4 kHz
        host_mid = 0.25 * (np.sin(2.0 * np.pi * 1500.0 * t) + np.sin(2.0 * np.pi * 2800.0 * t))
        host_stereo = np.stack([host_mid, host_mid], axis=1)

        unmasked_pad = DREN.unmask_stem_stft(pad_stereo, host_stereo, sr=sr, max_cut_db=6.0, f_lo=300.0, f_hi=4500.0)

        before_mid_db = _band_rms_db(pad_stereo, sr, 1000.0, 4000.0)
        after_mid_db = _band_rms_db(unmasked_pad, sr, 1000.0, 4000.0)
        reduction_db = before_mid_db - after_mid_db
        assert reduction_db >= 3.0, f"Expected >= 3.0 dB reduction in 1-4 kHz, got {reduction_db:.2f} dB"

        # Low band (<240 Hz) should stay largely intact (< 1.0 dB change)
        before_low_db = _band_rms_db(pad_stereo, sr, 150.0, 240.0)
        after_low_db = _band_rms_db(unmasked_pad, sr, 150.0, 240.0)
        assert abs(before_low_db - after_low_db) < 1.2

        # End-to-end render_remix_stems comparison: pad with host midrange tone vs without host audio
        remix = DR.build_remix({
            "genre": "dubstep",
            "substyle": "melodic_chill",
            "root": "A",
            "scale": "Minor",
            "bpm": 140.0,
            "bars": 8,
        })
        dur_remix = 8 * 4.0 * 60.0 / 140.0
        host_vox = tmp_path / "host_vox_mid.wav"
        _make_calibrated_host_wav(host_vox, dur_sec=dur_remix, target_lufs=-16.0, sr=sr, freqs_hz=(1400.0, 2600.0))

        res_no_host = DREN.render_remix_stems(remix=remix, out_dir=str(tmp_path / "no_host"), sr=sr)
        res_with_host = DREN.render_remix_stems(
            remix=remix, host_audio_path=str(host_vox), out_dir=str(tmp_path / "with_host"), sr=sr
        )
        pad_no_host, _ = sf.read(next(s["path"] for s in res_no_host["stems"] if s["role"] == "pad"), dtype="float64")
        pad_with_host, _ = sf.read(next(s["path"] for s in res_with_host["stems"] if s["role"] == "pad"), dtype="float64")

        e_no_host = _band_rms_db(pad_no_host, sr, 1000.0, 4000.0)
        e_with_host = _band_rms_db(pad_with_host, sr, 1000.0, 4000.0)
        assert e_with_host < e_no_host - 2.0, (
            f"Expected STFT unmasking to cut 1-4 kHz pad energy: no_host={e_no_host:.2f} dB, with_host={e_with_host:.2f} dB"
        )

    def test_enforce_bass_mono_ms_collapses_sub120_side_preserves_highs(self):
        """<120 Hz M/S Bass-Mono removes out-of-phase sub Side energy while keeping >120 Hz stereo width."""
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr

        # Construct a stereo signal with:
        # - 60 Hz inverted (100% Side) sub content -> should be crushed below 120 Hz
        # - 1200 Hz wide stereo (out-of-phase L/R) -> should stay wide
        # - 55 Hz mono Mid content -> should remain untouched
        mid_sub = 0.35 * np.sin(2.0 * np.pi * 55.0 * t)
        side_sub = 0.30 * np.sin(2.0 * np.pi * 60.0 * t)
        side_hi = 0.25 * np.sin(2.0 * np.pi * 1200.0 * t)

        stereo = np.stack([mid_sub + side_sub + side_hi, mid_sub - side_sub - side_hi], axis=1)
        processed = DREN.enforce_bass_mono_ms(stereo, sr=sr, crossover_hz=120.0)

        # Side channel below 90 Hz must be heavily attenuated (>= 18 dB reduction)
        side_before = 0.5 * (stereo[:, 0] - stereo[:, 1])
        side_after = 0.5 * (processed[:, 0] - processed[:, 1])
        side_before_lo = _band_rms_db(np.stack([side_before, side_before], axis=1), sr, 35.0, 90.0)
        side_after_lo = _band_rms_db(np.stack([side_after, side_after], axis=1), sr, 35.0, 90.0)
        assert (side_before_lo - side_after_lo) >= 18.0, (
            f"Expected >= 18 dB sub-90 Hz side cut, got {side_before_lo - side_after_lo:.2f} dB"
        )

        # Side channel at 1200 Hz must be preserved (< 0.5 dB change)
        side_before_hi = _band_rms_db(np.stack([side_before, side_before], axis=1), sr, 900.0, 1600.0)
        side_after_hi = _band_rms_db(np.stack([side_after, side_after], axis=1), sr, 900.0, 1600.0)
        assert abs(side_before_hi - side_after_hi) < 0.5

        # Mid channel must be bit-identical (zero phase smear on mono sum)
        mid_before = 0.5 * (stereo[:, 0] + stereo[:, 1])
        mid_after = 0.5 * (processed[:, 0] + processed[:, 1])
        assert np.allclose(mid_before, mid_after, atol=1e-10)

    def test_align_sub_phase_to_host_fixes_inverted_and_delayed_sub(self):
        """Sub-to-Host phase alignment flips inverted polarity and corrects sub-6 ms lag for constructive sum."""
        sr = 48000
        t = np.arange(sr * 2, dtype=np.float64) / sr
        # Host has 65 Hz bass fundamental
        host_mono = 0.4 * np.sin(2.0 * np.pi * 65.0 * t)
        host_stereo = np.stack([host_mono, host_mono], axis=1)

        # Case 1: Inverted polarity + 2.5 ms lag (120 samples) -> strongly destructive sum before alignment
        lag_samples = 120
        sub_mono = -0.35 * np.sin(2.0 * np.pi * 65.0 * (t - lag_samples / sr))
        sub_stereo = np.stack([sub_mono, sub_mono], axis=1)

        aligned, meta = DREN.align_sub_phase_to_host(sub_stereo, host_stereo, sr=sr, low_hz=120.0, max_shift_ms=6.0)
        assert meta["applied"] is True
        assert meta["corr_after"] > 0.90, f"Expected strong positive correlation after align, got {meta}"
        assert meta["corr_after"] > meta["corr_before"] + 0.5

        # Combined sum RMS with host must be louder after alignment (constructive interference)
        sum_before_rms = float(np.sqrt(np.mean((host_stereo + sub_stereo) ** 2)))
        sum_after_rms = float(np.sqrt(np.mean((host_stereo + aligned) ** 2)))
        assert sum_after_rms > sum_before_rms * 1.4, (
            f"Expected constructive sum boost: before={sum_before_rms:.4f}, after={sum_after_rms:.4f}"
        )

    def test_wave4a_linear_sub_bass_matching_headroom_guard_and_blend_pct(self):
        sr = 48000
        dur_sec = 4.0
        n = int(sr * dur_sec)
        t = np.arange(n, dtype=np.float64) / sr
        host_sig = 0.20 * np.sin(2.0 * np.pi * 600.0 * t)
        host = np.stack([host_sig, host_sig], axis=1)
        host_rms_db = DREN._active_rms_db(host, sr=sr)

        sub_sig = 0.45 * np.sin(2.0 * np.pi * 55.0 * t)
        dense_sig = 0.35 * (np.sin(2.0 * np.pi * 300.0 * t) + np.sin(2.0 * np.pi * 1200.0 * t))
        raw_stems = {
            "drums": np.stack([dense_sig, dense_sig], axis=1),
            "sub_bass": np.stack([sub_sig, sub_sig], axis=1),
            "wobble_bass": np.stack([dense_sig, -dense_sig], axis=1),
            "pad": np.stack([dense_sig, dense_sig], axis=1),
            "fx": np.stack([dense_sig, dense_sig], axis=1),
        }

        blended_100 = DREN.auto_blend_stems(raw_stems, host_audio=host, host_lufs=-14.0, sr=sr, remix_blend_pct=100.0)
        # Sub-bass 30-140 Hz band RMS must stay well controlled (<= host_rms_db - 7.0 dB, no K-weighted boom!)
        sub_band_db = _band_rms_db(blended_100["sub_bass"]["audio"], sr, 30.0, 140.0)
        self.assertLessEqual(sub_band_db, host_rms_db - 7.0)

        # Summed active remix stems bus must sit <= host_rms_db - 3.0 dB and combined peak <= -1.0 dBFS
        summed = sum(v["audio"] for v in blended_100.values())
        summed_rms_db = DREN._active_rms_db(summed, sr=sr)
        self.assertLessEqual(summed_rms_db, host_rms_db - 2.95)
        comb_pk_db = 20.0 * math.log10(max(1e-12, float(np.max(np.abs(host + summed)))))
        self.assertLessEqual(comb_pk_db, -1.0 + 0.05)

        # Blend slider 0% (-60 dB) vs 100% vs 150% (+3.5 dB)
        blended_0 = DREN.auto_blend_stems(raw_stems, host_audio=host, host_lufs=-14.0, sr=sr, remix_blend_pct=0.0)
        blended_150 = DREN.auto_blend_stems(raw_stems, host_audio=host, host_lufs=-14.0, sr=sr, remix_blend_pct=150.0)
        rms_0 = DREN._active_rms_db(blended_0["drums"]["audio"], sr=sr)
        rms_100 = DREN._active_rms_db(blended_100["drums"]["audio"], sr=sr)
        rms_150 = DREN._active_rms_db(blended_150["drums"]["audio"], sr=sr)
        self.assertLess(rms_0, rms_100 - 55.0)
        self.assertGreater(rms_150, rms_100 + 2.5)


if __name__ == "__main__":
    unittest.main()
