/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 Dr. Trance and hypnomix contributors */
/*
 * HypnoAmp — Real-time-safe Neural Amp & Cabinet IR DSP Core (C11, zero dependencies).
 *
 * Philosophy: Human-first guitar, bass & acoustic tone modeling that preserves
 * pick dynamics, touch sensitivity, and organic power-amp sag.
 *
 * Signal flow (per sample, strictly block-size invariant):
 *   Input sanitize -> Input trim -> Human Touch / Sag envelopes
 *   -> EITHER the built-in analog preamp (pre-HPF, bright, 4x-oversampled tube stage,
 *      interstage HPF, Miller LPF), optionally shaped by a .nam tone profile,
 *      OR genuine neural inference of a .nam capture (Linear / LSTM / WaveNet)
 *   -> 3-band tone stack + Presence -> power-amp sag stage (4x oversampled)
 *   -> stereo/mono cabinet IR convolver (wet/dry) -> master + soft clip -> A/B bypass.
 *
 * ---- Thread contract ------------------------------------------------------------
 *  Control thread (UI / worker; callers must serialise these calls themselves):
 *      hx_amp_set_*, hx_amp_load_*, hx_amp_unload_nam, hx_amp_get_*, hx_amp_collect.
 *      These may allocate. New cabs and models are built completely on this thread
 *      and are then handed over with one atomic pointer swap.
 *  Audio thread:
 *      hx_amp_process_*, hx_amp_reset. Never allocate, free, lock or wait. A swapped
 *      cab/model is crossfaded in; the outgoing one stays alive until its fade has
 *      finished and is then handed back for the control thread to free.
 *  Only while audio is stopped:
 *      hx_amp_init, hx_amp_destroy, hx_amp_set_sample_rate, hx_amp_prime.
 */

#ifndef HX_HYPNOAMP_CORE_H
#define HX_HYPNOAMP_CORE_H

#include <stddef.h>
#include <stdint.h>

/*
 * HX_AMP_API marks every public function.
 *   HX_AMP_BUILD_SHARED  defined while the shared library itself is compiled
 *   HX_AMP_USE_SHARED    defined by programs that link to that library (needed on Windows only)
 * Define neither for the static library or when compiling the source into a program.
 */
#if defined(_WIN32) || defined(__CYGWIN__)
#if defined(HX_AMP_BUILD_SHARED)
#define HX_AMP_API __declspec(dllexport)
#elif defined(HX_AMP_USE_SHARED)
#define HX_AMP_API __declspec(dllimport)
#else
#define HX_AMP_API
#endif
#elif defined(__GNUC__) || defined(__clang__)
#define HX_AMP_API __attribute__((visibility("default")))
#else
#define HX_AMP_API
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define HX_AMP_ABI_VERSION       2

#define HX_AMP_REF_SR            48000.0f
#define HX_AMP_MIN_SR            8000.0f
#define HX_AMP_MAX_SR            384000.0f
#define HX_AMP_REF_IR_LEN        2048u   /* IR length limit at 48 kHz (42.7 ms) */
#define HX_AMP_MAX_IR_LEN        8192u   /* same limit at 192 kHz; hard cap in taps */
#define HX_AMP_MAX_NAM_WEIGHTS   16384u  /* a "standard" WaveNet capture has 13,802 */
#define HX_AMP_MAX_NAM_ARRAYS    4u
#define HX_AMP_MAX_NAM_DILATIONS 32u
#define HX_AMP_MAX_JSON_DEPTH    32
#define HX_AMP_STR_CAP           96u

typedef enum {
  HX_NAM_ARCH_NONE = 0,
  HX_NAM_ARCH_WAVENET = 1,
  HX_NAM_ARCH_LSTM = 2,
  HX_NAM_ARCH_CONVNET = 3,
  HX_NAM_ARCH_LINEAR = 4,
  HX_NAM_ARCH_UNKNOWN = 5
} hx_nam_arch_t;

/* How a loaded .nam is actually rendered. The UI badge must follow this value. */
typedef enum {
  HX_NAM_MODE_NONE = 0,
  HX_NAM_MODE_NEURAL = 1,      /* every weight runs through the real network */
  HX_NAM_MODE_TONE_PROFILE = 2 /* built-in analog preamp steered by the file's statistics */
} hx_nam_mode_t;

typedef enum {
  HX_AMP_RIG_CLEAN_TWIN = 0,
  HX_AMP_RIG_EDGE_TWEED = 1,
  HX_AMP_RIG_BRITISH_CRUNCH = 2,
  HX_AMP_RIG_MODERN_HIGH_GAIN = 3,
  HX_AMP_RIG_WARM_BASS_DI = 4,
  HX_AMP_RIG_ACOUSTIC_MIC = 5,
  HX_AMP_RIG_COUNT
} hx_amp_rig_id_t;

