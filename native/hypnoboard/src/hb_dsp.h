/*
 * HypnoBoard — shared real-time DSP building blocks.
 * Header-only, C99/C11, no allocation, no locks, no I/O. Everything here is safe to call from the
 * audio thread. All state advances per sample, so output does not depend on the host block size.
 */
#ifndef HB_DSP_H
#define HB_DSP_H

#include <math.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

#define HB_PI     3.14159265358979323846f
#define HB_TWO_PI 6.28318530717958647692f

static inline float hb_clampf(float x, float a, float b) { return x < a ? a : (x > b ? b : x); }
static inline int   hb_clampi(int x, int a, int b) { return x < a ? a : (x > b ? b : x); }
static inline float hb_lerpf(float a, float b, float t) { return a + (b - a) * t; }
static inline float hb_db2lin(float db) { return expf(db * 0.11512925464970229f); }
static inline float hb_lin2db(float g) { return 20.0f * log10f(g > 1e-12f ? g : 1e-12f); }
/* exponential map 0..1 -> lo..hi */
static inline float hb_expmap(float t, float lo, float hi) { return lo * powf(hi / lo, hb_clampf(t, 0.0f, 1.0f)); }

/* ---------------- Denormal protection (FTZ/DAZ) ---------------- */
typedef struct { uint64_t saved; } hb_fpstate;
static inline hb_fpstate hb_ftz_begin(void) {
  hb_fpstate s; s.saved = 0;
#if defined(__aarch64__)
  uint64_t fpcr;
  __asm__ __volatile__("mrs %0, fpcr" : "=r"(fpcr));
  s.saved = fpcr;
  fpcr |= (1ull << 24); /* FZ */
  __asm__ __volatile__("msr fpcr, %0" : : "r"(fpcr));
#elif defined(__SSE__) || defined(__x86_64__)
  uint32_t csr;
  __asm__ __volatile__("stmxcsr %0" : "=m"(csr));
  s.saved = csr;
  csr |= 0x8040u; /* FTZ | DAZ */
  __asm__ __volatile__("ldmxcsr %0" : : "m"(csr));
#endif
  return s;
}
static inline void hb_ftz_end(hb_fpstate s) {
#if defined(__aarch64__)
  uint64_t fpcr = s.saved;
  __asm__ __volatile__("msr fpcr, %0" : : "r"(fpcr));
#elif defined(__SSE__) || defined(__x86_64__)
  uint32_t csr = (uint32_t)s.saved;
  __asm__ __volatile__("ldmxcsr %0" : : "m"(csr));
#else
  (void)s;
#endif
}
/* Belt-and-braces flush for feedback paths (works even when FTZ is unavailable) */
static inline float hb_undenorm(float x) { return (fabsf(x) < 1e-20f) ? 0.0f : x; }

/* ---------------- Arena (pre-allocated per-slot memory carving) ----------------
 * With p == NULL the arena only measures (returns NULL, counts bytes). */
typedef struct { uint8_t *p; size_t used, cap; } hb_arena;
static inline void *hb_arena_take(hb_arena *a, size_t bytes) {
  size_t off = (a->used + 15u) & ~(size_t)15u;
  if (off + bytes > a->cap) { a->used = a->cap; return NULL; }
  a->used = off + bytes;
  return a->p ? (void *)(a->p + off) : NULL;
}
static inline float *hb_arena_floats(hb_arena *a, int n) { return (float *)hb_arena_take(a, (size_t)n * sizeof(float)); }
static inline int hb_secs(float sr, float seconds) { return (int)(sr * seconds) + 8; }

/* ---------------- Waveshapers ---------------- */
static inline float hb_tanh(float x) { /* rational tanh, exact saturation at |x|>=3 */
  if (x > 3.0f) return 1.0f;
  if (x < -3.0f) return -1.0f;
  float x2 = x * x;
  return x * (27.0f + x2) / (27.0f + 9.0f * x2);
}
static inline float hb_softclip(float x) { return x / (1.0f + fabsf(x)); }
static inline float hb_cubic_clip(float x) { /* smooth hard clip, saturates at +-1 for |x|>=1.5 */
  x = hb_clampf(x, -1.5f, 1.5f);
  return x - 0.148148148f * x * x * x;
}

