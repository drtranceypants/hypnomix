/*
 * HypnoHarmony — Real-Time Polyphonic Sidechain Chord Detector & Smart Voice-Leading Brain
 *
 * - 4x anti-aliased decimation (48kHz -> 12kHz) + 2048-pt Radix-2 FFT = 5.86 Hz bin resolution!
 * - Gaussian pitch-class kernel splatting (continuous semitone mapping, normalized per pitch class)
 * - Bass-weighted pitch-class profile (50..220 Hz extra root weight for bass+guitar tracking)
 * - 48 chord templates (12 roots x Maj, Min, Dom7, Min7) with forward-only HMM hysteresis
 * - Live MIDI Chord Detector + Smart Diatonic/Chord Voice-Leading Interval Mapper
 * - 100% lock-free, zero heap allocations.
 */
#ifndef HH_CHORD_DETECTOR_H
#define HH_CHORD_DETECTOR_H

#include <math.h>
#include <stdint.h>
#include <string.h>
#include "hh_params.h"
#include "hh_pitch_engine.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define HH_FFT_N 2048
#define HH_DECIM 4
#define HH_DECIM_HOP 128 /* 128 decimated samples = 512 input samples = 10.6ms @ 48kHz */

/* Scale pitch-class bitmasks (bit 0 = root) */
static const uint16_t hh_scale_masks[HH_SCALE_COUNT] = {
  0x0AB5u, /* Major:      0,2,4,5,7,9,11 */
  0x05ADu, /* Minor:      0,2,3,5,7,8,10 */
  0x09ADu, /* Harm Min:   0,2,3,5,7,8,11 */
  0x06ADu, /* Dorian:     0,2,3,5,7,9,10 */
  0x06B5u, /* Mixolydian: 0,2,4,5,7,9,10 */
  0x0295u, /* Pent Maj:   0,2,4,7,9 */
  0x04A9u, /* Pent Min:   0,3,5,7,10 */
  0x04E9u  /* Blues:      0,3,5,6,7,10 */
};

#ifndef HH_KEY_FIT_W
#define HH_KEY_FIT_W 0.045f
#endif

/* 4 chord qualities: 0=Maj, 1=Min, 2=Dom7, 3=Min7 */
static const int hh_chord_tones[4][4] = {
  {0, 4, 7, 12}, /* Major triad */
  {0, 3, 7, 12}, /* Minor triad */
  {0, 4, 7, 10}, /* Dom 7 */
  {0, 3, 7, 10}  /* Min 7 */
};

typedef struct {
  float sr;
  float dec_sr;
  int   decim;            /* dynamic decimation factor (~12kHz target for 5.86 Hz resolution at all SRs) */
  hh_biquad aa_lp;        /* anti-aliasing filter before decimation */
  int   dec_cnt;

  float sc_ring[HH_FFT_N];
  int   sc_wr;
  int   hop_cnt;

  float re[HH_FFT_N];
  float im[HH_FFT_N];
  float hann[HH_FFT_N];

  /* Precomputed bin -> primary & neighbor pitch-class Gaussian splat weights */
  int8_t  bin_pc0[HH_FFT_N / 2];
  int8_t  bin_pc1[HH_FFT_N / 2];
  float   bin_w0[HH_FFT_N / 2];
  float   bin_w1[HH_FFT_N / 2];
  uint8_t bin_is_bass[HH_FFT_N / 2];

  float chroma[12];
  float bass_chroma[12];
  float key_chroma[12];

  int   chord_root;       /* 0..11, -1 if none */
  int   chord_qual;       /* 0..3 */
  float chord_conf;
  int   cand_root;
  int   cand_qual;
  int   cand_frames;

  int   auto_key;
  int   auto_scale;       /* 0=Maj, 1=Min */
  float sc_rms;
} hh_chord_detector;

