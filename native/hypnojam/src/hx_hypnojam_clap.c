/*
 * hx_hypnojam_clap.c — HypnoJam: Magenta RealTime 3 (MRT3) Live Accompaniment
 * thin CLAP / VST3 / AUv2 plugin for HypnoDAW, Ableton Live, and REAPER.
 *
 * Audio-thread safe: zero ML work on the audio callback. Streams 48 kHz stereo
 * audio to/from the local `hypnomix-mrt3d` daemon over POSIX shared memory,
 * with built-in windowed-sinc sample-rate conversion (44.1..192 kHz <-> 48 kHz),
 * optional Sidechain input (to prevent feedback loops), and click-free smoothing.
 *
 * Threading (native/README.md three-thread contract):
 *  - The shared-memory segment is opened/mapped ONLY on the main thread
 *    (init, activate, on_main_thread). The audio thread asks for a retry with
 *    host->request_callback() and picks the mapping up through an atomic
 *    release/acquire pointer. process() makes no system calls.
 *  - state_load() hands new values to the audio thread through a seqlock slot.
 */
#include "../../common/hx_compat.h"
#include <clap/clap.h>
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  include <windows.h>
#else
#  include <fcntl.h>
#  include <strings.h>
#  include <sys/mman.h>
#  include <sys/stat.h>
#  include <unistd.h>
#endif

#include "hx_mrt3_shm.h"
#include "hx_jam_resampler.h"

/* ---- Parameters ---- */
enum {
  P_ROLE = 0,          /* 0..7 -> Auto, Bass, Drums, Other, B+D, B+O, D+O, All */
  P_STYLE_PRESET,      /* 0=Custom/WebUI, 1..10 built-in style prompts */
  P_WET_MIX,           /* 0..1 */
  P_DRY_MIX,           /* 0..1 */
  P_INPUT_SOURCE,      /* 0=Main In, 1=Sidechain */
  P_INPUT_GAIN_DB,     /* -24..+12 dB */
  P_MIRROR,            /* 0..1 live_input_style */
  P_CFG_ROLE,          /* -1..6 */
  P_CFG_AUDIO,         /* 0..4 */
  P_CFG_STYLE,         /* 0..4 */
  P_TEMPERATURE,       /* 0.5..1.5 */
  P_SYNC_OFFSET_MS,    /* -80..+200 ms -> -2..+5 frames */
  P_TRANSPORT_MODE,    /* 0=Free Jam, 1=Follow Transport */
  HX_JAM_NUM_PARAMS
};

typedef struct {
  const char *name;
  float min, max, def;
  int stepped;
} hx_param_spec_t;

static const hx_param_spec_t kParams[HX_JAM_NUM_PARAMS] = {
  {"Role",            0.0f,   7.0f,  1.0f, 1}, /* default: Bass */
  {"Style Preset",    0.0f,  10.0f,  1.0f, 1}, /* default: Deep Analog Synth Bass */
  {"Wet Mix",         0.0f,   1.0f,  1.0f, 0},
  {"Dry Mix",         0.0f,   1.0f,  0.0f, 0}, /* 0 by default for aux/sidechain safety */
  {"Input Source",    0.0f,   1.0f,  0.0f, 1}, /* 0=Main, 1=Sidechain */
  {"Input Gain",    -24.0f,  12.0f,  0.0f, 0},
  {"Mirror Style",    0.0f,   1.0f,  0.0f, 0},
  {"Role Strength",  -1.0f,   6.0f,  3.6f, 0},
  {"Audio Follow",    0.0f,   4.0f,  0.6f, 0},
  {"Style Strength",  0.0f,   4.0f,  1.4f, 0},
  {"Creativity",      0.5f,   1.5f,  1.0f, 0},
  {"Sync Offset ms",-80.0f, 200.0f, 60.0f, 0},
  {"Transport Mode",  0.0f,   1.0f,  0.0f, 1}
};

static const char *kRoleNames[8] = {
  "Auto", "Bass", "Drums", "Other",
  "Bass + Drums", "Bass + Other", "Drums + Other", "Full Band"
};

static const int kRoleValues[8] = {
  HX_MRT3_ROLE_AUTO, HX_MRT3_ROLE_BASS, HX_MRT3_ROLE_DRUMS, HX_MRT3_ROLE_OTHER,
  HX_MRT3_ROLE_BASS_DRUMS, HX_MRT3_ROLE_BASS_OTHER, HX_MRT3_ROLE_DRUMS_OTHER, HX_MRT3_ROLE_ALL
};

static const char *kStylePresets[11] = {
  "Custom (Web UI)",
  "deep analog synth bass",
  "crisp acoustic drum kit groove",
  "warm rhodes electric piano chords",
  "funky slap electric bass",
  "lo-fi boom bap hip hop drums",
  "lush atmospheric ambient synth pads",
  "hypnotic acid 303 bassline",
  "walking jazz upright double bass",
  "driving melodic techno percussion",
  "soulful clean electric guitar comping"
};

static inline float clampf(float v, float lo, float hi) {
  if (!isfinite(v)) return lo;
  return v < lo ? lo : (v > hi ? hi : v);
}

static inline float flush_denorm(float x) {
  if (!isfinite(x) || fabsf(x) < 1e-20f) return 0.0f;
  return x;
}

/* ---- Plugin instance ---- */
#define HX_JAM_CHUNK 512u
#define HX_JAM_BATCH 2048u   /* 48 kHz samples collected before one ring write */
#define HX_JAM_PREFETCH 64u    /* 48 kHz samples pulled from the return ring at a time */
#define HX_JAM_SMOOTH_MS 10.0f
#define HX_JAM_ALIVE_SEC 1.5
#define HX_JAM_RETRY_SEC 0.25

