/*
 * HypnoBoard — CLAP plugin entry (wrapped to VST3 & AUv2 'aufx' via clap-wrapper).
 * AUv2: type 'aufx', subtype 'HxPb', manufacturer 'HxMx'. Stereo In -> Stereo Out.
 * Latency: 0 samples in every mode (Live 1x and Studio HQ use zero-lookahead minimum-phase DSP).
 */
#include "../../common/hx_compat.h"
#include <clap/clap.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#ifdef __APPLE__
#include <mach/mach_time.h>
#endif
#include "hb_board_core.h"

typedef struct {
  clap_plugin_t plugin;
  const clap_host_t *host;
  hb_board *board;
  void *gui;
  float sr;
  uint8_t gesture_active[HB_MAX_PARAM_ID];
  const clap_output_events_t *ev_out; /* host output queue for the current process()/flush() (MIDI CC -> param echo) */
  int cc_hold_slot;                   /* slot CC#64 latched, so the release frees the same pedal (-1 = none) */
  int active;                         /* main thread only */
  /* state_load -> audio thread handoff (seqlock: odd = writing) */
  float pending[HB_MAX_PARAM_ID];
  atomic_uint pending_seq, applied_seq;
#ifdef __APPLE__
  double ticks_to_ns;
#endif
} hb_plug;

#ifdef __APPLE__
extern void *hb_gui_create(hb_board *board, const clap_host_t *host);
extern void  hb_gui_destroy(void *ptr);
extern void  hb_gui_get_size(void *ptr, uint32_t *w, uint32_t *h);
extern bool  hb_gui_set_size(void *ptr, uint32_t w, uint32_t h);
extern bool  hb_gui_set_parent(void *ptr, void *nsview_ptr);
extern void  hb_gui_set_visible(void *ptr, bool visible);
#endif

static const char *hb_features[] = {
  CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
  CLAP_PLUGIN_FEATURE_MULTI_EFFECTS,
  CLAP_PLUGIN_FEATURE_DISTORTION,
  CLAP_PLUGIN_FEATURE_DELAY,
  CLAP_PLUGIN_FEATURE_REVERB,
  CLAP_PLUGIN_FEATURE_STEREO,
  NULL
};

static const clap_plugin_descriptor_t hb_desc = {
  CLAP_VERSION_INIT,
  "org.bradfieldenterprises.hypnoboard",
  "HypnoBoard",
  "HypnoMix",
  "https://hypnomix.org",
  "", "",
  "1.6.0",
  "Zero-latency 12-slot pedalboard: drives, modulation, delays, reverbs, looper and more",
  hb_features
};

/* ---- defaults = factory board preset 0 (what a fresh instance loads) ---- */
static hb_board hb_defaults_board;
static int hb_defaults_ready = 0;
static void hb_fill_defaults(void) {
  if (hb_defaults_ready) return;
  hb_board_init_params(&hb_defaults_board);
  hb_board_apply_preset(&hb_defaults_board, 0, NULL, NULL);
  hb_defaults_ready = 1;
}

/* Value the main thread should report: a loaded state not yet taken by the audio thread wins. */
static float main_param(const hb_plug *h, int id) {
  unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  unsigned got = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
  return want != got ? h->pending[id] : h->board->p[id];
}

/* Audio thread (or main thread while inactive): copy a finished state into the board. */
static void take_pending_state(hb_plug *h) {
  float tmp[HB_MAX_PARAM_ID];
  unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
  if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
  memcpy(tmp, h->pending, sizeof tmp);
  atomic_thread_fence(memory_order_acquire);
  if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return; /* torn: next block */
  for (int i = 0; i < HB_NUM_PARAMS; i++) { int id = hb_param_index_to_id(i); h->board->p[id] = tmp[id]; }
  atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

/* ---- Parameters ---- */
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return HB_NUM_PARAMS; }

static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  int id = hb_param_index_to_id((int)i);
  int slot, j;
  const hb_param_spec *sp = hb_param_spec_for(id, &slot, &j);
  if (!sp) return false;
  memset(info, 0, sizeof *info);
  info->id = (clap_id)id;
  info->flags = (sp->automatable ? CLAP_PARAM_IS_AUTOMATABLE : 0) | (sp->stepped ? CLAP_PARAM_IS_STEPPED : 0);
  if (id == HB_P_BYPASS_ALL) info->flags |= CLAP_PARAM_IS_BYPASS;
  info->min_value = sp->min;
  info->max_value = hb_param_max(id);
  info->default_value = hb_defaults_board.p[id];
  if (slot < 0) {
    snprintf(info->name, sizeof info->name, "%s", sp->name);
    snprintf(info->module, sizeof info->module, "Board");
  } else {
    snprintf(info->name, sizeof info->name, "Slot %d %s", slot + 1, sp->name);
    snprintf(info->module, sizeof info->module, "Slot %d", slot + 1);
  }
  return true;
}

