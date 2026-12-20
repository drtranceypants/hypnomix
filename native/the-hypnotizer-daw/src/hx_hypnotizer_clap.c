/* The Hypnotizer — CLAP entry (wrapped to VST3 / AUv2 by clap-wrapper). */
#include "../../common/hx_compat.h"
#include <clap/clap.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#ifndef _MSC_VER
#include <strings.h>
#endif
#include <math.h>
#include <stdatomic.h>
#include "hx_hypnotizer_core.h"

/* State handoff: state_load (main thread) never writes the audio-thread dsp->p[]
 * while the plugin is active. It fills a seqlock slot that process() takes. */
typedef struct {
  clap_plugin_t plugin;
  const clap_host_t *host;
  const clap_host_tail_t *host_tail;
  hx_hypnotizer *dsp; /* allocated in create(), never in process() */
  float bpm; double beat; int playing;
  int active;                 /* main thread */
  float pending[HX_NUM_PARAMS];
  atomic_uint pending_seq, applied_seq;
  _Atomic float gui_val[HX_NUM_PARAMS];
  _Atomic uint8_t gui_dirty[HX_NUM_PARAMS];
  uint32_t last_tail;         /* audio thread */
  void *gui;                  /* main thread */
} hx_plug;

static const char *features[] = {CLAP_PLUGIN_FEATURE_AUDIO_EFFECT, CLAP_PLUGIN_FEATURE_DISTORTION, CLAP_PLUGIN_FEATURE_FILTER,
                                 CLAP_PLUGIN_FEATURE_DELAY, CLAP_PLUGIN_FEATURE_REVERB, CLAP_PLUGIN_FEATURE_STEREO, NULL};
static const clap_plugin_descriptor_t desc = {
  CLAP_VERSION_INIT, "org.hypnomix.hypnotizer", "The Hypnotizer", "HypnoMix", "https://hypnomix.org", "", "", "1.0.0",
  "6-knob DJ FX: Key Shift, Drive, Filter, Stutter/Dubstep/Pump, Echo, Wash + Auto Mode", features};

/* ---- state handoff helpers ---- */
static float main_param(const hx_plug *h, uint32_t id) {
  unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  unsigned got = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
  return want != got ? h->pending[id] : h->dsp->p[id];
}
static void take_pending_state(hx_plug *h) { /* audio thread, or main thread while inactive */
  float tmp[HX_NUM_PARAMS];
  unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
  if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
  memcpy(tmp, h->pending, sizeof tmp);
  atomic_thread_fence(memory_order_acquire);
  if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return; /* torn: next block */
  memcpy(h->dsp->p, tmp, sizeof tmp);
  atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

/* ---- params ---- */
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return HX_NUM_PARAMS; }
static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i >= HX_NUM_PARAMS) return false;
  memset(info, 0, sizeof *info);
  info->id = i; info->flags = CLAP_PARAM_IS_AUTOMATABLE | (hx_param_table[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
  info->min_value = hx_param_table[i].min; info->max_value = hx_param_table[i].max; info->default_value = hx_param_table[i].def;
  snprintf(info->name, sizeof info->name, "%s", hx_param_table[i].name);
  return true;
}
static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
  hx_plug *h = (hx_plug *)p->plugin_data; if (id >= HX_NUM_PARAMS) return false; *v = main_param(h, id); return true;
}

/* Names for the stepped choices (must match the DSP tables in hx_hypnotizer_core.h). */
static const char *const kOffOn[] = {"Off", "On"};
static const char *const kFilterModes[] = {"Dual", "Band-Pass", "Notch"};
static const char *const kK4Modes[] = {"Stutter", "Dubstep", "Pump"};
static const char *const kStutSync[] = {"Free", "Sync"};
static const char *const kStutDiv[] = {"1/2", "1/4", "1/8", "1/16", "1/32"};
static const char *const kDubDiv[] = {"1/1", "1/2", "1/4", "1/8", "1/16"};
static const char *const kDubReturn[] = {"Beats 1 & 3", "Beat 1"};
static const char *const kPumpDiv[] = {"1/2", "1/4", "1/8"};
static const char *const kEchoDiv[] = {"1/4", "3/16", "1/8", "1/16"};
static const char *const kDubTarget[] = {"Full Mix", "Bass + Drums", "Bass Only", "No Vocals"};
static const char *const kDubStyle[] = {"Classic LP", "Vowel Yoi", "Riddim Comb", "Tearout Shift", "Neuro Notch", "Colour Chord"};
static const char *const kDubShape[] = {"Sine", "Sharkfin", "Yoi Scoop", "Riddim Pluck", "Tearout Gun", "Saw Down"};
static const char *const kDubFeel[]  = {"Straight", "Triplet", "Dotted", "All"};

