/*
 * HypnoBass audio-quality tests: block-size invariance and aliasing.
 * LOCKED LIMITS: tests may be added here, but the limits and test signals are not
 * to be loosened to make a change pass. Fix the DSP instead, or ask the owner.
 *
 * cc -O2 -I src tests/test_hypnobass_quality.c -o /tmp/hbq -lm && /tmp/hbq
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "hb_synth_core.h"

#define SR 48000
#define PI_D 3.14159265358979323846
static int fails = 0;
static double db(double a) { return 20.0 * log10(a + 1e-20); }
static void check(int ok, const char *what, double got, double limit) {
  if (!ok) fails++;
  printf("  %s %-52s %8.1f dB (limit %.0f)\n", ok ? "ok  " : "FAIL", what, got, limit);
}

/* ---------- spectrum ---------- */
#define NFFT 65536
static void fft(double *re, double *im) {
  int i, j = 0, len;
  for (i = 1; i < NFFT; i++) {
    int bit = NFFT >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { double t = re[i]; re[i] = re[j]; re[j] = t; t = im[i]; im[i] = im[j]; im[j] = t; }
  }
  for (len = 2; len <= NFFT; len <<= 1) {
    for (i = 0; i < NFFT; i += len) {
      for (j = 0; j < len / 2; j++) {
        double a = -2.0 * PI_D * j / len, wr = cos(a), wi = sin(a);
        double ur = re[i + j], ui = im[i + j];
        double vr = re[i + j + len / 2] * wr - im[i + j + len / 2] * wi;
        double vi = re[i + j + len / 2] * wi + im[i + j + len / 2] * wr;
        re[i + j] = ur + vr; im[i + j] = ui + vi;
        re[i + j + len / 2] = ur - vr; im[i + j + len / 2] = ui - vi;
      }
    }
  }
}
/* Worst audible (30 Hz - 20 kHz) component that is not a harmonic of f0, as a peak amplitude (1.0 = full scale).
 * 4-term Blackman-Harris window (sidelobes -92 dB). */
static double worst_alias(const float *x, double f0, double *fundamental) {
  static double re[NFFT], im[NFFT];
  double sum = 0, worst = 0, fund = 0;
  int i;
  for (i = 0; i < NFFT; i++) {
    double t = 2.0 * PI_D * i / NFFT;
    double w = 0.35875 - 0.48829 * cos(t) + 0.14128 * cos(2 * t) - 0.01168 * cos(3 * t);
    re[i] = x[i] * w; im[i] = 0; sum += w;
  }
  fft(re, im);
  for (i = 0; i < NFFT / 2; i++) {
    double f = (double)i * SR / NFFT, a = 2.0 * sqrt(re[i] * re[i] + im[i] * im[i]) / sum;
    double k = floor(f / f0 + 0.5);
    if (f < 30.0 || f > 20000.0) continue; /* audible band; 20-24 kHz is the half-band transition */
    if (k >= 1 && fabs(f - k * f0) < 8.0 * SR / NFFT) { if (k == 1 && a > fund) fund = a; continue; }
    if (a > worst) worst = a;
  }
  if (fundamental) *fundamental = fund;
  return worst;
}

/* ---------- distortion stage ---------- */
static void test_distortion(void) {
  static const double freqs[3] = {1245.0, 4999.0, 15001.0};
  static const double limit[3] = {-70.0, -70.0, -50.0};
  static const float drives[3] = {0.1f, 0.5f, 1.0f};
  static const char *modes[5] = {"soft", "hard", "warm", "asym", "fold"};
  static float out[NFFT];
  hb_synth *s = (hb_synth *)calloc(1, sizeof *s);
  int m, f, d, i;
  printf("distortion aliasing, -1 dBFS sine, worst over drive 0.1/0.5/1.0 (dBFS)\n");
  for (m = 0; m < 5; m++) {
    for (f = 0; f < 3; f++) {
      double worst = 0; char what[64];
      for (d = 0; d < 3; d++) {
        double a;
        hb_synth_init(s, (float)SR);
        for (i = -4096; i < NFFT; i++) {
          float x = (float)(0.891 * sin(2.0 * PI_D * freqs[f] * (i + 4096) / SR));
          float y = hb_dist_shape(s, 0, m, drives[d], x);
          if (i >= 0) out[i] = y;
        }
        a = worst_alias(out, freqs[f], NULL);
        if (a > worst) worst = a;
      }
      snprintf(what, sizeof what, "%s clip, %.0f Hz", modes[m], freqs[f]);
      check(db(worst) <= limit[f], what, db(worst), limit[f]);
    }
  }
  free(s);
}

