"""Audio-to-MIDI conversion and slicing for HypnoDAW.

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
CONVERT_MODES = ("drums", "melody", "harmony", "multitrack")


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


def drum_hits(y: Any, sr: int, levels: dict[str, list[float]] | None = None) -> dict[str, list[float]]:
    """The kicks, snares and hats of a drum recording, in seconds. Every hit is judged by how loud it is beside the
    other hits of its band, so a quiet kick after a loud first one still counts and the little of a hi-hat that
    leaks into the snare's band does not. A kick's click is only a snare too when it is much louder than other kicks'.
    `levels`, when a dict is given, gets how loud each of those hits is in its own band (same keys, same order)."""
    from scipy.signal import butter, sosfiltfilt

    out: dict[str, list[float]] = {"kicks": [], "snares": [], "hats": []}
    if isinstance(sr, bool) or not isinstance(sr, (int, float)) or not math.isfinite(sr) or sr <= 0:
        return out
    arr = _to_mono_float(y)
    if arr.size == 0:
        return out
    pad = max(16, int(0.1 * sr))              # silence in front, so a hit right at 0 has something to rise from
    y = np.pad(arr, (pad, max(pad, 2048)))
    top = float(np.max(np.abs(y)))
    if top < 1e-4:
        return out
    nyq = 0.5 * float(sr)

    def _safe_filt(kind: str, freqs: Any) -> np.ndarray:
        if isinstance(freqs, (list, tuple)):
            lo = min(0.94, max(1e-4, freqs[0] / nyq))
            hi = min(0.95, freqs[1] / nyq)
            if lo >= hi - 1e-4:
                return np.zeros_like(y)
            sos = butter(4, [lo, hi], btype=kind, output="sos")
        else:
            wn = freqs / nyq
            if wn <= 1e-4 or wn >= 0.99:
                return y.copy() if kind == "lowpass" and wn >= 0.99 else np.zeros_like(y)
            sos = butter(4, min(wn, 0.95), btype=kind, output="sos")
        return sosfiltfilt(sos, y)

    band = {
        "low": _safe_filt("lowpass", 150.0),
        "mid": _safe_filt("bandpass", [200.0, 5000.0]),
        "wires": _safe_filt("bandpass", [800.0, 5000.0]),
        "high": _safe_filt("highpass", 6000.0),
    }
    total = {k: np.concatenate(([0.0], np.cumsum(v * v))) for k, v in band.items()}

    def level(name: str, start: Any, length: int) -> Any:
        i = np.clip(np.asarray(start, dtype=np.int64), 0, y.size)
        j = np.clip(i + length, 0, y.size)
        return np.sqrt(np.maximum(0.0, total[name][j] - total[name][i]) / max(1, length))

    hop = max(1, int(0.003 * sr))
    at = np.arange(0, y.size, hop)

    def hits(name: str, window: float, gap: float, share: float, floor: float) -> list[int]:
        """Where the band's level jumps: by at least `share` of its loud jumps, and clearly over what still rings."""
        if float(np.max(np.abs(band[name]))) < floor * top:
            return []
        w = max(1, int(window * sr))
        now, before = level(name, at, w), level(name, at - w, w)
        before[at < w] = 0.0
        jump = np.where(now > 1.5 * before, now - before, 0.0)
        peaks = [i for i in range(1, jump.size - 1) if jump[i] > 0 and jump[i] >= jump[i - 1] and jump[i] > jump[i + 1]]
        if not peaks:
            return []
        loud = np.sort(jump[peaks])
        loud = loud[loud > 0.05 * loud[-1]]
        ref = float(np.percentile(loud, 90)) if loud.size >= 10 else float(np.median(loud[-3:]))
        kept: list[int] = []
        for i in sorted((i for i in peaks if jump[i] >= share * ref), key=lambda i: -jump[i]):
            if all(abs(i - k) * hop >= gap * sr for k in kept):
                kept.append(i)
        found = []
        for i in sorted(kept):
            a = max(0, int(at[i]) - w // 2)
            piece = np.abs(band[name][a:int(at[i]) + w + max(1, int(0.01 * sr))])
            if piece.size == 0:
                continue
            found.append(a + int(np.argmax(piece >= 0.3 * float(piece.max()))))
        return found

    kicks = hits("low", 0.020, 0.09, 0.30, 0.03)
    # The click any sound starts with has a little of everything, and so have a snare's body and a hi-hat's rattle:
    # a clip of snares alone, or of hi-hats alone, must not come out with kicks or snares nobody played.
    total["all"] = np.concatenate(([0.0], np.cumsum(y * y)))
    deep = _safe_filt("lowpass", 110.0)
    total["deep"] = np.concatenate(([0.0], np.cumsum(deep * deep)))
    body = max(1, int(0.08 * sr))
    kicks = [k for k in kicks if float(level("low", k, body)) >= 0.1 * float(level("all", k, body))
             and float(level("deep", k, body)) >= 0.4 * float(level("low", k, body))]
    # A snare's body can reach as low as a kick, but its rattle is then as loud as its body, a kick's click never is.
    # Such a hit is a kick too only when it is as deep as the kicks that are plainly kicks.
    lows = {k: float(level("low", k, body)) for k in kicks}
    rattle = [k for k in kicks if float(level("wires", k, max(1, int(0.05 * sr)))) >= 0.8 * lows[k]]
    plainly = [lows[k] for k in kicks if k not in rattle]
    kicks = [k for k in kicks if k not in rattle or (plainly and lows[k] >= 0.6 * float(np.median(plainly)))]
    mids = hits("mid", 0.010, 0.07, 0.50, 0.03)          # (not the ghost notes: a new part puts a snare on each of these)
    hats = hits("high", 0.008, 0.055, 0.07, 0.02)
    hats = [x for x in hats if float(level("high", x, body)) >= 0.01 * float(level("all", x, body))]

    near = max(1, int(0.035 * sr))
    long = max(1, int(0.05 * sr))
    snares: list[int] = []
    if mids:
        k_low = level("low", kicks, long) if kicks else np.zeros(0)
        k_wires = level("wires", kicks, long) if kicks else np.zeros(0)
        alone = [m for m in mids if not any(abs(m - k) <= near for k in kicks)]
        alone = [m for m in alone if float(level("low", m, long)) <= 2.0 * float(level("mid", m, long))]
        if sum(not any(abs(m - x) <= near for m in mids) for x in hats) < 0.25 * len(hats):
            # nothing to tell snares from hi-hats by: every hit has both, so they are all the one or all the other
            alone = [m for m in alone if float(level("mid", m, long)) >= 0.5 * float(level("high", m, long))]
        snares = list(alone)
        if kicks:
            plain = float(np.percentile(k_wires, 25))
            need = max(1.8 * plain, 0.1 * float(np.median(k_low)))
            if alone:
                need = max(need, 0.5 * float(np.median(level("wires", alone, long))))
            snares += [k for k, w in zip(kicks, k_wires) if float(w) >= need and any(abs(m - k) <= near for m in mids)]
    for key, found, name in (("kicks", kicks, "low"), ("snares", snares, "wires"), ("hats", hats, "high")):
        real = [i for i in sorted(found) if i >= pad - int(0.05 * sr)]
        out[key] = [max(0.0, (i - pad) / sr) for i in real]
        if levels is not None:
            levels[key] = [float(v) for v in level(name, real, near)] if real else []
    return out


_DRUM_VOICES = (("kicks", DRUM_KICK), ("snares", DRUM_SNARE), ("hats", DRUM_HAT))
_DRUM_RANGE_DB = 26.0       # how much quieter than a voice's loud hits its softest touch is written


def _drum_notes(mono: np.ndarray, sr: int, bpm: float) -> list[dict[str, Any]]:
    """The notes of a drum recording: a kick, a snare and a hat that sound together are three notes, and each is as
    hard as it is loud beside the others of its own drum."""
    levels: dict[str, list[float]] = {}
    heard = drum_hits(mono, sr, levels)
    beats = float(bpm) / 60.0
    events: list[dict[str, Any]] = []
    for key, note in _DRUM_VOICES:
        at, loud = heard[key], levels.get(key) or []
        if not at:
            continue
        full = max(1e-9, float(np.percentile(loud, 90)))
        for k, t in enumerate(at):
            under = min(0.0, 20.0 * math.log10(max(1e-9, loud[k]) / full))
            velocity = int(round(max(20.0, min(127.0, 112.0 + 127.0 * under / _DRUM_RANGE_DB))))
            until = at[k + 1] - t if k + 1 < len(at) else 1.0
            events.append({
                "note": note,
                "startBeats": round(t * beats, 6),
                "lengthBeats": round(max(0.0625, min(0.25, until * beats)), 6),
                "velocity": velocity,
            })
    events.sort(key=lambda e: (e["startBeats"], e["note"]))
    return events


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
    if isinstance(sr, bool) or not isinstance(sr, (int, float)) or not math.isfinite(sr) or sr <= 0:
        raise ValueError(f"sr must be a positive finite number, got {sr!r}")
    if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or bpm <= 0:
        raise ValueError(f"bpm must be a positive finite number, got {bpm!r}")
    if isinstance(max_slices, bool) or not isinstance(max_slices, int) or max_slices < 1:
        raise ValueError(f"max_slices must be >= 1, got {max_slices!r}")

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


def dettato_available() -> bool:
    """Return True if KobiMusic's optional Dettato multi-instrument transcriber is installed."""
    from hypnomix.ears import midi as ears_midi
    return bool(ears_midi.dettato_available())


def _write_temp_wav(mono: np.ndarray, sr: int, path: Path) -> None:
    """Write a mono float64 buffer to a 16-bit PCM WAV file using stdlib wave."""
    clean = np.nan_to_num(np.asarray(mono, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    peak = float(np.max(np.abs(clean))) if clean.size else 0.0
    scaled = (clean / peak) if peak > 1.0 else clean
    pcm = np.clip(scaled * 32767.0, -32768.0, 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(max(1, int(round(sr))))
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
    for item in raw_notes or ():
        if isinstance(item, (str, bytes, dict)) or not hasattr(item, "__len__"):
            continue
        try:
            if len(item) < 4:
                continue
            start_s = float(item[0])
            end_s = float(item[1])
            pitch_f = float(item[2])
            amp = float(item[3])
        except (TypeError, ValueError, IndexError):
            continue
        if not (math.isfinite(start_s) and math.isfinite(end_s) and math.isfinite(pitch_f)):
            continue
        if not math.isfinite(amp) or amp <= 0.0:
            amp = 0.6
        pitch = int(round(pitch_f))
        meta = item[4] if len(item) > 4 and isinstance(item[4], dict) else {}
        is_drum = bool(meta.get("is_drum"))
        track_name = str(meta.get("track") or "")
        program = int(meta.get("program", 0) or 0)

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
            if mode == "multitrack":
                ev["track_name"] = track_name
        elif mode == "multitrack":
            default_name = "Drums" if is_drum else "Track 1"
            ev["instrument"] = default_name
            ev["track_name"] = default_name
        if mode == "multitrack":
            ev["program"] = program
            ev["is_drum"] = is_drum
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


def _summarize_multitrack_notes(raw_notes: list[tuple[Any, ...]]) -> list[dict[str, Any]]:
    """Summarize instrument + drum tracks from multi-track transcription note tuples."""
    by_track: dict[tuple[str, int, bool], int] = {}
    for item in raw_notes or ():
        meta = item[4] if len(item) > 4 and isinstance(item[4], dict) else {}
        tname = str(meta.get("track") or "Track 1")
        program = int(meta.get("program", 0) or 0)
        is_drum = bool(meta.get("is_drum", False))
        key = (tname, program, is_drum)
        by_track[key] = by_track.get(key, 0) + 1
    return [
        {"name": name, "program": prog, "is_drum": is_drum, "notes": count}
        for (name, prog, is_drum), count in by_track.items()
    ]


def _try_dettato(
    mono: np.ndarray,
    sr: int,
    mode: str,
    bpm: float,
    audio_path: str | Path | None = None,
    device: str = "auto",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    """Attempt multi-instrument + drum neural transcription via KobiMusic's Dettato (Apache-2.0)."""
    try:
        from hypnomix.ears import midi as ears_midi

        if not ears_midi.dettato_available():
            return None
        existing = Path(audio_path) if audio_path is not None else None
        if existing is not None and existing.is_file():
            _, raw_notes = ears_midi.transcribe_dettato(
                str(existing), bpm=float(bpm), device=device
            )
        else:
            with tempfile.TemporaryDirectory(prefix="hypnomix-a2m-dt-") as td:
                wav_path = Path(td) / "input.wav"
                _write_temp_wav(mono, int(sr), wav_path)
                _, raw_notes = ears_midi.transcribe_dettato(
                    str(wav_path), bpm=float(bpm), device=device
                )
        events = _notes_from_muscriptor(raw_notes, float(bpm), mode)
        if not events:
            return None
        return events, _summarize_multitrack_notes(raw_notes)
    except Exception:
        return None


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
    """The app's own extractor: drums by drum_hits(), pitch and chords per onset."""
    if mode == "drums":
        heard = _drum_notes(mono, int(sr), float(bpm))
        if heard:
            return heard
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
        ``'dettato'`` (KobiMusic Dettato multi-instrument + drums, Apache-2.0),
        ``'muscriptor'`` (user-installed MuScriptor CLI), ``'basic_pitch'``
        (Spotify Basic Pitch), or ``'builtin'`` (pure-NumPy extractor).
    """
    if mode not in CONVERT_MODES:
        raise ValueError(f"mode must be one of {CONVERT_MODES}, got {mode!r}")
    if isinstance(sr, bool) or not isinstance(sr, (int, float)) or not math.isfinite(sr) or sr <= 0:
        raise ValueError(f"sr must be a positive finite number, got {sr!r}")
    if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or bpm <= 0:
        raise ValueError(f"bpm must be a positive finite number, got {bpm!r}")
    if backend not in ("auto", "dettato", "muscriptor", "basic_pitch", "builtin"):
        raise ValueError(
            f"backend must be one of ('auto', 'dettato', 'muscriptor', 'basic_pitch', 'builtin'), got {backend!r}"
        )

    mono = _to_mono_float(samples)
    if mono.size == 0 or float(np.max(np.abs(mono))) < 1e-6:
        return {
            "mode": mode,
            "bpm": float(bpm),
            "sr": int(sr),
            "notes": [],
            "engine": "builtin",
        }

    if use_neural and backend in ("auto", "dettato"):
        dt_res = _try_dettato(mono, int(sr), mode, float(bpm), audio_path=audio_path)
        if dt_res:
            dt_events, dt_tracks = dt_res
            return {
                "mode": mode,
                "bpm": float(bpm),
                "sr": int(sr),
                "notes": dt_events,
                "tracks": dt_tracks,
                "engine": "dettato",
            }

    fallback_mode = "harmony" if mode == "multitrack" else mode

    if use_neural and backend in ("auto", "muscriptor"):
        ms_events = _try_muscriptor(mono, int(sr), fallback_mode, float(bpm), audio_path=audio_path)
        if ms_events:
            return {
                "mode": fallback_mode,
                "bpm": float(bpm),
                "sr": int(sr),
                "notes": ms_events,
                "engine": "muscriptor",
            }

    if use_neural and backend in ("auto", "basic_pitch") and fallback_mode in ("melody", "harmony"):
        neural_events = _try_basic_pitch(mono, int(sr), fallback_mode, float(bpm), audio_path=audio_path)
        if neural_events:
            return {
                "mode": fallback_mode,
                "bpm": float(bpm),
                "sr": int(sr),
                "notes": neural_events,
                "engine": "basic_pitch",
            }

    events = _convert_builtin(mono, int(sr), fallback_mode, float(bpm))
    return {
        "mode": fallback_mode,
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
        backend: ``'auto'`` (default), ``'dettato'``, ``'muscriptor'``, ``'basic_pitch'``, or ``'builtin'``.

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
