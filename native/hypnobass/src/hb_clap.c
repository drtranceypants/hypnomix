/* HypnoBass v2 — CLAP MPE Instrument (wrapped to VST3 / AUv2 aumu by clap-wrapper). */
#include <clap/clap.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <stdatomic.h>
#include "hb_synth_core.h"

typedef struct {
  clap_plugin_t plugin;
  const clap_host_t *host;
  hb_synth *dsp;
  void *gui;
  float bpm;
  double beat;
  int playing;
  int active; /* main thread */
  /* state_load -> audio thread handoff (seqlock: odd = being written). The audio
   * thread copies the targets into p[]; p_sm[] keeps gliding toward them (no click). */
  float pending[HB_NUM_PARAMS];
  atomic_uint pending_seq, applied_seq;
} hb_plug;

static float main_param(const hb_plug *h, uint32_t id) {
  unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  unsigned got = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
  return want != got ? h->pending[id] : h->dsp->p[id];
}
static void take_pending_state(hb_plug *h, int snap_smoothers) {
  float tmp[HB_NUM_PARAMS];
  unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
  if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
  memcpy(tmp, h->pending, sizeof tmp);
  atomic_thread_fence(memory_order_acquire);
  if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return; /* torn: next block */
  memcpy(h->dsp->p, tmp, sizeof tmp);
  if (snap_smoothers) memcpy(h->dsp->p_sm, tmp, sizeof tmp); /* only while no audio thread runs */
  atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

#ifdef __APPLE__
extern void *hb_gui_create(hb_synth *dsp);
extern void hb_gui_destroy(void *ptr);
extern void hb_gui_get_size(void *ptr, uint32_t *w, uint32_t *h);
extern bool hb_gui_set_size(void *ptr, uint32_t w, uint32_t h);
extern bool hb_gui_set_parent(void *ptr, void *nsview_ptr);
#endif

static const char *features[] = {
  CLAP_PLUGIN_FEATURE_INSTRUMENT, CLAP_PLUGIN_FEATURE_SYNTHESIZER,
  CLAP_PLUGIN_FEATURE_STEREO, NULL
};
static const clap_plugin_descriptor_t desc = {
  CLAP_VERSION_INIT, "org.hypnomix.hypnobass", "HypnoBass", "HypnoMix",
  "https://hypnomix.org", "", "", "2.1.0",
  "MPE Dubstep Super-Synth + 8-Lane Drums + Auto Conductor + Narrow DJ FX Strip", features
};

/* ---- params ---- */
static const char *param_module_for(uint32_t i) {
  if (i <= 3 || (i >= 93 && i <= 96)) return "Push 3 Macros";
  if (i >= 4 && i <= 7) return "MPE 5D";
  if (i >= 8 && i <= 9) return "Voice";
  if (i >= 10 && i <= 17) return "Osc 1";
  if (i >= 18 && i <= 25) return "Osc 2 & Sub";
  if (i >= 26 && i <= 31) return "Filter 1";
  if (i >= 32 && i <= 38) return "Envelopes";
  if (i >= 39 && i <= 46) return "Wobble LFO";
  if (i >= 47 && i <= 51) return "MPE 5D";
  if (i >= 52 && i <= 63) return "Dubstep FX";
  if (i >= 64 && i <= 75) return "Drums & Auto";
  if (i >= 76 && i <= 83) return "DJ Dubstep FX";
  if (i >= 84 && i <= 92) return "HypnoComb";
  if (i >= 97 && i <= 111) return "Dubstep Mode";
  return "DJ Dubstep FX";
}
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return HB_NUM_PARAMS; }
static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i >= HB_NUM_PARAMS) return false;
  memset(info, 0, sizeof *info);
  info->id = (clap_id)hb_param_table[i].id;
  info->flags = CLAP_PARAM_IS_AUTOMATABLE
              | (hb_param_table[i].stepped ? CLAP_PARAM_IS_STEPPED : (CLAP_PARAM_IS_MODULATABLE | CLAP_PARAM_IS_MODULATABLE_PER_NOTE_ID));
  info->min_value = hb_param_table[i].min;
  info->max_value = hb_param_table[i].max;
  info->default_value = hb_param_table[i].def;
  snprintf(info->name, sizeof info->name, "%s", hb_param_table[i].name);
  snprintf(info->module, sizeof info->module, "%s", param_module_for(i));
  return true;
}
static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (id >= HB_NUM_PARAMS) return false;
  *v = main_param(h, id);
  return true;
}
static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t n) {
  (void)p;
  if (id >= HB_NUM_PARAMS || !out || !n) return false;
  hb_param_format((int)id, (double)hb_clampf((float)v, hb_param_table[id].min, hb_param_table[id].max), out, (int)n);
  return true;
}
static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *t, double *v) {
  (void)p;
  if (!t || !v) return false; /* checked before the menu-name strcmp below, which would crash on NULL */
  /* menu parameters: accept the names value_to_text prints ("LUMI Keys (4D)", "1/8T", ...) */
  if (id < HB_NUM_PARAMS && hb_param_table[id].stepped) {
    char name[64];
    int k, lo = (int)hb_param_table[id].min, hi = (int)hb_param_table[id].max;
    for (k = lo; k <= hi; k++) {
      hb_param_format((int)id, (double)k, name, (int)sizeof name);
      if (!strcmp(name, t)) { *v = k; return true; }
    }
  }
  { /* reject non-numeric text instead of atof's silent 0 */
    char *end = NULL; double x;
    if (id >= HB_NUM_PARAMS || !t || !v) return false;
    x = strtod(t, &end);
    if (end == t || !isfinite(x)) return false;
    *v = (double)hb_clampf((float)x, hb_param_table[id].min, hb_param_table[id].max);
    return true;
  }
}

