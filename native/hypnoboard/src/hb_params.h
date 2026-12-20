/*
 * HypnoBoard — parameter layout, pedal context, GUI<->audio lock-free queue, telemetry.
 *
 * Parameter ids are STABLE (saved in songs / automation). Layout:
 *   0..5                      global params (HB_P_*)
 *   16 + slot*16 + j          per-slot params, slot 0..11, j = HB_SP_* (0..15)
 * Pedal type indices (HB_SP_TYPE values) are APPEND-ONLY: never renumber a shipped pedal.
 */
#ifndef HB_PARAMS_H
#define HB_PARAMS_H

#include "../../common/hx_compat.h"
#include <stdint.h>
#include <stdio.h>
#include "hb_dsp.h"

#define HB_NUM_SLOTS     12
#define HB_ROW_SLOTS     6
#define HB_NUM_KNOBS     5
#define HB_MAX_ENGINES   5
#define HB_SUBBLOCK      32     /* internal max chunk; per-sample state => block-size invariant */
#define HB_FADE_MS       5.0f   /* bypass / swap / reorder crossfade length */

/* Global params */
enum {
  HB_P_INPUT = 0,   /* input gain dB  -24..+24 */
  HB_P_MIX,         /* board wet/dry  0..1     */
  HB_P_LEVEL,       /* master out dB  -24..+12 */
  HB_P_BYPASS_ALL,  /* 0/1 */
  HB_P_QUALITY,     /* 0 Live (1x), 1 HQ 2x, 2 HQ 4x */
  HB_P_FLOW,        /* 0 2-Row Serial, 1 Parallel Split */
  HB_P_PICKUP,      /* 0..10 guitar / pickup input voicing (0 = Direct, bit-exact) — Iteration 2 */
  HB_NUM_GLOBALS
};

/* Per-slot params (offset j within a slot's 16-id block) */
enum {
  HB_SP_TYPE = 0,   /* pedal index 0 = empty, 1..HB_NUM_PEDALS */
  HB_SP_ENGINE,     /* 0..4 back-end engine / circuit */
  HB_SP_BYPASS,     /* 0/1 */
  HB_SP_K1, HB_SP_K2, HB_SP_K3, HB_SP_K4, HB_SP_K5, /* front-panel knobs, normalized 0..1 */
  HB_SP_MIX,        /* Mod Shop: wet/dry 0..1 */
  HB_SP_TRIM,       /* Mod Shop: output trim dB -24..+12 (effect path only) */
  HB_SP_TONE,       /* Mod Shop: tilt EQ -1..+1 */
  HB_SP_TRAILS,     /* Mod Shop: 0/1 (time-based pedals keep ringing when bypassed) */
  HB_SP_VOLTAGE,    /* Mod Shop: 0..1 (0 = sagging 7V, 0.5 = 9V, 1 = 18V headroom) */
  HB_SP_SPREAD,     /* Mod Shop: stereo spread / width 0..1 */
  HB_SP_SUBDIV,     /* Mod Shop: tempo sync 0 Free, 1 1/4, 2 1/8., 3 1/8, 4 1/4T, 5 1/16, 6 1/32
                       Amp blocks: Cab Model 0..6 (see hb_cab_names) */
  HB_SP_OS,         /* Mod Shop: oversampling 0 Auto(global), 1 1x, 2 2x, 3 4x */
  HB_SLOT_NPARAMS
};
#define HB_SLOT_BASE    16
#define HB_SLOT_STRIDE  16
#define HB_MAX_PARAM_ID (HB_SLOT_BASE + HB_NUM_SLOTS * HB_SLOT_STRIDE)
#define HB_NUM_PARAMS   (HB_NUM_GLOBALS + HB_NUM_SLOTS * HB_SLOT_NPARAMS)
static inline int hb_slot_pid(int slot, int j) { return HB_SLOT_BASE + slot * HB_SLOT_STRIDE + j; }