static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (!hb_param_valid((int)id)) return false;
  *v = main_param(h, (int)id);
  return true;
}

static void hb_format(const hb_board *b, int id, double v, char *out, uint32_t n) {
  int slot, j;
  const hb_param_spec *sp = hb_param_spec_for(id, &slot, &j);
  if (!sp) { snprintf(out, n, "%.3f", v); return; }
  /* NaN / Inf / huge values: the double->int conversion below is undefined behaviour outside int range */
  if (!isfinite(v)) v = 0.0;
  else if (v > 1e6) v = 1e6;
  else if (v < -1e6) v = -1e6;
  int iv = (int)floor(v + 0.5);
  if (slot < 0) {
    switch (j) {
      case HB_P_INPUT: case HB_P_LEVEL: snprintf(out, n, "%+.1f dB", v); return;
      case HB_P_MIX: snprintf(out, n, "%.0f%%", v * 100.0); return;
      case HB_P_BYPASS_ALL: snprintf(out, n, "%s", iv ? "Bypassed" : "Active"); return;
      case HB_P_QUALITY: snprintf(out, n, "%s", hb_quality_names[hb_clampi(iv, 0, 2)]); return;
      case HB_P_FLOW: snprintf(out, n, "%s", hb_flow_names[hb_clampi(iv, 0, 1)]); return;
      case HB_P_PICKUP: snprintf(out, n, "%s", hb_pickup_name(hb_clampi(iv, 0, HB_NUM_PICKUPS - 1))); return;
      default: break;
    }
  } else {
    int type = hb_desired_type(b, slot);
    const hb_pedal_def *d = hb_pedal_get(type);
    switch (j) {
      case HB_SP_TYPE: { const hb_pedal_def *t = hb_pedal_get(iv); snprintf(out, n, "%s", t ? t->name : "Empty"); return; }
      case HB_SP_ENGINE: snprintf(out, n, "%s", (d && iv >= 0 && iv < d->nengines) ? d->engine_names[iv] : "-"); return;
      case HB_SP_BYPASS: snprintf(out, n, "%s", iv ? "Bypassed" : "On"); return;
      case HB_SP_TRAILS: snprintf(out, n, "%s", iv ? "On" : "Off"); return;
      case HB_SP_TRIM: snprintf(out, n, "%+.1f dB", v); return;
      case HB_SP_TONE: /* amps: Mic Blend -100 ribbon .. +100 dynamic */
        if (d && d->amp) snprintf(out, n, "Mic Blend %+.0f", v * 100.0);
        else snprintf(out, n, "%+.0f", v * 100.0);
        return;
      case HB_SP_VOLTAGE: snprintf(out, n, "%.1f V", 7.0 + (v < 0.5 ? v * 4.0 : 2.0 + (v - 0.5) * 18.0)); return;
      case HB_SP_SUBDIV: /* amps: Cab Model */
        if (d && d->amp) snprintf(out, n, "%s", hb_cab_names[hb_clampi(iv, 0, HB_NUM_CABS - 1)]);
        else snprintf(out, n, "%s", hb_subdiv_names[hb_clampi(iv, 0, HB_NUM_SUBDIV - 1)]);
        return;
      case HB_SP_OS: snprintf(out, n, "%s", hb_os_names[hb_clampi(iv, 0, 3)]); return;
      default: break;
    }
    if (j >= HB_SP_K1 && j <= HB_SP_K5 && d && j - HB_SP_K1 < d->nknobs) {
      snprintf(out, n, "%s %.0f%%", d->knob_names[j - HB_SP_K1], v * 100.0);
      return;
    }
  }
  snprintf(out, n, "%.0f%%", v * 100.0);
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t n) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (!hb_param_valid((int)id) || !out || n == 0) return false;
  hb_format(h->board, (int)id, v, out, n);
  return true;
}

