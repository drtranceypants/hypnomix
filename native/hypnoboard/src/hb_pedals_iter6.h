/*
 * HypnoBoard — Iteration 6 (v1.5.0): legendary pedals (blocks 54..59).
 *   King of Tone Dual (king_tone), Harmonic Percolator (harm_perc), Slow Gear Swell (slow_gear),
 *   Seek-Wah Step (seek_wah), VB-20 True Vibrato (vb20_vib), SuperEgo Freeze (freeze_pad).
 *   (The Iteration 6 amp blocks — Block Letter 5150, Tweed Champ '57, Brown Eye 100 — and the Cab Studio Dual-IR
 *   power-amp + cab block live in hb_pedals_amp.h.)
 *
 * All zero-lookahead: detectors only look at samples already received, every state advances per sample (block-size
 * invariant), nothing allocates in process(). The vibrato is a pitch modulation, so its (100% wet) output sits on a
 * short modulated delay like every vibrato; the freeze is an additive wet return (the board adds the undelayed dry).
 */
#ifndef HB_PEDALS_ITER6_H
#define HB_PEDALS_ITER6_H

#include "hb_params.h"
#include "hb_pedals_drive.h"

/* output normalization, measured on the test DI at default knobs (unity-gain staging) */
#ifndef KT_NRM0
#define KT_NRM0 1.429f
#define KT_NRM1 0.776f
#define KT_NRM2 0.851f
#define KT_NRM3 0.589f
#endif
#ifndef HP_NRM0
#define HP_NRM0 0.881f
#define HP_NRM1 1.135f
#define HP_NRM2 0.759f
#define HP_NRM3 2.29f
#endif
#ifndef SG_NRM0
#define SG_NRM0 1.74f
#define SG_NRM1 1.84f
#define SG_NRM2 3.16f
#define SG_NRM3 2.24f
#endif
#ifndef SW_NRM0
#define SW_NRM0 2.14f
#define SW_NRM1 3.55f
#define SW_NRM2 0.52f
#define SW_NRM3 0.90f
#endif
#ifndef FZ_NRM
#define FZ_NRM 2.5f
#endif

/* Onset detector shared by Slow Gear, VB-20 (Momentary Dip) and SuperEgo: a fast envelope jumping above a slow one
 * (a pick attack), with a refractory time so one note fires once. */
typedef struct { hb_env fast, slow; int hold_n, refr; } hb_onset;
static inline void hb_onset_init(hb_onset *o, float sr) {
  hb_env_set(&o->fast, 0.5f, 25.0f, sr); hb_env_set(&o->slow, 25.0f, 250.0f, sr);
  o->refr = (int)(0.08f * sr); o->hold_n = 0;
}
static inline int hb_onset_run(hb_onset *o, float x, float floor_lin) {
  float f = hb_env_run(&o->fast, x), s = hb_env_run(&o->slow, x);
  if (o->hold_n > 0) { o->hold_n--; return 0; }
  if (f > floor_lin && f > 1.8f * s + 1e-6f) { o->hold_n = o->refr; return 1; }
  return 0;
}

/* ============================ King of Tone Dual (Analogman King of Tone) ============================
 * Two Bluesbreaker-style overdrive channels: an op-amp gain stage whose clipped signal is summed with some of the
 * clean signal (transparent, touch-sensitive), then a treble-shelf Tone. Boost is the second channel: a clean
 * boost in front (Clean Boost / Warm OD / High-Gain Clip) or a second overdrive stage stacked after the first
 * (Dual Stacked, both sides on). */
