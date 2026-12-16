/*
 * HypnoBoard — Iteration 4: boutique pedals.
 *   EP Tape Preamp (ep_preamp), Chainsaw HM-20 (chainsaw_hm), Microcosm Granular (micro_gran),
 *   Arcade Crush 8-Bit (arcade_crush), Dimension Studio Rack (dim_rack).
 *   (The three boutique amp blocks — Steel String ODS, Tangerine Terror 100, SansBass DI — live in hb_pedals_amp.h.)
 *
 * All zero-lookahead: the direct sound is never delayed. Only the granular micro-looper (an additive wet return,
 * the board adds the undelayed dry) and the Dimension rack's wet voices (mixed onto an undelayed dry) read delay
 * lines. Every random choice comes from a per-pedal deterministic RNG advanced per sample, and every event is
 * scheduled in samples, so output is block-size invariant.
 */
#ifndef HB_PEDALS_BOUTIQUE_H
#define HB_PEDALS_BOUTIQUE_H

#include "hb_params.h"
#include "hb_pedals_drive.h"

/* ============================ EP Tape Preamp (Echoplex EP-3 preamp / EP Booster) ============================
 * A single JFET-style stage: gentle asymmetric (even-order) saturation, a slight low-mid bump and a high-end
 * "sheen" from the tape preamp's bandwidth. Warmth biases the stage (more 2nd harmonic) and adds low shelf. */
typedef struct {
  hb_op in_hp[2], bw_lp[2], tlp[2];
  hb_bq bump[2], sheen[2], fat[2];
  hb_dc dc[2];
  hb_os os[2];
  hb_shp_arg sh;
  float g, bias, bias_off, out, tone_lo, tone_hi;
  hb_smooth og, gs;
} ep_st;
static inline size_t ep_need(float sr) { (void)sr; return sizeof(ep_st); }
static inline void ep_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(ep_st));
  ep_st *s = (ep_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->og, 5.0f, sr); hb_smooth_set(&s->gs, 5.0f, sr);
}
static inline void ep_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ep_st *s = (ep_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    /* Boost range (dB) per engine: vintage +3..+12, bright +0..+20, fat +0..+18, 18V studio +0..+20 (clean headroom) */
    static const float blo[4] = {3.0f, 0.0f, 0.0f, 0.0f}, bhi[4] = {12.0f, 20.0f, 18.0f, 20.0f};
    static const float hp[4] = {40.0f, 120.0f, 25.0f, 30.0f}, bw[4] = {11000.0f, 14000.0f, 8000.0f, 18000.0f};
    static const float sheen_db[4] = {2.0f, 4.5f, 0.5f, 1.5f}, fat_db[4] = {1.5f, -1.0f, 5.0f, 1.0f};
    static const float hroom[4] = {0.9f, 0.9f, 0.85f, 1.8f};
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag) * hroom[e];
    float boost = blo[e] + (bhi[e] - blo[e]) * c->k[0];
    s->g = hb_db2lin(boost);
    s->sh.kind = HB_SH_ASYM; s->sh.h = h;
    s->bias = 0.25f * c->k[2] * h;                   /* Warmth: stage bias -> even harmonics */
    s->bias_off = hb_drive_shaper(s->bias, &s->sh);
    float tone = c->k[1];
    s->tone_lo = 1.15f - 0.5f * tone; s->tone_hi = 0.45f + 1.2f * tone;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], hp[e], c->sr);
      hb_op_set(&s->bw_lp[ch], bw[e], c->sr);
      hb_op_set(&s->tlp[ch], 1400.0f, c->sr);
      hb_bq_set(&s->bump[ch], HB_BQ_PEAK, 220.0f, 0.8f, 1.0f + 2.0f * c->k[2], c->sr);
      hb_bq_set(&s->sheen[ch], HB_BQ_HSHELF, 4500.0f, 0.7f, sheen_db[e], c->sr);
      hb_bq_set(&s->fat[ch], HB_BQ_LSHELF, 160.0f, 0.7f, fat_db[e] + 3.0f * c->k[2], c->sr);
    }
    /* output: the boost IS the level (normalized so the saturating top of the range does not jump) */
    s->out = 1.0f / (1.0f + 0.15f * boost / 6.0f);
  }
  for (int i = 0; i < n; i++) {
    float g = hb_smooth_run(&s->gs, s->g), og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]);
      x = hb_bq_run(&s->fat[ch], hb_bq_run(&s->bump[ch], x));
      float y = hb_os_run(&s->os[ch], c->os, g * x + s->bias, hb_drive_shaper, &s->sh) - s->bias_off;
      y = hb_op_lp(&s->bw_lp[ch], y);
      y = hb_bq_run(&s->sheen[ch], y);
      float lo = hb_op_lp(&s->tlp[ch], y);
      y = s->tone_lo * lo + s->tone_hi * (y - lo);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Chainsaw HM-20 (BOSS HM-2 / MT-2 Metal Zone) ============================
 * Two cascaded hard-clipping stages. The HM-2 "Color Mix" Low/High controls are active peaking filters both
 * before and after the clipper (the infamous maxed-out Swedish buzz-saw); the MT-2 engine adds its swept
 * parametric mid scoop. */