typedef enum {
  HX_AMP_CAB_OFF = 0,
  HX_AMP_CAB_1X12_OPEN = 1,
  HX_AMP_CAB_2X12_VINTAGE = 2,
  HX_AMP_CAB_4X12_GREENBACK = 3,
  HX_AMP_CAB_4X12_MODERN = 4,
  HX_AMP_CAB_1X15_BASS = 5,
  HX_AMP_CAB_ACOUSTIC_MIC = 6,
  HX_AMP_CAB_COUNT
} hx_amp_cab_id_t;

typedef struct {
  int valid;
  hx_nam_arch_t architecture;
  hx_nam_mode_t mode;
  char mode_reason[HX_AMP_STR_CAP]; /* why a file is a tone profile ("" when neural) */
  char version[32];
  char name[HX_AMP_STR_CAP];
  char modeled_by[HX_AMP_STR_CAP];
  char gear_make[HX_AMP_STR_CAP];
  char gear_model[HX_AMP_STR_CAP];
  char gear_type[32];
  char tone_type[32];

  float sample_rate;
  float input_level_dbu;
  float output_level_dbu;
  float loudness_db;
  int has_loudness;
  float meta_gain;

  /* Architecture config summary (num_layers = layer arrays for WaveNet) */
  uint32_t num_layers;
  uint32_t hidden_size;
  uint32_t channels;
  uint32_t kernel_size;

  uint32_t total_weights;
  uint32_t stored_weights;

  /* Weight statistics that steer the tone-profile mode */
  float weight_rms;
  float weight_bias;
  float drive_scale;
} hx_nam_info_t;

typedef struct {
  uint32_t input_size, condition_size, head_size, channels, kernel_size;
  uint32_t num_dilations;
  uint32_t dilations[HX_AMP_MAX_NAM_DILATIONS];
  int activation; /* internal id, 0 = missing or unsupported */
  int gated;
  int head_bias;
} hx_nam_array_cfg_t;

/* Fully parsed .nam file (large: keep it on the heap or in static storage). */
typedef struct {
  hx_nam_info_t info;
  hx_nam_array_cfg_t arrays[HX_AMP_MAX_NAM_ARRAYS];
  uint32_t input_size;
  uint32_t receptive_field;
  int has_bias;
  int config_unsupported; /* config used a feature the inference engine does not know */
  float weights[HX_AMP_MAX_NAM_WEIGHTS];
} hx_nam_model_t;

typedef struct {
  float gain;          /* 0.0 .. 1.0 (0.5 = capture's own level when a neural capture runs) */
  float bass;          /* 0.0 .. 1.0 (0.5 = flat) */
  float mid;           /* 0.0 .. 1.0 (0.5 = flat) */
  float treble;        /* 0.0 .. 1.0 (0.5 = flat) */
  float presence;      /* 0.0 .. 1.0 (0.5 = flat) */
  float master;        /* 0.0 .. 1.0 */
  float sag;           /* 0.0 .. 1.0 — Human Touch / Power-Amp Sag */
  float cab_mix;       /* 0.0 .. 1.0 */
  float input_trim_db; /* -18.0 .. +18.0 dB */
  int bypass;          /* 0 = active, 1 = click-free bypass */
} hx_amp_params_t;

typedef struct {
  float b0, b1, b2, a1, a2;
  float z1[2], z2[2];
  float k_fs, k_f, k_q, k_g;
  int k_type;
  int kok;
} hx_amp_bq_t;

/* 4x oversampler: two cascaded polyphase allpass halfband stages, up and down. */
typedef struct {
  float up_a[10], up_b[6], dn_a[10], dn_b[6];
  float last; /* previous 4x-rate sample, for the integrating shaper */
} hx_amp_os4_t;

/* Immutable once published (built on the control thread, private to the .c file). */
typedef struct hx_amp_ir hx_amp_ir_t;
typedef struct hx_amp_model hx_amp_model_t;
typedef struct hx_amp_ir_src hx_amp_ir_src_t;

typedef struct {
  hx_amp_params_t params;
  hx_amp_rig_id_t rig;
} hx_amp_snapshot_t;

typedef struct {
  /* Every sample is stored twice, `ring` apart, so each FIR reads one contiguous run. */
  float hist_l[2u * HX_AMP_MAX_IR_LEN];
  float hist_r[2u * HX_AMP_MAX_IR_LEN];
  uint32_t ring; /* power of two for the current sample rate */
  uint32_t write_pos;
  hx_amp_ir_t *active;
  hx_amp_ir_t *prev; /* outgoing IR, alive until xfade_pos reaches 1 */
  float xfade_pos;
  float xfade_step;
} hx_amp_convolver_t;