typedef struct {
  clap_plugin_t plugin;
  const clap_host_t *host;

  float p[HX_JAM_NUM_PARAMS];   /* audio-thread copy while active */
  double sr;
  int active;                   /* main thread */

  /* state_load -> audio thread handoff (seqlock: odd = being written) */
  float pending[HX_JAM_NUM_PARAMS];
  atomic_uint pending_seq;
  atomic_uint applied_seq;
  _Atomic float gui_val[HX_JAM_NUM_PARAMS];
  _Atomic uint8_t gui_dirty[HX_JAM_NUM_PARAMS];
  uint64_t gui_last_hb;
  int gui_hb_stale_ticks;

  /* Shared memory: mapped/unmapped on the main thread only, published with release */
  const char *shm_name;
  int shm_fd;
#ifdef _WIN32
  void *shm_map;  /* file-mapping handle */
#endif
  _Atomic(hx_mrt3_shm_t *) shm;
  atomic_int attach_wanted;
  void *gui;                    /* main thread */

  /* audio-thread view of the daemon */
  hx_mrt3_shm_t *shm_rt;
  uint64_t last_daemon_hb;
  uint64_t hb_stale_samples;
  int64_t retry_countdown;
  int last_preset_sent;

  /* windowed-sinc SRC (allocated in activate) */
  hx_rs_t rs_in;   /* host -> 48 kHz */
  hx_rs_t rs_out;  /* 48 kHz -> host */
  float batch_L[HX_JAM_BATCH], batch_R[HX_JAM_BATCH];
  uint32_t batch_n;
  float pf_L[HX_JAM_PREFETCH], pf_R[HX_JAM_PREFETCH];
  uint32_t pf_pos, pf_n;
  float under_L, under_R;

  /* per-sample smoothed gains */
  float g_in, g_dry, g_wet;
  float smooth_coeff;

  /* Click-free wet mute ramp when daemon is not running */
  float wet_env;
  float env_coeff;
} hx_jam_plug_t;

#ifdef HX_JAM_TESTING
/* test instrumentation: counts shm/mmap work done while process() is running */
static _Thread_local int hx_jam_tl_in_process;
static int hx_jam_rt_syscalls;
#define HX_JAM_RT_ENTER() (hx_jam_tl_in_process = 1)
#define HX_JAM_RT_LEAVE() (hx_jam_tl_in_process = 0)
#define HX_JAM_SYSCALL_SITE() (hx_jam_rt_syscalls += hx_jam_tl_in_process)
#else
#define HX_JAM_RT_ENTER() ((void)0)
#define HX_JAM_RT_LEAVE() ((void)0)
#define HX_JAM_SYSCALL_SITE() ((void)0)
#endif

/* C1-continuous safety soft clipper: exact identity below the 0.9 knee, then a
 * tanh knee that meets it with equal value and slope and approaches +/-1.0. */
#define HX_JAM_KNEE 0.9f
static inline float hx_jam_softclip(float x) {
  float a = fabsf(x);
  if (a <= HX_JAM_KNEE) return x;
  const float room = 1.0f - HX_JAM_KNEE;
  float y = HX_JAM_KNEE + room * tanhf((a - HX_JAM_KNEE) / room);
  return x < 0.0f ? -y : y;
}

#ifdef _WIN32
/* Windows: a named file mapping stands in for POSIX shared memory ("/name" becomes "Local\\name"). */
static void shm_detach(hx_jam_plug_t *h) { /* main thread, not processing */
  hx_mrt3_shm_t *s = atomic_exchange_explicit(&h->shm, NULL, memory_order_acq_rel);
  HX_JAM_SYSCALL_SITE();
  if (s) UnmapViewOfFile(s);
  if (h->shm_map) {
    CloseHandle((HANDLE)h->shm_map);
    h->shm_map = NULL;
  }
}

static void shm_try_attach(hx_jam_plug_t *h) { /* main thread only */
  atomic_store_explicit(&h->attach_wanted, 0, memory_order_relaxed);
  if (atomic_load_explicit(&h->shm, memory_order_acquire)) return;
  HX_JAM_SYSCALL_SITE();
  const char *name = (h->shm_name && h->shm_name[0] == '/') ? h->shm_name : HX_MRT3_SHM_NAME;
  char wname[300];
  snprintf(wname, sizeof wname, "Local\\%s", name + 1);
  HANDLE map = OpenFileMappingA(FILE_MAP_ALL_ACCESS, FALSE, wname);
  if (!map) return;
  void *ptr = MapViewOfFile(map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(hx_mrt3_shm_t));
  if (!ptr) {
    CloseHandle(map);
    return;
  }
  hx_mrt3_shm_t *s = (hx_mrt3_shm_t *)ptr;
  if (s->magic != HX_MRT3_MAGIC || s->version != HX_MRT3_VERSION) {
    UnmapViewOfFile(ptr);
    CloseHandle(map);
    return;
  }
  h->shm_map = map;
  atomic_store_explicit(&h->shm, s, memory_order_release);
}
#else
static void shm_detach(hx_jam_plug_t *h) { /* main thread, not processing */
  hx_mrt3_shm_t *s = atomic_exchange_explicit(&h->shm, NULL, memory_order_acq_rel);
  HX_JAM_SYSCALL_SITE();
  if (s) munmap(s, sizeof(hx_mrt3_shm_t));
  if (h->shm_fd >= 0) {
    close(h->shm_fd);
    h->shm_fd = -1;
  }
}

