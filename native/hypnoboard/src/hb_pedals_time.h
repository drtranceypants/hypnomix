/*
 * HypnoBoard — time-based pedals: Azure Sky (reverb), DL-4000 Green Machine (delay + live looper),
 * Carbon Tape (BBD / tape echo). These are "additive": process() returns the wet signal only and
 * the board adds the untouched dry path, so dry latency is always 0 samples and trails work.
 */
#ifndef HB_PEDALS_TIME_H
#define HB_PEDALS_TIME_H

#include "hb_params.h"

/* ============================ Azure Sky (reverb) ============================ */
#define AZ_LINES 8
static const float az_line_ms[AZ_LINES] = {29.7f, 37.1f, 41.1f, 43.7f, 53.0f, 59.9f, 67.7f, 79.3f};
static const float az_diff_ms[4] = {4.77f, 3.59f, 12.73f, 9.31f};
static const float az_scale[4] = {1.0f, 1.3f, 0.55f, 1.9f}; /* Plate, Shimmer, Spring, Cloud */
typedef struct {
  hb_dly line[AZ_LINES], diff[4], pre, shim;
  hb_op damp[AZ_LINES], shp;
  hb_bq spring_bp;
  hb_ap1 chirp[12];
  hb_grain gr;
  float g[AZ_LINES];
  float len[AZ_LINES];
  int dlen[4];
  float lfo, shim_s, pre_s, sr;
  int engine_cfg;
  hb_smooth wt, pd;
} az_st;
static inline void az_layout(hb_arena *a, float sr, az_st **out) {
  az_st *s = (az_st *)hb_arena_take(a, sizeof(az_st));
  float *lb[AZ_LINES], *db[4];
  int ll[AZ_LINES], dl[4];
  for (int i = 0; i < AZ_LINES; i++) { ll[i] = (int)((az_line_ms[i] * 1.9f + 4.0f) * 0.001f * sr) + 8; lb[i] = hb_arena_floats(a, ll[i]); }
  for (int i = 0; i < 4; i++) { dl[i] = (int)(az_diff_ms[i] * 1.6f * 0.001f * sr) + 8; db[i] = hb_arena_floats(a, dl[i]); }
  int pl = hb_secs(sr, 0.26f), sl = hb_secs(sr, 0.13f);
  float *pb = hb_arena_floats(a, pl), *sb = hb_arena_floats(a, sl);
  if (s) {
    for (int i = 0; i < AZ_LINES; i++) hb_dly_attach(&s->line[i], lb[i], ll[i]);
    for (int i = 0; i < 4; i++) hb_dly_attach(&s->diff[i], db[i], dl[i]);
    hb_dly_attach(&s->pre, pb, pl);
    hb_dly_attach(&s->shim, sb, sl);
  }
  *out = s;
}
static inline size_t az_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; az_st *s; az_layout(&a, sr, &s); return a.used; }
static inline void az_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, az_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; az_st *s; az_layout(&a, sr, &s);
  s->sr = sr;
  s->engine_cfg = -1;
  hb_grain_set(&s->gr, 0.06f * sr);
  hb_op_set(&s->shp, 400.0f, sr);
  hb_smooth_set(&s->wt, 5.0f, sr); hb_smooth_set(&s->pd, 60.0f, sr);
}
static inline void az_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  az_st *s = (az_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty || s->engine_cfg != e) {
    s->engine_cfg = e;
    float rt = 0.3f * powf(60.0f, c->k[0]);
    if (e == 2) rt *= 0.4f;
    if (e == 3) rt *= 1.5f;
    for (int i = 0; i < AZ_LINES; i++) {
      s->len[i] = az_line_ms[i] * az_scale[e] * 0.001f * sr;
      s->g[i] = c->hold ? 0.9995f : powf(10.0f, -3.0f * s->len[i] / (rt * sr));
      hb_op_set(&s->damp[i], c->hold ? 18000.0f : hb_expmap(c->k[3], 1200.0f, 16000.0f) * (e == 2 ? 0.6f : 1.0f), sr);
    }
    float ds = e == 3 ? 1.6f : (e == 2 ? 0.5f : 1.0f);
    for (int i = 0; i < 4; i++) s->dlen[i] = hb_clampi((int)(az_diff_ms[i] * ds * 0.001f * sr), 1, s->diff[i].len - 2);
    hb_bq_set(&s->spring_bp, HB_BQ_PEAK, 2100.0f, 1.2f, 6.0f, sr);
  }
  float pre_t = c->k[1] * 0.25f * sr;
  float mod = c->k[4];
  float mdepth = (e == 3 ? 0.0028f : 0.0011f) * sr * mod;
  float shim_amt = (e == 1) ? 0.15f + 0.4f * mod : 0.0f;
  float dg = e == 3 ? 0.75f : (e == 2 ? 0.55f : 0.7f);
  float width = 0.5f + c->spread;
  float chirp_a = -0.62f;
  for (int i = 0; i < n; i++) {
    float wet = hb_smooth_run(&s->wt, c->k[2]), pre = hb_smooth_run(&s->pd, pre_t);
    float x = c->hold ? 0.0f : 0.5f * (L[i] + R[i]);
    hb_dly_write(&s->pre, x);
    x = pre >= 1.0f ? hb_dly_read_lin(&s->pre, pre) : x;
    if (e == 2) {
      for (int k = 0; k < 12; k++) x = hb_ap1_run(&s->chirp[k], chirp_a, x);
      x = hb_bq_run(&s->spring_bp, x);
    }
    for (int k = 0; k < 4; k++) x = hb_ap_run(&s->diff[k], s->dlen[k], dg, x);
    x += shim_amt * s->shim_s;
    x = 1.5f * hb_tanh(x * 0.6667f);
    s->lfo = hb_phase_adv(s->lfo, e == 3 ? 0.35f : 0.8f, c->isr);
    float o[AZ_LINES], sum = 0.0f;
    for (int k = 0; k < AZ_LINES; k++) {
      float d = s->len[k];
      if (k == 0) d += mdepth * (1.0f + hb_fsin01(s->lfo));
      else if (k == 5) d += mdepth * (1.0f + hb_fsin01(s->lfo + 0.37f));
      else if (k == 3 && e == 3) d += mdepth * (1.0f + hb_fsin01(s->lfo + 0.71f));
      o[k] = hb_op_lp(&s->damp[k], (k == 0 || k == 5 || (k == 3 && e == 3)) ? hb_dly_read(&s->line[k], d) : hb_dly_read_i(&s->line[k], (int)d));
      sum += o[k];
    }
    sum *= 0.25f; /* Householder 2/N */
    for (int k = 0; k < AZ_LINES; k++) {
      float inj = (k & 1) ? -x : x;
      hb_dly_write(&s->line[k], hb_undenorm((o[k] - sum) * s->g[k] + inj * 0.5f));
    }
    float wl = (o[0] - o[2] + o[4] - o[6]) * 0.35f;
    float wr = (o[1] - o[3] + o[5] - o[7]) * 0.35f;
    if (e == 1) {
      hb_dly_write(&s->shim, hb_op_hp(&s->shp, wl + wr));
      s->shim_s = hb_grain_run(&s->gr, &s->shim, 2.0f);
    }
    float m = 0.5f * (wl + wr), sd = 0.5f * (wl - wr) * width;
    L[i] = (m + sd) * wet;
    R[i] = (m - sd) * wet;
  }
}

