/*
 * HypnoHarmony — CLAP Plugin Entry (wrapped to VST3 & AUv2 via clap-wrapper).
 * The AUv2 build registers as a plain effect (type 'aufx', subtype 'HxHm', maker 'HxMx').
 * Hosts generally do not send MIDI to an 'aufx'. Some Audio Unit hosts load only Audio Units and
 * route MIDI only to 'aumf' (MIDI-controlled effect) units, so the MIDI Chord and Vocoder MIDI
 * modes are unavailable there until an 'aumf' build exists; they work in CLAP/VST3 hosts.
 * Auto Sidechain and Scale Smart work everywhere.
 * Audio Ports: Main Stereo In + Sidechain Stereo In -> Main Stereo Out.
 * Note Ports:  MIDI / CLAP Note In (for MIDI Chord Follow & Vocoder Live MIDI Mode).
 */
#include "../../common/hx_compat.h"
#include <clap/clap.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "hh_core.h"

typedef struct {
  clap_plugin_t plugin;
  const clap_host_t *host;
  hh_dsp *dsp;
  void *gui;
  uint8_t gesture_active[HH_NUM_PARAMS];
  const clap_host_tail_t *host_tail;
  int active;                        /* main thread only */
  float last_tail_s;                 /* audio thread only */
  /* state_load -> audio thread handoff (seqlock: odd = writing) */
  float pending[HH_NUM_PARAMS];
  atomic_uint pending_seq, applied_seq;
} hh_plug;

/* Value the main thread should report: a loaded state not yet taken by the audio thread wins. */
static float main_param(const hh_plug *h, uint32_t id) {
  unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  unsigned got = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
  return want != got ? h->pending[id] : h->dsp->p[id];
}

/* Audio thread (or main thread while inactive): copy a finished state into the DSP. */
static void take_pending_state(hh_plug *h) {
  float tmp[HH_NUM_PARAMS];
  unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
  if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
  memcpy(tmp, h->pending, sizeof tmp);
  atomic_thread_fence(memory_order_acquire);
  if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return; /* torn: next block */
  memcpy(h->dsp->p, tmp, sizeof tmp);
  atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

/* Main thread: hand a complete parameter set to the audio thread without locks. */
static void publish_state(hh_plug *h, const float *np) {
  unsigned seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  if (seq & 1u) seq++;
  atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
  atomic_thread_fence(memory_order_release);
  memcpy(h->pending, np, sizeof h->pending);
  atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
  if (!h->active) take_pending_state(h);
}

#ifdef __APPLE__
extern void *hh_gui_create(hh_dsp *dsp, const clap_host_t *host);
extern void  hh_gui_destroy(void *ptr);
extern void  hh_gui_get_size(void *ptr, uint32_t *w, uint32_t *h);
extern bool  hh_gui_set_size(void *ptr, uint32_t w, uint32_t h);
extern bool  hh_gui_set_parent(void *ptr, void *nsview_ptr);
extern void  hh_gui_set_visible(void *ptr, bool visible);
#endif

static const char *hh_features[] = {
  CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
  CLAP_PLUGIN_FEATURE_PITCH_SHIFTER,
  CLAP_PLUGIN_FEATURE_STEREO,
  NULL
};

static const clap_plugin_descriptor_t hh_desc = {
  CLAP_VERSION_INIT,
  "org.hypnomix.hypnoharmony",
  "HypnoHarmony",
  "HypnoMix",
  "https://hypnomix.org",
  "", "",
  "1.1.0",
  "Intelligent Live Vocal Harmonizer, Sidechain Chord Follower & MIDI Vocoder",
  hh_features
};

/* ---- Parameters ---- */
/* A new instance starts on factory preset 0, so that is what we report as each parameter's default
 * (keeps the host's "reset to default" and the validator's default check consistent with hh_init). */
static float hh_default_p[HH_NUM_PARAMS];
static void hh_fill_defaults(void) { hh_apply_preset(hh_default_p, 0); }

static uint32_t params_count(const clap_plugin_t *p) { (void)p; return HH_NUM_PARAMS; }

static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i >= HH_NUM_PARAMS) return false;
  memset(info, 0, sizeof *info);
  info->id = (clap_id)hh_param_table[i].id;
  info->flags = CLAP_PARAM_IS_AUTOMATABLE | (hh_param_table[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
  info->min_value = hh_param_table[i].min;
  info->max_value = hh_param_table[i].max;
  info->default_value = hh_default_p[i];
  snprintf(info->name, sizeof info->name, "%s", hh_param_table[i].name);
  return true;
}

static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  if (id >= HH_NUM_PARAMS) return false;
  *v = main_param(h, id);
  return true;
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t n) {
  (void)p;
  if (id >= HH_NUM_PARAMS) return false;
  hh_param_format((int)id, v, out, (int)n);
  return true;
}

