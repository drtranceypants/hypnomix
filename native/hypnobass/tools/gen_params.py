#!/usr/bin/env python3
"""
HypnoBass v2 Single-Source Parameter Registry Generator.
Emits:
  - native/hypnobass/src/hb_params_gen.h  (C enum, metadata table, value_to_text formatter)
  - native/hypnobass/ui/params_gen.js     (1:1 JS param map + metadata for Web & WKWebView)
"""
import json, os

# Stable numeric IDs — NEVER reuse or reorder an existing ID; append new IDs at the end.
# Macros & Performance controls come first so Ableton Push / DAW auto-populate banks are ergonomic.
PARAMS = [
    # id, key, c_enum, name, min, max, def, stepped, unit, labels
    (0,  "macro.1",         "HB_P_MACRO1",         "Macro 1 (Wobble)",   0, 1, 0.5, 0, "%", None),
    (1,  "macro.2",         "HB_P_MACRO2",         "Macro 2 (Growl)",    0, 1, 0.5, 0, "%", None),
    (2,  "macro.3",         "HB_P_MACRO3",         "Macro 3 (Space)",    0, 1, 0.2, 0, "%", None),
    (3,  "macro.4",         "HB_P_MACRO4",         "Macro 4 (Grit)",     0, 1, 0.4, 0, "%", None),
    (4,  "mpe.profile",     "HB_P_MPE_PROFILE",    "MPE Profile",        0, 3, 0,   1, "",  ["Push 3 (5D)", "LUMI Keys (4D)", "Seaboard (5D)", "Standard MIDI"]),
    (5,  "mpe.sub_lock",    "HB_P_SUB_PITCH_LOCK", "Sub Pitch Lock",     0, 1, 1,   1, "",  ["Off", "On"]),
    (6,  "mpe.glide_range", "HB_P_GLIDE_RANGE",    "MPE Glide Range",    2, 48, 48, 1, "st", None),
    (7,  "mpe.slide_fb",    "HB_P_SLIDE_FALLBACK", "4D Slide Fallback",  0, 4, 0,   1, "",  ["Auto", "Off", "Press", "Strike", "Hybrid"]),
    (8,  "voice.mode",      "HB_P_VOICE_MODE",     "Voice Mode",         0, 2, 0,   1, "",  ["Poly", "Mono", "Legato"]),
    (9,  "voice.glide_ms",  "HB_P_PORTA_MS",       "Portamento",         0, 400, 35, 0, "ms", None),
    # Oscillator 1
    (10, "osc1.wt",         "HB_P_OSC1_WT",        "Osc1 Wavetable",     0, 15, 1,  1, "",  [
        "Basic Morph", "Vocal Formant", "Metal Cluster", "Digital Fold",
        "Square Four", "Vowel AEIOU", "Acid Saw", "Reese Wall",
        "Supersaw", "Glass FM", "Chainsaw", "Open Comb",
        "Pulse Width", "Organ Draw", "Sub Harmonic", "Prism Noise"
    ]),
    (11, "osc1.pos",        "HB_P_OSC1_POS",       "Osc1 WT Pos",        0, 1, 0.35, 0, "%", None),
    (12, "osc1.oct",        "HB_P_OSC1_OCT",       "Osc1 Octave",       -2, 2, -1,   1, "oct", None),
    (13, "osc1.uni",        "HB_P_OSC1_UNISON",    "Osc1 Unison",        1, 7, 3,    1, "v", None),
    (14, "osc1.detune",     "HB_P_OSC1_DETUNE",    "Osc1 Detune",        0, 1, 0.22, 0, "%", None),
    (15, "osc1.warp_mode",  "HB_P_OSC1_WARP_MODE", "Osc1 Warp Mode",     0, 8, 1,    1, "",  ["Off", "FM (Osc2)", "Bend +-", "Win Sync", "PWM", "Wavefold", "Mirror", "Ring Mod", "Formant Shift"]),
    (16, "osc1.warp_amt",   "HB_P_OSC1_WARP_AMT",  "Osc1 Warp Amt",      0, 1, 0.42, 0, "%", None),
    (17, "osc1.level",      "HB_P_OSC1_LEVEL",     "Osc1 Level",         0, 1, 0.85, 0, "%", None),
    # Oscillator 2 (FM / Layer)
    (18, "osc2.wave",       "HB_P_OSC2_WAVE",      "Osc2 Wave",          0, 4, 0,    1, "",  ["Sine", "Triangle", "Saw", "Square", "Formant"]),
    (19, "osc2.ratio",      "HB_P_OSC2_RATIO",     "Osc2 FM Ratio",      0.5, 8.0, 2.0, 0, "x", None),
    (20, "osc2.fb",         "HB_P_OSC2_FB",        "Osc2 Feedback",      0, 1, 0.15, 0, "%", None),
    (21, "osc2.level",      "HB_P_OSC2_LEVEL",     "Osc2 Level",         0, 1, 0.0,  0, "%", None),
    # Sub & Noise
    (22, "sub.level",       "HB_P_SUB_LEVEL",      "Sub Level",          0, 1, 0.72, 0, "%", None),
    (23, "sub.oct",         "HB_P_SUB_OCT",        "Sub Octave",        -2, 0, -1,   1, "oct", None),
    (24, "sub.direct",      "HB_P_SUB_DIRECT",     "Safe Bass Direct",   0, 1, 1,    1, "",  ["FX Bus", "Direct Clean"]),
    (25, "noise.level",     "HB_P_NOISE_LEVEL",    "Noise Level",        0, 1, 0.06, 0, "%", None),
    # Filter
    (26, "flt.type",        "HB_P_FLT_TYPE",       "Filter Type",        0, 7, 0,    1, "",  [
        "Ladder LP24", "Acid Diode", "Scream LP", "Bandpass 24",
        "Comb+", "Comb-", "Formant 5B", "Double Notch"
    ]),
    (27, "flt.cutoff",      "HB_P_FLT_CUTOFF",     "Filter Cutoff",     20, 18000, 650, 0, "Hz", None),
    (28, "flt.res",         "HB_P_FLT_RES",        "Filter Resonance",   0, 0.96, 0.38, 0, "%", None),
    (29, "flt.drive",       "HB_P_FLT_DRIVE",      "Filter Drive",       0, 1, 0.35, 0, "%", None),
    (30, "flt.keytrack",    "HB_P_FLT_KEYTRACK",   "Filter Keytrack",    0, 1, 0.5,  0, "%", None),
    (31, "flt.env_amt",     "HB_P_FLT_ENV_AMT",    "Filter Env Amt",    -1, 1, 0.25, 0, "%", None),
    # Envelopes & Pitch Gun Env
    (32, "env1.atk",        "HB_P_AMP_ATK",        "Amp Attack",      0.001, 2.0, 0.004, 0, "s", None),
    (33, "env1.dec",        "HB_P_AMP_DEC",        "Amp Decay",       0.01,  4.0, 0.35,  0, "s", None),
    (34, "env1.sus",        "HB_P_AMP_SUS",        "Amp Sustain",     0.0,   1.0, 0.85,  0, "%", None),
    (35, "env1.rel",        "HB_P_AMP_REL",        "Amp Release",     0.005, 4.0, 0.12,  0, "s", None),
    (36, "env2.dec",        "HB_P_FLT_ENV_DEC",    "Filter Env Decay", 0.01, 2.0, 0.22,  0, "s", None),
    (37, "env3.pitch_amt",  "HB_P_PITCH_ENV_AMT",  "Pitch Env Amt",    -24,  36,  0,     0, "st", None),
    (38, "env3.pitch_dec",  "HB_P_PITCH_ENV_DEC",  "Pitch Env Decay",  0.01, 0.5, 0.045, 0, "s", None),
    # Wobble LFO 1 + Rate Sequencer
    (39, "lfo1.shape",      "HB_P_LFO1_SHAPE",     "LFO1 Shape",         0, 5, 1,    1, "",  ["Sine", "Sharkfin", "Saw Down", "Riddim Pluck", "Step 4", "Smooth Rand"]),
    (40, "lfo1.div",        "HB_P_LFO1_DIV",       "LFO1 Rate",          0, 7, 3,    1, "",  ["1/1", "1/2", "1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"]),
    (41, "lfo1.sync_mode",  "HB_P_LFO1_SYNC",      "LFO1 Sync",          0, 1, 1,    1, "",  ["Retrig", "Beat Lock"]),
    (42, "lfo1.rate_seq",   "HB_P_LFO1_RATESEQ",   "Wobble Rate Seq",    0, 4, 0,    1, "",  ["Off", "Ladder 4-16", "Triplet Switch", "Halftime Drag", "Accelerando"]),
    (43, "lfo1.to_cut",     "HB_P_LFO1_TO_CUTOFF", "LFO1 -> Cutoff",    -1, 1, 0.55, 0, "%", None),
    (44, "lfo1.to_wt",      "HB_P_LFO1_TO_WTPOS",  "LFO1 -> WT Pos",    -1, 1, 0.45, 0, "%", None),
    (45, "lfo1.to_warp",    "HB_P_LFO1_TO_WARP",   "LFO1 -> Warp",      -1, 1, 0.35, 0, "%", None),
    (46, "lfo1.to_amp",     "HB_P_LFO1_TO_AMP",    "LFO1 -> Amp",        0, 1, 0.25, 0, "%", None),
    # MPE 5D Routes
    (47, "mpe.press_cut",   "HB_P_PRESS_TO_CUTOFF","Press -> Cutoff",   -1, 1, 0.45, 0, "%", None),
    (48, "mpe.press_warp",  "HB_P_PRESS_TO_WARP",  "Press -> Warp",     -1, 1, 0.50, 0, "%", None),
    (49, "mpe.press_rate",  "HB_P_PRESS_TO_LFORATE","Press -> Rate",     0, 1, 0.0,  0, "%", None),
    (50, "mpe.slide_wt",    "HB_P_SLIDE_TO_WTPOS", "Slide -> WT Pos",   -1, 1, 0.65, 0, "%", None),
    (51, "mpe.slide_cut",   "HB_P_SLIDE_TO_CUTOFF","Slide -> Cutoff",   -1, 1, 0.40, 0, "%", None),
    # FX Rack
    (52, "fx.dist_mode",    "HB_P_DIST_MODE",      "Distortion Mode",    0, 5, 2,    1, "",  ["Soft Tanh", "Hard Clip", "Asym Tube", "Diode", "Sine Fold", "Bit+SR Crush"]),
    (53, "fx.dist_drive",   "HB_P_DIST_DRIVE",     "Distortion Drive",   0, 1, 0.45, 0, "%", None),
    (54, "fx.disp_freq",    "HB_P_DISPERSER_FREQ", "Disperser Freq",    40, 6000, 380, 0, "Hz", None),
    (55, "fx.disp_amt",     "HB_P_DISPERSER_AMT",  "Disperser Stages",   0, 1, 0.35, 0, "%", None),
    (56, "fx.disp_pinch",   "HB_P_DISPERSER_Q",    "Disperser Pinch Q",  0.5, 6.0, 2.0, 0, "Q", None),
    (57, "fx.ott_depth",    "HB_P_OTT_DEPTH",      "OTT Depth",          0, 1, 0.55, 0, "%", None),
    (58, "fx.ott_time",     "HB_P_OTT_TIME",       "OTT Time",           0, 1, 0.35, 0, "%", None),
    (59, "fx.colour_wet",   "HB_P_COLOUR_WET",     "Colour Resonator",   0, 1, 0.0,  0, "%", None),
    (60, "fx.colour_root",  "HB_P_COLOUR_ROOT",    "Colour Root",        0, 11, 5,   1, "",  ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"]),
    (61, "fx.colour_chord", "HB_P_COLOUR_CHORD",   "Colour Chord",       0, 5, 0,    1, "",  ["Min9", "Maj9", "Sus4", "Power5", "Min11", "Dim7"]),
    (62, "fx.colour_follow","HB_P_COLOUR_FOLLOW",  "Colour Follow",      0, 1, 1,    1, "",  ["Fixed Root", "Follow Note"]),
    (63, "fx.dim_mix",      "HB_P_DIM_MIX",        "Stereo Width",       0, 1, 0.22, 0, "%", None),
    # Drums, Riser & Auto-Mode Conductor
    (64, "drum.play",       "HB_P_DRUM_PLAY",      "Drum Loop Play",     0, 1, 0,    1, "",  ["Stop", "Play"]),
    (65, "drum.genre",      "HB_P_DRUM_GENRE",     "Drum Vibe Kit",      0, 16, 1,   1, "",  [
        "Deep 140", "2011 Brostep", "Trench Riddim", "Tearout War",
        "Colour Bass", "Future Riddim", "Melodic Anthem", "Space Bass",
        "Neuro Halftime", "Jump-Up DnB", "Festival Trap", "Cyberpunk Mid",
        "Bass House", "UKG 2-Step", "Deathstep", "Psy-Hybrid", "HypnoComb 145"
    ]),
    (66, "drum.swing",      "HB_P_DRUM_SWING",     "Drum Swing",         0, 1, 0.0,  0, "%", None),
    (67, "drum.level",      "HB_P_DRUM_LEVEL",     "Drum Level",         0, 1, 0.78, 0, "%", None),
    (68, "synth.level",     "HB_P_SYNTH_LEVEL",    "Synth Level",        0, 1, 0.85, 0, "%", None),
    (69, "drum.sc_duck",    "HB_P_SC_DUCK",        "Sidechain Duck",     0, 1, 0.65, 0, "%", None),
    (70, "riser.trig",      "HB_P_RISER_TRIG",     "Riser Trigger",      0, 1, 0,    1, "",  ["Idle", "Build"]),
    (71, "riser.bars",      "HB_P_RISER_BARS",     "Riser Length",       0, 2, 1,    1, "",  ["2 Bars", "4 Bars", "8 Bars"]),
    (72, "auto.on",         "HB_P_AUTO_ON",        "Auto Conductor",     0, 1, 0,    1, "",  ["Off", "On"]),
    (73, "auto.vibe",       "HB_P_AUTO_VIBE",      "Auto Vibe",          0, 16, 1,   1, "",  [
        "Deep 140", "2011 Brostep", "Trench Riddim", "Tearout War",
        "Colour Bass", "Future Riddim", "Melodic Anthem", "Space Bass",
        "Neuro Halftime", "Jump-Up DnB", "Festival Trap", "Cyberpunk Mid",
        "Bass House", "UKG 2-Step", "Deathstep", "Psy-Hybrid", "HypnoComb 145"
    ]),
    (74, "auto.section",    "HB_P_AUTO_SECTION",   "Auto Section",      -1, 5, -1,   1, "",  ["Auto", "Intro", "Build", "Drop A", "Switch-Up", "Breakdown"]),
    (75, "auto.energy",     "HB_P_AUTO_ENERGY",    "Conductor Energy",  -1, 1, 0.0,  0, "%", None),
    # Narrow DJ FX Strip (The Hypnotizer)
    (76, "dj.pitch",        "HB_P_DJ_PITCH",       "DJ Key Shift",     -12, 12, 0,   1, "st", None),
    (77, "dj.drive",        "HB_P_DJ_DRIVE",       "DJ Drive",           0, 1, 0,    0, "%", None),
    (78, "dj.filter",       "HB_P_DJ_FILTER",      "DJ Filter",         -1, 1, 0,    0, "%", None),
    (79, "dj.k4_mode",      "HB_P_DJ_K4_MODE",     "DJ Knob4 Mode",      0, 2, 1,    1, "",  ["Stutter", "Dubstep", "Pump"]),
    (80, "dj.k4_amt",       "HB_P_DJ_K4_AMT",      "DJ Knob4 Amt",       0, 1, 0,    0, "%", None),
    (81, "dj.echo",         "HB_P_DJ_ECHO",        "DJ Echo",            0, 1, 0,    0, "%", None),
    (82, "dj.wash",         "HB_P_DJ_WASH",        "DJ Wash",            0, 1, 0,    0, "%", None),
    (83, "dj.auto",         "HB_P_DJ_AUTO",        "DJ Auto Sweep",      0, 1, 0,    1, "",  ["Off", "On"]),
    # HypnoComb Engine (Stacked All-Pass-in-Comb Phaser + Hilbert Stretch Frequency Shifter)
    (84, "fx.hc_mix",       "HB_P_HC_MIX",         "HypnoComb Mix",      0, 1, 0.0,  0, "%", None),
    (85, "fx.hc_stack",     "HB_P_HC_STACK",       "HypnoComb Stack",    0, 2, 1,    1, "",  ["x1", "x2", "x4"]),
    (86, "fx.hc_stretch",   "HB_P_HC_STRETCH",     "HypnoComb Stretch", -250, 250, 0.0, 0, "Hz", None),
    (87, "fx.hc_delay",     "HB_P_HC_DELAY",       "HypnoComb Delay",   0.3, 25.0, 4.2, 0, "ms", None),
    (88, "fx.hc_phase",     "HB_P_HC_PHASE",       "HypnoComb Phase",    0, 1, 0.35, 0, "%", None),
    (89, "fx.hc_width",     "HB_P_HC_WIDTH",       "HypnoComb Width",    2, 24, 16,  1, "x", None),
    (90, "fx.hc_fb",        "HB_P_HC_FB",          "HypnoComb Feedback",-0.92, 0.92, 0.72, 0, "%", None),
    (91, "fx.hc_rate",      "HB_P_HC_RATE",        "HypnoComb Rate",     0, 12.0, 0.0, 0, "Hz", None),
    (92, "fx.hc_lfo_amt",   "HB_P_HC_LFO_AMT",     "HypnoComb LFO Amt", -1, 1, 0.65, 0, "%", None),
    # Push 3 Bank 1 Macros 5..8 (completing the 8-Encoder Ableton Push 3 Live Dubstep Bank)
    (93, "macro.5",         "HB_P_MACRO5",         "Macro 5 (Wobble Rate)", 0, 1, 0.5, 0, "%", None),
    (94, "macro.6",         "HB_P_MACRO6",         "Macro 6 (Vowel/Flt2)",  0, 1, 0.5, 0, "%", None),
    (95, "macro.7",         "HB_P_MACRO7",         "Macro 7 (Metal/Comb)",  0, 1, 0.0, 0, "%", None),
    (96, "macro.8",         "HB_P_MACRO8",         "Macro 8 (Drop/OTT)",    0, 1, 0.5, 0, "%", None),
    # Dubstep Mode Core Engine (Dual Filter, MSEG Wobble Curves, LFO 2, Multiband Dist, Bode Shift, Riddim Room, MIDI Auto-Express)
    (97,  "dub.mode",       "HB_P_DUB_MODE",       "Dubstep Mode",          0, 7, 0,    1, "",  [
        "Off", "Brostep Growl", "Trench Riddim", "Tearout Gun",
        "Colour Bass", "Neuro Reese", "Deep 140", "Live Morph"
    ]),
    (98,  "dub.feel_lock",  "HB_P_DUB_FEEL",       "Wobble Feel Lock",      0, 3, 0,    1, "",  ["Straight", "Triplet", "Dotted", "All (Mixed)"]),
    (99,  "dub.mseg_shape", "HB_P_DUB_MSEG",       "Wobble Curve",          0, 9, 0,    1, "",  [
        "Legacy LFO", "Yoi Scoop", "Riddim Pluck", "Tearout Gun", "Wub Swell",
        "Double Bounce", "Triplet Stutter", "Talking Growl", "Machine Chop", "Sub Pulse"
    ]),
    (100, "dub.lfo2_div",   "HB_P_LFO2_DIV",       "LFO2 Rate",             0, 7, 2,    1, "",  ["1/1", "1/2", "1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"]),
    (101, "dub.lfo2_amt",   "HB_P_LFO2_AMT",       "LFO2 -> Formant/Warp", -1, 1, 0.0,  0, "%", None),
    (102, "dub.flt2_type",  "HB_P_FLT2_TYPE",      "Post-Dist Filter 2",    0, 6, 0,    1, "",  [
        "Off", "Vowel Talkbox", "Peak Growl", "Comb+ Metal", "Comb- Open", "Notch Pair", "Acid HP"
    ]),
    (103, "dub.flt2_cutoff","HB_P_FLT2_CUTOFF",    "Filter 2 Cutoff",      60, 14000, 1100, 0, "Hz", None),
    (104, "dub.flt2_res",   "HB_P_FLT2_RES",       "Filter 2 Res",          0, 0.95, 0.55, 0, "%", None),
    (105, "dub.mb_dist",    "HB_P_MB_DIST",        "Multiband Dist",        0, 1, 0.0,  0, "%", None),
    (106, "dub.yoi_crush",  "HB_P_YOI_CRUSH",      "Yoi SR Crush",          0, 1, 0.0,  0, "%", None),
    (107, "dub.freq_shift", "HB_P_FREQ_SHIFT",     "Bode Freq Shift",    -400, 400, 0.0, 0, "Hz", None),
    (108, "dub.riddim_room","HB_P_RIDDIM_ROOM",    "Riddim Metal Room",     0, 1, 0.0,  0, "%", None),
    (109, "dub.sub_drive",  "HB_P_SUB_DRIVE",      "Sub Warm Drive",        0, 1, 0.0,  0, "%", None),
    (110, "dub.midi_auto",  "HB_P_MIDI_AUTO",      "MIDI Auto-Express",     0, 1, 0,    1, "",  ["Off", "On"]),
    (111, "dub.push_cc",    "HB_P_PUSH_CC_MAP",    "Push 3 CC 71-78",       0, 1, 1,    1, "",  ["Off", "On"]),
    # DJ Mode Dubstep Audio FX Engine (shared with The Hypnotizer core)
    (112, "dj.dub_style",   "HB_P_DJ_DUB_STYLE",   "DJ Dub Style",          0, 5, 0,    1, "",  [
        "Classic LP", "Vowel Yoi", "Riddim Comb", "Tearout Shift", "Neuro Notch", "Colour Chord"
    ]),
    (113, "dj.dub_shape",   "HB_P_DJ_DUB_SHAPE",   "DJ Dub Curve",          0, 5, 0,    1, "",  [
        "Sine", "Sharkfin", "Yoi Scoop", "Riddim Pluck", "Tearout Gun", "Saw Down"
    ]),
    (114, "dj.dub_feel",    "HB_P_DJ_DUB_FEEL",    "DJ Dub Feel",           0, 3, 0,    1, "",  ["Straight", "Triplet", "Dotted", "All"]),
    (115, "dj.dub_rate",    "HB_P_DJ_DUB_RATE",    "DJ Dub Rate",           0, 7, 3,    1, "",  ["1/1", "1/2", "1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"]),
    (116, "dj.dub_disp",    "HB_P_DJ_DUB_DISP",    "DJ Dub Disperser",      0, 1, 0.0,  0, "%", None),
    (117, "dj.dub_ott",     "HB_P_DJ_DUB_OTT",     "DJ Dub OTT",            0, 1, 0.0,  0, "%", None),
    (118, "dj.dub_metal",   "HB_P_DJ_DUB_METAL",   "DJ Dub Metal",          0, 1, 0.0,  0, "%", None),
    (119, "dj.dub_target",  "HB_P_DJ_DUB_TARGET",  "DJ Dub Target",         0, 3, 0,    1, "",  ["Full Mix", "Bass+Drums", "Bass Only", "No Vocals"]),
]

def gen_c_header(path):
    lines = [
        "/* AUTO-GENERATED by tools/gen_params.py — DO NOT EDIT BY HAND */",
        "#ifndef HB_PARAMS_GEN_H",
        "#define HB_PARAMS_GEN_H",
        "#include <stdio.h>",
        "#include <math.h>",
        "",
        "enum {"
    ]
    for pid, key, c_enum, *_ in PARAMS:
        lines.append(f"  {c_enum} = {pid},")
    lines.append(f"  HB_NUM_PARAMS = {len(PARAMS)}")
    lines.append("};")
    lines.append("")
    lines.append("typedef struct { int id; const char *key; const char *name; float min, max, def; int stepped; const char *unit; } hb_param_info;")
    lines.append(f"static const hb_param_info hb_param_table[HB_NUM_PARAMS] = {{")
    for pid, key, c_enum, name, mn, mx, df, stp, unit, labels in PARAMS:
        lines.append(f'  {{{pid}, "{key}", "{name}", {float(mn)}f, {float(mx)}f, {float(df)}f, {stp}, "{unit}"}},')
    lines.append("};")
    lines.append("")
    lines.append("static inline void hb_param_format(int id, double v, char *out, int n) {")
    lines.append("  switch (id) {")
    for pid, key, c_enum, name, mn, mx, df, stp, unit, labels in PARAMS:
        if labels:
            arr = ", ".join(f'"{lbl}"' for lbl in labels)
            lines.append(f"    case {pid}: {{ static const char *L[] = {{{arr}}}; int idx = (int)floor(v - ({mn}) + 0.5); if (idx < 0) idx = 0; if (idx >= {len(labels)}) idx = {len(labels)-1}; snprintf(out, (size_t)n, \"%s\", L[idx]); return; }}")
    lines.append("    default: break;")
    lines.append("  }")
    lines.append("  if (id >= 0 && id < HB_NUM_PARAMS && hb_param_table[id].unit[0])")
    lines.append('    snprintf(out, (size_t)n, "%.2f %s", v, hb_param_table[id].unit);')
    lines.append("  else")
    lines.append('    snprintf(out, (size_t)n, "%.2f", v);')
    lines.append("}")
    lines.append("#endif /* HB_PARAMS_GEN_H */")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")

def gen_js(path):
    by_key = {key: pid for pid, key, *_ in PARAMS}
    defs = {key: df for pid, key, _, _, _, _, df, *_ in PARAMS}
    meta = [
        {"id": pid, "key": key, "name": name, "min": mn, "max": mx, "def": df, "stepped": bool(stp), "unit": unit, "labels": labels}
        for pid, key, _, name, mn, mx, df, stp, unit, labels in PARAMS
    ]
    out = [
        "// AUTO-GENERATED by tools/gen_params.py — DO NOT EDIT BY HAND",
        f"export const HB_PARAM_IDS = {json.dumps(by_key, indent=2)};",
        f"export const HB_PARAM_DEFAULTS = {json.dumps(defs, indent=2)};",
        f"export const HB_PARAM_META = {json.dumps(meta, indent=2)};",
    ]
    with open(path, "w") as f:
        f.write("\n".join(out) + "\n")

if __name__ == "__main__":
    os.makedirs("native/hypnobass/src", exist_ok=True)
    os.makedirs("native/hypnobass/ui", exist_ok=True)
    gen_c_header("native/hypnobass/src/hb_params_gen.h")
    gen_js("native/hypnobass/ui/params_gen.js")
    print(f"Generated {len(PARAMS)} parameters -> hb_params_gen.h & params_gen.js")
