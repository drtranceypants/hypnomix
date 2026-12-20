/*
 * HypnoBoard — chromatic tuner (YIN). Runs on the GUI/main thread over the decimated mono ring
 * the audio thread fills in hb_telemetry; never called from the audio thread.
 */
#ifndef HB_TUNER_H
#define HB_TUNER_H

#include "../../common/hx_compat.h"
#include <math.h>
#include <string.h>
#include "hb_params.h"

typedef struct {
  float hz;        /* 0 if no stable pitch */
  int note;        /* 0..11 (C..B), -1 if none */
  int octave;
  float cents;     /* -50..+50 */
  float conf;      /* 0..1 */
} hb_tuner_result;

static const char *const hb_note_names[12] = {"C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"};

static inline hb_tuner_result hb_tuner_none(void) { hb_tuner_result r = {0.0f, -1, 0, 0.0f, 0.0f}; return r; }

#define HB_TUNER_WIN 1024
/* x: n samples (n >= HB_TUNER_WIN + max lag), fs: sample rate */
static inline hb_tuner_result hb_tuner_detect(const float *x, int n, float fs) {
  hb_tuner_result r = hb_tuner_none();
  int W = HB_TUNER_WIN;
  int tmin = (int)(fs / 1400.0f), tmax = (int)(fs / 38.0f);
  if (tmin < 2) tmin = 2;
  if (W + tmax + 2 > n) tmax = n - W - 2;
  if (tmax <= tmin + 2) return r;
  float energy = 0.0f;
  for (int i = 0; i < W; i++) energy += x[i] * x[i];
  if (energy / (float)W < 1e-7f) return r; /* below ~-70 dBFS: silent */
  static float d[1400];
  if (tmax >= 1400) tmax = 1399;
  float run = 0.0f;
  d[0] = 1.0f;
  int best = -1;
  for (int t = 1; t <= tmax; t++) {
    float s = 0.0f;
    for (int i = 0; i < W; i++) { float df = x[i] - x[i + t]; s += df * df; }
    run += s;
    d[t] = run > 0.0f ? s * (float)t / run : 1.0f;
    if (t >= tmin && best < 0 && d[t] < 0.15f) {
      while (t + 1 <= tmax) { /* walk to the local minimum */
        float s2 = 0.0f;
        for (int i = 0; i < W; i++) { float df = x[i] - x[i + t + 1]; s2 += df * df; }
        float run2 = run + s2;
        float d2 = s2 * (float)(t + 1) / run2;
        if (d2 >= d[t]) break;
        t++; run = run2; d[t] = d2;
      }
      best = t;
      break;
    }
  }
  if (best < 0) return r;
  float tau = (float)best;
  if (best > 1 && best < tmax) { /* parabolic interpolation (needs d[best+1]) */
    float s3 = 0.0f;
    for (int i = 0; i < W; i++) { float df = x[i] - x[i + best + 1]; s3 += df * df; }
    float dn = s3 * (float)(best + 1) / (run + s3);
    float a = d[best - 1], bb = d[best], c = dn;
    float den = a - 2.0f * bb + c;
    if (fabsf(den) > 1e-9f) tau += 0.5f * (a - c) / den;
  }
  r.hz = fs / tau;
  r.conf = hb_clampf(1.0f - d[best], 0.0f, 1.0f);
  float midi = 69.0f + 12.0f * log2f(r.hz / 440.0f);
  int m = (int)floorf(midi + 0.5f);
  r.cents = (midi - (float)m) * 100.0f;
  r.note = ((m % 12) + 12) % 12;
  r.octave = m / 12 - 1;
  return r;
}

/* Copy the latest n samples out of the telemetry ring (oldest first). */
static inline int hb_tuner_snapshot(const hb_telemetry *t, float *out, int n) {
  if (n > HB_TUNER_RING) n = HB_TUNER_RING;
  uint32_t w = __atomic_load_n(&t->tuner_w, __ATOMIC_ACQUIRE);
  if (w < (uint32_t)n) return 0;
  for (int i = 0; i < n; i++) out[i] = t->tuner_ring[(w - (uint32_t)n + (uint32_t)i) & (HB_TUNER_RING - 1)];
  return n;
}

#endif /* HB_TUNER_H */
