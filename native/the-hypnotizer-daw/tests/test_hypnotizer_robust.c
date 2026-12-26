/*
 * The Hypnotizer robustness tests: per-sample coefficients keep their time constants at any sample rate
 * (48 kHz stays bit-identical), and flush-to-zero leaves no subnormals in the echo / wash tails.
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
#ifndef _WIN32
#include <pthread.h>
#endif
#include "hx_hypnotizer_core.h"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { printf("  FAIL: " __VA_ARGS__); printf("\n"); fails++; } } while (0)

static hx_hypnotizer *g;

static void test_sr_scaling(void) {
  const float rates[] = {44100.f, 48000.f, 88200.f, 96000.f, 192000.f};
  for (int r = 0; r < 5; r++) {
    float sr = rates[r];
    hx_hypnotizer_init(g, sr);
    /* time constant in seconds of each one-pole: -1/(sr*ln(1-k)) must match its 48 kHz value */
    struct { const char *n; float k; float a48; } c[] = {
      {"dub_g", g->k_dub, 0.01f}, {"echo_time", g->k_ed, 0.001f}, {"echo_lp", g->k_elp, 0.4f},
      {"fdn_lp", g->k_fdnlp, 0.45f}, {"shim_hp1", g->k_shhp1, 0.2f}, {"shim_hp2", g->k_shhp2, 0.01f}};
    for (int i = 0; i < 6; i++) {
      double tau = -1.0 / ((double)sr * log(1.0 - (double)c[i].k));
      double tau48 = -1.0 / (48000.0 * log(1.0 - (double)c[i].a48));
      CHECK(fabs(tau / tau48 - 1.0) < 3e-3, "%s at %.0f Hz: tau %.6g s vs %.6g s at 48 kHz", c[i].n, sr, tau, tau48);
    }
    if (sr == 48000.f) CHECK(g->k_dub == 0.01f && g->k_ed == 0.001f && g->k_elp == 0.4f && g->k_fdnlp == 0.45f &&
                             g->k_shhp1 == 0.2f && g->k_shhp2 == 0.01f, "48 kHz coefficients not bit-identical");
  }
  printf("  per-sample coefficients keep their time constants from 44.1 to 192 kHz\n");
}

/* Count subnormals in a buffer. */
static long count_sub(const float *b, size_t n) {
  long c = 0;
  for (size_t i = 0; i < n; i++) if (fpclassify(b[i]) == FP_SUBNORMAL) c++;
  return c;
}

static long run_tail(int ftz) {
  enum { BLK = 256 };
  static float il[BLK], ir[BLK], ol[BLK], or_[BLK];
  hx_fpstate fp = 0;
  hx_hypnotizer_init(g, 48000.f);
  g->p[HX_P_ECHO_MIX] = 0.8f; g->p[HX_P_ECHO_FB] = 0.9f; g->p[HX_P_ECHO_FREE_MS] = 30.f;
  g->p[HX_P_WASH_MIX] = 0.8f; g->p[HX_P_WASH_DECAY] = 0.9f; g->p[HX_P_WASH_SHIMMER] = 0.5f;
  g->p[HX_P_FILTER_MIX] = 1.f; g->p[HX_P_FILTER] = -0.4f;
  if (ftz) fp = hx_ftz_enter();
  long sub = 0;
  for (int b = 0; b < 48000 * 40 / BLK; b++) { /* 40 s: impulse then silence */
    memset(il, 0, sizeof il); memset(ir, 0, sizeof ir);
    if (b == 0) { il[0] = 0.5f; ir[0] = 0.5f; }
    hx_hypnotizer_process(g, il, ir, ol, or_, BLK, 120.f, 0.0, 1);
    sub += count_sub(ol, BLK) + count_sub(or_, BLK);
  }
  sub += count_sub(&g->e_buf[0][0], (size_t)HX_ECHO_N * 2);
  sub += count_sub(&g->fdn[0][0], (size_t)HX_FDN_N * 4);
  if (ftz) hx_ftz_leave(fp);
  return sub;
}

static void test_denormals(void) {
  long without = run_tail(0), with = run_tail(1);
  printf("  subnormals left in output + echo/wash state after a 40 s tail: without FTZ %ld, with FTZ %ld\n", without, with);
  CHECK(with == 0, "FTZ left %ld subnormal values", with);
  /* hx_ftz_enter/leave must restore the host's floating-point mode */
  hx_fpstate a = hx_ftz_enter(); hx_ftz_leave(a);
  hx_fpstate b = hx_ftz_enter(); hx_ftz_leave(b);
  CHECK(a == b, "FP control word not restored (%llx vs %llx)", (unsigned long long)a, (unsigned long long)b);
}

