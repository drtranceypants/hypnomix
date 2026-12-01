"""Live devices carried into a HypnoMix Studio session by `als2ardour` (and `hypnomix import` of a .als): the stock
devices that HypnoMix Studio's own plug-ins can take with their settings.

    Live device        HypnoMix Studio              carried
    EQ Eight           ACE EQ (one per channel)     low cut on the High Pass band, high cut on the Low Pass band
                                                    (12 or 48 dB/oct, as Live's 12 / 48), low shelf (L), up to four
                                                    bells (1-4, width in octaves from Q), high shelf (H), Gain (as
                                                    Master Gain); band gains times Scale. More than four bells: a
                                                    second ACE EQ after it for the rest
    Compressor         ACE Compressor (stereo)      Threshold (with +3 dB crest offset in RMS mode), Ratio, Attack,
                       (or ACE Expander in Expand)  Release (Auto as Auto Release), Knee, Makeup, Dry/Wet (as Mix);
                                                    Expand mode maps to ACE Expander (stereo)
    Glue Compressor    ACE Compressor (stereo)      Threshold, Ratio, Attack, Release (Auto as Auto Release), Range
                                                    (Off at 60 dB and over), Makeup, Dry/Wet (as Mix); knee 4 dB
                                                    (Knee 0.67), the soft knee HypnoMix's compressor model gives Glue
    Saturator          Hypnomix Saturator           Drive, Output, Dry/Wet (as Mix) and the curve: Analog Clip, Soft
                                                    Sine, and (in a Live 12 set) Digital Clip as Hard Clip
    Delay              ACE Delay (one per channel)  Sync BPM + synced note division (or free ms Time), Feedback,
                                                    Dry/Wet, bandpass upper cutoff as LPF
    Echo               ACE Delay (one per channel)  Sync BPM + note/triplet/dotted/16th division (or free ms Time),
                                                    Feedback, Feedback Invert, LPF, Dry/Wet, Output Gain
    Reverb             HypnoMix Reverb              Pre-delay, Size, Decay Time, Low/High Cut, High/Low Damping,
                                                    Diffusion, Early Reflections, Stereo Width, Freeze, Dry/Wet
    Channel EQ         ACE EQ (one per channel)     80 Hz High Pass, Low Shelf, Mid bell + frequency, High Shelf,
                                                    Output Gain
    Gate               ACE Expander (stereo)        Threshold, Attack, Release (fixed 20:1 ratio; Floor/Hold noted)
    Multiband Dynamics HypnoMix Multiband           Low/Mid and Mid/High crossovers, Amount, Time Scale, Output,
                                                    RMS/Peak detection, per-band above/below thresholds & ratios,
                                                    attack, release, gain, solo and bypass
    Auto Filter        HypnoMix Filter              Mode (LP/HP/BP/Notch), Slope (12/24 dB/oct), Frequency,
                                                    Resonance, Drive, LFO and Envelope modulation, Mix
    Chorus / Ensemble  HypnoMix Chorus              Mode (Chorus/Ensemble/Vibrato), Delay, Rate, Amount, Feedback,
                                                    Width, Warmth, Dry/Wet
    Audio Effect Rack  carried chain / ACE Delay    single-chain racks unpack their carried devices in order;
                       or HypnoMix Reverb           2-branch dry/wet racks around Echo, Delay or Reverb (such as
                                                    Dub Echo) approximate the wet branch with blended Dry/Wet
    Utility / Limiter  Hypnomix Utility / Limiter   registered from `als_devices_util.py`

Never guessed: whatever a device has that the plug-in cannot do is listed with the device in IMPORT-REPORT.md
(EQ Eight: notches, a second cut or shelf, a cut or shelf Q other than 0.71, Adaptive Q, values outside ACE EQ's
ranges, L/R and M/S modes, which are not carried at all; Compressor / Glue: sidechain EQ, Lookahead, Gain
Compensation, Soft clip, external sidechains, which are not carried at all; Saturator: the Color filter, the output
Soft Clip, the other curves; Delay / Echo: Ping Pong, unlinked L/R times, modulation, reverb/noise/wobble/ducking;
multi-chain parallel racks). A value outside the plug-in's range is set to the nearest it has and listed. A device
switched off in Live comes across switched off (the plug-in deactivated). Automation of a carried device's controls
is not carried (its own setting is), and says so. Every other device is listed as before.

The plug-ins' controls are written by their port symbols and numbers (the LV2 descriptions in HypnoMix Studio's
`libs/plugins`), together with the values the session reader (`project/ardour.py`) reads. The new controls (ACE EQ's
High Pass / Low Pass, ACE Compressor's Range / Auto Release / Mix) are written only when a device needs them, so a
HypnoMix Studio from before them loads the rest as it is (and ignores those, which the report says).
"""
import math
import xml.etree.ElementTree as ET

# (index, symbol, name, default, low, high, toggle): the LV2 control inputs, as the .ttl files describe them
ACE_EQ_PORTS = [
    (0, "freql", "Frequency L", 160.0, 20.0, 20000.0, False), (1, "gl", "Gain L", 0.0, -20.0, 20.0, False),
    (2, "freq1", "Frequency 1", 300.0, 20.0, 20000.0, False), (3, "g1", "Gain 1", 0.0, -20.0, 20.0, False),
    (4, "bw1", "Bandwidth 1", 1.0, 0.1, 4.0, False),
    (5, "freq2", "Frequency 2", 1000.0, 20.0, 20000.0, False), (6, "g2", "Gain 2", 0.0, -20.0, 20.0, False),
    (7, "bw2", "Bandwidth 2", 1.0, 0.1, 4.0, False),
    (8, "freq3", "Frequency 3", 2500.0, 20.0, 20000.0, False), (9, "g3", "Gain 3", 0.0, -20.0, 20.0, False),
    (10, "bw3", "Bandwidth 3", 1.0, 0.1, 4.0, False),
    (11, "freq4", "Frequency 4", 6000.0, 20.0, 20000.0, False), (12, "g4", "Gain 4", 0.0, -20.0, 20.0, False),
    (13, "bw4", "Bandwidth 4", 1.0, 0.1, 4.0, False),
    (14, "freqh", "Frequency H", 9000.0, 20.0, 20000.0, False), (15, "gh", "Gain H", 0.0, -20.0, 20.0, False),
    (16, "master", "Master Gain", 0.0, -20.0, 20.0, False),
    (17, "filtogl", "Filter L", 1, 0, 1, True), (18, "filtog1", "Filter 1", 1, 0, 1, True),
    (19, "filtog2", "Filter 2", 1, 0, 1, True), (20, "filtog3", "Filter 3", 1, 0, 1, True),
    (21, "filtog4", "Filter 4", 1, 0, 1, True), (22, "filtogh", "Filter H", 1, 0, 1, True),
    (23, "enable", "Enable", 1, 0, 1, True),
    (26, "hpon", "High Pass", 0, 0, 1, True), (27, "hpfreq", "High Pass Frequency", 30.0, 10.0, 20000.0, False),
    (28, "hpslope", "High Pass Slope", 12, 12, 48, False),
    (29, "lpon", "Low Pass", 0, 0, 1, True), (30, "lpfreq", "Low Pass Frequency", 18000.0, 10.0, 20000.0, False),
    (31, "lpslope", "Low Pass Slope", 12, 12, 48, False),
]
ACE_COMP_PORTS = [
    (0, "att", "Attack", 10.0, 0.1, 100.0, False), (1, "rel", "Release", 80.0, 1.0, 2000.0, False),
    (2, "kn", "Knee", 0.0, 0.0, 8.0, False), (3, "rat", "Ratio", 4.0, 1.0, 20.0, False),
    (4, "thr", "Threshold", 0.0, -60.0, 0.0, False), (5, "mak", "Makeup", 0.0, 0.0, 30.0, False),
    (9, "sidech", "Sidechain", 0, 0, 1, True), (10, "enable", "Enable", 1, 0, 1, True),
    (16, "range", "Range", 60.0, 0.0, 60.0, False), (17, "autorel", "Auto Release", 0, 0, 1, True),
    (18, "mix", "Mix", 100.0, 0.0, 100.0, False),
]
SATURATOR_PORTS = [
    (0, "drive", "Drive", 0.0, -12.0, 36.0, False), (1, "curve", "Curve", 0, 0, 2, False),
    (2, "output", "Output", 0.0, -36.0, 12.0, False), (3, "mix", "Mix", 100.0, 0.0, 100.0, False),
    (4, "enable", "Enable", 1, 0, 1, True),
]
ACE_EXP_PORTS = [
    (0, "att", "Attack", 0.1, 0.1, 100.0, False), (1, "rel", "Release", 500.0, 1.0, 2000.0, False),
    (2, "kn", "Knee", 0.0, 0.0, 8.0, False), (3, "rat", "Ratio", 4.0, 1.0, 100.0, False),
    (4, "thr", "Threshold", -30.0, -60.0, 0.0, False), (5, "mak", "Makeup", 0.0, 0.0, 30.0, False),
    (9, "sidech", "Sidechain", 0, 0, 1, True), (10, "enable", "Enable", 1, 0, 1, True),
]
ACE_DELAY_PORTS = [
    (3, "inv", "Invert", 0, 0, 1, True), (4, "sync", "Sync BPM", 0, 0, 1, True),
    (5, "time", "Time", 160.0, 1.0, 8000.0, False), (6, "div", "Divisor", 4, 1, 48, False),
    (7, "drywet", "Dry/Wet", 50.0, 0.0, 100.0, False), (8, "feedback", "Feedback", 20.0, 0.0, 100.0, False),
    (9, "lpf", "LPF", 6000.0, 20.0, 20000.0, False), (10, "gain", "Output Gain", 0.0, -60.0, 20.0, False),
    (12, "enable", "Enable", 1, 0, 1, True), (13, "dot", "Dotted", 0, 0, 1, True),
]
ACE_REVERB_PORTS = [
    (4, "blend", "Blend", 0.3, 0.0, 1.0, False), (5, "roomsz", "Room Size", 0.5, 0.5, 1.0, False),
    (6, "enable", "Enable", 1, 0, 1, True),
]
UTILITY_PORTS = [
    (0, "gain", "Gain", 0.0, -70.0, 35.0, False), (1, "width", "Width", 100.0, 0.0, 200.0, False),
    (2, "mono", "Mono", 0, 0, 1, True), (3, "bassmono", "Bass Mono", 0, 0, 1, True),
    (4, "bassfreq", "Bass Mono Frequency", 120.0, 20.0, 500.0, False),
    (5, "phase_l", "Phase Invert L", 0, 0, 1, True), (6, "phase_r", "Phase Invert R", 0, 0, 1, True),
    (7, "dc", "DC Filter", 0, 0, 1, True), (8, "mute", "Mute", 0, 0, 1, True),
    (9, "balance", "Balance", 0.0, -100.0, 100.0, False), (10, "enable", "Enable", 1, 0, 1, True),
]
HX_REVERB_PORTS = [
    (0, "predelay", "Pre-delay", 10.0, 0.0, 250.0, False),
    (1, "size", "Size", 1.0, 0.25, 2.0, False),
    (2, "decay", "Decay Time", 2.0, 0.2, 30.0, False),
    (3, "low_cut", "Low Cut", 20.0, 20.0, 2000.0, False),
    (4, "high_cut", "High Cut", 20000.0, 1000.0, 20000.0, False),
    (5, "high_damp_freq", "High Damping Freq", 4500.0, 500.0, 16000.0, False),
    (6, "high_damp_ratio", "High Damping Ratio", 0.5, 0.1, 1.0, False),
    (7, "low_damp_ratio", "Low Damping Ratio", 1.0, 0.2, 2.0, False),
    (8, "diffusion", "Diffusion", 75.0, 0.0, 100.0, False),
    (9, "er_level", "Early Reflections", 35.0, 0.0, 100.0, False),
    (10, "width", "Stereo Width", 100.0, 0.0, 100.0, False),
    (11, "freeze", "Freeze", 0, 0, 1, True),
    (12, "mix", "Dry/Wet", 30.0, 0.0, 100.0, False),
    (13, "enable", "Enable", 1, 0, 1, True),
]
HX_FILTER_PORTS = [
    (0, "mode", "Mode", 0, 0, 3, False),
    (1, "slope", "Slope", 0, 0, 1, False),
    (2, "freq", "Frequency", 1000.0, 20.0, 20000.0, False),
    (3, "q", "Resonance", 0.7071, 0.5, 10.0, False),
    (4, "drive", "Drive", 0.0, 0.0, 24.0, False),
    (5, "lfo_amount", "LFO Amount", 0.0, 0.0, 4.0, False),
    (6, "lfo_rate", "LFO Rate", 1.0, 0.05, 30.0, False),
    (7, "lfo_sync", "LFO Sync", 0, 0, 1, True),
    (8, "lfo_div", "LFO Division", 4, 0, 11, False),
    (9, "lfo_shape", "LFO Shape", 0, 0, 3, False),
    (10, "lfo_phase", "LFO Stereo Phase", 0.0, 0.0, 180.0, False),
    (11, "env_amount", "Envelope Amount", 0.0, -4.0, 4.0, False),
    (12, "env_attack", "Envelope Attack", 10.0, 0.5, 500.0, False),
    (13, "env_release", "Envelope Release", 100.0, 5.0, 2000.0, False),
    (14, "mix", "Mix", 100.0, 0.0, 100.0, False),
    (15, "enable", "Enable", 1, 0, 1, True),
]
HX_CHORUS_PORTS = [
    (0, "mode", "Mode", 0, 0, 2, False),
    (1, "delay", "Delay", 7.0, 1.0, 30.0, False),
    (2, "rate", "Rate", 0.8, 0.0, 20.0, False),
    (3, "sync", "Sync BPM", 0, 0, 1, True),
    (4, "div", "Sync Division", 4, 1, 32, False),
    (5, "amount", "Amount", 50.0, 0.0, 100.0, False),
    (6, "feedback", "Feedback", 0.0, -95.0, 95.0, False),
    (7, "width", "Width", 100.0, 0.0, 200.0, False),
    (8, "warmth", "Warmth", 0.0, 0.0, 100.0, False),
    (9, "mix", "Dry/Wet", 50.0, 0.0, 100.0, False),
    (10, "enable", "Enable", 1, 0, 1, True),
]
HX_MULTIBAND_PORTS = [
    (0, "xover_low", "Low/Mid Crossover", 120.0, 20.0, 4000.0, False),
    (1, "xover_high", "Mid/High Crossover", 2500.0, 100.0, 18000.0, False),
    (2, "amount", "Amount", 100.0, 0.0, 100.0, False),
    (3, "time_scale", "Time Scale", 100.0, 10.0, 1000.0, False),
    (4, "output", "Output", 0.0, -36.0, 36.0, False),
    (5, "rms_mode", "RMS Detection", 0, 0, 1, True),
    (6, "enable", "Enable", 1, 0, 1, True),
    (7, "low_above_thresh", "Low Above Threshold", -12.0, -60.0, 0.0, False),
    (8, "low_above_ratio", "Low Above Ratio", 1.0, 1.0, 100.0, False),
    (9, "low_below_thresh", "Low Below Threshold", -40.0, -80.0, 0.0, False),
    (10, "low_below_ratio", "Low Below Ratio", 1.0, 0.1, 10.0, False),
    (11, "low_attack", "Low Attack", 10.0, 0.1, 200.0, False),
    (12, "low_release", "Low Release", 100.0, 10.0, 2000.0, False),
    (13, "low_gain", "Low Gain", 0.0, -36.0, 36.0, False),
    (14, "low_solo", "Low Solo", 0, 0, 1, True),
    (15, "low_bypass", "Low Bypass", 0, 0, 1, True),
    (16, "mid_above_thresh", "Mid Above Threshold", -12.0, -60.0, 0.0, False),
    (17, "mid_above_ratio", "Mid Above Ratio", 1.0, 1.0, 100.0, False),
    (18, "mid_below_thresh", "Mid Below Threshold", -40.0, -80.0, 0.0, False),
    (19, "mid_below_ratio", "Mid Below Ratio", 1.0, 0.1, 10.0, False),
    (20, "mid_attack", "Mid Attack", 10.0, 0.1, 200.0, False),
    (21, "mid_release", "Mid Release", 100.0, 10.0, 2000.0, False),
    (22, "mid_gain", "Mid Gain", 0.0, -36.0, 36.0, False),
    (23, "mid_solo", "Mid Solo", 0, 0, 1, True),
    (24, "mid_bypass", "Mid Bypass", 0, 0, 1, True),
    (25, "high_above_thresh", "High Above Threshold", -12.0, -60.0, 0.0, False),
    (26, "high_above_ratio", "High Above Ratio", 1.0, 1.0, 100.0, False),
    (27, "high_below_thresh", "High Below Threshold", -40.0, -80.0, 0.0, False),
    (28, "high_below_ratio", "High Below Ratio", 1.0, 0.1, 10.0, False),
    (29, "high_attack", "High Attack", 10.0, 0.1, 200.0, False),
    (30, "high_release", "High Release", 100.0, 10.0, 2000.0, False),
    (31, "high_gain", "High Gain", 0.0, -36.0, 36.0, False),
    (32, "high_solo", "High Solo", 0, 0, 1, True),
    (33, "high_bypass", "High Bypass", 0, 0, 1, True),
]
# the controls a HypnoMix Studio from before ACE EQ's cuts and ACE Compressor's extras does not have: written only when used
NEW_CONTROLS = {"High Pass", "High Pass Frequency", "High Pass Slope", "Low Pass", "Low Pass Frequency",
                "Low Pass Slope", "Range", "Auto Release", "Mix"}
