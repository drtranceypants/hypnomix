"""Audio-to-MIDI conversion and slicing for HypnoMix Studio.

Provides:
- ``slice_audio_to_midi``: Slice audio by transients, beats, or bars into
  chromatic MIDI notes starting at C1 (MIDI 36) up to D#2 (MIDI 51 by default).
- ``convert_audio_to_midi`` / ``convert_audio_to_midi_result``: Convert audio to
  MIDI note events in ``drums``, ``melody``, or ``harmony`` mode. For ``melody``
  and ``harmony``, tries neural transcription via ``hypnomix.ears.midi`` (Basic
  Pitch) when installed and enabled, falling back seamlessly to pure-NumPy onset
  + autocorrelation / FFT pitch estimation with zero extra dependencies.
"""

from __future__ import annotations

import importlib.util
import math
import tempfile
import wave
from pathlib import Path
from typing import Any

import numpy as np

BASE_SLICE_NOTE = 36  # C1
DRUM_KICK = 36        # C1
DRUM_SNARE = 38       # D1
DRUM_HAT = 42         # F#1

SLICE_MODES = ("transients", "beats", "bars")
CONVERT_MODES = ("drums", "melody", "harmony")


def _to_mono_float(samples: Any) -> np.ndarray:
    """Convert a 1D/2D array-like audio buffer to a contiguous 1D float64 array."""
    arr = np.asarray(samples, dtype=np.float64)
    if arr.size == 0:
        return np.empty(0, dtype=np.float64)
    if not np.isfinite(arr).all():
        # NaN or infinite samples (a plug-in that blew up while exporting): counted as silence, so they neither
        # hide every onset nor turn every note into nonsense
        arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    if arr.ndim == 2:
        # Handle both (n_samples, n_channels) and (n_channels, n_samples)
        if arr.shape[0] <= 8 and arr.shape[1] > arr.shape[0]:
            arr = np.mean(arr, axis=0)
        else:
            arr = np.mean(arr, axis=1)
    elif arr.ndim > 2:
        arr = arr.reshape(-1)
    return np.ascontiguousarray(arr, dtype=np.float64)


def _velocity_from_peak(segment: np.ndarray, global_peak: float) -> int:
    """Map segment peak amplitude relative to global_peak into MIDI velocity [32, 127]."""
    if segment.size == 0 or global_peak <= 1e-12:
        return 96
    seg_peak = float(np.max(np.abs(segment)))
    ratio = min(1.0, max(0.0, seg_peak / global_peak))
    return int(round(32 + ratio * 95))


_ONSET_BLOCK = 2048    # frames of onset analysis held in memory at once


def _detect_onsets(
    mono: np.ndarray,
    sr: int,
    hop: int = 512,
    win: int = 1024,
    min_gap_sec: float = 0.06,
    threshold_sigma: float = 1.4,
) -> list[float]:
    """Detect audio onset times in seconds using spectral flux + RMS envelope."""
    n = mono.size
    if n == 0:
        return []
    if n < win:
        return [0.0] if float(np.max(np.abs(mono))) > 1e-5 else []

    window = np.hanning(win)
    n_frames = 1 + (n - win) // hop
    if n_frames <= 1:
        return [0.0]

    # Log-compressed spectral flux (half-wave rectified) and the RMS of every frame, worked out _ONSET_BLOCK frames
    # at a time. The numbers are the same as for all frames at once; a five-minute clip then needed about 1 GB for
    # the framed copies and their spectra, and now needs a few tens of MB.
    flux = np.zeros(n_frames, dtype=np.float64)
    rms = np.empty(n_frames, dtype=np.float64)
    offs = np.arange(win)[None, :]
    prev = None                                 # the log spectrum of the last frame of the block before
    for b0 in range(0, n_frames, _ONSET_BLOCK):
        b1 = min(n_frames, b0 + _ONSET_BLOCK)
        frames = mono[offs + (np.arange(b0, b1) * hop)[:, None]] * window[None, :]
        log_spec = np.log1p(np.abs(np.fft.rfft(frames, axis=1)) * 10.0)
        rms[b0:b1] = np.sqrt(np.mean(frames ** 2, axis=1))
        if prev is not None:
            flux[b0] = np.sum(np.maximum(log_spec[0] - prev, 0.0))
        flux[b0 + 1:b1] = np.sum(np.maximum(log_spec[1:] - log_spec[:-1], 0.0), axis=1)
        prev = log_spec[-1].copy()
        del frames, log_spec

    # Also check initial frame energy for an onset right at t=0
    rms_max = float(np.max(rms)) if rms.size else 0.0
    if rms_max < 1e-6:
        return []

    med = float(np.median(flux))
    std = float(np.std(flux))
    thresh = med + threshold_sigma * max(std, 1e-6)
    min_gap_frames = max(1, int(round(min_gap_sec * sr / hop)))

    onsets: list[int] = []
    if rms[0] > 0.2 * rms_max:
        onsets.append(0)

    for i in range(1, n_frames - 1):
        if flux[i] > thresh and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            if rms[i] > 0.05 * rms_max:
                if not onsets or (i - onsets[-1]) >= min_gap_frames:
                    onsets.append(i)

    if not onsets:
        onsets.append(0)

    return [round(float(f * hop) / float(sr), 6) for f in onsets]