/* ---------- oscillator 2, through the whole engine with every effect off ---------- */
static void quiet_patch(hb_synth *s) {
  float *p = s->p;
  p[HB_P_MPE_PROFILE] = 3; p[HB_P_VOICE_MODE] = 0; p[HB_P_PORTA_MS] = 0;
  p[HB_P_OSC1_LEVEL] = 0; p[HB_P_SUB_LEVEL] = 0; p[HB_P_SUB_DIRECT] = 0; p[HB_P_NOISE_LEVEL] = 0;
  p[HB_P_OSC1_OCT] = 0; p[HB_P_OSC2_RATIO] = 1; p[HB_P_OSC2_FB] = 0; p[HB_P_OSC2_LEVEL] = 0.01f;
  p[HB_P_FLT_TYPE] = 7; p[HB_P_FLT_CUTOFF] = 20000; p[HB_P_FLT_RES] = 0; p[HB_P_FLT_DRIVE] = 0;
  p[HB_P_FLT_KEYTRACK] = 0; p[HB_P_FLT_ENV_AMT] = 0; p[HB_P_PITCH_ENV_AMT] = 0;
  p[HB_P_AMP_ATK] = 0.001f; p[HB_P_AMP_SUS] = 1;
  p[HB_P_LFO1_TO_CUTOFF] = 0; p[HB_P_LFO1_TO_WTPOS] = 0; p[HB_P_LFO1_TO_WARP] = 0; p[HB_P_LFO1_TO_AMP] = 0;
  p[HB_P_PRESS_TO_CUTOFF] = 0; p[HB_P_PRESS_TO_WARP] = 0; p[HB_P_SLIDE_TO_WTPOS] = 0; p[HB_P_SLIDE_TO_CUTOFF] = 0;
  p[HB_P_DIST_DRIVE] = 0; p[HB_P_DISPERSER_AMT] = 0; p[HB_P_OTT_DEPTH] = 0; p[HB_P_COLOUR_WET] = 0;
  p[HB_P_DIM_MIX] = 0; p[HB_P_HC_MIX] = 0; p[HB_P_DRUM_PLAY] = 0; p[HB_P_AUTO_ON] = 0;
  memcpy(s->p_sm, s->p, sizeof s->p);
}
static void test_osc2(void) {
  static const char *waves[5] = {"sine", "triangle", "saw", "square", "fm-sine"};
  static const int notes[2] = {84, 96}; /* 1047 Hz and 2093 Hz */
  static float l[SR + NFFT], r[SR + NFFT];
  hb_synth *s = (hb_synth *)calloc(1, sizeof *s);
  int w, n, pos;
  printf("oscillator 2 aliasing, relative to its fundamental (dBc)\n");
  for (w = 0; w < 5; w++) {
    for (n = 0; n < 2; n++) {
      double f0 = 440.0 * pow(2.0, (notes[n] - 69) / 12.0), a, fund = 0; char what[64];
      uint8_t on[3] = {0x90, (uint8_t)notes[n], 127};
      hb_synth_init(s, (float)SR);
      quiet_patch(s);
      s->p[HB_P_OSC2_WAVE] = (float)w; s->p_sm[HB_P_OSC2_WAVE] = (float)w;
      hb_midi_event(s, on, 3);
      for (pos = 0; pos < SR / 2 + NFFT; pos += 256) {
        int k = SR / 2 + NFFT - pos < 256 ? SR / 2 + NFFT - pos : 256;
        hb_synth_process(s, l + pos, r + pos, k, 140.f, 0.0, 0);
      }
      a = worst_alias(l + SR / 2, f0, &fund);
      snprintf(what, sizeof what, "%s, %.0f Hz", waves[w], f0);
      check(fund > 1e-4 && db(a / fund) <= -70.0, what, db(a / fund), -70.0);
    }
  }
  free(s);
}

