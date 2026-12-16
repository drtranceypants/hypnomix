/* Shared CLAP robustness fuzzer body (HypnoJam, HypnoHarmony, HypnoBoard, The Hypnotizer).
 * Included by each plugin's tests/test_*_clap_fuzz.c AFTER that plugin's CLAP source, so it drives
 * the real clap_entry: adversarial sample rates (0, -1, NaN, Inf, 8k..384k, 1e9), block sizes 0/1..4096
 * on and off the 16/32-sample grids, NaN/Inf/denormal/1e6..1e30 audio, in-place buffers, NaN/Inf/
 * out-of-range/unknown-id parameter events, note on/off/choke with keys -140..259, channels -4..35,
 * NaN/0/negative velocities, random MIDI bytes, unsorted and past-the-end event times, NaN tempo and
 * absurd song positions, mono/no-input bus layouts, and ~1200 corrupt state blobs (random, truncated,
 * bit-flipped, NaN-stomped, trailing garbage, 1-3 byte chunked reads, read errors mid-stream).
 * Fails on: non-finite output from finite input, state poisoned after a bad sample (no reset), runaway
 * output on clean input, output left unwritten, a loaded parameter outside its range, own state not
 * reloading. Best run under sanitizers:
 *   cc -std=c11 -g -O1 -fsanitize=address,undefined -fno-sanitize-recover=undefined -I src \
 *      -I <clap>/include tests/test_<plugin>_clap_fuzz.c -o /tmp/fz -lm && /tmp/fz [iters] [seed]
 */
#include <clap/clap.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>


static int g_fail = 0;
static unsigned long long g_rng = 0x9E3779B97F4A7C15ull;
static uint32_t rnd(void) { g_rng ^= g_rng << 13; g_rng ^= g_rng >> 7; g_rng ^= g_rng << 17; return (uint32_t)(g_rng >> 11); }
static float frand(void) { return (float)(rnd() & 0xFFFFFF) / 16777216.f; }
#define FAIL(...) do { g_fail++; if (g_fail < 40) { printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)

/* ---- host ---- */
static void h_rescan(const clap_host_t *h, clap_param_rescan_flags f) { (void)h; (void)f; }
static void h_clear(const clap_host_t *h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void h_reqflush(const clap_host_t *h) { (void)h; }
static const clap_host_params_t host_params = {h_rescan, h_clear, h_reqflush};
static void h_tail_changed(const clap_host_t *h) { (void)h; }
static const clap_host_tail_t host_tail = {h_tail_changed};
static void h_lat_changed(const clap_host_t *h) { (void)h; }
static const clap_host_latency_t host_lat = {h_lat_changed};
static const void *h_get_ext(const clap_host_t *h, const char *id) {
  (void)h;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &host_params;
  if (!strcmp(id, CLAP_EXT_TAIL)) return &host_tail;
  if (!strcmp(id, CLAP_EXT_LATENCY)) return &host_lat;
  return NULL;
}
static void h_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t host = {CLAP_VERSION_INIT, NULL, "fuzz", "fuzz", "", "1", h_get_ext, h_noop, h_noop, h_noop};

/* ---- events ---- */
#define MAXEV 512
typedef union { clap_event_header_t h; clap_event_param_value_t pv; clap_event_note_t n; clap_event_midi_t m; clap_event_note_expression_t ne; } ev_u;
static ev_u evs[MAXEV]; static uint32_t nev;
static uint32_t in_size(const clap_input_events_t *l) { (void)l; return nev; }
static const clap_event_header_t *in_get(const clap_input_events_t *l, uint32_t i) { (void)l; return i < nev ? &evs[i].h : NULL; }
static const clap_input_events_t in_events = {NULL, in_size, in_get};
static uint32_t g_out_pushed;
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; g_out_pushed++; return true; }
static const clap_output_events_t out_events = {NULL, out_push};

static uint32_t nparams; static clap_param_info_t pinfo[512];

