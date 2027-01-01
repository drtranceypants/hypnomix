"""Optional PhaseIt v1.0 (Apache-2.0, Alluja LLC) neural beat-grid & odd-meter backend.

Model: https://huggingface.co/alluja/PhaseIt (20.51M params, ~78.5 MB `phaseit.onnx`).
Zero auto-downloads on import or startup: callers explicitly opt in via
`download_phaseit_model()` or point `HYPNOMIX_PHASEIT_MODEL_DIR` at a local cache.
"""
from __future__ import annotations

import functools
import hashlib
import importlib.util
import math
import os
import sys
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import resample as _scipy_resample
from scipy.signal import resample_poly as _scipy_resample_poly

from hypnomix.core import paths

PHASEIT_ONNX_URL = "https://huggingface.co/alluja/PhaseIt/resolve/v1.0.0/phaseit.onnx"
PHASEIT_ONNX_BYTES = 82314602
PHASEIT_ONNX_SHA256 = "44b297ffa865ef5661f5e85511294cd00c5cf55909472776e662886c33c6782e"
MIN_SAMPLE_RATE = 4000
MAX_SAMPLE_RATE = 384000

SAMPLE_RATE = 22050
DEFAULT_FPS = 50.0
HOP_LENGTH = 441
N_MELS = 128
N_FFT_HARM = 2048
N_FFT_PERC = 256
FMIN_HZ = 30.0
FMAX_HZ = 11000.0
TARGET_RMS_DB = -14.0
METER_CLASSES: tuple[int, ...] = (2, 3, 4, 5, 6, 7, 0)  # 0 = other

_INITIAL_PATHS_HOME = paths.HOME
_INITIAL_ENV_HOME = os.environ.get("HYPNOMIX_HOME", "").strip()


@dataclass
class PhaseItGrid:
    """Decoded whole-song beat, downbeat, tempo, and meter analysis."""

    beats: list[float]
    downbeats: list[float]
    bpm_median: float
    bar_bpms: list[float]
    meter: int
    meter_confidence: float
    backend: str = "phaseit"
    notes: list[str] = field(default_factory=list)

    def to_tempo_map(self) -> dict[str, Any]:
        """Return a HypnoDAW-compatible tempo-map dictionary."""
        return {
            "bpm": float(self.bpm_median),
            "meter": int(self.meter),
            "beats": list(self.beats),
            "downbeats": list(self.downbeats),
            "bar_bpms": list(self.bar_bpms),
            "meter_confidence": float(self.meter_confidence),
            "backend": str(self.backend),
        }


