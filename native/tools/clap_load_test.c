/*
 * clap_load_test.c - a tiny CLAP host that proves a built .clap really loads and makes finite audio.
 *
 *   clap_load_test PLUGIN.clap [more.clap ...]
 *
 * For each file: load the library, call clap_entry.init and get_factory, then for EVERY plug-in in the factory create it,
 * init + activate it, feed a sine into its inputs (plus a note-on, so instruments sound), run 64 blocks and check that
 * every output sample is finite. Prints one line per plug-in and exits 1 on the first problem.
 * Windows: cl /nologo /I<clap>\include clap_load_test.c      macOS/Linux: cc -I<clap>/include clap_load_test.c -lm -ldl
 * (A macOS .clap is a bundle folder: the binary inside Contents/MacOS is found automatically.)
 */
#include <clap/clap.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#  define WIN32_LEAN_AND_MEAN
#  include <windows.h>
#else
#  include <dirent.h>
#  include <dlfcn.h>
#  include <sys/stat.h>
#endif

#define BLOCK 256
#define BLOCKS 64
#define MAXPORTS 8
#define MAXCH 8

static const void *host_get_extension(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static void host_nop(const clap_host_t *h) { (void)h; }
static const clap_host_t HOST = {CLAP_VERSION_INIT, NULL, "hx-load-test", "HypnoMix", "", "1.0",
                                 host_get_extension, host_nop, host_nop, host_nop};

typedef struct { clap_input_events_t in; clap_event_note_t note; int sent; } Events;
static uint32_t ev_size(const clap_input_events_t *l) { return ((Events *)l->ctx)->sent ? 0 : 1; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) {
  (void)i; return &((Events *)l->ctx)->note.header;
}
static bool out_try_push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l; (void)e; return true; }

static void *open_lib(const char *path, char *err, size_t n) {
#ifdef _WIN32
  HMODULE m = LoadLibraryA(path);
  if (!m) snprintf(err, n, "LoadLibrary failed (%lu)", GetLastError());
  return m;
#else
  char bin[4096];
  snprintf(bin, sizeof bin, "%s", path);
  struct stat st;
  if (stat(path, &st) == 0 && S_ISDIR(st.st_mode)) {
    char dir[4096];
    snprintf(dir, sizeof dir, "%s/Contents/MacOS", path);
    DIR *d = opendir(dir);
    if (d) {
      struct dirent *e;
      while ((e = readdir(d))) if (e->d_name[0] != '.') { snprintf(bin, sizeof bin, "%s/%s", dir, e->d_name); break; }
      closedir(d);
    }
  }
  void *m = dlopen(bin, RTLD_NOW);
  if (!m) snprintf(err, n, "%s", dlerror());
  return m;
#endif
}
static void *find_sym(void *lib, const char *name) {
#ifdef _WIN32
  return (void *)GetProcAddress((HMODULE)lib, name);
#else
  return dlsym(lib, name);
#endif
}

