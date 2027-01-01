"""What HypnoDAW knows about a plug-in beyond what the engine's MCP surface says.

The engine's `plugin_get_description` gives each control's label, range, flags and menu entries, but not its unit,
its default, its group or the plug-in's presets, and `plugin_list_available` gives every LV2 plug-in the category
"Plugin". The plug-ins declare all of that themselves, in files next to them:

  LV2   the bundle's Turtle files: lv2:default, unit:unit, pg:group, rdfs:comment, pset:Preset, the plug-in's class
        (lv2:ReverbPlugin ...) and whether it draws an inline display
  Lua   the script's dsp_params () table (default, unit, doc) and its presets () table

This module reads those files (it never loads or runs a plug-in) and answers POST /api/daw/plugins with, for the
engine's list of plug-ins:

  what   pluginId -> {what, from[, mpe]}: a 1 to 3 word description ("room reverb", "bus compressor") for the browser
         and the device strip, where it came from, and an optional short MPE note for the engine's built-in instruments
  meta   uniqueId -> {klass, inline, by, params: {key: {unit, def, doc, group, render}}, presets: [{name, values}]}
         `by` says what a params key is: "port" (the LV2 port index = the engine's controlId) or "index" (the
         position in the script's list = the engine's index); a preset's values are [key, value] pairs

A description comes from, in order: the table below for the engine's own plug-ins; the table for the free plug-ins
of the Store's catalogue (matched by the name the plug-in reports); the plug-in's own category (its LV2 class, or
the category its format reports); a word in its own name; its kind (instrument, effect, utility, analyser). Nothing
else is claimed about a plug-in, and a plug-in the user installed is only ever named at run time, never in this file.
"""
import os, re, sys, threading
from pathlib import Path

MAX_TTL = 4 * 1024 * 1024          # a bundle's Turtle file larger than this is not read
MAX_LUA = 1024 * 1024
_CACHE_MAX = 512
_MISS = object()
_lock = threading.RLock()          # RLock: for_engine() calls catalogue() -> lv2_bundle()/lua_script() under _lock
_lv2_cache = {}
_lua_cache = {}


def _cache_get(cache, key):
    """Look up `key` under `_lock`, refresh LRU order, and return a shallow copy on hit or `_MISS`."""
    with _lock:
        if key not in cache:
            return _MISS
        val = cache.pop(key)
        cache[key] = val
        return val.copy() if isinstance(val, dict) else val


def _cache_put(cache, key, value):
    """Store a shallow copy of `value` under `_lock`, evicting the oldest entry past `_CACHE_MAX`."""
    stored = value.copy() if isinstance(value, dict) else value
    with _lock:
        if key in cache:
            cache.pop(key)
        elif len(cache) >= _CACHE_MAX:
            cache.pop(next(iter(cache)))
        cache[key] = stored

# ---------------------------------------------------------------- descriptions
# The engine's own plug-ins, by the name the engine lists.
STOCK = {
    "ACE Compressor": "compressor", "ACE Compressor (stereo)": "stereo compressor", "ACE Delay": "echo delay",
    "ACE EQ": "parametric EQ", "ACE Expander": "expander", "ACE Expander (stereo)": "stereo expander",
    "ACE Fluid Synth": "SoundFont player", "ACE Reasonable Synth": "simple synth", "ACE Reverb": "room reverb",
    "ACE 5.1 to Stereo": "surround downmix", "ACE A/B Switch": "A/B switch", "ACE Amplifier": "gain",
    "ACE Cross Fade": "crossfade", "ACE DTMF Phone": "phone tones", "ACE High/Low Pass Filter": "high/low-pass filter",
    "ACE Inline Scope": "oscilloscope", "ACE Inline Spectrogram": "spectrogram", "ACE MIDI Monitor": "MIDI monitor",
    "ACE Mono to Stereo Pan": "mono panner", "ACE Mute": "mute", "ACE Noise": "noise generator",
    "ACE Notch Bank": "notch filters", "ACE Slow-Mute": "soft mute", "ACE Stereo Routing": "channel routing",
    "Arpeggiator": "arpeggiator", "Arpeggiator (Barlow)": "rhythmic arpeggiator", "Arpeggiator (Raptor)": "pattern arpeggiator",
    "AVL Drumkit MIDI Map": "drum note map", "DM10-mkII-Studio HiHat": "hi-hat note map",
    "Hypnomix Bass Mono": "bass mono-maker", "HypnoMix Entrancer": "hypnotic bus FX", "HypnoMix Turnaround": "phrase-end fills", "Hypnomix Main": "mastering meter", "Hypnomix Probe": "track meter",
    "Hypnomix Limiter": "peak limiter", "Hypnomix Saturator": "saturation", "Hypnomix Utility": "gain and width",
    "HypnoMix Simpler": "one-sample instrument",
    "HypnoMix Sampler": "MPE multi-sampler",
    "HypnoMix Delay": "stereo echo delay",
    "HypnoMix EQ Eight": "8-band parametric EQ",
    "HypnoMix Tuner": "chromatic tuner",
    "HypnoMix Convolution Reverb": "convolution reverb",
    "HypnoMix Shifter": "pitch/freq shifter",
    "HypnoMix Auto Pan": "auto panner",
    "HypnoMix Drum Buss": "drum bus processor",
    "HypnoMix Looper": "live audio looper",
    "HypnoMix Synth": "dual-osc MPE synth",
    "HypnoMix Vocoder": "multi-band vocoder",
    "HypnoMix Chord": "MIDI chord generator",
    "HypnoMix Scale": "MIDI scale quantizer",
    "HypnoMix MIDI Velocity": "MIDI velocity shaper",
    "HypnoMix MIDI Note Length": "MIDI note length",
    "HypnoMix MIDI Pitch": "MIDI pitch transposer",
    "HypnoMix MIDI Random": "MIDI note randomizer",
    "HypnoMix MIDI Echo": "MIDI note echo",
    "HypnoMix MIDI CC Control": "MIDI CC mapper",
    "HypnoMix MIDI MPE Control": "MPE expression shaper",
    "HypnoMix MIDI Microtuner": "microtonal MIDI tuner",
    "LTC Reader": "timecode reader", "Lua IR Capture": "impulse capture", "MIDI Note Mapper": "note remapper",
    "SinGen": "sine tone", "Voice/Level Activate": "level-triggered record",
}

# Short MPE notes for the engine's own built-in instruments only (attached when describe() returns "stock").
MPE_NOTES = {
    "ACE Fluid Synth": "MPE: per-note bend; pressure adds vibrato; slide only if the SoundFont uses it",
    "ACE Reasonable Synth": "not MPE: bend is fixed at 2 semitones; ignores pressure and slide",
    "HypnoMix Simpler": "MPE: per-note pitch bend only; ignores pressure and slide",
    "HypnoMix Sampler": "MPE: bend, pressure, slide, strike and lift -> filter, drive, LFO, FX",
    "HypnoMix Synth": "MPE: 5D bend, pressure, slide, strike and lift -> oscillators & filter",
}

