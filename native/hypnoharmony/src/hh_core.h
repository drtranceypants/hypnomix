/*
 * HypnoHarmony — Top-Level Real-Time Vocal Harmonizer & Effects Core
 *
 * 4 Modes:
 *  - Auto Sidechain (VoiceLive 3 NaturalPlay: follows guitar, bass & synth audio sidechain)
 *  - Scale Smart    (Key + Scale intelligent diatonic harmonies with smooth glide)
 *  - MIDI Chord     (Detects chords from MIDI keyboard/track & applies smart diatonic intervals)
 *  - Vocoder MIDI   (Dry lead vocal passes through cleanly; harmonies ONLY play exact held MIDI notes!)
 *
 * 100% lock-free, wait-free, zero heap allocations in process().
 */
#ifndef HH_CORE_H
#define HH_CORE_H

#include "../../common/hx_compat.h"
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "hh_params.h"
#include "hh_pitch_engine.h"
#include "hh_chord_detector.h"
#include "hh_vocal_fx.h"
#include "hh_presets.h"

#ifndef HH_LAND_WIN
#define HH_LAND_WIN 0.15f  /* semitones: how close to a new note counts as landed */
#endif
#ifndef HH_LAND_S
#define HH_LAND_S 0.025f   /* seconds near the new note before the harmony re-picks */
#endif
#ifndef HH_OFF_S
#define HH_OFF_S 0.160f    /* fallback: seconds clearly away from the old note */
#endif
#ifndef HH_DECOR_BASE
#define HH_DECOR_BASE 0.55f /* share of the lead's vibrato removed from voice 1 at full Humanize */
#endif

/* MIDI voice allocator slot for Vocoder MIDI mode */
typedef struct {
  int   active;      /* 1 if key held */
  int   midi_note;   /* 0..127 */
  float smooth_midi; /* glitch-free gliding MIDI target */
  float velocity;    /* 0..1 */
  float env;         /* smooth ADSR gate envelope 0..1 */
  uint32_t age;      /* monotonic voice steal counter */
  /* Optional warm formant-carrier sawtooth osc for Vocoder Carrier blend */
  float carrier_ph;
  hh_biquad carrier_lp;
} hh_midi_slot;

typedef struct {
  float sr;
  float p[HH_NUM_PARAMS];

  hh_pitch_tracker  pt;
  hh_chord_detector cd;
  hh_voice_shifter  voices[HH_MAX_VOICES];
  hh_vocal_fx       fx;

  /* MIDI state (live keyboard or pre-recorded MIDI track) */
  uint8_t midi_held[16];
  uint8_t midi_phys_held[16];  /* physically held keys (distinct from sustain-pedaled keys) */
  int     sustain_pedal;       /* MIDI CC 64 >= 64 */
  float   pitch_bend_st;       /* MIDI Pitch Bend in semitones (±2 st) */
  float   mod_wheel;           /* MIDI CC 1 (0..1) -> adds expressive harmony vibrato */
  hh_midi_slot midi_slots[HH_MAX_VOICES];
  uint32_t midi_age_counter;
  int midi_chord_root;
  int midi_chord_qual;
  int midi_chord_valid;

  /* Smooth sung pitch reference & onset scoop follower for natural Vocoder expression */
  float slow_sung_midi;
  float onset_scoop_env;
  int   was_voiced;
  float lead_env;
  float k_lead_a, k_lead_r; /* lead_env attack/release scaled to the real sample rate */
  int   hyst_sung_int;  /* ±25 cent pitch hysteresis prevents vibrato from flipping diatonic intervals! */

  /* Syllable-locked chord latch & voice-leading memory (eliminates mid-vowel hunting!) */
  int   latched_root;
  int   latched_qual;
  int   latched_valid;
  int   pending_root;
  int   pending_qual;
  int   pending_samples;
  float voice_last_st[HH_MAX_VOICES];
  /* Voice-leading cache: decision only changes when the sung note, chord or interval changes */
  int   vl_key[HH_MAX_VOICES];     /* packed (sung, root, qual, interval, vl bucket); -1 = none */
  int   vl_abs[HH_MAX_VOICES];     /* last chosen absolute MIDI note per voice (-1 = none) */
  float vl_st[HH_MAX_VOICES];      /* cached interval in semitones */
  /* Vibrato decorrelation: harmonies keep only part of the lead's vibrato (real singers have their own) */
  float vib_center;               /* lead pitch with vibrato removed (snaps on real note changes) */
  int   vc_snap;                  /* 1 while the centre is catching up with a new note */
  /* Phrase-level human feel: each new phrase, every voice enters a little early/late and glides at its own speed */
  uint32_t rng;
  uint32_t unvoiced_run;          /* samples since the lead last sang */
  float phrase_dly_ms[HH_MAX_VOICES];
  float phrase_glide_mul[HH_MAX_VOICES];
  int   seeded_key;
  /* Note landing: the harmony re-picks its interval only once the lead has landed on a new note,
     so glides and slurs don't make the harmony step through every semitone */
  int   land_note;
  int   land_cnt;
  int   off_cnt;               /* key*2+minor the chord detector was seeded with (-1 = none) */
  float st_smooth[HH_MAX_VOICES]; /* glided interval per voice */
  /* Harmony Hold: frozen absolute harmony notes */
  int   hold_on;
  float hold_midi[HH_MAX_VOICES];

  /* Lock-free GUI queue & telemetry */
  hh_spsc gui_q;
  hh_telemetry tel;
  float tel_voice_rms[HH_MAX_VOICES];
  float tel_lead_rms;
  float tel_out_l, tel_out_r;

  /* Main thread only (editor + state save/load; never read by the audio thread):
     key of the preset shown in the editor ("b:<name>" built-in, "u:<name>" user, "" none) */
  /* MIDI Program Change: audio thread sets pc_pending; after loading the preset it publishes
     pc_loaded then bumps pc_gen (release) so the editor can show the new name */
  int      pc_pending;          /* -1 = none (audio thread only) */
  int      pc_loaded;
  uint32_t pc_gen;
  char     ui_preset[128];
  uint32_t ui_preset_gen;      /* bumped when a loaded song changes it, so an open editor refreshes */
  uint32_t pc_seen;            /* main thread: last pc_gen copied into ui_preset */
  uint32_t ctr_cnt;            /* samples the slow note average has sat on another note */
  float    note_avg;           /* slow (300 ms) average of the sung pitch since the note was picked */
  uint32_t phrase_age;         /* samples since the last real phrase start (gap >= 40 ms) */
  float    enter_gain;         /* harmony entry fade at a phrase start (waits for the singer to land) */
  uint8_t  vl_waiting[HH_MAX_VOICES]; /* voice was on Harmony Hold */
  /* Prism Snap: per-sample smoothed snap, time-aligned pitch history, and slip-guarded blend envelopes */
  float    sm_prism;
  float    prism_env[HH_MAX_VOICES];
  float    mn_hist[2048];
  uint32_t mn_w;
} hh_dsp;

