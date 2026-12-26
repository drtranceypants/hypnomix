/*
 * HypnoRack ring finder (C99, zero-heap, libm only). Used by HypnoChannel and HypnoVocal.
 *
 * A ring is a narrow peak that stays at the same frequency while the notes change: a room mode, a whistle, a boxy
 * body, feedback that is about to start. Three parts:
 *   hr_ring_finder  listens to about 3 s of sound and lists up to 8 rings. All work is cut into small steps, a fixed
 *                   amount per sample, so there is no long block, no allocation and no lock on the audio thread.
 *   hr_ring_bank    cuts them: 8 band-pass filters in a row, y = x + (gain - 1) * bandpass(x). No latency. Only the
 *                   gain is smoothed. A band whose gain is exactly 1 is skipped, so "off" is bit-identical to no bank.
 *   hr_ring_solo    plays one band alone, with limited gain and a hard ceiling.
 *
 * The finder looks for two things: a tone that stays while the notes change and is no harmonic of any of them, and a place
 * where the harmonics of different notes stick out over their neighbours. A held note, a drone and a chord are recognised by
 * their harmonic series and left alone. When nothing in the sound moves, the finder cannot tell and cuts nothing. In doubt
 * it finds too little rather than too much: a ring that is missed can be searched again, a note that is cut is damage.
 */
#ifndef HR_RINGS_H
#define HR_RINGS_H

#include "hr_dsp_common.h"

#define HR_RING_BANDS 8
#define HR_RING_FMIN 100.0f
#define HR_RING_FMAX 16000.0f

/* Parameters: always the last block of a plug-in's list, in this order, starting at `base`. */
enum {
  HR_RP_FIND = 0,  /* 1 = listen now; goes back to 0 by itself */
  HR_RP_AMOUNT,    /* how much of each cut is applied */
  HR_RP_SOLO,      /* 0 = off, 1..8 = play this ring alone; goes back to 0 by itself */
  HR_RP_BAND0,     /* then 3 per ring: frequency, cut in dB (0 = empty), on/off */
  HR_RP_COUNT = HR_RP_BAND0 + 3 * HR_RING_BANDS
};
#define HR_RP_FREQ(b) (HR_RP_BAND0 + 3 * (b))
#define HR_RP_CUT(b)  (HR_RP_BAND0 + 3 * (b) + 1)
#define HR_RP_ON(b)   (HR_RP_BAND0 + 3 * (b) + 2)

#define HR_RING_PARAM_BAND(base, b, n) \
  {(base) + HR_RP_BAND0 + 3 * (b),     "Ring " n " Freq", "Hz", HR_RING_FMIN, HR_RING_FMAX, 1000.0f, 0}, \
  {(base) + HR_RP_BAND0 + 3 * (b) + 1, "Ring " n " Cut",  "dB", 0.0f, 12.0f, 0.0f, 0}, \
  {(base) + HR_RP_BAND0 + 3 * (b) + 2, "Ring " n " On",   "",   0.0f,  1.0f, 1.0f, 1}

#define HR_RING_PARAM_TABLE(base) \
  {(base) + HR_RP_FIND,   "Find Rings",     "",  0.0f,   1.0f,  0.0f, 1}, \
  {(base) + HR_RP_AMOUNT, "Ring Amount",    "%", 0.0f, 100.0f, 70.0f, 0}, \
  {(base) + HR_RP_SOLO,   "Listen to Ring", "",  0.0f,   8.0f,  0.0f, 1}, \
  HR_RING_PARAM_BAND(base, 0, "1"), HR_RING_PARAM_BAND(base, 1, "2"), \
  HR_RING_PARAM_BAND(base, 2, "3"), HR_RING_PARAM_BAND(base, 3, "4"), \
  HR_RING_PARAM_BAND(base, 4, "5"), HR_RING_PARAM_BAND(base, 5, "6"), \
  HR_RING_PARAM_BAND(base, 6, "7"), HR_RING_PARAM_BAND(base, 7, "8")

/* What the last search said (shown in the window) */
enum {
  HR_RING_IDLE = 0,    /* not searched yet, or cancelled */
  HR_RING_LISTENING,
  HR_RING_FOUND,
  HR_RING_NONE,        /* listened, nothing rings */
  HR_RING_HELD,        /* only a held note or chord: cannot tell a ring from the note */
  HR_RING_QUIET        /* no sound arrived */
};

/* ------------------------------------------------------------------------------------------------ finder */
#define HR_RF_N 8192            /* window: 0.17 s, 5.9 Hz per bin at 48 kHz */
#define HR_RF_LOG2N 13
#define HR_RF_HOP 2048
#define HR_RF_BUF 16384         /* the window is copied in steps while new sound arrives: twice the length */
#define HR_RF_PER_OCT 48
#define HR_RF_NB 352            /* 1/48-octave bands from 100 Hz to about 16 kHz */
#define HR_RF_REF 16            /* reference: 1/3 octave to each side */
#define HR_RF_FRAMES 70         /* frames with sound in one search: 3.0 s */
#define HR_RF_MIN_FRAMES 30     /* enough when the sound stops early */
#define HR_RF_WAIT_S 20.0f      /* give up waiting for sound */
#define HR_RF_MAX_PEAKS 96
#ifndef HR_RF_WORK
#define HR_RF_WORK(n)           /* the tests count the searches of each step here */
#endif
#ifndef HR_RF_T_ODD
#define HR_RF_T_ODD 0.55f       /* a tone: there in this share of the frames without being a harmonic of a note */
#endif
#ifndef HR_RF_T_WANDER
#define HR_RF_T_WANDER 0.35f    /* ... and it stands still (1 = as wide as the analysis can tell apart) */
#endif
#ifndef HR_RF_T_STEADY
#define HR_RF_T_STEADY 0.98f
#define HR_RF_T_STEADY_HI 0.85f
#endif
#ifndef HR_RF_N_STEADY
#define HR_RF_N_STEADY 0.68f
#define HR_RF_N_WANDER 3.6f
#endif
#ifndef HR_RF_B_COUNT
#define HR_RF_B_COUNT 8         /* a loud place: seen in this many frames */
#endif
#ifndef HR_RF_B_UP
#define HR_RF_B_UP 9.0f         /* ... and this many dB over the note's other harmonics */
#endif
#ifndef HR_RF_SAME_BIN
#define HR_RF_SAME_BIN 0.25f
#define HR_RF_SAME_REL 0.0015f
#endif
#ifndef HR_RF_SERIES
#define HR_RF_SERIES 16         /* harmonics looked at to recognise a held note, */
#define HR_RF_SERIES_SURE 6     /* and those that always count as part of it */
#endif

