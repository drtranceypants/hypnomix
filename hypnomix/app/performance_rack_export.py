#!/usr/bin/env python3
"""Build and install the native Live Performance Rack (.adg) and HypnoMix Entrancer (.amxd).

  python -m hypnomix.app.performance_rack_export              install both presets into your Live User Library
  python -m hypnomix.app.performance_rack_export --out DIR    install into a custom User Library root

Generates two complementary presets in Live's User Library:
  1. Presets/Audio Effects/Audio Effect Rack/HypnoMix Performance Rack.adg
     A 100% native Live 11/12 Audio Effect Rack with 16 color-coded Macro Knobs, 7 Macro Variations
     (starting with Clean Flat (Reset) where Filter Wet = 70%), a 3-Band DJ Isolator (FilterEQ3),
     dual 24 dB/oct AutoFilter DJ sweep stage with 70% wet/dry blend, Washout HP lift + space swell,
     Analog Saturator, Sub-Protected Cabinet-Contoured Overdrive, Quadrature Phaser-Flanger,
     Utility Width & Bass Mono, Tempo-Synced Ping-Pong Delay, Hybrid Shimmer Reverb (+12st),
     and Rhythmic 1/4-Note Bus Pump (Compressor2 + synced 1/4 ducker).
  2. Presets/Audio Effects/Max Audio Effect/HypnoMix Entrancer.amxd
     The all-in-one Max for Live DSP performance rack featuring per-knob character menus,
     3-band Linkwitz-Riley isolator + kills, quantized Drop button, and Master Preset selector.
"""
import argparse
import gzip
import xml.etree.ElementTree as ET
from pathlib import Path

from hypnomix.app import entrancerdevice as ED


def _write_whole(path, data):
    """Bytes to `path` whole or not at all (a temporary file swapped in): Live never finds a cut-off rack or device."""
    import os
    from hypnomix.core.atomic import replace
    p = Path(path)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return p

RACK_NAME = "HypnoMix Performance Rack"
RACK_FILE = f"{RACK_NAME}.adg"
ENTRANCER_RACK_NAME = "HypnoMix Entrancer Rack"
ENTRANCER_RACK_FILE = f"{ENTRANCER_RACK_NAME}.adg"

MACRO_NAMES = (
    "DJ Filter",
    "Filter Wet",
    "Resonance",
    "LFO Drift",
    "Washout",
    "Reverb Mix",
    "Reverb Size",
    "Shimmer",
    "Delay Mix",
    "Delay FB",
    "Phaser",
    "Stereo Width",
    "Pump 1/4",
    "Saturation",
    "Distortion",
    "Dry/Wet",
)

# MIDI 0..127 macro scale: 63.5 = 50% center, 88.9 = 70.0%, 31.75 = 25.0%, 57.15 = 45.0%
FILTER_WET_DEFAULT_70 = 88.9

MACRO_DEFAULTS = (
    63.5,                   # 0  DJ Filter (center = 0% ruler-flat)
    FILTER_WET_DEFAULT_70,  # 1  Filter Wet (70% default)
    31.75,                  # 2  Resonance (25%)
    0.0,                    # 3  LFO Drift (0%)
    0.0,                    # 4  Washout (0%)
    0.0,                    # 5  Reverb Mix (0%)
    88.9,                   # 6  Reverb Size (70%)
    0.0,                    # 7  Shimmer (0%)
    0.0,                    # 8  Delay Mix (0%)
    57.15,                  # 9  Delay FB (45%)
    0.0,                    # 10 Phaser (0%)
    63.5,                   # 11 Stereo Width (50% = 100% unity stereo; 0=Mono, 127=200%)
    0.0,                    # 12 Pump 1/4 (0%)
    0.0,                    # 13 Saturation (0%)
    0.0,                    # 14 Distortion (0%)
    127.0,                  # 15 Dry/Wet (100%)
)

MACRO_COLORS = (
    14, 14, 14, 14,   # Filter group: warm gold
    58,               # Washout: coral
    41, 41, 43,       # Reverb & Shimmer: sky / ice blue
    26, 26,           # Delay: teal
    48,               # Phaser: violet
    22,               # Stereo Width: emerald
    9,                # Pump 1/4: amber
    4, 3,             # Saturation & Distortion: orange / crimson
    60,               # Dry/Wet: silver
)

MACRO_ANNOTATIONS = (
    "One-knob 24 dB/oct DJ filter: left sweeps LPF down to 24 Hz sub, center is flat, right sweeps HPF to 6.8 kHz.",
    "Wet/dry blend of the DJ filter stage (defaults to 70% for punchy club sweeps).",
    "DJ filter resonance peak with headroom protection.",
    "Synced multi-bar LFO drift across the active DJ filter.",
    "Unity-loudness DJ transition macro: lifts HPF while swelling diffuse washout reverb.",
    "Algorithmic Hall & Shimmer reverb wet level.",
    "Reverb decay time and chamber size.",
    "+12 semitone octave shimmer halo inside the reverb tank.",
    "Tempo-synced 1/8 x 3/16 ping-pong delay wet level.",
    "Bidirectional delay feedback for dub trails and rhythmic repeats.",
    "Stereo quadrature resonant phaser wet mix (bass-safe above 120 Hz).",
    "Stereo width imager (center = 100% natural stereo, left = mono, right = 200% wide) with 120 Hz Bass Mono.",
    "Rhythmic 1/4-note sidechain bus pump and glue.",
    "Pre-FX analog tape/tube saturation with automatic level trim.",
    "Sub-protected cabinet-contoured overdrive distortion with zero harsh fizz.",
    "Overall parallel dry/wet crossfade for the entire Performance Rack.",
)


def _pct(p):
    return round(float(p) * 1.27, 4)


MACRO_VARIATIONS = (
    ("Clean Flat (Reset)", list(MACRO_DEFAULTS)),
    ("Trance Drift", [
        63.5, FILTER_WET_DEFAULT_70, _pct(32), _pct(38), 0.0,
        _pct(26), _pct(78), _pct(18), _pct(22), _pct(52),
        _pct(18), _pct(68), _pct(32), _pct(18), 0.0, 127.0,
    ]),
    ("Euphoric Shimmer", [
        _pct(54), FILTER_WET_DEFAULT_70, _pct(28), _pct(25), 0.0,
        _pct(42), _pct(88), _pct(68), _pct(26), _pct(56),
        _pct(16), _pct(74), _pct(24), _pct(15), 0.0, 127.0,
    ]),
    ("Deep House Warm", [
        _pct(41), FILTER_WET_DEFAULT_70, _pct(30), _pct(18), 0.0,
        _pct(18), _pct(62), 0.0, _pct(18), _pct(48),
        _pct(12), _pct(58), _pct(36), _pct(34), _pct(6), 127.0,
    ]),
    ("Berlin Warehouse", [
        _pct(46), _pct(75), _pct(42), _pct(15), 0.0,
        _pct(24), _pct(74), 0.0, _pct(24), _pct(60),
        _pct(8), _pct(55), _pct(48), _pct(38), _pct(34), 127.0,
    ]),
    ("Dub Echo Wash", [
        _pct(57), FILTER_WET_DEFAULT_70, _pct(36), _pct(22), _pct(18),
        _pct(34), _pct(82), _pct(12), _pct(44), _pct(74),
        _pct(24), _pct(66), _pct(16), _pct(26), _pct(8), 127.0,
    ]),
    ("Velvet Shoegaze", [
        _pct(44), FILTER_WET_DEFAULT_70, _pct(24), _pct(30), _pct(12),
        _pct(52), _pct(90), _pct(56), _pct(32), _pct(62),
        _pct(32), _pct(76), 0.0, _pct(32), _pct(28), 127.0,
    ]),
)


