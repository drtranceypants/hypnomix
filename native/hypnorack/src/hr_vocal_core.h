/*
 * HypnoVocal — AI Vocal Suite DSP Core (C99)
 * Chain: Input -> Ring cuts -> Breath/Gate & HPF -> Auto-Level (Vocal Rider) -> Split-Band De-Esser ->
 *        4-Band Vocal EQ (Body/De-Mud/Presence/Air) -> Dual Serial Compressor (Optical + FET) ->
 *        12AX7 Tube Saturation -> Dimension Doubler/Chorus -> Vintage Plate Reverb & Stereo Delay -> Output + Vocal Listen DSP.
 */
#ifndef HR_VOCAL_CORE_H
#define HR_VOCAL_CORE_H

#include "hr_dsp_common.h"
#include "hr_rings.h"

#define HV_DEL_MAX 131072
#define HV_DEL_MASK (HV_DEL_MAX - 1)
#define HV_CHOR_MAX 16384
#define HV_CHOR_MASK (HV_CHOR_MAX - 1)

enum {
  HV_P_BYPASS = 0,
  HV_P_IN_GAIN,
  HV_P_OUT_GAIN,
  HV_P_AI_STYLE,
  /* Breath / Gate & HPF */
  HV_P_HPF_HZ,
  HV_P_GATE_TH,
  /* Auto-Level (Vocal Rider) */
  HV_P_AL_ON,
  HV_P_AL_TARGET,
  HV_P_AL_STRENGTH,
  /* Split-Band De-Esser */
  HV_P_DS_ON,
  HV_P_DS_FREQ,
  HV_P_DS_THRESH,
  HV_P_DS_DEPTH,
  /* 4-Band Vocal EQ */
  HV_P_EQ_ON,
  HV_P_EQ_BODY,
  HV_P_EQ_MUD,
  HV_P_EQ_PRES,
  HV_P_EQ_AIR,
  /* Dual Serial Compressor (Optical + FET) */
  HV_P_CMP_ON,
  HV_P_OPT_AMT,
  HV_P_FET_THRESH,
  HV_P_FET_RATIO,
  /* 12AX7 Tube Saturation */
  HV_P_SAT_DRIVE,
  HV_P_SAT_MODE,
  /* Dimension (Chorus / Doubler) */
  HV_P_DIM_ON,
  HV_P_DIM_WIDTH,
  HV_P_DIM_MIX,
  /* Space (Plate Reverb + Tempo Delay) */
  HV_P_REV_MIX,
  HV_P_REV_DECAY,
  HV_P_DLY_MIX,
  HV_P_DLY_MS,
  HV_P_DLY_FB,
  /* Ring finder: one block at the end, see hr_rings.h */
  HV_P_RINGS,
  HV_NUM_PARAMS = HV_P_RINGS + HR_RP_COUNT
};