static const char *const *choice_names(clap_id id, int *count) {
  switch (id) {
    case HX_P_FILTER_MODE: *count = 3; return kFilterModes;
    case HX_P_K4_MODE: *count = 3; return kK4Modes;
    case HX_P_STUT_SYNC: *count = 2; return kStutSync;
    case HX_P_STUT_DIV: *count = 5; return kStutDiv;
    case HX_P_DUB_DIV: *count = 5; return kDubDiv;
    case HX_P_DUB_AUTO_RETURN: *count = 2; return kDubReturn;
    case HX_P_PUMP_DIV: *count = 3; return kPumpDiv;
    case HX_P_ECHO_DIV: *count = 4; return kEchoDiv;
    case HX_P_DUB_TARGET: *count = 4; return kDubTarget;
    case HX_P_DUB_STYLE: *count = 6; return kDubStyle;
    case HX_P_DUB_SHAPE: *count = 6; return kDubShape;
    case HX_P_DUB_FEEL: *count = 4; return kDubFeel;
    case HX_P_STUT_TRIP: case HX_P_AUTO_ON: case HX_P_AUTO_FILTER: case HX_P_AUTO_WASH:
    case HX_P_AUTO_ECHO: case HX_P_AUTO_KNOB4: case HX_P_AUTO_DRIVE: *count = 2; return kOffOn;
    default: *count = 0; return NULL;
  }
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t n) {
  int count = 0; const char *const *names;
  (void)p;
  if (id >= HX_NUM_PARAMS || !out || n == 0) return false;
  /* NaN / Inf / huge values: the double->int conversions below are undefined behaviour outside int range */
  if (!isfinite(v)) v = hx_param_table[id].def;
  else v = (double)hx_clampf((float)v, hx_param_table[id].min, hx_param_table[id].max);
  names = choice_names(id, &count);
  if (names) {
    int i = (int)floor(v - (double)hx_param_table[id].min + 0.5);
    if (i < 0) i = 0;
    if (i >= count) i = count - 1;
    snprintf(out, n, "%s", names[i]);
  } else if (id == HX_P_PITCH) {
    snprintf(out, n, "%+d st", (int)floor(v + 0.5));
  } else if (id == HX_P_ECHO_FREE_MS) {
    if (v <= 1.0) snprintf(out, n, "Sync"); else snprintf(out, n, "%.0f ms", v);
  } else {
    snprintf(out, n, "%.2f", v);
  }
  return true;
}
static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *t, double *v) {
  int count = 0, i; const char *const *names;
  (void)p;
  if (id >= HX_NUM_PARAMS || !t) return false;
  names = choice_names(id, &count);
  for (i = 0; i < count; i++) {
    if (!strcasecmp(t, names[i])) { *v = (double)hx_param_table[id].min + i; return true; }
  }
  if (id == HX_P_ECHO_FREE_MS && !strcasecmp(t, "Sync")) { *v = 0.0; return true; }
  { /* reject non-numeric text (atof's silent 0 would otherwise set the parameter to its minimum) */
    char *end = NULL; double x = strtod(t, &end);
    if (end == t || !isfinite(x)) return false;
    *v = (double)hx_clampf((float)x, hx_param_table[id].min, hx_param_table[id].max);
  }
  return true;
}
#define HX_NARROW_N 256
static void apply_event(hx_plug *h, const clap_event_header_t *e) {
  if (!e) return;
  if (e->space_id == CLAP_CORE_EVENT_SPACE_ID && e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)e;
    /* a NaN / Inf value is dropped (the knob keeps its setting) instead of snapping to the minimum */
    if (pv->param_id < HX_NUM_PARAMS && isfinite(pv->value))
      h->dsp->p[pv->param_id] = hx_clampf((float)pv->value, hx_param_table[pv->param_id].min, hx_param_table[pv->param_id].max);
  }
}
static void drain_gui_params(hx_plug *h, const clap_output_events_t *out) {
  for (uint32_t i = 0; i < HX_NUM_PARAMS; i++) {
    if (atomic_exchange_explicit(&h->gui_dirty[i], 0, memory_order_acq_rel)) {
      float v = atomic_load_explicit(&h->gui_val[i], memory_order_acquire);
      if (!isfinite(v)) continue;
      if (v < hx_param_table[i].min) v = hx_param_table[i].min;
      if (v > hx_param_table[i].max) v = hx_param_table[i].max;
      h->dsp->p[i] = v;
      if (out && out->try_push) {
        clap_event_param_value_t ev;
        memset(&ev, 0, sizeof ev);
        ev.header.size = sizeof ev;
        ev.header.time = 0;
        ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
        ev.header.type = CLAP_EVENT_PARAM_VALUE;
        ev.param_id = i;
        ev.port_index = -1; ev.channel = -1; ev.key = -1; ev.note_id = -1;
        ev.value = (double)v;
        out->try_push(out, &ev.header);
      }
    }
  }
}