static float wild(void) {
  switch (rnd() % 10) {
    case 0: return NAN; case 1: return INFINITY; case 2: return -INFINITY; case 3: return getenv("FUZZ_NOHUGE") ? 0.9f : 1e30f;
    case 4: return getenv("FUZZ_NOHUGE") ? -0.9f : -1e30f; case 5: return 1e-40f; case 6: return (rnd() & 1 ? -1.f : 1.f) * (rnd() % 3 == 0 ? 1e6f : (rnd() & 1 ? 1e10f : 1e20f)); default: return frand() * 4.f - 2.f;
  }
}
static void add_param(uint32_t t, int evil) {
  ev_u *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->pv.header.size = sizeof(clap_event_param_value_t); e->pv.header.time = t; e->pv.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->pv.header.type = CLAP_EVENT_PARAM_VALUE; e->pv.port_index = -1; e->pv.channel = -1; e->pv.key = -1; e->pv.note_id = -1;
  if (nparams == 0 || (evil && rnd() % 8 == 0)) { e->pv.param_id = rnd() % 4 ? 0xFFFFFFFFu : nparams + rnd() % 100; e->pv.value = 0.5; return; }
  uint32_t i = rnd() % nparams; e->pv.param_id = pinfo[i].id;
  double lo = pinfo[i].min_value, hi = pinfo[i].max_value;
  if (evil && rnd() % 3 == 0) e->pv.value = (double)wild() * (hi - lo + 1.0);
  else e->pv.value = lo + (hi - lo) * frand();
}
static void add_note(uint32_t t, int on, int evil) {
  ev_u *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->n.header.size = sizeof(clap_event_note_t); e->n.header.time = t; e->n.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->n.header.type = on ? CLAP_EVENT_NOTE_ON : (rnd() % 4 ? CLAP_EVENT_NOTE_OFF : CLAP_EVENT_NOTE_CHOKE);
  e->n.note_id = -1; e->n.port_index = evil && rnd() % 5 == 0 ? (int16_t)(rnd() % 9 - 1) : 0;
  e->n.channel = evil && rnd() % 5 == 0 ? (int16_t)(rnd() % 40 - 4) : (int16_t)(rnd() % 16);
  e->n.key = evil && rnd() % 4 == 0 ? (int16_t)((int)(rnd() % 400) - 140) : (int16_t)(rnd() % 128);
  e->n.velocity = evil && rnd() % 4 == 0 ? (double)wild() : (on && rnd() % 6 == 0 ? 0.0 : frand());
}
static void add_midi(uint32_t t, int evil) {
  ev_u *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->m.header.size = sizeof(clap_event_midi_t); e->m.header.time = t; e->m.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->m.header.type = CLAP_EVENT_MIDI; e->m.port_index = evil && rnd() % 5 == 0 ? (uint16_t)(rnd() % 9) : 0;
  static const uint8_t st[] = {0x80, 0x90, 0xA0, 0xB0, 0xC0, 0xD0, 0xE0, 0xF0, 0xF8, 0xFF};
  e->m.data[0] = evil && rnd() % 4 == 0 ? (uint8_t)rnd() : (uint8_t)(st[rnd() % 7] | (rnd() % 16));
  e->m.data[1] = evil ? (uint8_t)rnd() : (uint8_t)(rnd() & 127);
  e->m.data[2] = evil ? (uint8_t)rnd() : (uint8_t)((rnd() % 3 == 0) ? 0 : rnd() & 127);
}
static void add_foreign(uint32_t t) { /* unknown space / unknown type must be ignored */
  ev_u *e = &evs[nev++]; memset(e, 0, sizeof *e);
  e->h.size = sizeof(clap_event_header_t); e->h.time = t; e->h.space_id = rnd() % 2 ? 77 : CLAP_CORE_EVENT_SPACE_ID; e->h.type = (uint16_t)(rnd() % 2 ? 200 : 11);
}
static int cmp_ev(const void *a, const void *b) { const ev_u *x = a, *y = b; return (int)x->h.time - (int)y->h.time; }

