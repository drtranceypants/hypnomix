/*
 * HypnoBoard — pedalboard engine (header-only, plain C, no clap.h dependency).
 *
 * THREE-THREAD CONTRACT
 *   main thread : hb_board_create / hb_board_destroy (the ONLY allocations), state load,
 *                 hb_board_post() of GUI messages, reading p[] / telemetry for display.
 *   audio thread: hb_board_process(), hb_board_handle_msg() (drained from the SPSC queue).
 *                 Lock-free, wait-free, zero heap allocation, no I/O, no mutexes.
 *   GUI thread  : (= main thread on macOS) pushes hb_msg into the SPSC queue only.
 *
 * LOADED ASSETS (Iteration 3: .nam models + cab IRs, per slot and kind)
 *   main thread loads/parses/allocates, then publishes with an atomic exchange on ast_pend (freeing any
 *   never-taken older pending asset). The audio thread takes it at a control tick inside the slot's 5 ms
 *   swap fade (so the change is click-free and on the absolute grid), parks the previous active asset in
 *   ast_ret, and the main thread frees ast_ret later (hb_board_collect_assets). Nothing is ever freed or
 *   allocated on the audio thread.
 *
 * Every slot owns a pre-allocated arena big enough for any pedal model at the current sample
 * rate, so swapping a pedal model never allocates. Bypass, model/engine swaps, re-ordering,
 * signal-flow changes and Bypass All are all click-free 5 ms crossfades. The dry path is never
 * delayed: algorithmic latency is 0 samples in every mode.
 */
#ifndef HB_BOARD_CORE_H
#define HB_BOARD_CORE_H

#include "../../common/hx_compat.h"
#include <stdlib.h>
#include "hb_presets.h"

#define HB_LOOPER_SECONDS 12.0f
#define HB_MAX_INITS_PER_CHUNK 2

typedef struct {
  int type, engine, os;          /* realized model / engine / oversampling factor */
  uint8_t *mem;                  /* arena (owned by board block) */
  float swap_g; int swap_dir;    /* model-swap fade: dir -1 fading out, +1 fading in, 0 idle */
  float act;                     /* bypass engage ramp 0..1 */
  float ks[HB_NUM_KNOBS];        /* smoothed knobs */
  float mix_s, trim_s, tone_s;   /* smoothed deep params */
  hb_op tilt[2];
  int quiet, sleeping, dirty;
  int loop_cmd, hold_prev;
  float P[HB_SLOT_STRIDE];       /* the slot's effective params; FROZEN while fading out for a swap/remove,
                                    so the old pedal fades with its old settings (no zipper on removal) */
  /* v1.5.0 warm .nam swap (NAM Neural Rig only): the incoming model (or NULL = built-in engine) is ast_act at once;
     xf_old = the outgoing one (audio-owned) still sounding. xf_state 1 = warm-up (both engines run, output = old),
     2 = 5 ms crossfade old -> new; then xf_old is retired. */
  void *xf_old; int xf_state, xf_n; float xf_g;
} hb_slot;

#define HB_NAM_WARM_MS 50.0f   /* warm-up before a .nam <-> built-in crossfade: > 4.5 x the 15 Hz DC blocker time constant */

typedef struct {
  float sr, isr;
  float p[HB_MAX_PARAM_ID];      /* desired parameter values by id (host/GUI/state write here) */
  float pc[HB_MAX_PARAM_ID];     /* control snapshot, latched every HB_SUBBLOCK samples on an ABSOLUTE
                                    sample grid, so control rate never depends on host block splits */
  uint32_t solo_c, hold_c;       /* latched masks */
  uint64_t order_c;              /* latched desired order */
  uint64_t frame;                /* running sample counter (control grid) */
  hb_slot slot[HB_NUM_SLOTS];
  uint8_t order[HB_NUM_SLOTS];   /* realized processing order (position -> slot id) */
  volatile uint64_t order_desired;
  int flow;                      /* realized flow */
  float board_g; int board_dir;  /* reorder / flow fade */
  float bypass_g;                /* 0 = board active, 1 = bypass all */
  float in_s, mix_s, level_s;
  float bpm;
  volatile uint32_t solo_mask, hold_mask;
  float fade_step, smooth_a;
  float smooth_pow[HB_SUBBLOCK + 1];
  hb_looper looper;
  uint8_t *block;                /* single allocation: 12 slot arenas + looper */
  size_t slot_cap;
  int tuner_dec, tuner_cnt; float tuner_acc;
  hb_spsc q;
  hb_telemetry tel;
  /* Pickup / guitar input voicing (Iteration 2): runs on the effect (wet) path in front of the rows.
     The dry path, Bypass All and Board Mix 0 stay the raw input. Changes crossfade through the dry
     signal over 5 ms; Direct (0) is skipped entirely, so it is bit-exact. */
  int pk_type; float pk_g;
  hb_pickup_st pk;
  /* Loaded assets (Iteration 3). pend/ret: atomic hand-off; act: audio-owned. path/name/err: main thread only. */
  void *ast_pend[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS];
  void *ast_act[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS];
  void *ast_ret[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS];
  void *ast_ret2[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS]; /* v1.5.0: second retire slot (a warm swap can retire one while another waits) */
  char ast_unload;  /* its address is the "unload" sentinel (same address in every translation unit) */
  char ast_path[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS][HB_ASSET_PATH];
  char ast_name[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS][HB_ASSET_NAME];
  /* Tuner mute (Iteration 4): silences the board OUTPUT with a 5 ms ramp while the tuner keeps reading the input.
     A performance state, not a CLAP param (not saved, not automatable). tuner_mute: desired (any thread),
     tmute_c: latched on the control grid, tmute_m: realized mute amount 0..1 (0 = open, so a zeroed board is unmuted). */
  volatile int tuner_mute;
  int tmute_c;
  float tmute_m;
  /* MIDI expression (v1.5.0): expr = desired pedal position 0..1 (any thread; -1 = never moved), expr_s = smoothed
     on the audio thread (one-pole ~30 ms per sample, so sweeps are zipper- and click-free). */
  volatile float expr;
  float expr_s;
} hb_board;

/* ---------------- order packing (12 x 4-bit nibbles) ---------------- */
static inline uint64_t hb_order_pack(const uint8_t *o) {
  uint64_t v = 0;
  for (int i = 0; i < HB_NUM_SLOTS; i++) v |= (uint64_t)(o[i] & 15u) << (4 * i);
  return v;
}
static inline int hb_order_unpack(uint64_t v, uint8_t *o) { /* returns 1 if a valid permutation */
  unsigned seen = 0;
  for (int i = 0; i < HB_NUM_SLOTS; i++) {
    unsigned s = (unsigned)((v >> (4 * i)) & 15u);
    if (s >= HB_NUM_SLOTS || (seen & (1u << s))) return 0;
    seen |= 1u << s; o[i] = (uint8_t)s;
  }
  return 1;
}
static inline uint64_t hb_order_identity(void) {
  uint8_t o[HB_NUM_SLOTS];
  for (int i = 0; i < HB_NUM_SLOTS; i++) o[i] = (uint8_t)i;
  return hb_order_pack(o);
}

/* ---------------- param helpers ---------------- */
static inline const hb_param_spec *hb_param_spec_for(int id, int *slot, int *j) {
  if (id >= 0 && id < HB_NUM_GLOBALS) { if (slot) *slot = -1; if (j) *j = id; return &hb_global_specs[id]; }
  if (id >= HB_SLOT_BASE && id < HB_MAX_PARAM_ID) {
    int s = (id - HB_SLOT_BASE) / HB_SLOT_STRIDE, jj = (id - HB_SLOT_BASE) % HB_SLOT_STRIDE;
    if (jj < HB_SLOT_NPARAMS) { if (slot) *slot = s; if (j) *j = jj; return &hb_slot_specs[jj]; }
  }
  return NULL;
}
static inline int hb_param_valid(int id) { return hb_param_spec_for(id, NULL, NULL) != NULL; }
static inline float hb_param_max(int id) {
  int s, j;
  const hb_param_spec *sp = hb_param_spec_for(id, &s, &j);
  if (!sp) return 0.0f;
  if (s >= 0 && j == HB_SP_TYPE) return (float)HB_NUM_PEDALS;
  return sp->max;
}
static inline float hb_param_clamp(int id, float v) {
  const hb_param_spec *sp = hb_param_spec_for(id, NULL, NULL);
  if (!sp || !isfinite(v)) return sp ? sp->def : 0.0f;
  v = hb_clampf(v, sp->min, hb_param_max(id));
  if (sp->stepped) v = floorf(v + 0.5f);
  return v;
}
/* the i-th exposed parameter (0..HB_NUM_PARAMS-1) -> stable id */
static inline int hb_param_index_to_id(int i) {
  if (i < 0 || i >= HB_NUM_PARAMS) return -1;
  if (i < HB_NUM_GLOBALS) return i;
  i -= HB_NUM_GLOBALS;
  return hb_slot_pid(i / HB_SLOT_NPARAMS, i % HB_SLOT_NPARAMS);
}
static inline float hb_param_default(int id) {
  const hb_param_spec *sp = hb_param_spec_for(id, NULL, NULL);
  return sp ? sp->def : 0.0f;
}

