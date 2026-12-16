/*
 * HypnoBoard CLAP regression tests (Lane 17 audit, 2026-12-16):
 *  - MIDI CC#120 / #121 / #123 (sound off / reset controllers / all notes off, sent by hosts on stop)
 *    release a CC#64-latched Hold; CC#121 also hands expression back to the panel knobs
 *  - one NaN / Inf input sample no longer leaves the board outputting NaN until reset()
 *  - a 1e30 input spike no longer recirculates through delays at ~1e26 (input held at +36 dBFS)
 *  - a block with no usable input silences the output
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I tests -I <clap>/include tests/test_hb_midi_cc.c -o /tmp/hbm -lm && /tmp/hbm
 */
#include <math.h>
#include <stdio.h>
#include <string.h>
#ifdef __APPLE__
#undef __APPLE__
#endif
#include "hb_clap.c"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void h_noop(const clap_host_t *h) { (void)h; }
static const void *h_ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static const clap_host_t host = {CLAP_VERSION_INIT, NULL, "t", "t", "", "1", h_ext, h_noop, h_noop, h_noop};
static clap_event_midi_t evs[8]; static uint32_t nev;
static uint32_t ev_size(const clap_input_events_t *l) { (void)l; return nev; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) { (void)l; return &evs[i].header; }
static const clap_input_events_t in_ev = {NULL, ev_size, ev_get};
static bool push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }
static const clap_output_events_t out_ev = {NULL, push};
static void cc(int n, int v) {
  clap_event_midi_t *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->header.size = sizeof *e; e->header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->header.type = CLAP_EVENT_MIDI;
  e->data[0] = 0xB0; e->data[1] = (uint8_t)n; e->data[2] = (uint8_t)v;
}
enum { N = 512 };
static float il[N], ir[N], ol[N], orr[N];
static void run(const clap_plugin_t *p, int has_in) {
  float *in[2] = {il, ir}, *out[2] = {ol, orr};
  clap_audio_buffer_t ib, ob; clap_process_t pr;
  memset(&ib, 0, sizeof ib); memset(&ob, 0, sizeof ob); memset(&pr, 0, sizeof pr);
  ib.data32 = in; ib.channel_count = 2; ob.data32 = out; ob.channel_count = 2;
  pr.frames_count = N; pr.steady_time = -1; pr.audio_inputs = &ib; pr.audio_inputs_count = has_in ? 1 : 0;
  pr.audio_outputs = &ob; pr.audio_outputs_count = 1; pr.in_events = &in_ev; pr.out_events = &out_ev;
  p->process(p, &pr); nev = 0;
}
static int finite_block(void) { for (int i = 0; i < N; i++) if (!isfinite(ol[i]) || !isfinite(orr[i])) return 0; return 1; }
static float peak_block(void) { float m = 0; for (int i = 0; i < N; i++) { m = fmaxf(m, fabsf(ol[i])); m = fmaxf(m, fabsf(orr[i])); } return m; }

int main(void) {
  const clap_plugin_factory_t *f = clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *p = f->create_plugin(f, &host, f->get_plugin_descriptor(f, 0)->id);
  p->init(p); p->activate(p, 48000, 1, 4096);
  hb_plug *h = (hb_plug *)p->plugin_data;
  for (int i = 0; i < N; i++) il[i] = ir[i] = 0.3f * sinf((float)i * 0.03f);

  /* CC#64 latch, then each panic CC releases it */
  static const int panic[3] = {120, 121, 123};
  int holdable = hb_board_first_holdable(h->board);
  for (int k = 0; k < 3; k++) {
    if (holdable >= 0) { cc(64, 127); run(p, 1); CHECK(h->cc_hold_slot == holdable, "CC64 did not latch Hold"); }
    else h->cc_hold_slot = 0; /* no hold-capable block on the default board: exercise the release path directly */
    cc(11, 100); run(p, 1);
    cc(panic[k], 0); run(p, 1);
    CHECK(h->cc_hold_slot == -1, "CC%d left Hold latched", panic[k]);
    if (panic[k] == 121) { float x; __atomic_load(&h->board->expr, &x, __ATOMIC_RELAXED); CHECK(x < 0.f, "CC121 kept the expression pedal (%g)", x); }
  }

  /* NaN / Inf in one block must not poison later clean blocks (no reset) */
  for (int pass = 0; pass < 2; pass++) {
    il[7] = pass ? INFINITY : NAN; ir[300] = -INFINITY; run(p, 1);
    il[7] = ir[300] = 0.f;
    int ok = 1; for (int b = 0; b < 40; b++) { run(p, 1); ok &= finite_block(); }
    CHECK(ok, "board output stayed non-finite after a %s input sample", pass ? "Inf" : "NaN");
  }
  /* a 1e30 spike must not recirculate at an absurd level */
  il[5] = 1e30f; ir[5] = -1e30f; run(p, 1); il[5] = ir[5] = 0.3f * sinf(5.f * 0.03f);
  { float pk = 0; for (int b = 0; b < 40; b++) { run(p, 1); pk = fmaxf(pk, peak_block()); } CHECK(pk < 64.f, "1e30 spike recirculated (peak %g)", pk); }

  /* no input bus: output silenced */
  for (int i = 0; i < N; i++) ol[i] = orr[i] = 99.f;
  run(p, 0);
  { int dirty = 0; for (int i = 0; i < N; i++) dirty |= ol[i] != 0.f || orr[i] != 0.f; CHECK(!dirty, "no-input block left the output unwritten"); }

  p->deactivate(p); p->destroy(p);
  printf(fails ? "HB MIDI/INPUT FAILED (%d)\n" : "HB MIDI/INPUT PASSED.\n", fails);
  return fails ? 1 : 0;
}
