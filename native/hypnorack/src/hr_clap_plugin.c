/*
 * HypnoRack Unified CLAP Audio Effect Wrapper (wrapped to VST3 / AUv2 aufx via clap-wrapper).
 */
#include "../../common/hx_compat.h"
#include <clap/clap.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "hr_plugin_select.h"

typedef struct {
  clap_plugin_t plugin;
  const clap_host_t *host;
  hr_dsp_t *dsp;
  void *gui;
  uint8_t gesture_active[HR_MAX_PARAMS];
  /* Set by deactivate(): gestures still open must be closed with GESTURE_END on the next params_flush()
   * or process(), or the DAW keeps those parameters latched in automation write/touch mode. */
  atomic_int close_gestures;
  const clap_host_tail_t *host_tail;
  atomic_int offline;                /* the host renders to a file */
  int active;                        /* main thread only */
  float last_tail_s;                 /* audio thread only */
  int just_loaded;                   /* a state was taken: see forget_momentary() */
  /* state_load -> audio thread handoff (seqlock: odd = writing) */
  float pending[HR_MAX_PARAMS];
  atomic_uint pending_seq, applied_seq;
} hr_plug;

/* Value the main thread should report: a loaded state not yet taken by the audio thread wins. */
static float main_param(const hr_plug *h, uint32_t id) {
  unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  unsigned got = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
  return want != got ? h->pending[id] : h->dsp->p[id];
}

/* Audio thread (or main thread while inactive): copy a finished state into the DSP. */
static void take_pending_state(hr_plug *h) {
  float tmp[HR_MAX_PARAMS];
  unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
  if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
  memcpy(tmp, h->pending, sizeof tmp);
  atomic_thread_fence(memory_order_acquire);
  if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return; /* torn: next block */
  memcpy(h->dsp->p, tmp, sizeof(float) * HR_NUM_PARAMS);
  h->dsp->coeffs_dirty = 1;
  h->dsp->ai_dirty = 1;
  h->just_loaded = 1;
  atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

#ifdef __APPLE__
extern void *hr_gui_create(hr_dsp_t *dsp, const clap_host_t *host);
extern void  hr_gui_destroy(void *ptr);
extern void  hr_gui_get_size(void *ptr, uint32_t *w, uint32_t *h);
extern bool  hr_gui_set_size(void *ptr, uint32_t w, uint32_t h);
extern bool  hr_gui_set_parent(void *ptr, void *nsview_ptr);
extern void  hr_gui_set_visible(void *ptr, bool visible);
#endif

static const char *hr_features[] = {
  CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
  CLAP_PLUGIN_FEATURE_STEREO,
  CLAP_PLUGIN_FEATURE_MASTERING,
  CLAP_PLUGIN_FEATURE_MIXING,
  NULL
};

static const clap_plugin_descriptor_t hr_desc = {
  CLAP_VERSION_INIT,
  HR_PLUG_ID,
  HR_PLUG_NAME,
  "HypnoMix",
  "https://hypnomix.org",
  "", "",
  "1.1.0",
  HR_PLUG_DESC,
  hr_features
};

/* ---- Parameters ---- */
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return HR_NUM_PARAMS; }

static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i >= HR_NUM_PARAMS) return false;
  memset(info, 0, sizeof *info);
  info->id = (clap_id)HR_PARAM_TABLE[i].id;
  info->flags = CLAP_PARAM_IS_AUTOMATABLE | (HR_PARAM_TABLE[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
#ifdef HR_RING_BASE
  /* these two are buttons, not sound: nothing for an automation lane */
  if (i == HR_RING_BASE + HR_RP_FIND || i == HR_RING_BASE + HR_RP_SOLO) info->flags &= ~(clap_param_info_flags)CLAP_PARAM_IS_AUTOMATABLE;
#endif
  info->min_value = HR_PARAM_TABLE[i].min;
  info->max_value = HR_PARAM_TABLE[i].max;
  info->default_value = HR_PARAM_TABLE[i].def;
  snprintf(info->name, sizeof info->name, "%s", HR_PARAM_TABLE[i].name);
  return true;
}

static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  if (id >= HR_NUM_PARAMS) return false;
  *v = main_param(h, id);
  return true;
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t n) {
  (void)p;
  if (id >= HR_NUM_PARAMS) return false;
  const char *u = HR_PARAM_TABLE[id].unit;
  v = isfinite(v) ? v : HR_PARAM_TABLE[id].def;
  if (HR_PARAM_TABLE[id].stepped) snprintf(out, n, "%d", (int)floor((v < HR_PARAM_TABLE[id].min ? HR_PARAM_TABLE[id].min : v > HR_PARAM_TABLE[id].max ? HR_PARAM_TABLE[id].max : v) + 0.5));
  else if (u && u[0]) snprintf(out, n, "%.1f %s", v, u);
  else snprintf(out, n, "%.2f", v);
  return true;
}