typedef struct { float f, excess; } hr_ring_hit;
typedef struct { float f, excess, steady, odd, up; int note; } hr_rf_peak;

typedef struct {
  float sr, dsr;                /* host rate, rate after decimation (44.1 or 48 kHz) */
  int dec, dec_n;
  hr_biquad lp_l[4], lp_r[4];
  float win[HR_RF_N];
  float tw_re[HR_RF_N / 2], tw_im[HR_RF_N / 2];
  float buf_l[HR_RF_BUF], buf_r[HR_RF_BUF];
  float re[HR_RF_N], im[HR_RF_N];
  float pw[HR_RF_N / 2 + 1];
  float band_hz[HR_RF_NB];
  int band_lo[HR_RF_NB], band_hi[HR_RF_NB]; /* bins of each band (lo == hi: narrower than a bin) */

  int active;                   /* 1 while listening */
  int status, found;
  unsigned wp;                  /* write position, counts up */
  unsigned since_hop;
  float waited;                 /* seconds listened so far */
  float loud;                   /* power of the loudest frame */

  int stage, pos;               /* the work in hand: 0 none, 1..7 a frame, 8..11 the verdict (see hr_rf_step) */
  unsigned start;
  int fft_stage, fft_k;
  float band_db[HR_RF_NB], band_f[HR_RF_NB], prom[HR_RF_NB];
  float frame_pw;

  int np;                       /* peaks of this frame, low to high */
  float pk_f[HR_RF_MAX_PEAKS], pk_db[HR_RF_MAX_PEAKS];
  int pk_b[HR_RF_MAX_PEAKS];

  int frames;                   /* frames with sound */
  float acc_pw[HR_RF_NB];       /* sums over those frames: power, */
  float acc_f[HR_RF_NB], acc_w[HR_RF_NB]; /* frequency of the peaks here, weighted by power, */
  float dev1[HR_RF_NB], dev2[HR_RF_NB];   /* how much that frequency moves, */
  float acc_up[HR_RF_NB];       /* and how far harmonics here stick out over the harmonics below and above, in dB */
  int cnt_up[HR_RF_NB];         /* frames with such a harmonic */
  float step_lo[HR_RF_NB], step_hi[HR_RF_NB]; /* and the lowest and highest note it belonged to */
  int cnt_pk[HR_RF_NB];         /* frames with a peak here */
  int cnt_odd[HR_RF_NB];        /* ... that is not a harmonic of a note in that frame */
  int cnt_on[HR_RF_NB];         /* frames with a peak here or right beside */
  int last_on[HR_RF_NB];        /* the last of those frames */
  float moving;                 /* share of peaks that do not stay (for tests and tuning) */
  float notes;                  /* share of peaks that are harmonics of a note: high for a melody, low for drums and noise */
  hr_ring_hit hit[HR_RING_BANDS];

  /* the verdict in work */
  hr_rf_peak vp[HR_RF_MAX_PEAKS], vq[HR_RF_MAX_PEAKS]; /* the places that stand out; those that can be part of a held note */
  int vq_of[HR_RF_MAX_PEAKS];   /* place of each vq in vp */
  int nvp, nvq, v_h, v_round;
  float v_best, v_f0;           /* the best held note of this round */
} hr_ring_finder;

static inline float hr_rf_band_hz(float b) {
  return HR_RING_FMIN * powf(2.0f, b / (float)HR_RF_PER_OCT);
}

static inline void hr_rf_init(hr_ring_finder *d, float sr) {
  d->sr = sr;
  d->dec = (int)(sr / 48000.0f + 0.5f);
  if (d->dec < 1) d->dec = 1;
  d->dsr = sr / (float)d->dec;
  if (d->dec > 1) {
    /* 8th-order Butterworth low-pass before dropping samples */
    static const float q[4] = {0.50979558f, 0.60134489f, 0.89997622f, 2.5629154f};
    for (int i = 0; i < 4; i++) {
      hr_bq_lp(&d->lp_l[i], sr, 17500.0f, q[i]);
      hr_bq_lp(&d->lp_r[i], sr, 17500.0f, q[i]);
    }
  }
  for (int i = 0; i < HR_RF_N; i++)
    d->win[i] = (float)((0.5 - 0.5 * cos(HR_TWO_PI * (double)i / (double)HR_RF_N)) * 2.0 / (double)HR_RF_N);
  for (int i = 0; i < HR_RF_N / 2; i++) {
    d->tw_re[i] = (float)cos(HR_TWO_PI * (double)i / (double)HR_RF_N);
    d->tw_im[i] = (float)-sin(HR_TWO_PI * (double)i / (double)HR_RF_N);
  }
  float hz_bin = d->dsr / (float)HR_RF_N;
  for (int b = 0; b < HR_RF_NB; b++) {
    int lo = (int)ceilf(hr_rf_band_hz((float)b - 0.5f) / hz_bin);
    int hi = (int)ceilf(hr_rf_band_hz((float)b + 0.5f) / hz_bin) - 1;
    if (hi < lo) { lo = (int)(hr_rf_band_hz((float)b) / hz_bin + 0.5f); hi = lo; }
    if (lo < 1) lo = 1;
    if (hi > HR_RF_N / 2 - 2) hi = HR_RF_N / 2 - 2;
    if (lo > hi) lo = hi;
    d->band_hz[b] = hr_rf_band_hz((float)b);
    d->band_lo[b] = lo;
    d->band_hi[b] = hi;
  }
  d->active = 0;
  d->status = HR_RING_IDLE;
  d->found = 0;
}

