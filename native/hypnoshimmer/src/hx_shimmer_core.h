/*
 * HypnoShimmer — Octave-Up Spectral Shimmer Hall Reverb (8-line Hadamard FDN).
 *
 * Signal flow (zero latency, zero audio-thread allocations):
 *   1. 12 dB/oct Butterworth Low Cut & High Cut biquads (wet path only).
 *   2. Stereo Pre-Delay (0..250 ms) on the wet path.
 *   3. Early Reflections: 6 stereo taps per channel.
 *   4. Input Diffusion: 4 cascaded Schroeder all-pass filters per channel.
 *   5. 8-line FDN with normalized 8x8 Hadamard matrix, per-line frequency-dependent
 *      decay (hoisted per-block exp() optimization), LFO delay modulation, and Freeze.
 *   6. Octave-Up (+12 st Hann-windowed dual-tap) Spectral Shimmer in feedback path.
 *   7. M/S Stereo Width + Dry/Wet Mix (0% is bit-for-bit dry).
 *
 * Copyright (C) 2026 HypnoMix Contributors — GPL-2.0-or-later
 */

#ifndef HX_SHIMMER_CORE_H
#define HX_SHIMMER_CORE_H

#ifndef _USE_MATH_DEFINES
#define _USE_MATH_DEFINES
#endif
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define HXSH_NUM_LINES       8
#define HXSH_NUM_AP          4
#define HXSH_NUM_ER_TAPS     6
#define HXSH_MAX_PREDELAY_MS 250.0
#define HXSH_MAX_SIZE        2.0
#define HXSH_MOD_DEPTH_MS    0.85
#define HXSH_HADAMARD_NORM   0.35355339059327376f
#define HXSH_DENORM_EPS      1e-25f
#define HXSH_SHIMMER_BUF_SZ  4096
#define HXSH_SHIMMER_MASK    (HXSH_SHIMMER_BUF_SZ - 1)
#define HXSH_SHIMMER_GRAIN   2048.0f

/* ---- Denormal control for the audio thread ---- */
#ifndef HX_FPSTATE_DEFINED
#define HX_FPSTATE_DEFINED
#if defined(__aarch64__) && defined(__GNUC__)
typedef unsigned long long hx_fpstate;
static inline hx_fpstate hx_ftz_enter(void) {
	hx_fpstate o;
	__asm__ __volatile__("mrs %0, fpcr" : "=r"(o));
	__asm__ __volatile__("msr fpcr, %0" : : "r"(o | (1ULL << 24)));
	return o;
}
static inline void hx_ftz_leave(hx_fpstate o) {
	__asm__ __volatile__("msr fpcr, %0" : : "r"(o));
}
#elif defined(__SSE2__) || defined(__x86_64__)
#include <xmmintrin.h>
typedef unsigned int hx_fpstate;
static inline hx_fpstate hx_ftz_enter(void) {
	hx_fpstate o = _mm_getcsr();
	_mm_setcsr(o | 0x8040u);
	return o;
}
static inline void hx_ftz_leave(hx_fpstate o) {
	_mm_setcsr(o);
}
#else
typedef unsigned int hx_fpstate;
static inline hx_fpstate hx_ftz_enter(void) { return 0; }
static inline void hx_ftz_leave(hx_fpstate o) { (void)o; }
#endif
#endif

enum {
	HXSH_P_SIZE = 0,     /* 0.25 .. 2.0 (def 1.0) */
	HXSH_P_DECAY,        /* 0.2 .. 30.0 s (def 2.5) */
	HXSH_P_PREDELAY,     /* 0.0 .. 250.0 ms (def 15.0) */
	HXSH_P_DAMPING,      /* 500.0 .. 16000.0 Hz (def 4500.0) */
	HXSH_P_LOW_CUT,      /* 20.0 .. 2000.0 Hz (def 80.0) */
	HXSH_P_HIGH_CUT,     /* 1000.0 .. 20000.0 Hz (def 16000.0) */
	HXSH_P_MODULATION,   /* 0.0 .. 100.0 % (def 35.0) */
	HXSH_P_WIDTH,        /* 0.0 .. 100.0 % (def 100.0) */
	HXSH_P_SHIMMER,      /* 0.0 .. 100.0 % (def 28.0) */
	HXSH_P_MIX,          /* 0.0 .. 100.0 % (def 35.0) */
	HXSH_P_FREEZE,       /* 0 / 1 (def 0) */
	HXSH_P_DIFFUSION,    /* 0.0 .. 100.0 % (def 75.0) */
	HXSH_P_ER_LEVEL,     /* 0.0 .. 100.0 % (def 35.0) */
	HXSH_P_ENABLE,       /* 0 / 1 (def 1) */
	HXSH_NUM_PARAMS
};