enum { HB_SH_TANH = 0, HB_SH_ASYM, HB_SH_HARD, HB_SH_GERM, HB_SH_LED, HB_SH_MOSFET, HB_SH_SOFT };
static inline float hb_shape(int kind, float x) {
  switch (kind) {
    case HB_SH_ASYM:   return x >= 0.0f ? hb_tanh(x) : 0.72f * hb_tanh(x * 1.388f);
    case HB_SH_HARD:   return hb_cubic_clip(x * 1.2f);
    case HB_SH_GERM: { float b = 0.18f; return 1.25f * (hb_tanh(x * 0.75f + b) - hb_tanh(b)); }
    case HB_SH_LED:    return 1.6f * hb_cubic_clip(x * 0.6f);
    case HB_SH_MOSFET: return 0.55f * hb_tanh(x) + 0.45f * hb_softclip(x * 1.4f) * 1.2f;
    case HB_SH_SOFT:   return hb_softclip(x);
    default:           return hb_tanh(x);
  }
}

/* ---------------- RNG ---------------- */
typedef struct { uint32_t s; } hb_rng;
static inline float hb_rng_f(hb_rng *r) { /* uniform [-1, 1) */
  uint32_t x = r->s ? r->s : 0x9E3779B9u;
  x ^= x << 13; x ^= x >> 17; x ^= x << 5;
  r->s = x;
  return (float)(int32_t)x * (1.0f / 2147483648.0f);
}

/* ---------------- One-pole filters ---------------- */
typedef struct { float a, y; } hb_op;
static inline void hb_op_set(hb_op *o, float fc, float sr) {
  fc = hb_clampf(fc, 1.0f, 0.45f * sr);
  o->a = 1.0f - expf(-HB_TWO_PI * fc / sr);
}
static inline float hb_op_lp(hb_op *o, float x) { o->y += o->a * (x - o->y); o->y = hb_undenorm(o->y); return o->y; }
static inline float hb_op_hp(hb_op *o, float x) { return x - hb_op_lp(o, x); }

/* DC blocker */
typedef struct { float x1, y1, r; } hb_dc;
static inline void hb_dc_set(hb_dc *d, float sr) { d->r = 1.0f - (HB_TWO_PI * 15.0f / sr); }
static inline float hb_dc_run(hb_dc *d, float x) { float y = x - d->x1 + d->r * d->y1; d->x1 = x; d->y1 = hb_undenorm(y); return y; }

/* Padé tan approximation, accurate for 0..~1.2 rad */
static inline float hb_tan(float x) { float x2 = x * x; return x * (15.0f - x2) / (15.0f - 6.0f * x2); }

/* ---------------- TPT state-variable filter (Cytomic) ---------------- */
typedef struct { float g, k, a1, a2, a3, ic1, ic2; } hb_svf;
static inline void hb_svf_set(hb_svf *f, float fc, float q, float sr) {
  fc = hb_clampf(fc, 10.0f, 0.42f * sr);
  float w = HB_PI * fc / sr;
  f->g = (w < 1.0f) ? hb_tan(w) : tanf(w);
  f->k = 1.0f / hb_clampf(q, 0.3f, 40.0f);
  f->a1 = 1.0f / (1.0f + f->g * (f->g + f->k));
  f->a2 = f->g * f->a1;
  f->a3 = f->g * f->a2;
}
static inline void hb_svf_copy_coefs(hb_svf *dst, const hb_svf *src) {
  dst->g = src->g; dst->k = src->k; dst->a1 = src->a1; dst->a2 = src->a2; dst->a3 = src->a3;
}
static inline void hb_svf_tick(hb_svf *f, float x, float *lp, float *bp, float *hp) {
  float v3 = x - f->ic2;
  float v1 = f->a1 * f->ic1 + f->a2 * v3;
  float v2 = f->ic2 + f->a2 * f->ic1 + f->a3 * v3;
  f->ic1 = hb_undenorm(2.0f * v1 - f->ic1);
  f->ic2 = hb_undenorm(2.0f * v2 - f->ic2);
  if (lp) *lp = v2;
  if (bp) *bp = v1;
  if (hp) *hp = x - f->k * v1 - v2;
}

