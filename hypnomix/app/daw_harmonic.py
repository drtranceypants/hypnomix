"""HypnoDAW · V4 SOTA Beat-Aligned Half-Bar Chord & Direct Bassline Extractor.

Pure ``numpy`` / ``scipy`` / ``librosa`` implementation with optional upgrades when
``beat_this`` (downbeat/beat tracking) or ``torchcrepe`` (neural bass pitch tracking)
are installed in the active environment.

Public API:
  - ``extract_beat_grid(y, sr, bpm_hint=None) -> dict``
  - ``extract_bassline(y_bass, sr, beat_times, bpm, bars, downbeat_offset_sec=None) -> dict``
  - ``analyze_harmony_subbar(y_harm, y_bass, sr, bpm=None, bars=None, cap_bars=False, song_beats=None) -> dict``
"""
from __future__ import annotations

import bisect
import math
from typing import Any

import librosa
import numpy as np
from scipy import signal

from .scale_snap import quantize_midi_to_scale  # noqa: F401  (re-exported: light, no audio libraries)

try:
    from . import daw_generate as DG
    ROOT_NAMES: list[str] = list(DG.ROOT_NAMES)
    SCALES: dict[str, list[int]] = dict(DG.SCALES)
except Exception:
    ROOT_NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
    SCALES = {
        "Major": [0, 2, 4, 5, 7, 9, 11],
        "Minor": [0, 2, 3, 5, 7, 8, 10],
    }