/* ---- streams ---- */
typedef struct { uint8_t *buf; int64_t len, pos, cap; int chunk; int fail_at; } mem_t;
static int64_t s_read(const clap_istream_t *s, void *b, uint64_t n) {
  mem_t *m = s->ctx; int64_t left = m->len - m->pos;
  if (m->fail_at >= 0 && m->pos >= m->fail_at) return -1;
  if (left <= 0) return 0;
  if ((int64_t)n > left) n = (uint64_t)left;
  if (m->chunk && (int64_t)n > m->chunk) n = (uint64_t)m->chunk;
  memcpy(b, m->buf + m->pos, n); m->pos += (int64_t)n; return (int64_t)n;
}
static int64_t s_write(const clap_ostream_t *s, const void *b, uint64_t n) {
  mem_t *m = s->ctx;
  if (m->fail_at >= 0 && m->pos >= m->fail_at) return -1;
  if (m->chunk && (int64_t)n > m->chunk) n = (uint64_t)m->chunk;
  if (m->pos + (int64_t)n > m->cap) { m->cap = (m->pos + (int64_t)n) * 2; m->buf = realloc(m->buf, (size_t)m->cap); }
  memcpy(m->buf + m->pos, b, n); m->pos += (int64_t)n; if (m->pos > m->len) m->len = m->pos; return (int64_t)n;
}

