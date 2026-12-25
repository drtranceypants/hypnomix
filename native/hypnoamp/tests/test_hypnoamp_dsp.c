/* SPDX-License-Identifier: MIT
 * Copyright (c) 2026 Dr. Trance and hypnomix contributors */
/*
 * HypnoAmp DSP Core Unit Tests (strict C11: -O3 -Wall -Wextra -Werror -std=c11)
 *
 * Every check uses HX_CHECK, which is never compiled out (assert() vanishes under NDEBUG).
 * Build with -DHX_TEST_PTHREADS to add the two-thread handoff stress test (POSIX only).
 */

#include "hx_hypnoamp_core.h"

#include <locale.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef HX_TEST_PTHREADS
#include <pthread.h>
#endif

#define HX_CHECK(cond, msg)                                                        \
  do {                                                                             \
    if (!(cond)) {                                                                 \
      fprintf(stderr, "[FAIL] %s:%d %s (%s)\n", __FILE__, __LINE__, (msg), #cond); \
      exit(1);                                                                     \
    }                                                                              \
  } while (0)

#define TEST_SR 48000.0f
#define TEST_PI 3.14159265358979323846f
#define TEST_PI_D 3.14159265358979323846

/* Bit patterns: the INFINITY / NAN macros trip constant-arithmetic warnings on MSVC. */
static float float_from_bits(uint32_t bits) {
  float f;
  memcpy(&f, &bits, sizeof(f));
  return f;
}

static hx_hypnoamp_t *new_amp(float sr) {
  hx_hypnoamp_t *amp = hx_amp_create(sr);
  HX_CHECK(amp != NULL, "amp allocation");
  return amp;
}

static float *new_buf(size_t n) {
  float *b = (float *)calloc(n, sizeof(float));
  HX_CHECK(b != NULL, "buffer allocation");
  return b;
}

static void write_u16_le(uint8_t *p, uint16_t v) {
  p[0] = (uint8_t)(v & 0xFFu);
  p[1] = (uint8_t)((v >> 8) & 0xFFu);
}

static void write_u32_le(uint8_t *p, uint32_t v) {
  p[0] = (uint8_t)(v & 0xFFu);
  p[1] = (uint8_t)((v >> 8) & 0xFFu);
  p[2] = (uint8_t)((v >> 16) & 0xFFu);
  p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static size_t build_test_wav_pcm16(uint8_t *buf, size_t cap, uint16_t ch, uint32_t sr,
                                   const float *l, const float *r, uint32_t frames) {
  const uint32_t data_bytes = frames * ch * 2u;
  const size_t total = 44u + data_bytes;
  HX_CHECK(total <= cap, "test WAV fits");
  memcpy(buf + 0, "RIFF", 4);
  write_u32_le(buf + 4, (uint32_t)(total - 8u));
  memcpy(buf + 8, "WAVE", 4);
  memcpy(buf + 12, "fmt ", 4);
  write_u32_le(buf + 16, 16u);
  write_u16_le(buf + 20, 1u); /* PCM */
  write_u16_le(buf + 22, ch);
  write_u32_le(buf + 24, sr);
  write_u32_le(buf + 28, sr * ch * 2u);
  write_u16_le(buf + 32, (uint16_t)(ch * 2u));
  write_u16_le(buf + 34, 16u);
  memcpy(buf + 36, "data", 4);
  write_u32_le(buf + 40, data_bytes);
  uint8_t *p = buf + 44;
  for (uint32_t i = 0; i < frames; ++i) {
    float vl = l[i];
    if (vl > 0.999f) vl = 0.999f;
    if (vl < -0.999f) vl = -0.999f;
    int16_t s0 = (int16_t)(vl * 32767.0f);
    write_u16_le(p, (uint16_t)s0);
    p += 2;
    if (ch == 2u) {
      float vr = r[i];
      if (vr > 0.999f) vr = 0.999f;
      if (vr < -0.999f) vr = -0.999f;
      int16_t s1 = (int16_t)(vr * 32767.0f);
      write_u16_le(p, (uint16_t)s1);
      p += 2;
    }
  }
  return total;
}

static size_t build_test_wav_f32(uint8_t *buf, size_t cap, uint32_t sr,
                                 const float *l, uint32_t frames) {
  const uint32_t data_bytes = frames * 4u;
  const size_t total = 44u + data_bytes;
  HX_CHECK(total <= cap, "test WAV fits");
  memcpy(buf + 0, "RIFF", 4);
  write_u32_le(buf + 4, (uint32_t)(total - 8u));
  memcpy(buf + 8, "WAVE", 4);
  memcpy(buf + 12, "fmt ", 4);
  write_u32_le(buf + 16, 16u);
  write_u16_le(buf + 20, 3u); /* IEEE float */
  write_u16_le(buf + 22, 1u);
  write_u32_le(buf + 24, sr);
  write_u32_le(buf + 28, sr * 4u);
  write_u16_le(buf + 32, 4u);
  write_u16_le(buf + 34, 32u);
  memcpy(buf + 36, "data", 4);
  write_u32_le(buf + 40, data_bytes);
  for (uint32_t i = 0; i < frames; ++i) {
    uint32_t u = 0u;
    memcpy(&u, &l[i], 4u);
    write_u32_le(buf + 44 + i * 4u, u);
  }
  return total;
}

static void check_clean_audio(const float *buf, uint32_t n) {
  for (uint32_t i = 0; i < n; ++i) {
    float v = buf[i];
    HX_CHECK(isfinite(v), "finite output");
    HX_CHECK(v >= -2.0f && v <= 2.0f, "bounded output");
    HX_CHECK(v == 0.0f || fabsf(v) >= 1.0e-24f, "no subnormals");
  }
}

/* 1. NaN / Inf / subnormal / extreme spike safety */
static void test_nan_inf_subnormal_safety(void) {
  hx_hypnoamp_t *amp = new_amp(TEST_SR);

  float in_l[256], in_r[256], out_l[256], out_r[256];
  const float pos_inf = float_from_bits(0x7F800000u);
  const float neg_inf = float_from_bits(0xFF800000u);
  const float qnan = float_from_bits(0x7FC00000u);

  for (int rig = 0; rig < HX_AMP_RIG_COUNT; ++rig) {
    hx_amp_set_rig(amp, (hx_amp_rig_id_t)rig, 1);
    for (uint32_t i = 0; i < 256u; ++i) {
      if (i % 16u == 0u) { in_l[i] = qnan; in_r[i] = pos_inf; }
      else if (i % 16u == 1u) { in_l[i] = neg_inf; in_r[i] = qnan; }
      else if (i % 16u == 2u) { in_l[i] = 1.0e-40f; in_r[i] = -1.0e-42f; }
      else if (i % 16u == 3u) { in_l[i] = 1.0e12f; in_r[i] = -1.0e12f; }
      else {
        in_l[i] = 0.25f * sinf(2.0f * TEST_PI * 220.0f * (float)i / TEST_SR);
        in_r[i] = 0.25f * cosf(2.0f * TEST_PI * 330.0f * (float)i / TEST_SR);
      }
    }
    hx_amp_process_stereo(amp, in_l, in_r, out_l, out_r, 256u);
    check_clean_audio(out_l, 256u);
    check_clean_audio(out_r, 256u);

    /* Verify amp recovers cleanly on normal sine signal after poison input */
    float energy = 0.0f;
    for (uint32_t i = 0; i < 256u; ++i) {
      in_l[i] = 0.3f * sinf(2.0f * TEST_PI * 440.0f * (float)i / TEST_SR);
      in_r[i] = in_l[i];
    }
    hx_amp_process_stereo(amp, in_l, in_r, out_l, out_r, 256u);
    check_clean_audio(out_l, 256u);
    check_clean_audio(out_r, 256u);
    for (uint32_t i = 0; i < 256u; ++i) energy += out_l[i] * out_l[i];
    HX_CHECK(energy > 0.01f, "recovers after bad input");
  }
  hx_amp_free(amp);
  printf("[PASS] test_nan_inf_subnormal_safety\n");
}

/* 2. Block-size invariance: 32 vs 128 vs 512 frames */
static void test_block_size_invariance(void) {
  enum { TOTAL = 2048 };
  float in_l[TOTAL], in_r[TOTAL];
  for (uint32_t i = 0; i < TOTAL; ++i) {
    float env = (i < 1024u) ? 0.12f : 0.60f;
    in_l[i] = env * (0.7f * sinf(2.0f * TEST_PI * 196.0f * (float)i / TEST_SR) +
                     0.3f * sinf(2.0f * TEST_PI * 588.0f * (float)i / TEST_SR));
    in_r[i] = env * (0.6f * sinf(2.0f * TEST_PI * 246.94f * (float)i / TEST_SR) +
                     0.4f * cosf(2.0f * TEST_PI * 493.88f * (float)i / TEST_SR));
  }

  const uint32_t blocks[3] = {32u, 128u, 512u};
  float out_l[3][TOTAL], out_r[3][TOTAL];

  for (int b = 0; b < 3; ++b) {
    hx_hypnoamp_t *amp = new_amp(TEST_SR);
    hx_amp_set_rig(amp, HX_AMP_RIG_BRITISH_CRUNCH, 1);
    const uint32_t bs = blocks[b];
    for (uint32_t off = 0; off < TOTAL; off += bs) {
      hx_amp_process_stereo(amp, in_l + off, in_r + off, out_l[b] + off, out_r[b] + off, bs);
    }
    check_clean_audio(out_l[b], TOTAL);
    check_clean_audio(out_r[b], TOTAL);
    hx_amp_free(amp);
  }

  float max_diff = 0.0f;
  for (int b = 1; b < 3; ++b) {
    for (uint32_t i = 0; i < TOTAL; ++i) {
      float dl = fabsf(out_l[b][i] - out_l[0][i]);
      float dr = fabsf(out_r[b][i] - out_r[0][i]);
      if (dl > max_diff) max_diff = dl;
      if (dr > max_diff) max_diff = dr;
    }
  }
  HX_CHECK(max_diff < 1.0e-5f, "block size must not matter");
  printf("[PASS] test_block_size_invariance (max_diff=%.8f across 32/128/512)\n", (double)max_diff);
}

/* 3. Click-free bypass & preset switching */
static void test_click_free_bypass_and_presets(void) {
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  hx_amp_set_rig(amp, HX_AMP_RIG_MODERN_HIGH_GAIN, 1);

  enum { SEG = 2048 };
  float *in = new_buf(SEG * 4u), *out = new_buf(SEG * 4u);
  for (uint32_t i = 0; i < SEG * 4u; ++i) {
    in[i] = 0.25f * sinf(2.0f * TEST_PI * 220.0f * (float)i / TEST_SR);
  }

  /* Segment 0: active Modern High-Gain */
  hx_amp_process_mono(amp, in, out, SEG);
  /* Segment 1: toggle bypass ON mid-signal */
  hx_amp_set_bypass(amp, 1);
  hx_amp_process_mono(amp, in + SEG, out + SEG, SEG);
  /* Segment 2: toggle bypass OFF mid-signal */
  hx_amp_set_bypass(amp, 0);
  hx_amp_process_mono(amp, in + SEG * 2, out + SEG * 2, SEG);
  /* Segment 3: switch preset to Clean Twin mid-signal */
  hx_amp_set_rig(amp, HX_AMP_RIG_CLEAN_TWIN, 1);
  hx_amp_process_mono(amp, in + SEG * 3, out + SEG * 3, SEG);

  check_clean_audio(out, SEG * 4u);

  /* Check boundary step transitions (no hard pop/click at switch points) */
  const uint32_t boundaries[3] = {SEG, SEG * 2u, SEG * 3u};
  for (int k = 0; k < 3; ++k) {
    uint32_t idx = boundaries[k];
    float step = fabsf(out[idx] - out[idx - 1u]);
    HX_CHECK(step < 0.15f, "no click at the switch");
  }

  /* By the end of bypassed segment 1, output must closely match dry input */
  float max_bypass_err = 0.0f;
  for (uint32_t i = SEG * 2u - 128u; i < SEG * 2u; ++i) {
    float err = fabsf(out[i] - in[i]);
    if (err > max_bypass_err) max_bypass_err = err;
  }
  HX_CHECK(max_bypass_err < 0.005f, "bypass is dry");
  free(in);
  free(out);
  hx_amp_free(amp);
  printf("[PASS] test_click_free_bypass_and_presets (bypass_err=%.6f)\n", (double)max_bypass_err);
}

/* 4. .nam JSON loader validation (WaveNet, LSTM, Linear + malformed rejection) */
static void test_nam_json_loader(void) {
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  char err[128] = {0};

  const char *wavenet_json =
      "{"
      "  \"version\": \"0.5.4\","
      "  \"architecture\": \"WaveNet\","
      "  \"sample_rate\": 48000,"
      "  \"config\": {"
      "    \"layers\": ["
      "      {\"channels\": 16, \"kernel_size\": 3, \"dilations\": [1, 2, 4]},"
      "      {\"channels\": 8, \"kernel_size\": 3, \"dilations\": [1, 2]}"
      "    ]"
      "  },"
      "  \"metadata\": {"
      "    \"name\": \"Boutique Tweed Deluxe\","
      "    \"modeled_by\": \"Tone3000 Community\","
      "    \"gear_make\": \"Fender\","
      "    \"gear_model\": \"5E3 Deluxe\","
      "    \"gear_type\": \"amp\","
      "    \"tone_type\": \"edge_of_breakup\","
      "    \"input_level_dbu\": 12.0,"
      "    \"output_level_dbu\": 12.5,"
      "    \"loudness\": -16.2,"
      "    \"gain\": 0.45"
      "  },"
      "  \"weights\": [0.12, -0.34, 0.56, -0.08, 0.22, -0.19, 0.41, -0.27, 0.15, -0.05, 0.33, -0.11]"
      "}";

  int rc = hx_amp_load_nam_json(amp, wavenet_json, strlen(wavenet_json), err, sizeof(err));
  HX_CHECK(rc == 0, "valid file loads");
  HX_CHECK(hx_amp_get_nam_info(amp) != NULL, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->architecture == HX_NAM_ARCH_WAVENET, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->num_layers == 2u, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->total_weights == 12u, "unexpected result");
  HX_CHECK(strcmp(hx_amp_get_nam_info(amp)->gear_make, "Fender") == 0, "unexpected result");
  HX_CHECK(strcmp(hx_amp_get_nam_info(amp)->gear_model, "5E3 Deluxe") == 0, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->weight_rms > 0.1f, "unexpected result");

  /* Process audio through loaded WaveNet .nam */
  float in[512], out[512];
  for (uint32_t i = 0; i < 512u; ++i) {
    in[i] = 0.35f * sinf(2.0f * TEST_PI * 196.0f * (float)i / TEST_SR);
  }
  hx_amp_process_mono(amp, in, out, 512u);
  check_clean_audio(out, 512u);

  /* Valid Linear .nam */
  const char *linear_json =
      "{\"version\":\"0.5.4\",\"architecture\":\"Linear\",\"weights\":[0.5, 0.25, -0.125]}";
  rc = hx_amp_load_nam_json(amp, linear_json, strlen(linear_json), err, sizeof(err));
  HX_CHECK(rc == 0, "valid file loads");
  HX_CHECK(hx_amp_get_nam_info(amp)->architecture == HX_NAM_ARCH_LINEAR, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->stored_weights == 3u, "unexpected result");

  /* Valid LSTM .nam */
  const char *lstm_json =
      "{\"version\":\"0.5.4\",\"architecture\":\"LSTM\",\"config\":{\"hidden_size\":16,\"num_layers\":2},"
      "\"weights\":[0.1, -0.2, 0.3, -0.15, 0.05, 0.25]}";
  rc = hx_amp_load_nam_json(amp, lstm_json, strlen(lstm_json), err, sizeof(err));
  HX_CHECK(rc == 0, "valid file loads");
  HX_CHECK(hx_amp_get_nam_info(amp)->architecture == HX_NAM_ARCH_LSTM, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->hidden_size == 16u, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->num_layers == 2u, "unexpected result");

  /* Malformed / invalid .nam payloads must fail cleanly and NOT clobber loaded LSTM */
  const char *bad_cases[] = {
    "",
    "{",
    "{}",
    "{\"version\":\"0.5.4\",\"architecture\":\"WaveNet\",\"weights\":[]}",
    "{\"version\":\"0.5.4\",\"architecture\":\"BogusNet\",\"weights\":[0.1]}",
    "{\"version\":\"0.5.4\",\"architecture\":\"WaveNet\",\"weights\":[NaN]}",
    "{\"version\":\"0.5.4\",\"architecture\":\"WaveNet\"}",
    "{\"version\":\"0.5.4\",\"architecture\":\"WaveNet\",\"weights\":[0.1]} trailing"
  };
  for (size_t i = 0; i < sizeof(bad_cases) / sizeof(bad_cases[0]); ++i) {
    err[0] = '\0';
    rc = hx_amp_load_nam_json(amp, bad_cases[i], strlen(bad_cases[i]), err, sizeof(err));
    HX_CHECK(rc != 0, "bad file is refused");
    HX_CHECK(err[0] != '\0', "refusal explains itself");
  }
  /* Previous valid LSTM model must remain intact */
  HX_CHECK(hx_amp_get_nam_info(amp) != NULL, "unexpected result");
  HX_CHECK(hx_amp_get_nam_info(amp)->architecture == HX_NAM_ARCH_LSTM, "unexpected result");

  hx_amp_unload_nam(amp);
  HX_CHECK(hx_amp_get_nam_info(amp) == NULL, "unexpected result");
  hx_amp_free(amp);
  printf("[PASS] test_nam_json_loader\n");
}

/* 5. IR impulse accuracy & WAV byte-stream loader */
static void test_ir_impulse_accuracy(void) {
  hx_hypnoamp_t *amp_a = new_amp(TEST_SR);
  hx_hypnoamp_t *amp_b = new_amp(TEST_SR);
  hx_amp_set_rig(amp_a, HX_AMP_RIG_ACOUSTIC_MIC, 1);
  hx_amp_set_rig(amp_b, HX_AMP_RIG_ACOUSTIC_MIC, 1);

  float ir_zero[64] = {0};
  float ir_delay[64] = {0};
  ir_zero[0] = 1.0f;
  ir_delay[24] = 1.0f;

  HX_CHECK(hx_amp_load_ir_mono(amp_a, ir_zero, 64u, 0) == 0, "unexpected result");
  HX_CHECK(hx_amp_load_ir_mono(amp_b, ir_delay, 64u, 0) == 0, "unexpected result");

  hx_amp_params_t p;
  hx_amp_rig_preset_params(HX_AMP_RIG_ACOUSTIC_MIC, &p, NULL);
  p.cab_mix = 1.0f;
  p.sag = 0.0f;
  hx_amp_set_params(amp_a, &p);
  hx_amp_set_params(amp_b, &p);
  hx_amp_prime(amp_a);
  hx_amp_prime(amp_b);

  float imp[128] = {0};
  float out_a[128] = {0}, out_b[128] = {0};
  imp[10] = 0.1f;

  hx_amp_process_mono(amp_a, imp, out_a, 128u);
  hx_amp_process_mono(amp_b, imp, out_b, 128u);

  uint32_t peak_a = 0u, peak_b = 0u;
  float max_a = 0.0f, max_b = 0.0f;
  for (uint32_t i = 0; i < 128u; ++i) {
    if (fabsf(out_a[i]) > max_a) { max_a = fabsf(out_a[i]); peak_a = i; }
    if (fabsf(out_b[i]) > max_b) { max_b = fabsf(out_b[i]); peak_b = i; }
  }
  HX_CHECK(max_a > 0.01f, "unexpected result");
  HX_CHECK(peak_b == peak_a + 24u, "unexpected result");

  /* Also verify WAV byte-stream loader (stereo 16-bit PCM & mono 32-bit float) */
  float got_l[64], got_r[64];
  int stereo = -1;
  float wav_l[64] = {0}, wav_r[64] = {0};
  wav_l[17] = 0.5f;
  wav_r[29] = 0.5f;
  uint8_t wav_buf[1024];
  char err[128] = {0};

  size_t wav_len = build_test_wav_pcm16(wav_buf, sizeof(wav_buf), 2u, 48000u, wav_l, wav_r, 64u);
  HX_CHECK(hx_amp_load_ir_wav_bytes(amp_a, wav_buf, wav_len, 1, err, sizeof(err)) == 0, "unexpected result");
  HX_CHECK(hx_amp_get_ir(amp_a, got_l, got_r, 64u, &stereo) == 64u, "IR length kept");
  HX_CHECK(stereo == 1, "stereo WAV stays stereo");
  HX_CHECK(fabsf(got_l[17] - 1.0f) < 0.01f, "left tap position and level");
  HX_CHECK(fabsf(got_r[29] - 1.0f) < 0.01f, "right tap position and level");

  wav_len = build_test_wav_f32(wav_buf, sizeof(wav_buf), 48000u, wav_l, 64u);
  HX_CHECK(hx_amp_load_ir_wav_bytes(amp_b, wav_buf, wav_len, 1, err, sizeof(err)) == 0, "unexpected result");
  HX_CHECK(hx_amp_get_ir(amp_b, got_l, got_r, 64u, &stereo) == 64u, "IR length kept");
  HX_CHECK(stereo == 0, "mono WAV stays mono");
  HX_CHECK(fabsf(got_l[17] - 1.0f) < 0.01f, "mono tap position and level");

  /* Corrupt WAV header must fail cleanly */
  uint8_t bad_wav[64] = {0};
  HX_CHECK(hx_amp_load_ir_wav_bytes(amp_b, bad_wav, sizeof(bad_wav), 1, err, sizeof(err)) != 0, "unexpected result");

  hx_amp_free(amp_a);
  hx_amp_free(amp_b);
  printf("[PASS] test_ir_impulse_accuracy (peak_a=%u, peak_b=%u, delta=%u)\n",
         peak_a, peak_b, peak_b - peak_a);
}

/* 6. Human Touch / Sag dynamic cleanup & power-amp droop */
static void test_human_touch_and_sag(void) {
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  hx_amp_set_rig(amp, HX_AMP_RIG_EDGE_TWEED, 1);

  hx_amp_params_t p;
  hx_amp_rig_preset_params(HX_AMP_RIG_EDGE_TWEED, &p, NULL);
  p.sag = 0.85f;
  p.gain = 0.65f;
  hx_amp_set_params(amp, &p);

  float quiet[4096], loud[4096], out[4096];
  for (uint32_t i = 0; i < 4096u; ++i) {
    float s = sinf(2.0f * TEST_PI * 220.0f * (float)i / TEST_SR);
    quiet[i] = 0.03f * s;
    loud[i] = 0.65f * s;
  }

  hx_amp_process_mono(amp, quiet, out, 4096u);
  float quiet_touch = 0.0f, quiet_sag_db = 0.0f, loud_touch = 0.0f, loud_sag_db = 0.0f;
  hx_amp_get_meters(amp, &quiet_sag_db, &quiet_touch);

  hx_amp_process_mono(amp, loud, out, 4096u);
  hx_amp_get_meters(amp, &loud_sag_db, &loud_touch);

  /* Quiet picking cleans up (lower drive multiplier) and barely sags */
  HX_CHECK(quiet_touch < loud_touch - 0.15f, "unexpected result");
  /* Loud sustained playing triggers noticeable warm power-amp sag */
  HX_CHECK(loud_sag_db < quiet_sag_db - 0.5f, "unexpected result");

  hx_amp_free(amp);
  printf("[PASS] test_human_touch_and_sag (quiet_touch=%.3f, loud_touch=%.3f, loud_sag=%.2f dB)\n",
         (double)quiet_touch, (double)loud_touch, (double)loud_sag_db);
}

/* ---- Measurement helpers ---- */

/* Magnitude of one frequency in an impulse response (plain DFT bin). */
static double response_at(const float *h, uint32_t n, double freq, double sr) {
  double re = 0.0, im = 0.0;
  for (uint32_t i = 0; i < n; ++i) {
    const double w = 2.0 * TEST_PI_D * freq * (double)i / sr;
    re += (double)h[i] * cos(w);
    im -= (double)h[i] * sin(w);
  }
  return sqrt(re * re + im * im);
}

/* Amplitude of one frequency in a long signal, Blackman-Harris windowed (-92 dB leakage). */
static double tone_level(const float *x, uint32_t n, double freq, double sr) {
  double re = 0.0, im = 0.0;
  for (uint32_t i = 0; i < n; ++i) {
    const double p = 2.0 * TEST_PI_D * (double)i / (double)n;
    const double win = 0.35875 - 0.48829 * cos(p) + 0.14128 * cos(2.0 * p) - 0.01168 * cos(3.0 * p);
    const double w = 2.0 * TEST_PI_D * freq * (double)i / sr;
    re += win * (double)x[i] * cos(w);
    im += win * (double)x[i] * sin(w);
  }
  return 2.0 * sqrt(re * re + im * im) / (0.35875 * (double)n);
}

static double to_db(double v) {
  return 20.0 * log10(v + 1.0e-30);
}

/* Largest second difference: a click stands out, a smooth tone does not. */
static float max_bend(const float *x, uint32_t from, uint32_t to) {
  float worst = 0.0f;
  for (uint32_t i = from < 2u ? 2u : from; i < to; ++i) {
    const float b = fabsf(x[i] - 2.0f * x[i - 1u] + x[i - 2u]);
    if (b > worst) worst = b;
  }
  return worst;
}

/* ---- .nam file builders (integers only, so no locale can change the text) ---- */
typedef struct {
  char *s;
  size_t n, cap;
} text_t;

static void text_add(text_t *t, const char *s) {
  const size_t k = strlen(s);
  if (t->n + k + 1u > t->cap) {
    t->cap = (t->n + k + 1u) * 2u;
    char *grown = (char *)realloc(t->s, t->cap);
    HX_CHECK(grown != NULL, "text allocation");
    t->s = grown;
  }
  memcpy(t->s + t->n, s, k + 1u);
  t->n += k;
}

/* Same formula as the generator that fed the official NeuralAmpModelerCore. */
static int golden_weight_milli(uint32_t i) {
  return ((int)((i * i * 31u + i * 17u + 7u) % 601u) - 300) * 4;
}

static void text_add_milli(text_t *t, int milli) {
  char num[32];
  const int a = milli < 0 ? -milli : milli;
  snprintf(num, sizeof(num), "%s%d.%03d", milli < 0 ? "-" : "", a / 1000, a % 1000);
  text_add(t, num);
}

static char *nam_text(const char *arch, const char *config, const char *extra, uint32_t weights) {
  text_t t = {NULL, 0u, 0u};
  text_add(&t, "{\"version\":\"0.5.4\",\"architecture\":\"");
  text_add(&t, arch);
  text_add(&t, "\",\"config\":");
  text_add(&t, config);
  text_add(&t, extra);
  text_add(&t, ",\"weights\":[");
  for (uint32_t i = 0; i < weights; ++i) {
    if (i) text_add(&t, ",");
    text_add_milli(&t, golden_weight_milli(i));
  }
  text_add(&t, "]}");
  return t.s;
}

static const char k_wavenet_cfg[] =
    "{\"layers\":["
    "{\"input_size\":1,\"condition_size\":1,\"head_size\":2,\"channels\":4,\"kernel_size\":3,"
    "\"dilations\":[1,2,4],\"activation\":\"Tanh\",\"gated\":true,\"head_bias\":false},"
    "{\"input_size\":4,\"condition_size\":1,\"head_size\":1,\"channels\":2,\"kernel_size\":2,"
    "\"dilations\":[1,3],\"activation\":\"ReLU\",\"gated\":false,\"head_bias\":true}],"
    "\"head\":null,\"head_scale\":0.5}";
#define WAVENET_WEIGHTS 456u
static const char k_lstm_cfg[] = "{\"input_size\":1,\"hidden_size\":5,\"num_layers\":2}";
#define LSTM_WEIGHTS 386u

static hx_nam_model_t *parse_ok(const char *json) {
  hx_nam_model_t *m = (hx_nam_model_t *)malloc(sizeof(*m));
  char err[160] = {0};
  HX_CHECK(m != NULL, "model allocation");
  if (hx_nam_parse_json(json, strlen(json), m, err, sizeof(err)) != 0) {
    fprintf(stderr, "parser said: %s\n", err);
    HX_CHECK(0, "valid .nam must parse");
  }
  return m;
}

static int parse_rc(const char *json, size_t len, char *err, size_t cap) {
  hx_nam_model_t *m = (hx_nam_model_t *)malloc(sizeof(*m));
  HX_CHECK(m != NULL, "model allocation");
  const int rc = hx_nam_parse_json(json, len, m, err, cap);
  free(m);
  return rc;
}

static void load_ok(hx_hypnoamp_t *amp, const char *json) {
  char err[160] = {0};
  HX_CHECK(hx_amp_load_nam_json(amp, json, strlen(json), err, sizeof(err)) == 0, "valid .nam must load");
}

/* 7. Crafted deep JSON must be refused, not overflow the stack */
static char *nested_nam(const char *before, char open, char close, uint32_t depth, const char *after) {
  text_t t = {NULL, 0u, 0u};
  text_add(&t, before);
  char *fill = (char *)malloc(2u * (size_t)depth + 2u);
  HX_CHECK(fill != NULL, "text allocation");
  size_t n = 0u;
  for (uint32_t i = 0; i < depth; ++i) fill[n++] = open;
  fill[n++] = '1';
  for (uint32_t i = 0; i < depth; ++i) fill[n++] = close;
  fill[n] = '\0';
  text_add(&t, fill);
  text_add(&t, after);
  free(fill);
  return t.s;
}

static void test_json_depth_cap(void) {
  const char *tail = ",\"version\":\"1\",\"architecture\":\"Linear\",\"weights\":[1]}";
  const char *starts[4] = {"{\"x\":", "{\"config\":{\"x\":", "{\"metadata\":{\"x\":", "{\"config\":{\"layers\":[{\"x\":"};
  const char *ends[4] = {"", "}", "}", "}]}"};
  const uint32_t used[4] = {1u, 2u, 2u, 4u}; /* levels already open before the nested value */
  char err[160];
  for (int k = 0; k < 4; ++k) {
    char after[128];
    snprintf(after, sizeof(after), "%s%s", ends[k], tail);
    const uint32_t fits = 32u - used[k];
    char *ok = nested_nam(starts[k], '[', ']', fits, after);
    HX_CHECK(parse_rc(ok, strlen(ok), err, sizeof(err)) == 0, "32 levels are allowed");
    free(ok);
    const uint32_t deep[3] = {fits + 1u, 1000u, 1000000u};
    for (int d = 0; d < 3; ++d) {
      err[0] = '\0';
      char *bad = nested_nam(starts[k], '[', ']', deep[d], after);
      HX_CHECK(parse_rc(bad, strlen(bad), err, sizeof(err)) != 0, "deeper than 32 is refused");
      HX_CHECK(strstr(err, "nested too deeply") != NULL, "depth error is explained");
      free(bad);
    }
  }
  /* Objects nested in objects, a nested weights list, and endless open brackets */
  text_t t = {NULL, 0u, 0u};
  for (int i = 0; i < 200000; ++i) text_add(&t, "{\"config\":");
  HX_CHECK(parse_rc(t.s, t.n, err, sizeof(err)) != 0, "nested config objects are refused");
  free(t.s);
  char *w = nested_nam("{\"version\":\"1\",\"architecture\":\"Linear\",\"weights\":", '[', ']', 40000u, "}");
  HX_CHECK(parse_rc(w, strlen(w), err, sizeof(err)) != 0, "nested weights are refused");
  free(w);
  printf("[PASS] test_json_depth_cap (32 levels ok, 33 to 1,000,000 refused)\n");
}

/*
 * 7b. A file cut off at any byte is refused without reading past it. Each prefix gets its own
 * exact-size block, so AddressSanitizer sees a read of one byte too many, and every string the
 * parser had only half read. The activation name also comes far longer than its buffer.
 */
static void test_truncated_files(void) {
  char long_name[201];
  memset(long_name, 'A', sizeof(long_name) - 1u);
  long_name[sizeof(long_name) - 1u] = '\0';
  text_t cfg = {NULL, 0u, 0u};
  text_add(&cfg, "{\"layers\":[{\"input_size\":1,\"activation\":\"");
  text_add(&cfg, long_name);
  text_add(&cfg, "\"}],\"head\":null,\"head_scale\":0.5}");
  char *files[2];
  files[0] = nam_text("WaveNet", k_wavenet_cfg, ",\"metadata\":{\"name\":\"A\\u00e9\",\"tone_type\":\"clean\"}", 8u);
  files[1] = nam_text("WaveNet", cfg.s, "", 8u);
  uint32_t cuts = 0u;
  char err[160];
  for (int f = 0; f < 2; ++f) {
    const size_t len = strlen(files[f]);
    HX_CHECK(parse_rc(files[f], len, err, sizeof(err)) == 0, "the whole file parses");
    for (size_t n = 1u; n < len; ++n) {
      char *part = (char *)malloc(n);
      HX_CHECK(part != NULL, "text allocation");
      memcpy(part, files[f], n);
      err[0] = '\0';
      HX_CHECK(parse_rc(part, n, err, sizeof(err)) != 0, "a cut-off file is refused");
      HX_CHECK(err[0] != '\0', "the refusal is explained");
      free(part);
      ++cuts;
    }
    free(files[f]);
  }
  free(cfg.s);
  printf("[PASS] test_truncated_files (%u cut-off files refused)\n", cuts);
}

/* 8. Numbers parse the same in every locale */
static void test_locale_independent_numbers(void) {
  static const char *const names[] = {"de_DE.UTF-8", "de_DE.utf8", "de_DE", "fr_FR.UTF-8", "German_Germany.1252", "de-DE"};
  const char *used = NULL;
  for (size_t i = 0; i < sizeof(names) / sizeof(names[0]) && !used; ++i) {
    if (setlocale(LC_NUMERIC, names[i])) used = names[i];
  }
  if (used) HX_CHECK(strcmp(localeconv()->decimal_point, ",") == 0, "test locale uses a decimal comma");

  static const struct {
    const char *text;
    double value;
  } good[] = {{"0", 0.0}, {"-0.5", -0.5}, {"0.125", 0.125}, {"12.5e-1", 1.25}, {"1E3", 1000.0}, {"-3.25e+2", -325.0},
              {"0.1", 0.1}, {"123456789", 123456789.0}, {"0.00000000000000000000000000001", 1e-29},
              {"100000000000000000000000000000", 1e29}, {"1e-400", 0.0}, {"1.5e308", 1.5e308}};
  for (size_t i = 0; i < sizeof(good) / sizeof(good[0]); ++i) {
    double v = 99.0;
    HX_CHECK(hx_parse_double_c_locale(good[i].text, strlen(good[i].text), &v) == 0, "valid number");
    HX_CHECK(fabs(v - good[i].value) <= 1e-15 * fabs(good[i].value), "exact value");
  }
  static const char *const bad[] = {"", "-", ".5", "1.", "01", "+1", "1e", "1e+", "1,5", "0x10", "nan", "inf", "1 "};
  for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) {
    double v = 0.0;
    HX_CHECK(hx_parse_double_c_locale(bad[i], strlen(bad[i]), &v) == -1, "malformed number refused");
  }
  double v = 0.0;
  HX_CHECK(hx_parse_double_c_locale("1e400", 5u, &v) == -2, "overflow is reported");

  hx_nam_model_t *m = parse_ok("{\"version\":\"0.5.4\",\"architecture\":\"Linear\",\"sample_rate\":44100.0,"
                               "\"metadata\":{\"loudness\":-16.25},\"weights\":[0.5, 0.25, -0.125]}");
  HX_CHECK(m->weights[0] == 0.5f && m->weights[1] == 0.25f && m->weights[2] == -0.125f, "weights survive the locale");
  HX_CHECK(m->info.loudness_db == -16.25f && m->info.sample_rate == 44100.0f, "metadata survives the locale");
  free(m);
  setlocale(LC_NUMERIC, "C");
  printf("[PASS] test_locale_independent_numbers (locale: %s)\n", used ? used : "none with a decimal comma installed");
}

/* 9. Huge, infinite and fractional numbers: a clean error or a safe clamp, never UB */
static void test_numeric_bounds(void) {
#define NAM_HEAD "{\"version\":\"1\",\"architecture\":\"LSTM\","
  static const char *const refused[] = {
    NAM_HEAD "\"weights\":[1e300]}",
    NAM_HEAD "\"weights\":[1e999]}",
    NAM_HEAD "\"weights\":[1000001]}",
    NAM_HEAD "\"weights\":[Infinity]}",
    NAM_HEAD "\"weights\":[\"0.5\"]}",
    NAM_HEAD "\"weights\":[true]}",
    NAM_HEAD "\"weights\":[[0.5]]}",
    NAM_HEAD "\"config\":{\"hidden_size\":1e300},\"weights\":[1]}",
    NAM_HEAD "\"config\":{\"hidden_size\":4294967296},\"weights\":[1]}",
    NAM_HEAD "\"config\":{\"num_layers\":-1},\"weights\":[1]}",
    NAM_HEAD "\"config\":{\"num_layers\":2.5},\"weights\":[1]}",
    NAM_HEAD "\"config\":{\"num_layers\":1e999},\"weights\":[1]}",
    NAM_HEAD "\"config\":{\"layers\":[{\"dilations\":[1e300]}]},\"weights\":[1]}",
    NAM_HEAD "\"sample_rate\":1e300,\"weights\":[1]}",
    NAM_HEAD "\"sample_rate\":0,\"weights\":[1]}",
    NAM_HEAD "\"sample_rate\":\"48000\",\"weights\":[1]}",
    NAM_HEAD "\"metadata\":{\"loudness\":1e999},\"weights\":[1]}",
    NAM_HEAD "\"other\":[1e999],\"weights\":[1]}",
    "{\"version\":5,\"architecture\":\"LSTM\",\"weights\":[1]}",
    "{\"version\":\"  \",\"architecture\":\"LSTM\",\"weights\":[1]}",
    "{\"version\":\"1\",\"architecture\":\"lstm\",\"weights\":[1]}"
  };
  char err[160];
  for (size_t i = 0; i < sizeof(refused) / sizeof(refused[0]); ++i) {
    err[0] = '\0';
    HX_CHECK(parse_rc(refused[i], strlen(refused[i]), err, sizeof(err)) < 0, refused[i]);
    HX_CHECK(err[0] != '\0', "refusal explains itself");
  }
  hx_nam_model_t *m = parse_ok(NAM_HEAD "\"metadata\":{\"input_level_dbu\":1e300,\"output_level_dbu\":-1e300,"
                               "\"loudness\":1e30,\"gain\":-1e300},\"sample_rate\":null,\"weights\":[1]}");
  HX_CHECK(m->info.input_level_dbu == 60.0f && m->info.output_level_dbu == -60.0f, "levels clamp to +/-60 dBu");
  HX_CHECK(m->info.loudness_db == 60.0f && m->info.meta_gain == 0.0f, "loudness and gain clamp");
  HX_CHECK(m->info.sample_rate == 48000.0f, "null sample rate means 48 kHz");
  free(m);

  /* Every prefix of a valid file is an error, never a crash or over-read */
  char *full = nam_text("WaveNet", k_wavenet_cfg, ",\"metadata\":{\"name\":\"A\\u00e9\"}", 8u);
  const size_t n = strlen(full);
  for (size_t k = 1u; k < n; ++k) {
    char *cut = (char *)malloc(k);
    HX_CHECK(cut != NULL, "text allocation");
    memcpy(cut, full, k);
    HX_CHECK(parse_rc(cut, k, err, sizeof(err)) < 0, "a truncated file is refused");
    free(cut);
  }
  free(full);

  /* Out-of-range parameters and rates */
  hx_hypnoamp_t *amp = new_amp(float_from_bits(0x7FC00000u));
  HX_CHECK(amp->sample_rate == 48000.0f, "bad rate falls back to 48 kHz");
  HX_CHECK(hx_amp_set_sample_rate(amp, float_from_bits(0x7F800000u)) != 0, "infinite rate refused");
  HX_CHECK(hx_amp_set_sample_rate(amp, 100.0f) != 0, "tiny rate refused");
  hx_amp_params_t p;
  memset(&p, 0, sizeof(p));
  p.gain = float_from_bits(0x7FC00000u);
  p.master = 1.0e30f;
  p.input_trim_db = float_from_bits(0xFF800000u);
  hx_amp_set_params(amp, &p);
  HX_CHECK(amp->target.gain == 0.0f && amp->target.master == 1.0f && amp->target.input_trim_db == 0.0f, "params clamp");
  hx_amp_free(amp);
  printf("[PASS] test_numeric_bounds (%u malformed files refused)\n", (unsigned)(sizeof(refused) / sizeof(refused[0])));
}

/* 10. Unicode names: real UTF-8, never a split character */
static void test_utf8_names(void) {
#define NAM_NAMED(x) "{\"version\":\"1\",\"architecture\":\"Linear\",\"metadata\":{\"name\":\"" x "\"},\"weights\":[1]}"
  static const struct {
    const char *json, *want;
  } cases[] = {
    {NAM_NAMED("na\\u00efve"), "na\xC3\xAFve"},
    {NAM_NAMED("\\u65E5\\u672c"), "\xE6\x97\xA5\xE6\x9C\xAC"},
    {NAM_NAMED("\\ud83c\\udfb8"), "\xF0\x9F\x8E\xB8"},
    {NAM_NAMED("\xF0\x9F\x8E\xB8 ok"), "\xF0\x9F\x8E\xB8 ok"},
    {NAM_NAMED("a\\ud83cb"), "a\xEF\xBF\xBD" "b"},
    {NAM_NAMED("a\\udfb8b"), "a\xEF\xBF\xBD" "b"},
    {NAM_NAMED("a\\u0000b"), "a\xEF\xBF\xBD" "b"},
    {NAM_NAMED("\\\"\\\\\\/\\n"), "\"\\/\n"},
    {"\xEF\xBB\xBF" NAM_NAMED("bom"), "bom"}
  };
  char err[160];
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    hx_nam_model_t *m = parse_ok(cases[i].json);
    HX_CHECK(strcmp(m->info.name, cases[i].want) == 0, cases[i].json);
    free(m);
  }
  static const char *const bad[] = {
    NAM_NAMED("\\u12"), NAM_NAMED("\\uZZZZ"), NAM_NAMED("\\x"), NAM_NAMED("\xC3"), NAM_NAMED("\xC0\xAF"),
    NAM_NAMED("\xED\xA0\x80"), NAM_NAMED("\xFF"), NAM_NAMED("tab\there")
  };
  for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); ++i) {
    HX_CHECK(parse_rc(bad[i], strlen(bad[i]), err, sizeof(err)) < 0, "invalid text is refused");
  }
  /* 3-byte characters against every alignment of the 96-byte field */
  for (int lead = 0; lead < 3; ++lead) {
    text_t t = {NULL, 0u, 0u};
    text_add(&t, "{\"version\":\"1\",\"architecture\":\"Linear\",\"weights\":[1],\"metadata\":{\"name\":\"");
    for (int i = 0; i < lead; ++i) text_add(&t, "x");
    for (int i = 0; i < 60; ++i) text_add(&t, "\xE6\x97\xA5");
    text_add(&t, "\"}}");
    hx_nam_model_t *m = parse_ok(t.s);
    const size_t n = strlen(m->info.name);
    HX_CHECK(n <= HX_AMP_STR_CAP - 1u && n > HX_AMP_STR_CAP - 5u, "long name fills the field");
    HX_CHECK((n - (size_t)lead) % 3u == 0u, "cut between characters");
    free(m);
    free(t.s);
  }
  printf("[PASS] test_utf8_names\n");
}

