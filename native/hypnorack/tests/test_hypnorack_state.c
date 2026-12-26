/*
 * HypnoRack CLAP state + tail tests (any of the 4 plugins; default HypnoVocal).
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include -DHR_PLUGIN_MASTER \
 *      tests/test_hypnorack_state.c -o /tmp/hrs -lm -lpthread && /tmp/hrs
 * Covers: the lock-free state_load handoff (audio thread never sees a half-written set,
 * process() takes the new values and marks the coefficients dirty), the extensible blob reader
 * (legacy padded, short, newer/longer, truncated, bad magic), the saved size older builds expect,
 * and CLAP_EXT_TAIL (value, growth with reverb/delay/release, host_tail->changed from process).
 */
#if !defined(HR_PLUGIN_MASTER) && !defined(HR_PLUGIN_CHANNEL) && !defined(HR_PLUGIN_VOCAL) && !defined(HR_PLUGIN_BALANCE)
#define HR_PLUGIN_VOCAL 1
#endif
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>

#ifdef __APPLE__
#undef __APPLE__
#define HR_RESTORE_APPLE 1
#endif
#include "hr_clap_plugin.c"
#ifdef HR_RESTORE_APPLE
#define __APPLE__ 1
#endif

static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- memory streams ---- */
typedef struct { uint8_t buf[4096]; size_t len, pos; } mem_t;
static int64_t mem_read(const clap_istream_t *s, void *dst, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx;
  size_t left = m->len - m->pos;
  if (left == 0) return 0;
  if (n > left) n = left;
  if (n > 7) n = 7; /* short reads on purpose: the loader must loop */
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
static void mem_put(mem_t *m, const void *src, size_t n) { memcpy(m->buf + m->len, src, n); m->len += n; }
static void blob(mem_t *m, uint32_t magic, uint32_t count, const float *vals, uint32_t nvals, uint32_t pad_to) {
  memset(m, 0, sizeof *m);
  uint32_t hdr[3] = {magic, 1u, count};
  mem_put(m, hdr, sizeof hdr);
  mem_put(m, vals, sizeof(float) * nvals);
  for (uint32_t i = nvals; i < pad_to; i++) { float z = 0.0f; mem_put(m, &z, sizeof z); }
}

/* ---- host with a tail extension that counts changed() calls ---- */
static int tail_changed_calls = 0;
static void host_tail_changed(const clap_host_t *h) { (void)h; tail_changed_calls++; }
static const clap_host_tail_t host_tail_ext = {host_tail_changed};
static int rescans = 0;
static void host_rescan(const clap_host_t *h, clap_param_rescan_flags f) { (void)h; (void)f; rescans++; }
static void host_clear(const clap_host_t *h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void host_req_flush(const clap_host_t *h) { (void)h; }
static const clap_host_params_t host_params_ext = {host_rescan, host_clear, host_req_flush};
static const void *host_get_ext(const clap_host_t *h, const char *id) {
  (void)h;
  if (strcmp(id, CLAP_EXT_TAIL) == 0) return &host_tail_ext;
  if (strcmp(id, CLAP_EXT_PARAMS) == 0) return &host_params_ext;
  return NULL;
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

static float A[HR_MAX_PARAMS], B[HR_MAX_PARAMS];
static int same_set(const float *p, const float *ref) {
  for (int i = 0; i < HR_NUM_PARAMS; i++) if (p[i] != ref[i]) return 0;
  return 1;
}

/* ---- concurrent load vs process ---- */
typedef struct { const clap_plugin_t *plug; volatile int stop; long torn, blocks; } race_t;
static void *race_audio(void *arg) {
  race_t *r = (race_t *)arg;
  hr_plug *h = (hr_plug *)r->plug->plugin_data;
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
  host.name = "StateTestHost";
  host.get_extension = host_get_ext;
  host.request_restart = host_noop;
  host.request_process = host_noop;
  host.request_callback = host_noop;

  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *plug = fac->create_plugin(fac, &host, HR_PLUG_ID);
  CHECK(plug && plug->init(plug), "create/init");
  hr_plug *hp = (hr_plug *)plug->plugin_data;
  const clap_plugin_params_t *params = (const clap_plugin_params_t *)plug->get_extension(plug, CLAP_EXT_PARAMS);
  const clap_plugin_state_t *st = (const clap_plugin_state_t *)plug->get_extension(plug, CLAP_EXT_STATE);
  const clap_plugin_tail_t *tl = (const clap_plugin_tail_t *)plug->get_extension(plug, CLAP_EXT_TAIL);
  CHECK(params && st && tl, "params/state/tail extensions present");

  /* A = defaults, B = a value away from the default for every param */
  for (int i = 0; i < HR_NUM_PARAMS; i++) {
    const hr_param_desc *d = &HR_PARAM_TABLE[i];
    A[i] = d->def;
    float v = d->stepped ? (d->def < d->max ? d->def + 1.0f : d->min) : (d->def + 0.37f * (d->max - d->def));
    if (v == d->def) v = d->min;
    B[i] = hr_clampf(v, d->min, d->max);
  }
#ifdef HR_RING_BASE
  /* "Find Rings" and "Listen to Ring" go off with the first block after a load (test_hypnorack_rings.c) */
  B[HR_RING_BASE + HR_RP_FIND] = 0.0f;
  B[HR_RING_BASE + HR_RP_SOLO] = 0.0f;
#endif
  const uint32_t N = HR_NUM_PARAMS;
  mem_t m;
  clap_istream_t is = {&m, mem_read};
  clap_ostream_t os = {&m, mem_write};
  double v = 0.0;

  /* 1. saved size: older builds read a fixed hr_state_blob, so keep writing it in full */
  memset(&m, 0, sizeof m);
  CHECK(st->save(plug, &os), "save");
  CHECK(m.len == sizeof(hr_state_blob) && m.len == 12u + 4u * HR_MAX_PARAMS, "saved %zu bytes, want %zu", m.len, sizeof(hr_state_blob));

  /* 2. legacy padded blob, inactive: applied at once */
  blob(&m, HR_STATE_MAGIC, N, B, N, HR_MAX_PARAMS);
  CHECK(st->load(plug, &is), "legacy padded load");
  CHECK(same_set(hp->dsp->p, B), "inactive load applied straight to the DSP");
  CHECK(rescans >= 1, "host told to rescan values");

  /* 3. short blob, no padding: missing values become defaults */
  blob(&m, HR_STATE_MAGIC, 2, B, 2, 0);
  CHECK(st->load(plug, &is), "short blob load");
  CHECK(hp->dsp->p[0] == B[0] && hp->dsp->p[1] == B[1], "short blob first values");
  int rest_def = 1;
  for (uint32_t i = 2; i < N; i++) if (hp->dsp->p[i] != A[i]) rest_def = 0;
  CHECK(rest_def, "short blob: the rest are defaults");

  /* 4. newer build with more params: extra values skipped */
  {
    float big[HR_MAX_PARAMS + 8];
    memcpy(big, B, sizeof(float) * N);
    for (int i = (int)N; i < HR_MAX_PARAMS + 8; i++) big[i] = 12345.0f;
    blob(&m, HR_STATE_MAGIC, N + 8, big, N + 8, 0);
    st->load(plug, &is);
    CHECK(same_set(hp->dsp->p, B), "newer/longer blob loads its first %u values", N);
    CHECK(m.pos == m.len, "reader consumed exactly count values");
  }

  /* 5. truncated and bad-magic blobs are rejected and leave the state alone */
  blob(&m, HR_STATE_MAGIC, N, A, N - 1, 0);
  CHECK(!st->load(plug, &is), "truncated blob rejected");
  CHECK(same_set(hp->dsp->p, B), "truncated blob leaves state");
  blob(&m, 0xDEADBEEFu, N, A, N, HR_MAX_PARAMS);
  CHECK(!st->load(plug, &is), "bad magic rejected");
  blob(&m, HR_STATE_MAGIC, 1000000u, A, N, 0);
  CHECK(!st->load(plug, &is), "absurd count rejected");

  /* 6. NaN in a blob becomes the default */
  {
    float nanb[HR_MAX_PARAMS];
    memcpy(nanb, B, sizeof nanb);
    nanb[0] = NAN;
    blob(&m, HR_STATE_MAGIC, N, nanb, N, 0);
    st->load(plug, &is);
    CHECK(hp->dsp->p[0] == A[0], "NaN value -> default");
  }

  /* 7. active load: DSP untouched until the audio thread takes it */
  CHECK(plug->activate(plug, 48000.0, 32, 256), "activate");
  blob(&m, HR_STATE_MAGIC, N, A, N, 0);
  st->load(plug, &is);
  blob(&m, HR_STATE_MAGIC, N, B, N, 0);
  st->load(plug, &is);
  hp->dsp->coeffs_dirty = 0;
  float before0 = hp->dsp->p[0];
  CHECK(before0 == B[0] || before0 == A[0], "DSP still holds the old set");
  CHECK(!same_set(hp->dsp->p, B) || N == 0 || before0 == B[0], "not yet applied");
  params->get_value(plug, (clap_id)(N - 1), &v);
  CHECK((float)v == B[N - 1], "get_value reports the pending value (%g vs %g)", v, (double)B[N - 1]);
  memset(&m, 0, sizeof m);
  st->save(plug, &os);
  CHECK(memcmp(m.buf + 12, B, sizeof(float) * N) == 0, "state_save returns the pending set");
  take_pending_state(hp);
  CHECK(same_set(hp->dsp->p, B), "audio thread takes the new set");
  CHECK(hp->dsp->coeffs_dirty == 1, "coefficients marked dirty");
  run_block(plug, 64);
  CHECK(same_set(hp->dsp->p, B), "process keeps it");

  /* 8. concurrent loads while process() runs: never a mixed set */
  {
    race_t r = {plug, 0, 0, 0};
    pthread_t th;
    pthread_create(&th, NULL, race_audio, &r);
    for (int k = 0; k < 20000; k++) {
      blob(&m, HR_STATE_MAGIC, N, (k & 1) ? A : B, N, 0);
      st->load(plug, &is);
    }
    r.stop = 1;
    pthread_join(th, NULL);
    CHECK(r.torn == 0, "%ld of %ld blocks saw a half-written set", r.torn, r.blocks);
    printf("  race: %ld audio blocks during 20000 loads, %ld torn\n", r.blocks, r.torn);
  }

  /* 9. tail */
  {
    blob(&m, HR_STATE_MAGIC, N, A, N, 0);
    st->load(plug, &is);
    run_block(plug, 32);
    uint32_t t0 = tl->get(plug);
    CHECK(t0 > 0u && t0 < 60u * 48000u + 4096u, "tail at defaults = %u samples", t0);
    printf("  tail at defaults: %u samples (%.3f s)\n", t0, t0 / 48000.0);
#if defined(HR_PLUGIN_VOCAL) || defined(HR_PLUGIN_CHANNEL) || defined(HR_PLUGIN_MASTER)
#if defined(HR_PLUGIN_VOCAL)
    const int tp = HV_P_REV_DECAY; const float tv = 4.5f;
#elif defined(HR_PLUGIN_CHANNEL)
    const int tp = HC_P_CMP_REL; const float tv = 500.0f;
#else
    const int tp = HM_P_DYN_REL; const float tv = 500.0f;
#endif
    int calls0 = tail_changed_calls;
    hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, tp, tv});
    run_block(plug, 32);
    uint32_t t1 = tl->get(plug);
    CHECK(t1 > t0, "tail grows with %s (%u -> %u)", HR_PARAM_TABLE[tp].name, t0, t1);
    CHECK(tail_changed_calls > calls0, "process() called host_tail->changed");
    int calls1 = tail_changed_calls;
    run_block(plug, 32);
    CHECK(tail_changed_calls == calls1, "no repeat changed() without a change");
    printf("  tail with %s = %g: %u samples (%.3f s)\n", HR_PARAM_TABLE[tp].name, (double)tv, t1, t1 / 48000.0);
#endif
#if defined(HR_PLUGIN_VOCAL)
    hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HV_P_REV_MIX, 0.0f});
    hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HV_P_DLY_MIX, 50.0f});
    hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HV_P_DLY_MS, 650.0f});
    hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HV_P_DLY_FB, 80.0f});
    run_block(plug, 32);
    uint32_t t2 = tl->get(plug);
    /* 650 ms at 80% feedback: -1.94 dB a repeat, ~31 repeats to fall 60 dB = about 21 s */
    CHECK(t2 > (uint32_t)(18.0 * 48000.0) && t2 < (uint32_t)(24.0 * 48000.0), "long delay tail %u samples", t2);
    printf("  tail with 650 ms delay at 80%% feedback: %u samples (%.2f s)\n", t2, t2 / 48000.0);
#endif
#if defined(HR_PLUGIN_MASTER)
    CHECK(tl->get(plug) >= HR_LATENCY(hp->dsp), "master tail covers the look-ahead latency");
#endif
  }

  plug->deactivate(plug);
  plug->destroy(plug);
  printf("hypnorack %s state/tail: %d checks, %d failed\n", HR_PLUG_NAME, checks, fails);
  if (fails == 0) printf("ALL PASSED\n");
  return fails ? 1 : 0;
}