typedef struct {
  const char *key;    /* bridge key */
  const char *name;
  float min, max, def;
  int stepped;
  int automatable;
} hb_param_spec;

static const hb_param_spec hb_global_specs[HB_NUM_GLOBALS] = {
  {"input",     "Input Gain",   -24.0f, 24.0f, 0.0f, 0, 1},
  {"mix",       "Board Mix",      0.0f,  1.0f, 1.0f, 0, 1},
  {"level",     "Master Level", -24.0f, 12.0f, 0.0f, 0, 1},
  {"bypassAll", "Bypass All",     0.0f,  1.0f, 0.0f, 1, 1},
  {"quality",   "Quality Mode",   0.0f,  2.0f, 0.0f, 1, 1},
  {"flow",      "Signal Flow",    0.0f,  1.0f, 0.0f, 1, 1},
  {"pickup",    "Pickup Voicing", 0.0f, 10.0f, 0.0f, 1, 1},
};

static const hb_param_spec hb_slot_specs[HB_SLOT_NPARAMS] = {
  {"type",      "Pedal",         0.0f, 68.0f, 0.0f, 1, 0}, /* max patched to HB_NUM_PEDALS at runtime */
  {"engine",    "Engine",        0.0f,  4.0f, 0.0f, 1, 1},
  {"bypass",    "Bypass",        0.0f,  1.0f, 0.0f, 1, 1},
  {"k0",        "Knob 1",        0.0f,  1.0f, 0.5f, 0, 1},
  {"k1",        "Knob 2",        0.0f,  1.0f, 0.5f, 0, 1},
  {"k2",        "Knob 3",        0.0f,  1.0f, 0.5f, 0, 1},
  {"k3",        "Knob 4",        0.0f,  1.0f, 0.5f, 0, 1},
  {"k4",        "Knob 5",        0.0f,  1.0f, 0.5f, 0, 1},
  {"mix",       "Mix",           0.0f,  1.0f, 1.0f, 0, 1},
  {"trim",      "Trim",        -24.0f, 12.0f, 0.0f, 0, 1},
  {"tone_trim", "Tone Tilt",    -1.0f,  1.0f, 0.0f, 0, 1},
  {"trails",    "Trails",        0.0f,  1.0f, 1.0f, 1, 1},
  {"voltage",   "Voltage",       0.0f,  1.0f, 0.5f, 0, 1},
  {"width",     "Stereo Width",  0.0f,  1.0f, 0.5f, 0, 1},
  {"subdiv",    "Tempo Sync",    0.0f,  6.0f, 0.0f, 1, 1}, /* amps: Cab Model */
  {"os",        "Oversampling",  0.0f,  3.0f, 0.0f, 1, 1},
};

#define HB_NUM_SUBDIV 7
static const char *const hb_subdiv_names[HB_NUM_SUBDIV] = {"Free", "1/4", "1/8.", "1/8", "1/4T", "1/16", "1/32"};
static const float hb_subdiv_beats[HB_NUM_SUBDIV] = {0.0f, 1.0f, 0.75f, 0.5f, 2.0f / 3.0f, 0.25f, 0.125f};
/* Amp blocks reuse the subdiv slot as Cab Model, tone_trim as Mic Blend (ribbon dark -1 .. dynamic bright +1),
 * width as Room Mics, voltage as Power-Amp Sag. */
#define HB_NUM_CABS 7
#define HB_CAB_BYPASS 6
static const char *const hb_cab_names[HB_NUM_CABS] = {"1x12 Jensen", "2x12 Blue Alnico", "4x12 Greenback", "4x12 V30",
                                                      "8x10 Bass", "1x15 Vintage", "Cab Bypass"};
static const char *const hb_os_names[4] = {"Auto", "Live 1x", "Studio 2x", "Studio 4x"};
static const char *const hb_quality_names[3] = {"LIVE", "HQ 2x", "HQ 4x"};
static const char *const hb_flow_names[2] = {"2-Row Serial", "Parallel Split"};