/* ---- process ---- */
typedef struct { const clap_plugin_t *p; uint32_t ich, och; int has_in; double sr; float peak; long nonfinite, passthru; } ctx_t;
static void run_block(ctx_t *c, uint32_t n, int audio_kind, int evil, int inplace, int nev_target, int transport_kind) {
  float *in[8] = {0}, *out[8] = {0};
  uint32_t i, ch;
  uint32_t alloc = n ? n : 1;
  for (ch = 0; ch < c->och; ch++) out[ch] = malloc(alloc * sizeof(float));
  for (ch = 0; ch < c->ich; ch++) in[ch] = inplace && ch < c->och ? out[ch] : malloc(alloc * sizeof(float));
  for (ch = 0; ch < c->ich; ch++) for (i = 0; i < n; i++) {
    float v;
    switch (audio_kind) {
      case 0: v = 0.f; break;
      case 1: v = 0.5f * sinf((float)i * 0.05f + (float)ch); break;
      case 2: v = frand() * 2.f - 1.f; break;
      case 3: v = (rnd() % 64 == 0) ? wild() : 0.3f * (frand() - 0.5f); break;
      case 4: v = 1e-39f; break;
      default: v = (i & 1) ? 8.f : -8.f; break;
    }
    in[ch][i] = v;
  }
  int dirty_in = 0;
  for (ch = 0; ch < c->ich; ch++) for (i = 0; i < n; i++) if (!isfinite(in[ch][i])) dirty_in = 1;
  if (!inplace) for (ch = 0; ch < c->och; ch++) for (i = 0; i < n; i++) out[ch][i] = 12345.f;
  nev = 0;
  for (int k = 0; k < nev_target && nev < MAXEV - 1; k++) {
    uint32_t t = n ? rnd() % n : 0;
    if (evil && rnd() % 10 == 0) t = n + rnd() % 100; /* past the block */
    switch (rnd() % 6) {
      case 0: case 1: add_param(t, evil); break;
      case 2: add_note(t, 1, evil); break;
      case 3: add_note(t, 0, evil); break;
      case 4: add_midi(t, evil); break;
      default: add_foreign(t); break;
    }
  }
  if (!(evil && rnd() % 3 == 0)) qsort(evs, nev, sizeof evs[0], cmp_ev); /* sometimes leave them unsorted */
  clap_event_transport_t tr; memset(&tr, 0, sizeof tr);
  tr.header.size = sizeof tr; tr.header.type = CLAP_EVENT_TRANSPORT; tr.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  tr.flags = CLAP_TRANSPORT_HAS_TEMPO | CLAP_TRANSPORT_HAS_BEATS_TIMELINE | CLAP_TRANSPORT_HAS_TIME_SIGNATURE | (rnd() % 3 ? CLAP_TRANSPORT_IS_PLAYING : 0);
  tr.tempo = transport_kind == 1 ? (double)wild() * 400.0 : (transport_kind == 2 ? 0.0 : 60.0 + 140.0 * frand());
  tr.song_pos_beats = transport_kind == 1 ? (clap_beattime)(int64_t)(frand() * 9e18) * (rnd() % 2 ? 1 : -1) : (clap_beattime)(frand() * 1000.0 * CLAP_BEATTIME_FACTOR);
  tr.tsig_num = transport_kind == 1 ? (uint16_t)(rnd() % 3) : 4; tr.tsig_denom = transport_kind == 1 ? (uint16_t)(rnd() % 3) : 4;
  tr.bar_start = transport_kind == 1 ? (clap_beattime)(int64_t)rnd() * 1000000 : 0;
  clap_audio_buffer_t ib, ob; memset(&ib, 0, sizeof ib); memset(&ob, 0, sizeof ob);
  ib.data32 = in; ib.channel_count = c->ich; ob.data32 = out; ob.channel_count = c->och;
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  pr.steady_time = -1; pr.frames_count = n; pr.transport = transport_kind == 3 ? NULL : &tr;
  pr.audio_inputs = &ib; pr.audio_inputs_count = c->has_in ? 1 : 0; pr.audio_outputs = &ob; pr.audio_outputs_count = 1;
  pr.in_events = &in_events; pr.out_events = &out_events;
  c->p->process(c->p, &pr);
  for (ch = 0; ch < c->och; ch++) for (i = 0; i < n; i++) {
    float v = out[ch][i];
    if (!isfinite(v)) { if (dirty_in) c->passthru++; else c->nonfinite++; }
    else if (!inplace && v == 12345.f) { static int warned; if (!warned++) FAIL("output sample left unwritten (och=%u ich=%u has_in=%d n=%u)", c->och, c->ich, c->has_in, n); }
    else if (fabsf(v) > c->peak) c->peak = fabsf(v);
  }
  for (ch = 0; ch < c->ich; ch++) if (!(inplace && ch < c->och)) free(in[ch]);
  for (ch = 0; ch < c->och; ch++) free(out[ch]);
}