def phaseit_model_dir() -> Path:
    """Return the local PhaseIt cache directory without creating it or touching the network."""
    env_dir = os.environ.get("HYPNOMIX_PHASEIT_MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    env_home = os.environ.get("HYPNOMIX_HOME", "").strip()
    if paths.HOME != _INITIAL_PATHS_HOME:
        base = paths.HOME
    elif env_home and env_home != _INITIAL_ENV_HOME:
        base = Path(env_home).expanduser()
    else:
        base = paths.HOME
    return base / "models" / "phaseit"


def phaseit_model_path() -> Path:
    return phaseit_model_dir() / "phaseit.onnx"


def _has_onnxruntime() -> bool:
    if "onnxruntime" in sys.modules:
        return sys.modules["onnxruntime"] is not None
    try:
        return importlib.util.find_spec("onnxruntime") is not None
    except (ImportError, ValueError):
        return False


def phaseit_available() -> dict[str, Any]:
    """Return install readiness without touching the network."""
    has_ort = _has_onnxruntime()
    mp = phaseit_model_path()
    has_model = mp.is_file() and mp.stat().st_size > 1024
    return {
        "ready": has_ort and has_model,
        "onnxruntime": has_ort,
        "model_present": has_model,
        "model_path": str(mp),
        "model_bytes": PHASEIT_ONNX_BYTES,
        "license": "Apache-2.0",
        "source": "https://huggingface.co/alluja/PhaseIt",
    }


def download_phaseit_model(
    dest_dir: Path | str | None = None,
    verify_sha256: bool = True,
) -> Path:
    """Explicit opt-in download of phaseit.onnx (~78.5 MB) with atomic replace and SHA-256 verification."""
    if not PHASEIT_ONNX_URL.startswith("https://"):
        raise ValueError(f"refusing non-HTTPS download URL: {PHASEIT_ONNX_URL}")
    target_dir = Path(dest_dir).expanduser() if dest_dir else phaseit_model_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / "phaseit.onnx"
    if dest.is_symlink():
        raise ValueError(f"refusing to replace symbolic link destination: {dest}")
    tmp = target_dir / f".phaseit.onnx.{os.getpid()}.{uuid.uuid4().hex[:8]}.partial"
    hasher = hashlib.sha256()
    max_bytes = PHASEIT_ONNX_BYTES + (1024 * 1024)
    req = urllib.request.Request(PHASEIT_ONNX_URL, headers={"User-Agent": "HypnoMix/2.3"})
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(tmp), flags, 0o600)
        written = 0
        with os.fdopen(fd, "wb") as fh, urllib.request.urlopen(req, timeout=180) as resp:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                written += len(chunk)
                if verify_sha256 and written > max_bytes:
                    raise ValueError(
                        f"phaseit.onnx download exceeded expected size cap ({PHASEIT_ONNX_BYTES} bytes)"
                    )
                fh.write(chunk)
                hasher.update(chunk)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        if verify_sha256:
            digest = hasher.hexdigest().lower()
            if digest != PHASEIT_ONNX_SHA256.lower():
                raise ValueError(
                    f"SHA-256 mismatch for phaseit.onnx: got {digest}, expected {PHASEIT_ONNX_SHA256}"
                )
        os.replace(tmp, dest)
        return dest
    except BaseException:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def normalize_waveform(audio: np.ndarray) -> np.ndarray:
    """Active-region -14 dB RMS normalization with 30x gain cap and smooth soft-clip above 0.98."""
    x = np.asarray(audio, dtype=np.float32)
    if x.size == 0:
        return np.zeros_like(x, dtype=np.float32)
    if not np.isfinite(x).all():
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)
    abs_x = np.abs(x)
    peak = float(np.max(abs_x))
    if peak <= 1e-8:
        return np.zeros_like(x, dtype=np.float32)

    threshold = peak * (10.0 ** (-45.0 / 20.0))
    active = x[abs_x >= threshold]
    if active.size == 0:
        active = x
    rms = float(np.sqrt(np.mean(active.astype(np.float64) ** 2)))
    if rms <= 1e-8:
        return np.zeros_like(x, dtype=np.float32)

    target_rms = 10.0 ** (TARGET_RMS_DB / 20.0)
    gain = min(target_rms / rms, 30.0)
    y = x.astype(np.float64) * gain

    ay = np.abs(y)
    over = ay > 0.98
    if np.any(over):
        y = np.where(
            over,
            np.sign(y) * (0.98 + 0.02 * np.tanh((ay - 0.98) / 0.02)),
            y,
        )
    return np.asarray(y, dtype=np.float32)


def _hz_to_mel_slaney(freq_hz: np.ndarray | float) -> np.ndarray:
    f = np.asarray(freq_hz, dtype=np.float64)
    f_sp = 200.0 / 3.0
    min_log_hz = 1000.0
    min_log_mel = min_log_hz / f_sp
    logstep = math.log(6.4) / 27.0
    return np.where(
        f >= min_log_hz,
        min_log_mel + np.log(np.maximum(f, 1e-12) / min_log_hz) / logstep,
        f / f_sp,
    )


def _mel_to_hz_slaney(mel: np.ndarray | float) -> np.ndarray:
    m = np.asarray(mel, dtype=np.float64)
    f_sp = 200.0 / 3.0
    min_log_hz = 1000.0
    min_log_mel = min_log_hz / f_sp
    logstep = math.log(6.4) / 27.0
    return np.where(
        m >= min_log_mel,
        min_log_hz * np.exp(logstep * (m - min_log_mel)),
        m * f_sp,
    )


