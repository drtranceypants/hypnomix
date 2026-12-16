/*
 * HypnoBoard — Iteration 5: legendary pedals (blocks 45..50).
 *   Butler Tube Drive (tube_driver), Octavia '67 (octave_fuzz), Synth-9 Analog (synth_9),
 *   Ring Thing MF-102 (ring_thing), Space Echo RE-200 (space_echo), Bus Glue 4000 (bus_glue).
 *   (The two Iteration 5 amp blocks — SLO-100 Hot-Rod and Hi-Wattage DR103 — live in hb_pedals_amp.h.)
 *
 * All zero-lookahead: the direct sound is never delayed. The synth and ring-mod pitch trackers only look at
 * samples already received (zero-crossing period of the LAST cycle), the compressor's gain is computed from the
 * current sample and applied to it, and the tape echo is an additive wet return (the board adds the undelayed
 * dry). Every state advances per sample, so output is block-size invariant.
 */
#ifndef HB_PEDALS_LEGENDS_H
#define HB_PEDALS_LEGENDS_H

#include "hb_params.h"
#include "hb_pedals_drive.h"

/* Zero-latency pitch tracker shared by Synth-9 and Ring Thing: band-limits the mono input, runs a Schmitt
 * trigger with an envelope-relative hysteresis and measures the period of the last completed cycle. It gives a
 * phase that resets on every rising edge (saw / square / pulse) and a flip-flop that toggles on every rising edge
 * (sub-octave square, as in the BOSS OC-2 and the EHX Micro Synth). */
typedef struct {
  hb_op hp, lp1, lp2;
  hb_env tenv;
  int state, ff, since;
  float ph, inc;
} hb_trk;
static inline void hb_trk_init(hb_trk *t, float sr) {
  memset(t, 0, sizeof *t);
  hb_op_set(&t->hp, 45.0f, sr); hb_op_set(&t->lp1, 900.0f, sr); hb_op_set(&t->lp2, 900.0f, sr);
  hb_env_set(&t->tenv, 0.5f, 40.0f, sr);
  t->inc = 110.0f / sr;
}
/* returns 1 on a rising edge (new cycle) */
static inline int hb_trk_run(hb_trk *t, float x, float sr) {
  float y = hb_op_lp(&t->lp2, hb_op_lp(&t->lp1, hb_op_hp(&t->hp, x)));
  float th = 0.12f * hb_env_run(&t->tenv, y) + 1e-5f;
  int edge = 0;
  t->since++;
  if (!t->state && y > th) {
    t->state = 1; edge = 1;
    if (t->since >= (int)(sr / 1400.0f) && t->since <= (int)(sr / 28.0f)) t->inc = 0.5f * t->inc + 0.5f / (float)t->since;
    t->since = 0; t->ph = 0.0f; t->ff ^= 1;
  } else if (t->state && y < -th) {
    t->state = 0;
  }
  if (t->since > (int)(sr / 20.0f)) t->since = (int)(sr / 20.0f);
  if (!edge) { t->ph += t->inc; if (t->ph >= 1.0f) t->ph -= floorf(t->ph); }
  return edge;
}

/* ============================ Butler Tube Drive (BK Butler Tube Driver, 12AX7) ============================
 * A real 12AX7 running at low plate voltage: two cascaded asymmetric triode stages (grid-conduction compression
 * on one side, cutoff on the other). The Bias control of the original is the engine choice: Bias Starved drops
 * the plate supply (less headroom, more offset: the note sputters and blooms); Violin Lead runs both stages hot
 * into a vocal mid hump with a smooth top. Low / High are the active Baxandall shelves of the original (+-12 dB). */