PLUGINS = {
    "ACE EQ": ("urn:ardour:a-eq", ACE_EQ_PORTS, 1),                     # mono: one instance per channel
    "ACE Compressor (stereo)": ("urn:ardour:a-comp#stereo", ACE_COMP_PORTS, 2),
    "ACE Expander (stereo)": ("urn:ardour:a-exp#stereo", ACE_EXP_PORTS, 2),
    "ACE Delay": ("urn:ardour:a-delay", ACE_DELAY_PORTS, 1),            # mono: one instance per channel
    "ACE Reverb": ("urn:ardour:a-reverb", ACE_REVERB_PORTS, 2),
    "Hypnomix Utility": ("urn:hypnomix:utility", UTILITY_PORTS, 2),
    "Hypnomix Saturator": ("urn:hypnomix:saturator", SATURATOR_PORTS, 2),
    "HypnoMix Reverb": ("urn:hypnomix:reverb", HX_REVERB_PORTS, 2),
    "HypnoMix Filter": ("urn:hypnomix:filter", HX_FILTER_PORTS, 2),
    "HypnoMix Chorus": ("urn:hypnomix:chorus", HX_CHORUS_PORTS, 2),
    "HypnoMix Multiband": ("urn:hypnomix:multiband", HX_MULTIBAND_PORTS, 2),
}

GLUE_ATTACK = [0.01, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0]                 # ms, Live's steps (as `engineer/sidechain.py`)
GLUE_RELEASE = [100.0, 200.0, 400.0, 600.0, 800.0, 1200.0, None]     # ms; None = Auto
GLUE_RATIO = [2.0, 4.0, 10.0]
GLUE_KNEE_DB = 4.0                   # HypnoMix's compressor model gives Glue a 4 dB soft knee (`read_glue`)
COMP_LOOKAHEAD_MS = [0.0, 1.0, 10.0]
RMS_TO_PEAK_DB = 20.0 * math.log10(math.sqrt(2.0))                   # +3.01 dB sine crest offset for RMS->Peak
ACE_RANGE_OFF = 60.0
BUTTERWORTH_Q = 0.7071
# Live Delay's 8 synced buttons (checked against Live 12 Core Library presets): index -> (ACE Divisor, Dotted, label, exact)
DELAY_SYNC_STEPS = [
    (16, 0, "1/16", True), (8, 0, "1/8", True), (8, 1, "1/8D", True), (4, 0, "1/4", True),
    (4, 0, "5/16", False), (4, 1, "1/4D", True), (2, 0, "1/2", True), (1, 0, "1/1", True),
]
# Live Echo's synced divisions (checked against Live 12 Core Library presets)
ECHO_DIV_NOTES = {0: (1, 0, "1/1"), -1: (2, 0, "1/2"), -2: (4, 0, "1/4"), -3: (8, 0, "1/8"), -4: (16, 0, "1/16"),
                  -5: (32, 0, "1/32")}
ECHO_DIV_TRIPLET = {-2: (6, 0, "1/4T"), -3: (12, 0, "1/8T"), -4: (24, 0, "1/16T"), -5: (48, 0, "1/32T")}
ECHO_DIV_DOTTED = {0: (1, 1, "1/1D"), -1: (2, 1, "1/2D"), -2: (4, 1, "1/4D"), -3: (8, 1, "1/8D"), -4: (16, 1, "1/16D"),
                   -5: (32, 1, "1/32D")}
ECHO_SIXTEENTHS = {1: (16, 0, "1/16"), 2: (8, 0, "1/8"), 3: (8, 1, "1/8D"), 4: (4, 0, "1/4"), 6: (4, 1, "1/4D"),
                   8: (2, 0, "1/2"), 12: (2, 1, "1/2D"), 16: (1, 0, "1/1")}
FILTER_MODES = {0: "Low Pass", 1: "High Pass", 2: "Band Pass", 3: "Notch", 4: "Morph", 5: "DJ", 6: "Comb", 7: "Vowel"}
CHORUS_MODES = {0: "Chorus", 1: "Ensemble", 2: "Vibrato"}
# Saturator's Type: Analog Clip and Soft Sine are 0 and 1 in every Live; Live 12 has Bass Shaper at 2, which moved the
# rest up (checked against Live 12's own presets). An older set's other numbers are not carried
SAT_TYPES_12 = {0: "Analog Clip", 1: "Soft Sine", 2: "Bass Shaper", 3: "Medium Curve", 4: "Hard Curve",
                5: "Sinoid Fold", 6: "Digital Clip", 7: "Waveshaper"}
SAT_TYPES_OLD = {0: "Analog Clip", 1: "Soft Sine"}
SAT_CURVE = {"Soft Sine": 0, "Analog Clip": 1, "Digital Clip": 2}      # Hypnomix Saturator's Curve
SAT_CURVE_NAMES = {0: "Soft Sine", 1: "Analog Clip", 2: "Hard Clip"}


# ---------------------------------------------------------------- Live XML
def _v(el, path, default=None):
    e = el.find(path) if el is not None else None
    return e.get("Value") if e is not None and e.get("Value") is not None else default


def _num(el, path, default):
    try:
        x = float(_v(el, path, default))
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def _man(el, name, default):
    return _num(el, f"./{name}/Manual", default)


def _on(el, name="On", default=True):
    x = _v(el, f"./{name}/Manual")
    return default if x is None else str(x).lower() == "true"


def _flag(el, name, default=False):
    """A switch Live stores either as <Name><Manual Value=.../></Name> or <Name Value=.../>."""
    e = el.find(f"./{name}") if el is not None else None
    if e is None:
        return default
    m = e.find("./Manual")
    x = m.get("Value") if m is not None else e.get("Value")
    return default if x is None else str(x).lower() == "true"


def _lin_to_db(x, floor=-70.0):
    if x <= 0.0:
        return floor
    return 20.0 * math.log10(x)


