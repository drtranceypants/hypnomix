/*
 * HypnoDrumGate — Zero-latency 6-band LR2 phase-aligned drum bleed gate & transient shaper.
 *
 * Splits stereo audio into 6 phase-aligned frequency bands (Sub <120 Hz, Low 120-400 Hz,
 * Low-Mid 400-1200 Hz, Mid 1.2-3.5 kHz, Presence 3.5-7 kHz, Air/Cymbal >7 kHz) using
 * cascaded 2nd-order Linkwitz-Riley (LR2) crossovers with exact AP_x = LP_x + HP_x
 * phase compensation (0.000000 dB flat magnitude sum when gate is open).
 *
 * Zero heap allocations and zero file I/O in audio-thread functions.
 * Copyright (C) 2026 HypnoMix Contributors — MIT License
 */

#ifndef HX_DRUMGATE_CORE_H
#define HX_DRUMGATE_CORE_H

#ifndef _USE_MATH_DEFINES
#define _USE_MATH_DEFINES
#endif
#include <math.h>
#include <stdint.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define HXDG_NUM_BANDS  6
#define HXDG_NUM_XOVERS 5
#define HXDG_DENORM_EPS 1e-24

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
	HXDG_P_THRESHOLD = 0, /* -60 .. 0 dB (def -24) */
	HXDG_P_HIGH_BIAS,     /* 0 .. +24 dB (def +6) */
	HXDG_P_RANGE,         /* -48 .. 0 dB (def -24) */
	HXDG_P_ATTACK,        /* 0.2 .. 20 ms (def 1.0) */
	HXDG_P_HOLD,          /* 0 .. 200 ms (def 0.0) */
	HXDG_P_RELEASE,       /* 15 .. 300 ms (def 55.0) */
	HXDG_P_PUNCH,         /* -100 .. +100 % (def 0.0) */
	HXDG_P_MIX,           /* 0 .. 100 % (def 100.0) */
	HXDG_P_OUTPUT,        /* -12 .. +12 dB (def 0.0) */
	HXDG_P_ENABLE,        /* 0 / 1 (def 1.0) */
	HXDG_NUM_PARAMS
};

typedef struct {
	const char* name;
	const char* module;
	float min, max, def;
	int stepped;
} hxdg_param_info;

static const hxdg_param_info hxdg_param_table[HXDG_NUM_PARAMS] = {
	{"Threshold",         "Gate",      -60.0f,   0.0f, -24.0f, 0},
	{"Cymbal Bleed Bias", "Gate",        0.0f,  24.0f,   6.0f, 0},
	{"Range",             "Gate",      -48.0f,   0.0f, -24.0f, 0},
	{"Attack",            "Envelope",    0.2f,  20.0f,   1.0f, 0},
	{"Hold",              "Envelope",    0.0f, 200.0f,   0.0f, 0},
	{"Release",           "Envelope",   15.0f, 300.0f,  55.0f, 0},
	{"Transient Punch",   "Shaper",   -100.0f, 100.0f,   0.0f, 0},
	{"Mix",               "Output",      0.0f, 100.0f, 100.0f, 0},
	{"Output Gain",       "Output",    -12.0f,  12.0f,   0.0f, 0},
	{"Enable",            "Bypass",      0.0f,   1.0f,   1.0f, 1}
};

typedef struct {
	double b0, b1, b2, a1, a2;
	double z1, z2;
} hxdg_bq;

typedef struct {
	double sr;
	float  p[HXDG_NUM_PARAMS];

	hxdg_bq lp_l[HXDG_NUM_XOVERS], hp_l[HXDG_NUM_XOVERS];
	hxdg_bq lp_r[HXDG_NUM_XOVERS], hp_r[HXDG_NUM_XOVERS];
	hxdg_bq ap_l[HXDG_NUM_XOVERS][HXDG_NUM_XOVERS];
	hxdg_bq ap_r[HXDG_NUM_XOVERS][HXDG_NUM_XOVERS];

	double env[HXDG_NUM_BANDS];
	double gain[HXDG_NUM_BANDS];
	double hold_rem[HXDG_NUM_BANDS];
	double fast_env[HXDG_NUM_BANDS];
	double slow_env[HXDG_NUM_BANDS];

	/* Smoothed control state */
	double s_mix;
	double s_out_lin;
	double s_punch;
	int    first_run;
} hx_drumgate;

