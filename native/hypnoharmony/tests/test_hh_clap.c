/*
 * HypnoHarmony CLAP wrapper tests: lock-free state handoff + CLAP_EXT_TAIL.
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hh_clap.c \
 *      -o /tmp/hhc -lm -lpthread && /tmp/hhc
 * state_load used to memcpy straight over dsp->p while the audio thread could be reading it.
 * It now publishes through a seqlock that process() takes at the start of a block:
 *   - inactive: applied at once; active: DSP untouched until the audio thread takes it,
 *     get_value/state_save report the pending values meanwhile;
 *   - 20000 loads racing process() never leave a half-written parameter set;
 *   - HHM2 (newer, with unknown ids), HHM1 legacy and truncated blobs still behave as before.
 * Tail: grows with reverb size / delay feedback, covers latency, host_tail->changed from process.
 */
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>

#ifdef __APPLE__
#undef __APPLE__
#define HH_RESTORE_APPLE 1
#endif
#include "hh_clap.c"
#ifdef HH_RESTORE_APPLE
#define __APPLE__ 1
#endif

static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

typedef struct { uint8_t buf[8192]; size_t len, pos; } mem_t;
static int64_t mem_read(const clap_istream_t *s, void *dst, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx;
  size_t left = m->len - m->pos;
  if (left == 0) return 0;
  if (n > left) n = left;
  memcpy(dst, m->buf + m->pos, (size_t)n);
  m->pos += (size_t)n;
  return (int64_t)n;
}
static int64_t mem_write(const clap_ostream_t *s, const void *src, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx;
  if (m->len + n > sizeof m->buf) return -1;
  memcpy(m->buf + m->len, src, (size_t)n);
  m->len += (size_t)n;
  return (int64_t)n;
}
static void put(mem_t *m, const void *src, size_t n) { memcpy(m->buf + m->len, src, n); m->len += n; }
/* HHM2 blob of the whole set, optionally with an unknown id and/or cut short */
static void blob_v2(mem_t *m, const float *vals, int extra_unknown, uint32_t keep) {
  memset(m, 0, sizeof *m);
  uint32_t n = (uint32_t)HH_NUM_PARAMS + (extra_unknown ? 1u : 0u);
  uint32_t hdr[3] = {HH_STATE_MAGIC_V2, HH_STATE_VERSION, n};
  put(m, hdr, sizeof hdr);
  for (uint32_t i = 0; i < (uint32_t)HH_NUM_PARAMS && i < keep; i++) {
    struct { uint32_t id; float v; } r = {(uint32_t)hh_param_table[i].id, vals[hh_param_table[i].id]};
    put(m, &r, sizeof r);
  }
  if (extra_unknown && keep > (uint32_t)HH_NUM_PARAMS) {
    struct { uint32_t id; float v; } r = {9999u, 1.0f};
    put(m, &r, sizeof r);
  }
}