# Live 12 normalized knob interpolation curves for rack-macro-mapped parameters (verified against Live 12 runtime and
# Core Library .adg presets): params absent from this map interpolate linearly in raw units.
_MACRO_SCALES = {
    ("AutoFilter2", "Filter_Frequency"): "log", ("AutoFilter2", "Lfo_Frequency"): "log",
    ("AutoFilter2", "Envelope_Attack"): "log", ("AutoFilter2", "Envelope_Release"): "log",
    ("ChannelEq", "Gain"): "log", ("ChannelEq", "LowShelfGain"): "log", ("ChannelEq", "MidGain"): "log",
    ("ChannelEq", "MidFrequency"): "log", ("ChannelEq", "HighShelfGain"): "log",
    ("Chorus2", "Rate"): "log",
    ("Compressor2", "Attack"): "log", ("Compressor2", "Release"): "pow3",
    ("Compressor2", "Ratio"): "inv", ("Compressor2", "ExpansionRatio"): "inv",
    ("Compressor2", "Threshold"): "pow5",
    ("Delay", "Filter_Frequency"): "log", ("Delay", "DelayLine_TimeL"): "log", ("Delay", "DelayLine_TimeR"): "log",
    ("Echo", "Filter_HighPassFrequency"): "log", ("Echo", "Filter_LowPassFrequency"): "log",
    ("Echo", "OutputGain"): "log", ("Echo", "Delay_TimeL"): "pow4", ("Echo", "Delay_TimeR"): "pow4",
    ("Gate", "Release"): "log", ("Gate", "Threshold"): "pow03",
    ("MultibandDynamics", "SplitLowMid"): "log", ("MultibandDynamics", "SplitMidHigh"): "log",
    ("MultibandDynamics", "AttackLow"): "log", ("MultibandDynamics", "AttackMid"): "log", ("MultibandDynamics", "AttackHigh"): "log",
    ("MultibandDynamics", "ReleaseLow"): "log", ("MultibandDynamics", "ReleaseMid"): "log", ("MultibandDynamics", "ReleaseHigh"): "log",
    ("Reverb", "BandFreq"): "log", ("Reverb", "DecayTime"): "log", ("Reverb", "PreDelay"): "log",
    ("Reverb", "RoomSize"): "log", ("Reverb", "ShelfHiFreq"): "log",
    ("StereoGain", "Gain"): "log", ("StereoGain", "StereoWidth"): "pow2",
    ("MixerDevice", "Volume"): "fader",
    ("ParameterA", "Freq"): "log",
    ("Echo", "Delay_SyncedDivisionL"): "enum", ("Echo", "Delay_SyncedDivisionR"): "enum",
    ("Echo", "Delay_SyncedSixteenthL"): "enum", ("Echo", "Delay_SyncModeL"): "enum",
    ("Echo", "Delay_SyncModeR"): "enum", ("Echo", "ChannelMode"): "enum",
    ("Delay", "DelayLine_SyncedSixteenthL"): "enum", ("Delay", "DelayLine_SyncedSixteenthR"): "enum",
    ("GlueCompressor", "Attack"): "enum", ("GlueCompressor", "Release"): "enum", ("GlueCompressor", "Ratio"): "enum",
    ("Compressor2", "Model"): "enum", ("Compressor2", "LookAhead"): "enum",
    ("AutoFilter2", "Filter_Type"): "enum", ("AutoFilter2", "Filter_Slope"): "enum",
    ("AutoFilter2", "Lfo_Waveform"): "enum", ("AutoFilter2", "Lfo_TimeMode"): "enum",
    ("AutoFilter", "FilterType"): "enum", ("Chorus2", "Mode"): "enum",
    ("Gate", "FlipMode"): "enum", ("Saturator", "Type"): "enum",
    ("Limiter", "Lookahead"): "enum", ("Limiter", "Mode"): "enum", ("Limiter", "Routing"): "enum",
}
_MACRO_POW = {"pow2": 0.5, "pow3": 1.0 / 3.0, "pow4": 0.25, "pow5": 0.2, "pow03": 0.3}


def _fader_to_norm(g):
    """Live mixer volume linear amplitude -> normalized fader position [0..1] (0.85 = 0 dB, 1.0 = +6 dB)."""
    db = _lin_to_db(g, -70.0)
    if db <= -70.0:
        return 0.0
    if db >= -18.0:
        return min(1.0, 0.85 + db / 40.0)
    disc = max(0.0, 48400.0 - 900.0 * (db + 70.0))
    return (220.0 - math.sqrt(disc)) / 450.0


def _norm_to_fader(u):
    u = min(1.0, max(0.0, u))
    db = (u - 0.85) * 40.0 if u >= 0.4 else (-70.0 + 220.0 * u - 225.0 * u * u)
    return 10.0 ** (db / 20.0)


def _interp_macro(lo, hi, t, scale):
    """Interpolate a rack macro in Live's normalized knob space."""
    if scale == "enum":
        return float(round(lo + (hi - lo) * t))
    if scale == "fader" and lo >= 0.0 and hi >= 0.0:
        u = _fader_to_norm(lo) + (_fader_to_norm(hi) - _fader_to_norm(lo)) * t
        return _norm_to_fader(u)
    if scale == "log" and lo > 0.0 and hi > 0.0:
        return lo * ((hi / lo) ** t)
    if scale == "inv" and lo > 0.0 and hi > 0.0:
        inv_lo = 0.0 if lo > 1e10 else 1.0 / lo
        inv_hi = 0.0 if hi > 1e10 else 1.0 / hi
        u = inv_lo + (inv_hi - inv_lo) * t
        return 1e6 if u <= 1e-9 else 1.0 / u
    if scale in _MACRO_POW and lo >= 0.0 and hi >= 0.0:
        p = _MACRO_POW[scale]
        u = (lo ** p) + ((hi ** p) - (lo ** p)) * t
        return max(0.0, u) ** (1.0 / p)
    return lo + (hi - lo) * t


def _rack_macros(rack, outer_macros=None):
    """Map macro index (0..15) -> (current_value, default_value) in 0..127 from an AudioEffectGroupDevice."""
    out = {}
    for i in range(16):
        val = _mman(rack, f"MacroControls.{i}", None, outer_macros)
        if val is not None:
            dflt = _num(rack, f"./MacroDefaults.{i}", val)
            out[i] = (val, dflt)
    return out


def _mman(el, name, default, macros=None, scale=None):
    """Read parameter `name`, resolving an Ableton Rack macro mapping (<KeyMidi><Channel Value='16'/>) in Live's
    normalized knob space when `macros` is given, otherwise falling back to `<Manual>`."""
    node = el.find(f"./{name}") if el is not None else None
    if node is None:
        return default
    if macros:
        km = node.find("./KeyMidi")
        if km is not None and _v(km, "./Channel") == "16":
            try:
                idx = int(_v(km, "./NoteOrController", -1))
            except (TypeError, ValueError):
                idx = -1
            if idx in macros:
                lo = _num(node, "./MidiControllerRange/Min", None)
                hi = _num(node, "./MidiControllerRange/Max", None)
                if lo is not None and hi is not None:
                    mval, _ = macros[idx]
                    t = min(1.0, max(0.0, mval / 127.0))
                    curve = scale if scale is not None else _MACRO_SCALES.get((el.tag, name), "linear")
                    return _interp_macro(lo, hi, t, curve)
    return _num(node, "./Manual", default)


def _utility_gain_plan(gain_db, active, notes, label="Gain"):
    """A neutral Hypnomix Utility carrying only a gain trim (for negative compressor makeup or rack gain)."""
    g = _clamp(gain_db, -70.0, 35.0, label, notes, "{:+.1f} dB")
    return Plan("Hypnomix Utility", {
        "Gain": round(g, 4), "Width": 100.0, "Mono": 0, "Bass Mono": 0, "Bass Mono Frequency": 120.0,
        "Phase Invert L": 0, "Phase Invert R": 0, "DC Filter": 0, "Mute": 0, "Balance": 0.0, "Enable": 1,
    }, active)


def _aid(el, name):
    """The automation target id of a device's parameter (to tell whether Live automates it)."""
    t = el.find(f"./{name}/AutomationTarget") if el is not None else None
    return t.get("Id") if t is not None else None


def q_to_octaves(q):
    """A bell's Q as a width in octaves (the same formula `engineer/chain_reaper.py` uses for ReaEQ and ACE EQ)."""
    return 2 / math.log(2) * math.asinh(1 / (2 * max(q, 0.05)))


class Plan:
    """One plug-in to write: its catalogue name, the values by control name, on/off, and what it says."""

    def __init__(self, name, values, active=True):
        self.name, self.values, self.active = name, dict(values), active

    @property
    def uses_new(self):
        if self.name not in ("ACE EQ", "ACE Compressor (stereo)"):
            return []
        return sorted(k for k in self.values if k in NEW_CONTROLS)


def _clamp(v, lo, hi, what, notes, fmt="{:g}"):
    if v < lo or v > hi:
        c = min(hi, max(lo, v))
        notes.append(f"{what} {fmt.format(v)} is outside the plug-in's range: set to {fmt.format(c)}")
        return c
    return v


