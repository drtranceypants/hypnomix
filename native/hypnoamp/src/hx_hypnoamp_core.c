/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 Dr. Trance and hypnomix contributors */
/*
 * HypnoAmp — Real-time-safe Neural Amp & Cabinet IR DSP Core (C11).
 * Zero external dependencies beyond the C11 standard library + libm.
 *
 * Memory: the control thread builds complete cab / model objects on the heap and publishes
 * them with one atomic pointer exchange. The audio path never allocates, frees or locks.
 */

#include "hx_hypnoamp_core.h"

#include <math.h>
#include <stdlib.h>
#include <string.h>

#define HX_PI 3.14159265358979323846
#define HX_DENORM_THRESH 1.0e-24f
#define HX_CTL_PERIOD 16u     /* filter coefficients are refreshed every 16 samples */
#define HX_WET_LIMIT 16.0f    /* +24 dBFS: keeps a corrupt input from upsetting filter state */

#if defined(_MSC_VER)
#define HX_RESTRICT __restrict
#else
#define HX_RESTRICT __restrict__
#endif

/* ---- Lock-free primitives (GCC / Clang builtins, MSVC intrinsics) ---- */
#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
static void *hx_ptr_xchg(void *volatile *p, void *v) { return _InterlockedExchangePointer(p, v); }
static void *hx_ptr_load(void *volatile *p) { return _InterlockedCompareExchangePointer(p, NULL, NULL); }
static int32_t hx_i32_xchg(volatile int32_t *p, int32_t v) {
  return (int32_t)_InterlockedExchange((volatile long *)p, (long)v);
}
static int32_t hx_i32_load(const volatile int32_t *p) {
  return (int32_t)_InterlockedOr((volatile long *)p, 0L);
}
static void hx_i32_store(volatile int32_t *p, int32_t v) { (void)hx_i32_xchg(p, v); }
#else
static inline void *hx_ptr_xchg(void *volatile *p, void *v) { return __atomic_exchange_n(p, v, __ATOMIC_ACQ_REL); }
static inline void *hx_ptr_load(void *volatile *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
static inline int32_t hx_i32_xchg(volatile int32_t *p, int32_t v) { return __atomic_exchange_n(p, v, __ATOMIC_ACQ_REL); }
static inline int32_t hx_i32_load(const volatile int32_t *p) { return __atomic_load_n(p, __ATOMIC_ACQUIRE); }
static inline void hx_i32_store(volatile int32_t *p, int32_t v) { __atomic_store_n(p, v, __ATOMIC_RELEASE); }
#endif

/* ---- Hardware flush-to-zero guard (restores caller FPU state on exit) ---- */
#if defined(__aarch64__) && defined(__GNUC__)
typedef unsigned long long hx_amp_fpstate_t;
static inline hx_amp_fpstate_t hx_amp_ftz_enter(void) {
  hx_amp_fpstate_t prev = 0;
  __asm__ __volatile__("mrs %0, fpcr" : "=r"(prev));
  __asm__ __volatile__("msr fpcr, %0" : : "r"(prev | (1ULL << 24)));
  return prev;
}
static inline void hx_amp_ftz_leave(hx_amp_fpstate_t prev) {
  __asm__ __volatile__("msr fpcr, %0" : : "r"(prev));
}
#elif defined(__SSE2__) || defined(__x86_64__) || defined(_M_X64)
#include <xmmintrin.h>
typedef unsigned int hx_amp_fpstate_t;
static inline hx_amp_fpstate_t hx_amp_ftz_enter(void) {
  hx_amp_fpstate_t prev = _mm_getcsr();
  _mm_setcsr(prev | 0x8040u);
  return prev;
}
static inline void hx_amp_ftz_leave(hx_amp_fpstate_t prev) {
  _mm_setcsr(prev);
}
#else
typedef unsigned int hx_amp_fpstate_t;
static inline hx_amp_fpstate_t hx_amp_ftz_enter(void) { return 0u; }
static inline void hx_amp_ftz_leave(hx_amp_fpstate_t prev) { (void)prev; }
#endif

/* ---- Small helpers ---- */
static inline float hx_clampf(float v, float lo, float hi) {
  if (!isfinite(v)) return lo;
  return v < lo ? lo : (v > hi ? hi : v);
}

static inline float hx_sanitize(float x) {
  if (!isfinite(x)) return 0.0f;
  if (fabsf(x) < HX_DENORM_THRESH) return 0.0f;
  return x;
}

/* One-pole coefficient tuned at 48 kHz, converted to any rate and any step length. */
static float hx_sr_coef(float a_48k, float sr, float step) {
  return (float)(1.0 - pow(1.0 - (double)a_48k, (double)step * (double)HX_AMP_REF_SR / (double)sr));
}

static float hx_db_to_lin(float db) {
  return powf(10.0f, db * 0.05f);
}

/* One smoothing step that lands exactly on its target once it is within eps. */
static inline void hx_slew(float *cur, float target, float coef, float eps) {
  const float d = target - *cur;
  *cur = fabsf(d) <= eps ? target : *cur + coef * d;
}

static int hx_rate_ok(float sr) {
  return isfinite(sr) && sr >= HX_AMP_MIN_SR && sr <= HX_AMP_MAX_SR;
}

static void hx_set_err(char *buf, size_t cap, const char *msg) {
  if (!buf || cap == 0u || !msg) return;
  size_t n = strlen(msg);
  if (n > cap - 1u) n = cap - 1u;
  memcpy(buf, msg, n);
  buf[n] = '\0';
}

/*
 * tanh as a 13/6 rational polynomial: within 3e-7 of libm over the whole range, no calls or
 * branches, so four oversampled values (or a network layer) are shaped as one vector.
 */
static inline float hx_tanh(float v) {
  const float x = v > 7.905f ? 7.905f : (v < -7.905f ? -7.905f : v);
  const float x2 = x * x;
  const float p = x * (4.89352455891786e-03f + x2 * (6.37261928875436e-04f + x2 * (1.48572235717979e-05f +
                  x2 * (5.12229709037114e-08f + x2 * (-8.60467152213735e-11f +
                  x2 * (2.00018790482477e-13f + x2 * -2.76076847742355e-16f))))));
  const float q = 4.89352518554385e-03f + x2 * (2.26843463243900e-03f +
                  x2 * (1.18534705686654e-04f + x2 * 1.19825839466702e-06f));
  return p / q;
}

static inline float hx_sigmoid(float v) {
  return 0.5f + 0.5f * hx_tanh(0.5f * v);
}

/* Contiguous dot product; 16 explicit lanes vectorise without any fast-math flag. */
static float hx_dot(const float *HX_RESTRICT a, const float *HX_RESTRICT b, uint32_t n) {
  float acc[16] = {0.0f};
  uint32_t i = 0u;
  for (; i + 16u <= n; i += 16u) {
    for (uint32_t k = 0u; k < 16u; ++k) acc[k] += a[i + k] * b[i + k];
  }
  float tail = 0.0f;
  for (; i < n; ++i) tail += a[i] * b[i];
  for (uint32_t k = 0u; k < 8u; ++k) acc[k] += acc[k + 8u];
  for (uint32_t k = 0u; k < 4u; ++k) acc[k] += acc[k + 4u];
  return tail + ((acc[0] + acc[2]) + (acc[1] + acc[3]));
}

/* Kaiser-windowed sinc, u in source samples, `half` = window half width, `fc` = 0..1 of Nyquist. */
static double hx_bessel_i0(double x) {
  double sum = 1.0, term = 1.0;
  for (int k = 1; k < 40; ++k) {
    const double f = x / (2.0 * (double)k);
    term *= f * f;
    sum += term;
    if (term < 1e-14 * sum) break;
  }
  return sum;
}

static double hx_ksinc(double u, double half, double fc, double beta, double inv_i0) {
  const double w = u / half;
  if (w <= -1.0 || w >= 1.0) return 0.0;
  const double a = HX_PI * fc * u;
  const double s = fabs(a) < 1e-9 ? 1.0 : sin(a) / a;
  return fc * s * hx_bessel_i0(beta * sqrt(1.0 - w * w)) * inv_i0;
}

/* ---- RBJ Biquad (TDF2, stereo) ---- */
enum {
  HX_BQ_LP = 0,
  HX_BQ_HP = 1,
  HX_BQ_PEAK = 2,
  HX_BQ_LOSHELF = 3,
  HX_BQ_HISHELF = 4
};

static void hx_bq_set(hx_amp_bq_t *q, int type, float fs, float freq, float Q, float gain_db) {
  freq = hx_clampf(freq, 18.0f, 0.45f * fs);
  Q = hx_clampf(Q, 0.25f, 12.0f);
  gain_db = hx_clampf(gain_db, -24.0f, 24.0f);

  if (q->kok && q->k_type == type &&
      fabsf(q->k_fs - fs) < 1e-3f &&
      fabsf(q->k_f - freq) < 1e-3f &&
      fabsf(q->k_q - Q) < 1e-4f &&
      fabsf(q->k_g - gain_db) < 1e-4f) {
    return;
  }

  q->k_type = type;
  q->k_fs = fs;
  q->k_f = freq;
  q->k_q = Q;
  q->k_g = gain_db;
  q->kok = 1;

  const double w0 = 2.0 * HX_PI * (double)freq / (double)fs;
  const double cw = cos(w0);
  const double sw = sin(w0);
  const double al = sw / (2.0 * (double)Q);
  const double A = pow(10.0, (double)gain_db / 40.0);

  double b0 = 1.0, b1 = 0.0, b2 = 0.0;
  double a0 = 1.0, a1 = 0.0, a2 = 0.0;

  switch (type) {
    case HX_BQ_LP:
      b0 = (1.0 - cw) * 0.5;
      b1 = 1.0 - cw;
      b2 = b0;
      a0 = 1.0 + al;
      a1 = -2.0 * cw;
      a2 = 1.0 - al;
      break;
    case HX_BQ_HP:
      b0 = (1.0 + cw) * 0.5;
      b1 = -(1.0 + cw);
      b2 = b0;
      a0 = 1.0 + al;
      a1 = -2.0 * cw;
      a2 = 1.0 - al;
      break;
    case HX_BQ_PEAK:
      b0 = 1.0 + al * A;
      b1 = -2.0 * cw;
      b2 = 1.0 - al * A;
      a0 = 1.0 + al / A;
      a1 = -2.0 * cw;
      a2 = 1.0 - al / A;
      break;
    case HX_BQ_LOSHELF: {
      const double beta = 2.0 * sqrt(A) * al;
      b0 = A * ((A + 1.0) - (A - 1.0) * cw + beta);
      b1 = 2.0 * A * ((A - 1.0) - (A + 1.0) * cw);
      b2 = A * ((A + 1.0) - (A - 1.0) * cw - beta);
      a0 = (A + 1.0) + (A - 1.0) * cw + beta;
      a1 = -2.0 * ((A - 1.0) + (A + 1.0) * cw);
      a2 = (A + 1.0) + (A - 1.0) * cw - beta;
      break;
    }
    case HX_BQ_HISHELF: {
      const double beta = 2.0 * sqrt(A) * al;
      b0 = A * ((A + 1.0) + (A - 1.0) * cw + beta);
      b1 = -2.0 * A * ((A - 1.0) + (A + 1.0) * cw);
      b2 = A * ((A + 1.0) + (A - 1.0) * cw - beta);
      a0 = (A + 1.0) - (A - 1.0) * cw + beta;
      a1 = 2.0 * ((A - 1.0) - (A + 1.0) * cw);
      a2 = (A + 1.0) - (A - 1.0) * cw - beta;
      break;
    }
    default:
      break;
  }

  if (fabs(a0) < 1e-12) a0 = 1.0;
  const double inv_a0 = 1.0 / a0;
  q->b0 = (float)(b0 * inv_a0);
  q->b1 = (float)(b1 * inv_a0);
  q->b2 = (float)(b2 * inv_a0);
  q->a1 = (float)(a1 * inv_a0);
  q->a2 = (float)(a2 * inv_a0);
}

static inline float hx_bq_tick(hx_amp_bq_t *q, int ch, float x) {
  float y = q->b0 * x + q->z1[ch];
  float z1 = q->b1 * x - q->a1 * y + q->z2[ch];
  float z2 = q->b2 * x - q->a2 * y;
  q->z1[ch] = fabsf(z1) < HX_DENORM_THRESH ? 0.0f : z1;
  q->z2[ch] = fabsf(z2) < HX_DENORM_THRESH ? 0.0f : z2;
  return fabsf(y) < HX_DENORM_THRESH ? 0.0f : y;
}

static void hx_bq_clear(hx_amp_bq_t *q) {
  q->z1[0] = q->z1[1] = q->z2[0] = q->z2[1] = 0.0f;
}

/* ---- Rig Voicing Profiles ---- */
typedef struct {
  const char *name;
  hx_amp_cab_id_t default_cab;
  float def_gain;
  float def_bass;
  float def_mid;
  float def_treble;
  float def_presence;
  float def_master;
  float def_sag;
  float def_cab_mix;
  /* Voicing internals */
  float drive_mult;
  float asym;
  float hpf_hz;
  float lpf_hz;
  float mid_hz;
  float bright_db;
  float output_comp;
} hx_rig_profile_t;

static const hx_rig_profile_t k_rigs[HX_AMP_RIG_COUNT] = {
  /* Clean Twin: high headroom, glassy bright cap, scooped 550Hz mids */
  {"Clean Twin", HX_AMP_CAB_2X12_VINTAGE,
   0.26f, 0.52f, 0.45f, 0.62f, 0.56f, 0.72f, 0.25f, 1.0f,
   1.9f, 0.08f, 68.0f, 8200.0f, 550.0f, 2.5f, 1.05f},
  /* Edge-of-Breakup Tweed: super touch sensitive, warm mid bloom, chewy sag */
  {"Edge-of-Breakup Tweed", HX_AMP_CAB_1X12_OPEN,
   0.46f, 0.54f, 0.58f, 0.56f, 0.50f, 0.70f, 0.62f, 1.0f,
   4.2f, 0.22f, 75.0f, 6800.0f, 680.0f, 1.5f, 0.92f},
  /* British Crunch: upper-mid EL34 bark, classic rock harmonic bite */
  {"British Crunch", HX_AMP_CAB_4X12_GREENBACK,
   0.64f, 0.52f, 0.64f, 0.60f, 0.62f, 0.68f, 0.48f, 1.0f,
   8.5f, 0.28f, 92.0f, 6200.0f, 820.0f, 2.0f, 0.82f},
  /* Modern High-Gain: tight pre-HPF, focused cascaded saturation */
  {"Modern High-Gain", HX_AMP_CAB_4X12_MODERN,
   0.82f, 0.54f, 0.52f, 0.64f, 0.66f, 0.65f, 0.30f, 1.0f,
   16.0f, 0.18f, 118.0f, 5800.0f, 740.0f, 3.0f, 0.74f},
  /* Warm Bass DI: deep low end, gentle tube harmonics, controlled sag */
  {"Warm Bass DI", HX_AMP_CAB_1X15_BASS,
   0.34f, 0.62f, 0.48f, 0.48f, 0.42f, 0.74f, 0.38f, 0.65f,
   2.6f, 0.14f, 30.0f, 5200.0f, 420.0f, 0.0f, 1.00f},
  /* Acoustic Mic: ultra-clean preamp warmth, woody body resonance */
  {"Acoustic Mic", HX_AMP_CAB_ACOUSTIC_MIC,
   0.18f, 0.48f, 0.46f, 0.56f, 0.60f, 0.78f, 0.15f, 0.80f,
   1.25f, 0.04f, 72.0f, 13500.0f, 600.0f, 1.8f, 1.08f}
};

static const char *const k_cab_names[HX_AMP_CAB_COUNT] = {
  "Direct / Cab Off",
  "1x12 Open Back",
  "2x12 Vintage Open",
  "4x12 Greenback",
  "4x12 Modern V30",
  "1x15 Warm Bass",
  "Acoustic Studio Mic"
};

int hx_amp_abi_version(void) {
  return HX_AMP_ABI_VERSION;
}

const char *hx_amp_rig_name(hx_amp_rig_id_t rig) {
  if ((int)rig < 0 || rig >= HX_AMP_RIG_COUNT) return "Unknown";
  return k_rigs[rig].name;
}

const char *hx_amp_cab_name(hx_amp_cab_id_t cab) {
  if ((int)cab < 0 || cab >= HX_AMP_CAB_COUNT) return "Unknown";
  return k_cab_names[cab];
}

const char *hx_nam_arch_name(hx_nam_arch_t arch) {
  switch (arch) {
    case HX_NAM_ARCH_NONE: return "None";
    case HX_NAM_ARCH_WAVENET: return "WaveNet";
    case HX_NAM_ARCH_LSTM: return "LSTM";
    case HX_NAM_ARCH_CONVNET: return "ConvNet";
    case HX_NAM_ARCH_LINEAR: return "Linear";
    default: return "Unknown";
  }
}

void hx_amp_default_params(hx_amp_params_t *out) {
  if (!out) return;
  hx_amp_rig_preset_params(HX_AMP_RIG_EDGE_TWEED, out, NULL);
}

void hx_amp_rig_preset_params(hx_amp_rig_id_t rig, hx_amp_params_t *out, hx_amp_cab_id_t *out_cab) {
  if ((int)rig < 0 || rig >= HX_AMP_RIG_COUNT) rig = HX_AMP_RIG_EDGE_TWEED;
  const hx_rig_profile_t *p = &k_rigs[rig];
  if (out) {
    out->gain = p->def_gain;
    out->bass = p->def_bass;
    out->mid = p->def_mid;
    out->treble = p->def_treble;
    out->presence = p->def_presence;
    out->master = p->def_master;
    out->sag = p->def_sag;
    out->cab_mix = p->def_cab_mix;
    out->input_trim_db = 0.0f;
    out->bypass = 0;
  }
  if (out_cab) *out_cab = p->default_cab;
}

/* ---- Heap objects handed between threads ---- */
typedef struct hx_node {
  struct hx_node *next;
  int is_model;
} hx_node_t;

struct hx_amp_ir {
  hx_node_t node; /* must stay first */
  uint32_t len;      /* taps, 1 .. HX_AMP_MAX_IR_LEN */
  uint32_t predelay; /* dry-path delay matching the resampler's lead-in */
  int stereo;
  int direct;        /* cab off: output = input */
  float *taps_l, *taps_r; /* time order (for inspection) */
  float *rev_l, *rev_r;   /* reversed (for the contiguous FIR) */
};

struct hx_amp_ir_src {
  uint32_t len;
  float sample_rate;
  int stereo, normalize, direct;
  float *l, *r;
};

/* Published in place of a model to mean "go back to the built-in preamp"; never freed. */
static hx_node_t k_unload_node = {NULL, 1};
#define HX_UNLOAD ((void *)&k_unload_node)

/* ---- Cabinet IRs ---- */
#define HX_IR_ZEROS 12.0 /* sinc zero crossings per side */
#define HX_IR_BETA 8.0

static uint32_t hx_max_ir_frames(float sr) {
  const double n = ceil((double)HX_AMP_REF_IR_LEN * (double)sr / (double)HX_AMP_REF_SR);
  return n >= (double)HX_AMP_MAX_IR_LEN ? HX_AMP_MAX_IR_LEN : (uint32_t)n;
}

static hx_amp_ir_src_t *hx_ir_src_new(const float *l, const float *r, uint32_t len, float sr, int normalize) {
  uint32_t keep = hx_max_ir_frames(sr);
  /* The duration limit, not the tap limit, applies to high-rate source files. */
  const double by_time = ceil((double)HX_AMP_REF_IR_LEN * (double)sr / (double)HX_AMP_REF_SR);
  if (by_time > (double)keep) keep = (uint32_t)by_time;
  if (len < keep) keep = len;

  hx_amp_ir_src_t *s = (hx_amp_ir_src_t *)calloc(1u, sizeof(*s) + 2u * (size_t)keep * sizeof(float));
  if (!s) return NULL;
  s->l = (float *)(void *)(s + 1);
  s->r = s->l + keep;
  s->len = keep;
  s->sample_rate = sr;
  s->stereo = r ? 1 : 0;
  s->normalize = normalize ? 1 : 0;
  for (uint32_t i = 0u; i < keep; ++i) {
    s->l[i] = hx_sanitize(l[i]);
    s->r[i] = r ? hx_sanitize(r[i]) : s->l[i];
  }
  if (len > keep && keep > 64u) {
    /* Truncated: ~0.7 ms raised-cosine tail so the cut itself makes no sound */
    uint32_t fade = (uint32_t)(32.0 * (double)sr / (double)HX_AMP_REF_SR);
    if (fade < 8u) fade = 8u;
    if (fade > keep / 2u) fade = keep / 2u;
    for (uint32_t i = 0u; i < fade; ++i) {
      const float w = 0.5f * (1.0f + cosf((float)HX_PI * (float)(i + 1u) / (float)fade));
      s->l[keep - fade + i] *= w;
      s->r[keep - fade + i] *= w;
    }
  }
  return s;
}

/* Built-in cabs are voiced at 48 kHz and resampled like any other IR, so they keep one sound. */
#define HX_BUILTIN_IR_LEN 128u
static hx_amp_ir_src_t *hx_ir_src_builtin(hx_amp_cab_id_t cab) {
  float out_l[HX_BUILTIN_IR_LEN];
  float out_r[HX_BUILTIN_IR_LEN];
  const uint32_t len = HX_BUILTIN_IR_LEN;
  const float sr = HX_AMP_REF_SR;
  if (cab == HX_AMP_CAB_OFF) {
    const float one = 1.0f;
    hx_amp_ir_src_t *off = hx_ir_src_new(&one, NULL, 1u, sr, 0);
    if (off) off->direct = 1;
    return off;
  }

  /* Minimum-phase-like cabinet impulse shaped via cascaded resonant biquads */
  float hpf_hz = 85.0f, lpf_hz = 4800.0f;
  float res1_hz = 135.0f, res1_q = 1.6f, res1_db = 3.2f;
  float res2_hz = 2100.0f, res2_q = 1.8f, res2_db = 2.8f;
  float notch_hz = 950.0f, notch_q = 2.0f, notch_db = -2.2f;
  float room_tap_ms = 1.4f, room_gain = 0.06f;

  switch (cab) {
    case HX_AMP_CAB_1X12_OPEN:
      hpf_hz = 92.0f; lpf_hz = 5200.0f;
      res1_hz = 148.0f; res1_db = 3.5f;
      res2_hz = 2350.0f; res2_db = 2.6f;
      notch_hz = 860.0f; notch_db = -1.8f;
      room_tap_ms = 1.6f; room_gain = 0.08f;
      break;
    case HX_AMP_CAB_2X12_VINTAGE:
      hpf_hz = 78.0f; lpf_hz = 5900.0f;
      res1_hz = 122.0f; res1_db = 3.0f;
      res2_hz = 2850.0f; res2_db = 3.2f;
      notch_hz = 720.0f; notch_db = -2.4f;
      room_tap_ms = 1.8f; room_gain = 0.07f;
      break;
    case HX_AMP_CAB_4X12_GREENBACK:
      hpf_hz = 82.0f; lpf_hz = 4500.0f;
      res1_hz = 115.0f; res1_db = 4.2f;
      res2_hz = 1850.0f; res2_db = 3.6f;
      notch_hz = 3400.0f; notch_db = -3.0f;
      room_tap_ms = 1.2f; room_gain = 0.05f;
      break;
    case HX_AMP_CAB_4X12_MODERN:
      hpf_hz = 88.0f; lpf_hz = 5100.0f;
      res1_hz = 108.0f; res1_db = 4.0f;
      res2_hz = 2650.0f; res2_db = 4.2f;
      notch_hz = 580.0f; notch_db = -2.8f;
      room_tap_ms = 1.1f; room_gain = 0.04f;
      break;
    case HX_AMP_CAB_1X15_BASS:
      hpf_hz = 38.0f; lpf_hz = 3400.0f;
      res1_hz = 78.0f; res1_db = 4.5f;
      res2_hz = 1100.0f; res2_db = 1.8f;
      notch_hz = 360.0f; notch_db = -2.2f;
      room_tap_ms = 1.9f; room_gain = 0.05f;
      break;
    case HX_AMP_CAB_ACOUSTIC_MIC:
      hpf_hz = 65.0f; lpf_hz = 12500.0f;
      res1_hz = 195.0f; res1_q = 2.4f; res1_db = 2.2f;
      res2_hz = 5200.0f; res2_q = 1.1f; res2_db = 2.4f;
      notch_hz = 420.0f; notch_q = 1.8f; notch_db = -1.6f;
      room_tap_ms = 2.1f; room_gain = 0.09f;
      break;
    default:
      break;
  }

  hx_amp_bq_t b_hp, b_lp, b_r1, b_r2, b_nt;
  memset(&b_hp, 0, sizeof(b_hp));
  memset(&b_lp, 0, sizeof(b_lp));
  memset(&b_r1, 0, sizeof(b_r1));
  memset(&b_r2, 0, sizeof(b_r2));
  memset(&b_nt, 0, sizeof(b_nt));

  hx_bq_set(&b_hp, HX_BQ_HP, sr, hpf_hz, 0.72f, 0.0f);
  hx_bq_set(&b_lp, HX_BQ_LP, sr, lpf_hz, 0.78f, 0.0f);
  hx_bq_set(&b_r1, HX_BQ_PEAK, sr, res1_hz, res1_q, res1_db);
  hx_bq_set(&b_r2, HX_BQ_PEAK, sr, res2_hz, res2_q, res2_db);
  hx_bq_set(&b_nt, HX_BQ_PEAK, sr, notch_hz, notch_q, notch_db);

  const uint32_t room_idx_l = (uint32_t)hx_clampf(room_tap_ms * 0.001f * sr, 8.0f, (float)(len - 16u));
  const uint32_t room_idx_r = (uint32_t)hx_clampf((room_tap_ms + 0.35f) * 0.001f * sr, 10.0f, (float)(len - 12u));

  for (uint32_t i = 0; i < len; ++i) {
    float imp_l = (i == 0u) ? 1.0f : 0.0f;
    float imp_r = (i == 0u) ? 1.0f : 0.0f;
    if (i == room_idx_l) imp_l += room_gain;
    if (i == room_idx_r) imp_r -= room_gain * 0.85f;

    float yl = hx_bq_tick(&b_hp, 0, imp_l);
    yl = hx_bq_tick(&b_lp, 0, yl);
    yl = hx_bq_tick(&b_r1, 0, yl);
    yl = hx_bq_tick(&b_r2, 0, yl);
    yl = hx_bq_tick(&b_nt, 0, yl);

    float yr = hx_bq_tick(&b_hp, 1, imp_r);
    yr = hx_bq_tick(&b_lp, 1, yr);
    yr = hx_bq_tick(&b_r1, 1, yr);
    yr = hx_bq_tick(&b_r2, 1, yr);
    yr = hx_bq_tick(&b_nt, 1, yr);

    /* Raised-cosine tail fade on last 16 samples */
    if (i >= len - 16u) {
      float t = (float)(i - (len - 16u)) / 16.0f;
      float w = 0.5f * (1.0f + cosf((float)HX_PI * t));
      yl *= w;
      yr *= w;
    }

    out_l[i] = hx_sanitize(yl);
    out_r[i] = hx_sanitize(yr);
  }
  return hx_ir_src_new(out_l, out_r, len, sr, 1);
}

static float hx_ir_norm_gain(const hx_amp_ir_src_t *s) {
  double el = 0.0, er = 0.0;
  float peak = 0.0f;
  for (uint32_t i = 0u; i < s->len; ++i) {
    el += (double)s->l[i] * (double)s->l[i];
    er += (double)s->r[i] * (double)s->r[i];
    if (fabsf(s->l[i]) > peak) peak = fabsf(s->l[i]);
    if (fabsf(s->r[i]) > peak) peak = fabsf(s->r[i]);
  }
  /* Measure as if the IR were at 48 kHz, so its level does not depend on any sample rate */
  const double to_ref = (double)s->sample_rate / (double)HX_AMP_REF_SR;
  const double energy = 0.5 * (el + er) * to_ref;
  peak *= (float)to_ref;
  if (energy <= 1e-12) return 1.0f;
  float norm = (float)(1.0 / sqrt(energy));
  /* Safety ceiling so very spiky IRs never jump excessively */
  if (peak * norm > 3.5f) norm = 3.5f / peak;
  return hx_clampf(norm, 0.05f, 12.0f);
}

static hx_amp_ir_t *hx_ir_build(const hx_amp_ir_src_t *s, float engine_sr) {
  const double ratio = (double)engine_sr / (double)s->sample_rate;
  const int resample = !s->direct && fabs(ratio - 1.0) > 1e-6;
  const uint32_t cap = hx_max_ir_frames(engine_sr);
  uint32_t len = s->len, predelay = 0u;
  if (resample) {
    predelay = (uint32_t)ceil(HX_IR_ZEROS * (ratio > 1.0 ? ratio : 1.0));
    const double want = ceil((double)(s->len - 1u) * ratio) + 2.0 * (double)predelay + 1.0;
    len = want > (double)HX_AMP_MAX_IR_LEN ? HX_AMP_MAX_IR_LEN : (uint32_t)want;
  }
  if (len > cap) len = cap;

  hx_amp_ir_t *ir = (hx_amp_ir_t *)calloc(1u, sizeof(*ir) + 4u * (size_t)len * sizeof(float));
  if (!ir) return NULL;
  ir->len = len;
  ir->predelay = predelay;
  ir->stereo = s->stereo;
  ir->direct = s->direct;
  ir->taps_l = (float *)(void *)(ir + 1);
  ir->taps_r = ir->taps_l + len;
  ir->rev_l = ir->taps_r + len;
  ir->rev_r = ir->rev_l + len;

  const float norm = s->normalize ? hx_ir_norm_gain(s) : 1.0f;
  if (!resample) {
    for (uint32_t i = 0u; i < len; ++i) {
      ir->taps_l[i] = hx_sanitize(s->l[i] * norm);
      ir->taps_r[i] = hx_sanitize(s->r[i] * norm);
    }
  } else {
    /* Band-limited resampling; 1/ratio keeps the frequency response, not the sample values */
    const double fc = ratio < 1.0 ? ratio : 1.0;
    const double half = HX_IR_ZEROS / fc;
    const double inv_i0 = 1.0 / hx_bessel_i0(HX_IR_BETA);
    const double gain = (double)norm / ratio;
    for (uint32_t i = 0u; i < len; ++i) {
      const double t = ((double)i - (double)predelay) / ratio;
      long k0 = (long)ceil(t - half);
      long k1 = (long)floor(t + half);
      if (k0 < 0) k0 = 0;
      if (k1 > (long)s->len - 1) k1 = (long)s->len - 1;
      double al = 0.0, ar = 0.0;
      for (long k = k0; k <= k1; ++k) {
        const double h = hx_ksinc(t - (double)k, half, fc, HX_IR_BETA, inv_i0);
        al += h * (double)s->l[k];
        ar += h * (double)s->r[k];
      }
      ir->taps_l[i] = hx_sanitize((float)(al * gain));
      ir->taps_r[i] = hx_sanitize((float)(ar * gain));
    }
  }
  if (resample && len == cap && len > 64u) {
    for (uint32_t i = 0u; i < 32u; ++i) {
      const float w = 0.5f * (1.0f + cosf((float)HX_PI * (float)(i + 1u) / 32.0f));
      ir->taps_l[len - 32u + i] *= w;
      ir->taps_r[len - 32u + i] *= w;
    }
  }
  for (uint32_t i = 0u; i < len; ++i) {
    ir->rev_l[i] = ir->taps_l[len - 1u - i];
    ir->rev_r[i] = ir->taps_r[len - 1u - i];
  }
  return ir;
}

static int hx_ir_publish(hx_hypnoamp_t *amp, hx_amp_ir_src_t *src) {
  if (!src) return -4;
  hx_amp_ir_t *ir = hx_ir_build(src, amp->sample_rate);
  if (!ir) {
    free(src);
    return -4;
  }
  hx_amp_collect(amp);
  free(amp->ir_src);
  amp->ir_src = src;
  amp->ctl_ir = ir;
  /* An IR the audio thread never picked up is still ours to free */
  free(hx_ptr_xchg(&amp->mail_ir, ir));
  return 0;
}

int hx_amp_load_builtin_cab(hx_hypnoamp_t *amp, hx_amp_cab_id_t cab) {
  if (!amp) return -1;
  if ((int)cab < 0 || cab >= HX_AMP_CAB_COUNT) cab = HX_AMP_CAB_OFF;
  const int rc = hx_ir_publish(amp, hx_ir_src_builtin(cab));
  if (rc == 0) amp->cab_id = cab;
  return rc;
}

int hx_amp_load_ir(hx_hypnoamp_t *amp, const float *ir_l, const float *ir_r, uint32_t len,
                   float ir_sample_rate, int normalize) {
  if (!amp || !ir_l || len == 0u) return -1;
  if (!hx_rate_ok(ir_sample_rate)) return -5;
  int has_energy = 0;
  for (uint32_t i = 0u; i < len; ++i) {
    if (!isfinite(ir_l[i]) || (ir_r && !isfinite(ir_r[i]))) return -2;
    if (fabsf(ir_l[i]) > 1e-12f || (ir_r && fabsf(ir_r[i]) > 1e-12f)) has_energy = 1;
  }
  if (!has_energy) return -3;
  return hx_ir_publish(amp, hx_ir_src_new(ir_l, ir_r, len, ir_sample_rate, normalize));
}

int hx_amp_load_ir_mono(hx_hypnoamp_t *amp, const float *ir, uint32_t len, int normalize) {
  return amp ? hx_amp_load_ir(amp, ir, NULL, len, amp->sample_rate, normalize) : -1;
}

int hx_amp_load_ir_stereo(hx_hypnoamp_t *amp, const float *ir_l, const float *ir_r, uint32_t len, int normalize) {
  if (!amp || !ir_r) return -1;
  return hx_amp_load_ir(amp, ir_l, ir_r, len, amp->sample_rate, normalize);
}

uint32_t hx_amp_get_ir(const hx_hypnoamp_t *amp, float *out_l, float *out_r, uint32_t cap, int *stereo) {
  if (!amp || !amp->ctl_ir) return 0u;
  const hx_amp_ir_t *ir = amp->ctl_ir;
  const uint32_t n = ir->len < cap ? ir->len : cap;
  if (out_l) memcpy(out_l, ir->taps_l, n * sizeof(float));
  if (out_r) memcpy(out_r, ir->taps_r, n * sizeof(float));
  if (stereo) *stereo = ir->stereo;
  return ir->len;
}

/* ---- WAV byte-stream parser (16/24/32 PCM + 32 IEEE Float, mono/stereo) ---- */
static uint16_t hx_rd_u16(const uint8_t *p) {
  return (uint16_t)((uint32_t)p[0] | ((uint32_t)p[1] << 8));
}

static uint32_t hx_rd_u32(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* Two's complement of a `bits`-wide unsigned value, without implementation-defined casts. */
static double hx_signed_pcm(uint32_t u, int bits) {
  const double full = ldexp(1.0, bits - 1);
  return (double)u >= full ? (double)u / full - 2.0 : (double)u / full;
}

int hx_amp_load_ir_wav_bytes(hx_hypnoamp_t *amp, const uint8_t *wav_data, size_t wav_len,
                             int normalize, char *err_buf, size_t err_cap) {
  if (!amp || !wav_data || wav_len < 44u) {
    hx_set_err(err_buf, err_cap, "WAV buffer too small");
    return -1;
  }
  if (memcmp(wav_data, "RIFF", 4) != 0 || memcmp(wav_data + 8, "WAVE", 4) != 0) {
    hx_set_err(err_buf, err_cap, "Invalid RIFF/WAVE header");
    return -2;
  }

  uint16_t audio_fmt = 0u, channels = 0u, bits = 0u;
  uint32_t file_sr = 0u;
  const uint8_t *pcm = NULL;
  size_t data_bytes = 0u;

  size_t pos = 12u;
  while (pos < wav_len && wav_len - pos >= 8u) {
    const uint8_t *hdr = wav_data + pos;
    size_t csz = hx_rd_u32(hdr + 4);
    pos += 8u;
    if (csz > wav_len - pos) csz = wav_len - pos;
    if (memcmp(hdr, "fmt ", 4) == 0 && csz >= 16u) {
      audio_fmt = hx_rd_u16(wav_data + pos);
      channels = hx_rd_u16(wav_data + pos + 2);
      file_sr = hx_rd_u32(wav_data + pos + 4);
      bits = hx_rd_u16(wav_data + pos + 14);
      if (audio_fmt == 0xFFFEu && csz >= 26u) audio_fmt = hx_rd_u16(wav_data + pos + 24);
    } else if (memcmp(hdr, "data", 4) == 0) {
      pcm = wav_data + pos;
      data_bytes = csz;
    }
    pos += csz + (csz & 1u);
  }

  if (channels == 0u || !pcm || data_bytes == 0u) {
    hx_set_err(err_buf, err_cap, "Missing fmt or data chunk in WAV");
    return -3;
  }
  if (channels > 2u) {
    hx_set_err(err_buf, err_cap, "Only mono or stereo WAV IRs are supported");
    return -4;
  }
  if (!((audio_fmt == 1u && (bits == 16u || bits == 24u || bits == 32u)) ||
        (audio_fmt == 3u && bits == 32u))) {
    hx_set_err(err_buf, err_cap, "Unsupported WAV format (expected 16/24/32 PCM or 32-bit float)");
    return -5;
  }
  if (!hx_rate_ok((float)file_sr)) {
    hx_set_err(err_buf, err_cap, "Unsupported WAV sample rate (expected 8 kHz to 384 kHz)");
    return -8;
  }

  const size_t bps = (size_t)bits / 8u;
  const size_t frame_bytes = bps * channels;
  size_t frames = data_bytes / frame_bytes;
  if (frames == 0u) {
    hx_set_err(err_buf, err_cap, "WAV IR contains zero audio frames");
    return -6;
  }
  /* One frame past the duration limit is enough for the loader to know it was truncated */
  const size_t limit = (size_t)((double)HX_AMP_REF_IR_LEN * (double)file_sr / (double)HX_AMP_REF_SR) + 2u;
  if (frames > limit) frames = limit;

  float *ir_l = (float *)malloc(2u * frames * sizeof(float));
  if (!ir_l) {
    hx_set_err(err_buf, err_cap, "Out of memory");
    return -9;
  }
  float *ir_r = ir_l + frames;
  for (size_t f = 0u; f < frames; ++f) {
    for (size_t c = 0u; c < channels; ++c) {
      const uint8_t *p = pcm + f * frame_bytes + c * bps;
      float sample = 0.0f;
      if (audio_fmt == 3u) {
        const uint32_t u = hx_rd_u32(p);
        memcpy(&sample, &u, sizeof(float));
        if (!isfinite(sample)) {
          hx_set_err(err_buf, err_cap, "Non-finite float sample in WAV IR");
          free(ir_l);
          return -7;
        }
      } else if (bits == 16u) {
        sample = (float)hx_signed_pcm(hx_rd_u16(p), 16);
      } else if (bits == 24u) {
        sample = (float)hx_signed_pcm((uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16), 24);
      } else {
        sample = (float)hx_signed_pcm(hx_rd_u32(p), 32);
      }
      if (c == 0u) ir_l[f] = sample;
      else ir_r[f] = sample;
    }
  }

  const int rc = hx_amp_load_ir(amp, ir_l, channels == 2u ? ir_r : NULL, (uint32_t)frames,
                                (float)file_sr, normalize);
  free(ir_l);
  if (rc != 0) hx_set_err(err_buf, err_cap, "WAV IR rejected (silent or invalid samples)");
  return rc;
}

/* ---- Locale-independent decimal parser (JSON number grammar) ---- */
static int hx_is_digit(char c) {
  return c >= '0' && c <= '9';
}

int hx_parse_double_c_locale(const char *s, size_t len, double *out) {
  if (!s || !out) return -1;
  size_t i = 0u;
  int neg = 0;
  if (i < len && s[i] == '-') {
    neg = 1;
    i++;
  }
  if (i >= len || !hx_is_digit(s[i])) return -1;
  if (s[i] == '0' && i + 1u < len && hx_is_digit(s[i + 1u])) return -1;

  uint64_t mant = 0u;
  int digits = 0;      /* significant digits kept in mant (at most 19) */
  long exp10 = 0;
  for (; i < len && hx_is_digit(s[i]); ++i) {
    if (digits < 19) {
      mant = mant * 10u + (uint64_t)(s[i] - '0');
      if (mant != 0u) digits++;
    } else if (exp10 < 100000000L) {
      exp10++;
    }
  }
  if (i < len && s[i] == '.') {
    i++;
    if (i >= len || !hx_is_digit(s[i])) return -1;
    for (; i < len && hx_is_digit(s[i]); ++i) {
      if (digits < 19) {
        mant = mant * 10u + (uint64_t)(s[i] - '0');
        if (mant != 0u) digits++;
        if (exp10 > -100000000L) exp10--;
      }
    }
  }
  if (i < len && (s[i] == 'e' || s[i] == 'E')) {
    i++;
    int eneg = 0;
    if (i < len && (s[i] == '+' || s[i] == '-')) {
      eneg = s[i] == '-';
      i++;
    }
    if (i >= len || !hx_is_digit(s[i])) return -1;
    long e = 0;
    for (; i < len && hx_is_digit(s[i]); ++i) {
      if (e < 100000000L) e = e * 10 + (long)(s[i] - '0');
    }
    exp10 += eneg ? -e : e;
  }
  if (i != len) return -1;

  double v = (double)mant;
  if (mant != 0u) {
    static const double p10[23] = {1e0,  1e1,  1e2,  1e3,  1e4,  1e5,  1e6,  1e7,  1e8,  1e9,  1e10, 1e11,
                                   1e12, 1e13, 1e14, 1e15, 1e16, 1e17, 1e18, 1e19, 1e20, 1e21, 1e22};
    if (exp10 > 400) return -2;
    if (exp10 < -400) exp10 = -400;
    while (exp10 > 0) {
      const long step = exp10 > 22 ? 22 : exp10;
      v *= p10[step];
      exp10 -= step;
    }
    while (exp10 < 0) {
      const long step = exp10 < -22 ? 22 : -exp10;
      v /= p10[step];
      exp10 += step;
    }
  }
  if (!isfinite(v)) return -2;
  *out = neg ? -v : v;
  return 0;
}

/* ---- Standard .nam JSON parser (zero-dependency recursive descent, bounded depth) ---- */
typedef struct {
  const char *s;
  size_t len;
  size_t pos;
  int depth;
  const char *err;
} hx_json_t;

#define HX_MAX_ABS_WEIGHT 1.0e6
#define HX_MAX_COUNT 65536.0

static int j_fail(hx_json_t *j, const char *msg) {
  if (!j->err) j->err = msg;
  return -1;
}

static void j_skip_ws(hx_json_t *j) {
  while (j->pos < j->len) {
    const char c = j->s[j->pos];
    if (c != ' ' && c != '\t' && c != '\n' && c != '\r') break;
    j->pos++;
  }
}

/* Next significant character, or 0 at the end of input. */
static char j_peek(hx_json_t *j) {
  j_skip_ws(j);
  return j->pos < j->len ? j->s[j->pos] : '\0';
}

static int j_at_number(hx_json_t *j) {
  const char c = j_peek(j);
  return c == '-' || hx_is_digit(c);
}

static int j_open(hx_json_t *j, char c) {
  if (j_peek(j) != c) return j_fail(j, c == '{' ? "Expected a JSON object" : "Expected a JSON array");
  if (j->depth >= HX_AMP_MAX_JSON_DEPTH) return j_fail(j, "JSON is nested too deeply (limit is 32 levels)");
  j->depth++;
  j->pos++;
  return 0;
}

/* After an element: 1 = another one follows, 0 = container closed, -1 = error. */
static int j_next(hx_json_t *j, char close) {
  const char c = j_peek(j);
  if (c == ',') {
    j->pos++;
    return 1;
  }
  if (c == close) {
    j->pos++;
    j->depth--;
    return 0;
  }
  return j_fail(j, c == '\0' ? "Unexpected end of file" : "Expected ',' or a closing bracket");
}

/* Right after j_open: 1 = the container is empty (and now closed). */
static int j_empty(hx_json_t *j, char close) {
  if (j_peek(j) != close) return 0;
  j->pos++;
  j->depth--;
  return 1;
}

static int j_hex4(hx_json_t *j, uint32_t *out) {
  if (j->len - j->pos < 4u) return j_fail(j, "Bad \\u escape in string");
  uint32_t v = 0u;
  for (int i = 0; i < 4; ++i) {
    const char c = j->s[j->pos++];
    uint32_t d;
    if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
    else if (c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a') + 10u;
    else if (c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A') + 10u;
    else return j_fail(j, "Bad \\u escape in string");
    v = (v << 4) | d;
  }
  *out = v;
  return 0;
}

/* Append one whole UTF-8 sequence, or stop the output for good when it no longer fits.
 * The output is a terminated string after every call. */
static void j_put(char *out, size_t cap, size_t *n, int *full, const char *seq, size_t seq_len) {
  if (!out || cap == 0u || *full) return;
  if (*n + seq_len + 1u > cap) {
    *full = 1;
    return;
  }
  memcpy(out + *n, seq, seq_len);
  *n += seq_len;
  out[*n] = '\0';
}

static size_t hx_utf8_encode(uint32_t cp, char *o) {
  if (cp < 0x80u) {
    o[0] = (char)cp;
    return 1u;
  }
  if (cp < 0x800u) {
    o[0] = (char)(0xC0u | (cp >> 6));
    o[1] = (char)(0x80u | (cp & 0x3Fu));
    return 2u;
  }
  if (cp < 0x10000u) {
    o[0] = (char)(0xE0u | (cp >> 12));
    o[1] = (char)(0x80u | ((cp >> 6) & 0x3Fu));
    o[2] = (char)(0x80u | (cp & 0x3Fu));
    return 3u;
  }
  o[0] = (char)(0xF0u | (cp >> 18));
  o[1] = (char)(0x80u | ((cp >> 12) & 0x3Fu));
  o[2] = (char)(0x80u | ((cp >> 6) & 0x3Fu));
  o[3] = (char)(0x80u | (cp & 0x3Fu));
  return 4u;
}

/* Length of the valid UTF-8 sequence at p, or 0 (overlong forms and surrogates are invalid). */
static size_t hx_utf8_len(const unsigned char *p, size_t left) {
  if (p[0] < 0x80u) return 1u;
  size_t n;
  unsigned lo = 0x80u, hi = 0xBFu;
  if (p[0] >= 0xC2u && p[0] <= 0xDFu) {
    n = 2u;
  } else if (p[0] >= 0xE0u && p[0] <= 0xEFu) {
    n = 3u;
    if (p[0] == 0xE0u) lo = 0xA0u;
    if (p[0] == 0xEDu) hi = 0x9Fu;
  } else if (p[0] >= 0xF0u && p[0] <= 0xF4u) {
    n = 4u;
    if (p[0] == 0xF0u) lo = 0x90u;
    if (p[0] == 0xF4u) hi = 0x8Fu;
  } else {
    return 0u;
  }
  if (left < n || p[1] < lo || p[1] > hi) return 0u;
  for (size_t i = 2u; i < n; ++i) {
    if (p[i] < 0x80u || p[i] > 0xBFu) return 0u;
  }
  return n;
}

/* The whole input was checked to be valid UTF-8 before parsing started.
 * out holds a terminated string even when parsing fails part-way. */
static int j_parse_string(hx_json_t *j, char *out, size_t cap) {
  size_t n = 0u;
  int full = 0;
  if (out && cap > 0u) out[0] = '\0';
  if (j_peek(j) != '"') return j_fail(j, "Expected a string");
  j->pos++;
  for (;;) {
    if (j->pos >= j->len) return j_fail(j, "Unterminated string");
    const unsigned char c = (unsigned char)j->s[j->pos];
    if (c == '"') {
      j->pos++;
      break;
    }
    if (c < 0x20u) return j_fail(j, "Control character inside string");
    if (c != '\\') {
      const size_t k = hx_utf8_len((const unsigned char *)j->s + j->pos, j->len - j->pos);
      if (k == 0u) return j_fail(j, "File is not valid UTF-8 text");
      j_put(out, cap, &n, &full, j->s + j->pos, k);
      j->pos += k;
      continue;
    }
    j->pos++;
    if (j->pos >= j->len) return j_fail(j, "Unterminated string");
    const char e = j->s[j->pos++];
    uint32_t cp;
    switch (e) {
      case '"': cp = '"'; break;
      case '\\': cp = '\\'; break;
      case '/': cp = '/'; break;
      case 'b': cp = 8u; break;
      case 'f': cp = 12u; break;
      case 'n': cp = 10u; break;
      case 'r': cp = 13u; break;
      case 't': cp = 9u; break;
      case 'u': {
        if (j_hex4(j, &cp) != 0) return -1;
        if (cp >= 0xD800u && cp <= 0xDBFFu) {
          uint32_t lo = 0u;
          const size_t save = j->pos;
          if (j->len - j->pos >= 6u && j->s[j->pos] == '\\' && j->s[j->pos + 1u] == 'u') {
            j->pos += 2u;
            if (j_hex4(j, &lo) != 0) return -1;
          }
          if (lo >= 0xDC00u && lo <= 0xDFFFu) {
            cp = 0x10000u + ((cp - 0xD800u) << 10) + (lo - 0xDC00u);
          } else {
            j->pos = save;
            cp = 0xFFFDu;
          }
        } else if (cp >= 0xDC00u && cp <= 0xDFFFu) {
          cp = 0xFFFDu;
        }
        break;
      }
      default: return j_fail(j, "Bad escape in string");
    }
    if (cp == 0u) cp = 0xFFFDu; /* an embedded NUL would cut the C string short */
    char seq[4];
    const size_t k = hx_utf8_encode(cp, seq);
    j_put(out, cap, &n, &full, seq, k);
  }
  return 0;
}

static int j_parse_number(hx_json_t *j, double *out) {
  if (!j_at_number(j)) return j_fail(j, "Expected a number");
  const size_t start = j->pos;
  while (j->pos < j->len) {
    const char c = j->s[j->pos];
    if (!hx_is_digit(c) && c != '-' && c != '+' && c != '.' && c != 'e' && c != 'E') break;
    j->pos++;
  }
  const int rc = hx_parse_double_c_locale(j->s + start, j->pos - start, out);
  if (rc == -2) return j_fail(j, "Number is out of range");
  return rc != 0 ? j_fail(j, "Malformed number") : 0;
}

static int j_literal(hx_json_t *j, const char *word) {
  const size_t n = strlen(word);
  if (j->len - j->pos < n || memcmp(j->s + j->pos, word, n) != 0) return j_fail(j, "Unexpected value");
  j->pos += n;
  return 0;
}

static int j_skip_value(hx_json_t *j) {
  const char c = j_peek(j);
  if (c == '"') return j_parse_string(j, NULL, 0u);
  if (c == 't') return j_literal(j, "true");
  if (c == 'f') return j_literal(j, "false");
  if (c == 'n') return j_literal(j, "null");
  if (c == '{' || c == '[') {
    const char close = c == '{' ? '}' : ']';
    if (j_open(j, c) != 0) return -1;
    if (j_empty(j, close)) return 0;
    for (;;) {
      if (c == '{') {
        if (j_parse_string(j, NULL, 0u) != 0) return -1;
        if (j_peek(j) != ':') return j_fail(j, "Expected ':' after a name");
        j->pos++;
      }
      if (j_skip_value(j) != 0) return -1;
      const int more = j_next(j, close);
      if (more <= 0) return more;
    }
  }
  double ignored = 0.0;
  return j_parse_number(j, &ignored);
}

typedef int (*hx_field_fn)(hx_json_t *j, const char *key, hx_nam_model_t *m, void *ctx);

/* Walk an object and hand each field to `fn`, which must consume the value. */
static int j_each_field(hx_json_t *j, hx_nam_model_t *m, hx_field_fn fn, void *ctx) {
  if (j_open(j, '{') != 0) return -1;
  if (j_empty(j, '}')) return 0;
  for (;;) {
    char key[64];
    if (j_parse_string(j, key, sizeof(key)) != 0) return -1;
    if (j_peek(j) != ':') return j_fail(j, "Expected ':' after a name");
    j->pos++;
    if (fn(j, key, m, ctx) != 0) return -1;
    const int more = j_next(j, '}');
    if (more <= 0) return more;
  }
}

/* A text field: anything that is not a string counts as absent. */
static int j_text(hx_json_t *j, char *out, size_t cap) {
  out[0] = '\0';
  return j_peek(j) == '"' ? j_parse_string(j, out, cap) : j_skip_value(j);
}

static int j_level(hx_json_t *j, float *out, float fallback, float lo, float hi, int *present) {
  *out = fallback;
  if (present) *present = 0;
  if (!j_at_number(j)) return j_skip_value(j);
  double v = 0.0;
  if (j_parse_number(j, &v) != 0) return -1;
  *out = (float)(v < (double)lo ? (double)lo : (v > (double)hi ? (double)hi : v));
  if (present) *present = 1;
  return 0;
}

/* A whole number 0..65536. Another JSON type leaves the field missing (*ok = 0). */
static int j_count(hx_json_t *j, uint32_t *out, int *ok) {
  *out = 0u;
  if (!j_at_number(j)) {
    *ok = 0;
    return j_skip_value(j);
  }
  double v = 0.0;
  if (j_parse_number(j, &v) != 0) return -1;
  if (!(v >= 0.0 && v <= HX_MAX_COUNT) || floor(v) != v) {
    return j_fail(j, "Model size in config must be a whole number from 0 to 65536");
  }
  *out = (uint32_t)v;
  return 0;
}

static int j_flag(hx_json_t *j, int *out, int *ok) {
  const char c = j_peek(j);
  *out = c == 't';
  if (c != 't' && c != 'f') *ok = 0;
  return j_skip_value(j);
}

static int j_metadata_field(hx_json_t *j, const char *key, hx_nam_model_t *m, void *ctx) {
  hx_nam_info_t *in = &m->info;
  (void)ctx;
  if (strcmp(key, "name") == 0) return j_text(j, in->name, sizeof(in->name));
  if (strcmp(key, "modeled_by") == 0) return j_text(j, in->modeled_by, sizeof(in->modeled_by));
  if (strcmp(key, "gear_make") == 0) return j_text(j, in->gear_make, sizeof(in->gear_make));
  if (strcmp(key, "gear_model") == 0) return j_text(j, in->gear_model, sizeof(in->gear_model));
  if (strcmp(key, "gear_type") == 0) return j_text(j, in->gear_type, sizeof(in->gear_type));
  if (strcmp(key, "tone_type") == 0) return j_text(j, in->tone_type, sizeof(in->tone_type));
  if (strcmp(key, "input_level_dbu") == 0) return j_level(j, &in->input_level_dbu, 12.0f, -60.0f, 60.0f, NULL);
  if (strcmp(key, "output_level_dbu") == 0) return j_level(j, &in->output_level_dbu, 12.0f, -60.0f, 60.0f, NULL);
  if (strcmp(key, "loudness") == 0) return j_level(j, &in->loudness_db, -18.0f, -60.0f, 60.0f, &in->has_loudness);
  if (strcmp(key, "gain") == 0) return j_level(j, &in->meta_gain, 0.5f, 0.0f, 1.0f, NULL);
  return j_skip_value(j);
}

enum {
  HX_ACT_NONE = 0,
  HX_ACT_TANH,
  HX_ACT_HARDTANH,
  HX_ACT_FASTTANH,
  HX_ACT_RELU,
  HX_ACT_LEAKYRELU,
  HX_ACT_SIGMOID
};

static int hx_parse_activation(const char *s) {
  static const char *const names[] = {"", "Tanh", "Hardtanh", "Fasttanh", "ReLU", "LeakyReLU", "Sigmoid"};
  for (int i = 1; i <= HX_ACT_SIGMOID; ++i) {
    if (strcmp(s, names[i]) == 0) return i;
  }
  return HX_ACT_NONE;
}

static int j_layer_array_field(hx_json_t *j, const char *key, hx_nam_model_t *m, void *ctx) {
  hx_nam_array_cfg_t *a = (hx_nam_array_cfg_t *)ctx;
  int ok = 1, rc;
  if (strcmp(key, "input_size") == 0) rc = j_count(j, &a->input_size, &ok);
  else if (strcmp(key, "condition_size") == 0) rc = j_count(j, &a->condition_size, &ok);
  else if (strcmp(key, "head_size") == 0) rc = j_count(j, &a->head_size, &ok);
  else if (strcmp(key, "channels") == 0) rc = j_count(j, &a->channels, &ok);
  else if (strcmp(key, "kernel_size") == 0) rc = j_count(j, &a->kernel_size, &ok);
  else if (strcmp(key, "gated") == 0) rc = j_flag(j, &a->gated, &ok);
  else if (strcmp(key, "head_bias") == 0) rc = j_flag(j, &a->head_bias, &ok);
  else if (strcmp(key, "activation") == 0) {
    char act[24];
    if (j_text(j, act, sizeof(act)) != 0) return -1;
    rc = 0;
    a->activation = hx_parse_activation(act);
  } else if (strcmp(key, "dilations") == 0) {
    a->num_dilations = 0u;
    if (j_peek(j) != '[') {
      ok = 0;
      rc = j_skip_value(j);
    } else {
      if (j_open(j, '[') != 0) return -1;
      int more = j_empty(j, ']') ? 0 : 1;
      while (more > 0) {
        uint32_t d = 0u;
        if (j_count(j, &d, &ok) != 0) return -1;
        if (a->num_dilations < HX_AMP_MAX_NAM_DILATIONS) a->dilations[a->num_dilations++] = d;
        else ok = 0;
        more = j_next(j, ']');
      }
      rc = more;
    }
  } else {
    /* Newer files may add options; anything other than null could change the sound */
    if (j_peek(j) != 'n') ok = 0;
    rc = j_skip_value(j);
  }
  if (!ok) m->config_unsupported = 1;
  return rc;
}

static int j_layers(hx_json_t *j, hx_nam_model_t *m) {
  memset(m->arrays, 0, sizeof(m->arrays));
  m->info.num_layers = 0u;
  if (j_peek(j) != '[') {
    m->config_unsupported = 1;
    return j_skip_value(j);
  }
  if (j_open(j, '[') != 0) return -1;
  int more = j_empty(j, ']') ? 0 : 1;
  while (more > 0) {
    hx_nam_array_cfg_t extra;
    memset(&extra, 0, sizeof(extra));
    hx_nam_array_cfg_t *a = m->info.num_layers < HX_AMP_MAX_NAM_ARRAYS ? &m->arrays[m->info.num_layers] : &extra;
    m->info.num_layers++;
    if (j_peek(j) == '{') {
      if (j_each_field(j, m, j_layer_array_field, a) != 0) return -1;
    } else {
      m->config_unsupported = 1;
      if (j_skip_value(j) != 0) return -1;
    }
    more = j_next(j, ']');
  }
  if (more == 0 && m->info.num_layers > 0u) {
    m->info.channels = m->arrays[0].channels;
    m->info.kernel_size = m->arrays[0].kernel_size;
  }
  return more;
}

static int j_config_field(hx_json_t *j, const char *key, hx_nam_model_t *m, void *ctx) {
  int ok = 1, rc;
  (void)ctx;
  if (strcmp(key, "layers") == 0) return j_layers(j, m);
  if (strcmp(key, "hidden_size") == 0) rc = j_count(j, &m->info.hidden_size, &ok);
  else if (strcmp(key, "num_layers") == 0) rc = j_count(j, &m->info.num_layers, &ok);
  else if (strcmp(key, "channels") == 0) rc = j_count(j, &m->info.channels, &ok);
  else if (strcmp(key, "kernel_size") == 0) rc = j_count(j, &m->info.kernel_size, &ok);
  else if (strcmp(key, "input_size") == 0) rc = j_count(j, &m->input_size, &ok);
  else if (strcmp(key, "receptive_field") == 0) rc = j_count(j, &m->receptive_field, &ok);
  else if (strcmp(key, "bias") == 0) rc = j_flag(j, &m->has_bias, &ok);
  else if (strcmp(key, "head_scale") == 0) {
    /* The network's own last weight holds this value */
    if (!j_at_number(j)) ok = 0;
    rc = j_skip_value(j);
  } else {
    if (j_peek(j) != 'n') ok = 0;
    rc = j_skip_value(j);
  }
  if (!ok) m->config_unsupported = 1;
  return rc;
}

static void hx_nam_clear_config(hx_nam_model_t *m) {
  memset(m->arrays, 0, sizeof(m->arrays));
  m->info.num_layers = m->info.hidden_size = m->info.channels = m->info.kernel_size = 0u;
  m->input_size = 1u;
  m->receptive_field = 0u;
  m->has_bias = 0;
  m->config_unsupported = 0;
}

static void hx_nam_clear_metadata(hx_nam_model_t *m) {
  hx_nam_info_t *in = &m->info;
  in->name[0] = in->modeled_by[0] = in->gear_make[0] = in->gear_model[0] = '\0';
  in->gear_type[0] = in->tone_type[0] = '\0';
  in->input_level_dbu = 12.0f;
  in->output_level_dbu = 12.0f;
  in->loudness_db = -18.0f;
  in->has_loudness = 0;
  in->meta_gain = 0.5f;
}

static int j_weights(hx_json_t *j, hx_nam_model_t *m) {
  hx_nam_info_t *in = &m->info;
  in->total_weights = in->stored_weights = 0u;
  if (j_peek(j) != '[') return j_fail(j, "weights must be a flat list of numbers");
  if (j_open(j, '[') != 0) return -1;
  double sum_sq = 0.0, sum = 0.0;
  int more = j_empty(j, ']') ? 0 : 1;
  while (more > 0) {
    double v = 0.0;
    if (!j_at_number(j)) return j_fail(j, "weights must be a flat list of numbers");
    if (j_parse_number(j, &v) != 0) return -1;
    if (fabs(v) > HX_MAX_ABS_WEIGHT) return j_fail(j, "A weight is far outside the normal range");
    if (in->total_weights == UINT32_MAX) return j_fail(j, "Too many weights");
    if (in->stored_weights < HX_AMP_MAX_NAM_WEIGHTS) m->weights[in->stored_weights++] = (float)v;
    in->total_weights++;
    sum_sq += v * v;
    sum += v;
    more = j_next(j, ']');
  }
  if (more < 0) return -1;
  if (in->total_weights == 0u) return j_fail(j, "The weights list is empty");
  in->weight_rms = (float)sqrt(sum_sq / (double)in->total_weights);
  in->weight_bias = (float)(sum / (double)in->total_weights);
  in->drive_scale = hx_clampf(0.8f + in->weight_rms * 2.2f, 0.5f, 4.5f);
  return 0;
}

static hx_nam_arch_t hx_parse_arch_str(const char *s) {
  if (strcmp(s, "WaveNet") == 0) return HX_NAM_ARCH_WAVENET;
  if (strcmp(s, "LSTM") == 0) return HX_NAM_ARCH_LSTM;
  if (strcmp(s, "ConvNet") == 0) return HX_NAM_ARCH_CONVNET;
  if (strcmp(s, "Linear") == 0) return HX_NAM_ARCH_LINEAR;
  return HX_NAM_ARCH_UNKNOWN;
}

typedef struct {
  int version, arch, weights;
} hx_nam_seen_t;

static int j_root_field(hx_json_t *j, const char *key, hx_nam_model_t *m, void *ctx) {
  hx_nam_seen_t *seen = (hx_nam_seen_t *)ctx;
  hx_nam_info_t *in = &m->info;
  if (strcmp(key, "version") == 0) {
    if (j_peek(j) != '"') return j_fail(j, "version must be text");
    if (j_parse_string(j, in->version, sizeof(in->version)) != 0) return -1;
    seen->version = 0;
    for (const char *p = in->version; *p; ++p) {
      if ((unsigned char)*p > 0x20u) seen->version = 1;
    }
    return seen->version ? 0 : j_fail(j, "version is empty");
  }
  if (strcmp(key, "architecture") == 0) {
    char arch[32];
    if (j_peek(j) != '"') return j_fail(j, "architecture must be text");
    if (j_parse_string(j, arch, sizeof(arch)) != 0) return -1;
    in->architecture = hx_parse_arch_str(arch);
    seen->arch = 1;
    return 0;
  }
  if (strcmp(key, "sample_rate") == 0) {
    double sr = 0.0;
    in->sample_rate = HX_AMP_REF_SR;
    if (j_peek(j) == 'n') return j_skip_value(j);
    if (!j_at_number(j)) return j_fail(j, "sample_rate must be a number");
    if (j_parse_number(j, &sr) != 0) return -1;
    if (!(sr >= (double)HX_AMP_MIN_SR && sr <= (double)HX_AMP_MAX_SR)) {
      return j_fail(j, "sample_rate must be between 8000 and 384000");
    }
    in->sample_rate = (float)sr;
    return 0;
  }
  if (strcmp(key, "metadata") == 0) {
    hx_nam_clear_metadata(m);
    return j_peek(j) == '{' ? j_each_field(j, m, j_metadata_field, NULL) : j_skip_value(j);
  }
  if (strcmp(key, "config") == 0) {
    hx_nam_clear_config(m);
    if (j_peek(j) == '{') return j_each_field(j, m, j_config_field, NULL);
    if (j_peek(j) != 'n') m->config_unsupported = 1;
    return j_skip_value(j);
  }
  if (strcmp(key, "weights") == 0) {
    seen->weights = 1;
    return j_weights(j, m);
  }
  return j_skip_value(j);
}

/* ---- Can this file run through the real network? ---- */
#define HX_NAM_MAX_CHANNELS 32u
#define HX_NAM_MAX_KERNEL 16u
#define HX_NAM_MAX_DILATION 4096u
#define HX_NAM_MAX_HIDDEN 64u
#define HX_NAM_MAX_LSTM_LAYERS 8u
#define HX_NAM_MAX_STATE (1024u * 1024u)
#define HX_WN_MAX_LAYERS (HX_AMP_MAX_NAM_ARRAYS * HX_AMP_MAX_NAM_DILATIONS)

static const char k_msg_layout[] = "This capture uses a network layout HypnoAmp cannot play yet";
static const char k_msg_count[] = "The number of weights does not match the described network";

static const char *hx_nam_check_wavenet(const hx_nam_model_t *m) {
  const uint32_t na = m->info.num_layers;
  if (na == 0u || na > HX_AMP_MAX_NAM_ARRAYS) return k_msg_layout;
  uint64_t weights = 1u, state = 0u;
  for (uint32_t i = 0u; i < na; ++i) {
    const hx_nam_array_cfg_t *a = &m->arrays[i];
    const uint32_t want_in = i == 0u ? 1u : m->arrays[i - 1u].channels;
    const uint32_t want_head = i + 1u < na ? m->arrays[i + 1u].channels : 1u;
    if (a->input_size != want_in || a->condition_size != 1u || a->head_size != want_head) return k_msg_layout;
    if (a->channels == 0u || a->channels > HX_NAM_MAX_CHANNELS || a->head_size > HX_NAM_MAX_CHANNELS) return k_msg_layout;
    if (a->kernel_size == 0u || a->kernel_size > HX_NAM_MAX_KERNEL) return k_msg_layout;
    if (a->activation == HX_ACT_NONE || a->num_dilations == 0u) return k_msg_layout;
    const uint64_t c = a->channels, k = a->kernel_size, z = a->gated ? 2u * c : c;
    for (uint32_t d = 0u; d < a->num_dilations; ++d) {
      if (a->dilations[d] == 0u || a->dilations[d] > HX_NAM_MAX_DILATION) return k_msg_layout;
      state += ((k - 1u) * a->dilations[d] + 1u) * c;
    }
    weights += (uint64_t)a->input_size * c;
    weights += (uint64_t)a->num_dilations * (c * z * k + z + z + c * c + c);
    weights += c * a->head_size + (a->head_bias ? a->head_size : 0u);
  }
  if (state > HX_NAM_MAX_STATE) return "This capture is too large to play in real time";
  return weights == m->info.total_weights ? NULL : k_msg_count;
}

static const char *hx_nam_check_lstm(const hx_nam_model_t *m) {
  const uint64_t h = m->info.hidden_size, n = m->info.num_layers;
  if (m->input_size != 1u || h == 0u || h > HX_NAM_MAX_HIDDEN || n == 0u || n > HX_NAM_MAX_LSTM_LAYERS) {
    return k_msg_layout;
  }
  uint64_t weights = h + 1u;
  for (uint64_t i = 0u; i < n; ++i) weights += 4u * h * ((i == 0u ? 1u : h) + h) + 4u * h + 2u * h;
  return weights == m->info.total_weights ? NULL : k_msg_count;
}

static uint32_t hx_nam_linear_taps(const hx_nam_model_t *m) {
  return m->receptive_field != 0u ? m->receptive_field : m->info.total_weights - (m->has_bias ? 1u : 0u);
}

static void hx_nam_classify(hx_nam_model_t *m) {
  const char *why = NULL;
  if (m->info.architecture == HX_NAM_ARCH_CONVNET) {
    why = "ConvNet captures cannot be played exactly yet";
  } else if (m->info.total_weights > m->info.stored_weights) {
    why = "This capture is too large to play in real time";
  } else if (m->config_unsupported) {
    why = k_msg_layout;
  } else if (m->info.architecture == HX_NAM_ARCH_WAVENET) {
    why = hx_nam_check_wavenet(m);
  } else if (m->info.architecture == HX_NAM_ARCH_LSTM) {
    why = hx_nam_check_lstm(m);
  } else {
    const uint32_t taps = hx_nam_linear_taps(m);
    if (taps == 0u || taps + (m->has_bias ? 1u : 0u) != m->info.total_weights) why = k_msg_count;
  }
  m->info.mode = why ? HX_NAM_MODE_TONE_PROFILE : HX_NAM_MODE_NEURAL;
  m->info.mode_reason[0] = '\0';
  if (why) hx_set_err(m->info.mode_reason, sizeof(m->info.mode_reason), why);
}

int hx_nam_parse_json(const char *json_str, size_t json_len, hx_nam_model_t *out,
                      char *err_buf, size_t err_cap) {
  if (!json_str || json_len == 0u || !out) {
    hx_set_err(err_buf, err_cap, "The .nam file is empty");
    return -1;
  }
  memset(out, 0, sizeof(*out));
  out->info.sample_rate = HX_AMP_REF_SR;
  out->info.drive_scale = 1.0f;
  hx_nam_clear_metadata(out);
  hx_nam_clear_config(out);

  hx_json_t j;
  memset(&j, 0, sizeof(j));
  j.s = json_str;
  j.len = json_len;
  if (json_len >= 3u && memcmp(json_str, "\xEF\xBB\xBF", 3u) == 0) j.pos = 3u; /* UTF-8 BOM */

  hx_nam_seen_t seen = {0, 0, 0};
  int rc = 0;
  if (j_peek(&j) != '{') {
    rc = -2;
    (void)j_fail(&j, "A .nam file must be a JSON object");
  } else if (j_each_field(&j, out, j_root_field, &seen) != 0) {
    rc = -4;
  } else if (j_peek(&j) != '\0' || j.pos != j.len) {
    rc = -7;
    (void)j_fail(&j, "Unexpected text after the end of the JSON");
  } else if (!seen.version || !seen.arch || !seen.weights) {
    rc = -8;
    (void)j_fail(&j, "Missing required .nam fields (version, architecture, weights)");
  } else if (out->info.architecture == HX_NAM_ARCH_UNKNOWN) {
    rc = -9;
    (void)j_fail(&j, "Unsupported .nam architecture");
  }
  if (rc != 0) {
    hx_set_err(err_buf, err_cap, j.err ? j.err : "Invalid .nam JSON");
    return rc;
  }
  hx_nam_classify(out);
  out->info.valid = 1;
  return 0;
}

int hx_nam_describe(const char *json_str, size_t json_len, char *err_buf, size_t err_cap) {
  hx_nam_model_t *m = (hx_nam_model_t *)malloc(sizeof(*m));
  if (!m) {
    hx_set_err(err_buf, err_cap, "Out of memory");
    return -10;
  }
  int rc = hx_nam_parse_json(json_str, json_len, m, err_buf, err_cap);
  if (rc == 0) {
    rc = (int)m->info.mode;
    hx_set_err(err_buf, err_cap, m->info.mode_reason);
  }
  free(m);
  return rc;
}

/* ---- Runtime model: genuine Linear / LSTM / WaveNet inference ---- */
typedef struct {
  uint32_t c, z, kernel, dilation, ring; /* channels, conv outputs (2c when gated) */
  int act, gated;
  const float *conv; /* kernel x [c][z], input-major so each input is one axpy */
  const float *bias, *mix;
  const float *one;  /* 1x1: [c][c], input-major */
  const float *one_bias;
  uint32_t hist_off;
} hx_wn_layer_t;

typedef struct {
  uint32_t in, c, head, first, count;
  const float *rechannel; /* [in][c] */
  const float *head_w;    /* [c][head] */
  const float *head_b;    /* NULL when the head has no bias */
} hx_wn_array_t;

typedef struct {
  uint32_t in, h;
  const float *w; /* [in + h][4h], input-major */
  const float *b, *h0, *c0;
  uint32_t off;   /* h then c in the channel state */
} hx_lstm_layer_t;

typedef struct {
  float *state;                     /* rings (WaveNet), h/c (LSTM) or duplicated FIR ring (Linear) */
  uint32_t pos[HX_WN_MAX_LAYERS];
  uint32_t fir_pos;
  int dead;                         /* the network blew up: silent until the next reset */
  /* Rate converter around the network */
  float *in_hist, *out_hist;
  uint32_t in_pos, out_pos, phase;
  float dc_x1, dc_y1;
} hx_net_ch_t;

/* Captures that state their loudness are levelled to sit next to the built-in rigs. */
#define HX_NEURAL_LOUDNESS_DB -12.0f
#define HX_RS_PHASES 256u
#define HX_RS_ZEROS 24.0

struct hx_amp_model {
  hx_node_t node; /* must stay first */
  int neural;
  float level;                           /* loudness trim (neural) */
  float prof_drive, prof_asym, prof_out; /* analog steering (tone profile) */

  hx_nam_arch_t arch;
  float *w; /* rearranged weights */
  uint32_t num_layers;
  float head_scale;
  uint32_t fir_len;
  float fir_bias;
  hx_wn_array_t arrays[HX_AMP_MAX_NAM_ARRAYS];
  uint32_t num_arrays;
  hx_wn_layer_t wn[HX_WN_MAX_LAYERS];
  hx_lstm_layer_t lstm[HX_NAM_MAX_LSTM_LAYERS];
  uint32_t lstm_h;
  const float *lstm_head, *lstm_head_b;
  uint32_t state_len;
  float *settled; /* LSTM state after half a second of silence */

  uint32_t fe, fm; /* engine and model rates; equal = no conversion */
  uint32_t in_n, out_n;
  float *in_tab, *out_tab;
  float *mem; /* channel buffers */
  hx_net_ch_t ch[2];
};

/* y += W x with W stored input-major; four inputs per pass keeps y in registers. */
static inline void hx_axpy_mat(float *HX_RESTRICT y, const float *HX_RESTRICT w, const float *HX_RESTRICT x,
                               uint32_t ny, uint32_t nx) {
  uint32_t i = 0u;
  for (; i + 4u <= nx; i += 4u) {
    const float *a = w + (size_t)i * ny, *b = a + ny, *c = b + ny, *d = c + ny;
    const float xa = x[i], xb = x[i + 1u], xc = x[i + 2u], xd = x[i + 3u];
    for (uint32_t o = 0u; o < ny; ++o) y[o] += a[o] * xa + b[o] * xb + c[o] * xc + d[o] * xd;
  }
  for (; i < nx; ++i) {
    const float *a = w + (size_t)i * ny;
    const float xa = x[i];
    for (uint32_t o = 0u; o < ny; ++o) y[o] += a[o] * xa;
  }
}

/* The common capture sizes get constant loop counts. */
static void hx_mat(float *HX_RESTRICT y, const float *HX_RESTRICT w, const float *HX_RESTRICT x,
                   uint32_t ny, uint32_t nx) {
  if (ny == 16u && nx == 16u) hx_axpy_mat(y, w, x, 16u, 16u);
  else if (ny == 8u && nx == 8u) hx_axpy_mat(y, w, x, 8u, 8u);
  else if (ny == 4u && nx == 4u) hx_axpy_mat(y, w, x, 4u, 4u);
  else hx_axpy_mat(y, w, x, ny, nx);
}

static void hx_activate(float *z, uint32_t n, int act) {
  switch (act) {
    case HX_ACT_TANH:
      for (uint32_t i = 0u; i < n; ++i) z[i] = hx_tanh(z[i]);
      break;
    case HX_ACT_HARDTANH:
      for (uint32_t i = 0u; i < n; ++i) z[i] = z[i] < -1.0f ? -1.0f : (z[i] > 1.0f ? 1.0f : z[i]);
      break;
    case HX_ACT_FASTTANH:
      for (uint32_t i = 0u; i < n; ++i) {
        const float x = z[i], ax = fabsf(x), x2 = x * x;
        z[i] = (x * (2.45550750702956f + 2.45550750702956f * ax + (0.893229853513558f + 0.821226666969744f * ax) * x2)) /
               (2.44506634652299f + (2.44506634652299f + x2) * fabsf(x + 0.814642734961073f * x * ax));
      }
      break;
    case HX_ACT_RELU:
      for (uint32_t i = 0u; i < n; ++i) z[i] = z[i] > 0.0f ? z[i] : 0.0f;
      break;
    case HX_ACT_LEAKYRELU:
      for (uint32_t i = 0u; i < n; ++i) z[i] = z[i] > 0.0f ? z[i] : 0.01f * z[i];
      break;
    default:
      for (uint32_t i = 0u; i < n; ++i) z[i] = hx_sigmoid(z[i]);
      break;
  }
}

/* One sample. With `settle`, every delay line is filled with its own steady-state input. */
static float hx_wavenet_tick(const hx_amp_model_t *m, hx_net_ch_t *s, float x, int settle) {
  float cur[HX_NAM_MAX_CHANNELS], acc[HX_NAM_MAX_CHANNELS], head[HX_NAM_MAX_CHANNELS] = {0.0f};
  float next[HX_NAM_MAX_CHANNELS], z[2u * HX_NAM_MAX_CHANNELS];
  cur[0] = x;
  for (uint32_t ai = 0u; ai < m->num_arrays; ++ai) {
    const hx_wn_array_t *a = &m->arrays[ai];
    const uint32_t c = a->c;
    for (uint32_t i = 0u; i < c; ++i) next[i] = 0.0f;
    hx_mat(next, a->rechannel, cur, c, a->in);
    for (uint32_t i = 0u; i < c; ++i) {
      cur[i] = next[i];
      acc[i] = head[i]; /* zero for the first array, else the previous array's head */
    }
    for (uint32_t li = a->first; li < a->first + a->count; ++li) {
      const hx_wn_layer_t *l = &m->wn[li];
      float *ring = s->state + l->hist_off;
      uint32_t pos = s->pos[li];
      if (settle) {
        for (uint32_t f = 0u; f < l->ring; ++f) memcpy(ring + (size_t)f * c, cur, c * sizeof(float));
      } else {
        memcpy(ring + (size_t)pos * c, cur, c * sizeof(float));
      }
      const uint32_t nz = l->z;
      for (uint32_t i = 0u; i < nz; ++i) z[i] = l->bias[i] + l->mix[i] * x;
      /* Oldest tap first; the ring is exactly one receptive field long */
      uint32_t idx = pos + 1u == l->ring ? 0u : pos + 1u;
      for (uint32_t k = 0u; k < l->kernel; ++k) {
        hx_mat(z, l->conv + (size_t)k * c * nz, ring + (size_t)idx * c, nz, c);
        idx += l->dilation;
        if (idx >= l->ring) idx -= l->ring;
      }
      s->pos[li] = pos + 1u == l->ring ? 0u : pos + 1u;
      hx_activate(z, c, l->act);
      if (l->gated) {
        for (uint32_t i = 0u; i < c; ++i) z[i] *= hx_sigmoid(z[c + i]);
      }
      for (uint32_t i = 0u; i < c; ++i) {
        acc[i] += z[i];
        cur[i] += l->one_bias[i];
      }
      hx_mat(cur, l->one, z, c, c);
    }
    for (uint32_t i = 0u; i < a->head; ++i) head[i] = a->head_b ? a->head_b[i] : 0.0f;
    hx_mat(head, a->head_w, acc, a->head, c);
  }
  return m->head_scale * head[0];
}

static float hx_lstm_tick(const hx_amp_model_t *m, hx_net_ch_t *s, float x) {
  float g[4u * HX_NAM_MAX_HIDDEN];
  const float *in = &x;
  const uint32_t h = m->lstm_h;
  for (uint32_t li = 0u; li < m->num_layers; ++li) {
    const hx_lstm_layer_t *l = &m->lstm[li];
    float *hs = s->state + l->off;
    float *cs = hs + h;
    memcpy(g, l->b, 4u * h * sizeof(float));
    hx_mat(g, l->w, in, 4u * h, l->in);
    hx_mat(g, l->w + (size_t)l->in * 4u * h, hs, 4u * h, h);
    for (uint32_t i = 0u; i < h; ++i) {
      cs[i] = hx_sigmoid(g[h + i]) * cs[i] + hx_sigmoid(g[i]) * hx_tanh(g[2u * h + i]);
      hs[i] = hx_sigmoid(g[3u * h + i]) * hx_tanh(cs[i]);
    }
    in = hs;
  }
  return m->lstm_head_b[0] + hx_dot(m->lstm_head, in, h);
}

static float hx_linear_tick(const hx_amp_model_t *m, hx_net_ch_t *s, float x) {
  const uint32_t n = m->fir_len, p = s->fir_pos;
  s->state[p] = x;
  s->state[p + n] = x;
  s->fir_pos = p + 1u == n ? 0u : p + 1u;
  return m->fir_bias + hx_dot(s->state + p + 1u, m->w, n);
}

static inline float hx_net_tick(const hx_amp_model_t *m, hx_net_ch_t *s, float x) {
  float y;
  if (s->dead) return 0.0f;
  if (m->arch == HX_NAM_ARCH_WAVENET) y = hx_wavenet_tick(m, s, x, 0);
  else if (m->arch == HX_NAM_ARCH_LSTM) y = hx_lstm_tick(m, s, x);
  else y = hx_linear_tick(m, s, x);
  if (!isfinite(y)) {
    s->dead = 1;
    return 0.0f;
  }
  return y > HX_WET_LIMIT ? HX_WET_LIMIT : (y < -HX_WET_LIMIT ? -HX_WET_LIMIT : y);
}

/* Fractional-delay read: `f` in 0..1 of a sample on top of the table's fixed delay. */
static inline float hx_rs_read(const float *hist, uint32_t pos, const float *tab, uint32_t n, float f) {
  const float p = f * (float)HX_RS_PHASES;
  uint32_t i = (uint32_t)p;
  if (i >= HX_RS_PHASES) i = HX_RS_PHASES - 1u;
  const float frac = p - (float)i;
  const float *t0 = tab + (size_t)i * n;
  const float a = hx_dot(hist + pos, t0, n);
  return a + frac * (hx_dot(hist + pos, t0 + n, n) - a);
}

static inline uint32_t hx_rs_push(float *hist, uint32_t pos, uint32_t n, float x) {
  hist[pos] = x;
  hist[pos + n] = x;
  return pos + 1u == n ? 0u : pos + 1u; /* also the start of the n newest samples */
}

/* One engine-rate sample through the network, converting rates when they differ. */
static inline float hx_model_tick(const hx_amp_model_t *m, hx_net_ch_t *s, float x) {
  if (m->fe == m->fm) return hx_net_tick(m, s, x);
  s->in_pos = hx_rs_push(s->in_hist, s->in_pos, m->in_n, x);
  s->phase += m->fm;
  while (s->phase >= m->fe) {
    s->phase -= m->fe;
    const float lag = (float)s->phase / (float)m->fm;
    const float xm = hx_rs_read(s->in_hist, s->in_pos, m->in_tab, m->in_n, lag);
    s->out_pos = hx_rs_push(s->out_hist, s->out_pos, m->out_n, hx_net_tick(m, s, xm));
  }
  const float since = (float)s->phase / (float)m->fe;
  return hx_rs_read(s->out_hist, s->out_pos, m->out_tab, m->out_n, 1.0f - since);
}

/* Return one channel to "has been silent forever". Bounded work, no allocation. */
static void hx_model_reset_ch(const hx_amp_model_t *m, hx_net_ch_t *s) {
  float quiet;
  if (!m->neural) return;
  s->dead = 0;
  s->fir_pos = 0u;
  s->in_pos = s->out_pos = s->phase = 0u;
  memset(s->pos, 0, sizeof(s->pos));
  if (m->arch == HX_NAM_ARCH_WAVENET) {
    quiet = hx_wavenet_tick(m, s, 0.0f, 1);
  } else if (m->arch == HX_NAM_ARCH_LSTM) {
    memcpy(s->state, m->settled, m->state_len * sizeof(float));
    quiet = m->lstm_head_b[0] +
            hx_dot(m->lstm_head, m->settled + m->lstm[m->num_layers - 1u].off, m->lstm_h);
  } else {
    memset(s->state, 0, m->state_len * sizeof(float));
    quiet = m->fir_bias;
  }
  if (!isfinite(quiet)) {
    s->dead = 1;
    quiet = 0.0f;
  }
  quiet = hx_clampf(quiet, -HX_WET_LIMIT, HX_WET_LIMIT);
  if (m->fe != m->fm) {
    memset(s->in_hist, 0, 2u * (size_t)m->in_n * sizeof(float));
    for (uint32_t i = 0u; i < 2u * m->out_n; ++i) s->out_hist[i] = quiet;
  }
  s->dc_x1 = quiet * m->level;
  s->dc_y1 = 0.0f;
}

static double hx_rs_half(double src, double dst) {
  return ceil(HX_RS_ZEROS * (dst < src ? src / dst : 1.0));
}

/*
 * Delay of both conversions together, in whole engine samples: `half` of the way in, `half` + 1
 * model samples of the way out, and in *pad the fraction the way in adds to make it whole.
 */
static uint32_t hx_rs_latency(double fe, double fm, double *pad) {
  const double delay = hx_rs_half(fe, fm) + (hx_rs_half(fm, fe) + 1.0) * fe / fm;
  const double whole = ceil(delay - 1.0e-9);
  if (pad) *pad = whole > delay ? whole - delay : 0.0;
  return (uint32_t)whole;
}

/* Rows of n taps: a delay of `half` + pad + p/PHASES source samples, band-limited for src -> dst. */
static float *hx_rs_table(double src, double dst, double pad, uint32_t *n_out) {
  const double r = dst < src ? dst / src : 1.0;
  const double half = hx_rs_half(src, dst);
  const uint32_t n = 2u * (uint32_t)half + 4u;
  const double beta = 8.0, inv_i0 = 1.0 / hx_bessel_i0(beta);
  float *tab = (float *)malloc((size_t)(HX_RS_PHASES + 1u) * n * sizeof(float));
  if (!tab) return NULL;
  for (uint32_t p = 0u; p <= HX_RS_PHASES; ++p) {
    float *row = tab + (size_t)p * n;
    double sum = 0.0;
    for (int pass = 0; pass < 2; ++pass) {
      for (uint32_t j = 0u; j < n; ++j) {
        const double u = (double)j - half - pad - (double)p / (double)HX_RS_PHASES;
        const double h = hx_ksinc(u, half + 1.0, 0.94 * r, beta, inv_i0);
        if (pass == 0) sum += h;
        else row[n - 1u - j] = (float)(h / sum);
      }
    }
  }
  *n_out = n;
  return tab;
}

static void hx_transpose(float *dst, const float *src, uint32_t rows, uint32_t cols) {
  for (uint32_t r = 0u; r < rows; ++r) {
    for (uint32_t c = 0u; c < cols; ++c) dst[(size_t)c * rows + r] = src[(size_t)r * cols + c];
  }
}

static void hx_build_wavenet(hx_amp_model_t *m, const hx_nam_model_t *nam) {
  const float *src = nam->weights;
  float *dst = m->w;
  uint32_t li = 0u, off = 0u;
  m->num_arrays = nam->info.num_layers;
  for (uint32_t ai = 0u; ai < m->num_arrays; ++ai) {
    const hx_nam_array_cfg_t *cfg = &nam->arrays[ai];
    hx_wn_array_t *a = &m->arrays[ai];
    const uint32_t c = cfg->channels, z = cfg->gated ? 2u * c : c, k = cfg->kernel_size;
    a->in = cfg->input_size;
    a->c = c;
    a->head = cfg->head_size;
    a->first = li;
    a->count = cfg->num_dilations;
    a->rechannel = dst;
    hx_transpose(dst, src, c, a->in);
    dst += (size_t)c * a->in;
    src += (size_t)c * a->in;
    for (uint32_t d = 0u; d < cfg->num_dilations; ++d, ++li) {
      hx_wn_layer_t *l = &m->wn[li];
      l->c = c;
      l->z = z;
      l->kernel = k;
      l->dilation = cfg->dilations[d];
      l->ring = (k - 1u) * l->dilation + 1u;
      l->act = cfg->activation;
      l->gated = cfg->gated;
      l->hist_off = off;
      off += l->ring * c;
      l->conv = dst; /* file order: out, in, kernel */
      for (uint32_t o = 0u; o < z; ++o) {
        for (uint32_t i = 0u; i < c; ++i) {
          for (uint32_t t = 0u; t < k; ++t) dst[((size_t)t * c + i) * z + o] = *src++;
        }
      }
      dst += (size_t)k * c * z;
      l->bias = dst;
      l->mix = dst + z;
      memcpy(dst, src, 2u * (size_t)z * sizeof(float));
      dst += 2u * z;
      src += 2u * z;
      l->one = dst;
      hx_transpose(dst, src, c, c);
      dst += (size_t)c * c;
      src += (size_t)c * c;
      l->one_bias = dst;
      memcpy(dst, src, c * sizeof(float));
      dst += c;
      src += c;
    }
    a->head_w = dst;
    hx_transpose(dst, src, a->head, c);
    dst += (size_t)a->head * c;
    src += (size_t)a->head * c;
    if (cfg->head_bias) {
      a->head_b = dst;
      memcpy(dst, src, a->head * sizeof(float));
      dst += a->head;
      src += a->head;
    }
  }
  m->num_layers = li;
  m->head_scale = *src;
  m->state_len = off;
}

static void hx_build_lstm(hx_amp_model_t *m, const hx_nam_model_t *nam) {
  const float *src = nam->weights;
  float *dst = m->w;
  const uint32_t h = nam->info.hidden_size;
  m->lstm_h = h;
  m->num_layers = nam->info.num_layers;
  for (uint32_t li = 0u; li < m->num_layers; ++li) {
    hx_lstm_layer_t *l = &m->lstm[li];
    l->in = li == 0u ? 1u : h;
    l->h = h;
    l->off = 2u * h * li;
    l->w = dst;
    hx_transpose(dst, src, 4u * h, l->in + h);
    dst += (size_t)4u * h * (l->in + h);
    src += (size_t)4u * h * (l->in + h);
    memcpy(dst, src, 6u * (size_t)h * sizeof(float));
    l->b = dst;
    l->h0 = dst + 4u * h;
    l->c0 = dst + 5u * h;
    dst += 6u * h;
    src += 6u * h;
  }
  memcpy(dst, src, (h + 1u) * sizeof(float));
  m->lstm_head = dst;
  m->lstm_head_b = dst + h;
  m->state_len = 2u * h * m->num_layers;
}

void hx_amp_model_free(hx_amp_model_t *m) {
  if (!m) return;
  free(m->w);
  free(m->mem);
  free(m->in_tab);
  free(m->out_tab);
  free(m);
}

/* neural = 0 builds the steering values for the built-in preamp only. */
static hx_amp_model_t *hx_model_new(const hx_nam_model_t *nam, float engine_sr, int neural) {
  const hx_nam_info_t *in = &nam->info;
  hx_amp_model_t *m = (hx_amp_model_t *)calloc(1u, sizeof(*m));
  if (!m) return NULL;
  m->node.is_model = 1;
  m->neural = neural;
  m->arch = in->architecture;
  m->level = in->has_loudness ? hx_db_to_lin(hx_clampf(HX_NEURAL_LOUDNESS_DB - in->loudness_db, -24.0f, 24.0f)) : 1.0f;
  m->prof_drive = in->drive_scale * hx_db_to_lin(hx_clampf((12.0f - in->input_level_dbu) * 0.25f, -6.0f, 6.0f));
  m->prof_asym = hx_clampf(in->weight_bias * 0.4f, -0.45f, 0.45f);
  m->prof_out = hx_db_to_lin(hx_clampf((in->output_level_dbu - 12.0f) * 0.25f, -6.0f, 6.0f));
  if (!neural) return m;

  m->fe = (uint32_t)(engine_sr + 0.5f);
  m->fm = (uint32_t)(in->sample_rate + 0.5f);
  m->w = (float *)calloc((size_t)in->total_weights + 1u, sizeof(float));
  if (!m->w) goto fail;
  if (m->arch == HX_NAM_ARCH_WAVENET) {
    hx_build_wavenet(m, nam);
  } else if (m->arch == HX_NAM_ARCH_LSTM) {
    hx_build_lstm(m, nam);
  } else {
    m->fir_len = hx_nam_linear_taps(nam);
    m->fir_bias = nam->has_bias ? nam->weights[m->fir_len] : 0.0f;
    for (uint32_t i = 0u; i < m->fir_len; ++i) m->w[m->fir_len - 1u - i] = nam->weights[i];
    m->state_len = 2u * m->fir_len;
  }
  if (m->fe != m->fm) {
    double pad;
    hx_rs_latency((double)m->fe, (double)m->fm, &pad);
    m->in_tab = hx_rs_table((double)m->fe, (double)m->fm, pad, &m->in_n);
    m->out_tab = hx_rs_table((double)m->fm, (double)m->fe, 0.0, &m->out_n);
    if (!m->in_tab || !m->out_tab) goto fail;
  }
  {
    const size_t rs = 2u * ((size_t)m->in_n + m->out_n);
    const size_t per_ch = (size_t)m->state_len + rs;
    m->mem = (float *)calloc(2u * per_ch + m->state_len, sizeof(float));
    if (!m->mem) goto fail;
    for (size_t c = 0u; c < 2u; ++c) {
      m->ch[c].state = m->mem + c * per_ch;
      m->ch[c].in_hist = m->ch[c].state + m->state_len;
      m->ch[c].out_hist = m->ch[c].in_hist + 2u * (size_t)m->in_n;
    }
    m->settled = m->mem + 2u * per_ch;
  }
  if (m->arch == HX_NAM_ARCH_LSTM) {
    hx_net_ch_t *s = &m->ch[0];
    const uint32_t warm = m->fm / 2u;
    for (uint32_t li = 0u; li < m->num_layers; ++li) {
      memcpy(s->state + m->lstm[li].off, m->lstm[li].h0, m->lstm_h * sizeof(float));
      memcpy(s->state + m->lstm[li].off + m->lstm_h, m->lstm[li].c0, m->lstm_h * sizeof(float));
    }
    const hx_amp_fpstate_t fp = hx_amp_ftz_enter();
    for (uint32_t i = 0u; i < warm; ++i) (void)hx_lstm_tick(m, s, 0.0f);
    hx_amp_ftz_leave(fp);
    memcpy(m->settled, s->state, m->state_len * sizeof(float));
  }
  hx_model_reset_ch(m, &m->ch[0]);
  hx_model_reset_ch(m, &m->ch[1]);
  return m;
fail:
  hx_amp_model_free(m);
  return NULL;
}

static int hx_nam_rates_ok(const hx_nam_model_t *nam, float engine_sr) {
  const float r = engine_sr / nam->info.sample_rate;
  return r <= 8.001f && r >= 0.1249f;
}

hx_amp_model_t *hx_amp_model_create(const hx_nam_model_t *nam, float engine_sample_rate) {
  if (!nam || !nam->info.valid || nam->info.mode != HX_NAM_MODE_NEURAL) return NULL;
  if (!hx_rate_ok(engine_sample_rate) || !hx_nam_rates_ok(nam, engine_sample_rate)) return NULL;
  return hx_model_new(nam, engine_sample_rate, 1);
}

void hx_amp_model_process(hx_amp_model_t *model, const float *in, float *out, uint32_t num_frames) {
  if (!model || !in || !out || !model->neural) return;
  const hx_amp_fpstate_t fp = hx_amp_ftz_enter();
  for (uint32_t i = 0u; i < num_frames; ++i) {
    out[i] = hx_model_tick(model, &model->ch[0], hx_clampf(hx_sanitize(in[i]), -HX_WET_LIMIT, HX_WET_LIMIT));
  }
  hx_amp_ftz_leave(fp);
}

/* Build for the current engine rate and record honestly how the file will be played. */
static hx_amp_model_t *hx_model_for(hx_nam_model_t *nam, float engine_sr) {
  hx_nam_classify(nam);
  if (nam->info.mode == HX_NAM_MODE_NEURAL && !hx_nam_rates_ok(nam, engine_sr)) {
    nam->info.mode = HX_NAM_MODE_TONE_PROFILE;
    hx_set_err(nam->info.mode_reason, sizeof(nam->info.mode_reason),
               "The capture's sample rate is too far from the project's sample rate");
  }
  return hx_model_new(nam, engine_sr, nam->info.mode == HX_NAM_MODE_NEURAL);
}

/* ---- Ownership hand-back ---- */
static void hx_node_free(hx_node_t *n) {
  if (!n || n == &k_unload_node) return;
  if (n->is_model) hx_amp_model_free((hx_amp_model_t *)(void *)n);
  else free(n);
}

static void hx_free_list(hx_node_t *n) {
  while (n) {
    hx_node_t *next = n->next;
    hx_node_free(n);
    n = next;
  }
}

void hx_amp_collect(hx_hypnoamp_t *amp) {
  if (amp) hx_free_list((hx_node_t *)hx_ptr_xchg(&amp->mail_retired, NULL));
}

/* Audio thread: queue an object whose fade has finished. */
static void hx_retire(hx_hypnoamp_t *amp, hx_node_t *n) {
  if (!n) return;
  n->next = (hx_node_t *)amp->retire_list;
  amp->retire_list = n;
}

/* Audio thread: pass the queue on once the control thread has emptied the slot. */
static void hx_flush_retired(hx_hypnoamp_t *amp) {
  if (amp->retire_list && hx_ptr_load(&amp->mail_retired) == NULL) {
    (void)hx_ptr_xchg(&amp->mail_retired, amp->retire_list);
    amp->retire_list = NULL;
  }
}

int hx_amp_load_nam_json(hx_hypnoamp_t *amp, const char *json_str, size_t json_len,
                         char *err_buf, size_t err_cap) {
  if (!amp) return -1;
  hx_nam_model_t *nam = (hx_nam_model_t *)malloc(sizeof(*nam));
  int rc = -10;
  hx_amp_model_t *m = NULL;
  if (nam) {
    rc = hx_nam_parse_json(json_str, json_len, nam, err_buf, err_cap);
    if (rc == 0) {
      m = hx_model_for(nam, amp->sample_rate);
      if (!m) rc = -10;
    }
  }
  if (rc != 0) {
    if (rc == -10) hx_set_err(err_buf, err_cap, "Out of memory");
    free(nam);
    return rc;
  }
  hx_amp_collect(amp);
  free(amp->nam_src);
  amp->nam_src = nam;
  hx_node_free((hx_node_t *)hx_ptr_xchg(&amp->mail_model, m));
  return 0;
}

void hx_amp_unload_nam(hx_hypnoamp_t *amp) {
  if (!amp) return;
  hx_amp_collect(amp);
  if (!amp->nam_src) return;
  free(amp->nam_src);
  amp->nam_src = NULL;
  hx_node_free((hx_node_t *)hx_ptr_xchg(&amp->mail_model, HX_UNLOAD));
}

const hx_nam_info_t *hx_amp_get_nam_info(const hx_hypnoamp_t *amp) {
  return amp && amp->nam_src ? &amp->nam_src->info : NULL;
}

uint32_t hx_amp_get_latency(const hx_hypnoamp_t *amp) {
  const hx_nam_info_t *info = hx_amp_get_nam_info(amp);
  if (!info || info->mode != HX_NAM_MODE_NEURAL) return 0u;
  const uint32_t fe = (uint32_t)(amp->sample_rate + 0.5f), fm = (uint32_t)(info->sample_rate + 0.5f);
  return fe == fm ? 0u : hx_rs_latency((double)fe, (double)fm, NULL);
}

/* ---- Parameters: one consistent set at a time through a triple buffer ---- */
#define HX_SNAP_FRESH 4

static void hx_publish(hx_hypnoamp_t *amp) {
  amp->snaps[amp->snap_back].params = amp->target;
  amp->snaps[amp->snap_back].rig = amp->rig_id;
  amp->snap_back = hx_i32_xchg(&amp->snap_middle, amp->snap_back | HX_SNAP_FRESH) & 3;
}

static void hx_use_model_steering(hx_hypnoamp_t *amp, const hx_amp_model_t *m) {
  amp->tgt_prof_drive = m ? m->prof_drive : 1.0f;
  amp->tgt_prof_asym = m ? m->prof_asym : 0.0f;
  amp->tgt_prof_out = m ? m->prof_out : 1.0f;
}

static void hx_take_params(hx_hypnoamp_t *amp) {
  if (!(hx_i32_load(&amp->snap_middle) & HX_SNAP_FRESH)) return;
  amp->snap_front = hx_i32_xchg(&amp->snap_middle, amp->snap_front) & 3;
  const hx_amp_snapshot_t *s = &amp->snaps[amp->snap_front];
  const hx_rig_profile_t *p = &k_rigs[s->rig];
  amp->live = s->params;
  amp->tgt_input_trim = hx_db_to_lin(s->params.input_trim_db);
  amp->tgt_neural_in = hx_db_to_lin((s->params.gain - 0.5f) * 24.0f);
  amp->tgt_drive_mult = p->drive_mult;
  amp->tgt_asym = p->asym;
  amp->tgt_hpf_hz = p->hpf_hz;
  amp->tgt_lpf_hz = p->lpf_hz;
  amp->tgt_mid_hz = p->mid_hz;
  amp->tgt_bright_db = p->bright_db;
  amp->tgt_output_comp = p->output_comp;
}

static void hx_reset_analog_preamp(hx_hypnoamp_t *amp) {
  hx_bq_clear(&amp->pre_hpf);
  hx_bq_clear(&amp->bright_shelf);
  hx_bq_clear(&amp->interstage_hpf);
  hx_bq_clear(&amp->miller_lpf);
  memset(amp->os_pre, 0, sizeof(amp->os_pre));
  memset(amp->dc_x1, 0, sizeof(amp->dc_x1));
  memset(amp->dc_y1, 0, sizeof(amp->dc_y1));
}

static int hx_is_neural(const hx_amp_model_t *m) {
  return m != NULL && m->neural;
}

/* Audio thread, start of a block: pick up whatever the control thread published. */
static void hx_take_mail(hx_hypnoamp_t *amp) {
  hx_take_params(amp);
  /* A running fade always completes first; the newest pending object then follows. */
  if (amp->cab.xfade_pos >= 1.0f && hx_ptr_load(&amp->mail_ir)) {
    amp->cab.prev = amp->cab.active;
    amp->cab.active = (hx_amp_ir_t *)hx_ptr_xchg(&amp->mail_ir, NULL);
    amp->cab.xfade_pos = 0.0f;
  }
  if (amp->mdl_xf >= 1.0f && hx_ptr_load(&amp->mail_model)) {
    void *p = hx_ptr_xchg(&amp->mail_model, NULL);
    hx_amp_model_t *next = p == HX_UNLOAD ? NULL : (hx_amp_model_t *)p;
    if (next != amp->mdl) {
      if (hx_is_neural(amp->mdl) && !hx_is_neural(next)) hx_reset_analog_preamp(amp);
      amp->mdl_prev = amp->mdl;
      amp->mdl = next;
      amp->mdl_xf = 0.0f;
      if (!hx_is_neural(next)) hx_use_model_steering(amp, next);
    }
  }
}

/* ---- Lifecycle & parameter control ---- */
static void hx_apply_rate(hx_hypnoamp_t *amp, float sr) {
  amp->sample_rate = sr;
  amp->c_param = hx_sr_coef(0.0045f, sr, 1.0f);     /* ~4.6 ms knob/preset smoothing */
  amp->c_param_ctl = hx_sr_coef(0.0045f, sr, (float)HX_CTL_PERIOD);
  amp->c_bypass = hx_sr_coef(0.0055f, sr, 1.0f);    /* ~3.8 ms click-free bypass ramp */
  amp->c_fast_atk = hx_sr_coef(0.014f, sr, 1.0f);   /* ~1.5 ms pick attack */
  amp->c_fast_rel = hx_sr_coef(0.00085f, sr, 1.0f); /* ~24 ms pick decay */
  amp->c_slow_atk = hx_sr_coef(0.0012f, sr, 1.0f);  /* ~17 ms power supply droop */
  amp->c_slow_rel = hx_sr_coef(0.00012f, sr, 1.0f); /* ~175 ms power supply recovery */
  amp->c_dc = hx_sr_coef(0.0010f, sr, 1.0f);        /* ~7.5 Hz DC blocker */
  amp->mdl_xf_step = 1.0f / (sr * 0.010f);
  amp->cab.xfade_step = 1.0f / (sr * 0.008f);
  /* +1: the resampler lead-in delay must fit next to the longest IR */
  uint32_t ring = 256u;
  while (ring < hx_max_ir_frames(sr)) ring *= 2u;
  amp->cab.ring = ring;
  amp->pre_hpf.kok = amp->bright_shelf.kok = amp->interstage_hpf.kok = amp->miller_lpf.kok = 0;
  amp->eq_bass.kok = amp->eq_mid.kok = amp->eq_treble.kok = amp->eq_presence.kok = 0;
}

void hx_amp_reset(hx_hypnoamp_t *amp) {
  if (!amp) return;
  hx_reset_analog_preamp(amp);
  hx_bq_clear(&amp->eq_bass);
  hx_bq_clear(&amp->eq_mid);
  hx_bq_clear(&amp->eq_treble);
  hx_bq_clear(&amp->eq_presence);
  memset(amp->os_power, 0, sizeof(amp->os_power));
  memset(amp->os_master, 0, sizeof(amp->os_master));
  memset(amp->cab.hist_l, 0, sizeof(amp->cab.hist_l));
  memset(amp->cab.hist_r, 0, sizeof(amp->cab.hist_r));
  amp->cab.write_pos = 0u;
  for (int c = 0; c < 2; ++c) {
    if (amp->mdl) hx_model_reset_ch(amp->mdl, &amp->mdl->ch[c]);
    if (amp->mdl_prev) hx_model_reset_ch(amp->mdl_prev, &amp->mdl_prev->ch[c]);
  }
  amp->ctl_phase = 0u;
  amp->env_fast = 0.0f;
  amp->env_slow = 0.0f;
  amp->sag_gain_state = 1.0f;
}

void hx_amp_prime(hx_hypnoamp_t *amp) {
  if (!amp) return;
  for (int pass = 0; pass < 2; ++pass) { /* finish any running fade, then take what is pending */
    amp->cab.xfade_pos = 1.0f;
    amp->mdl_xf = 1.0f;
    hx_node_free((hx_node_t *)amp->cab.prev);
    hx_node_free((hx_node_t *)amp->mdl_prev);
    amp->cab.prev = NULL;
    amp->mdl_prev = NULL;
    if (pass == 0) hx_take_mail(amp);
  }
  hx_free_list((hx_node_t *)amp->retire_list);
  amp->retire_list = NULL;
  hx_amp_collect(amp);

  amp->sm_gain = amp->live.gain;
  amp->sm_bass = amp->live.bass;
  amp->sm_mid = amp->live.mid;
  amp->sm_treble = amp->live.treble;
  amp->sm_presence = amp->live.presence;
  amp->sm_master = amp->live.master;
  amp->sm_sag = amp->live.sag;
  amp->sm_cab_mix = amp->live.cab_mix;
  amp->sm_bypass_wet = amp->live.bypass ? 0.0f : 1.0f;
  amp->sm_input_trim = amp->tgt_input_trim;
  amp->sm_neural_in = amp->tgt_neural_in;
  amp->sm_prof_drive = amp->tgt_prof_drive;
  amp->sm_prof_asym = amp->tgt_prof_asym;
  amp->sm_prof_out = amp->tgt_prof_out;
  amp->sm_drive_mult = amp->tgt_drive_mult;
  amp->sm_asym = amp->tgt_asym;
  amp->sm_hpf_hz = amp->tgt_hpf_hz;
  amp->sm_lpf_hz = amp->tgt_lpf_hz;
  amp->sm_mid_hz = amp->tgt_mid_hz;
  amp->sm_bright_db = amp->tgt_bright_db;
  amp->sm_output_comp = amp->tgt_output_comp;
  amp->ctl_phase = 0u;
}

int hx_amp_init(hx_hypnoamp_t *amp, float sample_rate) {
  if (!amp) return -1;
  memset(amp, 0, sizeof(*amp));
  hx_apply_rate(amp, hx_rate_ok(sample_rate) ? sample_rate : HX_AMP_REF_SR);
  amp->snap_front = 0;
  amp->snap_middle = 1;
  amp->snap_back = 2;
  amp->cab.xfade_pos = 1.0f;
  amp->mdl_xf = 1.0f;
  hx_use_model_steering(amp, NULL);
  hx_amp_cab_id_t cab = HX_AMP_CAB_1X12_OPEN;
  amp->rig_id = HX_AMP_RIG_EDGE_TWEED;
  hx_amp_rig_preset_params(amp->rig_id, &amp->target, &cab);
  hx_publish(amp);
  const int rc = hx_amp_load_builtin_cab(amp, cab);
  hx_amp_prime(amp);
  hx_amp_reset(amp);
  hx_i32_store(&amp->meter_touch_bits, 0x3F800000); /* 1.0f */
  return rc;
}

void hx_amp_destroy(hx_hypnoamp_t *amp) {
  if (!amp) return;
  hx_node_free((hx_node_t *)hx_ptr_xchg(&amp->mail_ir, NULL));
  hx_node_free((hx_node_t *)hx_ptr_xchg(&amp->mail_model, NULL));
  hx_amp_collect(amp);
  hx_free_list((hx_node_t *)amp->retire_list);
  hx_node_free((hx_node_t *)amp->cab.active);
  hx_node_free((hx_node_t *)amp->cab.prev);
  hx_node_free((hx_node_t *)amp->mdl);
  hx_node_free((hx_node_t *)amp->mdl_prev);
  free(amp->ir_src);
  free(amp->nam_src);
  memset(amp, 0, sizeof(*amp));
}

hx_hypnoamp_t *hx_amp_create(float sample_rate) {
  hx_hypnoamp_t *amp = (hx_hypnoamp_t *)malloc(sizeof(*amp));
  if (amp && hx_amp_init(amp, sample_rate) != 0) {
    hx_amp_destroy(amp);
    free(amp);
    return NULL;
  }
  return amp;
}

void hx_amp_free(hx_hypnoamp_t *amp) {
  hx_amp_destroy(amp);
  free(amp);
}

int hx_amp_set_sample_rate(hx_hypnoamp_t *amp, float sample_rate) {
  if (!amp || !hx_rate_ok(sample_rate)) return -1;
  hx_amp_ir_t *ir = amp->ir_src ? hx_ir_build(amp->ir_src, sample_rate) : NULL;
  hx_amp_model_t *m = amp->nam_src ? hx_model_for(amp->nam_src, sample_rate) : NULL;
  if ((amp->ir_src && !ir) || (amp->nam_src && !m)) {
    /* Out of memory: keep running at the old rate, and keep the mode label truthful */
    hx_node_free((hx_node_t *)ir);
    hx_amp_model_free(m);
    if (amp->nam_src) hx_amp_model_free(hx_model_for(amp->nam_src, amp->sample_rate));
    return -4;
  }
  hx_apply_rate(amp, sample_rate);
  if (ir) {
    hx_node_free((hx_node_t *)hx_ptr_xchg(&amp->mail_ir, ir));
    amp->ctl_ir = ir;
  }
  if (m) hx_node_free((hx_node_t *)hx_ptr_xchg(&amp->mail_model, m));
  hx_amp_prime(amp);
  hx_amp_reset(amp);
  return 0;
}

static void hx_set_target(hx_hypnoamp_t *amp, const hx_amp_params_t *p) {
  amp->target.gain = hx_clampf(p->gain, 0.0f, 1.0f);
  amp->target.bass = hx_clampf(p->bass, 0.0f, 1.0f);
  amp->target.mid = hx_clampf(p->mid, 0.0f, 1.0f);
  amp->target.treble = hx_clampf(p->treble, 0.0f, 1.0f);
  amp->target.presence = hx_clampf(p->presence, 0.0f, 1.0f);
  amp->target.master = hx_clampf(p->master, 0.0f, 1.0f);
  amp->target.sag = hx_clampf(p->sag, 0.0f, 1.0f);
  amp->target.cab_mix = hx_clampf(p->cab_mix, 0.0f, 1.0f);
  amp->target.input_trim_db = isfinite(p->input_trim_db) ? hx_clampf(p->input_trim_db, -18.0f, 18.0f) : 0.0f;
  amp->target.bypass = p->bypass ? 1 : 0;
}

void hx_amp_set_params(hx_hypnoamp_t *amp, const hx_amp_params_t *params) {
  if (!amp || !params) return;
  hx_set_target(amp, params);
  hx_publish(amp);
}

void hx_amp_set_rig(hx_hypnoamp_t *amp, hx_amp_rig_id_t rig, int load_default_params) {
  if (!amp) return;
  if ((int)rig < 0 || rig >= HX_AMP_RIG_COUNT) rig = HX_AMP_RIG_EDGE_TWEED;
  amp->rig_id = rig;
  if (load_default_params) {
    hx_amp_params_t p;
    hx_amp_cab_id_t cab = HX_AMP_CAB_1X12_OPEN;
    hx_amp_rig_preset_params(rig, &p, &cab);
    p.bypass = amp->target.bypass;
    hx_set_target(amp, &p);
    (void)hx_amp_load_builtin_cab(amp, cab);
  }
  hx_publish(amp);
}

void hx_amp_set_bypass(hx_hypnoamp_t *amp, int bypass) {
  if (!amp) return;
  amp->target.bypass = bypass ? 1 : 0;
  hx_publish(amp);
}

static float hx_bits_float(int32_t bits) {
  float f;
  memcpy(&f, &bits, sizeof(f));
  return f;
}

static int32_t hx_float_bits(float f) {
  int32_t bits;
  memcpy(&bits, &f, sizeof(bits));
  return bits;
}

void hx_amp_get_meters(const hx_hypnoamp_t *amp, float *sag_db, float *touch_clean) {
  if (sag_db) *sag_db = amp ? hx_bits_float(hx_i32_load(&amp->meter_sag_bits)) : 0.0f;
  if (touch_clean) *touch_clean = amp ? hx_bits_float(hx_i32_load(&amp->meter_touch_bits)) : 1.0f;
}

/* ---- 4x oversampling: two cascaded polyphase allpass halfbands each way ---- */
/* 1x <-> 2x: flat to 0.46 fs, -81 dB from 0.54 fs. 2x <-> 4x: wide transition, -79 dB. */
static inline float hx_ap4(float x, float *z, float c0, float c1, float c2, float c3) {
  const float a = c0 * (x - z[1]) + z[0];
  const float b = c1 * (a - z[2]) + z[1];
  const float c = c2 * (b - z[3]) + z[2];
  const float d = c3 * (c - z[4]) + z[3];
  z[0] = x;
  z[1] = a;
  z[2] = b;
  z[3] = c;
  z[4] = d;
  return d;
}

static inline float hx_ap2(float x, float *z, float c0, float c1) {
  const float a = c0 * (x - z[1]) + z[0];
  const float b = c1 * (a - z[2]) + z[1];
  z[0] = x;
  z[1] = a;
  z[2] = b;
  return b;
}

#define HX_HA0(x, z) hx_ap4((x), (z), 0.0575171854f, 0.3922044347f, 0.7139114284f, 0.9042701537f)
#define HX_HA1(x, z) hx_ap4((x), (z), 0.2059330315f, 0.5693387833f, 0.8229583565f, 0.9694581539f)
#define HX_HB0(x, z) hx_ap2((x), (z), 0.06701349065f, 0.4991291267f)
#define HX_HB1(x, z) hx_ap2((x), (z), 0.2468767582f, 0.8095984264f)

static inline void hx_os4_up(hx_amp_os4_t *o, float x, float *b) {
  const float e = HX_HA0(x, o->up_a);
  const float d = HX_HA1(x, o->up_a + 5);
  b[0] = HX_HB0(e, o->up_b);
  b[1] = HX_HB1(e, o->up_b + 3);
  b[2] = HX_HB0(d, o->up_b);
  b[3] = HX_HB1(d, o->up_b + 3);
}

static inline float hx_os4_down(hx_amp_os4_t *o, const float *b) {
  const float e = 0.5f * (HX_HB0(b[1], o->dn_b) + HX_HB1(b[0], o->dn_b + 3));
  const float d = 0.5f * (HX_HB0(b[3], o->dn_b) + HX_HB1(b[2], o->dn_b + 3));
  return 0.5f * (HX_HA0(d, o->dn_a) + HX_HA1(e, o->dn_a + 5));
}

/*
 * Integrating shaper support. Hard-driven stages make harmonics far above the 4x rate. Each 4x
 * output is therefore the average of the curve over the straight line between two neighbouring
 * 4x inputs (four midpoints), which nulls exactly the harmonics that would fold down to bass
 * and midrange frequencies.
 */
#define HX_SUB 4
#define HX_FINE (4 * HX_SUB)

static inline void hx_fine_points(hx_amp_os4_t *o, const float *b, float *v) {
  static const float mid[HX_SUB] = {0.125f, 0.375f, 0.625f, 0.875f};
  float a = o->last;
  for (int i = 0; i < 4; ++i) {
    const float d = b[i] - a;
    for (int k = 0; k < HX_SUB; ++k) v[i * HX_SUB + k] = a + mid[k] * d;
    a = b[i];
  }
  o->last = a;
}

static inline void hx_fine_average(const float *v, float *b) {
  for (int i = 0; i < 4; ++i) {
    const float *p = v + i * HX_SUB;
    b[i] = 0.25f * ((p[0] + p[1]) + (p[2] + p[3]));
  }
}

/* limit * tanh(x * gain / limit), 4x oversampled */
static inline float hx_soft_clip(hx_amp_os4_t *o, float x, float gain, float limit) {
  float b[4], v[HX_FINE];
  hx_os4_up(o, x, b);
  hx_fine_points(o, b, v);
  const float g = gain / limit;
  for (int i = 0; i < HX_FINE; ++i) v[i] = hx_tanh(v[i] * g);
  hx_fine_average(v, b);
  return limit * hx_os4_down(o, b);
}

/* Built-in preamp: input filters, asymmetric two-stage tube shaper at 4x, interstage filters. */
static inline float hx_analog_preamp(hx_hypnoamp_t *amp, int ch, float x, float drive, float asym) {
  float b[4], v[HX_FINE];
  float s = hx_bq_tick(&amp->pre_hpf, ch, x);
  s = hx_bq_tick(&amp->bright_shelf, ch, s);
  hx_os4_up(&amp->os_pre[ch], s, b);
  const float even = asym * 0.18f * drive;
  const float second = 0.85f + 0.35f * (drive < 6.0f ? drive : 6.0f) / 6.0f;
  hx_fine_points(&amp->os_pre[ch], b, v);
  for (int i = 0; i < HX_FINE; ++i) {
    const float u = v[i], d = u * drive;
    v[i] = hx_tanh(second * hx_tanh(d + even * u * u / (1.0f + fabsf(d))));
  }
  hx_fine_average(v, b);
  s = hx_os4_down(&amp->os_pre[ch], b);
  /* Remove the DC offset the asymmetry creates */
  const float dc = s - amp->dc_x1[ch] + (1.0f - amp->c_dc) * amp->dc_y1[ch];
  amp->dc_x1[ch] = s;
  amp->dc_y1[ch] = fabsf(dc) < HX_DENORM_THRESH ? 0.0f : dc;
  s = hx_bq_tick(&amp->interstage_hpf, ch, dc);
  return hx_bq_tick(&amp->miller_lpf, ch, s);
}

/* One capture sample, once per engine sample, with loudness trim and DC removal. */
static inline float hx_neural_preamp(hx_amp_model_t *m, int ch, float x, float c_dc) {
  hx_net_ch_t *s = &m->ch[ch];
  const float y = hx_model_tick(m, s, x) * m->level;
  const float dc = y - s->dc_x1 + (1.0f - c_dc) * s->dc_y1;
  s->dc_x1 = y;
  s->dc_y1 = fabsf(dc) < HX_DENORM_THRESH ? 0.0f : dc;
  return dc;
}

/* ---- Direct FIR convolver (strictly block-size invariant, zero latency) ---- */
static inline float hx_ir_apply(const hx_amp_ir_t *ir, const float *newest, const float *rev, float mix) {
  const float dry = newest[-(ptrdiff_t)ir->predelay];
  if (ir->direct || mix <= 0.0f) return dry;
  const float wet = hx_dot(newest - (ptrdiff_t)(ir->len - 1u), rev, ir->len);
  return dry + mix * (wet - dry);
}

static inline void hx_convolver_tick(hx_hypnoamp_t *amp, float *l, float *r, int stereo) {
  hx_amp_convolver_t *c = &amp->cab;
  const uint32_t wp = c->write_pos;
  const float mix = amp->sm_cab_mix;
  c->hist_l[wp] = c->hist_l[wp + c->ring] = *l;
  c->hist_r[wp] = c->hist_r[wp + c->ring] = *r;
  c->write_pos = (wp + 1u) & (c->ring - 1u);
  if (!c->active) return; /* only after a failed init */

  const float *nl = c->hist_l + wp + c->ring;
  const float *nr = c->hist_r + wp + c->ring;
  float yl = hx_ir_apply(c->active, nl, c->active->rev_l, mix);
  float yr = stereo ? hx_ir_apply(c->active, nr, c->active->rev_r, mix) : yl;
  if (c->xfade_pos < 1.0f) {
    const float t = c->xfade_pos;
    if (c->prev) {
      const float pl = hx_ir_apply(c->prev, nl, c->prev->rev_l, mix);
      const float pr = stereo ? hx_ir_apply(c->prev, nr, c->prev->rev_r, mix) : pl;
      yl = pl + t * (yl - pl);
      yr = pr + t * (yr - pr);
    }
    c->xfade_pos = t + c->xfade_step;
    if (c->xfade_pos >= 1.0f) {
      c->xfade_pos = 1.0f;
      hx_retire(amp, (hx_node_t *)c->prev);
      c->prev = NULL;
    }
  }
  *l = yl;
  *r = yr;
}

/* Filter voicing at control rate. The counter lives in the amp, so block size never matters. */
static void hx_update_filters(hx_hypnoamp_t *amp) {
  const float c = amp->c_param_ctl, sr = amp->sample_rate;
  hx_slew(&amp->sm_bass, amp->live.bass, c, 1e-5f);
  hx_slew(&amp->sm_mid, amp->live.mid, c, 1e-5f);
  hx_slew(&amp->sm_treble, amp->live.treble, c, 1e-5f);
  hx_slew(&amp->sm_presence, amp->live.presence, c, 1e-5f);
  hx_slew(&amp->sm_hpf_hz, amp->tgt_hpf_hz, c, 1e-2f);
  hx_slew(&amp->sm_lpf_hz, amp->tgt_lpf_hz, c, 1e-1f);
  hx_slew(&amp->sm_mid_hz, amp->tgt_mid_hz, c, 1e-2f);
  hx_slew(&amp->sm_bright_db, amp->tgt_bright_db, c, 1e-4f);

  const float bright = amp->sm_bright_db * (1.0f - 0.65f * amp->sm_gain);
  hx_bq_set(&amp->pre_hpf, HX_BQ_HP, sr, amp->sm_hpf_hz, 0.707f, 0.0f);
  hx_bq_set(&amp->bright_shelf, HX_BQ_HISHELF, sr, 2600.0f, 0.707f, bright);
  hx_bq_set(&amp->interstage_hpf, HX_BQ_HP, sr, amp->sm_hpf_hz * 0.75f, 0.65f, 0.0f);
  hx_bq_set(&amp->miller_lpf, HX_BQ_LP, sr, amp->sm_lpf_hz, 0.707f, 0.0f);
  /* 3-band Baxandall/Fender-inspired tone stack + Presence */
  hx_bq_set(&amp->eq_bass, HX_BQ_LOSHELF, sr, 120.0f, 0.707f, (amp->sm_bass - 0.5f) * 16.0f);
  hx_bq_set(&amp->eq_mid, HX_BQ_PEAK, sr, amp->sm_mid_hz, 0.95f, (amp->sm_mid - 0.5f) * 14.0f);
  hx_bq_set(&amp->eq_treble, HX_BQ_HISHELF, sr, 3200.0f, 0.707f, (amp->sm_treble - 0.5f) * 16.0f);
  hx_bq_set(&amp->eq_presence, HX_BQ_PEAK, sr, 4600.0f, 0.85f, (amp->sm_presence - 0.5f) * 12.0f);
}

/* ---- Core per-sample processor (shared by mono and stereo) ---- */
static void hx_process_internal(hx_hypnoamp_t *amp,
                                const float *in_l, const float *in_r,
                                float *out_l, float *out_r,
                                uint32_t num_frames, int stereo) {
  if (!amp || !in_l || !out_l || num_frames == 0u) return;
  if (stereo && (!in_r || !out_r)) return;

  const hx_amp_fpstate_t fp_prev = hx_amp_ftz_enter();
  hx_take_mail(amp);

  const float cp = amp->c_param;
  const float tgt_wet = amp->live.bypass ? 0.0f : 1.0f;
  const int n_ch = stereo ? 2 : 1;
  float touch_clean = 1.0f;

  for (uint32_t n = 0u; n < num_frames; ++n) {
    /* 1. Sanitize inputs (NaN/Inf/subnormal immune) */
    const float dry_l = hx_sanitize(in_l[n]);
    const float dry_r = stereo ? hx_sanitize(in_r[n]) : dry_l;

    /* 2. Smooth every continuous parameter */
    hx_slew(&amp->sm_gain, amp->live.gain, cp, 1e-6f);
    hx_slew(&amp->sm_master, amp->live.master, cp, 1e-6f);
    hx_slew(&amp->sm_sag, amp->live.sag, cp, 1e-6f);
    hx_slew(&amp->sm_cab_mix, amp->live.cab_mix, cp, 1e-6f);
    hx_slew(&amp->sm_input_trim, amp->tgt_input_trim, cp, 1e-5f);
    hx_slew(&amp->sm_neural_in, amp->tgt_neural_in, cp, 1e-5f);
    hx_slew(&amp->sm_prof_drive, amp->tgt_prof_drive, cp, 1e-5f);
    hx_slew(&amp->sm_prof_asym, amp->tgt_prof_asym, cp, 1e-6f);
    hx_slew(&amp->sm_prof_out, amp->tgt_prof_out, cp, 1e-5f);
    hx_slew(&amp->sm_drive_mult, amp->tgt_drive_mult, cp, 1e-4f);
    hx_slew(&amp->sm_asym, amp->tgt_asym, cp, 1e-6f);
    hx_slew(&amp->sm_output_comp, amp->tgt_output_comp, cp, 1e-6f);
    hx_slew(&amp->sm_bypass_wet, tgt_wet, amp->c_bypass, 1e-6f);

    if (amp->ctl_phase == 0u) hx_update_filters(amp);
    amp->ctl_phase = (amp->ctl_phase + 1u) & (HX_CTL_PERIOD - 1u);

    /* 3. Input trim & Human Touch / Sag dual-envelope detector */
    float sig_l = hx_clampf(dry_l * amp->sm_input_trim, -HX_WET_LIMIT, HX_WET_LIMIT);
    float sig_r = stereo ? hx_clampf(dry_r * amp->sm_input_trim, -HX_WET_LIMIT, HX_WET_LIMIT) : sig_l;
    const float det = fmaxf(fabsf(sig_l), fabsf(sig_r));
    amp->env_fast += (det > amp->env_fast ? amp->c_fast_atk : amp->c_fast_rel) * (det - amp->env_fast);
    amp->env_slow += (det > amp->env_slow ? amp->c_slow_atk : amp->c_slow_rel) * (det - amp->env_slow);
    if (amp->env_fast < HX_DENORM_THRESH) amp->env_fast = 0.0f;
    if (amp->env_slow < HX_DENORM_THRESH) amp->env_slow = 0.0f;

    /* Organic cleanup: soft picking lowers dynamic drive smoothly so quiet playing cleans up */
    const float touch_level = fminf(amp->env_fast * 3.8f, 1.0f);
    touch_clean = 1.0f - amp->sm_sag * 0.52f * (1.0f - touch_level);
    /* Pick-transient preservation: the initial attack gets a brief clarity lift */
    const float transient = hx_clampf((amp->env_fast - amp->env_slow) * 2.5f, 0.0f, 0.65f);
    const float lift = 1.0f + amp->sm_sag * 0.35f * transient;
    /* Power-amp B+ rail sag under sustained playing */
    const float sag_target = 1.0f / (1.0f + amp->sm_sag * 1.45f * amp->env_slow * (0.5f + amp->sm_gain));
    amp->sag_gain_state += amp->c_slow_atk * (sag_target - amp->sag_gain_state);
    const float power = amp->sag_gain_state * lift;

    const float gain_curve = 0.35f + 2.65f * amp->sm_gain * amp->sm_gain + 0.65f * amp->sm_gain;
    const float drive = amp->sm_drive_mult * gain_curve * touch_clean * amp->sm_prof_drive;
    const float asym = hx_clampf(amp->sm_asym + amp->sm_prof_asym, -0.45f, 0.45f);

    /* 4. Preamp: capture, built-in stage, or both while one fades into the other */
    hx_amp_model_t *cur = amp->mdl;
    hx_amp_model_t *old = amp->mdl_prev;
    const float t = amp->mdl_xf;
    const int fading = t < 1.0f;
    const int cur_n = hx_is_neural(cur), old_n = fading && hx_is_neural(old);
    const float neural_part = (cur_n ? t : 0.0f) + (old_n ? 1.0f - t : 0.0f);

    for (int ch = 0; ch < n_ch; ++ch) {
      const float x = ch ? sig_r : sig_l;
      float s = 0.0f;
      if (neural_part < 1.0f) {
        s = (1.0f - neural_part) * amp->sm_prof_out * hx_analog_preamp(amp, ch, x, drive, asym);
      }
      if (cur_n) s += t * hx_neural_preamp(cur, ch, x * amp->sm_neural_in, amp->c_dc);
      if (old_n) s += (1.0f - t) * hx_neural_preamp(old, ch, x * amp->sm_neural_in, amp->c_dc);

      /* 3-band tone stack + Presence */
      s = hx_bq_tick(&amp->eq_bass, ch, s);
      s = hx_bq_tick(&amp->eq_mid, ch, s);
      s = hx_bq_tick(&amp->eq_treble, ch, s);
      s = hx_bq_tick(&amp->eq_presence, ch, s);

      /* Power amp: sag + pick punch. A capture already contains its own power-amp saturation. */
      if (neural_part >= 1.0f) {
        s *= power;
      } else {
        const float shaped = hx_soft_clip(&amp->os_power[ch], s, power * amp->sm_output_comp, 1.0f);
        s = shaped + neural_part * (s * power - shaped);
      }
      if (ch) sig_r = s;
      else sig_l = s;
    }
    if (!stereo) sig_r = sig_l;

    if (fading) {
      amp->mdl_xf = t + amp->mdl_xf_step;
      if (amp->mdl_xf >= 1.0f) {
        amp->mdl_xf = 1.0f;
        hx_retire(amp, (hx_node_t *)old);
        amp->mdl_prev = NULL;
      }
    }

    /* 5. Cabinet IR (wet/dry mix and click-free crossfade included) */
    hx_convolver_tick(amp, &sig_l, &sig_r, stereo);

    /* 6. Master volume + speaker-safe soft clip, then the click-free A/B bypass */
    const float master = amp->sm_master * 1.45f;
    const float bw = amp->sm_bypass_wet;
    const float wet_l = hx_soft_clip(&amp->os_master[0], sig_l, master, 1.35f);
    out_l[n] = hx_clampf(hx_sanitize(dry_l * (1.0f - bw) + wet_l * bw), -2.0f, 2.0f);
    if (stereo) {
      const float wet_r = hx_soft_clip(&amp->os_master[1], sig_r, master, 1.35f);
      out_r[n] = hx_clampf(hx_sanitize(dry_r * (1.0f - bw) + wet_r * bw), -2.0f, 2.0f);
    }
  }

  hx_i32_store(&amp->meter_sag_bits, hx_float_bits(20.0f * log10f(fmaxf(amp->sag_gain_state, 0.1f))));
  hx_i32_store(&amp->meter_touch_bits, hx_float_bits(touch_clean));
  hx_flush_retired(amp);
  hx_amp_ftz_leave(fp_prev);
}

void hx_amp_process_mono(hx_hypnoamp_t *amp, const float *in, float *out, uint32_t num_frames) {
  hx_process_internal(amp, in, NULL, out, NULL, num_frames, 0);
}

void hx_amp_process_stereo(hx_hypnoamp_t *amp,
                           const float *in_l, const float *in_r,
                           float *out_l, float *out_r,
                           uint32_t num_frames) {
  hx_process_internal(amp, in_l, in_r, out_l, out_r, num_frames, 1);
}
