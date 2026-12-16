/*
 * HypnoBoard — Iteration 2: guitar / pickup input voicing, 6 amp + cabinet blocks.
 *
 * Everything here is zero-lookahead: memoryless tube/solid-state shapers (optionally oversampled with the
 * board's minimum-phase IIR halfbands), IIR tone stacks and an IIR (not convolution) multi-cab / dual-mic
 * cabinet model, so an impulse comes out at sample 0. The only delayed signals are the optional room-mic
 * reflections, the Dream '65 spring tank and the Jazz 120 stereo chorus, which are ADDED on top of the
 * undelayed direct sound.
 *
 * Amp blocks reuse the slot's Mod Shop keys:
 *   subdiv    = Cab Model 0..6 (hb_cab_names; 6 = Cab Bypass, i.e. a DI / line-out amp)
 *   tone_trim = Mic Blend: -1 dark ribbon .. 0 50/50 .. +1 bright dynamic
 *   width     = Room Mics (ambience + stereo spread)
 *   voltage   = power-amp sag (0 = spongy rectifier / Variac, 0.5 = stock, 1 = stiff)
 *   mix / trim / os = dry-wet, output trim, oversampling (as for every pedal)
 */
#ifndef HB_PEDALS_AMP_H
#define HB_PEDALS_AMP_H

#include "hb_params.h"
#include "hb_pedals_drive.h"
#include "hb_nam.h"

/* ============================ NAM Neural Rig embedded engines: neural-style MLP waveshapers ============================
 * Each preamp stage of the four built-in NAM Neural Rig engines is a small 1-8-1 tanh network (8 hidden units with
 * hand-set weights and biases), the same building block a captured neural amp model is made of. They are designed
 * voicings, not captures of real amplifiers. Gain at zero is normalized to 1 at config time, so the amp's gain
 * staging (and HQ oversampling) works exactly as for the circuit-style amps. */
#define HB_SH_MLP 16
typedef struct { float w[8], b[8], a[8]; } hb_mlp_net;
static const hb_mlp_net hb_mlp_nets[4] = {
  /* Boutique Crunch: soft knee, mild even-order asymmetry */
  {{0.6f, 1.0f, 1.6f, 2.4f, 0.8f, 1.3f, 3.2f, 0.4f}, {0.10f, 0.25f, -0.15f, 0.35f, -0.30f, 0.05f, 0.50f, 0.0f},
   {0.30f, 0.25f, 0.15f, 0.08f, 0.12f, 0.10f, 0.04f, 0.20f}},
  /* American Clean: wide linear range, late gentle compression */
  {{0.35f, 0.5f, 0.8f, 1.2f, 0.25f, 0.6f, 1.8f, 0.45f}, {0.0f, 0.05f, -0.05f, 0.10f, 0.0f, 0.02f, 0.15f, -0.02f},
   {0.25f, 0.20f, 0.15f, 0.06f, 0.25f, 0.15f, 0.03f, 0.20f}},
  /* British Stack: firmer knee, strong cathode-follower style asymmetry */
  {{0.9f, 1.5f, 2.2f, 3.0f, 1.1f, 0.7f, 4.0f, 1.8f}, {0.30f, 0.45f, 0.20f, 0.60f, -0.10f, 0.15f, 0.80f, -0.25f},
   {0.22f, 0.20f, 0.15f, 0.10f, 0.15f, 0.20f, 0.05f, 0.10f}},
  /* Modern Djent: tight, fast knee, nearly symmetric */
  {{1.5f, 2.5f, 4.0f, 6.0f, 1.0f, 3.0f, 8.0f, 0.8f}, {0.05f, -0.05f, 0.10f, -0.10f, 0.0f, 0.02f, 0.15f, 0.0f},
   {0.15f, 0.15f, 0.12f, 0.08f, 0.20f, 0.12f, 0.05f, 0.25f}},
};
typedef struct { float h, off; float w[8], b[8], a[8]; } hb_mlp;
static inline void hb_mlp_setup(hb_mlp *m, int net, float h) {
  const hb_mlp_net *n = &hb_mlp_nets[hb_clampi(net, 0, 3)];
  float slope = 0.0f, off = 0.0f;
  for (int i = 0; i < 8; i++) { float t = tanhf(n->b[i]); slope += n->a[i] * n->w[i] * (1.0f - t * t); }
  float g = slope > 1e-6f ? 1.0f / slope : 1.0f;
  for (int i = 0; i < 8; i++) { m->w[i] = n->w[i]; m->b[i] = n->b[i]; m->a[i] = n->a[i] * g; off += m->a[i] * hb_tanh(n->b[i]); }
  m->h = h; m->off = off;
}
static inline float hb_mlp_shaper(float x, const void *arg) {
  const hb_mlp *m = (const hb_mlp *)arg;
  float u = x / m->h, y = -m->off;
  for (int i = 0; i < 8; i++) y += m->a[i] * hb_tanh(m->w[i] * u + m->b[i]);
  return m->h * y;
}

/* ============================ shared filter spec ============================ */
typedef struct { int type; float fc, q, db; } hb_bq_spec; /* type -1 = unused */
#define HB_NOF {-1, 0.0f, 0.0f, 0.0f}

/* ============================ Pickup / guitar input voicing ============================ */
#define HB_NUM_PICKUPS 11
typedef struct { const char *name; float gain_db; hb_bq_spec f[4]; } hb_pickup_def;
static const hb_pickup_def hb_pickups[HB_NUM_PICKUPS] = {
  {"Direct / Transparent", 0.0f, {HB_NOF, HB_NOF, HB_NOF, HB_NOF}},
  {"S-Style Neck Single-Coil", -1.0f, {{HB_BQ_HP, 70.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 180.0f, 0.8f, 2.5f},
                                       {HB_BQ_PEAK, 3800.0f, 2.2f, 5.0f}, {HB_BQ_LP, 7500.0f, 0.7f, 0.0f}}},
  {"S-Style Pos 4 Quack", 0.0f, {{HB_BQ_HP, 90.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 700.0f, 0.9f, -5.5f},
                                 {HB_BQ_PEAK, 2900.0f, 1.6f, 4.0f}, {HB_BQ_PEAK, 5500.0f, 1.5f, 3.0f}}},
  {"T-Style Bridge Twang", 0.0f, {{HB_BQ_HP, 120.0f, 0.8f, 0.0f}, {HB_BQ_PEAK, 2600.0f, 1.8f, 6.0f},
                                  {HB_BQ_HSHELF, 6000.0f, 0.7f, 2.0f}, {HB_BQ_LP, 9500.0f, 0.7f, 0.0f}}},
  {"LP PAF Humbucker", 3.0f, {{HB_BQ_HP, 60.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 650.0f, 0.8f, 4.0f},
                              {HB_BQ_PEAK, 2200.0f, 2.5f, 3.0f}, {HB_BQ_LP, 3600.0f, 1.1f, 0.0f}}},
  {"P-90 Grit", 1.5f, {{HB_BQ_HP, 70.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 1400.0f, 1.1f, 5.0f},
                       {HB_BQ_PEAK, 300.0f, 1.0f, 1.5f}, {HB_BQ_LP, 6000.0f, 0.9f, 0.0f}}},
  {"Active High-Output", 5.0f, {{HB_BQ_HP, 100.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 1000.0f, 0.5f, 2.0f},
                                {HB_BQ_HSHELF, 3000.0f, 0.7f, 3.0f}, {HB_BQ_LP, 12000.0f, 0.7f, 0.0f}}},
  {"Hollowbody Jazz Neck", 0.0f, {{HB_BQ_HP, 60.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 350.0f, 0.9f, 4.0f},
                                  {HB_BQ_LP, 2400.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 1200.0f, 1.0f, -2.0f}}},
  {"Acoustic Piezo Body", -1.0f, {{HB_BQ_HP, 80.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 200.0f, 1.2f, 3.0f},
                                  {HB_BQ_PEAK, 1000.0f, 0.8f, -3.0f}, {HB_BQ_HSHELF, 8000.0f, 0.7f, 6.0f}}},
  {"P-Bass Punch", 0.0f, {{HB_BQ_HP, 35.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 220.0f, 0.9f, 5.0f},
                          {HB_BQ_PEAK, 900.0f, 1.2f, 3.0f}, {HB_BQ_LP, 5000.0f, 0.7f, 0.0f}}},
  {"J-Bass Bridge Growl", 0.0f, {{HB_BQ_HP, 45.0f, 0.7f, 0.0f}, {HB_BQ_PEAK, 400.0f, 0.8f, -5.0f},
                                 {HB_BQ_PEAK, 1800.0f, 1.4f, 5.0f}, {HB_BQ_HSHELF, 5000.0f, 0.7f, 2.0f}}},
};
static inline int hb_pickup_count(void) { return HB_NUM_PICKUPS; }
static inline const char *hb_pickup_name(int idx) { return (idx >= 0 && idx < HB_NUM_PICKUPS) ? hb_pickups[idx].name : NULL; }