static void shm_try_attach(hx_jam_plug_t *h) { /* main thread only */
  atomic_store_explicit(&h->attach_wanted, 0, memory_order_relaxed);
  if (atomic_load_explicit(&h->shm, memory_order_acquire)) return;
  HX_JAM_SYSCALL_SITE();
  const char *name = (h->shm_name && h->shm_name[0] == '/') ? h->shm_name : HX_MRT3_SHM_NAME;
  int fd = shm_open(name, O_RDWR, 0600);
  if (fd < 0) return;
  struct stat st;
  if (fstat(fd, &st) != 0 || (size_t)st.st_size < sizeof(hx_mrt3_shm_t)) {
    close(fd);
    return;
  }
  void *ptr = mmap(NULL, sizeof(hx_mrt3_shm_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  if (ptr == MAP_FAILED) {
    close(fd);
    return;
  }
  hx_mrt3_shm_t *s = (hx_mrt3_shm_t *)ptr;
  if (s->magic != HX_MRT3_MAGIC || s->version != HX_MRT3_VERSION) {
    munmap(ptr, sizeof(hx_mrt3_shm_t));
    close(fd);
    return;
  }
  h->shm_fd = fd;
  atomic_store_explicit(&h->shm, s, memory_order_release);
}
#endif

static void sync_params_to_shm(hx_jam_plug_t *h, hx_mrt3_shm_t *s, int transport_playing) {
  if (!s) return;
  int role_idx = (int)clampf(roundf(h->p[P_ROLE]), 0.0f, 7.0f);
  HX_STORE_RLX(s->target_role, kRoleValues[role_idx]);
  HX_STORE_RLX(s->cfg_role_bits, hx_f32_to_u32(h->p[P_CFG_ROLE]));
  HX_STORE_RLX(s->cfg_audio_bits, hx_f32_to_u32(h->p[P_CFG_AUDIO]));
  HX_STORE_RLX(s->cfg_style_bits, hx_f32_to_u32(h->p[P_CFG_STYLE]));
  HX_STORE_RLX(s->temperature_bits, hx_f32_to_u32(h->p[P_TEMPERATURE]));
  HX_STORE_RLX(s->live_input_style_bits, hx_f32_to_u32(h->p[P_MIRROR]));
  HX_STORE_RLX(s->io_offset_frames_bits, hx_f32_to_u32(h->p[P_SYNC_OFFSET_MS] / 40.0f));

  int follow = (int)roundf(h->p[P_TRANSPORT_MODE]);
  int should_pause = (follow == 1 && !transport_playing) ? 1 : 0;
  HX_STORE_RLX(s->paused, should_pause);

  int preset_idx = (int)clampf(roundf(h->p[P_STYLE_PRESET]), 0.0f, 10.0f);
  if (preset_idx > 0 && preset_idx != h->last_preset_sent) {
    hx_mrt3_write_prompt(s, kStylePresets[preset_idx]);
    h->last_preset_sent = preset_idx;
  } else if (preset_idx == 0) {
    h->last_preset_sent = 0;
  }
}

/* value the main thread should report: a not-yet-applied state load wins */
static float main_param(const hx_jam_plug_t *h, uint32_t id) {
  unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  unsigned got = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
  return want != got ? h->pending[id] : h->p[id];
}

/* audio thread: take a completed state_load, if any */
static void take_pending_state(hx_jam_plug_t *h) {
  unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
  if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
  float tmp[HX_JAM_NUM_PARAMS];
  memcpy(tmp, h->pending, sizeof tmp);
  atomic_thread_fence(memory_order_acquire);
  if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return; /* torn: retry next block */
  memcpy(h->p, tmp, sizeof tmp);
  h->last_preset_sent = -1;
  atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

/* ---- CLAP descriptor ---- */
static const char *kFeatures[] = {
  CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
  CLAP_PLUGIN_FEATURE_STEREO,
  CLAP_PLUGIN_FEATURE_UTILITY,
  NULL
};

static const clap_plugin_descriptor_t kDesc = {
  CLAP_VERSION_INIT,
  "org.hypnomix.hypnojam",
  "HypnoJam (MRT3)",
  "HypnoMix",
  "https://hypnomix.org",
  "", "", "1.0.0",
  "Magenta RealTime 3 (MRT3) Live Audio-to-Audio Accompaniment",
  kFeatures
};

/* ---- Params extension ---- */
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return HX_JAM_NUM_PARAMS; }

static bool params_get_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i >= HX_JAM_NUM_PARAMS) return false;
  memset(info, 0, sizeof(*info));
  info->id = i;
  info->flags = CLAP_PARAM_IS_AUTOMATABLE | (kParams[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
  info->min_value = kParams[i].min;
  info->max_value = kParams[i].max;
  info->default_value = kParams[i].def;
  snprintf(info->name, sizeof(info->name), "%s", kParams[i].name);
  return true;
}

static bool params_get_value(const clap_plugin_t *p, clap_id id, double *v) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  if (id >= HX_JAM_NUM_PARAMS) return false;
  *v = main_param(h, id);
  return true;
}

static bool params_value_to_text(const clap_plugin_t *p, clap_id id, double v, char *out, uint32_t n) {
  (void)p;
  if (!out || n == 0 || id >= HX_JAM_NUM_PARAMS) return false;
  if (id == P_ROLE) {
    int idx = (int)clampf(roundf((float)v), 0.0f, 7.0f);
    snprintf(out, n, "%s", kRoleNames[idx]);
    return true;
  }
  if (id == P_STYLE_PRESET) {
    int idx = (int)clampf(roundf((float)v), 0.0f, 10.0f);
    snprintf(out, n, "%s", kStylePresets[idx]);
    return true;
  }
  if (id == P_INPUT_SOURCE) {
    snprintf(out, n, "%s", v >= 0.5 ? "Sidechain" : "Main In");
    return true;
  }
  if (id == P_TRANSPORT_MODE) {
    snprintf(out, n, "%s", v >= 0.5 ? "Follow Transport" : "Free Jam");
    return true;
  }
  if (id == P_INPUT_GAIN_DB) {
    snprintf(out, n, "%+.1f dB", v);
    return true;
  }
  if (id == P_SYNC_OFFSET_MS) {
    snprintf(out, n, "%+.0f ms", v);
    return true;
  }
  snprintf(out, n, "%.2f", v);
  return true;
}

static bool params_text_to_value(const clap_plugin_t *p, clap_id id, const char *t, double *v) {
  (void)p;
  if (!t || !v) return false;
  /* the named choices must read back to the value that printed them */
  const char *const *names = NULL;
  int count = 0;
  static const char *const kInputs[2] = {"Main In", "Sidechain"};
  static const char *const kTransport[2] = {"Free Jam", "Follow Transport"};
  if (id == P_ROLE) { names = kRoleNames; count = 8; }
  else if (id == P_STYLE_PRESET) { names = kStylePresets; count = 11; }
  else if (id == P_INPUT_SOURCE) { names = kInputs; count = 2; }
  else if (id == P_TRANSPORT_MODE) { names = kTransport; count = 2; }
  for (int i = 0; i < count; ++i) {
    if (!strcasecmp(t, names[i])) { *v = i; return true; }
  }
  if (id >= HX_JAM_NUM_PARAMS) return false;
  char *end = NULL;
  double parsed = strtod(t, &end); /* a trailing unit ("ms", "%", "dB") is ignored */
  if (end == t || !isfinite(parsed)) return false;
  *v = (double)clampf((float)parsed, kParams[id].min, kParams[id].max);
  return true;
}

static void apply_event(hx_jam_plug_t *h, const clap_event_header_t *e) {
  if (!e) return;
  if (e->space_id == CLAP_CORE_EVENT_SPACE_ID && e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)e;
    /* a NaN / Inf automation value is dropped (the knob keeps its setting) instead of snapping to the minimum */
    if (pv->param_id < HX_JAM_NUM_PARAMS && isfinite(pv->value)) {
      h->p[pv->param_id] = clampf((float)pv->value, kParams[pv->param_id].min, kParams[pv->param_id].max);
    }
  }
}