static inline void hr_rf_start(hr_ring_finder *d) {
  for (int i = 0; i < 4; i++) { hr_bq_reset(&d->lp_l[i]); hr_bq_reset(&d->lp_r[i]); }
  d->dec_n = 0;
  d->wp = 0; d->since_hop = 0; d->waited = 0.0f; d->loud = 0.0f;
  d->stage = 0; d->pos = 0; d->frames = 0;
  d->moving = 0.0f; d->found = 0;
  memset(d->acc_pw, 0, sizeof d->acc_pw);
  memset(d->acc_f, 0, sizeof d->acc_f);
  memset(d->acc_w, 0, sizeof d->acc_w);
  memset(d->dev1, 0, sizeof d->dev1);
  memset(d->dev2, 0, sizeof d->dev2);
  memset(d->acc_up, 0, sizeof d->acc_up);
  memset(d->cnt_up, 0, sizeof d->cnt_up);
  memset(d->cnt_pk, 0, sizeof d->cnt_pk);
  memset(d->cnt_odd, 0, sizeof d->cnt_odd);
  memset(d->cnt_on, 0, sizeof d->cnt_on);
  for (int b = 0; b < HR_RF_NB; b++) { d->last_on[b] = -9; d->step_lo[b] = 1e9f; d->step_hi[b] = 0.0f; }
  d->active = 1;
  d->status = HR_RING_LISTENING;
}

/* The sound jumped (loop, seek): forget the window in work, keep what was learned so far. */
static inline void hr_rf_seek(hr_ring_finder *d) {
  if (d->stage >= 8) return; /* heard enough: the verdict needs no more sound */
  for (int i = 0; i < 4; i++) { hr_bq_reset(&d->lp_l[i]); hr_bq_reset(&d->lp_r[i]); }
  d->dec_n = 0; d->wp = 0; d->since_hop = 0; d->stage = 0; d->pos = 0;
}

static inline void hr_rf_cancel(hr_ring_finder *d) {
  d->active = 0;
  d->stage = 0;
  d->status = HR_RING_IDLE;
}

static inline float hr_rf_progress(const hr_ring_finder *d) {
  return d->active ? hr_clampf((float)d->frames / (float)HR_RF_FRAMES, 0.0f, 1.0f) : 0.0f;
}

static inline unsigned hr_rf_bitrev(unsigned x) {
  unsigned r = 0;
  for (int i = 0; i < HR_RF_LOG2N; i++) { r = (r << 1) | (x & 1u); x >>= 1; }
  return r;
}

/* Median of the bands beside b (1/3 octave to each side, without the peak itself) */
static inline float hr_rf_local_median(const float *v, int b) {
  float t[2 * HR_RF_REF];
  int n = 0;
  for (int k = -HR_RF_REF; k <= HR_RF_REF; k++) {
    int j = b + k;
    if (j < 0 || j >= HR_RF_NB || (k >= -2 && k <= 2)) continue;
    float x = v[j];
    int i = n++;
    while (i > 0 && t[i - 1] > x) { t[i] = t[i - 1]; i--; }
    t[i] = x;
  }
  return n ? ((n & 1) ? t[n / 2] : 0.5f * (t[n / 2] + t[n / 2 - 1])) : 0.0f;
}

/* Two frequencies are the same line when they are closer than the analysis can tell apart */
static inline int hr_rf_same(float a, float b, float hz_bin) {
  return fabsf(a - b) <= HR_RF_SAME_BIN * hz_bin + HR_RF_SAME_REL * b;
}

/* The peak (sorted list) nearest to harmonic k of f0, or -1. Real strings are a little sharp high up: both are tried. */
static inline int hr_rf_line(const hr_rf_peak *pk, int n, float f0, int k, float hz_bin) {
  HR_RF_WORK(1);
  float want = f0 * (float)k;
  for (int sharp = 0; sharp < 2; sharp++) {
    if (sharp) want *= 1.0f + 0.0001f * (float)(k * k);
    int lo = 0, hi = n;
    while (lo < hi) { int m = (lo + hi) / 2; if (pk[m].f < want) lo = m + 1; else hi = m; }
    if (lo < n && hr_rf_same(pk[lo].f, want, hz_bin)) return lo;
    if (lo > 0 && hr_rf_same(pk[lo - 1].f, want, hz_bin)) return lo - 1;
  }
  return -1;
}

/* Is f0 the note behind the steady peaks? A held note, a drone, a bass pedal: they form a harmonic series.
 * h: which harmonic the peak is that led here. Returns how well it fits, 0 = no. */
static inline float hr_rf_note_score(const hr_rf_peak *pk, int n, float f0, int h, float hz_bin) {
  int hits = 0, fresh = 0, last = 0, slots = 0, low = 0;
  for (int k = 1; k <= HR_RF_SERIES; k++) {
    float want = f0 * (float)k;
    if (want > 12000.0f) break;
    if (want < HR_RING_FMIN) continue;
    slots++;
    int j = hr_rf_line(pk, n, f0, k, hz_bin);
    if (j < 0) continue;
    hits++;
    if (!pk[j].note) fresh++;
    if (k <= 4) low++;
    last = slots;
  }
  if (hits < 3 || !fresh || low < (h == 1 ? 2 : 1)) return 0.0f;
  float cover = (float)hits / (float)last;
  return cover < 0.5f ? 0.0f : (float)hits * cover;
}

/* Level of the loudest peak of this frame within tol of f, or -200 */
static inline float hr_rf_level_at(const hr_ring_finder *d, float f, float tol) {
  HR_RF_WORK(1);
  float lv = -200.0f;
  int lo = 0, hi = d->np;
  while (lo < hi) {
    int m = (lo + hi) / 2;
    if (d->pk_f[m] < f - tol) lo = m + 1; else hi = m;
  }
  for (; lo < d->np && d->pk_f[lo] <= f + tol; lo++) if (d->pk_db[lo] > lv) lv = d->pk_db[lo];
  return lv;
}