def _hz_to_midi(freq: float) -> int:
    """Convert frequency in Hz to nearest MIDI note number, clamped to [21, 108]."""
    if freq <= 0.0 or not math.isfinite(freq):
        return 60
    midi = int(round(69.0 + 12.0 * math.log2(freq / 440.0)))
    return max(21, min(108, midi))


def _estimate_pitch_autocorr(
    segment: np.ndarray,
    sr: int,
    fmin: float = 65.0,
    fmax: float = 1046.5,
) -> tuple[int | None, float]:
    """Estimate monophonic fundamental pitch using FFT-accelerated autocorrelation."""
    n = segment.size
    if n < 64:
        return None, 0.0
    seg = segment - float(np.mean(segment))
    energy = float(np.dot(seg, seg))
    if energy < 1e-9:
        return None, 0.0

    # Use up to 4096 samples from the steady portion of the segment
    max_len = min(n, 4096)
    seg = seg[:max_len] * np.hanning(max_len)
    n_fft = 1 << int(math.ceil(math.log2(max_len * 2)))
    spec = np.fft.rfft(seg, n=n_fft)
    ac = np.fft.irfft(spec * np.conj(spec), n=n_fft)[:max_len]
    if ac[0] <= 1e-12:
        return None, 0.0
    ac = ac / ac[0]

    min_lag = max(1, int(math.floor(sr / fmax)))
    max_lag = min(max_len - 2, int(math.ceil(sr / fmin)))
    if min_lag >= max_lag:
        return None, 0.0

    region = ac[min_lag : max_lag + 1]
    peak_rel = int(np.argmax(region))
    peak_lag = min_lag + peak_rel
    conf = float(region[peak_rel])
    if conf < 0.2:
        return None, conf

    # Parabolic interpolation around peak_lag
    if 0 < peak_lag < max_len - 1:
        y0, y1, y2 = float(ac[peak_lag - 1]), float(ac[peak_lag]), float(ac[peak_lag + 1])
        denom = y0 - 2.0 * y1 + y2
        if abs(denom) > 1e-12:
            delta = 0.5 * (y0 - y2) / denom
            if -1.0 <= delta <= 1.0:
                peak_lag_f = peak_lag + delta
            else:
                peak_lag_f = float(peak_lag)
        else:
            peak_lag_f = float(peak_lag)
    else:
        peak_lag_f = float(peak_lag)

    freq = float(sr) / peak_lag_f
    return _hz_to_midi(freq), conf


