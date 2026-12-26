"""HypnoDAW Dubstep Synth Styles, Rhythmic Automation, and Drop Mechanics.

Provides ten built-in dubstep styles played strictly by HypnoBass and HypnoDAW's
built-in drum synthesis (no third-party synths, no external sample packs):
  1. Five "Bass only, keep my drums" styles (default human-first category):
     HypnoBass synth lines layered while the song's own drums stay untouched.
  2. Five "Whole new drop (bass + built-in drums + riser)" styles (explicit opt-in only):
     4-bar stacked riser, 1.5-beat pause before the drop, built-in half-time drums,
     and HypnoBass.

Core building blocks:
  - DUBSTEP_STYLES / list_dubstep_styles() / dubstep_style_catalog()
  - build_rhythmic_automation_curve() / build_style_automation_curve()
  - build_stacked_riser_and_impact() + apply_predrop_vacuum()
  - apply_dubstep_style_to_stems()

Heavy audio libraries (`numpy`, `scipy.signal`, `soundfile`) are imported lazily
inside DSP helpers so status and planning routes stay fast.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hypnomix.session.part_levels import section_bars

CATEGORY_BASS_ONLY = "bass_only"
CATEGORY_FULL_DROP = "full_drop"
CATEGORY_ORDER: tuple[str, str] = (CATEGORY_BASS_ONLY, CATEGORY_FULL_DROP)

CATEGORY_LABELS: dict[str, str] = {
    CATEGORY_BASS_ONLY: "Bass only, keep my drums",
    CATEGORY_FULL_DROP: "Whole new drop (bass + built-in drums + riser)",
}

CATEGORY_SUMMARIES: dict[str, str] = {
    CATEGORY_BASS_ONLY: (
        "Adds a HypnoBass dubstep synth line while your own drums keep the groove."
    ),
    CATEGORY_FULL_DROP: (
        "Explicit choice: adds a 4-bar stacked riser, a 1.5-beat pause before the drop, "
        "built-in half-time drums, and HypnoBass."
    ),
}

DEFAULT_CATEGORY = CATEGORY_BASS_ONLY
DEFAULT_STYLE_KEY = "hypnobass_yoi_growl"
HYPNOBASS_PACK = "Coupled-Mod Dubstep Lab"
PREDROP_PAUSE_BEATS = 1.5


@dataclass(frozen=True)
class DubstepStyleSpec:
    key: str
    label: str
    category: str                      # "bass_only" | "full_drop"
    engine: str                        # "hypnobass" | "hypnobass_drums"
    fx_preset: str                     # matching key in hypnomix.session.dubstep_fx.PRESETS
    hypnobass_preset: str              # matching preset in native/hypnobass Coupled-Mod Dubstep Lab
    automation_clip: str               # matching automationClip id in native/hypnobass
    wobble_rate: str                   # default wobble rate for rhythmic automation
    base_cycles_per_beat: float        # drop base wobble cycles/beat
    turnaround_cycles_per_beat: float  # bar turnaround cycles/beat (beats 2.5..4.0)
    bar4_fill_cycles_per_beat: float   # every 4th drop bar fill cycles/beat
    description: str
    drum_kit: str | None = None        # built-in drum synthesis kit feel (None = keep user drums)
    has_riser: bool = False
    predrop_pause_beats: float = 0.0
    verse_tease_db: float = -7.0       # how far below drop level the verse tease sits

    @property
    def sound_sources(self) -> tuple[str, ...]:
        if self.category == CATEGORY_FULL_DROP:
            return ("HypnoBass", "HypnoDAW built-in drums")
        return ("HypnoBass",)


# Ordered strictly human-first: all five "Bass only, keep my drums" styles first,
# followed by the five explicit opt-in "Whole new drop" styles.
DUBSTEP_STYLES: dict[str, DubstepStyleSpec] = {
    # --- Group 1: Bass only, keep my drums (default human-first category) ---
    "hypnobass_yoi_growl": DubstepStyleSpec(
        key="hypnobass_yoi_growl",
        label="Yoi Vowel Growl",
        category=CATEGORY_BASS_ONLY,
        engine="hypnobass",
        fx_preset="yoi_growl",
        hypnobass_preset="Coupled Yoi Growl",
        automation_clip="coupled-growl-pump",
        wobble_rate="1/8",
        base_cycles_per_beat=2.0,
        turnaround_cycles_per_beat=3.0,
        bar4_fill_cycles_per_beat=4.0,
        description=(
            "Talking vowel growl on HypnoBass with coupled macro motion and 1/8 to 1/16 "
            "rate switches; your own drums stay in front."
        ),
    ),
    "hypnobass_fm_call_response": DubstepStyleSpec(
        key="hypnobass_fm_call_response",
        label="FM Call & Response",
        category=CATEGORY_BASS_ONLY,
        engine="hypnobass",
        fx_preset="fm_call_response",
        hypnobass_preset="FM Call-Response Growl",
        automation_clip="call-resp-bar4-fill",
        wobble_rate="1/8",
        base_cycles_per_beat=2.0,
        turnaround_cycles_per_beat=3.0,
        bar4_fill_cycles_per_beat=4.0,
        description=(
            "FM growl call answered by a bright formant reply on HypnoBass with bar-4 "
            "triplet fills; your own drums stay untouched."
        ),
    ),
    "hypnobass_riddim_colour": DubstepStyleSpec(
        key="hypnobass_riddim_colour",
        label="Riddim Colour Comb",
        category=CATEGORY_BASS_ONLY,
        engine="hypnobass",
        fx_preset="riddim_colour_comb",
        hypnobass_preset="Riddim Colour Comb",
        automation_clip="coupled-growl-pump",
        wobble_rate="1/4",
        base_cycles_per_beat=1.0,
        turnaround_cycles_per_beat=1.5,
        bar4_fill_cycles_per_beat=3.0,
        description=(
            "Tuned metallic comb resonator and phase disperser on HypnoBass with quarter "
            "and triplet riddim bounce; your own drums keep the groove."
        ),
    ),
    "hypnobass_deep_uk_reese": DubstepStyleSpec(
        key="hypnobass_deep_uk_reese",
        label="Deep 140 Liquid Reese",
        category=CATEGORY_BASS_ONLY,
        engine="hypnobass",
        fx_preset="uk_deep_140",
        hypnobass_preset="Deep UK 140 Liquid Reese",
        automation_clip="verse-chorus-swell",
        wobble_rate="1/4",
        base_cycles_per_beat=1.0,
        turnaround_cycles_per_beat=2.0,
        bar4_fill_cycles_per_beat=3.0,
        description=(
            "Dark detuned 140 Reese bass on HypnoBass with smooth 1/4 to 1/8T filter "
            "movement and clean mono sub; your own drums stay untouched."
        ),
    ),
    "hypnobass_neuro_reese_swell": DubstepStyleSpec(
        key="hypnobass_neuro_reese_swell",
        label="Neuro Reese Notch Swell",
        category=CATEGORY_BASS_ONLY,
        engine="hypnobass",
        fx_preset="neuro_reese_swell",
        hypnobass_preset="Neuro Reese Notch Swell",
        automation_clip="verse-chorus-swell",
        wobble_rate="1/2",
        base_cycles_per_beat=0.5,
        turnaround_cycles_per_beat=1.0,
        bar4_fill_cycles_per_beat=2.0,
        description=(
            "Detuned Neuro Reese on HypnoBass sweeping through a double notch filter "
            "with slow breathing swells; your own drums keep the pocket."
        ),
    ),
    # --- Group 2: Whole new drop (explicit opt-in only, never the default) ---
    "drop_heavy_halftime_growl": DubstepStyleSpec(
        key="drop_heavy_halftime_growl",
        label="Heavy Half-Time Growl Drop",
        category=CATEGORY_FULL_DROP,
        engine="hypnobass_drums",
        fx_preset="fm_call_response",
        hypnobass_preset="FM Call-Response Growl",
        automation_clip="predrop-vacuum-cut",
        wobble_rate="1/8",
        base_cycles_per_beat=2.0,
        turnaround_cycles_per_beat=3.0,
        bar4_fill_cycles_per_beat=4.0,
        description=(
            "4-bar stacked riser and 1.5-beat pause before the drop into built-in "
            "half-time drums and HypnoBass FM call-and-response growl."
        ),
        drum_kit="heavy_brostep",
        has_riser=True,
        predrop_pause_beats=PREDROP_PAUSE_BEATS,
    ),
    "drop_hypnobass_filth_stomp": DubstepStyleSpec(
        key="drop_hypnobass_filth_stomp",
        label="Heavy Vowel Stomp Drop",
        category=CATEGORY_FULL_DROP,
        engine="hypnobass_drums",
        fx_preset="yoi_growl",
        hypnobass_preset="Coupled Yoi Growl",
        automation_clip="coupled-growl-pump",
        wobble_rate="1/8",
        base_cycles_per_beat=2.0,
        turnaround_cycles_per_beat=3.0,
        bar4_fill_cycles_per_beat=4.0,
        description=(
            "4-bar stacked riser and 1.5-beat pause before the drop into punchy "
            "built-in stomp drums and HypnoBass yoi vowel growl."
        ),
        drum_kit="heavy_brostep",
        has_riser=True,
        predrop_pause_beats=PREDROP_PAUSE_BEATS,
    ),
    "drop_melodic_anthem_supersaw": DubstepStyleSpec(
        key="drop_melodic_anthem_supersaw",
        label="Melodic Anthem Drop",
        category=CATEGORY_FULL_DROP,
        engine="hypnobass_drums",
        fx_preset="melodic_anthem",
        hypnobass_preset="Melodic Anthem Supersaw",
        automation_clip="verse-chorus-swell",
        wobble_rate="1/4",
        base_cycles_per_beat=1.0,
        turnaround_cycles_per_beat=2.0,
        bar4_fill_cycles_per_beat=3.0,
        description=(
            "4-bar stacked riser and 1.5-beat pause before the drop into built-in "
            "melodic half-time drums and HypnoBass pumping supersaw chords."
        ),
        drum_kit="melodic_halftime",
        has_riser=True,
        predrop_pause_beats=PREDROP_PAUSE_BEATS,
    ),
    "drop_deep_uk_riddim_hybrid": DubstepStyleSpec(
        key="drop_deep_uk_riddim_hybrid",
        label="Deep 140 / Riddim Hybrid Drop",
        category=CATEGORY_FULL_DROP,
        engine="hypnobass_drums",
        fx_preset="riddim_colour_comb",
        hypnobass_preset="Riddim Colour Comb",
        automation_clip="call-resp-bar4-fill",
        wobble_rate="1/4",
        base_cycles_per_beat=1.0,
        turnaround_cycles_per_beat=1.5,
        bar4_fill_cycles_per_beat=3.0,
        description=(
            "4-bar stacked riser and 1.5-beat pause before the drop into built-in "
            "riddim half-time drums, clap echoes, and HypnoBass colour comb."
        ),
        drum_kit="minimal_deep",
        has_riser=True,
        predrop_pause_beats=PREDROP_PAUSE_BEATS,
    ),
    "drop_tearout_gun_stomp": DubstepStyleSpec(
        key="drop_tearout_gun_stomp",
        label="Tearout Rapid-Fire Drop",
        category=CATEGORY_FULL_DROP,
        engine="hypnobass_drums",
        fx_preset="tearout_gun_stomp",
        hypnobass_preset="Tearout Gun Stomp",
        automation_clip="predrop-vacuum-cut",
        wobble_rate="1/16",
        base_cycles_per_beat=4.0,
        turnaround_cycles_per_beat=6.0,
        bar4_fill_cycles_per_beat=8.0,
        description=(
            "4-bar stacked riser and 1.5-beat pause before the drop into heavy "
            "built-in half-time drums and HypnoBass 1/16 rapid-fire bursts."
        ),
        drum_kit="heavy_brostep",
        has_riser=True,
        predrop_pause_beats=PREDROP_PAUSE_BEATS,
    ),
}


def get_dubstep_style(key: str | None) -> DubstepStyleSpec | None:
    """Return the DubstepStyleSpec for `key` (case-insensitive), or None."""
    if not key:
        return None
    norm = str(key).strip().lower()
    return DUBSTEP_STYLES.get(norm)


def style_to_dict(spec: DubstepStyleSpec) -> dict[str, Any]:
    """Serialize one DubstepStyleSpec for UI, HTTP API, Remix plans, and MCP."""
    return {
        "key": spec.key,
        "label": spec.label,
        "category": spec.category,
        "category_label": CATEGORY_LABELS[spec.category],
        "engine": spec.engine,
        "sound_sources": list(spec.sound_sources),
        "hypnobass_pack": HYPNOBASS_PACK,
        "hypnobass_preset": spec.hypnobass_preset,
        "automation_clip": spec.automation_clip,
        "fx_preset": spec.fx_preset,
        "wobble_rate": spec.wobble_rate,
        "drum_kit": spec.drum_kit,
        "has_riser": spec.has_riser,
        "predrop_pause_beats": spec.predrop_pause_beats,
        "replaces_drums": spec.category == CATEGORY_FULL_DROP,
        "opt_in_only": spec.category == CATEGORY_FULL_DROP,
        "verse_tease_db": spec.verse_tease_db,
        "description": spec.description,
    }


def list_dubstep_styles(category: str | None = None) -> list[dict[str, Any]]:
    """Return UI/API-friendly metadata for registered dubstep styles, bass_only first."""
    cat_filter = str(category).strip().lower() if category else None
    out: list[dict[str, Any]] = []
    for cat in CATEGORY_ORDER:
        if cat_filter and cat != cat_filter:
            continue
        for spec in DUBSTEP_STYLES.values():
            if spec.category == cat:
                out.append(style_to_dict(spec))
    return out


def dubstep_style_catalog(category: str | None = None) -> dict[str, Any]:
    """Structured dubstep style catalog for Remix Mode, Assistant, and MCP."""
    cat_filter = str(category).strip().lower() if category else None
    cats = []
    for cid in CATEGORY_ORDER:
        if cat_filter and cid != cat_filter:
            continue
        cats.append({
            "id": cid,
            "label": CATEGORY_LABELS[cid],
            "default": cid == DEFAULT_CATEGORY,
            "opt_in_only": cid == CATEGORY_FULL_DROP,
            "summary": CATEGORY_SUMMARIES[cid],
        })
    return {
        "default_category": DEFAULT_CATEGORY,
        "default_style": DEFAULT_STYLE_KEY,
        "sound_sources": ["HypnoBass", "HypnoDAW built-in drums"],
        "categories": cats,
        "styles": list_dubstep_styles(cat_filter),
    }


# ---------------------------------------------------------------------------
# Tempo-Synced Rhythmic Automation Curve Generator (stdlib only, zero heavy deps)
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
    predrop_pause_beats: float = PREDROP_PAUSE_BEATS,
) -> list[tuple[float, float]]:
    """Generate a tempo-synced (time_sec, normalized_value) automation curve for HypnoBass.

    - Pre-drop bars (0 .. drop_bar): smooth progressive filter/macro swell from min_val
      rising into the build, with a crisp dip in the final pre-drop pause before the drop.
    - Drop bars (drop_bar .. n_bars): rhythmic wobble locked to the beat grid, switching to
      turnaround triplets on beats 2.5..4.0 and bar-4 fills on every 4th drop bar.
    """
    bpm_eff = max(40.0, min(240.0, float(bpm)))
    bars_eff = max(1, int(n_bars))
    drop_eff = max(0, min(bars_eff, int(drop_bar)))
    ppb = max(2, int(points_per_beat))
    lo = max(0.0, min(1.0, float(min_val)))
    hi = max(lo, min(1.0, float(max_val)))
    pause_b = max(0.0, float(predrop_pause_beats))

    beat_sec = 60.0 / bpm_eff
    total_beats = bars_eff * 4
    n_pts = max(2, total_beats * ppb)
    pts: list[tuple[float, float]] = []

    for i in range(n_pts + 1):
        beat = i / float(ppb)
        t = beat * beat_sec
        bar = beat / 4.0
        if drop_eff > 0 and bar < drop_eff:
            u = bar / max(1e-6, float(drop_eff))
            beats_to_drop = drop_eff * 4.0 - beat
            if pause_b > 0.0 and beats_to_drop < pause_b:
                val = lo + 0.12 * (hi - lo) * (beats_to_drop / pause_b)
            else:
                val = lo + (hi - lo) * (0.18 + 0.56 * (u ** 1.5))
        else:
            rel_bar = bar - drop_eff
            bar_idx = int(rel_bar) % 4
            beat_in_bar = (rel_bar % 1.0) * 4.0
            if bar_idx == 3 and beat_in_bar >= 2.0:
                cyc = bar4_fill_cycles_per_beat
            elif beat_in_bar >= 2.5:
                cyc = turnaround_cycles_per_beat
            else:
                cyc = base_cycles_per_beat
            wob = 0.5 - 0.5 * math.cos(2.0 * math.pi * beat * cyc)
            val = lo + (hi - lo) * wob
        clipped = max(0.0, min(1.0, val))
        pts.append((round(t, 6), round(clipped, 4)))
    return pts


def build_style_automation_curve(
    style_key: str,
    bpm: float,
    n_bars: int,
    drop_bar: int = 4,
    points_per_beat: int = 8,
    min_val: float = 0.22,
    max_val: float = 0.88,
) -> list[tuple[float, float]]:
    """Build a tempo-synced rhythmic automation curve tailored to one of the 10 styles."""
    spec = get_dubstep_style(style_key) or DUBSTEP_STYLES[DEFAULT_STYLE_KEY]
    return build_rhythmic_automation_curve(
        bpm=bpm,
        n_bars=n_bars,
        drop_bar=drop_bar,
        base_cycles_per_beat=spec.base_cycles_per_beat,
        turnaround_cycles_per_beat=spec.turnaround_cycles_per_beat,
        bar4_fill_cycles_per_beat=spec.bar4_fill_cycles_per_beat,
        points_per_beat=points_per_beat,
        min_val=min_val,
        max_val=max_val,
        predrop_pause_beats=spec.predrop_pause_beats if spec.has_riser else PREDROP_PAUSE_BEATS,
    )


# ---------------------------------------------------------------------------
# Click-Free Stacked Dubstep Riser + Pre-Drop Pause + Downbeat Impact (lazy DSP)
# ---------------------------------------------------------------------------
def _bandpass(x: Any, lo: float, hi: float, sr: int, order: int = 2) -> Any:
    from scipy import signal

    nyq = 0.5 * float(sr)
    f_lo = max(20.0, min(lo, nyq * 0.85))
    f_hi = max(f_lo + 20.0, min(hi, nyq * 0.94))
    sos = signal.butter(order, [f_lo, f_hi], btype="bandpass", fs=sr, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def build_stacked_riser_and_impact(
    n_smp: int,
    sr: int,
    bpm: float,
    riser_start_sec: float,
    drop_sec: float,
    root_midi: int = 44,          # riser start pitch (e.g. G#2 / Ab2)
    target_midi: int = 58,        # riser end pitch (e.g. A#3 / Bb3)
    drop_sub_hz: float = 46.25,   # downbeat sub impact pitch (e.g. F#1 / Gb1)
    predrop_pause_beats: float = PREDROP_PAUSE_BEATS,
    seed: int = 42,
) -> Any:
    """Build a click-free 4-bar stacked dubstep riser ending on `drop_sec`:
    1. Continuous zi-stateful bandpass noise sweep + 2.8 s smooth post-drop tail decay
    2. Chord-locked continuous-phase harmonic pitch-rise (np.cumsum)
    3. Accelerating built-in snare build roll (1/4 -> 1/8 -> 1/16) stopping 1.5 beats before drop
    4. Downbeat sub-drop impact + crash burst on `drop_sec`
    """
    import numpy as np
    from scipy import signal

    out = np.zeros((n_smp, 2), dtype=np.float64)
    rng = np.random.default_rng(seed)
    bpm_eff = max(40.0, min(240.0, float(bpm)))
    beat_sec = 60.0 / bpm_eff
    bar_sec = 4.0 * beat_sec
    pause_sec = max(0.0, float(predrop_pause_beats)) * beat_sec

    s0 = max(0, int(round(riser_start_sec * sr)))
    drop_smp = min(n_smp, int(round(drop_sec * sr)))
    if drop_smp <= s0 + int(0.5 * sr):
        return out

    riser_len = drop_smp - s0
    tail_len = min(n_smp - drop_smp, int(2.8 * sr))
    tot_len = riser_len + tail_len
    noise = rng.standard_normal((tot_len, 2))

    # 1. Continuous zi-stateful bandpass noise sweep (zero block-boundary clicks)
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
        if hi <= lo + 20.0:
            hi = min(sr * 0.47, lo + 80.0)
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
        w = np.tanh(
            (np.sin(ph) + 0.5 * np.sin(2 * ph) + 0.3 * np.sin(3 * ph) + 0.18 * np.sin(4 * ph))
            * 1.6
        )
        pitch_sig[:, 0] += w * (0.5 - 0.35 * pan)
        pitch_sig[:, 1] += w * (0.5 + 0.35 * pan)
    env_p = (u_b ** 2.0) * 0.14
    fade_n = min(riser_len // 4, int(0.015 * sr))
    if fade_n > 0:
        env_p[-fade_n:] *= np.linspace(1.0, 0.0, fade_n)
    out[s0:drop_smp] += pitch_sig * env_p[:, None]

    # 3. Accelerating built-in snare roll (last 3 bars before drop, stopping before the pre-drop pause)
    snare_cutoff = drop_sec - pause_sec
    snare_times: list[tuple[float, float]] = []
    b_neg3 = drop_sec - 3.0 * bar_sec
    b_neg2 = drop_sec - 2.0 * bar_sec
    b_neg1 = drop_sec - 1.0 * bar_sec
    for k in range(4):
        st = b_neg3 + k * beat_sec
        if riser_start_sec <= st < snare_cutoff - 1e-4:
            snare_times.append((st, 0.35 + 0.08 * k))
    for k in range(8):
        st = b_neg2 + k * beat_sec * 0.5
        if riser_start_sec <= st < snare_cutoff - 1e-4:
            snare_times.append((st, 0.55 + 0.04 * k))
    for k in range(16):
        st = b_neg1 + k * beat_sec * 0.25
        if riser_start_sec <= st < snare_cutoff - 1e-4:
            snare_times.append((st, 0.72 + 0.025 * k))

    sn_len = max(16, int(0.14 * sr))
    ts = np.arange(sn_len) / float(sr)
    sn_att = 1.0 - np.exp(-ts * 420.0)
    sn_body = np.sin(2 * np.pi * (210.0 * np.exp(-ts * 18.0)) * ts) * np.exp(-ts * 28.0) * sn_att
    sn_noise = (
        _bandpass(rng.standard_normal((sn_len, 2)), 1400.0, min(7500.0, sr * 0.44), sr, 2)
        * (np.exp(-ts * 24.0) * sn_att)[:, None]
    )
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
        f_imp = max(25.0, float(drop_sub_hz)) + 85.0 * np.exp(-ti * 18.0)
        ph_i = 2 * np.pi * np.cumsum(f_imp) / float(sr)
        imp_sub = np.sin(ph_i) * np.exp(-ti * 2.4) * (1.0 - np.exp(-ti * 250.0))
        imp_crash = (
            _bandpass(rng.standard_normal((imp_len, 2)), 1800.0, min(11000.0, sr * 0.45), sr, 2)
            * np.exp(-ti * 2.1)[:, None]
        )
        out[drop_smp : drop_smp + imp_len] += imp_sub[:, None] * 0.42 + imp_crash * 0.24

    return out


def apply_predrop_vacuum(
    stem: Any,
    sr: int,
    bpm: float,
    drop_sec: float,
    vac_beats: float = PREDROP_PAUSE_BEATS,
    floor_lin: float = 0.0,
) -> Any:
    """Mute/duck a backing stem cleanly for the last `vac_beats` before `drop_sec`."""
    import numpy as np

    y = np.asarray(stem, dtype=np.float64).copy()
    if y.ndim == 1:
        y = np.stack([y, y], axis=1)
    beat_sec = 60.0 / max(40.0, min(240.0, float(bpm)))
    v0 = int(round((float(drop_sec) - float(vac_beats) * beat_sec) * sr))
    v1 = int(round(float(drop_sec) * sr))
    fade = max(8, int(0.025 * sr))
    if v0 > fade and v1 < len(y) - fade and v1 > v0:
        y[v0 - fade : v0] *= np.linspace(1.0, floor_lin, fade)[:, None]
        y[v0:v1] *= floor_lin
        y[v1 : v1 + fade] *= np.linspace(floor_lin, 1.0, fade)[:, None]
    return y


def _soft_peak_ceiling(audio: Any, ceiling_dbfs: float = -1.2) -> Any:
    """Guarantee rendered dubstep stems stay strictly below ceiling_dbfs with zero hard clips."""
    import numpy as np

    y = np.asarray(audio, dtype=np.float64)
    if not np.all(np.isfinite(y)):
        y = np.nan_to_num(y, nan=0.0, posinf=0.0, neginf=0.0)
    ceil = float(10.0 ** (ceiling_dbfs / 20.0))
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak <= ceil or peak <= 1e-12:
        return y
    knee = ceil * 0.85
    ax = np.abs(y)
    over = np.maximum(0.0, ax - knee)
    head = max(1e-6, ceil - knee)
    shaped = np.where(ax <= knee, ax, knee + head * (over / (head + over)))
    return np.copysign(shaped, y)


def _find_drop_bar(sections: list[dict[str, Any]] | None, total_bars: int) -> int:
    """Return 0-based bar index where the first drop begins (default min(4, bars // 2))."""
    for sec in sections or []:
        if isinstance(sec, dict) and str(sec.get("role") or "").lower() == "drop":
            sb = section_bars(sec)[0]
            if 1 <= sb < total_bars:
                return sb
    return min(4, max(1, int(total_bars) // 2))


def apply_dubstep_style_to_stems(
    stems_list: list[dict[str, Any]],
    style_key: str,
    bpm: float,
    bars: int,
    sr: int,
    sections: list[dict[str, Any]] | None = None,
    root_midi: int = 44,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Apply a registered dubstep style to rendered Remix Mode stems in-place.

    - Shapes `wobble_bass` through HypnoMix Dubstep DSP (`spec.fx_preset`) and the
      style's tempo-synced rhythmic automation curve.
    - For explicit opt-in `full_drop` styles (`spec.has_riser=True`), mixes a click-free
      4-bar stacked riser + downbeat impact into the `fx` stem and applies a clean
      1.5-beat pause before the drop to drums/bass/pad stems.
    - Enforces audible, finite, peak-safe (<= -1.0 dBFS) output on every modified stem.
    """
    import numpy as np
    import soundfile as sf
    from hypnomix.session import dubstep_fx as DFX

    spec = get_dubstep_style(style_key)
    if spec is None:
        raise ValueError(f"Unknown dubstep style: {style_key!r}")

    bpm_eff = max(40.0, min(240.0, float(bpm)))
    bars_eff = max(1, int(bars))
    drop_bar = _find_drop_bar(sections, bars_eff)
    beat_sec = 60.0 / bpm_eff
    bar_sec = 4.0 * beat_sec
    drop_sec = float(drop_bar) * bar_sec
    riser_start_sec = max(0.0, drop_sec - 4.0 * bar_sec)

    curve = build_style_automation_curve(
        spec.key, bpm=bpm_eff, n_bars=bars_eff, drop_bar=drop_bar
    )
    curve_t = np.array([pt[0] for pt in curve], dtype=np.float64)
    curve_v = np.array([pt[1] for pt in curve], dtype=np.float64)

    modified_roles: list[str] = []
    n_ref = 0
    fx_stem_entry: dict[str, Any] | None = None
    stem_dir_guess: Path | None = Path(str(out_dir)) if out_dir else None

    for st in stems_list:
        if not isinstance(st, dict):
            continue
        role = str(st.get("role") or "").lower()
        p = st.get("path")
        if role == "fx":
            fx_stem_entry = st
        if not p or not Path(str(p)).is_file():
            continue
        if stem_dir_guess is None:
            stem_dir_guess = Path(str(p)).parent

        audio_in, srate = sf.read(str(p), dtype="float64", always_2d=True)
        if audio_in.shape[0] == 0:
            continue
        if audio_in.shape[1] == 1:
            audio_in = np.repeat(audio_in, 2, axis=1)
        n_smp = audio_in.shape[0]
        n_ref = max(n_ref, n_smp)
        changed = False

        if role == "wobble_bass":
            # Shape with HypnoMix Dubstep FX preset + rhythmic automation curve envelope
            wet = DFX.process_dubstep(
                audio_in.astype(np.float32),
                sr=int(srate),
                preset=spec.fx_preset,
                params={"bpm": bpm_eff, "apply_to": "full", "mix": 0.88},
            ).astype(np.float64)
            t_axis = np.arange(n_smp, dtype=np.float64) / float(srate)
            env = np.interp(t_axis, curve_t, curve_v)
            # Keep bass audible throughout while riding the rhythmic contour (0.45..1.0)
            mod_gain = 0.45 + 0.55 * env
            audio_in = wet * mod_gain[:, None]
            changed = True

        if spec.has_riser and spec.predrop_pause_beats > 0.0 and role in (
            "drums",
            "sub_bass",
            "wobble_bass",
            "pad",
        ):
            audio_in = apply_predrop_vacuum(
                audio_in,
                sr=int(srate),
                bpm=bpm_eff,
                drop_sec=drop_sec,
                vac_beats=spec.predrop_pause_beats,
                floor_lin=0.0,
            )
            changed = True

        if changed:
            audio_out = _soft_peak_ceiling(audio_in, ceiling_dbfs=-1.2)
            sf.write(str(p), audio_out.astype(np.float32), int(srate), subtype="PCM_24")
            peak = float(np.max(np.abs(audio_out))) if audio_out.size else 0.0
            st["peak_dbfs"] = round(20.0 * math.log10(max(1e-12, peak)), 2)
            st["dubstep_style"] = spec.key
            modified_roles.append(role)

    # Stacked riser + downbeat impact for explicit full_drop styles
    riser_written = False
    if spec.has_riser and n_ref > 0:
        r_root = max(36, min(55, int(root_midi)))
        r_target = r_root + 14
        sub_hz = max(36.0, min(68.0, 440.0 * (2.0 ** (((r_root - 12) - 69) / 12.0))))
        riser_audio = build_stacked_riser_and_impact(
            n_smp=n_ref,
            sr=int(sr),
            bpm=bpm_eff,
            riser_start_sec=riser_start_sec,
            drop_sec=drop_sec,
            root_midi=r_root,
            target_midi=r_target,
            drop_sub_hz=sub_hz,
            predrop_pause_beats=spec.predrop_pause_beats,
        )
        if fx_stem_entry is not None and fx_stem_entry.get("path") and Path(str(fx_stem_entry["path"])).is_file():
            fx_path = Path(str(fx_stem_entry["path"]))
            fx_cur, fx_sr = sf.read(str(fx_path), dtype="float64", always_2d=True)
            if fx_cur.shape[1] == 1:
                fx_cur = np.repeat(fx_cur, 2, axis=1)
            n_fx = min(fx_cur.shape[0], riser_audio.shape[0])
            fx_mix = fx_cur.copy()
            fx_mix[:n_fx] = fx_cur[:n_fx] * 0.45 + riser_audio[:n_fx] * 0.72
            fx_out = _soft_peak_ceiling(fx_mix, ceiling_dbfs=-1.2)
            sf.write(str(fx_path), fx_out.astype(np.float32), int(fx_sr), subtype="PCM_24")
            peak = float(np.max(np.abs(fx_out))) if fx_out.size else 0.0
            fx_stem_entry["peak_dbfs"] = round(20.0 * math.log10(max(1e-12, peak)), 2)
            fx_stem_entry["dubstep_style"] = spec.key
            fx_stem_entry["has_riser"] = True
            riser_written = True
            if "fx" not in modified_roles:
                modified_roles.append("fx")
        elif stem_dir_guess is not None:
            stem_dir_guess.mkdir(parents=True, exist_ok=True)
            fx_path = stem_dir_guess / "05_risers_fx.wav"
            fx_out = _soft_peak_ceiling(riser_audio * 0.75, ceiling_dbfs=-1.2)
            sf.write(str(fx_path), fx_out.astype(np.float32), int(sr), subtype="PCM_24")
            peak = float(np.max(np.abs(fx_out))) if fx_out.size else 0.0
            stems_list.append({
                "id": "risers_fx",
                "name": "Stacked Riser & Impact",
                "role": "fx",
                "path": str(fx_path),
                "peak_dbfs": round(20.0 * math.log10(max(1e-12, peak)), 2),
                "dubstep_style": spec.key,
                "has_riser": True,
            })
            riser_written = True
            modified_roles.append("fx")

    return {
        "style": spec.key,
        "label": spec.label,
        "category": spec.category,
        "sound_sources": list(spec.sound_sources),
        "drop_bar": drop_bar,
        "drop_sec": round(drop_sec, 4),
        "riser_start_sec": round(riser_start_sec, 4),
        "has_riser": spec.has_riser,
        "riser_written": riser_written,
        "predrop_pause_beats": spec.predrop_pause_beats,
        "automation_points": len(curve),
        "modified_roles": modified_roles,
    }