static void apply_event(hb_plug *h, const clap_event_header_t *e) {
  if (e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
  if (e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)e;
    if (pv->param_id < HB_NUM_PARAMS)
      h->dsp->p[pv->param_id] = hb_clampf((float)pv->value, hb_param_table[pv->param_id].min, hb_param_table[pv->param_id].max);
  } else if (e->type == CLAP_EVENT_NOTE_ON) {
    const clap_event_note_t *ne = (const clap_event_note_t *)e;
    hb_note_on(h->dsp, ne->channel, ne->key, (float)ne->velocity, ne->note_id);
  } else if (e->type == CLAP_EVENT_NOTE_OFF) {
    const clap_event_note_t *ne = (const clap_event_note_t *)e;
    hb_note_off(h->dsp, ne->channel, ne->key, (float)ne->velocity, ne->note_id);
  } else if (e->type == CLAP_EVENT_NOTE_CHOKE) {
    const clap_event_note_t *ne = (const clap_event_note_t *)e;
    int i;
    /* CLAP wildcards: choke only the voices this event addresses (note_id / channel / key, -1 = any);
     * a key-only choke (note_id -1) used to silence every voice */
    for (i = 0; i < HB_MAX_VOICES; i++)
      if (h->dsp->voices[i].active && hb_voice_match(&h->dsp->voices[i], ne->note_id, ne->channel, ne->key))
        h->dsp->voices[i].active = 0;
  } else if (e->type == CLAP_EVENT_NOTE_EXPRESSION) {
    const clap_event_note_expression_t *ex = (const clap_event_note_expression_t *)e;
    hb_note_expr(h->dsp, ex->note_id, ex->channel, ex->key, ex->expression_id, (float)ex->value);
  } else if (e->type == CLAP_EVENT_MIDI) {
    const clap_event_midi_t *me = (const clap_event_midi_t *)e;
    hb_midi_event(h->dsp, me->data, 3);
  }
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
  hb_plug *h = (hb_plug *)p->plugin_data; uint32_t i; (void)out;
  take_pending_state(h, !h->active);
  hb_drain_gui_queue(h->dsp);
  if (in) for (i = 0; i < in->size(in); i++) apply_event(h, in->get(in, i));
}
static const clap_plugin_params_t ext_params = {
  params_count, params_get_info, params_get_value, params_value_to_text, params_text_to_value, params_flush
};

/* ---- audio & note ports ---- */
static uint32_t audio_ports_count(const clap_plugin_t *p, bool is_input) { (void)p; return is_input ? 0 : 1; }
static bool audio_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p; if (is_input || i) return false;
  memset(info, 0, sizeof *info);
  info->id = 0; snprintf(info->name, sizeof info->name, "Main Out");
  info->channel_count = 2; info->flags = CLAP_AUDIO_PORT_IS_MAIN;
  info->port_type = CLAP_PORT_STEREO; info->in_place_pair = CLAP_INVALID_ID;
  return true;
}
static const clap_plugin_audio_ports_t ext_audio_ports = {audio_ports_count, audio_ports_get};