typedef void (*hb_notify_fn)(void *ctx, int id, float value);
static inline void hb_board_set_param_n(hb_board *b, int id, float v, hb_notify_fn nf, void *nctx) {
  if (!hb_param_valid(id)) return;
  v = hb_param_clamp(id, v);
  if (b->p[id] != v) { b->p[id] = v; if (nf) nf(nctx, id, v); }
}
static inline void hb_board_set_param(hb_board *b, int id, float v) { hb_board_set_param_n(b, id, v, NULL, NULL); }

/* Put a pedal model into a slot with its default knobs and Mod Shop settings */
static inline void hb_board_slot_defaults(hb_board *b, int slot, int pedal, hb_notify_fn nf, void *nctx) {
  if (slot < 0 || slot >= HB_NUM_SLOTS) return;
  const hb_pedal_def *d = hb_pedal_get(pedal);
  for (int j = 0; j < HB_SLOT_NPARAMS; j++) {
    float v = hb_slot_specs[j].def;
    if (j == HB_SP_TYPE) v = (float)(d ? pedal : 0);
    else if (j >= HB_SP_K1 && j <= HB_SP_K5) v = d ? d->knob_def[j - HB_SP_K1] : 0.5f;
    else if (j == HB_SP_SUBDIV && d && d->amp) v = (float)d->cab_def; /* amps: subdiv = Cab Model */
    hb_board_set_param_n(b, hb_slot_pid(slot, j), v, nf, nctx);
  }
}

static inline void hb_board_globals_defaults(hb_board *b, hb_notify_fn nf, void *nctx) {
  for (int i = 0; i < HB_NUM_GLOBALS; i++) hb_board_set_param_n(b, i, hb_global_specs[i].def, nf, nctx);
}

static inline void hb_board_apply_preset(hb_board *b, int idx, hb_notify_fn nf, void *nctx) {
  if (idx < 0 || idx >= HB_NUM_BOARD_PRESETS) return;
  const hb_board_preset *pr = &hb_board_presets[idx];
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    const hb_board_slot_preset *sp = &pr->slot[s];
    hb_board_slot_defaults(b, s, sp->pedal, nf, nctx);
    if (!sp->pedal) continue;
    const hb_pedal_def *d = hb_pedal_get(sp->pedal);
    hb_board_set_param_n(b, hb_slot_pid(s, HB_SP_ENGINE), (float)sp->engine, nf, nctx);
    for (int k = 0; k < (d ? d->nknobs : 0); k++) hb_board_set_param_n(b, hb_slot_pid(s, HB_SP_K1 + k), sp->k[k], nf, nctx);
    hb_board_set_param_n(b, hb_slot_pid(s, HB_SP_MIX), sp->mix, nf, nctx);
    hb_board_set_param_n(b, hb_slot_pid(s, HB_SP_BYPASS), (float)sp->bypass, nf, nctx);
    if (sp->cab >= 0 && d && d->amp) hb_board_set_param_n(b, hb_slot_pid(s, HB_SP_SUBDIV), (float)sp->cab, nf, nctx);
    if (sp->trim != 0.0f) hb_board_set_param_n(b, hb_slot_pid(s, HB_SP_TRIM), sp->trim, nf, nctx); /* unity-gain leveling */
  }
  hb_board_set_param_n(b, HB_P_FLOW, (float)pr->flow, nf, nctx);
  hb_board_set_param_n(b, HB_P_PICKUP, (float)pr->pickup, nf, nctx);
  hb_board_set_param_n(b, HB_P_BYPASS_ALL, 0.0f, nf, nctx);
  __atomic_store_n(&b->order_desired, hb_order_identity(), __ATOMIC_RELEASE);
  __atomic_store_n(&b->solo_mask, 0u, __ATOMIC_RELAXED);
  __atomic_store_n(&b->hold_mask, 0u, __ATOMIC_RELAXED);
}

static inline void hb_board_apply_pedal_preset(hb_board *b, int slot, int idx, hb_notify_fn nf, void *nctx) {
  if (slot < 0 || slot >= HB_NUM_SLOTS) return;
  int pedal = (int)b->p[hb_slot_pid(slot, HB_SP_TYPE)];
  const hb_pedal_preset *pp = hb_pedal_preset_get(pedal, idx);
  const hb_pedal_def *d = hb_pedal_get(pedal);
  if (!pp || !d) return;
  hb_board_set_param_n(b, hb_slot_pid(slot, HB_SP_ENGINE), (float)pp->engine, nf, nctx);
  for (int k = 0; k < d->nknobs; k++) hb_board_set_param_n(b, hb_slot_pid(slot, HB_SP_K1 + k), pp->k[k], nf, nctx);
}

/* ---------------- message handling (audio thread or params.flush) ---------------- */
static inline void hb_board_handle_msg(hb_board *b, const hb_msg *m, hb_notify_fn nf, void *nctx) {
  int s = m->slot;
  switch (m->type) {
    case HB_MSG_PARAM: hb_board_set_param_n(b, m->a, m->value, nf, nctx); break;
    case HB_MSG_ORDER: { uint8_t o[HB_NUM_SLOTS]; if (hb_order_unpack(m->u64, o)) __atomic_store_n(&b->order_desired, m->u64, __ATOMIC_RELEASE); } break;
    case HB_MSG_SET_PEDAL:
      if (s >= 0 && s < HB_NUM_SLOTS) {
        hb_board_slot_defaults(b, s, m->a, nf, nctx);
        uint32_t bit = 1u << s;
        __atomic_fetch_and(&b->solo_mask, ~bit, __ATOMIC_RELAXED);
        __atomic_fetch_and(&b->hold_mask, ~bit, __ATOMIC_RELAXED);
      }
      break;
    case HB_MSG_BOARD_PRESET: hb_board_apply_preset(b, m->a, nf, nctx); break;
    case HB_MSG_PEDAL_PRESET: hb_board_apply_pedal_preset(b, s, m->a, nf, nctx); break;
    case HB_MSG_SOLO:
      if (s >= 0 && s < HB_NUM_SLOTS) {
        if (m->a) __atomic_fetch_or(&b->solo_mask, 1u << s, __ATOMIC_RELAXED);
        else __atomic_fetch_and(&b->solo_mask, ~(1u << s), __ATOMIC_RELAXED);
      }
      break;
    case HB_MSG_HOLD:
      if (s >= 0 && s < HB_NUM_SLOTS) {
        if (m->a) __atomic_fetch_or(&b->hold_mask, 1u << s, __ATOMIC_RELAXED);
        else __atomic_fetch_and(&b->hold_mask, ~(1u << s), __ATOMIC_RELAXED);
      }
      break;
    case HB_MSG_COPY_SLOT:
      if (s >= 0 && s < HB_NUM_SLOTS && m->a >= 0 && m->a < HB_NUM_SLOTS && m->a != s)
        for (int j = 0; j < HB_SLOT_NPARAMS; j++) hb_board_set_param_n(b, hb_slot_pid(m->a, j), b->p[hb_slot_pid(s, j)], nf, nctx);
      break;
    case HB_MSG_RESET_BOARD:
      for (int k = 0; k < HB_NUM_SLOTS; k++) hb_board_slot_defaults(b, k, 0, nf, nctx);
      hb_board_globals_defaults(b, nf, nctx);
      __atomic_store_n(&b->order_desired, hb_order_identity(), __ATOMIC_RELEASE);
      __atomic_store_n(&b->solo_mask, 0u, __ATOMIC_RELAXED);
      __atomic_store_n(&b->hold_mask, 0u, __ATOMIC_RELAXED);
      break;
    case HB_MSG_LOOP: if (s >= 0 && s < HB_NUM_SLOTS) b->slot[s].loop_cmd = m->a; break;
    case HB_MSG_TUNER_MUTE: __atomic_store_n(&b->tuner_mute, m->a ? 1 : 0, __ATOMIC_RELAXED); break;
    default: break;
  }
}
static inline int hb_board_post(hb_board *b, hb_msg m) { return hb_spsc_push(&b->q, m); }
static inline void hb_board_drain(hb_board *b, hb_notify_fn nf, void *nctx) {
  hb_msg m;
  while (hb_spsc_pop(&b->q, &m)) hb_board_handle_msg(b, &m, nf, nctx);
}