typedef struct {
  hb_op in_hp[2], st_lp[2][2], out_lp[2];
  hb_bq tone[2];
  hb_dc dc[2];
  hb_os os[2][2];
  hb_shp_arg sa, sb;
  float ga, gb, pre, cln, out;
  hb_smooth sga, sgb, spre, sog;
} kt_st;
static inline size_t kt_need(float sr) { (void)sr; return sizeof(kt_st); }
static inline void kt_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(kt_st));
  kt_st *s = (kt_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->sga, 5.0f, sr); hb_smooth_set(&s->sgb, 5.0f, sr); hb_smooth_set(&s->spre, 5.0f, sr); hb_smooth_set(&s->sog, 5.0f, sr);
}
static inline void kt_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  kt_st *s = (kt_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    static const float glo[4] = {1.0f, 2.0f, 2.0f, 8.0f}, ghi[4] = {4.0f, 40.0f, 25.0f, 220.0f};
    static const int kinds[4] = {HB_SH_TANH, HB_SH_ASYM, HB_SH_ASYM, HB_SH_HARD};
    static const float cln[4] = {0.7f, 0.35f, 0.3f, 0.0f}, inhp[4] = {40.0f, 70.0f, 80.0f, 120.0f};
    static const float nrm[4] = {KT_NRM0, KT_NRM1, KT_NRM2, KT_NRM3};
    float h = hb_voltage_headroom(c->voltage, NULL) * (e == 0 ? 1.6f : 0.7f);
    s->sa.kind = kinds[e]; s->sa.h = h;
    s->sb.kind = HB_SH_ASYM; s->sb.h = h;
    s->ga = hb_expmap(c->k[0], glo[e], ghi[e]);
    s->cln = cln[e];
    if (e == 2) { s->pre = 1.0f; s->gb = hb_expmap(c->k[3], 1.2f, 12.0f); }
    else { s->pre = hb_db2lin(15.0f * c->k[3]); s->gb = 1.0f; }
    float tdb = (c->k[1] - 0.5f) * 18.0f;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], inhp[e], c->sr);
      hb_op_set(&s->st_lp[0][ch], e == 3 ? 6500.0f : 9000.0f, c->sr); hb_op_set(&s->st_lp[1][ch], 7000.0f, c->sr);
      hb_op_set(&s->out_lp[ch], 11000.0f, c->sr);
      hb_bq_set(&s->tone[ch], HB_BQ_HSHELF, 1800.0f, 0.6f, tdb, c->sr);
    }
    s->out = hb_level_gain(c->k[2]) * nrm[e] / h;
  }
  const float rail = 4.0f * s->sa.h, irail = 1.0f / rail;
  for (int i = 0; i < n; i++) {
    float ga = hb_smooth_run(&s->sga, s->ga), gb = hb_smooth_run(&s->sgb, s->gb), pre = hb_smooth_run(&s->spre, s->pre);
    float og = hb_smooth_run(&s->sog, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]) * pre;
      float y = hb_os_run(&s->os[0][ch], c->os, ga * x, hb_drive_shaper, &s->sa) + s->cln * x;
      y = rail * hb_tanh(y * irail); /* op-amp supply rails: the clean blend can't run away on spikes */
      y = hb_op_lp(&s->st_lp[0][ch], y);
      if (e == 2) y = hb_op_lp(&s->st_lp[1][ch], hb_os_run(&s->os[1][ch], c->os, gb * y, hb_drive_shaper, &s->sb));
      y = hb_op_lp(&s->out_lp[ch], hb_bq_run(&s->tone[ch], y));
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Harmonic Percolator (Interfax HP-1) ============================
 * A germanium PNP + silicon NPN pair with a tiny input cap (thin, bass-cut drive) and a bias that sets the
 * even/odd-harmonic balance. Harmonics = gain; Balance = the bias (centre = the stock trim); Tone a top cut;
 * Level the output. Albini Grit: stock, splattery asymmetric. Broadcast 24V: more headroom, mid-forward.
 * Germ Splatter: a starved bias — quiet notes gate and sputter. Clean Preamp: low gain, coloured studio preamp. */