typedef struct {
	const char* name;
	const char* module;
	float min, max, def;
	int stepped;
} hxsh_param_info;

static const hxsh_param_info hxsh_param_table[HXSH_NUM_PARAMS] = {
	{"Size",              "Space",    0.25f,     2.0f,     1.0f, 0},
	{"Decay",             "Space",    0.2f,     30.0f,     2.5f, 0},
	{"Pre-Delay",         "Space",    0.0f,    250.0f,    15.0f, 0},
	{"Damping",           "Tone",   500.0f,  16000.0f,  4500.0f, 0},
	{"Low Cut",           "Tone",    20.0f,   2000.0f,    80.0f, 0},
	{"High Cut",          "Tone",  1000.0f,  20000.0f, 16000.0f, 0},
	{"Modulation",        "Mod",      0.0f,    100.0f,    35.0f, 0},
	{"Width",             "Output",   0.0f,    100.0f,   100.0f, 0},
	{"Spectral Shimmer",  "Shimmer",  0.0f,    100.0f,    28.0f, 0},
	{"Mix",               "Output",   0.0f,    100.0f,    35.0f, 0},
	{"Freeze",            "Space",    0.0f,      1.0f,     0.0f, 1},
	{"Diffusion",         "Space",    0.0f,    100.0f,    75.0f, 0},
	{"Early Reflections", "Space",    0.0f,    100.0f,    35.0f, 0},
	{"Enable",            "Bypass",   0.0f,      1.0f,     1.0f, 1}
};

typedef struct {
	double b0, b1, b2, a1, a2;
	double z1, z2;
} hxsh_biquad;

typedef struct {
	float*   buf;
	uint32_t mask;
	uint32_t w;
} hxsh_delay;

typedef struct {
	double sr;
	float  p[HXSH_NUM_PARAMS];

	float    shimmer_buf[2][HXSH_SHIMMER_BUF_SZ];
	uint32_t shimmer_w;
	float    shimmer_ph[2];
	float    shimmer_hp_lp[2];
	float    s_shimmer;

	hxsh_biquad hpf[2];
	hxsh_biquad lpf[2];
	float       last_low_cut;
	float       last_high_cut;
	bool        lpf_active;

	hxsh_delay predelay[2];
	hxsh_delay er_delay[2];
	hxsh_delay ap[2][HXSH_NUM_AP];
	uint32_t   ap_len[2][HXSH_NUM_AP];

	hxsh_delay fdn[HXSH_NUM_LINES];
	float      fdn_lp[HXSH_NUM_LINES];
	float      fdn_low_lp[HXSH_NUM_LINES];
	double     lfo_phase[HXSH_NUM_LINES];
	double     lfo_inc[HXSH_NUM_LINES];

	float  s_mix;
	float  s_width;
	float  s_er;
	float  s_mod;
	double s_predelay;
	float  s_freeze_in;
	float  smooth_coeff;
	double s_size;
	float  s_g[HXSH_NUM_LINES];
	float  s_gh[HXSH_NUM_LINES];
	float  s_gl[HXSH_NUM_LINES];
	float  size_coeff;
	bool   first_run;
} hx_shimmer;

static const double HXSH_FDN_BASE_MS[HXSH_NUM_LINES] = {
	29.3, 34.7, 41.1, 47.9, 53.3, 61.7, 67.3, 73.9
};
static const double HXSH_LFO_RATES[HXSH_NUM_LINES] = {
	0.17, 0.23, 0.29, 0.34, 0.39, 0.43, 0.49, 0.53
};
static const double HXSH_AP_MS[2][HXSH_NUM_AP] = {
	{2.96, 4.40, 7.90, 10.85},
	{3.27, 4.77, 8.27, 11.40}
};
static const double HXSH_ER_MS[2][HXSH_NUM_ER_TAPS] = {
	{0.0, 4.3, 9.7, 15.1, 21.8, 29.3},
	{0.0, 5.1, 10.9, 16.7, 23.5, 31.1}
};
static const float HXSH_ER_GAINS[HXSH_NUM_ER_TAPS] = {
	0.32f, -0.26f, 0.21f, -0.17f, 0.13f, -0.10f
};