static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *t, double *v) {
  (void)p;
  if (id >= HR_NUM_PARAMS || !t || !v) return false;
  char *end = NULL;
  double parsed = strtod(t, &end);
  if (end == t || !isfinite(parsed)) return false;
  *v = (double)hr_clampf((float)parsed, HR_PARAM_TABLE[id].min, HR_PARAM_TABLE[id].max);
  return true;
}

static void apply_event(hr_plug *h, const clap_event_header_t *e) {
  if (e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
  if (e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)e;
    if (pv->param_id < HR_NUM_PARAMS) {
      h->dsp->p[pv->param_id] = hr_clampf((float)pv->value,
                                          HR_PARAM_TABLE[pv->param_id].min,
                                          HR_PARAM_TABLE[pv->param_id].max);
      h->dsp->coeffs_dirty = 1;
    }
  }
}

static bool emit_gesture(const clap_output_events_t *out, clap_id param_id, uint16_t type) {
  if (!out || !out->try_push) return false;
  clap_event_param_gesture_t ev;
  memset(&ev, 0, sizeof ev);
  ev.header.size = sizeof ev;
  ev.header.time = 0;
  ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  ev.header.type = type;
  ev.header.flags = 0;
  ev.param_id = param_id;
  return out->try_push(out, &ev.header);
}

static void emit_param_value(const clap_output_events_t *out, clap_id param_id, double value) {
  if (!out || !out->try_push) return;
  clap_event_param_value_t ev;
  memset(&ev, 0, sizeof ev);
  ev.header.size = sizeof ev;
  ev.header.time = 0;
  ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  ev.header.type = CLAP_EVENT_PARAM_VALUE;
  ev.header.flags = 0;
  ev.param_id = param_id;
  ev.cookie = NULL;
  ev.note_id = -1;
  ev.port_index = -1;
  ev.channel = -1;
  ev.key = -1;
  ev.value = value;
  out->try_push(out, &ev.header);
}

static void emit_atomic_param(hr_plug *h, const clap_output_events_t *out, int id, float value) {
  if (id < 0 || id >= HR_NUM_PARAMS) return;
  if (!h->gesture_active[id]) emit_gesture(out, (clap_id)id, CLAP_EVENT_PARAM_GESTURE_BEGIN);
  emit_param_value(out, (clap_id)id, (double)value);
  if (!h->gesture_active[id]) emit_gesture(out, (clap_id)id, CLAP_EVENT_PARAM_GESTURE_END);
}

/* Close every gesture the host still sees as open (after deactivate). A gesture stays marked open if
 * its GESTURE_END could not be queued, so the next flush/process retries it. */
static void close_open_gestures(hr_plug *h, const clap_output_events_t *out) {
  if (!atomic_load_explicit(&h->close_gestures, memory_order_acquire)) return;
  if (!out || !out->try_push) return;
  bool all = true;
  for (int i = 0; i < HR_NUM_PARAMS; i++) {
    if (!h->gesture_active[i]) continue;
    if (emit_gesture(out, (clap_id)i, CLAP_EVENT_PARAM_GESTURE_END)) h->gesture_active[i] = 0;
    else all = false;
  }
  if (all) atomic_store_explicit(&h->close_gestures, 0, memory_order_release);
}