static int tail_changed = 0;
static void host_tail_changed(const clap_host_t *h) { (void)h; tail_changed++; }
static const clap_host_tail_t host_tail_ext = {host_tail_changed};
static const void *host_get_ext(const clap_host_t *h, const char *id) {
  (void)h;
  return strcmp(id, CLAP_EXT_TAIL) == 0 ? &host_tail_ext : NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static uint32_t no_in_size(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *no_in_get(const clap_input_events_t *l, uint32_t i) { (void)l; (void)i; return NULL; }
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }

static float inL[256], inR[256], outL[256], outR[256];
static void run_block(const clap_plugin_t *plug, uint32_t n) {
  float *ip[2] = {inL, inR}, *op[2] = {outL, outR};
  clap_audio_buffer_t ib = {ip, NULL, 2, 0, 0}, ob = {op, NULL, 2, 0, 0};
  clap_input_events_t ie = {NULL, no_in_size, no_in_get};
  clap_output_events_t oe = {NULL, out_push};
  clap_process_t pr;
  memset(&pr, 0, sizeof pr);
  pr.frames_count = n;
  pr.audio_inputs = &ib; pr.audio_inputs_count = 1;
  pr.audio_outputs = &ob; pr.audio_outputs_count = 1;
  pr.in_events = &ie; pr.out_events = &oe;
  plug->process(plug, &pr);
}

static float A[HH_NUM_PARAMS], B[HH_NUM_PARAMS];
static int same_set(const float *p, const float *ref) {
  for (int i = 0; i < HH_NUM_PARAMS; i++) if (p[i] != ref[i]) return 0;
  return 1;
}

typedef struct { const clap_plugin_t *plug; volatile int stop; long torn, blocks; } race_t;
static void *race_audio(void *arg) {
  race_t *r = (race_t *)arg;
  hh_plug *h = (hh_plug *)r->plug->plugin_data;
  while (!r->stop) {
    run_block(r->plug, 32);
    if (!same_set(h->dsp->p, A) && !same_set(h->dsp->p, B)) r->torn++;
    r->blocks++;
  }
  return NULL;
}

int main(void) {
  clap_host_t host;
  memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION;
  host.name = "HHClapTest";
  host.get_extension = host_get_ext;
  host.request_restart = host_noop;
  host.request_process = host_noop;
  host.request_callback = host_noop;

  CHECK(clap_entry.init("/tmp"), "entry init");
  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *plug = fac->create_plugin(fac, &host, "org.hypnomix.hypnoharmony");
  CHECK(plug && plug->init(plug), "create/init");
  hh_plug *hp = (hh_plug *)plug->plugin_data;
  const clap_plugin_params_t *params = (const clap_plugin_params_t *)plug->get_extension(plug, CLAP_EXT_PARAMS);
  const clap_plugin_state_t *st = (const clap_plugin_state_t *)plug->get_extension(plug, CLAP_EXT_STATE);
  const clap_plugin_tail_t *tl = (const clap_plugin_tail_t *)plug->get_extension(plug, CLAP_EXT_TAIL);
  CHECK(params && st && tl, "params/state/tail extensions present");

  memcpy(A, hp->dsp->p, sizeof A);
  for (int i = 0; i < HH_NUM_PARAMS; i++) {
    const hh_param_desc *d = &hh_param_table[i];
    float def = A[d->id];
    float v = d->stepped ? (def < d->max ? def + 1.0f : d->min) : def + 0.37f * (d->max - def);
    if (v == def) v = (def == d->min) ? d->max : d->min;
    B[d->id] = hh_clampf(v, d->min, d->max);
  }
  mem_t m;
  clap_istream_t is = {&m, mem_read};
  clap_ostream_t os = {&m, mem_write};
  double v = 0.0;
  const uint32_t ALL = 1000000u;

  /* 1. inactive load applies at once (unknown id skipped) */
  blob_v2(&m, B, 1, ALL);
  CHECK(st->load(plug, &is), "HHM2 load with an unknown id");
  CHECK(same_set(hp->dsp->p, B), "inactive load applied to the DSP");

  /* 2. truncated HHM2 rejected, state kept */
  blob_v2(&m, A, 0, (uint32_t)HH_NUM_PARAMS / 2);
  CHECK(!st->load(plug, &is), "truncated blob rejected");
  CHECK(same_set(hp->dsp->p, B), "truncated blob leaves state");

  /* 3. HHM1 legacy short blob: first values loaded, Voice Leading / Hold forced off */
  {
    memset(&m, 0, sizeof m);
    uint32_t hdr[3] = {HH_STATE_MAGIC_V1, 1u, 3u};
    put(&m, hdr, sizeof hdr);
    put(&m, A, 3 * sizeof(float));
    CHECK(st->load(plug, &is), "HHM1 load");
    CHECK(hp->dsp->p[0] == A[0] && hp->dsp->p[2] == A[2], "HHM1 values");
    CHECK(hp->dsp->p[HH_P_VOICE_LEADING] == 0.0f && hp->dsp->p[HH_P_HOLD] == 0.0f, "HHM1 keeps the old sound");
  }

  /* 4. active load: DSP untouched until the audio thread takes it */
  CHECK(plug->activate(plug, 48000.0, 32, 256), "activate");
  blob_v2(&m, A, 0, ALL);
  st->load(plug, &is);
  run_block(plug, 32);
  CHECK(same_set(hp->dsp->p, A), "process takes the loaded set");
  blob_v2(&m, B, 0, ALL);
  st->load(plug, &is);
  CHECK(same_set(hp->dsp->p, A), "DSP not written by state_load while active");
  int last = hh_param_table[HH_NUM_PARAMS - 1].id;
  params->get_value(plug, (clap_id)last, &v);
  CHECK((float)v == B[last], "get_value reports the pending value");
  memset(&m, 0, sizeof m);
  st->save(plug, &os);
  {
    int ok = 1;
    for (uint32_t i = 0; i < (uint32_t)HH_NUM_PARAMS; i++) {
      struct { uint32_t id; float v; } r;
      memcpy(&r, m.buf + 12 + 8 * i, sizeof r);
      if (r.id < HH_NUM_PARAMS && r.v != B[r.id]) ok = 0;
    }
    CHECK(ok, "state_save returns the pending set");
  }
  run_block(plug, 32);
  CHECK(same_set(hp->dsp->p, B), "next block takes the new set");

  /* 5. loads racing process(): never a mixed set */
  {
    race_t r = {plug, 0, 0, 0};
    pthread_t th;
    pthread_create(&th, NULL, race_audio, &r);
    for (int k = 0; k < 20000; k++) {
      blob_v2(&m, (k & 1) ? A : B, 0, ALL);
      st->load(plug, &is);
    }
    r.stop = 1;
    pthread_join(th, NULL);
    CHECK(r.torn == 0, "%ld of %ld blocks saw a half-written set", r.torn, r.blocks);
    printf("  race: %ld audio blocks during 20000 loads, %ld torn\n", r.blocks, r.torn);
  }

  /* 6. tail */
  {
    blob_v2(&m, A, 0, ALL);
    st->load(plug, &is);
    run_block(plug, 32);
    uint32_t t0 = tl->get(plug);
    CHECK(t0 >= hh_latency_samples(hp->dsp) && t0 < 60u * 48000u + 48000u, "tail at defaults %u", t0);
    printf("  tail at defaults: %u samples (%.2f s)\n", t0, t0 / 48000.0);
    int c0 = tail_changed;
    hh_spsc_push(&hp->dsp->gui_q, (hh_gui_msg){HH_MSG_PARAM, HH_P_REVERB_SIZE, 1.0f});
    hh_spsc_push(&hp->dsp->gui_q, (hh_gui_msg){HH_MSG_PARAM, HH_P_DELAY_FB, 0.75f});
    hh_spsc_push(&hp->dsp->gui_q, (hh_gui_msg){HH_MSG_PARAM, HH_P_DELAY_MS, 600.0f});
    run_block(plug, 32);
    uint32_t t1 = tl->get(plug);
    CHECK(t1 > t0, "tail grows with reverb size + delay feedback (%u -> %u)", t0, t1);
    CHECK(tail_changed > c0, "process() called host_tail->changed");
    int c1 = tail_changed;
    run_block(plug, 32);
    CHECK(tail_changed == c1, "no repeat changed() without a change");
    printf("  tail with size 1.0, 600 ms @ 75%%: %u samples (%.2f s)\n", t1, t1 / 48000.0);
    /* 600 ms at 75% feedback: -2.5 dB a repeat, 24 repeats to -60 dB = about 15 s */
    CHECK(t1 > 13u * 48000u && t1 < 18u * 48000u, "delay tail ~15 s, got %.2f s", t1 / 48000.0);
  }

  plug->deactivate(plug);
  plug->destroy(plug);
  clap_entry.deinit();
  printf("hypnoharmony clap: %d checks, %d failed\n", checks, fails);
  if (fails == 0) printf("ALL PASSED\n");
  return fails ? 1 : 0;
}
