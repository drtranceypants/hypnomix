/*
 * HypnoHarmony — Studio Vocal Effects Chain
 *  - Lead Optical Compressor + HPF + Air Shelf
 *  - Harmony Bus Sculptor (Lead Pocket Mid-Tuck, Tone Tilt, Stereo Width, 2x Choir Doubler)
 *  - Warm Stereo Ping-Pong Ducking Delay
 *  - 8-Line Hadamard Modulated FDN Vocal Hall Reverb
 *  - Transparent Output Soft-Clipper
 *
 * 100% lock-free, zero heap allocations.
 */
#ifndef HH_VOCAL_FX_H
#define HH_VOCAL_FX_H

#include <math.h>
#include <stdint.h>
#include <string.h>
#include "hh_pitch_engine.h"
#include "hh_params.h"

/* Buffer sizes hold the longest settings at 192 kHz:
 * delay 600 ms = 115200 samples, chorus 20.4 ms = 3917, FDN longest line 4127*4 = 16508, pre-delay 3456. */
#define HH_DLY_BUF 131072
#define HH_DLY_MASK (HH_DLY_BUF - 1)
#define HH_CHORUS_BUF 8192
#define HH_CHORUS_MASK (HH_CHORUS_BUF - 1)
#define HH_FDN_LINES 8
#define HH_FDN_MAX 32768
#define HH_FDN_MASK (HH_FDN_MAX - 1)
#define HH_PRE_BUF 8192
#define HH_PRE_MASK (HH_PRE_BUF - 1)

/* Flush denormals / tiny values to exact zero (keeps feedback loops cheap on silence) */
static inline float hh_flush(float x) { return (fabsf(x) < 1e-20f) ? 0.0f : x; }

/* Per-sample one-pole coefficients below were tuned at 48 kHz. hh_sr_coef() keeps the time constant (and so
 * the cutoff in Hz) identical at any other rate; at 48 kHz it returns `a` unchanged (bit-identical). */
#define HH_REF_SR 48000.0f
static inline float hh_sr_coef(float a, float sr) {
  return sr == HH_REF_SR ? a : 1.0f - powf(1.0f - a, HH_REF_SR / sr);
}

/* ---- Denormal control for the audio thread ----
 * hh_ftz_enter() turns on flush-to-zero (FZ on arm64, FTZ+DAZ on x86) and returns the old control word;
 * hh_ftz_leave() restores it so the host's own math is untouched. */
#if defined(__aarch64__) && defined(__GNUC__)
typedef unsigned long long hh_fpstate;
static inline hh_fpstate hh_ftz_enter(void) {
  hh_fpstate o; __asm__ __volatile__("mrs %0, fpcr" : "=r"(o));
  __asm__ __volatile__("msr fpcr, %0" : : "r"(o | (1ULL << 24)));
  return o;
}
static inline void hh_ftz_leave(hh_fpstate o) { __asm__ __volatile__("msr fpcr, %0" : : "r"(o)); }
#elif defined(__SSE2__) || defined(__x86_64__)
#include <xmmintrin.h>
typedef unsigned int hh_fpstate;
static inline hh_fpstate hh_ftz_enter(void) { hh_fpstate o = _mm_getcsr(); _mm_setcsr(o | 0x8040u); return o; }
static inline void hh_ftz_leave(hh_fpstate o) { _mm_setcsr(o); }
#else
typedef unsigned int hh_fpstate;
static inline hh_fpstate hh_ftz_enter(void) { return 0; }
static inline void hh_ftz_leave(hh_fpstate o) { (void)o; }
#endif

#define HH_AP_BUF 2048 /* Schroeder allpass lines: 503 samples at 48 kHz, up to ~2012 at 192 kHz */
#define HH_AP_MASK (HH_AP_BUF - 1)