typedef struct {
  /* ---- Control-thread state ---- */
  float sample_rate; /* changes only while audio is stopped */
  hx_amp_rig_id_t rig_id;
  hx_amp_cab_id_t cab_id;
  hx_amp_params_t target;
  hx_nam_model_t *nam_src;   /* parsed file, kept to rebuild after a sample-rate change */
  hx_amp_ir_src_t *ir_src;   /* IR at its native rate, same purpose */
  hx_amp_ir_t *ctl_ir;       /* most recently published IR (read-only) */
  int snap_back;

  /* ---- Lock-free handoff ---- */
  void *volatile mail_model;   /* control -> audio, newest wins */
  void *volatile mail_ir;      /* control -> audio, newest wins */
  void *volatile mail_retired; /* audio -> control, finished objects to free */
  hx_amp_snapshot_t snaps[3];  /* triple buffer: parameters are always seen as one set */
  volatile int32_t snap_middle;
  volatile int32_t meter_sag_bits;
  volatile int32_t meter_touch_bits;

  /* ---- Audio-thread state ---- */
  int snap_front;
  hx_amp_params_t live;
  hx_amp_model_t *mdl;      /* NULL = built-in preamp only */
  hx_amp_model_t *mdl_prev; /* outgoing model, alive until mdl_xf reaches 1 */
  float mdl_xf;
  float mdl_xf_step;
  void *retire_list;
  uint32_t ctl_phase;

  /* Per-sample smoothing coefficients for the current sample rate */
  float c_param, c_param_ctl, c_bypass, c_fast_atk, c_fast_rel, c_slow_atk, c_slow_rel, c_dc;

  float sm_gain, sm_bass, sm_mid, sm_treble, sm_presence;
  float sm_master, sm_sag, sm_cab_mix, sm_input_trim, sm_neural_in;
  float sm_bypass_wet; /* 1.0 = active, 0.0 = bypassed */
  float tgt_input_trim, tgt_neural_in;
  /* .nam tone-profile steering of the analog preamp (1, 0, 1 = no profile) */
  float tgt_prof_drive, tgt_prof_asym, tgt_prof_out;
  float sm_prof_drive, sm_prof_asym, sm_prof_out;

  /* Rig voicing (smoothed per sample for click-free rig swaps) */
  float tgt_drive_mult, tgt_asym, tgt_hpf_hz, tgt_lpf_hz, tgt_mid_hz, tgt_bright_db, tgt_output_comp;
  float sm_drive_mult, sm_asym, sm_hpf_hz, sm_lpf_hz, sm_mid_hz, sm_bright_db, sm_output_comp;

  hx_amp_bq_t pre_hpf, bright_shelf, interstage_hpf, miller_lpf;
  hx_amp_bq_t eq_bass, eq_mid, eq_treble, eq_presence;
  hx_amp_os4_t os_pre[2], os_power[2], os_master[2];

  float env_fast, env_slow, sag_gain_state;
  float dc_x1[2], dc_y1[2];

  hx_amp_convolver_t cab;
} hx_hypnoamp_t;

/* Names & presets */
HX_AMP_API int hx_amp_abi_version(void);
HX_AMP_API void hx_amp_default_params(hx_amp_params_t *out);
HX_AMP_API void hx_amp_rig_preset_params(hx_amp_rig_id_t rig, hx_amp_params_t *out, hx_amp_cab_id_t *out_cab);
HX_AMP_API const char *hx_amp_rig_name(hx_amp_rig_id_t rig);
HX_AMP_API const char *hx_amp_cab_name(hx_amp_cab_id_t cab);
HX_AMP_API const char *hx_nam_arch_name(hx_nam_arch_t arch);

/*
 * Lifecycle. hx_amp_init() treats *amp as raw memory; pair it with hx_amp_destroy().
 * hx_amp_create()/hx_amp_free() do the same for a heap instance (handy for bindings).
 * Functions returning int give 0 on success and a negative value on failure.
 */
HX_AMP_API int hx_amp_init(hx_hypnoamp_t *amp, float sample_rate);
HX_AMP_API void hx_amp_destroy(hx_hypnoamp_t *amp);
HX_AMP_API hx_hypnoamp_t *hx_amp_create(float sample_rate);
HX_AMP_API void hx_amp_free(hx_hypnoamp_t *amp);
HX_AMP_API void hx_amp_reset(hx_hypnoamp_t *amp);
HX_AMP_API int hx_amp_set_sample_rate(hx_hypnoamp_t *amp, float sample_rate);
/* Apply every pending change at once, without fades (offline rendering, before playback). */
HX_AMP_API void hx_amp_prime(hx_hypnoamp_t *amp);
/* Free objects the audio thread has finished with. Loaders call it for you. */
HX_AMP_API void hx_amp_collect(hx_hypnoamp_t *amp);

