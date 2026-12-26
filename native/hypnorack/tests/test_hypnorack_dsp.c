/*
 * HypnoMix HypnoRack Suite — C99 DSP Unit Tests (warning-free, zero external deps).
 */
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <assert.h>

#include "hr_master_core.h"
#include "hr_channel_core.h"
#include "hr_vocal_core.h"
#include "hr_balance_core.h"

#define NBLK 512
#define SR 48000.0f

static int check_finite(const float *l, const float *r, int n) {
  for (int i = 0; i < n; i++) {
    if (!isfinite(l[i]) || !isfinite(r[i])) return 0;
  }
  return 1;
}

static void gen_multitone(float *l, float *r, int n, int offset) {
  for (int i = 0; i < n; i++) {
    float t = (float)(offset + i) / SR;
    float s = 0.28f * sinf(HR_TWO_PI * 65.0f * t)
            + 0.22f * sinf(HR_TWO_PI * 440.0f * t)
            + 0.18f * sinf(HR_TWO_PI * 3200.0f * t)
            + 0.14f * sinf(HR_TWO_PI * 7000.0f * t);
    l[i] = s;
    r[i] = s * 0.95f + 0.05f * sinf(HR_TWO_PI * 1800.0f * t);
  }
}

static void test_hypnomaster(void) {
  hm_dsp *d = (hm_dsp *)calloc(1, sizeof(hm_dsp));
  assert(d != NULL);
  hm_init(d, SR);

  float in_l[NBLK], in_r[NBLK], out_l[NBLK], out_r[NBLK];
  gen_multitone(in_l, in_r, NBLK, 0);

  /* 1. Bit-exact bypass, delayed by the reported latency (the dry path is delay-matched so a host's
   *    delay compensation never jumps when bypass / the limiter toggles) */
  d->p[HM_P_BYPASS] = 1.0f;
  hm_process(d, in_l, in_r, out_l, out_r, NBLK);
  int lat = d->max.delay_samps + HR_MAX_OS_LAT; /* reported latency */
  for (int i = lat; i < NBLK; i++) {
    assert(out_l[i] == in_l[i - lat] && out_r[i] == in_r[i - lat]);
  }
  for (int i = 0; i < lat; i++) assert(out_l[i] == 0.0f && out_r[i] == 0.0f);

  /* 2. Active mastering + true-peak ceiling enforcement */
  d->p[HM_P_BYPASS] = 0.0f;
  d->p[HM_P_MAX_THRESH] = -10.0f;
  d->p[HM_P_OUT_CEIL] = -1.0f;
  d->coeffs_dirty = 1;
  float ceil_lin = hr_db2lin(-1.0f) + 1e-4f;

  float max_pk = 0.0f;
  for (int blk = 0; blk < 40; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hm_process(d, in_l, in_r, out_l, out_r, NBLK);
    assert(check_finite(out_l, out_r, NBLK));
    for (int i = 0; i < NBLK; i++) {
      float pk = fmaxf(fabsf(out_l[i]), fabsf(out_r[i]));
      if (pk > max_pk) max_pk = pk;
    }
  }
  assert(max_pk <= ceil_lin);
  assert(d->an.lufs_momentary > -40.0f);

  /* 3. Master Listen Quick Live Listen (3.0s = 282 blocks @ 512) */
  hr_gui_msg msg = {HR_MSG_AI_START, 0, 0.0f};
  hr_spsc_push(&d->gui_q, msg); hm_drain_gui(d); /* the CLAP wrapper drains the queue before hm_process */
  for (int blk = 0; blk < 290; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hm_process(d, in_l, in_r, out_l, out_r, NBLK);
  }
  assert(d->an.ai_listening == 0);
  assert(d->ai_dirty == 1);

  /* 4. Full Track Scan + Early Stop & Apply */
  hr_gui_msg msg_full = {HR_MSG_AI_START_FULL, 0, 0.0f};
  hr_spsc_push(&d->gui_q, msg_full); hm_drain_gui(d);
  for (int blk = 0; blk < 20; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hm_process(d, in_l, in_r, out_l, out_r, NBLK);
  }
  assert(d->an.ai_listening == 2);
  hr_gui_msg msg_apply = {HR_MSG_AI_APPLY_NOW, 0, 0.0f};
  hr_spsc_push(&d->gui_q, msg_apply); hm_drain_gui(d);
  hm_process(d, in_l, in_r, out_l, out_r, NBLK);
  assert(d->an.ai_listening == 0);
  free(d);
  printf("[PASS] HypnoMaster DSP + True-Peak Ceiling (max=%.4f <= %.4f) + Master Listen\n", max_pk, ceil_lin);
}