/* ---------------- realization helpers (audio thread) ---------------- */
static inline int hb_type_in(const float *P, int s) { return hb_clampi((int)(P[hb_slot_pid(s, HB_SP_TYPE)] + 0.5f), 0, HB_NUM_PEDALS); }
static inline int hb_engine_in(const float *P, int s, int type) {
  const hb_pedal_def *d = hb_pedal_get(type);
  return d ? hb_clampi((int)(P[hb_slot_pid(s, HB_SP_ENGINE)] + 0.5f), 0, d->nengines - 1) : 0;
}
static inline int hb_os_in(const float *P, int s, int type) {
  const hb_pedal_def *d = hb_pedal_get(type);
  if (!d || !d->uses_os) return 1;
  int so = (int)(P[hb_slot_pid(s, HB_SP_OS)] + 0.5f);
  int q = (int)(P[HB_P_QUALITY] + 0.5f);
  if (so == 0) return q == 2 ? 4 : (q == 1 ? 2 : 1);
  return so == 3 ? 4 : (so == 2 ? 2 : 1);
}
/* desired (= latest written) values: for GUI / state / tests */
static inline int hb_desired_type(const hb_board *b, int s) { return hb_type_in(b->p, s); }
static inline int hb_desired_engine(const hb_board *b, int s, int type) { return hb_engine_in(b->p, s, type); }
static inline int hb_desired_os(const hb_board *b, int s, int type) { return hb_os_in(b->p, s, type); }

/* latch the control snapshot (audio thread, at control ticks only) */
static inline void hb_board_latch(hb_board *b) {
  memcpy(b->pc, b->p, sizeof b->pc);
  b->solo_c = __atomic_load_n(&b->solo_mask, __ATOMIC_RELAXED);
  b->hold_c = __atomic_load_n(&b->hold_mask, __ATOMIC_RELAXED);
  b->order_c = __atomic_load_n(&b->order_desired, __ATOMIC_ACQUIRE);
  b->tmute_c = __atomic_load_n(&b->tuner_mute, __ATOMIC_RELAXED) != 0;
}
static inline void hb_slot_snap(hb_board *b, int s) {
  hb_slot *sl = &b->slot[s];
  memcpy(sl->P, &b->pc[hb_slot_pid(s, 0)], sizeof sl->P);
  for (int k = 0; k < HB_NUM_KNOBS; k++) sl->ks[k] = b->pc[hb_slot_pid(s, HB_SP_K1 + k)];
  sl->mix_s = b->pc[hb_slot_pid(s, HB_SP_MIX)];
  sl->trim_s = hb_db2lin(b->pc[hb_slot_pid(s, HB_SP_TRIM)]);
  sl->tone_s = b->pc[hb_slot_pid(s, HB_SP_TONE)];
}
/* ---------------- loaded assets: audio-thread side ---------------- */
/* a retire slot the main thread has emptied (ret first, then ret2); NULL if both still hold an asset */
static inline void **hb_asset_free_ret(hb_board *b, int k, int s) {
  if (!__atomic_load_n(&b->ast_ret[k][s], __ATOMIC_ACQUIRE)) return &b->ast_ret[k][s];
  if (!__atomic_load_n(&b->ast_ret2[k][s], __ATOMIC_ACQUIRE)) return &b->ast_ret2[k][s];
  return NULL;
}
static inline void hb_asset_retire(hb_board *b, int k, int s, void *a) {
  void **r = hb_asset_free_ret(b, k, s);
  if (a && r) __atomic_store_n(r, a, __ATOMIC_RELEASE);
}
static inline int hb_asset_kind_takeable(hb_board *b, int k, int s) {
  if (!__atomic_load_n(&b->ast_pend[k][s], __ATOMIC_ACQUIRE)) return 0;
  return !b->ast_act[k][s] || hb_asset_free_ret(b, k, s) != NULL;
}
static inline int hb_asset_takeable(hb_board *b, int s) {
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++) if (hb_asset_kind_takeable(b, k, s)) return 1;
  return 0;
}
/* Finish a warm .nam swap now: the outgoing model is retired (the incoming one is already ast_act). */
static inline void hb_xf_finish(hb_board *b, int s) {
  hb_slot *sl = &b->slot[s];
  if (!sl->xf_state) return;
  hb_asset_retire(b, HB_ASSET_NAM, s, sl->xf_old); /* a free retire slot was checked when the swap began */
  sl->xf_old = NULL; sl->xf_state = 0; sl->xf_n = 0; sl->xf_g = 0.0f;
}
static inline void hb_asset_take(hb_board *b, int s) {
  hb_xf_finish(b, s);
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++) {
    if (!hb_asset_kind_takeable(b, k, s)) continue; /* nothing new, or main hasn't collected yet */
    void *p = __atomic_exchange_n(&b->ast_pend[k][s], (void *)NULL, __ATOMIC_ACQ_REL);
    if (!p) continue;
    hb_asset_retire(b, k, s, b->ast_act[k][s]);
    b->ast_act[k][s] = (p == (void *)&b->ast_unload) ? NULL : p;
  }
}
/* Begin a warm .nam swap on a playing NAM Neural Rig: take the pending model (or unload) without touching the
   pedal's state. Both engines then run for HB_NAM_WARM_MS before a 5 ms crossfade, so the built-in engine (or the
   new model) never starts cold and nothing clicks. Needs a free retire slot for the outgoing model. */
static inline void hb_xf_begin(hb_board *b, int s) {
  hb_slot *sl = &b->slot[s];
  void *p = __atomic_exchange_n(&b->ast_pend[HB_ASSET_NAM][s], (void *)NULL, __ATOMIC_ACQ_REL);
  if (!p) return;
  void *in = (p == (void *)&b->ast_unload) ? NULL : p;
  if (!in && !b->ast_act[HB_ASSET_NAM][s]) return; /* unload with nothing loaded */
  sl->xf_old = b->ast_act[HB_ASSET_NAM][s]; b->ast_act[HB_ASSET_NAM][s] = in;
  sl->xf_state = 1; sl->xf_n = 0; sl->xf_g = 0.0f;
}
static inline void hb_slot_realize(hb_board *b, int s) {
  hb_slot *sl = &b->slot[s];
  hb_asset_take(b, s); /* new .nam / IR lands here: inside the swap fade, before the pedal's state is cleared */
  int t = hb_type_in(b->pc, s);
  sl->type = t;
  sl->engine = hb_engine_in(b->pc, s, t);
  sl->os = hb_os_in(b->pc, s, t);
  const hb_pedal_def *d = hb_pedal_get(t);
  if (d && sl->mem) d->init(sl->mem, b->slot_cap, b->sr);
  memset(sl->tilt, 0, sizeof sl->tilt);
  hb_op_set(&sl->tilt[0], 800.0f, b->sr); hb_op_set(&sl->tilt[1], 800.0f, b->sr);
  hb_slot_snap(b, s);
  sl->quiet = 0; sl->sleeping = 0; sl->dirty = 1;
  if (b->looper.owner == s) { b->looper.owner = -1; b->looper.len = 0; b->looper.state = HB_LOOP_STOP; b->looper.fade = 0.0f; }
}
static inline int hb_slot_target_engaged(const hb_board *b, int s) {
  if (b->slot[s].P[HB_SP_BYPASS] > 0.5f) return 0;
  if (b->solo_c && !(b->solo_c & (1u << s))) return 0;
  return 1;
}

