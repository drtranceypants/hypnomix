/*
 * The Hypnotizer: block-size invariance.
 * LOCKED LIMITS: tests may be added, but the limit is not to be loosened to make a change pass.
 *
 * cc -O2 -I src tests/test_hypnotizer_blocks.c -o /tmp/hxb -lm && /tmp/hxb
 */
#include <stdio.h>
#include <math.h>
#include "hx_hypnotizer_core.h"

#define SR 48000
#define N (SR * 2)
static hx_hypnotizer S;
static float in[N], aL[N], aR[N], bL[N], bR[N];

static void render(float *l, float *r, int mode, int k4, int playing, float bpm) {
  static const int primes[] = {1, 3, 7, 13, 37, 113, 257, 509};
  int pos = 0, i = 0;
  hx_hypnotizer_init(&S, SR);
  S.p[HX_P_DRIVE] = 0.5f; S.p[HX_P_DRIVE_MIX] = 0.8f; S.p[HX_P_DRIVE_CHORUS] = 0.5f;
  S.p[HX_P_FILTER] = -0.3f; S.p[HX_P_FILTER_RES] = 0.4f; S.p[HX_P_FILTER_MIX] = 1.f;
  S.p[HX_P_K4_MODE] = (float)k4; S.p[HX_P_K4_AMOUNT] = 0.8f;
  S.p[HX_P_STUT_MIX] = 1.f; S.p[HX_P_DUB_MIX] = 1.f; S.p[HX_P_PUMP_MIX] = 1.f;
  S.p[HX_P_ECHO_MIX] = 0.3f; S.p[HX_P_WASH_MIX] = 0.2f; S.p[HX_P_AUTO_ON] = 1.f;
  while (pos < N) {
    int n = mode == 0 ? 512 : mode == 1 ? 64 : mode == 2 ? primes[i++ % 8] : 1;
    if (n > N - pos) n = N - pos;
    hx_hypnotizer_process(&S, in + pos, in + pos, l + pos, r + pos, n, bpm, (double)pos * bpm / 60.0 / SR, playing);
    pos += n;
  }
}

int main(void) {
  static const char *names[4] = {"512", "64", "primes", "1"}, *k4n[3] = {"stutter", "dubstep", "pump"};
  int i, k4, playing, t, m, fails = 0;
  for (i = 0; i < N; i++) in[i] = 0.4f * sinf(2.f * HX_PI * 110.f * (float)i / SR) + 0.2f * sinf(2.f * HX_PI * 1733.f * (float)i / SR);
  for (k4 = 0; k4 < 3; k4++)
    for (playing = 0; playing < 2; playing++)
      for (t = 0; t < 2; t++) {
        float bpm = t ? 150.f : 140.f;
        render(aL, aR, 0, k4, playing, bpm);
        for (m = 1; m < 4; m++) {
          double pk = 0, d;
          render(bL, bR, m, k4, playing, bpm);
          for (i = 0; i < N; i++) {
            d = fabs(aL[i] - bL[i]); if (d > pk) pk = d;
            d = fabs(aR[i] - bR[i]); if (d > pk) pk = d;
          }
          if (pk > 1e-6) {
            fails++;
            printf("  FAIL %s, %s, %.0f bpm, %s-sample: %.1f dBFS (limit -120)\n", k4n[k4],
                   playing ? "playing" : "stopped", bpm, names[m], 20 * log10(pk));
          }
        }
      }
  printf("%s: 36 block-size cases, %d failure(s)\n", fails ? "FAILED" : "PASSED", fails);
  return fails ? 1 : 0;
}
