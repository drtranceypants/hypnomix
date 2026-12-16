/*
 * HypnoBoard — pedal registry. Index 0 = empty slot. Indices are APPEND-ONLY (saved in songs):
 * add new pedals at the end and bump HB_NUM_PEDALS; never reorder or reuse an index.
 */
#ifndef HB_PEDALS_H
#define HB_PEDALS_H

#include "hb_params.h"
#include "hb_pedals_drive.h"
#include "hb_pedals_mod.h"
#include "hb_pedals_time.h"
#include "hb_pedals_special.h"
#include "hb_pedals_amp.h"
#include "hb_pedals_studio.h"
#include "hb_pedals_iconic.h"
#include "hb_pedals_boutique.h"
#include "hb_pedals_legends.h"
#include "hb_pedals_iter6.h"
#include "hb_pedals_iter7.h"

enum {
  HB_PEDAL_EMPTY = 0,
  HB_PEDAL_AZURE_SKY, HB_PEDAL_DL4000, HB_PEDAL_SCREAMER_808, HB_PEDAL_CENTAUR_GOLD,
  HB_PEDAL_RODENT_PRO, HB_PEDAL_WOOLLY_PI, HB_PEDAL_CE200_CHORUS, HB_PEDAL_PHASE_900,
  HB_PEDAL_CARBON_TAPE, HB_PEDAL_DYNA_SQUEEZE, HB_PEDAL_CRY_WAH, HB_PEDAL_TREM_TWIN,
  HB_PEDAL_FLANGE_MISTRESS, HB_PEDAL_OCTA_POG, HB_PEDAL_LOFI_VINYL, HB_PEDAL_HYPNO_PORTAL,
  /* Iteration 2: amp + cab blocks (17..22) and studio pedals (23..26) */
  HB_PEDAL_DREAM_65, HB_PEDAL_RUBY_63, HB_PEDAL_LION_68, HB_PEDAL_RECTO_DUAL, HB_PEDAL_SVT_BASS, HB_PEDAL_JAZZ_120,
  HB_PEDAL_NOISE_GATE, HB_PEDAL_GRAPHIC_EQ, HB_PEDAL_SHIMMER_CLOUD, HB_PEDAL_TAPE_SAT,
  /* Iteration 3: NAM Neural Rig (27) and iconic pedals (28..34) */
  HB_PEDAL_NAM_RIG, HB_PEDAL_FUZZ_FACE, HB_PEDAL_BLUES_DRIVER, HB_PEDAL_UNI_VIBE, HB_PEDAL_PITCH_WHAM,
  HB_PEDAL_SPRING_TANK, HB_PEDAL_ROTARY_CAB, HB_PEDAL_ACOUSTIC_SIM,
  /* Iteration 4: boutique amps (35..37) and boutique pedals (38..42) */
  HB_PEDAL_DUMBLE_ODS, HB_PEDAL_ORANGE_ROCK, HB_PEDAL_BASS_DI, HB_PEDAL_EP_PREAMP, HB_PEDAL_CHAINSAW_HM,
  HB_PEDAL_MICRO_GRAN, HB_PEDAL_ARCADE_CRUSH, HB_PEDAL_DIM_RACK,
  /* Iteration 5: legendary amps (43..44) and pedals (45..50) */
  HB_PEDAL_SOLDANO_100, HB_PEDAL_HIWATT_100, HB_PEDAL_TUBE_DRIVER, HB_PEDAL_OCTAVE_FUZZ, HB_PEDAL_SYNTH_9,
  HB_PEDAL_RING_THING, HB_PEDAL_SPACE_ECHO, HB_PEDAL_BUS_GLUE,
  /* ---- Iteration 6 (v1.5.0) ---- */
  HB_PEDAL_PEAVEY_5150, HB_PEDAL_TWEED_CHAMP, HB_PEDAL_FRIEDMAN_BE, HB_PEDAL_KING_TONE, HB_PEDAL_HARM_PERC,
  HB_PEDAL_SLOW_GEAR, HB_PEDAL_SEEK_WAH, HB_PEDAL_VB20_VIB, HB_PEDAL_FREEZE_PAD, HB_PEDAL_CAB_STUDIO,
  /* ---- Iteration 7 (v1.6.0) ---- */
  HB_PEDAL_BASSMAN_59, HB_PEDAL_BOGNER_UB, HB_PEDAL_AMPEG_B15, HB_PEDAL_ZEN_DRIVE, HB_PEDAL_TREBLE_BOOST,
  HB_PEDAL_Q_TRON, HB_PEDAL_EP3_ECHO, HB_PEDAL_PLATE_140,
  HB_NUM_PEDALS_PLUS1
};
#define HB_NUM_PEDALS (HB_NUM_PEDALS_PLUS1 - 1)

