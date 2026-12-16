/*
 * HypnoBalance — Tonal Balance & Reference Analyzer DSP Core (C99)
 * Transparent zero-coloration monitoring with Mono Check, Dim (-20dB),
 * 32-band spectrum, 4-band Tonal Balance Target Corridors, Crest, LUFS, True-Peak & Phase Correlation + Tonal Listen DSP.
 */
#ifndef HR_BALANCE_CORE_H
#define HR_BALANCE_CORE_H

#include "hr_dsp_common.h"

enum {
  HB_P_BYPASS = 0,
  HB_P_TARGET_CURVE,
  HB_P_TARGET_LUFS,
  HB_P_MONO_CHECK,
  HB_P_DIM_20DB,
  HB_P_SOLO_BAND,
  HB_NUM_PARAMS
};

static const hr_param_desc hb_param_table[HB_NUM_PARAMS] = {
  {HB_P_BYPASS,       "Bypass",         "",    0.0f,  1.0f,  0.0f, 1},
  {HB_P_TARGET_CURVE, "Target Curve",   "",    0.0f,  5.0f,  0.0f, 1},
  {HB_P_TARGET_LUFS,  "Target LUFS",    "LUFS",-16.0f,-5.0f,-9.0f, 0},
  {HB_P_MONO_CHECK,   "Mono Check",     "",    0.0f,  1.0f,  0.0f, 1},
  {HB_P_DIM_20DB,     "Dim -20dB",      "",    0.0f,  1.0f,  0.0f, 1},
  {HB_P_SOLO_BAND,    "Band Solo",      "",    0.0f,  4.0f,  0.0f, 1}
};

typedef struct {
  float sr;
  float p[HR_MAX_PARAMS];
  int num_params;
  hr_spsc_q gui_q;

  hr_lr4_stereo x_lo, x_mid, x_hi;
  hr_analyzer an;

  float comp_gr_db;
  float max_gr_db;
  float tube_glow;
  int ai_dirty;
  int coeffs_dirty;
  hr_smooth sm; /* gain / mix / bypass smoothing */
} hb_dsp;

static inline void hb_reset_state(hb_dsp *d) {
  d->sm.init = 0;
  hr_lr4_reset(&d->x_lo);
  hr_lr4_reset(&d->x_mid);
  hr_lr4_reset(&d->x_hi);
  hr_lr4_set(&d->x_lo,  d->sr, 250.0f);
  hr_lr4_set(&d->x_mid, d->sr, 2000.0f);
  hr_lr4_set(&d->x_hi,  d->sr, 6000.0f);
}

static inline void hb_init(hb_dsp *d, float sr) {
  memset(d, 0, sizeof(*d));
  d->sr = (sr > 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  d->num_params = HB_NUM_PARAMS;
  for (int i = 0; i < HB_NUM_PARAMS; i++) d->p[i] = hb_param_table[i].def;
  hr_lr4_set(&d->x_lo,  d->sr, 250.0f);
  hr_lr4_set(&d->x_mid, d->sr, 2000.0f);
  hr_lr4_set(&d->x_hi,  d->sr, 6000.0f);
  hr_analyzer_init(&d->an, d->sr);
}

static inline void hb_ai_apply(hb_dsp *d) {
  int has_audio = (d->an.ai_samples > 256 && d->an.ai_peak_max > 0.002);
  if (has_audio) {
    double inv = 1.0 / (double)d->an.ai_samples;
    float cur_lufs = (float)(-0.691 + 10.0 * log10(d->an.ai_lufs_acc * inv + 1e-10));
    /* Classify closest genre corridor across all 6 curves using constant-Q low vs high tilt + loudness */
    float low_e = 0, hi_e = 0;
    for (int i = 0; i < 8; i++) low_e += (float)(10.0 * log10(d->an.ai_band_acc[i] * inv + 1e-10)) / 8.0f;
    for (int i = 19; i < 28; i++) hi_e += (float)(10.0 * log10(d->an.ai_band_acc[i] * inv + 1e-10)) / 9.0f;
    float tilt = low_e - hi_e;
    if (tilt > 6.0f && cur_lufs > -8.5f) {
      d->p[HB_P_TARGET_CURVE] = 4.0f; /* Bass Heavy Club */
      d->p[HB_P_TARGET_LUFS]  = -6.5f;
    } else if (tilt > 4.5f) {
      d->p[HB_P_TARGET_CURVE] = 2.0f; /* Hip-Hop / Trap */
      d->p[HB_P_TARGET_LUFS]  = -8.5f;
    } else if (tilt > 2.5f && cur_lufs > -9.5f) {
      d->p[HB_P_TARGET_CURVE] = 0.0f; /* Modern EDM / Dubstep */
      d->p[HB_P_TARGET_LUFS]  = -7.5f;
    } else if (cur_lufs < -13.0f) {
      d->p[HB_P_TARGET_CURVE] = 5.0f; /* Acoustic / Master */
      d->p[HB_P_TARGET_LUFS]  = -14.0f;
    } else if (tilt < 0.0f) {
      d->p[HB_P_TARGET_CURVE] = 3.0f; /* Rock / Metal */
      d->p[HB_P_TARGET_LUFS]  = -10.0f;
    } else {
      d->p[HB_P_TARGET_CURVE] = 1.0f; /* Modern Pop */
      d->p[HB_P_TARGET_LUFS]  = -9.0f;
    }
  }
  d->an.ai_listening = 0;
  d->ai_dirty = 1;
}

static inline void hb_drain_gui(hb_dsp *d) {
  hr_gui_msg m;
  while (hr_spsc_pop(&d->gui_q, &m)) {
    if (m.type == HR_MSG_PARAM && m.id >= 0 && m.id < HB_NUM_PARAMS) {
      d->p[m.id] = hr_clampf(m.value, hb_param_table[m.id].min, hb_param_table[m.id].max);
    } else if (m.type == HR_MSG_AI_START) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 1);
    } else if (m.type == HR_MSG_AI_START_FULL) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 2);
    } else if (m.type == HR_MSG_AI_CANCEL) {
      hr_analyzer_cancel_ai(&d->an);
    } else if (m.type == HR_MSG_AI_APPLY_NOW) {
      hb_ai_apply(d);
    } else if (m.type == HR_MSG_RESET) {
      for (int i = 0; i < HB_NUM_PARAMS; i++) d->p[i] = hb_param_table[i].def;
      d->ai_dirty = 1;
    }
  }
}