static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *t, double *v) {
  (void)p;
  if (id >= HH_NUM_PARAMS || !t || !v) return false;
  if (hh_param_table[id].stepped) {
    char name[64];
    int lo = (int)hh_param_table[id].min, hi = (int)hh_param_table[id].max;
    for (int k = lo; k <= hi; k++) {
      hh_param_format((int)id, (double)k, name, (int)sizeof name);
      if (strcmp(name, t) == 0) { *v = (double)k; return true; }
    }
  }
  char *end = NULL;
  double parsed = strtod(t, &end);
  if (end == t || !isfinite(parsed)) return false;
  /* "%" parameters are displayed as 0..150% but stored as 0..1.5 */
  const char *u = hh_param_table[id].unit;
  if (u && strcmp(u, "%") == 0) parsed /= 100.0;
  *v = (double)hh_clampf((float)parsed, hh_param_table[id].min, hh_param_table[id].max);
  return true;
}

static void apply_event(hh_plug *h, const clap_event_header_t *e) {
  if (!e || e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
  if (e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)e;
    if (pv->param_id < HH_NUM_PARAMS && isfinite(pv->value)) {
      h->dsp->p[pv->param_id] = hh_clampf((float)pv->value,
                                          hh_param_table[pv->param_id].min,
                                          hh_param_table[pv->param_id].max);
    }
  } else if (e->type == CLAP_EVENT_NOTE_ON) {
    const clap_event_note_t *ne = (const clap_event_note_t *)e;
    hh_note_on(h->dsp, ne->key, (float)ne->velocity);
  } else if (e->type == CLAP_EVENT_NOTE_OFF || e->type == CLAP_EVENT_NOTE_CHOKE) {
    const clap_event_note_t *ne = (const clap_event_note_t *)e;
    if (ne->key < 0) {
      /* CLAP wildcard key (-1): release every held note (choke ignores the sustain pedal) */
      if (e->type == CLAP_EVENT_NOTE_CHOKE) {
        hh_all_notes_off(h->dsp);
      } else {
        for (int k = 0; k < 128; k++) hh_note_off(h->dsp, k);
      }
    } else if (e->type == CLAP_EVENT_NOTE_CHOKE) {
      /* Choke = hard stop for this key, even under the sustain pedal */
      int sus = h->dsp->sustain_pedal;
      h->dsp->sustain_pedal = 0;
      hh_note_off(h->dsp, ne->key);
      h->dsp->sustain_pedal = sus;
    } else {
      hh_note_off(h->dsp, ne->key);
    }
  } else if (e->type == CLAP_EVENT_MIDI) {
    const clap_event_midi_t *me = (const clap_event_midi_t *)e;
    hh_midi_bytes(h->dsp, me->data, 3);
  }
}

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

static void emit_atomic_param(hh_plug *h, const clap_output_events_t *out, int id, float value) {
  if (id < 0 || id >= HH_NUM_PARAMS) return;
  if (!h->gesture_active[id]) emit_gesture(out, (clap_id)id, CLAP_EVENT_PARAM_GESTURE_BEGIN);
  emit_param_value(out, (clap_id)id, (double)value);
  if (!h->gesture_active[id]) emit_gesture(out, (clap_id)id, CLAP_EVENT_PARAM_GESTURE_END);
}