static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *t, double *v) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  const hb_param_spec *sp = hb_param_spec_for((int)id, NULL, NULL);
  if (!sp || !t || !v) return false;
  if (sp->stepped) {
    char name[128];
    int hi = (int)hb_param_max((int)id);
    for (int k = (int)sp->min; k <= hi; k++) {
      hb_format(h->board, (int)id, (double)k, name, sizeof name);
      if (strcmp(name, t) == 0) { *v = (double)k; return true; }
    }
  }
  /* first numeric token (skips labels such as "Pre-Delay 15%") */
  const char *s = t;
  while (*s) {
    if (*s >= '0' && *s <= '9') break;
    if ((*s == '-' || *s == '+' || *s == '.') && s[1] >= '0' && s[1] <= '9') break;
    if ((*s == '-' || *s == '+') && s[1] == '.' && s[2] >= '0' && s[2] <= '9') break;
    s++;
  }
  char *end = NULL;
  double parsed = strtod(s, &end);
  if (end == s || !isfinite(parsed)) return false;
  int slot, j;
  hb_param_spec_for((int)id, &slot, &j);
  if (slot >= 0 && j == HB_SP_VOLTAGE && strchr(t, 'V')) /* inverse of the 7V / 9V / 18V display curve */
    parsed = parsed <= 9.0 ? (parsed - 7.0) / 4.0 : 0.5 + (parsed - 9.0) / 18.0;
  else if (strchr(t, '%')) parsed /= 100.0;
  else if (slot >= 0 && j == HB_SP_TONE) parsed /= 100.0; /* tilt is displayed as -100..+100 */
  *v = (double)hb_param_clamp((int)id, (float)parsed);
  return true;
}

/* ---- event output helpers ---- */
typedef struct { hb_plug *h; const clap_output_events_t *out; } hb_emit_ctx;

static void emit_gesture(const clap_output_events_t *out, clap_id param_id, uint16_t type) {
  if (!out || !out->try_push) return;
  clap_event_param_gesture_t ev;
  memset(&ev, 0, sizeof ev);
  ev.header.size = sizeof ev;
  ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  ev.header.type = type;
  ev.param_id = param_id;
  out->try_push(out, &ev.header);
}
static void emit_param_value(const clap_output_events_t *out, clap_id param_id, double value) {
  if (!out || !out->try_push) return;
  clap_event_param_value_t ev;
  memset(&ev, 0, sizeof ev);
  ev.header.size = sizeof ev;
  ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  ev.header.type = CLAP_EVENT_PARAM_VALUE;
  ev.param_id = param_id;
  ev.note_id = -1; ev.port_index = -1; ev.channel = -1; ev.key = -1;
  ev.value = value;
  out->try_push(out, &ev.header);
}
static void hb_notify_host(void *ctx, int id, float value) {
  hb_emit_ctx *ec = (hb_emit_ctx *)ctx;
  if (!ec || !ec->out || id < 0 || id >= HB_MAX_PARAM_ID) return;
  int g = ec->h->gesture_active[id];
  if (!g) emit_gesture(ec->out, (clap_id)id, CLAP_EVENT_PARAM_GESTURE_BEGIN);
  emit_param_value(ec->out, (clap_id)id, (double)value);
  if (!g) emit_gesture(ec->out, (clap_id)id, CLAP_EVENT_PARAM_GESTURE_END);
}

/* Drain GUI messages (audio thread inside process, or main/audio thread inside params.flush) */
static void drain_gui(hb_plug *h, const clap_output_events_t *out) {
  hb_emit_ctx ec = {h, out};
  hb_msg m;
  while (hb_spsc_pop(&h->board->q, &m)) {
    if (m.type == HB_MSG_PARAM_BEGIN || m.type == HB_MSG_PARAM_END) {
      if (m.a < 0 || m.a >= HB_MAX_PARAM_ID || !hb_param_valid(m.a)) continue;
      int begin = m.type == HB_MSG_PARAM_BEGIN;
      if (begin != h->gesture_active[m.a]) {
        h->gesture_active[m.a] = (uint8_t)begin;
        emit_gesture(out, (clap_id)m.a, begin ? CLAP_EVENT_PARAM_GESTURE_BEGIN : CLAP_EVENT_PARAM_GESTURE_END);
      }
      continue;
    }
    hb_board_handle_msg(h->board, &m, hb_notify_host, &ec);
  }
}

/* MIDI CC (v1.5.0, audio thread or params.flush; lock-free):
 *   CC#11 Expression -> hb_board_set_expression (Cry Wah Treadle, Whammy Pedal, Leslie Speed, Slow Gear Attack)
 *   CC#64 Sustain    -> Hold/Freeze on the first active hold-capable block (latched slot is released on <64)
 *   CC#7  Volume     -> Master Level, 0..127 over the full -24..+12 dB range, echoed to the host as a param change */
