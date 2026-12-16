/*
 * HypnoBoard — Iteration 3: iconic pedals.
 *   Smiley Fuzz '69 (fuzz_face), Blue Driver BD-20 (blues_driver), Psyche Vibe '69 (uni_vibe),
 *   Whammy Shift (pitch_wham), Surf Tank '63 (spring_tank), Leslie Spin 122 (rotary_cab),
 *   Acoustic Body AC-3 (acoustic_sim).
 *
 * All zero-lookahead: the direct sound is never delayed. Only the pitch shifter (a granular delay read, as in
 * every real-time whammy), the spring tank (additive wet return) and the rotary horn/drum Doppler (a ~1 ms
 * modulated path) involve delay lines. Per-sample state everywhere, so output is block-size invariant.
 */
#ifndef HB_PEDALS_ICONIC_H
#define HB_PEDALS_ICONIC_H

#include "hb_params.h"
#include "hb_pedals_drive.h"

/* ============================ Smiley Fuzz '69 (two-transistor fuzz) ============================ */
typedef struct { float bias, sat, oct; int kind; } ff_shp;
static inline float ff_shaper(float x, const void *arg) {
  const ff_shp *a = (const ff_shp *)arg;
  if (a->oct > 0.0f) x = x + a->oct * (1.6f * fabsf(x) - x); /* full-wave rectifier stage (octave up) */
  float y = hb_shape(a->kind, x + a->bias) - hb_shape(a->kind, a->bias);
  return a->sat * y;
}
typedef struct {
  hb_op in_hp[2], tone[2], load[2];
  hb_dc dc[2];
  hb_os os[2];
  hb_env env;
  ff_shp sh;
  float G, out, clean_p, thr;
  hb_smooth og, gs;
} ff_st;
static inline size_t ff_need(float sr) { (void)sr; return sizeof(ff_st); }
static inline void ff_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(ff_st));
  ff_st *s = (ff_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_env_set(&s->env, 3.0f, 90.0f, sr);
  hb_smooth_set(&s->og, 5.0f, sr); hb_smooth_set(&s->gs, 5.0f, sr);
}
static inline void ff_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ff_st *s = (ff_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    float fz = c->k[1], bias = c->k[2];
    static const float glo[4] = {4.0f, 8.0f, 5.0f, 4.0f}, ghi[4] = {180.0f, 600.0f, 260.0f, 220.0f};
    static const float tone_fc[4] = {5200.0f, 7000.0f, 6000.0f, 6500.0f}, hp_fc[4] = {90.0f, 140.0f, 120.0f, 80.0f};
    static const float cleanup[4] = {0.25f, 0.15f, 0.2f, 0.8f}, norm[4] = {0.9f, 0.88f, 3.6f, 0.89f};
    s->G = hb_expmap(fz, glo[e], ghi[e]);
    s->sh.kind = e == 1 ? HB_SH_HARD : HB_SH_GERM;
    /* Bias: 0.5 = sweet spot; low = starved, gated sputter (strong offset); high = smoother, compressed */
    s->sh.bias = (0.5f - bias) * (e == 1 ? 0.9f : 1.3f);
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag);
    s->sh.sat = 0.45f * h;
    s->sh.oct = e == 2 ? 0.85f : 0.0f;
    s->clean_p = cleanup[e];
    s->thr = 0.12f;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], hp_fc[e], c->sr);
      hb_op_set(&s->tone[ch], tone_fc[e], c->sr);
      hb_op_set(&s->load[ch], e == 3 ? 9000.0f : 5500.0f, c->sr); /* pickup loading by the low input impedance */
    }
    s->out = hb_level_gain(c->k[0]) * norm[e] / (0.45f * h);
  }
  for (int i = 0; i < n; i++) {
    /* guitar-volume cleanup: gain follows the input level (roll the guitar back and it cleans up) */
    float env = hb_env_run(&s->env, 0.5f * (fabsf(L[i]) + fabsf(R[i])));
    float lv = hb_clampf(env / s->thr, 0.02f, 1.0f);
    float g = hb_smooth_run(&s->gs, s->G * powf(lv, s->clean_p));
    float og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_lp(&s->load[ch], hb_op_hp(&s->in_hp[ch], *io[ch]));
      float y = hb_os_run(&s->os[ch], c->os, g * x, ff_shaper, &s->sh);
      y = hb_op_lp(&s->tone[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Blue Driver BD-20 (two discrete op-amp gain stages) ============================ */
typedef struct {
  hb_op hp[2], st_lp[2], tlp[2], thp[2];
  hb_bq mid[2];
  hb_dc dc[2];
  hb_os os[2][2];
  hb_shp_arg sh1, sh2;
  float g1, g2, clean, tone, out;
  int use_mid;
  hb_smooth og;
} bd_st;
static inline size_t bd_need(float sr) { (void)sr; return sizeof(bd_st); }
static inline void bd_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(bd_st));
  bd_st *s = (bd_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->og, 5.0f, sr);
}
static inline void bd_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  bd_st *s = (bd_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    float gain = c->k[2];
    static const float hp[4] = {110.0f, 45.0f, 160.0f, 90.0f}, g1hi[4] = {30.0f, 26.0f, 14.0f, 60.0f}, g2hi[4] = {10.0f, 10.0f, 5.0f, 16.0f};
    static const float nrm[4] = {1.0f, 0.9f, 1.15f, 0.85f};
    s->g1 = hb_expmap(gain, 1.5f, g1hi[e]);
    s->g2 = hb_expmap(gain, 1.2f, g2hi[e]);
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag);
    s->sh1.kind = e == 3 ? HB_SH_MOSFET : HB_SH_ASYM; s->sh1.h = 0.5f * h;
    s->sh2.kind = HB_SH_TANH; s->sh2.h = 0.7f * h;
    s->clean = e == 2 ? 0.45f : 0.12f;
    s->tone = c->k[1];
    s->use_mid = e == 2 || e == 1;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->hp[ch], hp[e], c->sr);
      hb_op_set(&s->st_lp[ch], e == 3 ? 7500.0f : 9500.0f, c->sr);
      hb_op_set(&s->tlp[ch], 1100.0f, c->sr);
      hb_op_set(&s->thp[ch], 1100.0f, c->sr);
      hb_bq_set(&s->mid[ch], HB_BQ_PEAK, e == 2 ? 900.0f : 200.0f, 0.8f, e == 2 ? 3.0f : 3.5f, c->sr);
    }
    s->out = hb_level_gain(c->k[0]) * nrm[e] / (0.7f * h);
  }
  float tl = 1.0f - 0.6f * s->tone, th = 0.3f + 1.4f * s->tone;
  for (int i = 0; i < n; i++) {
    float og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->hp[ch], *io[ch]);
      float y = hb_os_run(&s->os[0][ch], c->os, s->g1 * x, hb_drive_shaper, &s->sh1);
      y = hb_op_lp(&s->st_lp[ch], y + s->clean * x);
      y = hb_os_run(&s->os[1][ch], c->os, s->g2 * y, hb_drive_shaper, &s->sh2);
      /* BD-style tone: passive low-pass / high-pass blend */
      float lo = hb_op_lp(&s->tlp[ch], y), hi = y - hb_op_lp(&s->thp[ch], y);
      y = tl * lo + th * hi;
      if (s->use_mid) y = hb_bq_run(&s->mid[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Psyche Vibe '69 (4-stage photocell phase shifter) ============================ */
typedef struct {
  hb_ap1 ap[2][4];
  hb_op lamp, cell;
  hb_dc dc[2];
  float ph, base[4];
  hb_smooth rate, vol;
} uv_st;
static inline size_t uv_need(float sr) { (void)sr; return sizeof(uv_st); }
static inline void uv_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(uv_st));
  uv_st *s = (uv_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->rate, 30.0f, sr); hb_smooth_set(&s->vol, 5.0f, sr);
  /* the four stages use mismatched capacitors: staggered break frequencies */
  s->base[0] = 70.0f; s->base[1] = 190.0f; s->base[2] = 560.0f; s->base[3] = 1700.0f;
}
static inline void uv_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  uv_st *s = (uv_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float hz = hb_expmap(c->k[0], 0.4f, 11.0f);
  float depth = c->k[1] * (e == 2 ? 7.0f : 4.5f);
  float throb = c->k[3];
  float vol = hb_db2lin(-10.0f + 18.0f * c->k[2]);
  float wet = e == 1 ? 1.0f : 0.7f, dry = e == 1 ? 0.0f : 0.7f;
  float st_off = e == 3 ? 0.25f * (0.5f + c->spread) : 0.0f;
  /* lamp: fast rise, slow fade (deep bulb: slower), photocell lags further */
  hb_op_set(&s->lamp, e == 2 ? 9.0f : 16.0f, c->sr);
  hb_op_set(&s->cell, 40.0f, c->sr);
  for (int i = 0; i < n; i++) {
    float r = hb_smooth_run(&s->rate, hz), vg = hb_smooth_run(&s->vol, vol);
    s->ph = hb_phase_adv(s->ph, r, c->isr);
    float lfo = 0.5f + 0.5f * hb_fsin01(s->ph);
    lfo = lfo * lfo * (1.0f + throb) / (1.0f + throb * lfo); /* asymmetric bulb drive, Throb sharpens the pulse */
    float lamp = hb_op_lp(&s->lamp, lfo);
    float light = hb_op_lp(&s->cell, lamp);
    float am = 1.0f - 0.22f * throb * (1.0f - light);  /* lamp bleed: the famous throb */
    float in[2] = {L[i], R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float lch = light;
      if (st_off > 0.0f && ch == 1) {
        float l2 = 0.5f + 0.5f * hb_fsin01(s->ph + st_off);
        lch = 0.5f * light + 0.5f * l2 * l2;
      }
      float x = in[ch], y = x;
      for (int k = 0; k < 4; k++) {
        float a = hb_ap1_coef(s->base[k] * (1.0f + depth * lch), c->sr);
        y = hb_ap1_run(&s->ap[ch][k], a, y);
      }
      float o = (dry * x + wet * y) * am * vg;
      (ch ? R : L)[i] = hb_dc_run(&s->dc[ch], o);
    }
  }
}