typedef struct {
  hb_op in_hp[2], lp[2], st_lp[2];
  hb_bq pre_lo[2], pre_hi[2], post_lo[2], post_hi[2], mid[2];
  hb_dc dc[2];
  hb_os os[2][2];
  hb_shp_arg sh1, sh2;
  float g1, g2, out;
  hb_smooth og;
} hm_st;
static inline size_t hm_need(float sr) { (void)sr; return sizeof(hm_st); }
static inline void hm_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(hm_st));
  hm_st *s = (hm_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->og, 5.0f, sr);
}
static inline void hm_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  hm_st *s = (hm_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    static const float hp[4] = {70.0f, 90.0f, 160.0f, 45.0f}, lpf[4] = {6500.0f, 6000.0f, 7500.0f, 4200.0f};
    static const float lo_fc[4] = {95.0f, 110.0f, 120.0f, 75.0f}, hi_fc[4] = {1350.0f, 2600.0f, 1900.0f, 1100.0f};
    static const float ghi[4] = {700.0f, 500.0f, 400.0f, 900.0f}, nrm[4] = {0.62f, 0.72f, 0.75f, 0.58f};
    static const int k1[4] = {HB_SH_HARD, HB_SH_HARD, HB_SH_ASYM, HB_SH_HARD};
    float dist = c->k[3];
    float G = hb_expmap(dist, 6.0f, ghi[e]);
    s->g1 = sqrtf(G); s->g2 = sqrtf(G) * 0.6f;
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag);
    s->sh1.kind = k1[e]; s->sh1.h = 0.5f * h;
    s->sh2.kind = HB_SH_HARD; s->sh2.h = 0.7f * h;
    float lo_db = (c->k[1] - 0.5f) * 2.0f * 12.0f, hi_db = (c->k[2] - 0.5f) * 2.0f * 12.0f;
    float pre_lo = e == 0 ? 0.5f * lo_db + 3.0f : 0.25f * lo_db, pre_hi = e == 0 ? 0.5f * hi_db + 3.0f : 0.25f * hi_db;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], hp[e], c->sr);
      hb_op_set(&s->lp[ch], lpf[e], c->sr);
      hb_op_set(&s->st_lp[ch], 9000.0f, c->sr);
      hb_bq_set(&s->pre_lo[ch], HB_BQ_PEAK, lo_fc[e], 0.9f, pre_lo, c->sr);
      hb_bq_set(&s->pre_hi[ch], HB_BQ_PEAK, hi_fc[e], 1.0f, pre_hi, c->sr);
      hb_bq_set(&s->post_lo[ch], HB_BQ_PEAK, lo_fc[e], 0.8f, lo_db, c->sr);
      hb_bq_set(&s->post_hi[ch], HB_BQ_PEAK, hi_fc[e], 1.1f, hi_db, c->sr);
      /* MT-2 style parametric scoop (engine 1) / tight modern low-mid trim (2) / doom wall mid push (3) */
      float mf = e == 1 ? 750.0f : (e == 2 ? 400.0f : (e == 3 ? 650.0f : 800.0f));
      float md = e == 1 ? -9.0f : (e == 2 ? -3.0f : (e == 3 ? 2.0f : 0.0f));
      hb_bq_set(&s->mid[ch], HB_BQ_PEAK, mf, 0.9f, md, c->sr);
    }
    s->out = hb_level_gain(c->k[0]) * nrm[e] / (0.7f * h);
  }
  for (int i = 0; i < n; i++) {
    float og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]);
      x = hb_bq_run(&s->pre_hi[ch], hb_bq_run(&s->pre_lo[ch], x));
      float y = hb_os_run(&s->os[0][ch], c->os, s->g1 * x, hb_drive_shaper, &s->sh1);
      y = hb_op_lp(&s->st_lp[ch], y);
      y = hb_os_run(&s->os[1][ch], c->os, s->g2 * y, hb_drive_shaper, &s->sh2);
      y = hb_bq_run(&s->post_hi[ch], hb_bq_run(&s->post_lo[ch], y));
      y = hb_bq_run(&s->mid[ch], y);
      y = hb_op_lp(&s->lp[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Microcosm Granular (granular micro-looper, additive wet) ============================
 * A 3 s mono capture buffer feeds up to MG_GRAINS Hann-windowed grains. Each grain reads at a fixed pitch ratio
 * (forward, octave, fifth or reverse), so its read point drifts relative to the write head; start offsets keep
 * every read behind the write head. Repeats feeds the wet back into the buffer, Space runs the wet through a
 * stereo allpass diffuser, Filter tilts the wet from dark to bright. Hold (freeze) stops writing: the buffer loops. */
#define MG_GRAINS 8
#define MG_DIFF 4
typedef struct {
  float d0, step;      /* start delay (samples behind the write head), delay change per sample (1 - ratio) */
  int len, t;          /* grain length / age in samples (t >= len: idle) */
  float gl, gr;        /* pan gains */
} mg_grain;
typedef struct {
  hb_dly buf;
  hb_dly df[2][MG_DIFF];
  int dl[2][MG_DIFF];
  mg_grain g[MG_GRAINS];
  hb_rng rng;
  int until;           /* samples until the next grain spawn */
  int arp;             /* arpeggio step (Glitch Arp) */
  float fb[2];
  hb_op flp[2], fhp[2];
  hb_dc dc[2];
  hb_smooth mx, rp, sp;
} mg_st;
static inline void mg_layout(hb_arena *a, float sr, mg_st **out) {
  mg_st *s = (mg_st *)hb_arena_take(a, sizeof(mg_st));
  int len = hb_secs(sr, 3.0f);
  float *b = hb_arena_floats(a, len);
  static const float ms[2][MG_DIFF] = {{7.3f, 11.9f, 17.1f, 23.3f}, {8.9f, 13.1f, 19.7f, 25.9f}};
  float *db[2][MG_DIFF];
  int dlen[2][MG_DIFF];
  for (int c = 0; c < 2; c++)
    for (int k = 0; k < MG_DIFF; k++) { dlen[c][k] = hb_secs(sr, ms[c][k] * 0.001f); db[c][k] = hb_arena_floats(a, dlen[c][k]); }
  if (s) {
    hb_dly_attach(&s->buf, b, len);
    for (int c = 0; c < 2; c++)
      for (int k = 0; k < MG_DIFF; k++) { hb_dly_attach(&s->df[c][k], db[c][k], dlen[c][k]); s->dl[c][k] = hb_clampi((int)(ms[c][k] * 0.001f * sr), 1, dlen[c][k] - 2); }
  }
  *out = s;
}
static inline size_t mg_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; mg_st *s; mg_layout(&a, sr, &s); return a.used; }
static inline void mg_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, mg_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; mg_st *s; mg_layout(&a, sr, &s);
  for (int k = 0; k < MG_GRAINS; k++) s->g[k].t = s->g[k].len = 0;
  s->rng.s = 0x6D6963u;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->rp, 20.0f, sr); hb_smooth_set(&s->sp, 20.0f, sr);
}
static inline float mg_u01(hb_rng *r) { return 0.5f + 0.5f * hb_rng_f(r); }
static inline void mg_spawn(mg_st *s, const hb_pctx *c, int e, float act) {
  int slot = -1;
  for (int k = 0; k < MG_GRAINS; k++) if (s->g[k].t >= s->g[k].len) { slot = k; break; }
  if (slot < 0) return;
  mg_grain *g = &s->g[slot];
  float sr = c->sr, u = mg_u01(&s->rng), v = mg_u01(&s->rng), w = mg_u01(&s->rng);
  float len_s, ratio, scatter;
  switch (e) {
    default:
    case 0: { /* Mosaic Clouds: unison + octave up/down fragments, medium grains, wide scatter */
      static const float r0[6] = {1.0f, 1.0f, 2.0f, 0.5f, 1.0f, 2.0f};
      ratio = r0[(int)(u * 5.999f)];
      len_s = 0.08f + 0.18f * v * (1.2f - 0.6f * act);
      scatter = 0.05f + 1.2f * w * act;
    } break;
    case 1: { /* Glitch Arp: short rhythmic grains stepping through a 1-5-8-5 arpeggio */
      static const float ar[4] = {1.0f, 1.4983f, 2.0f, 1.4983f};
      ratio = ar[s->arp & 3]; s->arp++;
      len_s = 0.045f + 0.05f * v;
      scatter = 0.02f + 0.25f * w * act;
    } break;
    case 2: /* Reverse Swell: long backwards grains with slow attack */
      ratio = u < 0.75f ? -1.0f : -0.5f;
      len_s = 0.3f + 0.35f * v;
      scatter = 0.01f + 0.4f * w * act;
      break;
    case 3: { /* Freeze Drone: long overlapping grains, sub/unison/fifth/octave */
      static const float r3[4] = {0.5f, 1.0f, 1.4983f, 2.0f};
      ratio = r3[(int)(u * 3.999f)];
      len_s = 0.5f + 0.6f * v;
      scatter = 0.1f + 1.0f * w;
    } break;
  }
  int len = hb_clampi((int)(len_s * sr), 64, s->buf.len / 3);
  float step = 1.0f - ratio;  /* delay grows by `step` every sample */
  float d0 = 4.0f + scatter * sr;
  if (step < 0.0f) d0 += -step * (float)len;            /* faster than real time: start far enough back */
  float dmax = (float)(s->buf.len - 8);
  if (d0 + (step > 0.0f ? step * (float)len : 0.0f) > dmax) d0 = dmax - (step > 0.0f ? step * (float)len : 0.0f);
  if (d0 < 4.0f) d0 = 4.0f;
  g->d0 = d0; g->step = step; g->len = len; g->t = 0;
  float sp = hb_clampf(c->spread, 0.0f, 1.0f);
  float pan = 0.5f + (mg_u01(&s->rng) - 0.5f) * (0.4f + 1.2f * sp); /* 0..1 */
  pan = hb_clampf(pan, 0.0f, 1.0f);
  g->gl = sqrtf(1.0f - pan) * 1.4142f * 0.5f; g->gr = sqrtf(pan) * 1.4142f * 0.5f;
}
static inline void mg_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  mg_st *s = (mg_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float act = hb_clampf(c->k[0], 0.0f, 1.0f);
  /* spawn interval: Activity sets density; Glitch Arp locks to host tempo sixteenths (or eighths at low Activity) */
  float base_s;
  if (e == 1) { float beat = 60.0f / (c->bpm > 20.0f ? c->bpm : 120.0f); base_s = hb_sync_seconds(c, act > 0.5f ? beat * 0.25f : beat * 0.5f); }
  else if (e == 3) base_s = 0.35f - 0.22f * act;
  else if (e == 2) base_s = 0.28f - 0.16f * act;
  else base_s = 0.16f - 0.12f * act;
  int interval = hb_clampi((int)(base_s * c->sr), 32, (int)(2.0f * c->sr));
  static const float fb_eng[4] = {0.0f, 0.0f, 0.1f, 0.35f};
  float rep_t = c->hold ? 0.0f : hb_clampf(fb_eng[e] + 0.85f * c->k[1], 0.0f, 0.92f);
  float space_t = c->k[2];
  float mix_t = 2.0f * c->k[4];
  /* gain normalisation for the expected grain overlap */
  static const float ov_len[4] = {0.17f, 0.07f, 0.47f, 0.8f};
  float overlap = hb_clampf(ov_len[e] / base_s, 1.0f, (float)MG_GRAINS);
  float norm = 1.0f / sqrtf(overlap);
  if (c->dirty) {
    float f = c->k[3];
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->flp[ch], hb_expmap(f, 900.0f, 16000.0f), c->sr);
      hb_op_set(&s->fhp[ch], hb_expmap(f, 30.0f, 600.0f), c->sr);
    }
  }
  for (int i = 0; i < n; i++) {
    float mx = hb_smooth_run(&s->mx, mix_t), rp = hb_smooth_run(&s->rp, rep_t), spc = hb_smooth_run(&s->sp, space_t);
    if (--s->until <= 0) { mg_spawn(s, c, e, act); s->until = interval; }
    float wl = 0.0f, wr = 0.0f;
    for (int k = 0; k < MG_GRAINS; k++) {
      mg_grain *g = &s->g[k];
      if (g->t >= g->len) continue;
      float ph = (float)g->t / (float)g->len;
      float win;
      if (e == 2) { float a = ph < 0.8f ? ph / 0.8f : (1.0f - ph) / 0.2f; win = a * a * (3.0f - 2.0f * a); } /* swell */
      else { float h = hb_fsin01(ph * 0.5f); win = h * h; }
      float x = hb_dly_read_lin(&s->buf, g->d0 + g->step * (float)g->t) * win;
      wl += x * g->gl; wr += x * g->gr;
      g->t++;
    }
    wl *= norm; wr *= norm;
    /* write the capture buffer: input + regenerated wet (soft-limited); frozen while Hold is on */
    float in = 0.5f * (L[i] + R[i]);
    if (!c->hold) hb_dly_write(&s->buf, hb_undenorm(hb_tanh(in + rp * 0.5f * (s->fb[0] + s->fb[1]))));
    /* Space: stereo allpass diffusion blended in */
    float yl = wl, yr = wr;
    if (spc > 1e-4f) {
      float dl_ = wl, dr_ = wr;
      for (int k = 0; k < MG_DIFF; k++) { dl_ = hb_ap_run(&s->df[0][k], s->dl[0][k], 0.6f, dl_); dr_ = hb_ap_run(&s->df[1][k], s->dl[1][k], 0.6f, dr_); }
      yl += spc * (dl_ - wl); yr += spc * (dr_ - wr);
    }
    /* Filter: dark <-> thin tilt of the wet */
    yl = hb_op_lp(&s->flp[0], yl); yr = hb_op_lp(&s->flp[1], yr);
    yl = hb_op_hp(&s->fhp[0], yl); yr = hb_op_hp(&s->fhp[1], yr);
    s->fb[0] = hb_undenorm(yl); s->fb[1] = hb_undenorm(yr);
    L[i] = hb_dc_run(&s->dc[0], yl) * mx;
    R[i] = hb_dc_run(&s->dc[1], yr) * mx;
  }
}