# Krumhansl-Schmuckler key profiles
_KS_MAJOR = np.asarray(
    [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
    dtype=np.float64,
)
_KS_MINOR = np.asarray(
    [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    dtype=np.float64,
)

# 12 x {maj, min, sus2, sus4, m7, maj7} template definitions
_QUALITY_DEFS: tuple[tuple[str, tuple[int, ...], tuple[float, ...], float], ...] = (
    ("maj", (0, 4, 7), (1.0, 0.9, 0.9), 0.0),
    ("min", (0, 3, 7), (1.0, 0.9, 0.9), 0.0),
    ("sus2", (0, 2, 7), (1.0, 0.85, 0.9), -0.03),
    ("sus4", (0, 5, 7), (1.0, 0.85, 0.9), -0.03),
    ("m7", (0, 3, 7, 10), (1.0, 0.85, 0.85, 0.75), -0.025),
    ("maj7", (0, 4, 7, 11), (1.0, 0.85, 0.85, 0.75), -0.025),
)


# A chord from outside the key is kept under the key lock only when the bass plays its root and its notes match the
# half bar at least this well (cosine), and this much better than the best chord in the key.
_BORROWED_MIN_MATCH = 0.70
_BORROWED_MARGIN = 0.04
# ...and its 3rd must sound in the upper harmony at least this loud next to the loudest pitch class there.
_BORROWED_THIRD_MIN = 0.20
_UPPER_FMIN_HZ = 220.0  # A3: the upper-harmony check hears nothing below this


def _lock_bass_notes_by_half_bar(
    notes: list[dict[str, Any]],
    borrowed_hb: list[bool],
    root_pc: int,
    ivs: Any,
) -> list[dict[str, Any]]:
    """Snap the bass notes into the key half bar by half bar (2 beats each), keeping them as played in the half
    bars that hold a borrowed chord. A held note whose half bars disagree is split there, so an Ab held from a Dm
    half bar into an Ab one plays A then Ab, never A against the Ab chord (or Ab against the Dm)."""
    n_hb = len(borrowed_hb)
    out: list[dict[str, Any]] = []
    for bn in notes:
        if not isinstance(bn, dict) or "pitch" not in bn:
            continue
        st = float(bn.get("start", 0.0))
        end = st + float(bn.get("dur", 0.0))
        pieces: list[tuple[float, float, bool]] = []
        t = st
        while t < end - 1e-6:
            h = int(t // 2.0 + 1e-9)
            seg_end = min(end, (h + 1) * 2.0)
            keep = 0 <= h < n_hb and borrowed_hb[h]
            if pieces and pieces[-1][2] == keep:
                pieces[-1] = (pieces[-1][0], seg_end, keep)
            else:
                pieces.append((t, seg_end, keep))
            t = seg_end
        first_piece = len(out)
        for p0, p1, keep in pieces or [(st, end, False)]:
            pitch = int(bn["pitch"]) if keep else quantize_midi_to_scale(int(bn["pitch"]), root_pc, ivs)
            piece = dict(bn)
            piece.update({"pitch": pitch, "start": round(p0, 4), "dur": round(p1 - p0, 4)})
            if "pc" in bn or not keep:
                piece["pc"] = pitch % 12
            if len(out) > first_piece and out[-1]["pitch"] == pitch:  # pieces of this one note only
                out[-1]["dur"] = round(out[-1]["dur"] + piece["dur"], 4)
                out[-1]["vel"] = max(out[-1].get("vel", 0), piece.get("vel", 0))
            else:
                out.append(piece)
    return out


def _upper_halfbar_chroma(
    y_harm: np.ndarray,
    y_bass: np.ndarray | None,
    sr: int,
    hop: int,
    tuning: float,
    edges: list[float],
    n_half_bars: int,
    dur_sec: float,
) -> list[np.ndarray | None]:
    """Unit chroma per half bar of the harmony above the bass: the bass stem is taken out of the mix (at its own
    least-squares level, so a mix made at other gains still loses it), and the chroma hears nothing below A3."""
    y_up = np.asarray(y_harm, dtype=np.float64)
    if y_bass is not None and y_bass.size > 0 and y_up.size > 0:
        n = min(y_up.size, y_bass.size)
        b = np.asarray(y_bass[:n], dtype=np.float64)
        bb = float(np.dot(b, b))
        if bb > 1e-12:
            gain = float(np.dot(y_up[:n], b)) / bb
            if gain > 0.0:
                y_up = y_up.copy()
                y_up[:n] = y_up[:n] - gain * b
    try:
        chroma_u = librosa.feature.chroma_cqt(
            y=y_up.astype(np.float32), sr=sr, hop_length=hop, tuning=tuning, fmin=_UPPER_FMIN_HZ, n_octaves=5)
    except Exception:
        return [None] * n_half_bars
    n_frames = chroma_u.shape[1]
    out: list[np.ndarray | None] = []
    for h in range(n_half_bars):
        t0, t1 = edges[h], edges[h + 1]
        f0 = max(0, int(librosa.time_to_frames(t0, sr=sr, hop_length=hop)))
        f1 = min(n_frames, int(librosa.time_to_frames(t1, sr=sr, hop_length=hop)))
        if f1 <= f0 or t0 >= dur_sec:
            out.append(None)
            continue
        span = f1 - f0
        pad = max(1, span // 16) if span >= 6 else 0
        s0 = f0 + pad
        s1 = f1 - pad if (f1 - pad) > s0 else f1
        c_vec = np.mean(chroma_u[:, s0:s1], axis=1).astype(np.float64)
        c_norm = float(np.linalg.norm(c_vec))
        out.append(c_vec / c_norm if c_norm >= 1e-8 else None)
    return out

MAX_BARS = 1024      # the most bars one analysis lays out (a request for more is cut to this, never a huge allocation)


def _clamp(val: float, lo: float, hi: float) -> float:
    f = float(val)
    if f != f:           # NaN compares false with everything: max/min would hand back `hi`
        return lo
    return max(lo, min(hi, f))


def _valid_bpm(bpm: Any) -> float | None:
    """A tempo hint that can be used (a finite number above 0), else None."""
    if bpm is None or isinstance(bpm, bool):
        return None
    try:
        f = float(bpm)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) and f > 0.0 else None


def _valid_bars(bars: Any) -> int | None:
    """A bar count that can be used (a finite number), cut to MAX_BARS, else None (the audio's own length is used)."""
    if bars is None or isinstance(bars, bool):
        return None
    try:
        f = float(bars)
    except (TypeError, ValueError, OverflowError):
        return None
    return int(max(-1.0, min(float(MAX_BARS), f))) if math.isfinite(f) else None


def _to_mono(y: np.ndarray) -> np.ndarray:
    arr = np.asarray(y, dtype=np.float32)
    if arr.ndim == 0 or arr.size == 0:
        return np.zeros(0, dtype=np.float32)
    while arr.ndim > 2:                      # anything deeper than (channels, samples): fold the extra axes away
        arr = np.mean(arr, axis=-1, dtype=np.float32)
    if arr.ndim > 1:
        # Handle both (channels, samples) and (samples, channels)
        if arr.shape[0] <= 8 and arr.shape[1] > arr.shape[0]:
            arr = np.mean(arr, axis=0, dtype=np.float32)
        else:
            arr = np.mean(arr, axis=-1, dtype=np.float32)
    # A float file can hold NaN or infinity (a plug-in that blew up, a damaged render): librosa refuses the whole
    # buffer for one such sample, so they are read as silence.
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    return np.ascontiguousarray(arr, dtype=np.float32)


def _chord_label(root_pc: int, quality: str) -> str:
    q = str(quality or "maj").strip().lower()
    if q == "rest":
        return "N.C."
    rname = ROOT_NAMES[int(root_pc) % 12]
    if q == "min":
        return f"{rname}m"
    if q == "sus2":
        return f"{rname}sus2"
    if q == "sus4":
        return f"{rname}sus4"
    if q == "m7":
        return f"{rname}m7"
    if q == "maj7":
        return f"{rname}maj7"
    return rname


def _lowpass_butter(y: np.ndarray, sr: int, cutoff_hz: float = 210.0, order: int = 4) -> np.ndarray:
    """Apply a zero-phase 4th-order Butterworth low-pass filter."""
    if y.size == 0 or sr <= 0:
        return y.astype(np.float32, copy=False)
    nyq = 0.5 * float(sr)
    fc = min(float(cutoff_hz), 0.9 * nyq)
    if fc <= 0.0:
        return y.astype(np.float32, copy=False)
    sos = signal.butter(order, fc, btype="low", fs=float(sr), output="sos")
    # sosfiltfilt requires len(x) > padlen (3 * (2 * n_sections + 1))
    min_len = 3 * (2 * sos.shape[0] + 1) + 4
    if y.size < min_len:
        padded = np.pad(y.astype(np.float64), (0, min_len - y.size), mode="constant")
        filtered = signal.sosfiltfilt(sos, padded)[: y.size]
    else:
        filtered = signal.sosfiltfilt(sos, y.astype(np.float64))
    return np.ascontiguousarray(filtered, dtype=np.float32)


def _find_active_start_sample(y: np.ndarray, sr: int) -> int:
    """Locate the first active sample after leading silence."""
    if y.size == 0 or sr <= 0:
        return 0
    peak = float(np.max(np.abs(y)))
    if peak < 1e-6:
        return 0
    thresh = max(1e-4, 0.02 * peak)
    above = np.flatnonzero(np.abs(y) >= thresh)
    if above.size == 0:
        return 0
    return int(above[0])


def _try_beat_this(y: np.ndarray, sr: int) -> dict[str, Any] | None:
    """Optional SOTA upgrade using ``beat_this`` if installed and usable."""
    try:
        from beat_this.inference import Audio2Beats  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        tracker = Audio2Beats(checkpoint_path="final0", device="cpu", dbn=False)
        beats, downbeats = tracker(y, sr)
        beat_times = [float(t) for t in np.asarray(beats, dtype=np.float64).reshape(-1) if np.isfinite(t)]
        downbeat_times = [float(t) for t in np.asarray(downbeats, dtype=np.float64).reshape(-1) if np.isfinite(t)]
        if len(beat_times) < 2:
            return None
        diffs = np.diff(np.asarray(beat_times, dtype=np.float64))
        diffs = diffs[diffs > 0.15]
        if diffs.size == 0:
            return None
        bpm = _clamp(60.0 / float(np.median(diffs)), 40.0, 240.0)
        downbeat_offset_sec = float(downbeat_times[0]) if downbeat_times else float(beat_times[0])
        return {
            "bpm": round(bpm, 2),
            "downbeat_offset_sec": round(max(0.0, downbeat_offset_sec), 4),
            "beat_times": [round(t, 4) for t in beat_times],
            "method": "beat_this",
        }
    except Exception:
        return None


def extract_beat_grid(
    y: np.ndarray,
    sr: int,
    bpm_hint: float | None = None,
) -> dict[str, Any]:
    """Extract beat grid, BPM, and downbeat offset (handling leading silence & pickups).

    Uses ``beat_this`` when importable; otherwise falls back to ``librosa.beat.beat_track``
    combined with onset-strength + low-frequency energy downbeat phase estimation (phase 0..3).
    """
    y_mono = _to_mono(y)
    bpm_hint = _valid_bpm(bpm_hint)          # None for 0, a negative number, NaN, infinity or text
    if y_mono.size == 0 or sr <= 0:
        fallback_bpm = _clamp(bpm_hint, 40.0, 240.0) if bpm_hint else 120.0
        return {
            "bpm": round(fallback_bpm, 2),
            "downbeat_offset_sec": 0.0,
            "beat_times": [],
            "method": "empty_fallback",
        }

    # Optional SOTA upgrade: beat_this
    bt_res = _try_beat_this(y_mono, sr)
    if bt_res is not None:
        if bpm_hint is not None and bpm_hint > 0:
            # Resolve octave errors if hint is provided
            est = float(bt_res["bpm"])
            hint = float(bpm_hint)
            if abs(est * 2.0 - hint) < abs(est - hint):
                bt_res["bpm"] = round(_clamp(est * 2.0, 40.0, 240.0), 2)
            elif abs(est * 0.5 - hint) < abs(est - hint):
                bt_res["bpm"] = round(_clamp(est * 0.5, 40.0, 240.0), 2)
        return bt_res

    hop = 512
    dur_sec = float(y_mono.size) / float(sr)
    active_start_sample = _find_active_start_sample(y_mono, sr)
    active_start_sec = float(active_start_sample) / float(sr)
    y_active = y_mono[active_start_sample:]

    if y_active.size < 2048:
        y_active = np.pad(y_active, (0, 2048 - y_active.size), mode="constant")

    onset_env = librosa.onset.onset_strength(y=y_active, sr=sr, hop_length=hop)
    hint_valid = bpm_hint is not None and float(bpm_hint) > 0.0

    try:
        if hint_valid:
            locked_hint = _clamp(float(bpm_hint), 40.0, 240.0)
            tempo, beat_frames = librosa.beat.beat_track(
                onset_envelope=onset_env,
                sr=sr,
                hop_length=hop,
                bpm=locked_hint,
                trim=False,
            )
            bpm = locked_hint
        else:
            tempo, beat_frames = librosa.beat.beat_track(
                onset_envelope=onset_env,
                sr=sr,
                hop_length=hop,
                start_bpm=120.0,
                trim=True,
            )
            t_val = float(np.asarray(tempo).reshape(-1)[0]) if np.asarray(tempo).size else 120.0
            bpm = _clamp(t_val, 40.0, 240.0) if t_val > 0 else 120.0
    except Exception:
        bpm = _clamp(float(bpm_hint), 40.0, 240.0) if hint_valid else 120.0
        beat_frames = np.asarray([], dtype=int)

    beat_dur = 60.0 / float(bpm)
    rel_beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop).astype(np.float64)
    rel_beats = rel_beats[np.isfinite(rel_beats)]

    # If beat_track returned too few beats (e.g. smooth sustained pads), build a regular grid from active_start_sec
    if rel_beats.size < 2:
        active_dur = max(0.0, dur_sec - active_start_sec)
        n_beats = max(1, int(math.floor(active_dur / max(1e-6, beat_dur))) + 1)
        rel_beats = np.arange(n_beats, dtype=np.float64) * beat_dur
    else:
        # Back-fill beat 0 if beat_track skipped the very first onset of y_active
        while rel_beats[0] >= 0.75 * beat_dur:
            rel_beats = np.insert(rel_beats, 0, max(0.0, rel_beats[0] - beat_dur))
        # If first beat is very close to 0.0 (within 15% of a beat), anchor cleanly to 0.0
        if rel_beats[0] <= 0.15 * beat_dur:
            shift = rel_beats[0]
            # Only pull toward 0 if onset at 0 is at least comparable
            rel_beats = np.maximum(0.0, rel_beats - shift)

    beat_times = (rel_beats + active_start_sec).tolist()
    beat_times = [t for t in beat_times if t <= dur_sec + 0.05]
    if not beat_times:
        beat_times = [active_start_sec]

    # Downbeat phase estimation: test phase 0..3 against beat-level low-frequency energy + onset strength
    y_low = _lowpass_butter(y_mono, sr, cutoff_hz=200.0, order=4)
    # Pad leading silence by 4 hops so an onset right at t=0.0 gets full spectral flux
    pad_hops = 4
    y_ons_padded = np.pad(y_mono, (pad_hops * hop, 0), mode="constant")
    full_onset = librosa.onset.onset_strength(y=y_ons_padded, sr=sr, hop_length=hop)[pad_hops:]
    n_onset = full_onset.size

    beat_low_energy = np.zeros(len(beat_times), dtype=np.float64)
    beat_onset_val = np.zeros(len(beat_times), dtype=np.float64)
    win_pre = int(round(0.03 * sr))
    win_post = int(round(min(0.18, 0.35 * beat_dur) * sr))

    for i, bt in enumerate(beat_times):
        center = int(round(bt * sr))
        s0 = max(0, center - win_pre)
        s1 = min(y_low.size, center + win_post)
        if s1 > s0:
            seg = y_low[s0:s1].astype(np.float64)
            beat_low_energy[i] = float(np.sqrt(np.mean(seg * seg)))
        f_idx = int(librosa.time_to_frames(bt, sr=sr, hop_length=hop))
        f0 = max(0, f_idx - 1)
        f1 = min(n_onset, f_idx + 2)
        if f1 > f0:
            beat_onset_val[i] = float(np.max(full_onset[f0:f1]))

    max_low = float(np.max(beat_low_energy)) if beat_low_energy.size else 0.0
    max_ons = float(np.max(beat_onset_val)) if beat_onset_val.size else 0.0
    norm_low = beat_low_energy / max_low if max_low > 1e-8 else beat_low_energy
    norm_ons = beat_onset_val / max_ons if max_ons > 1e-8 else beat_onset_val
    beat_score = 0.65 * norm_low + 0.35 * norm_ons

    best_phase = 0
    best_phase_score = -1e9
    max_phase = min(4, len(beat_times))
    # Require a clear margin before skipping past beat 0 when beat 0 already has strong bass/kick energy
    phase0_bonus = 0.14 if (norm_low.size > 0 and norm_low[0] >= 0.5) else 0.04
    for p in range(max_phase):
        idxs = list(range(p, len(beat_times), 4))
        if not idxs:
            continue
        score = float(np.mean(beat_score[idxs]))
        if p == 0:
            score += phase0_bonus
        if score > best_phase_score:
            best_phase_score = score
            best_phase = p

    downbeat_offset_sec = float(beat_times[best_phase]) if best_phase < len(beat_times) else active_start_sec
    downbeat_offset_sec = max(0.0, downbeat_offset_sec)

    return {
        "bpm": round(float(bpm), 2),
        "downbeat_offset_sec": round(downbeat_offset_sec, 4),
        "beat_times": [round(float(t), 4) for t in beat_times],
        "method": "librosa_downbeat",
    }


def _try_torchcrepe_f0(
    y_lp: np.ndarray,
    sr: int,
    hop_length: int = 512,
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Optional SOTA bass pitch tracker using ``torchcrepe`` if installed."""
    try:
        import torch  # type: ignore[import-not-found]
        import torchcrepe  # type: ignore[import-not-found]
    except Exception:
        return None
    try:
        audio_t = torch.tensor(y_lp, dtype=torch.float32).unsqueeze(0)
        f0_t, pd_t = torchcrepe.predict(
            audio_t,
            sr,
            hop_length=hop_length,
            fmin=30.0,
            fmax=220.0,
            model="tiny",
            return_periodicity=True,
            device="cpu",
        )
        f0 = f0_t.squeeze(0).detach().cpu().numpy().astype(np.float64)
        prob = pd_t.squeeze(0).detach().cpu().numpy().astype(np.float64)
        voiced = prob >= 0.25
        return f0, voiced, prob
    except Exception:
        return None


def _fold_bass_midi(midi_val: int) -> int:
    """Fold a MIDI pitch into the strictly mono bass range 26..48."""
    m = int(midi_val)
    while m < 26:
        m += 12
    while m > 48:
        m -= 12
    return m


def extract_bassline(
    y_bass: np.ndarray,
    sr: int,
    beat_times: list[float],
    bpm: float,
    bars: int,
    downbeat_offset_sec: float | None = None,
    half_bar_edges: list[float] | None = None,
) -> dict[str, Any]:
    """Extract half-bar bass pitch classes, MIDI pitches, and mono bass MIDI notes.

    Low-passes ``y_bass`` below 210 Hz (4th-order Butterworth), tracks pitch with
    ``torchcrepe`` (if installed) or ``librosa.pyin`` with RMS gating, and aggregates
    median confident pitch per half-bar (2 beats) anchored to ``downbeat_offset_sec``, or between the given
    ``half_bar_edges`` (seconds, one more than there are half bars).
    """
    n_bars = max(1, _valid_bars(bars) or 1)
    n_half_bars = n_bars * 2
    y_mono = _to_mono(y_bass)

    if downbeat_offset_sec is None:
        anchor_sec = float(beat_times[0]) if beat_times else 0.0
    else:
        anchor_sec = float(downbeat_offset_sec)
    anchor_sec = max(0.0, anchor_sec) if math.isfinite(anchor_sec) else 0.0

    safe_bpm = _clamp(_valid_bpm(bpm) or 120.0, 40.0, 240.0)
    half_bar_sec = 2.0 * 60.0 / safe_bpm
    edges = half_bar_edges or [anchor_sec + h * half_bar_sec for h in range(n_half_bars + 1)]

    if y_mono.size == 0 or sr <= 0 or float(np.max(np.abs(y_mono))) < 1e-6:
        return {
            "half_bar_bass_pc": [None] * n_half_bars,
            "half_bar_bass_midi": [None] * n_half_bars,
            "bass_midi_notes": [],
            "method": "silent",
        }

    hop = 512
    y_lp = _lowpass_butter(y_mono, sr, cutoff_hz=210.0, order=4)
    if y_lp.size < 2048:
        y_lp = np.pad(y_lp, (0, 2048 - y_lp.size), mode="constant")

    rms = librosa.feature.rms(y=y_lp, frame_length=2048, hop_length=hop)[0].astype(np.float64)
    max_rms = float(np.max(rms)) if rms.size else 0.0
    if max_rms < 1e-6:
        return {
            "half_bar_bass_pc": [None] * n_half_bars,
            "half_bar_bass_midi": [None] * n_half_bars,
            "bass_midi_notes": [],
            "method": "silent",
        }

    crepe_res = _try_torchcrepe_f0(y_lp, sr, hop_length=hop)
    if crepe_res is not None:
        f0, voiced_flag, voiced_prob = crepe_res
        method = "torchcrepe"
    else:
        # pyin needs a frame that holds a full period of the lowest pitch: 2048 samples is enough up to about
        # 61 kHz, and above that (88.2 / 96 kHz audio) it refused to run at all
        pyin_frame = 2048
        while pyin_frame - 1 < float(sr) / 30.0:
            pyin_frame *= 2
        if y_lp.size < pyin_frame:
            y_lp = np.pad(y_lp, (0, pyin_frame - y_lp.size), mode="constant")
        f0, voiced_flag, voiced_prob = librosa.pyin(
            y_lp,
            fmin=30.0,
            fmax=min(220.0, 0.45 * float(sr)),
            sr=sr,
            hop_length=hop,
            frame_length=pyin_frame,
        )
        f0 = np.asarray(f0, dtype=np.float64)
        voiced_flag = np.asarray(voiced_flag, dtype=bool)
        voiced_prob = np.asarray(voiced_prob, dtype=np.float64)
        method = "pyin"

    n_frames = min(rms.size, f0.size, voiced_flag.size, voiced_prob.size)
    rms = rms[:n_frames]
    f0 = f0[:n_frames]
    voiced_flag = voiced_flag[:n_frames]
    voiced_prob = voiced_prob[:n_frames]

    rms_thresh = max(1e-4, 0.08 * max_rms)
    dur_sec = float(y_mono.size) / float(sr)

    half_bar_bass_pc: list[int | None] = []
    half_bar_bass_midi: list[int | None] = []
    half_bar_rms: list[float] = []

    for h in range(n_half_bars):
        t0, t1 = edges[h], edges[h + 1]
        if t0 >= dur_sec:
            half_bar_bass_pc.append(None)
            half_bar_bass_midi.append(None)
            half_bar_rms.append(0.0)
            continue

        f0_idx = max(0, int(librosa.time_to_frames(t0, sr=sr, hop_length=hop)))
        f1_idx = min(n_frames, int(librosa.time_to_frames(t1, sr=sr, hop_length=hop)))
        if f1_idx <= f0_idx:
            half_bar_bass_pc.append(None)
            half_bar_bass_midi.append(None)
            half_bar_rms.append(0.0)
            continue

        # Trim a tiny boundary margin to avoid pitch-glide bleed from adjacent half-bars
        span = f1_idx - f0_idx
        pad = max(1, span // 12) if span >= 6 else 0
        s0 = f0_idx + pad
        s1 = f1_idx - pad if (f1_idx - pad) > s0 else f1_idx

        seg_rms = rms[s0:s1]
        hb_rms = float(np.mean(seg_rms)) if seg_rms.size else 0.0
        half_bar_rms.append(hb_rms)

        if hb_rms < rms_thresh:
            half_bar_bass_pc.append(None)
            half_bar_bass_midi.append(None)
            continue

        seg_f0 = f0[s0:s1]
        seg_voiced = voiced_flag[s0:s1]
        seg_prob = voiced_prob[s0:s1]

        confident = seg_voiced & np.isfinite(seg_f0) & (seg_f0 > 0.0) & (seg_rms >= rms_thresh) & (seg_prob >= 0.15)
        if not np.any(confident):
            confident = np.isfinite(seg_f0) & (seg_f0 > 0.0) & (seg_rms >= rms_thresh)
        if not np.any(confident):
            confident = np.isfinite(seg_f0) & (seg_f0 > 0.0)

        if not np.any(confident):
            half_bar_bass_pc.append(None)
            half_bar_bass_midi.append(None)
            continue

        med_hz = float(np.median(seg_f0[confident]))
        raw_midi = int(round(float(librosa.hz_to_midi(med_hz))))
        midi_note = _fold_bass_midi(raw_midi)
        half_bar_bass_midi.append(midi_note)
        half_bar_bass_pc.append(midi_note % 12)

    # Build strictly mono bass_midi_notes in song beats (merging consecutive identical pitches)
    bass_midi_notes: list[dict[str, Any]] = []
    for h, midi_note in enumerate(half_bar_bass_midi):
        if midi_note is None:
            continue
        start_beat = round(float(h * 2.0), 4)
        vel = int(round(_clamp(64.0 + 48.0 * (half_bar_rms[h] / max(1e-8, max_rms)), 48.0, 118.0)))
        if (
            bass_midi_notes
            and bass_midi_notes[-1]["pitch"] == midi_note
            and abs((bass_midi_notes[-1]["start"] + bass_midi_notes[-1]["dur"]) - start_beat) < 1e-4
        ):
            bass_midi_notes[-1]["dur"] = round(float(bass_midi_notes[-1]["dur"] + 2.0), 4)
            bass_midi_notes[-1]["vel"] = max(bass_midi_notes[-1]["vel"], vel)
        else:
            bass_midi_notes.append({
                "pitch": int(midi_note),
                "start": start_beat,
                "dur": 2.0,
                "vel": vel,
            })

    return {
        "half_bar_bass_pc": half_bar_bass_pc,
        "half_bar_bass_midi": half_bar_bass_midi,
        "bass_midi_notes": bass_midi_notes,
        "method": method,
    }


def _build_chord_templates() -> list[tuple[int, str, np.ndarray, float, list[int]]]:
    """Build 12 x {maj, min, sus2, sus4, m7, maj7} L2-normalized chroma templates."""
    specs: list[tuple[int, str, np.ndarray, float, list[int]]] = []
    for r in range(12):
        for qname, q_ivs, q_w, prior in _QUALITY_DEFS:
            vec = np.zeros(12, dtype=np.float64)
            tones: list[int] = []
            for iv, w in zip(q_ivs, q_w):
                pc = (r + iv) % 12
                vec[pc] = w
                tones.append(pc)
            vec /= float(np.linalg.norm(vec))
            specs.append((r, qname, vec, prior, tones))
    return specs


def _estimate_global_key(chroma: np.ndarray, rms: np.ndarray) -> tuple[int, str, str, list[int]]:
    """Estimate global key and scale via RMS-weighted Krumhansl-Schmuckler correlation."""
    if chroma.shape[1] == 0:                 # no frames at all: the mean of nothing is NaN (and a warning)
        chroma, rms = np.zeros((12, 1), dtype=np.float64), np.zeros(1, dtype=np.float64)
    weights = np.maximum(rms, 0.0)
    if float(np.sum(weights)) > 1e-6:
        global_chroma = np.average(chroma, axis=1, weights=weights)
    else:
        global_chroma = np.mean(chroma, axis=1)

    gc = np.asarray(global_chroma, dtype=np.float64)
    gc_centered = gc - np.mean(gc)
    gc_norm = float(np.linalg.norm(gc_centered))

    best_corr = -2.0
    best_root = 9  # A
    best_scale = "Minor"
    if gc_norm > 1e-8:
        for r in range(12):
            for prof, sname in ((_KS_MAJOR, "Major"), (_KS_MINOR, "Minor")):
                rolled = np.roll(prof, r)
                rc = rolled - np.mean(rolled)
                corr = float(np.dot(gc_centered, rc) / (gc_norm * float(np.linalg.norm(rc)) + 1e-12))
                if corr > best_corr:
                    best_corr = corr
                    best_root = r
                    best_scale = sname

    root_name = ROOT_NAMES[best_root]
    ivs = list(SCALES.get(best_scale) or ([0, 2, 4, 5, 7, 9, 11] if best_scale == "Major" else [0, 2, 3, 5, 7, 8, 10]))
    return best_root, root_name, best_scale, ivs


def _viterbi_decode(
    emissions: np.ndarray,
    state_roots: np.ndarray,
    change_penalty: float = -0.06,
    same_root_change_penalty: float = -0.08,
) -> list[int]:
    """Viterbi smoothing over active half-bar emission scores."""
    n_steps, n_states = emissions.shape
    if n_steps == 0:
        return []
    if n_steps == 1:
        return [int(np.argmax(emissions[0]))]

    # Transition matrix: 0 on self-transition, penalty on chord change
    trans = np.full((n_states, n_states), change_penalty, dtype=np.float64)
    same_root_mask = state_roots[:, None] == state_roots[None, :]
    trans[same_root_mask] = same_root_change_penalty
    np.fill_diagonal(trans, 0.0)

    dp = np.empty((n_steps, n_states), dtype=np.float64)
    back = np.empty((n_steps, n_states), dtype=np.int32)
    dp[0] = emissions[0]
    back[0] = -1

    for t in range(1, n_steps):
        scores = dp[t - 1][:, None] + trans
        best_prev = np.argmax(scores, axis=0)
        back[t] = best_prev
        dp[t] = scores[best_prev, np.arange(n_states)] + emissions[t]

    path = [0] * n_steps
    path[-1] = int(np.argmax(dp[-1]))
    for t in range(n_steps - 2, -1, -1):
        path[t] = int(back[t + 1, path[t + 1]])
    return path


def analyze_harmony_subbar(
    y_harm: np.ndarray,
    y_bass: np.ndarray | None,
    sr: int,
    bpm: float | None = None,
    bars: int | None = None,
    cap_bars: bool = False,
    strict_key_lock: bool = True,
    song_beats: list[float] | None = None,
) -> dict[str, Any]:
    """Run full V4 beat-aligned half-bar harmonic analysis and direct bassline extraction.

    ``song_beats``: where the song's beats are, in seconds, from the first beat of its first bar, when that is known (the
    open session's own bars). Nothing is guessed from the sound then: a downbeat taken two beats off reads every chord
    half over the bar line."""
    try:
        sr = int(sr)
    except (TypeError, ValueError, OverflowError):
        sr = 0
    if sr <= 0:
        raise ValueError("the sample rate must be above 0")
    bpm, bars = _valid_bpm(bpm), _valid_bars(bars)
    y_harm_mono = _to_mono(y_harm)
    y_bass_mono = _to_mono(y_bass) if y_bass is not None else None

    # Combine harmonic + bass for beat/downbeat grid when both are available
    if y_bass_mono is not None and y_bass_mono.size > 0 and y_harm_mono.size > 0:
        n_mix = min(y_harm_mono.size, y_bass_mono.size)
        y_grid = y_harm_mono[:n_mix] + y_bass_mono[:n_mix]
    else:
        y_grid = y_harm_mono

    known = [float(t) for t in song_beats] if song_beats is not None and len(song_beats) >= 2 else None
    if known is not None:
        pace = (known[-1] - known[0]) / (len(known) - 1)
        grid: dict[str, Any] = {"bpm": bpm or _clamp(60.0 / max(1e-6, pace), 40.0, 240.0),
                                "downbeat_offset_sec": known[0], "beat_times": known, "method": "song_bars"}
    else:
        grid = extract_beat_grid(y_grid, sr, bpm_hint=bpm)
    locked_bpm = float(grid["bpm"])
    downbeat_offset_sec = float(grid["downbeat_offset_sec"])
    beat_times = list(grid["beat_times"])

    dur_sec = float(y_harm_mono.size) / float(sr) if sr > 0 else 0.0
    bar_sec = 4.0 * 60.0 / max(1e-6, locked_bpm)
    half_bar_sec = 0.5 * bar_sec
    active_dur = max(0.0, dur_sec - downbeat_offset_sec)
    audio_bars = max(1, int(math.ceil(max(0.0, active_dur / max(1e-6, bar_sec) - 1e-3))))
    if known is not None and dur_sec <= known[-1]:
        audio_bars = max(1, int(math.ceil((bisect.bisect_left(known, dur_sec) - 0.25) / 4.0)))

    if bars is None:
        n_bars = max(1, min(256, audio_bars))
    elif cap_bars:
        n_bars = max(1, min(256, int(bars)))
    else:
        n_bars = max(int(bars), min(256, audio_bars))

    n_half_bars = n_bars * 2
    edges = [downbeat_offset_sec + h * half_bar_sec for h in range(n_half_bars + 1)]
    if known is not None:
        for h in range(n_half_bars + 1):                 # past the last known beat the song keeps its tempo
            i = 2 * h
            edges[h] = known[i] if i < len(known) else known[-1] + (i - len(known) + 1) * 60.0 / locked_bpm
    hop = 512

    # Pad very short harmonic audio so HPSS and CQT never fail
    y_work = y_harm_mono
    if y_work.size < 4096:
        y_work = np.pad(y_work, (0, 4096 - y_work.size), mode="constant")

    # HPSS harmonic separation + tuning correction + CQT chroma
    if float(np.max(np.abs(y_work))) < 1e-6:
        y_harmonic = y_work
        tuning = 0.0
    else:
        try:
            # librosa.effects.harmonic(y_work, margin=2.0) to the last bit on every machine, with the median filters
            # threaded: the whole signal goes through librosa's own STFT/ISTFT (not block by block, whose FFT batching
            # differed in the last bit on GitHub's Macs and could flip a near-tie chord label)
            from hypnomix.ears.key import harmonic_whole
            y_harmonic = harmonic_whole(y_work, margin=2.0)
        except Exception:
            y_harmonic = y_work

        try:
            tuning = float(librosa.estimate_tuning(y=y_harmonic, sr=sr))
            if not np.isfinite(tuning):
                tuning = 0.0
        except Exception:
            tuning = 0.0

    chroma = librosa.feature.chroma_cqt(y=y_harmonic, sr=sr, hop_length=hop, tuning=tuning)
    rms = librosa.feature.rms(y=y_harmonic, frame_length=2048, hop_length=hop)[0].astype(np.float64)
    n_frames = min(chroma.shape[1], rms.size)
    chroma = chroma[:, :n_frames]
    rms = rms[:n_frames]

    # Direct bassline extraction (uses y_bass if provided, else y_harm low-passed < 210 Hz)
    bass_src = y_bass_mono if (y_bass_mono is not None and y_bass_mono.size > 0) else y_harm_mono
    bass_res = extract_bassline(
        bass_src,
        sr,
        beat_times,
        locked_bpm,
        n_bars,
        downbeat_offset_sec=downbeat_offset_sec,
        half_bar_edges=edges,
    )
    half_bar_bass_pc: list[int | None] = bass_res["half_bar_bass_pc"]
    bass_midi_notes: list[dict[str, Any]] = bass_res["bass_midi_notes"]

    # Global key & scale
    root_pc, root_name, scale_name, ivs = _estimate_global_key(chroma, rms)
    scale_pcs = {(root_pc + iv) % 12 for iv in ivs}

    # Build 72 chord templates
    templates = _build_chord_templates()
    n_states = len(templates)
    template_mat = np.stack([t[2] for t in templates], axis=0)  # (72, 12)
    template_priors = np.asarray([t[3] for t in templates], dtype=np.float64)
    state_roots = np.asarray([t[0] for t in templates], dtype=np.int32)
    relaxed_bonus = np.asarray(
        [0.015 if set(t[4]).issubset(scale_pcs) else 0.0 for t in templates],
        dtype=np.float64,
    )
    if strict_key_lock:
        diatonic_scores = []
        for t in templates:
            tones_set = set(t[4])
            if tones_set.issubset(scale_pcs):
                diatonic_scores.append(0.06)
            else:
                out_count = len(tones_set - scale_pcs)
                root_pen = -0.30 if t[0] not in scale_pcs else 0.0
                diatonic_scores.append(root_pen - 0.12 * out_count)
        diatonic_bonus = np.asarray(diatonic_scores, dtype=np.float64)
    else:
        diatonic_bonus = relaxed_bonus

    # First pass: pool RMS & chroma per half-bar anchored to downbeat_offset_sec
    hb_rms_list: list[float] = []
    hb_chroma_units: list[np.ndarray | None] = []

    for h in range(n_half_bars):
        t0, t1 = edges[h], edges[h + 1]
        f0 = max(0, int(librosa.time_to_frames(t0, sr=sr, hop_length=hop)))
        f1 = min(n_frames, int(librosa.time_to_frames(t1, sr=sr, hop_length=hop)))
        if f1 <= f0 or t0 >= dur_sec:
            hb_rms_list.append(0.0)
            hb_chroma_units.append(None)
            continue

        span = f1 - f0
        pad = max(1, span // 16) if span >= 6 else 0
        s0 = f0 + pad
        s1 = f1 - pad if (f1 - pad) > s0 else f1

        hb_rms = float(np.mean(rms[s0:s1]))
        hb_rms_list.append(hb_rms)

        c_vec = np.mean(chroma[:, s0:s1], axis=1).astype(np.float64)
        c_norm = float(np.linalg.norm(c_vec))
        if c_norm < 1e-8:
            hb_chroma_units.append(None)
        else:
            hb_chroma_units.append(c_vec / c_norm)

    max_hb_rms = max(hb_rms_list) if hb_rms_list else 0.0
    silence_thresh = max(1e-4, 0.06 * max_hb_rms)

    # Compute emission scores for active half-bars and decode contiguous active runs with Viterbi
    active_flags: list[bool] = [
        (hb_rms_list[h] >= silence_thresh and hb_chroma_units[h] is not None)
        for h in range(n_half_bars)
    ]

    # The key lock snaps the bass into the key and holds chords to it, so a stray half-step glitch never becomes a
    # wrong note. A chord from outside the key that the song really plays (a borrowed Ab or Bb in C, the F before a
    # key change) is kept: the bass plays its root and the chord's notes match it clearly better than any chord in
    # the key. Those half bars keep the bass as played and are read without the lock.
    borrowed_hb = [False] * n_half_bars
    stray_bass_hb = [False] * n_half_bars
    if strict_key_lock:
        diatonic_idx = [i for i, t in enumerate(templates) if set(t[4]).issubset(scale_pcs)]
        for h in range(n_half_bars):
            bpc = half_bar_bass_pc[h]
            if bpc is None or not active_flags[h] or not diatonic_idx:
                continue
            outside = [
                i for i, t in enumerate(templates)
                if t[0] == bpc and t[1] in ("maj", "min") and not set(t[4]).issubset(scale_pcs)
            ]
            if not outside:
                continue
            cos = template_mat @ hb_chroma_units[h]
            best_out = max(float(cos[i]) for i in outside)
            best_in = max(float(cos[i]) for i in diatonic_idx)
            if best_out >= _BORROWED_MIN_MATCH and best_out >= best_in + _BORROWED_MARGIN:
                borrowed_hb[h] = True
        # The bass alone can make its own chord: its note (and a bright bass's overtones: the 3rd harmonic is its
        # 5th, the 5th its major 3rd) sits in the chroma above. So every candidate is checked again on the upper
        # harmony only (the bass stem taken out when there is one, and nothing below A3), where the chord must
        # match as clearly and its 3rd must sound on its own. Songs with no candidate skip this (no extra work).
        cand = [h for h in range(n_half_bars) if borrowed_hb[h]]
        # A bass note outside the key: a borrowed chord's root, or a stray note (a slip, a slide, a passing note).
        # Only with a bass stem of its own: read from a full mix the bass note is often a guess, and the stray
        # rule below then changed about 7% of the chords of real songs with nothing to show it was better.
        has_bass_stem = y_bass_mono is not None and y_bass_mono.size > 0
        off_key_bass = [h for h in range(n_half_bars)
                        if has_bass_stem and active_flags[h] and half_bar_bass_pc[h] is not None
                        and half_bar_bass_pc[h] not in scale_pcs]
        upper_units: list[np.ndarray | None] = []
        if cand or off_key_bass:
            upper_units = _upper_halfbar_chroma(
                y_harm_mono, y_bass_mono, sr, hop, tuning, edges, n_half_bars, dur_sec)
            for h in cand:
                borrowed_hb[h] = False
                u = upper_units[h] if h < len(upper_units) else None
                bpc = half_bar_bass_pc[h]
                if u is None or bpc is None:
                    continue
                cos_u = template_mat @ u
                outside = [
                    i for i, t in enumerate(templates)
                    if t[0] == bpc and t[1] in ("maj", "min") and not set(t[4]).issubset(scale_pcs)
                ]
                bo_i = max(outside, key=lambda i: float(cos_u[i]))
                best_out = float(cos_u[bo_i])
                best_in = max(float(cos_u[i]) for i in diatonic_idx)
                third_pc = (bpc + (4 if templates[bo_i][1] == "maj" else 3)) % 12
                third_ok = float(u[third_pc]) >= _BORROWED_THIRD_MIN * float(np.max(u))
                if best_out >= _BORROWED_MIN_MATCH and best_out >= best_in + _BORROWED_MARGIN and third_ok:
                    borrowed_hb[h] = True
        # A stray bass note (outside the key, not a borrowed chord's root) says nothing about the chord: its half
        # bar is read from the upper harmony alone, with no bass-root pull (a bright bass's overtones made Cm, E or
        # Gm out of a G chord).
        for h in off_key_bass:
            if not borrowed_hb[h] and h < len(upper_units) and upper_units[h] is not None:
                hb_chroma_units[h] = upper_units[h]
                stray_bass_hb[h] = True
        bass_midi_notes = _lock_bass_notes_by_half_bar(bass_midi_notes, borrowed_hb, root_pc, ivs)
        half_bar_bass_pc = [
            pc if (pc is None or borrowed_hb[h]) else (quantize_midi_to_scale(36 + int(pc), root_pc, ivs) % 12)
            for h, pc in enumerate(half_bar_bass_pc)
        ]

    raw_cos_mat = np.zeros((n_half_bars, n_states), dtype=np.float64)
    emit_mat = np.full((n_half_bars, n_states), -1e9, dtype=np.float64)

    for h in range(n_half_bars):
        if not active_flags[h]:
            continue
        c_unit = hb_chroma_units[h]
        assert c_unit is not None
        raw_cos = template_mat @ c_unit  # (72,)
        raw_cos_mat[h] = raw_cos

        # Bass-root anchoring bonus
        bpc = half_bar_bass_pc[h]
        bass_bonus = np.zeros(n_states, dtype=np.float64)
        if bpc is not None and not stray_bass_hb[h]:
            for s_idx, (r, _q, _vec, _prior, tones) in enumerate(templates):
                if bpc == r:
                    bass_bonus[s_idx] = 0.18
                elif bpc in tones[1:3]:
                    bass_bonus[s_idx] = 0.05
                elif bpc not in tones:
                    bass_bonus[s_idx] = -0.04

        emit_mat[h] = raw_cos + template_priors + (relaxed_bonus if borrowed_hb[h] else diatonic_bonus) + bass_bonus

    chosen_states: list[int | None] = [None] * n_half_bars
    run_start: int | None = None
    for h in range(n_half_bars + 1):
        is_act = active_flags[h] if h < n_half_bars else False
        if is_act and run_start is None:
            run_start = h
        elif not is_act and run_start is not None:
            seg_path = _viterbi_decode(emit_mat[run_start:h], state_roots)
            for offset, st in enumerate(seg_path):
                chosen_states[run_start + offset] = st
            run_start = None

    half_bar_chords: list[dict[str, Any]] = []
    for h in range(n_half_bars):
        energy = round(hb_rms_list[h] / max_hb_rms, 4) if max_hb_rms > 1e-6 else 0.0
        st = chosen_states[h]
        if st is None:
            half_bar_chords.append({
                "half_bar": h,
                "bar": h // 2,
                "half": h % 2,
                "start_beat": round(float(h * 2.0), 4),
                "dur_beats": 2.0,
                "root_pc": root_pc,
                "quality": "rest",
                "label": "N.C.",
                "tones": [],
                "bass_pc": half_bar_bass_pc[h],
                "energy": energy,
                "confidence": 1.0,
            })
        else:
            r, qname, _vec, _prior, tones = templates[st]
            conf = round(float(_clamp(raw_cos_mat[h, st], 0.0, 1.0)), 4)
            half_bar_chords.append({
                "half_bar": h,
                "bar": h // 2,
                "half": h % 2,
                "start_beat": round(float(h * 2.0), 4),
                "dur_beats": 2.0,
                "root_pc": r,
                "quality": qname,
                "label": _chord_label(r, qname),
                "tones": list(tones),
                "bass_pc": half_bar_bass_pc[h],
                "energy": energy,
                "confidence": conf,
            })

    # Collapse pairs of half-bars into backward-compatible bar_chords
    bar_chords: list[dict[str, Any]] = []
    for b in range(n_bars):
        hb0 = half_bar_chords[2 * b]
        hb1 = half_bar_chords[2 * b + 1]
        bar_energy = round(0.5 * (hb0["energy"] + hb1["energy"]), 4)

        if hb0["quality"] != "rest":
            primary = hb0
        elif hb1["quality"] != "rest":
            primary = hb1
        else:
            primary = hb0

        entry: dict[str, Any] = {
            "bar": b,
            "root_pc": primary["root_pc"],
            "quality": primary["quality"],
            "label": primary["label"],
            "tones": list(primary["tones"]),
            "energy": bar_energy,
            "confidence": primary["confidence"],
        }
        if (
            hb0["quality"] != "rest"
            and hb1["quality"] != "rest"
            and (hb0["root_pc"], hb0["quality"]) != (hb1["root_pc"], hb1["quality"])
        ):
            entry["second_half"] = {
                "root_pc": hb1["root_pc"],
                "quality": hb1["quality"],
                "label": hb1["label"],
                "tones": list(hb1["tones"]),
                "bass_pc": hb1["bass_pc"],
                "energy": hb1["energy"],
                "confidence": hb1["confidence"],
            }
        bar_chords.append(entry)

    method = f"{grid['method']}+hpss_cqt_viterbi+{bass_res['method']}"
    return {
        "bpm": round(locked_bpm, 2),
        "downbeat_offset_sec": round(downbeat_offset_sec, 4),
        "beat_times": beat_times,
        "bars": n_bars,
        "root": root_name,
        "root_pc": root_pc,
        "scale": scale_name,
        "ivs": ivs,
        "half_bar_chords": half_bar_chords,
        "bar_chords": bar_chords,
        "chords": [c["label"] for c in bar_chords],
        "bass_midi_notes": bass_midi_notes,
        "method": method,
    }