typedef struct {
  hb_op in_hp[2], st_lp[2][2], st_hp[2][2], out_lp[2];
  hb_bq lo[2], hi[2], mid[2];
  hb_dc dc[2];
  hb_os os[2][2];
  hb_shp_arg sh;
  float gs, bias, bias_off, out;
  int stages;
  hb_smooth g, og;
} td_st;
static inline size_t td_need(float sr) { (void)sr; return sizeof(td_st); }
static inline void td_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(td_st));
  td_st *s = (td_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->g, 5.0f, sr); hb_smooth_set(&s->og, 5.0f, sr);
}
static inline void td_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  td_st *s = (td_st *)mem;
  if (c->dirty) {
    int e = hb_clampi(c->engine, 0, 3);
    static const float glo[4] = {2.0f, 3.0f, 8.0f, 1.2f}, ghi[4] = {70.0f, 120.0f, 320.0f, 12.0f};
    static const float hroom[4] = {1.0f, 0.45f, 0.8f, 1.4f}, bias[4] = {0.12f, 0.42f, 0.18f, 0.05f};
    static const float inhp[4] = {60.0f, 90.0f, 180.0f, 40.0f}, olp[4] = {7000.0f, 5200.0f, 4200.0f, 12000.0f};
    static const float stlp[4] = {9000.0f, 6500.0f, 5500.0f, 14000.0f}, middb[4] = {0.0f, 1.5f, 4.5f, 0.0f};
    static const int stg[4] = {2, 2, 2, 1};
    static const float nrm[4] = {1.09f, 0.90f, 0.81f, 1.45f};
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag) * hroom[e] / 1.0f;
    float G = hb_expmap(c->k[0], glo[e], ghi[e]);
    s->stages = stg[e];
    s->gs = powf(G, 1.0f / (float)s->stages);
    s->sh.kind = HB_SH_ASYM; s->sh.h = h;
    s->bias = bias[e] * h;
    s->bias_off = hb_drive_shaper(s->bias, &s->sh);
    float lo_db = (c->k[1] - 0.5f) * 24.0f, hi_db = (c->k[2] - 0.5f) * 24.0f;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], inhp[e], c->sr);
      for (int st = 0; st < 2; st++) { hb_op_set(&s->st_lp[st][ch], stlp[e], c->sr); hb_op_set(&s->st_hp[st][ch], 30.0f, c->sr); }
      hb_op_set(&s->out_lp[ch], olp[e], c->sr);
      hb_bq_set(&s->lo[ch], HB_BQ_LSHELF, 120.0f, 0.7f, lo_db, c->sr);
      hb_bq_set(&s->hi[ch], HB_BQ_HSHELF, 2800.0f, 0.7f, hi_db, c->sr);
      hb_bq_set(&s->mid[ch], HB_BQ_PEAK, 850.0f, 0.8f, middb[e], c->sr);
    }
    /* output: Level, normalized against the stage headroom so engines sit at a similar loudness */
    s->out = hb_level_gain(c->k[3]) * nrm[e] / h;
  }
  for (int i = 0; i < n; i++) {
    float gs = hb_smooth_run(&s->g, s->gs), og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]) * gs;
      for (int st = 0; st < s->stages; st++) {
        x = hb_os_run(&s->os[st][ch], c->os, x + s->bias, hb_drive_shaper, &s->sh) - s->bias_off;
        x = hb_op_hp(&s->st_hp[st][ch], hb_op_lp(&s->st_lp[st][ch], x));
        if (st + 1 < s->stages) x *= gs;
      }
      x = hb_bq_run(&s->mid[ch], x);
      x = hb_bq_run(&s->hi[ch], hb_bq_run(&s->lo[ch], x));
      x = hb_op_lp(&s->out_lp[ch], x);
      *io[ch] = hb_dc_run(&s->dc[ch], x) * og;
    }
  }
}

/* ============================ Octavia '67 (Tycobrahe Octavia / Roger Mayer octave fuzz) ============================
 * A hard-clipping fuzz into a full-wave rectifier (the transformer + diode pair of the original): rectifying
 * doubles the frequency, so the fuzz sings an octave up — loudest on the neck pickup above the 12th fret.
 * Classic '67 lets a little fundamental through; Sub-Octave adds an OC-2 style flip-flop divider; Ring-Fuzz
 * ring-modulates the octave against the fuzz (harsh, metallic); Clean Oct-Up rectifies the clean signal. */
