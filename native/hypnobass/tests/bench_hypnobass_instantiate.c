/* HypnoBass instantiation latency: the work create_plugin() does per instance
 * (calloc + hb_synth_init). Prints the first (cold, builds shared tables) and the
 * median/min of later (warm) instances in ms.
 * Build: cc -std=c11 -O2 -I src tests/bench_hypnobass_instantiate.c -lm -lpthread */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include "hb_synth_core.h"

static double now_ms(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}
static int cmpd(const void *a, const void *b) {
  double x = *(const double *)a, y = *(const double *)b;
  return x < y ? -1 : x > y;
}
int main(int argc, char **argv) {
  int n = argc > 1 ? atoi(argv[1]) : 21, i;
  double t[256], cold;
  if (n > 256) n = 256;
  for (i = 0; i < n; i++) {
    double t0 = now_ms();
    hb_synth *s = (hb_synth *)calloc(1, sizeof(hb_synth));
    hb_synth_init(s, 48000.f);
    t[i] = now_ms() - t0;
    free(s);
  }
  cold = t[0];
  qsort(t + 1, (size_t)(n - 1), sizeof(double), cmpd);
  printf("hypnobass instantiate: cold %.2f ms, warm median %.2f ms, warm min %.2f ms (%d runs, %zu KB/instance)\n",
         cold, t[1 + (n - 1) / 2], t[1], n, sizeof(hb_synth) / 1024);
  return 0;
}