static uint32_t note_ports_count(const clap_plugin_t *p, bool is_input) { (void)p; return is_input ? 1 : 0; }
static bool note_ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_note_port_info_t *info) {
  (void)p; if (!is_input || i) return false;
  memset(info, 0, sizeof *info);
  info->id = 0;
  info->supported_dialects = CLAP_NOTE_DIALECT_CLAP | CLAP_NOTE_DIALECT_MIDI | CLAP_NOTE_DIALECT_MIDI_MPE;
  info->preferred_dialect = CLAP_NOTE_DIALECT_CLAP;
  snprintf(info->name, sizeof info->name, "MPE / MIDI In");
  return true;
}
static const clap_plugin_note_ports_t ext_note_ports = {note_ports_count, note_ports_get};

/* ---- Versioned State Save/Load ("HBS2" chunk with {id, value} pairs) ---- */
typedef struct { char magic[4]; uint32_t version; uint32_t count; } hb_state_hdr;
typedef struct { uint32_t id; float value; } hb_state_kv;

static bool write_all(const clap_ostream_t *s, const void *buf, uint64_t len) {
  const char *b = (const char *)buf;
  while (len > 0) { int64_t w = s->write(s, b, len); if (w <= 0) return false; b += w; len -= (uint64_t)w; }
  return true;
}
static bool read_all(const clap_istream_t *s, void *buf, uint64_t len) {
  char *b = (char *)buf;
  while (len > 0) { int64_t r = s->read(s, b, len); if (r <= 0) return false; b += r; len -= (uint64_t)r; }
  return true;
}

static bool state_save(const clap_plugin_t *p, const clap_ostream_t *s) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  hb_state_hdr hdr = {{'H','B','S','2'}, 2u, (uint32_t)HB_NUM_PARAMS};
  int i;
  if (!write_all(s, &hdr, sizeof hdr)) return false;
  for (i = 0; i < HB_NUM_PARAMS; i++) {
    hb_state_kv kv = {(uint32_t)hb_param_table[i].id, main_param(h, (uint32_t)i)};
    if (!write_all(s, &kv, sizeof kv)) return false;
  }
  return true;
}

/* Tell the host that a state load changed values, so its knobs follow. */
static void notify_rescan(const hb_plug *h) {
  const clap_host_params_t *hp;
  if (!h->host || !h->host->get_extension) return;
  hp = (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
  if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
}
static bool state_load(const clap_plugin_t *p, const clap_istream_t *s) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  hb_state_hdr hdr; uint32_t i; unsigned seq;
  float tmp[HB_NUM_PARAMS];
  if (!read_all(s, &hdr, sizeof hdr)) return false;
  if (memcmp(hdr.magic, "HBS2", 4) != 0 || hdr.count > 1024u) return false;
  for (i = 0; i < HB_NUM_PARAMS; i++) tmp[i] = main_param(h, i); /* params missing from the blob keep their value */
  for (i = 0; i < hdr.count; i++) {
    hb_state_kv kv;
    if (!read_all(s, &kv, sizeof kv)) return false;
    if (kv.id < HB_NUM_PARAMS) tmp[kv.id] = hb_clampf(kv.value, hb_param_table[kv.id].min, hb_param_table[kv.id].max);
  }
  /* never write the audio thread's p[] / p_sm[] from here while active */
  seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  if (seq & 1u) seq++;
  atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
  atomic_thread_fence(memory_order_release);
  memcpy(h->pending, tmp, sizeof tmp);
  atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
  if (!h->active) take_pending_state(h, 1);
  notify_rescan(h);
  return true;
}
static const clap_plugin_state_t ext_state = {state_save, state_load};

/* ---- Ableton Push 3 / 8-Encoder Hardware Remote Controls (CLAP_EXT_REMOTE_CONTROLS) ---- */
typedef struct {
  const char *section;
  clap_id page_id;
  const char *name;
  clap_id ids[CLAP_REMOTE_CONTROLS_COUNT];
} hb_rc_page;