# Rich metadata, categories, plain-English descriptions, tags, and defaults for Engine 0.6.0 stock C LV2s
# and real-time Lua MIDI FX processors.
STOCK_LV2_060 = {
    "urn:hypnomix:delay": {
        "name": "HypnoMix Delay",
        "what": "stereo echo delay",
        "category": "Audio Effects",
        "description": "Stereo L/R and Ping-Pong delay with Repitch, Fade, and Jump timing modes, Freeze hold, and feedback filter.",
        "tags": ("delay", "echo", "ping-pong", "stereo", "freeze", "repitch", "filter"),
        "defaults": {"sync": 1, "time_l_ms": 250.0, "time_r_ms": 375.0, "div_l": 4, "div_r": 4, "link": 1, "ping_pong": 0, "feedback": 0.35, "mode": 0, "freeze": 0, "filter_freq": 2000.0, "filter_width": 4.0, "mix": 0.35},
        "aliases": ("hx-delay", "hx delay", "hypnomix delay"),
    },
    "urn:hypnomix:eq8": {
        "name": "HypnoMix EQ Eight",
        "what": "8-band parametric EQ",
        "category": "Audio Effects",
        "description": "8-band Stereo, L/R, and Mid/Side parametric EQ with selectable filter shapes, Gain Scale, Adaptive Q, 2x oversampling, and Band Solo.",
        "tags": ("eq", "eq8", "eq eight", "parametric", "mid/side", "l/r", "adaptive q", "oversampling", "solo"),
        "defaults": {"channel_mode": 0, "scale": 100.0, "adaptive_q": 0, "oversample": 0, "solo_band": 0, "output": 0.0},
        "aliases": ("hx-eq8", "hx eq8", "eq eight", "hypnomix eq eight", "hypnomix eq8"),
    },
    "urn:hypnomix:tuner": {
        "name": "HypnoMix Tuner",
        "what": "chromatic tuner",
        "category": "Audio Effects",
        "description": "Real-time chromatic pitch tuner with strobe and needle cents gauge, Hz readout, and adjustable A4 reference calibration.",
        "tags": ("tuner", "chromatic", "pitch", "calibration", "a4", "utility", "meter"),
        "defaults": {"ref_hz": 440.0, "display_mode": 0},
        "aliases": ("hx-tuner", "hx tuner", "hypnomix tuner"),
    },
    "urn:hypnomix:conv": {
        "name": "HypnoMix Convolution Reverb",
        "what": "convolution reverb",
        "category": "Audio Effects",
        "description": "Low-latency partitioned convolution reverb with built-in Room, Hall, Plate, and Spring spaces, custom WAV IR loading, and Hybrid blend.",
        "tags": ("reverb", "convolution", "ir", "impulse", "room", "hall", "plate", "spring", "hybrid"),
        "defaults": {"ir_preset": 1, "predelay_ms": 12.0, "decay": 1.0, "size": 100.0, "hybrid_blend": 0.0, "low_cut": 80.0, "high_cut": 14000.0, "mix": 0.3},
        "aliases": ("hx-conv", "hx conv", "convolution reverb", "hypnomix convolution reverb", "hypnomix conv"),
    },
    "urn:hypnomix:shifter": {
        "name": "HypnoMix Shifter",
        "what": "pitch/freq shifter",
        "category": "Audio Effects",
        "description": "Real-time pitch shifter, frequency shifter, and ring modulator with coarse and fine shift, feedback delay, and stereo spread.",
        "tags": ("shifter", "pitch shift", "frequency shift", "ring mod", "transpose", "spread"),
        "defaults": {"mode": 0, "coarse": 0.0, "fine": 0.0, "freq_hz": 0.0, "feedback": 0.0, "spread": 0.0, "tone": 12000.0, "mix": 0.5},
        "aliases": ("hx-shifter", "hx shifter", "hypnomix shifter"),
    },
    "urn:hypnomix:autopan": {
        "name": "HypnoMix Auto Pan",
        "what": "auto panner",
        "category": "Audio Effects",
        "description": "Tempo-synced LFO auto-panner and tremolo with phase offset, waveform shape, stereo spin, and smooth modulation.",
        "tags": ("auto pan", "autopan", "panner", "tremolo", "lfo", "stereo", "modulation"),
        "defaults": {"amount": 0.5, "rate_hz": 2.0, "sync": 1, "phase": 180.0, "shape": 0, "offset": 0.0, "spin": 0.0, "invert": 0},
        "aliases": ("hx-autopan", "hx autopan", "auto pan", "hypnomix auto pan", "hypnomix autopan"),
    },
    "urn:hypnomix:drumbuss": {
        "name": "HypnoMix Drum Buss",
        "what": "drum bus processor",
        "category": "Audio Effects",
        "description": "Dedicated drum processor combining Soft/Medium/Hard Drive, Crunch saturation, Transient shaping, High Damp, and tuned Boom sub-resonator.",
        "tags": ("drum buss", "drums", "drive", "crunch", "transients", "boom", "saturation", "compressor"),
        "defaults": {"trim": 0.0, "comp": 0, "drive_type": 0, "drive": 0.2, "crunch": 0.15, "damp": 12000.0, "transients": 0.0, "boom": 0.0, "boom_freq": 55.0, "boom_decay": 0.5, "mix": 1.0, "output": 0.0},
        "aliases": ("hx-drumbuss", "hx drumbuss", "drum buss", "hypnomix drum buss", "hypnomix drumbuss"),
    },
    "urn:hypnomix:looper": {
        "name": "HypnoMix Looper",
        "what": "live audio looper",
        "category": "Audio Effects",
        "description": "Live audio looper with Record, Play, Overdub, Clear, Undo, Reverse, variable Speed, and quantized loop length sync.",
        "tags": ("looper", "live looping", "overdub", "reverse", "performance"),
        "defaults": {"state": 0, "speed": 1.0, "reverse": 0, "feedback": 1.0, "quantize": 1, "bars": 4, "mix": 1.0},
        "aliases": ("hx-looper", "hx looper", "hypnomix looper"),
    },
    "urn:hypnomix:synth": {
        "name": "HypnoMix Synth",
        "what": "dual-osc MPE synth",
        "category": "Instruments",
        "description": "Dual-oscillator polyphonic MPE synthesizer with multi-mode resonant filter, Amp and Mod ADSR envelopes, unison detune, and 5D MPE control.",
        "tags": ("synth", "synthesizer", "mpe", "oscillator", "subtractive", "instrument", "adsr"),
        "mpe": "MPE: 5D bend, pressure, slide, strike and lift -> oscillators & filter",
        "defaults": {"osc1_wave": 1, "osc2_wave": 2, "osc_mix": 0.5, "osc2_semi": 0.0, "osc2_detune": 7.0, "filter_type": 0, "filter_cutoff": 4200.0, "filter_res": 0.2, "amp_a": 0.01, "amp_d": 0.25, "amp_s": 0.75, "amp_r": 0.3, "mod_a": 0.01, "mod_d": 0.35, "mod_s": 0.2, "mod_r": 0.25, "filter_env": 0.35, "voices": 8, "gain": -3.0},
        "aliases": ("hx-synth", "hx synth", "hypnomix synth"),
    },
    "urn:hypnomix:vocoder": {
        "name": "HypnoMix Vocoder",
        "what": "multi-band vocoder",
        "category": "Audio Effects",
        "description": "4-to-40 band formant vocoder supporting Noise, External sidechain, Pitch-Tracked, and Modulator carriers with release, depth, and unvoiced detection.",
        "tags": ("vocoder", "formant", "carrier", "voice", "spectral", "bands"),
        "defaults": {"carrier": 0, "bands": 20, "range_lo": 80.0, "range_hi": 12000.0, "bw": 1.0, "formant": 0.0, "release": 0.08, "depth": 1.0, "unvoiced": 0.25, "mix": 1.0},
        "aliases": ("hx-vocoder", "hx vocoder", "hypnomix vocoder"),
    },
}

