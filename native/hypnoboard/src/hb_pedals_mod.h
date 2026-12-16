/*
 * HypnoBoard — modulation & filter pedals: CE-200 Blue Chorus, Phase 900 Orange, Flange Mistress,
 * Tremolo Twin, Cry Envelope Wah. All zero-latency (the dry path is never delayed).
 */
#ifndef HB_PEDALS_MOD_H
#define HB_PEDALS_MOD_H

#include "hb_params.h"

/* ============================ CE-200 Blue Chorus ============================ */
typedef struct {
  hb_dly d[2];
  hb_op bbd[2];
  float ph;
  float base, depth, rate, mix;
  hb_smooth mx, dp;
} cho_st;
static inline void cho_layout(hb_arena *a, float sr, cho_st **out) {
  int len = hb_secs(sr, 0.045f);
  cho_st *s = (cho_st *)hb_arena_take(a, sizeof(cho_st));
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t cho_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; cho_st *s; cho_layout(&a, sr, &s); return a.used; }
static inline void cho_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, cho_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; cho_st *s; cho_layout(&a, sr, &s);
  hb_smooth_set(&s->mx, 5.0f, sr); hb_smooth_set(&s->dp, 20.0f, sr);
}
static inline void cho_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  cho_st *s = (cho_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty) {
    float tone = c->k[3];
    for (int ch = 0; ch < 2; ch++) hb_op_set(&s->bbd[ch], hb_expmap(tone, 2200.0f, 14000.0f), sr);
  }
  float rate = hb_expmap(c->k[0], 0.08f, 9.0f);
  if (e == 1) rate *= 0.25f;
  float base = (e == 3 ? 0.003f : (e == 1 ? 0.010f : 0.0075f)) * sr;
  float dep0 = (e == 1 ? 0.0018f : (e == 3 ? 0.004f : 0.0055f)) * sr;
  float ph_off = 0.25f + 0.25f * c->spread;
  for (int i = 0; i < n; i++) {
    float mix = hb_smooth_run(&s->mx, c->k[2]), dep = dep0 * hb_smooth_run(&s->dp, c->k[1]);
    s->ph = hb_phase_adv(s->ph, rate, c->isr);
    float xl = L[i], xr = R[i];
    hb_dly_write(&s->d[0], xl);
    hb_dly_write(&s->d[1], xr);
    float wl, wr;
    if (e == 0) {        /* Classic BBD: one voice, triangle LFO, spread offsets the right side */
      wl = hb_dly_read(&s->d[0], base + dep * (0.5f + 0.5f * hb_tri01(s->ph)));
      wr = hb_dly_read(&s->d[1], base + dep * (0.5f + 0.5f * hb_tri01(s->ph + ph_off)));
    } else if (e == 1) { /* Dimension: two inverse voices, cross-mixed */
      float a = hb_dly_read(&s->d[0], base + dep * (0.5f + 0.5f * hb_tri01(s->ph)));
      float b = hb_dly_read(&s->d[1], base + dep * (0.5f - 0.5f * hb_tri01(s->ph)));
      wl = a - 0.35f * b; wr = b - 0.35f * a;
    } else if (e == 2) { /* Tri-Chorus: 3 voices 120 deg apart, panned L/C/R */
      float v0 = hb_dly_read(&s->d[0], base + dep * (0.5f + 0.5f * hb_fsin01(s->ph)));
      float v1 = 0.5f * (hb_dly_read(&s->d[0], base + dep * (0.5f + 0.5f * hb_fsin01(s->ph + 0.3333f))) +
                         hb_dly_read(&s->d[1], base + dep * (0.5f + 0.5f * hb_fsin01(s->ph + 0.3333f))));
      float v2 = hb_dly_read(&s->d[1], base + dep * (0.5f + 0.5f * hb_fsin01(s->ph + 0.6667f)));
      wl = 0.8f * v0 + 0.5f * v1; wr = 0.8f * v2 + 0.5f * v1;
    } else {             /* Pitch Vibrato: wet only */
      wl = hb_dly_read(&s->d[0], base + dep * (0.5f + 0.5f * hb_fsin01(s->ph)));
      wr = hb_dly_read(&s->d[1], base + dep * (0.5f + 0.5f * hb_fsin01(s->ph + ph_off - 0.25f)));
    }
    wl = hb_op_lp(&s->bbd[0], wl);
    wr = hb_op_lp(&s->bbd[1], wr);
    if (e == 3) {
      L[i] = xl + (wl - xl) * mix;
      R[i] = xr + (wr - xr) * mix;
    } else {
      L[i] = xl * (1.0f - 0.35f * mix) + wl * 0.75f * mix;
      R[i] = xr * (1.0f - 0.35f * mix) + wr * 0.75f * mix;
    }
  }
}