static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
  hx_plug *h = (hx_plug *)p->plugin_data; uint32_t i;
  take_pending_state(h);
  if (in) for (i = 0; i < in->size(in); i++) apply_event(h, in->get(in, i));
  drain_gui_params(h, out);
}
static const clap_plugin_params_t ext_params = {params_count, params_get_info, params_get_value, params_value_to_text, params_text_to_value, params_flush};

/* ---- audio ports (1 stereo in / 1 stereo out) ---- */
static uint32_t ports_count(const clap_plugin_t *p, bool is_input) { (void)p; (void)is_input; return 1; }
static bool ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p; if (i) return false;
  memset(info, 0, sizeof *info); info->id = 0; snprintf(info->name, sizeof info->name, is_input ? "In" : "Out");
  info->channel_count = 2; info->flags = CLAP_AUDIO_PORT_IS_MAIN; info->port_type = CLAP_PORT_STEREO; info->in_place_pair = CLAP_INVALID_ID;
  return true;
}
static const clap_plugin_audio_ports_t ext_ports = {ports_count, ports_get};

/* ---- tail: Echo repeats and Wash reverb ring on after the input stops ---- */
#define HX_TAIL_MAX_SEC 60.0
static double tail_seconds(const float *P, float bpm) {
  double t = 0.05; /* pitch-shifter grain + filters */
  int autom = P[HX_P_AUTO_ON] > 0.5f;
  if (P[HX_P_ECHO_MIX] > 0.f || (autom && P[HX_P_AUTO_ECHO] > 0.5f)) {
    static const double eb[4] = {1.0, 0.75, 0.5, 0.25};
    int ed = (int)(P[HX_P_ECHO_DIV] + 0.5f);
    double d, fb = P[HX_P_ECHO_FB];
    if (autom && P[HX_P_AUTO_ECHO] > 0.5f && fb < 0.45) fb = 0.45; /* Auto Echo holds Feedback at 0.45 or more */
    if (ed < 0) ed = 0;
    if (ed > 3) ed = 3;
    d = P[HX_P_ECHO_FREE_MS] > 1.f ? P[HX_P_ECHO_FREE_MS] * 0.001 : eb[ed] * 60.0 / (bpm > 20.f ? bpm : 20.f);
    if (d > 2.0) d = 2.0;
    /* repeats until -60 dB */
    t = fmax(t, fb > 1e-3 ? d * (1.0 + 3.0 / -log10(fb)) : d);
  }
  if (P[HX_P_WASH_MIX] > 0.f || (autom && P[HX_P_AUTO_WASH] > 0.5f)) {
    double dec = P[HX_P_WASH_DECAY];
    if (autom && P[HX_P_AUTO_WASH] > 0.5f && dec < 0.6) dec = 0.6; /* Auto Wash holds Decay at 0.6 or more */
    t = fmax(t, 0.4 * pow(20.0, dec)); /* RT60, as in the FDN */
  }
  return t > HX_TAIL_MAX_SEC ? HX_TAIL_MAX_SEC : t;
}
static uint32_t tail_samples(const hx_plug *h) { return (uint32_t)ceil(tail_seconds(h->dsp->p, h->bpm) * h->dsp->sr); }
static uint32_t tail_get(const clap_plugin_t *p) { return tail_samples((const hx_plug *)p->plugin_data); }
static const clap_plugin_tail_t ext_tail = {tail_get};