/* 11. Built-in cabs sound the same at every sample rate */
static void test_builtin_cab_rate_parity(void) {
  enum { CAP = HX_AMP_MAX_IR_LEN };
  const float rates[4] = {44100.0f, 88200.0f, 96000.0f, 192000.0f};
  float *ref = new_buf(CAP), *ref_r = new_buf(CAP), *l = new_buf(CAP), *r = new_buf(CAP);
  double worst = 0.0;
  for (int cab = HX_AMP_CAB_1X12_OPEN; cab < HX_AMP_CAB_COUNT; ++cab) {
    hx_hypnoamp_t *amp = new_amp(48000.0f);
    HX_CHECK(hx_amp_load_builtin_cab(amp, (hx_amp_cab_id_t)cab) == 0, "cab loads");
    const uint32_t n0 = hx_amp_get_ir(amp, ref, ref_r, CAP, NULL);
    for (int k = 0; k < 4; ++k) {
      /* Half of the rates through a live rate change, half through a fresh load */
      hx_hypnoamp_t *other = k & 1 ? new_amp(rates[k]) : amp;
      if (k & 1) HX_CHECK(hx_amp_load_builtin_cab(other, (hx_amp_cab_id_t)cab) == 0, "cab loads");
      else HX_CHECK(hx_amp_set_sample_rate(other, rates[k]) == 0, "rate change");
      const uint32_t n = hx_amp_get_ir(other, l, r, CAP, NULL);
      for (double f = 60.0; f < 16000.0; f *= 1.12) {
        const double dl = to_db(response_at(l, n, f, (double)rates[k])) - to_db(response_at(ref, n0, f, 48000.0));
        const double dr = to_db(response_at(r, n, f, (double)rates[k])) - to_db(response_at(ref_r, n0, f, 48000.0));
        if (fabs(dl) > worst) worst = fabs(dl);
        if (fabs(dr) > worst) worst = fabs(dr);
      }
      if (other != amp) hx_amp_free(other);
    }
    hx_amp_free(amp);
  }
  HX_CHECK(worst < 1.5, "built-in cab response within 1.5 dB of 48 kHz");
  free(ref);
  free(ref_r);
  free(l);
  free(r);
  printf("[PASS] test_builtin_cab_rate_parity (worst %.5f dB, 60 Hz-16 kHz, 44.1/88.2/96/192 kHz vs 48 kHz)\n", worst);
}