/* Drive every pending model/engine/oversampling change through the swap fade. */
static inline void hb_board_realize(hb_board *b, int immediate) {
  int inits = 0;
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    hb_slot *sl = &b->slot[s];
    int t = hb_type_in(b->pc, s);
    int cfg = (t != sl->type) || (t && (hb_engine_in(b->pc, s, t) != sl->engine || hb_os_in(b->pc, s, t) != sl->os));
    const hb_pedal_def *cur = hb_pedal_get(sl->type);
    int silent = (sl->type == 0) || (sl->act <= 0.0f && cur && !cur->additive) || sl->swap_g <= 0.0f;
    int tk_nam = hb_asset_kind_takeable(b, HB_ASSET_NAM, s), tk_ir = hb_asset_kind_takeable(b, HB_ASSET_IR, s);
    /* v1.5.0: a lone .nam change on a playing NAM Neural Rig is a warm in-engine crossfade, not a swap through dry */
    int warm = !immediate && !cfg && !tk_ir && !silent && sl->swap_dir >= 0 && sl->type == HB_PEDAL_NAM_RIG && sl->sleeping == 0;
    if (sl->xf_state && (!warm || immediate)) hb_xf_finish(b, s);  /* settle / bypass / other change: land it now */
    if (warm && tk_nam) { if (!sl->xf_state) hb_xf_begin(b, s); tk_nam = 0; } /* a newer model waits for this swap */
    int pend = cfg || tk_ir || tk_nam;
    if (pend) {
      /* empty slots, settled-bypassed non-additive slots and forced settles realize immediately */
      if (immediate || silent) {
        if (!immediate && inits >= HB_MAX_INITS_PER_CHUNK) continue; /* spread memsets over chunks */
        hb_slot_realize(b, s); inits++;
        sl->swap_g = immediate ? 1.0f : 0.0f;
        sl->swap_dir = immediate ? 0 : 1;
      } else sl->swap_dir = -1;
    } else if (sl->swap_dir < 0) sl->swap_dir = 1; /* change was reverted mid-fade */
    if (immediate) { hb_slot_snap(b, s); sl->act = (float)hb_slot_target_engaged(b, s); sl->swap_g = 1.0f; sl->swap_dir = 0; }
  }
  /* order + flow */
  uint8_t o[HB_NUM_SLOTS];
  uint64_t want = b->order_c;
  int flow = (int)(b->pc[HB_P_FLOW] + 0.5f);
  int differs = (want != hb_order_pack(b->order)) || (flow != b->flow);
  if (differs) {
    if (immediate || b->board_g <= 0.0f) {
      if (hb_order_unpack(want, o)) memcpy(b->order, o, sizeof o);
      b->flow = flow;
      b->board_g = immediate ? 1.0f : 0.0f;
      b->board_dir = immediate ? 0 : 1;
    } else b->board_dir = -1;
  } else if (b->board_dir < 0) b->board_dir = 1;
  /* looper ownership: first slot (by id) running DL-4000 / Live Looper */
  if (b->looper.owner >= 0) {
    hb_slot *ow = &b->slot[b->looper.owner];
    if (ow->type != HB_PEDAL_DL4000 || ow->engine != 4) { b->looper.owner = -1; b->looper.len = 0; b->looper.state = HB_LOOP_STOP; b->looper.fade = 0.0f; }
  }
  if (b->looper.owner < 0 && b->looper.buf[0]) {
    for (int s = 0; s < HB_NUM_SLOTS; s++)
      if (b->slot[s].type == HB_PEDAL_DL4000 && b->slot[s].engine == 4) { b->looper.owner = s; break; }
  }
}

/* ---------------- lifecycle (main thread) ---------------- */
static inline void hb_board_init_params(hb_board *b) {
  for (int i = 0; i < HB_NUM_GLOBALS; i++) b->p[i] = hb_global_specs[i].def;
  for (int s = 0; s < HB_NUM_SLOTS; s++)
    for (int j = 0; j < HB_SLOT_NPARAMS; j++) b->p[hb_slot_pid(s, j)] = hb_slot_specs[j].def;
  b->order_desired = hb_order_identity();
  b->solo_mask = 0; b->hold_mask = 0;
  b->expr = -1.0f; b->expr_s = -1.0f; b->tel.expr = -1.0f; /* expression pedal unused until CC#11 / API moves it */
}
/* ---------------- pickup voicing stage ---------------- */
static inline int hb_pickup_target(const hb_board *b) { return hb_clampi((int)(b->pc[HB_P_PICKUP] + 0.5f), 0, HB_NUM_PICKUPS - 1); }
/* Snap to the latched pickup with clean filter history (alloc / settle / reset). */
static inline void hb_board_pickup_snap(hb_board *b) {
  b->pk_type = hb_pickup_target(b);
  hb_pickup_setup(&b->pk, b->pk_type, b->sr);
  b->pk_g = b->pk_type ? 1.0f : 0.0f;
}
static inline void hb_board_pickup_run(hb_board *b, float *L, float *R, int n) {
  int tgt = hb_pickup_target(b);
  if (tgt == 0 && b->pk_type == 0 && b->pk_g <= 0.0f) return; /* Direct: bit-exact, zero CPU */
  float fs = b->fade_step;
  for (int i = 0; i < n; i++) {
    if (tgt != b->pk_type) {          /* fade the old voicing out through dry, then switch */
      b->pk_g -= fs;
      if (b->pk_g <= 0.0f) { b->pk_g = 0.0f; b->pk_type = tgt; hb_pickup_setup(&b->pk, tgt, b->sr); }
    } else if (b->pk_type != 0 && b->pk_g < 1.0f) {
      b->pk_g += fs; if (b->pk_g > 1.0f) b->pk_g = 1.0f;
    }
    if (b->pk_type == 0) continue;
    float yl = hb_pickup_run(&b->pk, 0, L[i]), yr = hb_pickup_run(&b->pk, 1, R[i]);
    L[i] += (yl - L[i]) * b->pk_g;
    R[i] += (yr - R[i]) * b->pk_g;
  }
}

/* Allocate arenas for `sr` and reset DSP. Keeps p[], order and masks. Returns 0 on success. */
static inline void hb_board_collect_assets(hb_board *b);
static inline int hb_board_alloc(hb_board *b, float sr) {
  if (b->block) { free(b->block); b->block = NULL; }
  b->sr = (sr >= 8000.0f && sr <= 768000.0f) ? sr : 48000.0f; /* NaN / 0 / Inf / absurd: 48 kHz (Inf overflowed the delay-line sizing) */
  b->isr = 1.0f / b->sr;
  b->slot_cap = (hb_pedal_max_need(b->sr) + 63u) & ~(size_t)63u;
  int lcap = (int)(HB_LOOPER_SECONDS * b->sr);
  size_t total = b->slot_cap * HB_NUM_SLOTS + (size_t)lcap * 2u * sizeof(float) + 64u;
  b->block = (uint8_t *)calloc(1, total);
  if (!b->block) return -1;
  for (int s = 0; s < HB_NUM_SLOTS; s++) b->slot[s].mem = b->block + b->slot_cap * (size_t)s;
  float *lb = (float *)(b->block + b->slot_cap * HB_NUM_SLOTS);
  memset(&b->looper, 0, sizeof b->looper);
  b->looper.buf[0] = lb; b->looper.buf[1] = lb + lcap; b->looper.cap = lcap; b->looper.owner = -1;
  b->fade_step = 1.0f / (HB_FADE_MS * 0.001f * b->sr);
  b->smooth_a = 1.0f - expf(-1.0f / (0.02f * b->sr));
  for (int n = 0; n <= HB_SUBBLOCK; n++) b->smooth_pow[n] = powf(1.0f - b->smooth_a, (float)n);
  b->tuner_dec = hb_clampi((int)(b->sr / 24000.0f + 0.5f), 1, 16);
  b->tuner_cnt = 0; b->tuner_acc = 0.0f;
  b->tel.tuner_fs = b->sr / (float)b->tuner_dec;
  if (b->bpm <= 0.0f) b->bpm = 120.0f;
  /* audio is stopped here (activate): land in-flight warm swaps, retire collected, IRs re-prepared for the new rate */
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    hb_board_collect_assets(b);
    hb_xf_finish(b, s);
  }
  hb_board_collect_assets(b);
  for (int s = 0; s < HB_NUM_SLOTS; s++) { b->slot[s].type = 0; b->slot[s].loop_cmd = 0; }
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    if (b->ast_act[HB_ASSET_IR][s]) hb_ir_prepare((struct hb_ir *)b->ast_act[HB_ASSET_IR][s], b->sr);
    void *pi = __atomic_load_n(&b->ast_pend[HB_ASSET_IR][s], __ATOMIC_ACQUIRE);
    if (pi && pi != (void *)&b->ast_unload) hb_ir_prepare((struct hb_ir *)pi, b->sr);
  }
  b->frame = 0;
  hb_board_latch(b);
  hb_board_realize(b, 1);
  b->bypass_g = b->p[HB_P_BYPASS_ALL] > 0.5f ? 1.0f : 0.0f;
  b->in_s = hb_db2lin(b->p[HB_P_INPUT]);
  b->mix_s = b->p[HB_P_MIX];
  b->level_s = hb_db2lin(b->p[HB_P_LEVEL]);
  hb_board_pickup_snap(b);
  return 0;
}
static inline int hb_board_create(hb_board *b, float sr) {
  memset(b, 0, sizeof *b);
  hb_board_init_params(b);
  b->bpm = 120.0f;
  return hb_board_alloc(b, sr);
}
static inline void hb_board_free_assets(hb_board *b) { /* main thread, audio stopped */
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int s = 0; s < HB_NUM_SLOTS; s++) {
      void *v[5] = {b->ast_pend[k][s], b->ast_act[k][s], b->ast_ret[k][s], b->ast_ret2[k][s], k == HB_ASSET_NAM ? b->slot[s].xf_old : NULL};
      for (int i = 0; i < 5; i++) if (v[i] && v[i] != (void *)&b->ast_unload) hb_asset_free(v[i]);
      b->ast_pend[k][s] = b->ast_act[k][s] = b->ast_ret[k][s] = b->ast_ret2[k][s] = NULL;
    }
  for (int s = 0; s < HB_NUM_SLOTS; s++) { b->slot[s].xf_old = NULL; b->slot[s].xf_state = 0; }
}
static inline void hb_board_destroy(hb_board *b) { if (b->block) free(b->block); b->block = NULL; hb_board_free_assets(b); }
static inline hb_board *hb_board_new(float sr) {
  hb_board *b = (hb_board *)calloc(1, sizeof(hb_board));
  if (!b) return NULL;
  if (hb_board_create(b, sr) != 0) { free(b); return NULL; }
  return b;
}
static inline void hb_board_free(hb_board *b) { if (b) { hb_board_destroy(b); free(b); } }

