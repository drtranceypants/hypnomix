/*
 * HypnoBass CLAP glue regression tests (Dec 12 ratchet):
 *  - hb_clampf(NaN) never returns NaN
 *  - state_load while active writes neither p[] nor p_sm[]; process() takes the new
 *    targets and p_sm[] glides toward them (no click); get_value shows the load at once
 *  - state_load while inactive applies immediately (p and p_sm)
 *  - every instance shares one read-only wavetable/antialias table set, identical to a
 *    freshly built private copy
 * Build: cc -std=c11 -O2 -Wall -Wextra -Werror -I src -I <clap>/include tests/test_hypnobass_clap.c -lm -lpthread
 */
#include <assert.h>
#include <stdio.h>
#include "hb_clap.c"

#ifdef __APPLE__
/* GUI stubs: the WKWebView GUI (hb_gui_macos.mm) is not part of this DSP/glue test */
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
static uint32_t ev_size(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) { (void)l; (void)i; return NULL; }

typedef struct { char buf[8192]; size_t n, pos; } mem_t;
static int64_t mem_write(const clap_ostream_t *s, const void *b, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; if (m->n + n > sizeof m->buf) return -1; memcpy(m->buf + m->n, b, n); m->n += n; return (int64_t)n;
}
static int64_t mem_read(const clap_istream_t *s, void *b, uint64_t n) {
  mem_t *m = (mem_t *)s->ctx; size_t left = m->n - m->pos; if (n > left) n = left; memcpy(b, m->buf + m->pos, n); m->pos += n; return (int64_t)n;
}

static float oL[256], oR[256];
static void run(const clap_plugin_t *pl) {
  float *op[2] = {oL, oR};
  clap_audio_buffer_t ob = {op, NULL, 2, 0, 0};
  clap_input_events_t ie = {NULL, ev_size, ev_get};
  clap_process_t pr; memset(&pr, 0, sizeof pr);
  pr.frames_count = 256; pr.audio_outputs = &ob; pr.audio_outputs_count = 1; pr.in_events = &ie;
  assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
}

/* pick a continuous (smoothed) parameter with a decent range */
static int pick_param(void) {
  int i;
  for (i = 0; i < HB_NUM_PARAMS; i++)
    if (!hb_param_table[i].stepped && hb_param_table[i].max - hb_param_table[i].min >= 0.99f) return i;
  return -1;
}

static float private_wt[HB_WT_BANKS][2][HB_WT_MIPS][HB_WT_SIZE];
static hb_o2_tables private_o2;

