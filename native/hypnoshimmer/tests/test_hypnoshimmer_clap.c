/*
 * HypnoShimmer C DSP + CLAP regression & adversarial fuzz tests.
 */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "hx_shimmer_clap.c"

static int g_fails = 0, g_checks = 0;
#define CHECK(c, ...) do { g_checks++; if (!(c)) { g_fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static int g_tail_changed = 0;
static void h_rescan(const clap_host_t* h, clap_param_rescan_flags f) { (void)h; (void)f; }
static void h_clear(const clap_host_t* h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void h_req_flush(const clap_host_t* h) { (void)h; }
static const clap_host_params_t kHostParams = {h_rescan, h_clear, h_req_flush};
static void h_tail_changed(const clap_host_t* h) { (void)h; g_tail_changed++; }
static const clap_host_tail_t kHostTail = {h_tail_changed};
static const void* h_get_ext(const clap_host_t* h, const char* id) {
	(void)h;
	if (!strcmp(id, CLAP_EXT_PARAMS)) return &kHostParams;
	if (!strcmp(id, CLAP_EXT_TAIL)) return &kHostTail;
	return NULL;
}
static void h_noop(const clap_host_t* h) { (void)h; }
static const clap_host_t kHost = {
	CLAP_VERSION_INIT, NULL, "ShimmerTest", "HypnoMix", "", "1.0", h_get_ext, h_noop, h_noop, h_noop
};

static clap_event_param_value_t g_evs[32];
static uint32_t g_nev = 0;
static uint32_t ev_size(const clap_input_events_t* l) { (void)l; return g_nev; }
static const clap_event_header_t* ev_get(const clap_input_events_t* l, uint32_t i) {
	(void)l;
	return i < g_nev ? &g_evs[i].header : NULL;
}
static const clap_input_events_t kInEvents = {NULL, ev_size, ev_get};
static bool out_push(const clap_output_events_t* l, const clap_event_header_t* e) { (void)l; (void)e; return true; }
static const clap_output_events_t kOutEvents = {NULL, out_push};

static void push_param(uint32_t t, clap_id id, double val) {
	clap_event_param_value_t* e = &g_evs[g_nev++]; memset(e, 0, sizeof(*e));
	e->header.size = sizeof(*e); e->header.time = t;
	e->header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->header.type = CLAP_EVENT_PARAM_VALUE;
	e->param_id = id; e->value = val;
	e->port_index = -1; e->channel = -1; e->key = -1; e->note_id = -1;
}

typedef struct { uint8_t* buf; int64_t len, pos, cap; int chunk, fail_at; } mem_t;
static int64_t m_write(const clap_ostream_t* s, const void* b, uint64_t n) {
	mem_t* m = (mem_t*)s->ctx;
	if (m->fail_at >= 0 && m->pos >= m->fail_at) return -1;
	if (m->chunk && (int64_t)n > m->chunk) n = (uint64_t)m->chunk;
	if (m->pos + (int64_t)n > m->cap) {
		m->cap = (m->pos + (int64_t)n) * 2 + 64;
		m->buf = (uint8_t*)realloc(m->buf, (size_t)m->cap);
	}
	memcpy(m->buf + m->pos, b, (size_t)n);
	m->pos += (int64_t)n;
	if (m->pos > m->len) m->len = m->pos;
	return (int64_t)n;
}
static int64_t m_read(const clap_istream_t* s, void* b, uint64_t n) {
	mem_t* m = (mem_t*)s->ctx;
	if (m->fail_at >= 0 && m->pos >= m->fail_at) return -1;
	int64_t left = m->len - m->pos;
	if (left <= 0) return 0;
	if ((int64_t)n > left) n = (uint64_t)left;
	if (m->chunk && (int64_t)n > m->chunk) n = (uint64_t)m->chunk;
	memcpy(b, m->buf + m->pos, (size_t)n);
	m->pos += (int64_t)n;
	return (int64_t)n;
}

static void run_blk(const clap_plugin_t* pl, const float* iL, const float* iR, float* oL, float* oR, uint32_t n) {
	float* ip[2] = {(float*)iL, (float*)iR};
	float* op[2] = {oL, oR};
	clap_audio_buffer_t ib = {ip, NULL, 2, 0, 0};
	clap_audio_buffer_t ob = {op, NULL, 2, 0, 0};
	clap_process_t pr;
	memset(&pr, 0, sizeof(pr));
	pr.frames_count = n;
	pr.audio_inputs = &ib; pr.audio_inputs_count = 1;
	pr.audio_outputs = &ob; pr.audio_outputs_count = 1;
	pr.in_events = &kInEvents; pr.out_events = &kOutEvents;
	assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
	g_nev = 0;
}

static unsigned long long g_rng = 0x51A7BEEF12345679ull;
static uint32_t rnd(void) { g_rng ^= g_rng << 13; g_rng ^= g_rng >> 7; g_rng ^= g_rng << 17; return (uint32_t)(g_rng >> 11); }
static float frand(void) { return (float)(rnd() & 0xFFFFFFu) / 16777216.0f; }
static float wild(void) {
	switch (rnd() % 8) {
	case 0: return NAN;
	case 1: return INFINITY;
	case 2: return -INFINITY;
	case 3: return 1e30f;
	case 4: return -1e30f;
	case 5: return 1e-40f;
	default: return frand() * 4.0f - 2.0f;
	}
}

static void run_fuzz(const clap_plugin_factory_t* fac) {
	printf("fuzzing HypnoShimmer CLAP...\n");
	static const double rates[] = {44100, 48000, 96000, 192000, 0, -1, NAN, INFINITY, 1e9};
	static const uint32_t blocks[] = {0, 1, 15, 32, 64, 127, 256, 513, 1024};

	for (size_t ri = 0; ri < sizeof(rates) / sizeof(rates[0]); ++ri) {
		const clap_plugin_t* pl = fac->create_plugin(fac, &kHost, s_desc.id);
		CHECK(pl && pl->init(pl), "fuzz create/init failed");
		if (!pl) continue;
		const clap_plugin_params_t* pp = (const clap_plugin_params_t*)pl->get_extension(pl, CLAP_EXT_PARAMS);
		const clap_plugin_state_t* st = (const clap_plugin_state_t*)pl->get_extension(pl, CLAP_EXT_STATE);

		if (ri == 0 && st) {
			mem_t good = {0}; good.fail_at = -1;
			clap_ostream_t os = {&good, m_write};
			CHECK(st->save(pl, &os), "fuzz save failed");
			for (int it = 0; it < 300; ++it) {
				mem_t m = {0}; m.fail_at = -1;
				int kind = it % 5;
				if (kind == 0) {
					m.len = (int64_t)(rnd() % 128);
					m.buf = (uint8_t*)malloc((size_t)m.len + 1);
					for (int64_t k = 0; k < m.len; ++k) m.buf[k] = (uint8_t)rnd();
				} else if (kind == 1) {
					m.len = good.len ? (int64_t)(rnd() % (uint32_t)good.len) : 0;
					m.buf = (uint8_t*)malloc((size_t)m.len + 1);
					if (m.len) memcpy(m.buf, good.buf, (size_t)m.len);
				} else if (kind == 2) {
					m.len = good.len; m.buf = (uint8_t*)malloc((size_t)m.len + 1);
					memcpy(m.buf, good.buf, (size_t)m.len);
					for (int f = 0; f < 4 && m.len; ++f) m.buf[rnd() % (uint32_t)m.len] ^= (uint8_t)(1u << (rnd() % 8));
				} else if (kind == 3) {
					m.len = good.len; m.buf = (uint8_t*)malloc((size_t)m.len + 1);
					memcpy(m.buf, good.buf, (size_t)m.len);
					if (m.len >= 16) { uint32_t nb = 0x7FC00000u; memcpy(m.buf + 12, &nb, 4); }
				} else {
					m.len = good.len; m.buf = (uint8_t*)malloc((size_t)m.len + 1);
					memcpy(m.buf, good.buf, (size_t)m.len);
					m.chunk = 1 + (int)(rnd() % 3);
					if (m.len) m.fail_at = (int)(rnd() % (uint32_t)m.len);
				}
				clap_istream_t is = {&m, m_read};
				(void)st->load(pl, &is);
				free(m.buf);
				for (uint32_t k = 0; k < HXSH_NUM_PARAMS; ++k) {
					double v = NAN;
					CHECK(pp->get_value(pl, k, &v) && isfinite(v) && v >= hxsh_param_table[k].min - 1e-5 && v <= hxsh_param_table[k].max + 1e-5,
					      "corrupt state left param %u out of range: %g", k, v);
				}
			}
			free(good.buf);
		}

		if (!pl->activate(pl, rates[ri], 1, 1024)) {
			pl->destroy(pl);
			continue;
		}
		pl->start_processing(pl);

		float iL[1024], iR[1024], oL[1024], oR[1024];
		for (int it = 0; it < 40; ++it) {
			uint32_t n = blocks[rnd() % (sizeof(blocks) / sizeof(blocks[0]))];
			int dirty = (it % 4 == 0);
			for (uint32_t i = 0; i < n; ++i) {
				iL[i] = dirty && (i % 17 == 0) ? wild() : 0.4f * sinf((float)i * 0.1f);
				iR[i] = dirty && (i % 19 == 0) ? wild() : 0.4f * cosf((float)i * 0.1f);
				oL[i] = oR[i] = 12345.0f;
			}
			g_nev = 0;
			for (int k = 0; k < 6; ++k) {
				push_param(n ? rnd() % (n + 4) : 0, rnd() % (HXSH_NUM_PARAMS + 4), (double)wild() * 100.0);
			}
			run_blk(pl, iL, iR, oL, oR, n);
			for (uint32_t i = 0; i < n; ++i) {
				if (!dirty) {
					CHECK(isfinite(oL[i]) && isfinite(oR[i]), "fuzz non-finite sample on clean input");
				}
				CHECK(oL[i] != 12345.0f && oR[i] != 12345.0f, "fuzz unwritten output");
			}
		}

		for (int blk = 0; blk < 20; ++blk) {
			for (uint32_t i = 0; i < 512; ++i) { iL[i] = 0.25f * sinf((float)i * 0.05f); iR[i] = iL[i]; }
			run_blk(pl, iL, iR, oL, oR, 512);
			for (uint32_t i = 0; i < 512; ++i) {
				CHECK(isfinite(oL[i]) && isfinite(oR[i]), "state poisoned after NaN input");
				if (blk >= 10) CHECK(fabsf(oL[i]) < 64.0f && fabsf(oR[i]) < 64.0f, "runaway after fuzz");
			}
		}

		pl->stop_processing(pl);
		pl->deactivate(pl);
		pl->destroy(pl);
	}
}

int main(void) {
	assert(clap_entry.init("/tmp/HypnoShimmer.clap"));
	const clap_plugin_factory_t* fac = (const clap_plugin_factory_t*)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
	assert(fac != NULL);

	const clap_plugin_t* pl = fac->create_plugin(fac, &kHost, s_desc.id);
	assert(pl && pl->init(pl));
	hxsh_plug* h = (hxsh_plug*)pl->plugin_data;
	assert(pl->activate(pl, 48000.0, 32, 512));
	pl->start_processing(pl);

	printf("1. Dry/Wet 0%% bit-exact bypass\n");
	{
		float iL[512], iR[512], oL[512], oR[512];
		pl->reset(pl);
		g_nev = 0;
		push_param(0, HXSH_P_MIX, 0.0);
		for (int i = 0; i < 512; ++i) {
			iL[i] = 0.5f * sinf((float)i * 0.08f);
			iR[i] = -0.3f * cosf((float)i * 0.05f);
		}
		run_blk(pl, iL, iR, oL, oR, 512);
		CHECK(memcmp(iL, oL, sizeof(iL)) == 0 && memcmp(iR, oR, sizeof(iR)) == 0, "0%% mix not bit-exact");
	}

	printf("1b. A broken input sample stays out of the dry part too\n");
	{
		float iL[512], iR[512], oL[512], oR[512];
		pl->reset(pl);
		g_nev = 0;
		push_param(0, HXSH_P_MIX, 35.0);
		for (int i = 0; i < 512; ++i) { iL[i] = i % 50 == 7 ? NAN : 0.25f; iR[i] = i % 60 == 9 ? INFINITY : 0.25f; }
		run_blk(pl, iL, iR, oL, oR, 512);
		int bad = 0;
		for (int i = 0; i < 512; ++i) bad += !isfinite(oL[i]) || !isfinite(oR[i]);
		CHECK(bad == 0, "%d samples not finite", bad);
	}

	printf("2. Spectral Shimmer octave-up sparkle & reverb tail\n");
	{
		float iL[512], iR[512], oL[512], oR[512];
		double hi_off = 0.0, hi_on = 0.0;
		for (int mode = 0; mode < 2; ++mode) {
			pl->reset(pl);
			g_nev = 0;
			push_param(0, HXSH_P_MIX, 100.0);
			push_param(0, HXSH_P_DECAY, 3.0);
			push_param(0, HXSH_P_SHIMMER, mode == 0 ? 0.0 : 90.0);
			push_param(0, HXSH_P_DAMPING, 14000.0);
			push_param(0, HXSH_P_HIGH_CUT, 18000.0);
			for (int blk = 0; blk < 40; ++blk) {
				for (int i = 0; i < 512; ++i) {
					float s = (blk < 8) ? 0.5f * sinf((float)(2.0 * M_PI * 440.0 * (double)(blk * 512 + i) / 48000.0)) : 0.0f;
					iL[i] = iR[i] = s;
				}
				run_blk(pl, iL, iR, oL, oR, 512);
				if (blk >= 12) {
					/* Measure high-frequency spectral difference proxy (second difference) */
					for (int i = 2; i < 512; ++i) {
						double d2 = (double)oL[i] - 2.0 * (double)oL[i - 1] + (double)oL[i - 2];
						if (mode == 0) hi_off += d2 * d2;
						else           hi_on  += d2 * d2;
					}
				}
			}
		}
		CHECK(hi_on > hi_off * 1.5, "shimmer did not add octave-up HF sparkle (off=%g on=%g)", hi_off, hi_on);
	}

	printf("3. Lossless Freeze holds reverb energy\n");
	{
		float iL[512], iR[512], oL[512], oR[512];
		pl->reset(pl);
		g_nev = 0;
		push_param(0, HXSH_P_MIX, 100.0);
		push_param(0, HXSH_P_SHIMMER, 0.0);
		push_param(0, HXSH_P_FREEZE, 0.0);
		for (int i = 0; i < 512; ++i) iL[i] = iR[i] = 0.4f * sinf((float)i * 0.12f);
		for (int blk = 0; blk < 10; ++blk) run_blk(pl, iL, iR, oL, oR, 512);

		g_nev = 0; push_param(0, HXSH_P_FREEZE, 1.0);
		memset(iL, 0, sizeof(iL)); memset(iR, 0, sizeof(iR));
		double e1 = 0.0, e2 = 0.0;
		for (int blk = 0; blk < 140; ++blk) {
			run_blk(pl, iL, iR, oL, oR, 512);
			if (blk >= 50 && blk < 66) {
				for (int i = 0; i < 512; ++i) e1 += (double)oL[i] * oL[i] + (double)oR[i] * oR[i];
			}
			if (blk >= 124 && blk < 140) {
				for (int i = 0; i < 512; ++i) e2 += (double)oL[i] * oL[i] + (double)oR[i] * oR[i];
			}
		}
		CHECK(e1 > 1e-2 && e2 > e1 * 0.85 && e2 < e1 * 1.15, "freeze energy drifted (e1=%g e2=%g)", e1, e2);
	}

	printf("4. CLAP_EXT_TAIL, param text round-trip & seqlock state\n");
	{
		const clap_plugin_tail_t* tl = (const clap_plugin_tail_t*)pl->get_extension(pl, CLAP_EXT_TAIL);
		CHECK(tl != NULL, "missing CLAP_EXT_TAIL");
		g_nev = 0;
		push_param(0, HXSH_P_FREEZE, 0.0);
		push_param(0, HXSH_P_DECAY, 5.0);
		push_param(0, HXSH_P_MIX, 50.0);
		float z[64] = {0}, oL[64], oR[64];
		run_blk(pl, z, z, oL, oR, 64);
		uint32_t t_val = tl->get(pl);
		CHECK(t_val > 48000u * 4u, "tail too short: %u", t_val);

		const clap_plugin_params_t* pp = (const clap_plugin_params_t*)pl->get_extension(pl, CLAP_EXT_PARAMS);
		for (uint32_t i = 0; i < HXSH_NUM_PARAMS; ++i) {
			char buf[64]; double back = 0.0;
			CHECK(pp->value_to_text(pl, i, hxsh_param_table[i].def, buf, sizeof(buf)), "v2t %u failed", i);
			CHECK(pp->text_to_value(pl, i, buf, &back), "t2v '%s' failed", buf);
		}

		mem_t m = {0}; m.fail_at = -1;
		clap_ostream_t os = {&m, m_write};
		clap_istream_t is = {&m, m_read};
		CHECK(s_ext_state.save(pl, &os), "save failed");
		g_nev = 0; push_param(0, HXSH_P_DECAY, 1.0);
		run_blk(pl, z, z, oL, oR, 64);
		m.pos = 0;
		CHECK(s_ext_state.load(pl, &is), "load failed");
		CHECK(h->dsp->p[HXSH_P_DECAY] == 1.0f, "active load mutated dsp directly");
		run_blk(pl, z, z, oL, oR, 64);
		CHECK(fabsf(h->dsp->p[HXSH_P_DECAY] - 5.0f) < 1e-4f, "loaded Decay not applied");
		free(m.buf);
	}

	pl->stop_processing(pl);
	pl->deactivate(pl);
	pl->destroy(pl);

	run_fuzz(fac);
	clap_entry.deinit();

	printf("HypnoShimmer: %d checks, %d failed\n", g_checks, g_fails);
	return g_fails ? 1 : 0;
}