static int run_plugin(const clap_plugin_factory_t *f, uint32_t idx) {
  const clap_plugin_descriptor_t *d = f->get_plugin_descriptor(f, idx);
  if (!d) { printf("  FAIL: no descriptor %u\n", idx); return 1; }
  const clap_plugin_t *p = f->create_plugin(f, &HOST, d->id);
  if (!p) { printf("  FAIL: create_plugin %s\n", d->id); return 1; }
  if (!p->init(p)) { printf("  FAIL: init %s\n", d->id); return 1; }

  const clap_plugin_audio_ports_t *ap = (const clap_plugin_audio_ports_t *)p->get_extension(p, CLAP_EXT_AUDIO_PORTS);
  static float inbuf[MAXPORTS][MAXCH][BLOCK], outbuf[MAXPORTS][MAXCH][BLOCK];
  float *inptr[MAXPORTS][MAXCH], *outptr[MAXPORTS][MAXCH];
  clap_audio_buffer_t ins[MAXPORTS], outs[MAXPORTS];
  uint32_t nin = 0, nout = 0;
  if (ap) {
    nin = ap->count(p, true); nout = ap->count(p, false);
    if (nin > MAXPORTS) nin = MAXPORTS;
    if (nout > MAXPORTS) nout = MAXPORTS;
    for (int isin = 1; isin >= 0; isin--) {
      uint32_t n = isin ? nin : nout;
      for (uint32_t i = 0; i < n; i++) {
        clap_audio_port_info_t info;
        uint32_t ch = 2;
        if (ap->get(p, i, isin, &info)) ch = info.channel_count;
        if (ch > MAXCH) ch = MAXCH;
        clap_audio_buffer_t *b = isin ? &ins[i] : &outs[i];
        memset(b, 0, sizeof *b);
        b->channel_count = ch;
        for (uint32_t c = 0; c < ch; c++) {
          if (isin) inptr[i][c] = inbuf[i][c]; else outptr[i][c] = outbuf[i][c];
        }
        if (isin) b->data32 = inptr[i]; else b->data32 = outptr[i];
      }
    }
  }
  if (!p->activate(p, 48000.0, 32, BLOCK)) { printf("  FAIL: activate %s\n", d->id); return 1; }
  if (!p->start_processing(p)) { printf("  FAIL: start_processing %s\n", d->id); return 1; }

  Events ev;
  memset(&ev, 0, sizeof ev);
  ev.in.ctx = &ev; ev.in.size = ev_size; ev.in.get = ev_get;
  ev.note.header.size = sizeof ev.note; ev.note.header.type = CLAP_EVENT_NOTE_ON;
  ev.note.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  ev.note.note_id = 1; ev.note.port_index = 0; ev.note.channel = 0; ev.note.key = 48; ev.note.velocity = 0.9;
  clap_output_events_t oe = {NULL, out_try_push};

  double peak = 0.0, phase = 0.0;
  int bad = 0;
  for (int blk = 0; blk < BLOCKS && !bad; blk++) {
    for (uint32_t i = 0; i < nin; i++)
      for (uint32_t c = 0; c < ins[i].channel_count; c++)
        for (int s = 0; s < BLOCK; s++) inbuf[i][c][s] = 0.25f * (float)sin(phase + 2.0 * 3.14159265358979 * 220.0 / 48000.0 * s);
    phase += 2.0 * 3.14159265358979 * 220.0 / 48000.0 * BLOCK;
    clap_process_t pr;
    memset(&pr, 0, sizeof pr);
    pr.steady_time = (int64_t)blk * BLOCK; pr.frames_count = BLOCK;
    pr.audio_inputs = nin ? ins : NULL; pr.audio_inputs_count = nin;
    pr.audio_outputs = nout ? outs : NULL; pr.audio_outputs_count = nout;
    pr.in_events = &ev.in; pr.out_events = &oe;
    ev.sent = blk > 0;
    clap_process_status st = p->process(p, &pr);
    if (st == CLAP_PROCESS_ERROR) { printf("  FAIL: process error %s block %d\n", d->id, blk); bad = 1; break; }
    for (uint32_t i = 0; i < nout && !bad; i++)
      for (uint32_t c = 0; c < outs[i].channel_count && !bad; c++)
        for (int s = 0; s < BLOCK; s++) {
          float v = outbuf[i][c][s];
          if (!isfinite(v)) { printf("  FAIL: non-finite output %s block %d\n", d->id, blk); bad = 1; break; }
          if (fabs(v) > peak) peak = fabs(v);
        }
  }
  p->stop_processing(p);
  p->deactivate(p);
  p->destroy(p);
  if (bad) return 1;
  printf("  OK %-28s in=%u out=%u peak=%.4f\n", d->id, nin, nout, peak);
  return 0;
}

int main(int argc, char **argv) {
  if (argc < 2) { fprintf(stderr, "usage: %s plugin.clap [...]\n", argv[0]); return 2; }
  int fails = 0, total = 0;
  for (int a = 1; a < argc; a++) {
    char err[512] = "";
    printf("%s\n", argv[a]);
    void *lib = open_lib(argv[a], err, sizeof err);
    if (!lib) { printf("  FAIL: %s\n", err); fails++; continue; }
    const clap_plugin_entry_t *entry = (const clap_plugin_entry_t *)find_sym(lib, "clap_entry");
    if (!entry) { printf("  FAIL: no clap_entry\n"); fails++; continue; }
    if (!entry->init(argv[a])) { printf("  FAIL: clap_entry.init\n"); fails++; continue; }
    const clap_plugin_factory_t *f = (const clap_plugin_factory_t *)entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
    if (!f) { printf("  FAIL: no plugin factory\n"); fails++; continue; }
    uint32_t n = f->get_plugin_count(f);
    if (!n) { printf("  FAIL: factory is empty\n"); fails++; continue; }
    for (uint32_t i = 0; i < n; i++) { total++; if (run_plugin(f, i)) fails++; }
    entry->deinit();
  }
  printf("%d plug-in(s) loaded and processed, %d failure(s)\n", total - fails, fails);
  return fails ? 1 : 0;
}
