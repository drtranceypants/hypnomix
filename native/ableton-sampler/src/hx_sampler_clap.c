/*
 * HypnoSampler — 64-Pad Push 3 MPE Sampler (CLAP / VST3 / AUv2).
 *
 * Features:
 *   - 64-zone (MIDI Notes 36..99) choke-group polyphonic MPE voice engine (16 voices)
 *   - External kit loading from ~/.hypnomix/ableton_kits/latest_64pad/ (or JSON/dir in state)
 *   - Rich built-in 64-pad organic/percussion/chord fallback kit synthesized in memory
 *   - Push 3-friendly first 8 parameters + CLAP_EXT_REMOTE_CONTROLS
 *   - Zero heap allocations and zero file I/O on the audio thread
 *
 * Copyright (C) 2026 HypnoMix Contributors (GPL-2.0-or-later)
 */

#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifndef _USE_MATH_DEFINES
#define _USE_MATH_DEFINES
#endif

#include <clap/clap.h>
#include <ctype.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#ifdef _WIN32
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  include <windows.h>
#  ifdef _MSC_VER
#    define strcasecmp _stricmp
#    define strncasecmp _strnicmp
#    ifndef strdup
#      define strdup _strdup
#    endif
#  else
#    include <strings.h>
#  endif
#  ifndef S_ISREG
#    define S_ISREG(m) (((m) & _S_IFMT) == _S_IFREG)
#  endif
#  ifndef S_ISDIR
#    define S_ISDIR(m) (((m) & _S_IFMT) == _S_IFDIR)
#  endif
#else
#  include <dirent.h>
#  include <pthread.h>
#  include <strings.h>
#endif

#if defined(_MSC_VER) && defined(__STDC_NO_ATOMICS__)
#  define _Atomic(T) T volatile
typedef volatile long atomic_uint;
#  define memory_order_relaxed 0
#  define memory_order_acquire 2
#  define memory_order_release 3
#  define memory_order_acq_rel 4
#  define atomic_init(p, v) (*(p) = (v))
#  define atomic_load_explicit(p, o) (*(p))
#  define atomic_store_explicit(p, v, o) do { MemoryBarrier(); *(p) = (v); MemoryBarrier(); } while (0)
#  define atomic_thread_fence(o) MemoryBarrier()
static inline void* hx_ptr_xchg(void* volatile* p, void* v) {
	return InterlockedExchangePointer(p, v);
}
#  define atomic_exchange_explicit(p, v, o) hx_ptr_xchg((void* volatile*)(p), (void*)(v))
#else
#  include <stdatomic.h>
#endif

#include "hx_sampler_core.h"

#define HX_MAX_ZONES        64
#define HX_SP_STATE_MAGIC   0x7FC85A53u
#define HX_SP_STATE_VERSION 1u
#define HX_SP_TAIL_MAX_SEC  15.0

/* Push 3-friendly parameter layout: first 8 map directly to Push 3 Bank 1 encoders */
enum {
	HX_SP_CUTOFF = 0,
	HX_SP_RES,
	HX_SP_DRIVE,
	HX_SP_ATTACK,
	HX_SP_DECAY_REL,
	HX_SP_TRANSPOSE,
	HX_SP_SPACE_MIX,
	HX_SP_GAIN,
	HX_SP_DRIVE_MODE,
	HX_SP_CHOKE,
	HX_SP_MPE_BEND,
	HX_SP_FILTER_TYPE,
	HX_SP_ONE_SHOT,
	HX_SP_MPE_ENABLE,
	HX_SP_COUNT
};

typedef struct {
	const char* name;
	const char* module;
	float min, max, def;
	int stepped;
} HxSpParamInfo;

static const HxSpParamInfo kSpParams[HX_SP_COUNT] = {
	{"Filter Cutoff",    "Filter",   20.0f,  20000.0f, 18000.0f, 0},
	{"Filter Resonance", "Filter",    0.0f,      0.96f,    0.0f, 0},
	{"Drive Amount",     "Drive",     0.0f,      1.0f,     0.0f, 0},
	{"Attack",           "Envelope",  0.0f,      5.0f,     0.002f, 0},
	{"Decay/Release",    "Envelope",  0.005f,   10.0f,     0.35f, 0},
	{"Pitch Transpose",  "Pitch",   -24.0f,     24.0f,     0.0f, 0},
	{"Space/Chorus Mix", "FX Bus",    0.0f,      1.0f,     0.18f, 0},
	{"Output Gain",      "Output",  -48.0f,     12.0f,     0.0f, 0},
	{"Drive Mode",       "Drive",     0.0f,      3.0f,     0.0f, 1},
	{"Choke Enable",     "Kit",       0.0f,      1.0f,     1.0f, 1},
	{"MPE Bend Range",   "MPE",       1.0f,     96.0f,    48.0f, 1},
	{"Filter Type",      "Filter",    0.0f,      5.0f,     1.0f, 1},
	{"One-Shot",         "Kit",       0.0f,      1.0f,     0.0f, 1},
	{"MPE Enable",       "MPE",       0.0f,      1.0f,     1.0f, 1}
};

typedef struct {
	HxSampleBuf* buf;
	int   lo_key;
	int   hi_key;
	int   root_key;
	int   lo_vel;
	int   hi_vel;
	int   choke_group; /* 0 = none, 1..15 = choke group */
	float gain_lin;
	float pan;         /* -1..+1 */
	float tune_st;     /* semitones */
	float start;       /* 0..1 */
	float end;         /* 0..1 */
	int   loop;        /* 0 = off, 1 = on */
	int   one_shot;    /* -1 = global, 0 = gated, 1 = one-shot */
} HxZone;

typedef struct {
	HxZone zones[HX_MAX_ZONES];
	int    count;
	int    is_builtin;
	char   kit_path[HX_CORE_MAX_PATH];
} HxZoneBank;

typedef struct {
	int      active;
	int      released;
	int      choking;
	float    choke_fade;
	int      note;
	int      ch;
	int32_t  note_id;
	int      zone_idx;
	int      choke_group;
	float    strike;
	float    lift;
	float    sm_press;
	float    sm_slide;
	float    poly_press;
	int      has_poly;
	float    expr_pitch_st;
	float    expr_press;
	float    expr_slide;
	float    expr_vol;
	float    expr_pan;
	int      has_expr_press;
	int      has_expr_slide;
	double   pos;
	HxAdsr   amp_env;
	HxSvf    svf;
	uint64_t age;
} SamplerVoice;

typedef struct {
	clap_plugin_t plugin;
	const clap_host_t* host;
	const clap_host_tail_t* host_tail;

	double       sr;
	float        p[HX_SP_COUNT];
	float        pending[HX_SP_COUNT];
	atomic_uint  pending_seq;
	atomic_uint  applied_seq;
	int          active;

	HxZoneBank*  bank;
	_Atomic(HxZoneBank*) pending_bank;
	_Atomic(HxZoneBank*) retired_bank;
	char         kit_path[HX_CORE_MAX_PATH]; /* main-thread authoritative kit path */

	SamplerVoice voices[HX_CORE_MAX_VOICES];
	HxMpeState   mpe;
	HxStereoFx*  fx;
	uint64_t     age_counter;
	uint32_t     last_tail;
} HxClapSampler;

static const char* const s_features[] = {
	CLAP_PLUGIN_FEATURE_INSTRUMENT,
	CLAP_PLUGIN_FEATURE_SAMPLER,
	CLAP_PLUGIN_FEATURE_STEREO,
	NULL
};

static const clap_plugin_descriptor_t s_desc = {
	.clap_version = CLAP_VERSION_INIT,
	.id           = "org.hypnomix.sampler",
	.name         = "HypnoSampler",
	.vendor       = "HypnoMix",
	.url          = "https://hypnodaw.bradfieldenterprises.org",
	.manual_url   = "https://hypnodaw.bradfieldenterprises.org",
	.support_url  = "https://hypnodaw.bradfieldenterprises.org",
	.version      = "1.1.0",
	.description  = "64-pad Push 3 MPE Sampler with choke groups, per-voice SVF filter, multi-mode drive & Space FX",
	.features     = s_features,
};

static void free_zone_bank(HxZoneBank* b)
{
	if (!b) return;
	for (int i = 0; i < b->count; ++i) {
		hx_sample_free(b->zones[i].buf);
	}
	free(b);
}

static void drain_retired_bank(HxClapSampler* s)
{
	HxZoneBank* old = atomic_exchange_explicit(&s->retired_bank, NULL, memory_order_acq_rel);
	if (old) free_zone_bank(old);
}

static void publish_bank(HxClapSampler* s, HxZoneBank* bank)
{
	if (!bank) return;
	drain_retired_bank(s);
	if (!s->active) {
		HxZoneBank* prev_p = atomic_exchange_explicit(&s->pending_bank, NULL, memory_order_acq_rel);
		if (prev_p) free_zone_bank(prev_p);
		HxZoneBank* old = s->bank;
		s->bank = bank;
		if (old) free_zone_bank(old);
	} else {
		HxZoneBank* prev_p = atomic_exchange_explicit(&s->pending_bank, bank, memory_order_acq_rel);
		if (prev_p) free_zone_bank(prev_p);
	}
}

