/*
 * hb_render_wav.c — Fast C99 offline WAV renderer for HypnoBass v2 presets.
 * Renders any preset (or batch of presets) from hb_presets.json with expressive
 * 5D MPE gestures (Strike, Glide, Slide, Press, Lift) to 48 kHz 16-bit stereo WAV
 * and writes acoustic QA metrics (Peak dBFS, RMS dBFS, DC offset, finite/clip checks).
 *
 * Compile:
 *   clang -std=c99 -O2 -Inative/hypnobass/src native/hypnobass/tools/hb_render_wav.c -lm -o native/hypnobass/build/hb_render_wav
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <ctype.h>
#include <math.h>
#include "hb_synth_core.h"

#define RENDER_SR 48000
#define RENDER_BLOCK 256

typedef struct {
  char name[128];
  char pack[128];
  float params[HB_NUM_PARAMS];
  int has_param[HB_NUM_PARAMS];
} parsed_preset;

typedef struct {
  int index;
  char name[128];
  char pack[128];
  char wav_path[512];
  double peak_dbfs;
  double rms_dbfs;
  double dc_offset;
  int non_finite;
  int clipped_samples;
  int frames;
} render_stats;

static char *read_entire_file(const char *path, size_t *out_len) {
  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  fseek(f, 0, SEEK_END);
  long sz = ftell(f);
  if (sz < 0) { fclose(f); return NULL; }
  fseek(f, 0, SEEK_SET);
  char *buf = (char *)malloc((size_t)sz + 1);
  if (!buf) { fclose(f); return NULL; }
  size_t rd = fread(buf, 1, (size_t)sz, f);
  fclose(f);
  buf[rd] = '\0';
  if (out_len) *out_len = rd;
  return buf;
}

static const char *skip_ws(const char *p) {
  while (*p && (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')) p++;
  return p;
}

static const char *parse_json_string(const char *p, char *out, size_t out_sz) {
  p = skip_ws(p);
  if (*p != '"') return NULL;
  p++;
  size_t n = 0;
  while (*p && *p != '"') {
    if (*p == '\\' && p[1]) {
      p++;
      char c = *p;
      if (c == 'n') c = '\n';
      else if (c == 't') c = '\t';
      if (out && n + 1 < out_sz) out[n++] = c;
      p++;
    } else {
      if (out && n + 1 < out_sz) out[n++] = *p;
      p++;
    }
  }
  if (out && out_sz > 0) out[n] = '\0';
  return (*p == '"') ? p + 1 : NULL;
}

static const char *skip_json_value(const char *p);

static const char *skip_json_composite(const char *p, char open_c, char close_c) {
  if (*p != open_c) return p;
  int depth = 0;
  int in_str = 0;
  while (*p) {
    if (in_str) {
      if (*p == '\\' && p[1]) { p += 2; continue; }
      if (*p == '"') in_str = 0;
      p++;
      continue;
    }
    if (*p == '"') { in_str = 1; p++; continue; }
    if (*p == open_c) depth++;
    else if (*p == close_c) { depth--; p++; if (depth == 0) return p; continue; }
    p++;
  }
  return p;
}

static const char *skip_json_value(const char *p) {
  p = skip_ws(p);
  if (*p == '"') return parse_json_string(p, NULL, 0);
  if (*p == '{') return skip_json_composite(p, '{', '}');
  if (*p == '[') return skip_json_composite(p, '[', ']');
  while (*p && *p != ',' && *p != '}' && *p != ']' && !isspace((unsigned char)*p)) p++;
  return p;
}

static int find_param_id(const char *key) {
  int i;
  for (i = 0; i < HB_NUM_PARAMS; i++) {
    if (strcmp(hb_param_table[i].key, key) == 0) return i;
  }
  return -1;
}

static int parse_presets_json(const char *json, parsed_preset **out_list, int *out_count) {
  const char *p = strstr(json, "\"presets\"");
  if (!p) return 0;
  p = strchr(p, '[');
  if (!p) return 0;
  p++;

  int cap = 256, count = 0;
  parsed_preset *list = (parsed_preset *)calloc((size_t)cap, sizeof(parsed_preset));
  if (!list) return 0;

  while (*p) {
    p = skip_ws(p);
    if (*p == ']') break;
    if (*p == ',') { p++; continue; }
    if (*p != '{') break;
    p++;

    if (count >= cap) {
      cap *= 2;
      parsed_preset *nl = (parsed_preset *)realloc(list, (size_t)cap * sizeof(parsed_preset));
      if (!nl) { free(list); return 0; }
      list = nl;
    }
    parsed_preset *pr = &list[count];
    memset(pr, 0, sizeof(*pr));
    for (int i = 0; i < HB_NUM_PARAMS; i++) pr->params[i] = hb_param_table[i].def;

    while (*p) {
      p = skip_ws(p);
      if (*p == '}') { p++; break; }
      if (*p == ',') { p++; continue; }
      char key[64];
      p = parse_json_string(p, key, sizeof(key));
      if (!p) break;
      p = skip_ws(p);
      if (*p == ':') p++;
      p = skip_ws(p);

      if (strcmp(key, "name") == 0) {
        p = parse_json_string(p, pr->name, sizeof(pr->name));
      } else if (strcmp(key, "pack") == 0) {
        p = parse_json_string(p, pr->pack, sizeof(pr->pack));
      } else if (strcmp(key, "params") == 0 && *p == '{') {
        p++;
        while (*p) {
          p = skip_ws(p);
          if (*p == '}') { p++; break; }
          if (*p == ',') { p++; continue; }
          char pkey[64];
          p = parse_json_string(p, pkey, sizeof(pkey));
          if (!p) break;
          p = skip_ws(p);
          if (*p == ':') p++;
          p = skip_ws(p);
          char *endp = NULL;
          double val = strtod(p, &endp);
          if (endp && endp != p) {
            int id = find_param_id(pkey);
            if (id >= 0 && id < HB_NUM_PARAMS) {
              pr->params[id] = (float)val;
              pr->has_param[id] = 1;
            }
            p = endp;
          } else {
            p = skip_json_value(p);
          }
        }
      } else {
        p = skip_json_value(p);
      }
    }
    count++;
  }

  *out_list = list;
  *out_count = count;
  return 1;
}

static void write_u16_le(FILE *f, uint16_t v) {
  uint8_t b[2] = { (uint8_t)(v & 0xFF), (uint8_t)((v >> 8) & 0xFF) };
  fwrite(b, 1, 2, f);
}
static void write_u32_le(FILE *f, uint32_t v) {
  uint8_t b[4] = {
    (uint8_t)(v & 0xFF), (uint8_t)((v >> 8) & 0xFF),
    (uint8_t)((v >> 16) & 0xFF), (uint8_t)((v >> 24) & 0xFF)
  };
  fwrite(b, 1, 4, f);
}

static int write_wav_stereo16(const char *path, const float *l, const float *r, int frames, int sr) {
  FILE *f = fopen(path, "wb");
  if (!f) return 0;
  uint32_t data_bytes = (uint32_t)frames * 4u;
  fwrite("RIFF", 1, 4, f);
  write_u32_le(f, 36u + data_bytes);
  fwrite("WAVE", 1, 4, f);
  fwrite("fmt ", 1, 4, f);
  write_u32_le(f, 16u);
  write_u16_le(f, 1u);       /* PCM */
  write_u16_le(f, 2u);       /* Stereo */
  write_u32_le(f, (uint32_t)sr);
  write_u32_le(f, (uint32_t)sr * 4u);
  write_u16_le(f, 4u);
  write_u16_le(f, 16u);
  fwrite("data", 1, 4, f);
  write_u32_le(f, data_bytes);

  int16_t blk[512];
  int i = 0;
  while (i < frames) {
    int n = frames - i;
    if (n > 256) n = 256;
    for (int k = 0; k < n; k++) {
      float vl = hb_clampf(l[i + k], -1.f, 1.f);
      float vr = hb_clampf(r[i + k], -1.f, 1.f);
      blk[2 * k]     = (int16_t)lrintf(vl * 32767.f);
      blk[2 * k + 1] = (int16_t)lrintf(vr * 32767.f);
    }
    fwrite(blk, sizeof(int16_t), (size_t)(2 * n), f);
    i += n;
  }
  fclose(f);
  return 1;
}