/* ============================ Whammy Shift (granular pitch pedal) ============================ */
typedef struct {
  hb_dly line;
  hb_grain g1, g2;
  hb_op tone[2], hp;
  hb_smooth ped, mixs;
} wh_st;
static inline void wh_layout(hb_arena *a, float sr, wh_st **out) {
  wh_st *s = (wh_st *)hb_arena_take(a, sizeof(wh_st));
  int len = hb_secs(sr, 0.12f);
  float *b = hb_arena_floats(a, len);
  if (s) hb_dly_attach(&s->line, b, len);
  *out = s;
}
static inline size_t wh_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; wh_st *s; wh_layout(&a, sr, &s); return a.used; }
static inline void wh_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, wh_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; wh_st *s; wh_layout(&a, sr, &s);
  hb_grain_set(&s->g1, 0.035f * sr); hb_grain_set(&s->g2, 0.041f * sr);
  s->g2.ph = 0.37f;
  hb_op_set(&s->hp, 40.0f, sr);
  hb_smooth_set(&s->ped, 25.0f, sr); hb_smooth_set(&s->mixs, 5.0f, sr);
}
static inline void wh_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  wh_st *s = (wh_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  static const float semis[4] = {12.0f, -12.0f, 24.0f, 7.0f};
  float cents = 25.0f * c->k[1];
  float mix = c->k[3];
  /* equal-power dry/wet; 5th Harmony keeps the dry note under the harmony */
  float dryl = e == 3 ? 1.0f : sqrtf(1.0f - mix), wetl = e == 3 ? 0.8f * mix : sqrtf(mix);
  if (c->dirty) for (int ch = 0; ch < 2; ch++) hb_op_set(&s->tone[ch], hb_expmap(c->k[2], 1500.0f, 14000.0f), c->sr);
  for (int i = 0; i < n; i++) {
    float p = hb_smooth_run(&s->ped, c->k[0]), m = hb_smooth_run(&s->mixs, wetl);
    float ratio = hb_semis(semis[e] * p);
    float x = 0.5f * (L[i] + R[i]);
    hb_dly_write(&s->line, hb_op_hp(&s->hp, x));
    float v1 = hb_grain_run(&s->g1, &s->line, ratio);
    float v2 = cents > 0.05f ? hb_grain_run(&s->g2, &s->line, ratio * hb_semis(cents * 0.01f)) : v1;
    float det = 0.5f * c->k[1];
    float wl = hb_op_lp(&s->tone[0], v1 + det * (v2 - v1) * 1.0f);
    float wr = hb_op_lp(&s->tone[1], v1 + det * (v2 - v1) * 0.6f);
    L[i] = dryl * L[i] + m * wl;
    R[i] = dryl * R[i] + m * wr;
  }
}