typedef struct {
  float sr;

  /* Lead polish */
  hh_biquad lead_hpf_l, lead_hpf_r;
  hh_biquad lead_air_l, lead_air_r;
  float lead_comp_env;
  float comp_att, comp_rel;      /* precomputed optical comp coefficients */

  /* Per-sample smoothed mix gains (no zipper noise on automation) */
  float sm_coef;
  int   sm_init;
  float sm_lead_g, sm_harm_g, sm_out_gain, sm_rev_mix, sm_rev_harm, sm_dly_mix, sm_grit;
  float grit_dc_xl, grit_dc_yl, grit_dc_xr, grit_dc_yr; /* 25 Hz DC blocker after asymmetric tape sat */
  float grit_lp_l, grit_lp_r;                            /* gentle tape HF warmth filter */
  float grit_prev_ul, grit_prev_ur;                      /* 1st-order ADAA state for Tape Grit */
  int   grit_adaa_init;
  float k_grit_dc, k_grit_lp;
  float last_out_db, out_gain_tgt;
  float rev_tail, rev_tail_rel;  /* peak of what is still circulating in the FDN */

  /* Harmony bus EQ (HPF + 310Hz Mud + 560Hz Boxiness + 2.8kHz Lead Pocket + Tone + Air + Side HPF) */
  hh_biquad harm_hpf_l,  harm_hpf_r;
  hh_biquad harm_mud_l,  harm_mud_r;
  hh_biquad harm_box_l,  harm_box_r;
  hh_biquad harm_tuck_l, harm_tuck_r;
  hh_biquad harm_warm_l, harm_warm_r;
  hh_biquad harm_air_l,  harm_air_r;
  hh_biquad side_hpf;    /* 175Hz M/S Side HPF keeps low-mid synth pad & bass 100% uncluttered! */
  float last_lead_air, last_harm_tuck, last_harm_warmth;
  float lead_duck_env;

  /* 4-Stage Stereo Schroeder Allpass Diffuser (zero-coloration front-to-back depth!) */
  float ap_l[4][HH_AP_BUF], ap_r[4][HH_AP_BUF];
  int   ap_wr[4];
  int   ap_len_l[4], ap_len_r[4]; /* allpass lengths scaled to the real sample rate */
  /* envelope / damping coefficients scaled to the real sample rate (hh_sr_coef) */
  float k_lduck_a, k_lduck_r, k_dduck_a, k_dduck_r, k_dlylp;

  /* 2x Choir Doubler (stereo modulated micro-delay) */
  float ch_buf_l[HH_CHORUS_BUF];
  float ch_buf_r[HH_CHORUS_BUF];
  int   ch_wr;
  float ch_ph1, ch_ph2;

  /* Stereo Ping-Pong Ducking Delay */
  float dly_l[HH_DLY_BUF];
  float dly_r[HH_DLY_BUF];
  int   dly_wr;
  int   dly_a, dly_b, dly_fade;   /* taps (samples; 0 = not set yet) + a->b crossfade left: a moving Delay Time never clicks */
  float dly_lp_l, dly_lp_r;
  float dly_duck_env;

  /* 8-Line Modulated FDN Hall Reverb */
  float fdn[HH_FDN_LINES][HH_FDN_MAX];
  int   fdn_wr[HH_FDN_LINES];
  int   fdn_len[HH_FDN_LINES];
  float fdn_lp[HH_FDN_LINES];
  float fdn_lfo_ph;
  float pre_l[HH_PRE_BUF], pre_r[HH_PRE_BUF];
  int   pre_wr;
} hh_vocal_fx;

