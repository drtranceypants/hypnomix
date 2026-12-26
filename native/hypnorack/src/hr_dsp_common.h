/*
 * HypnoRack Shared DSP Core (C99, zero-heap, libm only)
 * Clean-room building blocks for HypnoMaster, HypnoChannel, HypnoVocal & HypnoBalance.
 */
#ifndef HR_DSP_COMMON_H
#define HR_DSP_COMMON_H

#include "../../common/hx_compat.h"
#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define HR_TWO_PI (6.28318530717958647692)
#define HR_MAX_SR 192000.0f
#define HR_SPEC_BANDS 32
#define HR_GUI_Q_CAP 512
#define HR_GUI_Q_MASK (HR_GUI_Q_CAP - 1)
#define HR_LOOKAHEAD_MAX 512
/* Low-frequency group delay of the maximizer's always-on 4x true-peak output stage (measured ~2.4 samples):
 * added to the reported latency and to the bypass / Maximizer-off delay lines so all three paths line up. */
#define HR_MAX_OS_LAT 2
#define HR_MAX_PARAMS 64

typedef struct {
  int id;
  const char *name;
  const char *unit;
  float min;
  float max;
  float def;
  int stepped;
} hr_param_desc;

/* ---- Math & Denormal Safety ---- */
static inline float hr_clampf(float x, float lo, float hi) {
  if (!isfinite(x)) return lo;
  return x < lo ? lo : (x > hi ? hi : x);
}

static inline float hr_flush_denorm(float x) {
  return (fabsf(x) < 1e-24f || !isfinite(x)) ? 0.0f : x;
}

/* Denormal control for the audio thread (same scheme as the-hypnotizer-daw hx_ftz_*): biquads, comb
 * and delay tails decay straight into subnormals, which cost 50-100x on x86 (Intel Macs, Windows).
 * hr_ftz_enter() sets FZ (arm64) / FTZ+DAZ (x86) and returns the host's mode; hr_ftz_leave() restores it. */
#if defined(__aarch64__) && defined(__GNUC__)
typedef unsigned long long hr_fpstate;
static inline hr_fpstate hr_ftz_enter(void) {
  hr_fpstate o; __asm__ __volatile__("mrs %0, fpcr" : "=r"(o));
  __asm__ __volatile__("msr fpcr, %0" : : "r"(o | (1ULL << 24)));
  return o;
}
static inline void hr_ftz_leave(hr_fpstate o) { __asm__ __volatile__("msr fpcr, %0" : : "r"(o)); }
#elif defined(__SSE2__) || defined(__x86_64__) || defined(_M_X64)
#include <xmmintrin.h>
typedef unsigned int hr_fpstate;
static inline hr_fpstate hr_ftz_enter(void) { hr_fpstate o = _mm_getcsr(); _mm_setcsr(o | 0x8040u); return o; }
static inline void hr_ftz_leave(hr_fpstate o) { _mm_setcsr(o); }
#else
typedef unsigned int hr_fpstate;
static inline hr_fpstate hr_ftz_enter(void) { return 0; }
static inline void hr_ftz_leave(hr_fpstate o) { (void)o; }
#endif

/* Host input guard: NaN / Inf from an upstream plug-in become silence, and absurd levels are held at
 * +36 dBFS so x*x in the detectors / meters can never overflow to Inf and poison filter state. */
#define HR_IN_LIMIT 64.0f
static inline float hr_in_safe(float x) {
  if (!(fabsf(x) <= HR_IN_LIMIT)) return (x > HR_IN_LIMIT) ? HR_IN_LIMIT : (x < -HR_IN_LIMIT ? -HR_IN_LIMIT : 0.0f);
  return fabsf(x) < 1e-24f ? 0.0f : x;
}

/* 1 if either channel is NaN / Inf (the chain must reset its state after this block) */
static inline int hr_bad2(float l, float r) {
  return !(fabsf(l) <= FLT_MAX) || !(fabsf(r) <= FLT_MAX);
}

/* ---- Lightweight 1-Pole DC Blocker (~5 Hz) ---- */
typedef struct {
  float x1, y1;
} hr_dc_block;

static inline void hr_dc_reset(hr_dc_block *dc) {
  dc->x1 = 0.0f;
  dc->y1 = 0.0f;
}

static inline float hr_dc_proc(hr_dc_block *dc, float x, float r) {
  float y = x - dc->x1 + r * dc->y1;
  dc->x1 = x;
  dc->y1 = hr_flush_denorm(y);
  return dc->y1;
}

static inline float hr_db2lin(float db) {
  /* pow(x, +-0) == 1 exactly (C99 F.9.4.4), so idle 0 dB gains skip the powf call bit-identically */
  return (db == 0.0f) ? 1.0f : powf(10.0f, db * 0.05f);
}

static inline float hr_lin2db(float lin) {
  float a = fabsf(lin);
  return (a < 1e-6f) ? -120.0f : (20.0f * log10f(a));
}

static inline float hr_lerp(float a, float b, float t) {
  return a + (b - a) * t;
}

static inline float hr_onepole_coeff(float time_sec, float sr) {
  if (time_sec <= 1e-5f) return 1.0f;
  return 1.0f - expf(-1.0f / (time_sec * sr));
}

/* ---- Control smoothing (gain / mix / bypass) ----
 * One-pole (~20 ms) per-sample smoothers so automation never zippers or clicks.
 * First call after init/reset snaps to the target (no ramp from a stale value); once a value is
 * within 1e-5 of its target it lands exactly on it, so a settled plug-in is bit-identical to an
 * unsmoothed one. */
#define HR_SM_SLOTS 12
typedef struct {
  float v[HR_SM_SLOTS];
  int init;
} hr_smooth;

static inline float hr_sm_step(float *v, float tgt, float c, int snap) {
  if (snap) { *v = tgt; return tgt; }
  float d = tgt - *v;
  float next = *v + c * d;
  /* close to 1 the step is smaller than a float can hold and would be rounded away: arrive */
  if (fabsf(d) < 1e-5f || next == *v) next = tgt;
  *v = next;
  return next;
}

#define HR_SM_TIME_S 0.020f   /* gain / mix time constant */
#define HR_SM_BYP_TIME_S 0.012f /* bypass crossfade time constant (settles in ~0.1 s) */

/* ---- Fixed latency-matching delay (keeps the dry path time-aligned with a lookahead path) ---- */
typedef struct {
  float l[HR_LOOKAHEAD_MAX];
  float r[HR_LOOKAHEAD_MAX];
  int wp;
} hr_dline;

/* Push (*l,*r), replace them with the samples from `delay` samples ago. */
static inline void hr_dline_tick(hr_dline *dl, int delay, float *l, float *r) {
  if (delay < 0) delay = 0;
  if (delay > HR_LOOKAHEAD_MAX - 1) delay = HR_LOOKAHEAD_MAX - 1;
  dl->l[dl->wp] = *l;
  dl->r[dl->wp] = *r;
  int rp = dl->wp - delay;
  if (rp < 0) rp += HR_LOOKAHEAD_MAX;
  dl->wp = (dl->wp + 1 == HR_LOOKAHEAD_MAX) ? 0 : dl->wp + 1;
  *l = dl->l[rp];
  *r = dl->r[rp];
}

/* ---- Direct Form II Transposed Biquad ---- */
typedef struct {
  float b0, b1, b2, a1, a2;
  float z1, z2;
} hr_biquad;

static inline void hr_bq_reset(hr_biquad *bq) {
  bq->z1 = 0.0f;
  bq->z2 = 0.0f;
}

