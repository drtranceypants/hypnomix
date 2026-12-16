/* Anti-aliasing helpers: 8x oversampled + antiderivative (ADAA) distortion, and
 * band-limited tables for oscillator 2. Included by hb_synth_core.h. */
#ifndef HB_ANTIALIAS_H
#define HB_ANTIALIAS_H
#include <math.h>

/* ---- 2x polyphase allpass half-band (stopband below -125 dB) ---- */
typedef struct { float x1[8], y1[8]; } hb_hb2;
static const float hb_hb_c1[8] = {0.026821928500042849f, 0.10246884956709115f, 0.21452753335977884f, 0.34783634038839445f,
                                  0.48944926864618477f, 0.63178012422399621f, 0.77372727863503521f, 0.92083232441000995f};
static const float hb_hb_c2[4] = {0.038540543221453324f, 0.15781481987813112f, 0.37365850734486133f, 0.73256662245536586f};
static const float hb_hb_c3[3] = {0.055012234589943892f, 0.24082503372810124f, 0.64457909898089105f};

static inline void hb_hb2_run(hb_hb2 *s, const float *c, int n, float *a, float *b) {
  int i;
  for (i = 0; i < n; i++) {
    float x = (i & 1) ? *b : *a;
    float y = c[i] * (x - s->y1[i]) + s->x1[i];
    s->x1[i] = x; s->y1[i] = y;
    if (i & 1) *b = y; else *a = y;
  }
}
static inline void hb_hb2_up(hb_hb2 *s, const float *c, int n, float in, float *out2) {
  float a = in, b = in;
  hb_hb2_run(s, c, n, &a, &b);
  out2[0] = a; out2[1] = b;
}
static inline float hb_hb2_down(hb_hb2 *s, const float *c, int n, const float *in2) {
  float a = in2[1], b = in2[0];
  hb_hb2_run(s, c, n, &a, &b);
  return 0.5f * (a + b);
}

/* ---- Distortion: f(u) and its antiderivative F(u), per mode ---- */
typedef struct { hb_hb2 up[2][3], dn[2][3]; double u1[2]; } hb_dist;

/* Rational tanh used throughout HypnoBass: x(27+x^2)/(27+9x^2), flat beyond |x|=3. */
static inline double hb_tanh_f(double x) {
  if (x > 3.0) return 1.0;
  if (x < -3.0) return -1.0;
  return x * (27.0 + x * x) / (27.0 + 9.0 * x * x);
}
static inline double hb_tanh_F(double x) {
  double a = fabs(x);
  if (a <= 3.0) return a * a / 18.0 + (4.0 / 3.0) * log(a * a + 3.0);
  return 0.5 + (4.0 / 3.0) * log(12.0) + (a - 3.0);
}
static inline double hb_dist_f(int mode, double u) {
  if (mode == 1) return u < -1.0 ? -1.0 : (u > 1.0 ? 1.0 : u);
  if (mode == 3) return hb_tanh_f(u > 0.0 ? u : 0.45 * u);
  if (mode == 4) return sin(u);
  return hb_tanh_f(u); /* soft (0) and warm (2) */
}
static inline double hb_dist_F(int mode, double u) {
  if (mode == 1) { double a = fabs(u); return a <= 1.0 ? 0.5 * a * a : a - 0.5; }
  if (mode == 3) return u > 0.0 ? hb_tanh_F(u) : hb_tanh_F(0.0) + (hb_tanh_F(0.45 * u) - hb_tanh_F(0.0)) / 0.45;
  if (mode == 4) return -cos(u);
  return hb_tanh_F(u);
}

/* One sample of one channel through the distortion curve, without audible aliasing.
 * Modes 0-4. (Mode 5, bitcrush, aliases on purpose and does not come through here.) */
static inline float hb_dist_os(hb_dist *d, int ch, int mode, float dd, float x) {
  double g = 1.0 + dd * 14.0, k = 1.0 + dd * 6.0;
  float s2[2], s4[4], s8[8];
  int i;
  hb_hb2_up(&d->up[ch][0], hb_hb_c1, 8, x, s2);
  for (i = 0; i < 2; i++) hb_hb2_up(&d->up[ch][1], hb_hb_c2, 4, s2[i], s4 + 2 * i);
  for (i = 0; i < 4; i++) hb_hb2_up(&d->up[ch][2], hb_hb_c3, 3, s4[i], s8 + 2 * i);
  for (i = 0; i < 8; i++) {
    double v = s8[i];
    double u = mode == 4 ? v * k : (mode == 2 ? v * g + 0.25 * dd * v * v : v * g);
    double u1 = d->u1[ch], du = u - u1;
    s8[i] = (float)(fabs(du) > 1e-5 ? (hb_dist_F(mode, u) - hb_dist_F(mode, u1)) / du : hb_dist_f(mode, 0.5 * (u + u1)));
    d->u1[ch] = u;
  }
  for (i = 0; i < 4; i++) s4[i] = hb_hb2_down(&d->dn[ch][2], hb_hb_c3, 3, s8 + 2 * i);
  for (i = 0; i < 2; i++) s2[i] = hb_hb2_down(&d->dn[ch][1], hb_hb_c2, 4, s4 + 2 * i);
  return hb_hb2_down(&d->dn[ch][0], hb_hb_c1, 8, s2);
}

