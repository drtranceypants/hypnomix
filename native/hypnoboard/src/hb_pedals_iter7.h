/*
 * HypnoBoard — Iteration 7 (v1.6.0): legendary studio & boutique blocks (61..68).
 *   Zen Drive D-Style (zen_drive), Rangemaster '66 (treble_boost), Q-Tron Funk Envelope (q_tron),
 *   Echoplex EP-300 (ep3_echo), Studio Plate 140 (plate_140).
 *   (The Iteration 7 amp blocks — Tweed Bassman '59, Uber-Gain 120, Flip-Top B-15 — live in hb_pedals_amp.h.)
 *
 * All zero-lookahead: every state advances per sample (block-size invariant), nothing allocates in process().
 * The echo and the plate are additive wet returns (the board adds the undelayed dry), so dry latency stays 0.
 */
#ifndef HB_PEDALS_ITER7_H
#define HB_PEDALS_ITER7_H

#include "hb_params.h"
#include "hb_pedals_drive.h"

/* output normalization, measured on the test DI at default knobs (unity-gain staging) */
#ifndef ZD_NRM0
#define ZD_NRM0 1.00f
#define ZD_NRM1 1.00f
#define ZD_NRM2 1.00f
#define ZD_NRM3 1.00f
#endif
#ifndef TB_NRM0
#define TB_NRM0 1.00f
#define TB_NRM1 1.00f
#define TB_NRM2 1.00f
#define TB_NRM3 1.00f
#endif
#ifndef QT_NRM0
#define QT_NRM0 1.00f
#define QT_NRM1 1.00f
#define QT_NRM2 1.00f
#define QT_NRM3 1.00f
#endif
#ifndef EP3_NRM0
#define EP3_NRM0 1.00f
#define EP3_NRM1 1.00f
#define EP3_NRM2 1.00f
#define EP3_NRM3 1.00f
#endif
#ifndef PL_NRM0
#define PL_NRM0 1.00f
#define PL_NRM1 1.00f
#define PL_NRM2 1.00f
#define PL_NRM3 1.00f
#endif

/* Free-running delay ranges (seconds) for the Echoplex. Tap tempo inverts hb_expmap of these. */
static const float ep3_tmin[4] = {0.070f, 0.080f, 0.030f, 0.090f};
static const float ep3_tmax[4] = {0.650f, 0.700f, 0.140f, 0.720f};

/* ============================ Zen Drive D-Style (Hermida Zendrive) ============================
 * One soft-clipping gain stage summed with a little of the clean signal (the Dumble "touch"), a Voice contour
 * in front of the clipper, and a treble-shelf Tone. Classic Zen: the stock pedal. Warm Jazz: low gain, dark,
 * mostly clean. Voice Bright: the Voice control becomes a presence shelf. High Gain: the internal gain trimpot
 * up, almost no clean blend. */