static const hb_rc_page kPush3Pages[] = {
  {"Push 3 Live", 100u, "Dubstep Main", {
    HB_P_MACRO1, HB_P_MACRO2, HB_P_MACRO5, HB_P_MACRO6,
    HB_P_MACRO4, HB_P_MACRO7, HB_P_MACRO8, HB_P_MACRO3
  }},
  {"Dubstep", 101u, "Mode & Wobble", {
    HB_P_DUB_MODE, HB_P_DUB_FEEL, HB_P_DUB_MSEG, HB_P_LFO1_DIV,
    HB_P_LFO1_TO_CUTOFF, HB_P_LFO1_TO_WTPOS, HB_P_LFO2_DIV, HB_P_LFO2_AMT
  }},
  {"Synth", 102u, "Osc & Warp", {
    HB_P_OSC1_WT, HB_P_OSC1_POS, HB_P_OSC1_WARP_MODE, HB_P_OSC1_WARP_AMT,
    HB_P_OSC2_RATIO, HB_P_OSC2_FB, HB_P_SUB_LEVEL, HB_P_SUB_DRIVE
  }},
  {"Filter", 103u, "Dual Filter", {
    HB_P_FLT_TYPE, HB_P_FLT_CUTOFF, HB_P_FLT_RES, HB_P_FLT_DRIVE,
    HB_P_FLT2_TYPE, HB_P_FLT2_CUTOFF, HB_P_FLT2_RES, HB_P_FLT_KEYTRACK
  }},
  {"FX Rack", 104u, "Dubstep FX", {
    HB_P_DIST_MODE, HB_P_DIST_DRIVE, HB_P_MB_DIST, HB_P_YOI_CRUSH,
    HB_P_DISPERSER_AMT, HB_P_FREQ_SHIFT, HB_P_RIDDIM_ROOM, HB_P_OTT_DEPTH
  }},
  {"DJ Mode", 105u, "DJ Dubstep FX", {
    HB_P_DJ_K4_AMT, HB_P_DJ_DUB_STYLE, HB_P_DJ_DUB_RATE, HB_P_DJ_DUB_SHAPE,
    HB_P_DJ_DUB_DISP, HB_P_DJ_DUB_OTT, HB_P_DJ_DUB_METAL, HB_P_DJ_DUB_TARGET
  }}
};
#define HB_NUM_RC_PAGES ((uint32_t)(sizeof(kPush3Pages) / sizeof(kPush3Pages[0])))

static uint32_t rc_count(const clap_plugin_t *p) { (void)p; return HB_NUM_RC_PAGES; }
static bool rc_get(const clap_plugin_t *p, uint32_t idx, clap_remote_controls_page_t *page) {
  uint32_t k;
  (void)p;
  if (!page || idx >= HB_NUM_RC_PAGES) return false;
  memset(page, 0, sizeof *page);
  snprintf(page->section_name, sizeof page->section_name, "%s", kPush3Pages[idx].section);
  page->page_id = kPush3Pages[idx].page_id;
  snprintf(page->page_name, sizeof page->page_name, "%s", kPush3Pages[idx].name);
  for (k = 0; k < CLAP_REMOTE_CONTROLS_COUNT; k++) page->param_ids[k] = kPush3Pages[idx].ids[k];
  page->is_for_preset = false;
  return true;
}
static const clap_plugin_remote_controls_t ext_remote_controls = {rc_count, rc_get};

/* ---- Native Cocoa WKWebView GUI extension ---- */
#ifdef __APPLE__
static bool gui_is_api_supported(const clap_plugin_t *p, const char *api, bool is_floating) {
  (void)p; return !is_floating && !strcmp(api, CLAP_WINDOW_API_COCOA);
}
static bool gui_get_preferred_api(const clap_plugin_t *p, const char **api, bool *is_floating) {
  (void)p; *api = CLAP_WINDOW_API_COCOA; *is_floating = false; return true;
}
static bool gui_create(const clap_plugin_t *p, const char *api, bool is_floating) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (is_floating || strcmp(api, CLAP_WINDOW_API_COCOA)) return false;
  if (!h->gui) h->gui = hb_gui_create(h->dsp);
  return h->gui != NULL;
}
static void gui_destroy(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  if (h->gui) { hb_gui_destroy(h->gui); h->gui = NULL; }
}
static bool gui_set_scale(const clap_plugin_t *p, double scale) { (void)p; (void)scale; return false; }
static bool gui_get_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  hb_plug *pl = (hb_plug *)p->plugin_data; hb_gui_get_size(pl->gui, w, h); return true;
}
static bool gui_can_resize(const clap_plugin_t *p) { (void)p; return true; }
static bool gui_get_resize_hints(const clap_plugin_t *p, clap_gui_resize_hints_t *hints) {
  (void)p; memset(hints, 0, sizeof *hints); hints->can_resize_horizontally = true; hints->can_resize_vertically = true; return true;
}
static bool gui_adjust_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  (void)p; if (*w < 920) *w = 920; if (*h < 580) *h = 580; return true;
}
static bool gui_set_size(const clap_plugin_t *p, uint32_t w, uint32_t h) {
  hb_plug *pl = (hb_plug *)p->plugin_data; return hb_gui_set_size(pl->gui, w, h);
}
static bool gui_set_parent(const clap_plugin_t *p, const clap_window_t *win) {
  hb_plug *pl = (hb_plug *)p->plugin_data;
  if (!win || strcmp(win->api, CLAP_WINDOW_API_COCOA)) return false;
  return hb_gui_set_parent(pl->gui, win->cocoa);
}
static bool gui_set_transient(const clap_plugin_t *p, const clap_window_t *win) { (void)p; (void)win; return false; }
static void gui_suggest_title(const clap_plugin_t *p, const char *title) { (void)p; (void)title; }
static bool gui_show(const clap_plugin_t *p) { (void)p; return true; }
static bool gui_hide(const clap_plugin_t *p) { (void)p; return true; }
static const clap_plugin_gui_t ext_gui = {
  gui_is_api_supported, gui_get_preferred_api, gui_create, gui_destroy,
  gui_set_scale, gui_get_size, gui_can_resize, gui_get_resize_hints,
  gui_adjust_size, gui_set_size, gui_set_parent, gui_set_transient,
  gui_suggest_title, gui_show, gui_hide
};
#endif