@functools.lru_cache(maxsize=8)
def _slaney_mel_filterbank(
    sr: int,
    n_fft: int,
    n_mels: int,
    fmin: float,
    fmax: float,
) -> np.ndarray:
    m_min = float(_hz_to_mel_slaney(fmin))
    m_max = float(_hz_to_mel_slaney(fmax))
    mel_f = _mel_to_hz_slaney(np.linspace(m_min, m_max, n_mels + 2))
    fftfreqs = np.fft.rfftfreq(n_fft, d=1.0 / float(sr))
    fdiff = np.diff(mel_f)
    ramps = mel_f[:, None] - fftfreqs[None, :]
    lower = -ramps[:-2] / fdiff[:-1, None]
    upper = ramps[2:] / fdiff[1:, None]
    weights = np.maximum(0.0, np.minimum(lower, upper))
    enorm = 2.0 / (mel_f[2 : n_mels + 2] - mel_f[:n_mels])
    weights *= enorm[:, None]
    return weights.astype(np.float32)


def _stft_magnitude(x: np.ndarray, n_fft: int, hop_length: int) -> np.ndarray:
    """Reflect-padded center=True STFT magnitude with a periodic Hann window."""
    pad = n_fft // 2
    x_pad = np.pad(x, (pad, pad), mode="reflect")
    win = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x_pad, n_fft)[::hop_length]
    spec = np.fft.rfft(frames * win[None, :], axis=1)
    return np.abs(spec).T.astype(np.float32, copy=False)


def _resample_to_phaseit_sr(x: np.ndarray, sr: int) -> np.ndarray:
    if sr < MIN_SAMPLE_RATE or sr > MAX_SAMPLE_RATE:
        raise ValueError(f"sample rate must be between {MIN_SAMPLE_RATE} and {MAX_SAMPLE_RATE} Hz, got {sr}")
    if sr == SAMPLE_RATE or x.size == 0:
        return x

    g = math.gcd(SAMPLE_RATE, int(sr))
    up, down = SAMPLE_RATE // g, int(sr) // g
    if max(up, down) <= 2000:
        y = _scipy_resample_poly(x.astype(np.float64), up, down)
    else:
        n_out = max(1, int(round(x.size * SAMPLE_RATE / float(sr))))
        y = _scipy_resample(x.astype(np.float64), n_out)
    return np.asarray(y, dtype=np.float32)


def extract_multires_mel(audio: np.ndarray, sr: int = SAMPLE_RATE) -> np.ndarray:
    """Extract PhaseIt 2-channel multi-resolution log-mel spectrogram of shape (2, 128, T)."""
    x = np.asarray(audio, dtype=np.float32)
    if x.ndim == 2:
        if x.shape[1] <= 8 and x.shape[0] >= x.shape[1]:
            x = x.mean(axis=1)
        else:
            x = x.mean(axis=0)
    elif x.ndim > 2:
        x = x.reshape(-1)
    if x.size and not np.isfinite(x).all():
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)

    x = _resample_to_phaseit_sr(x, int(sr))
    x = normalize_waveform(x)
    if x.size < N_FFT_HARM:
        x = np.pad(x, (0, N_FFT_HARM - x.size), mode="constant")

    fb_harm = _slaney_mel_filterbank(SAMPLE_RATE, N_FFT_HARM, N_MELS, FMIN_HZ, FMAX_HZ)
    fb_perc = _slaney_mel_filterbank(SAMPLE_RATE, N_FFT_PERC, N_MELS, FMIN_HZ, FMAX_HZ)

    mag_harm = _stft_magnitude(x, N_FFT_HARM, HOP_LENGTH)
    mag_perc = _stft_magnitude(x, N_FFT_PERC, HOP_LENGTH)

    mel_harm = np.log1p(1000.0 * np.maximum(fb_harm @ mag_harm, 0.0))
    mel_perc = np.log1p(1000.0 * np.maximum(fb_perc @ mag_perc, 0.0))

    t_min = min(mel_harm.shape[1], mel_perc.shape[1])
    return np.stack([mel_harm[:, :t_min], mel_perc[:, :t_min]], axis=0).astype(np.float32, copy=False)