static const hb_pedal_def hb_pedal_defs[HB_NUM_PEDALS_PLUS1] = {
  {"empty", "Empty", "", "utility", 0, {0}, {0}, 1, {"-"}, 0, 0, 0, NULL, NULL, NULL, 0, 0, 0},
  {"azure_sky", "Azure Sky", "Inspired by the Strymon BlueSky reverberator", "time",
   5, {"Decay", "Pre-Delay", "Mix", "Tone", "Mod"}, {0.55f, 0.15f, 0.4f, 0.6f, 0.3f},
   4, {"Plate", "Shimmer", "Spring", "Cloud"}, 1, 0, 0, az_need, az_init, az_process, 0, 0, 0},
  {"dl4000", "DL-4000 Green Machine", "Inspired by the Line 6 DL4 / BOSS DD delay-looper", "time",
   5, {"Time", "Repeats", "Tweak", "Tweez", "Mix"}, {0.6f, 0.35f, 0.3f, 0.3f, 0.4f},
   5, {"Tape", "Analog BBD", "Reverse", "Sweep", "Live Looper"}, 1, 0, 1, dl_need, dl_init, dl_process, 0, 0, 0},
  {"screamer_808", "Screamer 808", "Inspired by the TS808 Tube Screamer overdrive", "drive",
   3, {"Drive", "Tone", "Level"}, {0.45f, 0.5f, 0.7f},
   4, {"JRC4558", "Asymmetric", "Bass Boost", "MOSFET"}, 0, 1, 0, scr_need, scr_init, scr_process, 0, 0, 0},
  {"centaur_gold", "Centaur Gold", "Inspired by the Klon Centaur transparent overdrive", "drive",
   3, {"Gain", "Treble", "Output"}, {0.35f, 0.5f, 0.55f},
   4, {"Classic 18V", "Silver Mod", "Warm Germanium", "Clean Boost"}, 0, 1, 0, ctr_need, ctr_init, ctr_process, 0, 0, 0},
  {"rodent_pro", "Rodent Pro", "Inspired by the ProCo RAT distortion", "drive",
   3, {"Distortion", "Filter", "Volume"}, {0.5f, 0.35f, 0.65f},
   4, {"LM308", "Turbo LED", "Dirty Germanium", "Fat Mod"}, 0, 1, 0, rat_need, rat_init, rat_process, 0, 0, 0},
  {"woolly_pi", "Big Woolly Pi", "Inspired by the EHX Big Muff Pi fuzz", "drive",
   3, {"Volume", "Sustain", "Tone"}, {0.6f, 0.6f, 0.5f},
   4, {"Triangle", "Ram's Head", "Green Russian", "Op-Amp"}, 0, 1, 0, muff_need, muff_init, muff_process, 0, 0, 0},
  {"ce200_chorus", "CE-200 Blue Chorus", "Inspired by the BOSS CE-2 and Roland JC-120 chorus", "modulation",
   4, {"Rate", "Depth", "Mix", "Tone"}, {0.35f, 0.5f, 0.7f, 0.6f},
   4, {"Classic BBD", "Dimension D", "Tri-Chorus", "Pitch Vibrato"}, 0, 0, 0, cho_need, cho_init, cho_process, 0, 0, 0},
  {"phase_900", "Phase 900 Orange", "Inspired by the MXR Phase 90 and Uni-Vibe", "modulation",
   4, {"Speed", "Depth", "Resonance", "Mix"}, {0.35f, 0.8f, 0.3f, 1.0f},
   4, {"Script '74", "Block", "8-Stage", "Uni-Vibe"}, 0, 0, 0, pha_need, pha_init, pha_process, 0, 0, 0},
  {"carbon_tape", "Carbon Tape", "Inspired by the MXR Carbon Copy and Roland RE-201 Space Echo", "time",
   5, {"Delay", "Regen", "Mix", "Mod", "Tone"}, {0.5f, 0.4f, 0.4f, 0.3f, 0.5f},
   4, {"Dark BBD", "Space Tape", "Oil Can", "Multi-Tap"}, 1, 0, 1, ct_need, ct_init, ct_process, 0, 0, 0},
  {"dyna_squeeze", "Dyna Squeeze", "Inspired by the classic pedal, FET and optical compressors", "dynamics",
   4, {"Sustain", "Attack", "Level", "Blend"}, {0.5f, 0.3f, 0.5f, 1.0f},
   4, {"OTA Squash", "FET Fast", "Optical Smooth", "Parallel Studio"}, 0, 0, 0, cmp_need, cmp_init, cmp_process, 1, 0, 0},
  {"cry_wah", "Cry Envelope Wah", "Inspired by the Cry Baby wah and Mu-Tron III envelope filter", "filter",
   5, {"Sensitivity", "Peak", "Range", "Treadle", "Mix"}, {0.5f, 0.5f, 0.5f, 0.3f, 1.0f},
   4, {"Auto-Envelope", "Classic Vocal", "Bass Wah", "Funk Filter"}, 0, 0, 0, wah_need, wah_init, wah_process, 0, 0, 0},
  {"trem_twin", "Tremolo Twin", "Inspired by Fender blackface amp tremolo and the BOSS TR-2", "modulation",
   4, {"Speed", "Depth", "Shape", "Level"}, {0.4f, 0.6f, 0.3f, 0.667f},
   4, {"Optical Sine", "Harmonic Bias", "Chopper Square", "Stereo Pan"}, 0, 0, 0, trm_need, trm_init, trm_process, 0, 0, 0},
  {"flange_mistress", "Flange Mistress", "Inspired by the EHX Electric Mistress and A/DA Flanger", "modulation",
   5, {"Rate", "Range", "Color", "Manual", "Mix"}, {0.3f, 0.6f, 0.5f, 0.3f, 0.8f},
   4, {"Classic Jet", "Through-Zero", "Filter Matrix", "Stereo Sweep"}, 0, 0, 0, fla_need, fla_init, fla_process, 0, 0, 0},
  {"octa_pog", "Octa-POG", "Inspired by the EHX POG and BOSS OC-2 octavers", "pitch",
   5, {"Dry", "Sub", "Octave Up", "Voice", "Filter"}, {1.0f, 0.5f, 0.3f, 0.0f, 0.8f},
   4, {"Sub Octave", "Shimmer Up", "Organ Stack", "Detune Synth"}, 0, 0, 0, pog_need, pog_init, pog_process, 0, 0, 0},
  {"lofi_vinyl", "Warped Vinyl Lo-Fi", "Inspired by Chase Bliss Warped Vinyl and Gen Loss", "lofi",
   5, {"Age", "Wow", "Noise", "Tone", "Mix"}, {0.4f, 0.35f, 0.25f, 0.6f, 1.0f},
   4, {"Vinyl Crackle", "VHS Flutter", "Bit-Crush", "Cassette"}, 0, 0, 0, lofi_need, lofi_init, lofi_process, 0, 0, 0},
  {"hypno_portal", "HypnoPortal", "In-house: The Hypnotizer DJ filter, stutter and hypnotic echo", "utility",
   5, {"Filter", "Resonance", "Stutter", "Echo", "Feedback"}, {0.5f, 0.3f, 0.0f, 0.3f, 0.4f},
   4, {"DJ Filter", "Stutter Grid", "Hypnotic Echo", "Portal Sweep"}, 0, 0, 1, portal_need, portal_init, portal_process, 0, 0, 0},
  {"dream_65", "Dream '65 Blackface", "Inspired by the Fender Deluxe Reverb and Twin Reverb (UAFX Dream '65)", "amp",
   5, {"Volume", "Bass", "Treble", "Reverb", "Output"}, {0.45f, 0.5f, 0.55f, 0.3f, 0.8f},
   4, {"Twin '65 Clean", "Deluxe '65 Breakup", "Tweed '59", "Vibro Spring"}, 0, 1, 0, amp_need, amp_init, dream_process, 0, 1, 0},
  {"ruby_63", "Ruby '63 Top Boost", "Inspired by the Vox AC30 Top Boost (UAFX Ruby '63)", "amp",
   5, {"Gain", "Bass", "Treble", "Cut", "Volume"}, {0.45f, 0.5f, 0.6f, 0.3f, 0.5f},
   4, {"Top Boost Chime", "Normal Warm", "Brilliant Cut", "Treble Boost"}, 0, 1, 0, amp_need, amp_init, ruby_process, 0, 1, 1},
  {"lion_68", "Lion '68 Super Plexi", "Inspired by the Marshall 1959 Super Lead (UAFX Lion '68)", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Master"}, {0.6f, 0.5f, 0.6f, 0.6f, 0.5f},
   4, {"Super Lead '68", "JTM45 Blues", "JCM800 Hot-Rod", "Variac Brown"}, 0, 1, 0, amp_need, amp_init, lion_process, 0, 1, 2},
  {"recto_dual", "Recto Dual High-Gain", "Inspired by the Mesa/Boogie Dual Rectifier and EVH 5150", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Presence"}, {0.6f, 0.55f, 0.4f, 0.6f, 0.5f},
   4, {"Modern Red", "Vintage Orange", "5150 Tight", "Boutique Lead"}, 0, 1, 0, amp_need, amp_init, recto_process, 0, 1, 3},
  {"svt_bass", "SVT Classic Bass", "Inspired by the Ampeg SVT and B-15 bass amps", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Master"}, {0.35f, 0.55f, 0.5f, 0.5f, 0.5f},
   4, {"SVT 8x10 Warm", "B-15 Motown", "Modern Slap", "Gritty Tube"}, 0, 1, 0, amp_need, amp_init, svt_process, 0, 1, 4},
  {"jazz_120", "Jazz 120 Clean", "Inspired by the Roland JC-120 Jazz Chorus and Dumble-style clean amps", "amp",
   5, {"Volume", "Bass", "Mid", "Treble", "Bright"}, {0.4f, 0.5f, 0.5f, 0.5f, 0.0f},
   4, {"JC-120 Stereo", "Dumble Clean", "Dumble ODS", "Acoustic Studio"}, 0, 1, 0, amp_need, amp_init, jazz_process, 0, 1, 1},
  {"noise_gate", "Clamp Gate", "Inspired by the ISP Decimator and BOSS NS-2 noise gates", "dynamics",
   3, {"Threshold", "Release", "Damp"}, {0.7f, 0.35f, 0.8f},
   4, {"Hard Clamp", "Soft Expander", "High-Gain Tight", "Acoustic Hum"}, 0, 0, 0, gate_need, gate_init, gate_process, 1, 0, 0},
  {"graphic_eq", "Sculpt 10-EQ", "Inspired by the MXR 10-Band and BOSS GE-7 graphic EQs", "utility",
   5, {"Sub/Bass", "Low-Mid", "Mid", "Hi-Mid", "Air"}, {0.55f, 0.45f, 0.42f, 0.56f, 0.6f},
   4, {"Studio Graphic", "Classic Mid-Scoop", "Lead Mid-Hump", "Bass Sculpt"}, 0, 0, 0, geq_need, geq_init, geq_process, 0, 0, 0},
  {"shimmer_cloud", "Cloud Nine Ambient", "Inspired by the Strymon BigSky and the open-source CloudSeed reverb", "time",
   5, {"Decay", "Shimmer", "Diffusion", "Mod", "Mix"}, {0.5f, 0.3f, 0.6f, 0.3f, 0.4f},
   4, {"Cloud", "Bloom", "Magneto", "Blackhole Gravity"}, 1, 0, 0, cn_need, cn_init, cn_process, 0, 0, 0},
  {"tape_sat", "Reel Warmth", "Inspired by the Strymon Deco and Airwindows tape saturation", "drive",
   5, {"Saturation", "Lag", "Wobble", "Tone", "Blend"}, {0.45f, 0.3f, 0.3f, 0.6f, 0.4f},
   4, {"Classic Tape", "Wide Doubletrack", "Through-Zero Flange", "Lo-Fi Reel"}, 0, 1, 0, tape_need, tape_init, tape_process, 0, 0, 0},
  {"nam_rig", "NAM Neural Rig", "Neural Amp Modeler player: load any .nam capture and .wav cab IR, or play four built-in neural-style engines", "amp",
   5, {"Input", "Bass", "Mid", "Treble", "Output"}, {0.5f, 0.5f, 0.5f, 0.5f, 0.8f},
   4, {"Boutique Crunch", "American Clean", "British Stack", "Modern Djent"}, 0, 1, 0, amp_need, amp_init, namrig_process, 0, 1, 2},
  {"fuzz_face", "Smiley Fuzz '69", "Inspired by the Dallas Arbiter Fuzz Face (germanium and silicon)", "drive",
   3, {"Volume", "Fuzz", "Bias"}, {0.6f, 0.7f, 0.5f},
   4, {"Germanium NKT", "Silicon BC108", "Octave Fuzz", "Cleanup Roll-Off"}, 0, 1, 0, ff_need, ff_init, ff_process, 0, 0, 0},
  {"blues_driver", "Blue Driver BD-20", "Inspired by the BOSS BD-2 Blues Driver, its Keeley Phat mod and the Marshall Bluesbreaker pedal", "drive",
   3, {"Level", "Tone", "Gain"}, {0.6f, 0.5f, 0.45f},
   4, {"Classic BD", "Phat Mod", "Bluesbreaker", "Super Crunch"}, 0, 1, 0, bd_need, bd_init, bd_process, 0, 0, 0},
  {"uni_vibe", "Psyche Vibe '69", "Inspired by the Shin-ei Uni-Vibe photocell phase shifter", "modulation",
   4, {"Speed", "Intensity", "Volume", "Throb"}, {0.35f, 0.7f, 0.65f, 0.4f},
   4, {"Classic Chorus", "Vibrato", "Deep Bulb", "Modern Stereo"}, 0, 0, 0, uv_need, uv_init, uv_process, 0, 0, 0},
  {"pitch_wham", "Whammy Shift", "Inspired by the DigiTech Whammy pitch pedal", "pitch",
   4, {"Pedal", "Detune", "Tone", "Mix"}, {1.0f, 0.15f, 0.6f, 0.6f},
   4, {"+1 Octave", "-1 Octave", "+2 Octave", "5th Harmony"}, 0, 0, 0, wh_need, wh_init, wh_process, 0, 0, 0},
  {"spring_tank", "Surf Tank '63", "Inspired by the Fender 6G15 tube-driven spring reverb unit", "time",
   4, {"Dwell", "Mixer", "Tone", "Drip"}, {0.6f, 0.45f, 0.55f, 0.5f},
   4, {"Surf Drip '63", "Combo Spring", "Dark Tank", "Dub Boing"}, 1, 0, 0, st_need, st_init, st_process, 0, 0, 0},
  {"rotary_cab", "Leslie Spin 122", "Inspired by the Leslie 122 and 147 rotary speaker cabinets", "modulation",
   5, {"Speed", "Horn", "Drive", "Distance", "Mix"}, {0.3f, 0.5f, 0.3f, 0.5f, 1.0f},
   4, {"Classic 122", "147 Tube", "Bi-Amp Wide", "Brake Stop"}, 0, 0, 0, rc_need, rc_init, rc_process, 0, 0, 0},
  {"acoustic_sim", "Acoustic Body AC-3", "Inspired by the BOSS AC-3 Acoustic Simulator", "utility",
   4, {"Body", "Top", "Reverb", "Level"}, {0.5f, 0.5f, 0.25f, 0.6f},
   4, {"Dreadnought", "Jumbo", "Parlour", "Piezo Sparkle"}, 0, 0, 0, ac_need, ac_init, ac_process, 0, 0, 0},
  /* ---- Iteration 4 ---- */
  {"dumble_ods", "Steel String ODS", "Inspired by the Dumble Overdrive Special and Two-Rock boutique amps", "amp",
   5, {"Volume", "Bass", "Mid", "Treble", "Ratio"}, {0.45f, 0.5f, 0.55f, 0.55f, 0.5f},
   4, {"Clean Glass", "Jazz-Rock", "HRM Overdrive", "Preamp Boost"}, 0, 1, 0, amp_need, amp_init, ods_process, 0, 1, 1},
  {"orange_rock", "Tangerine Terror 100", "Inspired by the Orange Rockerverb and OR120 British amps", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Master"}, {0.55f, 0.55f, 0.6f, 0.5f, 0.5f},
   4, {"Dirty British", "Stoner Fuzz", "Clean Chiming", "Doom Stack"}, 0, 1, 0, amp_need, amp_init, orange_process, 0, 1, 3},
  {"bass_di", "SansBass DI", "Inspired by the Tech 21 SansAmp Bass Driver DI and Darkglass B7K bass preamps", "amp",
   5, {"Drive", "Bass", "Mid", "Treble", "Blend"}, {0.4f, 0.55f, 0.5f, 0.5f, 0.7f},
   4, {"Classic SVT Grit", "Modern Clank", "Vintage Motown", "Clean Studio DI"}, 0, 1, 0, amp_need, amp_init, bassdi_process, 0, 1, HB_CAB_BYPASS},
  {"ep_preamp", "EP Tape Preamp", "Inspired by the Echoplex EP-3 tape echo preamp and the Xotic EP Booster", "drive",
   3, {"Boost", "Tone", "Warmth"}, {0.4f, 0.5f, 0.4f},
   4, {"Vintage +3dB", "Bright Cut", "Fat Low", "18V Studio"}, 0, 1, 0, ep_need, ep_init, ep_process, 0, 0, 0},
  {"chainsaw_hm", "Chainsaw HM-20", "Inspired by the BOSS HM-2 Heavy Metal and MT-2 Metal Zone distortions", "drive",
   4, {"Level", "Low", "High", "Dist"}, {0.5f, 0.6f, 0.6f, 0.6f},
   4, {"Swedish Chainsaw", "Parametric Scoop", "Tight Modern", "Doom Wall"}, 0, 1, 0, hm_need, hm_init, hm_process, 0, 0, 0},
  {"micro_gran", "Microcosm Granular", "Inspired by the Hologram Microcosm and Chase Bliss Mood granular micro-loopers", "time",
   5, {"Activity", "Repeats", "Space", "Filter", "Mix"}, {0.5f, 0.35f, 0.5f, 0.6f, 0.4f},
   4, {"Mosaic Clouds", "Glitch Arp", "Reverse Swell", "Freeze Drone"}, 1, 0, 1, mg_need, mg_init, mg_process, 0, 0, 0},
  {"arcade_crush", "Arcade Crush 8-Bit", "Inspired by the Earthquaker Ottobit Jr. and Red Panda Bitmap bit crushers", "lofi",
   4, {"Sample", "Bits", "Filter", "Mix"}, {0.45f, 0.45f, 0.6f, 0.7f},
   4, {"8-Bit Reduce", "Ring-Mod Synth", "Stutter Gate", "Atari Fuzz"}, 0, 0, 1, ac8_need, ac8_init, ac8_process, 0, 0, 0},
  {"dim_rack", "Dimension Studio Rack", "Inspired by the Roland Dimension D and Eventide H3000 MicroPitch detune", "utility",
   4, {"Detune", "Spread", "Tone", "Mix"}, {0.32f, 0.6f, 0.6f, 0.5f},
   4, {"MicroPitch \u00b19c", "Dimension 4-Btn", "Haas Studio", "Mono-Safe Wide"}, 0, 0, 0, dr_need, dr_init, dr_process, 0, 0, 0},
  /* ---- Iteration 5 ---- */
  {"soldano_100", "SLO-100 Hot-Rod", "Inspired by the Soldano SLO-100 Super Lead Overdrive and Friedman BE-100 amps", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Master"}, {0.55f, 0.5f, 0.6f, 0.55f, 0.5f},
   4, {"Overdrive Lead", "Crunch", "Clean Glass", "Brown BE Mod"}, 0, 1, 0, amp_need, amp_init, slo_process, 0, 1, 3},
  {"hiwatt_100", "Hi-Wattage DR103", "Inspired by the Hiwatt DR103 Custom 100 head played by Gilmour and Townshend", "amp",
   5, {"Volume", "Bass", "Mid", "Treble", "Presence"}, {0.45f, 0.5f, 0.55f, 0.55f, 0.5f},
   4, {"Clean Headroom", "Linked Channels", "Cranked Stadium", "Bass Stack"}, 0, 1, 0, amp_need, amp_init, hiwatt_process, 0, 1, 2},
  {"tube_driver", "Butler Tube Drive", "Inspired by the BK Butler Tube Driver 12AX7 starved-plate overdrive", "drive",
   4, {"Drive", "Low", "High", "Level"}, {0.45f, 0.5f, 0.5f, 0.6f},
   4, {"Warm 12AX7", "Bias Starved", "Violin Lead", "Tube Boost"}, 0, 1, 0, td_need, td_init, td_process, 0, 0, 0},
  {"octave_fuzz", "Octavia '67", "Inspired by the Tycobrahe Octavia and Roger Mayer octave fuzz", "drive",
   4, {"Boost", "Fuzz", "Tone", "Level"}, {0.5f, 0.6f, 0.55f, 0.6f},
   4, {"Classic '67", "Sub-Octave", "Ring-Fuzz", "Clean Oct-Up"}, 0, 1, 0, ov_need, ov_init, ov_process, 0, 0, 0},
  {"synth_9", "Synth-9 Analog", "Inspired by the EHX Micro Synth and BOSS SY-1 guitar synthesizers", "filter",
   5, {"Sub", "Voice", "Filter", "Resonance", "Mix"}, {0.5f, 0.5f, 0.5f, 0.4f, 0.6f},
   4, {"Analog Sub", "Square Lead", "Brass Swell", "Acid Filter"}, 0, 0, 0, s9_need, s9_init, s9_process, 1, 0, 0},
  {"ring_thing", "Ring Thing MF-102", "Inspired by the Moogerfooger MF-102 ring modulator", "modulation",
   5, {"Freq", "Rate", "Amount", "Drive", "Mix"}, {0.45f, 0.3f, 0.25f, 0.3f, 0.7f},
   4, {"Classic Ring", "Carrier Trem", "Synth Bell", "Sub-Harmonic"}, 0, 0, 1, rt_need, rt_init, rt_process, 0, 0, 0},
  {"space_echo", "Space Echo RE-200", "Inspired by the Roland RE-201 Space Echo multi-head tape echo and spring reverb", "time",
   5, {"Rate", "Intensity", "Echo Vol", "Reverb", "Tone"}, {0.5f, 0.4f, 0.45f, 0.3f, 0.5f},
   4, {"Heads 1+2", "Heads 2+3", "All 3 + Spring", "Dub Oscillate"}, 1, 0, 1, se_need, se_init, se_process, 0, 0, 0},
  {"bus_glue", "Bus Glue 4000", "Inspired by classic console bus compressors and a heavy 'nuke' compressor", "dynamics",
   5, {"Threshold", "Ratio", "Attack", "Makeup", "Mix"}, {0.5f, 0.4f, 0.4f, 0.25f, 1.0f},
   4, {"Bus 4:1 Glue", "Heavy Nuke", "Tape Limiter", "Parallel Punch"}, 0, 1, 0, bg_need, bg_init, bg_process, 1, 0, 0},
  /* ---- Iteration 6 (v1.5.0) ---- */
  {"peavey_5150", "Block Letter 5150", "Inspired by the Peavey 5150 / EVH 5150 high-gain amplifier", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Presence"}, {0.55f, 0.5f, 0.45f, 0.55f, 0.5f},
   4, {"Green Clean", "Blue Crunch", "Red Burn", "Tight Djent"}, 0, 1, 0, amp_need, amp_init, p5150_process, 0, 1, 3},
  {"tweed_champ", "Tweed Champ '57", "Inspired by the Fender 5F1 tweed Champ", "amp",
   5, {"Volume", "Tone", "Sag", "Spring", "Master"}, {0.5f, 0.55f, 0.5f, 0.2f, 0.5f},
   4, {"Vintage 5F1", "Cranked Studio", "Fuzz-Amp Sag", "Harp Blues"}, 0, 1, 0, amp_need, amp_init, tweed_process, 0, 1, 0},
  {"friedman_be", "Brown Eye 100", "Inspired by the Friedman BE-100 and HBE amplifiers", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Master"}, {0.55f, 0.5f, 0.55f, 0.5f, 0.5f},
   4, {"BE Vintage", "HBE Hot-Rod", "Buxom Clean", "Plexi Mod"}, 0, 1, 0, amp_need, amp_init, be100_process, 0, 1, 2},
  {"king_tone", "King of Tone Dual", "Inspired by the Analogman King of Tone dual overdrive", "drive",
   4, {"Drive", "Tone", "Level", "Boost"}, {0.5f, 0.5f, 0.6f, 0.3f},
   4, {"Clean Boost", "Warm OD", "Dual Stacked", "High-Gain Clip"}, 0, 1, 0, kt_need, kt_init, kt_process, 0, 0, 0},
  {"harm_perc", "Harmonic Percolator", "Inspired by the Interfax Harmonic Percolator HP-1", "drive",
   4, {"Harmonics", "Balance", "Tone", "Level"}, {0.6f, 0.5f, 0.5f, 0.6f},
   4, {"Albini Grit", "Broadcast 24V", "Germ Splatter", "Clean Preamp"}, 0, 1, 0, hp_need, hp_init, hp_process, 0, 0, 0},
  {"slow_gear", "Slow Gear Swell", "Inspired by the BOSS SG-1 Slow Gear attack-delay pedal", "dynamics",
   4, {"Sens", "Attack", "Tone", "Level"}, {0.5f, 0.4f, 0.6f, 0.65f},
   4, {"Violin Swell", "Ambient Pad", "Reverse Gate", "Bowing String"}, 0, 0, 0, sg_need, sg_init, sg_process, 1, 0, 0},
  {"seek_wah", "Seek-Wah Step", "Inspired by the Z.Vex Seek-Wah sequenced filter", "filter",
   5, {"Rate", "Depth", "Resonance", "Steps", "Mix"}, {0.4f, 0.7f, 0.5f, 1.0f, 1.0f},
   4, {"8-Step Funk", "Tempo Arp", "Acid Step", "Random S&H"}, 0, 0, 1, sw_need, sw_init, sw_process, 0, 0, 0},
  {"vb20_vib", "VB-20 True Vibrato", "Inspired by the BOSS VB-2 vibrato", "modulation",
   4, {"Rate", "Depth", "Rise", "Damp"}, {0.4f, 0.5f, 0.1f, 0.4f},
   4, {"Classic Pitch", "Shallow Random", "Tape Warble", "Momentary Dip"}, 0, 0, 0, vb_need, vb_init, vb_process, 0, 0, 0},
  {"freeze_pad", "SuperEgo Freeze", "Inspired by the Electro-Harmonix SuperEgo synth engine", "time",
   4, {"Gliss", "Layer", "Tone", "Mix"}, {0.3f, 0.3f, 0.6f, 0.6f},
   4, {"Infinite Drone", "Glissando Pad", "Latch Chord", "Shimmer Freeze"}, 1, 0, 0, fz_need, fz_init, fz_process, 0, 0, 0},
  {"cab_studio", "Cab Studio Dual-IR", "Studio power amp, speaker cab and dual-mic room (loads .wav cab IRs)", "utility",
   5, {"Mic Blend", "Room", "Presence", "Power Sag", "Level"}, {0.5f, 0.5f, 0.5f, 0.5f, 0.8f},
   4, {"EL34 Studio", "6L6 Open", "EL84 Chime", "Flat Solid-State"}, 0, 1, 0, amp_need, amp_init, cabstudio_process, 0, 1, 3},
  /* ---- Iteration 7 (v1.6.0) ---- */
  {"bassman_59", "Tweed Bassman '59", "Inspired by the Fender 5F6-A Bassman", "amp",
   5, {"Volume", "Bass", "Mid", "Treble", "Presence"}, {0.45f, 0.5f, 0.55f, 0.55f, 0.45f},
   4, {"Normal Warm", "Bright Twang", "Jumped Channels", "Hot Blues"}, 0, 1, 0, amp_need, amp_init, bassman_process, 0, 1, 0},
  {"bogner_ub", "Uber-Gain 120", "Inspired by the Bogner Uberschall and Diezel VH4", "amp",
   5, {"Gain", "Bass", "Mid", "Treble", "Presence"}, {0.45f, 0.5f, 0.5f, 0.5f, 0.45f},
   4, {"Ch3 Tight", "Ch4 Mega", "Vintage Crunch", "Clean Glass"}, 0, 1, 0, amp_need, amp_init, bogner_process, 0, 1, 3},
  {"ampeg_b15", "Flip-Top B-15", "Inspired by the Ampeg B-15 Portaflex", "amp",
   5, {"Volume", "Bass", "Treble", "Sag", "Master"}, {0.4f, 0.55f, 0.45f, 0.55f, 0.5f},
   4, {"'64 Motown", "Warm Finger", "Flatwound Thump", "Driven Tube"}, 0, 1, 0, amp_need, amp_init, b15_process, 0, 1, 5},
  {"zen_drive", "Zen Drive D-Style", "Inspired by the Hermida Zendrive", "drive",
   4, {"Volume", "Gain", "Tone", "Voice"}, {0.6f, 0.4f, 0.55f, 0.5f},
   4, {"Classic Zen", "Warm Jazz", "Voice Bright", "High Gain"}, 0, 1, 0, zd_need, zd_init, zd_process, 0, 0, 0},
  {"treble_boost", "Rangemaster '66", "Inspired by the Dallas Rangemaster germanium treble booster", "drive",
   4, {"Boost", "Range", "Tone", "Level"}, {0.45f, 0.6f, 0.55f, 0.55f},
   4, {"Classic Treble", "Full-Range", "Mid Boost", "OC44 Sizzle"}, 0, 1, 0, tb_need, tb_init, tb_process, 0, 0, 0},
  {"q_tron", "Q-Tron Funk Envelope", "Inspired by the EHX Q-Tron and Mu-Tron III envelope filters", "filter",
   4, {"Drive", "Peak", "Range", "Mix"}, {0.45f, 0.5f, 0.55f, 0.85f},
   4, {"LP Funk", "BP Vocal", "HP Disco", "Reverse Sweep"}, 0, 0, 0, qt_need, qt_init, qt_process, 0, 0, 0},
  {"ep3_echo", "Echoplex EP-300", "Inspired by the Maestro Echoplex EP-3 sliding-head tape delay", "time",
   5, {"Time", "Sustain", "Echo Vol", "Flutter", "Tone"}, {0.4f, 0.35f, 0.4f, 0.25f, 0.55f},
   4, {"Fresh Tape", "Aged Flutter", "Slapback '55", "Self-Oscillate"}, 1, 0, 1, ep3_need, ep3_init, ep3_process, 0, 0, 0},
  {"plate_140", "Studio Plate 140", "Inspired by the EMT 140 steel plate reverb", "time",
   5, {"Decay", "Pre-Delay", "Damping", "Low Cut", "Mix"}, {0.5f, 0.2f, 0.55f, 0.35f, 0.4f},
   4, {"Bright Steel", "Warm Gold", "Vocal Short", "Huge Cathedral"}, 1, 0, 0, pl_need, pl_init, pl_process, 0, 0, 0},
};

