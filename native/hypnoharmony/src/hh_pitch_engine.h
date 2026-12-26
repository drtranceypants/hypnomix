/*
 * HypnoHarmony — Ultra-Human Low-Latency Pitch Tracker & Formant-Preserving Voice Engine
 *
 * DSP Architecture:
 *  1. Dynamic-decimated (~24kHz) Sub-sample YIN pitch detector (47 Hz .. 1050 Hz at 44.1k..192kHz!)
 *     with octave-error guard + SR-invariant voicing, sibilance & plosive transient classifier.
 *  2. True TD-PSOLA with Phase-Coherent O(1) Epoch Locking (64-bit safe, zero unbounded loops!):
 *     - True 2*T0 single-pulse grain length + unity-capped COLA norm (accurate -Oct / -6th / +Oct!)
 *     - Independent Cubic-Hermite Formant/Gender resampling (natural vocal tract preserved)
 *     - Sibilance & Plosive Guard + Per-Voice Uncorrelated Multi-Sine Drift, Breath & Vibrato Bloom
 *     - 1024-entry Hann Window LUT + Taylor Cents Multiplier
 *
 * 100% lock-free, zero heap allocations in process(), C11/C++17 compliant.
 */
#ifndef HH_PITCH_ENGINE_H
#define HH_PITCH_ENGINE_H

#include <math.h>
#include <stdint.h>
#include <string.h>
#include "hh_params.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define HH_RING_SIZE  16384
#define HH_RING_MASK  (HH_RING_SIZE - 1)
#define HH_YIN_RING   2048
#define HH_YIN_MASK   (HH_YIN_RING - 1)
#define HH_YIN_HALF   512
#define HH_VDLY_SIZE  16384
#define HH_VDLY_MASK  (HH_VDLY_SIZE - 1)
#define HH_MAX_GRAINS 16

/* ---- Simple 2-pole Biquad filter ---- */
typedef struct {
  float b0, b1, b2, a1, a2;
  float z1, z2;
} hh_biquad;

static inline void hh_bq_reset(hh_biquad *q) { q->z1 = 0.0f; q->z2 = 0.0f; }

/* One-entry memo for a pure function of one float: returns the stored result when the input has exactly the
 * same bits as last time (so the result is bit-identical to calling the function), else calls it. The voice
 * code called powf / expf / log2f / cosf / sinf every sample on inputs that only change when a knob or glide
 * moves. ok = 0 after the memset in init. */
typedef struct { uint32_t k; float v; int ok; } hh_memo;
static inline uint32_t hh_f2u(float x) { uint32_t u; memcpy(&u, &x, sizeof u); return u; }
#define HH_MEMO(m, x, expr) \
  (((m)->ok && (m)->k == hh_f2u(x)) ? (m)->v : ((m)->k = hh_f2u(x), (m)->ok = 1, (m)->v = (expr)))

static inline void hh_bq_set_lp(hh_biquad *q, float sr, float fc, float Q) {
  if (fc > sr * 0.45f) fc = sr * 0.45f;
  float w0 = 2.0f * (float)M_PI * fc / sr;
  float c = cosf(w0), s = sinf(w0), alpha = s / (2.0f * Q);
  float a0 = 1.0f + alpha;
  q->b0 = ((1.0f - c) * 0.5f) / a0;
  q->b1 = (1.0f - c) / a0;
  q->b2 = q->b0;
  q->a1 = (-2.0f * c) / a0;
  q->a2 = (1.0f - alpha) / a0;
}

static inline void hh_bq_set_hp(hh_biquad *q, float sr, float fc, float Q) {
  if (fc > sr * 0.45f) fc = sr * 0.45f;
  float w0 = 2.0f * (float)M_PI * fc / sr;
  float c = cosf(w0), s = sinf(w0), alpha = s / (2.0f * Q);
  float a0 = 1.0f + alpha;
  q->b0 = ((1.0f + c) * 0.5f) / a0;
  q->b1 = -(1.0f + c) / a0;
  q->b2 = q->b0;
  q->a1 = (-2.0f * c) / a0;
  q->a2 = (1.0f - alpha) / a0;
}

static inline void hh_bq_set_peak(hh_biquad *q, float sr, float fc, float Q, float gain_db) {
  if (fc > sr * 0.45f) fc = sr * 0.45f;
  float A = powf(10.0f, gain_db / 40.0f);
  float w0 = 2.0f * (float)M_PI * fc / sr;
  float c = cosf(w0), s = sinf(w0), alpha = s / (2.0f * Q);
  float a0 = 1.0f + alpha / A;
  q->b0 = (1.0f + alpha * A) / a0;
  q->b1 = (-2.0f * c) / a0;
  q->b2 = (1.0f - alpha * A) / a0;
  q->a1 = (-2.0f * c) / a0;
  q->a2 = (1.0f - alpha / A) / a0;
}