typedef struct {
  hb_op in_hp[2], st_lp[2][2], tone[2];
  hb_bq mid[2];
  hb_dc dc[2];
  hb_os os[2][2];
  hb_shp_arg s1, s2;
  float g, bias, boff1, boff2, out;
  hb_smooth sg, sog;
} hp_st;
static inline size_t hp_need(float sr) { (void)sr; return sizeof(hp_st); }
static inline void hp_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(hp_st));
  hp_st *s = (hp_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->sg, 5.0f, sr); hb_smooth_set(&s->sog, 5.0f, sr);
}
static inline void hp_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  hp_st *s = (hp_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    static const float glo[4] = {5.0f, 2.0f, 8.0f, 1.0f}, ghi[4] = {150.0f, 40.0f, 250.0f, 6.0f};
    static const float inhp[4] = {220.0f, 120.0f, 180.0f, 60.0f}, b0[4] = {0.15f, 0.05f, 0.38f, 0.0f};
    static const float hr[4] = {0.6f, 1.2f, 0.5f, 1.6f}, middb[4] = {0.0f, 3.5f, 0.0f, 1.0f};
    static const float nrm[4] = {HP_NRM0, HP_NRM1, HP_NRM2, HP_NRM3};
    float h = hb_voltage_headroom(c->voltage, NULL) * hr[e];
    s->s1.kind = HB_SH_GERM; s->s1.h = h;
    s->s2.kind = HB_SH_ASYM; s->s2.h = h;
    s->g = sqrtf(hb_expmap(c->k[0], glo[e], ghi[e]));
    s->bias = (b0[e] + (c->k[1] - 0.5f) * 0.5f) * h;
    s->boff1 = hb_drive_shaper(s->bias, &s->s1);
    s->boff2 = hb_drive_shaper(s->bias, &s->s2);
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], inhp[e], c->sr);
      hb_op_set(&s->st_lp[0][ch], 8000.0f, c->sr); hb_op_set(&s->st_lp[1][ch], 7000.0f, c->sr);
      hb_op_set(&s->tone[ch], hb_expmap(c->k[2], 1500.0f, 10000.0f), c->sr);
      hb_bq_set(&s->mid[ch], HB_BQ_PEAK, 1000.0f, 0.7f, middb[e], c->sr);
    }
    s->out = hb_level_gain(c->k[3]) * nrm[e] / h;
  }
  for (int i = 0; i < n; i++) {
    float g = hb_smooth_run(&s->sg, s->g), og = hb_smooth_run(&s->sog, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]) * g;
      x = hb_os_run(&s->os[0][ch], c->os, x + s->bias, hb_drive_shaper, &s->s1) - s->boff1;  /* germanium PNP */
      x = hb_op_lp(&s->st_lp[0][ch], x) * g;
      x = hb_os_run(&s->os[1][ch], c->os, x + s->bias, hb_drive_shaper, &s->s2) - s->boff2;  /* silicon NPN */
      x = hb_op_lp(&s->st_lp[1][ch], x);
      x = hb_op_lp(&s->tone[ch], hb_bq_run(&s->mid[ch], x));
      *io[ch] = hb_dc_run(&s->dc[ch], x) * og;
    }
  }
}

/* ============================ Slow Gear Swell (BOSS SG-1 Slow Gear) ============================
 * An auto-volume swell: each new note starts silent and fades in over Attack (the picking attack disappears, like a
 * bowed violin). Sens sets the trigger threshold; when the note dies below half of it the swell re-arms.
 * Violin Swell: classic S-curve. Ambient Pad: slower, softer top. Reverse Gate: an exponential (reverse-tape)
 * rise that is cut off when it peaks. Bowing String: also re-bows on every new pick attack while notes ring.
 * The expression pedal (MIDI CC#11) sweeps Attack. */