static inline void hh_cd_init(hh_chord_detector *cd, float sr) {
  memset(cd, 0, sizeof *cd);
  cd->sr = (sr >= 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  cd->decim = (int)floorf(cd->sr / 12000.0f + 0.5f);
  if (cd->decim < 1) cd->decim = 1;
  cd->hop_cnt = HH_DECIM_HOP / 8; /* between two looks at the pitch (every 128 samples at 48 kHz), so both never fall in one small block */
  cd->dec_sr = cd->sr / (float)cd->decim;
  hh_bq_set_lp(&cd->aa_lp, cd->sr, cd->dec_sr * 0.38f, 0.707f);
  cd->chord_root = -1;
  cd->cand_root = -1;
  cd->auto_key = 10;  /* Bb */
  cd->auto_scale = 1; /* Minor */

  for (int i = 0; i < HH_FFT_N; i++) {
    cd->hann[i] = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)i / (float)HH_FFT_N));
  }
  for (int k = 0; k < HH_FFT_N / 2; k++) {
    float f = (float)k * cd->dec_sr / (float)HH_FFT_N;
    if (f < 50.0f || f > 2100.0f) {
      cd->bin_pc0[k] = -1;
      cd->bin_pc1[k] = -1;
      cd->bin_w0[k] = 0.0f;
      cd->bin_w1[k] = 0.0f;
      cd->bin_is_bass[k] = 0;
    } else {
      float midi = 69.0f + 12.0f * log2f(f / 440.0f);
      int m0 = (int)floorf(midi);
      float frac = midi - (float)m0; /* 0..1 between m0 and m0+1 */
      float w0 = expf(-0.5f * (frac / 0.36f) * (frac / 0.36f));
      float w1 = expf(-0.5f * ((1.0f - frac) / 0.36f) * ((1.0f - frac) / 0.36f));
      /* Normalize octave density (1/f weighting so bass/mid octaves aren't drowned by upper harmonics) */
      float oct_w = 180.0f / (f + 90.0f);
      cd->bin_pc0[k] = (int8_t)((m0 % 12 + 12) % 12);
      cd->bin_pc1[k] = (int8_t)(((m0 + 1) % 12 + 12) % 12);
      cd->bin_w0[k] = w0 * oct_w;
      cd->bin_w1[k] = w1 * oct_w;
      cd->bin_is_bass[k] = (f <= 220.0f) ? 1u : 0u;
    }
  }
}

/* In-place Radix-2 Cooley-Tukey FFT */
static inline void hh_fft_2048(float *re, float *im) {
  int n = HH_FFT_N;
  for (int i = 1, j = 0; i < n; i++) {
    int bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      float tr = re[i]; re[i] = re[j]; re[j] = tr;
      float ti = im[i]; im[i] = im[j]; im[j] = ti;
    }
  }
  for (int len = 2; len <= n; len <<= 1) {
    float ang = -2.0f * (float)M_PI / (float)len;
    float wlen_r = cosf(ang), wlen_i = sinf(ang);
    int half = len >> 1;
    /* the turning factor outside, the blocks inside: each factor is worked out once, not once per block */
    float wr = 1.0f, wi = 0.0f;
    for (int j = 0; j < half; j++) {
      for (int u = j; u < n; u += len) {
        int v = u + half;
        float vr = re[v] * wr - im[v] * wi;
        float vi = re[v] * wi + im[v] * wr;
        re[v] = re[u] - vr;
        im[v] = im[u] - vi;
        re[u] += vr;
        im[u] += vi;
      }
      float nwr = wr * wlen_r - wi * wlen_i;
      wi = wr * wlen_i + wi * wlen_r;
      wr = nwr;
    }
  }
}

