/*
 * HypnoJam real-time / DSP regression tests (Dec 12 ratchet):
 *  1. Safety clipper is C1-continuous (no value jump at +/-1.0, slope 1 below the knee).
 *  2. Windowed-sinc SRC: alias/image rejection <= -60 dB and flat passband at
 *     44.1 / 88.2 / 96 / 176.4 / 192 kHz, both directions (host -> 48 k, 48 k -> host).
 *  3. No shm_open/mmap/munmap work while process() runs; attach happens on the
 *     main thread after request_callback, and a segment created later is picked up.
 *  4. Daemon-alive timeout is ~1.5 s whatever the block size.
 *  5. Sample-accurate events + ramped Wet gain (no step at the event).
 *  6. state_load hands values to the audio thread without touching p[] while active.
 *  7. Tail extension reports the return-ring length.
 * Uses its own SHM segment names; never touches /hypnomix_mrt3_v1.
 */
#define HX_JAM_TESTING 1
#include <assert.h>
#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "hx_hypnojam_clap.c"

static int g_fail = 0;
#define CHECK(cond, ...) do { if (!(cond)) { printf("FAIL: " __VA_ARGS__); printf("\n"); g_fail++; } } while (0)

/* ---------- tiny host ---------- */
static int g_callback_requests = 0;
static uint32_t ev_empty_size(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *ev_empty_get(const clap_input_events_t *l, uint32_t i) { (void)l; (void)i; return NULL; }
static bool out_noop(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }
static const void *host_ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static void host_noop(const clap_host_t *h) { (void)h; }
static void host_req_cb(const clap_host_t *h) { (void)h; g_callback_requests++; }

typedef struct { clap_event_param_value_t ev[8]; uint32_t n; } evlist_t;
static uint32_t evl_size(const clap_input_events_t *l) { return ((const evlist_t *)l->ctx)->n; }
static const clap_event_header_t *evl_get(const clap_input_events_t *l, uint32_t i) {
  return &((const evlist_t *)l->ctx)->ev[i].header;
}

static clap_host_t g_host;
static const clap_plugin_t *make_plugin(const char *shm_name) {
  setenv("HYPNOMIX_MRT3_SHM", shm_name, 1);
  memset(&g_host, 0, sizeof g_host);
  g_host.clap_version = CLAP_VERSION;
  g_host.name = "HypnoJamRtTest";
  g_host.get_extension = host_ext;
  g_host.request_restart = host_noop;
  g_host.request_process = host_noop;
  g_host.request_callback = host_req_cb;
  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *pl = fac->create_plugin(fac, &g_host, kDesc.id);
  assert(pl && pl->init(pl));
  return pl;
}

static hx_mrt3_shm_t *make_shm(const char *name, int *fd_out) {
  shm_unlink(name);
  int fd = shm_open(name, O_CREAT | O_RDWR, 0600);
  assert(fd >= 0);
  assert(ftruncate(fd, (off_t)sizeof(hx_mrt3_shm_t)) == 0);
  hx_mrt3_shm_t *s = (hx_mrt3_shm_t *)mmap(NULL, sizeof(hx_mrt3_shm_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  assert(s != MAP_FAILED);
  hx_mrt3_shm_init_defaults(s);
  HX_STORE_RLX(s->daemon_state, HX_MRT3_STATE_RUNNING);
  HX_STORE_RLX(s->daemon_heartbeat, 1u);
  *fd_out = fd;
  return s;
}
static void free_shm(const char *name, hx_mrt3_shm_t *s, int fd) {
  munmap(s, sizeof(hx_mrt3_shm_t));
  close(fd);
  shm_unlink(name);
}

/* run one block; in/out are stereo planar */
static void run_block(const clap_plugin_t *pl, float *inL, float *inR, float *outL, float *outR, uint32_t n,
                      const clap_input_events_t *ev) {
  float *ip[2] = {inL, inR}, *op[2] = {outL, outR};
  clap_audio_buffer_t ib = {ip, NULL, 2, 0, 0}, ob = {op, NULL, 2, 0, 0};
  static clap_input_events_t empty = {NULL, ev_empty_size, ev_empty_get};
  static clap_output_events_t oe = {NULL, out_noop};
  clap_process_t pr;
  memset(&pr, 0, sizeof pr);
  pr.frames_count = n;
  pr.audio_inputs = &ib;
  pr.audio_inputs_count = 1;
  pr.audio_outputs = &ob;
  pr.audio_outputs_count = 1;
  pr.in_events = ev ? ev : &empty;
  pr.out_events = &oe;
  assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
}

/* 4-term Blackman-Harris windowed Goertzel magnitude (amplitude of a sine) */
static double tone_amp(const float *x, int n, double f, double fs) {
  const double pi = 3.14159265358979323846;
  double w = 2.0 * pi * f / fs, re = 0.0, im = 0.0, wsum = 0.0;
  for (int i = 0; i < n; ++i) {
    double a = 2.0 * pi * i / (n - 1);
    double win = 0.35875 - 0.48829 * cos(a) + 0.14128 * cos(2 * a) - 0.01168 * cos(3 * a);
    re += x[i] * win * cos(w * i);
    im -= x[i] * win * sin(w * i);
    wsum += win;
  }
  return 2.0 * sqrt(re * re + im * im) / wsum;
}
static double db(double a) { return 20.0 * log10(a + 1e-30); }

/* ---------- 1. clipper ---------- */
static void test_clipper(void) {
  float prev = hx_jam_softclip(-4.0f);
  float max_step = 0.0f;
  int nonmono = 0, over = 0;
  for (int i = 1; i <= 800000; ++i) {
    float x = -4.0f + 8.0f * (float)i / 800000.0f;
    float y = hx_jam_softclip(x);
    float d = fabsf(y - prev);
    if (d > max_step) max_step = d;
    if (y < prev - 1e-7f) nonmono++;
    if (!(fabsf(y) <= 1.0f)) over++;
    prev = y;
  }
  CHECK(nonmono == 0, "clipper not monotonic (%d points)", nonmono);
  CHECK(over == 0, "clipper exceeded +/-1.0 (%d points)", over);
  float jump = fabsf(hx_jam_softclip(1.0001f) - hx_jam_softclip(1.0f));
  CHECK(jump < 2e-4f, "clipper jump at 1.0001: %g", (double)jump);
  CHECK(fabsf(hx_jam_softclip(-1.0001f) - hx_jam_softclip(-1.0f)) < 2e-4f, "clipper jump at -1.0001");
  CHECK(max_step < 2e-5f, "clipper max step on a 1e-5 grid %g", (double)max_step);
  /* identity below the knee, slope continuity at the knee */
  CHECK(hx_jam_softclip(0.5f) == 0.5f && hx_jam_softclip(-0.89f) == -0.89f, "clipper not identity below knee");
  float e = 1e-3f;
  float s_lo = (hx_jam_softclip(HX_JAM_KNEE) - hx_jam_softclip(HX_JAM_KNEE - e)) / e;
  float s_hi = (hx_jam_softclip(HX_JAM_KNEE + e) - hx_jam_softclip(HX_JAM_KNEE)) / e;
  CHECK(fabsf(s_lo - s_hi) < 0.02f, "clipper slope jump at knee %g vs %g", (double)s_lo, (double)s_hi);
  printf("  clipper: jump@1.0001=%.2e, max step=%.2e, knee slopes %.4f/%.4f\n", (double)jump,
         (double)max_step, (double)s_lo, (double)s_hi);
}

/* ---------- 2. SRC alias rejection ---------- */
#define NBIG 32768
static float bufA[NBIG], bufB[NBIG], bufC[NBIG], bufD[NBIG];

/* host -> 48 kHz: feed a tone at host rate, read the 48 kHz input ring */
static void input_path(double sr, double f_tone, double f_measure, double *alias_db, double *pass_db) {
  char nm[64];
  snprintf(nm, sizeof nm, "/hx_jam_rt_in_%d", (int)getpid());
  int fd;
  hx_mrt3_shm_t *s = make_shm(nm, &fd);
  const clap_plugin_t *pl = make_plugin(nm);
  hx_jam_plug_t *h = (hx_jam_plug_t *)pl->plugin_data;
  h->p[P_DRY_MIX] = 0.0f;
  assert(pl->activate(pl, sr, 32, 512));
  int nhost = (int)(sr * 0.5); /* 0.5 s -> 24000 ring samples */
  if (nhost > NBIG) nhost = NBIG;
  const double pi = 3.14159265358979323846;
  for (int pass = 0; pass < 2; ++pass) {
    double f = pass ? 1000.0 : f_tone;
    HX_STORE_REL(s->in_write, 0u);
    HX_STORE_REL(s->in_read, 0u);
    pl->reset(pl);
    for (int i = 0; i < nhost; ++i) bufA[i] = bufB[i] = (float)(0.5 * sin(2.0 * pi * f * i / sr));
    for (int off = 0; off < nhost; off += 512) {
      uint32_t n = (uint32_t)((nhost - off) < 512 ? (nhost - off) : 512);
      HX_FETCH_ADD(s->daemon_heartbeat, 1u);
      run_block(pl, bufA + off, bufB + off, bufC, bufD, n, NULL);
    }
    int got = (int)HX_LOAD_ACQ(s->in_write);
    int skip = 2048, m = got - skip - 512;
    if (m > 16384) m = 16384;
    assert(m > 4096);
    const float *ring = s->in_L + skip;
    if (pass == 0) *alias_db = db(tone_amp(ring, m, f_measure, 48000.0) / 0.5);
    else *pass_db = db(tone_amp(ring, m, 1000.0, 48000.0) / 0.5);
  }
  pl->deactivate(pl);
  pl->destroy(pl);
  free_shm(nm, s, fd);
}

/* 48 kHz -> host: put a tone in the return ring, read host output */
static void output_path(double sr, double f_tone, double f_measure, double *alias_db, double *pass_db) {
  char nm[64];
  snprintf(nm, sizeof nm, "/hx_jam_rt_out_%d", (int)getpid());
  int fd;
  hx_mrt3_shm_t *s = make_shm(nm, &fd);
  const clap_plugin_t *pl = make_plugin(nm);
  hx_jam_plug_t *h = (hx_jam_plug_t *)pl->plugin_data;
  h->p[P_DRY_MIX] = 0.0f;
  h->p[P_WET_MIX] = 1.0f;
  assert(pl->activate(pl, sr, 32, 512));
  const double pi = 3.14159265358979323846;
  int nhost = 24576;
  for (int pass = 0; pass < 2; ++pass) {
    double f = pass ? 1000.0 : f_tone;
    HX_STORE_REL(s->out_write, 0u);
    HX_STORE_REL(s->out_read, 0u);
    pl->reset(pl);
    int n48 = 60000;
    for (int i = 0; i < n48; ++i) s->out_L[i] = s->out_R[i] = (float)(0.5 * sin(2.0 * pi * f * i / 48000.0));
    HX_STORE_REL(s->out_write, (uint64_t)n48);
    memset(bufA, 0, sizeof bufA);
    for (int off = 0; off < nhost; off += 512) {
      HX_FETCH_ADD(s->daemon_heartbeat, 1u);
      run_block(pl, bufA, bufA, bufC + off, bufD + off, 512, NULL);
    }
    int skip = 8192, m = nhost - skip;
    if (pass == 0) *alias_db = db(tone_amp(bufC + skip, m, f_measure, sr) / 0.5);
    else *pass_db = db(tone_amp(bufC + skip, m, 1000.0, sr) / 0.5);
  }
  pl->deactivate(pl);
  pl->destroy(pl);
  free_shm(nm, s, fd);
}

static void test_src(void) {
  const double rates[5] = {44100.0, 88200.0, 96000.0, 176400.0, 192000.0};
  for (int r = 0; r < 5; ++r) {
    double sr = rates[r], a, pdb;
    /* input path: above-Nyquist tone must not fold into 48 kHz audio band; at 44.1 k check the image */
    double fin = sr > 48000.0 ? (sr >= 176400.0 ? 40000.0 : 30000.0) : 10000.0;
    double fmeas = sr > 48000.0 ? 48000.0 - fin : (sr - fin) - (sr - fin > 24000.0 ? 2.0 * ((sr - fin) - 24000.0) : 0.0);
    input_path(sr, fin, fmeas, &a, &pdb);
    printf("  in  %6.1f kHz: %5.1f kHz tone -> %5.2f kHz alias %7.1f dB, 1 kHz passband %+.3f dB\n",
           sr / 1000.0, fin / 1000.0, fmeas / 1000.0, a, pdb);
    CHECK(a <= -60.0, "input SRC alias at %.1f kHz: %.1f dB > -60 dB", sr, a);
    CHECK(fabs(pdb) < 0.1, "input SRC passband at %.1f kHz: %+.3f dB", sr, pdb);

    /* output path: images above 24 kHz (upsampling) or folding of 23 kHz (44.1 k) */
    double fo = sr > 48000.0 ? 10000.0 : 23000.0;
    double fom = sr > 48000.0 ? 48000.0 - fo : sr - fo;
    output_path(sr, fo, fom, &a, &pdb);
    printf("  out %6.1f kHz: %5.1f kHz tone -> %5.2f kHz image %7.1f dB, 1 kHz passband %+.3f dB\n",
           sr / 1000.0, fo / 1000.0, fom / 1000.0, a, pdb);
    CHECK(a <= -60.0, "output SRC image at %.1f kHz: %.1f dB > -60 dB", sr, a);
    CHECK(fabs(pdb) < 0.1, "output SRC passband at %.1f kHz: %+.3f dB", sr, pdb);
  }
}

/* ---------- 3. no syscalls in process; main-thread attach ---------- */
static void test_main_thread_attach(void) {
  char nm[64];
  snprintf(nm, sizeof nm, "/hx_jam_rt_att_%d", (int)getpid());
  shm_unlink(nm);
  const clap_plugin_t *pl = make_plugin(nm); /* no daemon yet */
  hx_jam_plug_t *h = (hx_jam_plug_t *)pl->plugin_data;
  assert(pl->activate(pl, 96000.0, 32, 512));
  CHECK(atomic_load(&h->shm) == NULL, "attached without a daemon");
  static float z[512], oL[512], oR[512];
  hx_jam_rt_syscalls = 0;
  g_callback_requests = 0;
  for (int b = 0; b < 2000; ++b) run_block(pl, z, z, oL, oR, 512, NULL);
  CHECK(hx_jam_rt_syscalls == 0, "shm/mmap work ran inside process(): %d", hx_jam_rt_syscalls);
  CHECK(g_callback_requests > 0 && g_callback_requests < 200, "request_callback count %d (want rate-limited retries)",
        g_callback_requests);
  int fd;
  hx_mrt3_shm_t *s = make_shm(nm, &fd); /* daemon starts */
  for (int b = 0; b < 200; ++b) run_block(pl, z, z, oL, oR, 512, NULL);
  CHECK(atomic_load(&h->shm) == NULL, "process() attached the segment itself");
  CHECK(hx_jam_rt_syscalls == 0, "shm/mmap work ran inside process() after daemon start");
  pl->on_main_thread(pl); /* host services request_callback */
  CHECK(atomic_load(&h->shm) != NULL, "on_main_thread did not attach");
  uint64_t hb0 = HX_LOAD_RLX(s->plugin_heartbeat);
  run_block(pl, z, z, oL, oR, 512, NULL);
  CHECK(HX_LOAD_RLX(s->plugin_heartbeat) == hb0 + 1u, "audio thread did not pick up the published mapping");
  CHECK(hx_jam_rt_syscalls == 0, "syscall site hit during process");

  /* 4. alive timeout ~1.5 s regardless of block size */
  for (int bs = 64; bs <= 2048; bs *= 32) {
    pl->reset(pl);
    HX_FETCH_ADD(s->daemon_heartbeat, 1u);
    static float big[2048], bo[2048], bo2[2048];
    run_block(pl, big, big, bo, bo2, (uint32_t)bs, NULL);
    double t = 0.0;
    int alive_until = -1;
    for (int b = 0; b < 4000 && t < 3.0; ++b) {
      run_block(pl, big, big, bo, bo2, (uint32_t)bs, NULL);
      t += bs / 96000.0;
      if ((double)h->hb_stale_samples < HX_JAM_ALIVE_SEC * h->sr) alive_until = b;
    }
    double dead_at = (alive_until + 2) * bs / 96000.0;
    printf("  alive timeout at block %4d: %.3f s\n", bs, dead_at);
    CHECK(fabs(dead_at - 1.5) < 0.05, "alive timeout %.3f s at block size %d", dead_at, bs);
  }

  /* 7. tail */
  const clap_plugin_tail_t *tail = (const clap_plugin_tail_t *)pl->get_extension(pl, CLAP_EXT_TAIL);
  CHECK(tail != NULL, "no CLAP_EXT_TAIL");
  if (tail) {
    uint32_t t = tail->get(pl);
    CHECK(t >= (uint32_t)(96000.0 * 1.36) && t < (uint32_t)(96000.0 * 1.5), "tail %u samples", t);
  }
  pl->deactivate(pl);
  pl->destroy(pl);
  free_shm(nm, s, fd);
}

typedef struct { const char *b; size_t n, pos; } rd_t;
static int64_t hxjt_read(const clap_istream_t *st, void *dst, uint64_t sz) {
  rd_t *r = (rd_t *)st->ctx;
  size_t left = r->n - r->pos;
  if (sz > left) sz = left;
  memcpy(dst, r->b + r->pos, (size_t)sz);
  r->pos += (size_t)sz;
  return (int64_t)sz;
}

/* ---------- 5. sample-accurate ramped Wet change ---------- */
static void test_events(void) {
  char nm[64];
  snprintf(nm, sizeof nm, "/hx_jam_rt_ev_%d", (int)getpid());
  int fd;
  hx_mrt3_shm_t *s = make_shm(nm, &fd);
  const clap_plugin_t *pl = make_plugin(nm);
  hx_jam_plug_t *h = (hx_jam_plug_t *)pl->plugin_data;
  h->p[P_DRY_MIX] = 0.0f;
  h->p[P_WET_MIX] = 1.0f;
  assert(pl->activate(pl, 48000.0, 32, 1024));
  for (int i = 0; i < 60000; ++i) s->out_L[i] = s->out_R[i] = 0.5f; /* DC from the "daemon" */
  HX_STORE_REL(s->out_write, 60000u);
  static float z[1024], oL[1024], oR[1024];
  for (int b = 0; b < 20; ++b) { HX_FETCH_ADD(s->daemon_heartbeat, 1u); run_block(pl, z, z, oL, oR, 1024, NULL); }
  CHECK(fabsf(oL[1023] - 0.5f) < 1e-3f, "wet DC not settled: %g", (double)oL[1023]);
  evlist_t el;
  memset(&el, 0, sizeof el);
  el.n = 1;
  el.ev[0].header.size = sizeof(clap_event_param_value_t);
  el.ev[0].header.time = 700;
  el.ev[0].header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  el.ev[0].header.type = CLAP_EVENT_PARAM_VALUE;
  el.ev[0].param_id = P_WET_MIX;
  el.ev[0].value = 0.0;
  clap_input_events_t in = {&el, evl_size, evl_get};
  HX_FETCH_ADD(s->daemon_heartbeat, 1u);
  run_block(pl, z, z, oL, oR, 1024, &in);
  float max_step = 0.0f;
  for (int i = 1; i < 1024; ++i) {
    float d = fabsf(oL[i] - oL[i - 1]);
    if (d > max_step) max_step = d;
  }
  CHECK(fabsf(oL[699] - 0.5f) < 1e-4f, "wet changed before the event time: %g", (double)oL[699]);
  CHECK(oL[701] < oL[699] && oL[701] > 0.49f, "wet did not start ramping at the event: %g", (double)oL[701]);
  CHECK(max_step < 0.01f, "wet change zippered: max step %g", (double)max_step);
  printf("  event @700: out[699]=%.4f out[701]=%.4f out[1023]=%.4f max step %.5f\n", (double)oL[699],
         (double)oL[701], (double)oL[1023], (double)max_step);

  /* 6. state load while active: pending slot, p[] untouched until next process */
  float blob[HX_JAM_NUM_PARAMS];
  for (int i = 0; i < HX_JAM_NUM_PARAMS; ++i) blob[i] = kParams[i].def;
  blob[P_WET_MIX] = 0.25f;
  blob[P_ROLE] = 2.0f;
  rd_t rd = {(const char *)blob, sizeof blob, 0};
  clap_istream_t is = {&rd, hxjt_read};
  float before = h->p[P_WET_MIX];
  CHECK(pl->get_extension(pl, CLAP_EXT_STATE) != NULL, "no state ext");
  CHECK(kExtState.load(pl, &is), "state load rejected");
  CHECK(h->p[P_WET_MIX] == before, "state_load wrote audio-thread p[] directly while active");
  double v = -1.0;
  kExtParams.get_value(pl, P_WET_MIX, &v);
  CHECK(fabs(v - 0.25) < 1e-6, "get_value does not report the pending load: %g", v);
  HX_FETCH_ADD(s->daemon_heartbeat, 1u);
  run_block(pl, z, z, oL, oR, 64, NULL);
  CHECK(h->p[P_WET_MIX] == 0.25f && h->p[P_ROLE] == 2.0f, "audio thread did not take the loaded state");
  pl->deactivate(pl);
  pl->destroy(pl);
  free_shm(nm, s, fd);
}


int main(void) {
  printf("[1] safety clipper\n");
  test_clipper();
  printf("[2] windowed-sinc SRC\n");
  test_src();
  printf("[3/4/7] main-thread attach, alive timeout, tail\n");
  test_main_thread_attach();
  printf("[5/6] sample-accurate events, state handoff\n");
  test_events();
  if (g_fail) {
    printf("test_hypnojam_rt: %d FAILURE(S)\n", g_fail);
    return 1;
  }
  printf("test_hypnojam_rt: ALL PASSED\n");
  return 0;
}