/* ============================ Phase 900 Orange ============================ */
typedef struct {
  hb_ap1 ap[2][8];
  float fb[2], ph, lamp;
  hb_smooth mx, dp;
} pha_st;
static inline size_t pha_need(float sr) { (void)sr; return sizeof(pha_st); }
static inline void pha_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(pha_st));
  pha_st *s = (pha_st *)mem;
  hb_smooth_set(&s->mx, 5.0f, sr); hb_smooth_set(&s->dp, 20.0f, sr);
}
static inline void pha_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  pha_st *s = (pha_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float rate = hb_expmap(c->k[0], 0.05f, 9.0f);
  float res = c->k[2] * (e == 0 ? 0.25f : (e == 2 ? 0.6f : 0.72f));
  int stages = (e == 2) ? 8 : 4;
  static const float vibe_mul[4] = {1.0f, 1.65f, 3.1f, 6.4f};
  float lo = e == 3 ? 120.0f : 260.0f, hi = e == 3 ? 1600.0f : 2600.0f;
  float off = 0.5f * c->spread;
  for (int i = 0; i < n; i++) {
    float mix = hb_smooth_run(&s->mx, c->k[3]), depth = hb_smooth_run(&s->dp, c->k[1]);
    s->ph = hb_phase_adv(s->ph, rate, c->isr);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float lfo;
      float p = s->ph + (ch ? off : 0.0f);
      if (e == 3) { float t = 0.5f + 0.5f * hb_fsin01(p); lfo = t * t * (3.0f - 2.0f * t); lfo *= lfo; } /* lamp-like */
      else { float t = 0.5f + 0.5f * hb_tri01(p); lfo = t * t; }                                     /* JFET exp-ish */
      float fc = lo * powf(hi / lo, 0.5f * (1.0f - depth) + depth * lfo);
      float x = *io[ch];
      float y = x + s->fb[ch] * res;
      for (int k = 0; k < stages; k++) {
        float f = (e == 3) ? fc * vibe_mul[k] : fc;
        y = hb_ap1_run(&s->ap[ch][k], hb_ap1_coef(f, c->sr), y);
      }
      s->fb[ch] = hb_undenorm(hb_tanh(y));
      float wet = (x + y) * 0.5f;
      if (e == 3) wet *= 1.0f - 0.15f * depth * lfo; /* slight lamp throb */
      *io[ch] = x + (wet - x) * mix;
    }
  }
}

/* ============================ Flange Mistress ============================ */
typedef struct {
  hb_dly d[2];
  float fb[2], ph;
  hb_smooth mx, md;
} fla_st;
static inline void fla_layout(hb_arena *a, float sr, fla_st **out) {
  int len = hb_secs(sr, 0.025f);
  fla_st *s = (fla_st *)hb_arena_take(a, sizeof(fla_st));
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t fla_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; fla_st *s; fla_layout(&a, sr, &s); return a.used; }
static inline void fla_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, fla_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; fla_st *s; fla_layout(&a, sr, &s);
  hb_smooth_set(&s->mx, 5.0f, sr); hb_smooth_set(&s->md, 30.0f, sr);
}
static inline void fla_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  fla_st *s = (fla_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float rate = hb_expmap(c->k[0], 0.02f, 6.0f);
  float range = c->k[1];
  float color = c->k[2] * (e == 2 ? 0.95f : 0.85f);
  float manual = c->k[3];
  float sr = c->sr;
  float min_d = (e == 1) ? 1.2f : 0.0003f * sr;          /* through-zero emulation sweeps to ~0 */
  float max_t = 0.0003f * sr + manual * 0.0045f * sr + range * 0.006f * sr;
  float off = (e == 3) ? 0.5f : 0.25f * c->spread;
  for (int i = 0; i < n; i++) {
    float mix = hb_smooth_run(&s->mx, c->k[4]), max_d = hb_smooth_run(&s->md, max_t);
    if (e != 2) s->ph = hb_phase_adv(s->ph, rate, c->isr);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float t;
      if (e == 2) t = manual;                              /* Filter Matrix: frozen sweep */
      else { float v = 0.5f + 0.5f * hb_tri01(s->ph + (ch ? off : 0.0f)); t = v * v; }
      float del = hb_lerpf(min_d, max_d, t);
      float x = *io[ch];
      hb_dly_write(&s->d[ch], hb_undenorm(x + color * s->fb[ch]));
      float w = hb_dly_read(&s->d[ch], del < 1.0f ? 1.0f : del);
      s->fb[ch] = hb_tanh(w);
      float y = (e == 1) ? x - w * mix : x + w * mix;      /* TZ: inverted sum nulls at zero */
      *io[ch] = y * (1.0f / (1.0f + 0.5f * mix));
    }
  }
}

