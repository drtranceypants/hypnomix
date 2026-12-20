/*
 * HypnoHarmony — Parameter Definitions, Lock-Free SPSC Queue & Telemetry
 * 100% real-time safe C11 header.
 */
#ifndef HH_PARAMS_H
#define HH_PARAMS_H

#include "../../common/hx_compat.h"
#include <stdint.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define HH_MAX_VOICES 4
#define HH_MAX_MIDI_NOTES 128

/* Harmony operating modes */
enum {
  HH_MODE_AUTO_SIDECHAIN = 0, /* VoiceLive 3 NaturalPlay: follows bass/guitar/keys audio sidechain */
  HH_MODE_SCALE_SMART    = 1, /* Diatonic scale/key smart harmony */
  HH_MODE_MIDI_CHORD     = 2, /* Follows chords played on MIDI track/keyboard */
  HH_MODE_VOCODER_MIDI   = 3, /* Live MIDI keyboard / track plays exact harmony notes; dry vocal passes through */
  HH_MODE_COUNT          = 4
};

/* Musical scales */
enum {
  HH_SCALE_MAJOR = 0,
  HH_SCALE_MINOR,
  HH_SCALE_HARMONIC_MIN,
  HH_SCALE_DORIAN,
  HH_SCALE_MIXOLYDIAN,
  HH_SCALE_PENT_MAJOR,
  HH_SCALE_PENT_MINOR,
  HH_SCALE_BLUES,
  HH_SCALE_COUNT
};

/* Per-voice interval choices (for Auto/Scale/MIDI-Chord modes) */
enum {
  HH_INT_OCT_DOWN = 0,   /* -12 st */
  HH_INT_LOW_6TH,        /* diatonic -6th */
  HH_INT_LOW_5TH,        /* diatonic -5th */
  HH_INT_LOW_4TH,        /* diatonic -4th */
  HH_INT_LOW_3RD,        /* diatonic -3rd */
  HH_INT_UNISON,         /* 0 st (double) */
  HH_INT_HIGH_3RD,       /* diatonic +3rd */
  HH_INT_HIGH_4TH,       /* diatonic +4th */
  HH_INT_HIGH_5TH,       /* diatonic +5th */
  HH_INT_HIGH_6TH,       /* diatonic +6th */
  HH_INT_OCT_UP,         /* +12 st */
  HH_INT_CHORD_LOW,      /* smart nearest chord tone below */
  HH_INT_CHORD_MID,      /* smart chord 3rd/5th above */
  HH_INT_CHORD_HIGH,     /* smart chord 5th/7th above */
  HH_INT_CHORD_TOP,      /* smart upper chord extension */
  HH_INT_COUNT
};

/* Parameter IDs */
enum {
  /* Global Harmony Brain (0..9) */
  HH_P_MODE = 0,          /* 0..3 */
  HH_P_KEY,               /* 0..11 (C..B) */
  HH_P_SCALE,             /* 0..7 */
  HH_P_LEAD_LEVEL,        /* 0..1.5 (0..150%, default 1.0) */
  HH_P_HARM_LEVEL,        /* 0..1.5 (default 0.65) */
  HH_P_OUTPUT_GAIN,       /* -18..+12 dB */
  HH_P_GLIDE_MS,          /* 5..150 ms smooth pitch interval transition */
  HH_P_SC_SENS,           /* 0..1 sidechain chord sensitivity */
  HH_P_SC_SMOOTH,         /* 0..1 chord stability / hysteresis */
  HH_P_BASS_WEIGHT,       /* 0..1 extra weight on bass root frequencies */

  /* Humanization & Formant (10..19) */
  HH_P_HUMANIZE,          /* 0..1 master humanize macro */
  HH_P_PITCH_DRIFT,       /* 0..25 cents organic 1/f pitch wander */
  HH_P_TIME_SPREAD,       /* 0..35 ms organic micro-timing spread */
  HH_P_VIB_DEPTH,         /* 0..35 cents independent harmony vibrato */
  HH_P_VIB_RATE,          /* 3.5..7.5 Hz */
  HH_P_CONSONANT_BYPASS,  /* 0..1 sibilant/unvoiced guard */
  HH_P_CHOIR_UNISON,      /* 0..1 2x lush choir doubling */
  HH_P_VOCODER_EXPR,      /* 0..1 vocal vibrato/expression preserved in Vocoder MIDI mode */
  HH_P_VOCODER_SYNTH,     /* 0..1 optional warm formant-synth carrier blend in Vocoder mode */
  HH_P_VOCODER_RELEASE,   /* 20..800 ms MIDI chord gate release */