def _estimate_chord_fft(
    segment: np.ndarray,
    sr: int,
    max_notes: int = 4,
    fmin: float = 80.0,
    fmax: float = 1200.0,
) -> list[int]:
    """Estimate polyphonic chord pitches using FFT spectral peak picking."""
    n = segment.size
    if n < 64:
        return []
    seg = segment - float(np.mean(segment))
    if float(np.max(np.abs(seg))) < 1e-5:
        return []

    win_len = min(n, 8192)
    seg = seg[:win_len] * np.hanning(win_len)
    n_fft = max(4096, 1 << int(math.ceil(math.log2(win_len))))
    mag = np.abs(np.fft.rfft(seg, n=n_fft))
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))

    mask = (freqs >= fmin) & (freqs <= fmax)
    if not np.any(mask):
        return []

    band_mag = mag[mask]
    band_freqs = freqs[mask]
    max_mag = float(np.max(band_mag))
    if max_mag <= 1e-9:
        return []

    # Find local maxima above 25% of the strongest peak
    threshold = 0.25 * max_mag
    peaks: list[tuple[float, int]] = []
    for i in range(1, band_mag.size - 1):
        v = float(band_mag[i])
        if v >= threshold and v >= band_mag[i - 1] and v >= band_mag[i + 1]:
            midi = _hz_to_midi(float(band_freqs[i]))
            peaks.append((v, midi))

    if not peaks:
        best_idx = int(np.argmax(band_mag))
        return [_hz_to_midi(float(band_freqs[best_idx]))]

    # Sort strongest first, deduplicate within 1 semitone
    peaks.sort(key=lambda x: x[0], reverse=True)
    chosen: list[int] = []
    for _, midi in peaks:
        if all(abs(midi - c) >= 2 for c in chosen):
            chosen.append(midi)
            if len(chosen) >= max_notes:
                break
    chosen.sort()
    return chosen


def _classify_drum(segment: np.ndarray, sr: int) -> int:
    """Classify a percussive hit into Kick (36), Snare (38), or Hi-Hat (42)."""
    n = segment.size
    if n < 32:
        return DRUM_SNARE
    win_len = min(n, 2048)
    seg = segment[:win_len] * np.hanning(win_len)
    power = np.abs(np.fft.rfft(seg)) ** 2
    freqs = np.fft.rfftfreq(win_len, d=1.0 / float(sr))
    total = float(np.sum(power))
    if total <= 1e-12:
        return DRUM_SNARE

    low = float(np.sum(power[freqs < 180.0]))
    high = float(np.sum(power[freqs >= 2500.0]))
    if low / total >= 0.45:
        return DRUM_KICK
    if high / total >= 0.45:
        return DRUM_HAT
    return DRUM_SNARE