/* 12. WAV IRs recorded at another rate keep their pitch, timing and level */
static void make_ir(float *h, uint32_t n, double sr) {
  /* Two damped resonances and an echo. The reference is the file's own response at its own rate */
  for (uint32_t i = 0; i < n; ++i) {
    const double t = (double)i / sr, e = t - 0.004;
    double v = exp(-t * 900.0) * sin(2.0 * TEST_PI_D * 180.0 * t) + 0.6 * exp(-t * 2500.0) * sin(2.0 * TEST_PI_D * 2400.0 * t);
    if (e > 0.0) v += 0.4 * exp(-e * 2000.0) * sin(2.0 * TEST_PI_D * 900.0 * e);
    h[i] = (float)(0.5 * v * 48000.0 / sr);
  }
}

static void test_wav_ir_resampling(void) {
  const uint32_t rates[4] = {44100u, 88200u, 96000u, 192000u};
  enum { CAP = HX_AMP_MAX_IR_LEN };
  float *src = new_buf(CAP), *got = new_buf(CAP);
  uint8_t *wav = (uint8_t *)malloc(44u + 4u * CAP);
  HX_CHECK(wav != NULL, "WAV allocation");
  char err[160];
  double worst = 0.0;
  for (int k = 0; k < 4; ++k) {
    const uint32_t n_src = rates[k] / 50u; /* 20 ms */
    make_ir(src, n_src, (double)rates[k]);
    const size_t len = build_test_wav_f32(wav, 44u + 4u * CAP, rates[k], src, n_src);
    hx_hypnoamp_t *amp = new_amp(48000.0f);
    HX_CHECK(hx_amp_load_ir_wav_bytes(amp, wav, len, 0, err, sizeof(err)) == 0, "WAV loads");
    const float engine[3] = {48000.0f, 96000.0f, 48000.0f}; /* and again after rate changes */
    for (int e = 0; e < 3; ++e) {
      if (e) HX_CHECK(hx_amp_set_sample_rate(amp, engine[e]) == 0, "rate change");
      const uint32_t n = hx_amp_get_ir(amp, got, NULL, CAP, NULL);
      const double secs = (double)n / (double)engine[e];
      HX_CHECK(secs > 0.0199 && secs < 0.0215, "duration is kept");
      for (double f = 80.0; f < 15000.0; f *= 1.15) {
        const double d = to_db(response_at(got, n, f, (double)engine[e])) - to_db(response_at(src, n_src, f, (double)rates[k]));
        if (fabs(d) > worst) worst = fabs(d);
      }
    }
    hx_amp_free(amp);
  }
  HX_CHECK(worst < 1.5, "resampled IR response within 1.5 dB");

  /* A long 192 kHz file is cut by time (42.7 ms), not by tap count */
  for (uint32_t i = 0; i < CAP; ++i) src[i] = i == 7680u ? 1.0f : 0.0f; /* a tap at 40 ms */
  const size_t len = build_test_wav_f32(wav, 44u + 4u * CAP, 192000u, src, CAP);
  hx_hypnoamp_t *amp = new_amp(48000.0f);
  HX_CHECK(hx_amp_load_ir_wav_bytes(amp, wav, len, 0, err, sizeof(err)) == 0, "long WAV loads");
  const uint32_t n = hx_amp_get_ir(amp, got, NULL, CAP, NULL);
  uint32_t peak = 0u;
  for (uint32_t i = 0; i < n; ++i) {
    if (fabsf(got[i]) > fabsf(got[peak])) peak = i;
  }
  HX_CHECK(peak >= 1920u && peak <= 1920u + 24u, "a 40 ms echo stays at 40 ms");

  /* Nonsense rates in the header are refused */
  write_u32_le(wav + 24, 0u);
  HX_CHECK(hx_amp_load_ir_wav_bytes(amp, wav, len, 0, err, sizeof(err)) < 0, "0 Hz refused");
  write_u32_le(wav + 24, 0xFFFFFFFFu);
  HX_CHECK(hx_amp_load_ir_wav_bytes(amp, wav, len, 0, err, sizeof(err)) < 0, "4 GHz refused");
  hx_amp_free(amp);

  /* The dry part of Cab Mix must line up with the resampled cab: no comb filtering at 50% */
  double comb = 0.0;
  float *in = new_buf(4096u), *out = new_buf(4096u);
  src[0] = 1.0f;
  for (uint32_t i = 1; i < 64u; ++i) src[i] = 0.0f;
  const size_t unit = build_test_wav_f32(wav, 44u + 4u * CAP, 96000u, src, 64u);
  for (int mix = 0; mix < 2; ++mix) {
    amp = new_amp(48000.0f);
    hx_amp_params_t p;
    hx_amp_default_params(&p);
    p.cab_mix = mix ? 0.5f : 0.0f;
    p.sag = 0.0f;
    hx_amp_set_params(amp, &p);
    HX_CHECK(hx_amp_load_ir_wav_bytes(amp, wav, unit, 0, err, sizeof(err)) == 0, "WAV loads");
    hx_amp_prime(amp);
    in[0] = 0.001f;
    hx_amp_process_mono(amp, in, out, 4096u);
    if (mix == 0) memcpy(got, out, 4096u * sizeof(float));
    hx_amp_free(amp);
  }
  /* A 96 kHz unit impulse is flat at 48 kHz with gain 1/2 (see the DFT), so 50% mix = -2.5 dB everywhere */
  for (double f = 100.0; f < 10000.0; f *= 1.2) {
    const double d = to_db(response_at(out, 4096u, f, 48000.0)) - to_db(response_at(got, 4096u, f, 48000.0));
    const double expect = to_db(0.5 + 0.5 * 1.0);
    if (fabs(d - expect) > comb) comb = fabs(d - expect);
  }
  HX_CHECK(comb < 0.5, "Cab Mix 50% has no comb filter");
  free(in);
  free(out);
  free(wav);
  free(src);
  free(got);
  printf("[PASS] test_wav_ir_resampling (worst %.3f dB, 40 ms echo at tap %u, 50%% mix ripple %.3f dB)\n", worst, peak, comb);
}