  /* Vocal FX & Space (20..31) */
  HH_P_LEAD_COMP,         /* 0..1 gentle optical vocal compressor */
  HH_P_LEAD_AIR,          /* -6..+6 dB lead air/presence */
  HH_P_HARM_WIDTH,        /* 0..1.5 stereo spread */
  HH_P_HARM_WARMTH,       /* -1..+1 harmony tonal tilt (warm vs bright) */
  HH_P_HARM_TUCK,         /* 0..1 auto-tuck harmony midrange behind lead */
  HH_P_REVERB_MIX,        /* 0..1 */
  HH_P_REVERB_SIZE,       /* 0.1..1.0 */
  HH_P_REVERB_HARM_SEND,  /* 0..1 extra reverb send on harmonies */
  HH_P_DELAY_MIX,         /* 0..1 */
  HH_P_DELAY_MS,          /* 40..600 ms */
  HH_P_DELAY_FB,          /* 0..0.75 */
  HH_P_DELAY_DUCK,        /* 0..1 duck delay under lead vocal */

  /* Voice 1 (32..38) */
  HH_P_V1_ON = 32,
  HH_P_V1_INTERVAL,
  HH_P_V1_LEVEL,
  HH_P_V1_PAN,
  HH_P_V1_GENDER,         /* -12..+12 semitones formant shift */
  HH_P_V1_DELAY,          /* 0..40 ms */
  HH_P_V1_HUMAN,          /* 0..1 per-voice humanize multiplier */

  /* Voice 2 (39..45) */
  HH_P_V2_ON = 39,
  HH_P_V2_INTERVAL,
  HH_P_V2_LEVEL,
  HH_P_V2_PAN,
  HH_P_V2_GENDER,
  HH_P_V2_DELAY,
  HH_P_V2_HUMAN,

  /* Voice 3 (46..52) */
  HH_P_V3_ON = 46,
  HH_P_V3_INTERVAL,
  HH_P_V3_LEVEL,
  HH_P_V3_PAN,
  HH_P_V3_GENDER,
  HH_P_V3_DELAY,
  HH_P_V3_HUMAN,

  /* Voice 4 (53..59) */
  HH_P_V4_ON = 53,
  HH_P_V4_INTERVAL,
  HH_P_V4_LEVEL,
  HH_P_V4_PAN,
  HH_P_V4_GENDER,
  HH_P_V4_DELAY,
  HH_P_V4_HUMAN,

  /* Arranger (60..) — appended so saved HHM2 sessions keep their ids */
  HH_P_VOICE_LEADING = 60, /* 0..1 chord modes: hold common tones, move by the smallest step */
  HH_P_HOLD,               /* 0/1 freeze the current harmony notes (pad) while the lead moves on */
  HH_P_PRISM_SNAP,         /* 0..1 harmonizer hard pitch quantization & vibrato lock */
  HH_P_TAPE_GRIT,          /* 0..1 warm analog tape / preamp saturation on vocal stack */

  HH_NUM_PARAMS = 64
};

#define HH_VOICE_PARAM_BASE(v) (HH_P_V1_ON + (v) * 7)

typedef struct {
  int id;
  const char *name;
  const char *unit;
  float min, max, def;
  int stepped;
} hh_param_desc;