/* ------------------------------------------------------------------ */
/* Built-in 64-Pad Organic / Percussion / Chord Fallback Kit (36..99) */
/* ------------------------------------------------------------------ */

static HxSampleBuf* synth_pad_sample(int pad_idx, uint32_t* out_choke)
{
	const double sr = 48000.0;
	uint32_t frames = 24000; /* 0.50s default */
	if (pad_idx >= 16 && pad_idx < 24) frames = (pad_idx >= 19 && pad_idx <= 20) ? 28800u : 7200u; /* hats/perc */
	else if (pad_idx >= 40) frames = 48000u; /* 1.0s chord stabs & chops */

	HxSampleBuf* b = (HxSampleBuf*)calloc(1, sizeof(HxSampleBuf));
	if (!b) return NULL;
	b->l = (float*)calloc(frames, sizeof(float));
	b->r = (float*)calloc(frames, sizeof(float));
	if (!b->l || !b->r) {
		hx_sample_free(b);
		return NULL;
	}
	b->frames = frames;
	b->sr = sr;
	snprintf(b->path, sizeof(b->path), "builtin://pad_%02d", pad_idx);

	*out_choke = 0;
	uint32_t rng = 0x13572468u ^ (uint32_t)(pad_idx * 2654435761u);

	if (pad_idx < 8) {
		/* Row 1 (36..43): Warm Analog Kicks & 808 Subs (38..39 share choke group 1) */
		if (pad_idx == 2 || pad_idx == 3) *out_choke = 1;
		double f0 = 135.0 + pad_idx * 12.0;
		double f1 = 42.0 + (pad_idx % 4) * 5.0;
		double ph = 0.0;
		double dec = (pad_idx >= 2 && pad_idx <= 3) ? 0.36 : 0.16 + 0.02 * pad_idx;
		for (uint32_t i = 0; i < frames; ++i) {
			double t = (double)i / sr;
			double freq = f1 + (f0 - f1) * exp(-t / 0.028);
			ph += 2.0 * M_PI * freq / sr;
			double env = exp(-t / dec);
			double click = exp(-t / 0.0025) * 0.35 * sin(2.0 * M_PI * 1400.0 * t);
			float s = (float)(tanh(1.5 * (sin(ph) * env + click)) * 0.85);
			if (i > frames - 256) s *= (float)(frames - i) / 256.0f;
			b->l[i] = s;
			b->r[i] = s;
		}
	} else if (pad_idx < 16) {
		/* Row 2 (44..51): Crisp Snares, Claps, Rimshots */
		double body_f = 165.0 + (pad_idx - 8) * 22.0;
		double ph = 0.0;
		float lp_l = 0.0f, lp_r = 0.0f;
		for (uint32_t i = 0; i < frames; ++i) {
			double t = (double)i / sr;
			double pitch = body_f * (1.0 + 0.6 * exp(-t / 0.012));
			ph += 2.0 * M_PI * pitch / sr;
			rng = rng * 1664525u + 1013904223u;
			float n1 = ((float)(rng >> 9) / 8388608.0f) * 2.0f - 1.0f;
			rng = rng * 1664525u + 1013904223u;
			float n2 = ((float)(rng >> 9) / 8388608.0f) * 2.0f - 1.0f;
			lp_l = lp_l * 0.45f + n1 * 0.55f;
			lp_r = lp_r * 0.45f + n2 * 0.55f;
			double env_body = exp(-t / 0.065);
			double env_noise = (pad_idx % 2 == 1)
				? (exp(-fmod(t, 0.011) / 0.005) * exp(-t / 0.095))
				: exp(-t / 0.11);
			float body = (float)(sin(ph) * env_body * 0.55);
			b->l[i] = tanhf((body + lp_l * (float)env_noise * 0.65f) * 1.2f) * 0.8f;
			b->r[i] = tanhf((body + lp_r * (float)env_noise * 0.65f) * 1.2f) * 0.8f;
		}
	} else if (pad_idx < 24) {
		/* Row 3 (52..59): Closed/Open Hi-Hats & Perc (52..56 share choke group 2) */
		if (pad_idx <= 20) *out_choke = 2;
		double dec = (pad_idx == 19 || pad_idx == 20) ? 0.32 : 0.045 + 0.012 * (pad_idx - 16);
		float prev_l = 0.0f, prev_r = 0.0f;
		double base = 310.0 + (pad_idx - 16) * 47.0;
		for (uint32_t i = 0; i < frames; ++i) {
			double t = (double)i / sr;
			rng = rng * 1664525u + 1013904223u;
			float n1 = ((float)(rng >> 9) / 8388608.0f) * 2.0f - 1.0f;
			rng = rng * 1664525u + 1013904223u;
			float n2 = ((float)(rng >> 9) / 8388608.0f) * 2.0f - 1.0f;
			float hp_l = n1 - prev_l * 0.85f; prev_l = n1;
			float hp_r = n2 - prev_r * 0.85f; prev_r = n2;
			double metal = sin(2.0 * M_PI * base * t) * sin(2.0 * M_PI * (base * 1.47) * t)
			             + 0.6 * sin(2.0 * M_PI * (base * 2.13) * t);
			float env = (float)exp(-t / dec);
			b->l[i] = (hp_l * 0.55f + (float)metal * 0.25f) * env * 0.7f;
			b->r[i] = (hp_r * 0.55f + (float)metal * 0.25f) * env * 0.7f;
			if (i > frames - 128) {
				float f = (float)(frames - i) / 128.0f;
				b->l[i] *= f; b->r[i] *= f;
			}
		}
	} else if (pad_idx < 40) {
		/* Rows 4-5 (60..75): Warm Organic Electric Piano / Mallet / Bass Hits */
		static const int kScale[16] = {0, 2, 3, 5, 7, 10, 12, 14, 15, 17, 19, 22, 24, 26, 27, 29};
		int idx = pad_idx - 24;
		double midi = 48.0 + (double)kScale[idx];
		double f = 440.0 * pow(2.0, (midi - 69.0) / 12.0);
		double dec = 0.26;
		for (uint32_t i = 0; i < frames; ++i) {
			double t = (double)i / sr;
			double atk = t < 0.003 ? (t / 0.003) : 1.0;
			double env = atk * exp(-t / dec);
			double tine = exp(-t / 0.035) * 0.35 * sin(2.0 * M_PI * f * 3.0 * t);
			double sl = sin(2.0 * M_PI * f * 0.998 * t) + 0.30 * sin(2.0 * M_PI * f * 2.0 * t) + tine;
			double sr_v = sin(2.0 * M_PI * f * 1.002 * t) + 0.30 * sin(2.0 * M_PI * f * 2.0 * t) + tine;
			b->l[i] = (float)(tanh(sl * 0.8) * env * 0.65);
			b->r[i] = (float)(tanh(sr_v * 0.8) * env * 0.65);
			if (i > frames - 256) {
				float fade = (float)(frames - i) / 256.0f;
				b->l[i] *= fade; b->r[i] *= fade;
			}
		}
	} else {
		/* Rows 6-8 (76..99): Lush Polyphonic Chord Stabs & Chops (pads 56..63 share choke group 3) */
		if (pad_idx >= 56) *out_choke = 3;
		static const int kChordIv[4][4] = {
			{0, 3, 7, 10},   /* min7 */
			{0, 4, 7, 11},   /* maj7 */
			{0, 2, 7, 14},   /* sus2add9 */
			{0, 3, 7, 14}    /* min9 */
		};
		int idx = pad_idx - 40;
		double root_midi = 48.0 + (double)((idx % 8) * 2);
		const int* iv = kChordIv[(idx / 4) & 3];
		for (uint32_t i = 0; i < frames; ++i) {
			double t = (double)i / sr;
			double atk = t < 0.012 ? (t / 0.012) : 1.0;
			double env = atk * exp(-t / 0.42);
			double sum_l = 0.0, sum_r = 0.0;
			for (int k = 0; k < 4; ++k) {
				double fk = 440.0 * pow(2.0, (root_midi + iv[k] - 69.0) / 12.0);
				double det = (k & 1) ? 1.003 : 0.997;
				sum_l += sin(2.0 * M_PI * fk * t) + 0.25 * sin(2.0 * M_PI * fk * 2.0 * t);
				sum_r += sin(2.0 * M_PI * fk * det * t) + 0.25 * sin(2.0 * M_PI * fk * 2.0 * det * t);
			}
			b->l[i] = (float)(tanh(sum_l * 0.28) * env * 0.72);
			b->r[i] = (float)(tanh(sum_r * 0.28) * env * 0.72);
			if (i > frames - 512) {
				float fade = (float)(frames - i) / 512.0f;
				b->l[i] *= fade; b->r[i] *= fade;
			}
		}
	}

	return b;
}

static HxSampleBuf* s_builtin_tpl[HX_MAX_ZONES];
static uint32_t     s_builtin_choke[HX_MAX_ZONES];
static int          s_builtin_ready = 0;

static void init_builtin_template_impl(void)
{
	for (int i = 0; i < HX_MAX_ZONES; ++i) {
		uint32_t choke = 0;
		s_builtin_tpl[i] = synth_pad_sample(i, &choke);
		s_builtin_choke[i] = choke;
		if (!s_builtin_tpl[i]) {
			for (int j = 0; j < i; ++j) {
				hx_sample_free(s_builtin_tpl[j]);
				s_builtin_tpl[j] = NULL;
			}
			s_builtin_ready = 0;
			return;
		}
	}
	s_builtin_ready = 1;
}