static void apply_midi_cc(hb_plug *h, int cc, int val) {
  hb_board *b = h->board;
  float v = (float)val * (1.0f / 127.0f);
  switch (cc) {
    case 11: hb_board_set_expression(b, v); break;
    case 64:
      if (val >= 64) {
        if (h->cc_hold_slot < 0) {
          int s = hb_board_first_holdable(b);
          if (s >= 0) { hb_board_set_hold(b, s, 1); h->cc_hold_slot = s; }
        }
      } else if (h->cc_hold_slot >= 0) { hb_board_set_hold(b, h->cc_hold_slot, 0); h->cc_hold_slot = -1; }
      break;
    case 120: case 121: case 123:
      /* All Sound Off / Reset All Controllers / All Notes Off (hosts send these on stop or panic):
       * let go of a CC#64-latched Hold, which used to stay frozen if the pedal-up never arrived */
      if (h->cc_hold_slot >= 0) { hb_board_set_hold(b, h->cc_hold_slot, 0); h->cc_hold_slot = -1; }
      if (cc == 121) hb_board_set_expression(b, -1.0f); /* expression back to the front-panel knobs */
      break;
    case 7: {
      float db = -24.0f + 36.0f * v;
      hb_board_set_param(b, HB_P_LEVEL, db);
      if (h->ev_out) emit_param_value(h->ev_out, (clap_id)HB_P_LEVEL, (double)db);
      break;
    }
    default: break;
  }
}

static void apply_event(hb_plug *h, const clap_event_header_t *e) {
  if (!e || e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
  if (e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)e;
    if (isfinite(pv->value)) hb_board_set_param(h->board, (int)pv->param_id, (float)pv->value);
  } else if (e->type == CLAP_EVENT_MIDI) {
    const clap_event_midi_t *me = (const clap_event_midi_t *)e;
    if ((me->data[0] & 0xF0) == 0xB0) apply_midi_cc(h, me->data[1] & 0x7F, me->data[2] & 0x7F);
  }
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  take_pending_state(h);
  h->ev_out = out;
  if (in) for (uint32_t i = 0; i < in->size(in); i++) apply_event(h, in->get(in, i));
  drain_gui(h, out);
  h->ev_out = NULL;
}

static const clap_plugin_params_t ext_params = {
  params_count, params_get_info, params_get_value, params_value_to_text, params_text_to_value, params_flush
};

/* ---- Audio ports: stereo in -> stereo out ---- */
static uint32_t audio_ports_count(const clap_plugin_t *p, bool is_input) { (void)p; (void)is_input; return 1u; }
static bool audio_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p;
  if (i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = 0;
  snprintf(info->name, sizeof info->name, "%s", is_input ? "Guitar In" : "Board Out");
  info->channel_count = 2;
  info->flags = CLAP_AUDIO_PORT_IS_MAIN;
  info->port_type = CLAP_PORT_STEREO;
  info->in_place_pair = 0;
  return true;
}
static const clap_plugin_audio_ports_t ext_audio_ports = {audio_ports_count, audio_ports_get};