static inline void hb_process(hb_dsp *d, const float *in_l, const float *in_r,
                              float *out_l, float *out_r, uint32_t n) {
  /* GUI queue is drained by the CLAP wrapper (hr_clap_plugin.c) so host gesture/param events are never dropped. */
  float byp_t = d->p[HB_P_BYPASS] > 0.5f ? 1.0f : 0.0f;
  float mono_t = d->p[HB_P_MONO_CHECK] > 0.5f ? 1.0f : 0.0f;
  int dim  = d->p[HB_P_DIM_20DB] > 0.5f;
  int solo = (int)d->p[HB_P_SOLO_BAND];
  float dim_g_t = dim ? 0.1f : 1.0f;
  float sm_c = hr_onepole_coeff(HR_SM_TIME_S, d->sr);
  float sm_cb = hr_onepole_coeff(HR_SM_BYP_TIME_S, d->sr);
  int snap = !d->sm.init;
  d->sm.init = 1;

  for (uint32_t i = 0; i < n; i++) {
    /* NaN / Inf / absurd levels from an upstream plug-in must not reach the meters, the crossover state
     * or the output (hr_in_safe: non-finite -> 0, held at +/-64) */
    float l = hr_in_safe(in_l[i]);
    float r = hr_in_safe(in_r[i]);
    /* Always measure the true pre-monitor signal */
    hr_analyzer_push(&d->an, l, r, d->sr);

    /* Smoothed controls (bypass / mono check / dim): no click when toggled */
    float byp   = hr_sm_step(&d->sm.v[0], byp_t, sm_cb, snap);
    float mono  = hr_sm_step(&d->sm.v[1], mono_t, sm_c, snap);
    float dim_g = hr_sm_step(&d->sm.v[2], dim_g_t, sm_c, snap);
    float dry_l = l, dry_r = r;

    if (byp >= 1.0f) {
      out_l[i] = l;
      out_r[i] = r;
      continue;
    }

    /* Always clock crossover filters so toggling Band Solo never cold-start pops */
    float b0l, b0r, h1l, h1r, b1l, b1r, h2l, h2r, b2l, b2r, b3l, b3r;
    hr_lr4_split(&d->x_lo,  l,   r,   &b0l, &b0r, &h1l, &h1r);
    hr_lr4_split(&d->x_mid, h1l, h1r, &b1l, &b1r, &h2l, &h2r);
    hr_lr4_split(&d->x_hi,  h2l, h2r, &b2l, &b2r, &b3l, &b3r);
    if (solo == 1) { l = b0l; r = b0r; }
    else if (solo == 2) { l = b1l; r = b1r; }
    else if (solo == 3) { l = b2l; r = b2r; }
    else if (solo == 4) { l = b3l; r = b3r; }
    if (mono > 0.0f) {
      float m = 0.5f * (l + r);
      l += (m - l) * mono;
      r += (m - r) * mono;
    }
    l *= dim_g;
    r *= dim_g;
    if (byp > 0.0f) { /* bypass crossfade */
      l += (dry_l - l) * byp;
      r += (dry_r - r) * byp;
    }
    out_l[i] = l;
    out_r[i] = r;
    if (d->an.ai_listening && d->an.ai_samples >= d->an.ai_target_samples) {
      hb_ai_apply(d);
    }
  }
  d->tube_glow = hr_clampf((d->an.peak_l + d->an.peak_r) * 0.6f, 0.0f, 1.0f);
}

#endif /* HR_BALANCE_CORE_H */