/* 13. Unload, replace and live cab swaps are click-free; the old object lives through its fade */
static void test_click_free_model_and_cab_swaps(void) {
  enum { N = 48000, STEP = 256 };
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  float *in = new_buf(N), *out = new_buf(N);
  for (uint32_t i = 0; i < N; ++i) in[i] = 0.2f * sinf(2.0f * TEST_PI * 110.0f * (float)i / TEST_SR);
  char *wavenet = nam_text("WaveNet", k_wavenet_cfg, ",\"metadata\":{\"loudness\":-12}", WAVENET_WEIGHTS);
  char *lstm = nam_text("LSTM", k_lstm_cfg, "", LSTM_WEIGHTS);
  const char *linear = "{\"version\":\"1\",\"architecture\":\"Linear\",\"weights\":[0.9,0.1]}";
  const char *hybrid = "{\"version\":\"1\",\"architecture\":\"ConvNet\",\"weights\":[0.5,-0.2,0.4]}";
  float ir[64] = {0.0f};
  ir[0] = 0.7f;
  ir[30] = -0.4f;

  hx_amp_set_rig(amp, HX_AMP_RIG_CLEAN_TWIN, 1);
  hx_amp_prime(amp);
  uint32_t swaps = 0u;
  for (uint32_t off = 0; off + STEP <= N; off += STEP) {
    if (off >= 9600u && off % (STEP * 12u) == 0u) {
      switch (swaps++ % 8u) {
        case 0: load_ok(amp, linear); break;
        case 1: hx_amp_unload_nam(amp); break;
        case 2: load_ok(amp, wavenet); break;
        case 3: load_ok(amp, lstm); break;
        case 4: load_ok(amp, hybrid); break;
        case 5: HX_CHECK(hx_amp_load_ir_mono(amp, ir, 64u, 1) == 0, "IR loads"); break;
        case 6: hx_amp_unload_nam(amp); break;
        default: HX_CHECK(hx_amp_load_builtin_cab(amp, HX_AMP_CAB_4X12_MODERN) == 0, "cab loads"); break;
      }
    }
    hx_amp_process_mono(amp, in + off, out + off, STEP);
  }
  check_clean_audio(out, N);
  HX_CHECK(swaps >= 12u, "all kinds of swap were exercised");
  float worst_step = 0.0f;
  for (uint32_t i = 9601u; i < N - STEP; ++i) {
    const float d = fabsf(out[i] - out[i - 1u]);
    if (d > worst_step) worst_step = d;
  }
  HX_CHECK(worst_step < 0.05f, "no step anywhere near a click");
  HX_CHECK(max_bend(out, 9600u, N - STEP) < 0.02f, "no kink at any swap");

  /* Unloading keeps the capture sounding until its fade has finished */
  load_ok(amp, linear);
  hx_amp_process_mono(amp, in, out, 4096u);
  const hx_amp_model_t *playing = amp->mdl;
  HX_CHECK(playing != NULL, "capture is playing");
  hx_amp_unload_nam(amp);
  HX_CHECK(amp->mdl == playing, "unload does not touch the audio side");
  hx_amp_process_mono(amp, in + 4096, out, 64u);
  HX_CHECK(amp->mdl == NULL && amp->mdl_prev == playing && amp->mdl_xf < 1.0f, "outgoing capture fades out");
  hx_amp_process_mono(amp, in + 4160, out, 1024u);
  HX_CHECK(amp->mdl_prev == NULL && amp->mdl_xf >= 1.0f, "then it is released");
  hx_amp_free(amp);
  free(wavenet);
  free(lstm);
  free(in);
  free(out);
  printf("[PASS] test_click_free_model_and_cab_swaps (%u live swaps, largest step %.4f)\n", swaps, (double)worst_step);
}

