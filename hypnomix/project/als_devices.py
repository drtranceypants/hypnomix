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
import re
import os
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
HX_DELAY_PORTS = [
    (0,  "sync",       "Tempo Sync",   0,       0,     1,       True),
    (1,  "link",       "Link L/R",     1,       0,     1,       True),
    (2,  "time_l",     "Time L",       250.0,   1.0,   4000.0,  False),
    (3,  "time_r",     "Time R",       250.0,   1.0,   4000.0,  False),
    (4,  "div_l",      "Division L",   6,       0,     11,      True),
    (5,  "div_r",      "Division R",   6,       0,     11,      True),
    (6,  "offset",     "L/R Offset",   0.0,     -33.0, 33.0,    False),
    (7,  "pingpong",   "Ping-Pong",    0,       0,     1,       True),
    (8,  "delay_mode", "Time Mode",    0,       0,     2,       True),
    (9,  "feedback",   "Feedback",     35.0,    0.0,   110.0,   False),
    (10, "freeze",     "Freeze",       0,       0,     1,       True),
    (11, "hpf",        "Feedback HPF", 80.0,    20.0,  4000.0,  False),
    (12, "lpf",        "Feedback LPF", 12000.0, 500.0, 20000.0, False),
    (13, "mod_rate",   "Wobble Rate",  0.5,     0.05,  10.0,    False),
    (14, "mod_depth",  "Wobble Depth", 0.0,     0.0,   10.0,    False),
    (15, "duck",       "Duck",         0.0,     0.0,   100.0,   False),
    (16, "mix",        "Dry/Wet",      35.0,    0.0,   100.0,   False),
    (17, "enable",     "Enable",       1,       0,     1,       True),
]
PLUGINS = {
    "ACE EQ": ("urn:ardour:a-eq", ACE_EQ_PORTS, 1),                     # mono: one instance per channel
    "ACE Compressor (stereo)": ("urn:ardour:a-comp#stereo", ACE_COMP_PORTS, 2),
    "ACE Expander (stereo)": ("urn:ardour:a-exp#stereo", ACE_EXP_PORTS, 2),
    "ACE Delay": ("urn:ardour:a-delay", ACE_DELAY_PORTS, 1),            # mono: one instance per channel
    "HypnoMix Delay": ("urn:hypnomix:delay", HX_DELAY_PORTS, 2),        # stereo: Ping-Pong, indep L/R, HPF+LPF, Wobble, Duck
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
    return _flag(el, name, default)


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


def compressor(d, macros=None, keyed=False):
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
    auto_comp = _on(d, "GainCompensation", False)
    if auto_comp and keyed:
        notes.append("automatic Makeup is not carried on a sidechain-keyed compressor")
    elif auto_comp and ratio > 1.0 and thr_db < 0.0:
        # Ableton Live Compressor2 auto-makeup compensates ~0.85 * -threshold * (1 - 1/ratio)
        # using the user's Threshold knob directly; folding it into Makeup prevents imported
        # vocal/bus tracks from losing 6-14 dB (and starving post-fader reverb/delay sends)
        # when the Live preset also used a negative Gain offset to trim auto-makeup.
        raw_db = max(0.0, -thr_db * (1.0 - 1.0 / ratio) * 0.85)
        auto_db = min(18.0, raw_db)
        makeup = makeup + auto_db
        lim = f" (limited; Live's would be {raw_db:+.1f} dB)" if raw_db > 18.0 else ""
        notes.append(f"automatic Makeup (Gain Compensation) approximated as {auto_db:+.1f} dB{lim}")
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


def _bw_to_q(bw_oct):
    bw = max(0.1, float(bw_oct))
    span = 2.0 ** bw
    return min(10.0, max(0.5, math.sqrt(span) / max(0.05, span - 1.0)))


def _delay_wandering_filter_plan(fc, bw, mod_amt, mod_rate, dw, active, notes):
    """Carry Live Delay/Echo modulated bandpass filter via HypnoMix Filter (Band Pass + LFO)."""
    freq = _clamp(fc, 20.0, 20000.0, "Filter Frequency", notes, "{:.0f} Hz")
    q = round(_bw_to_q(bw), 4)
    lfo_amt = round(min(4.0, max(0.0, float(mod_amt) * 2.5)), 3)
    lfo_rate = round(_clamp(float(mod_rate), 0.05, 30.0, "Filter LFO Rate", notes, "{:.2f} Hz"), 3)
    v = {
        "Mode": 2, "Slope": 0, "Frequency": round(freq, 2), "Resonance": q, "Drive": 0.0,
        "LFO Amount": lfo_amt, "LFO Rate": lfo_rate, "LFO Sync": 0, "LFO Division": 4,
        "LFO Shape": 0, "LFO Stereo Phase": 0.0,
        "Envelope Amount": 0.0, "Envelope Attack": 10.0, "Envelope Release": 100.0,
        "Mix": round(dw, 2), "Enable": 1,
    }
    return Plan("HypnoMix Filter", v, active)


_HX_DELAY_DIV_BY_LABEL = {
    "1/32": 0, "1/16": 1, "1/8T": 2, "1/8": 3, "1/8D": 4,
    "1/4T": 5, "1/4": 6, "1/4D": 7, "1/2": 8, "1/2D": 9, "1/1": 10, "2/1": 11,
}


def _hx_delay_div_and_ms(idx, offset, tempo):
    """Resolve a Live Delay SyncedSixteenth index (0..7) -> (hx_div_or_None, ms, label)."""
    i = min(max(int(round(idx)), 0), len(DELAY_SYNC_STEPS) - 1)
    div, dot, lbl, exact = DELAY_SYNC_STEPS[i]
    base_beats = 1.25 if lbl == "5/16" else (4.0 / div) * (1.5 if dot else 1.0)
    bpm = float(tempo) if (tempo and tempo > 0) else 120.0
    ms = base_beats * (60000.0 / bpm) * (1.0 + float(offset or 0.0))
    hx_div = _HX_DELAY_DIV_BY_LABEL.get(lbl) if (exact and abs(float(offset or 0.0)) <= 0.005) else None
    return hx_div, max(1.0, min(4000.0, ms)), lbl


def delay(d, macros=None, tempo=None, is_return=False):
    """Live Delay -> ([Plan], summary, [notes]) using true stereo HypnoMix Delay."""
    notes = []
    dev_on = _on(d)
    sync_l = _on(d, "DelayLine_SyncL", True)
    sync_r = _on(d, "DelayLine_SyncR", sync_l)
    linked = _on(d, "DelayLine_Link", True)
    offset_l = _mman(d, "DelayLine_OffsetL", 0.0, macros)
    offset_r = offset_l if linked else _mman(d, "DelayLine_OffsetR", 0.0, macros)
    pingpong = 1 if _on(d, "DelayLine_PingPong", False) else 0
    freeze = 1 if _on(d, "Freeze", False) else 0
    delay_mode = min(2, max(0, int(round(_mman(d, "DelayLine_SmoothingMode", 0, macros)))))

    v = {
        "Enable": 1,
        "Link L/R": 1 if linked else 0,
        "Ping-Pong": pingpong,
        "Freeze": freeze,
        "Time Mode": delay_mode,
        "L/R Offset": round(max(-33.0, min(33.0, (offset_r - offset_l) * 100.0)), 2),
        "Duck": 0.0,
    }

    if sync_l:
        idx_l = _mman(d, "DelayLine_SyncedSixteenthL", 2, macros)
        div_l, ms_l, lbl_l = _hx_delay_div_and_ms(idx_l, offset_l, tempo)
    else:
        div_l = None
        ms_l = _clamp(_delay_time_ms(_mman(d, "DelayLine_TimeL", 0.16, macros)) * (1.0 + offset_l), 1.0, 4000.0, "Delay time L", notes, "{:.1f} ms")
        lbl_l = f"{ms_l:.0f} ms"

    if linked:
        div_r, ms_r, lbl_r = div_l, ms_l, lbl_l
    elif sync_r:
        idx_r = _mman(d, "DelayLine_SyncedSixteenthR", 2, macros)
        div_r, ms_r, lbl_r = _hx_delay_div_and_ms(idx_r, offset_r, tempo)
    else:
        div_r = None
        ms_r = _clamp(_delay_time_ms(_mman(d, "DelayLine_TimeR", ms_l / 1000.0, macros)) * (1.0 + offset_r), 1.0, 4000.0, "Delay time R", notes, "{:.1f} ms")
        lbl_r = f"{ms_r:.0f} ms"

    if sync_l and (linked or sync_r) and div_l is not None and div_r is not None:
        v["Tempo Sync"] = 1
        v["Division L"] = div_l
        v["Division R"] = div_r
        v["Time L"] = round(ms_l, 2)
        v["Time R"] = round(ms_r, 2)
        time_txt = f"synced {lbl_l}" if linked or lbl_l == lbl_r else f"synced {lbl_l}/{lbl_r}"
    else:
        v["Tempo Sync"] = 0
        v["Time L"] = round(ms_l, 2)
        v["Time R"] = round(ms_r, 2)
        v["Division L"] = div_l if div_l is not None else 6
        v["Division R"] = div_r if div_r is not None else 6
        time_txt = f"{ms_l:.0f} ms" if linked or abs(ms_l - ms_r) < 1.0 else f"{ms_l:.0f}/{ms_r:.0f} ms"

    fb = _clamp(_mman(d, "Feedback", 0.2, macros) * 100.0, 0.0, 110.0, "Feedback", notes, "{:.0f}%")
    dw = 100.0 if is_return else _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v["Feedback"], v["Dry/Wet"] = round(fb, 2), round(dw, 2)

    mod_time = abs(_mman(d, "Modulation_AmountTime", 0.0, macros))
    mod_filt = _mman(d, "Modulation_AmountFilter", 0.0, macros)
    mod_freq = max(0.05, min(10.0, _mman(d, "Modulation_Frequency", 0.5, macros)))
    v["Wobble Rate"] = round(mod_freq, 3)
    v["Wobble Depth"] = round(min(10.0, mod_time * 10.0), 3)

    if _on(d, "Filter_On", False):
        fc = max(40.0, _mman(d, "Filter_Frequency", 1000.0, macros))
        bw = max(0.25, _mman(d, "Filter_Bandwidth", 4.0, macros))
        lo_hz = fc / (2.0 ** (bw / 2.0))
        hi_hz = fc * (2.0 ** (bw / 2.0))
        v["Feedback HPF"] = round(max(20.0, min(4000.0, lo_hz)), 1)
        v["Feedback LPF"] = round(max(500.0, min(20000.0, hi_hz)), 1)
    else:
        v["Feedback HPF"] = 20.0
        v["Feedback LPF"] = 20000.0

    plans = [Plan("HypnoMix Delay", v, dev_on)]
    if _on(d, "Filter_On", False) and abs(mod_filt) > 0.1:
        fc = _mman(d, "Filter_Frequency", 1000.0, macros)
        bw = max(0.0, _mman(d, "Filter_Bandwidth", 4.0, macros))
        plans.append(_delay_wandering_filter_plan(fc, bw, abs(mod_filt), mod_freq, dw, dev_on, notes))
        notes.append("filter LFO modulation carried via HypnoMix Filter")
    summary = f"{time_txt}{', ping-pong' if pingpong else ''}, feedback {fb:.0f}%, dry/wet {dw:.0f}%"
    return plans, summary, notes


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


def echo(d, macros=None, tempo=None, is_return=False):
    """Live Echo -> ([Plan], summary, [notes]) using true stereo HypnoMix Delay."""
    notes = []
    dev_on = _on(d)
    sync_l = _on(d, "Delay_SyncL", True)
    sync_r = _on(d, "Delay_SyncR", sync_l)
    linked = _on(d, "Delay_TimeLink", True)
    ch_mode = int(round(_mman(d, "ChannelMode", 0, macros)))
    pingpong = 1 if ch_mode == 1 else 0
    bpm = float(tempo) if (tempo and tempo > 0) else 120.0

    def _echo_ch(is_sync, mode_k, div_k, s16_k, time_k, def_time):
        if is_sync:
            m = int(round(_mman(d, mode_k, 0, macros)))
            dv = _mman(d, div_k, -3, macros)
            s16 = min(max(int(round(_mman(d, s16_k, 3, macros))), 1), 16)
            if m == 3:
                ms = s16 * (60000.0 / (bpm * 4.0))
                lbl = f"{s16}/16"
                hx_d = _HX_DELAY_DIV_BY_LABEL.get({1: "1/16", 2: "1/8", 3: "1/8D", 4: "1/4", 6: "1/4D", 8: "1/2", 12: "1/2D", 16: "1/1"}.get(s16, ""))
                return hx_d, max(1.0, min(4000.0, ms)), lbl
            ace_div, dot, lbl = _echo_sync_division(m, dv, s16, notes)
            ms = (4.0 / ace_div) * (1.5 if dot else 1.0) * (60000.0 / bpm)
            return _HX_DELAY_DIV_BY_LABEL.get(lbl), max(1.0, min(4000.0, ms)), lbl
        ms = _delay_time_ms(_mman(d, time_k, def_time, macros))
        return None, max(1.0, min(4000.0, ms)), f"{ms:.0f} ms"

    div_l, ms_l, lbl_l = _echo_ch(sync_l, "Delay_SyncModeL", "Delay_SyncedDivisionL", "Delay_SyncedSixteenthL", "Delay_TimeL", 0.125)
    if linked:
        div_r, ms_r, lbl_r = div_l, ms_l, lbl_l
    else:
        div_r, ms_r, lbl_r = _echo_ch(sync_r, "Delay_SyncModeR", "Delay_SyncedDivisionR", "Delay_SyncedSixteenthR", "Delay_TimeR", ms_l / 1000.0)

    use_sync = 1 if (sync_l and (linked or sync_r) and div_l is not None and div_r is not None) else 0
    fb = _clamp(_mman(d, "Feedback", 0.5, macros) * 100.0, 0.0, 110.0, "Feedback", notes, "{:.0f}%")
    dw = 100.0 if is_return else _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    hpf = _mman(d, "Filter_HighPassFrequency", 20.0, macros) if _on(d, "Filter_On", True) else 20.0
    lpf = _mman(d, "Filter_LowPassFrequency", 20000.0, macros) if _on(d, "Filter_On", True) else 20000.0
    wobble_amt = _mman(d, "Wobble_Amount", 0.0, macros) if _on(d, "Wobble_On", False) else 0.0
    mod_amt = abs(_mman(d, "Modulation_AmountDelay", 0.0, macros))
    duck_pct = 45.0 if _on(d, "Ducking_On", False) else 0.0

    v = {
        "Tempo Sync": use_sync,
        "Link L/R": 1 if linked else 0,
        "Time L": round(ms_l, 2),
        "Time R": round(ms_r, 2),
        "Division L": div_l if div_l is not None else 6,
        "Division R": div_r if div_r is not None else 6,
        "L/R Offset": 0.0,
        "Ping-Pong": pingpong,
        "Time Mode": 0,
        "Feedback": round(fb, 2),
        "Freeze": 0,
        "Feedback HPF": round(max(20.0, min(4000.0, hpf)), 1),
        "Feedback LPF": round(max(500.0, min(20000.0, lpf)), 1),
        "Wobble Rate": 0.5,
        "Wobble Depth": round(min(10.0, max(wobble_amt, mod_amt) * 8.0), 3),
        "Duck": duck_pct,
        "Dry/Wet": round(dw, 2),
        "Enable": 1,
    }
    time_txt = f"synced {lbl_l}" if use_sync else f"{ms_l:.0f} ms"
    summary = f"{time_txt}{', ping-pong' if pingpong else ''}, feedback {fb:.0f}%, dry/wet {dw:.0f}%"
    return [Plan("HypnoMix Delay", v, dev_on)], summary, notes


# HypnoMix Reverb at 100% wet against Live's Reverb at 100% wet, same input: the import's return was +6.8 and +7.3 dB
# in two one-minute windows of one real set (importcheck, Live's own per-track export as the reference), and +0.2 dB
# after this trim. A 0 dB trim "by A/B listening" (6ee7dce9) had no measurement behind it, and with Compressor2's
# auto-makeup now carried the sends into a return are louder, not quieter, so the measured trim stays.
REVERB_RETURN_TRIM_DB = -7.0


def reverb(d, macros=None, is_return=False):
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
    if is_return:
        dw = 100.0
    else:
        dw_raw = _mman(d, "DryWet", None, macros)
        if dw_raw is None:
            dw_raw = _mman(d, "MixDirect", 0.5, macros)
        dw = _clamp(dw_raw * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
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
    plans = [Plan("HypnoMix Reverb", v, _on(d))]
    if is_return and _on(d) and REVERB_RETURN_TRIM_DB != 0.0 and os.environ.get("HYPNOMIX_IMPORT_REVERB_TRIM") != "0":
        plans.append(_utility_gain_plan(REVERB_RETURN_TRIM_DB, _on(d), notes, "Reverb level"))
        notes.append(f"{REVERB_RETURN_TRIM_DB:+.1f} dB on a Hypnomix Utility after it: calibrated return trim "
                     "(set HYPNOMIX_IMPORT_REVERB_TRIM=0 to disable)")
        summary += f", level {REVERB_RETURN_TRIM_DB:+.1f} dB"
    return plans, summary, notes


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


def _mx_params(d):
    """Extract {name: float_or_str} from an MxDeviceAudioEffect's ParameterList."""
    out = {}
    for p in d.findall(".//ParameterList/*"):
        nm = _v(p, "./Name")
        if not nm:
            continue
        raw = _v(p, "./Timeable/Manual")
        if raw is None:
            raw = _v(p, "./Manual")
        if raw is None:
            continue
        try:
            v = float(raw)
            if math.isfinite(v):
                out[nm] = v
                continue
        except (TypeError, ValueError):
            pass
        out[nm] = raw
    return out


def _mx_param_ranges(d):
    """Extract {name: (min, max)} from an MxDeviceAudioEffect's ParameterList when MidiControllerRange is present."""
    ranges = {}
    for p in d.findall(".//ParameterList/*"):
        nm = _v(p, "./Name")
        if not nm:
            continue
        rng = p.find("./Timeable/MidiControllerRange")
        if rng is None:
            rng = p.find("./MidiControllerRange")
        if rng is not None:
            lo = _num(rng, "./Min", None)
            hi = _num(rng, "./Max", None)
            if lo is not None and hi is not None:
                ranges[nm] = (lo, hi)
    return ranges


def _mx_pct(params, ranges, key, default):
    val = params.get(key)
    if not isinstance(val, (int, float)):
        return default
    val = float(val)
    if val > 1.05:
        return val
    rng = ranges.get(key)
    if rng and rng[1] <= 1.05 and rng[0] >= 0.0:
        return val * 100.0
    if 0.0 <= val <= 1.0 and key in ("Dry/Wet", "Mix", "Width", "Shape", "Damping", "Feedback") and rng is None:
        return val * 100.0
    return val


def _mx_labels(d, track_name=""):
    patch = (_v(d, ".//PatchSlot//Path", "") or _v(d, ".//PatchSlot//RelativePath", "") or "").lower()
    user = (_v(d, "./UserName", "") or "").lower()
    trk = str(track_name or "").lower()
    return patch, user, trk


def _is_convolution_reverb(d):
    """True when an MxDeviceAudioEffect is Convolution Reverb / Convolution Reverb Pro."""
    if d is None or d.tag != "MxDeviceAudioEffect":
        return False
    patch, user, _ = _mx_labels(d)
    if "convolution reverb" in patch or "convolution reverb" in user:
        return True
    params = _mx_params(d)
    return "Dry/Wet" in params and len({"Predelay", "Decay", "Size", "EQ Hi Freq", "Shape"} & set(params)) >= 2


_MX_OTHER = re.compile(r"\b(doubler|chorus|flang|phaser|vibrato|pitch|tuner|comp(?:ress|and|(?![a-z]))|limit|gate"
                       r"|duck|saturat|distort)")
_MX_VERB = re.compile(r"reverb|\bverb")


def _is_mx_reverb(d, track_name=""):
    """True when an MxDeviceAudioEffect is a Max for Live Reverb or Reverb-Echo."""
    if d is None or d.tag != "MxDeviceAudioEffect":
        return False
    patch, user, trk = _mx_labels(d, track_name)
    if _is_convolution_reverb(d):
        return True
    # Name words only: the file's own name and the UserName, never its folders (a "Big Hall" under
    # ".../Compositions/" or "Seagate Backup" is still a reverb). Original case is kept so camelCase splits
    # ("MultiComp" -> "multi comp"); non-reverb words match as word starts ("Gated", "Compression", "PitchLoop89").
    raw_patch = _v(d, ".//PatchSlot//Path", "") or _v(d, ".//PatchSlot//RelativePath", "") or ""
    raw_stem = re.split(r"[\\/]", raw_patch)[-1].rsplit(".", 1)[0]

    def words(t):
        t = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", t or "")   # MultiComp, SSLComp
        return re.sub(r"[_\-]+", " ", t).lower()

    def head_is_other(t):
        """A non-reverb word names it: one comes after the last reverb word ("Reverb Comp", "Gate Reverb Comp"), or
        there is no reverb word. "(pitch dark)" in brackets describes, it does not name the device."""
        c = re.sub(r"\([^)]*\)", " ", t)
        others = [m.start() for m in _MX_OTHER.finditer(c)]
        verbs = [m.start() for m in _MX_VERB.finditer(c)]
        return bool(others) and (not verbs or max(others) > max(verbs))
    pieces = [words(raw_stem), words(_v(d, "./UserName", "") or "")]   # the file and its UserName, each on its own
    named = any(_MX_VERB.search(t) for t in pieces)
    other = any(head_is_other(t) for t in pieces)   # e.g. Compressor.amxd renamed "Reverb Bus": its controls decide
    if other and not named:
        return False
    params = _mx_params(d)
    if named and not other:                         # its own name says reverb (never a folder's)
        return True
    if "Predelay" in params and ("Dry/Wet" in params or "Mix" in params) and (
        {"Decay", "Size", "Damping"} & set(params)
    ):
        return True
    if other:                                       # "Reverb Comp", "Reverb Gate": a reverb only by its controls
        return False
    return "reverb" in trk and bool({"Decay", "Predelay", "Dry/Wet", "Mix", "Size", "Width", "Shape"} & set(params))


def _is_mx_delay(d, track_name=""):
    """True when an MxDeviceAudioEffect is a Max for Live Delay or Echo (non-reverb)."""
    if d is None or d.tag != "MxDeviceAudioEffect" or _is_mx_reverb(d, track_name):
        return False
    patch, user, trk = _mx_labels(d, track_name)
    params = _mx_params(d)
    is_dly_name = any(w in s for s in (patch, user, trk) for w in ("delay", "echo"))
    has_dly_params = bool({"Time", "Delay", "Delay Time", "Feedback"} & set(params))
    return is_dly_name and has_dly_params


def convolution_reverb(d, macros=None, track_name="", is_return=False):
    """Max for Live Convolution Reverb / Reverb / Reverb-Echo -> ([Plan], summary, [notes]) or (None, None, [])."""
    if not _is_mx_reverb(d, track_name):
        return None, None, []
    p = _mx_params(d)
    ranges = _mx_param_ranges(d)
    patch, user, trk = _mx_labels(d, track_name)
    is_echo_hybrid = ("echo" in patch or "echo" in user or "echo" in trk or "delay" in patch or "delay" in user)
    notes = []

    dw_key = "Dry/Wet" if "Dry/Wet" in p else ("Mix" if "Mix" in p else "Dry/Wet")
    dw_raw = _mx_pct(p, ranges, dw_key, 50.0)
    dw = 100.0 if is_return else _clamp(dw_raw, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")

    predelay_raw = p.get("Predelay", p.get("Pre-delay", 0.0))
    predelay = _clamp(float(predelay_raw) if isinstance(predelay_raw, (int, float)) else 0.0, 0.0, 250.0, "Pre-delay", notes, "{:.1f} ms")
    if is_echo_hybrid and "Predelay" not in p and "Pre-delay" not in p:
        predelay = 28.0

    decay_raw = p.get("Decay")
    if isinstance(decay_raw, (int, float)) and decay_raw > 0:
        decay_val = float(decay_raw) / 1000.0 if decay_raw > 60.0 else float(decay_raw)
        decay_s = _clamp(decay_val, 0.2, 30.0, "Decay Time", notes, "{:.2f} s")
    else:
        decay_s = 2.2

    size_raw = p.get("Size")
    if isinstance(size_raw, (int, float)) and size_raw > 0:
        size = min(2.0, max(0.25, size_raw / 100.0 if size_raw > 5.0 else float(size_raw)))
    else:
        size = 1.0

    width_raw = _mx_pct(p, ranges, "Width", 100.0)
    width = _clamp(width_raw, 0.0, 100.0, "Stereo Width", notes, "{:.0f}%")

    # Map EQ Lo / EQ Hi / Damping / Shape to HypnoMix Reverb input filter & damping
    low_cut = 20.0
    if isinstance(p.get("Low Cut"), (int, float)):
        low_cut = _clamp(float(p["Low Cut"]), 20.0, 2000.0, "Low Cut", notes, "{:.0f} Hz")
    elif isinstance(p.get("EQ Lo"), (int, float)) and float(p["EQ Lo"]) > 20.0:
        low_cut = _clamp(float(p["EQ Lo"]), 20.0, 2000.0, "Low Cut", notes, "{:.0f} Hz")

    high_cut = 20000.0
    if isinstance(p.get("High Cut"), (int, float)):
        high_cut = _clamp(float(p["High Cut"]), 1000.0, 20000.0, "High Cut", notes, "{:.0f} Hz")

    hd_freq = 4500.0
    if isinstance(p.get("EQ Hi Freq"), (int, float)):
        hd_freq = _clamp(float(p["EQ Hi Freq"]), 500.0, 16000.0, "High Damping Freq", notes, "{:.0f} Hz")
    elif isinstance(p.get("EQ Hi"), (int, float)) and float(p["EQ Hi"]) > 200.0:
        hd_freq = _clamp(float(p["EQ Hi"]), 500.0, 16000.0, "High Damping Freq", notes, "{:.0f} Hz")

    hd_ratio = 0.5
    if isinstance(p.get("Damping"), (int, float)):
        damp_pct = _mx_pct(p, ranges, "Damping", 50.0)
        hd_ratio = min(1.0, max(0.1, 1.0 - (damp_pct / 100.0) * 0.85))
    elif isinstance(p.get("EQ Hi Gain"), (int, float)) and float(p["EQ Hi Gain"]) < -0.5:
        hd_ratio = min(1.0, max(0.15, 0.65 + float(p["EQ Hi Gain"]) / 30.0))

    er_level = 52.0 if is_echo_hybrid else 35.0
    diffusion = 75.0
    if isinstance(p.get("Shape"), (int, float)):
        sh = float(p["Shape"])
        if 0.0 <= sh <= 1.0:
            diffusion = max(25.0, min(100.0, 50.0 + sh * 45.0))
        elif 1.0 < sh <= 100.0:
            diffusion = max(25.0, min(100.0, sh))

    dev_on = _on(d)
    plans = []
    summary = []
    # If the Max patch is a Reverb+Echo with explicit Time or Delay Time parameter, precede Reverb with ACE Delay
    time_raw = p.get("Time", p.get("Delay Time", p.get("Delay")))
    if is_echo_hybrid and isinstance(time_raw, (int, float)) and float(time_raw) > 0:
        t_ms = float(time_raw) * 1000.0 if float(time_raw) < 10.0 else float(time_raw)
        fb_pct = _mx_pct(p, ranges, "Feedback", 30.0)
        dly_v = {
            "Invert": 0, "Sync BPM": 0,
            "Time": round(_clamp(t_ms, 1.0, 8000.0, "Echo time", notes, "{:.1f} ms"), 3),
            "Divisor": 4, "Dotted": 0,
            "Dry/Wet": 100.0 if is_return else round(dw, 2),
            "Feedback": round(_clamp(fb_pct, 0.0, 95.0, "Echo feedback", notes, "{:.0f}%"), 2),
            "LPF": round(_clamp(hd_freq, 20.0, 20000.0, "Echo LPF", notes, "{:.0f} Hz"), 2),
            "Output Gain": 0.0, "Enable": 1,
        }
        plans.append(Plan("ACE Delay", dly_v, dev_on))
        summary.append(f"echo {dly_v['Time']:.0f} ms")

    v = {
        "Pre-delay": round(predelay, 2), "Size": round(size, 3), "Decay Time": round(decay_s, 3),
        "Low Cut": round(low_cut, 1), "High Cut": round(high_cut, 1),
        "High Damping Freq": round(hd_freq, 1), "High Damping Ratio": round(hd_ratio, 3),
        "Low Damping Ratio": 1.0, "Diffusion": round(diffusion, 1), "Early Reflections": round(er_level, 1),
        "Stereo Width": round(width, 1), "Freeze": 0, "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    plans.append(Plan("HypnoMix Reverb", v, dev_on))
    summary.append(f"dry/wet {dw:.0f}%")
    if predelay > 0.1:
        summary.append(f"pre-delay {predelay:.0f} ms")
    if p.get("EQ On", 1):
        lo_g = float(p.get("EQ Lo Gain", 0.0)) if isinstance(p.get("EQ Lo Gain"), (int, float)) else 0.0
        mid_g = float(p.get("EQ Mid Gain", 0.0)) if isinstance(p.get("EQ Mid Gain"), (int, float)) else 0.0
        hi_g = float(p.get("EQ Hi Gain", 0.0)) if isinstance(p.get("EQ Hi Gain"), (int, float)) else 0.0
        if abs(lo_g) > 0.1 or abs(mid_g) > 0.1 or abs(hi_g) > 0.1:
            eq_v = {
                "Master Gain": 0.0, "Enable": 1,
                "Filter L": 1 if abs(lo_g) > 0.1 else 0,
                "Frequency L": _clamp(float(p.get("EQ Lo Freq", 160.0)), 20.0, 20000.0, "EQ Lo Freq", notes, "{:.0f} Hz"),
                "Gain L": _clamp(lo_g, -20.0, 20.0, "EQ Lo Gain", notes, "{:+.1f} dB"),
                "Filter 1": 1 if abs(mid_g) > 0.1 else 0,
                "Frequency 1": _clamp(float(p.get("EQ Mid Freq", 1000.0)), 20.0, 20000.0, "EQ Mid Freq", notes, "{:.0f} Hz"),
                "Gain 1": _clamp(mid_g, -20.0, 20.0, "EQ Mid Gain", notes, "{:+.1f} dB"),
                "Bandwidth 1": round(_clamp(q_to_octaves(float(p.get("EQ Mid Q", 0.71))), 0.1, 4.0, "EQ Mid Q", notes, "{:.2f}"), 4),
                "Filter 2": 0, "Filter 3": 0, "Filter 4": 0,
                "Filter H": 1 if abs(hi_g) > 0.1 else 0,
                "Frequency H": _clamp(float(p.get("EQ Hi Freq", 8000.0)), 20.0, 20000.0, "EQ Hi Freq", notes, "{:.0f} Hz"),
                "Gain H": _clamp(hi_g, -20.0, 20.0, "EQ Hi Gain", notes, "{:+.1f} dB"),
            }
            plans.append(Plan("ACE EQ", eq_v, dev_on))
            summary.append("with EQ")
    gain_db = float(p.get("Gain", 0.0)) if isinstance(p.get("Gain"), (int, float)) else 0.0
    if abs(gain_db) > 0.25:
        plans.append(_utility_gain_plan(gain_db, dev_on, notes, "Reverb gain"))
        summary.append(f"gain {gain_db:+.1f} dB")
    notes.append("Max reverb/echo approximated by HypnoMix Reverb's algorithmic tail: check by ear")
    return plans, ", ".join(summary), notes


def mx_delay(d, macros=None, track_name="", is_return=False):
    """Max for Live Delay / Echo -> ([Plan], summary, [notes]) or (None, None, [])."""
    if not _is_mx_delay(d, track_name):
        return None, None, []
    p = _mx_params(d)
    ranges = _mx_param_ranges(d)
    notes = []
    time_raw = p.get("Time", p.get("Delay Time", p.get("Delay", 250.0)))
    t_ms = float(time_raw) * 1000.0 if (isinstance(time_raw, (int, float)) and float(time_raw) < 10.0) else float(time_raw or 250.0)
    ms = _clamp(t_ms, 1.0, 8000.0, "Delay time", notes, "{:.1f} ms")
    fb = _clamp(_mx_pct(p, ranges, "Feedback", 30.0), 0.0, 100.0, "Feedback", notes, "{:.0f}%")
    dw_key = "Dry/Wet" if "Dry/Wet" in p else ("Mix" if "Mix" in p else "Dry/Wet")
    dw = 100.0 if is_return else _clamp(_mx_pct(p, ranges, dw_key, 50.0), 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    lpf = _clamp(float(p.get("EQ Hi Freq", p.get("High Cut", 12000.0))), 20.0, 20000.0, "LPF", notes, "{:.0f} Hz")
    v = {
        "Invert": 0, "Sync BPM": 0, "Time": round(ms, 3), "Divisor": 4, "Dotted": 0,
        "Dry/Wet": round(dw, 2), "Feedback": round(fb, 2), "LPF": round(lpf, 2),
        "Output Gain": 0.0, "Enable": 1,
    }
    return [Plan("ACE Delay", v, _on(d))], f"{ms:.0f} ms, feedback {fb:.0f}%, dry/wet {dw:.0f}%", notes


def mx_audio_effect(d, macros=None, track_name="", is_return=False):
    if _is_mx_reverb(d, track_name):
        return convolution_reverb(d, macros=macros, track_name=track_name, is_return=is_return)
    if _is_mx_delay(d, track_name):
        return mx_delay(d, macros=macros, track_name=track_name, is_return=is_return)
    return None, None, []


def hybrid_reverb(d, macros=None, is_return=False):
    """Live 11/12 Hybrid Reverb -> ([Plan], summary, [notes])."""
    notes = []
    predelay = _clamp(_mman(d, "PreDelay_Time", 0.0, macros) * 1000.0, 0.0, 250.0, "Pre-delay", notes, "{:.1f} ms")
    algo_dec = _mman(d, "Algorithm_Decay", 2.0, macros)
    ir_dec = _mman(d, "Convolution_IrDecayTime", algo_dec, macros)
    blend = min(1.0, max(0.0, _mman(d, "ConvoAlgoBlend", 0.5, macros)))
    decay_s = _clamp(ir_dec * (1.0 - blend) + algo_dec * blend, 0.2, 30.0, "Decay Time", notes, "{:.2f} s")
    size = min(2.0, max(0.25, 0.25 + _mman(d, "Algorithm_Size", 0.5, macros) * 1.75))
    damp = min(1.0, max(0.0, _mman(d, "Algorithm_Damping", 0.5, macros)))
    hd_ratio = min(1.0, max(0.1, 1.0 - damp * 0.85))
    diff = _clamp(_mman(d, "Algorithm_Diffusion", 0.75, macros) * 100.0, 0.0, 100.0, "Diffusion", notes, "{:.0f}%")
    width = _clamp(_mman(d, "StereoWidth", 1.0, macros) * 100.0, 0.0, 100.0, "Stereo Width", notes, "{:.0f}%")
    freeze = 1 if _on(d, "Algorithm_Freeze", False) else 0
    dw = 100.0 if is_return else _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    dev_on = _on(d)
    v = {
        "Pre-delay": round(predelay, 2), "Size": round(size, 3), "Decay Time": round(decay_s, 3),
        "Low Cut": 20.0, "High Cut": 20000.0,
        "High Damping Freq": 4500.0, "High Damping Ratio": round(hd_ratio, 3),
        "Low Damping Ratio": 1.0, "Diffusion": round(diff, 1), "Early Reflections": 35.0,
        "Stereo Width": round(width, 1), "Freeze": freeze, "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    plans = [Plan("HypnoMix Reverb", v, dev_on)]
    if _on(d, "Eq_On", False):
        g_lo = _lin_to_db(_mman(d, "Eq_LowBandGain", 1.0, macros), -20.0)
        g_p1 = _lin_to_db(_mman(d, "Eq_Peak1Gain", 1.0, macros), -20.0)
        g_p2 = _lin_to_db(_mman(d, "Eq_Peak2Gain", 1.0, macros), -20.0)
        g_hi = _lin_to_db(_mman(d, "Eq_HighBandGain", 1.0, macros), -20.0)
        if any(abs(g) > 0.1 for g in (g_lo, g_p1, g_p2, g_hi)):
            eq_v = {
                "Master Gain": 0.0, "Enable": 1,
                "Filter L": 1 if abs(g_lo) > 0.1 else 0,
                "Frequency L": _clamp(_mman(d, "Eq_LowBandFrequency", 120.0, macros), 20.0, 20000.0, "EQ Lo Freq", notes, "{:.0f} Hz"),
                "Gain L": _clamp(g_lo, -20.0, 20.0, "EQ Lo Gain", notes, "{:+.1f} dB"),
                "Filter 1": 1 if abs(g_p1) > 0.1 else 0,
                "Frequency 1": _clamp(_mman(d, "Eq_Peak1Frequency", 700.0, macros), 20.0, 20000.0, "EQ Peak 1 Freq", notes, "{:.0f} Hz"),
                "Gain 1": _clamp(g_p1, -20.0, 20.0, "EQ Peak 1 Gain", notes, "{:+.1f} dB"),
                "Bandwidth 1": round(_clamp(q_to_octaves(_mman(d, "Eq_Peak1Q", 0.71, macros)), 0.1, 4.0, "EQ Peak 1 Q", notes, "{:.2f}"), 4),
                "Filter 2": 1 if abs(g_p2) > 0.1 else 0,
                "Frequency 2": _clamp(_mman(d, "Eq_Peak2Frequency", 1500.0, macros), 20.0, 20000.0, "EQ Peak 2 Freq", notes, "{:.0f} Hz"),
                "Gain 2": _clamp(g_p2, -20.0, 20.0, "EQ Peak 2 Gain", notes, "{:+.1f} dB"),
                "Bandwidth 2": round(_clamp(q_to_octaves(_mman(d, "Eq_Peak2Q", 0.71, macros)), 0.1, 4.0, "EQ Peak 2 Q", notes, "{:.2f}"), 4),
                "Filter 3": 0, "Filter 4": 0,
                "Filter H": 1 if abs(g_hi) > 0.1 else 0,
                "Frequency H": _clamp(_mman(d, "Eq_HighBandFrequency", 5000.0, macros), 20.0, 20000.0, "EQ Hi Freq", notes, "{:.0f} Hz"),
                "Gain H": _clamp(g_hi, -20.0, 20.0, "EQ Hi Gain", notes, "{:+.1f} dB"),
            }
            plans.append(Plan("ACE EQ", eq_v, dev_on))
    notes.append("Hybrid Reverb approximated by HypnoMix Reverb: check by ear")
    summary = f"decay {decay_s:.2f} s, pre-delay {predelay:.0f} ms, dry/wet {dw:.0f}%"
    return plans, summary, notes


def filter_eq3(d, macros=None):
    """Live EQ Three (FilterEQ3) -> ([Plan], summary, [notes])."""
    notes = []
    f_lo = _clamp(_mman(d, "FreqLo", 250.0, macros), 20.0, 20000.0, "FreqLo", notes, "{:.0f} Hz")
    f_hi = _clamp(_mman(d, "FreqHi", 2500.0, macros), 20.0, 20000.0, "FreqHi", notes, "{:.0f} Hz")
    low_on = _on(d, "LowOn", True)
    mid_on = _on(d, "MidOn", True)
    hi_on = _on(d, "HighOn", True)
    low_db = -20.0 if not low_on else _clamp(_lin_to_db(_mman(d, "GainLo", 1.0, macros), -20.0), -20.0, 20.0, "GainLo", notes, "{:+.1f} dB")
    mid_db = -20.0 if not mid_on else _clamp(_lin_to_db(_mman(d, "GainMid", 1.0, macros), -20.0), -20.0, 20.0, "GainMid", notes, "{:+.1f} dB")
    hi_db = -20.0 if not hi_on else _clamp(_lin_to_db(_mman(d, "GainHi", 1.0, macros), -20.0), -20.0, 20.0, "GainHi", notes, "{:+.1f} dB")
    if not (low_on and mid_on and hi_on):
        notes.append("EQ Three band kill (-inf dB) is approximated at -20 dB on ACE EQ")
    mid_fc = math.sqrt(max(20.0, f_lo) * max(f_lo * 1.1, f_hi))
    mid_bw = min(4.0, max(0.1, math.log2(max(f_hi, f_lo * 1.1) / max(20.0, f_lo))))
    v = {
        "Master Gain": 0.0, "Enable": 1,
        "Filter L": 1 if abs(low_db) > 0.05 else 0, "Frequency L": round(f_lo, 1), "Gain L": round(low_db, 3),
        "Filter 1": 1 if abs(mid_db) > 0.05 else 0, "Frequency 1": round(mid_fc, 1), "Gain 1": round(mid_db, 3),
        "Bandwidth 1": round(mid_bw, 3),
        "Filter 2": 0, "Filter 3": 0, "Filter 4": 0,
        "Filter H": 1 if abs(hi_db) > 0.05 else 0, "Frequency H": round(f_hi, 1), "Gain H": round(hi_db, 3),
    }
    summary = f"low {f_lo:.0f} Hz {low_db:+.1f} dB, mid {mid_db:+.1f} dB, high {f_hi:.0f} Hz {hi_db:+.1f} dB"
    return [Plan("ACE EQ", v, _on(d))], summary, notes


def tube(d, macros=None):
    """Live Dynamic Tube -> ([Plan], summary, [notes])."""
    notes = []
    typ = min(2, max(0, int(round(_mman(d, "Type", 0, macros)))))
    drive = _clamp(_mman(d, "PreDrive", 0.0, macros), -12.0, 36.0, "Drive", notes, "{:+.1f} dB")
    out = _clamp(_mman(d, "PostDrive", 0.0, macros), -36.0, 12.0, "Output", notes, "{:+.1f} dB")
    dw = _clamp(_mman(d, "DryWet", 1.0, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {"Drive": round(drive, 2), "Curve": typ, "Output": round(out, 2), "Mix": round(dw, 2), "Enable": 1}
    notes.append("Dynamic Tube approximated by Hypnomix Saturator")
    return [Plan("Hypnomix Saturator", v, _on(d))], f"{SAT_CURVE_NAMES[typ]}, drive {drive:+.1f} dB, dry/wet {dw:.0f}%", notes


def overdrive(d, macros=None):
    """Live Overdrive -> ([Plan], summary, [notes])."""
    notes = []
    drive_pct = min(100.0, max(0.0, _mman(d, "Drive", 50.0, macros)))
    drive = _clamp(drive_pct * 0.24, -12.0, 36.0, "Drive", notes, "{:+.1f} dB")
    dw = _clamp(_mman(d, "DryWet", 100.0, macros), 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {"Drive": round(drive, 2), "Curve": 1, "Output": 0.0, "Mix": round(dw, 2), "Enable": 1}
    notes.append("Overdrive's bandpass stage is not carried; approximated by Hypnomix Saturator")
    return [Plan("Hypnomix Saturator", v, _on(d))], f"Analog Clip, drive {drive:+.1f} dB, dry/wet {dw:.0f}%", notes


def pedal(d, macros=None):
    """Live Pedal -> ([Plan], summary, [notes])."""
    notes = []
    typ = min(2, max(0, int(round(_mman(d, "Type", 0, macros)))))
    gain = min(1.0, max(0.0, _mman(d, "Gain", 0.25, macros)))
    drive = _clamp(gain * 24.0, -12.0, 36.0, "Drive", notes, "{:+.1f} dB")
    out = _clamp(_mman(d, "Output", 0.0, macros), -36.0, 12.0, "Output", notes, "{:+.1f} dB")
    dw = _clamp(_mman(d, "DryWet", 1.0, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {"Drive": round(drive, 2), "Curve": typ, "Output": round(out, 2), "Mix": round(dw, 2), "Enable": 1}
    notes.append("Pedal tone stack approximated by Hypnomix Saturator")
    return [Plan("Hypnomix Saturator", v, _on(d))], f"{SAT_CURVE_NAMES[typ]}, drive {drive:+.1f} dB, dry/wet {dw:.0f}%", notes


def vinyl(d, macros=None):
    """Live Vinyl Distortion -> ([Plan], summary, [notes])."""
    notes = []
    drive_lin = min(1.0, max(0.0, _mman(d, "Drive", 0.5, macros)))
    drive = _clamp(drive_lin * 18.0, -12.0, 36.0, "Drive", notes, "{:+.1f} dB")
    curve = 2 if int(round(_mman(d, "SoftHard", 0, macros))) >= 1 else 0
    v = {"Drive": round(drive, 2), "Curve": curve, "Output": 0.0, "Mix": 100.0, "Enable": 1}
    notes.append("Vinyl Distortion crackle/tracing EQ approximated by Hypnomix Saturator")
    return [Plan("Hypnomix Saturator", v, _on(d))], f"{SAT_CURVE_NAMES[curve]}, drive {drive:+.1f} dB", notes


def redux(d, macros=None):
    """Live Redux / Redux2 -> ([Plan], summary, [notes])."""
    notes = []
    bits = min(16.0, max(1.0, _mman(d, "BitDepth", 16.0, macros)))
    qshape = min(1.0, max(0.0, _mman(d, "QuantizerShape", 0.0, macros)))
    drive = _clamp((16.0 - bits) * 1.2 + qshape * 6.0, -12.0, 36.0, "Drive", notes, "{:+.1f} dB")
    dw_tag = "DryWet" if d.find("./DryWet") is not None else "DryWet"
    dw = _clamp(_mman(d, dw_tag, 1.0, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {"Drive": round(drive, 2), "Curve": 2, "Output": 0.0, "Mix": round(dw, 2), "Enable": 1}
    notes.append("Redux sample-rate reduction / bitcrushing approximated by Hypnomix Saturator (Hard Clip)")
    return [Plan("Hypnomix Saturator", v, _on(d))], f"Hard Clip, drive {drive:+.1f} dB, dry/wet {dw:.0f}%", notes


def drum_buss(d, macros=None):
    """Live Drum Buss -> ([Hypnomix Saturator, ACE Compressor (stereo)], summary, [notes])."""
    notes = []
    dev_on = _on(d)
    trim_db = _lin_to_db(_mman(d, "InputTrim", 1.0, macros), -36.0)
    drive_amt = min(1.0, max(0.0, _mman(d, "DriveAmount", 0.0, macros)))
    drive = _clamp(trim_db + drive_amt * 18.0, -12.0, 36.0, "Drive", notes, "{:+.1f} dB")
    curve = min(2, max(0, int(round(_mman(d, "DriveType", 0, macros)))))
    out = _clamp(_lin_to_db(_mman(d, "OutputGain", 1.0, macros), -36.0), -36.0, 12.0, "Output", notes, "{:+.1f} dB")
    dw = _clamp(_mman(d, "DryWet", 1.0, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    sat_v = {"Drive": round(drive, 2), "Curve": curve, "Output": round(out, 2), "Mix": round(dw, 2), "Enable": 1}
    comp_on = _on(d, "EnableCompression", False)
    comp_v = {
        "Threshold": -18.0, "Ratio": 4.0, "Attack": 10.0, "Release": 100.0,
        "Knee": 0.5, "Makeup": 2.0, "Mix": round(dw, 2), "Sidechain": 0, "Enable": 1,
    }
    if _mman(d, "BoomAmount", 0.0, macros) > 0.05:
        notes.append("Drum Buss sub-harmonic Boom generator is not carried")
    if abs(_mman(d, "TransientShaping", 0.0, macros)) > 0.05:
        notes.append("Drum Buss Transient Shaping is not carried")
    summary = f"{SAT_CURVE_NAMES[curve]}, drive {drive:+.1f} dB, dry/wet {dw:.0f}%" + (", comp on" if comp_on else "")
    return [Plan("Hypnomix Saturator", sat_v, dev_on), Plan("ACE Compressor (stereo)", comp_v, dev_on and comp_on)], summary, notes


def filter_delay(d, macros=None, tempo=None, is_return=False):
    """Live Filter Delay -> ([Plan], summary, [notes])."""
    notes = []
    taps = [k for k in (2, 1, 3) if _on(d, f"On{k}", True)]
    tap = taps[0] if taps else 1
    sync = _on(d, f"DelayTimeSwitch{tap}", True)
    v = {"Invert": 0, "Enable": 1}
    if sync:
        idx = min(max(int(round(_mman(d, f"BeatDelayEnum{tap}", 3, macros))), 0), len(DELAY_SYNC_STEPS) - 1)
        div, dot, div_lbl, _ = DELAY_SYNC_STEPS[idx]
        v["Sync BPM"], v["Divisor"], v["Dotted"] = 1, div, dot
        if tempo and tempo > 0:
            v["Time"] = round(min(8000.0, max(1.0, (4.0 / div) * (1.5 if dot else 1.0) * (60000.0 / float(tempo)))), 3)
        time_txt = f"synced {div_lbl}"
    else:
        ms = _clamp(_mman(d, f"DelayTime{tap}", 160.0, macros), 1.0, 8000.0, "Delay time", notes, "{:.1f} ms")
        v["Sync BPM"], v["Time"] = 0, round(ms, 3)
        time_txt = f"{v['Time']:.0f} ms"
    fb = _clamp(_mman(d, f"Feedback{tap}", 0.3, macros) * 100.0, 0.0, 100.0, "Feedback", notes, "{:.0f}%")
    tap_vol = max(0.0, _mman(d, f"Volume{tap}", 1.0, macros))
    dry_vol = max(0.0, _mman(d, "DryVolume", 1.0, macros))
    tot = max(dry_vol + tap_vol, 1e-6)
    dw = 100.0 if is_return else (round(100.0 * tap_vol / tot, 2) if taps else 0.0)
    out_db = _clamp(_lin_to_db(tot, -60.0), -60.0, 20.0, "Output Gain", notes, "{:+.1f} dB")
    v["Feedback"], v["Dry/Wet"], v["Output Gain"] = round(fb, 2), round(dw, 2), round(out_db, 2)
    if _on(d, f"FilterOn{tap}", False):
        fc = _mman(d, f"MidFreq{tap}", 1000.0, macros)
        bw = max(0.0, _mman(d, f"BandWidth{tap}", 3.0, macros))
        v["LPF"] = round(_clamp(fc * (2.0 ** (bw / 2.0)), 20.0, 20000.0, "Filter LPF", notes, "{:.0f} Hz"), 2)
    else:
        v["LPF"] = 20000.0
    if len(taps) > 1:
        notes.append(f"Filter Delay's {len(taps)} taps approximated by primary tap {tap} on ACE Delay")
    return [Plan("ACE Delay", v, _on(d))], f"{time_txt}, feedback {fb:.0f}%, dry/wet {dw:.0f}%", notes


def grain_delay(d, macros=None, tempo=None, is_return=False):
    """Live Grain Delay -> ([Plan], summary, [notes])."""
    notes = []
    sync = _on(d, "SyncMode", False)
    v = {"Invert": 0, "Output Gain": 0.0, "LPF": 20000.0, "Enable": 1}
    if sync:
        idx = min(max(int(round(_mman(d, "BeatDelayEnum", 2, macros))), 0), len(DELAY_SYNC_STEPS) - 1)
        div, dot, div_lbl, _ = DELAY_SYNC_STEPS[idx]
        v["Sync BPM"], v["Divisor"], v["Dotted"] = 1, div, dot
        if tempo and tempo > 0:
            v["Time"] = round(min(8000.0, max(1.0, (4.0 / div) * (1.5 if dot else 1.0) * (60000.0 / float(tempo)))), 3)
        time_txt = f"synced {div_lbl}"
    else:
        ms = _clamp(_mman(d, "MsDelay", 50.0, macros), 1.0, 8000.0, "Delay time", notes, "{:.1f} ms")
        v["Sync BPM"], v["Time"] = 0, round(ms, 3)
        time_txt = f"{v['Time']:.0f} ms"
    fb = _clamp(_mman(d, "Feedback", 0.3, macros) * 100.0, 0.0, 100.0, "Feedback", notes, "{:.0f}%")
    dw_raw = _mman(d, "NewDryWet", _mman(d, "DryWet", 0.5, macros), macros)
    dw = 100.0 if is_return else _clamp(dw_raw * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v["Feedback"], v["Dry/Wet"] = round(fb, 2), round(dw, 2)
    pitch = _mman(d, "Pitch", 0.0, macros)
    if abs(pitch) > 0.1 or _mman(d, "Spray", 0.0, macros) > 0.5:
        notes.append("Grain Delay's granular pitch/spray is not carried (ACE Delay plays clean echoes)")
    return [Plan("ACE Delay", v, _on(d))], f"{time_txt}, feedback {fb:.0f}%, dry/wet {dw:.0f}%", notes


def phaser_new(d, macros=None):
    """Live 11/12 Phaser-Flanger (PhaserNew) -> ([Plan], summary, [notes])."""
    notes = []
    mode_i = min(2, max(0, int(round(_mman(d, "Mode", 0, macros)))))
    ch_mode = 1 if mode_i == 2 else 0
    delay_s = _mman(d, "DoublerDelayTime", 0.03, macros) if mode_i == 2 else (
        _mman(d, "FlangerDelayTime", 0.005, macros) if mode_i == 1 else 0.005)
    delay_ms = _clamp(delay_s * 1000.0, 1.0, 30.0, "Delay", notes, "{:.1f} ms")
    rate = _clamp(_mman(d, "Modulation_Frequency", 0.5, macros), 0.0, 20.0, "Rate", notes, "{:.2f} Hz")
    amt = _clamp(_mman(d, "Modulation_Amount", 0.5, macros) * 100.0, 0.0, 100.0, "Amount", notes, "{:.0f}%")
    fb = _mman(d, "Feedback", 0.0, macros) * 100.0
    if _on(d, "InvertWet", False):
        fb = -fb
    fb = _clamp(fb, -95.0, 95.0, "Feedback", notes, "{:+.0f}%")
    width = _clamp(_mman(d, "Spread", 1.0, macros) * 100.0, 0.0, 200.0, "Width", notes, "{:.0f}%")
    warmth = _clamp(_mman(d, "Warmth", 0.0, macros) * 100.0, 0.0, 100.0, "Warmth", notes, "{:.0f}%")
    dw = _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {
        "Mode": ch_mode, "Delay": round(delay_ms, 2), "Rate": round(rate, 3), "Sync BPM": 0, "Sync Division": 4,
        "Amount": round(amt, 1), "Feedback": round(fb, 1), "Width": round(width, 1),
        "Warmth": round(warmth, 1), "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    lbl = {0: "Phaser", 1: "Flanger", 2: "Doubler"}[mode_i]
    notes.append(f"{lbl} approximated by HypnoMix Chorus")
    return [Plan("HypnoMix Chorus", v, _on(d))], f"{lbl}, rate {rate:.2f} Hz, dry/wet {dw:.0f}%", notes


def flanger_or_phaser(d, macros=None):
    """Legacy Live Flanger / Phaser -> ([Plan], summary, [notes])."""
    notes = []
    delay_ms = _clamp(_mman(d, "DelayTime", 5.0, macros), 1.0, 30.0, "Delay", notes, "{:.1f} ms")
    rate = _clamp(_mman(d, "LfoFrequency", _mman(d, "ModFreq", 0.5, macros), macros), 0.0, 20.0, "Rate", notes, "{:.2f} Hz")
    amt = _clamp(_mman(d, "LfoAmount", _mman(d, "ModAmount", 0.5, macros), macros) * 100.0, 0.0, 100.0, "Amount", notes, "{:.0f}%")
    fb = _clamp(_mman(d, "Feedback", 0.0, macros) * 100.0, -95.0, 95.0, "Feedback", notes, "{:+.0f}%")
    dw = _clamp(_mman(d, "DryWet", 0.5, macros) * 100.0, 0.0, 100.0, "Dry/Wet", notes, "{:.0f}%")
    v = {
        "Mode": 0, "Delay": round(delay_ms, 2), "Rate": round(rate, 3), "Sync BPM": 0, "Sync Division": 4,
        "Amount": round(amt, 1), "Feedback": round(fb, 1), "Width": 100.0, "Warmth": 0.0,
        "Dry/Wet": round(dw, 2), "Enable": 1,
    }
    notes.append(f"{d.tag} approximated by HypnoMix Chorus")
    return [Plan("HypnoMix Chorus", v, _on(d))], f"{d.tag}, rate {rate:.2f} Hz, dry/wet {dw:.0f}%", notes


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


def _plan_subdevice(sub, live_major, depth, macros, tempo=None, is_return=False, track_name=""):
    """Plan one device inside a rack or chain -> (plans, summary, notes) or (None, None, why)."""
    if sub.tag == "AudioEffectGroupDevice":
        return effect_rack(sub, live_major, depth + 1, macros, tempo=tempo, is_return=is_return)
    if sub.tag == "InstrumentGroupDevice":
        return instrument_rack(sub, live_major, depth + 1, macros, tempo=tempo)
    if sub.tag == "MxDeviceAudioEffect":
        return mx_audio_effect(sub, macros, track_name=track_name, is_return=is_return)
    if sub.tag == "Delay":
        return delay(sub, macros, tempo=tempo, is_return=is_return)
    if sub.tag == "Echo":
        return echo(sub, macros, tempo=tempo, is_return=is_return)
    if sub.tag == "FilterDelay":
        return filter_delay(sub, macros, tempo=tempo, is_return=is_return)
    if sub.tag == "GrainDelay":
        return grain_delay(sub, macros, tempo=tempo, is_return=is_return)
    if sub.tag == "Reverb":
        return reverb(sub, macros, is_return=is_return)
    if sub.tag == "Hybrid":
        return hybrid_reverb(sub, macros, is_return=is_return)
    if sub.tag in CARRIERS:
        _, fn = CARRIERS[sub.tag]
        return fn(sub, live_major, macros)
    return None, None, []


def instrument_rack(d, live_major=None, depth=0, outer_macros=None, tempo=None):
    """Live Instrument Rack (InstrumentGroupDevice): extract carried plug-ins and post-instrument audio FX
    from active InstrumentBranch chains."""
    if depth >= 3:
        return None, None, ["nested Instrument Rack is too deep to unpack safely"]
    from hypnomix.project.als2ardour import device_label
    macros = _rack_macros(d, outer_macros)
    sel = _mman(d, "ChainSelector", 0.0, macros)
    rack_on = _on(d)
    branches = d.findall("./Branches/InstrumentBranch")
    active = []
    for br in branches:
        g = _branch_gain(br, sel, macros)
        if g > 1e-4:
            devs = []
            for pth in ("./DeviceChain/MidiToAudioDeviceChain/Devices", "./DeviceChain/AudioToAudioDeviceChain/Devices"):
                el = br.find(pth)
                if el is not None:
                    devs.extend(list(el))
            active.append((g, devs))
    if not active:
        return None, None, []
    plans, summaries, notes = [], [], []
    # Unwrap active branch(es); for layered instruments, keep first active branch's FX or all non-conflicting FX
    for g, devs in active[:1]:
        for sub in devs:
            if sub.tag in ("DrumGroupDevice", "OriginalSimpler", "MultiSampler", "MidiPitcher", "MidiVelocity",
                           "Drift", "InstrumentVector", "Operator", "UltraAnalog", "Collision",
                           "StringStudio", "LoungeLizard", "InstrumentMeld", "InstrumentImpulse"):
                if sub.tag == "DrumGroupDevice":
                    dr_ps, dr_s, dr_ns = _drum_rack_return_plans(sub, live_major, tempo=tempo)
                    if dr_ps:
                        for p in dr_ps:
                            if not rack_on:
                                p.active = False
                        plans += dr_ps
                        summaries.append(dr_s)
                        notes += dr_ns
                continue
            if sub.tag in ("PluginDevice", "AuPluginDevice"):
                from hypnomix.project import als_plugins as AP
                p, s, ns = AP.plan(sub, ())
                if p is not None:
                    if not rack_on:
                        p.active = False
                    plans.append(p)
                    summaries.append(f"{device_label(sub)} -> {p.name}")
                    notes += ns
                continue
            ps, s, ns = _plan_subdevice(sub, live_major, depth, macros, tempo=tempo)
            if ps is None:
                continue
            for p in ps:
                if not rack_on:
                    p.active = False
            plans += ps
            summaries.append(f"{device_label(sub)} -> {' + '.join(p.name for p in ps)}")
            notes += ns
        if plans and abs(g - 1.0) > 0.005:
            g_db = _lin_to_db(g, -70.0)
            plans.append(_utility_gain_plan(g_db, rack_on, notes, "Rack chain gain"))
            summaries.append(f"chain gain {g_db:+.1f} dB")
    if not plans:
        return None, None, []
    return plans, "; ".join(summaries), notes


def _drum_rack_return_plans(dg, live_major=None, tempo=None):
    """Carry active internal ReturnBranches (Drum Buss / Saturator / Glue / Reverb / Delay) from a DrumGroupDevice."""
    if dg is None or not _on(dg):
        return [], "", []
    from hypnomix.project.als2ardour import device_label
    plans, summaries, notes = [], [], []
    for rbr in dg.findall("./ReturnBranches/ReturnBranch"):
        mx = rbr.find("./MixerDevice")
        if mx is not None and not _on(mx, "Speaker", True):
            continue
        vol = _mman(mx, "Volume", 1.0) if mx is not None else 1.0
        if vol <= 1e-4:
            continue
        devs = rbr.find("./DeviceChain/AudioToAudioDeviceChain/Devices")
        if devs is None:
            continue
        for sub in list(devs):
            if not _on(sub):
                continue
            ps, s, ns = _plan_subdevice(sub, live_major, 1, None, tempo=tempo, is_return=False)
            if not ps:
                continue
            blend = min(0.5, max(0.15, vol * 0.35))
            kept_ps = []
            for p in ps:
                if "Dry/Wet" in p.values:
                    if p.values["Dry/Wet"] > 75.0:
                        p.values["Dry/Wet"] = round(p.values["Dry/Wet"] * blend, 2)
                    kept_ps.append(p)
                elif "Mix" in p.values:
                    if p.values["Mix"] > 75.0:
                        p.values["Mix"] = round(p.values["Mix"] * blend, 2)
                    kept_ps.append(p)
                else:
                    notes.append(f"skipped wet-only Drum Rack return device {p.name} (no Mix port for serial approximation)")
            if kept_ps:
                plans.extend(kept_ps)
                summaries.append(f"rack return {device_label(sub)} -> {' + '.join(p.name for p in kept_ps)}")
            notes.extend(ns)
    return plans, "; ".join(summaries), notes


def effect_rack(d, live_major=None, depth=0, outer_macros=None, tempo=None, is_return=False):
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
        wet_used = False
        for sub in devs:
            sub_is_ret = bool(is_return and not wet_used and _is_wet_fx_device(sub))
            ps, s, ns = _plan_subdevice(sub, live_major, depth, macros, tempo=tempo, is_return=sub_is_ret)
            if ps is None:
                skipped.append(device_label(sub))
                continue
            if sub_is_ret and _on(sub):
                wet_used = True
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
            primary = next((x for x in wet_devs if (x.tag in ("Echo", "Delay", "Reverb", "FilterDelay", "GrainDelay", "Hybrid")
                                                    or _is_mx_reverb(x) or _is_mx_delay(x)) and _on(x)), None)
            if primary is None:
                return None, None, ["2-branch parallel Audio Effect Rack has no active Echo, Delay or Reverb to blend"]
            if primary.tag == "Echo":
                ps, _, ns = echo(primary, macros, tempo=tempo)
                dev_out = _mman(primary, "OutputGain", 1.0, macros)
                dev_dw = min(1.0, max(0.0, _mman(primary, "DryWet", 0.5, macros)))
            elif primary.tag == "Delay":
                ps, _, ns = delay(primary, macros, tempo=tempo)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, _mman(primary, "DryWet", 0.5, macros)))
            elif primary.tag == "FilterDelay":
                ps, _, ns = filter_delay(primary, macros, tempo=tempo)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, ps[0].values.get("Dry/Wet", 50.0) / 100.0))
            elif primary.tag == "GrainDelay":
                ps, _, ns = grain_delay(primary, macros, tempo=tempo)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, ps[0].values.get("Dry/Wet", 50.0) / 100.0))
            elif primary.tag == "Hybrid":
                ps, _, ns = hybrid_reverb(primary, macros)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, _mman(primary, "DryWet", 0.5, macros)))
            elif primary.tag == "MxDeviceAudioEffect":
                ps, _, ns = mx_audio_effect(primary, macros)
                dev_out = 1.0
                dev_dw = min(1.0, max(0.0, ps[0].values.get("Dry/Wet", 50.0) / 100.0))
            else:
                ps, _, ns = reverb(primary, macros)
                dev_out = 1.0
                dw_raw = _mman(primary, "DryWet", None, macros)
                if dw_raw is None:
                    dw_raw = _mman(primary, "MixDirect", 0.5, macros)
                dev_dw = min(1.0, max(0.0, dw_raw))
            pl = ps[0]
            pl.active = rack_on
            # Exact parallel-to-serial dry/wet + gain equivalence for a*dry + b*wet
            a = g_dry + g_wet * (1.0 - dev_dw) * dev_out
            b = g_wet * dev_dw * dev_out
            tot = max(a + b, 1e-6)
            eff_dw = 100.0 if is_return else round(100.0 * b / tot, 2)
            pl.values["Dry/Wet"] = eff_dw
            notes = list(ns)
            primary_plans = [pl] + list(ps[1:])
            for extra_p in primary_plans[1:]:
                extra_p.active = rack_on
            if pl.name == "ACE Delay":
                # Parallel dry+wet summing has uncorrelated wet energy; cap serial Output Gain at 0 dB
                # so dry vocals/drums are never unexpectedly boosted (+4 dB+) by serial flattening.
                out_db = _clamp(_lin_to_db(tot, -60.0), -60.0, 0.0, "Output Gain", notes, "{:+.1f} dB")
                pl.values["Output Gain"] = round(out_db, 2)
                summary = f"dry/wet rack via {device_label(primary)}, dry/wet {eff_dw:.0f}%, out {out_db:+.1f} dB"
            else:
                out_db = _lin_to_db(tot, -70.0)
                if abs(out_db) > 0.05:
                    primary_plans.append(_utility_gain_plan(out_db, rack_on, notes, "Rack output gain"))
                    summary = f"dry/wet rack via {device_label(primary)}, dry/wet {eff_dw:.0f}%, out {out_db:+.1f} dB"
                else:
                    summary = f"dry/wet rack via {device_label(primary)}, dry/wet {eff_dw:.0f}%"

            # Carry all supported other wet-chain devices in chain order, scaling mix by wet blend fraction
            wet_frac = g_wet / max(g_dry + g_wet, 1e-6)
            out_plans = []
            carried_others, uncarried = [], []
            for sub in wet_devs:
                if sub is primary:
                    out_plans.extend(primary_plans)
                    continue
                sub_ps, _, sub_ns = _plan_subdevice(sub, live_major, depth, macros, tempo=tempo)
                if sub_ps is None:
                    if _on(sub):
                        uncarried.append(device_label(sub))
                    continue
                sub_on = _on(sub)
                kept_sub = []
                for sp in sub_ps:
                    sp.active = sp.active and rack_on and sub_on
                    if "Dry/Wet" in sp.values:
                        sp.values["Dry/Wet"] = round(min(100.0, max(0.0, sp.values["Dry/Wet"] * wet_frac)), 2)
                        kept_sub.append(sp)
                    elif "Mix" in sp.values:
                        sp.values["Mix"] = round(min(100.0, max(0.0, sp.values["Mix"] * wet_frac)), 2)
                        kept_sub.append(sp)
                    else:
                        if sub_on:
                            uncarried.append(f"{device_label(sub)} ({sp.name}: no Mix port)")
                if kept_sub:
                    out_plans.extend(kept_sub)
                    carried_others.append(f"{device_label(sub)} -> {' + '.join(sp.name for sp in kept_sub)}")
                notes.extend(sub_ns)
            if carried_others:
                summary += "; wet chain: " + ", ".join(carried_others)
            if uncarried:
                notes.append("parallel rack approximated serially; uncarried wet-chain devices ("
                             + ", ".join(uncarried) + ")")
            else:
                notes.append("parallel dry/wet rack approximated serially")
            return out_plans, summary, notes

    return None, None, [f"it is a parallel Audio Effect Rack ({len(active_branches)} active chains): rebuild by hand"]


def _is_wet_fx_device(d, track_name=""):
    if d is None:
        return False
    if d.tag in ("Delay", "FilterDelay", "GrainDelay", "Echo", "Reverb", "Hybrid"):
        return True
    if d.tag == "MxDeviceAudioEffect":
        return _is_mx_reverb(d, track_name) or _is_mx_delay(d, track_name)
    return False


CARRIERS = {
    "Eq8": ("EQ Eight", lambda d, live, macros=None: eq8(d, macros)),
    "FilterEQ3": ("EQ Three", lambda d, live, macros=None: filter_eq3(d, macros)),
    "Compressor2": ("Compressor", lambda d, live, macros=None: compressor(d, macros)),
    "GlueCompressor": ("Glue Compressor", lambda d, live, macros=None: glue(d, macros)),
    "Saturator": ("Saturator", lambda d, live, macros=None: saturator(d, live, macros)),
    "Tube": ("Dynamic Tube", lambda d, live, macros=None: tube(d, macros)),
    "Overdrive": ("Overdrive", lambda d, live, macros=None: overdrive(d, macros)),
    "Pedal": ("Pedal", lambda d, live, macros=None: pedal(d, macros)),
    "Vinyl": ("Vinyl Distortion", lambda d, live, macros=None: vinyl(d, macros)),
    "Redux": ("Redux", lambda d, live, macros=None: redux(d, macros)),
    "Redux2": ("Redux", lambda d, live, macros=None: redux(d, macros)),
    "DrumBuss": ("Drum Buss", lambda d, live, macros=None: drum_buss(d, macros)),
    "Delay": ("Delay", lambda d, live, macros=None: delay(d, macros)),
    "FilterDelay": ("Filter Delay", lambda d, live, macros=None: filter_delay(d, macros)),
    "GrainDelay": ("Grain Delay", lambda d, live, macros=None: grain_delay(d, macros)),
    "Echo": ("Echo", lambda d, live, macros=None: echo(d, macros)),
    "Reverb": ("Reverb", lambda d, live, macros=None: reverb(d, macros)),
    "Hybrid": ("Hybrid Reverb", lambda d, live, macros=None: hybrid_reverb(d, macros)),
    "ChannelEq": ("Channel EQ", lambda d, live, macros=None: channel_eq(d, macros)),
    "Gate": ("Gate", lambda d, live, macros=None: gate(d, macros)),
    "MultibandDynamics": ("Multiband Dynamics", lambda d, live, macros=None: multiband(d, macros)),
    "AutoFilter": ("Auto Filter (legacy)", lambda d, live, macros=None: auto_filter(d, macros)),
    "AutoFilter2": ("Auto Filter", lambda d, live, macros=None: auto_filter2(d, macros)),
    "Chorus": ("Chorus (legacy)", lambda d, live, macros=None: chorus(d, macros)),
    "Chorus2": ("Chorus-Ensemble", lambda d, live, macros=None: chorus2(d, macros)),
    "PhaserNew": ("Phaser-Flanger", lambda d, live, macros=None: phaser_new(d, macros)),
    "Flanger": ("Flanger", lambda d, live, macros=None: flanger_or_phaser(d, macros)),
    "Phaser": ("Phaser", lambda d, live, macros=None: flanger_or_phaser(d, macros)),
    "AudioEffectGroupDevice": ("Audio Effect Rack", lambda d, live, macros=None: effect_rack(d, live, 0, macros)),
}
AUTOMATABLE = {
    "Eq8": ("GlobalGain", "Scale"),
    "FilterEQ3": ("GainLo", "GainMid", "GainHi", "FreqLo", "FreqHi"),
    "Compressor2": ("Threshold", "Ratio", "Attack", "Release", "Knee", "Gain", "DryWet", "AutoReleaseControlOnOff"),
    "GlueCompressor": ("Threshold", "Ratio", "Attack", "Release", "Range", "Makeup", "DryWet"),
    "Saturator": ("PreDrive", "PostDrive", "DryWet", "Type"),
    "Tube": ("PreDrive", "PostDrive", "DryWet", "Type"),
    "Overdrive": ("Drive", "DryWet"),
    "Pedal": ("Gain", "Output", "DryWet", "Type"),
    "Vinyl": ("Drive",),
    "Redux": ("BitDepth", "DryWet"),
    "Redux2": ("BitDepth", "DryWet"),
    "DrumBuss": ("DriveAmount", "OutputGain", "DryWet"),
    "Delay": ("DelayLine_TimeL", "DelayLine_SyncedSixteenthL", "Feedback", "DryWet", "Filter_Frequency"),
    "FilterDelay": ("Feedback1", "Feedback2", "Feedback3", "DryVolume"),
    "GrainDelay": ("MsDelay", "Feedback", "NewDryWet"),
    "Echo": ("Delay_TimeL", "Delay_SyncedDivisionL", "Feedback", "DryWet", "OutputGain", "Filter_LowPassFrequency"),
    "Reverb": ("PreDelay", "DecayTime", "RoomSize", "BandFreq", "MixDirect", "FreezeOn"),
    "Hybrid": ("PreDelay_Time", "Algorithm_Decay", "DryWet"),
    "ChannelEq": ("HighpassOn", "LowShelfGain", "MidGain", "MidFrequency", "HighShelfGain", "Gain"),
    "Gate": ("Threshold", "Attack", "Release"),
    "MultibandDynamics": ("SplitLowMid", "SplitMidHigh", "GlobalAmount", "GlobalTime", "OutputGain"),
    "AutoFilter": ("Cutoff", "Resonance", "Drive", "LfoAmount"),
    "AutoFilter2": ("Filter_Frequency", "Filter_Resonance", "Filter_Drive", "Lfo_Amount", "Envelope_Amount", "DryWet"),
    "Chorus": ("DelayTime1", "ModFreq", "ModAmount", "Feedback", "DryWet"),
    "Chorus2": ("Rate", "Amount", "Feedback", "Width", "Warmth", "DryWet"),
    "PhaserNew": ("Modulation_Frequency", "Modulation_Amount", "Feedback", "DryWet"),
    "Flanger": ("DelayTime", "LfoFrequency", "Feedback", "DryWet"),
    "Phaser": ("LfoFrequency", "Feedback", "DryWet"),
    "AudioEffectGroupDevice": ("ChainSelector", "MacroControls.0", "MacroControls.1", "MacroControls.2",
                               "MacroControls.3", "MacroControls.4", "MacroControls.5", "MacroControls.6",
                               "MacroControls.7"),
    "InstrumentGroupDevice": ("ChainSelector", "MacroControls.0", "MacroControls.1", "MacroControls.2",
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


def chain(track_el, live_major=None, automated=(), tempo=None):
    """A Live track's device chain -> (plans in chain order, report entries). Each entry is a dict: label (the
    device's name in the set), carried (bool), to (the plug-in(s)), summary, notes."""
    from hypnomix.project.als2ardour import device_label
    devs = track_el.find("./DeviceChain/DeviceChain/Devices") if track_el is not None else None
    is_return = bool(track_el is not None and track_el.tag == "ReturnTrack")
    track_name = _v(track_el, "./Name/EffectiveName", "") or ""
    return_wet_applied = False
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
        dev_is_ret = bool(is_return and not return_wet_applied)
        if d.tag == "InstrumentGroupDevice":
            ps, summary, notes = instrument_rack(d, live_major, tempo=tempo)
            if ps is None:
                entries.append(dict(label=label, carried=False, to="", summary="", notes=[]))
                continue
        elif d.tag == "DrumGroupDevice":
            ps, summary, notes = _drum_rack_return_plans(d, live_major, tempo=tempo)
            if not ps:
                entries.append(dict(label=label, carried=False, to="", summary="", notes=[], tag="DrumGroupDevice"))
                continue
        elif d.tag == "MxDeviceAudioEffect":
            if not (_is_mx_reverb(d, track_name) or _is_mx_delay(d, track_name)):
                entries.append(dict(label=label, carried=False, to="", summary="", notes=[]))
                continue
            ps, summary, notes = mx_audio_effect(d, track_name=track_name, is_return=dev_is_ret)
            if ps and _on(d) and dev_is_ret:
                return_wet_applied = True
        elif d.tag == "AudioEffectGroupDevice":
            ps, summary, notes = effect_rack(d, live_major, 0, None, tempo=tempo, is_return=dev_is_ret)
            if ps and _on(d) and dev_is_ret:
                return_wet_applied = True
        elif d.tag in ("Delay", "FilterDelay", "GrainDelay", "Echo", "Reverb", "Hybrid"):
            ps, summary, notes = _plan_subdevice(d, live_major, 0, None, tempo=tempo, is_return=dev_is_ret, track_name=track_name)
            if ps and _on(d) and dev_is_ret:
                return_wet_applied = True
        elif d.tag not in CARRIERS:
            entries.append(dict(label=label, carried=False, to="", summary="", notes=[]))
            continue
        else:
            _, fn = CARRIERS[d.tag]
            ps, summary, notes = fn(d, live_major)
        if ps is None:
            entries.append(dict(label=label, carried=False, to="", summary="", notes=notes, why=True))
            continue
        auto = [p for p in AUTOMATABLE.get(d.tag, ()) if _aid(d, p) in automated]
        if d.tag == "Eq8":
            for i in range(8):
                for p in ("Freq", "Gain", "Q", "IsOn"):
                    if _aid(d.find(f"./Bands.{i}/ParameterA"), p) in automated:
                        auto.append(f"band {i + 1} {p}")
        if _aid(d, "On") in automated:
            auto.append("On")
        if auto:
            notes = notes + [f"its automation ({', '.join(auto)}) is not carried: the plug-in is set to the "
                             "lane's average over the song, not to the knob's own setting"]
        if not _on(d):
            notes = ["switched off in Live: carried switched off"] + notes
        plans += ps
        new = sorted({k for p in ps for k in p.uses_new})
        if new:
            notes = notes + ["needs a HypnoMix Studio whose plug-in has " + ", ".join(new) + " (an older one ignores them)"]
        entries.append(dict(label=label, carried=True, to=" + ".join(p.name for p in ps), summary=summary, notes=notes, tag=d.tag))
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
        val = 0 if (name == "Enable" and not plan.active) else plan.values.get(name, dflt)
        val = min(hi, max(lo, float(val)))
        txt = str(int(round(val))) if toggle or float(val).is_integer() else f"{val:.6g}"
        ET.SubElement(lv2, "Port", {"symbol": sym, "value": txt})
        rows.append((idx, sym, name, txt, toggle))
    for idx, sym, name, txt, toggle in rows:
        ET.SubElement(p, "Controllable", {"name": name, "id": str(ids()), "flags": "Toggle" if toggle else "",
                                          "value": txt, "parameter": str(idx), "symbol": sym})
    return p