def _fmt(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return f"{v:.10g}"
    return str(v)


def _sub(parent, tag, value=None, **attrib):
    a = dict(attrib)
    if value is not None:
        a["Value"] = _fmt(value)
    return ET.SubElement(parent, tag, a)


def _add_key_midi(param_el, macro_idx):
    km = ET.SubElement(param_el, "KeyMidi")
    _sub(km, "PersistentKeyString", "")
    _sub(km, "IsNote", False)
    _sub(km, "Channel", 16)
    _sub(km, "NoteOrController", int(macro_idx))
    _sub(km, "LowerRangeNote", -1)
    _sub(km, "UpperRangeNote", -1)
    _sub(km, "ControllerMapMode", 0)


def _bool_param(parent, tag, manual, min_cc=64, max_cc=127, macro=None):
    el = ET.SubElement(parent, tag)
    _sub(el, "LomId", 0)
    if macro is not None:
        _add_key_midi(el, macro)
    _sub(el, "Manual", bool(manual))
    at = ET.SubElement(el, "AutomationTarget", {"Id": "0"})
    _sub(at, "LockEnvelope", 0)
    th = ET.SubElement(el, "MidiCCOnOffThresholds")
    _sub(th, "Min", min_cc)
    _sub(th, "Max", max_cc)
    return el


def _enum_param(parent, tag, manual, min_v, max_v, macro=None):
    el = ET.SubElement(parent, tag)
    _sub(el, "LomId", 0)
    if macro is not None:
        _add_key_midi(el, macro)
    _sub(el, "Manual", manual)
    at = ET.SubElement(el, "AutomationTarget", {"Id": "0"})
    _sub(at, "LockEnvelope", 0)
    rng = ET.SubElement(el, "MidiControllerRange")
    _sub(rng, "Min", min_v)
    _sub(rng, "Max", max_v)
    return el


def _float_param(parent, tag, manual, min_v, max_v, macro=None):
    el = ET.SubElement(parent, tag)
    _sub(el, "LomId", 0)
    if macro is not None:
        _add_key_midi(el, macro)
    _sub(el, "Manual", manual)
    rng = ET.SubElement(el, "MidiControllerRange")
    _sub(rng, "Min", min_v)
    _sub(rng, "Max", max_v)
    at = ET.SubElement(el, "AutomationTarget", {"Id": "0"})
    _sub(at, "LockEnvelope", 0)
    mt = ET.SubElement(el, "ModulationTarget", {"Id": "0"})
    _sub(mt, "LockEnvelope", 0)
    return el


def _default_preset_ref(parent, tag, device_id_name):
    outer = ET.SubElement(parent, tag)
    holder = ET.SubElement(outer, "Value") if tag == "LastPresetRef" else outer
    ref = ET.SubElement(holder, "AbletonDefaultPresetRef", {"Id": "0"})
    fref = ET.SubElement(ref, "FileRef")
    _sub(fref, "RelativePathType", 0)
    _sub(fref, "RelativePath", "")
    _sub(fref, "Path", "")
    _sub(fref, "Type", 2)
    _sub(fref, "LivePackName", "")
    _sub(fref, "LivePackId", "")
    _sub(fref, "OriginalFileSize", 0)
    _sub(fref, "OriginalCrc", 0)
    _sub(fref, "SourceHint", "")
    ET.SubElement(ref, "DeviceId", {"Name": device_id_name})


def _device_common_header(dev, device_id_name, user_name="", annotation="", on_manual=True, on_macro=None,
                          on_min=64, on_max=127, expanded=False, folded=False):
    _sub(dev, "LomId", 0)
    _sub(dev, "LomIdView", 0)
    _sub(dev, "IsExpanded", expanded)
    _sub(dev, "BreakoutIsExpanded", False)
    _bool_param(dev, "On", on_manual, min_cc=on_min, max_cc=on_max, macro=on_macro)
    _sub(dev, "ModulationSourceCount", 0)
    ET.SubElement(dev, "ParametersListWrapper", {"LomId": "0"})
    ET.SubElement(dev, "Pointee", {"Id": "0"})
    _sub(dev, "LastSelectedTimeableIndex", 0)
    _sub(dev, "LastSelectedClipEnvelopeIndex", 0)
    if device_id_name is not None:
        _default_preset_ref(dev, "LastPresetRef", device_id_name)
    else:
        lpr = ET.SubElement(dev, "LastPresetRef")
        ET.SubElement(lpr, "Value")
    ET.SubElement(dev, "LockedScripts")
    _sub(dev, "IsFolded", folded)
    _sub(dev, "ShouldShowPresetName", bool(user_name))
    _sub(dev, "UserName", user_name)
    _sub(dev, "Annotation", annotation)
    sc = ET.SubElement(dev, "SourceContext")
    ET.SubElement(sc, "Value")
    _sub(dev, "MpePitchBendUsesTuning", True)
    _sub(dev, "ViewData", "{}")
    _sub(dev, "OverwriteProtectionNumber", 3077)


def _wrap_ableton_device_preset(parent, preset_id, device_tag, user_name="", annotation="", on_manual=True,
                                on_macro=None, on_min=64, on_max=127, expanded=False, folded=False):
    adp = ET.SubElement(parent, "AbletonDevicePreset", {"Id": str(preset_id)})
    _sub(adp, "OverwriteProtectionNumber", 3077)
    dev_wrap = ET.SubElement(adp, "Device")
    dev = ET.SubElement(dev_wrap, device_tag, {"Id": "0"})
    _device_common_header(dev, device_tag, user_name=user_name, annotation=annotation, on_manual=on_manual,
                          on_macro=on_macro, on_min=on_min, on_max=on_max, expanded=expanded, folded=folded)
    _default_preset_ref(adp, "PresetRef", device_tag)
    return dev


def _add_sidechain_block(dev):
    sc = ET.SubElement(dev, "SideChain")
    _bool_param(sc, "OnOff", False)
    ri = ET.SubElement(sc, "RoutedInput")
    rt = ET.SubElement(ri, "Routable")
    _sub(rt, "Target", "AudioIn/None")
    _sub(rt, "UpperDisplayString", "No Input")
    _sub(rt, "LowerDisplayString", "")
    mpe = ET.SubElement(rt, "MpeSettings")
    _sub(mpe, "ZoneType", 0)
    _sub(mpe, "FirstNoteChannel", 1)
    _sub(mpe, "LastNoteChannel", 15)
    _sub(rt, "MpePitchBendUsesTuning", True)
    _float_param(ri, "Volume", 1.0, 0.0003162277571, 15.8489332)
    _float_param(sc, "DryWet", 1.0, 0.0, 1.0)


def _build_filter_eq3(parent, preset_id):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "FilterEQ3",
        user_name="3-Band Isolator (EqThree)",
        annotation="48 dB/oct 3-band DJ isolator with Low/Mid/High kills (250 Hz / 2.5 kHz).",
        expanded=True,
    )
    _float_param(dev, "GainLo", 1.0, 0.0003162277571, 1.99526238)
    _float_param(dev, "GainMid", 1.0, 0.0003162277571, 1.99526238)
    _float_param(dev, "GainHi", 1.0, 0.0003162277571, 1.99526238)
    _float_param(dev, "FreqLo", 250.0, 50.0, 2000.0)
    _float_param(dev, "FreqHi", 2500.0, 200.0, 18000.0)
    _bool_param(dev, "LowOn", True)
    _bool_param(dev, "MidOn", True)
    _bool_param(dev, "HighOn", True)
    _enum_param(dev, "Slope", 1, 0, 1)  # 1 = 48 dB/oct steep DJ isolator slope
    _sub(dev, "FlatResponse", True)