/* Reset DSP state only (safe for audio-thread plug_reset: NEVER touches gui_q or p[]!) */
static inline void hh_reset_dsp(hh_dsp *d) {
  hh_pt_init(&d->pt, d->sr);
  hh_cd_init(&d->cd, d->sr);
  for (int v = 0; v < HH_MAX_VOICES; v++) {
    hh_vs_init(&d->voices[v], d->sr, v);
    d->midi_slots[v].active = 0;
    d->midi_slots[v].env = 0.0f;
    d->midi_slots[v].midi_note = 60;
    d->midi_slots[v].smooth_midi = 60.0f;
    d->midi_slots[v].carrier_ph = 0.0f;
    hh_bq_set_lp(&d->midi_slots[v].carrier_lp, d->sr, 2600.0f, 0.8f);
  }
  hh_fx_init(&d->fx, d->sr);
  memset(d->midi_held, 0, sizeof d->midi_held);
  memset(d->midi_phys_held, 0, sizeof d->midi_phys_held);
  d->sustain_pedal = 0;
  d->pitch_bend_st = 0.0f;
  d->mod_wheel = 0.0f;
  d->midi_chord_root = -1;
  d->midi_chord_valid = 0;
  d->latched_root = -1;
  d->latched_valid = 0;
  d->pending_root = -1;
  d->pending_samples = 0;
  d->slow_sung_midi = 60.0f;
  d->hyst_sung_int = 60;
  d->onset_scoop_env = 0.0f;
  d->was_voiced = 0;
  d->lead_env = 0.0f;
  d->k_lead_a = hh_sr_coef(0.02f, d->sr);
  d->k_lead_r = hh_sr_coef(0.002f, d->sr);
  d->tel.chord_root = -1;
  for (int v = 0; v < HH_MAX_VOICES; v++) { d->vl_key[v] = -1; d->vl_abs[v] = -1; d->vl_st[v] = 0.0f; d->hold_midi[v] = 0.0f; }
  d->hold_on = 0;
  d->vib_center = 60.0f;
  d->note_avg = 60.0f;
  d->enter_gain = 1.0f;
  d->rng = 0x9E3779B9u;
  d->seeded_key = -1;
  d->land_note = -1; d->land_cnt = 0; d->off_cnt = 0;
  d->unvoiced_run = 0;
  for (int v = 0; v < HH_MAX_VOICES; v++) { d->phrase_dly_ms[v] = 0.0f; d->phrase_glide_mul[v] = 1.0f; }
  for (int v = 0; v < HH_MAX_VOICES; v++) d->st_smooth[v] = 0.0f;
  d->sm_prism = d->p[HH_P_PRISM_SNAP];
  for (int v = 0; v < HH_MAX_VOICES; v++) d->prism_env[v] = 0.0f;
  for (int k = 0; k < 2048; k++) d->mn_hist[k] = 60.0f;
  d->mn_w = 0;
}

static inline void hh_init(hh_dsp *d, float sr) {
  memset(d, 0, sizeof *d);
  d->pc_pending = -1;
  d->sr = (sr >= 8000.0f && sr <= 768000.0f) ? sr : 48000.0f;
  hh_apply_preset(d->p, 0); /* Default: Band Follow (3-Part) */
  hh_reset_dsp(d);
}

static inline uint32_t hh_latency_samples(const hh_dsp *d) {
  /* Dry lead vocal path is 0-sample true zero-latency live monitoring! */
  (void)d;
  return 0u;
}

static inline float hh_rand_bi(uint32_t *s) { /* -1..1, xorshift32 */
  uint32_t x = *s; x ^= x << 13; x ^= x >> 17; x ^= x << 5; *s = x;
  return (float)(x >> 8) * (2.0f / 16777216.0f) - 1.0f;
}

/* Notes stay latched while the sustain pedal is down or Harmony Hold is on */
static inline int hh_midi_latched(const hh_dsp *d) {
  return d->sustain_pedal || d->p[HH_P_HOLD] >= 0.5f;
}

static inline void hh_note_off(hh_dsp *d, int key);

static inline void hh_release_unheld(hh_dsp *d) {
  for (int k = 0; k < 128; k++) {
    if ((d->midi_held[k >> 3] & (1u << (k & 7))) && !(d->midi_phys_held[k >> 3] & (1u << (k & 7)))) {
      hh_note_off(d, k);
    }
  }
}