static void drain_gui_and_emit(hr_plug *h, const clap_output_events_t *out) {
  hr_dsp_t *d = h->dsp;
  hr_gui_msg m;
  close_open_gestures(h, out);
  while (hr_spsc_pop(&d->gui_q, &m)) {
    if (m.type == HR_MSG_PARAM_BEGIN && m.id >= 0 && m.id < HR_NUM_PARAMS) {
      if (!h->gesture_active[m.id]) {
        h->gesture_active[m.id] = 1;
        emit_gesture(out, (clap_id)m.id, CLAP_EVENT_PARAM_GESTURE_BEGIN);
      }
    } else if (m.type == HR_MSG_PARAM_END && m.id >= 0 && m.id < HR_NUM_PARAMS) {
      if (h->gesture_active[m.id]) {
        h->gesture_active[m.id] = 0;
        emit_gesture(out, (clap_id)m.id, CLAP_EVENT_PARAM_GESTURE_END);
      }
    } else if (m.type == HR_MSG_PARAM && m.id >= 0 && m.id < HR_NUM_PARAMS) {
      float clamped = hr_clampf(m.value, HR_PARAM_TABLE[m.id].min, HR_PARAM_TABLE[m.id].max);
      d->p[m.id] = clamped;
      d->coeffs_dirty = 1;
      emit_atomic_param(h, out, m.id, clamped);
    } else if (m.type == HR_MSG_AI_START) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 1);
    } else if (m.type == HR_MSG_AI_START_FULL) {
      hr_analyzer_start_ai_mode(&d->an, d->sr, 2);
    } else if (m.type == HR_MSG_AI_CANCEL) {
      hr_analyzer_cancel_ai(&d->an);
    } else if (m.type == HR_MSG_AI_APPLY_NOW) {
      float prev[HR_MAX_PARAMS];
      memcpy(prev, d->p, sizeof(float) * HR_NUM_PARAMS);
      HR_AI_APPLY(d);
      for (int i = 0; i < HR_NUM_PARAMS; i++) {
        if (d->p[i] != prev[i]) emit_atomic_param(h, out, i, d->p[i]);
      }
    } else if (m.type == HR_MSG_RESET) {
      float prev[HR_MAX_PARAMS];
      memcpy(prev, d->p, sizeof(float) * HR_NUM_PARAMS);
      for (int i = 0; i < HR_NUM_PARAMS; i++) d->p[i] = HR_PARAM_TABLE[i].def;
      d->coeffs_dirty = 1;
      d->ai_dirty = 1;
      for (int i = 0; i < HR_NUM_PARAMS; i++) {
        if (d->p[i] != prev[i]) emit_atomic_param(h, out, i, d->p[i]);
      }
    }
  }
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  take_pending_state(h);
  if (in) {
    for (uint32_t i = 0; i < in->size(in); i++) apply_event(h, in->get(in, i));
  }
  drain_gui_and_emit(h, out);
}

static const clap_plugin_params_t ext_params = {
  params_count, params_get_info, params_get_value, params_value_to_text, params_text_to_value, params_flush
};

/* ---- Stereo Audio Ports (1 In, 1 Out) ---- */
static uint32_t audio_ports_count(const clap_plugin_t *p, bool is_input) { (void)p; (void)is_input; return 1; }
static bool audio_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p;
  if (i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = 0;
  snprintf(info->name, sizeof info->name, "%s", is_input ? "Main In" : "Main Out");
  info->channel_count = 2;
  info->flags = CLAP_AUDIO_PORT_IS_MAIN;
  info->port_type = CLAP_PORT_STEREO;
  info->in_place_pair = 0;
  return true;
}
static const clap_plugin_audio_ports_t ext_audio_ports = {audio_ports_count, audio_ports_get};

/* ---- Latency Reporting (PDC) ---- */
static uint32_t latency_get(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  return (h && h->dsp) ? HR_LATENCY(h->dsp) : 0u;
}
static const clap_plugin_latency_t ext_latency = {latency_get};