/* ---------------- Board looper (shared, owned by at most one DL-4000 slot) ---------------- */
enum { HB_LOOP_STOP = 0, HB_LOOP_REC, HB_LOOP_PLAY, HB_LOOP_DUB };
/* Looper footswitch commands (one-shot, delivered via HB_MSG_LOOP / hb_board_loop_cmd) */
enum { HB_LCMD_NONE = 0, HB_LCMD_REC, HB_LCMD_PLAY, HB_LCMD_STOP, HB_LCMD_CLEAR, HB_LCMD_DUB };
typedef struct {
  float *buf[2];
  int cap;         /* samples per channel */
  int len;         /* recorded loop length, 0 = empty */
  double pos;      /* playback position (fractional for half speed) */
  int state;       /* HB_LOOP_* (realized) */
  int owner;       /* slot index or -1 */
  float fade;      /* playback gain ramp */
} hb_looper;

/* ---------------- Context handed to a pedal's process() ---------------- */
struct hb_nam_model; /* hb_nam.h: loaded .nam model (audio thread mutates only its streaming state) */
struct hb_ir;        /* hb_nam.h: loaded cabinet impulse response (read-only on the audio thread) */
typedef struct {
  float sr, isr;
  float k[HB_NUM_KNOBS];   /* smoothed knobs 0..1 */
  int engine;
  float voltage;           /* 0..1 */
  float spread;            /* 0..1 */
  int subdiv;              /* 0 = free */
  float bpm;               /* host tempo (120 if unknown) */
  int os;                  /* 1, 2, 4 */
  int hold;                /* freeze / infinite hold (time pedals) */
  int loop_cmd;            /* HB_LCMD_* one-shot for the looper owner (0 = none) */
  int dirty;               /* knobs/deep moved since last call (or first call after init) */
  hb_looper *looper;       /* non-NULL only for the slot that owns the board looper */
  float tone;              /* Mod Shop tone_trim -1..+1, handed to amp blocks only (Mic Blend; 0 for others) */
  struct hb_nam_model *nam; /* Iteration 3: the slot's loaded .nam model (NULL = none / embedded engine) */
  const struct hb_ir *ir;   /* Iteration 3: the slot's loaded cab IR (NULL = built-in IIR cab), amp blocks only */
  /* v1.5.0 warm .nam swap: while a crossfade runs, `nam_next` is the incoming model (NULL = the built-in engine) and
     xf[i] (per sample, 0..1) its weight; both engines run, so neither ever starts cold. xf NULL = no crossfade. */
  struct hb_nam_model *nam_next;
  const float *xf;
  float expr;               /* v1.5.0: smoothed expression pedal 0..1 (CC#11), or -1 when no pedal has moved */
} hb_pctx;

static inline float hb_sync_seconds(const hb_pctx *c, float free_sec) {
  if (c->subdiv > 0 && c->subdiv < HB_NUM_SUBDIV && c->bpm > 20.0f) return (60.0f / c->bpm) * hb_subdiv_beats[c->subdiv];
  return free_sec;
}

/* ---------------- Pedal model definition ---------------- */
typedef struct {
  const char *id;          /* stable string id, e.g. "azure_sky" */
  const char *name;        /* display name */
  const char *homage;      /* "inspired by" description */
  const char *category;    /* drive | modulation | time | dynamics | filter | pitch | lofi | utility | amp */
  int nknobs;
  const char *knob_names[HB_NUM_KNOBS];
  float knob_def[HB_NUM_KNOBS];
  int nengines;
  const char *engine_names[HB_MAX_ENGINES];
  int additive;            /* 1: process() returns wet only, board adds dry (delays/reverbs/looper) */
  int uses_os;             /* honors oversampling (nonlinear) */
  int uses_tempo;          /* honors Tempo Sync */
  size_t (*need)(float sr);
  void (*init)(void *mem, size_t bytes, float sr);
  void (*process)(void *mem, const hb_pctx *c, float *L, float *R, int n);
  int keep_running;        /* keep processing while bypassed (output discarded) so detectors stay current: no engage burst */
  int amp;                 /* 1: amp + cab block — tone_trim goes to the block (Mic Blend) instead of the board tilt,
                              subdiv = Cab Model, width = Room Mics, voltage = power sag */
  int cab_def;             /* amp blocks: default Cab Model (subdiv) loaded with the block */
} hb_pedal_def;

