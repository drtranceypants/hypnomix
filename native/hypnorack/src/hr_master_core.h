/*
 * HypnoMaster — AI Mastering Console DSP Core (C99)
 * Chain: Input -> 5-Band M/S Mastering EQ -> Low-End Focus -> Tonal Stabilizer ->
 *        Multiband Exciter -> 4-Band Dynamics -> 4-Band Stereo Imager ->
 *        True-Peak Lookahead Maximizer -> Output + 32-Band Analyzer & Master Listen DSP.
 */
#ifndef HR_MASTER_CORE_H
#define HR_MASTER_CORE_H

#include "hr_dsp_common.h"

enum {
  HM_P_BYPASS = 0,
  HM_P_IN_GAIN,
  HM_P_OUT_CEIL,
  HM_P_AI_GENRE,
  /* 5-Band Mastering EQ */
  HM_P_EQ_ON,
  HM_P_EQ_LOW_DB,
  HM_P_EQ_LMID_DB,
  HM_P_EQ_MID_DB,
  HM_P_EQ_PRES_DB,
  HM_P_EQ_AIR_DB,
  HM_P_EQ_SIDE_AIR,
  /* Low-End Focus & Stabilizer */
  HM_P_LOW_FOCUS,
  HM_P_STABILIZER,
  /* Vintage Exciter */
  HM_P_EXC_ON,
  HM_P_EXC_DRIVE,
  HM_P_EXC_MODE,
  HM_P_EXC_MIX,
  /* 4-Band Dynamics */
  HM_P_DYN_ON,
  HM_P_DYN_THRESH,
  HM_P_DYN_RATIO,
  HM_P_DYN_ATK,
  HM_P_DYN_REL,
  HM_P_DYN_MIX,
  /* 4-Band Stereo Imager */
  HM_P_IMG_ON,
  HM_P_IMG_LOW_W,
  HM_P_IMG_MID_W,
  HM_P_IMG_HIGH_W,
  HM_P_IMG_MONO_HZ,
  /* True-Peak Dual-Stage Maximizer */
  HM_P_MAX_ON,
  HM_P_MAX_THRESH,
  HM_P_MAX_REL,
  HM_P_MAX_MODE,
  HM_P_MAX_PRECLIP_MODE, /* 0=Off, 1=Soft Clip, 2=Fast Transient (4x OS) */
  HM_P_MAX_PEAK_SHAVE,   /* 0..100% Stage-1 shave depth */
  HM_P_EQ_MODE,          /* 0=Digital (Biquad), 1=Analog Curve (Airwindows BezEQ4, MIT) */
  HM_NUM_PARAMS
};