static void drain_gui_and_emit(hh_plug *h, const clap_output_events_t *out) {
  hh_dsp *d = h->dsp;
  hh_gui_msg m;
  while (hh_spsc_pop(&d->gui_q, &m)) {
    if (m.type == HH_MSG_PARAM_BEGIN && m.id >= 0 && m.id < HH_NUM_PARAMS) {
      if (!h->gesture_active[m.id]) {
        h->gesture_active[m.id] = 1;
        emit_gesture(out, (clap_id)m.id, CLAP_EVENT_PARAM_GESTURE_BEGIN);
      }
    } else if (m.type == HH_MSG_PARAM_END && m.id >= 0 && m.id < HH_NUM_PARAMS) {
      if (h->gesture_active[m.id]) {
        h->gesture_active[m.id] = 0;
        emit_gesture(out, (clap_id)m.id, CLAP_EVENT_PARAM_GESTURE_END);
      }
    } else if (m.type == HH_MSG_PARAM && m.id >= 0 && m.id < HH_NUM_PARAMS) {
      float clamped = hh_clampf(m.value, hh_param_table[m.id].min, hh_param_table[m.id].max);
      d->p[m.id] = clamped;
      emit_atomic_param(h, out, m.id, clamped);
    } else if (m.type == HH_MSG_RESET) {
      float prev[HH_NUM_PARAMS];
      memcpy(prev, d->p, sizeof prev);
      hh_apply_preset(d->p, 0);
      for (int i = 0; i < HH_NUM_PARAMS; i++) {
        if (d->p[i] != prev[i]) emit_atomic_param(h, out, i, d->p[i]);
      }
    } else if (m.type == HH_MSG_MIDI_NOTE_ON) {
      hh_note_on(d, m.id, m.value);
    } else if (m.type == HH_MSG_MIDI_NOTE_OFF) {
      hh_note_off(d, m.id);
    }
  }
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  take_pending_state(h);
  if (in) {
    for (uint32_t i = 0; i < in->size(in); i++) apply_event(h, in->get(in, i));
  }
  drain_gui_and_emit(h, out);
}

static const clap_plugin_params_t ext_params = {
  params_count, params_get_info, params_get_value, params_value_to_text, params_text_to_value, params_flush
};

/* ---- Audio Ports: 2 Inputs (Main Vocal + Sidechain Chord), 1 Output ---- */
static uint32_t audio_ports_count(const clap_plugin_t *p, bool is_input) {
  (void)p;
  return is_input ? 2u : 1u;
}
static bool audio_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p;
  memset(info, 0, sizeof *info);
  if (is_input) {
    if (i == 0) {
      info->id = 0;
      snprintf(info->name, sizeof info->name, "Vocal In");
      info->channel_count = 2;
      info->flags = CLAP_AUDIO_PORT_IS_MAIN;
      info->port_type = CLAP_PORT_STEREO;
      info->in_place_pair = 0;
      return true;
    } else if (i == 1) {
      info->id = 1;
      snprintf(info->name, sizeof info->name, "Sidechain (Chord/Inst)");
      info->channel_count = 2;
      info->flags = 0; /* Auxiliary / Sidechain bus */
      info->port_type = CLAP_PORT_STEREO;
      info->in_place_pair = CLAP_INVALID_ID;
      return true;
    }
    return false;
  } else {
    if (i != 0) return false;
    info->id = 0;
    snprintf(info->name, sizeof info->name, "Main Out");
    info->channel_count = 2;
    info->flags = CLAP_AUDIO_PORT_IS_MAIN;
    info->port_type = CLAP_PORT_STEREO;
    info->in_place_pair = 0;
    return true;
  }
}
static const clap_plugin_audio_ports_t ext_audio_ports = {audio_ports_count, audio_ports_get};

/* ---- Note Ports: 1 MIDI / CLAP Note Input ---- */
static uint32_t note_ports_count(const clap_plugin_t *p, bool is_input) { (void)p; return is_input ? 1u : 0u; }
static bool note_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_note_port_info_t *info) {
  (void)p;
  if (!is_input || i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = 0;
  info->supported_dialects = CLAP_NOTE_DIALECT_CLAP | CLAP_NOTE_DIALECT_MIDI;
  info->preferred_dialect = CLAP_NOTE_DIALECT_CLAP;
  snprintf(info->name, sizeof info->name, "MIDI / Chord In");
  return true;
}
static const clap_plugin_note_ports_t ext_note_ports = {note_ports_count, note_ports_get};

/* ---- Latency Reporting ---- */
static uint32_t latency_get(const clap_plugin_t *p) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  return (h && h->dsp) ? hh_latency_samples(h->dsp) : 0u;
}
static const clap_plugin_latency_t ext_latency = {latency_get};