static const hr_param_desc hv_param_table[HV_NUM_PARAMS] = {
  {HV_P_BYPASS,     "Bypass",           "",     0.0f,   1.0f,   0.0f, 1},
  {HV_P_IN_GAIN,    "Preamp Trim",      "dB", -18.0f,  18.0f,   0.0f, 0},
  {HV_P_OUT_GAIN,   "Output Level",     "dB", -18.0f,  18.0f,   0.0f, 0},
  {HV_P_AI_STYLE,   "Vocal Listen Style","",    0.0f,   4.0f,   0.0f, 1},

  {HV_P_HPF_HZ,     "High-Pass",        "Hz",  40.0f, 240.0f,  85.0f, 0},
  {HV_P_GATE_TH,    "Breath Gate",      "dB", -80.0f, -20.0f, -80.0f, 0},

  {HV_P_AL_ON,      "Auto-Level On",    "",     0.0f,   1.0f,   1.0f, 1},
  {HV_P_AL_TARGET,  "Target Level",     "dB", -28.0f,  -6.0f, -16.0f, 0},
  {HV_P_AL_STRENGTH,"Rider Strength",   "%",    0.0f, 100.0f,  45.0f, 0},

  {HV_P_DS_ON,      "De-Esser On",      "",     0.0f,   1.0f,   1.0f, 1},
  {HV_P_DS_FREQ,    "Sibilance Hz",     "Hz",3500.0f,10000.0f,6500.0f, 0},
  {HV_P_DS_THRESH,  "De-Ess Thresh",    "dB", -40.0f,   0.0f, -22.0f, 0},
  {HV_P_DS_DEPTH,   "De-Ess Depth",     "%",    0.0f, 100.0f,  45.0f, 0},

  {HV_P_EQ_ON,      "Vocal EQ On",      "",     0.0f,   1.0f,   1.0f, 1},
  {HV_P_EQ_BODY,    "Body 180Hz",       "dB",  -8.0f,   8.0f,   0.0f, 0},
  {HV_P_EQ_MUD,     "De-Mud 380Hz",     "dB", -10.0f,   6.0f,  -1.5f, 0},
  {HV_P_EQ_PRES,    "Presence 3.2k",    "dB",  -8.0f,   8.0f,   1.5f, 0},
  {HV_P_EQ_AIR,     "Silk Air 10k",     "dB",  -8.0f,   8.0f,   2.0f, 0},

  {HV_P_CMP_ON,     "Comp Power",       "",     0.0f,   1.0f,   1.0f, 1},
  {HV_P_OPT_AMT,    "Optical Smooth",    "%",    0.0f, 100.0f,  38.0f, 0},
  {HV_P_FET_THRESH, "FET Thresh",  "dB", -36.0f,   0.0f, -16.0f, 0},
  {HV_P_FET_RATIO,  "FET Ratio",   ":1",   1.5f,  12.0f,   4.0f, 0},

  {HV_P_SAT_DRIVE,  "12AX7 Tube",       "%",    0.0f, 100.0f,  22.0f, 0},
  {HV_P_SAT_MODE,   "Sat Character",    "",     0.0f,   3.0f,   0.0f, 1},

  {HV_P_DIM_ON,     "Dimension On",     "",     0.0f,   1.0f,   1.0f, 1},
  {HV_P_DIM_WIDTH,  "Doubler Width",    "%",    0.0f, 100.0f,  35.0f, 0},
  {HV_P_DIM_MIX,    "Dimension Mix",    "%",    0.0f, 100.0f,  18.0f, 0},

  {HV_P_REV_MIX,    "Plate Reverb",     "%",    0.0f, 100.0f,  16.0f, 0},
  {HV_P_REV_DECAY,  "Plate Decay",      "s",    0.3f,   4.5f,   1.6f, 0},
  {HV_P_DLY_MIX,    "Tape Delay",       "%",    0.0f, 100.0f,  12.0f, 0},
  {HV_P_DLY_MS,     "Delay Time",       "ms",  60.0f, 650.0f, 280.0f, 0},
  {HV_P_DLY_FB,     "Delay Feedback",   "%",    0.0f,  80.0f,  32.0f, 0},

  HR_RING_PARAM_TABLE(HV_P_RINGS)
};

/* Sample-rate-scaled 4-comb + 2-allpass vintage plate reverb (zero-heap, up to 192 kHz) */
#define HV_C_MAX 6600
#define HV_A_MAX 1500

typedef struct {
  float sr;
  float p[HR_MAX_PARAMS];
  int num_params;
  hr_spsc_q gui_q;

  hr_biquad hpf_l, hpf_r;
  hr_biquad ds_bp_l, ds_bp_r;
  hr_biquad eq_l[4], eq_r[4];
  hr_biquad dly_lp_l, dly_lp_r;
  hr_dc_block sat_dc_l, sat_dc_r;

  float gate_env, gate_gain;
  int gate_hold;
  float al_env, al_gain;
  float ds_env, ds_gr_db;
  hr_comp opt_comp, fet_comp;

  /* Dimension chorus/doubler */
  float chor_l[HV_CHOR_MAX], chor_r[HV_CHOR_MAX];
  int chor_wp;
  float chor_ph;

  /* Vintage plate reverb (SR-scaled active lengths) */
  float cb0[HV_C_MAX], cb1[HV_C_MAX], cb2[HV_C_MAX], cb3[HV_C_MAX];
  float ap0[HV_A_MAX], ap1[HV_A_MAX];
  int c0_len, c1_len, c2_len, c3_len, a0_len, a1_len;
  float lp0, lp1, lp2, lp3;
  int cp0, cp1, cp2, cp3, app0, app1;

  /* Stereo ping-pong tape delay */
  float del_l[HV_DEL_MAX], del_r[HV_DEL_MAX];
  int del_wp;
  int dly_a, dly_b;   /* delay taps (samples): a = playing, b = the one being faded in when Delay Time moves */
  int dly_fade;       /* samples left in the a->b crossfade (0 = none); a moving Delay Time never clicks */

  hr_analyzer an;

  float comp_gr_db;
  float max_gr_db; /* De-esser GR for UI meter */
  float tube_glow;
  int ai_dirty;
  int coeffs_dirty;
  hr_smooth sm; /* gain / mix / bypass smoothing */
  hr_rings rings;
} hv_dsp;

