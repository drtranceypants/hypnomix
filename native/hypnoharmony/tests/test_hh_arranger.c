/*
 * HypnoHarmony — Arranger tests: voice leading (shared notes, smallest steps, no collisions)
 * and Harmony Hold (frozen harmony notes in Scale mode, latched keys in Vocoder MIDI).
 * cc -O3 -Wall -Wextra -Werror -I src tests/test_hh_arranger.c -o /tmp/hh_arr -lm && /tmp/hh_arr
 */
#include <stdio.h>
#include <stdlib.h>
#include "hh_core.h"
#include "hh_test_measure.h"

static int fails = 0;
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL: " __VA_ARGS__); printf("\n"); fails++; } } while (0)

#define SR 48000.0f
#define BLK 256

/* Sung note with 60 ms of silence before it (so each note is a fresh syllable) */
static void sing(hh_dsp *d, float midi, float secs, float *ol, float *orr, double *ph) {
  int n = (int)(secs * SR);
  float in[BLK], l[BLK], r[BLK];
  int gap = (int)(0.06f * SR);
  double f = 440.0 * pow(2.0, (midi - 69.0) / 12.0);
  for (int i = 0; i < n; i += BLK) {
    int m = (n - i) < BLK ? (n - i) : BLK;
    for (int k = 0; k < m; k++) {
      int idx = i + k;
      float s = 0.0f;
      if (idx >= gap) {
        for (int h = 1; h <= 8; h++) s += (float)(sin(*ph * h) / (h * 1.3));
        s *= 0.25f;
        *ph += 2.0 * M_PI * f / SR;
      }
      in[k] = s;
    }
    hh_process_block(d, in, in, NULL, NULL, l, r, (uint32_t)m);
    if (ol) for (int k = 0; k < m; k++) { ol[i + k] = l[k]; orr[i + k] = r[k]; }
  }
}

static void quiet_setup(hh_dsp *d, int mode) {
  hh_init(d, SR);
  hh_apply_preset(d->p, 0);
  d->p[HH_P_MODE] = (float)mode;
  d->p[HH_P_KEY] = 0; d->p[HH_P_SCALE] = HH_SCALE_MAJOR;
  d->p[HH_P_HUMANIZE] = 0; d->p[HH_P_PITCH_DRIFT] = 0; d->p[HH_P_VIB_DEPTH] = 0;
  d->p[HH_P_TIME_SPREAD] = 0; d->p[HH_P_CHOIR_UNISON] = 0;
  d->p[HH_P_REVERB_MIX] = 0; d->p[HH_P_DELAY_MIX] = 0;
  for (int v = 0; v < 4; v++) d->p[HH_VOICE_PARAM_BASE(v)] = 0.0f;
}

/* Returns total semitone motion; counts collisions and non-chord / wrong-side notes */
static int run_progression(hh_dsp *d, float vl, int *collisions, int *bad_notes) {
  quiet_setup(d, HH_MODE_MIDI_CHORD);
  d->p[HH_P_VOICE_LEADING] = vl;
  int ints[3] = {HH_INT_HIGH_3RD, HH_INT_LOW_3RD, HH_INT_CHORD_HIGH};
  for (int v = 0; v < 3; v++) { d->p[HH_VOICE_PARAM_BASE(v)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(v) + 1] = (float)ints[v]; }
  /* I - vi - IV - V in C; the lead walks through chord and passing notes */
  int chords[4][3] = {{48, 52, 55}, {45, 48, 52}, {41, 45, 48}, {43, 47, 50}};
  uint16_t cm[4] = {0x091, 0x211, 0x221, 0x884}; /* C E G | A C E | F A C | G B D */
  int mel[4][3] = {{64, 65, 67}, {69, 67, 64}, {65, 69, 72}, {71, 67, 62}};
  double ph = 0.0;
  int prev[3] = {-1, -1, -1}, motion = 0;
  *collisions = 0; *bad_notes = 0;
  for (int c = 0; c < 4; c++) {
    for (int k = 0; k < 3; k++) hh_note_on(d, chords[c][k], 0.8f);
    for (int n = 0; n < 3; n++) {
      sing(d, (float)mel[c][n], 0.45f, NULL, NULL, &ph);
      int lead = mel[c][n];
      for (int v = 0; v < 3; v++) {
        int a = d->vl_abs[v];
        if (prev[v] >= 0) motion += abs(a - prev[v]);
        prev[v] = a;
        if (!(cm[c] & (1u << (a % 12)))) (*bad_notes)++;
        if (v != 1 && a - lead < 3) (*bad_notes)++;   /* upper voices stay at least a minor 3rd above */
        if (v == 1 && lead - a < 3) (*bad_notes)++;   /* the low voice stays at least a minor 3rd below */
        for (int u = 0; u < v; u++) if (d->vl_abs[u] == a) (*collisions)++;
      }
    }
    for (int k = 0; k < 3; k++) hh_note_off(d, chords[c][k]);
  }
  return motion;
}

