#!/usr/bin/env python3
"""Real-time / frame-by-frame onset-based Tempo Follower (Ableton Tempo Follower / BeatSeeker style).

  hypnomix tempofollower IN.wav [--min-bpm 60] [--max-bpm 180] [--smooth 0.35] [--json] [--out MAP.json]

Tracks a live drummer or audio stem's human tempo drift smoothly frame by frame:
- Spectral-flux onset detection with adaptive thresholding and refractory window
- Octave-safe inter-onset interval (IOI) clustering within [min_bpm, max_bpm]
- Configurable smoothing / inertia, lock confidence state, and beat phase tracking
- Tempo-map export as (time_s, bpm) points
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import deque
from pathlib import Path

import numpy as np
import soundfile as sf


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _fold_bpm(bpm: float, min_bpm: float, max_bpm: float, ref_bpm: float | None = None) -> float | None:
    """Fold a candidate BPM by powers of 2 into [min_bpm, max_bpm]."""
    if bpm <= 0 or not math.isfinite(bpm):
        return None
    candidates = []
    # Check octaves around the raw bpm
    for k in (-2, -1, 0, 1, 2):
        c = bpm * (2.0 ** k)
        if min_bpm <= c <= max_bpm:
            candidates.append(c)
    if not candidates:
        return None
    if ref_bpm is not None and ref_bpm > 0:
        return min(candidates, key=lambda c: abs(math.log2(c / ref_bpm)))
    # Prefer the middle of the allowed range when unlocked
    mid = math.sqrt(min_bpm * max_bpm)
    return min(candidates, key=lambda c: abs(math.log2(c / mid)))


class TempoFollower:
    """Frame-by-frame onset-driven Tempo Follower engine.

    Parameters
    ----------
    sr : int
        Audio sample rate in Hz.
    min_bpm : float
        Minimum allowed tempo in BPM (default 60.0).
    max_bpm : float
        Maximum allowed tempo in BPM (default 180.0).
    smooth : float
        Smoothing / inertia factor in [0.0, 0.98]. Higher values resist sudden jumps
        and produce smoother tempo curves; lower values react faster to drift.
    hop_size : int
        Analysis hop size in samples (default 512).
    frame_size : int
        FFT window size in samples (default 1024).
    onset_threshold : float
        Adaptive spectral-flux threshold multiplier (default 1.5).
    refractory_s : float
        Minimum time in seconds between consecutive onsets (default 0.12).
    """

    def __init__(
        self,
        sr: int = 44100,
        min_bpm: float = 60.0,
        max_bpm: float = 180.0,
        smooth: float = 0.35,
        hop_size: int = 512,
        frame_size: int = 1024,
        onset_threshold: float = 1.5,
        refractory_s: float = 0.12,
    ) -> None:
        if sr <= 0:
            raise ValueError("sr must be positive")
        if min_bpm <= 0 or max_bpm <= min_bpm:
            raise ValueError("max_bpm must be greater than min_bpm > 0")
        self.sr = int(sr)
        self.min_bpm = float(min_bpm)
        self.max_bpm = float(max_bpm)
        self.smooth = _clamp(float(smooth), 0.0, 0.98)
        self.hop_size = int(hop_size)
        self.frame_size = int(frame_size)
        self.onset_threshold = float(onset_threshold)
        self.refractory_s = min(float(refractory_s), 60.0 / self.max_bpm * 0.45)

        self._window = np.hanning(self.frame_size).astype(np.float32)
        self._ring = np.zeros(self.frame_size, dtype=np.float32)
        self._prev_mag = np.zeros(self.frame_size // 2 + 1, dtype=np.float32)
        self._flux_hist: deque[float] = deque(maxlen=40)
        self._recent_onsets: deque[float] = deque(maxlen=12)
        self._recent_bpms: deque[float] = deque(maxlen=6)

        self.sample_pos: int = 0
        self.time_s: float = 0.0
        self.last_onset_s: float = -1e9
        self.bpm: float = math.sqrt(self.min_bpm * self.max_bpm)
        self.raw_bpm: float = self.bpm
        self.confidence: float = 0.0
        self.locked: bool = False
        self.beat_phase: float = 0.0
        self.onsets: list[float] = []
        self.tempo_map: list[tuple[float, float]] = []

    def reset(self) -> None:
        """Reset all tracking state."""
        self._ring.fill(0.0)
        self._prev_mag.fill(0.0)
        self._flux_hist.clear()
        self._recent_onsets.clear()
        self._recent_bpms.clear()
        self.sample_pos = 0
        self.time_s = 0.0
        self.last_onset_s = -1e9
        self.bpm = math.sqrt(self.min_bpm * self.max_bpm)
        self.raw_bpm = self.bpm
        self.confidence = 0.0
        self.locked = False
        self.beat_phase = 0.0
        self.onsets.clear()
        self.tempo_map.clear()

    def _estimate_from_onsets(self, t_now: float) -> None:
        """Update BPM, confidence, lock state, and tempo map from recent onsets."""
        onsets = list(self._recent_onsets)
        if len(onsets) < 2:
            return

        # Compute recent adjacent IOIs (most responsive to tempo drift)
        iois = [onsets[i] - onsets[i - 1] for i in range(1, len(onsets))]
        ref = self.bpm if len(self.onsets) >= 3 else None

        # Fold each recent IOI into [min_bpm, max_bpm]
        folded: list[float] = []
        for dt in iois[-6:]:
            if dt <= 0.02:
                continue
            cand = _fold_bpm(60.0 / dt, self.min_bpm, self.max_bpm, ref_bpm=ref)
            if cand is not None:
                folded.append(cand)

        if not folded:
            return

        # Weighted estimate favoring the most recent intervals while rejecting outliers
        med = float(np.median(folded))
        inliers = [b for b in folded if abs(b - med) / max(med, 1e-6) <= 0.18]
        if not inliers:
            inliers = folded

        # Emphasize the newest inliers so tempo ramps are followed promptly
        weights = np.linspace(0.6, 1.4, num=len(inliers), dtype=float)
        inst_bpm = float(np.average(inliers, weights=weights))
        self.raw_bpm = _clamp(inst_bpm, self.min_bpm, self.max_bpm)
        self._recent_bpms.append(self.raw_bpm)

        # Confidence from relative spread of recent folded BPMs and onset count
        if len(folded) >= 2:
            rel_std = float(np.std(folded)) / max(med, 1e-6)
            consistency = _clamp(1.0 - rel_std / 0.15, 0.0, 1.0)
        else:
            consistency = 0.35
        ramp = _clamp((len(self.onsets) - 1) / 4.0, 0.0, 1.0)
        self.confidence = float(_clamp(consistency * ramp, 0.0, 1.0))

        # Smooth BPM: fast acquisition on first few hits, then apply configured inertia
        if len(self.onsets) <= 3:
            self.bpm = self.raw_bpm
        else:
            alpha = 1.0 - self.smooth
            self.bpm = _clamp(self.bpm + alpha * (self.raw_bpm - self.bpm), self.min_bpm, self.max_bpm)

        self.locked = bool(self.confidence >= 0.5 and len(self.onsets) >= 4)
        self.tempo_map.append((round(t_now, 4), round(self.bpm, 3)))

    def process_frame(self, frame: np.ndarray) -> dict:
        """Process one audio frame/block (1D mono or 2D stereo) and return current tracker state."""
        arr = np.asarray(frame, dtype=np.float32)
        if arr.ndim == 2:
            arr = arr.mean(axis=1)
        elif arr.ndim != 1:
            arr = arr.reshape(-1)

        n = len(arr)
        if n == 0:
            return self.state(onset=False)

        # Update ring buffer with incoming samples
        if n >= self.frame_size:
            self._ring[:] = arr[-self.frame_size :]
        else:
            self._ring[:-n] = self._ring[n:]
            self._ring[-n:] = arr

        dt = n / self.sr
        self.sample_pos += n
        self.time_s = self.sample_pos / self.sr

        # Advance beat phase
        self.beat_phase = (self.beat_phase + dt * (self.bpm / 60.0)) % 1.0

        # Spectral flux onset detection
        rms = float(np.sqrt(np.mean(self._ring * self._ring)))
        spec = np.abs(np.fft.rfft(self._ring * self._window))
        log_mag = np.log1p(10.0 * spec)
        diff = log_mag - self._prev_mag
        flux = float(np.sum(diff[diff > 0.0]))
        self._prev_mag = log_mag

        is_onset = False
        if len(self._flux_hist) >= 6:
            hist_arr = np.asarray(self._flux_hist, dtype=np.float32)
            med = float(np.median(hist_arr))
            std = float(np.std(hist_arr))
            thresh = med + self.onset_threshold * max(std, 0.05)
            if rms > 1e-3 and flux > thresh and flux > 0.5:
                if (self.time_s - self.last_onset_s) >= self.refractory_s:
                    is_onset = True
                    self.last_onset_s = self.time_s
                    self.onsets.append(round(self.time_s, 4))
                    self._recent_onsets.append(self.time_s)
                    self._estimate_from_onsets(self.time_s)
                    # Gently pull beat phase toward 0.0 on detected onset
                    phase_err = self.beat_phase if self.beat_phase < 0.5 else self.beat_phase - 1.0
                    self.beat_phase = (self.beat_phase - 0.35 * phase_err) % 1.0

        self._flux_hist.append(flux)

        # Decay confidence if no onset has been seen for more than 2 beats
        max_gap = max(2.0 * (60.0 / max(self.bpm, self.min_bpm)), 1.5)
        if self.last_onset_s > -1e8 and (self.time_s - self.last_onset_s) > max_gap:
            self.confidence = max(0.0, self.confidence - 0.05 * dt)
            if self.confidence < 0.35:
                self.locked = False

        return self.state(onset=is_onset)

    def state(self, onset: bool = False) -> dict:
        """Return a snapshot of the current follower state."""
        return {
            "time_s": round(self.time_s, 4),
            "bpm": round(self.bpm, 3),
            "raw_bpm": round(self.raw_bpm, 3),
            "confidence": round(self.confidence, 4),
            "locked": self.locked,
            "beat_phase": round(self.beat_phase, 4),
            "onset": onset,
        }

    def export_tempo_map(self) -> list[tuple[float, float]]:
        """Export tracked tempo points as [(time_s, bpm), ...]."""
        return list(self.tempo_map)

    def process_audio(self, audio: np.ndarray, sr: int | None = None) -> dict:
        """Process a full audio array frame by frame and return a summary report."""
        if sr is not None and int(sr) != self.sr:
            self.sr = int(sr)
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim == 2:
            arr = arr.mean(axis=1)
        elif arr.ndim != 1:
            arr = arr.reshape(-1)

        total = len(arr)
        for start in range(0, total, self.hop_size):
            chunk = arr[start : start + self.hop_size]
            if len(chunk) > 0:
                self.process_frame(chunk)

        bpms = [b for _, b in self.tempo_map]
        median_bpm = float(np.median(bpms)) if bpms else self.bpm
        return {
            "duration_s": round(total / self.sr, 4),
            "sr": self.sr,
            "min_bpm": self.min_bpm,
            "max_bpm": self.max_bpm,
            "smooth": self.smooth,
            "bpm": round(median_bpm, 2),
            "final_bpm": round(self.bpm, 2),
            "bpm_min_observed": round(min(bpms), 2) if bpms else round(self.bpm, 2),
            "bpm_max_observed": round(max(bpms), 2) if bpms else round(self.bpm, 2),
            "confidence": round(self.confidence, 4),
            "locked": self.locked,
            "beat_phase": round(self.beat_phase, 4),
            "onset_count": len(self.onsets),
            "tempo_map": [[t, b] for t, b in self.tempo_map],
        }


def follow_file(
    path: str | Path,
    min_bpm: float = 60.0,
    max_bpm: float = 180.0,
    smooth: float = 0.35,
) -> dict:
    """Load an audio file and run TempoFollower over it."""
    audio, sr = sf.read(str(path), always_2d=True, dtype="float32")
    follower = TempoFollower(sr=sr, min_bpm=min_bpm, max_bpm=max_bpm, smooth=smooth)
    report = follower.process_audio(audio, sr=sr)
    report["file"] = str(path)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="hypnomix tempofollower",
        description="Real-time / frame-by-frame onset-based Tempo Follower (Ableton Tempo Follower / BeatSeeker style).",
    )
    ap.add_argument("audio", help="Input audio file (WAV/FLAC/AIFF)")
    ap.add_argument("--min-bpm", type=float, default=60.0, help="Minimum BPM (default: 60)")
    ap.add_argument("--max-bpm", type=float, default=180.0, help="Maximum BPM (default: 180)")
    ap.add_argument("--smooth", type=float, default=0.35, help="Smoothing/inertia 0..0.98 (default: 0.35)")
    ap.add_argument("--json", action="store_true", dest="as_json", help="Print JSON report to stdout")
    ap.add_argument("--out", type=str, default=None, help="Write tempo map JSON to file")
    args = ap.parse_args(argv)

    try:
        report = follow_file(args.audio, min_bpm=args.min_bpm, max_bpm=args.max_bpm, smooth=args.smooth)
    except ValueError as e:                 # --min-bpm 0, --max-bpm under --min-bpm: one sentence, not a traceback
        ap.error(str(e))

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.as_json:
        print(json.dumps(report, indent=2))
    else:
        status = "LOCKED" if report["locked"] else "UNLOCKED"
        print(
            f"{Path(args.audio).name}: {report['bpm']:.1f} BPM median "
            f"(range {report['bpm_min_observed']:.1f}-{report['bpm_max_observed']:.1f}, "
            f"final {report['final_bpm']:.1f}) | {status} "
            f"(conf {report['confidence']:.2f}, {report['onset_count']} onsets, "
            f"{len(report['tempo_map'])} map points)"
        )
        if args.out:
            print(f"  wrote tempo map: {args.out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
