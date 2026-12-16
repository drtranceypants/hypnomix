/* hb_render_cli — offline HypnoBoard render: run a .wav file through a factory board preset.
 *
 *   hb_render_cli [options] <in.wav> <out.wav>
 *   hb_render_cli --list-presets | --list-pickups
 *
 * Reads mono or stereo 16-bit / 24-bit / 32-bit PCM or 32-bit float .wav, runs it through
 * hb_board_process (the same engine as the CLAP/VST3/AU plug-in) and writes 24-bit stereo .wav at the
 * input's sample rate, exactly as long as the input. Plain C11, no dependencies beyond libm. */
#include "hb_board_core.h"
#include <ctype.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define HB_RENDER_BLOCK 512
#ifndef HB_VERSION_STRING
#define HB_VERSION_STRING "1.6.0"
#endif

static void usage(FILE *f) {
  fprintf(f,
          "HypnoBoard offline render %s\n"
          "usage: hb_render_cli [options] <in.wav> <out.wav>\n"
          "       hb_render_cli --list-presets | --list-pickups\n\n"
          "options:\n"
          "  --preset <idx|name>    factory board preset (index from --list-presets, or a name; default 0)\n"
          "  --pickup <0..%d>        pickup voicing (default: the preset's own)\n"
          "  --quality <live|hq2|hq4> oversampling quality (default live; all modes have 0 samples latency)\n"
          "  --bpm <tempo>          tempo for synced delays and modulation (default 120)\n"
          "  --nam <path.nam>       load a NAM model into the board's NAM Rig block (adds one if the preset has none)\n"
          "  --ir <path.wav>        load a cab IR into every amp block of the preset\n"
          "  --gain <dB>            output gain before the 24-bit write (default 0)\n"
          "  --normalize            scale the render so its peak sits at -1 dBFS (overrides --gain)\n"
          "  -h, --help             this help\n",
          HB_VERSION_STRING, hb_pickup_count() - 1);
}

/* ---------------- WAV I/O ---------------- */
typedef struct { int ch, sr, bits, fmt; long frames; float *L, *R; } wav_in;