typedef struct { int mode; float h; } ov_arg;
static inline float ov_shape(float x, const void *arg) {
  const ov_arg *a = (const ov_arg *)arg;
  float h = a->h;
  if (a->mode == 3) { float c = h * hb_tanh(x / h); return 0.95f * fabsf(c) + 0.3f * c; }   /* Clean Oct-Up */
  float c = h * hb_shape(HB_SH_HARD, x / h);
  switch (a->mode) {
    case 1: return c;                                                                       /* Sub-Octave: fuzz only (divider after) */
    case 2: return 0.65f * fabsf(c) + 0.75f * (fabsf(c) / h - 0.62f) * c;                  /* Ring-Fuzz */
    default: return 0.85f * fabsf(c) + 0.2f * c;                                            /* Classic '67 */
  }
}
typedef struct {
  hb_op in_hp[2], pre_hs[2], rect_hp[2], tone[2], sub_lp[2];
  hb_env subenv[2];
  int sstate[2], sff[2];
  hb_dc dc[2];
  hb_os os[2];
  ov_arg sh;
  float g, out, sub_t;
  hb_smooth gs, og;
} ov_st;
static inline size_t ov_need(float sr) { (void)sr; return sizeof(ov_st); }
static inline void ov_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(ov_st));
  ov_st *s = (ov_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_env_set(&s->subenv[0], 2.0f, 60.0f, sr); hb_env_set(&s->subenv[1], 2.0f, 60.0f, sr);
  hb_smooth_set(&s->gs, 5.0f, sr); hb_smooth_set(&s->og, 5.0f, sr);
}
static inline void ov_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  ov_st *s = (ov_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    static const float fz_lo[4] = {3.0f, 3.0f, 4.0f, 1.0f}, fz_hi[4] = {90.0f, 70.0f, 120.0f, 3.0f};
    static const float nrm[4] = {2.3f, 0.54f, 2.24f, 1.47f};
    float sag;
    float h = hb_voltage_headroom(c->voltage, &sag) * 0.5f;
    s->sh.mode = e; s->sh.h = h;
    s->g = hb_expmap(c->k[0], 0.5f, 4.0f) * hb_expmap(c->k[1], fz_lo[e], fz_hi[e]);
    s->sub_t = e == 1 ? 0.9f : 0.0f;
    for (int ch = 0; ch < 2; ch++) {
      hb_op_set(&s->in_hp[ch], e == 3 ? 80.0f : 150.0f, c->sr);
      hb_op_set(&s->pre_hs[ch], 700.0f, c->sr);
      hb_op_set(&s->rect_hp[ch], 50.0f, c->sr);
      hb_op_set(&s->tone[ch], hb_expmap(c->k[2], 900.0f, 9000.0f), c->sr);
      hb_op_set(&s->sub_lp[ch], 900.0f, c->sr);
    }
    s->out = hb_level_gain(c->k[3]) * nrm[e] / h;
  }
  for (int i = 0; i < n; i++) {
    float g = hb_smooth_run(&s->gs, s->g), og = hb_smooth_run(&s->og, s->out);
    float *io[2] = {&L[i], &R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float x = hb_op_hp(&s->in_hp[ch], *io[ch]);
      x += 0.8f * hb_op_hp(&s->pre_hs[ch], x);               /* Octavia pre-emphasis: treble into the fuzz */
      float y = hb_os_run(&s->os[ch], c->os, g * x, ov_shape, &s->sh);
      if (e == 1) {                                            /* flip-flop sub-octave of the fuzz */
        float th = 0.15f * s->sh.h;
        if (!s->sstate[ch] && y > th) { s->sstate[ch] = 1; s->sff[ch] ^= 1; }
        else if (s->sstate[ch] && y < -th) s->sstate[ch] = 0;
        float env = hb_env_run(&s->subenv[ch], y);
        float sub = hb_op_lp(&s->sub_lp[ch], (s->sff[ch] ? 1.0f : -1.0f) * env * 1.4f);
        y = 0.55f * y + s->sub_t * sub;
      }
      y = hb_op_hp(&s->rect_hp[ch], y);                        /* rectifier DC / thump */
      y = hb_op_lp(&s->tone[ch], y);
      *io[ch] = hb_dc_run(&s->dc[ch], y) * og;
    }
  }
}

/* ============================ Synth-9 Analog (EHX Micro Synth / BOSS SY-1) ============================
 * Zero-latency guitar synth: the tracker turns the last cycle's period into a phase-locked saw / square
 * (reset on every rising zero crossing) and a flip-flop sub-octave. The voices follow the playing dynamics through
 * an envelope follower and run into a resonant 12 dB/oct state-variable low-pass whose cutoff the envelope sweeps.
 * Sub = sub-octave level, Voice = square -> saw morph, Filter = cutoff, Resonance = filter Q, Mix = dry/synth. */