typedef struct {
  hb_onset on;
  hb_env env;
  hb_op lp[2];
  float ph, thr, rate_up, rate_dn, rate_duck, out;
  int armed, duck, done;
  hb_smooth sog;
} sg_st;
static inline size_t sg_need(float sr) { (void)sr; return sizeof(sg_st); }
static inline void sg_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(sg_st));
  sg_st *s = (sg_st *)mem;
  hb_onset_init(&s->on, sr);
  hb_env_set(&s->env, 0.5f, 40.0f, sr);
  hb_smooth_set(&s->sog, 5.0f, sr);
  s->armed = 1;
}
static inline void sg_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  sg_st *s = (sg_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty) {
    static const float amul[4] = {1.0f, 2.5f, 0.8f, 0.6f}, tmul[4] = {1.0f, 0.55f, 1.0f, 0.8f};
    static const float nrm[4] = {SG_NRM0, SG_NRM1, SG_NRM2, SG_NRM3};
    s->thr = hb_db2lin(-22.0f - 40.0f * c->k[0]);
    float att = hb_expmap(c->k[1], 0.03f, 2.5f) * amul[e];
    s->rate_up = 1.0f / (att * sr);
    s->rate_dn = 1.0f / (0.035f * sr);
    s->rate_duck = 1.0f / (0.008f * sr);
    for (int ch = 0; ch < 2; ch++) hb_op_set(&s->lp[ch], hb_expmap(c->k[2], 1500.0f, 14000.0f) * tmul[e], sr);
    s->out = fminf(hb_level_gain(c->k[3]) * nrm[e], 2.8f); /* pure linear gain stage: capped so +24 dB in / +12 trim / +12 out torture stays inside the staging */
  }
  for (int i = 0; i < n; i++) {
    float og = hb_smooth_run(&s->sog, s->out);
    float m = 0.5f * (L[i] + R[i]);
    float ev = hb_env_run(&s->env, m);
    int onset = hb_onset_run(&s->on, m, s->thr);
    if (s->armed && ev > s->thr) { s->armed = 0; s->done = 0; s->duck = s->ph > 0.0f; }      /* new note: (re)start */
    else if (!s->armed && ev < 0.5f * s->thr) { s->armed = 1; s->duck = 0; }                 /* note died: re-arm */
    else if (!s->armed && e >= 2 && onset) { s->duck = 1; s->done = 0; }                     /* Reverse / Bowing: re-bow */
    if (s->armed || s->done) { s->ph -= s->rate_dn; if (s->ph < 0.0f) s->ph = 0.0f; }
    else if (s->duck) { s->ph -= s->rate_duck; if (s->ph <= 0.0f) { s->ph = 0.0f; s->duck = 0; } }
    else {
      s->ph += s->rate_up;
      if (e == 2) { if (s->ph >= 2.0f) { s->ph = 1.0f; s->done = 1; } }  /* Reverse Gate: rise, hold one Attack, cut */
      else if (s->ph >= 1.0f) s->ph = 1.0f;
    }
    float p = s->ph > 1.0f ? 1.0f : s->ph;
    float g = e == 2 ? p * p * p : p * p * (3.0f - 2.0f * p);  /* reverse-tape exponential rise / S-curve */
    g *= og;
    L[i] = hb_op_lp(&s->lp[0], L[i]) * g;
    R[i] = hb_op_lp(&s->lp[1], R[i]) * g;
  }
}

/* ============================ Seek-Wah Step (Z.Vex Seek-Wah) ============================
 * An 8-step sequenced resonant filter: each step holds a cutoff for one step of the clock (Rate, or the Tempo
 * Sync division as the step length), Steps sets how many of the 8 steps loop, Depth the cutoff span, Resonance
 * the peak, Mix the wet blend. 8-Step Funk: a wah bandpass on a syncopated pattern. Tempo Arp: an arpeggio-shaped
 * climb. Acid Step: a squelchy resonant low-pass with accents and a 303-style glide. Random S&H: a new random cutoff
 * on every step. The cutoff glides a few ms between steps, so step changes never click. */
static const float sw_pat[3][8] = {{1.0f, 0.2f, 0.6f, 0.1f, 0.9f, 0.3f, 0.7f, 0.0f},
                                   {0.0f, 0.33f, 0.66f, 1.0f, 0.66f, 0.33f, 0.5f, 0.83f},
                                   {0.8f, 0.1f, 0.4f, 1.0f, 0.2f, 0.6f, 0.05f, 0.9f}};