typedef struct {
  hb_op in_hp[2], st_lp[2];
  hb_bq voice[2], tone[2];
  hb_dc dc[2];
  hb_os os[2];
  hb_shp_arg sh;
  float g, cln, out;
  hb_smooth sg, sog;
} zd_st;
static inline size_t zd_need(float sr) { (void)sr; return sizeof(zd_st); }
static inline void zd_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(zd_st));
  zd_st *s = (zd_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->sg, 5.0f, sr); hb_smooth_set(&s->sog, 5.0f, sr);
}
static inline void zd_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  zd_st *s = (zd_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    static const float glo[4] = {1.6f, 1.1f, 1.8f, 4.0f}, ghi[4] = {36.0f, 9.0f, 28.0f, 140.0f};
    static const float cln[4] = {0.42f, 0.70f, 0.28f, 0.08f};
    static const int kinds[4] = {HB_SH_ASYM, HB_SH_TANH, HB_SH_ASYM, HB_SH_HARD};
    static const float inhp[4] = {70.0f, 50.0f, 90.0f, 140.0f}, lpf[4] = {7500.0f, 4200.0f, 9000.0f, 6200.0f};
    static const float nrm[4] = {ZD_NRM0, ZD_NRM1, ZD_NRM2, ZD_NRM3};
    float h = hb_voltage_headroom(c->voltage, NULL) * (e == 1 ? 1.3f : 0.75f);
    s->sh.kind = kinds[e]; s->sh.h = h;
    s->g = hb_expmap(c->k[1], glo[e], ghi[e]);
    s->cln = cln[e];
    float voice = (c->k[3] - 0.5f) * 2.0f; /* -1..+1 */
    float tdb = (c->k[2] - 0.5f) * 16.0f;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], inhp[e], c->sr);
      hb_op_set(&s->st_lp[ch], lpf[e], c->sr);
      if (e == 1) hb_bq_set(&s->voice[ch], HB_BQ_LSHELF, 280.0f, 0.7f, 4.0f * voice, c->sr);
      else if (e == 2) hb_bq_set(&s->voice[ch], HB_BQ_HSHELF, 2400.0f, 0.6f, 7.0f * voice, c->sr);
      else hb_bq_set(&s->voice[ch], HB_BQ_PEAK, e == 3 ? 1100.0f : 720.0f, 0.8f, 7.0f * voice, c->sr);
      hb_bq_set(&s->tone[ch], HB_BQ_HSHELF, 2200.0f, 0.6f, tdb, c->sr);
    }
    s->out = hb_level_gain(c->k[0]) * nrm[e] / h;
  }
  const float rail = 3.2f * s->sh.h, irail = 1.0f / rail;
  for (int i = 0; i < n; i++) {
    float g = hb_smooth_run(&s->sg, s->g), og = hb_smooth_run(&s->sog, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]);
      x = hb_bq_run(&s->voice[ch], x);
      float y = hb_os_run(&s->os[ch], c->os, g * x, hb_drive_shaper, &s->sh) + s->cln * x;
      y = rail * hb_tanh(y * irail);
      y = hb_op_lp(&s->st_lp[ch], hb_bq_run(&s->tone[ch], y));
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Rangemaster '66 (Dallas Rangemaster) ============================
 * A single germanium stage behind a high-pass (the classic treble boost). Range sweeps that corner from a
 * full-range push up to a thin top-end boost. Boost is the gain, Tone a post shelf, Level the output.
 * Classic Treble: the stock OC44 circuit. Full-Range: the corner down in the low mids. Mid Boost: a mid hump
 * instead of a high-pass (the "range" mod). OC44 Sizzle: more gain, a higher corner, starved germanium bias. */
typedef struct {
  hb_op hp[2], lp[2];
  hb_bq mid[2], tone[2];
  hb_dc dc[2];
  hb_os os[2];
  hb_shp_arg sh;
  float g, bias, boff, out;
  hb_smooth sg, sog;
} tb_st;
static inline size_t tb_need(float sr) { (void)sr; return sizeof(tb_st); }
static inline void tb_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(tb_st));
  tb_st *s = (tb_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->sg, 5.0f, sr); hb_smooth_set(&s->sog, 5.0f, sr);
}
static inline void tb_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  tb_st *s = (tb_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    static const float glo[4] = {2.0f, 1.4f, 1.8f, 3.0f}, ghi[4] = {22.0f, 8.0f, 16.0f, 40.0f};
    static const float hp_lo[4] = {500.0f, 70.0f, 180.0f, 900.0f}, hp_hi[4] = {2800.0f, 700.0f, 500.0f, 4200.0f};
    static const float bias0[4] = {0.12f, 0.06f, 0.08f, 0.28f};
    static const float nrm[4] = {TB_NRM0, TB_NRM1, TB_NRM2, TB_NRM3};
    float h = hb_voltage_headroom(c->voltage, NULL) * (e == 3 ? 0.55f : 0.85f);
    s->sh.kind = HB_SH_GERM; s->sh.h = h;
    s->g = hb_expmap(c->k[0], glo[e], ghi[e]);
    s->bias = bias0[e] * h;
    s->boff = hb_drive_shaper(s->bias, &s->sh);
    /* Range 0 = the highest corner (all treble), Range 1 = the lowest (full range). */
    float fc = hb_expmap(1.0f - c->k[1], hp_lo[e], hp_hi[e]);
    float tdb = (c->k[2] - 0.5f) * 14.0f;
    float middb = (e == 2) ? 3.0f + 6.0f * c->k[1] : 0.0f;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->hp[ch], fc, c->sr);
      hb_op_set(&s->lp[ch], e == 3 ? 7000.0f : 11000.0f, c->sr);
      hb_bq_set(&s->mid[ch], HB_BQ_PEAK, 900.0f, 0.8f, middb, c->sr);
      hb_bq_set(&s->tone[ch], HB_BQ_HSHELF, 3000.0f, 0.6f, tdb, c->sr);
    }
    s->out = hb_level_gain(c->k[3]) * nrm[e] / h;
  }
  for (int i = 0; i < n; i++) {
    float g = hb_smooth_run(&s->sg, s->g), og = hb_smooth_run(&s->sog, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->hp[ch], *io[ch]);
      x = hb_bq_run(&s->mid[ch], x) * g;
      x = hb_os_run(&s->os[ch], c->os, x + s->bias, hb_drive_shaper, &s->sh) - s->boff;
      x = hb_op_lp(&s->lp[ch], hb_bq_run(&s->tone[ch], x));
      *io[ch] = hb_dc_run(&s->dc[ch], x) * og;
    }
  }
}