/* ============================ Surf Tank '63 (6G15-style tube-driven spring reverb) ============================ */
#define ST_AP 8
typedef struct {
  hb_dly sp[2][2];
  hb_ap1 disp[2][ST_AP];
  hb_op in_hp, in_lp, fb_lp[2], tone[2];
  hb_dc dc[2];
  float fb[2];
  int d[2][2];
  float a_disp;
  hb_smooth dw, mx;
} st_st;
static inline void st_layout(hb_arena *a, float sr, st_st **out) {
  st_st *s = (st_st *)hb_arena_take(a, sizeof(st_st));
  int len = hb_secs(sr, 0.075f);
  float *b[4];
  for (int k = 0; k < 4; k++) b[k] = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->sp[0][0], b[0], len); hb_dly_attach(&s->sp[0][1], b[1], len); hb_dly_attach(&s->sp[1][0], b[2], len); hb_dly_attach(&s->sp[1][1], b[3], len); }
  *out = s;
}
static inline size_t st_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; st_st *s; st_layout(&a, sr, &s); return a.used; }
static inline void st_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, st_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; st_st *s; st_layout(&a, sr, &s);
  static const float ms[2][2] = {{33.7f, 41.3f}, {37.1f, 46.9f}};
  for (int c = 0; c < 2; c++) for (int k = 0; k < 2; k++) s->d[c][k] = hb_clampi((int)(ms[c][k] * 0.001f * sr), 2, s->sp[c][k].len - 3);
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_op_set(&s->in_hp, 320.0f, sr);
  hb_smooth_set(&s->dw, 10.0f, sr); hb_smooth_set(&s->mx, 10.0f, sr);
}
static inline void st_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  st_st *s = (st_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  static const float decay[4] = {0.72f, 0.62f, 0.68f, 0.84f}, lp[4] = {4200.0f, 3600.0f, 2200.0f, 3000.0f};
  static const float tone_lo[4] = {1500.0f, 1200.0f, 700.0f, 900.0f}, tone_hi[4] = {9000.0f, 7000.0f, 3500.0f, 6000.0f};
  static const float drip_lo[4] = {900.0f, 1400.0f, 1600.0f, 600.0f}, drip_hi[4] = {3500.0f, 3000.0f, 2600.0f, 4500.0f};
  float fbk = c->hold ? 0.97f : decay[e];
  if (c->dirty) {
    hb_op_set(&s->in_lp, 4800.0f, c->sr);
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->fb_lp[ch], lp[e], c->sr);
      hb_op_set(&s->tone[ch], hb_expmap(c->k[2], tone_lo[e], tone_hi[e]), c->sr);
    }
    /* Drip: dispersion of the springs (lower break = more "drip"/chirp) */
    s->a_disp = hb_ap1_coef(hb_expmap(1.0f - c->k[3], drip_lo[e], drip_hi[e]), c->sr);
  }
  float dwell_t = hb_expmap(c->k[0], 0.4f, e == 3 ? 9.0f : 6.0f);
  float mix_t = 1.4f * c->k[1];
  for (int i = 0; i < n; i++) {
    float dw = hb_smooth_run(&s->dw, dwell_t), mx = hb_smooth_run(&s->mx, mix_t);
    float x = hb_op_lp(&s->in_lp, hb_op_hp(&s->in_hp, 0.5f * (L[i] + R[i])));
    float drv = hb_tanh(dw * x) * 0.6f;  /* 6V6 tank driver: Dwell sets how hard the springs are hit */
    float out[2];
    for (int ch = 0; ch < 2; ch++) {
      float y = drv + fbk * s->fb[ch];
      for (int k = 0; k < ST_AP; k++) y = hb_ap1_run(&s->disp[ch][k], s->a_disp, y);
      hb_dly_write(&s->sp[ch][0], hb_undenorm(y));
      hb_dly_write(&s->sp[ch][1], hb_undenorm(-y));
      float r0 = hb_dly_read_i(&s->sp[ch][0], s->d[ch][0]), r1 = hb_dly_read_i(&s->sp[ch][1], s->d[ch][1]);
      float sum = 0.55f * r0 + 0.45f * r1;
      s->fb[ch] = hb_undenorm(hb_op_lp(&s->fb_lp[ch], hb_tanh(sum)));
      out[ch] = hb_dc_run(&s->dc[ch], hb_op_lp(&s->tone[ch], sum)) * mx;
    }
    L[i] = out[0]; R[i] = out[1];
  }
}