STOCK_MIDI_FX_060 = {
    "hx_midi_velocity": {
        "name": "HypnoMix MIDI Velocity",
        "script": "hx_midi_velocity.lua",
        "what": "MIDI velocity shaper",
        "category": "MIDI Effects",
        "description": "Real-time MIDI velocity curve shaper with output range clamp, drive curve, fixed mode, and velocity randomization.",
        "tags": ("midi", "velocity", "dynamics", "humanize", "midi fx"),
        "defaults": {"out_low": 1, "out_high": 127, "drive": 0.0, "compand": 0.0, "random": 0, "mode": 0},
        "aliases": ("hx_midi_velocity", "hx_midi_velocity.lua", "hypnomix midi velocity", "midi velocity"),
    },
    "hx_midi_notelength": {
        "name": "HypnoMix MIDI Note Length",
        "script": "hx_midi_notelength.lua",
        "what": "MIDI note length",
        "category": "MIDI Effects",
        "description": "Real-time MIDI gate and note duration processor supporting musical time, milliseconds, and release-velocity scaling.",
        "tags": ("midi", "note length", "gate", "duration", "midi fx"),
        "defaults": {"mode": 0, "gate_pct": 100.0, "length_ms": 250.0, "sync_div": 4, "decay_vel": 0.0},
        "aliases": ("hx_midi_notelength", "hx_midi_notelength.lua", "hypnomix midi note length", "midi note length"),
    },
    "hx_midi_pitch": {
        "name": "HypnoMix MIDI Pitch",
        "script": "hx_midi_pitch.lua",
        "what": "MIDI pitch transposer",
        "category": "MIDI Effects",
        "description": "Real-time MIDI note transposer with semitone shift, octave offset, and note range filter or fold.",
        "tags": ("midi", "pitch", "transpose", "octave", "range", "midi fx"),
        "defaults": {"semitones": 0, "lowest": 0, "highest": 127, "range_mode": 0},
        "aliases": ("hx_midi_pitch", "hx_midi_pitch.lua", "hypnomix midi pitch", "midi pitch"),
    },
    "hx_midi_random": {
        "name": "HypnoMix MIDI Random",
        "script": "hx_midi_random.lua",
        "what": "MIDI note randomizer",
        "category": "MIDI Effects",
        "description": "Real-time MIDI pitch randomizer with probability chance, choices count, scale step interval, and Add/Sub/Bi direction.",
        "tags": ("midi", "random", "chance", "generative", "midi fx"),
        "defaults": {"chance": 25.0, "choices": 4, "scale": 1, "sign": 0, "mode": 0},
        "aliases": ("hx_midi_random", "hx_midi_random.lua", "hypnomix midi random", "midi random"),
    },
    "hx_midi_echo": {
        "name": "HypnoMix MIDI Echo",
        "script": "hx_midi_echo.lua",
        "what": "MIDI note echo",
        "category": "MIDI Effects",
        "description": "Real-time tempo-synced MIDI note delay echo with repeat count, velocity decay, and per-repeat pitch shift.",
        "tags": ("midi", "echo", "delay", "repeats", "midi fx"),
        "defaults": {"sync_div": 4, "repeats": 3, "vel_decay": 0.72, "pitch_shift": 0, "gate_pct": 85.0},
        "aliases": ("hx_midi_echo", "hx_midi_echo.lua", "hypnomix midi echo", "midi echo"),
    },
    "hx_midi_cc": {
        "name": "HypnoMix MIDI CC Control",
        "script": "hx_midi_cc.lua",
        "what": "MIDI CC mapper",
        "category": "MIDI Effects",
        "description": "Real-time MIDI CC generator and remapper with assignable CC lanes, smoothing, and min/max scaling.",
        "tags": ("midi", "cc", "control change", "mod wheel", "expression", "midi fx"),
        "defaults": {"cc1_num": 1, "cc1_val": 0, "cc2_num": 11, "cc2_val": 127, "cc3_num": 74, "cc3_val": 64, "smooth_ms": 10.0},
        "aliases": ("hx_midi_cc", "hx_midi_cc.lua", "hypnomix midi cc control", "midi cc control", "midi cc"),
    },
    "hx_midi_mpe": {
        "name": "HypnoMix MIDI MPE Control",
        "script": "hx_midi_mpe.lua",
        "what": "MPE expression shaper",
        "category": "MIDI Effects",
        "description": "Real-time MPE expression processor for per-note pitch bend range, pressure curve, slide scaling, and zone filtering.",
        "tags": ("midi", "mpe", "expression", "pressure", "slide", "pitch bend", "midi fx"),
        "defaults": {"bend_range": 48, "pressure_curve": 0.0, "slide_scale": 1.0, "pressure_deadzone": 0.0},
        "aliases": ("hx_midi_mpe", "hx_midi_mpe.lua", "hypnomix midi mpe control", "mpe control"),
    },
    "hx_midi_microtuner": {
        "name": "HypnoMix MIDI Microtuner",
        "script": "hx_midi_microtuner.lua",
        "what": "microtonal MIDI tuner",
        "category": "MIDI Effects",
        "description": "Real-time microtonal MIDI tuning processor emitting per-note MPE pitch-bend offsets for Just Intonation, EDO, and custom Scala scales.",
        "tags": ("midi", "microtuner", "microtonal", "tuning", "scala", "just intonation", "edo", "midi fx"),
        "defaults": {"preset": 0, "root": 0, "bend_range": 48, "amount": 100.0},
        "aliases": ("hx_midi_microtuner", "hx_midi_microtuner.lua", "hypnomix midi microtuner", "microtuner"),
    },
}

_STOCK_060_BY_KEY = {}
for _uri, _smeta in STOCK_LV2_060.items():
    _entry = dict(_smeta, uri=_uri)
    _STOCK_060_BY_KEY[_uri.lower()] = _entry
    _STOCK_060_BY_KEY[_smeta["name"].lower()] = _entry
    for _al in _smeta.get("aliases", ()):
        _STOCK_060_BY_KEY[_al.lower()] = _entry
for _sid, _mmeta in STOCK_MIDI_FX_060.items():
    _entry = dict(_mmeta, script_id=_sid)
    _STOCK_060_BY_KEY[_sid.lower()] = _entry
    _STOCK_060_BY_KEY[_mmeta["name"].lower()] = _entry
    for _al in _mmeta.get("aliases", ()):
        _STOCK_060_BY_KEY[_al.lower()] = _entry

NATIVE_CATEGORIES = ("Instruments", "Audio Effects", "Mastering", "AI Accompaniment")

# Native HypnoMix plugin suite (CLAP / VST3 / AU): short 1-3 word `what` label plus plain-English
# descriptions, functional categories, and searchable tags so Studio renders rich cards once scanned.
NATIVE_PLUGINS = {
    "HypnoMaster": {
        "what": "mastering suite",
        "category": "Mastering",
        "description": (
            "Mastering suite: 5-band M/S EQ, Low-End Focus, Exciter, 4-band Dynamics, "
            "Stereo Imager, and True-Peak Maximizer."
        ),
        "tags": ("mastering", "m/s eq", "low-end focus", "exciter", "multiband dynamics", "stereo imager", "true-peak maximizer", "limiter"),
        "aliases": ("hypnomaster", "hypnomix master"),
    },
    "HypnoChannel": {
        "what": "channel strip",
        "category": "Audio Effects",
        "description": (
            "Channel strip: HPF/Gate, Spectral Sculpt, 4-band Dynamic EQ, Transient Shaper, "
            "Exciter, Console Comp, Soft Clipper, and a finder for ringing tones."
        ),
        "tags": ("channel strip", "hpf", "gate", "spectral sculpt", "dynamic eq", "transient shaper", "exciter", "console comp", "soft clipper", "ring finder", "resonance"),
        "aliases": ("hypnochannel", "hypnomix channel"),
    },
    "HypnoVocal": {
        "what": "vocal chain",
        "category": "Audio Effects",
        "description": (
            "Vocal chain: Breath Gate, Auto-Level Rider, Split-Band De-Esser, 4-band EQ, "
            "Dual Comp, Tube Sat, Doubler, Plate, Ping-Pong Delay, and a finder for ringing tones."
        ),
        "tags": ("vocal", "breath gate", "level rider", "de-esser", "eq", "dual comp", "tube sat", "doubler", "plate reverb", "ping-pong delay", "ring finder", "resonance"),
        "aliases": ("hypnovocal", "hypnomix vocal"),
    },
    "HypnoBalance": {
        "what": "tonal balance meter",
        "category": "Mastering",
        "description": (
            "Metering & tonal balance: 32-band spectrum, 4-band genre corridors, "
            "ITU-R BS.1770 LUFS, True Peak, and Phase Correlation."
        ),
        "tags": ("metering", "tonal balance", "spectrum", "genre corridors", "lufs", "true peak", "phase correlation", "analyzer"),
        "aliases": ("hypnobalance", "hypnomix balance"),
    },
    "HypnoBass": {
        "what": "MPE bass synth",
        "category": "Instruments",
        "description": (
            "MPE wavetable + 6-op FM bass synth with ZDF filters, 3-band OTT, "
            "16-stage Disperser, and DJ FX — plus 7-mode Dubstep Mode, beat-locked Feel Lock wobble curves, "
            "6-bank Push 3 Remote Controls, 200 synth presets, and 29 DJ FX chains."
        ),
        "tags": ("synth", "bass", "mpe", "wavetable", "fm", "zdf filter", "ott", "disperser", "dj fx", "dubstep", "push 3", "wobble", "remote controls", "presets"),
        "mpe": "MPE: 5D per-note pitch bend, pressure, and slide modulation across wavetable, FM, and ZDF filters (plus MIDI Auto-Express for standard non-MPE tracks)",
        "presets": 200,
        "aliases": ("hypnobass", "hypnomix bass"),
    },
    "The Hypnotizer": {
        "what": "performance multi-FX",
        "category": "Audio Effects",
        "description": (
            "Performance multi-FX: Key Shift, Drive, Filter, Stutter/Pump, Echo, Wash, and Auto Mode — "
            "plus a 6-style DJ Dubstep Audio FX deck with Feel Lock wobble curves, 8-stage Disperser, "
            "Bode frequency shift, phase-coherent 3-band OTT, and Push 3 Remote Controls."
        ),
        "tags": ("performance fx", "multi-fx", "key shift", "drive", "filter", "stutter", "pump", "echo", "wash", "auto mode", "dubstep", "dj fx", "ott", "disperser", "push 3"),
        "aliases": ("the hypnotizer", "hypnotizer", "hypnomix hypnotizer"),
    },
    "HypnoJam": {
        "what": "AI live accompaniment",
        "category": "AI Accompaniment",
        "description": (
            "Real-time Magenta RealTime 3 audio-to-audio live accompaniment plugin."
        ),
        "tags": ("ai accompaniment", "magenta realtime 3", "audio-to-audio", "live jam", "generative"),
        "aliases": ("hypnojam", "hypnomix jam"),
    },
    "HypnoBoard": {
        "what": "pedalboard & amps",
        "category": "Audio Effects",
        "description": (
            "Guitar, bass and vocal pedalboard with 68 blocks (18 amps, cabinets, drives, modulation, delays and "
            "reverbs) on two rows. Live Mode adds 0.0 ms of latency, so you can play through it while recording. "
            "Load your own Neural Amp Modeler (.nam) captures and .wav cabinet IRs; 205 board presets to start from."
        ),
        "tags": ("pedalboard", "guitar", "bass", "vocal", "amp sim", "cab sim", "nam", "neural amp modeler",
                 "impulse response", "ir loader", "drive", "fuzz", "modulation", "delay", "reverb", "zero latency",
                 "live mode", "presets"),
        "blocks": 68,
        "presets": 205,
        "latency_ms": 0.0,
        "beginner": "Put it on a guitar, bass or vocal track, pick a preset, then turn pedals on and off like a real board.",
        "aliases": ("hypnoboard", "hypnomix board", "hypno board", "hypnomix pedalboard"),
    },
    "HypnoHarmony": {
        "what": "vocal harmonizer",
        "category": "Audio Effects",
        "description": (
            "Live studio vocal harmonizer: up to 4 harmony voices that follow the chords automatically (from a "
            "sidechain, a MIDI track or the song's key and scale), plus a Vocoder MIDI mode that sings the notes you "
            "hold. Formant preservation keeps the voices natural, with smooth voice leading and no hard jumps."
        ),
        "tags": ("vocal", "harmonizer", "harmony", "auto harmony", "chord follow", "sidechain", "vocoder",
                 "midi vocoder", "formant preservation", "voice leading", "pitch", "doubler", "live"),
        "presets": 58,
        "beginner": "Put it on your lead vocal, choose a key or let it follow the chords, and it adds backing harmonies as you sing.",
        "aliases": ("hypnoharmony", "hypnomix harmony", "hypno harmony", "hypnomix harmonizer"),
    },
}