/* ============================ DL-4000 Green Machine ============================ */
typedef struct {
  hb_dly d[2];
  hb_op lp[2], hp[2];
  hb_svf sw[2];
  hb_grain gr[2];
  hb_rng rng;
  float tsm, ph1, ph2, fb[2];
  hb_smooth wt;
} dl_st;
static inline void dl_layout(hb_arena *a, float sr, dl_st **out) {
  int len = hb_secs(sr, 2.55f);
  dl_st *s = (dl_st *)hb_arena_take(a, sizeof(dl_st));
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t dl_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; dl_st *s; dl_layout(&a, sr, &s); return a.used; }
static inline void dl_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, dl_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; dl_st *s; dl_layout(&a, sr, &s);
  s->rng.s = 0x1234567u;
  hb_smooth_set(&s->wt, 5.0f, sr);
  hb_op_set(&s->hp[0], 90.0f, sr); hb_op_set(&s->hp[1], 90.0f, sr);
}
static inline void hb_looper_close(hb_looper *lp, float sr) {
  int rec = (int)lp->pos;
  if (rec > (int)(0.05f * sr)) {
    lp->len = rec;
    int f = rec / 4 < 256 ? rec / 4 : 256; /* de-click the loop seam */
    for (int i = 0; i < f; i++) {
      float g = (float)i / (float)f;
      for (int ch = 0; ch < 2; ch++) { lp->buf[ch][i] *= g; lp->buf[ch][rec - 1 - i] *= g; }
    }
  } else lp->len = 0;
  lp->pos = 0.0;
}
static inline void hb_looper_command(hb_looper *lp, int cmd, float sr) {
  int st = lp->state;
  switch (cmd) {
    case HB_LCMD_REC:   /* DL4-style record footswitch: rec -> play -> dub -> play ... */
      if (st == HB_LOOP_REC) { hb_looper_close(lp, sr); lp->state = lp->len ? HB_LOOP_PLAY : HB_LOOP_STOP; }
      else if (st == HB_LOOP_PLAY && lp->len) lp->state = HB_LOOP_DUB;
      else if (st == HB_LOOP_DUB) lp->state = HB_LOOP_PLAY;
      else { lp->len = 0; lp->pos = 0.0; lp->state = HB_LOOP_REC; }
      break;
    case HB_LCMD_PLAY:  /* play / stop toggle */
      if (st == HB_LOOP_REC) { hb_looper_close(lp, sr); lp->state = lp->len ? HB_LOOP_PLAY : HB_LOOP_STOP; }
      else if (st == HB_LOOP_STOP && lp->len) { lp->pos = 0.0; lp->state = HB_LOOP_PLAY; }
      else lp->state = HB_LOOP_STOP;
      break;
    case HB_LCMD_STOP:
      if (st == HB_LOOP_REC) hb_looper_close(lp, sr);
      lp->state = HB_LOOP_STOP;
      break;
    case HB_LCMD_CLEAR: lp->len = 0; lp->pos = 0.0; lp->state = HB_LOOP_STOP; break;
    case HB_LCMD_DUB:   if (lp->len) lp->state = HB_LOOP_DUB; break;
    default: break;
  }
}
static inline void dl_looper(dl_st *s, const hb_pctx *c, float *L, float *R, int n) {
  hb_looper *lp = c->looper;
  (void)s;
  if (!lp || !lp->buf[0]) { for (int i = 0; i < n; i++) { L[i] = 0.0f; R[i] = 0.0f; } return; }
  if (c->loop_cmd) hb_looper_command(lp, c->loop_cmd, c->sr);
  float speed = c->k[2] < 0.333f ? 1.0f : (c->k[2] < 0.666f ? 0.5f : -1.0f);
  float level = c->k[4] * 1.2f;
  float decay = 0.5f + 0.5f * c->k[1];
  float fstep = 1.0f / (HB_FADE_MS * 0.001f * c->sr);
  for (int i = 0; i < n; i++) {
    float ol = 0.0f, orr = 0.0f;
    if (lp->state == HB_LOOP_REC) {
      int p = (int)lp->pos;
      if (p < lp->cap) { lp->buf[0][p] = L[i]; lp->buf[1][p] = R[i]; lp->pos += 1.0; }
      else { lp->len = lp->cap; lp->pos = 0.0; lp->state = HB_LOOP_PLAY; }
    }
    float tgt = (lp->state == HB_LOOP_PLAY || lp->state == HB_LOOP_DUB) ? 1.0f : 0.0f;
    lp->fade = tgt > lp->fade ? hb_clampf(lp->fade + fstep, 0.0f, 1.0f) : hb_clampf(lp->fade - fstep, 0.0f, 1.0f);
    if (lp->len > 0 && (lp->fade > 0.0f || lp->state == HB_LOOP_PLAY || lp->state == HB_LOOP_DUB)) {
      double pos = lp->pos;
      int p0 = (int)pos, p1 = p0 + 1 >= lp->len ? 0 : p0 + 1;
      float t = (float)(pos - (double)p0);
      if (p0 >= lp->len) p0 = 0;
      ol = hb_lerpf(lp->buf[0][p0], lp->buf[0][p1], t) * lp->fade;
      orr = hb_lerpf(lp->buf[1][p0], lp->buf[1][p1], t) * lp->fade;
      if (lp->state == HB_LOOP_DUB) {
        lp->buf[0][p0] = lp->buf[0][p0] * decay + L[i];
        lp->buf[1][p0] = lp->buf[1][p0] * decay + R[i];
      }
      if (lp->state == HB_LOOP_PLAY || lp->state == HB_LOOP_DUB) {
        pos += speed;
        while (pos >= (double)lp->len) pos -= (double)lp->len;
        while (pos < 0.0) pos += (double)lp->len;
        lp->pos = pos;
      }
    }
    L[i] = ol * level;
    R[i] = orr * level;
  }
}
static inline void dl_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  dl_st *s = (dl_st *)mem;
  int e = hb_clampi(c->engine, 0, 4);
  if (e == 4) { dl_looper(s, c, L, R, n); return; }
  float sr = c->sr;
  float tsec = hb_sync_seconds(c, 0.02f * powf(125.0f, c->k[0]));
  float maxs = (e == 2) ? 1.2f : 2.45f;
  float tgt = hb_clampf(tsec, 0.005f, maxs) * sr;
  float fb = c->hold ? 1.0f : c->k[1] * 1.08f;
  float tweak = c->k[2], tweez = c->k[3];
  float send = c->hold ? 0.0f : 1.0f;
  if (c->dirty) {
    float fc = e == 0 ? hb_expmap(1.0f - tweez, 1800.0f, 9000.0f) : (e == 1 ? 3000.0f : hb_expmap(tweak, 1500.0f, 16000.0f));
    hb_op_set(&s->lp[0], fc, sr); hb_op_set(&s->lp[1], fc, sr);
    hb_grain_set(&s->gr[0], 2.0f * tgt); hb_grain_set(&s->gr[1], 2.0f * tgt);
  }
  if (s->tsm <= 0.0f) s->tsm = tgt;
  float glide = 1.0f - expf(-1.0f / (0.12f * sr));
  float r_off = 1.0f + 0.12f * c->spread;
  float drive = 1.0f + 2.0f * tweez;
  for (int i = 0; i < n; i++) {
    float wet = hb_smooth_run(&s->wt, c->k[4]);
    s->tsm += glide * (tgt - s->tsm);
    float mod = 0.0f;
    if (e == 0) {
      s->ph1 = hb_phase_adv(s->ph1, 0.8f, c->isr);
      s->ph2 = hb_phase_adv(s->ph2, 5.7f, c->isr);
      mod = tweak * (0.0022f * sr * (1.0f + hb_fsin01(s->ph1)) + 0.00035f * sr * (1.0f + hb_fsin01(s->ph2)));
    } else if (e == 1) {
      s->ph1 = hb_phase_adv(s->ph1, hb_expmap(tweez, 0.2f, 6.0f), c->isr);
      mod = tweak * 0.002f * sr * (1.0f + hb_tri01(s->ph1));
    } else if (e == 3) {
      s->ph1 = hb_phase_adv(s->ph1, hb_expmap(tweak, 0.1f, 6.0f), c->isr);
    }
    float x[2] = {L[i] * send, R[i] * send};
    float w[2];
    for (int ch = 0; ch < 2; ch++) {
      float del = s->tsm * (ch ? r_off : 1.0f) + mod;
      float y;
      if (e == 2) {
        hb_grain_set(&s->gr[ch], hb_clampf(2.0f * tgt * (ch ? r_off : 1.0f), 64.0f, (float)(s->d[ch].len - 8)));
        y = hb_grain_run(&s->gr[ch], &s->d[ch], -1.0f);
      } else {
        y = hb_dly_read(&s->d[ch], del);
      }
      float fbs;
      if (e == 0) { y = hb_op_lp(&s->lp[ch], hb_tanh(y * drive) / drive * 1.05f); fbs = y; }
      else if (e == 1) { y = hb_op_lp(&s->lp[ch], y); fbs = hb_tanh(y) + 0.0004f * hb_rng_f(&s->rng); }
      else if (e == 2) { y = hb_op_lp(&s->lp[ch], y); fbs = y; }
      else {
        float fc = 350.0f * powf(9.0f, tweez * (0.5f + 0.5f * hb_fsin01(s->ph1 + (ch ? 0.25f * c->spread : 0.0f))));
        float lpo, bp, hpo;
        hb_svf_set(&s->sw[ch], fc, 2.5f, sr);
        hb_svf_tick(&s->sw[ch], y, &lpo, &bp, &hpo);
        (void)lpo; (void)hpo;
        fbs = y;
        y = bp * s->sw[ch].k * 1.8f;
      }
      fbs = hb_op_hp(&s->hp[ch], fbs);
      hb_dly_write(&s->d[ch], hb_undenorm(x[ch] + 1.2f * hb_tanh(fb * fbs * 0.8333f)));
      w[ch] = y;
    }
    L[i] = w[0] * wet;
    R[i] = w[1] * wet;
  }
}

