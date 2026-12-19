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


def _iter_wav_blocks(
    path: str | Path,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
    blocksize: int = 65536,
):
    """Yield float32 (frames, channels) blocks for [start_sec, end_sec] without full-file float64 copies."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"audio file not found: {p}")
    try:
        import soundfile as sf
        # Probe the header in a short-lived handle; the generator below opens and owns its own handle,
        # so the file is never read after being closed.
        with sf.SoundFile(str(p)) as sf_probe:
            sr = int(sf_probe.samplerate)
            total_frames = int(sf_probe.frames)
            channels = int(sf_probe.channels)
        if total_frames == 0 or sr <= 0:
            raise ValueError("audio file is empty")
        s_idx = max(0, int((start_sec or 0.0) * sr))
        e_idx = total_frames if end_sec is None else min(total_frames, int(end_sec * sr))
        if e_idx <= s_idx:
            raise ValueError("selected time range is empty")

        def _gen():
            with sf.SoundFile(str(p)) as sf_f:
                sf_f.seek(s_idx)
                rem = e_idx - s_idx
                while rem > 0:
                    take = min(blocksize, rem)
                    blk = sf_f.read(take, dtype="float32", always_2d=True)
                    if blk.size == 0:
                        break
                    rem -= blk.shape[0]
                    yield np.asarray(blk, dtype=np.float32)

        return sr, channels, (e_idx - s_idx), _gen()
    except (FileNotFoundError, ValueError):
        raise
    except Exception:
        data, sr = _read_wav_float(p)
        total_frames = data.shape[0]
        if total_frames == 0 or sr <= 0:
            raise ValueError("audio file is empty")
        s_idx = max(0, int((start_sec or 0.0) * sr))
        e_idx = total_frames if end_sec is None else min(total_frames, int(end_sec * sr))
        if e_idx <= s_idx:
            raise ValueError("selected time range is empty")
        seg = data[s_idx:e_idx]

        def _gen_fb():
            for pos in range(0, seg.shape[0], blocksize):
                yield seg[pos:pos + blocksize]

        return sr, int(seg.shape[1]), int(seg.shape[0]), _gen_fb()


def run_mix_check(
    audio_path: str | Path,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> dict[str, Any]:
    """Measure sample peak, RMS, crest factor, stereo correlation, and octave-band energy locally."""
    p = Path(audio_path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"audio file not found: {p}")

    nfft = 4096
    hop = nfft // 2
    win = np.hanning(nfft).astype(np.float32)
    win_norm = float(np.sum(win.astype(np.float64) ** 2))
    acc_psd = np.zeros(nfft // 2 + 1, dtype=np.float64)

    peak = 0.0
    sq_sum = 0.0
    sample_count = 0
    frame_count = 0
    sum_ll = 0.0
    sum_rr = 0.0
    sum_lr = 0.0
    n_frames = 0
    mono_tail = np.empty(0, dtype=np.float32)

    sr = 0
    channels = 1
    try:
        import soundfile as sf
        with sf.SoundFile(str(p)) as sf_f:
            sr = int(sf_f.samplerate)
            total_frames = int(sf_f.frames)
            channels = int(sf_f.channels)
            if total_frames == 0 or sr <= 0:
                raise ValueError("audio file is empty")
            s_idx = max(0, int((start_sec or 0.0) * sr))
            e_idx = total_frames if end_sec is None else min(total_frames, int(end_sec * sr))
            if e_idx <= s_idx:
                raise ValueError("selected time range is empty")
            sf_f.seek(s_idx)
            for blk in sf_f.blocks(blocksize=65536, frames=e_idx - s_idx, dtype="float32", always_2d=True):
                blk_f32 = np.asarray(blk, dtype=np.float32)
                if blk_f32.size == 0:
                    break
                b_peak = float(np.max(np.abs(blk_f32)))
                if b_peak > peak:
                    peak = b_peak
                blk_f64 = blk_f32.astype(np.float64, copy=False)
                sq_sum += float(np.sum(blk_f64 * blk_f64))
                sample_count += int(blk_f32.size)
                frame_count += int(blk_f32.shape[0])
                if channels >= 2:
                    l = blk_f64[:, 0]
                    r = blk_f64[:, 1]
                    sum_ll += float(np.dot(l, l))
                    sum_rr += float(np.dot(r, r))
                    sum_lr += float(np.dot(l, r))
                mono_blk = np.mean(blk_f32, axis=1, dtype=np.float32)
                buf = np.concatenate((mono_tail, mono_blk)) if mono_tail.size else mono_blk
                pos = 0
                while pos + nfft <= buf.size:
                    spec = np.fft.rfft(buf[pos:pos + nfft] * win)
                    acc_psd += (spec.real.astype(np.float64) ** 2 + spec.imag.astype(np.float64) ** 2)
                    n_frames += 1
                    pos += hop
                mono_tail = buf[pos:]
    except (FileNotFoundError, ValueError):
        raise
    except Exception:
        # The streaming read failed part-way: start from zero so nothing is counted twice.
        acc_psd = np.zeros(nfft // 2 + 1, dtype=np.float64)
        peak = 0.0
        sq_sum = 0.0
        sample_count = 0
        frame_count = 0
        sum_ll = sum_rr = sum_lr = 0.0
        n_frames = 0
        mono_tail = np.empty(0, dtype=np.float32)
        sr, channels, _, gen = _iter_wav_blocks(p, start_sec=start_sec, end_sec=end_sec)
        for blk_f32 in gen:
            b_peak = float(np.max(np.abs(blk_f32)))
            if b_peak > peak:
                peak = b_peak
            blk_f64 = blk_f32.astype(np.float64, copy=False)
            sq_sum += float(np.sum(blk_f64 * blk_f64))
            sample_count += int(blk_f32.size)
            frame_count += int(blk_f32.shape[0])
            if channels >= 2:
                l = blk_f64[:, 0]
                r = blk_f64[:, 1]
                sum_ll += float(np.dot(l, l))
                sum_rr += float(np.dot(r, r))
                sum_lr += float(np.dot(l, r))
            mono_blk = np.mean(blk_f32, axis=1, dtype=np.float32)
            buf = np.concatenate((mono_tail, mono_blk)) if mono_tail.size else mono_blk
            pos = 0
            while pos + nfft <= buf.size:
                spec = np.fft.rfft(buf[pos:pos + nfft] * win)
                acc_psd += (spec.real.astype(np.float64) ** 2 + spec.imag.astype(np.float64) ** 2)
                n_frames += 1
                pos += hop
            mono_tail = buf[pos:]

    if n_frames == 0 and mono_tail.size > 0:
        padded = np.pad(mono_tail, (0, max(0, nfft - mono_tail.size)))[:nfft]
        spec = np.fft.rfft(padded * win)
        acc_psd += (spec.real.astype(np.float64) ** 2 + spec.imag.astype(np.float64) ** 2)
        n_frames = 1

    duration_sec = round(frame_count / float(sr), 3)
    rms = math.sqrt(sq_sum / max(1, sample_count))
    peak_db = round(_to_db(peak), 2)
    rms_db = round(_to_db(rms), 2)
    crest_db = round(max(0.0, peak_db - rms_db), 2)

    if channels >= 2:
        denom = math.sqrt(max(0.0, sum_ll * sum_rr))
        corr = (sum_lr / denom) if denom > 1e-12 else 1.0
        corr = max(-1.0, min(1.0, corr))
    else:
        corr = 1.0
    stereo_corr = round(corr, 3)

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
            f"Sample peak is {peak_db:+.1f} dBFS (near/above 0 dBFS). Pull the master bus or limiter ceiling down to -1.0 dBFS to prevent clipping."
        )
    elif peak_db < -12.0:
        suggestions.append(
            f"Mix sample peak is quiet ({peak_db:+.1f} dBFS). You have plenty of headroom to bring the mix bus up."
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
        "file": str(p),
        "sample_rate": sr,
        "channels": int(channels),
        "duration_sec": duration_sec,
        "sample_peak_dbfs": peak_db,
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
    win_size = 1024
    hop = 256
    win = np.hanning(win_size).astype(np.float32)

    def _frames():
        """Yield (frame_index, mono window) one at a time; memory stays at a couple of blocks."""
        gen = _iter_wav_blocks(audio_path)[3]
        tail = np.empty(0, dtype=np.float32)
        idx = 0
        for blk in gen:
            mono_blk = np.mean(blk, axis=1, dtype=np.float32)
            buf = np.concatenate((tail, mono_blk)) if tail.size else mono_blk
            pos = 0
            while pos + win_size <= buf.size:
                yield idx, buf[pos:pos + win_size]
                idx += 1
                pos += hop
            tail = buf[pos:].copy()

    try:
        sr, _ch, total_samples, _g = _iter_wav_blocks(audio_path)
        _g.close()
    except ValueError:
        return []
    if total_samples <= 0 or sr <= 0 or total_samples < win_size:
        return []

    n_frames = 1 + (total_samples - win_size) // hop
    flux = np.zeros(n_frames, dtype=np.float32)
    prev: np.ndarray | None = None
    for i, frame in _frames():
        spec = np.fft.rfft(frame * win)
        cur = np.log1p(np.float32(10.0) * np.abs(spec).astype(np.float32))
        if prev is not None:
            # Half-wave rectified spectral flux against the previous frame only
            flux[i] = np.sum(np.maximum(np.float32(0.0), cur - prev))
        prev = cur

    max_flux = float(np.max(flux)) if flux.size else 0.0
    if max_flux <= 1e-9:
        return []

    # Adaptive local threshold
    med = float(np.median(flux))
    std = float(np.std(flux))
    thresh = max(med + 1.4 * std, 0.12 * max_flux)
    min_gap_frames = max(1, int(round((min_gap_ms / 1000.0) * sr / hop)))

    picked: list[int] = []
    last_i = -min_gap_frames
    for i in range(1, n_frames - 1):
        if flux[i] >= thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            if i - last_i >= min_gap_frames:
                picked.append(i)
                last_i = i

    # Second streaming pass: refine each pick to the exact local attack edge
    # (first sample crossing 20% of the local peak).
    onsets: list[float] = []
    want = set(picked)
    if want:
        last_wanted = picked[-1]
        for i, frame in _frames():
            if i in want:
                win_start = i * hop
                seg_abs = np.abs(frame)
                local_peak = float(np.max(seg_abs)) if seg_abs.size else 0.0
                if local_peak > 1e-9:
                    hits = np.flatnonzero(seg_abs >= 0.2 * local_peak)
                    sample_idx = win_start + int(hits[0]) if hits.size else (win_start + win_size // 2)
                    t_sec = sample_idx / float(sr)
                else:
                    t_sec = ((i * hop) + win_size * 0.5) / float(sr)
                onsets.append(round(max(0.0, t_sec), 5))
            if i >= last_wanted:
                break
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

    note_times: list[tuple[int, float, str | None, bool]] = []
    for idx_n, raw in enumerate(notes):
        has_beats = "start_beats" in raw or "start" in raw
        beat_key = "start_beats" if "start_beats" in raw else ("start" if "start" in raw else None)
        if "start_sec" in raw:
            t_sec = float(raw["start_sec"])
        elif beat_key is not None:
            t_sec = float(raw[beat_key]) * sec_per_beat
        else:
            t_sec = -1.0
        note_times.append((idx_n, t_sec, beat_key, has_beats))

    # Greedy one-to-one matching (closest distance first) so two MIDI notes never snap onto the same audio onset
    matched_shift: dict[int, float] = {}
    if onset_arr.size > 0:
        candidates: list[tuple[float, int, int, float]] = []
        for idx_n, t_sec, _, _ in note_times:
            if t_sec < 0.0:
                continue
            diffs = onset_arr - t_sec
            abs_diffs = np.abs(diffs)
            for idx_o in np.flatnonzero(abs_diffs <= max_shift_sec):
                candidates.append((float(abs_diffs[idx_o]), idx_n, int(idx_o), float(diffs[idx_o])))
        candidates.sort(key=lambda c: (c[0], c[1], c[2]))
        used_note_indices: set[int] = set()
        used_onset_indices: set[int] = set()
        for _, idx_n, idx_o, diff in candidates:
            if idx_n in used_note_indices or idx_o in used_onset_indices:
                continue
            used_note_indices.add(idx_n)
            used_onset_indices.add(idx_o)
            matched_shift[idx_n] = diff * strength

    for idx_n, t_sec, beat_key, has_beats in note_times:
        n = dict(notes[idx_n])
        if t_sec < 0.0:
            aligned.append(n)
            continue
        shift_sec = matched_shift.get(idx_n, 0.0)
        if idx_n in matched_shift:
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