static inline void hh_cd_analyze(hh_chord_detector *cd, float sens, float smooth, float bass_weight) {
  float energy = 0.0f;
  for (int i = 0; i < HH_FFT_N; i++) {
    float s = cd->sc_ring[(cd->sc_wr + i) & (HH_FFT_N - 1)];
    energy += s * s;
    cd->re[i] = s * cd->hann[i];
    cd->im[i] = 0.0f;
  }
  float rms = sqrtf(energy / (float)HH_FFT_N);
  cd->sc_rms += (rms - cd->sc_rms) * 0.25f;

  float gate = 0.0008f + (1.0f - sens) * 0.015f;
  if (rms < gate) {
    cd->chord_conf *= 0.92f;
    return;
  }

  hh_fft_2048(cd->re, cd->im);

  float raw_c[12] = {0};
  float raw_b[12] = {0};
  for (int k = 1; k < HH_FFT_N / 2; k++) {
    int pc0 = cd->bin_pc0[k];
    if (pc0 < 0) continue;
    int pc1 = cd->bin_pc1[k];
    float mag = sqrtf(cd->re[k] * cd->re[k] + cd->im[k] * cd->im[k]);
    /* Power^1.3 sharpens real tonal peaks over broadband strum noise */
    float pwr = mag * sqrtf(mag + 1e-6f);
    raw_c[pc0] += pwr * cd->bin_w0[k];
    raw_c[pc1] += pwr * cd->bin_w1[k];
    if (cd->bin_is_bass[k]) {
      raw_b[pc0] += pwr * cd->bin_w0[k];
      raw_b[pc1] += pwr * cd->bin_w1[k];
    }
  }

  float sum_c = 1e-12f, sum_b = 1e-12f;
  for (int p = 0; p < 12; p++) { sum_c += raw_c[p] * raw_c[p]; sum_b += raw_b[p] * raw_b[p]; }
  float inv_c = 1.0f / sqrtf(sum_c), inv_b = 1.0f / sqrtf(sum_b);

  float alpha = 0.45f - smooth * 0.34f;
  for (int p = 0; p < 12; p++) {
    float nc = raw_c[p] * inv_c;
    float nb = raw_b[p] * inv_b;
    cd->chroma[p] += (nc - cd->chroma[p]) * alpha;
    cd->bass_chroma[p] += (nb - cd->bass_chroma[p]) * alpha;
    /* True ~12-second musical key integration (doesn't chase individual chords in C-F-G!) */
    cd->key_chroma[p] += (nc - cd->key_chroma[p]) * 0.0009f;
  }

  /* Key fit: chords whose notes belong to the song's key get a small edge. This settles chords with
   * no clear 3rd (power chords, sus2 pads) and stops a loud bass note's 5th harmonic (a major 3rd,
   * two octaves up) from turning the tonic minor chord major. Clear evidence still wins (V major in minor). */
  uint16_t key_mask = 0;
  {
    uint16_t sm = cd->auto_scale ? 0x05ADu /* natural minor 0,2,3,5,7,8,10 */ : 0x0AB5u /* major */;
    for (int p = 0; p < 12; p++) if (sm & (1u << p)) key_mask |= (uint16_t)(1u << ((p + cd->auto_key) % 12));
  }

  /* Score 48 chord templates (12 roots x 4 qualities) with bass weighting & HMM stay-bonus */
  int best_r = 0, best_q = 0;
  float best_score = -1e9f;
  for (int r = 0; r < 12; r++) {
    for (int q = 0; q < 4; q++) {
      float tpl[12] = {0};
      tpl[r] = 1.0f;
      tpl[(r + hh_chord_tones[q][1]) % 12] = 0.85f;
      tpl[(r + hh_chord_tones[q][2]) % 12] = 0.88f;
      if (q >= 2) tpl[(r + hh_chord_tones[q][3]) % 12] = 0.65f;

      float dot = 0.0f, norm = 0.0f;
      for (int p = 0; p < 12; p++) {
        dot += cd->chroma[p] * tpl[p];
        norm += tpl[p] * tpl[p];
      }
      float score = dot / sqrtf(norm);
      score += bass_weight * 0.36f * cd->bass_chroma[r];
      if (q >= 2) score -= 0.07f; /* require clear 7th energy to prefer 7th over clean triad */
      {
        int third = (r + hh_chord_tones[q][1]) % 12;
        int fifth = (r + hh_chord_tones[q][2]) % 12;
        float fit = 0.0f;
        fit += (key_mask & (1u << r))     ? 0.0f : -1.0f;
        /* in a minor key the V chord's raised 3rd (harmonic minor leading note) is in key too */
        int v_major = cd->auto_scale && r == (cd->auto_key + 7) % 12 && third == (cd->auto_key + 11) % 12;
        fit += ((key_mask & (1u << third)) || v_major) ? 1.0f : -1.0f;
        fit += (key_mask & (1u << fifth)) ? 0.0f : -0.5f;
        if (q >= 2) fit += (key_mask & (1u << ((r + hh_chord_tones[q][3]) % 12))) ? 0.0f : -0.5f;
        score += HH_KEY_FIT_W * fit;
      }
      if (cd->chord_root >= 0) {
        if (r == cd->chord_root && q == cd->chord_qual) {
          score += 0.06f + smooth * 0.13f;
        } else {
          int dist = (r - cd->chord_root + 12) % 12;
          if (dist == 5 || dist == 7 || dist == 3 || dist == 4 || dist == 8 || dist == 9) {
            score += 0.02f;
          }
        }
      }
      if (score > best_score) {
        best_score = score;
        best_r = r;
        best_q = q;
      }
    }
  }

  int min_frames = 4 + (int)(smooth * 10.0f); /* 4..14 hops (~42..150ms) anti-jitter hysteresis */
  if (best_r == cd->cand_root && best_q == cd->cand_qual) {
    cd->cand_frames++;
  } else {
    cd->cand_root = best_r;
    cd->cand_qual = best_q;
    cd->cand_frames = 1;
  }
  if (cd->chord_root < 0 || cd->cand_frames >= min_frames) {
    cd->chord_root = cd->cand_root;
    cd->chord_qual = cd->cand_qual;
  }
  cd->chord_conf = hh_clampf((best_score - 0.30f) * 1.4f, 0.0f, 1.0f);

  static const float maj_p[12] = {1.0f,0.1f,0.6f,0.1f,0.8f,0.65f,0.1f,0.9f,0.1f,0.65f,0.1f,0.5f};
  static const float min_p[12] = {1.0f,0.1f,0.6f,0.85f,0.1f,0.65f,0.1f,0.9f,0.65f,0.1f,0.6f,0.2f};
  float bk = -1e9f;
  for (int k = 0; k < 12; k++) {
    float smaj = 0.0f, smin = 0.0f;
    for (int p = 0; p < 12; p++) {
      float v = cd->key_chroma[(k + p) % 12];
      smaj += v * maj_p[p];
      smin += v * min_p[p];
    }
    if (smaj > bk) { bk = smaj; cd->auto_key = k; cd->auto_scale = 0; }
    if (smin > bk) { bk = smin; cd->auto_key = k; cd->auto_scale = 1; }
  }
}

