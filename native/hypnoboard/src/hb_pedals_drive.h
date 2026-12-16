/*
 * HypnoBoard — drive pedals: Screamer 808, Centaur Gold, Rodent Pro, Big Woolly Pi.
 * Zero-lookahead circuit-inspired models. Nonlinear stages honor 1x/2x/4x oversampling
 * (minimum-phase IIR halfbands, no reported latency).
 */
#ifndef HB_PEDALS_DRIVE_H
#define HB_PEDALS_DRIVE_H

#include "hb_params.h"

typedef struct { int kind; float h; } hb_shp_arg;
static inline float hb_drive_shaper(float x, const void *arg) {
  const hb_shp_arg *a = (const hb_shp_arg *)arg;
  return a->h * hb_shape(a->kind, x / a->h);
}
/* Voltage: 0 = sagging 7V, 0.5 = 9V, 1 = 18V. Returns headroom; sag amount via *sag_amt. */
static inline float hb_voltage_headroom(float v, float *sag_amt) {
  if (sag_amt) *sag_amt = v < 0.5f ? (0.5f - v) * 2.0f : 0.0f;
  return 0.55f + 0.9f * v;
}
static inline float hb_level_gain(float k) { return hb_db2lin(-24.0f + 30.0f * k); }

/* ============================ Screamer 808 ============================ */
typedef struct {
  hb_op hp[2], oplp[2], tone[2];
  hb_dc dc[2];
  hb_os os[2];
  hb_env sag;
  float G, out, sag_amt, clean_mix;
  hb_shp_arg sh;
  hb_smooth og;
} scr_st;
static inline size_t scr_need(float sr) { (void)sr; return sizeof(scr_st); }
static inline void scr_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(scr_st));
  scr_st *s = (scr_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_env_set(&s->sag, 5.0f, 120.0f, sr);
  hb_smooth_set(&s->og, 5.0f, sr);
}
static inline void scr_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  scr_st *s = (scr_st *)mem;
  if (c->dirty) {
    float drive = c->k[0], tone = c->k[1];
    static const float hpf[4] = {720.0f, 720.0f, 280.0f, 520.0f};
    static const int kinds[4] = {HB_SH_TANH, HB_SH_ASYM, HB_SH_TANH, HB_SH_MOSFET};
    int e = hb_clampi(c->engine, 0, 3);
    float rf = 51e3f + 500e3f * drive;               /* feedback resistance */
    s->G = 1.0f + rf / 4.7e3f;                        /* 12x .. 118x */
    if (e == 1) s->G *= 1.3f;
    if (e == 3) s->G *= 1.6f;
    float oplp = 1.0f / (HB_TWO_PI * rf * 51e-12f);   /* op-amp feedback cap corner */
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->hp[ch], hpf[e], c->sr);
      hb_op_set(&s->oplp[ch], hb_clampf(oplp, 3000.0f, 20000.0f), c->sr);
      hb_op_set(&s->tone[ch], hb_expmap(tone, 650.0f, 7500.0f), c->sr);
    }
    s->sh.kind = kinds[e];
    s->sh.h = hb_voltage_headroom(c->voltage, &s->sag_amt) * 0.6f;
    s->out = hb_level_gain(c->k[2]) * 1.4f;
    s->clean_mix = e == 2 ? 1.0f : 0.85f;
  }
  for (int i = 0; i < n; i++) {
    float env = hb_env_run(&s->sag, 0.5f * (L[i] + R[i]));
    float g = s->G / (1.0f + s->sag_amt * env * 6.0f);
    float og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = *io[ch];
      float d = hb_os_run(&s->os[ch], c->os, g * hb_op_hp(&s->hp[ch], x), hb_drive_shaper, &s->sh);
      float y = s->clean_mix * x + d;
      y = hb_op_lp(&s->oplp[ch], y);
      y = hb_op_lp(&s->tone[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Centaur Gold ============================ */
typedef struct {
  hb_op bhp[2], blp[2], warm[2];
  hb_bq treble[2];
  hb_dc dc[2];
  hb_os os[2];
  float G, clean_amt, dirty_amt, out, clean_h;
  int clean_only;
  hb_shp_arg sh;
  hb_smooth og, gs;
} ctr_st;
static inline size_t ctr_need(float sr) { (void)sr; return sizeof(ctr_st); }
static inline void ctr_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(ctr_st));
  ctr_st *s = (ctr_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->og, 5.0f, sr); hb_smooth_set(&s->gs, 5.0f, sr);
}
static inline void ctr_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ctr_st *s = (ctr_st *)mem;
  if (c->dirty) {
    float g = c->k[0], tr = c->k[1];
    int e = hb_clampi(c->engine, 0, 3);
    float bp_lo = e == 1 ? 650.0f : 420.0f, bp_hi = e == 2 ? 2600.0f : (e == 1 ? 5200.0f : 3800.0f);
    s->G = 1.5f + 70.0f * g * g;
    s->clean_amt = (e == 1) ? 1.0f - 0.85f * g : 1.0f - 0.7f * g;
    s->dirty_amt = 0.12f + 0.9f * g;
    s->clean_only = (e == 3);
    if (s->clean_only) { s->G = 1.0f + 7.0f * g; s->clean_amt = 1.0f; s->dirty_amt = 0.0f; }
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag);
    s->clean_h = (e == 0 || e == 3) ? 2.5f * h : 1.6f * h; /* internal 18V charge pump */
    s->sh.kind = (e == 2) ? HB_SH_GERM : HB_SH_GERM;
    s->sh.h = (e == 2 ? 0.32f : 0.42f) * h;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->bhp[ch], bp_lo, c->sr);
      hb_op_set(&s->blp[ch], bp_hi, c->sr);
      hb_op_set(&s->warm[ch], e == 2 ? 4200.0f : 16000.0f, c->sr);
      hb_bq_set(&s->treble[ch], HB_BQ_HSHELF, 1400.0f, 0.6f, -10.0f + 20.0f * tr, c->sr);
    }
    s->out = hb_db2lin(-18.0f + 34.0f * c->k[2]);
  }
  for (int i = 0; i < n; i++) {
    float og = hb_smooth_run(&s->og, s->out), G = hb_smooth_run(&s->gs, s->G);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = *io[ch];
      float y;
      if (s->clean_only) {
        y = s->clean_h * hb_tanh(G * x / s->clean_h);
      } else {
        float b = hb_op_lp(&s->blp[ch], hb_op_hp(&s->bhp[ch], x));
        float d = hb_os_run(&s->os[ch], c->os, G * b, hb_drive_shaper, &s->sh);
        float cl = s->clean_h * hb_tanh(x / s->clean_h);
        y = s->clean_amt * cl + s->dirty_amt * d * 1.6f;
      }
      y = hb_bq_run(&s->treble[ch], y);
      y = hb_op_lp(&s->warm[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Rodent Pro ============================ */
typedef struct {
  hb_op hp[2], gbw[2], filt[2];
  hb_bq fat[2];
  hb_dc dc[2];
  hb_os os[2];
  hb_env sag;
  float G, out, sag_amt;
  int fat_on;
  hb_shp_arg sh;
  hb_smooth og;
} rat_st;
static inline size_t rat_need(float sr) { (void)sr; return sizeof(rat_st); }
static inline void rat_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(rat_st));
  rat_st *s = (rat_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_env_set(&s->sag, 4.0f, 150.0f, sr);
  hb_smooth_set(&s->og, 5.0f, sr);
}
static inline void rat_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  rat_st *s = (rat_st *)mem;
  if (c->dirty) {
    float d = c->k[0], f = c->k[1];
    int e = hb_clampi(c->engine, 0, 3);
    static const int kinds[4] = {HB_SH_HARD, HB_SH_LED, HB_SH_GERM, HB_SH_HARD};
    s->G = 1.0f + 1500.0f * d * d * d;
    float gbw = (e == 1 ? 450e3f : 300e3f) / s->G; /* LM308 gain-bandwidth limit */
    s->fat_on = (e == 3);
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->hp[ch], e == 3 ? 35.0f : 70.0f, c->sr);
      hb_op_set(&s->gbw[ch], hb_clampf(gbw, 1800.0f, 20000.0f), c->sr);
      hb_op_set(&s->filt[ch], hb_expmap(1.0f - f, 1100.0f, 18000.0f), c->sr);
      hb_bq_set(&s->fat[ch], HB_BQ_LSHELF, 130.0f, 0.7f, 6.0f, c->sr);
    }
    s->sh.kind = kinds[e];
    s->sh.h = hb_voltage_headroom(c->voltage, &s->sag_amt) * (e == 1 ? 0.8f : 0.5f);
    s->out = hb_level_gain(c->k[2]) * (e == 1 ? 1.1f : 1.6f);
  }
  for (int i = 0; i < n; i++) {
    float env = hb_env_run(&s->sag, 0.5f * (L[i] + R[i]));
    float g = s->G / (1.0f + s->sag_amt * env * 10.0f);
    float og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->hp[ch], *io[ch]);
      if (s->fat_on) x = hb_bq_run(&s->fat[ch], x);
      x = hb_op_lp(&s->gbw[ch], g * x);
      float y = hb_os_run(&s->os[ch], c->os, x, hb_drive_shaper, &s->sh);
      y = hb_op_lp(&s->filt[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Big Woolly Pi ============================ */
typedef struct {
  hb_op hp1[2], hp2[2], lpre[2], tlp[2], thp[2];
  hb_dc dc[2];
  hb_os os1[2], os2[2];
  float G1, G2, out, mid_boost;
  hb_shp_arg sh;
  hb_smooth og, tn;
} muff_st;
static inline size_t muff_need(float sr) { (void)sr; return sizeof(muff_st); }
static inline void muff_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(muff_st));
  muff_st *s = (muff_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->og, 5.0f, sr); hb_smooth_set(&s->tn, 5.0f, sr);
}
static inline void muff_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  muff_st *s = (muff_st *)mem;
  if (c->dirty) {
    float sus = c->k[1];
    int e = hb_clampi(c->engine, 0, 3);
    static const float flp[4] = {720.0f, 1000.0f, 480.0f, 900.0f};
    static const float fhp[4] = {1600.0f, 1150.0f, 2100.0f, 1300.0f};
    static const float gmul[4] = {1.0f, 1.4f, 0.8f, 1.8f};
    s->G1 = (2.0f + 45.0f * sus) * gmul[e];
    s->G2 = (3.0f + 25.0f * sus) * gmul[e];
    s->mid_boost = e == 1 ? 0.25f : (e == 3 ? 0.15f : 0.0f);
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->hp1[ch], e == 2 ? 60.0f : 110.0f, c->sr);
      hb_op_set(&s->hp2[ch], 80.0f, c->sr);
      hb_op_set(&s->lpre[ch], e == 2 ? 5500.0f : 8000.0f, c->sr);
      hb_op_set(&s->tlp[ch], flp[e], c->sr);
      hb_op_set(&s->thp[ch], fhp[e], c->sr);
    }
    s->sh.kind = e == 3 ? HB_SH_HARD : HB_SH_SOFT;
    s->sh.h = hb_voltage_headroom(c->voltage, NULL) * 0.7f;
    s->out = hb_level_gain(c->k[0]) * 1.8f;
  }
  for (int i = 0; i < n; i++) {
    float og = hb_smooth_run(&s->og, s->out), tone = hb_smooth_run(&s->tn, c->k[2]);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->hp1[ch], *io[ch]);
      x = hb_os_run(&s->os1[ch], c->os, s->G1 * x, hb_drive_shaper, &s->sh);
      x = hb_op_hp(&s->hp2[ch], x);
      x = hb_os_run(&s->os2[ch], c->os, s->G2 * x, hb_drive_shaper, &s->sh);
      x = hb_op_lp(&s->lpre[ch], x);
      float lo = hb_op_lp(&s->tlp[ch], x);
      float hi = hb_op_hp(&s->thp[ch], x);
      float y = lo * (1.0f - tone) + hi * tone + s->mid_boost * (x - lo - hi);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

#endif /* HB_PEDALS_DRIVE_H */