static void slugify(const char *in, char *out, size_t out_sz) {
  size_t n = 0;
  int prev_dash = 0;
  for (; *in && n + 1 < out_sz; in++) {
    unsigned char c = (unsigned char)*in;
    if (isalnum(c)) {
      out[n++] = (char)tolower(c);
      prev_dash = 0;
    } else if (!prev_dash && n > 0) {
      out[n++] = '-';
      prev_dash = 1;
    }
  }
  while (n > 0 && out[n - 1] == '-') n--;
  out[n] = '\0';
}

static void send_mpe_pb(hb_synth *s, int ch, float st, float range_st) {
  float norm = hb_clampf(st / range_st, -1.f, 1.f);
  int v = (int)lrintf(8192.f + norm * 8191.f);
  if (v < 0) v = 0;
  if (v > 16383) v = 16383;
  uint8_t msg[3] = { (uint8_t)(0xE0 | (ch & 15)), (uint8_t)(v & 0x7F), (uint8_t)((v >> 7) & 0x7F) };
  hb_midi_event(s, msg, 3);
}

static void send_mpe_slide(hb_synth *s, int ch, float val) {
  int v = (int)lrintf(hb_clampf(val, 0.f, 1.f) * 127.f);
  uint8_t msg[3] = { (uint8_t)(0xB0 | (ch & 15)), 74, (uint8_t)v };
  hb_midi_event(s, msg, 3);
}

