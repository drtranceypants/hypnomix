/*
 * HypnoBoard — Iteration 2 pedals: Clamp Gate, Sculpt 10-EQ, Cloud Nine Ambient, Reel Warmth.
 * Zero-lookahead: the gate opens on the very sample that crosses the threshold (no lookahead buffer),
 * the EQ is minimum-phase IIR, the reverb is additive (dry path untouched) and the tape doubletracker
 * adds its lagging "second deck" on top of the undelayed main deck.
 */
#ifndef HB_PEDALS_STUDIO_H
#define HB_PEDALS_STUDIO_H

#include "hb_params.h"
#include "hb_pedals_drive.h"

/* ============================ Clamp Gate ============================ */
typedef struct {
  hb_op sc_hp;            /* sidechain high-pass (High-Gain Tight) */
  hb_bq hum[3][2];        /* 60/120/180 Hz hum notches (Acoustic Hum) */
  float env;              /* peak detector */
  float g;                /* applied gain */
  int open, hold;
  float att_c, det_rel, rel_c, thr, thr_close, floor_g, ratio;
  int hold_n, soft, hum_on, sc_on;
} gate_st;
static inline size_t gate_need(float sr) { (void)sr; return sizeof(gate_st); }
static inline void gate_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(gate_st));
  gate_st *s = (gate_st *)mem;
  s->g = 1.0f; s->open = 1;
  hb_op_set(&s->sc_hp, 250.0f, sr);
  for (int h = 0; h < 3; h++) for (int ch = 0; ch < 2; ch++) hb_bq_set(&s->hum[h][ch], HB_BQ_PEAK, 60.0f * (float)(h + 1), 6.0f, -18.0f, sr);
}
static inline void gate_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  gate_st *s = (gate_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    float sr = c->sr;
    float thr_db = -80.0f + 80.0f * c->k[0];
    if (e == 2) thr_db += 3.0f;
    float rel_ms = hb_expmap(c->k[1], 5.0f, 1500.0f) * (e == 2 ? 0.5f : 1.0f);
    s->thr = hb_db2lin(thr_db);
    s->thr_close = hb_db2lin(thr_db - (e == 0 ? 4.0f : 6.0f));
    s->floor_g = hb_db2lin(-6.0f - 94.0f * c->k[2]);     /* Damp: how far the gate clamps down */
    s->att_c = 1.0f - expf(-1.0f / (0.0003f * sr));       /* 0.3 ms open */
    s->rel_c = 1.0f - expf(-1.0f / (0.001f * rel_ms * sr));
    s->det_rel = 1.0f - expf(-1.0f / (0.012f * sr));      /* detector decay 12 ms */
    s->hold_n = (int)((e == 2 ? 0.005f : 0.012f) * sr);
    s->soft = (e == 1 || e == 3);
    s->ratio = e == 3 ? 2.0f : 3.0f;
    s->sc_on = (e == 2);
    s->hum_on = (e == 3);
  }
  for (int i = 0; i < n; i++) {
    if (s->hum_on) for (int h = 0; h < 3; h++) { L[i] = hb_bq_run(&s->hum[h][0], L[i]); R[i] = hb_bq_run(&s->hum[h][1], R[i]); }
    float d = 0.5f * (L[i] + R[i]);
    if (s->sc_on) d = hb_op_hp(&s->sc_hp, d);
    float a = fabsf(d);
    s->env = a > s->env ? a : s->env + s->det_rel * (a - s->env);
    s->env = hb_undenorm(s->env);
    float tgt;
    if (s->soft) { /* downward expander, ratio 1:2 / 1:3 below the threshold, floor = Damp */
      if (s->env >= s->thr) tgt = 1.0f;
      else {
        float under = s->env > 1e-9f ? s->thr / s->env : 1e9f; /* > 1 */
        tgt = powf(under, -(s->ratio - 1.0f));
        if (tgt < s->floor_g) tgt = s->floor_g;
      }
    } else { /* hard clamp with hysteresis + hold */
      if (s->env >= s->thr) { s->open = 1; s->hold = s->hold_n; }
      else if (s->env < s->thr_close) { if (s->hold > 0) s->hold--; else s->open = 0; }
      tgt = s->open ? 1.0f : s->floor_g;
    }
    s->g += (tgt > s->g ? s->att_c : s->rel_c) * (tgt - s->g);
    s->g = hb_undenorm(s->g);
    L[i] *= s->g; R[i] *= s->g;
  }
}

