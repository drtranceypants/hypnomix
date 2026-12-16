/*
 * HypnoRack robustness tests: no click on bypass / gain / mix automation, and HypnoMaster's latency
 * is the same whether bypassed, limiter-off or fully active.
 * A "click" is a sample-to-sample second difference far above what a clean sine can produce.
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>

#include "hr_master_core.h"
#include "hr_channel_core.h"
#include "hr_vocal_core.h"
#include "hr_balance_core.h"

#define SR 48000.0f
#define BLK 128
#define STEP_LIMIT 0.01f  /* -40 dBFS */

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { printf("  FAIL: " __VA_ARGS__); printf("\n"); fails++; } } while (0)

static float sine_at(long n, float amp) { return amp * sinf(2.0f * 3.14159265f * 1000.0f * (float)n / SR); }

typedef void (*proc_fn)(void *d, const float *il, const float *ir, float *ol, float *or_, uint32_t n);
static void p_m(void *d, const float *a, const float *b, float *c, float *e, uint32_t n) { hm_process((hm_dsp *)d, a, b, c, e, n); }
static void p_c(void *d, const float *a, const float *b, float *c, float *e, uint32_t n) { hc_process((hc_dsp *)d, a, b, c, e, n); }
static void p_v(void *d, const float *a, const float *b, float *c, float *e, uint32_t n) { hv_process((hv_dsp *)d, a, b, c, e, n); }
static void p_b(void *d, const float *a, const float *b, float *c, float *e, uint32_t n) { hb_process((hb_dsp *)d, a, b, c, e, n); }

/* Run `blocks` blocks of a -20 dBFS sine; at block `change_at` call change(). Returns how far the
 * largest |second difference| in the transition window exceeds the largest one once settled
 * (a clean sine / settled chain gives the baseline; a step or zipper shows up as excess). */
static float run_clicktest(void *d, proc_fn pf, void (*change)(void *), int change_at, int blocks) {
  float il[BLK], ir[BLK], ol[BLK], or_[BLK];
  float y1 = 0, y2 = 0, trans = 0, steady = 0;
  long n = 0;
  for (int b = 0; b < blocks; b++) {
    if (b == change_at) change(d);
    for (int i = 0; i < BLK; i++, n++) il[i] = ir[i] = sine_at(n, 0.1f);
    pf(d, il, ir, ol, or_, BLK);
    for (int i = 0; i < BLK; i++) {
      float d2 = fabsf(ol[i] - 2.0f * y1 + y2);
      if (b >= change_at && b < change_at + 70 && d2 > trans) trans = d2;
      if (b >= blocks - 20 && d2 > steady) steady = d2;
      y2 = y1; y1 = ol[i];
    }
  }
  float excess = trans - steady;
  return excess > 0.0f ? excess : 0.0f;
}

#define DEFINE_TOGGLE(NAME, T, P) static void NAME(void *d) { ((T *)d)->p[P] = 1.0f - ((T *)d)->p[P]; }
DEFINE_TOGGLE(tog_m_byp, hm_dsp, HM_P_BYPASS)
DEFINE_TOGGLE(tog_c_byp, hc_dsp, HC_P_BYPASS)
DEFINE_TOGGLE(tog_v_byp, hv_dsp, HV_P_BYPASS)
DEFINE_TOGGLE(tog_b_byp, hb_dsp, HB_P_BYPASS)
static void gain_m(void *d) { ((hm_dsp *)d)->p[HM_P_IN_GAIN] = 12.0f; }
static void gain_c(void *d) { ((hc_dsp *)d)->p[HC_P_OUT_GAIN] = 12.0f; }
static void gain_v(void *d) { ((hv_dsp *)d)->p[HV_P_OUT_GAIN] = 12.0f; }
static void dim_b(void *d) { ((hb_dsp *)d)->p[HB_P_DIM_20DB] = 1.0f; }