/* 14. Neural playback is the real network, compared with the official NeuralAmpModelerCore 0.3.0 */
static float golden_input(uint32_t i) {
  return (float)((int)((i * 37u) % 101u) - 50) / 64.0f;
}

static void test_exact_nam_inference(void) {
  static const float want_wavenet[16] = {
    -4.10541654e-01f, -3.60954523e-01f, -3.24381977e-01f, -2.93614596e-01f, -3.53612959e-01f, -6.40255034e-01f,
    -5.16550124e-01f, -3.21343750e-01f, -5.66797078e-01f, -2.69637883e-01f, -2.42214069e-01f, -2.37430975e-01f,
    -4.28234875e-01f, -4.68392700e-01f, -5.74681163e-01f, -3.84543389e-01f};
  static const float want_lstm[16] = {
    1.23132658e+00f, 1.27076459e+00f, 1.23697376e+00f, 1.25684214e+00f, 1.26098180e+00f, 1.25624084e+00f,
    1.22811580e+00f, 1.25212121e+00f, 1.25573325e+00f, 1.24523330e+00f, 1.27443051e+00f, 1.24220419e+00f,
    1.25167179e+00f, 1.26491570e+00f, 1.26133394e+00f, 1.23443580e+00f};
  float in[256], out[256];
  for (uint32_t i = 0; i < 256u; ++i) in[i] = golden_input(i);
  double worst = 0.0;
  for (int k = 0; k < 2; ++k) {
    char *json = k ? nam_text("LSTM", k_lstm_cfg, "", LSTM_WEIGHTS)
                   : nam_text("WaveNet", k_wavenet_cfg, "", WAVENET_WEIGHTS);
    const float *want = k ? want_lstm : want_wavenet;
    hx_nam_model_t *nam = parse_ok(json);
    HX_CHECK(nam->info.mode == HX_NAM_MODE_NEURAL, "complete capture runs neurally");
    HX_CHECK(nam->info.mode_reason[0] == '\0', "no excuse text for a neural capture");
    hx_amp_model_t *m = hx_amp_model_create(nam, 48000.0f);
    HX_CHECK(m != NULL, "model builds");
    hx_amp_model_process(m, in, out, 100u);
    hx_amp_model_process(m, in + 100, out + 100, 156u);
    for (uint32_t i = 0; i < 16u; ++i) {
      const double d = fabs((double)out[i * 17u] - (double)want[i]);
      if (d > worst) worst = d;
    }
    hx_amp_model_free(m);
    free(nam);
    free(json);
  }
  HX_CHECK(worst < 3.0e-6, "WaveNet and LSTM match the official core");

  /* Linear = plain convolution plus bias; 500 taps, checked against the textbook sum */
  char *json = nam_text("Linear", "{\"receptive_field\":499,\"bias\":true}", "", 500u);
  hx_nam_model_t *nam = parse_ok(json);
  hx_amp_model_t *m = hx_amp_model_create(nam, 48000.0f);
  HX_CHECK(m != NULL, "Linear builds");
  float *x = new_buf(1500u), *y = new_buf(1500u);
  for (uint32_t i = 0; i < 1500u; ++i) x[i] = 0.05f * golden_input(i);
  hx_amp_model_process(m, x, y, 1500u);
  double worst_fir = 0.0;
  for (uint32_t i = 0; i < 1500u; ++i) {
    double acc = (double)golden_weight_milli(499u) / 1000.0;
    for (uint32_t k = 0; k < 499u && k <= i; ++k) acc += (double)golden_weight_milli(k) / 1000.0 * (double)x[i - k];
    const double d = fabs(acc - (double)y[i]);
    if (d > worst_fir) worst_fir = d;
  }
  HX_CHECK(worst_fir < 1.0e-5, "Linear is an exact FIR");
  hx_amp_model_free(m);
  free(nam);
  free(json);
  free(x);
  free(y);

  /* Inside the amp the network advances once per sample: a delay stored in the weights comes out exact */
  hx_hypnoamp_t *a = new_amp(TEST_SR), *b = new_amp(TEST_SR);
  load_ok(a, "{\"version\":\"1\",\"architecture\":\"Linear\",\"weights\":[1]}");
  load_ok(b, "{\"version\":\"1\",\"architecture\":\"Linear\",\"weights\":[0,0,0,0,0,1]}");
  hx_amp_params_t p;
  hx_amp_default_params(&p);
  p.sag = 0.0f; /* touch and sag follow the undelayed input, so take them out of the comparison */
  hx_amp_set_params(a, &p);
  hx_amp_set_params(b, &p);
  hx_amp_prime(a);
  hx_amp_prime(b);
  float ya[256], yb[256];
  hx_amp_process_mono(a, in, ya, 256u);
  hx_amp_process_mono(b, in, yb, 256u);
  float shift_err = 0.0f, level = 0.0f;
  for (uint32_t i = 0; i < 5u; ++i) shift_err = fmaxf(shift_err, fabsf(yb[i]));
  for (uint32_t i = 5u; i < 256u; ++i) {
    shift_err = fmaxf(shift_err, fabsf(yb[i] - ya[i - 5u]));
    level = fmaxf(level, fabsf(ya[i]));
  }
  HX_CHECK(level > 0.05f && shift_err < 1.0e-6f, "a five-tap delay is exactly five samples");
  hx_amp_free(a);
  hx_amp_free(b);
  printf("[PASS] test_exact_nam_inference (max error vs official core %.1e, Linear %.1e)\n", worst, worst_fir);
}