/* Dec 16 audit: a bad sample rate, tempo or song position must never index out of range or make NaN. */
static int all_finite(const float *b, int n) { for (int i = 0; i < n; i++) if (!isfinite(b[i])) return 0; return 1; }
static void all_on(void) {
  g->p[HX_P_WASH_MIX] = 0.6f; g->p[HX_P_WASH_DECAY] = 0.8f; g->p[HX_P_ECHO_MIX] = 0.5f; g->p[HX_P_ECHO_FB] = 0.7f;
  g->p[HX_P_FILTER_MIX] = 1.f; g->p[HX_P_FILTER] = 0.3f; g->p[HX_P_K4_AMOUNT] = 0.7f; g->p[HX_P_DRIVE] = 0.5f; g->p[HX_P_DRIVE_MIX] = 1.f;
  g->p[HX_P_AUTO_ON] = 1.f; g->p[HX_P_AUTO_FILTER] = 1.f; g->p[HX_P_AUTO_WASH] = 1.f; g->p[HX_P_AUTO_ECHO] = 1.f; g->p[HX_P_AUTO_KNOB4] = 1.f;
}
static void test_bad_host_values(void) {
  enum { BLK = 512 };
  static float il[BLK], ir[BLK], ol[BLK], or_[BLK];
  const float bad_sr[] = {0.f, -48000.f, NAN, INFINITY, 2.0e6f, 1.0e9f, 768000.f, 8000.5f};
  for (int r = 0; r < 8; r++) {
    hx_hypnotizer_init(g, bad_sr[r]);
    CHECK(g->sr > 8000.f && g->sr <= 768000.f, "init(%g) left sr = %g", (double)bad_sr[r], (double)g->sr);
    for (int k = 0; k < 2; k++) CHECK(g->ap_len[k] >= 1 && g->ap_len[k] < HX_AP_N, "init(%g): allpass length %d out of range", (double)bad_sr[r], g->ap_len[k]);
    for (int k = 0; k < 4; k++) CHECK(g->fdn_len[k] >= 1 && g->fdn_len[k] < HX_FDN_N, "init(%g): wash line length %d out of range", (double)bad_sr[r], g->fdn_len[k]);
    all_on();
    for (int i = 0; i < BLK; i++) il[i] = ir[i] = 0.3f * sinf(0.05f * (float)i);
    for (int b = 0; b < 40; b++) hx_hypnotizer_process(g, il, ir, ol, or_, BLK, 120.f, (double)b, 1);
    CHECK(all_finite(ol, BLK) && all_finite(or_, BLK), "init(%g): output not finite", (double)bad_sr[r]);
  }
  /* tempo and song position: every K4 mode, playing and stopped; then a good tempo must give sound again */
  const float bad_bpm[] = {INFINITY, -INFINITY, NAN, 0.f, -120.f, 1.0e30f, 3.0e38f};
  const double bad_beat[] = {0.0, (double)INFINITY, (double)NAN, -1.0e300, 1.0e300, -5.0};
  for (int mode = 0; mode < 3; mode++) for (int t = 0; t < 7; t++) for (int q = 0; q < 6; q++) for (int play = 0; play < 2; play++) {
    hx_hypnotizer_init(g, 48000.f);
    all_on(); g->p[HX_P_K4_MODE] = (float)mode; g->p[HX_P_STUT_SYNC] = 1.f;
    for (int i = 0; i < BLK; i++) il[i] = ir[i] = 0.3f * sinf(0.05f * (float)i);
    int ok = 1;
    for (int b = 0; b < 20; b++) {
      hx_hypnotizer_process(g, il, ir, ol, or_, BLK, bad_bpm[t], bad_beat[q], play);
      ok &= all_finite(ol, BLK) && all_finite(or_, BLK);
    }
    CHECK(ok, "mode %d, tempo %g, beat %g, playing %d: output not finite", mode, (double)bad_bpm[t], bad_beat[q], play);
    double e = 0;
    for (int b = 0; b < 20; b++) {
      hx_hypnotizer_process(g, il, ir, ol, or_, BLK, 120.f, (double)b * BLK * 2.0 / 48000.0, 1);
      ok &= all_finite(ol, BLK) && all_finite(or_, BLK);
      for (int i = 0; i < BLK; i++) e += (double)ol[i] * ol[i];
    }
    CHECK(ok && e > 1e-3, "mode %d, tempo %g, beat %g, playing %d: no sound after the tempo came back (energy %g)", mode, (double)bad_bpm[t], bad_beat[q], play, e);
    CHECK(isfinite(g->free_beat) && isfinite(g->ctl_beat), "transport state not finite after tempo %g / beat %g", (double)bad_bpm[t], bad_beat[q]);
  }
  /* block-size edge cases: 0 and 1 frames leave the state usable */
  hx_hypnotizer_init(g, 44100.f); all_on();
  hx_hypnotizer_process(g, il, ir, ol, or_, 0, 120.f, 0.0, 1);
  for (int i = 0; i < 4096; i++) hx_hypnotizer_process(g, il + (i & 511), ir + (i & 511), ol, or_, 1, 120.f, (double)i * 2.0 / 44100.0, 1);
  CHECK(isfinite(ol[0]) && isfinite(or_[0]), "1-frame blocks made a non-finite sample");
  printf("  bad sample rates, tempos and song positions stay in range and finite\n");
}