/* ---------------- RBJ biquad (TDF-II) ---------------- */
enum { HB_BQ_LP = 0, HB_BQ_HP, HB_BQ_BP, HB_BQ_PEAK, HB_BQ_LSHELF, HB_BQ_HSHELF };
typedef struct { float b0, b1, b2, a1, a2, z1, z2; } hb_bq;
static inline void hb_bq_set(hb_bq *q, int type, float fc, float Q, float gdb, float sr) {
  fc = hb_clampf(fc, 10.0f, 0.45f * sr);
  float A = powf(10.0f, gdb / 40.0f), w = HB_TWO_PI * fc / sr, cw = cosf(w), sw = sinf(w);
  float al = sw / (2.0f * (Q > 0.05f ? Q : 0.05f));
  float b0 = 1, b1 = 0, b2 = 0, a0 = 1, a1 = 0, a2 = 0;
  switch (type) {
    case HB_BQ_LP: b0 = (1 - cw) * 0.5f; b1 = 1 - cw; b2 = b0; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HB_BQ_HP: b0 = (1 + cw) * 0.5f; b1 = -(1 + cw); b2 = b0; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HB_BQ_BP: b0 = al; b1 = 0; b2 = -al; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HB_BQ_PEAK: b0 = 1 + al * A; b1 = -2 * cw; b2 = 1 - al * A; a0 = 1 + al / A; a1 = -2 * cw; a2 = 1 - al / A; break;
    case HB_BQ_LSHELF: { float s = 2 * sqrtf(A) * al;
      b0 = A * ((A + 1) - (A - 1) * cw + s); b1 = 2 * A * ((A - 1) - (A + 1) * cw); b2 = A * ((A + 1) - (A - 1) * cw - s);
      a0 = (A + 1) + (A - 1) * cw + s; a1 = -2 * ((A - 1) + (A + 1) * cw); a2 = (A + 1) + (A - 1) * cw - s; } break;
    case HB_BQ_HSHELF: { float s = 2 * sqrtf(A) * al;
      b0 = A * ((A + 1) + (A - 1) * cw + s); b1 = -2 * A * ((A - 1) + (A + 1) * cw); b2 = A * ((A + 1) + (A - 1) * cw - s);
      a0 = (A + 1) - (A - 1) * cw + s; a1 = 2 * ((A - 1) - (A + 1) * cw); a2 = (A + 1) - (A - 1) * cw - s; } break;
    default: break;
  }
  q->b0 = b0 / a0; q->b1 = b1 / a0; q->b2 = b2 / a0; q->a1 = a1 / a0; q->a2 = a2 / a0;
}
static inline float hb_bq_run(hb_bq *q, float x) {
  float y = q->b0 * x + q->z1;
  q->z1 = hb_undenorm(q->b1 * x - q->a1 * y + q->z2);
  q->z2 = hb_undenorm(q->b2 * x - q->a2 * y);
  return y;
}

/* ---------------- Delay line ---------------- */
typedef struct { float *buf; int len, w; } hb_dly;
static inline void hb_dly_attach(hb_dly *d, float *buf, int len) { d->buf = buf; d->len = len; d->w = 0; }
static inline void hb_dly_write(hb_dly *d, float x) {
  d->buf[d->w] = x;
  if (++d->w >= d->len) d->w = 0;
}
/* read `del` samples behind the most recent write (del >= 1) */
static inline float hb_dly_read_i(const hb_dly *d, int del) {
  int i = d->w - del;
  while (i < 0) i += d->len;
  return d->buf[i];
}
static inline float hb_dly_read(const hb_dly *d, float del) { /* 4-point Hermite */
  del = hb_clampf(del, 1.0f, (float)(d->len - 3));
  int di = (int)del;
  float t = del - (float)di;
  int i = d->w - di;
  if (i < 0) i += d->len;
  int i0 = i + 1; if (i0 >= d->len) i0 -= d->len;
  int i2 = i - 1; if (i2 < 0) i2 += d->len;
  int i3 = i2 - 1; if (i3 < 0) i3 += d->len;
  float y0 = d->buf[i0], y1 = d->buf[i], y2 = d->buf[i2], y3 = d->buf[i3];
  float c1 = 0.5f * (y2 - y0);
  float c2 = y0 - 2.5f * y1 + 2.0f * y2 - 0.5f * y3;
  float c3 = 0.5f * (y3 - y0) + 1.5f * (y1 - y2);
  return ((c3 * t + c2) * t + c1) * t + y1;
}
static inline float hb_dly_read_lin(const hb_dly *d, float del) {
  del = hb_clampf(del, 1.0f, (float)(d->len - 2));
  int di = (int)del;
  float t = del - (float)di;
  return hb_lerpf(hb_dly_read_i(d, di), hb_dly_read_i(d, di + 1), t);
}