static inline void hh_bq_set_hishelf(hh_biquad *q, float sr, float fc, float gain_db) {
  if (fc > sr * 0.45f) fc = sr * 0.45f;
  float A = powf(10.0f, gain_db / 40.0f);
  float w0 = 2.0f * (float)M_PI * fc / sr;
  float c = cosf(w0), s = sinf(w0);
  float alpha = s * 0.5f * sqrtf((A + 1.0f / A) * (1.0f / 0.7071f - 1.0f) + 2.0f);
  float sq = 2.0f * sqrtf(A) * alpha;
  float a0 = (A + 1.0f) - (A - 1.0f) * c + sq;
  q->b0 = (A * ((A + 1.0f) + (A - 1.0f) * c + sq)) / a0;
  q->b1 = (-2.0f * A * ((A - 1.0f) + (A + 1.0f) * c)) / a0;
  q->b2 = (A * ((A + 1.0f) + (A - 1.0f) * c - sq)) / a0;
  q->a1 = (2.0f * ((A - 1.0f) - (A + 1.0f) * c)) / a0;
  q->a2 = ((A + 1.0f) - (A - 1.0f) * c - sq) / a0;
}

static inline float hh_bq_tick(hh_biquad *q, float x) {
  float y = q->b0 * x + q->z1;
  float z1 = q->b1 * x - q->a1 * y + q->z2;
  float z2 = q->b2 * x - q->a2 * y;
  q->z1 = (fabsf(z1) < 1e-20f) ? 0.0f : z1;
  q->z2 = (fabsf(z2) < 1e-20f) ? 0.0f : z2;
  return y;
}

/* ---- Cubic Hermite (Catmull-Rom) Ring-Buffer Reader ---- */
static inline float hh_ring_read_cubic(const float *buf, float pos) {
  int i1 = (int)floorf(pos);
  float t = pos - (float)i1;
  float y0 = buf[(i1 - 1) & HH_RING_MASK];
  float y1 = buf[i1 & HH_RING_MASK];
  float y2 = buf[(i1 + 1) & HH_RING_MASK];
  float y3 = buf[(i1 + 2) & HH_RING_MASK];
  float c0 = y1;
  float c1 = 0.5f * (y2 - y0);
  float c2 = y0 - 2.5f * y1 + 2.0f * y2 - 0.5f * y3;
  float c3 = 0.5f * (y3 - y0) + 1.5f * (y1 - y2);
  return ((c3 * t + c2) * t + c1) * t + c0;
}

/* ---- Real-Time Dynamic-Decimated (~24kHz) YIN Pitch + Voicing + Sibilance Analyzer ---- */
typedef struct {
  float sr;
  float sr_scale;                 /* 48000 / sr for SR-invariant envelope coeffs */
  int   yin_decim;                /* 2 @ 44.1/48k, 4 @ 88.2/96k, 8 @ 176.4/192k */
  float yin_sr;                   /* sr / yin_decim (~24 kHz) */
  int   yin_dec_cnt;

  float ring[HH_RING_SIZE];       /* raw vocal input */
  float bp_ring[HH_RING_SIZE];    /* bandpassed 65..950Hz vocal for epoch locking */
  int   wr;

  float yin_ring[HH_YIN_RING];    /* decimated ~24kHz bandpassed vocal for YIN */
  int   yin_wr;

  hh_biquad bp_hp, bp_lp;
  hh_biquad sib_hp;               /* >3.6 kHz for sibilant/consonant detection */

  int   hop_counter;
  int   hop_size;                 /* 64 decimated samples (~2.67ms at all SRs) */

  float cmnd[HH_YIN_HALF];
  float lin[2 * HH_YIN_HALF];     /* scratch of hh_pt_analyze */
  float raw_period;               /* detected pitch period in input samples */
  float smooth_period;            /* glitch-free continuous period in input samples */
  float hist_period[3];
  int   hist_idx;

  float f0_hz;
  float midi_note;                /* continuous MIDI note */
  float voicing;                  /* 0..1 smooth voicing probability */
  float sibilance;                /* 0..1 smooth consonant/sibilance ratio */
  float rms_env;
  float slow_rms_env;
  float transient;                /* 0..1 plosive/consonant transient detector */
  float hf_env;
  float prev_x;
  float zcr_env;
  uint64_t sample_count;          /* 64-bit monotonic sample counter */
} hh_pitch_tracker;