def slice_audio_to_midi(
    samples: Any,
    sr: int,
    mode: str = "transients",
    bpm: float = 120.0,
    max_slices: int = 16,
) -> dict[str, Any]:
    """Slice audio into chromatic MIDI notes starting at C1 (MIDI 36).

    Args:
        samples: 1D or 2D audio samples.
        sr: Sample rate in Hz (> 0).
        mode: ``'transients'``, ``'beats'``, or ``'bars'``.
        bpm: Tempo in beats per minute (> 0).
        max_slices: Maximum number of slices (default 16: C1=36..D#2=51).

    Returns:
        Dict with keys ``mode``, ``bpm``, ``sr``, ``slices``, and ``notes``.
    """
    if mode not in SLICE_MODES:
        raise ValueError(f"mode must be one of {SLICE_MODES}, got {mode!r}")
    if sr <= 0:
        raise ValueError(f"sr must be > 0, got {sr}")
    if bpm <= 0:
        raise ValueError(f"bpm must be > 0, got {bpm}")
    if max_slices < 1:
        raise ValueError(f"max_slices must be >= 1, got {max_slices}")

    mono = _to_mono_float(samples)
    if mono.size == 0 or float(np.max(np.abs(mono))) < 1e-6:
        return {
            "mode": mode,
            "bpm": float(bpm),
            "sr": int(sr),
            "slices": [],
            "notes": [],
            "engine": "builtin",
        }

    duration = float(mono.size) / float(sr)
    global_peak = float(np.max(np.abs(mono)))

    if mode == "transients":
        slice_times = _detect_onsets(mono, int(sr))
        if not slice_times:
            slice_times = [0.0]
        slice_times = slice_times[:max_slices]
    elif mode == "beats":
        step = 60.0 / float(bpm)
        n_steps = min(max_slices, max(1, int(math.ceil(duration / step))))
        slice_times = [round(i * step, 6) for i in range(n_steps) if i * step < duration]
    else:  # bars (4/4)
        step = 4.0 * 60.0 / float(bpm)
        n_steps = min(max_slices, max(1, int(math.ceil(duration / step))))
        slice_times = [round(i * step, 6) for i in range(n_steps) if i * step < duration]

    slices: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for i, t_sec in enumerate(slice_times):
        next_sec = slice_times[i + 1] if i + 1 < len(slice_times) else duration
        s_idx = min(mono.size, max(0, int(round(t_sec * sr))))
        e_idx = min(mono.size, max(s_idx + 1, int(round(next_sec * sr))))
        seg = mono[s_idx:e_idx]
        note_num = min(127, BASE_SLICE_NOTE + i)
        start_beats = round(t_sec * float(bpm) / 60.0, 6)
        length_beats = round(max(0.0625, (next_sec - t_sec) * float(bpm) / 60.0), 6)
        vel = _velocity_from_peak(seg, global_peak)
        slices.append(
            {
                "index": i,
                "startSec": round(t_sec, 6),
                "endSec": round(next_sec, 6),
                "startBeats": start_beats,
                "lengthBeats": length_beats,
                "note": note_num,
                "velocity": vel,
            }
        )
        notes.append(
            {
                "note": note_num,
                "startBeats": start_beats,
                "lengthBeats": length_beats,
                "velocity": vel,
            }
        )

    return {
        "mode": mode,
        "bpm": float(bpm),
        "sr": int(sr),
        "slices": slices,
        "notes": notes,
        "engine": "builtin",
    }


def basic_pitch_available() -> bool:
    """Return True if the optional Basic Pitch neural transcription package is installed."""
    try:
        return importlib.util.find_spec("basic_pitch") is not None
    except (ImportError, ValueError):
        return False


def _write_temp_wav(mono: np.ndarray, sr: int, path: Path) -> None:
    """Write a mono float64 buffer to a 16-bit PCM WAV file using stdlib wave."""
    peak = float(np.max(np.abs(mono))) if mono.size else 0.0
    scaled = (mono / peak) if peak > 1.0 else mono
    pcm = np.clip(scaled * 32767.0, -32768.0, 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sr))
        wf.writeframes(pcm.tobytes())


def _notes_from_basic_pitch(raw_notes: Any, bpm: float, mode: str) -> list[dict[str, Any]]:
    """Normalize ``hypnomix.ears.midi.transcribe`` note tuples into Studio MIDI event dicts."""
    events: list[dict[str, Any]] = []
    beats_per_sec = float(bpm) / 60.0
    for item in raw_notes or ():
        if isinstance(item, dict):
            start_s = float(item.get("startSec", item.get("start", 0.0)))
            end_s = float(item.get("endSec", item.get("end", start_s + 0.1)))
            pitch = float(item.get("note", item.get("pitch", 60)))
            amp = float(item.get("velocity", item.get("amplitude", 0.8)))
        else:
            if len(item) < 4:
                continue
            start_s = float(item[0])
            end_s = float(item[1])
            pitch = float(item[2])
            amp = float(item[3])
        if not (math.isfinite(start_s) and math.isfinite(end_s) and math.isfinite(pitch)):
            continue
        start_beats = round(max(0.0, start_s) * beats_per_sec, 6)
        length_beats = round(max(0.0625, max(0.0, end_s - start_s) * beats_per_sec), 6)
        note_num = max(0, min(127, int(round(pitch))))
        if not math.isfinite(amp) or amp <= 0.0:
            vel = 80
        elif amp <= 1.0:
            vel = max(1, min(127, int(round(amp * 127.0))))
        else:
            vel = max(1, min(127, int(round(amp))))
        events.append(
            {
                "note": note_num,
                "startBeats": start_beats,
                "lengthBeats": length_beats,
                "velocity": vel,
            }
        )

    events.sort(key=lambda e: (e["startBeats"], e["note"]))
    if mode != "melody" or len(events) <= 1:
        return events

    # Reduce polyphonic neural output to a clean monophonic melody line:
    # keep the strongest note per simultaneous onset cluster and prevent overlap.
    mono_events: list[dict[str, Any]] = []
    for ev in events:
        if mono_events and abs(ev["startBeats"] - mono_events[-1]["startBeats"]) < 0.0625:
            prev = mono_events[-1]
            if (ev["velocity"], ev["note"]) > (prev["velocity"], prev["note"]):
                mono_events[-1] = ev
        else:
            if mono_events:
                prev = mono_events[-1]
                gap = ev["startBeats"] - prev["startBeats"]
                if prev["lengthBeats"] > gap:
                    prev["lengthBeats"] = round(max(0.0625, gap), 6)
            mono_events.append(ev)
    return mono_events