/* Parameter & preset control (click-free smoothed transitions) */
HX_AMP_API void hx_amp_set_params(hx_hypnoamp_t *amp, const hx_amp_params_t *params);
HX_AMP_API void hx_amp_set_rig(hx_hypnoamp_t *amp, hx_amp_rig_id_t rig, int load_default_params);
HX_AMP_API void hx_amp_set_bypass(hx_hypnoamp_t *amp, int bypass);
HX_AMP_API void hx_amp_get_meters(const hx_hypnoamp_t *amp, float *sag_db, float *touch_clean);

/*
 * Cabinet IRs. Every IR keeps its own sample rate and is resampled to the engine rate,
 * both here and again in hx_amp_set_sample_rate(). The mono/stereo variants take samples
 * that are already at the current engine rate.
 */
HX_AMP_API int hx_amp_load_builtin_cab(hx_hypnoamp_t *amp, hx_amp_cab_id_t cab);
HX_AMP_API int hx_amp_load_ir(hx_hypnoamp_t *amp, const float *ir_l, const float *ir_r, uint32_t len,
                   float ir_sample_rate, int normalize);
HX_AMP_API int hx_amp_load_ir_mono(hx_hypnoamp_t *amp, const float *ir, uint32_t len, int normalize);
HX_AMP_API int hx_amp_load_ir_stereo(hx_hypnoamp_t *amp, const float *ir_l, const float *ir_r, uint32_t len, int normalize);
HX_AMP_API int hx_amp_load_ir_wav_bytes(hx_hypnoamp_t *amp, const uint8_t *wav_data, size_t wav_len,
                             int normalize, char *err_buf, size_t err_cap);
/* Copy the most recently loaded IR (at the engine rate); returns its length in taps. */
HX_AMP_API uint32_t hx_amp_get_ir(const hx_hypnoamp_t *amp, float *out_l, float *out_r, uint32_t cap, int *stereo);

/* Neural Amp Modeler (.nam) files */
HX_AMP_API int hx_parse_double_c_locale(const char *s, size_t len, double *out);
HX_AMP_API int hx_nam_parse_json(const char *json_str, size_t json_len, hx_nam_model_t *out,
                      char *err_buf, size_t err_cap);
/* Validate only: returns an hx_nam_mode_t value (> 0), or a negative error. */
HX_AMP_API int hx_nam_describe(const char *json_str, size_t json_len, char *err_buf, size_t err_cap);
HX_AMP_API int hx_amp_load_nam_json(hx_hypnoamp_t *amp, const char *json_str, size_t json_len,
                         char *err_buf, size_t err_cap);
HX_AMP_API void hx_amp_unload_nam(hx_hypnoamp_t *amp);
/* Metadata of the loaded .nam, or NULL. Valid until the next load/unload. */
HX_AMP_API const hx_nam_info_t *hx_amp_get_nam_info(const hx_hypnoamp_t *amp);
/*
 * Delay of the amp in samples, for the host's delay compensation. 0, unless a neural capture is
 * converted to a different project rate. Ask again after loading, unloading or a rate change.
 * The bypassed signal is not delayed.
 */
HX_AMP_API uint32_t hx_amp_get_latency(const hx_hypnoamp_t *amp);

/*
 * The neural stage on its own, exactly as the amp runs it (mono, model's own scaling, no
 * tone stack). Returns NULL when the file cannot be run neurally.
 */
HX_AMP_API hx_amp_model_t *hx_amp_model_create(const hx_nam_model_t *nam, float engine_sample_rate);
HX_AMP_API void hx_amp_model_free(hx_amp_model_t *model);
HX_AMP_API void hx_amp_model_process(hx_amp_model_t *model, const float *in, float *out, uint32_t num_frames);

/* Real-time-safe audio processing (block-size invariant, FTZ-guarded, NaN-safe) */
HX_AMP_API void hx_amp_process_mono(hx_hypnoamp_t *amp, const float *in, float *out, uint32_t num_frames);
HX_AMP_API void hx_amp_process_stereo(hx_hypnoamp_t *amp,
                           const float *in_l, const float *in_r,
                           float *out_l, float *out_r,
                           uint32_t num_frames);

#ifdef __cplusplus
}
#endif

#endif /* HX_HYPNOAMP_CORE_H */