/* Start key detection from the user's Key/Scale; real evidence takes over within ~12 s */
static inline void hh_cd_seed_key(hh_chord_detector *cd, int key, int minor) {
  static const float maj_p[12] = {1.0f,0.1f,0.6f,0.1f,0.8f,0.65f,0.1f,0.9f,0.1f,0.65f,0.1f,0.5f};
  static const float min_p[12] = {1.0f,0.1f,0.6f,0.85f,0.1f,0.65f,0.1f,0.9f,0.65f,0.1f,0.6f,0.2f};
  const float *pr = minor ? min_p : maj_p;
  for (int p = 0; p < 12; p++) cd->key_chroma[(key + p) % 12] = 0.30f * pr[p];
  cd->auto_key = key;
  cd->auto_scale = minor ? 1 : 0;
}

static inline void hh_cd_push(hh_chord_detector *cd, float sc_mono, float sens, float smooth, float bass_weight) {
  float filt = hh_bq_tick(&cd->aa_lp, sc_mono);
  if (++cd->dec_cnt >= cd->decim) {
    cd->dec_cnt = 0;
    cd->sc_ring[cd->sc_wr] = filt;
    cd->sc_wr = (cd->sc_wr + 1) & (HH_FFT_N - 1);
    if (++cd->hop_cnt >= HH_DECIM_HOP) {
      cd->hop_cnt = 0;
      hh_cd_analyze(cd, sens, smooth, bass_weight);
    }
  }
}