/* Per-board pickup stage state (lives inside hb_board: no allocation). */
typedef struct { hb_bq bq[2][4]; int nf; float gain; } hb_pickup_st;
static inline void hb_pickup_setup(hb_pickup_st *p, int idx, float sr) {
  memset(p, 0, sizeof *p);
  if (idx <= 0 || idx >= HB_NUM_PICKUPS) { p->gain = 1.0f; return; }
  const hb_pickup_def *d = &hb_pickups[idx];
  for (int k = 0; k < 4; k++) {
    if (d->f[k].type < 0) break;
    for (int ch = 0; ch < 2; ch++) hb_bq_set(&p->bq[ch][k], d->f[k].type, d->f[k].fc, d->f[k].q, d->f[k].db, sr);
    p->nf = k + 1;
  }
  p->gain = hb_db2lin(d->gain_db);
}
static inline float hb_pickup_run(hb_pickup_st *p, int ch, float x) {
  for (int k = 0; k < p->nf; k++) x = hb_bq_run(&p->bq[ch][k], x);
  return x * p->gain;
}

/* ============================ Cabinet + dual mic (IIR, zero latency) ============================ */
typedef struct { hb_bq_spec f[4]; float gain_db; } hb_cab_def;
static const hb_cab_def hb_cabs[HB_NUM_CABS] = {
  /* 1x12 Jensen: open-back, bell-like 1.8k chime, early top roll-off */
  {{{HB_BQ_HP, 90.0f, 1.2f, 0.0f}, {HB_BQ_PEAK, 1800.0f, 1.0f, 3.0f}, {HB_BQ_PEAK, 450.0f, 1.0f, -3.0f}, {HB_BQ_LP, 5200.0f, 0.9f, 0.0f}}, 1.0f},
  /* 2x12 Blue Alnico: glassy 2.5k chime, scooped low-mids */
  {{{HB_BQ_HP, 85.0f, 1.1f, 0.0f}, {HB_BQ_PEAK, 2500.0f, 1.4f, 4.0f}, {HB_BQ_PEAK, 800.0f, 1.0f, -2.0f}, {HB_BQ_LP, 6000.0f, 1.0f, 0.0f}}, 0.0f},
  /* 4x12 Greenback: closed-back thump, 1.6k midrange honk, soft top */
  {{{HB_BQ_HP, 75.0f, 1.4f, 0.0f}, {HB_BQ_PEAK, 1600.0f, 1.1f, 4.0f}, {HB_BQ_PEAK, 3500.0f, 1.5f, -3.0f}, {HB_BQ_LP, 4800.0f, 1.1f, 0.0f}}, 0.0f},
  /* 4x12 V30: tight low end, aggressive 2.8k upper-mid bark */
  {{{HB_BQ_HP, 80.0f, 1.5f, 0.0f}, {HB_BQ_PEAK, 2800.0f, 1.2f, 5.0f}, {HB_BQ_PEAK, 600.0f, 0.9f, -2.0f}, {HB_BQ_LP, 5500.0f, 1.3f, 0.0f}}, -1.0f},
  /* 8x10 Bass: deep 120 Hz thump, growly 2k cone, no tweeter */
  {{{HB_BQ_HP, 42.0f, 1.2f, 0.0f}, {HB_BQ_PEAK, 120.0f, 1.0f, 3.0f}, {HB_BQ_PEAK, 2000.0f, 1.0f, 2.0f}, {HB_BQ_LP, 4500.0f, 0.8f, 0.0f}}, 0.0f},
  /* 1x15 Vintage: round 250 Hz bloom, boxy dip, dark */
  {{{HB_BQ_HP, 50.0f, 1.3f, 0.0f}, {HB_BQ_PEAK, 250.0f, 0.9f, 3.0f}, {HB_BQ_PEAK, 1200.0f, 1.0f, -3.0f}, {HB_BQ_LP, 3500.0f, 0.9f, 0.0f}}, 1.0f},
  /* Cab Bypass */
  {{HB_NOF, HB_NOF, HB_NOF, HB_NOF}, 0.0f},
};

/* ============================ Amp voicing ============================ */
enum { AK_GAIN = 0, AK_BASS, AK_MID, AK_TREBLE, AK_MASTER, AK_OUTPUT, AK_REVERB, AK_CUT, AK_PRESENCE, AK_BRIGHT,
       AK_RATIO,  /* Iteration 4 (Steel String ODS): overdrive-stage share of the gain, Dumble-style Ratio */
       AK_BLEND,  /* Iteration 4 (SansBass DI): clean DI vs tube-emulation blend, SansAmp-style */
       AK_MICBLEND, AK_ROOM, AK_SAG, /* v1.5.0 (Cab Studio, Tweed Champ): front-panel offsets of the Mod Shop Mic Blend /
                                        Room Mics / power sag (0.5 = exactly the Mod Shop setting) */
       AK_NUM };
typedef struct {
  float in_hp;        /* input coupling high-pass (Hz) */
  float bright_db;    /* bright cap (high shelf @ 2.2k), fades out as the gain knob comes up */
  float g_lo, g_hi;   /* preamp gain range for the gain knob */
  float pre_h;        /* preamp stage headroom (bigger = cleaner) */
  int stages;         /* cascaded gain stages 1..3 */
  int sh;             /* preamp shaper (HB_SH_*) */
  float st_lp, st_hp; /* interstage Miller roll-off / coupling high-pass (Hz) */
  float bass_fc, mid_fc, treb_fc;
  float mid_fixed;    /* mid dB baked into the stack (blackface scoop, tweed hump) */
  float mid_range;    /* Mid knob range +- dB (models with a Mid knob) */
  float pa_drive;     /* power-amp drive at master 0.5 */
  float pa_h;         /* power-amp headroom */
  float sag;          /* rectifier / supply sag depth at voltage 0.5 */
  float pres_fc, pres_db; /* fixed presence / negative-feedback shelf (Presence knob replaces the dB) */
  float clean;        /* parallel clean blend (bass amps keep the low end) */
  float trem;         /* bias tremolo depth (Vibro channel) */
  float verb;         /* spring reverb return scale (Reverb knob) */
  float chorus;       /* solid-state stereo chorus depth (JC) */
  float out_db;       /* level normalization */
} hb_amp_voice;