/* v1.5.0 MIDI expression (CC#11): the knob the expression pedal sweeps on this block, or -1 if it has none. */
static inline int hb_pedal_expr_knob(int idx) {
  switch (idx) {
    case HB_PEDAL_CRY_WAH: return 3;    /* Treadle */
    case HB_PEDAL_PITCH_WHAM: return 0; /* Pedal */
    case HB_PEDAL_ROTARY_CAB: return 0; /* Speed */
    case HB_PEDAL_SLOW_GEAR: return 1;  /* Attack */
    case HB_PEDAL_Q_TRON: return 2;     /* Range */
    default: return -1;
  }
}
/* v1.5.0 MIDI sustain (CC#64): blocks whose Hold / Freeze footswitch latches something. */
static inline int hb_pedal_holdable(int idx) {
  switch (idx) {
    case HB_PEDAL_AZURE_SKY: case HB_PEDAL_HYPNO_PORTAL: case HB_PEDAL_SHIMMER_CLOUD: case HB_PEDAL_SPRING_TANK:
    case HB_PEDAL_MICRO_GRAN: case HB_PEDAL_FREEZE_PAD: return 1;
    default: return 0;
  }
}

static inline const hb_pedal_def *hb_pedal_get(int idx) {
  return (idx >= 1 && idx <= HB_NUM_PEDALS) ? &hb_pedal_defs[idx] : NULL;
}
static inline int hb_pedal_count(void) { return HB_NUM_PEDALS; }
static inline int hb_pedal_find(const char *id) {
  if (!id) return 0;
  for (int i = 1; i <= HB_NUM_PEDALS; i++) if (strcmp(hb_pedal_defs[i].id, id) == 0) return i;
  return 0;
}
static inline int hb_pedal_engine_count(int idx) { const hb_pedal_def *d = hb_pedal_get(idx); return d ? d->nengines : 0; }
static inline size_t hb_pedal_max_need(float sr) {
  size_t m = 0;
  for (int i = 1; i <= HB_NUM_PEDALS; i++) { size_t b = hb_pedal_defs[i].need(sr); if (b > m) m = b; }
  return m;
}
/* Tap tempo: knob value giving `sec` on a time pedal, or -1 if the pedal has no time knob. */
static inline float hb_pedal_time_to_knob(int idx, int engine, float sec) {
  if (sec <= 0.0f) return -1.0f;
  if (idx == HB_PEDAL_DL4000 && engine != 4) return hb_clampf(logf(sec / 0.02f) / logf(125.0f), 0.0f, 1.0f);
  if (idx == HB_PEDAL_CARBON_TAPE) {
    static const float tmin[4] = {0.02f, 0.06f, 0.03f, 0.1f}, tmax[4] = {0.6f, 0.5f, 0.3f, 1.5f};
    int e = hb_clampi(engine, 0, 3);
    if (e == 1) sec /= 3.0f;
    return hb_clampf(logf(sec / tmin[e]) / logf(tmax[e] / tmin[e]), 0.0f, 1.0f);
  }
  if (idx == HB_PEDAL_EP3_ECHO) { /* tap = the sliding-head delay */
    int e = hb_clampi(engine, 0, 3);
    return hb_clampf(logf(sec / ep3_tmin[e]) / logf(ep3_tmax[e] / ep3_tmin[e]), 0.0f, 1.0f);
  }
  if (idx == HB_PEDAL_SPACE_ECHO) { /* tap = spacing of the shortest active head */
    int e = hb_clampi(engine, 0, 3);
    float h1 = sec / se_first[e];
    return hb_clampf(logf(h1 / se_hmax[e]) / logf(se_hmin[e] / se_hmax[e]), 0.0f, 1.0f);
  }
  return -1.0f;
}

#endif /* HB_PEDALS_H */
