/*
 * The Hypnotizer — self-contained C99 DSP core (no heap, no globals, no deps but libm).
 *
 * Chain: Key Shift -> Drive -> Filter -> Knob4 (Stutter|Dubstep|Pump) -> Echo -> Wash -> soft-clip.
 * Auto Mode modulates every knob EXCEPT pitch. Pitch/tempo is never touched by Auto.
 * With every mix at 0, pitch 0 and filter centred the plugin is a bit-exact bypass.
 */
#ifndef HX_HYPNOTIZER_CORE_H
#define HX_HYPNOTIZER_CORE_H

#include <math.h>
#include <stddef.h>
#include <string.h>

#define HX_PI 3.14159265358979323846f

/* ---- Sample-rate scaling of fixed per-sample coefficients ----
 * The smoothing / damping constants below were tuned at 48 kHz. hx_sr_coef() keeps a one-pole's
 * time constant (and so its cutoff in Hz) identical at any other rate; at 48 kHz it returns `a`
 * unchanged, so existing 48 kHz sound is bit-identical. hx_sr_pole() does the same for a pole radius. */
#define HX_REF_SR 48000.f
static inline float hx_sr_coef(float a, float sr) { return sr == HX_REF_SR ? a : 1.f - powf(1.f - a, HX_REF_SR / sr); }
static inline float hx_sr_pole(float r, float sr) { return sr == HX_REF_SR ? r : powf(r, HX_REF_SR / sr); }

/* ---- Denormal control for the audio thread ----
 * Subnormal floats cost 50-100x on some CPUs; recirculating tails (echo, wash, filters) decay straight into
 * them. hx_ftz_enter() turns on flush-to-zero (FZ on arm64, FTZ+DAZ on x86) and returns the old control
 * word; hx_ftz_leave() restores it so the host's own math is untouched. */
#if defined(__aarch64__) && defined(__GNUC__)
typedef unsigned long long hx_fpstate;
static inline hx_fpstate hx_ftz_enter(void) {
  hx_fpstate o; __asm__ __volatile__("mrs %0, fpcr" : "=r"(o));
  __asm__ __volatile__("msr fpcr, %0" : : "r"(o | (1ULL << 24)));
  return o;
}
static inline void hx_ftz_leave(hx_fpstate o) { __asm__ __volatile__("msr fpcr, %0" : : "r"(o)); }
#elif defined(__SSE2__) || defined(__x86_64__)
#include <xmmintrin.h>
typedef unsigned int hx_fpstate;
static inline hx_fpstate hx_ftz_enter(void) { hx_fpstate o = _mm_getcsr(); _mm_setcsr(o | 0x8040u); return o; }
static inline void hx_ftz_leave(hx_fpstate o) { _mm_setcsr(o); }
#else
typedef unsigned int hx_fpstate;
static inline hx_fpstate hx_ftz_enter(void) { return 0; }
static inline void hx_ftz_leave(hx_fpstate o) { (void)o; }
#endif

enum {
  HX_P_PITCH = 0, /* -12..12 st (stepped) */
  HX_P_DRIVE, HX_P_DRIVE_TONE, HX_P_DRIVE_CHORUS, HX_P_DRIVE_MIX,
  HX_P_FILTER, HX_P_FILTER_MODE, HX_P_FILTER_RES, HX_P_FILTER_MIX,
  HX_P_K4_MODE,   /* 0 Stutter, 1 Dubstep, 2 Pump */
  HX_P_K4_AMOUNT, /* depth / wobble depth / duck depth; also free stutter sweep rate */
  HX_P_STUT_SYNC, HX_P_STUT_DIV, HX_P_STUT_TRIP, HX_P_STUT_MIX,
  HX_P_DUB_DIV, HX_P_DUB_SUB, HX_P_DUB_GRIT, HX_P_DUB_RES, HX_P_DUB_MIX,
  HX_P_DUB_AUTO_PUMP, HX_P_DUB_AUTO_REST, HX_P_DUB_AUTO_VARY, HX_P_DUB_AUTO_RETURN,
  HX_P_PUMP_DIV, HX_P_PUMP_MIX,
  HX_P_ECHO_DIV, HX_P_ECHO_FREE_MS, HX_P_ECHO_FB, HX_P_ECHO_MIX,
  HX_P_WASH_DECAY, HX_P_WASH_SHIMMER, HX_P_WASH_MIX,
  HX_P_AUTO_ON, HX_P_AUTO_FILTER, HX_P_AUTO_WASH, HX_P_AUTO_ECHO, HX_P_AUTO_KNOB4, HX_P_AUTO_DRIVE,
  HX_P_DUB_TARGET, /* 0 Full Mix, 1 Bass+Drums (<380Hz), 2 Bass Only (<220Hz), 3 No Vocals (1.2-4.5kHz bypasses) */
  /* Dubstep Mode Audio-Track FX Expansion (HypnoBass <-> DJ Mode parity) */
  HX_P_DUB_STYLE,  /* 0 Classic LP, 1 Vowel Yoi, 2 Riddim Comb, 3 Tearout Shift, 4 Neuro Notch, 5 Colour Chord */
  HX_P_DUB_SHAPE,  /* 0 Sine, 1 Sharkfin, 2 Yoi Scoop, 3 Riddim Pluck, 4 Tearout Gun, 5 Saw Down */
  HX_P_DUB_FEEL,   /* 0 Straight, 1 Triplet, 2 Dotted, 3 All */
  HX_P_DUB_DISP,   /* 0..1 8-stage TPT All-Pass Disperser */
  HX_P_DUB_OTT,    /* 0..1 Phase-coherent 3-band LR4 OTT squash */
  HX_P_DUB_METAL,  /* 0..1 Hilbert Bode Frequency Shift + Metallic Sheen */
  HX_P_DUB_CRUSH,  /* 0..1 Yoi Sample-Rate Crush (>180Hz) */
  HX_NUM_PARAMS
};

typedef struct { const char *name; float min, max, def; int stepped; } hx_param_info;

static const hx_param_info hx_param_table[HX_NUM_PARAMS] = {
  {"Key Shift (st)", -12, 12, 0, 1},
  {"Drive", 0, 1, 0, 0}, {"Drive Tone", 0, 1, 0.6f, 0}, {"Drive Chorus", 0, 1, 0, 0}, {"Drive Wet/Dry", 0, 1, 0, 0},
  {"Filter", -1, 1, 0, 0}, {"Filter Mode (Dual/BP/Notch)", 0, 2, 0, 1}, {"Filter Resonance", 0, 1, 0, 0}, {"Filter Wet/Dry", 0, 1, 1, 0},
  {"Knob 4 Mode (Stutter/Dubstep/Pump)", 0, 2, 0, 1},
  {"Knob 4 Depth", 0, 1, 0.5f, 0},
  {"Stutter Time Sync", 0, 1, 0, 1}, {"Stutter Division (1/2..1/32)", 0, 4, 1, 1}, {"Stutter Triplets", 0, 1, 0, 1}, {"Stutter Wet/Dry", 0, 1, 0, 0},
  {"Dub Rate (1/1..1/16)", 0, 4, 2, 1}, {"Dub Sub Boost", 0, 1, 0.5f, 0}, {"Dub Grit", 0, 1, 0.3f, 0}, {"Dub Resonance", 0, 1, 0.4f, 0}, {"Dub Wet/Dry", 0, 1, 0.5f, 0},
  {"Dub Auto Pump", 0, 1, 0, 0}, {"Dub Auto Rest", 0, 1, 0, 0}, {"Dub Auto Vary", 0, 1, 0, 0}, {"Dub Auto Return (Beats 1&3 / Beat 1)", 0, 1, 0, 1},
  {"Pump Division (1/2,1/4,1/8)", 0, 2, 1, 1}, {"Pump Wet/Dry", 0, 1, 0, 0},
  {"Echo Division (1/4,3/16,1/8,1/16)", 0, 3, 2, 1}, {"Echo Free ms (0=sync)", 0, 1900, 0, 0}, {"Echo Feedback", 0, 0.95f, 0.45f, 0}, {"Echo Wet/Dry", 0, 1, 0, 0},
  {"Wash Decay", 0, 1, 0.5f, 0}, {"Wash Shimmer", 0, 1, 0, 0}, {"Wash Wet/Dry", 0, 1, 0, 0},
  {"Auto Mode", 0, 1, 0, 1}, {"Auto Filter", 0, 1, 1, 1}, {"Auto Wash", 0, 1, 1, 1}, {"Auto Echo", 0, 1, 1, 1}, {"Auto Knob4", 0, 1, 1, 1}, {"Auto Drive", 0, 1, 1, 1},
  {"Dub Target (Full/Bass+Drums/Bass/No Vocals)", 0, 3, 0, 1},
  {"Dub Style (LP/Vowel/Comb/Tearout/Notch/Colour)", 0, 5, 0, 1},
  {"Dub Curve (Sine/Sharkfin/Yoi/Riddim/Gun/Saw)", 0, 5, 0, 1},
  {"Dub Feel (Straight/Triplet/Dotted/All)", 0, 3, 0, 1},
  {"Dub Disperser", 0, 1, 0, 0},
  {"Dub OTT Crush", 0, 1, 0, 0},
  {"Dub Metal/Shift", 0, 1, 0, 0},
  {"Dub Yoi Crush", 0, 1, 0, 0}
};