_NATIVE_BY_ALIAS = {}
for _canon, _meta in NATIVE_PLUGINS.items():
    _NATIVE_BY_ALIAS[_canon.lower()] = _canon
    for _al in _meta.get("aliases", ()):
        _NATIVE_BY_ALIAS[_al.lower()] = _canon


# The Store catalogue's plug-ins (hypnomix/store/catalogue.json) and a few other open-source ones, by catalogue id: [(start of the plug-in's own name,
# description)], the longest match wins. Sample content (sfz instruments, drum kits, packs) is not a plug-in and has
# no entry. tests/test_daw_plugins.py checks every plug-in of the catalogue is here.
KNOWN = {
    "surge-xt": [("surge xt effects", "multi-effect"), ("surge xt", "hybrid synth")],
    "dexed": [("dexed", "FM synth")],
    "odin2": [("odin2", "analog-style synth"), ("odin 2", "analog-style synth")],
    "six-sines": [("six sines", "FM synth")],
    "cardinal": [("cardinal fx", "modular effect"), ("cardinal synth", "modular synth"), ("cardinal", "modular synth")],
    "vaporizer2": [("vaporizer2", "wavetable synth")],
    "ob-xf": [("ob-xf", "analog-style synth")],
    "zynaddsubfx": [("zynaddsubfx", "additive synth")],
    "yoshimi": [("yoshimi", "additive synth")],
    "sfizz": [("sfizz", "SFZ sampler")],
    "drumgizmo": [("drumgizmo", "acoustic drum sampler")],
    "avldrums": [("avl drumkits", "acoustic drum kits"), ("black pearl", "acoustic drum kit"), ("red zeppelin", "acoustic drum kit"),
                 ("blonde bop", "acoustic drum kit"), ("buskman", "percussion kit")],
    "mpe-emulator": [("mpe emulator", "MPE MIDI effect")],
    "airwindows-consolidated": [("airwindows consolidated", "effect collection"), ("airwindows", "effect collection")],
    "dragonfly-reverb": [("dragonfly hall", "hall reverb"), ("dragonfly room", "room reverb"), ("dragonfly plate", "plate reverb"),
                         ("dragonfly early", "early reflections"), ("dragonfly", "reverb")],
    "chowtapemodel": [("chowtapemodel", "tape saturation"), ("chow tape", "tape saturation")],
    "chowmatrix": [("chowmatrix", "delay matrix"), ("chow matrix", "delay matrix")],
    "byod": [("byod", "guitar distortion"), ("byod (build your own distortion)", "guitar distortion")],
    "valentine": [("valentine", "compressor and saturator")],
    "gate12": [("gate-12", "trance gate"), ("gate12", "trance gate")],
    "reevr": [("reev-r", "convolution reverb"), ("reevr", "convolution reverb")],
    "time12": [("time-12", "envelope delay"), ("time12", "envelope delay")],
    "filtr": [("filt-r", "envelope filter"), ("filtr", "envelope filter")],
    "wolf-shaper": [("wolf shaper", "waveshaper")],
    "zl-equalizer-2": [("zl equalizer", "parametric EQ"), ("zlequalizer", "parametric EQ")],
    "zl-compressor": [("zl compressor", "compressor"), ("zlcompressor", "compressor")],
    "master-me": [("master_me", "mastering chain"), ("master me", "mastering chain")],
    "chowmultitool": [("chowmultitool", "EQ and tools"), ("chow multitool", "EQ and tools")],
    "noise-repellent": [("noise repellent", "noise reduction")],
    "rnnoise-voice": [("rnnoise", "voice noise suppressor"), ("noise suppressor", "voice noise suppressor"),
                      ("real-time noise suppression", "voice noise suppressor")],
    "aida-x": [("aida-x", "amp modeller")],
    "qpitch": [("qpitch", "pitch correction")],
    "stftpitchshift": [("stftpitchshift", "pitch shifter"), ("stft pitch", "pitch shifter")],
    "fire": [("fire", "multiband distortion")],
    "js80p": [("js80p", "hybrid synth")],
    "overtonium": [("overtonium", "additive synth")],
    "ca-72": [("ca-72", "mono analog-style synth")],
    "resonarium": [("resonarium", "physical-modelling synth")],
    "sfizioso-player": [("sfizioso", "SFZ sampler")],
    "plugdata": [("plugdata", "patching environment")],
    "ob-xd": [("ob-xd", "analog-style synth")],
    "shortcircuit-xt": [("shortcircuit xt", "sampler")],
    "chowkick": [("chowkick", "kick drum synth")],
    "membrum": [("membrum", "drum synth")],
    "zam-plugins": [("zam plugins", "dynamics and EQ"), ("zamcomp", "compressor"), ("zamulticomp", "multiband compressor"), ("zameq2", "parametric EQ"),
                    ("zamgeq31", "graphic EQ"), ("zamgate", "gate"), ("zamtube", "tube saturation"), ("zamdelay", "delay"),
                    ("zamdynamiceq", "dynamic EQ"), ("zamautosat", "saturation"), ("zamaximx2", "maximiser"),
                    ("zamheadx2", "stereo widener"), ("zamverb", "reverb"), ("zamphono", "phono EQ"), ("zamgrains", "granular delay"),
                    ("zalimx2", "limiter")],
    "ildaeil": [("ildaeil", "plug-in host")],
    "sitala": [("sitala", "drum sampler")],
    "pianobook": [("pianobook", "sample instruments")],
    "tal-noisemaker": [("tal-noisemaker", "analog-style synth")],
    "tyrell-n6": [("tyrelln6", "analog-style synth")],
    "podolski": [("podolski", "analog-style synth")],
    "zebralette": [("zebralette", "spectral synth")],
    "ott": [("ott", "multiband compressor")],
    "klanghelm-mjuc-jr": [("klanghelm mjuc jr", "tube compressor"), ("mjuc jr", "tube compressor")],
    "klanghelm-ivgi": [("klanghelm ivgi", "saturation"), ("ivgi", "saturation")],
    "voxengo-span": [("voxengo span", "spectrum analyser"), ("span", "spectrum analyser")],
    "youlean-loudness-meter": [("youlean loudness meter", "loudness meter")],
    "loudmax": [("loudmax", "brickwall limiter")],
    "tal-chorus-lx": [("tal-chorus-lx", "vintage chorus")],
    "tal-filter-2": [("tal-filter-2", "rhythmic filter")],
    "tdr-molotok": [("tdr molotok", "character compressor")],
    "tdr-prism": [("tdr prism", "spectrum analyser")],
    "drumgroovepro": [("drumgroovepro", "drum groove sequencer")],
    "ordrumbox": [("ordrumbox", "drum machine")],
    "hydrogen": [("hydrogen", "drum machine")],
    "vitalium": [("vitalium", "wavetable synth")],
    "valhalla-supermassive": [("valhallasupermassive", "reverb and delay")],
    "valhalla-freq-echo": [("valhallafreqecho", "frequency-shift echo")],
    "valhalla-space-modulator": [("valhallaspacemodulator", "chorus and flanger")],
    "starlight-shimmer": [("starlight shimmer", "shimmer reverb"), ("starlight", "shimmer reverb")],
    "dusk-multi-comp": [("dusk multi-comp", "multiband compressor"), ("dusk multicomp", "multiband compressor")],
    "dusk-4k-eq": [("dusk 4k eq", "console EQ")],
    "dusk-multi-q": [("dusk multi-q", "dynamic EQ")],
    "dusk-tapemachine": [("dusk tapemachine", "tape saturation")],
    "dusk-duskverb": [("duskverb", "reverb")],
    "zl-warm": [("zl warm", "saturation")],
    "satcomp-suite": [("satcomp", "compressor and saturator")],
    "vst-craft-suite": [("vst_craft", "effect collection"), ("vst craft", "effect collection")],
    "topology-audio-suite": [("topology audio", "effect collection")],
    "unracked": [("unracked", "modular synth")],
    "intersect": [("intersect", "sample slicer")],
    "neuralnote": [("neuralnote", "audio-to-MIDI transcription")],
    "neural-amp-modeler": [("neuralampmodeler", "amp captures"), ("neural amp modeler", "amp captures")],
    "openhorn": [("openhorn", "wind instrument synth")],
    "vorago": [("vorago", "drone synth")],
    "superduper-limiter": [("superduper limiter", "true-peak limiter")],
    "superduper-lineq": [("superduper lineq", "linear-phase EQ")],
    "superduper-multiband": [("superduper multiband", "multiband compressor")],
    "superduper-spectrum": [("superduper spectrum", "spectrum analyser")],
    "superduper-saturator": [("superduper saturator", "saturation")],
    "superduper-vocal": [("superduper vocal", "vocal repair")],
    "superduper-tune": [("superduper tune", "pitch correction")],
    "superduper-supermass": [("superduper supermass", "ambient reverb")],
    "superduper-double": [("superduper double", "vocal doubler")],
    "superduper-vocoder": [("superduper vocoder", "vocoder")],
    "superduper-midside": [("superduper midside", "mid/side tool")],
    "superduper-morph": [("superduper morph", "timbre morph")],
    "ye-chopper": [("ye chopper", "varispeed sample slicer"), ("yechopper", "varispeed sample slicer")],
}