/* ---- Tail (how long output rings after the input stops) ---- */
static float hr_tail_seconds(const float *p) {
#if defined(HR_PLUGIN_VOCAL)
  /* plate: comb feedback 0.55..0.92 tracks Plate Decay (s); tape delay: time to fall 60 dB */
  float rev = p[HV_P_REV_MIX] > 0.0f ? 1.5f * p[HV_P_REV_DECAY] : 0.0f;
  float fb = p[HV_P_DLY_FB] * 0.01f, dly = 0.0f;
  if (p[HV_P_DLY_MIX] > 0.0f) {
    float d = p[HV_P_DLY_MS] * 0.001f;
    dly = fb > 0.001f ? d * (1.0f + 3.0f / -log10f(fb)) : d;
  }
  float t = rev > dly ? rev : dly;
  return t + 0.25f + hr_rings_tail_s(p + HV_P_RINGS); /* compressor/auto-level release */
#elif defined(HR_PLUGIN_CHANNEL)
  return 0.05f + 5.0f * p[HC_P_CMP_REL] * 0.001f + hr_rings_tail_s(p + HC_P_RINGS);
#elif defined(HR_PLUGIN_MASTER)
  float a = p[HM_P_DYN_REL], b = p[HM_P_MAX_REL];
  return 0.05f + 5.0f * (a > b ? a : b) * 0.001f;
#else
  (void)p;
  return 0.05f; /* crossover filters only */
#endif
}
static uint32_t tail_get(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  if (!h || !h->dsp) return 0u;
  float s = hr_tail_seconds(h->dsp->p);
  if (s > 60.0f) s = 60.0f;
  return (uint32_t)(s * h->dsp->sr) + HR_LATENCY(h->dsp);
}
static const clap_plugin_tail_t ext_tail = {tail_get};

/* ---- State Save / Load ----
 * Layout: magic, version, count, then `count` float values. Writers pad to HR_MAX_PARAMS slots so
 * builds from before the extensible reader (which read a fixed 268-byte blob) still load new presets.
 * The reader takes the header, then exactly `count` values: extra values from newer builds are skipped,
 * missing ones get defaults, and padding is optional. */
#define HR_STATE_MAGIC 0x48524B31u /* 'HRK1' */
#define HR_STATE_MAX_COUNT 4096u
typedef struct {
  uint32_t magic;
  uint32_t version;
  uint32_t count;
  float values[HR_MAX_PARAMS];
} hr_state_blob;

static bool hr_read_exact(const clap_istream_t *s, void *dst, size_t len) {
  uint8_t *ptr = (uint8_t *)dst;
  while (len > 0) {
    int64_t r = s->read(s, ptr, len);
    if (r <= 0) return false;
    ptr += r; len -= (size_t)r;
  }
  return true;
}

static bool state_save(const clap_plugin_t *p, const clap_ostream_t *s) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  hr_state_blob b;
  memset(&b, 0, sizeof b);
  b.magic = HR_STATE_MAGIC;
  b.version = 1u;
  b.count = HR_NUM_PARAMS;
  for (int i = 0; i < HR_NUM_PARAMS; i++) b.values[i] = main_param(h, (uint32_t)i);
  const uint8_t *ptr = (const uint8_t *)&b;
  size_t left = sizeof b;
  while (left > 0) {
    int64_t w = s->write(s, ptr, left);
    if (w <= 0) return false;
    ptr += w; left -= (size_t)w;
  }
  return true;
}