typedef struct {
  hb_trk trk;
  hb_env amp, fenv, swell;
  hb_svf f[2];
  hb_op post_lp[2];
  hb_dc dc[2];
  float gate;
  hb_smooth mx, sb, vc, ct, rs;
} s9_st;
static inline size_t s9_need(float sr) { (void)sr; return sizeof(s9_st); }
static inline void s9_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(s9_st));
  s9_st *s = (s9_st *)mem;
  hb_trk_init(&s->trk, sr);
  hb_env_set(&s->amp, 1.0f, 90.0f, sr);
  hb_env_set(&s->fenv, 1.0f, 160.0f, sr);
  hb_env_set(&s->swell, 180.0f, 220.0f, sr);
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->sb, 10.0f, sr); hb_smooth_set(&s->vc, 10.0f, sr);
  hb_smooth_set(&s->ct, 10.0f, sr); hb_smooth_set(&s->rs, 10.0f, sr);
}
static inline void s9_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  s9_st *s = (s9_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) {
    float plp = e == 0 ? 2500.0f : (e == 3 ? 9000.0f : 6000.0f);
    hb_op_set(&s->post_lp[0], plp, c->sr); hb_op_set(&s->post_lp[1], plp, c->sr);
  }
  /* per engine: filter range, envelope depth, resonance ceiling, voice gain, dry-through-filter (acid) */
  static const float flo[4] = {90.0f, 250.0f, 140.0f, 120.0f}, fhi[4] = {2500.0f, 6000.0f, 4500.0f, 5000.0f};
  static const float edep[4] = {1.0f, 2.5f, 3.0f, 6.0f}, qmax[4] = {4.0f, 6.0f, 5.0f, 14.0f};
  static const float vgain[4] = {0.8f, 1.0f, 0.9f, 0.85f}, acid_dry[4] = {0.0f, 0.0f, 0.0f, 0.35f};
  float sub_t = c->k[0], voice_t = c->k[1], ct_t = c->k[2], rs_t = c->k[3], mix_t = c->k[4];
  float sr = c->sr;
  for (int i = 0; i < n; i++) {
    float mx = hb_smooth_run(&s->mx, mix_t), sb = hb_smooth_run(&s->sb, sub_t), vc = hb_smooth_run(&s->vc, voice_t);
    float ct = hb_smooth_run(&s->ct, ct_t), rs = hb_smooth_run(&s->rs, rs_t);
    float m = 0.5f * (L[i] + R[i]);
    hb_trk_run(&s->trk, m, sr);
    float a = hb_env_run(&s->amp, m);
    float fe = hb_env_run(&s->fenv, m);
    float sw = hb_env_run(&s->swell, m);
    /* note gate: synth voices only sound while the string does (no tracker chatter on the noise floor) */
    float gt = a > 0.004f ? 1.0f : (a > 0.002f ? (a - 0.002f) * 500.0f : 0.0f);
    s->gate += 0.002f * (gt - s->gate);
    float ph = s->trk.ph;
    float sq = ph < 0.5f ? 1.0f : -1.0f, saw = 1.0f - 2.0f * ph;
    if (e == 1) { float ph2 = ph * 2.0f; ph2 -= floorf(ph2); sq = 0.7f * sq + 0.45f * (ph2 < 0.5f ? 1.0f : -1.0f); }
    float voice = sq + vc * (saw - sq);
    float sub = s->trk.ff ? 1.0f : -1.0f;
    float lvl = (e == 2 ? 1.9f * sw : a) * 2.2f * s->gate;
    float syn = (vgain[e] * voice * (1.0f - 0.35f * sb) + 0.9f * sb * sub) * lvl;
    /* envelope-swept resonant low-pass (shared coefficients for both channels) */
    float env_term = e == 2 ? sw : fe;
    float fc = hb_expmap(ct, flo[e], fhi[e]) * (1.0f + edep[e] * hb_clampf(env_term * 4.0f, 0.0f, 1.5f));
    float q = 0.6f + (qmax[e] - 0.6f) * rs * rs;
    hb_svf_set(&s->f[0], fc, q, sr);
    hb_svf_copy_coefs(&s->f[1], &s->f[0]);
    float comp = 1.0f / (1.0f + 0.12f * q);                   /* resonance loudness compensation */
    float in[2] = {L[i], R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float lp;
      hb_svf_tick(&s->f[ch], syn + acid_dry[e] * in[ch] * 2.0f, &lp, NULL, NULL);
      float w = hb_op_lp(&s->post_lp[ch], hb_dc_run(&s->dc[ch], lp * comp));
      (ch ? R : L)[i] = in[ch] * (1.0f - mx) + w * mx;
    }
  }
}

/* ============================ Ring Thing MF-102 (Moogerfooger MF-102 ring modulator) ============================
 * A sine carrier oscillator multiplies the (driven) input; an LFO sweeps the carrier frequency (Amount = sweep
 * depth, +-3 octaves). Carrier Trem moves the carrier below audio (amplitude-modulation tremolo), Synth Bell uses an
 * inharmonic three-partial carrier, Sub-Harmonic uses the tracked sub-octave of the input as the carrier, so the
 * sidebands land at f/2 and 3f/2 (always in tune). Width offsets the right channel's LFO phase. */
