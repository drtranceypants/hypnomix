"""Closed-loop mix render and objective audio measurement for HypnoMix Studio.

Provides:
- ``measure_audio_array(audio, sr)``: ITU-R BS.1770 Integrated / Short-Term max /
  Momentary max LUFS, 4x True Peak (dBTP), Sample Peak (dBFS), RMS (dBFS), Crest
  Factor (dB), Stereo Phase Correlation [-1..+1], DC Offset (dBFS), duration,
  sample rate, channel count, and 32-band log-spaced spectral balance (20 Hz..20 kHz).
- ``measure_wav_file(wav_path, start_sec=None, end_sec=None)``: load and measure
  an audio file via ``hypnomix.core.dsp``.
- ``render_and_measure(body, engine=None)``: validate excerpt bounds and measure
  either an explicit ``wav_path`` or a short temporary bounce from the connected
  HypnoMix Studio engine (cleaned up unconditionally in ``finally``).
"""
from __future__ import annotations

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


def _to_2d_audio(audio: Any) -> np.ndarray:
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
    return np.ascontiguousarray(arr, dtype=np.float64)


def _validate_sr(sr: Any) -> int:
    if isinstance(sr, bool) or not isinstance(sr, (int, float)):
        raise ValueError("sample rate must be a finite number")
    sr_f = float(sr)
    if not math.isfinite(sr_f) or sr_f < 8000.0 or sr_f > 384000.0:
        raise ValueError(f"sample rate out of supported range (8000..384000 Hz): {sr!r}")
    return int(round(sr_f))


def _k_weighted_max_lufs(y: np.ndarray, sr: int) -> tuple[float, float]:
    """Return (short_term_max_lufs, momentary_max_lufs) via ITU-R BS.1770 K-weighting."""
    n_samples, n_ch = y.shape
    mom_win = int(round(0.4 * sr))
    if n_samples < mom_win:
        return _SILENCE_LUFS, _SILENCE_LUFS

    meter = dsp.pyln.Meter(sr)
    kw = y.copy()
    for _, filter_stage in meter._filters.items():
        for ch in range(n_ch):
            kw[:, ch] = filter_stage.apply_filter(kw[:, ch])

    wsq = np.zeros(n_samples, dtype=np.float64)
    for ch in range(n_ch):
        g = _BS1770_WEIGHTS[ch] if ch < len(_BS1770_WEIGHTS) else 1.0
        wsq += g * (kw[:, ch] ** 2)

    cs = np.concatenate((np.zeros(1, dtype=np.float64), np.cumsum(wsq, dtype=np.float64)))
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
    return short_term, momentary


def _spectral_balance_32(y: np.ndarray, sr: int) -> list[dict[str, float | int]]:
    """Compute 32-band log-spaced (20 Hz..20 kHz) RMS spectral balance in dBFS.

    Averages channel power spectra so out-of-phase stereo content is preserved
    instead of cancelling on mono sum.
    """
    n_fft = 32768 if sr > 96000 else 16384
    window = np.hanning(n_fft)
    win_energy = float(np.sum(window ** 2))
    hop = n_fft // 2

    n_samples, n_ch = y.shape
    spec_acc = np.zeros(n_fft // 2 + 1, dtype=np.float64)
    for ch in range(n_ch):
        sig = y[:, ch]
        if len(sig) < n_fft:
            sig = np.pad(sig, (0, n_fft - len(sig)))
        frames = np.lib.stride_tricks.sliding_window_view(sig, n_fft)[::hop]
        if frames.shape[0] == 0:
            frames = sig[:n_fft][None, :]
        windowed = frames * window[None, :]
        power = (np.abs(np.fft.rfft(windowed, axis=1)) ** 2).mean(axis=0)
        spec_acc += power
    spec_avg = spec_acc / float(n_ch)

    # One-sided Parseval normalization: sum(spec_norm) == mean(y**2)
    weights = np.full_like(spec_avg, 2.0)
    weights[0] = 1.0
    weights[-1] = 1.0
    spec_norm = spec_avg * weights / (float(n_fft) * win_energy)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / float(sr))
    nyquist = sr * 0.5
    bin_df = float(sr) / float(n_fft)

    edges = np.geomspace(SPECTRAL_MIN_HZ, SPECTRAL_MAX_HZ, SPECTRAL_BANDS + 1)
    bands: list[dict[str, float | int]] = []
    for idx in range(SPECTRAL_BANDS):
        lo = float(edges[idx])
        hi = float(edges[idx + 1])
        center = math.sqrt(lo * hi)
        if lo >= nyquist:
            band_db = _SPECTRUM_FLOOR_DB
        else:
            if idx == SPECTRAL_BANDS - 1:
                mask = (freqs >= lo) & (freqs <= min(hi, nyquist))
            else:
                mask = (freqs >= lo) & (freqs < hi)
            if np.any(mask):
                p = float(np.sum(spec_norm[mask]))
            else:
                nearest = int(np.argmin(np.abs(freqs - center)))
                p = float(spec_norm[nearest]) * max(0.0, (hi - lo) / max(bin_df, 1e-9))
            if p <= 0.0 or not math.isfinite(p):
                band_db = _SPECTRUM_FLOOR_DB
            else:
                band_db = max(_SPECTRUM_FLOOR_DB, 10.0 * math.log10(p))
        bands.append({
            "band": idx,
            "low_hz": round(lo, 2),
            "high_hz": round(hi, 2),
            "center_hz": round(center, 2),
            "db": round(band_db, 2),
        })
    return bands