static const hh_param_desc hh_param_table[HH_NUM_PARAMS] = {
  /* Global */
  {HH_P_MODE,             "Harmony Mode",      "",   0.0f,   3.0f,   0.0f, 1},
  {HH_P_KEY,              "Key",               "",   0.0f,  11.0f,  10.0f, 1}, /* Bb default */
  {HH_P_SCALE,            "Scale",             "",   0.0f,   7.0f,   1.0f, 1}, /* Minor */
  {HH_P_LEAD_LEVEL,       "Lead Level",        "%",  0.0f,   1.5f,   1.0f, 0},
  {HH_P_HARM_LEVEL,       "Harmony Level",     "%",  0.0f,   1.5f,   0.65f,0},
  {HH_P_OUTPUT_GAIN,      "Output Gain",       "dB",-18.0f, 12.0f,   0.0f, 0},
  {HH_P_GLIDE_MS,         "Glide Smooth",      "ms", 5.0f, 150.0f,  45.0f, 0},
  {HH_P_SC_SENS,          "Sidechain Sens",    "%",  0.0f,   1.0f,   0.65f,0},
  {HH_P_SC_SMOOTH,        "Chord Stability",   "%",  0.0f,   1.0f,   0.60f,0},
  {HH_P_BASS_WEIGHT,      "Bass Root Weight",  "%",  0.0f,   1.0f,   0.70f,0},

  /* Humanization */
  {HH_P_HUMANIZE,         "Humanize",          "%",  0.0f,   1.0f,   0.65f,0},
  {HH_P_PITCH_DRIFT,      "Pitch Drift",       "ct", 0.0f,  25.0f,   9.0f, 0},
  {HH_P_TIME_SPREAD,      "Timing Spread",     "ms", 0.0f,  35.0f,  14.0f, 0},
  {HH_P_VIB_DEPTH,        "Vibrato Depth",     "ct", 0.0f,  35.0f,  10.0f, 0},
  {HH_P_VIB_RATE,         "Vibrato Rate",      "Hz", 3.5f,   7.5f,   5.3f, 0},
  {HH_P_CONSONANT_BYPASS, "Consonant Guard",   "%",  0.0f,   1.0f,   0.85f,0},
  {HH_P_CHOIR_UNISON,     "Choir Doubler",     "%",  0.0f,   1.0f,   0.20f,0},
  {HH_P_VOCODER_EXPR,     "MIDI Expression",   "%",  0.0f,   1.0f,   0.55f,0},
  {HH_P_VOCODER_SYNTH,    "Vocoder Carrier",   "%",  0.0f,   1.0f,   0.0f, 0},
  {HH_P_VOCODER_RELEASE,  "MIDI Release",      "ms",20.0f, 800.0f, 160.0f, 0},

  /* FX & Space */
  {HH_P_LEAD_COMP,        "Lead Comp",         "%",  0.0f,   1.0f,   0.25f,0},
  {HH_P_LEAD_AIR,         "Lead Air",          "dB",-6.0f,   6.0f,   1.0f, 0},
  {HH_P_HARM_WIDTH,       "Harmony Width",     "%",  0.0f,   1.5f,   1.0f, 0},
  {HH_P_HARM_WARMTH,      "Harmony Tone",      "",  -1.0f,   1.0f,  -0.15f,0},
  {HH_P_HARM_TUCK,        "Lead Pocket",       "%",  0.0f,   1.0f,   0.50f,0},
  {HH_P_REVERB_MIX,       "Reverb Mix",        "%",  0.0f,   1.0f,   0.22f,0},
  {HH_P_REVERB_SIZE,      "Reverb Size",       "%",  0.1f,   1.0f,   0.55f,0},
  {HH_P_REVERB_HARM_SEND, "Harmony Verb",      "%",  0.0f,   1.0f,   0.45f,0},
  {HH_P_DELAY_MIX,        "Delay Mix",         "%",  0.0f,   1.0f,   0.12f,0},
  {HH_P_DELAY_MS,         "Delay Time",        "ms",40.0f, 600.0f, 283.0f, 0},
  {HH_P_DELAY_FB,         "Delay Feedback",    "%",  0.0f,   0.75f,  0.28f,0},
  {HH_P_DELAY_DUCK,       "Delay Duck",        "%",  0.0f,   1.0f,   0.60f,0},

  /* Voice 1: High 3rd (Right) */
  {HH_P_V1_ON,            "Voice 1 On",        "",   0.0f,   1.0f,   1.0f, 1},
  {HH_P_V1_INTERVAL,      "Voice 1 Interval",  "",   0.0f,  14.0f,   6.0f, 1}, /* High 3rd */
  {HH_P_V1_LEVEL,         "Voice 1 Level",     "%",  0.0f,   1.0f,   0.78f,0},
  {HH_P_V1_PAN,           "Voice 1 Pan",       "",  -1.0f,   1.0f,   0.48f,0},
  {HH_P_V1_GENDER,        "Voice 1 Gender",    "st",-12.0f, 12.0f,   1.2f, 0},
  {HH_P_V1_DELAY,         "Voice 1 Timing",    "ms", 0.0f,  40.0f,  11.0f, 0},
  {HH_P_V1_HUMAN,         "Voice 1 Human",     "%",  0.0f,   1.0f,   0.75f,0},

  /* Voice 2: Low 3rd (Left) */
  {HH_P_V2_ON,            "Voice 2 On",        "",   0.0f,   1.0f,   1.0f, 1},
  {HH_P_V2_INTERVAL,      "Voice 2 Interval",  "",   0.0f,  14.0f,   4.0f, 1}, /* Low 3rd */
  {HH_P_V2_LEVEL,         "Voice 2 Level",     "%",  0.0f,   1.0f,   0.74f,0},
  {HH_P_V2_PAN,           "Voice 2 Pan",       "",  -1.0f,   1.0f,  -0.48f,0},
  {HH_P_V2_GENDER,        "Voice 2 Gender",    "st",-12.0f, 12.0f,  -1.4f, 0},
  {HH_P_V2_DELAY,         "Voice 2 Timing",    "ms", 0.0f,  40.0f,  16.0f, 0},
  {HH_P_V2_HUMAN,         "Voice 2 Human",     "%",  0.0f,   1.0f,   0.85f,0},

  /* Voice 3: High 5th (Wide Left) */
  {HH_P_V3_ON,            "Voice 3 On",        "",   0.0f,   1.0f,   0.0f, 1},
  {HH_P_V3_INTERVAL,      "Voice 3 Interval",  "",   0.0f,  14.0f,   8.0f, 1}, /* High 5th */
  {HH_P_V3_LEVEL,         "Voice 3 Level",     "%",  0.0f,   1.0f,   0.62f,0},
  {HH_P_V3_PAN,           "Voice 3 Pan",       "",  -1.0f,   1.0f,  -0.78f,0},
  {HH_P_V3_GENDER,        "Voice 3 Gender",    "st",-12.0f, 12.0f,   2.0f, 0},
  {HH_P_V3_DELAY,         "Voice 3 Timing",    "ms", 0.0f,  40.0f,  22.0f, 0},
  {HH_P_V3_HUMAN,         "Voice 3 Human",     "%",  0.0f,   1.0f,   0.90f,0},

  /* Voice 4: Low 6th / Octave (Wide Right) */
  {HH_P_V4_ON,            "Voice 4 On",        "",   0.0f,   1.0f,   0.0f, 1},
  {HH_P_V4_INTERVAL,      "Voice 4 Interval",  "",   0.0f,  14.0f,   2.0f, 1}, /* Low 5th */
  {HH_P_V4_LEVEL,         "Voice 4 Level",     "%",  0.0f,   1.0f,   0.58f,0},
  {HH_P_V4_PAN,           "Voice 4 Pan",       "",  -1.0f,   1.0f,   0.78f,0},
  {HH_P_V4_GENDER,        "Voice 4 Gender",    "st",-12.0f, 12.0f,  -2.2f, 0},
  {HH_P_V4_DELAY,         "Voice 4 Timing",    "ms", 0.0f,  40.0f,  26.0f, 0},
  {HH_P_V4_HUMAN,         "Voice 4 Human",     "%",  0.0f,   1.0f,   0.95f,0},

  /* Arranger & Harmonizer/Tape Character */
  {HH_P_VOICE_LEADING,    "Voice Leading",     "%",  0.0f,   1.0f,   0.60f,0},
  {HH_P_HOLD,             "Harmony Hold",      "",   0.0f,   1.0f,   0.0f, 1},
  {HH_P_PRISM_SNAP,       "Prism Snap",        "%",  0.0f,   1.0f,   0.0f, 0},
  {HH_P_TAPE_GRIT,        "Tape Grit",         "%",  0.0f,   1.0f,   0.0f, 0}
};

