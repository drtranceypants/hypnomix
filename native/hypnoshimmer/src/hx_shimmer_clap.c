/*
 * HypnoShimmer — CLAP / VST3 / AUv2 wrapper for the Octave-Up Spectral Shimmer Hall Reverb.
 *
 * Copyright (C) 2026 HypnoMix Contributors — GPL-2.0-or-later
 */

#ifndef _USE_MATH_DEFINES
#define _USE_MATH_DEFINES
#endif

#include <clap/clap.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _MSC_VER
#  define strcasecmp _stricmp
#else
#  include <strings.h>
#endif

#if defined(_MSC_VER) && defined(__STDC_NO_ATOMICS__)
#  ifndef WIN32_LEAN_AND_MEAN
#    define WIN32_LEAN_AND_MEAN
#  endif
#  include <windows.h>
typedef volatile long atomic_uint;
#  define memory_order_relaxed 0
#  define memory_order_acquire 2
#  define memory_order_release 3
#  define atomic_init(p, v) (*(p) = (v))
#  define atomic_load_explicit(p, o) (*(p))
#  define atomic_store_explicit(p, v, o) do { MemoryBarrier(); *(p) = (v); MemoryBarrier(); } while (0)
#  define atomic_thread_fence(o) MemoryBarrier()
#else
#  include <stdatomic.h>
#endif

#include "hx_shimmer_core.h"

#define HXSH_STATE_MAGIC   0x7FC85348u
#define HXSH_STATE_VERSION 1u
#define HXSH_TAIL_MAX_SEC  60.0
#define HXSH_NARROW_N      256

typedef struct {
	clap_plugin_t plugin;
	const clap_host_t* host;
	const clap_host_tail_t* host_tail;
	hx_shimmer* dsp;
	int active;
	float pending[HXSH_NUM_PARAMS];
	atomic_uint pending_seq;
	atomic_uint applied_seq;
	uint32_t last_tail;
} hxsh_plug;

static const char* const s_features[] = {
	CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
	CLAP_PLUGIN_FEATURE_REVERB,
	CLAP_PLUGIN_FEATURE_STEREO,
	NULL
};

static const clap_plugin_descriptor_t s_desc = {
	.clap_version = CLAP_VERSION_INIT,
	.id           = "org.hypnomix.hypnoshimmer",
	.name         = "HypnoShimmer",
	.vendor       = "HypnoMix",
	.url          = "https://hypnodaw.bradfieldenterprises.org",
	.manual_url   = "https://hypnodaw.bradfieldenterprises.org",
	.support_url  = "https://hypnodaw.bradfieldenterprises.org",
	.version      = "1.0.0",
	.description  = "Octave-up spectral shimmer hall reverb with 8-line Hadamard FDN & lossless Freeze",
	.features     = s_features,
};

/* ---- State handoff helpers ---- */
static float main_param(const hxsh_plug* h, uint32_t id)
{
	unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
	unsigned got  = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
	return want != got ? h->pending[id] : h->dsp->p[id];
}