/* ---------------- processing (audio thread) ---------------- */
/* control tick: latch params, drive pending swaps/reorders, advance knob smoothers by one grid step */
static inline void hb_board_control_tick(hb_board *b) {
  hb_board_latch(b);
  hb_board_realize(b, 0);
  float pw = b->smooth_pow[HB_SUBBLOCK];
  /* expression pedal (CC#11): one smoother per board, then it drives each mapped knob's target */
  float ex = b->expr;
  if (!(ex >= 0.0f)) b->expr_s = -1.0f;
  else if (b->expr_s < 0.0f) b->expr_s = ex;
  else { float v = ex + (b->expr_s - ex) * pw; b->expr_s = fabsf(v - ex) < 1e-5f ? ex : v; }
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    hb_slot *sl = &b->slot[s];
    if (sl->swap_dir >= 0) memcpy(sl->P, &b->pc[hb_slot_pid(s, 0)], sizeof sl->P); /* frozen while fading out */
    if (sl->type <= 0) continue;
    const float *P = sl->P;
    int kx = b->expr_s >= 0.0f ? hb_pedal_expr_knob(sl->type) : -1;
    for (int k = 0; k < HB_NUM_KNOBS; k++) {
      float t = k == kx ? b->expr_s : P[HB_SP_K1 + k];
      if (sl->ks[k] != t) { float v = t + (sl->ks[k] - t) * pw; if (fabsf(v - t) < 1e-5f) v = t; sl->ks[k] = v; sl->dirty = 1; }
    }
    { float t = P[HB_SP_TONE]; if (sl->tone_s != t) { float v = t + (sl->tone_s - t) * pw; sl->tone_s = fabsf(v - t) < 1e-5f ? t : v; } }
    int h = (int)((b->hold_c >> s) & 1u);
    if (h != sl->hold_prev) { sl->hold_prev = h; sl->dirty = 1; }
  }
}

static inline void hb_slot_process(hb_board *b, int s, float *bl, float *br, int n, int tick) {
  hb_slot *sl = &b->slot[s];
  const hb_pedal_def *d = hb_pedal_get(sl->type);
  if (!d) { b->tel.slot_active[s] = 0.0f; b->tel.slot_level[s] *= 0.9f; return; }
  const float *P = sl->P;
  float tgt = (float)hb_slot_target_engaged(b, s);
  float fs = b->fade_step;
  int trails = P[HB_SP_TRAILS] > 0.5f;

  /* precompute per-sample ramps */
  float ga[HB_SUBBLOCK], gs[HB_SUBBLOCK];
  float a = sl->act, w = sl->swap_g;
  for (int i = 0; i < n; i++) {
    a = tgt > a ? (a + fs > tgt ? tgt : a + fs) : (a - fs < tgt ? tgt : a - fs);
    if (sl->swap_dir < 0) { w -= fs; if (w <= 0.0f) { w = 0.0f; } }
    else if (sl->swap_dir > 0) { w += fs; if (w >= 1.0f) { w = 1.0f; sl->swap_dir = 0; } }
    ga[i] = a; gs[i] = w;
  }
  int all_off = (sl->act <= 0.0f && a <= 0.0f) || (sl->swap_g <= 0.0f && w <= 0.0f);
  sl->act = a; sl->swap_g = w;
  b->tel.slot_active[s] = a * w;

  if (all_off && !d->keep_running && (!d->additive || sl->sleeping)) {
    if (!d->additive) sl->sleeping = 1; /* skipped while bypassed: costs zero CPU */
    b->tel.slot_level[s] *= 0.9f;
    return;
  }
  if (!d->additive && sl->sleeping) {  /* waking from bypass: start from clean history */
    d->init(sl->mem, b->slot_cap, b->sr);
    sl->sleeping = 0; sl->dirty = 1;
  }

  hb_pctx c;
  c.sr = b->sr; c.isr = b->isr;
  for (int k = 0; k < HB_NUM_KNOBS; k++) c.k[k] = sl->ks[k];
  c.engine = sl->engine;
  c.voltage = P[HB_SP_VOLTAGE];
  c.spread = P[HB_SP_SPREAD];
  c.subdiv = (int)(P[HB_SP_SUBDIV] + 0.5f);
  c.bpm = b->bpm;
  c.os = sl->os;
  c.hold = sl->hold_prev;
  c.loop_cmd = 0;
  if (tick) { c.loop_cmd = sl->loop_cmd; sl->loop_cmd = 0; }
  c.dirty = sl->dirty != 0;
  c.looper = (b->looper.owner == s) ? &b->looper : NULL;
  c.tone = d->amp ? sl->tone_s : 0.0f; /* amps: tone_trim = Mic Blend (no board tilt) */
  c.nam = (struct hb_nam_model *)(sl->xf_state ? sl->xf_old : b->ast_act[HB_ASSET_NAM][s]);
  c.ir = d->amp ? (const struct hb_ir *)b->ast_act[HB_ASSET_IR][s] : NULL;
  c.expr = b->expr_s;
  c.nam_next = NULL; c.xf = NULL;
  float xg[HB_SUBBLOCK];
  int xf_done = 0;
  if (sl->xf_state) { /* warm .nam swap: per-sample weights (exact on the sample grid for any host block split) */
    int warm_n = (int)(HB_NAM_WARM_MS * 0.001f * b->sr);
    for (int i = 0; i < n; i++) {
      if (sl->xf_state == 1) { if (++sl->xf_n >= warm_n) sl->xf_state = 2; }
      else { sl->xf_g += fs; if (sl->xf_g >= 1.0f) { sl->xf_g = 1.0f; xf_done = 1; } }
      xg[i] = sl->xf_state == 2 ? sl->xf_g : 0.0f;
    }
    c.nam_next = (struct hb_nam_model *)b->ast_act[HB_ASSET_NAM][s]; c.xf = xg;
  }
  sl->dirty = 0;

  float wl[HB_SUBBLOCK], wr[HB_SUBBLOCK];
  if (d->additive) for (int i = 0; i < n; i++) { float sd = ga[i] * gs[i]; wl[i] = bl[i] * sd; wr[i] = br[i] * sd; }
  else { memcpy(wl, bl, (size_t)n * sizeof(float)); memcpy(wr, br, (size_t)n * sizeof(float)); }
  d->process(sl->mem, &c, wl, wr, n);
  if (xf_done) hb_xf_finish(b, s); /* the incoming engine is at full weight: promote it (it keeps its warm state) */

  /* NaN/Inf guard: re-init the pedal and pass dry for this chunk */
  float chk = 0.0f;
  for (int i = 0; i < n; i++) chk += wl[i] + wr[i];
  if (!isfinite(chk)) { hb_slot_realize(b, s); b->tel.slot_level[s] = 0.0f; return; }

  /* Mod Shop: tone tilt + trim on the effect path (trim smoothed per sample) */
  float a_s = b->smooth_a;
  float trim_t = hb_db2lin(P[HB_SP_TRIM]), mix_t = P[HB_SP_MIX];
  float tone = d->amp ? 0.0f : sl->tone_s;
  int do_tone = fabsf(tone) > 1e-4f;
  float gl = do_tone ? hb_db2lin(-6.0f * tone) : 1.0f, gh = do_tone ? hb_db2lin(6.0f * tone) : 1.0f;
  if (do_tone || trim_t != 1.0f || sl->trim_s != 1.0f) {
    for (int i = 0; i < n; i++) {
      float tr = sl->trim_s + a_s * (trim_t - sl->trim_s);
      sl->trim_s = fabsf(trim_t - tr) < 1e-7f ? trim_t : tr;
      if (do_tone) {
        float l = hb_op_lp(&sl->tilt[0], wl[i]), r = hb_op_lp(&sl->tilt[1], wr[i]);
        wl[i] = l * gl + (wl[i] - l) * gh;
        wr[i] = r * gl + (wr[i] - r) * gh;
      }
      wl[i] *= sl->trim_s; wr[i] *= sl->trim_s;
    }
  }

  float peak = 0.0f;
#define HB_MIX_STEP() do { float mv = sl->mix_s + a_s * (mix_t - sl->mix_s); sl->mix_s = fabsf(mix_t - mv) < 1e-7f ? mix_t : mv; } while (0)
  if (d->additive) {
    float wpk = 0.0f;
    for (int i = 0; i < n; i++) {
      HB_MIX_STEP();
      float gate = gs[i] * (trails ? 1.0f : ga[i]) * sl->mix_s;
      float awl = fabsf(wl[i]), awr = fabsf(wr[i]);
      if (awl > wpk) wpk = awl;
      if (awr > wpk) wpk = awr;
      bl[i] += wl[i] * gate; br[i] += wr[i] * gate;
      float o = fabsf(bl[i]); if (o > peak) peak = o;
    }
    /* sleep detection: input send closed and the tail has died away */
    if (all_off && wpk < 1e-5f) { sl->quiet += n; if (sl->quiet > (int)(0.25f * b->sr)) sl->sleeping = 1; }
    else { sl->quiet = 0; sl->sleeping = 0; }
  } else {
    for (int i = 0; i < n; i++) {
      HB_MIX_STEP();
      float e = ga[i] * gs[i] * sl->mix_s;
      bl[i] += (wl[i] - bl[i]) * e;
      br[i] += (wr[i] - br[i]) * e;
      float o = fabsf(bl[i]); if (o > peak) peak = o;
    }
  }
#undef HB_MIX_STEP
  b->tel.slot_level[s] = peak > b->tel.slot_level[s] ? peak : b->tel.slot_level[s] * 0.97f;
}