/* ---- plugin lifecycle ---- */
static bool pl_init(const clap_plugin_t *p) { (void)p; return true; }
static void pl_destroy(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
#ifdef __APPLE__
  if (h->gui) { hb_gui_destroy(h->gui); h->gui = NULL; }
#endif
  free(h->dsp); free(h);
}
static bool pl_activate(const clap_plugin_t *p, double sr, uint32_t mn, uint32_t mx) {
  hb_plug *h = (hb_plug *)p->plugin_data; (void)mn; (void)mx;
  take_pending_state(h, 1);
  h->dsp->sr = (sr > 8000.0 && sr <= 768000.0) ? (float)sr : 44100.f; /* NaN / absurd host rates fall back */
  hb_synth_reset_dsp(h->dsp); /* preserves all user parameters! */
  h->active = 1;
  return true;
}
static void pl_deactivate(const clap_plugin_t *p) { hb_plug *h = (hb_plug *)p->plugin_data; h->active = 0; take_pending_state(h, 1); }
static bool pl_start(const clap_plugin_t *p) { (void)p; return true; }
static void pl_stop(const clap_plugin_t *p) { (void)p; }
static void pl_reset(const clap_plugin_t *p) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  hb_synth_reset_dsp(h->dsp); /* preserves all user parameters (fixes P0 #1)! */
}
static void pl_tick(const clap_plugin_t *p) { (void)p; }

static clap_process_status pl_process_impl(const clap_plugin_t *p, const clap_process_t *pr) {
  hb_plug *h = (hb_plug *)p->plugin_data;
  uint32_t n = pr->frames_count, nev = pr->in_events ? pr->in_events->size(pr->in_events) : 0, ei = 0, pos = 0;
  const clap_event_transport_t *t = pr->transport;
  take_pending_state(h, 0); /* targets only: p_sm[] glides, no click */
  if (t) {
    /* a NaN / Inf / zero tempo keeps the last good one */
    if ((t->flags & CLAP_TRANSPORT_HAS_TEMPO) && isfinite(t->tempo) && t->tempo > 0.0) h->bpm = (float)(t->tempo < 999.0 ? t->tempo : 999.0);
    h->playing = (t->flags & CLAP_TRANSPORT_IS_PLAYING) != 0;
    if (t->flags & CLAP_TRANSPORT_HAS_BEATS_TIMELINE) h->beat = (double)t->song_pos_beats / (double)CLAP_BEATTIME_FACTOR;
  }
  if (pr->audio_outputs_count < 1 || !pr->audio_outputs || !pr->audio_outputs[0].data32 ||
      pr->audio_outputs[0].channel_count < 1 || !pr->audio_outputs[0].data32[0] ||
      (pr->audio_outputs[0].channel_count >= 2 && !pr->audio_outputs[0].data32[1])) {
    /* No usable output: still apply every event, or a note-off in this block is lost (stuck note) */
    for (; ei < nev; ei++) { const clap_event_header_t *e = pr->in_events->get(pr->in_events, ei); if (e) apply_event(h, e); }
    return CLAP_PROCESS_CONTINUE;
  }
  {
    float **out = pr->audio_outputs[0].data32;
    uint32_t ch = pr->audio_outputs[0].channel_count;
    float mono_scratch[512];
    while (pos < n) {
      uint32_t next = n;
      while (ei < nev) {
        const clap_event_header_t *e = pr->in_events->get(pr->in_events, ei);
        if (!e) { ei++; continue; }
        if (e->time <= pos) { apply_event(h, e); ei++; }
        else { next = e->time < n ? e->time : n; break; }
      }
      if (ch >= 2) {
        hb_synth_process(h->dsp, out[0] + pos, out[1] + pos, (int)(next - pos), h->bpm,
                         h->beat + (double)pos * (double)h->bpm / 60.0 / (double)h->dsp->sr, h->playing);
      } else {
        uint32_t rem = next - pos, done = 0;
        while (done < rem) {
          uint32_t blk = rem - done;
          if (blk > 512) blk = 512;
          hb_synth_process(h->dsp, out[0] + pos + done, mono_scratch, (int)blk, h->bpm,
                           h->beat + (double)(pos + done) * (double)h->bpm / 60.0 / (double)h->dsp->sr, h->playing);
          done += blk;
        }
      }
      pos = next;
    }
    /* Events stamped at or past frames_count (or any event in a 0-frame block) still apply: dropping
     * them lost note-offs (stuck notes) and parameter changes */
    for (; ei < nev; ei++) { const clap_event_header_t *e = pr->in_events->get(pr->in_events, ei); if (e) apply_event(h, e); }
  }
  return CLAP_PROCESS_CONTINUE;
}