/* ---------------- GUI -> audio lock-free SPSC queue ---------------- */
enum {
  HB_MSG_PARAM = 1,        /* id, value */
  HB_MSG_PARAM_BEGIN,      /* id */
  HB_MSG_PARAM_END,        /* id */
  HB_MSG_ORDER,            /* u64 = packed order */
  HB_MSG_SET_PEDAL,        /* slot, a = pedal index (0 = remove) -> also resets knobs to pedal defaults */
  HB_MSG_BOARD_PRESET,     /* a = preset index */
  HB_MSG_PEDAL_PRESET,     /* slot, a = preset index within that pedal */
  HB_MSG_SOLO,             /* slot, a = 0/1 */
  HB_MSG_HOLD,             /* slot, a = 0/1 */
  HB_MSG_COPY_SLOT,        /* slot = src, a = dst */
  HB_MSG_RESET_BOARD,      /* empty board, defaults */
  HB_MSG_LOOP,             /* slot, a = HB_LCMD_* */
  HB_MSG_TUNER_MUTE        /* a = 0/1: mute the board output while tuning (Iteration 4) */
};
typedef struct {
  int32_t type;
  int32_t slot;
  int32_t a;
  float value;
  uint64_t u64;
} hb_msg;

#define HB_SPSC_CAP 1024
typedef struct {
  hb_msg buf[HB_SPSC_CAP];
  volatile uint32_t head;
  volatile uint32_t tail;
} hb_spsc;
static inline int hb_spsc_push(hb_spsc *q, hb_msg m) {
  uint32_t h = __atomic_load_n(&q->head, __ATOMIC_RELAXED);
  uint32_t next = (h + 1u) & (HB_SPSC_CAP - 1u);
  if (next == __atomic_load_n(&q->tail, __ATOMIC_ACQUIRE)) return 0;
  q->buf[h] = m;
  __atomic_store_n(&q->head, next, __ATOMIC_RELEASE);
  return 1;
}
static inline int hb_spsc_pop(hb_spsc *q, hb_msg *m) {
  uint32_t t = __atomic_load_n(&q->tail, __ATOMIC_RELAXED);
  if (t == __atomic_load_n(&q->head, __ATOMIC_ACQUIRE)) return 0;
  *m = q->buf[t];
  __atomic_store_n(&q->tail, (t + 1u) & (HB_SPSC_CAP - 1u), __ATOMIC_RELEASE);
  return 1;
}

/* ---------------- Telemetry (audio -> GUI, plain snapshot, benign races) ---------------- */
#define HB_TUNER_RING 4096
typedef struct {
  float in_peak[2], out_peak[2];       /* linear, decaying peak hold */
  float in_rms[2], out_rms[2];
  float slot_level[HB_NUM_SLOTS];      /* per-slot output peak (LED glow) */
  float slot_active[HB_NUM_SLOTS];     /* realized engage amount 0..1 */
  float cpu;                           /* % of the real-time budget (filled by plugin wrapper) */
  int loop_state, loop_owner;
  float loop_len_s, loop_pos;          /* seconds, 0..1 */
  float expr;                          /* v1.5.0: smoothed expression pedal 0..1, -1 = not in use */
  /* tuner ring: mono, decimated input (GUI thread runs pitch detection) */
  float tuner_ring[HB_TUNER_RING];
  volatile uint32_t tuner_w;
  float tuner_fs;
} hb_telemetry;

#endif /* HB_PARAMS_H */