static void drain_gui_params(hx_jam_plug_t *h, const clap_output_events_t *out) {
  for (uint32_t i = 0; i < HX_JAM_NUM_PARAMS; ++i) {
    if (atomic_exchange_explicit(&h->gui_dirty[i], 0, memory_order_acq_rel)) {
      float v = clampf(atomic_load_explicit(&h->gui_val[i], memory_order_acquire), kParams[i].min, kParams[i].max);
      h->p[i] = v;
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
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  take_pending_state(h);
  if (in) {
    for (uint32_t i = 0; i < in->size(in); ++i) apply_event(h, in->get(in, i));
  }
  drain_gui_params(h, out);
}

static const clap_plugin_params_t kExtParams = {
  params_count, params_get_info, params_get_value,
  params_value_to_text, params_text_to_value, params_flush
};

/* ---- Audio ports: Main Stereo In + Sidechain Stereo In -> Main Stereo Out ---- */
static uint32_t ports_count(const clap_plugin_t *p, bool is_input) {
  (void)p;
  return is_input ? 2u : 1u;
}

static bool ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p;
  memset(info, 0, sizeof(*info));
  if (is_input) {
    if (i == 0) {
      info->id = 0;
      snprintf(info->name, sizeof(info->name), "Main In");
      info->channel_count = 2;
      info->flags = CLAP_AUDIO_PORT_IS_MAIN;
      info->port_type = CLAP_PORT_STEREO;
      info->in_place_pair = CLAP_INVALID_ID;
      return true;
    }
    if (i == 1) {
      info->id = 1;
      snprintf(info->name, sizeof(info->name), "Sidechain");
      info->channel_count = 2;
      info->flags = 0; /* auxiliary sidechain */
      info->port_type = CLAP_PORT_STEREO;
      info->in_place_pair = CLAP_INVALID_ID;
      return true;
    }
    return false;
  } else {
    if (i != 0) return false;
    info->id = 0;
    snprintf(info->name, sizeof(info->name), "Out");
    info->channel_count = 2;
    info->flags = CLAP_AUDIO_PORT_IS_MAIN;
    info->port_type = CLAP_PORT_STEREO;
    info->in_place_pair = CLAP_INVALID_ID;
    return true;
  }
}

static const clap_plugin_audio_ports_t kExtPorts = {ports_count, ports_get};

/* ---- State extension ---- */
static bool state_save(const clap_plugin_t *p, const clap_ostream_t *s) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  float cur[HX_JAM_NUM_PARAMS];
  for (uint32_t i = 0; i < HX_JAM_NUM_PARAMS; ++i) cur[i] = main_param(h, i);
  const char *b = (const char *)cur;
  int64_t left = (int64_t)sizeof(cur);
  while (left > 0) {
    int64_t w = s->write(s, b, (uint64_t)left);
    if (w <= 0) return false;
    b += w; left -= w;
  }
  return true;
}

static bool state_load(const clap_plugin_t *p, const clap_istream_t *s) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  float tmp[HX_JAM_NUM_PARAMS];
  char *b = (char *)tmp;
  int64_t left = (int64_t)sizeof(tmp);
  while (left > 0) {
    int64_t r = s->read(s, b, (uint64_t)left);
    if (r <= 0) return false;
    b += r; left -= r;
  }
  /* Reject trailing garbage or out-of-range/NaN random blobs while staying compatible with 52-byte saves. */
  char extra = 0;
  if (s->read(s, &extra, 1u) > 0) return false;
  for (int i = 0; i < HX_JAM_NUM_PARAMS; ++i) {
    if (!isfinite(tmp[i]) || tmp[i] < kParams[i].min - 1e-3f || tmp[i] > kParams[i].max + 1e-3f) return false;
  }
  /* seqlock write: odd while copying, even (release) when complete */
  unsigned seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
  if (seq & 1u) seq++;
  atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
  atomic_thread_fence(memory_order_release);
  for (int i = 0; i < HX_JAM_NUM_PARAMS; ++i) h->pending[i] = clampf(tmp[i], kParams[i].min, kParams[i].max);
  atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
  if (!h->active) take_pending_state(h); /* audio thread not running: apply now */
  /* tell the DAW its copy of the values is stale, or it keeps showing the old ones */
  const clap_host_params_t *hp = (h->host && h->host->get_extension)
    ? (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS) : NULL;
  if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
  return true;
}