static const int sw_acc[8] = {1, 0, 0, 1, 0, 1, 0, 1};
typedef struct {
  hb_svf f[2];
  hb_rng rng;
  float ph, pos, val, glide, q, out;
  int step;
  hb_dc dc[2];
  hb_smooth mx, sog, acc;
} sw_st;
static inline size_t sw_need(float sr) { (void)sr; return sizeof(sw_st); }
static inline void sw_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(sw_st));
  sw_st *s = (sw_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->sog, 5.0f, sr); hb_smooth_set(&s->acc, 6.0f, sr);
  s->rng.s = 0x5EEC3A11u;
  s->val = 1.0f; s->pos = 0.5f;
}
static inline void sw_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  sw_st *s = (sw_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  static const float glide_ms[4] = {4.0f, 3.0f, 28.0f, 2.5f}, qmax[4] = {9.0f, 8.0f, 18.0f, 10.0f};
  static const float nrm[4] = {SW_NRM0, SW_NRM1, SW_NRM2, SW_NRM3};
  if (c->dirty) {
    s->glide = 1.0f - expf(-1.0f / (0.001f * glide_ms[e] * sr));
    s->q = hb_expmap(c->k[2], 0.8f, qmax[e]);
    s->out = nrm[e];
  }
  float step_s = hb_sync_seconds(c, 1.0f / hb_expmap(c->k[0], 1.0f, 16.0f));
  float inc = c->isr / hb_clampf(step_s, 0.01f, 4.0f);
  int nsteps = 2 + hb_clampi((int)(c->k[3] * 6.999f), 0, 6);
  float depth = c->k[1], mix_t = c->k[4];
  for (int i = 0; i < n; i++) {
    s->ph += inc;
    if (s->ph >= 1.0f) {
      s->ph -= floorf(s->ph);
      s->step = (s->step + 1) % nsteps;
      s->val = e == 3 ? 0.5f + 0.5f * hb_rng_f(&s->rng) : sw_pat[e][s->step];
    }
    if (s->step >= nsteps) s->step = 0;
    s->pos += s->glide * (s->val - s->pos);
    float acc = hb_smooth_run(&s->acc, (e == 2 && sw_acc[s->step]) ? 1.0f : 0.0f);
    float fc = hb_expmap(0.1f + 0.9f * depth * s->pos + 0.08f * acc, 220.0f, 5200.0f);
    hb_svf_set(&s->f[0], fc, s->q, sr);
    hb_svf_copy_coefs(&s->f[1], &s->f[0]);
    float mx = hb_smooth_run(&s->mx, mix_t), og = hb_smooth_run(&s->sog, s->out);
    float in[2] = {L[i], R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float lp, bp, hp;
      hb_svf_tick(&s->f[ch], in[ch], &lp, &bp, &hp);
      float w;
      if (e == 2) w = hb_tanh((1.4f + 0.8f * acc) * lp);                 /* acid: driven resonant low-pass */
      else if (e == 3) w = lp + 0.5f * bp * s->f[ch].k;                   /* S&H: low-pass with a touch of peak */
      else w = bp * s->f[ch].k * (1.0f + 0.25f * s->q) + 0.15f * lp;      /* wah: resonant bandpass */
      w = hb_dc_run(&s->dc[ch], w) * og;
      (ch ? R : L)[i] = in[ch] + (w - in[ch]) * mx;
    }
  }
}

/* ============================ VB-20 True Vibrato (BOSS VB-2) ============================
 * Pure pitch vibrato: 100% wet through a short modulated delay (no dry, so no chorus). Rate / Depth as on the
 * VB-2, Rise = how long the depth takes to fade in after the pedal is engaged (the VB-2 Rise Time), Damp a BBD-style
 * top cut. Classic Pitch: sine LFO. Shallow Random: smoothed random drift. Tape Warble: slow wow + fast flutter.
 * Momentary Dip: one pitch dip on every new pick attack (whammy-style), steady otherwise. */
