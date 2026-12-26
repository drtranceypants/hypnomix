/*
 * HypnoRack ring finder tests (HypnoChannel or HypnoVocal; default HypnoChannel).
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include -DHR_PLUGIN_VOCAL \
 *      tests/test_hypnorack_rings.c -o /tmp/hrr -lm && /tmp/hrr
 * Covers, through the real CLAP entry points:
 *  - a steady tone over a changing melody, and a resonance in drums, are found at the right frequency and cut
 *  - melodies, chords, a held note, a drone under a melody and plain noise are left alone
 *  - off means off: no band, amount 0, bands switched off and a search in progress are bit-identical to no ring block
 *  - sample rates 44.1-192 kHz, block sizes 1-4096, a host reset in the middle of a search, silence, NaN
 *  - no clicks when amount, frequency or on/off change; no latency
 *  - "Listen" is never loud, ends by itself, and is never written into a rendered file
 *  - state: old projects load with it off, found rings are saved, "find" and "listen" are not
 *  - what the finder writes is told to the host
 *  - no sample does more than a small part of the search, the verdict included
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#if !defined(HR_PLUGIN_CHANNEL) && !defined(HR_PLUGIN_VOCAL)
#define HR_PLUGIN_CHANNEL 1
#endif
#ifdef __APPLE__
#undef __APPLE__
#define HR_RESTORE_APPLE 1
#endif
static long work; /* searches the ring finder did since the last look */
#define HR_RF_WORK(n) (work += (n))
#include "hr_clap_plugin.c"
#ifdef HR_RESTORE_APPLE
#define __APPLE__ 1
#endif

static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("  FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

#define P_FIND (HR_RING_BASE + HR_RP_FIND)
#define P_AMT  (HR_RING_BASE + HR_RP_AMOUNT)
#define P_SOLO (HR_RING_BASE + HR_RP_SOLO)
#define P_FREQ(b) (HR_RING_BASE + HR_RP_FREQ(b))
#define P_CUT(b)  (HR_RING_BASE + HR_RP_CUT(b))
#define P_ON(b)   (HR_RING_BASE + HR_RP_ON(b))

/* ---- host ---- */
static const void *host_ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static void host_noop(const clap_host_t *h) { (void)h; }
static clap_host_t host;

typedef struct { clap_event_param_value_t ev[64]; uint32_t n; } evlist_t;
static evlist_t todo;                       /* parameter changes for the next block */
static uint32_t ev_size(const clap_input_events_t *l) { return ((const evlist_t *)l->ctx)->n; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) { return &((const evlist_t *)l->ctx)->ev[i].header; }
static void set(int id, double v) {
  clap_event_param_value_t *p = &todo.ev[todo.n++];
  memset(p, 0, sizeof *p);
  p->header.size = sizeof *p; p->header.type = CLAP_EVENT_PARAM_VALUE; p->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  p->param_id = (clap_id)id; p->note_id = -1; p->port_index = -1; p->channel = -1; p->key = -1; p->value = v;
}
static double told[HR_MAX_PARAMS];          /* last value of each parameter the plug-in told the host */
static int told_n;
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) {
  (void)l;
  if (e->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *p = (const clap_event_param_value_t *)e;
    if (p->param_id < HR_MAX_PARAMS) { told[p->param_id] = p->value; told_n++; }
  }
  return true;
}
static const clap_plugin_t *make(double sr, uint32_t max) {
  const clap_plugin_factory_t *f = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *p = f->create_plugin(f, &host, HR_PLUG_ID);
  if (!p || !p->init(p) || !p->activate(p, sr, 1, max)) { printf("cannot create\n"); exit(1); }
  p->start_processing(p);
  return p;
}
static void drop(const clap_plugin_t *p) { p->stop_processing(p); p->deactivate(p); p->destroy(p); }
static float *par(const clap_plugin_t *p) { return ((hr_plug *)p->plugin_data)->dsp->p; }
static hr_rings *rings(const clap_plugin_t *p) { return &((hr_plug *)p->plugin_data)->dsp->rings; }