static const clap_plugin_state_t kExtState = {state_save, state_load};

/* ---- Tail: material already queued in the 48 kHz return ring plays out after input stops ---- */
static uint32_t tail_get(const clap_plugin_t *p) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  double sec = (double)HX_MRT3_RING_CAP / (double)HX_MRT3_SAMPLE_RATE;
  double lat = (double)(hx_rs_latency_in(&h->rs_in)) / (h->sr > 0.0 ? h->sr : 48000.0) +
               (double)(hx_rs_latency_in(&h->rs_out)) / 48000.0;
  return (uint32_t)ceil((sec + lat) * (h->sr > 0.0 ? h->sr : 48000.0));
}
static const clap_plugin_tail_t kExtTail = {tail_get};

/* ---- Plugin lifecycle ---- */
static bool pl_init(const clap_plugin_t *p) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  shm_try_attach(h);
  return true;
}

static void pl_destroy(const clap_plugin_t *p) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
#ifdef HJ_ENABLE_GUI
  extern void hj_gui_destroy_ctx(void *raw);
  if (h->gui) { hj_gui_destroy_ctx(h->gui); h->gui = NULL; }
#endif
  shm_detach(h);
  hx_rs_free(&h->rs_in);
  hx_rs_free(&h->rs_out);
  free(h);
}

static void reset_rt_state(hx_jam_plug_t *h) {
  hx_rs_reset(&h->rs_in);
  hx_rs_reset(&h->rs_out);
  h->batch_n = 0;
  h->pf_pos = h->pf_n = 0;
  h->under_L = h->under_R = 0.0f;
  h->wet_env = 0.0f;
  h->g_in = powf(10.0f, clampf(h->p[P_INPUT_GAIN_DB], -24.0f, 12.0f) / 20.0f);
  h->g_dry = h->p[P_DRY_MIX];
  h->g_wet = h->p[P_WET_MIX];
  h->hb_stale_samples = 0;
  h->retry_countdown = 0;
}

static bool pl_activate(const clap_plugin_t *p, double sr, uint32_t mn, uint32_t mx) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  (void)mn; (void)mx;
  /* 8 kHz .. 768 kHz; NaN / 0 / negative / Inf / absurd rates run at 48 kHz (an Inf rate made the
   * resampler design convert Inf to int: undefined behaviour and a garbage kernel length) */
  h->sr = (sr >= 8000.0 && sr <= 768000.0) ? sr : 48000.0;
  hx_rs_free(&h->rs_in);
  hx_rs_free(&h->rs_out);
  if (fabs(h->sr - 48000.0) >= 1.0) {
    if (!hx_rs_design(&h->rs_in, h->sr, 48000.0) || !hx_rs_design(&h->rs_out, 48000.0, h->sr)) {
      hx_rs_free(&h->rs_in);
      hx_rs_free(&h->rs_out);
      return false;
    }
  }
  take_pending_state(h);
  h->env_coeff = 1.0f - expf(-1.0f / (0.004f * (float)h->sr));
  h->smooth_coeff = 1.0f - expf(-1.0f / (HX_JAM_SMOOTH_MS * 0.001f * (float)h->sr));
  reset_rt_state(h);
  shm_try_attach(h);
  h->active = 1;
  return true;
}

static void pl_deactivate(const clap_plugin_t *p) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  h->active = 0;
  take_pending_state(h);
}
static bool pl_start(const clap_plugin_t *p) { (void)p; return true; }
static void pl_stop(const clap_plugin_t *p) { (void)p; }
static void pl_reset(const clap_plugin_t *p) {
  reset_rt_state((hx_jam_plug_t *)p->plugin_data);
}
static void pl_on_main_thread(const clap_plugin_t *p) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  if (atomic_load_explicit(&h->attach_wanted, memory_order_relaxed) ||
      !atomic_load_explicit(&h->shm, memory_order_acquire)) {
    shm_try_attach(h);
  }
}

/* ---- Audio callback ---- */
static void flush_in_batch(hx_jam_plug_t *h, hx_mrt3_shm_t *s) {
  if (h->batch_n) {
    hx_mrt3_ring_write(s->in_L, s->in_R, &s->in_write, &s->in_read, h->batch_L, h->batch_R, h->batch_n);
    h->batch_n = 0;
  }
}

static inline void next_out48(hx_jam_plug_t *h, hx_mrt3_shm_t *s, float *l, float *r) {
  if (h->pf_pos >= h->pf_n) {
    h->pf_pos = 0;
    h->pf_n = hx_mrt3_ring_read(s->out_L, s->out_R, &s->out_write, &s->out_read, h->pf_L, h->pf_R, HX_JAM_PREFETCH);
  }
  if (h->pf_pos < h->pf_n) {
    h->under_L = flush_denorm(h->pf_L[h->pf_pos]);
    h->under_R = flush_denorm(h->pf_R[h->pf_pos]);
    h->pf_pos++;
  } else { /* underrun: decay smoothly toward silence */
    h->under_L = flush_denorm(h->under_L * 0.98f);
    h->under_R = flush_denorm(h->under_R * 0.98f);
  }
  *l = h->under_L;
  *r = h->under_R;
}