/* ---- biquad (RBJ), TDF2, 2 channels ---- */
enum { HX_LP, HX_HP, HX_BP, HX_NOTCH, HX_LOSHELF, HX_PEAK };
/* k_*: the inputs the coefficients were last computed from. The 16-sample control grid re-sets most filters
 * every chunk with unchanged inputs; skipping that recompute (cosf/sinf/powf) is bit-identical. kok = 0 after
 * the memset in init/reset, so the first set always computes. */
typedef struct { float b0, b1, b2, a1, a2, z1[2], z2[2]; float k_fs, k_f, k_Q, k_g; int k_type, kok; } hx_bq;

static inline void hx_bq_set(hx_bq *q, int type, float fs, float f, float Q, float gdb) {
  float w0, cw, sw, al, a0, A, b0, b1, b2, a1, a2;
  if (q->kok && q->k_type == type && q->k_fs == fs && q->k_f == f && q->k_Q == Q && q->k_g == gdb) return;
  q->k_type = type; q->k_fs = fs; q->k_f = f; q->k_Q = Q; q->k_g = gdb; q->kok = 1;
  if (f < 20.f) f = 20.f;
  if (f > 0.45f * fs) f = 0.45f * fs;
  if (Q < 0.3f) Q = 0.3f;
  w0 = 2.f * HX_PI * f / fs; cw = cosf(w0); sw = sinf(w0); al = sw / (2.f * Q);
  A = powf(10.f, gdb / 40.f);
  switch (type) {
    case HX_LP: b0 = (1 - cw) * .5f; b1 = 1 - cw; b2 = b0; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HX_HP: b0 = (1 + cw) * .5f; b1 = -(1 + cw); b2 = b0; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HX_BP: b0 = al; b1 = 0; b2 = -al; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HX_NOTCH: b0 = 1; b1 = -2 * cw; b2 = 1; a0 = 1 + al; a1 = -2 * cw; a2 = 1 - al; break;
    case HX_LOSHELF: {
      float sA = 2.f * sqrtf(A) * (sw / 2.f) * sqrtf(2.f); /* slope S=1 */
      b0 = A * ((A + 1) - (A - 1) * cw + sA); b1 = 2 * A * ((A - 1) - (A + 1) * cw);
      b2 = A * ((A + 1) - (A - 1) * cw - sA); a0 = (A + 1) + (A - 1) * cw + sA;
      a1 = -2 * ((A - 1) + (A + 1) * cw); a2 = (A + 1) + (A - 1) * cw - sA; break; }
    default: /* PEAK */
      b0 = 1 + al * A; b1 = -2 * cw; b2 = 1 - al * A; a0 = 1 + al / A; a1 = -2 * cw; a2 = 1 - al / A; break;
  }
  q->b0 = b0 / a0; q->b1 = b1 / a0; q->b2 = b2 / a0; q->a1 = a1 / a0; q->a2 = a2 / a0;
}
static inline float hx_bq_run(hx_bq *q, int c, float x) {
  float y = q->b0 * x + q->z1[c];
  q->z1[c] = q->b1 * x - q->a1 * y + q->z2[c];
  q->z2[c] = q->b2 * x - q->a2 * y;
  return y;
}

#define HX_PS_N 32768
#define HX_ECHO_N 524288
#define HX_CH_N 8192
#define HX_FDN_N 32768
#define HX_AP_N 4096
#define HX_DUB_COMB_N 2048

typedef struct { float ic1, ic2; } hx_svf_st;

typedef struct {
  float sr;
  float p[HX_NUM_PARAMS];
  float applied_pitch; /* semitones actually used by the shifter (proof Auto never touches it) */
  double free_beat;    /* internal transport when host is stopped */
  double free_origin;  /* free_beat is origin + samples * rate: no rounding build-up per block */
  long long free_n;
  float free_bpm;
  int ctl_left;        /* samples left in the 16-sample control block */
  double ctl_beat;     /* beat at the start of that block */
  /* pitch */
  float ps_buf[2][HX_PS_N]; int ps_w; float ps_ph[4];
  /* drive */
  hx_bq d_pre, d_post, d_lp; float ch_buf[2][HX_CH_N]; int ch_w; float ch_ph;
  /* filter */
  hx_bq f_a;
  /* knob 4 */
  float gate_g; float stut_ph; hx_bq dub_tgt[8], dub_lp, dub_sub, dub_form; float dub_g;
  /* DJ Mode Dubstep FX expansion states (block-size invariant) */
  float dub_lfo_cur;
  hx_svf_st dub_svf[3][2];    /* 3-band Vowel Formant / Dual Notch / Tearout BP */
  float dub_comb[4][2][HX_DUB_COMB_N]; /* Comb / 4-voice Colour Bass Resonator */
  float dub_comb_lp[4][2];
  int dub_comb_w[4];
  hx_svf_st dub_disp[2][8];   /* 8-stage TPT 2nd-order All-Pass Disperser */
  float dub_h_ax1[2][4], dub_h_ax2[2][4], dub_h_ay1[2][4], dub_h_ay2[2][4];
  float dub_h_bx1[2][4], dub_h_bx2[2][4], dub_h_by1[2][4], dub_h_by2[2][4];
  float dub_h_z1[2], dub_fs_ph;
  hx_bq dub_crush_hp, dub_crush_lp, dub_sub_pass, dub_air_pass, dub_fizz_lp;
  float dub_crush_hold[2], dub_crush_acc;
  hx_bq dub_ott_hi1, dub_ott_hi2, dub_ott_lm1, dub_ott_lm2, dub_ott_lo1, dub_ott_lo2, dub_ott_md1, dub_ott_md2, dub_ott_ap1, dub_ott_ap2;
  float dub_ott_env[3], dub_ott_gain[3];
  float dub_lim_env, dub_mix_sm;
  float dub_dc_x[2], dub_dc_y[2];
  float k_dub_comb, k_dub_ott, k_dub_latk, k_dub_lrel, k_dub_mix, k_dub_dc;
  /* echo */
  float e_buf[2][HX_ECHO_N]; int e_w; float e_d; float e_lp[2];
  /* wash */
  float fdn[4][HX_FDN_N]; int fdn_w[4]; int fdn_len[4]; float fdn_lp[4];
  float ap[2][HX_AP_N]; int ap_w[2]; int ap_len[2];
  float sh_hp1, sh_hp2, sh_x1, sh_x2;
  /* per-sample coefficients scaled to the real sample rate (see hx_sr_coef) */
  float k_dub, k_ed, k_elp, k_fdnlp, k_shhp1, k_shhp2;
  float k_gate;        /* Stutter gate smoother (6 ms), set once per sample rate */
  float fdn_g[4];      /* Wash feedback gain per line, recomputed only when Decay changes */
  float fdn_g_dec;     /* the Decay value fdn_g was computed for (-1 = not yet) */
} hx_hypnotizer;

static inline void hx_svf_step(hx_svf_st *st, float x, float g, float k, float *lp, float *bp, float *hp) {
  float a1 = 1.f / (1.f + g * (g + k));
  float a2 = g * a1;
  float a3 = g * a2;
  float v3 = x - st->ic2;
  float v1 = a1 * st->ic1 + a2 * v3;
  float v2 = st->ic2 + a2 * st->ic1 + a3 * v3;
  st->ic1 = 2.f * v1 - st->ic1;
  st->ic2 = 2.f * v2 - st->ic2;
  *lp = v2; *bp = v1; *hp = x - k * v1 - v2;
}