static inline void hh_fx_init(hh_vocal_fx *fx, float sr) {
  memset(fx, 0, sizeof *fx);
  fx->sr = (sr >= 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  hh_bq_set_hp(&fx->lead_hpf_l, fx->sr, 75.0f, 0.707f);
  hh_bq_set_hp(&fx->lead_hpf_r, fx->sr, 75.0f, 0.707f);
  hh_bq_set_hishelf(&fx->lead_air_l, fx->sr, 8500.0f, 1.0f);
  hh_bq_set_hishelf(&fx->lead_air_r, fx->sr, 8500.0f, 1.0f);
  hh_bq_set_hp(&fx->harm_hpf_l, fx->sr, 85.0f, 0.707f);  /* was 155 Hz: keeps -Oct body */
  hh_bq_set_hp(&fx->harm_hpf_r, fx->sr, 85.0f, 0.707f);
  hh_bq_set_peak(&fx->harm_mud_l, fx->sr, 310.0f, 0.9f, -2.5f);
  hh_bq_set_peak(&fx->harm_mud_r, fx->sr, 310.0f, 0.9f, -2.5f);
  hh_bq_set_peak(&fx->harm_box_l, fx->sr, 560.0f, 0.95f, -2.2f);
  hh_bq_set_peak(&fx->harm_box_r, fx->sr, 560.0f, 0.95f, -2.2f);
  hh_bq_set_peak(&fx->harm_tuck_l, fx->sr, 2800.0f, 1.1f, -2.5f);
  hh_bq_set_peak(&fx->harm_tuck_r, fx->sr, 2800.0f, 1.1f, -2.5f);
  hh_bq_set_peak(&fx->harm_warm_l, fx->sr, 260.0f, 0.8f, 0.0f);
  hh_bq_set_peak(&fx->harm_warm_r, fx->sr, 260.0f, 0.8f, 0.0f);
  hh_bq_set_hishelf(&fx->harm_air_l, fx->sr, 5200.0f, 0.0f);
  hh_bq_set_hishelf(&fx->harm_air_r, fx->sr, 5200.0f, 0.0f);
  hh_bq_set_hp(&fx->side_hpf, fx->sr, 175.0f, 0.707f);
  fx->last_lead_air = 1.0f;
  fx->last_harm_tuck = 0.5f;
  fx->last_harm_warmth = -0.15f;
  fx->comp_att = 1.0f - expf(-1.0f / (0.012f * fx->sr));
  fx->comp_rel = 1.0f - expf(-1.0f / (0.140f * fx->sr));
  fx->sm_coef = 1.0f - expf(-1.0f / (0.012f * fx->sr));
  fx->sm_init = 0;
  {
    static const int apl[4] = {197, 283, 389, 491}, apr[4] = {211, 307, 409, 503};
    for (int i = 0; i < 4; i++) {
      int a = (int)(apl[i] * fx->sr / HH_REF_SR + 0.5f), b = (int)(apr[i] * fx->sr / HH_REF_SR + 0.5f);
      fx->ap_len_l[i] = a < 8 ? 8 : (a > HH_AP_BUF - 1 ? HH_AP_BUF - 1 : a);
      fx->ap_len_r[i] = b < 8 ? 8 : (b > HH_AP_BUF - 1 ? HH_AP_BUF - 1 : b);
    }
    fx->k_lduck_a = hh_sr_coef(0.008f, fx->sr); fx->k_lduck_r = hh_sr_coef(0.0005f, fx->sr);
    fx->k_dduck_a = hh_sr_coef(0.01f, fx->sr);  fx->k_dduck_r = hh_sr_coef(0.0004f, fx->sr);
    fx->k_dlylp = hh_sr_coef(0.32f, fx->sr);
    fx->k_grit_dc = expf(-2.0f * (float)M_PI * 25.0f / fx->sr);
    fx->k_grit_lp = 1.0f - expf(-2.0f * (float)M_PI * 7200.0f / fx->sr);
  }
  fx->last_out_db = 1e9f;
  fx->rev_tail_rel = expf(-1.0f / (0.25f * fx->sr));

  /* Mutually prime FDN delay lengths scaled to sample rate (lush vocal hall) */
  static const int base_48k[HH_FDN_LINES] = {
    1493, 1777, 2111, 2473, 2857, 3251, 3677, 4127
  };
  float scale = fx->sr / 48000.0f;
  for (int i = 0; i < HH_FDN_LINES; i++) {
    int L = (int)(base_48k[i] * scale);
    if (L < 256) L = 256;
    if (L > HH_FDN_MAX - 64) L = HH_FDN_MAX - 64;
    fx->fdn_len[i] = L;
  }
}

static inline void hh_fx_update_eq(hh_vocal_fx *fx, float lead_air_db, float harm_tuck, float harm_warmth) {
  if (fabsf(lead_air_db - fx->last_lead_air) > 0.05f) {
    fx->last_lead_air = lead_air_db;
    hh_bq_set_hishelf(&fx->lead_air_l, fx->sr, 8500.0f, lead_air_db);
    hh_bq_set_hishelf(&fx->lead_air_r, fx->sr, 8500.0f, lead_air_db);
  }
  if (fabsf(harm_tuck - fx->last_harm_tuck) > 0.01f) {
    fx->last_harm_tuck = harm_tuck;
    float db_mid = -harm_tuck * 5.2f;
    float db_mud = -harm_tuck * 4.5f;
    float db_box = -harm_tuck * 4.0f;
    hh_bq_set_peak(&fx->harm_tuck_l, fx->sr, 2800.0f, 1.0f, db_mid);
    hh_bq_set_peak(&fx->harm_tuck_r, fx->sr, 2800.0f, 1.0f, db_mid);
    hh_bq_set_peak(&fx->harm_mud_l, fx->sr, 310.0f, 0.85f, db_mud);
    hh_bq_set_peak(&fx->harm_mud_r, fx->sr, 310.0f, 0.85f, db_mud);
    hh_bq_set_peak(&fx->harm_box_l, fx->sr, 560.0f, 0.90f, db_box);
    hh_bq_set_peak(&fx->harm_box_r, fx->sr, 560.0f, 0.90f, db_box);
  }
  if (fabsf(harm_warmth - fx->last_harm_warmth) > 0.01f) {
    fx->last_harm_warmth = harm_warmth;
    /* harm_warmth in [-1..+1]: negative = warmer/darker harmonies, positive = airier/brighter */
    hh_bq_set_peak(&fx->harm_warm_l, fx->sr, 260.0f, 0.8f, -harm_warmth * 3.0f);
    hh_bq_set_peak(&fx->harm_warm_r, fx->sr, 260.0f, 0.8f, -harm_warmth * 3.0f);
    hh_bq_set_hishelf(&fx->harm_air_l, fx->sr, 5200.0f, harm_warmth * 4.5f);
    hh_bq_set_hishelf(&fx->harm_air_r, fx->sr, 5200.0f, harm_warmth * 4.5f);
  }
}

static inline float hh_logcosh(float x) {
  /* Overflow-safe log(cosh(x)) for 1st-order ADAA of tanhf(x) */
  float ax = fabsf(x);
  return ax + logf(0.5f * (1.0f + expf(-2.0f * ax)));
}

static inline float hh_soft_clip(float x) {
  /* Linear up to 0.82, smooth saturation to 0.96 ceiling */
  float ax = fabsf(x);
  if (ax <= 0.82f) return x;
  float sign = x >= 0.0f ? 1.0f : -1.0f;
  return sign * (0.82f + 0.14f * tanhf((ax - 0.82f) / 0.14f));
}

static inline void hh_fx_process_sample(
  hh_vocal_fx *fx,
  float lead_l, float lead_r,
  float harm_l, float harm_r,
  const float *p,
  float *out_l, float *out_r
) {
  float sr = fx->sr;

  /* Per-sample parameter smoothing (12 ms). First sample snaps so the dry path starts at full level. */
  float out_db = p[HH_P_OUTPUT_GAIN];
  if (out_db != fx->last_out_db) {
    fx->last_out_db = out_db;
    fx->out_gain_tgt = powf(10.0f, out_db / 20.0f);
  }
  if (!fx->sm_init) {
    fx->sm_init = 1;
    fx->sm_lead_g = p[HH_P_LEAD_LEVEL];
    fx->sm_harm_g = p[HH_P_HARM_LEVEL];
    fx->sm_out_gain = fx->out_gain_tgt;
    fx->sm_rev_mix = p[HH_P_REVERB_MIX];
    fx->sm_rev_harm = p[HH_P_REVERB_HARM_SEND];
    fx->sm_dly_mix = p[HH_P_DELAY_MIX];
    fx->sm_grit = p[HH_P_TAPE_GRIT];
  } else {
    float k = fx->sm_coef;
    fx->sm_lead_g   += (p[HH_P_LEAD_LEVEL] - fx->sm_lead_g) * k;
    fx->sm_harm_g   += (p[HH_P_HARM_LEVEL] - fx->sm_harm_g) * k;
    fx->sm_out_gain += (fx->out_gain_tgt - fx->sm_out_gain) * k;
    fx->sm_rev_mix  += (p[HH_P_REVERB_MIX] - fx->sm_rev_mix) * k;
    fx->sm_rev_harm += (p[HH_P_REVERB_HARM_SEND] - fx->sm_rev_harm) * k;
    fx->sm_dly_mix  += (p[HH_P_DELAY_MIX] - fx->sm_dly_mix) * k;
    fx->sm_grit     += (p[HH_P_TAPE_GRIT] - fx->sm_grit) * k;
  }

  /* 1. Lead Polish (HPF + gentle optical comp + air shelf) */
  float ll = hh_bq_tick(&fx->lead_hpf_l, lead_l);
  float lr = hh_bq_tick(&fx->lead_hpf_r, lead_r);
  float lead_comp_amt = p[HH_P_LEAD_COMP];
  if (lead_comp_amt > 0.001f) {
    float det = fmaxf(fabsf(ll), fabsf(lr));
    fx->lead_comp_env += (det - fx->lead_comp_env) * (det > fx->lead_comp_env ? fx->comp_att : fx->comp_rel);
    fx->lead_comp_env = hh_flush(fx->lead_comp_env);
    float thresh = 0.12f;
    float gr = 1.0f;
    if (fx->lead_comp_env > thresh) {
      float ratio = 1.0f + lead_comp_amt * 3.0f;
      float over = fx->lead_comp_env / thresh;
      gr = powf(over, (1.0f / ratio) - 1.0f);
    }
    float makeup = 1.0f + lead_comp_amt * 0.35f;
    ll *= gr * makeup;
    lr *= gr * makeup;
  }
  ll = hh_bq_tick(&fx->lead_air_l, ll);
  lr = hh_bq_tick(&fx->lead_air_r, lr);

  /* 2. Harmony Bus Sculpting (85Hz HPF + 310Hz Mud + 560Hz Boxiness + Lead Pocket + Allpass Depth) */
  float hl = hh_bq_tick(&fx->harm_hpf_l, harm_l);
  float hr = hh_bq_tick(&fx->harm_hpf_r, harm_r);
  hl = hh_bq_tick(&fx->harm_box_l, hh_bq_tick(&fx->harm_mud_l, hl));
  hr = hh_bq_tick(&fx->harm_box_r, hh_bq_tick(&fx->harm_mud_r, hr));
  hl = hh_bq_tick(&fx->harm_tuck_l, hl);
  hr = hh_bq_tick(&fx->harm_tuck_r, hr);
  hl = hh_bq_tick(&fx->harm_air_l, hh_bq_tick(&fx->harm_warm_l, hl));
  hr = hh_bq_tick(&fx->harm_air_r, hh_bq_tick(&fx->harm_warm_r, hr));

  /* Dynamic Lead-Pocket Ducking: lead snaps in front, harmonies bloom lushly in tails & gaps! */
  float l_det = fmaxf(fabsf(ll), fabsf(lr));
  fx->lead_duck_env += (l_det - fx->lead_duck_env) * (l_det > fx->lead_duck_env ? fx->k_lduck_a : fx->k_lduck_r);
  fx->lead_duck_env = hh_flush(fx->lead_duck_env);
  float pocket_duck = 1.0f / (1.0f + fx->lead_duck_env * p[HH_P_HARM_TUCK] * 3.8f);
  hl *= pocket_duck;
  hr *= pocket_duck;

  /* Subtle 4-Stage Stereo Schroeder Allpass Diffuser (low feedback = ZERO metallic ring!) */
  float dl = hl, dr = hr;
  const float ap_g = 0.28f;
  for (int s = 0; s < 4; s++) {
    int wl = fx->ap_wr[s];
    float zl = fx->ap_l[s][(wl - fx->ap_len_l[s]) & HH_AP_MASK];
    float zr = fx->ap_r[s][(wl - fx->ap_len_r[s]) & HH_AP_MASK];
    float yl = -ap_g * dl + zl;
    float yr = -ap_g * dr + zr;
    fx->ap_l[s][wl] = hh_flush(dl + ap_g * yl);
    fx->ap_r[s][wl] = hh_flush(dr + ap_g * yr);
    fx->ap_wr[s] = (wl + 1) & HH_AP_MASK;
    dl = yl; dr = yr;
  }
  float diff_mix = hh_clampf(p[HH_P_HARM_TUCK] * 0.22f, 0.0f, 0.22f);
  hl = hl * (1.0f - diff_mix) + dl * diff_mix;
  hr = hr * (1.0f - diff_mix) + dr * diff_mix;

  /* Stereo width (Mid/Side) with 175Hz Side HPF so wide harmonies NEVER muddy synth pads or bass! */
  float width = p[HH_P_HARM_WIDTH];
  float mid = 0.5f * (hl + hr);
  float side = hh_bq_tick(&fx->side_hpf, 0.5f * (hl - hr)) * width;
  hl = mid + side;
  hr = mid - side;

  /* 2x Lush Choir Doubler (cross-stereo modulated micro-delay) */
  float choir = p[HH_P_CHOIR_UNISON];
  fx->ch_buf_l[fx->ch_wr] = hh_flush(hl);
  fx->ch_buf_r[fx->ch_wr] = hh_flush(hr);
  if (choir > 0.005f) {
    fx->ch_ph1 += (2.0f * (float)M_PI * 0.68f) / sr;
    fx->ch_ph2 += (2.0f * (float)M_PI * 0.91f) / sr;
    if (fx->ch_ph1 > 6.2831853f) fx->ch_ph1 -= 6.2831853f;
    if (fx->ch_ph2 > 6.2831853f) fx->ch_ph2 -= 6.2831853f;
    float d1 = (11.5f + 3.2f * sinf(fx->ch_ph1)) * 0.001f * sr;
    float d2 = (16.8f + 3.6f * cosf(fx->ch_ph2)) * 0.001f * sr;
    int i1 = ((int)floorf((float)fx->ch_wr - d1)) & HH_CHORUS_MASK;
    int i2 = ((int)floorf((float)fx->ch_wr - d2)) & HH_CHORUS_MASK;
    float f1 = ((float)fx->ch_wr - d1) - floorf((float)fx->ch_wr - d1);
    float f2 = ((float)fx->ch_wr - d2) - floorf((float)fx->ch_wr - d2);
    float cl = fx->ch_buf_r[i1] + (fx->ch_buf_r[(i1 + 1) & HH_CHORUS_MASK] - fx->ch_buf_r[i1]) * f1;
    float cr = fx->ch_buf_l[i2] + (fx->ch_buf_l[(i2 + 1) & HH_CHORUS_MASK] - fx->ch_buf_l[i2]) * f2;
    hl = hl * (1.0f - 0.25f * choir) + cl * (0.55f * choir);
    hr = hr * (1.0f - 0.25f * choir) + cr * (0.55f * choir);
  }
  fx->ch_wr = (fx->ch_wr + 1) & HH_CHORUS_MASK;

  /* Mix Lead + Harmonies */
  float lead_g = fx->sm_lead_g;
  float harm_g = fx->sm_harm_g;
  float dry_l = ll * lead_g + hl * harm_g;
  float dry_r = lr * lead_g + hr * harm_g;

  /* 2b. Optional April Base Tape & Preamp Grit (1st-order ADAA + unity small-signal gain;
   * bypassed at 0% so existing presets are 100% bit-identical) */
  float grit = fx->sm_grit;
  if (grit > 0.001f) {
    float drv = 1.0f + grit * 4.2f;
    float bias = grit * 0.055f;
    float b_off = tanhf(bias * drv);
    float sech = 1.0f / coshf(bias * drv);
    float inv_g = 1.0f / (drv * sech * sech); /* unity small-signal gain: knob changes tone, not volume */
    float ul = (dry_l + bias) * drv;
    float ur = (dry_r + bias) * drv;
    float yl, yr;
    if (!fx->grit_adaa_init) {
      fx->grit_adaa_init = 1;
      yl = tanhf(ul);
      yr = tanhf(ur);
    } else {
      float dul = ul - fx->grit_prev_ul;
      float dur = ur - fx->grit_prev_ur;
      yl = fabsf(dul) > 1e-4f ? (hh_logcosh(ul) - hh_logcosh(fx->grit_prev_ul)) / dul
                              : tanhf(0.5f * (ul + fx->grit_prev_ul));
      yr = fabsf(dur) > 1e-4f ? (hh_logcosh(ur) - hh_logcosh(fx->grit_prev_ur)) / dur
                              : tanhf(0.5f * (ur + fx->grit_prev_ur));
    }
    fx->grit_prev_ul = ul;
    fx->grit_prev_ur = ur;
    float sl = (yl - b_off) * inv_g;
    float sr_ = (yr - b_off) * inv_g;
    /* 25 Hz DC blocker removes asymmetric even-harmonic DC offset */
    float dcl = hh_flush(sl - fx->grit_dc_xl + fx->k_grit_dc * fx->grit_dc_yl);
    float dcr = hh_flush(sr_ - fx->grit_dc_xr + fx->k_grit_dc * fx->grit_dc_yr);
    fx->grit_dc_xl = sl;  fx->grit_dc_yl = dcl;
    fx->grit_dc_xr = sr_; fx->grit_dc_yr = dcr;
    /* Gentle analog tape HF warmth (blended with grit) */
    fx->grit_lp_l = hh_flush(fx->grit_lp_l + (dcl - fx->grit_lp_l) * fx->k_grit_lp);
    fx->grit_lp_r = hh_flush(fx->grit_lp_r + (dcr - fx->grit_lp_r) * fx->k_grit_lp);
    float warm_l = dcl * (1.0f - 0.40f * grit) + fx->grit_lp_l * (0.40f * grit);
    float warm_r = dcr * (1.0f - 0.40f * grit) + fx->grit_lp_r * (0.40f * grit);
    dry_l = dry_l * (1.0f - grit) + warm_l * grit;
    dry_r = dry_r * (1.0f - grit) + warm_r * grit;
  } else {
    fx->grit_dc_xl = fx->grit_dc_yl = fx->grit_dc_xr = fx->grit_dc_yr = 0.0f;
    fx->grit_lp_l = fx->grit_lp_r = 0.0f;
    fx->grit_prev_ul = fx->grit_prev_ur = 0.0f;
    fx->grit_adaa_init = 0;
  }

  /* 3. Warm Stereo Ping-Pong Ducking Delay */
  float dly_mix = fx->sm_dly_mix;
  float dly_out_l = 0.0f, dly_out_r = 0.0f;
  if (dly_mix > 1e-5f || p[HH_P_DELAY_MIX] > 0.001f) {
    float lead_det = fmaxf(fabsf(ll), fabsf(lr));
    fx->dly_duck_env += (lead_det - fx->dly_duck_env) * (lead_det > fx->dly_duck_env ? fx->k_dduck_a : fx->k_dduck_r);
    fx->dly_duck_env = hh_flush(fx->dly_duck_env);
    float duck = 1.0f / (1.0f + fx->dly_duck_env * p[HH_P_DELAY_DUCK] * 14.0f);

    int d_samp = (int)(p[HH_P_DELAY_MS] * 0.001f * sr);
    if (d_samp < 64) d_samp = 64;
    if (d_samp > HH_DLY_BUF - 64) d_samp = HH_DLY_BUF - 64;
    int xf = (int)(0.050f * sr);          /* 50 ms crossfade from the old tap to the new one */
    if (xf < 1) xf = 1;
    if (fx->dly_a == 0) fx->dly_a = fx->dly_b = d_samp;
    if (fx->dly_fade == 0 && d_samp != fx->dly_a) { fx->dly_b = d_samp; fx->dly_fade = xf; }
    /* dotted/offset right tap (3/4) for lush stereo */
    float rl = fx->dly_l[(fx->dly_wr - fx->dly_a) & HH_DLY_MASK];
    float rr = fx->dly_r[(fx->dly_wr - (fx->dly_a * 3) / 4) & HH_DLY_MASK];
    if (fx->dly_fade > 0) {
      float g = 1.0f - (float)fx->dly_fade / (float)xf;
      rl += (fx->dly_l[(fx->dly_wr - fx->dly_b) & HH_DLY_MASK] - rl) * g;
      rr += (fx->dly_r[(fx->dly_wr - (fx->dly_b * 3) / 4) & HH_DLY_MASK] - rr) * g;
      if (--fx->dly_fade == 0) fx->dly_a = fx->dly_b;
    }
    /* Warm tape low-pass in feedback loop (~3.8 kHz) */
    fx->dly_lp_l = hh_flush(fx->dly_lp_l + (rl - fx->dly_lp_l) * fx->k_dlylp);
    fx->dly_lp_r = hh_flush(fx->dly_lp_r + (rr - fx->dly_lp_r) * fx->k_dlylp);
    float fb = p[HH_P_DELAY_FB];
    /* Ping-pong cross-feed */
    fx->dly_l[fx->dly_wr] = hh_flush(dry_l * 0.6f + fx->dly_lp_r * fb);
    fx->dly_r[fx->dly_wr] = hh_flush(dry_r * 0.6f + fx->dly_lp_l * fb);
    fx->dly_wr = (fx->dly_wr + 1) & HH_DLY_MASK;
    dly_out_l = fx->dly_lp_l * duck;
    dly_out_r = fx->dly_lp_r * duck;
  } else {
    /* Mix has faded fully out: drain the line one slot per sample so turning the delay
     * back on never replays stale echoes. */
    fx->dly_l[fx->dly_wr] = 0.0f;
    fx->dly_r[fx->dly_wr] = 0.0f;
    fx->dly_wr = (fx->dly_wr + 1) & HH_DLY_MASK;
    fx->dly_lp_l = 0.0f;
    fx->dly_lp_r = 0.0f;
  }

  /* 4. 8-Line Hadamard Modulated FDN Vocal Hall Reverb */
  float rev_mix = fx->sm_rev_mix;
  float rev_harm = fx->sm_rev_harm;
  float rev_out_l = 0.0f, rev_out_r = 0.0f;
  if (rev_mix > 1e-5f || rev_harm > 1e-5f || fx->rev_tail > 1e-7f) {
    /* Pre-delay ~18ms so vocal consonants stay crisp */
    int pre_s = (int)(0.018f * sr);
    if (pre_s > HH_PRE_BUF - 64) pre_s = HH_PRE_BUF - 64;
    float in_rl = ll * lead_g * rev_mix + hl * harm_g * fmaxf(rev_mix, rev_harm);
    float in_rr = lr * lead_g * rev_mix + hr * harm_g * fmaxf(rev_mix, rev_harm);
    fx->pre_l[fx->pre_wr] = hh_flush(in_rl);
    fx->pre_r[fx->pre_wr] = hh_flush(in_rr);
    float pd_l = fx->pre_l[(fx->pre_wr - pre_s) & HH_PRE_MASK];
    float pd_r = fx->pre_r[(fx->pre_wr - pre_s) & HH_PRE_MASK];
    fx->pre_wr = (fx->pre_wr + 1) & HH_PRE_MASK;

    fx->fdn_lfo_ph += (2.0f * (float)M_PI * 0.42f) / sr;
    if (fx->fdn_lfo_ph > 6.2831853f) fx->fdn_lfo_ph -= 6.2831853f;
    float mod = sinf(fx->fdn_lfo_ph) * 6.0f;

    float v[HH_FDN_LINES];
    float size = p[HH_P_REVERB_SIZE];
    float decay = 0.58f + size * 0.34f; /* 0.58..0.92 */
    float damp = 0.28f + (1.0f - size) * 0.25f;

    for (int i = 0; i < HH_FDN_LINES; i++) {
      float f_len = (float)fx->fdn_len[i] * (0.55f + 0.45f * size) + ((i & 1) ? mod : -mod);
      if (f_len < 128.0f) f_len = 128.0f;
      if (f_len > (float)(HH_FDN_MAX - 16)) f_len = (float)(HH_FDN_MAX - 16);
      float rd = (float)fx->fdn_wr[i] - f_len;
      int i0 = ((int)floorf(rd)) & HH_FDN_MASK;
      int i1 = (i0 + 1) & HH_FDN_MASK;
      float frac = rd - floorf(rd);
      float s = fx->fdn[i][i0] + (fx->fdn[i][i1] - fx->fdn[i][i0]) * frac;
      fx->fdn_lp[i] = hh_flush(fx->fdn_lp[i] + (s - fx->fdn_lp[i]) * (1.0f - damp));
      v[i] = fx->fdn_lp[i];
    }

    /* Fast Walsh-Hadamard orthogonal mixing (1/sqrt(8) = 0.353553) */
    float a0 = v[0]+v[1], a1 = v[0]-v[1], a2 = v[2]+v[3], a3 = v[2]-v[3];
    float a4 = v[4]+v[5], a5 = v[4]-v[5], a6 = v[6]+v[7], a7 = v[6]-v[7];
    float b0 = a0+a2, b1 = a1+a3, b2 = a0-a2, b3 = a1-a3;
    float b4 = a4+a6, b5 = a5+a7, b6 = a4-a6, b7 = a5-a7;
    float h[8] = {
      (b0+b4)*0.353553f, (b1+b5)*0.353553f, (b2+b6)*0.353553f, (b3+b7)*0.353553f,
      (b0-b4)*0.353553f, (b1-b5)*0.353553f, (b2-b6)*0.353553f, (b3-b7)*0.353553f
    };

    float wpk = 0.0f;
    for (int i = 0; i < HH_FDN_LINES; i++) {
      float inj = ((i & 1) ? pd_r : pd_l) * 0.28f;
      float w = hh_flush(h[i] * decay + inj);
      fx->fdn[i][fx->fdn_wr[i]] = w;
      fx->fdn_wr[i] = (fx->fdn_wr[i] + 1) & HH_FDN_MASK;
      float aw = fabsf(w);
      if (aw > wpk) wpk = aw;
    }
    /* Track what is still circulating (plus pre-delay input) so the tail rings out fully
     * after the mix is turned down, and processing stops only once it is truly silent. */
    float pin = fmaxf(fabsf(in_rl), fabsf(in_rr));
    if (pin > wpk) wpk = pin;
    fx->rev_tail = hh_flush(fmaxf(wpk, fx->rev_tail * fx->rev_tail_rel));

    rev_out_l = (v[0] + v[2] + v[4] + v[6]) * 0.30f;
    rev_out_r = (v[1] + v[3] + v[5] + v[7]) * 0.30f;
  } else {
    /* Reverb fully silent: drain lines and pre-delay one slot per sample (O(1), no memset spike) */
    for (int i = 0; i < HH_FDN_LINES; i++) {
      fx->fdn[i][fx->fdn_wr[i]] = 0.0f;
      fx->fdn_wr[i] = (fx->fdn_wr[i] + 1) & HH_FDN_MASK;
      fx->fdn_lp[i] = 0.0f;
    }
    fx->pre_l[fx->pre_wr] = 0.0f;
    fx->pre_r[fx->pre_wr] = 0.0f;
    fx->pre_wr = (fx->pre_wr + 1) & HH_PRE_MASK;
  }

  float out_gain = fx->sm_out_gain;
  float fl = (dry_l + dly_out_l * dly_mix + rev_out_l) * out_gain;
  float fr = (dry_r + dly_out_r * dly_mix + rev_out_r) * out_gain;

  *out_l = hh_soft_clip(fl);
  *out_r = hh_soft_clip(fr);
}

#endif /* HH_VOCAL_FX_H */