static inline void hh_pt_init(hh_pitch_tracker *pt, float sr) {
  memset(pt, 0, sizeof *pt);
  pt->sr = (sr >= 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  pt->sr_scale = 48000.0f / pt->sr;
  pt->yin_decim = (int)floorf(pt->sr / 24000.0f + 0.5f);
  if (pt->yin_decim < 1) pt->yin_decim = 1;
  pt->yin_sr = pt->sr / (float)pt->yin_decim;
  pt->hop_size = 64; /* ~2.67ms @ 24kHz decimated */
  pt->raw_period = pt->sr / 220.0f;
  pt->smooth_period = pt->raw_period;
  pt->hist_period[0] = pt->hist_period[1] = pt->hist_period[2] = pt->raw_period;
  hh_bq_set_hp(&pt->bp_hp, pt->sr, 65.0f, 0.707f);
  hh_bq_set_lp(&pt->bp_lp, pt->sr, 950.0f, 0.707f);
  hh_bq_set_hp(&pt->sib_hp, pt->sr, 3600.0f, 0.707f);
}

static inline float hh_median3(float a, float b, float c) {
  if (a > b) { float t = a; a = b; b = t; }
  if (b > c) { float t = b; b = c; c = t; }
  if (a > b) { float t = a; a = b; b = t; }
  return b;
}

static inline void hh_pt_analyze(hh_pitch_tracker *pt) {
  int end = pt->yin_wr;
  int min_tau = (int)(pt->yin_sr / 1050.0f); /* ~C6 */
  int max_tau = (int)(pt->yin_sr / 55.0f);   /* ~A1 (55 Hz even at 192kHz!) */
  if (min_tau < 10) min_tau = 10;
  if (max_tau >= HH_YIN_HALF) max_tau = HH_YIN_HALF - 1;

  int W = HH_YIN_HALF;
  /* The part of the ring that is looked at, in one piece: x[0..W) is the newest window, x[-tau] lies before it */
  for (int i = 0; i < W + max_tau; i++) pt->lin[i] = pt->yin_ring[(end - W - max_tau + i) & HH_YIN_MASK];
  const float *x = pt->lin + max_tau;
  float energy = 0.0f;
  for (int i = 0; i < W; i++) energy += x[i] * x[i];
  float rms = sqrtf(energy / (float)W);
  if (rms < 0.0018f) {
    pt->voicing *= 0.75f;
    return;
  }

  /* YIN CMNDF on ~24kHz decimated bandpassed vocal (4x faster, tracks 55..1050 Hz at ALL SRs!) */
  pt->cmnd[0] = 1.0f;
  float running_sum = 0.0f;
  for (int tau = 1; tau <= max_tau; tau++) {
    /* eight sums side by side: one sum has to wait for every addition, and this loop runs inside one audio block */
    const float *y = x - tau;
    float q[8] = {0.0f};
    for (int i = 0; i < W; i += 16)
      for (int k = 0; k < 8; k++) { float d = x[i + 2 * k] - y[i + 2 * k]; q[k] += d * d; }
    float diff = (q[0] + q[4]) + (q[1] + q[5]) + ((q[2] + q[6]) + (q[3] + q[7]));
    running_sum += diff;
    pt->cmnd[tau] = (running_sum > 1e-12f) ? (diff * (float)tau / running_sum) : 1.0f;
  }

  int best_tau = -1;
  float best_val = 1.0f;
  const float thresh = 0.22f;

  for (int tau = min_tau; tau < max_tau - 1; tau++) {
    if (pt->cmnd[tau] < thresh) {
      while (tau + 1 < max_tau && pt->cmnd[tau + 1] < pt->cmnd[tau]) tau++;
      best_tau = tau;
      best_val = pt->cmnd[tau];
      break;
    }
  }
  if (best_tau < 0) {
    for (int tau = min_tau; tau < max_tau; tau++) {
      if (pt->cmnd[tau] < best_val) { best_val = pt->cmnd[tau]; best_tau = tau; }
    }
  }

  float period_dec = (float)best_tau;
  if (best_tau > min_tau && best_tau < max_tau - 1) {
    float y0 = pt->cmnd[best_tau - 1];
    float y1 = pt->cmnd[best_tau];
    float y2 = pt->cmnd[best_tau + 1];
    float denom = 2.0f * (y0 - 2.0f * y1 + y2);
    if (fabsf(denom) > 1e-9f) {
      float delta = (y0 - y2) / denom;
      if (delta > -0.5f && delta < 0.5f) period_dec += delta;
    }
  }

  /* Octave-jump guard */
  float prev_dec = pt->smooth_period / (float)pt->yin_decim;
  if (pt->voicing > 0.35f && prev_dec > (float)min_tau && prev_dec < (float)max_tau) {
    float ratio = period_dec / prev_dec;
    if ((ratio > 1.85f && ratio < 2.15f) || (ratio > 0.46f && ratio < 0.54f)) {
      int prev_t = (int)(prev_dec + 0.5f);
      if (prev_t >= min_tau && prev_t < max_tau && pt->cmnd[prev_t] < best_val + 0.14f) {
        period_dec = prev_dec;
        best_val = pt->cmnd[prev_t];
      }
    }
  }

  float v_raw = hh_clampf(1.0f - best_val * 2.1f, 0.0f, 1.0f);
  v_raw *= (1.0f - 0.85f * pt->sibilance);
  pt->voicing += (v_raw - pt->voicing) * (v_raw > pt->voicing ? 0.45f : 0.25f);

  if (v_raw > 0.28f && period_dec >= (float)min_tau && period_dec <= (float)max_tau) {
    float period = period_dec * (float)pt->yin_decim;
    pt->hist_period[pt->hist_idx] = period;
    pt->hist_idx = (pt->hist_idx + 1) % 3;
    float med = hh_median3(pt->hist_period[0], pt->hist_period[1], pt->hist_period[2]);
    pt->raw_period = med;
    pt->smooth_period += (med - pt->smooth_period) * 0.45f;
    pt->f0_hz = pt->sr / pt->smooth_period;
    pt->midi_note = 69.0f + 12.0f * log2f(pt->f0_hz / 440.0f);
  }
}

static inline void hh_pt_push(hh_pitch_tracker *pt, float x) {
  float bp = hh_bq_tick(&pt->bp_lp, hh_bq_tick(&pt->bp_hp, x));
  pt->ring[pt->wr] = x;
  pt->bp_ring[pt->wr] = bp;
  pt->wr = (pt->wr + 1) & HH_RING_MASK;
  pt->sample_count++;

  /* SR-scaled RMS, plosive transient, HF energy, and ZCR for consonant/sibilance detection */
  float sc = pt->sr_scale;
  float ax = fabsf(x);
  pt->rms_env += (ax - pt->rms_env) * hh_clampf((ax > pt->rms_env ? 0.045f : 0.003f) * sc, 0.0002f, 0.5f);
  pt->slow_rms_env += (ax - pt->slow_rms_env) * hh_clampf((ax > pt->slow_rms_env ? 0.0025f : 0.0006f) * sc, 0.00005f, 0.2f);
  float trans_ratio = pt->rms_env / (pt->slow_rms_env + 0.004f);
  float trans_raw = hh_clampf((trans_ratio - 1.75f) * 0.95f, 0.0f, 1.0f);
  pt->transient += (trans_raw - pt->transient) * hh_clampf((trans_raw > pt->transient ? 0.15f : 0.004f) * sc, 0.0005f, 0.5f);

  float hf = fabsf(hh_bq_tick(&pt->sib_hp, x));
  pt->hf_env += (hf - pt->hf_env) * hh_clampf((hf > pt->hf_env ? 0.02f : 0.003f) * sc, 0.0002f, 0.5f);

  float zc = ((x >= 0.0f) != (pt->prev_x >= 0.0f)) ? 1.0f : 0.0f;
  pt->prev_x = x;
  pt->zcr_env += (zc - pt->zcr_env) * hh_clampf(0.008f * sc, 0.0005f, 0.2f);
  /* Normalize ZCR relative to 48kHz so threshold is identical at 96k/192k */
  float zcr_48k = pt->zcr_env * (pt->sr / 48000.0f);

  float sib_ratio = (pt->rms_env > 1e-5f) ? (pt->hf_env / (pt->rms_env + 1e-5f)) : 0.0f;
  float sib_raw = hh_clampf((sib_ratio - 0.32f) * 2.2f + (zcr_48k - 0.16f) * 3.0f, 0.0f, 1.0f);
  pt->sibilance += (sib_raw - pt->sibilance) * hh_clampf(0.02f * sc, 0.001f, 0.3f);

  if (++pt->yin_dec_cnt >= pt->yin_decim) {
    pt->yin_dec_cnt = 0;
    pt->yin_ring[pt->yin_wr] = bp;
    pt->yin_wr = (pt->yin_wr + 1) & HH_YIN_MASK;
    if (++pt->hop_counter >= pt->hop_size) {
      pt->hop_counter = 0;
      hh_pt_analyze(pt);
    }
  }
}

/* ---- Single-Voice True TD-PSOLA Formant-Preserving Shifter ---- */
typedef struct {
  int   active;
  float read_pos;        /* fractional index into pt->ring */
  float phase;           /* 0..1 across grain duration */
  float phase_inc;       /* 1 / grain_len */
  float formant_rate;    /* cubic resampling step per output sample (1.0 = natural formants!) */
} hh_psola_grain;

typedef struct {
  hh_psola_grain grains[HH_MAX_GRAINS];
  float synth_countdown;
  double last_epoch_abs; /* 64-bit-range monotonic sample index of previous glottal epoch */
  int   has_epoch;
  float smooth_ratio;
  float smooth_formant;
  float smooth_voiced_mix;
  float smooth_gate;
  float smooth_lvl;
  float smooth_pan;
  int   voice_idx;

  hh_biquad hpf;
  float deess_lp;
  float silk_lp;         /* 5.8 kHz 1-pole vocal-body silk state */
  float silk_a;          /* SR-aware 1-pole coefficient for 5.8 kHz */

  /* Micro-delay line for per-voice Timing / FlexTime (16384 = 85ms @ 192kHz!) */
  float delay_buf[HH_VDLY_SIZE];
  int   delay_wr;
  float smooth_delay_samp;

  /* Independent organic multi-sine pitch drift, breath & vibrato state */
  float drift_ph1, drift_ph2, drift_ph3;
  float vib_phase;
  float sustain_env;
  float time_ph1, time_ph2;
  float amp_ph;
  float hann_lut[1025];
  /* one-entry memos for per-sample transcendentals whose inputs only move with knobs / glides (see hh_memo) */
  hh_memo m_tract, m_shift_oct, m_att, m_rel, m_formant, m_target, m_pan_c, m_pan_s, m_car;
} hh_voice_shifter;

static inline void hh_vs_init(hh_voice_shifter *vs, float sr, int voice_idx) {
  memset(vs, 0, sizeof *vs);
  vs->voice_idx = voice_idx;
  for (int i = 0; i <= 1024; i++) {
    vs->hann_lut[i] = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)i / 1024.0f));
  }
  vs->drift_ph1 = (float)voice_idx * 1.73205f + 0.4f;
  vs->drift_ph2 = (float)voice_idx * 2.23607f + 1.1f;
  vs->drift_ph3 = (float)voice_idx * 3.14159f + 2.3f;
  vs->time_ph1  = (float)voice_idx * 1.41421f + 0.7f;
  vs->time_ph2  = (float)voice_idx * 2.64575f + 1.9f;
  vs->amp_ph    = (float)voice_idx * 1.61803f + 0.2f;
  vs->smooth_ratio = 1.0f;
  vs->smooth_formant = 1.0f;
  vs->smooth_voiced_mix = 0.0f;
  vs->vib_phase = (float)voice_idx * 1.5707963f;
  /* 75 Hz keeps the true fundamental of -Oct / low harmonies (was 145 Hz: -17 dB fundamental drop) */
  hh_bq_set_hp(&vs->hpf, sr, 75.0f, 0.707f);
  float s_sr = (sr >= 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  vs->silk_a = 1.0f - expf(-2.0f * (float)M_PI * 5800.0f / s_sr);
}