static inline void hh_note_on(hh_dsp *d, int key, float vel) {
  if (key < 0 || key > 127) return;
  if (!isfinite(vel)) return; /* malformed host event: ignore it rather than start a voice at a made-up velocity */
  if (vel <= 0.0001f) { /* velocity 0 = note off */
    d->midi_phys_held[key >> 3] &= (uint8_t)~(1u << (key & 7));
    if (!hh_midi_latched(d)) {
      d->midi_held[key >> 3] &= (uint8_t)~(1u << (key & 7));
      for (int v = 0; v < HH_MAX_VOICES; v++) {
        if (d->midi_slots[v].active && d->midi_slots[v].midi_note == key) {
          d->midi_slots[v].active = 0;
        }
      }
      d->midi_chord_valid = hh_detect_midi_chord(d->midi_held, &d->midi_chord_root, &d->midi_chord_qual);
    }
    return;
  }

  d->midi_phys_held[key >> 3] |= (uint8_t)(1u << (key & 7));
  d->midi_held[key >> 3] |= (uint8_t)(1u << (key & 7));

  /* Reuse existing slot for same key, or pick inactive/quietest/oldest ENABLED voice slot! */
  int slot = -1;
  for (int v = 0; v < HH_MAX_VOICES; v++) {
    if (d->p[HH_VOICE_PARAM_BASE(v)] < 0.5f) continue;
    if (d->midi_slots[v].midi_note == key && d->midi_slots[v].active) { slot = v; break; }
  }
  if (slot < 0) {
    float lowest_env = 2.0f;
    for (int v = 0; v < HH_MAX_VOICES; v++) {
      if (d->p[HH_VOICE_PARAM_BASE(v)] < 0.5f) continue;
      if (!d->midi_slots[v].active && d->midi_slots[v].env < lowest_env) {
        lowest_env = d->midi_slots[v].env;
        slot = v;
      }
    }
  }
  if (slot < 0) {
    uint32_t oldest = 0xFFFFFFFFu;
    for (int v = 0; v < HH_MAX_VOICES; v++) {
      if (d->p[HH_VOICE_PARAM_BASE(v)] < 0.5f) continue;
      if (d->midi_slots[v].age < oldest) { oldest = d->midi_slots[v].age; slot = v; }
    }
  }
  if (slot >= 0) {
    d->midi_slots[slot].active = 1;
    d->midi_slots[slot].midi_note = key;
    if (d->midi_slots[slot].env < 0.01f) {
      d->midi_slots[slot].smooth_midi = (float)key;
    }
    d->midi_slots[slot].velocity = hh_clampf(vel, 0.1f, 1.0f);
    d->midi_slots[slot].age = ++d->midi_age_counter;
  }
  d->midi_chord_valid = hh_detect_midi_chord(d->midi_held, &d->midi_chord_root, &d->midi_chord_qual);
}

static inline void hh_note_off(hh_dsp *d, int key) {
  if (key < 0 || key > 127) return;
  d->midi_phys_held[key >> 3] &= (uint8_t)~(1u << (key & 7));
  if (hh_midi_latched(d)) return; /* Hold harmony voices until sustain pedal / Harmony Hold releases */
  d->midi_held[key >> 3] &= (uint8_t)~(1u << (key & 7));
  for (int v = 0; v < HH_MAX_VOICES; v++) {
    if (d->midi_slots[v].active && d->midi_slots[v].midi_note == key) {
      d->midi_slots[v].active = 0;
    }
  }
  d->midi_chord_valid = hh_detect_midi_chord(d->midi_held, &d->midi_chord_root, &d->midi_chord_qual);
}

static inline void hh_all_notes_off(hh_dsp *d) {
  memset(d->midi_held, 0, sizeof d->midi_held);
  memset(d->midi_phys_held, 0, sizeof d->midi_phys_held);
  d->sustain_pedal = 0;
  for (int v = 0; v < HH_MAX_VOICES; v++) d->midi_slots[v].active = 0;
  d->midi_chord_valid = 0;
}

static inline void hh_midi_bytes(hh_dsp *d, const uint8_t *msg, int len) {
  if (len < 2) return;
  uint8_t st = msg[0] & 0xF0u;
  if (st == 0x90u && len >= 3) {
    hh_note_on(d, msg[1] & 0x7F, (float)(msg[2] & 0x7F) / 127.0f);
  } else if (st == 0x80u && len >= 2) {
    hh_note_off(d, msg[1] & 0x7F);
  } else if (st == 0xC0u) {
    d->pc_pending = msg[1] & 0x7F;   /* Program Change: load factory preset N (applied by the host wrapper) */
  } else if (st == 0xB0u && len >= 3) {
    int cc = msg[1] & 0x7F, val = msg[2] & 0x7F;
    if (cc == 1) {
      d->mod_wheel = (float)val / 127.0f;
    } else if (cc == 64) {
      int down = (val >= 64) ? 1 : 0;
      if (d->sustain_pedal && !down) {
        /* Release all sustained notes that are no longer physically held */
        d->sustain_pedal = 0;
        hh_release_unheld(d);
      } else {
        d->sustain_pedal = down;
      }
    } else if (cc == 121) {
      /* Reset All Controllers (sent by many hosts on stop): pedal up, wheel and bend home.
         Notes the pedal was holding are let go, as if the pedal had been released. */
      if (d->sustain_pedal) { d->sustain_pedal = 0; hh_release_unheld(d); }
      d->mod_wheel = 0.0f;
      d->pitch_bend_st = 0.0f;
    } else if (cc == 123 || cc == 120) {
      hh_all_notes_off(d);
    }
  } else if (st == 0xE0u && len >= 3) {
    int bend = ((msg[2] & 0x7F) << 7) | (msg[1] & 0x7F);
    d->pitch_bend_st = ((float)(bend - 8192) / 8192.0f) * 2.0f;
  }
}