# A plug-in's own category, in the words its format uses (LV2 class local names, the VST3 sub-categories, the AU
# types, the engine's own category names), to plain words. Looked up lower-case, most specific first.
CATEGORY = [
    ("reverb", "reverb"), ("delay", "delay"), ("multibandcompressor", "multiband compressor"), ("compressor", "compressor"),
    ("limiter", "limiter"), ("expander", "expander"), ("gate", "gate"), ("de-esser", "de-esser"), ("deesser", "de-esser"),
    ("dynamics", "dynamics"), ("multieq", "multiband EQ"), ("parametriceq", "parametric EQ"), ("paraeq", "parametric EQ"),
    ("equaliser", "EQ"), ("equalizer", "EQ"), ("eq", "EQ"),
    ("highpass", "high-pass filter"), ("lowpass", "low-pass filter"), ("bandpass", "band-pass filter"), ("comb", "comb filter"),
    ("allpass", "all-pass filter"), ("filter", "filter"),
    ("waveshaper", "waveshaper"), ("distortion", "distortion"), ("saturation", "saturation"),
    ("chorus", "chorus"), ("flanger", "flanger"), ("phaser", "phaser"), ("tremolo", "tremolo"), ("vibrato", "vibrato"),
    ("modulation", "modulation"), ("modulator", "modulation"),
    ("pitch shift", "pitch shifter"), ("pitchshift", "pitch shifter"), ("pitch", "pitch effect"),
    ("spatial", "stereo effect"), ("stereo", "stereo effect"), ("spectral", "spectral effect"),
    ("simulator", "amp or room simulator"), ("amplifier", "gain"), ("mixer", "mixer"), ("converter", "converter"),
    ("function", "utility"), ("constant", "utility"), ("restoration", "restoration"), ("mastering", "mastering"),
    ("analyser", "analyser"), ("analyzer", "analyser"), ("visualization", "analyser"), ("meter", "meter"),
    ("drum", "drum instrument"), ("sampler", "sampler"), ("piano", "piano"), ("synth", "synth"),
    ("oscillator", "tone generator"), ("generator", "generator"), ("instrument", "instrument"),
    ("midi", "MIDI effect"), ("utility", "utility"), ("tools", "utility"),
]
# Words in a plug-in's own name that say what it is (whole words, lower-case).
NAME_WORDS = [
    ("reverb", "reverb"), ("verb", "reverb"), ("delay", "delay"), ("echo", "delay"), ("compressor", "compressor"), ("comp", "compressor"),
    ("limiter", "limiter"), ("maximizer", "maximiser"), ("maximiser", "maximiser"), ("expander", "expander"), ("gate", "gate"),
    ("deesser", "de-esser"), ("de-esser", "de-esser"), ("equalizer", "EQ"), ("equaliser", "EQ"), ("eq", "EQ"), ("filter", "filter"),
    ("saturator", "saturation"), ("saturation", "saturation"), ("distortion", "distortion"), ("overdrive", "distortion"),
    ("fuzz", "distortion"), ("chorus", "chorus"), ("flanger", "flanger"), ("phaser", "phaser"), ("tremolo", "tremolo"),
    ("vibrato", "vibrato"), ("sampler", "sampler"), ("synth", "synth"), ("synthesizer", "synth"), ("organ", "organ"),
    ("piano", "piano"), ("drums", "drum instrument"), ("drum", "drum instrument"), ("arpeggiator", "arpeggiator"),
    ("meter", "meter"), ("analyzer", "analyser"), ("analyser", "analyser"), ("tuner", "tuner"), ("vocoder", "vocoder"),
    ("amp", "amp simulator"), ("exciter", "exciter"), ("widener", "stereo widener"), ("panner", "panner"),
]
EMPTY_CATEGORIES = {"", "plugin", "unknown", "effect", "fx", "other", "none"}


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def _known(name):
    n, best = _norm(name), None
    for rows in KNOWN.values():
        for start, what in rows:
            hit = n == start or (len(start) >= 6 and n.startswith(start))      # a short name ("fire") must be the whole name
            if hit and (best is None or len(start) > len(best[0])):
                best = (start, what)
    return best[1] if best else None


def _from_category(cat):
    """A category in the format's words -> plain words, or None when it says nothing ("Plugin", "Fx")."""
    for part in reversed([p for p in re.split(r"[|/:,]", str(cat or "")) if p.strip()]):   # "Fx|Reverb": the last part is the most specific
        c = _norm(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part.strip()).replace("Plugin", "")).strip()   # "ReverbPlugin" -> "reverb"
        if c in EMPTY_CATEGORIES:
            continue
        flat = c.replace(" ", "")
        for key, what in CATEGORY:
            if key == c or key == flat or (len(key) > 3 and key in flat):
                return what
    return None


def _from_name(name):
    words = re.findall(r"[a-z][a-z-]*", _norm(name))
    for key, what in NAME_WORDS:
        if key in words:
            return what
    return None


_FMT_SUFFIX = re.compile(r"\s*\((?:lv2|lua|vst3?|au|audiounit|ladspa|clap)\)\s*$", re.I)


def native_info(name):
    """Look up a native HypnoMix plugin's metadata by name (format-agnostic), or None."""
    raw = _FMT_SUFFIX.sub("", str(name or "").strip())
    key = _norm(raw)
    canon = _NATIVE_BY_ALIAS.get(key)
    if not canon:
        return None
    meta = NATIVE_PLUGINS[canon]
    out = {
        "name": canon,
        "what": meta["what"],
        "category": meta["category"],
        "description": meta["description"],
        "tags": list(meta["tags"]),
    }
    if meta.get("mpe"):
        out["mpe"] = meta["mpe"]
    for k in ("blocks", "presets", "latency_ms", "beginner"):      # optional card facts (HypnoBoard, HypnoHarmony)
        if k in meta:
            out[k] = meta[k]
    return out