/* ---------- block-size invariance ---------- */
#define BN (SR * 2)
typedef struct { int at; uint8_t m[3]; } ev_t;
static const ev_t EVENTS[] = {
  {0, {0x91, 36, 110}}, {7013, {0x91 + 1, 43, 90}}, {15001, {0xD1, 100, 0}}, {22222, {0xE1, 0, 96}},
  {30011, {0xB1, 74, 120}}, {40009, {0x81, 36, 64}}, {47123, {0x93, 31, 127}}, {61001, {0x82, 43, 64}},
  {70777, {0x91, 38, 100}}, {86001, {0x83, 31, 64}},
};
#define NEV ((int)(sizeof EVENTS / sizeof EVENTS[0]))
static void busy_patch(hb_synth *s) {
  float *p = s->p;
  p[HB_P_OSC1_UNISON] = 5; p[HB_P_OSC1_WARP_MODE] = 1; p[HB_P_OSC1_WARP_AMT] = 0.4f; p[HB_P_OSC2_LEVEL] = 0.4f;
  p[HB_P_OSC2_WAVE] = 2; p[HB_P_NOISE_LEVEL] = 0.1f; p[HB_P_PORTA_MS] = 60;
  p[HB_P_FLT_TYPE] = 0; p[HB_P_FLT_RES] = 0.5f; p[HB_P_FLT_ENV_AMT] = 0.5f; p[HB_P_PITCH_ENV_AMT] = 6;
  p[HB_P_LFO1_TO_CUTOFF] = 0.6f; p[HB_P_LFO1_TO_WTPOS] = 0.4f; p[HB_P_LFO1_SYNC] = 1;
  p[HB_P_DIST_DRIVE] = 0.5f; p[HB_P_DISPERSER_AMT] = 0.5f; p[HB_P_OTT_DEPTH] = 0.5f; p[HB_P_COLOUR_WET] = 0.3f;
  p[HB_P_DIM_MIX] = 0.3f; p[HB_P_HC_MIX] = 0.4f; p[HB_P_DRUM_PLAY] = 1;
  p[HB_P_DJ_ECHO] = 0.3f; p[HB_P_DJ_WASH] = 0.2f; p[HB_P_DJ_DRIVE] = 0.3f; p[HB_P_DJ_AUTO] = 1;
  memcpy(s->p_sm, s->p, sizeof s->p);
}
/* mode: 0 = 512, 1 = 64, 2 = primes, 3 = one sample; blocks are split at events, as the plugin does */
static void render_blocks(float *l, float *r, int mode, int playing, float bpm, int busy) {
  static const int primes[] = {1, 3, 7, 13, 37, 113, 257, 509};
  hb_synth *s = (hb_synth *)calloc(1, sizeof *s);
  int pos = 0, k = 0, e = 0;
  hb_synth_init(s, (float)SR);
  if (busy) busy_patch(s);
  s->p[HB_P_MPE_PROFILE] = 0; s->p_sm[HB_P_MPE_PROFILE] = 0;
  while (pos < BN) {
    int n = mode == 0 ? 512 : mode == 1 ? 64 : mode == 2 ? primes[k++ % 8] : 1;
    while (e < NEV && EVENTS[e].at <= pos) hb_midi_event(s, EVENTS[e++].m, 3);
    if (n > BN - pos) n = BN - pos;
    if (e < NEV && pos + n > EVENTS[e].at) n = EVENTS[e].at - pos;
    hb_synth_process(s, l + pos, r + pos, n, bpm, (double)pos * bpm / 60.0 / SR, playing);
    pos += n;
  }
  free(s);
}
static void test_block_sizes(void) {
  static const char *names[4] = {"512", "64", "primes", "1"};
  static float a[BN], ar[BN], b[BN], br[BN];
  int busy, playing, m, i, t;
  printf("block-size invariance, peak difference from 512-sample blocks (dBFS)\n");
  for (busy = 0; busy < 2; busy++)
    for (playing = 0; playing < 2; playing++)
      for (t = 0; t < 2; t++) {
        float bpm = t ? 150.f : 140.f;
        render_blocks(a, ar, 0, playing, bpm, busy);
        for (m = 1; m < 4; m++) {
          double pk = 0, sig = 0; char what[64];
          render_blocks(b, br, m, playing, bpm, busy);
          for (i = 0; i < BN; i++) {
            double e = fabs(a[i] - b[i]), er = fabs(ar[i] - br[i]);
            if (e > pk) pk = e;
            if (er > pk) pk = er;
            if (fabs(a[i]) > sig) sig = fabs(a[i]);
          }
          snprintf(what, sizeof what, "%s patch, %s, %.0f bpm, %s-sample", busy ? "busy" : "default",
                   playing ? "playing" : "stopped", bpm, names[m]);
          check(sig > 0.05 && db(pk) <= -120.0, what, pk > 0 ? db(pk) : -999.0, -120.0);
        }
      }
}

int main(void) {
  test_block_sizes();
  test_distortion();
  test_osc2();
  printf("%s: %d failure(s)\n", fails ? "FAILED" : "PASSED", fails);
  return fails ? 1 : 0;
}