typedef struct {
  hb_trk trk;
  hb_op sub_lp, in_hp[2];
  float cph[2][3], lph;
  hb_dc dc[2];
  hb_smooth mx, dr, ch, am;
} rt_st;
static inline size_t rt_need(float sr) { (void)sr; return sizeof(rt_st); }
static inline void rt_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(rt_st));
  rt_st *s = (rt_st *)mem;
  hb_trk_init(&s->trk, sr);
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_op_set(&s->in_hp[0], 30.0f, sr); hb_op_set(&s->in_hp[1], 30.0f, sr);
  s->cph[1][0] = 0.25f;
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->dr, 10.0f, sr); hb_smooth_set(&s->ch, 30.0f, sr); hb_smooth_set(&s->am, 20.0f, sr);
}
static inline void rt_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  rt_st *s = (rt_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  if (c->dirty) hb_op_set(&s->sub_lp, hb_expmap(c->k[0], 150.0f, 2500.0f), c->sr);
  static const float clo[4] = {30.0f, 0.8f, 120.0f, 1.0f}, chi[4] = {3000.0f, 25.0f, 2400.0f, 1.0f};
  float car_t = hb_expmap(c->k[0], clo[e], chi[e]);
  float lfo_free = hb_expmap(c->k[1], 0.1f, 25.0f);
  float lfo_hz = 1.0f / hb_sync_seconds(c, 1.0f / lfo_free);   /* Rate, or the Tempo Sync division */
  float amt_t = c->k[2], drv_t = hb_expmap(c->k[3], 1.0f, 10.0f), mix_t = c->k[4];
  float sp = hb_clampf(c->spread, 0.0f, 1.0f);
  static const float pr[3] = {1.0f, 2.76f, 5.4f}, pa[3] = {0.62f, 0.32f, 0.18f};
  for (int i = 0; i < n; i++) {
    float mx = hb_smooth_run(&s->mx, mix_t), dr = hb_smooth_run(&s->dr, drv_t), cf = hb_smooth_run(&s->ch, car_t);
    float am = hb_smooth_run(&s->am, amt_t);
    s->lph = hb_phase_adv(s->lph, lfo_hz, c->isr);
    float in[2] = {L[i], R[i]};
    float subc = 0.0f;
    if (e == 3) {
      hb_trk_run(&s->trk, 0.5f * (in[0] + in[1]), c->sr);
      subc = hb_op_lp(&s->sub_lp, s->trk.ff ? 1.0f : -1.0f) * 1.3f;
    }
    for (int ch = 0; ch < 2; ch++) {
      float lfo = hb_fsin01(s->lph + (ch ? 0.5f * sp : 0.0f));
      float x = hb_op_hp(&s->in_hp[ch], in[ch]);
      float xd = hb_tanh(x * dr) / (dr > 1.0f ? sqrtf(dr) : 1.0f);   /* MF-102 Drive: soft overdrive into the modulator */
      float carrier;
      if (e == 3) {
        carrier = subc * (1.0f - 0.5f * am * (0.5f + 0.5f * lfo));
      } else {
        float f = cf * powf(2.0f, 3.0f * am * lfo);
        f = hb_clampf(f, 0.1f, 0.45f * c->sr);
        if (e == 2) {
          carrier = 0.0f;
          for (int p = 0; p < 3; p++) { s->cph[ch][p] = hb_phase_adv(s->cph[ch][p], f * pr[p], c->isr); carrier += pa[p] * hb_fsin01(s->cph[ch][p]); }
          carrier *= 1.35f;
        } else {
          s->cph[ch][0] = hb_phase_adv(s->cph[ch][0], f, c->isr);
          carrier = hb_fsin01(s->cph[ch][0]);
          if (e == 1) carrier = 0.5f + 0.5f * carrier;        /* sub-audio carrier: amplitude tremolo */
        }
      }
      float wet = xd * carrier * (e == 1 ? 1.25f : 1.5f);
      (ch ? R : L)[i] = hb_dc_run(&s->dc[ch], in[ch] * (1.0f - mx) + wet * mx);
    }
  }
}

/* ============================ Space Echo RE-200 (Roland RE-201 tape echo + spring reverb) ============================
 * One mono tape loop with three playback heads at 1x / 2x / 3x the head spacing; Repeat Rate is the tape speed
 * (slow = long), Intensity the feedback from the selected heads through tape saturation and the head-bump /
 * Tone filters, Echo Vol the echo return, Reverb the spring tank (fed by the input and the echoes, as on the
 * original). Wow + flutter modulate the tape speed. Dub Oscillate allows the loop gain past 1: it self-oscillates
 * but tape saturation keeps it bounded. Additive: returns the wet only (the board keeps the undelayed dry).
 * Tempo Sync / tap tempo set the spacing of the shortest active head. */