/* Is peak i of this frame a harmonic of a note? Then it has neighbours at the same distance below and above.
 * Fills in the note's frequency and how far the peak sticks out over the note's other harmonics nearby
 * (not for a lowest tone, which has nothing below it to compare with). */
static inline int hr_rf_harmonic(const hr_ring_finder *d, int i, float *note, float *up) {
  float f = d->pk_f[i], hz_bin = d->dsr / (float)HR_RF_N;
  float tol = 0.4f * hz_bin + 0.0012f * f;
  float wide = hz_bin + 0.01f * f;
  int has2 = hr_rf_level_at(d, 2.0f * f, wide) > -200.0f;
  if (has2 && (hr_rf_level_at(d, 3.0f * f, 1.5f * wide) > -200.0f || hr_rf_level_at(d, 4.0f * f, 2.0f * wide) > -200.0f)) return 1;
  for (int j = i - 1; j >= 0; j--) {
    float step = f - d->pk_f[j];
    if (step < 55.0f) continue;
    float k = f / step;
    if (k < 1.8f) break;
    if (k < 12.0f && fabsf(k - floorf(k + 0.5f)) > 0.02f * k + 0.02f) continue;
    float above = hr_rf_level_at(d, f + step, tol);
    if (above <= -200.0f) continue;
    float ref = fmaxf(d->pk_db[j], above);
    ref = fmaxf(ref, hr_rf_level_at(d, f + 2.0f * step, 2.0f * tol));
    if (k > 2.8f) ref = fmaxf(ref, hr_rf_level_at(d, f - 2.0f * step, 2.0f * tol));
    *note = step;
    *up = d->pk_db[i] - ref;
    return 1;
  }
  return 0;
}

/* The verdict, once, after the last frame: stages 8 to 11 of hr_rf_step, in small steps like everything else.
 * It takes less than 3000 samples (60 ms). */
static inline void hr_rf_decide(hr_ring_finder *d) {
  d->found = 0;
  d->nvp = d->nvq = 0;
  float inv = 1.0f / (float)(d->frames > 0 ? d->frames : 1);
  float steady_pk = 0.0f, all_pk = 0.0f, odd_pk = 0.0f;
  for (int b = 1; b < HR_RF_NB - 1; b++) {
    all_pk += (float)d->cnt_pk[b];
    odd_pk += (float)d->cnt_odd[b];
    if ((float)d->cnt_on[b] * inv >= 0.6f) steady_pk += (float)d->cnt_pk[b];
  }
  d->moving = all_pk > 0.0f ? 1.0f - steady_pk / all_pk : 1.0f;
  d->notes = all_pk > 0.0f ? 1.0f - odd_pk / all_pk : 0.0f;

  d->stage = 8;
  d->pos = 1;
}

/* Stage 8, one band: does this place stand out? */
static inline void hr_rf_judge(hr_ring_finder *d, int b) {
  float hz_bin = d->dsr / (float)HR_RF_N;
  float inv = 1.0f / (float)(d->frames > 0 ? d->frames : 1);
  int c = d->cnt_pk[b - 1] + d->cnt_pk[b] + d->cnt_pk[b + 1];
  if (!d->cnt_pk[b] || d->cnt_pk[b] < d->cnt_pk[b - 1] || d->cnt_pk[b] <= d->cnt_pk[b + 1] || c < 6) return;
  float w = d->acc_w[b - 1] + d->acc_w[b] + d->acc_w[b + 1];
  float f = (d->acc_f[b - 1] + d->acc_f[b] + d->acc_f[b + 1]) / (w > 0.0f ? w : 1.0f);
  float odd = (float)(d->cnt_odd[b - 1] + d->cnt_odd[b] + d->cnt_odd[b + 1]) / (float)c;
  float steady = (float)d->cnt_on[b] * inv;
  float m1 = 0.0f, m2 = 0.0f;
  for (int j = b - 1; j <= b + 1; j++) {
    float s = d->band_hz[j] - d->band_hz[b], cj = (float)d->cnt_pk[j];
    m1 += d->dev1[j] + cj * s;
    m2 += d->dev2[j] + 2.0f * s * d->dev1[j] + cj * s * s;
  }
  m1 /= (float)c;
  float wander = sqrtf(fmaxf(0.0f, m2 / (float)c - m1 * m1)) / (0.35f * hz_bin + 0.002f * f);

  /* 1. A tone that is there all the time and belongs to none of the notes that come and go.
   *    How far it sticks out of the long-term spectrum around it: */
  float e = 0.0f; int m = 0;
  for (int k = -HR_RF_REF; k <= HR_RF_REF; k++) {
    int j = b + k;
    if (j < 0 || j >= HR_RF_NB || (k >= -2 && k <= 2)) continue;
    e += d->acc_pw[j]; m++;
  }
  float top = d->acc_pw[b];
  if (d->acc_pw[b - 1] > top) top = d->acc_pw[b - 1];
  if (d->acc_pw[b + 1] > top) top = d->acc_pw[b + 1];
  float out = 10.0f * log10f((top + 1e-20f) / (e / (float)(m > 0 ? m : 1) + 1e-20f));
  /* Between notes it has to stand still and be there without a break, above all where the notes themselves are
   * (a soft key that chords have in common comes and goes); in drums, breath and noise it may flicker. */
  int stays = d->notes < 0.3f ? steady >= HR_RF_N_STEADY && wander <= HR_RF_N_WANDER
                              : steady >= (f < 1500.0f ? HR_RF_T_STEADY : HR_RF_T_STEADY_HI) && wander <= HR_RF_T_WANDER;
  float tone = stays && steady * odd >= HR_RF_T_ODD ? out : 0.0f;

  /* 2. A place where every note that passes gets louder: harmonics of different notes stick out right here. */
  int cu = d->cnt_up[b - 1] + d->cnt_up[b] + d->cnt_up[b + 1];
  float up = cu ? (d->acc_up[b - 1] + d->acc_up[b] + d->acc_up[b + 1]) / (float)cu : 0.0f;
  float s_lo = fminf(d->step_lo[b], fminf(d->step_lo[b - 1], d->step_lo[b + 1]));
  float s_hi = fmaxf(d->step_hi[b], fmaxf(d->step_hi[b - 1], d->step_hi[b + 1]));
  if (cu < HR_RF_B_COUNT || s_hi < s_lo * 1.05f || up < HR_RF_B_UP) up = 0.0f;

  hr_rf_peak *p = &d->vp[d->nvp++];
  p->f = f;
  p->excess = tone > up ? tone : up;
  p->steady = steady;
  p->odd = odd;
  p->up = up;
  p->note = 0;
  if (p->excess >= 3.0f || p->steady >= 0.5f) { d->vq_of[d->nvq] = d->nvp - 1; d->vq[d->nvq++] = *p; }
}