#define VB_BUF_S 0.03f
typedef struct {
  hb_dly d[2];
  hb_op damp[2], rlp;
  hb_onset on;
  hb_rng rng;
  float ph, ph2, rnd, rnd_t, rise, rise_inc, dip_ph, dip_inc;
  int dip_on;
  hb_smooth dep, rate;
} vb_st;
static inline void vb_layout(hb_arena *a, float sr, vb_st **out) {
  vb_st *s = (vb_st *)hb_arena_take(a, sizeof(vb_st));
  int len = hb_secs(sr, VB_BUF_S);
  float *b0 = hb_arena_floats(a, len), *b1 = hb_arena_floats(a, len);
  if (s) { hb_dly_attach(&s->d[0], b0, len); hb_dly_attach(&s->d[1], b1, len); }
  *out = s;
}
static inline size_t vb_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; vb_st *s; vb_layout(&a, sr, &s); return a.used; }
static inline void vb_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, vb_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; vb_st *s; vb_layout(&a, sr, &s);
  hb_onset_init(&s->on, sr);
  hb_smooth_set(&s->dep, 30.0f, sr); hb_smooth_set(&s->rate, 30.0f, sr);
  s->rng.s = 0x0B20B20Bu;
  s->ph2 = 0.37f;
}
static inline void vb_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  vb_st *s = (vb_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty) {
    for (int ch = 0; ch < 2; ch++) hb_op_set(&s->damp[ch], hb_expmap(1.0f - c->k[3], 2500.0f, 16000.0f), sr);
    hb_op_set(&s->rlp, hb_expmap(c->k[0], 0.5f, 12.0f) * 0.7f, sr);
    s->rise_inc = 1.0f / (hb_expmap(c->k[2], 0.005f, 2.5f) * sr);
  }
  static const float amax_ms[4] = {3.0f, 1.0f, 2.2f, 4.0f};
  float a_t = c->k[1] * amax_ms[e] * 0.001f * sr;            /* modulation amplitude (samples) */
  float rate_t = hb_expmap(c->k[0], 0.5f, 12.0f);
  float base = 0.0015f * sr;                                  /* minimum delay: 1.5 ms */
  float maxd = (float)(s->d[0].len - 4);
  for (int i = 0; i < n; i++) {
    float A = hb_smooth_run(&s->dep, a_t), hz = hb_smooth_run(&s->rate, rate_t);
    s->rise += s->rise_inc; if (s->rise > 1.0f) s->rise = 1.0f;
    float u;                                                  /* modulation 0..1 */
    float m = 0.5f * (L[i] + R[i]);
    switch (e) {
      default:
      case 0: s->ph = hb_phase_adv(s->ph, hz, c->isr); u = 0.5f + 0.5f * hb_fsin01(s->ph); break;
      case 1: {
        float p0 = s->ph;
        s->ph = hb_phase_adv(s->ph, hz, c->isr);
        if (s->ph < p0) s->rnd_t = 0.5f + 0.5f * hb_rng_f(&s->rng);
        s->rnd = hb_op_lp(&s->rlp, s->rnd_t);
        u = s->rnd; break;
      }
      case 2:
        s->ph = hb_phase_adv(s->ph, 0.35f * hz, c->isr); s->ph2 = hb_phase_adv(s->ph2, 9.0f, c->isr);
        u = 0.5f + 0.42f * hb_fsin01(s->ph) + 0.08f * hb_fsin01(s->ph2); break;
      case 3:
        if (hb_onset_run(&s->on, m, 0.01f) && !s->dip_on) { s->dip_on = 1; s->dip_ph = 0.0f; }
        if (s->dip_on) { s->dip_ph += hz * 0.5f * c->isr; if (s->dip_ph >= 1.0f) { s->dip_ph = 0.0f; s->dip_on = 0; } }
        u = s->dip_on ? 0.5f - 0.5f * hb_fsin01(s->dip_ph + 0.25f) : 0.0f; break;   /* raised-cosine bump */
    }
    if (e != 3) hb_onset_run(&s->on, m, 0.01f);                /* keep the detector warm for engine switches */
    float del = hb_clampf(base + 2.0f * A * s->rise * u, 2.0f, maxd);
    float in[2] = {L[i], R[i]};
    for (int ch = 0; ch < 2; ch++) {
      hb_dly_write(&s->d[ch], in[ch]);
      (ch ? R : L)[i] = hb_op_lp(&s->damp[ch], hb_dly_read(&s->d[ch], del));
    }
  }
}