/* ============================ Q-Tron Funk Envelope (EHX Q-Tron / Mu-Tron III) ============================
 * An envelope-swept resonant filter. Drive sets how hard the detector (and the filter) is hit, Peak the
 * resonance, Range the width of the sweep, Mix the wet blend. LP Funk: low-pass opening on the attack.
 * BP Vocal: a vocal wah band-pass. HP Disco: a high-pass that thins the note as it blooms. Reverse Sweep:
 * the cutoff falls as the note gets louder (the "down" switch). The cutoff glides, so attacks never click. */
typedef struct {
  hb_svf f[2];
  hb_env env;
  hb_op hp[2];
  float pos;
  hb_smooth mx;
} qt_st;
static inline size_t qt_need(float sr) { (void)sr; return sizeof(qt_st); }
static inline void qt_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(qt_st));
  qt_st *s = (qt_st *)mem;
  hb_env_set(&s->env, 1.5f, 180.0f, sr);
  hb_smooth_set(&s->mx, 5.0f, sr);
  hb_op_set(&s->hp[0], 40.0f, sr); hb_op_set(&s->hp[1], 40.0f, sr);
}
static inline void qt_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  qt_st *s = (qt_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  static const float lo_t[4] = {80.0f, 250.0f, 400.0f, 200.0f};
  static const float hi_t[4] = {2200.0f, 2800.0f, 4500.0f, 2400.0f};
  static const float nrm[4] = {QT_NRM0, QT_NRM1, QT_NRM2, QT_NRM3};
  float range = hb_clampf(c->k[2], 0.0f, 1.0f);
  float lo = lo_t[e] * (0.55f + 0.9f * range);
  float hi = hi_t[e] * (0.45f + range);
  if (hi < lo * 1.5f) hi = lo * 1.5f;
  float Q = 0.8f + c->k[1] * (e == 1 ? 7.5f : 6.0f);
  float drv = hb_expmap(c->k[0], 0.7f, 8.0f);
  float comp = 1.0f / sqrtf(drv); /* Drive opens the filter without a level jump */
  float glide = 1.0f - expf(-1.0f / (0.004f * c->sr));
  for (int i = 0; i < n; i++) {
    float mix = hb_smooth_run(&s->mx, c->k[3]);
    float xl = hb_op_hp(&s->hp[0], L[i]), xr = hb_op_hp(&s->hp[1], R[i]);
    float ev = hb_env_run(&s->env, 0.5f * (xl + xr) * drv);
    float tgt = hb_clampf(ev * (3.5f + 6.0f * c->k[0]), 0.0f, 1.0f);
    if (e == 3) tgt = 1.0f - tgt;
    s->pos += glide * (tgt - s->pos);
    float fc = lo * powf(hi / lo, s->pos);
    hb_svf_set(&s->f[0], fc, Q, c->sr);
    hb_svf_copy_coefs(&s->f[1], &s->f[0]);
    float x[2] = {xl * drv, xr * drv};
    float w[2];
    for (int ch = 0; ch < 2; ch++) {
      float lp, bp, hp;
      hb_svf_tick(&s->f[ch], x[ch], &lp, &bp, &hp);
      bp *= s->f[ch].k;
      float y = (e == 1) ? bp * 2.4f : (e == 2) ? hp * 1.3f + bp * 0.35f : lp * 1.15f + bp * 0.45f;
      w[ch] = hb_tanh(y * comp * nrm[e]);
    }
    L[i] = xl + (w[0] - xl) * mix;
    R[i] = xr + (w[1] - xr) * mix;
  }
}