/* Stage 9, one candidate: a note that is accented or held stands out at all its harmonics: that is music, not a ring. */
static inline void hr_rf_held_note(hr_ring_finder *d) {
  while (d->pos < d->nvq && d->vq[d->pos].f < 1500.0f) {
    if (d->v_h > 4 || d->vq[d->pos].note || d->vq[d->pos].f / (float)d->v_h < 38.0f) { d->pos++; d->v_h = 1; continue; }
    float f0 = d->vq[d->pos].f / (float)d->v_h;
    float score = hr_rf_note_score(d->vq, d->nvq, f0, d->v_h, d->dsr / (float)HR_RF_N);
    if (score > d->v_best) { d->v_best = score; d->v_f0 = f0; }
    d->v_h++;
    return;
  }
  d->pos = 1;
  d->stage = 10;
}

/* Stage 11, one ring, the strongest that is left. Returns 0 when there is none. */
static inline int hr_rf_take_ring(hr_ring_finder *d) {
  int bi = -1;
  if (d->found >= HR_RING_BANDS) return 0;
  for (int i = 0; i < d->nvp; i++) {
    if (d->vp[i].note || d->vp[i].excess < 6.0f || d->vp[i].f < 140.0f || d->vp[i].f > 12000.0f) continue;
    if (bi < 0 || d->vp[i].excess > d->vp[bi].excess) bi = i;
  }
  if (bi < 0) return 0;
  d->vp[bi].note = 1;
  for (int i = 0; i < d->found; i++) if (fabsf(log2f(d->hit[i].f / d->vp[bi].f)) < 1.0f / 12.0f) return 1; /* one ring, one cut */
  d->hit[d->found].f = d->vp[bi].f;
  d->hit[d->found].excess = d->vp[bi].excess;
  d->found++;
  return 1;
}

static inline void hr_rf_finish(hr_ring_finder *d) {
  d->active = 0;
  d->stage = 0;
  if (d->moving < 0.12f) { d->status = d->nvp ? HR_RING_HELD : HR_RING_NONE; d->found = 0; return; }
  if (!d->found) { d->status = HR_RING_NONE; return; }
  /* low to high, the way they are shown */
  for (int i = 1; i < d->found; i++) {
    hr_ring_hit h = d->hit[i];
    int j = i;
    while (j > 0 && d->hit[j - 1].f > h.f) { d->hit[j] = d->hit[j - 1]; j--; }
    d->hit[j] = h;
  }
  d->status = HR_RING_FOUND;
}