static void test_clicks(void) {
  struct { const char *name; float worst; } r[10];
  int k = 0;
  hm_dsp *m = calloc(1, sizeof *m); hc_dsp *c = calloc(1, sizeof *c);
  hv_dsp *v = calloc(1, sizeof *v); hb_dsp *b = calloc(1, sizeof *b);
#define FRESH hm_init(m, SR); hc_init(c, SR); hv_init(v, SR); hb_init(b, SR)
  FRESH; r[k].name = "master bypass on";   r[k++].worst = run_clicktest(m, p_m, tog_m_byp, 10, 170);
  FRESH; m->p[HM_P_BYPASS] = 1; r[k].name = "master bypass off"; r[k++].worst = run_clicktest(m, p_m, tog_m_byp, 10, 170);
  FRESH; r[k].name = "master input +12 dB"; r[k++].worst = run_clicktest(m, p_m, gain_m, 10, 170);
  FRESH; r[k].name = "channel bypass on";  r[k++].worst = run_clicktest(c, p_c, tog_c_byp, 10, 170);
  FRESH; r[k].name = "channel out +12 dB"; r[k++].worst = run_clicktest(c, p_c, gain_c, 10, 170);
  FRESH; r[k].name = "vocal bypass on";    r[k++].worst = run_clicktest(v, p_v, tog_v_byp, 10, 170);
  FRESH; r[k].name = "vocal out +12 dB";   r[k++].worst = run_clicktest(v, p_v, gain_v, 10, 170);
  FRESH; r[k].name = "balance bypass on";  r[k++].worst = run_clicktest(b, p_b, tog_b_byp, 10, 170);
  FRESH; r[k].name = "balance dim -20 dB"; r[k++].worst = run_clicktest(b, p_b, dim_b, 10, 170);
  for (int i = 0; i < k; i++) {
    printf("  %-22s excess step %.5f (%.1f dBFS)\n", r[i].name, r[i].worst, 20.0f * log10f(r[i].worst + 1e-9f));
    CHECK(r[i].worst < STEP_LIMIT, "%s: step %.5f exceeds -40 dBFS", r[i].name, r[i].worst);
  }
  free(m); free(c); free(v); free(b);
}

/* Index of the largest |sample| of the response to a unit impulse at sample 200. */
static int impulse_peak(hm_dsp *d) {
  enum { N = 2048 };
  static float in[N], z[N], ol[N], or_[N];
  memset(in, 0, sizeof in); memset(z, 0, sizeof z);
  in[200] = 0.1f;
  for (int i = 0; i < N; i += BLK) hm_process(d, in + i, z + i, ol + i, or_ + i, BLK);
  int pk = 0; float mx = 0;
  for (int i = 0; i < N; i++) if (fabsf(ol[i]) > mx) { mx = fabsf(ol[i]); pk = i; }
  return pk;
}

static void master_quiet(hm_dsp *d) {
  d->p[HM_P_EQ_ON] = 0; d->p[HM_P_EXC_ON] = 0; d->p[HM_P_DYN_ON] = 0; d->p[HM_P_IMG_ON] = 0;
  d->p[HM_P_LOW_FOCUS] = 0; d->p[HM_P_STABILIZER] = 0; d->coeffs_dirty = 1;
}

static void test_latency(void) {
  hm_dsp *d = calloc(1, sizeof *d);
  hm_init(d, SR); master_quiet(d);
  int lat = (int)d->max.delay_samps + HR_MAX_OS_LAT; /* the reported latency */
  d->p[HM_P_BYPASS] = 1; int pk_byp = impulse_peak(d);
  hm_init(d, SR); master_quiet(d); d->p[HM_P_MAX_ON] = 0; int pk_off = impulse_peak(d);
  hm_init(d, SR); master_quiet(d); d->p[HM_P_MAX_ON] = 1; d->p[HM_P_MAX_THRESH] = 0; int pk_on = impulse_peak(d);
  printf("  reported latency %d; impulse peak: bypass %d, limiter off %d, limiter on %d (impulse at 200)\n",
         lat, pk_byp, pk_off, pk_on);
  CHECK(pk_byp == 200 + lat, "bypass delay %d != reported latency %d", pk_byp - 200, lat);
  /* the maximizer's own 4x oversampling filters add a few samples beyond the lookahead; the
   * dry/limiter-off path must match the reported latency to within the EQ/crossover phase shift */
  CHECK(abs(pk_off - pk_byp) <= 2, "limiter-off peak %d vs bypass peak %d", pk_off, pk_byp);
  CHECK(abs(pk_on - pk_off) <= 8, "limiter-on peak %d vs limiter-off peak %d", pk_on, pk_off);
  free(d);
}

