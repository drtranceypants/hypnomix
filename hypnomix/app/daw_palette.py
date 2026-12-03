"""Cross-DAW Smart Plugin & Synth Palette Advisor for HypnoMix Studio & Ableton Live.

Scans installed macOS audio plugins (VST3, AU/Components, CLAP), Ableton Live
editions, and local AI audio models (`~/.hypnomix/models/`), then recommends
the best installed signal chain per genre and sound-design role — prioritizing
licensed commercial VSTs when they beat free/stock tools, and recommending
missing free/open-source downloads with direct URLs (never recommending
already-installed plugins).
"""
from __future__ import annotations

import importlib.util
import os
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants: Canonical Genres, Roles, and DAW Target Normalization
# ---------------------------------------------------------------------------

GENRE_IDS: tuple[str, ...] = (
    "dubstep",
    "house",
    "dnb",
    "lofi",
    "synthwave",
    "trap",
    "ambient",
    "rock",
    "alternative",
    "country",
    "jazz",
    "pop",
    "rnb",
    "funk",
    "metal",
    "hiphop",
)

SOUND_ROLES: tuple[str, ...] = (
    "sub_bass",
    "mid_bass",
    "chords_pad",
    "lead_arp",
    "drums",
    "filter_fx",
    "space_fx",
    "sidechain_fx",
    "color_fx",
)

_DAW_TARGET_MAP: dict[str, str] = {
    "ardour": "ardour",
    "studio": "studio",
    "hypnomix": "ardour",
    "hypnomix studio": "ardour",
    "hypnomix daw": "ardour",
    "ableton": "ableton",
    "live": "ableton",
    "ableton live": "ableton",
}


def _normalize_daw_target(daw_target: str | None) -> str:
    if not daw_target:
        return "ardour"
    low = str(daw_target).strip().lower()
    return _DAW_TARGET_MAP.get(low, "ardour")


def _is_ableton_target(daw_target: str) -> bool:
    return _normalize_daw_target(daw_target) == "ableton"


# ---------------------------------------------------------------------------
# Known Plugin Registry (Licensed / Commercial Pro + Free / Open-Source)
# ---------------------------------------------------------------------------
# Ordered so more specific patterns (e.g. `serum_2` before `serum`) match first.

_PLUGIN_SPECS: list[dict[str, Any]] = [
    # --- Licensed / Commercial Pro Synths ---
    {
        "key": "strobe2",
        "name": "Strobe2",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["strobe2", "strobe 2", "strobe_2"],
    },
    {
        "key": "serum_2",
        "name": "Serum 2",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["serum 2", "serum2", "serum_2"],
    },
    {
        "key": "serum",
        "name": "Serum",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["serum"],
    },
    {
        "key": "phase_plant",
        "name": "Phase Plant",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["phase plant", "phaseplant"],
    },
    {
        "key": "pigments",
        "name": "Pigments",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["pigments"],
    },
    {
        "key": "massive_x",
        "name": "Massive X",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["massive x", "massivex"],
    },
    {
        "key": "omnisphere",
        "name": "Omnisphere",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["omnisphere"],
    },
    {
        "key": "equator2",
        "name": "Equator2",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["equator2", "equator 2"],
    },
    # --- Free / Open-Source Band, Acoustic & Classic Instruments / Kits / Amps ---
    {
        "key": "neural_amp_modeler",
        "name": "Neural Amp Modeler (NAM)",
        "tier": "free",
        "licensed": False,
        "category": "fx",
        "patterns": ["neural amp modeler", "neuralampmodeler", "nam"],
    },
    {
        "key": "avl_drumkits",
        "name": "AVL Drumkits",
        "tier": "free",
        "licensed": False,
        "category": "drums",
        "patterns": ["avl drumkits", "avldrumkits", "black pearl", "red zeppelin", "blonde bop"],
    },
    {
        "key": "mt_power_drumkit",
        "name": "MT Power Drum Kit 2",
        "tier": "free",
        "licensed": False,
        "category": "drums",
        "patterns": ["mt power drum", "mt-powerdrumkit", "mtpowerdrumkit"],
    },
    {
        "key": "ample_bass_p_lite",
        "name": "Ample Bass P Lite II",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["ample bass p", "abpl", "amplebass"],
    },
    {
        "key": "ample_guitar_m_lite",
        "name": "Ample Guitar M Lite II",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["ample guitar m", "agml", "ampleguitar"],
    },
    {
        "key": "decent_sampler",
        "name": "Decent Sampler",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["decent sampler", "decentsampler"],
    },
    {
        "key": "dexed",
        "name": "Dexed",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["dexed"],
    },
    {
        "key": "dragonfly_reverb",
        "name": "Dragonfly Reverb",
        "tier": "free",
        "licensed": False,
        "category": "fx",
        "patterns": ["dragonfly room", "dragonfly hall", "dragonfly plate", "dragonfly reverb"],
    },
    {
        "key": "diva",
        "name": "Diva",
        "tier": "licensed",
        "licensed": True,
        "category": "synth",
        "patterns": ["diva"],
    },
    # --- Licensed / Commercial Pro Drums ---
    {
        "key": "roli_studio_drums",
        "name": "ROLI Studio Drums",
        "tier": "licensed",
        "licensed": True,
        "category": "drums",
        "patterns": ["roli studio drums"],
    },
    {
        "key": "bloom_drum_percussion",
        "name": "Bloom Drum Percussion",
        "tier": "licensed",
        "licensed": True,
        "category": "drums",
        "patterns": ["bloom drum percussion"],
    },
    # --- Licensed / Commercial Pro FX ---
    {
        "key": "shaperbox",
        "name": "ShaperBox",
        "tier": "licensed",
        "licensed": True,
        "category": "sidechain_fx",
        "patterns": ["shaperbox", "shaper box"],
    },
    {
        "key": "lfotool",
        "name": "LFOTool",
        "tier": "licensed",
        "licensed": True,
        "category": "sidechain_fx",
        "patterns": ["lfotool", "lfo tool"],
    },
    {
        "key": "kickstart",
        "name": "Kickstart",
        "tier": "licensed",
        "licensed": True,
        "category": "sidechain_fx",
        "patterns": ["kickstart"],
    },
    {
        "key": "fabfilter_pro_q",
        "name": "FabFilter Pro-Q",
        "tier": "licensed",
        "licensed": True,
        "category": "filter_fx",
        "patterns": ["fabfilter pro-q", "pro-q 3", "pro-q 4", "pro-q"],
    },
    {
        "key": "fabfilter_volcano",
        "name": "FabFilter Volcano",
        "tier": "licensed",
        "licensed": True,
        "category": "filter_fx",
        "patterns": ["fabfilter volcano", "volcano 3", "volcano 2", "volcano"],
    },
    {
        "key": "valhalla_vintage_verb",
        "name": "ValhallaVintageVerb",
        "tier": "licensed",
        "licensed": True,
        "category": "space_fx",
        "patterns": ["valhallavintageverb", "valhalla vintage verb", "vintageverb"],
    },
    {
        "key": "valhalla_shimmer",
        "name": "ValhallaShimmer",
        "tier": "licensed",
        "licensed": True,
        "category": "space_fx",
        "patterns": ["valhallashimmer", "valhalla shimmer"],
    },
    {
        "key": "neoverb",
        "name": "Neoverb",
        "tier": "licensed",
        "licensed": True,
        "category": "space_fx",
        "patterns": ["neoverb", "izneoverb"],
    },
    {
        "key": "bassrift",
        "name": "BassRift",
        "tier": "licensed",
        "licensed": True,
        "category": "bass_fx",
        "patterns": ["bassrift", "bass rift"],
    },
    {
        "key": "bass_xxl",
        "name": "Bass XXL",
        "tier": "licensed",
        "licensed": True,
        "category": "bass_fx",
        "patterns": ["bass xxl", "bassxxl"],
    },
    {
        "key": "bassroom",
        "name": "BASSROOM",
        "tier": "licensed",
        "licensed": True,
        "category": "bass_fx",
        "patterns": ["bassroom"],
    },
    {
        "key": "neutron_5",
        "name": "Neutron 5",
        "tier": "licensed",
        "licensed": True,
        "category": "dynamics",
        "patterns": ["neutron 5", "neutron5", "izneutron5"],
    },
    {
        "key": "ozone_12",
        "name": "Ozone 12",
        "tier": "licensed",
        "licensed": True,
        "category": "mastering",
        "patterns": ["ozone 12", "ozone12", "izozone12"],
    },
    {
        "key": "rc_20",
        "name": "RC-20",
        "tier": "licensed",
        "licensed": True,
        "category": "color_fx",
        "patterns": ["rc-20", "rc20", "retro color"],
    },
    {
        "key": "decapitator",
        "name": "Decapitator",
        "tier": "licensed",
        "licensed": True,
        "category": "color_fx",
        "patterns": ["decapitator"],
    },
    {
        "key": "plasma",
        "name": "Plasma",
        "tier": "licensed",
        "licensed": True,
        "category": "color_fx",
        "patterns": ["plasma", "izplasma"],
    },
    {
        "key": "fuser",
        "name": "FUSER",
        "tier": "licensed",
        "licensed": True,
        "category": "dynamics",
        "patterns": ["fuser"],
    },
    # --- Free / Open-Source Synths & Drums ---
    {
        "key": "vital",
        "name": "Vital",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["vital"],
    },
    {
        "key": "surge_xt",
        "name": "Surge XT",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["surge xt", "surgext"],
        "exclude": ["effects"],
    },
    {
        "key": "dexed",
        "name": "Dexed",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["dexed"],
    },
    {
        "key": "ob_xd",
        "name": "OB-Xd",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["ob-xd", "obxd"],
    },
    {
        "key": "six_sines",
        "name": "Six Sines",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["six sines", "sixsines"],
    },
    {
        "key": "cardinal_synth",
        "name": "CardinalSynth",
        "tier": "free",
        "licensed": False,
        "category": "synth",
        "patterns": ["cardinalsynth", "cardinal synth"],
    },
    {
        "key": "chow_kick",
        "name": "ChowKick",
        "tier": "free",
        "licensed": False,
        "category": "drums",
        "patterns": ["chowkick", "chow kick"],
    },
    # --- Free / Open-Source FX ---
    {
        "key": "starlight_shimmer",
        "name": "Starlight Shimmer",
        "tier": "free",
        "licensed": False,
        "category": "space_fx",
        "patterns": ["starlight shimmer", "chaos audio: starlight", "starlight"],
    },
    {
        "key": "valhalla_supermassive",
        "name": "ValhallaSupermassive",
        "tier": "free",
        "licensed": False,
        "category": "space_fx",
        "patterns": ["valhallasupermassive", "valhalla supermassive"],
    },
    {
        "key": "valhalla_freq_echo",
        "name": "ValhallaFreqEcho",
        "tier": "free",
        "licensed": False,
        "category": "space_fx",
        "patterns": ["valhallafreqecho", "valhalla freq echo", "freqecho"],
    },
    {
        "key": "valhalla_space_modulator",
        "name": "ValhallaSpaceModulator",
        "tier": "free",
        "licensed": False,
        "category": "color_fx",
        "patterns": ["valhallaspacemodulator", "valhalla space modulator"],
    },
    {
        "key": "filt_r",
        "name": "FILT-R",
        "tier": "free",
        "licensed": False,
        "category": "filter_fx",
        "patterns": ["filt-r", "filtr"],
    },
    {
        "key": "gate_12",
        "name": "GATE-12",
        "tier": "free",
        "licensed": False,
        "category": "sidechain_fx",
        "patterns": ["gate-12", "gate12"],
    },
    {
        "key": "time_12",
        "name": "TIME-12",
        "tier": "free",
        "licensed": False,
        "category": "filter_fx",
        "patterns": ["time-12", "time12"],
    },
    {
        "key": "reev_r",
        "name": "REEV-R",
        "tier": "free",
        "licensed": False,
        "category": "space_fx",
        "patterns": ["reev-r", "reevr"],
    },
    {
        "key": "chow_tape_model",
        "name": "CHOWTapeModel",
        "tier": "free",
        "licensed": False,
        "category": "color_fx",
        "patterns": ["chowtapemodel", "chow tape model", "chowtape"],
    },
    {
        "key": "ott",
        "name": "OTT",
        "tier": "free",
        "licensed": False,
        "category": "color_fx",
        "patterns": ["ott"],
        "exact_stem": True,
    },
    {
        "key": "vinyl",
        "name": "Vinyl",
        "tier": "free",
        "licensed": False,
        "category": "color_fx",
        "patterns": ["vinyl", "izvinyl"],
    },
    {
        "key": "wolf_shaper",
        "name": "wolf-shaper",
        "tier": "free",
        "licensed": False,
        "category": "color_fx",
        "patterns": ["wolf-shaper", "wolfshaper"],
    },
]

_PLUGIN_DISPLAY_NAMES: dict[str, str] = {
    spec["key"]: spec["name"] for spec in _PLUGIN_SPECS
}
_PLUGIN_DISPLAY_NAMES.update({
    "ableton_live_suite": "Ableton Live 12 Suite",
    # Ableton Live Suite native devices
    "ableton_wavetable": "Ableton Wavetable",
    "ableton_operator": "Ableton Operator",
    "ableton_drift": "Ableton Drift",
    "ableton_drum_rack": "Ableton Drum Rack",
    "ableton_auto_filter": "Ableton Auto Filter",
    "ableton_hybrid_reverb": "Ableton Hybrid Reverb",
    "ableton_roar": "Ableton Roar",
    "ableton_compressor_sc": "Ableton Compressor (Sidechain)",
    # HypnoMix Studio / Ardour universal stock fallbacks
    "stock_sub_synth": "HypnoMix Stock Sub Synth",
    "stock_bass_synth": "HypnoMix Stock Wavetable Synth",
    "stock_pad_synth": "HypnoMix Stock Pad Synth",
    "stock_lead_synth": "HypnoMix Stock Lead Synth",
    "stock_drum_kit": "HypnoMix Stock Drum Kit (SF2)",
    "stock_filter": "HypnoMix Stock Filter / EQ",
    "stock_reverb": "HypnoMix Stock Reverb",
    "stock_sidechain": "HypnoMix Stock Sidechain Compressor",
    "stock_saturator": "HypnoMix Stock Saturator / Comp",
})

_ABLETON_DEVICE_KEYS: frozenset[str] = frozenset({
    "ableton_wavetable",
    "ableton_operator",
    "ableton_drift",
    "ableton_drum_rack",
    "ableton_auto_filter",
    "ableton_hybrid_reverb",
    "ableton_roar",
    "ableton_compressor_sc",
})

_STOCK_FALLBACK_KEYS: frozenset[str] = frozenset({
    "stock_sub_synth",
    "stock_bass_synth",
    "stock_pad_synth",
    "stock_lead_synth",
    "stock_drum_kit",
    "stock_filter",
    "stock_reverb",
    "stock_sidechain",
    "stock_saturator",
})

# ---------------------------------------------------------------------------
# Local AI Audio Model Specs (`~/.hypnomix/models/`)
# ---------------------------------------------------------------------------

