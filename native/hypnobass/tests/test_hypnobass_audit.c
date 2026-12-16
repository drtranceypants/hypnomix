/*
 * HypnoBass stability audit (Midnight Ratchet wave 4): host-misbehaviour and corrupt-input regressions.
 *  1. events stamped at/after frames_count and events in a 0-frame block still apply (no stuck notes)
 *  2. events still apply when the host gives no usable output buffer
 *  3. CLAP wildcards: key-only choke spares other keys, all-wildcard note-off releases every voice,
 *     a wildcard tuning expression reaches the voices
 *  4. NaN / Inf note expressions never reach the output; output recovers
 *  5. CC123 (All Notes Off) releases, CC120 (All Sound Off) cuts
 *  6. absurd host tempo / sample rate: finite output
 *  7. fuzz: random params (incl. extremes), notes, NaN events x 44.1k-384k x block sizes 1..4096, stereo + mono out
 *  8. state: every truncation fails and changes nothing, garbage / huge count rejected, NaN values clamped
 *  9. text_to_value(NULL) / junk rejected, value_to_text on a bad id is safe
 * Build: cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hypnobass_audit.c -lm -lpthread
 */
#include <assert.h>
#include <stdio.h>
#include "hb_clap.c"

#ifdef __APPLE__
void *hb_gui_create(hb_synth *dsp) { (void)dsp; return NULL; }
void hb_gui_destroy(void *ptr) { (void)ptr; }
void hb_gui_get_size(void *ptr, uint32_t *w, uint32_t *h) { (void)ptr; *w = 920; *h = 580; }
bool hb_gui_set_size(void *ptr, uint32_t w, uint32_t h) { (void)ptr; (void)w; (void)h; return false; }
bool hb_gui_set_parent(void *ptr, void *nsview_ptr) { (void)ptr; (void)nsview_ptr; return false; }
#endif