def _build_auto_filter(parent, preset_id, user_name, filter_type, cutoff_manual, cutoff_min, cutoff_max,
                       cutoff_macro=None, on_manual=True, on_macro=None, on_min=64, on_max=127,
                       res_macro=None, lfo_macro=None):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "AutoFilter",
        user_name=user_name,
        on_manual=on_manual, on_macro=on_macro, on_min=on_min, on_max=on_max,
        folded=True,
    )
    _sub(dev, "LegacyMode", False)
    _enum_param(dev, "LegacyFilterType", 0, 0, 3)
    _enum_param(dev, "FilterType", filter_type, 0, 4)  # 0 = Low-Pass, 1 = High-Pass
    _enum_param(dev, "CircuitLpHp", 1, 0, 4)           # 1 = OSR analog-modeled ZDF SVF
    _enum_param(dev, "CircuitBpNoMo", 0, 0, 1)
    _bool_param(dev, "Slope", True)                    # True = 24 dB/oct 4-pole slope
    _float_param(dev, "Cutoff", cutoff_manual, cutoff_min, cutoff_max, macro=cutoff_macro)
    _sub(dev, "CutoffLimit", 135)
    _float_param(dev, "LegacyQ", 0.70710678, 0.200000003, 3.0)
    _float_param(dev, "Resonance", 0.25, 0.0, 0.85, macro=res_macro)
    _float_param(dev, "Morph", 0.0, 0.0, 1.0)
    _float_param(dev, "Drive", 0.0, 0.0, 24.0)
    _float_param(dev, "ModHub", 0.0, -127.0, 127.0)
    _float_param(dev, "Attack", 6.0, 0.1000000015, 30.0)
    _float_param(dev, "Release", 200.0, 0.1000000015, 400.0)
    _float_param(dev, "LfoAmount", 0.0, 0.0, 18.0 if lfo_macro is not None else 30.0, macro=lfo_macro)
    lfo = ET.SubElement(dev, "Lfo")
    _enum_param(lfo, "Type", 0, 0, 6)
    _float_param(lfo, "Frequency", 0.08, 0.009999999776, 10.0)
    _enum_param(lfo, "RateType", 1, 0, 1)              # 1 = Tempo-synced multi-bar LFO
    _float_param(lfo, "BeatRate", 18, 0, 21)           # 4-8 bar slow hypnotic drift
    _enum_param(lfo, "StereoMode", 0, 0, 1)
    _float_param(lfo, "Spin", 0.0, 0.0, 0.5)
    _float_param(lfo, "Phase", 0.0, 0.0, 360.0)
    _float_param(lfo, "Offset", 0.0, 0.0, 360.0)
    _bool_param(lfo, "IsOn", True)
    _bool_param(lfo, "Quantize", False)
    _enum_param(lfo, "BeatQuantize", 2, 0, 9)
    _float_param(lfo, "NoiseWidth", 0.5, 0.0, 1.0)
    _add_sidechain_block(dev)


def _build_saturator(parent, preset_id, sat_macro=13):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "Saturator",
        user_name="Analog Saturation",
        on_manual=False, on_macro=sat_macro, on_min=1, on_max=127,
        folded=True,
    )
    _float_param(dev, "PreDrive", 0.0, 0.0, 18.0, macro=sat_macro)
    _bool_param(dev, "PreDcFilter", True)
    _enum_param(dev, "Type", 0, 0, 7)                  # 0 = Analog Clip
    _bool_param(dev, "ColorOn", True)
    _float_param(dev, "BaseDrive", 0.0, -36.0, 36.0)
    _float_param(dev, "ColorFrequency", 950.0, 30.0, 18500.0)
    _float_param(dev, "ColorWidth", 0.45, 0.0, 1.0)
    _float_param(dev, "ColorDepth", 2.5, -24.0, 24.0)
    _enum_param(dev, "PostClip", 1, 0, 2)
    _float_param(dev, "PostDrive", 0.0, 0.0, -9.0, macro=sat_macro)  # auto-compensates loudness
    _float_param(dev, "DryWet", 1.0, 0.0, 1.0)
    _float_param(dev, "BassShaperThreshold", -50.0, -50.0, 0.0)
    _float_param(dev, "WsDrive", 1.0, 0.0, 1.0)
    _float_param(dev, "WsLin", 0.5, 0.0, 1.0)
    _float_param(dev, "WsCurve", 0.0, 0.0, 1.0)
    _float_param(dev, "WsDamp", 0.0, 0.0, 1.0)
    _float_param(dev, "WsPeriod", 0.0, 0.0, 1.0)
    _float_param(dev, "WsDepth", 0.0, 0.0, 1.0)
    _sub(dev, "Oversampling", True)


def _build_overdrive(parent, preset_id, dist_macro=14):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "Overdrive",
        user_name="Cabinet Distortion",
        annotation="Sub-protected (>130 Hz) cabinet-contoured (<4.8 kHz) distortion with zero harsh fizz.",
        on_manual=False, on_macro=dist_macro, on_min=1, on_max=127,
        folded=True,
    )
    _float_param(dev, "MidFreq", 920.0, 50.0, 20000.0)
    _float_param(dev, "BandWidth", 4.5, 0.5, 9.0)
    _float_param(dev, "Drive", 15.0, 15.0, 70.0, macro=dist_macro)
    _float_param(dev, "DryWet", 0.0, 0.0, 75.0, macro=dist_macro)
    _float_param(dev, "Tone", 38.0, 0.0, 100.0)
    _float_param(dev, "PreserveDynamics", 0.55, 0.0, 1.0)


