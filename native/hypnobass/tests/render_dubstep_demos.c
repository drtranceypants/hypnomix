/*
 * render_dubstep_demos.c — Renders 6 representative 48 kHz 16-bit stereo WAV demos
 * for HypnoBass Dubstep Mode (Standard MIDI + 5D MPE Push 3) & DJ Mode Dubstep Audio FX.
 *
 * Build:
 *   cc -O2 -I native/hypnobass/src native/hypnobass/tests/render_dubstep_demos.c -lm -o /tmp/hb_demos
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include "hb_synth_core.h"

#define DEMO_SR 48000
#define DEMO_BLK 256

static void write_wav(const char *path, const float *l, const float *r, int n) {
  FILE *f = fopen(path, "wb");
  if (!f) { fprintf(stderr, "cannot open %s\n", path); exit(1); }
  uint32_t data_bytes = (uint32_t)n * 4u;
  uint32_t riff_size = 36u + data_bytes;
  uint16_t fmt = 1, ch = 2, align = 4, bits = 16;
  uint32_t fmt_sz = 16, sr = DEMO_SR, br = DEMO_SR * 4u;
  fwrite("RIFF", 1, 4, f); fwrite(&riff_size, 4, 1, f); fwrite("WAVE", 1, 4, f);
  fwrite("fmt ", 1, 4, f); fwrite(&fmt_sz, 4, 1, f); fwrite(&fmt, 2, 1, f);
  fwrite(&ch, 2, 1, f); fwrite(&sr, 4, 1, f); fwrite(&br, 4, 1, f);
  fwrite(&align, 2, 1, f); fwrite(&bits, 2, 1, f);
  fwrite("data", 1, 4, f); fwrite(&data_bytes, 4, 1, f);
  for (int i = 0; i < n; i++) {
    float fl = hb_clampf(l[i], -0.999f, 0.999f);
    float fr = hb_clampf(r[i], -0.999f, 0.999f);
    int16_t s[2] = {(int16_t)(fl * 32767.f), (int16_t)(fr * 32767.f)};
    fwrite(s, 2, 2, f);
  }
  fclose(f);
}

static void render_synth_demo(const char *path, int kind, float bpm, int secs) {
  int N = DEMO_SR * secs;
  float *L = (float *)calloc((size_t)N, sizeof(float));
  float *R = (float *)calloc((size_t)N, sizeof(float));
  hb_synth *s = (hb_synth *)calloc(1, sizeof(hb_synth));
  hb_synth_init(s, (float)DEMO_SR);

  /* Common tight dubstep voice & safe sub foundation */
  s->p[HB_P_VOICE_MODE] = 2.f; /* Legato */
  s->p[HB_P_PORTA_MS] = 32.f;
  s->p[HB_P_SUB_LEVEL] = 0.78f;
  s->p[HB_P_SUB_DIRECT] = 1.f;
  s->p[HB_P_DRUM_PLAY] = 1.f;
  s->p[HB_P_DRUM_LEVEL] = 0.72f;
  s->p[HB_P_SYNTH_LEVEL] = 0.88f;
  s->p[HB_P_SC_DUCK] = 0.72f;

  if (kind == 1) { /* Brostep Growl — Standard non-MPE MIDI with MIDI Auto-Express */
    s->p[HB_P_MPE_PROFILE] = 3.f; /* Standard MIDI */
    s->p[HB_P_MIDI_AUTO] = 1.f;
    s->p[HB_P_DUB_MODE] = 1.f; /* Brostep Growl */
    s->p[HB_P_DUB_MSEG] = 1.f; /* Yoi Scoop */
    s->p[HB_P_OSC1_WT] = 1.f; /* Vocal Formant */
    s->p[HB_P_OSC1_POS] = 0.42f;
    s->p[HB_P_OSC1_WARP_MODE] = 1.f; /* FM Osc2 */
    s->p[HB_P_OSC1_WARP_AMT] = 0.58f;
    s->p[HB_P_OSC2_RATIO] = 4.f;
    s->p[HB_P_FLT_TYPE] = 6.f; /* Formant 5B */
    s->p[HB_P_FLT_CUTOFF] = 680.f;
    s->p[HB_P_FLT_RES] = 0.62f;
    s->p[HB_P_FLT2_TYPE] = 1.f; /* Vowel Talkbox */
    s->p[HB_P_FLT2_CUTOFF] = 1150.f;
    s->p[HB_P_FLT2_RES] = 0.65f;
    s->p[HB_P_DIST_MODE] = 2.f;
    s->p[HB_P_DIST_DRIVE] = 0.52f;
    s->p[HB_P_MB_DIST] = 0.65f;
    s->p[HB_P_YOI_CRUSH] = 0.35f;
    s->p[HB_P_DISPERSER_AMT] = 0.48f;
    s->p[HB_P_OTT_DEPTH] = 0.72f;
    s->p[HB_P_SUB_DRIVE] = 0.35f;
    s->p[HB_P_LFO1_TO_CUTOFF] = 0.72f;
    s->p[HB_P_LFO1_TO_WTPOS] = 0.55f;
    s->p[HB_P_LFO2_DIV] = 1.f; /* 1/2 counter motion */
    s->p[HB_P_LFO2_AMT] = 0.55f;
    s->p[HB_P_DRUM_GENRE] = 1.f; /* 2011 Brostep */
  } else if (kind == 2) { /* Trench Riddim — Push 3 5D MPE + Feel-Locked Rate Switching */
    s->p[HB_P_MPE_PROFILE] = 0.f; /* Push 3 5D */
    s->p[HB_P_DUB_MODE] = 2.f; /* Trench Riddim */
    s->p[HB_P_DUB_FEEL] = 0.f; /* Straight */
    s->p[HB_P_DUB_MSEG] = 2.f; /* Riddim Pluck */
    s->p[HB_P_OSC1_WT] = 4.f; /* Square Four */
    s->p[HB_P_OSC1_POS] = 0.35f;
    s->p[HB_P_OSC1_WARP_MODE] = 8.f; /* Formant Shift */
    s->p[HB_P_OSC1_WARP_AMT] = 0.52f;
    s->p[HB_P_FLT_TYPE] = 5.f; /* Comb- */
    s->p[HB_P_FLT_CUTOFF] = 280.f;
    s->p[HB_P_FLT_RES] = 0.78f;
    s->p[HB_P_FLT_KEYTRACK] = 1.f;
    s->p[HB_P_FLT2_TYPE] = 4.f; /* Comb- Open */
    s->p[HB_P_FLT2_CUTOFF] = 520.f;
    s->p[HB_P_FLT2_RES] = 0.70f;
    s->p[HB_P_DIST_MODE] = 3.f; /* Diode */
    s->p[HB_P_DIST_DRIVE] = 0.58f;
    s->p[HB_P_MB_DIST] = 0.55f;
    s->p[HB_P_RIDDIM_ROOM] = 0.52f;
    s->p[HB_P_HC_MIX] = 0.42f;
    s->p[HB_P_HC_DELAY] = 3.6f;
    s->p[HB_P_OTT_DEPTH] = 0.74f;
    s->p[HB_P_LFO1_TO_CUTOFF] = 0.65f;
    s->p[HB_P_LFO1_TO_AMP] = 0.58f;
    s->p[HB_P_DRUM_GENRE] = 2.f; /* Trench Riddim */
  } else if (kind == 3) { /* Tearout Machine Gun — Ring Mod + Bode Shift + Multiband Wavefold */
    s->p[HB_P_MPE_PROFILE] = 0.f;
    s->p[HB_P_DUB_MODE] = 3.f; /* Tearout Gun */
    s->p[HB_P_DUB_MSEG] = 3.f; /* Tearout Gun */
    s->p[HB_P_OSC1_WT] = 2.f; /* Metal Cluster */
    s->p[HB_P_OSC1_POS] = 0.68f;
    s->p[HB_P_OSC1_WARP_MODE] = 7.f; /* Ring Mod */
    s->p[HB_P_OSC1_WARP_AMT] = 0.68f;
    s->p[HB_P_OSC2_RATIO] = 3.41f;
    s->p[HB_P_PITCH_ENV_AMT] = 24.f;
    s->p[HB_P_PITCH_ENV_DEC] = 0.045f;
    s->p[HB_P_FLT_TYPE] = 2.f; /* Scream LP */
    s->p[HB_P_FLT_CUTOFF] = 1250.f;
    s->p[HB_P_FLT_RES] = 0.64f;
    s->p[HB_P_FLT_DRIVE] = 0.65f;
    s->p[HB_P_FLT2_TYPE] = 2.f; /* Peak Growl */
    s->p[HB_P_FLT2_CUTOFF] = 1400.f;
    s->p[HB_P_FLT2_RES] = 0.72f;
    s->p[HB_P_DIST_MODE] = 4.f; /* Sine Fold */
    s->p[HB_P_DIST_DRIVE] = 0.72f;
    s->p[HB_P_MB_DIST] = 0.78f;
    s->p[HB_P_DISPERSER_AMT] = 0.68f;
    s->p[HB_P_FREQ_SHIFT] = 42.f;
    s->p[HB_P_RIDDIM_ROOM] = 0.45f;
    s->p[HB_P_OTT_DEPTH] = 0.84f;
    s->p[HB_P_SUB_DRIVE] = 0.45f;
    s->p[HB_P_DRUM_GENRE] = 3.f; /* Tearout War */
  } else { /* Colour Bass — Tuned Min9 Chord Resonator + Double Bounce */
    s->p[HB_P_MPE_PROFILE] = 3.f;
    s->p[HB_P_MIDI_AUTO] = 1.f;
    s->p[HB_P_DUB_MODE] = 4.f; /* Colour Bass */
    s->p[HB_P_DUB_MSEG] = 5.f; /* Double Bounce */
    s->p[HB_P_OSC1_WT] = 9.f; /* Glass FM */
    s->p[HB_P_OSC1_POS] = 0.55f;
    s->p[HB_P_OSC1_UNISON] = 5.f;
    s->p[HB_P_OSC1_DETUNE] = 0.22f;
    s->p[HB_P_FLT_TYPE] = 6.f; /* Formant */
    s->p[HB_P_FLT_CUTOFF] = 850.f;
    s->p[HB_P_FLT_RES] = 0.50f;
    s->p[HB_P_DIST_MODE] = 2.f;
    s->p[HB_P_DIST_DRIVE] = 0.44f;
    s->p[HB_P_MB_DIST] = 0.40f;
    s->p[HB_P_DISPERSER_AMT] = 0.55f;
    s->p[HB_P_COLOUR_WET] = 0.72f;
    s->p[HB_P_COLOUR_CHORD] = 0.f; /* Min9 */
    s->p[HB_P_COLOUR_FOLLOW] = 1.f;
    s->p[HB_P_OTT_DEPTH] = 0.74f;
    s->p[HB_P_DIM_MIX] = 0.48f;
    s->p[HB_P_DRUM_GENRE] = 4.f; /* Colour Bass */
  }
  memcpy(s->p_sm, s->p, sizeof s->p);

  /* Expressive 4-bar bassline pattern with Push 3 live Macro 5/6 sweeps */
  static const int notes[4] = {41, 41, 44, 39}; /* F2, F2, Ab2, Eb2 */
  int last_seg = -1;
  for (int pos = 0; pos < N; pos += DEMO_BLK) {
    int blk = (N - pos) < DEMO_BLK ? (N - pos) : DEMO_BLK;
    double beat = (double)pos * (double)bpm / 60.0 / (double)DEMO_SR;
    int seg = ((int)floor(beat / 2.0)) & 3;
    if (seg != last_seg) {
      if (last_seg >= 0) {
        uint8_t off[3] = {0x81, (uint8_t)notes[last_seg], 64};
        hb_midi_event(s, off, 3);
      }
      uint8_t on[3] = {(uint8_t)(kind == 1 || kind == 4 ? 0x90 : 0x91), (uint8_t)notes[seg], 120};
      hb_midi_event(s, on, 3);
      last_seg = seg;
    }
    /* Simulate live Push 3 Macro 5 (Wobble Rate) & Macro 6 (Vowel) twists */
    s->p[HB_P_MACRO5] = (beat < 3.0) ? 0.42f : ((beat < 5.0) ? 0.58f : ((beat < 7.0) ? 0.74f : 0.48f));
    s->p[HB_P_MACRO6] = 0.35f + 0.45f * (0.5f + 0.5f * sinf((float)beat * 0.9f));
    if (kind == 2 || kind == 3) {
      /* Push 3 5D MPE Slide & Press gestures */
      uint8_t sl[3] = {0xB1, 74, (uint8_t)(40 + 75 * (0.5f + 0.5f * sinf((float)beat * 1.4f)))};
      uint8_t pr[2] = {0xD1, (uint8_t)(55 + 65 * (0.5f + 0.5f * cosf((float)beat * 1.1f)))};
      hb_midi_event(s, sl, 3);
      hb_midi_event(s, pr, 2);
    }
    hb_synth_process(s, L + pos, R + pos, blk, bpm, beat, 1);
  }
  write_wav(path, L, R, N);
  free(s); free(L); free(R);
}