static void send_mpe_press(hb_synth *s, int ch, float val) {
  int v = (int)lrintf(hb_clampf(val, 0.f, 1.f) * 127.f);
  uint8_t msg[2] = { (uint8_t)(0xD0 | (ch & 15)), (uint8_t)v };
  hb_midi_event(s, msg, 2);
}

static void send_note_on(hb_synth *s, int ch, int key, int vel) {
  uint8_t msg[3] = { (uint8_t)(0x90 | (ch & 15)), (uint8_t)(key & 0x7F), (uint8_t)(vel & 0x7F) };
  hb_midi_event(s, msg, 3);
}

static void send_note_off(hb_synth *s, int ch, int key, int lift_vel) {
  uint8_t msg[3] = { (uint8_t)(0x80 | (ch & 15)), (uint8_t)(key & 0x7F), (uint8_t)(lift_vel & 0x7F) };
  hb_midi_event(s, msg, 3);
}

static int render_preset_wav(const parsed_preset *pr, int idx, const char *wav_path,
                             int use_mpe, float bpm, render_stats *st) {
  hb_synth *s = (hb_synth *)calloc(1, sizeof(hb_synth));
  if (!s) return 0;
  hb_synth_init(s, (float)RENDER_SR);
  for (int i = 0; i < HB_NUM_PARAMS; i++) {
    s->p[i] = pr->params[i];
    s->p_sm[i] = pr->params[i];
  }
  s->p[HB_P_DRUM_PLAY] = 0.f; s->p_sm[HB_P_DRUM_PLAY] = 0.f;
  s->p[HB_P_AUTO_ON]   = 0.f; s->p_sm[HB_P_AUTO_ON]   = 0.f;
  s->p[HB_P_MPE_PROFILE] = use_mpe ? 2.f : 3.f; /* Seaboard 5D or Standard MIDI */
  s->p_sm[HB_P_MPE_PROFILE] = s->p[HB_P_MPE_PROFILE];
  float glide_range = s->p[HB_P_GLIDE_RANGE] > 1.f ? s->p[HB_P_GLIDE_RANGE] : 48.f;

  int is_bass = (s->p[HB_P_OSC1_OCT] < -0.5f || s->p[HB_P_SUB_LEVEL] > 0.45f);
  int is_pad  = (!is_bass && s->p[HB_P_VOICE_MODE] < 0.5f && s->p[HB_P_AMP_ATK] >= 0.12f);

  const int total_frames = (int)(3.6 * RENDER_SR);
  float *buf_l = (float *)calloc((size_t)total_frames, sizeof(float));
  float *buf_r = (float *)calloc((size_t)total_frames, sizeof(float));
  if (!buf_l || !buf_r) { free(s); free(buf_l); free(buf_r); return 0; }

  int n1_on = 0, n1_off = 0, n2_on = 0, n2_off = 0, n3_on = 0, n3_off = 0;
  for (int pos = 0; pos < total_frames; pos += RENDER_BLOCK) {
    int n = total_frames - pos;
    if (n > RENDER_BLOCK) n = RENDER_BLOCK;
    double t = (double)pos / (double)RENDER_SR;

    if (is_bass) {
      /* Expressive Bass 5D MPE Phrase: C2 -> Eb2 glide to F#2 */
      if (!n1_on && t >= 0.02) {
        if (use_mpe) { send_mpe_pb(s, 1, 0.f, glide_range); send_mpe_slide(s, 1, 0.20f); send_mpe_press(s, 1, 0.10f); }
        send_note_on(s, 1, 36, 114);
        n1_on = 1;
      }
      if (n1_on && !n1_off && use_mpe) {
        float u = (float)((t - 0.02) / 1.25);
        send_mpe_press(s, 1, 0.10f + 0.85f * sinf(HB_PI * hb_clampf(u, 0.f, 1.f)));
        send_mpe_slide(s, 1, 0.20f + 0.70f * hb_clampf(u, 0.f, 1.f));
        float vib = (u > 0.45f) ? 0.35f * sinf(HB_TAU * 5.2f * (float)t) : 0.f;
        send_mpe_pb(s, 1, vib, glide_range);
      }
      if (n1_on && !n1_off && t >= 1.27) { send_note_off(s, 1, 36, 92); n1_off = 1; }

      if (!n2_on && t >= 1.35) {
        if (use_mpe) { send_mpe_pb(s, 2, 0.f, glide_range); send_mpe_slide(s, 2, 0.75f); send_mpe_press(s, 2, 0.20f); }
        send_note_on(s, 2, 39, 120);
        n2_on = 1;
      }
      if (n2_on && !n2_off && use_mpe) {
        float u = (float)((t - 1.35) / 1.30);
        float glide_st = (u < 0.35f) ? 0.f : (u < 0.70f ? 3.0f * (u - 0.35f) / 0.35f : 3.0f);
        send_mpe_pb(s, 2, glide_st, glide_range);
        send_mpe_press(s, 2, 0.20f + 0.78f * sinf(HB_PI * hb_clampf(u, 0.f, 1.f)));
        send_mpe_slide(s, 2, 0.75f - 0.50f * hb_clampf(u, 0.f, 1.f));
      }
      if (n2_on && !n2_off && t >= 2.65) { send_note_off(s, 2, 39, 104); n2_off = 1; }
    } else if (is_pad) {
      /* Lush 3-Voice Polyphonic 5D MPE Chord (C4, G4, D5) */
      if (!n1_on && t >= 0.02) {
        if (use_mpe) {
          send_mpe_pb(s, 1, 0.f, glide_range); send_mpe_slide(s, 1, 0.25f); send_mpe_press(s, 1, 0.15f);
          send_mpe_pb(s, 2, 0.f, glide_range); send_mpe_slide(s, 2, 0.40f); send_mpe_press(s, 2, 0.15f);
          send_mpe_pb(s, 3, 0.f, glide_range); send_mpe_slide(s, 3, 0.55f); send_mpe_press(s, 3, 0.15f);
        }
        send_note_on(s, 1, 60, 96);
        send_note_on(s, 2, 67, 92);
        send_note_on(s, 3, 74, 88);
        n1_on = 1;
      }
      if (n1_on && !n1_off && use_mpe) {
        float u = hb_clampf((float)((t - 0.02) / 2.45), 0.f, 1.f);
        float swell = sinf(HB_PI * u);
        send_mpe_press(s, 1, 0.15f + 0.75f * swell);
        send_mpe_press(s, 2, 0.15f + 0.80f * swell);
        send_mpe_press(s, 3, 0.15f + 0.85f * swell);
        send_mpe_slide(s, 1, 0.25f + 0.60f * u);
        send_mpe_slide(s, 2, 0.40f + 0.45f * swell);
        send_mpe_slide(s, 3, 0.55f - 0.35f * u);
        send_mpe_pb(s, 3, 0.18f * sinf(HB_TAU * 4.5f * (float)t) * swell, glide_range);
      }
      if (n1_on && !n1_off && t >= 2.48) {
        send_note_off(s, 1, 60, 72);
        send_note_off(s, 2, 67, 72);
        send_note_off(s, 3, 74, 72);
        n1_off = 1;
      }
    } else {
      /* Expressive 3-Note Melodic 5D MPE Phrase (C4 -> G4 -> Bb4) */
      if (!n1_on && t >= 0.02) {
        if (use_mpe) { send_mpe_pb(s, 1, 0.f, glide_range); send_mpe_slide(s, 1, 0.30f); send_mpe_press(s, 1, 0.20f); }
        send_note_on(s, 1, 60, 108);
        n1_on = 1;
      }
      if (n1_on && !n1_off && use_mpe) {
        float u = hb_clampf((float)((t - 0.02) / 0.88), 0.f, 1.f);
        send_mpe_press(s, 1, 0.20f + 0.70f * sinf(HB_PI * u));
        send_mpe_slide(s, 1, 0.30f + 0.55f * u);
      }
      if (n1_on && !n1_off && t >= 0.90) { send_note_off(s, 1, 60, 84); n1_off = 1; }

      if (!n2_on && t >= 0.98) {
        if (use_mpe) { send_mpe_pb(s, 2, 0.f, glide_range); send_mpe_slide(s, 2, 0.35f); send_mpe_press(s, 2, 0.20f); }
        send_note_on(s, 2, 67, 114);
        n2_on = 1;
      }
      if (n2_on && !n2_off && use_mpe) {
        float u = hb_clampf((float)((t - 0.98) / 0.90), 0.f, 1.f);
        float bend = 2.0f * sinf(HB_PI * u) * (u > 0.2f ? 1.f : 0.f);
        send_mpe_pb(s, 2, bend, glide_range);
        send_mpe_press(s, 2, 0.20f + 0.75f * sinf(HB_PI * u));
        send_mpe_slide(s, 2, 0.35f + 0.55f * u);
      }
      if (n2_on && !n2_off && t >= 1.88) { send_note_off(s, 2, 67, 96); n2_off = 1; }

      if (!n3_on && t >= 1.96) {
        if (use_mpe) { send_mpe_pb(s, 3, 0.f, glide_range); send_mpe_slide(s, 3, 0.70f); send_mpe_press(s, 3, 0.30f); }
        send_note_on(s, 3, 70, 122);
        n3_on = 1;
      }
      if (n3_on && !n3_off && use_mpe) {
        float u = hb_clampf((float)((t - 1.96) / 0.85), 0.f, 1.f);
        send_mpe_press(s, 3, 0.30f + 0.65f * sinf(HB_PI * u));
        send_mpe_pb(s, 3, 0.25f * sinf(HB_TAU * 5.8f * (float)t), glide_range);
      }
      if (n3_on && !n3_off && t >= 2.82) { send_note_off(s, 3, 70, 110); n3_off = 1; }
    }

    double beat = (double)pos * (double)bpm / 60.0 / (double)RENDER_SR;
    hb_synth_process(s, buf_l + pos, buf_r + pos, n, bpm, beat, 1);
  }

  /* Acoustic QA metrics */
  double peak = 0.0, sum_sq = 0.0, mean_l = 0.0, mean_r = 0.0;
  int non_finite = 0, clipped = 0;
  for (int i = 0; i < total_frames; i++) {
    float vl = buf_l[i], vr = buf_r[i];
    if (!isfinite(vl) || !isfinite(vr)) { non_finite++; vl = 0.f; vr = 0.f; }
    double al = fabs((double)vl), ar = fabs((double)vr);
    if (al > peak) peak = al;
    if (ar > peak) peak = ar;
    if (al >= 0.9999 || ar >= 0.9999) clipped++;
    sum_sq += (double)vl * (double)vl + (double)vr * (double)vr;
    mean_l += (double)vl;
    mean_r += (double)vr;
  }
  double rms = sqrt(sum_sq / (2.0 * (double)total_frames));
  mean_l /= (double)total_frames;
  mean_r /= (double)total_frames;
  double dc = fmax(fabs(mean_l), fabs(mean_r));

  int ok = write_wav_stereo16(wav_path, buf_l, buf_r, total_frames, RENDER_SR);
  if (st) {
    st->index = idx;
    snprintf(st->name, sizeof(st->name), "%s", pr->name);
    snprintf(st->pack, sizeof(st->pack), "%s", pr->pack);
    snprintf(st->wav_path, sizeof(st->wav_path), "%s", wav_path);
    st->peak_dbfs = 20.0 * log10(peak + 1e-12);
    st->rms_dbfs  = 20.0 * log10(rms + 1e-12);
    st->dc_offset = dc;
    st->non_finite = non_finite;
    st->clipped_samples = clipped;
    st->frames = total_frames;
  }

  free(buf_l);
  free(buf_r);
  free(s);
  return ok;
}