static void run(const clap_plugin_t *p, const float *in, float *out, uint32_t n) {
  float *ip[2], *op[2];
  static float tmp_in[4096], out_r[4096];
  memcpy(tmp_in, in, n * sizeof(float));
  ip[0] = tmp_in; ip[1] = tmp_in; op[0] = out; op[1] = out_r;
  clap_audio_buffer_t ib = {ip, NULL, 2, 0, 0}, ob = {op, NULL, 2, 0, 0};
  clap_input_events_t ie = {&todo, ev_size, ev_get};
  clap_output_events_t oe = {NULL, out_push};
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  pr.frames_count = n; pr.steady_time = -1;
  pr.audio_inputs = &ib; pr.audio_inputs_count = 1;
  pr.audio_outputs = &ob; pr.audio_outputs_count = 1;
  pr.in_events = &ie; pr.out_events = &oe;
  p->process(p, &pr);
  todo.n = 0;
}
static void run_all(const clap_plugin_t *p, const float *in, float *out, int n, int block) {
  for (int i = 0; i < n; i += block) run(p, in + i, out + i, (uint32_t)(n - i < block ? n - i : block));
}

/* ---- sound ---- */
static uint32_t rng = 1u;
static float frand(void) { rng = rng * 1664525u + 1013904223u; return (float)(rng >> 8) / 16777216.0f; }
static double hz(int midi) { return 440.0 * pow(2.0, (midi - 69) / 12.0); }