/* One step of the frame in work. Called once per (decimated) sample; a frame needs fewer steps than one hop. */
static inline void hr_rf_step(hr_ring_finder *d) {
  if (d->stage == 1) { /* copy with window, bit-reversed: 512 steps */
    for (int i = 0; i < 16; i++, d->pos++) {
      unsigned s = (d->start + (unsigned)d->pos) & (HR_RF_BUF - 1), r = hr_rf_bitrev((unsigned)d->pos);
      d->re[r] = d->buf_l[s] * d->win[d->pos];
      d->im[r] = d->buf_r[s] * d->win[d->pos];
    }
    if (d->pos >= HR_RF_N) { d->stage = 2; d->fft_stage = 0; d->fft_k = 0; }
  } else if (d->stage == 2) { /* radix-2 butterflies, 64 per step: 832 steps */
    int half = 1 << d->fft_stage, stride = HR_RF_N >> (d->fft_stage + 1);
    for (int c = 0; c < 64; c++, d->fft_k++) {
      int j = d->fft_k & (half - 1);
      int a = ((d->fft_k >> d->fft_stage) << (d->fft_stage + 1)) + j, b = a + half;
      float wr = d->tw_re[j * stride], wi = d->tw_im[j * stride];
      float xr = d->re[b] * wr - d->im[b] * wi, xi = d->re[b] * wi + d->im[b] * wr;
      d->re[b] = d->re[a] - xr; d->im[b] = d->im[a] - xi;
      d->re[a] += xr; d->im[a] += xi;
    }
    if (d->fft_k >= HR_RF_N / 2) {
      d->fft_k = 0;
      if (++d->fft_stage >= HR_RF_LOG2N) { d->stage = 3; d->pos = 0; d->frame_pw = 0.0f; }
    }
  } else if (d->stage == 3) { /* left + j*right in one transform: power of both sides, 128 steps */
    for (int c = 0; c < 32 && d->pos <= HR_RF_N / 2; c++, d->pos++) {
      int k = d->pos, m = (HR_RF_N - k) & (HR_RF_N - 1);
      d->pw[k] = 0.5f * (d->re[k] * d->re[k] + d->im[k] * d->im[k] + d->re[m] * d->re[m] + d->im[m] * d->im[m]);
      if (k > 2) d->frame_pw += d->pw[k]; /* without an offset */
    }
    if (d->pos > HR_RF_N / 2) {
      d->pos = 0;
      if (!isfinite(d->frame_pw)) d->frame_pw = 0.0f;
      if (d->frame_pw > d->loud) d->loud = d->frame_pw;
      /* a frame counts when it is above -66 dB and not far below the loudest one */
      d->stage = (d->frame_pw > 2.5e-7f && d->frame_pw > d->loud * 1e-4f) ? 4 : 0;
    }
  } else if (d->stage == 4) { /* 1/48-octave bands: 176 steps */
    for (int c = 0; c < 2 && d->pos < HR_RF_NB; c++, d->pos++) {
      int lo = d->band_lo[d->pos], hi = d->band_hi[d->pos], mx = lo;
      for (int k = lo; k <= hi; k++) if (d->pw[k] > d->pw[mx]) mx = k;
      float a = d->pw[mx - 1], p = d->pw[mx], e = d->pw[mx + 1], hz_bin = d->dsr / (float)HR_RF_N;
      float off = 0.0f;
      int top = p > 0.0f && p >= a && p >= e; /* a real peak, not the slope of one next door */
      if (top && a > 0.0f && e > 0.0f) {
        float la = logf(a), lp = logf(p), le = logf(e), den = la - 2.0f * lp + le;
        if (den < -1e-6f) off = hr_clampf(0.5f * (la - le) / den, -0.5f, 0.5f);
      }
      d->band_f[d->pos] = top ? ((float)mx + off) * hz_bin : 0.0f;
      d->band_db[d->pos] = 10.0f * log10f(p + 1e-20f);
    }
    if (d->pos >= HR_RF_NB) { d->stage = 5; d->pos = 0; }
  } else if (d->stage == 5) { /* how far each band sticks out: 176 steps */
    float floor_db = 10.0f * log10f(d->frame_pw + 1e-20f) - 70.0f; /* what is far below everything else is not heard */
    for (int c = 0; c < 2 && d->pos < HR_RF_NB; c++, d->pos++)
      d->prom[d->pos] = d->band_db[d->pos] < floor_db ? -20.0f : hr_clampf(d->band_db[d->pos] - hr_rf_local_median(d->band_db, d->pos), -20.0f, 200.0f);
    if (d->pos >= HR_RF_NB) { d->stage = 6; d->pos = 0; }
  } else if (d->stage == 6) { /* the peaks of this frame: 44 steps */
    for (int c = 0; c < 8 && d->pos < HR_RF_NB; c++, d->pos++) {
      int b = d->pos;
      if (b == 0) d->np = 0;
      float p = d->prom[b], lo = b > 0 ? d->prom[b - 1] : -20.0f, hi = b < HR_RF_NB - 1 ? d->prom[b + 1] : -20.0f;
      d->acc_pw[b] += powf(10.0f, d->band_db[b] * 0.1f);
      if (p >= 6.0f && p >= lo && p > hi && d->band_f[b] > 0.0f && d->np < HR_RF_MAX_PEAKS) {
        d->pk_f[d->np] = d->band_f[b];
        d->pk_db[d->np] = d->band_db[b];
        d->pk_b[d->np++] = b;
      }
    }
    if (d->pos >= HR_RF_NB) { d->stage = 7; d->pos = 0; }
  } else if (d->stage == 7) { /* is each peak a harmonic? at most 96 steps */
    if (d->pos < d->np) {
      int i = d->pos++, b = d->pk_b[i];
      float w = powf(10.0f, d->pk_db[i] * 0.1f);
      d->acc_f[b] += w * d->pk_f[i];
      d->acc_w[b] += w;
      float dev = d->pk_f[i] - d->band_hz[b];
      d->dev1[b] += dev;
      d->dev2[b] += dev * dev;
      d->cnt_pk[b]++;
      float step = 0.0f, up = 0.0f;
      if (!hr_rf_harmonic(d, i, &step, &up)) d->cnt_odd[b]++;
      else if (step > 0.0f) {
        if (up >= 10.0f) d->cnt_odd[b]++; /* far too loud for this note */
        d->acc_up[b] += up;
        d->cnt_up[b]++;
        if (step < d->step_lo[b]) d->step_lo[b] = step;
        if (step > d->step_hi[b]) d->step_hi[b] = step;
      }
      for (int j = b - 1; j <= b + 1; j++) {
        if (j < 0 || j >= HR_RF_NB || d->last_on[j] == d->frames) continue;
        d->last_on[j] = d->frames;
        d->cnt_on[j]++;
      }
    } else {
      d->stage = 0;
      if (++d->frames >= HR_RF_FRAMES) hr_rf_decide(d);
    }
  } else if (d->stage == 8) { /* the verdict: which places stand out: 350 steps */
    if (d->pos < HR_RF_NB - 1 && d->nvp < HR_RF_MAX_PEAKS) hr_rf_judge(d, d->pos++);
    else { d->stage = 9; d->pos = 0; d->v_h = 1; d->v_round = 0; d->v_best = 0.0f; }
  } else if (d->stage == 9) { /* the held note that explains most of them: at most 4 steps each, up to 6 times */
    hr_rf_held_note(d);
  } else if (d->stage == 10) { /* its harmonics are no rings: 5 steps */
    if (d->v_best > 0.0f) {
      for (int c = 0; c < 8; c++, d->pos++) {
        int j = hr_rf_line(d->vq, d->nvq, d->v_f0, d->pos, d->dsr / (float)HR_RF_N);
        /* high up almost every frequency is near some harmonic: a peak that never belonged to a note, or is far
         * too loud for it, stays a ring */
        if (j >= 0 && d->vq[j].up < 9.0f && (d->pos <= HR_RF_SERIES_SURE || d->vq[j].odd < 0.9f)) d->vq[j].note = 1;
      }
      if (d->pos <= 40) return;
      if (++d->v_round < 6) { d->stage = 9; d->pos = 0; d->v_h = 1; d->v_best = 0.0f; return; }
    }
    for (int i = 0; i < d->nvq; i++) d->vp[d->vq_of[i]].note = d->vq[i].note;
    d->stage = 11;
  } else if (d->stage == 11) { /* the strongest first, up to 8 */
    if (!hr_rf_take_ring(d)) hr_rf_finish(d);
  }
}

