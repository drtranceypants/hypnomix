/*
 * HypnoDrumGate — CLAP / VST3 / AUv2 wrapper for the 6-band LR2 Drum Bleed Gate & Transient Shaper.
 *
 * Copyright (C) 2026 HypnoMix Contributors — MIT License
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

#include "hx_drumgate_core.h"

#define HXDG_STATE_MAGIC   0x7FC84447u
#define HXDG_STATE_VERSION 1u
#define HXDG_NARROW_N      256

typedef struct {
	clap_plugin_t plugin;
	const clap_host_t* host;
	hx_drumgate* dsp;
	int active;
	float pending[HXDG_NUM_PARAMS];
	atomic_uint pending_seq;
	atomic_uint applied_seq;
} hxdg_plug;

static const char* const s_features[] = {
	CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
	CLAP_PLUGIN_FEATURE_GATE,
	CLAP_PLUGIN_FEATURE_TRANSIENT_SHAPER,
	CLAP_PLUGIN_FEATURE_STEREO,
	NULL
};

static const clap_plugin_descriptor_t s_desc = {
	.clap_version = CLAP_VERSION_INIT,
	.id           = "org.hypnomix.hypnodrumgate",
	.name         = "HypnoDrumGate",
	.vendor       = "HypnoMix",
	.url          = "https://hypnodaw.bradfieldenterprises.org",
	.manual_url   = "https://hypnodaw.bradfieldenterprises.org",
	.support_url  = "https://hypnodaw.bradfieldenterprises.org",
	.version      = "1.0.0",
	.description  = "Zero-latency 0.000000 dB LR2 phase-aligned 6-band drum bleed gate & transient shaper",
	.features     = s_features,
};

/* ---- State handoff helpers ---- */
static float main_param(const hxdg_plug* h, uint32_t id)
{
	unsigned want = atomic_load_explicit(&h->pending_seq, memory_order_relaxed);
	unsigned got  = atomic_load_explicit(&h->applied_seq, memory_order_acquire);
	return want != got ? h->pending[id] : h->dsp->p[id];
}

static void take_pending_state(hxdg_plug* h)
{
	float tmp[HXDG_NUM_PARAMS];
	unsigned s1 = atomic_load_explicit(&h->pending_seq, memory_order_acquire);
	if (s1 == atomic_load_explicit(&h->applied_seq, memory_order_relaxed) || (s1 & 1u)) return;
	memcpy(tmp, h->pending, sizeof(tmp));
	atomic_thread_fence(memory_order_acquire);
	if (atomic_load_explicit(&h->pending_seq, memory_order_relaxed) != s1) return;
	memcpy(h->dsp->p, tmp, sizeof(tmp));
	atomic_store_explicit(&h->applied_seq, s1, memory_order_release);
}

/* ---- Params ---- */
static uint32_t params_count(const clap_plugin_t* p) { (void)p; return HXDG_NUM_PARAMS; }

static bool params_get_info(const clap_plugin_t* p, uint32_t i, clap_param_info_t* info)
{
	(void)p;
	if (i >= HXDG_NUM_PARAMS || !info) return false;
	memset(info, 0, sizeof(*info));
	info->id = i;
	info->flags = CLAP_PARAM_IS_AUTOMATABLE | (hxdg_param_table[i].stepped ? CLAP_PARAM_IS_STEPPED : 0);
	info->min_value = hxdg_param_table[i].min;
	info->max_value = hxdg_param_table[i].max;
	info->default_value = hxdg_param_table[i].def;
	snprintf(info->name, sizeof(info->name), "%s", hxdg_param_table[i].name);
	snprintf(info->module, sizeof(info->module), "%s", hxdg_param_table[i].module);
	return true;
}

static bool params_get_value(const clap_plugin_t* p, clap_id id, double* v)
{
	const hxdg_plug* h = (const hxdg_plug*)p->plugin_data;
	if (id >= HXDG_NUM_PARAMS || !v) return false;
	*v = (double)main_param(h, id);
	return true;
}

