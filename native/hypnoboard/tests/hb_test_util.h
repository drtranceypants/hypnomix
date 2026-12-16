/*
 * HypnoBoard — shared measurement helpers for the LOCKED test suite.
 * API-independent: signal generators, level/finite/click measurements, timing, pass/fail tally.
 * Never loosen a limit to make a DSP change pass (native/README.md) — fix the DSP.
 */
#ifndef HB_TEST_UTIL_H
#define HB_TEST_UTIL_H

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/* ---------- tally (summary line is parsed by eval/compute_baselines.py) ---------- */
static int hbt_pass = 0, hbt_fail = 0;
static inline void hbt_check(int ok, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

static inline void hbt_check(int ok, const char *fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  fputs(ok ? "  PASS " : "  FAIL ", stdout);
  vprintf(fmt, ap);
  fputc('\n', stdout);
  va_end(ap);
  if (ok) hbt_pass++; else hbt_fail++;
}
static inline int hbt_summary(const char *suite) {
  printf("\n%s: %d passed, %d failed\n", suite, hbt_pass, hbt_fail);
  return hbt_fail ? 1 : 0;
}

/* ---------- deterministic signals ---------- */
static uint32_t hbt_rng = 0x1234567u;
static inline float hbt_noise(void) { /* uniform [-1,1) LCG, deterministic */
  hbt_rng = hbt_rng * 1664525u + 1013904223u;
  return (float)((int32_t)hbt_rng) * (1.0f / 2147483648.0f);
}
/* Guitar-like test DI: decaying plucked harmonics on E2/A2/D3 + pick noise, peak ~0.5 */
static inline void hbt_gen_guitar(float *l, float *r, int n, float sr) {
  const float f0[3] = {82.41f, 110.0f, 146.83f};
  hbt_rng = 0x1234567u;
  for (int i = 0; i < n; i++) {
    float t = (float)i / sr;
    int note = (int)(t / 0.5f) % 3;
    float tn = fmodf(t, 0.5f);
    float env = expf(-tn * 6.0f);
    float s = 0.0f;
    for (int h = 1; h <= 6; h++) s += sinf(2.0f * (float)M_PI * f0[note] * (float)h * tn) / (float)h;
    s *= 0.28f * env;
    if (tn < 0.004f) s += 0.12f * hbt_noise() * (1.0f - tn / 0.004f);
    l[i] = s;
    r[i] = s * 0.97f + 0.01f * sinf(2.0f * (float)M_PI * 3.0f * t); /* slight stereo difference */
  }
}
static inline void hbt_gen_sine(float *l, float *r, int n, float sr, float hz, float amp) {
  for (int i = 0; i < n; i++) {
    float s = amp * sinf(2.0f * (float)M_PI * hz * (float)i / sr);
    l[i] = s; if (r) r[i] = s;
  }
}

/* ---------- measurements ---------- */
static inline int hbt_all_finite(const float *x, int n) {
  for (int i = 0; i < n; i++) if (!isfinite(x[i])) return 0;
  return 1;
}
static inline float hbt_peak(const float *x, int n) {
  float p = 0.0f;
  for (int i = 0; i < n; i++) { float a = fabsf(x[i]); if (a > p) p = a; }
  return p;
}
static inline float hbt_rms(const float *x, int n) {
  double s = 0.0;
  for (int i = 0; i < n; i++) s += (double)x[i] * (double)x[i];
  return n > 0 ? (float)sqrt(s / n) : 0.0f;
}
static inline float hbt_db(float lin) { return 20.0f * log10f(lin > 1e-12f ? lin : 1e-12f); }
static inline int hbt_argmax_abs(const float *x, int n) {
  int k = 0; float p = -1.0f;
  for (int i = 0; i < n; i++) { float a = fabsf(x[i]); if (a > p) { p = a; k = i; } }
  return k;
}
/* largest sample-to-sample step */
static inline float hbt_max_jump(const float *x, int n) {
  float m = 0.0f;
  for (int i = 1; i < n; i++) { float d = fabsf(x[i] - x[i - 1]); if (d > m) m = d; }
  return m;
}
/* count denormal (subnormal, non-zero) samples */
static inline int hbt_count_denormals(const float *x, int n) {
  int c = 0;
  for (int i = 0; i < n; i++) if (x[i] != 0.0f && fpclassify(x[i]) == FP_SUBNORMAL) c++;
  return c;
}
/* residual of (a-b) relative to rms(a), in dB */
static inline float hbt_residual_db(const float *a, const float *b, int n) {
  double se = 0.0, sa = 0.0;
  for (int i = 0; i < n; i++) { double d = (double)a[i] - (double)b[i]; se += d * d; sa += (double)a[i] * a[i]; }
  if (se == 0.0) return -300.0f;
  if (sa == 0.0) return 300.0f;
  return (float)(10.0 * log10(se / sa));
}
static inline float hbt_max_abs_diff(const float *a, const float *b, int n) {
  float m = 0.0f;
  for (int i = 0; i < n; i++) { float d = fabsf(a[i] - b[i]); if (d > m) m = d; }
  return m;
}

/* ---------- timing ---------- */
static inline double hbt_now_us(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (double)ts.tv_sec * 1e6 + (double)ts.tv_nsec * 1e-3;
}

#endif /* HB_TEST_UTIL_H */