static const hr_param_desc hm_param_table[HM_NUM_PARAMS] = {
  {HM_P_BYPASS,      "Bypass",          "",    0.0f,   1.0f,   0.0f, 1},
  {HM_P_IN_GAIN,     "Input Trim",      "dB", -12.0f, 12.0f,   0.0f, 0},
  {HM_P_OUT_CEIL,    "Ceiling",         "dB",  -6.0f,  0.0f,  -1.0f, 0},
  {HM_P_AI_GENRE,    "Listen Target",   "",     0.0f,  5.0f,   0.0f, 1},

  {HM_P_EQ_ON,       "EQ Power",        "",     0.0f,  1.0f,   1.0f, 1},
  {HM_P_EQ_LOW_DB,   "EQ Low 65Hz",     "dB",  -8.0f,  8.0f,   0.0f, 0},
  {HM_P_EQ_LMID_DB,  "EQ LoMid 250Hz",  "dB",  -8.0f,  8.0f,   0.0f, 0},
  {HM_P_EQ_MID_DB,   "EQ Mid 1.2kHz",   "dB",  -8.0f,  8.0f,   0.0f, 0},
  {HM_P_EQ_PRES_DB,  "EQ Pres 4.5kHz",  "dB",  -8.0f,  8.0f,   0.0f, 0},
  {HM_P_EQ_AIR_DB,   "EQ Air 11kHz",    "dB",  -8.0f,  8.0f,   0.0f, 0},
  {HM_P_EQ_SIDE_AIR, "Side Air",        "dB",  -4.0f,  6.0f,   0.0f, 0},

  {HM_P_LOW_FOCUS,   "Low-End Focus",   "%",    0.0f, 100.0f,  0.0f, 0},
  {HM_P_STABILIZER,  "Tonal Stabilizer","%",    0.0f, 100.0f,  0.0f, 0},

  {HM_P_EXC_ON,      "Exciter Power",   "",     0.0f,  1.0f,   1.0f, 1},
  {HM_P_EXC_DRIVE,   "Exciter Drive",   "%",    0.0f, 100.0f, 18.0f, 0},
  {HM_P_EXC_MODE,    "Exciter Mode",    "",     0.0f,  3.0f,   0.0f, 1},
  {HM_P_EXC_MIX,     "Exciter Mix",     "%",    0.0f, 100.0f, 35.0f, 0},

  {HM_P_DYN_ON,      "Dynamics Power",  "",     0.0f,  1.0f,   1.0f, 1},
  {HM_P_DYN_THRESH,  "Dyn Threshold",   "dB", -36.0f,  0.0f, -14.0f, 0},
  {HM_P_DYN_RATIO,   "Dyn Ratio",       ":1",   1.0f,  8.0f,   2.2f, 0},
  {HM_P_DYN_ATK,     "Dyn Attack",      "ms",   1.0f, 80.0f,  18.0f, 0},
  {HM_P_DYN_REL,     "Dyn Release",     "ms",  25.0f,500.0f, 140.0f, 0},
  {HM_P_DYN_MIX,     "Dyn Mix",         "%",    0.0f, 100.0f, 55.0f, 0},

  {HM_P_IMG_ON,      "Imager Power",    "",     0.0f,  1.0f,   1.0f, 1},
  {HM_P_IMG_LOW_W,   "Low Width",       "%",    0.0f, 150.0f, 85.0f, 0},
  {HM_P_IMG_MID_W,   "Mid Width",       "%",    0.0f, 180.0f,105.0f, 0},
  {HM_P_IMG_HIGH_W,  "High Width",      "%",    0.0f, 200.0f,115.0f, 0},
  {HM_P_IMG_MONO_HZ, "Mono Bass Hz",    "Hz",  20.0f, 220.0f, 90.0f, 0},

  {HM_P_MAX_ON,           "Maximizer Power", "",     0.0f,  1.0f,   1.0f, 1},
  {HM_P_MAX_THRESH,       "Max Threshold",   "dB", -20.0f,  0.0f,  -4.0f, 0},
  {HM_P_MAX_REL,          "Max Release",     "ms",  10.0f,250.0f,  60.0f, 0},
  {HM_P_MAX_MODE,         "Limiter Mode",    "",     0.0f,  3.0f,   1.0f, 1},
  {HM_P_MAX_PRECLIP_MODE, "Pre-Clip Mode",   "",     0.0f,  2.0f,   0.0f, 1},
  {HM_P_MAX_PEAK_SHAVE,   "Peak Shave",      "%",    0.0f,100.0f,   0.0f, 0},
  {HM_P_EQ_MODE,          "EQ Curve",        "",     0.0f,  1.0f,   0.0f, 1}
};

typedef struct {
  float sr;
  float p[HR_MAX_PARAMS];
  int num_params;
  hr_spsc_q gui_q;

  /* EQ filters (L/R + Side Air + Analog Curve BezEQ4) */
  hr_biquad eq_l[5], eq_r[5], side_air;
  hr_bezeq4 bez_eq;
  hr_biquad low_punch_l, low_punch_r;
  /* DC blockers after Exciter saturation (prevents Tube/Warm DC offset) */
  hr_dc_block exc_dc_l, exc_dc_r;

  /* 4-band crossover (140Hz / 1.2kHz / 6kHz) + all-pass phase matching */
  hr_lr4_stereo x_low, x_mid, x_high;
  hr_biquad ap_b0_mid_l, ap_b0_mid_r, ap_b0_hi_l, ap_b0_hi_r;
  hr_biquad ap_b1_hi_l, ap_b1_hi_r;
  hr_lr4_stereo mono_x;

  /* 4-band dynamics compressors */
  hr_comp mb_comp[4];
  /* Dual-Stage True-Peak Maximizer */
  hr_maximizer max;
  /* Analyzer */
  hr_analyzer an;

  /* Cached UI telemetry */
  float dyn_gr_db;
  float max_gr_db;
  float max_s1_gr_db;
  float max_s2_gr_db;
  float tube_glow;
  int ai_dirty;
  int coeffs_dirty;
  float stab_env[4];
  /* gain/mix/bypass smoothing + fixed-latency delays so bypass / limiter-off keep the reported PDC */
  hr_smooth sm;
  hr_dline dry_dl;  /* raw input, delayed by max.delay_samps (bypass crossfade partner) */
  hr_dline pre_dl;  /* pre-maximizer signal, delayed by max.delay_samps (used when Maximizer is off) */
  int warm;         /* samples the chain has run since leaving bypass (pre-rolls the lookahead) */
} hm_dsp;