typedef struct { int roles[5]; hb_amp_voice v[4]; } hb_amp_model;
/*                     in_hp brt  g_lo g_hi  pre_h st sh            st_lp   st_hp  bass  mid   treb  midF  midR pa_d pa_h sag  presF  presD clean trem verb  chor out */
#define HB_AMP_NAM_MODEL 6
/* Iteration 5 output normalization (dB), measured on the test DI at default knobs */
#ifndef SLO_OUT0
#define SLO_OUT0 (-2.3f)
#define SLO_OUT1 (-1.5f)
#define SLO_OUT2 7.6f
#define SLO_OUT3 (-0.6f)
#define HW_OUT0 7.8f
#define HW_OUT1 1.2f
#define HW_OUT2 (-5.0f)
#define HW_OUT3 3.0f
#endif
#ifndef NAM_OUT0
#define NAM_OUT0 (-2.4f)
#define NAM_OUT1 7.3f
#define NAM_OUT2 (-4.1f)
#define NAM_OUT3 2.6f
#endif
#define HB_AMP_ODS_MODEL 7
#define HB_AMP_ORANGE_MODEL 8
#define HB_AMP_BASSDI_MODEL 9
#define HB_AMP_SLO_MODEL 10
#define HB_AMP_HIWATT_MODEL 11
#define HB_AMP_5150_MODEL 12
#define HB_AMP_TWEED_MODEL 13
#define HB_AMP_BE_MODEL 14
#define HB_AMP_CABSTUDIO_MODEL 15
#define HB_AMP_BASSMAN_MODEL 16
#define HB_AMP_BOGNER_MODEL 17
#define HB_AMP_B15_MODEL 18
/* v1.5.0 output normalization (dB), measured on the test DI at default knobs */
#ifndef P51_OUT0
#define P51_OUT0 5.75f
#define P51_OUT1 (-3.65f)
#define P51_OUT2 (-3.50f)
#define P51_OUT3 (-0.25f)
#endif
#ifndef TW_OUT0
#define TW_OUT0 0.00f
#define TW_OUT1 (-0.55f)
#define TW_OUT2 2.10f
#define TW_OUT3 (-0.30f)
#endif
#ifndef BE_OUT0
#define BE_OUT0 (-3.60f)
#define BE_OUT1 (-3.30f)
#define BE_OUT2 5.85f
#define BE_OUT3 (-2.75f)
#endif
#ifndef CS_OUT0
#define CS_OUT0 6.60f
#define CS_OUT1 11.15f
#define CS_OUT2 3.65f
#define CS_OUT3 20.45f
#endif
/* v1.6.0 output normalization (dB), measured on the test DI at default knobs */
#ifndef BM_OUT0
#define BM_OUT0 (-0.55f)
#define BM_OUT1 1.63f
#define BM_OUT2 (-3.05f)
#define BM_OUT3 (-3.73f)
#define UB_OUT0 (-2.61f)
#define UB_OUT1 (-2.56f)
#define UB_OUT2 (-2.16f)
#define UB_OUT3 9.32f
#define B15_OUT0 (-2.67f)
#define B15_OUT1 (-1.26f)
#define B15_OUT2 (-2.81f)
#define B15_OUT3 (-2.07f)
#endif
static const hb_amp_model hb_amp_models[19] = {
  /* Dream '65 Blackface: Volume, Bass, Treble, Reverb, Output */
  {{AK_GAIN, AK_BASS, AK_TREBLE, AK_REVERB, AK_OUTPUT}, {
    {70.0f, 6.0f, 0.5f, 6.0f, 2.2f, 1, HB_SH_TANH, 9000.0f, 25.0f, 110.0f, 480.0f, 2600.0f, -6.0f, 0.0f, 0.6f, 1.3f, 0.2f, 4500.0f, 1.0f, 0.0f, 0.0f, 1.0f, 0.0f, 8.3f},
    {80.0f, 3.0f, 1.0f, 22.0f, 1.0f, 2, HB_SH_ASYM, 7000.0f, 40.0f, 110.0f, 500.0f, 2400.0f, -4.0f, 0.0f, 1.2f, 1.0f, 0.6f, 4000.0f, 0.0f, 0.0f, 0.0f, 1.0f, 0.0f, 0.0f},
    {90.0f, 0.0f, 1.5f, 40.0f, 0.9f, 2, HB_SH_ASYM, 5500.0f, 60.0f, 120.0f, 700.0f, 2200.0f, 1.0f, 0.0f, 1.6f, 0.9f, 0.9f, 3500.0f, -1.0f, 0.0f, 0.0f, 0.8f, 0.0f, -1.6f},
    {75.0f, 5.0f, 0.8f, 12.0f, 1.5f, 1, HB_SH_ASYM, 8000.0f, 30.0f, 110.0f, 480.0f, 2600.0f, -5.0f, 0.0f, 0.9f, 1.1f, 0.4f, 4500.0f, 1.0f, 0.0f, 0.4f, 1.6f, 0.0f, 1.8f}}},
  /* Ruby '63 Top Boost: Gain, Bass, Treble, Cut, Volume */
  {{AK_GAIN, AK_BASS, AK_TREBLE, AK_CUT, AK_MASTER}, {
    {90.0f, 4.0f, 1.0f, 30.0f, 1.0f, 2, HB_SH_ASYM, 9000.0f, 70.0f, 120.0f, 1000.0f, 3000.0f, -2.0f, 0.0f, 1.4f, 0.9f, 0.7f, 2800.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.5f},
    {80.0f, 0.0f, 0.8f, 16.0f, 1.2f, 1, HB_SH_ASYM, 5000.0f, 50.0f, 110.0f, 800.0f, 2000.0f, 1.0f, 0.0f, 1.2f, 1.0f, 0.6f, 2500.0f, -2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f},
    {95.0f, 7.0f, 1.0f, 25.0f, 1.0f, 2, HB_SH_ASYM, 11000.0f, 80.0f, 120.0f, 1000.0f, 3200.0f, -3.0f, 0.0f, 1.3f, 0.9f, 0.5f, 3500.0f, 4.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f},
    {150.0f, 6.0f, 2.0f, 60.0f, 0.9f, 3, HB_SH_ASYM, 8000.0f, 150.0f, 130.0f, 1100.0f, 3000.0f, 0.0f, 0.0f, 1.4f, 0.9f, 0.7f, 3000.0f, 3.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f}}},
  /* Lion '68 Super Plexi: Gain, Bass, Mid, Treble, Master */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_MASTER}, {
    {80.0f, 5.0f, 2.0f, 80.0f, 1.0f, 2, HB_SH_ASYM, 6500.0f, 50.0f, 100.0f, 650.0f, 2400.0f, 0.0f, 7.0f, 1.5f, 1.0f, 0.5f, 3200.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, -3.2f},
    {75.0f, 3.0f, 1.5f, 40.0f, 1.0f, 2, HB_SH_ASYM, 5000.0f, 45.0f, 100.0f, 600.0f, 2200.0f, 0.0f, 7.0f, 1.5f, 1.0f, 0.9f, 3000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -1.1f},
    {90.0f, 4.0f, 4.0f, 250.0f, 1.0f, 3, HB_SH_ASYM, 7000.0f, 90.0f, 100.0f, 750.0f, 2600.0f, 1.0f, 7.0f, 1.3f, 1.0f, 0.35f, 3500.0f, 3.0f, 0.0f, 0.0f, 0.0f, 0.0f, -4.0f},
    {80.0f, 3.0f, 3.0f, 120.0f, 1.0f, 3, HB_SH_ASYM, 5500.0f, 60.0f, 100.0f, 650.0f, 2400.0f, 0.0f, 7.0f, 2.2f, 0.75f, 1.4f, 3000.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, -0.1f}}},
  /* Recto Dual High-Gain: Gain, Bass, Mid, Treble, Presence */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_PRESENCE}, {
    {110.0f, 4.0f, 10.0f, 800.0f, 1.0f, 3, HB_SH_ASYM, 6000.0f, 120.0f, 90.0f, 700.0f, 2800.0f, -4.0f, 8.0f, 1.2f, 1.0f, 0.6f, 4000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -3.5f},
    {95.0f, 3.0f, 6.0f, 400.0f, 1.0f, 3, HB_SH_ASYM, 5000.0f, 90.0f, 100.0f, 650.0f, 2500.0f, 0.0f, 8.0f, 1.3f, 1.0f, 0.4f, 3500.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -4.8f},
    {120.0f, 5.0f, 12.0f, 900.0f, 1.0f, 3, HB_SH_ASYM, 7000.0f, 160.0f, 90.0f, 800.0f, 3000.0f, -1.0f, 8.0f, 1.0f, 1.0f, 0.2f, 4200.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -2.5f},
    {85.0f, 2.0f, 6.0f, 500.0f, 1.0f, 3, HB_SH_ASYM, 4500.0f, 80.0f, 100.0f, 800.0f, 2400.0f, 3.0f, 8.0f, 1.2f, 1.0f, 0.5f, 3500.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -4.5f}}},
  /* SVT Classic Bass: Gain, Bass, Mid, Treble, Master */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_MASTER}, {
    {28.0f, 2.0f, 0.8f, 20.0f, 1.2f, 2, HB_SH_ASYM, 6000.0f, 15.0f, 80.0f, 500.0f, 3500.0f, 0.0f, 9.0f, 1.0f, 1.1f, 0.5f, 4000.0f, 0.0f, 0.35f, 0.0f, 0.0f, 0.0f, 0.0f},
    {35.0f, 0.0f, 0.6f, 8.0f, 1.5f, 1, HB_SH_ASYM, 3000.0f, 20.0f, 90.0f, 400.0f, 2000.0f, 2.0f, 9.0f, 0.8f, 1.1f, 0.8f, 3000.0f, -1.0f, 0.3f, 0.0f, 0.0f, 0.0f, 3.5f},
    {30.0f, 6.0f, 0.6f, 6.0f, 2.5f, 1, HB_SH_TANH, 14000.0f, 15.0f, 80.0f, 500.0f, 4000.0f, -6.0f, 9.0f, 0.6f, 1.4f, 0.1f, 5000.0f, 2.0f, 0.5f, 0.0f, 0.0f, 0.0f, 7.5f},
    {35.0f, 2.0f, 2.0f, 80.0f, 0.9f, 3, HB_SH_ASYM, 5000.0f, 40.0f, 90.0f, 800.0f, 3000.0f, 2.0f, 9.0f, 1.6f, 1.0f, 0.7f, 3500.0f, 1.0f, 0.4f, 0.0f, 0.0f, 0.0f, -2.3f}}},
  /* Jazz 120 Clean: Volume, Bass, Mid, Treble, Bright */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_BRIGHT}, {
    {60.0f, 0.0f, 0.5f, 4.0f, 3.0f, 1, HB_SH_TANH, 14000.0f, 20.0f, 100.0f, 600.0f, 3000.0f, 0.0f, 8.0f, 0.5f, 1.5f, 0.0f, 5000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.55f, 12.7f},
    {70.0f, 0.0f, 0.8f, 10.0f, 1.6f, 2, HB_SH_ASYM, 8000.0f, 35.0f, 100.0f, 700.0f, 2800.0f, 1.0f, 8.0f, 0.8f, 1.2f, 0.3f, 4000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 3.7f},
    {80.0f, 0.0f, 3.0f, 200.0f, 1.0f, 3, HB_SH_ASYM, 4800.0f, 70.0f, 100.0f, 750.0f, 2600.0f, 3.0f, 8.0f, 1.3f, 1.0f, 0.5f, 3500.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -2.6f},
    {60.0f, 0.0f, 0.5f, 3.0f, 4.0f, 1, HB_SH_TANH, 18000.0f, 20.0f, 100.0f, 400.0f, 5000.0f, -3.0f, 8.0f, 0.5f, 2.0f, 0.0f, 6000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 16.4f}}},
  /* NAM Neural Rig (embedded engines; a loaded .nam model replaces the preamp + power amp): Input, Bass, Mid, Treble, Output */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_OUTPUT}, {
    {85.0f, 4.0f, 1.5f, 50.0f, 1.0f, 2, HB_SH_MLP + 0, 7000.0f, 55.0f, 110.0f, 750.0f, 2500.0f, 1.5f, 7.0f, 1.3f, 1.0f, 0.5f, 3400.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, NAM_OUT0},
    {70.0f, 6.0f, 0.6f, 7.0f, 2.0f, 1, HB_SH_MLP + 1, 9500.0f, 30.0f, 110.0f, 480.0f, 2700.0f, -4.5f, 7.0f, 0.6f, 1.4f, 0.3f, 4500.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, NAM_OUT1},
    {80.0f, 4.0f, 2.5f, 150.0f, 1.0f, 3, HB_SH_MLP + 2, 6500.0f, 65.0f, 100.0f, 680.0f, 2500.0f, 1.0f, 7.0f, 1.5f, 1.0f, 0.6f, 3200.0f, 2.5f, 0.0f, 0.0f, 0.0f, 0.0f, NAM_OUT2},
    {150.0f, 3.0f, 10.0f, 700.0f, 1.0f, 3, HB_SH_MLP + 3, 6200.0f, 170.0f, 90.0f, 750.0f, 3000.0f, -3.0f, 7.0f, 1.1f, 1.0f, 0.25f, 4300.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, NAM_OUT3}}},
  /* ---- Iteration 4 boutique amps ---- */
  /* Steel String ODS (Dumble Overdrive Special / Two-Rock homage): Volume, Bass, Mid, Treble, Ratio.
     Clean: glassy, wide headroom, bright cap. Jazz-Rock: PAB-in thick singing mids. HRM: Hot Rubber Monkey
     tone stack after the overdrive (vocal mid hump, smooth top). Preamp Boost: the PAB stage pushing the OD. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_RATIO}, {
    {70.0f, 5.0f, 0.6f, 8.0f, 2.0f, 1, HB_SH_TANH, 10000.0f, 25.0f, 100.0f, 600.0f, 2800.0f, -2.0f, 6.0f, 0.6f, 1.4f, 0.2f, 4500.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, 10.0f},
    {80.0f, 2.0f, 1.0f, 30.0f, 1.2f, 2, HB_SH_ASYM, 6500.0f, 45.0f, 100.0f, 700.0f, 2400.0f, 1.0f, 6.0f, 1.0f, 1.1f, 0.4f, 3800.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 2.0f},
    {85.0f, 3.0f, 2.0f, 120.0f, 1.0f, 3, HB_SH_ASYM, 5200.0f, 60.0f, 100.0f, 750.0f, 2300.0f, 2.5f, 7.0f, 1.2f, 1.0f, 0.5f, 3500.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, -2.0f},
    {80.0f, 4.0f, 1.5f, 60.0f, 1.0f, 2, HB_SH_TANH, 7000.0f, 50.0f, 110.0f, 800.0f, 2600.0f, 3.0f, 6.0f, 1.4f, 0.9f, 0.6f, 3600.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, -2.5f}}},
  /* Tangerine Terror 100 (Orange Rockerverb / OR120 homage): Gain, Bass, Mid, Treble, Master.
     Thick low-mid British crunch; Stoner Fuzz = cascaded hard clipping into a saggy EL34 pair. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_MASTER}, {
    {90.0f, 2.0f, 2.0f, 150.0f, 1.0f, 3, HB_SH_ASYM, 6000.0f, 70.0f, 110.0f, 800.0f, 2400.0f, 3.0f, 8.0f, 1.4f, 0.95f, 0.6f, 3200.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, -1.5f},
    {60.0f, 0.0f, 4.0f, 400.0f, 0.9f, 3, HB_SH_HARD, 4200.0f, 40.0f, 90.0f, 600.0f, 2000.0f, 4.0f, 8.0f, 1.8f, 0.85f, 0.9f, 2800.0f, -1.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f},
    {75.0f, 5.0f, 0.7f, 10.0f, 1.6f, 1, HB_SH_TANH, 9000.0f, 30.0f, 110.0f, 900.0f, 3000.0f, 0.0f, 8.0f, 0.7f, 1.3f, 0.3f, 4200.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 6.0f},
    {55.0f, 1.0f, 3.0f, 300.0f, 1.0f, 3, HB_SH_ASYM, 4800.0f, 35.0f, 80.0f, 500.0f, 2000.0f, 2.0f, 8.0f, 1.7f, 0.9f, 1.0f, 3000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, -0.5f}}},
  /* SansBass DI (Tech 21 SansAmp Bass Driver / Darkglass B7K homage): Drive, Bass, Mid, Treble, Blend.
     A DI preamp: Blend mixes the clean DI with the tube emulation; the speaker-emulation low-pass is in the voice. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_BLEND}, {
    {30.0f, 2.0f, 1.0f, 25.0f, 1.1f, 2, HB_SH_ASYM, 5000.0f, 20.0f, 80.0f, 500.0f, 3000.0f, 1.0f, 9.0f, 1.0f, 1.1f, 0.4f, 3500.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 1.0f},
    {35.0f, 6.0f, 1.5f, 60.0f, 1.0f, 2, HB_SH_HARD, 9000.0f, 25.0f, 70.0f, 700.0f, 4000.0f, -4.0f, 9.0f, 1.1f, 1.0f, 0.2f, 5000.0f, 3.0f, 0.0f, 0.0f, 0.0f, 0.0f, -3.5f},
    {28.0f, 0.0f, 0.7f, 8.0f, 1.5f, 1, HB_SH_TANH, 3000.0f, 18.0f, 90.0f, 400.0f, 2000.0f, 2.0f, 9.0f, 0.8f, 1.2f, 0.6f, 2800.0f, -2.0f, 0.0f, 0.0f, 0.0f, 0.0f, 5.0f},
    {25.0f, 1.0f, 0.5f, 4.0f, 3.0f, 1, HB_SH_TANH, 12000.0f, 15.0f, 80.0f, 500.0f, 3500.0f, 0.0f, 9.0f, 0.5f, 1.6f, 0.0f, 5000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, 12.0f}}},
  /* ---- Iteration 5 amps ---- */
  /* SLO-100 Hot-Rod (Soldano SLO-100 / Friedman BE-100 homage): Gain, Bass, Mid, Treble, Master.
     Overdrive Lead: four cascaded 12AX7 gain stages (modelled as 3 hot stages), cold-clipper asymmetry, tight
     interstage coupling, singing upper mids. Crunch: the Normal channel's Crunch switch. Clean Glass: the Normal
     channel with the bright cap. Brown BE Mod: Friedman-style tighter low end, Fat mid push, saggier power section. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_MASTER}, {
    {100.0f, 3.0f, 8.0f, 600.0f, 1.0f, 3, HB_SH_ASYM, 6500.0f, 110.0f, 100.0f, 650.0f, 2600.0f, 1.5f, 8.0f, 1.3f, 1.0f, 0.4f, 3600.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, SLO_OUT0},
    {90.0f, 4.0f, 3.0f, 120.0f, 1.0f, 2, HB_SH_ASYM, 7000.0f, 80.0f, 100.0f, 700.0f, 2600.0f, 1.0f, 8.0f, 1.4f, 1.0f, 0.5f, 3500.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, SLO_OUT1},
    {75.0f, 6.0f, 0.6f, 8.0f, 2.0f, 1, HB_SH_TANH, 10000.0f, 30.0f, 110.0f, 500.0f, 2800.0f, -3.0f, 7.0f, 0.6f, 1.4f, 0.2f, 4500.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, SLO_OUT2},
    {120.0f, 4.0f, 10.0f, 900.0f, 1.0f, 3, HB_SH_ASYM, 6000.0f, 140.0f, 95.0f, 750.0f, 2700.0f, 2.5f, 8.0f, 1.6f, 0.9f, 0.7f, 3500.0f, 2.5f, 0.0f, 0.0f, 0.0f, 0.0f, SLO_OUT3}}},
  /* Hi-Wattage DR103 (Hiwatt DR103 homage): Volume, Bass, Mid, Treble, Presence.
     Huge, stiff clean headroom (Partridge transformers: almost no sag), firm low end, articulate upper mids.
     Linked Channels: Normal + Brilliant jumpered. Cranked Stadium: the power section pushed hard (the
     Townshend / Gilmour stadium roar). Bass Stack: low coupling corner and a clean low end for bass guitar. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_PRESENCE}, {
    {70.0f, 3.0f, 0.6f, 10.0f, 2.5f, 1, HB_SH_TANH, 12000.0f, 30.0f, 100.0f, 600.0f, 2800.0f, 0.0f, 8.0f, 0.6f, 1.8f, 0.1f, 3800.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, HW_OUT0},
    {75.0f, 6.0f, 1.0f, 30.0f, 1.6f, 2, HB_SH_TANH, 10000.0f, 40.0f, 100.0f, 700.0f, 2600.0f, 1.0f, 8.0f, 0.9f, 1.4f, 0.15f, 3800.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, HW_OUT1},
    {85.0f, 4.0f, 2.0f, 80.0f, 1.1f, 2, HB_SH_ASYM, 7500.0f, 60.0f, 100.0f, 750.0f, 2500.0f, 2.0f, 8.0f, 1.8f, 1.0f, 0.2f, 3600.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, HW_OUT2},
    {35.0f, 0.0f, 0.6f, 12.0f, 2.0f, 1, HB_SH_TANH, 6000.0f, 18.0f, 80.0f, 500.0f, 2400.0f, 1.0f, 8.0f, 0.8f, 1.5f, 0.1f, 3500.0f, 0.0f, 0.3f, 0.0f, 0.0f, 0.0f, HW_OUT3}}},
  /* ---- v1.5.0 (Iteration 6) amps ---- */
  /* Block Letter 5150 (Peavey 5150 / EVH homage): Gain, Bass, Mid, Treble, Presence.
     Green Clean: the Rhythm channel clean, scooped and bright. Blue Crunch: Rhythm with the Crunch switch.
     Red Burn: the Lead channel, five 12AX7 stages (modelled as 3 hot ones) into a 6L6 pair with a tight low end.
     Tight Djent: the Lead channel with a boosted, bass-cut input (overdrive in front) for palm-muted chugs. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_PRESENCE}, {
    {80.0f, 5.0f, 0.6f, 10.0f, 1.8f, 1, HB_SH_TANH, 10000.0f, 30.0f, 100.0f, 500.0f, 2800.0f, -3.0f, 7.0f, 0.6f, 1.4f, 0.2f, 4000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, P51_OUT0},
    {90.0f, 4.0f, 3.0f, 150.0f, 1.0f, 2, HB_SH_ASYM, 7000.0f, 80.0f, 100.0f, 650.0f, 2600.0f, 0.0f, 8.0f, 1.3f, 1.0f, 0.4f, 3800.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, P51_OUT1},
    {120.0f, 3.0f, 15.0f, 1200.0f, 1.0f, 3, HB_SH_ASYM, 6000.0f, 150.0f, 95.0f, 700.0f, 2900.0f, -2.0f, 8.0f, 1.2f, 1.0f, 0.35f, 4200.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, P51_OUT2},
    {200.0f, 2.0f, 12.0f, 900.0f, 1.0f, 3, HB_SH_ASYM, 7500.0f, 240.0f, 90.0f, 800.0f, 3200.0f, -3.0f, 8.0f, 1.0f, 1.0f, 0.15f, 4500.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, P51_OUT3}}},
  /* Tweed Champ '57 (Fender 5F1 Champ homage): Volume, Tone, Sag, Spring, Master.
     One 12AX7 into a single-ended, cathode-biased 6V6 and a 5Y3 rectifier: no tone stack (Tone is a treble cut),
     huge sag, the amp breaks up as soon as Volume passes noon. Spring is an outboard spring tank (as the 6G15).
     Cranked Studio: the studio-session Champ dimed. Fuzz-Amp Sag: a blown-speaker, starved-rectifier fuzz.
     Harp Blues: the bullet-mic harmonica amp voicing (band-limited, mid-forward). */
  {{AK_GAIN, AK_TREBLE, AK_SAG, AK_REVERB, AK_MASTER}, {
    {60.0f, 4.0f, 1.0f, 25.0f, 1.2f, 2, HB_SH_ASYM, 6500.0f, 30.0f, 110.0f, 800.0f, 2200.0f, 2.0f, 0.0f, 1.2f, 0.9f, 0.9f, 3500.0f, 0.0f, 0.0f, 0.0f, 0.9f, 0.0f, TW_OUT0},
    {70.0f, 2.0f, 3.0f, 80.0f, 1.0f, 2, HB_SH_ASYM, 5500.0f, 40.0f, 110.0f, 900.0f, 2200.0f, 3.0f, 0.0f, 1.8f, 0.8f, 1.2f, 3200.0f, 0.0f, 0.0f, 0.0f, 0.9f, 0.0f, TW_OUT1},
    {60.0f, 0.0f, 6.0f, 300.0f, 0.9f, 3, HB_SH_HARD, 4500.0f, 35.0f, 100.0f, 700.0f, 2000.0f, 2.0f, 0.0f, 2.0f, 0.75f, 1.6f, 3000.0f, -1.0f, 0.0f, 0.0f, 0.9f, 0.0f, TW_OUT2},
    {140.0f, 0.0f, 2.0f, 40.0f, 1.0f, 2, HB_SH_ASYM, 3500.0f, 120.0f, 140.0f, 1200.0f, 2000.0f, 5.0f, 0.0f, 1.6f, 0.85f, 1.1f, 2800.0f, -2.0f, 0.0f, 0.0f, 0.9f, 0.0f, TW_OUT3}}},
  /* Brown Eye 100 (Friedman BE-100 homage): Gain, Bass, Mid, Treble, Master.
     BE Vintage: the cascaded "brown" plexi-mod channel. HBE Hot-Rod: the extra gain stage + Fat mid push.
     Buxom Clean: the clean channel with its bright cap. Plexi Mod: the hot-rodded plexi at a lower gain. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_MASTER}, {
    {95.0f, 4.0f, 5.0f, 350.0f, 1.0f, 3, HB_SH_ASYM, 6500.0f, 100.0f, 100.0f, 700.0f, 2600.0f, 1.5f, 7.0f, 1.4f, 1.0f, 0.5f, 3500.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, BE_OUT0},
    {110.0f, 3.0f, 9.0f, 800.0f, 1.0f, 3, HB_SH_ASYM, 6000.0f, 130.0f, 95.0f, 750.0f, 2700.0f, 2.5f, 8.0f, 1.5f, 0.95f, 0.6f, 3500.0f, 2.5f, 0.0f, 0.0f, 0.0f, 0.0f, BE_OUT1},
    {70.0f, 6.0f, 0.6f, 9.0f, 2.0f, 1, HB_SH_TANH, 10000.0f, 30.0f, 110.0f, 550.0f, 2800.0f, -2.0f, 7.0f, 0.6f, 1.4f, 0.25f, 4500.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, BE_OUT2},
    {85.0f, 4.0f, 2.5f, 120.0f, 1.0f, 2, HB_SH_ASYM, 6500.0f, 60.0f, 100.0f, 650.0f, 2400.0f, 0.5f, 7.0f, 1.5f, 1.0f, 0.6f, 3200.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, BE_OUT3}}},
  /* Cab Studio Dual-IR: Mic Blend, Room, Presence, Power Sag, Level. A standalone power amp + cab + dual-mic room for
     a preamp pedal, a .nam capture of a preamp, or a loaded .wav cab IR: no preamp gain, a clean (near-linear)
     input stage, then the power-tube voicing (EL34 Studio / 6L6 Open / EL84 Chime / Flat Solid-State). */
  {{AK_MICBLEND, AK_ROOM, AK_PRESENCE, AK_SAG, AK_OUTPUT}, {
    {40.0f, 0.0f, 1.0f, 1.0f, 4.0f, 1, HB_SH_TANH, 16000.0f, 20.0f, 100.0f, 800.0f, 3000.0f, 1.0f, 0.0f, 0.9f, 1.1f, 0.5f, 3200.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, CS_OUT0},
    {40.0f, 0.0f, 1.0f, 1.0f, 4.0f, 1, HB_SH_TANH, 18000.0f, 20.0f, 100.0f, 500.0f, 3000.0f, -1.5f, 0.0f, 0.7f, 1.4f, 0.3f, 4000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, CS_OUT1},
    {50.0f, 0.0f, 1.0f, 1.0f, 4.0f, 1, HB_SH_TANH, 15000.0f, 25.0f, 100.0f, 1100.0f, 3000.0f, 1.5f, 0.0f, 1.1f, 0.9f, 0.7f, 3500.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, CS_OUT2},
    {30.0f, 0.0f, 1.0f, 1.0f, 6.0f, 1, HB_SH_TANH, 20000.0f, 15.0f, 100.0f, 1000.0f, 3000.0f, 0.0f, 0.0f, 0.4f, 2.5f, 0.0f, 5000.0f, 0.0f, 0.0f, 0.0f, 0.0f, 0.0f, CS_OUT3}}},
  /* ---- v1.6.0 (Iteration 7) amps ---- */
  /* Tweed Bassman '59 (Fender 5F6-A homage): Volume, Bass, Mid, Treble, Presence.
     The cathode-follower tone stack and 5881 power section that became the plexi. Normal Warm: the Normal channel,
     round and mid-forward. Bright Twang: the Bright channel's cap, scooped and chimey. Jumped Channels: both
     inputs jumpered (the Bassman-into-Marshall trick), fuller and louder. Hot Blues: Volume past noon, saggier
     rectifier, the amp breaking up. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_PRESENCE}, {
    {80.0f, 2.0f, 1.2f, 18.0f, 1.3f, 2, HB_SH_ASYM, 7000.0f, 40.0f, 100.0f, 700.0f, 2400.0f, 2.0f, 7.0f, 1.15f, 1.05f, 0.55f, 3800.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, BM_OUT0},
    {90.0f, 7.0f, 1.0f, 16.0f, 1.4f, 2, HB_SH_ASYM, 9000.0f, 50.0f, 110.0f, 800.0f, 2800.0f, -3.0f, 8.0f, 1.05f, 1.15f, 0.4f, 4500.0f, 2.5f, 0.0f, 0.0f, 0.0f, 0.0f, BM_OUT1},
    {75.0f, 5.0f, 2.0f, 45.0f, 1.05f, 2, HB_SH_ASYM, 7500.0f, 55.0f, 100.0f, 650.0f, 2500.0f, 1.0f, 8.0f, 1.35f, 1.0f, 0.6f, 4000.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, BM_OUT2},
    {85.0f, 1.0f, 3.5f, 90.0f, 0.95f, 3, HB_SH_ASYM, 6000.0f, 70.0f, 110.0f, 750.0f, 2300.0f, 2.5f, 7.0f, 1.6f, 0.9f, 0.95f, 3400.0f, 0.5f, 0.0f, 0.0f, 0.0f, 0.0f, BM_OUT3}}},
  /* Uber-Gain 120 (Bogner Uberschall / Diezel VH4 homage): Gain, Bass, Mid, Treble, Presence.
     Ch3 Tight: the tight modern channel, bass-cut input, singing upper mids. Ch4 Mega: the extra gain stage,
     saturated and wide. Vintage Crunch: the lower-gain channel, plexi-adjacent. Clean Glass: the clean channel
     with its bright cap still in circuit. */
  {{AK_GAIN, AK_BASS, AK_MID, AK_TREBLE, AK_PRESENCE}, {
    {140.0f, 2.0f, 8.0f, 700.0f, 1.0f, 3, HB_SH_ASYM, 7000.0f, 160.0f, 90.0f, 750.0f, 3000.0f, -1.5f, 8.0f, 1.15f, 1.0f, 0.25f, 4300.0f, 1.0f, 0.0f, 0.0f, 0.0f, 0.0f, UB_OUT0},
    {160.0f, 1.0f, 14.0f, 1400.0f, 0.95f, 3, HB_SH_ASYM, 6200.0f, 200.0f, 85.0f, 800.0f, 3200.0f, -2.5f, 8.0f, 1.25f, 0.95f, 0.3f, 4500.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, UB_OUT1},
    {90.0f, 4.0f, 2.5f, 80.0f, 1.1f, 2, HB_SH_ASYM, 7500.0f, 70.0f, 100.0f, 700.0f, 2600.0f, 1.0f, 7.0f, 1.3f, 1.0f, 0.45f, 3600.0f, 1.5f, 0.0f, 0.0f, 0.0f, 0.0f, UB_OUT2},
    {70.0f, 6.0f, 0.6f, 8.0f, 2.2f, 1, HB_SH_TANH, 11000.0f, 28.0f, 110.0f, 550.0f, 2800.0f, -2.0f, 6.0f, 0.55f, 1.5f, 0.15f, 4800.0f, 2.0f, 0.0f, 0.0f, 0.0f, 0.0f, UB_OUT3}}},
  /* Flip-Top B-15 (Ampeg B-15 Portaflex homage): Volume, Bass, Treble, Sag, Master.
     The Jamerson Motown amp: a warm preamp into a saggy 6L6 pair and a 15" speaker (the cab does the darkness;
     the preamp stays open so Cab Bypass still has a top end). '64 Motown: just into breakup, round. Warm Finger:
     cleaner, more low end kept (clean blend). Flatwound Thump: darker mids, looser bass. Driven Tube: Volume up,
     the rectifier sagging. */
  {{AK_GAIN, AK_BASS, AK_TREBLE, AK_SAG, AK_MASTER}, {
    {45.0f, 1.0f, 1.0f, 14.0f, 1.4f, 2, HB_SH_ASYM, 8000.0f, 25.0f, 70.0f, 500.0f, 2800.0f, 1.5f, 0.0f, 1.05f, 1.1f, 0.7f, 3200.0f, 0.0f, 0.45f, 0.0f, 0.0f, 0.0f, B15_OUT0},
    {40.0f, 2.0f, 0.7f, 8.0f, 1.8f, 1, HB_SH_TANH, 9000.0f, 18.0f, 60.0f, 400.0f, 2400.0f, 2.5f, 0.0f, 0.75f, 1.3f, 0.45f, 3000.0f, -1.0f, 0.6f, 0.0f, 0.0f, 0.0f, B15_OUT1},
    {35.0f, 0.0f, 0.8f, 10.0f, 1.5f, 2, HB_SH_ASYM, 6500.0f, 20.0f, 55.0f, 350.0f, 1800.0f, 3.5f, 0.0f, 0.9f, 1.15f, 0.6f, 2600.0f, -2.0f, 0.7f, 0.0f, 0.0f, 0.0f, B15_OUT2},
    {50.0f, 0.0f, 2.5f, 50.0f, 1.05f, 2, HB_SH_ASYM, 7000.0f, 35.0f, 70.0f, 600.0f, 2600.0f, 1.0f, 0.0f, 1.5f, 0.95f, 1.05f, 3000.0f, 0.0f, 0.35f, 0.0f, 0.0f, 0.0f, B15_OUT3}}},
};