/* 15. A 48 kHz capture keeps its tone in projects at other sample rates */
static void test_nam_rate_conversion(void) {
  const float rates[4] = {44100.0f, 88200.0f, 96000.0f, 192000.0f};
  char *json = nam_text("WaveNet", k_wavenet_cfg, "", WAVENET_WEIGHTS);
  hx_nam_model_t *nam = parse_ok(json);
  double worst = 0.0;
  for (double f = 200.0; f < 9000.0; f *= 3.0) {
    double ref = 0.0;
    for (int k = -1; k < 4; ++k) {
      const float sr = k < 0 ? 48000.0f : rates[k];
      const uint32_t n = (uint32_t)sr / 5u;
      hx_amp_model_t *m = hx_amp_model_create(nam, sr);
      HX_CHECK(m != NULL, "model builds at any project rate");
      float *x = new_buf(2u * n), *y = new_buf(2u * n);
      for (uint32_t i = 0; i < 2u * n; ++i) x[i] = 0.1f * (float)sin(2.0 * TEST_PI_D * f * (double)i / (double)sr);
      hx_amp_model_process(m, x, y, 2u * n);
      const double lvl = to_db(tone_level(y + n, n, f, (double)sr));
      if (k < 0) ref = lvl;
      else if (fabs(lvl - ref) > worst) worst = fabs(lvl - ref);
      free(x);
      free(y);
      hx_amp_model_free(m);
    }
  }
  HX_CHECK(worst < 0.5, "capture tone within 0.5 dB at every project rate");
  /* Changing the project rate keeps the capture loaded and neural */
  hx_hypnoamp_t *amp = new_amp(48000.0f);
  load_ok(amp, json);
  HX_CHECK(hx_amp_set_sample_rate(amp, 96000.0f) == 0, "rate change");
  HX_CHECK(hx_amp_get_nam_info(amp)->mode == HX_NAM_MODE_NEURAL && amp->mdl != NULL, "still neural at 96 kHz");
  /* 384 kHz project, 8 kHz capture: too far apart, and the label says so */
  load_ok(amp, "{\"version\":\"1\",\"architecture\":\"Linear\",\"sample_rate\":8000,\"weights\":[1]}");
  HX_CHECK(hx_amp_get_nam_info(amp)->mode == HX_NAM_MODE_TONE_PROFILE, "falls back honestly");
  HX_CHECK(hx_amp_set_sample_rate(amp, 48000.0f) == 0, "rate change");
  HX_CHECK(hx_amp_get_nam_info(amp)->mode == HX_NAM_MODE_NEURAL, "and recovers at a nearer rate");
  hx_amp_free(amp);
  free(nam);
  free(json);
  printf("[PASS] test_nam_rate_conversion (worst %.3f dB at 44.1/88.2/96/192 kHz)\n", worst);
}