static inline void hm_update_coeffs(hm_dsp *d) {
  float sr = d->sr;
  hr_bq_lowshelf (&d->eq_l[0], sr,   65.0f, 0.707f, d->p[HM_P_EQ_LOW_DB]);
  hr_bq_lowshelf (&d->eq_r[0], sr,   65.0f, 0.707f, d->p[HM_P_EQ_LOW_DB]);
  hr_bq_peak     (&d->eq_l[1], sr,  250.0f, 0.90f,  d->p[HM_P_EQ_LMID_DB]);
  hr_bq_peak     (&d->eq_r[1], sr,  250.0f, 0.90f,  d->p[HM_P_EQ_LMID_DB]);
  hr_bq_peak     (&d->eq_l[2], sr, 1200.0f, 0.85f,  d->p[HM_P_EQ_MID_DB]);
  hr_bq_peak     (&d->eq_r[2], sr, 1200.0f, 0.85f,  d->p[HM_P_EQ_MID_DB]);
  hr_bq_peak     (&d->eq_l[3], sr, 4500.0f, 0.95f,  d->p[HM_P_EQ_PRES_DB]);
  hr_bq_peak     (&d->eq_r[3], sr, 4500.0f, 0.95f,  d->p[HM_P_EQ_PRES_DB]);
  hr_bq_highshelf(&d->eq_l[4], sr,11000.0f, 0.707f, d->p[HM_P_EQ_AIR_DB]);
  hr_bq_highshelf(&d->eq_r[4], sr,11000.0f, 0.707f, d->p[HM_P_EQ_AIR_DB]);
  hr_bq_highshelf(&d->side_air,sr, 6500.0f, 0.707f, d->p[HM_P_EQ_SIDE_AIR]);

  float lf = d->p[HM_P_LOW_FOCUS] * 0.01f;
  hr_bq_peak(&d->low_punch_l, sr, 60.0f, 1.1f, lf * 3.2f);
  hr_bq_peak(&d->low_punch_r, sr, 60.0f, 1.1f, lf * 3.2f);

  hr_lr4_set(&d->x_low,  sr, 140.0f);
  hr_lr4_set(&d->x_mid,  sr, 1200.0f);
  hr_lr4_set(&d->x_high, sr, 6000.0f);
  hr_bq_ap(&d->ap_b0_mid_l, sr, 1200.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b0_mid_r, sr, 1200.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b0_hi_l,  sr, 6000.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b0_hi_r,  sr, 6000.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b1_hi_l,  sr, 6000.0f, 0.70710678f);
  hr_bq_ap(&d->ap_b1_hi_r,  sr, 6000.0f, 0.70710678f);
  hr_lr4_set(&d->mono_x, sr, d->p[HM_P_IMG_MONO_HZ]);

  d->coeffs_dirty = 0;
}

static inline void hm_reset_state(hm_dsp *d) {
  for (int i = 0; i < 5; i++) { hr_bq_reset(&d->eq_l[i]); hr_bq_reset(&d->eq_r[i]); }
  hr_bezeq4_init(&d->bez_eq, (double)d->sr);
  hr_bq_reset(&d->side_air);
  hr_bq_reset(&d->low_punch_l); hr_bq_reset(&d->low_punch_r);
  hr_dc_reset(&d->exc_dc_l); hr_dc_reset(&d->exc_dc_r);
  hr_lr4_reset(&d->x_low); hr_lr4_reset(&d->x_mid); hr_lr4_reset(&d->x_high);
  hr_bq_reset(&d->ap_b0_mid_l); hr_bq_reset(&d->ap_b0_mid_r);
  hr_bq_reset(&d->ap_b0_hi_l);  hr_bq_reset(&d->ap_b0_hi_r);
  hr_bq_reset(&d->ap_b1_hi_l);  hr_bq_reset(&d->ap_b1_hi_r);
  hr_lr4_reset(&d->mono_x);
  for (int i = 0; i < 4; i++) { hr_comp_reset(&d->mb_comp[i]); d->stab_env[i] = 0.0f; }
  hr_max_reset(&d->max, d->sr);
  memset(&d->dry_dl, 0, sizeof d->dry_dl);
  memset(&d->pre_dl, 0, sizeof d->pre_dl);
  d->sm.init = 0;
  d->warm = 0;
  d->dyn_gr_db = 0.0f;
  d->max_gr_db = 0.0f;
  d->max_s1_gr_db = 0.0f;
  d->max_s2_gr_db = 0.0f;
  hm_update_coeffs(d);
}