static inline float hxsh_clampf(float x, float lo, float hi)
{
	return x > lo ? (x < hi ? x : hi) : lo;
}

static inline float hxsh_glide(float s, float t, float c)
{
	float ns = s + c * (t - s);
	return (ns == s || fabsf(t - ns) < 1e-20f) ? t : ns;
}

static inline double hxsh_glide_d(double s, double t, double c)
{
	double ns = s + c * (t - s);
	return (ns == s || fabs(t - ns) < 1e-20) ? t : ns;
}

static inline float hxsh_flush_denorm(float x)
{
	return (!isfinite(x) || fabsf(x) < HXSH_DENORM_EPS) ? 0.0f : x;
}

static inline uint32_t hxsh_next_pow2(uint32_t n)
{
	uint32_t p = 1;
	while (p < n) p <<= 1;
	return p;
}

static inline bool hxsh_delay_init(hxsh_delay* d, uint32_t min_len)
{
	uint32_t sz = hxsh_next_pow2(min_len + 8u);
	d->buf = (float*)calloc(sz, sizeof(float));
	if (!d->buf) return false;
	d->mask = sz - 1u;
	d->w = 0;
	return true;
}

static inline void hxsh_delay_free(hxsh_delay* d)
{
	free(d->buf);
	d->buf = NULL;
	d->mask = 0;
	d->w = 0;
}

static inline void hxsh_delay_clear(hxsh_delay* d)
{
	if (d->buf) memset(d->buf, 0, (size_t)(d->mask + 1u) * sizeof(float));
	d->w = 0;
}

static inline void hxsh_delay_write(hxsh_delay* d, float x)
{
	d->buf[d->w] = x;
	d->w = (d->w + 1u) & d->mask;
}

static inline float hxsh_delay_read_int(const hxsh_delay* d, uint32_t delay_samples)
{
	if (delay_samples > d->mask) delay_samples = d->mask;
	return d->buf[(d->w - 1u - delay_samples) & d->mask];
}

static inline float hxsh_delay_read_frac(const hxsh_delay* d, float delay_samples)
{
	if (delay_samples < 0.0f) delay_samples = 0.0f;
	float max_d = (float)(d->mask > 2u ? d->mask - 2u : 0u);
	if (delay_samples > max_d) delay_samples = max_d;
	uint32_t di = (uint32_t)delay_samples;
	float f = delay_samples - (float)di;
	uint32_t i0 = (d->w - 1u - di) & d->mask;
	uint32_t i1 = (i0 - 1u) & d->mask;
	return d->buf[i0] + f * (d->buf[i1] - d->buf[i0]);
}

static inline void hxsh_biquad_set_hpf(hxsh_biquad* b, double fc, double sr)
{
	double f = fc;
	if (f < 10.0) f = 10.0;
	if (f > 0.45 * sr) f = 0.45 * sr;
	double w0 = 2.0 * M_PI * f / sr;
	double c = cos(w0), s = sin(w0);
	double al = s / sqrt(2.0);
	double a0 = 1.0 + al;
	b->b0 = ((1.0 + c) * 0.5) / a0;
	b->b1 = -(1.0 + c) / a0;
	b->b2 = ((1.0 + c) * 0.5) / a0;
	b->a1 = (-2.0 * c) / a0;
	b->a2 = (1.0 - al) / a0;
}

static inline void hxsh_biquad_set_lpf(hxsh_biquad* b, double fc, double sr)
{
	double f = fc;
	if (f < 20.0) f = 20.0;
	if (f > 0.45 * sr) f = 0.45 * sr;
	double w0 = 2.0 * M_PI * f / sr;
	double c = cos(w0), s = sin(w0);
	double al = s / sqrt(2.0);
	double a0 = 1.0 + al;
	b->b0 = ((1.0 - c) * 0.5) / a0;
	b->b1 = (1.0 - c) / a0;
	b->b2 = ((1.0 - c) * 0.5) / a0;
	b->a1 = (-2.0 * c) / a0;
	b->a2 = (1.0 - al) / a0;
}