# ---------------------------------------------------------------- the three devices
def eq8(d, macros=None):
    """EQ Eight -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    mode = int(_num(d, "./Mode", 0))
    if mode != 0:
        return None, None, ["it is in " + ("L/R" if mode == 1 else "M/S") + " mode (each side its own bands): ACE EQ "
                            "works on both channels alike"]
    notes = []
    scale = _mman(d, "Scale", 1.0, macros)
    gain = _mman(d, "GlobalGain", 0.0, macros)
    if _v(d, "./Live8ShelfScaleLegacyMode") == "true":
        notes.append("its Live 8 shelf scaling is not carried")
    bands, off = [], 0
    for i in range(8):
        b = d.find(f"./Bands.{i}/ParameterA")
        if b is None:
            continue
        if not _on(b, "IsOn", False):
            off += 1
            continue
        bands.append(dict(n=i + 1, mode=int(_mman(b, "Mode", 3, macros)), freq=_mman(b, "Freq", 1000.0, macros),
                          gain=_mman(b, "Gain", 0.0, macros) * scale, q=_mman(b, "Q", 0.71, macros)))
    if off:
        notes.append(f"{off} switched-off band(s) left out")
    hp = [b for b in bands if b["mode"] in (0, 1)]
    lp = [b for b in bands if b["mode"] in (6, 7)]
    ls = [b for b in bands if b["mode"] == 2]
    hs = [b for b in bands if b["mode"] == 5]
    bells = [b for b in bands if b["mode"] == 3]
    for b in [b for b in bands if b["mode"] == 4]:
        notes.append(f"band {b['n']}, a notch at {b['freq']:.0f} Hz, is not carried: ACE EQ has no notch")
    for kind, lst in (("low cut", hp), ("high cut", lp), ("low shelf", ls), ("high shelf", hs)):
        for b in lst[1:]:
            notes.append(f"band {b['n']}, a second {kind} at {b['freq']:.0f} Hz, is not carried: ACE EQ has one")
    if bells and _on(d, "AdaptiveQ", True) and any(abs(b["gain"]) > 0.1 for b in bells):
        notes.append("Adaptive Q is not carried: the bells keep the Q they are set to at any gain")
    v = {"Master Gain": _clamp(gain, -20.0, 20.0, "Gain", notes, "{:+.1f} dB"), "Enable": 1}
    summary = []
    for word, lst, slope in (("High Pass", hp, {0: 48, 1: 12}), ("Low Pass", lp, {6: 12, 7: 48})):
        if lst:
            b = lst[0]
            v[word] = 1
            v[f"{word} Frequency"] = _clamp(b["freq"], 10.0, 20000.0, f"band {b['n']}'s frequency", notes, "{:.0f} Hz")
            v[f"{word} Slope"] = slope[b["mode"]]
            summary.append(f"{'low' if word == 'High Pass' else 'high'} cut {b['freq']:.0f} Hz {slope[b['mode']]} dB/oct")
            if abs(b["q"] - BUTTERWORTH_Q) > 0.05:
                notes.append(f"band {b['n']}'s Q {b['q']:.2f} is not carried: ACE EQ's cut is Butterworth (Q 0.71, "
                             "no resonance peak)")
    for k, lst, word in (("L", ls, "low shelf"), ("H", hs, "high shelf")):
        if lst:
            b = lst[0]
            v[f"Filter {k}"] = 1
            v[f"Frequency {k}"] = _clamp(b["freq"], 20.0, 20000.0, f"band {b['n']}'s frequency", notes, "{:.0f} Hz")
            v[f"Gain {k}"] = _clamp(b["gain"], -20.0, 20.0, f"band {b['n']}'s gain", notes, "{:+.1f} dB")
            summary.append(f"{word} {b['freq']:.0f} Hz {b['gain']:+.1f} dB")
            if abs(b["q"] - BUTTERWORTH_Q) > 0.05:
                notes.append(f"band {b['n']}'s shelf Q {b['q']:.2f} is not carried: ACE EQ's shelves have one shape")
        else:
            v[f"Filter {k}"] = 0
    plans = []
    for k in range(0, max(1, len(bells)), 4):
        part = bells[k:k + 4]
        pv = dict(v) if k == 0 else {"Filter L": 0, "Filter H": 0, "Master Gain": 0.0, "Enable": 1}
        for n in range(1, 5):
            if n <= len(part):
                b = part[n - 1]
                pv[f"Filter {n}"] = 1
                pv[f"Frequency {n}"] = _clamp(b["freq"], 20.0, 20000.0, f"band {b['n']}'s frequency", notes, "{:.0f} Hz")
                pv[f"Gain {n}"] = _clamp(b["gain"], -20.0, 20.0, f"band {b['n']}'s gain", notes, "{:+.1f} dB")
                pv[f"Bandwidth {n}"] = round(_clamp(q_to_octaves(b["q"]), 0.1, 4.0, f"band {b['n']}'s width (Q {b['q']:.2f})",
                                                    notes, "{:.2f} octaves"), 4)
                summary.append(f"bell {b['freq']:.0f} Hz {b['gain']:+.1f} dB Q {b['q']:.2f}")
            else:
                pv[f"Filter {n}"] = 0
        plans.append(Plan("ACE EQ", pv, _on(d)))
    if len(plans) > 1:
        notes.append(f"{len(bells)} bells: the ones after the fourth are on a second ACE EQ right after it")
    if abs(gain) > 1e-6:
        summary.append(f"gain {gain:+.1f} dB")
    return plans, ", ".join(summary) or "no band switched on", notes


def glue(d, macros=None):
    """Glue Compressor -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    if _on(d.find("./SideChain"), "OnOff", False):
        return None, None, ["it is keyed from another track (an external sidechain): set it up by hand on an ACE "
                            "Compressor's sidechain input"]
    notes = []
    pick = lambda table, i: table[min(max(int(round(i)), 0), len(table) - 1)]
    thr, ratio = _mman(d, "Threshold", -10.0, macros), pick(GLUE_RATIO, _mman(d, "Ratio", 1, macros))
    att, rel = pick(GLUE_ATTACK, _mman(d, "Attack", 2, macros)), pick(GLUE_RELEASE, _mman(d, "Release", 2, macros))
    rng, makeup, mix = _mman(d, "Range", 70.0, macros), _mman(d, "Makeup", 0.0, macros), _mman(d, "DryWet", 1.0, macros)
    v = {"Threshold": _clamp(thr, -60.0, 0.0, "Threshold", notes, "{:.1f} dB"), "Ratio": ratio,
         "Attack": _clamp(att, 0.1, 100.0, "Attack", notes, "{:g} ms"), "Knee": round(GLUE_KNEE_DB / 6.0, 4),
         "Makeup": _clamp(makeup, 0.0, 30.0, "Makeup", notes, "{:+.1f} dB"), "Sidechain": 0, "Enable": 1}
    summary = [f"threshold {thr:.1f} dB", f"{ratio:g}:1", f"attack {att:g} ms"]
    if rel is None:
        v["Release"], v["Auto Release"] = 400.0, 1
        summary.append("release Auto")
    else:
        v["Release"] = rel
        summary.append(f"release {rel:g} ms")
    if rng < ACE_RANGE_OFF:
        v["Range"] = max(0.0, rng)
        summary.append(f"range {rng:g} dB")
    if mix < 0.9995:
        v["Mix"] = round(100 * min(1.0, max(0.0, mix)), 2)
        summary.append(f"dry/wet {100 * mix:.0f}%")
    if abs(makeup) > 1e-6:
        summary.append(f"makeup {makeup:+.1f} dB")
    if _on(d, "PeakClipIn", False):
        notes.append("its Soft clip is not carried (ACE Compressor has none)")
    eq = d.find("./SideChainEq")
    if eq is not None and _on(eq, "On", False):
        notes.append("its sidechain EQ is not carried: ACE Compressor's detector hears the whole signal")
    return [Plan("ACE Compressor (stereo)", v, _on(d))], ", ".join(summary), notes


def saturator(d, live_major, macros=None):
    """Saturator -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    typ = int(round(_mman(d, "Type", 0, macros)))
    table = SAT_TYPES_12 if (live_major or 0) >= 12 else SAT_TYPES_OLD
    name = table.get(typ)
    if name not in SAT_CURVE:
        return None, None, [f"its curve ({name or f'number {typ} in a set from before Live 12'}) is not one Hypnomix "
                            "Saturator has (Soft Sine, Analog Clip, Hard Clip)"]
    notes = []
    drive, out, mix = _mman(d, "PreDrive", 0.0, macros), _mman(d, "PostDrive", 0.0, macros), _mman(d, "DryWet", 1.0, macros)
    curve = SAT_CURVE[name]
    v = {"Drive": _clamp(drive, -12.0, 36.0, "Drive", notes, "{:+.1f} dB"), "Curve": curve,
         "Output": _clamp(out, -36.0, 12.0, "Output", notes, "{:+.1f} dB"),
         "Mix": round(100 * min(1.0, max(0.0, mix)), 2), "Enable": 1}
    if _on(d, "ColorOn", True) and (abs(_mman(d, "BaseDrive", 0.0, macros)) > 0.01 or abs(_mman(d, "ColorDepth", 0.0, macros)) > 0.01):
        notes.append(f"its Color filter (Base {_mman(d, 'BaseDrive', 0.0, macros):+.1f} dB, Depth {_mman(d, 'ColorDepth', 0.0, macros):+.1f} "
                     f"dB at {_mman(d, 'ColorFrequency', 1000.0, macros):.0f} Hz) is not carried")
    if _mman(d, "PostClip", 0.0, macros) > 0.5:
        notes.append("its output Soft Clip is not carried")
    notes.append(f"{name} is Hypnomix Saturator's own {SAT_CURVE_NAMES[curve]} curve: close to Live's, not the same "
                 "sound (not compared by ear)")
    summary = (f"{name}{' as Hard Clip' if name == 'Digital Clip' else ''}, drive {drive:+.1f} dB, output {out:+.1f} dB, "
               f"dry/wet {100 * mix:.0f}%")
    return [Plan("Hypnomix Saturator", v, _on(d))], summary, notes


def compressor(d, macros=None):
    """Live Compressor (Compressor2) -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    sc = d.find("./SideChain")
    if _on(sc, "OnOff", False):
        src = _v(sc, ".//RoutedInput//UpperDisplayString", "")
        who = f" from '{src}'" if src else ""
        return None, None, [f"it is keyed{who} (an external sidechain): set it up by hand on an ACE Compressor's "
                            "sidechain input"]
    notes = []
    model = int(round(_mman(d, "Model", 0, macros)))
    thr_lin = _mman(d, "Threshold", 0.1, macros)
    thr_db = _lin_to_db(thr_lin, -60.0)
    att = _mman(d, "Attack", 2.0, macros)
    rel = _mman(d, "Release", 50.0, macros)
    auto_rel = _on(d, "AutoReleaseControlOnOff", False)
    knee_db = _mman(d, "Knee", 6.0, macros)
    makeup = _mman(d, "Gain", 0.0, macros)
    mix = _mman(d, "DryWet", 1.0, macros)
    la_idx = int(round(_mman(d, "LookAhead", 0, macros)))
    la_ms = COMP_LOOKAHEAD_MS[min(max(la_idx, 0), len(COMP_LOOKAHEAD_MS) - 1)]

    dev_on = _on(d)
    if model == 2:                                       # Expand mode -> ACE Expander (stereo)
        ratio = _mman(d, "ExpansionRatio", 1.15, macros)
        neg_makeup = makeup < -1e-6
        v = {
            "Threshold": round(_clamp(thr_db, -60.0, 0.0, "Threshold", notes, "{:.1f} dB"), 4),
            "Ratio": round(_clamp(ratio, 1.0, 100.0, "Ratio", notes, "{:g}:1"), 4),
            "Attack": round(_clamp(att, 0.1, 100.0, "Attack", notes, "{:g} ms"), 4),
            "Release": round(_clamp(rel, 1.0, 2000.0, "Release", notes, "{:g} ms"), 4),
            "Knee": round(_clamp(knee_db, 0.0, 48.0, "Knee", notes, "{:g} dB") / 6.0, 4),
            "Makeup": 0.0 if neg_makeup else round(_clamp(makeup, 0.0, 30.0, "Makeup", notes, "{:+.1f} dB"), 4),
            "Sidechain": 0, "Enable": 1,
        }
        if auto_rel:
            notes.append("Auto Release is not carried on ACE Expander: keeps the fixed Release setting")
        if mix < 0.9995:
            notes.append(f"Dry/Wet ({100 * mix:.0f}%) is not carried (ACE Expander runs 100% wet)")
        if la_ms > 0:
            notes.append(f"Lookahead ({la_ms:g} ms) is not carried (ACE Expander has none)")
        if _on(d, "SideChainEq_On", False):
            notes.append("its sidechain EQ is not carried: ACE Expander's detector hears the whole signal")
        summary = f"expand, threshold {thr_db:.1f} dB, {ratio:g}:1, attack {att:g} ms, release {rel:g} ms"
        if abs(makeup) > 1e-6:
            summary += f", makeup {makeup:+.1f} dB"
        plans = [Plan("ACE Expander (stereo)", v, dev_on)]
        if neg_makeup:
            plans.append(_utility_gain_plan(makeup, dev_on, notes, "Makeup"))
        return plans, summary, notes

    ratio = _mman(d, "Ratio", 2.0, macros)
    eff_thr = thr_db
    if model == 1:                                       # RMS mode: offset by +3.01 dB sine crest factor for peak detector
        eff_thr = min(0.0, thr_db + RMS_TO_PEAK_DB)
        notes.append("RMS detection is approximated by ACE Compressor's peak detector "
                     "(threshold offset +3.0 dB to match RMS level)")
    neg_makeup = makeup < -1e-6
    v = {
        "Threshold": round(_clamp(eff_thr, -60.0, 0.0, "Threshold", notes, "{:.1f} dB"), 4),
        "Ratio": round(_clamp(ratio, 1.0, 20.0, "Ratio", notes, "{:g}:1"), 4),
        "Attack": round(_clamp(att, 0.1, 100.0, "Attack", notes, "{:g} ms"), 4),
        "Release": round(_clamp(rel, 1.0, 2000.0, "Release", notes, "{:g} ms"), 4),
        "Knee": round(_clamp(knee_db, 0.0, 48.0, "Knee", notes, "{:g} dB") / 6.0, 4),
        "Makeup": 0.0 if neg_makeup else round(_clamp(makeup, 0.0, 30.0, "Makeup", notes, "{:+.1f} dB"), 4),
        "Sidechain": 0, "Enable": 1,
    }
    summary = [f"threshold {thr_db:.1f} dB", f"{round(ratio, 2):g}:1", f"attack {round(att, 2):g} ms"]
    if auto_rel:
        v["Auto Release"] = 1
        summary.append("release Auto")
    else:
        summary.append(f"release {round(rel, 1):g} ms")
    if abs(knee_db) > 0.05:
        summary.append(f"knee {round(knee_db, 1):g} dB")
    if abs(makeup) > 1e-6:
        summary.append(f"makeup {makeup:+.1f} dB")
    if mix < 0.9995:
        v["Mix"] = round(100.0 * min(1.0, max(0.0, mix)), 2)
        summary.append(f"dry/wet {100 * mix:.0f}%")
    if _on(d, "GainCompensation", False):
        notes.append("automatic Makeup (Gain Compensation) is not carried: adjust Makeup by ear")
    if la_ms > 0:
        notes.append(f"Lookahead ({la_ms:g} ms) is not carried (ACE Compressor has none)")
    if _on(d, "SideChainEq_On", False):
        notes.append("its sidechain EQ is not carried: ACE Compressor's detector hears the whole signal")
    plans = [Plan("ACE Compressor (stereo)", v, dev_on)]
    if neg_makeup:
        plans.append(_utility_gain_plan(makeup, dev_on, notes, "Makeup"))
    return plans, ", ".join(summary), notes