static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void host_rescan(const clap_host_t *h, clap_param_rescan_flags f) { (void)h; (void)f; }
static void host_clear(const clap_host_t *h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void host_req_flush(const clap_host_t *h) { (void)h; }
static const clap_host_params_t kHostParams = {host_rescan, host_clear, host_req_flush};
static const void *host_ext(const clap_host_t *h, const char *id) { (void)h; return !strcmp(id, CLAP_EXT_PARAMS) ? &kHostParams : NULL; }
static void host_noop(const clap_host_t *h) { (void)h; }

/* ---- event list ---- */
typedef union { clap_event_header_t h; clap_event_note_t note; clap_event_param_value_t pv;
                clap_event_note_expression_t ex; clap_event_midi_t midi; } any_ev;
typedef struct { any_ev ev[64]; uint32_t n; } evlist_t;
static uint32_t ev_size(const clap_input_events_t *l) { return ((const evlist_t *)l->ctx)->n; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) {
  const evlist_t *e = (const evlist_t *)l->ctx; return i < e->n ? &e->ev[i].h : NULL;
}
static void hdr(any_ev *a, uint16_t type, uint32_t size, uint32_t t) {
  memset(a, 0, sizeof *a); a->h.size = size; a->h.time = t; a->h.space_id = CLAP_CORE_EVENT_SPACE_ID; a->h.type = type;
}
static void ev_note(evlist_t *e, uint16_t type, uint32_t t, int id, int ch, int key, double vel) {
  any_ev *a = &e->ev[e->n++]; hdr(a, type, sizeof(clap_event_note_t), t);
  a->note.note_id = id; a->note.port_index = 0; a->note.channel = (int16_t)ch; a->note.key = (int16_t)key; a->note.velocity = vel;
}
static void ev_param(evlist_t *e, uint32_t t, uint32_t id, double v) {
  any_ev *a = &e->ev[e->n++]; hdr(a, CLAP_EVENT_PARAM_VALUE, sizeof(clap_event_param_value_t), t);
  a->pv.param_id = id; a->pv.note_id = -1; a->pv.port_index = -1; a->pv.channel = -1; a->pv.key = -1; a->pv.value = v;
}
static void ev_expr(evlist_t *e, uint32_t t, int eid, int id, int ch, int key, double v) {
  any_ev *a = &e->ev[e->n++]; hdr(a, CLAP_EVENT_NOTE_EXPRESSION, sizeof(clap_event_note_expression_t), t);
  a->ex.expression_id = eid; a->ex.note_id = id; a->ex.port_index = -1; a->ex.channel = (int16_t)ch; a->ex.key = (int16_t)key; a->ex.value = v;
}
static void ev_cc(evlist_t *e, uint32_t t, int cc, int val) {
  any_ev *a = &e->ev[e->n++]; hdr(a, CLAP_EVENT_MIDI, sizeof(clap_event_midi_t), t);
  a->midi.port_index = 0; a->midi.data[0] = 0xB0; a->midi.data[1] = (uint8_t)cc; a->midi.data[2] = (uint8_t)val;
}

#define MAXN 4096
static float oL[MAXN], oR[MAXN];
static clap_event_transport_t g_tr;
static int g_use_tr = 0;
/* outs: 2 = stereo, 1 = mono, 0 = no output port, -1 = port with NULL channel pointer */
static void run(const clap_plugin_t *pl, uint32_t n, int outs, evlist_t *e) {
  static evlist_t empty;
  float *op[2] = {oL, oR}, *nullp[2] = {NULL, NULL};
  clap_audio_buffer_t ob = {outs >= 0 ? op : nullp, NULL, (uint32_t)(outs > 0 ? outs : 2), 0, 0};
  clap_input_events_t ie = {e ? e : &empty, ev_size, ev_get};
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  pr.frames_count = n; pr.in_events = &ie;
  pr.audio_outputs = outs == 0 ? NULL : &ob; pr.audio_outputs_count = outs == 0 ? 0u : 1u;
  if (g_use_tr) pr.transport = &g_tr;
  assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
}
static int finite_out(uint32_t n, int stereo, float lim) {
  for (uint32_t i = 0; i < n; i++) {
    if (!(fabsf(oL[i]) <= lim)) return 0;
    if (stereo && !(fabsf(oR[i]) <= lim)) return 0;
  }
  return 1;
}
static int n_active(const hb_plug *h) { int c = 0; for (int i = 0; i < HB_MAX_VOICES; i++) c += h->dsp->voices[i].active; return c; }
static int n_held(const hb_plug *h) {
  int c = 0; for (int i = 0; i < HB_MAX_VOICES; i++) c += h->dsp->voices[i].active && !h->dsp->voices[i].releasing; return c;
}
static const hb_voice *voice_for(const hb_plug *h, int key) {
  for (int i = 0; i < HB_MAX_VOICES; i++) if (h->dsp->voices[i].active && h->dsp->voices[i].key == key) return &h->dsp->voices[i]; return NULL;
}
static uint32_t rng = 0x12345u;
static float frand(void) { rng = rng * 1664525u + 1013904223u; return (float)(rng >> 8) / 16777216.f; }

/* ---- state streams ---- */
typedef struct { uint8_t buf[16384]; size_t n, pos, chunk; } mem_t;
static int64_t mem_write(const clap_ostream_t *s, const void *b, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; if (m->n + n > sizeof m->buf) return -1; memcpy(m->buf + m->n, b, n); m->n += n; return (int64_t)n;
}
static int64_t mem_read(const clap_istream_t *s, void *b, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; size_t left = m->n - m->pos;
  if (m->chunk && n > m->chunk) n = m->chunk;
  if (n > left) n = left; memcpy(b, m->buf + m->pos, n); m->pos += n; return (int64_t)n;
}
static bool load_bytes(const clap_plugin_t *pl, const uint8_t *b, size_t n, size_t chunk) {
  static mem_t m; memset(&m, 0, sizeof m); memcpy(m.buf, b, n); m.n = n; m.chunk = chunk;
  clap_istream_t is = {&m, mem_read};
  return ext_state.load(pl, &is);
}

static void set_poly(const clap_plugin_t *pl) { evlist_t e = {.n = 0}; ev_param(&e, 0, HB_P_VOICE_MODE, 0.0); run(pl, 64, 2, &e); }

int main(void) {
  clap_host_t host; memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION; host.name = "HbAudit"; host.get_extension = host_ext;
  host.request_restart = host_noop; host.request_process = host_noop; host.request_callback = host_noop;
  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_t *pl = fac->create_plugin(fac, &host, desc.id);
  assert(pl && pl->init(pl));
  hb_plug *h = (hb_plug *)pl->plugin_data;
  assert(pl->activate(pl, 48000.0, 1, MAXN));
  set_poly(pl);

  printf("1. late / zero-frame events\n");
  {
    evlist_t e = {.n = 0};
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 1, 0, 60, 0.9); run(pl, 256, 2, &e);
    CHECK(n_held(h) == 1, "note-on did not start a voice (%d held)", n_held(h));
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_OFF, 256, 1, 0, 60, 0.5); run(pl, 256, 2, &e);
    CHECK(n_held(h) == 0, "note-off stamped at frames_count was dropped: stuck note");
    for (int b = 0; b < 400; b++) run(pl, 256, 2, NULL);
    e.n = 0; ev_param(&e, 0, HB_P_GLIDE_RANGE, 7.0); run(pl, 0, 2, &e);
    CHECK(fabsf(h->dsp->p[HB_P_GLIDE_RANGE] - hb_clampf(7.f, hb_param_table[HB_P_GLIDE_RANGE].min, hb_param_table[HB_P_GLIDE_RANGE].max)) < 1e-6f,
          "param event in a 0-frame block was dropped");
  }

  printf("2. events with no usable output\n");
  {
    evlist_t e = {.n = 0};
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 2, 0, 62, 0.9); run(pl, 128, 2, &e);
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_OFF, 0, 2, 0, 62, 0.5); run(pl, 128, 0, &e);
    CHECK(n_held(h) == 0, "note-off with no output port was dropped: stuck note");
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 3, 0, 63, 0.9); run(pl, 128, 2, &e);
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_OFF, 0, 3, 0, 63, 0.5); run(pl, 128, -1, &e);
    CHECK(n_held(h) == 0, "note-off with a NULL channel pointer was dropped: stuck note");
    for (int b = 0; b < 400; b++) run(pl, 256, 2, NULL);
  }

  printf("3. CLAP wildcards\n");
  {
    evlist_t e = {.n = 0};
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 10, 0, 60, 0.9);
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 11, 0, 64, 0.9);
    run(pl, 128, 2, &e);
    CHECK(n_held(h) == 2, "expected 2 held voices, got %d", n_held(h));
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_CHOKE, 0, -1, -1, 60, 0.0); run(pl, 128, 2, &e);
    CHECK(voice_for(h, 60) == NULL, "key-only choke left key 60 sounding");
    CHECK(voice_for(h, 64) != NULL, "key-only choke (key 60) also killed key 64");
    e.n = 0; ev_expr(&e, 0, CLAP_NOTE_EXPRESSION_TUNING, -1, -1, -1, 3.0); run(pl, 64, 2, &e);
    { const hb_voice *v = voice_for(h, 64); CHECK(v && fabsf(v->glide_t - 3.f) < 1e-6f, "wildcard tuning expression did not reach the voice"); }
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_OFF, 0, -1, -1, -1, 0.5); run(pl, 128, 2, &e);
    CHECK(n_held(h) == 0, "all-wildcard note-off left %d voices held", n_held(h));
    for (int b = 0; b < 400; b++) run(pl, 256, 2, NULL);
  }

  printf("4. non-finite note expressions\n");
  {
    evlist_t e = {.n = 0};
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 20, 0, 48, 1.0); run(pl, 256, 2, &e);
    e.n = 0;
    ev_expr(&e, 0, CLAP_NOTE_EXPRESSION_TUNING, 20, 0, 48, NAN);
    ev_expr(&e, 1, CLAP_NOTE_EXPRESSION_BRIGHTNESS, 20, 0, 48, INFINITY);
    ev_expr(&e, 2, CLAP_NOTE_EXPRESSION_PRESSURE, -1, -1, -1, -INFINITY);
    ev_expr(&e, 3, CLAP_NOTE_EXPRESSION_TUNING, 20, 0, 48, 1e30);
    int ok = 1;
    run(pl, 256, 2, &e); ok &= finite_out(256, 1, 4.f);
    for (int b = 0; b < 40; b++) { run(pl, 256, 2, NULL); ok &= finite_out(256, 1, 4.f); }
    CHECK(ok, "NaN / Inf / 1e30 note expression reached the output");
    float en = 0; for (int i = 0; i < 256; i++) en += fabsf(oL[i]) + fabsf(oR[i]);
    CHECK(en > 0.01f, "voice went silent after a bad expression (state poisoned)");
    e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_OFF, 0, 20, 0, 48, 0.5); run(pl, 256, 2, &e);
    for (int b = 0; b < 400; b++) run(pl, 256, 2, NULL);
  }

  printf("5. CC123 / CC120\n");
  {
    evlist_t e = {.n = 0};
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 30, 0, 50, 0.9); ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 31, 0, 55, 0.9); run(pl, 256, 2, &e);
    e.n = 0; ev_cc(&e, 0, 123, 0); run(pl, 32, 2, &e);
    CHECK(n_held(h) == 0 && n_active(h) == 2, "CC123 must release (held %d, active %d)", n_held(h), n_active(h));
    e.n = 0; ev_cc(&e, 0, 120, 0); run(pl, 32, 2, &e);
    CHECK(n_active(h) == 0, "CC120 must cut every voice (%d active)", n_active(h));
    for (int b = 0; b < 100; b++) run(pl, 256, 2, NULL);
  }

  printf("6. absurd tempo / sample rate\n");
  {
    static const double tempos[] = {NAN, INFINITY, 0.0, -120.0, 1e9};
    evlist_t e = {.n = 0};
    ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 40, 0, 45, 0.9);
    ev_param(&e, 0, HB_P_DJ_K4_AMT, 1.0); ev_param(&e, 0, HB_P_DJ_ECHO, 1.0);
    run(pl, 256, 2, &e);
    int ok = 1;
    g_use_tr = 1;
    for (int t = 0; t < 5; t++) {
      memset(&g_tr, 0, sizeof g_tr);
      g_tr.header.size = sizeof g_tr; g_tr.header.type = CLAP_EVENT_TRANSPORT; g_tr.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
      g_tr.flags = CLAP_TRANSPORT_HAS_TEMPO | CLAP_TRANSPORT_IS_PLAYING | CLAP_TRANSPORT_HAS_BEATS_TIMELINE;
      g_tr.tempo = tempos[t];
      for (int b = 0; b < 20; b++) { g_tr.song_pos_beats = (clap_beattime)b * CLAP_BEATTIME_FACTOR / 4; run(pl, 256, 2, NULL); ok &= finite_out(256, 1, 64.f); }
    }
    g_use_tr = 0;
    CHECK(ok, "absurd host tempo produced non-finite output");
    pl->deactivate(pl);
    static const double rates[] = {NAN, -1.0, 0.0, 1e12};
    for (int r = 0; r < 4; r++) {
      assert(pl->activate(pl, rates[r], 1, MAXN));
      CHECK(h->dsp->sr >= 8000.f && h->dsp->sr <= 768000.f, "activate(%g) left sr = %g", rates[r], (double)h->dsp->sr);
      e.n = 0; ev_note(&e, CLAP_EVENT_NOTE_ON, 0, 41, 0, 45, 0.9); run(pl, 256, 2, &e);
      CHECK(finite_out(256, 1, 64.f), "activate(%g): non-finite output", rates[r]);
      pl->deactivate(pl);
    }
    e.n = 0; ev_param(&e, 0, HB_P_DJ_K4_AMT, 0.0); ev_param(&e, 0, HB_P_DJ_ECHO, 0.0);
    assert(pl->activate(pl, 48000.0, 1, MAXN)); run(pl, 64, 2, &e); pl->deactivate(pl);
  }

  printf("7. fuzz: params x notes x rates x block sizes\n");
  {
    static const double rates[] = {44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0, 384000.0};
    static const uint32_t sizes[] = {1, 2, 3, 15, 16, 17, 64, 127, 256, 511, 512, 513, 1024, 2048, 4096};
    int ok = 1;
    for (int trial = 0; trial < 42 && ok; trial++) {
      double sr = rates[trial % 7];
      assert(pl->activate(pl, sr, 1, MAXN));
      for (int blk = 0; blk < 30 && ok; blk++) {
        evlist_t e = {.n = 0};
        uint32_t n = sizes[(uint32_t)(frand() * 15) % 15];
        for (int k = 0; k < 8; k++) {
          uint32_t id = (uint32_t)(frand() * HB_NUM_PARAMS) % HB_NUM_PARAMS;
          float u = frand();
          double v = u < 0.15f ? hb_param_table[id].min : (u < 0.3f ? hb_param_table[id].max
                     : hb_param_table[id].min + (hb_param_table[id].max - hb_param_table[id].min) * frand());
          ev_param(&e, n ? (uint32_t)(frand() * n) % n : 0, id, v);
        }
        for (int k = 0; k < 3; k++) {
          int key = 24 + (int)(frand() * 60.f), ch = (int)(frand() * 16.f) & 15;
          ev_note(&e, frand() < 0.6f ? CLAP_EVENT_NOTE_ON : CLAP_EVENT_NOTE_OFF, n ? (uint32_t)(frand() * n) % n : 0, -1, ch, key, frand());
          ev_expr(&e, 0, (int)(frand() * 7.f), -1, ch, key, (frand() - 0.5f) * 4.f);
        }
        if (blk == 7) { ev_param(&e, 0, 99999u, 1.0); ev_param(&e, 0, 1u, NAN); ev_param(&e, 0, 2u, INFINITY);
                        ev_expr(&e, 0, CLAP_NOTE_EXPRESSION_TUNING, -1, -1, -1, NAN); ev_note(&e, CLAP_EVENT_NOTE_ON, 0, -1, 0, -1, 1.0);
                        ev_note(&e, CLAP_EVENT_NOTE_ON, 0, -1, 0, 300, NAN); }
        /* events must be time-ordered */
        for (uint32_t a = 1; a < e.n; a++) for (uint32_t b2 = a; b2 > 0 && e.ev[b2 - 1].h.time > e.ev[b2].h.time; b2--) {
          any_ev t = e.ev[b2]; e.ev[b2] = e.ev[b2 - 1]; e.ev[b2 - 1] = t; }
        int outs = (blk % 6 == 5) ? 1 : 2;
        run(pl, n, outs, &e);
        if (!finite_out(n, outs == 2, 64.f)) { ok = 0; printf("    trial %d blk %d sr %.0f n %u outs %d\n", trial, blk, sr, n, outs); }
        for (int i = 0; i < HB_NUM_PARAMS; i++)
          if (!(h->dsp->p[i] >= hb_param_table[i].min && h->dsp->p[i] <= hb_param_table[i].max)) { ok = 0; printf("    param %d out of range\n", i); break; }
      }
      pl->deactivate(pl);
    }
    CHECK(ok, "fuzz produced non-finite / runaway output or out-of-range params");
  }

  printf("8. state save / restore\n");
  {
    static mem_t m; memset(&m, 0, sizeof m);
    clap_ostream_t os = {&m, mem_write};
    CHECK(ext_state.save(pl, &os), "state save failed");
    size_t full = m.n;
    static uint8_t saved[16384]; memcpy(saved, m.buf, full);
    float before[HB_NUM_PARAMS]; memcpy(before, h->dsp->p, sizeof before);
    int trunc_ok = 1;
    for (size_t cut = 0; cut < full; cut++) {
      if (load_bytes(pl, saved, cut, 0)) { trunc_ok = 0; printf("    accepted a %zu / %zu byte state\n", cut, full); break; }
      if (memcmp(before, h->dsp->p, sizeof before)) { trunc_ok = 0; printf("    truncated load (%zu bytes) changed params\n", cut); break; }
    }
    CHECK(trunc_ok, "truncated state accepted or partially applied");
    CHECK(load_bytes(pl, saved, full, 1) && load_bytes(pl, saved, full, 3), "a valid state read in 1- / 3-byte pieces failed");
    CHECK(!memcmp(before, h->dsp->p, sizeof before), "byte-wise reload changed params");
    uint8_t junk[512]; for (int i = 0; i < 512; i++) junk[i] = (uint8_t)(frand() * 256.f);
    CHECK(!load_bytes(pl, junk, sizeof junk, 0), "garbage state accepted");
    uint8_t huge[12]; memcpy(huge, saved, 8); huge[8] = huge[9] = huge[10] = huge[11] = 0xFF;
    CHECK(!load_bytes(pl, huge, sizeof huge, 0), "state with count 0xFFFFFFFF accepted");
    static uint8_t nanst[16384]; memcpy(nanst, saved, full);
    for (size_t off = 12 + 4; off + 4 <= full; off += 8) { float nv = NAN; memcpy(nanst + off, &nv, 4); }
    CHECK(load_bytes(pl, nanst, full, 0), "NaN-valued state rejected (should clamp)");
    int fin = 1; for (int i = 0; i < HB_NUM_PARAMS; i++) fin &= h->dsp->p[i] >= hb_param_table[i].min && h->dsp->p[i] <= hb_param_table[i].max;
    CHECK(fin, "NaN state left a parameter out of range");
    load_bytes(pl, saved, full, 0);
  }

  printf("9. text <-> value\n");
  {
    double v = 123.0; char buf[64];
    CHECK(!ext_params.text_to_value(pl, 0, NULL, &v), "text_to_value(NULL) accepted");
    CHECK(!ext_params.text_to_value(pl, HB_P_VOICE_MODE, NULL, &v), "text_to_value(NULL) on a menu parameter accepted");
    CHECK(!ext_params.text_to_value(pl, 0, "abc", &v), "text_to_value(\"abc\") accepted");
    CHECK(!ext_params.text_to_value(pl, 99999u, "1", &v), "text_to_value(bad id) accepted");
    ext_params.value_to_text(pl, 99999u, 0.5, buf, sizeof buf);
    ext_params.value_to_text(pl, 0, NAN, buf, sizeof buf);
    CHECK(1, "value_to_text survived bad input");
  }

  pl->destroy(pl);
  printf("HypnoBass audit: %d checks, %d failure(s)\n", checks, fails);
  return fails ? 1 : 0;
}