#define AMP_ROOM_TAPS 5
static const float amp_room_ms[2][AMP_ROOM_TAPS] = {{3.1f, 7.3f, 11.9f, 17.3f, 23.7f}, {4.3f, 8.9f, 13.7f, 19.1f, 26.3f}};
static const float amp_room_g[AMP_ROOM_TAPS] = {0.55f, 0.42f, 0.33f, 0.25f, 0.18f};

typedef struct {
  float sr;
  int model, eng_cfg, cab_cfg;
  hb_amp_voice v;
  int stages, cab_on, has_cut, is_bright_knob;
  hb_op in_hp[2], st_lp[3][2], st_hp[3][2];
  hb_bq bright[2], bass[2], mid[2], treb[2], pres[2], cut[2];
  hb_bq cab[4][2], mic57[2], mic121[2];
  int ncab;
  float cab_g;
  hb_dc dc[2];
  hb_os os[4][2];
  hb_env sag_env;
  hb_shp_arg pre_sh, pa_sh;
  hb_shaper_fn pre_fn; const void *pre_arg; hb_mlp mlp;   /* preamp stage shaper (circuit or neural-style MLP) */
  /* Iteration 3: loaded .nam model + cab IR */
  /* v1.5.0 warm swap: nam_a = model running as the steady path, nam_b = incoming model while b_live (NULL = built-in);
     each model owns a post-EQ bank (neq[bank]) so two can run side by side during the crossfade */
  struct hb_nam_model *nam_a, *nam_b; int b_live, bank_a;
  hb_bq neq[2][3][2];
  hb_smooth nin, nog; float nin_t, nog_t;
  float *irh[2]; int irpos[2];
  hb_smooth gs, pg, og, rv, mb, rm, sg;
  float gs_t, pg_t, og_t, rv_t, cleang_t, drvmix_t;
  float mb_off, rm_scale, volt_off;   /* v1.5.0 front-panel Mic Blend / Room / Sag offsets (0 / 1 / 0 = Mod Shop as is) */
  float trem_ph, ch_ph;
  /* spring tank (Dream '65) */
  hb_ap1 sp_ap[4]; float sp_a; hb_op sp_lp, sp_hp; hb_dly spring; int sp_d1, sp_d2;
  /* room mics + JC chorus */
  hb_dly room, chor;
  int room_d[2][AMP_ROOM_TAPS];
} amp_st;

