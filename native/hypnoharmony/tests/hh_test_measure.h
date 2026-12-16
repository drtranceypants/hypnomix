/*
 * HypnoHarmony test helpers: independent pitch & spectrum measurement of rendered audio.
 * Deliberately does NOT reuse the plugin's own YIN tracker, so a tracker bug can't hide a shifter bug.
 *  - hhm_f0():        whole-window CMNDF (YIN) period estimate with parabolic refinement
 *  - hhm_spectrum():  Hann-windowed radix-2 FFT magnitude spectrum
 *  - hhm_partial():   peak magnitude within +/-2% of a frequency
 *  - hhm_comb():      harmonic-comb energy split into target-only / input-only / shared partials
 */
#ifndef HH_TEST_MEASURE_H
#define HH_TEST_MEASURE_H

#include <math.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/* YIN over one long window. Returns f0 in Hz (0 if no periodicity found). */
static inline double hhm_f0(const float *x, int n, double sr, double fmin, double fmax) {
  int max_tau = (int)(sr / fmin) + 2;
  int min_tau = (int)(sr / fmax);
  if (min_tau < 2) min_tau = 2;
  int W = n - max_tau - 2;
  if (W < max_tau) return 0.0;
  double *d = (double *)calloc((size_t)max_tau + 2, sizeof(double));
  double *cm = (double *)calloc((size_t)max_tau + 2, sizeof(double));
  double run = 0.0;
  cm[0] = 1.0;
  for (int tau = 1; tau <= max_tau + 1; tau++) {
    double s = 0.0;
    for (int i = 0; i < W; i++) { double df = (double)x[i] - (double)x[i + tau]; s += df * df; }
    d[tau] = s;
    run += s;
    cm[tau] = run > 0.0 ? s * (double)tau / run : 1.0;
  }
  int best = -1;
  for (int tau = min_tau; tau <= max_tau; tau++) {
    if (cm[tau] < 0.15) {
      while (tau + 1 <= max_tau && cm[tau + 1] < cm[tau]) tau++;
      best = tau;
      break;
    }
  }
  if (best < 0) {
    double bv = 1e30;
    for (int tau = min_tau; tau <= max_tau; tau++) if (cm[tau] < bv) { bv = cm[tau]; best = tau; }
  }
  double per = (double)best;
  if (best > 1 && best <= max_tau) {
    double y0 = cm[best - 1], y1 = cm[best], y2 = cm[best + 1];
    double den = 2.0 * (y0 - 2.0 * y1 + y2);
    if (fabs(den) > 1e-12) { double dl = (y0 - y2) / den; if (dl > -1.0 && dl < 1.0) per += dl; }
  }
  free(d); free(cm);
  return per > 0.0 ? sr / per : 0.0;
}

static inline void hhm_fft(double *re, double *im, int n) {
  for (int i = 1, j = 0; i < n; i++) {
    int bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { double t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (int len = 2; len <= n; len <<= 1) {
    double ang = -2.0 * M_PI / (double)len;
    double wr = cos(ang), wi = sin(ang);
    for (int i = 0; i < n; i += len) {
      double cr = 1.0, ci = 0.0;
      for (int k = 0; k < len / 2; k++) {
        int a = i + k, b = i + k + len / 2;
        double xr = re[b] * cr - im[b] * ci, xi = re[b] * ci + im[b] * cr;
        re[b] = re[a] - xr; im[b] = im[a] - xi;
        re[a] += xr; im[a] += xi;
        double ncr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = ncr;
      }
    }
  }
}

typedef struct { double *mag; int nfft; double sr; } hhm_spec;

static inline hhm_spec hhm_spectrum(const float *x, int n, double sr) {
  hhm_spec s;
  int nfft = 1;
  while (nfft < n) nfft <<= 1;
  double *re = (double *)calloc((size_t)nfft, sizeof(double));
  double *im = (double *)calloc((size_t)nfft, sizeof(double));
  for (int i = 0; i < n; i++) re[i] = (double)x[i] * 0.5 * (1.0 - cos(2.0 * M_PI * (double)i / (double)(n - 1)));
  hhm_fft(re, im, nfft);
  s.mag = (double *)calloc((size_t)nfft / 2 + 1, sizeof(double));
  for (int k = 0; k <= nfft / 2; k++) s.mag[k] = sqrt(re[k] * re[k] + im[k] * im[k]);
  s.nfft = nfft; s.sr = sr;
  free(re); free(im);
  return s;
}

static inline double hhm_partial(const hhm_spec *s, double f) {
  double bw = s->sr / (double)s->nfft;
  int lo = (int)floor(f * 0.98 / bw), hi = (int)ceil(f * 1.02 / bw);
  if (hi - lo < 4) { lo -= 2; hi += 2; }
  if (lo < 1) lo = 1;
  if (hi > s->nfft / 2) hi = s->nfft / 2;
  double m = 0.0;
  for (int k = lo; k <= hi; k++) if (s->mag[k] > m) m = s->mag[k];
  return m;
}

static inline int hhm_near_multiple(double f, double base) {
  double h = floor(f / base + 0.5);
  if (h < 1.0) return 0;
  return fabs(f - h * base) < 0.03 * f;
}

/* Comb energy split (sum of squared partial peaks up to fmax_h):
 *  t_only: partials of f_t that are not near any partial of f_in
 *  i_only: partials of f_in that are not near any partial of f_t
 *  t_all:  all partials of f_t */
typedef struct { double t_only, i_only, t_all, i_all; } hhm_comb_e;

static inline hhm_comb_e hhm_comb(const hhm_spec *s, double f_t, double f_in, double fmax_h) {
  hhm_comb_e e = {0, 0, 0, 0};
  for (int h = 1; h * f_t <= fmax_h; h++) {
    double a = hhm_partial(s, h * f_t);
    e.t_all += a * a;
    if (!hhm_near_multiple(h * f_t, f_in)) e.t_only += a * a;
  }
  for (int h = 1; h * f_in <= fmax_h; h++) {
    double a = hhm_partial(s, h * f_in);
    e.i_all += a * a;
    if (!hhm_near_multiple(h * f_in, f_t)) e.i_only += a * a;
  }
  return e;
}

static inline double hhm_cents(double f, double ref) { return 1200.0 * log2(f / ref); }

static inline double hhm_rms(const float *x, int n) {
  double s = 0.0;
  for (int i = 0; i < n; i++) s += (double)x[i] * (double)x[i];
  return n > 0 ? sqrt(s / (double)n) : 0.0;
}

#endif /* HH_TEST_MEASURE_H */