static inline float hx_dub_mseg(int shape, float ph, float amt) {
  ph -= floorf(ph);
  if (shape == 0) return 0.5f + 0.5f * amt * sinf(2.f * HX_PI * ph);
  {
    float v;
    if (shape == 1) { /* Sharkfin */
      v = ph < 0.22f ? (ph / 0.22f) : (1.f - (ph - 0.22f) / 0.78f) * (1.f - (ph - 0.22f) / 0.78f);
    } else if (shape == 2) { /* Yoi Scoop */
      if (ph < 0.16f) v = 0.5f - 0.5f * cosf(HX_PI * (ph / 0.16f));
      else if (ph < 0.52f) { float t = (ph - 0.16f) / 0.36f; v = 0.82f - 0.28f * sinf(HX_PI * t) + 0.18f * (1.f - t); }
      else { float t = (ph - 0.52f) / 0.48f; v = 0.82f * (1.f - t) * (1.f - t); }
    } else if (shape == 3) { /* Riddim Pluck */
      v = ph < 0.03f ? (ph / 0.03f) : expf(-5.8f * (ph - 0.03f));
    } else if (shape == 4) { /* Tearout Gun */
      if (ph < 0.025f) v = ph / 0.025f;
      else if (ph < 0.42f) v = expf(-8.5f * (ph - 0.025f));
      else if (ph < 0.46f) v = (ph - 0.42f) / 0.04f;
      else if (ph < 0.86f) v = expf(-7.5f * (ph - 0.46f));
      else v = 0.f;
    } else { /* Saw Down */
      v = 1.f - ph;
    }
    return 0.5f * (1.f - amt) + amt * v;
  }
}

/* Everything but the parameters: the host may read those (to save the song) while the audio thread clears. */
static inline void hx_hypnotizer_clear(hx_hypnotizer *s, float sr) {
  static const int L[4] = {1087, 1283, 1511, 1699};
  const size_t p0 = offsetof(hx_hypnotizer, p), p1 = p0 + sizeof s->p;
  int i;
  memset(s, 0, p0);
  memset((char *)s + p1, 0, sizeof(*s) - p1);
  /* 8 kHz .. 768 kHz; anything else (0, negative, NaN, Inf, absurd) falls back to 44.1 kHz */
  s->sr = (sr > 8000.f && sr <= 768000.f) ? sr : 44100.f;
  for (i = 0; i < 4; i++) { s->ps_ph[i] = 0.25f * (float)i; s->fdn_len[i] = (int)(L[i] * s->sr / 44100.f); if (s->fdn_len[i] >= HX_FDN_N) s->fdn_len[i] = HX_FDN_N - 1; }
  s->ap_len[0] = (int)(142 * s->sr / 44100.f); s->ap_len[1] = (int)(107 * s->sr / 44100.f);
  for (i = 0; i < 2; i++) { if (s->ap_len[i] >= HX_AP_N) s->ap_len[i] = HX_AP_N - 1; if (s->ap_len[i] < 1) s->ap_len[i] = 1; }
  s->k_gate = 1.f - expf(-1.f / (0.006f * s->sr));
  s->fdn_g_dec = -1.f;
  s->dub_g = 1.f; s->gate_g = 1.f;
  s->k_dub = hx_sr_coef(0.01f, s->sr); s->k_ed = hx_sr_coef(0.001f, s->sr); s->k_elp = hx_sr_coef(0.4f, s->sr);
  s->k_fdnlp = hx_sr_coef(0.45f, s->sr); s->k_shhp1 = hx_sr_coef(0.2f, s->sr); s->k_shhp2 = hx_sr_coef(0.01f, s->sr);
  s->k_dub_comb = hx_sr_coef(0.68f, s->sr); s->k_dub_ott = hx_sr_coef(0.02f, s->sr);
  s->k_dub_latk = 1.f - expf(-1.f / (0.0003f * s->sr)); s->k_dub_lrel = 1.f - expf(-1.f / (0.040f * s->sr));
  s->k_dub_mix = 1.f - expf(-1.f / (0.008f * s->sr)); s->k_dub_dc = hx_sr_pole(0.997f, s->sr);
  for (i = 0; i < 3; i++) { s->dub_ott_env[i] = -60.f; s->dub_ott_gain[i] = 1.f; }
  hx_bq_set(&s->dub_crush_hp, HX_HP, s->sr, 180.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_crush_lp, HX_LP, s->sr, 6800.f, 0.80f, 0.f);
  hx_bq_set(&s->dub_sub_pass, HX_LP, s->sr, 135.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_air_pass, HX_HP, s->sr, 6800.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_fizz_lp,  HX_LP, s->sr, 10200.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_hi1, HX_HP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_hi2, HX_HP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_lm1, HX_LP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_lm2, HX_LP, s->sr, 2500.f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_lo1, HX_LP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_lo2, HX_LP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_md1, HX_HP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_md2, HX_HP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_ap1, HX_LP, s->sr, 88.3f, 0.7071f, 0.f);
  hx_bq_set(&s->dub_ott_ap2, HX_HP, s->sr, 88.3f, 0.7071f, 0.f);
}

static inline void hx_hypnotizer_init(hx_hypnotizer *s, float sr) {
  int i;
  for (i = 0; i < HX_NUM_PARAMS; i++) s->p[i] = hx_param_table[i].def;
  hx_hypnotizer_clear(s, sr);
}

/* Clear every DSP buffer/state but keep the user's parameters (CLAP reset(), transport jumps). */
static inline void hx_hypnotizer_clear_state(hx_hypnotizer *s) { hx_hypnotizer_clear(s, s->sr); }

/* NaN-safe: a NaN (e.g. from a corrupt automation value) clamps to the low end instead of passing through */
static inline float hx_clampf(float x, float a, float b) { return x != x ? a : (x < a ? a : (x > b ? b : x)); }
static inline float hx_cubic(float y0, float y1, float y2, float y3, float t) {
  float a = -0.5f * y0 + 1.5f * y1 - 1.5f * y2 + 0.5f * y3;
  float b = y0 - 2.5f * y1 + 2.f * y2 - 0.5f * y3;
  float c = -0.5f * y0 + 0.5f * y2;
  return ((a * t + b) * t + c) * t + y1;
}
static inline float hx_softclip(float x) {
  float a = fabsf(x);
  if (!(a == a)) return 0.f;
  if (a <= 0.9f) return x;
  a = 0.9f + 0.1f * tanhf((a - 0.9f) * 10.f);
  return x < 0 ? -a : a;
}
static inline float hx_wrap1(float x) { return x - floorf(x); }
static inline float hx_mix(float dry, float wet, float m) { return dry + (wet - dry) * m; }
/* 0.5+0.5*sin(2pi*beat/period + ph) */
static inline float hx_slow(double beat, float period, float ph) { return 0.5f + 0.5f * sinf(2.f * HX_PI * (float)fmod(beat / period, 1.0) + ph); }

/* 4-grain Hann-windowed, cubic-interpolated stereo pitch shifter. Always records input. */
/* W and inc (window and grain phase step) only depend on the sample rate and the Pitch knob, so the
 * caller computes them once per chunk (hx_pitch_k) instead of a powf every sample. */
static inline void hx_pitch_k(hx_hypnotizer *s, float st, float *W_out, float *inc_out) {
  float W = hx_clampf(0.05f * s->sr, 512.f, 8192.f), ratio = powf(2.f, st / 12.f);
  *W_out = W; *inc_out = (1.f - ratio) / W;
}
static inline void hx_pitch(hx_hypnotizer *s, float st, float W, float inc, float *l, float *r) {
  float in[2], out[2] = {0, 0}; int g, c;
  in[0] = *l; in[1] = *r;
  s->ps_buf[0][s->ps_w] = in[0]; s->ps_buf[1][s->ps_w] = in[1];
  if (fabsf(st) < 1e-4f) { s->ps_w = (s->ps_w + 1) & (HX_PS_N - 1); return; } /* zero-latency passthrough */
  for (g = 0; g < 4; g++) {
    float ph = s->ps_ph[g], d = ph * W + 2.f, rp = (float)s->ps_w - d, win = 0.5f - 0.5f * cosf(2.f * HX_PI * ph);
    int i0 = (int)floorf(rp); float fr = rp - (float)i0;
    for (c = 0; c < 2; c++) {
      const float *b = s->ps_buf[c];
      out[c] += win * hx_cubic(b[(i0 - 1) & (HX_PS_N - 1)], b[i0 & (HX_PS_N - 1)], b[(i0 + 1) & (HX_PS_N - 1)], b[(i0 + 2) & (HX_PS_N - 1)], fr);
    }
    ph += inc; ph -= floorf(ph); s->ps_ph[g] = ph;
  }
  s->ps_w = (s->ps_w + 1) & (HX_PS_N - 1);
  *l = out[0] * 0.5f; *r = out[1] * 0.5f;
}