static void render(hx_jam_plug_t *h, const clap_process_t *pr, hx_mrt3_shm_t *s, int daemon_alive,
                   uint32_t start, uint32_t end) {
  float **main_in = pr->audio_inputs[0].data32;
  float **out = pr->audio_outputs[0].data32;
  int use_sc = (h->p[P_INPUT_SOURCE] >= 0.5f) && (pr->audio_inputs_count >= 2) &&
               pr->audio_inputs[1].data32 && pr->audio_inputs[1].data32[0];
  float **feed = use_sc ? pr->audio_inputs[1].data32 : main_in;
  const float *feed_L = feed[0];
  const float *feed_R = (use_sc ? pr->audio_inputs[1].channel_count : pr->audio_inputs[0].channel_count) >= 2 && feed[1]
                        ? feed[1] : feed_L;
  const float *dry_L = main_in[0];
  const float *dry_R = (pr->audio_inputs[0].channel_count >= 2 && main_in[1]) ? main_in[1] : dry_L;
  float *out_L = out[0];
  float *out_R = (pr->audio_outputs[0].channel_count >= 2 && out[1]) ? out[1] : NULL;

  const float t_in = powf(10.0f, h->p[P_INPUT_GAIN_DB] / 20.0f);
  const float t_dry = h->p[P_DRY_MIX];
  const float t_wet = h->p[P_WET_MIX];
  const float sc = h->smooth_coeff > 0.0f ? h->smooth_coeff : 0.002f;
  const float target_env = daemon_alive ? 1.0f : 0.0f;
  const float env_c = h->env_coeff > 0.0f ? h->env_coeff : 0.005f;
  const int direct = !h->rs_in.ntaps; /* 48 kHz host */

  float wet_L[HX_JAM_CHUNK], wet_R[HX_JAM_CHUNK];
  uint32_t off = start;
  while (off < end) {
    uint32_t chunk = end - off;
    if (chunk > HX_JAM_CHUNK) chunk = HX_JAM_CHUNK;

    /* gains ramp per sample (no zipper); input gain feeds the daemon */
    float gin[HX_JAM_CHUNK];
    for (uint32_t i = 0; i < chunk; ++i) {
      h->g_in += (t_in - h->g_in) * sc;
      gin[i] = h->g_in;
    }

    if (daemon_alive) {
      for (uint32_t i = 0; i < chunk; ++i) {
        float xl = flush_denorm(flush_denorm(feed_L[off + i]) * gin[i]);
        float xr = flush_denorm(flush_denorm(feed_R[off + i]) * gin[i]);
        if (direct) {
          h->batch_L[h->batch_n] = xl;
          h->batch_R[h->batch_n] = xr;
          if (++h->batch_n == HX_JAM_BATCH) flush_in_batch(h, s);
        } else {
          hx_rs_push(&h->rs_in, xl, xr);
          while (hx_rs_ready(&h->rs_in)) {
            float yl, yr;
            hx_rs_emit(&h->rs_in, &yl, &yr);
            h->batch_L[h->batch_n] = flush_denorm(yl);
            h->batch_R[h->batch_n] = flush_denorm(yr);
            if (++h->batch_n == HX_JAM_BATCH) flush_in_batch(h, s);
          }
        }
      }
      flush_in_batch(h, s);

      for (uint32_t i = 0; i < chunk; ++i) {
        float l, r;
        if (direct) {
          next_out48(h, s, &l, &r);
        } else {
          while (!hx_rs_ready(&h->rs_out)) {
            float a, b;
            next_out48(h, s, &a, &b);
            hx_rs_push(&h->rs_out, a, b);
          }
          hx_rs_emit(&h->rs_out, &l, &r);
        }
        wet_L[i] = flush_denorm(l);
        wet_R[i] = flush_denorm(r);
      }
    } else {
      memset(wet_L, 0, sizeof(float) * chunk);
      memset(wet_R, 0, sizeof(float) * chunk);
    }

    for (uint32_t i = 0; i < chunk; ++i) {
      h->wet_env += (target_env - h->wet_env) * env_c;
      h->wet_env = flush_denorm(h->wet_env);
      if (target_env >= 1.0f && fabsf(1.0f - h->wet_env) < 1e-6f) h->wet_env = 1.0f;
      h->g_dry = flush_denorm(h->g_dry + (t_dry - h->g_dry) * sc);
      h->g_wet = flush_denorm(h->g_wet + (t_wet - h->g_wet) * sc);
      float dL = flush_denorm(dry_L[off + i]);
      float dR = flush_denorm(dry_R[off + i]);
      float yL = dL * h->g_dry + wet_L[i] * h->g_wet * h->wet_env;
      float yR = dR * h->g_dry + wet_R[i] * h->g_wet * h->wet_env;
      /* Non-finite guard + C1-continuous soft safety clip + strict denormal flush */
      if (!isfinite(yL)) yL = 0.0f;
      if (!isfinite(yR)) yR = 0.0f;
      out_L[off + i] = flush_denorm(hx_jam_softclip(yL));
      if (out_R) out_R[off + i] = flush_denorm(hx_jam_softclip(yR));
    }
    off += chunk;
  }
}

