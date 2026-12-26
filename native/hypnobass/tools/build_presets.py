#!/usr/bin/env python3
"""
HypnoBass v2 Hierarchical Preset Compiler ("Presets Within Presets Within Presets").
L0 ATOMS (osc, filter, fxchain, riser, automation, mpe)
 -> L1 SYNTH PRESETS (clean-named, trademark-free presets; the build prints how many)
 -> L2 VIBE SCENES (Auto-Mode Conductor scenes with A/B/Sub/Lead/Atmos slots + drums + riser + automation)
Outputs: native/hypnobass/presets/dist/hb_presets.js & hb_presets.json
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
import gen_params

DEFAULTS = {k: df for _, k, _, _, _, _, df, *_ in gen_params.PARAMS}

# ---- L0 ATOMS ----
ATOMS = {
  "osc": {
    "sub-pure":       {"osc1.wt": 0,  "osc1.pos": 0.05, "osc1.uni": 1, "osc1.detune": 0.0,  "osc1.warp_mode": 0, "osc1.warp_amt": 0.0,  "sub.level": 0.90},
    "reese-pair":     {"osc1.wt": 7,  "osc1.pos": 0.48, "osc1.uni": 5, "osc1.detune": 0.28, "osc1.warp_mode": 3, "osc1.warp_amt": 0.18, "sub.level": 0.72},
    "fm-2op-vowel":   {"osc1.wt": 1,  "osc1.pos": 0.45, "osc1.uni": 3, "osc1.detune": 0.16, "osc1.warp_mode": 1, "osc1.warp_amt": 0.56, "osc2.ratio": 4.0, "osc2.fb": 0.22},
    "fm-inharmonic":  {"osc1.wt": 2,  "osc1.pos": 0.68, "osc1.uni": 1, "osc1.detune": 0.0,  "osc1.warp_mode": 1, "osc1.warp_amt": 0.66, "osc2.ratio": 3.82,"osc2.fb": 0.48},
    "square-four":    {"osc1.wt": 4,  "osc1.pos": 0.30, "osc1.uni": 1, "osc1.detune": 0.0,  "osc1.warp_mode": 2, "osc1.warp_amt": 0.36, "sub.level": 0.75},
    "supersaw-7":     {"osc1.wt": 8,  "osc1.pos": 0.52, "osc1.oct": 0, "osc1.uni": 7, "osc1.detune": 0.34, "osc1.warp_mode": 3, "osc1.warp_amt": 0.10, "sub.level": 0.0},
    "chainsaw-sync":  {"osc1.wt": 10, "osc1.pos": 0.78, "osc1.uni": 5, "osc1.detune": 0.14, "osc1.warp_mode": 3, "osc1.warp_amt": 0.55, "noise.level": 0.22},
    "glass-fm":       {"osc1.wt": 9,  "osc1.pos": 0.55, "osc1.oct": 0, "osc1.uni": 3, "osc1.detune": 0.12, "osc1.warp_mode": 1, "osc1.warp_amt": 0.50, "osc2.ratio": 6.0},
    "acid-303":       {"osc1.wt": 6,  "osc1.pos": 0.30, "osc1.uni": 1, "osc1.detune": 0.0,  "osc1.warp_mode": 2, "osc1.warp_amt": 0.25, "voice.mode": 2, "voice.glide_ms": 60},
    "hollow-comb":    {"osc1.wt": 11, "osc1.pos": 0.48, "osc1.uni": 1, "osc1.detune": 0.0,  "osc1.warp_mode": 4, "osc1.warp_amt": 0.45},
    "organ-draw":     {"osc1.wt": 13, "osc1.pos": 0.42, "osc1.oct": 0, "osc1.uni": 1, "osc1.warp_mode": 1, "osc1.warp_amt": 0.38, "osc2.ratio": 2.0},
    "hoover-pwm":     {"osc1.wt": 12, "osc1.pos": 0.55, "osc1.uni": 5, "osc1.detune": 0.36, "osc1.warp_mode": 4, "osc1.warp_amt": 0.48, "env3.pitch_amt": -7, "env3.pitch_dec": 0.16},
    "raw-saw-hc":     {"osc1.wt": 0,  "osc1.pos": 1.00, "osc1.oct": -1, "osc1.uni": 3, "osc1.detune": 0.12, "osc1.warp_mode": 0, "osc1.warp_amt": 0.0, "sub.level": 0.78, "sub.direct": 1},
  },
  "filter": {
    "ladder-sub":     {"flt.type": 0, "flt.cutoff": 190,  "flt.res": 0.18, "flt.drive": 0.15},
    "ladder-warm":    {"flt.type": 0, "flt.cutoff": 820,  "flt.res": 0.28, "flt.drive": 0.35},
    "acid-squelch":   {"flt.type": 1, "flt.cutoff": 340,  "flt.res": 0.80, "flt.drive": 0.52, "flt.env_amt": 0.65},
    "scream-heavy":   {"flt.type": 2, "flt.cutoff": 1180, "flt.res": 0.58, "flt.drive": 0.62},
    "bp-focus":       {"flt.type": 3, "flt.cutoff": 1250, "flt.res": 0.68, "flt.drive": 0.45},
    "comb-plus":      {"flt.type": 4, "flt.cutoff": 380,  "flt.res": 0.78, "flt.keytrack": 1.0},
    "comb-minus":     {"flt.type": 5, "flt.cutoff": 270,  "flt.res": 0.82, "flt.keytrack": 1.0},
    "vowel-formant":  {"flt.type": 6, "flt.cutoff": 650,  "flt.res": 0.62, "flt.drive": 0.38},
    "double-notch":   {"flt.type": 7, "flt.cutoff": 480,  "flt.res": 0.72, "flt.drive": 0.40},
  },
  "fxchain": {
    "clean-sub":      {"fx.dist_mode": 0, "fx.dist_drive": 0.14, "fx.disp_amt": 0.0,  "fx.ott_depth": 0.12, "fx.colour_wet": 0.0,  "fx.dim_mix": 0.0},
    "growl-ott":      {"fx.dist_mode": 2, "fx.dist_drive": 0.56, "fx.disp_amt": 0.42, "fx.ott_depth": 0.70, "fx.colour_wet": 0.0,  "fx.dim_mix": 0.26},
    "tearout-fold":   {"fx.dist_mode": 4, "fx.dist_drive": 0.78, "fx.disp_amt": 0.75, "fx.disp_freq": 500,  "fx.ott_depth": 0.86, "fx.dim_mix": 0.22},
    "riddim-diode":   {"fx.dist_mode": 3, "fx.dist_drive": 0.55, "fx.disp_amt": 0.30, "fx.ott_depth": 0.68, "fx.dim_mix": 0.12},
    "colour-min9":    {"fx.dist_mode": 2, "fx.dist_drive": 0.46, "fx.disp_amt": 0.48, "fx.ott_depth": 0.68, "fx.colour_wet": 0.68, "fx.colour_chord": 0, "fx.colour_follow": 1, "fx.dim_mix": 0.45},
    "laser-disperser":{"fx.dist_mode": 1, "fx.dist_drive": 0.52, "fx.disp_amt": 0.95, "fx.disp_freq": 420,  "fx.disp_pinch": 3.2, "fx.ott_depth": 0.76, "fx.colour_wet": 0.42},
    "anthem-wide":      {"fx.dist_mode": 0, "fx.dist_drive": 0.22, "fx.disp_amt": 0.0,  "fx.ott_depth": 0.46, "fx.dim_mix": 0.68},
    "expressive-clean": {"fx.dist_mode": 0, "fx.dist_drive": 0.08, "fx.disp_amt": 0.0,  "fx.ott_depth": 0.18, "fx.colour_wet": 0.0,  "fx.dim_mix": 0.32},
    "neuro-clip":     {"fx.dist_mode": 3, "fx.dist_drive": 0.62, "fx.disp_amt": 0.55, "fx.ott_depth": 0.66, "fx.dim_mix": 0.36},
    "bit-terror":     {"fx.dist_mode": 5, "fx.dist_drive": 0.82, "fx.disp_amt": 0.35, "fx.ott_depth": 0.90, "fx.dim_mix": 0.28},
    "hypnocomb-ott":  {"fx.dist_mode": 2, "fx.dist_drive": 0.46, "fx.disp_amt": 0.0,  "fx.ott_depth": 0.78, "fx.dim_mix": 0.24, "fx.hc_mix": 1.0, "fx.hc_fb": 0.80},
  }
}

# ---- 28 MIDI-Parameter Automation Clips ----
AUTOMATION_CLIPS = [
  {"id": "rate-ladder-4-16",   "name": "Wobble Ladder (1/4→1/8→1/8T→1/16)", "family": "Rate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [2,3,4,5]}]},
  {"id": "rate-triplet-lock",  "name": "Triplet Lock (1/8T↔1/16T)",          "family": "Rate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [4,4,6,4]}]},
  {"id": "rate-halftime-drag", "name": "Halftime Drag (1/2→1/4→1/4→1/8)",    "family": "Rate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [1,2,2,3]}]},
  {"id": "rate-16th-burst",    "name": "16th End-of-Bar Burst",              "family": "Rate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [2,2,2,5]}]},
  {"id": "rate-accelerando",   "name": "2-Bar Accelerando (1/4→1/32)",       "family": "Rate",    "lenBeats": 8, "lanes": [{"param": "lfo1.div", "steps": [2,2,3,3,4,5,6,7]}]},
  {"id": "rate-chop-alt",      "name": "Alternating Chop (1/4↔1/16)",        "family": "Rate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [2,5,2,5]}]},
  {"id": "pitch-dive-12",      "name": "Pitch Dive -12st (1 Beat)",          "family": "Pitch",   "lenBeats": 4, "lanes": [{"param": "dj.pitch", "steps": [0,0,0,-12]}]},
  {"id": "pitch-tapestop",     "name": "Tape-Stop Drop",                     "family": "Pitch",   "lenBeats": 4, "lanes": [{"param": "dj.pitch", "steps": [0,-3,-7,-12]}]},
  {"id": "pitch-rise-12",      "name": "Pre-Drop Rise +12st",                "family": "Pitch",   "lenBeats": 4, "lanes": [{"param": "dj.pitch", "steps": [0,4,7,12]}]},
  {"id": "pitch-yoink",        "name": "Yoink Scoop (-7st→0)",               "family": "Pitch",   "lenBeats": 4, "lanes": [{"param": "env3.pitch_amt", "steps": [-7,-7,-7,-12]}]},
  {"id": "pitch-siren",        "name": "Dub Siren ±5st",                     "family": "Pitch",   "lenBeats": 4, "lanes": [{"param": "dj.pitch", "steps": [0,5,0,-5]}]},
  {"id": "pitch-gun-24",       "name": "Machine-Gun +24st Snap",             "family": "Pitch",   "lenBeats": 4, "lanes": [{"param": "env3.pitch_amt", "steps": [24,24,30,24]}]},
  {"id": "gate-stutter-16",    "name": "Stutter 1/16x4 → Hold",              "family": "Gate",    "lenBeats": 4, "lanes": [{"param": "dj.k4_mode", "steps": [0,0,0,0]}, {"param": "dj.k4_amt", "steps": [0.85,0,0,0]}]},
  {"id": "gate-gun-32",        "name": "Machine-Gun 1/32 Tail",              "family": "Gate",    "lenBeats": 4, "lanes": [{"param": "lfo1.to_amp", "steps": [0.2,0.2,0.2,0.95]}, {"param": "lfo1.div", "steps": [3,3,3,7]}]},
  {"id": "gate-triplet",       "name": "Triplet Riddim Gate",                "family": "Gate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [4,4,4,4]}, {"param": "lfo1.to_amp", "steps": [0.75,0.75,0.75,0.75]}]},
  {"id": "gate-trance-a",      "name": "Trance Gate Pulse A",                "family": "Gate",    "lenBeats": 4, "lanes": [{"param": "dj.k4_mode", "steps": [0,0,0,0]}, {"param": "dj.k4_amt", "steps": [0.7,0.4,0.7,0.9]}]},
  {"id": "gate-pump-side",     "name": "Heavy Sidechain Pump",               "family": "Gate",    "lenBeats": 4, "lanes": [{"param": "dj.k4_mode", "steps": [2,2,2,2]}, {"param": "dj.k4_amt", "steps": [0.85,0.85,0.85,0.85]}]},
  {"id": "gate-reverse-swell", "name": "Reverse Cutoff Swell",               "family": "Gate",    "lenBeats": 4, "lanes": [{"param": "flt.cutoff", "steps": [180,450,1200,4800]}]},
  {"id": "fmt-aeiou",          "name": "Vowel Cycle A-E-I-O-U",              "family": "Formant", "lenBeats": 4, "lanes": [{"param": "osc1.pos", "steps": [0.05,0.35,0.70,0.95]}]},
  {"id": "fmt-yoi-8th",        "name": "Yoi Vowel Snap (O→I)",               "family": "Formant", "lenBeats": 4, "lanes": [{"param": "flt.cutoff", "steps": [350,1150,420,1600]}]},
  {"id": "fmt-wah-up",         "name": "1-Bar Wah Climb",                    "family": "Formant", "lenBeats": 4, "lanes": [{"param": "flt.cutoff", "steps": [280,620,1300,2900]}]},
  {"id": "fmt-comb-shift",     "name": "Polyrhythmic Comb Shift",            "family": "Formant", "lenBeats": 4, "lanes": [{"param": "flt.cutoff", "steps": [220,310,415,260]}]},
  {"id": "bld-8bar-macro",     "name": "8-Bar Festival Build Macro",         "family": "Build",   "lenBeats": 8, "lanes": [{"param": "dj.filter", "steps": [0.0,0.12,0.24,0.36,0.48,0.62,0.78,0.0]}, {"param": "dj.wash", "steps": [0.0,0.1,0.2,0.35,0.5,0.65,0.8,0.0]}]},
  {"id": "bld-4bar-quick",     "name": "4-Bar Quick HPF + Wash Build",       "family": "Build",   "lenBeats": 4, "lanes": [{"param": "dj.filter", "steps": [0.15,0.38,0.68,0.0]}, {"param": "dj.wash", "steps": [0.2,0.45,0.75,0.0]}]},
  {"id": "bld-fakeout",        "name": "Pre-Drop Fakeout Cut",               "family": "Build",   "lenBeats": 4, "lanes": [{"param": "dj.filter", "steps": [0.0,0.0,-0.95,0.0]}, {"param": "dj.echo", "steps": [0.0,0.0,0.75,0.0]}]},
  {"id": "bld-drop-impact",    "name": "Drop Impact (Max OTT + Clean Cut)",  "family": "Build",   "lenBeats": 4, "lanes": [{"param": "fx.ott_depth", "steps": [0.95,0.82,0.72,0.68]}, {"param": "dj.filter", "steps": [0,0,0,0]}]},
  {"id": "bld-breakdown",      "name": "Breakdown LP Close + Wash",          "family": "Build",   "lenBeats": 4, "lanes": [{"param": "dj.filter", "steps": [-0.2,-0.45,-0.65,-0.75]}, {"param": "dj.wash", "steps": [0.25,0.45,0.6,0.65]}]},
  {"id": "bld-echo-throw",     "name": "Phrase-End Dub Echo Throw",          "family": "Build",   "lenBeats": 4, "lanes": [{"param": "dj.echo", "steps": [0.0,0.0,0.0,0.82]}]},
  {"id": "coupled-growl-pump", "name": "Coupled Growl (Amp+Warp+Cut+OTT)",   "family": "Coupled", "lenBeats": 4, "lanes": [{"param": "lfo1.to_amp", "steps": [0.45,0.62,0.50,0.78]}, {"param": "osc1.warp_amt", "steps": [0.42,0.68,0.52,0.82]}, {"param": "fx.ott_depth", "steps": [0.62,0.76,0.68,0.88]}]},
  {"id": "call-resp-bar4-fill","name": "Call & Response + Bar-4 Triplet",    "family": "Rate",    "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [3,3,4,6]}, {"param": "macro.6", "steps": [0.35,0.65,0.45,0.85]}]},
  {"id": "verse-chorus-swell", "name": "Verse-to-Chorus Filter & OTT Swell", "family": "Build",   "lenBeats": 8, "lanes": [{"param": "macro.1", "steps": [0.18,0.24,0.32,0.42,0.54,0.68,0.80,0.90]}, {"param": "macro.8", "steps": [0.22,0.28,0.36,0.46,0.58,0.72,0.82,0.92]}]},
  {"id": "predrop-vacuum-cut", "name": "1.5-Beat Pre-Drop Vacuum + Impact",  "family": "Build",   "lenBeats": 4, "lanes": [{"param": "dj.filter", "steps": [0.35,0.65,-0.98,0.0]}, {"param": "fx.ott_depth", "steps": [0.55,0.72,0.15,0.92]}]},
  {"id": "melodic-sweep",      "name": "Melodic Sweep (1/8 + 1/4T)", "family": "Coupled", "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [3,3,2,4]}, {"param": "flt.cutoff", "steps": [1240,1920,2640,1650]}, {"param": "fx.ott_depth", "steps": [0.65,0.72,0.78,0.68]}]},
  {"id": "yoi-chop",           "name": "Yoi Chop (1/8 to 1/4)","family": "Coupled", "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [3,2,3,4]}, {"param": "flt.cutoff", "steps": [1130,2350,1400,2100]}, {"param": "osc1.warp_amt", "steps": [0.55,0.78,0.62,0.85]}]},
  {"id": "acid-roll",          "name": "Acid Roll (1/16 + 1/4T)", "family": "Formant", "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [5,4,5,2]}, {"param": "flt.cutoff", "steps": [630,1330,2140,920]}, {"param": "flt.res", "steps": [0.76,0.84,0.88,0.72]}]},
  {"id": "dub-bounce-echo",    "name": "Dub Bounce + Echo",    "family": "Build",   "lenBeats": 4, "lanes": [{"param": "lfo1.div", "steps": [2,3,2,1]}, {"param": "flt.cutoff", "steps": [240,520,380,740]}, {"param": "dj.echo", "steps": [0.15,0.42,0.25,0.78]}]},
]

def resolve_preset(name, pack, tags, osc_ref, flt_ref, fx_ref, extra=None):
    p = dict(DEFAULTS)
    p.update(ATOMS["osc"][osc_ref])
    p.update(ATOMS["filter"][flt_ref])
    p.update(ATOMS["fxchain"][fx_ref])
    if extra: p.update(extra)
    return {
        "schema": 2, "name": name, "pack": pack, "tags": tags,
        "atoms": {"osc": osc_ref, "filter": flt_ref, "fx": fx_ref},
        "params": p
    }

# ---- L1: 110 Clean-Named Synth Presets (80 across 16 Vibes + 30 Museum Schools) ----
GENRE_SPECS = [
  # (vibe_idx, vibe_name, bpm, [5 slots: A, B, Sub, Lead, Atmos])
  (0,  "Deep 140 Dungeon",   140, [
    ("Pure Sub Wobble",    "sub-pure",      "ladder-sub",   "clean-sub",      {"lfo1.shape":0,"lfo1.div":2,"lfo1.to_cut":0.35,"voice.mode":2}),
    ("Cavern Reese",       "reese-pair",    "double-notch", "neuro-clip",     {"lfo1.shape":0,"lfo1.div":1,"fx.dist_drive":0.34,"fx.ott_depth":0.28}),
    ("Weight Sub",         "sub-pure",      "ladder-sub",   "clean-sub",      {"osc1.wt":14,"osc1.pos":0.22,"voice.mode":2,"voice.glide_ms":65}),
    ("Tape Chord Stab",    "organ-draw",    "ladder-warm",  "anthem-wide",    {"env1.dec":0.18,"env1.sus":0.15,"dj.echo":0.45}),
    ("Dub Siren",          "square-four",   "bp-focus",     "anthem-wide",    {"osc1.oct":0,"sub.level":0.0,"dj.echo":0.65}),
  ]),
  (1,  "2011 Brostep",       140, [
    ("Yoi Vowel Growl",    "fm-2op-vowel",  "vowel-formant","growl-ott",      {"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.70,"voice.mode":2}),
    ("Robo Stab Reply",    "fm-inharmonic", "bp-focus",     "growl-ott",      {"lfo1.shape":4,"lfo1.div":5,"env1.dec":0.14}),
    ("Brostep Pure Sub",   "sub-pure",      "ladder-sub",   "clean-sub",      {"drum.sc_duck":0.72}),
    ("Buzzsaw Lead",       "supersaw-7",    "ladder-warm",  "bit-terror",     {"flt.cutoff":2200,"fx.dist_drive":0.42}),
    ("Grinder Screech",    "chainsaw-sync", "bp-focus",     "tearout-fold",   {"flt.cutoff":1800,"lfo1.div":3}),
  ]),
  (2,  "Trench Riddim",      142, [
    ("Square Four",        "square-four",   "comb-minus",   "riddim-diode",   {"lfo1.shape":3,"lfo1.div":2,"lfo1.to_amp":0.68}),
    ("Comb Bounce",      "hollow-comb",   "comb-plus",    "riddim-diode",   {"lfo1.shape":3,"lfo1.div":4,"lfo1.to_amp":0.72}),
    ("Low Sine Stack",     "sub-pure",      "ladder-sub",   "clean-sub",      {"osc1.wt":14,"osc1.pos":0.30}),
    ("Yoink Stomp",        "square-four",   "comb-plus",    "riddim-diode",   {"env3.pitch_amt":-7,"env3.pitch_dec":0.06,"lfo1.div":2}),
    ("Tin Flange",         "hollow-comb",   "comb-minus",   "growl-ott",      {"flt.cutoff":420,"flt.res":0.88}),
  ]),
  (3,  "Tearout War",        150, [
    ("Machine Gun",        "chainsaw-sync", "scream-heavy", "tearout-fold",   {"env3.pitch_amt":24,"env3.pitch_dec":0.042,"lfo1.shape":3,"lfo1.div":5,"lfo1.to_amp":0.75}),
    ("Chainsaw Sustain",   "chainsaw-sync", "comb-minus",   "tearout-fold",   {"lfo1.shape":5,"lfo1.div":1,"lfo1.to_amp":0.0}),
    ("War Sub",            "sub-pure",      "ladder-sub",   "clean-sub",      {"env3.pitch_amt":12,"env3.pitch_dec":0.035,"fx.dist_drive":0.35}),
    ("Metal Clang",        "fm-inharmonic", "bp-focus",     "tearout-fold",   {"env3.pitch_amt":14,"flt.cutoff":1550}),
    ("Siren Dive",         "supersaw-7",    "scream-heavy", "tearout-fold",   {"env3.pitch_amt":-18,"env3.pitch_dec":0.35}),
  ]),
  (4,  "Colour Bass",        148, [
    ("Resonator Growl",    "fm-2op-vowel",  "vowel-formant","colour-min9",    {"lfo1.shape":3,"lfo1.div":2,"noise.level":0.16}),
    ("Vocoder Prism",      "fm-inharmonic", "bp-focus",     "colour-min9",    {"fx.colour_wet":0.82,"fx.colour_chord":1}),
    ("Round Sub",          "sub-pure",      "ladder-sub",   "clean-sub",      {"env1.atk":0.008}),
    ("Hyper Colour Lead",  "supersaw-7",    "ladder-warm",  "colour-min9",    {"flt.cutoff":3600,"fx.colour_wet":0.42}),
    ("Glass Pad",          "glass-fm",      "ladder-warm",  "colour-min9",    {"env1.atk":0.25,"env1.rel":0.85,"dj.wash":0.45}),
  ]),
  (5,  "Future Riddim",      148, [
    ("Liquid Laser",       "glass-fm",      "comb-plus",    "laser-disperser",{"env3.pitch_amt":24,"env3.pitch_dec":0.028,"lfo1.div":4}),
    ("Rubber Drop",        "square-four",   "bp-focus",     "laser-disperser",{"env3.pitch_amt":16,"env3.pitch_dec":0.08,"lfo1.shape":2}),
    ("Bounce Sub",         "sub-pure",      "ladder-sub",   "clean-sub",      {"lfo1.shape":3,"lfo1.div":2,"lfo1.to_amp":0.45}),
    ("Bubble Pluck",       "glass-fm",      "ladder-warm",  "laser-disperser",{"env1.dec":0.09,"env1.sus":0.05}),
    ("Squeak Reply",       "fm-2op-vowel",  "bp-focus",     "colour-min9",    {"flt.cutoff":2400,"osc1.oct":0}),
  ]),
  (6,  "Melodic Anthem",     144, [
    ("Warm Reese Support", "reese-pair",    "ladder-warm",  "anthem-wide",    {"flt.cutoff":680,"lfo1.to_amp":0.0}),
    ("Flutter Chord",      "supersaw-7",    "ladder-warm",  "anthem-wide",    {"flt.cutoff":1600,"lfo1.shape":1,"lfo1.div":4,"lfo1.to_amp":0.55}),
    ("Anthem Sub",         "sub-pure",      "ladder-sub",   "clean-sub",      {"sub.level":0.92}),
    ("Stadium Supersaw",   "supersaw-7",    "ladder-warm",  "anthem-wide",    {"flt.cutoff":7200,"lfo1.to_amp":0.0}),
    ("Shimmer Pad",        "glass-fm",      "ladder-warm",  "anthem-wide",    {"env1.atk":0.35,"env1.rel":1.2,"dj.wash":0.55}),
  ]),
  (7,  "Space Bass",         140, [
    ("Alien Squelch",      "fm-2op-vowel",  "acid-squelch", "laser-disperser",{"lfo1.shape":1,"lfo1.div":4,"voice.mode":2,"voice.glide_ms":70}),
    ("Wonk Growl",         "fm-inharmonic", "vowel-formant","growl-ott",      {"lfo1.shape":5,"lfo1.div":4,"fx.dim_mix":0.55}),
    ("Acid Sub Line",      "acid-303",      "acid-squelch", "clean-sub",      {"osc1.oct":-1,"fx.dist_drive":0.45}),
    ("Bit Mosquito",       "fm-inharmonic", "bp-focus",     "bit-terror",     {"osc1.oct":0,"flt.cutoff":2100}),
    ("Wormhole Sweep",     "reese-pair",    "double-notch", "anthem-wide",    {"dj.echo":0.55,"dj.wash":0.45}),
  ]),
  (8,  "Neuro Halftime",     172, [
    ("Morphing Neuro Reese","reese-pair",   "double-notch", "neuro-clip",     {"lfo1.shape":1,"lfo1.div":1,"lfo1.to_cut":0.72,"sub.level":0.85,"sub.direct":1,"fx.dim_mix":0.14}),
    ("Tech Stomp",         "fm-inharmonic", "double-notch", "neuro-clip",     {"lfo1.shape":4,"lfo1.div":3}),
    ("Minimal 808",        "sub-pure",      "ladder-sub",   "clean-sub",      {"env3.pitch_amt":12,"env3.pitch_dec":0.075,"fx.dist_drive":0.38}),
    ("Wet Scratch",        "fm-2op-vowel",  "bp-focus",     "laser-disperser",{"lfo1.shape":5,"lfo1.div":5}),
    ("Steel Stab",         "fm-inharmonic", "comb-plus",    "neuro-clip",     {"env1.dec":0.08,"env1.sus":0.05}),
  ]),
  (9,  "Jump-Up DnB",        174, [
    ("Frog Bass",          "fm-2op-vowel",  "bp-focus",     "growl-ott",      {"flt.cutoff":640,"flt.res":0.82,"lfo1.shape":2,"lfo1.div":3,"voice.mode":2}),
    ("Warp Tube",          "hollow-comb",   "comb-plus",    "riddim-diode",   {"lfo1.div":3,"fx.dist_mode":2}),
    ("Roller Sub",         "sub-pure",      "ladder-sub",   "clean-sub",      {"osc1.wt":14,"osc1.pos":0.18}),
    ("Dancefloor Reese",   "supersaw-7",    "ladder-warm",  "anthem-wide",    {"osc1.oct":-1,"flt.cutoff":1300}),
    ("Hoover Stab",        "hoover-pwm",    "ladder-warm",  "anthem-wide",    {"flt.cutoff":2200}),
  ]),
  (10, "Festival Trap",      150, [
    ("808 Glide",          "sub-pure",      "ladder-sub",   "clean-sub",      {"voice.mode":2,"voice.glide_ms":80,"env3.pitch_amt":18,"env3.pitch_dec":0.045,"fx.dist_drive":0.55}),
    ("Trap Screech",       "supersaw-7",    "bp-focus",     "tearout-fold",   {"osc1.oct":1,"flt.cutoff":2200,"fx.dim_mix":0.55}),
    ("Sub Boom",           "sub-pure",      "ladder-sub",   "clean-sub",      {"env1.dec":0.85,"env1.sus":0.4}),
    ("Horn Stab",          "supersaw-7",    "ladder-warm",  "growl-ott",      {"env3.pitch_amt":-2,"env3.pitch_dec":0.04,"flt.cutoff":2600}),
    ("Chant Pad",          "fm-2op-vowel",  "vowel-formant","anthem-wide",    {"env1.atk":0.22,"dj.wash":0.5}),
  ]),
  (11, "Cyberpunk Midtempo", 104, [
    ("Industrial Stomp",   "reese-pair",    "ladder-warm",  "neuro-clip",     {"flt.cutoff":380,"lfo1.shape":2,"lfo1.div":2,"fx.dist_mode":1}),
    ("Glitch Laser Chop",  "fm-inharmonic", "bp-focus",     "bit-terror",     {"lfo1.shape":4,"lfo1.div":5,"lfo1.to_amp":0.68}),
    ("Motor Sub",          "sub-pure",      "ladder-sub",   "clean-sub",      {"lfo1.div":6,"lfo1.to_amp":0.22}),
    ("Dark Acid Pluck",    "acid-303",      "acid-squelch", "growl-ott",      {"env1.dec":0.14,"env1.sus":0.10}),
    ("Neon Arp Lead",      "hoover-pwm",    "ladder-warm",  "anthem-wide",    {"osc1.oct":0,"env3.pitch_amt":0,"dj.echo":0.42}),
  ]),
  (12, "Bass House",         128, [
    ("FM Womp",            "fm-2op-vowel",  "ladder-warm",  "growl-ott",      {"osc2.ratio":3.0,"lfo1.shape":3,"lfo1.div":3}),
    ("Speaker Knocker",    "fm-inharmonic", "comb-plus",    "riddim-diode",   {"lfo1.shape":3,"lfo1.div":3}),
    ("House Sub",          "sub-pure",      "ladder-sub",   "clean-sub",      {"drum.sc_duck":0.82}),
    ("Donk Organ",         "organ-draw",    "ladder-warm",  "growl-ott",      {"env1.dec":0.12,"env1.sus":0.08}),
    ("House Chord Stab",   "organ-draw",    "ladder-warm",  "colour-min9",    {"env1.dec":0.16,"env1.sus":0.1}),
  ]),
  (13, "UKG 2-Step",         132, [
    ("Organ Donk",         "organ-draw",    "ladder-warm",  "clean-sub",      {"env1.dec":0.11,"env1.sus":0.08,"fx.dist_drive":0.28}),
    ("Warp Reese",         "reese-pair",    "ladder-warm",  "anthem-wide",    {"env3.pitch_amt":-4,"env3.pitch_dec":0.08}),
    ("Deep Roller",        "sub-pure",      "ladder-sub",   "clean-sub",      {"lfo1.div":3,"lfo1.to_amp":0.25}),
    ("Bell Stab",          "glass-fm",      "ladder-warm",  "anthem-wide",    {"env1.dec":0.18,"env1.sus":0.08}),
    ("Vox Lead",           "fm-2op-vowel",  "vowel-formant","anthem-wide",    {"osc1.oct":0,"voice.mode":2}),
  ]),
  (14, "Deathstep Terror",   145, [
    ("Terror Screech",     "chainsaw-sync", "bp-focus",     "bit-terror",     {"noise.level":0.40,"lfo1.shape":5,"lfo1.div":2}),
    ("Hydraulic Grinder",  "fm-inharmonic", "comb-minus",   "tearout-fold",   {"osc1.oct":-2,"flt.cutoff":190}),
    ("Abyss Sub",          "sub-pure",      "ladder-sub",   "clean-sub",      {"env3.pitch_amt":-12,"env3.pitch_dec":0.20,"fx.dist_drive":0.42}),
    ("Blast Gate",         "chainsaw-sync", "comb-minus",   "bit-terror",     {"lfo1.div":7,"lfo1.to_amp":0.92}),
    ("Cathedral Drone",    "fm-2op-vowel",  "ladder-warm",  "anthem-wide",    {"osc1.uni":7,"env1.atk":0.4,"dj.wash":0.7}),
  ]),
  (15, "Psy-Hybrid",         148, [
    ("Rolling Psy Bass",   "acid-303",      "ladder-warm",  "clean-sub",      {"env1.dec":0.09,"env1.sus":0.10,"flt.env_amt":0.75,"lfo1.to_amp":0.0}),
    ("Hybrid Growl",       "fm-2op-vowel",  "vowel-formant","growl-ott",      {"lfo1.div":5,"lfo1.to_amp":0.55}),
    ("Psy Sub",            "sub-pure",      "ladder-sub",   "clean-sub",      {"env1.dec":0.08,"env1.sus":0.15}),
    ("Acid Line",          "acid-303",      "acid-squelch", "riddim-diode",   {"flt.res":0.86,"flt.env_amt":0.82}),
    ("FM Zap",             "glass-fm",      "bp-focus",     "laser-disperser",{"env3.pitch_amt":30,"env3.pitch_dec":0.035,"dj.echo":0.45}),
  ]),
  (16, "HypnoComb 145",      145, [
    ("HypnoComb Sweep x22",    "raw-saw-hc", "ladder-warm", "hypnocomb-ott",  {"flt.cutoff":6200,"flt.res":0.14,"lfo1.shape":1,"lfo1.div":1,"lfo1.to_cut":0.0,"fx.hc_stack":1,"fx.hc_stretch":0.0,"fx.hc_delay":2.6,"fx.hc_phase":0.42,"fx.hc_width":22,"fx.hc_fb":0.0,"fx.hc_rate":0.0,"fx.hc_lfo_amt":0.90}),
    ("HypnoComb Pluck x4",     "raw-saw-hc", "ladder-warm", "hypnocomb-ott",  {"flt.cutoff":6200,"flt.res":0.14,"lfo1.shape":2,"lfo1.div":2,"lfo1.to_cut":0.0,"fx.hc_stack":2,"fx.hc_stretch":0.0,"fx.hc_delay":1.8,"fx.hc_phase":0.56,"fx.hc_width":8,"fx.hc_fb":0.0,"fx.hc_rate":0.0,"fx.hc_lfo_amt":0.94}),
    ("HypnoComb Clean Sub",    "sub-pure",   "ladder-sub",  "clean-sub",      {"flt.cutoff":195,"fx.dist_drive":0.10}),
    ("HypnoComb Stretch 105Hz","raw-saw-hc", "ladder-warm", "hypnocomb-ott",  {"flt.cutoff":6200,"flt.res":0.14,"lfo1.shape":4,"lfo1.div":1,"lfo1.to_cut":0.0,"fx.hc_stack":2,"fx.hc_stretch":105.4,"fx.hc_delay":2.1,"fx.hc_phase":0.54,"fx.hc_width":20,"fx.hc_fb":0.0,"fx.hc_rate":0.0,"fx.hc_lfo_amt":0.88,"fx.ott_depth":0.84}),
    ("HypnoComb Swell 4.56Hz", "raw-saw-hc", "ladder-warm", "hypnocomb-ott",  {"flt.cutoff":6200,"flt.res":0.14,"lfo1.shape":1,"lfo1.div":0,"lfo1.to_cut":0.0,"fx.hc_stack":1,"fx.hc_stretch":0.0,"fx.hc_delay":3.2,"fx.hc_phase":0.36,"fx.hc_width":8,"fx.hc_fb":0.0,"fx.hc_rate":4.56,"fx.hc_lfo_amt":0.82}),
  ]),
]

# 30 Museum School Presets (neutral names, zero trademarks)
MUSEUM_SPECS = [
  ("Frame-Morph Growl",   "Wavetable '14", "fm-2op-vowel",  "ladder-warm",  "growl-ott",      {"osc1.warp_mode":2,"lfo1.to_wt":0.85}),
  ("Windowed Sync Lead",  "Wavetable '14", "chainsaw-sync", "ladder-warm",  "anthem-wide",    {"osc1.oct":0,"flt.cutoff":2800}),
  ("Remap Reese",         "Wavetable '14", "reese-pair",    "double-notch", "neuro-clip",     {"osc1.warp_mode":6,"osc1.warp_amt":0.45}),
  ("Talking Wobble",      "Stepper '07",   "fm-2op-vowel",  "vowel-formant","growl-ott",      {"lfo1.shape":4,"lfo1.div":3}),
  ("Scrap Scream",        "Stepper '07",   "fm-inharmonic", "scream-heavy", "tearout-fold",   {"flt.res":0.72}),
  ("Perform Seq Bass",    "Stepper '07",   "square-four",   "ladder-warm",  "growl-ott",      {"lfo1.shape":4,"lfo1.rate_seq":1}),
  ("Tube Sub",            "Stepper '07",   "sub-pure",      "ladder-sub",   "clean-sub",      {"fx.dist_mode":2,"fx.dist_drive":0.42}),
  ("Matrix Growl",        "FM Matrix",     "fm-2op-vowel",  "vowel-formant","growl-ott",      {"osc2.fb":0.55,"osc2.ratio":3.0}),
  ("Electric Bass '83",   "FM Matrix",     "glass-fm",      "ladder-warm",  "clean-sub",      {"osc1.oct":-1,"osc2.ratio":1.0,"env1.dec":0.28}),
  ("Metallic Bell",       "FM Matrix",     "glass-fm",      "comb-plus",    "anthem-wide",    {"osc2.ratio":3.5,"env1.dec":0.45,"env1.sus":0.0}),
  ("Morph-Pad Growl",     "FM Matrix",     "fm-inharmonic", "vowel-formant","colour-min9",    {"mpe.slide_wt":0.9,"mpe.press_cut":0.85}),
  ("Disperser Zap",       "Modular Lanes", "glass-fm",      "bp-focus",     "laser-disperser",{"env3.pitch_amt":28,"env3.pitch_dec":0.03}),
  ("Saturated Sub Stack", "Modular Lanes", "sub-pure",      "ladder-sub",   "growl-ott",      {"osc1.wt":14,"fx.dist_drive":0.52}),
  ("Filter-FM Screech",   "Modular Lanes", "chainsaw-sync", "scream-heavy", "tearout-fold",   {"flt.cutoff":1900,"flt.res":0.78}),
  ("5D Bowed Reese",      "MPE-First",     "reese-pair",    "ladder-warm",  "neuro-clip",     {"mpe.press_cut":0.85,"mpe.slide_wt":0.85}),
  ("5D Vowel Choir",      "MPE-First",     "fm-2op-vowel",  "vowel-formant","anthem-wide",    {"osc1.oct":0,"env1.atk":0.18,"mpe.slide_cut":0.9}),
  ("5D Strike Pluck",     "MPE-First",     "glass-fm",      "comb-plus",    "colour-min9",    {"env1.dec":0.15,"env1.sus":0.05}),
  ("Hypersaw Lead",       "VA '00s",       "supersaw-7",    "ladder-warm",  "anthem-wide",    {"flt.cutoff":5400,"flt.drive":0.48}),
  ("Grain Formant Bass",  "VA '00s",       "fm-2op-vowel",  "vowel-formant","growl-ott",      {"osc1.wt":5,"osc1.warp_mode":3}),
  ("Dark Saturated Bass", "VA '00s",       "reese-pair",    "ladder-sub",   "neuro-clip",     {"flt.cutoff":340,"flt.drive":0.75}),
  ("Acid Saw",            "Acid Box",      "acid-303",      "acid-squelch", "clean-sub",      {"osc1.pos":0.0,"flt.res":0.82}),
  ("Acid Square",         "Acid Box",      "acid-303",      "acid-squelch", "riddim-diode",   {"osc1.pos":1.0,"flt.res":0.88}),
  ("Overdriven Acid",     "Acid Box",      "acid-303",      "acid-squelch", "tearout-fold",   {"fx.dist_mode":3,"fx.dist_drive":0.72}),
  ("Graintable Motion",   "Graintable",    "hollow-comb",   "vowel-formant","growl-ott",      {"lfo1.to_wt":0.9,"lfo1.div":2}),
  ("Comb Minus Origin",   "Graintable",    "square-four",   "comb-minus",   "riddim-diode",   {"flt.res":0.86}),
  ("Four-Op Bass",        "4-Op FM",       "fm-2op-vowel",  "ladder-warm",  "growl-ott",      {"osc2.ratio":2.0,"osc2.fb":0.45}),
  ("Drawn Organ",         "4-Op FM",       "organ-draw",    "ladder-warm",  "anthem-wide",    {"osc1.pos":0.85}),
  ("Fixed-Freq Kick Bass","4-Op FM",       "sub-pure",      "ladder-sub",   "clean-sub",      {"env3.pitch_amt":24,"env3.pitch_dec":0.03}),
  ("Jungle Reese '94",    "Heritage",      "reese-pair",    "ladder-warm",  "clean-sub",      {"flt.cutoff":520,"fx.dist_drive":0.25}),
  ("Hoover '91",          "Heritage",      "hoover-pwm",    "ladder-warm",  "anthem-wide",    {"flt.cutoff":2600}),
]

# ---- 50 New Equator2-Inspired & Genre-Spanning Presets (10 Packs x 5 Presets) ----
EXPANSION_PACKS = [
  ("Equator 5D Leads", ["Equator5D", "Lead", "MPE"], [
    ("Silk Bowed Lead",       "fm-2op-vowel",  "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc1.warp_amt":0.20,"osc2.ratio":2.0,"osc2.fb":0.08,"sub.level":0.15,"sub.oct":0,"noise.level":0.0,"voice.mode":2,"voice.glide_ms":45,"env1.atk":0.06,"env1.rel":0.35,"flt.cutoff":1050,"flt.keytrack":0.8,"lfo1.to_cut":0.08,"lfo1.to_wt":0.12,"lfo1.to_warp":0.10,"lfo1.to_amp":0.0,"fx.dist_drive":0.10,"fx.ott_depth":0.20,"fx.dim_mix":0.32,"synth.level":0.72,"mpe.press_cut":0.82,"mpe.press_warp":0.65,"mpe.slide_wt":0.88,"mpe.slide_cut":0.55,"dj.wash":0.28}),
    ("Choir Glide Solo",      "fm-2op-vowel",  "vowel-formant", "expressive-clean", {"osc1.wt":5,"osc1.oct":0,"osc1.warp_amt":0.12,"osc2.ratio":2.0,"osc2.fb":0.04,"sub.level":0.18,"sub.oct":0,"noise.level":0.0,"voice.mode":2,"voice.glide_ms":55,"env1.atk":0.08,"env1.rel":0.45,"flt.cutoff":620,"flt.res":0.30,"lfo1.to_cut":0.10,"lfo1.to_warp":0.08,"lfo1.to_amp":0.0,"fx.dist_drive":0.08,"fx.ott_depth":0.18,"fx.dim_mix":0.28,"synth.level":0.52,"mpe.press_cut":0.70,"mpe.slide_wt":0.92,"mpe.slide_cut":0.65,"dj.echo":0.24,"dj.wash":0.22}),
    ("Glass Flute 5D",        "glass-fm",      "bp-focus",      "expressive-clean", {"osc1.oct":0,"sub.level":0.0,"noise.level":0.06,"voice.mode":2,"voice.glide_ms":30,"env1.atk":0.04,"env1.rel":0.40,"flt.cutoff":1800,"flt.res":0.45,"flt.keytrack":0.95,"lfo1.to_cut":0.06,"lfo1.to_amp":0.0,"synth.level":0.72,"mpe.press_cut":0.78,"mpe.press_warp":0.45,"mpe.slide_wt":0.70,"dj.wash":0.36}),
    ("Cello Saw Express",     "reese-pair",    "ladder-warm",   "expressive-clean", {"osc1.wt":0,"osc1.pos":0.72,"osc1.oct":0,"osc1.uni":3,"osc1.detune":0.14,"sub.level":0.0,"noise.level":0.0,"voice.mode":2,"voice.glide_ms":50,"env1.atk":0.07,"env1.rel":0.35,"flt.cutoff":1100,"flt.res":0.24,"flt.keytrack":0.75,"lfo1.to_cut":0.05,"lfo1.to_amp":0.0,"fx.dim_mix":0.34,"synth.level":0.72,"mpe.press_cut":0.85,"mpe.press_warp":0.55,"mpe.slide_cut":0.60,"dj.wash":0.25}),
    ("Prism Violin 5D",       "glass-fm",      "comb-plus",     "expressive-clean", {"osc1.wt":15,"osc1.pos":0.42,"osc1.oct":0,"sub.level":0.0,"noise.level":0.0,"voice.mode":2,"voice.glide_ms":40,"env1.atk":0.09,"env1.rel":0.50,"flt.cutoff":1600,"flt.res":0.52,"flt.keytrack":1.0,"lfo1.to_cut":0.08,"lfo1.to_amp":0.0,"fx.colour_wet":0.28,"fx.colour_chord":0,"fx.colour_follow":1,"synth.level":0.70,"mpe.press_cut":0.80,"mpe.slide_wt":0.85,"dj.wash":0.32}),
  ]),
  ("Equator 5D Pads & Choirs", ["Equator5D", "Pad", "MPE"], [
    ("Celestial Formant Pad", "fm-2op-vowel",  "vowel-formant", "expressive-clean", {"osc1.wt":5,"osc1.oct":0,"osc1.uni":5,"osc1.detune":0.26,"osc1.warp_amt":0.08,"osc2.ratio":2.0,"osc2.fb":0.0,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.45,"env1.dec":0.8,"env1.sus":0.88,"env1.rel":1.4,"flt.cutoff":460,"flt.res":0.32,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.22,"lfo1.to_wt":0.45,"lfo1.to_warp":0.05,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.08,"fx.disp_amt":0.0,"fx.ott_depth":0.16,"fx.colour_wet":0.16,"fx.colour_chord":0,"fx.colour_follow":1,"synth.level":0.54,"mpe.press_cut":0.50,"mpe.slide_wt":0.90,"dj.wash":0.36}),
    ("Cathedral Glass Choir", "glass-fm",      "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.28,"osc1.warp_amt":0.24,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.55,"env1.rel":1.6,"flt.cutoff":2200,"flt.res":0.20,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.20,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.10,"fx.disp_amt":0.0,"fx.ott_depth":0.22,"fx.colour_wet":0.45,"fx.colour_chord":1,"fx.colour_follow":1,"fx.dim_mix":0.44,"synth.level":0.72,"mpe.press_cut":0.70,"dj.wash":0.58}),
    ("Aurora Prism Swell",    "reese-pair",    "double-notch",  "expressive-clean", {"osc1.wt":15,"osc1.pos":0.50,"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.32,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.65,"env1.rel":1.8,"flt.cutoff":1100,"flt.res":0.60,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.50,"lfo1.to_amp":0.0,"fx.dim_mix":0.48,"synth.level":0.70,"mpe.slide_cut":0.80,"dj.wash":0.60,"dj.echo":0.30}),
    ("Velvet MPE Strings",    "supersaw-7",    "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc1.detune":0.24,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.38,"env1.rel":1.1,"flt.cutoff":1500,"flt.res":0.18,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.12,"lfo1.to_amp":0.0,"fx.ott_depth":0.26,"fx.dim_mix":0.48,"synth.level":0.60,"mpe.press_cut":0.85,"mpe.slide_cut":0.55,"dj.wash":0.44}),
    ("Subharmonic Mist",      "hollow-comb",   "comb-plus",     "expressive-clean", {"osc1.wt":14,"osc1.pos":0.45,"osc1.oct":0,"osc1.uni":5,"osc1.detune":0.22,"sub.level":0.25,"noise.level":0.0,"env1.atk":0.50,"env1.rel":1.5,"flt.cutoff":620,"flt.res":0.58,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.25,"lfo1.to_amp":0.0,"fx.colour_wet":0.42,"fx.colour_chord":2,"fx.colour_follow":1,"synth.level":0.70,"dj.echo":0.32,"dj.wash":0.54}),
  ]),
  ("Expressive Keys & Plucks", ["Keys", "Pluck", "MPE"], [
    ("Crystal FM Bell",       "glass-fm",      "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc2.ratio":3.5,"osc1.warp_amt":0.32,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.002,"env1.dec":0.65,"env1.sus":0.0,"env1.rel":0.85,"flt.cutoff":4600,"flt.res":0.15,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.08,"fx.disp_amt":0.0,"fx.ott_depth":0.18,"fx.colour_wet":0.30,"fx.colour_chord":1,"fx.colour_follow":1,"fx.dim_mix":0.28,"synth.level":0.68,"mpe.glide_range":2,"dj.echo":0.26,"dj.wash":0.34}),
    ("Warm Rhodes Draw",      "organ-draw",    "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc1.pos":0.28,"osc1.uni":3,"osc1.detune":0.08,"osc1.warp_amt":0.18,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.004,"env1.dec":0.75,"env1.sus":0.35,"env1.rel":0.42,"flt.cutoff":1150,"flt.env_amt":0.35,"env2.dec":0.25,"lfo1.to_cut":0.04,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.12,"fx.ott_depth":0.18,"fx.dim_mix":0.28,"synth.level":0.74,"dj.wash":0.22}),
    ("Marimba Comb Pluck",    "hollow-comb",   "comb-plus",     "expressive-clean", {"osc1.oct":0,"osc1.pos":0.35,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.002,"env1.dec":0.22,"env1.sus":0.0,"env1.rel":0.24,"flt.cutoff":520,"flt.res":0.62,"flt.keytrack":1.0,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_drive":0.12,"fx.dim_mix":0.35,"synth.level":0.72,"mpe.glide_range":2,"dj.echo":0.18}),
    ("Celesta Glass Mallet",  "glass-fm",      "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc2.ratio":3.0,"osc1.warp_amt":0.22,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.004,"env1.dec":0.38,"env1.sus":0.0,"env1.rel":0.70,"flt.cutoff":4200,"flt.res":0.12,"lfo1.to_cut":0.0,"lfo1.to_wt":0.0,"lfo1.to_warp":0.0,"lfo1.to_amp":0.0,"fx.dist_drive":0.05,"fx.ott_depth":0.15,"fx.dim_mix":0.34,"synth.level":0.66,"mpe.glide_range":2,"dj.echo":0.28,"dj.wash":0.26}),
    ("Metallic Harp 5D",      "fm-inharmonic", "comb-minus",    "expressive-clean", {"osc1.oct":0,"osc2.ratio":2.5,"osc1.warp_amt":0.44,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.003,"env1.dec":0.48,"env1.sus":0.12,"env1.rel":0.65,"flt.cutoff":1100,"flt.res":0.66,"flt.keytrack":0.95,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.colour_wet":0.28,"fx.colour_chord":0,"fx.colour_follow":1,"synth.level":0.70,"mpe.press_cut":0.85,"mpe.glide_range":2,"dj.wash":0.30}),
  ]),
  ("Cinematic Sub & Reese", ["Cinematic", "Bass", "MPE"], [
    ("Monolith Press Reese",  "reese-pair",    "double-notch",  "neuro-clip",       {"osc1.oct":-1,"osc1.detune":0.32,"sub.level":0.82,"sub.direct":1,"env1.atk":0.04,"env1.rel":0.45,"flt.cutoff":420,"flt.res":0.64,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.25,"lfo1.to_amp":0.0,"mpe.press_cut":0.90,"mpe.press_warp":0.78,"mpe.slide_wt":0.80,"fx.dim_mix":0.48,"synth.level":0.54}),
    ("Tectonic Sub Swell",    "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.wt":14,"osc1.pos":0.32,"osc1.oct":-1,"sub.level":0.94,"env1.atk":0.18,"env1.rel":0.60,"flt.cutoff":220,"flt.res":0.22,"lfo1.to_cut":0.10,"lfo1.to_amp":0.0,"mpe.press_cut":0.75,"fx.dist_mode":2,"fx.dist_drive":0.24,"synth.level":0.72}),
    ("Abyssal Drone Bass",    "reese-pair",    "ladder-warm",   "anthem-wide",      {"osc1.oct":-2,"osc1.uni":7,"osc1.detune":0.35,"sub.level":0.75,"sub.direct":1,"env1.atk":0.35,"env1.rel":1.2,"flt.cutoff":310,"flt.res":0.34,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.32,"lfo1.to_amp":0.0,"fx.dim_mix":0.62,"dj.wash":0.42}),
    ("Trailer Brass Sub",     "supersaw-7",    "ladder-warm",   "growl-ott",        {"osc1.oct":-1,"osc1.detune":0.30,"sub.level":0.78,"sub.direct":1,"noise.level":0.0,"synth.level":0.56,"env1.atk":0.05,"env1.rel":0.55,"flt.type":0,"flt.cutoff":260,"flt.drive":0.28,"flt.env_amt":0.55,"env2.dec":0.65,"flt.res":0.22,"lfo1.to_cut":0.08,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.24,"fx.disp_amt":0.0,"fx.ott_depth":0.32,"fx.dim_mix":0.18,"mpe.press_cut":0.85,"mpe.glide_range":2,"dj.wash":0.10}),
    ("Obsidian Glide Sub",    "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.wt":0,"osc1.pos":0.18,"osc1.warp_mode":2,"osc1.warp_amt":0.22,"voice.mode":2,"voice.glide_ms":95,"sub.level":0.92,"flt.cutoff":260,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"mpe.press_cut":0.70,"fx.dist_drive":0.22}),
  ]),
  ("Melodic Trance & Euphoria", ["Trance", "Melodic", "Lead"], [
    ("Euphoria Supersaw",     "supersaw-7",    "ladder-warm",   "anthem-wide",      {"osc1.oct":0,"osc1.detune":0.38,"sub.level":0.0,"noise.level":0.0,"flt.cutoff":6800,"flt.res":0.16,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.ott_depth":0.38,"fx.dim_mix":0.74,"synth.level":0.54,"dj.echo":0.26,"dj.wash":0.38}),
    ("Rolling 16th Trance",   "acid-303",      "ladder-warm",   "clean-sub",        {"osc1.pos":0.15,"osc1.oct":-1,"sub.level":0.80,"sub.direct":1,"env1.atk":0.002,"env1.dec":0.18,"env1.sus":0.28,"env1.rel":0.08,"flt.cutoff":420,"flt.res":0.36,"flt.env_amt":0.78,"env2.dec":0.11,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_drive":0.24,"fx.ott_depth":0.35}),
    ("Uplifting Pluck Arp",   "supersaw-7",    "ladder-warm",   "anthem-wide",      {"osc1.oct":0,"osc1.detune":0.28,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.002,"env1.dec":0.18,"env1.sus":0.05,"env1.rel":0.28,"flt.cutoff":650,"flt.env_amt":0.72,"env2.dec":0.16,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dim_mix":0.62,"synth.level":0.74,"dj.echo":0.42,"dj.wash":0.36}),
    ("Shimmer Anthem Lead",   "supersaw-7",    "ladder-warm",   "colour-min9",      {"osc1.oct":0,"osc1.detune":0.32,"sub.level":0.0,"noise.level":0.0,"voice.mode":2,"voice.glide_ms":35,"flt.cutoff":5400,"flt.res":0.22,"lfo1.to_cut":0.05,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.colour_wet":0.34,"fx.colour_chord":1,"fx.ott_depth":0.38,"synth.level":0.52,"dj.echo":0.30,"dj.wash":0.34}),
    ("Acid Euphoria Line",    "acid-303",      "acid-squelch",  "riddim-diode",     {"osc1.oct":0,"osc1.pos":0.20,"sub.level":0.0,"env1.dec":0.16,"env1.sus":0.12,"flt.cutoff":420,"flt.res":0.84,"flt.env_amt":0.76,"env2.dec":0.15,"lfo1.to_cut":0.15,"lfo1.to_amp":0.0,"fx.dist_drive":0.42,"dj.echo":0.32}),
  ]),
  ("Techno & Warehouse", ["Techno", "Warehouse", "Bass"], [
    ("Warehouse Rumble Sub",  "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.oct":-1,"noise.level":0.18,"sub.level":0.92,"sub.direct":1,"flt.cutoff":155,"flt.res":0.28,"flt.drive":0.42,"lfo1.shape":0,"lfo1.div":2,"lfo1.to_cut":0.18,"lfo1.to_amp":0.15,"fx.dist_mode":0,"fx.dist_drive":0.22,"synth.level":0.74,"dj.wash":0.12}),
    ("Berghain Acid 303",     "acid-303",      "acid-squelch",  "riddim-diode",     {"osc1.oct":-1,"osc1.pos":0.05,"sub.level":0.35,"env1.dec":0.14,"env1.sus":0.10,"flt.cutoff":310,"flt.res":0.88,"flt.env_amt":0.82,"env2.dec":0.13,"lfo1.to_cut":0.12,"lfo1.to_amp":0.0,"fx.dist_mode":3,"fx.dist_drive":0.58}),
    ("Industrial Metal Stab", "fm-inharmonic", "bp-focus",      "tearout-fold",     {"osc1.oct":0,"sub.level":0.0,"env1.atk":0.002,"env1.dec":0.14,"env1.sus":0.02,"env1.rel":0.18,"flt.cutoff":1650,"flt.res":0.72,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_drive":0.66,"dj.echo":0.38,"dj.wash":0.28}),
    ("Dark Chord Techno",     "organ-draw",    "ladder-warm",   "colour-min9",      {"osc1.oct":0,"sub.level":0.0,"env1.atk":0.004,"env1.dec":0.32,"env1.sus":0.22,"env1.rel":0.32,"flt.cutoff":980,"flt.env_amt":0.42,"env2.dec":0.18,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.ott_depth":0.42,"fx.colour_wet":0.58,"fx.colour_chord":0,"dj.echo":0.48,"dj.wash":0.40}),
    ("Hypnotic Modular Pulse","square-four",   "comb-minus",    "neuro-clip",       {"osc1.oct":-1,"sub.level":0.65,"flt.cutoff":320,"flt.res":0.76,"lfo1.shape":3,"lfo1.div":5,"lfo1.to_cut":0.55,"lfo1.to_amp":0.42,"fx.dist_drive":0.48,"dj.echo":0.22}),
  ]),
  ("UKG & Speed Garage", ["UKG", "Garage", "Bass"], [
    ("Speed Garage Donk",     "organ-draw",    "ladder-warm",   "growl-ott",        {"osc1.oct":-1,"osc2.ratio":2.0,"osc1.warp_amt":0.52,"sub.level":0.75,"sub.direct":1,"env1.atk":0.002,"env1.dec":0.22,"env1.sus":0.20,"env1.rel":0.10,"flt.cutoff":1400,"flt.env_amt":0.55,"env2.dec":0.12,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_drive":0.34}),
    ("2-Step Warp Bass",      "reese-pair",    "ladder-warm",   "growl-ott",        {"osc1.oct":-1,"sub.level":0.82,"sub.direct":1,"env3.pitch_amt":-5,"env3.pitch_dec":0.09,"flt.cutoff":540,"flt.res":0.42,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.58,"lfo1.to_amp":0.22,"fx.dist_drive":0.36}),
    ("Silky UKG Min9 Chord",  "organ-draw",    "ladder-warm",   "colour-min9",      {"osc1.oct":0,"sub.level":0.0,"env1.atk":0.004,"env1.dec":0.24,"env1.sus":0.12,"env1.rel":0.30,"flt.cutoff":1850,"flt.res":0.22,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.colour_wet":0.62,"fx.colour_chord":0,"fx.dim_mix":0.54,"dj.echo":0.30}),
    ("Pirate Radio FM Bass",  "fm-2op-vowel",  "ladder-warm",   "clean-sub",        {"osc1.oct":-1,"osc2.ratio":3.0,"osc1.warp_amt":0.54,"sub.level":0.84,"sub.direct":1,"env1.atk":0.002,"env1.dec":0.19,"env1.sus":0.15,"flt.cutoff":920,"flt.env_amt":0.48,"env2.dec":0.14,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_drive":0.32}),
    ("Velvet Garage Sub",     "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.wt":14,"osc1.pos":0.26,"osc1.oct":-1,"voice.mode":2,"voice.glide_ms":55,"sub.level":0.92,"flt.cutoff":230,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_mode":2,"fx.dist_drive":0.26}),
  ]),
  ("Liquid & Neuro DnB", ["DnB", "Neuro", "Bass"], [
    ("Liquid Deep Roller",    "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.wt":14,"osc1.pos":0.24,"osc1.oct":-1,"voice.mode":2,"voice.glide_ms":48,"sub.level":0.94,"flt.cutoff":240,"flt.res":0.22,"lfo1.shape":0,"lfo1.div":2,"lfo1.to_cut":0.16,"lfo1.to_amp":0.0,"fx.dist_mode":2,"fx.dist_drive":0.28,"synth.level":0.72}),
    ("Surgical Neuro Morph",  "reese-pair",    "double-notch",  "neuro-clip",       {"osc1.oct":-1,"osc1.detune":0.34,"sub.level":0.85,"sub.direct":1,"flt.cutoff":520,"flt.res":0.78,"lfo1.shape":1,"lfo1.div":1,"lfo1.to_cut":0.75,"lfo1.to_wt":0.55,"lfo1.to_amp":0.0,"mpe.press_cut":0.80,"mpe.slide_wt":0.75,"fx.disp_amt":0.62,"fx.dim_mix":0.14}),
    ("Foghorn Tear Bass",     "chainsaw-sync", "bp-focus",      "growl-ott",        {"osc1.oct":-1,"sub.level":0.78,"sub.direct":1,"env3.pitch_amt":-7,"env3.pitch_dec":0.12,"flt.cutoff":860,"flt.res":0.62,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.28,"lfo1.to_amp":0.0,"fx.dist_mode":2,"fx.dist_drive":0.64,"fx.ott_depth":0.80}),
    ("Atmospheric DnB Pad",   "glass-fm",      "ladder-warm",   "expressive-clean", {"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.26,"osc1.warp_amt":0.24,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.55,"env1.rel":1.6,"flt.cutoff":1950,"flt.res":0.22,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.22,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.10,"fx.disp_amt":0.0,"fx.ott_depth":0.22,"fx.colour_wet":0.45,"fx.colour_chord":4,"fx.colour_follow":1,"fx.dim_mix":0.44,"synth.level":0.72,"dj.echo":0.32,"dj.wash":0.56}),
    ("Amen Break Sub",        "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.wt":14,"osc1.pos":0.30,"osc1.oct":-1,"sub.level":0.94,"env3.pitch_amt":12,"env3.pitch_dec":0.032,"flt.cutoff":210,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_mode":2,"fx.dist_drive":0.34}),
  ]),
  ("Hyperpop & Future Bass", ["Hyperpop", "FutureBass", "Lead"], [
    ("Hyperpop Formant Lead", "fm-2op-vowel",  "vowel-formant", "colour-min9",      {"osc1.wt":5,"osc1.oct":0,"osc1.warp_amt":0.28,"osc2.ratio":2.0,"sub.level":0.0,"noise.level":0.0,"voice.mode":2,"voice.glide_ms":28,"flt.cutoff":1450,"flt.res":0.58,"lfo1.to_cut":0.12,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.22,"fx.disp_amt":0.15,"fx.colour_wet":0.38,"fx.colour_chord":1,"fx.ott_depth":0.36,"synth.level":0.64,"mpe.slide_wt":0.88}),
    ("Future Bass Saw Stack", "supersaw-7",    "ladder-warm",   "anthem-wide",      {"osc1.oct":0,"osc1.detune":0.38,"sub.level":0.0,"noise.level":0.0,"flt.cutoff":2400,"flt.res":0.24,"lfo1.shape":1,"lfo1.div":4,"lfo1.to_cut":0.62,"lfo1.to_amp":0.52,"fx.ott_depth":0.68,"fx.dim_mix":0.74}),
    ("Glitch Crystal Pluck",  "glass-fm",      "bp-focus",      "laser-disperser",  {"osc1.oct":0,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.001,"env1.dec":0.14,"env1.sus":0.04,"env1.rel":0.22,"env3.pitch_amt":12,"env3.pitch_dec":0.025,"flt.cutoff":2600,"flt.res":0.48,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"dj.echo":0.30}),
    ("Bubblegum FM Lead",     "glass-fm",      "ladder-warm",   "anthem-wide",      {"osc1.oct":0,"osc1.warp_mode":5,"osc1.warp_amt":0.48,"sub.level":0.0,"noise.level":0.0,"env3.pitch_amt":7,"env3.pitch_dec":0.028,"flt.cutoff":4800,"flt.res":0.24,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.ott_depth":0.34,"fx.dim_mix":0.34,"synth.level":0.66,"dj.echo":0.28}),
    ("Neon Chord Bloom",      "supersaw-7",    "ladder-warm",   "colour-min9",      {"osc1.oct":0,"osc1.detune":0.34,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.12,"env1.rel":0.75,"flt.cutoff":900,"flt.env_amt":0.68,"env2.dec":0.55,"lfo1.to_cut":0.08,"lfo1.to_amp":0.0,"fx.colour_wet":0.44,"fx.colour_chord":0,"fx.dim_mix":0.72,"dj.wash":0.36}),
  ]),
  ("Soundscapes & FX", ["Soundscape", "FX", "Ambient"], [
    ("HypnoComb Space Drone", "raw-saw-hc",    "ladder-warm",   "hypnocomb-ott",    {"osc1.oct":0,"sub.level":0.08,"noise.level":0.0,"env1.atk":0.60,"env1.rel":1.8,"flt.cutoff":4800,"flt.res":0.22,"lfo1.shape":0,"lfo1.div":0,"lfo1.to_cut":0.20,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.14,"fx.ott_depth":0.36,"fx.hc_stack":2,"fx.hc_stretch":42.0,"fx.hc_delay":3.6,"fx.hc_phase":0.45,"fx.hc_width":18,"fx.hc_fb":0.0,"fx.hc_rate":0.65,"fx.hc_lfo_amt":0.75,"synth.level":0.66,"mpe.press_cut":0.75,"mpe.slide_cut":0.70,"mpe.slide_wt":0.65,"dj.wash":0.42}),
    ("Prism Granular Mist",   "glass-fm",      "double-notch",  "expressive-clean", {"osc1.wt":15,"osc1.pos":0.58,"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.40,"osc1.warp_amt":0.18,"sub.level":0.0,"noise.level":0.0,"env1.atk":0.55,"env1.rel":1.9,"flt.cutoff":1150,"flt.res":0.68,"lfo1.shape":5,"lfo1.div":1,"lfo1.to_cut":0.55,"lfo1.to_wt":0.75,"lfo1.to_amp":0.0,"fx.colour_wet":0.40,"fx.colour_chord":4,"fx.colour_follow":1,"fx.dim_mix":0.48,"synth.level":0.72,"dj.echo":0.46,"dj.wash":0.62}),
    ("Cybernetic Riser Sweep","chainsaw-sync", "bp-focus",      "hypnocomb-ott",    {"osc1.oct":0,"sub.level":0.0,"noise.level":0.28,"env1.atk":0.85,"env1.rel":0.80,"env3.pitch_amt":-12,"env3.pitch_dec":0.45,"flt.cutoff":1800,"flt.res":0.62,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.65,"lfo1.to_amp":0.0,"fx.hc_mix":0.65,"fx.hc_stretch":68.0,"fx.hc_width":14,"dj.wash":0.48}),
    ("Subsonic Impact Boom",  "sub-pure",      "ladder-sub",    "clean-sub",        {"osc1.oct":-1,"noise.level":0.18,"sub.level":0.76,"sub.direct":1,"synth.level":0.62,"env1.atk":0.002,"env1.dec":1.8,"env1.sus":0.0,"env1.rel":1.4,"env3.pitch_amt":24,"env3.pitch_dec":0.22,"flt.cutoff":260,"flt.env_amt":0.65,"env2.dec":0.35,"lfo1.to_cut":0.0,"lfo1.to_amp":0.0,"fx.dist_mode":0,"fx.dist_drive":0.20,"dj.wash":0.12}),
    ("Alien Telemetry FX",    "fm-inharmonic", "comb-plus",     "laser-disperser",  {"osc1.oct":0,"sub.level":0.0,"flt.cutoff":980,"flt.res":0.80,"lfo1.shape":5,"lfo1.div":5,"lfo1.to_cut":0.78,"lfo1.to_wt":0.82,"lfo1.to_warp":0.72,"lfo1.to_amp":0.20,"dj.echo":0.54,"dj.wash":0.44}),
  ]),
  ("Dubstep Mode · Push 3 Live", ["Dubstep", "Push3", "Live"], [
    ("Push3 Brostep Yoi King", "fm-2op-vowel",  "vowel-formant", "growl-ott",        {"dub.mode":1,"dub.mseg_shape":1,"dub.feel_lock":0,"dub.midi_auto":1,"dub.flt2_type":1,"dub.flt2_cutoff":1150,"dub.flt2_res":0.68,"dub.mb_dist":0.68,"dub.yoi_crush":0.34,"dub.sub_drive":0.38,"dub.lfo2_div":1,"dub.lfo2_amt":0.52,"voice.mode":2,"voice.glide_ms":32}),
    ("Push3 Trench Riddim",    "square-four",   "comb-minus",    "riddim-diode",     {"dub.mode":2,"dub.mseg_shape":2,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.warp_mode":8,"osc1.warp_amt":0.54,"dub.flt2_type":4,"dub.flt2_cutoff":540,"dub.flt2_res":0.74,"dub.mb_dist":0.55,"dub.riddim_room":0.56,"fx.hc_mix":0.40,"lfo1.to_amp":0.60,"voice.mode":2}),
    ("Push3 Tearout Gunner",   "fm-inharmonic", "scream-heavy",  "tearout-fold",     {"dub.mode":3,"dub.mseg_shape":3,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.warp_mode":7,"osc1.warp_amt":0.68,"osc2.ratio":3.41,"env3.pitch_amt":24,"env3.pitch_dec":0.042,"dub.flt2_type":2,"dub.flt2_cutoff":1380,"dub.flt2_res":0.74,"dub.mb_dist":0.78,"dub.freq_shift":42.0,"dub.riddim_room":0.48,"dub.sub_drive":0.45,"voice.mode":1}),
    ("Push3 Colour Crystal",   "glass-fm",      "vowel-formant", "colour-min9",      {"dub.mode":4,"dub.mseg_shape":5,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.uni":5,"osc1.detune":0.24,"dub.flt2_type":1,"dub.flt2_cutoff":1450,"dub.mb_dist":0.38,"fx.colour_wet":0.78,"fx.colour_chord":0,"fx.colour_follow":1,"fx.dim_mix":0.62,"fx.ott_depth":0.74}),
    ("Push3 Neuro Split Reese","reese-pair",    "double-notch",  "neuro-clip",       {"dub.mode":5,"dub.mseg_shape":4,"dub.feel_lock":0,"dub.midi_auto":1,"dub.flt2_type":5,"dub.flt2_cutoff":820,"dub.flt2_res":0.78,"dub.mb_dist":0.64,"dub.sub_drive":0.52,"dub.lfo2_div":0,"dub.lfo2_amt":0.65,"voice.mode":2,"voice.glide_ms":72}),
    ("Push3 Deep 140 Weight",  "sub-pure",      "ladder-sub",    "clean-sub",        {"dub.mode":6,"dub.mseg_shape":9,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.wt":14,"osc1.pos":0.32,"dub.sub_drive":0.58,"flt.cutoff":260,"flt.res":0.32,"lfo1.to_cut":0.48,"voice.mode":2,"voice.glide_ms":55}),
    ("Push3 Live Morph Weapon","fm-2op-vowel",  "scream-heavy",  "growl-ott",        {"dub.mode":7,"dub.mseg_shape":7,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.warp_mode":8,"osc1.warp_amt":0.48,"dub.flt2_type":1,"dub.flt2_cutoff":1050,"dub.flt2_res":0.65,"dub.mb_dist":0.52,"dub.riddim_room":0.28,"dub.sub_drive":0.36,"dub.lfo2_div":2,"dub.lfo2_amt":0.45}),
    ("Triplet Riddim Laser",   "hollow-comb",   "comb-plus",     "laser-disperser",  {"dub.mode":2,"dub.mseg_shape":6,"dub.feel_lock":1,"dub.midi_auto":1,"dub.flt2_type":3,"dub.flt2_cutoff":640,"dub.flt2_res":0.76,"dub.riddim_room":0.50,"dub.freq_shift":-28.0,"fx.disp_amt":0.85,"lfo1.to_amp":0.55}),
    ("Bode Ring Metallic",     "chainsaw-sync", "bp-focus",      "tearout-fold",     {"dub.mode":3,"dub.mseg_shape":8,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.warp_mode":7,"osc1.warp_amt":0.78,"osc2.ratio":2.73,"dub.flt2_type":2,"dub.flt2_cutoff":1600,"dub.freq_shift":92.0,"dub.riddim_room":0.58,"dub.mb_dist":0.72}),
    ("Talking Monster Talkbox","fm-2op-vowel",  "vowel-formant", "growl-ott",        {"dub.mode":1,"dub.mseg_shape":7,"dub.feel_lock":0,"dub.midi_auto":1,"osc1.wt":5,"osc1.pos":0.55,"dub.flt2_type":1,"dub.flt2_cutoff":980,"dub.flt2_res":0.78,"dub.yoi_crush":0.48,"dub.mb_dist":0.62,"dub.lfo2_div":3,"dub.lfo2_amt":0.60}),
    ("Future Riddim Prism",    "glass-fm",      "comb-minus",    "colour-min9",      {"dub.mode":4,"dub.mseg_shape":2,"dub.feel_lock":0,"dub.midi_auto":1,"dub.flt2_type":4,"dub.flt2_cutoff":720,"dub.riddim_room":0.35,"fx.colour_wet":0.76,"fx.colour_chord":4,"fx.disp_amt":0.68,"lfo1.to_amp":0.48}),
    ("Deathstep Sub Shredder", "chainsaw-sync", "scream-heavy",  "tearout-fold",     {"dub.mode":3,"dub.mseg_shape":3,"dub.feel_lock":0,"dub.midi_auto":1,"dub.flt2_type":6,"dub.flt2_cutoff":240,"dub.flt2_res":0.72,"dub.mb_dist":0.86,"dub.freq_shift":-64.0,"dub.riddim_room":0.62,"dub.sub_drive":0.55}),
  ]),
  ("Coupled-Mod Dubstep Lab", ["AI-Remix", "Coupled", "Dubstep"], [
    ("Coupled Yoi Growl",         "fm-2op-vowel",  "vowel-formant", "growl-ott",        {"dub.mode":1,"dub.mseg_shape":1,"macro.5":0.55,"osc1.wt":1,"osc1.pos":0.42,"osc1.uni":2,"osc1.detune":0.14,"osc1.warp_mode":1,"osc1.warp_amt":0.62,"osc2.wave":0,"osc2.ratio":4.0,"osc2.fb":0.34,"sub.level":0.90,"sub.direct":1,"flt.cutoff":540,"flt.res":0.74,"flt.drive":0.52,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.74,"lfo1.to_wt":0.58,"lfo1.to_warp":0.64,"lfo1.to_amp":0.64,"dub.flt2_type":1,"dub.flt2_cutoff":1080,"dub.flt2_res":0.76,"dub.yoi_crush":0.52,"dub.mb_dist":0.68,"dub.sub_drive":0.50,"dub.lfo2_div":2,"dub.lfo2_amt":0.58,"fx.dist_mode":2,"fx.dist_drive":0.58,"fx.disp_amt":0.44,"fx.ott_depth":0.78,"voice.mode":2,"voice.glide_ms":28}),
    ("FM Call-Response Growl",    "fm-inharmonic", "scream-heavy",  "neuro-clip",       {"dub.mode":1,"dub.mseg_shape":5,"macro.5":0.40,"osc1.wt":2,"osc1.pos":0.58,"osc1.uni":2,"osc1.detune":0.10,"osc1.warp_mode":1,"osc1.warp_amt":0.74,"osc2.wave":2,"osc2.ratio":3.0,"osc2.fb":0.46,"sub.level":0.88,"sub.direct":1,"env3.pitch_amt":-7,"env3.pitch_dec":0.065,"flt.cutoff":980,"flt.res":0.62,"flt.drive":0.58,"lfo1.shape":1,"lfo1.div":2,"lfo1.to_cut":0.72,"lfo1.to_wt":0.52,"lfo1.to_warp":0.70,"lfo1.to_amp":0.68,"dub.flt2_type":2,"dub.flt2_cutoff":1420,"dub.flt2_res":0.70,"dub.mb_dist":0.74,"dub.sub_drive":0.46,"dub.lfo2_div":3,"dub.lfo2_amt":-0.62,"fx.dist_mode":3,"fx.dist_drive":0.60,"fx.disp_amt":0.56,"fx.ott_depth":0.80,"voice.mode":1}),
    ("Riddim Colour Comb",        "square-four",   "comb-minus",    "colour-min9",      {"dub.mode":4,"dub.mseg_shape":2,"macro.5":0.40,"osc1.wt":4,"osc1.pos":0.34,"osc1.uni":1,"osc1.detune":0.0,"osc1.warp_mode":8,"osc1.warp_amt":0.48,"sub.level":0.86,"sub.direct":1,"flt.cutoff":340,"flt.res":0.76,"flt.keytrack":1.0,"lfo1.shape":3,"lfo1.div":2,"lfo1.to_cut":0.62,"lfo1.to_wt":0.30,"lfo1.to_warp":0.45,"lfo1.to_amp":0.84,"dub.flt2_type":4,"dub.flt2_cutoff":620,"dub.flt2_res":0.68,"dub.riddim_room":0.38,"dub.mb_dist":0.42,"dub.sub_drive":0.45,"fx.dist_mode":2,"fx.dist_drive":0.36,"fx.colour_wet":0.80,"fx.colour_chord":0,"fx.colour_follow":1,"fx.disp_amt":0.52,"fx.ott_depth":0.74,"fx.dim_mix":0.48}),
    ("Deep UK 140 Liquid Reese",  "reese-pair",    "ladder-warm",   "clean-sub",        {"dub.mode":6,"dub.mseg_shape":4,"macro.5":0.25,"osc1.wt":7,"osc1.pos":0.36,"osc1.uni":5,"osc1.detune":0.26,"osc1.warp_mode":2,"osc1.warp_amt":0.22,"sub.level":0.95,"sub.direct":1,"flt.cutoff":310,"flt.res":0.38,"flt.drive":0.36,"lfo1.shape":0,"lfo1.div":1,"lfo1.to_cut":0.46,"lfo1.to_wt":0.35,"lfo1.to_warp":0.20,"lfo1.to_amp":0.08,"dub.flt2_type":0,"dub.sub_drive":0.62,"fx.dist_mode":0,"fx.dist_drive":0.30,"fx.disp_amt":0.16,"fx.ott_depth":0.24,"fx.dim_mix":0.22,"voice.mode":2,"voice.glide_ms":78}),
    ("Neuro Reese Notch Swell",   "reese-pair",    "double-notch",  "neuro-clip",       {"dub.mode":5,"dub.mseg_shape":4,"macro.5":0.25,"osc1.wt":7,"osc1.pos":0.48,"osc1.uni":5,"osc1.detune":0.34,"osc1.warp_mode":2,"osc1.warp_amt":0.44,"sub.level":0.90,"sub.direct":1,"flt.cutoff":340,"flt.res":0.90,"flt.drive":0.38,"lfo1.shape":0,"lfo1.div":1,"lfo1.to_cut":0.82,"lfo1.to_wt":0.64,"lfo1.to_warp":0.54,"lfo1.to_amp":0.0,"dub.flt2_type":5,"dub.flt2_cutoff":880,"dub.flt2_res":0.90,"dub.lfo2_div":1,"dub.lfo2_amt":-0.88,"dub.mb_dist":0.56,"dub.sub_drive":0.55,"fx.dist_mode":2,"fx.dist_drive":0.46,"fx.disp_amt":0.58,"fx.ott_depth":0.64,"fx.dim_mix":0.40,"voice.mode":2,"voice.glide_ms":85}),
    ("Tearout Gun Stomp",         "chainsaw-sync", "scream-heavy",  "tearout-fold",     {"dub.mode":3,"dub.mseg_shape":3,"macro.5":0.72,"osc1.wt":10,"osc1.pos":0.68,"osc1.uni":3,"osc1.detune":0.16,"osc1.warp_mode":1,"osc1.warp_amt":0.68,"osc2.wave":2,"osc2.ratio":2.0,"osc2.fb":0.55,"noise.level":0.10,"sub.level":0.95,"sub.direct":1,"env3.pitch_amt":18,"env3.pitch_dec":0.038,"flt.cutoff":680,"flt.res":0.42,"flt.drive":0.74,"lfo1.shape":3,"lfo1.div":5,"lfo1.to_cut":0.74,"lfo1.to_warp":0.62,"lfo1.to_amp":0.84,"dub.flt2_type":2,"dub.flt2_cutoff":820,"dub.flt2_res":0.50,"dub.mb_dist":0.88,"dub.freq_shift":28.0,"dub.riddim_room":0.56,"dub.sub_drive":0.72,"fx.dist_mode":1,"fx.dist_drive":0.78,"fx.disp_amt":0.26,"fx.disp_freq":340,"fx.ott_depth":0.86,"voice.mode":1}),
    ("Coupled Vowel Formant",     "fm-2op-vowel",  "vowel-formant", "growl-ott",        {"dub.mode":7,"dub.mseg_shape":7,"macro.5":0.40,"osc1.wt":5,"osc1.pos":0.40,"osc1.uni":2,"osc1.detune":0.10,"osc1.warp_mode":8,"osc1.warp_amt":0.68,"osc2.ratio":2.0,"sub.level":0.86,"sub.direct":1,"flt.cutoff":760,"flt.res":0.74,"flt.drive":0.30,"lfo1.shape":1,"lfo1.div":2,"lfo1.to_cut":0.72,"lfo1.to_wt":0.78,"lfo1.to_warp":0.66,"lfo1.to_amp":0.42,"dub.flt2_type":1,"dub.flt2_cutoff":1180,"dub.flt2_res":0.78,"dub.yoi_crush":0.06,"dub.mb_dist":0.46,"dub.sub_drive":0.38,"dub.lfo2_div":4,"dub.lfo2_amt":0.72,"fx.dist_mode":0,"fx.dist_drive":0.38,"fx.disp_amt":0.74,"fx.disp_freq":520,"fx.disp_pinch":2.8,"fx.colour_wet":0.24,"fx.colour_chord":0,"fx.colour_follow":1,"fx.ott_depth":0.72,"fx.dim_mix":0.34,"voice.mode":2,"voice.glide_ms":42}),
    ("Disperser Laser Sub",       "sub-pure",      "acid-squelch",  "laser-disperser",  {"dub.mode":6,"dub.mseg_shape":2,"macro.5":0.55,"osc1.wt":14,"osc1.pos":0.42,"osc1.uni":1,"osc1.warp_mode":2,"osc1.warp_amt":0.35,"sub.level":0.94,"sub.direct":1,"env3.pitch_amt":26,"env3.pitch_dec":0.052,"flt.cutoff":680,"flt.res":0.48,"flt.drive":0.42,"flt.env_amt":0.72,"env2.dec":0.085,"lfo1.shape":2,"lfo1.div":3,"lfo1.to_cut":0.54,"lfo1.to_amp":0.28,"dub.sub_drive":0.60,"fx.dist_mode":1,"fx.dist_drive":0.46,"fx.disp_amt":0.98,"fx.disp_freq":240,"fx.disp_pinch":3.8,"fx.colour_wet":0.0,"fx.ott_depth":0.64,"voice.mode":2,"voice.glide_ms":38}),
    ("Metallic Bode Ring Growl",  "fm-inharmonic", "comb-minus",    "riddim-diode",     {"dub.mode":2,"dub.mseg_shape":8,"dub.feel_lock":1,"macro.5":0.62,"osc1.wt":2,"osc1.pos":0.66,"osc1.uni":1,"osc1.detune":0.0,"osc1.warp_mode":7,"osc1.warp_amt":0.78,"osc2.wave":0,"osc2.ratio":2.73,"osc2.fb":0.28,"sub.level":0.88,"sub.direct":1,"flt.cutoff":310,"flt.res":0.78,"flt.keytrack":1.0,"lfo1.shape":3,"lfo1.div":4,"lfo1.to_cut":0.64,"lfo1.to_warp":0.62,"lfo1.to_amp":0.82,"dub.flt2_type":3,"dub.flt2_cutoff":740,"dub.flt2_res":0.72,"dub.freq_shift":92.0,"dub.riddim_room":0.60,"dub.mb_dist":0.62,"dub.sub_drive":0.44,"fx.dist_mode":3,"fx.dist_drive":0.46,"fx.disp_amt":0.48,"fx.ott_depth":0.74,"voice.mode":1}),
    ("Melodic Anthem Supersaw",   "supersaw-7",    "ladder-warm",   "anthem-wide",      {"dub.mode":0,"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.36,"sub.level":0.0,"noise.level":0.04,"env1.atk":0.016,"env1.rel":0.45,"flt.cutoff":2600,"flt.res":0.18,"flt.drive":0.22,"lfo1.shape":1,"lfo1.div":2,"lfo1.to_cut":0.46,"lfo1.to_amp":0.42,"fx.dist_mode":0,"fx.dist_drive":0.18,"fx.colour_wet":0.14,"fx.colour_chord":0,"fx.colour_follow":1,"fx.ott_depth":0.54,"fx.dim_mix":0.78,"dj.wash":0.30}),
    ("Triple-Rate Wobble Switch", "fm-2op-vowel",  "scream-heavy",  "growl-ott",        {"dub.mode":1,"dub.mseg_shape":6,"dub.feel_lock":1,"lfo1.rate_seq":2,"osc1.wt":1,"osc1.pos":0.50,"osc1.uni":3,"osc1.detune":0.18,"osc1.warp_mode":1,"osc1.warp_amt":0.56,"osc2.ratio":2.0,"sub.level":0.92,"sub.direct":1,"flt.cutoff":460,"flt.res":0.64,"flt.drive":0.56,"lfo1.shape":1,"lfo1.div":4,"lfo1.to_cut":0.76,"lfo1.to_wt":0.48,"lfo1.to_warp":0.55,"lfo1.to_amp":0.62,"dub.flt2_type":2,"dub.flt2_cutoff":960,"dub.flt2_res":0.68,"dub.lfo2_div":1,"dub.lfo2_amt":0.48,"dub.mb_dist":0.64,"dub.sub_drive":0.56,"fx.dist_mode":2,"fx.dist_drive":0.54,"fx.disp_amt":0.52,"fx.ott_depth":0.76,"voice.mode":2,"voice.glide_ms":30}),
    ("Pre-Drop Harmonic Riser",   "supersaw-7",    "ladder-warm",   "colour-min9",      {"dub.mode":0,"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.38,"osc1.warp_mode":3,"osc1.warp_amt":0.42,"sub.level":0.0,"noise.level":0.20,"mpe.glide_range":24,"env1.atk":0.35,"env1.rel":0.95,"env3.pitch_amt":-12,"env3.pitch_dec":0.50,"flt.cutoff":420,"flt.res":0.42,"flt.drive":0.28,"flt.env_amt":0.85,"env2.dec":2.0,"lfo1.shape":1,"lfo1.div":2,"lfo1.rate_seq":0,"lfo1.to_cut":0.34,"lfo1.to_warp":0.38,"lfo1.to_amp":0.32,"dub.freq_shift":0.0,"fx.dist_mode":0,"fx.dist_drive":0.26,"fx.colour_wet":0.44,"fx.colour_chord":0,"fx.colour_follow":1,"fx.hc_mix":0.26,"fx.hc_stack":1,"fx.hc_stretch":32.0,"fx.hc_rate":0.45,"fx.hc_lfo_amt":0.80,"fx.ott_depth":0.58,"fx.dim_mix":0.84,"dj.echo":0.40,"dj.wash":0.64}),
  ]),
  ("Sunburst FM Dubstep Lab", ["AI-Remix", "Sunburst", "Dubstep"], [
    ("Sunburst Melodic FM Growl", "fm-2op-vowel",  "vowel-formant", "growl-ott",        {"dub.mode":1,"dub.mseg_shape":1,"macro.5":0.55,"osc1.wt":1,"osc1.pos":0.46,"osc1.uni":3,"osc1.detune":0.20,"osc1.warp_mode":1,"osc1.warp_amt":0.64,"osc2.wave":0,"osc2.ratio":2.0,"osc2.fb":0.32,"sub.level":0.92,"sub.direct":1,"flt.cutoff":420,"flt.res":0.68,"flt.drive":0.50,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.76,"lfo1.to_wt":0.56,"lfo1.to_warp":0.60,"lfo1.to_amp":0.58,"dub.flt2_type":1,"dub.flt2_cutoff":1110,"dub.flt2_res":0.74,"dub.mb_dist":0.64,"dub.sub_drive":0.52,"dub.lfo2_div":2,"dub.lfo2_amt":0.55,"fx.dist_mode":2,"fx.dist_drive":0.56,"fx.disp_amt":0.48,"fx.ott_depth":0.80,"fx.dim_mix":0.58,"voice.mode":2,"voice.glide_ms":30}),
    ("Sunburst Melodic Gap Chord","supersaw-7",    "ladder-warm",   "anthem-wide",      {"dub.mode":0,"dub.flt2_type":0,"osc1.oct":0,"osc1.uni":7,"osc1.detune":0.34,"osc1.warp_mode":3,"osc1.warp_amt":0.14,"sub.level":0.0,"noise.level":0.04,"env1.atk":0.012,"env1.rel":0.42,"flt.cutoff":3600,"flt.res":0.18,"flt.drive":0.18,"lfo1.shape":1,"lfo1.div":2,"lfo1.to_cut":0.36,"lfo1.to_amp":0.38,"fx.dist_mode":0,"fx.dist_drive":0.16,"fx.colour_wet":0.24,"fx.colour_chord":1,"fx.colour_follow":1,"fx.ott_depth":0.54,"fx.dim_mix":0.80,"dj.echo":0.26,"dj.wash":0.34}),
    ("Sunburst Riddim Yoi-Yoi",   "fm-2op-vowel",  "vowel-formant", "growl-ott",        {"dub.mode":1,"dub.mseg_shape":7,"macro.5":0.55,"osc1.wt":5,"osc1.pos":0.52,"osc1.uni":2,"osc1.detune":0.12,"osc1.warp_mode":1,"osc1.warp_amt":0.66,"osc2.wave":0,"osc2.ratio":4.0,"osc2.fb":0.36,"sub.level":0.94,"sub.direct":1,"flt.cutoff":700,"flt.res":0.78,"flt.drive":0.52,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.74,"lfo1.to_wt":0.68,"lfo1.to_warp":0.62,"lfo1.to_amp":0.72,"dub.flt2_type":1,"dub.flt2_cutoff":1045,"dub.flt2_res":0.82,"dub.yoi_crush":0.48,"dub.mb_dist":0.66,"dub.sub_drive":0.54,"dub.lfo2_div":4,"dub.lfo2_amt":0.62,"fx.dist_mode":2,"fx.dist_drive":0.58,"fx.disp_amt":0.52,"fx.ott_depth":0.82,"fx.dim_mix":0.50,"voice.mode":1}),
    ("Sunburst Triplet Chop",     "square-four",   "comb-minus",    "riddim-diode",     {"dub.mode":2,"dub.mseg_shape":6,"dub.feel_lock":1,"macro.5":0.62,"osc1.wt":4,"osc1.pos":0.40,"osc1.uni":1,"osc1.detune":0.0,"osc1.warp_mode":8,"osc1.warp_amt":0.54,"sub.level":0.90,"sub.direct":1,"flt.cutoff":380,"flt.res":0.78,"flt.keytrack":1.0,"lfo1.shape":3,"lfo1.div":4,"lfo1.to_cut":0.64,"lfo1.to_warp":0.52,"lfo1.to_amp":0.84,"dub.flt2_type":3,"dub.flt2_cutoff":960,"dub.flt2_res":0.74,"dub.riddim_room":0.48,"dub.mb_dist":0.58,"dub.sub_drive":0.50,"fx.dist_mode":3,"fx.dist_drive":0.48,"fx.disp_amt":0.56,"fx.ott_depth":0.78,"fx.dim_mix":0.52,"voice.mode":1}),
    ("Sunburst Robot Talker FM",  "fm-inharmonic", "vowel-formant", "neuro-clip",       {"dub.mode":1,"dub.mseg_shape":7,"dub.feel_lock":1,"lfo1.rate_seq":2,"osc1.wt":1,"osc1.pos":0.58,"osc1.uni":2,"osc1.detune":0.14,"osc1.warp_mode":1,"osc1.warp_amt":0.72,"osc2.wave":2,"osc2.ratio":3.0,"osc2.fb":0.48,"sub.level":0.90,"sub.direct":1,"env3.pitch_amt":-7,"env3.pitch_dec":0.055,"flt.cutoff":700,"flt.res":0.74,"flt.drive":0.58,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.76,"lfo1.to_wt":0.64,"lfo1.to_warp":0.68,"lfo1.to_amp":0.66,"dub.flt2_type":1,"dub.flt2_cutoff":1110,"dub.flt2_res":0.78,"dub.yoi_crush":0.36,"dub.mb_dist":0.72,"dub.sub_drive":0.50,"fx.dist_mode":3,"fx.dist_drive":0.60,"fx.disp_amt":0.58,"fx.ott_depth":0.82,"fx.dim_mix":0.58,"voice.mode":1}),
    ("Sunburst Laser Gap Screech","chainsaw-sync", "scream-heavy",  "tearout-fold",     {"dub.mode":3,"dub.mseg_shape":1,"macro.5":0.55,"osc1.wt":10,"osc1.pos":0.64,"osc1.oct":0,"osc1.uni":3,"osc1.detune":0.20,"osc1.warp_mode":1,"osc1.warp_amt":0.68,"osc2.wave":2,"osc2.ratio":2.0,"osc2.fb":0.45,"noise.level":0.08,"sub.level":0.0,"env3.pitch_amt":19,"env3.pitch_dec":0.065,"flt.cutoff":2200,"flt.res":0.38,"flt.drive":0.62,"flt.env_amt":0.68,"env2.dec":0.11,"lfo1.shape":1,"lfo1.div":3,"lfo1.to_cut":0.64,"lfo1.to_warp":0.58,"lfo1.to_amp":0.56,"dub.flt2_type":2,"dub.flt2_cutoff":2600,"dub.flt2_res":0.44,"dub.mb_dist":0.64,"dub.riddim_room":0.26,"fx.dist_mode":1,"fx.dist_drive":0.68,"fx.disp_amt":0.34,"fx.disp_freq":420,"fx.disp_pinch":2.2,"fx.ott_depth":0.82,"fx.dim_mix":0.64,"dj.echo":0.34,"voice.mode":1}),
    ("Sunburst Acid Roll",        "acid-303",      "acid-squelch",  "growl-ott",        {"synth.level":0.60,"dub.mode":1,"dub.mseg_shape":2,"macro.5":0.65,"osc1.wt":6,"osc1.pos":0.32,"osc1.uni":1,"osc1.warp_mode":2,"osc1.warp_amt":0.38,"sub.level":0.84,"sub.direct":1,"flt.cutoff":630,"flt.res":0.82,"flt.drive":0.54,"flt.env_amt":0.74,"lfo1.shape":1,"lfo1.div":5,"lfo1.to_cut":0.72,"lfo1.to_amp":0.44,"dub.flt2_type":1,"dub.flt2_cutoff":1330,"dub.flt2_res":0.78,"dub.lfo2_div":4,"dub.lfo2_amt":0.56,"fx.ott_depth":0.72,"fx.dim_mix":0.42,"dj.echo":0.10,"voice.mode":2,"voice.glide_ms":48}),
    ("Sunburst Neuro Mid-Rip",    "reese-pair",    "double-notch",  "neuro-clip",       {"dub.mode":5,"dub.mseg_shape":4,"macro.5":0.48,"osc1.wt":7,"osc1.pos":0.52,"osc1.uni":5,"osc1.detune":0.30,"osc1.warp_mode":2,"osc1.warp_amt":0.46,"sub.level":0.92,"sub.direct":1,"flt.cutoff":990,"flt.res":0.76,"flt.drive":0.48,"lfo1.shape":0,"lfo1.div":3,"lfo1.to_cut":0.68,"lfo1.to_wt":0.54,"lfo1.to_warp":0.48,"dub.flt2_type":5,"dub.flt2_cutoff":1650,"dub.flt2_res":0.82,"dub.lfo2_div":2,"dub.lfo2_amt":-0.72,"dub.mb_dist":0.66,"dub.sub_drive":0.52,"fx.ott_depth":0.76,"fx.dim_mix":0.44,"voice.mode":2,"voice.glide_ms":64}),
    ("Psy-Dub Round Analog Sub",  "sub-pure",      "ladder-sub",    "clean-sub",        {"dub.mode":6,"dub.mseg_shape":9,"macro.5":0.30,"osc1.wt":14,"osc1.pos":0.20,"osc1.uni":1,"sub.level":0.96,"sub.direct":1,"flt.cutoff":240,"flt.res":0.24,"flt.drive":0.26,"lfo1.shape":0,"lfo1.div":2,"lfo1.to_cut":0.38,"lfo1.to_amp":0.18,"dub.sub_drive":0.48,"fx.dist_mode":0,"fx.dist_drive":0.18,"fx.ott_depth":0.22,"dj.echo":0.28,"dj.wash":0.22,"voice.mode":2,"voice.glide_ms":62}),
    ("Psy-Dub Bubbly Acid",       "acid-303",      "acid-squelch",  "anthem-wide",      {"synth.level":0.62,"dub.mode":0,"osc1.oct":0,"osc1.wt":6,"osc1.pos":0.28,"osc1.uni":1,"sub.level":0.0,"env1.dec":0.16,"env1.sus":0.12,"flt.cutoff":540,"flt.res":0.78,"flt.drive":0.32,"flt.env_amt":0.76,"lfo1.shape":0,"lfo1.div":3,"lfo1.to_cut":0.48,"fx.ott_depth":0.34,"fx.dim_mix":0.58,"dj.echo":0.64,"dj.wash":0.48,"voice.mode":2,"voice.glide_ms":42}),
    ("Psy-Dub Spring Tape Siren", "square-four",   "bp-focus",      "anthem-wide",      {"synth.level":0.50,"dub.mode":0,"osc1.oct":0,"osc1.wt":4,"osc1.pos":0.34,"sub.level":0.0,"env1.atk":0.04,"env1.rel":0.85,"flt.cutoff":1180,"flt.res":0.64,"lfo1.shape":0,"lfo1.div":2,"lfo1.to_cut":0.58,"fx.ott_depth":0.28,"fx.dim_mix":0.66,"dj.echo":0.60,"dj.wash":0.72,"voice.mode":2,"voice.glide_ms":95}),
  ]),
]

presets = []
scenes = []

for v_idx, v_name, bpm, slots in GENRE_SPECS:
    slot_indices = {}
    slot_keys = ["A", "B", "Sub", "Lead", "Atmos"]
    for sk, (pname, o_ref, f_ref, fx_ref, extra) in zip(slot_keys, slots):
        idx = len(presets)
        slot_indices[sk] = idx
        presets.append(resolve_preset(pname, v_name, [v_name.split()[0], sk, "MPE"], o_ref, f_ref, fx_ref, extra))
    scenes.append({
        "schema": 2, "id": f"vibe-{v_idx:02d}", "vibeIdx": v_idx, "name": v_name,
        "bpm": bpm, "slots": slot_indices, "drumGenre": v_idx,
        "defaultClip": AUTOMATION_CLIPS[v_idx % len(AUTOMATION_CLIPS)]["id"]
    })

for pname, school, o_ref, f_ref, fx_ref, extra in MUSEUM_SPECS:
    presets.append(resolve_preset(pname, f"Museum · {school}", ["Museum", school], o_ref, f_ref, fx_ref, extra))

for pack_name, pack_tags, specs in EXPANSION_PACKS:
    for pname, o_ref, f_ref, fx_ref, extra in specs:
        presets.append(resolve_preset(pname, pack_name, list(pack_tags), o_ref, f_ref, fx_ref, extra))

os.makedirs("native/hypnobass/presets/dist", exist_ok=True)
bundle = {"schema": 2, "atoms": ATOMS, "presets": presets, "scenes": scenes, "automationClips": AUTOMATION_CLIPS}
with open("native/hypnobass/presets/dist/hb_presets.json", "w") as f:
    json.dump(bundle, f, indent=2)
with open("native/hypnobass/presets/dist/hb_presets.js", "w") as f:
    f.write("// AUTO-GENERATED by tools/build_presets.py — DO NOT EDIT BY HAND\n")
    f.write("export const HB_BANK = " + json.dumps(bundle) + ";\n")

print(f"Built hierarchical bank: {len(ATOMS['osc'])} osc + {len(ATOMS['filter'])} flt + {len(ATOMS['fxchain'])} fx atoms -> {len(presets)} Synth Presets -> {len(scenes)} Auto-Mode Vibe Scenes + {len(AUTOMATION_CLIPS)} Automation Clips")