def measure_audio_array(audio: Any, sr: int) -> dict[str, Any]:
    """Measure objective loudness, peak, phase, DC, and 32-band spectral metrics."""
    sr_int = _validate_sr(sr)
    y = _to_2d_audio(audio)
    n_samples, n_ch = y.shape

    int_lufs = float(dsp.lufs(y, sr_int))
    st_max_lufs, mom_max_lufs = _k_weighted_max_lufs(y, sr_int)
    tp_dbtp = float(dsp.true_peak(y, sr_int))
    sp_dbfs = float(dsp.sample_peak(y))
    rms = float(dsp.rms_db(y))
    peak_lin = float(np.max(np.abs(y)))
    crest_db = 0.0 if peak_lin <= 1e-12 else max(0.0, sp_dbfs - rms)

    corr = float(dsp.correlation(y, sr_int))
    if not math.isfinite(corr):
        corr = 1.0
    corr = max(-1.0, min(1.0, corr))

    dc_lin = float(np.max(np.abs(np.mean(y, axis=0))))
    dc_dbfs = float(dsp.db(dc_lin))
    spectrum = _spectral_balance_32(y, sr_int)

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
    """Load an audio file via ``hypnomix.core.dsp`` and measure an optional excerpt."""
    y, sr = dsp.load(str(wav_path))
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
) -> tuple[float, float, bool]:
    """Validate and resolve excerpt time bounds -> (start_sec, end_sec, explicit_end)."""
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
        start_s = (start_bar - 1.0) * bar_sec
    elif start_sec is not None:
        start_s = start_sec
    else:
        start_s = 0.0

    explicit_end = False
    if end_bar is not None:
        if start_bar is not None and end_bar <= start_bar:
            raise ValueError("end_bar must be greater than start_bar")
        end_s = (end_bar - 1.0) * bar_sec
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
        p = Path(wav_path).expanduser()
        if not p.is_file():
            return 404, {"ok": False, "error": f"Audio file not found: {wav_path}"}
        try:
            metrics = measure_wav_file(p, start_sec=start_s, end_sec=end_s)
        except (ValueError, dsp.AudioReadError, OSError) as e:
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
                "No wav_path was provided and the HypnoMix Studio engine is not connected. "
                "Provide wav_path or start the engine to render and measure an excerpt."
            ),
        }

    # Connected engine bounce into a temporary scratch WAV cleaned up unconditionally in finally:
    sr = 48000
    bpm = 120.0
    bpb = 4.0
    try:
        info = _engine_tool(engine, "session_get_info", {}, timeout=10.0)
        if isinstance(info.get("sampleRate"), (int, float)) and info["sampleRate"] >= 8000:
            sr = int(info["sampleRate"])
        if isinstance(info.get("tempoBpm"), (int, float)) and info["tempoBpm"] > 0:
            bpm = float(info["tempoBpm"])
        ts = info.get("timeSignature")
        if isinstance(ts, dict) and isinstance(ts.get("numerator"), (int, float)) and ts["numerator"] > 0:
            bpb = float(ts["numerator"])
    except Exception:
        pass

    try:
        start_s, end_s, explicit_end = _resolve_bounds(body, default_bpm=bpm, default_bpb=bpb)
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
        except (ValueError, dsp.AudioReadError, OSError) as e:
            return 400, {"ok": False, "error": str(e)}

        return 200, {
            "ok": True,
            "source": "engine_bounce",
            "range": {"start_sec": round(start_s, 4), "end_sec": round(start_s + metrics["duration_sec"], 4)},
            "metrics": metrics,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