#define HB_IN_LIMIT 64.0f
static inline float hb_in_sanitize(float x) {
  if (!isfinite(x)) return 0.0f;
  return x > HB_IN_LIMIT ? HB_IN_LIMIT : (x < -HB_IN_LIMIT ? -HB_IN_LIMIT : x);
}
static inline void hb_board_chunk(hb_board *b, const float *inL, const float *inR, float *outL, float *outR, int n, int tick) {
  if (tick) hb_board_control_tick(b);
  float dl[HB_SUBBLOCK], dr[HB_SUBBLOCK], al[HB_SUBBLOCK], ar[HB_SUBBLOCK];
  float t_in = hb_db2lin(b->pc[HB_P_INPUT]), t_mix = b->pc[HB_P_MIX], t_lvl = hb_db2lin(b->pc[HB_P_LEVEL]);
  float sa = b->smooth_a;
  float ipk[2] = {0, 0}, isq[2] = {0, 0};
  for (int i = 0; i < n; i++) {
    b->in_s += sa * (t_in - b->in_s);
    /* A NaN / Inf from the host must not reach the pickup filters, pedal delay lines, looper or meters:
     * one bad sample used to leave the whole board outputting NaN until reset(), and a huge finite spike
     * (1e30) kept recirculating through delays/looper at ~1e26. Non-finite -> 0, anything past +36 dBFS
     * (HB_IN_LIMIT) is held there; real audio never gets close, so the empty board / Bypass All stay bit-exact. */
    float xl = hb_in_sanitize(inL[i]), xr = hb_in_sanitize(inR[i]);
    dl[i] = xl * b->in_s; dr[i] = xr * b->in_s;
    float al_ = fabsf(dl[i]), ar_ = fabsf(dr[i]);
    if (al_ > ipk[0]) ipk[0] = al_;
    if (ar_ > ipk[1]) ipk[1] = ar_;
    isq[0] += dl[i] * dl[i]; isq[1] += dr[i] * dr[i];
    /* tuner feed: decimated mono */
    b->tuner_acc += 0.5f * (dl[i] + dr[i]);
    if (++b->tuner_cnt >= b->tuner_dec) {
      uint32_t w = b->tel.tuner_w;
      b->tel.tuner_ring[w & (HB_TUNER_RING - 1)] = b->tuner_acc / (float)b->tuner_dec;
      __atomic_store_n(&b->tel.tuner_w, w + 1u, __ATOMIC_RELEASE);
      b->tuner_acc = 0.0f; b->tuner_cnt = 0;
    }
  }
  memcpy(al, dl, (size_t)n * sizeof(float)); memcpy(ar, dr, (size_t)n * sizeof(float));
  hb_board_pickup_run(b, al, ar, n);
  if (b->flow == 0) {
    for (int pos = 0; pos < HB_NUM_SLOTS; pos++) hb_slot_process(b, b->order[pos], al, ar, n, tick);
  } else {
    float bl2[HB_SUBBLOCK], br2[HB_SUBBLOCK];
    memcpy(bl2, al, (size_t)n * sizeof(float)); memcpy(br2, ar, (size_t)n * sizeof(float));
    for (int pos = 0; pos < HB_ROW_SLOTS; pos++) hb_slot_process(b, b->order[pos], al, ar, n, tick);
    for (int pos = HB_ROW_SLOTS; pos < HB_NUM_SLOTS; pos++) hb_slot_process(b, b->order[pos], bl2, br2, n, tick);
    for (int i = 0; i < n; i++) { al[i] = 0.5f * (al[i] + bl2[i]); ar[i] = 0.5f * (ar[i] + br2[i]); }
  }
  float fs = b->fade_step;
  float byp_t = b->pc[HB_P_BYPASS_ALL] > 0.5f ? 1.0f : 0.0f;
  float tm_t = b->tmute_c ? 1.0f : 0.0f;
  float opk[2] = {0, 0}, osq[2] = {0, 0};
  for (int i = 0; i < n; i++) {
    if (b->board_dir < 0) { b->board_g -= fs; if (b->board_g < 0.0f) b->board_g = 0.0f; }
    else if (b->board_dir > 0) { b->board_g += fs; if (b->board_g >= 1.0f) { b->board_g = 1.0f; b->board_dir = 0; } }
    if (b->bypass_g < byp_t) { b->bypass_g += fs; if (b->bypass_g > byp_t) b->bypass_g = byp_t; }
    else if (b->bypass_g > byp_t) { b->bypass_g -= fs; if (b->bypass_g < byp_t) b->bypass_g = byp_t; }
    b->mix_s += sa * (t_mix - b->mix_s);
    b->level_s += sa * (t_lvl - b->level_s);
    float g = b->board_g * (1.0f - b->bypass_g) * b->mix_s;
    float yl = (dl[i] + (al[i] - dl[i]) * g) * b->level_s;
    float yr = (dr[i] + (ar[i] - dr[i]) * g) * b->level_s;
    if (b->tmute_m != tm_t || tm_t > 0.0f) { /* tuner mute: 5 ms linear ramp; the tuner feed above stays on the input */
      if (b->tmute_m < tm_t) { b->tmute_m += fs; if (b->tmute_m > tm_t) b->tmute_m = tm_t; }
      else if (b->tmute_m > tm_t) { b->tmute_m -= fs; if (b->tmute_m < tm_t) b->tmute_m = tm_t; }
      float og = 1.0f - b->tmute_m;
      yl *= og; yr *= og;
    }
    outL[i] = yl; outR[i] = yr;
    float a0 = fabsf(yl), a1 = fabsf(yr);
    if (a0 > opk[0]) opk[0] = a0;
    if (a1 > opk[1]) opk[1] = a1;
    osq[0] += yl * yl; osq[1] += yr * yr;
  }
  float pk_decay = expf(-(float)n / (0.3f * b->sr));
  float rms_a = 1.0f - expf(-(float)n / (0.1f * b->sr));
  for (int c = 0; c < 2; c++) {
    b->tel.in_peak[c] = ipk[c] > b->tel.in_peak[c] * pk_decay ? ipk[c] : b->tel.in_peak[c] * pk_decay;
    b->tel.out_peak[c] = opk[c] > b->tel.out_peak[c] * pk_decay ? opk[c] : b->tel.out_peak[c] * pk_decay;
    b->tel.in_rms[c] += rms_a * (sqrtf(isq[c] / (float)n) - b->tel.in_rms[c]);
    b->tel.out_rms[c] += rms_a * (sqrtf(osq[c] / (float)n) - b->tel.out_rms[c]);
  }
}

