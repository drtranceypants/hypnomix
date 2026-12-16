/*
 * hx_jam_resampler.h — streaming polyphase windowed-sinc sample-rate converter
 * for HypnoJam (host rate <-> 48 kHz MRT3 rate).
 *
 * - Kaiser-windowed sinc, ~80 dB stopband. Passband to 20 kHz (or 90% of the
 *   lower Nyquist when that is lower, e.g. 19.8 kHz at 44.1 kHz). Stopband
 *   starts at the lower of the two Nyquist frequencies, so nothing above it
 *   folds back into the audio band.
 * - 256 phases with linear interpolation between neighbouring phase tables
 *   (any ratio, including 44.1 <-> 48 kHz, with < -90 dB phase error).
 * - Tables and history are allocated by hx_rs_design() (call it from
 *   activate(), never from process()). push/emit do no allocation and no
 *   system calls.
 */
#ifndef HX_JAM_RESAMPLER_H
#define HX_JAM_RESAMPLER_H

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define HX_RS_PHASES 256
#define HX_RS_ATTEN_DB 80.0

typedef struct {
  float *coef;  /* (HX_RS_PHASES + 1) * ntaps */
  float *hist;  /* L: 2*ntaps mirrored ring, then R: 2*ntaps */
  int ntaps;
  int w;
  double step;  /* input samples per output sample */
  double acc;   /* <= 0: an output sample is ready */
} hx_rs_t;

static double hx_rs_i0(double x) {
  double sum = 1.0, term = 1.0, q = 0.25 * x * x;
  for (int k = 1; k < 200; ++k) {
    term *= q / ((double)k * (double)k);
    sum += term;
    if (term < 1e-14 * sum) break;
  }
  return sum;
}

static void hx_rs_free(hx_rs_t *r) {
  free(r->coef);
  free(r->hist);
  r->coef = NULL;
  r->hist = NULL;
  r->ntaps = 0;
}

static void hx_rs_reset(hx_rs_t *r) {
  if (r->hist) memset(r->hist, 0, sizeof(float) * 4u * (size_t)r->ntaps);
  r->w = 0;
  r->acc = 1.0;
}

/* Latency of the filter in input samples (half the kernel). */
static inline int hx_rs_latency_in(const hx_rs_t *r) { return r->ntaps / 2; }

/* Main thread only. Returns 0 on allocation failure (r is then left empty). */
static int hx_rs_design(hx_rs_t *r, double fin, double fout) {
  hx_rs_free(r);
  const double pi = 3.14159265358979323846;
  double nyq = 0.5 * (fin < fout ? fin : fout);
  double fpass = 0.9 * nyq;
  if (fpass > 20000.0) fpass = 20000.0;
  double fstop = nyq;
  double beta = 0.1102 * (HX_RS_ATTEN_DB - 8.7);
  double df = (fstop - fpass) / fin; /* transition width, cycles per input sample */
  int n = (int)ceil((HX_RS_ATTEN_DB - 8.0) / (2.285 * 2.0 * pi * df));
  n = (n + 1) & ~1;
  if (n < 16) n = 16;
  if (n > 1024) n = 1024;
  double wc = 0.5 * (fpass + fstop) / fin; /* cutoff, cycles per input sample */
  r->coef = (float *)malloc(sizeof(float) * (size_t)(HX_RS_PHASES + 1) * (size_t)n);
  r->hist = (float *)calloc(4u * (size_t)n, sizeof(float));
  if (!r->coef || !r->hist) {
    hx_rs_free(r);
    return 0;
  }
  r->ntaps = n;
  int half = n / 2;
  double i0b = hx_rs_i0(beta);
  for (int p = 0; p <= HX_RS_PHASES; ++p) {
    double frac = (double)p / (double)HX_RS_PHASES;
    float *c = r->coef + (size_t)p * (size_t)n;
    double sum = 0.0;
    for (int i = 0; i < n; ++i) {
      double t = frac + (double)(half - 1 - i);
      double x = t / (double)half;
      double win = (fabs(x) < 1.0) ? hx_rs_i0(beta * sqrt(1.0 - x * x)) / i0b : 0.0;
      double a = 2.0 * pi * wc * t;
      double s = fabs(a) < 1e-12 ? 1.0 : sin(a) / a;
      double v = 2.0 * wc * s * win;
      c[i] = (float)v;
      sum += v;
    }
    /* unity DC gain on every phase: no phase-dependent ripple on DC/bass */
    if (fabs(sum) > 1e-12) {
      for (int i = 0; i < n; ++i) c[i] = (float)((double)c[i] / sum);
    }
  }
  r->step = fin / fout;
  hx_rs_reset(r);
  return 1;
}

static inline void hx_rs_push(hx_rs_t *r, float l, float rr) {
  int n = r->ntaps;
  float *L = r->hist, *R = r->hist + 2 * n;
  L[r->w] = l;
  L[r->w + n] = l;
  R[r->w] = rr;
  R[r->w + n] = rr;
  if (++r->w == n) r->w = 0;
  r->acc -= 1.0;
}

static inline int hx_rs_ready(const hx_rs_t *r) { return r->acc <= 0.0; }

static inline void hx_rs_emit(hx_rs_t *r, float *ol, float *orr) {
  int n = r->ntaps;
  double fp = (r->acc + 1.0) * (double)HX_RS_PHASES; /* frac in (0, 1] */
  int p = (int)fp;
  if (p >= HX_RS_PHASES) p = HX_RS_PHASES - 1;
  if (p < 0) p = 0;
  float f = (float)(fp - (double)p);
  const float *c0 = r->coef + (size_t)p * (size_t)n;
  const float *c1 = c0 + n;
  const float *xl = r->hist + r->w;
  const float *xr = r->hist + 2 * n + r->w;
  float yl = 0.0f, yr = 0.0f;
  for (int i = 0; i < n; ++i) {
    float c = c0[i] + f * (c1[i] - c0[i]);
    yl += xl[i] * c;
    yr += xr[i] * c;
  }
  *ol = yl;
  *orr = yr;
  r->acc += r->step;
}

#endif /* HX_JAM_RESAMPLER_H */