/* ============================ Leslie Spin 122 (rotary speaker) ============================ */
typedef struct {
  hb_dly hl, dl;
  hb_bq xlp, xhp;
  hb_op horn_lp[2], body;
  hb_dc dc[2];
  float hph, dph, hrate, drate;
  float hacc, hdec, dacc, ddec;
  hb_smooth mixs, drv;
} rc_st;
static inline void rc_layout(hb_arena *a, float sr, rc_st **out) {
  rc_st *s = (rc_st *)hb_arena_take(a, sizeof(rc_st));
  int len = hb_secs(sr, 0.01f);
  float *b1 = hb_arena_floats(a, len), *b2 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->hl, b1, len); hb_dly_attach(&s->dl, b2, len); }
  *out = s;
}
static inline size_t rc_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; rc_st *s; rc_layout(&a, sr, &s); return a.used; }
static inline void rc_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, rc_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; rc_st *s; rc_layout(&a, sr, &s);
  hb_bq_set(&s->xlp, HB_BQ_LP, 800.0f, 0.5f, 0.0f, sr);
  hb_bq_set(&s->xhp, HB_BQ_HP, 800.0f, 0.5f, 0.0f, sr);
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_op_set(&s->body, 5500.0f, sr);
  /* rotor inertia: the light horn spins up in ~0.8 s, the heavy drum takes ~4 s */
  s->hacc = 1.0f - expf(-1.0f / (0.35f * sr)); s->hdec = 1.0f - expf(-1.0f / (0.6f * sr));
  s->dacc = 1.0f - expf(-1.0f / (1.6f * sr));  s->ddec = 1.0f - expf(-1.0f / (2.2f * sr));
  s->hph = 0.0f; s->dph = 0.3f;
  s->hrate = -1.0f;
  hb_smooth_set(&s->mixs, 5.0f, sr); hb_smooth_set(&s->drv, 5.0f, sr);
}
static inline void rc_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  rc_st *s = (rc_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sp = c->k[0];
  /* Speed: below half = Chorale (slow), above = Tremolo (fast); fine-tunes within each; Brake Stop stops the rotors on slow */
  float fast = sp >= 0.5f, t = fast ? (sp - 0.5f) * 2.0f : sp * 2.0f;
  float h_t = fast ? 5.8f + 1.4f * t : 0.6f + 0.5f * t, d_t = fast ? 5.2f + 1.2f * t : 0.55f + 0.4f * t;
  if (e == 3 && !fast) { h_t = 0.0f; d_t = 0.0f; }
  if (s->hrate < 0.0f) { s->hrate = h_t; s->drate = d_t; }
  float horn_bal = c->k[1];
  float drive = hb_expmap(c->k[2], 0.5f, e == 1 ? 12.0f : 6.0f);
  float dist = c->k[3];
  float am_h = 0.55f - 0.35f * dist, am_d = 0.35f - 0.2f * dist;     /* closer mics hear more amplitude swing */
  float dop = (0.00028f + 0.00012f * (1.0f - dist)) * c->sr;         /* horn path-length swing (samples) */
  float spread = e == 2 ? 0.5f : 0.25f + 0.25f * c->spread;          /* mic angle between the L and R mics */
  float hg = 2.0f * horn_bal, dg = 2.0f * (1.0f - horn_bal);
  if (c->dirty) for (int ch = 0; ch < 2; ch++) hb_op_set(&s->horn_lp[ch], e == 1 ? 6000.0f : 8000.0f, c->sr);
  float tube_norm = 1.0f / hb_tanh(drive * 0.5f) * 0.5f;
  for (int i = 0; i < n; i++) {
    s->hrate += (h_t > s->hrate ? s->hacc : s->hdec) * (h_t - s->hrate);
    s->drate += (d_t > s->drate ? s->dacc : s->ddec) * (d_t - s->drate);
    s->hph = hb_phase_adv(s->hph, s->hrate, c->isr);
    s->dph = hb_phase_adv(s->dph, s->drate, c->isr);
    float m = hb_smooth_run(&s->mixs, c->k[4]), dg2 = hb_smooth_run(&s->drv, drive);
    float x = 0.5f * (L[i] + R[i]);
    float pre = hb_tanh(dg2 * x) * tube_norm;  /* 122 tube amp */
    float lo = hb_bq_run(&s->xlp, pre), hi = hb_bq_run(&s->xhp, pre);
    hb_dly_write(&s->hl, hi);
    hb_dly_write(&s->dl, lo);
    float y[2];
    for (int ch = 0; ch < 2; ch++) {
      float off = ch ? spread : 0.0f;
      float hs = hb_fsin01(s->hph + off), hc = hb_fsin01(s->hph + off + 0.25f);
      float ds = hb_fsin01(s->dph + off);
      float h = hb_dly_read(&s->hl, 2.0f + dop * (1.0f + hs)) * (1.0f - am_h * (0.5f + 0.5f * hc));
      h = hb_op_lp(&s->horn_lp[ch], h);
      float d = hb_dly_read(&s->dl, 2.0f + 0.25f * dop * (1.0f + ds)) * (1.0f - am_d * (0.5f + 0.5f * ds));
      y[ch] = hb_dc_run(&s->dc[ch], hg * h + dg * d);
    }
    L[i] = L[i] + m * (y[0] - L[i]);
    R[i] = R[i] + m * (y[1] - R[i]);
  }
}