/* ---- Note ports: one MIDI input for expression / sustain / volume CCs (no output, no notes played) ---- */
static uint32_t note_ports_count(const clap_plugin_t *p, bool is_input) { (void)p; return is_input ? 1u : 0u; }
static bool note_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_note_port_info_t *info) {
  (void)p;
  if (!is_input || i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = 0;
  info->supported_dialects = CLAP_NOTE_DIALECT_MIDI;
  info->preferred_dialect = CLAP_NOTE_DIALECT_MIDI;
  snprintf(info->name, sizeof info->name, "%s", "MIDI In (Expression / Hold / Volume)");
  return true;
}
static const clap_plugin_note_ports_t ext_note_ports = {note_ports_count, note_ports_get};

/* ---- Latency / tail ---- */
static uint32_t latency_get(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  return (uint32_t)hb_board_latency_samples(h->board);
}
static const clap_plugin_latency_t ext_latency = {latency_get};
static uint32_t tail_get(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  return h->board->block ? hb_board_tail_samples(h->board) : 0u;
}
static const clap_plugin_tail_t ext_tail = {tail_get};

/* ---- State ----
 * HBS1 (little-endian): {magic 'HBS1', version, count} + count x {uint32 id, float value}
 * + uint64 packed order + uint32 solo mask. Unknown ids are skipped, missing ids keep defaults.
 * v1.2.0 appends an optional asset section: {magic 'HBA1', count} + count x {uint8 slot, uint8 kind,
 * uint16 len, len bytes of UTF-8 path} for every slot with a loaded .nam model / .wav cab IR. Files are
 * re-read from disk on load (main thread); a missing file keeps its path and shows "Missing: <name>".
 * Older states have no section and load with every slot's assets cleared. */
#define HB_STATE_MAGIC 0x31534248u /* 'HBS1' */
#define HB_STATE_VERSION 1u
#define HB_ASSET_MAGIC 0x31414248u /* 'HBA1' */

static bool hb_write_all(const clap_ostream_t *s, const void *data, size_t len) {
  const uint8_t *ptr = (const uint8_t *)data;
  while (len > 0) {
    int64_t w = s->write(s, ptr, len);
    if (w <= 0) return false;
    ptr += w; len -= (size_t)w;
  }
  return true;
}
static bool hb_read_all(const clap_istream_t *s, void *data, size_t len) {
  uint8_t *ptr = (uint8_t *)data;
  while (len > 0) {
    int64_t r = s->read(s, ptr, len);
    if (r <= 0) return false;
    ptr += r; len -= (size_t)r;
  }
  return true;
}
static void hb_notify_rescan(hb_plug *h) {
  if (!h->host || !h->host->get_extension) return;
  const clap_host_params_t *hp = (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
  if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES | CLAP_PARAM_RESCAN_TEXT);
}
static bool state_save(const clap_plugin_t *p, const clap_ostream_t *s) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  hb_board *b = h->board;
  uint32_t hdr[3] = {HB_STATE_MAGIC, HB_STATE_VERSION, (uint32_t)HB_NUM_PARAMS};
  if (!hb_write_all(s, hdr, sizeof hdr)) return false;
  for (int i = 0; i < HB_NUM_PARAMS; i++) {
    int id = hb_param_index_to_id(i);
    struct { uint32_t id; float value; } rec = {(uint32_t)id, main_param(h, id)};
    if (!hb_write_all(s, &rec, sizeof rec)) return false;
  }
  uint64_t order = __atomic_load_n(&b->order_desired, __ATOMIC_ACQUIRE);
  uint32_t solo = __atomic_load_n(&b->solo_mask, __ATOMIC_RELAXED);
  if (!hb_write_all(s, &order, sizeof order) || !hb_write_all(s, &solo, sizeof solo)) return false;
  uint32_t ahdr[2] = {HB_ASSET_MAGIC, 0};
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int sl = 0; sl < HB_NUM_SLOTS; sl++) if (b->ast_path[k][sl][0]) ahdr[1]++;
  if (!hb_write_all(s, ahdr, sizeof ahdr)) return false;
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int sl = 0; sl < HB_NUM_SLOTS; sl++) {
      const char *path = b->ast_path[k][sl];
      size_t len = strnlen(path, HB_ASSET_PATH - 1);
      if (!len) continue;
      uint8_t rec[4] = {(uint8_t)sl, (uint8_t)k, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8)};
      if (!hb_write_all(s, rec, sizeof rec) || !hb_write_all(s, path, len)) return false;
    }
  return true;
}
static bool state_load(const clap_plugin_t *p, const clap_istream_t *s) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  hb_board *b = h->board;
  uint32_t hdr[3];
  if (!hb_read_all(s, hdr, sizeof hdr)) return false;
  if (hdr[0] != HB_STATE_MAGIC || hdr[2] > 8192u) return false;
  /* start from an empty board so slots missing from the file are empty, not stale */
  float tmp[HB_MAX_PARAM_ID];
  memset(tmp, 0, sizeof tmp);
  for (int i = 0; i < HB_NUM_PARAMS; i++) { int id = hb_param_index_to_id(i); tmp[id] = hb_param_default(id); }
  for (uint32_t i = 0; i < hdr[2]; i++) {
    struct { uint32_t id; float value; } rec;
    if (!hb_read_all(s, &rec, sizeof rec)) return false;
    if (rec.id < HB_MAX_PARAM_ID && hb_param_valid((int)rec.id) && isfinite(rec.value)) tmp[rec.id] = hb_param_clamp((int)rec.id, rec.value);
  }
  /* Publish through the seqlock: the audio thread copies it at the start of its next block. */
  {
    unsigned seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
    if (seq & 1u) seq++;
    atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
    atomic_thread_fence(memory_order_release);
    memcpy(h->pending, tmp, sizeof tmp);
    atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
    if (!h->active) take_pending_state(h);
  }
  uint64_t order = 0; uint32_t solo = 0;
  uint8_t o[HB_NUM_SLOTS];
  if (hb_read_all(s, &order, sizeof order) && hb_order_unpack(order, o)) __atomic_store_n(&b->order_desired, order, __ATOMIC_RELEASE);
  else __atomic_store_n(&b->order_desired, hb_order_identity(), __ATOMIC_RELEASE);
  int have_solo = hb_read_all(s, &solo, sizeof solo);
  if (have_solo) __atomic_store_n(&b->solo_mask, solo & 0xFFFu, __ATOMIC_RELAXED);
  __atomic_store_n(&b->hold_mask, 0u, __ATOMIC_RELAXED);
  /* loaded models / IRs: reload listed files (main thread), clear every slot not listed */
  char want[HB_NUM_ASSET_KINDS][HB_NUM_SLOTS][HB_ASSET_PATH];
  memset(want, 0, sizeof want);
  uint32_t ahdr[2];
  if (have_solo && hb_read_all(s, ahdr, sizeof ahdr) && ahdr[0] == HB_ASSET_MAGIC && ahdr[1] <= (uint32_t)(HB_NUM_ASSET_KINDS * HB_NUM_SLOTS)) {
    for (uint32_t i = 0; i < ahdr[1]; i++) {
      uint8_t rec[4];
      if (!hb_read_all(s, rec, sizeof rec)) break;
      size_t len = (size_t)rec[2] | ((size_t)rec[3] << 8);
      if (len == 0 || len >= HB_ASSET_PATH) break;
      char path[HB_ASSET_PATH];
      if (!hb_read_all(s, path, len)) break;
      path[len] = 0;
      if (rec[0] < HB_NUM_SLOTS && rec[1] < HB_NUM_ASSET_KINDS) memcpy(want[rec[1]][rec[0]], path, len + 1);
    }
  }
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int sl = 0; sl < HB_NUM_SLOTS; sl++) {
      if (!want[k][sl][0] && !b->ast_path[k][sl][0]) continue;
      char err[160];
      hb_board_load_asset(b, sl, k, want[k][sl], 1, err, sizeof err);
    }
  hb_notify_rescan(h);
  return true;
}
static const clap_plugin_state_t ext_state = {state_save, state_load};

