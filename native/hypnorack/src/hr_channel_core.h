/*
 * HypnoChannel — AI Channel Strip & Mix Console DSP Core (C99)
 * Chain: Input -> Ring cuts -> HPF/Gate -> Spectral Sculpt -> 4-Band Dynamic EQ ->
 *        Transient Shaper -> Multiband Exciter -> Console Compressor -> Soft Clipper -> Output + Mix Listen DSP.
 */
#ifndef HR_CHANNEL_CORE_H
#define HR_CHANNEL_CORE_H

#include "hr_dsp_common.h"
#include "hr_rings.h"

enum {
  HC_P_BYPASS = 0,
  HC_P_IN_GAIN,
  HC_P_OUT_GAIN,
  HC_P_AI_PROFILE,
  /* Gate / HPF */
  HC_P_HPF_HZ,
  HC_P_GATE_TH,
  /* Spectral Sculpt */
  HC_P_SCULPT_AMT,
  HC_P_SCULPT_TILT,
  /* 4-Band Dynamic EQ */
  HC_P_EQ_ON,
  HC_P_EQ_LOW_DB,
  HC_P_EQ_LMID_DB,
  HC_P_EQ_HMID_DB,
  HC_P_EQ_HIGH_DB,
  HC_P_EQ_DYN_AMT,
  /* Transient Shaper */
  HC_P_TR_ON,
  HC_P_TR_ATTACK,
  HC_P_TR_SUSTAIN,
  /* Exciter */
  HC_P_EXC_ON,
  HC_P_EXC_DRIVE,
  HC_P_EXC_MODE,
  HC_P_EXC_MIX,
  /* Compressor */
  HC_P_CMP_ON,
  HC_P_CMP_THRESH,
  HC_P_CMP_RATIO,
  HC_P_CMP_ATK,
  HC_P_CMP_REL,
  HC_P_CMP_MODE,
  HC_P_CMP_MIX,
  /* Soft Clipper / Density */
  HC_P_CLIP_DRIVE,
  HC_P_CLIP_CEIL,
  /* EQ Curve Mode: 0=Digital (Biquad), 1=Analog Curve (Airwindows BezEQ4, MIT) */
  HC_P_EQ_MODE,
  /* Ring finder: one block at the end, see hr_rings.h */
  HC_P_RINGS,
  HC_NUM_PARAMS = HC_P_RINGS + HR_RP_COUNT
};

static const hr_param_desc hc_param_table[HC_NUM_PARAMS] = {
  {HC_P_BYPASS,     "Bypass",          "",     0.0f,   1.0f,   0.0f, 1},
  {HC_P_IN_GAIN,    "Input Gain",      "dB", -18.0f,  18.0f,   0.0f, 0},
  {HC_P_OUT_GAIN,   "Output Gain",     "dB", -18.0f,  18.0f,   0.0f, 0},
  {HC_P_AI_PROFILE, "Listen Profile",  "",     0.0f,   5.0f,   0.0f, 1},

  {HC_P_HPF_HZ,     "High-Pass",       "Hz",  20.0f, 320.0f,  24.0f, 0},
  {HC_P_GATE_TH,    "Gate Threshold",  "dB", -80.0f, -10.0f, -80.0f, 0},

  {HC_P_SCULPT_AMT, "Sculpt Amount",   "%",    0.0f, 100.0f,  25.0f, 0},
  {HC_P_SCULPT_TILT,"Sculpt Tone",     "dB",  -6.0f,   6.0f,   0.0f, 0},

  {HC_P_EQ_ON,      "EQ Power",        "",     0.0f,   1.0f,   1.0f, 1},
  {HC_P_EQ_LOW_DB,  "Low 100Hz",       "dB", -12.0f,  12.0f,   0.0f, 0},
  {HC_P_EQ_LMID_DB, "LoMid 400Hz",     "dB", -12.0f,  12.0f,   0.0f, 0},
  {HC_P_EQ_HMID_DB, "HiMid 2.5kHz",    "dB", -12.0f,  12.0f,   0.0f, 0},
  {HC_P_EQ_HIGH_DB, "High 8kHz",       "dB", -12.0f,  12.0f,   0.0f, 0},
  {HC_P_EQ_DYN_AMT, "Dynamic Depth",   "%",    0.0f, 100.0f,  30.0f, 0},

  {HC_P_TR_ON,      "Transient Power", "",     0.0f,   1.0f,   1.0f, 1},
  {HC_P_TR_ATTACK,  "Attack Punch",    "%", -100.0f, 100.0f,   0.0f, 0},
  {HC_P_TR_SUSTAIN, "Sustain Body",    "%", -100.0f, 100.0f,   0.0f, 0},

  {HC_P_EXC_ON,     "Exciter Power",   "",     0.0f,   1.0f,   1.0f, 1},
  {HC_P_EXC_DRIVE,  "Exciter Drive",   "%",    0.0f, 100.0f,  20.0f, 0},
  {HC_P_EXC_MODE,   "Exciter Mode",    "",     0.0f,   3.0f,   1.0f, 1},
  {HC_P_EXC_MIX,    "Exciter Mix",     "%",    0.0f, 100.0f,  35.0f, 0},

  {HC_P_CMP_ON,     "Comp Power",      "",     0.0f,   1.0f,   1.0f, 1},
  {HC_P_CMP_THRESH, "Comp Threshold",  "dB", -42.0f,   0.0f, -18.0f, 0},
  {HC_P_CMP_RATIO,  "Comp Ratio",      ":1",   1.0f,  12.0f,   3.2f, 0},
  {HC_P_CMP_ATK,    "Comp Attack",     "ms",   0.5f,  80.0f,  10.0f, 0},
  {HC_P_CMP_REL,    "Comp Release",    "ms",  20.0f, 500.0f, 110.0f, 0},
  {HC_P_CMP_MODE,   "Comp Mode",       "",     0.0f,   2.0f,   0.0f, 1},
  {HC_P_CMP_MIX,    "Comp Mix",        "%",    0.0f, 100.0f,  75.0f, 0},

  {HC_P_CLIP_DRIVE, "Clipper Drive",   "%",    0.0f, 100.0f,   0.0f, 0},
  {HC_P_CLIP_CEIL,  "Clipper Ceil",    "dB",  -6.0f,   0.0f,  -0.3f, 0},
  {HC_P_EQ_MODE,    "EQ Curve",        "",     0.0f,   1.0f,   0.0f, 1},

  HR_RING_PARAM_TABLE(HC_P_RINGS)
};