def _build_phaser_new(parent, preset_id, phaser_macro=10):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "PhaserNew",
        user_name="Quadrature Phaser",
        on_manual=False, on_macro=phaser_macro, on_min=1, on_max=127,
        folded=True,
    )
    _float_param(dev, "Modulation_Amount", 0.72, 0.0, 1.0)
    _enum_param(dev, "Modulation_Waveform", 1, 0, 9)
    _float_param(dev, "Modulation_Frequency", 0.25, 0.01000000071, 39.9999962)
    _float_param(dev, "Modulation_Frequency2", 0.25, 0.01000000071, 39.9999962)
    _bool_param(dev, "Modulation_Sync", True)
    _bool_param(dev, "Modulation_Sync2", True)
    _float_param(dev, "Modulation_SyncedRate", 4, 0, 21)
    _float_param(dev, "Modulation_SyncedRate2", 6, 0, 21)
    _float_param(dev, "Modulation_PhaseOffset", 90.0, 0.0, 360.0)
    _bool_param(dev, "Modulation_SpinEnabled", True)
    _float_param(dev, "Modulation_Spin", 0.25, 0.0, 0.5)
    _float_param(dev, "Modulation_DutyCycle", 0.0, -1.0, 1.0)
    _float_param(dev, "Modulation_LfoBlend", 0.0, 0.0, 1.0)
    _bool_param(dev, "Modulation_EnvelopeEnabled", False)
    _float_param(dev, "Modulation_EnvelopeAmount", 0.0, -1.0, 1.0)
    _float_param(dev, "Modulation_EnvelopeAttack", 0.006000000052, 0.00009999999747, 0.02999999933)
    _float_param(dev, "Modulation_EnvelopeRelease", 0.200000003, 0.00009999999747, 0.400000006)
    _enum_param(dev, "Mode", 0, 0, 2)
    _float_param(dev, "Notches", 4, 1, 42)
    _float_param(dev, "FlangerDelayTime", 0.002500000177, 0.0001000000193, 0.02000000142)
    _float_param(dev, "DoublerDelayTime", 0.07999999821, 0.02000000142, 0.1500000209)
    _float_param(dev, "ModulationBlend", 0.0, 0.0, 1.0)
    _float_param(dev, "CenterFrequency", 1150.0, 70.0, 18500.0)
    _float_param(dev, "Spread", 0.55, 0.0, 1.0)
    _float_param(dev, "Feedback", 0.45, 0.0, 0.9900000095)
    _float_param(dev, "Warmth", 0.35, 0.0, 1.0)
    _float_param(dev, "SafeBassFrequency", 120.0, 4.99999952, 3000.00024)
    _bool_param(dev, "InvertWet", False)
    _float_param(dev, "OutputGain", 1.0, 0.0, 2.0)
    _float_param(dev, "DryWet", 0.0, 0.0, 0.75, macro=phaser_macro)


def _build_stereo_gain(parent, preset_id, width_macro=11):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "StereoGain",
        user_name="Width & Bass Mono",
        on_manual=True,
        folded=True,
    )
    _bool_param(dev, "PhaseInvertL", False)
    _bool_param(dev, "PhaseInvertR", False)
    _enum_param(dev, "ChannelMode", 1, 0, 3)
    _float_param(dev, "StereoWidth", 1.0, 0.0, 2.0, macro=width_macro)  # Macro 63.5 -> 1.0 (100% unity)
    _float_param(dev, "MidSideBalance", 1.0, 0.0, 1.0)
    _sub(dev, "MidSideBalanceOn", False)
    _bool_param(dev, "Mono", False)
    _bool_param(dev, "BassMono", True)
    _sub(dev, "BassMonoAudition", False)
    _float_param(dev, "BassMonoFrequency", 120.0, 50.0, 500.0)
    _float_param(dev, "Balance", 0.0, -1.0, 1.0)
    _float_param(dev, "Gain", 1.0, 0.0, 56.2341309)
    _float_param(dev, "LegacyGain", 0.0, -35.0, 35.0)
    _bool_param(dev, "Mute", False)
    _bool_param(dev, "DcFilter", True)
    _sub(dev, "LegacyMode", False)


def _build_delay(parent, preset_id, mix_macro=8, fb_macro=9):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "Delay",
        user_name="Tempo Ping-Pong Delay",
        on_manual=False, on_macro=mix_macro, on_min=1, on_max=127,
        folded=True,
    )
    _enum_param(dev, "DelayLine_SmoothingMode", 0, 0, 2)
    _bool_param(dev, "DelayLine_Link", False)
    _bool_param(dev, "DelayLine_PingPong", True)
    _bool_param(dev, "DelayLine_SyncL", True)
    _bool_param(dev, "DelayLine_SyncR", True)
    _float_param(dev, "DelayLine_TimeL", 0.25, 0.001000000047, 5.0)
    _float_param(dev, "DelayLine_TimeR", 0.375, 0.001000000047, 5.0)
    _float_param(dev, "DelayLine_SimpleDelayTimeL", 100.0, 1.0, 300.0)
    _float_param(dev, "DelayLine_SimpleDelayTimeR", 100.0, 1.0, 300.0)
    _float_param(dev, "DelayLine_PingPongDelayTimeL", 1.0, 1.0, 999.0)
    _float_param(dev, "DelayLine_PingPongDelayTimeR", 1.0, 1.0, 999.0)
    _enum_param(dev, "DelayLine_SyncedSixteenthL", 2, 0, 7)  # 1/8
    _enum_param(dev, "DelayLine_SyncedSixteenthR", 3, 0, 7)  # 3/16 dotted eighth
    _float_param(dev, "DelayLine_OffsetL", 0.0, -0.3330000043, 0.3330000043)
    _float_param(dev, "DelayLine_OffsetR", 0.0, -0.3330000043, 0.3330000043)
    _sub(dev, "DelayLine_CompatibilityMode", 0)
    _float_param(dev, "Feedback", 0.45, 0.0, 0.88, macro=fb_macro)
    _bool_param(dev, "Freeze", False)
    _bool_param(dev, "Filter_On", True)
    _float_param(dev, "Filter_Frequency", 1450.0, 49.9999962, 18000.0059)
    _float_param(dev, "Filter_Bandwidth", 5.5, 0.5, 9.0)
    _enum_param(dev, "Modulation_TimeMode", 0, 0, 5)
    _float_param(dev, "Modulation_Frequency", 0.35, 0.01000000071, 39.9999962)
    _float_param(dev, "Modulation_Time", 1.0, 0.1000000015, 200.0)
    _float_param(dev, "Modulation_SyncedRate", 4, 0, 21)
    _float_param(dev, "Modulation_Sixteenth", 16, 1, 64)
    _enum_param(dev, "Modulation_Waveform", 1, 0, 6)
    _float_param(dev, "Modulation_Morph", 0.0, -1.0, 1.0)
    _float_param(dev, "Modulation_AmountTime", 0.08, 0.0, 1.0)
    _float_param(dev, "Modulation_AmountFilter", 0.05, 0.0, 1.0)
    _float_param(dev, "DryWet", 0.0, 0.0, 0.55, macro=mix_macro)
    _sub(dev, "DryWetMode", 1)
    _sub(dev, "EcoProcessing", False)
    _sub(dev, "ShowLfo", False)