static bool state_load(const clap_plugin_t *p, const clap_istream_t *s) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  uint32_t hdr[3];
  if (!hr_read_exact(s, hdr, sizeof hdr)) return false;
  if (hdr[0] != HR_STATE_MAGIC || hdr[2] > HR_STATE_MAX_COUNT) return false;
  uint32_t count = hdr[2];
  float tmp[HR_MAX_PARAMS] = {0};
  for (uint32_t i = 0; i < count; i++) {
    float v;
    if (!hr_read_exact(s, &v, sizeof v)) return false; /* truncated */
    if (i < HR_NUM_PARAMS) tmp[i] = v;                  /* values from newer builds are skipped */
  }
  uint32_t n = count < HR_NUM_PARAMS ? count : HR_NUM_PARAMS;
  for (uint32_t i = 0; i < HR_NUM_PARAMS; i++) {
    float val = (i < n && isfinite(tmp[i])) ? tmp[i] : HR_PARAM_TABLE[i].def;
    tmp[i] = hr_clampf(val, HR_PARAM_TABLE[i].min, HR_PARAM_TABLE[i].max);
  }
  /* Publish through the seqlock: the audio thread copies it at the start of its next block,
   * so process() never sees a half-written parameter set. */
  unsigned seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  if (seq & 1u) seq++;
  atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
  atomic_thread_fence(memory_order_release);
  memcpy(h->pending, tmp, sizeof(float) * HR_NUM_PARAMS);
  atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
  if (!h->active) take_pending_state(h);
  /* tell the DAW its copy of the values is stale, or it keeps showing the old ones */
  const clap_host_params_t *hp = (h->host && h->host->get_extension)
    ? (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS) : NULL;
  if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
  return true;
}
static const clap_plugin_state_t ext_state = {state_save, state_load};

/* ---- Render mode: a file that is being written never gets one ring alone ---- */
#ifdef HR_RING_BASE
static bool render_has_hard_realtime(const clap_plugin_t *p) { (void)p; return false; }
static bool render_set(const clap_plugin_t *p, clap_plugin_render_mode mode) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  atomic_store_explicit(&h->offline, mode == CLAP_RENDER_OFFLINE ? 1 : 0, memory_order_relaxed);
  return true;
}
static const clap_plugin_render_t ext_render = {render_has_hard_realtime, render_set};
#endif

/* ---- GUI Extension (macOS Cocoa WKWebView) ---- */
#ifdef __APPLE__
static bool gui_is_api_supported(const clap_plugin_t *p, const char *api, bool is_floating) {
  (void)p; return !is_floating && strcmp(api, CLAP_WINDOW_API_COCOA) == 0;
}
static bool gui_get_preferred_api(const clap_plugin_t *p, const char **api, bool *is_floating) {
  (void)p; *api = CLAP_WINDOW_API_COCOA; *is_floating = false; return true;
}
static bool gui_create(const clap_plugin_t *p, const char *api, bool is_floating) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  if (is_floating || strcmp(api, CLAP_WINDOW_API_COCOA) != 0) return false;
  if (!h->gui) h->gui = hr_gui_create(h->dsp, h->host);
  return h->gui != NULL;
}
static void gui_destroy(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  if (h->gui) { hr_gui_destroy(h->gui); h->gui = NULL; }
}
static bool gui_set_scale(const clap_plugin_t *p, double scale) { (void)p; (void)scale; return true; }
static bool gui_get_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  hr_plug *hp = (hr_plug *)p->plugin_data;
  hr_gui_get_size(hp->gui, w, h); return true;
}
static bool gui_can_resize(const clap_plugin_t *p) { (void)p; return true; }
static bool gui_get_resize_hints(const clap_plugin_t *p, clap_gui_resize_hints_t *hints) {
  (void)p; memset(hints, 0, sizeof *hints);
  hints->can_resize_horizontally = true; hints->can_resize_vertically = true;
  return true;
}
static bool gui_adjust_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  (void)p;
  if (*w < 860) *w = 860;
  if (*h < 520) *h = 520;
  return true;
}
static bool gui_set_size(const clap_plugin_t *p, uint32_t w, uint32_t h) {
  hr_plug *hp = (hr_plug *)p->plugin_data;
  return hr_gui_set_size(hp->gui, w, h);
}
static bool gui_set_parent(const clap_plugin_t *p, const clap_window_t *window) {
  hr_plug *hp = (hr_plug *)p->plugin_data;
  if (!window || !window->cocoa) return false;
  return hr_gui_set_parent(hp->gui, window->cocoa);
}
static bool gui_set_transient(const clap_plugin_t *p, const clap_window_t *w) { (void)p; (void)w; return false; }
static void gui_suggest_title(const clap_plugin_t *p, const char *t) { (void)p; (void)t; }
static bool gui_show(const clap_plugin_t *p) {
  hr_plug *hp = (hr_plug *)p->plugin_data;
  hr_gui_set_visible(hp->gui, true);
  return true;
}
static bool gui_hide(const clap_plugin_t *p) {
  hr_plug *hp = (hr_plug *)p->plugin_data;
  hr_gui_set_visible(hp->gui, false);
  return true;
}