/* Main audio entry. In-place safe (in and out may alias). */
static inline void hb_board_process(hb_board *b, const float *inL, const float *inR, float *outL, float *outR, uint32_t nframes) {
  if (!b->block) { if (outL != inL) memcpy(outL, inL, nframes * sizeof(float)); if (outR != inR) memcpy(outR, inR, nframes * sizeof(float)); return; }
  hb_fpstate fp = hb_ftz_begin();
  uint32_t pos = 0;
  float tl[HB_SUBBLOCK], tr[HB_SUBBLOCK];
  while (pos < nframes) {
    /* chunks never cross the absolute HB_SUBBLOCK grid -> identical control timing for any host split */
    int phase = (int)(b->frame % HB_SUBBLOCK);
    int room = HB_SUBBLOCK - phase;
    int n = (int)((nframes - pos) > (uint32_t)room ? (uint32_t)room : (nframes - pos));
    memcpy(tl, inL + pos, (size_t)n * sizeof(float));
    memcpy(tr, inR + pos, (size_t)n * sizeof(float));
    hb_board_chunk(b, tl, tr, outL + pos, outR + pos, n, phase == 0);
    b->frame += (uint64_t)n;
    pos += (uint32_t)n;
  }
  /* looper telemetry */
  b->tel.expr = b->expr_s;
  b->tel.loop_state = b->looper.state;
  b->tel.loop_owner = b->looper.owner;
  b->tel.loop_len_s = (float)b->looper.len * b->isr;
  b->tel.loop_pos = b->looper.len > 0 ? (float)(b->looper.pos / (double)b->looper.len) : (b->looper.state == HB_LOOP_REC ? (float)(b->looper.pos / (double)(b->looper.cap > 0 ? b->looper.cap : 1)) : 0.0f);
  hb_ftz_end(fp);
}

/* ---------------- convenience / test API (call between process() calls on one thread) ---------------- */
static inline int  hb_board_latency_samples(const hb_board *b) { (void)b; return 0; } /* 0 in Live AND HQ (min-phase IIR OS) */
static inline void hb_board_set_tempo(hb_board *b, float bpm) { if (isfinite(bpm) && bpm > 20.0f && bpm < 999.0f) b->bpm = bpm; }
static inline void hb_board_set_quality(hb_board *b, int q) { hb_board_set_param(b, HB_P_QUALITY, (float)q); }
static inline void hb_board_set_flow(hb_board *b, int f) { hb_board_set_param(b, HB_P_FLOW, (float)f); }
static inline void hb_board_set_pickup(hb_board *b, int idx) { hb_board_set_param(b, HB_P_PICKUP, (float)hb_clampi(idx, 0, HB_NUM_PICKUPS - 1)); }
static inline int  hb_board_pickup(const hb_board *b) { return hb_clampi((int)(b->p[HB_P_PICKUP] + 0.5f), 0, HB_NUM_PICKUPS - 1); }
static inline void hb_board_set_slot_pedal(hb_board *b, int slot, int pedal) {
  hb_board_slot_defaults(b, slot, pedal, NULL, NULL);
  if (slot >= 0 && slot < HB_NUM_SLOTS) { b->solo_mask &= ~(1u << slot); b->hold_mask &= ~(1u << slot); }
}
static inline void hb_board_remove_pedal(hb_board *b, int slot) { hb_board_set_slot_pedal(b, slot, 0); }
static inline void hb_board_set_bypass(hb_board *b, int slot, int on) { if (slot >= 0 && slot < HB_NUM_SLOTS) hb_board_set_param(b, hb_slot_pid(slot, HB_SP_BYPASS), on ? 1.0f : 0.0f); }
static inline void hb_board_set_engine(hb_board *b, int slot, int e) { if (slot >= 0 && slot < HB_NUM_SLOTS) hb_board_set_param(b, hb_slot_pid(slot, HB_SP_ENGINE), (float)e); }
static inline void hb_board_set_knob(hb_board *b, int slot, int k, float v) { if (slot >= 0 && slot < HB_NUM_SLOTS && k >= 0 && k < HB_NUM_KNOBS) hb_board_set_param(b, hb_slot_pid(slot, HB_SP_K1 + k), v); }
static inline void hb_board_set_deep(hb_board *b, int slot, int j, float v) { if (slot >= 0 && slot < HB_NUM_SLOTS && j >= HB_SP_MIX && j < HB_SLOT_NPARAMS) hb_board_set_param(b, hb_slot_pid(slot, j), v); }
static inline void hb_board_set_solo(hb_board *b, int slot, int on) { hb_msg m = {HB_MSG_SOLO, slot, on, 0.0f, 0}; hb_board_handle_msg(b, &m, NULL, NULL); }
static inline void hb_board_set_hold(hb_board *b, int slot, int on) { hb_msg m = {HB_MSG_HOLD, slot, on, 0.0f, 0}; hb_board_handle_msg(b, &m, NULL, NULL); }
/* Expression pedal (any thread, lock-free): v in 0..1 moves the mapped knob of every expression-aware block
 * (Cry Wah Treadle, Whammy Pedal, Leslie Speed, Slow Gear Attack), smoothed on the 32-sample control grid.
 * v < 0 hands the knobs back to their own settings. */
static inline void hb_board_set_expression(hb_board *b, float v) {
  float x = !(v >= 0.0f) ? -1.0f : (v > 1.0f ? 1.0f : v);
  __atomic_store(&b->expr, &x, __ATOMIC_RELAXED);
}
static inline float hb_board_expression(const hb_board *b) { return b->tel.expr; }
/* First active slot (in signal order) holding a block with a Hold/Freeze footswitch, or -1. */
static inline int hb_board_first_holdable(const hb_board *b) {
  uint8_t o[HB_NUM_SLOTS];
  if (!hb_order_unpack(__atomic_load_n(&b->order_desired, __ATOMIC_ACQUIRE), o)) for (int i = 0; i < HB_NUM_SLOTS; i++) o[i] = (uint8_t)i;
  for (int i = 0; i < HB_NUM_SLOTS; i++) {
    int s = o[i], t = hb_desired_type(b, s);
    if (t > 0 && hb_pedal_holdable(t) && b->p[hb_slot_pid(s, HB_SP_BYPASS)] < 0.5f) return s;
  }
  return -1;
}
/* Tuner mute (any thread): output fades to silence over 5 ms; tuner keeps analysing the input. */
static inline void hb_board_set_tuner_mute(hb_board *b, int on) { __atomic_store_n(&b->tuner_mute, on ? 1 : 0, __ATOMIC_RELAXED); }
static inline int  hb_board_tuner_mute(const hb_board *b) { return __atomic_load_n(&b->tuner_mute, __ATOMIC_RELAXED) != 0; }
static inline void hb_board_loop_cmd(hb_board *b, int slot, int cmd) { if (slot >= 0 && slot < HB_NUM_SLOTS) b->slot[slot].loop_cmd = cmd; }
static inline int  hb_board_preset_count(void) { return HB_NUM_BOARD_PRESETS; }
static inline void hb_board_load_preset(hb_board *b, int idx) { hb_board_apply_preset(b, idx, NULL, NULL); }
static inline void hb_board_load_pedal_preset(hb_board *b, int slot, int idx) { hb_board_apply_pedal_preset(b, slot, idx, NULL, NULL); }
static inline int  hb_board_slot_pedal(const hb_board *b, int slot) { return (slot >= 0 && slot < HB_NUM_SLOTS) ? hb_desired_type(b, slot) : 0; }
static inline void hb_board_get_order(const hb_board *b, int *out) {
  uint8_t o[HB_NUM_SLOTS];
  if (!hb_order_unpack(__atomic_load_n(&b->order_desired, __ATOMIC_ACQUIRE), o)) for (int i = 0; i < HB_NUM_SLOTS; i++) o[i] = (uint8_t)i;
  for (int i = 0; i < HB_NUM_SLOTS; i++) out[i] = o[i];
}
static inline int hb_board_set_order(hb_board *b, const int *order) {
  uint8_t o[HB_NUM_SLOTS]; unsigned seen = 0;
  for (int i = 0; i < HB_NUM_SLOTS; i++) {
    if (order[i] < 0 || order[i] >= HB_NUM_SLOTS || (seen & (1u << order[i]))) return 0;
    seen |= 1u << order[i]; o[i] = (uint8_t)order[i];
  }
  __atomic_store_n(&b->order_desired, hb_order_pack(o), __ATOMIC_RELEASE);
  return 1;
}
/* Move the pedal at position `from` to position `to` (0..11; 0-5 = Row 1, 6-11 = Row 2). */
static inline int hb_board_move(hb_board *b, int from, int to) {
  if (from < 0 || from >= HB_NUM_SLOTS || to < 0 || to >= HB_NUM_SLOTS) return 0;
  int o[HB_NUM_SLOTS];
  hb_board_get_order(b, o);
  int v = o[from];
  if (from < to) for (int i = from; i < to; i++) o[i] = o[i + 1];
  else for (int i = from; i > to; i--) o[i] = o[i - 1];
  o[to] = v;
  return hb_board_set_order(b, o);
}
/* Build an order from UI rows (slot ids per row, <= 6 each). Unlisted slots fill the remaining
 * positions of each row (empty slots first). Returns 1 on success. */