/* One input sample. Returns 1 on the sample where a search ends (then read status, found, hit[]). */
static inline int hr_rf_push(hr_ring_finder *d, float l, float r) {
  if (!d->active) return 0;
  if (d->dec > 1) {
    for (int i = 0; i < 4; i++) { l = hr_bq_proc(&d->lp_l[i], l); r = hr_bq_proc(&d->lp_r[i], r); }
    if (++d->dec_n < d->dec) return 0;
    d->dec_n = 0;
  }
  d->buf_l[d->wp & (HR_RF_BUF - 1)] = l;
  d->buf_r[d->wp & (HR_RF_BUF - 1)] = r;
  d->wp++;
  if (d->stage) hr_rf_step(d);
  if (!d->active) return 1;
  if (++d->since_hop >= HR_RF_HOP) {
    d->since_hop = 0;
    d->waited += (float)HR_RF_HOP / d->dsr;
    if (d->wp >= HR_RF_N && !d->stage) { d->stage = 1; d->pos = 0; d->start = d->wp - HR_RF_N; }
    if (d->waited > HR_RF_WAIT_S && d->stage < 8) {
      if (d->frames >= HR_RF_MIN_FRAMES) hr_rf_decide(d);
      else { d->active = 0; d->stage = 0; d->status = HR_RING_QUIET; return 1; }
    }
  }
  return 0;
}

/* ------------------------------------------------------------------------------------------------ filters */
/* Trapezoidal state-variable band-pass, 0 dB at its centre. Stays stable while its frequency moves. */
typedef struct { float s1, s2; } hr_ring_svf;

static inline float hr_ring_bp(hr_ring_svf *f, float x, float g, float k) {
  float a1 = 1.0f / (1.0f + g * (g + k));
  float v3 = x - f->s2;
  float v1 = a1 * (f->s1 + g * v3);
  float v2 = f->s2 + g * v1;
  f->s1 = hr_flush_denorm(2.0f * v1 - f->s1);
  f->s2 = hr_flush_denorm(2.0f * v2 - f->s2);
  return k * v1;
}

static inline float hr_ring_warp(float f, float sr) {
  return tanf((float)M_PI * hr_clampf(f, 20.0f, 0.45f * sr) / sr);
}

#define HR_RING_Q 14.0f         /* a tenth of an octave wide */
#define HR_RING_SOLO_Q 8.0f
#define HR_RING_SOLO_MAX 4.0f   /* at most +12 dB on the way to the ear ... */
#define HR_RING_SOLO_CEIL 0.25f /* ... and never above -12 dB full scale */
#define HR_RING_SOLO_S 15.0f    /* goes back to the full sound by itself */

typedef struct {
  float gain, gain_t;           /* 1 = no cut */
  float g, g_t;                 /* warped frequency */
  float f;                      /* frequency g_t belongs to */
  hr_ring_svf l, r;
} hr_ring_band;

typedef struct {
  hr_ring_finder find;
  hr_ring_band band[HR_RING_BANDS];
  int any;                      /* at least one band does something */
  int fresh;                    /* first block after init/reset: no ramps */
  int changed;                  /* parameters were changed here; the wrapper tells the host and clears it */
  /* solo */
  int solo;                     /* band that is heard, 0 = none */
  int offline;                  /* the host renders a file: never solo */
  float solo_mix, solo_g, solo_env, solo_left;
  hr_ring_svf s1l, s1r, s2l, s2r;
} hr_rings;

static inline void hr_rings_reset(hr_rings *x) {
  for (int b = 0; b < HR_RING_BANDS; b++) {
    memset(&x->band[b].l, 0, sizeof(hr_ring_svf));
    memset(&x->band[b].r, 0, sizeof(hr_ring_svf));
  }
  memset(&x->s1l, 0, sizeof(hr_ring_svf)); memset(&x->s1r, 0, sizeof(hr_ring_svf));
  memset(&x->s2l, 0, sizeof(hr_ring_svf)); memset(&x->s2r, 0, sizeof(hr_ring_svf));
  x->solo_mix = 0.0f; x->solo_env = 0.0f; x->solo = 0;
  x->fresh = 1;
  x->any = 0;
  if (x->find.active) hr_rf_seek(&x->find); /* a search in progress goes on after a jump in the song */
}

static inline void hr_rings_init(hr_rings *x, float sr) {
  hr_rf_init(&x->find, sr);
  for (int b = 0; b < HR_RING_BANDS; b++) {
    x->band[b].gain = x->band[b].gain_t = 1.0f;
    x->band[b].f = -1.0f;
  }
  hr_rings_reset(x);
}

/* Start of a block: read the parameters (q points at "Find Rings"). */
static inline void hr_rings_begin(hr_rings *x, float *q, float sr) {
  if (q[HR_RP_FIND] > 0.5f) { if (!x->find.active) hr_rf_start(&x->find); }
  else if (x->find.active) hr_rf_cancel(&x->find);

  float amt = q[HR_RP_AMOUNT] * 0.01f;
  x->any = 0;
  for (int b = 0; b < HR_RING_BANDS; b++) {
    hr_ring_band *n = &x->band[b];
    float cut = q[HR_RP_CUT(b)] * amt;
    n->gain_t = (q[HR_RP_ON(b)] > 0.5f && cut > 0.01f) ? hr_db2lin(-cut) : 1.0f;
    if (q[HR_RP_FREQ(b)] != n->f) {
      float was = n->f;
      if (n->gain != 1.0f && !x->fresh && was > 0.0f && fabsf(log2f(q[HR_RP_FREQ(b)] / was)) > 0.25f) {
        n->gain_t = 1.0f;       /* far away: fade out here, move while silent, fade in there */
      } else {
        n->f = q[HR_RP_FREQ(b)];
        n->g_t = hr_ring_warp(n->f, sr);
        if (n->gain == 1.0f || x->fresh) {
          n->g = n->g_t;
          n->l.s1 = n->l.s2 = n->r.s1 = n->r.s2 = 0.0f;
        }
      }
    }
    if (x->fresh) n->gain = n->gain_t;
    if (n->gain != 1.0f || n->gain_t != 1.0f) x->any = 1;
    else { n->l.s1 = n->l.s2 = n->r.s1 = n->r.s2 = 0.0f; }
  }

  int want = (int)(q[HR_RP_SOLO] + 0.5f);
  if (want > 0 && (want > HR_RING_BANDS || q[HR_RP_CUT(want - 1)] <= 0.0f)) { /* an empty slot has nothing to play */
    q[HR_RP_SOLO] = 0.0f; x->changed = 1; want = 0;
  }
  if (x->offline) want = 0;
  if (want != x->solo && x->solo_mix <= 0.0f) { /* move only while silent */
    if (want) {
      memset(&x->s1l, 0, sizeof(hr_ring_svf)); memset(&x->s1r, 0, sizeof(hr_ring_svf));
      memset(&x->s2l, 0, sizeof(hr_ring_svf)); memset(&x->s2r, 0, sizeof(hr_ring_svf));
      x->solo_env = 0.0f;
      x->solo_left = HR_RING_SOLO_S;
    }
    x->solo = want;
  }
  if (x->solo) x->solo_g = hr_ring_warp(q[HR_RP_FREQ(x->solo - 1)], sr);
  x->fresh = 0;
}