static inline float hxsh_biquad_process(hxsh_biquad* b, float in)
{
	double x = (double)in;
	double y = b->b0 * x + b->z1;
	b->z1 = b->b1 * x - b->a1 * y + b->z2;
	b->z2 = b->b2 * x - b->a2 * y;
	if (!isfinite(b->z1) || fabs(b->z1) < 1e-25) b->z1 = 0.0;
	if (!isfinite(b->z2) || fabs(b->z2) < 1e-25) b->z2 = 0.0;
	return hxsh_flush_denorm((float)y);
}

static inline void hxsh_hadamard8(float v[HXSH_NUM_LINES])
{
	float a, b;
	a = v[0]; b = v[1]; v[0] = a + b; v[1] = a - b;
	a = v[2]; b = v[3]; v[2] = a + b; v[3] = a - b;
	a = v[4]; b = v[5]; v[4] = a + b; v[5] = a - b;
	a = v[6]; b = v[7]; v[6] = a + b; v[7] = a - b;

	a = v[0]; b = v[2]; v[0] = a + b; v[2] = a - b;
	a = v[1]; b = v[3]; v[1] = a + b; v[3] = a - b;
	a = v[4]; b = v[6]; v[4] = a + b; v[6] = a - b;
	a = v[5]; b = v[7]; v[5] = a + b; v[7] = a - b;

	a = v[0]; b = v[4]; v[0] = (a + b) * HXSH_HADAMARD_NORM; v[4] = (a - b) * HXSH_HADAMARD_NORM;
	a = v[1]; b = v[5]; v[1] = (a + b) * HXSH_HADAMARD_NORM; v[5] = (a - b) * HXSH_HADAMARD_NORM;
	a = v[2]; b = v[6]; v[2] = (a + b) * HXSH_HADAMARD_NORM; v[6] = (a - b) * HXSH_HADAMARD_NORM;
	a = v[3]; b = v[7]; v[3] = (a + b) * HXSH_HADAMARD_NORM; v[7] = (a - b) * HXSH_HADAMARD_NORM;
}

static inline void hx_shimmer_free(hx_shimmer* s)
{
	if (!s) return;
	for (int c = 0; c < 2; ++c) {
		hxsh_delay_free(&s->predelay[c]);
		hxsh_delay_free(&s->er_delay[c]);
		for (int k = 0; k < HXSH_NUM_AP; ++k) hxsh_delay_free(&s->ap[c][k]);
	}
	for (int i = 0; i < HXSH_NUM_LINES; ++i) hxsh_delay_free(&s->fdn[i]);
}

static inline void hx_shimmer_clear_state(hx_shimmer* s)
{
	for (int c = 0; c < 2; ++c) {
		s->hpf[c].z1 = s->hpf[c].z2 = 0.0;
		s->lpf[c].z1 = s->lpf[c].z2 = 0.0;
		hxsh_delay_clear(&s->predelay[c]);
		hxsh_delay_clear(&s->er_delay[c]);
		for (int k = 0; k < HXSH_NUM_AP; ++k) hxsh_delay_clear(&s->ap[c][k]);
	}
	for (int i = 0; i < HXSH_NUM_LINES; ++i) {
		hxsh_delay_clear(&s->fdn[i]);
		s->fdn_lp[i] = 0.0f;
		s->fdn_low_lp[i] = 0.0f;
		s->lfo_phase[i] = (double)i * (2.0 * M_PI / (double)HXSH_NUM_LINES);
	}
	s->last_low_cut = -1.0f;
	s->last_high_cut = -1.0f;
	s->first_run = true;
	memset(s->shimmer_buf, 0, sizeof(s->shimmer_buf));
	s->shimmer_w = 0;
	s->shimmer_ph[0] = 0.0f;
	s->shimmer_ph[1] = 0.5f;
	s->shimmer_hp_lp[0] = 0.0f;
	s->shimmer_hp_lp[1] = 0.0f;
	s->s_shimmer = 0.0f;
}