def _build_hybrid_reverb(parent, preset_id, mix_macro=5, size_macro=6, shimmer_macro=7):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "Hybrid",
        user_name="Shimmer & Hall Reverb",
        on_manual=False, on_macro=mix_macro, on_min=1, on_max=127,
        folded=True,
    )
    _sub(dev, "CurrentTab", 0)
    ir = ET.SubElement(dev, "ImpulseResponseHandler")
    ET.SubElement(ET.SubElement(ir, "SampleSlot"), "Value")
    ET.SubElement(ET.SubElement(ir, "SampleSlotTrueStereo"), "Value")
    _bool_param(dev, "PreDelay_Sync", False)
    _float_param(dev, "PreDelay_Time", 0.018, 0.0, 4.0)
    _float_param(dev, "PreDelay_Sixteenth", 2, 0, 16)
    _float_param(dev, "PreDelay_FeedbackTime", 0.0, 0.0, 0.9499999881)
    _float_param(dev, "PreDelay_FeedbackSixteenth", 0.0, 0.0, 0.9499999881)
    _sub(dev, "Convolution_IrPostProcessingOn", True)
    _sub(dev, "Convolution_IrAttackTime", 0.005)
    _sub(dev, "Convolution_IrDecayTime", 20)
    _sub(dev, "Convolution_IrSize", 0.85)
    _enum_param(dev, "Algorithm_Type", 2, 0, 4)        # 2 = Shimmer Hall
    _float_param(dev, "Algorithm_Delay", 0.0, 0.0, 1.0)
    _bool_param(dev, "Algorithm_Freeze", False)
    _bool_param(dev, "Algorithm_FreezeIn", False)
    _float_param(dev, "Algorithm_Decay", 4.2, 0.6, 16.0, macro=size_macro)
    _float_param(dev, "Algorithm_Size", 0.7, 0.15, 1.0, macro=size_macro)
    _float_param(dev, "Algorithm_Damping", 0.32, 0.0, 1.0)
    _float_param(dev, "Algorithm_Diffusion", 0.92, 0.0, 1.0)
    _float_param(dev, "Algorithm_Modulation", 0.45, 0.0, 1.0)
    _float_param(dev, "Algorithm_Shape", 0.5, 0.0, 1.0)
    _float_param(dev, "Algorithm_BassMultiplier", 0.85, 0.25, 4.0)
    _float_param(dev, "Algorithm_BassCrossover", 240.0, 79.9999924, 999.999878)
    _float_param(dev, "Algorithm_Shimmer", 0.0, 0.0, 0.85, macro=shimmer_macro)
    _float_param(dev, "Algorithm_PitchShift", 12, -12, 12)  # +12 semitones octave shimmer
    _float_param(dev, "Algorithm_TidesAmount", 0.35, 0.0, 1.0)
    _float_param(dev, "Algorithm_TidesRate", 12, 0, 29)
    _float_param(dev, "Algorithm_TidesWaveform", 0.5, 0.0, 1.0)
    _float_param(dev, "Algorithm_TidesPhaseOffset", 90.0, 0.0, 180.0)
    _float_param(dev, "Algorithm_Quartz_LowDamping", 0.6, 0.0, 1.0)
    _float_param(dev, "Algorithm_Quartz_Distance", 0.65, 0.0, 1.0)
    _float_param(dev, "Algorithm_Prism_HighMultiplier", 1.0, 0.1000000015, 4.99999952)
    _float_param(dev, "Algorithm_Prism_LowMultiplier", 1.0, 0.1000000015, 4.99999952)
    _float_param(dev, "Algorithm_Prism_CrossoverFrequency", 800.0, 399.999969, 5499.99951)
    _float_param(dev, "Algorithm_Prism_Sixth", 0.0, 0.0, 1.0)
    _float_param(dev, "Algorithm_Prism_Seventh", 0.0, 0.0, 1.0)
    _bool_param(dev, "Eq_On", True)
    _bool_param(dev, "Eq_PreAlgo", False)
    _enum_param(dev, "Eq_LowBandType", 0, 0, 1)
    _float_param(dev, "Eq_LowBandFrequency", 120.0, 19.9999981, 19999.9961)
    _float_param(dev, "Eq_LowBandGain", 1.0, 0.25, 4.0)
    _float_param(dev, "Eq_LowBandSlope", 1, 0, 9)
    _float_param(dev, "Eq_Peak1Frequency", 700.0, 19.9999981, 19999.9961)
    _float_param(dev, "Eq_Peak1Gain", 1.0, 0.25, 4.0)
    _float_param(dev, "Eq_Peak1Q", 0.7071067691, 0.1000000015, 4.0)
    _float_param(dev, "Eq_Peak2Frequency", 2400.0, 19.9999981, 19999.9961)
    _float_param(dev, "Eq_Peak2Gain", 1.0, 0.25, 4.0)
    _float_param(dev, "Eq_Peak2Q", 0.7071067691, 0.1000000015, 4.0)
    _enum_param(dev, "Eq_HighBandType", 1, 0, 1)
    _float_param(dev, "Eq_HighBandFrequency", 7200.0, 19.9999981, 19999.9961)
    _float_param(dev, "Eq_HighBandGain", 1.0, 0.25, 4.0)
    _float_param(dev, "Eq_HighBandSlope", 2, 0, 9)
    _float_param(dev, "Send", 1.0, 0.0, 1.0)
    _enum_param(dev, "Routing", 2, 0, 3)               # 2 = Pure Algorithmic (standalone, no external IR file needed)
    _float_param(dev, "ConvoAlgoBlend", 1.0, 0.0, 1.0)
    _float_param(dev, "Vintage", 0, 0, 4)
    _float_param(dev, "StereoWidth", 1.35, 0.0, 2.0)
    _bool_param(dev, "BassMono", True)
    _float_param(dev, "DryWet", 0.0, 0.0, 0.68, macro=mix_macro)


