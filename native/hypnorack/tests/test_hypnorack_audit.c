/*
 * HypnoRack stability audit (Midnight Ratchet wave 4): one plug-in per build.
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include -DHR_PLUGIN_BALANCE \
 *      tests/test_hypnorack_audit.c -o /tmp/hra -lm -lpthread && /tmp/hra
 * Covers, through the real CLAP entry points:
 *  - NaN / Inf / huge input bursts never reach the output, and the plug-in recovers afterwards
 *  - random parameters x sample rates 44.1-192 kHz x block sizes 1-4096 stay finite and bounded
 *  - mono in / mono out, missing input buffer (output is silence, not stale memory)
 *  - out-of-range / non-finite parameter events and GUI messages are ignored or clamped
 *  - state_load on truncated, corrupt and oversized blobs never crashes and never loads garbage
 *  - text_to_value(NULL) is rejected
 */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#ifndef HR_PLUGIN_MASTER
#ifndef HR_PLUGIN_CHANNEL
#ifndef HR_PLUGIN_VOCAL
#ifndef HR_PLUGIN_BALANCE
#define HR_PLUGIN_VOCAL 1
#endif
#endif
#endif
#endif
#ifdef __APPLE__
#undef __APPLE__
#define HR_RESTORE_APPLE 1
#endif
#include "hr_clap_plugin.c"
#ifdef HR_RESTORE_APPLE
#define __APPLE__ 1
#endif

static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static const void *host_ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static void host_noop(const clap_host_t *h) { (void)h; }

/* ---- input events ---- */
typedef struct { clap_event_param_value_t ev[64]; uint32_t n; } evlist_t;
static uint32_t ev_size(const clap_input_events_t *l) { return ((const evlist_t *)l->ctx)->n; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) {
  const evlist_t *e = (const evlist_t *)l->ctx; return i < e->n ? &e->ev[i].header : NULL;
}
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }
static void ev_param(evlist_t *e, uint32_t id, double v) {
  clap_event_param_value_t *p = &e->ev[e->n++];
  memset(p, 0, sizeof *p);
  p->header.size = sizeof *p; p->header.type = CLAP_EVENT_PARAM_VALUE; p->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  p->param_id = id; p->note_id = -1; p->port_index = -1; p->channel = -1; p->key = -1; p->value = v;
}

#define MAXN 4096
static float inL[MAXN], inR[MAXN], outL[MAXN], outR[MAXN];

/* one process() call; in_ch / out_ch 0 means "no buffer" */
static void run(const clap_plugin_t *pl, uint32_t n, uint32_t in_ch, uint32_t out_ch, evlist_t *evs) {
  float *ip[2] = {inL, inR}, *op[2] = {outL, outR};
  clap_audio_buffer_t ib = {ip, NULL, in_ch, 0, 0}, ob = {op, NULL, out_ch, 0, 0};
  evlist_t none = {.n = 0};
  clap_input_events_t ie = {evs ? evs : &none, ev_size, ev_get};
  clap_output_events_t oe = {NULL, out_push};
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  pr.frames_count = n; pr.steady_time = -1;
  pr.audio_inputs = &ib; pr.audio_inputs_count = in_ch ? 1 : 0;
  pr.audio_outputs = &ob; pr.audio_outputs_count = out_ch ? 1 : 0;
  pr.in_events = &ie; pr.out_events = &oe;
  assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
}

static uint32_t rng = 0x1234567u;
static float frand(void) { rng = rng * 1664525u + 1013904223u; return (float)(rng >> 8) / 16777216.0f; }

static void fill_sine(uint32_t n, float amp, double *ph, double inc) {
  for (uint32_t i = 0; i < n; i++) { inL[i] = amp * (float)sin(*ph); inR[i] = amp * (float)sin(*ph * 1.01); *ph += inc; }
}
static int out_ok(uint32_t n, int stereo, float lim) {
  for (uint32_t i = 0; i < n; i++) {
    if (!isfinite(outL[i]) || fabsf(outL[i]) > lim) return 0;
    if (stereo && (!isfinite(outR[i]) || fabsf(outR[i]) > lim)) return 0;
  }
  return 1;
}

typedef struct { const uint8_t *b; size_t n, pos, chunk; } rd_t;
static int64_t rd(const clap_istream_t *s, void *dst, uint64_t want) {
  rd_t *r = (rd_t *)s->ctx; size_t left = r->n - r->pos;
  if (want > left) want = left;
  if (r->chunk && want > r->chunk) want = r->chunk;
  memcpy(dst, r->b + r->pos, want); r->pos += want; return (int64_t)want;
}
typedef struct { uint8_t b[8192]; size_t n; } wr_t;
static int64_t wr(const clap_ostream_t *s, const void *src, uint64_t n) {
  wr_t *w = (wr_t *)s->ctx; if (w->n + n > sizeof w->b) return -1; memcpy(w->b + w->n, src, n); w->n += n; return (int64_t)n;
}
static bool load_bytes(const clap_plugin_t *pl, const void *b, size_t n, size_t chunk) {
  const clap_plugin_state_t *st = (const clap_plugin_state_t *)pl->get_extension(pl, CLAP_EXT_STATE);
  rd_t r = {(const uint8_t *)b, n, 0, chunk};
  clap_istream_t is = {&r, rd};
  return st->load(pl, &is);
}