/* ---- Oscillator 2 band-limited tables: triangle, saw, square, FM-sine ---- */
#define HB_O2_SIZE 2048
#define HB_O2_MIPS 19 /* half-octave steps from 512 harmonics down to 1 */
typedef struct { float t[4][HB_O2_MIPS][HB_O2_SIZE]; int harm[HB_O2_MIPS]; } hb_o2_tables;

static inline double hb_bessel_j(int n, double x) { /* small |x| series */
  double term = 1.0, sum;
  int m, an = n < 0 ? -n : n;
  for (m = 1; m <= an; m++) term *= 0.5 * x / m;
  sum = term;
  for (m = 1; m <= 20; m++) { term *= -(0.25 * x * x) / (m * (double)(m + an)); sum += term; }
  return (n < 0 && (an & 1)) ? -sum : sum;
}
static inline void hb_o2_build(hb_o2_tables *o) {
  static const double pi = 3.14159265358979323846;
  float sine[HB_O2_SIZE];
  int m, i, k, n;
  for (i = 0; i < HB_O2_SIZE; i++) sine[i] = (float)sin(2.0 * pi * i / HB_O2_SIZE);
  memset(o->t, 0, sizeof o->t);
  for (m = 0; m < HB_O2_MIPS; m++) {
    int h = (int)floor(512.0 / pow(2.0, 0.5 * m) + 1e-9);
    o->harm[m] = h < 1 ? 1 : h;
    for (k = 1; k <= o->harm[m]; k++) {
      float saw = (float)(-2.0 / (pi * k));
      float sqr = (k & 1) ? (float)(4.0 / (pi * k)) : 0.f;
      float tri = (k & 1) ? (float)(8.0 / (pi * pi * (double)k * k)) : 0.f;
      for (i = 0; i < HB_O2_SIZE; i++) {
        float sn = sine[(k * i) & (HB_O2_SIZE - 1)];
        o->t[0][m][i] += tri * sine[(k * i + HB_O2_SIZE / 4) & (HB_O2_SIZE - 1)];
        o->t[1][m][i] += saw * sn;
        o->t[2][m][i] += sqr * sn;
      }
    }
    /* sin(a + 1.5 sin 2a) = sum_n J_n(1.5) sin((1+2n) a) */
    for (n = -10; n <= 10; n++) {
      float amp = (float)hb_bessel_j(n, 1.5);
      k = 1 + 2 * n;
      if (k < 0) { k = -k; amp = -amp; }
      if (k > o->harm[m]) continue;
      for (i = 0; i < HB_O2_SIZE; i++) o->t[3][m][i] += amp * sine[(k * i) & (HB_O2_SIZE - 1)];
    }
  }
}
/* Mip whose top harmonic stays below Nyquist at dt cycles/sample, or -1 if even the fundamental does not. */
static inline int hb_o2_mip(const hb_o2_tables *o, float dt) {
  float hmax = dt > 1e-9f ? 0.5f / dt : 1e9f;
  int m;
  for (m = 0; m < HB_O2_MIPS; m++) if ((float)o->harm[m] <= hmax) return m;
  return -1;
}
static inline float hb_o2_read(const hb_o2_tables *o, int shape, int mip, float ph) {
  const float *tb;
  float fi, t, a0, a1, a2, a3;
  int i1;
  if (mip < 0) return 0.f;
  tb = o->t[shape][mip];
  fi = ph * (float)HB_O2_SIZE;
  i1 = (int)fi; t = fi - (float)i1;
  a0 = tb[(i1 - 1) & (HB_O2_SIZE - 1)]; a1 = tb[i1 & (HB_O2_SIZE - 1)];
  a2 = tb[(i1 + 1) & (HB_O2_SIZE - 1)]; a3 = tb[(i1 + 2) & (HB_O2_SIZE - 1)];
  return a1 + 0.5f * t * (a2 - a0 + t * (2.f * a0 - 5.f * a1 + 4.f * a2 - a3 + t * (3.f * (a1 - a2) + a3 - a0)));
}
#endif