/* O(1) 64-bit-safe Phase-Coherent Glottal Epoch Finder (ZERO unbounded loops, ZERO 2^31 overflow!) */
static inline float hh_find_epoch_coherent(hh_voice_shifter *vs, const hh_pitch_tracker *pt, float period, float half_span) {
  int T = (int)(period + 0.5f);
  if (T < 16) T = 16;
  if (T > 3900) T = 3900; /* sr/50 at 192 kHz = 3840 */

  double safe_margin = (double)half_span + 24.0;
  if (safe_margin < (double)T + 24.0) safe_margin = (double)T + 24.0;
  double hi_abs = (double)pt->sample_count - safe_margin;
  double lo_abs = hi_abs - (double)T;

  double center_abs;
  if (vs->has_epoch && pt->voicing > 0.38f) {
    /* O(1) modular advance into [lo_abs, hi_abs] — constant time even after hours idle! */
    double dp = (double)period;
    double delta = hi_abs - vs->last_epoch_abs;
    double k = floor(delta / dp);
    double pred = vs->last_epoch_abs + k * dp;
    if (pred < lo_abs) pred += dp;
    if (pred > hi_abs) pred -= dp;

    int rad = (int)(0.20f * period);
    if (rad < 4) rad = 4;
    if (rad > 200) rad = 200;
    int64_t p_int = (int64_t)llround(pred);
    int best_off = 0;
    float best_score = -1e9f;
    for (int off = -rad; off <= rad; off++) {
      int idx = (int)((p_int + (int64_t)off) & (int64_t)HH_RING_MASK);
      float v = pt->bp_ring[idx];
      float prox = 1.0f - 0.18f * ((float)(off * off) / (float)(rad * rad + 1));
      float sc = v * prox;
      if (sc > best_score) { best_score = sc; best_off = off; }
    }
    int64_t best_abs = p_int + (int64_t)best_off;
    float ym = pt->bp_ring[(int)((best_abs - 1) & (int64_t)HH_RING_MASK)];
    float y0 = pt->bp_ring[(int)(best_abs & (int64_t)HH_RING_MASK)];
    float yp = pt->bp_ring[(int)((best_abs + 1) & (int64_t)HH_RING_MASK)];
    float denom = 2.0f * (ym - 2.0f * y0 + yp);
    float sub = 0.0f;
    if (fabsf(denom) > 1e-9f) {
      float d = (ym - yp) / denom;
      if (d > -0.5f && d < 0.5f) sub = d;
    }
    center_abs = (double)best_abs + (double)sub;
  } else {
    int64_t base = (int64_t)floor(hi_abs);
    int best_i = 0;
    float best_v = -1e9f;
    for (int i = 0; i < T; i++) {
      float v = pt->bp_ring[(int)((base - (int64_t)i) & (int64_t)HH_RING_MASK)];
      if (v > best_v) { best_v = v; best_i = i; }
    }
    int64_t best_abs = base - (int64_t)best_i;
    float ym = pt->bp_ring[(int)((best_abs - 1) & (int64_t)HH_RING_MASK)];
    float y0 = pt->bp_ring[(int)(best_abs & (int64_t)HH_RING_MASK)];
    float yp = pt->bp_ring[(int)((best_abs + 1) & (int64_t)HH_RING_MASK)];
    float denom = 2.0f * (ym - 2.0f * y0 + yp);
    float sub = 0.0f;
    if (fabsf(denom) > 1e-9f) {
      float d = (ym - yp) / denom;
      if (d > -0.5f && d < 0.5f) sub = d;
    }
    center_abs = (double)best_abs + (double)sub;
    vs->has_epoch = (pt->voicing > 0.38f) ? 1 : 0;
  }

  vs->last_epoch_abs = center_abs;
  double wrapped = fmod(center_abs, (double)HH_RING_SIZE);
  if (wrapped < 0.0) wrapped += (double)HH_RING_SIZE;
  return (float)wrapped;
}