static inline int hb_order_from_rows(const int *row0, int n0, const int *row1, int n1, const hb_board *b, uint8_t *out) {
  unsigned used = 0;
  if (n0 < 0 || n0 > HB_ROW_SLOTS || n1 < 0 || n1 > HB_ROW_SLOTS) return 0;
  int pos[2] = {0, HB_ROW_SLOTS};
  const int *rows[2] = {row0, row1}; int ns[2] = {n0, n1};
  for (int r = 0; r < 2; r++)
    for (int i = 0; i < ns[r]; i++) {
      int s = rows[r][i];
      if (s < 0 || s >= HB_NUM_SLOTS || (used & (1u << s))) return 0;
      used |= 1u << s; out[pos[r]++] = (uint8_t)s;
    }
  for (int pass = 0; pass < 2; pass++) /* empties first, then any leftover occupied slots */
    for (int s = 0; s < HB_NUM_SLOTS; s++) {
      if (used & (1u << s)) continue;
      int empty = b ? hb_desired_type(b, s) == 0 : 1;
      if ((pass == 0) != (empty != 0)) continue;
      int r = pos[0] < HB_ROW_SLOTS ? 0 : 1;
      if (pos[r] >= (r ? HB_NUM_SLOTS : HB_ROW_SLOTS)) return 0;
      used |= 1u << s; out[pos[r]++] = (uint8_t)s;
    }
  return 1;
}
/* Realize all pending changes now and snap every ramp/smoother (tests, offline render). */
static inline void hb_board_settle(hb_board *b) {
  hb_board_latch(b);
  hb_board_realize(b, 1);
  b->bypass_g = b->pc[HB_P_BYPASS_ALL] > 0.5f ? 1.0f : 0.0f;
  b->in_s = hb_db2lin(b->pc[HB_P_INPUT]);
  b->mix_s = b->pc[HB_P_MIX];
  b->level_s = hb_db2lin(b->pc[HB_P_LEVEL]);
  b->tmute_m = b->tmute_c ? 1.0f : 0.0f;
  hb_board_pickup_snap(b);
}
/* Clear all DSP history (re-init every pedal), keep parameters. */
static inline void hb_board_reset(hb_board *b) {
  for (int s = 0; s < HB_NUM_SLOTS; s++) { b->slot[s].type = -1; }
  hb_board_latch(b);
  hb_board_realize(b, 1);
  b->looper.len = 0; b->looper.pos = 0.0; b->looper.state = HB_LOOP_STOP; b->looper.fade = 0.0f;
  hb_pickup_setup(&b->pk, b->pk_type, b->sr);
}
/* ---------------- loaded assets: main-thread API ---------------- */
/* Free assets the audio thread has retired. Call from the main thread (GUI timer, after loads). */
static inline void hb_board_collect_assets(hb_board *b) {
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int s = 0; s < HB_NUM_SLOTS; s++) {
      void **rr[2] = {&b->ast_ret[k][s], &b->ast_ret2[k][s]};
      for (int j = 0; j < 2; j++) {
        if (!__atomic_load_n(rr[j], __ATOMIC_ACQUIRE)) continue;
        void *r = __atomic_exchange_n(rr[j], (void *)NULL, __ATOMIC_ACQ_REL);
        if (r && r != (void *)&b->ast_unload) hb_asset_free(r);
      }
    }
}
static inline void hb_board_publish_asset(hb_board *b, int kind, int slot, void *a) {
  void *old = __atomic_exchange_n(&b->ast_pend[kind][slot], a, __ATOMIC_ACQ_REL);
  if (old && old != (void *)&b->ast_unload) hb_asset_free(old); /* never taken by the audio thread */
  hb_board_collect_assets(b);
}
/* Load a .nam (kind HB_ASSET_NAM) or .wav cab IR (HB_ASSET_IR) into a slot; path NULL/"" unloads.
 * Returns 0 on success. On failure the slot keeps its current asset, unless `remember_missing` (project
 * reload): then the slot is cleared but the path is kept (shown as missing, saved again with the song). */
static inline int hb_board_load_asset(hb_board *b, int slot, int kind, const char *path, int remember_missing, char *err, size_t en) {
  if (err && en) err[0] = 0;
  if (slot < 0 || slot >= HB_NUM_SLOTS || kind < 0 || kind >= HB_NUM_ASSET_KINDS) { hb_asset_set_err(err, en, "bad slot"); return -1; }
  if (!path || !path[0]) {
    hb_board_publish_asset(b, kind, slot, (void *)&b->ast_unload);
    b->ast_path[kind][slot][0] = 0; b->ast_name[kind][slot][0] = 0;
    return 0;
  }
  void *a = kind == HB_ASSET_NAM ? (void *)hb_nam_load(path, err, en) : (void *)hb_ir_load(path, b->block ? b->sr : 0.0f, err, en);
  if (!a) {
    if (remember_missing) {
      hb_board_publish_asset(b, kind, slot, (void *)&b->ast_unload);
      strncpy(b->ast_path[kind][slot], path, HB_ASSET_PATH - 1); b->ast_path[kind][slot][HB_ASSET_PATH - 1] = 0;
      char nm[HB_ASSET_NAME - 12];
      hb_asset_basename(path, nm, sizeof nm);
      snprintf(b->ast_name[kind][slot], HB_ASSET_NAME, "Missing: %s", nm);
    }
    return -1;
  }
  const char *nm = kind == HB_ASSET_NAM ? ((struct hb_nam_model *)a)->name : ((struct hb_ir *)a)->name;
  strncpy(b->ast_path[kind][slot], path, HB_ASSET_PATH - 1); b->ast_path[kind][slot][HB_ASSET_PATH - 1] = 0;
  strncpy(b->ast_name[kind][slot], nm, HB_ASSET_NAME - 1); b->ast_name[kind][slot][HB_ASSET_NAME - 1] = 0;
  hb_board_publish_asset(b, kind, slot, a);
  return 0;
}
static inline const char *hb_board_asset_path(const hb_board *b, int slot, int kind) {
  return (slot >= 0 && slot < HB_NUM_SLOTS && kind >= 0 && kind < HB_NUM_ASSET_KINDS) ? b->ast_path[kind][slot] : "";
}
static inline const char *hb_board_asset_name(const hb_board *b, int slot, int kind) {
  return (slot >= 0 && slot < HB_NUM_SLOTS && kind >= 0 && kind < HB_NUM_ASSET_KINDS) ? b->ast_name[kind][slot] : "";
}
static inline uint32_t hb_board_tail_samples(const hb_board *b) {
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    const hb_pedal_def *d = hb_pedal_get(b->slot[s].type);
    if (d && d->additive) return (uint32_t)(b->sr * 20.0f);
  }
  return 0;
}

#endif /* HB_BOARD_CORE_H */