static clap_process_status pl_process(const clap_plugin_t *p, const clap_process_t *pr) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  uint32_t n = pr->frames_count;
  HX_JAM_RT_ENTER();
  take_pending_state(h);

  const clap_input_events_t *ev = pr->in_events;
  uint32_t nev = ev ? ev->size(ev) : 0u;
  uint32_t ei = 0;

  if (pr->audio_inputs_count < 1 || pr->audio_outputs_count < 1 ||
      !pr->audio_inputs[0].data32 || !pr->audio_inputs[0].data32[0] ||
      !pr->audio_outputs[0].data32 || !pr->audio_outputs[0].data32[0]) {
    /* no usable input: the output buffer would otherwise keep whatever the host left in it */
    if (pr->audio_outputs_count >= 1 && pr->audio_outputs[0].data32)
      for (uint32_t c = 0; c < pr->audio_outputs[0].channel_count; ++c)
        if (pr->audio_outputs[0].data32[c]) memset(pr->audio_outputs[0].data32[c], 0, sizeof(float) * n);
    for (; ei < nev; ++ei) apply_event(h, ev->get(ev, ei));
  drain_gui_params(h, pr->out_events);
    HX_JAM_RT_LEAVE();
    return CLAP_PROCESS_CONTINUE;
  }

  int transport_playing = 1;
  if (pr->transport) transport_playing = (pr->transport->flags & CLAP_TRANSPORT_IS_PLAYING) != 0;

  /* Pick up a mapping published by the main thread; never map here. */
  hx_mrt3_shm_t *s = atomic_load_explicit(&h->shm, memory_order_acquire);
  if (s != h->shm_rt) {
    h->shm_rt = s;
    h->hb_stale_samples = 0;
    if (s) h->last_daemon_hb = HX_LOAD_RLX(s->daemon_heartbeat);
  }
  if (!s) {
    h->retry_countdown -= (int64_t)n;
    if (h->retry_countdown <= 0) {
      h->retry_countdown = (int64_t)(HX_JAM_RETRY_SEC * h->sr);
      atomic_store_explicit(&h->attach_wanted, 1, memory_order_relaxed);
      if (h->host && h->host->request_callback) h->host->request_callback(h->host); /* [thread-safe] */
    }
  }

  int daemon_alive = 0;
  if (s) {
    HX_FETCH_ADD(s->plugin_heartbeat, 1u);
    uint64_t hb = HX_LOAD_RLX(s->daemon_heartbeat);
    int st = HX_LOAD_RLX(s->daemon_state);
    if (hb != h->last_daemon_hb) {
      h->last_daemon_hb = hb;
      h->hb_stale_samples = 0;
    } else {
      h->hb_stale_samples += n;
    }
    /* alive if running and the heartbeat moved within ~1.5 s, whatever the block size */
    daemon_alive = (st == HX_MRT3_STATE_RUNNING) && ((double)h->hb_stale_samples < HX_JAM_ALIVE_SEC * h->sr);
  }

  /* sample-accurate: split the block at every parameter event */
  uint32_t pos = 0;
  while (pos < n) {
    uint32_t end = n;
    while (ei < nev) {
      const clap_event_header_t *e = ev->get(ev, ei);
      if (!e) { ++ei; continue; }
      if (e->time > pos) { if (e->time < end) end = e->time; break; }
      apply_event(h, e);
      ++ei;
    }
    render(h, pr, s, daemon_alive, pos, end);
    pos = end;
  }
  for (; ei < nev; ++ei) apply_event(h, ev->get(ev, ei));
  drain_gui_params(h, pr->out_events);

  if (s) sync_params_to_shm(h, s, transport_playing);
  HX_JAM_RT_LEAVE();
  return CLAP_PROCESS_CONTINUE;
}

#ifdef HJ_ENABLE_GUI
extern void *hj_gui_create_ctx(void *plug_data, const clap_host_t *host);
extern void hj_gui_destroy_ctx(void *raw);
extern bool hj_gui_is_api_supported(const char *api, bool is_floating);
extern bool hj_gui_get_size(void *raw, uint32_t *w, uint32_t *h);
extern bool hj_gui_set_size(void *raw, uint32_t w, uint32_t h);
extern bool hj_gui_set_parent(void *raw, const clap_window_t *window);
extern bool hj_gui_show(void *raw);
extern bool hj_gui_hide(void *raw);

float hj_gui_get_param(void *plug_data, uint32_t id) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)plug_data;
  if (!h || id >= HX_JAM_NUM_PARAMS) return 0.f;
  if (atomic_load_explicit(&h->gui_dirty[id], memory_order_acquire))
    return atomic_load_explicit(&h->gui_val[id], memory_order_acquire);
  return main_param(h, id);
}
void hj_gui_set_param(void *plug_data, uint32_t id, float value) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)plug_data;
  if (!h || id >= HX_JAM_NUM_PARAMS || !isfinite(value)) return;
  value = clampf(value, kParams[id].min, kParams[id].max);
  atomic_store_explicit(&h->gui_val[id], value, memory_order_release);
  atomic_store_explicit(&h->gui_dirty[id], 1, memory_order_release);
  if (!h->active) h->p[id] = value;
  if (h->host && h->host->get_extension) {
    const clap_host_params_t *hp = (const clap_host_params_t *)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
    if (hp && hp->request_flush) hp->request_flush(h->host);
  }
}
int hj_gui_daemon_alive(void *plug_data) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)plug_data;
  if (!h) return 0;
  hx_mrt3_shm_t *s = atomic_load_explicit(&h->shm, memory_order_acquire);
  if (!s) return 0;
  uint64_t hb = atomic_load_explicit(&s->daemon_heartbeat, memory_order_acquire);
  if (hb == 0) return 0;
  if (hb != h->gui_last_hb) {
    h->gui_last_hb = hb;
    h->gui_hb_stale_ticks = 0;
    return 1;
  }
  /* At 10 Hz GUI tick, 15 ticks = 1.5 s stale threshold matching HX_JAM_ALIVE_SEC */
  if (h->gui_hb_stale_ticks < 20) h->gui_hb_stale_ticks++;
  return h->gui_hb_stale_ticks < 15 ? 1 : 0;
}