typedef struct {
  float sr;
  float p[HR_MAX_PARAMS];
  int num_params;
  hr_spsc_q gui_q;

  hr_biquad hpf_l, hpf_r;
  hr_biquad eq_l[4], eq_r[4];
  hr_bezeq4 bez_eq;
  hr_biquad tilt_lo_l, tilt_lo_r, tilt_hi_l, tilt_hi_r;
  hr_lr4_stereo x_lo, x_mid, x_hi;
  hr_biquad ap_b0_mid_l, ap_b0_mid_r, ap_b0_hi_l, ap_b0_hi_r;
  hr_biquad ap_b1_hi_l, ap_b1_hi_r;
  hr_dc_block exc_dc_l, exc_dc_r;
  hr_os4_chan clip_os_l, clip_os_r;

  float gate_env, gate_gain;
  int gate_hold;
  float dyn_env;
  float tr_fast, tr_slow;
  hr_comp comp;
  hr_analyzer an;

  float comp_gr_db;
  float max_gr_db;
  float tube_glow;
  int ai_dirty;
  int coeffs_dirty;
  hr_smooth sm; /* gain / mix / bypass smoothing */
  hr_rings rings;
} hc_dsp;

static inline void hc_update_coeffs(hc_dsp *d) {
  float sr = d->sr;
  if (d->p[HC_P_HPF_HZ] > 21.0f) {
    hr_bq_hp(&d->hpf_l, sr, d->p[HC_P_HPF_HZ], 0.707f);
    hr_bq_hp(&d->hpf_r, sr, d->p[HC_P_HPF_HZ], 0.707f);
  } else {
    hr_bq_bypass(&d->hpf_l); hr_bq_bypass(&d->hpf_r);
  }
  hr_bq_lowshelf (&d->eq_l[0], sr,  100.0f, 0.75f, d->p[HC_P_EQ_LOW_DB]);
  hr_bq_lowshelf (&d->eq_r[0], sr,  100.0f, 0.75f, d->p[HC_P_EQ_LOW_DB]);
  hr_bq_peak     (&d->eq_l[1], sr,  400.0f, 1.00f, d->p[HC_P_EQ_LMID_DB]);
  hr_bq_peak     (&d->eq_r[1], sr,  400.0f, 1.00f, d->p[HC_P_EQ_LMID_DB]);
  hr_bq_peak     (&d->eq_l[2], sr, 2500.0f, 0.90f, d->p[HC_P_EQ_HMID_DB]);
  hr_bq_peak     (&d->eq_r[2], sr, 2500.0f, 0.90f, d->p[HC_P_EQ_HMID_DB]);
  hr_bq_highshelf(&d->eq_l[3], sr, 8000.0f, 0.707f,d->p[HC_P_EQ_HIGH_DB]);
  hr_bq_highshelf(&d->eq_r[3], sr, 8000.0f, 0.707f,d->p[HC_P_EQ_HIGH_DB]);

  float tilt = d->p[HC_P_SCULPT_TILT];
  hr_bq_lowshelf (&d->tilt_lo_l, sr,  350.0f, 0.65f, -tilt * 0.6f);
  hr_bq_lowshelf (&d->tilt_lo_r, sr,  350.0f, 0.65f, -tilt * 0.6f);
  hr_bq_highshelf(&d->tilt_hi_l, sr, 2200.0f, 0.65f,  tilt * 0.6f);
  hr_bq_highshelf(&d->tilt_hi_r, sr, 2200.0f, 0.65f,  tilt * 0.6f);

  hr_lr4_set(&d->x_lo,  sr, 180.0f);
  hr_lr4_set(&d->x_mid, sr, 1400.0f);
  hr_lr4_set(&d->x_hi,  sr, 5500.0f);
  /* Match LR4 all-pass phase shifts so b0+b1+b2+b3 sums 0.0 dB flat */
  hr_bq_ap(&d->ap_b0_mid_l, sr, 1400.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b0_mid_r, sr, 1400.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b0_hi_l,  sr, 5500.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b0_hi_r,  sr, 5500.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b1_hi_l,  sr, 5500.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b1_hi_r,  sr, 5500.0f, 0.70710678f);
  d->coeffs_dirty = 0;
}