def _zero_crossings(z_complex: np.ndarray, fps: float) -> list[float]:
    """Extract sub-frame beat/bar times where unit-circle oscillator phase wraps
    through 0 (from negative to non-negative angle, i.e., -pi..+pi wrap at 0)."""
    if fps <= 0.0:
        raise ValueError(f"fps must be positive, got {fps}")
    z = np.asarray(z_complex, dtype=np.complex64).reshape(-1)
    if z.size < 2:
        return []
    angles = np.angle(z)  # (-pi, pi]
    dt = 1.0 / float(fps)
    times: list[float] = []
    # Phase wraps forward across 0 when angle[i] < 0 and angle[i+1] >= 0
    # and the jump isn't the +/-pi branch cut (abs(diff) < pi).
    for i in range(angles.size - 1):
        a0 = float(angles[i])
        a1 = float(angles[i + 1])
        if a0 < 0.0 <= a1 and (a1 - a0) < math.pi:
            frac = (-a0) / (a1 - a0) if (a1 - a0) > 1e-9 else 0.0
            times.append(round((i + frac) * dt, 4))
    return times


def decode_phase_oscillators(
    z1: np.ndarray,
    z_bar: np.ndarray,
    meter_logits: np.ndarray | None = None,
    fps: float = DEFAULT_FPS,
) -> PhaseItGrid:
    """Oscillator zero-crossing decoder from PhaseIt unit-circle oscillators (z1, z_bar)
    and optional 7-class meter logits into beat/downbeat timestamps, bar BPMs, and meter."""
    beats = _zero_crossings(z1, fps=fps)
    downbeats = _zero_crossings(z_bar, fps=fps)

    ibis = [beats[i + 1] - beats[i] for i in range(len(beats) - 1) if beats[i + 1] > beats[i]]
    median_ibi = float(np.median(ibis)) if ibis else 0.0
    bpm_median = round(60.0 / median_ibi, 2) if median_ibi > 0.0 else 0.0

    # Compute dominant meter from 7-class meter logits if provided, else infer from bar/beat period ratio
    meter = 4
    meter_conf = 0.0
    if meter_logits is not None and np.asarray(meter_logits).size:
        ml = np.asarray(meter_logits, dtype=np.float64)
        if ml.ndim == 2:
            valid_rows = np.all(np.isfinite(ml), axis=1)
            mean_logits = ml[valid_rows].mean(axis=0) if np.any(valid_rows) else np.empty(0, dtype=np.float64)
        else:
            flat = ml.reshape(-1)
            mean_logits = flat if np.all(np.isfinite(flat)) else np.empty(0, dtype=np.float64)
        if mean_logits.size:
            shifted = mean_logits - np.max(mean_logits)
            exp_s = np.exp(shifted)
            denom = float(np.sum(exp_s))
            if denom > 0.0 and math.isfinite(denom):
                probs = exp_s / denom
                idx = int(np.argmax(probs))
                meter = METER_CLASSES[idx] if idx < len(METER_CLASSES) else 4
                conf = float(probs[idx])
                meter_conf = round(conf, 4) if math.isfinite(conf) else 0.0
    elif len(beats) >= 4 and len(downbeats) >= 2 and median_ibi > 0.0:
        bar_spans = [downbeats[i + 1] - downbeats[i] for i in range(len(downbeats) - 1) if downbeats[i + 1] > downbeats[i]]
        if bar_spans:
            ratio = round(float(np.median(bar_spans)) / median_ibi)
            if ratio in (2, 3, 4, 5, 6, 7):
                meter = int(ratio)
                meter_conf = 0.8

    bar_bpms: list[float] = []
    if len(downbeats) >= 2 and meter > 0:
        for i in range(len(downbeats) - 1):
            span = downbeats[i + 1] - downbeats[i]
            if span > 0.2:
                bar_bpms.append(round((60.0 * meter) / span, 2))

    return PhaseItGrid(
        beats=beats,
        downbeats=downbeats,
        bpm_median=bpm_median,
        bar_bpms=bar_bpms,
        meter=meter,
        meter_confidence=meter_conf,
        backend="phaseit",
    )


def _oscillator_to_complex(tensor: np.ndarray, name: str) -> np.ndarray:
    arr = np.asarray(tensor, dtype=np.float32)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.ndim != 2 or arr.shape[0] < 2:
        raise RuntimeError(f"Unexpected PhaseIt '{name}' tensor shape: {arr.shape}")
    return (arr[0] + 1j * arr[1]).astype(np.complex64)


