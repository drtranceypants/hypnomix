"""Offline & render DSP twin of HypnoMix Dubstep (hypnomix/ardour/lua/hypnomix_dubstep.lua).

Signal chain (modern dubstep industry order):
  Input -> LR4 Mono Sub Split (70-200 Hz)
    Sub path  : clean mono sub boost + 2nd-harmonic warmth (laptop/phone translation)
    Mid/Hi    : Apply-To band routing -> Pre-Grit (Tube/Wavefold/Clip/Bitcrush)
                -> 24 dB/oct Rhythmic Wobble LPF (1/1..1/16T + Auto Downbeat 1/1 -> Last-Upbeat Max)
                -> Dual Talking Formant ('Oo -> Ah -> Yai -> Ee')
                -> Metallic Comb + 4-stage Allpass Disperser
                -> 3-Band OTT Upward/Downward Squash
                -> M/S Hyper Width -> Half-Time Sidechain Pump -> Stutter Chop
                -> Bandpassed Stereo Dub Throw Delay -> High-Passed Cavern Reverb
  Recombine Sub + Mid/Hi -> Master Dry/Wet -> Studio Soft Ceiling.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy import signal

WOBBLE_DIVISIONS = ("1/1", "1/2", "1/4", "1/4T", "1/8", "1/8T", "1/16", "1/16T")
DIV_CPB = (0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0)
CHOP_DIVISIONS = ("1/8", "1/8T", "1/16", "1/32")
CHOP_CPB = (2.0, 3.0, 4.0, 8.0)
DELAY_DIVISIONS = ("1/8", "3/16", "1/4", "1/8T")
DELAY_BEATS = (0.5, 0.75, 1.0, 1.0 / 3.0)
PUMP_RATES = ("1/2", "1/4", "1/8")
PUMP_MULT = (0.5, 1.0, 2.0)

DEFAULT_PARAMS: dict[str, Any] = {
    "wobble": 0.90,
    "wobble_div": "1/8",
    "wobble_res": 0.72,
    "formant": 0.68,
    "vowel": 0.56,
    "grit": 0.66,
    "comb": 0.14,
    "disperser": 0.40,
    "ott": 0.38,
    "pump": 0.72,
    "chop": 0.00,
    "dub_delay": 0.16,
    "cavern": 0.05,
    "width": 0.56,
    "sub_weight": 0.50,
    "mix": 0.92,
    "sub_split_hz": 96.0,
    "apply_to": "bass_drums",  # full | bass_drums (<260Hz) | bass_only (<180Hz) | no_vocals
    "wobble_shape": "saw_down", # sine | saw_down | ramp_up | square
    "grit_mode": "wavefold",    # tube | wavefold | hard | bitcrush
    "comb_hz": 180.0,
    "pump_rate": "1/2",
    "chop_div": "1/16",
    "delay_div": "3/16",
    "delay_fb": 0.42,
    "bpm": 140.0,
    "auto_pump": True,
    "auto_last_upbeat": 0.88,
    "auto_rest": 0.20,
    "auto_return": "1&3",      # 1&3 | 1
}

PRESETS: dict[str, dict[str, Any]] = {
    "instant_dubstep": dict(DEFAULT_PARAMS),
    "clean_flat": {
        **DEFAULT_PARAMS,
        "wobble": 0.0, "wobble_res": 0.0, "formant": 0.0, "grit": 0.0,
        "comb": 0.0, "disperser": 0.0, "ott": 0.0, "pump": 0.0,
        "chop": 0.0, "dub_delay": 0.0, "cavern": 0.0, "width": 0.0,
        "sub_weight": 0.0, "mix": 0.0, "auto_pump": False,
    },
    "uk_deep_140": {
        **DEFAULT_PARAMS,
        "wobble": 0.58, "wobble_div": "1/4", "wobble_res": 0.42, "wobble_shape": "sine",
        "formant": 0.20, "grit": 0.24, "comb": 0.05, "disperser": 0.22,
        "ott": 0.32, "pump": 0.48, "dub_delay": 0.34, "delay_div": "3/16", "delay_fb": 0.58,
        "cavern": 0.22, "sub_weight": 0.72, "mix": 0.84, "auto_last_upbeat": 0.78, "auto_rest": 0.30,
    },
    "skrillex_growl": {
        **DEFAULT_PARAMS,
        "wobble": 0.74, "wobble_div": "1/8", "wobble_res": 0.68, "wobble_shape": "saw_down",
        "formant": 0.72, "vowel": 0.52, "grit": 0.58, "grit_mode": "wavefold",
        "comb": 0.28, "comb_hz": 148.0, "disperser": 0.48, "ott": 0.62,
        "pump": 0.46, "dub_delay": 0.16, "cavern": 0.10, "sub_weight": 0.58, "mix": 0.88,
        "auto_last_upbeat": 0.96, "auto_rest": 0.18,
    },
    "riddim_metallic": {
        **DEFAULT_PARAMS,
        "wobble": 0.70, "wobble_div": "1/8", "wobble_res": 0.72, "wobble_shape": "square",
        "formant": 0.48, "vowel": 0.35, "grit": 0.55, "grit_mode": "hard",
        "comb": 0.56, "comb_hz": 165.0, "disperser": 0.54, "ott": 0.65,
        "pump": 0.58, "chop": 0.28, "chop_div": "1/8", "dub_delay": 0.14, "cavern": 0.08,
        "sub_weight": 0.62, "mix": 0.90, "auto_last_upbeat": 0.92,
    },
    "tearout_ott": {
        **DEFAULT_PARAMS,
        "wobble": 0.68, "wobble_div": "1/8T", "wobble_res": 0.64, "wobble_shape": "saw_down",
        "formant": 0.54, "grit": 0.72, "grit_mode": "hard",
        "comb": 0.36, "disperser": 0.62, "ott": 0.78, "pump": 0.52,
        "chop": 0.18, "chop_div": "1/16", "dub_delay": 0.12, "cavern": 0.08,
        "sub_weight": 0.68, "mix": 0.90, "auto_last_upbeat": 1.0,
    },
    "melodic_seven_lions": {
        **DEFAULT_PARAMS,
        "wobble": 0.52, "wobble_div": "1/4", "wobble_res": 0.48, "wobble_shape": "sine",
        "formant": 0.36, "vowel": 0.58, "grit": 0.34, "grit_mode": "tube",
        "comb": 0.10, "disperser": 0.32, "ott": 0.46, "pump": 0.54,
        "dub_delay": 0.26, "delay_div": "3/16", "cavern": 0.28, "width": 0.55,
        "sub_weight": 0.56, "apply_to": "no_vocals", "mix": 0.80, "auto_last_upbeat": 0.82,
    },
    "halftime_cavern": {
        **DEFAULT_PARAMS,
        "wobble": 0.46, "wobble_div": "1/2", "wobble_res": 0.52, "wobble_shape": "ramp_up",
        "formant": 0.38, "grit": 0.30, "comb": 0.22, "disperser": 0.38,
        "ott": 0.40, "pump": 0.62, "dub_delay": 0.36, "delay_fb": 0.62,
        "cavern": 0.42, "width": 0.48, "sub_weight": 0.60, "mix": 0.82, "auto_last_upbeat": 0.85,
    },
    "fm_call_response": {
        **DEFAULT_PARAMS,
        "wobble": 0.78, "wobble_div": "1/8", "wobble_res": 0.62, "wobble_shape": "saw_down",
        "formant": 0.74, "vowel": 0.54, "grit": 0.64, "grit_mode": "wavefold",
        "comb": 0.24, "disperser": 0.52, "ott": 0.74, "pump": 0.60,
        "dub_delay": 0.16, "cavern": 0.12, "sub_weight": 0.64, "mix": 0.90,
        "auto_last_upbeat": 0.96, "auto_rest": 0.16,
    },
    "riddim_colour_comb": {
        **DEFAULT_PARAMS,
        "wobble": 0.68, "wobble_div": "1/4", "wobble_res": 0.70, "wobble_shape": "square",
        "formant": 0.44, "vowel": 0.42, "grit": 0.50, "grit_mode": "wavefold",
        "comb": 0.62, "comb_hz": 175.0, "disperser": 0.60, "ott": 0.70,
        "pump": 0.56, "chop": 0.22, "chop_div": "1/8", "dub_delay": 0.18, "cavern": 0.14,
        "sub_weight": 0.60, "mix": 0.88, "auto_last_upbeat": 0.92,
    },
    "neuro_reese_swell": {
        **DEFAULT_PARAMS,
        "wobble": 0.54, "wobble_div": "1/2", "wobble_res": 0.58, "wobble_shape": "sine",
        "formant": 0.46, "vowel": 0.48, "grit": 0.52, "grit_mode": "tube",
        "comb": 0.20, "disperser": 0.44, "ott": 0.60, "pump": 0.50,
        "dub_delay": 0.22, "cavern": 0.20, "width": 0.62, "sub_weight": 0.66, "mix": 0.86,
        "auto_last_upbeat": 0.84, "auto_rest": 0.24,
    },
    "tearout_gun_stomp": {
        **DEFAULT_PARAMS,
        "wobble": 0.82, "wobble_div": "1/16", "wobble_res": 0.66, "wobble_shape": "saw_down",
        "formant": 0.60, "vowel": 0.62, "grit": 0.78, "grit_mode": "hard",
        "comb": 0.40, "disperser": 0.66, "ott": 0.82, "pump": 0.64,
        "chop": 0.24, "chop_div": "1/16", "dub_delay": 0.12, "cavern": 0.08,
        "sub_weight": 0.72, "mix": 0.92, "auto_last_upbeat": 1.0, "auto_rest": 0.12,
    },
    "yoi_growl": {
        **DEFAULT_PARAMS,
        "wobble": 0.74, "wobble_div": "1/8", "wobble_res": 0.68, "wobble_shape": "saw_down",
        "formant": 0.72, "vowel": 0.52, "grit": 0.58, "grit_mode": "wavefold",
        "comb": 0.28, "comb_hz": 148.0, "disperser": 0.48, "ott": 0.62,
        "pump": 0.46, "dub_delay": 0.16, "cavern": 0.10, "sub_weight": 0.58, "mix": 0.88,
        "auto_last_upbeat": 0.96, "auto_rest": 0.18,
    },
    "melodic_anthem": {
        **DEFAULT_PARAMS,
        "wobble": 0.52, "wobble_div": "1/4", "wobble_res": 0.48, "wobble_shape": "sine",
        "formant": 0.36, "vowel": 0.58, "grit": 0.34, "grit_mode": "tube",
        "comb": 0.10, "disperser": 0.32, "ott": 0.46, "pump": 0.54,
        "dub_delay": 0.26, "delay_div": "3/16", "cavern": 0.28, "width": 0.55,
        "sub_weight": 0.56, "apply_to": "no_vocals", "mix": 0.80, "auto_last_upbeat": 0.82,
    },
}


def auto_wobble_div_index(
    beat: float,
    base_idx: int = 4,
    last_upbeat_push: float = 0.90,
    rest_prob: float = 0.22,
    return_mode: str = "1&3",
) -> int:
    """Compute rhythmic dubstep wobble division index (0..7 for 1/1..1/16T).

    Downbeats lock cleanly onto 1/1 (index 0).
    Upbeats surge rhythmically; the final upbeat of each 4-beat bar (beat 3.0..3.92)
    pushes toward the highest divisions (1/8T, 1/16, 1/16T) before snapping back to 1/1.
    """
    bar_beat = beat - math.floor(beat / 4.0) * 4.0
    cycle_beats = 4.0 if return_mode == "1" else 2.0
    cyc_idx = math.floor(beat / cycle_beats)
    ph = (beat - cyc_idx * cycle_beats) / cycle_beats

    h1 = abs(math.sin(cyc_idx * 127.1 + 311.7) * 43758.5453) % 1.0
    h2 = abs(math.sin(cyc_idx * 269.5 + 183.3) * 43758.5453) % 1.0

    # Downbeat lock: always 1/1
    if ph < 0.22:
        return 0

    # Last upbeat of the 4-beat bar: push towards highest divisions
    if 3.0 <= bar_beat < 3.92 and last_upbeat_push > 0.05:
        surge = (bar_beat - 3.0) / 0.92
        idx = int(round(4.0 + surge * last_upbeat_push * 3.0))
        return max(base_idx, min(7, idx))

    if h1 < rest_prob or ph > 0.92:
        return 0

    u = (ph - 0.22) / 0.70
    curve = math.sin(u * math.pi)
    max_idx = min(7, max(base_idx, int(round(3.0 + last_upbeat_push * (2.5 + 1.5 * h2)))))
    return max(0, min(7, int(round(curve * max_idx))))


MIN_SR = 8000      # below this the chain's own filters (up to 3.6 kHz) do not fit under half the sample rate


def _num(cfg: dict, key: str, lo: float, hi: float, default: float | None = None) -> float:
    """A setting as a number inside lo..hi. A value that is missing, not a number, NaN or infinite falls back to the
    default (np.clip leaves NaN as NaN, and the chain then failed on int(NaN) or wrote NaN into every sample)."""
    fallback = DEFAULT_PARAMS.get(key, lo) if default is None else default
    try:
        val = float(cfg.get(key, fallback))
    except (TypeError, ValueError):
        val = float(fallback)
    if not math.isfinite(val):
        val = float(fallback)
    return min(hi, max(lo, val))


def _soft_ceiling(x: np.ndarray) -> np.ndarray:
    ax = np.abs(x)
    over = np.maximum(0.0, ax - 0.78)
    y = np.where(ax <= 0.78, ax, 0.78 + 0.18 * (over / (0.18 + over)))
    return np.copysign(y, x)


def _rbj_lpf(fc: float, q: float, sr: int) -> tuple[np.ndarray, np.ndarray]:
    fc = max(40.0, min(0.43 * sr, fc))
    w0 = 2.0 * math.pi * fc / sr
    cw = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * max(0.35, q))
    b0 = (1.0 - cw) * 0.5
    b1 = 1.0 - cw
    b2 = b0
    a0 = 1.0 + alpha
    a1 = -2.0 * cw
    a2 = 1.0 - alpha
    return np.array([b0 / a0, b1 / a0, b2 / a0]), np.array([1.0, a1 / a0, a2 / a0])


def _rbj_bpf(fc: float, q: float, sr: int) -> tuple[np.ndarray, np.ndarray]:
    fc = max(80.0, min(0.43 * sr, fc))
    w0 = 2.0 * math.pi * fc / sr
    cw = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * max(0.5, q))
    b0 = alpha
    b1 = 0.0
    b2 = -alpha
    a0 = 1.0 + alpha
    a1 = -2.0 * cw
    a2 = 1.0 - alpha
    return np.array([b0 / a0, b1 / a0, b2 / a0]), np.array([1.0, a1 / a0, a2 / a0])


def process_dubstep(
    audio: np.ndarray,
    sr: int = 48000,
    params: dict[str, Any] | None = None,
    preset: str | None = None,
) -> np.ndarray:
    """Process stereo audio array (N, 2) float32/64 through the HypnoMix Dubstep FX chain."""
    cfg = dict(PRESETS.get(preset, DEFAULT_PARAMS) if preset else DEFAULT_PARAMS)
    if params:
        cfg.update(params)

    try:
        sr_ok = math.isfinite(float(sr)) and float(sr) >= MIN_SR
    except (TypeError, ValueError):
        sr_ok = False
    if not sr_ok:
        raise ValueError(f"the sample rate must be at least {MIN_SR} Hz (got {sr!r})")
    x = np.asarray(audio, dtype=np.float64)
    if x.ndim == 1:
        x = np.stack([x, x], axis=-1)
    elif x.ndim == 2 and x.shape[1] == 1:               # one channel given as a column: mono
        x = np.repeat(x, 2, axis=1)
    if x.ndim != 2 or x.shape[1] != 2:
        raise ValueError(f"mono or stereo audio only: expected (samples,) or (samples, 2), got {x.shape}")
    n = x.shape[0]
    if n == 0:
        return x.astype(np.float32)
    if not np.all(np.isfinite(x)):
        x = np.nan_to_num(x, nan=0.0, posinf=0.0, neginf=0.0)

    mix = _num(cfg, "mix", 0.0, 1.0)
    if mix < 1e-4:
        return x.astype(np.float32)

    bpm = _num(cfg, "bpm", 60.0, 220.0)
    sub_hz = _num(cfg, "sub_split_hz", 70.0, 200.0)
    wobble = _num(cfg, "wobble", 0.0, 1.0)
    wob_res = _num(cfg, "wobble_res", 0.0, 1.0)
    formant = _num(cfg, "formant", 0.0, 1.0)
    vowel = _num(cfg, "vowel", 0.0, 1.0)
    grit = _num(cfg, "grit", 0.0, 1.0)
    comb_amt = _num(cfg, "comb", 0.0, 1.0)
    disp_amt = _num(cfg, "disperser", 0.0, 1.0)
    ott_amt = _num(cfg, "ott", 0.0, 1.0)
    pump_amt = _num(cfg, "pump", 0.0, 1.0)
    chop_amt = _num(cfg, "chop", 0.0, 1.0)
    dly_amt = _num(cfg, "dub_delay", 0.0, 1.0)
    cav_amt = _num(cfg, "cavern", 0.0, 1.0)
    wid_amt = _num(cfg, "width", 0.0, 1.0)
    sub_wt = _num(cfg, "sub_weight", 0.0, 1.0)

    # 0. LR4 Mono Sub Split
    sos_sub = signal.butter(4, sub_hz / (0.5 * sr), btype="low", output="sos")
    sub_stereo = signal.sosfilt(sos_sub, x, axis=0)
    sub_mono = 0.5 * (sub_stereo[:, 0] + sub_stereo[:, 1])
    hi = x - sub_stereo

    # Apply-To routing (default bass_drums <420Hz keeps vocals & instruments 100% clean!)
    apply_to = str(cfg.get("apply_to", "bass_drums"))
    keep = np.zeros_like(hi)
    proc = hi.copy()
    if apply_to in ("bass_drums", "bass_mid", "bass_only", "growl"):
        cut = 400.0 if apply_to in ("bass_drums", "bass_mid") else 250.0
        sos_t = signal.butter(4, min(0.45, cut / (0.5 * sr)), btype="low", output="sos")
        proc = signal.sosfilt(sos_t, hi, axis=0)
        keep = hi - proc
    elif apply_to == "no_vocals":
        mid_c = 0.5 * (hi[:, 0] + hi[:, 1])
        side_c = 0.5 * (hi[:, 0] - hi[:, 1])
        sos_v = signal.butter(2, [400.0 / (0.5 * sr), 3200.0 / (0.5 * sr)], btype="band", output="sos")
        vox = signal.sosfilt(sos_v, mid_c) * 0.72
        keep = np.stack([vox, vox], axis=-1)
        proc = np.stack([(mid_c - vox) + side_c, (mid_c - vox) - side_c], axis=-1)

    # 1. Pre-Filter Grit
    if grit > 0.01:
        drive_g = 1.0 + grit * 7.5
        trim = 1.0 / (1.0 + grit * 0.72)
        g = proc * drive_g
        gm = str(cfg.get("grit_mode", "tube"))
        if gm == "wavefold":
            shaped = np.sin(np.clip(g * 1.35, -math.pi, math.pi)) * trim * 1.15
        elif gm == "hard":
            shaped = np.clip(g * 0.85, -0.78, 0.78) * trim * 1.25
        elif gm == "bitcrush":
            steps = 6.0 + (1.0 - grit) * 26.0
            shaped = (np.round(np.tanh(g) * steps) / steps) * trim * 1.15
        else:
            shaped = np.tanh(g + 0.16 * g * g) * trim
            dc_r = math.exp(-2.0 * math.pi * 20.0 / float(sr))
            dc_g = 0.5 * (1.0 + dc_r)
            shaped = signal.lfilter([dc_g, -dc_g], [1.0, -dc_r], shaped, axis=0)
        proc = proc * (1.0 - grit * 0.85) + shaped * (grit * 0.85)

    # 2 & 3. Block-rate Rhythmic Wobble Filter (24 dB/oct, clickless) + Dual Talking Formant
    block = int(_num(cfg, "block", 1, 65536, 64))
    wobble_tau = -64.0 / (48000.0 * math.log(1.0 - 0.35))
    base_div = str(cfg.get("wobble_div", "1/8"))
    base_idx = WOBBLE_DIVISIONS.index(base_div) if base_div in WOBBLE_DIVISIONS else 4
    auto_on = bool(cfg.get("auto_pump", True))
    auto_push = _num(cfg, "auto_last_upbeat", 0.0, 1.0, 0.94)
    auto_rest = _num(cfg, "auto_rest", 0.0, 0.85, 0.18)
    auto_ret = str(cfg.get("auto_return", "1&3"))
    wshape = str(cfg.get("wobble_shape", "saw_down"))

    beats_per_samp = bpm / (60.0 * sr)
    lfo_ph = 0.0
    lfo_smooth = 0.5
    zi1_l = np.zeros(2); zi2_l = np.zeros(2)
    zi1_r = np.zeros(2); zi2_r = np.zeros(2)
    zf1_l = np.zeros(2); zf1_r = np.zeros(2)
    zf2_l = np.zeros(2); zf2_r = np.zeros(2)

    if wobble > 0.01 or formant > 0.01:
        out_wf = np.empty_like(proc)
        q_wob = 0.82 + wob_res * 2.45
        for start in range(0, n, block):
            end = min(n, start + block)
            blen = end - start
            beat_now = start * beats_per_samp
            div_idx = auto_wobble_div_index(beat_now, base_idx, auto_push, auto_rest, auto_ret) if auto_on else base_idx
            cpb = DIV_CPB[div_idx]
            # Phase-locked directly to transport beat (zero drift!)
            lfo_ph = (beat_now * cpb) % 1.0

            if wshape == "sine":
                raw_lfo = 0.5 - 0.5 * math.cos(2.0 * math.pi * lfo_ph)
            elif wshape == "saw_down":
                # Clickless snappy saw-down: 6% cosine attack ramp, sharp exponential decay
                if lfo_ph < 0.06:
                    raw_lfo = 0.5 - 0.5 * math.cos(math.pi * (lfo_ph / 0.06))
                else:
                    p = (1.0 - lfo_ph) / 0.94
                    raw_lfo = p * p
            elif wshape == "ramp_up":
                if lfo_ph > 0.94:
                    raw_lfo = 0.5 + 0.5 * math.cos(math.pi * ((lfo_ph - 0.94) / 0.06))
                else:
                    raw_lfo = (lfo_ph / 0.94) ** 2
            else:
                raw_lfo = 0.5 + 0.5 * math.tanh(6.0 * math.sin(2.0 * math.pi * lfo_ph))

            # Smooth LFO across blocks (block-size & SR-invariant ~3.1 ms slew) -> zero zipper/wrap clicks
            lfo_alpha = 1.0 - math.exp(-float(blen) / (wobble_tau * float(sr)))
            lfo_smooth += lfo_alpha * (raw_lfo - lfo_smooth)
            lfo_01 = lfo_smooth

            seg_l = proc[start:end, 0]
            seg_r = proc[start:end, 1]

            if wobble > 0.01:
                wob_norm = (1.0 - wobble) + wobble * lfo_01
                max_ratio = 22.0 if apply_to in ("bass_drums", "bass_mid", "bass_only", "growl") else 44.0
                fc = 90.0 * (max_ratio ** wob_norm)
                b_lp, a_lp = _rbj_lpf(fc, q_wob, sr)
                y1l, zi1_l = signal.lfilter(b_lp, a_lp, seg_l, zi=zi1_l)
                y2l, zi2_l = signal.lfilter(b_lp, a_lp, y1l, zi=zi2_l)
                y1r, zi1_r = signal.lfilter(b_lp, a_lp, seg_r, zi=zi1_r)
                y2r, zi2_r = signal.lfilter(b_lp, a_lp, y1r, zi=zi2_r)
                seg_l = seg_l * (1.0 - wobble) + y2l * wobble
                seg_r = seg_r * (1.0 - wobble) + y2r * wobble
                # Rhythmic LFO amplitude breathing clears 120-400 Hz mud between wubs!
                wob_amp = (1.0 - wobble * 0.55) + wobble * 0.55 * lfo_01
                seg_l = seg_l * wob_amp
                seg_r = seg_r * wob_amp

            if formant > 0.01:
                vpos = max(0.0, min(1.0, vowel * 0.45 + lfo_01 * 0.55 * wobble + (1.0 - wobble) * vowel * 0.55))
                f1 = 260.0 * ((880.0 / 260.0) ** vpos)
                f2 = 840.0 * ((2650.0 / 840.0) ** vpos)
                b1, a1 = _rbj_bpf(f1, 5.2, sr)
                b2, a2 = _rbj_bpf(f2, 5.6, sr)
                u1l, zf1_l = signal.lfilter(b1, a1, seg_l, zi=zf1_l)
                u1r, zf1_r = signal.lfilter(b1, a1, seg_r, zi=zf1_r)
                u2l, zf2_l = signal.lfilter(b2, a2, seg_l, zi=zf2_l)
                u2r, zf2_r = signal.lfilter(b2, a2, seg_r, zi=zf2_r)
                tl = np.tanh((u1l * 1.95 + u2l * 1.55) * 1.45)
                tr = np.tanh((u1r * 1.95 + u2r * 1.55) * 1.45)
                seg_l = seg_l * (1.0 - formant * 0.70) + tl * (formant * 0.95)
                seg_r = seg_r * (1.0 - formant * 0.70) + tr * (formant * 0.95)

            out_wf[start:end, 0] = seg_l
            out_wf[start:end, 1] = seg_r
        proc = out_wf

    # 4. Metallic Comb + 4-Stage Allpass Phase Disperser
    if comb_amt > 0.01:
        comb_hz = _num(cfg, "comb_hz", 45.0, 420.0, 130.0)
        d_samp = max(16, int(round(sr / comb_hz)))
        cfb = 0.25 + comb_amt * 0.55
        # IIR comb filter: y[n] = x[n] + cfb * y[n - d]
        b_c = np.array([1.0])
        a_c = np.zeros(d_samp + 1)
        a_c[0] = 1.0
        a_c[d_samp] = -cfb
        comb_out = np.tanh(signal.lfilter(b_c, a_c, proc, axis=0))
        proc = proc * (1.0 - comb_amt * 0.45) + comb_out * (comb_amt * 0.68)

    if disp_amt > 0.01:
        a_ref = 0.35 + disp_amt * 0.52
        w_sr = min(0.49 * math.pi, math.atan((1.0 - a_ref) / (1.0 + a_ref)) * (48000.0 / float(sr)))
        t_sr = math.tan(w_sr)
        a_ap = (1.0 - t_sr) / (1.0 + t_sr)
        b_ap = np.array([-a_ap, 1.0])
        a_ap_den = np.array([1.0, -a_ap])
        disp = proc
        for _ in range(4):
            disp = signal.lfilter(b_ap, a_ap_den, disp, axis=0)
        proc = proc * (1.0 - disp_amt * 0.65) + disp * (disp_amt * 0.65)

    # 5. 3-Band OTT Upward/Downward Multiband Squash
    if ott_amt > 0.01:
        sos_lo = signal.butter(2, 200.0 / (0.5 * sr), btype="low", output="sos")
        sos_hi = signal.butter(2, 2600.0 / (0.5 * sr), btype="high", output="sos")
        b_lo = signal.sosfilt(sos_lo, proc, axis=0)
        b_hi = signal.sosfilt(sos_hi, proc, axis=0)
        b_mid = proc - b_lo - b_hi

        def _ott_band(band: np.ndarray, target: float, up_r: float, dn_r: float, trim: float) -> np.ndarray:
            env = np.mean(np.abs(band), axis=1)
            # Smooth envelope (~35 ms)
            win = min(len(env), max(8, int(sr * 0.035)))   # never longer than the audio: "same" would return the kernel's length
            ker = np.ones(win) / win
            env_s = np.maximum(0.0008, np.convolve(env, ker, mode="same"))
            ratio = target / env_s
            g = np.where(ratio > 1.0, ratio ** up_r, ratio ** dn_r)
            g = np.clip(g, 0.28, 3.0) * trim
            eff_g = 1.0 + ott_amt * (g - 1.0)
            return band * eff_g[:, None]

        proc = (
            _ott_band(b_lo, 0.24, 0.36, 0.58, 0.96)
            + _ott_band(b_mid, 0.20, 0.42, 0.64, 0.96)
            + _ott_band(b_hi, 0.16, 0.40, 0.54, 1.12)
        )

        # Low-mid mud dip (~200 Hz) after OTT recombination so sub + talking growl stay crisp and punchy
        b_mud, a_mud = _rbj_bpf(200.0, 1.4, sr)
        proc = proc - 0.24 * ott_amt * signal.lfilter(b_mud, a_mud, proc, axis=0)

    proc = proc + keep

    # 6. M/S Hyper Width (> Sub Split)
    if wid_amt > 0.01:
        m = 0.5 * (proc[:, 0] + proc[:, 1])
        sd = 0.5 * (proc[:, 0] - proc[:, 1]) * (1.0 + wid_amt * 1.15)
        proc = np.stack([m + sd, m - sd], axis=-1)

    # 7. Sub Weight + warm 2nd harmonic
    sub_gain = 1.0 + sub_wt * 1.45
    sub_out = sub_mono * sub_gain
    if sub_wt > 0.01:
        sub_out = np.tanh(sub_out) + np.tanh(sub_mono * 2.2) * sub_wt * 0.10

    # 8. Half-Time Sidechain Pump (snappy recovery) + Stutter Chop
    beats = np.arange(n, dtype=np.float64) * beats_per_samp
    duck = np.ones(n, dtype=np.float64)
    if pump_amt > 0.005:
        pr = str(cfg.get("pump_rate", "1/2"))
        pm = PUMP_MULT[PUMP_RATES.index(pr)] if pr in PUMP_RATES else 0.5
        p_ph = (beats * pm) % 1.0
        # 4 ms smooth attack into duck (eliminates wrap click) + snappy recovery
        att = np.clip(p_ph / 0.015, 0.0, 1.0)
        rec = np.clip((p_ph - 0.015) / 0.28, 0.0, 1.0)
        env = np.where(p_ph < 0.015, 0.5 + 0.5 * np.cos(math.pi * att), 0.5 - 0.5 * np.cos(math.pi * rec))
        duck = (1.0 - pump_amt * 0.88) + (pump_amt * 0.88) * env

    chop_g = np.ones(n, dtype=np.float64)
    if chop_amt > 0.01:
        cd = str(cfg.get("chop_div", "1/16"))
        cc = CHOP_CPB[CHOP_DIVISIONS.index(cd)] if cd in CHOP_DIVISIONS else 4.0
        c_ph = (beats * cc) % 1.0
        open_mask = (c_ph < (0.62 - chop_amt * 0.22)).astype(np.float64)
        # 3ms smoothing so chop never clicks
        k_sm = min(n, max(4, int(sr * 0.003)))      # never longer than the audio
        open_mask = np.convolve(open_mask, np.ones(k_sm) / k_sm, mode="same")
        chop_g = (1.0 - chop_amt) + chop_amt * open_mask

    bus = proc * (duck * chop_g)[:, None] + sub_out[:, None] * (0.38 + 0.62 * duck)[:, None]

    # 9. Bandpassed Stereo Dub Throw Delay
    if dly_amt > 0.01:
        dd = str(cfg.get("delay_div", "3/16"))
        db = DELAY_BEATS[DELAY_DIVISIONS.index(dd)] if dd in DELAY_DIVISIONS else 0.75
        dly_samp = max(64, int(round((60.0 / bpm) * db * sr)))
        fb = _num(cfg, "delay_fb", 0.0, 0.88, 0.44)
        sos_bp = signal.butter(2, [320.0 / (0.5 * sr), 3600.0 / (0.5 * sr)], btype="band", output="sos")
        src_d = signal.sosfilt(sos_bp, proc, axis=0) * 0.65
        dly = np.zeros_like(src_d)
        tap = src_d.copy()
        gain = 1.0
        for step in range(1, 7):
            shift = step * dly_samp
            if shift >= n:
                break
            gain *= fb
            # Ping-pong swap each repeat
            if step % 2 == 1:
                dly[shift:, 0] += tap[:-shift, 1] * gain
                dly[shift:, 1] += tap[:-shift, 0] * gain
            else:
                dly[shift:, 0] += tap[:-shift, 0] * gain
                dly[shift:, 1] += tap[:-shift, 1] * gain
        bus = bus + dly * (dly_amt * 0.72)

    # 10. High-Passed Pre-Drop Cavern Reverb (compact velvet-tap FDN approximation)
    if cav_amt > 0.01:
        sos_hp = signal.butter(2, 280.0 / (0.5 * sr), btype="high", output="sos")
        cav_in = signal.sosfilt(sos_hp, proc, axis=0)
        ir_len = int(sr * (1.2 + cav_amt * 1.4))
        rng = np.random.default_rng(140)
        t = np.linspace(0.0, 1.0, ir_len)
        decay = np.exp(-5.5 * t)
        ir_l = rng.standard_normal(ir_len) * decay
        ir_r = rng.standard_normal(ir_len) * decay
        sos_lp = signal.butter(2, min(0.95, 4800.0 / (0.5 * sr)), btype="low", output="sos")
        ir_l = signal.sosfilt(sos_lp, ir_l)
        ir_r = signal.sosfilt(sos_lp, ir_r)
        ir_l /= (np.linalg.norm(ir_l) + 1e-9)
        ir_r /= (np.linalg.norm(ir_r) + 1e-9)
        rev_l = signal.fftconvolve(cav_in[:, 0], ir_l, mode="full")[:n]
        rev_r = signal.fftconvolve(cav_in[:, 1], ir_r, mode="full")[:n]
        bus = bus + np.stack([rev_l, rev_r], axis=-1) * (cav_amt * 0.55)

    out = _soft_ceiling(x * (1.0 - mix) + bus * mix)
    return out.astype(np.float32)