static void render_dj_audio_demo(const char *path, int style_a, int style_b, float bpm, int secs) {
  int N = DEMO_SR * secs;
  float *inL = (float *)calloc((size_t)N, sizeof(float));
  float *inR = (float *)calloc((size_t)N, sizeof(float));
  float *oL  = (float *)calloc((size_t)N, sizeof(float));
  float *oR  = (float *)calloc((size_t)N, sizeof(float));
  /* First render a clean chord + drum audio track source using HypnoBass clean mode */
  hb_synth *src = (hb_synth *)calloc(1, sizeof(hb_synth));
  hb_synth_init(src, (float)DEMO_SR);
  src->p[HB_P_OSC1_WT] = 8.f; /* Supersaw */
  src->p[HB_P_OSC1_OCT] = 0.f;
  src->p[HB_P_OSC1_UNISON] = 5.f;
  src->p[HB_P_OSC1_DETUNE] = 0.25f;
  src->p[HB_P_FLT_TYPE] = 0.f;
  src->p[HB_P_FLT_CUTOFF] = 6500.f;
  src->p[HB_P_LFO1_TO_CUTOFF] = 0.f;
  src->p[HB_P_DIST_DRIVE] = 0.15f;
  src->p[HB_P_DISPERSER_AMT] = 0.f;
  src->p[HB_P_OTT_DEPTH] = 0.25f;
  src->p[HB_P_DRUM_PLAY] = 1.f;
  src->p[HB_P_DRUM_GENRE] = 1.f;
  src->p[HB_P_DRUM_LEVEL] = 0.65f;
  src->p[HB_P_SYNTH_LEVEL] = 0.72f;
  memcpy(src->p_sm, src->p, sizeof src->p);
  hb_note_on(src, 0, 41, 0.85f, 1);
  hb_note_on(src, 0, 48, 0.80f, 2);
  hb_note_on(src, 0, 56, 0.75f, 3);
  for (int pos = 0; pos < N; pos += DEMO_BLK) {
    int blk = (N - pos) < DEMO_BLK ? (N - pos) : DEMO_BLK;
    double beat = (double)pos * (double)bpm / 60.0 / (double)DEMO_SR;
    hb_synth_process(src, inL + pos, inR + pos, blk, bpm, beat, 1);
  }
  free(src);

  /* Now run the audio track through The Hypnotizer DJ Mode Dubstep FX! */
  hx_hypnotizer *dj = (hx_hypnotizer *)calloc(1, sizeof(hx_hypnotizer));
  hx_hypnotizer_init(dj, (float)DEMO_SR);
  dj->p[HX_P_K4_MODE] = 1.f; /* Dubstep */
  dj->p[HX_P_K4_AMOUNT] = 0.88f;
  dj->p[HX_P_DUB_DIV] = 3.f; /* 1/8 */
  dj->p[HX_P_DUB_SUB] = 0.62f;
  dj->p[HX_P_DUB_GRIT] = 0.62f;
  dj->p[HX_P_DUB_RES] = 0.72f;
  dj->p[HX_P_DUB_DISP] = 0.55f;
  dj->p[HX_P_DUB_OTT] = 0.75f;
  dj->p[HX_P_DUB_METAL] = (style_a == 2 || style_b == 3) ? 0.52f : 0.25f;
  dj->p[HX_P_DUB_CRUSH] = (style_a == 1) ? 0.35f : 0.15f;
  dj->p[HX_P_DUB_TARGET] = 0.f; /* Full mix */
  for (int pos = 0; pos < N; pos += DEMO_BLK) {
    int blk = (N - pos) < DEMO_BLK ? (N - pos) : DEMO_BLK;
    double beat = (double)pos * (double)bpm / 60.0 / (double)DEMO_SR;
    /* First 2 beats DRY, next 3 beats style_a, remaining beats style_b */
    if (beat < 2.0) {
      dj->p[HX_P_DUB_MIX] = 0.f;
    } else if (beat < 5.5) {
      dj->p[HX_P_DUB_MIX] = 0.92f;
      dj->p[HX_P_DUB_STYLE] = (float)style_a;
      dj->p[HX_P_DUB_SHAPE] = (style_a == 1) ? 2.f : 3.f;
    } else {
      dj->p[HX_P_DUB_MIX] = 0.95f;
      dj->p[HX_P_DUB_STYLE] = (float)style_b;
      dj->p[HX_P_DUB_SHAPE] = (style_b == 3) ? 4.f : 1.f;
      dj->p[HX_P_DUB_DIV] = 4.f; /* 1/16 escalation */
    }
    hx_hypnotizer_process(dj, inL + pos, inR + pos, oL + pos, oR + pos, blk, bpm, beat, 1);
  }
  write_wav(path, oL, oR, N);
  free(dj); free(inL); free(inR); free(oL); free(oR);
}

int main(void) {
  render_synth_demo("scratch/hypnobass-dubstep-qa/01_brostep_growl_midi.wav", 1, 140.f, 4);
  render_synth_demo("scratch/hypnobass-dubstep-qa/02_trench_riddim_push3.wav", 2, 142.f, 4);
  render_synth_demo("scratch/hypnobass-dubstep-qa/03_tearout_gun_mpe.wav", 3, 150.f, 4);
  render_synth_demo("scratch/hypnobass-dubstep-qa/04_colour_bass_chord.wav", 4, 145.f, 4);
  render_dj_audio_demo("scratch/hypnobass-dubstep-qa/05_dj_mode_vowel_yoi_audio.wav", 1, 5, 140.f, 4);
  render_dj_audio_demo("scratch/hypnobass-dubstep-qa/06_dj_mode_riddim_tearout_audio.wav", 2, 3, 142.f, 4);
  printf("Rendered 6 Dubstep Mode & DJ Mode WAV demos.\n");
  return 0;
}