/* ============================ Carbon Tape ============================ */
typedef struct {
  hb_dly d[2];
  hb_op lp[2], hp[2];
  float tsm, ph1, ph2;
  hb_smooth wt;
} ct_st;
static inline void ct_layout(hb_arena *a, float sr, ct_st **out) {
  int len = hb_secs(sr, 1.6f);
  ct_st *s = (ct_st *)hb_arena_take(a, sizeof(ct_st));
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t ct_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; ct_st *s; ct_layout(&a, sr, &s); return a.used; }
static inline void ct_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, ct_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; ct_st *s; ct_layout(&a, sr, &s);
  hb_smooth_set(&s->wt, 5.0f, sr);
}
static inline void ct_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ct_st *s = (ct_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  static const float tmin[4] = {0.02f, 0.06f, 0.03f, 0.1f}, tmax[4] = {0.6f, 0.5f, 0.3f, 1.5f};
  float tsec = hb_sync_seconds(c, hb_expmap(c->k[0], tmin[e], tmax[e]));
  if (e == 1 && c->subdiv > 0) tsec /= 3.0f; /* sync the 3rd head to the grid */
  float tgt = hb_clampf(tsec, 0.005f, 1.5f) * sr;
  float lim = (float)(s->d[0].len - 8) / (e == 1 ? 3.1f : 1.05f);
  if (tgt > lim) tgt = lim;
  float fb = c->hold ? 1.0f : c->k[1] * 1.05f;
  float mod = c->k[3];
  float send = c->hold ? 0.0f : 1.0f;
  if (c->dirty) {
    static const float lo[4] = {1200.0f, 2500.0f, 1500.0f, 2500.0f}, hi[4] = {4000.0f, 8000.0f, 5000.0f, 14000.0f};
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->lp[ch], hb_expmap(c->k[4], lo[e], hi[e]), sr);
      hb_op_set(&s->hp[ch], e == 1 ? 120.0f : 60.0f, sr);
    }
  }
  if (s->tsm <= 0.0f) s->tsm = tgt;
  float glide = 1.0f - expf(-1.0f / (0.1f * sr));
  float r_off = 1.0f + 0.1f * c->spread;
  for (int i = 0; i < n; i++) {
    float wet = hb_smooth_run(&s->wt, c->k[2]);
    s->tsm += glide * (tgt - s->tsm);
    float m1 = 0.0f;
    if (e == 0) { s->ph1 = hb_phase_adv(s->ph1, 0.4f + 2.5f * mod, c->isr); m1 = mod * 0.0018f * sr * (1.0f + hb_tri01(s->ph1)); }
    else if (e == 1) {
      s->ph1 = hb_phase_adv(s->ph1, 0.7f, c->isr); s->ph2 = hb_phase_adv(s->ph2, 6.3f, c->isr);
      m1 = mod * (0.0015f * sr * (1.0f + hb_fsin01(s->ph1)) + 0.0003f * sr * (1.0f + hb_fsin01(s->ph2)));
    } else if (e == 2) { s->ph1 = hb_phase_adv(s->ph1, 4.0f + 4.0f * mod, c->isr); m1 = (0.4f + mod) * 0.003f * sr * (1.0f + hb_fsin01(s->ph1)); }
    float x[2] = {L[i] * send, R[i] * send};
    float w[2], f[2];
    for (int ch = 0; ch < 2; ch++) {
      float T = s->tsm * (ch ? r_off : 1.0f);
      if (e == 0) { w[ch] = hb_dly_read(&s->d[ch], T + m1); f[ch] = w[ch]; }
      else if (e == 1) {
        float h1 = hb_dly_read(&s->d[ch], T + m1), h2 = hb_dly_read(&s->d[ch], 2.0f * T + m1), h3 = hb_dly_read(&s->d[ch], 3.0f * T + m1);
        w[ch] = hb_tanh(h1 * 0.8f + h2 * 0.6f + h3 * 0.5f);
        f[ch] = 0.6f * h3 + 0.4f * h1;
      } else if (e == 2) {
        float a = hb_dly_read(&s->d[ch], T + m1), b = hb_dly_read(&s->d[ch], T * 0.97f + 0.7f * m1), cc = hb_dly_read(&s->d[ch], T * 1.03f + 0.4f * m1);
        w[ch] = (a + b + cc) * 0.3333f;
        f[ch] = w[ch];
      } else {
        float t1 = hb_dly_read(&s->d[ch], 0.25f * T), t2 = hb_dly_read(&s->d[ch], 0.5f * T);
        float t3 = hb_dly_read(&s->d[ch], 0.75f * T), t4 = hb_dly_read(&s->d[ch], T);
        w[ch] = ch ? (0.6f * t2 + 0.9f * t4 + 0.25f * (t1 + t3)) : (0.45f * t1 + 0.75f * t3 + 0.25f * (t2 + t4));
        f[ch] = t4;
      }
      /* tone + low-cut live at the tape/BBD input, so every repeat (including the first) darkens */
      float wr = hb_op_lp(&s->lp[ch], hb_op_hp(&s->hp[ch], x[ch] + 1.2f * hb_tanh(fb * f[ch] * 0.8333f)));
      hb_dly_write(&s->d[ch], hb_undenorm(wr));
    }
    L[i] = w[0] * wet;
    R[i] = w[1] * wet;
  }
}

#endif /* HB_PEDALS_TIME_H */
