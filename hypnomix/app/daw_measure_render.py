"""Closed-loop mix render and objective audio measurement for HypnoDAW.

Provides:
- ``measure_audio_array(audio, sr)``: ITU-R BS.1770 Integrated / Short-Term max /
  Momentary max LUFS, 4x True Peak (dBTP), Sample Peak (dBFS), RMS (dBFS), Crest
  Factor (dB), Stereo Phase Correlation [-1..+1], DC Offset (dBFS), duration,
  sample rate, channel count, and 32-band log-spaced spectral balance (20 Hz..20 kHz).
- ``measure_wav_file(wav_path, start_sec=None, end_sec=None)``: load and measure
  an audio file via ``hypnomix.core.dsp``.
- ``render_and_measure(body, engine=None)``: validate excerpt bounds and measure
  either an explicit ``wav_path`` or a short temporary bounce from the connected
  HypnoDAW engine (cleaned up unconditionally in ``finally``).
"""
from __future__ import annotations

import functools
import json
import math
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

from hypnomix.core import dsp

DEFAULT_EXCERPT_SEC = 30.0
MAX_EXCERPT_SEC = 120.0
SPECTRAL_BANDS = 32
SPECTRAL_MIN_HZ = 20.0
SPECTRAL_MAX_HZ = 20000.0
_EXPORT_POLL_TIMEOUT_SEC = 60.0
_EXPORT_POLL_INTERVAL_SEC = 0.1
_BS1770_WEIGHTS = (1.0, 1.0, 1.0, 1.41, 1.41)
_SILENCE_LUFS = -70.0
_SPECTRUM_FLOOR_DB = -120.0
_FFT_BATCH_FRAMES = 16
_CORR_BLOCK = 65536


def _to_2d_audio(audio: Any) -> np.ndarray:
    if isinstance(audio, np.ndarray) and audio.dtype in (np.float32, np.float64):
        arr = audio
    else:
        arr = np.asarray(audio, dtype=np.float64)
    if arr.ndim == 1:
        arr = arr[:, None]
    elif arr.ndim != 2:
        raise ValueError("audio must be a 1D (samples,) or 2D (samples, channels) array")
    if arr.shape[0] == 0 or arr.shape[1] == 0:
        raise ValueError("audio array is empty")
    if arr.shape[1] > dsp.MAX_CHANNELS:
        raise ValueError(f"audio has {arr.shape[1]} channels; maximum supported is {dsp.MAX_CHANNELS}")
    bad_count, first = dsp.broken_samples(arr)
    if bad_count:
        raise ValueError(f"audio contains {bad_count} non-finite sample(s) (first at sample {first})")
    return np.ascontiguousarray(arr)


def _validate_sr(sr: Any) -> int:
    if isinstance(sr, bool) or not isinstance(sr, (int, float)):
        raise ValueError("sample rate must be a finite number")
    sr_f = float(sr)
    if not math.isfinite(sr_f) or sr_f < 8000.0 or sr_f > 384000.0:
        raise ValueError(f"sample rate out of supported range (8000..384000 Hz): {sr!r}")
    return int(round(sr_f))


@functools.lru_cache(maxsize=16)
def _cached_k_meter_spec(sr: int) -> tuple[np.ndarray, float, float]:
    """Return (fused_2x6_sos_float64, block_size_sec, overlap) matching pyloudnorm.Meter(sr)."""
    meter = dsp.pyln.Meter(sr)
    sos_rows = []
    for f in meter._filters.values():
        b = np.asarray(f.b, dtype=np.float64)
        a = np.asarray(f.a, dtype=np.float64)
        sos_rows.append(np.concatenate([b / a[0], a / a[0]]))
    return np.ascontiguousarray(np.vstack(sos_rows), dtype=np.float64), float(meter.block_size), float(meter.overlap)


@functools.lru_cache(maxsize=1)
def _polyphase_4x_kernel() -> tuple[np.ndarray, float, float]:
    """Exact 4x polyphase FIR kernel matching scipy.signal.resample_poly(x, 4, 1) -> (H123_f32, h0_center, l1_max)."""
    from scipy import signal as sp_sig
    half_len = 40
    h = sp_sig.firwin(2 * half_len + 1, 0.25, window=("kaiser", 5.0)) * 4.0
    h123 = np.ascontiguousarray(
        np.column_stack([h[1::4][::-1], h[2::4][::-1], h[3::4][::-1]]),
        dtype=np.float32,
    )
    h0_center = float(h[half_len])
    l1_max = float(max(np.sum(np.abs(h[1::4])), np.sum(np.abs(h[2::4])), np.sum(np.abs(h[3::4]))))
    return h123, h0_center, l1_max