/* ---- Tail: reverb (FDN loop time x 60 dB decay) and feedback delay ---- */
static float hh_tail_seconds(const hh_dsp *d, const float *p) {
  float sr = d->sr > 0.0f ? d->sr : 48000.0f;
  float t = 0.0f;
  if (p[HH_P_REVERB_MIX] > 0.0f || p[HH_P_REVERB_HARM_SEND] > 0.0f) {
    int lmax = 0;
    for (int i = 0; i < HH_FDN_LINES; i++) if (d->fx.fdn_len[i] > lmax) lmax = d->fx.fdn_len[i];
    float size = p[HH_P_REVERB_SIZE];
    float g = 0.58f + size * 0.34f;
    float loop_s = (float)lmax * (0.55f + 0.45f * size) / sr;
    t = loop_s * 3.0f / -log10f(g) + 0.1f; /* + pre-delay */
  }
  if (p[HH_P_DELAY_MIX] > 0.0f) {
    float dl = p[HH_P_DELAY_MS] * 0.001f, fb = p[HH_P_DELAY_FB];
    float td = fb > 0.001f ? dl * (1.0f + 3.0f / -log10f(fb)) : dl;
    if (td > t) t = td;
  }
  t += 0.05f; /* voice timing offsets + envelopes */
  return t > 60.0f ? 60.0f : t;
}
static uint32_t tail_get(const clap_plugin_t *p) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  if (!h || !h->dsp) return 0u;
  float sr = h->dsp->sr > 0.0f ? h->dsp->sr : 48000.0f;
  return (uint32_t)(hh_tail_seconds(h->dsp, h->dsp->p) * sr) + hh_latency_samples(h->dsp);
}
static const clap_plugin_tail_t ext_tail = {tail_get};

/* ---- State Save / Load ----
 * HHM2 (current): little-endian header {magic 'HHM2', version, count} followed by `count`
 * {uint32 id, float value} pairs. Unknown ids are skipped and missing ids keep their current
 * value, so parameters can be added or reordered in later versions without breaking old songs.
 * HHM1 (legacy, read-only): {magic, version, count, float values[count]} in param-id order. */
#define HH_STATE_MAGIC_V1 0x48484D31u /* 'HHM1' */
#define HH_STATE_MAGIC_V2 0x48484D32u /* 'HHM2' */
#define HH_STATE_VERSION  2u
/* Optional trailer after the records: {magic 'HHPN', uint32 len, len bytes} = editor preset key.
 * Older versions stop reading after the records, so they simply ignore it. */
#define HH_STATE_MAGIC_NAME 0x4848504Eu /* 'HHPN' */

static bool hh_write_all(const clap_ostream_t *s, const void *data, size_t len) {
  const uint8_t *ptr = (const uint8_t *)data;
  while (len > 0) {
    int64_t w = s->write(s, ptr, len);
    if (w <= 0) return false;
    ptr += w; len -= (size_t)w;
  }
  return true;
}

static bool hh_read_all(const clap_istream_t *s, void *data, size_t len) {
  uint8_t *ptr = (uint8_t *)data;
  while (len > 0) {
    int64_t r = s->read(s, ptr, len);
    if (r <= 0) return false;
    ptr += r; len -= (size_t)r;
  }
  return true;
}

static void hh_state_set(float *np, uint32_t id, float v) {
  if (id >= HH_NUM_PARAMS || !isfinite(v)) return;
  np[id] = hh_clampf(v, hh_param_table[id].min, hh_param_table[id].max);
}

/* Tell the host every parameter value may have changed (state load runs on the main thread) */
static void hh_notify_rescan(hh_plug *h) {
  if (!h->host || !h->host->get_extension) return;
  const clap_host_params_t *hp = (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
  if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
}

static bool state_save(const clap_plugin_t *p, const clap_ostream_t *s) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  hh_sync_pc_name(h->dsp);
  uint32_t hdr[3] = {HH_STATE_MAGIC_V2, HH_STATE_VERSION, (uint32_t)HH_NUM_PARAMS};
  if (!hh_write_all(s, hdr, sizeof hdr)) return false;
  for (uint32_t i = 0; i < (uint32_t)HH_NUM_PARAMS; i++) {
    struct { uint32_t id; float value; } rec = {(uint32_t)hh_param_table[i].id, main_param(h, (uint32_t)hh_param_table[i].id)};
    if (!hh_write_all(s, &rec, sizeof rec)) return false;
  }
  size_t nl = strnlen(h->dsp->ui_preset, sizeof h->dsp->ui_preset - 1);
  if (nl > 0) {
    uint32_t tr[2] = {HH_STATE_MAGIC_NAME, (uint32_t)nl};
    if (!hh_write_all(s, tr, sizeof tr) || !hh_write_all(s, h->dsp->ui_preset, nl)) return false;
  }
  return true;
}

