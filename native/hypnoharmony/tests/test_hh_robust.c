/* HypnoHarmony robustness: envelope / damping / allpass times follow the real sample rate; FTZ is restored. */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include "hh_core.h"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { printf("  FAIL: " __VA_ARGS__); printf("\n"); fails++; } } while (0)

/* Moving Delay Time crossfades to the new tap instead of jumping the read point (a click). A 110 Hz lead keeps the
 * baseline second difference tiny, so a jump stands out. */
static void test_delay_time_move(void) {
  hh_vocal_fx *fx = calloc(1, sizeof *fx);
  hh_fx_init(fx, 48000.0f);
  float p[HH_NUM_PARAMS];
  for (int i = 0; i < HH_NUM_PARAMS; i++) p[i] = 0.0f;
  for (int i = 0; i < HH_NUM_PARAMS; i++) p[hh_param_table[i].id] = hh_param_table[i].def;
  p[HH_P_DELAY_MIX] = 1.0f; p[HH_P_DELAY_DUCK] = 0.0f; p[HH_P_REVERB_MIX] = 0.0f; p[HH_P_DELAY_MS] = 280.0f;
  float y1 = 0, y2 = 0, before = 0, after = 0;
  for (long n = 0; n < 200 * 128; n++) {
    if (n == 120 * 128) p[HH_P_DELAY_MS] = 417.3f;      /* not a whole number of the tone's cycles */
    float x = 0.1f * sinf(2.0f * 3.14159265f * 110.0f * (float)n / 48000.0f), ol, or_;
    hh_fx_process_sample(fx, x, x, 0.0f, 0.0f, p, &ol, &or_);
    float d2 = fabsf(ol - 2.0f * y1 + y2);
    if (n >= 100 * 128 && n < 120 * 128 && d2 > before) before = d2;
    if (n >= 120 * 128 && n < 160 * 128 && d2 > after) after = d2;
    y2 = y1; y1 = ol;
  }
  printf("  delay time move: second difference %.5f before, %.5f during\n", before, after);
  CHECK(after < 3.0f * before + 1e-4f, "delay time move clicks: %.5f vs %.5f before", after, before);
  free(fx);
}

int main(void) {
  const float rates[] = {44100.f, 48000.f, 96000.f, 192000.f};
  hh_dsp *d = calloc(1, sizeof *d);
  static const int apl[4] = {197, 283, 389, 491};
  for (int r = 0; r < 4; r++) {
    float sr = rates[r];
    hh_init(d, sr);
    struct { const char *n; float k, a48; } c[] = {
      {"lead_duck_a", d->fx.k_lduck_a, 0.008f}, {"lead_duck_r", d->fx.k_lduck_r, 0.0005f},
      {"dly_duck_a", d->fx.k_dduck_a, 0.01f}, {"dly_duck_r", d->fx.k_dduck_r, 0.0004f},
      {"dly_lp", d->fx.k_dlylp, 0.32f}, {"lead_env_a", d->k_lead_a, 0.02f}, {"lead_env_r", d->k_lead_r, 0.002f}};
    for (int i = 0; i < 7; i++) {
      double tau = -1.0 / ((double)sr * log(1.0 - (double)c[i].k)), t48 = -1.0 / (48000.0 * log(1.0 - (double)c[i].a48));
      CHECK(fabs(tau / t48 - 1.0) < 3e-3, "%s at %.0f Hz: tau %.6g vs %.6g", c[i].n, sr, tau, t48);
    }
    for (int i = 0; i < 4; i++) {
      double want = apl[i] * (double)sr / 48000.0;
      CHECK(fabs((double)d->fx.ap_len_l[i] - want) <= 0.51, "allpass %d at %.0f Hz: %d samples, want %.1f", i, sr, d->fx.ap_len_l[i], want);
    }
    if (sr == 48000.f) CHECK(d->fx.k_dlylp == 0.32f && d->k_lead_a == 0.02f && d->fx.ap_len_l[3] == 491 && d->fx.ap_len_r[3] == 503,
                             "48 kHz values not identical");
  }
  free(d);
  hh_fpstate a = hh_ftz_enter(); hh_ftz_leave(a);
  hh_fpstate b = hh_ftz_enter(); hh_ftz_leave(b);
  CHECK(a == b, "FP control word not restored");
  test_delay_time_move();
  if (fails) { printf("HYPNOHARMONY ROBUST: %d FAIL\n", fails); return 1; }
  printf("HYPNOHARMONY ROBUST PASSED.\n");
  return 0;
}