/* 8-bar Call-and-Response + End-of-Phrase Triplet Turnaround stepped LFO cycle (in beats). */
static inline float hx_dubstep_auto_cyc(double beat0, float vary) {
  int phrase = (int)floor(beat0 / 32.0);
  int bar_in_phrase = ((int)floor(beat0 / 4.0)) & 7; /* 0..7 */
  float b = (float)fmod(beat0, 4.0);
  int pat;
  if (b < 0.f) b += 4.f;
  pat = vary < 0.25f ? 0 : (((phrase * 3 + 1) & 3));

  /* Bar 8 (index 7): Big 8-bar climax triplet turnaround + breath-in */
  if (bar_in_phrase == 7) {
    if (b < 0.5f) return 4.0f;       /* 1/1 kick */
    if (b < 2.0f) return 0.3333f;    /* 1/8T rolling triplet */
    if (b < 2.5f) return 4.0f;       /* 1/1 snare crack on beat 3 */
    if (b < 3.0f) return 0.25f;      /* 1/16 push */
    if (b < 3.65f) return 0.1667f;   /* 1/16T rapid turnaround fill */
    return 2.0f;                     /* 1/2 breath-in before Bar 1 */
  }
  /* Bar 4 (index 3): 4-bar end-of-phrase pump & turnaround */
  if (bar_in_phrase == 3) {
    if (b < 0.5f) return 4.0f;
    if (b < 2.0f) return (pat & 1) ? 0.6667f : 0.5f; /* 1/4T or 1/8 */
    if (b < 2.5f) return 4.0f;       /* snare space */
    if (b < 3.25f) return 0.3333f;   /* 1/8T triplet bounce */
    return 0.25f;                    /* 1/16 end-of-phrase pump */
  }
  if (pat == 0) { /* Classic Half-Time Call & Response */
    if (b < 0.5f) return 4.0f;
    if (bar_in_phrase == 0) return b < 2.0f ? 1.0f : (b < 2.5f ? 4.0f : (b < 3.25f ? 1.0f : 0.5f));
    if (bar_in_phrase == 1) return b < 2.0f ? 0.5f : (b < 2.5f ? 4.0f : (b < 3.5f ? 0.5f : 0.3333f));
    if (bar_in_phrase == 2) return b < 2.0f ? 0.5f : (b < 2.5f ? 4.0f : (b < 3.0f ? 0.3333f : 0.25f));
    if (bar_in_phrase == 4) return b < 2.0f ? 0.3333f : (b < 2.5f ? 4.0f : 0.5f);
    if (bar_in_phrase == 5) return b < 1.5f ? 0.6667f : (b < 2.5f ? 4.0f : (b < 3.25f ? 0.3333f : 0.25f));
    return b < 2.0f ? 0.25f : (b < 2.5f ? 4.0f : (b < 3.25f ? 0.3333f : 0.1667f));
  }
  if (pat == 1) { /* Riddim / Triplet Bounce */
    if (b < 0.5f) return 4.0f;
    if (b < 2.0f) return bar_in_phrase >= 4 ? 0.3333f : 0.6667f;
    if (b < 2.5f) return 4.0f;
    if (b < 3.25f) return 0.3333f;
    return bar_in_phrase >= 4 ? 0.25f : 0.5f;
  }
  if (pat == 2) { /* Snare-Lead Escalation */
    if (b < 1.0f) return 2.0f;
    if (b < 1.5f) return 0.5f;
    if (b < 2.0f) return 0.25f;      /* accelerate into Beat 3 snare */
    if (b < 2.75f) return 4.0f;      /* cut open on Beat 3 snare */
    return b < 3.5f ? 0.3333f : 0.25f;
  }
  /* Pattern 3: Heavy Sub Drop */
  if (b < 2.5f) return b < 1.0f ? 4.0f : 1.0f;
  if (b < 3.25f) return 0.5f;
  return bar_in_phrase >= 4 ? 0.25f : 0.3333f;
}