static bool state_load(const clap_plugin_t *p, const clap_istream_t *s) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  uint32_t hdr[3];
  if (!hh_read_all(s, hdr, sizeof hdr)) return false;
  if (hdr[2] > 4096u) return false; /* corrupt / hostile count */
  if (hdr[0] == HH_STATE_MAGIC_V2) {
    /* Read into a copy and publish it in one go, so a half-loaded song never plays */
    float np[HH_NUM_PARAMS];
    for (uint32_t k = 0; k < (uint32_t)HH_NUM_PARAMS; k++) np[k] = main_param(h, k);
    int saw_vl = 0, saw_hold = 0, saw_prism = 0, saw_grit = 0;
    for (uint32_t i = 0; i < hdr[2]; i++) {
      struct { uint32_t id; float value; } rec;
      if (!hh_read_all(s, &rec, sizeof rec)) return false;
      hh_state_set(np, rec.id, rec.value);
      if (rec.id == HH_P_VOICE_LEADING) saw_vl = 1;
      if (rec.id == HH_P_HOLD) saw_hold = 1;
      if (rec.id == HH_P_PRISM_SNAP) saw_prism = 1;
      if (rec.id == HH_P_TAPE_GRIT) saw_grit = 1;
    }
    /* Songs saved before Voice Leading / Harmony Hold / Prism Snap / Tape Grit keep their original sound */
    if (!saw_vl) np[HH_P_VOICE_LEADING] = 0.0f;
    if (!saw_hold) np[HH_P_HOLD] = 0.0f;
    if (!saw_prism) np[HH_P_PRISM_SNAP] = 0.0f;
    if (!saw_grit) np[HH_P_TAPE_GRIT] = 0.0f;
    publish_state(h, np); /* the audio thread takes it at its next block */
    /* Optional preset-name trailer (missing in older songs: show no name) */
    char name[sizeof h->dsp->ui_preset];
    name[0] = 0;
    uint32_t tr[2];
    if (hh_read_all(s, tr, sizeof tr) && tr[0] == HH_STATE_MAGIC_NAME && tr[1] > 0 && tr[1] < sizeof name &&
        hh_read_all(s, name, tr[1])) {
      name[tr[1]] = 0;
    } else {
      name[0] = 0;
    }
    memcpy(h->dsp->ui_preset, name, sizeof name);
    h->dsp->pc_seen = __atomic_load_n(&h->dsp->pc_gen, __ATOMIC_ACQUIRE);
    h->dsp->ui_preset_gen++;
    hh_notify_rescan(h);
    return true;
  }
  if (hdr[0] == HH_STATE_MAGIC_V1) {
    float np[HH_NUM_PARAMS];
    for (uint32_t k = 0; k < (uint32_t)HH_NUM_PARAMS; k++) np[k] = main_param(h, k);
    for (uint32_t i = 0; i < hdr[2]; i++) {
      float v;
      if (!hh_read_all(s, &v, sizeof v)) return false;
      hh_state_set(np, i, v);
    }
    if (hdr[2] <= HH_P_VOICE_LEADING) np[HH_P_VOICE_LEADING] = 0.0f;
    if (hdr[2] <= HH_P_HOLD) np[HH_P_HOLD] = 0.0f;
    if (hdr[2] <= HH_P_PRISM_SNAP) np[HH_P_PRISM_SNAP] = 0.0f;
    if (hdr[2] <= HH_P_TAPE_GRIT) np[HH_P_TAPE_GRIT] = 0.0f;
    publish_state(h, np); /* the audio thread takes it at its next block */
    h->dsp->ui_preset[0] = 0;
    h->dsp->pc_seen = __atomic_load_n(&h->dsp->pc_gen, __ATOMIC_ACQUIRE);
    h->dsp->ui_preset_gen++;
    hh_notify_rescan(h);
    return true;
  }
  return false;
}
static const clap_plugin_state_t ext_state = {state_save, state_load};