def _k_weighted_loudness(y: np.ndarray, sr: int) -> tuple[float, float, float]:
    """Return (integrated_lufs, short_term_max_lufs, momentary_max_lufs) in ONE fused SOS BS.1770 pass."""
    n_samples, n_ch = y.shape
    mom_win = int(round(0.4 * sr))
    if n_samples < int(0.4 * sr) or n_samples < mom_win:
        return _SILENCE_LUFS, _SILENCE_LUFS, _SILENCE_LUFS

    sos, t_g, overlap = _cached_k_meter_spec(sr)
    sosfilt = dsp.sosfilt
    wsq = np.zeros(n_samples, dtype=np.float64)
    for ch in range(n_ch):
        ch_buf = sosfilt(sos, np.asarray(y[:, ch], dtype=np.float64))
        g = _BS1770_WEIGHTS[ch] if ch < len(_BS1770_WEIGHTS) else 1.0
        np.multiply(ch_buf, ch_buf, out=ch_buf)
        if g != 1.0:
            ch_buf *= g
        wsq += ch_buf

    cs = np.empty(n_samples + 1, dtype=np.float64)
    cs[0] = 0.0
    np.cumsum(wsq, dtype=np.float64, out=cs[1:])

    # 1) ITU-R BS.1770-4 gated integrated loudness (vectorized, exact match to pyloudnorm.Meter.integrated_loudness)
    step = 1.0 - overlap                # 0.25 -> 100 ms hop
    dur_s = n_samples / float(sr)
    num_blocks = int(np.round((dur_s - t_g) / (t_g * step)) + 1)
    if num_blocks <= 0:
        int_lufs = _SILENCE_LUFS
    else:
        j_range = np.arange(num_blocks, dtype=np.float64)
        lo_idx = (t_g * (j_range * step) * sr).astype(np.int64)
        hi_idx = np.minimum(n_samples, (t_g * (j_range * step + 1.0) * sr).astype(np.int64))
        wz = (cs[hi_idx] - cs[lo_idx]) / (t_g * float(sr))
        with np.errstate(divide="ignore", invalid="ignore"):
            block_l = -0.691 + 10.0 * np.log10(wz)
        abs_mask = block_l >= -70.0
        if not np.any(abs_mask):
            int_lufs = _SILENCE_LUFS
        else:
            mean_abs = float(np.mean(wz[abs_mask]))
            if not math.isfinite(mean_abs) or mean_abs <= 0.0:
                int_lufs = _SILENCE_LUFS
            else:
                gamma_r = -0.691 + 10.0 * math.log10(mean_abs) - 10.0
                rel_mask = (block_l > gamma_r) & (block_l > -70.0)
                if not np.any(rel_mask):
                    int_lufs = _SILENCE_LUFS
                else:
                    mean_rel = float(np.mean(wz[rel_mask]))
                    if not math.isfinite(mean_rel) or mean_rel <= 0.0:
                        int_lufs = _SILENCE_LUFS
                    else:
                        v = -0.691 + 10.0 * math.log10(mean_rel)
                        int_lufs = v if math.isfinite(v) else _SILENCE_LUFS

    # 2) Short-term max (3.0 s) and Momentary max (0.4 s) sliding windows
    hop = max(1, int(round(0.1 * sr)))

    def _window_max(win_sec: float) -> float:
        win = min(n_samples, max(1, int(round(win_sec * sr))))
        starts = np.arange(0, n_samples - win + 1, hop, dtype=np.int64)
        last_start = n_samples - win
        if starts.size == 0 or starts[-1] != last_start:
            starts = np.append(starts, last_start)
        ms = (cs[starts + win] - cs[starts]) / float(win)
        peak_ms = float(np.max(ms)) if ms.size else 0.0
        if not math.isfinite(peak_ms) or peak_ms <= 1e-12:
            return _SILENCE_LUFS
        val = -0.691 + 10.0 * math.log10(peak_ms)
        if not math.isfinite(val):
            return _SILENCE_LUFS
        return max(_SILENCE_LUFS, val)

    short_term = _window_max(3.0)
    momentary = _window_max(0.4)
    return int_lufs, short_term, momentary


def _k_weighted_max_lufs(y: np.ndarray, sr: int) -> tuple[float, float]:
    """Return (short_term_max_lufs, momentary_max_lufs) via ITU-R BS.1770 K-weighting."""
    _, short_term, momentary = _k_weighted_loudness(y, sr)
    return short_term, momentary