static inline void hx_process_chunk(hx_hypnotizer *s, const float *iL, const float *iR, float *oL, float *oR,
                                    int n, float bpm, double beat0, double ctl_beat, int playing) {
  const float *P = s->p, sr = s->sr;
  const float bps = bpm / 60.f; /* beats per second */
  const double bpsamp = (double)bps / (double)sr;
  float pitch = P[HX_P_PITCH];
  float drive = P[HX_P_DRIVE], tone = P[HX_P_DRIVE_TONE], chor = P[HX_P_DRIVE_CHORUS], dmix = P[HX_P_DRIVE_MIX];
  float f = P[HX_P_FILTER], fres = P[HX_P_FILTER_RES], fmix = P[HX_P_FILTER_MIX];
  int fmode = (int)(P[HX_P_FILTER_MODE] + 0.5f), mode = (int)(P[HX_P_K4_MODE] + 0.5f);
  float amt = P[HX_P_K4_AMOUNT];
  float emix = P[HX_P_ECHO_MIX], efb = P[HX_P_ECHO_FB], wmix = P[HX_P_WASH_MIX], wdec = P[HX_P_WASH_DECAY];
  float kmix, ecenter;
  /* Dubstep filter / delay coefficients: they depend only on the chunk LFO, Resonance and the sample rate,
   * so they are set once per chunk below instead of a tanf / powf per sample (bit-identical). */
  float dv_bg[3] = {0.f, 0.f, 0.f}, dr_df = 0.f, dt_g = 0.f, dn_g1 = 0.f, dn_g2 = 0.f, dd_g = 0.f, dc_df[4] = {0.f, 0.f, 0.f, 0.f};
  int dr_d0 = 0, dc_d0[4] = {0, 0, 0, 0};
  int i, c, k;
  (void)playing;
  if (mode < 0) mode = 0; if (mode > 2) mode = 2;
  kmix = mode == 0 ? P[HX_P_STUT_MIX] : (mode == 1 ? P[HX_P_DUB_MIX] : P[HX_P_PUMP_MIX]);
  /* ---- Auto Mode: modulates everything but pitch ---- */
  if (P[HX_P_AUTO_ON] > 0.5f) {
    if (P[HX_P_AUTO_FILTER] > 0.5f) { f = hx_clampf(f + 0.7f * sinf(2.f * HX_PI * (float)fmod(ctl_beat / 32.0, 1.0)), -1.f, 1.f); if (fmix < 1.f) fmix = 1.f; }
    if (P[HX_P_AUTO_WASH] > 0.5f) { float a = 0.45f * hx_slow(ctl_beat, 16.f, 0.f); if (wmix < a) wmix = a; if (wdec < 0.6f) wdec = 0.6f; }
    if (P[HX_P_AUTO_ECHO] > 0.5f) { float a = 0.4f * hx_slow(ctl_beat, 16.f, HX_PI * 0.5f); if (emix < a) emix = a; if (efb < 0.45f) efb = 0.45f; }
    if (P[HX_P_AUTO_KNOB4] > 0.5f) { float a = 0.5f * hx_slow(ctl_beat, 16.f, HX_PI); if (kmix < a) kmix = a; }
    if (P[HX_P_AUTO_DRIVE] > 0.5f) { float a = 0.6f * hx_slow(ctl_beat, 16.f, 1.5f * HX_PI); if (dmix < a) dmix = a; if (drive < 0.4f) drive = 0.4f; }
  }
  s->applied_pitch = pitch; /* never modified by Auto */
  float ps_W, ps_inc; /* per-chunk constants, hoisted out of the per-sample loop (bit-identical) */
  hx_pitch_k(s, pitch, &ps_W, &ps_inc);
  const float d_g = 1.f + 8.f * drive, d_norm = tanhf(d_g * 0.5f + 0.5f);

  /* ---- per-chunk coefficient setup ---- */
  if (dmix > 0.f) {
    float db = 6.f * drive;
    hx_bq_set(&s->d_pre, HX_LOSHELF, sr, 165.f, 0.707f, db);
    hx_bq_set(&s->d_post, HX_LOSHELF, sr, 165.f, 0.707f, -db);
    hx_bq_set(&s->d_lp, HX_LP, sr, 2500.f * powf(7.f, tone), 0.707f, 0.f);
  }
  {
    int active = fmix > 0.f && (fmode != 0 || fabsf(f) > 0.02f);
    if (active) {
      float Q = 0.707f + fres * 8.f;
      if (fmode == 0) {
        if (f < 0) hx_bq_set(&s->f_a, HX_LP, sr, 80.f * powf(250.f, 1.f + f), Q, 0);
        else hx_bq_set(&s->f_a, HX_HP, sr, 20.f * powf(400.f, f), Q, 0);
      } else {
        float fc = 80.f * powf(100.f, 0.5f * (f + 1.f));
        hx_bq_set(&s->f_a, fmode == 1 ? HX_BP : HX_NOTCH, sr, fc, Q, 0);
      }
    }
  }
  {
    static const float dub_beats[5] = {4.f, 2.f, 1.f, 0.5f, 0.25f};
    static const float dub_trip[5]  = {2.666667f, 1.333333f, 0.666667f, 0.333333f, 0.166667f};
    static const float dub_dot[5]   = {6.f, 3.f, 1.5f, 0.75f, 0.375f};
    if (mode == 1 && kmix > 0.f) {
      int di = (int)(P[HX_P_DUB_DIV] + 0.5f);
      int feel = (int)(P[HX_P_DUB_FEEL] + 0.5f);
      int dshape = (int)(P[HX_P_DUB_SHAPE] + 0.5f);
      float cyc, ph, lfo;
      if (di < 0) di = 0; if (di > 4) di = 4;
      cyc = (feel == 1) ? dub_trip[di] : (feel == 2 ? dub_dot[di] : dub_beats[di]);
      if ((P[HX_P_AUTO_ON] > 0.5f && P[HX_P_AUTO_KNOB4] > 0.5f) || P[HX_P_DUB_AUTO_VARY] > 0.05f) {
        cyc = hx_dubstep_auto_cyc(ctl_beat, P[HX_P_DUB_AUTO_VARY]);
      }
      ph = (float)fmod(ctl_beat / cyc, 1.0);
      if (ph < 0.f) ph += 1.f;
      lfo = hx_dub_mseg(dshape, ph, amt);
      s->dub_lfo_cur = lfo;
      { int tg = (int)(P[HX_P_DUB_TARGET] + 0.5f); int q; /* Linkwitz-Riley (2x Butterworth) crossovers: flat-magnitude, phase-coherent */
        float fl = tg == 1 ? 380.f : (tg == 2 ? 220.f : 1200.f), fh = tg == 3 ? 4500.f : fl;
        for (q = 0; q < 2; q++) { hx_bq_set(&s->dub_tgt[q], HX_LP, sr, fl, 0.707f, 0.f); hx_bq_set(&s->dub_tgt[2 + q], HX_HP, sr, fh, 0.707f, 0.f);
          hx_bq_set(&s->dub_tgt[4 + q], HX_HP, sr, 1200.f, 0.707f, 0.f); hx_bq_set(&s->dub_tgt[6 + q], HX_LP, sr, 4500.f, 0.707f, 0.f); } }
      hx_bq_set(&s->dub_lp, HX_LP, sr, 150.f * powf(40.f, lfo), 0.9f + P[HX_P_DUB_RES] * 10.f, 0.f);
      hx_bq_set(&s->dub_sub, HX_LOSHELF, sr, 60.f, 0.707f, 9.f * P[HX_P_DUB_SUB]);
      hx_bq_set(&s->dub_form, HX_PEAK, sr, 600.f + 750.f * lfo, 2.6f, 4.f + 9.f * P[HX_P_DUB_GRIT]);
      { const int dstyle = (int)(P[HX_P_DUB_STYLE] + 0.5f);
        if (dstyle == 1) { /* Talking Vowel: 3 formant band gains */
          static const float vf[5][3] = {
            {420.f,  860.f, 2450.f}, {720.f, 1380.f, 2750.f},
            {480.f, 1980.f, 3050.f}, {320.f, 2450.f, 3350.f}, {380.f, 780.f, 2400.f}
          };
          float vow = hx_clampf(lfo * 4.f, 0.f, 3.999f);
          int v0 = (int)vow, v1 = v0 + 1, b; float fr = vow - (float)v0;
          for (b = 0; b < 3; b++) {
            float bf = hx_clampf(vf[v0][b] + (vf[v1][b] - vf[v0][b]) * fr, 90.f, 0.42f * sr);
            dv_bg[b] = tanf(HX_PI * bf / sr);
          }
        } else if (dstyle == 2) { /* Riddim comb delay */
          float cf = 115.f * powf(8.5f, lfo);
          float d_s = hx_clampf(sr / cf, 6.f, (float)(HX_DUB_COMB_N - 4));
          dr_d0 = (int)d_s; dr_df = d_s - (float)dr_d0;
        } else if (dstyle == 3) { /* Tearout band-pass */
          float fc = hx_clampf(220.f * powf(20.f, lfo), 110.f, 0.40f * sr);
          dt_g = tanf(HX_PI * fc / sr);
        } else if (dstyle == 4) { /* Neuro double notch */
          float fc = hx_clampf(140.f * powf(22.f, lfo), 80.f, 0.40f * sr);
          dn_g1 = tanf(HX_PI * fc / sr);
          dn_g2 = tanf(HX_PI * hx_clampf(fc * 2.25f, 120.f, 0.42f * sr) / sr);
        } else if (dstyle > 4) { /* Colour Bass resonator delays */
          static const float c_hz[4] = {174.61f, 207.65f, 261.63f, 392.00f}; /* F3, Ab3, C4, G4 (Fmin9) */
          float pitch_mul = 1.f + 0.5f * (lfo - 0.5f); int r;
          for (r = 0; r < 4; r++) {
            float d_s = hx_clampf(sr / (c_hz[r] * pitch_mul), 8.f, (float)(HX_DUB_COMB_N - 4));
            dc_d0[r] = (int)d_s; dc_df[r] = d_s - (float)dc_d0[r];
          }
        }
        if (hx_clampf(P[HX_P_DUB_DISP], 0.f, 1.f) > 0.001f) { /* disperser all-pass */
          float dfreq = 180.f + 900.f * lfo;
          dd_g = tanf(HX_PI * hx_clampf(dfreq, 80.f, 0.40f * sr) / sr);
        }
      }
    }
  }
  { static const float eb[4] = {1.f, 0.75f, 0.5f, 0.25f}; int ed = (int)(P[HX_P_ECHO_DIV] + 0.5f);
    if (ed < 0) ed = 0; if (ed > 3) ed = 3;
    ecenter = P[HX_P_ECHO_FREE_MS] > 1.f ? P[HX_P_ECHO_FREE_MS] * 0.001f * sr : eb[ed] * (60.f / (bpm > 20.f ? bpm : 20.f)) * sr;
    ecenter = hx_clampf(ecenter, 32.f, 2.f * sr > (float)(HX_ECHO_N - 8) ? (float)(HX_ECHO_N - 8) : 2.f * sr);
  }

  /* Wash feedback gains depend only on Decay and the sample rate: recompute when Decay moves, not per sample */
  if (wdec != s->fdn_g_dec) {
    float rt60 = 0.4f * powf(20.f, wdec);
    for (k = 0; k < 4; k++) s->fdn_g[k] = powf(10.f, -3.f * (float)s->fdn_len[k] / (sr * rt60));
    s->fdn_g_dec = wdec;
  }
  for (i = 0; i < n; i++) {
    float l = iL[i], r = iR[i], x[2];
    if (!(fabsf(l) < 1e30f)) l = 0.f;
    if (!(fabsf(r) < 1e30f)) r = 0.f;
    double beat = beat0 + (double)i * bpsamp + 1e-8; /* same side of exact step edges for any block size */
    /* 1. Key shift */
    hx_pitch(s, pitch, ps_W, ps_inc, &l, &r);
    x[0] = l; x[1] = r;
    /* 2. Drive */
    if (dmix > 0.f) {
      float lfo = sinf(s->ch_ph), dry[2], w[2];
      float dl = 0.012f * sr + chor * 0.004f * sr * lfo, dr = 0.012f * sr - chor * 0.004f * sr * lfo;
      float ds[2]; ds[0] = dl; ds[1] = dr;
      s->ch_ph += 2.f * HX_PI * 0.4f / sr; if (s->ch_ph > 2.f * HX_PI) s->ch_ph -= 2.f * HX_PI;
      for (c = 0; c < 2; c++) {
        float v, rp, fr; int i0;
        dry[c] = x[c];
        v = hx_bq_run(&s->d_pre, c, x[c]);
        v = tanhf(v * d_g) / d_norm * 0.9f;
        v = hx_bq_run(&s->d_post, c, v);
        v = hx_bq_run(&s->d_lp, c, v);
        s->ch_buf[c][s->ch_w] = v;
        rp = (float)s->ch_w - ds[c]; i0 = (int)floorf(rp); fr = rp - (float)i0;
        w[c] = s->ch_buf[c][i0 & (HX_CH_N - 1)] * (1.f - fr) + s->ch_buf[c][(i0 + 1) & (HX_CH_N - 1)] * fr;
        w[c] = v * (1.f - 0.5f * chor) + w[c] * 0.5f * chor;
      }
      s->ch_w = (s->ch_w + 1) & (HX_CH_N - 1);
      for (c = 0; c < 2; c++) x[c] = hx_mix(dry[c], w[c], dmix);
    }
    /* 3. Filter */
    if (fmix > 0.f && (fmode != 0 || fabsf(f) > 0.02f)) {
      for (c = 0; c < 2; c++) x[c] = hx_mix(x[c], hx_bq_run(&s->f_a, c, x[c]), fmix);
    }
    /* 4. Knob 4 */
    if (kmix > 0.f) {
      if (mode == 0) { /* Stutter */
        static const float db[5] = {2.f, 1.f, 0.5f, 0.25f, 0.125f};
        float ph, depth, tgt;
        int di = (int)(P[HX_P_STUT_DIV] + 0.5f);
        if (di < 0) di = 0; if (di > 4) di = 4;
        if (P[HX_P_STUT_SYNC] > 0.5f) { /* locked to even beat divisions (+ triplets) */
          float cyc = db[di]; if (P[HX_P_STUT_TRIP] > 0.5f) cyc *= 2.f / 3.f;
          ph = (float)fmod(beat > 0 ? beat / cyc : 0.0, 1.0); depth = amt;
        } else { /* default smooth sweep: free rate follows the knob */
          s->stut_ph += (1.f + 15.f * amt) / sr; s->stut_ph -= floorf(s->stut_ph);
          ph = s->stut_ph; depth = hx_clampf(amt * 1.5f, 0.f, 1.f);
        }
        tgt = ph < 0.5f ? 1.f : 1.f - depth;
        s->gate_g += (tgt - s->gate_g) * s->k_gate;
        for (c = 0; c < 2; c++) x[c] = hx_mix(x[c], x[c] * s->gate_g, kmix);
      } else if (mode == 1) { /* Dubstep Audio-Track FX Engine */
        float gg = 1.f, bp = (float)fmod(beat > 0 ? beat : 0.0, 4.0), gr = 1.f + 6.f * P[HX_P_DUB_GRIT];
        float pump = P[HX_P_DUB_AUTO_PUMP];
        int dstyle = (int)(P[HX_P_DUB_STYLE] + 0.5f);
        float d_disp = hx_clampf(P[HX_P_DUB_DISP], 0.f, 1.f);
        float d_ott  = hx_clampf(P[HX_P_DUB_OTT], 0.f, 1.f);
        float d_met  = hx_clampf(P[HX_P_DUB_METAL], 0.f, 1.f);
        float d_crsh = hx_clampf(P[HX_P_DUB_CRUSH], 0.f, 1.f);
        float lfo = s->dub_lfo_cur;
        float dres = hx_clampf(P[HX_P_DUB_RES], 0.f, 1.f);
        if (pump > 0.f) {
          int ret = P[HX_P_DUB_AUTO_RETURN] > 0.5f;
          float hit = ret ? 0.f : (bp >= 2.f ? 2.f : 0.f), rec = ret ? 2.f : 1.f, t = (bp - hit) / rec;
          gg = 1.f - pump * (1.f - (t > 1.f ? 1.f : t));
        }
        if (bp > 3.5f) gg *= 1.f - P[HX_P_DUB_AUTO_REST];
        s->dub_g += (gg - s->dub_g) * s->k_dub;
        int tg = (int)(P[HX_P_DUB_TARGET] + 0.5f);
        float proc[2], rest_b[2];
        for (c = 0; c < 2; c++) {
          float tgt = x[c], rest = 0.f;
          if (tg != 0) {
            float lo = hx_bq_run(&s->dub_tgt[1], c, hx_bq_run(&s->dub_tgt[0], c, x[c]));
            float hi = hx_bq_run(&s->dub_tgt[3], c, hx_bq_run(&s->dub_tgt[2], c, x[c]));
            if (tg == 3) {
              float md = x[c]; int q;
              for (q = 4; q < 8; q++) md = hx_bq_run(&s->dub_tgt[q], c, md);
              tgt = lo + hi; rest = md;
            } else { tgt = lo; rest = hi; }
          }
          proc[c] = tgt; rest_b[c] = rest;
        }
        /* Optional Yoi Sample-Rate Crush strictly on >180Hz + 7.2kHz anti-imaging vocal LP */
        if (d_crsh > 0.001f || dstyle == 1) {
          float cr = d_crsh > 0.001f ? d_crsh : 0.20f * P[HX_P_DUB_GRIT];
          if (cr > 0.001f) {
            float hi0 = hx_bq_run(&s->dub_crush_hp, 0, proc[0]);
            float hi1 = hx_bq_run(&s->dub_crush_hp, 1, proc[1]);
            float lo0 = proc[0] - hi0, lo1 = proc[1] - hi1;
            float rstep = (1700.f + (1.f - cr) * 8200.f) / sr;
            s->dub_crush_acc += rstep;
            if (s->dub_crush_acc >= 1.f) {
              s->dub_crush_acc -= floorf(s->dub_crush_acc);
              s->dub_crush_hold[0] = hi0; s->dub_crush_hold[1] = hi1;
            }
            float y0 = hx_bq_run(&s->dub_crush_lp, 0, s->dub_crush_hold[0]);
            float y1 = hx_bq_run(&s->dub_crush_lp, 1, s->dub_crush_hold[1]);
            proc[0] = lo0 + hx_mix(hi0, y0, cr * 0.78f);
            proc[1] = lo1 + hx_mix(hi1, y1, cr * 0.78f);
          }
        }
        /* Parallel clean sub (<135Hz) & air (>6.8kHz) taps so DJ Vowel/Comb/Tearout never muffle hats or lose club weight! */
        float sub_p[2] = {0.f, 0.f}, air_p[2] = {0.f, 0.f};
        int enhanced = (dstyle > 0 || d_ott > 0.001f || d_disp > 0.001f || d_met > 0.001f || d_crsh > 0.001f);
        if (enhanced) {
          float sub_m = 0.5f * (hx_bq_run(&s->dub_sub_pass, 0, proc[0]) + hx_bq_run(&s->dub_sub_pass, 1, proc[1]));
          float sub_scale = 0.78f + 0.22f * P[HX_P_DUB_SUB];
          sub_p[0] = sub_p[1] = sub_m * sub_scale; /* clean mono club kick+sub split AROUND OTT */
          air_p[0] = hx_bq_run(&s->dub_air_pass, 0, proc[0]) * 0.58f; /* crisp parallel air/hats */
          air_p[1] = hx_bq_run(&s->dub_air_pass, 1, proc[1]) * 0.58f;
          /* High-pass wet sculpting input above 135Hz when enhanced styles run so combs, Bode shift & OTT never cancel, detune, or pump on kick+sub! */
          if (dstyle > 0) {
            proc[0] -= sub_m;
            proc[1] -= sub_m;
          }
        }
        /* Style-specific Dubstep Bass Sculpting on Audio Tracks (RMS level-matched to dry!) */
        if (dstyle == 0) { /* Classic LP Wobble (bit-identical default path) */
          for (c = 0; c < 2; c++) {
            float v = tanhf(proc[c] * gr) / sqrtf(gr);
            v = hx_bq_run(&s->dub_lp, c, v);
            v = hx_bq_run(&s->dub_sub, c, v);
            v = hx_bq_run(&s->dub_form, c, v);
            proc[c] = v;
          }
        } else if (dstyle == 1) { /* Talking Vowel Formant Yoi (O->A->E->I->U articulated vocal peaks, presence-boosted) */
          float fk = 0.25f - 0.13f * dres;
          for (c = 0; c < 2; c++) {
            float v = tanhf(proc[c] * (gr * 1.25f)) / sqrtf(gr);
            float o = 0.f; int b;
            for (b = 0; b < 3; b++) {
              float bg = dv_bg[b];
              float lp, bpo, hp;
              hx_svf_step(&s->dub_svf[b][c], v, bg, fk, &lp, &bpo, &hp);
              o += bpo * (b == 0 ? 1.55f : (b == 1 ? 2.65f : 2.15f));
            }
            proc[c] = tanhf(0.32f * v + 2.25f * o);
          }
        } else if (dstyle == 2) { /* Riddim Metallic Comb (wobble-swept damped Comb-, loudness-matched) */
          int d0 = dr_d0; float df = dr_df;
          float fb = -(0.34f + 0.52f * dres);
          int w = s->dub_comb_w[0];
          int r0 = (w - d0) & (HX_DUB_COMB_N - 1), r1 = (r0 - 1) & (HX_DUB_COMB_N - 1);
          for (c = 0; c < 2; c++) {
            float v = tanhf(proc[c] * (gr * 1.15f)) / sqrtf(gr);
            float dc = s->dub_comb[0][c][r0] + (s->dub_comb[0][c][r1] - s->dub_comb[0][c][r0]) * df;
            s->dub_comb_lp[0][c] += s->k_dub_comb * (dc - s->dub_comb_lp[0][c]);
            float y = tanhf((v + s->dub_comb_lp[0][c] * fb) * 1.25f);
            s->dub_comb[0][c][w] = y;
            proc[c] = y * 1.12f;
          }
          s->dub_comb_w[0] = (w + 1) & (HX_DUB_COMB_N - 1);
        } else if (dstyle == 3) { /* Tearout Screamer (Resonant BP + Wavefold + Hilbert Freq Shift, loudness-matched) */
          float g = dt_g, fk = 0.58f - 0.40f * dres;
          for (c = 0; c < 2; c++) {
            float v = proc[c] * (1.2f + 2.6f * P[HX_P_DUB_GRIT]);
            v = hx_mix(tanhf(v), sinf(hx_clampf(v, -2.5f, 2.5f) * 1.25f), 0.38f * P[HX_P_DUB_GRIT]);
            float lp, bpo, hp;
            hx_svf_step(&s->dub_svf[0][c], v, g, fk, &lp, &bpo, &hp);
            proc[c] = tanhf((0.42f * v + 1.30f * bpo) * 1.15f);
          }
        } else if (dstyle == 4) { /* Neuro Double-Notch Reese Movement */
          float g1 = dn_g1, g2 = dn_g2;
          float nk = 1.15f - 0.95f * dres;
          for (c = 0; c < 2; c++) {
            float v = tanhf(proc[c] * (gr * 1.25f) + 0.15f * P[HX_P_DUB_GRIT] * proc[c] * proc[c]) / sqrtf(gr);
            float lp, bpo, hp;
            hx_svf_step(&s->dub_svf[0][c], v, g1, nk, &lp, &bpo, &hp);
            hx_svf_step(&s->dub_svf[1][c], lp + hp, g2, nk, &lp, &bpo, &hp);
            proc[c] = (lp + hp) * 1.25f;
          }
        } else { /* Colour Bass 4-Voice Tuned Minor-9 Chord Resonator (wide lush stereo, loudness-matched) */
          float cl = 0.f, cr = 0.f; int r;
          for (r = 0; r < 4; r++) {
            int d0 = dc_d0[r]; float df = dc_df[r];
            int w = s->dub_comb_w[r];
            int r0 = (w - d0) & (HX_DUB_COMB_N - 1), r1 = (r0 - 1) & (HX_DUB_COMB_N - 1);
            for (c = 0; c < 2; c++) {
              float dc = s->dub_comb[r][c][r0] + (s->dub_comb[r][c][r1] - s->dub_comb[r][c][r0]) * df;
              s->dub_comb_lp[r][c] += s->k_dub_comb * (dc - s->dub_comb_lp[r][c]);
              float y = tanhf(proc[c] * 0.30f + s->dub_comb_lp[r][c] * (0.86f + 0.08f * dres));
              s->dub_comb[r][c][w] = y;
              if (c == 0) cl += y * ((r & 1) ? 0.22f : 0.65f);
              else cr += y * ((r & 1) ? 0.65f : 0.22f);
            }
            s->dub_comb_w[r] = (w + 1) & (HX_DUB_COMB_N - 1);
          }
          proc[0] = hx_mix(proc[0], cl * 1.15f, 0.78f);
          proc[1] = hx_mix(proc[1], cr * 1.15f, 0.78f);
        }
        /* Optional 8-Stage TPT All-Pass Disperser (laser phase smear on audio tracks!) */
        if (d_disp > 0.001f) {
          float dg = dd_g;
          float dk = 1.f / (1.2f + 2.2f * d_disp);
          int st;
          float dl = proc[0], dr = proc[1];
          for (st = 0; st < 8; st++) {
            float lp, bpo, hp;
            hx_svf_step(&s->dub_disp[0][st], dl, dg, dk, &lp, &bpo, &hp); dl = dl - 2.f * dk * bpo;
            hx_svf_step(&s->dub_disp[1][st], dr, dg, dk, &lp, &bpo, &hp); dr = dr - 2.f * dk * bpo;
          }
          proc[0] = hx_mix(proc[0], dl, d_disp);
          proc[1] = hx_mix(proc[1], dr, d_disp);
        }
        /* Optional Hilbert Bode Linear Frequency Shifter (Metallic Sheen / Tearout Shift) */
        if (d_met > 0.001f || dstyle == 3) {
          static const float ha2[4] = {0.47940087f, 0.87621849f, 0.97659759f, 0.99749926f};
          static const float hb2[4] = {0.16175850f, 0.73302893f, 0.94534970f, 0.99059916f};
          float mamt = dstyle == 3 ? hx_clampf(0.45f + d_met * 0.55f, 0.f, 1.f) : d_met;
          float fhz = (18.f + 135.f * mamt) * (0.4f + 0.9f * lfo);
          s->dub_fs_ph += fhz / sr; s->dub_fs_ph -= floorf(s->dub_fs_ph);
          float cs = cosf(2.f * HX_PI * s->dub_fs_ph), sn = sinf(2.f * HX_PI * s->dub_fs_ph);
          int p;
          for (c = 0; c < 2; c++) {
            float xi = proc[c], xq = s->dub_h_z1[c];
            s->dub_h_z1[c] = proc[c];
            for (p = 0; p < 4; p++) {
              float yi = ha2[p] * (s->dub_h_ay2[c][p] - xi) + s->dub_h_ax2[c][p];
              s->dub_h_ax2[c][p] = s->dub_h_ax1[c][p]; s->dub_h_ax1[c][p] = xi;
              s->dub_h_ay2[c][p] = s->dub_h_ay1[c][p]; s->dub_h_ay1[c][p] = yi;
              xi = yi;
              float yq = hb2[p] * (s->dub_h_by2[c][p] - xq) + s->dub_h_bx2[c][p];
              s->dub_h_bx2[c][p] = s->dub_h_bx1[c][p]; s->dub_h_bx1[c][p] = xq;
              s->dub_h_by2[c][p] = s->dub_h_by1[c][p]; s->dub_h_by1[c][p] = yq;
              xq = yq;
            }
            proc[c] = hx_mix(proc[c], xi * cs - xq * sn, mamt * 0.65f);
          }
        }
        /* Optional Phase-Coherent 3-Band LR4 OTT Squash on the Mid/High Dubstep Body (sub splits around OTT!) */
        if (d_ott > 0.001f) {
          proc[0] = hx_bq_run(&s->dub_fizz_lp, 0, proc[0]);
          proc[1] = hx_bq_run(&s->dub_fizz_lp, 1, proc[1]);
          float hi_l = hx_bq_run(&s->dub_ott_hi2, 0, hx_bq_run(&s->dub_ott_hi1, 0, proc[0]));
          float hi_r = hx_bq_run(&s->dub_ott_hi2, 1, hx_bq_run(&s->dub_ott_hi1, 1, proc[1]));
          hi_l = hx_bq_run(&s->dub_ott_ap1, 0, hi_l) + hx_bq_run(&s->dub_ott_ap2, 0, hi_l);
          hi_r = hx_bq_run(&s->dub_ott_ap1, 1, hi_r) + hx_bq_run(&s->dub_ott_ap2, 1, hi_r);
          float lm_l = hx_bq_run(&s->dub_ott_lm2, 0, hx_bq_run(&s->dub_ott_lm1, 0, proc[0]));
          float lm_r = hx_bq_run(&s->dub_ott_lm2, 1, hx_bq_run(&s->dub_ott_lm1, 1, proc[1]));
          float lo_l = hx_bq_run(&s->dub_ott_lo2, 0, hx_bq_run(&s->dub_ott_lo1, 0, lm_l));
          float lo_r = hx_bq_run(&s->dub_ott_lo2, 1, hx_bq_run(&s->dub_ott_lo1, 1, lm_r));
          float md_l = hx_bq_run(&s->dub_ott_md2, 0, hx_bq_run(&s->dub_ott_md1, 0, lm_l));
          float md_r = hx_bq_run(&s->dub_ott_md2, 1, hx_bq_run(&s->dub_ott_md1, 1, lm_r));
          float pk[3] = {fmaxf(fabsf(lo_l), fabsf(lo_r)), fmaxf(fabsf(md_l), fabsf(md_r)), fmaxf(fabsf(hi_l), fabsf(hi_r))};
          int b;
          for (b = 0; b < 3; b++) {
            float db = 20.f * log10f(pk[b] + 1e-6f);
            float tc = (db > s->dub_ott_env[b]) ? (1.f / (0.015f * sr)) : (1.f / (0.16f * sr));
            s->dub_ott_env[b] += hx_clampf(tc, 0.0001f, 0.5f) * (db - s->dub_ott_env[b]);
            float env = s->dub_ott_env[b], g_db = 0.f;
            float up_cap = (b == 2) ? 13.0f : (b == 1 ? 18.f : 10.f);
            float bias = (b == 1) ? 3.5f : (b == 2 ? 4.2f : 0.f);
            if (env > -64.f) {
              if (env > -18.f) g_db = -(env + 18.f) * 0.85f;
              else if (env < -28.f) g_db = hx_clampf((-28.f - env) * 0.65f, 0.f, up_cap);
            }
            float glin = powf(10.f, ((g_db + bias) * d_ott) / 20.f);
            s->dub_ott_gain[b] += s->k_dub_ott * (glin - s->dub_ott_gain[b]);
          }
          proc[0] = (lo_l * s->dub_ott_gain[0] + md_l * s->dub_ott_gain[1] + hi_l * s->dub_ott_gain[2]) * 1.48f;
          proc[1] = (lo_r * s->dub_ott_gain[0] + md_r * s->dub_ott_gain[1] + hi_r * s->dub_ott_gain[2]) * 1.48f;
        }
        /* Re-inject untouched mono club kick+sub (<135Hz) + crisp air AFTER OTT so kick/sub never pump or get comb-cancelled! */
        if (dstyle > 0) {
          float body_g = (dstyle == 1) ? 1.12f : ((dstyle == 5) ? 1.24f : 0.90f);
          proc[0] = proc[0] * body_g + sub_p[0] + air_p[0];
          proc[1] = proc[1] * body_g + sub_p[1] + air_p[1];
        }
        /* DC Blocker + True-Peak Safety Limiter + 8ms De-Click Mix Crossfade on enhanced DJ Dubstep FX */
        if (enhanced) {
          for (c = 0; c < 2; c++) {
            float v = proc[c];
            float dc = v - s->dub_dc_x[c] + s->k_dub_dc * s->dub_dc_y[c];
            s->dub_dc_x[c] = v; s->dub_dc_y[c] = dc; proc[c] = dc;
          }
          float pk = fmaxf(fabsf(proc[0]), fabsf(proc[1]));
          float tgt = pk > 0.78f ? pk : 0.78f;
          float co = (tgt > s->dub_lim_env) ? s->k_dub_latk : s->k_dub_lrel;
          s->dub_lim_env += co * (tgt - s->dub_lim_env);
          float lg = s->dub_lim_env > 0.78f ? (0.78f / s->dub_lim_env) : 1.f;
          proc[0] *= lg; proc[1] *= lg;
          s->dub_mix_sm += s->k_dub_mix * (kmix - s->dub_mix_sm);
          for (c = 0; c < 2; c++) x[c] = hx_mix(x[c], proc[c] * s->dub_g + rest_b[c], s->dub_mix_sm);
        } else {
          s->dub_mix_sm = kmix;
          for (c = 0; c < 2; c++) x[c] = hx_mix(x[c], proc[c] * s->dub_g + rest_b[c], kmix);
        }
      } else { /* Pump: BPM-synced saw sidechain duck */
        static const float pb[3] = {2.f, 1.f, 0.5f};
        int pi = (int)(P[HX_P_PUMP_DIV] + 0.5f); float ph, g;
        if (pi < 0) pi = 0; if (pi > 2) pi = 2;
        ph = (float)fmod(beat > 0 ? beat / pb[pi] : 0.0, 1.0);
        g = 1.f - amt * (1.f - ph);
        for (c = 0; c < 2; c++) x[c] = hx_mix(x[c], x[c] * g, kmix);
      }
    }
    /* 5. Echo: BPM-synced ping-pong dub delay */
    {
      float rd[2], rp, fr; int i0;
      if (s->e_d < 1.f) s->e_d = ecenter; else s->e_d += (ecenter - s->e_d) * s->k_ed;
      for (c = 0; c < 2; c++) {
        rp = (float)s->e_w - s->e_d; i0 = (int)floorf(rp); fr = rp - (float)i0;
        rd[c] = s->e_buf[c][i0 & (HX_ECHO_N - 1)] * (1.f - fr) + s->e_buf[c][(i0 + 1) & (HX_ECHO_N - 1)] * fr;
        s->e_lp[c] += s->k_elp * (rd[c] - s->e_lp[c]);
      }
      float ein = (emix > 0.f) ? (0.5f * (x[0] + x[1])) : 0.f;
      s->e_buf[0][s->e_w] = ein + efb * s->e_lp[1];
      s->e_buf[1][s->e_w] = efb * s->e_lp[0];
      if (!(fabsf(s->e_buf[0][s->e_w]) < 1e30f)) s->e_buf[0][s->e_w] = 0.f;
      if (!(fabsf(s->e_buf[1][s->e_w]) < 1e30f)) s->e_buf[1][s->e_w] = 0.f;
      s->e_w = (s->e_w + 1) & (HX_ECHO_N - 1);
      if (emix > 0.f) { x[0] += emix * rd[0]; x[1] += emix * rd[1]; }
    }
    /* 6. Wash: Schroeder allpass diffusion + 4-line Hadamard FDN, airy shimmer */
    {
      float in = (wmix > 0.f) ? (0.25f * (x[0] + x[1])) : 0.f, d[4], fb[4], wl, wr, mono, sh;
      for (k = 0; k < 2; k++) {
        float v = s->ap[k][s->ap_w[k]], nin = in - 0.5f * v;
        if (!(fabsf(nin) < 1e30f)) nin = 0.f;
        s->ap[k][s->ap_w[k]] = nin; in = v + 0.5f * nin;
        if (++s->ap_w[k] >= s->ap_len[k]) s->ap_w[k] = 0;
      }
      for (k = 0; k < 4; k++) { float o = s->fdn[k][s->fdn_w[k]]; s->fdn_lp[k] += s->k_fdnlp * (o - s->fdn_lp[k]); d[k] = s->fdn_lp[k]; }
      fb[0] = 0.5f * (d[0] + d[1] + d[2] + d[3]); fb[1] = 0.5f * (d[0] - d[1] + d[2] - d[3]);
      fb[2] = 0.5f * (d[0] + d[1] - d[2] - d[3]); fb[3] = 0.5f * (d[0] - d[1] - d[2] + d[3]);
      for (k = 0; k < 4; k++) {
        float fn = in + s->fdn_g[k] * fb[k];
        if (!(fabsf(fn) < 1e30f)) fn = 0.f;
        s->fdn[k][s->fdn_w[k]] = fn;
        if (++s->fdn_w[k] >= s->fdn_len[k]) s->fdn_w[k] = 0;
      }
      wl = d[0] + d[2]; wr = d[1] + d[3]; mono = 0.5f * (wl + wr);
      /* shimmer: high-passed full-wave rectification doubles frequencies (octave-up air) */
      s->sh_hp1 += s->k_shhp1 * (mono - s->sh_hp1); sh = fabsf(mono - s->sh_hp1);
      s->sh_hp2 += s->k_shhp2 * (sh - s->sh_hp2); sh -= s->sh_hp2;
      sh *= 2.f * P[HX_P_WASH_SHIMMER];
      if (wmix > 0.f) { x[0] += wmix * (wl + sh); x[1] += wmix * (wr + sh); }
    }
    oL[i] = hx_softclip(x[0]); oR[i] = hx_softclip(x[1]);
  }
}