static void write_json_escaped(FILE *f, const char *s) {
  fputc('"', f);
  for (; *s; s++) {
    if (*s == '"' || *s == '\\') { fputc('\\', f); fputc(*s, f); }
    else fputc(*s, f);
  }
  fputc('"', f);
}

int main(int argc, char **argv) {
  if (argc < 2) {
    fprintf(stderr,
      "Usage:\n"
      "  Single: %s <hb_presets.json> --index <N> --out <file.wav> [--std] [--bpm 140]\n"
      "  Batch:  %s <hb_presets.json> --batch <i1,i2,...> --out-dir <dir> [--manifest <file.json>] [--std] [--bpm 140]\n",
      argv[0], argv[0]);
    return 1;
  }

  const char *json_path = argv[1];
  int single_idx = -1;
  const char *out_wav = NULL;
  const char *batch_str = NULL;
  const char *out_dir = NULL;
  const char *manifest_path = NULL;
  int use_mpe = 1;
  float bpm = 140.f;

  for (int i = 2; i < argc; i++) {
    if (strcmp(argv[i], "--index") == 0 && i + 1 < argc) single_idx = atoi(argv[++i]);
    else if (strcmp(argv[i], "--out") == 0 && i + 1 < argc) out_wav = argv[++i];
    else if (strcmp(argv[i], "--batch") == 0 && i + 1 < argc) batch_str = argv[++i];
    else if (strcmp(argv[i], "--out-dir") == 0 && i + 1 < argc) out_dir = argv[++i];
    else if (strcmp(argv[i], "--manifest") == 0 && i + 1 < argc) manifest_path = argv[++i];
    else if (strcmp(argv[i], "--std") == 0) use_mpe = 0;
    else if (strcmp(argv[i], "--mpe") == 0) use_mpe = 1;
    else if (strcmp(argv[i], "--bpm") == 0 && i + 1 < argc) bpm = (float)atof(argv[++i]);
  }

  size_t json_len = 0;
  char *json = read_entire_file(json_path, &json_len);
  if (!json) { fprintf(stderr, "Failed to read %s\n", json_path); return 1; }

  parsed_preset *presets = NULL;
  int n_presets = 0;
  if (!parse_presets_json(json, &presets, &n_presets) || n_presets <= 0) {
    fprintf(stderr, "Failed to parse presets from %s\n", json_path);
    free(json);
    return 1;
  }
  free(json);

  if (single_idx >= 0 && out_wav) {
    if (single_idx >= n_presets) {
      fprintf(stderr, "Preset index %d out of range (0..%d)\n", single_idx, n_presets - 1);
      free(presets);
      return 1;
    }
    render_stats st;
    if (!render_preset_wav(&presets[single_idx], single_idx, out_wav, use_mpe, bpm, &st)) {
      fprintf(stderr, "Failed to render preset %d -> %s\n", single_idx, out_wav);
      free(presets);
      return 1;
    }
    printf("[%03d] %-28s | Peak: %6.2f dBFS | RMS: %6.2f dBFS | DC: %.5f | NonFin: %d | Clip: %d\n",
           st.index, st.name, st.peak_dbfs, st.rms_dbfs, st.dc_offset, st.non_finite, st.clipped_samples);
    free(presets);
    return 0;
  }

  if (batch_str && out_dir) {
    int indices[512];
    int n_idx = 0;
    const char *p = batch_str;
    while (*p && n_idx < 512) {
      while (*p == ',' || isspace((unsigned char)*p)) p++;
      if (!*p) break;
      char *endp = NULL;
      long v = strtol(p, &endp, 10);
      if (endp == p) break;
      if (v >= 0 && v < n_presets) indices[n_idx++] = (int)v;
      p = endp;
    }

    render_stats *stats = (render_stats *)calloc((size_t)n_idx, sizeof(render_stats));
    for (int i = 0; i < n_idx; i++) {
      int idx = indices[i];
      char slug[128], wav_path[512];
      slugify(presets[idx].name, slug, sizeof(slug));
      snprintf(wav_path, sizeof(wav_path), "%s/%03d_%s.wav", out_dir, idx, slug);
      if (!render_preset_wav(&presets[idx], idx, wav_path, use_mpe, bpm, &stats[i])) {
        fprintf(stderr, "Failed to render preset %d -> %s\n", idx, wav_path);
        free(stats);
        free(presets);
        return 1;
      }
      printf("[%03d] %-28s | %-24s | Peak: %6.2f dBFS | RMS: %6.2f dBFS | DC: %.5f | NonFin: %d | Clip: %d\n",
             stats[i].index, stats[i].name, stats[i].pack,
             stats[i].peak_dbfs, stats[i].rms_dbfs, stats[i].dc_offset,
             stats[i].non_finite, stats[i].clipped_samples);
    }

    if (manifest_path) {
      FILE *mf = fopen(manifest_path, "wb");
      if (mf) {
        fprintf(mf, "{\n  \"sampleRate\": %d,\n  \"mode\": \"%s\",\n  \"bpm\": %.1f,\n  \"totalPresetsInBank\": %d,\n  \"renderedCount\": %d,\n  \"renders\": [\n",
                RENDER_SR, use_mpe ? "5d-mpe" : "standard-midi", bpm, n_presets, n_idx);
        for (int i = 0; i < n_idx; i++) {
          fprintf(mf, "    {\n");
          fprintf(mf, "      \"index\": %d,\n", stats[i].index);
          fprintf(mf, "      \"name\": "); write_json_escaped(mf, stats[i].name); fprintf(mf, ",\n");
          fprintf(mf, "      \"pack\": "); write_json_escaped(mf, stats[i].pack); fprintf(mf, ",\n");
          fprintf(mf, "      \"wav\": "); write_json_escaped(mf, stats[i].wav_path); fprintf(mf, ",\n");
          fprintf(mf, "      \"frames\": %d,\n", stats[i].frames);
          fprintf(mf, "      \"peak_dbfs\": %.3f,\n", stats[i].peak_dbfs);
          fprintf(mf, "      \"rms_dbfs\": %.3f,\n", stats[i].rms_dbfs);
          fprintf(mf, "      \"dc_offset\": %.6f,\n", stats[i].dc_offset);
          fprintf(mf, "      \"non_finite\": %d,\n", stats[i].non_finite);
          fprintf(mf, "      \"clipped_samples\": %d,\n", stats[i].clipped_samples);
          fprintf(mf, "      \"finite_ok\": %s,\n", stats[i].non_finite == 0 ? "true" : "false");
          fprintf(mf, "      \"clip_ok\": %s\n", stats[i].clipped_samples == 0 ? "true" : "false");
          fprintf(mf, "    }%s\n", (i + 1 < n_idx) ? "," : "");
        }
        fprintf(mf, "  ]\n}\n");
        fclose(mf);
      }
    }
    free(stats);
    free(presets);
    return 0;
  }

  fprintf(stderr, "Specify --index/--out or --batch/--out-dir\n");
  free(presets);
  return 1;
}