def _build_washout_reverb(parent, preset_id, wash_macro=4):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "Reverb",
        user_name="Washout Space",
        on_manual=False, on_macro=wash_macro, on_min=1, on_max=127,
        folded=True,
    )
    _float_param(dev, "PreDelay", 22.0, 0.5, 249.999969)
    _bool_param(dev, "BandHighOn", True)
    _bool_param(dev, "BandLowOn", True)
    _float_param(dev, "BandFreq", 1800.0, 49.9999962, 18000.0059)
    _float_param(dev, "BandWidth", 5.5, 0.5, 9.0)
    _bool_param(dev, "SpinOn", True)
    _float_param(dev, "EarlyReflectModFreq", 0.22, 0.07400000095, 1.29999983)
    _float_param(dev, "EarlyReflectModDepth", 14.0, 2.0, 55.0)
    _float_param(dev, "DiffuseDelay", 0.65, 0.0, 1.0)
    _bool_param(dev, "ShelfHighOn", True)
    _enum_param(dev, "HighFilterType", 1, 0, 1)
    _float_param(dev, "ShelfHiFreq", 4800.0, 19.9999981, 15999.998)
    _float_param(dev, "ShelfHiGain", 0.78, 0.200000003, 1.0)
    _bool_param(dev, "ShelfLowOn", True)
    _float_param(dev, "ShelfLoFreq", 190.0, 19.9999981, 15000.001)
    _float_param(dev, "ShelfLoGain", 0.25, 0.200000003, 1.0)
    _bool_param(dev, "ChorusOn", True)
    _float_param(dev, "SizeModFreq", 0.04, 0.01000000071, 8.0)
    _float_param(dev, "SizeModDepth", 0.12, 0.009999999776, 4.0)
    _float_param(dev, "DecayTime", 4800.0, 500.0, 8000.0)
    _float_param(dev, "AllPassGain", 0.62, 0.001000000047, 0.9599999785)
    _float_param(dev, "AllPassSize", 0.55, 0.05000000075, 1.0)
    _bool_param(dev, "FreezeOn", False)
    _bool_param(dev, "FlatOn", True)
    _bool_param(dev, "CutOn", True)
    _float_param(dev, "RoomSize", 210.0, 0.2220000029, 499.999939)
    _enum_param(dev, "SizeSmoothing", 2, 0, 2)
    _float_param(dev, "StereoSeparation", 105.0, 0.0, 120.0)
    _enum_param(dev, "RoomType", 2, 0, 3)
    _float_param(dev, "MixReflect", 1.2, 0.02999999933, 1.99530005)
    _float_param(dev, "MixDiffuse", 1.35, 0.02999999933, 1.99530005)
    _float_param(dev, "MixDirect", 0.0, 0.0, 0.62, macro=wash_macro)
    _sub(dev, "StereoSeparationOnDrySignal", True)


def _build_compressor2(parent, preset_id, pump_macro=12):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "Compressor2",
        user_name="Bus Pump Compressor",
        on_manual=False, on_macro=pump_macro, on_min=1, on_max=127,
        folded=True,
    )
    _float_param(dev, "Threshold", 0.85, 0.85, 0.12, macro=pump_macro)
    _float_param(dev, "Ratio", 6.0, 1.0, 20.0)
    _float_param(dev, "ExpansionRatio", 1.15, 1.0, 2.0)
    _float_param(dev, "Attack", 0.5, 0.009999999776, 1.0)
    _float_param(dev, "Release", 110.0, 1.0, 3000.0)
    _bool_param(dev, "AutoReleaseControlOnOff", False)
    _float_param(dev, "Gain", 0.0, -36.0, 36.0)
    _bool_param(dev, "GainCompensation", False)
    _float_param(dev, "DryWet", 0.0, 0.0, 0.72, macro=pump_macro)
    _enum_param(dev, "Model", 0, 0, 2)
    _enum_param(dev, "LegacyModel", 1, 0, 2)
    _bool_param(dev, "LogEnvelope", False)
    _enum_param(dev, "LegacyEnvFollowerMode", 0, 0, 2)
    _float_param(dev, "Knee", 6.0, 0.0, 18.0)
    _enum_param(dev, "LookAhead", 1, 0, 2)
    _bool_param(dev, "SideListen", False)
    _add_sidechain_block(dev)
    _bool_param(dev, "SideChainEq_On", True)
    _enum_param(dev, "SideChainEq_Mode", 1, 0, 5)
    _float_param(dev, "SideChainEq_Freq", 140.0, 30.0, 15000.0)
    _float_param(dev, "SideChainEq_Q", 0.7071067691, 0.1000000015, 12.0)
    _float_param(dev, "SideChainEq_Gain", 0.0, -15.0, 15.0)
    _sub(dev, "Live8LegacyMode", False)
    _sub(dev, "ViewMode", 1)
    _sub(dev, "IsOutputCurveVisible", False)
    _sub(dev, "RmsTimeShort", 8)
    _sub(dev, "RmsTimeLong", 250)
    _sub(dev, "ReleaseTimeShort", 15)
    _sub(dev, "ReleaseTimeLong", 1500)
    _sub(dev, "CrossfaderSmoothingTime", 10)


def _build_autopan_pumper(parent, preset_id, pump_macro=12):
    dev = _wrap_ableton_device_preset(
        parent, preset_id, "AutoPan",
        user_name="1/4 Sidechain Pump",
        annotation="Phase=0 deg synced 1/4-note stereo volume ducker for instant club bus pump without routing.",
        on_manual=False, on_macro=pump_macro, on_min=1, on_max=127,
        folded=True,
    )
    lfo = ET.SubElement(dev, "Lfo")
    _enum_param(lfo, "Type", 0, 0, 3)                  # Sine S-curve swell
    _float_param(lfo, "Frequency", 2.0, 0.05000000075, 90.0)
    _enum_param(lfo, "RateType", 1, 0, 1)              # 1 = Tempo-synced
    _float_param(lfo, "BeatRate", 6, 0, 21)            # 6 = 1/4 note
    _enum_param(lfo, "StereoMode", 0, 0, 1)
    _float_param(lfo, "Spin", 0.0, 0.0, 0.5)
    _float_param(lfo, "Phase", 0.0, 0.0, 360.0)        # 0 deg = pure stereo volume pump (zero L/R pan!)
    _float_param(lfo, "Offset", 180.0, 0.0, 360.0)     # ducks on downbeat, swells into offbeat
    _bool_param(lfo, "IsOn", True)
    _bool_param(lfo, "Quantize", False)
    _enum_param(lfo, "BeatQuantize", 0, 0, 9)
    _float_param(lfo, "NoiseWidth", 0.5, 0.0, 1.0)
    _float_param(lfo, "LfoAmount", 0.0, 0.0, 0.82, macro=pump_macro)
    _bool_param(lfo, "LfoInvert", False)
    _float_param(lfo, "LfoShape", 0.25, 0.0, 1.0)