/* ============================ Tremolo Twin ============================ */
typedef struct {
  hb_op split[2];
  float ph, lamp, sq;
  hb_smooth dp, lv;
} trm_st;
static inline size_t trm_need(float sr) { (void)sr; return sizeof(trm_st); }
static inline void trm_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(trm_st));
  trm_st *s = (trm_st *)mem;
  hb_op_set(&s->split[0], 650.0f, sr); hb_op_set(&s->split[1], 650.0f, sr);
  hb_smooth_set(&s->dp, 5.0f, sr); hb_smooth_set(&s->lv, 5.0f, sr);
}
static inline void trm_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  trm_st *s = (trm_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float speed = hb_expmap(c->k[0], 0.5f, 14.0f);
  float shape = c->k[2];
  float lvl_t = hb_db2lin(-12.0f + 18.0f * c->k[3]);
  float a_up = 1.0f - expf(-1.0f / (0.0015f * c->sr)), a_dn = 1.0f - expf(-1.0f / ((0.004f + 0.03f * shape) * c->sr));
  float edge = 1.0f - expf(-1.0f / ((0.0004f + 0.006f * shape) * c->sr));
  for (int i = 0; i < n; i++) {
    float depth = hb_smooth_run(&s->dp, c->k[1]), lvl = hb_smooth_run(&s->lv, lvl_t);
    s->ph = hb_phase_adv(s->ph, speed, c->isr);
    float u;                                       /* 0..1 modulator */
    if (e == 2) {                                   /* Chopper Square: shape = edge softness */
      float tgt = (s->ph < 0.5f) ? 1.0f : 0.0f;
      s->sq += edge * (tgt - s->sq);
      u = s->sq;
    } else {
      float sn = 0.5f + 0.5f * hb_fsin01(s->ph);
      float tr = 0.5f + 0.5f * hb_tri01(s->ph);
      u = (e == 0) ? sn : hb_lerpf(sn, tr, shape);
      if (e == 0) { s->lamp += (u > s->lamp ? a_up : a_dn) * (u - s->lamp); u = s->lamp; } /* optical lag */
    }
    float xl = L[i], xr = R[i];
    if (e == 1) {                                   /* Harmonic: lows and highs in opposite phase */
      float ll = hb_op_lp(&s->split[0], xl), lr = hb_op_lp(&s->split[1], xr);
      float gl = 1.0f - depth * u, gh = 1.0f - depth * (1.0f - u);
      L[i] = (ll * gl + (xl - ll) * gh) * lvl;
      R[i] = (lr * gl + (xr - lr) * gh) * lvl;
    } else if (e == 3) {                            /* Stereo Pan */
      float w = 0.5f + 0.5f * c->spread;
      float gl = 1.0f - depth * w * u, gr = 1.0f - depth * w * (1.0f - u);
      L[i] = xl * gl * lvl; R[i] = xr * gr * lvl;
    } else {
      float g = 1.0f - depth * u;
      L[i] = xl * g * lvl; R[i] = xr * g * lvl;
    }
  }
}

/* ============================ Cry Envelope Wah ============================ */
typedef struct {
  hb_svf f[2];
  hb_env env;
  float pos;
  hb_smooth mx;
} wah_st;
static inline size_t wah_need(float sr) { (void)sr; return sizeof(wah_st); }
static inline void wah_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(wah_st));
  wah_st *s = (wah_st *)mem;
  hb_env_set(&s->env, 2.0f, 140.0f, sr);
  hb_smooth_set(&s->mx, 5.0f, sr);
}
static inline void wah_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  wah_st *s = (wah_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sens = c->k[0], peak = c->k[1], range = c->k[2], treadle = c->k[3];
  static const float lo_t[4] = {250.0f, 350.0f, 110.0f, 180.0f};
  static const float hi_t[4] = {2600.0f, 2200.0f, 1100.0f, 4200.0f};
  float lo = lo_t[e] * (0.7f + 0.6f * range), hi = hi_t[e] * (0.6f + 0.8f * range);
  float Q = 1.5f + peak * (e == 3 ? 9.0f : 7.0f);
  float smooth = 1.0f - expf(-1.0f / (0.002f * c->sr));
  for (int i = 0; i < n; i++) {
    float mix = hb_smooth_run(&s->mx, c->k[4]);
    float xl = L[i], xr = R[i];
    float ev = hb_env_run(&s->env, 0.5f * (xl + xr));
    float tgt;
    if (e == 1) tgt = treadle + ev * sens * 2.0f;               /* manual treadle + a touch of auto */
    else tgt = treadle * 0.35f + ev * sens * 9.0f;              /* auto-envelope */
    tgt = hb_clampf(tgt, 0.0f, 1.0f);
    s->pos += smooth * (tgt - s->pos);
    float fc = lo * powf(hi / lo, s->pos);
    hb_svf_set(&s->f[0], fc, Q, c->sr);
    hb_svf_copy_coefs(&s->f[1], &s->f[0]);
    float lp, bp, hp, w[2];
    float x[2] = {xl, xr};
    for (int ch = 0; ch < 2; ch++) {
      hb_svf_tick(&s->f[ch], x[ch], &lp, &bp, &hp);
      bp *= s->f[ch].k; /* unity-peak bandpass */
      if (e == 0) w[ch] = bp * 2.2f + lp * 0.25f;
      else if (e == 1) w[ch] = bp * 2.6f + lp * 0.35f;
      else if (e == 2) w[ch] = bp * 1.8f + lp * 0.8f;
      else w[ch] = lp * 1.1f + bp * 0.6f;                       /* Funk Filter: resonant low-pass */
      (void)hp;
    }
    L[i] = xl + (w[0] - xl) * mix;
    R[i] = xr + (w[1] - xr) * mix;
  }
}

#endif /* HB_PEDALS_MOD_H */