/* one note with all its harmonics, 1/k^bright */
static void note(float *x, int n, int at, double f, double dur, double sr, double bright, float amp) {
  int len = (int)(dur * sr);
  double top = sr * 0.42 < 16000.0 ? sr * 0.42 : 16000.0;
  for (int k = 1; f * k < top; k++) {
    double w = HR_TWO_PI * f * k / sr, a = amp * pow(k, -bright), ph = 2.4 * k * k;
    double re = cos(ph), im = sin(ph), cr = cos(w), ci = sin(w);
    for (int i = 0; i < len && at + i < n; i++) {
      double t = (double)i / sr, e = t < 0.01 ? t / 0.01 : 1.0, left = dur - t;
      if (left < 0.03) e *= left / 0.03;
      x[at + i] += (float)(a * e * im);
      double q = re * cr - im * ci; im = re * ci + im * cr; re = q;
    }
  }
}
static const int TUNE[16] = {57, 60, 64, 62, 65, 69, 67, 64, 59, 62, 67, 65, 60, 72, 71, 64};
static void melody(float *x, int n, double sr, int up, float amp) {
  double at = 0.0;
  for (int i = 0; at * sr < n; i++) { note(x, n, (int)(at * sr), hz(TUNE[i % 16] + up), 0.25, sr, 1.1, amp); at += 0.25; }
}
static void chords(float *x, int n, double sr, int up, float amp) {
  static const int C[4][3] = {{57, 60, 64}, {53, 57, 60}, {55, 59, 62}, {52, 55, 59}};
  double at = 0.0;
  for (int i = 0; at * sr < n; i++) {
    for (int j = 0; j < 3; j++) note(x, n, (int)(at * sr), hz(C[i % 4][j] + up), 0.75, sr, 1.4, amp);
    at += 0.75;
  }
}
static void tone(float *x, int n, double sr, double f, float amp) {
  for (int i = 0; i < n; i++) x[i] += amp * (float)sin(HR_TWO_PI * f * i / sr);
}
static void drums(float *x, int n, double sr) {
  int step = (int)(0.3125 * sr);
  for (int i = 0; i < n; i++) {
    int b = i / step; double t = (double)(i % step) / sr;
    double v = 0.15 * (frand() * 2.0 - 1.0) * exp(-t * 40.0);
    if (b % 4 == 0) v += 0.6 * sin(HR_TWO_PI * (50.0 * t + 4.0 * (1.0 - exp(-t * 30.0)))) * exp(-t * 9.0);
    if (b % 4 == 2) v += 0.25 * sin(HR_TWO_PI * 190.0 * t) * exp(-t * 18.0) + 0.25 * (frand() * 2.0 - 1.0) * exp(-t * 16.0);
    x[i] += (float)v;
  }
}
/* a peak in the way a room or a body makes one */
static void resonance(float *x, int n, double sr, double f, double db, double q) {
  double A = pow(10.0, db / 40.0), w = HR_TWO_PI * f / sr, al = sin(w) / (2.0 * q);
  double b0 = 1 + al * A, b1 = -2 * cos(w), b2 = 1 - al * A, a0 = 1 + al / A, a2 = 1 - al / A;
  double x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  for (int i = 0; i < n; i++) {
    double y = (b0 * x[i] + b1 * x1 + b2 * x2 - b1 * y1 - a2 * y2) / a0;
    x2 = x1; x1 = x[i]; y2 = y1; y1 = y; x[i] = (float)y;
  }
}
static double level(const float *x, int from, int to, double f, double sr) { /* of one frequency, dB */
  double re = 0, im = 0, w = 0;
  for (int i = from; i < to; i++) {
    double h = 0.5 - 0.5 * cos(HR_TWO_PI * (i - from) / (to - from)), a = HR_TWO_PI * f * i / sr;
    re += h * x[i] * cos(a); im += h * x[i] * sin(a); w += h;
  }
  return 20.0 * log10(2.0 * sqrt(re * re + im * im) / w + 1e-12);
}
/* the largest second difference: a step or a click in a sine stands out here */
static double jump(const float *x, int from, int to) {
  double m = 0.0;
  for (int i = from + 2; i < to; i++) { double d = fabs((double)x[i] - 2.0 * x[i - 1] + x[i - 2]); if (d > m) m = d; }
  return m;
}
static int has(const clap_plugin_t *p, double f) {
  for (int b = 0; b < HR_RING_BANDS; b++)
    if (par(p)[P_CUT(b)] > 0.0f && fabs(par(p)[P_FREQ(b)] / f - 1.0) < 0.015) return b + 1;
  return 0;
}
static int count(const clap_plugin_t *p) { int c = 0; for (int b = 0; b < HR_RING_BANDS; b++) c += par(p)[P_CUT(b)] > 0.0f; return c; }
static void show(const char *name, const clap_plugin_t *p) {
  printf("  %-34s status %d:", name, rings(p)->find.status);
  for (int b = 0; b < HR_RING_BANDS; b++) if (par(p)[P_CUT(b)] > 0.0f) printf(" %.0f Hz -%.1f dB", (double)par(p)[P_FREQ(b)], (double)par(p)[P_CUT(b)]);
  printf("\n");
}
/* search in x; returns the plug-in, still running */
static const clap_plugin_t *search(const char *name, const float *x, float *y, int n, double sr, int block) {
  const clap_plugin_t *p = make(sr, 4096);
  set(P_FIND, 1.0);
  run_all(p, x, y, n, block);
  show(name, p);
  CHECK(par(p)[P_FIND] == 0.0f, "%s: the search ends by itself", name);
  return p;
}

typedef struct { uint8_t buf[4096]; size_t len, pos; } mem_t;
static int64_t mem_read(const clap_istream_t *s, void *dst, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; size_t left = m->len - m->pos;
  if (n > left) n = left;
  memcpy(dst, m->buf + m->pos, (size_t)n); m->pos += (size_t)n; return (int64_t)n;
}
static int64_t mem_write(const clap_ostream_t *s, const void *src, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx;
  if (m->len + n > sizeof m->buf) return -1;
  memcpy(m->buf + m->len, src, (size_t)n); m->len += (size_t)n; return (int64_t)n;
}