def _delay_time_ms(raw):
    # Live 12 stores DelayLine_TimeL / Delay_TimeL in seconds (verified across Core Library presets & real sets).
    return raw * 1000.0


def delay(d, macros=None):
    """Live Delay -> ([Plan], summary, [notes])."""
    notes = []
    sync_l = _on(d, "DelayLine_SyncL", True)
    sync_r = _on(d, "DelayLine_SyncR", sync_l)
    linked = _on(d, "DelayLine_Link", True)
    v = {"Invert": 0, "Output Gain": 0.0, "Enable": 1}
    if sync_l:
        idx_l = int(round(_mman(d, "DelayLine_SyncedSixteenthL", 2, macros)))
        idx_l = min(max(idx_l, 0), len(DELAY_SYNC_STEPS) - 1)
        div, dot, div_lbl, exact = DELAY_SYNC_STEPS[idx_l]
        v["Sync BPM"], v["Divisor"], v["Dotted"] = 1, div, dot
        time_txt = f"synced {div_lbl}"
        if not exact:
            notes.append(f"{div_lbl} synced delay has no exact divisor in ACE Delay: approximated as 1/4")
        if not linked and (sync_r != sync_l or int(round(_mman(d, "DelayLine_SyncedSixteenthR", idx_l, macros))) != idx_l):
            notes.append("independent L/R delay times are approximated using the Left channel (ACE Delay runs dual-mono)")
    else:
        ms_l = _delay_time_ms(_mman(d, "DelayLine_TimeL", 0.16, macros))
        v["Sync BPM"] = 0
        v["Time"] = round(_clamp(ms_l, 1.0, 8000.0, "Delay time", notes, "{:.1f} ms"), 3)
        time_txt = f"{v['Time']:.0f} ms"
        if not linked:
            ms_r = _delay_time_ms(_mman(d, "DelayLine_TimeR", ms_l / 1000.0, macros))
            if sync_r or abs(ms_r - ms_l) > 2.0:
                notes.append("independent L/R delay times are approximated using the Left channel (ACE Delay runs dual-mono)")
    fb = _clamp(_mman(d, "Feedback", 0.2, macros) * 100.0, 0.0, 100.0, "Feedback", notes, "{:.0f}%")
    dw = _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v["Feedback"], v["Dry/Wet"] = round(fb, 2), round(dw, 2)
    if _on(d, "Filter_On", False):
        fc = _mman(d, "Filter_Frequency", 1000.0, macros)
        bw = max(0.0, _mman(d, "Filter_Bandwidth", 4.0, macros))
        hi_hz = fc * (2.0 ** (bw / 2.0))
        v["LPF"] = round(_clamp(hi_hz, 20.0, 20000.0, "Filter LPF", notes, "{:.0f} Hz"), 2)
        notes.append("the bandpass filter's high-pass side is not carried (ACE Delay has a low-pass filter only)")
    else:
        v["LPF"] = 20000.0
    if _on(d, "DelayLine_PingPong", False):
        notes.append("Ping Pong stereo bounce is not carried (ACE Delay runs dual-mono)")
    if abs(_mman(d, "DelayLine_OffsetL", 0.0, macros)) > 0.005:
        notes.append("delay time offset is not carried")
    if _on(d, "Freeze", False):
        notes.append("Freeze is not carried")
    if abs(_mman(d, "Modulation_AmountTime", 0.0, macros)) > 0.005 or abs(_mman(d, "Modulation_AmountFilter", 0.0, macros)) > 0.005:
        notes.append("delay LFO modulation is not carried")
    summary = f"{time_txt}, feedback {fb:.0f}%, dry/wet {dw:.0f}%"
    return [Plan("ACE Delay", v, _on(d))], summary, notes


def _echo_sync_division(mode, div_i, sixteenths, notes):
    """Map Live Echo's (SyncMode, SyncedDivision, SyncedSixteenth) -> (ACE Divisor, Dotted, label)."""
    if mode == 3:                                        # 16th steps (1..16)
        n = min(max(int(round(sixteenths)), 1), 16)
        if n in ECHO_SIXTEENTHS:
            return ECHO_SIXTEENTHS[n]
        best = min(ECHO_SIXTEENTHS, key=lambda k: abs(k - n))
        div, dot, lbl = ECHO_SIXTEENTHS[best]
        notes.append(f"{n}/16 synced delay has no exact divisor in ACE Delay: approximated as {lbl}")
        return div, dot, f"{n}/16 (~{lbl})"
    table = {0: ECHO_DIV_NOTES, 1: ECHO_DIV_TRIPLET, 2: ECHO_DIV_DOTTED}.get(mode, ECHO_DIV_NOTES)
    di = int(round(div_i))
    if di in table:
        return table[di]
    best = min(table, key=lambda k: abs(k - di))
    div, dot, lbl = table[best]
    notes.append(f"Echo synced division ({di}) is outside ACE Delay's sync table: set to {lbl}")
    return div, dot, lbl


def echo(d, macros=None):
    """Live Echo -> ([Plan], summary, [notes])."""
    notes = []
    sync_l = _on(d, "Delay_SyncL", True)
    sync_r = _on(d, "Delay_SyncR", sync_l)
    linked = _on(d, "Delay_TimeLink", True)
    v = {"Invert": 1 if _on(d, "FeedbackInvert", False) else 0, "Enable": 1}
    if sync_l:
        mode_l = int(round(_mman(d, "Delay_SyncModeL", 0, macros)))
        div_l = _mman(d, "Delay_SyncedDivisionL", -3, macros)
        s16_l = _mman(d, "Delay_SyncedSixteenthL", 3, macros)
        div, dot, div_lbl = _echo_sync_division(mode_l, div_l, s16_l, notes)
        v["Sync BPM"], v["Divisor"], v["Dotted"] = 1, div, dot
        time_txt = f"synced {div_lbl}"
        mode_r = int(round(_mman(d, "Delay_SyncModeR", mode_l, macros)))
        div_r = _mman(d, "Delay_SyncedDivisionR", div_l, macros)
        if not linked or sync_r != sync_l or mode_r != mode_l or int(round(div_r)) != int(round(div_l)):
            notes.append("independent L/R delay times are approximated using the Left channel (ACE Delay runs dual-mono)")
    else:
        ms_l = _delay_time_ms(_mman(d, "Delay_TimeL", 0.125, macros))
        v["Sync BPM"] = 0
        v["Time"] = round(_clamp(ms_l, 1.0, 8000.0, "Delay time", notes, "{:.1f} ms"), 3)
        time_txt = f"{v['Time']:.0f} ms"
        ms_r = _delay_time_ms(_mman(d, "Delay_TimeR", ms_l / 1000.0, macros))
        if not linked and (sync_r or abs(ms_r - ms_l) > 2.0):
            notes.append("independent L/R delay times are approximated using the Left channel (ACE Delay runs dual-mono)")
    fb = _clamp(_mman(d, "Feedback", 0.5, macros) * 100.0, 0.0, 100.0, "Feedback", notes, "{:.0f}%")
    dw = _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    out_db = _lin_to_db(_mman(d, "OutputGain", 1.0, macros), -60.0)
    out_db = _clamp(out_db, -60.0, 20.0, "Output Gain", notes, "{:+.1f} dB")
    v["Feedback"], v["Dry/Wet"], v["Output Gain"] = round(fb, 2), round(dw, 2), round(out_db, 2)
    if _on(d, "Filter_On", True):
        lpf = _mman(d, "Filter_LowPassFrequency", 20000.0, macros)
        v["LPF"] = round(_clamp(lpf, 20.0, 20000.0, "Filter LPF", notes, "{:.0f} Hz"), 2)
        hpf = _mman(d, "Filter_HighPassFrequency", 20.0, macros)
        if hpf > 35.0:
            notes.append(f"Echo's high-pass filter ({hpf:.0f} Hz) is not carried (ACE Delay has LPF only)")
    else:
        v["LPF"] = 20000.0
    ch_mode = int(round(_mman(d, "ChannelMode", 0, macros)))
    if ch_mode != 0:
        notes.append(f"Echo channel mode ({ {1: 'Ping Pong', 2: 'Mid/Side'}.get(ch_mode, ch_mode) }) is not carried "
                     "(ACE Delay runs dual-mono)")
    if abs(_mman(d, "InputGain", 0.0, macros)) > 0.1:
        notes.append("Echo's Input drive is not carried")
    if _mman(d, "Reverb_Level", 0.0, macros) > 0.01:
        notes.append("Echo's built-in reverb is not carried")
    if (_on(d, "Noise_On", False) and _mman(d, "Noise_Amount", 0.0, macros) > 0.01) or (
            _on(d, "Wobble_On", False) and _mman(d, "Wobble_Amount", 0.0, macros) > 0.01):
        notes.append("Echo's tape noise / wobble is not carried")
    if _on(d, "Ducking_On", False) or _on(d, "Gate_On", False):
        notes.append("Echo's built-in ducking / gate is not carried")
    if abs(_mman(d, "Modulation_AmountDelay", 0.0, macros)) > 0.01 or abs(_mman(d, "Modulation_AmountFilter", 0.0, macros)) > 0.01:
        notes.append("Echo's modulation is not carried")
    summary = f"{time_txt}, feedback {fb:.0f}%, dry/wet {dw:.0f}%"
    if abs(out_db) > 0.1:
        summary += f", out {out_db:+.1f} dB"
    return [Plan("ACE Delay", v, _on(d))], summary, notes