static bool gui_is_api_supported(const clap_plugin_t *p, const char *api, bool is_floating) {
  (void)p; return hj_gui_is_api_supported(api, is_floating);
}
static bool gui_get_preferred_api(const clap_plugin_t *p, const char **api, bool *is_floating) {
  (void)p; *api = CLAP_WINDOW_API_COCOA; *is_floating = false; return true;
}
static bool gui_create(const clap_plugin_t *p, const char *api, bool is_floating) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  if (!hj_gui_is_api_supported(api, is_floating)) return false;
  if (h->gui) hj_gui_destroy_ctx(h->gui);
  h->gui = hj_gui_create_ctx(h, h->host);
  return h->gui != NULL;
}
static void gui_destroy(const clap_plugin_t *p) {
  hx_jam_plug_t *h = (hx_jam_plug_t *)p->plugin_data;
  if (h->gui) { hj_gui_destroy_ctx(h->gui); h->gui = NULL; }
}
static bool gui_set_scale(const clap_plugin_t *p, double scale) { (void)p; (void)scale; return false; }
static bool gui_get_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  hx_jam_plug_t *hp = (hx_jam_plug_t *)p->plugin_data; return hj_gui_get_size(hp->gui, w, h);
}
static bool gui_can_resize(const clap_plugin_t *p) { (void)p; return true; }
static bool gui_get_resize_hints(const clap_plugin_t *p, clap_gui_resize_hints_t *hints) {
  (void)p; if (!hints) return false;
  hints->can_resize_horizontally = true; hints->can_resize_vertically = true;
  hints->preserve_aspect_ratio = false; hints->aspect_ratio_width = 740; hints->aspect_ratio_height = 380;
  return true;
}
static bool gui_adjust_size(const clap_plugin_t *p, uint32_t *w, uint32_t *h) {
  (void)p; if (w && *w < 620) *w = 620; if (h && *h < 320) *h = 320; return true;
}
static bool gui_set_size(const clap_plugin_t *p, uint32_t w, uint32_t h) {
  hx_jam_plug_t *hp = (hx_jam_plug_t *)p->plugin_data; return hj_gui_set_size(hp->gui, w, h);
}
static bool gui_set_parent(const clap_plugin_t *p, const clap_window_t *w) {
  hx_jam_plug_t *hp = (hx_jam_plug_t *)p->plugin_data; return hj_gui_set_parent(hp->gui, w);
}
static bool gui_set_transient(const clap_plugin_t *p, const clap_window_t *w) { (void)p; (void)w; return false; }
static void gui_suggest_title(const clap_plugin_t *p, const char *title) { (void)p; (void)title; }
static bool gui_show(const clap_plugin_t *p) { hx_jam_plug_t *hp = (hx_jam_plug_t *)p->plugin_data; return hj_gui_show(hp->gui); }
static bool gui_hide(const clap_plugin_t *p) { hx_jam_plug_t *hp = (hx_jam_plug_t *)p->plugin_data; return hj_gui_hide(hp->gui); }

static const clap_plugin_gui_t kExtGui = {
  gui_is_api_supported, gui_get_preferred_api, gui_create, gui_destroy, gui_set_scale,
  gui_get_size, gui_can_resize, gui_get_resize_hints, gui_adjust_size, gui_set_size,
  gui_set_parent, gui_set_transient, gui_suggest_title, gui_show, gui_hide
};
#endif

static const void *pl_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &kExtParams;
  if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &kExtPorts;
  if (!strcmp(id, CLAP_EXT_STATE)) return &kExtState;
  if (!strcmp(id, CLAP_EXT_TAIL)) return &kExtTail;
#ifdef HJ_ENABLE_GUI
  if (!strcmp(id, CLAP_EXT_GUI)) return &kExtGui;
#endif
  return NULL;
}

/* ---- CLAP factory & entry ---- */
static uint32_t fac_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *fac_desc(const clap_plugin_factory_t *f, uint32_t i) {
  (void)f;
  return i == 0 ? &kDesc : NULL;
}

static const clap_plugin_t *fac_create(const clap_plugin_factory_t *f, const clap_host_t *host, const char *id) {
  (void)f;
  if (!clap_version_is_compatible(host->clap_version) || strcmp(id, kDesc.id) != 0) return NULL;
  hx_jam_plug_t *h = (hx_jam_plug_t *)calloc(1, sizeof(*h));
  if (!h) return NULL;
  h->host = host;
  h->sr = 48000.0;
  h->env_coeff = 1.0f - expf(-1.0f / (0.004f * 48000.0f));
  h->smooth_coeff = 1.0f - expf(-1.0f / (HX_JAM_SMOOTH_MS * 0.001f * 48000.0f));
  const char *env_shm = getenv("HYPNOMIX_MRT3_SHM");
  h->shm_name = (env_shm && env_shm[0] == '/') ? env_shm : HX_MRT3_SHM_NAME;
  h->shm_fd = -1;
  atomic_init(&h->shm, NULL);
  atomic_init(&h->attach_wanted, 0);
  atomic_init(&h->pending_seq, 0u);
  atomic_init(&h->applied_seq, 0u);
  h->last_preset_sent = -1;
  for (int i = 0; i < HX_JAM_NUM_PARAMS; ++i) h->p[i] = h->pending[i] = kParams[i].def;
  h->g_in = 1.0f;
  h->g_dry = kParams[P_DRY_MIX].def;
  h->g_wet = kParams[P_WET_MIX].def;

  h->plugin.desc = &kDesc;
  h->plugin.plugin_data = h;
  h->plugin.init = pl_init;
  h->plugin.destroy = pl_destroy;
  h->plugin.activate = pl_activate;
  h->plugin.deactivate = pl_deactivate;
  h->plugin.start_processing = pl_start;
  h->plugin.stop_processing = pl_stop;
  h->plugin.reset = pl_reset;
  h->plugin.process = pl_process;
  h->plugin.get_extension = pl_ext;
  h->plugin.on_main_thread = pl_on_main_thread;
  return &h->plugin;
}

static const clap_plugin_factory_t kFactory = {fac_count, fac_desc, fac_create};
static bool entry_init(const char *path) { (void)path; return true; }
static void entry_deinit(void) {}
static const void *entry_get_factory(const char *id) {
  return !strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? &kFactory : NULL;
}

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
  CLAP_VERSION_INIT, entry_init, entry_deinit, entry_get_factory
};