/* ---- state: "HXZ" magic header + version + count + floats ----
 * The magic's float bit pattern is a NaN, which a legacy raw-float blob (first value =
 * Key Shift, -12..12) can never contain, so old projects still load. */
#define HX_STATE_MAGIC 0x7FC85A48u
#define HX_STATE_VERSION 1u
static bool write_all(const clap_ostream_t *s, const void *buf, int64_t left) {
  const char *b = (const char *)buf;
  while (left > 0) { int64_t w = s->write(s, b, (uint64_t)left); if (w <= 0) return false; b += w; left -= w; }
  return true;
}
static int64_t read_upto(const clap_istream_t *s, void *buf, int64_t want) {
  char *b = (char *)buf; int64_t got = 0;
  while (got < want) { int64_t r = s->read(s, b + got, (uint64_t)(want - got)); if (r <= 0) break; got += r; }
  return got;
}
static bool state_save(const clap_plugin_t *p, const clap_ostream_t *s) {
  hx_plug *h = (hx_plug *)p->plugin_data; float cur[HX_NUM_PARAMS]; uint32_t hdr[3]; uint32_t i;
  for (i = 0; i < HX_NUM_PARAMS; i++) cur[i] = main_param(h, i);
  hdr[0] = HX_STATE_MAGIC; hdr[1] = HX_STATE_VERSION; hdr[2] = HX_NUM_PARAMS;
  return write_all(s, hdr, sizeof hdr) && write_all(s, cur, sizeof cur);
}
/* Tell the host that a state load changed values, so its knobs follow. */
static void notify_rescan(const hx_plug *h) {
  const clap_host_params_t *hp;
  if (!h->host || !h->host->get_extension) return;
  hp = (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
  if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
}
static bool state_load(const clap_plugin_t *p, const clap_istream_t *s) {
  hx_plug *h = (hx_plug *)p->plugin_data; float tmp[HX_NUM_PARAMS]; uint32_t first = 0, count = HX_NUM_PARAMS, i, have;
  unsigned seq;
  for (i = 0; i < HX_NUM_PARAMS; i++) tmp[i] = hx_param_table[i].def;
  if (read_upto(s, &first, 4) != 4) return false;
  if (first == HX_STATE_MAGIC) {
    uint32_t vc[2];
    if (read_upto(s, vc, sizeof vc) != (int64_t)sizeof vc || vc[0] < 1u || vc[1] == 0u || vc[1] > 4096u) return false;
    count = vc[1];
    have = count < HX_NUM_PARAMS ? count : HX_NUM_PARAMS;
    if (read_upto(s, tmp, (int64_t)(sizeof(float) * have)) != (int64_t)(sizeof(float) * have)) return false;
    for (i = have; i < count; i++) { float skip; if (read_upto(s, &skip, 4) != 4) return false; } /* newer build's extra params */
  } else {
    /* legacy: raw floats (older builds may have saved fewer params; the rest stay default) */
    int64_t got; uint8_t extra = 0; uint32_t n_leg;
    memcpy(&tmp[0], &first, 4);
    got = read_upto(s, &tmp[1], (int64_t)(sizeof(float) * (HX_NUM_PARAMS - 1)));
    if (got < 0 || (got % 4) != 0) return false;
    if (read_upto(s, &extra, 1) > 0) return false; /* reject oversized / random non-legacy streams */
    n_leg = 1u + (uint32_t)(got / 4);
    for (i = 0; i < n_leg; i++) if (!isfinite(tmp[i])) return false;
  }
  for (i = 0; i < HX_NUM_PARAMS; i++) tmp[i] = hx_clampf(tmp[i], hx_param_table[i].min, hx_param_table[i].max);
  /* seqlock write: odd while copying */
  seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  if (seq & 1u) seq++;
  atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
  atomic_thread_fence(memory_order_release);
  memcpy(h->pending, tmp, sizeof tmp);
  atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
  if (!h->active) take_pending_state(h);
  notify_rescan(h);
  return true;
}
static const clap_plugin_state_t ext_state = {state_save, state_load};

/* ---- plugin ---- */
static bool pl_init(const clap_plugin_t *p) {
  hx_plug *h = (hx_plug *)p->plugin_data;
  if (h->host && h->host->get_extension)
    h->host_tail = (const clap_host_tail_t *)h->host->get_extension(h->host, CLAP_EXT_TAIL);
  return true;
}
static void pl_destroy(const clap_plugin_t *p) {
  hx_plug *h = (hx_plug *)p->plugin_data;
#ifdef HX_ENABLE_GUI
  extern void hx_gui_destroy_ctx(void *raw);
  if (h->gui) { hx_gui_destroy_ctx(h->gui); h->gui = NULL; }
#endif
  free(h->dsp);
  free(h);
}
static bool pl_activate(const clap_plugin_t *p, double sr, uint32_t mn, uint32_t mx) {
  hx_plug *h = (hx_plug *)p->plugin_data; float keep[HX_NUM_PARAMS]; (void)mn; (void)mx;
  take_pending_state(h);
  float fsr = (sr > 8000.0 && sr <= 768000.0) ? (float)sr : 48000.0f; /* NaN / 0 / absurd rate: 48 kHz */
  if (fabsf(h->dsp->sr - fsr) < 1.0f) {
    hx_hypnotizer_clear_state(h->dsp);
  } else {
    memcpy(keep, h->dsp->p, sizeof keep); hx_hypnotizer_init(h->dsp, fsr); memcpy(h->dsp->p, keep, sizeof keep);
  }
  h->last_tail = tail_samples(h);
  h->active = 1;
  return true;
}
static void pl_deactivate(const clap_plugin_t *p) { hx_plug *h = (hx_plug *)p->plugin_data; h->active = 0; take_pending_state(h); }
static bool pl_start(const clap_plugin_t *p) { (void)p; return true; }
static void pl_stop(const clap_plugin_t *p) { (void)p; }
/* reset clears delay lines/filters only; the user's knob settings survive (P0-4) */
static void pl_reset(const clap_plugin_t *p) { hx_plug *h = (hx_plug *)p->plugin_data; hx_hypnotizer_clear_state(h->dsp); }
static void pl_tick(const clap_plugin_t *p) { (void)p; }
static clap_process_status pl_process_impl(const clap_plugin_t *p, const clap_process_t *pr) {
  hx_plug *h = (hx_plug *)p->plugin_data;
  uint32_t n = pr->frames_count, nev = pr->in_events ? pr->in_events->size(pr->in_events) : 0, ei = 0, pos = 0;
  const clap_event_transport_t *t = pr->transport;
  const clap_audio_buffer_t *ib = pr->audio_inputs_count ? &pr->audio_inputs[0] : NULL;
  const clap_audio_buffer_t *ob = pr->audio_outputs_count ? &pr->audio_outputs[0] : NULL;
  take_pending_state(h);
  drain_gui_params(h, pr->out_events);
  if (t) {
    /* a NaN / Inf / zero tempo keeps the last good one */
    if ((t->flags & CLAP_TRANSPORT_HAS_TEMPO) && isfinite(t->tempo) && t->tempo > 0.0) h->bpm = (float)(t->tempo < 999.0 ? t->tempo : 999.0);
    h->playing = (t->flags & CLAP_TRANSPORT_IS_PLAYING) != 0;
    if (t->flags & CLAP_TRANSPORT_HAS_BEATS_TIMELINE) h->beat = (double)t->song_pos_beats / (double)CLAP_BEATTIME_FACTOR;
  }
  /* No usable 32-bit stereo output (missing port, NULL buffers, 64-bit only) or an empty block:
   * there is no audio to write, but the parameter events must still land. */
  if (n == 0 || !ob || !ob->data32 || ob->channel_count < 1 || !ob->data32[0]) {
    for (; ei < nev; ei++) apply_event(h, pr->in_events->get(pr->in_events, ei));
    return CLAP_PROCESS_CONTINUE;
  }
  {
    /* A host that hands over fewer than two channels (or no input at all) still gets sound:
     * a mono input feeds both sides, a missing input is silence, a mono output gets the L+R average. */
    float *in[2], *out[2];
    int have_in = ib && ib->data32 && ib->channel_count >= 1 && ib->data32[0], narrow;
    out[0] = ob->data32[0];
    out[1] = (ob->channel_count >= 2 && ob->data32[1]) ? ob->data32[1] : NULL;
    in[0] = have_in ? ib->data32[0] : NULL;
    in[1] = (have_in && ib->channel_count >= 2 && ib->data32[1]) ? ib->data32[1] : in[0];
    narrow = !in[0] || !out[1];
    /* split the block at sample-accurate parameter events */
    while (pos < n) {
      uint32_t next = n;
      while (ei < nev) {
        const clap_event_header_t *e = pr->in_events->get(pr->in_events, ei);
        if (!e) { ei++; continue; }
        if (e->time <= pos) { apply_event(h, e); ei++; } else { next = e->time < n ? e->time : n; break; }
      }
      if (!narrow) {
        hx_hypnotizer_process(h->dsp, in[0] + pos, in[1] + pos, out[0] + pos, out[1] + pos, (int)(next - pos), h->bpm,
                              h->beat + (double)pos * (double)h->bpm / 60.0 / (double)h->dsp->sr, h->playing);
      } else {
        uint32_t q = pos;
        while (q < next) { /* stack scratch only: no allocation on the audio thread */
          float sl[HX_NARROW_N], sr_[HX_NARROW_N], tl[HX_NARROW_N], tr[HX_NARROW_N];
          uint32_t m = next - q > HX_NARROW_N ? HX_NARROW_N : next - q, j;
          for (j = 0; j < m; j++) { sl[j] = in[0] ? in[0][q + j] : 0.f; sr_[j] = in[1] ? in[1][q + j] : 0.f; }
          hx_hypnotizer_process(h->dsp, sl, sr_, tl, tr, (int)m, h->bpm,
                                h->beat + (double)q * (double)h->bpm / 60.0 / (double)h->dsp->sr, h->playing);
          if (out[1]) { memcpy(out[0] + q, tl, m * sizeof(float)); memcpy(out[1] + q, tr, m * sizeof(float)); }
          else for (j = 0; j < m; j++) out[0][q + j] = 0.5f * (tl[j] + tr[j]);
          q += m;
        }
      }
      pos = next;
    }
    /* events stamped at or past the end of the block still take effect (for the next block) */
    for (; ei < nev; ei++) apply_event(h, pr->in_events->get(pr->in_events, ei));
  }
  { /* tell the host when the tail length changes noticeably ([audio-thread] call) */
    uint32_t tl = tail_samples(h);
    if (tl > h->last_tail + h->last_tail / 8u || tl + tl / 8u < h->last_tail) {
      h->last_tail = tl;
      if (h->host_tail && h->host_tail->changed) h->host_tail->changed(h->host);
    }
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
#ifdef HX_ENABLE_GUI
extern void *hx_gui_create_ctx(void *plug_data, const clap_host_t *host);
extern void hx_gui_destroy_ctx(void *raw);
extern bool hx_gui_is_api_supported(const char *api, bool is_floating);
extern bool hx_gui_get_size(void *raw, uint32_t *w, uint32_t *h);
extern bool hx_gui_set_size(void *raw, uint32_t w, uint32_t h);
extern bool hx_gui_set_parent(void *raw, const clap_window_t *window);
extern bool hx_gui_show(void *raw);
extern bool hx_gui_hide(void *raw);

float hx_gui_get_param(void *plug_data, uint32_t id) {
  hx_plug *h = (hx_plug *)plug_data;
  if (!h || id >= HX_NUM_PARAMS) return 0.f;
  if (atomic_load_explicit(&h->gui_dirty[id], memory_order_acquire))
    return atomic_load_explicit(&h->gui_val[id], memory_order_acquire);
  return main_param(h, id);
}
void hx_gui_set_param(void *plug_data, uint32_t id, float value) {
  hx_plug *h = (hx_plug *)plug_data;
  if (!h || id >= HX_NUM_PARAMS || !isfinite(value)) return;
  if (value < hx_param_table[id].min) value = hx_param_table[id].min;
  if (value > hx_param_table[id].max) value = hx_param_table[id].max;
  /* Lock-free per-parameter atomic handoff — never overwrites other host-automated params */
  atomic_store_explicit(&h->gui_val[id], value, memory_order_release);
  atomic_store_explicit(&h->gui_dirty[id], 1, memory_order_release);
  if (!h->active) h->dsp->p[id] = value;
  if (h->host && h->host->get_extension) {
    const clap_host_params_t *hp = (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
    if (hp && hp->request_flush) hp->request_flush(h->host);
  }
}

static bool gui_is_api_supported(const clap_plugin_t *p, const char *api, bool is_floating) {
  (void)p; return hx_gui_is_api_supported(api, is_floating);
}
static bool gui_get_preferred_api(const clap_plugin_t *p, const char **api, bool *is_floating) {
  (void)p; *api = CLAP_WINDOW_API_COCOA; *is_floating = false; return true;
}
static bool gui_create(const clap_plugin_t *p, const char *api, bool is_floating) {
  hx_plug *h = (hx_plug *)p->plugin_data;
  if (!hx_gui_is_api_supported(api, is_floating)) return false;
  if (h->gui) hx_gui_destroy_ctx(h->gui);
  h->gui = hx_gui_create_ctx(h, h->host);
  return h->gui != NULL;
}
static void gui_destroy(const clap_plugin_t *p) {
  hx_plug *h = (hx_plug *)p->plugin_data;
  if (h->gui) { hx_gui_destroy_ctx(h->gui); h->gui = NULL; }
}
static bool gui_set_scale(const clap_plugin_t *p, double scale) { (void)p; (void)scale; return false; }
static bool gui_get_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  hx_plug *hp = (hx_plug *)p->plugin_data; return hx_gui_get_size(hp->gui, w, h);
}
static bool gui_can_resize(const clap_plugin_t *p) { (void)p; return true; }
static bool gui_get_resize_hints(const clap_plugin_t *p, clap_gui_resize_hints_t *hints) {
  (void)p; if (!hints) return false;
  hints->can_resize_horizontally = true; hints->can_resize_vertically = true;
  hints->preserve_aspect_ratio = false; hints->aspect_ratio_width = 780; hints->aspect_ratio_height = 380;
  return true;
}
static bool gui_adjust_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  (void)p; if (w && *w < 640) *w = 640; if (h && *h < 320) *h = 320; return true;
}
static bool gui_set_size(const clap_plugin_t *p, uint32_t w, uint32_t h) {
  hx_plug *hp = (hx_plug *)p->plugin_data; return hx_gui_set_size(hp->gui, w, h);
}
static bool gui_set_parent(const clap_plugin_t *p, const clap_window_t *w) {
  hx_plug *hp = (hx_plug *)p->plugin_data; return hx_gui_set_parent(hp->gui, w);
}
static bool gui_set_transient(const clap_plugin_t *p, const clap_window_t *w) { (void)p; (void)w; return false; }
static void gui_suggest_title(const clap_plugin_t *p, const char *title) { (void)p; (void)title; }
static bool gui_show(const clap_plugin_t *p) { hx_plug *hp = (hx_plug *)p->plugin_data; return hx_gui_show(hp->gui); }
static bool gui_hide(const clap_plugin_t *p) { hx_plug *hp = (hx_plug *)p->plugin_data; return hx_gui_hide(hp->gui); }

static const clap_plugin_gui_t ext_gui = {
  gui_is_api_supported, gui_get_preferred_api, gui_create, gui_destroy, gui_set_scale,
  gui_get_size, gui_can_resize, gui_get_resize_hints, gui_adjust_size, gui_set_size,
  gui_set_parent, gui_set_transient, gui_suggest_title, gui_show, gui_hide
};
#endif

/* ---- Ableton Push 3 Remote Controls for DJ Mode & Dubstep Audio FX ---- */
typedef struct { const char *sec; clap_id id; const char *name; clap_id p[CLAP_REMOTE_CONTROLS_COUNT]; } hx_rc_page;
static const hx_rc_page kHxPush3Pages[] = {
  {"Push 3 DJ", 200u, "DJ Main", {
    HX_P_PITCH, HX_P_DRIVE, HX_P_FILTER, HX_P_K4_AMOUNT,
    HX_P_ECHO_MIX, HX_P_WASH_MIX, HX_P_DUB_MIX, HX_P_AUTO_ON
  }},
  {"Dubstep FX", 201u, "Dubstep Audio", {
    HX_P_DUB_STYLE, HX_P_DUB_SHAPE, HX_P_DUB_DIV, HX_P_DUB_FEEL,
    HX_P_DUB_DISP, HX_P_DUB_OTT, HX_P_DUB_METAL, HX_P_DUB_TARGET
  }}
};
static uint32_t hx_rc_count(const clap_plugin_t *p) { (void)p; return 2u; }
static bool hx_rc_get(const clap_plugin_t *p, uint32_t idx, clap_remote_controls_page_t *pg) {
  uint32_t k; (void)p;
  if (!pg || idx >= 2u) return false;
  memset(pg, 0, sizeof *pg);
  snprintf(pg->section_name, sizeof pg->section_name, "%s", kHxPush3Pages[idx].sec);
  pg->page_id = kHxPush3Pages[idx].id;
  snprintf(pg->page_name, sizeof pg->page_name, "%s", kHxPush3Pages[idx].name);
  for (k = 0; k < CLAP_REMOTE_CONTROLS_COUNT; k++) pg->param_ids[k] = kHxPush3Pages[idx].p[k];
  return true;
}
static const clap_plugin_remote_controls_t ext_remote_controls = {hx_rc_count, hx_rc_get};

static const void *pl_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &ext_params;
  if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &ext_ports;
  if (!strcmp(id, CLAP_EXT_STATE)) return &ext_state;
  if (!strcmp(id, CLAP_EXT_TAIL)) return &ext_tail;
  if (!strcmp(id, CLAP_EXT_REMOTE_CONTROLS) || !strcmp(id, CLAP_EXT_REMOTE_CONTROLS_COMPAT)) return &ext_remote_controls;
#ifdef HX_ENABLE_GUI
  if (!strcmp(id, CLAP_EXT_GUI)) return &ext_gui;
#endif
  return NULL;
}

static const clap_plugin_t *create_plugin(const clap_host_t *host) {
  hx_plug *h = (hx_plug *)calloc(1, sizeof *h);
  if (!h) return NULL;
  h->dsp = (hx_hypnotizer *)calloc(1, sizeof(hx_hypnotizer));
  if (!h->dsp) { free(h); return NULL; }
  hx_hypnotizer_init(h->dsp, 44100.f);
  h->host = host; h->bpm = 120.f;
  memcpy(h->pending, h->dsp->p, sizeof h->pending);
  atomic_init(&h->pending_seq, 0u); atomic_init(&h->applied_seq, 0u);
  h->plugin.desc = &desc; h->plugin.plugin_data = h; h->plugin.init = pl_init; h->plugin.destroy = pl_destroy;
  h->plugin.activate = pl_activate; h->plugin.deactivate = pl_deactivate; h->plugin.start_processing = pl_start;
  h->plugin.stop_processing = pl_stop; h->plugin.reset = pl_reset; h->plugin.process = pl_process;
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
