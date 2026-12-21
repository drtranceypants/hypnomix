"""HypnoMix Studio V4 · Headless Studio-Grade Synth Renderer, LUFS Auto-Blender & STFT Unmasker.

Uses ONLY `numpy`, `scipy`, `soundfile`, and `pyloudnorm` (zero extra installs required
inside `/Applications/HypnoMix.app`'s bundled Python; optionally integrates `vita` if present).

Provides:
  1. 48 kHz stereo studio-grade chill/melodic dubstep stem synthesis from `remix["tracks"]`
     and `remix["automation"]`:
       - Dubstep Drums (punchy 145->42 Hz sub-kick, 195 Hz layered snare + plate tail, crisp hats)
       - Mono Sub-Bass (click-free mono sine + 8% 2nd harmonic, smooth glide, 110 Hz LPF, sidechain)
       - Melodic Wobble Bass (5-voice detuned stereo Reese, 110 Hz HPF, sweeping LPF, tanh warmth)
       - Atmospheric Pad (7-voice lush detuned pad, 180 ms/550 ms env, 180-1800 Hz, shimmer FDN reverb
         with hard-cut washout on Drop Beat 1)
       - Risers & FX (bandpass-swept noise uplifter, pitched swell, Drop Beat 1 sub-drop impact)
  2. Automatic LUFS loudness matching (`pyloudnorm.Meter(sr)`) strictly relative to the host song.
  3. STFT cross-adaptive spectral unmasking (`scipy.signal.stft`/`istft`) on `pad` and `wobble_bass`
     carving 300 Hz - 4.5 kHz by up to -6 dB whenever the host song's midrange/vocals are active,
     plus a true-peak soft ceiling at -1.5 dBFS.
"""
from __future__ import annotations

import datetime
import math
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy import signal

try:
    import vita as _vita  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional accelerator
    _vita = None

DEFAULT_SR = 48000
# The five remix parts are made and levelled side by side in this many threads (the filters, FFTs and resampling let
# go of the GIL): each part is the same pure function of its notes as one by one, so the stems are the same bit for bit
# (tests/test_render_speed_exact.py). 1 makes them one after another.
RENDER_THREADS = max(1, min(5, os.cpu_count() or 1))
DEFAULT_HOST_LUFS = -16.0
HOST_MAX_SEC = 900.0           # the most of the host song read (from the remix's start) to measure and unmask against
PEAK_CEILING_DBFS = -1.5
BASS_MONO_CROSSOVER_HZ = 120.0
PHASE_ALIGN_MAX_SHIFT_MS = 6.0

# Strictly relative to host song integrated LUFS: drums locked where approved, melodic/sub stems clearly audible
ROLE_LUFS_OFFSETS_DB: dict[str, float] = {
    "drums": -9.5,
    "sub_bass": -7.0,
    "wobble_bass": -8.0,
    "pad": -10.0,
    "fx": -12.0,
}

_STEM_FILENAMES: dict[str, str] = {
    "drums": "01_dubstep_drums.wav",
    "sub_bass": "02_mono_sub_bass.wav",
    "wobble_bass": "03_melodic_wobble_bass.wav",
    "pad": "04_atmospheric_pad.wav",
    "fx": "05_risers_fx.wav",
}


# ---------------------------------------------------------------------------
# Basic Helpers
# ---------------------------------------------------------------------------

def _midi_to_hz(midi_pitch: float) -> float:
    return 440.0 * (2.0 ** ((float(midi_pitch) - 69.0) / 12.0))


def _num(v: Any, default: Any) -> Any:
    """`v` as a finite float; `default` when it is missing or is not a usable number."""
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return f if math.isfinite(f) else default


_MAX_NOTE_BEAT = 1.0e6            # far past any song: a start or length beyond it is a mistake in the plan


def _clean_notes(notes: Any) -> list[dict[str, Any]]:
    """The notes a synth can place: dicts only, with a finite start at or after beat 0 and plain numbers for pitch,
    velocity and length (an unusable one is left out, so the synth's own default applies). A remix plan is written
    by a language model or sent by the page: one bad value must leave out that note, never stop the render (a
    negative start used to index from the end of the song, or fail the whole stem)."""
    out: list[dict[str, Any]] = []
    for n in notes if isinstance(notes, (list, tuple)) else ():
        if not isinstance(n, dict):
            continue
        start = _num(n.get("start", 0.0), None)
        if start is None or start < 0.0 or start > _MAX_NOTE_BEAT:
            continue
        c = dict(n)
        c["start"] = start
        for k in ("pitch", "vel"):
            if k in c:
                v = _num(c[k], None)
                if v is None:
                    del c[k]
                else:
                    c[k] = int(max(0.0, min(127.0, v)))
        if "dur" in c:
            v = _num(c["dur"], None)
            if v is None:
                del c["dur"]
            else:
                c["dur"] = max(-_MAX_NOTE_BEAT, min(_MAX_NOTE_BEAT, v))
        out.append(c)
    return out


def _kick_beats(drum_notes: Any) -> list[float]:
    """The beats the kick drum plays on (General MIDI keys 35 and 36): what the bass and pad duck under."""
    return [n["start"] for n in _clean_notes(drum_notes) if n.get("pitch", 0) in (35, 36)]


def _drop_cut_samples(sections: Any, bpm: float, sr: int) -> list[int]:
    """The sample each drop section starts on (the pad is cut there), skipping a drop at the very start."""
    out: list[int] = []
    for sec in sections if isinstance(sections, (list, tuple)) else ():
        if isinstance(sec, dict) and sec.get("role") == "drop":
            beat = _num(sec.get("start_beat", 0.0), 0.0)
            if 0.0 < beat <= _MAX_NOTE_BEAT:
                out.append(int(round(beat * 60.0 * sr / bpm)))
    return out


def _safe_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name or "hypnomix_remix")).strip("_")
    return slug or "hypnomix_remix"