def reverb(d, macros=None):
    """Live Reverb -> ([Plan], summary, [notes])."""
    notes = []
    predelay = _clamp(_mman(d, "PreDelay", 2.5, macros), 0.0, 250.0, "Pre-delay", notes, "{:.1f} ms")
    decay_s = _clamp(_mman(d, "DecayTime", 1200.0, macros) / 1000.0, 0.2, 30.0, "Decay Time", notes, "{:.2f} s")
    room_raw = max(0.1, _mman(d, "RoomSize", 100.0, macros))
    size = min(2.0, max(0.25, (room_raw / 100.0) ** 0.4))
    fc = _mman(d, "BandFreq", 1240.0, macros)
    bw = max(0.0, _mman(d, "BandWidth", 4.5, macros))
    low_cut = 20.0
    if _on(d, "BandLowOn", False) and fc > 0:
        low_cut = _clamp(fc / (2.0 ** (bw / 2.0)), 20.0, 2000.0, "Low Cut", notes, "{:.0f} Hz")
    high_cut = 20000.0
    if _on(d, "BandHighOn", False) and fc > 0:
        high_cut = _clamp(fc * (2.0 ** (bw / 2.0)), 1000.0, 20000.0, "High Cut", notes, "{:.0f} Hz")
    if _on(d, "ShelfHighOn", True):
        hd_freq = _clamp(_mman(d, "ShelfHiFreq", 4500.0, macros), 500.0, 16000.0, "High Damping Freq", notes, "{:.0f} Hz")
        hd_ratio = _clamp(_mman(d, "ShelfHiGain", 0.7, macros), 0.1, 1.0, "High Damping Ratio", notes, "{:.2f}")
    else:
        hd_freq, hd_ratio = 4500.0, 1.0
    ld_ratio = _clamp(_mman(d, "ShelfLoGain", 1.0, macros), 0.2, 2.0, "Low Damping Ratio", notes, "{:.2f}") if _on(
        d, "ShelfLowOn", False) else 1.0
    diffusion = _clamp(_mman(d, "AllPassGain", 0.6, macros) * 100.0, 0.0, 100.0, "Diffusion", notes, "{:.0f}%")
    er_level = _clamp(_mman(d, "MixReflect", 1.0, macros) * 50.0, 0.0, 100.0, "Early Reflections", notes, "{:.0f}%")
    width = _clamp(_mman(d, "StereoSeparation", 100.0, macros), 0.0, 100.0, "Stereo Width", notes, "{:.0f}%")
    freeze = 1 if _on(d, "FreezeOn", False) else 0
    dw = _clamp(_mman(d, "MixDirect", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {
        "Pre-delay": round(predelay, 2), "Size": round(size, 3), "Decay Time": round(decay_s, 3),
        "Low Cut": round(low_cut, 1), "High Cut": round(high_cut, 1),
        "High Damping Freq": round(hd_freq, 1), "High Damping Ratio": round(hd_ratio, 3),
        "Low Damping Ratio": round(ld_ratio, 3), "Diffusion": round(diffusion, 1),
        "Early Reflections": round(er_level, 1), "Stereo Width": round(width, 1),
        "Freeze": freeze, "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    notes.append("HypnoMix Reverb's algorithmic tail differs from Live's Reverb: check by ear")
    summary = f"decay {decay_s:.2f} s, pre-delay {predelay:.0f} ms, dry/wet {dw:.0f}%"
    return [Plan("HypnoMix Reverb", v, _on(d))], summary, notes


def channel_eq(d, macros=None):
    """Live Channel EQ -> ([Plan], summary, [notes])."""
    notes = []
    hp = _on(d, "HighpassOn", False)
    low_db = _clamp(_lin_to_db(_mman(d, "LowShelfGain", 1.0, macros), -20.0), -20.0, 20.0, "Low shelf gain", notes, "{:+.1f} dB")
    mid_db = _clamp(_lin_to_db(_mman(d, "MidGain", 1.0, macros), -20.0), -20.0, 20.0, "Mid gain", notes, "{:+.1f} dB")
    mid_hz = _clamp(_mman(d, "MidFrequency", 1500.0, macros), 20.0, 20000.0, "Mid frequency", notes, "{:.0f} Hz")
    hi_db = _clamp(_lin_to_db(_mman(d, "HighShelfGain", 1.0, macros), -20.0), -20.0, 20.0, "High shelf gain", notes, "{:+.1f} dB")
    out_db = _clamp(_lin_to_db(_mman(d, "Gain", 1.0, macros), -20.0), -20.0, 20.0, "Output gain", notes, "{:+.1f} dB")
    v = {
        "Master Gain": round(out_db, 3), "Enable": 1,
        "Filter L": 1 if abs(low_db) > 0.05 else 0, "Frequency L": 100.0, "Gain L": round(low_db, 3),
        "Filter 1": 1 if abs(mid_db) > 0.05 else 0, "Frequency 1": round(mid_hz, 1), "Gain 1": round(mid_db, 3), "Bandwidth 1": 1.4,
        "Filter 2": 0, "Filter 3": 0, "Filter 4": 0,
        "Filter H": 1 if abs(hi_db) > 0.05 else 0, "Frequency H": 4000.0, "Gain H": round(hi_db, 3),
    }
    summary = []
    if hp:
        v["High Pass"], v["High Pass Frequency"], v["High Pass Slope"] = 1, 80.0, 12
        summary.append("high pass 80 Hz")
    if abs(low_db) > 0.05:
        summary.append(f"low {low_db:+.1f} dB")
    if abs(mid_db) > 0.05:
        summary.append(f"mid {mid_hz:.0f} Hz {mid_db:+.1f} dB")
    if abs(hi_db) > 0.05:
        summary.append(f"high {hi_db:+.1f} dB")
    if abs(out_db) > 0.05:
        summary.append(f"gain {out_db:+.1f} dB")
    notes.append("Channel EQ's adaptive curves are approximated on ACE EQ's fixed bands")
    return [Plan("ACE EQ", v, _on(d))], ", ".join(summary) or "neutral", notes


def gate(d, macros=None):
    """Live Gate -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    sc = d.find("./SideChain")
    if _on(sc, "OnOff", False):
        return None, None, ["it is keyed from another track (an external sidechain): set it up by hand on an ACE "
                            "Expander's sidechain input"]
    if int(round(_mman(d, "FlipMode", 0, macros))) != 0:
        return None, None, ["Flip mode (only quiet signal passed) is not supported by ACE Expander"]
    notes = []
    thr_db = _clamp(_lin_to_db(_mman(d, "Threshold", 0.01, macros), -60.0), -60.0, 0.0, "Threshold", notes, "{:.1f} dB")
    att = _clamp(_mman(d, "Attack", 1.0, macros), 0.1, 100.0, "Attack", notes, "{:g} ms")
    rel = _clamp(_mman(d, "Release", 150.0, macros), 1.0, 2000.0, "Release", notes, "{:g} ms")
    hold = _mman(d, "Hold", 0.0, macros)
    floor = _mman(d, "Gain", -75.0, macros)
    ret = _mman(d, "Return", 0.0, macros)
    v = {
        "Threshold": round(thr_db, 3), "Ratio": 20.0, "Attack": round(att, 3), "Release": round(rel, 3),
        "Knee": 0.0, "Makeup": 0.0, "Sidechain": 0, "Enable": 1,
    }
    extras = []
    if floor > -65.0:
        extras.append(f"Floor {floor:.1f} dB")
    if hold > 1.0:
        extras.append(f"Hold {hold:.0f} ms")
    if ret > 0.5:
        extras.append(f"Return {ret:.1f} dB")
    notes.append(f"approximated as a 20:1 ACE Expander" + (f" ({', '.join(extras)} not carried)" if extras else ""))
    summary = f"threshold {thr_db:.1f} dB, attack {att:g} ms, release {rel:g} ms"
    return [Plan("ACE Expander (stereo)", v, _on(d))], summary, notes


def multiband(d, macros=None):
    """Live Multiband Dynamics -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    sc = d.find("./SideChain")
    if _on(sc, "OnOff", False):
        return None, None, ["it is keyed from another track (an external sidechain): rebuild by hand"]
    notes = []
    lo_on = _flag(d, "SplitLowMidOn", True)
    hi_on = _flag(d, "SplitMidHighOn", True)
    x_lo = _clamp(_mman(d, "SplitLowMid", 120.0, macros), 20.0, 4000.0, "Low/Mid crossover", notes, "{:.0f} Hz") if lo_on else 20.0
    x_hi = _clamp(_mman(d, "SplitMidHigh", 2500.0, macros), 100.0, 18000.0, "Mid/High crossover", notes, "{:.0f} Hz") if hi_on else 18000.0
    if not lo_on or not hi_on:
        notes.append("disabled crossover band split is approximated at the crossover limit")
    amt = _clamp(_mman(d, "GlobalAmount", 1.0, macros) * 100.0, 0.0, 100.0, "Amount", notes, "{:.0f}%")
    tscale = _clamp(_mman(d, "GlobalTime", 1.0, macros) * 100.0, 10.0, 1000.0, "Time Scale", notes, "{:.0f}%")
    out_db = _clamp(_mman(d, "OutputGain", 0.0, macros), -36.0, 36.0, "Output", notes, "{:+.1f} dB")
    rms_mode = 0 if _on(d, "EnvelopeIsPeak", False) else 1
    v = {
        "Low/Mid Crossover": round(x_lo, 1), "Mid/High Crossover": round(x_hi, 1),
        "Amount": round(amt, 1), "Time Scale": round(tscale, 1),
        "Output": round(out_db, 2), "RMS Detection": rms_mode, "Enable": 1,
    }
    in_gain_used = False
    for b in ("Low", "Mid", "High"):
        abv_thr = _clamp(_mman(d, f"AboveThreshold{b}", -12.0, macros), -60.0, 0.0, f"{b} above threshold", notes, "{:.1f} dB")
        abv_raw = _mman(d, f"AboveRatio{b}", 0.0, macros)
        if abv_raw > 0.01:
            abv_rat = 1.0
            notes.append(f"{b} band upward expansion above threshold is not carried")
        else:
            abv_rat = _clamp(1.0 / max(1.0 + abv_raw, 0.01), 1.0, 100.0, f"{b} above ratio", notes, "{:.1f}:1")
        bel_thr = _clamp(_mman(d, f"BelowThreshold{b}", -40.0, macros), -80.0, 0.0, f"{b} below threshold", notes, "{:.1f} dB")
        bel_raw = _mman(d, f"BelowRatio{b}", 0.0, macros)
        bel_rat = _clamp(1.0 - bel_raw, 0.1, 10.0, f"{b} below ratio", notes, "{:.2f}")
        att = _clamp(_mman(d, f"Attack{b}", 10.0, macros), 0.1, 200.0, f"{b} attack", notes, "{:g} ms")
        rel = _clamp(_mman(d, f"Release{b}", 100.0, macros), 10.0, 2000.0, f"{b} release", notes, "{:g} ms")
        gn = _clamp(_mman(d, f"Gain{b}", 0.0, macros), -36.0, 36.0, f"{b} gain", notes, "{:+.1f} dB")
        if abs(_mman(d, f"InputGain{b}", 0.0, macros)) > 0.1:
            in_gain_used = True
        v[f"{b} Above Threshold"] = round(abv_thr, 2)
        v[f"{b} Above Ratio"] = round(abv_rat, 3)
        v[f"{b} Below Threshold"] = round(bel_thr, 2)
        v[f"{b} Below Ratio"] = round(bel_rat, 3)
        v[f"{b} Attack"] = round(att, 2)
        v[f"{b} Release"] = round(rel, 2)
        v[f"{b} Gain"] = round(gn, 2)
        v[f"{b} Solo"] = 1 if _flag(d, f"Solo{b}", False) else 0
        v[f"{b} Bypass"] = 0 if _on(d, f"Active{b}", True) else 1
    if in_gain_used:
        notes.append("per-band Input Gain is not carried (HypnoMix Multiband has output band gain only)")
    summary = f"crossovers {x_lo:.0f}/{x_hi:.0f} Hz, amount {amt:.0f}%, {'RMS' if rms_mode else 'Peak'}"
    return [Plan("HypnoMix Multiband", v, _on(d))], summary, notes


def auto_filter2(d, macros=None):
    """Live 12 Auto Filter (AutoFilter2) -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    ftype = int(round(_mman(d, "Filter_Type", 0, macros)))
    if ftype not in (0, 1, 2, 3):
        return None, None, [f"its filter type ({FILTER_MODES.get(ftype, ftype)}) is not one HypnoMix Filter has "
                            "(Low Pass, High Pass, Band Pass, Notch)"]
    notes = []
    slope = 1 if int(round(_mman(d, "Filter_Slope", 0, macros))) >= 1 else 0
    freq = _clamp(_mman(d, "Filter_Frequency", 1000.0, macros), 20.0, 20000.0, "Frequency", notes, "{:.0f} Hz")
    res_norm = min(1.0, max(0.0, _mman(d, "Filter_Resonance", 0.0, macros)))
    q = round(BUTTERWORTH_Q * ((10.0 / BUTTERWORTH_Q) ** res_norm), 4)
    drive = _clamp(_mman(d, "Filter_Drive", 0.0, macros) * 24.0, 0.0, 24.0, "Drive", notes, "{:.1f} dB")
    lfo_amt = _clamp(_mman(d, "Lfo_Amount", 0.0, macros) * 4.0, 0.0, 4.0, "LFO Amount", notes, "{:.2f} oct")
    lfo_rate = _clamp(_mman(d, "Lfo_Frequency", 1.0, macros), 0.05, 30.0, "LFO Rate", notes, "{:.2f} Hz")
    lfo_shape = min(3, max(0, int(round(_mman(d, "Lfo_Waveform", 0, macros)))))
    lfo_phase = _clamp(_mman(d, "Lfo_PhaseOffset", 0.0, macros), 0.0, 180.0, "LFO Phase", notes, "{:.0f} deg")
    env_amt = _clamp(_mman(d, "Envelope_Amount", 0.0, macros) * 4.0, -4.0, 4.0, "Envelope Amount", notes, "{:+.2f} oct")
    env_att = _clamp(_mman(d, "Envelope_Attack", 0.01, macros) * 1000.0, 0.5, 500.0, "Envelope Attack", notes, "{:.1f} ms")
    env_rel = _clamp(_mman(d, "Envelope_Release", 0.1, macros) * 1000.0, 5.0, 2000.0, "Envelope Release", notes, "{:.1f} ms")
    mix = _clamp(_mman(d, "DryWet", 1.0, macros) * 100.0, 0.0, 100.0, "Mix", notes, "{:.0f}%")
    v = {
        "Mode": ftype, "Slope": slope, "Frequency": round(freq, 2), "Resonance": q, "Drive": round(drive, 2),
        "LFO Amount": round(lfo_amt, 3), "LFO Rate": round(lfo_rate, 3), "LFO Sync": 0, "LFO Division": 4,
        "LFO Shape": lfo_shape, "LFO Stereo Phase": round(lfo_phase, 1),
        "Envelope Amount": round(env_amt, 3), "Envelope Attack": round(env_att, 2),
        "Envelope Release": round(env_rel, 2), "Mix": round(mix, 2), "Enable": 1,
    }
    if int(round(_mman(d, "Lfo_TimeMode", 0, macros))) != 0 and lfo_amt > 0.01:
        notes.append("synced LFO rate is approximated in Hz")
    summary = f"{FILTER_MODES[ftype]} {24 if slope else 12} dB/oct, {freq:.0f} Hz"
    if mix < 99.5:
        summary += f", mix {mix:.0f}%"
    return [Plan("HypnoMix Filter", v, _on(d))], summary, notes


def auto_filter(d, macros=None):
    """Legacy Live Auto Filter (AutoFilter) -> ([Plan], summary, [notes]) or (None, None, [why not carried])."""
    ftype = int(round(_mman(d, "FilterType", 0, macros)))
    if ftype not in (0, 1, 2, 3):
        return None, None, [f"its filter type ({FILTER_MODES.get(ftype, ftype)}) is not one HypnoMix Filter has "
                            "(Low Pass, High Pass, Band Pass, Notch)"]
    notes = []
    slope = 1 if _on(d, "Slope", True) else 0
    cutoff_st = _mman(d, "Cutoff", 83.0, macros)           # MIDI pitch semitones (0..135)
    freq = _clamp(8.1757989 * (2.0 ** (cutoff_st / 12.0)), 20.0, 20000.0, "Frequency", notes, "{:.0f} Hz")
    res_norm = min(1.0, max(0.0, _mman(d, "Resonance", 0.0, macros)))
    q = round(BUTTERWORTH_Q * ((10.0 / BUTTERWORTH_Q) ** res_norm), 4)
    drive = _clamp(_mman(d, "Drive", 0.0, macros), 0.0, 24.0, "Drive", notes, "{:.1f} dB")
    lfo_amt = _clamp(_mman(d, "LfoAmount", 0.0, macros) / 7.5, 0.0, 4.0, "LFO Amount", notes, "{:.2f} oct")
    env_att = _clamp(_mman(d, "Attack", 10.0, macros), 0.5, 500.0, "Envelope Attack", notes, "{:.1f} ms")
    env_rel = _clamp(_mman(d, "Release", 100.0, macros), 5.0, 2000.0, "Envelope Release", notes, "{:.1f} ms")
    v = {
        "Mode": ftype, "Slope": slope, "Frequency": round(freq, 2), "Resonance": q, "Drive": round(drive, 2),
        "LFO Amount": round(lfo_amt, 3), "LFO Rate": 1.0, "LFO Sync": 0, "LFO Division": 4,
        "LFO Shape": 0, "LFO Stereo Phase": 0.0,
        "Envelope Amount": 0.0, "Envelope Attack": round(env_att, 2), "Envelope Release": round(env_rel, 2),
        "Mix": 100.0, "Enable": 1,
    }
    summary = f"{FILTER_MODES[ftype]} {24 if slope else 12} dB/oct, {freq:.0f} Hz"
    return [Plan("HypnoMix Filter", v, _on(d))], summary, notes


def chorus2(d, macros=None):
    """Live 11/12 Chorus-Ensemble (Chorus2) -> ([Plan], summary, [notes])."""
    notes = []
    mode = min(2, max(0, int(round(_mman(d, "Mode", 0, macros)))))
    rate = _clamp(_mman(d, "Rate", 0.8, macros), 0.0, 20.0, "Rate", notes, "{:.2f} Hz")
    amt = _clamp(_mman(d, "Amount", 0.5, macros) * 100.0, 0.0, 100.0, "Amount", notes, "{:.0f}%")
    fb = _mman(d, "Feedback", 0.0, macros) * 100.0
    if _on(d, "InvertFeedback", False):
        fb = -fb
    fb = _clamp(fb, -95.0, 95.0, "Feedback", notes, "{:+.0f}%")
    width = _clamp(_mman(d, "Width", 1.0, macros) * 100.0, 0.0, 200.0, "Width", notes, "{:.0f}%")
    warmth = _clamp(_mman(d, "Warmth", 0.0, macros) * 100.0, 0.0, 100.0, "Warmth", notes, "{:.0f}%")
    dw = _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {
        "Mode": mode, "Delay": 7.0, "Rate": round(rate, 3), "Sync BPM": 0, "Sync Division": 4,
        "Amount": round(amt, 1), "Feedback": round(fb, 1), "Width": round(width, 1),
        "Warmth": round(warmth, 1), "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    if _on(d, "HighpassEnabled", False):
        notes.append("Chorus-Ensemble's high-pass filter is not carried")
    out_g = _mman(d, "OutputGain", 1.0, macros)
    if abs(out_g - 1.0) > 0.02:
        notes.append(f"Chorus-Ensemble's Output Gain ({_lin_to_db(out_g):+.1f} dB) is not carried")
    summary = f"{CHORUS_MODES[mode]}, rate {rate:.2f} Hz, amount {amt:.0f}%, dry/wet {dw:.0f}%"
    return [Plan("HypnoMix Chorus", v, _on(d))], summary, notes


def chorus(d, macros=None):
    """Legacy Live Chorus -> ([Plan], summary, [notes])."""
    notes = []
    delay_ms = _clamp(_mman(d, "DelayTime1", 7.0, macros), 1.0, 30.0, "Delay", notes, "{:.1f} ms")
    rate = _clamp(_mman(d, "ModFreq", 0.8, macros), 0.0, 20.0, "Rate", notes, "{:.2f} Hz")
    amt = _clamp(_mman(d, "ModAmount", 5.0, macros) / 20.0 * 100.0, 0.0, 100.0, "Amount", notes, "{:.0f}%")
    sign = -1.0 if _mman(d, "FeedbackSign", 1.0, macros) < 0 else 1.0
    fb = _clamp(_mman(d, "Feedback", 0.0, macros) * 100.0 * sign, -95.0, 95.0, "Feedback", notes, "{:+.0f}%")
    dw = _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {
        "Mode": 0, "Delay": round(delay_ms, 2), "Rate": round(rate, 3), "Sync BPM": 0, "Sync Division": 4,
        "Amount": round(amt, 1), "Feedback": round(fb, 1), "Width": 100.0, "Warmth": 0.0,
        "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    summary = f"Chorus, delay {delay_ms:.1f} ms, rate {rate:.2f} Hz, dry/wet {dw:.0f}%"
    return [Plan("HypnoMix Chorus", v, _on(d))], summary, notes


def _branch_selector_weight(branch, sel):
    """Equal-power chain-selector crossfade weight in [0, 1] for one AudioEffectBranch."""
    bsr = branch.find("./BranchSelectorRange")
    if bsr is None:
        return 1.0
    lo = _num(bsr, "./Min", 0.0)
    hi = _num(bsr, "./Max", 127.0)
    cf_lo = _num(bsr, "./CrossfadeMin", lo)
    cf_hi = _num(bsr, "./CrossfadeMax", hi)
    if sel < lo or sel > hi:
        return 0.0
    if cf_lo > lo and sel < cf_lo:
        return math.sqrt(max(0.0, (sel - lo) / (cf_lo - lo)))
    if cf_hi < hi and sel > cf_hi:
        return math.sqrt(max(0.0, (hi - sel) / (hi - cf_hi)))
    return 1.0


def _branch_gain(branch, sel, macros=None):
    """Effective linear gain of one rack branch from its speaker, volume and ChainSelector crossfade."""
    mx = branch.find("./MixerDevice")
    if mx is not None and not _on(mx, "Speaker", True):
        return 0.0
    vol = _mman(mx, "Volume", 1.0, macros) if mx is not None else 1.0
    return max(0.0, vol) * _branch_selector_weight(branch, sel)


def effect_rack(d, live_major=None, depth=0, outer_macros=None):
    """Live Audio Effect Rack (AudioEffectGroupDevice) -> ([Plan], summary, [notes]) or (None, None, [why]).
    Handles single-chain serial racks and 2-branch dry/wet parallel racks (like Dub Echo) around Echo/Delay/Reverb."""
    if depth >= 3:
        return None, None, ["nested Audio Effect Rack is too deep to unpack safely"]
    from hypnomix.project.als2ardour import device_label
    macros = _rack_macros(d, outer_macros)
    sel = _mman(d, "ChainSelector", 0.0, macros)
    rack_on = _on(d)
    branches = d.findall("./Branches/AudioEffectBranch")
    active_branches = []
    for br in branches:
        g = _branch_gain(br, sel, macros)
        if g > 1e-4:
            devs = list(br.find("./DeviceChain/AudioToAudioDeviceChain/Devices") or [])
            active_branches.append((g, devs))
    if not active_branches:
        return None, None, ["no active chain in this Audio Effect Rack"]

    # Case 1: single active branch -> unpack carried devices in chain order (passing rack macros)
    if len(active_branches) == 1:
        g, devs = active_branches[0]
        plans, summaries, notes, skipped = [], [], [], []
        for sub in devs:
            if sub.tag == "AudioEffectGroupDevice":
                ps, s, ns = effect_rack(sub, live_major, depth + 1, macros)
            elif sub.tag in CARRIERS:
                _, fn = CARRIERS[sub.tag]
                ps, s, ns = fn(sub, live_major, macros)
            else:
                skipped.append(device_label(sub))
                continue
            if ps is None:
                skipped.append(device_label(sub))
                continue
            for p in ps:
                if not rack_on:
                    p.active = False
            plans += ps
            summaries.append(f"{device_label(sub)} -> {' + '.join(p.name for p in ps)}")
            notes += ns
        if not plans:
            return None, None, ["none of the devices inside this Audio Effect Rack could be carried"]
        if skipped:
            notes.append("uncarried devices inside rack: " + ", ".join(skipped))
        if abs(g - 1.0) > 0.005:
            g_db = _lin_to_db(g, -70.0)
            plans.append(_utility_gain_plan(g_db, rack_on, notes, "Rack chain gain"))
            summaries.append(f"chain gain {g_db:+.1f} dB")
        return plans, "; ".join(summaries), notes

    # Case 2: 2-branch dry/wet parallel rack (one empty dry pass-through, one wet chain with Echo/Delay/Reverb)
    if len(active_branches) == 2:
        empty = [(g, ds) for g, ds in active_branches if not ds]
        wet = [(g, ds) for g, ds in active_branches if ds]
        if len(empty) == 1 and len(wet) == 1:
            g_dry = empty[0][0]
            g_wet, wet_devs = wet[0]
            # Pick the primary active time-based effect in the wet branch (Echo, Delay, or Reverb)
            primary = next((x for x in wet_devs if x.tag in ("Echo", "Delay", "Reverb") and _on(x)), None)
            if primary is None:
                return None, None, ["2-branch parallel Audio Effect Rack has no active Echo, Delay or Reverb to blend"]
            if primary.tag == "Echo":
                ps, _, ns = echo(primary, macros)
                dev_out = _mman(primary, "OutputGain", 1.0, macros)
                dev_dw = min(1.0, max(0.0, _mman(primary, "DryWet", 0.5, macros)))
            elif primary.tag == "Delay":
                ps, _, ns = delay(primary, macros)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, _mman(primary, "DryWet", 0.5, macros)))
            else:
                ps, _, ns = reverb(primary, macros)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, _mman(primary, "MixDirect", 0.5, macros)))
            pl = ps[0]
            pl.active = rack_on
            # Exact parallel-to-serial dry/wet + gain equivalence for a*dry + b*wet
            a = g_dry + g_wet * (1.0 - dev_dw) * dev_out
            b = g_wet * dev_dw * dev_out
            tot = max(a + b, 1e-6)
            eff_dw = round(100.0 * b / tot, 2)
            pl.values["Dry/Wet"] = eff_dw
            notes = list(ns)
            out_plans = [pl]
            if pl.name == "ACE Delay":
                out_db = _clamp(_lin_to_db(tot, -60.0), -60.0, 20.0, "Output Gain", notes, "{:+.1f} dB")
                pl.values["Output Gain"] = round(out_db, 2)
                summary = f"dry/wet rack via {device_label(primary)}, dry/wet {eff_dw:.0f}%, out {out_db:+.1f} dB"
            else:
                out_db = _lin_to_db(tot, -70.0)
                if abs(out_db) > 0.05:
                    out_plans.append(_utility_gain_plan(out_db, rack_on, notes, "Rack output gain"))
                    summary = f"dry/wet rack via {device_label(primary)}, dry/wet {eff_dw:.0f}%, out {out_db:+.1f} dB"
                else:
                    summary = f"dry/wet rack via {device_label(primary)}, dry/wet {eff_dw:.0f}%"
            others = [device_label(x) for x in wet_devs if x is not primary and _on(x)]
            if others:
                notes.append("parallel rack approximated serially; other wet-chain devices ("
                             + ", ".join(others) + ") were not carried")
            else:
                notes.append("parallel dry/wet rack approximated serially")
            return out_plans, summary, notes

    return None, None, [f"it is a parallel Audio Effect Rack ({len(active_branches)} active chains): rebuild by hand"]


CARRIERS = {
    "Eq8": ("EQ Eight", lambda d, live, macros=None: eq8(d, macros)),
    "Compressor2": ("Compressor", lambda d, live, macros=None: compressor(d, macros)),
    "GlueCompressor": ("Glue Compressor", lambda d, live, macros=None: glue(d, macros)),
    "Saturator": ("Saturator", lambda d, live, macros=None: saturator(d, live, macros)),
    "Delay": ("Delay", lambda d, live, macros=None: delay(d, macros)),
    "Echo": ("Echo", lambda d, live, macros=None: echo(d, macros)),
    "Reverb": ("Reverb", lambda d, live, macros=None: reverb(d, macros)),
    "ChannelEq": ("Channel EQ", lambda d, live, macros=None: channel_eq(d, macros)),
    "Gate": ("Gate", lambda d, live, macros=None: gate(d, macros)),
    "MultibandDynamics": ("Multiband Dynamics", lambda d, live, macros=None: multiband(d, macros)),
    "AutoFilter": ("Auto Filter (legacy)", lambda d, live, macros=None: auto_filter(d, macros)),
    "AutoFilter2": ("Auto Filter", lambda d, live, macros=None: auto_filter2(d, macros)),
    "Chorus": ("Chorus (legacy)", lambda d, live, macros=None: chorus(d, macros)),
    "Chorus2": ("Chorus-Ensemble", lambda d, live, macros=None: chorus2(d, macros)),
    "AudioEffectGroupDevice": ("Audio Effect Rack", lambda d, live, macros=None: effect_rack(d, live, 0, macros)),
}
AUTOMATABLE = {
    "Eq8": ("GlobalGain", "Scale"),
    "Compressor2": ("Threshold", "Ratio", "Attack", "Release", "Knee", "Gain", "DryWet", "AutoReleaseControlOnOff"),
    "GlueCompressor": ("Threshold", "Ratio", "Attack", "Release", "Range", "Makeup", "DryWet"),
    "Saturator": ("PreDrive", "PostDrive", "DryWet", "Type"),
    "Delay": ("DelayLine_TimeL", "DelayLine_SyncedSixteenthL", "Feedback", "DryWet", "Filter_Frequency"),
    "Echo": ("Delay_TimeL", "Delay_SyncedDivisionL", "Feedback", "DryWet", "OutputGain", "Filter_LowPassFrequency"),
    "Reverb": ("PreDelay", "DecayTime", "RoomSize", "BandFreq", "MixDirect", "FreezeOn"),
    "ChannelEq": ("HighpassOn", "LowShelfGain", "MidGain", "MidFrequency", "HighShelfGain", "Gain"),
    "Gate": ("Threshold", "Attack", "Release"),
    "MultibandDynamics": ("SplitLowMid", "SplitMidHigh", "GlobalAmount", "GlobalTime", "OutputGain"),
    "AutoFilter": ("Cutoff", "Resonance", "Drive", "LfoAmount"),
    "AutoFilter2": ("Filter_Frequency", "Filter_Resonance", "Filter_Drive", "Lfo_Amount", "Envelope_Amount", "DryWet"),
    "Chorus": ("DelayTime1", "ModFreq", "ModAmount", "Feedback", "DryWet"),
    "Chorus2": ("Rate", "Amount", "Feedback", "Width", "Warmth", "DryWet"),
    "AudioEffectGroupDevice": ("ChainSelector", "MacroControls.0", "MacroControls.1", "MacroControls.2",
                               "MacroControls.3", "MacroControls.4", "MacroControls.5", "MacroControls.6",
                               "MacroControls.7"),
}


def _register_extra():
    from hypnomix.project.als_devices_util import LIMITER_PORTS, UTILITY_PORTS, limiter, utility
    PLUGINS["Hypnomix Utility"] = ("urn:hypnomix:utility", UTILITY_PORTS, 2)
    PLUGINS["Hypnomix Limiter"] = ("urn:hypnomix:limiter", LIMITER_PORTS, 2)
    CARRIERS["StereoGain"] = ("Utility", lambda d, live, macros=None: utility(d, live))
    CARRIERS["Limiter"] = ("Limiter", lambda d, live, macros=None: limiter(d, live))
    AUTOMATABLE["StereoGain"] = ("Gain", "StereoWidth", "MidSideBalance", "Mono", "BassMono",
                                 "BassMonoFrequency", "PhaseInvertL", "PhaseInvertR", "DcFilter", "Mute", "Balance",
                                 "ChannelMode")
    AUTOMATABLE["Limiter"] = ("Gain", "Ceiling", "Release", "AutoRelease", "Lookahead", "Mode", "Routing",
                              "LinkAmount")


_register_extra()


def chain(track_el, live_major=None, automated=()):
    """A Live track's device chain -> (plans in chain order, report entries). Each entry is a dict: label (the
    device's name in the set), carried (bool), to (the plug-in(s)), summary, notes."""
    from hypnomix.project.als2ardour import device_label
    devs = track_el.find("./DeviceChain/DeviceChain/Devices") if track_el is not None else None
    plans, entries = [], []
    automated = set(automated or ())
    for d in (list(devs) if devs is not None else []):
        label = device_label(d)
        if d.tag in ("PluginDevice", "AuPluginDevice"):          # third-party VST3 / AU: `als_plugins.py`
            from hypnomix.project import als_plugins as AP
            p, summary, notes = AP.plan(d, automated)
            if p is None:
                entries.append(dict(label=label, carried=False, to="", summary="", notes=notes, why=True, kind="plugin"))
            else:
                plans.append(p)
                entries.append(dict(label=label, carried=True, to=p.name, summary=summary, notes=notes, kind="plugin"))
            continue
        if d.tag not in CARRIERS:
            entries.append(dict(label=label, carried=False, to="", summary="", notes=[]))
            continue
        _, fn = CARRIERS[d.tag]
        ps, summary, notes = fn(d, live_major)
        if ps is None:
            entries.append(dict(label=label, carried=False, to="", summary="", notes=notes, why=True))
            continue
        auto = [p for p in AUTOMATABLE[d.tag] if _aid(d, p) in automated]
        if d.tag == "Eq8":
            for i in range(8):
                for p in ("Freq", "Gain", "Q", "IsOn"):
                    if _aid(d.find(f"./Bands.{i}/ParameterA"), p) in automated:
                        auto.append(f"band {i + 1} {p}")
        if _aid(d, "On") in automated:
            auto.append("On")
        if auto:
            notes = notes + [f"its automation ({', '.join(auto)}) is not carried: the plug-in keeps the device's "
                             "own setting"]
        if not _on(d):
            notes = ["switched off in Live: carried switched off"] + notes
        plans += ps
        new = sorted({k for p in ps for k in p.uses_new})
        if new:
            notes = notes + ["needs a HypnoMix Studio whose plug-in has " + ", ".join(new) + " (an older one ignores them)"]
        entries.append(dict(label=label, carried=True, to=" + ".join(p.name for p in ps), summary=summary, notes=notes))
    return plans, entries


# ---------------------------------------------------------------- the session XML
def write(rt, plan, ids, channels=2):
    """The plug-in as a session Processor under route element `rt` (appended). The engine configures its inputs and
    outputs when it loads the session (no saved port maps), as it does for a plug-in added from the menu."""
    if hasattr(plan, "fmt"):                                     # a third-party plug-in
        from hypnomix.project import als_plugins as AP
        return AP.write(rt, plan, ids)
    uri, ports, width = PLUGINS[plan.name]
    p = ET.SubElement(rt, "Processor", {"id": str(ids()), "name": plan.name, "active": "1" if plan.active else "0",
                                        "user-latency": "0", "use-user-latency": "0", "type": "lv2", "unique-id": uri,
                                        "count": str(max(1, channels // width)), "custom": "0"})
    lv2 = ET.SubElement(p, "lv2", {"last-preset-uri": "", "last-preset-label": "",
                                   "parameter-changed-since-last-preset": "1"})
    rows = []
    for idx, sym, name, dflt, lo, hi, toggle in ports:
        if name in NEW_CONTROLS and name not in plan.values:
            continue                                     # not needed: an older plug-in without it loads cleanly
        val = plan.values.get(name, dflt)
        val = min(hi, max(lo, float(val)))
        txt = str(int(round(val))) if toggle or float(val).is_integer() else f"{val:.6g}"
        ET.SubElement(lv2, "Port", {"symbol": sym, "value": txt})
        rows.append((idx, sym, name, txt, toggle))
    for idx, sym, name, txt, toggle in rows:
        ET.SubElement(p, "Controllable", {"name": name, "id": str(ids()), "flags": "Toggle" if toggle else "",
                                          "value": txt, "parameter": str(idx), "symbol": sym})
    return p