def _notes_from_muscriptor(
    raw_notes: list[tuple[Any, ...]],
    bpm: float,
    mode: str,
) -> list[dict[str, Any]]:
    """Convert MuScriptor `(start_s, end_s, pitch, amp, meta)` tuples into HypnoMix events."""
    beats_per_sec = float(bpm) / 60.0
    events: list[dict[str, Any]] = []
    for item in raw_notes:
        if len(item) < 4:
            continue
        start_s = float(item[0])
        end_s = float(item[1])
        pitch = int(round(float(item[2])))
        amp = float(item[3])
        meta = item[4] if len(item) > 4 and isinstance(item[4], dict) else {}
        is_drum = bool(meta.get("is_drum"))
        track_name = str(meta.get("track") or "")

        if mode == "drums" and not is_drum:
            continue
        if mode in ("melody", "harmony") and is_drum:
            continue

        note_num = max(0, min(127, pitch)) if is_drum else max(21, min(108, pitch))
        start_beats = round(max(0.0, start_s * beats_per_sec), 6)
        length_beats = round(max(0.0625, (end_s - start_s) * beats_per_sec), 6)
        vel = int(round(max(24.0, min(127.0, amp * 127.0))))
        ev: dict[str, Any] = {
            "note": note_num,
            "startBeats": start_beats,
            "lengthBeats": length_beats,
            "velocity": vel,
        }
        if track_name:
            ev["instrument"] = track_name
        events.append(ev)

    if mode != "melody" or len(events) <= 1:
        return events

    # Monophonic reduction for melody mode (matching Basic Pitch melody handling)
    events.sort(key=lambda e: (e["startBeats"], -e["velocity"], -e["note"]))
    mono_events: list[dict[str, Any]] = []
    for ev in events:
        if mono_events and abs(ev["startBeats"] - mono_events[-1]["startBeats"]) < 0.08:
            prev = mono_events[-1]
            if (ev["velocity"], ev["note"]) > (prev["velocity"], prev["note"]):
                mono_events[-1] = ev
        else:
            if mono_events:
                prev = mono_events[-1]
                gap = ev["startBeats"] - prev["startBeats"]
                if prev["lengthBeats"] > gap:
                    prev["lengthBeats"] = round(max(0.0625, gap), 6)
            mono_events.append(ev)
    return mono_events


