"""Optional PhaseIt v1.0 (Apache-2.0, Alluja LLC) neural beat-grid & odd-meter backend.

Model: https://huggingface.co/alluja/PhaseIt (20.51M params, 82 MB `phaseit.onnx`).
Zero auto-downloads on import or startup: callers explicitly opt in via
`download_phaseit_model()` or point `HYPNOMIX_PHASEIT_MODEL_DIR` at a local cache.
"""
from __future__ import annotations

import math
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

PHASEIT_ONNX_URL = "https://huggingface.co/alluja/PhaseIt/resolve/main/phaseit.onnx"
DEFAULT_FPS = 50.0
METER_CLASSES: tuple[int, ...] = (2, 3, 4, 5, 6, 7, 0)  # 0 = other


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


def phaseit_model_dir() -> Path:
    env_dir = os.environ.get("HYPNOMIX_PHASEIT_MODEL_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / ".cache" / "hypnomix" / "models" / "phaseit"


def phaseit_model_path() -> Path:
    return phaseit_model_dir() / "phaseit.onnx"


def phaseit_available() -> dict[str, Any]:
    """Return install readiness without touching the network."""
    try:
        import onnxruntime  # type: ignore  # noqa: F401
        has_ort = True
    except Exception:
        has_ort = False
    mp = phaseit_model_path()
    has_model = mp.is_file() and mp.stat().st_size > 1024
    return {
        "ready": has_ort and has_model,
        "onnxruntime": has_ort,
        "model_present": has_model,
        "model_path": str(mp),
        "license": "Apache-2.0",
        "source": "https://huggingface.co/alluja/PhaseIt",
    }


def download_phaseit_model(dest_dir: Path | None = None) -> Path:
    """Explicit opt-in download of phaseit.onnx (~82 MB) via atomic temp+rename."""
    target_dir = Path(dest_dir) if dest_dir else phaseit_model_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / "phaseit.onnx"
    tmp = target_dir / "phaseit.onnx.partial"
    req = urllib.request.Request(PHASEIT_ONNX_URL, headers={"User-Agent": "HypnoMix/2.3"})
    with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as fh:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
    os.replace(tmp, dest)
    return dest


def _zero_crossings(z_complex: np.ndarray, fps: float) -> list[float]:
    """Extract sub-frame beat/bar times where unit-circle oscillator phase wraps
    through 0 (from negative to non-negative angle, i.e., -pi..+pi wrap at 0)."""
    z = np.asarray(z_complex, dtype=np.complex64)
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
    """Pure decoder from PhaseIt unit-circle oscillators (z1, z_bar) and optional
    7-class meter logits into exact beat/downbeat timestamps, bar BPMs, and meter."""
    beats = _zero_crossings(z1, fps=fps)
    downbeats = _zero_crossings(z_bar, fps=fps)

    # Compute dominant meter from 7-class meter logits if provided, else infer from beat/bar ratio
    meter = 4
    meter_conf = 0.0
    if meter_logits is not None and np.asarray(meter_logits).size:
        ml = np.asarray(meter_logits, dtype=np.float64)
        mean_logits = ml.mean(axis=0) if ml.ndim == 2 else ml
        shifted = mean_logits - np.max(mean_logits)
        probs = np.exp(shifted) / np.sum(np.exp(shifted))
        idx = int(np.argmax(probs))
        meter = METER_CLASSES[idx] if idx < len(METER_CLASSES) else 4
        meter_conf = round(float(probs[idx]), 4)
    elif len(beats) >= 4 and len(downbeats) >= 2:
        ratio = round((len(beats) - 1) / max(1, len(downbeats) - 1))
        if ratio in (2, 3, 4, 5, 6, 7):
            meter = int(ratio)
            meter_conf = 0.8

    ibis = [beats[i + 1] - beats[i] for i in range(len(beats) - 1) if beats[i + 1] > beats[i]]
    bpm_median = round(float(60.0 / np.median(ibis)), 2) if ibis else 0.0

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