static int params_in_range(const hr_plug *h) {
  for (int i = 0; i < HR_NUM_PARAMS; i++) {
    float v = h->dsp->p[i];
    if (!isfinite(v) || v < HR_PARAM_TABLE[i].min || v > HR_PARAM_TABLE[i].max) return 0;
  }
  return 1;
}

int main(void) {
  clap_host_t host; memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION; host.name = "AuditHost"; host.get_extension = host_ext;
  host.request_restart = host_noop; host.request_process = host_noop; host.request_callback = host_noop;
  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *pl = fac->create_plugin(fac, &host, HR_PLUG_ID);
  assert(pl && pl->init(pl));
  hr_plug *h = (hr_plug *)pl->plugin_data;
  const clap_plugin_params_t *pp = (const clap_plugin_params_t *)pl->get_extension(pl, CLAP_EXT_PARAMS);
  printf("== %s audit\n", HR_PLUG_NAME);

  /* 1. Non-finite input bursts at every sample rate: output stays finite, then recovers */
  static const double rates[] = {44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0};
  for (int ri = 0; ri < 6; ri++) {
    assert(pl->activate(pl, rates[ri], 1, MAXN));
    double ph = 0.0, inc = 2.0 * M_PI * 220.0 / rates[ri];
    int ok = 1, recovered = 0;
    for (int blk = 0; blk < 400; blk++) {
      fill_sine(256, 0.4f, &ph, inc);
      if (blk == 20) { inL[7] = NAN; inR[9] = INFINITY; inL[100] = -INFINITY; inR[200] = 1e30f; inL[201] = -1e30f; }
      if (blk == 21) for (int i = 0; i < 256; i++) { inL[i] = NAN; inR[i] = (i & 1) ? INFINITY : -INFINITY; }
      run(pl, 256, 2, 2, NULL);
      if (!out_ok(256, 1, 64.0f)) { if (ok) printf("    %.0f Hz: first bad block %d\n", rates[ri], blk); ok = 0; }
      if (blk > 300) { float e = 0; for (int i = 0; i < 256; i++) e += fabsf(outL[i]); if (e > 1.0f) recovered = 1; }
    }
    CHECK(ok, "%.0f Hz: NaN/Inf/1e30 input reached the output", rates[ri]);
    CHECK(recovered, "%.0f Hz: no signal after a non-finite burst (state stuck)", rates[ri]);
    pl->deactivate(pl);
  }

  /* 2. Fuzz: random params x rates x block sizes 1..4096 (incl. mono in / mono out) */
  {
    int ok = 1;
    for (int trial = 0; trial < 60 && ok; trial++) {
      double sr = rates[trial % 6];
      assert(pl->activate(pl, sr, 1, MAXN));
      double ph = 0.0, inc = 2.0 * M_PI * (55.0 + 2000.0 * frand()) / sr;
      for (int blk = 0; blk < 24 && ok; blk++) {
        evlist_t e = {.n = 0};
        for (int k = 0; k < 6; k++) {
          uint32_t id = (uint32_t)(frand() * HR_NUM_PARAMS);
          const hr_param_desc *d = &HR_PARAM_TABLE[id];
          float u = frand();
          double v = (u < 0.15f) ? d->min : (u < 0.3f ? d->max : d->min + (d->max - d->min) * frand());
          if (id == 0) v = (frand() < 0.8f) ? 0.0 : 1.0; /* mostly un-bypassed */
          ev_param(&e, id, v);
        }
        if (blk == 5) { ev_param(&e, 9999u, 1.0); ev_param(&e, 1u, NAN); ev_param(&e, 2u, INFINITY); }
        static const uint32_t sizes[] = {1, 2, 3, 15, 16, 17, 64, 127, 256, 511, 1024, 2048, 4096};
        uint32_t n = sizes[(uint32_t)(frand() * 13) % 13];
        fill_sine(n, 0.9f, &ph, inc);
        uint32_t ic = (blk % 7 == 3) ? 1u : 2u, oc = (blk % 5 == 4) ? 1u : 2u;
        run(pl, n, ic, oc, &e);
        /* +18 dB trim and +18 dB output on a 0.9 sine is a legal +38 dBFS float stack: runaway = beyond +60 dBFS */
        if (!out_ok(n, oc == 2, 1000.0f)) { ok = 0; printf("    trial %d blk %d sr %.0f n %u\n", trial, blk, sr, n); }
        if (!params_in_range(h)) { ok = 0; printf("    params out of range after events\n"); }
      }
      pl->deactivate(pl);
    }
    CHECK(ok, "parameter / rate / block-size fuzz produced non-finite or runaway output");
  }

  /* 3. Missing input buffer: the output is silence, never stale memory */
  {
    assert(pl->activate(pl, 48000.0, 1, MAXN));
    for (int i = 0; i < 512; i++) { outL[i] = 123.0f; outR[i] = -77.0f; }
    run(pl, 512, 0, 2, NULL);
    int zero = 1;
    for (int i = 0; i < 512; i++) if (outL[i] != 0.0f || outR[i] != 0.0f) zero = 0;
    CHECK(zero, "no input buffer: output buffer left with stale data instead of silence");
    pl->deactivate(pl);
  }

  /* 4. GUI queue flood with junk ids / values never crashes and never leaves a param out of range */
  {
    for (int i = 0; i < 2000; i++) {
      hr_gui_msg m = {HR_MSG_PARAM, (int)(frand() * 200.0f) - 50, (i & 1) ? NAN : 1e9f};
      if (i % 3 == 0) m.type = (int)(frand() * 12.0f);
      if (m.type == HR_MSG_AI_START || m.type == HR_MSG_AI_START_FULL || m.type == HR_MSG_AI_APPLY_NOW) m.type = HR_MSG_PARAM;
      hr_spsc_push(&h->dsp->gui_q, m);
      if ((i & 255) == 255) pp->flush(pl, NULL, NULL);
    }
    pp->flush(pl, NULL, NULL);
    CHECK(params_in_range(h), "GUI junk messages left a parameter out of range");
  }

  /* 5. State: round trip, every truncation, corrupt magic, huge count, NaN values, 1-byte reads */
  {
    const clap_plugin_state_t *st = (const clap_plugin_state_t *)pl->get_extension(pl, CLAP_EXT_STATE);
    wr_t w = {.n = 0};
    clap_ostream_t os = {&w, wr};
    CHECK(st->save(pl, &os), "state_save failed");
    float before[HR_MAX_PARAMS];
    memcpy(before, h->dsp->p, sizeof before);
    int trunc_ok = 1;
    for (size_t cut = 0; cut < 12 + 4 * (size_t)HR_NUM_PARAMS; cut++) {
      if (load_bytes(pl, w.b, cut, 0)) trunc_ok = 0;
      if (memcmp(before, h->dsp->p, sizeof(float) * HR_NUM_PARAMS) != 0) trunc_ok = 0;
    }
    CHECK(trunc_ok, "a truncated state loaded or changed parameters");
    CHECK(load_bytes(pl, w.b, w.n, 1), "full state with 1-byte reads failed");
    CHECK(load_bytes(pl, w.b, w.n, 3), "full state with 3-byte reads failed");
    uint8_t bad[64]; memset(bad, 0xFF, sizeof bad);
    CHECK(!load_bytes(pl, bad, sizeof bad, 0), "garbage state accepted");
    uint32_t hdr[3] = {HR_STATE_MAGIC, 1u, 0xFFFFFFFFu};
    CHECK(!load_bytes(pl, hdr, sizeof hdr, 0), "state with a 4-billion count accepted");
    struct { uint32_t h[3]; float v[HR_MAX_PARAMS]; } nanb;
    nanb.h[0] = HR_STATE_MAGIC; nanb.h[1] = 1u; nanb.h[2] = HR_NUM_PARAMS;
    for (int i = 0; i < HR_MAX_PARAMS; i++) nanb.v[i] = (i & 1) ? NAN : -INFINITY;
    CHECK(load_bytes(pl, &nanb, 12 + 4 * HR_NUM_PARAMS, 0), "NaN-valued state rejected outright");
    CHECK(params_in_range(h), "NaN-valued state loaded out-of-range params");
  }

  /* 6. text_to_value rejects NULL / junk; value_to_text survives any id */
  {
    double v = 0.0; char buf[64];
    CHECK(!pp->text_to_value(pl, 0, NULL, &v), "text_to_value(NULL) accepted");
    CHECK(!pp->text_to_value(pl, 0, "abc", &v), "text_to_value(\"abc\") accepted");
    CHECK(!pp->value_to_text(pl, 100000u, 1.0, buf, sizeof buf), "value_to_text(bad id) accepted");
  }

  pl->destroy(pl);
  printf("%s audit: %d checks, %d failure(s)\n", HR_PLUG_NAME, checks, fails);
  return fails ? 1 : 0;
}
