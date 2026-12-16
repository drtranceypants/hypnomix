/*
 * HypnoBoard — Dyna Squeeze (compressor), Octa-POG (octaves), Warped Vinyl Lo-Fi, HypnoPortal.
 * Zero lookahead everywhere; the untouched dry path is never delayed.
 */
#ifndef HB_PEDALS_SPECIAL_H
#define HB_PEDALS_SPECIAL_H

#include "hb_params.h"

/* ============================ Dyna Squeeze ============================ */
typedef struct {
  float env_db, slow;
  hb_op ota[2];
  float sr;
  int primed;
  hb_smooth sg, bl;
} cmp_st;
static inline size_t cmp_need(float sr) { (void)sr; return sizeof(cmp_st); }
static inline void cmp_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(cmp_st));
  cmp_st *s = (cmp_st *)mem;
  s->env_db = -120.0f; s->sr = sr;
  hb_op_set(&s->ota[0], 9000.0f, sr); hb_op_set(&s->ota[1], 9000.0f, sr);
  hb_smooth_set(&s->sg, 5.0f, sr); hb_smooth_set(&s->bl, 5.0f, sr);
}
static inline void cmp_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  cmp_st *s = (cmp_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sus = c->k[0], atk = c->k[1];
  float thr, ratio, knee, att_ms, rel_ms;
  switch (e) {
    case 1:  thr = -6.0f - 30.0f * sus;  ratio = 4.0f + 16.0f * sus; knee = 3.0f;  att_ms = 0.05f + 0.75f * atk; rel_ms = 120.0f; break;
    case 2:  thr = -6.0f - 30.0f * sus;  ratio = 3.0f;               knee = 12.0f; att_ms = 10.0f;               rel_ms = 60.0f;  break;
    case 3:  thr = -20.0f - 25.0f * sus; ratio = 20.0f;              knee = 2.0f;  att_ms = 0.3f + 2.0f * atk;   rel_ms = 150.0f; break;
    default: thr = -10.0f - 30.0f * sus; ratio = 4.0f + 12.0f * sus; knee = 6.0f;  att_ms = 0.5f + 25.0f * atk; rel_ms = 250.0f; break;
  }
  float a_att = 1.0f - expf(-1.0f / (0.001f * att_ms * c->sr));
  float a_rel = 1.0f - expf(-1.0f / (0.001f * rel_ms * c->sr));
  float a_slow = 1.0f - expf(-1.0f / (1.5f * c->sr));
  float slope = 1.0f / ratio - 1.0f;
  float static_g = hb_db2lin(-slope * (-thr) * 0.5f + (-12.0f + 24.0f * c->k[2])); /* makeup + level */
  for (int i = 0; i < n; i++) {
    float xl = L[i], xr = R[i];
    float pk = fabsf(xl) > fabsf(xr) ? fabsf(xl) : fabsf(xr);
    float ldb = 20.0f * log10f(pk + 1e-9f);
    if (!s->primed) { s->env_db = ldb; s->primed = 1; } /* no full-makeup burst after (re)init */
    float rel = a_rel;
    if (e == 2) rel = 1.0f - expf(-1.0f / (0.001f * (60.0f + 1500.0f * s->slow) * c->sr)); /* opto memory */
    s->env_db += (ldb > s->env_db ? a_att : rel) * (ldb - s->env_db);
    float over = s->env_db - thr, gr;
    if (2.0f * over < -knee) gr = 0.0f;
    else if (2.0f * fabsf(over) <= knee) { float t = over + 0.5f * knee; gr = slope * t * t / (2.0f * knee); }
    else gr = slope * over;
    s->slow += a_slow * ((gr < -3.0f ? 1.0f : 0.0f) - s->slow);
    float blend = hb_smooth_run(&s->bl, c->k[3]);
    float g = hb_db2lin(gr) * hb_smooth_run(&s->sg, static_g);
    float yl = xl * g, yr = xr * g;
    if (e == 0) { yl = hb_op_lp(&s->ota[0], yl); yr = hb_op_lp(&s->ota[1], yr); }
    else if (e == 1 || e == 3) { yl = hb_tanh(yl * 1.15f) * 0.87f; yr = hb_tanh(yr * 1.15f) * 0.87f; }
    L[i] = xl + (yl - xl) * blend;
    R[i] = xr + (yr - xr) * blend;
  }
}