static void fuzz_state(const clap_plugin_t *p, const clap_plugin_state_t *st, ctx_t *c) {
  mem_t good = {0}; good.fail_at = -1;
  clap_ostream_t os = {&good, s_write};
  if (!st->save(p, &os)) { FAIL("state save failed"); return; }
  for (int it = 0; it < 600; it++) {
    mem_t m = {0}; m.fail_at = -1;
    int64_t L;
    int kind = it % 8;
    if (kind == 0) { L = rnd() % 64; m.buf = malloc((size_t)L + 1); for (int64_t k = 0; k < L; k++) m.buf[k] = (uint8_t)rnd(); }
    else if (kind == 1) { L = rnd() % 20000; m.buf = malloc((size_t)L + 1); for (int64_t k = 0; k < L; k++) m.buf[k] = (uint8_t)rnd(); }
    else if (kind == 2) { L = good.len ? rnd() % good.len : 0; m.buf = malloc((size_t)L + 1); memcpy(m.buf, good.buf, (size_t)L); } /* truncated */
    else if (kind == 3 || kind == 4) { /* bit flips / byte stomps */
      L = good.len; m.buf = malloc((size_t)L + 1); memcpy(m.buf, good.buf, (size_t)L);
      int flips = 1 + rnd() % 8;
      for (int k = 0; k < flips && L; k++) { int64_t at = rnd() % L; if (kind == 3) m.buf[at] ^= (uint8_t)(1u << (rnd() % 8)); else m.buf[at] = (uint8_t)rnd(); }
    } else if (kind == 5) { /* stomp aligned 4-byte words with NaN/Inf/huge float bit patterns */
      L = good.len; m.buf = malloc((size_t)L + 1); memcpy(m.buf, good.buf, (size_t)L);
      static const uint32_t pats[] = {0x7FC00000u, 0x7F800000u, 0xFF800000u, 0x7F7FFFFFu, 0xFFFFFFFFu, 0x80000000u, 0x00000001u, 0x4B000000u};
      for (int k = 0; k < 1 + (int)(rnd() % 6) && L >= 4; k++) { int64_t at = (rnd() % (L / 4)) * 4; uint32_t v = pats[rnd() % 8]; memcpy(m.buf + at, &v, 4); }
    } else if (kind == 6) { /* valid + trailing garbage */
      L = good.len + 1 + rnd() % 300; m.buf = malloc((size_t)L + 1); memcpy(m.buf, good.buf, (size_t)good.len);
      for (int64_t k = good.len; k < L; k++) m.buf[k] = (uint8_t)rnd();
    } else { /* valid but delivered 1..3 bytes at a time, or erroring midway */
      L = good.len; m.buf = malloc((size_t)L + 1); memcpy(m.buf, good.buf, (size_t)L);
      m.chunk = 1 + rnd() % 3; if (rnd() % 2 && L) m.fail_at = (int)(rnd() % L);
    }
    m.len = L;
    clap_istream_t is = {&m, s_read};
    (void)st->load(p, &is);
    free(m.buf);
    /* params must still read back finite and in range */
    const clap_plugin_params_t *pp = p->get_extension(p, CLAP_EXT_PARAMS);
    for (uint32_t k = 0; pp && k < nparams; k++) {
      double v = NAN;
      if (pp->get_value(p, pinfo[k].id, &v) && (!isfinite(v) || v < pinfo[k].min_value - 1e-6 || v > pinfo[k].max_value + 1e-6))
        { FAIL("after corrupt state (kind %d) param %u '%s' = %g outside [%g,%g]", kind, pinfo[k].id, pinfo[k].name, v, pinfo[k].min_value, pinfo[k].max_value); break; }
    }
    if (c) run_block(c, 256, 2, 0, 0, 0, 0);
  }
  /* save with a short-writing and a failing stream */
  mem_t w1 = {0}; w1.chunk = 3; w1.fail_at = -1; clap_ostream_t o1 = {&w1, s_write};
  if (!st->save(p, &o1)) FAIL("state save through a 3-byte-chunk stream failed");
  else {
    mem_t r1 = {0}; r1.buf = w1.buf; r1.len = w1.len; r1.fail_at = -1; clap_istream_t i1 = {&r1, s_read};
    if (!st->load(p, &i1)) FAIL("chunked save did not reload");
  }
  free(w1.buf);
  mem_t w2 = {0}; w2.fail_at = 5; clap_ostream_t o2 = {&w2, s_write};
  (void)st->save(p, &o2); free(w2.buf);
  /* restore the good state */
  mem_t r = {0}; r.buf = good.buf; r.len = good.len; r.fail_at = -1; clap_istream_t is = {&r, s_read};
  if (!st->load(p, &is)) FAIL("own saved state did not reload");
  free(good.buf);
}

