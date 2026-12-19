"""100% local, zero-cloud DAW utilities for HypnoDAW & HypnoMix:

- ``run_mix_check``: analyzes a WAV file (or bar/second range) locally for peak dBFS,
  RMS dBFS, crest factor, stereo correlation, and octave-band energy, returning
  plain-English mixing suggestions.
- ``align_midi_to_audio``: detects transient onsets in an audio recording and nudges
  MIDI note starts onto those onsets within a bounded window while preserving note
  duration and velocity.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np


OCTAVE_BANDS: tuple[tuple[str, float, float], ...] = (
    ("32 Hz", 22.0, 45.0),
    ("63 Hz", 45.0, 90.0),
    ("125 Hz", 90.0, 180.0),
    ("250 Hz", 180.0, 355.0),
    ("500 Hz", 355.0, 710.0),
    ("1 kHz", 710.0, 1400.0),
    ("2 kHz", 1400.0, 2800.0),
    ("4 kHz", 2800.0, 5600.0),
    ("8 kHz", 5600.0, 11200.0),
    ("16 kHz", 11200.0, 22050.0),
)


def _read_wav_float(path: str | Path) -> tuple[np.ndarray, int]:
    """Read WAV/FLAC/AIFF as float32 array of shape (frames, channels)."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"audio file not found: {p}")
    try:
        import soundfile as sf
        data, sr = sf.read(str(p), dtype="float32", always_2d=True)
        return np.asarray(data, dtype=np.float32), int(sr)
    except Exception:
        import wave
        with wave.open(str(p), "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 4:
            arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        elif sw == 1:
            arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        else:
            raise ValueError(f"unsupported WAV sample width: {sw}")
        arr = arr.reshape(-1, ch)
        return arr, int(sr)


def _to_db(val: float, floor: float = -120.0) -> float:
    if val <= 0.0 or not math.isfinite(val):
        return floor
    return max(floor, 20.0 * math.log10(val))


def run_mix_check(
    audio_path: str | Path,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> dict[str, Any]:
    """Measure peak, RMS, crest factor, stereo correlation, and octave-band energy locally."""
    data, sr = _read_wav_float(audio_path)
    total_frames = data.shape[0]
    if total_frames == 0 or sr <= 0:
        raise ValueError("audio file is empty")

    s_idx = max(0, int((start_sec or 0.0) * sr))
    e_idx = total_frames if end_sec is None else min(total_frames, int(end_sec * sr))
    if e_idx <= s_idx:
        raise ValueError("selected time range is empty")
    seg = data[s_idx:e_idx]
    duration_sec = round(seg.shape[0] / float(sr), 3)

    peak = float(np.max(np.abs(seg)))
    rms = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
    peak_db = round(_to_db(peak), 2)
    rms_db = round(_to_db(rms), 2)
    crest_db = round(max(0.0, peak_db - rms_db), 2)

    # Stereo correlation [-1, +1]
    if seg.shape[1] >= 2:
        l = seg[:, 0].astype(np.float64)
        r = seg[:, 1].astype(np.float64)
        denom = float(np.sqrt(np.sum(l * l) * np.sum(r * r)))
        corr = float(np.sum(l * r) / denom) if denom > 1e-12 else 1.0
        corr = max(-1.0, min(1.0, corr))
    else:
        corr = 1.0
    stereo_corr = round(corr, 3)

    # Octave-band RMS energy via windowed Welch-style STFT average
    mono = np.mean(seg, axis=1).astype(np.float64)
    nfft = 4096
    if mono.size < nfft:
        mono = np.pad(mono, (0, nfft - mono.size))
    hop = nfft // 2
    win = np.hanning(nfft)
    win_norm = float(np.sum(win ** 2))
    acc_psd = np.zeros(nfft // 2 + 1, dtype=np.float64)
    n_frames = 0
    for pos in range(0, mono.size - nfft + 1, hop):
        frame = mono[pos:pos + nfft] * win
        spec = np.fft.rfft(frame)
        acc_psd += (spec.real ** 2 + spec.imag ** 2)
        n_frames += 1
    if n_frames > 0:
        acc_psd /= (n_frames * nfft * win_norm)
    freqs = np.fft.rfftfreq(nfft, d=1.0 / sr)

    octave_bands: dict[str, float] = {}
    band_vals: list[float] = []
    for label, f_lo, f_hi in OCTAVE_BANDS:
        hi = min(f_hi, sr * 0.5)
        if f_lo >= hi:
            octave_bands[label] = -120.0
            continue
        mask = (freqs >= f_lo) & (freqs < hi)
        if not np.any(mask):
            octave_bands[label] = -120.0
            continue
        # Energy in this band (factor of 2 for one-sided rfft excluding DC/Nyquist)
        energy = float(np.sum(acc_psd[mask]) * 2.0)
        db = round(_to_db(math.sqrt(max(0.0, energy))), 2)
        octave_bands[label] = db
        band_vals.append(db)

    # Plain-English mixing suggestions
    suggestions: list[str] = []
    if peak_db > -0.3:
        suggestions.append(
            f"True peak is {peak_db:+.1f} dBFS (near/above 0 dBFS). Pull the master bus or limiter ceiling down to -1.0 dBFS to prevent clipping."
        )
    elif peak_db < -12.0:
        suggestions.append(
            f"Mix peak is quiet ({peak_db:+.1f} dBFS). You have plenty of headroom to bring the mix bus up."
        )
    if crest_db < 6.0 and rms_db > -24.0:
        suggestions.append(
            f"Crest factor is tight ({crest_db:.1f} dB), which can sound over-compressed or fatiguing. Try easing bus compression or limiter drive by 1-2 dB."
        )
    elif crest_db > 16.0 and rms_db > -30.0:
        suggestions.append(
            f"Crest factor is very dynamic ({crest_db:.1f} dB). Gentle glue compression (1-2 dB GR) on the mix bus can tighten transients."
        )
    if stereo_corr < 0.15:
        suggestions.append(
            f"Stereo correlation is low ({stereo_corr:+.2f}), risking mono phase cancellation. Check stereo wideners and mono-sum lows below 120 Hz."
        )

    mid_ref = float(np.median([octave_bands.get("500 Hz", -60.0), octave_bands.get("1 kHz", -60.0)]))
    if octave_bands.get("250 Hz", -120.0) > mid_ref + 7.5:
        suggestions.append(
            "250 Hz low-mid energy sits well above the midrange reference — check for mud/boxiness around 200-350 Hz."
        )
    if octave_bands.get("63 Hz", -120.0) > mid_ref + 10.0 or octave_bands.get("32 Hz", -120.0) > mid_ref + 9.0:
        suggestions.append(
            "Sub/low-end (32-63 Hz) is heavy relative to the midrange — consider a gentle high-pass on non-bass tracks or taming sub energy."
        )
    if octave_bands.get("4 kHz", -120.0) > mid_ref + 6.0:
        suggestions.append(
            "4 kHz presence band is prominent relative to the mids — check for vocal sibilance or harshness around 3-5 kHz."
        )
    if not suggestions:
        suggestions.append("Overall level, dynamics, stereo correlation, and octave balance look well-controlled.")

    return {
        "ok": True,
        "file": str(Path(audio_path).expanduser()),
        "sample_rate": sr,
        "channels": int(seg.shape[1]),
        "duration_sec": duration_sec,
        "peak_dbfs": peak_db,
        "rms_dbfs": rms_db,
        "crest_factor_db": crest_db,
        "stereo_correlation": stereo_corr,
        "octave_bands_dbfs": octave_bands,
        "suggestions": suggestions,
    }


def detect_audio_onsets(
    audio_path: str | Path,
    *,
    min_gap_ms: float = 35.0,
) -> list[float]:
    """Detect audio transient onset times (in seconds) using local spectral-flux peak picking."""
    data, sr = _read_wav_float(audio_path)
    mono = np.mean(data, axis=1).astype(np.float64)
    if mono.size == 0 or sr <= 0:
        return []

    win_size = 1024
    hop = 256
    if mono.size < win_size:
        return []

    win = np.hanning(win_size)
    n_frames = 1 + (mono.size - win_size) // hop
    mags = np.empty((n_frames, win_size // 2 + 1), dtype=np.float64)
    for i in range(n_frames):
        pos = i * hop
        spec = np.fft.rfft(mono[pos:pos + win_size] * win)
        mags[i] = np.log1p(10.0 * np.abs(spec))

    # Half-wave rectified spectral flux
    flux = np.zeros(n_frames, dtype=np.float64)
    if n_frames > 1:
        diff = np.diff(mags, axis=0)
        flux[1:] = np.sum(np.maximum(0.0, diff), axis=1)

    max_flux = float(np.max(flux)) if flux.size else 0.0
    if max_flux <= 1e-9:
        return []

    # Adaptive local threshold
    med = float(np.median(flux))
    std = float(np.std(flux))
    thresh = max(med + 1.4 * std, 0.12 * max_flux)
    min_gap_frames = max(1, int(round((min_gap_ms / 1000.0) * sr / hop)))

    onsets: list[float] = []
    last_i = -min_gap_frames
    for i in range(1, n_frames - 1):
        if flux[i] >= thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            if i - last_i >= min_gap_frames:
                # Refine to exact local attack edge (first sample crossing 20% of local peak)
                win_start = max(0, i * hop)
                win_end = min(mono.size, win_start + win_size)
                seg_abs = np.abs(mono[win_start:win_end])
                local_peak = float(np.max(seg_abs)) if seg_abs.size else 0.0
                if local_peak > 1e-9:
                    hits = np.flatnonzero(seg_abs >= 0.2 * local_peak)
                    sample_idx = win_start + int(hits[0]) if hits.size else (win_start + win_size // 2)
                    t_sec = sample_idx / float(sr)
                else:
                    t_sec = ((i * hop) + win_size * 0.5) / float(sr)
                onsets.append(round(max(0.0, t_sec), 5))
                last_i = i
    return onsets


def align_midi_to_audio(
    audio_path: str | Path,
    notes: list[dict[str, Any]],
    *,
    bpm: float = 120.0,
    max_shift_ms: float = 80.0,
    strength: float = 1.0,
) -> dict[str, Any]:
    """Nudge MIDI note starts onto detected audio onsets within ±max_shift_ms."""
    if bpm <= 0:
        raise ValueError("bpm must be positive")
    strength = max(0.0, min(1.0, float(strength)))
    max_shift_sec = max(0.005, float(max_shift_ms) / 1000.0)
    sec_per_beat = 60.0 / float(bpm)

    onsets = detect_audio_onsets(audio_path)
    onset_arr = np.asarray(onsets, dtype=np.float64)

    aligned: list[dict[str, Any]] = []
    shifts_ms: list[float] = []
    matched = 0

    for raw in notes:
        n = dict(raw)
        has_beats = "start_beats" in n or "start" in n
        beat_key = "start_beats" if "start_beats" in n else ("start" if "start" in n else None)
        if "start_sec" in n:
            t_sec = float(n["start_sec"])
        elif beat_key is not None:
            t_sec = float(n[beat_key]) * sec_per_beat
        else:
            aligned.append(n)
            continue

        shift_sec = 0.0
        if onset_arr.size > 0:
            idx = int(np.argmin(np.abs(onset_arr - t_sec)))
            diff = float(onset_arr[idx] - t_sec)
            if abs(diff) <= max_shift_sec:
                shift_sec = diff * strength
                matched += 1
                shifts_ms.append(shift_sec * 1000.0)

        new_sec = max(0.0, t_sec + shift_sec)
        if "start_sec" in n:
            n["start_sec"] = round(new_sec, 5)
        if has_beats and beat_key is not None:
            n[beat_key] = round(new_sec / sec_per_beat, 5)
        n["shift_ms"] = round(shift_sec * 1000.0, 2)
        aligned.append(n)

    mean_abs = round(float(np.mean(np.abs(shifts_ms))), 2) if shifts_ms else 0.0
    max_abs = round(float(np.max(np.abs(shifts_ms))), 2) if shifts_ms else 0.0

    return {
        "ok": True,
        "bpm": bpm,
        "total_notes": len(notes),
        "matched_notes": matched,
        "onsets_detected": len(onsets),
        "mean_abs_shift_ms": mean_abs,
        "max_abs_shift_ms": max_abs,
        "notes": aligned,
    }