/* ---- GUI Extension ---- */
#ifdef __APPLE__
static bool gui_is_api_supported(const clap_plugin_t *p, const char *api, bool is_floating) {
  (void)p;
  return !is_floating && api && strcmp(api, CLAP_WINDOW_API_COCOA) == 0;
}
static bool gui_get_preferred_api(const clap_plugin_t *p, const char **api, bool *is_floating) {
  (void)p; *api = CLAP_WINDOW_API_COCOA; *is_floating = false; return true;
}
static bool gui_create(const clap_plugin_t *p, const char *api, bool is_floating) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  if (!gui_is_api_supported(p, api, is_floating)) return false;
  h->gui = hh_gui_create(h->dsp, h->host);
  return h->gui != NULL;
}
static void gui_destroy(const clap_plugin_t *p) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  if (h->gui) { hh_gui_destroy(h->gui); h->gui = NULL; }
}
static bool gui_set_scale(const clap_plugin_t *p, double scale) { (void)p; (void)scale; return false; }
static bool gui_get_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  hh_plug *pl = (hh_plug *)p->plugin_data;
  if (!pl->gui) { *w = 1080; *h = 720; return true; }
  hh_gui_get_size(pl->gui, w, h);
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
  if (*w < 860) *w = 860;
  if (*h < 600) *h = 600;
  return true;
}
static bool gui_set_size(const clap_plugin_t *p, uint32_t w, uint32_t h) {
  hh_plug *pl = (hh_plug *)p->plugin_data;
  return pl->gui ? hh_gui_set_size(pl->gui, w, h) : false;
}
static bool gui_set_parent(const clap_plugin_t *p, const clap_window_t *win) {
  hh_plug *pl = (hh_plug *)p->plugin_data;
  return (pl->gui && win) ? hh_gui_set_parent(pl->gui, win->cocoa) : false;
}
static bool gui_set_transient(const clap_plugin_t *p, const clap_window_t *win) { (void)p; (void)win; return false; }
static void gui_suggest_title(const clap_plugin_t *p, const char *title) { (void)p; (void)title; }
static bool gui_show(const clap_plugin_t *p) {
  hh_plug *pl = (hh_plug *)p->plugin_data;
  if (pl->gui) hh_gui_set_visible(pl->gui, true);
  return true;
}
static bool gui_hide(const clap_plugin_t *p) {
  hh_plug *pl = (hh_plug *)p->plugin_data;
  if (pl->gui) hh_gui_set_visible(pl->gui, false);
  return true;
}
static const clap_plugin_gui_t ext_gui = {
  gui_is_api_supported, gui_get_preferred_api, gui_create, gui_destroy,
  gui_set_scale, gui_get_size, gui_can_resize, gui_get_resize_hints,
  gui_adjust_size, gui_set_size, gui_set_parent, gui_set_transient,
  gui_suggest_title, gui_show, gui_hide
};
#endif

/* ---- Lifecycle & Process ---- */
static bool plug_init(const clap_plugin_t *p) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  memcpy(h->pending, h->dsp->p, sizeof h->pending);
  atomic_init(&h->pending_seq, 0u);
  atomic_init(&h->applied_seq, 0u);
  h->host_tail = (h->host && h->host->get_extension)
    ? (const clap_host_tail_t *)h->host->get_extension(h->host, CLAP_EXT_TAIL) : NULL;
  return true;
}
static void plug_destroy(const clap_plugin_t *p) {
  hh_plug *h = (hh_plug *)p->plugin_data;
#ifdef __APPLE__
  if (h->gui) hh_gui_destroy(h->gui);
#endif
  free(h->dsp);
  free(h);
}
static bool plug_activate(const clap_plugin_t *p, double sr, uint32_t min_f, uint32_t max_f) {
  (void)min_f; (void)max_f;
  hh_plug *h = (hh_plug *)p->plugin_data;
  take_pending_state(h);
  float saved[HH_NUM_PARAMS];
  char saved_name[sizeof h->dsp->ui_preset];
  uint32_t saved_gen = h->dsp->ui_preset_gen;
  uint32_t saved_pc_gen = h->dsp->pc_gen;
  uint32_t saved_pc_seen = h->dsp->pc_seen;
  int saved_pc = h->dsp->pc_loaded;
  /* Keep editor changes still queued for the audio thread (activate runs on the main thread
     while audio is stopped, so nothing else touches the queue here) */
  hh_spsc saved_q;  /* ~6 KB on the main-thread stack */
  memcpy(&saved_q, &h->dsp->gui_q, sizeof saved_q);
  memcpy(saved, h->dsp->p, sizeof saved);
  memcpy(saved_name, h->dsp->ui_preset, sizeof saved_name);
  hh_init(h->dsp, (float)sr);
  memcpy(h->dsp->p, saved, sizeof saved);
  memcpy(h->dsp->ui_preset, saved_name, sizeof saved_name);
  h->dsp->ui_preset_gen = saved_gen;
  h->dsp->pc_gen = saved_pc_gen;
  h->dsp->pc_seen = saved_pc_seen;
  h->dsp->pc_loaded = saved_pc;
  memcpy(&h->dsp->gui_q, &saved_q, sizeof saved_q);
  h->last_tail_s = hh_tail_seconds(h->dsp, h->dsp->p);
  h->active = 1;
  return true;
}
static void plug_deactivate(const clap_plugin_t *p) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  h->active = 0;
  take_pending_state(h);
}
static bool plug_start_processing(const clap_plugin_t *p) { (void)p; return true; }
static void plug_stop_processing(const clap_plugin_t *p) { (void)p; }
static void plug_reset(const clap_plugin_t *p) {
  /* Audio-thread reset: clears DSP history only. Never touches p[] or the GUI queue,
   * so knob moves already queued by the GUI are not lost. */
  hh_plug *h = (hh_plug *)p->plugin_data;
  hh_reset_dsp(h->dsp);
}