/* ============================ Arcade Crush 8-Bit (Ottobit Jr / Bitmap) ============================
 * Sample-rate reduction (zero-order hold on a phase accumulator) + bit-depth quantisation, then a resonant
 * low-pass. Ring-Mod Synth multiplies by a square carrier; Stutter Gate chops on the host-tempo grid;
 * Atari Fuzz squares the signal into a 1-bit voice (with envelope) before the crusher. */
typedef struct {
  float hold[2], ph, gph, cph;
  hb_svf f[2];
  hb_op in_lp[2];
  hb_env env;
  hb_dc dc[2];
  float levels, fr, rmhz, gate_hz;
  hb_smooth mx, gg;
} ac8_st;
static inline size_t ac8_need(float sr) { (void)sr; return sizeof(ac8_st); }
static inline void ac8_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(ac8_st));
  ac8_st *s = (ac8_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_env_set(&s->env, 1.0f, 60.0f, sr);
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->gg, 1.5f, sr);
}
static inline void ac8_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ac8_st *s = (ac8_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    /* Sample: 1 -> full rate, 0 -> 600 Hz; Bits: 1 -> 16 bit, 0 -> 2 bit (Atari: 1-bit style bias toward 3..6) */
    float rs = c->k[0];
    s->fr = hb_expmap(rs, 600.0f, c->sr);
    float bits = 2.0f + 14.0f * c->k[1] * c->k[1];
    if (e == 3) bits = 2.0f + 6.0f * c->k[1];
    s->levels = powf(2.0f, bits - 1.0f);
    s->rmhz = hb_expmap(rs, 40.0f, 2400.0f);
    for (int ch = 0; ch < 2; ch++) {
      hb_svf_set(&s->f[ch], hb_expmap(c->k[2], 400.0f, 0.45f * c->sr > 18000.0f ? 18000.0f : 0.45f * c->sr), 0.9f, c->sr);
      hb_op_set(&s->in_lp[ch], 0.45f * s->fr > 200.0f ? 0.45f * s->fr : 200.0f, c->sr);
    }
  }
  /* Stutter Gate: host-tempo chop, Sample knob picks 1/4 .. 1/32 (or the Tempo Sync division) */
  float beat = 60.0f / (c->bpm > 20.0f ? c->bpm : 120.0f);
  static const float divs[6] = {1.0f, 0.5f, 1.0f / 3.0f, 0.25f, 1.0f / 6.0f, 0.125f};
  float gsec = hb_sync_seconds(c, beat * divs[hb_clampi((int)(c->k[0] * 5.999f), 0, 5)]);
  float ghz = 1.0f / (gsec > 1e-3f ? gsec : 1e-3f);
  float mix_t = c->k[3];
  float step = s->fr * c->isr;
  for (int i = 0; i < n; i++) {
    float mx = hb_smooth_run(&s->mx, mix_t);
    float in[2] = {L[i], R[i]};
    float envv = hb_env_run(&s->env, 0.5f * (fabsf(in[0]) + fabsf(in[1])));
    s->ph += step;
    int take = s->ph >= 1.0f;
    if (take) s->ph -= floorf(s->ph);
    float car = 1.0f, gate = 1.0f;
    if (e == 1) { s->cph = hb_phase_adv(s->cph, s->rmhz, c->isr); car = s->cph < 0.5f ? 1.0f : -1.0f; }
    if (e == 2) { s->gph = hb_phase_adv(s->gph, ghz, c->isr); gate = hb_smooth_run(&s->gg, s->gph < 0.5f ? 1.0f : 0.0f); }
    for (int ch = 0; ch < 2; ch++) {
      float x = in[ch];
      if (e == 3) x = (x >= 0.0f ? 1.0f : -1.0f) * envv * 1.6f + 0.25f * x; /* square-up fuzz with the pick envelope */
      x = hb_op_lp(&s->in_lp[ch], x);                                      /* soft anti-alias "chip DAC" */
      if (take) s->hold[ch] = floorf(hb_clampf(x, -1.0f, 1.0f) * s->levels + 0.5f) / s->levels;
      float y = s->hold[ch] * car;
      float lp, bp, hp;
      hb_svf_tick(&s->f[ch], y, &lp, &bp, &hp);
      y = lp * gate;
      float o = in[ch] + (y - in[ch]) * mx;
      (ch ? R : L)[i] = hb_dc_run(&s->dc[ch], o);
    }
  }
}