/* Process a block of stereo vocal audio + optional stereo sidechain audio */
static inline void hh_process_block(
  hh_dsp *d,
  const float *in_l, const float *in_r,
  const float *sc_l, const float *sc_r,
  float *out_l, float *out_r,
  uint32_t nframes
) {
  if (nframes == 0) return;

  /* Update vocal FX EQ coefficients once per block */
  hh_fx_update_eq(&d->fx, d->p[HH_P_LEAD_AIR], d->p[HH_P_HARM_TUCK], d->p[HH_P_HARM_WARMTH]);

  int mode = (int)(d->p[HH_P_MODE] + 0.5f);
  int user_key = ((int)(d->p[HH_P_KEY] + 0.5f)) % 12;
  int user_scale = (int)(d->p[HH_P_SCALE] + 0.5f);

  float sr = d->sr;
  float glide_s = hh_clampf(d->p[HH_P_GLIDE_MS], 5.0f, 150.0f) * 0.001f;
  float glide_coeff = 1.0f - expf(-1.0f / (glide_s * sr));
  /* Fast ratio tracking in Vocoder MIDI mode keeps harmonies locked to held MIDI keys when singer moves! */
  float voc_ratio_coeff = 1.0f - expf(-1.0f / (0.004f * sr));
  float param_smooth = 1.0f - expf(-1.0f / (0.012f * sr));

  float human_master = d->p[HH_P_HUMANIZE];
  float drift_ct     = d->p[HH_P_PITCH_DRIFT];
  float time_spread  = d->p[HH_P_TIME_SPREAD];
  float vib_depth    = d->p[HH_P_VIB_DEPTH];
  float vib_rate     = d->p[HH_P_VIB_RATE];
  float cons_guard   = d->p[HH_P_CONSONANT_BYPASS];
  float voc_expr     = d->p[HH_P_VOCODER_EXPR];
  float voc_synth    = d->p[HH_P_VOCODER_SYNTH];
  float voc_rel      = 1.0f - expf(-1.0f / (hh_clampf(d->p[HH_P_VOCODER_RELEASE], 20.0f, 800.0f) * 0.001f * sr));
  float scoop_dec    = 1.0f - expf(-1.0f / (0.028f * sr));
  float vc_slow      = 1.0f - expf(-1.0f / (0.150f * sr));
  float vc_fast      = 1.0f - expf(-1.0f / (0.008f * sr));
  float na_rate      = 1.0f - expf(-1.0f / (0.300f * sr));
  /* First 150 ms of a phrase: until the singer lands on a note, the harmony waits silently (the
     note read at the very start is often the bottom of a scoop, so any harmony note picked from it
     is wrong); it then comes in on the right note within a few ms */
  uint32_t phrase_settle = (uint32_t)(0.150f * sr);
  float enter_rate   = 1.0f - expf(-1.0f / (0.006f * sr));
  int   land_need    = (int)(HH_LAND_S * sr);
  int   off_need     = (int)(HH_OFF_S * sr);
  float midi_glide   = 1.0f - expf(-1.0f / (0.022f * sr));
  float voc_att_v[HH_MAX_VOICES];
  for (int v = 0; v < HH_MAX_VOICES; v++) {
    float v_att_ms = 11.0f + (float)v * 7.5f * human_master;
    voc_att_v[v] = 1.0f - expf(-1.0f / (v_att_ms * 0.001f * sr));
  }

  /* Harmony Hold edges (block rate): capture the notes being sung; on release, let go of latched MIDI keys */
  int hold = d->p[HH_P_HOLD] >= 0.5f ? 1 : 0;
  if (hold && !d->hold_on) {
    for (int v = 0; v < HH_MAX_VOICES; v++) d->hold_midi[v] = (float)d->vl_abs[v];
  } else if (hold) {
    /* Hold switched on before any note was picked (fresh song load, host reset): capture the
       first notes the voices land on instead of silently following the singer */
    for (int v = 0; v < HH_MAX_VOICES; v++)
      if (d->hold_midi[v] <= 0.0f && d->vl_abs[v] > 0) d->hold_midi[v] = (float)d->vl_abs[v];
  } else if (!hold && d->hold_on && !d->sustain_pedal) {
    hh_release_unheld(d);
  }
  d->hold_on = hold;
  float vl_amt = hh_clampf(d->p[HH_P_VOICE_LEADING], 0.0f, 1.0f);
  int vl_bucket = (int)(vl_amt * 20.0f + 0.5f);
  float prism_tgt = hh_clampf(d->p[HH_P_PRISM_SNAP], 0.0f, 1.0f);
  float prism_glide = 1.0f - expf(-1.0f / (0.0008f * sr)); /* ~0.8 ms crisp vocal retune */

  /* Seed the auto-key with the user's Key/Scale (on load and whenever the user changes it) */
  {
    int minor = (user_scale == HH_SCALE_MINOR || user_scale == HH_SCALE_HARMONIC_MIN || user_scale == HH_SCALE_DORIAN ||
                 user_scale == HH_SCALE_PENT_MINOR || user_scale == HH_SCALE_BLUES) ? 1 : 0;
    int code = user_key * 2 + minor;
    if (code != d->seeded_key) { hh_cd_seed_key(&d->cd, user_key, minor); d->seeded_key = code; }
  }

  float sc_sens   = d->p[HH_P_SC_SENS];
  float sc_smooth = d->p[HH_P_SC_SMOOTH];
  float bass_w    = d->p[HH_P_BASS_WEIGHT];

  for (uint32_t i = 0; i < nframes; i++) {
    /* Sanitize inputs to prevent a single NaN/Inf sample from ever latching DSP state! */
    float il = hh_sanitize(in_l[i]);
    float ir = in_r ? hh_sanitize(in_r[i]) : il;
    float vocal_mono = 0.5f * (il + ir);

    /* Push lead vocal into YIN pitch + voicing + sibilance analyzer */
    hh_pt_push(&d->pt, vocal_mono);
    float raw_mn = (isfinite(d->pt.midi_note) && d->pt.midi_note > 24.0f && d->pt.midi_note < 120.0f)
                     ? d->pt.midi_note : d->slow_sung_midi;
    d->mn_hist[d->mn_w++ & 2047u] = raw_mn;
    d->sm_prism += (prism_tgt - d->sm_prism) * param_smooth;
    float prism_snap = d->sm_prism;
    float ps_inv = 1.0f - prism_snap;
    float prism_hum_scale = ps_inv * ps_inv;       /* quadratic: <1% drift at 0.92 snap */
    float prism_dly_scale = 1.0f - 0.90f * prism_snap; /* fuses voices into one harmonized wall */

    /* Push sidechain into chord detector (if provided) */
    if (sc_l) {
      float sl = hh_sanitize(sc_l[i]);
      float sr_s = sc_r ? hh_sanitize(sc_r[i]) : sl;
      hh_cd_push(&d->cd, 0.5f * (sl + sr_s), sc_sens, sc_smooth, bass_w);
    }

    /* Track slow sung pitch center, onset scoop & ±25-cent semitone hysteresis */
    int is_voiced = (d->pt.voicing > 0.48f && d->pt.midi_note > 24.0f) ? 1 : 0;
    int fresh_onset = (is_voiced && !d->was_voiced) ? 1 : 0;
    if (fresh_onset) {
      d->onset_scoop_env = 1.0f;
      d->slow_sung_midi = d->pt.midi_note;
      /* A real new syllable (gap >= 40 ms) takes its note at once; a blip of "unvoiced" inside a
         legato jump is a continuation, and the landing logic below picks the note */
      if (d->unvoiced_run >= (uint32_t)(0.040f * sr)) {
        d->hyst_sung_int = (int)floorf(d->pt.midi_note + 0.5f);
        d->land_cnt = 0; d->off_cnt = 0;
        d->note_avg = d->pt.midi_note; d->ctr_cnt = 0;
        d->phrase_age = 0;
      }
    }
    /* New phrase after a real breath (>=150 ms): re-draw each voice's entry timing & glide speed.
       Applied only while that voice is silent so the delay jump can't bend pitch or click. */
    if (fresh_onset && d->unvoiced_run > (uint32_t)(0.15f * sr)) {
      for (int v = 0; v < HH_MAX_VOICES; v++) {
        float h = hh_clampf(d->p[HH_VOICE_PARAM_BASE(v) + 6] * human_master, 0.0f, 1.0f);
        float nd = hh_rand_bi(&d->rng) * 13.0f * h;
        float ng = 1.0f + hh_rand_bi(&d->rng) * 0.35f * h;
        if (d->tel_voice_rms[v] < 0.002f) {
          float base = d->p[HH_VOICE_PARAM_BASE(v) + 5] + time_spread * (0.25f * (float)(v + 1));
          float tot = base + nd;
          if (tot < 1.5f) { nd += 1.5f - tot; tot = 1.5f; }
          d->phrase_dly_ms[v] = nd;
          d->phrase_glide_mul[v] = ng;
          hh_vs_set_delay_now(&d->voices[v], tot, sr);
        }
      }
    }
    uint32_t gap_before = d->unvoiced_run;
    if (d->phrase_age < 0x7FFFFFFFu) d->phrase_age++;
    d->unvoiced_run = is_voiced ? 0u : (d->unvoiced_run < 0x7FFFFFFFu ? d->unvoiced_run + 1u : d->unvoiced_run);
    d->was_voiced = is_voiced;
    d->onset_scoop_env *= (1.0f - scoop_dec);

    if (fresh_onset && gap_before >= (uint32_t)(0.040f * sr)) d->vib_center = d->pt.midi_note;
    if (is_voiced) {
      /* Vibrato-free centre: slow inside the vibrato range, fast when the singer really changes note */
      float cdev = d->pt.midi_note - d->vib_center;
      if (fabsf(cdev) > 0.9f) d->vc_snap = 1;
      else if (fabsf(cdev) < 0.03f) d->vc_snap = 0;
      d->vib_center += cdev * (d->vc_snap ? vc_fast : vc_slow);
      d->slow_sung_midi += (d->pt.midi_note - d->slow_sung_midi) * (10.0f / sr);
      /* ±0.65 semitone hysteresis prevents 60-cent lead vibrato from flipping diatonic harmony intervals */
      if (fabsf(d->pt.midi_note - (float)d->hyst_sung_int) > 0.65f) {
        int cand = (int)floorf(d->pt.midi_note + 0.5f);
        if (cand != d->land_note) { d->land_note = cand; d->land_cnt = 0; }
        if (fabsf(d->pt.midi_note - (float)cand) < HH_LAND_WIN) d->land_cnt++;
        d->off_cnt++;
        /* landed (25 ms within 15 c of the new note), or clearly away for 160 ms (sung sharp/flat or wide vibrato) */
        if (d->land_cnt >= land_need || d->off_cnt >= off_need) {
          d->hyst_sung_int = cand;
          d->land_cnt = 0; d->off_cnt = 0;
          d->note_avg = d->pt.midi_note; d->ctr_cnt = 0;
        }
      } else {
        d->land_cnt = 0; d->off_cnt = 0;
      }
      /* Wide vibrato never "lands": if the note was taken at a vibrato low/high point, the slow
         average of the pitch shows the real note - follow it once it has sat there for 120 ms */
      d->note_avg += (d->pt.midi_note - d->note_avg) * na_rate;
      int cnote = (int)floorf(d->note_avg + 0.5f);
      if (cnote != d->hyst_sung_int && fabsf(d->note_avg - (float)cnote) < 0.3f) {
        if (++d->ctr_cnt >= (uint32_t)(0.120f * sr)) {
          d->hyst_sung_int = cnote;
          d->ctr_cnt = 0; d->land_cnt = 0; d->off_cnt = 0;
        }
      } else {
        d->ctr_cnt = 0;
      }
    }
    {
      int entering = !hold && d->phrase_age <= phrase_settle && is_voiced &&
                     fabsf(d->pt.midi_note - (float)d->hyst_sung_int) > 0.65f;
      d->enter_gain += ((entering ? 0.0f : 1.0f) - d->enter_gain) * enter_rate;
    }
    float abs_v = fabsf(vocal_mono);
    d->lead_env += (abs_v - d->lead_env) * (abs_v > d->lead_env ? d->k_lead_a : d->k_lead_r);

    /* Determine active chord/key context with Syllable-Locked Chord Latching */
    int active_root = -1, active_qual = 0, use_chord = 0;
    int eff_key = user_key, eff_scale = user_scale;
    if (mode == HH_MODE_AUTO_SIDECHAIN) {
      int raw_valid = (d->cd.chord_root >= 0 && d->cd.chord_conf > 0.22f) ? 1 : 0;
      if (raw_valid) {
        eff_key = d->cd.auto_key;
        eff_scale = d->cd.auto_scale;
        if (!d->latched_valid || !is_voiced || fresh_onset) {
          /* Free to update between syllables or on fresh vowel onset */
          d->latched_root = d->cd.chord_root;
          d->latched_qual = d->cd.chord_qual;
          d->latched_valid = 1;
          d->pending_samples = 0;
        } else if (d->cd.chord_root != d->latched_root || d->cd.chord_qual != d->latched_qual) {
          /* Mid-vowel: only switch if new chord is high-confidence & sustained >180ms */
          if (d->cd.chord_conf > 0.72f) {
            if (d->cd.chord_root == d->pending_root && d->cd.chord_qual == d->pending_qual) {
              if (++d->pending_samples > (int)(0.18f * sr)) {
                d->latched_root = d->pending_root;
                d->latched_qual = d->pending_qual;
                d->pending_samples = 0;
              }
            } else {
              d->pending_root = d->cd.chord_root;
              d->pending_qual = d->cd.chord_qual;
              d->pending_samples = 1;
            }
          } else {
            d->pending_samples = 0;
          }
        } else {
          d->pending_samples = 0;
        }
      }
      if (d->latched_valid) {
        active_root = d->latched_root;
        active_qual = d->latched_qual;
        use_chord = 1;
      }
    } else if (mode == HH_MODE_MIDI_CHORD) {
      if (d->midi_chord_valid) {
        active_root = d->midi_chord_root;
        active_qual = d->midi_chord_qual;
        use_chord = 1;
      }
    }

    /* Render 4 harmony voices */
    float harm_l = 0.0f, harm_r = 0.0f;
    uint16_t cmask_now = use_chord ? hh_chord_mask(active_root, active_qual) : 0;
    int taken[HH_MAX_VOICES];
    int ntaken = 0;

    for (int v = 0; v < HH_MAX_VOICES; v++) {
      int bp = HH_VOICE_PARAM_BASE(v);
      int v_on = (d->p[bp + 0] >= 0.5f) ? 1 : 0;
      int v_int = (int)(d->p[bp + 1] + 0.5f);
      float v_lvl = d->p[bp + 2];
      float v_pan = d->p[bp + 3];
      float v_gen = d->p[bp + 4];
      float v_dly = (d->p[bp + 5] + time_spread * (0.25f * (float)(v + 1)) + d->phrase_dly_ms[v]) * prism_dly_scale;
      float v_hum = d->p[bp + 6] * human_master;
      int lag_s = (int)(v_dly * 0.001f * sr);
      if (lag_s < 0) lag_s = 0;
      if (lag_s > 2000) lag_s = 2000;
      float mn_aligned = d->mn_hist[(d->mn_w - 1u - (uint32_t)lag_s) & 2047u];
      int mn_slip = !isfinite(mn_aligned) || fabsf(mn_aligned - d->slow_sung_midi) > 1.8f;
      float p_tgt = (is_voiced && !mn_slip) ? prism_snap : 0.0f;
      d->prism_env[v] += (p_tgt - d->prism_env[v]) * param_smooth;
      float p_env = d->prism_env[v];

      hh_voice_shifter *vs = &d->voices[v];
      float target_ratio = 1.0f;
      float voice_gate = 0.0f;
      float target_midi_disp = 0.0f;
      float eff_glide = glide_coeff;

      if (mode == HH_MODE_VOCODER_MIDI) {
        hh_midi_slot *ms = &d->midi_slots[v];
        float tgt = (ms->active && v_on) ? ms->velocity : 0.0f;
        ms->env += (tgt - ms->env) * (tgt > ms->env ? voc_att_v[v] : voc_rel);
        ms->smooth_midi += ((float)ms->midi_note - ms->smooth_midi) * midi_glide;
        voice_gate = ms->env;
        eff_glide = voc_ratio_coeff; /* Fast pitch-lock to held MIDI key even when singer leaps! */

        if (voice_gate > 0.0005f) {
          float expr_amt = hh_clampf(voc_expr + d->onset_scoop_env * 0.20f * voc_expr, 0.0f, 1.0f) * (1.0f - p_env);
          float inst_note = (p_env > 0.01f) ? mn_aligned : ((d->pt.midi_note > 24.0f && isfinite(d->pt.midi_note)) ? d->pt.midi_note : 60.0f);
          float ref_note = d->slow_sung_midi * expr_amt + inst_note * (1.0f - expr_amt);
          float st = hh_clampf((ms->smooth_midi + d->pitch_bend_st) - ref_note, -21.0f, 21.0f);
          target_ratio = HH_MEMO(&vs->m_target, st, powf(2.0f, st / 12.0f));
          if (p_env > 0.001f) eff_glide += (prism_glide - eff_glide) * p_env;
          target_midi_disp = (float)ms->midi_note;
        }
      } else {
        /* Smooth Voice On/Off gate (zero burst/click when toggling Voice On!) */
        float tgt_gate = v_on ? 1.0f : 0.0f;
        vs->smooth_gate += (tgt_gate - vs->smooth_gate) * param_smooth;
        voice_gate = vs->smooth_gate;
        if (voice_gate > 0.0002f) {
          float sung = (d->pt.midi_note > 24.0f) ? (float)d->hyst_sung_int : (float)(60 + eff_key);
          int sung_i = (int)floorf(sung + 0.5f);
          if (hold && d->hold_midi[v] > 0.0f) {
            /* Harmony Hold: keep singing the captured note; follow the singer's natural inflection */
            float inst_note = (d->pt.midi_note > 24.0f) ? d->pt.midi_note : sung;
            float ref_note = d->slow_sung_midi * 0.55f + inst_note * 0.45f;
            float st = d->hold_midi[v] - ref_note;
            while (st > 21.0f) st -= 12.0f;
            while (st < -21.0f) st += 12.0f;
            target_ratio = HH_MEMO(&vs->m_target, st, powf(2.0f, st / 12.0f));
            target_midi_disp = d->hold_midi[v];
            eff_glide = voc_ratio_coeff;
            d->vl_waiting[v] = 1;
          } else {
            float st = hh_compute_interval_st(sung, v_int, eff_key, eff_scale, active_root, active_qual, use_chord);
            int leadable = cmask_now && v_int != HH_INT_UNISON && v_int != HH_INT_OCT_UP && v_int != HH_INT_OCT_DOWN;
            int ctx = leadable ? ((((((sung_i * 13 + active_root + 1) * 5 + active_qual) * 16 + v_int) * 21 + vl_bucket) * 12 + eff_key) * HH_SCALE_COUNT + eff_scale) : -2;
            if (ctx != d->vl_key[v] || ctx == -2) {
              int pick = (int)st;
              if (leadable) {
                /* Only voices with a different interval count as collisions; same interval = deliberate double */
                int tk[HH_MAX_VOICES], nt = 0;
                for (int t = 0; t < ntaken; t++) {
                  int u = taken[t] >> 8;
                  if ((int)(d->p[HH_VOICE_PARAM_BASE(u) + 1] + 0.5f) != v_int) tk[nt++] = d->vl_abs[u];
                }
                pick = hh_voice_lead_pick(sung_i, (int)st, cmask_now, d->vl_abs[v], tk, nt, vl_amt);
              }
              d->vl_key[v] = ctx;
              d->vl_st[v] = (float)pick;
              d->vl_abs[v] = sung_i + pick;
            }
            st = d->vl_st[v];
            /* While the singer is between notes (moved but not landed yet), keep the harmony on its
               last note instead of dragging the old interval along into a wrong note
               (octave and unison doubles always follow the singer exactly) */
            float wait_st = (float)d->vl_abs[v] - d->pt.midi_note;
            int doubling = v_int == HH_INT_UNISON || v_int == HH_INT_OCT_UP || v_int == HH_INT_OCT_DOWN;
            if (!doubling && is_voiced && fabsf(d->pt.midi_note - (float)d->hyst_sung_int) > 0.65f &&
                d->vl_abs[v] > 0 && fabsf(wait_st) < 24.0f) {
              target_ratio = HH_MEMO(&vs->m_target, wait_st, powf(2.0f, wait_st / 12.0f));
              eff_glide = voc_ratio_coeff;
              target_midi_disp = (float)d->vl_abs[v];
              if (v_on && ntaken < HH_MAX_VOICES) taken[ntaken++] = (v << 8);
              goto voice_done;
            }
            /* Glide the interval, then take back part of the lead's vibrato at a fast rate so each
               voice keeps a different share of it (55-75% removed at full Humanize) */
            /* Coming off Harmony Hold: go straight to the new note (a clean note change), never
               through the pre-Hold interval on the singer's new pitch, which can be a wrong note */
            if (d->vl_waiting[v]) { if (fabsf(st - d->st_smooth[v]) > 0.5f) d->st_smooth[v] = st; d->vl_waiting[v] = 0; }
            /* Silent while waiting at a phrase start: be on the new interval when it comes in,
               instead of gliding from the last phrase's interval (heard as a sharp/flat slide-in) */
            if (d->enter_gain < 0.5f) d->st_smooth[v] = st;
            d->st_smooth[v] += (st - d->st_smooth[v]) * hh_clampf(glide_coeff * d->phrase_glide_mul[v], 0.0f, 1.0f);
            float dev = 0.0f;
            if (is_voiced && !d->vc_snap) {
              /* only inside the vibrato range: fades out between 0.6 and 0.9 semitones so a jump or a
                 pitch-tracker slip can't bend the harmony */
              float raw = d->vib_center - d->pt.midi_note;
              float a = fabsf(raw);
              float taper = a < 0.6f ? 1.0f : (a > 0.9f ? 0.0f : (0.9f - a) / 0.3f);
              dev = raw * taper;
            }
            float decor = hh_clampf(v_hum, 0.0f, 1.0f) * (HH_DECOR_BASE + 0.065f * (float)v);
            float nat_st = d->st_smooth[v] + decor * dev;
            if (p_env > 0.001f) {
              float target_abs = (d->vl_abs[v] > 0) ? (float)d->vl_abs[v] : (sung + st);
              float prism_st = hh_clampf(target_abs - mn_aligned, -21.0f, 21.0f);
              float final_st = nat_st + (prism_st - nat_st) * p_env;
              target_ratio = HH_MEMO(&vs->m_target, final_st, powf(2.0f, final_st / 12.0f));
              eff_glide = voc_ratio_coeff + (prism_glide - voc_ratio_coeff) * p_env;
            } else {
              target_ratio = HH_MEMO(&vs->m_target, nat_st, powf(2.0f, nat_st / 12.0f));
              eff_glide = voc_ratio_coeff;
            }
            target_midi_disp = ((d->pt.midi_note > 24.0f) ? d->pt.midi_note : sung) + st;
          }
          if (v_on && ntaken < HH_MAX_VOICES) taken[ntaken++] = (v << 8);
          voice_done:;
        }
      }

      if (mode != HH_MODE_VOCODER_MIDI) voice_gate *= d->enter_gain;
      /* Smooth level & pan to eliminate zipper noise on automation */
      vs->smooth_lvl += (v_lvl - vs->smooth_lvl) * param_smooth;
      vs->smooth_pan += (v_pan - vs->smooth_pan) * param_smooth;

      float formant_ratio = HH_MEMO(&vs->m_formant, v_gen, powf(2.0f, v_gen / 24.0f));
      float vsig = 0.0f;
      if (voice_gate > 0.0001f) {
        float vr = vib_rate * (0.91f + 0.06f * (float)v);
        float mod_vib = d->mod_wheel * 22.0f;
        vsig = hh_vs_tick(
          vs, &d->pt,
          target_ratio, formant_ratio, eff_glide, cons_guard,
          v_dly, v_hum * prism_hum_scale, drift_ct * prism_hum_scale,
          vib_depth * prism_hum_scale, mod_vib, vr, voice_gate, sr
        );

        if (mode == HH_MODE_VOCODER_MIDI && voc_synth > 0.005f) {
          hh_midi_slot *ms = &d->midi_slots[v];
          const float car_st = (ms->smooth_midi + d->pitch_bend_st) - 69.0f;
          float f_car = 440.0f * HH_MEMO(&vs->m_car, car_st, powf(2.0f, car_st / 12.0f));
          ms->carrier_ph += f_car / sr;
          if (ms->carrier_ph >= 1.0f) ms->carrier_ph -= 1.0f;
          float saw = (2.0f * ms->carrier_ph - 1.0f) * 0.55f + sinf(2.0f * (float)M_PI * ms->carrier_ph) * 0.45f;
          float car = hh_bq_tick(&ms->carrier_lp, saw) * d->lead_env * 2.2f * voice_gate;
          vsig = vsig * (1.0f - 0.55f * voc_synth) + car * (0.65f * voc_synth);
        }

        vsig *= vs->smooth_lvl;

        float pan_ang = (hh_clampf(vs->smooth_pan, -1.0f, 1.0f) + 1.0f) * 0.25f * (float)M_PI;
        if (!vs->m_pan_c.ok || vs->m_pan_c.k != hh_f2u(pan_ang)) {
          /* cosf + sinf of one angle in one place, as before (the compiler pairs them into one sincos) */
          vs->m_pan_c.k = hh_f2u(pan_ang); vs->m_pan_c.ok = 1;
          vs->m_pan_c.v = cosf(pan_ang); vs->m_pan_s.v = sinf(pan_ang);
        }
        harm_l += vsig * vs->m_pan_c.v;
        harm_r += vsig * vs->m_pan_s.v;
      } else {
        /* Drain delay line cleanly while silent so re-enabling NEVER bursts stale audio! */
        vs->delay_buf[vs->delay_wr] = 0.0f;
        vs->delay_wr = (vs->delay_wr + 1) & HH_VDLY_MASK;
        for (int g = 0; g < HH_MAX_GRAINS; g++) vs->grains[g].active = 0;
      }

      /* Smooth per-voice meter */
      float vr_abs = fabsf(vsig);
      d->tel_voice_rms[v] += (vr_abs - d->tel_voice_rms[v]) * (vr_abs > d->tel_voice_rms[v] ? 0.02f : 0.001f);
      d->tel.voice_midi[v] = target_midi_disp;
      d->tel.voice_active[v] = (voice_gate > 0.02f) ? 1 : 0;
    }

    /* Studio Vocal FX & Space */
    float ol = 0.0f, or_ = 0.0f;
    hh_fx_process_sample(&d->fx, il, ir, harm_l, harm_r, d->p, &ol, &or_);
    out_l[i] = ol;
    out_r[i] = or_;

    /* Telemetry meters */
    d->tel_lead_rms += (abs_v - d->tel_lead_rms) * (abs_v > d->tel_lead_rms ? 0.02f : 0.001f);
    float aol = fabsf(ol), aor = fabsf(or_);
    d->tel_out_l += (aol - d->tel_out_l) * (aol > d->tel_out_l ? 0.02f : 0.001f);
    d->tel_out_r += (aor - d->tel_out_r) * (aor > d->tel_out_r ? 0.02f : 0.001f);
  }

  /* Update telemetry snapshot at end of block */
  d->tel.lead_midi = (d->pt.voicing > 0.30f) ? d->pt.midi_note : 0.0f;
  d->tel.voicing   = d->pt.voicing;
  d->tel.lead_rms  = d->tel_lead_rms;
  d->tel.sc_rms    = d->cd.sc_rms;
  d->tel.out_rms_l = d->tel_out_l;
  d->tel.out_rms_r = d->tel_out_r;
  for (int v = 0; v < HH_MAX_VOICES; v++) d->tel.voice_rms[v] = d->tel_voice_rms[v];
  if (mode == HH_MODE_MIDI_CHORD && d->midi_chord_valid) {
    d->tel.chord_root = d->midi_chord_root;
    d->tel.chord_quality = d->midi_chord_qual;
    d->tel.chord_conf = 1.0f;
  } else {
    d->tel.chord_root = d->cd.chord_root;
    d->tel.chord_quality = d->cd.chord_qual;
    d->tel.chord_conf = d->cd.chord_conf;
  }
  d->tel.detected_key = d->cd.auto_key;
  d->tel.detected_scale = d->cd.auto_scale;
  memcpy(d->tel.midi_held, d->midi_held, 16);
}

/* Main thread: copy a MIDI Program Change's preset name into ui_preset (editor open or not,
   so a song saved right after a Program Change keeps the right name) */
static inline void hh_sync_pc_name(hh_dsp *d) {
  uint32_t pcg = __atomic_load_n(&d->pc_gen, __ATOMIC_ACQUIRE);
  if (pcg == d->pc_seen) return;
  d->pc_seen = pcg;
  int idx = __atomic_load_n(&d->pc_loaded, __ATOMIC_RELAXED);
  if (idx >= 0 && idx < HH_NUM_PRESETS) {
    snprintf(d->ui_preset, sizeof d->ui_preset, "b:%s", hh_presets[idx].name);
    d->ui_preset_gen++;
  }
}

#endif /* HH_CORE_H */