int main(int argc, char **argv) {
  int iters = argc > 1 ? atoi(argv[1]) : 60;
#ifdef CLAP_FUZZ_SETUP
  CLAP_FUZZ_SETUP();
#endif
  if (argc > 2) g_rng ^= strtoull(argv[2], NULL, 10) * 0x2545F4914F6CDD1Dull;
  if (!clap_entry.init("/tmp/fuzz.clap")) { printf("entry init failed\n"); return 1; }
  const clap_plugin_factory_t *f = clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_descriptor_t *d = f->get_plugin_descriptor(f, 0);
  printf("plugin: %s (%s)\n", d->name, d->id);
  static const double rates[] = {44100, 48000, 88200, 96000, 176400, 192000, 22050, 8000, 384000, 0, -1, NAN, INFINITY, 1e9};
  static const uint32_t blocks[] = {1, 2, 3, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 255, 256, 257, 511, 512, 513, 1024, 2048, 4095, 4096};
  for (size_t ri = 0; ri < sizeof rates / sizeof rates[0]; ri++) {
    const clap_plugin_t *p = f->create_plugin(f, &host, d->id);
    if (!p || !p->init(p)) { FAIL("create/init failed"); continue; }
    const clap_plugin_params_t *pp = p->get_extension(p, CLAP_EXT_PARAMS);
    nparams = pp ? pp->count(p) : 0; if (nparams > 512) nparams = 512;
    for (uint32_t k = 0; k < nparams; k++) {
      memset(&pinfo[k], 0, sizeof pinfo[k]);
      if (!pp->get_info(p, k, &pinfo[k])) FAIL("get_info %u", k);
      double v; char txt[256];
      if (pp->get_value(p, pinfo[k].id, &v)) {
        if (!isfinite(v)) FAIL("param %u default not finite", k);
        if (pp->value_to_text(p, pinfo[k].id, v, txt, sizeof txt)) { double back; (void)pp->text_to_value(p, pinfo[k].id, txt, &back); }
        static const double odd[] = {NAN, INFINITY, -INFINITY, 1e300, -1e300, -0.0};
        for (int q = 0; q < 6; q++) { pp->value_to_text(p, pinfo[k].id, odd[q], txt, sizeof txt); pp->value_to_text(p, pinfo[k].id, odd[q], txt, 1); }
        double junk; pp->text_to_value(p, pinfo[k].id, "", &junk); pp->text_to_value(p, pinfo[k].id, "nan", &junk); pp->text_to_value(p, pinfo[k].id, "inf", &junk);
        pp->text_to_value(p, pinfo[k].id, "-1e999", &junk); pp->text_to_value(p, pinfo[k].id, "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz", &junk);
        if (pp->text_to_value(p, pinfo[k].id, "nan", &junk) && !isfinite(junk)) FAIL("text_to_value('nan') gave non-finite for %u", k);
      }
    }
    { double v; char txt[64]; pp->get_value(p, 0xFFFFFFF0u, &v); pp->value_to_text(p, 0xFFFFFFF0u, 0, txt, sizeof txt); clap_param_info_t inf; pp->get_info(p, 99999, &inf); }
    /* ports */
    ctx_t c; memset(&c, 0, sizeof c); c.p = p; c.och = 2; c.ich = 2; c.has_in = 1;
    const clap_plugin_audio_ports_t *ap = p->get_extension(p, CLAP_EXT_AUDIO_PORTS);
    if (ap) {
      clap_audio_port_info_t pi;
      c.has_in = ap->count(p, true) > 0;
      if (c.has_in && ap->get(p, 0, true, &pi)) c.ich = pi.channel_count;
      if (ap->count(p, false) > 0 && ap->get(p, 0, false, &pi)) c.och = pi.channel_count;
      ap->get(p, 99, true, &pi); ap->get(p, 99, false, &pi);
    }
    const clap_plugin_state_t *st = p->get_extension(p, CLAP_EXT_STATE);
    if (st && ri == 0) fuzz_state(p, st, NULL); /* inactive */
    double sr = rates[ri];
    if (!p->activate(p, sr, 1, 4096)) { if (sr > 0 && isfinite(sr) && sr < 1e6) FAIL("activate(%g) refused", sr); p->destroy(p); continue; }
    c.sr = sr;
    p->start_processing(p);
    const clap_plugin_tail_t *tl = p->get_extension(p, CLAP_EXT_TAIL);
    const clap_plugin_latency_t *lat = p->get_extension(p, CLAP_EXT_LATENCY);
    /* block sizes, including 0 */
    run_block(&c, 0, 2, 1, 0, 30, 0);
    for (size_t bi = 0; bi < sizeof blocks / sizeof blocks[0]; bi++) run_block(&c, blocks[bi], 1, 0, (int)(bi & 1), 4, 0);
    for (int it = 0; it < iters; it++) {
      uint32_t n = blocks[rnd() % (sizeof blocks / sizeof blocks[0])];
      if (rnd() % 20 == 0) n = 0;
      int evil = rnd() % 3 == 0;
      run_block(&c, n, (int)(rnd() % 6), evil, (int)(rnd() % 2), (int)(rnd() % 24), evil ? (int)(rnd() % 4) : 0);
      if (rnd() % 50 == 0) p->reset(p);
      if (rnd() % 40 == 0 && pp) { nev = 0; for (int k = 0; k < 8; k++) add_param(0, 1); pp->flush(p, &in_events, &out_events); }
      if (rnd() % 60 == 0 && st) { mem_t m = {0}; m.fail_at = -1; clap_ostream_t os = {&m, s_write}; st->save(p, &os);
        if (m.len > 8 && rnd() % 2) m.buf[rnd() % m.len] ^= 0x40; m.pos = 0; clap_istream_t is = {&m, s_read}; st->load(p, &is); free(m.buf); }
      if (tl) { uint32_t t = tl->get(p); (void)t; }
      if (lat) { uint32_t l = lat->get(p); if (l > 1000000u) FAIL("latency %u absurd", l); }
    }
    if (st && ri == 1) fuzz_state(p, st, &c); /* active */
    if (ri == 1) { /* odd bus layouts: mono in/out, mono out only, no input bus at all */
      ctx_t m = c; float pk;
      static const int lay[3][3] = {{1, 1, 1}, {2, 1, 1}, {2, 2, 0}};
      for (int L = 0; L < 3; L++) {
        m.ich = (uint32_t)lay[L][0]; m.och = (uint32_t)lay[L][1]; m.has_in = lay[L][2]; m.peak = 0; m.nonfinite = 0;
        for (int k = 0; k < 120; k++) run_block(&m, blocks[rnd() % (sizeof blocks / sizeof blocks[0])], 1 + (int)(rnd() % 2), 0, 0, (int)(rnd() % 6), 0);
        pk = m.peak;
        if (m.nonfinite) FAIL("layout %d: non-finite output", L);
        if (pk > 64.f) FAIL("layout %d: runaway %g", L, pk);
      }
    }
    /* clean signal after all the abuse must be finite and settle */
    c.peak = 0; long nf0 = c.nonfinite;
    /* a NaN pushed in earlier must not have poisoned filters/delays: no reset() here */
    for (int k = 0; k < 400; k++) run_block(&c, 512, 1, 0, 0, 0, 0);
    if (c.nonfinite != nf0) FAIL("rate %g: %ld non-finite samples on clean input after fuzz (state poisoned)", sr, c.nonfinite - nf0);
    if (c.passthru) printf("note: rate %g: %ld non-finite samples only in blocks whose input was non-finite\n", sr, c.passthru);
    if (c.nonfinite) FAIL("rate %g: %ld non-finite output samples during fuzz", sr, c.nonfinite);
    if (c.peak > 64.f) FAIL("rate %g: runaway clean output peak %g", sr, c.peak);
    p->stop_processing(p);
    p->deactivate(p);
    /* re-activate at a different rate without destroy */
    if (p->activate(p, 96000, 1, 4096)) { p->start_processing(p); run_block(&c, 4096, 2, 0, 0, 3, 0); p->stop_processing(p); p->deactivate(p); }
    p->destroy(p);
  }
  clap_entry.deinit();
  printf("%s: %s (%d failures)\n", d->name, g_fail ? "FUZZ FAILED" : "FUZZ PASSED", g_fail);
  return g_fail ? 1 : 0;
}
