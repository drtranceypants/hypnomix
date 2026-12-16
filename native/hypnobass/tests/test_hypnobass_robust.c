/* HypnoBass robustness: fixed per-sample coefficients keep their time constants at any sample rate. */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include "hb_synth_core.h"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { printf("  FAIL: " __VA_ARGS__); printf("\n"); fails++; } } while (0)

int main(void) {
  const float rates[] = {44100.f, 48000.f, 96000.f, 192000.f};
  hb_synth *s = calloc(1, sizeof *s);
  for (int r = 0; r < 4; r++) {
    float sr = rates[r];
    hb_synth_init(s, sr);
    struct { const char *n; float k, a48; } c[] = {{"comb_lp", s->k_comb_lp, 0.65f}, {"col_lp", s->k_col_lp, 0.72f}, {"ott_sm", s->k_ott_sm, 0.02f}};
    for (int i = 0; i < 3; i++) {
      double tau = -1.0 / ((double)sr * log(1.0 - (double)c[i].k)), t48 = -1.0 / (48000.0 * log(1.0 - (double)c[i].a48));
      CHECK(fabs(tau / t48 - 1.0) < 3e-3, "%s at %.0f Hz: tau %.6g vs %.6g", c[i].n, sr, tau, t48);
    }
    /* DC-blocker pole: same decay time per second */
    double dcs = pow((double)s->k_dc_r, (double)sr), dc48 = pow(0.9993, 48000.0);
    CHECK(fabs(dcs / dc48 - 1.0) < 1e-2, "dc blocker at %.0f Hz: %.6g vs %.6g per second", sr, dcs, dc48);
    if (sr == 48000.f) CHECK(s->k_comb_lp == 0.65f && s->k_col_lp == 0.72f && s->k_ott_sm == 0.02f && s->k_dc_r == 0.9993f,
                             "48 kHz coefficients not bit-identical");
  }
  free(s);
  if (fails) { printf("HYPNOBASS ROBUST: %d FAIL\n", fails); return 1; }
  printf("HYPNOBASS ROBUST PASSED (coefficients keep time constants 44.1-192 kHz).\n");
  return 0;
}
