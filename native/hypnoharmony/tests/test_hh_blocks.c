/*
 * HypnoHarmony — Block-Size Invariance Test (32, 64, 128, 256, 512, 1024 samples)
 * Ensures identical sample-accurate DSP output regardless of DAW buffer size.
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
#include "hh_core.h"

int main(void) {
  const float sr = 48000.0f;
  const int N = 16384;
  float *in_l = (float *)calloc(N, sizeof(float));
  float *sc_l = (float *)calloc(N, sizeof(float));
  float *ref_l = (float *)calloc(N, sizeof(float));
  float *ref_r = (float *)calloc(N, sizeof(float));
  float *tst_l = (float *)calloc(N, sizeof(float));
  float *tst_r = (float *)calloc(N, sizeof(float));

  for (int i = 0; i < N; i++) {
    float t = (float)i / sr;
    in_l[i] = 0.25f * sinf(2.0f * (float)M_PI * 220.0f * t)
            + 0.12f * sinf(2.0f * (float)M_PI * 440.0f * t);
    sc_l[i] = 0.20f * sinf(2.0f * (float)M_PI * 116.54f * t)
            + 0.18f * sinf(2.0f * (float)M_PI * 233.08f * t)
            + 0.15f * sinf(2.0f * (float)M_PI * 277.18f * t);
  }

  hh_dsp *d_ref = (hh_dsp *)calloc(1, sizeof(hh_dsp));
  hh_init(d_ref, sr);
  hh_apply_preset(d_ref->p, 0);
  hh_process_block(d_ref, in_l, in_l, sc_l, sc_l, ref_l, ref_r, N);

  int sizes[6] = {32, 64, 128, 256, 512, 1024};
  int fails = 0;
  for (int s = 0; s < 6; s++) {
    int bs = sizes[s];
    hh_dsp *d = (hh_dsp *)calloc(1, sizeof(hh_dsp));
    hh_init(d, sr);
    hh_apply_preset(d->p, 0);
    for (int off = 0; off < N; off += bs) {
      int chunk = (off + bs <= N) ? bs : (N - off);
      hh_process_block(d, in_l + off, in_l + off, sc_l + off, sc_l + off, tst_l + off, tst_r + off, (uint32_t)chunk);
    }
    float max_diff = 0.0f;
    for (int i = 0; i < N; i++) {
      float dl = fabsf(ref_l[i] - tst_l[i]);
      float dr = fabsf(ref_r[i] - tst_r[i]);
      if (dl > max_diff) max_diff = dl;
      if (dr > max_diff) max_diff = dr;
    }
    printf("Block size %4d vs %d: max_diff=%.8f\n", bs, N, max_diff);
    if (max_diff > 1e-5f) {
      fprintf(stderr, "FAIL: block size %d diverged (max_diff=%f)\n", bs, max_diff);
      fails++;
    }
    free(d);
  }

  /* Extra scenarios: Cathedral reverb @96k with a mid-render Lead Level step (at 8192, a multiple of
   * every block size), and Vocoder MIDI @44.1k with a held C-E-G chord + Output Gain step. */
  for (int sc = 0; sc < 2; sc++) {
    float ssr = sc == 0 ? 96000.0f : 44100.0f;
    int preset = sc == 0 ? 32 : 8;
    int step_id = sc == 0 ? HH_P_LEAD_LEVEL : HH_P_OUTPUT_GAIN;
    float step_val = sc == 0 ? 0.2f : -9.0f;
    hh_dsp *r0 = (hh_dsp *)calloc(1, sizeof(hh_dsp));
    hh_init(r0, ssr);
    hh_apply_preset(r0->p, preset);
    if (sc == 1) { hh_note_on(r0, 60, 0.9f); hh_note_on(r0, 64, 0.9f); hh_note_on(r0, 67, 0.9f); }
    hh_process_block(r0, in_l, in_l, sc_l, sc_l, ref_l, ref_r, 8192);
    r0->p[step_id] = step_val;
    hh_process_block(r0, in_l + 8192, in_l + 8192, sc_l + 8192, sc_l + 8192, ref_l + 8192, ref_r + 8192, (uint32_t)(N - 8192));
    for (int s = 0; s < 6; s++) {
      int bs = sizes[s];
      hh_dsp *d = (hh_dsp *)calloc(1, sizeof(hh_dsp));
      hh_init(d, ssr);
      hh_apply_preset(d->p, preset);
      if (sc == 1) { hh_note_on(d, 60, 0.9f); hh_note_on(d, 64, 0.9f); hh_note_on(d, 67, 0.9f); }
      for (int off = 0; off < N; off += bs) {
        if (off == 8192) d->p[step_id] = step_val;
        int chunk = (off + bs <= N) ? bs : (N - off);
        hh_process_block(d, in_l + off, in_l + off, sc_l + off, sc_l + off, tst_l + off, tst_r + off, (uint32_t)chunk);
      }
      float max_diff = 0.0f;
      for (int i = 0; i < N; i++) {
        max_diff = fmaxf(max_diff, fabsf(ref_l[i] - tst_l[i]));
        max_diff = fmaxf(max_diff, fabsf(ref_r[i] - tst_r[i]));
      }
      printf("%s @ %.0f, block %4d: max_diff=%.8f\n", hh_presets[preset].name, ssr, bs, max_diff);
      if (max_diff > 1e-5f) {
        fprintf(stderr, "FAIL: %s block size %d diverged (max_diff=%f)\n", hh_presets[preset].name, bs, max_diff);
        fails++;
      }
      free(d);
    }
    free(r0);
  }

  free(d_ref); free(in_l); free(sc_l); free(ref_l); free(ref_r); free(tst_l); free(tst_r);
  if (fails == 0) { printf("BLOCK INVARIANCE PASSED.\n"); return 0; }
  return 1;
}