def _try_muscriptor(
    mono: np.ndarray,
    sr: int,
    mode: str,
    bpm: float,
    audio_path: str | Path | None = None,
    muscriptor_bin: str | None = None,
) -> list[dict[str, Any]] | None:
    """Attempt multi-instrument neural transcription via user-installed MuScriptor CLI."""
    try:
        from hypnomix.ears import midi as ears_midi

        if not ears_midi.muscriptor_available(muscriptor_bin):
            return None
        existing = Path(audio_path) if audio_path is not None else None
        if existing is not None and existing.is_file():
            _, raw_notes = ears_midi.transcribe_muscriptor(
                str(existing), bpm=float(bpm), muscriptor_bin=muscriptor_bin
            )
        else:
            with tempfile.TemporaryDirectory(prefix="hypnomix-a2m-ms-") as td:
                wav_path = Path(td) / "input.wav"
                _write_temp_wav(mono, int(sr), wav_path)
                _, raw_notes = ears_midi.transcribe_muscriptor(
                    str(wav_path), bpm=float(bpm), muscriptor_bin=muscriptor_bin
                )
        events = _notes_from_muscriptor(raw_notes, float(bpm), mode)
        return events if events else None
    except Exception:
        return None


def _try_basic_pitch(
    mono: np.ndarray,
    sr: int,
    mode: str,
    bpm: float,
    audio_path: str | Path | None = None,
) -> list[dict[str, Any]] | None:
    """Attempt neural transcription via ``hypnomix.ears.midi``; return None on any failure."""
    if mode not in ("melody", "harmony"):
        return None
    try:
        from hypnomix.ears import midi as ears_midi

        existing = Path(audio_path) if audio_path is not None else None
        if existing is not None and existing.is_file():
            _, raw_notes = ears_midi.transcribe(str(existing), bpm=float(bpm))
        else:
            with tempfile.TemporaryDirectory(prefix="hypnomix-a2m-") as td:
                wav_path = Path(td) / "input.wav"
                _write_temp_wav(mono, int(sr), wav_path)
                _, raw_notes = ears_midi.transcribe(str(wav_path), bpm=float(bpm))
        events = _notes_from_basic_pitch(raw_notes, float(bpm), mode)
        return events if events else None
    except Exception:
        return None


def _convert_builtin(
    mono: np.ndarray,
    sr: int,
    mode: str,
    bpm: float,
) -> list[dict[str, Any]]:
    """Pure-NumPy onset + pitch/chord/drum Audio-to-MIDI fallback extractor."""
    duration = float(mono.size) / float(sr)
    global_peak = float(np.max(np.abs(mono)))
    onsets = _detect_onsets(mono, int(sr))
    if not onsets:
        onsets = [0.0]

    events: list[dict[str, Any]] = []
    for i, t_sec in enumerate(onsets):
        next_sec = onsets[i + 1] if i + 1 < len(onsets) else duration
        s_idx = min(mono.size, max(0, int(round(t_sec * sr))))
        e_idx = min(mono.size, max(s_idx + 1, int(round(next_sec * sr))))
        seg = mono[s_idx:e_idx]
        if seg.size == 0 or float(np.max(np.abs(seg))) < 1e-5:
            continue

        start_beats = round(t_sec * float(bpm) / 60.0, 6)
        length_beats = round(max(0.125, (next_sec - t_sec) * float(bpm) / 60.0), 6)
        vel = _velocity_from_peak(seg, global_peak)

        if mode == "drums":
            drum_note = _classify_drum(seg, int(sr))
            events.append(
                {
                    "note": int(drum_note),
                    "startBeats": start_beats,
                    "lengthBeats": round(min(length_beats, 0.25), 6),
                    "velocity": int(vel),
                }
            )
        elif mode == "melody":
            pitch, _ = _estimate_pitch_autocorr(seg, int(sr))
            if pitch is not None:
                events.append(
                    {
                        "note": int(pitch),
                        "startBeats": start_beats,
                        "lengthBeats": length_beats,
                        "velocity": int(vel),
                    }
                )
        else:  # harmony
            pitches = _estimate_chord_fft(seg, int(sr))
            for p in pitches:
                events.append(
                    {
                        "note": int(p),
                        "startBeats": start_beats,
                        "lengthBeats": length_beats,
                        "velocity": int(vel),
                    }
                )

    return events