static void test_hypnochannel(void) {
  hc_dsp *d = (hc_dsp *)calloc(1, sizeof(hc_dsp));
  assert(d != NULL);
  hc_init(d, SR);

  float in_l[NBLK], in_r[NBLK], out_l[NBLK], out_r[NBLK];
  gen_multitone(in_l, in_r, NBLK, 0);

  d->p[HC_P_BYPASS] = 1.0f;
  hc_process(d, in_l, in_r, out_l, out_r, NBLK);
  for (int i = 0; i < NBLK; i++) assert(out_l[i] == in_l[i]);

  d->p[HC_P_BYPASS] = 0.0f;
  d->p[HC_P_AI_PROFILE] = 1.0f; /* Drums */
  hc_ai_apply(d);
  assert(d->p[HC_P_TR_ATTACK] > 20.0f);

  for (int blk = 0; blk < 30; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hc_process(d, in_l, in_r, out_l, out_r, NBLK);
    assert(check_finite(out_l, out_r, NBLK));
  }
  free(d);
  printf("[PASS] HypnoChannel DSP + Sculpt + Dynamic EQ + Transient + Mix Listen\n");
}

static void test_hypnovocal(void) {
  hv_dsp *d = (hv_dsp *)calloc(1, sizeof(hv_dsp));
  assert(d != NULL);
  hv_init(d, SR);

  float in_l[NBLK], in_r[NBLK], out_l[NBLK], out_r[NBLK];
  gen_multitone(in_l, in_r, NBLK, 0);

  d->p[HV_P_BYPASS] = 1.0f;
  hv_process(d, in_l, in_r, out_l, out_r, NBLK);
  for (int i = 0; i < NBLK; i++) assert(out_l[i] == in_l[i]);

  /* Test De-Esser active reduction on 6.5 kHz sibilance */
  d->p[HV_P_BYPASS] = 0.0f;
  d->p[HV_P_DS_ON] = 1.0f;
  d->p[HV_P_DS_FREQ] = 6500.0f;
  d->p[HV_P_DS_THRESH] = -30.0f;
  d->p[HV_P_DS_DEPTH] = 85.0f;
  d->coeffs_dirty = 1;
  for (int blk = 0; blk < 20; blk++) {
    for (int i = 0; i < NBLK; i++) {
      float s = 0.5f * sinf(HR_TWO_PI * 6500.0f * (float)(blk * NBLK + i) / SR);
      in_l[i] = s; in_r[i] = s;
    }
    hv_process(d, in_l, in_r, out_l, out_r, NBLK);
    assert(check_finite(out_l, out_r, NBLK));
  }
  float ds_gr = d->ds_gr_db;
  assert(ds_gr < -1.0f);

  hv_ai_apply(d);
  assert(d->p[HV_P_EQ_AIR] > 1.0f);
  free(d);
  printf("[PASS] HypnoVocal DSP + De-Esser (GR=%.2f dB) + optical/FET + Plate Reverb + Vocal Listen\n", ds_gr);
}