static inline void amp_layout(hb_arena *a, float sr, amp_st **out) {
  amp_st *s = (amp_st *)hb_arena_take(a, sizeof(amp_st));
  int rl = hb_secs(sr, 0.032f), sl = hb_secs(sr, 0.05f), cl = hb_secs(sr, 0.02f);
  float *rb = hb_arena_floats(a, rl), *sb = hb_arena_floats(a, sl), *cb = hb_arena_floats(a, cl);
  float *h0 = hb_arena_floats(a, 2 * HB_IR_MAX), *h1 = hb_arena_floats(a, 2 * HB_IR_MAX);
  if (s) { hb_dly_attach(&s->room, rb, rl); hb_dly_attach(&s->spring, sb, sl); hb_dly_attach(&s->chor, cb, cl); s->irh[0] = h0; s->irh[1] = h1; }
  *out = s;
}
static inline size_t amp_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; amp_st *s; amp_layout(&a, sr, &s); return a.used; }
static inline void amp_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, amp_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; amp_st *s; amp_layout(&a, sr, &s);
  s->sr = sr; s->model = -1; s->eng_cfg = -1; s->cab_cfg = -1;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_env_set(&s->sag_env, 8.0f, 140.0f, sr);
  hb_smooth_set(&s->gs, 5.0f, sr); hb_smooth_set(&s->pg, 5.0f, sr); hb_smooth_set(&s->og, 5.0f, sr);
  hb_smooth_set(&s->rv, 10.0f, sr); hb_smooth_set(&s->mb, 10.0f, sr); hb_smooth_set(&s->rm, 10.0f, sr);
  hb_smooth_set(&s->sg, 20.0f, sr);
  hb_smooth_set(&s->nin, 5.0f, sr); hb_smooth_set(&s->nog, 5.0f, sr);
  s->pre_fn = hb_drive_shaper; s->pre_arg = &s->pre_sh;
  s->sp_a = hb_ap1_coef(1800.0f, sr);
  hb_op_set(&s->sp_lp, 3200.0f, sr); hb_op_set(&s->sp_hp, 300.0f, sr);
  s->sp_d1 = hb_clampi((int)(0.0373f * sr), 1, s->spring.len - 2);
  s->sp_d2 = hb_clampi((int)(0.0291f * sr), 1, s->spring.len - 2);
  for (int c = 0; c < 2; c++)
    for (int t = 0; t < AMP_ROOM_TAPS; t++) s->room_d[c][t] = hb_clampi((int)(amp_room_ms[c][t] * 0.001f * sr), 1, s->room.len - 2);
}