static const clap_plugin_gui_t ext_gui = {
  gui_is_api_supported, gui_get_preferred_api, gui_create, gui_destroy,
  gui_set_scale, gui_get_size, gui_can_resize, gui_get_resize_hints,
  gui_adjust_size, gui_set_size, gui_set_parent, gui_set_transient,
  gui_suggest_title, gui_show, gui_hide
};
#endif

/* ---- Plugin Lifecycle ---- */
static bool pl_init(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  h->dsp = (hr_dsp_t *)calloc(1, sizeof(hr_dsp_t));
  if (!h->dsp) return false;
  HR_INIT(h->dsp, 48000.0f);
  memcpy(h->pending, h->dsp->p, sizeof h->pending);
  atomic_init(&h->pending_seq, 0u);
  atomic_init(&h->applied_seq, 0u);
  atomic_init(&h->close_gestures, 0);
  atomic_init(&h->offline, 0);
  h->host_tail = (h->host && h->host->get_extension)
    ? (const clap_host_tail_t *)h->host->get_extension(h->host, CLAP_EXT_TAIL) : NULL;
  return true;
}
static void pl_destroy(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
#ifdef __APPLE__
  if (h->gui) { hr_gui_destroy(h->gui); h->gui = NULL; }
#endif
  free(h->dsp);
  free(h);
}
static bool pl_activate(const clap_plugin_t *p, double sr, uint32_t min_f, uint32_t max_f) {
  (void)min_f; (void)max_f;
  hr_plug *h = (hr_plug *)p->plugin_data;
  take_pending_state(h);
  float fsr = (sr > 8000.0 && sr <= 768000.0) ? (float)sr : 48000.0f;
  if (fabsf(h->dsp->sr - fsr) < 1.0f) {
    /* Same sample rate: reset DSP filter/delay state cleanly without memset'ing live gui_q/an
       while a WKWebView telemetry timer may be reading them on the main thread (v2.0.1 fix). */
    HR_RESET_STATE(h->dsp);
  } else {
    float saved[HR_MAX_PARAMS];
    hr_spsc_q saved_q;
    memcpy(saved, h->dsp->p, sizeof saved);
    memcpy(&saved_q, &h->dsp->gui_q, sizeof saved_q);
    HR_INIT(h->dsp, fsr);
    memcpy(h->dsp->p, saved, sizeof saved);
    memcpy(&h->dsp->gui_q, &saved_q, sizeof saved_q);
  }
  h->dsp->coeffs_dirty = 1;
  h->last_tail_s = hr_tail_seconds(h->dsp->p);
  h->active = 1;
  return true;
}
static void pl_deactivate(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  h->active = 0;
  take_pending_state(h);
  /* A knob drag can be in progress when the host deactivates (sample-rate change, track freeze, etc.).
   * Dropping the open gestures silently would leave the DAW's automation latched, so queue their
   * GESTURE_ENDs and ask the host for a params_flush() (main thread while inactive) to deliver them. */
  bool any = false;
  for (int i = 0; i < HR_NUM_PARAMS; i++) any = any || h->gesture_active[i];
  if (any) {
    atomic_store_explicit(&h->close_gestures, 1, memory_order_release);
    const clap_host_params_t *hp = (h->host && h->host->get_extension)
      ? (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS) : NULL;
    if (hp && hp->request_flush) hp->request_flush(h->host);
  }
}
static bool pl_start_processing(const clap_plugin_t *p) { (void)p; return true; }
static void pl_stop_processing(const clap_plugin_t *p) { (void)p; }
static void pl_reset(const clap_plugin_t *p) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  /* reset() clears DSP state only: a knob drag in progress keeps its open gesture, and the GUI's
   * paramEnd still closes it (clearing gesture_active here would drop that GESTURE_END). */
  if (h->dsp) HR_RESET_STATE(h->dsp);
}