static inline void hc_reset_state(hc_dsp *d) {
  d->sm.init = 0;
  hr_bq_reset(&d->hpf_l); hr_bq_reset(&d->hpf_r);
  for (int i = 0; i < 4; i++) { hr_bq_reset(&d->eq_l[i]); hr_bq_reset(&d->eq_r[i]); }
  hr_bezeq4_init(&d->bez_eq, (double)d->sr);
  hr_bq_reset(&d->tilt_lo_l); hr_bq_reset(&d->tilt_lo_r);
  hr_bq_reset(&d->tilt_hi_l); hr_bq_reset(&d->tilt_hi_r);
  hr_lr4_reset(&d->x_lo); hr_lr4_reset(&d->x_mid); hr_lr4_reset(&d->x_hi);
  hr_bq_reset(&d->ap_b0_mid_l); hr_bq_reset(&d->ap_b0_mid_r);
  hr_bq_reset(&d->ap_b0_hi_l);  hr_bq_reset(&d->ap_b0_hi_r);
  hr_bq_reset(&d->ap_b1_hi_l);  hr_bq_reset(&d->ap_b1_hi_r);
  hr_dc_reset(&d->exc_dc_l); hr_dc_reset(&d->exc_dc_r);
  hr_os4_reset(&d->clip_os_l); hr_os4_reset(&d->clip_os_r);
  d->gate_env = 0.0f; d->gate_gain = 1.0f; d->gate_hold = 0;
  d->dyn_env = 0.0f;
  d->tr_fast = 0.0f; d->tr_slow = 0.0f;
  hr_comp_reset(&d->comp);
  d->comp_gr_db = 0.0f; d->max_gr_db = 0.0f;
  hr_rings_reset(&d->rings);
  hc_update_coeffs(d);
}