static inline void amp_config(amp_st *s, const hb_pctx *c, int model) {
  const hb_amp_model *m = &hb_amp_models[model];
  int e = hb_clampi(c->engine, 0, 3);
  const hb_amp_voice *v = &m->v[e];
  float sr = c->sr;
  s->model = model; s->eng_cfg = e; s->v = *v;
  s->stages = hb_clampi(v->stages, 1, 3);
  float kn[AK_NUM] = {0.5f, 0.5f, 0.5f, 0.5f, 0.5f, 0.8f, 0.0f, 0.3f, 0.5f, 0.0f, 0.5f, 1.0f, 0.5f, 0.5f, 0.5f};
  int has[AK_NUM] = {0};
  for (int k = 0; k < 5; k++) { kn[m->roles[k]] = c->k[k]; has[m->roles[k]] = 1; }
  float gain = kn[AK_GAIN];
  float G = hb_expmap(gain, v->g_lo, v->g_hi);
  if (has[AK_RATIO]) G *= hb_expmap(kn[AK_RATIO], 0.35f, 2.8f); /* Ratio: how hard the overdrive stage is hit */
  s->gs_t = powf(G, 1.0f / (float)s->stages);
  s->pre_sh.kind = v->sh < HB_SH_MLP ? v->sh : HB_SH_TANH; s->pre_sh.h = v->pre_h;
  if (v->sh >= HB_SH_MLP) { hb_mlp_setup(&s->mlp, v->sh - HB_SH_MLP, v->pre_h); s->pre_fn = hb_mlp_shaper; s->pre_arg = &s->mlp; }
  else { s->pre_fn = hb_drive_shaper; s->pre_arg = &s->pre_sh; }
  s->pa_sh.kind = HB_SH_TANH; s->pa_sh.h = v->pa_h;
  float bright_db = has[AK_BRIGHT] ? 10.0f * kn[AK_BRIGHT] : v->bright_db * (1.0f - gain);
  s->is_bright_knob = has[AK_BRIGHT];
  float bass_db = (kn[AK_BASS] - 0.5f) * 20.0f, treb_db = (kn[AK_TREBLE] - 0.5f) * 20.0f;
  float mid_db = v->mid_fixed + (has[AK_MID] ? (kn[AK_MID] - 0.5f) * 2.0f * v->mid_range : 0.0f);
  float pres_db = has[AK_PRESENCE] ? -6.0f + 14.0f * kn[AK_PRESENCE] : v->pres_db;
  s->has_cut = has[AK_CUT];
  s->mb_off = has[AK_MICBLEND] ? 2.0f * (kn[AK_MICBLEND] - 0.5f) : 0.0f;
  s->rm_scale = has[AK_ROOM] ? 2.0f * kn[AK_ROOM] : 1.0f;
  s->volt_off = has[AK_SAG] ? kn[AK_SAG] - 0.5f : 0.0f;  /* more Sag = a lower virtual supply voltage */
  for (int ch = 0; ch < 2; ch++) {
    hb_op_set(&s->in_hp[ch], v->in_hp, sr);
    for (int st = 0; st < 3; st++) { hb_op_set(&s->st_lp[st][ch], v->st_lp, sr); hb_op_set(&s->st_hp[st][ch], v->st_hp, sr); }
    hb_bq_set(&s->bright[ch], HB_BQ_HSHELF, 2200.0f, 0.6f, bright_db, sr);
    hb_bq_set(&s->bass[ch], HB_BQ_LSHELF, v->bass_fc, 0.7f, bass_db, sr);
    hb_bq_set(&s->mid[ch], HB_BQ_PEAK, v->mid_fc, 0.7f, mid_db, sr);
    hb_bq_set(&s->treb[ch], HB_BQ_HSHELF, v->treb_fc, 0.7f, treb_db, sr);
    for (int bk = 0; bk < 2; bk++) { /* .nam post-EQ banks: same curves, their own history */
      hb_bq_set(&s->neq[bk][0][ch], HB_BQ_LSHELF, v->bass_fc, 0.7f, bass_db, sr);
      hb_bq_set(&s->neq[bk][1][ch], HB_BQ_PEAK, v->mid_fc, 0.7f, mid_db, sr);
      hb_bq_set(&s->neq[bk][2][ch], HB_BQ_HSHELF, v->treb_fc, 0.7f, treb_db, sr);
    }
    hb_bq_set(&s->pres[ch], HB_BQ_HSHELF, v->pres_fc, 0.7f, pres_db, sr);
    hb_bq_set(&s->cut[ch], HB_BQ_LP, hb_expmap(1.0f - kn[AK_CUT], 2500.0f, 16000.0f), 0.707f, 0.0f, sr);
  }
  /* power amp drive / output level */
  float pa_in = v->pa_drive * (has[AK_MASTER] ? hb_expmap(kn[AK_MASTER], 0.3f, 3.3f) : 1.0f);
  s->pg_t = pa_in;
  float out = hb_db2lin(v->out_db) / (v->pa_h > 0.0f ? v->pa_h : 1.0f);
  if (has[AK_MASTER]) out *= hb_expmap(kn[AK_MASTER], 0.45f, 1.6f);
  if (has[AK_OUTPUT]) out *= hb_db2lin(-24.0f + 30.0f * kn[AK_OUTPUT]);
  s->og_t = out;
  /* loaded .nam: Input = -12..+12 dB into the model, Output = the block's output level (model is loudness-normalized) */
  s->nin_t = hb_db2lin(-12.0f + 24.0f * kn[AK_GAIN]);
  s->nog_t = has[AK_OUTPUT] ? hb_db2lin(-24.0f + 30.0f * kn[AK_OUTPUT]) : 1.0f;
  s->rv_t = has[AK_REVERB] ? v->verb * 0.9f * kn[AK_REVERB] * sqrtf(kn[AK_REVERB]) : 0.0f;
  s->cleang_t = v->clean;
  s->drvmix_t = 1.0f;
  if (has[AK_BLEND]) { /* Blend: 0 = clean DI only, 1 = tube emulation only (equal-ish loudness across the sweep) */
    float bl = hb_clampf(kn[AK_BLEND], 0.0f, 1.0f);
    s->drvmix_t = bl;
    s->cleang_t = v->clean + 1.6f * (1.0f - bl);
  }
}
static inline void amp_cab_config(amp_st *s, int cab, float sr) {
  cab = hb_clampi(cab, 0, HB_NUM_CABS - 1);
  s->cab_cfg = cab;
  const hb_cab_def *cd = &hb_cabs[cab];
  s->ncab = 0;
  for (int k = 0; k < 4; k++) {
    if (cd->f[k].type < 0) break;
    for (int ch = 0; ch < 2; ch++) hb_bq_set(&s->cab[k][ch], cd->f[k].type, cd->f[k].fc, cd->f[k].q, cd->f[k].db, sr);
    s->ncab = k + 1;
  }
  s->cab_on = s->ncab > 0;
  for (int ch = 0; ch < 2; ch++) {
    hb_bq_set(&s->mic57[ch], HB_BQ_PEAK, 5200.0f, 1.0f, 4.5f, sr);     /* dynamic: presence lift */
    hb_bq_set(&s->mic121[ch], HB_BQ_HSHELF, 3200.0f, 0.7f, -8.0f, sr); /* ribbon: dark, smooth top */
  }
  s->cab_g = hb_db2lin(cd->gain_db);
}