static inline void hv_update_coeffs(hv_dsp *d) {
  float sr = d->sr;
  hr_bq_hp(&d->hpf_l, sr, d->p[HV_P_HPF_HZ], 0.707f);
  hr_bq_hp(&d->hpf_r, sr, d->p[HV_P_HPF_HZ], 0.707f);

  hr_bq_bp(&d->ds_bp_l, sr, d->p[HV_P_DS_FREQ], 1.6f);
  hr_bq_bp(&d->ds_bp_r, sr, d->p[HV_P_DS_FREQ], 1.6f);

  hr_bq_peak     (&d->eq_l[0], sr,  180.0f, 0.90f, d->p[HV_P_EQ_BODY]);
  hr_bq_peak     (&d->eq_r[0], sr,  180.0f, 0.90f, d->p[HV_P_EQ_BODY]);
  hr_bq_peak     (&d->eq_l[1], sr,  380.0f, 1.15f, d->p[HV_P_EQ_MUD]);
  hr_bq_peak     (&d->eq_r[1], sr,  380.0f, 1.15f, d->p[HV_P_EQ_MUD]);
  hr_bq_peak     (&d->eq_l[2], sr, 3200.0f, 0.95f, d->p[HV_P_EQ_PRES]);
  hr_bq_peak     (&d->eq_r[2], sr, 3200.0f, 0.95f, d->p[HV_P_EQ_PRES]);
  hr_bq_highshelf(&d->eq_l[3], sr,10000.0f, 0.707f,d->p[HV_P_EQ_AIR]);
  hr_bq_highshelf(&d->eq_r[3], sr,10000.0f, 0.707f,d->p[HV_P_EQ_AIR]);

  hr_bq_lp(&d->dly_lp_l, sr, 3800.0f, 0.707f);
  hr_bq_lp(&d->dly_lp_r, sr, 3800.0f, 0.707f);
  d->coeffs_dirty = 0;
}

static inline void hv_init_reverb_lens(hv_dsp *d) {
  float scale = d->sr / 48000.0f;
  d->c0_len = (int)hr_clampf(1559.0f * scale, 256.0f, (float)(HV_C_MAX - 1));
  d->c1_len = (int)hr_clampf(1619.0f * scale, 256.0f, (float)(HV_C_MAX - 1));
  d->c2_len = (int)hr_clampf(1493.0f * scale, 256.0f, (float)(HV_C_MAX - 1));
  d->c3_len = (int)hr_clampf(1427.0f * scale, 256.0f, (float)(HV_C_MAX - 1));
  d->a0_len = (int)hr_clampf(225.0f  * scale,  64.0f, (float)(HV_A_MAX - 1));
  d->a1_len = (int)hr_clampf(341.0f  * scale,  64.0f, (float)(HV_A_MAX - 1));
}

static inline void hv_reset_state(hv_dsp *d) {
  d->sm.init = 0;
  hr_bq_reset(&d->hpf_l); hr_bq_reset(&d->hpf_r);
  hr_bq_reset(&d->ds_bp_l); hr_bq_reset(&d->ds_bp_r);
  for (int i = 0; i < 4; i++) { hr_bq_reset(&d->eq_l[i]); hr_bq_reset(&d->eq_r[i]); }
  hr_bq_reset(&d->dly_lp_l); hr_bq_reset(&d->dly_lp_r);
  hr_dc_reset(&d->sat_dc_l); hr_dc_reset(&d->sat_dc_r);
  d->gate_env = 0.0f; d->gate_gain = 1.0f; d->gate_hold = 0;
  d->al_env = 0.0f; d->al_gain = 1.0f;
  d->ds_env = 0.0f; d->ds_gr_db = 0.0f;
  hr_comp_reset(&d->opt_comp); hr_comp_reset(&d->fet_comp);
  memset(d->chor_l, 0, sizeof(d->chor_l)); memset(d->chor_r, 0, sizeof(d->chor_r));
  d->chor_wp = 0; d->chor_ph = 0.0f;
  memset(d->cb0, 0, sizeof(d->cb0)); memset(d->cb1, 0, sizeof(d->cb1));
  memset(d->cb2, 0, sizeof(d->cb2)); memset(d->cb3, 0, sizeof(d->cb3));
  memset(d->ap0, 0, sizeof(d->ap0)); memset(d->ap1, 0, sizeof(d->ap1));
  d->lp0 = d->lp1 = d->lp2 = d->lp3 = 0.0f;
  d->cp0 = d->cp1 = d->cp2 = d->cp3 = d->app0 = d->app1 = 0;
  memset(d->del_l, 0, sizeof(d->del_l)); memset(d->del_r, 0, sizeof(d->del_r));
  d->del_wp = 0;
  d->dly_a = d->dly_b = -1; d->dly_fade = 0;
  d->comp_gr_db = 0.0f; d->max_gr_db = 0.0f;
  hv_init_reverb_lens(d);
  hr_rings_reset(&d->rings);
  hv_update_coeffs(d);
}