/* MIDI Program Change N -> factory preset N (audio thread; no allocation). Harmony Hold keeps its
   state so a foot switch isn't undone by a preset change. The host is told about every changed value. */
static void apply_program_change(hh_plug *h, const clap_output_events_t *out) {
  hh_dsp *d = h->dsp;
  int pc = d->pc_pending;
  if (pc < 0) return;
  d->pc_pending = -1;
  if (pc >= HH_NUM_PRESETS) return;
  float prev[HH_NUM_PARAMS];
  memcpy(prev, d->p, sizeof prev);
  hh_apply_preset(d->p, pc);
  d->p[HH_P_HOLD] = prev[HH_P_HOLD];
  for (int i = 0; i < HH_NUM_PARAMS; i++) {
    if (d->p[i] != prev[i]) emit_atomic_param(h, out, i, d->p[i]);
  }
  __atomic_store_n(&d->pc_loaded, pc, __ATOMIC_RELAXED);
  __atomic_fetch_add(&d->pc_gen, 1u, __ATOMIC_RELEASE);
}

#define HH_MONO_SCRATCH 256u
static clap_process_status plug_process_impl(const clap_plugin_t *p, const clap_process_t *proc) {
  hh_plug *h = (hh_plug *)p->plugin_data;
  take_pending_state(h);
  drain_gui_and_emit(h, proc->out_events);

  uint32_t nframes = proc->frames_count;
  uint32_t nev = proc->in_events ? proc->in_events->size(proc->in_events) : 0u;
  uint32_t ev_i = 0, pos = 0;
  const clap_audio_buffer_t *ib = proc->audio_inputs_count ? &proc->audio_inputs[0] : NULL;
  const clap_audio_buffer_t *ob = proc->audio_outputs_count ? &proc->audio_outputs[0] : NULL;
  /* An empty block, or one with no usable 32-bit main input / output (missing port, no channels, NULL
   * buffers), has no audio to render, but its events must still land: dropping a note-off here leaves
   * a harmony note stuck, and dropping a parameter or program change loses an automation step. */
  if (nframes == 0 || !ib || !ob || !ib->data32 || !ob->data32 || ib->channel_count == 0 || ob->channel_count == 0 ||
      !ib->data32[0] || !ob->data32[0]) {
    /* silence any output that exists, instead of leaving whatever the host had in the buffer */
    if (ob && ob->data32)
      for (uint32_t c = 0; c < ob->channel_count; c++) if (ob->data32[c]) memset(ob->data32[c], 0, sizeof(float) * nframes);
    while (ev_i < nev) apply_event(h, proc->in_events->get(proc->in_events, ev_i++));
    apply_program_change(h, proc->out_events);
    return CLAP_PROCESS_CONTINUE;
  }

  const float *in_l = ib->data32[0];
  const float *in_r = (ib->channel_count > 1 && ib->data32[1]) ? ib->data32[1] : in_l;
  const float *sc_l = NULL, *sc_r = NULL;
  if (proc->audio_inputs_count > 1 && proc->audio_inputs[1].channel_count > 0 && proc->audio_inputs[1].data32 &&
      proc->audio_inputs[1].data32[0]) {
    sc_l = proc->audio_inputs[1].data32[0];
    sc_r = (proc->audio_inputs[1].channel_count > 1 && proc->audio_inputs[1].data32[1]) ? proc->audio_inputs[1].data32[1] : sc_l;
  }
  float *out_l = ob->data32[0];
  float *out_r = (ob->channel_count > 1 && ob->data32[1]) ? ob->data32[1] : NULL;
  /* Mono output: render R into stack scratch and fold to (L+R)/2. Aliasing R onto L used to keep only the
   * right channel, so left-panned harmony voices dropped out of a mono track. */
  float scratch_r[HH_MONO_SCRATCH];

  /* Sample-accurate event splitting */
  while (pos < nframes) {
    while (ev_i < nev) {
      const clap_event_header_t *e = proc->in_events->get(proc->in_events, ev_i);
      if (!e || e->time <= pos) { apply_event(h, e); ev_i++; }
      else break;
    }
    apply_program_change(h, proc->out_events);
    uint32_t next_t = nframes;
    if (ev_i < nev) {
      const clap_event_header_t *e = proc->in_events->get(proc->in_events, ev_i);
      uint32_t et = e ? e->time : pos;
      if (et < next_t) next_t = et;
    }
    while (pos < next_t) {
      uint32_t chunk = next_t - pos;
      if (!out_r && chunk > HH_MONO_SCRATCH) chunk = HH_MONO_SCRATCH;
      hh_process_block(
        h->dsp,
        in_l + pos, in_r + pos,
        sc_l ? (sc_l + pos) : NULL, sc_r ? (sc_r + pos) : NULL,
        out_l + pos, out_r ? out_r + pos : scratch_r,
        chunk
      );
      if (!out_r) for (uint32_t i = 0; i < chunk; i++) out_l[pos + i] = 0.5f * (out_l[pos + i] + scratch_r[i]);
      pos += chunk;
    }
  }
  while (ev_i < nev) { apply_event(h, proc->in_events->get(proc->in_events, ev_i++)); }
  apply_program_change(h, proc->out_events);

  if (h->host_tail && h->host_tail->changed) {
    float t = hh_tail_seconds(h->dsp, h->dsp->p), dt = t - h->last_tail_s;
    if (dt > 0.125f * h->last_tail_s || -dt > 0.125f * h->last_tail_s) {
      h->last_tail_s = t;
      h->host_tail->changed(h->host);
    }
  }
  return CLAP_PROCESS_CONTINUE;
}