/* Flush denormals (FZ / FTZ+DAZ) for the duration of the audio callback, then restore the host's mode. */
static clap_process_status pl_process(const clap_plugin_t *p, const clap_process_t *pr) {
  hx_fpstate fp = hx_ftz_enter();
  clap_process_status st = pl_process_impl(p, pr);
  hx_ftz_leave(fp);
  return st;
}

static const void *pl_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &ext_params;
  if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &ext_audio_ports;
  if (!strcmp(id, CLAP_EXT_NOTE_PORTS)) return &ext_note_ports;
  if (!strcmp(id, CLAP_EXT_STATE)) return &ext_state;
  if (!strcmp(id, CLAP_EXT_REMOTE_CONTROLS) || !strcmp(id, CLAP_EXT_REMOTE_CONTROLS_COMPAT)) return &ext_remote_controls;
#ifdef __APPLE__
  if (!strcmp(id, CLAP_EXT_GUI)) return &ext_gui;
#endif
  return NULL;
}

static const clap_plugin_t *create_plugin(const clap_host_t *host) {
  hb_plug *h = (hb_plug *)calloc(1, sizeof *h);
  if (!h) return NULL;
  h->dsp = (hb_synth *)calloc(1, sizeof(hb_synth));
  if (!h->dsp) { free(h); return NULL; }
  hb_synth_init(h->dsp, 44100.f);
  memcpy(h->pending, h->dsp->p, sizeof h->pending);
  atomic_init(&h->pending_seq, 0u); atomic_init(&h->applied_seq, 0u);
  h->host = host; h->bpm = 140.f;
  h->plugin.desc = &desc; h->plugin.plugin_data = h;
  h->plugin.init = pl_init; h->plugin.destroy = pl_destroy;
  h->plugin.activate = pl_activate; h->plugin.deactivate = pl_deactivate;
  h->plugin.start_processing = pl_start; h->plugin.stop_processing = pl_stop;
  h->plugin.reset = pl_reset; h->plugin.process = pl_process;
  h->plugin.get_extension = pl_ext; h->plugin.on_main_thread = pl_tick;
  return &h->plugin;
}

static uint32_t fac_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *fac_desc(const clap_plugin_factory_t *f, uint32_t i) { (void)f; return i == 0 ? &desc : NULL; }
static const clap_plugin_t *fac_create(const clap_plugin_factory_t *f, const clap_host_t *host, const char *id) {
  (void)f; return !strcmp(id, desc.id) ? create_plugin(host) : NULL;
}
static const clap_plugin_factory_t factory = {fac_count, fac_desc, fac_create};
static bool ent_init(const char *path) { (void)path; return true; }
static void ent_deinit(void) {}
static const void *ent_get(const char *id) { return !strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? &factory : NULL; }

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {CLAP_VERSION_INIT, ent_init, ent_deinit, ent_get};