/* One sample of a loaded .nam model as the whole amp: Bass/Mid/Treble trim its output (EQ bank `bk`). */
static inline void amp_nam_tick(amp_st *s, struct hb_nam_model *nm, int bk, float in, float out[2]) {
  float y = hb_clampf(hb_nam_run(nm, in), -16.0f, 16.0f);
  for (int ch = 0; ch < 2; ch++) out[ch] = hb_bq_run(&s->neq[bk][2][ch], hb_bq_run(&s->neq[bk][1][ch], hb_bq_run(&s->neq[bk][0][ch], y)));
}
static inline void amp_neq_clear(amp_st *s, int bk) {
  for (int f = 0; f < 3; f++) for (int ch = 0; ch < 2; ch++) { s->neq[bk][f][ch].z1 = 0.0f; s->neq[bk][f][ch].z2 = 0.0f; }
}
/* One sample of the built-in preamp + (spring) + power amp; returns the pre-cab signal in out[]. */
static inline void amp_builtin_tick(amp_st *s, const hb_pctx *c, const hb_amp_voice *v, float inL, float inR,
                                    float gs, float pg, float rv, float sg, int is_dream, float out[2]) {
  float pre[2], in[2] = {inL, inR};
  int stages = s->stages;
  for (int ch = 0; ch < 2; ch++) {
    float x = hb_op_hp(&s->in_hp[ch], in[ch]);
    x = hb_bq_run(&s->bright[ch], x);
    float xc = x;
    x *= gs;
    for (int st = 0; st < stages; st++) {
      x = hb_os_run(&s->os[st][ch], c->os, x, s->pre_fn, s->pre_arg);
      x = hb_op_lp(&s->st_lp[st][ch], x);
      x = hb_op_hp(&s->st_hp[st][ch], x);
      if (st + 1 < stages) x *= gs;
    }
    x = x * s->drvmix_t + s->cleang_t * xc * 1.5f;
    x = hb_bq_run(&s->bass[ch], x);
    x = hb_bq_run(&s->mid[ch], x);
    x = hb_bq_run(&s->treb[ch], x);
    pre[ch] = x;
  }
  if (is_dream) { /* spring tank between preamp and phase inverter, as in the blackface circuit */
    float sx = hb_op_hp(&s->sp_hp, 0.5f * (pre[0] + pre[1]));
    for (int k = 0; k < 4; k++) sx = hb_ap1_run(&s->sp_ap[k], s->sp_a, sx);
    float d1 = hb_dly_read_i(&s->spring, s->sp_d1), d2 = hb_dly_read_i(&s->spring, s->sp_d2);
    hb_dly_write(&s->spring, hb_undenorm(hb_tanh(sx + 0.68f * hb_op_lp(&s->sp_lp, d1))));
    float ret = rv * (0.6f * d1 + 0.4f * d2);
    pre[0] += ret; pre[1] += ret;
  }
  float env = hb_env_run(&s->sag_env, 0.5f * (fabsf(pre[0]) + fabsf(pre[1])) * pg);
  s->pa_sh.h = v->pa_h / (1.0f + sg * env);
  float tg = 1.0f;
  if (v->trem > 0.0f) { s->trem_ph = hb_phase_adv(s->trem_ph, 5.5f, c->isr); tg = 1.0f - v->trem * (0.5f + 0.5f * hb_fsin01(s->trem_ph)); }
  for (int ch = 0; ch < 2; ch++) {
    float y = hb_os_run(&s->os[3][ch], c->os, pre[ch] * pg, hb_drive_shaper, &s->pa_sh);
    y = hb_bq_run(&s->pres[ch], y);
    if (s->has_cut) y = hb_bq_run(&s->cut[ch], y);
    out[ch] = y * tg;
  }
}