/* Start of the free-running transport segment; restarts it when the tempo changes. */
static inline double hx_free_origin(hx_hypnotizer *s, float bpm) {
  if (bpm != s->free_bpm) { s->free_origin = s->free_beat; s->free_n = 0; s->free_bpm = bpm; }
  return s->free_origin;
}

/* Process a block. No allocations. in/out may alias. */
static inline void hx_hypnotizer_process(hx_hypnotizer *s, const float *inL, const float *inR, float *outL, float *outR,
                                         int num_frames, float host_bpm, double host_beat, int is_playing) {
  int pos = 0;
  /* tempo 20..999 BPM; NaN or below 20 means "no tempo" (120), Inf or absurdly fast is held at 999.
   * An Inf tempo (or a NaN / Inf song position, below) made the beat position non-finite, which left
   * the Dubstep engine silent until the next reset. */
  float bpm = host_bpm > 20.f ? (host_bpm < 999.f ? host_bpm : 999.f) : 120.f;
  const double bpsamp = (double)bpm / 60.0 / (double)s->sr;
  if (!(fabs(host_beat) < 1e15)) host_beat = 0.0; /* NaN / Inf song position */
  const double origin = is_playing ? host_beat : hx_free_origin(s, bpm);
  const long long n0 = is_playing ? 0 : s->free_n;
  double beat = origin + (double)n0 * bpsamp;
  while (pos < num_frames) {
    /* The 16-sample control grid carries over between calls, so output does not depend on block size. */
    if (s->ctl_left <= 0) { s->ctl_left = 16; s->ctl_beat = beat; }
    int n = num_frames - pos > s->ctl_left ? s->ctl_left : num_frames - pos;
    hx_process_chunk(s, inL + pos, inR + pos, outL + pos, outR + pos, n, bpm, beat, s->ctl_beat + 1e-8, is_playing);
    s->ctl_left -= n;
    pos += n;
    beat = origin + (double)(n0 + pos) * bpsamp;
  }
  s->free_beat = beat; /* keeps running so Auto/sync still move when the host is stopped */
  if (is_playing) s->free_bpm = 0.f; /* re-anchor when the host stops */
  else s->free_n = n0 + num_frames;
}

#endif