_AI_MODEL_SPECS: list[dict[str, Any]] = [
    {
        "id": "ace_step_1_5",
        "name": "ACE-Step 1.5",
        "dirs": ["ace-step-1.5", "ace-step"],
        "pkg": "acestep",
        "role": "Full-stem audio accompaniment & remix conditioning",
    },
    {
        "id": "tangoflux",
        "name": "TangoFlux",
        "dirs": ["tangoflux", "tango-flux"],
        "pkg": "tangoflux",
        "role": "Fast local risers, impacts, sweeps & dubstep FX generation",
    },
    {
        "id": "stable_audio_open",
        "name": "Stable Audio Open",
        "dirs": ["stable-audio", "stable-audio-open"],
        "pkg": "stable_audio_tools",
        "role": "Atmospheric textures, soundscapes & rhythmic loops",
    },
    {
        "id": "musicgen_melody",
        "name": "MusicGen-Melody",
        "dirs": ["musicgen", "musicgen-melody"],
        "pkg": "audiocraft",
        "role": "Melody-conditioned audio accompaniment",
    },
]

# ---------------------------------------------------------------------------
# 2. FREE_PLUGIN_CATALOG — Curated Free / Open-Source Recommendations
# ---------------------------------------------------------------------------

FREE_PLUGIN_CATALOG: dict[str, dict[str, Any]] = {
    "vital": {
        "id": "vital",
        "name": "Vital",
        "license": "Freeware (GPL-3.0 engine)",
        "url": "https://vital.audio/",
        "roles": ["mid_bass", "sub_bass", "chords_pad", "lead_arp"],
        "genres": ["dubstep", "house", "dnb", "synthwave", "trap", "ambient"],
        "why": (
            "Visual spectral-warping wavetable synth rivaling Serum for wobble basses, "
            "supersaw stacks, and modern EDM leads."
        ),
    },
    "surge_xt": {
        "id": "surge_xt",
        "name": "Surge XT",
        "license": "GPL-3.0",
        "url": "https://surge-synthesizer.github.io/",
        "roles": ["sub_bass", "mid_bass", "chords_pad", "lead_arp"],
        "genres": ["dubstep", "house", "dnb", "lofi", "synthwave", "trap", "ambient"],
        "why": (
            "Open-source hybrid synth with 12 oscillator engines, dual filters, and deep "
            "modulation for clean subs, Reeses, and lush pads."
        ),
    },
    "starlight_shimmer": {
        "id": "starlight_shimmer",
        "name": "Starlight Shimmer",
        "license": "Freeware",
        "url": "https://chaosaudio.com/products/starlight",
        "roles": ["space_fx"],
        "genres": ["dubstep", "ambient", "synthwave", "dnb", "lofi"],
        "why": (
            "Chaos Audio Night Sky shimmer reverb plugin for octave-lifted ethereal "
            "pads, melodic dubstep breakdowns, and lush ambient swells."
        ),
    },
    "valhalla_supermassive": {
        "id": "valhalla_supermassive",
        "name": "ValhallaSupermassive",
        "license": "Freeware",
        "url": "https://valhalladsp.com/shop/reverb/valhalla-supermassive/",
        "roles": ["space_fx"],
        "genres": ["dubstep", "house", "dnb", "lofi", "synthwave", "trap", "ambient"],
        "why": (
            "Industry-standard massive modulated reverb & delay for buildup washouts, "
            "shimmering dubstep pads, and ambient tails."
        ),
    },
    "valhalla_freq_echo": {
        "id": "valhalla_freq_echo",
        "name": "ValhallaFreqEcho",
        "license": "Freeware",
        "url": "https://valhalladsp.com/shop/delay/valhalla-freq-echo/",
        "roles": ["space_fx", "color_fx"],
        "genres": ["dubstep", "dnb", "ambient", "lofi"],
        "why": (
            "Bode frequency-shifter + analog echo ideal for dub delays, psychedelic "
            "buildup risers, and dark ear-candy throws."
        ),
    },
    "valhalla_space_modulator": {
        "id": "valhalla_space_modulator",
        "name": "ValhallaSpaceModulator",
        "license": "Freeware",
        "url": "https://valhalladsp.com/shop/modulation/valhalla-space-modulator/",
        "roles": ["color_fx", "space_fx"],
        "genres": ["dubstep", "synthwave", "ambient", "dnb"],
        "why": (
            "Through-zero flanger and detuned chorus that widens mid-basses, pads, and "
            "riser sweeps without phase mud."
        ),
    },
    "filt_r": {
        "id": "filt_r",
        "name": "FILT-R",
        "license": "GPL-3.0",
        "url": "https://github.com/tiagolr/filtr",
        "roles": ["filter_fx"],
        "genres": ["dubstep", "house", "dnb", "synthwave", "trap", "ambient"],
        "why": (
            "Tempo-synced LFO/MSEG filter shaper built for rhythmic wobble sweeps, "
            "house filter rides, and buildup risers."
        ),
    },
    "gate_12": {
        "id": "gate_12",
        "name": "GATE-12",
        "license": "GPL-3.0",
        "url": "https://github.com/tiagolr/gate12",
        "roles": ["sidechain_fx"],
        "genres": ["dubstep", "house", "dnb", "synthwave", "trap"],
        "why": (
            "Curve-based volume shaper (LFOTool/ShaperBox alternative) for surgical "
            "kick/snare sidechain pumping and trance gating."
        ),
    },
    "chow_tape_model": {
        "id": "chow_tape_model",
        "name": "CHOWTapeModel",
        "license": "GPL-3.0",
        "url": "https://chowdsp.com/products.html#tape",
        "roles": ["color_fx"],
        "genres": ["lofi", "synthwave", "house", "ambient", "trap"],
        "why": (
            "Physical-modeling analog tape saturation with wow/flutter, hiss, and "
            "warm low-end glue."
        ),
    },
    "dexed": {
        "id": "dexed",
        "name": "Dexed",
        "license": "GPL-3.0",
        "url": "https://asb2m10.github.io/dexed/",
        "roles": ["lead_arp", "chords_pad", "mid_bass"],
        "genres": ["lofi", "synthwave", "house", "ambient", "dnb"],
        "why": (
            "Cycle-accurate 6-operator FM synth (DX7) for electric pianos, glassy bells, "
            "and punchy house/synthwave FM bass."
        ),
    },
    "ob_xd": {
        "id": "ob_xd",
        "name": "OB-Xd",
        "license": "GPL-3.0",
        "url": "https://www.discodsp.com/obxd/",
        "roles": ["chords_pad", "lead_arp", "mid_bass"],
        "genres": ["synthwave", "house", "ambient", "lofi"],
        "why": (
            "Lush Oberheim-style analog polysynth for wide 80s brass pads, retro arps, "
            "and warm analog basslines."
        ),
    },
    "ott": {
        "id": "ott",
        "name": "OTT",
        "license": "Freeware",
        "url": "https://xferrecords.com/freeware",
        "roles": ["color_fx"],
        "genres": ["dubstep", "dnb", "house", "trap"],
        "why": (
            "Xfer's iconic multiband upward/downward compressor — essential at 15–35% "
            "depth for glossy dubstep mid-bass and supersaw presence."
        ),
    },
    "vinyl": {
        "id": "vinyl",
        "name": "Vinyl",
        "license": "Freeware",
        "url": "https://www.izotope.com/en/products/vinyl.html",
        "roles": ["color_fx"],
        "genres": ["lofi", "ambient", "trap"],
        "why": (
            "Instant lo-fi dust, mechanical warp, and year-band filtering for dusty "
            "beats and nostalgic intros."
        ),
    },
    "chow_kick": {
        "id": "chow_kick",
        "name": "ChowKick",
        "license": "BSD-3-Clause",
        "url": "https://chowdsp.com/products.html#kick",
        "roles": ["drums", "sub_bass"],
        "genres": ["dubstep", "house", "dnb", "trap", "synthwave"],
        "why": (
            "Physical-modeling kick & 808 sub synthesizer with resonant filter decay "
            "for tuned, punchy low-end hits."
        ),
    },
    "wolf_shaper": {
        "id": "wolf_shaper",
        "name": "wolf-shaper",
        "license": "GPL-3.0",
        "url": "https://github.com/wolf-plugins/wolf-shaper",
        "roles": ["color_fx"],
        "genres": ["dubstep", "dnb", "trap", "rock", "metal", "hiphop"],
        "why": (
            "Spline-curve waveshaper for aggressive mid-bass harmonic grit and "
            "controlled sub saturation."
        ),
    },
    "neural_amp_modeler": {
        "id": "neural_amp_modeler",
        "name": "Neural Amp Modeler (NAM)",
        "license": "MIT",
        "url": "https://www.neuralampmodeler.com/",
        "roles": ["color_fx"],
        "genres": ["rock", "alternative", "metal", "country", "funk"],
        "why": (
            "Open-source neural guitar & bass amplifier modeler delivering studio-grade "
            "tube crunch, clean Fender twang, and high-gain metal tone."
        ),
    },
    "avl_drumkits": {
        "id": "avl_drumkits",
        "name": "AVL Drumkits",
        "license": "GPL-2.0",
        "url": "https://x42-plugins.com/x42/x42-avldrumkits",
        "roles": ["drums"],
        "genres": ["rock", "alternative", "country", "jazz", "funk", "metal", "hiphop", "pop"],
        "why": (
            "Open-source multi-sampled acoustic drum kits (Black Pearl Rock, Red Zeppelin, "
            "Blonde Bop Jazz) for authentic live band drum tracks."
        ),
    },
    "mt_power_drumkit": {
        "id": "mt_power_drumkit",
        "name": "MT Power Drum Kit 2",
        "license": "Freeware",
        "url": "https://www.powerdrumkit.com/",
        "roles": ["drums"],
        "genres": ["rock", "alternative", "country", "metal", "pop"],
        "why": (
            "Free punchy acoustic rock/pop/country drum kit VST3/AU with built-in "
            "mix-ready compression and groove library."
        ),
    },
    "ample_bass_p_lite": {
        "id": "ample_bass_p_lite",
        "name": "Ample Bass P Lite II",
        "license": "Freeware",
        "url": "https://www.amplesound.net/en/pro-pd.asp?id=19",
        "roles": ["sub_bass", "mid_bass"],
        "genres": ["rock", "alternative", "country", "jazz", "funk", "pop", "rnb", "metal"],
        "why": (
            "Free realistic Fender Precision electric bass instrument for authentic "
            "rock, indie, country, funk, pop, and R&B basslines."
        ),
    },
    "ample_guitar_m_lite": {
        "id": "ample_guitar_m_lite",
        "name": "Ample Guitar M Lite II",
        "license": "Freeware",
        "url": "https://www.amplesound.net/en/pro-pd.asp?id=7",
        "roles": ["chords_pad", "lead_arp"],
        "genres": ["country", "alternative", "rock", "pop"],
        "why": (
            "Free realistic Martin D-41 acoustic guitar instrument for country, "
            "alternative, folk-rock, and acoustic pop strumming & picking."
        ),
    },
    "decent_sampler": {
        "id": "decent_sampler",
        "name": "Decent Sampler",
        "license": "Freeware",
        "url": "https://www.decentsamples.com/product/decent-sampler-plugin/",
        "roles": ["chords_pad", "sub_bass", "lead_arp"],
        "genres": ["jazz", "country", "rnb", "lofi", "ambient", "alternative", "pop"],
        "why": (
            "Free sample player unlocking thousands of free acoustic pianos, upright "
            "jazz basses, pedal steel guitars, Rhodes EPs, and strings on Pianobook."
        ),
    },
    "dexed": {
        "id": "dexed",
        "name": "Dexed",
        "license": "GPL-3.0",
        "url": "https://asb2m10.github.io/dexed/",
        "roles": ["chords_pad", "lead_arp"],
        "genres": ["jazz", "rnb", "pop", "funk", "synthwave", "hiphop"],
        "why": (
            "Open-source Yamaha DX7 FM synthesizer for classic electric pianos, "
            "funk clavinets, neo-soul Rhodes, and 80s pop/synthwave bells."
        ),
    },
    "dragonfly_reverb": {
        "id": "dragonfly_reverb",
        "name": "Dragonfly Reverb",
        "license": "GPL-3.0",
        "url": "https://michaelwillis.github.io/dragonfly-reverb/",
        "roles": ["space_fx"],
        "genres": ["rock", "country", "jazz", "alternative", "rnb", "funk", "pop", "ambient"],
        "why": (
            "Open-source Room, Hall, and Plate reverb suite for natural acoustic drum "
            "rooms, jazz clubs, Nashville vocal plates, and concert halls."
        ),
    },
}

# ---------------------------------------------------------------------------
# 3. GENRE_ROLE_RANKINGS — Ordered (plugin_key, tier, why, preset_hint)
#    for ALL 7 genres x ALL 9 sound-design roles.
# ---------------------------------------------------------------------------