static void take_pending_state(hxsh_plug* h)
{
	float tmp[HXSH_NUM_PARAMS];
	unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
	if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
	memcpy(tmp, h->pending, sizeof(tmp));
	atomic_thread_fence(memory_order_acquire);
	if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return;
	memcpy(h->dsp->p, tmp, sizeof(tmp));
	atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

/* ---- Params ---- */
static uint32_t params_count(const clap_plugin_t* p) { (void)p; return HXSH_NUM_PARAMS; }

static bool params_get_info(const clap_plugin_t* p, uint32_t i, clap_param_info_t* info)
{
	(void)p;
	if (i >= HXSH_NUM_PARAMS || !info) return false;
	memset(info, 0, sizeof(*info));
	info->id = i;
	info->flags = CLAP_PARAM_IS_AUTOMATABLE | (hxsh_param_table[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
	info->min_value = hxsh_param_table[i].min;
	info->max_value = hxsh_param_table[i].max;
	info->default_value = hxsh_param_table[i].def;
	snprintf(info->name, sizeof(info->name), "%s", hxsh_param_table[i].name);
	snprintf(info->module, sizeof(info->module), "%s", hxsh_param_table[i].module);
	return true;
}

static bool params_get_value(const clap_plugin_t* p, clap_id id, double* v)
{
	const hxsh_plug* h = (const hxsh_plug*)p->plugin_data;
	if (id >= HXSH_NUM_PARAMS || !v) return false;
	*v = (double)main_param(h, id);
	return true;
}

static bool params_value_to_text(const clap_plugin_t* p, clap_id id, double v, char* out, uint32_t n)
{
	(void)p;
	if (id >= HXSH_NUM_PARAMS || !out || n == 0) return false;
	if (!isfinite(v)) v = hxsh_param_table[id].def;
	else v = (double)hxsh_clampf((float)v, hxsh_param_table[id].min, hxsh_param_table[id].max);

	switch (id) {
	case HXSH_P_FREEZE:
	case HXSH_P_ENABLE:
		snprintf(out, n, "%s", v >= 0.5 ? "On" : "Off");
		break;
	case HXSH_P_DECAY:
		snprintf(out, n, "%.2f s", v);
		break;
	case HXSH_P_PREDELAY:
		snprintf(out, n, "%.1f ms", v);
		break;
	case HXSH_P_DAMPING:
	case HXSH_P_LOW_CUT:
	case HXSH_P_HIGH_CUT:
		snprintf(out, n, "%.0f Hz", v);
		break;
	case HXSH_P_MODULATION:
	case HXSH_P_WIDTH:
	case HXSH_P_SHIMMER:
	case HXSH_P_MIX:
	case HXSH_P_DIFFUSION:
	case HXSH_P_ER_LEVEL:
		snprintf(out, n, "%.0f %%", v);
		break;
	default:
		snprintf(out, n, "%.2f", v);
		break;
	}
	return true;
}

static bool params_text_to_value(const clap_plugin_t* p, clap_id id, const char* t, double* v)
{
	(void)p;
	if (id >= HXSH_NUM_PARAMS || !t || !v) return false;
	if (id == HXSH_P_FREEZE || id == HXSH_P_ENABLE) {
		if (!strcasecmp(t, "Off")) { *v = 0.0; return true; }
		if (!strcasecmp(t, "On"))  { *v = 1.0; return true; }
	}
	char* end = NULL;
	double x = strtod(t, &end);
	if (end == t || !isfinite(x)) return false;
	*v = (double)hxsh_clampf((float)x, hxsh_param_table[id].min, hxsh_param_table[id].max);
	return true;
}

static void apply_event(hxsh_plug* h, const clap_event_header_t* e)
{
	if (!e || e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
	if (e->type == CLAP_EVENT_PARAM_VALUE) {
		const clap_event_param_value_t* pv = (const clap_event_param_value_t*)e;
		if (pv->param_id < HXSH_NUM_PARAMS && isfinite(pv->value)) {
			h->dsp->p[pv->param_id] = hxsh_clampf((float)pv->value,
			                                      hxsh_param_table[pv->param_id].min,
			                                      hxsh_param_table[pv->param_id].max);
		}
	}
}

static void params_flush(const clap_plugin_t* p, const clap_input_events_t* in, const clap_output_events_t* out)
{
	(void)out;
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	take_pending_state(h);
	if (in) {
		uint32_t n = in->size(in);
		for (uint32_t i = 0; i < n; ++i) apply_event(h, in->get(in, i));
	}
}

static const clap_plugin_params_t s_ext_params = {
	params_count, params_get_info, params_get_value,
	params_value_to_text, params_text_to_value, params_flush
};

/* ---- Audio Ports ---- */
static uint32_t ports_count(const clap_plugin_t* p, bool is_input) { (void)p; (void)is_input; return 1u; }
static bool ports_get(const clap_plugin_t* p, uint32_t i, bool is_input, clap_audio_port_info_t* info)
{
	(void)p;
	if (i != 0 || !info) return false;
	memset(info, 0, sizeof(*info));
	info->id = 0;
	snprintf(info->name, sizeof(info->name), "%s", is_input ? "In" : "Out");
	info->channel_count = 2;
	info->flags = CLAP_AUDIO_PORT_IS_MAIN;
	info->port_type = CLAP_PORT_STEREO;
	info->in_place_pair = CLAP_INVALID_ID;
	return true;
}

static const clap_plugin_audio_ports_t s_ext_ports = {ports_count, ports_get};

/* ---- Tail ---- */
static uint32_t tail_samples(const hxsh_plug* h)
{
	const float* P = h->dsp->p;
	if (P[HXSH_P_ENABLE] < 0.5f || P[HXSH_P_MIX] <= 0.001f) return 0u;
	double sec = HXSH_TAIL_MAX_SEC;
	if (P[HXSH_P_FREEZE] < 0.5f) {
		double pre = (double)hxsh_clampf(P[HXSH_P_PREDELAY], 0.0f, 250.0f) * 0.001;
		double dec = (double)hxsh_clampf(P[HXSH_P_DECAY], 0.2f, 30.0f);
		sec = pre + dec * 1.1;
		if (sec > HXSH_TAIL_MAX_SEC) sec = HXSH_TAIL_MAX_SEC;
	}
	return (uint32_t)ceil(sec * h->dsp->sr);
}

static uint32_t tail_get(const clap_plugin_t* p)
{
	return tail_samples((const hxsh_plug*)p->plugin_data);
}

static const clap_plugin_tail_t s_ext_tail = {tail_get};

/* ---- Push 3 Remote Controls ---- */
static const clap_id kShPush3Pages[2][CLAP_REMOTE_CONTROLS_COUNT] = {
	{
		HXSH_P_SIZE, HXSH_P_DECAY, HXSH_P_PREDELAY, HXSH_P_DAMPING,
		HXSH_P_LOW_CUT, HXSH_P_MODULATION, HXSH_P_SHIMMER, HXSH_P_MIX
	},
	{
		HXSH_P_HIGH_CUT, HXSH_P_WIDTH, HXSH_P_DIFFUSION, HXSH_P_ER_LEVEL,
		HXSH_P_FREEZE, HXSH_P_ENABLE, HXSH_P_SHIMMER, HXSH_P_MIX
	}
};

static uint32_t rc_count(const clap_plugin_t* p) { (void)p; return 2u; }
static bool rc_get(const clap_plugin_t* p, uint32_t idx, clap_remote_controls_page_t* pg)
{
	(void)p;
	if (!pg || idx >= 2u) return false;
	memset(pg, 0, sizeof(*pg));
	snprintf(pg->section_name, sizeof(pg->section_name), "Push 3 Shimmer");
	pg->page_id = 500u + idx;
	snprintf(pg->page_name, sizeof(pg->page_name), idx == 0 ? "Shimmer Main" : "Tone & Freeze");
	for (uint32_t k = 0; k < CLAP_REMOTE_CONTROLS_COUNT; ++k) pg->param_ids[k] = kShPush3Pages[idx][k];
	return true;
}

static const clap_plugin_remote_controls_t s_ext_rc = {rc_count, rc_get};

/* ---- State ---- */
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

static bool state_save(const clap_plugin_t* p, const clap_ostream_t* s)
{
	const hxsh_plug* h = (const hxsh_plug*)p->plugin_data;
	uint32_t hdr[3] = {HXSH_STATE_MAGIC, HXSH_STATE_VERSION, HXSH_NUM_PARAMS};
	float cur[HXSH_NUM_PARAMS];
	for (uint32_t i = 0; i < HXSH_NUM_PARAMS; ++i) cur[i] = main_param(h, i);
	return write_all(s, hdr, sizeof(hdr)) && write_all(s, cur, sizeof(cur));
}

static void notify_rescan(const hxsh_plug* h)
{
	if (!h->host || !h->host->get_extension) return;
	const clap_host_params_t* hp = (const clap_host_params_t*)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
	if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
}

static bool state_load(const clap_plugin_t* p, const clap_istream_t* s)
{
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	uint32_t hdr[3] = {0, 0, 0};
	if (read_upto(s, hdr, sizeof(hdr)) != (int64_t)sizeof(hdr)) return false;
	if (hdr[0] != HXSH_STATE_MAGIC || hdr[1] < 1u || hdr[2] == 0u || hdr[2] > 4096u) return false;

	float tmp[HXSH_NUM_PARAMS];
	for (uint32_t i = 0; i < HXSH_NUM_PARAMS; ++i) tmp[i] = hxsh_param_table[i].def;

	uint32_t have = hdr[2] < HXSH_NUM_PARAMS ? hdr[2] : HXSH_NUM_PARAMS;
	if (read_upto(s, tmp, (int64_t)(sizeof(float) * have)) != (int64_t)(sizeof(float) * have)) return false;
	for (uint32_t i = have; i < hdr[2]; ++i) {
		float skip = 0.0f;
		if (read_upto(s, &skip, 4) != 4) return false;
	}
	for (uint32_t i = 0; i < HXSH_NUM_PARAMS; ++i) {
		tmp[i] = hxsh_clampf(tmp[i], hxsh_param_table[i].min, hxsh_param_table[i].max);
	}

	unsigned seq = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
	if (seq & 1u) seq++;
	atomic_store_explicit(&h->pending_seq, seq + 1u, memory_order_relaxed);
	atomic_thread_fence(memory_order_release);
	memcpy(h->pending, tmp, sizeof(tmp));
	atomic_store_explicit(&h->pending_seq, seq + 2u, memory_order_release);
	if (!h->active) take_pending_state(h);
	notify_rescan(h);
	return true;
}

static const clap_plugin_state_t s_ext_state = {state_save, state_load};

/* ---- Lifecycle & Process ---- */
static bool pl_init(const clap_plugin_t* p)
{
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	if (h->host && h->host->get_extension) {
		h->host_tail = (const clap_host_tail_t*)h->host->get_extension(h->host, CLAP_EXT_TAIL);
	}
	return true;
}

static void pl_destroy(const clap_plugin_t* p)
{
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	hx_shimmer_free(h->dsp);
	free(h->dsp);
	free(h);
}

static bool pl_activate(const clap_plugin_t* p, double sr, uint32_t mn, uint32_t mx)
{
	(void)mn;
	(void)mx;
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	take_pending_state(h);
	double fsr = (isfinite(sr) && sr >= 8000.0 && sr <= 768000.0) ? sr : 48000.0;
	if (fabs(h->dsp->sr - fsr) < 1.0) {
		hx_shimmer_clear_state(h->dsp);
	} else {
		float keep[HXSH_NUM_PARAMS];
		memcpy(keep, h->dsp->p, sizeof(keep));
		if (!hx_shimmer_init(h->dsp, fsr)) return false;
		memcpy(h->dsp->p, keep, sizeof(keep));
	}
	h->last_tail = tail_samples(h);
	h->active = 1;
	return true;
}

static void pl_deactivate(const clap_plugin_t* p)
{
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	h->active = 0;
	take_pending_state(h);
}

static bool pl_start(const clap_plugin_t* p) { (void)p; return true; }
static void pl_stop(const clap_plugin_t* p) { (void)p; }
static void pl_reset(const clap_plugin_t* p)
{
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	hx_shimmer_clear_state(h->dsp);
}
static void pl_tick(const clap_plugin_t* p) { (void)p; }

static clap_process_status pl_process_impl(const clap_plugin_t* p, const clap_process_t* pr)
{
	hxsh_plug* h = (hxsh_plug*)p->plugin_data;
	uint32_t n = pr->frames_count;
	uint32_t nev = pr->in_events ? pr->in_events->size(pr->in_events) : 0;
	uint32_t ei = 0, pos = 0;

	take_pending_state(h);

	const clap_audio_buffer_t* ib = pr->audio_inputs_count ? &pr->audio_inputs[0] : NULL;
	const clap_audio_buffer_t* ob = pr->audio_outputs_count ? &pr->audio_outputs[0] : NULL;
	if (n == 0 || !ob || !ob->data32 || ob->channel_count < 1 || !ob->data32[0]) {
		for (; ei < nev; ++ei) apply_event(h, pr->in_events->get(pr->in_events, ei));
		return CLAP_PROCESS_CONTINUE;
	}

	float* out_l = ob->data32[0];
	float* out_r = (ob->channel_count >= 2 && ob->data32[1]) ? ob->data32[1] : NULL;
	int have_in = ib && ib->data32 && ib->channel_count >= 1 && ib->data32[0];
	const float* in_l = have_in ? ib->data32[0] : NULL;
	const float* in_r = (have_in && ib->channel_count >= 2 && ib->data32[1]) ? ib->data32[1] : in_l;
	int narrow = !in_l || !out_r;

	while (pos < n) {
		uint32_t next = n;
		while (ei < nev) {
			const clap_event_header_t* e = pr->in_events->get(pr->in_events, ei);
			if (!e) { ++ei; continue; }
			if (e->time <= pos) { apply_event(h, e); ++ei; }
			else { next = e->time < n ? e->time : n; break; }
		}

		if (!narrow) {
			hx_shimmer_process(h->dsp, in_l + pos, in_r + pos, out_l + pos, out_r + pos, next - pos);
		} else {
			uint32_t q = pos;
			while (q < next) {
				float sl[HXSH_NARROW_N], sr_[HXSH_NARROW_N], tl[HXSH_NARROW_N], tr[HXSH_NARROW_N];
				uint32_t m = next - q > HXSH_NARROW_N ? HXSH_NARROW_N : next - q;
				for (uint32_t j = 0; j < m; ++j) {
					sl[j]  = in_l ? in_l[q + j] : 0.0f;
					sr_[j] = in_r ? in_r[q + j] : 0.0f;
				}
				hx_shimmer_process(h->dsp, sl, sr_, tl, tr, m);
				if (out_r) {
					memcpy(out_l + q, tl, m * sizeof(float));
					memcpy(out_r + q, tr, m * sizeof(float));
				} else {
					for (uint32_t j = 0; j < m; ++j) out_l[q + j] = 0.5f * (tl[j] + tr[j]);
				}
				q += m;
			}
		}
		pos = next;
	}

	for (; ei < nev; ++ei) apply_event(h, pr->in_events->get(pr->in_events, ei));

	uint32_t tl = tail_samples(h);
	if (tl > h->last_tail + h->last_tail / 8u || tl + h->last_tail / 8u < h->last_tail) {
		h->last_tail = tl;
		if (h->host_tail && h->host_tail->changed) h->host_tail->changed(h->host);
	}
	return CLAP_PROCESS_CONTINUE;
}

static clap_process_status pl_process(const clap_plugin_t* p, const clap_process_t* pr)
{
	hx_fpstate fp = hx_ftz_enter();
	clap_process_status st = pl_process_impl(p, pr);
	hx_ftz_leave(fp);
	return st;
}

static const void* pl_ext(const clap_plugin_t* p, const char* id)
{
	(void)p;
	if (!strcmp(id, CLAP_EXT_PARAMS)) return &s_ext_params;
	if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &s_ext_ports;
	if (!strcmp(id, CLAP_EXT_STATE)) return &s_ext_state;
	if (!strcmp(id, CLAP_EXT_TAIL)) return &s_ext_tail;
	if (!strcmp(id, CLAP_EXT_REMOTE_CONTROLS) || !strcmp(id, CLAP_EXT_REMOTE_CONTROLS_COMPAT)) return &s_ext_rc;
	return NULL;
}

static const clap_plugin_t* create_plugin(const clap_host_t* host)
{
	hxsh_plug* h = (hxsh_plug*)calloc(1, sizeof(*h));
	if (!h) return NULL;
	h->dsp = (hx_shimmer*)calloc(1, sizeof(hx_shimmer));
	if (!h->dsp) { free(h); return NULL; }
	if (!hx_shimmer_init(h->dsp, 48000.0)) { free(h->dsp); free(h); return NULL; }
	h->host = host;
	memcpy(h->pending, h->dsp->p, sizeof(h->pending));
	atomic_init(&h->pending_seq, 0u);
	atomic_init(&h->applied_seq, 0u);

	h->plugin.desc             = &s_desc;
	h->plugin.plugin_data      = h;
	h->plugin.init             = pl_init;
	h->plugin.destroy          = pl_destroy;
	h->plugin.activate         = pl_activate;
	h->plugin.deactivate       = pl_deactivate;
	h->plugin.start_processing = pl_start;
	h->plugin.stop_processing  = pl_stop;
	h->plugin.reset            = pl_reset;
	h->plugin.process          = pl_process;
	h->plugin.get_extension    = pl_ext;
	h->plugin.on_main_thread   = pl_tick;
	return &h->plugin;
}

static uint32_t fac_count(const clap_plugin_factory_t* f) { (void)f; return 1u; }
static const clap_plugin_descriptor_t* fac_desc(const clap_plugin_factory_t* f, uint32_t i)
{
	(void)f;
	return i == 0 ? &s_desc : NULL;
}
static const clap_plugin_t* fac_create(const clap_plugin_factory_t* f, const clap_host_t* host, const char* id)
{
	(void)f;
	return (id && !strcmp(id, s_desc.id)) ? create_plugin(host) : NULL;
}

static const clap_plugin_factory_t s_factory = {fac_count, fac_desc, fac_create};

static bool ent_init(const char* path) { (void)path; return true; }
static void ent_deinit(void) {}
static const void* ent_get(const char* id) { return !strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? &s_factory : NULL; }

CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
	.clap_version = CLAP_VERSION_INIT, ent_init, ent_deinit, ent_get
};