/* ============================ Octa-POG ============================ */
typedef struct {
  hb_dly d;
  hb_grain g_sub, g_up, g_v;
  hb_svf track, wlp;
  hb_env ev;
  int ff1, ff2, hi;
  float sq1, sq2;
  float sr;
  hb_smooth sdry, ssub, sup, svo;
} pog_st;
static inline void pog_layout(hb_arena *a, float sr, pog_st **out) {
  int len = hb_secs(sr, 0.15f);
  pog_st *s = (pog_st *)hb_arena_take(a, sizeof(pog_st));
  float *b = hb_arena_floats(a, len);
  if (s) hb_dly_attach(&s->d, b, len);
  *out = s;
}
static inline size_t pog_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; pog_st *s; pog_layout(&a, sr, &s); return a.used; }
static inline void pog_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, pog_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; pog_st *s; pog_layout(&a, sr, &s);
  s->sr = sr;
  hb_grain_set(&s->g_sub, 0.05f * sr);
  hb_grain_set(&s->g_up, 0.035f * sr);
  hb_grain_set(&s->g_v, 0.03f * sr);
  s->g_v.ph = 0.25f;
  hb_svf_set(&s->track, 520.0f, 0.7f, sr);
  hb_env_set(&s->ev, 4.0f, 60.0f, sr);
  hb_smooth_set(&s->sdry, 5.0f, sr); hb_smooth_set(&s->ssub, 5.0f, sr); hb_smooth_set(&s->sup, 5.0f, sr); hb_smooth_set(&s->svo, 5.0f, sr);
}
static inline void pog_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  pog_st *s = (pog_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float voice_k = c->k[3];
  if (c->dirty) hb_svf_set(&s->wlp, hb_expmap(c->k[4], 300.0f, 18000.0f), e == 3 ? 3.0f : 0.7f, c->sr);
  float r_v = e == 1 ? 4.0f : (e == 2 ? hb_semis(19.0f) : 1.0f);
  float det = hb_semis((0.05f + 0.25f * voice_k));
  float spread = 0.5f * c->spread;
  for (int i = 0; i < n; i++) {
    float dry = hb_smooth_run(&s->sdry, c->k[0]), sub = hb_smooth_run(&s->ssub, c->k[1]);
    float up = hb_smooth_run(&s->sup, c->k[2]), voice = hb_smooth_run(&s->svo, voice_k);
    float xl = L[i], xr = R[i], m = 0.5f * (xl + xr);
    hb_dly_write(&s->d, m);
    float env = hb_env_run(&s->ev, m);
    /* analog flip-flop octave divider on the tracked fundamental */
    float lpo;
    hb_svf_tick(&s->track, m, &lpo, NULL, NULL);
    float th = 0.08f * env + 1e-5f;
    if (!s->hi && lpo > th) { s->hi = 1; s->ff1 ^= 1; if (s->ff1) s->ff2 ^= 1; }
    else if (s->hi && lpo < -th) s->hi = 0;
    float a_sq = 0.25f;
    s->sq1 += a_sq * ((s->ff1 ? 1.0f : -1.0f) - s->sq1);
    s->sq2 += a_sq * ((s->ff2 ? 1.0f : -1.0f) - s->sq2);
    float wet = 0.0f;
    if (e == 0) {
      wet = sub * s->sq1 * env * 1.4f + voice * s->sq2 * env * 1.2f + up * hb_grain_run(&s->g_up, &s->d, 2.0f);
    } else if (e == 1) {
      wet = sub * hb_grain_run(&s->g_sub, &s->d, 0.5f) + up * hb_grain_run(&s->g_up, &s->d, 2.0f) + voice * hb_grain_run(&s->g_v, &s->d, r_v);
    } else if (e == 2) {
      wet = sub * hb_grain_run(&s->g_sub, &s->d, 0.5f) + up * hb_grain_run(&s->g_up, &s->d, 2.0f) + voice * 0.8f * hb_grain_run(&s->g_v, &s->d, r_v);
    } else {
      float a = hb_grain_run(&s->g_up, &s->d, det), b = hb_grain_run(&s->g_v, &s->d, 1.0f / det);
      wet = sub * s->sq1 * env * 1.4f + up * 0.7f * (a + b);
    }
    float wl;
    hb_svf_tick(&s->wlp, wet, &wl, NULL, NULL);
    L[i] = dry * xl + wl * (1.0f - spread * 0.5f);
    R[i] = dry * xr + wl * (1.0f + spread * 0.5f) * (1.0f - spread * 0.3f);
  }
}