int main(void) {
  clap_host_t host;
  const clap_plugin_factory_t *fac;
  const clap_plugin_t *pl, *pl2;
  hb_plug *h, *h2;
  int pid = pick_param();
  assert(pid >= 0);
  memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION; host.name = "HbClapTest"; host.get_extension = host_ext;
  host.request_restart = host_noop; host.request_process = host_noop; host.request_callback = host_noop;
  fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  pl = fac->create_plugin(fac, &host, desc.id);
  pl2 = fac->create_plugin(fac, &host, desc.id);
  assert(pl && pl2 && pl->init(pl) && pl2->init(pl2));
  h = (hb_plug *)pl->plugin_data; h2 = (hb_plug *)pl2->plugin_data;

  printf("NaN clamp\n");
  {
    float nanv = NAN, c = hb_clampf(nanv, -1.f, 1.f);
    CHECK(c == c && c == -1.f, "hb_clampf(NaN) = %g", (double)c);
  }

  printf("Push 3 remote controls & param modules\n");
  {
    const clap_plugin_remote_controls_t *rc = (const clap_plugin_remote_controls_t *)pl->get_extension(pl, CLAP_EXT_REMOTE_CONTROLS);
    CHECK(rc != NULL, "missing CLAP_EXT_REMOTE_CONTROLS");
    if (rc) {
      uint32_t np = rc->count(pl), pi, ki;
      CHECK(np == 6u, "expected 6 Push 3 remote control pages, got %u", np);
      for (pi = 0; pi < np; pi++) {
        clap_remote_controls_page_t pg;
        CHECK(rc->get(pl, pi, &pg), "rc->get(%u) failed", pi);
        CHECK(pg.section_name[0] != '\0' && pg.page_name[0] != '\0', "page %u empty name", pi);
        for (ki = 0; ki < CLAP_REMOTE_CONTROLS_COUNT; ki++) {
          CHECK(pg.param_ids[ki] < HB_NUM_PARAMS, "page %u slot %u invalid param_id %u", pi, ki, pg.param_ids[ki]);
        }
      }
      clap_remote_controls_page_t main_pg;
      CHECK(rc->get(pl, 0, &main_pg) && main_pg.param_ids[0] == HB_P_MACRO1 && main_pg.param_ids[2] == HB_P_MACRO5,
            "Push 3 Bank 1 must map Macro 1 (Wobble) -> slot 0 and Macro 5 (Wobble Rate) -> slot 2");
    }
    for (uint32_t i = 0; i < HB_NUM_PARAMS; i++) {
      clap_param_info_t info;
      CHECK(ext_params.get_info(pl, i, &info) && info.module[0] != '\0', "param %u missing module group", i);
    }
  }

  printf("shared tables\n");
  CHECK(h->dsp->wt == h2->dsp->wt && h->dsp->o2 == h2->dsp->o2, "instances do not share the tables");
  hb_build_wavetables_into(private_wt);
  hb_o2_build(&private_o2);
  CHECK(!memcmp(private_wt, h->dsp->wt, sizeof private_wt), "shared wavetables differ from a fresh build");
  CHECK(!memcmp(&private_o2, h->dsp->o2, sizeof private_o2), "shared antialias tables differ from a fresh build");

  printf("state load while inactive (param %d '%s')\n", pid, hb_param_table[pid].name);
  {
    mem_t m; clap_ostream_t os = {&m, mem_write}; clap_istream_t is = {&m, mem_read};
    float lo = hb_param_table[pid].min, hi = hb_param_table[pid].max;
    memset(&m, 0, sizeof m);
    h->dsp->p[pid] = h->dsp->p_sm[pid] = hi;
    CHECK(ext_state.save(pl, &os), "save failed");
    h->dsp->p[pid] = h->dsp->p_sm[pid] = lo;
    m.pos = 0;
    CHECK(ext_state.load(pl, &is), "load failed");
    CHECK(h->dsp->p[pid] == hi && h->dsp->p_sm[pid] == hi, "inactive load not applied at once");

    printf("state load while active\n");
    assert(pl->activate(pl, 48000.0, 32, 256));
    run(pl);
    h->dsp->p[pid] = h->dsp->p_sm[pid] = lo;
    memset(&m, 0, sizeof m);
    {
      /* craft a blob with only this param at hi */
      hb_state_hdr hdr = {{'H', 'B', 'S', '2'}, 2u, 1u};
      hb_state_kv kv = {(uint32_t)pid, hi};
      memcpy(m.buf, &hdr, sizeof hdr); memcpy(m.buf + sizeof hdr, &kv, sizeof kv); m.n = sizeof hdr + sizeof kv;
    }
    CHECK(ext_state.load(pl, &is), "active load failed");
    CHECK(h->dsp->p[pid] == lo, "active load wrote p[] from the main thread");
    CHECK(h->dsp->p_sm[pid] == lo, "active load wrote p_sm[] from the main thread");
    {
      double v = 0; ext_params.get_value(pl, (clap_id)pid, &v);
      CHECK(fabs(v - hi) < 1e-6, "get_value does not show the pending load (%g)", v);
    }
    run(pl);
    CHECK(h->dsp->p[pid] == hi, "process() did not take the loaded target");
    CHECK(h->dsp->p_sm[pid] != hi, "p_sm jumped straight to the new value (click)");
    {
      int b; for (b = 0; b < 400; b++) run(pl);
      CHECK(fabsf(h->dsp->p_sm[pid] - hi) < 1e-3f * (hi - lo) + 1e-6f, "p_sm did not glide to the target (%g)", (double)h->dsp->p_sm[pid]);
    }
    {
      int i, ok = 1; for (i = 0; i < 256; i++) if (!isfinite(oL[i]) || !isfinite(oR[i])) ok = 0;
      CHECK(ok, "non-finite output");
    }
    pl->deactivate(pl);
  }

  {
    int cc; char txt[64]; static const double odd[] = {INFINITY, -INFINITY, NAN, 1e30, -1e30};
    clap_event_transport_t tr; clap_process_t pr; clap_input_events_t ie = {NULL, ev_size, ev_get};
    float *op[2] = {oL, oR}; clap_audio_buffer_t ob = {op, NULL, 2, 0, 0};
    printf("odd values from a host\n");
    assert(pl->activate(pl, 48000.0, 32, 256));
    for (cc = 20; cc < 28; cc++) {
      uint8_t m3[3] = {0xB0, (uint8_t)cc, 0xFF}; int i;
      hb_midi_event(h->dsp, m3, 3);
      for (i = 0; i < HB_NUM_PARAMS; i++)
        CHECK(h->dsp->p[i] <= hb_param_table[i].max, "a controller byte over 127 put %s at %g", hb_param_table[i].name, (double)h->dsp->p[i]);
    }
    memset(&pr, 0, sizeof pr); memset(&tr, 0, sizeof tr);
    pr.frames_count = 256; pr.audio_outputs = &ob; pr.audio_outputs_count = 1; pr.in_events = &ie; pr.transport = &tr;
    tr.flags = CLAP_TRANSPORT_HAS_TEMPO; tr.tempo = 87.0;
    pl->process(pl, &pr);
    CHECK(h->bpm == 87.0f, "tempo not taken (%g)", (double)h->bpm);
    tr.tempo = NAN; pl->process(pl, &pr);
    tr.tempo = 0.0; pl->process(pl, &pr);
    CHECK(h->bpm == 87.0f, "an odd tempo did not keep the last one (%g)", (double)h->bpm);
    for (cc = 0; cc < HB_NUM_PARAMS; cc++) {
      size_t k;
      for (k = 0; k < sizeof odd / sizeof odd[0]; k++) {
        CHECK(ext_params.value_to_text(pl, (clap_id)cc, odd[k], txt, sizeof txt), "value_to_text refused %d", cc);
        CHECK(!strstr(txt, "nan") && !strstr(txt, "inf"), "value_to_text says %s", txt);
      }
    }
    CHECK(!ext_params.value_to_text(pl, HB_NUM_PARAMS, 0.0, txt, sizeof txt), "text for a parameter that is not there");
    pl->deactivate(pl);
  }

  pl->destroy(pl);
  pl2->destroy(pl2);
  printf("%d checks, %d failed\n", checks, fails);
  if (fails) return 1;
  printf("ALL HYPNOBASS CLAP TESTS PASSED\n");
  return 0;
}