/* "Find Rings" and "Listen to Ring" are things that happen now. A state holds them like every other value (hosts compare
 * what they saved with what they load), but a project that opens neither starts a search nor plays one ring alone. */
static void forget_momentary(hr_plug *h, const clap_output_events_t *out) {
#ifdef HR_RING_BASE
  const int ids[2] = {HR_RING_BASE + HR_RP_FIND, HR_RING_BASE + HR_RP_SOLO};
  for (int i = 0; i < 2; i++) {
    if (h->dsp->p[ids[i]] == 0.0f) continue;
    h->dsp->p[ids[i]] = 0.0f;
    emit_atomic_param(h, out, ids[i], 0.0f);
  }
#else
  (void)h; (void)out;
#endif
}

static clap_process_status pl_process(const clap_plugin_t *p, const clap_process_t *pr) {
  hr_plug *h = (hr_plug *)p->plugin_data;
  uint32_t n = pr->frames_count;
  hr_fpstate fp = hr_ftz_enter();
  take_pending_state(h);
  if (h->just_loaded) { h->just_loaded = 0; forget_momentary(h, pr->out_events); }
  if (pr->in_events) {
    uint32_t nev = pr->in_events->size(pr->in_events);
    for (uint32_t i = 0; i < nev; i++) apply_event(h, pr->in_events->get(pr->in_events, i));
  }
  drain_gui_and_emit(h, pr->out_events);
  if (pr->audio_inputs_count > 0 && pr->audio_outputs_count > 0 &&
      pr->audio_inputs[0].channel_count > 0 && pr->audio_outputs[0].channel_count > 0 &&
      pr->audio_inputs[0].data32 && pr->audio_outputs[0].data32 &&
      pr->audio_inputs[0].data32[0] && pr->audio_outputs[0].data32[0]) {
    const float *in_l = pr->audio_inputs[0].data32[0];
    const float *in_r = (pr->audio_inputs[0].channel_count > 1 && pr->audio_inputs[0].data32[1])
                          ? pr->audio_inputs[0].data32[1] : in_l;
    float *out_l = pr->audio_outputs[0].data32[0];
    int stereo_out = (pr->audio_outputs[0].channel_count > 1 && pr->audio_outputs[0].data32[1] != NULL);
    int was_listening = h->dsp->an.ai_listening;
    float prev[HR_MAX_PARAMS];
    if (was_listening) memcpy(prev, h->dsp->p, sizeof(float) * HR_NUM_PARAMS);
#ifdef HR_RING_BASE
    float ring_prev[HR_RP_COUNT];
    memcpy(ring_prev, h->dsp->p + HR_RING_BASE, sizeof ring_prev);
    h->dsp->rings.offline = atomic_load_explicit(&h->offline, memory_order_relaxed);
#endif
    if (stereo_out) {
      HR_PROCESS(h->dsp, in_l, in_r, out_l, pr->audio_outputs[0].data32[1], n);
    } else {
      /* Safe mono output: process in chunks so out_r never overwrites out_l */
      float tmp_l[256], tmp_r[256];
      uint32_t done = 0;
      while (done < n) {
        uint32_t chunk = (n - done > 256u) ? 256u : (n - done);
        HR_PROCESS(h->dsp, in_l + done, in_r + done, tmp_l, tmp_r, chunk);
        for (uint32_t i = 0; i < chunk; i++) out_l[done + i] = 0.5f * (tmp_l[i] + tmp_r[i]);
        done += chunk;
      }
    }
    if (was_listening && !h->dsp->an.ai_listening) {
      for (int i = 0; i < HR_NUM_PARAMS; i++) {
        if (h->dsp->p[i] != prev[i]) emit_atomic_param(h, pr->out_events, i, h->dsp->p[i]);
      }
    }
#ifdef HR_RING_BASE
    if (h->dsp->rings.changed) { /* the finder wrote what it heard: tell the host */
      h->dsp->rings.changed = 0;
      for (int i = 0; i < HR_RP_COUNT; i++) {
        float v = h->dsp->p[HR_RING_BASE + i];
        if (v != ring_prev[i]) emit_atomic_param(h, pr->out_events, HR_RING_BASE + i, v);
      }
    }
#endif
  } else if (pr->audio_outputs_count > 0 && pr->audio_outputs) {
    /* No usable input (host gave none / NULL channel): output silence, never the stale buffer contents */
    for (uint32_t b = 0; b < pr->audio_outputs_count; b++) {
      const clap_audio_buffer_t *ob = &pr->audio_outputs[b];
      if (!ob->data32) continue;
      for (uint32_t c = 0; c < ob->channel_count; c++)
        if (ob->data32[c]) memset(ob->data32[c], 0, sizeof(float) * n);
    }
  }
  if (h->host_tail && h->host_tail->changed) {
    float t = hr_tail_seconds(h->dsp->p);
    float d = t - h->last_tail_s;
    if (d > 0.125f * h->last_tail_s || -d > 0.125f * h->last_tail_s) {
      h->last_tail_s = t;
      h->host_tail->changed(h->host);
    }
  }
  hr_ftz_leave(fp);
  return CLAP_PROCESS_CONTINUE;
}