static inline void hr_bq_bypass(hr_biquad *bq) {
  bq->b0 = 1.0f; bq->b1 = 0.0f; bq->b2 = 0.0f;
  bq->a1 = 0.0f; bq->a2 = 0.0f;
}

static inline float hr_bq_proc(hr_biquad *bq, float x) {
  float y = bq->b0 * x + bq->z1;
  bq->z1 = hr_flush_denorm(bq->b1 * x - bq->a1 * y + bq->z2);
  bq->z2 = hr_flush_denorm(bq->b2 * x - bq->a2 * y);
  return y;
}

static inline void hr_bq_peak(hr_biquad *bq, float sr, float freq, float q, float db) {
  if (fabsf(db) < 0.01f) { hr_bq_bypass(bq); return; }
  freq = hr_clampf(freq, 16.0f, sr * 0.46f);
  q = hr_clampf(q, 0.25f, 18.0f);
  float A = powf(10.0f, db * 0.025f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float a0 = 1.0f + alpha / A;
  float inv = 1.0f / a0;
  bq->b0 = (1.0f + alpha * A) * inv;
  bq->b1 = (-2.0f * c) * inv;
  bq->b2 = (1.0f - alpha * A) * inv;
  bq->a1 = (-2.0f * c) * inv;
  bq->a2 = (1.0f - alpha / A) * inv;
}

static inline void hr_bq_lowshelf(hr_biquad *bq, float sr, float freq, float q, float db) {
  if (fabsf(db) < 0.01f) { hr_bq_bypass(bq); return; }
  freq = hr_clampf(freq, 16.0f, sr * 0.45f);
  q = hr_clampf(q, 0.3f, 4.0f);
  float A = powf(10.0f, db * 0.025f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float sq = 2.0f * sqrtf(A) * alpha;
  float a0 = (A + 1.0f) + (A - 1.0f) * c + sq;
  float inv = 1.0f / a0;
  bq->b0 = (A * ((A + 1.0f) - (A - 1.0f) * c + sq)) * inv;
  bq->b1 = (2.0f * A * ((A - 1.0f) - (A + 1.0f) * c)) * inv;
  bq->b2 = (A * ((A + 1.0f) - (A - 1.0f) * c - sq)) * inv;
  bq->a1 = (-2.0f * ((A - 1.0f) + (A + 1.0f) * c)) * inv;
  bq->a2 = ((A + 1.0f) + (A - 1.0f) * c - sq) * inv;
}

static inline void hr_bq_highshelf(hr_biquad *bq, float sr, float freq, float q, float db) {
  if (fabsf(db) < 0.01f) { hr_bq_bypass(bq); return; }
  freq = hr_clampf(freq, 200.0f, sr * 0.46f);
  q = hr_clampf(q, 0.3f, 4.0f);
  float A = powf(10.0f, db * 0.025f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float sq = 2.0f * sqrtf(A) * alpha;
  float a0 = (A + 1.0f) - (A - 1.0f) * c + sq;
  float inv = 1.0f / a0;
  bq->b0 = (A * ((A + 1.0f) + (A - 1.0f) * c + sq)) * inv;
  bq->b1 = (-2.0f * A * ((A - 1.0f) + (A + 1.0f) * c)) * inv;
  bq->b2 = (A * ((A + 1.0f) + (A - 1.0f) * c - sq)) * inv;
  bq->a1 = (2.0f * ((A - 1.0f) - (A + 1.0f) * c)) * inv;
  bq->a2 = ((A + 1.0f) - (A - 1.0f) * c - sq) * inv;
}

static inline void hr_bq_hp(hr_biquad *bq, float sr, float freq, float q) {
  freq = hr_clampf(freq, 12.0f, sr * 0.45f);
  q = hr_clampf(q, 0.4f, 12.0f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float inv = 1.0f / (1.0f + alpha);
  bq->b0 = (1.0f + c) * 0.5f * inv;
  bq->b1 = -(1.0f + c) * inv;
  bq->b2 = (1.0f + c) * 0.5f * inv;
  bq->a1 = (-2.0f * c) * inv;
  bq->a2 = (1.0f - alpha) * inv;
}

static inline void hr_bq_lp(hr_biquad *bq, float sr, float freq, float q) {
  freq = hr_clampf(freq, 20.0f, sr * 0.46f);
  q = hr_clampf(q, 0.4f, 12.0f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float inv = 1.0f / (1.0f + alpha);
  bq->b0 = (1.0f - c) * 0.5f * inv;
  bq->b1 = (1.0f - c) * inv;
  bq->b2 = (1.0f - c) * 0.5f * inv;
  bq->a1 = (-2.0f * c) * inv;
  bq->a2 = (1.0f - alpha) * inv;
}

static inline void hr_bq_bp(hr_biquad *bq, float sr, float freq, float q) {
  freq = hr_clampf(freq, 20.0f, sr * 0.46f);
  q = hr_clampf(q, 0.4f, 20.0f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float inv = 1.0f / (1.0f + alpha);
  bq->b0 = alpha * inv;
  bq->b1 = 0.0f;
  bq->b2 = -alpha * inv;
  bq->a1 = (-2.0f * c) * inv;
  bq->a2 = (1.0f - alpha) * inv;
}

/* 2nd-order all-pass phase-compensation filter (matches LR4 LP+HP phase at freq) */
static inline void hr_bq_ap(hr_biquad *bq, float sr, float freq, float q) {
  freq = hr_clampf(freq, 20.0f, sr * 0.46f);
  q = hr_clampf(q, 0.4f, 12.0f);
  float w0 = (float)(HR_TWO_PI * freq / sr);
  float c = cosf(w0), s = sinf(w0);
  float alpha = s / (2.0f * q);
  float inv = 1.0f / (1.0f + alpha);
  bq->b0 = (1.0f - alpha) * inv;
  bq->b1 = (-2.0f * c) * inv;
  bq->b2 = (1.0f + alpha) * inv;
  bq->a1 = (-2.0f * c) * inv;
  bq->a2 = (1.0f - alpha) * inv;
}

/* Constant-Q (Q=3.2) bandpass filterbank already integrates pink noise (1/f PSD)
 * with flat energy per band (BW proportional to f), so the neutral reference offset is 0 dB. */
static inline float hr_pink_band_offset(int band_idx) {
  (void)band_idx;
  return 0.0f;
}

/* ---- Linkwitz-Riley 4th-Order Stereo Crossover ---- */
typedef struct {
  hr_biquad lp1_l, lp2_l, hp1_l, hp2_l;
  hr_biquad lp1_r, lp2_r, hp1_r, hp2_r;
} hr_lr4_stereo;

static inline void hr_lr4_reset(hr_lr4_stereo *x) {
  memset(x, 0, sizeof(*x));
}

static inline void hr_lr4_set(hr_lr4_stereo *x, float sr, float freq) {
  const float q = 0.70710678f;
  hr_bq_lp(&x->lp1_l, sr, freq, q); hr_bq_lp(&x->lp2_l, sr, freq, q);
  hr_bq_hp(&x->hp1_l, sr, freq, q); hr_bq_hp(&x->hp2_l, sr, freq, q);
  hr_bq_lp(&x->lp1_r, sr, freq, q); hr_bq_lp(&x->lp2_r, sr, freq, q);
  hr_bq_hp(&x->hp1_r, sr, freq, q); hr_bq_hp(&x->hp2_r, sr, freq, q);
}

static inline void hr_lr4_split(hr_lr4_stereo *x, float in_l, float in_r,
                                float *lo_l, float *lo_r, float *hi_l, float *hi_r) {
  *lo_l = hr_bq_proc(&x->lp2_l, hr_bq_proc(&x->lp1_l, in_l));
  *lo_r = hr_bq_proc(&x->lp2_r, hr_bq_proc(&x->lp1_r, in_r));
  *hi_l = hr_bq_proc(&x->hp2_l, hr_bq_proc(&x->hp1_l, in_l));
  *hi_r = hr_bq_proc(&x->hp2_r, hr_bq_proc(&x->hp1_r, in_r));
}

/* ---- Analog Saturation / Exciter ---- */
static inline float hr_sat_sample(float x, float drive, int mode) {
  if (drive <= 0.001f) return x;
  float g = 1.0f + drive * 6.0f;
  float s = x * g;
  float y = x;
  switch (mode) {
    case 0: { /* Tube Triode: asymmetric warm 2nd + 3rd harmonics */
      float bias = 0.14f * drive;
      y = tanhf(s + bias) - tanhf(bias);
      y *= 1.0f / (1.0f + drive * 0.45f);
      break;
    }
    case 1: { /* Analog Tape: smooth soft-knee hysteresis */
      y = (s / (1.0f + 0.55f * fabsf(s))) * 0.72f + 0.28f * tanhf(s * 0.85f);
      y *= 1.0f / (1.0f + drive * 0.35f);
      break;
    }
    case 2: { /* Warm Transformer: genuine even-harmonic warmth + low weight */
      float t = tanhf(s * 0.75f);
      y = t + 0.14f * drive * (t * t);
      y *= 1.0f / (1.0f + drive * 0.32f);
      break;
    }
    default: { /* Crisp / Retro Exciter: bright odd harmonic sheen */
      float t = tanhf(s);
      float h3 = t * t * t;
      y = t + 0.22f * drive * (t - h3);
      y *= 1.0f / (1.0f + drive * 0.42f);
      break;
    }
  }
  return hr_lerp(x, y, hr_clampf(drive * 1.4f, 0.0f, 1.0f));
}

/* ---- Compressor (Optical / FET / Vintage / Modern) ---- */
typedef struct {
  float env;
  float gr_db;
  /* Ballistics cache (recomputed only when sr / attack / release / threshold / knee change):
   * bit-identical to computing them every sample, without 2 expf + log10f + powf per sample. */
  float k_sr, k_atk_ms, k_rel_ms, k_thresh, k_knee;
  float c_atk, c_rel;   /* one-pole coefficients (c_rel unused in optical mode) */
  float env_quiet;      /* env below this is certainly under the knee: gain is exactly 1 */
  int k_ok;
} hr_comp;

static inline void hr_comp_reset(hr_comp *c) {
  c->env = 0.0f;
  c->gr_db = 0.0f;
}

static inline float hr_comp_gain(hr_comp *c, float det_l, float det_r, float sr,
                                 float thresh_db, float ratio, float attack_ms,
                                 float release_ms, float knee_db, int optical) {
  float pk = fmaxf(fabsf(det_l), fabsf(det_r));
  if (!c->k_ok || c->k_sr != sr || c->k_atk_ms != attack_ms || c->k_rel_ms != release_ms ||
      c->k_thresh != thresh_db || c->k_knee != knee_db) {
    c->k_sr = sr; c->k_atk_ms = attack_ms; c->k_rel_ms = release_ms;
    c->k_thresh = thresh_db; c->k_knee = knee_db; c->k_ok = 1;
    c->c_atk = hr_onepole_coeff(attack_ms * 0.001f, sr);
    c->c_rel = hr_onepole_coeff(release_ms * 0.001f, sr);
    /* lowest level the gain computer can touch is thresh - knee/2 (knee > 0.1) or thresh; 0.999 keeps a
     * margin far above log10f rounding so the fast path only skips samples that give exactly gr = 0 */
    float lo_db = thresh_db - (knee_db > 0.1f ? knee_db * 0.5f : 0.0f);
    c->env_quiet = (lo_db > -119.0f) ? 0.999f * powf(10.0f, lo_db * 0.05f) : 0.0f;
  }
  float atk = c->c_atk;
  float rel;
  if (optical) {
    /* Program-dependent two-stage optical release */
    float rel_t = release_ms * 0.001f;
    rel_t *= (1.0f + 1.8f * hr_clampf(c->env * 2.0f, 0.0f, 1.0f));
    rel = hr_onepole_coeff(rel_t, sr);
  } else {
    rel = c->c_rel;
  }
  if (pk > c->env) c->env += atk * (pk - c->env);
  else c->env += rel * (pk - c->env);
  c->env = hr_flush_denorm(c->env);

  if (c->env < c->env_quiet || ratio <= 1.01f) { c->gr_db = 0.0f; return 1.0f; } /* == hr_db2lin(0) */
  float in_db = hr_lin2db(c->env);
  float over = in_db - thresh_db;
  float gr = 0.0f;
  if (ratio > 1.01f) {
    float slope = 1.0f - (1.0f / ratio);
    if (knee_db > 0.1f && fabsf(over) < knee_db * 0.5f) {
      float x = over + knee_db * 0.5f;
      gr = -slope * (x * x) / (2.0f * knee_db);
    } else if (over > 0.0f) {
      gr = -slope * over;
    }
  }
  c->gr_db = gr;
  return gr == 0.0f ? 1.0f : hr_db2lin(gr);
}

/* ---- 4x Polyphase IIR Half-Band Oversampler (Zero-Heap, Elliptic All-Pass Cascade) ---- */
typedef struct {
  float x1, y1;
} hr_ap1;

static inline float hr_ap1_proc(hr_ap1 *s, float x, float c) {
  float y = c * (x - s->y1) + s->x1;
  s->x1 = x;
  s->y1 = hr_flush_denorm(y);
  return s->y1;
}

typedef struct {
  /* Stage 1 (1x <-> 2x): 2-section polyphase elliptic all-pass per branch */
  hr_ap1 up1_a[2], up1_b[2];
  hr_ap1 dn1_a[2], dn1_b[2];
  /* Stage 2 (2x <-> 4x): 1-section polyphase elliptic all-pass per branch */
  hr_ap1 up2_a, up2_b;
  hr_ap1 dn2_a, dn2_b;
} hr_os4_chan;

static inline void hr_os4_reset(hr_os4_chan *o) {
  memset(o, 0, sizeof(*o));
}

static inline void hr_os4_upsample(hr_os4_chan *o, float x, float out4[4]) {
  static const float c1a0 = 0.07711508f, c1a1 = 0.48207063f;
  static const float c1b0 = 0.26596853f, c1b1 = 0.76519699f;
  static const float c2a = 0.16175800f, c2b = 0.73302900f;
  /* 1x -> 2x */
  float u0 = hr_ap1_proc(&o->up1_a[1], hr_ap1_proc(&o->up1_a[0], x, c1a0), c1a1);
  float u1 = hr_ap1_proc(&o->up1_b[1], hr_ap1_proc(&o->up1_b[0], x, c1b0), c1b1);
  /* 2x -> 4x */
  out4[0] = hr_ap1_proc(&o->up2_a, u0, c2a);
  out4[1] = hr_ap1_proc(&o->up2_b, u0, c2b);
  out4[2] = hr_ap1_proc(&o->up2_a, u1, c2a);
  out4[3] = hr_ap1_proc(&o->up2_b, u1, c2b);
}

static inline float hr_os4_downsample(hr_os4_chan *o, const float in4[4]) {
  static const float c1a0 = 0.07711508f, c1a1 = 0.48207063f;
  static const float c1b0 = 0.26596853f, c1b1 = 0.76519699f;
  static const float c2a = 0.16175800f, c2b = 0.73302900f;
  /* 4x -> 2x */
  float d0 = 0.5f * (hr_ap1_proc(&o->dn2_a, in4[0], c2a) + hr_ap1_proc(&o->dn2_b, in4[1], c2b));
  float d1 = 0.5f * (hr_ap1_proc(&o->dn2_a, in4[2], c2a) + hr_ap1_proc(&o->dn2_b, in4[3], c2b));
  /* 2x -> 1x */
  float e0 = hr_ap1_proc(&o->dn1_a[1], hr_ap1_proc(&o->dn1_a[0], d0, c1a0), c1a1);
  float e1 = hr_ap1_proc(&o->dn1_b[1], hr_ap1_proc(&o->dn1_b[0], d1, c1b0), c1b1);
  return 0.5f * (e0 + e1);
}

/* ---- Dual-Stage True-Peak Lookahead Adaptive Maximizer ----
 * Stage 1 (Optional, 4x Oversampled): Off / Soft Clip / Fast Transient Peak Shaver
 * Stage 2: 4x Catmull-Rom True-Peak + Sliding-Window Lookahead Adaptive Limiter
 */
typedef struct {
  float buf_l[HR_LOOKAHEAD_MAX];
  float buf_r[HR_LOOKAHEAD_MAX];
  int wp;
  int delay_samps;
  float gain_env;
  float slow_env;
  float gr_db;
  float stage1_gr_db;
  float stage2_gr_db;
  float hist_l[4];
  float hist_r[4];
  /* Stage 1: 4x oversampled Pre-Clip / Fast Transient Shaver */
  hr_os4_chan os_l;
  hr_os4_chan os_r;
  float s1_env;
  /* Stage 2: 4x polyphase True-Peak detector & 4x oversampled output safety ceiling */
  hr_os4_chan det_os_l;
  hr_os4_chan det_os_r;
  hr_os4_chan out_os_l;
  hr_os4_chan out_os_r;
  /* Monotonic-deque sliding-window peak (O(1) per sample instead of scanning delay_samps entries) */
  float dq_val[HR_LOOKAHEAD_MAX];
  uint32_t dq_pos[HR_LOOKAHEAD_MAX];
  uint32_t dq_head, dq_tail, t_now;
  /* Coefficient cache: recomputed only when sr / threshold / ceiling / release / mode / shave change */
  float k_sr, k_thresh, k_ceil, k_rel, k_shave;
  int k_rel_mode, k_ok;
  float c_drive, c_ceil_lin, c_s1_atk, c_s1_rel, c_s1_thresh, c_max_cut, c_atk, c_fast_rel, c_slow_rel, c_slow_atk;
} hr_maximizer;

static inline void hr_max_reset(hr_maximizer *m, float sr) {
  memset(m, 0, sizeof(*m));
  m->delay_samps = (int)hr_clampf(sr * 0.002f, 16.0f, (float)(HR_LOOKAHEAD_MAX - 2 - HR_MAX_OS_LAT));
  m->gain_env = 1.0f;
  m->slow_env = 1.0f;
  m->gr_db = 0.0f;
  m->stage1_gr_db = 0.0f;
  m->stage2_gr_db = 0.0f;
  m->s1_env = 1.0f;
}

static inline float hr_catmull_peak4(const float h[4]) {
  /* Evaluate 4-point Catmull-Rom cubic at t = 0.25, 0.50, 0.75 between h[1] and h[2] */
  float y0 = h[0], y1 = h[1], y2 = h[2], y3 = h[3];
  float a0 = -0.5f * y0 + 1.5f * y1 - 1.5f * y2 + 0.5f * y3;
  float a1 =  1.0f * y0 - 2.5f * y1 + 2.0f * y2 - 0.5f * y3;
  float a2 = -0.5f * y0             + 0.5f * y2;
  float a3 = y1;
  float pk = fmaxf(fabsf(y1), fabsf(y2));
  static const float ts[3] = {0.25f, 0.50f, 0.75f};
  for (int i = 0; i < 3; i++) {
    float t = ts[i];
    float v = ((a0 * t + a1) * t + a2) * t + a3;
    float av = fabsf(v);
    if (av > pk) pk = av;
  }
  return pk;
}

/* Same arithmetic the per-sample code used, run only when an input changes (bit-identical output). */
static inline void hr_max_coeffs(hr_maximizer *m, float sr, float thresh_db, float ceiling_db,
                                 float release_ms, int rel_mode, float peak_shave_pct) {
  if (m->k_ok && m->k_sr == sr && m->k_thresh == thresh_db && m->k_ceil == ceiling_db &&
      m->k_rel == release_ms && m->k_rel_mode == rel_mode && m->k_shave == peak_shave_pct) return;
  m->k_ok = 1; m->k_sr = sr; m->k_thresh = thresh_db; m->k_ceil = ceiling_db;
  m->k_rel = release_ms; m->k_rel_mode = rel_mode; m->k_shave = peak_shave_pct;
  m->c_drive = hr_db2lin(-thresh_db);
  m->c_ceil_lin = hr_db2lin(ceiling_db);
  float shave = hr_clampf(peak_shave_pct * 0.01f, 0.0f, 1.0f);
  float sr4 = sr * 4.0f;
  m->c_s1_atk = hr_onepole_coeff(0.00005f, sr4);
  m->c_s1_rel = hr_onepole_coeff(0.005f, sr4);
  m->c_s1_thresh = m->c_ceil_lin * (1.0f - 0.30f * shave);
  m->c_max_cut = hr_db2lin(-6.0f * shave);
  float rel_scale = (rel_mode == 0) ? 1.45f : (rel_mode == 1 ? 1.0f : (rel_mode == 2 ? 0.65f : 0.45f));
  m->c_atk = hr_onepole_coeff(fmaxf(0.00015f, (float)m->delay_samps / (sr * 6.0f)), sr);
  m->c_fast_rel = hr_onepole_coeff(fmaxf(release_ms * 0.45f, 8.0f) * 0.001f * rel_scale, sr);
  m->c_slow_rel = hr_onepole_coeff(fmaxf(release_ms * 2.2f, 40.0f) * 0.001f * rel_scale, sr);
  m->c_slow_atk = hr_onepole_coeff(0.035f, sr);
}

static inline void hr_max_process_ex(hr_maximizer *m, float *l, float *r, float sr,
                                     float thresh_db, float ceiling_db, float release_ms,
                                     int rel_mode, int preclip_mode, float peak_shave_pct) {
  hr_max_coeffs(m, sr, thresh_db, ceiling_db, release_ms, rel_mode, peak_shave_pct);
  float drive = m->c_drive;
  float ceil_lin = m->c_ceil_lin;
  float in_l = (*l) * drive;
  float in_r = (*r) * drive;

  /* Stage 1: Optional 4x Oversampled Pre-Clip / Fast Transient Peak Shaver.
   * Completely bypassed when preclip_mode == 0 or peak_shave_pct <= 0.01f for bit-exact v1.3.2 parity. */
  float s1_gr_db = 0.0f;
  if (preclip_mode > 0 && peak_shave_pct > 0.01f) {
    float shave = hr_clampf(peak_shave_pct * 0.01f, 0.0f, 1.0f);
    float up_l[4], up_r[4];
    hr_os4_upsample(&m->os_l, in_l, up_l);
    hr_os4_upsample(&m->os_r, in_r, up_r);
    float min_s1_g = 1.0f;
    if (preclip_mode == 1) {
      /* Symmetric odd-function soft-knee clipper (zero DC offset) */
      float knee = ceil_lin * (1.0f - 0.40f * shave);
      float head = fmaxf(1e-5f, ceil_lin * (0.45f * (1.0f - 0.65f * shave) + 0.12f));
      for (int k = 0; k < 4; k++) {
        float xl = up_l[k], xr = up_r[k];
        float al = fabsf(xl), ar = fabsf(xr);
        if (al > knee) {
          float yl = (xl >= 0.0f ? 1.0f : -1.0f) * (knee + head * tanhf((al - knee) / head));
          float g = fabsf(yl) / (al + 1e-9f);
          if (g < min_s1_g) min_s1_g = g;
          up_l[k] = yl;
        }
        if (ar > knee) {
          float yr = (xr >= 0.0f ? 1.0f : -1.0f) * (knee + head * tanhf((ar - knee) / head));
          float g = fabsf(yr) / (ar + 1e-9f);
          if (g < min_s1_g) min_s1_g = g;
          up_r[k] = yr;
        }
      }
    } else {
      /* Mode 2: Fast Transient Peak Shaver (ultra-fast 0.05ms atk / 5ms rel stereo-linked at 4x) */
      float s1_atk = m->c_s1_atk;
      float s1_rel = m->c_s1_rel;
      float s1_thresh = m->c_s1_thresh;
      float max_cut_lin = m->c_max_cut;
      for (int k = 0; k < 4; k++) {
        float pk = fmaxf(fabsf(up_l[k]), fabsf(up_r[k]));
        float tgt = (pk > s1_thresh && pk > 1e-6f) ? fmaxf(max_cut_lin, s1_thresh / pk) : 1.0f;
        if (tgt < m->s1_env) m->s1_env += s1_atk * (tgt - m->s1_env);
        else m->s1_env += s1_rel * (tgt - m->s1_env);
        m->s1_env = hr_clampf(m->s1_env, max_cut_lin, 1.0f);
        if (m->s1_env < min_s1_g) min_s1_g = m->s1_env;
        up_l[k] *= m->s1_env;
        up_r[k] *= m->s1_env;
      }
    }
    in_l = hr_os4_downsample(&m->os_l, up_l);
    in_r = hr_os4_downsample(&m->os_r, up_r);
    s1_gr_db = (min_s1_g >= 1.0f) ? 0.0f : hr_lin2db(min_s1_g); /* lin2db(1) == 0 exactly */
    if (s1_gr_db > 0.0f) s1_gr_db = 0.0f;
  } else {
    m->s1_env = 1.0f;
  }
  m->stage1_gr_db = s1_gr_db;

  /* Stage 2: True 4x polyphase inter-sample peak detection (catches sinc ISP ringing) */
  float det_l[4], det_r[4];
  hr_os4_upsample(&m->det_os_l, in_l, det_l);
  hr_os4_upsample(&m->det_os_r, in_r, det_r);
  float inst_pk = fmaxf(fabsf(in_l), fabsf(in_r));
  for (int k = 0; k < 4; k++) {
    float p = fmaxf(fabsf(det_l[k]), fabsf(det_r[k]));
    if (p > inst_pk) inst_pk = p;
  }

  /* Write lookahead ring buffer & peak-hold window */
  m->buf_l[m->wp] = in_l;
  m->buf_r[m->wp] = in_r;

  /* Sliding-window max over the last delay_samps peaks (this one included) so gain never releases
   * before the transient exits. Monotonic deque: same maximum as a full scan, O(1) amortized. */
  {
    uint32_t t = m->t_now++;
    while (m->dq_tail != m->dq_head && m->dq_val[(m->dq_tail - 1u) % HR_LOOKAHEAD_MAX] <= inst_pk) m->dq_tail--;
    m->dq_val[m->dq_tail % HR_LOOKAHEAD_MAX] = inst_pk;
    m->dq_pos[m->dq_tail % HR_LOOKAHEAD_MAX] = t;
    m->dq_tail++;
    uint32_t span = (uint32_t)(m->delay_samps > 1 ? m->delay_samps : 1);
    while (t - m->dq_pos[m->dq_head % HR_LOOKAHEAD_MAX] >= span) m->dq_head++;
  }
  float win_pk = m->dq_val[m->dq_head % HR_LOOKAHEAD_MAX];

  /* Target -0.22 dB margin under ceiling so band-limited ISP reconstruction never breaches ceiling_db */
  float tp_target_ceil = ceil_lin * 0.975f;
  float target_g = (win_pk > tp_target_ceil && win_pk > 1e-6f) ? (tp_target_ceil / win_pk) : 1.0f;

  /* Dual-stage IRC-style adaptive release + fast lookahead attack (reaches target within delay) */
  float atk = m->c_atk;
  float fast_rel = m->c_fast_rel;
  float slow_rel = m->c_slow_rel;

  if (target_g < m->slow_env) m->slow_env += m->c_slow_atk * (target_g - m->slow_env);
  else m->slow_env += slow_rel * (target_g - m->slow_env);

  float eff_target = fminf(target_g, hr_lerp(1.0f, m->slow_env, 0.35f));
  if (eff_target < m->gain_env) m->gain_env += atk * (eff_target - m->gain_env);
  else m->gain_env += fast_rel * (eff_target - m->gain_env);

  int rp = m->wp - m->delay_samps;
  if (rp < 0) rp += HR_LOOKAHEAD_MAX;
  m->wp = (m->wp + 1) % HR_LOOKAHEAD_MAX;

  float out_l = m->buf_l[rp] * m->gain_env;
  float out_r = m->buf_r[rp] * m->gain_env;

  /* 4x Oversampled True-Peak Safety Ceiling (strict <= ceiling_db dBTP with zero aliasing) */
  float safety_g = 1.0f;
  float up_out_l[4], up_out_r[4];
  hr_os4_upsample(&m->out_os_l, out_l, up_out_l);
  hr_os4_upsample(&m->out_os_r, out_r, up_out_r);
  float safe_ceil = ceil_lin * 0.985f;
  float knee = safe_ceil * 0.96f;
  float head = safe_ceil - knee;
  if (head > 1e-6f) {
    for (int k = 0; k < 4; k++) {
      float al = fabsf(up_out_l[k]);
      if (al > knee) {
        float s = (up_out_l[k] > 0.0f) ? 1.0f : -1.0f;
        float yl = s * (knee + head * tanhf((al - knee) / head));
        safety_g = fminf(safety_g, fabsf(yl) / (al + 1e-9f));
        up_out_l[k] = yl;
      }
      float ar = fabsf(up_out_r[k]);
      if (ar > knee) {
        float s = (up_out_r[k] > 0.0f) ? 1.0f : -1.0f;
        float yr = s * (knee + head * tanhf((ar - knee) / head));
        safety_g = fminf(safety_g, fabsf(yr) / (ar + 1e-9f));
        up_out_r[k] = yr;
      }
    }
  }
  out_l = hr_os4_downsample(&m->out_os_l, up_out_l);
  out_r = hr_os4_downsample(&m->out_os_r, up_out_r);
  /* Final hard sample guard at ceil_lin */
  out_l = hr_clampf(out_l, -ceil_lin, ceil_lin);
  out_r = hr_clampf(out_r, -ceil_lin, ceil_lin);

  float s2_g = m->gain_env * safety_g;
  m->stage2_gr_db = (s2_g >= 1.0f) ? 0.0f : hr_lin2db(s2_g); /* lin2db(>= 1) clamps to 0 below anyway */
  if (m->stage2_gr_db > 0.0f) m->stage2_gr_db = 0.0f;
  m->gr_db = m->stage1_gr_db + m->stage2_gr_db;
  *l = out_l;
  *r = out_r;
}

static inline void hr_max_process(hr_maximizer *m, float *l, float *r, float sr,
                                  float thresh_db, float ceiling_db, float release_ms, int rel_mode) {
  hr_max_process_ex(m, l, r, sr, thresh_db, ceiling_db, release_ms, rel_mode, 0, 0.0f);
}

/* ---- 32-Band Real-Time Spectrum, LUFS & Tonal Balance Analyzer ---- */
static const float HR_SPEC_FREQS[HR_SPEC_BANDS] = {
  25.0f, 32.0f, 40.0f, 50.0f, 63.0f, 80.0f, 100.0f, 125.0f,
  160.0f, 200.0f, 250.0f, 315.0f, 400.0f, 500.0f, 630.0f, 800.0f,
  1000.0f, 1250.0f, 1600.0f, 2000.0f, 2500.0f, 3150.0f, 4000.0f, 5000.0f,
  6300.0f, 8000.0f, 10000.0f, 12500.0f, 14000.0f, 16000.0f, 17500.0f, 19000.0f
};

typedef struct {
  hr_biquad bp[HR_SPEC_BANDS];
  hr_biquad k_shelf_l, k_hp_l, k_shelf_r, k_hp_r;
  float band_env[HR_SPEC_BANDS];
  float band_db[HR_SPEC_BANDS];
  float peak_l, peak_r;
  float tp_hist_l[4], tp_hist_r[4];
  float rms_l, rms_r;
  float lufs_m_sq;
  float lufs_s_sq;
  float lufs_momentary;
  float lufs_short;
  float corr_num, corr_den_l, corr_den_r;
  float correlation;
  float width;
  float tonal_4[4]; /* Low, Low-Mid, High-Mid, High dB */
  /* Precomputed ballistics coefficients & decimation counter */
  float pk_dec, rms_c, lufs_m_c, lufs_s_c, spec_c;
  uint32_t dec_ctr;
  /* AI Assistant accumulation buffer (non-LLM DSP live-listening) */
  int ai_listening;      /* 0=off, 1=quick (~3s), 2=full (~15s / manual stop) */
  int ai_samples;
  int ai_target_samples;
  double ai_band_acc[HR_SPEC_BANDS];
  double ai_lufs_acc;
  double ai_rms_acc;
  double ai_corr_acc;
  double ai_peak_max;
  float ai_crest_db;
  float ai_sib_ratio;
} hr_analyzer;

static inline void hr_analyzer_init(hr_analyzer *a, float sr) {
  memset(a, 0, sizeof(*a));
  for (int i = 0; i < HR_SPEC_BANDS; i++) {
    hr_bq_bp(&a->bp[i], sr, HR_SPEC_FREQS[i], 3.2f);
    a->band_db[i] = -90.0f;
  }
  /* ITU-R BS.1770 K-weighting approximation */
  hr_bq_highshelf(&a->k_shelf_l, sr, 1681.0f, 0.707f, 4.0f);
  hr_bq_highshelf(&a->k_shelf_r, sr, 1681.0f, 0.707f, 4.0f);
  hr_bq_hp(&a->k_hp_l, sr, 38.0f, 0.5f);
  hr_bq_hp(&a->k_hp_r, sr, 38.0f, 0.5f);
  a->pk_dec = hr_onepole_coeff(0.18f, sr);
  a->rms_c = hr_onepole_coeff(0.12f, sr);
  a->lufs_m_c = hr_onepole_coeff(0.40f, sr);
  a->lufs_s_c = hr_onepole_coeff(3.00f, sr);
  a->spec_c = hr_onepole_coeff(0.06f, sr);
  a->lufs_momentary = -70.0f;
  a->lufs_short = -70.0f;
  a->correlation = 1.0f;
  a->ai_target_samples = (int)(sr * 2.5f);
}

static inline void hr_analyzer_start_ai_mode(hr_analyzer *a, float sr, int mode) {
  a->ai_listening = (mode == 2) ? 2 : 1;
  a->ai_samples = 0;
  float secs = (mode == 2) ? 15.0f : 3.0f;
  a->ai_target_samples = (int)(sr * secs);
  memset(a->ai_band_acc, 0, sizeof(a->ai_band_acc));
  a->ai_lufs_acc = 0.0;
  a->ai_rms_acc = 0.0;
  a->ai_corr_acc = 0.0;
  a->ai_peak_max = 0.0;
  a->ai_crest_db = 0.0f;
  a->ai_sib_ratio = 0.0f;
}

static inline void hr_analyzer_start_ai(hr_analyzer *a, float sr) {
  hr_analyzer_start_ai_mode(a, sr, 1);
}

static inline void hr_analyzer_cancel_ai(hr_analyzer *a) {
  a->ai_listening = 0;
  a->ai_samples = 0;
}

static inline void hr_analyzer_push(hr_analyzer *a, float l, float r, float sr) {
  (void)sr;
  l = hr_flush_denorm(l);
  r = hr_flush_denorm(r);

  /* 4x Catmull-Rom inter-sample true-peak tracking */
  a->tp_hist_l[0] = a->tp_hist_l[1]; a->tp_hist_l[1] = a->tp_hist_l[2]; a->tp_hist_l[2] = a->tp_hist_l[3]; a->tp_hist_l[3] = l;
  a->tp_hist_r[0] = a->tp_hist_r[1]; a->tp_hist_r[1] = a->tp_hist_r[2]; a->tp_hist_r[2] = a->tp_hist_r[3]; a->tp_hist_r[3] = r;
  float al = hr_catmull_peak4(a->tp_hist_l);
  float ar = hr_catmull_peak4(a->tp_hist_r);

  float pk_dec = a->pk_dec;
  float rms_c = a->rms_c;
  float lufs_m_c = a->lufs_m_c;
  float lufs_s_c = a->lufs_s_c;
  float spec_c = a->spec_c;

  a->peak_l = hr_flush_denorm((al > a->peak_l) ? al : (a->peak_l + pk_dec * (al - a->peak_l)));
  a->peak_r = hr_flush_denorm((ar > a->peak_r) ? ar : (a->peak_r + pk_dec * (ar - a->peak_r)));
  a->rms_l = hr_flush_denorm(a->rms_l + rms_c * (l * l - a->rms_l));
  a->rms_r = hr_flush_denorm(a->rms_r + rms_c * (r * r - a->rms_r));

  /* K-weighted LUFS */
  float kl = hr_bq_proc(&a->k_hp_l, hr_bq_proc(&a->k_shelf_l, l));
  float kr = hr_bq_proc(&a->k_hp_r, hr_bq_proc(&a->k_shelf_r, r));
  float ksq = kl * kl + kr * kr;
  a->lufs_m_sq = hr_flush_denorm(a->lufs_m_sq + lufs_m_c * (ksq - a->lufs_m_sq));
  a->lufs_s_sq = hr_flush_denorm(a->lufs_s_sq + lufs_s_c * (ksq - a->lufs_s_sq));

  /* Correlation & Width (hold +1.0 cleanly on silence instead of dropping to 0.0) */
  a->corr_num = hr_flush_denorm(a->corr_num + rms_c * (l * r - a->corr_num));
  a->corr_den_l = hr_flush_denorm(a->corr_den_l + rms_c * (l * l - a->corr_den_l));
  a->corr_den_r = hr_flush_denorm(a->corr_den_r + rms_c * (r * r - a->corr_den_r));
  float den_sq = a->corr_den_l * a->corr_den_r;
  if (den_sq > 1e-12f) {
    a->correlation = hr_clampf(a->corr_num / (sqrtf(den_sq) + 1e-12f), -1.0f, 1.0f);
  }
  float mid_e = 0.5f * (l + r);
  float side_e = 0.5f * (l - r);
  float w_inst = fabsf(side_e) / (fabsf(mid_e) + fabsf(side_e) + 1e-6f);
  a->width = hr_flush_denorm(a->width + rms_c * (w_inst - a->width));

  /* 32-band filterbank (uses stereo-aware sum so wide/side content doesn't vanish) */
  float spec_in = 0.5f * (l + r) + 0.35f * (l - r);
  for (int i = 0; i < HR_SPEC_BANDS; i++) {
    float bv = hr_bq_proc(&a->bp[i], spec_in);
    float bsq = bv * bv;
    a->band_env[i] = hr_flush_denorm(a->band_env[i] + spec_c * (bsq - a->band_env[i]));
  }

  /* Decimate expensive log10f conversions to every 32 samples (~1.5 kHz @ 48 kHz) */
  if ((a->dec_ctr++ & 31u) == 0u) {
    a->lufs_momentary = (a->lufs_m_sq > 1e-10f) ? (-0.691f + 10.0f * log10f(a->lufs_m_sq)) : -70.0f;
    a->lufs_short = (a->lufs_s_sq > 1e-10f) ? (-0.691f + 10.0f * log10f(a->lufs_s_sq)) : -70.0f;
    for (int i = 0; i < HR_SPEC_BANDS; i++) {
      a->band_db[i] = (a->band_env[i] > 1e-10f) ? (10.0f * log10f(a->band_env[i]) + 9.0f) : -90.0f;
    }
    /* 4-band Tonal Balance averages in linear power (prevents silent bands dragging dB down) */
    float p0 = 0.0f, p1 = 0.0f, p2 = 0.0f, p3 = 0.0f;
    for (int i = 0; i < 10; i++) p0 += a->band_env[i];
    for (int i = 10; i < 19; i++) p1 += a->band_env[i];
    for (int i = 19; i < 25; i++) p2 += a->band_env[i];
    for (int i = 25; i < 32; i++) p3 += a->band_env[i];
    a->tonal_4[0] = (p0 > 1e-10f) ? (10.0f * log10f(p0 / 10.0f) + 9.0f) : -90.0f;
    a->tonal_4[1] = (p1 > 1e-10f) ? (10.0f * log10f(p1 / 9.0f)  + 9.0f) : -90.0f;
    a->tonal_4[2] = (p2 > 1e-10f) ? (10.0f * log10f(p2 / 6.0f)  + 9.0f) : -90.0f;
    a->tonal_4[3] = (p3 > 1e-10f) ? (10.0f * log10f(p3 / 7.0f)  + 9.0f) : -90.0f;
  }

  if (a->ai_listening) {
    for (int i = 0; i < HR_SPEC_BANDS; i++) a->ai_band_acc[i] += a->band_env[i];
    a->ai_lufs_acc += (double)ksq;
    a->ai_rms_acc += 0.5 * ((double)(l * l) + (double)(r * r));
    a->ai_corr_acc += (double)a->correlation;
    double pk = (double)fmaxf(al, ar);
    if (pk > a->ai_peak_max) a->ai_peak_max = pk;
    a->ai_samples++;
    if ((a->ai_samples & 255) == 0 && a->ai_samples > 0) {
      double inv = 1.0 / (double)a->ai_samples;
      /* True unweighted per-channel RMS for accurate crest factor (sine = 3.01 dB) */
      double rms = sqrt(a->ai_rms_acc * inv + 1e-12);
      a->ai_crest_db = hr_clampf((float)(20.0 * log10((a->ai_peak_max + 1e-9) / rms)), 0.0f, 24.0f);
      double sib = 0.0, mid = 0.0;
      for (int i = 22; i <= 26; i++) sib += a->ai_band_acc[i];
      for (int i = 13; i <= 19; i++) mid += a->ai_band_acc[i];
      a->ai_sib_ratio = hr_clampf((float)(sib / (mid + 1e-10)), 0.0f, 4.0f);
    }
  }
}

/* ---- Thread-Safe SPSC GUI Queue ---- */
enum {
  HR_MSG_NONE = 0,
  HR_MSG_PARAM = 1,
  HR_MSG_AI_START = 2,
  HR_MSG_AI_APPLY_NOW = 3,
  HR_MSG_RESET = 4,
  HR_MSG_AI_START_FULL = 5,
  HR_MSG_AI_CANCEL = 6,
  HR_MSG_PARAM_BEGIN = 7,
  HR_MSG_PARAM_END = 8
};

typedef struct {
  int type;
  int id;
  float value;
} hr_gui_msg;

typedef struct {
  hr_gui_msg buf[HR_GUI_Q_CAP];
  volatile uint32_t head;
  volatile uint32_t tail;
} hr_spsc_q;

static inline int hr_spsc_push(hr_spsc_q *q, hr_gui_msg m) {
  uint32_t h = q->head;
  uint32_t next = (h + 1) & HR_GUI_Q_MASK;
  if (next == q->tail) return 0;
  q->buf[h] = m;
  __sync_synchronize();
  q->head = next;
  return 1;
}

static inline int hr_spsc_pop(hr_spsc_q *q, hr_gui_msg *out) {
  uint32_t t = q->tail;
  if (t == q->head) return 0;
  *out = q->buf[t];
  __sync_synchronize();
  q->tail = (t + 1) & HR_GUI_Q_MASK;
  return 1;
}

/* ---- Zero-Latency 4-Band Bezier Tone-Shaping EQ (Airwindows BezEQ4, MIT) ----
 * Ported from Airwindows BezEQ4 (Copyright (c) Airwindows / Chris Johnson, MIT).
 * Complements HypnoRack's surgical biquad EQs with broad, phase-gentle Bezier curves.
 */
typedef struct {
  double hm_a[2][3], hm_b[2][3], hm_c[2][3], hm_d[2][3], hm_cy[3];
  double m_a[2][3],  m_b[2][3],  m_c[2][3],  m_d[2][3],  m_cy[3];
  double lm_a[2][3], lm_b[2][3], lm_c[2][3], lm_d[2][3], lm_cy[3];
  double sr;
  /* Curve coefficients for the last control values (4 pow + 3 quantizer divisions), recomputed only
   * when a control changes instead of every sample: bit-identical output. */
  float k_in[8];
  int k_ok;
  double high_gain, hmid_gain, lmid_gain, bass_gain;
  double hm_dr, hm_trim, m_dr, m_trim, lm_dr, lm_trim, high_q, mid_q, low_q;
} hr_bezeq4;

static inline void hr_bezeq4_init(hr_bezeq4 *q, double sr) {
  memset(q, 0, sizeof(*q));
  q->sr = (sr > 1000.0) ? sr : 44100.0;
}

static inline void hr_bezeq4_quant(double dr, double *out_dr, double *out_trim) {
  if (dr > 1.0) dr = 1.0;
  int stepped = (dr > 0.000001) ? (int)(1.0 / dr) : 999999;
  if (stepped < 1) stepped = 1;
  double qdr = 0.99999999 / (double)stepped;
  *out_dr = qdr;
  *out_trim = 1.0 - (qdr * ((double)stepped / ((double)stepped + 1.0)));
}

static inline void hr_bezeq4_process(
    hr_bezeq4 *q, float *io_l, float *io_r,
    float high, float hmid, float lmid, float bass,
    float high_f, float hmid_f, float lmid_f, float bass_f) {
  if (!q->k_ok || q->k_in[0] != high || q->k_in[1] != hmid || q->k_in[2] != lmid || q->k_in[3] != bass ||
      q->k_in[4] != high_f || q->k_in[5] != hmid_f || q->k_in[6] != lmid_f || q->k_in[7] != bass_f) {
    q->k_in[0] = high; q->k_in[1] = hmid; q->k_in[2] = lmid; q->k_in[3] = bass;
    q->k_in[4] = high_f; q->k_in[5] = hmid_f; q->k_in[6] = lmid_f; q->k_in[7] = bass_f;
    q->k_ok = 1;
    double a = hr_clampf(high, 0.0f, 1.0f);
    double b = hr_clampf(hmid, 0.0f, 1.0f);
    double c = hr_clampf(lmid, 0.0f, 1.0f);
    double d = hr_clampf(bass, 0.0f, 1.0f);
    double e = hr_clampf(high_f, 0.0f, 1.0f);
    double f = hr_clampf(hmid_f, 0.0f, 1.0f);
    double g = hr_clampf(lmid_f, 0.0f, 1.0f);
    double h = hr_clampf(bass_f, 0.0f, 1.0f);

    double overallscale = q->sr / 44100.0;
    double high_gain = (pow(a + 0.5, 3.0) + 2.0) * 0.3333333;
    double hmid_gain = (pow(b + 0.5, 3.0) + 2.0) * 0.3333333;
    double lmid_gain = (pow(c + 0.5, 3.0) + 2.0) * 0.3333333;
    double bass_gain = (pow(d + 0.5, 3.0) + 2.0) * 0.3333333;

    double treble_ref  = e - 0.3;
    double highmid_ref = f - 0.5;
    double lowmid_ref  = g - 0.7;
    double bass_ref    = h - 0.9;

    double hm_raw = 0.75 + treble_ref * 0.25;
    double lm_raw = 0.25 + bass_ref * 0.25;
    double m_raw  = (hm_raw + lm_raw + highmid_ref + lowmid_ref) * 0.25;

    double hm_dr, hm_trim, m_dr, m_trim, lm_dr, lm_trim;
    hr_bezeq4_quant(hm_raw / overallscale, &hm_dr, &hm_trim);
    hr_bezeq4_quant(m_raw  / overallscale, &m_dr,  &m_trim);
    hr_bezeq4_quant(lm_raw / overallscale, &lm_dr, &lm_trim);

    q->high_gain = high_gain; q->hmid_gain = hmid_gain; q->lmid_gain = lmid_gain; q->bass_gain = bass_gain;
    q->hm_dr = hm_dr; q->hm_trim = hm_trim; q->m_dr = m_dr; q->m_trim = m_trim; q->lm_dr = lm_dr; q->lm_trim = lm_trim;
    q->high_q = 0.84 + (highmid_ref - treble_ref) * 0.1666666;
    q->mid_q  = 0.84 + (lowmid_ref - highmid_ref) * 0.1666666;
    q->low_q  = 0.84 + (bass_ref - lowmid_ref) * 0.1666666;
  }
  const double high_gain = q->high_gain, hmid_gain = q->hmid_gain, lmid_gain = q->lmid_gain, bass_gain = q->bass_gain;
  const double hm_dr = q->hm_dr, hm_trim = q->hm_trim, m_dr = q->m_dr, m_trim = q->m_trim;
  const double lm_dr = q->lm_dr, lm_trim = q->lm_trim;
  const double high_q = q->high_q, mid_q = q->mid_q, low_q = q->low_q;

  double sL = (double)(*io_l);
  double sR = (double)(*io_r);

  for (int p = 0; p < 3; p++) {
    double highL = sL, highR = sR;
    q->hm_cy[p] += hm_dr;
    q->hm_a[0][p] += highL * hm_dr;
    q->hm_a[1][p] += highR * hm_dr;
    if (q->hm_cy[p] > hm_trim) {
      double sc = 0.5 - hm_dr * 0.082;
      q->hm_d[0][p] = q->hm_c[0][p]; q->hm_c[0][p] = q->hm_b[0][p]; q->hm_b[0][p] = q->hm_a[0][p] * sc; q->hm_a[0][p] = 0.0;
      q->hm_d[1][p] = q->hm_c[1][p]; q->hm_c[1][p] = q->hm_b[1][p]; q->hm_b[1][p] = q->hm_a[1][p] * sc; q->hm_a[1][p] = 0.0;
      q->hm_cy[p] = 0.0;
    }
    double X = q->hm_cy[p], omx = 1.0 - X;
    double hmidL = (q->hm_c[0][p] + q->hm_d[0][p] * omx * omx + q->hm_c[0][p] * 2.0 * omx * X + q->hm_b[0][p] * X * X) * high_q;
    double hmidR = (q->hm_c[1][p] + q->hm_d[1][p] * omx * omx + q->hm_c[1][p] * 2.0 * omx * X + q->hm_b[1][p] * X * X) * high_q;
    highL -= hmidL; highR -= hmidR;

    q->m_cy[p] += m_dr;
    q->m_a[0][p] += hmidL * m_dr;
    q->m_a[1][p] += hmidR * m_dr;
    if (q->m_cy[p] > m_trim) {
      double sc = 0.5 - m_dr * 0.082;
      q->m_d[0][p] = q->m_c[0][p]; q->m_c[0][p] = q->m_b[0][p]; q->m_b[0][p] = q->m_a[0][p] * sc; q->m_a[0][p] = 0.0;
      q->m_d[1][p] = q->m_c[1][p]; q->m_c[1][p] = q->m_b[1][p]; q->m_b[1][p] = q->m_a[1][p] * sc; q->m_a[1][p] = 0.0;
      q->m_cy[p] = 0.0;
    }
    X = q->m_cy[p]; omx = 1.0 - X;
    double lmidL = (q->m_c[0][p] + q->m_d[0][p] * omx * omx + q->m_c[0][p] * 2.0 * omx * X + q->m_b[0][p] * X * X) * mid_q;
    double lmidR = (q->m_c[1][p] + q->m_d[1][p] * omx * omx + q->m_c[1][p] * 2.0 * omx * X + q->m_b[1][p] * X * X) * mid_q;
    hmidL -= lmidL; hmidR -= lmidR;

    q->lm_cy[p] += lm_dr;
    q->lm_a[0][p] += lmidL * lm_dr;
    q->lm_a[1][p] += lmidR * lm_dr;
    if (q->lm_cy[p] > lm_trim) {
      double sc = 0.5 - lm_dr * 0.082;
      q->lm_d[0][p] = q->lm_c[0][p]; q->lm_c[0][p] = q->lm_b[0][p]; q->lm_b[0][p] = q->lm_a[0][p] * sc; q->lm_a[0][p] = 0.0;
      q->lm_d[1][p] = q->lm_c[1][p]; q->lm_c[1][p] = q->lm_b[1][p]; q->lm_b[1][p] = q->lm_a[1][p] * sc; q->lm_a[1][p] = 0.0;
      q->lm_cy[p] = 0.0;
    }
    X = q->lm_cy[p]; omx = 1.0 - X;
    double bassL = (q->lm_c[0][p] + q->lm_d[0][p] * omx * omx + q->lm_c[0][p] * 2.0 * omx * X + q->lm_b[0][p] * X * X) * low_q;
    double bassR = (q->lm_c[1][p] + q->lm_d[1][p] * omx * omx + q->lm_c[1][p] * 2.0 * omx * X + q->lm_b[1][p] * X * X) * low_q;
    lmidL -= bassL; lmidR -= bassR;

    sL = highL * high_gain + hmidL * hmid_gain + lmidL * lmid_gain + bassL * bass_gain;
    sR = highR * high_gain + hmidR * hmid_gain + lmidR * lmid_gain + bassR * bass_gain;
  }

  *io_l = (fabs(sL) < 1e-24) ? 0.0f : (float)sL;
  *io_r = (fabs(sR) < 1e-24) ? 0.0f : (float)sR;
}

#endif /* HR_DSP_COMMON_H */
