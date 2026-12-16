#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <assert.h>
#include "hb_synth_core.h"

static int is_finite_buf(const float *b, int n) {
  int i;
  for (i = 0; i < n; i++) if (!isfinite(b[i]) || fabsf(b[i]) > 4.f) return 0;
  return 1;
}
static float rms_buf(const float *b, int n) {
  double s = 0.0; int i;
  for (i = 0; i < n; i++) s += (double)b[i] * (double)b[i];
  return (float)sqrt(s / (double)n);
}

int main(void) {
  hb_synth *s = (hb_synth *)calloc(1, sizeof(hb_synth));
  float l[512], r[512];
  assert(s != NULL);
  hb_synth_init(s, 48000.f);

  /* 1. P0 #1: reset_dsp MUST preserve all parameters */
  s->p[HB_P_FLT_CUTOFF] = 1234.f;
  hb_synth_reset_dsp(s);
  assert(fabsf(s->p[HB_P_FLT_CUTOFF] - 1234.f) < 0.01f);

  /* 2. P0 #6: Lock-free SPSC GUI queue round-trip */
  hb_gui_msg gm = {HB_MSG_PARAM, HB_P_FLT_CUTOFF, 0, 0, 2345.f, 0.f, 0.f};
  assert(hb_spsc_push(&s->gui_q, gm) == 1);
  hb_synth_process(s, l, r, 64, 140.f, 0.0, 1);
  assert(fabsf(s->p[HB_P_FLT_CUTOFF] - 2345.f) < 0.01f);

  /* 3. P0 #9: Standard MIDI pitch wheel bends +/-2 st, NOT +/-48 st */
  hb_synth_init(s, 48000.f);
  s->p[HB_P_MPE_PROFILE] = 3.f; /* Standard MIDI */
  uint8_t on_std[3] = {0x90, 48, 120};
  uint8_t pb_max[3] = {0xE0, 0x7F, 0x7F};
  hb_midi_event(s, on_std, 3);
  hb_midi_event(s, pb_max, 3);
  {
    float g, sl, pr;
    hb_shape_mpe(s, &s->voices[0], &g, &sl, &pr);
    assert(fabsf(g - 2.f) < 0.05f);
  }

  /* 4. P1 #7: Exact TPT 2nd-order APF Disperser group delay check at 380Hz, Q=2, N=16 (~53.6 ms!) */
  {
    float sr = 48000.f, f0 = 380.f, q = 2.f;
    float g = tanf(HB_PI * f0 / sr), k = 1.f / q;
    hb_tpt_apf ap[16];
    memset(ap, 0, sizeof ap);
    /* Send a 380Hz Hann-windowed burst and measure peak envelope delay! */
    int N = 6000, i, st, peak_in = 0, peak_out = 0;
    float max_in = 0.f, max_out = 0.f;
    for (i = 0; i < N; i++) {
      float x = (i < 1024) ? (0.5f - 0.5f * cosf(HB_TAU * (float)i / 1024.f)) * sinf(HB_TAU * f0 * (float)i / sr) : 0.f;
      if (fabsf(x) > max_in) { max_in = fabsf(x); peak_in = i; }
      float y = x;
      for (st = 0; st < 16; st++) y = hb_tpt_apf_step(&ap[st], y, g, k);
      if (fabsf(y) > max_out) { max_out = fabsf(y); peak_out = i; }
    }
    float delay_ms = (float)(peak_out - peak_in) * 1000.f / sr;
    float expected_ms = 16.f * (2.f * q / (HB_PI * f0)) * 1000.f; /* 53.61 ms */
    printf("Disperser group delay at 380Hz Q=2 N=16: measured=%.2f ms, formula=%.2f ms\n", delay_ms, expected_ms);
    assert(fabsf(delay_ms - expected_ms) < 4.5f);
  }

  /* 5. P1 #8: Formant filter MUST react to cutoff/LFO & all 8 filter types stay finite */
  hb_synth_init(s, 48000.f);
  {
    uint8_t on_mpe[3] = {0x91, 36, 120};
    hb_midi_event(s, on_mpe, 3);
    int ft;
    for (ft = 0; ft < 8; ft++) {
      s->p[HB_P_FLT_TYPE] = (float)ft;
      s->p[HB_P_DISPERSER_AMT] = 0.6f;
      s->p[HB_P_OTT_DEPTH] = 0.7f;
      s->p[HB_P_COLOUR_WET] = 0.4f;
      hb_synth_process(s, l, r, 512, 140.f, (double)ft * 0.25, 1);
      assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));
    }
  }

  /* 6. P3 Auto-Mode Conductor deterministic section check */
  hb_synth_init(s, 48000.f);
  s->p[HB_P_AUTO_ON] = 1.f;
  s->p[HB_P_AUTO_VIBE] = 3.f; /* Tearout War */
  hb_synth_process(s, l, r, 512, 150.f, 64.0, 1); /* Phrase 2 -> Drop A */
  assert(s->drums.cond_section == 2);
  assert(is_finite_buf(l, 512) && rms_buf(l, 512) > 0.05f);

  /* 7. HypnoComb Engine (Stack x4, Width x20, Stretch +105.4Hz) + HypnoComb 145 Drums */
  hb_synth_init(s, 48000.f);
  s->p[HB_P_OSC1_WT] = 0.f; s->p[HB_P_OSC1_POS] = 1.f; /* raw sawtooth */
  s->p[HB_P_HC_MIX] = 1.f;
  s->p[HB_P_HC_STACK] = 2.f; /* x4 */
  s->p[HB_P_HC_STRETCH] = 105.4f;
  s->p[HB_P_HC_DELAY] = 3.8f;
  s->p[HB_P_HC_PHASE] = 0.45f;
  s->p[HB_P_HC_WIDTH] = 20.f;
  s->p[HB_P_HC_FB] = 0.82f;
  s->p[HB_P_HC_RATE] = 4.56f;
  s->p[HB_P_DRUM_PLAY] = 1.f;
  s->p[HB_P_DRUM_GENRE] = 16.f; /* HypnoComb 145 */
  hb_note_on(s, 1, 32, 0.95f, 400); /* G#1 */
  for (int b = 0; b < 8; b++) {
    hb_synth_process(s, l, r, 512, 145.f, (double)b * 0.25, 1);
    assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));
  }
  assert(rms_buf(l, 512) > 0.05f);

  /* 8. Macros 1..4 wiring (Brightness, Motion, Space, Character) */
  {
    float l_def[512], r_def[512];
    hb_synth_init(s, 48000.f);
    s->p[HB_P_FLT_CUTOFF] = 600.f; s->p_sm[HB_P_FLT_CUTOFF] = 600.f;
    s->p[HB_P_OSC1_POS] = 0.30f;   s->p_sm[HB_P_OSC1_POS] = 0.30f;
    s->p[HB_P_LFO1_TO_CUTOFF] = 0.f; s->p_sm[HB_P_LFO1_TO_CUTOFF] = 0.f;
    s->p[HB_P_LFO1_TO_WTPOS]  = 0.f; s->p_sm[HB_P_LFO1_TO_WTPOS]  = 0.f;
    s->p[HB_P_DIM_MIX] = 0.f;      s->p_sm[HB_P_DIM_MIX] = 0.f;
    s->p[HB_P_COLOUR_WET] = 0.f;   s->p_sm[HB_P_COLOUR_WET] = 0.f;
    s->p[HB_P_DIST_DRIVE] = 0.1f;  s->p_sm[HB_P_DIST_DRIVE] = 0.1f;
    s->p[HB_P_DISPERSER_AMT] = 0.f;s->p_sm[HB_P_DISPERSER_AMT] = 0.f;
    s->p[HB_P_HC_MIX] = 0.f;       s->p_sm[HB_P_HC_MIX] = 0.f;
    hb_note_on(s, 1, 48, 0.9f, 501);
    hb_synth_process(s, l_def, r_def, 512, 140.f, 0.0, 1);
    float base_fc = s->voices[0].c_fc;
    float base_wt = s->voices[0].c_wtpos;
    assert(is_finite_buf(l_def, 512) && is_finite_buf(r_def, 512));

    /* Macro 1 (Brightness) */
    s->p[HB_P_MACRO1] = 1.0f; s->p_sm[HB_P_MACRO1] = 1.0f;
    hb_synth_process(s, l, r, 512, 140.f, 0.25, 1);
    assert(s->voices[0].c_fc > base_fc * 2.5f);
    assert(s->voices[0].c_wtpos > base_wt + 0.15f);
    assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));

    /* Macro 2 (Motion) */
    s->p[HB_P_MACRO1] = hb_param_table[HB_P_MACRO1].def; s->p_sm[HB_P_MACRO1] = s->p[HB_P_MACRO1];
    s->p[HB_P_MACRO2] = 1.0f; s->p_sm[HB_P_MACRO2] = 1.0f;
    hb_synth_process(s, l, r, 512, 140.f, 0.50, 1);
    assert(s->ctl.m2_lfo_mod > 0.30f && s->ctl.m2_rate_mul > 1.2f);
    assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));

    /* Macro 3 (Space) */
    s->p[HB_P_MACRO2] = hb_param_table[HB_P_MACRO2].def; s->p_sm[HB_P_MACRO2] = s->p[HB_P_MACRO2];
    s->p[HB_P_MACRO3] = 1.0f; s->p_sm[HB_P_MACRO3] = 1.0f;
    hb_synth_process(s, l, r, 512, 140.f, 0.75, 1);
    assert(s->ctl.dim_mix > 0.40f && s->ctl.col_wet > 0.35f);
    assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));

    /* Macro 4 (Character) */
    s->p[HB_P_MACRO3] = hb_param_table[HB_P_MACRO3].def; s->p_sm[HB_P_MACRO3] = s->p[HB_P_MACRO3];
    s->p[HB_P_MACRO4] = 1.0f; s->p_sm[HB_P_MACRO4] = 1.0f;
    hb_synth_process(s, l, r, 512, 140.f, 1.00, 1);
    assert(s->ctl.dist_drive > 0.40f && s->ctl.disp_stages_f > 4.0f && s->ctl.hc_mix > 0.20f);
    assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));
  }

  /* 9. 5D MPE Gesture Test (Strike, Glide, Slide, Press, Lift on Seaboard/Push 3) */
  {
    hb_synth_init(s, 48000.f);
    s->p[HB_P_MPE_PROFILE] = 2.f; /* Seaboard 5D */
    s->p[HB_P_GLIDE_RANGE] = 48.f;
    s->p[HB_P_PRESS_TO_CUTOFF] = 0.7f;
    s->p[HB_P_PRESS_TO_WARP] = 0.6f;
    s->p[HB_P_SLIDE_TO_WTPOS] = 0.8f;
    s->p[HB_P_LFO1_TO_CUTOFF] = 0.f; s->p_sm[HB_P_LFO1_TO_CUTOFF] = 0.f;
    s->p[HB_P_LFO1_TO_WTPOS]  = 0.f; s->p_sm[HB_P_LFO1_TO_WTPOS]  = 0.f;
    s->p[HB_P_LFO1_TO_WARP]   = 0.f; s->p_sm[HB_P_LFO1_TO_WARP]   = 0.f;
    uint8_t on_5d[3] = {0x91, 48, 115}; /* Strike on ch 1 */
    hb_midi_event(s, on_5d, 3);
    hb_synth_process(s, l, r, 512, 140.f, 0.0, 1);
    float f0 = s->voices[0].c_f1;
    float fc0 = s->voices[0].c_fc;
    float wt0 = s->voices[0].c_wtpos;
    float wp0 = s->voices[0].c_warp;

    /* Apply Glide (+12st), Slide (CC74=120), Press (AT=118) */
    uint8_t glide_ev[3] = {0xE1, 0x00, 0x50}; /* +12st at 48st range */
    uint8_t slide_ev[3] = {0xB1, 74, 120};
    uint8_t press_ev[2] = {0xD1, 118};
    hb_midi_event(s, glide_ev, 3);
    hb_midi_event(s, slide_ev, 3);
    hb_midi_event(s, press_ev, 2);
    for (int b = 0; b < 4; b++) {
      hb_synth_process(s, l, r, 512, 140.f, 0.25 + b * 0.1, 1);
      assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));
    }
    assert(s->voices[0].c_f1 > f0 * 1.4f);
    assert(s->voices[0].c_fc > fc0 * 1.8f);
    assert(s->voices[0].c_wtpos > wt0 + 0.2f);
    assert(s->voices[0].c_warp > wp0 + 0.25f);
    assert(rms_buf(l, 512) > 0.02f);

    /* Lift (Note Off with release velocity) */
    uint8_t lift_ev[3] = {0x81, 48, 110};
    hb_midi_event(s, lift_ev, 3);
    assert(s->voices[0].releasing == 1 && s->voices[0].lift > 0.8f);
    hb_synth_process(s, l, r, 512, 140.f, 0.8, 1);
    assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));
  }

  /* 10. Dubstep Mode Core: all 7 subgenre modes, 10 MSEG curves, 6 Filter 2 types, Feel Lock, Bode Shift, Riddim Room, MIDI Auto-Express, Push 3 CC */
  {
    int dm, ft2, mseg;
    /* Feel Lock guarantee: Straight never emits triplet rates (1.5/3.0/6.0), Triplet only emits triplet rates */
    for (int step = 0; step <= 20; step++) {
      float u = (float)step / 20.f;
      float r_str = hb_feel_rate(0, u);
      assert(r_str == 0.25f || r_str == 0.5f || r_str == 1.f || r_str == 2.f || r_str == 4.f || r_str == 8.f);
      float r_trp = hb_feel_rate(1, u);
      assert(r_trp == 0.75f || r_trp == 1.5f || r_trp == 3.f || r_trp == 6.f);
    }

    /* All 10 MSEG curves stay in [0, 1.05] and finite */
    for (mseg = 0; mseg < 10; mseg++) {
      for (int k = 0; k < 64; k++) {
        float mv = hb_mseg_eval(mseg, 1, (float)k / 64.f);
        assert(isfinite(mv) && mv >= -0.01f && mv <= 1.05f);
      }
    }

    /* All 7 Dubstep modes + all 6 Post-Dist Filter 2 types + Warp 7/8 */
    for (dm = 1; dm <= 7; dm++) {
      hb_synth_init(s, 48000.f);
      s->p[HB_P_DUB_MODE] = (float)dm;
      s->p[HB_P_MIDI_AUTO] = 1.f;
      s->p[HB_P_MPE_PROFILE] = 3.f; /* plain Standard MIDI (no MPE) */
      s->p[HB_P_OSC1_WARP_MODE] = (dm & 1) ? 7.f : 8.f;
      s->p[HB_P_OSC1_WARP_AMT] = 0.65f;
      s->p[HB_P_MACRO5] = 0.65f;
      s->p[HB_P_MACRO6] = 0.72f;
      s->p[HB_P_MACRO7] = 0.45f;
      s->p[HB_P_MACRO8] = 0.78f;
      memcpy(s->p_sm, s->p, sizeof s->p);
      uint8_t on_plain[3] = {0x90, 38, 118}; /* D2 plain MIDI */
      hb_midi_event(s, on_plain, 3);
      for (int b = 0; b < 6; b++) {
        hb_synth_process(s, l, r, 512, 140.f, (double)b * 0.25, 1);
        assert(is_finite_buf(l, 512) && is_finite_buf(r, 512));
      }
      assert(rms_buf(l, 512) > 0.03f);
      /* Verify MIDI Auto-Express moved slide dynamically from 0.5 default */
      assert(fabsf(s->voices[0].c_sl - 0.5f) > 0.02f);
    }

    for (ft2 = 1; ft2 <= 6; ft2++) {
      hb_synth_init(s, 48000.f);
      s->p[HB_P_FLT2_TYPE] = (float)ft2;
      s->p[HB_P_FLT2_CUTOFF] = 900.f;
      s->p[HB_P_FLT2_RES] = 0.7f;
      s->p[HB_P_MB_DIST] = 0.6f;
      s->p[HB_P_YOI_CRUSH] = 0.45f;
      s->p[HB_P_FREQ_SHIFT] = 65.f;
      s->p[HB_P_RIDDIM_ROOM] = 0.55f;
      s->p[HB_P_SUB_DRIVE] = 0.5f;
      memcpy(s->p_sm, s->p, sizeof s->p);
      hb_note_on(s, 1, 36, 0.95f, 700 + ft2);
      hb_synth_process(s, l, r, 512, 142.f, 0.25, 1);
      assert(is_finite_buf(l, 512) && is_finite_buf(r, 512) && rms_buf(l, 512) > 0.03f);
    }

    /* Push 3 Hardware Encoder CC 20..27 -> Macros 1..8 */
    hb_synth_init(s, 48000.f);
    uint8_t cc_m1[3] = {0xB0, 20, 127};
    uint8_t cc_m5[3] = {0xB0, 22, 102};
    uint8_t cc_m7[3] = {0xB0, 25, 96};
    hb_midi_event(s, cc_m1, 3);
    hb_midi_event(s, cc_m5, 3);
    hb_midi_event(s, cc_m7, 3);
    assert(s->p[HB_P_MACRO1] > 0.99f);
    assert(fabsf(s->p[HB_P_MACRO5] - (102.f / 127.f)) < 0.01f);
    assert(fabsf(s->p[HB_P_MACRO7] - (96.f / 127.f)) < 0.01f);

    /* Dubstep Mode full-chain block-size invariance (512 vs 1-sample blocks <= -120 dBFS) */
    {
      float aL[4096], aR[4096], bL[4096], bR[4096];
      hb_synth *sa = (hb_synth *)calloc(1, sizeof(hb_synth));
      hb_synth *sb = (hb_synth *)calloc(1, sizeof(hb_synth));
      assert(sa && sb);
      for (int which = 0; which < 2; which++) {
        hb_synth *t = which ? sb : sa;
        hb_synth_init(t, 48000.f);
        t->p[HB_P_DUB_MODE] = 3.f; t->p[HB_P_DUB_MSEG] = 3.f; t->p[HB_P_MIDI_AUTO] = 1.f;
        t->p[HB_P_FLT2_TYPE] = 1.f; t->p[HB_P_MB_DIST] = 0.7f; t->p[HB_P_YOI_CRUSH] = 0.45f;
        t->p[HB_P_FREQ_SHIFT] = 85.f; t->p[HB_P_RIDDIM_ROOM] = 0.6f; t->p[HB_P_SUB_DRIVE] = 0.5f;
        t->p[HB_P_MACRO5] = 0.72f; t->p[HB_P_MACRO6] = 0.78f; t->p[HB_P_MACRO7] = 0.55f; t->p[HB_P_MACRO8] = 0.80f;
        memcpy(t->p_sm, t->p, sizeof t->p);
        uint8_t on[3] = {0x90, 36, 120};
        hb_midi_event(t, on, 3);
      }
      for (int p = 0; p < 4096; p += 512)
        hb_synth_process(sa, aL + p, aR + p, 512, 145.f, (double)p * 145.0 / 60.0 / 48000.0, 1);
      for (int p = 0; p < 4096; p++)
        hb_synth_process(sb, bL + p, bR + p, 1, 145.f, (double)p * 145.0 / 60.0 / 48000.0, 1);
      double pk = 0.0;
      for (int p = 0; p < 4096; p++) {
        double e1 = fabs((double)aL[p] - (double)bL[p]);
        double e2 = fabs((double)aR[p] - (double)bR[p]);
        if (e1 > pk) pk = e1;
        if (e2 > pk) pk = e2;
      }
      printf("Dubstep Mode full-chain block-size invariance (512 vs 1): peak diff = %.2e\n", pk);
      assert(pk < 1e-6);
      free(sa); free(sb);
    }
  }

  free(s);
  printf("ALL HYPNOBASS v2 DSP TESTS PASSED!\n");
  return 0;
}