def _build_branch_mixer(branch_el):
    mp = ET.SubElement(branch_el, "MixerPreset")
    adp = ET.SubElement(mp, "AbletonDevicePreset", {"Id": "0"})
    _sub(adp, "OverwriteProtectionNumber", 3077)
    dev_wrap = ET.SubElement(adp, "Device")
    dev = ET.SubElement(dev_wrap, "AudioBranchMixerDevice", {"Id": "0"})
    _device_common_header(dev, "", user_name="", expanded=True, folded=False)
    _bool_param(dev, "Speaker", True)
    _float_param(dev, "Volume", 1.0, 0.0003162277571, 1.99526238)
    _float_param(dev, "Panorama", 0.0, -1.0, 1.0)
    ET.SubElement(dev, "SendInfos")
    rh = ET.SubElement(dev, "RoutingHelper")
    rt = ET.SubElement(rh, "Routable")
    _sub(rt, "Target", "AudioOut/None")
    _sub(rt, "UpperDisplayString", "No Output")
    _sub(rt, "LowerDisplayString", "")
    mpe = ET.SubElement(rt, "MpeSettings")
    _sub(mpe, "ZoneType", 0)
    _sub(mpe, "FirstNoteChannel", 1)
    _sub(mpe, "LastNoteChannel", 15)
    _sub(rt, "MpePitchBendUsesTuning", True)
    _sub(rh, "TargetEnum", 0)
    ET.SubElement(dev, "SendsListWrapper", {"LomId": "0"})
    _default_preset_ref(adp, "PresetRef", "")


def _build_branch(bp_parent, branch_id, name, sel_min, sel_max, xfade_min, xfade_max, color=12):
    br = ET.SubElement(bp_parent, "AudioEffectBranchPreset", {"Id": str(branch_id)})
    _sub(br, "Name", name)
    _sub(br, "IsSoloed", False)
    dps = ET.SubElement(br, "DevicePresets")
    _build_branch_mixer(br)
    bsr = ET.SubElement(br, "BranchSelectorRange")
    _sub(bsr, "Min", sel_min)
    _sub(bsr, "Max", sel_max)
    _sub(bsr, "CrossfadeMin", xfade_min)
    _sub(bsr, "CrossfadeMax", xfade_max)
    _sub(br, "SessionViewBranchWidth", 55)
    _sub(br, "DocumentColorIndex", color)
    _sub(br, "AutoColored", True)
    _sub(br, "AutoColorScheme", 0)
    ET.SubElement(br, "SourceContext")
    return dps


def _populate_group_device(gdp, user_name, annotation, macro_names, macro_defaults, macro_colors,
                           macro_annotations, variations, chain_sel_val, chain_sel_macro,
                           num_visible_macros, parent_macro_links=None, show_variations=True, show_devices=True):
    _sub(gdp, "OverwriteProtectionNumber", 3077)
    dev_wrap = ET.SubElement(gdp, "Device")
    grp = ET.SubElement(dev_wrap, "AudioEffectGroupDevice", {"Id": "0"})
    _device_common_header(grp, None, user_name=user_name, annotation=annotation, expanded=True, folded=False)
    ET.SubElement(grp, "Branches")
    _sub(grp, "IsBranchesListVisible", False)
    _sub(grp, "IsReturnBranchesListVisible", False)
    _sub(grp, "IsRangesEditorVisible", False)
    _sub(grp, "AreDevicesVisible", show_devices)
    _sub(grp, "NumVisibleMacroControls", num_visible_macros)

    for i in range(16):
        dval = macro_defaults[i] if i < len(macro_defaults) else 0.0
        ext_macro = parent_macro_links.get(i) if parent_macro_links else None
        _float_param(grp, f"MacroControls.{i}", dval, 0.0, 127.0, macro=ext_macro)
    for i in range(16):
        mname = macro_names[i] if i < len(macro_names) else f"Macro {i + 1}"
        _sub(grp, f"MacroDisplayNames.{i}", mname)
    for i in range(16):
        dval = macro_defaults[i] if i < len(macro_defaults) else 0.0
        _sub(grp, f"MacroDefaults.{i}", dval)
    for i in range(16):
        ann = macro_annotations[i] if i < len(macro_annotations) else ""
        _sub(grp, f"MacroAnnotations.{i}", ann)
    for i in range(16):
        _sub(grp, f"ForceDisplayGenericValue.{i}", False)

    _sub(grp, "AreMacroControlsVisible", True)
    _sub(grp, "IsAutoSelectEnabled", False)
    _float_param(grp, "ChainSelector", chain_sel_val, 0.0, 127.0, macro=chain_sel_macro)
    _sub(grp, "ChainSelectorRelativePosition", -1073741824)
    _sub(grp, "ViewsToRestoreWhenUnfolding", 0)
    ET.SubElement(grp, "ReturnBranches")
    _sub(grp, "BranchesSplitterProportion", 0.5)
    _sub(grp, "ShowBranchesInSessionMixer", False)

    for i in range(16):
        col = macro_colors[i] if i < len(macro_colors) else -1
        _sub(grp, f"MacroColor.{i}", col)

    _sub(grp, "LockId", 0)
    _sub(grp, "LockSeal", 0)
    ET.SubElement(grp, "ChainsListWrapper", {"LomId": "0"})
    ET.SubElement(grp, "ReturnChainsListWrapper", {"LomId": "0"})

    mv = ET.SubElement(grp, "MacroVariations")
    snaps = ET.SubElement(mv, "MacroSnapshots")
    for s_idx, (sname, svals) in enumerate(variations):
        snap = ET.SubElement(snaps, "MacroSnapshot", {"Id": str(s_idx)})
        _sub(snap, "AutogeneratedNameIndex", 0)
        _sub(snap, "SnapshotName", sname)
        for m_i in range(16):
            _sub(snap, f"MacroValues.{m_i}", svals[m_i] if m_i < len(svals) else -1)
        for m_i in range(16):
            _sub(snap, f"MacroHasValue.{m_i}", m_i < len(svals))

    for i in range(16):
        _sub(grp, f"ExcludeMacroFromRandomization.{i}", i == 15)
    for i in range(16):
        _sub(grp, f"ExcludeMacroFromSnapshots.{i}", False)
    _sub(grp, "AreMacroVariationsControlsVisible", show_variations)

    _default_preset_ref(gdp, "PresetRef", "AudioEffectGroupDevice")
    bp = ET.SubElement(gdp, "BranchPresets")
    ET.SubElement(gdp, "ReturnBranchPresets")
    return bp