/* The Wash feedback gains are cached per Decay value: they must match the per-sample formula exactly. */
static void test_wash_gain_cache(void) {
  static float il[64], ir[64], ol[64], or_[64];
  const float decs[] = {0.f, 0.3f, 0.6f, 1.f, 0.3f};
  hx_hypnotizer_init(g, 96000.f);
  g->p[HX_P_WASH_MIX] = 0.5f;
  for (int d = 0; d < 5; d++) {
    g->p[HX_P_WASH_DECAY] = decs[d];
    hx_hypnotizer_process(g, il, ir, ol, or_, 64, 120.f, 0.0, 1);
    float rt60 = 0.4f * powf(20.f, decs[d]);
    for (int k = 0; k < 4; k++) {
      float want = powf(10.f, -3.f * (float)g->fdn_len[k] / (g->sr * rt60));
      CHECK(g->fdn_g[k] == want, "Decay %g line %d: cached gain %.9g, formula %.9g", (double)decs[d], k, (double)g->fdn_g[k], (double)want);
      CHECK(g->fdn_g[k] > 0.f && g->fdn_g[k] < 1.f, "Decay %g line %d: gain %g would not decay", (double)decs[d], k, (double)g->fdn_g[k]);
    }
  }
  float want = 1.f - expf(-1.f / (0.006f * 96000.f));
  CHECK(g->k_gate == want, "Stutter gate coefficient %.9g, formula %.9g", (double)g->k_gate, (double)want);
  printf("  cached Wash gains follow Decay exactly\n");
}

/* The host saves a song on its own thread while the audio thread resets the plug-in: the settings must be there all the time */
#ifndef _WIN32
static volatile int stop_reading; static long wrong_reads;
static void *read_params(void *u) {
  const volatile float *p = g->p; (void)u;
  while (!stop_reading) { int i; for (i = 0; i < HX_NUM_PARAMS; i++) wrong_reads += p[i] != 0.625f; }
  return NULL;
}
static void test_settings_stay_during_a_reset(void) {
  pthread_t t; int i;
  hx_hypnotizer_init(g, 48000.f);
  for (i = 0; i < HX_NUM_PARAMS; i++) g->p[i] = 0.625f;
  CHECK(pthread_create(&t, NULL, read_params, NULL) == 0, "no thread");
  for (i = 0; i < 500; i++) hx_hypnotizer_clear_state(g);
  stop_reading = 1; pthread_join(t, NULL);
  CHECK(wrong_reads == 0, "%ld times a setting was gone while the plug-in was reset", wrong_reads);
}
#else
static void test_settings_stay_during_a_reset(void) {}
#endif

int main(void) {
  g = calloc(1, sizeof *g);
  printf("sample-rate scaling:\n"); test_sr_scaling();
  printf("denormals:\n"); test_denormals();
  printf("bad host values:\n"); test_bad_host_values();
  printf("wash gain cache:\n"); test_wash_gain_cache();
  printf("settings during a reset:\n"); test_settings_stay_during_a_reset();
  free(g);
  if (fails) { printf("HYPNOTIZER ROBUST: %d FAIL\n", fails); return 1; }
  printf("HYPNOTIZER ROBUST PASSED.\n");
  return 0;
}