/* ============================ Warped Vinyl Lo-Fi ============================ */
typedef struct {
  hb_dly d[2];
  hb_op lp[2], hp[2], rumble, crk, flt;
  hb_rng rng;
  float ph1, ph2, hold[2], drop, droptgt, crackle;
  int cnt, dropcnt;
  hb_smooth mx;
} lofi_st;
static inline void lofi_layout(hb_arena *a, float sr, lofi_st **out) {
  int len = hb_secs(sr, 0.03f);
  lofi_st *s = (lofi_st *)hb_arena_take(a, sizeof(lofi_st));
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t lofi_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; lofi_st *s; lofi_layout(&a, sr, &s); return a.used; }
static inline void lofi_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, lofi_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; lofi_st *s; lofi_layout(&a, sr, &s);
  s->rng.s = 0xC0FFEEu;
  s->drop = 1.0f; s->droptgt = 1.0f;
  hb_op_set(&s->rumble, 18.0f, sr);
  hb_op_set(&s->crk, 2500.0f, sr);
  hb_op_set(&s->flt, 8.0f, sr);
  hb_smooth_set(&s->mx, 5.0f, sr);
}
static inline void lofi_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  lofi_st *s = (lofi_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float age = c->k[0], wow = c->k[1], noise = c->k[2];
  float sr = c->sr;
  if (c->dirty) {
    float lpf = e == 1 ? hb_expmap(1.0f - age, 2800.0f, 9000.0f) : hb_expmap(1.0f - age, 3500.0f, 16000.0f);
    lpf *= hb_expmap(c->k[3], 0.35f, 1.0f);
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->lp[ch], lpf, sr);
      hb_op_set(&s->hp[ch], e == 0 ? 30.0f + 220.0f * age : 40.0f + 80.0f * age, sr);
    }
  }
  float bits = 16.0f - 12.0f * age;
  float q = powf(2.0f, bits - 1.0f);
  int dec = 1 + (int)(wow * 40.0f);
  float wdep = 0.0f, fdep = 0.0f, wr = 0.55f, fr = 6.0f;
  if (e == 0) { wdep = wow * 0.0012f * sr; fdep = wow * 0.00008f * sr; }
  else if (e == 1) { wdep = wow * 0.0035f * sr; fdep = wow * 0.0006f * sr; wr = 0.3f; }
  else if (e == 3) { wdep = wow * 0.0016f * sr; fdep = wow * 0.0003f * sr; wr = 0.9f; fr = 9.0f; }
  float mono = (e == 0) ? 0.6f * age : 0.0f;
  float sat = 1.0f + 2.5f * age;
  for (int i = 0; i < n; i++) {
    float mix = hb_smooth_run(&s->mx, c->k[4]);
    s->ph1 = hb_phase_adv(s->ph1, wr, c->isr);
    s->ph2 = hb_phase_adv(s->ph2, fr, c->isr);
    float rnd = hb_rng_f(&s->rng);
    float fl = hb_op_lp(&s->flt, rnd) * 8.0f;
    float del = 1.0f + wdep * (1.0f + hb_fsin01(s->ph1)) + fdep * (1.0f + (e == 1 ? hb_clampf(fl, -1.0f, 1.0f) : hb_fsin01(s->ph2)));
    float x[2] = {L[i], R[i]}, w[2];
    float m = 0.5f * (x[0] + x[1]);
    /* noise sources */
    float nz = 0.0f;
    if (e == 0) {
      if (fabsf(rnd) > 1.0f - 0.0009f * noise) s->crackle = rnd * (0.3f + 0.7f * noise);
      s->crackle *= 0.82f;
      nz = hb_op_lp(&s->crk, s->crackle) + hb_op_lp(&s->rumble, rnd) * 0.6f * noise;
    } else if (e == 2) {
      nz = rnd * noise * 0.004f;
    } else {
      nz = (rnd - hb_op_lp(&s->crk, rnd)) * noise * (e == 1 ? 0.03f : 0.02f);
    }
    if (e == 3 && age > 0.3f) {
      if (--s->dropcnt <= 0) { s->dropcnt = (int)(sr * 0.05f); s->droptgt = (hb_rng_f(&s->rng) > 0.96f - 0.1f * age) ? 0.35f : 1.0f; }
      s->drop += 0.002f * (s->droptgt - s->drop);
    } else s->drop = 1.0f;
    int take = 0;
    if (e == 2) { if (++s->cnt >= dec) { s->cnt = 0; take = 1; } }
    for (int ch = 0; ch < 2; ch++) {
      float v = x[ch] + (m - x[ch]) * mono;
      hb_dly_write(&s->d[ch], v);
      float y = hb_dly_read(&s->d[ch], del);
      if (e == 2) {
        if (take) s->hold[ch] = floorf((y + nz) * q + 0.5f) / q;
        y = s->hold[ch];
      } else {
        if (e != 0) y = hb_tanh(y * sat) / sat * (1.0f + 0.3f * age);
        y += nz;
      }
      y = hb_op_lp(&s->lp[ch], hb_op_hp(&s->hp[ch], y)) * s->drop;
      w[ch] = y;
    }
    L[i] = x[0] + (w[0] - x[0]) * mix;
    R[i] = x[1] + (w[1] - x[1]) * mix;
  }
}