static inline void hm_init(hm_dsp *d, float sr) {
  memset(d, 0, sizeof(*d));
  d->sr = (sr > 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  d->num_params = HM_NUM_PARAMS;
  for (int i = 0; i < HM_NUM_PARAMS; i++) d->p[i] = hm_param_table[i].def;
  hr_max_reset(&d->max, d->sr);
  hr_bezeq4_init(&d->bez_eq, (double)d->sr); /* Analog Curve EQ needs the real rate (memset left it at 0) */
  hr_analyzer_init(&d->an, d->sr);
  hm_update_coeffs(d);
}

/* Master Listen: analyzes tonal balance, LUFS, and stereo width to dial the mastering console */
static inline void hm_ai_apply(hm_dsp *d) {
  int genre = (int)hr_clampf(d->p[HM_P_AI_GENRE], 0.0f, 5.0f);
  /* Genre tonal targets (relative dB for Low, LoMid, Mid, Pres, Air) & target LUFS */
  static const float targets[6][6] = {
    /* EDM/Dubstep */ {  2.2f, -1.2f,  0.0f,  1.0f,  1.8f,  -7.5f },
    /* Pop/Radio   */ {  1.0f, -0.8f,  0.4f,  1.5f,  2.0f,  -9.0f },
    /* Hip-Hop     */ {  2.8f, -1.5f, -0.2f,  0.8f,  1.2f,  -8.5f },
    /* Warm Analog */ {  1.4f,  0.5f,  0.2f, -0.5f,  0.8f, -12.0f },
    /* Acoustic    */ {  0.2f, -0.4f,  0.3f,  0.6f,  1.4f, -13.5f },
    /* Club Loud   */ {  2.6f, -1.6f,  0.2f,  1.2f,  2.2f,  -6.5f }
  };

  float low_e = 0, lmid_e = 0, mid_e = 0, pres_e = 0, air_e = 0;
  float avg_e = 0;
  int has_audio = (d->an.ai_samples > 256 && d->an.ai_peak_max > 0.002);
  if (has_audio) {
    double inv = 1.0 / (double)d->an.ai_samples;
    for (int i = 0; i < HR_SPEC_BANDS; i++) {
      float db = (float)(10.0 * log10(d->an.ai_band_acc[i] * inv + 1e-10)) + hr_pink_band_offset(i);
      avg_e += db;
      if (i < 8) low_e += db / 8.0f;
      else if (i < 15) lmid_e += db / 7.0f;
      else if (i < 21) mid_e += db / 6.0f;
      else if (i < 26) pres_e += db / 5.0f;
      else air_e += db / 6.0f;
    }
    avg_e /= (float)HR_SPEC_BANDS;
    float cur_lufs = (float)(-0.691 + 10.0 * log10(d->an.ai_lufs_acc * inv + 1e-10));
    float avg_corr = (float)(d->an.ai_corr_acc * inv);

    d->p[HM_P_EQ_ON] = 1.0f;
    d->p[HM_P_EQ_LOW_DB]  = hr_clampf((targets[genre][0] - (low_e  - avg_e) * 0.25f), -4.0f, 4.5f);
    d->p[HM_P_EQ_LMID_DB] = hr_clampf((targets[genre][1] - (lmid_e - avg_e) * 0.25f), -4.0f, 3.0f);
    d->p[HM_P_EQ_MID_DB]  = hr_clampf((targets[genre][2] - (mid_e  - avg_e) * 0.20f), -3.0f, 3.0f);
    d->p[HM_P_EQ_PRES_DB] = hr_clampf((targets[genre][3] - (pres_e - avg_e) * 0.22f), -3.0f, 3.5f);
    d->p[HM_P_EQ_AIR_DB]  = hr_clampf((targets[genre][4] - (air_e  - avg_e) * 0.22f), -2.5f, 4.0f);
    d->p[HM_P_EQ_SIDE_AIR]= (avg_corr > 0.45f) ? 2.0f : 0.5f;

    float lufs_gap = targets[genre][5] - cur_lufs;
    d->p[HM_P_MAX_ON]     = 1.0f;
    d->p[HM_P_MAX_THRESH] = hr_clampf(-lufs_gap * 0.85f, -14.0f, 0.0f);
    d->p[HM_P_OUT_CEIL]   = (genre == 5 || genre == 0) ? -0.5f : -1.0f;
    d->p[HM_P_IMG_LOW_W]  = (avg_corr < 0.6f) ? 45.0f : 75.0f;
    d->p[HM_P_IMG_MID_W]  = (avg_corr > 0.5f) ? 112.0f : 98.0f;
    d->p[HM_P_IMG_HIGH_W] = (avg_corr > 0.4f) ? 128.0f : 105.0f;
  } else {
    /* Instant genre-calibrated master curve when no live audio is flowing */
    d->p[HM_P_EQ_ON]      = 1.0f;
    d->p[HM_P_EQ_LOW_DB]  = targets[genre][0];
    d->p[HM_P_EQ_LMID_DB] = targets[genre][1];
    d->p[HM_P_EQ_MID_DB]  = targets[genre][2];
    d->p[HM_P_EQ_PRES_DB] = targets[genre][3];
    d->p[HM_P_EQ_AIR_DB]  = targets[genre][4];
    d->p[HM_P_EQ_SIDE_AIR]= (genre == 3 || genre == 4) ? 1.0f : 2.2f;
    d->p[HM_P_MAX_ON]     = 1.0f;
    d->p[HM_P_MAX_THRESH] = (genre == 5) ? -9.5f : (genre == 0 ? -7.5f : (genre == 3 ? -3.5f : -6.0f));
    d->p[HM_P_OUT_CEIL]   = (genre == 5 || genre == 0) ? -0.5f : -1.0f;
    d->p[HM_P_IMG_LOW_W]  = 65.0f;
    d->p[HM_P_IMG_MID_W]  = 110.0f;
    d->p[HM_P_IMG_HIGH_W] = 125.0f;
  }

  d->p[HM_P_LOW_FOCUS]  = (genre == 0 || genre == 2 || genre == 5) ? 42.0f : 18.0f;
  d->p[HM_P_STABILIZER] = 35.0f;
  d->p[HM_P_EXC_ON]     = 1.0f;
  d->p[HM_P_EXC_DRIVE]  = (genre == 3) ? 38.0f : (genre == 4 ? 16.0f : 28.0f);
  d->p[HM_P_EXC_MODE]   = (genre == 3) ? 0.0f : (genre == 0 || genre == 5 ? 3.0f : 1.0f);
  d->p[HM_P_EXC_MIX]    = 40.0f;
  d->p[HM_P_DYN_ON]     = 1.0f;
  d->p[HM_P_DYN_THRESH] = -15.0f;
  d->p[HM_P_DYN_RATIO]  = (genre == 4) ? 1.6f : 2.5f;
  d->p[HM_P_DYN_MIX]    = 55.0f;
  d->p[HM_P_IMG_ON]     = 1.0f;
  d->p[HM_P_IMG_MONO_HZ]= (genre == 0 || genre == 2 || genre == 5) ? 110.0f : 80.0f;
  d->p[HM_P_MAX_MODE]   = (genre == 3) ? 0.0f : (genre == 5 ? 3.0f : 1.0f);

  d->an.ai_listening = 0;
  d->ai_dirty = 1;
  d->coeffs_dirty = 1;
}

static inline void hm_drain_gui(hm_dsp *d) {
  hr_gui_msg m;
  while (hr_spsc_pop(&d->gui_q, &m)) {
    if (m.type == HR_MSG_PARAM && m.id >= 0 && m.id < HM_NUM_PARAMS) {
      d->p[m.id] = hr_clampf(m.value, hm_param_table[m.id].min, hm_param_table[m.id].max);
      d->coeffs_dirty = 1;
    } else if (m.type == HR_MSG_AI_START) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 1);
    } else if (m.type == HR_MSG_AI_START_FULL) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 2);
    } else if (m.type == HR_MSG_AI_CANCEL) {
      hr_analyzer_cancel_ai(&d->an);
    } else if (m.type == HR_MSG_AI_APPLY_NOW) {
      hm_ai_apply(d);
    } else if (m.type == HR_MSG_RESET) {
      for (int i = 0; i < HM_NUM_PARAMS; i++) d->p[i] = hm_param_table[i].def;
      d->coeffs_dirty = 1;
      d->ai_dirty = 1;
    }
  }
}