#ifdef _WIN32
static INIT_ONCE s_builtin_once = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK init_builtin_once_cb(PINIT_ONCE once, PVOID param, PVOID* ctx)
{
	(void)once; (void)param; (void)ctx;
	init_builtin_template_impl();
	return TRUE;
}
static void ensure_builtin_template(void)
{
	InitOnceExecuteOnce(&s_builtin_once, init_builtin_once_cb, NULL, NULL);
}
#else
static pthread_once_t s_builtin_once = PTHREAD_ONCE_INIT;
static void ensure_builtin_template(void)
{
	pthread_once(&s_builtin_once, init_builtin_template_impl);
}
#endif

static HxSampleBuf* clone_sample_buf(const HxSampleBuf* src)
{
	if (!src || !src->l || !src->r || src->frames == 0) return NULL;
	size_t bytes = (size_t)src->frames * sizeof(float);
	HxSampleBuf* b = (HxSampleBuf*)malloc(sizeof(HxSampleBuf));
	float* l = (float*)malloc(bytes);
	float* r = (float*)malloc(bytes);
	if (!b || !l || !r) {
		free(b);
		free(l);
		free(r);
		return NULL;
	}
	memcpy(l, src->l, bytes);
	memcpy(r, src->r, bytes);
	b->l = l;
	b->r = r;
	b->frames = src->frames;
	b->sr = src->sr;
	memcpy(b->path, src->path, sizeof(b->path));
	return b;
}

static HxZoneBank* build_builtin_64pad_bank(void)
{
	ensure_builtin_template();
	if (!s_builtin_ready) return NULL;

	HxZoneBank* bank = (HxZoneBank*)calloc(1, sizeof(HxZoneBank));
	if (!bank) return NULL;
	bank->is_builtin = 1;
	bank->kit_path[0] = '\0';

	for (int i = 0; i < HX_MAX_ZONES; ++i) {
		HxSampleBuf* buf = clone_sample_buf(s_builtin_tpl[i]);
		if (!buf) {
			free_zone_bank(bank);
			return NULL;
		}
		HxZone* z = &bank->zones[bank->count++];
		z->buf         = buf;
		z->lo_key      = 36 + i;
		z->hi_key      = 36 + i;
		z->root_key    = 36 + i;
		z->lo_vel      = 0;
		z->hi_vel      = 127;
		z->choke_group = (int)s_builtin_choke[i];
		z->gain_lin    = 1.0f;
		z->pan         = 0.0f;
		z->tune_st     = 0.0f;
		z->start       = 0.0f;
		z->end         = 1.0f;
		z->loop        = 0;
		z->one_shot    = -1;
	}
	return bank;
}

/* ------------------------------------------------------------------ */
/* External 64-Pad Kit Loader (JSON manifest or directory of WAVs)    */
/* ------------------------------------------------------------------ */

static int has_wav_ext(const char* name)
{
	size_t n = strlen(name);
	return n >= 4 && strcasecmp(name + n - 4, ".wav") == 0;
}

static int cmp_str_ptr(const void* a, const void* b)
{
	const char* sa = *(const char* const*)a;
	const char* sb = *(const char* const*)b;
	return strcmp(sa, sb);
}

static int parse_leading_note(const char* fname, int fallback_idx)
{
	if (isdigit((unsigned char)fname[0])) {
		int v = atoi(fname);
		if (v >= 36 && v <= 99) return v;
		if (v >= 0 && v < 64) return 36 + v;
	}
	if ((fname[0] == 'p' || fname[0] == 'P') && strncasecmp(fname, "pad", 3) == 0) {
		const char* p = fname + 3;
		while (*p && !isdigit((unsigned char)*p)) ++p;
		if (*p) {
			int v = atoi(p);
			if (v >= 36 && v <= 99) return v;
			if (v >= 0 && v < 64) return 36 + v;
		}
	}
	return 36 + fallback_idx;
}

static int infer_choke_from_name(const char* name)
{
	char low[256];
	size_t n = strlen(name);
	if (n >= sizeof(low)) n = sizeof(low) - 1;
	for (size_t i = 0; i < n; ++i) low[i] = (char)tolower((unsigned char)name[i]);
	low[n] = '\0';
	if (strstr(low, "hat") || strstr(low, "hh") || strstr(low, "cymbal")) return 2;
	if (strstr(low, "808") || strstr(low, "sub")) return 1;
	if (strstr(low, "chop") || strstr(low, "slice")) return 3;
	return 0;
}