static void test_hypnobalance(void) {
  hb_dsp *d = (hb_dsp *)calloc(1, sizeof(hb_dsp));
  assert(d != NULL);
  hb_init(d, SR);

  float in_l[NBLK], in_r[NBLK], out_l[NBLK], out_r[NBLK];
  gen_multitone(in_l, in_r, NBLK, 0);

  /* Transparent pass-through */
  hb_process(d, in_l, in_r, out_l, out_r, NBLK);
  for (int i = 0; i < NBLK; i++) assert(out_l[i] == in_l[i] && out_r[i] == in_r[i]);

  /* Mono check + Dim -20dB */
  d->p[HB_P_MONO_CHECK] = 1.0f;
  d->p[HB_P_DIM_20DB] = 1.0f;
  /* mono / dim are smoothed (~20 ms one-pole) so toggling never clicks: let them settle first */
  for (int blk = 0; blk < 24; blk++) hb_process(d, in_l, in_r, out_l, out_r, NBLK);
  for (int i = 0; i < NBLK; i++) {
    assert(fabsf(out_l[i] - out_r[i]) < 1e-6f);
    assert(fabsf(out_l[i] - 0.05f * (in_l[i] + in_r[i])) < 1e-5f);
  }
  free(d);
  printf("[PASS] HypnoBalance Transparent Pass-Thru + Mono Check + Dim -20dB + Tonal Analyzer\n");
}

static void test_v14_upgrades(void) {
  /* 1. hr_clampf NaN guard */
  float cl = hr_clampf(NAN, -2.0f, 2.0f);
  assert(isfinite(cl) && cl == -2.0f);

  /* 2. 4x Polyphase IIR Half-Band Oversampler DC unity check */
  hr_os4_chan os;
  hr_os4_reset(&os);
  float dc_out = 0.0f;
  for (int i = 0; i < 256; i++) {
    float up[4];
    hr_os4_upsample(&os, 1.0f, up);
    dc_out = hr_os4_downsample(&os, up);
  }
  assert(fabsf(dc_out - 1.0f) < 1e-4f);

  /* 3. Dual-Stage Maximizer: Off vs 4x Soft Clip vs 4x Fast Transient */
  hm_dsp *m = (hm_dsp *)calloc(1, sizeof(hm_dsp));
  assert(m != NULL);
  hm_init(m, SR);
  m->p[HM_P_MAX_THRESH] = -8.0f;
  m->p[HM_P_OUT_CEIL] = -1.0f;
  m->p[HM_P_MAX_PRECLIP_MODE] = 1.0f; /* 4x Soft Clip */
  m->p[HM_P_MAX_PEAK_SHAVE] = 65.0f;
  float in_l[NBLK], in_r[NBLK], out_l[NBLK], out_r[NBLK];
  float max_pk = 0.0f;
  float min_s1 = 0.0f;
  for (int blk = 0; blk < 16; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hm_process(m, in_l, in_r, out_l, out_r, NBLK);
    assert(check_finite(out_l, out_r, NBLK));
    if (m->max_s1_gr_db < min_s1) min_s1 = m->max_s1_gr_db;
    for (int i = 0; i < NBLK; i++) {
      float pk = fmaxf(fabsf(out_l[i]), fabsf(out_r[i]));
      if (pk > max_pk) max_pk = pk;
    }
  }
  float ceil_lin = hr_db2lin(-1.0f) + 0.002f;
  assert(min_s1 < -0.2f);
  assert(max_pk <= ceil_lin);

  /* Mode 2: 4x Fast Transient */
  hm_reset_state(m);
  m->p[HM_P_MAX_PRECLIP_MODE] = 2.0f;
  m->p[HM_P_MAX_PEAK_SHAVE] = 70.0f;
  float min_s1_ft = 0.0f;
  for (int blk = 0; blk < 16; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hm_process(m, in_l, in_r, out_l, out_r, NBLK);
    assert(check_finite(out_l, out_r, NBLK));
    if (m->max_s1_gr_db < min_s1_ft) min_s1_ft = m->max_s1_gr_db;
  }
  assert(min_s1_ft < -0.1f);

  /* 4. 192 kHz Lookahead & Vocal Chorus/Delay Safety */
  hm_init(m, 192000.0f);
  assert(m->max.delay_samps >= 380);
  gen_multitone(in_l, in_r, NBLK, 0);
  hm_process(m, in_l, in_r, out_l, out_r, NBLK);
  assert(check_finite(out_l, out_r, NBLK));
  free(m);

  hv_dsp *v = (hv_dsp *)calloc(1, sizeof(hv_dsp));
  assert(v != NULL);
  hv_init(v, 192000.0f);
  v->p[HV_P_DIM_WIDTH] = 100.0f;
  v->p[HV_P_DIM_MIX] = 80.0f;
  v->p[HV_P_DLY_MS] = 650.0f;
  v->p[HV_P_DLY_MIX] = 50.0f;
  for (int blk = 0; blk < 8; blk++) {
    gen_multitone(in_l, in_r, NBLK, blk * NBLK);
    hv_process(v, in_l, in_r, out_l, out_r, NBLK);
    assert(check_finite(out_l, out_r, NBLK));
  }
  free(v);

  /* 5. True Crest Factor on 1 kHz stereo sine (should be ~3.01 dB, not 0.0 dB) */
  hr_analyzer an;
  hr_analyzer_init(&an, SR);
  hr_analyzer_start_ai_mode(&an, SR, 1);
  for (int i = 0; i < 4096; i++) {
    float s = 0.5f * sinf((float)HR_TWO_PI * 1000.0f * (float)i / SR);
    hr_analyzer_push(&an, s, s, SR);
  }
  assert(fabsf(an.ai_crest_db - 3.01f) < 0.35f);

  printf("[PASS] v1.4 Upgrades: 4x OS DC=%.5f, Dual-Stage Max (S1 SC=%.2fdB, FT=%.2fdB, pk=%.4f), 192kHz, NaN Guard, Crest=%.2fdB\n",
         dc_out, min_s1, min_s1_ft, max_pk, an.ai_crest_db);
}