/* ---- GUI ---- */
#ifdef __APPLE__
static bool gui_is_api_supported(const clap_plugin_t *p, const char *api, bool is_floating) {
  (void)p;
  return !is_floating && api && strcmp(api, CLAP_WINDOW_API_COCOA) == 0;
}
static bool gui_get_preferred_api(const clap_plugin_t *p, const char **api, bool *is_floating) {
  (void)p; *api = CLAP_WINDOW_API_COCOA; *is_floating = false; return true;
}
static bool gui_create(const clap_plugin_t *p, const char *api, bool is_floating) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (!gui_is_api_supported(p, api, is_floating)) return false;
  if (h->gui) return true;
  h->gui = hb_gui_create(h->board, h->host);
  return h->gui != NULL;
}
static void gui_destroy(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (h->gui) { hb_gui_destroy(h->gui); h->gui = NULL; }
}
static bool gui_set_scale(const clap_plugin_t *p, double scale) { (void)p; (void)scale; return false; }
static bool gui_get_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  hb_plug *pl = (hb_plug *)p->plugin_data;
  if (!pl->gui) { *w = 1240; *h = 460; return true; }
  hb_gui_get_size(pl->gui, w, h);
  return true;
}
static bool gui_can_resize(const clap_plugin_t *p) { (void)p; return true; }
static bool gui_get_resize_hints(const clap_plugin_t *p, clap_gui_resize_hints_t *hints) {
  (void)p;
  memset(hints, 0, sizeof *hints);
  hints->can_resize_horizontally = true;
  hints->can_resize_vertically = true;
  return true;
}
static bool gui_adjust_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  (void)p;
  if (*w < 960) *w = 960;
  if (*h < 380) *h = 380;
  if (*w > 3840) *w = 3840;
  if (*h > 2160) *h = 2160;
  return true;
}
static bool gui_set_size(const clap_plugin_t *p, uint32_t w, uint32_t h) {
  hb_plug *pl = (hb_plug *)p->plugin_data;
  return pl->gui ? hb_gui_set_size(pl->gui, w, h) : false;
}
static bool gui_set_parent(const clap_plugin_t *p, const clap_window_t *win) {
  hb_plug *pl = (hb_plug *)p->plugin_data;
  return (pl->gui && win) ? hb_gui_set_parent(pl->gui, win->cocoa) : false;
}
static bool gui_set_transient(const clap_plugin_t *p, const clap_window_t *win) { (void)p; (void)win; return false; }
static void gui_suggest_title(const clap_plugin_t *p, const char *title) { (void)p; (void)title; }
static bool gui_show(const clap_plugin_t *p) {
  hb_plug *pl = (hb_plug *)p->plugin_data;
  if (pl->gui) hb_gui_set_visible(pl->gui, true);
  return true;
}
static bool gui_hide(const clap_plugin_t *p) {
  hb_plug *pl = (hb_plug *)p->plugin_data;
  if (pl->gui) hb_gui_set_visible(pl->gui, false);
  return true;
}
static const clap_plugin_gui_t ext_gui = {
  gui_is_api_supported, gui_get_preferred_api, gui_create, gui_destroy,
  gui_set_scale, gui_get_size, gui_can_resize, gui_get_resize_hints,
  gui_adjust_size, gui_set_size, gui_set_parent, gui_set_transient,
  gui_suggest_title, gui_show, gui_hide
};
#endif