#define SE_TAPE_S 2.4f
static const float se_hmin[4] = {0.055f, 0.055f, 0.055f, 0.08f}, se_hmax[4] = {0.17f, 0.17f, 0.17f, 0.26f};
static const float se_first[4] = {1.0f, 2.0f, 1.0f, 1.0f}; /* multiple of the head spacing of the shortest head used */
static inline float se_h1_from_knob(int e, float k) { e = hb_clampi(e, 0, 3); return se_hmax[e] * powf(se_hmin[e] / se_hmax[e], hb_clampf(k, 0.0f, 1.0f)); }
typedef struct {
  hb_dly tape, spr[2];
  hb_ap1 sap[2][6];
  float sa;
  int sd[2], sd2[2];
  hb_op sp_lp[2], sp_hp[2], fb_hp, fb_lp, wet_lp[2], wet_hp[2];
  hb_bq bump;
  float wph, fph;
  hb_dc dc[2];
  hb_smooth dsm, fbs, ev, rvs;
} se_st;
static inline void se_layout(hb_arena *a, float sr, se_st **out) {
  se_st *s = (se_st *)hb_arena_take(a, sizeof(se_st));
  int tl = hb_secs(sr, SE_TAPE_S), sl = hb_secs(sr, 0.06f);
  float *tb = hb_arena_floats(a, tl), *s0 = hb_arena_floats(a, sl), *s1 = hb_arena_floats(a, sl);
  if (s) { hb_dly_attach(&s->tape, tb, tl); hb_dly_attach(&s->spr[0], s0, sl); hb_dly_attach(&s->spr[1], s1, sl); }
  *out = s;
}
static inline size_t se_need(float sr) { hb_arena a = {NULL, 0, (size_t)-1}; se_st *s; se_layout(&a, sr, &s); return a.used; }
static inline void se_init(void *mem, size_t bytes, float sr) {
  memset(mem, 0, se_need(sr));
  hb_arena a = {(uint8_t *)mem, 0, bytes}; se_st *s; se_layout(&a, sr, &s);
  s->sa = hb_ap1_coef(1500.0f, sr);
  static const float d1[2] = {0.0331f, 0.0409f}, d2[2] = {0.0247f, 0.0293f};
  for (int ch = 0; ch < 2; ch++) {
    s->sd[ch] = hb_clampi((int)(d1[ch] * sr), 1, s->spr[ch].len - 2);
    s->sd2[ch] = hb_clampi((int)(d2[ch] * sr), 1, s->spr[ch].len - 2);
    hb_op_set(&s->sp_lp[ch], 3000.0f, sr); hb_op_set(&s->sp_hp[ch], 250.0f, sr);
  }
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->dsm, 220.0f, sr); hb_smooth_set(&s->fbs, 20.0f, sr); hb_smooth_set(&s->ev, 10.0f, sr); hb_smooth_set(&s->rvs, 10.0f, sr);
  s->fph = 0.31f;
}
static inline void se_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  se_st *s = (se_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty) {
    float t = c->k[4];
    hb_op_set(&s->fb_lp, hb_expmap(t, 1600.0f, 6500.0f) * (e == 3 ? 0.7f : 1.0f), sr);
    hb_op_set(&s->fb_hp, e == 3 ? 70.0f : 110.0f, sr);
    hb_bq_set(&s->bump, HB_BQ_PEAK, 110.0f, 0.9f, e == 3 ? 3.0f : 2.0f, sr);
    for (int ch = 0; ch < 2; ch++) { hb_op_set(&s->wet_lp[ch], hb_expmap(t, 2200.0f, 9000.0f), sr); hb_op_set(&s->wet_hp[ch], 90.0f, sr); }
  }
  /* head spacing (seconds): Repeat Rate knob, or Tempo Sync on the shortest active head */
  float h1 = se_h1_from_knob(e, c->k[0]);
  if (c->subdiv > 0) h1 = hb_sync_seconds(c, h1 * se_first[e]) / se_first[e];
  h1 = hb_clampf(h1, 0.02f, (SE_TAPE_S - 0.05f) / 3.08f);
  static const float fbmax[4] = {1.02f, 1.02f, 0.95f, 1.35f};
  static const float hw[4][3] = {{1.0f, 1.0f, 0.0f}, {0.0f, 1.0f, 1.0f}, {1.0f, 1.0f, 1.0f}, {1.0f, 0.0f, 1.0f}};
  float nh = hw[e][0] + hw[e][1] + hw[e][2];
  float hn = 1.0f / sqrtf(nh);
  float fb_t = fbmax[e] * c->k[1] / sqrtf(nh) * 1.15f;
  float ev_t = 1.6f * c->k[2], rv_t = 1.1f * c->k[3] * sqrtf(c->k[3]);
  float wow_d = e == 3 ? 0.0035f : 0.0022f, flt_d = 0.0007f;
  float sp = hb_clampf(c->spread, 0.0f, 1.0f);
  /* stereo placement of the heads (mono tape): head 1 left, head 2 right, head 3 centre */
  float pl[3] = {0.5f + 0.4f * sp, 0.5f - 0.4f * sp, 0.5f}, pr_[3] = {0.5f - 0.4f * sp, 0.5f + 0.4f * sp, 0.5f};
  for (int i = 0; i < n; i++) {
    float d1 = hb_smooth_run(&s->dsm, h1 * sr);
    float fb = hb_smooth_run(&s->fbs, fb_t), ev = hb_smooth_run(&s->ev, ev_t), rv = hb_smooth_run(&s->rvs, rv_t);
    s->wph = hb_phase_adv(s->wph, 0.55f, c->isr);
    s->fph = hb_phase_adv(s->fph, 7.3f, c->isr);
    float spd = 1.0f + wow_d * hb_fsin01(s->wph) + flt_d * hb_fsin01(s->fph);
    float d = d1 * spd;
    float r[3];
    for (int h = 0; h < 3; h++) r[h] = hw[e][h] != 0.0f ? hb_dly_read(&s->tape, d * (float)(h + 1)) : 0.0f;
    float echo = (r[0] * hw[e][0] + r[1] * hw[e][1] + r[2] * hw[e][2]);
    float in = 0.5f * (L[i] + R[i]);
    /* record head: input + feedback through head bump, Tone filters and tape saturation */
    float f = hb_op_lp(&s->fb_lp, hb_op_hp(&s->fb_hp, hb_bq_run(&s->bump, echo * fb)));
    hb_dly_write(&s->tape, hb_undenorm(1.1f * hb_tanh((in + f) * 0.9f)));
    float el = (r[0] * hw[e][0] * pl[0] + r[1] * hw[e][1] * pl[1] + r[2] * hw[e][2] * pl[2]) * 2.0f * hn;
    float er = (r[0] * hw[e][0] * pr_[0] + r[1] * hw[e][1] * pr_[1] + r[2] * hw[e][2] * pr_[2]) * 2.0f * hn;
    /* spring tank: input + echoes, dispersive allpass chirp into two tuned springs per side */
    float sin_ = hb_op_hp(&s->sp_hp[0], in + 0.5f * echo * hn);
    float wet[2] = {el, er};
    for (int ch = 0; ch < 2; ch++) {
      float x = ch ? hb_op_hp(&s->sp_hp[1], in + 0.5f * echo * hn) : sin_;
      for (int k = 0; k < 6; k++) x = hb_ap1_run(&s->sap[ch][k], s->sa, x);
      float a = hb_dly_read_i(&s->spr[ch], s->sd[ch]), b = hb_dly_read_i(&s->spr[ch], s->sd2[ch]);
      hb_dly_write(&s->spr[ch], hb_undenorm(hb_tanh(x + 0.72f * hb_op_lp(&s->sp_lp[ch], 0.6f * a + 0.4f * b))));
      float spring = 0.65f * a + 0.45f * b;
      float w = hb_op_lp(&s->wet_lp[ch], hb_op_hp(&s->wet_hp[ch], wet[ch])) * ev + spring * rv;
      (ch ? R : L)[i] = hb_dc_run(&s->dc[ch], w);
    }
  }
}