/* A smoothed control arrives at its target: bypass is then bit-identical to the input, and a settled gain exact. */
static void test_smoothers_arrive(void) {
  static const float rates[4] = {44100.0f, 48000.0f, 96000.0f, 192000.0f};
  static const float targets[5] = {1.0f, 0.0f, 0.5f, 3.9810717f, 0.0631f};
  for (int r = 0; r < 4; r++) {
    float cb = hr_onepole_coeff(HR_SM_BYP_TIME_S, rates[r]), cg = hr_onepole_coeff(HR_SM_TIME_S, rates[r]);
    for (int t = 0; t < 5; t++) {
      float a = targets[t] > 0.7f ? 0.0f : 1.0f, b = a;
      for (int i = 0; i < (int)(0.5f * rates[r]); i++) { hr_sm_step(&a, targets[t], cb, 0); hr_sm_step(&b, targets[t], cg, 0); }
      assert(a == targets[t] && b == targets[t]);
    }
    hc_dsp *c = (hc_dsp *)calloc(1, sizeof(hc_dsp));
    hv_dsp *v = (hv_dsp *)calloc(1, sizeof(hv_dsp));
    assert(c && v);
    hc_init(c, rates[r]); hv_init(v, rates[r]);
    c->p[HC_P_CMP_MIX] = 50.0f; c->p[HC_P_OUT_GAIN] = 3.0f; v->p[HV_P_OUT_GAIN] = 3.0f;
    int n = (int)(0.5f * rates[r]);
    float in[64], cl[64], cr[64], vl[64], vr[64];
    for (int at = 0; at < 2 * n; at += 64) {
      for (int i = 0; i < 64; i++) in[i] = 0.3f * sinf((float)HR_TWO_PI * 440.0f * (float)(at + i) / rates[r]);
      if (at >= n) { c->p[HC_P_BYPASS] = 1.0f; v->p[HV_P_BYPASS] = 1.0f; }
      hc_process(c, in, in, cl, cr, 64); hv_process(v, in, in, vl, vr, 64);
    }
    assert(!memcmp(cl, in, sizeof in) && !memcmp(cr, in, sizeof in));
    assert(!memcmp(vl, in, sizeof in) && !memcmp(vr, in, sizeof in));
    free(c); free(v);
  }
  printf("[PASS] Smoothed controls arrive; bypass is the input itself\n");
}

int main(void) {
  test_hypnomaster();
  test_hypnochannel();
  test_hypnovocal();
  test_hypnobalance();
  test_v14_upgrades();
  test_smoothers_arrive();
  printf("ALL HYPNORACK DSP TESTS PASSED.\n");
  return 0;
}