@functools.lru_cache(maxsize=16)
def _spectral_plan(sr: int, n_fft: int) -> tuple[np.ndarray, np.ndarray, tuple[tuple[int, float, float, float, int, int, int, float], ...]]:
    """Precompute Hann window (float32), Parseval bin weights (float64), and 32 log-band bin ranges."""
    win_f64 = np.hanning(n_fft)
    win_energy = float(np.sum(win_f64 ** 2))
    window_f32 = win_f64.astype(np.float32)

    weights = np.full(n_fft // 2 + 1, 2.0, dtype=np.float64)
    weights[0] = 1.0
    weights[-1] = 1.0
    norm_weights = weights / (float(n_fft) * win_energy)

    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    nyquist = sr * 0.5
    bin_df = float(sr) / float(n_fft)
    edges = np.geomspace(SPECTRAL_MIN_HZ, SPECTRAL_MAX_HZ, SPECTRAL_BANDS + 1)

    bands_meta = []
    for idx in range(SPECTRAL_BANDS):
        lo = float(edges[idx])
        hi = float(edges[idx + 1])
        center = math.sqrt(lo * hi)
        if lo >= nyquist:
            bands_meta.append((idx, round(lo, 2), round(hi, 2), round(center, 2), -1, -1, -1, 0.0))
            continue
        if idx == SPECTRAL_BANDS - 1:
            mask = (freqs >= lo) & (freqs <= min(hi, nyquist))
        else:
            mask = (freqs >= lo) & (freqs < hi)
        hits = np.flatnonzero(mask)
        if hits.size:
            bands_meta.append((idx, round(lo, 2), round(hi, 2), round(center, 2), int(hits[0]), int(hits[-1]) + 1, -1, 0.0))
        else:
            nearest = int(np.argmin(np.abs(freqs - center)))
            scale = max(0.0, (hi - lo) / max(bin_df, 1e-9))
            bands_meta.append((idx, round(lo, 2), round(hi, 2), round(center, 2), -1, -1, nearest, scale))
    return window_f32, norm_weights, tuple(bands_meta)


def _spectral_balance_32(y: np.ndarray, sr: int) -> list[dict[str, float | int]]:
    """Compute 32-band log-spaced (20 Hz..20 kHz) RMS spectral balance in dBFS.

    Averages channel power spectra so out-of-phase stereo content is preserved
    instead of cancelling on mono sum. Processes frames in bounded float32 batches
    to keep peak memory tiny while maintaining < 0.001 dB parity with float64.
    """
    from scipy import fft as sp_fft
    n_fft = 32768 if sr > 96000 else 16384
    window_f32, norm_weights, bands_meta = _spectral_plan(sr, n_fft)
    hop = n_fft // 2

    n_samples, n_ch = y.shape
    spec_acc = np.zeros(n_fft // 2 + 1, dtype=np.float64)
    batch_buf = np.empty((_FFT_BATCH_FRAMES, n_fft), dtype=np.float32)

    for ch in range(n_ch):
        sig = np.asarray(y[:, ch], dtype=np.float32)
        if len(sig) < n_fft:
            sig = np.pad(sig, (0, n_fft - len(sig)))
        frames = np.lib.stride_tricks.sliding_window_view(sig, n_fft)[::hop]
        if frames.shape[0] == 0:
            frames = sig[:n_fft][None, :]
        n_frames = frames.shape[0]
        ch_acc = np.zeros(n_fft // 2 + 1, dtype=np.float64)
        for a in range(0, n_frames, _FFT_BATCH_FRAMES):
            b = min(n_frames, a + _FFT_BATCH_FRAMES)
            k = b - a
            wb = batch_buf[:k]
            np.multiply(frames[a:b], window_f32, out=wb)
            X = sp_fft.rfft(wb, axis=1)
            re = X.real
            im = X.imag
            # Accumulate real^2 + imag^2 in float64 directly (native float32 SIMD pocketfft, no sqrt)
            ch_acc += np.sum(re * re + im * im, axis=0, dtype=np.float64)
        spec_acc += ch_acc / float(n_frames)

    spec_norm = (spec_acc / float(n_ch)) * norm_weights

    bands: list[dict[str, float | int]] = []
    for idx, lo_r, hi_r, center_r, b0, b1, nearest, scale in bands_meta:
        if b0 >= 0:
            p = float(np.sum(spec_norm[b0:b1]))
        elif nearest >= 0:
            p = float(spec_norm[nearest]) * scale
        else:
            p = 0.0
        if p <= 0.0 or not math.isfinite(p):
            band_db = _SPECTRUM_FLOOR_DB
        else:
            band_db = max(_SPECTRUM_FLOOR_DB, 10.0 * math.log10(p))
        bands.append({
            "band": idx,
            "low_hz": lo_r,
            "high_hz": hi_r,
            "center_hz": center_r,
            "db": round(band_db, 2),
        })
    return bands


def _true_peak_4x(y: np.ndarray, sr: int, peak_lin: float | None = None) -> float:
    """Polyphase BLAS 4x oversampled True Peak (dBTP), matching dsp.true_peak within < 0.001 dB."""
    base_peak = peak_lin if peak_lin is not None else max(abs(float(y.min())), abs(float(y.max())))
    if sr >= 176400 or base_peak <= 1e-12:
        return float(dsp.db(base_peak))

    h123, h0_center, l1_max = _polyphase_4x_kernel()
    best = base_peak * h0_center
    n_samples, n_ch = y.shape
    chunk = 32768
    pad_l = 9
    pad_r = 10
    buf = np.empty(chunk + pad_l + pad_r, dtype=np.float32)

    for ch in range(n_ch):
        col = y[:, ch]
        for a in range(0, n_samples, chunk):
            b = min(n_samples, a + chunk)
            k = b - a
            lo = a - pad_l
            hi = b + pad_r
            src_lo = 0 if lo < 0 else lo
            src_hi = n_samples if hi > n_samples else hi
            # Mathematical upper bound via Hölder's inequality: skip quiet chunks with zero error
            raw_slice = col[src_lo:src_hi]
            seg_max = max(abs(float(raw_slice.min())), abs(float(raw_slice.max())))
            if seg_max * l1_max <= best:
                continue
            seg = buf[: k + pad_l + pad_r]
            dst_lo = src_lo - lo
            dst_hi = dst_lo + (src_hi - src_lo)
            if dst_lo > 0:
                seg[:dst_lo] = 0.0
            seg[dst_lo:dst_hi] = raw_slice
            if dst_hi < seg.size:
                seg[dst_hi:] = 0.0
            win = np.lib.stride_tricks.sliding_window_view(seg, 20)
            out123 = win @ h123
            pk = max(abs(float(out123.min())), abs(float(out123.max())))
            if pk > best:
                best = pk
    return float(dsp.db(best))


def _stereo_correlation_fast(y: np.ndarray, mean_ch: np.ndarray) -> float:
    """Zero-copy, numerically stable stereo phase correlation matching dsp.correlation."""
    if y.shape[1] < 2:
        return 1.0
    a = y[:, 0]
    b = y[:, 1]
    n = y.shape[0]
    ma = float(mean_ch[0])
    mb = float(mean_ch[1])
    saa = 0.0
    sbb = 0.0
    sab = 0.0
    for i in range(0, n, _CORR_BLOCK):
        j = min(n, i + _CORR_BLOCK)
        da = a[i:j].astype(np.float64, copy=True)
        da -= ma
        db_ = b[i:j].astype(np.float64, copy=True)
        db_ -= mb
        saa += float(np.dot(da, da))
        sbb += float(np.dot(db_, db_))
        sab += float(np.dot(da, db_))
    std_a = math.sqrt(max(0.0, saa / float(n)))
    std_b = math.sqrt(max(0.0, sbb / float(n)))
    if std_a < 1e-9 or std_b < 1e-9:
        return 1.0
    denom = math.sqrt(saa * sbb)
    if denom <= 0.0 or not math.isfinite(denom):
        return 1.0
    corr = sab / denom
    if not math.isfinite(corr):
        return 1.0
    return max(-1.0, min(1.0, corr))


def _count_clicks_per_channel(y: np.ndarray, sr: int, ratio: float = 12.0, floor: float | None = None) -> int:
    """Fast per-channel 2nd-difference click/pop detector.

    The local RMS of the 2nd difference excludes the few samples around the
    candidate, otherwise the click inflates its own reference window and a step
    can never pass the ratio test. The absolute floor is relative to the
    channel's own level, so a plain gain change does not change the count.
    """
    from scipy.ndimage import uniform_filter1d

    n_samples, n_ch = y.shape
    if n_samples < 4 or sr <= 0:
        return 0
    win = max(8, int(0.01 * sr))
    centre = 5
    gap = max(1, int(0.005 * sr))
    total_clicks = 0
    for ch in range(n_ch):
        col = np.asarray(y[:, ch], dtype=np.float64)
        ch_rms = float(np.sqrt(np.mean(col * col))) if col.size else 0.0
        ch_floor = float(floor) if floor is not None else max(1e-5, 0.1 * ch_rms)
        d2 = np.abs(np.diff(col, 2))
        sq = d2 * d2
        wide = uniform_filter1d(sq, win, mode="nearest") * win
        near = uniform_filter1d(sq, centre, mode="nearest") * centre
        loc = (wide - near) / float(win - centre)
        np.maximum(loc, 0.0, out=loc)
        np.sqrt(loc, out=loc)
        loc += 1e-9 + 1e-5 * ch_rms
        np.divide(d2, loc, out=loc)
        mask = (loc > ratio) & (d2 > ch_floor)
        hits = np.flatnonzero(mask)
        if hits.size > 0:
            total_clicks += 1 + int(np.sum(np.diff(hits) > gap))
    return total_clicks


def measure_audio_array(audio: Any, sr: int) -> dict[str, Any]:
    """Measure objective loudness, peak, phase, DC, and 32-band spectral metrics."""
    sr_int = _validate_sr(sr)
    y = _to_2d_audio(audio)
    n_samples, n_ch = y.shape

    # Peak, RMS, and DC without allocating full-buffer copies of np.abs(y) or y**2
    peak_lin = max(abs(float(y.min())), abs(float(y.max())))
    int_lufs, st_max_lufs, mom_max_lufs = _k_weighted_loudness(y, sr_int)
    tp_dbtp = _true_peak_4x(y, sr_int, peak_lin=peak_lin)
    sp_dbfs = float(dsp.db(peak_lin))
    if y.dtype == np.float64:
        flat = y.ravel()
        mean_sq = float(np.dot(flat, flat)) / float(y.size)
    else:
        # Accumulate in float64 blocks to avoid float32 dot precision loss on long clips
        sq_sum = 0.0
        for i in range(0, n_samples, _CORR_BLOCK):
            blk = y[i : i + _CORR_BLOCK].astype(np.float64, copy=False).ravel()
            sq_sum += float(np.dot(blk, blk))
        mean_sq = sq_sum / float(y.size)
    rms = float(10.0 * math.log10(mean_sq + 1e-20))
    crest_db = 0.0 if peak_lin <= 1e-12 else max(0.0, sp_dbfs - rms)

    mean_ch = np.mean(y, axis=0, dtype=np.float64)
    corr = _stereo_correlation_fast(y, mean_ch)
    dc_lin = float(np.max(np.abs(mean_ch)))
    dc_dbfs = float(dsp.db(dc_lin))
    spectrum = _spectral_balance_32(y, sr_int)
    click_count = _count_clicks_per_channel(y, sr_int)

    return {
        "integrated_lufs": round(int_lufs, 3),
        "short_term_max_lufs": round(st_max_lufs, 3),
        "momentary_max_lufs": round(mom_max_lufs, 3),
        "true_peak_dbtp": round(tp_dbtp, 3),
        "sample_peak_dbfs": round(sp_dbfs, 3),
        "rms_dbfs": round(rms, 3),
        "crest_factor_db": round(crest_db, 3),
        "stereo_correlation": round(corr, 4),
        "dc_offset_dbfs": round(dc_dbfs, 3),
        "click_count": int(click_count),
        "duration_sec": round(n_samples / float(sr_int), 4),
        "sample_rate": sr_int,
        "channels": int(n_ch),
        "spectral_balance": spectrum,
    }


def measure_wav_file(
    wav_path: str | Path,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> dict[str, Any]:
    """Load an audio file (or just the requested excerpt via SoundFile seek) and measure it."""
    path_str = str(wav_path)
    p = Path(path_str)
    if p.is_file():
        try:
            with dsp.sf.SoundFile(path_str) as sf_f:
                sr = int(sf_f.samplerate)
                n_samples = int(sf_f.frames)
                n_ch = int(sf_f.channels)
                if n_samples <= 0:
                    raise dsp.AudioReadError(
                        f"can't read '{p}' as audio: it has no audio in it (zero length); export it again"
                    )
                if n_ch > dsp.MAX_CHANNELS:
                    raise dsp.AudioReadError(
                        f"can't read '{p}' as audio: it has {n_ch} channels and HypnoMix reads up to "
                        f"{dsp.MAX_CHANNELS}; export it as stereo or mono"
                    )
                lo = 0
                hi = n_samples
                if start_sec is not None:
                    lo = int(round(start_sec * sr))
                    if lo >= n_samples:
                        raise ValueError(
                            f"start_sec ({start_sec:.2f} s) is past the end of the audio ({n_samples / sr:.2f} s)"
                        )
                if end_sec is not None:
                    hi = min(n_samples, int(round(end_sec * sr)))
                if hi <= lo:
                    raise ValueError("requested audio excerpt is empty")
                sf_f.seek(lo)
                seg = sf_f.read(hi - lo, dtype="float32", always_2d=True)
            if len(seg) == 0:
                raise ValueError("requested audio excerpt is empty")
            return measure_audio_array(seg, sr)
        except (ValueError, dsp.AudioReadError):
            raise
        except Exception:
            # Non-soundfile formats (e.g. mp3/m4a decoded via ffmpeg): fall back to dsp.load()
            pass

    y, sr = dsp.load(path_str)
    n_samples = len(y)
    lo = 0
    hi = n_samples
    if start_sec is not None:
        lo = int(round(start_sec * sr))
        if lo >= n_samples:
            raise ValueError(
                f"start_sec ({start_sec:.2f} s) is past the end of the audio ({n_samples / sr:.2f} s)"
            )
    if end_sec is not None:
        hi = min(n_samples, int(round(end_sec * sr)))
    if hi <= lo:
        raise ValueError("requested audio excerpt is empty")
    return measure_audio_array(y[lo:hi], sr)


def _parse_finite(body: dict[str, Any], key: str) -> float | None:
    if key not in body or body[key] is None or body[key] == "":
        return None
    val = body[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{key} must be a finite number")
    f = float(val)
    if not math.isfinite(f):
        raise ValueError(f"{key} must be a finite number")
    return f


def _unwrap_tool_result(res: Any) -> dict[str, Any]:
    if not isinstance(res, dict):
        return {}
    if res.get("isError"):
        txt = "".join(c.get("text", "") for c in (res.get("content") or []) if isinstance(c, dict)).strip()
        raise RuntimeError(txt or "engine tool call failed")
    sc = res.get("structuredContent")
    if isinstance(sc, dict):
        return sc
    txt = "".join(c.get("text", "") for c in (res.get("content") or []) if isinstance(c, dict)).strip()
    if txt:
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    return {}


def _engine_tool(engine: Any, tool_name: str, args: dict[str, Any], timeout: float = 45.0) -> dict[str, Any]:
    res = engine.call("tools/call", {"name": tool_name, "arguments": args}, timeout=timeout)
    return _unwrap_tool_result(res)


def _export_args_for_engine(
    engine: Any,
    out_wav: Path,
    start_samples: int,
    end_samples: int,
) -> tuple[dict[str, Any], bool]:
    """Build session_export_mix arguments matching the engine's declared schema."""
    args: dict[str, Any] = {"path": str(out_wav)}
    tools: list[Any] = []
    if hasattr(engine, "tools"):
        try:
            tools = engine.tools() or []
        except Exception:
            tools = []
    tool = next((t for t in tools if isinstance(t, dict) and t.get("name") == "session_export_mix"), None)
    props = ((tool or {}).get("inputSchema") or {}).get("properties") or (tool or {}).get("properties") or {}

    bd = props.get("bit_depth")
    if isinstance(bd, dict):
        enum = bd.get("enum")
        if (isinstance(enum, list) and 32 in enum) or (enum is None and bd.get("type") == "integer"):
            args["bit_depth"] = 32
    sf_prop = props.get("sample_format")
    if isinstance(sf_prop, dict) and isinstance(sf_prop.get("enum"), list):
        for cand in ("float32", "f32", "float"):
            if cand in sf_prop["enum"]:
                args["sample_format"] = cand
                break

    passed_range = False
    if not props or ("start_samples" in props and "end_samples" in props):
        args["start_samples"] = int(max(0, start_samples))
        args["end_samples"] = int(max(start_samples + 1, end_samples))
        passed_range = True
    return args, passed_range


def _resolve_bounds(
    body: dict[str, Any],
    default_bpm: float = 120.0,
    default_bpb: float = 4.0,
    ruler: Any = None,
) -> tuple[float, float, bool]:
    """Validate and resolve excerpt time bounds -> (start_sec, end_sec, explicit_end). ruler: the song's own bars
    (daw_midi_clip_length.Ruler), used where the caller did not say the tempo and the meter himself."""
    start_sec = _parse_finite(body, "start_sec")
    end_sec = _parse_finite(body, "end_sec")
    start_bar = _parse_finite(body, "start_bar")
    end_bar = _parse_finite(body, "end_bar")
    duration_sec = _parse_finite(body, "duration_sec")
    bpm = _parse_finite(body, "bpm")
    bpb = _parse_finite(body, "beats_per_bar")

    if bpm is not None and (bpm <= 0.0 or bpm > 999.0):
        raise ValueError("bpm must be between 0 and 999")
    if bpb is not None and (bpb <= 0.0 or bpb > 32.0):
        raise ValueError("beats_per_bar must be between 0 and 32")

    eff_bpm = bpm if bpm is not None else (default_bpm if default_bpm > 0 else 120.0)
    eff_bpb = bpb if bpb is not None else (default_bpb if default_bpb > 0 else 4.0)
    bar_sec = (60.0 / eff_bpm) * eff_bpb

    def bar_at(bar: float) -> float:
        return ruler.bar_seconds(bar) if ruler is not None and bpm is None and bpb is None else (bar - 1.0) * bar_sec

    if start_sec is not None and start_bar is not None:
        raise ValueError("provide either start_sec or start_bar, not both")
    if end_sec is not None and end_bar is not None:
        raise ValueError("provide either end_sec or end_bar, not both")
    if (end_sec is not None or end_bar is not None) and duration_sec is not None:
        raise ValueError("provide either end_sec/end_bar or duration_sec, not both")

    if start_sec is not None and start_sec < 0.0:
        raise ValueError("start_sec must be >= 0")
    if end_sec is not None and end_sec <= 0.0:
        raise ValueError("end_sec must be > 0")
    if start_bar is not None and start_bar < 1.0:
        raise ValueError("start_bar must be >= 1")
    if end_bar is not None and end_bar <= 1.0:
        raise ValueError("end_bar must be > 1")
    if duration_sec is not None and (duration_sec <= 0.0 or duration_sec > MAX_EXCERPT_SEC):
        raise ValueError(f"duration_sec must be > 0 and <= {MAX_EXCERPT_SEC:.0f} s")

    if start_bar is not None:
        start_s = bar_at(start_bar)
    elif start_sec is not None:
        start_s = start_sec
    else:
        start_s = 0.0

    explicit_end = False
    if end_bar is not None:
        if start_bar is not None and end_bar <= start_bar:
            raise ValueError("end_bar must be greater than start_bar")
        end_s = bar_at(end_bar)
        explicit_end = True
    elif end_sec is not None:
        end_s = end_sec
        explicit_end = True
    elif duration_sec is not None:
        end_s = start_s + duration_sec
        explicit_end = True
    else:
        end_s = start_s + DEFAULT_EXCERPT_SEC

    if end_s <= start_s:
        raise ValueError("end time must be greater than start time")
    span = end_s - start_s
    if span > MAX_EXCERPT_SEC:
        raise ValueError(f"excerpt length ({span:.1f} s) exceeds maximum {MAX_EXCERPT_SEC:.0f} s")
    return start_s, end_s, explicit_end


def render_stub_warnings(engine: Any) -> list[str]:
    """Lines about plug-ins that did nothing in a render just made by the engine: a stub it loaded switched off, a
    sampler whose filter is Off under cutoff automation, or the note that the check could not be made. Never raises."""
    from hypnomix.app import render_stubs as RS

    def call(name: str, args: dict[str, Any]) -> Any:
        return _engine_tool(engine, name, args, timeout=15.0)

    lines: list[str] = []
    try:
        lines += RS.render_report_lines(RS.check_render_stubs(call))
    except Exception as exc:                            # noqa: BLE001
        lines.append(RS.could_not_check_text(exc))
    try:
        lines += RS.sampler_filter_warnings(call)["warnings"]
    except Exception:                                   # noqa: BLE001
        pass
    return lines


def render_and_measure(body: dict[str, Any] | None, engine: Any = None) -> tuple[int, dict[str, Any]]:
    """Measure an existing audio file or render a short excerpt from the connected engine."""
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    raw_wav = body.get("wav_path")
    if raw_wav is not None and raw_wav != "":
        if not isinstance(raw_wav, str) or "\x00" in raw_wav:
            return 400, {"ok": False, "error": "wav_path must be a valid file path string"}
        wav_path = raw_wav.strip()
    else:
        wav_path = ""

    # Pre-validate bounds before touching files or engine
    try:
        start_s, end_s, explicit_end = _resolve_bounds(body)
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}

    if wav_path:
        try:                                          # "~nobody/x.wav" or a name too long for the disk: not found
            p = Path(wav_path).expanduser()
            found = p.is_file()
        except (OSError, RuntimeError, ValueError, TypeError):
            found = False
        if not found:
            return 404, {"ok": False, "error": f"Audio file not found: {wav_path}"}
        try:
            metrics = measure_wav_file(p, start_sec=start_s, end_sec=end_s)
        except (ValueError, dsp.AudioReadError, OSError, RuntimeError) as e:    # RuntimeError: a damaged audio file
            return 400, {"ok": False, "error": str(e)}
        return 200, {
            "ok": True,
            "source": "wav_file",
            "path": str(p),
            "range": {"start_sec": round(start_s, 4), "end_sec": round(start_s + metrics["duration_sec"], 4)},
            "metrics": metrics,
        }

    if engine is None or not callable(getattr(engine, "connected", None)) or not engine.connected():
        return 400, {
            "ok": False,
            "error": (
                "No wav_path was provided and the HypnoDAW engine is not connected. "
                "Provide wav_path or start the engine to render and measure an excerpt."
            ),
        }

    # Connected engine bounce into a temporary scratch WAV cleaned up unconditionally in finally:
    sr = 48000
    bpm = 120.0
    bpb = 4.0
    try:
        info = _engine_tool(engine, "session_get_info", {}, timeout=10.0)
        # the engine's answer is checked like the page's: an "inf" tempo used to make every bar zero seconds long
        def _ok(v, lo, hi):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi
        if _ok(info.get("sampleRate"), 8000, 384000):
            sr = int(info["sampleRate"])
        if _ok(info.get("tempoBpm"), 1.0, 999.0):
            bpm = float(info["tempoBpm"])
        ts = info.get("timeSignature")
        if isinstance(ts, dict) and _ok(ts.get("numerator"), 1, 64):
            bpb = float(ts["numerator"])
    except Exception:
        pass
    ruler = None
    if body.get("start_bar") is not None or body.get("end_bar") is not None:      # the tempo above is the one at the playhead
        from hypnomix.app import daw_midi_clip_length as MCL
        try:
            ruler = MCL.ruler(_engine_tool(engine, "tempo_get_map", {}, timeout=10.0))
        except Exception:
            ruler = None

    try:
        start_s, end_s, explicit_end = _resolve_bounds(body, default_bpm=bpm, default_bpb=bpb, ruler=ruler)
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}

    start_samples = int(round(start_s * sr))
    end_samples = int(round(end_s * sr))
    tmp_dir = tempfile.mkdtemp(prefix="hypnomix-measure-")
    try:
        out_wav = Path(tmp_dir) / "excerpt.wav"
        export_args, passed_range = _export_args_for_engine(engine, out_wav, start_samples, end_samples)
        try:
            r = _engine_tool(engine, "session_export_mix", export_args, timeout=45.0)
            jid = r.get("jobId") or r.get("job_id")
            t0 = time.monotonic()
            while r.get("state") == "running":
                if time.monotonic() - t0 > _EXPORT_POLL_TIMEOUT_SEC:
                    return 504, {"ok": False, "error": "Engine mix bounce timed out while measuring excerpt."}
                time.sleep(_EXPORT_POLL_INTERVAL_SEC)
                r = _engine_tool(engine, "export_status", {"job_id": jid} if jid else {}, timeout=15.0)
        except Exception as e:
            return 502, {"ok": False, "error": f"Engine mix bounce failed: {e}"}

        if r.get("state") not in (None, "done", "ok") or not out_wav.is_file():
            reason = r.get("error") or r.get("state") or "bounce file was not written"
            return 502, {"ok": False, "error": f"Engine mix bounce did not complete: {reason}"}

        try:
            # If the engine did not support range arguments and exported the full mix, slice the excerpt here.
            if not passed_range:
                metrics = measure_wav_file(out_wav, start_sec=start_s, end_sec=end_s)
            else:
                metrics = measure_wav_file(out_wav, start_sec=0.0, end_sec=end_s - start_s)
        except (ValueError, dsp.AudioReadError, OSError, RuntimeError) as e:    # RuntimeError: a damaged bounce
            return 400, {"ok": False, "error": str(e)}

        out = {
            "ok": True,
            "source": "engine_bounce",
            "range": {"start_sec": round(start_s, 4), "end_sec": round(start_s + metrics["duration_sec"], 4)},
            "metrics": metrics,
        }
        warnings = render_stub_warnings(engine)         # a plug-in the engine held off did nothing in this bounce
        if warnings:
            out["render_warnings"] = warnings
        return 200, out
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