/* Minimal, strict JSON object field reader for kit.json entries */
static const char* json_skip_ws(const char* p)
{
	while (p && *p && (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')) ++p;
	return p;
}

static bool json_get_string(const char* obj_start, const char* obj_end, const char* key, char* out, size_t cap)
{
	char pat[64];
	snprintf(pat, sizeof(pat), "\"%s\"", key);
	const char* p = obj_start;
	while (p < obj_end) {
		const char* hit = strstr(p, pat);
		if (!hit || hit >= obj_end) return false;
		const char* q = json_skip_ws(hit + strlen(pat));
		if (*q == ':') {
			q = json_skip_ws(q + 1);
			if (*q == '"') {
				++q;
				size_t i = 0;
				while (q < obj_end && *q != '"' && i + 1 < cap) {
					if (*q == '\\' && (q + 1) < obj_end) ++q;
					out[i++] = *q++;
				}
				out[i] = '\0';
				return i > 0;
			}
			return false;
		}
		p = hit + 1;
	}
	return false;
}

static bool json_get_number(const char* obj_start, const char* obj_end, const char* key, double* out)
{
	char pat[64];
	snprintf(pat, sizeof(pat), "\"%s\"", key);
	const char* p = obj_start;
	while (p < obj_end) {
		const char* hit = strstr(p, pat);
		if (!hit || hit >= obj_end) return false;
		const char* q = json_skip_ws(hit + strlen(pat));
		if (*q == ':') {
			q = json_skip_ws(q + 1);
			if (*q == 't' || *q == 'T') { *out = 1.0; return true; }
			if (*q == 'f' || *q == 'F') { *out = 0.0; return true; }
			char* end = NULL;
			double v = strtod(q, &end);
			if (end != q && isfinite(v)) { *out = v; return true; }
			return false;
		}
		p = hit + 1;
	}
	return false;
}

static HxZoneBank* load_kit_from_json_file(const char* json_path, const char* base_dir)
{
	FILE* fp = fopen(json_path, "rb");
	if (!fp) return NULL;
	if (fseek(fp, 0, SEEK_END) != 0) { fclose(fp); return NULL; }
	long sz = ftell(fp);
	if (sz <= 0 || sz > 2 * 1024 * 1024 || fseek(fp, 0, SEEK_SET) != 0) {
		fclose(fp);
		return NULL;
	}
	char* txt = (char*)malloc((size_t)sz + 1);
	if (!txt) { fclose(fp); return NULL; }
	size_t rd = fread(txt, 1, (size_t)sz, fp);
	fclose(fp);
	txt[rd] = '\0';

	HxZoneBank* bank = (HxZoneBank*)calloc(1, sizeof(HxZoneBank));
	if (!bank) { free(txt); return NULL; }
	strncpy(bank->kit_path, json_path, HX_CORE_MAX_PATH - 1);

	const char* scan = txt;
	const char* zones_arr = strstr(txt, "\"zones\"");
	if (!zones_arr) zones_arr = strstr(txt, "\"pads\"");
	if (zones_arr) {
		const char* br = strchr(zones_arr, '[');
		if (br) scan = br;
	}

	while (*scan && bank->count < HX_MAX_ZONES) {
		const char* ob = strchr(scan, '{');
		if (!ob) break;
		int depth = 1;
		const char* p = ob + 1;
		int in_str = 0;
		while (*p && depth > 0) {
			if (*p == '"' && p[-1] != '\\') in_str = !in_str;
			else if (!in_str) {
				if (*p == '{') depth++;
				else if (*p == '}') depth--;
			}
			++p;
		}
		if (depth != 0) break;
		const char* oe = p - 1;

		char wpath[HX_CORE_MAX_PATH];
		wpath[0] = '\0';
		if (json_get_string(ob, oe, "file", wpath, sizeof(wpath)) ||
		    json_get_string(ob, oe, "path", wpath, sizeof(wpath)) ||
		    json_get_string(ob, oe, "wav",  wpath, sizeof(wpath))) {
			char full[HX_CORE_MAX_PATH];
			int is_abs = (wpath[0] == '/' || wpath[0] == '\\' ||
			              (isalpha((unsigned char)wpath[0]) && wpath[1] == ':'));
			if (is_abs || !base_dir || !base_dir[0]) {
				snprintf(full, sizeof(full), "%s", wpath);
			} else {
				snprintf(full, sizeof(full), "%s/%s", base_dir, wpath);
			}
			HxSampleBuf* buf = hx_sample_load(full);
			if (buf) {
				HxZone* z = &bank->zones[bank->count];
				double val = 0.0;
				int note = 36 + bank->count;
				if (json_get_number(ob, oe, "note", &val) ||
				    json_get_number(ob, oe, "midi_note", &val) ||
				    json_get_number(ob, oe, "key", &val)) {
					note = (int)lrint(val);
				} else if (json_get_number(ob, oe, "pad", &val)) {
					int pv = (int)lrint(val);
					note = (pv >= 36) ? pv : (36 + pv);
				}
				if (note < 0) note = 0;
				if (note > 127) note = 127;

				z->buf      = buf;
				z->lo_key   = json_get_number(ob, oe, "lo_key", &val) ? (int)lrint(val) : note;
				z->hi_key   = json_get_number(ob, oe, "hi_key", &val) ? (int)lrint(val) : note;
				z->root_key = json_get_number(ob, oe, "root_key", &val) ? (int)lrint(val) :
				              (json_get_number(ob, oe, "root_note", &val) ? (int)lrint(val) : note);
				z->lo_vel   = json_get_number(ob, oe, "lo_vel", &val) ? (int)lrint(val) : 0;
				z->hi_vel   = json_get_number(ob, oe, "hi_vel", &val) ? (int)lrint(val) : 127;
				if (json_get_number(ob, oe, "choke_group", &val) || json_get_number(ob, oe, "choke", &val)) {
					z->choke_group = (int)lrint(val);
				} else {
					z->choke_group = infer_choke_from_name(wpath);
				}
				/* A kit is a file anybody can pass on: a pad gets no louder and no further out of tune than the editor allows. */
				z->gain_lin = json_get_number(ob, oe, "gain_db", &val) ? hx_db_to_lin((float)hx_clampd(val, -60.0, 24.0)) : 1.0f;
				z->pan      = json_get_number(ob, oe, "pan", &val) ? hx_clampf((float)val, -1.0f, 1.0f) : 0.0f;
				z->tune_st  = json_get_number(ob, oe, "tune_st", &val) ? (float)hx_clampd(val, -96.0, 96.0) :
				              (json_get_number(ob, oe, "tune_cents", &val) ? (float)hx_clampd(val * 0.01, -96.0, 96.0) : 0.0f);
				z->start    = json_get_number(ob, oe, "start", &val) ? hx_clampf((float)val, 0.0f, 0.99f) : 0.0f;
				z->end      = json_get_number(ob, oe, "end", &val) ? hx_clampf((float)val, 0.01f, 1.0f) : 1.0f;
				if (z->end <= z->start) z->end = 1.0f;
				z->loop     = json_get_number(ob, oe, "loop", &val) ? (val >= 0.5 ? 1 : 0) : 0;
				z->one_shot = json_get_number(ob, oe, "one_shot", &val) ? (val >= 0.5 ? 1 : 0) : -1;
				bank->count++;
			}
		}
		scan = p;
	}

	free(txt);
	if (bank->count == 0) {
		free_zone_bank(bank);
		return NULL;
	}
	return bank;
}

static int list_wav_files(const char* dir_path, char** names, int max_names)
{
	int n_names = 0;
#ifdef _WIN32
	char pat[HX_CORE_MAX_PATH];
	snprintf(pat, sizeof(pat), "%s\\*", dir_path);
	WIN32_FIND_DATAA fd;
	HANDLE h = FindFirstFileA(pat, &fd);
	if (h == INVALID_HANDLE_VALUE) return 0;
	do {
		if (fd.cFileName[0] == '.') continue;
		if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
		if (!has_wav_ext(fd.cFileName)) continue;
		names[n_names] = strdup(fd.cFileName);
		if (names[n_names]) n_names++;
	} while (n_names < max_names && FindNextFileA(h, &fd));
	FindClose(h);
#else
	DIR* d = opendir(dir_path);
	if (!d) return 0;
	struct dirent* ent;
	while ((ent = readdir(d)) != NULL && n_names < max_names) {
		if (ent->d_name[0] == '.') continue;
		if (!has_wav_ext(ent->d_name)) continue;
		names[n_names] = strdup(ent->d_name);
		if (names[n_names]) n_names++;
	}
	closedir(d);
#endif
	return n_names;
}

static HxZoneBank* load_kit_from_path(const char* path)
{
	if (!path || !path[0]) return NULL;
	struct stat st;
	if (stat(path, &st) != 0) return NULL;

	if (S_ISREG(st.st_mode)) {
		size_t plen = strlen(path);
		if (plen >= 5 && strcasecmp(path + plen - 5, ".json") == 0) {
			char base[HX_CORE_MAX_PATH];
			strncpy(base, path, sizeof(base) - 1);
			base[sizeof(base) - 1] = '\0';
			char* slash = strrchr(base, '/');
			char* bslash = strrchr(base, '\\');
			if (bslash && (!slash || bslash > slash)) slash = bslash;
			if (slash) *slash = '\0';
			else base[0] = '\0';
			return load_kit_from_json_file(path, base);
		}
		if (has_wav_ext(path)) {
			HxSampleBuf* buf = hx_sample_load(path);
			if (!buf) return NULL;
			HxZoneBank* bank = (HxZoneBank*)calloc(1, sizeof(HxZoneBank));
			if (!bank) { hx_sample_free(buf); return NULL; }
			strncpy(bank->kit_path, path, HX_CORE_MAX_PATH - 1);
			bank->count = 1;
			HxZone* z = &bank->zones[0];
			z->buf = buf; z->lo_key = 0; z->hi_key = 127; z->root_key = 60;
			z->lo_vel = 0; z->hi_vel = 127; z->gain_lin = 1.0f;
			z->start = 0.0f; z->end = 1.0f; z->one_shot = -1;
			return bank;
		}
		return NULL;
	}

	if (!S_ISDIR(st.st_mode)) return NULL;

	static const char* const kManifests[] = {"kit.json", "zones.json", "manifest.json"};
	for (size_t i = 0; i < sizeof(kManifests) / sizeof(kManifests[0]); ++i) {
		char jp[HX_CORE_MAX_PATH];
		snprintf(jp, sizeof(jp), "%s/%s", path, kManifests[i]);
		if (stat(jp, &st) == 0 && S_ISREG(st.st_mode)) {
			HxZoneBank* b = load_kit_from_json_file(jp, path);
			if (b) {
				strncpy(b->kit_path, path, HX_CORE_MAX_PATH - 1);
				return b;
			}
		}
	}

	char* names[256];
	int n_names = list_wav_files(path, names, 256);
	if (n_names == 0) return NULL;
	qsort(names, (size_t)n_names, sizeof(char*), cmp_str_ptr);

	HxZoneBank* bank = (HxZoneBank*)calloc(1, sizeof(HxZoneBank));
	if (!bank) {
		for (int i = 0; i < n_names; ++i) free(names[i]);
		return NULL;
	}
	strncpy(bank->kit_path, path, HX_CORE_MAX_PATH - 1);

	for (int i = 0; i < n_names && bank->count < HX_MAX_ZONES; ++i) {
		char full[HX_CORE_MAX_PATH];
		snprintf(full, sizeof(full), "%s/%s", path, names[i]);
		HxSampleBuf* buf = hx_sample_load(full);
		if (buf) {
			int note = parse_leading_note(names[i], bank->count);
			if (note < 0) note = 0;
			if (note > 127) note = 127;
			HxZone* z = &bank->zones[bank->count++];
			z->buf         = buf;
			z->lo_key      = note;
			z->hi_key      = note;
			z->root_key    = note;
			z->lo_vel      = 0;
			z->hi_vel      = 127;
			z->choke_group = infer_choke_from_name(names[i]);
			z->gain_lin    = 1.0f;
			z->pan         = 0.0f;
			z->tune_st     = 0.0f;
			z->start       = 0.0f;
			z->end         = 1.0f;
			z->loop        = 0;
			z->one_shot    = -1;
		}
	}
	for (int i = 0; i < n_names; ++i) free(names[i]);

	if (bank->count == 0) {
		free_zone_bank(bank);
		return NULL;
	}
	return bank;
}

static void default_kit_dir(char* out, size_t cap)
{
	const char* env_dir = getenv("HYPNOSAMPLER_KIT_DIR");
	if (env_dir && env_dir[0]) {
		snprintf(out, cap, "%s", env_dir);
		return;
	}
	const char* home = getenv("HOME");
#ifdef _WIN32
	if (!home || !home[0]) home = getenv("USERPROFILE");
#endif
	if (home && home[0]) {
		snprintf(out, cap, "%s/.hypnomix/ableton_kits/latest_64pad", home);
		return;
	}
	out[0] = '\0';
}

/* ------------------------------------------------------------------ */
/* State Handoff Helpers (Main Thread <-> Audio Thread)               */
/* ------------------------------------------------------------------ */

static float main_param(const HxClapSampler* s, uint32_t id)
{
	unsigned want = atomic_load_explicit(&s->pending_seq, memory_order_relaxed);
	unsigned got  = atomic_load_explicit(&s->applied_seq, memory_order_acquire);
	return want != got ? s->pending[id] : s->p[id];
}

static void take_pending_state(HxClapSampler* s)
{
	float tmp[HX_SP_COUNT];
	unsigned s1 = atomic_load_explicit(&s->pending_seq, memory_order_acquire);
	if (s1 != atomic_load_explicit(&s->applied_seq, memory_order_relaxed) && !(s1 & 1u)) {
		memcpy(tmp, s->pending, sizeof(tmp));
		atomic_thread_fence(memory_order_acquire);
		if (atomic_load_explicit(&s->pending_seq, memory_order_relaxed) == s1) {
			memcpy(s->p, tmp, sizeof(tmp));
			atomic_store_explicit(&s->applied_seq, s1, memory_order_release);
		}
	}

	HxZoneBank* nb = atomic_exchange_explicit(&s->pending_bank, NULL, memory_order_acq_rel);
	if (nb) {
		for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) s->voices[i].active = 0;
		HxZoneBank* old = s->bank;
		s->bank = nb;
		if (old) {
			HxZoneBank* prev_ret = atomic_exchange_explicit(&s->retired_bank, old, memory_order_acq_rel);
			(void)prev_ret; /* main thread drains retired_bank before publishing a new bank */
		}
	}
}

/* ------------------------------------------------------------------ */
/* Voice Trigger / Choke / Expression / Release                       */
/* ------------------------------------------------------------------ */

static void kill_all_voices(HxClapSampler* s)
{
	for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
		s->voices[i].active = 0;
	}
}