/* Flush denormals (FZ / FTZ+DAZ) for the duration of the audio callback, then restore the host's mode. */
static clap_process_status plug_process(const clap_plugin_t *p, const clap_process_t *proc) {
  hh_fpstate fp = hh_ftz_enter();
  clap_process_status st = plug_process_impl(p, proc);
  hh_ftz_leave(fp);
  return st;
}

static const void *plug_get_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (strcmp(id, CLAP_EXT_PARAMS) == 0)      return &ext_params;
  if (strcmp(id, CLAP_EXT_AUDIO_PORTS) == 0) return &ext_audio_ports;
  if (strcmp(id, CLAP_EXT_NOTE_PORTS) == 0)  return &ext_note_ports;
  if (strcmp(id, CLAP_EXT_LATENCY) == 0)     return &ext_latency;
  if (strcmp(id, CLAP_EXT_STATE) == 0)       return &ext_state;
  if (strcmp(id, CLAP_EXT_TAIL) == 0)        return &ext_tail;
#ifdef __APPLE__
  if (strcmp(id, CLAP_EXT_GUI) == 0)         return &ext_gui;
#endif
  return NULL;
}
static void plug_on_main_thread(const clap_plugin_t *p) { (void)p; }

static uint32_t fac_count(const clap_plugin_factory_t *f) { (void)f; return 1u; }
static const clap_plugin_descriptor_t *fac_desc(const clap_plugin_factory_t *f, uint32_t i) {
  (void)f; return i == 0 ? &hh_desc : NULL;
}
static const clap_plugin_t *fac_create(const clap_plugin_factory_t *f, const clap_host_t *host, const char *id) {
  (void)f;
  if (!id || strcmp(id, hh_desc.id) != 0) return NULL;
  hh_fill_defaults(); /* idempotent; covers wrappers that skip entry init */
  hh_plug *h = (hh_plug *)calloc(1, sizeof(hh_plug));
  if (!h) return NULL;
  h->dsp = (hh_dsp *)calloc(1, sizeof(hh_dsp));
  if (!h->dsp) { free(h); return NULL; }
  hh_init(h->dsp, 48000.0f);
  h->host = host;
  memcpy(h->pending, h->dsp->p, sizeof h->pending); /* main_param is valid before init too */
  atomic_init(&h->pending_seq, 0u);
  atomic_init(&h->applied_seq, 0u);
  h->plugin.desc = &hh_desc;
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

static const clap_plugin_factory_t hh_factory = { fac_count, fac_desc, fac_create };

static bool entry_init(const char *path) { (void)path; hh_fill_defaults(); return true; }
static void entry_deinit(void) {}
static const void *entry_get_factory(const char *id) {
  return (id && strcmp(id, CLAP_PLUGIN_FACTORY_ID) == 0) ? &hh_factory : NULL;
}

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
  CLAP_VERSION_INIT, entry_init, entry_deinit, entry_get_factory
};