/* Detect chord from currently held MIDI notes (128-bit bitmask) */
static inline int hh_detect_midi_chord(const uint8_t midi_held[16], int *out_root, int *out_qual) {
  int pcs[12] = {0};
  int lowest = 128, count = 0;
  for (int k = 0; k < 128; k++) {
    if (midi_held[k >> 3] & (1u << (k & 7))) {
      pcs[k % 12] = 1;
      if (k < lowest) lowest = k;
      count++;
    }
  }
  if (count == 0) return 0;
  if (count == 1) {
    *out_root = lowest % 12;
    *out_qual = 0;
    return 1;
  }
  int best_r = lowest % 12, best_q = 0, best_s = -100;
  for (int r = 0; r < 12; r++) {
    if (!pcs[r]) continue;
    for (int q = 0; q < 4; q++) {
      int s = 0;
      s += pcs[r] ? 3 : -2;
      s += pcs[(r + hh_chord_tones[q][1]) % 12] ? 3 : -2;
      s += pcs[(r + hh_chord_tones[q][2]) % 12] ? 2 : -1;
      if (q >= 2) s += pcs[(r + hh_chord_tones[q][3]) % 12] ? 2 : -2;
      if (r == (lowest % 12)) s += 2;
      if (s > best_s) { best_s = s; best_r = r; best_q = q; }
    }
  }
  *out_root = best_r;
  *out_qual = best_q;
  return 1;
}

/* Compute smooth semitone shift for a harmony voice given sung MIDI note, interval, scale & active chord */
static inline float hh_compute_interval_st(
  float sung_midi,
  int interval_mode,
  int key,
  int scale_idx,
  int chord_root,
  int chord_qual,
  int use_chord
) {
  if (interval_mode == HH_INT_UNISON)   return 0.0f;
  if (interval_mode == HH_INT_OCT_UP)   return 12.0f;
  if (interval_mode == HH_INT_OCT_DOWN) return -12.0f;

  int sung_int = (int)floorf(sung_midi + 0.5f);
  uint16_t mask = hh_scale_masks[scale_idx < 0 ? 0 : (scale_idx >= HH_SCALE_COUNT ? 0 : scale_idx)];

  uint16_t cmask = 0;
  if (use_chord && chord_root >= 0) {
    int q = (chord_qual < 0 || chord_qual > 3) ? 0 : chord_qual;
    cmask |= (uint16_t)(1u << (chord_root % 12));
    cmask |= (uint16_t)(1u << ((chord_root + hh_chord_tones[q][1]) % 12));
    cmask |= (uint16_t)(1u << ((chord_root + hh_chord_tones[q][2]) % 12));
    if (q >= 2) cmask |= (uint16_t)(1u << ((chord_root + hh_chord_tones[q][3]) % 12));
  }

  if (interval_mode >= HH_INT_CHORD_LOW && interval_mode <= HH_INT_CHORD_TOP) {
    uint16_t target_mask = (cmask != 0) ? cmask : mask;
    int dir = (interval_mode == HH_INT_CHORD_LOW) ? -1 : 1;
    /* Distinct chord-tone ranks (1, 2, 3) above min-3rd guarantee Mid/High/Top NEVER collide! */
    int target_rank = (interval_mode == HH_INT_CHORD_LOW)  ? 1 :
                      (interval_mode == HH_INT_CHORD_MID)  ? 1 :
                      (interval_mode == HH_INT_CHORD_HIGH) ? 2 : 3;
    int found = 0;
    for (int st = 3; st <= 19; st++) {
      int cand = sung_int + dir * st;
      int pc = (cmask != 0) ? ((cand % 12 + 12) % 12) : (((cand - key) % 12 + 12) % 12);
      if (target_mask & (1u << pc)) {
        if (++found >= target_rank) return (float)(dir * st);
      }
    }
    return (dir > 0) ? 4.0f : -3.0f;
  }

  int steps = 0;
  switch (interval_mode) {
    case HH_INT_LOW_6TH:  steps = -5; break;
    case HH_INT_LOW_5TH:  steps = -4; break;
    case HH_INT_LOW_4TH:  steps = -3; break;
    case HH_INT_LOW_3RD:  steps = -2; break;
    case HH_INT_HIGH_3RD: steps = +2; break;
    case HH_INT_HIGH_4TH: steps = +3; break;
    case HH_INT_HIGH_5TH: steps = +4; break;
    case HH_INT_HIGH_6TH: steps = +5; break;
    default: return 0.0f;
  }

  int dir = (steps > 0) ? 1 : -1;
  int abs_steps = (steps > 0) ? steps : -steps;
  int cur = sung_int;
  int moved = 0;
  for (int guard = 0; guard < 24 && moved < abs_steps; guard++) {
    cur += dir;
    int rel_pc = ((cur - key) % 12 + 12) % 12;
    if (mask & (1u << rel_pc)) moved++;
  }

  if (cmask != 0) {
    int c_pc = (cur % 12 + 12) % 12;
    if (!(cmask & (1u << c_pc))) {
      int up_pc = ((cur + 1) % 12 + 12) % 12;
      int dn_pc = ((cur - 1) % 12 + 12) % 12;
      if (cmask & (1u << up_pc)) cur += 1;
      else if (cmask & (1u << dn_pc)) cur -= 1;
    }
  }

  return (float)(cur - sung_int);
}