static bool params_value_to_text(const clap_plugin_t* p, clap_id id, double v, char* out, uint32_t n)
{
	(void)p;
	if (id >= HXDG_NUM_PARAMS || !out || n == 0) return false;
	if (!isfinite(v)) v = hxdg_param_table[id].def;
	else v = (double)hxdg_clampf((float)v, hxdg_param_table[id].min, hxdg_param_table[id].max);

	switch (id) {
	case HXDG_P_ENABLE:
		snprintf(out, n, "%s", v >= 0.5 ? "On" : "Off");
		break;
	case HXDG_P_THRESHOLD:
	case HXDG_P_RANGE:
	case HXDG_P_OUTPUT:
		snprintf(out, n, "%+.1f dB", v);
		break;
	case HXDG_P_HIGH_BIAS:
		snprintf(out, n, "+%.1f dB", v);
		break;
	case HXDG_P_ATTACK:
	case HXDG_P_HOLD:
	case HXDG_P_RELEASE:
		snprintf(out, n, "%.1f ms", v);
		break;
	case HXDG_P_PUNCH:
		snprintf(out, n, "%+.0f %%", v);
		break;
	case HXDG_P_MIX:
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
	if (id >= HXDG_NUM_PARAMS || !t || !v) return false;
	if (id == HXDG_P_ENABLE) {
		if (!strcasecmp(t, "Off")) { *v = 0.0; return true; }
		if (!strcasecmp(t, "On"))  { *v = 1.0; return true; }
	}
	char* end = NULL;
	double x = strtod(t, &end);
	if (end == t || !isfinite(x)) return false;
	*v = (double)hxdg_clampf((float)x, hxdg_param_table[id].min, hxdg_param_table[id].max);
	return true;
}

static void apply_event(hxdg_plug* h, const clap_event_header_t* e)
{
	if (!e || e->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
	if (e->type == CLAP_EVENT_PARAM_VALUE) {
		const clap_event_param_value_t* pv = (const clap_event_param_value_t*)e;
		if (pv->param_id < HXDG_NUM_PARAMS && isfinite(pv->value)) {
			h->dsp->p[pv->param_id] = hxdg_clampf((float)pv->value,
			                                      hxdg_param_table[pv->param_id].min,
			                                      hxdg_param_table[pv->param_id].max);
		}
	}
}

static void params_flush(const clap_plugin_t* p, const clap_input_events_t* in, const clap_output_events_t* out)
{
	(void)out;
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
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

/* ---- Push 3 Remote Controls ---- */
static const clap_id kDgPush3Ids[CLAP_REMOTE_CONTROLS_COUNT] = {
	HXDG_P_THRESHOLD, HXDG_P_HIGH_BIAS, HXDG_P_RANGE, HXDG_P_ATTACK,
	HXDG_P_HOLD, HXDG_P_RELEASE, HXDG_P_PUNCH, HXDG_P_MIX
};

static uint32_t rc_count(const clap_plugin_t* p) { (void)p; return 1u; }
static bool rc_get(const clap_plugin_t* p, uint32_t idx, clap_remote_controls_page_t* pg)
{
	(void)p;
	if (!pg || idx != 0u) return false;
	memset(pg, 0, sizeof(*pg));
	snprintf(pg->section_name, sizeof(pg->section_name), "Push 3 Gate");
	pg->page_id = 400u;
	snprintf(pg->page_name, sizeof(pg->page_name), "6-Band Drum Gate");
	for (uint32_t k = 0; k < CLAP_REMOTE_CONTROLS_COUNT; ++k) pg->param_ids[k] = kDgPush3Ids[k];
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
	const hxdg_plug* h = (const hxdg_plug*)p->plugin_data;
	uint32_t hdr[3] = {HXDG_STATE_MAGIC, HXDG_STATE_VERSION, HXDG_NUM_PARAMS};
	float cur[HXDG_NUM_PARAMS];
	for (uint32_t i = 0; i < HXDG_NUM_PARAMS; ++i) cur[i] = main_param(h, i);
	return write_all(s, hdr, sizeof(hdr)) && write_all(s, cur, sizeof(cur));
}

static void notify_rescan(const hxdg_plug* h)
{
	if (!h->host || !h->host->get_extension) return;
	const clap_host_params_t* hp = (const clap_host_params_t*)h->host->get_extension(h->host, CLAP_EXT_PARAMS);
	if (hp && hp->rescan) hp->rescan(h->host, CLAP_PARAM_RESCAN_VALUES);
}

static bool state_load(const clap_plugin_t* p, const clap_istream_t* s)
{
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
	uint32_t hdr[3] = {0, 0, 0};
	if (read_upto(s, hdr, sizeof(hdr)) != (int64_t)sizeof(hdr)) return false;
	if (hdr[0] != HXDG_STATE_MAGIC || hdr[1] < 1u || hdr[2] == 0u || hdr[2] > 4096u) return false;

	float tmp[HXDG_NUM_PARAMS];
	for (uint32_t i = 0; i < HXDG_NUM_PARAMS; ++i) tmp[i] = hxdg_param_table[i].def;

	uint32_t have = hdr[2] < HXDG_NUM_PARAMS ? hdr[2] : HXDG_NUM_PARAMS;
	if (read_upto(s, tmp, (int64_t)(sizeof(float) * have)) != (int64_t)(sizeof(float) * have)) return false;
	for (uint32_t i = have; i < hdr[2]; ++i) {
		float skip = 0.0f;
		if (read_upto(s, &skip, 4) != 4) return false;
	}
	for (uint32_t i = 0; i < HXDG_NUM_PARAMS; ++i) {
		tmp[i] = hxdg_clampf(tmp[i], hxdg_param_table[i].min, hxdg_param_table[i].max);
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
static bool pl_init(const clap_plugin_t* p) { (void)p; return true; }

static void pl_destroy(const clap_plugin_t* p)
{
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
	free(h->dsp);
	free(h);
}

static bool pl_activate(const clap_plugin_t* p, double sr, uint32_t mn, uint32_t mx)
{
	(void)mn;
	(void)mx;
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
	take_pending_state(h);
	double fsr = (isfinite(sr) && sr >= 8000.0 && sr <= 768000.0) ? sr : 48000.0;
	if (fabs(h->dsp->sr - fsr) < 1.0) {
		hx_drumgate_clear_state(h->dsp);
	} else {
		float keep[HXDG_NUM_PARAMS];
		memcpy(keep, h->dsp->p, sizeof(keep));
		hx_drumgate_init(h->dsp, fsr);
		memcpy(h->dsp->p, keep, sizeof(keep));
	}
	h->active = 1;
	return true;
}

static void pl_deactivate(const clap_plugin_t* p)
{
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
	h->active = 0;
	take_pending_state(h);
}

static bool pl_start(const clap_plugin_t* p) { (void)p; return true; }
static void pl_stop(const clap_plugin_t* p) { (void)p; }
static void pl_reset(const clap_plugin_t* p)
{
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
	hx_drumgate_clear_state(h->dsp);
}
static void pl_tick(const clap_plugin_t* p) { (void)p; }

static clap_process_status pl_process_impl(const clap_plugin_t* p, const clap_process_t* pr)
{
	hxdg_plug* h = (hxdg_plug*)p->plugin_data;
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
			hx_drumgate_process(h->dsp, in_l + pos, in_r + pos, out_l + pos, out_r + pos, next - pos);
		} else {
			uint32_t q = pos;
			while (q < next) {
				float sl[HXDG_NARROW_N], sr_[HXDG_NARROW_N], tl[HXDG_NARROW_N], tr[HXDG_NARROW_N];
				uint32_t m = next - q > HXDG_NARROW_N ? HXDG_NARROW_N : next - q;
				for (uint32_t j = 0; j < m; ++j) {
					sl[j]  = in_l ? in_l[q + j] : 0.0f;
					sr_[j] = in_r ? in_r[q + j] : 0.0f;
				}
				hx_drumgate_process(h->dsp, sl, sr_, tl, tr, m);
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
	if (!strcmp(id, CLAP_EXT_REMOTE_CONTROLS) || !strcmp(id, CLAP_EXT_REMOTE_CONTROLS_COMPAT)) return &s_ext_rc;
	return NULL;
}

static const clap_plugin_t* create_plugin(const clap_host_t* host)
{
	hxdg_plug* h = (hxdg_plug*)calloc(1, sizeof(*h));
	if (!h) return NULL;
	h->dsp = (hx_drumgate*)calloc(1, sizeof(hx_drumgate));
	if (!h->dsp) { free(h); return NULL; }
	hx_drumgate_init(h->dsp, 48000.0);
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
	CLAP_VERSION_INIT, ent_init, ent_deinit, ent_get
};