/* ============================ Bus Glue 4000 (console bus glue / heavy nuke) ============================
 * Feed-forward VCA compressor with a stereo-linked peak detector, soft knee and program-dependent release; the
 * gain is computed from the current sample and applied to it (no lookahead, 0 samples latency).
 * Bus 4:1 Glue: stepped 2 / 4 / 10 ratio, auto release. Heavy Nuke: 20:1+ brick-wall with "Dist 2" second
 * harmonic saturation. Tape Limiter: very soft knee into tape saturation and a gentle top roll-off. Parallel Punch:
 * a fast heavy compressor blended New-York style under the dry. Makeup is -6..+18 dB on top of an automatic
 * makeup that keeps the default settings near unity gain. */
typedef struct {
  float gr;          /* current gain reduction (dB, <= 0) */
  float hold;        /* program-dependent release memory 0..1 */
  float att, relf, rels, hold_a;
  float thr, ratio, knee, mk;
  hb_os os[2];
  hb_shp_arg sh;
  hb_op tlp[2];
  hb_dc dc[2];
  hb_smooth mx, mkg;
} bg_st;
static inline size_t bg_need(float sr) { (void)sr; return sizeof(bg_st); }
static inline void bg_init(void *mem, size_t bytes, float sr) {
  (void)bytes; memset(mem, 0, sizeof(bg_st));
  bg_st *s = (bg_st *)mem;
  hb_dc_set(&s->dc[0], sr); hb_dc_set(&s->dc[1], sr);
  hb_smooth_set(&s->mx, 10.0f, sr); hb_smooth_set(&s->mkg, 10.0f, sr);
  s->hold_a = 1.0f - expf(-1.0f / (0.4f * sr));
}
static inline void bg_process(void *mem, const hb_pctx *c, float *L, float *R, int n) {
  bg_st *s = (bg_st *)mem;
  int e = hb_clampi(c->engine, 0, 3);
  float sr = c->sr;
  if (c->dirty) {
    s->thr = -36.0f + 36.0f * c->k[0];
    float rk = c->k[1];
    switch (e) {
      default:
      case 0: s->ratio = rk < 0.333f ? 2.0f : (rk < 0.667f ? 4.0f : 10.0f); s->knee = 4.0f; break;
      case 1: s->ratio = 6.0f + 24.0f * rk; s->knee = 1.0f; break;
      case 2: s->ratio = 3.0f + 9.0f * rk; s->knee = 14.0f; break;
      case 3: s->ratio = 4.0f + 16.0f * rk; s->knee = 6.0f; break;
    }
    static const float amul[4] = {1.0f, 0.4f, 2.0f, 0.5f};
    float att_ms = hb_expmap(c->k[2], 0.1f, 30.0f) * amul[e];
    s->att = 1.0f - expf(-1.0f / (0.001f * att_ms * sr + 1.0f));
    static const float rf[4] = {100.0f, 60.0f, 250.0f, 70.0f}, rs[4] = {1200.0f, 400.0f, 900.0f, 300.0f};
    s->relf = 1.0f - expf(-1.0f / (0.001f * rf[e] * sr));
    s->rels = 1.0f - expf(-1.0f / (0.001f * rs[e] * sr));
    /* automatic makeup: a share of the gain reduction a -12 dBFS peak would get, so defaults sit near unity */
    float over = -12.0f - s->thr;
    float auto_mk = over > 0.0f ? 0.55f * over * (1.0f - 1.0f / s->ratio) : 0.0f;
    if (e == 3) auto_mk *= 0.35f;
    static const float mkoff[4] = {2.5f, 2.6f, 3.7f, 0.0f};
    s->mk = hb_db2lin(-6.0f + 24.0f * c->k[3] + auto_mk + mkoff[e]);
    s->sh.kind = e == 1 ? HB_SH_ASYM : HB_SH_TANH;
    s->sh.h = e == 1 ? 1.1f : 0.95f;
    for (int ch = 0; ch < 2; ch++) hb_op_set(&s->tlp[ch], e == 2 ? 12000.0f : 20000.0f, sr);
  }
  float mix_t = c->k[4];
  float hk = 0.5f * s->knee;
  for (int i = 0; i < n; i++) {
    float mx = hb_smooth_run(&s->mx, mix_t), mk = hb_smooth_run(&s->mkg, s->mk);
    float lv = fmaxf(fabsf(L[i]), fabsf(R[i]));
    float xdb = hb_lin2db(lv + 1e-9f);
    float o = xdb - s->thr, tgt;
    if (o <= -hk) tgt = 0.0f;
    else if (o >= hk) tgt = -o * (1.0f - 1.0f / s->ratio);
    else { float u = o + hk; tgt = -(1.0f - 1.0f / s->ratio) * u * u / (2.0f * s->knee); }
    if (tgt < s->gr) s->gr += s->att * (tgt - s->gr);
    else {
      /* program-dependent release: sustained compression releases slowly, short peaks quickly (auto release) */
      float rel = s->relf + (s->rels - s->relf) * s->hold;
      s->gr += rel * (tgt - s->gr);
    }
    s->gr = hb_undenorm(s->gr);
    s->hold += s->hold_a * ((s->gr < -3.0f ? 1.0f : 0.0f) - s->hold);
    float g = hb_db2lin(s->gr) * mk;
    float in[2] = {L[i], R[i]};
    for (int ch = 0; ch < 2; ch++) {
      float y = in[ch] * g;
      if (e == 1 || e == 2) y = hb_os_run(&s->os[ch], c->os, y, hb_drive_shaper, &s->sh);
      if (e == 2) y = hb_op_lp(&s->tlp[ch], y);
      if (e == 3) y = 0.62f * in[ch] + 0.85f * y;
      (ch ? R : L)[i] = in[ch] + (hb_dc_run(&s->dc[ch], y) - in[ch]) * mx;
    }
  }
}

#endif /* HB_PEDALS_LEGENDS_H */