/* ============================ Sculpt 10-EQ ============================ */
static const float geq_fc[10] = {31.25f, 62.5f, 125.0f, 250.0f, 500.0f, 1000.0f, 2000.0f, 4000.0f, 8000.0f, 16000.0f};
static const float geq_curve[4][10] = {
  {0, 0, 0, 0, 0, 0, 0, 0, 0, 0},                                   /* Studio Graphic */
  {2.0f, 3.0f, 2.0f, 0.0f, -4.0f, -6.0f, -3.0f, 1.0f, 3.0f, 2.0f},  /* Classic Mid-Scoop */
  {-4.0f, -2.0f, 0.0f, 2.0f, 4.0f, 5.0f, 3.0f, 0.0f, -2.0f, -4.0f}, /* Lead Mid-Hump */
  {2.0f, 4.0f, 3.0f, -2.0f, -3.0f, 0.0f, 3.0f, 2.0f, 0.0f, -3.0f},  /* Bass Sculpt */
};
typedef struct { hb_bq bq[10][2]; float out; } geq_st;
static inline size_t geq_need(float sr) { (void)sr; return sizeof(geq_st); }
static inline void geq_init(void *mem, size_t bytes, float sr) { (void)bytes; (void)sr; memset(mem, 0, sizeof(geq_st)); }
static inline void geq_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  geq_st *s = (geq_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    float gsum = 0.0f;
    for (int b = 0; b < 10; b++) {
      /* knob k covers bands 2k and 2k+1; neighbours bleed 25% for a smooth graphic curve */
      int k = b / 2;
      float kd = (c->k[k] - 0.5f) * 24.0f;
      int nb = (b & 1) ? (k < 4 ? k + 1 : k) : (k > 0 ? k - 1 : k);
      float nd = (c->k[nb] - 0.5f) * 24.0f;
      float db = 0.8f * kd + 0.2f * nd + geq_curve[e][b];
      db = hb_clampf(db, -15.0f, 15.0f);
      gsum += db;
      for (int ch = 0; ch < 2; ch++) hb_bq_set(&s->bq[b][ch], HB_BQ_PEAK, geq_fc[b], 1.4f, db, c->sr);
    }
    s->out = hb_db2lin(hb_clampf(-gsum * 0.06f, -6.0f, 6.0f)); /* gentle loudness compensation */
  }
  for (int i = 0; i < n; i++) {
    float l = L[i], r = R[i];
    for (int b = 0; b < 10; b++) { l = hb_bq_run(&s->bq[b][0], l); r = hb_bq_run(&s->bq[b][1], r); }
    L[i] = l * s->out; R[i] = r * s->out;
  }
}