int main(void) {
  memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION; host.name = "RingTestHost"; host.get_extension = host_ext;
  host.request_restart = host_noop; host.request_process = host_noop; host.request_callback = host_noop;

  const double SR = 48000.0;
  const int N = (int)(4.5 * SR), MAXN = (int)(4.5 * 192000.0);
  float *x = (float *)calloc((size_t)MAXN, sizeof(float)), *y = (float *)calloc((size_t)MAXN, sizeof(float));
  float *z = (float *)calloc((size_t)MAXN, sizeof(float));
  if (!x || !y || !z) return 1;
  #define NEW(n) memset(x, 0, (size_t)(n) * sizeof(float))

  printf("1. found\n");
  {
    static const double F[3] = {1387.0, 2457.0, 4353.0};
    for (int i = 0; i < 3; i++) {
      NEW(N); melody(x, N, SR, 0, 0.12f); tone(x, N, SR, F[i], 0.03f);
      const clap_plugin_t *p = search("melody + steady tone", x, y, N, SR, 512);
      CHECK(rings(p)->find.status == HR_RING_FOUND, "status");
      CHECK(has(p, F[i]), "%.0f Hz found", F[i]);
      CHECK(count(p) == 1, "nothing else is cut (%d)", count(p));
      drop(p);
    }
    NEW(N); rng = 5; drums(x, N, SR); resonance(x, N, SR, 640.0, 15.0, 20.0);
    const clap_plugin_t *p = search("drums with a boxy body", x, y, N, SR, 512);
    CHECK(has(p, 640.0), "640 Hz found"); CHECK(count(p) == 1, "nothing else (%d)", count(p));
    drop(p);
    NEW(N); melody(x, N, SR, 0, 0.12f); tone(x, N, SR, 2457.0, 0.03f); tone(x, N, SR, 5800.0, 0.02f); tone(x, N, SR, 1387.0, 0.03f);
    p = search("three tones", x, y, N, SR, 512);
    CHECK(has(p, 1387.0) && has(p, 2457.0) && has(p, 5800.0) && count(p) == 3, "all three, low to high");
    drop(p);
  }

  printf("2. music is left alone\n");
  for (int up = -12; up <= 12; up += 3) {
    NEW(N); melody(x, N, SR, up, 0.12f);
    const clap_plugin_t *p = search("melody", x, y, N, SR, 512);
    CHECK(count(p) == 0, "melody %+d is cut", up); drop(p);
    NEW(N); chords(x, N, SR, up, 0.07f);
    p = search("chords", x, y, N, SR, 512);
    CHECK(count(p) == 0, "chords %+d are cut", up); drop(p);
  }
  {
    NEW(N); note(x, N, 0, 220.0, 4.5, SR, 1.0, 0.2f);
    const clap_plugin_t *p = search("one held note", x, y, N, SR, 512);
    CHECK(count(p) == 0 && rings(p)->find.status == HR_RING_HELD, "held note: cannot tell"); drop(p);
    NEW(N); note(x, N, 0, 220.0, 4.5, SR, 1.0, 0.1f); note(x, N, 0, 277.18, 4.5, SR, 1.0, 0.1f); note(x, N, 0, 329.63, 4.5, SR, 1.0, 0.1f);
    p = search("one held chord", x, y, N, SR, 512); CHECK(count(p) == 0, "held chord"); drop(p);
    NEW(N); melody(x, N, SR, 0, 0.12f); note(x, N, 0, 110.0, 4.5, SR, 1.0, 0.1f);
    p = search("melody over a drone", x, y, N, SR, 512); CHECK(count(p) == 0, "drone"); drop(p);
    NEW(N); rng = 9; for (int i = 0; i < N; i++) x[i] = 0.2f * (frand() - 0.5f);
    p = search("noise", x, y, N, SR, 512); CHECK(count(p) == 0, "noise"); drop(p);
    NEW(N); rng = 5; drums(x, N, SR);
    p = search("drums", x, y, N, SR, 512); CHECK(count(p) == 0, "drums"); drop(p);
  }

  printf("3. every sample rate, every block size, a jump in the middle\n");
  {
    static const double R[6] = {44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0};
    static const int B[7] = {1, 17, 64, 333, 1024, 2048, 4096};
    for (int i = 0; i < 6; i++) {
      int n = (int)(4.0 * R[i]);
      NEW(n); melody(x, n, R[i], 0, 0.12f); tone(x, n, R[i], 2457.0, 0.03f);
      char nm[40]; snprintf(nm, sizeof nm, "%.0f Hz", R[i]);
      const clap_plugin_t *p = search(nm, x, y, n, R[i], 480);
      CHECK(has(p, 2457.0) && count(p) == 1, "%s", nm);
      int ok = 1; for (int k = 0; k < n; k++) if (!isfinite(y[k]) || fabsf(y[k]) > 4.0f) ok = 0;
      CHECK(ok, "%s: sound stays sane", nm);
      drop(p);
    }
    NEW(N); melody(x, N, SR, 0, 0.12f); tone(x, N, SR, 2457.0, 0.03f);
    float want = 0.0f;
    for (int i = 0; i < 7; i++) {
      char nm[40]; snprintf(nm, sizeof nm, "blocks of %d", B[i]);
      const clap_plugin_t *p = search(nm, x, y, N, SR, B[i]);
      int b = has(p, 2457.0);
      CHECK(b == 1 && count(p) == 1, "%s", nm);
      if (i == 0) want = par(p)[P_FREQ(0)]; else CHECK(par(p)[P_FREQ(0)] == want, "%s: same answer", nm);
      drop(p);
    }
    const clap_plugin_t *p = make(SR, 4096);
    set(P_FIND, 1.0);
    run_all(p, x, y, 96000, 512);
    p->reset(p);
    CHECK(rings(p)->find.active && rings(p)->find.frames > 10, "a jump keeps what was heard");
    run_all(p, x + 96000, y, N - 96000, 512);
    CHECK(has(p, 2457.0) && count(p) == 1, "found although the song jumped");
    drop(p);
  }

  printf("4. off is off\n");
  {
    NEW(N); melody(x, N, SR, 0, 0.12f); tone(x, N, SR, 2457.0, 0.03f);
    const clap_plugin_t *p = make(SR, 4096); run_all(p, x, y, N, 512); drop(p); /* as it was before rings existed */
    p = make(SR, 4096); set(P_FIND, 1.0); run_all(p, x, z, (int)(2.5 * SR), 512);
    CHECK(rings(p)->find.active, "still listening");
    CHECK(memcmp(y, z, (size_t)(2.5 * SR) * sizeof(float)) == 0, "listening changes nothing"); drop(p);
    for (int mode = 0; mode < 3; mode++) {
      p = make(SR, 4096);
      if (mode < 2) for (int b = 0; b < 8; b++) { set(P_FREQ(b), 300.0 * (b + 1)); set(P_CUT(b), 9.0); if (mode == 1) set(P_ON(b), 0.0); }
      if (mode == 0) set(P_AMT, 0.0);
      if (mode == 2) set(P_AMT, 100.0);
      run_all(p, x, z, N, 512);
      CHECK(memcmp(y, z, (size_t)N * sizeof(float)) == 0, "mode %d is bit-identical", mode);
      drop(p);
    }
    p = make(SR, 4096); /* and exactly again after it was on */
    set(P_FREQ(0), 2457.0); set(P_CUT(0), 12.0); set(P_AMT, 100.0); run_all(p, x, z, 48000, 512);
    set(P_ON(0), 0.0); run_all(p, x + 48000, z + 48000, 48000, 512);
    CHECK(!rings(p)->any, "the filters rest again");
    const clap_plugin_latency_t *lat = (const clap_plugin_latency_t *)p->get_extension(p, CLAP_EXT_LATENCY);
    CHECK(!lat || lat->get(p) == 0u, "no latency");
    drop(p);
  }

  printf("5. the cut\n");
  {
    float a = 0.0f;
    for (int amt = 0; amt <= 100; amt += 50) {
      NEW(N); tone(x, N, SR, 2457.0, 0.02f); tone(x, N, SR, 1500.0, 0.02f);
      hr_rings *k = (hr_rings *)calloc(1, sizeof *k); /* the filters alone */
      float q[HR_RP_COUNT]; for (int i = 0; i < HR_RP_COUNT; i++) q[i] = HR_PARAM_TABLE[HR_RING_BASE + i].def;
      q[HR_RP_FREQ(0)] = 2457.0f; q[HR_RP_CUT(0)] = 10.0f; q[HR_RP_AMOUNT] = (float)amt;
      hr_rings_init(k, (float)SR); hr_rings_begin(k, q, (float)SR);
      for (int i = 0; i < N; i++) { float l = x[i], r = x[i]; hr_rings_cut(k, &l, &r, 0.001f); y[i] = l; }
      double d = level(y, N / 2, N, 2457.0, SR) - level(x, N / 2, N, 2457.0, SR), s = level(y, N / 2, N, 1500.0, SR) - level(x, N / 2, N, 1500.0, SR);
      printf("  amount %d %%: %.2f dB at the ring, %.2f dB beside it\n", amt, d, s);
      CHECK(fabs(d + 0.1 * amt) < 0.1, "amount %d cuts %.2f dB", amt, d);
      CHECK(fabs(s) < 0.15, "the neighbourhood stays (%.2f dB)", s);
      free(k); (void)a;
    }
    /* clicks: a pure tone through moving controls, bypassing everything else */
    NEW(N); tone(x, N, SR, 440.0, 0.25f);
    const clap_plugin_t *p = make(SR, 4096);
    run_all(p, x, y, 48000, 256);
    double calm = jump(y, 24000, 48000);
    set(P_FREQ(0), 440.0); set(P_CUT(0), 12.0); set(P_AMT, 100.0);
    int at = 48000;
    for (int i = 0; i < 40; i++) {
      run_all(p, x + at, y + at, 2048, 256); at += 2048;
      if (i % 5 == 0) set(P_ON(0), i % 10 ? 1.0 : 0.0);
      if (i % 5 == 1) set(P_AMT, i % 10 == 1 ? 20.0 : 100.0);
      if (i % 5 == 2) set(P_FREQ(0), i % 10 == 2 ? 460.0 : 3000.0);
      if (i % 5 == 3) set(P_FREQ(0), 440.0);
    }
    double moved = jump(y, 48000, at);
    printf("  largest bend: %.6f at rest, %.6f while everything moves\n", calm, moved);
    CHECK(moved < calm * 1.6 + 2e-4, "no clicks (%.6f vs %.6f)", moved, calm);
    drop(p);
  }

  printf("6. listen to one ring\n");
  {
    NEW(N); melody(x, N, SR, 0, 0.4f); tone(x, N, SR, 2457.0, 0.7f);
    const clap_plugin_t *p = make(SR, 4096);
    set(P_FREQ(2), 2457.0); set(P_CUT(2), 6.0); set(P_SOLO, 3.0);
    run_all(p, x, y, N, 512);
    float top = 0.0f; for (int i = 9600; i < N; i++) if (fabsf(y[i]) > top) top = fabsf(y[i]);
    CHECK(top <= HR_RING_SOLO_CEIL + 1e-4f, "loud ring: peak %.3f", (double)top);
    CHECK(level(y, 48000, 96000, 2457.0, SR) > -20.0, "the ring is heard");
    CHECK(level(y, 48000, 96000, 440.0, SR) < -45.0, "the rest is not");
    set(P_SOLO, 0.0); run_all(p, x, z, N, 512);
    CHECK(rings(p)->solo_mix == 0.0f, "back to the full sound");
    set(P_SOLO, 3.0);
    told_n = 0;
    for (int i = 0; i < 4; i++) run_all(p, x, y, N, 512);
    CHECK(par(p)[P_SOLO] == 0.0f && told_n > 0 && told[P_SOLO] == 0.0, "ends by itself after 15 s and tells the host");
    set(P_SOLO, 7.0); run_all(p, x, y, 4096, 512);
    CHECK(par(p)[P_SOLO] == 0.0f, "an empty place cannot be listened to");
    drop(p);
    /* a file that is written never gets one ring alone */
    p = make(SR, 4096); set(P_FREQ(2), 2457.0); set(P_CUT(2), 6.0); run_all(p, x, y, 96000, 512); drop(p);
    p = make(SR, 4096);
    const clap_plugin_render_t *rn = (const clap_plugin_render_t *)p->get_extension(p, CLAP_EXT_RENDER);
    CHECK(rn && !rn->has_hard_realtime_requirement(p) && rn->set(p, CLAP_RENDER_OFFLINE), "render extension");
    set(P_FREQ(2), 2457.0); set(P_CUT(2), 6.0); set(P_SOLO, 3.0); run_all(p, x, z, 96000, 512); drop(p);
    CHECK(memcmp(y, z, 96000 * sizeof(float)) == 0, "written files are never soloed");
  }

  printf("7. saved projects\n");
  {
    NEW(N); melody(x, N, SR, 0, 0.12f); tone(x, N, SR, 2457.0, 0.03f);
    const clap_plugin_t *p = search("to be saved", x, y, N, SR, 512), *q = make(SR, 4096);
    const clap_plugin_state_t *st = (const clap_plugin_state_t *)p->get_extension(p, CLAP_EXT_STATE);
    mem_t m; clap_ostream_t os = {&m, mem_write}; clap_istream_t is = {&m, mem_read};
    CHECK(told[P_CUT(0)] == (double)par(p)[P_CUT(0)] && told[P_FREQ(0)] == (double)par(p)[P_FREQ(0)] && told[P_FIND] == 0.0, "the host was told");
    float f = par(p)[P_FREQ(0)], c = par(p)[P_CUT(0)];
    set(P_FIND, 1.0); set(P_SOLO, 1.0); run_all(p, x, y, 4096, 512);
    memset(&m, 0, sizeof m); st->save(p, &os);
    st->load(q, &is);
    {
      const clap_plugin_params_t *pq = (const clap_plugin_params_t *)q->get_extension(q, CLAP_EXT_PARAMS);
      double find = 0.0, solo = 0.0;
      CHECK(pq->get_value(q, P_FIND, &find) && pq->get_value(q, P_SOLO, &solo) && find == 1.0 && solo == 1.0, "a host reads back exactly what it saved");
      told[P_FIND] = told[P_SOLO] = -1.0;
    }
    run_all(q, x, y, 4096, 512);
    CHECK(told[P_FIND] == 0.0 && told[P_SOLO] == 0.0, "the host is told that both are off");
    CHECK(par(q)[P_FREQ(0)] == f && par(q)[P_CUT(0)] == c, "the rings come back");
    CHECK(par(q)[P_FIND] == 0.0f && par(q)[P_SOLO] == 0.0f && !rings(q)->find.active, "a project that opens neither searches nor plays one ring alone");
    /* what a project from before this version holds: only the older parameters, then zeros */
    {
      uint32_t hdr[3] = {HR_STATE_MAGIC, 1u, HR_RING_BASE};
      float v[HR_MAX_PARAMS]; memset(v, 0, sizeof v);
      for (int i = 0; i < HR_RING_BASE; i++) v[i] = HR_PARAM_TABLE[i].def;
      v[2] = HR_PARAM_TABLE[2].min + 0.25f * (HR_PARAM_TABLE[2].max - HR_PARAM_TABLE[2].min);
      memset(&m, 0, sizeof m); memcpy(m.buf, hdr, sizeof hdr); memcpy(m.buf + sizeof hdr, v, sizeof v); m.len = sizeof hdr + sizeof v;
      CHECK(st->load(q, &is), "an old project loads");
      run_all(q, x, y, 4096, 512);
      int same = 1; for (int i = 0; i < HR_RING_BASE; i++) if (par(q)[i] != v[i]) same = 0;
      CHECK(same, "with its own settings");
      CHECK(count(q) == 0 && par(q)[P_AMT] == HR_PARAM_TABLE[P_AMT].def, "and without rings");
    }
    drop(p); drop(q);
    CHECK(HR_NUM_PARAMS == HR_RING_BASE + HR_RP_COUNT && HR_NUM_PARAMS <= HR_MAX_PARAMS, "rings are the last block");
    for (int i = 0; i < HR_NUM_PARAMS; i++) CHECK(HR_PARAM_TABLE[i].id == i, "parameter %d has its own number", i);
  }

  printf("8. silence, broken numbers, stopping\n");
  {
    const clap_plugin_t *p = make(SR, 4096);
    NEW(N); set(P_FREQ(0), 700.0); set(P_CUT(0), 6.0); set(P_FIND, 1.0);
    for (int i = 0; i < 6; i++) run_all(p, x, y, N, 512);
    CHECK(rings(p)->find.status == HR_RING_QUIET && par(p)[P_FIND] == 0.0f, "gives up in silence");
    CHECK(par(p)[P_CUT(0)] == 6.0f, "and keeps what was there");
    set(P_FIND, 1.0); melody(x, N, SR, 0, 0.12f); run_all(p, x, y, 48000, 512);
    set(P_FIND, 0.0); run_all(p, x, y, 512, 512);
    CHECK(!rings(p)->find.active && par(p)[P_CUT(0)] == 6.0f, "stopping keeps what was there");
    tone(x, N, SR, 2457.0, 0.03f);
    for (int i = 5000; i < 5100; i++) x[i] = i % 2 ? NAN : INFINITY;
    set(P_FIND, 1.0); run_all(p, x, y, N, 512);
    int ok = 1; for (int i = 0; i < N; i++) if (!isfinite(y[i])) ok = 0;
    CHECK(ok, "broken numbers stay out"); CHECK(has(p, 2457.0), "and do not stop the search");
    drop(p);
  }

  printf("9. no long step\n");
  {
    /* a held cluster of 70 tones, a few of them coming and going: the most the verdict can have to compare */
    NEW(N);
    for (int k = 0; k < 70; k++) for (int i = 0; i < N; i++)
      if (k % 7 != (int)(i / SR * 5.0) % 7) x[i] += 0.02f * (float)sin(2.0 * M_PI * 105.0 * pow(2.0, k / 10.0) * i / SR + k * k);
    hr_ring_finder *f = (hr_ring_finder *)calloc(1, sizeof *f);
    if (!f) return 1;
    hr_rf_init(f, (float)SR); hr_rf_start(f);
    long most = 0, all = 0; int i = 0, heard = 0;
    for (; i < N && f->active; i++) {
      work = 0;
      hr_rf_push(f, x[i], x[i]);
      all += work;
      if (work > most) most = work;
      if (!heard && f->frames >= HR_RF_FRAMES) heard = i;
    }
    CHECK(!f->active && f->frames == HR_RF_FRAMES, "the search ends");
    CHECK(all > 1000, "the work is counted (%ld)", all);
    CHECK(most <= 200, "one sample does at most %ld searches", most);
    CHECK(i - heard < 3000, "the verdict comes %d samples after the last sound it needs", i - heard);
    /* a jump in the song while the verdict is made does not lose it */
    hr_rf_start(f);
    for (i = 0; i < N && f->frames < HR_RF_FRAMES; i++) hr_rf_push(f, x[i], x[i]);
    hr_rf_seek(f);
    for (heard = i; i < N && f->active; i++) hr_rf_push(f, x[i], x[i]);
    CHECK(!f->active && i - heard < 3000, "still there after a jump");
    free(f);
  }

  printf("10. cost\n");
  {
    NEW(N); melody(x, N, SR, 0, 0.12f); tone(x, N, SR, 2457.0, 0.03f);
    double base = 0.0;
    for (int mode = 0; mode < 3; mode++) {
      const clap_plugin_t *p = make(SR, 4096);
      if (mode == 1) for (int b = 0; b < 8; b++) { set(P_FREQ(b), 300.0 * (b + 1)); set(P_CUT(b), 6.0); }
      double worst = 0.0;
      clock_t t0 = clock();
      for (int rep = 0; rep < 4; rep++) {
        if (mode == 2) set(P_FIND, 1.0);
        for (int i = 0; i + 128 <= N; i += 128) {
          clock_t a = clock(); run(p, x + i, y + i, 128);
          double t = (double)(clock() - a) / CLOCKS_PER_SEC; if (t > worst) worst = t;
        }
      }
      double pc = 100.0 * (double)(clock() - t0) / CLOCKS_PER_SEC / (4.0 * N / SR);
      if (!mode) base = pc;
      printf("  %-14s %.2f %% of one core (%+.2f), slowest block of 128: %.2f ms\n", mode == 0 ? "off" : mode == 1 ? "8 rings cut" : "searching", pc, pc - base, worst * 1000.0);
      drop(p);
    }
  }

  printf("hypnorack %s rings: %d checks, %d failed\n", HR_PLUG_NAME, checks, fails);
  if (!fails) printf("ALL PASSED\n");
  free(x); free(y); free(z);
  return fails ? 1 : 0;
}