static inline void hm_process(hm_dsp *d, const float *in_l, const float *in_r,
                              float *out_l, float *out_r, uint32_t n) {
  /* GUI queue is drained by the CLAP wrapper (hr_clap_plugin.c) so host gesture/param events are never dropped. */
  if (d->coeffs_dirty) hm_update_coeffs(d);

  float byp_t = d->p[HM_P_BYPASS] > 0.5f ? 1.0f : 0.0f;
  float in_g_t = hr_db2lin(d->p[HM_P_IN_GAIN]);
  int eq_on  = d->p[HM_P_EQ_ON] > 0.5f;
  float lf_amt = d->p[HM_P_LOW_FOCUS] * 0.01f;
  float stab_amt_t = d->p[HM_P_STABILIZER] * 0.01f;
  int exc_on = d->p[HM_P_EXC_ON] > 0.5f;
  float exc_drv = d->p[HM_P_EXC_DRIVE] * 0.01f;
  int exc_mode = (int)d->p[HM_P_EXC_MODE];
  float exc_mix_t = (exc_on ? d->p[HM_P_EXC_MIX] * 0.01f : 0.0f);
  int dyn_on = d->p[HM_P_DYN_ON] > 0.5f;
  float dyn_th = d->p[HM_P_DYN_THRESH];
  float dyn_rat = d->p[HM_P_DYN_RATIO];
  float dyn_atk = d->p[HM_P_DYN_ATK];
  float dyn_rel = d->p[HM_P_DYN_REL];
  float dyn_mix_t = (dyn_on ? d->p[HM_P_DYN_MIX] * 0.01f : 0.0f);
  int img_on = d->p[HM_P_IMG_ON] > 0.5f;
  float w_lo_t = d->p[HM_P_IMG_LOW_W] * 0.01f;
  float w_mi_t = d->p[HM_P_IMG_MID_W] * 0.01f;
  float w_hi_t = d->p[HM_P_IMG_HIGH_W] * 0.01f;
  int max_on = d->p[HM_P_MAX_ON] > 0.5f;
  float max_th = d->p[HM_P_MAX_THRESH];
  float max_ceil = d->p[HM_P_OUT_CEIL];
  float max_rel = d->p[HM_P_MAX_REL];
  int max_mode = (int)d->p[HM_P_MAX_MODE];
  int preclip_mode = (int)hr_clampf(d->p[HM_P_MAX_PRECLIP_MODE], 0.0f, 2.0f);
  float peak_shave = hr_clampf(d->p[HM_P_MAX_PEAK_SHAVE], 0.0f, 100.0f);

  float gr_sum = 0.0f;
  float min_max_gr = 0.0f;
  float min_s1_gr = 0.0f;
  float min_s2_gr = 0.0f;
  float tube_acc = 0.0f;
  float dc_r = 1.0f - (31.4f / d->sr); /* ~5 Hz DC blocker pole */
  float stab_c = hr_onepole_coeff(0.18f, d->sr);
  float sm_c = hr_onepole_coeff(HR_SM_TIME_S, d->sr);
  float sm_cb = hr_onepole_coeff(HR_SM_BYP_TIME_S, d->sr);
  int snap = !d->sm.init;
  d->sm.init = 1;
  int lat = d->max.delay_samps + HR_MAX_OS_LAT; /* = reported latency (HR_LATENCY) */

  for (uint32_t i = 0; i < n; i++) {
    float raw_l = hr_in_safe(in_l[i]);
    float raw_r = hr_in_safe(in_r[i]);
    float l = raw_l;
    float r = raw_r;

    /* Smoothed controls (gain / mix / bypass): no zipper or click on automation */
    /* Leaving bypass: run the chain silently (output still dry) for one lookahead so the limiter's
     * delay line is full before the crossfade starts. */
    if (byp_t > 0.5f) d->warm = 0;
    else if (d->warm < lat + 64) d->warm++;
    float byp_tgt = (byp_t > 0.5f || d->warm < lat + 64) ? 1.0f : 0.0f;
    float byp   = hr_sm_step(&d->sm.v[0], byp_tgt, sm_cb, snap);
    float in_g  = hr_sm_step(&d->sm.v[1], in_g_t, sm_c, snap);
    float exc_mix = hr_sm_step(&d->sm.v[2], exc_mix_t, sm_c, snap);
    float dyn_mix = hr_sm_step(&d->sm.v[3], dyn_mix_t, sm_c, snap);
    float w_lo  = hr_sm_step(&d->sm.v[4], w_lo_t, sm_c, snap);
    float w_mi  = hr_sm_step(&d->sm.v[5], w_mi_t, sm_c, snap);
    float w_hi  = hr_sm_step(&d->sm.v[6], w_hi_t, sm_c, snap);
    float stab_amt = hr_sm_step(&d->sm.v[7], stab_amt_t, sm_c, snap);

    /* Dry path delayed by the maximizer's lookahead: bypass is time-aligned with the wet path, and
     * the reported latency (PDC) is the same whether bypassed, limiter-off or fully active. */
    float dry_l = raw_l, dry_r = raw_r;
    hr_dline_tick(&d->dry_dl, lat, &dry_l, &dry_r);

    if (byp >= 1.0f && byp_t > 0.5f) {
      out_l[i] = dry_l;
      out_r[i] = dry_r;
      hr_analyzer_push(&d->an, dry_l, dry_r, d->sr);
      continue;
    }

    l *= in_g;
    r *= in_g;

    /* 1. 5-Band Mastering EQ (Digital Biquad or Analog Curve via Airwindows BezEQ4, MIT) + Side Air */
    if (eq_on) {
      if (d->p[HM_P_EQ_MODE] > 0.5f) {
        float b_lo   = hr_clampf(0.5f + d->p[HM_P_EQ_LOW_DB] * (0.30f / 8.0f), 0.15f, 0.85f);
        float b_lmid = hr_clampf(0.5f + d->p[HM_P_EQ_LMID_DB] * (0.30f / 8.0f), 0.15f, 0.85f);
        float mid_db = 0.5f * (d->p[HM_P_EQ_MID_DB] + d->p[HM_P_EQ_PRES_DB]);
        float b_hmid = hr_clampf(0.5f + mid_db * (0.30f / 8.0f), 0.15f, 0.85f);
        float b_hi   = hr_clampf(0.5f + d->p[HM_P_EQ_AIR_DB] * (0.30f / 8.0f), 0.15f, 0.85f);
        hr_bezeq4_process(&d->bez_eq, &l, &r, b_hi, b_hmid, b_lmid, b_lo, 0.5f, 0.5f, 0.5f, 0.5f);
      } else {
        for (int b = 0; b < 5; b++) {
          l = hr_bq_proc(&d->eq_l[b], l);
          r = hr_bq_proc(&d->eq_r[b], r);
        }
      }
      if (fabsf(d->p[HM_P_EQ_SIDE_AIR]) > 0.05f) {
        float mid = 0.5f * (l + r);
        float side = hr_bq_proc(&d->side_air, 0.5f * (l - r));
        l = mid + side;
        r = mid - side;
      }
    }

    /* 2. Low-End Focus */
    if (lf_amt > 0.01f) {
      l = hr_bq_proc(&d->low_punch_l, l);
      r = hr_bq_proc(&d->low_punch_r, r);
    }

    /* 3. Phase-Coherent 4-Band Split for Stabilizer, Exciter, Multiband Dynamics & Stereo Imager */
    float b0l, b0r, hi1l, hi1r, b1l, b1r, hi2l, hi2r, b2l, b2r, b3l, b3r;
    hr_lr4_split(&d->x_low,  l,    r,    &b0l, &b0r, &hi1l, &hi1r);
    hr_lr4_split(&d->x_mid,  hi1l, hi1r, &b1l, &b1r, &hi2l, &hi2r);
    hr_lr4_split(&d->x_high, hi2l, hi2r, &b2l, &b2r, &b3l,  &b3r);
    /* Match all-pass phase shifts so b0+b1+b2+b3 sums 0.0 dB flat */
    b0l = hr_bq_proc(&d->ap_b0_hi_l, hr_bq_proc(&d->ap_b0_mid_l, b0l));
    b0r = hr_bq_proc(&d->ap_b0_hi_r, hr_bq_proc(&d->ap_b0_mid_r, b0r));
    b1l = hr_bq_proc(&d->ap_b1_hi_l, b1l);
    b1r = hr_bq_proc(&d->ap_b1_hi_r, b1r);

    float bl[4] = {b0l, b1l, b2l, b3l};
    float br[4] = {b0r, b1r, b2r, b3r};

    /* Tonal Stabilizer: smooth genre-calibrated contour around flat constant-Q pink reference,
     * gated on silence so stab_env returns cleanly to 0 dB instead of drifting. */
    if (stab_amt > 0.01f) {
      int genre = (int)hr_clampf(d->p[HM_P_AI_GENRE], 0.0f, 5.0f);
      static const float genre_ref[6][4] = {
        { 1.6f, -0.4f, -0.6f, -0.6f }, /* EDM/Dubstep */
        { 0.6f, -0.2f,  0.0f, -0.4f }, /* Pop/Radio */
        { 2.2f, -0.6f, -0.8f, -0.8f }, /* Hip-Hop */
        { 1.0f,  0.4f, -0.4f, -1.0f }, /* Warm Analog */
        { 0.0f,  0.2f,  0.0f, -0.2f }, /* Acoustic */
        { 2.0f, -0.6f, -0.6f, -0.8f }, /* Club Loud */
      };
      float max_t = fmaxf(fmaxf(d->an.tonal_4[0], d->an.tonal_4[1]),
                          fmaxf(d->an.tonal_4[2], d->an.tonal_4[3]));
      if (max_t > -55.0f) {
        float adj[4];
        float avg_t = 0.0f;
        for (int b = 0; b < 4; b++) {
          adj[b] = d->an.tonal_4[b] - genre_ref[genre][b];
          avg_t += adj[b] * 0.25f;
        }
        for (int b = 0; b < 4; b++) {
          float target_db = hr_clampf((avg_t - adj[b]) * 0.25f * stab_amt, -3.0f, 3.0f);
          d->stab_env[b] = hr_flush_denorm(d->stab_env[b] + stab_c * (target_db - d->stab_env[b]));
          float sg = hr_db2lin(d->stab_env[b]);
          bl[b] *= sg;
          br[b] *= sg;
        }
      } else {
        for (int b = 0; b < 4; b++) {
          d->stab_env[b] = hr_flush_denorm(d->stab_env[b] + stab_c * (0.0f - d->stab_env[b]));
        }
      }
    }

    /* Vintage Exciter (per-band warmth, stronger on mids/highs) */
    if (exc_drv > 0.005f && exc_mix > 0.005f) {
      static const float band_scale[4] = {0.45f, 0.85f, 1.0f, 0.90f};
      for (int b = 0; b < 4; b++) {
        float drv = exc_drv * band_scale[b];
        float sl = hr_sat_sample(bl[b], drv, exc_mode);
        float sr_s = hr_sat_sample(br[b], drv, exc_mode);
        bl[b] = hr_lerp(bl[b], sl, exc_mix);
        br[b] = hr_lerp(br[b], sr_s, exc_mix);
      }
      tube_acc += (fabsf(l) + fabsf(r)) * exc_drv;
    }

    /* 4-Band Dynamics (calibrated threshold with no hidden -4 dB offset) */
    if (dyn_mix > 0.005f) {
      float band_gr = 0.0f;
      for (int b = 0; b < 4; b++) {
        float g = hr_comp_gain(&d->mb_comp[b], bl[b], br[b], d->sr,
                               dyn_th, dyn_rat, dyn_atk, dyn_rel, 6.0f, 0);
        float mg = hr_lerp(1.0f, g, dyn_mix);
        bl[b] *= mg;
        br[b] *= mg;
        band_gr += d->mb_comp[b].gr_db * dyn_mix * 0.25f;
      }
      gr_sum += band_gr;
    }

    /* 4-Band Stereo Imager */
    if (img_on) {
      float widths[4] = {w_lo, w_mi, w_mi, w_hi};
      for (int b = 0; b < 4; b++) {
        float m = 0.5f * (bl[b] + br[b]);
        float s = 0.5f * (bl[b] - br[b]) * widths[b];
        bl[b] = m + s;
        br[b] = m - s;
      }
    }

    l = bl[0] + bl[1] + bl[2] + bl[3];
    r = br[0] + br[1] + br[2] + br[3];

    /* Remove any residual DC offset from asymmetric Tube / Warm Transformer saturation */
    if (exc_on && exc_drv > 0.005f && (exc_mode == 0 || exc_mode == 2)) {
      l = hr_dc_proc(&d->exc_dc_l, l, dc_r);
      r = hr_dc_proc(&d->exc_dc_r, r, dc_r);
    }

    /* Mono-Maker below crossover */
    if (img_on && d->p[HM_P_IMG_MONO_HZ] > 22.0f) {
      float ml, mr, hl, hr_s;
      hr_lr4_split(&d->mono_x, l, r, &ml, &mr, &hl, &hr_s);
      float mono_low = 0.5f * (ml + mr);
      l = mono_low + hl;
      r = mono_low + hr_s;
    }

    /* 4. Dual-Stage True-Peak Adaptive Maximizer */
    float pre_l = l, pre_r = r;
    hr_dline_tick(&d->pre_dl, lat, &pre_l, &pre_r); /* always fed: Maximizer-off keeps the same latency */
    if (!max_on) { l = pre_l; r = pre_r; }
    if (max_on) {
      hr_max_process_ex(&d->max, &l, &r, d->sr, max_th, max_ceil, max_rel,
                        max_mode, preclip_mode, peak_shave);
      if (d->max.gr_db < min_max_gr) min_max_gr = d->max.gr_db;
      if (d->max.stage1_gr_db < min_s1_gr) min_s1_gr = d->max.stage1_gr_db;
      if (d->max.stage2_gr_db < min_s2_gr) min_s2_gr = d->max.stage2_gr_db;
    }

    if (byp > 0.0f) { /* bypass crossfade (time-aligned dry path) */
      l += (dry_l - l) * byp;
      r += (dry_r - r) * byp;
    }
    out_l[i] = hr_flush_denorm(l);
    out_r[i] = hr_flush_denorm(r);
    /* Tap pre-FX input during Master Listen so AI analysis is idempotent */
    if (d->an.ai_listening) {
      hr_analyzer_push(&d->an, raw_l, raw_r, d->sr);
    } else {
      hr_analyzer_push(&d->an, out_l[i], out_r[i], d->sr);
    }

    if (d->an.ai_listening && d->an.ai_samples >= d->an.ai_target_samples) {
      hm_ai_apply(d);
    }
  }

  d->dyn_gr_db = (n > 0) ? (gr_sum / (float)n) : 0.0f;
  d->max_gr_db = max_on ? min_max_gr : 0.0f;
  d->max_s1_gr_db = max_on ? min_s1_gr : 0.0f;
  d->max_s2_gr_db = max_on ? min_s2_gr : 0.0f;
  d->tube_glow = hr_clampf((n > 0 ? tube_acc / (float)n : 0.0f) * 2.5f + exc_drv * 0.35f, 0.0f, 1.0f);
}

#endif /* HR_MASTER_CORE_H */
