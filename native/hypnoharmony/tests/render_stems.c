/*
 * HypnoHarmony — Offline Stem Renderer & Benchmark Harness
 * Usage: render_stems <lead.wav> <sidechain.wav> <out.wav> <preset_idx> [midi_events.txt]
 *
 * Reads 16/24/32-bit PCM or float WAV files, runs hh_process_block in 256-sample blocks,
 * logs real-time CPU factor & detected chord timeline, and writes 32-bit float stereo WAV.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include "hh_core.h"

typedef struct {
  float *l;
  float *r;
  uint32_t frames;
  uint32_t sr;
} wav_buf;

static int read_wav(const char *path, wav_buf *wb) {
  memset(wb, 0, sizeof *wb);
  FILE *f = fopen(path, "rb");
  if (!f) { fprintf(stderr, "Cannot open %s\n", path); return 0; }
  uint8_t hdr[12];
  if (fread(hdr, 1, 12, f) != 12 || memcmp(hdr, "RIFF", 4) || memcmp(hdr + 8, "WAVE", 4)) {
    fclose(f); return 0;
  }
  uint16_t audio_fmt = 1, ch = 2, bps = 16;
  uint32_t sr = 48000, data_bytes = 0;
  long data_pos = 0;
  while (!feof(f)) {
    uint8_t chdr[8];
    if (fread(chdr, 1, 8, f) != 8) break;
    uint32_t sz = chdr[4] | ((uint32_t)chdr[5]<<8) | ((uint32_t)chdr[6]<<16) | ((uint32_t)chdr[7]<<24);
    if (memcmp(chdr, "fmt ", 4) == 0) {
      uint8_t fmt[40];
      size_t rd = sz < 40 ? sz : 40;
      if (fread(fmt, 1, rd, f) != rd) break;
      audio_fmt = fmt[0] | ((uint16_t)fmt[1]<<8);
      ch = fmt[2] | ((uint16_t)fmt[3]<<8);
      sr = fmt[4] | ((uint32_t)fmt[5]<<8) | ((uint32_t)fmt[6]<<16) | ((uint32_t)fmt[7]<<24);
      bps = fmt[14] | ((uint16_t)fmt[15]<<8);
      if (sz > rd) fseek(f, (long)(sz - rd), SEEK_CUR);
    } else if (memcmp(chdr, "data", 4) == 0) {
      data_bytes = sz;
      data_pos = ftell(f);
      break;
    } else {
      fseek(f, (long)sz + (sz & 1), SEEK_CUR);
    }
  }
  if (!data_bytes || !data_pos) { fclose(f); return 0; }
  uint32_t bpf = (uint32_t)ch * (bps / 8);
  uint32_t frames = data_bytes / bpf;
  wb->l = (float *)calloc(frames, sizeof(float));
  wb->r = (float *)calloc(frames, sizeof(float));
  wb->frames = frames;
  wb->sr = sr;

  fseek(f, data_pos, SEEK_SET);
  uint8_t *raw = (uint8_t *)malloc(data_bytes);
  if (fread(raw, 1, data_bytes, f) != data_bytes) { free(raw); fclose(f); return 0; }
  fclose(f);

  for (uint32_t i = 0; i < frames; i++) {
    float vals[2] = {0.0f, 0.0f};
    for (int c = 0; c < ch && c < 2; c++) {
      const uint8_t *p = raw + (size_t)i * bpf + (size_t)c * (bps / 8);
      if (audio_fmt == 3 && bps == 32) {
        float v; memcpy(&v, p, 4); vals[c] = v;
      } else if (bps == 16) {
        int16_t v = (int16_t)(p[0] | (p[1] << 8));
        vals[c] = (float)v / 32768.0f;
      } else if (bps == 24) {
        int32_t v = (int32_t)((uint32_t)p[0] | ((uint32_t)p[1]<<8) | ((uint32_t)p[2]<<16));
        if (v & 0x800000) v |= ~0xFFFFFF;
        vals[c] = (float)v / 8388608.0f;
      }
    }
    wb->l[i] = vals[0];
    wb->r[i] = (ch > 1) ? vals[1] : vals[0];
  }
  free(raw);
  return 1;
}

static int write_wav_f32(const char *path, const float *l, const float *r, uint32_t frames, uint32_t sr) {
  FILE *f = fopen(path, "wb");
  if (!f) return 0;
  uint32_t data_bytes = frames * 2 * 4;
  uint32_t riff_sz = 36 + data_bytes;
  uint16_t fmt = 3, ch = 2, ba = 8, bps = 32;
  uint32_t fmt_sz = 16, br = sr * 8;
  fwrite("RIFF", 1, 4, f); fwrite(&riff_sz, 4, 1, f); fwrite("WAVE", 1, 4, f);
  fwrite("fmt ", 1, 4, f); fwrite(&fmt_sz, 4, 1, f);
  fwrite(&fmt, 2, 1, f); fwrite(&ch, 2, 1, f); fwrite(&sr, 4, 1, f);
  fwrite(&br, 4, 1, f); fwrite(&ba, 2, 1, f); fwrite(&bps, 2, 1, f);
  fwrite("data", 1, 4, f); fwrite(&data_bytes, 4, 1, f);
  for (uint32_t i = 0; i < frames; i++) {
    fwrite(&l[i], 4, 1, f);
    fwrite(&r[i], 4, 1, f);
  }
  fclose(f);
  return 1;
}

typedef struct { uint32_t sample; int on; int key; float vel; } midi_ev;

int main(int argc, char **argv) {
  if (argc < 5) {
    fprintf(stderr, "Usage: %s <lead.wav> <sidechain.wav> <out.wav> <preset_idx> [midi_events.txt]\n", argv[0]);
    return 1;
  }
  wav_buf lead, sc;
  if (!read_wav(argv[1], &lead)) return 1;
  int has_sc = (strcmp(argv[2], "none") != 0) && read_wav(argv[2], &sc);
  int preset = atoi(argv[4]);

  midi_ev evs[1024];
  int n_evs = 0;
  if (argc >= 6 && strcmp(argv[5], "none") != 0) {
    FILE *mf = fopen(argv[5], "r");
    if (mf) {
      double t; int on, key; float vel;
      while (n_evs < 1024 && fscanf(mf, "%lf %d %d %f", &t, &on, &key, &vel) == 4) {
        evs[n_evs].sample = (uint32_t)(t * (double)lead.sr);
        evs[n_evs].on = on; evs[n_evs].key = key; evs[n_evs].vel = vel;
        n_evs++;
      }
      fclose(mf);
    }
  }

  hh_dsp *d = (hh_dsp *)calloc(1, sizeof(hh_dsp));
  hh_init(d, (float)lead.sr);
  hh_apply_preset(d->p, preset);
  /* Optional overrides for A/B renders: HH_SET="60=0.0,61=1" */
  const char *ov = getenv("HH_SET");
  while (ov && *ov) {
    int pid; float pv; int used = 0;
    if (sscanf(ov, "%d=%f%n", &pid, &pv, &used) == 2 && pid >= 0 && pid < HH_NUM_PARAMS) {
      d->p[pid] = pv;
      fprintf(stderr, "override %s = %.3f\n", hh_param_table[pid].name, pv);
    }
    const char *c = strchr(ov, ',');
    ov = c ? c + 1 : NULL;
    (void)used;
  }
  printf("Rendering preset [%d] %s (%s) | sr=%u frames=%u (%.2fs)\n",
         preset, hh_presets[preset].name, hh_presets[preset].category,
         lead.sr, lead.frames, (double)lead.frames / lead.sr);

  float *out_l = (float *)calloc(lead.frames, sizeof(float));
  float *out_r = (float *)calloc(lead.frames, sizeof(float));

  static const char *keys[12] = {"C","C#","D","Eb","E","F","F#","G","Ab","A","Bb","B"};
  static const char *quals[4] = {"Maj","Min","7","Min7"};
  int last_r = -2, last_q = -2;
  int ev_idx = 0;

  struct timespec t0, t1;
  clock_gettime(CLOCK_MONOTONIC, &t0);

  const uint32_t bs = 256;
  /* Optional clash meter: HH_KEYMASK=<hex pitch-class mask of in-key notes, bit0 = C> */
  const char *km = getenv("HH_KEYMASK");
  unsigned keymask = km ? (unsigned)strtoul(km, NULL, 16) : 0u;
  /* chosen = the note each voice was told to sing; sounding = what it actually sings (follows the
     singer's own tuning); lead = how often the singer is out of key at the same moments */
  long sung_voice_blocks = 0, clash_voice_blocks = 0, sound_clash_blocks = 0, lead_off_blocks = 0;
  for (uint32_t off = 0; off < lead.frames; off += bs) {
    uint32_t chunk = (off + bs <= lead.frames) ? bs : (lead.frames - off);
    while (ev_idx < n_evs && evs[ev_idx].sample < off + chunk) {
      if (evs[ev_idx].on) hh_note_on(d, evs[ev_idx].key, evs[ev_idx].vel);
      else hh_note_off(d, evs[ev_idx].key);
      ev_idx++;
    }
    const float *scl = (has_sc && off + chunk <= sc.frames) ? (sc.l + off) : NULL;
    const float *scr = (has_sc && off + chunk <= sc.frames) ? (sc.r + off) : NULL;
    hh_process_block(d, lead.l + off, lead.r + off, scl, scr, out_l + off, out_r + off, chunk);

    if (keymask && d->pt.voicing > 0.48f) {
      for (int v = 0; v < HH_MAX_VOICES; v++) {
        if (!d->tel.voice_active[v] || d->vl_abs[v] < 0) continue;
        sung_voice_blocks++;
        if (!(keymask & (1u << (d->vl_abs[v] % 12)))) clash_voice_blocks++;
        int vb = !(keymask & (1u << (((int)floorf(d->tel.voice_midi[v] + 0.5f)) % 12)));
        sound_clash_blocks += vb;
        lead_off_blocks += !(keymask & (1u << (((int)floorf(d->pt.midi_note + 0.5f)) % 12)));
        if (vb && getenv("HH_CLASHLOG"))
          printf("  clash t=%.2f v%d harm=%.2f lead=%.2f\n", (double)off / lead.sr, v, d->tel.voice_midi[v], d->pt.midi_note);
      }
    }
    if (d->tel.chord_root >= 0 && (d->tel.chord_root != last_r || d->tel.chord_quality != last_q)) {
      last_r = d->tel.chord_root;
      last_q = d->tel.chord_quality;
      printf("  [%5.2fs] Chord -> %s %s (conf=%.2f, key=%s %s)\n",
             (double)off / lead.sr, keys[last_r], quals[last_q], d->tel.chord_conf,
             keys[d->tel.detected_key], d->tel.detected_scale ? "Min" : "Maj");
    }
  }

  clock_gettime(CLOCK_MONOTONIC, &t1);
  double elapsed = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) * 1e-9;
  double audio_s = (double)lead.frames / lead.sr;
  if (keymask) {
    double n = sung_voice_blocks ? (double)sung_voice_blocks : 1.0;
    printf("Out-of-key harmony notes: %.1f%% of sung voice time (%ld of %ld voice-blocks)\n",
           100.0 * clash_voice_blocks / n, clash_voice_blocks, sung_voice_blocks);
    printf("  as sung (rounded actual pitch): harmony %.1f%%, lead itself %.1f%%\n",
           100.0 * sound_clash_blocks / n, 100.0 * lead_off_blocks / n);
  }
  printf("Done in %.3fs (%.1fx realtime, CPU=%.2f%%)\n", elapsed, audio_s / elapsed, 100.0 * elapsed / audio_s);

  write_wav_f32(argv[3], out_l, out_r, lead.frames, lead.sr);
  free(d); free(out_l); free(out_r); free(lead.l); free(lead.r);
  if (has_sc) { free(sc.l); free(sc.r); }
  return 0;
}