static bool voice_matches(const SamplerVoice* v, int32_t note_id, int16_t ch, int16_t key)
{
	if (note_id != -1 && v->note_id != note_id) return false;
	if (ch != -1 && v->ch != ch) return false;
	if (key != -1 && v->note != key) return false;
	return true;
}

static void trigger_note(HxClapSampler* s, int ch, int note, float vel_0_1, int32_t note_id)
{
	HxZoneBank* bank = s->bank;
	if (!bank || bank->count <= 0) return;
	if (note < 0 || note > 127) return;
	if (ch < 0 || ch >= 16) ch = 0;

	float strike = hx_clampf(vel_0_1, 0.0f, 1.0f);
	if (strike <= 0.0f) return;
	int vel_midi = (int)lrintf(strike * 127.0f);
	if (vel_midi < 1) vel_midi = 1;

	float atk = hx_clampf(s->p[HX_SP_ATTACK], 0.0f, 5.0f);
	int choke_on = s->p[HX_SP_CHOKE] >= 0.5f;

	for (int zi = 0; zi < bank->count; ++zi) {
		const HxZone* z = &bank->zones[zi];
		if (!z->buf || z->buf->frames == 0) continue;
		if (note < z->lo_key || note > z->hi_key) continue;
		if (vel_midi < z->lo_vel || vel_midi > z->hi_vel) continue;

		if (choke_on && z->choke_group > 0) {
			for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
				SamplerVoice* cv = &s->voices[i];
				if (cv->active && !cv->choking && cv->choke_group == z->choke_group) {
					cv->choking = 1;
					cv->choke_fade = 1.0f;
				}
			}
		}

		int slot = -1;
		uint64_t oldest = UINT64_MAX;
		for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
			if (!s->voices[i].active) {
				slot = i;
				break;
			}
			if (s->voices[i].age < oldest) {
				oldest = s->voices[i].age;
				slot = i;
			}
		}
		if (slot < 0) slot = 0;

		SamplerVoice* v = &s->voices[slot];
		memset(v, 0, sizeof(*v));
		v->active      = 1;
		v->choke_fade  = 1.0f;
		v->note        = note;
		v->ch          = ch;
		v->note_id     = note_id;
		v->zone_idx    = zi;
		v->choke_group = z->choke_group;
		v->strike      = strike;
		v->sm_press    = s->mpe.pressure[ch];
		v->sm_slide    = (s->mpe.slide[ch] - 0.5f) * 2.0f;
		v->expr_vol    = 1.0f;
		v->pos         = (double)hx_clampf(z->start, 0.0f, 0.99f) * (double)(z->buf->frames - 1);

		hx_adsr_trigger(&v->amp_env, atk);
		hx_svf_reset(&v->svf);
		v->age = ++s->age_counter;
	}
}

static void release_note(HxClapSampler* s, int ch, int note, float lift_0_1, int32_t note_id)
{
	int global_oneshot = s->p[HX_SP_ONE_SHOT] >= 0.5f;
	float lift = hx_clampf(lift_0_1, 0.0f, 1.0f);
	HxZoneBank* bank = s->bank;

	for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
		SamplerVoice* v = &s->voices[i];
		if (!v->active || v->released) continue;
		if (!voice_matches(v, note_id, (int16_t)ch, (int16_t)note)) continue;

		int os = global_oneshot;
		if (bank && v->zone_idx >= 0 && v->zone_idx < bank->count && bank->zones[v->zone_idx].one_shot >= 0) {
			os = bank->zones[v->zone_idx].one_shot != 0;
		}
		if (os) continue;

		v->released = 1;
		v->lift = lift;
		hx_adsr_release(&v->amp_env);
	}
}

static void apply_event(HxClapSampler* s, const clap_event_header_t* e)
{
	if (!e || e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;

	if (e->type == CLAP_EVENT_PARAM_VALUE) {
		const clap_event_param_value_t* pv = (const clap_event_param_value_t*)e;
		if (pv->param_id < HX_SP_COUNT && isfinite(pv->value)) {
			s->p[pv->param_id] = hx_clampf((float)pv->value, kSpParams[pv->param_id].min, kSpParams[pv->param_id].max);
		}
	} else if (e->type == CLAP_EVENT_NOTE_ON) {
		const clap_event_note_t* ne = (const clap_event_note_t*)e;
		if (isfinite(ne->velocity) && ne->velocity > 0.0) {
			trigger_note(s, ne->channel, ne->key, (float)ne->velocity, ne->note_id);
		} else {
			release_note(s, ne->channel, ne->key, 0.5f, ne->note_id);
		}
	} else if (e->type == CLAP_EVENT_NOTE_OFF) {
		const clap_event_note_t* ne = (const clap_event_note_t*)e;
		float lv = isfinite(ne->velocity) ? (float)ne->velocity : 0.5f;
		release_note(s, ne->channel, ne->key, lv, ne->note_id);
	} else if (e->type == CLAP_EVENT_NOTE_CHOKE) {
		const clap_event_note_t* ne = (const clap_event_note_t*)e;
		for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
			SamplerVoice* v = &s->voices[i];
			if (v->active && voice_matches(v, ne->note_id, ne->channel, ne->key)) {
				v->choking = 1;
				v->choke_fade = 1.0f;
			}
		}
	} else if (e->type == CLAP_EVENT_NOTE_EXPRESSION) {
		const clap_event_note_expression_t* ex = (const clap_event_note_expression_t*)e;
		if (!isfinite(ex->value)) return;
		float val = (float)ex->value;
		for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
			SamplerVoice* v = &s->voices[i];
			if (!v->active || !voice_matches(v, ex->note_id, ex->channel, ex->key)) continue;
			switch (ex->expression_id) {
			case CLAP_NOTE_EXPRESSION_TUNING:
				v->expr_pitch_st = hx_clampf(val, -96.0f, 96.0f);
				break;
			case CLAP_NOTE_EXPRESSION_PRESSURE:
				v->expr_press = hx_clampf(val, 0.0f, 1.0f);
				v->has_expr_press = 1;
				break;
			case CLAP_NOTE_EXPRESSION_BRIGHTNESS:
				v->expr_slide = hx_clampf(val, 0.0f, 1.0f);
				v->has_expr_slide = 1;
				break;
			case CLAP_NOTE_EXPRESSION_VOLUME:
				v->expr_vol = hx_clampf(val, 0.0f, 4.0f);
				break;
			case CLAP_NOTE_EXPRESSION_PAN:
				v->expr_pan = hx_clampf(val, -1.0f, 1.0f);
				break;
			default:
				break;
			}
		}
	} else if (e->type == CLAP_EVENT_MIDI) {
		const clap_event_midi_t* me = (const clap_event_midi_t*)e;
		uint8_t st = me->data[0] & 0xF0u;
		int ch = me->data[0] & 0x0Fu;
		uint8_t d1 = me->data[1] & 127u;
		uint8_t d2 = me->data[2] & 127u;
		if (st == 0x90u) {
			if (d2 > 0) trigger_note(s, ch, (int)d1, (float)d2 / 127.0f, -1);
			else        release_note(s, ch, (int)d1, 0.5f, -1);
		} else if (st == 0x80u) {
			release_note(s, ch, (int)d1, (float)d2 / 127.0f, -1);
		} else if (st == 0xA0u) {
			float pa = (float)d2 / 127.0f;
			for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
				if (s->voices[i].active && s->voices[i].note == (int)d1) {
					s->voices[i].poly_press = pa;
					s->voices[i].has_poly = 1;
				}
			}
		} else if (st == 0xB0u) {
			if (d1 == 120u || d1 == 123u) kill_all_voices(s);
			else hx_mpe_handle_cc(&s->mpe, ch, d1, d2);
		} else if (st == 0xE0u) {
			hx_mpe_handle_bend(&s->mpe, ch, d1, d2);
		} else if (st == 0xD0u) {
			hx_mpe_handle_pressure(&s->mpe, ch, d1);
		}
	}
}

