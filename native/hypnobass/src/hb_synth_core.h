/*
 * HypnoBass v2 — Flagship MPE Dubstep Super-Synth + 8-Lane Drums + Transition Engine
 * + Deterministic Auto-Mode Conductor + Narrow DJ Mode FX Strip.
 * Pure C99/C11, zero heap allocations in process(), lock-free SPSC GUI queue.
 */
#ifndef HB_SYNTH_CORE_H
#define HB_SYNTH_CORE_H

#include "../../common/hx_compat.h"
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "hb_params_gen.h"
#include "../../the-hypnotizer-daw/src/hx_hypnotizer_core.h"
#include "hb_antialias.h"

#define HB_PI  3.14159265358979323846f
#define HB_TAU 6.28318530717958647692f
#define HB_MAX_VOICES 16
#define HB_WT_SIZE 512
#define HB_WT_MIPS 8
#define HB_WT_BANKS 16
#define HB_COMB_MAX 2048
#define HB_APF_STAGES 16
#define HB_HC_MAX_STACK 4
#define HB_HC_MAX_POLES 24
#define HB_HC_BUF 2048
#define HB_SPSC_CAP 256
#define HB_CTRL_BLOCK 16

/* NaN-safe: NaN clamps to lo instead of passing through to the DSP or the host */
static inline float hb_clampf(float x, float lo, float hi) { return x != x ? lo : (x < lo ? lo : (x > hi ? hi : x)); }
static inline float hb_lerp(float a, float b, float t) { return a + (b - a) * t; }
static inline float hb_midi_hz(float note) { return 440.f * powf(2.f, (note - 69.f) / 12.f); }
static inline float hb_fast_tanh(float x) {
  float x2 = x * x;
  if (x > 3.f) return 1.f;
  if (x < -3.f) return -1.f;
  return x * (27.f + x2) / (27.f + 9.f * x2);
}

/* ---- Lock-Free SPSC GUI -> Audio Message Ring ---- */
enum { HB_MSG_PARAM = 1, HB_MSG_NOTE_ON = 2, HB_MSG_NOTE_OFF = 3, HB_MSG_MPE = 4, HB_MSG_PANIC = 5 };
typedef struct {
  int type;
  int a, b, c;
  float f1, f2, f3;
} hb_gui_msg;

typedef struct {
  hb_gui_msg buf[HB_SPSC_CAP];
  uint32_t head;
  uint32_t tail;
} hb_spsc_queue;

static inline int hb_spsc_push(hb_spsc_queue *q, hb_gui_msg m) {
  uint32_t h = __atomic_load_n(&q->head, __ATOMIC_RELAXED);
  uint32_t next = (h + 1u) & (HB_SPSC_CAP - 1u);
  if (next == __atomic_load_n(&q->tail, __ATOMIC_ACQUIRE)) return 0;
  q->buf[h] = m;
  __atomic_store_n(&q->head, next, __ATOMIC_RELEASE);
  return 1;
}
static inline int hb_spsc_pop(hb_spsc_queue *q, hb_gui_msg *out) {
  uint32_t t = __atomic_load_n(&q->tail, __ATOMIC_RELAXED);
  if (t == __atomic_load_n(&q->head, __ATOMIC_ACQUIRE)) return 0;
  *out = q->buf[t];
  __atomic_store_n(&q->tail, (t + 1u) & (HB_SPSC_CAP - 1u), __ATOMIC_RELEASE);
  return 1;
}

/* ---- TPT SVF & 2nd-order All-Pass ---- */
static inline void hb_svf_step(float x, float g, float k, float *ic1, float *ic2, float *lp, float *bp, float *hp) {
  float a1 = 1.f / (1.f + g * (g + k));
  float a2 = g * a1;
  float a3 = g * a2;
  float v3 = x - *ic2;
  float v1 = a1 * (*ic1) + a2 * v3;
  float v2 = *ic2 + a2 * (*ic1) + a3 * v3;
  *ic1 = 2.f * v1 - *ic1;
  *ic2 = 2.f * v2 - *ic2;
  *lp = v2; *bp = v1; *hp = x - k * v1 - v2;
}

/* Exact TPT 2nd-order All-Pass (Disperser): flat magnitude +/-0.01 dB, peak delay = 2*Q/(pi*f0) */
typedef struct { float ic1, ic2; } hb_tpt_apf;
static inline float hb_tpt_apf_step(hb_tpt_apf *st, float x, float g, float k) {
  float lp, bp, hp;
  hb_svf_step(x, g, k, &st->ic1, &st->ic2, &lp, &bp, &hp);
  return x - 2.f * k * bp;
}

/* ---- Per-voice state (compact: comb buffers live in a separate pool) ---- */
typedef struct {
  int active, releasing;
  int channel, key, note_id;
  uint32_t age;
  float cur_note; /* portamento pitch */
  float steal_fade; /* 1->0 micro-fade on steal */
  float note_beats; /* deterministic held duration in beats (for MIDI Auto-Express) */
  /* 5D MPE raw + smoothed */
  float strike, lift;
  float glide_t, glide_s;
  float slide_t, slide_s;
  float press_t, press_s;
  float press_hold_ms;
  int has_mpe_slide, has_mpe_press;
  /* Oscillators */
  float osc1_ph[7];
  float osc2_ph, osc2_prev1, osc2_prev2;
  float sub_ph;
  float lfo_ph;
  /* Envelopes */
  float amp_env;
  int amp_stage;
  float flt_env;
  float pitch_env;
  /* Filter states */
  float lad[2][4];       /* 4-pole Transistor/Diode Ladder */
  float scream_hp[2];    /* Scream feedback HP */
  float svf_ic1[2], svf_ic2[2];
  float svf2_ic1[2], svf2_ic2[2];
  float fmt_ic1[5][2], fmt_ic2[5][2]; /* 5-band Formant */
  /* tanf() warp cache for the Formant / Double Notch filters: c_fc and c_sl only move at control rate,
   * so the per-sample tanf calls are recomputed only when they change (bit-identical output). */
  float k_fmt_fc, k_fmt_sl, k_fmt_sr, k_fmt_g[5];
  float k_n2_fc, k_n2_sr, k_n2_g;
  float comb_lp[2];
  int comb_w;
  /* Values held for one control block */
  int ctl_ok; /* 0 until computed for the current note */
  float c_f1, c_fsub, c_f2, c_wtpos, c_warp, c_fc, c_g, c_k, c_lfo, c_sl;
  int c_mip, c_o2mip;
} hb_voice;

/* ---- 8-Lane Procedural Drum & Bar-Quantized Transition Engine ---- */
typedef struct {
  int last_step;
  float kick_env, kick_ph, kick_p1, kick_p2;
  float snare_env, snare_ph, snare_fm_ph, snare_nz_env, snare_bp1, snare_bp2;
  float clap_env, clap_t;
  float hat_env, ohat_env, hat_ph[6], hat_hp;
  float perc_env, perc_ph;
  float crash_env;
  float tom_env, tom_ph;
  float sidechain_env;
  /* Bar-Quantized Riser v2 */
  int riser_state; /* 0=idle, 1=armed, 2=running */
  double riser_start_beat, riser_len_beats;
  float riser_u;
  int riser_last_roll;
  float riser_shep_ph[6];
  float riser_bp_ic1[2], riser_bp_ic2[2];
  float subdrop_env, subdrop_ph;
  /* Deterministic Conductor */
  int cond_section; /* 0=Intro,1=Build,2=DropA,3=SwitchUp,4=Breakdown */
  float cond_energy;
  uint32_t rng;
} hb_drum_engine;

typedef struct {
  float buf[HB_HC_MAX_STACK][2][HB_HC_BUF];
  int w[HB_HC_MAX_STACK];
  float fb_st[HB_HC_MAX_STACK][2];
  hb_tpt_apf ap[HB_HC_MAX_STACK][2][HB_HC_MAX_POLES];
  /* 4-stage Olli Niemitalo 2nd-order Hilbert quadrature all-pass pair for linear Hz STRETCH */
  float h_ax1[2][4], h_ax2[2][4], h_ay1[2][4], h_ay2[2][4];
  float h_bx1[2][4], h_bx2[2][4], h_by1[2][4], h_by2[2][4];
  float h_z1[2];
  float shift_ph;
  float rate_ph;
} hb_hypnocomb;

/* Settings held for one HB_CTRL_BLOCK. The control grid runs on the sample count,
 * not on the host's block boundaries, so the output does not depend on block size. */
typedef struct {
  int left; /* samples left in the current control block */
  int wt_bank, uni_n, warp_m, osc2_w, flt_t, lfo_sh, lfo_sync, dist_m, sub_dir, sub_lock, active_div;
  int dub_mode, dub_feel, dub_mseg, flt2_t, midi_auto;
  int q_slot, q_init;
  float q_rate_div; /* beat-quantized Feel-Locked LFO rate (cycles/beat) */
  float lfo2_val;   /* secondary counter-motion LFO 2 (0..1) */
  float disp_g, disp_k, disp_stages_f, disp_frac;
  int disp_n0, disp_n1;
  float col_d[8];
  float porta_coeff, flt_env_dec, p_env_dec, sm_mpe, sm_pb;
  /* Macro 1..8 derived control-block modulation (0 at default macro values) */
  float m1_cut_oct, m1_wt_shift;
  float m2_lfo_mod, m2_rate_mul;
  float dist_drive, col_wet, dim_mix, hc_mix;
  float flt2_fc, flt2_res, flt2_vowel;
  float mb_dist, yoi_crush, freq_shift_hz, riddim_room, sub_drive, ott_depth;
} hb_ctl;

#define HB_ROOM_MAX 2048

/* ---- Main HypnoBass v2 DSP Instance ---- */
typedef struct {
  float sr;
  float p[HB_NUM_PARAMS];
  float p_sm[HB_NUM_PARAMS]; /* smoothed continuous params */
  hb_spsc_queue gui_q;
  uint32_t voice_counter;
  int last_played_key;
  /* Per-channel MPE pre-note buffers + separate Master Pitch Bend */
  float master_pb;
  float ch_pb[16], ch_slide[16], ch_press[16];
  int rpn_msb[16], rpn_lsb[16];
  hb_voice voices[HB_MAX_VOICES];
  float comb_pool[HB_MAX_VOICES][2][HB_COMB_MAX];
  /* Band-limited mip-mapped wavetables: 16 banks x 2 morph frames x 8 octave mips x 512 samples */
  /* immutable lookup tables shared by every instance in the process (built once, read-only on the audio thread) */
  const float (*wt)[2][HB_WT_MIPS][HB_WT_SIZE];
  hb_ctl ctl;
  const hb_o2_tables *o2;
  hb_dist dist;
  /* Bus FX states */
  float dc_x[2], dc_y[2]; /* 5Hz DC blocker after distortion */
  hx_bq sub_hp1, sub_hp2; /* 100Hz LR4 HP on mid-bass when Sub Direct is ON */
  hx_bq sub_drv_lp;       /* 180Hz LP after Sub Warm Drive */
  /* Multiband Distortion 180Hz LR4 crossover + Yoi SR-crush state */
  hx_bq mb_lo1, mb_lo2, mb_hi1, mb_hi2;
  hx_bq yoi_lp;  /* 7.2 kHz anti-imaging vocal polish after Yoi SR crush */
  hx_bq fizz_lp; /* 10.5 kHz pre-OTT anti-fizz LP (kills 12-24kHz digital static!) */
  float yoi_hold[2];
  float yoi_acc;
  /* Master Bus Soft-Knee Zero-Latency True-Peak Limiter + 22Hz Output DC Blocker + 15.5kHz Anti-Aliasing Polish */
  hx_bq out_aa_lp;
  float lim_env;
  float k_lim_atk, k_lim_rel;
  float out_dc_x[2], out_dc_y[2];
  /* Post-Distortion Filter 2 state (Vowel Talkbox / Peak Growl / Comb / Notch / Acid HP) */
  float f2_ic1[3][2], f2_ic2[3][2];
  /* Filter 2 tanf() warp cache, keyed on everything the warps depend on (control-rate inputs) */
  float k_f2_fc, k_f2_vow, k_f2_sr; int k_f2_t; float k_f2_g[3];
  float f2_comb[2][HB_COMB_MAX];
  float f2_comb_lp[2];
  int f2_comb_w;
  /* Standalone Bode/Hilbert Linear Frequency Shifter state */
  float fs_ax1[2][4], fs_ax2[2][4], fs_ay1[2][4], fs_ay2[2][4];
  float fs_bx1[2][4], fs_bx2[2][4], fs_by1[2][4], fs_by2[2][4];
  float fs_z1[2];
  float fs_ph;
  /* Riddim Metallic Early-Reflection Chamber (4-line short Hadamard FDN) */
  hx_bq room_hp;
  float room_buf[4][HB_ROOM_MAX];
  int room_w[4], room_len[4];
  float room_lp[4];
  hb_tpt_apf disp[2][HB_APF_STAGES];
  /* Phase-coherent 3-band LR4 OTT crossover tree */
  hx_bq ott_hi1, ott_hi2;   /* 2500 Hz HP -> HI */
  hx_bq ott_lm1, ott_lm2;   /* 2500 Hz LP -> LO+MID */
  hx_bq ott_lo1, ott_lo2;   /* 88.3 Hz LP on (LO+MID) -> LOW */
  hx_bq ott_md1, ott_md2;   /* 88.3 Hz HP on (LO+MID) -> MID */
  hx_bq ott_ap1, ott_ap2;   /* 88.3 Hz AP (LP+HP) phase-align on HI */
  float ott_env_db[3];
  float ott_gain_sm[3];
  float k_comb_lp, k_col_lp, k_ott_sm, k_dc_r, k_room_lp; /* per-sample coefficients scaled to the real rate (hx_sr_coef) */
  /* Fractional-delay 8-voice Colour Bass Resonator */
  float col_buf[8][2][2048];
  float col_lp[8][2];
  int col_w[8];
  /* Mono-safe modulated Dimension Expander */
  float dim_buf[2][4096];
  int dim_w;
  float dim_lfo;
  hx_bq dim_hp;
  /* HypnoComb (Stacked All-Pass-in-Comb Phaser + Hilbert Stretch) */
  hb_hypnocomb hc;
  /* Drums + Transition + Conductor */
  hb_drum_engine drums;
  /* Narrow DJ Mode FX Strip */
  hx_hypnotizer dj;
  /* Telemetry */
  float scope[128];
  int scope_w;
  float peak_l, peak_r;
  float live_wobble; /* 0..1 current wobble LFO value for UI visualizer */
  uint32_t rng;
} hb_synth;

static inline float hb_randf(uint32_t *s) {
  *s = (*s) * 1664525u + 1013904223u;
  return ((float)((*s) >> 8) * (1.f / 8388608.f)) - 1.f;
}

/* ---- Build 16 Clean-Named Band-Limited Mip-Mapped Wavetable Banks ---- */
static inline void hb_build_wavetables_into(float (*wt)[2][HB_WT_MIPS][HB_WT_SIZE]) {
  /* Mip octave cutoffs: mip 0 = up to 128 harmonics (low bass), mip 7 = up to 2 harmonics (C8) */
  static const int max_h[HB_WT_MIPS] = {128, 64, 32, 16, 8, 4, 2, 1};
  int b, f, m, i, h;
  for (b = 0; b < HB_WT_BANKS; b++) {
    for (f = 0; f < 2; f++) {
      for (m = 0; m < HB_WT_MIPS; m++) {
        int H = max_h[m];
        float mx = 0.001f;
        for (i = 0; i < HB_WT_SIZE; i++) {
          float w = HB_TAU * (float)i / (float)HB_WT_SIZE;
          float sum = 0.f;
          for (h = 1; h <= H; h++) {
            float amp = 0.f;
            float fh = (float)h;
            switch (b) {
              case 0: /* Basic Morph: Sine -> Saw */
                amp = (f == 0) ? (h == 1 ? 1.f : 0.f) : (1.f / fh); break;
              case 1: /* Vocal Formant */
                amp = (f == 0) ? (expf(-0.18f * (fh - 3.f) * (fh - 3.f)) + 0.5f * (h == 1))
                               : (expf(-0.10f * (fh - 7.f) * (fh - 7.f)) + 0.6f * expf(-0.08f * (fh - 13.f) * (fh - 13.f)) + 0.4f * (h == 1));
                break;
              case 2: /* Metal Cluster */
                amp = ((h == 1 || h == 4 || h == 9 || h == 13 || (f && (h == 17 || h == 23))) ? 1.f / sqrtf(fh) : 0.06f / fh); break;
              case 3: /* Digital Fold */
                amp = ((h & 1) ? (sinf(fh * (f ? 1.7f : 0.9f)) / sqrtf(fh)) : 0.15f / fh); break;
              case 4: /* Square Four */
                amp = (h & 1) ? (1.f / fh) : ((f && (h % 4 == 2)) ? 0.55f / fh : 0.f); break;
              case 5: /* Vowel AEIOU */
                amp = (f == 0) ? (0.6f * (h == 1) + expf(-0.15f * (fh - 4.f) * (fh - 4.f)))
                               : (0.4f * (h == 1) + expf(-0.09f * (fh - 10.f) * (fh - 10.f))); break;
              case 6: /* Acid Saw -> Pulse */
                amp = (f == 0) ? (1.f / fh) : (sinf(HB_PI * fh * 0.24f) / fh); break;
              case 7: /* Reese Wall */
                amp = (1.f / powf(fh, f ? 0.72f : 0.92f)) * ((h & 1) ? 1.f : 0.75f); break;
              case 8: /* Supersaw */
                amp = 1.f / powf(fh, f ? 0.85f : 1.0f); break;
              case 9: /* Glass FM */
                amp = (h == 1 ? 1.f : (h == 3 || h == 7 || (f && (h == 11 || h == 15)) ? 0.75f / sqrtf(fh) : 0.f)); break;
              case 10: /* Chainsaw */
                amp = ((h & 1) ? 1.f : -0.8f) / powf(fh, f ? 0.65f : 0.85f); break;
              case 11: /* Open Comb */
                amp = (h & 1) ? ((((h >> 1) & 1) ? -1.f : 1.f) / powf(fh, 0.85f)) : 0.f; break;
              case 12: /* Pulse Width */
                amp = sinf(HB_PI * fh * (f ? 0.14f : 0.35f)) / fh; break;
              case 13: /* Organ Draw */
                amp = (h == 1 || h == 2 || h == 3 || h == 4 || (f && (h == 6 || h == 8))) ? 0.8f : 0.f; break;
              case 14: /* Sub Harmonic */
                amp = (h <= (f ? 5 : 3)) ? (1.f / (fh * fh)) : 0.f; break;
              default: /* Prism Noise */
                amp = cosf(fh * (f ? 2.3f : 1.1f)) / powf(fh, 0.8f); break;
            }
            if (amp != 0.f) {
              /* Lanczos sigma factor to suppress Gibbs ringing */
              float sig = (H > 1) ? sinf(HB_PI * fh / (float)(H + 1)) / (HB_PI * fh / (float)(H + 1)) : 1.f;
              sum += amp * sig * sinf(fh * w);
            }
          }
          wt[b][f][m][i] = sum;
          if (fabsf(sum) > mx) mx = fabsf(sum);
        }
        for (i = 0; i < HB_WT_SIZE; i++) wt[b][f][m][i] /= mx;
      }
    }
  }
}