GENRE_ROLE_RANKINGS: dict[str, dict[str, list[tuple[str, str, str, str]]]] = {
    "dubstep": {
        "sub_bass": [
            (
                "serum_2",
                "licensed",
                "Phase-locked sine/triangle sub oscillator with clean glide and zero phase drift",
                "Init Sine Sub, Mono Legato 35ms, Direct Out",
            ),
            (
                "serum",
                "licensed",
                "Industry-standard phase-locked mono sub with clean saturation",
                "Sine Sub + Soft Clip 10%, Mono Legato",
            ),
            (
                "strobe2",
                "licensed",
                "FXpansion/ROLI MPE analog-modeled synth delivers massive warm sub-bass with expressive per-note MPE glide",
                "Strobe2 Sub Osc + Clean Lowpass 110Hz, MPE Lower Zone ±48st",
            ),
            (
                "ableton_operator",
                "stock",
                "Ableton Live Suite FM synth excels at pure phase-locked sub-bass with subtle 2nd harmonic warmth",
                "Operator Pure Sine Sub + 8% Osc B 2nd Harmonic, Glide 40ms",
            ),
            (
                "vital",
                "free",
                "Clean phase-locked sine sub with subtle harmonic bend for speaker translation",
                "Init Sine + 15% Soft Clip, Mono Legato",
            ),
            (
                "surge_xt",
                "free",
                "Rock-solid classic sine/triangle sub with zero-latency portamento",
                "Classic Sine Sub, Mono Fingered Portamento 35ms",
            ),
            (
                "bass_xxl",
                "licensed",
                "Generates phase-locked sub harmonics with tight mono low-end weight below 90 Hz",
                "Clean Mono Sub +18% Drive, 60 Hz focus",
            ),
            (
                "chow_kick",
                "free",
                "Tuned resonant sub-kick generator for sustained sub-bass drops",
                "Long Decay Tuned Sub, 45–65 Hz",
            ),
            (
                "stock_sub_synth",
                "stock",
                "Built-in mono sine sub fallback",
                "Pure Sine Sub, Low-Pass 110 Hz, Mono",
            ),
        ],
        "mid_bass": [
            (
                "bassrift",
                "licensed",
                "Dedicated mono-sub / wide-mid bass splitter that keeps <110 Hz mono while widening & driving dubstep wobbles",
                "Melodic Reese Split: Crossover 115 Hz, Wide Mid Drive",
            ),
            (
                "serum_2",
                "licensed",
                "Flagship spectral/wavetable morphing and FM wobble engine for pro dubstep drops",
                "Melodic Reese / Neuro Wobble, HPF 110 Hz, LFO1->Cutoff",
            ),
            (
                "serum",
                "licensed",
                "Benchmark wavetable synth for articulated dubstep growls and liquid Reeses",
                "Detuned Reese Saw + FM-B Wobble, HPF 110 Hz",
            ),
            (
                "phase_plant",
                "licensed",
                "Modular multi-lane bass architecture with per-band distortion and snapins",
                "Dual-Layer Reese + Disperser Mid-Bass, HPF 110 Hz",
            ),
            (
                "ableton_wavetable",
                "stock",
                "Ableton Live Suite Wavetable with Unison Shimmer and Roar drive delivers rich melodic wobbles",
                "Wavetable Reese 5-Voice Unison + LFO 1/4 Filter Sweep",
            ),
            (
                "vital",
                "free",
                "Spectral wavetable warp and visual LFO modulation rivaling commercial bass synths",
                "Liquid Reese 7-Voice Detune, HPF 110 Hz, LFO 1/4->Filter",
            ),
            (
                "surge_xt",
                "free",
                "Dual-filter modern/wavetable engine with gritty saturation for thick Reese mid-bass",
                "Wavetable Reese + 24dB LP LFO Sweep, HPF 110 Hz",
            ),
            (
                "stock_bass_synth",
                "stock",
                "Built-in mid-bass synth fallback",
                "Detuned Saw Mid-Bass, HPF 110 Hz",
            ),
        ],
        "chords_pad": [
            (
                "equator2",
                "licensed",
                "Expressive MPE hybrid wavetable + sampler engine producing cinematic, evolving dubstep pads that surpass free synths",
                "Cinematic Lush Swell Pad, Slow Attack 120ms, Stereo Spread",
            ),
            (
                "omnisphere",
                "licensed",
                "Deep acoustic-hybrid pad library for atmospheric melodic dubstep breakdowns",
                "Warm Granular Atmosphere Pad, LP 4.5 kHz",
            ),
            (
                "pigments",
                "licensed",
                "Granular + wavetable dual engine ideal for shimmering future-bass/melodic pads",
                "Granular Supersaw Swell, 7-Voice Unison",
            ),
            (
                "ableton_wavetable",
                "stock",
                "Ableton Live Suite Wavetable produces wide, silky supersaw and evolving pad stacks natively",
                "Wavetable Atmospheric Pad, Shimmer Unison 35%, Slow Filter Env",
            ),
            (
                "vital",
                "free",
                "Lush 9-voice supersaw and harmonic pad stacks with smooth envelope shaping",
                "Melodic Supersaw Pad, 7-Voice 18% Detune, HPF 180 Hz",
            ),
            (
                "surge_xt",
                "free",
                "Warm dual-scene unison pad engine for wide open-voiced chords",
                "Lush Atmospheric Unison Pad, Ensemble Chorus",
            ),
            (
                "ob_xd",
                "free",
                "Warm Oberheim-style analog poly chords for emotional breakdowns",
                "Warm Poly Swell, Spread 65%",
            ),
            (
                "stock_pad_synth",
                "stock",
                "Built-in polyphonic pad fallback",
                "Warm Saw Pad, Attack 80ms, Release 600ms",
            ),
        ],
        "lead_arp": [
            (
                "serum_2",
                "licensed",
                "Crisp high-definition wavetable & pluck leads that cut cleanly over dense dubstep drops",
                "Melodic Pluck Arp, Short Decay 180ms + Dotted-8th Delay",
            ),
            (
                "pigments",
                "licensed",
                "Expressive harmonic + FM plucks and sparkling top-line arps",
                "Crystal Bell Pluck Arp, Stereo Ping-Pong",
            ),
            (
                "equator2",
                "licensed",
                "Rich acoustic-electronic hybrid plucks and expressive lead melodies",
                "Hybrid Glass Pluck, Velocity->Filter",
            ),
            (
                "ableton_wavetable",
                "stock",
                "Ableton Live Suite Wavetable cuts through dense drops with crisp unison plucks",
                "Bright Pluck Lead, Unison Classic 20%, Ping-Pong Delay",
            ),
            (
                "vital",
                "free",
                "Sharp modern EDM plucks and sparkling arpeggios",
                "Melodic Pluck Lead, Fast Filter Env + Chorus",
            ),
            (
                "surge_xt",
                "free",
                "Versatile FM/wavetable plucks and soaring synth leads",
                "Bright FM Pluck Arp, Stereo Spread",
            ),
            (
                "dexed",
                "free",
                "Glassy 6-op FM bells and shimmering counter-melodies",
                "Glassy FM Bell Pluck",
            ),
            (
                "stock_lead_synth",
                "stock",
                "Built-in lead/arp synth fallback",
                "Bright Pluck Lead, 1/8th Arp",
            ),
        ],
        "drums": [
            (
                "neutron_5",
                "licensed",
                "Surgical multiband transient shaping and unmasking gives half-time dubstep kicks & snares stadium punch",
                "Transient Shaper +3dB Attack on Kick/Snare + Unmask vs Bass",
            ),
            (
                "roli_studio_drums",
                "licensed",
                "Layered electronic drum kits with built-in macro shaping for punchy half-time grooves",
                "Punchy Half-Time Electronic Kit, Layered Snare Beat 3",
            ),
            (
                "ableton_drum_rack",
                "stock",
                "Ableton Live Suite Drum Rack with Drum Buss delivers instant tight half-time dubstep punch",
                "140 BPM Half-Time Kit + Drum Buss Crunch 18%",
            ),
            (
                "chow_kick",
                "free",
                "Tuned physical-modeling kick synthesis for deep, clean 140 BPM drop kicks",
                "Punchy Dubstep Kick, 52 Hz Fundamental, Tight Tail",
            ),
            (
                "stock_drum_kit",
                "stock",
                "Built-in GeneralUser GS / SF2 Drum Kit for reliable multi-piece MIDI drums",
                "Standard Punchy Kit (Channel 10), Snare Layered Beat 3",
            ),
        ],
        "filter_fx": [
            (
                "fabfilter_volcano",
                "licensed",
                "Zero-latency analog-modeled multi-filter with drag-and-drop LFOs for silky sweeps",
                "24dB Clean LP Sweep 180 Hz->2.4 kHz, 15% Resonance",
            ),
            (
                "fabfilter_pro_q",
                "licensed",
                "Dynamic surgical EQ and smooth linear-phase high-pass sweeps on buildup buses",
                "Dynamic HPF Sweep + 110 Hz Bass Split",
            ),
            (
                "ableton_auto_filter",
                "stock",
                "Ableton Live Suite Auto Filter with OSR/MS2 drive delivers iconic dubstep sweep character",
                "Auto Filter MS2 LP, 180 Hz->2.4 kHz Buildup Automation",
            ),
            (
                "filt_r",
                "free",
                "Curve-driven LFO/MSEG filter shaper purpose-built for synced dubstep sweeps & wobbles",
                "Synced LP/BP Sweep, 180 Hz->2400 Hz Buildup Ramp",
            ),
            (
                "time_12",
                "free",
                "Tempo-synced time/stutter modulation for pre-drop glitch fills",
                "Pre-Drop 1/16 Stutter Ramp",
            ),
            (
                "stock_filter",
                "stock",
                "Built-in resonant filter / EQ sweep fallback",
                "24dB Low-Pass Sweep 180 Hz->2400 Hz",
            ),
        ],
        "space_fx": [
            (
                "valhalla_shimmer",
                "licensed",
                "Pitch-shifted ethereal shimmer reverb for massive melodic dubstep breakdown washes",
                "Big Stereo Shimmer +12st, 6s Decay, Hard-Cut on Drop",
            ),
            (
                "valhalla_vintage_verb",
                "licensed",
                "Lush 1980s/Now concert halls with clean low-cut that sit behind dense drops",
                "Concert Hall 3.8s, Low-Cut 250 Hz, 28% Mix",
            ),
            (
                "ableton_hybrid_reverb",
                "stock",
                "Ableton Live Suite Hybrid Reverb blends convolution + shimmer algorithm for pro washouts",
                "Hybrid Reverb Shimmer Mode, 5.5s Decay, Send 0.05->0.72->0.0",
            ),
            (
                "starlight_shimmer",
                "free",
                "Chaos Audio Night Sky shimmer reverb for ethereal octave-lifted melodic dubstep pads & breakdown swells",
                "Night Sky Shimmer, Warm Tail, 32% Mix -> Hard-Cut 0% on Drop",
            ),
            (
                "valhalla_supermassive",
                "free",
                "Benchmark massive modulated reverb for dubstep buildup washouts and pad space",
                "Scorpio / Gemini Mode, 72% Wash Buildup -> Hard-Cut 0% Drop",
            ),
            (
                "neoverb",
                "licensed",
                "Intelligent unmasking reverb keeps atmospheric tails clear of vocal and bass",
                "Smooth Hall + Unmask Vocal, Low-Cut 220 Hz",
            ),
            (
                "valhalla_freq_echo",
                "free",
                "Frequency-shifted dub echo for atmospheric throws and riser tails",
                "Dotted-8th Echo, Subtle +4 Hz Shift",
            ),
            (
                "reev_r",
                "free",
                "Convolution reverb with envelope shaping for clean rhythmic spaces",
                "Wide Hall IR, Pre-Delay 25ms",
            ),
            (
                "stock_reverb",
                "stock",
                "Built-in stereo reverb fallback",
                "Large Hall 4.0s, HPF 240 Hz",
            ),
        ],
        "sidechain_fx": [
            (
                "shaperbox",
                "licensed",
                "Multiband curve-based sidechain ducks sub cleanly while keeping upper pad shimmer intact",
                "Multiband Duck -10 dB on Kick (Beat 1) & Snare (Beat 3)",
            ),
            (
                "lfotool",
                "licensed",
                "Sample-accurate MIDI-triggered volume curve for tight half-time EDM pumping",
                "Half-Time Kick/Snare Duck Curve, 75% Depth",
            ),
            (
                "kickstart",
                "licensed",
                "Instant punchy sidechain ducking curves with clean bass-band transparency",
                "Tight EDM Pump, Band-Split 140 Hz",
            ),
            (
                "ableton_compressor_sc",
                "stock",
                "Ableton Live Compressor sidechained to Drum Rack Kick/Snare for tight native ducking",
                "Sidechain Kick/Snare, Ratio 6:1, Attack 0.5ms, Release 95ms",
            ),
            (
                "gate_12",
                "free",
                "Precision curve-based volume shaper delivering LFOTool-grade sidechain pump for free",
                "1/2-Bar Duck Curve (-10 dB on Beat 1 & Beat 3)",
            ),
            (
                "stock_sidechain",
                "stock",
                "Built-in sidechain compressor fallback",
                "Sidechain -10 dB, Fast Attack 1ms, Release 100ms",
            ),
        ],
        "color_fx": [
            (
                "decapitator",
                "licensed",
                "Analog saturation that adds aggressive harmonic bite to dubstep mid-bass and drums",
                "Style E Punish Off, Drive 3.5, Tone +1, Mix 35%",
            ),
            (
                "ableton_roar",
                "stock",
                "Ableton Live 12 Suite multiband saturation & feedback processor tailor-made for bass grit",
                "Roar Multiband Shaper: Clean Sub + Saturated Mid-Bass",
            ),
            (
                "ott",
                "free",
                "Classic upward/downward multiband compression for glossy EDM mid-bass and supersaws",
                "Depth 25%, Time 120%, Upward/Downward Balanced",
            ),
            (
                "ozone_12",
                "licensed",
                "Pro multiband exciter, stabilizer, and maximizer for commercial-loudness EDM polish",
                "Exciter Warm Tape + Impact + Maximizer IRC IV",
            ),
            (
                "neutron_5",
                "licensed",
                "Dynamic Exciter + Sculptor keeps dense drops polished and unmasked",
                "Multiband Exciter 20% + Dynamic Sculptor",
            ),
            (
                "wolf_shaper",
                "free",
                "Custom spline waveshaper for crisp harmonic distortion on mid-bass",
                "Soft Asymmetric Saturation, Mix 30%",
            ),
            (
                "chow_tape_model",
                "free",
                "Warm analog tape glue to tame harsh digital highs on supersaw buses",
                "Subtle Tape Glue, Saturation 18%, Zero Wow",
            ),
            (
                "stock_saturator",
                "stock",
                "Built-in saturation / bus compressor fallback",
                "Soft Clip Saturation 15%",
            ),
        ],
    },
    "house": {
        "sub_bass": [
            ("bass_xxl", "licensed", "Tight, punchy 4-on-the-floor club sub weight", "Punchy Club Sub 55 Hz"),
            ("diva", "licensed", "Moog-style analog ladder sub-bass with unmistakable club warmth", "Minimoog Pluck Sub, Short Decay"),
            ("ableton_operator", "stock", "Clean FM house sub & organ-bass fundamentals", "FM House Sub + Subtle 2nd Harmonic"),
            ("vital", "free", "Punchy wavetable/sine house bass with crisp transient click", "Deep House Sub Pluck"),
            ("surge_xt", "free", "Tight analog-modeled house sub-bass", "Analog Ladder Sub, Mono"),
            ("stock_sub_synth", "stock", "Built-in house sub fallback", "Warm Sine Sub"),
        ],
        "mid_bass": [
            ("diva", "licensed", "Authentic analog filter-envelope house basslines", "SH/Moog Plucky House Bass"),
            ("serum_2", "licensed", "Crisp modern tech-house & bass-house FM/wavetable grooves", "FM Donk / Tech-House Pluck"),
            ("bassrift", "licensed", "Mono-sub / wide-mid split keeps club basslines centered and punchy", "House Bass Split 120 Hz"),
            ("ableton_wavetable", "stock", "Tight resonant house bass stabs with native filter drive", "Wavetable Pluck Bass"),
            ("vital", "free", "Punchy FM & wavetable bass-house grooves", "FM Tech-House Bass"),
            ("dexed", "free", "Classic 90s house organ & Solid Bass FM patches", "LatelyBass / Solid FM Bass"),
            ("surge_xt", "free", "Versatile analog/FM house bass engine", "House Pluck Bass"),
            ("stock_bass_synth", "stock", "Built-in mid-bass fallback", "Plucky House Bass"),
        ],
        "chords_pad": [
            ("diva", "licensed", "Warm analog poly stabs and lush deep-house minor 7th/9th chords", "Juno-Style Minor 9th Stab"),
            ("equator2", "licensed", "Rich atmospheric house pads & electric piano layers", "Warm Deep-House Pad"),
            ("ableton_drift", "stock", "Warm drifting analog house chords native to Ableton Live 12", "Drift Warm Poly Chord"),
            ("ob_xd", "free", "Classic analog house chord stabs and warm string pads", "Analog House Pad"),
            ("surge_xt", "free", "Lush detuned house stabs & deep pads", "Deep House Minor 9th Pad"),
            ("vital", "free", "Clean modern progressive house chord stacks", "Prog House Pluck Chords"),
            ("stock_pad_synth", "stock", "Built-in chord pad fallback", "Warm Poly Chords"),
        ],
        "lead_arp": [
            ("serum_2", "licensed", "Sparkling progressive house leads and crisp top-line hooks", "Bright House Pluck Lead"),
            ("diva", "licensed", "Classic analog acid & melodic house leads", "Resonant Analog Lead"),
            ("ableton_wavetable", "stock", "Clean melodic house plucks and rolling arps", "Melodic House Arp"),
            ("vital", "free", "Crisp modern house leads and plucks", "Melodic Pluck Arp"),
            ("dexed", "free", "Bright FM Rhodes & house piano hooks", "Classic FM Electric Piano"),
            ("surge_xt", "free", "Flexible analog & FM house leads", "Bright House Lead"),
            ("stock_lead_synth", "stock", "Built-in lead fallback", "Pluck Lead"),
        ],
        "drums": [
            ("neutron_5", "licensed", "Tight transient shaping and kick/bass unmasking for club translation", "4-on-the-Floor Punch + Unmask"),
            ("roli_studio_drums", "licensed", "Groovy electronic 909/house kits with crisp off-beat hats", "909 Club House Kit"),
            ("ableton_drum_rack", "stock", "Classic 909 Core Kit with Drum Buss glue", "909 Core Kit + Swing 58%"),
            ("chow_kick", "free", "Punchy 909-style resonant house kick synthesis", "Tight 909 Club Kick"),
            ("stock_drum_kit", "stock", "Built-in SF2 drum kit fallback", "House 4-on-the-Floor Kit"),
        ],
        "filter_fx": [
            ("fabfilter_volcano", "licensed", "Creamy French-house resonant low-pass filter sweeps", "24dB Cream LP Sweep"),
            ("ableton_auto_filter", "stock", "Classic club filter rides with OSR warmth", "Auto Filter OSR Sweep"),
            ("filt_r", "free", "Synced house filter automation & resonant sweeps", "4-Bar LP Filter Ride"),
            ("stock_filter", "stock", "Built-in filter fallback", "Resonant LP Sweep"),
        ],
        "space_fx": [
            ("valhalla_vintage_verb", "licensed", "Silky club plates & rooms that keep house grooves tight", "1980s Bright Plate 1.8s"),
            ("ableton_hybrid_reverb", "stock", "Clean short plates & wide breakdown washes", "Bright Plate 1.6s"),
            ("valhalla_supermassive", "free", "Wide breakdown sweeps and vocal delay throws", "Small-to-Large House Wash"),
            ("valhalla_freq_echo", "free", "Groovy dub-house echo throws", "1/8 Dotted Dub Throw"),
            ("stock_reverb", "stock", "Built-in reverb fallback", "Short Club Plate"),
        ],
        "sidechain_fx": [
            ("kickstart", "licensed", "The quintessential 1-knob 4-on-the-floor house sidechain pump", "Classic 1/4 Club Pump 65%"),
            ("lfotool", "licensed", "Sample-accurate 1/4-note house pumping curves", "1/4 Note House Pump"),
            ("shaperbox", "licensed", "Multiband 1/4-note club pump preserving crisp highs", "1/4 Multiband House Pump"),
            ("ableton_compressor_sc", "stock", "Tight kick-triggered house pump", "1/4 Kick Sidechain"),
            ("gate_12", "free", "Exact 1/4-note curve pumping for house bass and chords", "1/4 House Sidechain Curve"),
            ("stock_sidechain", "stock", "Built-in sidechain fallback", "1/4 Sidechain Pump"),
        ],
        "color_fx": [
            ("ozone_12", "licensed", "Club-ready bus glue, stereo imaging, and loudness", "Warm Club Master Polish"),
            ("decapitator", "licensed", "Warm analog console & tape drive on house drum/bass buses", "Style A Gentle Warmth"),
            ("ableton_roar", "stock", "Warm parallel saturation for house groove energy", "Roar Subtle Tape Parallel"),
            ("chow_tape_model", "free", "Warm analog tape glue for deep-house cohesion", "Subtle 15 IPS Tape Glue"),
            ("ott", "free", "Light upward compression for crisp house top-end", "Subtle OTT 15%"),
            ("stock_saturator", "stock", "Built-in saturator fallback", "Warm Bus Glue"),
        ],
    },
    "dnb": {
        "sub_bass": [
            ("bass_xxl", "licensed", "Ultra-tight rolling 174 BPM sub-bass weight", "Rolling Liquid Sub 50 Hz"),
            ("serum_2", "licensed", "Precision phase-locked DnB sub with smooth pitch glides", "Rolling Sine Sub + Glide 60ms"),
            ("ableton_operator", "stock", "Iconic liquid & neuro DnB sine/FM sub engine", "Operator Rolling Sub"),
            ("vital", "free", "Clean, tight 174 BPM rolling sub-bass", "Tight Liquid Sine Sub"),
            ("surge_xt", "free", "Clean mono sub with smooth portamento", "Mono Liquid Sub"),
            ("stock_sub_synth", "stock", "Built-in sub fallback", "Rolling Mono Sub"),
        ],
        "mid_bass": [
            ("bassrift", "licensed", "Splits mono sub from wide neuro/liquid Reese mids cleanly at 110 Hz", "Neuro Reese Split 110 Hz"),
            ("phase_plant", "licensed", "Deep neurofunk Reese & filter-movement powerhouse", "Neurofunk Morphing Reese"),
            ("serum_2", "licensed", "Crisp rolling foghorns and liquid Reese mid-basses", "Liquid Reese + Notch Sweep"),
            ("ableton_wavetable", "stock", "Liquid & jump-up Reese basses with built-in unison", "Wavetable Liquid Reese"),
            ("vital", "free", "Spectral Reese warping and notch-filter movement", "Neuro Reese + Spectral Warp"),
            ("surge_xt", "free", "Classic dual-filter DnB Reese machine", "Detuned Reese + Notch Sweep"),
            ("stock_bass_synth", "stock", "Built-in mid-bass fallback", "Rolling Reese Mid-Bass"),
        ],
        "chords_pad": [
            ("equator2", "licensed", "Lush, liquid DnB atmospheric pads & vocal-like textures", "Liquid Atmosphere Pad"),
            ("omnisphere", "licensed", "Floating ethereal liquid-funk soundscapes", "Floating Liquid Pad"),
            ("ableton_wavetable", "stock", "Warm, wide liquid DnB pads", "Lush Liquid Pad"),
            ("vital", "free", "Airy atmospheric pads with subtle stereo motion", "Liquid Shimmer Pad"),
            ("surge_xt", "free", "Warm 90s-inspired jungle/liquid pads", "Lush Atmospheric Pad"),
            ("stock_pad_synth", "stock", "Built-in pad fallback", "Airy Liquid Pad"),
        ],
        "lead_arp": [
            ("equator2", "licensed", "Expressive Rhodes/bell/vocal-style liquid top-lines", "Liquid Rhodes Pluck"),
            ("serum_2", "licensed", "Crisp rolling arps & neuro stabs", "Fast 1/16 Liquid Arp"),
            ("ableton_wavetable", "stock", "Clean liquid plucks & arps", "Liquid Pluck Arp"),
            ("vital", "free", "Sparkling liquid arpeggios", "Airy Pluck Arp"),
            ("dexed", "free", "Classic liquid DnB FM electric pianos & bells", "Liquid FM Rhodes"),
            ("surge_xt", "free", "Crisp melodic DnB leads", "Liquid Lead"),
            ("stock_lead_synth", "stock", "Built-in lead fallback", "Pluck Arp"),
        ],
        "drums": [
            ("neutron_5", "licensed", "Razor-sharp transient shaping on fast 174 BPM two-step breaks", "Snappy Breakbeat Transients"),
            ("roli_studio_drums", "licensed", "Tight, snappy electronic DnB kits", "Tight 174 BPM Two-Step Kit"),
            ("ableton_drum_rack", "stock", "Tight sliced breakbeats & layered snappy snares", "DnB Two-Step Kit + Drum Buss"),
            ("chow_kick", "free", "Short, punchy high-tempo DnB kicks (90–110 Hz punch)", "Short Punchy DnB Kick"),
            ("stock_drum_kit", "stock", "Built-in SF2 drum kit fallback", "Two-Step DnB Kit"),
        ],
        "filter_fx": [
            ("fabfilter_volcano", "licensed", "Surgical notch/bandpass sweeps essential for neuro/liquid Reeses", "Dual Notch Reese Movement"),
            ("ableton_auto_filter", "stock", "Snappy bandpass & notch filter automation", "Auto Filter Notch Sweep"),
            ("filt_r", "free", "Fast synced LFO filter modulation for rolling DnB motion", "1/8 Rolling Notch/LP Sweep"),
            ("stock_filter", "stock", "Built-in filter fallback", "Notch/LP Sweep"),
        ],
        "space_fx": [
            ("valhalla_vintage_verb", "licensed", "Airy liquid spaces with tight low-cut to keep 174 BPM breaks crisp", "Airy Liquid Hall 2.8s"),
            ("ableton_hybrid_reverb", "stock", "Crisp convolution rooms + wide atmospheric tails", "Liquid Shimmer Hall"),
            ("valhalla_supermassive", "free", "Lush liquid atmospheric tails and intro washes", "Liquid Cloud Reverb"),
            ("valhalla_freq_echo", "free", "Classic jungle/DnB dub delay throws", "1/8 Dub Echo Throw"),
            ("stock_reverb", "stock", "Built-in reverb fallback", "Airy Hall Reverb"),
        ],
        "sidechain_fx": [
            ("shaperbox", "licensed", "Ultra-fast 174 BPM multiband kick/snare ducking without pumping artifacts", "Fast 35ms DnB Multiband Duck"),
            ("lfotool", "licensed", "Tight, surgical volume ducking for high-tempo breaks", "Fast DnB Duck Curve"),
            ("ableton_compressor_sc", "stock", "Fast-release sidechain keyed to kick & snare", "Fast 40ms Release Sidechain"),
            ("gate_12", "free", "Tight curve ducking for clean DnB sub/kick separation", "Fast Tight Duck Curve"),
            ("stock_sidechain", "stock", "Built-in sidechain fallback", "Fast Sidechain Duck"),
        ],
        "color_fx": [
            ("decapitator", "licensed", "Crunchy analog drive for classic neurofunk/jungle break grit", "Breakbeat Crunch Mix 25%"),
            ("ableton_roar", "stock", "Multiband neuro bass distortion and breakbeat parallel warmth", "Roar Neuro Multiband Drive"),
            ("ott", "free", "Tight multiband snap for neuro basses and crisp breaks", "OTT 20% Punch"),
            ("wolf_shaper", "free", "Aggressive waveshaping for neuro mid-bass harmonics", "Neuro Waveshape Grit"),
            ("ozone_12", "licensed", "Loud, punchy DnB master bus translation", "Tight DnB Master Polish"),
            ("stock_saturator", "stock", "Built-in saturator fallback", "Parallel Break Saturation"),
        ],
    },
    "lofi": {
        "sub_bass": [
            ("diva", "licensed", "Warm, rounded vintage analog sub with soft low-pass", "Warm Rounded Analog Sub"),
            ("bass_xxl", "licensed", "Gentle low-end warmth without harsh club sub", "Soft Warm Sub +10%"),
            ("ableton_drift", "stock", "Organic drifting analog bass for dusty chill beats", "Drift Soft Warm Bass"),
            ("surge_xt", "free", "Warm filtered triangle/sine bass with gentle drift", "Warm Triangle Lo-Fi Sub"),
            ("ob_xd", "free", "Rounded vintage analog bass", "Soft Analog Bass"),
            ("stock_sub_synth", "stock", "Built-in sub fallback", "Soft Triangle Sub"),
        ],
        "mid_bass": [
            ("diva", "licensed", "Creamy analog fingered/muted bass tones", "Muted Vintage Analog Bass"),
            ("equator2", "licensed", "Expressive upright & warm electric bass layers", "Muted Warm Upright Bass"),
            ("ableton_drift", "stock", "Organic pitch-drifting lo-fi bass", "Drift Muted Bass"),
            ("ob_xd", "free", "Warm muted analog basslines", "Muted OB Bass"),
            ("surge_xt", "free", "Soft low-passed analog bass", "Warm Muted Bass"),
            ("stock_bass_synth", "stock", "Built-in mid-bass fallback", "Warm Filtered Bass"),
        ],
        "chords_pad": [
            ("equator2", "licensed", "Expressive dusty Rhodes, felt pianos, and warm jazz-7th/9th pads", "Dusty Felt Rhodes + Warm Pad"),
            ("omnisphere", "licensed", "Nostalgic tape-warped keys and warm ambient beds", "Nostalgic Tape Keys"),
            ("ableton_drift", "stock", "Warm drifting lo-fi synth chords", "Drift Dusty Poly Chords"),
            ("dexed", "free", "Classic warm DX7 electric piano chords for jazzy lo-fi progressions", "Warm Lo-Fi E-Piano, LP 3.2 kHz"),
            ("ob_xd", "free", "Warm vintage analog poly chords", "Dusty Analog Pad"),
            ("surge_xt", "free", "Warm detuned keys & jazz-chord pads", "Lo-Fi Warm Keys"),
            ("stock_pad_synth", "stock", "Built-in chord fallback", "Warm Rhodes/Pad"),
        ],
        "lead_arp": [
            ("equator2", "licensed", "Intimate acoustic-hybrid plucks, bells, and Rhodes top-lines", "Intimate Felt Pluck"),
            ("diva", "licensed", "Soft, tape-friendly analog flute/bell leads", "Soft Vintage Bell Lead"),
            ("ableton_drift", "stock", "Lo-fi pitch-drifting synth plucks", "Drift Soft Pluck"),
            ("dexed", "free", "Delicate FM bells & Rhodes counter-melodies", "Soft FM Bell Melody"),
            ("surge_xt", "free", "Soft filtered lo-fi melody tones", "Soft Sine/Bell Lead"),
            ("stock_lead_synth", "stock", "Built-in lead fallback", "Soft Bell Lead"),
        ],
        "drums": [
            ("neutron_5", "licensed", "Softens harsh transients and glues dusty boom-bap kits", "Soften Attack -2dB + Warm Glue"),
            ("roli_studio_drums", "licensed", "Organic dusty hip-hop/lo-fi percussion kits", "Dusty Boom-Bap Kit"),
            ("ableton_drum_rack", "stock", "Swung 85 BPM dusty boom-bap kit", "Lo-Fi Boom-Bap Kit, Swing 64%"),
            ("chow_kick", "free", "Soft, round, muffled lo-fi kicks", "Warm Muffled Lo-Fi Kick"),
            ("stock_drum_kit", "stock", "Built-in SF2 drum kit fallback", "Dusty Boom-Bap Kit"),
        ],
        "filter_fx": [
            ("fabfilter_volcano", "licensed", "Warm analog low-pass tone shaping for nostalgic lo-fi warmth", "Warm 12dB LP 3.5 kHz"),
            ("ableton_auto_filter", "stock", "Gentle warm low-pass filtering", "Auto Filter Clean LP 3.8 kHz"),
            ("filt_r", "free", "Subtle warm filter motion and intros", "Gentle LP 3.5 kHz"),
            ("stock_filter", "stock", "Built-in filter fallback", "Warm LP 3.5 kHz"),
        ],
        "space_fx": [
            ("valhalla_vintage_verb", "licensed", "Warm 1970s dark rooms and spring-like lo-fi ambience", "1970s Dark Room 1.6s, Hi-Cut 4 kHz"),
            ("ableton_hybrid_reverb", "stock", "Warm vintage spring & room spaces", "Vintage Spring Room"),
            ("valhalla_supermassive", "free", "Dreamy, nostalgic ambient washes behind dusty keys", "Warm Lo-Fi Room, Hi-Cut 3.8 kHz"),
            ("valhalla_freq_echo", "free", "Warm wobbly tape-echo throws", "Warm Tape Echo"),
            ("stock_reverb", "stock", "Built-in reverb fallback", "Warm Dark Room"),
        ],
        "sidechain_fx": [
            ("shaperbox", "licensed", "Gentle, musical kick ducking that breathes with swung beats", "Gentle 4 dB Swung Duck"),
            ("ableton_compressor_sc", "stock", "Soft-knee gentle pump behind swung kicks", "Gentle Lo-Fi Sidechain 3:1"),
            ("gate_12", "free", "Subtle musical volume breathing", "Gentle 4 dB Lo-Fi Duck"),
            ("stock_sidechain", "stock", "Built-in sidechain fallback", "Gentle Soft-Knee Duck"),
        ],
        "color_fx": [
            ("rc_20", "licensed", "The gold-standard lo-fi multi-FX: wobble, vinyl crackle, magnetic wear, and space", "Vinyl 1 Preset, Wobble 18%, Space 12%"),
            ("chow_tape_model", "free", "Authentic physical-modeling cassette/reel tape saturation, wow, and flutter", "Cassette Warmth, Wow 22%, Flutter 15%"),
            ("vinyl", "free", "Classic lo-fi dust, mechanical warp, and 1970s EQ roll-off", "1970s Dust 25%, Warp 15%"),
            ("ableton_roar", "stock", "Warm tape-style saturation and gentle lo-fi bit-color", "Roar Warm Lo-Fi Tape"),
            ("stock_saturator", "stock", "Built-in tape/saturation fallback", "Warm Lo-Fi Saturation"),
        ],
    },
    "synthwave": {
        "sub_bass": [
            ("diva", "licensed", "Iconic 80s Moog/Prophet rolling 1/8th-note analog bass", "Rolling 80s Minimoog 1/8th Sub"),
            ("bass_xxl", "licensed", "Solidifies retro analog basslines for modern speakers", "Warm Retro Sub Reinforcement"),
            ("ableton_drift", "stock", "Classic analog drifting 80s bass", "Drift 80s Rolling Bass"),
            ("ob_xd", "free", "Fat Oberheim-style analog bass fundamentals", "Fat 80s Analog Sub"),
            ("surge_xt", "free", "Classic analog-modeled 80s rolling sub", "80s Saw/Sub Bass"),
            ("stock_sub_synth", "stock", "Built-in sub fallback", "Warm Analog Sub"),
        ],
        "mid_bass": [
            ("diva", "licensed", "Authentic 80s Juno/Prophet driving 1/8th-note arp bass", "Prophet/Juno 1/8th Driving Bass"),
            ("pigments", "licensed", "Rich virtual-analog + wavetable modern synthwave bass", "Modern Retrowave Saw Bass"),
            ("ableton_drift", "stock", "Punchy analog 80s basslines native to Live 12", "Drift Driving 1/8th Bass"),
            ("ob_xd", "free", "Lush Oberheim-style driving analog bass", "OB-Xd 80s Driving Bass"),
            ("vital", "free", "Punchy modern darksynth/retrowave saw bass", "Retrowave Analog Saw Bass"),
            ("surge_xt", "free", "Rich vintage saw bass with chorus", "80s Analog Chorus Bass"),
            ("stock_bass_synth", "stock", "Built-in mid-bass fallback", "80s Saw Bass"),
        ],
        "chords_pad": [
            ("diva", "licensed", "Authentic Juno/Jupiter 80s poly brass and lush chorus pads", "Juno-60 Chorus Pad"),
            ("equator2", "licensed", "Wide cinematic 80s soundtrack brass & nostalgic pads", "Cinematic 80s Brass Pad"),
            ("omnisphere", "licensed", "Massive cinematic retro-futuristic pads", "Blade Runner Brass Pad"),
            ("ableton_drift", "stock", "Warm vintage analog polysynth pads", "Drift 80s Poly Brass"),
            ("ob_xd", "free", "Iconic Oberheim OB-X brass stabs and wide 80s string pads", "OB-X Warm Brass Pad"),
            ("surge_xt", "free", "Rich dual-layer 80s poly pads with ensemble chorus", "Retro Ensemble Pad"),
            ("stock_pad_synth", "stock", "Built-in pad fallback", "80s Analog Pad"),
        ],
        "lead_arp": [
            ("diva", "licensed", "Soaring 80s analog leads and crisp rolling 1/16th arps", "Soaring 80s Mono Lead"),
            ("pigments", "licensed", "Sparkling retro-modern arps and bell leads", "Neon 1/16th Arp"),
            ("ableton_wavetable", "stock", "Crisp neon synthwave arps and leads", "Neon Sync Lead"),
            ("ob_xd", "free", "Authentic 80s brassy leads and warm arpeggios", "80s Neon Lead"),
            ("dexed", "free", "Iconic 80s DX7 FM bells, tubular leads, and arps", "80s DX7 Bell Arp"),
            ("vital", "free", "Bright modern outrun leads and arps", "Outrun Pluck Arp"),
            ("stock_lead_synth", "stock", "Built-in lead fallback", "80s Neon Arp"),
        ],
        "drums": [
            ("neutron_5", "licensed", "Punchy gated-snare transient & body shaping for 80s LinnDrum punch", "80s Gated Snare Punch"),
            ("roli_studio_drums", "licensed", "Punchy retro electronic drums", "80s LinnDrum/707 Kit"),
            ("ableton_drum_rack", "stock", "Classic 707/LinnDrum retro kit with gated reverb snare", "80s Retro Kit + Gated Snare"),
            ("chow_kick", "free", "Punchy retro electronic kick synthesis", "Punchy 80s Electronic Kick"),
            ("stock_drum_kit", "stock", "Built-in SF2 drum kit fallback", "80s Synthwave Kit"),
        ],
        "filter_fx": [
            ("fabfilter_volcano", "licensed", "Warm analog filter sweeps for dramatic 80s builds", "Warm Analog LP Sweep"),
            ("ableton_auto_filter", "stock", "Classic analog-modeled filter sweeps", "Auto Filter PRD Sweep"),
            ("filt_r", "free", "Synced retro filter swells and sweeps", "Synced Analog LP Sweep"),
            ("stock_filter", "stock", "Built-in filter fallback", "Analog LP Sweep"),
        ],
        "space_fx": [
            ("valhalla_vintage_verb", "licensed", "Iconic 1980s gated snare reverb & lush Lexicon-style halls", "1980s Nonlin Gated Snare / Lush Hall"),
            ("ableton_hybrid_reverb", "stock", "Lush 80s halls & gated drum spaces", "80s Big Hall"),
            ("valhalla_supermassive", "free", "Massive nostalgic neon halls and wide pad washes", "Neon 80s Hall"),
            ("valhalla_space_modulator", "free", "Lush 80s chorus/flanger stereo widening", "80s Stereo Chorus"),
            ("stock_reverb", "stock", "Built-in reverb fallback", "80s Big Hall"),
        ],
        "sidechain_fx": [
            ("kickstart", "licensed", "Smooth 1/4-note retro-modern pump on pads and rolling bass", "Smooth 1/4 Outrun Pump"),
            ("lfotool", "licensed", "Precision 1/4-note synthwave bass ducking", "1/4 Retrowave Duck"),
            ("ableton_compressor_sc", "stock", "Classic 1/4-note kick sidechain", "1/4 Kick Sidechain"),
            ("gate_12", "free", "Clean 1/4-note pumping for modern synthwave punch", "1/4 Synthwave Pump"),
            ("stock_sidechain", "stock", "Built-in sidechain fallback", "1/4 Sidechain Pump"),
        ],
        "color_fx": [
            ("rc_20", "licensed", "VHS tape warmth, subtle pitch drift, and retro analog sheen", "VHS Retro Sheen"),
            ("decapitator", "licensed", "Warm 80s console saturation on drums and bass", "Warm Console Drive"),
            ("chow_tape_model", "free", "Authentic 1980s 15 IPS analog tape saturation & glue", "80s Studio Tape Glue"),
            ("valhalla_space_modulator", "free", "Classic 80s chorus/ensemble shimmer", "80s Chorus Shimmer"),
            ("ableton_roar", "stock", "Warm analog tape-style drive", "Roar Warm 80s Tape"),
            ("stock_saturator", "stock", "Built-in saturator fallback", "Warm Tape Glue"),
        ],
    },
    "trap": {
        "sub_bass": [
            ("bass_xxl", "licensed", "Massive, speaker-translating 808 sub harmonics below 80 Hz", "Heavy 808 Sub Boost 48 Hz"),
            ("serum_2", "licensed", "Precision gliding 808s with built-in saturation & pitch envelope", "Gliding 808 Sub, Mono Portamento 55ms"),
            ("ableton_operator", "stock", "Clean, punchy pitch-envelope 808 sub synthesis", "Operator 808 Glide Sub"),
            ("chow_kick", "free", "Purpose-built resonant 808 kick & sustained sub synthesizer", "Long Gliding 808 Sub"),
            ("vital", "free", "Punchy pitch-env 808s with harmonic distortion", "808 Sub + Soft Clip"),
            ("surge_xt", "free", "Clean gliding sine/triangle 808 sub", "Gliding 808 Sub"),
            ("stock_sub_synth", "stock", "Built-in 808 sub fallback", "Gliding 808 Sub"),
        ],
        "mid_bass": [
            ("bassrift", "licensed", "Keeps 808 fundamental rock-solid mono while distorting upper harmonics for phone/club cut", "808 Harmonic Split 100 Hz"),
            ("serum_2", "licensed", "Aggressive distorted 808 mid layers & brassy trap stabs", "Distorted 808 Mid Layer"),
            ("ableton_wavetable", "stock", "Gritty trap bass & brassy low-mid stabs", "Gritty Trap Mid-Bass"),
            ("vital", "free", "Punchy distorted trap mid-bass & brass stabs", "Gritty Trap Saw/808 Mid"),
            ("surge_xt", "free", "Rich distorted mid-bass layers", "Trap Mid-Bass"),
            ("stock_bass_synth", "stock", "Built-in mid-bass fallback", "Distorted 808 Mid"),
        ],
        "chords_pad": [
            ("omnisphere", "licensed", "The industry-standard dark trap bells, choirs, and cinematic pads", "Dark Trap Choir / Bell Pad"),
            ("equator2", "licensed", "Dark, atmospheric minor pads and cinematic textures", "Dark Atmospheric Minor Pad"),
            ("ableton_wavetable", "stock", "Dark moody trap pads & moody keys", "Dark Minor Pad"),
            ("vital", "free", "Moody atmospheric trap pads", "Dark Detuned Minor Pad"),
            ("surge_xt", "free", "Dark, haunting trap pads and eerie textures", "Dark Trap Pad"),
            ("stock_pad_synth", "stock", "Built-in pad fallback", "Dark Minor Pad"),
        ],
        "lead_arp": [
            ("omnisphere", "licensed", "Iconic trap bells, flutes, and dark plucks", "Dark Trap Bell / Flute"),
            ("equator2", "licensed", "Expressive dark plucks, ethnic strings, and bells", "Dark Plucked Bell"),
            ("ableton_wavetable", "stock", "Clean trap bells and moody plucks", "Dark Bell Pluck"),
            ("dexed", "free", "Eerie FM bells and metallic trap counter-melodies", "Dark FM Trap Bell"),
            ("vital", "free", "Sharp trap plucks and dark arps", "Dark Trap Pluck"),
            ("surge_xt", "free", "Haunting bells and synth flutes", "Dark Synth Bell"),
            ("stock_lead_synth", "stock", "Built-in lead fallback", "Dark Bell Pluck"),
        ],
        "drums": [
            ("neutron_5", "licensed", "Surgical punch on crispy 808/trap snares and rapid hi-hat rolls", "Crisp Trap Snare + Unmask 808"),
            ("roli_studio_drums", "licensed", "Modern hard-hitting trap drum kits", "Modern Trap 808 Kit"),
            ("ableton_drum_rack", "stock", "Crisp 808/trap kit with rapid hi-hat roll phrasing", "Trap 808 Kit + 1/32 Hat Rolls"),
            ("chow_kick", "free", "Punchy tuned trap kicks that lock with 808 subs", "Short Punchy Trap Kick"),
            ("stock_drum_kit", "stock", "Built-in SF2 drum kit fallback", "Trap 808 Drum Kit"),
        ],
        "filter_fx": [
            ("fabfilter_pro_q", "licensed", "Clean low-cut on melodies so 808s dominate the low end", "Clean HPF 160 Hz on Melodies"),
            ("ableton_auto_filter", "stock", "Underwater intro/bridge low-pass sweeps", "Underwater LP 600 Hz Sweep"),
            ("filt_r", "free", "Dramatic trap intro filter sweeps & half-time transitions", "Intro Underwater LP Sweep"),
            ("stock_filter", "stock", "Built-in filter fallback", "Underwater LP Sweep"),
        ],
        "space_fx": [
            ("valhalla_vintage_verb", "licensed", "Dark, wide trap spaces for haunting bells and ad-libs", "Dark Trap Hall 2.8s"),
            ("ableton_hybrid_reverb", "stock", "Dark cinematic trap spaces", "Dark Trap Space"),
            ("valhalla_supermassive", "free", "Huge haunting spaces for dark trap melodies and transitions", "Haunting Dark Hall"),
            ("stock_reverb", "stock", "Built-in reverb fallback", "Dark Hall Reverb"),
        ],
        "sidechain_fx": [
            ("shaperbox", "licensed", "Tight kick-to-808 ducking so kick transients punch cleanly", "Tight 45ms Kick->808 Duck"),
            ("ableton_compressor_sc", "stock", "Fast kick-to-808 sidechain clarity", "Fast Kick->808 Sidechain"),
            ("gate_12", "free", "Clean transient ducking for 808/kick clarity", "Tight 808 Duck"),
            ("stock_sidechain", "stock", "Built-in sidechain fallback", "Fast Kick Duck"),
        ],
        "color_fx": [
            ("decapitator", "licensed", "Aggressive analog grit that makes 808s knock on every speaker", "808 Grit Drive 4.0"),
            ("rc_20", "licensed", "Dark vintage texture on trap melodies and samples", "Dark Melody Texture"),
            ("ableton_roar", "stock", "Hard-hitting 808 saturation and drum bus punch", "Roar 808 Saturation"),
            ("wolf_shaper", "free", "Crisp spline waveshaping for aggressive 808 upper harmonics", "808 Upper-Harmonic Grit"),
            ("ott", "free", "Snappy multiband presence on trap leads & hi-hats", "OTT 18% Top-End Snap"),
            ("chow_tape_model", "free", "Warm tape saturation for dark melody glue", "Dark Tape Texture"),
            ("stock_saturator", "stock", "Built-in saturator fallback", "808 Soft-Clip Saturation"),
        ],
    },
    "ambient": {
        "sub_bass": [
            ("equator2", "licensed", "Deep, slowly breathing cinematic sub-drones", "Deep Breathing Sub Drone"),
            ("omnisphere", "licensed", "Warm cinematic sub-bass beds", "Cinematic Deep Sub Bed"),
            ("ableton_operator", "stock", "Pure, warm sine drone fundamentals", "Pure Warm Sub Drone"),
            ("surge_xt", "free", "Deep, smooth slowly evolving sine/triangle sub-drones", "Slow Evolving Sub Drone"),
            ("vital", "free", "Smooth harmonic sub-drones", "Warm Harmonic Sub"),
            ("stock_sub_synth", "stock", "Built-in sub fallback", "Soft Sine Drone"),
        ],
        "mid_bass": [
            ("equator2", "licensed", "Warm bowed-bass and evolving low-mid harmonic swells", "Bowed Ambient Low-Mid"),
            ("omnisphere", "licensed", "Deep textural low-mid drones", "Warm Textural Drone"),
            ("ableton_wavetable", "stock", "Slowly morphing low-mid swells", "Slow Morphing Low Swell"),
            ("surge_xt", "free", "Warm filtered analog/wavetable drone swells", "Warm Evolving Low-Mid"),
            ("vital", "free", "Slow spectral low-mid beds", "Spectral Low Bed"),
            ("stock_bass_synth", "stock", "Built-in mid-bass fallback", "Warm Drone Swell"),
        ],
        "chords_pad": [
            ("equator2", "licensed", "Unmatched MPE granular, wavetable, and acoustic-hybrid evolving ambient soundscapes", "Evolving Granular Soundscape, Attack 1.5s"),
            ("omnisphere", "licensed", "World-class cinematic ambient pads and organic textures", "Infinite Cinematic Soundscape"),
            ("pigments", "licensed", "Granular + harmonic engine for shimmering ambient clouds", "Granular Cloud Pad"),
            ("ableton_wavetable", "stock", "Slowly morphing stereo ambient pads", "Wavetable Infinite Pad"),
            ("vital", "free", "Slowly evolving spectral pads and harmonic clouds", "Spectral Ambient Cloud"),
            ("surge_xt", "free", "Deep dual-scene evolving ambient pads", "Infinite Evolving Pad"),
            ("ob_xd", "free", "Warm, dreamy analog string pads", "Dreamy Analog Strings"),
            ("stock_pad_synth", "stock", "Built-in pad fallback", "Slow Ambient Pad"),
        ],
        "lead_arp": [
            ("equator2", "licensed", "Delicate acoustic-hybrid bells, chimes, and expressive solo voices", "Delicate Hybrid Chimes"),
            ("pigments", "licensed", "Sparkling granular & harmonic generative arps", "Generative Shimmer Arp"),
            ("ableton_wavetable", "stock", "Soft floating ambient plucks", "Floating Bell Pluck"),
            ("dexed", "free", "Crystalline FM chimes, glass bells, and floating melodies", "Crystalline FM Chimes"),
            ("vital", "free", "Delicate glassy arps and soft plucks", "Glass Bell Arp"),
            ("surge_xt", "free", "Soft atmospheric bell melodies", "Soft Glass Lead"),
            ("stock_lead_synth", "stock", "Built-in lead fallback", "Soft Chime Lead"),
        ],
        "drums": [
            ("roli_studio_drums", "licensed", "Organic textural percussion and subtle brushed hits", "Organic Textural Percussion"),
            ("ableton_drum_rack", "stock", "Subtle organic foley & soft pulse percussion", "Ambient Organic Percussion"),
            ("chow_kick", "free", "Soft heartbeat-like muted sub pulses", "Soft Heartbeat Pulse"),
            ("stock_drum_kit", "stock", "Built-in SF2 percussion fallback", "Soft Ambient Percussion"),
        ],
        "filter_fx": [
            ("fabfilter_volcano", "licensed", "Ultra-smooth, slow-moving organic filter breathing", "Slow 8-Bar Organic LP Breath"),
            ("ableton_auto_filter", "stock", "Gentle slow-LFO filter swells", "Slow LFO Filter Breath"),
            ("filt_r", "free", "Slow evolving filter contours for organic movement", "Slow 8-Bar Filter Drift"),
            ("stock_filter", "stock", "Built-in filter fallback", "Slow LP Breath"),
        ],
        "space_fx": [
            ("valhalla_shimmer", "licensed", "Iconic octave-up ethereal shimmer clouds for infinite ambient decay", "Infinite Shimmer +12st, 14s Decay"),
            ("ableton_hybrid_reverb", "stock", "Lush convolution + shimmer algorithm for infinite spaces", "Infinite Shimmer Space"),
            ("valhalla_supermassive", "free", "World-class free infinite ambient cloud reverb & delay", "Massive Cloud 12s Decay, 65% Mix"),
            ("valhalla_freq_echo", "free", "Dreamy pitch-drifting ambient echo washes", "Dreamy Drift Echo"),
            ("reev_r", "free", "Lush convolution halls and cathedrals", "Cathedral IR 8s"),
            ("stock_reverb", "stock", "Built-in reverb fallback", "Infinite Hall Reverb"),
        ],
        "sidechain_fx": [
            ("shaperbox", "licensed", "Gentle rhythmic breathing if a pulse is present", "Subtle 2 dB Gentle Breath"),
            ("ableton_compressor_sc", "stock", "Ultra-gentle ducking for clarity around sparse pulses", "Subtle 2 dB Clarity Duck"),
            ("gate_12", "free", "Soft rhythmic tremolo/breathing contours", "Soft Ambient Breathing"),
            ("stock_sidechain", "stock", "Built-in sidechain fallback", "Subtle Clarity Duck"),
        ],
        "color_fx": [
            ("rc_20", "licensed", "Organic tape flutter, subtle air noise, and analog warmth", "Organic Tape Air"),
            ("chow_tape_model", "free", "Warm, gently wobbling analog tape patina for ambient beds", "Warm Ambient Tape Drift"),
            ("valhalla_space_modulator", "free", "Lush through-zero chorus & dreamy stereo swirl", "Dreamy Stereo Swirl"),
            ("vinyl", "free", "Subtle nostalgic dust and atmospheric texture", "Subtle Ambient Dust"),
            ("ableton_roar", "stock", "Gentle harmonic warmth on ambient buses", "Roar Subtle Warmth"),
            ("stock_saturator", "stock", "Built-in color fallback", "Gentle Analog Warmth"),
        ],
    },
    "rock": {
        "sub_bass": [
            ("ample_bass_p_lite", "free", "Realistic electric P-Bass low end", "Picked Rock P-Bass"),
            ("surge_xt", "free", "Warm analog bass foundation", "Rock Sub Foundation"),
            ("stock_sub", "stock", "Built-in sub bass", "Clean Bass Foundation"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Gritty picked electric rock bass", "Ampeg Rock Bass"),
            ("vital", "free", "Driven rock synth-bass layer", "Rock Grit Bass"),
            ("stock_mid_bass", "stock", "Built-in bass fallback", "Rock Bass"),
        ],
        "chords_pad": [
            ("ample_guitar_m_lite", "free", "Acoustic/rhythm guitar strums & power chords", "Open Rock Strums"),
            ("decent_sampler", "free", "Hammond organ / rock piano chords", "Rock Organ & Piano"),
            ("ob_xd", "free", "Warm classic rock analog synth pad", "Arena Rock Pad"),
            ("stock_pad", "stock", "Built-in chord fallback", "Rock Chords"),
        ],
        "lead_arp": [
            ("ample_guitar_m_lite", "free", "Acoustic/lead guitar arpeggios", "Rock Arp"),
            ("surge_xt", "free", "Classic rock lead synth", "Lead Synth"),
            ("stock_lead", "stock", "Built-in lead fallback", "Rock Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Open-source Black Pearl / Red Zeppelin acoustic rock kit", "Acoustic Rock Kit"),
            ("mt_power_drumkit", "free", "Mix-ready punchy acoustic rock drum kit", "Arena Rock Kit"),
            ("stock_drums", "stock", "Built-in drum kit", "Rock Backbeat Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Clean tone sculpting filter", "Rock Tone Filter"),
            ("stock_filter", "stock", "Built-in filter", "Tone Filter"),
        ],
        "space_fx": [
            ("dragonfly_reverb", "free", "Natural acoustic rock drum room & plate", "Studio Drum Room"),
            ("valhalla_supermassive", "free", "Arena rock ambient space", "Arena Room"),
            ("stock_reverb", "stock", "Built-in reverb", "Rock Room"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Subtle kick-to-bass pocket ducking", "Tight Bass Pocket"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Subtle Duck"),
        ],
        "color_fx": [
            ("neural_amp_modeler", "free", "Open-source tube guitar & bass amp crunch", "Marshall / Ampeg Crunch"),
            ("chow_tape", "free", "Analog studio tape glue & warmth", "2-Inch Rock Tape"),
            ("wolf_shaper", "free", "Harmonic overdrive grit", "Tube Drive"),
            ("stock_saturator", "stock", "Built-in saturation", "Warm Overdrive"),
        ],
    },
    "alternative": {
        "sub_bass": [
            ("ample_bass_p_lite", "free", "Driving indie electric bass low end", "Indie P-Bass"),
            ("surge_xt", "free", "Warm analog indie bass", "Warm Indie Bass"),
            ("stock_sub", "stock", "Built-in sub bass", "Indie Sub"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Melodic driving indie bassline", "Chorus Indie Bass"),
            ("vital", "free", "Textured indie synth bass", "Analog Indie Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "Indie Bass"),
        ],
        "chords_pad": [
            ("ample_guitar_m_lite", "free", "Shimmering indie acoustic/jangle chords", "Jangle Add9 Chords"),
            ("decent_sampler", "free", "Felt piano & atmospheric indie textures", "Felt Piano & Wash"),
            ("ob_xd", "free", "Lush shoegaze analog pad", "Shoegaze Pad"),
            ("stock_pad", "stock", "Built-in pad", "Indie Pad"),
        ],
        "lead_arp": [
            ("ample_guitar_m_lite", "free", "Indie guitar arpeggio motifs", "Indie Guitar Arp"),
            ("surge_xt", "free", "Dreamy alt-rock synth lead", "Indie Synth Lead"),
            ("stock_lead", "stock", "Built-in lead", "Indie Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Natural acoustic indie drum kit", "Indie Studio Kit"),
            ("mt_power_drumkit", "free", "Tight modern alt-rock drum kit", "Alt Rock Kit"),
            ("stock_drums", "stock", "Built-in drum kit", "Indie Drum Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Warm lo-fi/alt filter movement", "Indie Tone Filter"),
            ("stock_filter", "stock", "Built-in filter", "Tone Filter"),
        ],
        "space_fx": [
            ("valhalla_supermassive", "free", "Shoegaze dream-pop shimmer & cavernous trails", "Shoegaze Cloud"),
            ("dragonfly_reverb", "free", "Spring/hall indie guitar & drum space", "Indie Hall"),
            ("stock_reverb", "stock", "Built-in reverb", "Indie Space"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Gentle rhythmic pocket", "Light Pocket Duck"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Light Duck"),
        ],
        "color_fx": [
            ("neural_amp_modeler", "free", "Fender Twin / Vox AC30 indie guitar chime", "Edge-of-Breakup Amp"),
            ("chow_tape", "free", "Warm indie cassette/reel-to-reel saturation", "Indie Tape Saturation"),
            ("stock_saturator", "stock", "Built-in saturation", "Warm Grit"),
        ],
    },
    "country": {
        "sub_bass": [
            ("ample_bass_p_lite", "free", "Warm round country P-Bass root-5th foundation", "Nashville P-Bass"),
            ("decent_sampler", "free", "Acoustic upright bass for Americana/folk", "Upright Folk Bass"),
            ("stock_sub", "stock", "Built-in bass", "Clean Country Bass"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Classic alternating root-5th country electric bass", "Country Two-Beat Bass"),
            ("decent_sampler", "free", "Warm upright bass", "Americana Upright"),
            ("stock_mid_bass", "stock", "Built-in bass", "Country Bass"),
        ],
        "chords_pad": [
            ("ample_guitar_m_lite", "free", "Realistic Martin D-41 acoustic guitar strumming", "Acoustic Dreadnought"),
            ("decent_sampler", "free", "Pedal steel, mandolin, banjo & Nashville piano", "Nashville Acoustic & Steel"),
            ("stock_pad", "stock", "Built-in pad", "Warm Acoustic Chords"),
        ],
        "lead_arp": [
            ("ample_guitar_m_lite", "free", "Fingerpicked acoustic country arpeggios", "Acoustic Picking"),
            ("decent_sampler", "free", "Pedal steel swells & fiddle melodies", "Pedal Steel Swell"),
            ("stock_lead", "stock", "Built-in lead", "Country Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Warm acoustic country/Americana drum kit", "Nashville Studio Kit"),
            ("mt_power_drumkit", "free", "Crisp modern country drum kit", "Modern Country Kit"),
            ("stock_drums", "stock", "Built-in drums", "Country Train Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Gentle acoustic tone shaping", "Warm Acoustic EQ"),
            ("stock_filter", "stock", "Built-in filter", "Warm Filter"),
        ],
        "space_fx": [
            ("dragonfly_reverb", "free", "Warm Nashville vocal plate & wood studio room", "Nashville Plate"),
            ("valhalla_supermassive", "free", "Subtle slapback echo & pedal-steel wash", "Slapback & Plate"),
            ("stock_reverb", "stock", "Built-in reverb", "Warm Plate"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Subtle acoustic kick-to-bass ducking", "Gentle Acoustic Duck"),
            ("stock_sidechain", "stock", "Transparent dynamic leveling", "Gentle Leveling"),
        ],
        "color_fx": [
            ("neural_amp_modeler", "free", "Clean Fender Deluxe twang & country amp warmth", "Clean Fender Twang"),
            ("chow_tape", "free", "Warm Nashville analog console tape glue", "Analog Tape Glue"),
            ("stock_saturator", "stock", "Built-in saturation", "Warm Console"),
        ],
    },
    "jazz": {
        "sub_bass": [
            ("decent_sampler", "free", "Acoustic upright jazz double bass", "Upright Jazz Bass"),
            ("ample_bass_p_lite", "free", "Warm flatwound electric jazz bass", "Warm Jazz Bass"),
            ("stock_sub", "stock", "Built-in bass", "Warm Sub"),
        ],
        "mid_bass": [
            ("decent_sampler", "free", "Walking upright jazz double bass", "Walking Upright Bass"),
            ("ample_bass_p_lite", "free", "Mellow flatwound walking bass", "Walking Jazz Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "Walking Bass"),
        ],
        "chords_pad": [
            ("decent_sampler", "free", "Grand piano & vintage Rhodes for 9th/13th jazz voicings", "Jazz Grand / Rhodes"),
            ("dexed", "free", "Warm vintage FM electric piano", "Warm DX7 Rhodes"),
            ("stock_pad", "stock", "Built-in keys", "Jazz Chords"),
        ],
        "lead_arp": [
            ("dexed", "free", "Classic jazz-fusion electric piano & bell leads", "Fusion Keys"),
            ("decent_sampler", "free", "Soft horns, vibraphone & jazz guitar", "Jazz Vibes / Horn"),
            ("stock_lead", "stock", "Built-in lead", "Jazz Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Open-source Blonde Bop acoustic jazz kit with ride & brushes", "Blonde Bop Jazz Kit"),
            ("stock_drums", "stock", "Built-in drum kit", "Jazz Swing Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Warm vintage tone roll-off", "Warm Jazz Tone"),
            ("stock_filter", "stock", "Built-in filter", "Warm Filter"),
        ],
        "space_fx": [
            ("dragonfly_reverb", "free", "Intimate acoustic jazz club room ambience", "Jazz Club Room"),
            ("valhalla_supermassive", "free", "Lush jazz ballad hall", "Jazz Hall"),
            ("stock_reverb", "stock", "Built-in reverb", "Club Room"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Subtle dynamic room breathing", "Subtle Room Duck"),
            ("stock_sidechain", "stock", "Natural acoustic dynamics", "Transparent"),
        ],
        "color_fx": [
            ("chow_tape", "free", "Vintage Blue Note analog tape warmth", "Vintage Jazz Tape"),
            ("stock_saturator", "stock", "Built-in warmth", "Tape Warmth"),
        ],
    },
    "pop": {
        "sub_bass": [
            ("vital", "free", "Clean glossy modern pop sub bass", "Radio Pop Sub"),
            ("ample_bass_p_lite", "free", "Tight pop electric bass", "Modern Pop Bass"),
            ("stock_sub", "stock", "Built-in sub", "Clean Pop Sub"),
        ],
        "mid_bass": [
            ("vital", "free", "Punchy synth-pop bass", "Modern Pop Synth Bass"),
            ("ample_bass_p_lite", "free", "Funky/crisp live pop electric bass", "Pop Electric Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "Pop Bass"),
        ],
        "chords_pad": [
            ("dexed", "free", "Glossy pop electric pianos & bright FM keys", "Pop FM Keys"),
            ("decent_sampler", "free", "Modern pop piano & acoustic strums", "Pop Piano"),
            ("vital", "free", "Wide glossy pop synth pads", "Glossy Pop Pad"),
            ("stock_pad", "stock", "Built-in pad", "Pop Chords"),
        ],
        "lead_arp": [
            ("vital", "free", "Bright modern pop plucks & vocal-chop leads", "Pop Pluck Arp"),
            ("dexed", "free", "Sparkling FM pop bells", "FM Pop Bells"),
            ("stock_lead", "stock", "Built-in lead", "Pop Lead"),
        ],
        "drums": [
            ("mt_power_drumkit", "free", "Punchy modern pop acoustic/hybrid kit", "Radio Pop Kit"),
            ("avl_drumkits", "free", "Crisp live pop drums", "Studio Pop Kit"),
            ("stock_drums", "stock", "Built-in drums", "Pop Drum Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Clean radio pop pre-chorus filter sweeps", "Pop Filter Sweep"),
            ("stock_filter", "stock", "Built-in filter", "Pop Filter"),
        ],
        "space_fx": [
            ("valhalla_supermassive", "free", "Lush modern pop vocal/synth shimmer", "Pop Vocal Shimmer"),
            ("dragonfly_reverb", "free", "Crisp modern pop plate reverb", "Pop Plate"),
            ("stock_reverb", "stock", "Built-in reverb", "Pop Plate"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Clean radio pop sidechain pump", "Pop Pump"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Pop Sidechain"),
        ],
        "color_fx": [
            ("chow_tape", "free", "Warm analog pop bus polish", "Pop Bus Glue"),
            ("stock_saturator", "stock", "Built-in saturator", "Warm Sheen"),
        ],
    },
    "rnb": {
        "sub_bass": [
            ("vital", "free", "Deep silky neo-soul glide sub", "Silky R&B Sub"),
            ("ample_bass_p_lite", "free", "Warm fingerstyle R&B electric bass", "Neo-Soul P-Bass"),
            ("stock_sub", "stock", "Built-in sub", "Smooth Sub"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Smooth pocket R&B bass guitar", "Neo-Soul Bass"),
            ("surge_xt", "free", "Warm Moog-style R&B synth bass", "Moog R&B Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "R&B Bass"),
        ],
        "chords_pad": [
            ("dexed", "free", "Silky DX7 Rhodes & neo-soul electric piano", "Neo-Soul Rhodes"),
            ("decent_sampler", "free", "Lush felt piano, Wurlitzer & warm strings", "Warm R&B Keys"),
            ("ob_xd", "free", "Silky analog R&B pad", "Velvet R&B Pad"),
            ("stock_pad", "stock", "Built-in pad", "R&B Chords"),
        ],
        "lead_arp": [
            ("dexed", "free", "Glass bells & silky R&B FM keys", "R&B FM Bells"),
            ("surge_xt", "free", "Smooth mono R&B glide lead", "R&B Glide Lead"),
            ("stock_lead", "stock", "Built-in lead", "R&B Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Laid-back pocket acoustic neo-soul drums", "Neo-Soul Pocket Kit"),
            ("stock_drums", "stock", "Built-in drums", "R&B Pocket Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Warm silky low-pass sweeps", "Silky LP Filter"),
            ("stock_filter", "stock", "Built-in filter", "Warm Filter"),
        ],
        "space_fx": [
            ("valhalla_supermassive", "free", "Dreamy R&B vocal & Rhodes clouds", "Silky R&B Hall"),
            ("dragonfly_reverb", "free", "Smooth R&B vocal plate", "Velvet Plate"),
            ("stock_reverb", "stock", "Built-in reverb", "R&B Space"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Subtle laid-back groove duck", "Soft Pocket Duck"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Soft Duck"),
        ],
        "color_fx": [
            ("chow_tape", "free", "Warm analog R&B tape saturation & flutter", "Neo-Soul Tape"),
            ("stock_saturator", "stock", "Built-in warmth", "Velvet Drive"),
        ],
    },
    "funk": {
        "sub_bass": [
            ("ample_bass_p_lite", "free", "Tight slapped/fingered funk electric bass", "Funk P-Bass"),
            ("surge_xt", "free", "Punchy Minimoog funk synth bass", "Minimoog Funk Bass"),
            ("stock_sub", "stock", "Built-in bass", "Funk Sub"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Syncopated octave funk bassline", "Slap Octave Funk Bass"),
            ("surge_xt", "free", "Resonant analog synth-funk bass", "Synth Funk Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "Funk Bass"),
        ],
        "chords_pad": [
            ("dexed", "free", "Crisp funk clavinet & DX7 stabs", "Funk Clavinet"),
            ("ob_xd", "free", "Classic 70s/80s analog funk brass & poly stabs", "Funk Poly Brass"),
            ("stock_pad", "stock", "Built-in keys", "Funk Stabs"),
        ],
        "lead_arp": [
            ("dexed", "free", "Funky FM lead & clav riffs", "Funk FM Lead"),
            ("ob_xd", "free", "Analog funk synth lead", "Analog Funk Lead"),
            ("stock_lead", "stock", "Built-in lead", "Funk Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Tight dry pocket acoustic funk drums", "Tight Pocket Funk Kit"),
            ("stock_drums", "stock", "Built-in drums", "Funk Groove Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Resonant auto-wah / envelope filter for funk bass & guitar", "Funk Auto-Wah"),
            ("stock_filter", "stock", "Built-in filter", "Envelope Filter"),
        ],
        "space_fx": [
            ("dragonfly_reverb", "free", "Tight dry studio funk room", "Dry Studio Room"),
            ("stock_reverb", "stock", "Built-in reverb", "Tight Room"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Nu-disco / funk groove bounce", "Disco Bounce"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Tight Pump"),
        ],
        "color_fx": [
            ("neural_amp_modeler", "free", "Clean punchy funk guitar & bass amp", "Clean Funk Amp"),
            ("chow_tape", "free", "70s analog studio funk glue", "70s Analog Tape"),
            ("stock_saturator", "stock", "Built-in saturation", "Analog Punch"),
        ],
    },
    "metal": {
        "sub_bass": [
            ("ample_bass_p_lite", "free", "Heavy tight picked metal bass low end", "Metal Picked Bass"),
            ("vital", "free", "Sub-drop & heavy modern metal sub layer", "Metal Sub Drop"),
            ("stock_sub", "stock", "Built-in sub", "Tight Metal Sub"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Aggressive clanky picked metal bass", "Clank Metal Bass"),
            ("vital", "free", "Distorted modern metal bass grit", "Metal Grit Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "Metal Bass"),
        ],
        "chords_pad": [
            ("ample_guitar_m_lite", "free", "Heavy rhythm power-chord guitar layer", "Metal Power Chords"),
            ("vital", "free", "Dark cinematic modern-metal synth bed", "Dark Metal Synth"),
            ("stock_pad", "stock", "Built-in pad", "Dark Fifths"),
        ],
        "lead_arp": [
            ("vital", "free", "Industrial/modern metal synth arps", "Metal Synth Arp"),
            ("stock_lead", "stock", "Built-in lead", "Metal Lead"),
        ],
        "drums": [
            ("mt_power_drumkit", "free", "Explosive double-kick rock/metal acoustic kit", "Modern Metal Kit"),
            ("avl_drumkits", "free", "Heavy acoustic Red Zeppelin drum kit", "Heavy Acoustic Kit"),
            ("stock_drums", "stock", "Built-in drums", "Metal Double-Kick Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Tight low-end high-pass & breakdown filter", "Breakdown Filter"),
            ("stock_filter", "stock", "Built-in filter", "Tight Filter"),
        ],
        "space_fx": [
            ("dragonfly_reverb", "free", "Tight dark metal drum room", "Dark Metal Room"),
            ("stock_reverb", "stock", "Built-in reverb", "Tight Room"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Tight kick-to-bass clarity", "Metal Kick Gate"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Tight Duck"),
        ],
        "color_fx": [
            ("neural_amp_modeler", "free", "High-gain 5150 / Rectifier neural guitar & bass amp", "High-Gain 5150 Amp"),
            ("wolf_shaper", "free", "Aggressive metal bass overdrive & clank", "Metal Clank Drive"),
            ("stock_saturator", "stock", "Built-in saturation", "High-Gain Drive"),
        ],
    },
    "hiphop": {
        "sub_bass": [
            ("chow_kick", "free", "Punchy tuned 808 / boom-bap sub bass", "Boom-Bap 808 Sub"),
            ("vital", "free", "Deep warm hip-hop sub bass", "Warm Hip-Hop Sub"),
            ("stock_sub", "stock", "Built-in sub", "Hip-Hop Sub"),
        ],
        "mid_bass": [
            ("ample_bass_p_lite", "free", "Warm sampled-style boom-bap electric bass", "Boom-Bap Bass"),
            ("vital", "free", "Saturated modern hip-hop bass", "Hip-Hop Bass"),
            ("stock_mid_bass", "stock", "Built-in bass", "Hip-Hop Bass"),
        ],
        "chords_pad": [
            ("dexed", "free", "Soulful sampled-style Rhodes & DX7 chords", "Boom-Bap Rhodes"),
            ("decent_sampler", "free", "Dusty piano, strings & vintage soul samples", "Soul Sample Keys"),
            ("stock_pad", "stock", "Built-in keys", "Boom-Bap Chords"),
        ],
        "lead_arp": [
            ("dexed", "free", "Classic G-funk / hip-hop synth whistle & keys", "Hip-Hop Lead"),
            ("surge_xt", "free", "West-coast / modern hip-hop synth lead", "Synth Lead"),
            ("stock_lead", "stock", "Built-in lead", "Hip-Hop Lead"),
        ],
        "drums": [
            ("avl_drumkits", "free", "Punchy acoustic breakbeat / boom-bap drum kit", "Boom-Bap Break Kit"),
            ("chow_kick", "free", "Hard-hitting hip-hop kick synthesizer", "Hip-Hop Kick"),
            ("stock_drums", "stock", "Built-in drums", "Boom-Bap Kit"),
        ],
        "filter_fx": [
            ("filt_r", "free", "Classic MPC low-pass sample filter", "MPC Sample Filter"),
            ("stock_filter", "stock", "Built-in filter", "Sample Filter"),
        ],
        "space_fx": [
            ("dragonfly_reverb", "free", "Warm vintage studio room for boom-bap", "Vintage Room"),
            ("valhalla_supermassive", "free", "Spacious modern hip-hop ad-lib throws", "Ad-Lib Space"),
            ("stock_reverb", "stock", "Built-in reverb", "Studio Room"),
        ],
        "sidechain_fx": [
            ("gate_12", "free", "Classic J Dilla / boom-bap kick pump", "Boom-Bap Pump"),
            ("stock_sidechain", "stock", "Built-in sidechain", "Kick Pump"),
        ],
        "color_fx": [
            ("chow_tape", "free", "Dusty SP-1200 / vinyl tape crunch & warmth", "Vinyl Tape Warmth"),
            ("wolf_shaper", "free", "Punchy drum & 808 saturation", "808 Grit"),
            ("stock_saturator", "stock", "Built-in saturation", "Warm Crunch"),
        ],
    },
}


# ---------------------------------------------------------------------------
# 1. scan_installed_plugins — Real macOS + Extra Paths Scanner
# ---------------------------------------------------------------------------

_EXT_TO_FORMAT: dict[str, str] = {
    ".vst3": "VST3",
    ".component": "AU",
    ".clap": "CLAP",
}


def _hypnomix_home() -> Path:
    return Path(os.environ.get("HYPNOMIX_HOME") or "~/.hypnomix").expanduser()


def _safe_iterdir(directory: Path) -> list[Path]:
    try:
        if directory.exists() and directory.is_dir():
            return sorted(directory.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        pass
    return []


def _collect_plugin_bundles(roots: list[Path]) -> list[tuple[Path, str]]:
    """Collect `(bundle_path, format_name)` from plugin root dirs or direct bundle paths."""
    found: list[tuple[Path, str]] = []
    for root in roots:
        if not root.exists():
            continue
        suffix = root.suffix.lower()
        if suffix in _EXT_TO_FORMAT:
            found.append((root, _EXT_TO_FORMAT[suffix]))
            continue
        if not root.is_dir():
            continue
        for entry in _safe_iterdir(root):
            esuf = entry.suffix.lower()
            if esuf in _EXT_TO_FORMAT:
                found.append((entry, _EXT_TO_FORMAT[esuf]))
            elif entry.is_dir() and not entry.name.startswith("."):
                # One-level vendor subdirectories (e.g. MeldaProduction/, Black Rooster Audio/)
                for sub in _safe_iterdir(entry):
                    ssuf = sub.suffix.lower()
                    if ssuf in _EXT_TO_FORMAT:
                        found.append((sub, _EXT_TO_FORMAT[ssuf]))
    return found


def _match_plugin_spec(stem_lower: str) -> dict[str, Any] | None:
    """Match a plugin filename stem (lowercase) against `_PLUGIN_SPECS`."""
    # Clean iZotope AU hook naming: `iZNeutron5AUHook` -> `izneutron5auhook`
    cleaned = stem_lower.strip()
    for spec in _PLUGIN_SPECS:
        excludes = spec.get("exclude") or []
        if any(ex in cleaned for ex in excludes):
            continue
        if spec.get("exact_stem"):
            # Avoid false positives like "bottom" matching "ott"
            tokens = re.split(r"[^a-z0-9]+", cleaned)
            if any(pat in tokens for pat in spec["patterns"]):
                return spec
            continue
        for pat in spec["patterns"]:
            if pat in cleaned:
                return spec
    return None


def _scan_ableton(apps_dirs: list[Path]) -> tuple[str | None, str | None]:
    """Scan `/Applications` (and any extra_paths) for `Ableton Live*.app`."""
    best_edition: str | None = None
    best_path: str | None = None
    # Prefer Suite > Standard > Intro > Lite, and higher version number
    tier_score = {"suite": 4, "standard": 3, "intro": 2, "lite": 1}

    def _rank(name: str) -> tuple[int, int]:
        low = name.lower()
        ver_m = re.search(r"live\s*(\d+)", low)
        ver = int(ver_m.group(1)) if ver_m else 0
        t = 0
        for k, v in tier_score.items():
            if k in low:
                t = v
                break
        return (t, ver)

    candidates: list[Path] = []
    for root in apps_dirs:
        if not root.exists():
            continue
        if root.suffix.lower() == ".app" and "ableton live" in root.name.lower():
            candidates.append(root)
            continue
        if root.is_dir():
            for entry in _safe_iterdir(root):
                if entry.name.lower().startswith("ableton live") and entry.suffix.lower() == ".app":
                    candidates.append(entry)

    if candidates:
        candidates.sort(key=lambda p: _rank(p.stem), reverse=True)
        best_edition = candidates[0].stem
        best_path = str(candidates[0])
    return best_edition, best_path


def _scan_models(models_dir: Path) -> dict[str, dict[str, Any]]:
    """Scan `~/.hypnomix/models/` for installed local AI audio models."""
    models: dict[str, dict[str, Any]] = {}
    dir_entries = {e.name.lower(): e for e in _safe_iterdir(models_dir)}
    for spec in _AI_MODEL_SPECS:
        found_path: str | None = None
        for d in spec["dirs"]:
            if d.lower() in dir_entries:
                found_path = str(dir_entries[d.lower()])
                break
        pkg_installed = False
        if not found_path:
            try:
                pkg_installed = importlib.util.find_spec(spec["pkg"]) is not None
            except Exception:
                pkg_installed = False
        models[spec["id"]] = {
            "id": spec["id"],
            "name": spec["name"],
            "installed": bool(found_path or pkg_installed),
            "path": found_path,
            "role": spec["role"],
        }
    return models


def scan_installed_plugins(
    extra_paths: list[str] | None = None,
    *,
    include_system_paths: bool = True,
    apps_dir: str | Path | None = None,
    models_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Scan macOS audio plugin folders, Ableton Live, and `~/.hypnomix/models/`.

    Parameters
    ----------
    extra_paths:
        Optional list of additional directories or plugin bundle paths to scan
        (useful for custom plugin folders and deterministic tests).
    include_system_paths:
        When True (default), scans the standard macOS VST3/AU/CLAP folders and
        `/Applications`. Set False in unit tests to scan only `extra_paths`.

    Returns
    -------
    dict with keys:
      - `plugins`: list of `{key, name, formats, tier, licensed, category, path}`
      - `ableton_edition`: str or None (e.g. `"Ableton Live 12 Suite"`)
      - `models`: dict of AI model statuses keyed by model id
      - `by_key`: dict mapping canonical plugin key -> plugin dict
    """
    plugin_roots: list[Path] = []
    app_roots: list[Path] = []

    if include_system_paths:
        plugin_roots.extend([
            Path("/Library/Audio/Plug-Ins/VST3"),
            Path.home() / "Library" / "Audio" / "Plug-Ins" / "VST3",
            Path("/Library/Audio/Plug-Ins/Components"),
            Path.home() / "Library" / "Audio" / "Plug-Ins" / "Components",
            Path("/Library/Audio/Plug-Ins/CLAP"),
            Path.home() / "Library" / "Audio" / "Plug-Ins" / "CLAP",
        ])
        app_roots.append(Path(apps_dir) if apps_dir is not None else Path("/Applications"))
    elif apps_dir is not None:
        app_roots.append(Path(apps_dir))

    if extra_paths:
        for raw in extra_paths:
            p = Path(raw).expanduser()
            plugin_roots.append(p)
            app_roots.append(p)

    by_key: dict[str, dict[str, Any]] = {}
    for bundle_path, fmt in _collect_plugin_bundles(plugin_roots):
        spec = _match_plugin_spec(bundle_path.stem.lower())
        if spec is None:
            continue
        key = spec["key"]
        if key not in by_key:
            by_key[key] = {
                "key": key,
                "name": spec["name"],
                "formats": [fmt],
                "tier": spec["tier"],
                "licensed": spec["licensed"],
                "category": spec["category"],
                "path": str(bundle_path),
            }
        else:
            existing = by_key[key]
            if fmt not in existing["formats"]:
                existing["formats"].append(fmt)
                existing["formats"].sort()
            # Prefer VST3 path as primary if available
            if fmt == "VST3" and not str(existing["path"]).lower().endswith(".vst3"):
                existing["path"] = str(bundle_path)

    ableton_edition, ableton_path = _scan_ableton(app_roots)
    if ableton_edition:
        is_suite = "suite" in ableton_edition.lower()
        key = "ableton_live_suite" if is_suite else "ableton_live"
        by_key[key] = {
            "key": key,
            "name": ableton_edition,
            "formats": ["DAW"],
            "tier": "licensed",
            "licensed": True,
            "category": "daw",
            "path": ableton_path or "",
        }

    m_dir = Path(models_dir).expanduser() if models_dir is not None else (_hypnomix_home() / "models")
    models = _scan_models(m_dir)

    plugins_list = sorted(
        by_key.values(),
        key=lambda p: (0 if p["licensed"] else 1, p["name"].lower()),
    )

    return {
        "plugins": plugins_list,
        "ableton_edition": ableton_edition,
        "models": models,
        "by_key": by_key,
    }


# ---------------------------------------------------------------------------
# 4. recommend_for_genre — Smart Per-Role Chain & Upgrade Advisor
# ---------------------------------------------------------------------------

def _plugin_display_name(plugin_key: str, by_key: dict[str, Any]) -> str:
    if plugin_key in by_key and isinstance(by_key[plugin_key], dict):
        name = by_key[plugin_key].get("name")
        if name:
            return str(name)
    if plugin_key in FREE_PLUGIN_CATALOG:
        return str(FREE_PLUGIN_CATALOG[plugin_key]["name"])
    return _PLUGIN_DISPLAY_NAMES.get(plugin_key, plugin_key)


def _is_candidate_available(
    plugin_key: str,
    tier: str,
    daw_target: str,
    by_key: dict[str, Any],
    ableton_edition: str | None,
) -> bool:
    """Return True if `plugin_key` is usable on the user's machine for `daw_target`."""
    if plugin_key in _ABLETON_DEVICE_KEYS:
        if not _is_ableton_target(daw_target):
            return False
        # When targeting Ableton, native Suite devices are available if Suite is installed
        # OR when targeting Ableton generally without a non-Suite edition restriction.
        if ableton_edition:
            low = ableton_edition.lower()
            if "intro" in low or "lite" in low:
                return plugin_key in {"ableton_drum_rack", "ableton_auto_filter", "ableton_compressor_sc", "ableton_drift"}
        return True

    if plugin_key in _STOCK_FALLBACK_KEYS:
        return True

    return plugin_key in by_key


def recommend_for_genre(
    genre_id: str = "dubstep",
    daw_target: str = "ardour",
    installed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recommend the optimal installed plugin chain & missing free upgrades for a genre.

    Licensed commercial VSTs outrank free/stock plugins when installed and
    superior for a role. Missing free/open-source downloads are recommended ONLY
    when not already installed on the user's machine.
    """
    genre = str(genre_id or "dubstep").strip().lower()
    if genre not in GENRE_ROLE_RANKINGS:
        genre = "dubstep"

    target = _normalize_daw_target(daw_target)
    scan = installed if installed is not None else scan_installed_plugins()
    by_key: dict[str, Any] = scan.get("by_key") or {}
    ableton_edition: str | None = scan.get("ableton_edition")

    role_rankings = GENRE_ROLE_RANKINGS[genre]
    selected_chain: dict[str, dict[str, Any]] = {}
    licensed_upgrades: list[dict[str, Any]] = []
    missing_free_recommendations: list[dict[str, Any]] = []
    seen_missing_ids: set[str] = set()

    for role in SOUND_ROLES:
        candidates = role_rankings.get(role, [])
        chosen: tuple[int, str, str, str, str] | None = None

        for idx, (pkey, tier, why, preset_hint) in enumerate(candidates):
            if _is_candidate_available(pkey, tier, target, by_key, ableton_edition):
                chosen = (idx, pkey, tier, why, preset_hint)
                break

        if chosen is None:
            # Ultimate safety fallback
            chosen = (
                len(candidates),
                "stock_saturator",
                "stock",
                "Built-in DAW stock fallback",
                "Default",
            )

        chosen_idx, chosen_key, chosen_tier, chosen_why, chosen_preset = chosen
        chosen_name = _plugin_display_name(chosen_key, by_key)

        # Check whether this licensed plugin beats a lower-ranked free/stock option
        replaces_name: str | None = None
        if chosen_tier == "licensed":
            for other_key, other_tier, _, _ in candidates[chosen_idx + 1 :]:
                if other_key in _ABLETON_DEVICE_KEYS and not _is_ableton_target(target):
                    continue
                if other_tier in ("free", "stock"):
                    replaces_name = _plugin_display_name(other_key, by_key)
                    break

        beats_free = chosen_tier == "licensed" and replaces_name is not None

        selected_chain[role] = {
            "plugin": chosen_name,
            "key": chosen_key,
            "tier": chosen_tier,
            "installed": True,
            "beats_free": beats_free,
            "why": chosen_why,
            "preset_hint": chosen_preset,
        }

        if beats_free and replaces_name:
            licensed_upgrades.append({
                "role": role,
                "plugin": chosen_name,
                "replaces": replaces_name,
                "why": chosen_why,
            })

        # Look for free/open-source plugins ranked HIGHER than our chosen pick
        # that are NOT installed on this machine — genuine free upgrades!
        for pkey, tier, why, _ in candidates[:chosen_idx]:
            if tier != "free":
                continue
            if pkey in by_key or pkey in seen_missing_ids:
                continue
            cat = FREE_PLUGIN_CATALOG.get(pkey)
            if not cat:
                continue
            seen_missing_ids.add(pkey)
            missing_free_recommendations.append({
                "id": cat["id"],
                "name": cat["name"],
                "role": role,
                "license": cat["license"],
                "url": cat["url"],
                "why": cat["why"],
            })

    # Also surface any catalog free plugins explicitly tagged for this genre
    # whose role currently uses a stock fallback (never recommending installed plugins)
    for cat_id, cat in FREE_PLUGIN_CATALOG.items():
        if cat_id in by_key or cat_id in seen_missing_ids:
            continue
        if genre not in cat.get("genres", []):
            continue
        for role in cat.get("roles", []):
            entry = selected_chain.get(role)
            if entry and entry["tier"] == "stock":
                seen_missing_ids.add(cat_id)
                missing_free_recommendations.append({
                    "id": cat["id"],
                    "name": cat["name"],
                    "role": role,
                    "license": cat["license"],
                    "url": cat["url"],
                    "why": cat["why"],
                })
                break

    licensed_count = sum(1 for v in selected_chain.values() if v["tier"] == "licensed")
    free_count = sum(1 for v in selected_chain.values() if v["tier"] == "free")
    stock_count = sum(1 for v in selected_chain.values() if v["tier"] == "stock")
    missing_count = len(missing_free_recommendations)

    daw_label = "Ableton Live" if _is_ableton_target(target) else "HypnoMix Studio"
    if missing_count:
        upgrade_tail = f" ({missing_count} free/OSS upgrade{'s' if missing_count != 1 else ''} available)."
    else:
        upgrade_tail = " (all recommended free/OSS tools installed)."

    summary = (
        f"{daw_label} {genre} chain ready: {licensed_count} licensed pro VST"
        f"{'s' if licensed_count != 1 else ''}, {free_count} free/OSS, and "
        f"{stock_count} stock tool{'s' if stock_count != 1 else ''}{upgrade_tail}"
    )

    return {
        "genre": genre,
        "daw_target": target,
        "selected_chain": selected_chain,
        "licensed_upgrades": licensed_upgrades,
        "missing_free_recommendations": missing_free_recommendations,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 5. get_full_palette_report — Complete Cross-Genre & Inventory Report
# ---------------------------------------------------------------------------

def get_full_palette_report(
    genre_id: str = "dubstep",
    daw_target: str = "ardour",
    installed: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return full installed palette inventory, active genre recommendation, and 7-genre coverage."""
    scan = installed if installed is not None else scan_installed_plugins()
    plugins = scan.get("plugins") or []
    synths = [p for p in plugins if p.get("category") == "synth"]
    licensed_installed = [p for p in plugins if p.get("licensed")]
    free_installed = [p for p in plugins if not p.get("licensed")]

    recommendation = recommend_for_genre(
        genre_id=genre_id,
        daw_target=daw_target,
        installed=scan,
    )

    all_genres_coverage: dict[str, dict[str, int]] = {}
    is_ableton = _is_ableton_target(daw_target)
    for g in GENRE_IDS:
        g_rec = recommendation if g == recommendation["genre"] else recommend_for_genre(
            genre_id=g,
            daw_target=daw_target,
            installed=scan,
        )
        chain = g_rec["selected_chain"]
        ready_roles = sum(
            1
            for info in chain.values()
            if info["tier"] in ("licensed", "free")
            or (is_ableton and info.get("key") in _ABLETON_DEVICE_KEYS)
        )
        all_genres_coverage[g] = {
            "ready_roles": ready_roles,
            "total_roles": len(SOUND_ROLES),
            "missing_free_count": len(g_rec["missing_free_recommendations"]),
        }

    return {
        "synths": synths,
        "models": scan.get("models") or {},
        "licensed_installed": licensed_installed,
        "free_installed": free_installed,
        "ableton_edition": scan.get("ableton_edition"),
        "recommendation": recommendation,
        "all_genres_coverage": all_genres_coverage,
    }