/* ------------------------------------------------------------------ */
/* CLAP Extensions: params, ports, tail, remote_controls, state       */
/* ------------------------------------------------------------------ */

static const char* const kDriveModes[] = {"Warm Tape", "Tube", "Wavefold", "Bitcrush"};
static const char* const kOffOn[]      = {"Off", "On"};
static const char* const kFilterTypes[]= {"Off", "LP12", "LP24", "BP12", "HP12", "Notch"};

static const char* const* sp_choices(clap_id id, int* count)
{
	switch (id) {
	case HX_SP_DRIVE_MODE:  *count = 4; return kDriveModes;
	case HX_SP_CHOKE:
	case HX_SP_ONE_SHOT:
	case HX_SP_MPE_ENABLE:  *count = 2; return kOffOn;
	case HX_SP_FILTER_TYPE: *count = 6; return kFilterTypes;
	default:                *count = 0; return NULL;
	}
}

static uint32_t params_count(const clap_plugin_t* p) { (void)p; return HX_SP_COUNT; }

static bool params_get_info(const clap_plugin_t* p, uint32_t i, clap_param_info_t* info)
{
	(void)p;
	if (i >= HX_SP_COUNT || !info) return false;
	memset(info, 0, sizeof(*info));
	info->id = i;
	info->flags = CLAP_PARAM_IS_AUTOMATABLE | (kSpParams[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
	info->min_value = kSpParams[i].min;
	info->max_value = kSpParams[i].max;
	info->default_value = kSpParams[i].def;
	snprintf(info->name, sizeof(info->name), "%s", kSpParams[i].name);
	snprintf(info->module, sizeof(info->module), "%s", kSpParams[i].module);
	return true;
}

static bool params_get_value(const clap_plugin_t* p, clap_id id, double* v)
{
	const HxClapSampler* s = (const HxClapSampler*)p->plugin_data;
	if (id >= HX_SP_COUNT || !v) return false;
	*v = (double)main_param(s, id);
	return true;
}

static bool params_value_to_text(const clap_plugin_t* p, clap_id id, double v, char* out, uint32_t n)
{
	(void)p;
	if (id >= HX_SP_COUNT || !out || n == 0) return false;
	if (!isfinite(v)) v = kSpParams[id].def;
	else v = (double)hx_clampf((float)v, kSpParams[id].min, kSpParams[id].max);

	int count = 0;
	const char* const* names = sp_choices(id, &count);
	if (names) {
		int idx = (int)floor(v - (double)kSpParams[id].min + 0.5);
		if (idx < 0) idx = 0;
		if (idx >= count) idx = count - 1;
		snprintf(out, n, "%s", names[idx]);
		return true;
	}
	switch (id) {
	case HX_SP_CUTOFF:    snprintf(out, n, "%.0f Hz", v); break;
	case HX_SP_ATTACK:
	case HX_SP_DECAY_REL: snprintf(out, n, "%.3f s", v); break;
	case HX_SP_TRANSPOSE: snprintf(out, n, "%+.1f st", v); break;
	case HX_SP_GAIN:      snprintf(out, n, "%+.1f dB", v); break;
	case HX_SP_MPE_BEND:  snprintf(out, n, "%d st", (int)floor(v + 0.5)); break;
	default:              snprintf(out, n, "%.2f", v); break;
	}
	return true;
}

static bool params_text_to_value(const clap_plugin_t* p, clap_id id, const char* t, double* v)
{
	(void)p;
	if (id >= HX_SP_COUNT || !t || !v) return false;
	int count = 0;
	const char* const* names = sp_choices(id, &count);
	for (int i = 0; i < count; ++i) {
		if (!strcasecmp(t, names[i])) {
			*v = (double)kSpParams[id].min + (double)i;
			return true;
		}
	}
	char* end = NULL;
	double x = strtod(t, &end);
	if (end == t || !isfinite(x)) return false;
	*v = (double)hx_clampf((float)x, kSpParams[id].min, kSpParams[id].max);
	return true;
}

static void params_flush(const clap_plugin_t* p, const clap_input_events_t* in, const clap_output_events_t* out)
{
	(void)out;
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	take_pending_state(s);
	if (in) {
		uint32_t n = in->size(in);
		for (uint32_t i = 0; i < n; ++i) apply_event(s, in->get(in, i));
	}
}

static const clap_plugin_params_t s_ext_params = {
	params_count, params_get_info, params_get_value,
	params_value_to_text, params_text_to_value, params_flush
};

static uint32_t audio_ports_count(const clap_plugin_t* p, bool is_input)
{
	(void)p;
	return is_input ? 0u : 1u;
}

static bool audio_ports_get(const clap_plugin_t* p, uint32_t i, bool is_input, clap_audio_port_info_t* info)
{
	(void)p;
	if (is_input || i != 0 || !info) return false;
	memset(info, 0, sizeof(*info));
	info->id = 0;
	snprintf(info->name, sizeof(info->name), "Main Out");
	info->channel_count = 2;
	info->flags = CLAP_AUDIO_PORT_IS_MAIN;
	info->port_type = CLAP_PORT_STEREO;
	info->in_place_pair = CLAP_INVALID_ID;
	return true;
}

static const clap_plugin_audio_ports_t s_ext_audio_ports = {audio_ports_count, audio_ports_get};

static uint32_t note_ports_count(const clap_plugin_t* p, bool is_input)
{
	(void)p;
	return is_input ? 1u : 0u;
}

static bool note_ports_get(const clap_plugin_t* p, uint32_t i, bool is_input, clap_note_port_info_t* info)
{
	(void)p;
	if (!is_input || i != 0 || !info) return false;
	memset(info, 0, sizeof(*info));
	info->id = 0;
	info->supported_dialects = CLAP_NOTE_DIALECT_CLAP | CLAP_NOTE_DIALECT_MIDI | CLAP_NOTE_DIALECT_MIDI_MPE;
	info->preferred_dialect = CLAP_NOTE_DIALECT_CLAP;
	snprintf(info->name, sizeof(info->name), "Push 3 / MPE In");
	return true;
}

static const clap_plugin_note_ports_t s_ext_note_ports = {note_ports_count, note_ports_get};

static uint32_t tail_samples(const HxClapSampler* s)
{
	double sec = (double)hx_clampf(s->p[HX_SP_DECAY_REL], 0.005f, 10.0f);
	if (s->p[HX_SP_SPACE_MIX] > 0.001f) sec += 1.5;
	if (sec > HX_SP_TAIL_MAX_SEC) sec = HX_SP_TAIL_MAX_SEC;
	return (uint32_t)ceil(sec * s->sr);
}

static uint32_t tail_get(const clap_plugin_t* p)
{
	return tail_samples((const HxClapSampler*)p->plugin_data);
}

static const clap_plugin_tail_t s_ext_tail = {tail_get};

/* Push 3 / 8-Encoder Hardware Remote Controls */
typedef struct {
	const char* sec;
	clap_id id;
	const char* name;
	clap_id p[CLAP_REMOTE_CONTROLS_COUNT];
} HxSpRcPage;

static const HxSpRcPage kSpRcPages[] = {
	{"Push 3 Main", 300u, "Sampler Main", {
		HX_SP_CUTOFF, HX_SP_RES, HX_SP_DRIVE, HX_SP_ATTACK,
		HX_SP_DECAY_REL, HX_SP_TRANSPOSE, HX_SP_SPACE_MIX, HX_SP_GAIN
	}},
	{"Push 3 Kit", 301u, "Mode & MPE", {
		HX_SP_DRIVE_MODE, HX_SP_FILTER_TYPE, HX_SP_CHOKE, HX_SP_MPE_BEND,
		HX_SP_ONE_SHOT, HX_SP_MPE_ENABLE, HX_SP_SPACE_MIX, HX_SP_GAIN
	}}
};

static uint32_t rc_count(const clap_plugin_t* p) { (void)p; return 2u; }
static bool rc_get(const clap_plugin_t* p, uint32_t idx, clap_remote_controls_page_t* pg)
{
	(void)p;
	if (!pg || idx >= 2u) return false;
	memset(pg, 0, sizeof(*pg));
	snprintf(pg->section_name, sizeof(pg->section_name), "%s", kSpRcPages[idx].sec);
	pg->page_id = kSpRcPages[idx].id;
	snprintf(pg->page_name, sizeof(pg->page_name), "%s", kSpRcPages[idx].name);
	for (uint32_t k = 0; k < CLAP_REMOTE_CONTROLS_COUNT; ++k) {
		pg->param_ids[k] = kSpRcPages[idx].p[k];
	}
	return true;
}

static const clap_plugin_remote_controls_t s_ext_rc = {rc_count, rc_get};

/* State save / load */
static bool write_all(const clap_ostream_t* s, const void* buf, int64_t left)
{
	const char* b = (const char*)buf;
	while (left > 0) {
		int64_t w = s->write(s, b, (uint64_t)left);
		if (w <= 0) return false;
		b += w;
		left -= w;
	}
	return true;
}

static int64_t read_upto(const clap_istream_t* s, void* buf, int64_t want)
{
	char* b = (char*)buf;
	int64_t got = 0;
	while (got < want) {
		int64_t r = s->read(s, b + got, (uint64_t)(want - got));
		if (r <= 0) break;
		got += r;
	}
	return got;
}

static bool state_save(const clap_plugin_t* p, const clap_ostream_t* stream)
{
	const HxClapSampler* s = (const HxClapSampler*)p->plugin_data;
	uint32_t hdr[3] = {HX_SP_STATE_MAGIC, HX_SP_STATE_VERSION, HX_SP_COUNT};
	float vals[HX_SP_COUNT];
	for (uint32_t i = 0; i < HX_SP_COUNT; ++i) vals[i] = main_param(s, i);
	uint32_t klen = (uint32_t)strlen(s->kit_path);
	if (klen >= HX_CORE_MAX_PATH) klen = HX_CORE_MAX_PATH - 1;

	if (!write_all(stream, hdr, sizeof(hdr))) return false;
	if (!write_all(stream, vals, sizeof(vals))) return false;
	if (!write_all(stream, &klen, sizeof(klen))) return false;
	if (klen > 0 && !write_all(stream, s->kit_path, klen)) return false;
	return true;
}

static void notify_rescan(const HxClapSampler* s)
{
	if (!s->host || !s->host->get_extension) return;
	const clap_host_params_t* hp = (const clap_host_params_t*)s->host->get_extension(s->host, CLAP_EXT_PARAMS);
	if (hp && hp->rescan) hp->rescan(s->host, CLAP_PARAM_RESCAN_VALUES);
}

static bool state_load(const clap_plugin_t* p, const clap_istream_t* stream)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	uint32_t hdr[3] = {0, 0, 0};
	if (read_upto(stream, hdr, sizeof(hdr)) != (int64_t)sizeof(hdr)) return false;
	if (hdr[0] != HX_SP_STATE_MAGIC || hdr[1] < 1u || hdr[2] == 0u || hdr[2] > 4096u) return false;

	float tmp[HX_SP_COUNT];
	for (uint32_t i = 0; i < HX_SP_COUNT; ++i) tmp[i] = kSpParams[i].def;

	uint32_t have = hdr[2] < HX_SP_COUNT ? hdr[2] : HX_SP_COUNT;
	if (read_upto(stream, tmp, (int64_t)(sizeof(float) * have)) != (int64_t)(sizeof(float) * have)) return false;
	for (uint32_t i = have; i < hdr[2]; ++i) {
		float skip = 0.0f;
		if (read_upto(stream, &skip, 4) != 4) return false;
	}
	for (uint32_t i = 0; i < HX_SP_COUNT; ++i) {
		tmp[i] = hx_clampf(tmp[i], kSpParams[i].min, kSpParams[i].max);
	}

	uint32_t klen = 0;
	char loaded_kit[HX_CORE_MAX_PATH];
	loaded_kit[0] = '\0';
	if (read_upto(stream, &klen, sizeof(klen)) != (int64_t)sizeof(klen)) return false;
	if (klen >= HX_CORE_MAX_PATH) return false;
	if (klen > 0) {
		if (read_upto(stream, loaded_kit, (int64_t)klen) != (int64_t)klen) return false;
		loaded_kit[klen] = '\0';
	}

	unsigned seq = atomic_load_explicit(&s->pending_seq, memory_order_relaxed);
	if (seq & 1u) seq++;
	atomic_store_explicit(&s->pending_seq, seq + 1u, memory_order_relaxed);
	atomic_thread_fence(memory_order_release);
	memcpy(s->pending, tmp, sizeof(tmp));
	atomic_store_explicit(&s->pending_seq, seq + 2u, memory_order_release);

	if (strcmp(loaded_kit, s->kit_path) != 0) {
		if (loaded_kit[0]) {
			HxZoneBank* nb = load_kit_from_path(loaded_kit);
			if (nb) {
				publish_bank(s, nb);
				snprintf(s->kit_path, sizeof(s->kit_path), "%s", loaded_kit);
			}
		} else {
			HxZoneBank* nb = build_builtin_64pad_bank();
			if (nb) {
				publish_bank(s, nb);
				s->kit_path[0] = '\0';
			}
		}
	}

	if (!s->active) take_pending_state(s);
	notify_rescan(s);
	return true;
}

static const clap_plugin_state_t s_ext_state = {state_save, state_load};

/* ------------------------------------------------------------------ */
/* Lifecycle & Audio Process                                          */
/* ------------------------------------------------------------------ */

static bool hx_init(const clap_plugin_t* p)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	if (s->host && s->host->get_extension) {
		s->host_tail = (const clap_host_tail_t*)s->host->get_extension(s->host, CLAP_EXT_TAIL);
	}
	if (!s->bank) {
		char kdir[HX_CORE_MAX_PATH];
		default_kit_dir(kdir, sizeof(kdir));
		HxZoneBank* b = kdir[0] ? load_kit_from_path(kdir) : NULL;
		if (b) {
			s->bank = b;
			snprintf(s->kit_path, sizeof(s->kit_path), "%s", kdir);
		} else {
			s->bank = build_builtin_64pad_bank();
			s->kit_path[0] = '\0';
		}
	}
	hx_mpe_reset(&s->mpe);
	if (s->fx) hx_fx_reset(s->fx);
	return s->bank != NULL;
}