/* Schroeder allpass built on a delay line */
static inline float hb_ap_run(hb_dly *d, int del, float g, float x) {
  float z = hb_dly_read_i(d, del);
  float v = x + g * z;
  hb_dly_write(d, hb_undenorm(v));
  return z - g * v;
}
/* First-order allpass with break frequency (phasers / spring dispersion) */
typedef struct { float x1, y1; } hb_ap1;
static inline float hb_ap1_coef(float fc, float sr) { float w = hb_tan(hb_clampf(HB_PI * fc / sr, 1e-4f, 1.2f)); return (w - 1.0f) / (w + 1.0f); }
static inline float hb_ap1_run(hb_ap1 *s, float a, float x) {
  float y = a * x + s->x1 - a * s->y1;
  s->x1 = x; s->y1 = hb_undenorm(y);
  return y;
}

/* ---------------- LFO ---------------- */
static inline float hb_fsin01(float ph) { /* sin(2*pi*ph), ph in [0,1); parabolic, |err| < 0.001 */
  float x = ph - floorf(ph);
  x = x < 0.5f ? x : x - 1.0f;           /* -0.5..0.5 */
  float y = 8.0f * x - 16.0f * x * fabsf(x); /* -1..1 */
  return 0.225f * (y * fabsf(y) - y) + y;
}
static inline float hb_tri01(float ph) { float x = ph - floorf(ph); return x < 0.5f ? 4.0f * x - 1.0f : 3.0f - 4.0f * x; }
static inline float hb_phase_adv(float ph, float hz, float isr) { ph += hz * isr; return ph >= 1.0f ? ph - floorf(ph) : ph; }

/* ---------------- Envelope follower ---------------- */
typedef struct { float att, rel, env; } hb_env;
static inline void hb_env_set(hb_env *e, float att_ms, float rel_ms, float sr) {
  e->att = 1.0f - expf(-1.0f / (0.001f * att_ms * sr + 1.0f));
  e->rel = 1.0f - expf(-1.0f / (0.001f * rel_ms * sr + 1.0f));
}
static inline float hb_env_run(hb_env *e, float x) {
  float a = fabsf(x);
  e->env += (a > e->env ? e->att : e->rel) * (a - e->env);
  e->env = hb_undenorm(e->env);
  return e->env;
}

/* ---------------- Granular pitch shifter (2 Hann-crossfaded taps on a shared delay line) ---------------- */
typedef struct { float ph, win; } hb_grain;
static inline void hb_grain_set(hb_grain *g, float win_samples) { g->win = win_samples; }
/* ratio: 2 = +12 st, 0.5 = -12 st, -1 = reverse. Uses the shared line `d` (caller writes input first). */
static inline float hb_grain_run(hb_grain *g, const hb_dly *d, float ratio) {
  float W = g->win;
  g->ph += (1.0f - ratio) / W;
  g->ph -= floorf(g->ph);
  float p2 = g->ph + 0.5f; p2 -= floorf(p2);
  float s1 = hb_fsin01(g->ph * 0.5f), s2 = hb_fsin01(p2 * 0.5f);
  return hb_dly_read_lin(d, 2.0f + g->ph * W) * s1 * s1 + hb_dly_read_lin(d, 2.0f + p2 * W) * s2 * s2;
}
static inline float hb_semis(float st) { return powf(2.0f, st / 12.0f); }

/* ---------------- Polyphase-IIR halfband oversampler (minimum-phase, no lookahead) ----------------
 * 8th-order (4+4 allpass) halfband, z^-2 sections, run at the oversampled rate. */