/* ============================ Cloud Nine Ambient (FDN shimmer reverb) ============================ */
#define CN_LINES 8
static const float cn_line_ms[CN_LINES] = {43.1f, 52.9f, 61.3f, 70.7f, 79.1f, 89.3f, 97.9f, 107.3f};
static const float cn_diff_ms[4] = {5.3f, 7.9f, 11.3f, 16.7f};
static const float cn_size[4] = {1.0f, 1.25f, 0.8f, 2.2f};   /* Cloud, Bloom, Magneto, Blackhole Gravity */
static const float cn_shift[4] = {2.0f, 1.4983f, 0.5f, 2.0f}; /* +12, +7 (fifth), -12, +12 */
typedef struct {
  float sr;
  hb_dly line[CN_LINES], diff[4], bloom[2], shim;
  hb_op damp[CN_LINES], lo[CN_LINES];
  hb_grain gr;
  float len[CN_LINES], g[CN_LINES], ph[2];
  int dlen[4], blen[2];
  float fbs;                 /* shimmer feedback state */
  int engine_cfg;
  hb_smooth wet, shm, dif;
} cn_st;
static inline void cn_layout(hb_arena *a, float sr, cn_st **out) {
  cn_st *s = (cn_st *)hb_arena_take(a, sizeof(cn_st));
  float *lb[CN_LINES], *db[4], *bb[2];
  int ll[CN_LINES], dl[4], bl[2];
  for (int i = 0; i < CN_LINES; i++) { ll[i] = (int)((cn_line_ms[i] * 2.2f + 6.0f) * 0.001f * sr) + 8; lb[i] = hb_arena_floats(a, ll[i]); }
  for (int i = 0; i < 4; i++) { dl[i] = (int)(cn_diff_ms[i] * 1.5f * 0.001f * sr) + 8; db[i] = hb_arena_floats(a, dl[i]); }
  for (int i = 0; i < 2; i++) { bl[i] = hb_secs(sr, i ? 0.115f : 0.083f); bb[i] = hb_arena_floats(a, bl[i]); }
  int sl = hb_secs(sr, 0.12f);
  float *sb = hb_arena_floats(a, sl);
  if (s) {
    for (int i = 0; i < CN_LINES; i++) hb_dly_attach(&s->line[i], lb[i], ll[i]);
    for (int i = 0; i < 4; i++) hb_dly_attach(&s->diff[i], db[i], dl[i]);
    for (int i = 0; i < 2; i++) hb_dly_attach(&s->bloom[i], bb[i], bl[i]);
    hb_dly_attach(&s->shim, sb, sl);
  }
  *out = s;
}
static inline size_t cn_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; cn_st *s; cn_layout(&a, sr, &s); return a.used; }
static inline void cn_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, cn_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; cn_st *s; cn_layout(&a, sr, &s);
  s->sr = sr; s->engine_cfg = -1;
  hb_grain_set(&s->gr, 0.08f * sr);
  s->ph[1] = 0.37f;
  hb_smooth_set(&s->wet, 5.0f, sr); hb_smooth_set(&s->shm, 30.0f, sr); hb_smooth_set(&s->dif, 30.0f, sr);
  s->blen[0] = hb_clampi((int)(0.081f * sr), 1, s->bloom[0].len - 2);
  s->blen[1] = hb_clampi((int)(0.112f * sr), 1, s->bloom[1].len - 2);
}
static inline void cn_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  cn_st *s = (cn_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty || s->engine_cfg != e) {
    s->engine_cfg = e;
    float rt = 0.8f * powf(40.0f, c->k[0]);        /* 0.8 .. 32 s */
    if (e == 3) rt *= 2.0f;
    if (e == 2) rt *= 0.7f;
    for (int i = 0; i < CN_LINES; i++) {
      s->len[i] = cn_line_ms[i] * cn_size[e] * 0.001f * sr;
      s->g[i] = c->hold ? 0.9998f : powf(10.0f, -3.0f * s->len[i] / (rt * sr));
      float dmp = e == 2 ? 3200.0f : (e == 3 ? 7000.0f : 9000.0f);
      hb_op_set(&s->damp[i], c->hold ? 18000.0f : dmp, sr);
      hb_op_set(&s->lo[i], 60.0f, sr);
    }
    float ds = e == 3 ? 1.5f : 1.0f;
    for (int i = 0; i < 4; i++) s->dlen[i] = hb_clampi((int)(cn_diff_ms[i] * ds * 0.001f * sr), 1, s->diff[i].len - 2);
  }
  float mod = c->k[3];
  float mdepth = (e == 3 ? 0.006f : (e == 2 ? 0.004f : 0.0018f)) * sr * mod;
  float mrate = e == 2 ? 0.9f : 0.35f;
  float ratio = cn_shift[e];
  float width = 0.3f + 0.7f * hb_clampf(c->spread, 0.0f, 1.0f) * 1.4f;
  for (int i = 0; i < n; i++) {
    float wet = hb_smooth_run(&s->wet, c->k[4]);
    float shm = hb_smooth_run(&s->shm, c->k[1]);
    float dif = hb_smooth_run(&s->dif, 0.35f + 0.4f * c->k[2]);
    float x = c->hold ? 0.0f : 0.5f * (L[i] + R[i]);
    if (e == 1) { /* Bloom: two long allpasses swell the attack in slowly */
      x = hb_ap_run(&s->bloom[0], s->blen[0], 0.65f, x);
      x = hb_ap_run(&s->bloom[1], s->blen[1], 0.6f, x);
    }
    for (int k = 0; k < 4; k++) x = hb_ap_run(&s->diff[k], s->dlen[k], dif, x);
    /* read the 8 lines, modulated by two slow quadrature LFO pairs (decorrelated sign/phase per line) */
    s->ph[0] = hb_phase_adv(s->ph[0], mrate, c->isr);
    s->ph[1] = hb_phase_adv(s->ph[1], mrate * 1.37f, c->isr);
    float m0 = hb_fsin01(s->ph[0]), m1 = hb_fsin01(s->ph[0] + 0.25f), m2 = hb_fsin01(s->ph[1]), m3 = hb_fsin01(s->ph[1] + 0.25f);
    const float lfo[CN_LINES] = {m0, m2, -m1, -m3, m1, -m0, m3, -m2};
    float o[CN_LINES];
    for (int k = 0; k < CN_LINES; k++) o[k] = hb_dly_read_lin(&s->line[k], s->len[k] + mdepth * lfo[k] + 2.0f);
    /* Hadamard 8 (normalized) */
    float a0 = o[0] + o[1], a1 = o[0] - o[1], a2 = o[2] + o[3], a3 = o[2] - o[3];
    float a4 = o[4] + o[5], a5 = o[4] - o[5], a6 = o[6] + o[7], a7 = o[6] - o[7];
    float b0 = a0 + a2, b1 = a1 + a3, b2 = a0 - a2, b3 = a1 - a3;
    float b4 = a4 + a6, b5 = a5 + a7, b6 = a4 - a6, b7 = a5 - a7;
    float m[CN_LINES] = {b0 + b4, b1 + b5, b2 + b6, b3 + b7, b0 - b4, b1 - b5, b2 - b6, b3 - b7};
    /* shimmer: pitch-shift the tank output and feed it back in */
    float tank = 0.25f * (o[0] + o[2] + o[5] + o[7]);
    hb_dly_write(&s->shim, tank);
    float sh = hb_grain_run(&s->gr, &s->shim, ratio);
    s->fbs = hb_undenorm(sh);
    float inj = shm * 0.5f * s->fbs;
    for (int k = 0; k < CN_LINES; k++) {
      float y = m[k] * 0.35355339f;                 /* 1/sqrt(8): energy preserving */
      y = hb_op_lp(&s->damp[k], y);
      y -= hb_op_lp(&s->lo[k], y) * 0.5f;           /* keep the low end from booming */
      y = y * s->g[k] * (1.0f - 0.4f * shm) + (x + inj) * 0.5f;
      if (e == 2) y = hb_tanh(y * 1.2f) * 0.8333f;  /* Magneto: tape-saturated loop */
      else y = 2.0f * hb_tanh(0.5f * y);            /* loop safety */
      hb_dly_write(&s->line[k], hb_undenorm(y));
    }
    float wl = 0.5f * (o[0] - o[2] + o[4] - o[6]) + 0.2f * (o[1] + o[3]);
    float wr = 0.5f * (o[1] - o[3] + o[5] - o[7]) + 0.2f * (o[0] + o[2]);
    float mid = 0.5f * (wl + wr), side = 0.5f * (wl - wr) * width;
    float gwet = 1.4f * wet;
    L[i] = (mid + side) * gwet;
    R[i] = (mid - side) * gwet;
  }
}