/* Fractional lag (samples) of the master's output against a 1 kHz Gaussian tone burst, by cross-correlation. */
static double burst_lag(int max_on) {
  enum { N = 8192, MAXL = 400 };
  static float in[N], z[N], ol[N], or_[N];
  hm_dsp *d = calloc(1, sizeof *d);
  hm_init(d, SR); master_quiet(d);
  d->p[HM_P_MAX_ON] = (float)max_on; d->p[HM_P_MAX_THRESH] = 0;
  for (int i = 0; i < N; i++) {
    double t = (i - 3000) / SR, w = exp(-t * t / (2 * 0.004 * 0.004));
    in[i] = (float)(0.05 * w * sin(2 * M_PI * 1000.0 * t)); z[i] = 0;
  }
  for (int i = 0; i < N; i += BLK) hm_process(d, in + i, z + i, ol + i, or_ + i, BLK);
  static double c[MAXL]; int bl = 0;
  for (int L = 0; L < MAXL; L++) {
    double acc = 0; for (int i = 0; i + L < N; i++) acc += (double)in[i] * ol[i + L];
    c[L] = acc; if (acc > c[bl]) bl = L;
  }
  double fr = (bl > 0 && bl < MAXL - 1) ? 0.5 * (c[bl - 1] - c[bl + 1]) / (c[bl - 1] - 2 * c[bl] + c[bl + 1]) : 0;
  free(d);
  return bl + fr;
}

/* Turning the Maximizer on/off must not move the audio in time: its 4x true-peak output stage delays it ~2.4
 * samples, so the Maximizer-off path (and the reported latency) carry the same 2 samples (the old code: 2.4 apart). */
static void test_maximizer_toggle_alignment(void) {
  double off = burst_lag(0), on = burst_lag(1);
  printf("  1 kHz lag: Maximizer off %.2f, on %.2f samples\n", off, on);
  CHECK(fabs(on - off) < 1.0, "Maximizer on/off lag differs by %.2f samples", on - off);
}

/* HypnoVocal: moving Delay Time crossfades to the new tap instead of jumping the read point (a click). A 110 Hz tone
 * keeps the baseline second difference tiny, so a jump stands out (the old code: ~17x the baseline). */
static void test_vocal_delay_time_move(void) {
  hv_dsp *v = calloc(1, sizeof *v);
  hv_init(v, SR);
  v->p[HV_P_DLY_MIX] = 100.0f;
  float il[BLK], ir[BLK], ol[BLK], or_[BLK], y1 = 0, y2 = 0, before = 0, after = 0;
  long n = 0;
  for (int b = 0; b < 200; b++) {
    if (b == 120) v->p[HV_P_DLY_MS] = 417.3f;            /* 280 -> 417.3 ms: not a whole number of cycles */
    for (int i = 0; i < BLK; i++, n++) il[i] = ir[i] = 0.1f * sinf(2.0f * 3.14159265f * 110.0f * (float)n / SR);
    hv_process(v, il, ir, ol, or_, BLK);
    for (int i = 0; i < BLK; i++) {
      float d2 = fabsf(ol[i] - 2.0f * y1 + y2);
      if (b >= 100 && b < 120 && d2 > before) before = d2;
      if (b >= 120 && b < 160 && d2 > after) after = d2;
      y2 = y1; y1 = ol[i];
    }
  }
  printf("  vocal delay time move: second difference %.5f before, %.5f during\n", before, after);
  CHECK(after < 3.0f * before + 1e-4f, "delay time move clicks: %.5f vs %.5f before", after, before);
  free(v);
}

int main(void) {
  printf("click tests:\n"); test_clicks();
  printf("latency tests:\n"); test_latency(); test_maximizer_toggle_alignment();
  printf("delay tests:\n"); test_vocal_delay_time_move();
  if (fails) { printf("HYPNORACK ROBUST: %d FAIL\n", fails); return 1; }
  printf("HYPNORACK ROBUST PASSED.\n");
  return 0;
}