/* ============================ Dimension Studio Rack (Dimension D / H3000 MicroPitch) ============================
 * Undelayed dry + stereo wet voices mixed in: MicroPitch = two granular pitch voices +- cents with short pre-delays;
 * Dimension = BBD chorus pair with anti-phase LFOs (4-button depth on the Detune knob); Haas = a short-delayed
 * opposite-side copy; Mono-Safe Wide = mid/side micro-pitch width whose mono sum is exactly the dry signal. */
typedef struct {
  hb_dly d[2];
  hb_grain gr[2];
  hb_op tlp[2], shp;
  hb_dc dc[2];
  float ph;
  hb_smooth mx, dt, sp, hz;
} dr_st;
static inline void dr_layout(hb_arena *a, float sr, dr_st **out) {
  dr_st *s = (dr_st *)hb_arena_take(a, sizeof(dr_st));
  int len = hb_secs(sr, 0.08f);
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t dr_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; dr_st *s; dr_layout(&a, sr, &s); return a.used; }
static inline void dr_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, dr_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; dr_st *s; dr_layout(&a, sr, &s);
  hb_grain_set(&s->gr[0], 0.03f * sr); hb_grain_set(&s->gr[1], 0.03f * sr);
  s->gr[1].ph = 0.37f;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_op_set(&s->shp, 180.0f, sr);
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->dt, 20.0f, sr); hb_smooth_set(&s->sp, 20.0f, sr); hb_smooth_set(&s->hz, 20.0f, sr);
}
static inline void dr_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  dr_st *s = (dr_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) for (int ch = 0; ch < 2; ch++) hb_op_set(&s->tlp[ch], hb_expmap(c->k[2], 2000.0f, 18000.0f), c->sr);
  float cents_t = 2.0f + 22.0f * c->k[0];                 /* MicroPitch: +-2..24 cents (+-9 c at 0.32) */
  float spread_t = c->k[1];
  float mix_t = c->k[3];
  /* Dimension: 4 "buttons" from the Detune knob: depth + rate */
  int btn = hb_clampi((int)(c->k[0] * 3.999f), 0, 3);
  static const float dd_depth[4] = {0.0006f, 0.0011f, 0.0017f, 0.0026f}, dd_rate[4] = {0.25f, 0.38f, 0.5f, 0.65f};
  float sr = c->sr;
  for (int i = 0; i < n; i++) {
    float mx = hb_smooth_run(&s->mx, mix_t), ct = hb_smooth_run(&s->dt, cents_t), sp = hb_smooth_run(&s->sp, spread_t);
    float x[2] = {L[i], R[i]};
    hb_dly_write(&s->d[0], x[0]); hb_dly_write(&s->d[1], x[1]);
    float wl, wr;
    switch (e) {
      default:
      case 0: { /* MicroPitch: L up / R down, each voice read from the opposite input (granular, 30 ms window) */
        float up = powf(2.0f, ct / 1200.0f), dn = 1.0f / up;
        float a = hb_grain_run(&s->gr[0], &s->d[1], up), b = hb_grain_run(&s->gr[1], &s->d[0], dn);
        wl = a; wr = b;
      } break;
      case 1: { /* Dimension: anti-phase BBD pair, each side gets the other side's (inverted) voice too */
        float rate = hb_smooth_run(&s->hz, dd_rate[btn]);
        s->ph = hb_phase_adv(s->ph, rate, c->isr);
        float lfo = hb_tri01(s->ph);
        float base = 0.0045f * sr, dep = dd_depth[btn] * sr;
        float a = hb_dly_read_lin(&s->d[0], base + dep * lfo), b = hb_dly_read_lin(&s->d[1], base - dep * lfo);
        wl = a - 0.35f * b; wr = b - 0.35f * a;
      } break;
      case 2: { /* Haas: each side hears a short-delayed copy of the other; Detune sets the 4..30 ms gap */
        float del = (0.004f + 0.026f * c->k[0]) * sr;
        wl = hb_dly_read_lin(&s->d[1], del * 0.6f); wr = hb_dly_read_lin(&s->d[0], del);
      } break;
      case 3: { /* Mono-Safe Wide: side = HP'd difference of two micro-pitch voices; L = dry + S, R = dry - S */
        float up = powf(2.0f, ct / 1200.0f);
        float a = hb_grain_run(&s->gr[0], &s->d[0], up), b = hb_grain_run(&s->gr[1], &s->d[1], 1.0f / up);
        float side = hb_op_hp(&s->shp, 0.5f * (a - b)) * (0.8f + 1.6f * sp);
        side = hb_op_lp(&s->tlp[0], side);
        float o0 = x[0] + mx * 1.2f * side, o1 = x[1] - mx * 1.2f * side;
        L[i] = o0; R[i] = o1;
        continue;
      }
    }
    wl = hb_op_lp(&s->tlp[0], wl); wr = hb_op_lp(&s->tlp[1], wr);
    /* Spread: stereo width of the wet (0 = both voices centered, 1 = hard L/R) */
    float wm = 0.5f * (wl + wr), ws = 0.5f * (wl - wr) * (0.2f + 1.6f * sp);
    wl = wm + ws; wr = wm - ws;
    float g = e == 2 ? 0.8f : 0.7f;
    L[i] = hb_dc_run(&s->dc[0], x[0] * (1.0f - 0.3f * mx) + g * mx * wl);
    R[i] = hb_dc_run(&s->dc[1], x[1] * (1.0f - 0.3f * mx) + g * mx * wr);
  }
}

#endif /* HB_PEDALS_BOUTIQUE_H */