/* ============================ HypnoPortal ============================ */
typedef struct {
  hb_dly echo[2], cap[2];
  hb_svf f[2], ef[2];
  float ph, wob, sf;
  int st_on, st_len, st_start, st_pos;
  float sr;
  hb_smooth el;
} portal_st;
static inline void portal_layout(hb_arena *a, float sr, portal_st **out) {
  int el = hb_secs(sr, 2.0f), cl = hb_secs(sr, 1.0f);
  portal_st *s = (portal_st *)hb_arena_take(a, sizeof(portal_st));
  float *e0 = hb_arena_floats(a, el), *e1 = hb_arena_floats(a, el);
  float *c0 = hb_arena_floats(a, cl), *c1 = hb_arena_floats(a, cl);
  if (s) {
    hb_dly_attach(&s->echo[0], e0, el); hb_dly_attach(&s->echo[1], e1, el);
    hb_dly_attach(&s->cap[0], c0, cl); hb_dly_attach(&s->cap[1], c1, cl);
  }
  *out = s;
}
static inline size_t portal_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; portal_st *s; portal_layout(&a, sr, &s); return a.used; }
static inline void portal_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, portal_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; portal_st *s; portal_layout(&a, sr, &s);
  s->sr = sr;
  hb_smooth_set(&s->el, 5.0f, sr);
}
static inline void portal_filter_set(hb_svf *f, float k, float depth_u, float res, float sr) {
  /* DJ filter: k < 0.5 low-pass, k > 0.5 high-pass, centre = open. depth_u scales the sweep (1 = static). */
  float amt = hb_clampf((fabsf(k - 0.5f) - 0.02f) / 0.48f, 0.0f, 1.0f) * depth_u;
  float q = 0.707f + res * 6.0f;
  if (k < 0.5f) hb_svf_set(f, hb_expmap(1.0f - amt, 120.0f, 20000.0f), q, sr);
  else hb_svf_set(f, hb_expmap(amt, 20.0f, 7000.0f), q, sr);
}
static inline void portal_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  portal_st *s = (portal_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  float kf = c->k[0], res = c->k[1], stut = c->k[2], efb = c->hold ? 1.0f : c->k[4] * 0.95f;
  float bpm = c->bpm > 20.0f ? c->bpm : 120.0f;
  float beat = 60.0f / bpm;
  float et = hb_sync_seconds(c, beat * 0.75f);
  float T = hb_clampf(et, 0.01f, 1.9f) * sr;
  int hp_mode = kf > 0.5f;
  if (e != 3) { portal_filter_set(&s->f[0], kf, 1.0f, res, sr); hb_svf_copy_coefs(&s->f[1], &s->f[0]); }
  if (e == 2) { hb_svf_set(&s->ef[0], hp_mode ? 500.0f : 2500.0f, 0.707f + res * 3.0f, sr); hb_svf_copy_coefs(&s->ef[1], &s->ef[0]); }
  /* stutter grid */
  int want = (e != 3) && stut >= 0.1f;
  static const float st_beats[4] = {1.0f, 0.5f, 0.25f, 0.125f};
  int zi = hb_clampi((int)((stut - 0.1f) / 0.9f * 4.0f), 0, 3);
  int len = hb_clampi((int)(st_beats[zi] * beat * sr), 64, s->cap[0].len - 16);
  if (want && (!s->st_on || len != s->st_len)) {
    s->st_on = 1; s->st_len = len; s->st_pos = 0;
    s->st_start = s->cap[0].w - len; while (s->st_start < 0) s->st_start += s->cap[0].len;
  } else if (!want) s->st_on = 0;
  float fstep = 1.0f / (HB_FADE_MS * 0.001f * sr);
  float edge = 0.002f * sr;
  float sweep_rate = (e == 3) ? (1.0f / (beat * 4.0f)) * powf(2.0f, (float)hb_clampi((int)(stut * 4.0f), 0, 3)) : 0.0f;
  for (int i = 0; i < n; i++) {
    float elev = hb_smooth_run(&s->el, c->k[3]);
    float x[2] = {L[i], R[i]};
    /* stutter */
    s->sf = s->st_on ? hb_clampf(s->sf + fstep, 0.0f, 1.0f) : hb_clampf(s->sf - fstep, 0.0f, 1.0f);
    if (s->sf <= 0.0f) { hb_dly_write(&s->cap[0], x[0]); hb_dly_write(&s->cap[1], x[1]); }
    if (s->sf > 0.0f && s->st_len > 0) {
      int idx = s->st_start + s->st_pos; if (idx >= s->cap[0].len) idx -= s->cap[0].len;
      float pos = (float)s->st_pos, g = hb_clampf(pos / edge, 0.0f, 1.0f) * hb_clampf(((float)s->st_len - pos) / edge, 0.0f, 1.0f);
      for (int ch = 0; ch < 2; ch++) x[ch] = x[ch] * (1.0f - s->sf) + s->cap[ch].buf[idx] * g * s->sf;
      if (++s->st_pos >= s->st_len) s->st_pos = 0;
    }
    /* filter */
    if (e == 3) {
      s->ph = hb_phase_adv(s->ph, sweep_rate, c->isr);
      portal_filter_set(&s->f[0], kf, 0.5f + 0.5f * hb_fsin01(s->ph), res, sr);
      hb_svf_copy_coefs(&s->f[1], &s->f[0]);
    }
    float y[2];
    for (int ch = 0; ch < 2; ch++) {
      float lp, bp, hp;
      hb_svf_tick(&s->f[ch], x[ch], &lp, &bp, &hp);
      (void)bp;
      y[ch] = hp_mode ? hp : lp;
    }
    /* ping-pong echo */
    float Te = T;
    if (e == 2) { s->wob = hb_phase_adv(s->wob, 0.4f, c->isr); Te += 0.003f * sr * (1.0f + hb_fsin01(s->wob)); }
    float el = hb_dly_read(&s->echo[0], Te), er = hb_dly_read(&s->echo[1], Te);
    float fl = er, fr = el;
    if (e == 2) { hb_svf_tick(&s->ef[0], er, hp_mode ? NULL : &fl, NULL, hp_mode ? &fl : NULL); hb_svf_tick(&s->ef[1], el, hp_mode ? NULL : &fr, NULL, hp_mode ? &fr : NULL); }
    float send = c->hold ? 0.0f : 1.0f;
    hb_dly_write(&s->echo[0], hb_undenorm(0.5f * (y[0] + y[1]) * send + 1.1f * hb_tanh(efb * fl * 0.909f)));
    hb_dly_write(&s->echo[1], hb_undenorm(1.1f * hb_tanh(efb * fr * 0.909f)));
    L[i] = y[0] + el * elev;
    R[i] = y[1] + er * elev;
  }
}

#endif /* HB_PEDALS_SPECIAL_H */
