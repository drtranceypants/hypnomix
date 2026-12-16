/*
 * The Hypnotizer CLAP glue regression tests (Dec 12 ratchet):
 *  - reset() clears DSP state but keeps user params (P0-4: Drive 0.80, Echo Wet 0.60 survive)
 *  - hx_clampf(NaN) never returns NaN; NaN automation stores a finite value
 *  - value_to_text names for stepped params, and text_to_value reads them back
 *  - CLAP_EXT_TAIL follows Echo / Wash settings
 *  - versioned state save/load, legacy raw-float blobs, blobs from a newer build
 *  - state_load while active never writes dsp->p directly; process() takes it
 * Build: cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hypnotizer_clap.c -lm
 */
#include <assert.h>
#include <stdio.h>
#include "hx_hypnotizer_clap.c"

static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int g_rescans = 0, g_tail_changed = 0;
static void host_rescan(const clap_host_t *h, clap_param_rescan_flags f) { (void)h; (void)f; g_rescans++; }
static void host_clear(const clap_host_t *h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void host_req_flush(const clap_host_t *h) { (void)h; }
static const clap_host_params_t kHostParams = {host_rescan, host_clear, host_req_flush};
static void host_tail_changed(const clap_host_t *h) { (void)h; g_tail_changed++; }
static const clap_host_tail_t kHostTail = {host_tail_changed};
static const void *host_ext(const clap_host_t *h, const char *id) {
  (void)h;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &kHostParams;
  if (!strcmp(id, CLAP_EXT_TAIL)) return &kHostTail;
  return NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static uint32_t ev_size(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) { (void)l; (void)i; return NULL; }

typedef struct { char buf[4096]; size_t n, pos; } mem_t;
static int64_t mem_write(const clap_ostream_t *s, const void *b, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; if (m->n + n > sizeof m->buf) return -1; memcpy(m->buf + m->n, b, n); m->n += n; return (int64_t)n;
}
static int64_t mem_read(const clap_istream_t *s, void *b, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; size_t left = m->n - m->pos; if (n > left) n = left; memcpy(b, m->buf + m->pos, n); m->pos += n; return (int64_t)n;
}

static clap_host_t host;
static float inL[512], inR[512], oL[512], oR[512];
static void run(const clap_plugin_t *pl, uint32_t n) {
  float *ip[2] = {inL, inR}, *op[2] = {oL, oR};
  clap_audio_buffer_t ib = {ip, NULL, 2, 0, 0}, ob = {op, NULL, 2, 0, 0};
  clap_input_events_t ie = {NULL, ev_size, ev_get};
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  pr.frames_count = n; pr.audio_inputs = &ib; pr.audio_inputs_count = 1; pr.audio_outputs = &ob; pr.audio_outputs_count = 1;
  pr.in_events = &ie;
  assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
}

/* --- Dec 16 audit helpers: a process() call with real events, a transport and any channel layout --- */
static clap_event_param_value_t g_ev[8]; static uint32_t g_nev = 0;
static uint32_t evl_size(const clap_input_events_t *l) { (void)l; return g_nev; }
static const clap_event_header_t *evl_get(const clap_input_events_t *l, uint32_t i) { (void)l; return i < g_nev ? &g_ev[i].header : NULL; }
static void ev_add(uint32_t time, clap_id id, double v) {
  clap_event_param_value_t *e = &g_ev[g_nev++]; memset(e, 0, sizeof *e);
  e->header.size = sizeof *e; e->header.time = time; e->header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->header.type = CLAP_EVENT_PARAM_VALUE;
  e->param_id = id; e->value = v; e->note_id = -1; e->port_index = -1; e->channel = -1; e->key = -1;
}
/* in_ch / out_ch: 2 = stereo, 1 = mono, 0 = port present with no channels, -1 = no port, -2 = NULL data32 */
static clap_process_status run_ex(const clap_plugin_t *pl, uint32_t n, int in_ch, int out_ch, const clap_event_transport_t *tr) {
  float *ip[2] = {inL, inR}, *op[2] = {oL, oR};
  clap_audio_buffer_t ib = {ip, NULL, in_ch > 0 ? (uint32_t)in_ch : 0, 0, 0}, ob = {op, NULL, out_ch > 0 ? (uint32_t)out_ch : 0, 0, 0};
  clap_input_events_t ie = {NULL, evl_size, evl_get};
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  if (in_ch == -2) ib.data32 = NULL;
  if (out_ch == -2) ob.data32 = NULL;
  pr.frames_count = n; pr.transport = tr;
  pr.audio_inputs = &ib; pr.audio_inputs_count = in_ch == -1 ? 0 : 1;
  pr.audio_outputs = &ob; pr.audio_outputs_count = out_ch == -1 ? 0 : 1;
  pr.in_events = &ie;
  { clap_process_status st = pl->process(pl, &pr); g_nev = 0; return st; }
}
static int buf_finite(const float *b, int n) { int i; for (i = 0; i < n; i++) if (!isfinite(b[i])) return 0; return 1; }
static double buf_energy(const float *b, int n) { double e = 0; int i; for (i = 0; i < n; i++) e += (double)b[i] * b[i]; return e; }

int main(void) {
  const clap_plugin_factory_t *fac;
  const clap_plugin_t *pl;
  hx_plug *h;
  memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION; host.name = "HxClapTest"; host.get_extension = host_ext;
  host.request_restart = host_noop; host.request_process = host_noop; host.request_callback = host_noop;
  fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  pl = fac->create_plugin(fac, &host, desc.id);
  assert(pl && pl->init(pl));
  h = (hx_plug *)pl->plugin_data;
  assert(pl->activate(pl, 48000.0, 32, 512));

  printf("reset keeps params\n");
  {
    int i;
    h->dsp->p[HX_P_DRIVE] = 0.80f; h->dsp->p[HX_P_ECHO_MIX] = 0.60f; h->dsp->p[HX_P_ECHO_FB] = 0.7f;
    for (i = 0; i < 512; i++) inL[i] = inR[i] = (i == 0) ? 0.8f : 0.f;
    run(pl, 512);
    pl->reset(pl);
    CHECK(h->dsp->p[HX_P_DRIVE] == 0.80f, "Drive after reset = %g (want 0.80)", (double)h->dsp->p[HX_P_DRIVE]);
    CHECK(h->dsp->p[HX_P_ECHO_MIX] == 0.60f, "Echo Wet after reset = %g (want 0.60)", (double)h->dsp->p[HX_P_ECHO_MIX]);
    CHECK(h->dsp->p[HX_P_ECHO_FB] == 0.7f, "Echo Feedback after reset changed");
    { /* state really cleared: echo buffer is silent after reset */
      int k, nz = 0; for (k = 0; k < HX_ECHO_N; k++) if (h->dsp->e_buf[0][k] != 0.f) nz++;
      CHECK(nz == 0, "echo buffer not cleared by reset (%d nonzero)", nz);
    }
    CHECK(h->dsp->sr == 48000.f, "reset changed sample rate");
  }

  printf("NaN clamp\n");
  {
    float nanv = NAN; double v = 0;
    float c = hx_clampf(nanv, 0.f, 1.f);
    CHECK(c == c && c == 0.f, "hx_clampf(NaN) = %g", (double)c);
    CHECK(hx_clampf(INFINITY, 0.f, 1.f) == 1.f && hx_clampf(-INFINITY, 0.f, 1.f) == 0.f, "inf clamp");
    {
      clap_event_param_value_t ev; memset(&ev, 0, sizeof ev);
      ev.header.size = sizeof ev; ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID; ev.header.type = CLAP_EVENT_PARAM_VALUE;
      ev.param_id = HX_P_FILTER; ev.value = NAN;
      apply_event(h, &ev.header);
      ext_params.get_value(pl, HX_P_FILTER, &v);
      CHECK(v == v, "NaN automation stored NaN");
    }
  }

  printf("value_to_text names\n");
  {
    static const struct { clap_id id; double v; const char *want; } cases[] = {
      {HX_P_FILTER_MODE, 1, "Band-Pass"}, {HX_P_K4_MODE, 2, "Pump"}, {HX_P_STUT_DIV, 4, "1/32"},
      {HX_P_DUB_DIV, 0, "1/1"}, {HX_P_ECHO_DIV, 1, "3/16"}, {HX_P_PUMP_DIV, 2, "1/8"},
      {HX_P_STUT_SYNC, 1, "Sync"}, {HX_P_DUB_TARGET, 3, "No Vocals"}, {HX_P_AUTO_ON, 1, "On"},
      {HX_P_DUB_AUTO_RETURN, 0, "Beats 1 & 3"}, {HX_P_PITCH, -7, "-7 st"}, {HX_P_ECHO_FREE_MS, 0, "Sync"},
      {HX_P_ECHO_FREE_MS, 375, "375 ms"}};
    size_t i; char buf[64];
    for (i = 0; i < sizeof cases / sizeof cases[0]; i++) {
      double back = -99;
      ext_params.value_to_text(pl, cases[i].id, cases[i].v, buf, sizeof buf);
      CHECK(!strcmp(buf, cases[i].want), "param %u value %g -> '%s' (want '%s')", cases[i].id, cases[i].v, buf, cases[i].want);
      ext_params.text_to_value(pl, cases[i].id, buf, &back);
      CHECK(fabs(back - cases[i].v) < 1e-9, "'%s' reads back as %g (want %g)", buf, back, cases[i].v);
    }
    /* every stepped param prints a name or a number for every step, never an empty string */
    for (i = 0; i < HX_NUM_PARAMS; i++) {
      double v;
      if (!hx_param_table[i].stepped) continue;
      for (v = hx_param_table[i].min; v <= hx_param_table[i].max; v += 1.0) {
        buf[0] = 0; ext_params.value_to_text(pl, (clap_id)i, v, buf, sizeof buf);
        CHECK(buf[0] != 0, "empty text for param %zu", i);
      }
    }
  }

  printf("tail\n");
  {
    const clap_plugin_tail_t *tl = (const clap_plugin_tail_t *)pl->get_extension(pl, CLAP_EXT_TAIL);
    CHECK(tl != NULL, "no CLAP_EXT_TAIL");
    if (tl) {
      uint32_t t0, t1, t2;
      int c0;
      h->dsp->p[HX_P_ECHO_MIX] = 0.f; h->dsp->p[HX_P_WASH_MIX] = 0.f; h->dsp->p[HX_P_AUTO_ON] = 0.f;
      t0 = tl->get(pl);
      h->dsp->p[HX_P_WASH_MIX] = 0.5f; h->dsp->p[HX_P_WASH_DECAY] = 1.f;
      t1 = tl->get(pl);
      h->dsp->p[HX_P_ECHO_MIX] = 0.5f; h->dsp->p[HX_P_ECHO_FB] = 0.95f; h->dsp->p[HX_P_ECHO_FREE_MS] = 1900.f;
      t2 = tl->get(pl);
      CHECK(t0 < 48000u / 10u, "dry tail %u samples", t0);
      CHECK(t1 >= (uint32_t)(7.9 * 48000) && t1 <= (uint32_t)(8.1 * 48000), "wash tail %u (want ~8 s)", t1);
      CHECK(t2 == (uint32_t)(60.0 * 48000), "long echo tail %u (want 60 s cap)", t2);
      c0 = g_tail_changed;
      run(pl, 64);
      CHECK(g_tail_changed == c0 + 1, "host tail.changed not called when the tail grew");
      run(pl, 64);
      CHECK(g_tail_changed == c0 + 1, "host tail.changed called without a change");
      printf("  tail dry %u, wash %u, echo %u samples\n", t0, t1, t2);
    }
  }

  printf("state\n");
  {
    mem_t m; clap_ostream_t os = {&m, mem_write}; clap_istream_t is = {&m, mem_read};
    float before;
    uint32_t magic;
    memset(&m, 0, sizeof m);
    h->dsp->p[HX_P_DRIVE] = 0.33f; h->dsp->p[HX_P_DUB_TARGET] = 2.f;
    CHECK(ext_state.save(pl, &os), "save failed");
    memcpy(&magic, m.buf, 4);
    CHECK(magic == HX_STATE_MAGIC && m.n == 12 + sizeof(float) * HX_NUM_PARAMS, "header/size wrong (%zu bytes)", m.n);
    h->dsp->p[HX_P_DRIVE] = 0.f; h->dsp->p[HX_P_DUB_TARGET] = 0.f;
    before = h->dsp->p[HX_P_DRIVE];
    m.pos = 0;
    CHECK(ext_state.load(pl, &is), "versioned load failed");
    CHECK(h->dsp->p[HX_P_DRIVE] == before, "state_load wrote dsp->p while active");
    {
      double v = 0; ext_params.get_value(pl, HX_P_DRIVE, &v);
      CHECK(fabs(v - 0.33) < 1e-6, "get_value does not show the pending load (%g)", v);
    }
    run(pl, 64);
    CHECK(h->dsp->p[HX_P_DRIVE] == 0.33f && h->dsp->p[HX_P_DUB_TARGET] == 2.f, "process() did not take the loaded state");

    /* legacy raw-float blob (pre-header builds) */
    {
      float raw[HX_NUM_PARAMS]; int i;
      for (i = 0; i < HX_NUM_PARAMS; i++) raw[i] = hx_param_table[i].def;
      raw[HX_P_PITCH] = -5.f; raw[HX_P_ECHO_MIX] = 0.6f;
      memset(&m, 0, sizeof m); memcpy(m.buf, raw, sizeof raw); m.n = sizeof raw;
      CHECK(ext_state.load(pl, &is), "legacy load failed");
      run(pl, 64);
      CHECK(h->dsp->p[HX_P_PITCH] == -5.f && h->dsp->p[HX_P_ECHO_MIX] == 0.6f, "legacy values not restored");
      /* a legacy blob saved before the last param existed: the missing one becomes its default */
      memset(&m, 0, sizeof m); raw[HX_P_DRIVE] = 0.4f;
      memcpy(m.buf, raw, sizeof(float) * (HX_NUM_PARAMS - 1)); m.n = sizeof(float) * (HX_NUM_PARAMS - 1);
      h->dsp->p[HX_P_DUB_TARGET] = 3.f;
      CHECK(ext_state.load(pl, &is), "short legacy load failed");
      run(pl, 64);
      CHECK(h->dsp->p[HX_P_DRIVE] == 0.4f && h->dsp->p[HX_P_DUB_TARGET] == hx_param_table[HX_P_DUB_TARGET].def,
            "short legacy blob not handled");
    }
    /* a blob from a newer build with 2 extra params loads the ones we know */
    {
      uint32_t hdr[3] = {HX_STATE_MAGIC, 2u, HX_NUM_PARAMS + 2u};
      float vals[HX_NUM_PARAMS + 2]; int i;
      for (i = 0; i < HX_NUM_PARAMS + 2; i++) vals[i] = i < HX_NUM_PARAMS ? hx_param_table[i].def : 0.5f;
      vals[HX_P_WASH_MIX] = 0.25f;
      memset(&m, 0, sizeof m); memcpy(m.buf, hdr, sizeof hdr); memcpy(m.buf + sizeof hdr, vals, sizeof vals);
      m.n = sizeof hdr + sizeof vals;
      CHECK(ext_state.load(pl, &is), "newer-build blob rejected");
      run(pl, 64);
      CHECK(h->dsp->p[HX_P_WASH_MIX] == 0.25f, "newer-build blob values not loaded");
    }
    /* truncated versioned blob is rejected */
    {
      uint32_t hdr[3] = {HX_STATE_MAGIC, 1u, HX_NUM_PARAMS};
      memset(&m, 0, sizeof m); memcpy(m.buf, hdr, sizeof hdr); m.n = sizeof hdr + 8;
      CHECK(!ext_state.load(pl, &is), "truncated versioned blob accepted");
    }
  }

  printf("Dec 16 audit: events, tempo and channel layouts\n");
  {
    int i, lay;
    clap_event_transport_t tr;
    float sentinel;
    for (i = 0; i < HX_NUM_PARAMS; i++) h->dsp->p[i] = hx_param_table[i].def;
    pl->reset(pl);

    /* a NaN / Inf automation value is dropped: the knob keeps its setting (it used to snap to the minimum) */
    h->dsp->p[HX_P_PITCH] = 3.f; h->dsp->p[HX_P_FILTER] = 0.5f;
    ev_add(0, HX_P_PITCH, (double)NAN); ev_add(0, HX_P_FILTER, (double)INFINITY); ev_add(0, HX_P_DRIVE, -(double)INFINITY);
    h->dsp->p[HX_P_DRIVE] = 0.25f;
    run_ex(pl, 64, 2, 2, NULL);
    CHECK(h->dsp->p[HX_P_PITCH] == 3.f, "NaN automation moved Key Shift to %g (want 3 kept)", (double)h->dsp->p[HX_P_PITCH]);
    CHECK(h->dsp->p[HX_P_FILTER] == 0.5f && h->dsp->p[HX_P_DRIVE] == 0.25f, "Inf automation moved Filter/Drive (%g, %g)", (double)h->dsp->p[HX_P_FILTER], (double)h->dsp->p[HX_P_DRIVE]);
    h->dsp->p[HX_P_PITCH] = 0.f; h->dsp->p[HX_P_FILTER] = 0.f; h->dsp->p[HX_P_DRIVE] = 0.f;

    /* a zero-length block still applies its parameter events */
    ev_add(0, HX_P_DRIVE, 0.42);
    CHECK(run_ex(pl, 0, 2, 2, NULL) == CLAP_PROCESS_CONTINUE, "0-frame block failed");
    CHECK(h->dsp->p[HX_P_DRIVE] == 0.42f, "0-frame block dropped its parameter event (Drive %g)", (double)h->dsp->p[HX_P_DRIVE]);
    /* ...and so does an event stamped at or past the end of the block */
    ev_add(64, HX_P_DRIVE, 0.11); ev_add(9999, HX_P_ECHO_FB, 0.33);
    run_ex(pl, 64, 2, 2, NULL);
    CHECK(h->dsp->p[HX_P_DRIVE] == 0.11f && h->dsp->p[HX_P_ECHO_FB] == 0.33f, "event at/after the block end dropped (Drive %g, Feedback %g)",
          (double)h->dsp->p[HX_P_DRIVE], (double)h->dsp->p[HX_P_ECHO_FB]);
    /* events inside the block are still sample-accurate, and out-of-range ids are ignored */
    ev_add(10, HX_P_DRIVE, 0.5); ev_add(20, 9999, 1.0); ev_add(30, HX_P_DRIVE, 0.6);
    run_ex(pl, 64, 2, 2, NULL);
    CHECK(h->dsp->p[HX_P_DRIVE] == 0.6f, "in-block events not applied in order");
    h->dsp->p[HX_P_DRIVE] = 0.f;

    /* a NaN / Inf / zero / negative host tempo keeps the last good one; a huge one is held at 999 */
    memset(&tr, 0, sizeof tr); tr.flags = CLAP_TRANSPORT_HAS_TEMPO | CLAP_TRANSPORT_IS_PLAYING | CLAP_TRANSPORT_HAS_BEATS_TIMELINE;
    tr.tempo = 128.0; run_ex(pl, 64, 2, 2, &tr);
    CHECK(h->bpm == 128.f, "tempo not taken (%g)", (double)h->bpm);
    {
      const double bad[] = {(double)NAN, (double)INFINITY, -(double)INFINITY, 0.0, -90.0};
      for (i = 0; i < 5; i++) { tr.tempo = bad[i]; run_ex(pl, 64, 2, 2, &tr); CHECK(h->bpm == 128.f, "tempo %g replaced the last good tempo with %g", bad[i], (double)h->bpm); }
      tr.tempo = 1.0e12; run_ex(pl, 64, 2, 2, &tr);
      CHECK(h->bpm == 999.f, "huge tempo stored as %g (want 999)", (double)h->bpm);
      tr.tempo = 128.0; run_ex(pl, 64, 2, 2, &tr);
    }
    /* Dubstep mode with a bad tempo, then a good one: still finite and still sounding */
    h->dsp->p[HX_P_K4_MODE] = 1.f; h->dsp->p[HX_P_K4_AMOUNT] = 0.7f;
    for (i = 0; i < 512; i++) inL[i] = inR[i] = 0.3f * sinf(0.05f * (float)i);
    tr.tempo = (double)INFINITY; for (i = 0; i < 20; i++) run_ex(pl, 512, 2, 2, &tr);
    tr.tempo = 128.0; { double e = 0; int ok = 1; for (i = 0; i < 20; i++) { tr.song_pos_beats = (clap_beattime)(i * 0.02 * (double)CLAP_BEATTIME_FACTOR); run_ex(pl, 512, 2, 2, &tr); ok &= buf_finite(oL, 512) && buf_finite(oR, 512); e += buf_energy(oL, 512); }
      CHECK(ok && e > 1e-3, "Dubstep silent or non-finite after an Inf tempo (energy %g)", e); }
    h->dsp->p[HX_P_K4_MODE] = 0.f; h->dsp->p[HX_P_K4_AMOUNT] = 0.f;

    /* channel layouts a host should not send but sometimes does: none may crash or write past its buffers */
    pl->reset(pl);
    for (lay = 0; lay < 8; lay++) {
      static const int L[8][2] = {{2, 2}, {1, 2}, {2, 1}, {1, 1}, {-1, 2}, {0, 2}, {-2, 2}, {2, 0}};
      for (i = 0; i < 512; i++) { inL[i] = 0.3f * sinf(0.05f * (float)i); inR[i] = inL[i]; oL[i] = oR[i] = 7.f; }
      sentinel = oR[0];
      CHECK(run_ex(pl, 300, L[lay][0], L[lay][1], NULL) == CLAP_PROCESS_CONTINUE, "layout in %d / out %d failed", L[lay][0], L[lay][1]);
      if (L[lay][1] >= 1) CHECK(buf_finite(oL, 300) && oL[299] != 7.f && oL[300] == 7.f, "layout in %d / out %d: left output not written exactly 300 frames", L[lay][0], L[lay][1]);
      if (L[lay][1] == 2) CHECK(buf_finite(oR, 300) && oR[299] != 7.f && oR[300] == 7.f, "layout in %d / out %d: right output wrong", L[lay][0], L[lay][1]);
      if (L[lay][1] == 1) CHECK(oR[0] == sentinel && oR[299] == 7.f, "mono output wrote into a channel the host did not give");
      if (L[lay][0] >= 1 && L[lay][1] >= 1) CHECK(buf_energy(oL, 300) > 1e-3, "layout in %d / out %d: silent", L[lay][0], L[lay][1]);
      if (L[lay][0] < 1 && L[lay][1] >= 1) CHECK(buf_energy(oL, 300) < 1e-12, "no input should give silence (energy %g)", buf_energy(oL, 300));
    }
    CHECK(run_ex(pl, 64, 2, -1, NULL) == CLAP_PROCESS_CONTINUE && run_ex(pl, 64, 2, -2, NULL) == CLAP_PROCESS_CONTINUE, "missing output port failed");
    /* a mono input gives the same sound as that signal on both sides */
    {
      static float refL[300];
      pl->reset(pl); for (i = 0; i < 512; i++) inL[i] = inR[i] = 0.3f * sinf(0.05f * (float)i);
      run_ex(pl, 300, 2, 2, NULL); memcpy(refL, oL, sizeof refL);
      pl->reset(pl); run_ex(pl, 300, 1, 2, NULL);
      CHECK(!memcmp(refL, oL, sizeof refL), "mono input does not match the same signal in stereo");
    }

    /* Auto Mode keeps Echo Feedback >= 0.45 and Wash Decay >= 0.6, so the reported tail must cover that */
    {
      const clap_plugin_tail_t *tl = (const clap_plugin_tail_t *)pl->get_extension(pl, CLAP_EXT_TAIL);
      uint32_t t_auto, t_manual;
      for (i = 0; i < HX_NUM_PARAMS; i++) h->dsp->p[i] = hx_param_table[i].def;
      h->bpm = 120.f;
      h->dsp->p[HX_P_ECHO_MIX] = 0.f; h->dsp->p[HX_P_WASH_MIX] = 0.f; h->dsp->p[HX_P_WASH_DECAY] = 0.f; h->dsp->p[HX_P_ECHO_FB] = 0.f;
      h->dsp->p[HX_P_AUTO_ON] = 1.f; h->dsp->p[HX_P_AUTO_WASH] = 1.f; h->dsp->p[HX_P_AUTO_ECHO] = 0.f;
      t_auto = tl->get(pl);
      h->dsp->p[HX_P_AUTO_ON] = 0.f; h->dsp->p[HX_P_WASH_MIX] = 0.5f; h->dsp->p[HX_P_WASH_DECAY] = 0.6f;
      t_manual = tl->get(pl);
      CHECK(t_auto == t_manual, "Auto Wash tail %u samples, but it rings like Decay 0.6 (%u)", t_auto, t_manual);
      h->dsp->p[HX_P_WASH_MIX] = 0.f; h->dsp->p[HX_P_WASH_DECAY] = 0.f;
      h->dsp->p[HX_P_AUTO_ON] = 1.f; h->dsp->p[HX_P_AUTO_WASH] = 0.f; h->dsp->p[HX_P_AUTO_ECHO] = 1.f;
      t_auto = tl->get(pl);
      h->dsp->p[HX_P_AUTO_ON] = 0.f; h->dsp->p[HX_P_ECHO_MIX] = 0.5f; h->dsp->p[HX_P_ECHO_FB] = 0.45f;
      t_manual = tl->get(pl);
      CHECK(t_auto == t_manual, "Auto Echo tail %u samples, but it repeats like Feedback 0.45 (%u)", t_auto, t_manual);
      printf("  auto tails: echo %u samples\n", t_auto);
    }
  }

  /* a NaN / absurd sample rate from the host must not break activate */
  pl->deactivate(pl);
  CHECK(pl->activate(pl, (double)NAN, 32, 512) && h->dsp->sr == 48000.f, "activate(NaN) left sr %g", (double)h->dsp->sr);
  pl->deactivate(pl);
  CHECK(pl->activate(pl, 1.0e12, 32, 512) && h->dsp->sr > 8000.f && h->dsp->sr <= 768000.f, "activate(1e12) left sr %g", (double)h->dsp->sr);
  run(pl, 256);
  CHECK(buf_finite(oL, 256), "non-finite output after a bad sample rate");

  pl->deactivate(pl);
  pl->destroy(pl);
  printf("%d checks, %d failed\n", checks, fails);
  if (fails) return 1;
  printf("ALL HYPNOTIZER CLAP TESTS PASSED\n");
  return 0;
}