static inline void hv_init(hv_dsp *d, float sr) {
  memset(d, 0, sizeof(*d));
  d->sr = (sr > 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  d->num_params = HV_NUM_PARAMS;
  for (int i = 0; i < HV_NUM_PARAMS; i++) d->p[i] = hv_param_table[i].def;
  d->gate_gain = 1.0f;
  d->al_gain = 1.0f;
  d->dly_a = d->dly_b = -1; /* no delay tap yet (0 would start a crossfade from a 0-sample tap) */
  hv_init_reverb_lens(d);
  hr_analyzer_init(&d->an, d->sr);
  hr_rings_init(&d->rings, d->sr);
  hv_update_coeffs(d);
}

static inline void hv_ai_apply(hv_dsp *d) {
  int style = (int)hr_clampf(d->p[HV_P_AI_STYLE], 0.0f, 4.0f);
  /* Styles: 0 Modern Pop, 1 Rap/Trap, 2 Rock/Gritty, 3 Ethereal/R&B, 4 Broadcast */
  static const float eq[5][4] = {
    {  0.5f, -2.5f,  2.4f,  3.2f }, /* Pop */
    {  1.2f, -3.0f,  3.2f,  2.2f }, /* Rap/Trap */
    {  1.6f, -2.2f,  3.5f,  1.8f }, /* Rock */
    {  0.8f, -2.0f,  1.4f,  3.8f }, /* Ethereal/R&B */
    {  2.2f, -3.2f,  2.5f,  1.2f }  /* Broadcast */
  };
  static const float opt[5] = { 48.0f, 55.0f, 45.0f, 38.0f, 62.0f };
  static const float sat[5] = { 24.0f, 32.0f, 52.0f, 28.0f, 14.0f };
  static const float rev[5] = { 22.0f, 12.0f, 18.0f, 38.0f,  0.0f };
  static const float dly[5] = { 16.0f, 14.0f, 12.0f, 26.0f,  0.0f };
  static const float dim[5] = { 22.0f, 15.0f, 18.0f, 36.0f,  0.0f };

  int has_audio = (d->an.ai_samples > 256 && d->an.ai_peak_max > 0.002);
  float mud_adj = 0.0f, pres_adj = 0.0f, air_adj = 0.0f;
  float ds_th = -24.0f, ds_dep = 55.0f;
  float fet_th = (style == 1 || style == 2) ? -20.0f : -16.0f;
  if (has_audio) {
    double inv = 1.0 / (double)d->an.ai_samples;
    float mud_e = 0, pres_e = 0, air_e = 0, avg = 0;
    for (int i = 0; i < HR_SPEC_BANDS; i++) {
      float db = (float)(10.0 * log10(d->an.ai_band_acc[i] * inv + 1e-10)) + hr_pink_band_offset(i);
      avg += db;
      if (i >= 9 && i <= 14) mud_e += db / 6.0f;
      if (i >= 19 && i <= 23) pres_e += db / 5.0f;
      if (i >= 26) air_e += db / 6.0f;
    }
    avg /= (float)HR_SPEC_BANDS;
    mud_adj  = hr_clampf(-(mud_e  - avg) * 0.25f, -3.5f, 1.5f);
    pres_adj = hr_clampf(-(pres_e - avg) * 0.20f, -2.0f, 3.0f);
    air_adj  = hr_clampf(-(air_e  - avg) * 0.22f, -2.0f, 3.5f);
    float rms_db = (float)(-0.691 + 10.0 * log10(d->an.ai_lufs_acc * inv + 1e-10));
    fet_th = hr_clampf(rms_db - 2.5f, -32.0f, -8.0f);
    /* Sibilance-adaptive De-Esser */
    if (d->an.ai_sib_ratio > 0.75f) { ds_th = -28.0f; ds_dep = 70.0f; }
    else if (d->an.ai_sib_ratio < 0.25f) { ds_th = -19.0f; ds_dep = 35.0f; }
  }

  d->p[HV_P_HPF_HZ]      = (style == 4) ? 70.0f : 95.0f;
  d->p[HV_P_AL_ON]       = 1.0f;
  d->p[HV_P_AL_TARGET]   = (style == 4) ? -14.0f : -16.0f;
  d->p[HV_P_AL_STRENGTH] = 58.0f;
  d->p[HV_P_DS_ON]       = 1.0f;
  d->p[HV_P_DS_FREQ]     = (style == 1) ? 7200.0f : 6500.0f;
  d->p[HV_P_DS_THRESH]   = ds_th;
  d->p[HV_P_DS_DEPTH]    = ds_dep;
  d->p[HV_P_EQ_ON]       = 1.0f;
  d->p[HV_P_EQ_BODY]     = eq[style][0];
  d->p[HV_P_EQ_MUD]      = hr_clampf(eq[style][1] + mud_adj,  -7.0f, 3.0f);
  d->p[HV_P_EQ_PRES]     = hr_clampf(eq[style][2] + pres_adj, -4.0f, 6.0f);
  d->p[HV_P_EQ_AIR]      = hr_clampf(eq[style][3] + air_adj,  -4.0f, 6.5f);
  d->p[HV_P_CMP_ON]      = 1.0f;
  d->p[HV_P_OPT_AMT]     = opt[style];
  d->p[HV_P_FET_THRESH]  = fet_th;
  d->p[HV_P_FET_RATIO]   = (style == 1 || style == 2) ? 6.0f : 4.0f;
  d->p[HV_P_SAT_DRIVE]   = sat[style];
  d->p[HV_P_SAT_MODE]    = (style == 2) ? 3.0f : 0.0f;
  d->p[HV_P_DIM_ON]      = (dim[style] > 1.0f) ? 1.0f : 0.0f;
  d->p[HV_P_DIM_WIDTH]   = 45.0f;
  d->p[HV_P_DIM_MIX]     = dim[style];
  d->p[HV_P_REV_MIX]     = rev[style];
  d->p[HV_P_REV_DECAY]   = (style == 3) ? 2.8f : 1.5f;
  d->p[HV_P_DLY_MIX]     = dly[style];
  d->p[HV_P_DLY_FB]      = (style == 3) ? 45.0f : 28.0f;

  d->an.ai_listening = 0;
  d->ai_dirty = 1;
  d->coeffs_dirty = 1;
}

static inline void hv_drain_gui(hv_dsp *d) {
  hr_gui_msg m;
  while (hr_spsc_pop(&d->gui_q, &m)) {
    if (m.type == HR_MSG_PARAM && m.id >= 0 && m.id < HV_NUM_PARAMS) {
      d->p[m.id] = hr_clampf(m.value, hv_param_table[m.id].min, hv_param_table[m.id].max);
      d->coeffs_dirty = 1;
    } else if (m.type == HR_MSG_AI_START) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 1);
    } else if (m.type == HR_MSG_AI_START_FULL) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 2);
    } else if (m.type == HR_MSG_AI_CANCEL) {
      hr_analyzer_cancel_ai(&d->an);
    } else if (m.type == HR_MSG_AI_APPLY_NOW) {
      hv_ai_apply(d);
    } else if (m.type == HR_MSG_RESET) {
      for (int i = 0; i < HV_NUM_PARAMS; i++) d->p[i] = hv_param_table[i].def;
      d->coeffs_dirty = 1;
      d->ai_dirty = 1;
    }
  }
}