def analyze_audio(
    audio_path: Path | str,
    model_path: Path | None = None,
    providers: list[str] | None = None,
) -> PhaseItGrid:
    """Run full PhaseIt ONNX inference on an audio file and decode its beat/downbeat grid.

    Never auto-downloads weights; raises RuntimeError if onnxruntime or phaseit.onnx is absent.
    """
    try:
        import onnxruntime as ort
    except Exception as exc:
        raise RuntimeError(
            "PhaseIt inference requires the optional 'onnxruntime' package "
            "(install the 'phaseit' extra: pip install onnxruntime)."
        ) from exc

    mp = Path(model_path).expanduser() if model_path is not None else phaseit_model_path()
    if not mp.is_file() or mp.stat().st_size == 0:
        raise RuntimeError(
            f"PhaseIt ONNX model not found at {mp}. "
            "Download it explicitly with download_phaseit_model() or set HYPNOMIX_PHASEIT_MODEL_DIR."
        )

    audio_p = Path(audio_path).expanduser()
    if not audio_p.is_file():
        raise FileNotFoundError(f"Audio file not found: {audio_p}")

    import soundfile as sf

    data, sr = sf.read(str(audio_p), always_2d=True, dtype="float32")
    mono = data.mean(axis=1) if data.size else np.zeros(0, dtype=np.float32)
    mel = extract_multires_mel(mono, sr=int(sr))  # (2, 128, T)
    mel_input = mel[np.newaxis, :, :, :].astype(np.float32, copy=False)  # (1, 2, 128, T)

    session_providers = list(providers) if providers is not None else ["CPUExecutionProvider"]
    sess = ort.InferenceSession(str(mp), providers=session_providers)
    output_names = [o.name for o in sess.get_outputs()]
    raw_outputs = sess.run(output_names, {"mel": mel_input})
    if isinstance(raw_outputs, dict):
        out_map = raw_outputs
    else:
        out_map = dict(zip(output_names, raw_outputs))

    for req_key in ("phase_beat", "phase_bar"):
        if req_key not in out_map:
            raise RuntimeError(
                f"PhaseIt ONNX model missing required output '{req_key}' (available: {sorted(out_map)})"
            )

    z1 = _oscillator_to_complex(out_map["phase_beat"], "phase_beat")
    z_bar = _oscillator_to_complex(out_map["phase_bar"], "phase_bar")

    meter_logits: np.ndarray | None = None
    if "meter_logit" in out_map and out_map["meter_logit"] is not None:
        raw_ml = np.asarray(out_map["meter_logit"], dtype=np.float32)
        if raw_ml.ndim == 3:
            meter_logits = raw_ml[0].T  # (1, 7, T) -> (T, 7)
        elif raw_ml.ndim == 2:
            if raw_ml.shape[0] == len(METER_CLASSES) and raw_ml.shape[1] != len(METER_CLASSES):
                meter_logits = raw_ml.T
            else:
                meter_logits = raw_ml
        else:
            meter_logits = raw_ml

    grid = decode_phase_oscillators(z1, z_bar, meter_logits=meter_logits, fps=DEFAULT_FPS)

    if "log_tempo" in out_map and out_map["log_tempo"] is not None:
        lt = np.asarray(out_map["log_tempo"], dtype=np.float64).reshape(-1)
        lt = lt[np.isfinite(lt)]
        if lt.size:
            # PhaseIt v1.0 outputs log_tempo in log(beats/sec); convert to BPM via 60 * exp(log_tempo).
            est_bpm = float(60.0 * np.exp(np.median(lt)))
            if 40.0 <= est_bpm <= 240.0:
                if grid.bpm_median <= 0.0:
                    grid.bpm_median = round(est_bpm, 2)
                    grid.notes.append("bpm fallback from log_tempo")
                else:
                    grid.notes.append(f"log_tempo_bpm={est_bpm:.2f}")

    if "beat_logit" in out_map and out_map["beat_logit"] is not None:
        bl = np.asarray(out_map["beat_logit"], dtype=np.float64).reshape(-1)
        bl = bl[np.isfinite(bl)]
        if bl.size:
            probs = 1.0 / (1.0 + np.exp(-np.clip(bl, -30.0, 30.0)))
            grid.notes.append(f"beat_logit_peak={float(np.max(probs)):.3f}")

    return grid