/* Pitch-class mask of a chord (0 when no chord) */
static inline uint16_t hh_chord_mask(int chord_root, int chord_qual) {
  if (chord_root < 0) return 0;
  int q = (chord_qual < 0 || chord_qual > 3) ? 0 : chord_qual;
  uint16_t m = (uint16_t)(1u << (chord_root % 12));
  m |= (uint16_t)(1u << ((chord_root + hh_chord_tones[q][1]) % 12));
  m |= (uint16_t)(1u << ((chord_root + hh_chord_tones[q][2]) % 12));
  if (q >= 2) m |= (uint16_t)(1u << ((chord_root + hh_chord_tones[q][3]) % 12));
  return m;
}

/*
 * Voice leading, the way real backing singers move: keep a shared chord note when the chord
 * still has it, otherwise step to the nearest chord note, while staying on the voice's side
 * of the lead (at least a minor 3rd away) and off the notes the other voices already sing.
 *   base_st  = the plain interval for this voice (semitones from the sung note)
 *   last_abs = the note this voice sang before (-1 = none)
 *   vl       = 0 (always the plain interval) .. 1 (move as little as possible)
 * Returns the interval in semitones. O(26) per decision; called only when the context changes.
 */
static inline int hh_voice_lead_pick(int sung_int, int base_st, uint16_t cmask, int last_abs,
                                     const int *taken, int ntaken, float vl) {
  if (cmask == 0 || base_st == 0 || vl <= 0.001f) return base_st;
  int up = base_st > 0;
  int lo = up ? 3 : -16, hi = up ? 16 : -3;
  float best_cost = 1e9f;
  int best = base_st;
  for (int st = lo; st <= hi; st++) {
    int cand = sung_int + st;
    int pc = ((cand % 12) + 12) % 12;
    if (!(cmask & (1u << pc))) continue;
    float role = fabsf((float)(st - base_st));
    float move = (last_abs >= 0) ? fabsf((float)(cand - last_abs)) : role;
    float cost = (1.0f - vl) * role + vl * move;
    if (st == 12 || st == -12) cost += 2.0f;            /* an octave of the lead is a double, not a harmony */
    for (int t = 0; t < ntaken; t++) if (taken[t] == cand) { cost += 6.0f; break; }
    if (st == base_st) cost -= 0.25f;                   /* ties go to the plain interval */
    if (cost < best_cost) { best_cost = cost; best = st; }
  }
  return best;
}

#endif /* HH_CHORD_DETECTOR_H */