/* 15b. The reported delay is the real one, to a small part of a sample */
static void test_reported_latency(void) {
  const float rates[6] = {44100.0f, 48000.0f, 88200.0f, 96000.0f, 192000.0f, 32000.0f};
  /* A capture that passes the signal straight through */
  static const char thru[] = "{\"version\":\"1\",\"architecture\":\"Linear\",\"sample_rate\":48000,\"weights\":[1]}";
  hx_nam_model_t *nam = parse_ok(thru);
  double worst = -400.0;
  for (int k = 0; k < 6; ++k) {
    const float sr = rates[k];
    const uint32_t n = (uint32_t)sr / 4u;
    hx_hypnoamp_t *amp = new_amp(sr);
    HX_CHECK(hx_amp_get_latency(amp) == 0u, "no delay without a capture");
    load_ok(amp, thru);
    const uint32_t lat = hx_amp_get_latency(amp);
    HX_CHECK((lat == 0u) == (sr == 48000.0f) && lat < (uint32_t)(sr * 0.003f), "delay only when converting, under 3 ms");
    hx_amp_model_t *m = hx_amp_model_create(nam, sr);
    HX_CHECK(m != NULL, "model builds");
    float *x = new_buf(n), *y = new_buf(n);
    for (uint32_t i = 0; i < n; ++i) {
      const double t = (double)i / (double)sr;
      x[i] = (float)(0.2 * sin(2.0 * TEST_PI_D * 440.0 * t) + 0.2 * sin(2.0 * TEST_PI_D * 5000.0 * t));
    }
    hx_amp_model_process(m, x, y, n);
    double err = 0.0, ref = 0.0;
    for (uint32_t i = n / 2u; i < n; ++i) {
      const double d = (double)y[i] - (double)x[i - lat];
      err += d * d;
      ref += (double)x[i - lat] * (double)x[i - lat];
    }
    const double db = 10.0 * log10(err / ref + 1.0e-30);
    if (db > worst) worst = db;
    HX_CHECK(db < -60.0, "output equals the input, late by exactly the reported delay");
    hx_amp_unload_nam(amp);
    HX_CHECK(hx_amp_get_latency(amp) == 0u, "no delay after unloading");
    free(x);
    free(y);
    hx_amp_model_free(m);
    hx_amp_free(amp);
  }
  free(nam);
  printf("[PASS] test_reported_latency (worst residual %.1f dB)\n", worst);
}

/* 16. Files that cannot run neurally are labelled as tone profiles, with a reason */
static void test_honest_mode_labels(void) {
  static const char *const cases[] = {
    "{\"version\":\"1\",\"architecture\":\"ConvNet\",\"config\":{\"channels\":8},\"weights\":[0.1,0.2]}",
    "{\"version\":\"1\",\"architecture\":\"LSTM\",\"config\":{\"hidden_size\":16,\"num_layers\":2},\"weights\":[0.1]}",
    "{\"version\":\"1\",\"architecture\":\"LSTM\",\"weights\":[0.1]}",
    "{\"version\":\"1\",\"architecture\":\"WaveNet\",\"config\":{\"layers\":[]},\"weights\":[0.1]}",
    "{\"version\":\"1\",\"architecture\":\"WaveNet\",\"config\":{\"layers\":[{\"channels\":2}]},\"weights\":[0.1]}",
    "{\"version\":\"1\",\"architecture\":\"Linear\",\"config\":{\"receptive_field\":9},\"weights\":[0.1]}",
    "{\"version\":\"1\",\"architecture\":\"Linear\",\"config\":{\"new_option\":1},\"weights\":[0.1]}"
  };
  char err[160];
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
    err[0] = '\0';
    HX_CHECK(hx_nam_describe(cases[i], strlen(cases[i]), err, sizeof(err)) == HX_NAM_MODE_TONE_PROFILE, cases[i]);
    HX_CHECK(err[0] != '\0', "the reason is given");
    hx_nam_model_t *m = parse_ok(cases[i]);
    HX_CHECK(hx_amp_model_create(m, TEST_SR) == NULL, "no neural model from an incomplete file");
    free(m);
  }
  /* A complete but unknown network option also may not claim to be exact */
  char *odd = nam_text("WaveNet",
      "{\"layers\":[{\"input_size\":1,\"condition_size\":1,\"head_size\":1,\"channels\":1,\"kernel_size\":1,"
      "\"dilations\":[1],\"activation\":\"Softsign\",\"gated\":false,\"head_bias\":false}],\"head_scale\":1}", "", 8u);
  HX_CHECK(hx_nam_describe(odd, strlen(odd), err, sizeof(err)) == HX_NAM_MODE_TONE_PROFILE, "unknown activation");
  free(odd);
  /* Too many weights to store */
  char *big = nam_text("Linear", "{}", "", HX_AMP_MAX_NAM_WEIGHTS + 5u);
  HX_CHECK(hx_nam_describe(big, strlen(big), err, sizeof(err)) == HX_NAM_MODE_TONE_PROFILE, "oversized capture");
  free(big);
  /* A profile really steers the built-in preamp */
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  load_ok(amp, "{\"version\":\"1\",\"architecture\":\"ConvNet\",\"weights\":[1.5,-1.0]}");
  hx_amp_prime(amp);
  HX_CHECK(!(amp->sm_prof_drive == 1.0f) && amp->sm_prof_asym > 0.0f, "profile changes drive and warmth");
  hx_amp_unload_nam(amp);
  hx_amp_prime(amp);
  HX_CHECK(amp->sm_prof_drive == 1.0f && amp->sm_prof_asym == 0.0f, "unload restores the rig");
  hx_amp_free(amp);
  printf("[PASS] test_honest_mode_labels\n");
}

/* 17. High-gain aliasing */
static void test_high_gain_aliasing(void) {
  enum { N = 24000 };
  const double freqs[4] = {1245.0, 2489.0, 4999.0, 7001.0};
  float *in = new_buf(2u * N), *out = new_buf(2u * N);
  double worst = -200.0;
  printf("       aliasing, Modern High-Gain, cab off:");
  for (int k = 0; k < 4; ++k) {
    const double f = freqs[k];
    hx_hypnoamp_t *amp = new_amp(TEST_SR);
    hx_amp_set_rig(amp, HX_AMP_RIG_MODERN_HIGH_GAIN, 1);
    (void)hx_amp_load_builtin_cab(amp, HX_AMP_CAB_OFF);
    hx_amp_prime(amp);
    for (uint32_t i = 0; i < 2u * N; ++i) in[i] = (float)(0.25 * sin(2.0 * TEST_PI_D * f * (double)i / 48000.0));
    hx_amp_process_mono(amp, in, out, 2u * N);
    const double fund = tone_level(out + N, N, f, 48000.0);
    double alias = 0.0;
    for (int m = 2; m < 200; ++m) {
      double g = fmod((double)m * f, 48000.0);
      if (g > 24000.0) g = 48000.0 - g;
      const double off = fmod(g, f);
      if ((double)m * f < 24000.0 || g < 40.0 || g > 20000.0 || off < 24.0 || f - off < 24.0) continue;
      const double v = tone_level(out + N, N, g, 48000.0);
      if (v > alias) alias = v;
    }
    const double dbc = to_db(alias) - to_db(fund);
    printf(" %.0f Hz %.1f dBc%s", f, dbc, k < 3 ? "," : "\n");
    if (dbc > worst) worst = dbc;
    hx_amp_free(amp);
  }
  HX_CHECK(worst <= -55.0, "inharmonic aliasing below -55 dBc");
  free(in);
  free(out);
  printf("[PASS] test_high_gain_aliasing (worst %.1f dBc, limit -55)\n", worst);
}

/* 18. Block invariance with every feature running, odd block sizes and live changes */
static void test_block_invariance_everything(void) {
  enum { N = 12288, MARK = 4096 };
  const uint32_t blocks[5] = {4096u, 1u, 7u, 64u, 509u};
  float *l = new_buf(N), *r = new_buf(N), *ol = new_buf(N), *or_ = new_buf(N), *rl = new_buf(N), *rr = new_buf(N);
  for (uint32_t i = 0; i < N; ++i) {
    l[i] = 0.3f * sinf((float)i * 0.021f) + 0.1f * sinf((float)i * 0.33f);
    r[i] = 0.3f * sinf((float)i * 0.027f);
  }
  char *wavenet = nam_text("WaveNet", k_wavenet_cfg, "", WAVENET_WEIGHTS);
  float worst = 0.0f;
  for (int b = 0; b < 5; ++b) {
    hx_hypnoamp_t *amp = new_amp(44100.0f); /* includes the capture's rate converter and IR resampling */
    for (uint32_t seg = 0; seg < N / MARK; ++seg) {
      if (seg == 0u) load_ok(amp, wavenet);
      if (seg == 1u) hx_amp_set_rig(amp, HX_AMP_RIG_MODERN_HIGH_GAIN, 1);
      if (seg == 2u) hx_amp_unload_nam(amp);
      for (uint32_t off = 0; off < MARK;) {
        const uint32_t n = blocks[b] < MARK - off ? blocks[b] : MARK - off;
        const uint32_t at = seg * MARK + off;
        hx_amp_process_stereo(amp, l + at, r + at, ol + at, or_ + at, n);
        off += n;
      }
    }
    for (uint32_t i = 0; i < N; ++i) {
      if (b == 0) {
        rl[i] = ol[i];
        rr[i] = or_[i];
      }
      worst = fmaxf(worst, fmaxf(fabsf(ol[i] - rl[i]), fabsf(or_[i] - rr[i])));
    }
    hx_amp_free(amp);
  }
  HX_CHECK(worst == 0.0f, "bit-identical for every block size");
  free(wavenet);
  free(l);
  free(r);
  free(ol);
  free(or_);
  free(rl);
  free(rr);
  printf("[PASS] test_block_invariance_everything (1/7/64/509/4096, max_diff=%.1f)\n", (double)worst);
}

/* 19. Handoff bookkeeping: newest wins, nothing leaks (run under a leak checker), params are atomic */
static void test_handoff_bookkeeping(void) {
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  float ir[8] = {0.0f};
  float in[64] = {0.0f}, out[64];
  char *lstm = nam_text("LSTM", k_lstm_cfg, "", LSTM_WEIGHTS);
  /* A stopped audio engine: only the newest object may be waiting */
  for (int i = 0; i < 50; ++i) {
    ir[0] = 1.0f + (float)i;
    HX_CHECK(hx_amp_load_ir_mono(amp, ir, 8u, 0) == 0, "IR loads");
    if (i % 3 == 0) hx_amp_unload_nam(amp);
    else load_ok(amp, lstm);
  }
  hx_amp_prime(amp);
  float got[8];
  HX_CHECK(hx_amp_get_ir(amp, got, NULL, 8u, NULL) == 8u && got[0] == 50.0f, "newest IR wins");
  HX_CHECK(amp->mdl != NULL && amp->mail_ir == NULL && amp->mail_model == NULL, "mailbox is empty");
  /* Swaps arriving faster than fades finish: old one completes, newest follows */
  for (int i = 0; i < 40; ++i) {
    ir[0] = 1.0f + (float)i;
    HX_CHECK(hx_amp_load_ir_mono(amp, ir, 8u, 0) == 0, "IR loads");
    hx_amp_process_mono(amp, in, out, 64u);
  }
  for (int i = 0; i < 30; ++i) hx_amp_process_mono(amp, in, out, 64u);
  HX_CHECK((const hx_amp_ir_t *)amp->cab.active == amp->ctl_ir && amp->cab.prev == NULL, "converges on the newest IR");
  /* Audio-side reset keeps what is loaded */
  hx_amp_reset(amp);
  HX_CHECK(amp->mdl != NULL && (const hx_amp_ir_t *)amp->cab.active == amp->ctl_ir, "reset keeps the rig loaded");
  hx_amp_free(amp);
  free(lstm);
  printf("[PASS] test_handoff_bookkeeping\n");
}