def native_catalogue():
    """Return a copy of the native HypnoMix plugin suite metadata table."""
    return {name: native_info(name) for name in NATIVE_PLUGINS}


def stock_info(info_or_key):
    """Look up Engine 0.6.0 stock LV2 or Lua MIDI FX rich metadata by dict, URI, script id, or name."""
    candidates = []
    if isinstance(info_or_key, dict):
        for field in ("uniqueId", "uri", "pluginId", "path", "name"):
            v = info_or_key.get(field)
            if v:
                s = str(v).strip()
                candidates.append(s)
                if "/" in s or "\\" in s:
                    base = Path(s).name
                    candidates.append(base)
                    candidates.append(Path(s).stem)
    elif info_or_key:
        s = str(info_or_key).strip()
        candidates.append(s)
        if "/" in s or "\\" in s:
            candidates.append(Path(s).name)
            candidates.append(Path(s).stem)
    for raw in candidates:
        cleaned = _FMT_SUFFIX.sub("", raw).strip().lower()
        meta = _STOCK_060_BY_KEY.get(cleaned) or _STOCK_060_BY_KEY.get(_norm(cleaned))
        if meta:
            out = {
                "name": meta["name"],
                "what": meta["what"],
                "category": meta["category"],
                "description": meta["description"],
                "tags": list(meta["tags"]),
                "defaults": dict(meta.get("defaults") or {}),
            }
            if meta.get("uri"):
                out["uri"] = meta["uri"]
                out["uniqueId"] = meta["uri"]
            if meta.get("script"):
                out["script"] = meta["script"]
            if meta.get("mpe"):
                out["mpe"] = meta["mpe"]
            return out
    return None


def describe(info, klass=None):
    """One plug-in of plugin_list_available -> (description, where it came from)."""
    name = str(info.get("name") or "")
    s060 = stock_info(info)
    if s060 and (
        info.get("type") in ("lv2", "lua", "LV2", "Lua", None, "")
        or str(info.get("typeLabel") or "") in ("LV2", "Lua", "")
        or str(info.get("uniqueId") or "").startswith("urn:hypnomix:")
    ):
        return s060["what"], "stock"
    if name in STOCK and (info.get("type") in ("lv2", "lua", "LV2", "Lua") or str(info.get("typeLabel")) in ("LV2", "Lua")):
        return STOCK[name], "stock"
    nat = native_info(name)
    if nat:
        return nat["what"], "native"
    k = _known(name)
    if k:
        return k, "store"
    for cat in (klass, info.get("category")):
        c = _from_category(cat)
        if c:
            if c == "gain" and info.get("isInstrument"):
                continue
            return c, "category"
    n = _from_name(name)
    if n:
        return n, "name"
    if info.get("isInstrument"):
        return "instrument", "kind"
    if info.get("isAnalyzer"):
        return "analyser", "kind"
    io = info.get("nInputs")
    io = io if isinstance(io, dict) else {}
    if info.get("needsMidiInput") and not io.get("audio"):
        return "MIDI effect", "kind"
    if info.get("isUtility"):
        return "utility", "kind"
    return "effect", "kind"


# ---------------------------------------------------------------- Turtle (the subset LV2 bundles use)
_TOKEN = re.compile(r'''
    (?P<ws>\s+|\#[^\n]*)
  | (?P<long>"""(?:[^"\\]|\\.|"(?!""))*"""|\'\'\'(?:[^'\\]|\\.|'(?!''))*\'\'\')
  | (?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
  | (?P<iri><[^<>"{}|^`\\\s]*>)
  | (?P<dir>@prefix|@base|PREFIX|BASE)
  | (?P<lang>@[A-Za-z][A-Za-z0-9-]*)
  | (?P<dt>\^\^)
  | (?P<num>[+-]?(?:\d+\.\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?|\d+(?:[eE][+-]?\d+)?))
  | (?P<punct>[;,\[\]()]|\.(?![A-Za-z0-9_]))
  | (?P<name>[A-Za-z_][\w.-]*:[\w.:%#/+-]*|_:[\w.-]+|:[\w.:%#/+-]*|[A-Za-z_][\w-]*)
''', re.X)
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


class Graph(dict):
    """subject -> {predicate: [objects]}; an object is ("iri", s), ("lit", value) or ("bnode", id)."""
    def one(self, s, p, default=None):
        v = self.get(s, {}).get(p)
        return v[0] if v else default

    def lit(self, s, p, default=None):
        v = self.one(s, p)
        return v[1] if v and v[0] == "lit" else default

    def all(self, s, p):
        return self.get(s, {}).get(p, [])