static const double HXDG_XOVER_HZ[HXDG_NUM_XOVERS] = {120.0, 400.0, 1200.0, 3500.0, 7000.0};

static inline float hxdg_clampf(float v, float lo, float hi)
{
	return v > lo ? (v < hi ? v : hi) : lo;
}

static inline double hxdg_clampd(double v, double lo, double hi)
{
	return v > lo ? (v < hi ? v : hi) : lo;
}

static inline void hxdg_bq_lr2(hxdg_bq* lp, hxdg_bq* hp, hxdg_bq* ap, double sr, double fc)
{
	double f = hxdg_clampd(fc, 20.0, sr * 0.45);
	double w0 = 2.0 * M_PI * f / sr;
	double cw = cos(w0);
	double sw = sin(w0);
	double alpha = sw;
	double a0 = 1.0 + alpha;
	double a1 = -2.0 * cw / a0;
	double a2 = (1.0 - alpha) / a0;

	lp->b0 = ((1.0 - cw) * 0.5) / a0;
	lp->b1 = (1.0 - cw) / a0;
	lp->b2 = lp->b0;
	lp->a1 = a1;
	lp->a2 = a2;
	lp->z1 = 0.0;
	lp->z2 = 0.0;

	/* Inverted HP polarity so LP + HP sums to an exact unity-magnitude all-pass */
	hp->b0 = -((1.0 + cw) * 0.5) / a0;
	hp->b1 = (1.0 + cw) / a0;
	hp->b2 = hp->b0;
	hp->a1 = a1;
	hp->a2 = a2;
	hp->z1 = 0.0;
	hp->z2 = 0.0;

	ap->b0 = lp->b0 + hp->b0;
	ap->b1 = lp->b1 + hp->b1;
	ap->b2 = lp->b2 + hp->b2;
	ap->a1 = a1;
	ap->a2 = a2;
	ap->z1 = 0.0;
	ap->z2 = 0.0;
}

static inline double hxdg_bq_tick(hxdg_bq* q, double x)
{
	double y = q->b0 * x + q->z1;
	q->z1 = q->b1 * x - q->a1 * y + q->z2;
	q->z2 = q->b2 * x - q->a2 * y;
	if (!isfinite(q->z1) || fabs(q->z1) < HXDG_DENORM_EPS) q->z1 = 0.0;
	if (!isfinite(q->z2) || fabs(q->z2) < HXDG_DENORM_EPS) q->z2 = 0.0;
	return isfinite(y) ? y : 0.0;
}

static inline void hx_drumgate_clear_state(hx_drumgate* s)
{
	for (int x = 0; x < HXDG_NUM_XOVERS; ++x) {
		hxdg_bq ap_proto;
		hxdg_bq_lr2(&s->lp_l[x], &s->hp_l[x], &ap_proto, s->sr, HXDG_XOVER_HZ[x]);
		s->lp_r[x] = s->lp_l[x];
		s->hp_r[x] = s->hp_l[x];
		for (int b = 0; b < HXDG_NUM_XOVERS; ++b) {
			s->ap_l[x][b] = ap_proto;
			s->ap_r[x][b] = ap_proto;
		}
	}
	for (int b = 0; b < HXDG_NUM_BANDS; ++b) {
		s->env[b]      = 0.0;
		s->gain[b]     = 1.0;
		s->hold_rem[b] = 0.0;
		s->fast_env[b] = 0.0;
		s->slow_env[b] = 0.0;
	}
	s->first_run = 1;
}