def _build_nested_dj_filter_rack(parent_dps, preset_id):
    """Nested AudioEffectGroupDevice providing a true 70%-default wet/dry crossfade on the 24 dB/oct DJ Filter."""
    gdp = ET.SubElement(parent_dps, "GroupDevicePreset", {"Id": str(preset_id)})
    inner_bp = _populate_group_device(
        gdp,
        user_name="DJ Filter Stage (24 dB/oct)",
        annotation="Cascaded 4-pole LP (down to 24 Hz) + HP (up to 6.8 kHz) with parallel Filter Wet crossfade.",
        macro_names=("DJ Filter", "Filter Wet", "Resonance", "LFO Drift"),
        macro_defaults=(63.5, FILTER_WET_DEFAULT_70, 31.75, 0.0),
        macro_colors=(14, 14, 14, 14),
        macro_annotations=("", "", "", ""),
        variations=(),
        chain_sel_val=FILTER_WET_DEFAULT_70,
        chain_sel_macro=1,
        num_visible_macros=4,
        parent_macro_links={0: 0, 1: 1, 2: 2, 3: 3},
        show_variations=False,
        show_devices=False,
    )
    filt_dps = _build_branch(inner_bp, 0, "Filtered", 1, 127, 127, 127, color=14)
    # AutoFilter LP: active left of center [0..62], Cutoff 18.6 (~24 Hz deep sub) -> 135 (~19.9 kHz)
    _build_auto_filter(
        filt_dps, 0, "DJ Low-Pass 24dB", filter_type=0,
        cutoff_manual=135.0, cutoff_min=18.6, cutoff_max=135.0, cutoff_macro=0,
        on_manual=False, on_macro=0, on_min=0, on_max=62,
        res_macro=2, lfo_macro=3,
    )
    # AutoFilter HP: active right of center [65..127], Cutoff 20 (~26 Hz) -> 116.4 (~6.8 kHz)
    _build_auto_filter(
        filt_dps, 1, "DJ High-Pass 24dB", filter_type=1,
        cutoff_manual=20.0, cutoff_min=20.0, cutoff_max=116.4, cutoff_macro=0,
        on_manual=False, on_macro=0, on_min=65, on_max=127,
        res_macro=2, lfo_macro=3,
    )
    _build_branch(inner_bp, 1, "Unfiltered", 0, 126, 0, 0, color=60)


def build_performance_rack_xml(rack_name=RACK_NAME):
    """Return the complete Live 11/12 Audio Effect Rack XML string for HypnoMix Performance Rack."""
    root = ET.Element("Ableton", {
        "MajorVersion": "5",
        "MinorVersion": "12.0_12402",
        "SchemaChangeCount": "5",
        "Creator": "Ableton Live 12.0",
        "Revision": "",
    })
    gdp = ET.SubElement(root, "GroupDevicePreset")
    bp = _populate_group_device(
        gdp,
        user_name=rack_name,
        annotation=(f"{rack_name}: 16 DJ/live performance macros, 7 Macro Variations "
                    "(Filter Wet default 70%), and 3-Band Isolator."),
        macro_names=MACRO_NAMES,
        macro_defaults=MACRO_DEFAULTS,
        macro_colors=MACRO_COLORS,
        macro_annotations=MACRO_ANNOTATIONS,
        variations=MACRO_VARIATIONS,
        chain_sel_val=127.0,
        chain_sel_macro=15,
        num_visible_macros=16,
        show_variations=True,
        show_devices=True,
    )

    wet_dps = _build_branch(bp, 0, "Performance FX", 1, 127, 127, 127, color=41)
    _build_filter_eq3(wet_dps, 0)
    _build_nested_dj_filter_rack(wet_dps, 1)
    _build_auto_filter(
        wet_dps, 2, "Washout HP Lift", filter_type=1,
        cutoff_manual=20.0, cutoff_min=20.0, cutoff_max=106.0, cutoff_macro=4,
        on_manual=False, on_macro=4, on_min=1, on_max=127,
    )
    _build_saturator(wet_dps, 3, sat_macro=13)
    _build_overdrive(wet_dps, 4, dist_macro=14)
    _build_phaser_new(wet_dps, 5, phaser_macro=10)
    _build_stereo_gain(wet_dps, 6, width_macro=11)
    _build_delay(wet_dps, 7, mix_macro=8, fb_macro=9)
    _build_hybrid_reverb(wet_dps, 8, mix_macro=5, size_macro=6, shimmer_macro=7)
    _build_washout_reverb(wet_dps, 9, wash_macro=4)
    _build_compressor2(wet_dps, 10, pump_macro=12)
    _build_autopan_pumper(wet_dps, 11, pump_macro=12)

    _build_branch(bp, 1, "Dry", 0, 126, 0, 0, color=60)

    ET.indent(root, space="\t")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def build_performance_rack_adg(rack_name=RACK_NAME):
    """Return gzipped UTF-8 XML bytes for HypnoMix Performance Rack.adg."""
    xml_bytes = build_performance_rack_xml(rack_name=rack_name).encode("utf-8")
    return gzip.compress(xml_bytes, mtime=0)


def install_performance_rack(user_lib_dir=None, amxd_template=None):
    """Install HypnoMix Performance Rack.adg, HypnoMix Entrancer Rack.adg, and HypnoMix Entrancer/ into Live's User Library.

    Returns a dict ``{"adg": Path, "entrancer_adg": Path, "amxd": Path, "js": Path}``.
    """
    if user_lib_dir is None:
        from hypnomix.install import user_library
        lib = user_library()
    else:
        lib = Path(user_lib_dir).expanduser()

    adg_dir = lib / "Presets" / "Audio Effects" / "Audio Effect Rack"
    m4l_dir = lib / "Presets" / "Audio Effects" / "Max Audio Effect"
    sub_dir = m4l_dir / ED.DEVICE_NAME
    adg_dir.mkdir(parents=True, exist_ok=True)
    sub_dir.mkdir(parents=True, exist_ok=True)

    adg_path = adg_dir / RACK_FILE
    _write_whole(adg_path, build_performance_rack_adg(RACK_NAME))

    entrancer_adg_path = adg_dir / ENTRANCER_RACK_FILE
    _write_whole(entrancer_adg_path, build_performance_rack_adg(ENTRANCER_RACK_NAME))

    # Remove any bare duplicate HypnoMix Entrancer.amxd outside its subfolder so sidecar .js is always found
    bare_amxd = m4l_dir / ED.DEVICE_FILE
    if bare_amxd.is_file():
        try:
            bare_amxd.unlink()
        except OSError:
            pass

    amxd_bytes = ED.build_amxd_bytes(amxd_template)
    amxd_path = sub_dir / ED.DEVICE_FILE
    _write_whole(amxd_path, amxd_bytes)

    js_path = sub_dir / ED.CHAIN_JS_FILE
    js_path.write_text(ED.chain_script(), encoding="utf-8")

    return {
        "adg": adg_path,
        "entrancer_adg": entrancer_adg_path,
        "amxd": amxd_path,
        "js": js_path,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m hypnomix.app.performance_rack_export",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--out", help="Live User Library root folder (default: your Live User Library)")
    ap.add_argument("--template", help="optional blank 'Max Audio Effect.amxd' template path")
    args = ap.parse_args(argv)
    paths = install_performance_rack(args.out, amxd_template=args.template)
    print(f"wrote {paths['adg']}")
    print(f"wrote {paths['entrancer_adg']}")
    print(f"wrote {paths['amxd']}")
    print(f"wrote {paths['js']}")
    return paths


if __name__ == "__main__":
    main()