static inline float hh_clampf(float x, float lo, float hi) {
  if (!isfinite(x)) return lo;
  return x < lo ? lo : (x > hi ? hi : x);
}

static inline float hh_sanitize(float x) {
  if (!isfinite(x)) return 0.0f;
  return (fabsf(x) < 1e-20f) ? 0.0f : x;
}

static inline void hh_param_format(int id, double v, char *out, int n) {
  static const char *modes[4] = {"Auto Sidechain", "Scale Smart", "MIDI Chord", "Vocoder MIDI"};
  static const char *keys[12] = {"C","C#","D","Eb","E","F","F#","G","Ab","A","Bb","B"};
  static const char *scales[8] = {"Major","Minor","Harm Min","Dorian","Mixolydian","Pent Maj","Pent Min","Blues"};
  static const char *ints[15] = {
    "-Oct","-6th","-5th","-4th","-3rd","Unison",
    "+3rd","+4th","+5th","+6th","+Oct",
    "Chord Low","Chord Mid","Chord High","Chord Top"
  };
  if (id < 0 || id >= HH_NUM_PARAMS) { snprintf(out, (size_t)n, "%.2f", v); return; }
  /* NaN / Inf / huge values: the double->int conversion below is undefined behaviour outside int range */
  if (!isfinite(v)) v = 0.0;
  else if (v > 1e6) v = 1e6;
  else if (v < -1e6) v = -1e6;
  int iv = (int)(v + (v >= 0 ? 0.5 : -0.5));
  if (id == HH_P_MODE) { snprintf(out, (size_t)n, "%s", modes[iv < 0 ? 0 : (iv > 3 ? 3 : iv)]); return; }
  if (id == HH_P_KEY)  { snprintf(out, (size_t)n, "%s", keys[(iv % 12 + 12) % 12]); return; }
  if (id == HH_P_SCALE){ snprintf(out, (size_t)n, "%s", scales[iv < 0 ? 0 : (iv > 7 ? 7 : iv)]); return; }
  if (id == HH_P_V1_INTERVAL || id == HH_P_V2_INTERVAL || id == HH_P_V3_INTERVAL || id == HH_P_V4_INTERVAL) {
    snprintf(out, (size_t)n, "%s", ints[iv < 0 ? 0 : (iv > 14 ? 14 : iv)]);
    return;
  }
  if (id == HH_P_V1_ON || id == HH_P_V2_ON || id == HH_P_V3_ON || id == HH_P_V4_ON || id == HH_P_HOLD) {
    snprintf(out, (size_t)n, "%s", iv ? "On" : "Off");
    return;
  }
  const char *u = hh_param_table[id].unit;
  if (u && strcmp(u, "%") == 0) {
    snprintf(out, (size_t)n, "%.0f%%", v * 100.0);
  } else if (u && u[0]) {
    snprintf(out, (size_t)n, "%.1f %s", v, u);
  } else {
    snprintf(out, (size_t)n, "%.2f", v);
  }
}