static void hx_destroy(const clap_plugin_t* p)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	HxZoneBank* pb = atomic_exchange_explicit(&s->pending_bank, NULL, memory_order_acq_rel);
	if (pb) free_zone_bank(pb);
	drain_retired_bank(s);
	free_zone_bank(s->bank);
	free(s->fx);
	free(s);
}

static bool hx_activate(const clap_plugin_t* p, double sr, uint32_t min_f, uint32_t max_f)
{
	(void)min_f;
	(void)max_f;
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	take_pending_state(s);
	s->sr = (isfinite(sr) && sr >= 8000.0 && sr <= 768000.0) ? sr : 48000.0;
	kill_all_voices(s);
	hx_mpe_reset(&s->mpe);
	if (s->fx) hx_fx_reset(s->fx);
	s->last_tail = tail_samples(s);
	s->active = 1;
	return true;
}

static void hx_deactivate(const clap_plugin_t* p)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	s->active = 0;
	take_pending_state(s);
	drain_retired_bank(s);
}

static bool hx_start_processing(const clap_plugin_t* p) { (void)p; return true; }
static void hx_stop_processing(const clap_plugin_t* p) { (void)p; }

static void hx_reset(const clap_plugin_t* p)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	kill_all_voices(s);
	hx_mpe_reset(&s->mpe);
	if (s->fx) hx_fx_reset(s->fx);
}