/* ---- Process-wide shared tables (P2-6): built ONCE per process, then read-only ----
 * Building the 16 wavetable banks + antialias tables took ~38 ms per instance (AU open,
 * project load). They never change, so every instance now points at one copy. */
static float hb_shared_wt[HB_WT_BANKS][2][HB_WT_MIPS][HB_WT_SIZE];
static hb_o2_tables hb_shared_o2;
static inline void hb_build_shared_tables(void) {
  hb_build_wavetables_into(hb_shared_wt);
  hb_o2_build(&hb_shared_o2);
}
#if defined(__APPLE__) || defined(__unix__) || defined(__linux__)
#include <pthread.h>
static pthread_once_t hb_tables_once = PTHREAD_ONCE_INIT;
static inline void hb_tables_ensure(void) { pthread_once(&hb_tables_once, hb_build_shared_tables); }
#else
static volatile long hb_tables_state; /* 0 = unbuilt, 1 = building, 2 = ready */
static inline void hb_tables_ensure(void) {
  long expect = 0;
  if (__atomic_load_n(&hb_tables_state, __ATOMIC_ACQUIRE) == 2) return;
  if (__atomic_compare_exchange_n(&hb_tables_state, &expect, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
    hb_build_shared_tables();
    __atomic_store_n(&hb_tables_state, 2, __ATOMIC_RELEASE);
  } else {
    while (__atomic_load_n(&hb_tables_state, __ATOMIC_ACQUIRE) != 2) { /* another thread is building */ }
  }
}
#endif

/* Reset ONLY audio/voice/delay buffers — NEVER wipes parameters (fixes P0 defect #1!) */
static inline void hb_synth_reset_dsp(hb_synth *s) {
  int i;
  memset(s->voices, 0, sizeof(s->voices));
  memset(s->comb_pool, 0, sizeof(s->comb_pool));
  memset(s->disp, 0, sizeof(s->disp));
  memset(s->col_buf, 0, sizeof(s->col_buf));
  memset(s->col_lp, 0, sizeof(s->col_lp));
  memset(s->col_w, 0, sizeof(s->col_w));
  memset(s->dim_buf, 0, sizeof(s->dim_buf));
  memset(s->dc_x, 0, sizeof(s->dc_x));
  memset(s->dc_y, 0, sizeof(s->dc_y));
  memset(&s->dist, 0, sizeof(s->dist));
  memset(&s->ctl, 0, sizeof(s->ctl));
  memset(&s->hc, 0, sizeof(s->hc));
  memset(&s->drums, 0, sizeof(s->drums));
  memset(s->yoi_hold, 0, sizeof(s->yoi_hold));
  s->yoi_acc = 0.f;
  s->lim_env = 0.f;
  s->k_lim_atk = 1.f - expf(-1.f / (0.0003f * s->sr));
  s->k_lim_rel = 1.f - expf(-1.f / (0.040f * s->sr));
  s->out_dc_x[0] = s->out_dc_x[1] = 0.f;
  s->out_dc_y[0] = s->out_dc_y[1] = 0.f;
  memset(s->f2_ic1, 0, sizeof(s->f2_ic1));
  memset(s->f2_ic2, 0, sizeof(s->f2_ic2));
  memset(s->f2_comb, 0, sizeof(s->f2_comb));
  memset(s->f2_comb_lp, 0, sizeof(s->f2_comb_lp));
  s->f2_comb_w = 0;
  memset(s->fs_ax1, 0, sizeof(s->fs_ax1)); memset(s->fs_ax2, 0, sizeof(s->fs_ax2));
  memset(s->fs_ay1, 0, sizeof(s->fs_ay1)); memset(s->fs_ay2, 0, sizeof(s->fs_ay2));
  memset(s->fs_bx1, 0, sizeof(s->fs_bx1)); memset(s->fs_bx2, 0, sizeof(s->fs_bx2));
  memset(s->fs_by1, 0, sizeof(s->fs_by1)); memset(s->fs_by2, 0, sizeof(s->fs_by2));
  memset(s->fs_z1, 0, sizeof(s->fs_z1)); s->fs_ph = 0.f;
  memset(s->room_buf, 0, sizeof(s->room_buf));
  memset(s->room_w, 0, sizeof(s->room_w));
  memset(s->room_lp, 0, sizeof(s->room_lp));
  {
    /* Prime-spaced metallic early reflections (9.3, 12.7, 16.1, 20.4 ms) scaled to sample rate */
    static const float r_ms[4] = {9.3f, 12.7f, 16.1f, 20.4f};
    for (i = 0; i < 4; i++) {
      int len = (int)(r_ms[i] * 0.001f * s->sr);
      if (len < 16) len = 16;
      if (len >= HB_ROOM_MAX) len = HB_ROOM_MAX - 1;
      s->room_len[i] = len;
    }
  }
  s->drums.rng = 0xC0FFEE42u;
  s->drums.last_step = -1;
  s->drums.riser_last_roll = -1;
  s->drums.cond_section = 2; /* Drop A default */
  s->drums.cond_energy = 0.75f;
  for (i = 0; i < 3; i++) { s->ott_env_db[i] = -60.f; s->ott_gain_sm[i] = 1.f; }
  /* fixed per-sample coefficients were tuned at 48 kHz: keep their time constants / cutoffs at any rate */
  s->k_comb_lp = hx_sr_coef(0.65f, s->sr); s->k_col_lp = hx_sr_coef(0.72f, s->sr);
  s->k_ott_sm = hx_sr_coef(0.02f, s->sr);  s->k_dc_r = hx_sr_pole(0.9993f, s->sr);
  s->k_room_lp = hx_sr_coef(0.55f, s->sr);
  for (i = 0; i < HB_NUM_PARAMS; i++) s->p_sm[i] = s->p[i];
  /* Re-init crossovers for sample rate */
  hx_bq_set(&s->sub_hp1, HX_HP, s->sr, 100.f, 0.7071f, 0.f);
  hx_bq_set(&s->sub_hp2, HX_HP, s->sr, 100.f, 0.7071f, 0.f);
  hx_bq_set(&s->sub_drv_lp, HX_LP, s->sr, 190.f, 0.7071f, 0.f);
  hx_bq_set(&s->mb_lo1, HX_LP, s->sr, 180.f, 0.7071f, 0.f);
  hx_bq_set(&s->mb_lo2, HX_LP, s->sr, 180.f, 0.7071f, 0.f);
  hx_bq_set(&s->mb_hi1, HX_HP, s->sr, 180.f, 0.7071f, 0.f);
  hx_bq_set(&s->mb_hi2, HX_HP, s->sr, 180.f, 0.7071f, 0.f);
  hx_bq_set(&s->yoi_lp, HX_LP, s->sr, 6800.f, 0.80f, 0.f);
  hx_bq_set(&s->fizz_lp, HX_LP, s->sr, 10200.f, 0.7071f, 0.f);
  hx_bq_set(&s->out_aa_lp, HX_LP, s->sr, 14800.f, 0.7071f, 0.f);
  hx_bq_set(&s->room_hp, HX_HP, s->sr, 210.f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_hi1, HX_HP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_hi2, HX_HP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_lm1, HX_LP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_lm2, HX_LP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_lo1, HX_LP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_lo2, HX_LP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_md1, HX_HP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_md2, HX_HP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_ap1, HX_LP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->ott_ap2, HX_HP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->dim_hp,  HX_HP, s->sr, 140.f, 0.7071f, 0.f);
  hx_hypnotizer_init(&s->dj, s->sr);
}

static inline void hb_synth_init(hb_synth *s, float sr) {
  int i;
  memset(s, 0, sizeof(*s));
  s->sr = sr > 8000.f ? sr : 44100.f;
  s->rng = 0x51A7BEEFu;
  s->last_played_key = 41; /* F2 */
  for (i = 0; i < HB_NUM_PARAMS; i++) s->p[i] = s->p_sm[i] = hb_param_table[i].def;
  for (i = 0; i < 16; i++) { s->ch_slide[i] = 0.5f; s->rpn_msb[i] = 127; s->rpn_lsb[i] = 127; }
  hb_tables_ensure(); /* main/init thread; no-op after the first instance */
  s->wt = (const float (*)[2][HB_WT_MIPS][HB_WT_SIZE])hb_shared_wt;
  s->o2 = &hb_shared_o2;
  hb_synth_reset_dsp(s);
}

/* ---- MPE + Mono/Legato Voice Allocation ---- */
static inline void hb_note_on(hb_synth *s, int ch, int key, float vel, int note_id) {
  int i, pick = -1, vmode = (int)(s->p[HB_P_VOICE_MODE] + 0.5f);
  if (key < 0 || key > 127) return; /* note-on needs a real key (CLAP: never a wildcard) */
  ch &= 15;
  s->last_played_key = key;

  /* Mono / Legato mode: reuse voice 0 smoothly without hard cut */
  if (vmode >= 1) {
    hb_voice *v = &s->voices[0];
    int was_held = v->active && !v->releasing;
    v->active = 1; v->releasing = 0;
    v->channel = ch; v->key = key; v->note_id = note_id;
    v->age = ++s->voice_counter;
    v->strike = hb_clampf(vel, 0.01f, 1.f);
    v->ctl_ok = 0;
    if (!was_held) {
      v->cur_note = (float)key;
      v->amp_stage = 1; v->amp_env = 0.f; v->flt_env = 1.f; v->pitch_env = 1.f;
      for (i = 0; i < 7; i++) v->osc1_ph[i] = 0.5f * (hb_randf(&s->rng) + 1.f);
    } else if (vmode == 1) { /* Mono retrig */
      v->amp_stage = 1; v->flt_env = 1.f; v->pitch_env = 1.f;
    }
    v->glide_t = v->glide_s = s->ch_pb[ch] * s->p[HB_P_GLIDE_RANGE];
    v->slide_t = v->slide_s = s->ch_slide[ch];
    v->press_t = v->press_s = s->ch_press[ch];
    return;
  }

  /* Poly MPE mode: detach releasing tails on same member channel */
  uint32_t oldest_rel = 0xFFFFFFFFu, oldest_act = 0xFFFFFFFFu;
  int idx_rel = -1, idx_act = -1;
  for (i = 0; i < HB_MAX_VOICES; i++) {
    if (s->voices[i].active && s->voices[i].releasing && s->voices[i].channel == ch)
      s->voices[i].channel = -1;
    if (!s->voices[i].active && pick < 0) pick = i;
    if (s->voices[i].active && s->voices[i].releasing && s->voices[i].age < oldest_rel) { oldest_rel = s->voices[i].age; idx_rel = i; }
    if (s->voices[i].active && s->voices[i].age < oldest_act) { oldest_act = s->voices[i].age; idx_act = i; }
  }
  int stolen = 0;
  if (pick < 0) { pick = (idx_rel >= 0) ? idx_rel : (idx_act >= 0 ? idx_act : 0); stolen = 1; }
  {
    hb_voice *v = &s->voices[pick];
    memset(v, 0, sizeof(*v));
    v->active = 1; v->releasing = 0;
    v->channel = ch; v->key = key; v->note_id = note_id;
    v->cur_note = (float)key;
    v->steal_fade = stolen ? 0.f : 1.f;
    v->age = ++s->voice_counter;
    v->strike = hb_clampf(vel, 0.01f, 1.f);
    v->lift = 0.5f;
    v->glide_t = v->glide_s = (ch == 0 ? 0.f : s->ch_pb[ch] * s->p[HB_P_GLIDE_RANGE]);
    v->slide_t = v->slide_s = s->ch_slide[ch];
    v->press_t = v->press_s = s->ch_press[ch];
    v->press_hold_ms = ((int)(s->p[HB_P_MPE_PROFILE] + 0.5f) == 0) ? 20.f : 0.f;
    v->amp_stage = 1; v->amp_env = 0.f; v->flt_env = 1.f; v->pitch_env = 1.f;
    /* Random per-unison start phase eliminates identical unison "zap" */
    for (i = 0; i < 7; i++) v->osc1_ph[i] = 0.5f * (hb_randf(&s->rng) + 1.f);
  }
}

/* CLAP note addressing: -1 in note_id / channel / key is a wildcard, every given field must match.
 * A voice started from raw MIDI has no note_id (-1) and is matched by channel + key. */
static inline int hb_voice_match(const hb_voice *v, int note_id, int ch, int key) {
  if (note_id >= 0 && v->note_id >= 0 && v->note_id != note_id) return 0;
  if (note_id >= 0 && v->note_id == note_id) return 1;
  if (ch >= 0 && v->channel != (ch & 15)) return 0;
  if (key >= 0 && v->key != key) return 0;
  return 1;
}

static inline void hb_note_off(hb_synth *s, int ch, int key, float rel_vel, int note_id) {
  int i;
  for (i = 0; i < HB_MAX_VOICES; i++) {
    hb_voice *v = &s->voices[i];
    if (!v->active || v->releasing) continue;
    if (hb_voice_match(v, note_id, ch, key)) {
      v->releasing = 1; v->amp_stage = 4; v->lift = hb_clampf(rel_vel, 0.f, 1.f);
    }
  }
}

static inline void hb_midi_event(hb_synth *s, const uint8_t *msg, uint32_t len) {
  if (len < 2) return;
  /* data bytes have 7 bits; a stray 8th must not push a macro over its end */
  const uint8_t m[3] = {msg[0], (uint8_t)(msg[1] & 0x7F), (uint8_t)(len >= 3 ? msg[2] & 0x7F : 0)};
  int st = m[0] & 0xF0, ch = m[0] & 0x0F, i;
  int prof = (int)(s->p[HB_P_MPE_PROFILE] + 0.5f);
  if (st == 0x90 && len >= 3) {
    if (m[2] > 0) hb_note_on(s, ch, m[1], (float)m[2] / 127.f, -1);
    else hb_note_off(s, ch, m[1], 0.5f, -1);
  } else if (st == 0x80 && len >= 3) {
    hb_note_off(s, ch, m[1], (float)m[2] / 127.f, -1);
  } else if (st == 0xE0 && len >= 3) {
    int pb14 = ((int)m[2] << 7) | (int)m[1];
    float norm = ((float)pb14 - 8192.f) / 8192.f;
    if (prof == 3 || ch == 0) {
      /* Standard MIDI or MPE Master Channel -> +/-2 semitones global bend (fixes P0 defect #9!) */
      s->master_pb = norm * 2.f;
    } else {
      s->ch_pb[ch] = norm;
      for (i = 0; i < HB_MAX_VOICES; i++)
        if (s->voices[i].active && !s->voices[i].releasing && s->voices[i].channel == ch)
          s->voices[i].glide_t = norm * s->p[HB_P_GLIDE_RANGE];
    }
  } else if (st == 0xD0) {
    float pr = (float)m[1] / 127.f;
    s->ch_press[ch] = pr;
    for (i = 0; i < HB_MAX_VOICES; i++)
      if (s->voices[i].active && !s->voices[i].releasing && (s->voices[i].channel == ch || ch == 0 || prof == 3)) {
        s->voices[i].press_t = pr;
        s->voices[i].has_mpe_press = 1;
      }
  } else if (st == 0xA0 && len >= 3) {
    float pr = (float)m[2] / 127.f;
    for (i = 0; i < HB_MAX_VOICES; i++)
      if (s->voices[i].active && !s->voices[i].releasing && s->voices[i].key == m[1]) {
        s->voices[i].press_t = pr;
        s->voices[i].has_mpe_press = 1;
      }
  } else if (st == 0xB0 && len >= 3) {
    int cc = m[1], val = m[2];
    if (cc == 74 || (cc == 1 && (prof == 3 || s->p[HB_P_MIDI_AUTO] > 0.5f))) {
      float sl = (float)val / 127.f;
      s->ch_slide[ch] = sl;
      for (i = 0; i < HB_MAX_VOICES; i++)
        if (s->voices[i].active && !s->voices[i].releasing && (s->voices[i].channel == ch || ch == 0 || prof == 3)) {
          s->voices[i].slide_t = sl;
          s->voices[i].has_mpe_slide = 1;
        }
    } else if (cc >= 71 && cc <= 78 && cc != 74 && s->p[HB_P_PUSH_CC_MAP] > 0.5f) {
      /* Ableton Push 3 User-Mode Encoders (CC 71..78, skipping CC74 MPE Slide unless Standard MIDI):
       * Map Push Encoders 1..8 directly to Push 3 Dubstep Performance Macros 1..8! */
      static const int cc_to_macro[8] = {
        HB_P_MACRO1, HB_P_MACRO2, HB_P_MACRO5, HB_P_MACRO6,
        HB_P_MACRO4, HB_P_MACRO7, HB_P_MACRO8, HB_P_MACRO3
      };
      int pid = cc_to_macro[cc - 71];
      s->p[pid] = (float)val / 127.f;
    } else if (cc >= 20 && cc <= 27 && s->p[HB_P_PUSH_CC_MAP] > 0.5f) {
      /* Alternative Push 3 / Live Macro Bank CC 20..27 -> Macros 1..8 (zero conflict with MPE CC74!) */
      static const int cc20_to_macro[8] = {
        HB_P_MACRO1, HB_P_MACRO2, HB_P_MACRO5, HB_P_MACRO6,
        HB_P_MACRO4, HB_P_MACRO7, HB_P_MACRO8, HB_P_MACRO3
      };
      int pid = cc20_to_macro[cc - 20];
      s->p[pid] = (float)val / 127.f;
    } else if (cc == 101) s->rpn_msb[ch] = val;
    else if (cc == 100) s->rpn_lsb[ch] = val;
    else if (cc == 120) { /* All Sound Off: immediate */
      for (i = 0; i < HB_MAX_VOICES; i++) s->voices[i].active = 0;
    } else if (cc == 123) { /* All Notes Off: release (no click), like a note-off per voice */
      for (i = 0; i < HB_MAX_VOICES; i++)
        if (s->voices[i].active && !s->voices[i].releasing) {
          s->voices[i].releasing = 1; s->voices[i].amp_stage = 4; s->voices[i].lift = 0.5f;
        }
    }
  }
}

static inline void hb_note_expr(hb_synth *s, int note_id, int ch, int key, int expr_id, float val) {
  int i;
  /* CLAP ranges: tuning -120..120 st, brightness / pressure 0..1. NaN would sit in the voice forever. */
  if (!isfinite(val)) return;
  if (expr_id == 2) val = hb_clampf(val, -120.f, 120.f);
  else if (expr_id == 5 || expr_id == 6) val = hb_clampf(val, 0.f, 1.f);
  else return;
  for (i = 0; i < HB_MAX_VOICES; i++) {
    hb_voice *v = &s->voices[i];
    if (!v->active || v->releasing) continue;
    if (hb_voice_match(v, note_id, ch, key)) {
      if (expr_id == 2) v->glide_t = val;
      else if (expr_id == 5) v->slide_t = val;
      else if (expr_id == 6) v->press_t = val;
    }
  }
}

static inline void hb_drain_gui_queue(hb_synth *s) {
  hb_gui_msg m;
  while (hb_spsc_pop(&s->gui_q, &m)) {
    if (m.type == HB_MSG_PARAM && m.a >= 0 && m.a < HB_NUM_PARAMS) {
      s->p[m.a] = hb_clampf(m.f1, hb_param_table[m.a].min, hb_param_table[m.a].max);
    } else if (m.type == HB_MSG_NOTE_ON) {
      hb_note_on(s, m.a, m.b, m.f1, m.c);
    } else if (m.type == HB_MSG_NOTE_OFF) {
      hb_note_off(s, m.a, m.b, 0.5f, m.c);
    } else if (m.type == HB_MSG_MPE) {
      hb_note_expr(s, m.c, m.a, m.b, 2, m.f1);
      hb_note_expr(s, m.c, m.a, m.b, 5, m.f2);
      hb_note_expr(s, m.c, m.a, m.b, 6, m.f3);
    } else if (m.type == HB_MSG_PANIC) {
      int i; for (i = 0; i < HB_MAX_VOICES; i++) s->voices[i].active = 0;
    }
  }
}

/* ---- Hardware-Calibrated MPE Shapers ---- */
static inline void hb_shape_mpe(const hb_synth *s, const hb_voice *v, float *out_glide_st, float *out_slide, float *out_press) {
  int prof = (int)(s->p[HB_P_MPE_PROFILE] + 0.5f);
  int fb_mode = (int)(s->p[HB_P_SLIDE_FALLBACK] + 0.5f);
  float g = v->glide_s + s->master_pb;
  float sl = v->slide_s;
  float pr = v->press_s;

  if (prof == 0) { /* Push 3 (5D) */
    float dz = 0.15f;
    float vg = v->glide_s;
    vg = (fabsf(vg) < dz) ? 0.f : (vg > 0.f ? vg - dz : vg + dz);
    g = vg + s->master_pb;
    sl = hb_clampf((sl - 0.05f) / 0.90f, 0.f, 1.f);
    pr = (v->press_hold_ms > 0.f) ? 0.f : hb_clampf((pr - 0.10f) / 0.90f, 0.f, 1.f);
  } else if (prof == 1) { /* ROLI LUMI Keys (4D: no Y-axis Slide!) */
    float dz = 0.03f, vg = v->glide_s;
    vg = (fabsf(vg) < dz) ? 0.f : (vg > 0.f ? (vg - dz) * 2.0f : (vg + dz) * 2.0f);
    g = vg + s->master_pb;
    pr = hb_clampf((pr - 0.05f) / 0.95f, 0.f, 1.f);
    pr = pr * sqrtf(pr); /* fast x^1.5 curve (zero powf) */
    if (fb_mode == 0 || fb_mode == 2) sl = pr;
    else if (fb_mode == 3) sl = v->strike;
    else if (fb_mode == 4) sl = 0.5f * v->strike + 0.5f * pr;
  } else if (prof == 3) { /* Standard MIDI */
    g = s->master_pb;
  }
  *out_glide_st = g; *out_slide = sl; *out_press = pr;
}

/* ---- Band-Limited Mip-Mapped Wavetable Lookup (Cubic Hermite) ---- */
static inline float hb_wt_sample_mip(const hb_synth *s, int bank, float pos, float ph, int mip) {
  bank = bank < 0 ? 0 : (bank >= HB_WT_BANKS ? HB_WT_BANKS - 1 : bank);
  mip = mip < 0 ? 0 : (mip >= HB_WT_MIPS ? HB_WT_MIPS - 1 : mip);
  ph -= floorf(ph);
  float fi = ph * (float)HB_WT_SIZE;
  int i1 = (int)fi & (HB_WT_SIZE - 1);
  int i0 = (i1 - 1) & (HB_WT_SIZE - 1);
  int i2 = (i1 + 1) & (HB_WT_SIZE - 1);
  int i3 = (i1 + 2) & (HB_WT_SIZE - 1);
  float t = fi - floorf(fi);
  const float *ta = s->wt[bank][0][mip], *tb = s->wt[bank][1][mip];
  float a0 = ta[i0], a1 = ta[i1], a2 = ta[i2], a3 = ta[i3];
  float b0 = tb[i0], b1 = tb[i1], b2 = tb[i2], b3 = tb[i3];
  float va = a1 + 0.5f * t * (a2 - a0 + t * (2.f * a0 - 5.f * a1 + 4.f * a2 - a3 + t * (3.f * (a1 - a2) + a3 - a0)));
  float vb = b1 + 0.5f * t * (b2 - b0 + t * (2.f * b0 - 5.f * b1 + 4.f * b2 - b3 + t * (3.f * (b1 - b2) + b3 - b0)));
  return hb_lerp(va, vb, hb_clampf(pos, 0.f, 1.f));
}

static inline int hb_freq_to_mip(float hz, float sr) {
  float ratio = (hz * 256.f) / sr;
  if (ratio <= 1.f) return 0;
  if (ratio <= 2.f) return 1;
  if (ratio <= 4.f) return 2;
  if (ratio <= 8.f) return 3;
  if (ratio <= 16.f) return 4;
  if (ratio <= 32.f) return 5;
  if (ratio <= 64.f) return 6;
  return 7;
}

static inline float hb_lfo_eval(int shape, float ph) {
  ph -= floorf(ph);
  switch (shape) {
    case 0: return 0.5f - 0.5f * cosf(HB_TAU * ph);
    case 1: return ph < 0.25f ? (ph * 4.f) : (1.f - (ph - 0.25f) / 0.75f) * (1.f - (ph - 0.25f) / 0.75f);
    case 2: return 1.f - ph;
    case 3: return ph < 0.10f ? (ph / 0.10f) : expf(-6.5f * (ph - 0.10f));
    case 4: return floorf(ph * 4.f) / 3.f;
    default: return 0.5f + 0.5f * sinf(HB_TAU * ph * 2.f + 0.8f * sinf(HB_TAU * ph * 3.f));
  }
}

/* ---- 10 Signature Dubstep MSEG Wobble Curves (classic wavetable-synth style) ---- */
static inline float hb_mseg_eval(int mseg, int legacy_shape, float ph) {
  ph -= floorf(ph);
  switch (mseg) {
    case 0: return hb_lfo_eval(legacy_shape, ph);
    case 1: { /* Yoi Scoop: fast vocal rise, resonant double-vowel dip, snappy tail */
      if (ph < 0.16f) return 0.5f - 0.5f * cosf(HB_PI * (ph / 0.16f));
      if (ph < 0.52f) { float t = (ph - 0.16f) / 0.36f; return 0.82f - 0.28f * sinf(HB_PI * t) + 0.18f * (1.f - t); }
      { float t = (ph - 0.52f) / 0.48f; return 0.82f * (1.f - t) * (1.f - t); }
    }
    case 2: /* Riddim Pluck: razor 3% punch attack + bouncy exponential drop */
      return ph < 0.03f ? (ph / 0.03f) : expf(-5.8f * (ph - 0.03f));
    case 3: { /* Tearout Gun: double machine-gun transient bursts + hard choke */
      if (ph < 0.025f) return ph / 0.025f;
      if (ph < 0.42f) return expf(-8.5f * (ph - 0.025f));
      if (ph < 0.46f) return (ph - 0.42f) / 0.04f;
      if (ph < 0.86f) return expf(-7.5f * (ph - 0.46f));
      return 0.f;
    }
    case 4: { /* Wub Swell: reverse suction climb -> tight slam */
      if (ph < 0.82f) { float t = ph / 0.82f; return t * t * (0.4f + 0.6f * t); }
      return (1.f - (ph - 0.82f) / 0.18f);
    }
    case 5: { /* Double Bounce: dual rubbery arches (second peak brighter) */
      if (ph < 0.48f) return 0.82f * (0.5f - 0.5f * cosf(HB_TAU * (ph / 0.48f)));
      return 0.5f - 0.5f * cosf(HB_TAU * ((ph - 0.48f) / 0.52f));
    }
    case 6: { /* Triplet Stutter: 3 curved percussive bursts per cycle */
      float sub = fmodf(ph * 3.f, 1.f);
      return sub < 0.08f ? (sub / 0.08f) : expf(-5.2f * (sub - 0.08f));
    }
    case 7: { /* Talking Growl: 3-formant speech cadence (AAH -> EEE -> OOH) */
      if (ph < 0.12f) return ph / 0.12f;
      if (ph < 0.38f) return 1.f - 0.45f * ((ph - 0.12f) / 0.26f);
      if (ph < 0.65f) return 0.55f + 0.40f * sinf(HB_PI * ((ph - 0.38f) / 0.27f));
      { float t = (ph - 0.65f) / 0.35f; return 0.55f * (1.f - t) * (1.f - t); }
    }
    case 8: { /* Machine Chop: 4-step gated accents */
      int st = (int)(ph * 4.f);
      float frac = ph * 4.f - (float)st;
      static const float lvls[4] = {1.0f, 0.42f, 0.88f, 0.22f};
      float env = frac < 0.06f ? (frac / 0.06f) : (frac > 0.85f ? (1.f - frac) / 0.15f : 1.f);
      return lvls[st & 3] * env;
    }
    default: { /* Sub Pulse: sustained chest-weight plateau with cosine tail */
      if (ph < 0.05f) return ph / 0.05f;
      if (ph < 0.55f) return 1.f;
      return 0.5f + 0.5f * cosf(HB_PI * ((ph - 0.55f) / 0.45f));
    }
  }
}

/* ---- Feel-Locked Live Wobble Rate Table (Push 3 Macro 5 -> cycles/beat) ---- */
static inline float hb_feel_rate(int feel, float norm) {
  static const float str_t[6] = {0.25f, 0.5f, 1.f, 2.f, 4.f, 8.f};              /* 1/1..1/32 */
  static const float trp_t[4] = {0.75f, 1.5f, 3.f, 6.f};                        /* 1/2T..1/16T */
  static const float dot_t[4] = {0.333333f, 0.666667f, 1.333333f, 2.666667f};   /* 1/2D..1/16D */
  static const float all_t[9] = {0.25f, 0.5f, 1.f, 1.5f, 2.f, 3.f, 4.f, 6.f, 8.f};
  float u = hb_clampf(norm, 0.f, 0.9999f);
  if (feel == 1) return trp_t[(int)(u * 4.f)];
  if (feel == 2) return dot_t[(int)(u * 4.f)];
  if (feel == 3) return all_t[(int)(u * 9.f)];
  return str_t[(int)(u * 6.f)];
}

/* ---- 17 Vibe 16-Step Drum Patterns (8 Lanes; 16 = HypnoComb 145) ---- */
static const uint16_t hb_kick_p[17]  = {0x4001,0x4001,0x0001,0x4001,0x2041,0x4001,0x8001,0x2001,0x4001,0x4081,0x0481,0x0401,0x0401,0x1111,0x1111,0x1111,0x0001};
static const uint16_t hb_snare_p[17] = {0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x0100,0x1010,0x0100,0x1010,0x1010,0x1010,0x0100};
static const uint16_t hb_clap_p[17]  = {0x0000,0x0100,0x0100,0x0100,0x0100,0x0100,0x0180,0x0100,0x0100,0x0000,0x0100,0x0000,0x0100,0x1010,0x1010,0x1010,0x0100};
static const uint16_t hb_hat_p[17]   = {0x5555,0x5555,0x1111,0x5555,0xD555,0x5555,0x2449,0x5555,0x5555,0x5555,0xFFFF,0x5555,0xF575,0x4444,0x4444,0xEEEE,0x5555};
static const uint16_t hb_ohat_p[17]  = {0x8080,0x8080,0x0000,0x0080,0x0080,0x8040,0x0000,0x0000,0x8040,0x0000,0x0000,0x0000,0x0080,0x4444,0x4444,0x4444,0x0000};

/* ---- 8-Lane Drums + Bar-Quantized Riser v2 + Deterministic Conductor ---- */
static inline void hb_drums_conductor_step(hb_synth *s, float bpm, double beat, float *dl, float *dr, float *out_vacuum, float *out_energy) {
  (void)bpm;
  hb_drum_engine *d = &s->drums;
  float sr = s->sr;
  int auto_on = (int)(s->p[HB_P_AUTO_ON] + 0.5f);
  int play = (int)(s->p[HB_P_DRUM_PLAY] + 0.5f) || auto_on;
  int genre = auto_on ? (int)hb_clampf(s->p[HB_P_AUTO_VIBE] + 0.5f, 0.f, 16.f)
                      : (int)hb_clampf(s->p[HB_P_DRUM_GENRE] + 0.5f, 0.f, 16.f);

  /* Deterministic 8-bar Phrase Conductor (function of beat only — seek/loop identical!) */
  int sec = 2; /* Drop A */
  float energy = 0.8f;
  if (auto_on) {
    int manual_sec = (int)floorf(s->p[HB_P_AUTO_SECTION] + 0.5f);
    if (manual_sec >= 0) {
      sec = manual_sec;
    } else {
      int phrase = ((int)floor(beat / 32.0)) % 6; /* 8-bar phrases: Intro, Build, DropA, SwitchUp, Breakdown, Build2 */
      static const int seq[6] = {0, 1, 2, 3, 4, 1};
      sec = seq[phrase < 0 ? 0 : phrase];
    }
    static const float sec_e[5] = {0.30f, 0.70f, 0.95f, 1.00f, 0.40f};
    energy = hb_clampf(sec_e[sec < 5 ? sec : 2] + s->p[HB_P_AUTO_ENERGY] * 0.4f, 0.1f, 1.f);
    d->cond_section = sec; d->cond_energy = energy;
    /* Auto-arm riser during Build section */
    if (sec == 1 && d->riser_state == 0) {
      d->riser_state = 2;
      d->riser_start_beat = floor(beat / 32.0) * 32.0;
      d->riser_len_beats = 32.0;
    } else if (sec != 1 && s->p[HB_P_RISER_TRIG] < 0.5f) {
      d->riser_state = 0; d->riser_u = 0.f;
    }
  } else {
    d->cond_section = 2; d->cond_energy = 0.8f;
  }

  /* Manual Bar-Quantized Riser Arm/Run */
  if (s->p[HB_P_RISER_TRIG] > 0.5f && d->riser_state == 0) {
    static const double r_lens[3] = {8.0, 16.0, 32.0};
    int rli = (int)hb_clampf(s->p[HB_P_RISER_BARS] + 0.5f, 0.f, 2.f);
    d->riser_start_beat = ceil(beat); /* snap to next beat boundary */
    d->riser_len_beats = r_lens[rli];
    d->riser_state = 1;
  } else if (s->p[HB_P_RISER_TRIG] < 0.5f && !auto_on) {
    d->riser_state = 0; d->riser_u = 0.f;
  }

  float vacuum = 1.f;
  if (d->riser_state >= 1 && beat >= d->riser_start_beat) {
    d->riser_state = 2;
    double u = (beat - d->riser_start_beat) / d->riser_len_beats;
    if (u >= 1.0) {
      d->riser_u = 0.f; d->riser_state = 0;
      d->subdrop_env = 1.f; d->subdrop_ph = 0.f;
      d->crash_env = 1.f; d->sidechain_env = 1.f;
    } else {
      d->riser_u = (float)u;
      /* Real 1-beat pre-drop full-bus vacuum! */
      if (beat >= d->riser_start_beat + d->riser_len_beats - 0.5) vacuum = 0.f;
      /* Accelerating snare roll: 1/4 -> 1/8 -> 1/16 -> 1/32 */
      double subdiv = (u < 0.25) ? 1.0 : (u < 0.50) ? 2.0 : (u < 0.75) ? 4.0 : 8.0;
      int rstep = (int)floor((beat - d->riser_start_beat) * subdiv);
      if (rstep != d->riser_last_roll && vacuum > 0.5f) {
        d->riser_last_roll = rstep;
        d->snare_env = 0.35f + 0.65f * (float)u;
        d->snare_nz_env = d->snare_env;
        d->snare_ph = 0.f; d->snare_fm_ph = 0.f;
      }
    }
  }

  /* 16-Step Drum Triggering with Swing & Conductor Section Gating */
  if (play && vacuum > 0.5f) {
    double swing_off = ((((int)floor(beat * 4.0)) & 1) ? (double)s->p[HB_P_DRUM_SWING] * 0.14 : 0.0);
    int step = ((int)floor((beat - swing_off) * 4.0)) & 15;
    if (step != d->last_step) {
      d->last_step = step;
      int allow_kick  = (!auto_on) || (sec == 2 || sec == 3);
      int allow_snare = (!auto_on) || (sec == 2 || sec == 3 || sec == 1);
      uint16_t k_pat = hb_kick_p[genre];
      uint16_t s_pat = hb_snare_p[genre];
      if (genre == 16 && (((int)floor(beat / 4.0)) & 3) == 3) {
        /* Bar-4 double-time stutter fill matching HypnoComb 145 kit */
        k_pat = 0x1151;
        s_pat = 0x5100;
      }
      if (allow_kick && (k_pat & (1u << step))) {
        d->kick_env = 1.f; d->kick_p1 = 1.f; d->kick_p2 = 1.f; d->kick_ph = 0.f;
        d->sidechain_env = 1.f;
      }
      if (allow_snare && (s_pat & (1u << step))) {
        d->snare_env = 1.f; d->snare_nz_env = 1.f; d->snare_ph = 0.f; d->snare_fm_ph = 0.f;
        if (genre == 16) d->sidechain_env = 0.85f;
      }
      if (allow_snare && (hb_clap_p[genre] & (1u << step))) {
        d->clap_env = 1.f; d->clap_t = 0.f;
      }
      if (hb_hat_p[genre] & (1u << step)) {
        d->hat_env = 0.7f + 0.3f * energy; d->ohat_env *= 0.1f; /* choke open hat */
      }
      if (energy > 0.65f && (hb_ohat_p[genre] & (1u << step))) {
        d->ohat_env = 0.7f;
      }
    }
  } else {
    d->last_step = -1;
  }

  /* Precomputed decay multipliers */
  float kick = 0.f, snare = 0.f, clap = 0.f, hats = 0.f, crash = 0.f, subdrop = 0.f;
  if (d->kick_env > 0.0005f) {
    float k_base = (genre == 16) ? 54.1f : 48.f;
    float k_p1m  = (genre == 16) ? 240.f : 160.f;
    float k_dec  = (genre == 16) ? 0.115f : 0.16f;
    float kf = k_base + k_p1m * d->kick_p1 + 45.f * d->kick_p2;
    d->kick_ph += kf / sr; if (d->kick_ph >= 1.f) d->kick_ph -= 1.f;
    float click = (d->kick_p1 > 0.68f) ? (hb_randf(&d->rng) * (genre == 16 ? 0.85f : 0.45f)) : 0.f;
    kick = hb_fast_tanh((genre == 16 ? 3.2f : 2.4f) * (sinf(HB_TAU * d->kick_ph) * d->kick_env + click));
    d->kick_p1 *= (1.f - 1.f / ((genre == 16 ? 0.0055f : 0.007f) * sr));
    d->kick_p2 *= (1.f - 1.f / ((genre == 16 ? 0.048f : 0.065f) * sr));
    d->kick_env *= (1.f - 1.f / (k_dec * sr));
  }
  if (d->snare_nz_env > 0.0005f) {
    float s_base = (genre == 16) ? 238.f : 195.f;
    float sf = (s_base + (d->riser_state == 2 ? d->riser_u * 140.f : 0.f)) + (genre == 16 ? 260.f : 200.f) * d->snare_env * d->snare_env;
    d->snare_ph += sf / sr; if (d->snare_ph >= 1.f) d->snare_ph -= 1.f;
    d->snare_fm_ph += (sf * 1.4142f) / sr; if (d->snare_fm_ph >= 1.f) d->snare_fm_ph -= 1.f;
    float body = sinf(HB_TAU * d->snare_ph) * d->snare_env * (genre == 16 ? 1.45f : 1.0f);
    float clang = sinf(HB_TAU * d->snare_ph + 5.5f * d->snare_env * sinf(HB_TAU * d->snare_fm_ph)) * d->snare_env * (genre == 16 ? 0.55f : 0.42f);
    /* True high-passed snare noise */
    float nz = hb_randf(&d->rng);
    float hp = nz - d->snare_bp1; d->snare_bp1 += (genre == 16 ? 0.35f : 0.25f) * hp;
    snare = hb_fast_tanh((genre == 16 ? 3.0f : 2.5f) * (body + clang + hp * d->snare_nz_env * (genre == 16 ? 1.15f : 0.7f)));
    d->snare_env *= (1.f - 1.f / ((genre == 16 ? 0.068f : 0.055f) * sr));
    d->snare_nz_env *= (1.f - 1.f / ((genre == 16 ? 0.20f : 0.17f) * sr));
  }
  if (d->clap_env > 0.0005f) {
    d->clap_t += 1.f / sr;
    float burst = (d->clap_t < 0.025f) ? (0.5f + 0.5f * sinf(HB_TAU * d->clap_t * 110.f)) : 1.f;
    clap = hb_randf(&d->rng) * d->clap_env * burst * 0.45f;
    d->clap_env *= (1.f - 1.f / (0.11f * sr));
  }
  if (d->hat_env > 0.0005f || d->ohat_env > 0.0005f) {
    static const float hf[6] = {205.3f, 304.4f, 369.6f, 522.7f, 540.f, 800.f};
    int k; float sum = 0.f;
    for (k = 0; k < 6; k++) {
      d->hat_ph[k] += hf[k] / sr; if (d->hat_ph[k] >= 1.f) d->hat_ph[k] -= 1.f;
      sum += (d->hat_ph[k] < 0.48f ? 0.16f : -0.16f);
    }
    float hp = sum - d->hat_hp; d->hat_hp += 0.38f * hp;
    hats = hp * (d->hat_env * 0.55f + d->ohat_env * 0.48f);
    d->hat_env *= (1.f - 1.f / (0.038f * sr));
    d->ohat_env *= (1.f - 1.f / (0.24f * sr));
  }
  if (d->crash_env > 0.001f) {
    crash = hb_randf(&d->rng) * d->crash_env * 0.35f;
    d->crash_env *= (1.f - 1.f / (0.85f * sr));
  }
  if (d->subdrop_env > 0.001f) {
    float sf = 36.f + 52.f * d->subdrop_env * d->subdrop_env;
    d->subdrop_ph += sf / sr; if (d->subdrop_ph >= 1.f) d->subdrop_ph -= 1.f;
    subdrop = sinf(HB_TAU * d->subdrop_ph) * d->subdrop_env * 0.85f;
    d->subdrop_env *= (1.f - 1.f / (0.42f * sr));
  }

  /* Riser Shepard + Stereo Resonant Noise Sweep */
  float rl = 0.f, rr = 0.f;
  if (d->riser_state == 2 && vacuum > 0.5f) {
    int k; float shep = 0.f;
    for (k = 0; k < 6; k++) {
      float oct = fmodf(d->riser_u * 2.5f + (float)k / 6.f, 1.f);
      float freq = 110.f * powf(2.f, oct * 5.f);
      d->riser_shep_ph[k] += freq / sr; if (d->riser_shep_ph[k] >= 1.f) d->riser_shep_ph[k] -= 1.f;
      shep += sinf(HB_PI * oct) * sinf(HB_TAU * d->riser_shep_ph[k]) * 0.16f;
    }
    float g_r = tanf(HB_PI * (200.f * powf(40.f, d->riser_u)) / sr);
    float lp, bp, hp;
    hb_svf_step(hb_randf(&d->rng), g_r, 0.35f, &d->riser_bp_ic1[0], &d->riser_bp_ic2[0], &lp, &bp, &hp);
    rl = (shep + bp * 0.5f) * d->riser_u;
    hb_svf_step(hb_randf(&d->rng), g_r, 0.35f, &d->riser_bp_ic1[1], &d->riser_bp_ic2[1], &lp, &bp, &hp);
    rr = (shep + bp * 0.5f) * d->riser_u;
  }

  d->sidechain_env *= (1.f - 1.f / (0.11f * sr));
  float lvl = s->p_sm[HB_P_DRUM_LEVEL];
  float mono_d = (kick * 0.9f + snare * 0.85f + clap * 0.65f + hats + crash + subdrop) * lvl * vacuum;
  *dl = mono_d + rl * lvl;
  *dr = mono_d + rr * lvl;
  *out_vacuum = vacuum;
  *out_energy = energy;
}

/* ---- HypnoComb Engine: Stacked Feedforward/Feedback 2nd-Order Disperser-Comb + Hilbert Stretch ---- */
static inline void hb_hypnocomb_step(hb_synth *s, float *io_l, float *io_r, float hc_lfo) {
  float mix = hb_clampf(s->ctl.hc_mix, 0.f, 1.f);
  if (mix <= 0.0005f) return;

  hb_hypnocomb *hc = &s->hc;
  float sr = s->sr;
  int st_idx = (int)(s->p_sm[HB_P_HC_STACK] + 0.5f);
  int n_stacks = (st_idx <= 0) ? 1 : (st_idx == 1 ? 2 : 4);
  float stretch_hz = s->p_sm[HB_P_HC_STRETCH];
  float delay_ms = hb_clampf(s->p_sm[HB_P_HC_DELAY], 0.3f, 25.f);
  float phase = hb_clampf(s->p_sm[HB_P_HC_PHASE], 0.f, 1.f);
  int width_poles = (int)hb_clampf(s->p_sm[HB_P_HC_WIDTH] + 0.5f, 2.f, (float)HB_HC_MAX_POLES);
  float fb = hb_clampf(s->p_sm[HB_P_HC_FB], -0.92f, 0.92f);
  float rate_hz = hb_clampf(s->p_sm[HB_P_HC_RATE], 0.f, 12.f);
  float lfo_amt = hb_clampf(s->p_sm[HB_P_HC_LFO_AMT], -1.f, 1.f);

  float rate_mod = 0.f;
  if (rate_hz > 0.01f) {
    hc->rate_ph += rate_hz / sr;
    if (hc->rate_ph >= 1.f) hc->rate_ph -= 1.f;
    rate_mod = sinf(HB_TAU * hc->rate_ph);
  }

  /* Sweep the 2nd-order Disperser center frequency & phase offset for liquid chirpy phaser-comb teeth */
  float mod_sig = (hc_lfo - 0.5f) * lfo_amt;
  float ph_eff = hb_clampf(phase + mod_sig * 0.88f + rate_mod * 0.22f, 0.02f, 0.98f);
  float ap_hz = hb_clampf(120.f * powf(48.f, ph_eff), 80.f, 0.40f * sr);
  float ap_g = tanf(HB_PI * ap_hz / sr);
  /* Moderate Q (0.85..1.8) gives clean, glassy, liquid Au5-style phase dispersion without ringing! */
  float ap_k = 1.f / (0.85f + 0.04f * (float)width_poles);

  float d_ms_eff = hb_clampf(delay_ms * powf(2.f, mod_sig * 0.85f + rate_mod * 0.15f), 0.12f, 25.f);
  float dry_l = *io_l, dry_r = *io_r;
  float wl = dry_l, wr = dry_r;

  /* Hilbert 4-stage quadrature single-sideband frequency shifter (STRETCH Hz) on wet comb branch */
  int do_stretch = fabsf(stretch_hz) > 0.05f;
  float cs = 1.f, sn = 0.f;
  if (do_stretch) {
    hc->shift_ph += stretch_hz / sr;
    if (hc->shift_ph >= 1.f) hc->shift_ph -= floorf(hc->shift_ph);
    else if (hc->shift_ph < 0.f) hc->shift_ph -= floorf(hc->shift_ph);
    cs = cosf(HB_TAU * hc->shift_ph);
    sn = sinf(HB_TAU * hc->shift_ph);
  }

  /* True Feedforward Stacked Phaser-Comb (clean Dry + AllPass_N(Delay(x)), stacked x1 / x2 / x4) */
  int poles_per_stack = width_poles;
  if (poles_per_stack < 2) poles_per_stack = 2;
  if (poles_per_stack > HB_HC_MAX_POLES) poles_per_stack = HB_HC_MAX_POLES;
  float fb_stage = hb_clampf(fb * 0.45f, -0.55f, 0.55f);

  int st, ch, p;
  for (st = 0; st < n_stacks; st++) {
    int wpos = hc->w[st];
    for (ch = 0; ch < 2; ch++) {
      float xin = (ch == 0) ? wl : wr;
      float d_s = hb_clampf(d_ms_eff * 0.001f * sr * (1.f + 0.004f * (float)ch), 1.f, (float)(HB_HC_BUF - 4));
      int d0 = (int)d_s;
      float df = d_s - (float)d0;
      int r0 = (wpos - d0) & (HB_HC_BUF - 1);
      int r1 = (r0 - 1) & (HB_HC_BUF - 1);
      float delayed = hb_lerp(hc->buf[st][ch][r0], hc->buf[st][ch][r1], df);

      /* Write clean input (+ optional controlled feedback) into delay line */
      hc->buf[st][ch][wpos] = (fabsf(fb_stage) > 0.001f) ? hb_fast_tanh(xin + hc->fb_st[st][ch] * fb_stage) : xin;

      /* Run full WIDTH poles (x8..x22) of 2nd-order TPT All-Pass Phaser on the wet branch */
      float ap = delayed;
      for (p = 0; p < poles_per_stack; p++) {
        ap = hb_tpt_apf_step(&hc->ap[st][ch][p], ap, ap_g, ap_k);
      }

      /* Apply Hilbert STRETCH (Hz) to the wet branch BEFORE summing with dry -> linear Hz comb stretching! */
      if (st == 0 && do_stretch) {
        static const float ha2[4] = {0.47940087f, 0.87621849f, 0.97659759f, 0.99749926f};
        static const float hb2[4] = {0.16175850f, 0.73302893f, 0.94534970f, 0.99059916f};
        float xi = ap, xq = hc->h_z1[ch];
        hc->h_z1[ch] = ap;
        for (p = 0; p < 4; p++) {
          float yi = ha2[p] * (hc->h_ay2[ch][p] - xi) + hc->h_ax2[ch][p];
          hc->h_ax2[ch][p] = hc->h_ax1[ch][p]; hc->h_ax1[ch][p] = xi;
          hc->h_ay2[ch][p] = hc->h_ay1[ch][p]; hc->h_ay1[ch][p] = yi;
          xi = yi;

          float yq = hb2[p] * (hc->h_by2[ch][p] - xq) + hc->h_bx2[ch][p];
          hc->h_bx2[ch][p] = hc->h_bx1[ch][p]; hc->h_bx1[ch][p] = xq;
          hc->h_by2[ch][p] = hc->h_by1[ch][p]; hc->h_by1[ch][p] = yq;
          xq = yq;
        }
        ap = xi * cs - xq * sn;
      }

      hc->fb_st[st][ch] = ap;
      /* Clean linear feedforward sum (NO 4x tanh mud!) -> razor-sharp glowing comb teeth & deep black notches! */
      float y = 0.56f * (xin + ap);
      if (ch == 0) wl = y; else wr = y;
    }
    hc->w[st] = (wpos + 1) & (HB_HC_BUF - 1);
  }

  *io_l = hb_lerp(dry_l, wl, mix);
  *io_r = hb_lerp(dry_r, wr, mix);
}

/* ---- Post-Distortion Filter 2 (Filter 1 -> Dist -> Filter 2 Dubstep Secret Sauce!) ---- */
static inline void hb_flt2_step(hb_synth *s, float *io_l, float *io_r) {
  const hb_ctl *c = &s->ctl;
  int t = c->flt2_t;
  if (t <= 0) return;
  float sr = s->sr;
  float fc = hb_clampf(c->flt2_fc, 60.f, 0.42f * sr);
  float res = hb_clampf(c->flt2_res, 0.f, 0.95f);
  float xl = *io_l, xr = *io_r;
  int ch;
  int f2_new = (s->k_f2_fc != fc || s->k_f2_vow != c->flt2_vowel || s->k_f2_sr != sr || s->k_f2_t != t);
  if (f2_new) { s->k_f2_fc = fc; s->k_f2_vow = c->flt2_vowel; s->k_f2_sr = sr; s->k_f2_t = t; }

  if (t == 1) { /* Vowel Talkbox (articulated O -> A -> E -> I -> U formant trajectory) */
    static const float v_f[5][3] = {
      {380.f,  740.f, 2350.f}, /* O (deep mouth) */
      {680.f, 1180.f, 2520.f}, /* A (wide open roar) */
      {440.f, 1780.f, 2650.f}, /* E (bright growl) */
      {290.f, 2150.f, 2950.f}, /* I (sharp "YOI" peak) */
      {340.f,  660.f, 2300.f}  /* U (tight throat) */
    };
    float vow = hb_clampf(c->flt2_vowel * 4.f, 0.f, 3.999f);
    int v0 = (int)vow, v1 = v0 + 1; float vf = vow - (float)v0;
    float shift = hb_clampf(fc / 1100.f, 0.50f, 2.1f);
    float fk = 0.30f - 0.17f * res; /* crisp formant Q without metallic whistle */
    float ol = 0.f, or_ = 0.f;
    int b;
    for (b = 0; b < 3; b++) {
      if (f2_new) {
        float bf = hb_clampf(hb_lerp(v_f[v0][b], v_f[v1][b], vf) * shift, 90.f, 0.42f * sr);
        s->k_f2_g[b] = tanf(HB_PI * bf / sr);
      }
      float bg = s->k_f2_g[b];
      float bw = (b == 0) ? 0.90f : (b == 1 ? 0.95f : 0.38f);
      float lp, bp, hp;
      hb_svf_step(xl, bg, fk, &s->f2_ic1[b][0], &s->f2_ic2[b][0], &lp, &bp, &hp); ol += bp * bw;
      hb_svf_step(xr, bg, fk, &s->f2_ic1[b][1], &s->f2_ic2[b][1], &lp, &bp, &hp); or_ += bp * bw;
    }
    *io_l = hb_fast_tanh(0.10f * xl + 0.72f * ol);
    *io_r = hb_fast_tanh(0.10f * xr + 0.72f * or_);
  } else if (t == 2) { /* Dual Peak Growl (resonant talking peaks at fc and 2.35*fc) */
    if (f2_new) {
      s->k_f2_g[0] = tanf(HB_PI * fc / sr);
      s->k_f2_g[1] = tanf(HB_PI * hb_clampf(fc * 2.35f, 120.f, 0.42f * sr) / sr);
    }
    float g1 = s->k_f2_g[0], g2 = s->k_f2_g[1];
    float k = 0.65f - 0.52f * res;
    float gain = 1.2f + 1.8f * res;
    for (ch = 0; ch < 2; ch++) {
      float x = (ch == 0) ? xl : xr;
      float lp, bp1, bp2, hp;
      hb_svf_step(x, g1, k, &s->f2_ic1[0][ch], &s->f2_ic2[0][ch], &lp, &bp1, &hp);
      hb_svf_step(x, g2, k, &s->f2_ic1[1][ch], &s->f2_ic2[1][ch], &lp, &bp2, &hp);
      float y = hb_fast_tanh((x * 0.65f + (bp1 + 0.7f * bp2) * gain) * 0.72f);
      if (ch == 0) *io_l = y; else *io_r = y;
    }
  } else if (t == 3 || t == 4) { /* Post-Dist Comb+ Metal / Comb- Open */
    float d_s = hb_clampf(sr / hb_clampf(fc, 65.f, 4000.f), 4.f, (float)(HB_COMB_MAX - 4));
    int d0 = (int)d_s; float df = d_s - (float)d0;
    float fb = (t == 3 ? 1.f : -1.f) * (0.25f + 0.66f * res);
    int r0 = (s->f2_comb_w - d0) & (HB_COMB_MAX - 1);
    int r1 = (r0 - 1) & (HB_COMB_MAX - 1);
    for (ch = 0; ch < 2; ch++) {
      float x = (ch == 0) ? xl : xr;
      float dc = hb_lerp(s->f2_comb[ch][r0], s->f2_comb[ch][r1], df);
      s->f2_comb_lp[ch] += s->k_comb_lp * (dc - s->f2_comb_lp[ch]);
      float y = hb_fast_tanh(x + s->f2_comb_lp[ch] * fb);
      s->f2_comb[ch][s->f2_comb_w] = y;
      if (ch == 0) *io_l = hb_lerp(xl, y, 0.75f); else *io_r = hb_lerp(xr, y, 0.75f);
    }
    s->f2_comb_w = (s->f2_comb_w + 1) & (HB_COMB_MAX - 1);
  } else if (t == 5) { /* Post-Dist Double Notch Pair (Neuro / Space Bass sweep) */
    if (f2_new) {
      s->k_f2_g[0] = tanf(HB_PI * fc / sr);
      s->k_f2_g[1] = tanf(HB_PI * hb_clampf(fc * 2.2f, 90.f, 0.42f * sr) / sr);
    }
    float g1 = s->k_f2_g[0], g2 = s->k_f2_g[1];
    float k = 1.15f - 0.98f * res;
    for (ch = 0; ch < 2; ch++) {
      float x = (ch == 0) ? xl : xr;
      float lp, bp, hp;
      hb_svf_step(x, g1, k, &s->f2_ic1[0][ch], &s->f2_ic2[0][ch], &lp, &bp, &hp);
      hb_svf_step(lp + hp, g2, k, &s->f2_ic1[1][ch], &s->f2_ic2[1][ch], &lp, &bp, &hp);
      if (ch == 0) *io_l = lp + hp; else *io_r = lp + hp;
    }
  } else { /* Acid Highpass Scoop */
    if (f2_new) s->k_f2_g[0] = tanf(HB_PI * fc / sr);
    float g1 = s->k_f2_g[0];
    float k = 1.8f - 1.65f * res;
    for (ch = 0; ch < 2; ch++) {
      float x = (ch == 0) ? xl : xr;
      float lp, bp, hp;
      hb_svf_step(x, g1, k, &s->f2_ic1[0][ch], &s->f2_ic2[0][ch], &lp, &bp, &hp);
      if (ch == 0) *io_l = hb_fast_tanh(hp * 1.15f); else *io_r = hb_fast_tanh(hp * 1.15f);
    }
  }
}

/* ---- Standalone Bode / Hilbert Linear Frequency Shifter (±400 Hz) ---- */
static inline void hb_bode_shift_step(hb_synth *s, float *io_l, float *io_r, float hz) {
  if (fabsf(hz) < 0.05f) return;
  static const float ha2[4] = {0.47940087f, 0.87621849f, 0.97659759f, 0.99749926f};
  static const float hb2[4] = {0.16175850f, 0.73302893f, 0.94534970f, 0.99059916f};
  s->fs_ph += hz / s->sr;
  s->fs_ph -= floorf(s->fs_ph);
  float cs = cosf(HB_TAU * s->fs_ph), sn = sinf(HB_TAU * s->fs_ph);
  int ch, p;
  for (ch = 0; ch < 2; ch++) {
    float x = (ch == 0) ? *io_l : *io_r;
    float xi = x, xq = s->fs_z1[ch];
    s->fs_z1[ch] = x;
    for (p = 0; p < 4; p++) {
      float yi = ha2[p] * (s->fs_ay2[ch][p] - xi) + s->fs_ax2[ch][p];
      s->fs_ax2[ch][p] = s->fs_ax1[ch][p]; s->fs_ax1[ch][p] = xi;
      s->fs_ay2[ch][p] = s->fs_ay1[ch][p]; s->fs_ay1[ch][p] = yi;
      xi = yi;
      float yq = hb2[p] * (s->fs_by2[ch][p] - xq) + s->fs_bx2[ch][p];
      s->fs_bx2[ch][p] = s->fs_bx1[ch][p]; s->fs_bx1[ch][p] = xq;
      s->fs_by2[ch][p] = s->fs_by1[ch][p]; s->fs_by1[ch][p] = yq;
      xq = yq;
    }
    float shifted = xi * cs - xq * sn;
    if (ch == 0) *io_l = hb_lerp(x, shifted, 0.65f); else *io_r = hb_lerp(x, shifted, 0.65f);
  }
}

/* ---- Riddim Metallic Early-Reflection Chamber (Tight 9-20ms 4-Line Hadamard FDN) ---- */
static inline void hb_riddim_room_step(hb_synth *s, float *io_l, float *io_r, float mix) {
  if (mix <= 0.001f) return;
  float hl = hx_bq_run(&s->room_hp, 0, *io_l);
  float hr = hx_bq_run(&s->room_hp, 1, *io_r);
  float in = 0.35f * (hl + hr);
  float d[4], fb[4];
  int k;
  for (k = 0; k < 4; k++) {
    float o = s->room_buf[k][s->room_w[k]];
    s->room_lp[k] += s->k_room_lp * (o - s->room_lp[k]);
    d[k] = s->room_lp[k];
  }
  fb[0] = 0.5f * (d[0] + d[1] + d[2] + d[3]);
  fb[1] = 0.5f * (d[0] - d[1] + d[2] - d[3]);
  fb[2] = 0.5f * (d[0] + d[1] - d[2] - d[3]);
  fb[3] = 0.5f * (d[0] - d[1] - d[2] + d[3]);
  float g = 0.52f + 0.30f * mix;
  for (k = 0; k < 4; k++) {
    s->room_buf[k][s->room_w[k]] = hb_fast_tanh(in + g * fb[k]);
    if (++s->room_w[k] >= s->room_len[k]) s->room_w[k] = 0;
  }
  float rl = (d[0] + d[2]) * 0.55f;
  float rr = (d[1] + d[3]) * 0.55f;
  *io_l += rl * mix * 0.72f;
  *io_r += rr * mix * 0.72f;
}

/* Distortion nonlinearity, one sample of one channel. */
static inline float hb_dist_shape(hb_synth *s, int ch, int mode, float dd, float x) {
  float stp;
  if (mode >= 0 && mode <= 4) return hb_dist_os(&s->dist, ch, mode, dd, x);
  stp = 2.f + (1.f - dd) * 30.f; /* bitcrush: aliasing is the effect */
  return roundf(x * stp) / stp;
}

static const float hb_lfo_divs[8] = {0.25f, 0.5f, 1.f, 2.f, 3.f, 4.f, 6.f, 8.f};

/* Compute one voice's held values. advance=1 on a control-grid tick (envelopes,
 * glide and free-running LFO move on by one block); 0 for a note that just started. */
static inline void hb_voice_ctl(hb_synth *s, hb_voice *v, double blk_beat, float bps, int advance) {
  const hb_ctl *c = &s->ctl;
  float sr = s->sr;
  if (advance) {
    v->glide_s += c->sm_pb * (v->glide_t - v->glide_s);
    v->slide_s += c->sm_mpe * (v->slide_t - v->slide_s);
    v->press_s += c->sm_mpe * (v->press_t - v->press_s);
    if (v->press_hold_ms > 0.f) v->press_hold_ms -= (float)HB_CTRL_BLOCK * 1000.f / sr;
    v->cur_note += c->porta_coeff * ((float)v->key - v->cur_note);
    v->flt_env *= c->flt_env_dec;
    v->pitch_env *= c->p_env_dec;
    v->note_beats += (float)HB_CTRL_BLOCK * bps;
  }

  float g_st, sl, pr;
  hb_shape_mpe(s, v, &g_st, &sl, &pr);

  /* MIDI Auto-Expressive Mode: turns plain non-MPE MIDI tracks into living 5D gestures
   * without overriding real Push 3 / Seaboard MPE slide or pressure when present. */
  if (c->midi_auto || c->dub_mode > 0) {
    float auto_sl = 0.25f + 0.55f * (0.5f - 0.5f * cosf(HB_PI * hb_clampf(v->note_beats * 0.65f, 0.f, 1.f)))
                  + 0.20f * (c->lfo2_val - 0.5f);
    float auto_pr = hb_clampf((v->strike - 0.35f) * 1.15f + 0.25f * sinf(HB_PI * hb_clampf(v->note_beats * 0.5f, 0.f, 1.f)), 0.f, 1.f);
    if (!v->has_mpe_slide && (c->midi_auto || (int)(s->p[HB_P_MPE_PROFILE] + 0.5f) == 3)) sl = hb_clampf(auto_sl, 0.f, 1.f);
    if (!v->has_mpe_press && (c->midi_auto || (int)(s->p[HB_P_MPE_PROFILE] + 0.5f) == 3)) pr = auto_pr;
  }
  v->c_sl = sl;

  float rate_mult = 1.f + floorf(pr * s->p_sm[HB_P_PRESS_TO_LFORATE] * 3.f + 0.5f);
  float base_rate = (c->q_rate_div > 0.f) ? c->q_rate_div : hb_lfo_divs[c->active_div];
  float lfo_rate = base_rate * rate_mult * c->m2_rate_mul;
  if (c->lfo_sync) {
    v->lfo_ph = (float)fmod(blk_beat * (double)lfo_rate, 1.0);
    if (v->lfo_ph < 0.f) v->lfo_ph += 1.f;
  } else if (advance) {
    v->lfo_ph += (float)HB_CTRL_BLOCK * bps * lfo_rate;
    if (v->lfo_ph >= 1.f) v->lfo_ph -= floorf(v->lfo_ph);
  }
  float lfo = hb_mseg_eval(c->dub_mseg, c->lfo_sh, v->lfo_ph);
  v->c_lfo = lfo;

  float lfo2_mod = (c->lfo2_val - 0.5f) * s->p_sm[HB_P_LFO2_AMT];
  float note_osc = v->cur_note + g_st + v->pitch_env * s->p_sm[HB_P_PITCH_ENV_AMT] + s->p_sm[HB_P_OSC1_OCT] * 12.f;
  float note_sub = v->cur_note + (c->sub_lock ? 0.f : g_st) + s->p_sm[HB_P_SUB_OCT] * 12.f;
  v->c_f1   = hb_midi_hz(note_osc);
  v->c_fsub = hb_midi_hz(note_sub);
  v->c_f2   = v->c_f1 * s->p_sm[HB_P_OSC2_RATIO];
  v->c_o2mip = hb_o2_mip(s->o2, v->c_f2 / sr);
  float lfo_warp_amt = (c->m2_lfo_mod != 0.f) ? hb_clampf(s->p_sm[HB_P_LFO1_TO_WARP] + c->m2_lfo_mod, -1.f, 1.f) : s->p_sm[HB_P_LFO1_TO_WARP];
  float lfo_cut_amt  = (c->m2_lfo_mod != 0.f) ? hb_clampf(s->p_sm[HB_P_LFO1_TO_CUTOFF] + c->m2_lfo_mod, -1.f, 1.f) : s->p_sm[HB_P_LFO1_TO_CUTOFF];
  v->c_wtpos = hb_clampf(s->p_sm[HB_P_OSC1_POS] + c->m1_wt_shift + (lfo - 0.5f) * s->p_sm[HB_P_LFO1_TO_WTPOS] + (sl - 0.5f) * s->p_sm[HB_P_SLIDE_TO_WTPOS] + lfo2_mod * 0.45f, 0.f, 1.f);
  v->c_warp  = hb_clampf(s->p_sm[HB_P_OSC1_WARP_AMT] + (lfo - 0.5f) * lfo_warp_amt + pr * s->p_sm[HB_P_PRESS_TO_WARP] + lfo2_mod * 0.55f, 0.f, 1.f);
  float eff_f = (c->warp_m == 3) ? v->c_f1 * (1.f + v->c_warp * 4.f) : ((c->warp_m == 8) ? v->c_f1 * (1.f + v->c_warp * 3.f) : v->c_f1);
  v->c_mip = hb_freq_to_mip(eff_f, sr);

  float cut_mod = (lfo - 0.5f) * lfo_cut_amt * 4.5f
                + v->flt_env * s->p_sm[HB_P_FLT_ENV_AMT] * 4.5f
                + pr * s->p_sm[HB_P_PRESS_TO_CUTOFF] * 4.0f
                + (sl - 0.5f) * s->p_sm[HB_P_SLIDE_TO_CUTOFF] * 4.0f
                + ((v->cur_note + g_st - 48.f) / 12.f) * s->p_sm[HB_P_FLT_KEYTRACK]
                + c->m1_cut_oct;
  v->c_fc = hb_clampf(s->p_sm[HB_P_FLT_CUTOFF] * powf(2.f, cut_mod), 25.f, 0.42f * sr);
  v->c_g  = tanf(HB_PI * v->c_fc / sr);
  v->c_k  = 2.f - 1.92f * hb_clampf(s->p_sm[HB_P_FLT_RES], 0.f, 0.96f);
  v->ctl_ok = 1;
}

/* Control-grid tick: smooth parameters, rebuild block settings, advance voices. */
static inline void hb_control_tick(hb_synth *s, double blk_beat, float bps) {
  static const int rate_seqs[5][4] = {{0,0,0,0}, {2,3,4,5}, {3,4,3,6}, {1,2,2,3}, {2,3,5,7}};
  static const int chords[6][4] = {{0,3,7,14},{0,4,7,14},{0,5,7,12},{0,7,12,19},{0,3,7,17},{0,3,6,9}};
  hb_ctl *c = &s->ctl;
  float sr = s->sr;
  float sm_p = 1.f - expf(-(float)HB_CTRL_BLOCK / (0.012f * sr));
  int i, v_idx;
  for (i = 0; i < HB_NUM_PARAMS; i++) {
    if (hb_param_table[i].stepped) s->p_sm[i] = s->p[i];
    else s->p_sm[i] += sm_p * (s->p[i] - s->p_sm[i]);
  }
  c->sm_mpe = 1.f - expf(-(float)HB_CTRL_BLOCK / (0.008f * sr));
  c->sm_pb  = 1.f - expf(-(float)HB_CTRL_BLOCK / (0.002f * sr));

  c->wt_bank  = (int)(s->p_sm[HB_P_OSC1_WT] + 0.5f);
  c->uni_n    = (int)hb_clampf(s->p_sm[HB_P_OSC1_UNISON] + 0.5f, 1.f, 7.f);
  c->warp_m   = (int)(s->p_sm[HB_P_OSC1_WARP_MODE] + 0.5f);
  c->osc2_w   = (int)(s->p_sm[HB_P_OSC2_WAVE] + 0.5f);
  c->flt_t    = (int)(s->p_sm[HB_P_FLT_TYPE] + 0.5f);
  c->lfo_sh   = (int)(s->p_sm[HB_P_LFO1_SHAPE] + 0.5f);
  int lfo_di  = (int)hb_clampf(s->p_sm[HB_P_LFO1_DIV] + 0.5f, 0.f, 7.f);
  c->lfo_sync = (int)(s->p_sm[HB_P_LFO1_SYNC] + 0.5f);
  int rseq_m  = (int)hb_clampf(s->p_sm[HB_P_LFO1_RATESEQ] + 0.5f, 0.f, 4.f);
  c->dist_m   = (int)(s->p_sm[HB_P_DIST_MODE] + 0.5f);
  c->sub_lock = (int)(s->p_sm[HB_P_SUB_PITCH_LOCK] + 0.5f);
  c->sub_dir  = (int)(s->p_sm[HB_P_SUB_DIRECT] + 0.5f);
  c->dub_mode = (int)hb_clampf(s->p_sm[HB_P_DUB_MODE] + 0.5f, 0.f, 7.f);
  c->dub_feel = (int)hb_clampf(s->p_sm[HB_P_DUB_FEEL] + 0.5f, 0.f, 3.f);
  c->dub_mseg = (int)hb_clampf(s->p_sm[HB_P_DUB_MSEG] + 0.5f, 0.f, 9.f);
  c->flt2_t   = (int)hb_clampf(s->p_sm[HB_P_FLT2_TYPE] + 0.5f, 0.f, 6.f);
  c->midi_auto = (int)(s->p_sm[HB_P_MIDI_AUTO] + 0.5f);
  int col_ch  = (int)hb_clampf(s->p_sm[HB_P_COLOUR_CHORD] + 0.5f, 0.f, 5.f);
  int col_fol = (int)(s->p_sm[HB_P_COLOUR_FOLLOW] + 0.5f);
  int col_root = col_fol ? (s->last_played_key % 12) : (int)hb_clampf(s->p_sm[HB_P_COLOUR_ROOT] + 0.5f, 0.f, 11.f);

  /* Secondary beat-locked counter-motion LFO 2 */
  int lfo2_di = (int)hb_clampf(s->p_sm[HB_P_LFO2_DIV] + 0.5f, 0.f, 7.f);
  float lfo2_ph = (float)fmod(blk_beat * (double)hb_lfo_divs[lfo2_di], 1.0);
  if (lfo2_ph < 0.f) lfo2_ph += 1.f;
  c->lfo2_val = 0.5f - 0.5f * cosf(HB_TAU * lfo2_ph);

  /* Push 3 Macros 1..8: centered at defaults so default state is 100% bit-identical */
  float dm1 = s->p_sm[HB_P_MACRO1] - hb_param_table[HB_P_MACRO1].def; /* Wobble / Brightness: cutoff + WT pos */
  float dm2 = s->p_sm[HB_P_MACRO2] - hb_param_table[HB_P_MACRO2].def; /* Growl / Motion: LFO depth + rate lift */
  float dm3 = s->p_sm[HB_P_MACRO3] - hb_param_table[HB_P_MACRO3].def; /* Space: Dimension + Colour wet */
  float dm4 = s->p_sm[HB_P_MACRO4] - hb_param_table[HB_P_MACRO4].def; /* Grit: Drive + Disperser/HC */
  float dm5 = s->p_sm[HB_P_MACRO5] - hb_param_table[HB_P_MACRO5].def; /* Push 3 Live Feel-Locked Wobble Rate */
  float dm6 = s->p_sm[HB_P_MACRO6] - hb_param_table[HB_P_MACRO6].def; /* Vowel / Filter 2 Morph */
  float dm7 = s->p_sm[HB_P_MACRO7] - hb_param_table[HB_P_MACRO7].def; /* Metal / Comb / Freq Shift / Riddim Room */
  float dm8 = s->p_sm[HB_P_MACRO8] - hb_param_table[HB_P_MACRO8].def; /* Drop / OTT / Multiband Dist / Sub Warmth */

  /* Feel-Locked Beat-Quantized Rate Switcher (Macro 5): never hits an unwanted triplet! */
  int use_m5 = (c->dub_mode > 0) || (fabsf(dm5) > 0.01f);
  if (use_m5 && rseq_m == 0) {
    int slot = (int)floor(blk_beat * 2.0 + 1e-8); /* half-beat quantized switching */
    if (!c->q_init || slot != c->q_slot) {
      c->q_slot = slot;
      c->q_init = 1;
      c->q_rate_div = hb_feel_rate(c->dub_feel, s->p_sm[HB_P_MACRO5]);
    }
  } else {
    c->q_rate_div = 0.f;
    c->q_init = 0;
  }

  /* Dubstep Mode smart character defaults (only activate when dub.mode > 0 and user left param at default) */
  float dm_mb = 0.f, dm_room = 0.f, dm_fs = 0.f, dm_ott = 0.f, dm_subd = 0.f, dm_yoi = 0.f;
  if (c->dub_mode == 1) { /* Brostep Growl */
    if (c->flt2_t == 0) c->flt2_t = 1; /* Vowel Talkbox */
    if (c->dub_mseg == 0) c->dub_mseg = 1; /* Yoi Scoop */
    dm_mb = 0.45f; dm_ott = 0.22f; dm_yoi = 0.20f; dm_subd = 0.25f;
  } else if (c->dub_mode == 2) { /* Trench Riddim */
    if (c->flt2_t == 0) c->flt2_t = 4; /* Comb- Open */
    if (c->dub_mseg == 0) c->dub_mseg = 2; /* Riddim Pluck */
    dm_room = 0.38f; dm_mb = 0.35f; dm_ott = 0.25f;
  } else if (c->dub_mode == 3) { /* Tearout Gun */
    if (c->flt2_t == 0) c->flt2_t = 2; /* Peak Growl */
    if (c->dub_mseg == 0) c->dub_mseg = 3; /* Tearout Gun */
    dm_fs = 24.f; dm_room = 0.32f; dm_mb = 0.65f; dm_ott = 0.35f; dm_subd = 0.35f;
  } else if (c->dub_mode == 4) { /* Colour Bass */
    if (c->flt2_t == 0) c->flt2_t = 1;
    if (c->dub_mseg == 0) c->dub_mseg = 5; /* Double Bounce */
    dm_ott = 0.28f;
  } else if (c->dub_mode == 5) { /* Neuro Reese */
    if (c->flt2_t == 0) c->flt2_t = 5; /* Notch Pair */
    if (c->dub_mseg == 0) c->dub_mseg = 4; /* Wub Swell */
    dm_mb = 0.50f; dm_subd = 0.40f;
  } else if (c->dub_mode == 6) { /* Deep 140 */
    if (c->dub_mseg == 0) c->dub_mseg = 9; /* Sub Pulse */
    dm_subd = 0.45f;
  } else if (c->dub_mode == 7) { /* Live Morph (Push 3 full range) */
    if (c->flt2_t == 0) c->flt2_t = 1;
    if (c->dub_mseg == 0) c->dub_mseg = 7; /* Talking Growl */
    dm_mb = 0.40f; dm_room = 0.20f; dm_ott = 0.25f; dm_subd = 0.30f;
  }

  c->m1_cut_oct  = dm1 * 5.0f;
  c->m1_wt_shift = dm1 * 0.50f;
  c->m2_lfo_mod  = dm2 * 0.70f;
  c->m2_rate_mul = (dm2 > 0.f && !use_m5) ? (1.f + dm2 * 1.0f) : 1.f;
  float m3_dim_add  = dm3 * (0.45f / 0.8f);
  float m3_col_add  = (dm3 > 0.f) ? (dm3 * (0.40f / 0.8f)) : (dm3 * 0.5f);
  float m4_dist_add = dm4 * (0.35f / 0.6f);
  float m4_disp_add = dm4 * (0.30f / 0.6f);
  float m4_hc_add   = (dm4 > 0.f) ? (dm4 * (0.25f / 0.6f)) : 0.f;
  c->dist_drive = (m4_dist_add != 0.f) ? hb_clampf(s->p_sm[HB_P_DIST_DRIVE] + m4_dist_add, 0.f, 1.f) : s->p_sm[HB_P_DIST_DRIVE];
  c->col_wet    = (m3_col_add  != 0.f) ? hb_clampf(s->p_sm[HB_P_COLOUR_WET] + m3_col_add,  0.f, 1.f) : s->p_sm[HB_P_COLOUR_WET];
  c->dim_mix    = (m3_dim_add  != 0.f) ? hb_clampf(s->p_sm[HB_P_DIM_MIX]    + m3_dim_add,  0.f, 1.f) : s->p_sm[HB_P_DIM_MIX];
  c->hc_mix     = (m4_hc_add != 0.f || dm7 > 0.001f) ? hb_clampf(s->p_sm[HB_P_HC_MIX] + m4_hc_add + dm7 * 0.45f, 0.f, 1.f) : s->p_sm[HB_P_HC_MIX];

  /* Post-Dist Filter 2 + Bode Freq Shift + Riddim Room + Multiband Dist + Drop OTT (Macros 6, 7, 8) */
  float lfo2_f2 = (c->lfo2_val - 0.5f) * s->p_sm[HB_P_LFO2_AMT];
  c->flt2_fc    = hb_clampf(s->p_sm[HB_P_FLT2_CUTOFF] * powf(2.f, dm6 * 3.5f + lfo2_f2 * 2.2f), 60.f, 14000.f);
  c->flt2_res   = hb_clampf(s->p_sm[HB_P_FLT2_RES] + fabsf(dm6) * 0.25f, 0.f, 0.95f);
  c->flt2_vowel = hb_clampf(s->p_sm[HB_P_MACRO6] + lfo2_f2 * 0.65f, 0.f, 1.f);
  c->mb_dist    = hb_clampf(s->p_sm[HB_P_MB_DIST] + dm_mb + dm8 * 0.55f, 0.f, 1.f);
  c->yoi_crush  = hb_clampf(s->p_sm[HB_P_YOI_CRUSH] + dm_yoi + (dm4 > 0.2f ? (dm4 - 0.2f) * 0.35f : 0.f), 0.f, 1.f);
  c->freq_shift_hz = hb_clampf(s->p_sm[HB_P_FREQ_SHIFT] + dm_fs + dm7 * 110.f, -400.f, 400.f);
  c->riddim_room = hb_clampf(s->p_sm[HB_P_RIDDIM_ROOM] + dm_room + dm7 * 0.65f, 0.f, 1.f);
  c->sub_drive  = hb_clampf(s->p_sm[HB_P_SUB_DRIVE] + dm_subd + dm8 * 0.45f, 0.f, 1.f);
  c->ott_depth  = hb_clampf(s->p_sm[HB_P_OTT_DEPTH] + dm_ott + dm8 * 0.55f, 0.f, 1.f);

  /* Disperser exact TPT 2nd-order APF coefficients (once per control block) */
  float disp_f = hb_clampf(s->p_sm[HB_P_DISPERSER_FREQ], 40.f, 6000.f);
  float disp_q = hb_clampf(s->p_sm[HB_P_DISPERSER_Q], 0.5f, 6.f);
  float disp_amt = (m4_disp_add != 0.f) ? hb_clampf(s->p_sm[HB_P_DISPERSER_AMT] + m4_disp_add, 0.f, 1.f) : s->p_sm[HB_P_DISPERSER_AMT];
  c->disp_g = tanf(HB_PI * disp_f / sr);
  c->disp_k = 1.f / disp_q;
  c->disp_stages_f = disp_amt * (float)HB_APF_STAGES;
  c->disp_n0 = (int)floorf(c->disp_stages_f);
  c->disp_frac = c->disp_stages_f - (float)c->disp_n0;
  c->disp_n1 = c->disp_n0 < HB_APF_STAGES ? c->disp_n0 + 1 : HB_APF_STAGES;

  /* 8 fractional Colour Bass delay lengths (<= +/-1 cent accuracy; wide 3-octave crystal chord in Colour Bass mode!) */
  for (i = 0; i < 8; i++) {
    int oct_off = (c->dub_mode == 4) ? ((i < 2) ? 0 : (i < 5 ? 12 : 24)) : ((i >= 4) ? 12 : 0);
    float cf = hb_midi_hz(48.f + (float)col_root + (float)chords[col_ch][i & 3] + (float)oct_off);
    c->col_d[i] = hb_clampf(sr / cf, 8.f, 2040.f);
  }

  c->active_div = (rseq_m > 0) ? rate_seqs[rseq_m][((int)floor(blk_beat + 1e-9)) & 3] : lfo_di;
  c->porta_coeff = (s->p_sm[HB_P_PORTA_MS] > 1.f) ? (1.f - expf(-(float)HB_CTRL_BLOCK / (s->p_sm[HB_P_PORTA_MS] * 0.001f * sr))) : 1.f;
  c->flt_env_dec = expf(-(float)HB_CTRL_BLOCK * 4.6f / (hb_clampf(s->p_sm[HB_P_FLT_ENV_DEC], 0.01f, 2.f) * sr));
  c->p_env_dec   = expf(-(float)HB_CTRL_BLOCK * 4.6f / (hb_clampf(s->p_sm[HB_P_PITCH_ENV_DEC], 0.01f, 0.5f) * sr));
  c->left = HB_CTRL_BLOCK;

  {
    float live_rate = (c->q_rate_div > 0.f) ? c->q_rate_div : hb_lfo_divs[c->active_div];
    float live_ph = (float)fmod(blk_beat * (double)live_rate, 1.0);
    if (live_ph < 0.f) live_ph += 1.f;
    s->live_wobble = hb_mseg_eval(c->dub_mseg, c->lfo_sh, live_ph);
  }

  for (v_idx = 0; v_idx < HB_MAX_VOICES; v_idx++)
    if (s->voices[v_idx].active) hb_voice_ctl(s, &s->voices[v_idx], blk_beat, bps, 1);
}

/* ---- Main Audio Block Process (16-sample Control-Block Architecture) ---- */
static inline void hb_synth_process(hb_synth *s, float *out_l, float *out_r, int nframes, float bpm, double beat, int playing) {
  /* 5-Band Formant vowel frequencies (Hz): A, E, I, O, U */
  static const float fmt_f[5][5] = {
    {600, 1040, 2250, 2450, 2750}, {400, 1620, 2400, 2800, 3100},
    {250, 1750, 2600, 3050, 3340}, {400,  750, 2400, 2600, 2900}, {350, 600, 2400, 2675, 2950}
  };
  hb_drain_gui_queue(s);

  float sr = s->sr;
  /* NaN / 0 / absurd host tempo: fall back, and cap so beat-synced lengths never collapse to 0 samples */
  float safe_bpm = bpm > 40.f ? (bpm < 999.f ? bpm : 999.f) : 140.f;
  double bps = (double)safe_bpm / (60.0 * (double)sr); /* beats per sample */
  double beat0 = playing ? beat : hx_free_origin(&s->dj, safe_bpm);
  long long n0 = playing ? 0 : s->dj.free_n;
  /* Steps and LFO wraps often fall exactly on a sample; this keeps rounding from
   * deciding which side they land on (it would differ between block sizes). */
  const double beat_eps = 1e-8;
  int pos = 0, i, v_idx;
  float block_peak_l = 0.f, block_peak_r = 0.f;

  while (pos < nframes) {
    double blk_beat = beat0 + (double)(n0 + pos) * bps;
    if (s->ctl.left <= 0) hb_control_tick(s, blk_beat + beat_eps, (float)bps);
    int blk = nframes - pos;
    if (blk > s->ctl.left) blk = s->ctl.left;
    for (v_idx = 0; v_idx < HB_MAX_VOICES; v_idx++)
      if (s->voices[v_idx].active && !s->voices[v_idx].ctl_ok) hb_voice_ctl(s, &s->voices[v_idx], blk_beat + beat_eps, (float)bps, 0);

    const hb_ctl *c = &s->ctl;
    int wt_bank = c->wt_bank, uni_n = c->uni_n, warp_m = c->warp_m, osc2_w = c->osc2_w, flt_t = c->flt_t;
    int lfo_sh = c->lfo_sh, dist_m = c->dist_m, sub_dir = c->sub_dir, active_div = c->active_div;
    float disp_g = c->disp_g, disp_k = c->disp_k, disp_stages_f = c->disp_stages_f, disp_frac = c->disp_frac;
    int disp_n0 = c->disp_n0, disp_n1 = c->disp_n1;
    const float *col_d = c->col_d;
    const float *lfo_divs = hb_lfo_divs;

    /* ---- Sample Loop inside 16-sample Control Block ---- */
    for (i = 0; i < blk; i++) {
      int si = pos + i;
      double cur_beat = beat0 + (double)(n0 + si) * bps + beat_eps;
      float sum_l = 0.f, sum_r = 0.f, direct_sub = 0.f;

      for (v_idx = 0; v_idx < HB_MAX_VOICES; v_idx++) {
        hb_voice *v = &s->voices[v_idx];
        if (!v->active) continue;

        /* Amp ADSR + 2ms steal fade-in */
        if (v->steal_fade < 1.f) { v->steal_fade += 1.f / (0.002f * sr); if (v->steal_fade > 1.f) v->steal_fade = 1.f; }
        float atk = s->p_sm[HB_P_AMP_ATK] > 0.001f ? s->p_sm[HB_P_AMP_ATK] : 0.001f;
        float dec = s->p_sm[HB_P_AMP_DEC] > 0.01f  ? s->p_sm[HB_P_AMP_DEC] : 0.01f;
        float sus = s->p_sm[HB_P_AMP_SUS];
        float rel = s->p_sm[HB_P_AMP_REL] > 0.005f ? s->p_sm[HB_P_AMP_REL] : 0.005f;
        if (v->amp_stage == 1) { v->amp_env += 1.f / (atk * sr); if (v->amp_env >= 1.f) { v->amp_env = 1.f; v->amp_stage = 2; } }
        else if (v->amp_stage == 2) { v->amp_env -= (1.f - sus) / (dec * sr); if (v->amp_env <= sus) { v->amp_env = sus; v->amp_stage = 3; } }
        else if (v->amp_stage == 4) { v->amp_env *= (1.f - 4.6f / (rel * sr)); if (v->amp_env < 0.0004f) { v->active = 0; continue; } }

        /* Osc 2 (FM Modulator) */
        v->osc2_ph += v->c_f2 / sr; if (v->osc2_ph >= 1.f) v->osc2_ph -= floorf(v->osc2_ph);
        float p2 = v->osc2_ph + 0.5f * (v->osc2_prev1 + v->osc2_prev2) * s->p_sm[HB_P_OSC2_FB] * 0.4f;
        p2 -= floorf(p2);
        float o2 = (osc2_w == 0) ? sinf(HB_TAU * p2)
                 : hb_o2_read(s->o2, osc2_w >= 4 ? 3 : osc2_w - 1, v->c_o2mip, p2);
        v->osc2_prev2 = v->osc2_prev1; v->osc2_prev1 = o2;

        /* Osc 1 Band-Limited Mip-Mapped Unison + Warp */
        float o1_l = 0.f, o1_r = 0.f;
        float det = s->p_sm[HB_P_OSC1_DETUNE] * 0.042f;
        float uni_norm = 1.f / sqrtf((float)uni_n);
        float warp = v->c_warp;
        int u;
        for (u = 0; u < uni_n; u++) {
          float off = (uni_n == 1) ? 0.f : ((float)u / (float)(uni_n - 1) - 0.5f) * 2.f;
          v->osc1_ph[u] += (v->c_f1 * (1.f + off * det)) / sr;
          if (v->osc1_ph[u] >= 1.f) v->osc1_ph[u] -= floorf(v->osc1_ph[u]);
          float ph = v->osc1_ph[u];
          float win = 1.f;
          if (warp_m == 1) ph += o2 * warp * 0.72f;
          else if (warp_m == 2) ph = ph + warp * 0.35f * sinf(HB_TAU * ph); /* smooth phase bend (zero powf!) */
          else if (warp_m == 3) { win = sinf(HB_PI * ph); ph = fmodf(ph * (1.f + warp * 4.f), 1.f); } /* true Windowed Sync! */
          else if (warp_m == 4) ph = hb_clampf(ph * (1.f + warp * 1.8f), 0.f, 0.9999f); /* WT-preserving PWM */
          else if (warp_m == 6) ph = ph < 0.5f ? ph * 2.f : (1.f - ph) * 2.f;
          else if (warp_m == 8) { win = 0.5f - 0.5f * cosf(HB_TAU * ph); ph = fmodf(ph * (1.f + warp * 3.f), 1.f); } /* Hann-windowed Formant Shift */
          float samp = hb_wt_sample_mip(s, wt_bank, v->c_wtpos, ph, v->c_mip) * win;
          if (warp_m == 5) samp = sinf(samp * (1.f + warp * 5.f));
          else if (warp_m == 7) samp = hb_lerp(samp, samp * (o2 * 1.45f), warp); /* Through-zero Ring Mod (Osc2) */
          float pan = 0.5f + 0.42f * off;
          o1_l += samp * (1.f - pan) * uni_norm;
          o1_r += samp * pan * uni_norm;
        }

        v->sub_ph += v->c_fsub / sr; if (v->sub_ph >= 1.f) v->sub_ph -= floorf(v->sub_ph);
        float sub_s = sinf(HB_TAU * v->sub_ph) * s->p_sm[HB_P_SUB_LEVEL];
        float nz_s = hb_randf(&s->rng) * s->p_sm[HB_P_NOISE_LEVEL];

        float vl = o1_l * s->p_sm[HB_P_OSC1_LEVEL] + o2 * s->p_sm[HB_P_OSC2_LEVEL] + nz_s + (sub_dir ? 0.f : sub_s);
        float vr = o1_r * s->p_sm[HB_P_OSC1_LEVEL] + o2 * s->p_sm[HB_P_OSC2_LEVEL] + nz_s + (sub_dir ? 0.f : sub_s);

        /* True 8-Mode ZDF/TPT Voice Filter */
        float fdrv = 1.f + s->p_sm[HB_P_FLT_DRIVE] * 3.5f;
        vl = hb_fast_tanh(vl * fdrv); vr = hb_fast_tanh(vr * fdrv);
        float res = hb_clampf(s->p_sm[HB_P_FLT_RES], 0.f, 0.96f);
        float g_f = v->c_g, k_f = v->c_k;

        if (flt_t == 0) { /* True 4-Pole 24dB Transistor Ladder */
          float G = g_f / (1.f + g_f);
          float fb_k = 3.8f * res;
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float x = (ch == 0 ? vl : vr) * (1.f + 0.45f * res) - fb_k * v->lad[ch][3];
            x = hb_fast_tanh(x);
            int st;
            for (st = 0; st < 4; st++) {
              float y = (x - v->lad[ch][st]) * G + v->lad[ch][st];
              v->lad[ch][st] = hb_fast_tanh(y + (y - v->lad[ch][st]));
              x = y;
            }
            if (ch == 0) vl = x; else vr = x;
          }
        } else if (flt_t == 1) { /* Acid Diode Ladder */
          float G = g_f / (1.f + g_f);
          float fb_k = 3.2f * res;
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float x = hb_fast_tanh(1.6f * (ch == 0 ? vl : vr) - fb_k * v->lad[ch][3]);
            v->lad[ch][0] += G * (x - v->lad[ch][0] + 0.5f * v->lad[ch][1]);
            v->lad[ch][1] += G * (v->lad[ch][0] - v->lad[ch][1] + 0.5f * v->lad[ch][2]);
            v->lad[ch][2] += G * (v->lad[ch][1] - v->lad[ch][2] + 0.5f * v->lad[ch][3]);
            v->lad[ch][3] += G * (v->lad[ch][2] - v->lad[ch][3]);
            if (ch == 0) vl = v->lad[ch][3]; else vr = v->lad[ch][3];
          }
        } else if (flt_t == 2) { /* True Scream LP (saturated HP internal feedback) */
          float lp, bp, hp;
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float x = (ch == 0 ? vl : vr);
            hb_svf_step(x + hb_fast_tanh(v->scream_hp[ch] * res * 2.4f), g_f, k_f, &v->svf_ic1[ch], &v->svf_ic2[ch], &lp, &bp, &hp);
            v->scream_hp[ch] = hp;
            if (ch == 0) vl = lp; else vr = lp;
          }
        } else if (flt_t == 3) { /* True 2-Stage 24dB Bandpass */
          float lp, bp, hp;
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float x = (ch == 0 ? vl : vr);
            hb_svf_step(x, g_f, k_f, &v->svf_ic1[ch], &v->svf_ic2[ch], &lp, &bp, &hp);
            hb_svf_step(bp, g_f, k_f, &v->svf2_ic1[ch], &v->svf2_ic2[ch], &lp, &bp, &hp);
            if (ch == 0) vl = bp; else vr = bp;
          }
        } else if (flt_t == 4 || flt_t == 5) { /* Fractional-Delay Damped Comb+ / Comb- */
          float d_s = hb_clampf(sr / v->c_fc, 4.f, (float)(HB_COMB_MAX - 4));
          int d0 = (int)d_s; float df = d_s - (float)d0;
          float fb = (flt_t == 4 ? 1.f : -1.f) * (0.2f + 0.76f * res);
          int r0 = (v->comb_w - d0) & (HB_COMB_MAX - 1), r1 = (r0 - 1) & (HB_COMB_MAX - 1);
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float dc = hb_lerp(s->comb_pool[v_idx][ch][r0], s->comb_pool[v_idx][ch][r1], df);
            v->comb_lp[ch] += s->k_comb_lp * (dc - v->comb_lp[ch]); /* loop damping */
            float y = hb_fast_tanh((ch == 0 ? vl : vr) + v->comb_lp[ch] * fb);
            s->comb_pool[v_idx][ch][v->comb_w] = y;
            if (ch == 0) vl = y; else vr = y;
          }
          v->comb_w = (v->comb_w + 1) & (HB_COMB_MAX - 1);
        } else if (flt_t == 6) { /* True 5-Band Formant / Vowel (reacts to Cutoff, Res & Wobble LFO!) */
          float vow = hb_clampf(v->c_sl * 4.f, 0.f, 3.999f);
          int v0 = (int)vow, v1 = v0 + 1; float vf = vow - (float)v0;
          float shift = hb_clampf(v->c_fc / 650.f, 0.45f, 2.4f); /* Cutoff & LFO shift formants! */
          float fk = 0.45f - 0.35f * res;
          float out_c[2] = {0.f, 0.f};
          int band, ch;
          if (v->k_fmt_fc != v->c_fc || v->k_fmt_sl != v->c_sl || v->k_fmt_sr != sr) {
            v->k_fmt_fc = v->c_fc; v->k_fmt_sl = v->c_sl; v->k_fmt_sr = sr;
            for (band = 0; band < 5; band++) {
              float bf = hb_clampf(hb_lerp(fmt_f[v0][band], fmt_f[v1][band], vf) * shift, 80.f, 0.42f * sr);
              v->k_fmt_g[band] = tanf(HB_PI * bf / sr);
            }
          }
          for (band = 0; band < 5; band++) {
            float bg = v->k_fmt_g[band];
            float bw = (band < 2) ? 0.85f : 0.45f;
            for (ch = 0; ch < 2; ch++) {
              float lp, bp, hp;
              hb_svf_step(ch == 0 ? vl : vr, bg, fk, &v->fmt_ic1[band][ch], &v->fmt_ic2[band][ch], &lp, &bp, &hp);
              out_c[ch] += bp * bw;
            }
          }
          vl = 0.2f * vl + out_c[0]; vr = 0.2f * vr + out_c[1];
        } else { /* Resonance-Responsive Double Notch (Neuro Reese) */
          float lp, bp, hp;
          if (v->k_n2_fc != v->c_fc || v->k_n2_sr != sr) {
            v->k_n2_fc = v->c_fc; v->k_n2_sr = sr;
            v->k_n2_g = tanf(HB_PI * hb_clampf(v->c_fc * 2.15f, 40.f, 0.42f * sr) / sr);
          }
          float g2 = v->k_n2_g;
          float nk = 1.2f - 1.05f * res;
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float x = (ch == 0 ? vl : vr);
            hb_svf_step(x, g_f, nk, &v->svf_ic1[ch], &v->svf_ic2[ch], &lp, &bp, &hp);
            hb_svf_step(lp + hp, g2, nk, &v->svf2_ic1[ch], &v->svf2_ic2[ch], &lp, &bp, &hp);
            if (ch == 0) vl = lp + hp; else vr = lp + hp;
          }
        }

        float lfo_amp_amt = s->p_sm[HB_P_LFO1_TO_AMP];
        if (c->dub_mode == 3 && lfo_amp_amt < 0.62f) lfo_amp_amt = 0.62f; /* Tearout Gun rhythmic negative space! */
        if (c->dub_mode == 2 && lfo_amp_amt < 0.55f) lfo_amp_amt = 0.55f; /* Trench Riddim bouncy chop! */
        float v_gain = v->amp_env * v->steal_fade * (0.35f + 0.65f * v->strike) * (1.f - lfo_amp_amt * (1.f - v->c_lfo));
        if (!(fabsf(vl * v_gain) <= 1e6f) || !(fabsf(vr * v_gain) <= 1e6f) || !(fabsf(sub_s * v_gain) <= 1e6f)) {
          /* A voice whose state went non-finite is wiped (filters, phases, envelopes) instead of poisoning the
           * bus: mono / legato note-on reuses voice 0 without clearing its filters. Never fires on finite audio. */
          memset(v, 0, sizeof(*v));
          continue;
        }
        sum_l += vl * v_gain;
        sum_r += vr * v_gain;
        if (sub_dir) direct_sub += sub_s * v_gain;
      }

      /* Safe Bass Crossover: HPF mid-bass at 100Hz when Sub Direct is ON so sub & mid never fight! */
      if (sub_dir) {
        sum_l = hx_bq_run(&s->sub_hp2, 0, hx_bq_run(&s->sub_hp1, 0, sum_l));
        sum_r = hx_bq_run(&s->sub_hp2, 1, hx_bq_run(&s->sub_hp1, 1, sum_r));
      }

      /* 1. Multi-Mode Distortion (8x oversampled + ADAA, optional 180Hz Multiband Split + Yoi SR Crush, then 5Hz DC blocker) */
      float dd = c->dist_drive;
      float mb = c->mb_dist;
      float yoi = c->yoi_crush;
      if (dd > 0.001f || mb > 0.001f || yoi > 0.001f) {
        float eff_dd = hb_clampf(dd + mb * 0.35f, 0.f, 1.f);
        float lo_l = 0.f, lo_r = 0.f, hi_l = sum_l, hi_r = sum_r;
        if (mb > 0.001f || yoi > 0.001f) {
          lo_l = hx_bq_run(&s->mb_lo2, 0, hx_bq_run(&s->mb_lo1, 0, sum_l));
          lo_r = hx_bq_run(&s->mb_lo2, 1, hx_bq_run(&s->mb_lo1, 1, sum_r));
          hi_l = hx_bq_run(&s->mb_hi2, 0, hx_bq_run(&s->mb_hi1, 0, sum_l));
          hi_r = hx_bq_run(&s->mb_hi2, 1, hx_bq_run(&s->mb_hi1, 1, sum_r));
        }
        /* Yoi Sample-Rate Crush strictly on >180Hz band + 7.2kHz anti-imaging vocal polish */
        if (yoi > 0.001f) {
          float rate_step = (1600.f + (1.f - yoi) * 8400.f) / sr;
          s->yoi_acc += rate_step;
          if (s->yoi_acc >= 1.f) {
            s->yoi_acc -= floorf(s->yoi_acc);
            s->yoi_hold[0] = hi_l;
            s->yoi_hold[1] = hi_r;
          }
          float yl = hx_bq_run(&s->yoi_lp, 0, s->yoi_hold[0]);
          float yr = hx_bq_run(&s->yoi_lp, 1, s->yoi_hold[1]);
          hi_l = hb_lerp(hi_l, yl, yoi * 0.80f);
          hi_r = hb_lerp(hi_r, yr, yoi * 0.80f);
        }
        if (eff_dd > 0.001f) {
          int ch;
          for (ch = 0; ch < 2; ch++) {
            float x = (mb > 0.001f) ? (ch == 0 ? hi_l : hi_r) : (ch == 0 ? sum_l : sum_r);
            float y = hb_dist_shape(s, ch, dist_m, eff_dd, x);
            float dc = y - s->dc_x[ch] + s->k_dc_r * s->dc_y[ch];
            s->dc_x[ch] = y; s->dc_y[ch] = dc;
            if (mb > 0.001f) {
              float lo_clean = hb_fast_tanh((ch == 0 ? lo_l : lo_r) * (1.f + 0.4f * mb));
              float out_mb = lo_clean + dc;
              if (ch == 0) sum_l = hb_lerp(dc, out_mb, mb); else sum_r = hb_lerp(dc, out_mb, mb);
            } else {
              if (ch == 0) sum_l = dc; else sum_r = dc;
            }
          }
        } else {
          sum_l = lo_l + hi_l;
          sum_r = lo_r + hi_r;
        }
      }

      /* 1b. Post-Distortion Filter 2 (Vowel Talkbox / Peak Growl / Comb / Notch Pair / Acid HP) */
      if (c->flt2_t > 0) {
        hb_flt2_step(s, &sum_l, &sum_r);
      }

      /* 2. Exact TPT 16-Stage All-Pass Disperser (continuous stage crossfade) */
      if (disp_n1 > 0 && disp_stages_f > 0.001f) {
        float xl = sum_l, xr = sum_r, y0l = sum_l, y0r = sum_r;
        int st;
        for (st = 0; st < disp_n1; st++) {
          if (st == disp_n0) { y0l = xl; y0r = xr; }
          xl = hb_tpt_apf_step(&s->disp[0][st], xl, disp_g, disp_k);
          xr = hb_tpt_apf_step(&s->disp[1][st], xr, disp_g, disp_k);
        }
        sum_l = hb_lerp(y0l, xl, disp_frac);
        sum_r = hb_lerp(y0r, xr, disp_frac);
      }

      /* 2b. HypnoComb Engine (Stacked All-Pass-in-Comb Phaser + Hilbert Stretch) */
      if (c->hc_mix > 0.0005f) {
        float hc_rate = (c->q_rate_div > 0.f) ? c->q_rate_div : lfo_divs[active_div];
        float hc_ph = (float)fmod(cur_beat * (double)hc_rate, 1.0);
        if (hc_ph < 0.f) hc_ph += 1.f;
        hb_hypnocomb_step(s, &sum_l, &sum_r, hb_mseg_eval(c->dub_mseg, lfo_sh, hc_ph));
      }

      /* 2c. Standalone Bode / Hilbert Linear Frequency Shifter (±400 Hz) */
      if (fabsf(c->freq_shift_hz) > 0.05f) {
        hb_bode_shift_step(s, &sum_l, &sum_r, c->freq_shift_hz);
      }

      /* 2d. Riddim Metallic Early-Reflection Chamber (9-20ms high-passed metallic room) */
      if (c->riddim_room > 0.001f) {
        hb_riddim_room_step(s, &sum_l, &sum_r, c->riddim_room);
      }

      /* 3. Fractional-Delay 8-Voice Colour Bass Resonator (<= +/-1 cent, wide 3-octave crystal shimmer!) */
      float cw = c->col_wet;
      if (cw > 0.001f) {
        int k; float cl = 0.f, cr = 0.f;
        float col_fb = (c->dub_mode == 4) ? 0.945f : 0.89f;
        float col_lp_k = (c->dub_mode == 4) ? hx_clampf(s->k_col_lp * 1.25f, 0.1f, 0.96f) : s->k_col_lp;
        for (k = 0; k < 8; k++) {
          float d_f = col_d[k];
          int d0 = (int)d_f; float df = d_f - (float)d0;
          int r0 = (s->col_w[k] - d0) & 2047, r1 = (r0 - 1) & 2047;
          float dl_c = hb_lerp(s->col_buf[k][0][r0], s->col_buf[k][0][r1], df);
          float dr_c = hb_lerp(s->col_buf[k][1][r0], s->col_buf[k][1][r1], df);
          s->col_lp[k][0] += col_lp_k * (dl_c - s->col_lp[k][0]);
          s->col_lp[k][1] += col_lp_k * (dr_c - s->col_lp[k][1]);
          float yl = sum_l * 0.28f + s->col_lp[k][0] * col_fb;
          float yr = sum_r * 0.28f + s->col_lp[k][1] * col_fb;
          s->col_buf[k][0][s->col_w[k]] = hb_fast_tanh(yl);
          s->col_buf[k][1][s->col_w[k]] = hb_fast_tanh(yr);
          s->col_w[k] = (s->col_w[k] + 1) & 2047;
          float pan = (k & 1) ? 0.92f : 0.08f; /* lush wide crystal stereo chord shimmer! */
          float vw = (c->dub_mode == 4 && k >= 4) ? 0.78f : 0.58f;
          cl += yl * (1.f - pan) * vw; cr += yr * pan * vw;
        }
        sum_l = hb_lerp(sum_l, cl, cw);
        sum_r = hb_lerp(sum_r, cr, cw);
      }

      /* 3b. Pre-OTT 10.2 kHz Anti-Fizz Polish in Dubstep Mode (eliminates 12-24kHz digital static!) */
      if (c->dub_mode > 0) {
        sum_l = hx_bq_run(&s->fizz_lp, 0, sum_l);
        sum_r = hx_bq_run(&s->fizz_lp, 1, sum_r);
      }

      /* 4. Phase-Coherent 3-Band LR4 OTT (Flat Sum +/-0.1dB, dB-Domain Up/Down Comp, Mid-Forward Club Balance) */
      float ott_d = c->ott_depth;
      if (ott_d > 0.001f) {
        float hi_l = hx_bq_run(&s->ott_hi2, 0, hx_bq_run(&s->ott_hi1, 0, sum_l));
        float hi_r = hx_bq_run(&s->ott_hi2, 1, hx_bq_run(&s->ott_hi1, 1, sum_r));
        /* Phase-align HI through 88.3Hz LR4 all-pass (LP + HP sum) */
        hi_l = hx_bq_run(&s->ott_ap1, 0, hi_l) + hx_bq_run(&s->ott_ap2, 0, hi_l);
        hi_r = hx_bq_run(&s->ott_ap1, 1, hi_r) + hx_bq_run(&s->ott_ap2, 1, hi_r);
        float lm_l = hx_bq_run(&s->ott_lm2, 0, hx_bq_run(&s->ott_lm1, 0, sum_l));
        float lm_r = hx_bq_run(&s->ott_lm2, 1, hx_bq_run(&s->ott_lm1, 1, sum_r));
        float lo_l = hx_bq_run(&s->ott_lo2, 0, hx_bq_run(&s->ott_lo1, 0, lm_l));
        float lo_r = hx_bq_run(&s->ott_lo2, 1, hx_bq_run(&s->ott_lo1, 1, lm_r));
        float md_l = hx_bq_run(&s->ott_md2, 0, hx_bq_run(&s->ott_md1, 0, lm_l));
        float md_r = hx_bq_run(&s->ott_md2, 1, hx_bq_run(&s->ott_md1, 1, lm_r));

        float pk[3] = {fmaxf(fabsf(lo_l), fabsf(lo_r)), fmaxf(fabsf(md_l), fabsf(md_r)), fmaxf(fabsf(hi_l), fabsf(hi_r))};
        float t_scale = 0.25f + 2.5f * s->p_sm[HB_P_OTT_TIME];
        int b;
        for (b = 0; b < 3; b++) {
          float db = 20.f * log10f(pk[b] + 1e-6f);
          float tc = (db > s->ott_env_db[b]) ? (1.f / (0.015f * t_scale * sr)) : (1.f / (0.18f * t_scale * sr));
          s->ott_env_db[b] += hb_clampf(tc, 0.0001f, 0.5f) * (db - s->ott_env_db[b]);
          float env = s->ott_env_db[b];
          float g_db = 0.f;
          float up_cap = (b == 2) ? 6.5f : (b == 1 ? 20.f : 15.f); /* forward mid growl, zero >12kHz fizz! */
          float band_bias = (c->dub_mode > 0) ? (b == 1 ? 4.5f : (b == 2 ? -3.0f : 0.f)) : 0.f;
          if (env > -64.f) {
            if (env > -18.f) g_db = -(env + 18.f) * 0.85f;            /* downward squash */
            else if (env < -28.f) g_db = hb_clampf((-28.f - env) * 0.65f, 0.f, up_cap); /* upward lift */
          }
          float g_x = ((g_db + band_bias) * ott_d) / 20.f;
          float g_lin = (g_x == 0.f) ? 1.f : powf(10.f, g_x); /* pow(10, +-0) == 1 exactly: dead zone skips powf */
          s->ott_gain_sm[b] += s->k_ott_sm * (g_lin - s->ott_gain_sm[b]);
        }
        sum_l = lo_l * s->ott_gain_sm[0] + md_l * s->ott_gain_sm[1] + hi_l * s->ott_gain_sm[2];
        sum_r = lo_r * s->ott_gain_sm[0] + md_r * s->ott_gain_sm[1] + hi_r * s->ott_gain_sm[2];
      }

      /* 5. Mono-Safe Modulated Dimension Expander (+S on L, -S on R above 140Hz -> exact mono cancellation!) */
      float dm = c->dim_mix;
      if (c->dub_mode > 0 && dm < 0.38f) dm = (c->dub_mode == 4) ? 0.72f : 0.42f; /* lush stereo mids in Dubstep Mode */
      if (dm > 0.001f) {
        float hl = hx_bq_run(&s->dim_hp, 0, sum_l), hr = hx_bq_run(&s->dim_hp, 1, sum_r);
        float m_in = 0.5f * (hl + hr);
        s->dim_buf[0][s->dim_w] = m_in;
        s->dim_lfo += 0.85f / sr; if (s->dim_lfo >= 1.f) s->dim_lfo -= 1.f;
        int d1 = (int)((0.009f + 0.002f * sinf(HB_TAU * s->dim_lfo)) * sr);
        int d2 = (int)((0.017f + 0.002f * cosf(HB_TAU * s->dim_lfo)) * sr);
        float side = (s->dim_buf[0][(s->dim_w - d1) & 4095] - s->dim_buf[0][(s->dim_w - d2) & 4095]) * dm * 0.82f;
        s->dim_w = (s->dim_w + 1) & 4095;
        sum_l += side; sum_r -= side; /* exact mono cancellation! */
      }

      /* Drums + Transition Vacuum + Conductor Energy + Clean Sub Bypass (+ Optional Sub Warm Drive) */
      float dl, dr, vac, energy;
      hb_drums_conductor_step(s, safe_bpm, cur_beat, &dl, &dr, &vac, &energy);
      float duck = 1.f - s->drums.sidechain_env * s->p_sm[HB_P_SC_DUCK] * 0.85f;
      if (c->sub_drive > 0.001f && direct_sub != 0.f) {
        float sd = c->sub_drive;
        float warm = hb_fast_tanh(direct_sub * (1.f + 2.8f * sd)) / (1.f + 0.45f * sd);
        direct_sub = hx_bq_run(&s->sub_drv_lp, 0, hb_lerp(direct_sub, warm, sd));
      }
      /* Forward mid-bass + surgical sub balance (target Sub - MidBody = +2..+4 dB, never bloated!) */
      float mid_gain = (c->dub_mode > 0) ? 1.18f : 0.88f;
      float sub_gain = (c->dub_mode > 0) ? 0.42f : 0.62f;
      float mid_l = hb_fast_tanh((sum_l * s->p_sm[HB_P_SYNTH_LEVEL] * mid_gain * duck * vac + dl * 0.88f) * 0.85f) * 0.85f;
      float mid_r = hb_fast_tanh((sum_r * s->p_sm[HB_P_SYNTH_LEVEL] * mid_gain * duck * vac + dr * 0.88f) * 0.85f) * 0.85f;
      float sub_clean = direct_sub * s->p_sm[HB_P_SYNTH_LEVEL] * sub_gain * duck * vac;
      float sl_mix = mid_l + sub_clean;
      float sr_mix = mid_r + sub_clean;
      /* 14.8 kHz Mastering Anti-Aliasing Polish (kills >16kHz drum/saturation hiss & ISP overs!) + 22 Hz DC Blocker */
      if (c->dub_mode > 0) {
        sl_mix = hx_bq_run(&s->out_aa_lp, 0, sl_mix);
        sr_mix = hx_bq_run(&s->out_aa_lp, 1, sr_mix);
      }
      if (!(fabsf(sl_mix) <= 1e6f) || !(fabsf(sr_mix) <= 1e6f)) {
        /* Self-heal: a non-finite bus sample would stick forever in the DC blocker, AA filter and limiter */
        sl_mix = sr_mix = 0.f;
        s->out_dc_x[0] = s->out_dc_x[1] = s->out_dc_y[0] = s->out_dc_y[1] = 0.f;
        s->out_aa_lp.z1[0] = s->out_aa_lp.z1[1] = s->out_aa_lp.z2[0] = s->out_aa_lp.z2[1] = 0.f;
        s->lim_env = 0.f;
      }
      {
        float dcl = sl_mix - s->out_dc_x[0] + s->k_dc_r * s->out_dc_y[0];
        s->out_dc_x[0] = sl_mix; s->out_dc_y[0] = dcl; sl_mix = dcl;
        float dcr = sr_mix - s->out_dc_x[1] + s->k_dc_r * s->out_dc_y[1];
        s->out_dc_x[1] = sr_mix; s->out_dc_y[1] = dcr; sr_mix = dcr;
      }
      /* Transparent zero-latency True-Peak Soft-Knee Bus Limiter (ceiling <= -0.8 dBTP!) */
      {
        float pk = fmaxf(fabsf(sl_mix), fabsf(sr_mix));
        float target = pk > 0.70f ? pk : 0.70f;
        float coeff = (target > s->lim_env) ? s->k_lim_atk : s->k_lim_rel;
        s->lim_env += coeff * (target - s->lim_env);
        float lg = (s->lim_env > 0.70f) ? (0.70f / s->lim_env) : 1.f;
        sl_mix *= lg; sr_mix *= lg;
        if (fabsf(sl_mix) > 0.72f) sl_mix = (sl_mix > 0.f ? 1.f : -1.f) * (0.72f + 0.04f * hb_fast_tanh((fabsf(sl_mix) - 0.72f) * 14.f));
        if (fabsf(sr_mix) > 0.72f) sr_mix = (sr_mix > 0.f ? 1.f : -1.f) * (0.72f + 0.04f * hb_fast_tanh((fabsf(sr_mix) - 0.72f) * 14.f));
      }
      out_l[si] = sl_mix;
      out_r[si] = sr_mix;
    }

    /* 6. Narrow DJ Mode FX Strip (The Hypnotizer core + Dubstep Mode Audio FX parity) */
    s->dj.p[HX_P_PITCH]     = s->p_sm[HB_P_DJ_PITCH];
    s->dj.p[HX_P_DRIVE]     = s->p_sm[HB_P_DJ_DRIVE];
    s->dj.p[HX_P_DRIVE_MIX] = s->p_sm[HB_P_DJ_DRIVE] > 0.001f ? 1.f : 0.f;
    s->dj.p[HX_P_FILTER]    = s->p_sm[HB_P_DJ_FILTER];
    s->dj.p[HX_P_K4_MODE]   = s->p_sm[HB_P_DJ_K4_MODE];
    s->dj.p[HX_P_K4_AMOUNT] = s->p_sm[HB_P_DJ_K4_AMT];
    s->dj.p[HX_P_STUT_MIX]  = (s->p_sm[HB_P_DJ_K4_MODE] < 0.5f) ? s->p_sm[HB_P_DJ_K4_AMT] : 0.f;
    s->dj.p[HX_P_DUB_MIX]   = (s->p_sm[HB_P_DJ_K4_MODE] >= 0.5f && s->p_sm[HB_P_DJ_K4_MODE] < 1.5f) ? s->p_sm[HB_P_DJ_K4_AMT] : 0.f;
    s->dj.p[HX_P_PUMP_MIX]  = (s->p_sm[HB_P_DJ_K4_MODE] >= 1.5f) ? s->p_sm[HB_P_DJ_K4_AMT] : 0.f;
    s->dj.p[HX_P_ECHO_MIX]  = s->p_sm[HB_P_DJ_ECHO];
    s->dj.p[HX_P_WASH_MIX]  = s->p_sm[HB_P_DJ_WASH];
    s->dj.p[HX_P_AUTO_ON]   = s->p_sm[HB_P_DJ_AUTO];
    s->dj.p[HX_P_DUB_STYLE] = s->p_sm[HB_P_DJ_DUB_STYLE];
    s->dj.p[HX_P_DUB_SHAPE] = s->p_sm[HB_P_DJ_DUB_SHAPE];
    s->dj.p[HX_P_DUB_FEEL]  = s->p_sm[HB_P_DJ_DUB_FEEL];
    {
      /* Map 8-step HB_P_DJ_DUB_RATE (1/1,1/2,1/4,1/8,1/8T,1/16,1/16T,1/32) cleanly to HX_P_DUB_DIV + Triplet feel */
      int dr = (int)hb_clampf(s->p_sm[HB_P_DJ_DUB_RATE] + 0.5f, 0.f, 7.f);
      static const float r_to_div[8] = {0.f, 1.f, 2.f, 3.f, 3.f, 4.f, 4.f, 4.f};
      s->dj.p[HX_P_DUB_DIV] = r_to_div[dr];
      if ((dr == 4 || dr == 6) && s->dj.p[HX_P_DUB_FEEL] < 0.5f) s->dj.p[HX_P_DUB_FEEL] = 1.f;
    }
    s->dj.p[HX_P_DUB_DISP]   = s->p_sm[HB_P_DJ_DUB_DISP];
    s->dj.p[HX_P_DUB_OTT]    = s->p_sm[HB_P_DJ_DUB_OTT];
    s->dj.p[HX_P_DUB_METAL]  = s->p_sm[HB_P_DJ_DUB_METAL];
    s->dj.p[HX_P_DUB_TARGET] = s->p_sm[HB_P_DJ_DUB_TARGET];
    hx_hypnotizer_process(&s->dj, out_l + pos, out_r + pos, out_l + pos, out_r + pos, blk, safe_bpm, blk_beat, playing);
    pos += blk;
    s->ctl.left -= blk;
  }

  for (i = 0; i < nframes; i++) {
    float al = fabsf(out_l[i]), ar = fabsf(out_r[i]);
    if (al > block_peak_l) block_peak_l = al;
    if (ar > block_peak_r) block_peak_r = ar;
    if ((i & 3) == 0) {
      s->scope[s->scope_w] = 0.5f * (out_l[i] + out_r[i]);
      s->scope_w = (s->scope_w + 1) & 127;
    }
  }
  s->peak_l = block_peak_l; s->peak_r = block_peak_r;
}

#endif /* HB_SYNTH_CORE_H */