def _db_to_lin(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def _lin_to_db(lin: float) -> float:
    return float(20.0 * math.log10(max(1e-12, abs(lin))))


def _eval_curve_samples(
    curve: list[dict[str, Any]] | None,
    n_samples: int,
    sr: int,
    bpm: float,
    default: float,
) -> np.ndarray:
    """Evaluate a beat-indexed automation curve onto a per-sample float64 array."""
    if not curve:
        return np.full(n_samples, float(default), dtype=np.float64)
    pts = sorted(
        [(float(pt.get("beat", 0.0)), float(pt.get("value", default))) for pt in curve if isinstance(pt, dict)],
        key=lambda x: x[0],
    )
    if not pts:
        return np.full(n_samples, float(default), dtype=np.float64)
    beats_x = np.array([p[0] for p in pts], dtype=np.float64)
    vals_y = np.array([p[1] for p in pts], dtype=np.float64)
    t_beats = np.arange(n_samples, dtype=np.float64) * (bpm / (60.0 * sr))
    return np.interp(t_beats, beats_x, vals_y)


def _smooth_onepole(x: np.ndarray, coeff: float) -> np.ndarray:
    """Fast 1-pole low-pass smoother via scipy.signal.lfilter."""
    a = float(np.clip(coeff, 1e-5, 0.99999))
    b = np.array([1.0 - a], dtype=np.float64)
    den = np.array([1.0, -a], dtype=np.float64)
    zi = np.array([x[0] * a], dtype=np.float64) if x.size > 0 else None
    if zi is None:
        return x.copy()
    y, _ = signal.lfilter(b, den, x, zi=zi)
    return y


def _sidechain_gain_curve(
    n_samples: int,
    sr: int,
    bpm: float,
    automation: dict[str, Any],
    kick_beats: list[float] | None = None,
    depth_scale: float = 1.0,
) -> np.ndarray:
    """Build a click-free linear sidechain gain envelope in (0, 1]."""
    duck_db = _eval_curve_samples(automation.get("sidechain_duck_db"), n_samples, sr, bpm, 0.0)
    duck_db = np.clip(duck_db * float(depth_scale), -18.0, 0.0)

    # Supplement with tight kick-triggered ducking if kick_beats provided (especially for sub_bass)
    if kick_beats:
        kick_env = np.zeros(n_samples, dtype=np.float64)
        beat_to_samp = 60.0 * sr / bpm
        att_n = max(1, int(0.004 * sr))
        rel_n = max(1, int(0.115 * sr))
        shape = np.concatenate([
            np.linspace(0.0, 1.0, att_n, endpoint=False),
            np.exp(-np.linspace(0.0, 4.5, rel_n)),
        ])
        for kb in kick_beats:
            i0 = int(round(float(kb) * beat_to_samp))
            if 0 <= i0 < n_samples:
                end = min(n_samples, i0 + shape.size)
                seg = shape[: end - i0]
                kick_env[i0:end] = np.maximum(kick_env[i0:end], seg)
        kick_duck_db = -8.5 * float(depth_scale) * kick_env
        duck_db = np.minimum(duck_db, kick_duck_db)

    gain = np.power(10.0, duck_db / 20.0)
    # 4 ms smoothing removes any sharp step clicks
    alpha = math.exp(-1.0 / max(1.0, 0.004 * sr))
    return _smooth_onepole(gain, alpha)


def _sos_filter_stereo(stereo: np.ndarray, sos: np.ndarray) -> np.ndarray:
    """Apply an SOS IIR filter independently to L and R channels."""
    out = np.empty_like(stereo, dtype=np.float64)
    out[:, 0] = signal.sosfilt(sos, stereo[:, 0])
    out[:, 1] = signal.sosfilt(sos, stereo[:, 1])
    return out


def _time_varying_lpf_stereo(
    stereo: np.ndarray,
    cutoff_hz: np.ndarray,
    sr: int,
    block_size: int = 256,
) -> np.ndarray:
    """Click-free block-wise 2-pole Butterworth LPF with continuous filter state."""
    n = stereo.shape[0]
    out = np.empty((n, 2), dtype=np.float64)
    nyq = 0.5 * sr
    zi = np.zeros((1, 2, 2), dtype=np.float64)        # (section, state, channel): L and R in one call

    starts = range(0, n, block_size)
    fcs = []
    for start in starts:
        fc = float(np.mean(cutoff_hz[start:min(n, start + block_size)]))
        fcs.append(max(40.0, min(fc, nyq * 0.92)))
    # every block's filter designed in one go (signal.butter per block was most of the time)
    all_sos = _butter2_lowpass_sos(np.asarray(fcs, dtype=np.float64) / nyq)
    for i, start in enumerate(starts):
        end = min(n, start + block_size)
        out[start:end], zi = signal.sosfilt(all_sos[i:i + 1], stereo[start:end], axis=0, zi=zi)
    return out


def _butter2_lowpass_sos(wn: np.ndarray) -> np.ndarray:
    """`signal.butter(2, w, btype="lowpass", output="sos")[0]` for every w in `wn` (0 < w < 1) at once, by scipy's own
    steps (pre-warp, analog poles, bilinear transform, one section). A coefficient can differ from scipy's in the last
    bit (vectorised tan; scipy multiplies the poles through np.convolve); tests/test_render_speed_exact.py bounds the
    filtered output against the per-block scipy design."""
    wn = np.asarray(wn, dtype=np.float64)
    warped = 4.0 * np.tan(np.pi * wn / 2.0)                              # iirfilter's pre-warp (fs = 2)
    p = -np.exp(1j * np.pi * np.arange(-1, 2, 2) / 4.0)                  # buttap(2)
    p = warped[:, None] * p[None, :]                                     # lp2lp_zpk
    pz = (4.0 + p) / (4.0 - p)                                           # bilinear_zpk (fs2 = 4)
    k = (warped ** 2) * np.real(1.0 / np.prod(4.0 - p, axis=1))
    up = np.where(pz[:, 0].imag > 0, pz[:, 0], pz[:, 1])
    down = np.where(pz[:, 0].imag > 0, pz[:, 1], pz[:, 0])
    p1 = (up + np.conj(down)) / 2.0                                      # _cplxreal
    sos = np.empty((wn.size, 6), dtype=np.float64)
    sos[:, 0] = k
    sos[:, 1] = 2.0 * k
    sos[:, 2] = k
    sos[:, 3] = 1.0
    sos[:, 4] = (-2.0 * p1.real)
    sos[:, 5] = (p1 * np.conj(p1)).real
    return sos


def _shimmer_plate_reverb(
    stereo: np.ndarray,
    sr: int,
    wet_curve: np.ndarray,
    drop_cut_samples: list[int] | None = None,
) -> np.ndarray:
    """Lush modulated 4-tap Hadamard FDN shimmer/plate reverb with Drop Beat 1 hard-cut."""
    if not np.all(np.isfinite(stereo)):
        stereo = np.nan_to_num(stereo, nan=0.0, posinf=0.0, neginf=0.0)
    if not np.all(np.isfinite(wet_curve)):
        wet_curve = np.nan_to_num(wet_curve, nan=0.0, posinf=0.0, neginf=0.0)
    n = stereo.shape[0]
    if n == 0:
        return stereo.copy()

    # Prime-ish delay lengths in samples (~29, 37, 43, 53 ms) for dense, metallic-free plate tail
    base_delays = [
        max(64, int(round(0.0293 * sr))),
        max(64, int(round(0.0371 * sr))),
        max(64, int(round(0.0439 * sr))),
        max(64, int(round(0.0537 * sr))),
    ]
    block = 256
    mod_scale = float(sr) / 48000.0
    buf_len = max(base_delays) + block + max(32, int(math.ceil(8.0 * mod_scale)) + 16)
    lines = np.zeros((4, buf_len), dtype=np.float64)
    write_pos = 0

    # Pre-damp input + 20 Hz 1st-order DC blocker so reverb tail is silky warm and never builds DC
    nyq = 0.5 * sr
    sos_pre = signal.butter(2, min(4200.0 / nyq, 0.9), btype="lowpass", output="sos")
    pre_in = _sos_filter_stereo(stereo, sos_pre)
    dc_r = math.exp(-2.0 * math.pi * 20.0 / float(sr))
    dc_g = 0.5 * (1.0 + dc_r)
    dc_b = np.array([dc_g, -dc_g], dtype=np.float64)
    dc_a = np.array([1.0, -dc_r], dtype=np.float64)
    pre_in[:, 0] = signal.lfilter(dc_b, dc_a, pre_in[:, 0])
    pre_in[:, 1] = signal.lfilter(dc_b, dc_a, pre_in[:, 1])

    # Sort drop cut points
    cuts = sorted(int(c) for c in (drop_cut_samples or []) if 0 < int(c) < n)
    cut_idx = 0

    wet_out = np.zeros((n, 2), dtype=np.float64)
    # 4x4 normalized Hadamard feedback matrix (energy-preserving orthogonal mixing)
    H = 0.5 * np.array([
        [1.0,  1.0,  1.0,  1.0],
        [1.0, -1.0,  1.0, -1.0],
        [1.0,  1.0, -1.0, -1.0],
        [1.0, -1.0, -1.0,  1.0],
    ], dtype=np.float64)

    # 1-pole damping + DC-blocker state per delay line (SR-scaled pole radius matches 48 kHz centroid)
    lp_state = np.zeros(4, dtype=np.float64)
    dc_zi = np.zeros((4, 1), dtype=np.float64)
    damp_a = 0.42 ** (48000.0 / float(sr))
    b_damp = np.array([1.0 - damp_a], dtype=np.float64)
    a_damp = np.array([1.0, -damp_a], dtype=np.float64)
    fb_gain = 0.78

    # the two modulated taps' delays for the whole signal, once (each sample's value is the one a block would make)
    t_all = np.arange(n, dtype=np.int64).astype(np.float64) / float(sr)
    delay1_all = np.maximum(32.0, float(base_delays[1]) + 4.0 * mod_scale * np.sin(2.0 * math.pi * 0.43 * t_all))
    delay3_all = np.maximum(32.0, float(base_delays[3]) + 5.0 * mod_scale * np.cos(2.0 * math.pi * 0.31 * t_all))
    del t_all
    full_block = np.arange(block, dtype=np.int64)
    delay_rows = np.empty((4, block), dtype=np.float64)
    delay_rows[0] = float(base_delays[0])
    delay_rows[2] = float(base_delays[2])
    line_rows = np.arange(4)[:, None]

    for start in range(0, n, block):
        end = min(n, start + block)
        blen = end - start

        # Hard-cut reverb tail right at Drop Beat 1!
        while cut_idx < len(cuts) and cuts[cut_idx] < end:
            lines.fill(0.0)
            lp_state.fill(0.0)
            dc_zi.fill(0.0)
            cut_idx += 1

        # Read 4 delayed blocks with continuous fractional linear interpolation on modulated taps 1 & 3
        idx_i = full_block[:blen]
        idx_f = idx_i.astype(np.float64)
        delay_rows[1, :blen] = delay1_all[start:end]
        delay_rows[3, :blen] = delay3_all[start:end]

        # (the four lines at once: the same arithmetic for every sample as line by line)
        fpos = (write_pos + idx_f - delay_rows[:, :blen]) % buf_len
        f_floor = np.floor(fpos)
        i0 = f_floor.astype(np.int64) % buf_len
        i1 = (i0 + 1) % buf_len
        frac = fpos - f_floor
        read_vecs = (1.0 - frac) * lines[line_rows, i0] + frac * lines[line_rows, i1]

        # Apply Hadamard feedback mixing + warm SR-scaled damping + feedback DC blocker
        mixed = H @ read_vecs
        # (the four lines in one call each: lfilter runs every row on its own, the same numbers as row by row)
        d_all, _ = signal.lfilter(b_damp, a_damp, mixed, axis=-1, zi=(lp_state * damp_a)[:, None])
        if blen > 0:
            lp_state[:] = d_all[:, -1]
        damped, dc_zi = signal.lfilter(dc_b, dc_a, d_all, axis=-1, zi=dc_zi)

        in_l = pre_in[start:end, 0]
        in_r = pre_in[start:end, 1]
        in_mid = 0.5 * (in_l + in_r)
        in_side = 0.5 * (in_l - in_r)

        wpos = (write_pos + idx_i) % buf_len
        lines[0, wpos] = in_l * 0.5 + fb_gain * damped[0]
        lines[1, wpos] = in_r * 0.5 + fb_gain * damped[1]
        lines[2, wpos] = in_mid * 0.5 + fb_gain * damped[2]
        lines[3, wpos] = in_side * 0.5 + fb_gain * damped[3]

        wet_out[start:end, 0] = 0.5 * (read_vecs[0] + read_vecs[2])
        wet_out[start:end, 1] = 0.5 * (read_vecs[1] - read_vecs[3])

        write_pos = (write_pos + blen) % buf_len

    # Subtle shimmer sheen (octave-up harmonic whisper blended at 8% into wet)
    shimmer = np.tanh(wet_out * 1.4) * 0.08
    wet_total = wet_out + shimmer

    # Apply smooth drop-cut fade (2 ms) right at cut points so zero clicks occur
    fade_n = max(1, int(0.002 * sr))
    for c in cuts:
        f0 = max(0, c - fade_n)
        if c > f0:
            ramp = np.linspace(1.0, 0.0, c - f0, dtype=np.float64)[:, None]
            wet_total[f0:c] *= ramp

    w = np.clip(wet_curve, 0.0, 0.85)[:, None]
    return stereo * (1.0 - 0.35 * w) + wet_total * w


def _resample_poly_stereo(x: np.ndarray, up: int, down: int) -> np.ndarray:
    """`signal.resample_poly(x, up, down, axis=0)`, the two channels of a long stereo buffer side by side (scipy filters
    each column on its own and lets go of the GIL, so the numbers are the same)."""
    if x.ndim != 2 or x.shape[1] != 2 or x.shape[0] < 48000:
        return signal.resample_poly(x, up, down, axis=0)
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="resample") as ex:
        cols = list(ex.map(lambda c: signal.resample_poly(x[:, c], up, down), (0, 1)))
    return np.stack(cols, axis=1)