static uint32_t rd_u32(const unsigned char *p) { return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint16_t rd_u16(const unsigned char *p) { return (uint16_t)(p[0] | p[1] << 8); }

static int wav_read(const char *path, wav_in *w) {
  memset(w, 0, sizeof *w);
  FILE *f = fopen(path, "rb");
  if (!f) { fprintf(stderr, "error: cannot open %s: %s\n", path, strerror(errno)); return -1; }
  unsigned char h[12];
  if (fread(h, 1, 12, f) != 12 || memcmp(h, "RIFF", 4) || memcmp(h + 8, "WAVE", 4)) {
    fprintf(stderr, "error: %s is not a RIFF/WAVE file\n", path); fclose(f); return -1;
  }
  int have_fmt = 0, block_align = 0;
  uint32_t dsz = 0;
  for (;;) {
    unsigned char ck[8];
    if (fread(ck, 1, 8, f) != 8) { fprintf(stderr, "error: %s has no data chunk\n", path); fclose(f); return -1; }
    uint32_t sz = rd_u32(ck + 4);
    if (!memcmp(ck, "data", 4)) {
      if (!have_fmt) { fprintf(stderr, "error: data chunk before fmt chunk\n"); fclose(f); return -1; }
      dsz = sz;
      break;
    }
    long skip = (long)sz + (long)(sz & 1); /* chunks are word-aligned */
    if (!memcmp(ck, "fmt ", 4)) {
      unsigned char fm[40] = {0};
      uint32_t take = sz < sizeof fm ? sz : (uint32_t)sizeof fm;
      if (sz < 16 || fread(fm, 1, take, f) != take) { fprintf(stderr, "error: bad fmt chunk\n"); fclose(f); return -1; }
      w->fmt = rd_u16(fm); w->ch = rd_u16(fm + 2); w->sr = (int)rd_u32(fm + 4);
      block_align = rd_u16(fm + 12); w->bits = rd_u16(fm + 14);
      if (w->fmt == 0xFFFE && sz >= 26) w->fmt = rd_u16(fm + 24); /* WAVE_FORMAT_EXTENSIBLE: sub-format GUID */
      have_fmt = 1;
      skip -= (long)take;
    }
    if (skip && fseek(f, skip, SEEK_CUR)) { fprintf(stderr, "error: truncated %s\n", path); fclose(f); return -1; }
  }
  int pcm = w->fmt == 1 && (w->bits == 16 || w->bits == 24 || w->bits == 32);
  int flt = w->fmt == 3 && w->bits == 32;
  if (!pcm && !flt) { fprintf(stderr, "error: unsupported format (tag %d, %d-bit); use 16/24/32-bit PCM or 32-bit float\n", w->fmt, w->bits); fclose(f); return -1; }
  if (w->ch < 1 || w->ch > 2) { fprintf(stderr, "error: %d channels; mono or stereo only\n", w->ch); fclose(f); return -1; }
  if (w->sr < 8000 || w->sr > 384000) { fprintf(stderr, "error: sample rate %d Hz out of range\n", w->sr); fclose(f); return -1; }
  int bps = w->bits / 8;
  if (block_align != bps * w->ch) block_align = bps * w->ch;
  /* streaming writers leave 0 or 0xFFFFFFFF; then read to the end of the file */
  long pos = ftell(f), end;
  fseek(f, 0, SEEK_END); end = ftell(f); fseek(f, pos, SEEK_SET);
  long avail = end - pos;
  long bytes = (dsz == 0 || dsz == 0xFFFFFFFFu || (long)dsz > avail) ? avail : (long)dsz;
  w->frames = bytes / block_align;
  if (w->frames <= 0) { fprintf(stderr, "error: %s has no audio\n", path); fclose(f); return -1; }
  unsigned char *raw = malloc((size_t)w->frames * (size_t)block_align);
  w->L = malloc((size_t)w->frames * sizeof(float));
  w->R = malloc((size_t)w->frames * sizeof(float));
  if (!raw || !w->L || !w->R) { fprintf(stderr, "error: out of memory\n"); free(raw); fclose(f); return -1; }
  size_t got = fread(raw, (size_t)block_align, (size_t)w->frames, f);
  fclose(f);
  if ((long)got != w->frames) w->frames = (long)got;
  for (long i = 0; i < w->frames; i++) {
    float v[2] = {0, 0};
    for (int c = 0; c < w->ch; c++) {
      const unsigned char *p = raw + (size_t)i * (size_t)block_align + (size_t)c * (size_t)bps;
      if (flt) { uint32_t u = rd_u32(p); float x; memcpy(&x, &u, 4); v[c] = isfinite(x) ? x : 0.0f; }
      else if (w->bits == 16) v[c] = (float)(int16_t)rd_u16(p) / 32768.0f;
      else if (w->bits == 24) { int32_t s = (int32_t)((uint32_t)p[0] << 8 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 24) >> 8; v[c] = (float)s / 8388608.0f; }
      else v[c] = (float)((double)(int32_t)rd_u32(p) / 2147483648.0);
    }
    w->L[i] = v[0];
    w->R[i] = w->ch == 2 ? v[1] : v[0];
  }
  free(raw);
  return 0;
}

static void wr_u32(FILE *f, uint32_t v) { unsigned char b[4] = {(unsigned char)v, (unsigned char)(v >> 8), (unsigned char)(v >> 16), (unsigned char)(v >> 24)}; fwrite(b, 1, 4, f); }
static void wr_u16(FILE *f, uint16_t v) { unsigned char b[2] = {(unsigned char)v, (unsigned char)(v >> 8)}; fwrite(b, 1, 2, f); }

/* 24-bit stereo PCM; returns the number of samples that had to be clipped */
static long wav_write24(const char *path, const float *L, const float *R, long n, int sr) {
  FILE *f = fopen(path, "wb");
  if (!f) { fprintf(stderr, "error: cannot write %s: %s\n", path, strerror(errno)); return -1; }
  uint32_t dbytes = (uint32_t)(n * 6);
  fwrite("RIFF", 1, 4, f); wr_u32(f, 36 + dbytes + (dbytes & 1)); fwrite("WAVE", 1, 4, f);
  fwrite("fmt ", 1, 4, f); wr_u32(f, 16); wr_u16(f, 1); wr_u16(f, 2); wr_u32(f, (uint32_t)sr);
  wr_u32(f, (uint32_t)sr * 6); wr_u16(f, 6); wr_u16(f, 24);
  fwrite("data", 1, 4, f); wr_u32(f, dbytes);
  long clipped = 0;
  unsigned char buf[6 * 1024];
  for (long i = 0; i < n;) {
    int k = 0;
    for (; k < 1024 && i < n; k++, i++) {
      const float v[2] = {L[i], R[i]};
      for (int c = 0; c < 2; c++) {
        double x = (double)v[c] * 8388608.0;
        if (x > 8388607.0) { x = 8388607.0; clipped++; }
        else if (x < -8388608.0) { x = -8388608.0; clipped++; }
        int32_t s = (int32_t)lrint(x);
        unsigned char *p = buf + k * 6 + c * 3;
        p[0] = (unsigned char)s; p[1] = (unsigned char)(s >> 8); p[2] = (unsigned char)(s >> 16);
      }
    }
    fwrite(buf, 6, (size_t)k, f);
  }
  if (dbytes & 1) fputc(0, f);
  if (fclose(f)) { fprintf(stderr, "error: write failed for %s\n", path); return -1; }
  return clipped;
}

/* ---------------- presets ---------------- */
static int ci_eq(const char *a, const char *b) {
  for (; *a && *b; a++, b++) if (tolower((unsigned char)*a) != tolower((unsigned char)*b)) return 0;
  return *a == *b;
}
static int ci_has(const char *hay, const char *needle) {
  size_t n = strlen(needle);
  for (; *hay; hay++) {
    size_t i = 0;
    while (i < n && hay[i] && tolower((unsigned char)hay[i]) == tolower((unsigned char)needle[i])) i++;
    if (i == n) return 1;
  }
  return 0;
}
static int find_preset(const char *s) {
  int np = hb_board_preset_count();
  char *e; long v = strtol(s, &e, 10);
  if (*s && !*e) return (v >= 0 && v < np) ? (int)v : -1;
  for (int i = 0; i < np; i++) if (ci_eq(hb_board_presets[i].name, s)) return i;
  int hit = -1, hits = 0;
  for (int i = 0; i < np; i++) if (ci_has(hb_board_presets[i].name, s)) { hit = i; hits++; }
  if (hits == 1) return hit;
  if (hits > 1) {
    fprintf(stderr, "error: \"%s\" matches %d presets:\n", s, hits);
    for (int i = 0; i < np; i++) if (ci_has(hb_board_presets[i].name, s)) fprintf(stderr, "  %3d  %s\n", i, hb_board_presets[i].name);
    return -2;
  }
  return -1;
}

static int is_amp_slot(const hb_board *b, int s) {
  const hb_pedal_def *d = hb_pedal_get(hb_board_slot_pedal(b, s));
  return d && d->amp;
}

int main(int argc, char **argv) {
  const char *preset = "0", *nam = NULL, *irp = NULL, *in = NULL, *out = NULL;
  int pickup = -1, quality = 0;
  float bpm = 120.0f, gain_db = 0.0f;
  int normalize = 0;
  for (int i = 1; i < argc; i++) {
    const char *a = argv[i];
    int more = i + 1 < argc;
    if (!strcmp(a, "-h") || !strcmp(a, "--help")) { usage(stdout); return 0; }
    else if (!strcmp(a, "--list-presets")) {
      for (int p = 0; p < hb_board_preset_count(); p++)
        printf("%3d  %-22s  %s\n", p, hb_board_presets[p].category, hb_board_presets[p].name);
      return 0;
    } else if (!strcmp(a, "--list-pickups")) {
      for (int p = 0; p < hb_pickup_count(); p++) printf("%2d  %s\n", p, hb_pickup_name(p));
      return 0;
    } else if (!strcmp(a, "--preset") && more) preset = argv[++i];
    else if (!strcmp(a, "--pickup") && more) {
      char *e; long v = strtol(argv[++i], &e, 10);
      if (*e || v < 0 || v >= hb_pickup_count()) { fprintf(stderr, "error: --pickup must be 0..%d\n", hb_pickup_count() - 1); return 2; }
      pickup = (int)v;
    } else if (!strcmp(a, "--quality") && more) {
      const char *q = argv[++i];
      if (ci_eq(q, "live")) quality = 0; else if (ci_eq(q, "hq2")) quality = 1; else if (ci_eq(q, "hq4")) quality = 2;
      else { fprintf(stderr, "error: --quality must be live, hq2 or hq4\n"); return 2; }
    } else if (!strcmp(a, "--bpm") && more) {
      bpm = strtof(argv[++i], NULL);
      if (!(bpm > 20.0f && bpm < 999.0f)) { fprintf(stderr, "error: --bpm must be 20..999\n"); return 2; }
    } else if (!strcmp(a, "--gain") && more) {
      gain_db = strtof(argv[++i], NULL);
      if (!(gain_db >= -60.0f && gain_db <= 24.0f)) { fprintf(stderr, "error: --gain must be -60..+24 dB\n"); return 2; }
    } else if (!strcmp(a, "--normalize")) normalize = 1;
    else if (!strcmp(a, "--nam") && more) nam = argv[++i];
    else if (!strcmp(a, "--ir") && more) irp = argv[++i];
    else if (a[0] == '-' && a[1]) { fprintf(stderr, "error: unknown or incomplete option %s\n\n", a); usage(stderr); return 2; }
    else if (!in) in = a;
    else if (!out) out = a;
    else { fprintf(stderr, "error: too many arguments\n"); return 2; }
  }
  if (!in || !out) { usage(stderr); return 2; }

  int pi = find_preset(preset);
  if (pi < 0) { if (pi == -1) fprintf(stderr, "error: no preset \"%s\" (see --list-presets)\n", preset); return 2; }

  wav_in w;
  if (wav_read(in, &w)) return 1;

  hb_board *b = hb_board_new((float)w.sr);
  if (!b) { fprintf(stderr, "error: out of memory\n"); return 1; }
  hb_board_load_preset(b, pi);
  if (pickup >= 0) hb_board_set_pickup(b, pickup);
  hb_board_set_quality(b, quality);
  hb_board_set_tempo(b, bpm);
  hb_board_settle(b);

  char err[256];
  if (nam) {
    int slot = -1;
    for (int s = 0; s < HB_NUM_SLOTS && slot < 0; s++) if (hb_board_slot_pedal(b, s) == HB_PEDAL_NAM_RIG) slot = s;
    for (int s = 0; s < HB_NUM_SLOTS && slot < 0; s++) if (is_amp_slot(b, s)) slot = s;
    for (int s = 0; s < HB_NUM_SLOTS && slot < 0; s++) if (hb_board_slot_pedal(b, s) == 0) slot = s;
    if (slot < 0) { fprintf(stderr, "error: no free slot for the NAM Rig block\n"); return 1; }
    if (hb_board_slot_pedal(b, slot) != HB_PEDAL_NAM_RIG) { hb_board_set_slot_pedal(b, slot, HB_PEDAL_NAM_RIG); hb_board_settle(b); }
    if (hb_board_load_asset(b, slot, HB_ASSET_NAM, nam, 0, err, sizeof err)) { fprintf(stderr, "error: .nam: %s\n", err[0] ? err : nam); return 1; }
    fprintf(stderr, "nam: %s -> slot %d\n", hb_board_asset_name(b, slot, HB_ASSET_NAM), slot + 1);
  }
  if (irp) {
    int n = 0;
    for (int s = 0; s < HB_NUM_SLOTS; s++) {
      if (!is_amp_slot(b, s)) continue;
      if (hb_board_load_asset(b, s, HB_ASSET_IR, irp, 0, err, sizeof err)) { fprintf(stderr, "error: IR: %s\n", err[0] ? err : irp); return 1; }
      n++;
    }
    if (!n) fprintf(stderr, "warning: preset \"%s\" has no amp block; --ir ignored\n", hb_board_presets[pi].name);
    else fprintf(stderr, "ir: %s -> %d amp block%s\n", irp, n, n == 1 ? "" : "s");
  }
  hb_board_settle(b); /* take the loaded assets and snap every ramp before the first sample */
  hb_board_collect_assets(b);

  float *oL = malloc((size_t)w.frames * sizeof(float)), *oR = malloc((size_t)w.frames * sizeof(float));
  if (!oL || !oR) { fprintf(stderr, "error: out of memory\n"); return 1; }
  for (long o = 0; o < w.frames; o += HB_RENDER_BLOCK) {
    long c = w.frames - o < HB_RENDER_BLOCK ? w.frames - o : HB_RENDER_BLOCK;
    hb_board_process(b, w.L + o, w.R + o, oL + o, oR + o, (uint32_t)c);
  }
  float pk = 0.0f; long nonfinite = 0;
  for (long i = 0; i < w.frames; i++) {
    if (!isfinite(oL[i])) { oL[i] = 0.0f; nonfinite++; }
    if (!isfinite(oR[i])) { oR[i] = 0.0f; nonfinite++; }
    float a = fabsf(oL[i]) > fabsf(oR[i]) ? fabsf(oL[i]) : fabsf(oR[i]);
    if (a > pk) pk = a;
  }
  if (normalize && pk > 1e-9f) gain_db = -1.0f - 20.0f * log10f(pk);
  const float g = hb_db2lin(gain_db);
  for (long i = 0; i < w.frames; i++) { oL[i] *= g; oR[i] *= g; }
  pk *= g;
  long clipped = wav_write24(out, oL, oR, w.frames, w.sr);
  if (clipped < 0) return 1;

  fprintf(stderr, "rendered \"%s\" (%s), %ld frames @ %d Hz, %s in -> 24-bit stereo out, quality %s, pickup %d (%s), gain %+.1f dB, peak %.3f (%+.1f dBFS)\n",
          hb_board_presets[pi].name, hb_board_presets[pi].category, w.frames, w.sr, w.ch == 1 ? "mono" : "stereo",
          quality == 0 ? "live" : quality == 1 ? "hq2" : "hq4", hb_board_pickup(b), hb_pickup_name(hb_board_pickup(b)),
          gain_db, pk, pk > 0 ? 20.0f * log10f(pk) : -999.0f);
  if (clipped) fprintf(stderr, "warning: %ld samples clipped at 0 dBFS; try --normalize or --gain %.1f\n", clipped, gain_db - 20.0f * log10f(pk) - 1.0f);
  if (nonfinite) fprintf(stderr, "warning: %ld non-finite samples replaced with silence\n", nonfinite);
  free(oL); free(oR); free(w.L); free(w.R);
  hb_board_free(b);
  return 0;
}