static clap_process_status hx_process_impl(const clap_plugin_t* p, const clap_process_t* proc)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	uint32_t n = proc->frames_count;
	uint32_t nev = proc->in_events ? proc->in_events->size(proc->in_events) : 0;
	uint32_t ei = 0, pos = 0;

	take_pending_state(s);

	const clap_audio_buffer_t* ob = (proc->audio_outputs_count > 0 && proc->audio_outputs) ? &proc->audio_outputs[0] : NULL;
	if (n == 0 || !ob || !ob->data32 || ob->channel_count < 1 || !ob->data32[0]) {
		for (; ei < nev; ++ei) apply_event(s, proc->in_events->get(proc->in_events, ei));
		return CLAP_PROCESS_CONTINUE;
	}

	float* out_l = ob->data32[0];
	float* out_r = (ob->channel_count >= 2 && ob->data32[1]) ? ob->data32[1] : NULL;

	const float sm_coeff = 1.0f - expf(-1.0f / (0.005f * (float)s->sr));
	const float choke_step = 1.0f / (0.003f * (float)s->sr);

	while (pos < n) {
		uint32_t next_ev = n;
		while (ei < nev) {
			const clap_event_header_t* e = proc->in_events->get(proc->in_events, ei);
			if (!e) { ++ei; continue; }
			if (e->time <= pos) {
				apply_event(s, e);
				++ei;
			} else {
				next_ev = e->time < n ? e->time : n;
				break;
			}
		}

		float flt_cut    = hx_clampf(s->p[HX_SP_CUTOFF], 20.0f, 20000.0f);
		float flt_res    = hx_clampf(s->p[HX_SP_RES], 0.0f, 0.96f);
		float drive      = hx_clampf(s->p[HX_SP_DRIVE], 0.0f, 1.0f);
		float atk        = hx_clampf(s->p[HX_SP_ATTACK], 0.0f, 5.0f);
		float dec_rel    = hx_clampf(s->p[HX_SP_DECAY_REL], 0.005f, 10.0f);
		float transpose  = hx_clampf(s->p[HX_SP_TRANSPOSE], -24.0f, 24.0f);
		float space_mix  = hx_clampf(s->p[HX_SP_SPACE_MIX], 0.0f, 1.0f);
		float gain_lin   = hx_db_to_lin(hx_clampf(s->p[HX_SP_GAIN], -48.0f, 12.0f));
		int   dist_mode  = (int)lrintf(s->p[HX_SP_DRIVE_MODE]);
		float bend_rng   = hx_clampf(s->p[HX_SP_MPE_BEND], 1.0f, 96.0f);
		int   flt_type   = (int)lrintf(s->p[HX_SP_FILTER_TYPE]);
		int   mpe_on     = s->p[HX_SP_MPE_ENABLE] >= 0.5f;

		float chorus_mix = space_mix * 0.45f;
		float reverb_mix = space_mix * 0.70f;

		HxZoneBank* bank = s->bank;
		for (uint32_t f = pos; f < next_ev; ++f) {
			float dry_l = 0.0f, dry_r = 0.0f;
			float send_l = 0.0f, send_r = 0.0f;

			if (bank && bank->count > 0) {
				for (int vi = 0; vi < HX_CORE_MAX_VOICES; ++vi) {
					SamplerVoice* v = &s->voices[vi];
					if (!v->active || v->zone_idx < 0 || v->zone_idx >= bank->count) continue;

					const HxZone* z = &bank->zones[v->zone_idx];
					const HxSampleBuf* sb = z->buf;
					if (!sb || sb->frames == 0) {
						v->active = 0;
						continue;
					}

					if (v->choking) {
						v->choke_fade -= choke_step;
						if (v->choke_fade <= 0.0f) {
							v->active = 0;
							continue;
						}
					}

					float raw_press = v->has_expr_press ? v->expr_press
					                : (v->has_poly ? v->poly_press : s->mpe.pressure[v->ch]);
					float raw_slide = v->has_expr_slide ? v->expr_slide : s->mpe.slide[v->ch];
					v->sm_press += (raw_press - v->sm_press) * sm_coeff;
					v->sm_slide += (((raw_slide - 0.5f) * 2.0f) - v->sm_slide) * sm_coeff;
					float press = mpe_on ? v->sm_press : 0.0f;
					float slide = mpe_on ? v->sm_slide : 0.0f;

					float env = hx_adsr_tick(&v->amp_env, atk, 0.0f, 1.0f, dec_rel, s->sr);
					if (v->amp_env.stage == HX_ENV_IDLE) {
						v->active = 0;
						continue;
					}

					double pitch_st = (double)v->note - (double)z->root_key
					                + (double)z->tune_st + (double)transpose;
					if (mpe_on) {
						float ch_rng = s->mpe.rpn_bend_range[v->ch] > 0.0f ? s->mpe.rpn_bend_range[v->ch] : bend_rng;
						pitch_st += (double)(s->mpe.bend_norm[v->ch] * ch_rng);
						if (v->ch != 0) pitch_st += (double)(s->mpe.bend_norm[0] * 2.0f);
						pitch_st += (double)v->expr_pitch_st;
					} else {
						pitch_st += (double)(s->mpe.bend_norm[v->ch] * 2.0f);
					}
					double step = (sb->sr / s->sr) * pow(2.0, hx_clampd(pitch_st, -96.0, 96.0) / 12.0);

					double s_start = (double)z->start * (double)(sb->frames - 1);
					double s_end   = (double)z->end * (double)sb->frames;
					double s_len   = s_end - s_start;
					if (v->pos >= s_end) {
						if (z->loop && !v->released && s_len > 2.0) {
							double xf = (double)HX_CORE_LOOP_XFADE;
							if (xf > s_len * 0.25) xf = s_len * 0.25;
							double body = s_len - xf;
							if (body < 1.0) body = s_len;
							v->pos = s_start + xf + fmod(v->pos - s_end, body);
						} else {
							v->active = 0;
							continue;
						}
					}

					float sl = hx_cubic_read(sb->l, sb->frames, v->pos);
					float sr_v = hx_cubic_read(sb->r, sb->frames, v->pos);

					if (flt_type != HX_FLT_OFF) {
						float oct = press * 2.5f + slide * 2.0f;
						float v_cut = flt_cut * powf(2.0f, oct);
						hx_svf_process(&v->svf, flt_type, v_cut, flt_res, s->sr, &sl, &sr_v);
					}

					float v_drv = hx_clampf(drive + press * 0.25f, 0.0f, 1.0f);
					if (v_drv > 1e-4f) {
						sl   = hx_distort_sample(sl, v_drv, dist_mode);
						sr_v = hx_distort_sample(sr_v, v_drv, dist_mode);
					}

					float g = env * v->strike * v->expr_vol * z->gain_lin * gain_lin * v->choke_fade;
					float pan = hx_clampf(z->pan + v->expr_pan, -1.0f, 1.0f);
					float pan_l = (pan <= 0.0f) ? 1.0f : (1.0f - pan);
					float pan_r = (pan >= 0.0f) ? 1.0f : (1.0f + pan);

					float vl = sl * g * pan_l;
					float vr = sr_v * g * pan_r;
					dry_l += vl;
					dry_r += vr;

					float v_send = 0.55f + press * 0.35f;
					send_l += vl * v_send;
					send_r += vr * v_send;

					v->pos += step;
				}
			}

			if (s->fx && space_mix > 0.0005f) {
				hx_fx_process(s->fx, s->sr,
				              0.65f, 0.38f, chorus_mix,
				              0.30f, 0.36f, 0.38f, reverb_mix,
				              send_l, send_r,
				              &dry_l, &dry_r);
			}

			if (!isfinite(dry_l)) dry_l = 0.0f;
			if (!isfinite(dry_r)) dry_r = 0.0f;
			if (out_r) {
				out_l[f] = dry_l;
				out_r[f] = dry_r;
			} else {
				out_l[f] = 0.5f * (dry_l + dry_r);
			}
		}
		pos = next_ev;
	}

	for (; ei < nev; ++ei) apply_event(s, proc->in_events->get(proc->in_events, ei));

	uint32_t tl = tail_samples(s);
	if (tl > s->last_tail + s->last_tail / 8u || tl + s->last_tail / 8u < s->last_tail) {
		s->last_tail = tl;
		if (s->host_tail && s->host_tail->changed) s->host_tail->changed(s->host);
	}
	return CLAP_PROCESS_CONTINUE;
}

static clap_process_status hx_process(const clap_plugin_t* p, const clap_process_t* proc)
{
	hx_fpstate fp = hx_ftz_enter();
	clap_process_status st = hx_process_impl(p, proc);
	hx_ftz_leave(fp);
	return st;
}

static const void* hx_get_extension(const clap_plugin_t* p, const char* id)
{
	(void)p;
	if (!strcmp(id, CLAP_EXT_PARAMS)) return &s_ext_params;
	if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &s_ext_audio_ports;
	if (!strcmp(id, CLAP_EXT_NOTE_PORTS)) return &s_ext_note_ports;
	if (!strcmp(id, CLAP_EXT_STATE)) return &s_ext_state;
	if (!strcmp(id, CLAP_EXT_TAIL)) return &s_ext_tail;
	if (!strcmp(id, CLAP_EXT_REMOTE_CONTROLS) || !strcmp(id, CLAP_EXT_REMOTE_CONTROLS_COMPAT)) return &s_ext_rc;
	return NULL;
}

static void hx_on_main_thread(const clap_plugin_t* p)
{
	HxClapSampler* s = (HxClapSampler*)p->plugin_data;
	drain_retired_bank(s);
}

static const clap_plugin_t* factory_create(const clap_plugin_factory_t* f,
                                           const clap_host_t* host, const char* id)
{
	(void)f;
	if (!id || strcmp(id, s_desc.id) != 0) return NULL;
	HxClapSampler* s = (HxClapSampler*)calloc(1, sizeof(HxClapSampler));
	if (!s) return NULL;
	s->fx = (HxStereoFx*)calloc(1, sizeof(HxStereoFx));
	if (!s->fx) { free(s); return NULL; }

	s->host = host;
	s->sr = 48000.0;
	for (uint32_t i = 0; i < HX_SP_COUNT; ++i) {
		s->p[i] = kSpParams[i].def;
		s->pending[i] = kSpParams[i].def;
	}
	atomic_init(&s->pending_seq, 0u);
	atomic_init(&s->applied_seq, 0u);
	atomic_init(&s->pending_bank, NULL);
	atomic_init(&s->retired_bank, NULL);

	s->plugin.desc             = &s_desc;
	s->plugin.plugin_data      = s;
	s->plugin.init             = hx_init;
	s->plugin.destroy          = hx_destroy;
	s->plugin.activate         = hx_activate;
	s->plugin.deactivate       = hx_deactivate;
	s->plugin.start_processing = hx_start_processing;
	s->plugin.stop_processing  = hx_stop_processing;
	s->plugin.reset            = hx_reset;
	s->plugin.process          = hx_process;
	s->plugin.get_extension    = hx_get_extension;
	s->plugin.on_main_thread   = hx_on_main_thread;
	return &s->plugin;
}

static uint32_t factory_count(const clap_plugin_factory_t* f) { (void)f; return 1u; }
static const clap_plugin_descriptor_t* factory_desc(const clap_plugin_factory_t* f, uint32_t i)
{
	(void)f;
	return i == 0 ? &s_desc : NULL;
}

static const clap_plugin_factory_t s_factory = {factory_count, factory_desc, factory_create};

static bool entry_init(const char* path) { (void)path; return true; }
static void entry_deinit(void) {}
static const void* entry_get_factory(const char* id)
{
	return strcmp(id, CLAP_PLUGIN_FACTORY_ID) == 0 ? &s_factory : NULL;
}

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
	.clap_version = CLAP_VERSION_INIT,
	.init         = entry_init,
	.deinit       = entry_deinit,
	.get_factory  = entry_get_factory,
};
