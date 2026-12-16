/*
 * HypnoHarmony regression tests (Lane 17 audit, 2026-12-16):
 *  - a NOTE_ON with a NaN / Inf velocity is ignored (used to start a voice at a made-up velocity)
 *  - MIDI CC#121 Reset All Controllers lets go of sustain-pedal-held notes, centres bend and mod wheel
 *    (hosts send it on stop; the pedal-held harmony used to ring until the next CC#64 up)
 *  - a mono output bus gets (L+R)/2 of the stereo render (it used to keep only the right channel)
 *  - a block with no usable input silences the output instead of leaving the host's buffer contents
 *   cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hh_midi_mono.c -o /tmp/hhm -lm && /tmp/hhm
 */
#include <math.h>
#include <stdio.h>
#include <string.h>
#ifdef __APPLE__
#undef __APPLE__
#endif
#include "hh_clap.c"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void h_noop(const clap_host_t *h) { (void)h; }
static const void *h_ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static const clap_host_t host = {CLAP_VERSION_INIT, NULL, "t", "t", "", "1", h_ext, h_noop, h_noop, h_noop};

typedef union { clap_event_header_t h; clap_event_note_t n; clap_event_midi_t m; } ev_u;
static ev_u evs[16]; static uint32_t nev;
static uint32_t ev_size(const clap_input_events_t *l) { (void)l; return nev; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) { (void)l; return &evs[i].h; }
static const clap_input_events_t in_ev = {NULL, ev_size, ev_get};
static bool push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }
static const clap_output_events_t out_ev = {NULL, push};

static void note_on(int key, double vel) {
  ev_u *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->n.header.size = sizeof e->n; e->n.header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->n.header.type = CLAP_EVENT_NOTE_ON;
  e->n.note_id = -1; e->n.key = (int16_t)key; e->n.velocity = vel;
}
static void midi(uint8_t a, uint8_t b, uint8_t c) {
  ev_u *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->m.header.size = sizeof e->m; e->m.header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->m.header.type = CLAP_EVENT_MIDI;
  e->m.data[0] = a; e->m.data[1] = b; e->m.data[2] = c;
}
static int held(const hh_dsp *d, int k) { return (d->midi_held[k >> 3] >> (k & 7)) & 1; }

static void run(const clap_plugin_t *p, float *const *in, uint32_t ich, float **out, uint32_t och, uint32_t n) {
  clap_audio_buffer_t ib, ob; clap_process_t pr;
  memset(&ib, 0, sizeof ib); memset(&ob, 0, sizeof ob); memset(&pr, 0, sizeof pr);
  ib.data32 = (float **)in; ib.channel_count = ich; ob.data32 = out; ob.channel_count = och;
  pr.frames_count = n; pr.steady_time = -1; pr.audio_inputs = &ib; pr.audio_inputs_count = in ? 1 : 0;
  pr.audio_outputs = &ob; pr.audio_outputs_count = 1; pr.in_events = &in_ev; pr.out_events = &out_ev;
  p->process(p, &pr);
  nev = 0;
}

int main(void) {
  const clap_plugin_factory_t *f = clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *a = f->create_plugin(f, &host, f->get_plugin_descriptor(f, 0)->id);
  const clap_plugin_t *b = f->create_plugin(f, &host, f->get_plugin_descriptor(f, 0)->id);
  a->init(a); b->init(b); a->activate(a, 48000, 1, 4096); b->activate(b, 48000, 1, 4096);
  hh_dsp *da = ((hh_plug *)a->plugin_data)->dsp;
  enum { N = 4096 };
  static float inl[N], inr[N], ol[N], orr[N], mono[N];
  for (int i = 0; i < N; i++) { inl[i] = 0.4f * sinf(2.f * 3.14159265f * 220.f * (float)i / 48000.f); inr[i] = 0.7f * inl[i]; }
  float *in2[2] = {inl, inr};

  /* NaN / Inf velocity note-ons are dropped */
  note_on(60, NAN); note_on(64, INFINITY); note_on(67, -INFINITY);
  run(a, in2, 2, (float *[]){ol, orr}, 2, 64);
  CHECK(!held(da, 60) && !held(da, 64) && !held(da, 67), "non-finite velocity note-on was latched");

  /* CC#121 releases pedal-held notes and centres the controllers */
  midi(0xB0, 64, 127); note_on(62, 0.8); midi(0x80, 62, 0); midi(0xB0, 1, 100); midi(0xE0, 0, 127);
  run(a, in2, 2, (float *[]){ol, orr}, 2, 64);
  CHECK(held(da, 62) && da->sustain_pedal, "setup: note 62 should be held by the pedal");
  midi(0xB0, 121, 0);
  run(a, in2, 2, (float *[]){ol, orr}, 2, 64);
  CHECK(!held(da, 62), "CC121 left the pedal-held note sounding");
  CHECK(!da->sustain_pedal && da->mod_wheel == 0.f && da->pitch_bend_st == 0.f, "CC121 did not reset pedal/wheel/bend");

  /* mono output = (L+R)/2 of an identical stereo instance, for odd block sizes */
  hh_plug *ha = (hh_plug *)a->plugin_data, *hb = (hh_plug *)b->plugin_data;
  memcpy(hb->dsp->p, ha->dsp->p, sizeof ha->dsp->p);
  a->reset(a); b->reset(b);
  {
    uint32_t pos = 0; static const uint32_t bs[] = {1, 17, 300, 1023, 513};
    double worst = 0.0, energy = 0.0;
    for (int k = 0; pos < N; k++) {
      uint32_t n = bs[k % 5]; if (n > N - pos) n = N - pos;
      float *i2[2] = {inl + pos, inr + pos};
      run(a, i2, 2, (float *[]){ol + pos, orr + pos}, 2, n);
      run(b, i2, 2, (float *[]){mono + pos}, 1, n);
      pos += n;
    }
    for (int i = 0; i < N; i++) {
      double want = 0.5 * ((double)ol[i] + (double)orr[i]);
      double d = fabs(want - (double)mono[i]); if (d > worst) worst = d;
      energy += (double)(ol[i] - orr[i]) * (double)(ol[i] - orr[i]);
    }
    CHECK(worst < 1e-6, "mono output is not (L+R)/2 (worst diff %g)", worst);
    CHECK(energy > 1e-6, "test is weak: L and R are identical");
  }

  /* no input bus: output silenced */
  for (int i = 0; i < 256; i++) ol[i] = orr[i] = 99.f;
  run(a, NULL, 0, (float *[]){ol, orr}, 2, 256);
  { int dirty = 0; for (int i = 0; i < 256; i++) dirty |= ol[i] != 0.f || orr[i] != 0.f; CHECK(!dirty, "no-input block left the output buffer unwritten"); }

  a->deactivate(a); b->deactivate(b); a->destroy(a); b->destroy(b);
  printf(fails ? "HH MIDI/MONO FAILED (%d)\n" : "HH MIDI/MONO PASSED.\n", fails);
  return fails ? 1 : 0;
}