static inline void hc_init(hc_dsp *d, float sr) {
  memset(d, 0, sizeof(*d));
  d->sr = (sr > 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  d->num_params = HC_NUM_PARAMS;
  for (int i = 0; i < HC_NUM_PARAMS; i++) d->p[i] = hc_param_table[i].def;
  d->gate_gain = 1.0f;
  hr_bezeq4_init(&d->bez_eq, (double)d->sr); /* Analog Curve EQ needs the real rate (memset left it at 0) */
  hr_analyzer_init(&d->an, d->sr);
  hr_rings_init(&d->rings, d->sr);
  hc_update_coeffs(d);
}

static inline void hc_ai_apply(hc_dsp *d) {
  int prof = (int)hr_clampf(d->p[HC_P_AI_PROFILE], 0.0f, 5.0f);
  /* Profiles: 0 Full Bus, 1 Drums, 2 Bass/808, 3 Synth/Lead, 4 Guitar/Keys, 5 Vocal */
  static const float hpf[6]    = { 28.0f, 32.0f, 24.0f, 95.0f, 110.0f, 90.0f };
  static const float eq[6][4]  = {
    {  1.2f, -1.8f,  1.2f,  1.5f }, /* Bus */
    {  2.4f, -2.5f,  2.2f,  2.0f }, /* Drums */
    {  3.0f, -2.2f,  1.4f, -1.5f }, /* Bass */
    { -1.0f, -1.8f,  2.0f,  2.4f }, /* Synth */
    { -0.5f, -2.0f,  1.8f,  1.6f }, /* Guitar/Keys */
    { -1.5f, -2.6f,  2.8f,  2.5f }  /* Vocal */
  };
  static const float atk[6]    = {  12.0f, 38.0f, 18.0f, 10.0f, 15.0f,  0.0f };
  static const float sust[6]   = {   0.0f,-12.0f, 20.0f, 10.0f,  5.0f,  8.0f };
  static const float drv[6]    = {  22.0f, 32.0f, 45.0f, 28.0f, 24.0f, 18.0f };
  static const float cmp_r[6]  = {   2.4f,  4.0f,  4.5f,  3.0f,  2.8f,  3.5f };

  int has_audio = (d->an.ai_samples > 256 && d->an.ai_peak_max > 0.002);
  float low_adj = 0.0f, lmid_adj = 0.0f, hmid_adj = 0.0f, hi_adj = 0.0f;
  float cmp_th = -19.0f;
  float atk_adj = 0.0f;
  if (has_audio) {
    double inv = 1.0 / (double)d->an.ai_samples;
    float e0 = 0, e1 = 0, e2 = 0, e3 = 0, avg = 0;
    for (int i = 0; i < HR_SPEC_BANDS; i++) {
      float db = (float)(10.0 * log10(d->an.ai_band_acc[i] * inv + 1e-10)) + hr_pink_band_offset(i);
      avg += db;
      if (i < 9) e0 += db / 9.0f;
      else if (i < 17) e1 += db / 8.0f;
      else if (i < 24) e2 += db / 7.0f;
      else e3 += db / 8.0f;
    }
    avg /= (float)HR_SPEC_BANDS;
    low_adj  = hr_clampf(-(e0 - avg) * 0.22f, -3.5f, 3.5f);
    lmid_adj = hr_clampf(-(e1 - avg) * 0.28f, -4.0f, 2.5f);
    hmid_adj = hr_clampf(-(e2 - avg) * 0.24f, -3.0f, 3.5f);
    hi_adj   = hr_clampf(-(e3 - avg) * 0.22f, -3.0f, 3.5f);
    float rms_db = (float)(-0.691 + 10.0 * log10(d->an.ai_lufs_acc * inv + 1e-10));
    cmp_th = hr_clampf(rms_db - 4.5f, -34.0f, -8.0f);
    if (d->an.ai_crest_db < 7.0f) atk_adj = 14.0f;
    else if (d->an.ai_crest_db > 15.0f) atk_adj = -10.0f;
  }

  d->p[HC_P_HPF_HZ]      = hpf[prof];
  d->p[HC_P_SCULPT_AMT]  = 45.0f;
  d->p[HC_P_SCULPT_TILT] = (prof == 2) ? -1.2f : (prof == 5 ? 1.5f : 0.6f);
  d->p[HC_P_EQ_ON]       = 1.0f;
  d->p[HC_P_EQ_LOW_DB]   = hr_clampf(eq[prof][0] + low_adj,  -6.0f, 6.0f);
  d->p[HC_P_EQ_LMID_DB]  = hr_clampf(eq[prof][1] + lmid_adj, -6.0f, 4.0f);
  d->p[HC_P_EQ_HMID_DB]  = hr_clampf(eq[prof][2] + hmid_adj, -5.0f, 6.0f);
  d->p[HC_P_EQ_HIGH_DB]  = hr_clampf(eq[prof][3] + hi_adj,   -5.0f, 6.0f);
  d->p[HC_P_EQ_DYN_AMT]  = 42.0f;
  d->p[HC_P_TR_ON]       = 1.0f;
  d->p[HC_P_TR_ATTACK]   = hr_clampf(atk[prof] + atk_adj, -40.0f, 60.0f);
  d->p[HC_P_TR_SUSTAIN]  = sust[prof];
  d->p[HC_P_EXC_ON]      = 1.0f;
  d->p[HC_P_EXC_DRIVE]   = drv[prof];
  d->p[HC_P_EXC_MODE]    = (prof == 2) ? 0.0f : (prof == 1 ? 2.0f : 1.0f);
  d->p[HC_P_EXC_MIX]     = 40.0f;
  d->p[HC_P_CMP_ON]      = 1.0f;
  d->p[HC_P_CMP_THRESH]  = cmp_th;
  d->p[HC_P_CMP_RATIO]   = cmp_r[prof];
  d->p[HC_P_CMP_ATK]     = (prof == 1) ? 18.0f : 8.0f;
  d->p[HC_P_CMP_REL]     = 95.0f;
  d->p[HC_P_CMP_MIX]     = 75.0f;
  d->p[HC_P_CLIP_DRIVE]  = (prof == 1 || prof == 2) ? 28.0f : 12.0f;

  d->an.ai_listening = 0;
  d->ai_dirty = 1;
  d->coeffs_dirty = 1;
}

static inline void hc_drain_gui(hc_dsp *d) {
  hr_gui_msg m;
  while (hr_spsc_pop(&d->gui_q, &m)) {
    if (m.type == HR_MSG_PARAM && m.id >= 0 && m.id < HC_NUM_PARAMS) {
      d->p[m.id] = hr_clampf(m.value, hc_param_table[m.id].min, hc_param_table[m.id].max);
      d->coeffs_dirty = 1;
    } else if (m.type == HR_MSG_AI_START) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 1);
    } else if (m.type == HR_MSG_AI_START_FULL) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 2);
    } else if (m.type == HR_MSG_AI_CANCEL) {
      hr_analyzer_cancel_ai(&d->an);
    } else if (m.type == HR_MSG_AI_APPLY_NOW) {
      hc_ai_apply(d);
    } else if (m.type == HR_MSG_RESET) {
      for (int i = 0; i < HC_NUM_PARAMS; i++) d->p[i] = hc_param_table[i].def;
      d->coeffs_dirty = 1;
      d->ai_dirty = 1;
    }
  }
}