static inline void hx_drumgate_init(hx_drumgate* s, double sr)
{
	memset(s, 0, sizeof(*s));
	s->sr = (isfinite(sr) && sr >= 8000.0 && sr <= 768000.0) ? sr : 48000.0;
	for (int i = 0; i < HXDG_NUM_PARAMS; ++i) {
		s->p[i] = hxdg_param_table[i].def;
	}
	hx_drumgate_clear_state(s);
}

static inline void hx_drumgate_process(hx_drumgate* s, const float* in_l, const float* in_r,
                                       float* out_l, float* out_r, uint32_t n_samples)
{
	if (!s || !in_l || !in_r || !out_l || !out_r || n_samples == 0) return;

	if (s->p[HXDG_P_ENABLE] < 0.5f) {
		if (out_l != in_l) memcpy(out_l, in_l, (size_t)n_samples * sizeof(float));
		if (out_r != in_r) memcpy(out_r, in_r, (size_t)n_samples * sizeof(float));
		return;
	}

	const double thresh_db = hxdg_clampd((double)s->p[HXDG_P_THRESHOLD], -60.0, 0.0);
	const double hi_bias   = hxdg_clampd((double)s->p[HXDG_P_HIGH_BIAS], 0.0, 24.0);
	const double range_db  = hxdg_clampd((double)s->p[HXDG_P_RANGE], -48.0, 0.0);
	const double atk_ms    = hxdg_clampd((double)s->p[HXDG_P_ATTACK], 0.2, 20.0);
	const double hold_samp = hxdg_clampd((double)s->p[HXDG_P_HOLD], 0.0, 200.0) * 1e-3 * s->sr;
	const double rel_ms    = hxdg_clampd((double)s->p[HXDG_P_RELEASE], 15.0, 300.0);
	const double punch_t   = hxdg_clampd((double)s->p[HXDG_P_PUNCH], -100.0, 100.0) * 0.01;
	const double mix_t     = hxdg_clampd((double)s->p[HXDG_P_MIX], 0.0, 100.0) * 0.01;
	const double out_db    = hxdg_clampd((double)s->p[HXDG_P_OUTPUT], -12.0, 12.0);
	const double out_lin_t = pow(10.0, out_db / 20.0);

	if (s->first_run) {
		s->s_mix     = mix_t;
		s->s_out_lin = out_lin_t;
		s->s_punch   = punch_t;
		s->first_run = 0;
	}

	const double floor_lin = pow(10.0, range_db / 20.0);
	const double a_atk     = exp(-1.0 / (s->sr * atk_ms * 1e-3));
	const double a_rel     = exp(-1.0 / (s->sr * rel_ms * 1e-3));
	const double g_smooth  = exp(-1.0 / (s->sr * 0.002));
	const double p_smooth  = 1.0 - exp(-1.0 / (s->sr * 0.005));

	const double a_fast = exp(-1.0 / (s->sr * 0.0015));
	const double a_slow = exp(-1.0 / (s->sr * 0.025));

	const double open_link   = hxdg_clampd((-56.0 - thresh_db) / 4.0, 0.0, 1.0);
	const double eff_hi_bias = hi_bias * (1.0 - open_link);

	double band_thresh[HXDG_NUM_BANDS];
	for (int b = 0; b < HXDG_NUM_BANDS; ++b) {
		double bias = (b == 4) ? (eff_hi_bias * 0.5) : ((b == 5) ? eff_hi_bias : 0.0);
		band_thresh[b] = pow(10.0, (thresh_db + bias) / 20.0);
	}

	for (uint32_t i = 0; i < n_samples; ++i) {
		s->s_mix     += p_smooth * (mix_t - s->s_mix);
		s->s_out_lin += p_smooth * (out_lin_t - s->s_out_lin);
		s->s_punch   += p_smooth * (punch_t - s->s_punch);

		double in_dl = (isfinite(in_l[i]) && fabs((double)in_l[i]) < 1e6) ? (double)in_l[i] : 0.0;
		double in_dr = (isfinite(in_r[i]) && fabs((double)in_r[i]) < 1e6) ? (double)in_r[i] : 0.0;
		double pk_full = fmax(fabs(in_dl), fabs(in_dr));

		/* 6-band cascaded LR2 split with exact AP_x = LP_x + HP_x phase alignment */
		double band_l[HXDG_NUM_BANDS], band_r[HXDG_NUM_BANDS];
		double rem_l = in_dl, rem_r = in_dr;
		for (int x = 0; x < HXDG_NUM_XOVERS; ++x) {
			for (int b = 0; b < x; ++b) {
				band_l[b] = hxdg_bq_tick(&s->ap_l[x][b], band_l[b]);
				band_r[b] = hxdg_bq_tick(&s->ap_r[x][b], band_r[b]);
			}
			band_l[x] = hxdg_bq_tick(&s->lp_l[x], rem_l);
			rem_l     = hxdg_bq_tick(&s->hp_l[x], rem_l);
			band_r[x] = hxdg_bq_tick(&s->lp_r[x], rem_r);
			rem_r     = hxdg_bq_tick(&s->hp_r[x], rem_r);
		}
		band_l[HXDG_NUM_BANDS - 1] = rem_l;
		band_r[HXDG_NUM_BANDS - 1] = rem_r;

		double wet_l = 0.0, wet_r = 0.0;
		double aligned_dry_l = 0.0, aligned_dry_r = 0.0;
		for (int b = 0; b < HXDG_NUM_BANDS; ++b) {
			aligned_dry_l += band_l[b];
			aligned_dry_r += band_r[b];

			double pk = fmax(fmax(fabs(band_l[b]), fabs(band_r[b])), open_link * pk_full);
			double th = band_thresh[b];

			double e = s->env[b];
			e = (pk > e) ? (a_atk * e + (1.0 - a_atk) * pk)
			             : (a_rel * e + (1.0 - a_rel) * pk);
			if (e < HXDG_DENORM_EPS) e = 0.0;
			s->env[b] = e;

			if (pk >= th) {
				s->hold_rem[b] = hold_samp;
			} else if (s->hold_rem[b] > 0.0) {
				s->hold_rem[b] -= 1.0;
			}

			double ratio = e / fmax(th, 1e-9);
			double target_g = (e >= th || s->hold_rem[b] > 0.0)
			                ? 1.0
			                : (floor_lin + (1.0 - floor_lin) * ratio * ratio);
			s->gain[b] = g_smooth * s->gain[b] + (1.0 - g_smooth) * target_g;
			if (s->gain[b] < HXDG_DENORM_EPS) s->gain[b] = 0.0;

			double tr_gain = 1.0;
			if (fabs(s->s_punch) > 1e-4) {
				s->fast_env[b] = a_fast * s->fast_env[b] + (1.0 - a_fast) * pk;
				s->slow_env[b] = a_slow * s->slow_env[b] + (1.0 - a_slow) * pk;
				if (s->fast_env[b] < HXDG_DENORM_EPS) s->fast_env[b] = 0.0;
				if (s->slow_env[b] < HXDG_DENORM_EPS) s->slow_env[b] = 0.0;
				double diff = fmax(0.0, s->fast_env[b] - s->slow_env[b]);
				double tr_db = hxdg_clampd(s->s_punch * diff * 24.0, -12.0, 12.0);
				tr_gain = pow(10.0, tr_db / 20.0);
			}

			double g_tot = s->gain[b] * tr_gain;
			wet_l += band_l[b] * g_tot;
			wet_r += band_r[b] * g_tot;
		}

		double yl = (aligned_dry_l * (1.0 - s->s_mix) + wet_l * s->s_mix) * s->s_out_lin;
		double yr = (aligned_dry_r * (1.0 - s->s_mix) + wet_r * s->s_mix) * s->s_out_lin;
		if (!isfinite(yl) || fabs(yl) < 1e-30) yl = 0.0;
		if (!isfinite(yr) || fabs(yr) < 1e-30) yr = 0.0;
		out_l[i] = (float)yl;
		out_r[i] = (float)yr;
	}
}

#endif /* HX_DRUMGATE_CORE_H */