/* Lock-free SPSC GUI -> Audio message queue */
enum {
  HH_MSG_PARAM = 1,
  HH_MSG_PARAM_BEGIN,
  HH_MSG_PARAM_END,
  HH_MSG_RESET,
  HH_MSG_MIDI_NOTE_ON,
  HH_MSG_MIDI_NOTE_OFF
};

typedef struct {
  int type;
  int id;
  float value;
} hh_gui_msg;

#define HH_SPSC_CAP 512
typedef struct {
  hh_gui_msg buf[HH_SPSC_CAP];
  volatile uint32_t head;
  volatile uint32_t tail;
} hh_spsc;

static inline int hh_spsc_push(hh_spsc *q, hh_gui_msg m) {
  uint32_t h = __atomic_load_n(&q->head, __ATOMIC_RELAXED);
  uint32_t next = (h + 1u) & (HH_SPSC_CAP - 1u);
  if (next == __atomic_load_n(&q->tail, __ATOMIC_ACQUIRE)) return 0;
  q->buf[h] = m;
  __atomic_store_n(&q->head, next, __ATOMIC_RELEASE);
  return 1;
}

static inline int hh_spsc_pop(hh_spsc *q, hh_gui_msg *m) {
  uint32_t t = __atomic_load_n(&q->tail, __ATOMIC_RELAXED);
  if (t == __atomic_load_n(&q->head, __ATOMIC_ACQUIRE)) return 0;
  *m = q->buf[t];
  __atomic_store_n(&q->tail, (t + 1u) & (HH_SPSC_CAP - 1u), __ATOMIC_RELEASE);
  return 1;
}

/* Lock-free telemetry snapshot (Audio -> GUI) */
typedef struct {
  float lead_midi;              /* continuous detected sung MIDI note (0 if unvoiced) */
  float voicing;                /* 0..1 */
  float lead_rms;
  float sc_rms;                 /* sidechain RMS */
  float out_rms_l, out_rms_r;
  float voice_rms[HH_MAX_VOICES];
  float voice_midi[HH_MAX_VOICES];
  int   voice_active[HH_MAX_VOICES];
  int   chord_root;             /* 0..11, -1 if none */
  int   chord_quality;          /* 0=Maj, 1=Min, 2=7, 3=Min7 */
  float chord_conf;             /* 0..1 */
  int   detected_key;           /* 0..11 */
  int   detected_scale;         /* 0=Maj, 1=Min */
  uint8_t midi_held[16];        /* 128-bit bitmask of held MIDI keys */
} hh_telemetry;

#endif /* HH_PARAMS_H */