def parse_turtle(text, graph=None, base=""):
    """The triples of one Turtle file, added to `graph`. Tolerant: a statement it cannot read is skipped."""
    g = graph if graph is not None else Graph()
    toks, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            pos += 1
            continue
        pos = m.end()
        if m.lastgroup != "ws":
            toks.append((m.lastgroup, m.group()))
    prefixes, n, i = {}, len(toks), 0
    bn = [len(g)]
    depth = [0]

    def unescape(s):
        return re.sub(r'\\(.)', lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m.group(1), m.group(1)), s)

    def term(k):
        kind, v = toks[k]
        if kind == "iri":
            u = v[1:-1]
            return ("iri", u if re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", u) else base + u), k + 1
        if kind == "name":
            if v == "a":
                return ("iri", RDF_TYPE), k + 1
            if v in ("true", "false"):
                return ("lit", v == "true"), k + 1
            if v.startswith("_:"):
                return ("bnode", v), k + 1
            if ":" not in v:
                raise ValueError(v)
            pre, _, local = v.partition(":")
            return ("iri", prefixes.get(pre, pre + ":") + local), k + 1
        if kind in ("str", "long"):
            s = unescape(v[3:-3] if kind == "long" else v[1:-1])
            k += 1
            if k < n and toks[k][0] == "lang":
                k += 1
            elif k < n and toks[k][0] == "dt":
                k += 2
            return ("lit", s), k
        if kind == "num":
            return ("lit", float(v) if re.search(r"[.eE]", v) else int(v)), k + 1
        if kind == "punct" and v == "[":
            bn[0] += 1
            if depth[0] >= 64:
                raise ValueError("brackets nested too deep")
            depth[0] += 1
            b = ("bnode", f"_:b{bn[0]}")
            try:
                k = pol(b[1], k + 1)
            finally:
                depth[0] -= 1
            if toks[k] != ("punct", "]"):
                raise ValueError("]")
            return b, k + 1
        if kind == "punct" and v == "(":
            k += 1
            while toks[k] != ("punct", ")"):
                _, k = term(k)
            return ("lit", None), k + 1
        raise ValueError(v)

    def pol(subj, k):
        while k < n and not (toks[k][0] == "punct" and toks[k][1] in ".]"):
            pred, k = term(k)
            while True:
                obj, k = term(k)
                g.setdefault(subj, {}).setdefault(pred[1], []).append(obj)
                if k < n and toks[k] == ("punct", ","):
                    k += 1
                    continue
                break
            if not (k < n and toks[k] == ("punct", ";")):
                break
            while k < n and toks[k] == ("punct", ";"):
                k += 1
        return k

    while i < n:
        try:
            kind, v = toks[i]
            if kind == "dir":
                if v.lower().endswith("prefix"):
                    prefixes[toks[i + 1][1].rstrip(":")] = toks[i + 2][1][1:-1]
                    i += 3
                else:
                    i += 2
                if i < n and toks[i] == ("punct", "."):
                    i += 1
                continue
            subj, i = term(i)
            i = pol(subj[1], i)
            if i < n and toks[i] == ("punct", "."):
                i += 1
            else:
                raise ValueError("no end of statement")
        except (ValueError, IndexError, RecursionError):
            while i < n and toks[i] != ("punct", "."):       # skip to the end of the statement that could not be read
                i += 1
            i += 1
    return g


LV2 = "http://lv2plug.in/ns/lv2core#"
UNITS = "http://lv2plug.in/ns/extensions/units#"
PG = "http://lv2plug.in/ns/ext/port-groups#"
PSET = "http://lv2plug.in/ns/ext/presets#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
PPROP = "http://lv2plug.in/ns/ext/port-props#"
INLINE = "http://harrisonconsoles.com/lv2/inlinedisplay#interface"
UNIT_SYMBOL = {"db": "dB", "hz": "Hz", "khz": "kHz", "mhz": "MHz", "ms": "ms", "s": "s", "min": "min", "pc": "%", "coef": "",
               "bpm": "BPM", "cent": "ct", "semitone12TET": "st", "oct": "oct", "degree": "°", "midiNote": "note", "bar": "bars",
               "beat": "beats", "frame": "frames", "m": "m", "cm": "cm", "mm": "mm", "km": "km", "inch": "in", "mile": "mi"}


def _unit(g, obj):
    """A unit:unit object -> (symbol, printf-style render or None)."""
    if not obj:
        return None, None
    kind, v = obj
    if kind == "iri" and v.startswith(UNITS) and v[len(UNITS):] in UNIT_SYMBOL:
        return UNIT_SYMBOL[v[len(UNITS):]], None
    sym, render = g.lit(v, UNITS + "symbol"), g.lit(v, UNITS + "render")
    if sym is None and isinstance(render, str):                       # "%.2f dB": the unit is what follows the number
        m = re.match(r"\s*%[-+ 0#]*\d*(?:\.\d+)?[a-zA-Z]\s*(.*)$", render)
        sym = m.group(1).strip() if m else None
    sym = sym.strip().replace("%%", "%") if isinstance(sym, str) else None     # a printf format escapes its percent sign
    return (sym or None), (render if isinstance(render, str) else None)


def lv2_bundle(folder):
    """One .lv2 bundle -> {plug-in URI: meta}. Reads the bundle's .ttl files only."""
    folder_path = Path(folder)
    try:
        resolved = folder_path.resolve()
        folder_resolved = str(resolved)
        base = resolved.as_uri() + "/"
        files = sorted(p for p in folder_path.iterdir() if p.suffix == ".ttl" and p.is_file())
    except (OSError, ValueError, RuntimeError):
        return {}
    entries = []
    for p in files:
        try:
            entries.append((p, p.stat()))
        except OSError:
            continue
    sig = tuple((p.name, st.st_mtime_ns, st.st_size) for p, st in entries)
    cache_key = (folder_resolved, sig)
    cached = _cache_get(_lv2_cache, cache_key)
    if cached is not _MISS:
        return cached
    g = Graph()
    read_error = False
    for f, st in entries:
        try:
            if st.st_size <= MAX_TTL:
                parse_turtle(f.read_text(encoding="utf-8", errors="replace"), g, base)
        except OSError:
            read_error = True
            continue
        except (ValueError, RecursionError):
            continue
    out = {}
    for s, po in list(g.items()):
        if LV2 + "port" not in po or s.startswith("_:"):
            continue
        klass = [o[1][len(LV2):] for o in po.get(RDF_TYPE, []) if o[0] == "iri" and o[1].startswith(LV2) and o[1] != LV2 + "Plugin"]
        params, symbols = {}, {}
        for kind, b in po[LV2 + "port"]:
            types = {o[1] for o in g.all(b, RDF_TYPE)}
            ix = g.lit(b, LV2 + "index")
            if LV2 + "ControlPort" not in types or not isinstance(ix, int):
                continue
            sym = g.lit(b, LV2 + "symbol")
            if isinstance(sym, str):
                symbols[sym] = ix
            m = {}
            d = g.lit(b, LV2 + "default")
            if isinstance(d, (int, float)) and not isinstance(d, bool):
                m["def"] = d
            unit, render = _unit(g, g.one(b, UNITS + "unit"))
            if unit:
                m["unit"] = unit
            if render:
                m["render"] = render
            doc = g.lit(b, RDFS + "comment")
            if isinstance(doc, str) and doc.strip():
                m["doc"] = " ".join(doc.split())[:300]
            grp = g.one(b, PG + "group")
            if grp:
                label = g.lit(grp[1], LV2 + "name") or g.lit(grp[1], RDFS + "label")
                if isinstance(label, str) and label.strip():
                    m["group"] = label.strip()
            props = {o[1] for o in g.all(b, LV2 + "portProperty")}
            if PPROP + "notOnGUI" in props:
                m["notOnGui"] = True
            if m:
                params[str(ix)] = m
        presets = []
        for ps, ppo in g.items():
            if ("iri", PSET + "Preset") not in ppo.get(RDF_TYPE, []) or ("iri", s) not in ppo.get(LV2 + "appliesTo", []):
                continue
            label = g.lit(ps, RDFS + "label")
            values = []
            for _, b in ppo.get(LV2 + "port", []):
                sym, v = g.lit(b, LV2 + "symbol"), g.lit(b, PSET + "value")
                if sym in symbols and isinstance(v, (int, float)) and not isinstance(v, bool):
                    values.append([str(symbols[sym]), v])
            if isinstance(label, str) and label.strip() and values:
                presets.append({"name": label.strip(), "values": sorted(values, key=lambda x: int(x[0]))})
        out[s] = {"by": "port", "klass": klass[0] if klass else "", "params": params,
                  "inline": ("iri", INLINE) in po.get(LV2 + "extensionData", []),
                  "presets": sorted(presets, key=lambda p: p["name"].lower())}
    if not read_error:
        _cache_put(_lv2_cache, cache_key, out)
    return out


def lv2_dirs(engine=None):
    """Where LV2 bundles are: the engine's own, then the standard folders of this system (LV2_PATH first)."""
    out = []
    if engine:
        out.append(Path(engine).parent.parent / "lib" / "LV2")
    for p in (os.environ.get("LV2_PATH") or "").split(os.pathsep):
        if p:
            out.append(Path(p))
    home = Path.home()
    if sys.platform == "darwin":
        out += [home / "Library/Audio/Plug-Ins/LV2", Path("/Library/Audio/Plug-Ins/LV2")]
    elif os.name == "nt":
        out += [Path(os.environ.get("APPDATA") or home) / "LV2", Path(os.environ.get("COMMONPROGRAMFILES") or "C:/Program Files/Common Files") / "LV2"]
    else:
        out += [home / ".lv2", Path("/usr/local/lib/lv2"), Path("/usr/lib/lv2")]
    seen, uniq = set(), []
    for p in out:
        if str(p) not in seen:
            seen.add(str(p))
            uniq.append(p)
    return uniq


# ---------------------------------------------------------------- Lua (a script's literal tables)
_LONG_OPEN = re.compile(r"\[(=*)\[")


class _Lua:
    """Reads a Lua table constructor of literals. A value that is not a literal (a call, a variable, an expression)
    reads as None: nothing is run."""
    def __init__(self, text, pos):
        self.s, self.i = text, pos
        self.steps, self.cap = 0, 20 * len(text) + 1000        # a hard stop: no input can make the reader spin

    def tick(self):
        self.steps += 1
        if self.steps > self.cap:
            raise ValueError("too many steps")

    def long_open(self, i):
        """The level of a long bracket ([[ is 0, [==[ is 2) that opens at i, or None."""
        m = _LONG_OPEN.match(self.s, i)
        return len(m.group(1)) if m else None

    def long_end(self, i, level):
        """Where the long bracket opened at i (after its opener) closes; an unclosed one is an error."""
        e = self.s.find("]" + "=" * level + "]", i)
        if e < 0:
            raise ValueError("unterminated long bracket")
        return e + level + 2

    def ws(self):
        s = self.s
        while self.i < len(s):
            self.tick()
            if s[self.i].isspace():
                self.i += 1
            elif s.startswith("--", self.i) and self.long_open(self.i + 2) is not None:
                lv = self.long_open(self.i + 2)
                try:
                    self.i = self.long_end(self.i + 4 + lv, lv)
                except ValueError:
                    self.i = len(s)                              # an unclosed comment runs to the end
            elif s.startswith("--", self.i):
                e = s.find("\n", self.i)
                self.i = len(s) if e < 0 else e
            else:
                break

    def string(self):
        s, q = self.s, self.s[self.i]
        if q == "[":
            lv = self.long_open(self.i)
            if lv is None:
                raise ValueError("[")
            a = self.i + lv + 2
            e = self.long_end(a, lv)
            v, self.i = s[a:e - lv - 2], e
            return v
        j, out = self.i + 1, []
        while j < len(s) and s[j] != q:
            self.tick()
            if s[j] == "\\" and j + 1 < len(s):
                out.append({"n": "\n", "t": "\t"}.get(s[j + 1], s[j + 1]))
                j += 2
            else:
                out.append(s[j])
                j += 1
        self.i = j + 1
        return "".join(out)

    def skip(self):
        """Past an expression that is not a literal, up to the , ; or } that ends it."""
        s, depth = self.s, 0
        while self.i < len(s):
            self.tick()
            c = s[self.i]
            if c in "\"'" or self.long_open(self.i) is not None:
                self.string()
                continue
            if s.startswith("--", self.i):
                self.ws()
                continue
            if c in "({[":
                depth += 1
            elif c in ")]":
                depth -= 1
            elif c == "}":
                if depth == 0:
                    return
                depth -= 1
            elif c in ",;" and depth == 0:
                return
            self.i += 1

    def value(self):
        self.ws()
        s, start = self.s, self.i
        c = s[self.i] if self.i < len(s) else ""
        v, ok = None, False
        if c == "{":
            v, ok = self.table(), True
        elif c in "\"'" or self.long_open(self.i) is not None:
            v, ok = self.string(), True
        else:
            m = re.compile(r"[+-]?(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)").match(s, self.i)
            w = re.compile(r"(true|false|nil)\b").match(s, self.i)
            if m:
                t = m.group()
                v, ok = (int(t, 16) if t.lower().lstrip("+-").startswith("0x") else float(t) if re.search(r"[.eE]", t) else int(t)), True
                self.i = m.end()
            elif w:
                v, ok = {"true": True, "false": False, "nil": None}[w.group(1)], True
                self.i = w.end()
        self.ws()
        if not ok or (self.i < len(s) and s[self.i] not in ",;}]"):    # 2 * x, f (y), "a" .. b: not a literal
            self.i = start if not ok else self.i
            self.skip()
            return None
        return v

    def table(self):
        s = self.s
        self.depth = getattr(self, "depth", 0) + 1
        if self.depth > 64:
            raise ValueError("tables nested too deep")
        try:
            return self._table(s)
        finally:
            self.depth -= 1

    def _table(self, s):
        self.i += 1
        arr, rec = [], {}
        while True:
            self.tick()
            self.ws()
            if self.i >= len(s):
                raise ValueError("unfinished table")
            if s[self.i] == "}":
                self.i += 1
                break
            key = None
            m = re.compile(r"([A-Za-z_]\w*)\s*=(?!=)").match(s, self.i)
            if m:
                key, self.i = m.group(1), m.end()
            elif s[self.i] == "[" and self.long_open(self.i) is None:
                self.i += 1
                key = self.value()
                self.ws()
                if s[self.i] != "]":
                    raise ValueError("]")
                self.i += 1
                self.ws()
                if s[self.i] != "=":
                    raise ValueError("=")
                self.i += 1
            v = self.value()
            if key is None:
                arr.append(v)
            else:
                rec[key] = v
            self.ws()
            if self.i < len(s) and s[self.i] in ",;":
                self.i += 1
        if arr and not rec:
            return arr
        if arr:
            rec["__array"] = arr
        return rec


def _lua_table(text, func):
    """The first table constructor in `function <func> ()`, or None."""
    m = re.search(r"\bfunction\s+" + func + r"\s*\(", text)
    if not m:
        return None
    b = text.find("{", m.end())
    if b < 0:
        return None
    try:
        return _Lua(text, b).table()
    except (ValueError, IndexError, RecursionError):
        return None


def lua_script(path):
    """One Lua plug-in script -> meta (params by position in its dsp_params list), or None."""
    p = Path(path)
    if p.suffix != ".lua":
        return None
    try:
        p_resolved = str(p.resolve())
        st = p.stat()
    except (OSError, ValueError, RuntimeError):
        return None
    if st.st_size > MAX_LUA:
        return None
    cache_key = (p_resolved, (st.st_mtime_ns, st.st_size))
    cached = _cache_get(_lua_cache, cache_key)
    if cached is not _MISS:
        return cached
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rows = _lua_table(text, "dsp_params")
    if not isinstance(rows, list):
        _cache_put(_lua_cache, cache_key, None)
        return None
    params, names = {}, []
    for ix, r in enumerate(rows):
        if not isinstance(r, dict):
            names.append(None)
            continue
        names.append(r.get("name") if isinstance(r.get("name"), str) else None)
        m = {}
        d = r.get("default")
        if isinstance(d, (int, float)) and not isinstance(d, bool):
            m["def"] = d
        if isinstance(r.get("unit"), str) and r["unit"].strip():
            m["unit"] = r["unit"].strip()
        if isinstance(r.get("doc"), str) and r["doc"].strip():
            m["doc"] = " ".join(r["doc"].split())[:300]
        if m:
            m["name"] = names[-1]
            params[str(ix)] = m
    preset_rows = _lua_table(text, "presets")
    presets = []
    for r in preset_rows if isinstance(preset_rows, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("name"), str) or not isinstance(r.get("params"), dict):
            continue
        values = []
        for k, v in r["params"].items():
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            ix = k if isinstance(k, int) else (names.index(k) if k in names else None)
            if isinstance(ix, int) and 0 <= ix < len(names):
                values.append([str(ix), v])
        if values:
            presets.append({"name": r["name"], "values": sorted(values, key=lambda x: int(x[0]))})
    result = {"by": "index", "klass": "", "inline": bool(re.search(r"\bfunction\s+render_inline\s*\(", text)),
              "params": params, "names": names, "presets": presets}
    _cache_put(_lua_cache, cache_key, result)
    return result


# ---------------------------------------------------------------- the answer
_cache = {"key": None, "value": None}


def catalogue(plugins, engine=None, dirs=None):
    """plugin_list_available's plug-ins -> {"what": {pluginId: {what, from[, mpe]}}, "meta": {uniqueId: meta}}."""
    lv2 = {}
    plugins = [p for p in plugins if isinstance(p, dict)] if isinstance(plugins, (list, tuple)) else []   # the engine's answer, not trusted
    if any(str(p.get("typeLabel") or p.get("type") or "").lower() == "lv2" for p in plugins):
        for d in (dirs if dirs is not None else lv2_dirs(engine)):
            try:
                bundles = sorted(b for b in Path(d).iterdir() if b.suffix == ".lv2" and b.is_dir())
            except (OSError, ValueError):
                continue
            for b in bundles:
                try:
                    found = lv2_bundle(b)
                except Exception:                                # one unreadable bundle is skipped, the rest are kept
                    continue
                for uri, m in found.items():
                    lv2.setdefault(uri, m)                       # the first folder wins, as in the engine
    what, meta = {}, {}
    for p in plugins:
        kind = str(p.get("typeLabel") or p.get("type") or "").lower()
        uid = str(p.get("uniqueId") or "")
        m = None
        if kind == "lv2":
            m = lv2.get(uid)
        elif kind == "lua" and str(p.get("path") or "").endswith(".lua"):
            m = lua_script(p["path"])
        if m and uid:
            meta[uid] = m
        w, src = describe(p, (m or {}).get("klass"))
        entry = {"what": w, "from": src}
        if src == "stock":
            s060 = stock_info(p)
            if s060:
                entry["description"] = s060["description"]
                entry["category"] = s060["category"]
                entry["tags"] = list(s060["tags"])
                entry["defaults"] = dict(s060["defaults"])
                if s060.get("script"):
                    entry["script"] = s060["script"]
                if s060.get("mpe"):
                    entry["mpe"] = s060["mpe"]
            note = MPE_NOTES.get(str(p.get("name") or ""))
            if note and "mpe" not in entry:
                entry["mpe"] = note
        elif src == "native":
            nat = native_info(str(p.get("name") or ""))
            if nat:
                entry["description"] = nat["description"]
                entry["category"] = nat["category"]
                entry["tags"] = list(nat["tags"])
                if nat.get("mpe"):
                    entry["mpe"] = nat["mpe"]
        what[str(p.get("pluginId") or uid or p.get("name"))] = entry
    return {"what": what, "meta": meta}


def for_engine(engine_call, engine=None):
    """Ask the engine for its plug-ins and describe them (kept until the list changes)."""
    r = engine_call("tools/call", {"name": "plugin_list_available", "arguments": {}})
    sc = r.get("structuredContent") if isinstance(r, dict) else None
    plugins = sc.get("plugins") if isinstance(sc, dict) else None
    plugins = [p for p in plugins if isinstance(p, dict)] if isinstance(plugins, list) else []
    key = (str(engine), tuple(sorted(str(p.get("pluginId")) for p in plugins)))
    with _lock:
        if _cache["key"] == key:
            return _cache["value"]
    val = catalogue(plugins, engine)
    with _lock:
        if _cache["key"] != key:
            _cache.update(key=key, value=val)
        return _cache["value"]