/* ---- Lifecycle & process ---- */
static bool plug_init(const clap_plugin_t *p) { (void)p; return true; }
static void plug_destroy(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
#ifdef __APPLE__
  if (h->gui) hb_gui_destroy(h->gui);
#endif
  hb_board_free(h->board);
  free(h);
}
static bool plug_activate(const clap_plugin_t *p, double sr, uint32_t min_f, uint32_t max_f) {
  (void)min_f; (void)max_f;
  hb_plug *h = (hb_plug *)p->plugin_data;
  bool ok = hb_board_alloc(h->board, (float)sr) == 0; /* main thread: the only allocation point */
  h->sr = h->board->sr; /* the rate the board actually runs at (a bad host rate falls back to 48 kHz) */
  if (ok) h->active = 1;
  return ok;
}
static void plug_deactivate(const clap_plugin_t *p) { ((hb_plug *)p->plugin_data)->active = 0; }
static bool plug_start_processing(const clap_plugin_t *p) { (void)p; return true; }
static void plug_stop_processing(const clap_plugin_t *p) { (void)p; }
static void plug_reset(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (h->board->block) hb_board_reset(h->board);
}

static clap_process_status plug_process(const clap_plugin_t *p, const clap_process_t *proc) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  hb_board *b = h->board;
#ifdef __APPLE__
  uint64_t t0 = mach_absolute_time();
#endif
  take_pending_state(h);
  drain_gui(h, proc->out_events);
  h->ev_out = proc->out_events;
  if (proc->transport && (proc->transport->flags & CLAP_TRANSPORT_HAS_TEMPO)) hb_board_set_tempo(b, (float)proc->transport->tempo);

  uint32_t nframes = proc->frames_count;
  if (nframes == 0 || proc->audio_inputs_count == 0 || proc->audio_outputs_count == 0 ||
      !proc->audio_inputs[0].data32 || !proc->audio_outputs[0].data32 ||
      !proc->audio_inputs[0].data32[0] || !proc->audio_outputs[0].data32[0]) {
    /* nothing to process: silence whatever output exists instead of leaving the host's buffer contents */
    if (proc->audio_outputs_count > 0 && proc->audio_outputs[0].data32)
      for (uint32_t c = 0; c < proc->audio_outputs[0].channel_count; c++)
        if (proc->audio_outputs[0].data32[c]) memset(proc->audio_outputs[0].data32[c], 0, nframes * sizeof(float));
    uint32_t nev = proc->in_events ? proc->in_events->size(proc->in_events) : 0u;
    for (uint32_t i = 0; i < nev; i++) apply_event(h, proc->in_events->get(proc->in_events, i));
    return CLAP_PROCESS_CONTINUE;
  }
  const float *in_l = proc->audio_inputs[0].data32[0];
  const float *in_r = (proc->audio_inputs[0].channel_count > 1 && proc->audio_inputs[0].data32[1]) ? proc->audio_inputs[0].data32[1] : in_l;
  float *out_l = proc->audio_outputs[0].data32[0];
  float *out_r = (proc->audio_outputs[0].channel_count > 1 && proc->audio_outputs[0].data32[1]) ? proc->audio_outputs[0].data32[1] : NULL;
  float scratch_r[HB_SUBBLOCK];

  /* sample-accurate parameter events */
  uint32_t nev = proc->in_events ? proc->in_events->size(proc->in_events) : 0u;
  uint32_t ev_i = 0, pos = 0;
  while (pos < nframes) {
    while (ev_i < nev) {
      const clap_event_header_t *e = proc->in_events->get(proc->in_events, ev_i);
      if (!e || e->time <= pos) { apply_event(h, e); ev_i++; } else break;
    }
    uint32_t next_t = nframes;
    if (ev_i < nev) {
      uint32_t et = proc->in_events->get(proc->in_events, ev_i)->time;
      if (et < next_t) next_t = et;
    }
    while (pos < next_t) {
      uint32_t n = next_t - pos;
      if (!out_r && n > HB_SUBBLOCK) n = HB_SUBBLOCK; /* mono out: render R into scratch */
      hb_board_process(b, in_l + pos, in_r + pos, out_l + pos, out_r ? out_r + pos : scratch_r, n);
      if (!out_r) for (uint32_t i = 0; i < n; i++) out_l[pos + i] = 0.5f * (out_l[pos + i] + scratch_r[i]);
      pos += n;
    }
  }
  while (ev_i < nev) apply_event(h, proc->in_events->get(proc->in_events, ev_i++));
  for (uint32_t c = 2; c < proc->audio_outputs[0].channel_count; c++) if (proc->audio_outputs[0].data32[c]) memset(proc->audio_outputs[0].data32[c], 0, nframes * sizeof(float));