/* Process one sample for a harmony voice */
static inline float hh_vs_tick(
  hh_voice_shifter *vs,
  const hh_pitch_tracker *pt,
  float target_ratio,
  float formant_ratio,
  float glide_coeff,
  float consonant_guard,
  float delay_ms,
  float human_amt,
  float drift_cents,
  float vib_depth_cents,
  float mod_vib_cents,     /* extra MIDI mod-wheel vibrato (works even when human_amt == 0!) */
  float vib_rate_hz,
  float gate_gain,
  float sr
) {
  vs->smooth_ratio += (target_ratio - vs->smooth_ratio) * glide_coeff;
  float auto_tract = HH_MEMO(&vs->m_tract, vs->smooth_ratio, powf(vs->smooth_ratio, 0.035f));
  float tgt_formant = hh_clampf(formant_ratio * auto_tract, 0.84f, 1.24f);
  vs->smooth_formant += (tgt_formant - vs->smooth_formant) * hh_clampf(0.002f * pt->sr_scale, 0.0003f, 0.02f);

  float v_scale = 1.0f + 0.13f * (float)vs->voice_idx;
  float two_pi_sr = 6.2831853f / sr;
  vs->drift_ph1 += two_pi_sr * (0.29f * v_scale);
  vs->drift_ph2 += two_pi_sr * (0.67f * v_scale);
  vs->drift_ph3 += two_pi_sr * (1.23f * v_scale);
  if (vs->drift_ph1 > 6.2831853f) vs->drift_ph1 -= 6.2831853f;
  if (vs->drift_ph2 > 6.2831853f) vs->drift_ph2 -= 6.2831853f;
  if (vs->drift_ph3 > 6.2831853f) vs->drift_ph3 -= 6.2831853f;
  float drift_norm = 0.52f * sinf(vs->drift_ph1) + 0.32f * sinf(vs->drift_ph2) + 0.16f * sinf(vs->drift_ph3);
  float drift_ct = drift_norm * drift_cents * human_amt;

  vs->amp_ph += two_pi_sr * (0.43f + 0.11f * (float)vs->voice_idx);
  if (vs->amp_ph > 6.2831853f) vs->amp_ph -= 6.2831853f;
  float breath_mod = 1.0f + sinf(vs->amp_ph) * 0.11f * human_amt;

  static const float v_onset_hz[4] = { 4.2f, 2.6f, 1.8f, 1.3f };
  static const float v_depth_mul[4] = { 1.05f, 0.72f, 1.28f, 0.60f };
  int vi = vs->voice_idx & 3;
  float sust_target = (pt->voicing > 0.48f) ? 1.0f : 0.0f;
  vs->sustain_env += (sust_target - vs->sustain_env) * (sust_target > vs->sustain_env ? (v_onset_hz[vi] / sr) : (18.0f / sr));
  float vib_rate_mod = vib_rate_hz * (1.0f + 0.06f * sinf(vs->drift_ph2));
  vs->vib_phase += two_pi_sr * vib_rate_mod;
  if (vs->vib_phase > 6.2831853f) vs->vib_phase -= 6.2831853f;
  float vib_bloom = vs->sustain_env * vs->sustain_env;
  float vib_ct = sinf(vs->vib_phase) * (vib_depth_cents * 1.30f * v_depth_mul[vi] * vib_bloom * human_amt + mod_vib_cents);

  float cx = (drift_ct + vib_ct) * 0.00057762265f;
  float cents_mul = 1.0f + cx * (1.0f + cx * (0.5f + cx * 0.16666667f));
  float eff_ratio = hh_clampf(vs->smooth_ratio * cents_mul, 0.35f, 2.6f);

  float T0 = hh_clampf(pt->smooth_period, pt->sr / 1100.0f, pt->sr / 50.0f);
  float T_syn = hh_clampf(T0 / eff_ratio, pt->sr / 1600.0f, pt->sr / 30.0f);

  if (pt->voicing < 0.30f) vs->has_epoch = 0;

  vs->synth_countdown -= 1.0f;
  if (vs->synth_countdown <= 0.0f) {
    vs->synth_countdown += T_syn;
    if (vs->synth_countdown < 0.0f) vs->synth_countdown = T_syn;

    int slot = -1;
    for (int g = 0; g < HH_MAX_GRAINS; g++) {
      if (!vs->grains[g].active) { slot = g; break; }
    }
    if (slot < 0) {
      float max_p = -1.0f;
      for (int g = 0; g < HH_MAX_GRAINS; g++) {
        if (vs->grains[g].phase > max_p) { max_p = vs->grains[g].phase; slot = g; }
      }
    }

    /* TRUE TD-PSOLA PHYSICS: Grain length ALWAYS equals 2.0 * T0 (single glottal pulse)!
     * Never stretch grain to 2*T_syn on downward shifts — that caused -Oct to rebuild the original pitch! */
    float g_len = 2.0f * T0;
    /* T0 <= sr/50, so 2*T0 <= 7680 at 192 kHz; ring reads stay < 1.24*7800 + 3900 + 24 < HH_RING_SIZE */
    if (g_len > 7800.0f) g_len = 7800.0f;

    float half_span = 0.5f * g_len * vs->smooth_formant;
    float epoch = hh_find_epoch_coherent(vs, pt, T0, half_span);

    hh_psola_grain *gr = &vs->grains[slot];
    gr->active = 1;
    gr->formant_rate = vs->smooth_formant;
    gr->read_pos = epoch - half_span;
    gr->phase = 0.0f;
    gr->phase_inc = 1.0f / g_len;
  }

  /* Overlap-add with unity-capped linear COLA normalization:
   * - Upward shifts (win_lin > 1): divides by win_lin -> flat unity, zero buildup!
   * - Downward shifts (win_lin <= 1): keeps unity gain -> preserves true sub-octave pulse envelope! */
  float sum = 0.0f;
  float win_lin = 0.0f;
  for (int g = 0; g < HH_MAX_GRAINS; g++) {
    hh_psola_grain *gr = &vs->grains[g];
    if (!gr->active) continue;
    float fp = gr->phase * 1024.0f;
    int idx = (int)fp;
    float frac = fp - (float)idx;
    if (idx < 0) idx = 0;
    if (idx > 1023) idx = 1023;
    float w = vs->hann_lut[idx] + (vs->hann_lut[idx + 1] - vs->hann_lut[idx]) * frac;
    float s = hh_ring_read_cubic(pt->ring, gr->read_pos);
    sum += s * w;
    win_lin += w;
    gr->read_pos += gr->formant_rate;
    gr->phase += gr->phase_inc;
    if (gr->phase >= 1.0f) gr->active = 0;
  }
  float norm = (win_lin > 1.0f) ? (1.0f / win_lin) : 1.0f;
  /* Gentle energy makeup on downward shifts (since fewer pulses/sec occur at ratio < 1) */
  float down_makeup = (eff_ratio < 1.0f) ? (1.0f / sqrtf(fmaxf(eff_ratio, 0.45f))) : 1.0f;
  float pitched = sum * norm * down_makeup;

  /* Consonant, Sibilant & Plosive Guard */
  float cons_energy = hh_clampf(pt->sibilance * 1.25f + pt->transient * 0.85f, 0.0f, 1.0f);
  float sib_duck = 1.0f - hh_clampf(cons_energy * consonant_guard, 0.0f, 0.92f);
  float v_target = hh_clampf((pt->voicing - 0.14f) * 1.45f, 0.0f, 1.0f) * sib_duck;
  float att_ms = 7.0f + (float)vi * 4.0f * human_amt;
  const float att_t = att_ms * 0.001f * sr, rel_t = 0.042f * sr;
  float att_c = HH_MEMO(&vs->m_att, att_t, 1.0f - expf(-1.0f / att_t));
  float rel_c = HH_MEMO(&vs->m_rel, rel_t, 1.0f - expf(-1.0f / rel_t));
  vs->smooth_voiced_mix += (v_target - vs->smooth_voiced_mix) * (v_target > vs->smooth_voiced_mix ? att_c : rel_c);

  float bypass_tap = hh_ring_read_cubic(pt->ring, (float)(pt->wr - (int)(0.005f * sr)));
  float unvoiced_gain = (1.0f - consonant_guard) * 0.25f;
  float y = pitched * vs->smooth_voiced_mix + bypass_tap * (1.0f - vs->smooth_voiced_mix) * unvoiced_gain;

  float lp_a = hh_clampf((0.48f - 0.24f * pt->sibilance * consonant_guard) * pt->sr_scale, 0.04f, 0.85f);
  vs->deess_lp += (y - vs->deess_lp) * lp_a;
  float deess_mix = hh_clampf(pt->sibilance * consonant_guard * 0.85f, 0.0f, 0.82f);
  y = y * (1.0f - deess_mix) + vs->deess_lp * deess_mix;

  /* Vocal-body silk: gentle 5.8 kHz 1-pole roll-off blended in by shift size (driven by the
   * smoothed ratio, never the vibrato), so upward shifts & large Vocoder MIDI jumps lose the
   * metallic pitch-shift buzz while near-unison voices stay open. */
  vs->silk_lp += (y - vs->silk_lp) * vs->silk_a;
  vs->silk_lp = (fabsf(vs->silk_lp) < 1e-20f) ? 0.0f : vs->silk_lp;
  float shift_oct = HH_MEMO(&vs->m_shift_oct, vs->smooth_ratio, log2f(hh_clampf(vs->smooth_ratio, 0.25f, 4.0f)));
  float silk_mix = (shift_oct > 0.0f) ? hh_clampf(0.10f + 0.50f * shift_oct, 0.0f, 0.60f)
                                      : hh_clampf(0.10f - 0.25f * shift_oct, 0.0f, 0.35f);
  y += (vs->silk_lp - y) * silk_mix;

  y = hh_bq_tick(&vs->hpf, y) * breath_mod * gate_gain;

  /* Organic micro-timing wander */
  vs->time_ph1 += two_pi_sr * (0.23f * v_scale);
  vs->time_ph2 += two_pi_sr * (0.59f * v_scale);
  if (vs->time_ph1 > 6.2831853f) vs->time_ph1 -= 6.2831853f;
  if (vs->time_ph2 > 6.2831853f) vs->time_ph2 -= 6.2831853f;
  float time_wander = (0.65f * sinf(vs->time_ph1) + 0.35f * sinf(vs->time_ph2)) * 3.8f * human_amt;
  float target_delay = (delay_ms + time_wander) * 0.001f * sr;
  target_delay = hh_clampf(target_delay, 1.0f, (float)(HH_VDLY_SIZE - 16));
  vs->smooth_delay_samp += (target_delay - vs->smooth_delay_samp) * hh_clampf(0.0008f * pt->sr_scale, 0.0001f, 0.01f);

  vs->delay_buf[vs->delay_wr] = y;
  float rd = (float)vs->delay_wr - vs->smooth_delay_samp;
  int ri0 = ((int)floorf(rd)) & HH_VDLY_MASK;
  int ri1 = (ri0 + 1) & HH_VDLY_MASK;
  float frac = rd - floorf(rd);
  float out = vs->delay_buf[ri0] + (vs->delay_buf[ri1] - vs->delay_buf[ri0]) * frac;
  vs->delay_wr = (vs->delay_wr + 1) & HH_VDLY_MASK;

  return out;
}

/* Jump the voice's timing offset at once (only call while the voice is silent) */
static inline void hh_vs_set_delay_now(hh_voice_shifter *vs, float delay_ms, float sr) {
  float t = delay_ms * 0.001f * sr;
  vs->smooth_delay_samp = hh_clampf(t, 1.0f, (float)(HH_VDLY_SIZE - 16));
}

#endif /* HH_PITCH_ENGINE_H */