typedef struct { float x1[4], x2[4], y1[4], y2[4]; } hb_apchain;
typedef struct { hb_apchain a, b; float oldb; } hb_halfband;
static const float hb_hb_ca[4] = {0.07711507983241622f, 0.4820706250610472f, 0.7968204713315797f, 0.9412514277740471f};
static const float hb_hb_cb[4] = {0.2659685265210946f, 0.6651041532634957f, 0.8841015085506159f, 0.9820054141886075f};
static inline float hb_apchain_run(hb_apchain *c, const float *co, float x) {
  for (int i = 0; i < 4; i++) {
    float y = c->x2[i] + (x - c->y2[i]) * co[i];
    c->x2[i] = c->x1[i]; c->x1[i] = x;
    c->y2[i] = c->y1[i]; c->y1[i] = hb_undenorm(y);
    x = y;
  }
  return x;
}
static inline float hb_halfband_run(hb_halfband *h, float x) {
  float out = (hb_apchain_run(&h->a, hb_hb_ca, x) + h->oldb) * 0.5f;
  h->oldb = hb_apchain_run(&h->b, hb_hb_cb, x);
  return out;
}
/* Upsampling pair: exactly hb_halfband_run(h, x) then hb_halfband_run(h, 0), with the zero-stuffed half
 * skipped. The up-sampler only ever sees (x, 0) pairs from zeroed (memset) state, so the odd phase of every
 * z^-2 section stays exactly +0: after each pair x1 = y1 = oldb = 0, x2 / y2 hold the even phase. Running the
 * even phase alone (and writing back the same state) halves the up-sampling work, bit-identically. */
static inline void hb_apchain_even(hb_apchain *c, const float *co, float x, float *out) {
  for (int i = 0; i < 4; i++) {
    float y = c->x2[i] + (x - c->y2[i]) * co[i];
    c->x2[i] = x; c->x1[i] = 0.0f;
    c->y2[i] = hb_undenorm(y); c->y1[i] = 0.0f;
    x = y;
  }
  *out = x;
}
static inline void hb_halfband_up2(hb_halfband *h, float x, float *u0, float *u1) {
  float ya, yb;
  hb_apchain_even(&h->a, hb_hb_ca, x, &ya);
  hb_apchain_even(&h->b, hb_hb_cb, x, &yb);
  *u0 = (ya + h->oldb) * 0.5f;   /* oldb is the odd-phase (+0) b output of the previous pair */
  *u1 = (0.0f + yb) * 0.5f;      /* odd-phase a output is +0 */
  h->oldb = 0.0f;
}
/* Decimating pair: the value hb_halfband_run(h, x0) then hb_halfband_run(h, x1) returns. The z^-2 sections keep
 * the even and odd phases independent, and the first (discarded) output is the only reader of the a-chain even
 * phase and the b-chain odd phase, so only a(odd) and b(even) are run: half the work, same returned samples. */
static inline float hb_halfband_dn2(hb_halfband *h, float x0, float x1) {
  float ya, yb;
  hb_apchain_even(&h->b, hb_hb_cb, x0, &yb);
  hb_apchain_even(&h->a, hb_hb_ca, x1, &ya);
  return (ya + yb) * 0.5f;
}
/* One channel of a 1x/2x/4x memoryless-shaper oversampler */
typedef struct { hb_halfband up[2], dn[2]; } hb_os;
typedef float (*hb_shaper_fn)(float x, const void *arg);
static inline float hb_os_run(hb_os *o, int factor, float x, hb_shaper_fn fn, const void *arg) {
  if (factor <= 1) return fn(x, arg);
  if (factor == 2) {
    float u0, u1;
    hb_halfband_up2(&o->up[0], 2.0f * x, &u0, &u1);
    float f0 = fn(u0, arg), f1 = fn(u1, arg);
    return hb_halfband_dn2(&o->dn[0], f0, f1);
  }
  /* 4x: two cascaded 2x stages */
  float u[2];
  hb_halfband_up2(&o->up[0], 2.0f * x, &u[0], &u[1]);
  float d1[2];
  for (int i = 0; i < 2; i++) {
    float v0, v1;
    hb_halfband_up2(&o->up[1], 2.0f * u[i], &v0, &v1);
    float f0 = fn(v0, arg), f1 = fn(v1, arg);
    d1[i] = hb_halfband_dn2(&o->dn[1], f0, f1);
  }
  return hb_halfband_dn2(&o->dn[0], d1[0], d1[1]);
}

/* Per-sample parameter smoother (one-pole). Snaps to the first value it sees after init. */
typedef struct { float y, a; int init; } hb_smooth;
static inline void hb_smooth_set(hb_smooth *s, float ms, float sr) { s->a = 1.0f - expf(-1.0f / (0.001f * ms * sr)); }
static inline float hb_smooth_run(hb_smooth *s, float x) {
  if (!s->init) { s->y = x; s->init = 1; }
  s->y += s->a * (x - s->y);
  return s->y;
}

/* Tilt EQ (one-pole split at ~800 Hz) */
typedef struct { hb_op lp; } hb_tilt;

#endif /* HB_DSP_H */