#ifdef __APPLE__
  double ns = (double)(mach_absolute_time() - t0) * h->ticks_to_ns;
  double budget = (double)nframes / (double)(b->sr > 0.0f ? b->sr : 48000.0f) * 1e9;
  float load = (float)(ns / budget * 100.0);
  b->tel.cpu += 0.05f * (load - b->tel.cpu);
#endif
  return CLAP_PROCESS_CONTINUE;
}

static const void *plug_get_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (strcmp(id, CLAP_EXT_PARAMS) == 0)      return &ext_params;
  if (strcmp(id, CLAP_EXT_AUDIO_PORTS) == 0) return &ext_audio_ports;
  if (strcmp(id, CLAP_EXT_NOTE_PORTS) == 0)  return &ext_note_ports;
  if (strcmp(id, CLAP_EXT_LATENCY) == 0)     return &ext_latency;
  if (strcmp(id, CLAP_EXT_TAIL) == 0)        return &ext_tail;
  if (strcmp(id, CLAP_EXT_STATE) == 0)       return &ext_state;
#ifdef __APPLE__
  if (strcmp(id, CLAP_EXT_GUI) == 0)         return &ext_gui;
#endif
  return NULL;
}
static void plug_on_main_thread(const clap_plugin_t *p) { /* free models / IRs the audio thread retired */
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (h && h->board) hb_board_collect_assets(h->board);
}

static uint32_t fac_count(const clap_plugin_factory_t *f) { (void)f; return 1u; }
static const clap_plugin_descriptor_t *fac_desc(const clap_plugin_factory_t *f, uint32_t i) {
  (void)f; return i == 0 ? &hb_desc : NULL;
}
static const clap_plugin_t *fac_create(const clap_plugin_factory_t *f, const clap_host_t *host, const char *id) {
  (void)f;
  if (!id || strcmp(id, hb_desc.id) != 0) return NULL;
  hb_fill_defaults();
  hb_plug *h = (hb_plug *)calloc(1, sizeof(hb_plug));
  if (!h) return NULL;
  h->board = (hb_board *)calloc(1, sizeof(hb_board));
  if (!h->board) { free(h); return NULL; }
  /* params only; DSP arenas are allocated in activate() at the host sample rate */
  hb_board_init_params(h->board);
  h->board->bpm = 120.0f;
  h->cc_hold_slot = -1;
  memcpy(h->board->p, hb_defaults_board.p, sizeof h->board->p);
  memcpy(h->pending, h->board->p, sizeof h->pending);
  atomic_init(&h->pending_seq, 0u);
  atomic_init(&h->applied_seq, 0u);
  h->board->order_desired = hb_order_identity();
#ifdef __APPLE__
  mach_timebase_info_data_t tb;
  mach_timebase_info(&tb);
  h->ticks_to_ns = (double)tb.numer / (double)tb.denom;
#endif
  h->host = host;
  h->plugin.desc = &hb_desc;
  h->plugin.plugin_data = h;
  h->plugin.init = plug_init;
  h->plugin.destroy = plug_destroy;
  h->plugin.activate = plug_activate;
  h->plugin.deactivate = plug_deactivate;
  h->plugin.start_processing = plug_start_processing;
  h->plugin.stop_processing = plug_stop_processing;
  h->plugin.reset = plug_reset;
  h->plugin.process = plug_process;
  h->plugin.get_extension = plug_get_ext;
  h->plugin.on_main_thread = plug_on_main_thread;
  return &h->plugin;
}

static const clap_plugin_factory_t hb_factory = { fac_count, fac_desc, fac_create };

static bool entry_init(const char *path) { (void)path; hb_fill_defaults(); return true; }
static void entry_deinit(void) {}
static const void *entry_get_factory(const char *id) {
  return (id && strcmp(id, CLAP_PLUGIN_FACTORY_ID) == 0) ? &hb_factory : NULL;
}

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
  CLAP_VERSION_INIT, entry_init, entry_deinit, entry_get_factory
};