/*
 * 20. The audio path never allocates or frees. On macOS the executable's own malloc family
 * takes precedence for the statically linked core, so every call can be counted here.
 */
#if defined(__has_feature)
#if __has_feature(address_sanitizer) || __has_feature(thread_sanitizer)
#define HX_TEST_SANITIZED 1
#endif
#endif
#if defined(__APPLE__) && !defined(HX_TEST_SANITIZED)
#include <malloc/malloc.h>
#define HX_TEST_COUNT_HEAP 1
static volatile int g_heap_events;
void *malloc(size_t n) {
  g_heap_events++;
  return malloc_zone_malloc(malloc_default_zone(), n);
}
void *calloc(size_t k, size_t n) {
  g_heap_events++;
  return malloc_zone_calloc(malloc_default_zone(), k, n);
}
void *realloc(void *p, size_t n) {
  g_heap_events++;
  return malloc_zone_realloc(malloc_default_zone(), p, n);
}
void free(void *p) {
  g_heap_events++;
  if (p) malloc_zone_free(malloc_zone_from_ptr(p), p);
}
#endif

static void test_audio_thread_never_allocates(void) {
#ifdef HX_TEST_COUNT_HEAP
  hx_hypnoamp_t *amp = new_amp(44100.0f);
  float in[128] = {0.0f}, out[128];
  char *json = nam_text("WaveNet", k_wavenet_cfg, "", WAVENET_WEIGHTS);
  g_heap_events = 0;
  HX_CHECK(hx_amp_load_builtin_cab(amp, HX_AMP_CAB_1X12_OPEN) == 0, "cab loads");
  HX_CHECK(g_heap_events > 0, "the counter sees the core's own allocations");
  int during = 0;
  for (int k = 0; k < 6; ++k) {
    if (k == 1) load_ok(amp, json);
    if (k == 2) HX_CHECK(hx_amp_load_builtin_cab(amp, HX_AMP_CAB_2X12_VINTAGE) == 0, "cab loads");
    if (k == 3) hx_amp_set_rig(amp, HX_AMP_RIG_BRITISH_CRUNCH, 1);
    if (k == 4) hx_amp_unload_nam(amp);
    g_heap_events = 0;
    for (int i = 0; i < 20; ++i) hx_amp_process_mono(amp, in, out, 128u);
    hx_amp_reset(amp);
    during += g_heap_events;
  }
  HX_CHECK(during == 0, "no heap activity on the audio thread");
  hx_amp_free(amp);
  free(json);
  printf("[PASS] test_audio_thread_never_allocates (0 heap calls through 4 live swaps)\n");
#else
  printf("[SKIP] test_audio_thread_never_allocates (counted in the regular macOS build only)\n");
#endif
}

/* 21. Real threads: run this one under -fsanitize=thread as well */
#ifdef HX_TEST_PTHREADS
typedef struct {
  hx_hypnoamp_t *amp;
  volatile int32_t stop;
  int bad;
} stress_t;

static void *stress_audio(void *arg) {
  stress_t *s = (stress_t *)arg;
  float l[64], r[64], ol[64], or_[64];
  uint32_t t = 0u;
  while (!__atomic_load_n(&s->stop, __ATOMIC_ACQUIRE)) {
    for (uint32_t i = 0; i < 64u; ++i, ++t) l[i] = r[i] = 0.2f * sinf((float)(t % 48000u) * 0.02f);
    hx_amp_process_stereo(s->amp, l, r, ol, or_, 64u);
    for (uint32_t i = 0; i < 64u; ++i) {
      if (!isfinite(ol[i]) || fabsf(ol[i]) > 2.0f) s->bad = 1;
    }
  }
  return NULL;
}

static void test_two_thread_stress(void) {
  stress_t s;
  memset(&s, 0, sizeof(s));
  s.amp = new_amp(TEST_SR);
  char *wavenet = nam_text("WaveNet", k_wavenet_cfg, "", WAVENET_WEIGHTS);
  char *lstm = nam_text("LSTM", k_lstm_cfg, "", LSTM_WEIGHTS);
  float *ir = new_buf(2048u);
  ir[0] = 1.0f;
  ir[2000] = 0.3f;
  pthread_t th;
  HX_CHECK(pthread_create(&th, NULL, stress_audio, &s) == 0, "audio thread starts");
  for (int i = 0; i < 3000; ++i) {
    float a, b;
    switch (i % 7) {
      case 0: load_ok(s.amp, wavenet); break;
      case 1: hx_amp_set_rig(s.amp, (hx_amp_rig_id_t)(i % HX_AMP_RIG_COUNT), 1); break;
      case 2: HX_CHECK(hx_amp_load_ir_mono(s.amp, ir, 2048u, 1) == 0, "IR loads"); break;
      case 3: hx_amp_unload_nam(s.amp); break;
      case 4: load_ok(s.amp, lstm); break;
      case 5: hx_amp_set_bypass(s.amp, i & 1); break;
      default: hx_amp_get_meters(s.amp, &a, &b); hx_amp_collect(s.amp); break;
    }
  }
  __atomic_store_n(&s.stop, 1, __ATOMIC_RELEASE);
  HX_CHECK(pthread_join(th, NULL) == 0, "audio thread ends");
  HX_CHECK(!s.bad, "audio stayed clean during 3000 live edits");
  hx_amp_free(s.amp);
  free(wavenet);
  free(lstm);
  free(ir);
  printf("[PASS] test_two_thread_stress (3000 live edits)\n");
}
#endif

/* 22. CPU cost. clock() counts processor time, so a busy machine does not distort it much */
static double cpu_percent(hx_hypnoamp_t *amp, const float *in, float *l, float *r, uint32_t n, int stereo) {
  double best = 1.0e9;
  for (int pass = 0; pass < 4; ++pass) {
    const clock_t t0 = clock();
    for (uint32_t off = 0; off + 256u <= n; off += 256u) {
      if (stereo) hx_amp_process_stereo(amp, in + off, in + off, l + off, r + off, 256u);
      else hx_amp_process_mono(amp, in + off, l + off, 256u);
    }
    const double pct = 100.0 * ((double)(clock() - t0) / (double)CLOCKS_PER_SEC) / ((double)n / (double)amp->sample_rate);
    if (pct < best) best = pct;
  }
  return best;
}

static void test_cpu_benchmark(void) {
  enum { N = 48000 };
  float *in = new_buf(N), *l = new_buf(N), *r = new_buf(N), *ir = new_buf(2048u);
  for (uint32_t i = 0; i < N; ++i) in[i] = 0.3f * sinf((float)i * 0.02f);
  for (uint32_t i = 0; i < 2048u; ++i) ir[i] = i ? 0.001f * sinf((float)i) : 1.0f;
  hx_hypnoamp_t *amp = new_amp(TEST_SR);
  HX_CHECK(hx_amp_load_builtin_cab(amp, HX_AMP_CAB_OFF) == 0, "cab off");
  hx_amp_prime(amp);
  const double amp_only = cpu_percent(amp, in, l, r, N, 1);
  HX_CHECK(hx_amp_load_ir_stereo(amp, ir, ir, 2048u, 1) == 0, "IR loads");
  hx_amp_prime(amp);
  const double with_cab = cpu_percent(amp, in, l, r, N, 1);
  const double conv = with_cab - amp_only;
  /* A capture the size of NAM's "standard" preset (13,802 weights), mono like a guitar input */
  text_t cfg = {NULL, 0u, 0u};
  text_add(&cfg, "{\"layers\":[");
  for (int a = 0; a < 2; ++a) {
    text_add(&cfg, a ? ",{\"input_size\":16,\"head_size\":1,\"channels\":8,\"head_bias\":true"
                     : "{\"input_size\":1,\"head_size\":8,\"channels\":16,\"head_bias\":false");
    text_add(&cfg, ",\"condition_size\":1,\"kernel_size\":3,\"activation\":\"Tanh\",\"gated\":false,"
                   "\"dilations\":[1,2,4,8,16,32,64,128,256,512]}");
  }
  text_add(&cfg, "],\"head\":null,\"head_scale\":0.02}");
  char *json = nam_text("WaveNet", cfg.s, "", 13802u);
  load_ok(amp, json);
  HX_CHECK(hx_amp_get_nam_info(amp)->mode == HX_NAM_MODE_NEURAL, "standard capture runs neurally");
  hx_amp_prime(amp);
  const double capture = cpu_percent(amp, in, l, r, N, 0);
  printf("       CPU, 48 kHz, one core: preamp + tone + power (stereo) %.2f%%\n", amp_only);
  printf("       CPU, 2048-tap stereo cab convolver: %.2f%% of one core = %.2f ms per second of audio (target < 3%%)\n",
         conv, conv * 10.0);
  printf("       CPU, standard WaveNet capture + 2048-tap cab (mono): %.2f%% of one core\n", capture);
#if defined(HX_TEST_ENFORCE_CPU)
  HX_CHECK(conv < 3.0, "convolver under 3% of one core");
#endif
  hx_amp_free(amp);
  free(json);
  free(cfg.s);
  free(in);
  free(l);
  free(r);
  free(ir);
  printf("[PASS] test_cpu_benchmark\n");
}

int main(void) {
  static void (*const tests[])(void) = {
    test_nan_inf_subnormal_safety,
    test_block_size_invariance,
    test_click_free_bypass_and_presets,
    test_nam_json_loader,
    test_ir_impulse_accuracy,
    test_human_touch_and_sag,
    test_json_depth_cap,
    test_truncated_files,
    test_locale_independent_numbers,
    test_numeric_bounds,
    test_utf8_names,
    test_builtin_cab_rate_parity,
    test_wav_ir_resampling,
    test_click_free_model_and_cab_swaps,
    test_exact_nam_inference,
    test_nam_rate_conversion,
    test_reported_latency,
    test_honest_mode_labels,
    test_high_gain_aliasing,
    test_block_invariance_everything,
    test_handoff_bookkeeping,
    test_audio_thread_never_allocates,
#ifdef HX_TEST_PTHREADS
    test_two_thread_stress,
#endif
    test_cpu_benchmark
  };
  const int count = (int)(sizeof(tests) / sizeof(tests[0]));
  for (int i = 0; i < count; ++i) {
    tests[i]();
    fflush(stdout);
  }
  printf("ALL HYPNOAMP DSP TESTS PASSED (%d/%d)\n", count, count);
  return 0;
}