static inline bool hx_shimmer_init(hx_shimmer* s, double sr)
{
	hx_shimmer_free(s);
	memset(s, 0, sizeof(*s));
	s->sr = (isfinite(sr) && sr >= 8000.0 && sr <= 768000.0) ? sr : 48000.0;
	for (int i = 0; i < HXSH_NUM_PARAMS; ++i) s->p[i] = hxsh_param_table[i].def;

	s->smooth_coeff = (float)(1.0 - exp(-1.0 / (0.015 * s->sr)));
	s->size_coeff   = (float)(1.0 - exp(-1.0 / (0.08 * s->sr)));

	uint32_t pre_max = (uint32_t)ceil(HXSH_MAX_PREDELAY_MS * 0.001 * s->sr) + 16u;
	uint32_t er_max  = (uint32_t)ceil(35.0 * HXSH_MAX_SIZE * 0.001 * s->sr) + 16u;

	for (int c = 0; c < 2; ++c) {
		if (!hxsh_delay_init(&s->predelay[c], pre_max) ||
		    !hxsh_delay_init(&s->er_delay[c], er_max)) {
			hx_shimmer_free(s);
			return false;
		}
		for (int k = 0; k < HXSH_NUM_AP; ++k) {
			uint32_t len = (uint32_t)lround(HXSH_AP_MS[c][k] * 0.001 * s->sr);
			if (len < 1u) len = 1u;
			s->ap_len[c][k] = len;
			if (!hxsh_delay_init(&s->ap[c][k], len + 4u)) {
				hx_shimmer_free(s);
				return false;
			}
		}
	}

	for (int i = 0; i < HXSH_NUM_LINES; ++i) {
		double max_ms = HXSH_FDN_BASE_MS[i] * HXSH_MAX_SIZE + HXSH_MOD_DEPTH_MS * 1.5 + 4.0;
		uint32_t max_samp = (uint32_t)ceil(max_ms * 0.001 * s->sr) + 16u;
		if (!hxsh_delay_init(&s->fdn[i], max_samp)) {
			hx_shimmer_free(s);
			return false;
		}
		s->lfo_phase[i] = (double)i * (2.0 * M_PI / (double)HXSH_NUM_LINES);
		s->lfo_inc[i]   = 2.0 * M_PI * HXSH_LFO_RATES[i] / s->sr;
	}

	hx_shimmer_clear_state(s);
	return true;
}