/* ============================ Echoplex EP-300 (Maestro Echoplex EP-3) ============================
 * One sliding-head tape delay: Time is the head position, Sustain the feedback, Echo Vol the wet return,
 * Flutter the wow + scrape, Tone the tape low-pass. Additive (wet only). Fresh Tape: a new reel, mild flutter.
 * Aged Flutter: darker, more wow, a little tape hiss in the loop. Slapback '55: a short head, one quiet repeat.
 * Self-Oscillate: Sustain past noon runs away, soft-limited the way a real preamp would. */
typedef struct {
  hb_dly d[2];
  hb_op lp[2], hp[2];
  hb_rng rng;
  float tsm, ph1, ph2;
  hb_smooth wt;
} ep3_st;
static inline void ep3_layout(hb_arena *a, float sr, ep3_st **out) {
  int len = hb_secs(sr, 0.85f);
  ep3_st *s = (ep3_st *)hb_arena_take(a, sizeof(ep3_st));
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t ep3_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; ep3_st *s; ep3_layout(&a, sr, &s); return a.used; }
static inline void ep3_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, ep3_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; ep3_st *s; ep3_layout(&a, sr, &s);
  hb_smooth_set(&s->wt, 8.0f, sr);
  hb_op_set(&s->hp[0], 80.0f, sr); hb_op_set(&s->hp[1], 80.0f, sr);
  s->rng.s = 0xE3C0FFEEu;
}
static inline void ep3_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ep3_st *s = (ep3_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  float tsec = hb_sync_seconds(c, hb_expmap(c->k[0], ep3_tmin[e], ep3_tmax[e]));
  float tgt = hb_clampf(tsec, 0.004f, 0.78f) * sr;
  float lim = (float)(s->d[0].len - 8);
  if (tgt > lim) tgt = lim;
  static const float fbmax[4] = {0.92f, 0.96f, 0.38f, 1.28f};
  static const float wow_hz[4] = {0.45f, 0.85f, 0.35f, 0.55f};
  static const float flu_hz[4] = {7.5f, 11.0f, 5.0f, 8.5f};
  static const float nrm[4] = {EP3_NRM0, EP3_NRM1, EP3_NRM2, EP3_NRM3};
  float fb = c->k[1] * fbmax[e];
  float flut = c->k[3];
  float send = 1.0f;
  if (c->dirty) {
    static const float tlo[4] = {2200.0f, 900.0f, 1800.0f, 1600.0f}, thi[4] = {8000.0f, 3800.0f, 6000.0f, 7500.0f};
    float fc = hb_expmap(c->k[4], tlo[e], thi[e]);
    hb_op_set(&s->lp[0], fc, sr); hb_op_set(&s->lp[1], fc, sr);
  }
  if (s->tsm <= 0.0f) s->tsm = tgt;
  float glide = 1.0f - expf(-1.0f / (0.06f * sr));
  float wet_t = c->k[2] * 1.35f * nrm[e];
  float depth = (e == 1 ? 0.0045f : e == 2 ? 0.0008f : 0.0022f) * sr * flut;
  float hiss = (e == 1) ? 0.00045f : (e == 3 ? 0.00015f : 0.0f);
  for (int i = 0; i < n; i++) {
    float wet = hb_smooth_run(&s->wt, wet_t);
    s->tsm += glide * (tgt - s->tsm);
    s->ph1 = hb_phase_adv(s->ph1, wow_hz[e], c->isr);
    s->ph2 = hb_phase_adv(s->ph2, flu_hz[e], c->isr);
    float base = depth * ((1.0f + hb_fsin01(s->ph1)) + 0.22f * (1.0f + hb_fsin01(s->ph2)));
    float x[2] = {L[i] * send, R[i] * send};
    float w[2];
    for (int ch = 0; ch < 2; ch++) {
      float mod = base * (ch ? (1.0f + 0.08f * c->spread) : 1.0f);
      float del = s->tsm * (ch ? (1.0f + 0.004f * c->spread) : 1.0f) + mod;
      del = hb_clampf(del, 2.0f, (float)(s->d[ch].len - 4));
      float y = hb_dly_read(&s->d[ch], del);
      y = hb_op_lp(&s->lp[ch], y);
      float nse = hiss * hb_rng_f(&s->rng);
      float fbs = hb_op_hp(&s->hp[ch], y + nse);
      /* soft rail: Self-Oscillate can exceed unity feedback without running away */
      fbs = 1.15f * hb_tanh(fb * fbs * 0.87f);
      hb_dly_write(&s->d[ch], hb_undenorm(x[ch] + fbs));
      w[ch] = y;
    }
    L[i] = w[0] * wet;
    R[i] = w[1] * wet;
  }
}