/* ============================ Reel Warmth (tape saturation + doubletracker) ============================ */
typedef struct {
  float sr;
  hb_dly lag[2];
  hb_bq pre[2], de[2], bump[2], hiss_lp;
  hb_op hf[2], lofi_hp[2], lag_lp[2];
  hb_os os[2];
  hb_dc dc[2];
  hb_shp_arg sh;
  hb_smooth drv, mix, lagt, wob, out;
  float wow_ph, flut_ph, rnd, rnd_t;
  int rnd_n;
  hb_rng rng;
  float drive_t, out_t, lag_t, wob_t, blend_t, hiss;
  int pol;           /* -1 inverted second deck (through-zero) */
  int wide;
} tape_st;
static inline void tape_layout(hb_arena *a, float sr, tape_st **out) {
  tape_st *s = (tape_st *)hb_arena_take(a, sizeof(tape_st));
  int len = hb_secs(sr, 0.075f);
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->lag[0], b0, len); hb_dly_attach(&s->lag[1], b1, len); }
  *out = s;
}
static inline size_t tape_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; tape_st *s; tape_layout(&a, sr, &s); return a.used; }
static inline void tape_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, tape_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; tape_st *s; tape_layout(&a, sr, &s);
  s->sr = sr; s->rng.s = 0x7A9E5EEDu;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->drv, 5.0f, sr); hb_smooth_set(&s->mix, 5.0f, sr); hb_smooth_set(&s->lagt, 80.0f, sr);
  hb_smooth_set(&s->wob, 20.0f, sr); hb_smooth_set(&s->out, 5.0f, sr);
  hb_bq_set(&s->hiss_lp, HB_BQ_LP, 6000.0f, 0.7f, 0.0f, sr);
}
static inline void tape_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  tape_st *s = (tape_st *)mem;
  float sr = c->sr;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    float sat = c->k[0], tone = c->k[3];
    s->drive_t = hb_expmap(sat, 0.5f, e == 3 ? 12.0f : 6.0f);
    s->out_t = 1.0f / (0.6f + 0.4f * s->drive_t) * (e == 3 ? 1.6f : 1.25f);
    float lmin = e == 2 ? 0.0002f : 0.0015f, lmax = e == 2 ? 0.006f : 0.05f;
    s->lag_t = hb_expmap(c->k[1], lmin, lmax) * sr;
    s->wob_t = c->k[2];
    s->blend_t = c->k[4];
    s->pol = e == 2 ? -1 : 1;
    s->wide = e == 1;
    s->hiss = e == 3 ? 0.0004f : 0.0f;
    s->sh.kind = HB_SH_TANH; s->sh.h = hb_voltage_headroom(c->voltage, NULL) * 1.2f;
    float hf = hb_expmap(tone, e == 3 ? 2500.0f : 4000.0f, e == 3 ? 7000.0f : 18000.0f);
    for (int ch = 0; ch < 2; ch++) {
      hb_bq_set(&s->pre[ch], HB_BQ_HSHELF, 2500.0f, 0.6f, 6.0f, sr);   /* record pre-emphasis */
      hb_bq_set(&s->de[ch], HB_BQ_HSHELF, 2500.0f, 0.6f, -6.0f, sr);   /* playback de-emphasis */
      hb_bq_set(&s->bump[ch], HB_BQ_PEAK, e == 3 ? 120.0f : 85.0f, 1.0f, e == 3 ? 3.5f : 2.5f, sr); /* head bump */
      hb_op_set(&s->hf[ch], hf, sr);
      hb_op_set(&s->lofi_hp[ch], e == 3 ? 140.0f : 25.0f, sr);
      hb_op_set(&s->lag_lp[ch], e == 3 ? 3500.0f : 9000.0f, sr);
    }
  }
  float wow_hz = e == 3 ? 0.55f : 0.8f, flut_hz = e == 3 ? 7.5f : 5.5f;
  for (int i = 0; i < n; i++) {
    float drv = hb_smooth_run(&s->drv, s->drive_t), og = hb_smooth_run(&s->out, s->out_t);
    float bl = hb_smooth_run(&s->mix, s->blend_t), lag = hb_smooth_run(&s->lagt, s->lag_t), wob = hb_smooth_run(&s->wob, s->wob_t);
    s->wow_ph = hb_phase_adv(s->wow_ph, wow_hz, c->isr);
    s->flut_ph = hb_phase_adv(s->flut_ph, flut_hz, c->isr);
    if (--s->rnd_n <= 0) { s->rnd_t = hb_rng_f(&s->rng); s->rnd_n = (int)(0.05f * sr); }
    s->rnd += 0.0005f * (s->rnd_t - s->rnd);
    float wdepth = wob * wob * (e == 3 ? 0.004f : 0.0025f) * sr;
    float mod = wdepth * (0.7f * hb_fsin01(s->wow_ph) + 0.15f * hb_fsin01(s->flut_ph) + 0.25f * s->rnd);
    float hiss = s->hiss > 0.0f ? s->hiss * hb_bq_run(&s->hiss_lp, hb_rng_f(&s->rng)) : 0.0f;
    float *io[2] = {&L[i], &R[i]};
    float mainv[2];
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->lofi_hp[ch], *io[ch]);
      x = hb_bq_run(&s->pre[ch], x);
      x = hb_os_run(&s->os[ch], c->os, drv * x, hb_drive_shaper, &s->sh);
      x = hb_bq_run(&s->de[ch], x);
      x = hb_bq_run(&s->bump[ch], x);
      x = hb_op_lp(&s->hf[ch], x);
      mainv[ch] = hb_dc_run(&s->dc[ch], x) + hiss;
      hb_dly_write(&s->lag[ch], mainv[ch]);
    }
    for (int ch = 0; ch < 2; ch++) {
      float d;
      if (s->wide) d = (ch ? 1.6f * lag : 0.6f * lag) + (ch ? -mod : mod);
      else d = lag + mod;
      if (s->pol < 0) d = lag * (0.5f + 0.5f * hb_fsin01(s->wow_ph * 0.5f + (ch ? 0.25f : 0.0f))) + 0.3f * mod;
      d = hb_clampf(d, 1.0f, (float)(s->lag[ch].len - 4));
      float sec = hb_op_lp(&s->lag_lp[ch], hb_dly_read(&s->lag[ch], d));
      float y = mainv[ch] + (float)s->pol * bl * sec;
      *io[ch] = y * og / (1.0f + 0.5f * bl);
    }
  }
}

#endif /* HB_PEDALS_STUDIO_H */