static const void *pl_get_extension(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (strcmp(id, CLAP_EXT_PARAMS) == 0) return &ext_params;
  if (strcmp(id, CLAP_EXT_AUDIO_PORTS) == 0) return &ext_audio_ports;
  if (strcmp(id, CLAP_EXT_STATE) == 0) return &ext_state;
  if (strcmp(id, CLAP_EXT_LATENCY) == 0) return &ext_latency;
  if (strcmp(id, CLAP_EXT_TAIL) == 0) return &ext_tail;
#ifdef HR_RING_BASE
  if (strcmp(id, CLAP_EXT_RENDER) == 0) return &ext_render;
#endif
#ifdef __APPLE__
  if (strcmp(id, CLAP_EXT_GUI) == 0) return &ext_gui;
#endif
  return NULL;
}
static void pl_on_main_thread(const clap_plugin_t *p) { (void)p; }

/* ---- Factory ---- */
static uint32_t fac_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *fac_desc(const clap_plugin_factory_t *f, uint32_t i) {
  (void)f; return (i == 0) ? &hr_desc : NULL;
}
static const clap_plugin_t *fac_create(const clap_plugin_factory_t *f, const clap_host_t *host, const char *id) {
  (void)f;
  if (strcmp(id, hr_desc.id) != 0) return NULL;
  hr_plug *h = (hr_plug *)calloc(1, sizeof(hr_plug));
  if (!h) return NULL;
  h->host = host;
  h->plugin.desc = &hr_desc;
  h->plugin.plugin_data = h;
  h->plugin.init = pl_init;
  h->plugin.destroy = pl_destroy;
  h->plugin.activate = pl_activate;
  h->plugin.deactivate = pl_deactivate;
  h->plugin.start_processing = pl_start_processing;
  h->plugin.stop_processing = pl_stop_processing;
  h->plugin.reset = pl_reset;
  h->plugin.process = pl_process;
  h->plugin.get_extension = pl_get_extension;
  h->plugin.on_main_thread = pl_on_main_thread;
  return &h->plugin;
}
static const clap_plugin_factory_t hr_factory = {fac_count, fac_desc, fac_create};

static bool entry_init(const char *p) { (void)p; return true; }
static void entry_deinit(void) {}
static const void *entry_get_factory(const char *id) {
  return strcmp(id, CLAP_PLUGIN_FACTORY_ID) == 0 ? &hr_factory : NULL;
}

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
  CLAP_VERSION_INIT, entry_init, entry_deinit, entry_get_factory
};
