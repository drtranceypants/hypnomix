/*
 * HypnoHarmony — Audio Quality, Multi-Sample-Rate & Stress Test Suite
 * Locked quality checks per native/README.md.
 * Added checks (never loosen):
 *  4. Pitch tracking at 44.1k/48k/96k/192k for 110..440 Hz (< 10 cents, voiced)
 *  5. NaN/Inf input injection: one bad sample never latches NaN/silence
 *  6. Cathedral preset (#32) reverb: real excitation, steady decay, drains to exact silence
 *  7. Mix automation smoothness: lead/harmony/output/reverb/delay steps cause no clicks
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>
#include "hh_core.h"
#include "hh_test_measure.h"

static int g_fails = 0;
#define CHECK(cond, msg, ...) do { \
  if (!(cond)) { fprintf(stderr, "FAIL: " msg "\n", ##__VA_ARGS__); g_fails++; } \
} while (0)

static void gen_harmonic(float *buf, int n, float sr, float f0) {
  for (int i = 0; i < n; i++) {
    float t = (float)i / sr;
    float s = 0.0f;
    for (int h = 1; h <= 6; h++) {
      float f = f0 * (float)h;
      if (f > sr * 0.44f) break;
      s += (1.0f / (float)h) * sinf(2.0f * (float)M_PI * f * t);
    }
    buf[i] = s * 0.28f;
  }
}

int main(void) {
  /* 1. Multi-sample-rate pitch & chord accuracy (44.1k, 48k, 96k) */
  float srs[3] = {44100.0f, 48000.0f, 96000.0f};
  hh_dsp *d = (hh_dsp *)calloc(1, sizeof(hh_dsp));
  for (int s = 0; s < 3; s++) {
    float sr = srs[s];
    int n = (int)(sr * 0.35f);
    float *buf = (float *)calloc((size_t)n, sizeof(float));
    hh_init(d, sr);
    gen_harmonic(buf, n, sr, 261.63f); /* C4 */
    for (int i = 0; i < n; i++) hh_pt_push(&d->pt, buf[i]);
    float err = 1200.0f * fabsf(log2f(d->pt.f0_hz / 261.63f));
    printf("SR %.0f Hz: C4 (261.63 Hz) -> %.2f Hz (err=%.2f cents)\n", sr, d->pt.f0_hz, err);
    CHECK(err < 10.0f, "SR %.0f pitch err %.2f cents", sr, err);

    /* A minor triad chord test */
    for (int i = 0; i < n; i++) {
      float t = (float)i / sr;
      float sc = 0.30f * sinf(2.0f * (float)M_PI * 110.0f * t)
               + 0.25f * sinf(2.0f * (float)M_PI * 220.0f * t)
               + 0.22f * sinf(2.0f * (float)M_PI * 261.63f * t)
               + 0.22f * sinf(2.0f * (float)M_PI * 329.63f * t);
      hh_cd_push(&d->cd, sc, 0.7f, 0.4f, 0.7f);
    }
    printf("SR %.0f Hz: A min -> root=%d qual=%d conf=%.2f\n", sr, d->cd.chord_root, d->cd.chord_qual, d->cd.chord_conf);
    CHECK(d->cd.chord_root == 9 && (d->cd.chord_qual & 1) == 1, "SR %.0f A min mismatch", sr);
    free(buf);
  }

  /* 2. Silence stability (zero denormal / reverb self-oscillation over 4s) */
  const float sr = 48000.0f;
  hh_init(d, sr);
  hh_apply_preset(d->p, 32); /* Ethereal Cathedral Choir (max reverb) */
  CHECK(strstr(hh_presets[32].name, "Cathedral") != NULL, "silence test: preset 32 is '%s', expected Cathedral", hh_presets[32].name);
  float z[256] = {0}, ol[256], or_[256];
  float max_sil = 0.0f;
  for (int b = 0; b < 750; b++) {
    hh_process_block(d, z, z, z, z, ol, or_, 256);
    for (int i = 0; i < 256; i++) {
      CHECK(isfinite(ol[i]) && isfinite(or_[i]), "Non-finite in silence test");
      float a = fmaxf(fabsf(ol[i]), fabsf(or_[i]));
      if (a > max_sil) max_sil = a;
    }
  }
  printf("Silence stability (4s max reverb): peak=%.8f\n", max_sil);
  CHECK(max_sil < 1e-6f, "Silence produced noise peak=%.6f", max_sil);

  /* 3. Rapid Vocoder MIDI arpeggio stress test (zero clicks, bounded output) */
  hh_init(d, sr);
  hh_apply_preset(d->p, 8); /* Live Keyboard Choir */
  float *voc = (float *)calloc(48000, sizeof(float));
  float *rl  = (float *)calloc(48000, sizeof(float));
  float *rr  = (float *)calloc(48000, sizeof(float));
  gen_harmonic(voc, 48000, sr, 220.0f);
  int arp[8] = {57, 60, 64, 67, 69, 67, 64, 60};
  for (int off = 0; off + 256 <= 48000; off += 256) { /* 48000 is no multiple of 256: a last whole block would run past the buffers */
    int step = off / 3000;
    if (off % 3000 < 256) {
      hh_all_notes_off(d);
      hh_note_on(d, arp[step % 8], 0.9f);
      hh_note_on(d, arp[(step + 2) % 8], 0.85f);
      hh_note_on(d, arp[(step + 4) % 8], 0.85f);
    }
    hh_process_block(d, voc + off, voc + off, NULL, NULL, rl + off, rr + off, 256);
  }
  float max_d2 = 0.0f, peak = 0.0f;
  for (int i = 2; i < 48000; i++) {
    CHECK(isfinite(rl[i]) && isfinite(rr[i]), "Non-finite in MIDI stress test");
    float a = fmaxf(fabsf(rl[i]), fabsf(rr[i]));
    if (a > peak) peak = a;
    float d2l = fabsf(rl[i] - 2.0f * rl[i-1] + rl[i-2]);
    float d2r = fabsf(rr[i] - 2.0f * rr[i-1] + rr[i-2]);
    if (d2l > max_d2) max_d2 = d2l;
    if (d2r > max_d2) max_d2 = d2r;
  }
  printf("Rapid MIDI stress test: peak=%.3f max_d2=%.5f\n", peak, max_d2);
  CHECK(peak <= 1.0f && max_d2 < 0.08f, "MIDI stress click/clip: peak=%.3f max_d2=%.5f", peak, max_d2);

  /* 4. Pitch tracking at all common sample rates, down to 110 Hz */
  {
    const float srs4[4] = {44100.0f, 48000.0f, 96000.0f, 192000.0f};
    const float fs[4] = {110.0f, 146.83f, 220.0f, 440.0f};
    for (int s = 0; s < 4; s++) {
      int n = (int)(srs4[s] * 0.35f);
      float *b = (float *)calloc((size_t)n, sizeof(float));
      for (int k = 0; k < 4; k++) {
        hh_init(d, srs4[s]);
        gen_harmonic(b, n, srs4[s], fs[k]);
        for (int i = 0; i < n; i++) hh_pt_push(&d->pt, b[i]);
        float err = 1200.0f * fabsf(log2f(d->pt.f0_hz / fs[k]));
        printf("Track SR %6.0f: %6.2f Hz -> %7.2f Hz (err=%.2f c, voicing=%.2f)\n", srs4[s], fs[k], d->pt.f0_hz, err, d->pt.voicing);
        CHECK(err < 10.0f && d->pt.voicing > 0.70f, "SR %.0f %.2f Hz: err %.2f c voicing %.2f", srs4[s], fs[k], err, d->pt.voicing);
      }
      free(b);
    }
  }

  /* 5. NaN / Inf injection recovery (vocal and sidechain inputs) */
  {
    int n = 48000;
    float *v = (float *)calloc((size_t)n, sizeof(float));
    float *scb = (float *)calloc((size_t)n, sizeof(float));
    float *ol2 = (float *)calloc((size_t)n, sizeof(float));
    float *or2 = (float *)calloc((size_t)n, sizeof(float));
    gen_harmonic(v, n, sr, 220.0f);
    gen_harmonic(scb, n, sr, 110.0f);
    hh_dsp *ref = (hh_dsp *)calloc(1, sizeof(hh_dsp));
    float *rl2 = (float *)calloc((size_t)n, sizeof(float));
    float *rr2 = (float *)calloc((size_t)n, sizeof(float));
    hh_init(ref, sr);
    hh_process_block(ref, v, v, scb, scb, rl2, rr2, (uint32_t)n);
    v[20000] = NAN; v[20001] = INFINITY; scb[26000] = NAN; scb[26001] = -INFINITY;
    hh_init(d, sr);
    hh_process_block(d, v, v, scb, scb, ol2, or2, (uint32_t)n);
    int bad = 0;
    for (int i = 0; i < n; i++) if (!isfinite(ol2[i]) || !isfinite(or2[i])) bad++;
    double rms_ref = hhm_rms(rl2 + 36000, 12000), rms_hit = hhm_rms(ol2 + 36000, 12000);
    printf("NaN injection: non-finite outputs=%d, last-0.25s rms %.4f vs clean %.4f (%.2f dB)\n",
           bad, rms_hit, rms_ref, 20.0 * log10(rms_hit / (rms_ref + 1e-30)));
    CHECK(bad == 0, "NaN injection produced %d non-finite output samples", bad);
    CHECK(fabs(20.0 * log10(rms_hit / (rms_ref + 1e-30))) < 1.0, "NaN injection: output did not recover (%.4f vs %.4f)", rms_hit, rms_ref);
    free(v); free(scb); free(ol2); free(or2); free(rl2); free(rr2); free(ref);
  }

  /* 6. Cathedral preset (#32) reverb: 0.5 s vocal burst, then 14 s of silence */
  {
    int pre = 32;
    CHECK(strstr(hh_presets[pre].name, "Cathedral") != NULL, "preset 32 is '%s', expected the Cathedral preset", hh_presets[pre].name);
    int nb = 24000, ns = (int)(sr * 14.0f), n = nb + ns;
    float *v = (float *)calloc((size_t)n, sizeof(float));
    float *ol2 = (float *)calloc((size_t)n, sizeof(float));
    float *or2 = (float *)calloc((size_t)n, sizeof(float));
    gen_harmonic(v, nb, sr, 220.0f);
    for (int i = 0; i < 480; i++) v[nb - 480 + i] *= 1.0f - (float)i / 480.0f; /* 10 ms fade, no input click */
    hh_init(d, sr);
    hh_apply_preset(d->p, pre);
    for (int off = 0; off < n; off += 256) {
      int c = (off + 256 <= n) ? 256 : n - off;
      hh_process_block(d, v + off, v + off, NULL, NULL, ol2 + off, or2 + off, (uint32_t)c);
    }
    int bad = 0;
    for (int i = 0; i < n; i++) if (!isfinite(ol2[i]) || !isfinite(or2[i])) bad++;
    double win[14];
    int nondecay = 0;
    for (int w = 0; w < 14; w++) {
      win[w] = 0.5 * (hhm_rms(ol2 + nb + w * 48000, 48000) + hhm_rms(or2 + nb + w * 48000, 48000));
      if (w > 0 && win[w - 1] > 1e-7 && win[w] >= win[w - 1]) nondecay++;
    }
    double tail_200 = 0.5 * (hhm_rms(ol2 + nb + 9600, 9600) + hhm_rms(or2 + nb + 9600, 9600));
    float last_peak = 0.0f, max_d2 = 0.0f;
    for (int i = n - 48000; i < n; i++) last_peak = fmaxf(last_peak, fmaxf(fabsf(ol2[i]), fabsf(or2[i])));
    for (int i = nb + 2; i < n; i++) {
      max_d2 = fmaxf(max_d2, fabsf(ol2[i] - 2.0f * ol2[i - 1] + ol2[i - 2]));
      max_d2 = fmaxf(max_d2, fabsf(or2[i] - 2.0f * or2[i - 1] + or2[i - 2]));
    }
    double rt_db_per_s = 20.0 * log10(win[1] / (win[3] + 1e-30)) / 2.0;
    printf("Cathedral #32 (%s): tail 200-400ms rms=%.5f, 1s-windows %.2e %.2e %.2e %.2e .. %.2e, "
           "decay %.1f dB/s (RT60 ~%.1f s), last-1s peak=%.3e, tail max_d2=%.5f, non-finite=%d\n",
           hh_presets[pre].name, tail_200, win[0], win[1], win[2], win[3], win[13],
           rt_db_per_s, 60.0 / (rt_db_per_s + 1e-9), last_peak, max_d2, bad);
    CHECK(bad == 0, "Cathedral produced %d non-finite samples", bad);
    CHECK(tail_200 > 1e-3, "Cathedral reverb barely excited (tail rms %.6f)", tail_200);
    CHECK(nondecay == 0, "Cathedral tail grew instead of decaying in %d windows", nondecay);
    CHECK(rt_db_per_s > 6.0, "Cathedral decays too slowly (%.2f dB/s)", rt_db_per_s);
    CHECK(last_peak < 1e-6f, "Cathedral tail never reached silence (last peak %.3e)", last_peak);
    CHECK(max_d2 < 0.02f, "Cathedral tail click (max_d2 %.5f)", max_d2);
    free(v); free(ol2); free(or2);
  }

  /* 7. Mix automation smoothness: hard parameter steps mid-note must not click */
  {
    const int ids[5] = {HH_P_LEAD_LEVEL, HH_P_HARM_LEVEL, HH_P_OUTPUT_GAIN, HH_P_REVERB_MIX, HH_P_DELAY_MIX};
    const float lo[5] = {0.0f, 0.0f, -18.0f, 0.0f, 0.0f};
    const float hi[5] = {1.5f, 1.5f, 6.0f, 1.0f, 1.0f};
    const char *nm[5] = {"Lead Level", "Harmony Level", "Output Gain", "Reverb Mix", "Delay Mix"};
    int n = 48000;
    float *v = (float *)calloc((size_t)n, sizeof(float));
    float *ol2 = (float *)calloc((size_t)n, sizeof(float));
    float *or2 = (float *)calloc((size_t)n, sizeof(float));
    for (int i = 0; i < n; i++) v[i] = 0.3f * sinf(2.0f * (float)M_PI * 220.0f * (float)i / sr);
    for (int k = 0; k < 5; k++) {
      hh_init(d, sr);
      hh_apply_preset(d->p, 32);
      d->p[ids[k]] = hi[k];
      for (int off = 0; off < n; off += 128) {
        if (off == 24064) d->p[ids[k]] = lo[k];   /* hard step down at 0.5 s */
        if (off == 36096) d->p[ids[k]] = hi[k];   /* hard step back up at 0.75 s */
        hh_process_block(d, v + off, v + off, NULL, NULL, ol2 + off, or2 + off, 128);
      }
      float jump = 0.0f, base = 0.0f;
      for (int i = 1; i < n; i++) {
        float j = fmaxf(fabsf(ol2[i] - ol2[i - 1]), fabsf(or2[i] - or2[i - 1]));
        if (i >= 24064 && i < 24064 + 2400) jump = fmaxf(jump, j);
        else if (i >= 36096 && i < 36096 + 2400) jump = fmaxf(jump, j);
        else if (i > 12000 && i < 24000) base = fmaxf(base, j);
      }
      printf("Automation step %-13s: max sample jump at step %.4f vs steady %.4f\n", nm[k], jump, base);
      CHECK(jump < base * 1.25f + 0.002f, "%s step clicked: jump %.4f vs steady %.4f", nm[k], jump, base);
    }
    free(v); free(ol2); free(or2);
  }

  free(voc); free(rl); free(rr); free(d);
  if (g_fails == 0) { printf("ALL QUALITY TESTS PASSED.\n"); return 0; }
  fprintf(stderr, "%d QUALITY FAILURES.\n", g_fails);
  return 1;
}