/* ============================ SuperEgo Freeze (EHX SuperEgo synth engine) ============================
 * Captures the sustain of each new note (skipping the pick attack) and plays it back as an endless, seamless drone:
 * two Hann-windowed grains per side read random spots of the captured buffer at 50% overlap. Gliss = how long a
 * new freeze takes to glide over the old one; Layer = how much of the previous freeze stays under the new one;
 * Tone a top cut; Mix the drone level. Hold (footswitch / MIDI CC#64 sustain) latches the current freeze: no new
 * captures until released. Infinite Drone: auto re-freeze on every note. Glissando Pad: long glides.
 * Latch Chord: the previous freeze stays at full Layer (build chords note by note). Shimmer Freeze: adds an
 * octave-up grain voice. Additive: returns the wet drone only (the board adds the undelayed dry). */
#define FZ_NBUF 3
#define FZ_CAP_S 0.36f
#define FZ_SKIP_S 0.035f
typedef struct {
  float *buf[FZ_NBUF];
  int len, glen;
  float g[FZ_NBUF], gt[FZ_NBUF];     /* per-buffer drone gain and its target */
  int st[FZ_NBUF][2][2];            /* grain start per buffer / side / head */
  int gp[2][2];                     /* grain position (samples) per side / head (shared by all buffers) */
  int cur, prev, rec, rec_n, skip_n, pend, filled[FZ_NBUF];
  hb_onset on;
  hb_rng rng;
  hb_op tone[2], hp[2];
  float ginc;
  hb_dc dc[2];
  hb_smooth mx;
} fz_st;
static inline void fz_layout(hb_arena *a, float sr, fz_st **out) {
  fz_st *s = (fz_st *)hb_arena_take(a, sizeof(fz_st));
  int len = (int)(FZ_CAP_S * sr);
  float *b[FZ_NBUF];
  for (int k = 0; k < FZ_NBUF; k++) b[k] = hb_arena_floats(a, len);
  if (s) { for (int k = 0; k < FZ_NBUF; k++) s->buf[k] = b[k]; s->len = len; s->glen = len / 3; }
  *out = s;
}
static inline size_t fz_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; fz_st *s; fz_layout(&a, sr, &s); return a.used; }
static inline void fz_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, fz_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; fz_st *s; fz_layout(&a, sr, &s);
  hb_onset_init(&s->on, sr);
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->mx, 10.0f, sr);
  for (int ch = 0; ch < 2; ch++) hb_op_set(&s->hp[ch], 80.0f, sr);
  s->rng.s = 0x5E9E60u;
  s->cur = s->prev = s->rec = -1;
  for (int ch = 0; ch < 2; ch++) { s->gp[ch][0] = ch * (s->glen / 4); s->gp[ch][1] = s->gp[ch][0] + s->glen / 2; }
}
static inline int fz_rand_start(fz_st *s, int span) {
  int room = s->len - span - 1;
  return room > 0 ? (int)((0.5f + 0.5f * hb_rng_f(&s->rng)) * (float)room) : 0;
}
static inline void fz_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  fz_st *s = (fz_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty) {
    for (int ch = 0; ch < 2; ch++) hb_op_set(&s->tone[ch], hb_expmap(c->k[2], 1200.0f, 12000.0f), sr);
    float gl = hb_expmap(c->k[0], 0.02f, 3.0f) * (e == 1 ? 2.5f : 1.0f);
    s->ginc = 1.0f / (gl * sr);
  }
  float layer = hb_clampf(c->k[1], 0.0f, 1.0f) * (e == 2 ? 1.0f : 0.7f);
  float mix_t = c->k[3] * FZ_NRM;
  int G = s->glen, span = e == 3 ? 2 * G : G;
  float sh = e == 3 ? 0.45f : 0.0f;
  for (int i = 0; i < n; i++) {
    float m = 0.5f * (L[i] + R[i]);
    /* trigger a new capture on a pick attack (not while Hold latches the freeze) */
    if (hb_onset_run(&s->on, m, 0.004f) && !c->hold && s->rec < 0 && !s->pend) s->pend = 1;
    if (s->pend) { /* record into the buffer that has fully faded out */
      int pick = -1;
      for (int k = 0; k < FZ_NBUF; k++) if (k != s->cur && k != s->prev && s->g[k] <= 0.0f) { pick = k; break; }
      if (pick < 0) for (int k = 0; k < FZ_NBUF; k++) if (k != s->cur && s->g[k] <= 0.0f) { pick = k; break; }
      if (pick >= 0) { s->rec = pick; s->rec_n = 0; s->skip_n = (int)(FZ_SKIP_S * sr); s->pend = 0; s->filled[pick] = 0; s->gt[pick] = 0.0f; }
    }
    if (s->rec >= 0) {
      if (s->skip_n > 0) s->skip_n--;
      else {
        s->buf[s->rec][s->rec_n++] = m;
        if (s->rec_n >= s->len) { /* capture complete: glide it in over the old drone */
          int r = s->rec;
          s->filled[r] = 1; s->rec = -1;
          for (int ch = 0; ch < 2; ch++) for (int h = 0; h < 2; h++) s->st[r][ch][h] = fz_rand_start(s, span);
          if (s->prev >= 0) s->gt[s->prev] = 0.0f;
          s->prev = s->cur;
          if (s->prev >= 0) s->gt[s->prev] = layer;
          s->cur = r; s->gt[r] = 1.0f;
        }
      }
    }
    if (s->prev >= 0 && s->gt[s->prev] > 0.0f) s->gt[s->prev] = layer;   /* Layer knob follows live */
    float mx = hb_smooth_run(&s->mx, mix_t);
    float out[2] = {0.0f, 0.0f};
    float w[2];
    for (int h = 0; h < 2; h++) { float ph = (float)s->gp[0][h] / (float)G; float sv = hb_fsin01(0.5f * ph); w[h] = sv * sv; }
    float wr[2];
    for (int h = 0; h < 2; h++) { float ph = (float)s->gp[1][h] / (float)G; float sv = hb_fsin01(0.5f * ph); wr[h] = sv * sv; }
    for (int k = 0; k < FZ_NBUF; k++) {
      float g = s->g[k], t = s->gt[k];
      if (g != t) { g = t > g ? fminf(t, g + s->ginc) : fmaxf(t, g - s->ginc); s->g[k] = g; }
      if (g <= 0.0f || !s->filled[k]) continue;
      const float *b = s->buf[k];
      for (int ch = 0; ch < 2; ch++) {
        const float *ww = ch ? wr : w;
        float acc = 0.0f;
        for (int h = 0; h < 2; h++) {
          int p = s->gp[ch][h], st = s->st[k][ch][h];
          acc += ww[h] * b[st + p];
          if (sh > 0.0f) acc += sh * ww[h] * b[st + 2 * p];
        }
        out[ch] += g * acc;
      }
    }
    /* advance the grains; a finished grain picks a new random spot in every buffer */
    for (int ch = 0; ch < 2; ch++)
      for (int h = 0; h < 2; h++)
        if (++s->gp[ch][h] >= G) {
          s->gp[ch][h] = 0;
          for (int k = 0; k < FZ_NBUF; k++) s->st[k][ch][h] = fz_rand_start(s, span);
        }
    for (int ch = 0; ch < 2; ch++) {
      float y = hb_op_lp(&s->tone[ch], hb_op_hp(&s->hp[ch], out[ch]));
      (ch ? R : L)[i] = hb_dc_run(&s->dc[ch], y) * mx;
    }
  }
}

#endif /* HB_PEDALS_ITER6_H */