static inline void hc_process(hc_dsp *d, const float *in_l, const float *in_r,
                              float *out_l, float *out_r, uint32_t n) {
  /* GUI queue is drained by the CLAP wrapper (hr_clap_plugin.c) so host gesture/param events are never dropped. */
  if (d->coeffs_dirty) hc_update_coeffs(d);
  float *ring_p = &d->p[HC_P_RINGS];
  hr_rings_begin(&d->rings, ring_p, d->sr);

  float byp_t = d->p[HC_P_BYPASS] > 0.5f ? 1.0f : 0.0f;
  float in_g_t = hr_db2lin(d->p[HC_P_IN_GAIN]);
  float out_g_t = hr_db2lin(d->p[HC_P_OUT_GAIN]);
  float gate_th = hr_db2lin(d->p[HC_P_GATE_TH]);
  float sculpt = d->p[HC_P_SCULPT_AMT] * 0.01f;
  int eq_on = d->p[HC_P_EQ_ON] > 0.5f;
  float dyn_eq = d->p[HC_P_EQ_DYN_AMT] * 0.01f;
  int tr_on = d->p[HC_P_TR_ON] > 0.5f;
  float tr_atk = d->p[HC_P_TR_ATTACK] * 0.01f;
  float tr_sus = d->p[HC_P_TR_SUSTAIN] * 0.01f;
  int exc_on = d->p[HC_P_EXC_ON] > 0.5f;
  float exc_drv = d->p[HC_P_EXC_DRIVE] * 0.01f;
  int exc_mode = (int)d->p[HC_P_EXC_MODE];
  float exc_mix_t = exc_on ? d->p[HC_P_EXC_MIX] * 0.01f : 0.0f;
  int cmp_on = d->p[HC_P_CMP_ON] > 0.5f;
  float cmp_th = d->p[HC_P_CMP_THRESH];
  float cmp_rat = d->p[HC_P_CMP_RATIO];
  float cmp_atk = d->p[HC_P_CMP_ATK];
  float cmp_rel = d->p[HC_P_CMP_REL];
  int cmp_mode = (int)hr_clampf(d->p[HC_P_CMP_MODE], 0.0f, 2.0f); /* 0=Vintage Opto, 1=Modern VCA, 2=Punch FET */
  float cmp_mix_t = cmp_on ? d->p[HC_P_CMP_MIX] * 0.01f : 0.0f;
  float clip_drv = d->p[HC_P_CLIP_DRIVE] * 0.01f;
  float clip_ceil = hr_db2lin(d->p[HC_P_CLIP_CEIL]);

  float sm_c = hr_onepole_coeff(HR_SM_TIME_S, d->sr);
  float sm_cb = hr_onepole_coeff(HR_SM_BYP_TIME_S, d->sr);
  int snap = !d->sm.init;
  d->sm.init = 1;
  float f_c = hr_onepole_coeff(0.004f, d->sr);
  float s_c = hr_onepole_coeff(0.055f, d->sr);
  float g_a = hr_onepole_coeff(0.003f, d->sr);
  float g_r = hr_onepole_coeff(0.080f, d->sr);
  float dyn_a = hr_onepole_coeff(0.008f, d->sr);
  float dyn_r = hr_onepole_coeff(0.085f, d->sr);
  float dc_r = 1.0f - (31.4f / d->sr);
  int gate_hold_samps = (int)(d->sr * 0.035f);
  float tube_acc = 0.0f;
  float min_comp_gr = 0.0f;
  float min_clip_g = 1.0f; /* lowest clipper gain this block; converted to dB once after the loop */
  /* Sculpt band gains only change when the analyzer's tonal balance (every 32 samples) changes */
  float sc_key[4] = {NAN, NAN, NAN, NAN};
  float sc_g[4] = {1.0f, 1.0f, 1.0f, 1.0f};

  for (uint32_t i = 0; i < n; i++) {
    float raw_l = hr_in_safe(in_l[i]);
    float raw_r = hr_in_safe(in_r[i]);
    float l = raw_l;
    float r = raw_r;
    hr_rings_listen(&d->rings, ring_p, raw_l, raw_r);

    /* Smoothed controls (gain / mix / bypass): no zipper or click on automation */
    float byp   = hr_sm_step(&d->sm.v[0], byp_t, sm_cb, snap);
    float in_g  = hr_sm_step(&d->sm.v[1], in_g_t, sm_c, snap);
    float out_g = hr_sm_step(&d->sm.v[2], out_g_t, sm_c, snap);
    float exc_mix = hr_sm_step(&d->sm.v[3], exc_mix_t, sm_c, snap);
    float cmp_mix = hr_sm_step(&d->sm.v[4], cmp_mix_t, sm_c, snap);

    if (byp >= 1.0f) {
      hr_rings_solo(&d->rings, ring_p, raw_l, raw_r, &l, &r, d->sr, sm_c);
      out_l[i] = l;
      out_r[i] = r;
      hr_analyzer_push(&d->an, raw_l, raw_r, d->sr);
      continue;
    }

    l *= in_g;
    r *= in_g;

    /* 0. Rings out first, so nothing after this reacts to them */
    if (d->rings.any) hr_rings_cut(&d->rings, &l, &r, sm_c);

    /* 1. HPF + Gate (with 35 ms hold + 3 dB hysteresis to prevent chatter) */
    l = hr_bq_proc(&d->hpf_l, l);
    r = hr_bq_proc(&d->hpf_r, r);
    if (d->p[HC_P_GATE_TH] > -79.0f) {
      float pk = fmaxf(fabsf(l), fabsf(r));
      d->gate_env = hr_flush_denorm(d->gate_env + (pk > d->gate_env ? g_a : g_r) * (pk - d->gate_env));
      float tgt;
      if (d->gate_env >= gate_th) {
        d->gate_hold = gate_hold_samps;
        tgt = 1.0f;
      } else if (d->gate_hold > 0) {
        d->gate_hold--;
        tgt = 1.0f;
      } else {
        tgt = (d->gate_env >= gate_th * 0.707f) ? d->gate_gain : 0.05f;
      }
      d->gate_gain = hr_flush_denorm(d->gate_gain + (tgt > d->gate_gain ? g_a : g_r) * (tgt - d->gate_gain));
      l *= d->gate_gain;
      r *= d->gate_gain;
    } else {
      d->gate_gain = hr_flush_denorm(d->gate_gain + g_a * (1.0f - d->gate_gain));
    }

    /* 2. Spectral Sculpt (tilt + phase-coherent 4-band LR4 dynamic balancing) */
    if (sculpt > 0.01f || fabsf(d->p[HC_P_SCULPT_TILT]) > 0.05f) {
      l = hr_bq_proc(&d->tilt_hi_l, hr_bq_proc(&d->tilt_lo_l, l));
      r = hr_bq_proc(&d->tilt_hi_r, hr_bq_proc(&d->tilt_lo_r, r));
      if (sculpt > 0.01f) {
        float b0l, b0r, h1l, h1r, b1l, b1r, h2l, h2r, b2l, b2r, b3l, b3r;
        hr_lr4_split(&d->x_lo,  l,   r,   &b0l, &b0r, &h1l, &h1r);
        hr_lr4_split(&d->x_mid, h1l, h1r, &b1l, &b1r, &h2l, &h2r);
        hr_lr4_split(&d->x_hi,  h2l, h2r, &b2l, &b2r, &b3l, &b3r);
        /* All-pass phase alignment for flat 0.0 dB unity sum */
        b0l = hr_bq_proc(&d->ap_b0_hi_l, hr_bq_proc(&d->ap_b0_mid_l, b0l));
        b0r = hr_bq_proc(&d->ap_b0_hi_r, hr_bq_proc(&d->ap_b0_mid_r, b0r));
        b1l = hr_bq_proc(&d->ap_b1_hi_l, b1l);
        b1r = hr_bq_proc(&d->ap_b1_hi_r, b1r);
        /* Only average active bands (> -60 dB) so band-limited stems (808/kick/hat) aren't distorted */
        float sum_t = 0.0f;
        int active_b = 0;
        for (int b = 0; b < 4; b++) {
          if (d->an.tonal_4[b] > -60.0f) { sum_t += d->an.tonal_4[b]; active_b++; }
        }
        if (active_b >= 2) {
          if (sc_key[0] != d->an.tonal_4[0] || sc_key[1] != d->an.tonal_4[1] ||
              sc_key[2] != d->an.tonal_4[2] || sc_key[3] != d->an.tonal_4[3]) {
            float avg_t = sum_t / (float)active_b;
            for (int b = 0; b < 4; b++) sc_key[b] = d->an.tonal_4[b];
            sc_g[0] = (d->an.tonal_4[0] > -60.0f) ? hr_db2lin(hr_clampf(avg_t - d->an.tonal_4[0], -4.5f, 4.5f) * 0.28f * sculpt) : 1.0f;
            sc_g[1] = (d->an.tonal_4[1] > -60.0f) ? hr_db2lin(hr_clampf(avg_t - d->an.tonal_4[1], -4.5f, 4.5f) * 0.32f * sculpt) : 1.0f;
            sc_g[2] = (d->an.tonal_4[2] > -60.0f) ? hr_db2lin(hr_clampf(avg_t - d->an.tonal_4[2], -4.5f, 4.5f) * 0.32f * sculpt) : 1.0f;
            sc_g[3] = (d->an.tonal_4[3] > -60.0f) ? hr_db2lin(hr_clampf(avg_t - d->an.tonal_4[3], -4.5f, 4.5f) * 0.28f * sculpt) : 1.0f;
          }
          float g0 = sc_g[0], g1 = sc_g[1], g2 = sc_g[2], g3 = sc_g[3];
          l = b0l * g0 + b1l * g1 + b2l * g2 + b3l * g3;
          r = b0r * g0 + b1r * g1 + b2r * g2 + b3r * g3;
        } else {
          l = b0l + b1l + b2l + b3l;
          r = b0r + b1r + b2r + b3r;
        }
      }
    }

    /* 3. 4-Band Dynamic EQ (Digital Biquad or Analog Curve via Airwindows BezEQ4, MIT) */
    if (eq_on) {
      float el = l, er = r;
      if (d->p[HC_P_EQ_MODE] > 0.5f) {
        float b_lo   = hr_clampf(0.5f + d->p[HC_P_EQ_LOW_DB]  * (0.35f / 12.0f), 0.1f, 0.9f);
        float b_lmid = hr_clampf(0.5f + d->p[HC_P_EQ_LMID_DB] * (0.35f / 12.0f), 0.1f, 0.9f);
        float b_hmid = hr_clampf(0.5f + d->p[HC_P_EQ_HMID_DB] * (0.35f / 12.0f), 0.1f, 0.9f);
        float b_hi   = hr_clampf(0.5f + d->p[HC_P_EQ_HIGH_DB] * (0.35f / 12.0f), 0.1f, 0.9f);
        hr_bezeq4_process(&d->bez_eq, &el, &er, b_hi, b_hmid, b_lmid, b_lo, 0.5f, 0.5f, 0.5f, 0.5f);
      } else {
        for (int b = 0; b < 4; b++) {
          el = hr_bq_proc(&d->eq_l[b], el);
          er = hr_bq_proc(&d->eq_r[b], er);
        }
      }
      if (dyn_eq > 0.005f) {
        float pk = fmaxf(fabsf(l), fabsf(r));
        d->dyn_env = hr_flush_denorm(d->dyn_env + (pk > d->dyn_env ? dyn_a : dyn_r) * (pk - d->dyn_env));
        float env_norm = hr_clampf(d->dyn_env * 2.5f, 0.0f, 1.0f);
        float dyn_w = hr_clampf(1.0f - dyn_eq * 0.35f + dyn_eq * 0.35f * env_norm, 0.5f, 1.0f);
        l = hr_lerp(l, el, dyn_w);
        r = hr_lerp(r, er, dyn_w);
      } else {
        l = el;
        r = er;
      }
    }

    /* 4. Transient Shaper (level-normalized dB-like ratio) */
    if (tr_on && (fabsf(tr_atk) > 0.01f || fabsf(tr_sus) > 0.01f)) {
      float pk = fmaxf(fabsf(l), fabsf(r));
      d->tr_fast = hr_flush_denorm(d->tr_fast + f_c * (pk - d->tr_fast));
      d->tr_slow = hr_flush_denorm(d->tr_slow + s_c * (pk - d->tr_slow));
      float rel_diff = (d->tr_fast - d->tr_slow) / (d->tr_slow + 0.015f);
      float gain = 1.0f;
      if (rel_diff > 0.0f) gain += tr_atk * hr_clampf(rel_diff * 0.75f, 0.0f, 1.2f);
      else gain += tr_sus * hr_clampf((-rel_diff) * 0.65f, 0.0f, 1.0f);
      gain = hr_clampf(gain, 0.25f, 2.5f);
      l *= gain;
      r *= gain;
    }

    /* 5. Exciter (with DC blocker for asymmetric Tube / Warm modes) */
    if (exc_drv > 0.005f && exc_mix > 0.005f) {
      l = hr_lerp(l, hr_sat_sample(l, exc_drv, exc_mode), exc_mix);
      r = hr_lerp(r, hr_sat_sample(r, exc_drv, exc_mode), exc_mix);
      if (exc_mode == 0 || exc_mode == 2) {
        l = hr_dc_proc(&d->exc_dc_l, l, dc_r);
        r = hr_dc_proc(&d->exc_dc_r, r, dc_r);
      }
      tube_acc += (fabsf(l) + fabsf(r)) * exc_drv;
    }

    /* 6. Console Compressor (3 distinct modes: 0=Vintage Opto, 1=Modern VCA, 2=Punch FET) */
    if (cmp_mix > 0.005f) {
      float eff_atk = (cmp_mode == 2) ? fmaxf(0.3f, cmp_atk * 0.45f) : cmp_atk;
      float eff_rel = (cmp_mode == 2) ? fmaxf(15.0f, cmp_rel * 0.65f) : cmp_rel;
      float knee = (cmp_mode == 0) ? 8.0f : (cmp_mode == 1 ? 3.5f : 2.0f);
      float cg = hr_comp_gain(&d->comp, l, r, d->sr, cmp_th, cmp_rat, eff_atk, eff_rel, knee, cmp_mode == 0);
      float mg = hr_lerp(1.0f, cg, cmp_mix);
      l *= mg;
      r *= mg;
      if (cmp_mode == 2 && d->comp.gr_db < -0.5f) {
        /* Subtle FET harmonic punch proportional to compression activity */
        float fet_drv = hr_clampf((-d->comp.gr_db) * 0.015f, 0.0f, 0.18f);
        l = hr_sat_sample(l, fet_drv, 1);
        r = hr_sat_sample(r, fet_drv, 1);
      }
      float eff_gr = d->comp.gr_db * cmp_mix;
      if (eff_gr < min_comp_gr) min_comp_gr = eff_gr;
    } else {
      d->comp.gr_db = 0.0f;
    }

    /* 7. 4x Oversampled Soft Clipper / Density (with real GR metering) */
    if (clip_drv > 0.005f) {
      float g = 1.0f + clip_drv * 3.0f;
      float up_l[4], up_r[4];
      hr_os4_upsample(&d->clip_os_l, l, up_l);
      hr_os4_upsample(&d->clip_os_r, r, up_r);
      float min_g = 1.0f;
      for (int k = 0; k < 4; k++) {
        float xl = up_l[k] * g, xr = up_r[k] * g;
        float yl = tanhf(xl / clip_ceil) * clip_ceil;
        float yr = tanhf(xr / clip_ceil) * clip_ceil;
        if (fabsf(xl) > 1e-4f) { float rl = fabsf(yl) / fabsf(xl); if (rl < min_g) min_g = rl; }
        if (fabsf(xr) > 1e-4f) { float rr = fabsf(yr) / fabsf(xr); if (rr < min_g) min_g = rr; }
        up_l[k] = yl;
        up_r[k] = yr;
      }
      l = hr_os4_downsample(&d->clip_os_l, up_l);
      r = hr_os4_downsample(&d->clip_os_r, up_r);
      if (min_g < min_clip_g) min_clip_g = min_g; /* lin2db is monotonic: min of dB == dB of min */
    }

    l *= out_g;
    r *= out_g;
    if (byp > 0.0f) { /* bypass crossfade */
      l += (raw_l - l) * byp;
      r += (raw_r - r) * byp;
    }
    hr_rings_solo(&d->rings, ring_p, raw_l, raw_r, &l, &r, d->sr, sm_c);
    out_l[i] = hr_flush_denorm(l);
    out_r[i] = hr_flush_denorm(r);
    /* Tap pre-FX input during Mix Listen so AI analysis is idempotent */
    if (d->an.ai_listening) {
      hr_analyzer_push(&d->an, raw_l, raw_r, d->sr);
    } else {
      hr_analyzer_push(&d->an, out_l[i], out_r[i], d->sr);
    }

    if (d->an.ai_listening && d->an.ai_samples >= d->an.ai_target_samples) {
      hc_ai_apply(d);
    }
  }

  d->comp_gr_db = cmp_on ? min_comp_gr : 0.0f;
  float min_clip_gr = (min_clip_g < 1.0f) ? hr_lin2db(min_clip_g) : 0.0f;
  if (min_clip_gr > 0.0f) min_clip_gr = 0.0f;
  d->max_gr_db = (clip_drv > 0.005f) ? min_clip_gr : 0.0f;
  d->tube_glow = hr_clampf((n > 0 ? tube_acc / (float)n : 0.0f) * 2.5f + exc_drv * 0.35f, 0.0f, 1.0f);
}

#endif /* HR_CHANNEL_CORE_H */