/* ============================ Acoustic Body AC-3 (electric -> acoustic body resonator) ============================ */
#define AC_RES 6
typedef struct { float f[AC_RES], q[AC_RES], g[AC_RES]; float top_fc, piezo; } ac_body;
static const ac_body ac_bodies[4] = {
  /* Dreadnought: big air resonance ~100 Hz, strong low-mid body */
  {{98.0f, 196.0f, 245.0f, 410.0f, 1150.0f, 2600.0f}, {6.0f, 8.0f, 7.0f, 5.0f, 3.0f, 2.5f}, {1.0f, 0.55f, 0.6f, 0.3f, 0.25f, 0.2f}, 4500.0f, 0.0f},
  /* Jumbo: deeper, rounder, more sustain */
  {{88.0f, 176.0f, 220.0f, 380.0f, 900.0f, 2200.0f}, {7.0f, 9.0f, 8.0f, 5.0f, 3.0f, 2.0f}, {1.1f, 0.7f, 0.6f, 0.35f, 0.2f, 0.15f}, 3800.0f, 0.0f},
  /* Parlour: small box, higher air resonance, mid-forward */
  {{135.0f, 260.0f, 330.0f, 560.0f, 1400.0f, 3100.0f}, {5.0f, 7.0f, 6.0f, 4.0f, 3.0f, 2.5f}, {0.7f, 0.6f, 0.65f, 0.45f, 0.35f, 0.25f}, 5200.0f, 0.0f},
  /* Piezo Sparkle: under-saddle pickup: tight body, quacky upper mids, bright top */
  {{110.0f, 220.0f, 300.0f, 700.0f, 2400.0f, 5200.0f}, {4.0f, 5.0f, 5.0f, 3.0f, 2.0f, 1.5f}, {0.4f, 0.3f, 0.3f, 0.35f, 0.4f, 0.45f}, 7000.0f, 1.0f}
};
typedef struct {
  hb_bq res[2][AC_RES], top[2], mag[2], hp[2];
  hb_dly rv[2];
  hb_op rv_lp[2];
  hb_dc dc[2];
  int rd[2][3];
  float rg, body, out, rfb[2], res_g[AC_RES];
  hb_smooth og, rgs;
} ac_st;
static inline void ac_layout(hb_arena *a, float sr, ac_st **out) {
  ac_st *s = (ac_st *)hb_arena_take(a, sizeof(ac_st));
  int len = hb_secs(sr, 0.06f);
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->rv[0], b0, len); hb_dly_attach(&s->rv[1], b1, len); }
  *out = s;
}
static inline size_t ac_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; ac_st *s; ac_layout(&a, sr, &s); return a.used; }
static inline void ac_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, ac_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; ac_st *s; ac_layout(&a, sr, &s);
  static const float ms[2][3] = {{7.1f, 19.3f, 37.9f}, {9.7f, 23.9f, 43.1f}};
  for (int c = 0; c < 2; c++) for (int t = 0; t < 3; t++) s->rd[c][t] = hb_clampi((int)(ms[c][t] * 0.001f * sr), 1, s->rv[c].len - 2);
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->og, 5.0f, sr); hb_smooth_set(&s->rgs, 10.0f, sr);
}
static inline void ac_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ac_st *s = (ac_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    const ac_body *b = &ac_bodies[e];
    s->body = 0.25f + 1.5f * c->k[0];
    for (int ch = 0; ch < 2; ch++) {
      for (int k = 0; k < AC_RES; k++) hb_bq_set(&s->res[ch][k], HB_BQ_BP, b->f[k], b->q[k], 0.0f, c->sr);
      hb_bq_set(&s->top[ch], HB_BQ_HSHELF, b->top_fc, 0.7f, -6.0f + 16.0f * c->k[1] + 3.0f * b->piezo, c->sr);
      /* undo the magnetic pickup's mid hump so the strings sound "unplugged" */
      hb_bq_set(&s->mag[ch], HB_BQ_PEAK, 1800.0f, 0.8f, -5.0f, c->sr);
      hb_bq_set(&s->hp[ch], HB_BQ_HP, b->f[0] * 0.7f, 0.7f, 0.0f, c->sr);
      hb_op_set(&s->rv_lp[ch], 5000.0f, c->sr);
    }
    for (int k = 0; k < AC_RES; k++) s->res_g[k] = b->g[k];
    s->out = hb_level_gain(c->k[3]) * 1.6f;
  }
  float rg_t = 0.6f * c->k[2];
  for (int i = 0; i < n; i++) {
    float og = hb_smooth_run(&s->og, s->out), rg = hb_smooth_run(&s->rgs, rg_t);
    float *io[2] = {&L[i], &R[i]};
    float dir[2];
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_bq_run(&s->hp[ch], hb_bq_run(&s->mag[ch], *io[ch]));
      float body = 0.0f;
      for (int k = 0; k < AC_RES; k++) body += s->res_g[k] * hb_bq_run(&s->res[ch][k], x);
      dir[ch] = hb_bq_run(&s->top[ch], 0.8f * x + s->body * body);
    }
    /* small-room ambience: early reflections + one damped recirculation, added on top (never delays the direct) */
    float mono = 0.5f * (dir[0] + dir[1]);
    for (int ch = 0; ch < 2; ch++) {
      hb_dly_write(&s->rv[ch], hb_undenorm(mono + 0.45f * s->rfb[ch]));
      float r = 0.5f * hb_dly_read_i(&s->rv[ch], s->rd[ch][0]) + 0.35f * hb_dly_read_i(&s->rv[ch], s->rd[ch][1]) + 0.3f * hb_dly_read_i(&s->rv[ch], s->rd[ch][2]);
      s->rfb[ch] = hb_undenorm(hb_op_lp(&s->rv_lp[ch], hb_dly_read_i(&s->rv[ch], s->rd[ch][2])));
      /* the preamp's finite headroom: transparent at playing level, soft ceiling at +6 dBFS */
      *io[ch] = hb_dc_run(&s->dc[ch], 2.0f * hb_tanh(0.5f * (dir[ch] + rg * r))) * og;
    }
  }
}

#endif /* HB_PEDALS_ICONIC_H */