static inline void amp_process(void *mem, const hb_pctx *c, float *L, float *R, int n, int model) {
  amp_st *s = (amp_st *)mem;
  float sr = c->sr;
  if (c->dirty || s->model != model || s->eng_cfg != hb_clampi(c->engine, 0, 3)) amp_config(s, c, model);
  if (s->cab_cfg != c->subdiv) amp_cab_config(s, c->subdiv, sr);
  const hb_amp_voice *v = &s->v;
  float sag_amt = v->sag * (1.0f - hb_clampf(c->voltage - s->volt_off, 0.0f, 1.0f)) * 2.0f;
  float mb_t = 0.5f * (hb_clampf(c->tone + s->mb_off, -1.0f, 1.0f) + 1.0f);
  float sp = hb_clampf(c->spread, 0.0f, 1.0f);
  float spr = hb_clampf(c->spread * s->rm_scale, 0.0f, 1.0f);
  float rm_t = 0.45f * spr * spr;
  int is_dream = (model == 0 || model == HB_AMP_TWEED_MODEL); /* spring tank: Dream '65, Tweed Champ's outboard tank */
  int is_nam = (model == HB_AMP_NAM_MODEL);
  /* steady model A and (during a warm swap) incoming model B; NULL = the built-in engine */
  struct hb_nam_model *na = is_nam ? c->nam : NULL;
  const float *xf = is_nam ? c->xf : NULL;
  struct hb_nam_model *nb = xf ? c->nam_next : NULL;
  if (na != s->nam_a) {
    if (na && na == s->nam_b && s->b_live) s->bank_a = 1 - s->bank_a;          /* promoted: already warm, keep its state */
    else if (na) { hb_nam_reset(na); amp_neq_clear(s, s->bank_a); }           /* cold load (swap fade / re-init) */
    s->nam_a = na;
    s->nam_b = NULL; s->b_live = 0;
  }
  if (xf) {
    if (!s->b_live || nb != s->nam_b) { s->nam_b = nb; s->b_live = 1; if (nb) { hb_nam_reset(nb); amp_neq_clear(s, 1 - s->bank_a); } }
  } else { s->nam_b = NULL; s->b_live = 0; }
  int bka = s->bank_a, bkb = 1 - s->bank_a;
  const struct hb_ir *ir = (c->ir && c->ir->len > 0 && c->ir->rev) ? c->ir : NULL;
  for (int i = 0; i < n; i++) {
    float gs = hb_smooth_run(&s->gs, s->gs_t), pg = hb_smooth_run(&s->pg, s->pg_t), og = hb_smooth_run(&s->og, s->og_t);
    float rv = hb_smooth_run(&s->rv, s->rv_t), mb = hb_smooth_run(&s->mb, mb_t), rm = hb_smooth_run(&s->rm, rm_t);
    float sg = hb_smooth_run(&s->sg, sag_amt);
    float nin = hb_smooth_run(&s->nin, s->nin_t), nog = hb_smooth_run(&s->nog, s->nog_t);
    float post[2];
    float min_ = 0.5f * (L[i] + R[i]) * nin;
    /* output gain is applied BEFORE the cab, so the cab / room / DC state never jumps when the engine changes */
    float g = xf ? xf[i] : 0.0f;
    if (g < 1.0f) {
      if (na) { amp_nam_tick(s, na, bka, min_, post); post[0] *= nog; post[1] *= nog; }
      else { amp_builtin_tick(s, c, v, L[i], R[i], gs, pg, rv, sg, is_dream, post); post[0] *= og; post[1] *= og; }
    } else post[0] = post[1] = 0.0f;
    if (xf) { /* warm swap: the incoming engine runs from the start of the warm-up; its weight g ramps 0 -> 1 over 5 ms */
      float pb[2];
      if (nb) { amp_nam_tick(s, nb, bkb, min_, pb); pb[0] *= nog; pb[1] *= nog; }
      else { amp_builtin_tick(s, c, v, L[i], R[i], gs, pg, rv, sg, is_dream, pb); pb[0] *= og; pb[1] *= og; }
      if (g >= 1.0f) { post[0] = pb[0]; post[1] = pb[1]; }
      else if (g > 0.0f) { post[0] = (1.0f - g) * post[0] + g * pb[0]; post[1] = (1.0f - g) * post[1] + g * pb[1]; }
    }
    for (int ch = 0; ch < 2; ch++) {
      float y = post[ch];
      if (s->cab_on && ir) { /* loaded cab IR replaces the IIR cab + mic pair (Cab Bypass still bypasses) */
        y = hb_ir_run(ir, s->irh[ch], &s->irpos[ch], y);
      } else if (s->cab_on) {
        for (int k = 0; k < s->ncab; k++) y = hb_bq_run(&s->cab[k][ch], y);
        float m57 = hb_bq_run(&s->mic57[ch], y), m121 = hb_bq_run(&s->mic121[ch], y);
        y = (m121 + mb * (m57 - m121)) * s->cab_g;
      }
      post[ch] = y;
    }
    /* room mics: early reflections of the cab, different taps per side (added, never delaying the direct sound) */
    float mono = 0.5f * (post[0] + post[1]);
    hb_dly_write(&s->room, mono);
    if (rm > 1e-5f) {
      for (int ch = 0; ch < 2; ch++) {
        float acc = 0.0f;
        for (int t = 0; t < AMP_ROOM_TAPS; t++) acc += amp_room_g[t] * hb_dly_read_i(&s->room, s->room_d[ch][t]);
        post[ch] += rm * acc;
      }
    }
    if (v->chorus > 0.0f) { /* JC-style stereo chorus: dry left, modulated right */
      hb_dly_write(&s->chor, mono);
      s->ch_ph = hb_phase_adv(s->ch_ph, 0.75f, c->isr);
      float w = hb_dly_read_lin(&s->chor, (0.0065f + 0.0025f * hb_fsin01(s->ch_ph)) * sr);
      float cd = v->chorus * (0.5f + 0.5f * sp);
      post[0] = post[0] - 0.25f * cd * w;
      post[1] = post[1] * (1.0f - 0.5f * cd) + cd * w;
    }
    L[i] = hb_dc_run(&s->dc[0], post[0]);
    R[i] = hb_dc_run(&s->dc[1], post[1]);
  }
}
static inline void dream_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, 0); }
static inline void ruby_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, 1); }
static inline void lion_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, 2); }
static inline void recto_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, 3); }
static inline void svt_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, 4); }
static inline void jazz_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, 5); }
static inline void namrig_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_NAM_MODEL); }
static inline void ods_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_ODS_MODEL); }
static inline void orange_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_ORANGE_MODEL); }
static inline void bassdi_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_BASSDI_MODEL); }
static inline void slo_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_SLO_MODEL); }
static inline void hiwatt_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_HIWATT_MODEL); }
static inline void p5150_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_5150_MODEL); }
static inline void tweed_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_TWEED_MODEL); }
static inline void be100_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_BE_MODEL); }
static inline void cabstudio_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_CABSTUDIO_MODEL); }
static inline void bassman_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_BASSMAN_MODEL); }
static inline void bogner_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_BOGNER_MODEL); }
static inline void b15_process(void *m, const hb_pctx *c, float *L, float *R, int n) { amp_process(m, c, L, R, n, HB_AMP_B15_MODEL); }

#endif /* HB_PEDALS_AMP_H */