def _soft_ceiling_limiter(
    stereo: np.ndarray,
    ceiling_dbfs: float = PEAK_CEILING_DBFS,
    sr: int = DEFAULT_SR,
) -> np.ndarray:
    """4x true-peak-safe soft ceiling limiter guaranteeing 4x dBTP <= ceiling_dbfs."""
    if stereo.size == 0:
        return stereo.copy()
    buf = np.asarray(stereo, dtype=np.float64)
    if not np.all(np.isfinite(buf)):
        buf = np.nan_to_num(buf, nan=0.0, posinf=0.0, neginf=0.0)
    n = buf.shape[0]
    ceil_lin = _db_to_lin(ceiling_dbfs)
    use_os = int(sr) < 176400

    # Measure 4x oversampled true peak before early-exit check so inter-sample peaks are caught
    up = _resample_poly_stereo(buf, 4, 1) if use_os else buf
    tp_peak = max(float(np.max(np.abs(buf))), float(np.max(np.abs(up))))
    if tp_peak <= ceil_lin:
        return buf.copy()

    # Per-sample 4x true-peak envelope + lookahead hold + smooth release (SR-aware)
    from scipy.ndimage import minimum_filter1d

    if use_os:
        up_abs = np.max(np.abs(up), axis=1)
        pk4 = up_abs[: (len(up_abs) // 4) * 4].reshape(-1, 4).max(axis=1)
        if len(pk4) < n:
            pk4 = np.pad(pk4, (0, n - len(pk4)), mode="edge")
        else:
            pk4 = pk4[:n]
        abs_sig = np.maximum(np.max(np.abs(buf), axis=1), pk4)
    else:
        abs_sig = np.max(np.abs(buf), axis=1)

    target_lin = _db_to_lin(ceiling_dbfs - 0.15)
    req_db = 20.0 * np.log10(np.minimum(1.0, target_lin / np.maximum(abs_sig, 1e-12)))
    lookahead = max(1, int(round(0.004 * float(sr))))
    hold_db = minimum_filter1d(req_db, size=lookahead + 1, origin=-(lookahead // 2) if lookahead > 1 else 0, mode="nearest")

    # Smooth 60 ms release in dB domain + trailing lookahead average -> zero cycle-rate clipping/aliasing
    rel_step = 20.0 * math.log10(math.e) / max(1.0, 0.060 * float(sr))
    idx = np.arange(n, dtype=np.float64)
    g_db = np.minimum(0.0, rel_step * idx + np.minimum.accumulate(hold_db - rel_step * idx))
    csum = np.cumsum(np.concatenate([[0.0], g_db]))
    idx_i = np.arange(n, dtype=np.int64)
    lo = np.maximum(0, idx_i - lookahead)
    g_db = (csum[idx_i + 1] - csum[lo]) / (idx_i + 1 - lo)
    out = buf * np.power(10.0, g_db / 20.0)[:, None]

    # 4x oversampled soft-knee tanh safety stage (suppresses harmonic aliasing)
    up_out = _resample_poly_stereo(out, 4, 1) if use_os else out
    if max(float(np.max(np.abs(out))), float(np.max(np.abs(up_out)))) > ceil_lin:
        up_soft = ceil_lin * np.tanh(up_out / ceil_lin)
        out = _resample_poly_stereo(up_soft, 1, 4)[:n] if use_os else up_soft

    # Final 4x true-peak trim guarantees strict <= ceiling_dbfs even on extreme ISP square edges
    up_chk = _resample_poly_stereo(out, 4, 1) if use_os else out
    tp_final = max(float(np.max(np.abs(out))), float(np.max(np.abs(up_chk))))
    if tp_final > ceil_lin:
        out *= (ceil_lin * 0.997) / tp_final
    return out


# ---------------------------------------------------------------------------
# Studio-Grade Stem Synthesizers (48 kHz Stereo)
# ---------------------------------------------------------------------------

def _synth_dubstep_drums(
    notes: list[dict[str, Any]],
    n_samples: int,
    sr: int,
    bpm: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Punchy sub-kick (145->42 Hz), layered 195 Hz snare + plate tail, crisp HPF hats."""
    notes = _clean_notes(notes)
    out = np.zeros((n_samples, 2), dtype=np.float64)
    beat_to_samp = 60.0 * sr / bpm
    nyq = 0.5 * sr

    # Pre-build reusable filter SOS coefficients
    sos_click = signal.butter(2, [min(1600.0 / nyq, 0.9), min(4800.0 / nyq, 0.95)], btype="bandpass", output="sos")
    sos_snare_noise = signal.butter(3, [min(1100.0 / nyq, 0.9), min(7800.0 / nyq, 0.95)], btype="bandpass", output="sos")
    sos_snare_tail = signal.butter(2, [min(600.0 / nyq, 0.9), min(4200.0 / nyq, 0.95)], btype="bandpass", output="sos")
    sos_hat = signal.butter(4, min(6800.0 / nyq, 0.95), btype="highpass", output="sos")

    # Pre-synthesize canonical one-shots for speed (scaled by velocity per hit)
    # 1. Sub-Kick: 145 -> 42 Hz exponential pitch sweep + soft transient click
    kick_len = int(0.32 * sr)
    tk = np.arange(kick_len, dtype=np.float64) / sr
    # Integral of (42 + 103 * exp(-t / 0.032))
    tau_k = 0.032
    phase_k = 2.0 * np.pi * (42.0 * tk + 103.0 * tau_k * (1.0 - np.exp(-tk / tau_k)))
    att_k = np.minimum(1.0, tk / 0.002)
    env_k = att_k * np.exp(-tk / 0.105)
    body_k = np.sin(phase_k) * env_k
    click_raw = rng.standard_normal(kick_len) * np.exp(-tk / 0.004)
    click_k = signal.sosfilt(sos_click, click_raw)
    click_k /= max(1e-6, float(np.max(np.abs(click_k))))
    kick_mono = np.tanh(1.35 * (body_k + 0.22 * click_k))
    kick_mono /= max(1e-6, float(np.max(np.abs(kick_mono))))

    # 2. Layered Dubstep Snare: 195 Hz punch body + bandpass crack + stereo damped plate tail
    snare_len = int(0.42 * sr)
    ts = np.arange(snare_len, dtype=np.float64) / sr
    phase_s = 2.0 * np.pi * (185.0 * ts + 30.0 * 0.025 * (1.0 - np.exp(-ts / 0.025)))
    body_s = np.sin(phase_s) * np.minimum(1.0, ts / 0.0015) * np.exp(-ts / 0.068)
    crack_l = signal.sosfilt(sos_snare_noise, rng.standard_normal(snare_len)) * np.exp(-ts / 0.075)
    crack_r = signal.sosfilt(sos_snare_noise, rng.standard_normal(snare_len)) * np.exp(-ts / 0.075)
    tail_l = signal.sosfilt(sos_snare_tail, rng.standard_normal(snare_len)) * np.exp(-ts / 0.16) * (1.0 - np.exp(-ts / 0.015))
    tail_r = signal.sosfilt(sos_snare_tail, rng.standard_normal(snare_len)) * np.exp(-ts / 0.16) * (1.0 - np.exp(-ts / 0.015))
    snare_l = np.tanh(1.25 * (0.72 * body_s + 0.55 * crack_l + 0.28 * tail_l))
    snare_r = np.tanh(1.25 * (0.72 * body_s + 0.55 * crack_r + 0.28 * tail_r))
    snare_peak = max(1e-6, float(max(np.max(np.abs(snare_l)), np.max(np.abs(snare_r)))))
    snare_stereo = np.stack([snare_l / snare_peak, snare_r / snare_peak], axis=1)

    # 3. Ghost Rim / Woody Perc
    rim_len = int(0.06 * sr)
    tr = np.arange(rim_len, dtype=np.float64) / sr
    rim_mono = (0.7 * np.sin(2.0 * np.pi * 820.0 * tr) + 0.3 * np.sin(2.0 * np.pi * 2350.0 * tr)) * np.exp(-tr / 0.012)
    rim_mono /= max(1e-6, float(np.max(np.abs(rim_mono))))

    # 4. Crisp High-Passed Hat & Open Hat / Ride
    def _make_hat(dur_s: float, decay_s: float) -> np.ndarray:
        hl = int(dur_s * sr)
        th = np.arange(hl, dtype=np.float64) / sr
        nl = signal.sosfilt(sos_hat, rng.standard_normal(hl))
        nr = signal.sosfilt(sos_hat, rng.standard_normal(hl))
        # Subtle metallic shimmer
        metal = 0.15 * np.sin(2.0 * np.pi * 7820.0 * th) * np.sin(2.0 * np.pi * 11430.0 * th)
        env_h = np.minimum(1.0, th / 0.001) * np.exp(-th / decay_s)
        hl_s = (nl + metal) * env_h
        hr_s = (nr + metal) * env_h
        pk = max(1e-6, float(max(np.max(np.abs(hl_s)), np.max(np.abs(hr_s)))))
        return np.stack([hl_s / pk, hr_s / pk], axis=1)

    hat_closed = _make_hat(0.08, 0.022)
    hat_open = _make_hat(0.32, 0.11)
    crash_cym = _make_hat(1.10, 0.42)

    for n in notes:
        p = int(n.get("pitch", 36))
        start_s = int(round(float(n.get("start", 0.0)) * beat_to_samp))
        if start_s < 0 or start_s >= n_samples:
            continue
        vel = max(1, min(127, int(n.get("vel", 100)))) / 127.0

        if p in (35, 36):  # Kick
            end_s = min(n_samples, start_s + kick_len)
            seg = kick_mono[: end_s - start_s] * (0.95 * vel)
            out[start_s:end_s, 0] += seg
            out[start_s:end_s, 1] += seg
        elif p in (38, 39, 40):  # Snare / Clap
            end_s = min(n_samples, start_s + snare_len)
            out[start_s:end_s] += snare_stereo[: end_s - start_s] * (0.90 * vel)
        elif p == 37:  # Ghost rim / perc
            end_s = min(n_samples, start_s + rim_len)
            seg = rim_mono[: end_s - start_s] * (0.45 * vel)
            out[start_s:end_s, 0] += seg * 0.82
            out[start_s:end_s, 1] += seg * 1.15
        elif p in (49, 57):  # Crash
            end_s = min(n_samples, start_s + crash_cym.shape[0])
            out[start_s:end_s] += crash_cym[: end_s - start_s] * (0.52 * vel)
        elif p in (46, 51, 53):  # Open hat / Ride
            end_s = min(n_samples, start_s + hat_open.shape[0])
            out[start_s:end_s] += hat_open[: end_s - start_s] * (0.44 * vel)
        else:  # Closed hat / shaker (42, 44, 54, etc.)
            end_s = min(n_samples, start_s + hat_closed.shape[0])
            pan = 0.45 if (p % 2 == 0) else 0.58
            g_l = math.cos(pan * math.pi * 0.5)
            g_r = math.sin(pan * math.pi * 0.5)
            seg = hat_closed[: end_s - start_s] * (0.38 * vel)
            out[start_s:end_s, 0] += seg[:, 0] * g_l * 1.4
            out[start_s:end_s, 1] += seg[:, 1] * g_r * 1.4

    return out


def _synth_mono_sub_bass(
    notes: list[dict[str, Any]],
    n_samples: int,
    sr: int,
    bpm: float,
    automation: dict[str, Any],
    kick_beats: list[float],
) -> np.ndarray:
    """Pure click-free mono sine + 8% 2nd harmonic warmth, smooth pitch glide, 110 Hz LPF, sidechain."""
    notes = _clean_notes(notes)
    if not notes or n_samples <= 0:
        return np.zeros((n_samples, 2), dtype=np.float64)

    beat_to_samp = 60.0 * sr / bpm
    sorted_notes = sorted(notes, key=lambda x: float(x.get("start", 0.0)))

    # Build target frequency & amplitude envelope arrays across the entire song
    freq_target = np.zeros(n_samples, dtype=np.float64)
    amp_env = np.zeros(n_samples, dtype=np.float64)
    first_hz = _midi_to_hz(sorted_notes[0].get("pitch", 33))
    freq_target.fill(first_hz)

    att_n = max(1, int(0.008 * sr))
    rel_n = max(1, int(0.015 * sr))

    for n in sorted_notes:
        st = int(round(float(n.get("start", 0.0)) * beat_to_samp))
        dur = max(att_n + rel_n + 1, int(round(float(n.get("dur", 1.0)) * beat_to_samp)))
        if st >= n_samples:
            continue
        en = min(n_samples, st + dur)
        seg_len = en - st
        if seg_len <= 0:
            continue
        hz = _midi_to_hz(int(n.get("pitch", 33)))
        vel = max(1, min(127, int(n.get("vel", 110)))) / 127.0

        # Hold target frequency through note (and slightly past into release)
        freq_target[st:en] = hz

        env = np.full(seg_len, vel, dtype=np.float64)
        a_n = min(att_n, seg_len // 2)
        r_n = min(rel_n, seg_len - a_n)
        if a_n > 0:
            env[:a_n] *= np.linspace(0.0, 1.0, a_n)
        if r_n > 0:
            env[-r_n:] *= np.linspace(1.0, 0.0, r_n)
        amp_env[st:en] = np.maximum(amp_env[st:en], env)

    # Smooth 45 ms pitch glide via 1-pole filter on frequency trajectory
    glide_alpha = math.exp(-1.0 / max(1.0, 0.045 * sr))
    freq_smooth = _smooth_onepole(freq_target, glide_alpha)

    # Continuous phase accumulator -> zero clicks on pitch glide!
    # Add warm 2nd/3rd harmonic saturation so sub translates clearly on both subwoofers & laptop speakers
    phase = np.cumsum(2.0 * np.pi * freq_smooth / sr)
    mono = (0.76 * np.sin(phase) + 0.22 * np.sin(2.0 * phase) + 0.08 * np.sin(3.0 * phase)) * amp_env
    mono = np.tanh(mono * 1.25) / np.tanh(1.25)

    # 4th-order Butterworth LPF at 165 Hz keeps sub focused while letting warm harmonics punch through
    sos_lpf = signal.butter(4, min(165.0 / (0.5 * sr), 0.95), btype="lowpass", output="sos")
    mono = signal.sosfilt(sos_lpf, mono)

    # Cleanly sidechained to kick
    sc = _sidechain_gain_curve(n_samples, sr, bpm, automation, kick_beats=kick_beats, depth_scale=0.85)
    mono *= sc

    return np.stack([mono, mono], axis=1)


def _synth_wobble_bass(
    notes: list[dict[str, Any]],
    n_samples: int,
    sr: int,
    bpm: float,
    automation: dict[str, Any],
) -> np.ndarray:
    """5-voice detuned stereo Reese (-12,-5,0,+5,+12 cents), 110 Hz HPF, sweeping LPF, tanh warmth."""
    notes = _clean_notes(notes)
    out = np.zeros((n_samples, 2), dtype=np.float64)
    if not notes or n_samples <= 0:
        return out

    beat_to_samp = 60.0 * sr / bpm
    detune_cents = (-12.0, -5.0, 0.0, 5.0, 12.0)
    detune_ratios = [2.0 ** (c / 1200.0) for c in detune_cents]
    pans = (-0.82, -0.38, 0.0, 0.38, 0.82)
    pan_gains = [(math.cos((p + 1.0) * math.pi * 0.25), math.sin((p + 1.0) * math.pi * 0.25)) for p in pans]

    att_n = max(1, int(0.018 * sr))
    rel_n = max(1, int(0.055 * sr))

    for n in notes:
        st = int(round(float(n.get("start", 0.0)) * beat_to_samp))
        dur = max(att_n + rel_n + 1, int(round(float(n.get("dur", 1.0)) * beat_to_samp)))
        if st >= n_samples:
            continue
        en = min(n_samples, st + dur)
        seg_len = en - st
        if seg_len <= 0:
            continue
        f0 = _midi_to_hz(int(n.get("pitch", 52)))
        vel = max(1, min(127, int(n.get("vel", 100)))) / 127.0

        t = np.arange(seg_len, dtype=np.float64) / sr
        env = np.full(seg_len, vel, dtype=np.float64)
        a_n = min(att_n, seg_len // 2)
        r_n = min(rel_n, seg_len - a_n)
        if a_n > 0:
            env[:a_n] *= 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, a_n)))
        if r_n > 0:
            env[-r_n:] *= 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, r_n)))

        # Warm band-limited sawtooth harmonics (up to 8 harmonics, weighted 1/k^1.15 -> rich, never harsh)
        seg_l = np.zeros(seg_len, dtype=np.float64)
        seg_r = np.zeros(seg_len, dtype=np.float64)
        n_harm = max(3, min(8, int(2400.0 / max(40.0, f0))))
        for v_idx, ratio in enumerate(detune_ratios):
            fv = f0 * ratio
            ph0 = (v_idx * 1.37) % (2.0 * math.pi)  # decorrelated voice phase
            base_ph = 2.0 * np.pi * fv * t + ph0
            voice = np.zeros(seg_len, dtype=np.float64)
            for k in range(1, n_harm + 1):
                voice += np.sin(k * base_ph) / (k ** 1.15)
            gl, gr = pan_gains[v_idx]
            seg_l += voice * gl
            seg_r += voice * gr

        scale = 0.24
        out[st:en, 0] += seg_l * env * scale
        out[st:en, 1] += seg_r * env * scale

    # Strict 110 Hz 4th-order Butterworth HPF
    sos_hpf = signal.butter(4, min(110.0 / (0.5 * sr), 0.95), btype="highpass", output="sos")
    out = _sos_filter_stereo(out, sos_hpf)

    # Warm sweeping LPF (220 - 1600 Hz driven by filter_cutoff_hz + subtle LFO)
    filt_raw = _eval_curve_samples(automation.get("filter_cutoff_hz"), n_samples, sr, bpm, 1200.0)
    # Map broad automation (180..18000 Hz) smoothly onto warm Reese cutoff range (220..1600 Hz)
    log_norm = np.clip((np.log10(np.maximum(filt_raw, 100.0)) - math.log10(180.0)) / (math.log10(16000.0) - math.log10(180.0)), 0.0, 1.0)
    base_cut = 220.0 + log_norm * (1350.0 - 220.0)

    lfo_hz = _eval_curve_samples(automation.get("wobble_lfo_rate"), n_samples, sr, bpm, bpm / 60.0)
    lfo_phase = np.cumsum(2.0 * np.pi * np.clip(lfo_hz, 0.25, 16.0) / sr)
    lfo_mod = 250.0 * (0.5 + 0.5 * np.sin(lfo_phase))
    cutoff_hz = np.clip(base_cut + lfo_mod, 220.0, 1600.0)

    out = _time_varying_lpf_stereo(out, cutoff_hz, sr, block_size=256)

    # Warm tanh saturation
    out = np.tanh(1.65 * out) / math.tanh(1.65)

    # Sidechain ducking
    sc = _sidechain_gain_curve(n_samples, sr, bpm, automation, depth_scale=0.95)
    out *= sc[:, None]
    return out


def _synth_atmospheric_pad(
    notes: list[dict[str, Any]],
    n_samples: int,
    sr: int,
    bpm: float,
    automation: dict[str, Any],
    drop_cut_samples: list[int],
) -> np.ndarray:
    """7-voice lush detuned stereo pad, 180 ms att / 550 ms rel, 180-1800 Hz, chorus, shimmer FDN."""
    notes = _clean_notes(notes)
    out = np.zeros((n_samples, 2), dtype=np.float64)
    if not notes or n_samples <= 0:
        return out

    beat_to_samp = 60.0 * sr / bpm
    detune_cents = (-18.0, -11.0, -5.0, 0.0, 5.0, 11.0, 18.0)
    detune_ratios = [2.0 ** (c / 1200.0) for c in detune_cents]
    pans = (-0.90, -0.60, -0.28, 0.0, 0.28, 0.60, 0.90)
    pan_gains = [(math.cos((p + 1.0) * math.pi * 0.25), math.sin((p + 1.0) * math.pi * 0.25)) for p in pans]

    att_n = max(1, int(0.180 * sr))  # 180 ms slow attack
    rel_n = max(1, int(0.550 * sr))  # 550 ms lush release

    workers = min(len(detune_ratios), os.cpu_count() or 1)
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="pad-voice") if workers > 1 else None
    try:
        for n in notes:
            st = int(round(float(n.get("start", 0.0)) * beat_to_samp))
            dur = max(1, int(round(float(n.get("dur", 2.0)) * beat_to_samp)))
            if st >= n_samples:
                continue
            # Allow release tail to extend smoothly beyond note-off (up to end of song)
            total_len = dur + rel_n
            en = min(n_samples, st + total_len)
            seg_len = en - st
            if seg_len <= 0:
                continue

            f0 = _midi_to_hz(int(n.get("pitch", 60)))
            vel = max(1, min(127, int(n.get("vel", 74)))) / 127.0

            t = np.arange(seg_len, dtype=np.float64) / sr
            env = np.ones(seg_len, dtype=np.float64) * vel
            a_n = min(att_n, seg_len)
            if a_n > 0:
                env[:a_n] *= 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, a_n)))
            rel_start = min(dur, seg_len)
            r_len = seg_len - rel_start
            if r_len > 0:
                env[rel_start:] *= 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, r_len)))
            elif seg_len > 16:
                # Tiny anti-click tail if truncated at song end
                tail = min(int(0.02 * sr), seg_len)
                env[-tail:] *= np.linspace(1.0, 0.0, tail)

            # Lush warm additive timbre (fundamental + soft 2nd/3rd/4th harmonics, zero harsh fizz)
            seg_l = np.zeros(seg_len, dtype=np.float64)
            seg_r = np.zeros(seg_len, dtype=np.float64)

            def _voice(v_idx: int, f0: float = f0, st: int = st, t: np.ndarray = t) -> np.ndarray:
                fv = f0 * detune_ratios[v_idx]
                ph0 = (v_idx * 2.13 + (st % 17) * 0.31) % (2.0 * math.pi)
                base_ph = 2.0 * np.pi * fv * t + ph0
                return (
                    1.00 * np.sin(base_ph)
                    + 0.42 * np.sin(2.0 * base_ph)
                    + 0.18 * np.sin(3.0 * base_ph)
                    + 0.08 * np.sin(4.0 * base_ph)
                )

            # the seven voices are worked out side by side (numpy lets go of the GIL) and summed in voice order, so the
            # sums are the ones a plain loop makes
            voice_ids = range(len(detune_ratios))
            voices = pool.map(_voice, voice_ids) if pool is not None else map(_voice, voice_ids)
            for v_idx, voice in enumerate(voices):
                gl, gr = pan_gains[v_idx]
                seg_l += voice * gl
                seg_r += voice * gr

            scale = 0.065
            out[st:en, 0] += seg_l * env * scale
            out[st:en, 1] += seg_r * env * scale
    finally:
        if pool is not None:
            pool.shutdown(wait=True)

    # Strict 180 Hz HPF + warm 1800 Hz LPF
    nyq = 0.5 * sr
    sos_hpf = signal.butter(4, min(180.0 / nyq, 0.95), btype="highpass", output="sos")
    sos_lpf = signal.butter(4, min(1800.0 / nyq, 0.95), btype="lowpass", output="sos")
    out = _sos_filter_stereo(out, sos_hpf)
    out = _sos_filter_stereo(out, sos_lpf)

    # Stereo chorus / width enhancement (short L/R modulated delay ~11 ms, fractional linear interpolation)
    delay_base = 0.011 * float(sr)
    t_all = np.arange(n_samples, dtype=np.float64) / float(sr)
    mod_l = delay_base + (0.0022 * float(sr)) * np.sin(2.0 * np.pi * 0.35 * t_all)
    mod_r = delay_base + (0.0022 * float(sr)) * np.cos(2.0 * np.pi * 0.29 * t_all)
    idx_f = np.arange(n_samples, dtype=np.float64)
    pos_l = np.clip(idx_f - mod_l, 0.0, float(n_samples - 1))
    pos_r = np.clip(idx_f - mod_r, 0.0, float(n_samples - 1))
    i0_l = np.floor(pos_l).astype(np.int64)
    i1_l = np.minimum(i0_l + 1, n_samples - 1)
    fr_l = pos_l - i0_l
    chorus_l = (1.0 - fr_l) * out[i0_l, 0] + fr_l * out[i1_l, 0]
    i0_r = np.floor(pos_r).astype(np.int64)
    i1_r = np.minimum(i0_r + 1, n_samples - 1)
    fr_r = pos_r - i0_r
    chorus_r = (1.0 - fr_r) * out[i0_r, 1] + fr_r * out[i1_r, 1]
    out[:, 0] = 0.72 * out[:, 0] + 0.28 * chorus_r
    out[:, 1] = 0.72 * out[:, 1] + 0.28 * chorus_l

    # Lush algorithmic shimmer/plate reverb tail with buildup washout hard-cut at Drop Beat 1
    wash = _eval_curve_samples(automation.get("reverb_wash_send"), n_samples, sr, bpm, 0.30)
    out = _shimmer_plate_reverb(out, sr, wet_curve=np.clip(wash + 0.18, 0.0, 0.82), drop_cut_samples=drop_cut_samples)

    # Sidechain ducking during drops
    sc = _sidechain_gain_curve(n_samples, sr, bpm, automation, depth_scale=0.80)
    out *= sc[:, None]

    # Clean 15 ms half-cosine fade-out so truncated reverb tail ends cleanly at 0.0
    fade_out_n = min(n_samples, max(2, int(round(0.015 * sr))))
    if fade_out_n > 1:
        ramp = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_out_n, dtype=np.float64)))
        out[-fade_out_n:] *= ramp[:, None]
    return out


def _synth_risers_fx(
    notes: list[dict[str, Any]],
    sections: list[dict[str, Any]],
    n_samples: int,
    sr: int,
    bpm: float,
    automation: dict[str, Any],
    rng: np.random.Generator,
) -> np.ndarray:
    """Smooth bandpass-swept white-noise uplifter + soft pitched swell + Drop Beat 1 sub-drop impact."""
    notes = _clean_notes(notes)
    sections = [sec for sec in sections if isinstance(sec, dict)] if isinstance(sections, (list, tuple)) else []
    automation = automation if isinstance(automation, dict) else {}
    out = np.zeros((n_samples, 2), dtype=np.float64)
    if n_samples <= 0:
        return out

    beat_to_samp = 60.0 * sr / bpm
    nyq = 0.5 * sr
    riser_gain = _eval_curve_samples(automation.get("riser_gain"), n_samples, sr, bpm, 0.0)

    # 1. Bandpass-swept white-noise uplifter across buildups (driven by riser_gain)
    has_riser_env = float(np.max(riser_gain)) > 0.02
    if has_riser_env:
        noise_l = rng.standard_normal(n_samples)
        noise_r = rng.standard_normal(n_samples)
        swept = np.zeros((n_samples, 2), dtype=np.float64)
        block = 512
        zi_l = np.zeros((2, 2), dtype=np.float64)
        zi_r = np.zeros((2, 2), dtype=np.float64)
        for start in range(0, n_samples, block):
            end = min(n_samples, start + block)
            g = float(np.mean(riser_gain[start:end]))
            if g < 0.005:
                zi_l.fill(0.0)
                zi_r.fill(0.0)
                continue
            # Sweep center frequency smoothly 280 Hz -> 5200 Hz
            fc = 280.0 * ((5200.0 / 280.0) ** min(1.0, max(0.0, g)))
            f_lo = max(120.0, fc * 0.65)
            f_hi = min(nyq * 0.92, fc * 1.45)
            sos = signal.butter(2, [f_lo / nyq, f_hi / nyq], btype="bandpass", output="sos")
            bl, zi_l = signal.sosfilt(sos, noise_l[start:end], zi=zi_l)
            br, zi_r = signal.sosfilt(sos, noise_r[start:end], zi=zi_r)
            swept[start:end, 0] = bl * (g ** 1.35) * 0.55
            swept[start:end, 1] = br * (g ** 1.35) * 0.55
        out += swept

    # 2. Soft pitched swell & sub-drop impacts from MIDI notes in Risers & FX
    drop_starts_added: set[int] = set()
    for n in notes:
        st = int(round(float(n.get("start", 0.0)) * beat_to_samp))
        dur = max(1, int(round(float(n.get("dur", 1.0)) * beat_to_samp)))
        if st < 0 or st >= n_samples:
            continue
        en = min(n_samples, st + dur)
        seg_len = en - st
        pitch = int(n.get("pitch", 60))
        vel = max(1, min(127, int(n.get("vel", 100)))) / 127.0
        t = np.arange(seg_len, dtype=np.float64) / sr

        if pitch < 52:
            # Sub-drop impact on Drop Beat 1: 95 -> 34 Hz exponential sweep + soft air burst
            drop_starts_added.add(st)
            tau = 0.28
            ph = 2.0 * np.pi * (34.0 * t + 61.0 * tau * (1.0 - np.exp(-t / tau)))
            env = np.minimum(1.0, t / 0.004) * np.exp(-t / 0.55) * vel
            sub_imp = np.sin(ph) * env * 0.85
            air_sos = signal.butter(2, [min(900.0 / nyq, 0.9), min(5500.0 / nyq, 0.95)], btype="bandpass", output="sos")
            air_l = signal.sosfilt(air_sos, rng.standard_normal(seg_len)) * np.exp(-t / 0.22) * 0.18 * vel
            air_r = signal.sosfilt(air_sos, rng.standard_normal(seg_len)) * np.exp(-t / 0.22) * 0.18 * vel
            out[st:en, 0] += sub_imp + air_l
            out[st:en, 1] += sub_imp + air_r
        else:
            # Soft pitched tonal swell (rising +12 st for long riser note, or gentle bell shimmer)
            f0 = _midi_to_hz(pitch)
            is_long = float(n.get("dur", 0.5)) >= 1.5
            if is_long:
                f_traj = f0 * (2.0 ** (t / max(0.25, seg_len / sr)))
                ph = np.cumsum(2.0 * np.pi * f_traj / sr)
                env = (np.linspace(0.0, 1.0, seg_len) ** 1.6) * vel * 0.35
                # Smooth fade-out on final 10 ms to avoid click at Drop Beat 1
                fn = min(int(0.01 * sr), seg_len)
                if fn > 0:
                    env[-fn:] *= np.linspace(1.0, 0.0, fn)
            else:
                ph = 2.0 * np.pi * f0 * t
                env = np.minimum(1.0, t / 0.025) * np.exp(-t / 0.18) * vel * 0.22
            sig = (0.75 * np.sin(ph) + 0.25 * np.sin(2.0 * ph)) * env
            out[st:en, 0] += sig * 0.92
            out[st:en, 1] += sig * 1.08

    # Ensure every drop section has a clean impact even if notes were omitted
    for sec in sections:
        if sec.get("role") == "drop":
            st = int(round(min(_MAX_NOTE_BEAT, max(-1.0, _num(sec.get("start_beat", 0.0), -1.0))) * beat_to_samp))
            if 0 <= st < n_samples and not any(abs(st - ds) < sr // 4 for ds in drop_starts_added):
                imp_len = min(n_samples - st, int(1.4 * sr))
                t = np.arange(imp_len, dtype=np.float64) / sr
                tau = 0.28
                ph = 2.0 * np.pi * (34.0 * t + 61.0 * tau * (1.0 - np.exp(-t / tau)))
                sub_imp = np.sin(ph) * np.minimum(1.0, t / 0.004) * np.exp(-t / 0.55) * 0.75
                out[st : st + imp_len, 0] += sub_imp
                out[st : st + imp_len, 1] += sub_imp

    # Fallback gentle ambient air swell if Risers & FX track had zero events (e.g. minimal short clip)
    if float(np.max(np.abs(out))) < 1e-6:
        t = np.arange(n_samples, dtype=np.float64) / sr
        env = np.sin(np.pi * np.linspace(0.0, 1.0, n_samples)) ** 2
        air_sos = signal.butter(2, [min(600.0 / nyq, 0.9), min(3200.0 / nyq, 0.95)], btype="bandpass", output="sos")
        out[:, 0] = signal.sosfilt(air_sos, rng.standard_normal(n_samples)) * env * 0.12
        out[:, 1] = signal.sosfilt(air_sos, rng.standard_normal(n_samples)) * env * 0.12

    return out


# ---------------------------------------------------------------------------
# Loudness Measurement, Host Loader & STFT Cross-Adaptive Spectral Unmasking
# ---------------------------------------------------------------------------

# pyloudnorm wraps its maths in warnings.catch_warnings(), which edits the one warning-filter list the whole program
# shares; two threads inside it at once can leave RuntimeWarnings switched off for good (tests/test_render_speed_exact.py
# LoudnessFromManyThreads). The parts are levelled side by side, so their loudness is measured one at a time.
_PYLN_LOCK = threading.Lock()


def measure_lufs(audio: np.ndarray, sr: int = DEFAULT_SR) -> float:
    """Measure integrated LUFS using `pyloudnorm.Meter(sr)` with safe short/quiet fallback."""
    arr = np.asarray(audio, dtype=np.float64)
    if arr.size == 0:
        return -70.0
    if arr.ndim == 1:
        arr = np.stack([arr, arr], axis=1)
    peak = float(np.max(np.abs(arr)))
    if peak < 1e-7:
        return -70.0

    # pyloudnorm requires at least ~0.4 s (block_size=0.400)
    min_len = int(0.45 * sr)
    if arr.shape[0] < min_len:
        pad = np.zeros((min_len - arr.shape[0], arr.shape[1]), dtype=np.float64)
        arr_eval = np.vstack([arr, pad])
    else:
        arr_eval = arr

    meter = pyln.Meter(sr)
    try:
        with _PYLN_LOCK:                 # one thread at a time: pyloudnorm switches warnings off and on for everyone
            lufs = float(meter.integrated_loudness(arr_eval))
    except Exception:
        lufs = float("-inf")

    if not math.isfinite(lufs) or lufs < -70.0:
        # Fallback to RMS-derived loudness estimate for ultra-sparse stems
        rms = float(np.sqrt(np.mean(arr ** 2)))
        lufs = max(-70.0, _lin_to_db(rms) - 0.7)
    return lufs


def _host_source_path(raw: Any) -> Path | None:
    if not raw:
        return None
    try:
        p = Path(str(raw)).expanduser()
        return p if p.is_file() else None
    except (OSError, RuntimeError, ValueError):   # "~nobody/...", a name too long for the disk, a broken link loop
        return None


# Ardour's Panner1in2out with its default -3 dB law: scale = 2 - 4 * 10^(-3/20), side gain = p * (scale * p + 1 - scale)
# for that side's share p (0..1). Full share plays at 1.0, an even split at about 0.708 (-3 dB).
_MONO_PAN_SCALE = 2.0 - 4.0 * 10.0 ** (-3.0 / 20.0)


def _mono_pan_gain(share: float) -> float:
    p = min(1.0, max(0.0, float(share)))
    return p * (_MONO_PAN_SCALE * p + 1.0 - _MONO_PAN_SCALE)


def _normalize_host_sources(
    host_audio_paths: list[Any] | None,
    host_audio_path: str | None,
) -> list[dict[str, Any]]:
    """The song's audio as a list of sources. An entry is a plain path (read whole, at unity, from the remix's start) or
    a clip as the session plays it: {path, start_s, offset_s, length_s, gain_db, pan, muted, vocal}. start_s is where the
    clip sits from the remix's start, offset_s how far into the file it begins (a front trim), length_s how much of the
    file it plays, gain_db its track fader plus its clip gain, pan -1 (left) .. 1 (right). An imported stereo file the
    engine keeps as one mono file per channel comes as "paths": [left, right]. A muted clip, or one at -120 dB or
    under, is left out. A clip that starts before the remix loses the part before it."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    items: list[Any] = []
    if isinstance(host_audio_paths, list):
        items.extend(host_audio_paths)
    if host_audio_path:
        items.append(host_audio_path)

    for item in items:
        pair: list[Path] = []
        offset_sec, length_sec, gain_db, pan, vocal = 0.0, None, 0.0, 0.0, False
        session = isinstance(item, dict)         # a clip of the session as it plays (a plain path is read as is)
        if isinstance(item, dict):
            if item.get("muted"):
                continue
            raw_p = item.get("path") or item.get("filePath") or item.get("sourcePath") or item.get("source")
            if isinstance(item.get("paths"), (list, tuple)):
                pair = [q for q in (_host_source_path(x) for x in list(item["paths"])[:2]) if q is not None]
                if len(pair) == 2:
                    raw_p = raw_p or pair[0]
                else:
                    raw_p = raw_p or (pair[0] if pair else None)
                    pair = []
            start_sec = _num(item.get("start_s", item.get("start_sec")) or 0.0, 0.0)
            offset_sec = max(0.0, _num(item.get("offset_s", item.get("offset_sec")) or 0.0, 0.0))
            ln = _num(item.get("length_s", item.get("length_sec")), None)
            length_sec = ln if ln is not None and ln > 0 else None
            gain_db = _num(item.get("gain_db"), 0.0)
            pan = max(-1.0, min(1.0, _num(item.get("pan"), 0.0)))
            vocal = bool(item.get("vocal"))
            if gain_db <= -120.0:                     # a fader all the way down: nothing of it is heard
                continue
        elif isinstance(item, (str, Path)):
            raw_p = str(item)
            start_sec = 0.0
        else:
            continue
        p = _host_source_path(raw_p)
        if p is None:
            continue
        if start_sec < 0.0:                           # it started before the remix: only what is left of it plays
            offset_sec -= start_sec
            if length_sec is not None:
                length_sec += start_sec
                if length_sec <= 0.0:
                    continue
            start_sec = 0.0
        try:
            names = "+".join(str(q.resolve()) for q in (pair or [p]))
        except (OSError, RuntimeError, ValueError):
            continue
        key = f"{names}|{start_sec:.3f}|{offset_sec:.3f}|{length_sec}|{gain_db:.2f}|{pan:.3f}"
        if key in seen:
            continue
        seen.add(key)
        src: dict[str, Any] = {"path": p, "start_sec": start_sec, "offset_sec": offset_sec, "length_sec": length_sec,
                               "gain_db": gain_db, "pan": pan, "vocal": vocal, "session": session}
        if pair:
            src["paths"] = pair
        out.append(src)
    return out


def _load_and_sum_host_audio(
    host_audio_paths: list[Any] | None,
    host_audio_path: str | None,
    sr: int,
    target_len: int,
    with_lufs: bool = True,
) -> tuple[np.ndarray | None, float]:
    """Load & sum host song audio to stereo `(target_len, 2)` and measure its integrated LUFS. Each source is placed at
    its start, read from its offset for its length, and given its gain and pan (see _normalize_host_sources); a plain
    path is read whole at unity from the remix's start, as before. A caller that throws the loudness away passes
    with_lufs=False: the K-weighted copies it takes cost ~0.45 s and ~0.27 GB of peak memory on a 4-minute 48 kHz
    stereo song, and DEFAULT_HOST_LUFS comes back instead."""
    sources = _normalize_host_sources(host_audio_paths, host_audio_path)
    if not sources:
        return None, DEFAULT_HOST_LUFS

    # Only the span that can matter is read: from where the remix starts, up to HOST_MAX_SEC (the song's loudness is
    # measured over that much). Read as float32 and summed in float64. Before, every source was read whole in float64
    # and the sum buffer was regrown (copied) per source: several long songs could take gigabytes on an 8 GB Mac.
    base_len = max(target_len, sr)
    limit = max(base_len, int(HOST_MAX_SEC * sr))
    raw_sum = np.zeros((base_len, 2), dtype=np.float64)
    max_written = 0
    loaded_any = False

    for src in sources[:12]:
        i0 = int(round(src["start_sec"] * sr))
        if i0 >= base_len:                            # it starts after the remix ends: nothing of it is heard, and
            continue                                  # a far-off start would only grow the buffer until memory runs out
        offset_sec = float(src.get("offset_sec") or 0.0)
        length_sec = src.get("length_sec")
        want_sec = (limit - i0) / sr                  # what fits from its start to the read limit
        if length_sec is not None:
            want_sec = min(want_sec, float(length_sec))
        try:
            files = src.get("paths") or [src["path"]]
            chans: list[np.ndarray] = []
            file_sr = 0
            for f in files:
                with sf.SoundFile(str(f)) as fh:
                    rate, frames = int(fh.samplerate), int(fh.frames)
                    if rate <= 0 or frames <= 0 or (file_sr and rate != file_sr):   # both halves of a pair match
                        break
                    file_sr = rate
                    skip = int(round(offset_sec * file_sr))
                    want = int(math.ceil(want_sec * file_sr)) + (16 if length_sec is None else 0)
                    if skip >= frames or want <= 0:
                        break
                    fh.seek(skip)
                    chans.append(fh.read(min(frames - skip, want), dtype="float32", always_2d=True))
            if not chans or len(chans) != len(files):
                continue
            if len(chans) == 2:                       # one mono file per channel: left and right
                m = min(chans[0].shape[0], chans[1].shape[0])
                data = np.stack([chans[0][:m, 0], chans[1][:m, 0]], axis=1)
            else:
                data = chans[0]
        except Exception:
            continue
        if data.size == 0:
            continue
        mono = data.shape[1] == 1
        if mono:
            stereo = np.repeat(data, 2, axis=1)
        else:
            stereo = data[:, :2]
        if not np.isfinite(stereo).all():             # a damaged file: NaN/Inf would poison the whole sum
            stereo = np.nan_to_num(stereo, nan=0.0, posinf=0.0, neginf=0.0)
        if int(file_sr) != int(sr):
            g = math.gcd(int(sr), int(file_sr))
            up = int(sr) // g
            down = int(file_sr) // g
            stereo = signal.resample_poly(stereo, up, down, axis=0)
        if length_sec is not None:                    # resampling can add a frame or two past the clip's end
            stereo = stereo[: int(round(float(length_sec) * sr))]
        gain = 10.0 ** (float(src.get("gain_db") or 0.0) / 20.0)
        pan = float(src.get("pan") or 0.0)
        if mono and src.get("session"):
            # HypnoDAW pans a mono track with Ardour's equal-power mono panner (-3 dB pan law): centred, each side
            # plays at -3 dB, not at full level, so a mono vocal is not judged 3 dB louder than it sounds.
            lr = np.array([gain * _mono_pan_gain((1.0 - pan) / 2.0), gain * _mono_pan_gain((1.0 + pan) / 2.0)],
                          dtype=stereo.dtype)
            stereo = stereo * lr
        elif gain != 1.0 or pan != 0.0:               # a plain path stays exactly as read (no multiply)
            lr = np.array([gain * min(1.0, 1.0 - pan), gain * min(1.0, 1.0 + pan)], dtype=stereo.dtype)
            stereo = stereo * lr                      # balance: panning right turns the left side down

        n = min(stereo.shape[0], limit - i0)
        if n <= 0:
            continue
        end = i0 + n
        if end > raw_sum.shape[0]:
            grown = np.zeros((end, 2), dtype=np.float64)
            grown[: raw_sum.shape[0]] = raw_sum
            raw_sum = grown
        raw_sum[i0:end] += stereo[:n]
        max_written = max(max_written, end)
        loaded_any = True

    if not loaded_any or max_written <= 0:
        return None, DEFAULT_HOST_LUFS

    host_full = raw_sum[:max_written]
    host_lufs = measure_lufs(host_full, sr=sr) if with_lufs else DEFAULT_HOST_LUFS
    if not math.isfinite(host_lufs) or host_lufs <= -65.0:
        host_lufs = DEFAULT_HOST_LUFS

    # Fit host audio to exact target_len for STFT alignment
    if host_full.shape[0] >= target_len:
        host_aligned = host_full[:target_len]
    else:
        pad = np.zeros((target_len - host_full.shape[0], 2), dtype=np.float64)
        host_aligned = np.vstack([host_full, pad])
    return host_aligned, host_lufs


def unmask_stem_stft(
    stem_stereo: np.ndarray,
    host_stereo: np.ndarray | None,
    sr: int = DEFAULT_SR,
    max_cut_db: float = 6.0,
    f_lo: float = 300.0,
    f_hi: float = 4500.0,
) -> np.ndarray:
    """STFT cross-adaptive spectral unmasking: dynamically attenuates 300 Hz - 4.5 kHz
    by up to `-max_cut_db` (-6 dB) whenever the host song's midrange/vocals are active.
    """
    if host_stereo is None or stem_stereo.size == 0:
        return stem_stereo.copy()

    n = stem_stereo.shape[0]
    if host_stereo.shape[0] != n:
        if host_stereo.shape[0] > n:
            host = host_stereo[:n]
        else:
            host = np.vstack([host_stereo, np.zeros((n - host_stereo.shape[0], 2), dtype=np.float64)])
    else:
        host = host_stereo

    host_mono = 0.5 * (host[:, 0] + host[:, 1])
    if float(np.max(np.abs(host_mono))) < 1e-6:
        return stem_stereo.copy()

    nperseg = 2048
    noverlap = 1536
    freqs, _, Z_host = signal.stft(host_mono, fs=sr, window="hann", nperseg=nperseg, noverlap=noverlap)
    host_mag = np.abs(Z_host)

    # Smooth band mask covering 300 Hz - 4500 Hz (with gentle 50 Hz / 500 Hz cosine tapers)
    band_weight = np.zeros_like(freqs, dtype=np.float64)
    in_core = (freqs >= f_lo) & (freqs <= f_hi)
    band_weight[in_core] = 1.0
    lo_taper = (freqs >= max(100.0, f_lo - 80.0)) & (freqs < f_lo)
    if np.any(lo_taper):
        band_weight[lo_taper] = 0.5 * (1.0 - np.cos(np.pi * (freqs[lo_taper] - (f_lo - 80.0)) / 80.0))
    hi_taper = (freqs > f_hi) & (freqs <= f_hi + 600.0)
    if np.any(hi_taper):
        band_weight[hi_taper] = 0.5 * (1.0 + np.cos(np.pi * (freqs[hi_taper] - f_hi) / 600.0))

    # Measure host midrange presence per time-frequency bin (and per-frame midrange envelope)
    mid_bins = host_mag[in_core, :]
    if mid_bins.size == 0 or float(np.max(mid_bins)) < 1e-7:
        return stem_stereo.copy()

    # Reference threshold: sensitive enough to catch real vocals & midrange tones
    frame_mid_rms = np.sqrt(np.mean(mid_bins ** 2, axis=0))
    ref_level = max(1e-5, float(np.percentile(frame_mid_rms[frame_mid_rms > 1e-7], 75)) if np.any(frame_mid_rms > 1e-7) else 1e-5)

    # Combine per-frame midrange activity (broad vocal pocket) + per-bin spectral mask
    frame_act = np.clip(frame_mid_rms / (ref_level * 0.65), 0.0, 1.0)
    bin_ref = max(1e-6, float(np.percentile(mid_bins[mid_bins > 1e-7], 85)) if np.any(mid_bins > 1e-7) else 1e-6)
    bin_act = np.clip(host_mag / (bin_ref * 0.50), 0.0, 1.0)
    activity = np.clip(0.65 * frame_act[None, :] + 0.35 * bin_act, 0.0, 1.0)

    # Temporal smoothing across STFT frames (attack/release) to eliminate musical noise
    if activity.shape[1] > 2:
        kernel = np.array([0.2, 0.6, 0.2], dtype=np.float64)
        activity = np.apply_along_axis(lambda row: np.convolve(row, kernel, mode="same"), 1, activity)

    cut_db = -float(max_cut_db) * band_weight[:, None] * activity
    gain_tf = np.power(10.0, cut_db / 20.0)

    out = np.empty_like(stem_stereo, dtype=np.float64)
    for ch in range(2):
        _, _, Z_stem = signal.stft(stem_stereo[:, ch], fs=sr, window="hann", nperseg=nperseg, noverlap=noverlap)
        _, y_rec = signal.istft(Z_stem * gain_tf, fs=sr, window="hann", nperseg=nperseg, noverlap=noverlap)
        if y_rec.size >= n:
            out[:, ch] = y_rec[:n]
        else:
            out[: y_rec.size, ch] = y_rec
            out[y_rec.size :, ch] = 0.0
    return out


def enforce_bass_mono_ms(
    stereo: np.ndarray,
    sr: int = DEFAULT_SR,
    crossover_hz: float = BASS_MONO_CROSSOVER_HZ,
) -> np.ndarray:
    """Zero-phase Mid/Side Bass-Mono crossover: removes Side (L-R) energy below `crossover_hz`
    while leaving Mid (L+R) untouched across the entire spectrum and preserving >crossover_hz width.
    """
    buf = np.asarray(stereo, dtype=np.float64)
    if buf.size == 0 or buf.ndim != 2 or buf.shape[1] != 2:
        return buf.copy()
    n = buf.shape[0]
    nyq = 0.5 * float(sr)
    fc = float(np.clip(crossover_hz, 20.0, nyq * 0.45))

    mid = 0.5 * (buf[:, 0] + buf[:, 1])
    side = 0.5 * (buf[:, 0] - buf[:, 1])

    # sosfiltfilt needs at least padlen + 1 samples (for 2nd-order SOS, padlen = 9)
    if n < 32 or float(np.max(np.abs(side))) < 1e-12:
        return buf.copy()

    sos_hp = signal.butter(2, fc / nyq, btype="highpass", output="sos")
    side_hp = signal.sosfiltfilt(sos_hp, side)

    out = np.empty_like(buf, dtype=np.float64)
    out[:, 0] = mid + side_hp
    out[:, 1] = mid - side_hp
    return out


def align_sub_phase_to_host(
    stem_stereo: np.ndarray,
    host_stereo: np.ndarray | None,
    sr: int = DEFAULT_SR,
    low_hz: float = BASS_MONO_CROSSOVER_HZ,
    max_shift_ms: float = PHASE_ALIGN_MAX_SHIFT_MS,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Align a low-end stem (`sub_bass`) to the host song's `<low_hz` low end via
    cross-correlation polarity (+1/-1) and sub-6 ms integer-sample lag optimization so
    added sub energy sums constructively with the host bass/kick rather than cancelling.
    """
    meta: dict[str, Any] = {
        "applied": False,
        "polarity": 1,
        "shift_samples": 0,
        "shift_ms": 0.0,
        "corr_before": 0.0,
        "corr_after": 0.0,
    }
    buf = np.asarray(stem_stereo, dtype=np.float64)
    if host_stereo is None or buf.size == 0 or buf.ndim != 2 or buf.shape[1] != 2:
        return buf.copy(), meta

    n = buf.shape[0]
    if n < 64:
        return buf.copy(), meta

    host = np.asarray(host_stereo, dtype=np.float64)
    if host.shape[0] > n:
        host = host[:n]
    elif host.shape[0] < n:
        host = np.vstack([host, np.zeros((n - host.shape[0], 2), dtype=np.float64)])

    stem_mono = 0.5 * (buf[:, 0] + buf[:, 1])
    host_mono = 0.5 * (host[:, 0] + host[:, 1])

    nyq = 0.5 * float(sr)
    lo = max(20.0, 28.0) / nyq
    hi = min(float(low_hz), nyq * 0.45) / nyq
    if lo >= hi:
        return buf.copy(), meta

    sos_bp = signal.butter(2, [lo, hi], btype="bandpass", output="sos")
    stem_low = signal.sosfiltfilt(sos_bp, stem_mono)
    host_low = signal.sosfiltfilt(sos_bp, host_mono)

    stem_norm = float(np.linalg.norm(stem_low))
    host_norm = float(np.linalg.norm(host_low))
    if stem_norm < 1e-5 or host_norm < 1e-5:
        return buf.copy(), meta

    denom = stem_norm * host_norm
    corr_zero = float(np.dot(stem_low, host_low) / denom)
    meta["corr_before"] = round(corr_zero, 4)
    meta["corr_after"] = round(corr_zero, 4)

    max_lag = min(int(round(max_shift_ms * sr / 1000.0)), n // 4)
    if max_lag < 1:
        return buf.copy(), meta

    # Compute normalized cross-correlation over [-max_lag, +max_lag] via FFT
    # Convention: positive lag `k` shifts stem forward (delays stem by k samples: out[k:] = buf[:n-k])
    # Cap FFT window to first 12 seconds (~576k samples) for speed while still capturing multiple bars
    win_n = min(n, int(sr * 12))
    s_w = stem_low[:win_n]
    h_w = host_low[:win_n]
    w_denom = float(np.linalg.norm(s_w) * np.linalg.norm(h_w))
    if w_denom < 1e-8:
        return buf.copy(), meta

    fft_n = 1 << (win_n + 2 * max_lag).bit_length()
    H_f = np.fft.rfft(h_w, n=fft_n)
    S_f = np.fft.rfft(s_w, n=fft_n)
    xcorr = np.fft.irfft(H_f * np.conj(S_f), n=fft_n) / w_denom

    # Gather lags -max_lag .. +max_lag
    lags = np.arange(-max_lag, max_lag + 1, dtype=np.int64)
    vals = np.empty(lags.size, dtype=np.float64)
    for i, lag in enumerate(lags):
        vals[i] = float(xcorr[lag % fft_n])

    idx_pos = int(np.argmax(vals))
    idx_neg = int(np.argmin(vals))
    best_pos_corr = float(vals[idx_pos])
    best_neg_corr = float(-vals[idx_neg])

    if best_neg_corr > best_pos_corr:
        best_pol = -1
        best_lag = int(lags[idx_neg])
        best_corr = best_neg_corr
    else:
        best_pol = 1
        best_lag = int(lags[idx_pos])
        best_corr = best_pos_corr

    # Only apply when improvement over (polarity=+1, lag=0) is meaningful (> 0.03)
    if best_corr <= corr_zero + 0.03:
        return buf.copy(), meta

    aligned = np.zeros_like(buf, dtype=np.float64)
    if best_lag > 0:
        aligned[best_lag:] = buf[: n - best_lag] * best_pol
    elif best_lag < 0:
        shift = -best_lag
        aligned[: n - shift] = buf[shift:] * best_pol
    else:
        aligned[:] = buf * best_pol

    meta.update({
        "applied": True,
        "polarity": int(best_pol),
        "shift_samples": int(best_lag),
        "shift_ms": round(float(best_lag * 1000.0 / sr), 3),
        "corr_after": round(float(best_corr), 4),
    })
    return aligned, meta


def _active_rms_db(audio: np.ndarray, sr: int = DEFAULT_SR, frame_ms: float = 50.0, floor_db: float = -55.0) -> float:
    """Measure active non-silent RMS (dBFS) over 50 ms frames above -55 dBFS."""
    y = np.asarray(audio, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    if y.size == 0:
        return -120.0
    frame_n = max(64, int(round(frame_ms * 0.001 * max(8000, int(sr)))))
    n_frames = y.shape[0] // frame_n
    if n_frames >= 1:
        blocks = y[: n_frames * frame_n].reshape(n_frames, frame_n, y.shape[1])
        frame_ms_arr = np.mean(blocks * blocks, axis=(1, 2))
        thresh_sq = (10.0 ** (floor_db / 20.0)) ** 2
        active_sq = frame_ms_arr[frame_ms_arr > thresh_sq]
        if active_sq.size >= 3:
            return float(10.0 * math.log10(max(1e-24, float(np.mean(active_sq)))))
    return float(10.0 * math.log10(max(1e-24, float(np.mean(y * y)))))


def _band_rms_db_active(audio: np.ndarray, sr: int, f_lo: float = 30.0, f_hi: float = 140.0) -> float:
    """Measure unweighted active-frame RMS (dBFS) within [f_lo, f_hi] Hz."""
    y = np.asarray(audio, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    if y.shape[0] < 32:
        return -120.0
    nyq = 0.5 * float(sr)
    lo = max(f_lo / nyq, 1e-4)
    hi = min(0.95, f_hi / nyq)
    if hi <= lo:
        return _active_rms_db(y, sr=sr)
    sos = signal.butter(4, [lo, hi], btype="bandpass", output="sos")
    band = signal.sosfilt(sos, y, axis=0)
    return _active_rms_db(band, sr=sr)


def blend_pct_to_gain(remix_blend_pct: float = 100.0) -> float:
    """Map user Remix Layer Blend (0..150%) smoothly to linear gain (0%=mute, 100%=0 dB, 150%=+3.5 dB)."""
    pct = max(0.0, min(150.0, float(remix_blend_pct)))
    if pct <= 0.0:
        return 0.0
    if pct <= 100.0:
        return max(_db_to_lin(-60.0), (pct / 100.0) ** 1.5)
    db = 3.5 * ((pct - 100.0) / 50.0)
    return _db_to_lin(db)


COMBINED_PEAK_CEILING_DBFS = -1.0
PEAK_GUARD_FLOOR_DB = -6.0


def peak_guard_scale(
    host_audio: np.ndarray,
    summed: np.ndarray,
    start_scale: float = 1.0,
    blend_gain: float = 1.0,
) -> tuple[float, bool, str]:
    """Largest stem scale <= start_scale keeping host + summed*scale*blend under -1 dBFS.

    The scale never drops below -6 dB (stems alone cannot fix a host that is already too loud; the
    host is never touched). Returns (scale, ceiling_unmet, message)."""
    ceil_comb = _db_to_lin(COMBINED_PEAK_CEILING_DBFS)
    floor_scale = _db_to_lin(PEAK_GUARD_FLOOR_DB)
    if blend_gain <= 1e-6 or summed.size == 0:
        return start_scale, False, ""

    def _comb_pk(sc: float) -> float:
        return float(np.max(np.abs(host_audio + summed * (sc * blend_gain))))

    if _comb_pk(start_scale) <= ceil_comb:
        return start_scale, False, ""
    lo_s, hi_s = 0.0, start_scale
    for _ in range(16):
        mid_s = 0.5 * (lo_s + hi_s)
        if _comb_pk(mid_s) <= ceil_comb:
            lo_s = mid_s
        else:
            hi_s = mid_s
    if lo_s >= floor_scale:
        return lo_s, False, ""
    scale = min(start_scale, floor_scale)
    if _comb_pk(scale) > ceil_comb:
        return scale, True, (
            "The -1 dBFS ceiling could not be met by lowering the remix stems alone "
            "(limited to -6 dB); the original song is already too loud. "
            "The original audio was left untouched."
        )
    return scale, False, ""


# Levelling a part runs its 4x oversampled limiter: at its peak about 24 times the part's own samples (stereo, float64;
# measured with tracemalloc on a 30 s part: 541 MB for 23 MB). Parts are levelled side by side only while that much for
# each of them fits in this budget; a long remix is levelled one part at a time, as before, so an 8 GB computer does
# not start swapping (a 30 s render: 4 at once, about 2.2 GB; 4 minutes: one at a time).
BLEND_MEMORY_BUDGET = 2_500_000_000


def _blend_threads(n_samples: int) -> int:
    """How many parts of n_samples frames are levelled side by side (1 to RENDER_THREADS)."""
    per_part = max(1, int(n_samples)) * 2 * 8 * 24
    return max(1, min(RENDER_THREADS, BLEND_MEMORY_BUDGET // per_part))


def _run_jobs(jobs: dict[str, Any], order: tuple[str, ...] | list[str], threads: int | None = None) -> dict[str, Any]:
    """Run independent jobs (name -> no-argument callable) side by side in RENDER_THREADS threads (or `threads`),
    longest listed first, and return name -> result. An error is raised as one by one would raise it: the first job's
    in `order`."""
    out: dict[str, Any] = {}
    threads = RENDER_THREADS if threads is None else max(1, min(int(threads), RENDER_THREADS))
    if threads <= 1 or len(jobs) <= 1:
        for name in order:
            out[name] = jobs[name]()
        return out
    with ThreadPoolExecutor(max_workers=min(threads, len(jobs)), thread_name_prefix="remix-part") as ex:
        futures = {name: ex.submit(fn) for name, fn in jobs.items()}
        for name in order:
            out[name] = futures[name].result()
    return out


def auto_blend_stems(
    raw_stems: dict[str, np.ndarray],
    host_audio: np.ndarray | None = None,
    host_lufs: float = DEFAULT_HOST_LUFS,
    sr: int = DEFAULT_SR,
    ceiling_dbfs: float = PEAK_CEILING_DBFS,
    bass_mono_hz: float = BASS_MONO_CROSSOVER_HZ,
    remix_blend_pct: float = 100.0,
    active_roles: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Level every stem strictly relative to host loudness/active RMS, enforce `<120 Hz` M/S bass-mono,
    phase-align `sub_bass` to the host song's low end, apply STFT spectral unmasking
    to `pad` and `wobble_bass`, enforce combined-stems headroom (-3 dB below host active RMS &
    combined peak <= -1.0 dBFS), apply `remix_blend_pct` (0..150%), and apply the -1.5 dBFS soft ceiling limiter.

    Returns `{role: {"audio": ndarray, "lufs": float, "target_lufs": float, "peak_dbfs": float, "bass_mono_hz": float, "phase_alignment": dict}}`.
    """
    host_rms_db = float(host_lufs)
    if host_audio is not None and host_audio.size > 0 and float(np.max(np.abs(host_audio))) > 1e-7:
        measured_host_rms = _active_rms_db(host_audio, sr=sr)
        if math.isfinite(measured_host_rms) and measured_host_rms > -68.0:
            host_rms_db = measured_host_rms

    def blend_one(role: str, stereo: np.ndarray) -> dict[str, Any]:
        offset_db = ROLE_LUFS_OFFSETS_DB.get(role, -12.0)
        target_lufs = float(host_lufs) + float(offset_db)

        buf = np.asarray(stereo, dtype=np.float64).copy()
        if role == "sub_bass":
            # K-weighted LUFS under-reads <100 Hz by 6-10 dB; match sub_bass via unweighted 30-140 Hz band RMS
            cur_sub_db = _band_rms_db_active(buf, sr=sr, f_lo=30.0, f_hi=140.0)
            target_sub_db = host_rms_db - 7.5
            if float(np.max(np.abs(buf))) > 1e-7 and math.isfinite(cur_sub_db) and cur_sub_db > -68.0:
                gain_db = float(np.clip(target_sub_db - cur_sub_db, -48.0, 36.0))
                buf *= _db_to_lin(gain_db)
        else:
            cur_lufs = measure_lufs(buf, sr=sr)
            if float(np.max(np.abs(buf))) > 1e-7 and math.isfinite(cur_lufs) and cur_lufs > -68.0:
                gain_db = float(np.clip(target_lufs - cur_lufs, -48.0, 36.0))
                buf *= _db_to_lin(gain_db)

        # STFT cross-adaptive spectral unmasking on pad & wobble_bass when host audio is present
        # (gentle 3.5 dB ceiling prevents phasey halos while still opening a clean vocal pocket)
        if host_audio is not None and role in ("pad", "wobble_bass"):
            buf = unmask_stem_stft(buf, host_audio, sr=sr, max_cut_db=3.5, f_lo=450.0, f_hi=4200.0)

        # Native <120 Hz M/S Bass-Mono pass on every stem so low end is strictly mono-compatible
        buf = enforce_bass_mono_ms(buf, sr=sr, crossover_hz=bass_mono_hz)

        # Sub-to-Host low-end phase alignment on sub_bass when host audio is present
        phase_meta: dict[str, Any] = {
            "applied": False,
            "polarity": 1,
            "shift_samples": 0,
            "shift_ms": 0.0,
            "corr_before": 0.0,
            "corr_after": 0.0,
        }
        if host_audio is not None and role == "sub_bass":
            buf, phase_meta = align_sub_phase_to_host(
                buf,
                host_audio,
                sr=sr,
                low_hz=bass_mono_hz,
                max_shift_ms=PHASE_ALIGN_MAX_SHIFT_MS,
            )

        # True-peak soft ceiling limiter (-1.5 dBFS)
        buf = _soft_ceiling_limiter(buf, ceiling_dbfs=ceiling_dbfs, sr=sr)

        # Ensure truncated reverb tails (e.g. pad stem after STFT unmask / M-S filter) end cleanly at 0.0
        if role == "pad" and buf.shape[0] > 1:
            fade_out_n = min(buf.shape[0], max(2, int(round(0.015 * sr))))
            ramp = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fade_out_n, dtype=np.float64)))
            buf[-fade_out_n:] *= ramp[:, None]

        final_lufs = measure_lufs(buf, sr=sr)
        # Guarantee stem never exceeds target_lufs + 0.5 dB (and stays strictly below host_lufs)
        if math.isfinite(final_lufs) and final_lufs > target_lufs + 0.35:
            trim = _db_to_lin(target_lufs - final_lufs)
            buf *= trim

        return {
            "audio": buf,
            "target_lufs": round(float(target_lufs), 2),
            "bass_mono_hz": round(float(bass_mono_hz), 1),
            "phase_alignment": phase_meta,
        }

    # every part is levelled on its own, so they are done side by side and gathered back in their order
    longest = max((int(np.shape(st)[0]) for st in raw_stems.values()), default=0)
    blend_threads = _blend_threads(longest)
    blended = _run_jobs({role: (lambda r=role, st=stereo: blend_one(r, st)) for role, stereo in raw_stems.items()},
                        list(raw_stems), threads=blend_threads)
    results: dict[str, dict[str, Any]] = {role: blended[role] for role in raw_stems}

    # Combined-stems headroom guard: summed remix bus <= host_rms_db - 3.0 dB and host+stems peak <= -1.0 dBFS
    summed = None
    for role, item in results.items():
        if active_roles is not None and role not in active_roles:
            continue
        arr = item["audio"]
        summed = arr.copy() if summed is None else (summed + arr)

    group_scale = 1.0
    blend_gain = blend_pct_to_gain(remix_blend_pct)
    ceiling_unmet = False
    ceiling_message = ""
    if summed is not None and summed.size > 0 and float(np.max(np.abs(summed))) > 1e-8:
        summed_rms_db = _active_rms_db(summed, sr=sr)
        max_bus_db = host_rms_db - 3.0
        if math.isfinite(summed_rms_db) and summed_rms_db > max_bus_db:
            group_scale = min(group_scale, _db_to_lin(max_bus_db - summed_rms_db))
        # The user's blend slider is applied before the peak guard, so the
        # combined peak stays under the ceiling at any blend (up to 150%).
        if host_audio is not None and host_audio.shape == summed.shape:
            group_scale, ceiling_unmet, ceiling_message = peak_guard_scale(
                host_audio, summed, group_scale, blend_gain
            )

    total_scale = group_scale * blend_gain

    def finish(item: dict[str, Any]) -> None:
        buf = item["audio"]
        if abs(total_scale - 1.0) > 1e-6:
            buf = buf * total_scale
        if total_scale > 1.0:
            buf = _soft_ceiling_limiter(buf, ceiling_dbfs=ceiling_dbfs, sr=sr)
        item["audio"] = buf
        final_lufs = measure_lufs(buf, sr=sr)
        peak_lin = float(np.max(np.abs(buf))) if buf.size > 0 else 0.0
        peak_dbfs = _lin_to_db(peak_lin) if peak_lin > 0.0 else -120.0
        item["lufs"] = round(float(final_lufs), 2)
        item["peak_dbfs"] = round(float(peak_dbfs), 2)
        item["headroom_scale"] = round(float(group_scale), 4)
        if ceiling_unmet:
            item["ceiling_unmet"] = True
            item["ceiling_message"] = ceiling_message

    _run_jobs({role: (lambda it=item: finish(it)) for role, item in results.items()}, list(results), threads=blend_threads)
    return results


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------

def render_remix_stems(
    remix: dict[str, Any],
    host_audio_paths: list[Any] | None = None,
    host_audio_path: str | None = None,
    out_dir: str | None = None,
    sr: int = DEFAULT_SR,
    remix_blend_pct: float | None = None,
) -> dict[str, Any]:
    """Synthesize 5 studio-grade 48 kHz stereo stems, auto-LUFS-match & STFT-unmask them
    against the host song, and write clean WAV files to `out_dir`.
    """
    bp = remix.get("blueprint") if isinstance(remix.get("blueprint"), dict) else {}
    bpm = _num(remix.get("target_bpm") or bp.get("target_bpm") or bp.get("bpm") or 140.0, 140.0)
    bpm = max(40.0, min(240.0, bpm))
    bars = int(_num(remix.get("bars") or bp.get("bars") or 16, 16))
    bars = max(1, min(256, bars))
    sections = remix.get("sections") or bp.get("sections") or []
    sections = [sec for sec in sections if isinstance(sec, dict)] if isinstance(sections, list) else []
    automation = remix.get("automation") if isinstance(remix.get("automation"), dict) else {}
    tracks = remix.get("tracks") if isinstance(remix.get("tracks"), list) else []

    total_beats = float(bars * 4)
    dur_sec = total_beats * 60.0 / bpm
    n_samples = max(int(round(dur_sec * sr)), int(sr * 1.0))

    # Map tracks by role
    tracks_by_role: dict[str, dict[str, Any]] = {}
    for tr in tracks:
        if isinstance(tr, dict):
            role = str(tr.get("role") or "").strip().lower()
            if role:
                tracks_by_role[role] = tr

    # Extract kick beats & Drop Beat 1 sample indices
    drum_notes = (tracks_by_role.get("drums") or {}).get("notes") or []
    kick_beats = _kick_beats(drum_notes)
    drop_cut_samples = _drop_cut_samples(sections, bpm, sr)

    rng = np.random.default_rng(424242)

    def drums_then_fx() -> tuple[np.ndarray, np.ndarray]:
        # one thread, in this order: the drums draw from the shared random generator first, then the risers
        drums = _synth_dubstep_drums(
            notes=drum_notes,
            n_samples=n_samples,
            sr=sr,
            bpm=bpm,
            rng=rng,
        )
        fx = _synth_risers_fx(
            notes=(tracks_by_role.get("fx") or {}).get("notes") or [],
            sections=sections,
            n_samples=n_samples,
            sr=sr,
            bpm=bpm,
            automation=automation,
            rng=rng,
        )
        return drums, fx

    jobs = {
        "pad": lambda: _synth_atmospheric_pad(
            notes=(tracks_by_role.get("pad") or {}).get("notes") or [],
            n_samples=n_samples,
            sr=sr,
            bpm=bpm,
            automation=automation,
            drop_cut_samples=drop_cut_samples,
        ),
        "wobble_bass": lambda: _synth_wobble_bass(
            notes=(tracks_by_role.get("wobble_bass") or {}).get("notes") or [],
            n_samples=n_samples,
            sr=sr,
            bpm=bpm,
            automation=automation,
        ),
        "drums+fx": drums_then_fx,
        "sub_bass": lambda: _synth_mono_sub_bass(
            notes=(tracks_by_role.get("sub_bass") or {}).get("notes") or [],
            n_samples=n_samples,
            sr=sr,
            bpm=bpm,
            automation=automation,
            kick_beats=kick_beats,
        ),
        "host": lambda: _load_and_sum_host_audio(
            host_audio_paths=host_audio_paths,
            host_audio_path=host_audio_path,
            sr=sr,
            target_len=n_samples,
        ),
    }
    made = _run_jobs(jobs, ("drums+fx", "sub_bass", "wobble_bass", "pad", "host"))
    drums, fx = made["drums+fx"]
    raw_stems: dict[str, np.ndarray] = {
        "drums": drums,
        "sub_bass": made["sub_bass"],
        "wobble_bass": made["wobble_bass"],
        "pad": made["pad"],
        "fx": fx,
    }
    host_audio, host_lufs = made["host"]

    eff_blend = _num(
        remix_blend_pct if remix_blend_pct is not None else remix.get("remix_blend_pct", 100.0),
        100.0,
    )
    eff_blend = max(0.0, min(150.0, float(eff_blend)))
    active_roles = (
        {r for r, tr in tracks_by_role.items() if not tr.get("muted_by_default")}
        if tracks_by_role
        else None
    )

    blended = auto_blend_stems(
        raw_stems=raw_stems,
        host_audio=host_audio,
        host_lufs=host_lufs,
        sr=sr,
        ceiling_dbfs=PEAK_CEILING_DBFS,
        remix_blend_pct=eff_blend,
        active_roles=active_roles,
    )

    # Resolve output directory
    if out_dir:
        stem_dir = Path(str(out_dir)).expanduser()
    else:
        slug = _safe_slug(str(remix.get("substyle") or remix.get("genre") or "dubstep"))
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        stem_dir = Path.home() / "Documents" / "HypnoMix" / "remix_stems" / f"{slug}_{ts}"
    stem_dir.mkdir(parents=True, exist_ok=True)

    role_order = [
        ("drums", "dubstep_drums", "Dubstep Drums"),
        ("sub_bass", "mono_sub_bass", "Mono Sub-Bass"),
        ("wobble_bass", "melodic_wobble_bass", "Melodic Wobble Bass"),
        ("pad", "atmospheric_pad", "Atmospheric Pad"),
        ("fx", "risers_fx", "Risers & FX"),
    ]

    stems_out: list[dict[str, Any]] = []
    for role, default_id, default_name in role_order:
        tr = tracks_by_role.get(role) or {}
        if role == "drums" and tr.get("muted_by_default"):
            continue
        item = blended[role]
        fname = _STEM_FILENAMES[role]
        wav_path = stem_dir / fname
        sf.write(str(wav_path), item["audio"].astype(np.float32), sr, subtype="PCM_24")
        stems_out.append({
            "id": str(tr.get("id") or default_id),
            "name": str(tr.get("name") or default_name),
            "role": role,
            "path": str(wav_path),
            "lufs": item["lufs"],
            "target_lufs": item["target_lufs"],
            "peak_dbfs": item["peak_dbfs"],
            "bass_mono_hz": item.get("bass_mono_hz", BASS_MONO_CROSSOVER_HZ),
            "phase_alignment": item.get("phase_alignment"),
        })

    return {
        "ok": True,
        "stem_dir": str(stem_dir),
        "host_lufs": round(float(host_lufs), 2),
        "sr": int(sr),
        "bpm": round(float(bpm), 2),
        "bars": int(bars),
        "unmasked": host_audio is not None,
        "bass_mono_hz": BASS_MONO_CROSSOVER_HZ,
        "remix_blend_pct": round(eff_blend, 1),
        "sub_phase_alignment": (blended.get("sub_bass") or {}).get("phase_alignment"),
        "stems": stems_out,
    }