def convert_audio_to_midi_result(
    samples: Any,
    sr: int,
    mode: str = "melody",
    bpm: float = 120.0,
    audio_path: str | Path | None = None,
    use_neural: bool = True,
    backend: str = "auto",
) -> dict[str, Any]:
    """Convert audio to MIDI note events and return a dict including ``engine`` metadata.

    Returns:
        Dict ``{mode, bpm, sr, notes, engine}`` where ``engine`` is
        ``'muscriptor'`` (user-installed MuScriptor CLI), ``'basic_pitch'``
        (Spotify Basic Pitch), or ``'builtin'`` (pure-NumPy extractor).
    """
    if mode not in CONVERT_MODES:
        raise ValueError(f"mode must be one of {CONVERT_MODES}, got {mode!r}")
    if sr <= 0:
        raise ValueError(f"sr must be > 0, got {sr}")
    if bpm <= 0:
        raise ValueError(f"bpm must be > 0, got {bpm}")
    if backend not in ("auto", "muscriptor", "basic_pitch", "builtin"):
        raise ValueError(f"backend must be one of ('auto', 'muscriptor', 'basic_pitch', 'builtin'), got {backend!r}")

    mono = _to_mono_float(samples)
    if mono.size == 0 or float(np.max(np.abs(mono))) < 1e-6:
        return {
            "mode": mode,
            "bpm": float(bpm),
            "sr": int(sr),
            "notes": [],
            "engine": "builtin",
        }

    if use_neural and backend in ("auto", "muscriptor"):
        ms_events = _try_muscriptor(mono, int(sr), mode, float(bpm), audio_path=audio_path)
        if ms_events:
            return {
                "mode": mode,
                "bpm": float(bpm),
                "sr": int(sr),
                "notes": ms_events,
                "engine": "muscriptor",
            }

    if use_neural and backend in ("auto", "basic_pitch") and mode in ("melody", "harmony"):
        neural_events = _try_basic_pitch(mono, int(sr), mode, float(bpm), audio_path=audio_path)
        if neural_events:
            return {
                "mode": mode,
                "bpm": float(bpm),
                "sr": int(sr),
                "notes": neural_events,
                "engine": "basic_pitch",
            }

    events = _convert_builtin(mono, int(sr), mode, float(bpm))
    return {
        "mode": mode,
        "bpm": float(bpm),
        "sr": int(sr),
        "notes": events,
        "engine": "builtin",
    }


def convert_audio_to_midi(
    samples: Any,
    sr: int,
    mode: str = "melody",
    bpm: float = 120.0,
    audio_path: str | Path | None = None,
    use_neural: bool = True,
    return_meta: bool = False,
    backend: str = "auto",
) -> list[dict[str, Any]] | dict[str, Any]:
    """Convert audio to MIDI note events in ``drums``, ``melody``, or ``harmony`` mode.

    Args:
        samples: 1D or 2D audio samples.
        sr: Sample rate in Hz (> 0).
        mode: ``'drums'``, ``'melody'``, or ``'harmony'``.
        bpm: Tempo in beats per minute (> 0).
        audio_path: Optional path to the source WAV file (passed to neural backends
            directly when available to avoid writing a temporary WAV).
        use_neural: When True (default), attempt neural transcription (MuScriptor
            when installed, else Basic Pitch for ``melody``/``harmony``) before
            falling back to builtin DSP.
        return_meta: When False (default), return ``list[dict]`` for full backwards
            compatibility. When True, return ``{mode, bpm, sr, notes, engine}``.
        backend: ``'auto'`` (default), ``'muscriptor'``, ``'basic_pitch'``, or ``'builtin'``.

    Returns:
        List of MIDI note dicts ``{note, startBeats, lengthBeats, velocity}``, or
        the result metadata dict when ``return_meta=True``.
    """
    res = convert_audio_to_midi_result(
        samples,
        sr,
        mode=mode,
        bpm=bpm,
        audio_path=audio_path,
        use_neural=use_neural,
        backend=backend,
    )
    return res if return_meta else res["notes"]