int main(void) {
  hh_dsp *d = (hh_dsp *)calloc(1, sizeof(hh_dsp));

  /* 1. Voice leading */
  int col0, bad0, col8, bad8;
  int m0 = run_progression(d, 0.0f, &col0, &bad0);
  int m8 = run_progression(d, 0.8f, &col8, &bad8);
  int col6, bad6;
  int m6 = run_progression(d, 0.6f, &col6, &bad6);
  printf("Voice leading I-vi-IV-V, 3 voices x 12 lead notes: motion VL0=%d st, VL0.6=%d st, VL0.8=%d st; "
         "collisions %d/%d/%d; off-chord or wrong-side notes %d/%d/%d\n",
         m0, m6, m8, col0, col6, col8, bad0, bad6, bad8);
  CHECK(m6 < m0, "voice leading 0.6 should move less than 0 (%d vs %d)", m6, m0);
  CHECK(m8 <= m6, "voice leading 0.8 should move no more than 0.6 (%d vs %d)", m8, m6);
  CHECK(col6 == 0 && col8 == 0, "voices collided with voice leading on (%d, %d)", col6, col8);
  CHECK(bad6 == 0 && bad8 == 0, "voice leading produced off-chord or wrong-side notes (%d, %d)", bad6, bad8);

  /* 2. Harmony Hold in Scale mode: +3rd over C4 = E4, then hold while the lead sings G4 and F4 */
  quiet_setup(d, HH_MODE_SCALE_SMART);
  d->p[HH_P_LEAD_LEVEL] = 0.0f;
  d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
  d->p[HH_VOICE_PARAM_BASE(0) + 3] = 0.0f;
  double ph = 0.0;
  int n = (int)(0.6f * SR);
  float *ol = (float *)calloc((size_t)n, sizeof(float)), *orr = (float *)calloc((size_t)n, sizeof(float));
  sing(d, 60.0f, 0.6f, ol, orr, &ph);
  double f_before = hhm_f0(ol + n / 2, n / 2, SR, 150, 700);
  d->p[HH_P_HOLD] = 1.0f;
  float notes[2] = {67.0f, 65.0f};
  for (int k = 0; k < 2; k++) {
    sing(d, notes[k], 0.6f, ol, orr, &ph);
    double f = hhm_f0(ol + n / 2, n / 2, SR, 150, 700);
    printf("Harmony Hold: lead %s, held harmony %.2f Hz (want 329.63, err %+.2f c; before hold %.2f Hz)\n",
           k == 0 ? "G4" : "F4", f, hhm_cents(f, 329.63), f_before);
    CHECK(fabs(hhm_cents(f, 329.63)) < 12.0, "held harmony drifted %.1f c", hhm_cents(f, 329.63));
  }
  d->p[HH_P_HOLD] = 0.0f;
  sing(d, 67.0f, 0.6f, ol, orr, &ph);
  double f_rel = hhm_f0(ol + n / 2, n / 2, SR, 150, 900);
  printf("Hold released: lead G4 -> harmony %.2f Hz (want B4 493.88, err %+.2f c)\n", f_rel, hhm_cents(f_rel, 493.88));
  CHECK(fabs(hhm_cents(f_rel, 493.88)) < 12.0, "after release harmony should follow again");

  /* 2b. Hold already on when the song opens (or after a host reset): the first note sung is held */
  quiet_setup(d, HH_MODE_SCALE_SMART);
  d->p[HH_P_LEAD_LEVEL] = 0.0f;
  d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
  d->p[HH_VOICE_PARAM_BASE(0) + 3] = 0.0f;
  d->p[HH_P_HOLD] = 1.0f;
  sing(d, 60.0f, 0.6f, ol, orr, &ph);
  sing(d, 67.0f, 0.6f, ol, orr, &ph);
  double f_rh = hhm_f0(ol + n / 2, n / 2, SR, 150, 900);
  printf("Hold on at song load: lead C4 then G4 -> harmony %.2f Hz (want held E4 329.63, err %+.2f c)\n", f_rh, hhm_cents(f_rh, 329.63));
  CHECK(fabs(hhm_cents(f_rh, 329.63)) < 12.0, "Hold switched on before the first note must still hold it");

  /* 2c. Changing Key/Scale while a note is held re-runs the voice-leading pick (MIDI chord G major, singer on D4) */
  quiet_setup(d, HH_MODE_MIDI_CHORD);
  d->p[HH_P_LEAD_LEVEL] = 0.0f;
  d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
  d->p[HH_VOICE_PARAM_BASE(0) + 3] = 0.0f;
  d->p[HH_P_KEY] = 7; d->p[HH_P_SCALE] = HH_SCALE_MAJOR;
  hh_note_on(d, 43, 0.8f); hh_note_on(d, 47, 0.8f); hh_note_on(d, 50, 0.8f);
  sing(d, 62.0f, 0.6f, ol, orr, &ph);
  int key_before = d->vl_key[0];
  d->p[HH_P_SCALE] = HH_SCALE_MINOR;
  sing(d, 62.0f, 0.3f, ol, orr, &ph);
  printf("Key change on a held note: pick context %d -> %d (harmony on MIDI note %d)\n", key_before, d->vl_key[0], d->vl_abs[0]);
  CHECK(key_before >= 0 && d->vl_key[0] != key_before, "a Key or Scale change must re-pick the harmony note");

  /* 3. Harmony Hold latches keys in Vocoder MIDI */
  quiet_setup(d, HH_MODE_VOCODER_MIDI);
  d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f;
  d->p[HH_P_HOLD] = 1.0f;
  sing(d, 60.0f, 0.05f, NULL, NULL, &ph);
  hh_note_on(d, 64, 0.9f);
  hh_note_off(d, 64);
  int latched = d->midi_slots[0].active;
  d->p[HH_P_HOLD] = 0.0f;
  sing(d, 60.0f, 0.05f, NULL, NULL, &ph);
  printf("Vocoder hold: key latched=%d, released after hold off=%d\n", latched, !d->midi_slots[0].active);
  CHECK(latched == 1, "Hold should latch the released key");
  CHECK(d->midi_slots[0].active == 0, "Turning Hold off should release keys not physically held");

  /* 4. Vibrato decorrelation: lead sings C4 with 6 Hz +/-45 c vibrato, then jumps straight to G4 */
  double sd_out[2], jump_err[2], sd_in = 0.0;
  for (int pass = 0; pass < 2; pass++) {
    float hum = pass ? 1.0f : 0.0f;
    quiet_setup(d, HH_MODE_SCALE_SMART);
    d->p[HH_P_LEAD_LEVEL] = 0.0f;
    d->p[HH_P_HUMANIZE] = hum;
    d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
    d->p[HH_VOICE_PARAM_BASE(0) + 3] = 0.0f; d->p[HH_VOICE_PARAM_BASE(0) + 5] = 0.0f;
    d->p[HH_VOICE_PARAM_BASE(0) + 6] = 1.0f;
    int N = (int)(2.0f * SR);
    float *in = (float *)calloc((size_t)N, sizeof(float));
    float *lo = (float *)calloc((size_t)N, sizeof(float)), *ro = (float *)calloc((size_t)N, sizeof(float));
    double phs = 0.0;
    for (int i = 0; i < N; i++) {
      double t = i / (double)SR;
      double midi = (i < N / 2) ? 60.0 + 0.45 * sin(2.0 * M_PI * 6.0 * t) : 67.0;
      double f = 440.0 * pow(2.0, (midi - 69.0) / 12.0);
      float x = 0.0f;
      for (int h = 1; h <= 8; h++) x += (float)(sin(phs * h) / (h * 1.3));
      in[i] = 0.25f * x;
      phs += 2.0 * M_PI * f / SR;
    }
    for (int i = 0; i < N; i += BLK) hh_process_block(d, in + i, in + i, NULL, NULL, lo + i, ro + i, BLK);
    /* pitch spread over 0.4-0.95 s, 20 ms frames every 5 ms */
    double s1 = 0, s2 = 0, i1 = 0, i2 = 0; int cnt = 0;
    for (int st = (int)(0.4f * SR); st + 960 < (int)(0.95f * SR); st += 240) {
      double fo = hhm_f0(lo + st, 960, SR, 200, 500);
      double fi = hhm_f0(in + st, 960, SR, 200, 500);
      double co = hhm_cents(fo, 329.63), ci = hhm_cents(fi, 261.63);
      s1 += co; s2 += co * co; i1 += ci; i2 += ci * ci; cnt++;
    }
    sd_out[pass] = sqrt(s2 / cnt - (s1 / cnt) * (s1 / cnt));
    sd_in = sqrt(i2 / cnt - (i1 / cnt) * (i1 / cnt));
    /* measure from when this voice's (humanised, phrase-drawn) entry delay lets the jump through */
    int extra = (int)(d->phrase_dly_ms[0] * 0.001f * SR);
    if (extra < 0) extra = 0;
    double fj = hhm_f0(lo + N / 2 + (int)(0.08f * SR) + extra, 1440, SR, 300, 700);
    jump_err[pass] = hhm_cents(fj, 493.88);
    free(in); free(lo); free(ro);
  }
  printf("Vibrato decorrelation: lead vibrato %.1f c rms; harmony copies %.1f c (Humanize 0) -> %.1f c (Humanize 100%%); "
         "80-110 ms after a C4->G4 jump harmony is %+.1f c / %+.1f c off B4\n",
         sd_in, sd_out[0], sd_out[1], jump_err[0], jump_err[1]);
  CHECK(sd_out[1] < 0.75 * sd_out[0], "harmony should keep well under the lead's vibrato at full Humanize");
  CHECK(fabs(jump_err[1]) < fabs(jump_err[0]) + 10.0, "decorrelation must not leave the harmony sour after a note change");

  /* 6. Glide: the lead slides E4 -> C4 over 300 ms; the harmony should re-pick its note once it lands,
        not step through every semitone (the pitch-correction staircase) */
  {
    quiet_setup(d, HH_MODE_SCALE_SMART);
    d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
    int N = (int)(1.2f * SR), changes = 0, last = -1;
    float in[BLK], l[BLK], r[BLK];
    double phs = 0.0;
    for (int i = 0; i < N; i += BLK) {
      for (int k = 0; k < BLK; k++) {
        double t = (i + k) / (double)SR;
        double m = t < 0.4 ? 64.0 : (t < 0.7 ? 64.0 - 4.0 * (t - 0.4) / 0.3 : 60.0);
        double f = 440.0 * pow(2.0, (m - 69.0) / 12.0);
        float x = 0.0f;
        for (int h = 1; h <= 8; h++) x += (float)(sin(phs * h) / (h * 1.3));
        in[k] = 0.25f * x;
        phs += 2.0 * M_PI * f / SR;
      }
      hh_process_block(d, in, in, NULL, NULL, l, r, BLK);
      if (i > (int)(0.2f * SR)) { if (last >= 0 && d->hyst_sung_int != last) changes++; last = d->hyst_sung_int; }
    }
    printf("Glide E4->C4 in 300 ms: harmony re-picked its note %d time(s), final lead note %d\n", changes, last);
    CHECK(changes <= 2, "harmony stepped through the glide (%d re-picks)", changes);
    CHECK(last == 60, "harmony should settle on the landed note");
  }

  /* 6b. Same glide with an octave-up double: it must follow the singer exactly the whole way
         (only real harmony voices hold their note while the singer slides) */
  {
    quiet_setup(d, HH_MODE_SCALE_SMART);
    d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_OCT_UP;
    int N = (int)(1.2f * SR);
    float in[BLK], l[BLK], r[BLK];
    double phs = 0.0, worst = 0.0;
    for (int i = 0; i < N; i += BLK) {
      for (int k = 0; k < BLK; k++) {
        double t = (i + k) / (double)SR;
        double m = t < 0.4 ? 64.0 : (t < 0.7 ? 64.0 - 4.0 * (t - 0.4) / 0.3 : 60.0);
        double f = 440.0 * pow(2.0, (m - 69.0) / 12.0);
        float x = 0.0f;
        for (int h = 1; h <= 8; h++) x += (float)(sin(phs * h) / (h * 1.3));
        in[k] = 0.25f * x;
        phs += 2.0 * M_PI * f / SR;
      }
      hh_process_block(d, in, in, NULL, NULL, l, r, BLK);
      double t = (double)i / SR;
      if (t > 0.42 && t < 0.68 && d->tel.voice_active[0] && d->pt.midi_note > 24.0f) {
        double off = fabs((d->tel.voice_midi[0] - d->pt.midi_note) - 12.0);
        if (off > worst) worst = off;
      }
    }
    printf("Glide with an octave double: octave stays within %.2f semitones of exact during the slide\n", worst);
    CHECK(worst < 0.05, "octave double must follow the singer exactly during a slide (off by %.2f st)", worst);
  }

  /* 6c. Wide vibrato (+/-0.8 st, 5.5 Hz) whose first steady pitch lands near a low point: the note must be read as E4,
        not Eb4, so a 3rd above in C major is G4 for the whole note */
  {
    quiet_setup(d, HH_MODE_SCALE_SMART);
    d->p[HH_P_LEAD_LEVEL] = 0.0f;
    d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
    d->p[HH_VOICE_PARAM_BASE(0) + 3] = 0.0f;
    int nv = (int)(2.0f * SR);
    float *vin = (float *)calloc((size_t)nv, sizeof(float)), *vl = (float *)calloc((size_t)nv, sizeof(float)),
          *vr = (float *)calloc((size_t)nv, sizeof(float));
    double vph = 0.0;
    for (int i = 0; i < nv; i++) {
      double m = 64.0 + 0.8 * sin(2.0 * M_PI * 5.5 * i / SR);   /* voice settles near a low point */
      vph += 2.0 * M_PI * 440.0 * pow(2.0, (m - 69.0) / 12.0) / SR;
      float x = 0.0f; for (int h = 1; h <= 8; h++) x += (float)(sin(vph * h) / (h * 1.3));
      vin[i] = 0.25f * x;
    }
    for (int i = 0; i < nv; i += BLK) hh_process_block(d, vin + i, vin + i, NULL, NULL, vl + i, vr + i, BLK);
    /* average interval over the second half (whole vibrato cycles: 5.5 cycles in 1 s) */
    double sum = 0.0; int k = 0;
    for (int st = (int)(1.0f * SR); st + 960 <= nv; st += 240) {
      double fh = hhm_f0(vl + st, 960, SR, 200, 900), fl = hhm_f0(vin + st, 960, SR, 200, 900);
      if (fh > 0.0 && fl > 0.0) { sum += 1200.0 * log2(fh / fl); k++; }
    }
    double iv = k ? sum / k : 0.0;
    printf("Wide vibrato read at a low point: harmony sits %.0f c above the singer (want 300, a minor 3rd: E4 -> G4); sung note read as %d\n", iv, d->hyst_sung_int);
    CHECK(fabs(iv - 300.0) < 40.0 && d->hyst_sung_int == 64, "wide vibrato must not lock the harmony to the wrong note");
    free(vin); free(vl); free(vr);
  }

  /* 6d. A phrase that scoops up a semitone into E4: the harmony must never sound on the singer's
        own note (unison) while it waits; it comes in on G4 (a 3rd above) once the singer lands */
  {
    quiet_setup(d, HH_MODE_SCALE_SMART);
    d->p[HH_P_LEAD_LEVEL] = 0.0f;
    d->p[HH_VOICE_PARAM_BASE(0)] = 1.0f; d->p[HH_VOICE_PARAM_BASE(0) + 1] = HH_INT_HIGH_3RD;
    d->p[HH_VOICE_PARAM_BASE(0) + 3] = 0.0f;
    int nv = (int)(0.8f * SR), on = (int)(0.3f * SR);
    float *vin = (float *)calloc((size_t)nv, sizeof(float)), *vl = (float *)calloc((size_t)nv, sizeof(float)),
          *vr = (float *)calloc((size_t)nv, sizeof(float));
    double vph = 0.0;
    for (int i = on; i < nv; i++) {
      double t = (i - on) / SR, m = t < 0.08 ? 64.0 - (1.0 - t / 0.08) : 64.0;
      vph += 2.0 * M_PI * 440.0 * pow(2.0, (m - 69.0) / 12.0) / SR;
      float x = 0.0f; for (int h = 1; h <= 8; h++) x += (float)(sin(vph * h) / (h * 1.3));
      vin[i] = 0.25f * x;
    }
    for (int i = 0; i < nv; i += BLK) hh_process_block(d, vin + i, vin + i, NULL, NULL, vl + i, vr + i, BLK);
    double worst_unison = 1e9, settled = 0.0, first_in = 1e9; int loud = 0;
    for (int st = on; st + 960 <= nv; st += 480) {
      double e = 0.0; for (int q = 0; q < 960; q++) e += vl[st + q] * vl[st + q];
      if (sqrt(e / 960) < 0.02) continue;
      loud++;
      double fh = hhm_f0(vl + st, 960, SR, 200, 900);
      double c = fh > 0.0 ? fabs(hhm_cents(fh, 329.63)) : 1e9;   /* distance from the singer's E4 */
      if (c < worst_unison) worst_unison = c;
      if (first_in > 1e8 && fh > 0.0) first_in = hhm_cents(fh, 392.00);
      if (st >= on + (int)(0.3f * SR)) settled = hhm_cents(fh, 392.00);
    }
    printf("Scooped phrase start: harmony never closer than %.0f c to the singer's note; comes in %+.1f c and settles %+.1f c from G4\n", worst_unison, first_in, settled);
    CHECK(fabs(first_in) < 30.0, "harmony must come in on its note, not slide in from the last phrase's interval (%+.0f c)", first_in);
    CHECK(loud > 0 && worst_unison > 150.0, "harmony must not sit on the singer's own note at a scooped phrase start");
    CHECK(fabs(settled) < 15.0, "harmony must settle a 3rd above after the scoop");
    free(vin); free(vl); free(vr);
  }

  /* 5. Chord detection in a minor key: a loud Bb bass (its 5th harmonic is D natural) under a Bbm
        guitar must stay minor; a thirdless Eb5 must read as Ebm (in key); a real F major V chord
        (A natural clearly played) must still read as major. */
  {
    struct { const char *name; int bass; int notes[4]; int nn; int want_root, want_q; } cs[3] = {
      {"Bbm over loud Bb bass", 34, {58, 61, 65, 68}, 4, 10, 1},
      {"Eb5 (no 3rd)",          39, {63, 70, 75, 0}, 3, 3, 1},
      {"F major V in Bb minor", 41, {65, 69, 72, 0}, 3, 5, 0},
    };
    for (int c = 0; c < 3; c++) {
      hh_chord_detector *cd = &d->cd;
      hh_cd_init(cd, SR);
      static const float minp[12] = {1.0f,0.1f,0.6f,0.85f,0.1f,0.65f,0.1f,0.9f,0.65f,0.1f,0.6f,0.2f};
      for (int p = 0; p < 12; p++) cd->key_chroma[(10 + p) % 12] = 0.3f * minp[p]; /* Bb minor song so far */
      cd->auto_key = 10; cd->auto_scale = 1;
      double ph[5] = {0};
      int n = (int)(1.5f * SR);
      for (int i = 0; i < n; i++) {
        double x = 0.0;
        double fb = 440.0 * pow(2.0, (cs[c].bass - 69) / 12.0);
        for (int h = 1; h <= 10; h++) x += 0.9 * sin(ph[0] * h) / h;   /* bright, loud bass */
        ph[0] += 2.0 * M_PI * fb / SR;
        for (int k = 0; k < cs[c].nn; k++) {
          double f = 440.0 * pow(2.0, (cs[c].notes[k] - 69) / 12.0);
          for (int h = 1; h <= 5; h++) x += 0.22 * sin(ph[k + 1] * h) / (h * h);
          ph[k + 1] += 2.0 * M_PI * f / SR;
        }
        hh_cd_push(cd, (float)(0.2 * x), 0.65f, 0.6f, 0.7f);
      }
      printf("Chord in Bb minor: %-24s -> root=%d qual=%d (want %d/%d) conf=%.2f\n",
             cs[c].name, cd->chord_root, cd->chord_qual, cs[c].want_root, cs[c].want_q, cd->chord_conf);
      int q_ok = (cd->chord_qual == cs[c].want_q) || (cs[c].want_q == 1 && cd->chord_qual == 3) ||
                 (cs[c].want_q == 0 && cd->chord_qual == 2);
      CHECK(cd->chord_root == cs[c].want_root && q_ok, "%s misdetected", cs[c].name);
    }
  }

  free(ol); free(orr); free(d);
  if (fails) { printf("%d ARRANGER TEST(S) FAILED\n", fails); return 1; }
  printf("ALL ARRANGER TESTS PASSED.\n");
  return 0;
}