/* How long the cuts ring on after the sound stops (added to the plug-in's tail) */
static inline float hr_rings_tail_s(const float *q) {
  if (q[HR_RP_AMOUNT] <= 0.0f) return 0.0f;
  float t = 0.0f;
  for (int b = 0; b < HR_RING_BANDS; b++) {
    if (q[HR_RP_CUT(b)] <= 0.0f || q[HR_RP_ON(b)] <= 0.5f) continue;
    float s = 2.2f * HR_RING_Q / hr_clampf(q[HR_RP_FREQ(b)], HR_RING_FMIN, HR_RING_FMAX); /* 60 dB */
    if (s > t) t = s;
  }
  return t;
}

/* The finder hears the untouched input, also while the plug-in is bypassed. */
static inline void hr_rings_listen(hr_rings *x, float *q, float l, float r) {
  if (!hr_rf_push(&x->find, l, r)) return;
  q[HR_RP_FIND] = 0.0f;
  x->changed = 1;
  if (x->find.status != HR_RING_FOUND && x->find.status != HR_RING_NONE) return; /* could not tell: keep what was there */
  for (int b = 0; b < HR_RING_BANDS; b++) {
    int has = b < x->find.found;
    if (has) q[HR_RP_FREQ(b)] = hr_clampf(x->find.hit[b].f, HR_RING_FMIN, HR_RING_FMAX);
    q[HR_RP_CUT(b)] = has ? hr_clampf(0.6f * x->find.hit[b].excess, 3.0f, 12.0f) : 0.0f;
    q[HR_RP_ON(b)] = 1.0f;
  }
  q[HR_RP_SOLO] = 0.0f;
}

/* Glide that really arrives: tiny steps would be rounded away close to 1 and the filter would never rest. */
static inline void hr_ring_glide(float *v, float to, float c, float eps) {
  float d = to - *v;
  if (fabsf(d) <= eps) *v = to; else *v += c * d;
}

static inline void hr_rings_cut(hr_rings *x, float *l, float *r, float c) {
  for (int b = 0; b < HR_RING_BANDS; b++) {
    hr_ring_band *n = &x->band[b];
    if (n->gain == 1.0f && n->gain_t == 1.0f) continue;
    hr_ring_glide(&n->gain, n->gain_t, c, 2e-4f);
    if (n->g != n->g_t) hr_ring_glide(&n->g, n->g_t, c, 2e-4f * n->g_t);
    const float k = 1.0f / HR_RING_Q;
    float m = n->gain - 1.0f;
    *l += m * hr_ring_bp(&n->l, *l, n->g, k);
    *r += m * hr_ring_bp(&n->r, *r, n->g, k);
  }
}

/* After everything else: crossfade to one band of the raw input. */
static inline void hr_rings_solo(hr_rings *x, float *q, float raw_l, float raw_r, float *l, float *r, float sr, float c) {
  if (!x->solo) return;
  int on = !x->offline && (int)(q[HR_RP_SOLO] + 0.5f) == x->solo;
  float step = 1.0f / (0.015f * sr);
  x->solo_mix = on ? fminf(1.0f, x->solo_mix + step) : fmaxf(0.0f, x->solo_mix - step);
  const float k = 1.0f / HR_RING_SOLO_Q;
  float sl = hr_ring_bp(&x->s2l, hr_ring_bp(&x->s1l, raw_l, x->solo_g, k), x->solo_g, k);
  float sr_ = hr_ring_bp(&x->s2r, hr_ring_bp(&x->s1r, raw_r, x->solo_g, k), x->solo_g, k);
  float pk = fmaxf(fabsf(sl), fabsf(sr_));
  x->solo_env = pk > x->solo_env ? pk : hr_flush_denorm(x->solo_env + c * 0.1f * (pk - x->solo_env));
  float g = x->solo_env * HR_RING_SOLO_MAX > HR_RING_SOLO_CEIL ? HR_RING_SOLO_CEIL / x->solo_env : HR_RING_SOLO_MAX;
  sl = hr_clampf(sl * g, -HR_RING_SOLO_CEIL, HR_RING_SOLO_CEIL);
  sr_ = hr_clampf(sr_ * g, -HR_RING_SOLO_CEIL, HR_RING_SOLO_CEIL);
  float w = x->solo_mix * x->solo_mix * (3.0f - 2.0f * x->solo_mix);
  *l += (sl - *l) * w;
  *r += (sr_ - *r) * w;
  if (on) {
    x->solo_left -= 1.0f / sr;
    if (x->solo_left <= 0.0f) { q[HR_RP_SOLO] = 0.0f; x->changed = 1; }
  }
}

#endif /* HR_RINGS_H */
