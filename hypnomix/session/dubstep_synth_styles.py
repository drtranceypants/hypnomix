"""HypnoDAW AI & Remix Dubstep Synth Styles, Rhythmic Automation, and Drop Mechanics.

Encodes the production recipes mined from real Ableton dubstep .als sessions and 32
open-source .vital dubstep presets into reusable, first-class HypnoDAW capabilities:
  1. DUBSTEP_STYLES — 10 named synth/drop styles (5 bass-synth-only + 5 full bass+drums+riser drops)
     covering HypnoBass.vst3, Vital.vst3, BassRift.vst3, Bass XXL.vst3, and studio half-time kits.
  2. build_rhythmic_automation_curve() — tempo-synced rhythmic parameter automation
     (1/4 -> 1/8 -> 1/8T -> 1/16 rate switches, bar-4 triplet fills, verse->build->drop arcs)
     exportable directly to HypnoDAW's ardour_automation or live VST3 rendering.
  3. build_stacked_riser_and_impact() + apply_predrop_vacuum() — click-free stateful (zi)
     noise sweeps, chord-locked harmonic pitch-rises, accelerating snare rolls, 1.5-beat
     pre-drop silence cutouts, and smooth post-drop riser tail decay.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import signal


@dataclass(frozen=True)
class DubstepStyleSpec:
    key: str
    label: str
    category: str          # "bass_only" | "full_drop"
    engine: str            # "hypnobass" | "vital" | "hybrid"
    fx_preset: str         # matching key in hypnomix.session.dubstep_fx.PRESETS
    description: str
    drum_loop_a: str | None = None
    drum_loop_b: str | None = None
    drum_topper: str | None = None
    has_riser: bool = False
    verse_tease_db: float = -7.0   # how far below drop level the verse tease sits


DUBSTEP_STYLES: dict[str, DubstepStyleSpec] = {
    # --- Group 1: Dubstep Bass Synths Only (original song drums & groove intact) ---
    "hypnobass_yoi_growl": DubstepStyleSpec(
        key="hypnobass_yoi_growl",
        label="HypnoBass Yoi Growl",
        category="bass_only",
        engine="hypnobass",
        fx_preset="skrillex_growl",
        description="Modern Talking vowel/formant growl with coupled Macro 1/2/5/6/8 + 1/8->1/8T->1/16 rate switching.",
    ),
    "vital_fm_call_response": DubstepStyleSpec(
        key="vital_fm_call_response",
        label="Vital FM Call & Response",
        category="bass_only",
        engine="vital",
        fx_preset="vital_fm_call_response",
        description="Dual-patch call-and-response (FM Growl Call -> Formant Vowel Answer) + BassRift Fold + Bass XXL sub.",
    ),
    "hypnobass_riddim_colour": DubstepStyleSpec(
        key="hypnobass_riddim_colour",
        label="HypnoBass Riddim Colour Comb",
        category="bass_only",
        engine="hypnobass",
        fx_preset="riddim_colour_comb",
        description="Hollow Comb + chord-locked Colour Bass resonator + Disperser with quarter/triplet riddim bounce.",
    ),
    "vital_deep_uk_reese": DubstepStyleSpec(
        key="vital_deep_uk_reese",
        label="Deep UK 140 Liquid Reese",
        category="bass_only",
        engine="vital",
        fx_preset="uk_deep_140",
        description="Dark detuned UK 140 Reese + 1/8->1/8T resonant ladder wobble + warm BassRift tube glue.",
    ),
    "hypnobass_neuro_reese_swell": DubstepStyleSpec(
        key="hypnobass_neuro_reese_swell",
        label="Neuro Reese Notch Swell",
        category="bass_only",
        engine="hypnobass",
        fx_preset="neuro_reese_swell",
        description="7-voice Neuro Reese through sweeping Double Notch filter + slow breathing LFO + Disperser.",
    ),
    # --- Group 2: Full Dubstep Bass + Dubstep Drums + Stacked Risers & Pre-Drop Vacuum ---
    "drop_heavy_halftime_growl": DubstepStyleSpec(
        key="drop_heavy_halftime_growl",
        label="Heavy Half-Time Growl Drop",
        category="full_drop",
        engine="vital",
        fx_preset="vital_fm_call_response",
        description="4-bar stacked riser + 1.5-beat vacuum -> Hydraulic Press kit + Vital FM Call-and-Response + Bass XXL sub.",
        drum_loop_a="Hydraulic Press Beat 01.caf",
        drum_loop_b="Hydraulic Press Beat 02.caf",
        has_riser=True,
    ),
    "drop_hypnobass_filth_anvil": DubstepStyleSpec(
        key="drop_hypnobass_filth_anvil",
        label="HypnoBass Filth + Anvil Drop",
        category="full_drop",
        engine="hypnobass",
        fx_preset="skrillex_growl",
        description="4-bar stacked riser + vacuum -> Anvil Smash kit + HypnoBass Yoi Growl + BassRift Flange/Fold.",
        drum_loop_a="Anvil Smash Beat 01.caf",
        drum_loop_b="Anvil Smash Beat 02.caf",
        has_riser=True,
    ),
    "drop_melodic_anthem_supersaw": DubstepStyleSpec(
        key="drop_melodic_anthem_supersaw",
        label="Melodic Dubstep Anthem Drop",
        category="full_drop",
        engine="hybrid",
        fx_preset="melodic_seven_lions",
        description="4-bar stacked riser + vacuum -> Shields Up kit + Vital 9-voice pumping Supersaw chords + HypnoBass gap fills.",
        drum_loop_a="Shields Up Beat 01.caf",
        drum_loop_b="Shields Up Beat 02.caf",
        has_riser=True,
    ),
    "drop_deep_uk_riddim_hybrid": DubstepStyleSpec(
        key="drop_deep_uk_riddim_hybrid",
        label="Deep UK / Riddim Hybrid Drop",
        category="full_drop",
        engine="hybrid",
        fx_preset="riddim_colour_comb",
        description="4-bar stacked riser + vacuum -> Beyond Deep + Clap Echo Topper + HypnoBass Colour Comb + UK Wobble.",
        drum_loop_a="Beyond Deep Beat.caf",
        drum_topper="Clap Echo Topper.caf",
        has_riser=True,
    ),
    "drop_tearout_gun_stomp": DubstepStyleSpec(
        key="drop_tearout_gun_stomp",
        label="Tearout Gun Stomp Drop",
        category="full_drop",
        engine="hybrid",
        fx_preset="tearout_gun_stomp",
        description="4-bar stacked riser + vacuum -> Armament heavy kit + HypnoBass Tearout Chainsaw 1/16 gun bursts + sub.",
        drum_loop_a="Armament Beat 01.caf",
        drum_loop_b="Armament Beat 02.caf",
        has_riser=True,
    ),
}


def list_dubstep_styles(category: str | None = None) -> list[dict[str, Any]]:
    """Return UI/API-friendly metadata for all registered dubstep styles."""
    out = []
    for spec in DUBSTEP_STYLES.values():
        if category and spec.category != category:
            continue
        out.append({
            "key": spec.key,
            "label": spec.label,
            "category": spec.category,
            "engine": spec.engine,
            "fx_preset": spec.fx_preset,
            "description": spec.description,
            "has_riser": spec.has_riser,
        })
    return out


# ---------------------------------------------------------------------------
# Tempo-Synced Rhythmic Automation Curve Generator (for HypnoDAW & VST3)
# ---------------------------------------------------------------------------
def build_rhythmic_automation_curve(
    bpm: float,
    n_bars: int,
    drop_bar: int = 4,
    base_cycles_per_beat: float = 2.0,
    turnaround_cycles_per_beat: float = 3.0,
    bar4_fill_cycles_per_beat: float = 4.0,
    points_per_beat: int = 8,
    min_val: float = 0.22,
    max_val: float = 0.88,
) -> list[tuple[float, float]]:
    """Generate a tempo-synced (time_sec, normalized_value) automation curve suitable for
    HypnoDAW's ardour_automation.write_engine/write_file or VST3 parameter automation.

    - Pre-drop bars (0 .. drop_bar): smooth progressive filter/macro swell from min_val -> 0.72*max_val
      with a crisp dip in the final 1.5-beat vacuum before the drop.
    - Drop bars (drop_bar .. n_bars): rhythmic wobble locked to the beat grid, switching to
      turnaround triplets on beats 2.5..4.0 and bar-4 1/16 fills on every 4th drop bar.
    """
    beat_sec = 60.0 / float(bpm)
    bar_sec = 4.0 * beat_sec
    total_beats = n_bars * 4
    n_pts = max(2, total_beats * points_per_beat)
    pts: list[tuple[float, float]] = []

    for i in range(n_pts + 1):
        beat = i / float(points_per_beat)
        t = beat * beat_sec
        bar = beat / 4.0
        if bar < drop_bar:
            u = bar / max(1e-6, float(drop_bar))
            # Smooth progressive build, dipping on the pre-drop 1.5-beat vacuum
            beats_to_drop = drop_bar * 4.0 - beat
            if beats_to_drop < 1.5:
                val = min_val + 0.12 * (max_val - min_val) * (beats_to_drop / 1.5)
            else:
                val = min_val + (max_val - min_val) * (0.18 + 0.56 * (u ** 1.5))
        else:
            rel_bar = bar - drop_bar
            bar_idx = int(rel_bar) % 4
            beat_in_bar = (rel_bar % 1.0) * 4.0
            if bar_idx == 3 and beat_in_bar >= 2.0:
                cyc = bar4_fill_cycles_per_beat
            elif beat_in_bar >= 2.5:
                cyc = turnaround_cycles_per_beat
            else:
                cyc = base_cycles_per_beat
            wob = 0.5 - 0.5 * math.cos(2.0 * math.pi * beat * cyc)
            val = min_val + (max_val - min_val) * wob
        pts.append((round(t, 6), round(float(np.clip(val, 0.0, 1.0)), 4)))
    return pts


# ---------------------------------------------------------------------------
# Click-Free Stacked Dubstep Riser + Pre-Drop Vacuum + Downbeat Impact (§3.5)
# ---------------------------------------------------------------------------
def _bandpass(x: np.ndarray, lo: float, hi: float, sr: int, order: int = 2) -> np.ndarray:
    sos = signal.butter(order, [lo, hi], btype="bandpass", fs=sr, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def build_stacked_riser_and_impact(
    n_smp: int,
    sr: int,
    bpm: float,
    riser_start_sec: float,
    drop_sec: float,
    root_midi: int = 44,      # riser start pitch (e.g., Ab2 for Hollow)
    target_midi: int = 58,    # riser end pitch (e.g., Bb3 root of Bbm)
    drop_sub_hz: float = 46.25,  # downbeat sub impact pitch (e.g., Gb1)
    seed: int = 42,
) -> np.ndarray:
    """Build a click-free 4-bar stacked dubstep riser ending on `drop_sec`:
    1. Continuous zi-stateful bandpass noise sweep + 2.8s smooth post-drop tail decay
    2. Chord-locked continuous-phase harmonic pitch-rise (np.cumsum)
    3. Accelerating snare build roll (1/4 -> 1/8 -> 1/16) stopping 1.5 beats before drop
    4. Downbeat sub-drop impact + crash burst on `drop_sec`
    """
    out = np.zeros((n_smp, 2), dtype=np.float64)
    rng = np.random.default_rng(seed)
    beat_sec = 60.0 / float(bpm)
    bar_sec = 4.0 * beat_sec

    s0 = max(0, int(round(riser_start_sec * sr)))
    drop_smp = min(n_smp, int(round(drop_sec * sr)))
    if drop_smp <= s0 + int(0.5 * sr):
        return out

    riser_len = drop_smp - s0
    tail_len = min(n_smp - drop_smp, int(2.8 * sr))
    tot_len = riser_len + tail_len
    noise = rng.standard_normal((tot_len, 2))

    # 1. Continuous zi-stateful bandpass noise sweep (zero block-boundary clicks!)
    swept = np.zeros_like(noise)
    blk = 256
    zi = np.zeros((2, 2, 2), dtype=np.float64)
    riser_dur = riser_len / float(sr)
    for i0 in range(0, tot_len, blk):
        i1 = min(tot_len, i0 + blk)
        tm = 0.5 * (i0 + i1) / float(sr)
        if tm < riser_dur:
            u = tm / max(1e-6, riser_dur)
            fc = 240.0 * ((5600.0 / 240.0) ** (u ** 1.35))
            amp = (u ** 1.8) * 0.35
        else:
            dt = tm - riser_dur
            fc = max(350.0, 4200.0 * math.exp(-dt * 1.1))
            amp = 0.30 * math.exp(-dt * 1.45)
        lo = max(80.0, fc * 0.55)
        hi = min(sr * 0.45, fc * 1.65)
        sos = signal.butter(2, [lo, hi], btype="bandpass", fs=sr, output="sos")
        y_blk, zi = signal.sosfilt(sos, noise[i0:i1], axis=0, zi=zi)
        swept[i0:i1] = y_blk * amp
    out[s0 : s0 + tot_len] += swept

    # 2. Chord-locked continuous-phase harmonic pitch-rise
    u_b = np.arange(riser_len) / float(max(1, riser_len))
    f_start = 440.0 * (2.0 ** ((root_midi - 69) / 12.0))
    f_end = 440.0 * (2.0 ** ((target_midi - 69) / 12.0))
    freq = f_start * ((f_end / f_start) ** (u_b ** 1.4))
    pitch_sig = np.zeros((riser_len, 2), dtype=np.float64)
    for det, pan in [(-0.008, -0.6), (0.0, 0.0), (0.008, 0.6)]:
        ph = 2.0 * np.pi * np.cumsum(freq * (1.0 + det)) / float(sr)
        w = np.tanh((np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.3 * np.sin(3 * ph) + 0.18 * np.sin(4 * ph)) * 1.6)
        pitch_sig[:, 0] += w * (0.5 - 0.35 * pan)
        pitch_sig[:, 1] += w * (0.5 + 0.35 * pan)
    env_p = (u_b ** 2.0) * 0.14
    fade_n = min(riser_len // 4, int(0.015 * sr))
    env_p[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    out[s0:drop_smp] += pitch_sig * env_p[:, None]

    # 3. Accelerating snare roll (last 3 bars before drop, stopping 1.5 beats before drop!)
    snare_times: list[tuple[float, float]] = []
    b_neg3 = drop_sec - 3.0 * bar_sec
    b_neg2 = drop_sec - 2.0 * bar_sec
    b_neg1 = drop_sec - 1.0 * bar_sec
    for k in range(4):
        st = b_neg3 + k * beat_sec
        if st >= riser_start_sec:
            snare_times.append((st, 0.35 + 0.08 * k))
    for k in range(8):
        st = b_neg2 + k * beat_sec * 0.5
        if st >= riser_start_sec:
            snare_times.append((st, 0.55 + 0.04 * k))
    for k in range(10):  # beats 0..2.25 of final build bar (leaves 1.5-beat vacuum!)
        st = b_neg1 + k * beat_sec * 0.25
        if st >= riser_start_sec:
            snare_times.append((st, 0.72 + 0.025 * k))

    sn_len = int(0.14 * sr)
    ts = np.arange(sn_len) / float(sr)
    sn_att = 1.0 - np.exp(-ts * 420.0)
    sn_body = np.sin(2 * np.pi * (210.0 * np.exp(-ts * 18.0)) * ts) * np.exp(-ts * 28.0) * sn_att
    sn_noise = _bandpass(rng.standard_normal((sn_len, 2)), 1400.0, 7500.0, sr, 2) * (np.exp(-ts * 24.0) * sn_att)[:, None]
    sn_hit = sn_body[:, None] * 0.45 + sn_noise * 0.55
    for st, amp in snare_times:
        i0 = int(round(st * sr))
        if 0 <= i0 < n_smp:
            i1 = min(n_smp, i0 + sn_len)
            out[i0:i1] += sn_hit[: i1 - i0] * (amp * 0.38)

    # 4. Downbeat sub-drop impact + crash
    imp_len = min(n_smp - drop_smp, int(1.6 * sr))
    if imp_len > 0:
        ti = np.arange(imp_len) / float(sr)
        f_imp = drop_sub_hz + 85.0 * np.exp(-ti * 18.0)
        ph_i = 2 * np.pi * np.cumsum(f_imp) / float(sr)
        imp_sub = np.sin(ph_i) * np.exp(-ti * 2.4) * (1.0 - np.exp(-ti * 250.0))
        imp_crash = _bandpass(rng.standard_normal((imp_len, 2)), 1800.0, 11000.0, sr, 2) * np.exp(-ti * 2.1)[:, None]
        out[drop_smp : drop_smp + imp_len] += imp_sub[:, None] * 0.42 + imp_crash * 0.24

    return out


def apply_predrop_vacuum(
    stem: np.ndarray,
    sr: int,
    bpm: float,
    drop_sec: float,
    vac_beats: float = 1.5,
    floor_lin: float = 0.0,
) -> np.ndarray:
    """Mute/duck a backing stem cleanly for the last `vac_beats` before `drop_sec`."""
    y = stem.copy()
    beat_sec = 60.0 / float(bpm)
    v0 = int(round((drop_sec - vac_beats * beat_sec) * sr))
    v1 = int(round(drop_sec * sr))
    fade = int(0.025 * sr)
    if v0 > fade and v1 < len(y) - fade:
        y[v0 - fade : v0] *= np.linspace(1.0, floor_lin, fade)[:, None]
        y[v0:v1] *= floor_lin
        y[v1 : v1 + fade] *= np.linspace(floor_lin, 1.0, fade)[:, None]
    return y