static inline void hv_process(hv_dsp *d, const float *in_l, const float *in_r,
                              float *out_l, float *out_r, uint32_t n) {
  /* GUI queue is drained by the CLAP wrapper (hr_clap_plugin.c) so host gesture/param events are never dropped. */
  if (d->coeffs_dirty) hv_update_coeffs(d);
  float *ring_p = &d->p[HV_P_RINGS];
  hr_rings_begin(&d->rings, ring_p, d->sr);

  float byp_t = d->p[HV_P_BYPASS] > 0.5f ? 1.0f : 0.0f;
  float in_g_t = hr_db2lin(d->p[HV_P_IN_GAIN]);
  float out_g_t = hr_db2lin(d->p[HV_P_OUT_GAIN]);
  float gate_th = hr_db2lin(d->p[HV_P_GATE_TH]);
  int al_on = d->p[HV_P_AL_ON] > 0.5f;
  float al_tgt = d->p[HV_P_AL_TARGET];
  float al_str = d->p[HV_P_AL_STRENGTH] * 0.01f;
  int ds_on = d->p[HV_P_DS_ON] > 0.5f;
  float ds_th = d->p[HV_P_DS_THRESH];
  float ds_dep = d->p[HV_P_DS_DEPTH] * 0.01f;
  int eq_on = d->p[HV_P_EQ_ON] > 0.5f;
  int cmp_on = d->p[HV_P_CMP_ON] > 0.5f;
  float opt_amt = d->p[HV_P_OPT_AMT] * 0.01f;
  float fet_th = d->p[HV_P_FET_THRESH];
  float fet_rat = d->p[HV_P_FET_RATIO];
  float sat_drv = d->p[HV_P_SAT_DRIVE] * 0.01f;
  int sat_mode = (int)d->p[HV_P_SAT_MODE];
  int dim_on = d->p[HV_P_DIM_ON] > 0.5f;
  float dim_w = d->p[HV_P_DIM_WIDTH] * 0.01f;
  float dim_mix_t = dim_on ? d->p[HV_P_DIM_MIX] * 0.01f : 0.0f;
  float rev_mix_t = d->p[HV_P_REV_MIX] * 0.01f;
  float rev_fb = hr_clampf(0.55f + (d->p[HV_P_REV_DECAY] / 4.5f) * 0.36f, 0.50f, 0.92f);
  float dly_mix_t = d->p[HV_P_DLY_MIX] * 0.01f;
  int dly_tgt = (int)hr_clampf(d->p[HV_P_DLY_MS] * 0.001f * d->sr, 64.0f, (float)(HV_DEL_MAX - 64));
  int dly_xf = (int)(0.050f * d->sr);   /* 50 ms crossfade between the old and new tap */
  if (dly_xf < 1) dly_xf = 1;
  if (d->dly_a < 0) { d->dly_a = d->dly_b = dly_tgt; d->dly_fade = 0; }
  float dly_fb = d->p[HV_P_DLY_FB] * 0.01f;

  float sm_c = hr_onepole_coeff(HR_SM_TIME_S, d->sr);
  float sm_cb = hr_onepole_coeff(HR_SM_BYP_TIME_S, d->sr);
  int snap = !d->sm.init;
  d->sm.init = 1;
  float g_a = hr_onepole_coeff(0.004f, d->sr);
  float g_r = hr_onepole_coeff(0.090f, d->sr);
  float al_c = hr_onepole_coeff(0.280f, d->sr);
  float al_rel = hr_onepole_coeff(0.650f, d->sr);
  float ds_a = hr_onepole_coeff(0.0015f, d->sr);
  float ds_r = hr_onepole_coeff(0.035f, d->sr);
  float rev_damp = hr_onepole_coeff(0.00018f, d->sr); /* SR-scaled plate damping (~5.5 kHz) */
  float dc_r = 1.0f - (31.4f / d->sr);
  int gate_hold_samps = (int)(d->sr * 0.040f);
  float chor_inc = (float)(HR_TWO_PI * 0.85f / d->sr);
  float tube_acc = 0.0f;
  float min_comp_gr = 0.0f;
  float min_ds_gr = 0.0f;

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
    float dim_mix = hr_sm_step(&d->sm.v[3], dim_mix_t, sm_c, snap);
    float rev_mix = hr_sm_step(&d->sm.v[4], rev_mix_t, sm_c, snap);
    float dly_mix = hr_sm_step(&d->sm.v[5], dly_mix_t, sm_c, snap);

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

    /* 1. HPF + Breath Gate (with 40 ms hold + 3 dB hysteresis) */
    l = hr_bq_proc(&d->hpf_l, l);
    r = hr_bq_proc(&d->hpf_r, r);
    if (d->p[HV_P_GATE_TH] > -79.0f) {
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
        tgt = (d->gate_env >= gate_th * 0.707f) ? d->gate_gain : 0.08f;
      }
      d->gate_gain = hr_flush_denorm(d->gate_gain + (tgt > d->gate_gain ? g_a : g_r) * (tgt - d->gate_gain));
      l *= d->gate_gain;
      r *= d->gate_gain;
    } else {
      d->gate_gain = hr_flush_denorm(d->gate_gain + g_a * (1.0f - d->gate_gain));
    }

    /* 2. Auto-Level Vocal Rider (relaxes smoothly to unity in pauses) */
    if (al_on && al_str > 0.01f) {
      float sq = 0.5f * (l * l + r * r);
      d->al_env = hr_flush_denorm(d->al_env + al_c * (sq - d->al_env));
      float rms_db = (d->al_env > 1e-8f) ? (10.0f * log10f(d->al_env)) : -80.0f;
      if (rms_db > -50.0f) {
        float diff = hr_clampf(al_tgt - rms_db, -10.0f, 10.0f) * al_str * 0.65f;
        float tgt_g = hr_db2lin(diff);
        d->al_gain += al_c * (tgt_g - d->al_gain);
      } else {
        d->al_gain += al_rel * (1.0f - d->al_gain);
      }
      l *= d->al_gain;
      r *= d->al_gain;
    } else {
      d->al_gain += al_rel * (1.0f - d->al_gain);
    }

    /* 3. Split-Band De-Esser */
    if (ds_on && ds_dep > 0.01f) {
      float sib_l = hr_bq_proc(&d->ds_bp_l, l);
      float sib_r = hr_bq_proc(&d->ds_bp_r, r);
      float spk = fmaxf(fabsf(sib_l), fabsf(sib_r));
      d->ds_env = hr_flush_denorm(d->ds_env + (spk > d->ds_env ? ds_a : ds_r) * (spk - d->ds_env));
      float sdb = hr_lin2db(d->ds_env);
      float over = sdb - ds_th;
      float gr = (over > 0.0f) ? (-over * 0.75f * ds_dep) : 0.0f;
      gr = hr_clampf(gr, -14.0f, 0.0f);
      d->ds_gr_db = gr;
      if (gr < min_ds_gr) min_ds_gr = gr;
      float atten = 1.0f - hr_db2lin(gr);
      l -= sib_l * atten;
      r -= sib_r * atten;
    } else {
      d->ds_gr_db = 0.0f;
    }

    /* 4. 4-Band Vocal EQ */
    if (eq_on) {
      for (int b = 0; b < 4; b++) {
        l = hr_bq_proc(&d->eq_l[b], l);
        r = hr_bq_proc(&d->eq_r[b], r);
      }
    }

    /* 5. Dual Serial Compressor: Optical -> FET (activity-proportional makeup) */
    if (cmp_on) {
      float g1 = 1.0f;
      if (opt_amt > 0.01f) {
        float opt_th = -6.0f - opt_amt * 28.0f;
        g1 = hr_comp_gain(&d->opt_comp, l, r, d->sr, opt_th, 3.0f, 12.0f, 180.0f, 8.0f, 1);
        /* Adaptive makeup only compensates actual compression (never boosts silence noise floor) */
        float makeup1 = hr_db2lin(hr_clampf((-d->opt_comp.gr_db) * 0.55f, 0.0f, opt_amt * 4.5f));
        l *= g1 * makeup1;
        r *= g1 * makeup1;
      } else {
        d->opt_comp.gr_db = 0.0f;
      }
      float g2 = hr_comp_gain(&d->fet_comp, l, r, d->sr, fet_th, fet_rat, 1.5f, 55.0f, 3.0f, 0);
      float makeup2 = hr_db2lin(hr_clampf((-d->fet_comp.gr_db) * 0.35f, 0.0f, 4.0f));
      l *= g2 * makeup2;
      r *= g2 * makeup2;
      float tot_gr = d->opt_comp.gr_db + d->fet_comp.gr_db;
      if (tot_gr < min_comp_gr) min_comp_gr = tot_gr;
    } else {
      d->opt_comp.gr_db = 0.0f;
      d->fet_comp.gr_db = 0.0f;
    }

    /* 6. 12AX7 Tube Saturation (with DC blocker for asymmetric modes) */
    if (sat_drv > 0.005f) {
      l = hr_sat_sample(l, sat_drv, sat_mode);
      r = hr_sat_sample(r, sat_drv, sat_mode);
      if (sat_mode == 0 || sat_mode == 2) {
        l = hr_dc_proc(&d->sat_dc_l, l, dc_r);
        r = hr_dc_proc(&d->sat_dc_r, r, dc_r);
      }
      tube_acc += (fabsf(l) + fabsf(r)) * sat_drv;
    }

    /* 7. Dimension (Linearly Interpolated Stereo Doubler / Chorus — safe up to 192 kHz) */
    if (dim_mix > 0.005f) {
      d->chor_l[d->chor_wp] = l;
      d->chor_r[d->chor_wp] = r;
      d->chor_ph += chor_inc;
      if (d->chor_ph > (float)HR_TWO_PI) d->chor_ph -= (float)HR_TWO_PI;
      float mod_l = 12.0f + dim_w * 14.0f + sinf(d->chor_ph) * (4.0f + dim_w * 5.0f);
      float mod_r = 15.0f + dim_w * 18.0f + cosf(d->chor_ph) * (4.0f + dim_w * 5.0f);
      float dfl = hr_clampf(mod_l * 0.001f * d->sr, 1.0f, (float)(HV_CHOR_MAX - 4));
      float dfr = hr_clampf(mod_r * 0.001f * d->sr, 1.0f, (float)(HV_CHOR_MAX - 4));
      int dl0 = (int)dfl; float fl = dfl - (float)dl0;
      int dr0 = (int)dfr; float fr = dfr - (float)dr0;
      float wl = hr_lerp(d->chor_l[(d->chor_wp - dl0) & HV_CHOR_MASK],
                         d->chor_l[(d->chor_wp - dl0 - 1) & HV_CHOR_MASK], fl);
      float wr = hr_lerp(d->chor_r[(d->chor_wp - dr0) & HV_CHOR_MASK],
                         d->chor_r[(d->chor_wp - dr0 - 1) & HV_CHOR_MASK], fr);
      d->chor_wp = (d->chor_wp + 1) & HV_CHOR_MASK;
      l = hr_lerp(l, 0.7f * l + 0.55f * wl, dim_mix);
      r = hr_lerp(r, 0.7f * r + 0.55f * wr, dim_mix);
    }

    /* 8. Vintage Plate Reverb (SR-scaled comb/allpass lengths & damping) */
    float rev_l = 0.0f, rev_r = 0.0f;
    if (rev_mix > 0.005f) {
      float mono = 0.5f * (l + r);
      float y0 = d->cb0[d->cp0]; d->lp0 = hr_flush_denorm(d->lp0 + rev_damp * (y0 - d->lp0)); d->cb0[d->cp0] = hr_flush_denorm(mono + d->lp0 * rev_fb); d->cp0 = (d->cp0 + 1) % d->c0_len;
      float y1 = d->cb1[d->cp1]; d->lp1 = hr_flush_denorm(d->lp1 + rev_damp * (y1 - d->lp1)); d->cb1[d->cp1] = hr_flush_denorm(mono + d->lp1 * rev_fb); d->cp1 = (d->cp1 + 1) % d->c1_len;
      float y2 = d->cb2[d->cp2]; d->lp2 = hr_flush_denorm(d->lp2 + rev_damp * (y2 - d->lp2)); d->cb2[d->cp2] = hr_flush_denorm(mono + d->lp2 * rev_fb); d->cp2 = (d->cp2 + 1) % d->c2_len;
      float y3 = d->cb3[d->cp3]; d->lp3 = hr_flush_denorm(d->lp3 + rev_damp * (y3 - d->lp3)); d->cb3[d->cp3] = hr_flush_denorm(mono + d->lp3 * rev_fb); d->cp3 = (d->cp3 + 1) % d->c3_len;
      float sl = 0.25f * (y0 + y2);
      float sr_v = 0.25f * (y1 + y3);
      float a0 = d->ap0[d->app0]; float o0 = -0.5f * sl + a0; d->ap0[d->app0] = hr_flush_denorm(sl + 0.5f * o0); d->app0 = (d->app0 + 1) % d->a0_len;
      float a1 = d->ap1[d->app1]; float o1 = -0.5f * sr_v + a1; d->ap1[d->app1] = hr_flush_denorm(sr_v + 0.5f * o1); d->app1 = (d->app1 + 1) % d->a1_len;
      rev_l = o0;
      rev_r = o1;
    }

    /* 9. Stereo Ping-Pong Tape Delay */
    float dl_out = 0.0f, dr_out = 0.0f;
    if (d->dly_fade == 0 && dly_tgt != d->dly_a) { d->dly_b = dly_tgt; d->dly_fade = dly_xf; }
    if (dly_mix > 0.005f) {
      float tap_l = d->del_l[(d->del_wp - d->dly_a) & HV_DEL_MASK];
      float tap_r = d->del_r[(d->del_wp - (d->dly_a * 3) / 4) & HV_DEL_MASK];
      if (d->dly_fade > 0) {   /* old tap out, new tap in: no jump in the delayed signal */
        float g = 1.0f - (float)d->dly_fade / (float)dly_xf;
        float nb_l = d->del_l[(d->del_wp - d->dly_b) & HV_DEL_MASK];
        float nb_r = d->del_r[(d->del_wp - (d->dly_b * 3) / 4) & HV_DEL_MASK];
        tap_l += (nb_l - tap_l) * g;
        tap_r += (nb_r - tap_r) * g;
      }
      dl_out = hr_bq_proc(&d->dly_lp_l, tap_l);
      dr_out = hr_bq_proc(&d->dly_lp_r, tap_r);
      d->del_l[d->del_wp] = hr_flush_denorm(l + dr_out * dly_fb);
      d->del_r[d->del_wp] = hr_flush_denorm(r + dl_out * dly_fb);
      d->del_wp = (d->del_wp + 1) & HV_DEL_MASK;
    }
    if (d->dly_fade > 0 && --d->dly_fade == 0) d->dly_a = d->dly_b;

    l = (l + rev_l * rev_mix * 0.7f + dl_out * dly_mix * 0.65f) * out_g;
    r = (r + rev_r * rev_mix * 0.7f + dr_out * dly_mix * 0.65f) * out_g;

    if (byp > 0.0f) { /* bypass crossfade */
      l += (raw_l - l) * byp;
      r += (raw_r - r) * byp;
    }
    hr_rings_solo(&d->rings, ring_p, raw_l, raw_r, &l, &r, d->sr, sm_c);
    out_l[i] = hr_flush_denorm(l);
    out_r[i] = hr_flush_denorm(r);
    /* Tap pre-FX input during Vocal Listen so AI analysis is idempotent */
    if (d->an.ai_listening) {
      hr_analyzer_push(&d->an, raw_l, raw_r, d->sr);
    } else {
      hr_analyzer_push(&d->an, out_l[i], out_r[i], d->sr);
    }

    if (d->an.ai_listening && d->an.ai_samples >= d->an.ai_target_samples) {
      hv_ai_apply(d);
    }
  }

  d->comp_gr_db = cmp_on ? min_comp_gr : 0.0f;
  d->max_gr_db = ds_on ? min_ds_gr : 0.0f;
  d->tube_glow = hr_clampf((n > 0 ? tube_acc / (float)n : 0.0f) * 2.5f + sat_drv * 0.45f, 0.0f, 1.0f);
}

#endif /* HR_VOCAL_CORE_H */
