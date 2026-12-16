/*
 * HypnoHarmony — 58 Curated Factory Presets across 6 Categories
 * VoiceLive 3, Studio Pop/R&B, Auto Band Follow, Live MIDI Vocoder, Cinematic, Live Stage.
 */
#ifndef HH_PRESETS_H
#define HH_PRESETS_H

#include "hh_params.h"

typedef struct {
  const char *name;
  const char *category;
  const char *desc;
  /* Compact structured preset definition applied on top of defaults */
  int   mode;
  int   key;
  int   scale;
  float lead_lvl, harm_lvl, glide_ms;
  float humanize, drift_ct, time_spread, vib_depth, vib_rate, cons_guard, choir;
  float voc_expr, voc_synth, voc_rel;
  float lead_comp, lead_air, harm_width, harm_warmth, harm_tuck;
  float rev_mix, rev_size, rev_harm, dly_mix, dly_ms, dly_fb;
  /* 4 voices: {on, interval, level, pan, gender, delay_ms, human} */
  float v[4][7];
  /* Optional Messina/Prismizer & April Base tape character (defaults to 0.0f if omitted) */
  float prism_snap;
  float tape_grit;
} hh_preset_def;

static const hh_preset_def hh_presets[] = {
  /* ==================== 1. AUTO CHORD FOLLOW (VoiceLive 3 Style) ==================== */
  {
    "Band Follow (3-Part)", "Auto Chord Follow",
    "Listens to bass, guitar & synth sidechain for lush human 3-part chord harmonies",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 1.0f, 0.72f, 48.0f,
    0.78f, 6.7f, 16.0f, 9.0f, 5.2f, 0.88f, 0.14f, 0.65f, 0.0f, 160.0f,
    0.28f, 1.4f, 1.18f, -0.10f, 0.65f, 0.26f, 0.68f, 0.72f, 0.14f, 283.0f, 0.26f,
    { {1, HH_INT_CHORD_MID,  0.78f,  0.54f,  1.2f, 12.0f, 0.82f},
      {1, HH_INT_CHORD_LOW,  0.74f, -0.54f, -1.2f, 18.0f, 0.88f},
      {1, HH_INT_CHORD_HIGH, 0.58f, -0.82f,  2.0f, 24.0f, 0.92f},
      {0, HH_INT_OCT_DOWN,   0.45f,  0.78f, -2.2f, 28.0f, 0.94f} },
    0.0f, 0.0f
  },
  {
    "Guitar Follow Auto Duo", "Auto Chord Follow",
    "Classic acoustic guitar follower with warm high 3rd & low 3rd",
    HH_MODE_AUTO_SIDECHAIN, 0, HH_SCALE_MAJOR, 1.0f, 0.62f, 42.0f,
    0.70f, 6.1f, 13.0f, 7.5f, 5.4f, 0.90f, 0.12f, 0.60f, 0.0f, 150.0f,
    0.22f, 0.8f, 0.95f, -0.15f, 0.50f, 0.18f, 0.48f, 0.40f, 0.08f, 240.0f, 0.20f,
    { {1, HH_INT_HIGH_3RD, 0.80f,  0.45f,  1.0f, 10.0f, 0.75f},
      {1, HH_INT_LOW_3RD,  0.72f, -0.45f, -1.2f, 15.0f, 0.85f},
      {0, HH_INT_HIGH_5TH, 0.50f, -0.75f,  1.8f, 20.0f, 0.85f},
      {0, HH_INT_LOW_5TH,  0.50f,  0.75f, -1.8f, 24.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Full Band Smart 4-Part", "Auto Chord Follow",
    "Big 4-voice chord-aware backing stack that tracks guitar, bass & keys live",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 1.0f, 0.56f, 52.0f,
    0.78f, 7.0f, 18.0f, 8.2f, 5.1f, 0.88f, 0.14f, 0.55f, 0.0f, 180.0f,
    0.32f, 1.5f, 1.25f, -0.20f, 0.60f, 0.26f, 0.65f, 0.58f, 0.15f, 283.0f, 0.30f,
    { {1, HH_INT_CHORD_MID,  0.80f,  0.48f,  1.4f, 10.0f, 0.75f},
      {1, HH_INT_CHORD_LOW,  0.78f, -0.48f, -1.8f, 15.0f, 0.85f},
      {1, HH_INT_CHORD_HIGH, 0.62f, -0.82f,  2.2f, 21.0f, 0.90f},
      {1, HH_INT_CHORD_TOP,  0.52f,  0.82f,  2.8f, 27.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "Bass-Locked Warm Trio", "Auto Chord Follow",
    "Heavy bass root weighting locks harmonies tightly to basslines",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 1.0f, 0.65f, 55.0f,
    0.68f, 5.8f, 14.0f, 7.1f, 5.0f, 0.90f, 0.12f, 0.55f, 0.0f, 150.0f,
    0.25f, 1.0f, 1.00f, -0.25f, 0.55f, 0.20f, 0.52f, 0.45f, 0.10f, 300.0f, 0.22f,
    { {1, HH_INT_CHORD_MID, 0.78f,  0.42f,  0.8f, 11.0f, 0.75f},
      {1, HH_INT_CHORD_LOW, 0.82f, -0.42f, -2.0f, 16.0f, 0.85f},
      {0, HH_INT_UNISON,    0.50f,  0.00f,  0.0f, 18.0f, 0.80f},
      {0, HH_INT_HIGH_5TH,  0.50f,  0.70f,  1.5f, 24.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Acoustic Coffeehouse Auto 3rd", "Auto Chord Follow",
    "Subtle, ultra-realistic single companion voice following acoustic guitar",
    HH_MODE_AUTO_SIDECHAIN, 0, HH_SCALE_MAJOR, 1.05f, 0.52f, 38.0f,
    0.75f, 6.4f, 12.0f, 7.5f, 5.3f, 0.92f, 0.05f, 0.65f, 0.0f, 140.0f,
    0.18f, 0.5f, 0.75f, -0.20f, 0.45f, 0.16f, 0.40f, 0.32f, 0.05f, 220.0f, 0.15f,
    { {1, HH_INT_HIGH_3RD, 0.85f,  0.32f,  1.4f, 12.0f, 0.80f},
      {0, HH_INT_LOW_3RD,  0.60f, -0.32f, -1.2f, 16.0f, 0.80f},
      {0, HH_INT_HIGH_5TH, 0.45f, -0.65f,  1.8f, 22.0f, 0.85f},
      {0, HH_INT_LOW_5TH,  0.45f,  0.65f, -1.8f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Jazz 7th Chord Follower", "Auto Chord Follow",
    "Rich 4-part close jazz extensions following piano/guitar comping",
    HH_MODE_AUTO_SIDECHAIN, 5, HH_SCALE_DORIAN, 1.0f, 0.7f, 45.0f,
    0.76f, 6.7f, 16.0f, 8.2f, 5.5f, 0.88f, 0.12f, 0.60f, 0.0f, 160.0f,
    0.20f, 0.6f, 1.05f, -0.22f, 0.55f, 0.24f, 0.50f, 0.48f, 0.08f, 260.0f, 0.18f,
    { {1, HH_INT_CHORD_LOW,  0.76f, -0.45f, -1.5f, 12.0f, 0.80f},
      {1, HH_INT_CHORD_MID,  0.80f,  0.45f,  1.0f, 15.0f, 0.80f},
      {1, HH_INT_CHORD_HIGH, 0.72f, -0.78f,  1.9f, 20.0f, 0.88f},
      {1, HH_INT_CHORD_TOP,  0.60f,  0.78f,  2.5f, 25.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Rock Arena Band Backing", "Auto Chord Follow",
    "Punchy octave + 5th + 3rd gang backing vocals locked to guitars",
    HH_MODE_AUTO_SIDECHAIN, 4, HH_SCALE_MINOR, 1.0f, 0.72f, 40.0f,
    0.82f, 7.0f, 20.0f, 6.8f, 5.0f, 0.85f, 0.15f, 0.50f, 0.0f, 150.0f,
    0.42f, 2.0f, 1.25f, -0.10f, 0.60f, 0.28f, 0.70f, 0.55f, 0.18f, 320.0f, 0.28f,
    { {1, HH_INT_HIGH_3RD, 0.76f,  0.58f,  0.8f, 12.0f, 0.85f},
      {1, HH_INT_LOW_5TH,  0.74f, -0.58f, -2.2f, 18.0f, 0.90f},
      {1, HH_INT_UNISON,   0.65f, -0.85f, -1.0f, 22.0f, 0.92f},
      {1, HH_INT_OCT_UP,   0.45f,  0.85f,  2.0f, 26.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "Worship Pad Choir Follow", "Auto Chord Follow",
    "Lush reverberant 4-part congregation choir following keys/guitar",
    HH_MODE_AUTO_SIDECHAIN, 7, HH_SCALE_MAJOR, 1.0f, 0.76f, 65.0f,
    0.80f, 7.0f, 22.0f, 9.0f, 5.0f, 0.92f, 0.18f, 0.60f, 0.0f, 220.0f,
    0.30f, 1.4f, 1.35f, -0.25f, 0.65f, 0.40f, 0.82f, 0.78f, 0.22f, 360.0f, 0.36f,
    { {1, HH_INT_CHORD_MID,  0.80f,  0.50f,  1.5f, 14.0f, 0.85f},
      {1, HH_INT_CHORD_LOW,  0.82f, -0.50f, -2.0f, 19.0f, 0.90f},
      {1, HH_INT_CHORD_HIGH, 0.68f, -0.88f,  2.5f, 26.0f, 0.95f},
      {1, HH_INT_OCT_DOWN,   0.52f,  0.88f, -3.2f, 30.0f, 0.95f} },
    0.0f, 0.0f
  },

  /* ==================== 2. VOCODER & LIVE MIDI KEYS ==================== */
  {
    "Live Keyboard Choir (Dry + Keys)", "Vocoder & Live MIDI",
    "Dry lead passes through cleanly; harmonies ONLY play the exact MIDI keys you hold!",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 1.0f, 0.78f, 28.0f,
    0.74f, 6.4f, 15.0f, 9.0f, 5.2f, 0.88f, 0.14f, 0.78f, 0.0f, 180.0f,
    0.26f, 1.4f, 1.20f, -0.08f, 0.62f, 0.28f, 0.68f, 0.70f, 0.12f, 280.0f, 0.24f,
    { {1, HH_INT_UNISON, 0.84f, -0.56f, -0.9f, 10.0f, 0.78f},
      {1, HH_INT_UNISON, 0.84f,  0.56f,  1.0f, 15.0f, 0.82f},
      {1, HH_INT_UNISON, 0.80f, -0.84f,  1.6f, 20.0f, 0.86f},
      {1, HH_INT_UNISON, 0.80f,  0.84f, -1.4f, 25.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Glass Choir Stack (MIDI Keys)", "Vocoder & Live MIDI",
    "Iconic crystalline 4-voice MIDI keyboard choir with smooth lead blend",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.72f, 0.95f, 14.0f,
    0.25f, 3.0f, 6.0f, 4.0f, 5.4f, 0.80f, 0.12f, 0.20f, 0.12f, 220.0f,
    0.35f, 1.8f, 1.25f, 0.10f, 0.35f, 0.34f, 0.72f, 0.65f, 0.10f, 320.0f, 0.22f,
    { {1, HH_INT_UNISON, 0.88f, -0.50f, -0.6f,  4.0f, 0.40f},
      {1, HH_INT_UNISON, 0.88f,  0.50f,  0.8f,  7.0f, 0.45f},
      {1, HH_INT_UNISON, 0.84f, -0.85f,  1.5f, 10.0f, 0.50f},
      {1, HH_INT_UNISON, 0.84f,  0.85f, -1.2f, 13.0f, 0.55f} },
    0.0f, 0.0f
  },
  {
    "Cabin Falsetto Stack", "Vocoder & Live MIDI",
    "Organic, warm, slightly gritty Prismizer/Messina live MIDI vocal stack",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.85f, 0.88f, 22.0f,
    0.55f, 6.1f, 11.0f, 6.8f, 5.0f, 0.75f, 0.14f, 0.35f, 0.08f, 190.0f,
    0.45f, 0.5f, 1.10f, -0.25f, 0.45f, 0.30f, 0.68f, 0.60f, 0.14f, 290.0f, 0.25f,
    { {1, HH_INT_UNISON, 0.86f, -0.45f, -1.4f,  6.0f, 0.65f},
      {1, HH_INT_UNISON, 0.86f,  0.45f,  1.2f, 10.0f, 0.70f},
      {1, HH_INT_UNISON, 0.82f, -0.80f,  2.0f, 14.0f, 0.75f},
      {1, HH_INT_UNISON, 0.80f,  0.80f, -2.0f, 18.0f, 0.80f} },
    0.0f, 0.0f
  },
  {
    "Jazz Close-Voiced 4-Part Live", "Vocoder & Live MIDI",
    "Expressive, fluid polyphonic MIDI harmonizer with full human vibrato & glide",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 1.0f, 0.82f, 36.0f,
    0.68f, 5.8f, 12.0f, 7.9f, 5.6f, 0.90f, 0.13f, 0.85f, 0.0f, 240.0f,
    0.25f, 1.5f, 1.20f, 0.05f, 0.50f, 0.25f, 0.58f, 0.52f, 0.08f, 250.0f, 0.18f,
    { {1, HH_INT_UNISON, 0.86f, -0.58f, -1.0f,  7.0f, 0.75f},
      {1, HH_INT_UNISON, 0.86f,  0.58f,  1.0f, 11.0f, 0.80f},
      {1, HH_INT_UNISON, 0.82f, -0.86f,  1.8f, 15.0f, 0.85f},
      {1, HH_INT_UNISON, 0.82f,  0.86f, -1.8f, 19.0f, 0.88f} },
    0.0f, 0.0f
  },
  {
    "Warm Human MIDI Keys", "Vocoder & Live MIDI",
    "Silky natural backing singers that only enter when you press MIDI chords",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 1.0f, 0.7f, 44.0f,
    0.78f, 6.7f, 16.0f, 8.2f, 5.1f, 0.92f, 0.14f, 0.80f, 0.0f, 260.0f,
    0.22f, 0.8f, 1.15f, -0.28f, 0.60f, 0.28f, 0.64f, 0.62f, 0.10f, 300.0f, 0.20f,
    { {1, HH_INT_UNISON, 0.82f, -0.48f, -1.5f, 10.0f, 0.82f},
      {1, HH_INT_UNISON, 0.82f,  0.48f,  1.3f, 15.0f, 0.86f},
      {1, HH_INT_UNISON, 0.76f, -0.82f,  2.2f, 20.0f, 0.90f},
      {1, HH_INT_UNISON, 0.76f,  0.82f, -2.2f, 24.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Velvet Robot Vocoder", "Vocoder & Live MIDI",
    "Dry lead blended with lush formant-carrier synth + vocal MIDI chords",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.85f, 0.85f, 12.0f,
    0.20f, 2.0f, 5.0f, 3.0f, 5.5f, 0.65f, 0.14f, 0.15f, 0.55f, 150.0f,
    0.38f, 2.2f, 1.30f, 0.20f, 0.40f, 0.22f, 0.55f, 0.45f, 0.18f, 260.0f, 0.32f,
    { {1, HH_INT_UNISON, 0.88f, -0.55f,  0.0f,  3.0f, 0.30f},
      {1, HH_INT_UNISON, 0.88f,  0.55f,  0.5f,  6.0f, 0.35f},
      {1, HH_INT_UNISON, 0.82f, -0.85f,  1.2f,  9.0f, 0.40f},
      {1, HH_INT_UNISON, 0.82f,  0.85f, -1.2f, 12.0f, 0.45f} },
    0.0f, 0.0f
  },
  {
    "Dreamy MIDI Pad Voices", "Vocoder & Live MIDI",
    "Long blooming 500ms release choral pad triggered by MIDI chords",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.95f, 0.76f, 58.0f,
    0.72f, 6.4f, 18.0f, 8.6f, 4.8f, 0.90f, 0.17f, 0.70f, 0.10f, 520.0f,
    0.25f, 1.0f, 1.40f, -0.22f, 0.62f, 0.45f, 0.88f, 0.82f, 0.24f, 380.0f, 0.42f,
    { {1, HH_INT_UNISON, 0.82f, -0.52f, -1.2f, 12.0f, 0.85f},
      {1, HH_INT_UNISON, 0.82f,  0.52f,  1.4f, 17.0f, 0.88f},
      {1, HH_INT_UNISON, 0.78f, -0.90f,  2.2f, 23.0f, 0.92f},
      {1, HH_INT_UNISON, 0.78f,  0.90f, -2.4f, 28.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "MIDI Chord Auto-Track", "Vocoder & Live MIDI",
    "MIDI Chord mode: chords from your keyboard or MIDI track guide smart diatonic intervals",
    HH_MODE_MIDI_CHORD, 10, HH_SCALE_MINOR, 1.0f, 0.68f, 45.0f,
    0.70f, 6.1f, 14.0f, 7.5f, 5.2f, 0.88f, 0.13f, 0.60f, 0.0f, 160.0f,
    0.26f, 1.0f, 1.10f, -0.15f, 0.52f, 0.22f, 0.56f, 0.48f, 0.12f, 280.0f, 0.24f,
    { {1, HH_INT_CHORD_MID,  0.78f,  0.50f,  1.2f, 10.0f, 0.78f},
      {1, HH_INT_CHORD_LOW,  0.76f, -0.50f, -1.5f, 15.0f, 0.85f},
      {1, HH_INT_CHORD_HIGH, 0.58f, -0.80f,  2.0f, 21.0f, 0.90f},
      {0, HH_INT_CHORD_TOP,  0.48f,  0.80f,  2.5f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },

  /* ==================== 3. NATURAL & ACOUSTIC (Scale Smart) ==================== */
  {
    "Natural 2-Part Third", "Natural & Acoustic",
    "Effortless, organic high 3rd partner vocal that breathes like a real singer",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.55f, 42.0f,
    0.72f, 6.1f, 12.0f, 7.5f, 5.3f, 0.92f, 0.05f, 0.60f, 0.0f, 150.0f,
    0.20f, 0.8f, 0.80f, -0.18f, 0.48f, 0.18f, 0.46f, 0.38f, 0.06f, 240.0f, 0.16f,
    { {1, HH_INT_HIGH_3RD, 0.84f,  0.38f,  1.3f, 12.0f, 0.80f},
      {0, HH_INT_LOW_3RD,  0.65f, -0.38f, -1.3f, 16.0f, 0.82f},
      {0, HH_INT_HIGH_5TH, 0.50f, -0.72f,  1.8f, 22.0f, 0.88f},
      {0, HH_INT_LOW_5TH,  0.50f,  0.72f, -1.8f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Warm Acoustic Trio", "Natural & Acoustic",
    "Intimate 3-part folk harmony (High 3rd + Low 3rd) with warm wooden tone",
    HH_MODE_SCALE_SMART, 0, HH_SCALE_MAJOR, 1.0f, 0.62f, 46.0f,
    0.76f, 6.4f, 14.0f, 7.9f, 5.1f, 0.92f, 0.11f, 0.60f, 0.0f, 150.0f,
    0.22f, 0.6f, 0.95f, -0.26f, 0.52f, 0.20f, 0.50f, 0.42f, 0.08f, 260.0f, 0.18f,
    { {1, HH_INT_HIGH_3RD, 0.78f,  0.46f,  1.5f, 11.0f, 0.80f},
      {1, HH_INT_LOW_3RD,  0.76f, -0.46f, -1.7f, 17.0f, 0.88f},
      {0, HH_INT_HIGH_5TH, 0.50f, -0.75f,  2.0f, 22.0f, 0.90f},
      {0, HH_INT_LOW_6TH,  0.48f,  0.75f, -2.2f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Singer-Songwriter Soft 3rd", "Natural & Acoustic",
    "Whisper-soft supporting 3rd tucked gently behind an acoustic lead",
    HH_MODE_SCALE_SMART, 7, HH_SCALE_MAJOR, 1.05f, 0.46f, 50.0f,
    0.78f, 6.7f, 15.0f, 8.2f, 5.0f, 0.94f, 0.08f, 0.60f, 0.0f, 150.0f,
    0.16f, 0.6f, 0.70f, -0.30f, 0.58f, 0.22f, 0.48f, 0.50f, 0.06f, 280.0f, 0.15f,
    { {1, HH_INT_LOW_3RD,  0.82f, -0.30f, -1.2f, 14.0f, 0.85f},
      {0, HH_INT_HIGH_3RD, 0.65f,  0.30f,  1.2f, 18.0f, 0.85f},
      {0, HH_INT_HIGH_5TH, 0.45f, -0.65f,  1.8f, 22.0f, 0.90f},
      {0, HH_INT_LOW_5TH,  0.45f,  0.65f, -1.8f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Studio Backing Duo (Male+Female)", "Natural & Acoustic",
    "Opposite-gender formant offsets make 2 harmonies sound like 2 distinct singers",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.65f, 44.0f,
    0.74f, 6.4f, 14.0f, 7.9f, 5.4f, 0.90f, 0.12f, 0.60f, 0.0f, 150.0f,
    0.26f, 1.0f, 1.05f, -0.15f, 0.55f, 0.22f, 0.54f, 0.46f, 0.10f, 270.0f, 0.22f,
    { {1, HH_INT_HIGH_3RD, 0.80f,  0.52f,  3.2f, 11.0f, 0.80f},
      {1, HH_INT_LOW_5TH,  0.76f, -0.52f, -3.4f, 17.0f, 0.88f},
      {0, HH_INT_HIGH_5TH, 0.50f, -0.80f,  2.5f, 22.0f, 0.90f},
      {0, HH_INT_LOW_3RD,  0.50f,  0.80f, -2.5f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Indie Folk Whisper", "Natural & Acoustic",
    "Fleet Foxes / Phoebe Bridgers airy unison + soft high 5th & low 3rd",
    HH_MODE_SCALE_SMART, 2, HH_SCALE_MAJOR, 0.95f, 0.66f, 55.0f,
    0.82f, 7.0f, 18.0f, 7.5f, 4.9f, 0.95f, 0.14f, 0.60f, 0.0f, 160.0f,
    0.20f, 1.4f, 1.20f, -0.22f, 0.55f, 0.34f, 0.72f, 0.68f, 0.14f, 340.0f, 0.28f,
    { {1, HH_INT_UNISON,   0.72f, -0.55f,  0.8f, 15.0f, 0.88f},
      {1, HH_INT_HIGH_5TH, 0.68f,  0.55f,  2.2f, 20.0f, 0.90f},
      {1, HH_INT_LOW_3RD,  0.64f, -0.82f, -1.8f, 25.0f, 0.92f},
      {0, HH_INT_OCT_UP,   0.38f,  0.82f,  3.0f, 28.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "Country High & Low", "Natural & Acoustic",
    "Classic Nashville high 3rd & low 4th/5th tight studio blend",
    HH_MODE_SCALE_SMART, 9, HH_SCALE_MAJOR, 1.0f, 0.64f, 36.0f,
    0.66f, 5.8f, 11.0f, 8.2f, 5.6f, 0.90f, 0.1f, 0.60f, 0.0f, 140.0f,
    0.28f, 1.2f, 0.90f, -0.10f, 0.50f, 0.18f, 0.45f, 0.36f, 0.10f, 230.0f, 0.18f,
    { {1, HH_INT_HIGH_3RD, 0.82f,  0.40f,  1.2f,  9.0f, 0.72f},
      {1, HH_INT_LOW_4TH,  0.74f, -0.40f, -1.6f, 14.0f, 0.80f},
      {0, HH_INT_HIGH_6TH, 0.52f, -0.72f,  1.8f, 19.0f, 0.85f},
      {0, HH_INT_LOW_6TH,  0.48f,  0.72f, -2.0f, 23.0f, 0.88f} },
    0.0f, 0.0f
  },
  {
    "Soulful 3-Part Warmth", "Natural & Acoustic",
    "Silky Motown/soul 3rd + 5th + low 6th with rich chest formants",
    HH_MODE_SCALE_SMART, 5, HH_SCALE_MINOR, 1.0f, 0.68f, 44.0f,
    0.76f, 6.4f, 15.0f, 9.0f, 5.5f, 0.90f, 0.13f, 0.60f, 0.0f, 150.0f,
    0.30f, 0.8f, 1.05f, -0.28f, 0.55f, 0.24f, 0.56f, 0.48f, 0.10f, 280.0f, 0.22f,
    { {1, HH_INT_HIGH_3RD, 0.80f,  0.48f,  1.0f, 11.0f, 0.80f},
      {1, HH_INT_HIGH_5TH, 0.68f, -0.48f,  1.8f, 16.0f, 0.85f},
      {1, HH_INT_LOW_6TH,  0.66f, -0.80f, -2.2f, 22.0f, 0.90f},
      {0, HH_INT_LOW_3RD,  0.55f,  0.80f, -1.5f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Intimate Close Harmony", "Natural & Acoustic",
    "Tight bedroom-pop 2-voice unison + 3rd with minimal reverb",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.56f, 40.0f,
    0.70f, 6.1f, 11.0f, 6.8f, 5.0f, 0.92f, 0.1f, 0.60f, 0.0f, 140.0f,
    0.24f, 1.0f, 0.78f, -0.20f, 0.50f, 0.12f, 0.34f, 0.24f, 0.06f, 200.0f, 0.15f,
    { {1, HH_INT_UNISON,   0.70f, -0.38f, -0.8f, 11.0f, 0.80f},
      {1, HH_INT_HIGH_3RD, 0.74f,  0.38f,  1.2f, 15.0f, 0.84f},
      {0, HH_INT_LOW_3RD,  0.55f, -0.68f, -1.5f, 20.0f, 0.88f},
      {0, HH_INT_HIGH_5TH, 0.45f,  0.68f,  1.8f, 24.0f, 0.90f} },
    0.0f, 0.0f
  },

  /* ==================== 4. MODERN POP & R&B ==================== */
  {
    "Pop Chorus 4-Part Wide", "Modern Pop & R&B",
    "Radio-ready wide 4-voice chorus hook stack with crisp lead pocket",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.74f, 38.0f,
    0.72f, 10.0f, 16.0f, 10.0f, 5.4f, 0.88f, 0.40f, 0.55f, 0.0f, 150.0f,
    0.38f, 2.0f, 1.30f, -0.10f, 0.62f, 0.24f, 0.60f, 0.54f, 0.16f, 283.0f, 0.26f,
    { {1, HH_INT_HIGH_3RD, 0.82f,  0.58f,  1.5f,  9.0f, 0.75f},
      {1, HH_INT_LOW_3RD,  0.78f, -0.58f, -1.6f, 14.0f, 0.82f},
      {1, HH_INT_HIGH_5TH, 0.66f, -0.88f,  2.4f, 20.0f, 0.88f},
      {1, HH_INT_OCT_UP,   0.46f,  0.88f,  2.8f, 25.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "R&B Velvet Stack", "Modern Pop & R&B",
    "Silky 4-part R&B stack with warm low-mid body and smooth glides",
    HH_MODE_SCALE_SMART, 8, HH_SCALE_MINOR, 1.0f, 0.72f, 50.0f,
    0.76f, 10.0f, 15.0f, 15.0f, 5.6f, 0.90f, 0.30f, 0.65f, 0.0f, 160.0f,
    0.32f, 1.4f, 1.18f, -0.24f, 0.58f, 0.28f, 0.64f, 0.58f, 0.14f, 310.0f, 0.26f,
    { {1, HH_INT_LOW_3RD,  0.82f, -0.50f, -1.5f, 11.0f, 0.80f},
      {1, HH_INT_HIGH_3RD, 0.80f,  0.50f,  1.4f, 15.0f, 0.84f},
      {1, HH_INT_HIGH_6TH, 0.64f, -0.82f,  2.2f, 21.0f, 0.88f},
      {1, HH_INT_LOW_5TH,  0.62f,  0.82f, -2.4f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Gospel Choir 4-Part", "Modern Pop & R&B",
    "Huge 8-voice (4x2 Choir) gospel ensemble with rich vibrato & hall bloom",
    HH_MODE_SCALE_SMART, 3, HH_SCALE_MAJOR, 0.95f, 0.84f, 48.0f,
    0.88f, 14.0f, 22.0f, 18.0f, 5.7f, 0.90f, 0.80f, 0.65f, 0.0f, 180.0f,
    0.35f, 1.5f, 1.38f, -0.20f, 0.62f, 0.36f, 0.78f, 0.72f, 0.12f, 320.0f, 0.24f,
    { {1, HH_INT_HIGH_3RD, 0.84f,  0.54f,  1.8f, 12.0f, 0.88f},
      {1, HH_INT_LOW_3RD,  0.82f, -0.54f, -1.8f, 17.0f, 0.90f},
      {1, HH_INT_HIGH_5TH, 0.74f, -0.88f,  2.6f, 24.0f, 0.94f},
      {1, HH_INT_OCT_DOWN, 0.62f,  0.88f, -3.5f, 29.0f, 0.96f} },
    0.0f, 0.0f
  },
  {
    "Chart-Topper Hook Stack", "Modern Pop & R&B",
    "Ultra-polished modern pop chorus: tight double + bright 3rd + airy octave",
    HH_MODE_SCALE_SMART, 0, HH_SCALE_MAJOR, 1.0f, 0.70f, 34.0f,
    0.65f, 8.0f, 13.0f, 8.0f, 5.2f, 0.88f, 0.35f, 0.55f, 0.0f, 140.0f,
    0.42f, 2.4f, 1.28f, 0.05f, 0.60f, 0.22f, 0.58f, 0.48f, 0.18f, 265.0f, 0.26f,
    { {1, HH_INT_UNISON,   0.74f, -0.62f, -0.8f,  9.0f, 0.75f},
      {1, HH_INT_UNISON,   0.74f,  0.62f,  0.8f, 13.0f, 0.78f},
      {1, HH_INT_HIGH_3RD, 0.72f, -0.85f,  1.8f, 18.0f, 0.84f},
      {1, HH_INT_OCT_UP,   0.44f,  0.85f,  2.5f, 22.0f, 0.88f} },
    0.0f, 0.0f
  },
  {
    "Neo-Soul 7th Voicing", "Modern Pop & R&B",
    "Dorian 3rd + 5th + 6th buttery neo-soul backing vocals",
    HH_MODE_SCALE_SMART, 2, HH_SCALE_DORIAN, 1.0f, 0.68f, 52.0f,
    0.78f, 11.0f, 16.0f, 13.0f, 5.3f, 0.92f, 0.25f, 0.65f, 0.0f, 160.0f,
    0.26f, 0.8f, 1.12f, -0.26f, 0.56f, 0.24f, 0.56f, 0.52f, 0.14f, 295.0f, 0.25f,
    { {1, HH_INT_HIGH_3RD, 0.78f,  0.46f,  1.1f, 12.0f, 0.82f},
      {1, HH_INT_HIGH_5TH, 0.70f, -0.46f,  1.8f, 17.0f, 0.86f},
      {1, HH_INT_LOW_4TH,  0.66f, -0.78f, -1.8f, 22.0f, 0.90f},
      {1, HH_INT_HIGH_6TH, 0.54f,  0.78f,  2.4f, 27.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Smooth Falsetto Lift", "Modern Pop & R&B",
    "Airy high 5th & octave halo with lifted female-leaning formants",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.60f, 48.0f,
    0.74f, 10.0f, 15.0f, 12.0f, 5.5f, 0.92f, 0.35f, 0.60f, 0.0f, 160.0f,
    0.28f, 1.8f, 1.22f, 0.12f, 0.58f, 0.30f, 0.68f, 0.64f, 0.16f, 300.0f, 0.28f,
    { {1, HH_INT_HIGH_5TH, 0.72f, -0.55f,  2.6f, 12.0f, 0.82f},
      {1, HH_INT_OCT_UP,   0.56f,  0.55f,  3.5f, 18.0f, 0.88f},
      {0, HH_INT_HIGH_3RD, 0.60f, -0.80f,  1.8f, 22.0f, 0.90f},
      {0, HH_INT_UNISON,   0.50f,  0.80f,  1.0f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Modern Duet (Octave + 3rd)", "Modern Pop & R&B",
    "Deep baritone octave support + bright female 3rd above",
    HH_MODE_SCALE_SMART, 0, HH_SCALE_MAJOR, 1.0f, 0.64f, 44.0f,
    0.72f, 9.0f, 14.0f, 10.0f, 5.2f, 0.90f, 0.15f, 0.60f, 0.0f, 150.0f,
    0.28f, 1.2f, 1.05f, -0.15f, 0.52f, 0.20f, 0.52f, 0.44f, 0.10f, 270.0f, 0.22f,
    { {1, HH_INT_HIGH_3RD, 0.78f,  0.44f,  2.8f, 10.0f, 0.78f},
      {1, HH_INT_OCT_DOWN, 0.68f, -0.44f, -3.2f, 16.0f, 0.86f},
      {0, HH_INT_LOW_3RD,  0.55f, -0.75f, -1.5f, 21.0f, 0.88f},
      {0, HH_INT_HIGH_5TH, 0.50f,  0.75f,  2.0f, 25.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Stadium Anthem Choir", "Modern Pop & R&B",
    "Massive Coldplay / festival sing-along choir with wide stereo spread",
    HH_MODE_SCALE_SMART, 7, HH_SCALE_MAJOR, 1.0f, 0.82f, 52.0f,
    0.86f, 15.0f, 24.0f, 12.0f, 5.1f, 0.88f, 0.75f, 0.60f, 0.0f, 180.0f,
    0.36f, 1.6f, 1.40f, -0.18f, 0.64f, 0.38f, 0.82f, 0.74f, 0.22f, 350.0f, 0.34f,
    { {1, HH_INT_UNISON,   0.80f, -0.60f, -1.2f, 13.0f, 0.90f},
      {1, HH_INT_HIGH_3RD, 0.78f,  0.60f,  1.6f, 18.0f, 0.92f},
      {1, HH_INT_LOW_5TH,  0.72f, -0.90f, -2.5f, 24.0f, 0.95f},
      {1, HH_INT_OCT_UP,   0.52f,  0.90f,  2.8f, 29.0f, 0.96f} },
    0.0f, 0.0f
  },

  /* ==================== 5. CINEMATIC, AMBIENT & EXPERIMENTAL ==================== */
  {
    "Ethereal Cathedral Choir", "Cinematic & Ambient",
    "Vast cathedral reverb + 4-part slow-gliding angelic voices",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 0.90f, 0.82f, 80.0f,
    0.84f, 13.0f, 24.0f, 16.0f, 4.7f, 0.95f, 0.75f, 0.65f, 0.0f, 260.0f,
    0.24f, 1.5f, 1.45f, -0.22f, 0.65f, 0.55f, 0.95f, 0.88f, 0.24f, 420.0f, 0.44f,
    { {1, HH_INT_HIGH_3RD, 0.78f,  0.55f,  1.8f, 16.0f, 0.88f},
      {1, HH_INT_LOW_5TH,  0.78f, -0.55f, -2.2f, 22.0f, 0.92f},
      {1, HH_INT_OCT_UP,   0.58f, -0.92f,  3.2f, 28.0f, 0.95f},
      {1, HH_INT_OCT_DOWN, 0.58f,  0.92f, -3.5f, 34.0f, 0.96f} },
    0.0f, 0.0f
  },
  {
    "Shimmer Octaves", "Cinematic & Ambient",
    "Crystalline shimmer octave up/down + 5th with lush delay & hall",
    HH_MODE_SCALE_SMART, 0, HH_SCALE_MAJOR, 0.95f, 0.74f, 55.0f,
    0.65f, 9.0f, 18.0f, 10.0f, 5.0f, 0.90f, 0.55f, 0.60f, 0.0f, 200.0f,
    0.26f, 2.0f, 1.40f, 0.15f, 0.55f, 0.46f, 0.88f, 0.82f, 0.30f, 375.0f, 0.48f,
    { {1, HH_INT_OCT_UP,   0.70f,  0.65f,  2.5f, 14.0f, 0.82f},
      {1, HH_INT_HIGH_5TH, 0.68f, -0.65f,  1.5f, 20.0f, 0.86f},
      {1, HH_INT_OCT_DOWN, 0.64f, -0.90f, -2.8f, 26.0f, 0.90f},
      {1, HH_INT_UNISON,   0.55f,  0.90f,  0.8f, 32.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Dark Octave Baritone", "Cinematic & Ambient",
    "Deep, resonant chest-voice octave & low 5th underneath the lead",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.66f, 46.0f,
    0.70f, 9.0f, 14.0f, 8.0f, 4.8f, 0.92f, 0.20f, 0.60f, 0.0f, 150.0f,
    0.30f, 0.5f, 0.90f, -0.45f, 0.55f, 0.24f, 0.62f, 0.48f, 0.10f, 300.0f, 0.24f,
    { {1, HH_INT_OCT_DOWN, 0.84f, -0.35f, -3.8f, 12.0f, 0.82f},
      {1, HH_INT_LOW_5TH,  0.66f,  0.35f, -2.6f, 18.0f, 0.88f},
      {0, HH_INT_LOW_3RD,  0.50f, -0.70f, -1.8f, 22.0f, 0.90f},
      {0, HH_INT_UNISON,   0.45f,  0.70f, -2.0f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Angelic High Halo", "Cinematic & Ambient",
    "Floating high 3rd, 5th & octave halo with silky top-end shimmer",
    HH_MODE_SCALE_SMART, 5, HH_SCALE_MAJOR, 1.0f, 0.64f, 60.0f,
    0.76f, 11.0f, 18.0f, 14.0f, 5.2f, 0.94f, 0.55f, 0.60f, 0.0f, 200.0f,
    0.22f, 2.2f, 1.35f, 0.22f, 0.60f, 0.44f, 0.85f, 0.80f, 0.20f, 360.0f, 0.36f,
    { {1, HH_INT_HIGH_3RD, 0.72f, -0.50f,  2.2f, 14.0f, 0.84f},
      {1, HH_INT_HIGH_5TH, 0.68f,  0.50f,  2.8f, 20.0f, 0.88f},
      {1, HH_INT_OCT_UP,   0.56f, -0.88f,  3.8f, 26.0f, 0.92f},
      {0, HH_INT_HIGH_6TH, 0.48f,  0.88f,  3.0f, 30.0f, 0.94f} },
    0.0f, 0.0f
  },
  {
    "Psychedelic Ping-Pong Harmonies", "Cinematic & Ambient",
    "Staggered rhythmic harmony delays bouncing across the stereo field",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_DORIAN, 1.0f, 0.70f, 45.0f,
    0.74f, 12.0f, 28.0f, 14.0f, 5.4f, 0.88f, 0.45f, 0.60f, 0.0f, 160.0f,
    0.28f, 1.4f, 1.42f, 0.05f, 0.55f, 0.34f, 0.74f, 0.68f, 0.36f, 353.0f, 0.52f,
    { {1, HH_INT_HIGH_3RD, 0.76f, -0.78f,  1.6f, 10.0f, 0.82f},
      {1, HH_INT_LOW_5TH,  0.74f,  0.78f, -2.0f, 22.0f, 0.88f},
      {1, HH_INT_HIGH_5TH, 0.66f, -0.92f,  2.4f, 32.0f, 0.92f},
      {1, HH_INT_OCT_UP,   0.48f,  0.92f,  3.0f, 38.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "Lo-Fi Tape Choir", "Cinematic & Ambient",
    "Warm, detuned, nostalgic vintage-tape backing voices",
    HH_MODE_SCALE_SMART, 7, HH_SCALE_MINOR, 1.0f, 0.68f, 62.0f,
    0.92f, 18.0f, 22.0f, 18.0f, 4.4f, 0.94f, 0.45f, 0.60f, 0.0f, 180.0f,
    0.34f, -1.0f, 1.05f, -0.55f, 0.60f, 0.32f, 0.64f, 0.60f, 0.20f, 310.0f, 0.34f,
    { {1, HH_INT_LOW_3RD,  0.78f, -0.45f, -1.8f, 15.0f, 0.92f},
      {1, HH_INT_HIGH_3RD, 0.74f,  0.45f,  1.4f, 22.0f, 0.95f},
      {1, HH_INT_UNISON,   0.64f, -0.78f, -0.8f, 28.0f, 0.98f},
      {0, HH_INT_LOW_5TH,  0.54f,  0.78f, -2.6f, 32.0f, 0.98f} },
    0.0f, 0.0f
  },
  {
    "Wide Micro-Pitch Doubler", "Cinematic & Ambient",
    "Zero-harmony pure stereo vocal thickener using 2 humanized unison voices",
    HH_MODE_SCALE_SMART, 0, HH_SCALE_MAJOR, 1.0f, 0.58f, 35.0f,
    0.85f, 14.0f, 16.0f, 9.0f, 5.0f, 0.92f, 0.25f, 0.60f, 0.0f, 140.0f,
    0.30f, 1.5f, 1.35f, -0.10f, 0.52f, 0.18f, 0.48f, 0.38f, 0.08f, 240.0f, 0.18f,
    { {1, HH_INT_UNISON, 0.80f, -0.78f, -0.7f, 12.0f, 0.88f},
      {1, HH_INT_UNISON, 0.80f,  0.78f,  0.7f, 19.0f, 0.92f},
      {0, HH_INT_UNISON, 0.50f, -0.92f, -1.2f, 25.0f, 0.95f},
      {0, HH_INT_UNISON, 0.50f,  0.92f,  1.2f, 30.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "Whispering Ghosts", "Cinematic & Ambient",
    "Haunting breathy 4th & 5th shadows drifting in deep hall space",
    HH_MODE_SCALE_SMART, 9, HH_SCALE_HARMONIC_MIN, 0.92f, 0.66f, 75.0f,
    0.86f, 15.0f, 26.0f, 16.0f, 4.6f, 0.80f, 0.60f, 0.60f, 0.0f, 220.0f,
    0.22f, 1.0f, 1.45f, -0.30f, 0.65f, 0.52f, 0.94f, 0.88f, 0.28f, 440.0f, 0.48f,
    { {1, HH_INT_HIGH_4TH, 0.72f, -0.68f,  2.2f, 18.0f, 0.90f},
      {1, HH_INT_LOW_5TH,  0.72f,  0.68f, -2.5f, 26.0f, 0.94f},
      {1, HH_INT_OCT_UP,   0.46f, -0.92f,  3.5f, 32.0f, 0.96f},
      {0, HH_INT_OCT_DOWN, 0.46f,  0.92f, -3.5f, 36.0f, 0.98f} },
    0.0f, 0.0f
  },

  /* ==================== 6. LIVE STAGE & PERFORMANCE ==================== */
  {
    "Live Stage Tight 2-Part", "Live Stage",
    "Low-clutter live gig preset: punchy lead + tight high 3rd",
    HH_MODE_AUTO_SIDECHAIN, 0, HH_SCALE_MAJOR, 1.05f, 0.58f, 32.0f,
    0.62f, 8.0f, 10.0f, 8.0f, 5.2f, 0.90f, 0.10f, 0.55f, 0.0f, 130.0f,
    0.36f, 1.6f, 0.85f, -0.12f, 0.55f, 0.16f, 0.44f, 0.34f, 0.10f, 250.0f, 0.20f,
    { {1, HH_INT_HIGH_3RD, 0.84f,  0.36f,  1.2f,  8.0f, 0.72f},
      {0, HH_INT_LOW_3RD,  0.70f, -0.36f, -1.2f, 12.0f, 0.78f},
      {0, HH_INT_HIGH_5TH, 0.50f, -0.70f,  1.8f, 16.0f, 0.82f},
      {0, HH_INT_LOW_5TH,  0.50f,  0.70f, -1.8f, 20.0f, 0.85f} },
    0.0f, 0.0f
  },
  {
    "Zero-Clutter Lead + Subtle 3rd", "Live Stage",
    "Dry lead front-and-center with a tasteful tucked 3rd",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.10f, 0.44f, 40.0f,
    0.70f, 9.0f, 12.0f, 9.0f, 5.3f, 0.92f, 0.08f, 0.60f, 0.0f, 140.0f,
    0.32f, 1.4f, 0.75f, -0.22f, 0.65f, 0.15f, 0.42f, 0.36f, 0.08f, 240.0f, 0.16f,
    { {1, HH_INT_HIGH_3RD, 0.80f,  0.34f,  1.1f, 11.0f, 0.78f},
      {0, HH_INT_LOW_3RD,  0.65f, -0.34f, -1.2f, 15.0f, 0.82f},
      {0, HH_INT_UNISON,   0.45f, -0.60f,  0.5f, 19.0f, 0.85f},
      {0, HH_INT_HIGH_5TH, 0.45f,  0.60f,  1.6f, 23.0f, 0.88f} },
    0.0f, 0.0f
  },
  {
    "Arena Lead + Lush Tail", "Live Stage",
    "Big live chorus with ducking stereo delay & 3-part chord followers",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 1.05f, 0.68f, 42.0f,
    0.75f, 11.0f, 16.0f, 11.0f, 5.2f, 0.90f, 0.35f, 0.55f, 0.0f, 160.0f,
    0.38f, 1.8f, 1.20f, -0.15f, 0.58f, 0.30f, 0.70f, 0.60f, 0.22f, 340.0f, 0.34f,
    { {1, HH_INT_CHORD_MID,  0.80f,  0.50f,  1.2f, 10.0f, 0.78f},
      {1, HH_INT_CHORD_LOW,  0.76f, -0.50f, -1.6f, 16.0f, 0.85f},
      {1, HH_INT_CHORD_HIGH, 0.58f, -0.82f,  2.2f, 22.0f, 0.90f},
      {0, HH_INT_OCT_DOWN,   0.45f,  0.82f, -2.5f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Blues & Rock Grit 3rd+5th", "Live Stage",
    "Blues-scale smart harmonies for rock/blues live vocals",
    HH_MODE_SCALE_SMART, 4, HH_SCALE_BLUES, 1.0f, 0.64f, 38.0f,
    0.78f, 12.0f, 15.0f, 10.0f, 5.4f, 0.86f, 0.22f, 0.55f, 0.0f, 140.0f,
    0.36f, 1.2f, 1.05f, -0.18f, 0.52f, 0.20f, 0.50f, 0.42f, 0.14f, 260.0f, 0.24f,
    { {1, HH_INT_HIGH_3RD, 0.78f,  0.48f,  1.0f, 10.0f, 0.82f},
      {1, HH_INT_LOW_5TH,  0.74f, -0.48f, -2.0f, 16.0f, 0.88f},
      {0, HH_INT_UNISON,   0.55f, -0.76f, -0.8f, 20.0f, 0.90f},
      {0, HH_INT_OCT_DOWN, 0.45f,  0.76f, -3.0f, 24.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Pentatonic Pop Safe 3-Part", "Live Stage",
    "Impossible-to-clash pentatonic harmonies for improvisational singing",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_PENT_MINOR, 1.0f, 0.64f, 44.0f,
    0.72f, 10.0f, 14.0f, 10.0f, 5.2f, 0.90f, 0.20f, 0.55f, 0.0f, 150.0f,
    0.30f, 1.2f, 1.08f, -0.15f, 0.55f, 0.22f, 0.55f, 0.48f, 0.12f, 280.0f, 0.22f,
    { {1, HH_INT_HIGH_3RD, 0.80f,  0.46f,  1.2f, 10.0f, 0.78f},
      {1, HH_INT_LOW_3RD,  0.76f, -0.46f, -1.4f, 15.0f, 0.84f},
      {1, HH_INT_HIGH_5TH, 0.54f, -0.78f,  2.0f, 21.0f, 0.88f},
      {0, HH_INT_LOW_5TH,  0.50f,  0.78f, -2.0f, 25.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "Lead Only (Studio Strip Bypass)", "Live Stage",
    "Harmonies muted - clean studio vocal comp, air, delay & hall reverb",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 1.0f, 0.0f, 45.0f,
    0.65f, 9.0f, 14.0f, 10.0f, 5.2f, 0.88f, 0.0f, 0.55f, 0.0f, 160.0f,
    0.30f, 1.5f, 1.0f, -0.15f, 0.50f, 0.20f, 0.52f, 0.0f, 0.12f, 280.0f, 0.22f,
    { {0, HH_INT_HIGH_3RD, 0.78f,  0.48f,  1.2f, 11.0f, 0.75f},
      {0, HH_INT_LOW_3RD,  0.74f, -0.48f, -1.4f, 16.0f, 0.85f},
      {0, HH_INT_HIGH_5TH, 0.62f, -0.78f,  2.0f, 22.0f, 0.90f},
      {0, HH_INT_LOW_5TH,  0.58f,  0.78f, -2.2f, 26.0f, 0.95f} },
    0.0f, 0.0f
  },
  /* Bonus 4 curated signature presets (total 42) */
  {
    "A Cappella Barbershop 4-Part", "Natural & Acoustic",
    "Close-voiced 4-part quartet with distinct vocal tracts & tight blend",
    HH_MODE_SCALE_SMART, 5, HH_SCALE_MAJOR, 0.95f, 0.78f, 38.0f,
    0.70f, 5.8f, 11.0f, 8.2f, 5.5f, 0.90f, 0.1f, 0.60f, 0.0f, 140.0f,
    0.24f, 0.8f, 0.95f, -0.12f, 0.45f, 0.22f, 0.48f, 0.42f, 0.04f, 220.0f, 0.14f,
    { {1, HH_INT_HIGH_3RD, 0.82f,  0.35f,  1.6f,  8.0f, 0.75f},
      {1, HH_INT_LOW_3RD,  0.80f, -0.35f, -1.2f, 12.0f, 0.80f},
      {1, HH_INT_LOW_6TH,  0.74f, -0.68f, -2.8f, 16.0f, 0.84f},
      {1, HH_INT_HIGH_5TH, 0.66f,  0.68f,  2.4f, 20.0f, 0.88f} },
    0.0f, 0.0f
  },
  {
    "Electronic EDM Vocal Chop Stack", "Modern Pop & R&B",
    "Bright, crisp 4-part stereo chorus built to cut through heavy synths",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.76f, 26.0f,
    0.58f, 7.0f, 12.0f, 6.0f, 5.3f, 0.85f, 0.45f, 0.50f, 0.0f, 130.0f,
    0.45f, 2.8f, 1.38f, 0.25f, 0.58f, 0.26f, 0.64f, 0.55f, 0.22f, 283.0f, 0.34f,
    { {1, HH_INT_HIGH_3RD, 0.82f,  0.62f,  1.8f,  8.0f, 0.70f},
      {1, HH_INT_LOW_3RD,  0.76f, -0.62f, -1.5f, 12.0f, 0.75f},
      {1, HH_INT_OCT_UP,   0.62f, -0.90f,  3.2f, 16.0f, 0.80f},
      {1, HH_INT_OCT_DOWN, 0.52f,  0.90f, -3.2f, 20.0f, 0.85f} },
    0.0f, 0.0f
  },
  {
    "Dream Pop Shoegaze Wash", "Cinematic & Ambient",
    "Lush 4-part dreamy vocal wash drowned in modulated hall & ping-pong delay",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 0.88f, 0.80f, 68.0f,
    0.85f, 14.0f, 22.0f, 15.0f, 4.8f, 0.92f, 0.70f, 0.65f, 0.0f, 240.0f,
    0.26f, 1.2f, 1.42f, -0.25f, 0.62f, 0.48f, 0.90f, 0.84f, 0.32f, 380.0f, 0.46f,
    { {1, HH_INT_CHORD_MID,  0.78f,  0.56f,  1.6f, 14.0f, 0.88f},
      {1, HH_INT_CHORD_LOW,  0.76f, -0.56f, -1.8f, 20.0f, 0.92f},
      {1, HH_INT_CHORD_HIGH, 0.68f, -0.88f,  2.5f, 26.0f, 0.95f},
      {1, HH_INT_OCT_UP,     0.48f,  0.88f,  3.2f, 32.0f, 0.96f} },
    0.0f, 0.0f
  },
  {
    "Mixolydian Jam Band 3-Part", "Auto Chord Follow",
    "Organic jamband/funk vocal trio following electric guitar & bass",
    HH_MODE_AUTO_SIDECHAIN, 7, HH_SCALE_MIXOLYDIAN, 1.0f, 0.66f, 42.0f,
    0.76f, 6.7f, 15.0f, 7.9f, 5.4f, 0.90f, 0.13f, 0.60f, 0.0f, 150.0f,
    0.28f, 1.0f, 1.08f, -0.16f, 0.54f, 0.22f, 0.54f, 0.46f, 0.12f, 270.0f, 0.24f,
    { {1, HH_INT_HIGH_3RD, 0.80f,  0.48f,  1.2f, 10.0f, 0.80f},
      {1, HH_INT_LOW_4TH,  0.74f, -0.48f, -1.6f, 16.0f, 0.86f},
      {1, HH_INT_HIGH_6TH, 0.56f, -0.78f,  2.0f, 22.0f, 0.90f},
      {0, HH_INT_LOW_5TH,  0.48f,  0.78f, -2.0f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Piano Ballad MIDI Choir", "Vocoder & Live MIDI",
    "Play piano chords on your MIDI keyboard while singing for instant human choir",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 1.05f, 0.72f, 40.0f,
    0.74f, 6.4f, 15.0f, 8.2f, 5.1f, 0.92f, 0.14f, 0.78f, 0.0f, 320.0f,
    0.22f, 1.0f, 1.15f, -0.22f, 0.58f, 0.30f, 0.68f, 0.64f, 0.10f, 310.0f, 0.20f,
    { {1, HH_INT_UNISON, 0.82f, -0.46f, -1.4f, 10.0f, 0.80f},
      {1, HH_INT_UNISON, 0.82f,  0.46f,  1.4f, 15.0f, 0.84f},
      {1, HH_INT_UNISON, 0.76f, -0.82f,  2.2f, 20.0f, 0.88f},
      {1, HH_INT_UNISON, 0.76f,  0.82f, -2.2f, 25.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Tight Pop MIDI Chords", "Vocoder & Live MIDI",
    "Snappy, punchy live MIDI keyboard harmonies for modern pop hooks",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 1.0f, 0.8f, 18.0f,
    0.42f, 5.0f, 8.0f, 6.0f, 5.3f, 0.86f, 0.13f, 0.40f, 0.05f, 110.0f,
    0.38f, 2.0f, 1.24f, 0.05f, 0.52f, 0.20f, 0.54f, 0.46f, 0.14f, 265.0f, 0.24f,
    { {1, HH_INT_UNISON, 0.86f, -0.52f, -0.8f,  5.0f, 0.55f},
      {1, HH_INT_UNISON, 0.86f,  0.52f,  0.9f,  8.0f, 0.60f},
      {1, HH_INT_UNISON, 0.80f, -0.84f,  1.6f, 12.0f, 0.65f},
      {1, HH_INT_UNISON, 0.80f,  0.84f, -1.6f, 15.0f, 0.70f} },
    0.0f, 0.0f
  },
  {
    "Unison Twin Lead (Subtle)", "Natural & Acoustic",
    "Single subtly humanized unison double for instant radio vocal thickness",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.0f, 0.48f, 35.0f,
    0.78f, 6.7f, 14.0f, 6.8f, 5.1f, 0.92f, 0.1f, 0.60f, 0.0f, 140.0f,
    0.28f, 1.2f, 0.95f, -0.12f, 0.50f, 0.18f, 0.46f, 0.34f, 0.08f, 250.0f, 0.18f,
    { {1, HH_INT_UNISON,   0.82f,  0.42f,  0.6f, 14.0f, 0.85f},
      {0, HH_INT_UNISON,   0.70f, -0.42f, -0.6f, 18.0f, 0.88f},
      {0, HH_INT_HIGH_3RD, 0.55f, -0.75f,  1.4f, 22.0f, 0.90f},
      {0, HH_INT_LOW_3RD,  0.55f,  0.75f, -1.4f, 26.0f, 0.90f} },
    0.0f, 0.0f
  },
  {
    "High 6th & Low 3rd Duet", "Natural & Acoustic",
    "Open, sweeping folk/Americana voicing with zero midrange mud",
    HH_MODE_SCALE_SMART, 0, HH_SCALE_MAJOR, 1.0f, 0.62f, 45.0f,
    0.74f, 6.4f, 14.0f, 7.9f, 5.2f, 0.92f, 0.12f, 0.60f, 0.0f, 150.0f,
    0.22f, 0.8f, 1.02f, -0.20f, 0.54f, 0.22f, 0.52f, 0.46f, 0.08f, 260.0f, 0.18f,
    { {1, HH_INT_HIGH_6TH, 0.74f,  0.50f,  1.8f, 11.0f, 0.80f},
      {1, HH_INT_LOW_3RD,  0.78f, -0.50f, -1.6f, 16.0f, 0.86f},
      {0, HH_INT_HIGH_3RD, 0.55f, -0.78f,  1.2f, 21.0f, 0.88f},
      {0, HH_INT_LOW_6TH,  0.50f,  0.78f, -2.2f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },
  {
    "Harmonic Minor Cinema 4-Part", "Cinematic & Ambient",
    "Dramatic orchestral film-score minor choir with sweeping dark & bright voices",
    HH_MODE_SCALE_SMART, 9, HH_SCALE_HARMONIC_MIN, 0.95f, 0.78f, 60.0f,
    0.80f, 12.0f, 20.0f, 15.0f, 5.0f, 0.92f, 0.65f, 0.60f, 0.0f, 200.0f,
    0.28f, 1.2f, 1.36f, -0.24f, 0.60f, 0.44f, 0.88f, 0.80f, 0.20f, 380.0f, 0.36f,
    { {1, HH_INT_HIGH_3RD, 0.78f,  0.52f,  1.6f, 13.0f, 0.84f},
      {1, HH_INT_LOW_3RD,  0.78f, -0.52f, -1.8f, 18.0f, 0.88f},
      {1, HH_INT_HIGH_5TH, 0.66f, -0.86f,  2.4f, 24.0f, 0.92f},
      {1, HH_INT_OCT_DOWN, 0.58f,  0.86f, -3.4f, 30.0f, 0.95f} },
    0.0f, 0.0f
  },
  {
    "Synth-Pop Vocoder + Dry Lead", "Vocoder & Live MIDI",
    "80s/modern synth-pop: crisp dry vocal + silky MIDI vocoder chord bed",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 1.0f, 0.76f, 20.0f,
    0.35f, 4.0f, 8.0f, 5.0f, 5.4f, 0.75f, 0.15f, 0.35f, 0.35f, 180.0f,
    0.38f, 2.2f, 1.30f, 0.12f, 0.55f, 0.26f, 0.62f, 0.54f, 0.20f, 283.0f, 0.32f,
    { {1, HH_INT_UNISON, 0.84f, -0.56f, -0.5f,  6.0f, 0.45f},
      {1, HH_INT_UNISON, 0.84f,  0.56f,  0.6f,  9.0f, 0.50f},
      {1, HH_INT_UNISON, 0.78f, -0.86f,  1.4f, 13.0f, 0.55f},
      {1, HH_INT_UNISON, 0.78f,  0.86f, -1.4f, 16.0f, 0.60f} },
    0.0f, 0.0f
  },
  {
    "Lo-Fi Sidechain Chill Trio", "Auto Chord Follow",
    "Laid-back bedroom lo-fi harmonies following dusty Rhodes/guitar chords",
    HH_MODE_AUTO_SIDECHAIN, 5, HH_SCALE_DORIAN, 1.0f, 0.62f, 58.0f,
    0.86f, 7.0f, 19.0f, 8.6f, 4.6f, 0.94f, 0.14f, 0.60f, 0.0f, 170.0f,
    0.24f, -0.6f, 1.08f, -0.45f, 0.58f, 0.28f, 0.60f, 0.58f, 0.16f, 320.0f, 0.30f,
    { {1, HH_INT_CHORD_MID,  0.76f,  0.46f,  1.0f, 14.0f, 0.88f},
      {1, HH_INT_CHORD_LOW,  0.74f, -0.46f, -1.8f, 20.0f, 0.92f},
      {0, HH_INT_CHORD_HIGH, 0.58f, -0.78f,  1.8f, 26.0f, 0.94f},
      {0, HH_INT_UNISON,     0.48f,  0.78f, -1.0f, 30.0f, 0.96f} },
    0.0f, 0.0f
  },
  {
    "Subtle Double + High 5th Air", "Live Stage",
    "Modern indie/pop live vocal polish with airy 5th lift on choruses",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 1.02f, 0.56f, 44.0f,
    0.74f, 10.0f, 14.0f, 10.0f, 5.2f, 0.92f, 0.20f, 0.60f, 0.0f, 150.0f,
    0.30f, 1.4f, 1.12f, -0.10f, 0.58f, 0.22f, 0.56f, 0.48f, 0.12f, 280.0f, 0.24f,
    { {1, HH_INT_UNISON,   0.68f, -0.48f, -0.6f, 13.0f, 0.84f},
      {1, HH_INT_HIGH_5TH, 0.66f,  0.54f,  2.0f, 18.0f, 0.88f},
      {0, HH_INT_LOW_3RD,  0.55f, -0.78f, -1.4f, 22.0f, 0.90f},
      {0, HH_INT_OCT_UP,   0.40f,  0.78f,  2.6f, 26.0f, 0.92f} },
    0.0f, 0.0f
  },

  /* ==================== 7. BON IVER / MESSINA & APRIL BASE SUITE ==================== */
  {
    "Messina 715 Live Choir", "Vocoder & Live MIDI",
    "715 CRΣΣKS style live MIDI Prismizer: fused hard-locked 4-voice choir with warm tape grit",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.42f, 1.08f, 5.0f,
    0.06f, 0.5f, 0.2f, 0.5f, 5.2f, 0.72f, 0.00f, 0.05f, 0.08f, 190.0f,
    0.45f, 1.2f, 1.20f, -0.18f, 0.22f, 0.26f, 0.68f, 0.60f, 0.08f, 280.0f, 0.18f,
    { {1, HH_INT_UNISON, 0.92f, -0.44f, -0.6f,  0.0f, 0.08f},
      {1, HH_INT_UNISON, 0.92f,  0.44f,  0.6f,  0.5f, 0.08f},
      {1, HH_INT_UNISON, 0.86f, -0.82f,  1.2f,  1.0f, 0.10f},
      {1, HH_INT_UNISON, 0.84f,  0.82f, -1.2f,  1.5f, 0.10f} },
    0.94f, 0.38f
  },
  {
    "Messina Auto-Prismizer (Band Follow)", "Auto Chord Follow",
    "Automatic Messina/Prismizer vocal chords locked to guitar, piano or bass sidechain — no keyboard needed",
    HH_MODE_AUTO_SIDECHAIN, 10, HH_SCALE_MINOR, 0.56f, 0.98f, 8.0f,
    0.08f, 0.8f, 0.3f, 1.0f, 5.2f, 0.76f, 0.00f, 0.08f, 0.0f, 160.0f,
    0.40f, 1.2f, 1.22f, -0.16f, 0.30f, 0.26f, 0.70f, 0.65f, 0.10f, 283.0f, 0.22f,
    { {1, HH_INT_CHORD_MID,  0.90f,  0.46f,  0.7f,  0.0f, 0.10f},
      {1, HH_INT_CHORD_LOW,  0.88f, -0.46f, -0.9f,  0.5f, 0.10f},
      {1, HH_INT_CHORD_HIGH, 0.76f, -0.82f,  1.4f,  1.0f, 0.12f},
      {1, HH_INT_CHORD_TOP,  0.62f,  0.82f,  1.6f,  1.5f, 0.12f} },
    0.90f, 0.32f
  },
  {
    "Woods Hard-Tuned Falsetto Choir", "Cinematic & Ambient",
    "Stacked crystalline falsetto choir with tight Prism Snap and wide cathedral bloom (use H for pad hold)",
    HH_MODE_SCALE_SMART, 10, HH_SCALE_MINOR, 0.52f, 1.02f, 6.0f,
    0.06f, 0.5f, 0.2f, 0.5f, 5.1f, 0.78f, 0.00f, 0.06f, 0.0f, 180.0f,
    0.38f, 1.4f, 1.30f, -0.10f, 0.28f, 0.38f, 0.84f, 0.80f, 0.14f, 340.0f, 0.28f,
    { {1, HH_INT_HIGH_3RD, 0.88f,  0.44f,  0.8f,  0.0f, 0.08f},
      {1, HH_INT_LOW_3RD,  0.86f, -0.44f, -0.8f,  0.5f, 0.08f},
      {1, HH_INT_HIGH_5TH, 0.74f, -0.84f,  1.2f,  1.0f, 0.10f},
      {1, HH_INT_OCT_UP,   0.44f,  0.84f, -0.3f,  1.5f, 0.10f} },
    0.96f, 0.24f
  },
  {
    "33 GOD Prismizer Cathedral", "Vocoder & Live MIDI",
    "Towering MIDI Prismizer vocal wall with warm formant carrier and cavernous hall tail",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.48f, 1.04f, 6.0f,
    0.08f, 0.8f, 0.3f, 1.0f, 5.0f, 0.74f, 0.00f, 0.08f, 0.16f, 240.0f,
    0.44f, 1.4f, 1.34f, -0.14f, 0.28f, 0.42f, 0.88f, 0.82f, 0.16f, 360.0f, 0.32f,
    { {1, HH_INT_UNISON, 0.90f, -0.48f, -0.7f,  0.0f, 0.08f},
      {1, HH_INT_UNISON, 0.90f,  0.48f,  0.8f,  0.5f, 0.08f},
      {1, HH_INT_UNISON, 0.84f, -0.86f,  1.4f,  1.0f, 0.10f},
      {1, HH_INT_UNISON, 0.82f,  0.86f, -1.4f,  1.5f, 0.10f} },
    0.92f, 0.42f
  },
  {
    "22 Over Soon Fragile Tape", "Auto Chord Follow",
    "Intimate close-mic falsetto harmonies warmed through saturated April Base tape",
    HH_MODE_AUTO_SIDECHAIN, 0, HH_SCALE_MAJOR, 0.96f, 0.70f, 26.0f,
    0.48f, 4.5f, 9.0f, 5.2f, 4.9f, 0.84f, 0.12f, 0.35f, 0.0f, 160.0f,
    0.34f, 0.2f, 1.05f, -0.42f, 0.52f, 0.26f, 0.64f, 0.60f, 0.14f, 310.0f, 0.28f,
    { {1, HH_INT_CHORD_MID,  0.80f,  0.40f,  0.8f,  8.0f, 0.55f},
      {1, HH_INT_CHORD_LOW,  0.76f, -0.40f, -1.4f, 13.0f, 0.62f},
      {1, HH_INT_HIGH_5TH,   0.50f, -0.76f,  1.6f, 18.0f, 0.68f},
      {0, HH_INT_OCT_DOWN,   0.42f,  0.76f, -2.4f, 22.0f, 0.72f} },
    0.48f, 0.48f
  },
  {
    "29 Strafford Reel Choir", "Auto Chord Follow",
    "Warm, slightly broken reel-to-reel folk choir with saturated preamp bloom",
    HH_MODE_AUTO_SIDECHAIN, 0, HH_SCALE_MAJOR, 0.95f, 0.76f, 32.0f,
    0.58f, 5.5f, 12.0f, 6.4f, 4.8f, 0.82f, 0.16f, 0.45f, 0.0f, 170.0f,
    0.40f, -0.4f, 1.14f, -0.48f, 0.50f, 0.30f, 0.66f, 0.64f, 0.18f, 330.0f, 0.34f,
    { {1, HH_INT_CHORD_MID,  0.82f,  0.46f,  1.0f,  9.0f, 0.65f},
      {1, HH_INT_CHORD_LOW,  0.80f, -0.46f, -1.6f, 14.0f, 0.72f},
      {1, HH_INT_CHORD_HIGH, 0.60f, -0.80f,  1.8f, 19.0f, 0.78f},
      {0, HH_INT_UNISON,     0.50f,  0.80f, -0.8f, 23.0f, 0.80f} },
    0.35f, 0.62f
  },
  {
    "iMi Fractured Vocoder Stack", "Vocoder & Live MIDI",
    "Gritty overdriven vocoder-Prismizer hybrid for chopped and distorted electronic hooks",
    HH_MODE_VOCODER_MIDI, 0, HH_SCALE_MAJOR, 0.76f, 0.96f, 6.0f,
    0.12f, 1.0f, 3.0f, 1.5f, 5.5f, 0.58f, 0.12f, 0.08f, 0.42f, 120.0f,
    0.55f, 1.8f, 1.28f, 0.05f, 0.32f, 0.22f, 0.58f, 0.48f, 0.16f, 240.0f, 0.28f,
    { {1, HH_INT_UNISON, 0.90f, -0.52f, -0.4f,  2.0f, 0.20f},
      {1, HH_INT_UNISON, 0.90f,  0.52f,  0.5f,  4.0f, 0.22f},
      {1, HH_INT_UNISON, 0.84f, -0.86f,  1.4f,  6.0f, 0.25f},
      {1, HH_INT_UNISON, 0.84f,  0.86f, -1.6f,  8.0f, 0.28f} },
    0.96f, 0.72f
  },
  {
    "8 (circle) Brass-Choir Pad", "Cinematic & Ambient",
    "Deep velvety 4-part MIDI chord pad with sub-octave brass warmth and expansive hall",
    HH_MODE_MIDI_CHORD, 0, HH_SCALE_MAJOR, 0.90f, 0.88f, 20.0f,
    0.32f, 3.0f, 8.0f, 4.0f, 4.8f, 0.82f, 0.18f, 0.30f, 0.0f, 220.0f,
    0.35f, 0.6f, 1.30f, -0.32f, 0.46f, 0.40f, 0.86f, 0.80f, 0.14f, 350.0f, 0.28f,
    { {1, HH_INT_OCT_DOWN,   0.74f, -0.36f, -3.0f,  6.0f, 0.40f},
      {1, HH_INT_CHORD_LOW,  0.84f,  0.42f, -1.4f,  9.0f, 0.44f},
      {1, HH_INT_CHORD_MID,  0.86f, -0.74f,  0.8f, 12.0f, 0.48f},
      {1, HH_INT_CHORD_HIGH, 0.72f,  0.78f,  1.8f, 15.0f, 0.52f} },
    0.76f, 0.32f
  }
};

#define HH_NUM_PRESETS ((int)(sizeof(hh_presets) / sizeof(hh_presets[0])))

static inline void hh_apply_preset(float *p, int idx) {
  if (idx < 0 || idx >= HH_NUM_PRESETS) return;
  const hh_preset_def *pr = &hh_presets[idx];
  for (int i = 0; i < HH_NUM_PARAMS; i++) p[i] = hh_param_table[i].def;
  p[HH_P_MODE]             = (float)pr->mode;
  p[HH_P_KEY]              = (float)pr->key;
  p[HH_P_SCALE]            = (float)pr->scale;
  p[HH_P_LEAD_LEVEL]       = pr->lead_lvl;
  p[HH_P_HARM_LEVEL]       = pr->harm_lvl;
  p[HH_P_GLIDE_MS]         = pr->glide_ms;
  p[HH_P_HUMANIZE]         = pr->humanize;
  p[HH_P_PITCH_DRIFT]      = pr->drift_ct;
  p[HH_P_TIME_SPREAD]      = pr->time_spread;
  p[HH_P_VIB_DEPTH]        = pr->vib_depth;
  p[HH_P_VIB_RATE]         = pr->vib_rate;
  p[HH_P_CONSONANT_BYPASS] = pr->cons_guard;
  p[HH_P_CHOIR_UNISON]     = pr->choir;
  p[HH_P_VOCODER_EXPR]     = pr->voc_expr;
  p[HH_P_VOCODER_SYNTH]    = pr->voc_synth;
  p[HH_P_VOCODER_RELEASE]  = pr->voc_rel;
  p[HH_P_LEAD_COMP]        = pr->lead_comp;
  p[HH_P_LEAD_AIR]         = pr->lead_air;
  p[HH_P_HARM_WIDTH]       = pr->harm_width;
  p[HH_P_HARM_WARMTH]      = pr->harm_warmth;
  p[HH_P_HARM_TUCK]        = pr->harm_tuck;
  p[HH_P_REVERB_MIX]       = pr->rev_mix;
  p[HH_P_REVERB_SIZE]      = pr->rev_size;
  p[HH_P_REVERB_HARM_SEND] = pr->rev_harm;
  p[HH_P_DELAY_MIX]        = pr->dly_mix;
  p[HH_P_DELAY_MS]         = pr->dly_ms;
  p[HH_P_DELAY_FB]         = pr->dly_fb;
  for (int v = 0; v < 4; v++) {
    int base = HH_VOICE_PARAM_BASE(v);
    for (int k = 0; k < 7; k++) p[base + k] = pr->v[v][k];
  }
  p[HH_P_PRISM_SNAP] = pr->prism_snap;
  p[HH_P_TAPE_GRIT]  = pr->tape_grit;
}

#endif /* HH_PRESETS_H */