/* ============================ Studio Plate 140 (EMT 140) ============================
 * A dense 8-line plate: short, inharmonic delays, a diffusion bank, a damping low-pass in the loop and a
 * low cut on the way in. Additive (wet only). Decay, Pre-Delay, Damping, Low Cut, Mix.
 * Bright Steel: a new plate, long and bright. Warm Gold: the aged plate, darker, a little low-mid.
 * Vocal Short: the 1–2 s vocal setting. Huge Cathedral: the decay pushed toward a hall. */
#define PL_LINES 8
static const float pl_line_ms[PL_LINES] = {17.3f, 19.7f, 23.9f, 28.1f, 31.7f, 37.3f, 41.9f, 47.3f};
static const float pl_diff_ms[4] = {3.17f, 4.91f, 6.53f, 8.29f};
typedef struct {
  hb_dly line[PL_LINES], diff[4], pre;
  hb_op damp[PL_LINES], in_hp;
  hb_bq gold;
  float g[PL_LINES], len[PL_LINES];
  int dlen[4];
  float pre_s, lfo, sr;
  int engine_cfg;
  hb_smooth wt, pd;
} pl_st;
static inline void pl_layout(hb_arena *a, float sr, pl_st **out) {
  pl_st *s = (pl_st *)hb_arena_take(a, sizeof(pl_st));
  int ll = hb_secs(sr, 0.14f);
  for (int i = 0; i < PL_LINES; i++) {
    float *b = hb_arena_floats(a, ll);
    if (s) hb_dly_attach(&s->line[i], b, ll);
  }
  for (int i = 0; i < 4; i++) {
    int dl = hb_secs(sr, 0.012f);
    float *b = hb_arena_floats(a, dl);
    if (s) hb_dly_attach(&s->diff[i], b, dl);
  }
  int pln = hb_secs(sr, 0.10f);
  float *pb = hb_arena_floats(a, pln);
  if (s) hb_dly_attach(&s->pre, pb, pln);
  *out = s;
}
static inline size_t pl_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; pl_st *s; pl_layout(&a, sr, &s); return a.used; }
static inline void pl_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, pl_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; pl_st *s; pl_layout(&a, sr, &s);
  s->sr = sr; s->engine_cfg = -1;
  hb_smooth_set(&s->wt, 8.0f, sr); hb_smooth_set(&s->pd, 20.0f, sr);
}
static inline void pl_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  pl_st *s = (pl_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty || s->engine_cfg != e) {
    s->engine_cfg = e;
    static const float scale[4] = {1.15f, 1.25f, 0.72f, 2.05f};
    static const float rtmul[4] = {1.0f, 0.85f, 0.35f, 1.8f};
    float rt = (0.35f * powf(16.0f, c->k[0])) * rtmul[e];
    if (rt < 0.15f) rt = 0.15f;
    for (int i = 0; i < PL_LINES; i++) {
      s->len[i] = pl_line_ms[i] * scale[e] * 0.001f * sr;
      if (s->len[i] > (float)(s->line[i].len - 6)) s->len[i] = (float)(s->line[i].len - 6);
      float gi = powf(10.0f, -3.0f * s->len[i] / (rt * sr));
      s->g[i] = gi > 0.992f ? 0.992f : gi;
      float dlo = e == 0 ? 3500.0f : (e == 1 ? 1400.0f : (e == 2 ? 2500.0f : 2200.0f));
      float dhi = e == 0 ? 14000.0f : (e == 1 ? 5500.0f : (e == 2 ? 8000.0f : 9000.0f));
      hb_op_set(&s->damp[i], hb_expmap(c->k[2], dlo, dhi), sr);
    }
    for (int i = 0; i < 4; i++) {
      int dl = (int)(pl_diff_ms[i] * 0.001f * sr);
      int cap = s->diff[i].len - 2;
      s->dlen[i] = dl < 1 ? 1 : (dl > cap ? cap : dl);
    }
    hb_op_set(&s->in_hp, hb_expmap(c->k[3], 30.0f, 280.0f), sr);
    hb_bq_set(&s->gold, HB_BQ_PEAK, 320.0f, 0.7f, e == 1 ? 2.5f : 0.0f, sr);
  }
  static const float nrm[4] = {PL_NRM0, PL_NRM1, PL_NRM2, PL_NRM3};
  float pre_t = c->k[1] * 0.080f * sr;
  float wet_t = (0.15f + 0.85f * c->k[4]) * nrm[e];
  float width = 0.35f + 0.65f * c->spread;
  for (int i = 0; i < n; i++) {
    float wet = hb_smooth_run(&s->wt, wet_t);
    float pre = hb_smooth_run(&s->pd, pre_t);
    float x = 0.5f * (L[i] + R[i]);
    x = hb_op_hp(&s->in_hp, x);
    x = hb_bq_run(&s->gold, x);
    hb_dly_write(&s->pre, x);
    if (pre >= 1.0f) x = hb_dly_read_lin(&s->pre, pre);
    for (int k = 0; k < 4; k++) x = hb_ap_run(&s->diff[k], s->dlen[k], 0.62f, x);
    x = 1.4f * hb_tanh(x * 0.7f);
    s->lfo = hb_phase_adv(s->lfo, 0.35f, c->isr);
    float mod = 0.00035f * sr * (1.0f + hb_fsin01(s->lfo));
    float o[PL_LINES], sum = 0.0f;
    for (int k = 0; k < PL_LINES; k++) {
      float dly = s->len[k];
      if (k == 1 || k == 5) dly += mod;
      dly = hb_clampf(dly, 2.0f, (float)(s->line[k].len - 4));
      float y = (k == 1 || k == 5) ? hb_dly_read(&s->line[k], dly) : hb_dly_read_i(&s->line[k], (int)dly);
      o[k] = hb_op_lp(&s->damp[k], y);
      sum += o[k];
    }
    sum *= 0.25f;
    for (int k = 0; k < PL_LINES; k++) {
      float inj = (k & 1) ? -x : x;
      hb_dly_write(&s->line[k], hb_undenorm((o[k] - sum) * s->g[k] + inj * 0.45f));
    }
    float wl = (o[0] - o[2] + o[4] - o[6]) * 0.32f;
    float wr = (o[1] - o[3] + o[5] - o[7]) * 0.32f;
    float m = 0.5f * (wl + wr), sd = 0.5f * (wl - wr) * width;
    L[i] = (m + sd) * wet;
    R[i] = (m - sd) * wet;
  }
}

#endif /* HB_PEDALS_ITER7_H */