static inline void hx_shimmer_process(hx_shimmer* s, const float* in_l, const float* in_r,
                                      float* out_l, float* out_r, uint32_t n_samples)
{
	if (!s || !in_l || !in_r || !out_l || !out_r || n_samples == 0) return;

	const bool  enabled     = s->p[HXSH_P_ENABLE] >= 0.5f;
	const float size        = hxsh_clampf(s->p[HXSH_P_SIZE], 0.25f, 2.0f);
	const float decay       = hxsh_clampf(s->p[HXSH_P_DECAY], 0.2f, 30.0f);
	const float predelay_ms = hxsh_clampf(s->p[HXSH_P_PREDELAY], 0.0f, 250.0f);
	const float hd_freq     = hxsh_clampf(s->p[HXSH_P_DAMPING], 500.0f, 16000.0f);
	const float hd_ratio    = 0.5f;
	const float ld_ratio    = 1.0f;
	const float low_cut     = hxsh_clampf(s->p[HXSH_P_LOW_CUT], 20.0f, 2000.0f);
	const float high_cut    = hxsh_clampf(s->p[HXSH_P_HIGH_CUT], 1000.0f, 20000.0f);
	const float mod_target  = hxsh_clampf(s->p[HXSH_P_MODULATION], 0.0f, 100.0f) * 0.01f;
	const float width_t     = hxsh_clampf(s->p[HXSH_P_WIDTH], 0.0f, 100.0f) * 0.01f;
	const float shimmer_t   = hxsh_clampf(s->p[HXSH_P_SHIMMER], 0.0f, 100.0f) * 0.01f;
	const float mix_target  = enabled ? (hxsh_clampf(s->p[HXSH_P_MIX], 0.0f, 100.0f) * 0.01f) : 0.0f;
	const bool  freeze      = s->p[HXSH_P_FREEZE] >= 0.5f;
	const float diff_g      = hxsh_clampf(s->p[HXSH_P_DIFFUSION], 0.0f, 100.0f) * 0.0065f;
	const float er_target   = hxsh_clampf(s->p[HXSH_P_ER_LEVEL], 0.0f, 100.0f) * 0.01f;

	const double predelay_t = (double)predelay_ms * 0.001 * s->sr;
	const float freeze_in_t = freeze ? 0.0f : 1.0f;

	/* Hoisted per-block loop gains & filter exp() coefficients */
	float t_g[HXSH_NUM_LINES], t_gh[HXSH_NUM_LINES], t_gl[HXSH_NUM_LINES];
	for (int i = 0; i < HXSH_NUM_LINES; ++i) {
		if (freeze) {
			t_g[i] = t_gh[i] = t_gl[i] = 1.0f;
			continue;
		}
		double t_sec = HXSH_FDN_BASE_MS[i] * (double)size * 0.001;
		double gm = pow(10.0, -3.0 * t_sec / (double)decay);
		double gh = pow(10.0, -3.0 * t_sec / ((double)decay * (double)hd_ratio));
		double gl = gm;
		if (gm > 0.9999) gm = 0.9999;
		if (gh > gm) gh = gm;
		if (gh < 0.001 * gm) gh = 0.001 * gm;
		if (fabsf(ld_ratio - 1.0f) > 1e-3f) {
			gl = pow(10.0, -3.0 * t_sec / ((double)decay * (double)ld_ratio));
			if (gl > 0.9998) gl = 0.9998;
		}
		t_g[i]  = (float)gm;
		t_gh[i] = (float)gh;
		t_gl[i] = (float)gl;
	}

	if (s->first_run) {
		s->s_mix       = mix_target;
		s->s_width     = width_t;
		s->s_er        = er_target;
		s->s_mod       = mod_target;
		s->s_predelay  = predelay_t;
		s->s_freeze_in = freeze_in_t;
		s->s_shimmer   = shimmer_t;
		s->s_size      = (double)size;
		for (int i = 0; i < HXSH_NUM_LINES; ++i) {
			s->s_g[i]  = t_g[i];
			s->s_gh[i] = t_gh[i];
			s->s_gl[i] = t_gl[i];
		}
		s->first_run = false;
	}

	if (mix_target == 0.0f && s->s_mix < 1e-6f) {
		s->s_mix = 0.0f;
		if (out_l != in_l) memcpy(out_l, in_l, (size_t)n_samples * sizeof(float));
		if (out_r != in_r) memcpy(out_r, in_r, (size_t)n_samples * sizeof(float));
		return;
	}

	if (low_cut != s->last_low_cut) {
		hxsh_biquad_set_hpf(&s->hpf[0], (double)low_cut, s->sr);
		hxsh_biquad_set_hpf(&s->hpf[1], (double)low_cut, s->sr);
		s->last_low_cut = low_cut;
	}
	if (high_cut != s->last_high_cut) {
		s->lpf_active = (high_cut < 19950.0f) && ((double)high_cut < 0.45 * s->sr);
		if (s->lpf_active) {
			hxsh_biquad_set_lpf(&s->lpf[0], (double)high_cut, s->sr);
			hxsh_biquad_set_lpf(&s->lpf[1], (double)high_cut, s->sr);
		}
		s->last_high_cut = high_cut;
	}

	const float mod_base_samp = (float)(HXSH_MOD_DEPTH_MS * 0.001 * s->sr);
	const float lp_a  = (float)exp(-2.0 * M_PI * (double)hd_freq / s->sr);
	const float lp_b  = 1.0f - lp_a;
	const float low_a = (float)exp(-2.0 * M_PI * 250.0 / s->sr);
	const float low_b = 1.0f - low_a;
	const float sh_a  = (float)exp(-2.0 * M_PI * 600.0 / s->sr);
	const float sc    = s->smooth_coeff;

	for (uint32_t n = 0; n < n_samples; ++n) {
		const float raw_l = in_l[n];
		const float raw_r = in_r[n];

		s->s_mix       = hxsh_glide(s->s_mix, mix_target, sc);
		s->s_width     = hxsh_glide(s->s_width, width_t, sc);
		s->s_er        = hxsh_glide(s->s_er, er_target, sc);
		s->s_mod       = hxsh_glide(s->s_mod, mod_target, sc);
		s->s_predelay  = hxsh_glide_d(s->s_predelay, predelay_t, (double)sc);
		s->s_freeze_in = hxsh_glide(s->s_freeze_in, freeze_in_t, sc);
		s->s_shimmer   = hxsh_glide(s->s_shimmer, shimmer_t, sc);
		s->s_size      = hxsh_glide_d(s->s_size, (double)size, (double)s->size_coeff);

		const float ssr = (float)(s->s_size * 0.001 * s->sr);
		const bool frozen = s->s_freeze_in == 0.0f;
		const float mod_depth_samp = mod_base_samp * (s->s_mod * 1.4f);

		float safe_l = (isfinite(raw_l) && fabsf(raw_l) < 1e6f) ? raw_l : 0.0f;
		float safe_r = (isfinite(raw_r) && fabsf(raw_r) < 1e6f) ? raw_r : 0.0f;

		float xl = hxsh_biquad_process(&s->hpf[0], safe_l);
		float xr = hxsh_biquad_process(&s->hpf[1], safe_r);
		if (s->lpf_active) {
			xl = hxsh_biquad_process(&s->lpf[0], xl);
			xr = hxsh_biquad_process(&s->lpf[1], xr);
		}

		hxsh_delay_write(&s->predelay[0], xl);
		hxsh_delay_write(&s->predelay[1], xr);
		float pl = hxsh_delay_read_frac(&s->predelay[0], (float)s->s_predelay);
		float pr = hxsh_delay_read_frac(&s->predelay[1], (float)s->s_predelay);

		hxsh_delay_write(&s->er_delay[0], pl);
		hxsh_delay_write(&s->er_delay[1], pr);
		float erl = 0.0f, err = 0.0f;
		if (s->s_er > 1e-5f) {
			for (int t = 0; t < HXSH_NUM_ER_TAPS; ++t) {
				erl += HXSH_ER_GAINS[t] * hxsh_delay_read_frac(&s->er_delay[0], (float)HXSH_ER_MS[0][t] * ssr);
				err += HXSH_ER_GAINS[t] * hxsh_delay_read_frac(&s->er_delay[1], (float)HXSH_ER_MS[1][t] * ssr);
			}
			erl *= s->s_er;
			err *= s->s_er;
		}

		float dl = pl, dr = pr;
		if (diff_g > 1e-5f) {
			for (int k = 0; k < HXSH_NUM_AP; ++k) {
				float d_out = hxsh_delay_read_int(&s->ap[0][k], s->ap_len[0][k] - 1u);
				float v     = dl - diff_g * d_out;
				hxsh_delay_write(&s->ap[0][k], hxsh_flush_denorm(v));
				dl = diff_g * v + d_out;

				d_out = hxsh_delay_read_int(&s->ap[1][k], s->ap_len[1][k] - 1u);
				v     = dr - diff_g * d_out;
				hxsh_delay_write(&s->ap[1][k], hxsh_flush_denorm(v));
				dr = diff_g * v + d_out;
			}
		}

		float tap[HXSH_NUM_LINES];
		for (int i = 0; i < HXSH_NUM_LINES; ++i) {
			float base = (float)HXSH_FDN_BASE_MS[i] * ssr;
			if (base < 16.0f) base = 16.0f;
			if (frozen) {
				tap[i] = hxsh_delay_read_int(&s->fdn[i], (uint32_t)base);
			} else {
				const float fz = 1.0f - s->s_freeze_in;
				float mod = (float)sin(s->lfo_phase[i]) * mod_depth_samp;
				s->lfo_phase[i] += s->lfo_inc[i];
				if (s->lfo_phase[i] >= 2.0 * M_PI) s->lfo_phase[i] -= 2.0 * M_PI;
				tap[i] = hxsh_delay_read_frac(&s->fdn[i], (1.0f - fz) * (base + mod) + fz * floorf(base));
			}
		}

		float fdn_l = 0.5f * (tap[0] - tap[2] + tap[4] - tap[6]);
		float fdn_r = 0.5f * (tap[1] - tap[3] + tap[5] - tap[7]);

		for (int i = 0; i < HXSH_NUM_LINES; ++i) {
			float x = tap[i];
			s->s_g[i]  = hxsh_glide(s->s_g[i], t_g[i], sc);
			s->s_gh[i] = hxsh_glide(s->s_gh[i], t_gh[i], sc);
			s->s_gl[i] = hxsh_glide(s->s_gl[i], t_gl[i], sc);
			const float g    = s->s_g[i];
			const float k_hi = g > 1e-9f ? hxsh_clampf(1.0f - s->s_gh[i] / g, 0.0f, 0.999f) : 0.0f;
			const float k_lo = g > 1e-9f ? s->s_gl[i] / g - 1.0f : 0.0f;

			float lp = lp_b * x + lp_a * s->fdn_lp[i];
			s->fdn_lp[i] = hxsh_flush_denorm(lp);
			x = x - k_hi * (x - lp);

			float llp = low_b * x + low_a * s->fdn_low_lp[i];
			s->fdn_low_lp[i] = hxsh_flush_denorm(llp);
			x = x + k_lo * llp;
			x *= g;
			tap[i] = hxsh_flush_denorm(x);
		}

		hxsh_hadamard8(tap);

		/* Octave-Up Spectral Shimmer (+12 st Hann-windowed dual-tap sparkle) */
		float sh_l = 0.0f, sh_r = 0.0f;
		if (s->s_shimmer > 1e-4f && !frozen) {
			const uint32_t sw = s->shimmer_w;
			s->shimmer_buf[0][sw] = fdn_l;
			s->shimmer_buf[1][sw] = fdn_r;
			s->shimmer_w = (sw + 1u) & HXSH_SHIMMER_MASK;

			const float ph_inc = 1.0f / HXSH_SHIMMER_GRAIN;
			for (int g = 0; g < 2; ++g) {
				float ph = s->shimmer_ph[g] + ph_inc;
				if (ph >= 1.0f) ph -= 1.0f;
				s->shimmer_ph[g] = ph;
				float win = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * ph));
				float d = (1.0f - ph) * HXSH_SHIMMER_GRAIN + 4.0f;
				uint32_t di = (uint32_t)d;
				float fr = d - (float)di;
				uint32_t i0 = (sw - di) & HXSH_SHIMMER_MASK;
				uint32_t i1 = (i0 - 1u) & HXSH_SHIMMER_MASK;
				sh_l += win * (s->shimmer_buf[0][i0] + fr * (s->shimmer_buf[0][i1] - s->shimmer_buf[0][i0]));
				sh_r += win * (s->shimmer_buf[1][i0] + fr * (s->shimmer_buf[1][i1] - s->shimmer_buf[1][i0]));
			}
			s->shimmer_hp_lp[0] = hxsh_flush_denorm((1.0f - sh_a) * sh_l + sh_a * s->shimmer_hp_lp[0]);
			s->shimmer_hp_lp[1] = hxsh_flush_denorm((1.0f - sh_a) * sh_r + sh_a * s->shimmer_hp_lp[1]);
			sh_l = tanhf((sh_l - s->shimmer_hp_lp[0]) * 1.15f) * s->s_shimmer * 0.28f;
			sh_r = tanhf((sh_r - s->shimmer_hp_lp[1]) * 1.15f) * s->s_shimmer * 0.28f;
		}

		const float fin = s->s_freeze_in * 0.5f;
		const float il  = dl * fin + sh_l;
		const float ir  = dr * fin + sh_r;
		hxsh_delay_write(&s->fdn[0], hxsh_flush_denorm(tap[0] + il));
		hxsh_delay_write(&s->fdn[1], hxsh_flush_denorm(tap[1] + ir));
		hxsh_delay_write(&s->fdn[2], hxsh_flush_denorm(tap[2] - il));
		hxsh_delay_write(&s->fdn[3], hxsh_flush_denorm(tap[3] - ir));
		hxsh_delay_write(&s->fdn[4], hxsh_flush_denorm(tap[4] + il));
		hxsh_delay_write(&s->fdn[5], hxsh_flush_denorm(tap[5] + ir));
		hxsh_delay_write(&s->fdn[6], hxsh_flush_denorm(tap[6] - il));
		hxsh_delay_write(&s->fdn[7], hxsh_flush_denorm(tap[7] - ir));

		float wl = fdn_l + erl;
		float wr = fdn_r + err;
		float mid  = 0.5f * (wl + wr);
		float side = 0.5f * (wl - wr) * s->s_width;
		wl = mid + side;
		wr = mid - side;

		float m = s->s_mix;
		float yl = (1.0f - m) * safe_l + m * wl;
		float yr = (1.0f - m) * safe_r + m * wr;
		out_l[n] = yl;
		out_r[n] = yr;
	}
}

#endif /* HX_SHIMMER_CORE_H */
