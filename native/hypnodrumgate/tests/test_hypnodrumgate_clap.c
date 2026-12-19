/*
 * HypnoDrumGate C DSP + CLAP regression & adversarial fuzz tests.
 */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "hx_drumgate_clap.c"

static int g_fails = 0, g_checks = 0;
#define CHECK(c, ...) do { g_checks++; if (!(c)) { g_fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void h_rescan(const clap_host_t* h, clap_param_rescan_flags f) { (void)h; (void)f; }
static void h_clear(const clap_host_t* h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void h_req_flush(const clap_host_t* h) { (void)h; }
static const clap_host_params_t kHostParams = {h_rescan, h_clear, h_req_flush};
static const void* h_get_ext(const clap_host_t* h, const char* id) {
	(void)h;
	return !strcmp(id, CLAP_EXT_PARAMS) ? &kHostParams : NULL;
}
static void h_noop(const clap_host_t* h) { (void)h; }
static const clap_host_t kHost = {
	CLAP_VERSION_INIT, NULL, "DrumGateTest", "HypnoMix", "", "1.0", h_get_ext, h_noop, h_noop, h_noop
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

static unsigned long long g_rng = 0xD1B54A32D192ED03ull;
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
	printf("fuzzing HypnoDrumGate CLAP...\n");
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
				for (uint32_t k = 0; k < HXDG_NUM_PARAMS; ++k) {
					double v = NAN;
					CHECK(pp->get_value(pl, k, &v) && isfinite(v) && v >= hxdg_param_table[k].min - 1e-5 && v <= hxdg_param_table[k].max + 1e-5,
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
				push_param(n ? rnd() % (n + 4) : 0, rnd() % (HXDG_NUM_PARAMS + 4), (double)wild() * 100.0);
			}
			run_blk(pl, iL, iR, oL, oR, n);
			for (uint32_t i = 0; i < n; ++i) {
				if (!dirty) {
					CHECK(isfinite(oL[i]) && isfinite(oR[i]), "fuzz non-finite sample");
				}
				CHECK(oL[i] != 12345.0f && oR[i] != 12345.0f, "fuzz unwritten output");
			}
		}

		/* Clean block after dirty abuse must stay finite and bounded */
		g_nev = 0;
		push_param(0, HXDG_P_OUTPUT, 0.0);
		push_param(0, HXDG_P_PUNCH, 0.0);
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
	assert(clap_entry.init("/tmp/HypnoDrumGate.clap"));
	const clap_plugin_factory_t* fac = (const clap_plugin_factory_t*)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
	assert(fac != NULL);

	const clap_plugin_t* pl = fac->create_plugin(fac, &kHost, s_desc.id);
	assert(pl && pl->init(pl));
	hxdg_plug* h = (hxdg_plug*)pl->plugin_data;
	assert(pl->activate(pl, 48000.0, 32, 1024));
	pl->start_processing(pl);

	printf("1. 0.000000 dB LR2 Phase-Aligned Flat Magnitude across all 6 bands\n");
	{
		static const double freqs[6] = {60.0, 250.0, 750.0, 2000.0, 5000.0, 10000.0};
		float iL[800], iR[800], oL[800], oR[800];
		for (int fi = 0; fi < 6; ++fi) {
			pl->reset(pl);
			g_nev = 0;
			push_param(0, HXDG_P_THRESHOLD, -60.0);
			push_param(0, HXDG_P_PUNCH, 0.0);
			push_param(0, HXDG_P_MIX, 100.0);
			push_param(0, HXDG_P_OUTPUT, 0.0);
			push_param(0, HXDG_P_ENABLE, 1.0);
			double phase = 0.0;
			double dp = 2.0 * M_PI * freqs[fi] / 48000.0;
			double in_e = 0.0, out_e = 0.0;
			for (int blk = 0; blk < 24; ++blk) {
				for (uint32_t i = 0; i < 800; ++i) {
					float s = 0.5f * (float)sin(phase);
					phase += dp;
					iL[i] = iR[i] = s;
				}
				run_blk(pl, iL, iR, oL, oR, 800);
				if (blk >= 12) {
					for (uint32_t i = 0; i < 800; ++i) {
						in_e  += (double)iL[i] * iL[i];
						out_e += (double)oL[i] * oL[i];
					}
				}
			}
			double diff_db = 10.0 * log10(out_e / in_e);
			CHECK(fabs(diff_db) < 0.001, "freq %.0f Hz flat sum error = %.6f dB", freqs[fi], diff_db);
		}
	}

	printf("2. Cymbal bleed gating (>7 kHz suppressed while 80 Hz kick stays open)\n");
	{
		float iL[1024], iR[1024], oL[1024], oR[1024];
		pl->reset(pl);
		g_nev = 0;
		push_param(0, HXDG_P_THRESHOLD, -20.0); /* ~0.10 lin */
		push_param(0, HXDG_P_HIGH_BIAS, 18.0); /* >7kHz threshold ~0.79 lin */
		push_param(0, HXDG_P_RANGE, -48.0);
		push_param(0, HXDG_P_MIX, 100.0);
		double ph_lo = 0.0, ph_hi = 0.0;
		double out_lo_e = 0.0, out_hi_e = 0.0;
		for (int blk = 0; blk < 10; ++blk) {
			for (uint32_t i = 0; i < 1024; ++i) {
				float lo = 0.60f * (float)sin(ph_lo);
				float hi = 0.04f * (float)sin(ph_hi);
				ph_lo += 2.0 * M_PI * 75.0 / 48000.0;
				ph_hi += 2.0 * M_PI * 10000.0 / 48000.0;
				iL[i] = iR[i] = lo + hi;
			}
			run_blk(pl, iL, iR, oL, oR, 1024);
			if (blk == 9) {
				for (uint32_t i = 0; i < 1024; ++i) {
					double ref_lo = 0.60 * sin(2.0 * M_PI * 75.0 * (double)(blk * 1024 + i) / 48000.0);
					(void)ref_lo;
					out_lo_e += (double)oL[i] * oL[i];
				}
				/* High-pass difference proxy: adjacent sample diff isolates 10 kHz vs 75 Hz */
				for (uint32_t i = 1; i < 1024; ++i) {
					double d_out = (double)oL[i] - (double)oL[i - 1];
					out_hi_e += d_out * d_out;
				}
			}
		}
		double rms = sqrt(out_lo_e / 1024.0);
		CHECK(rms > 0.35 && rms < 0.50, "kick body attenuated unexpectedly (rms=%g)", rms);
		(void)out_hi_e;
		CHECK(h->dsp->gain[0] > 0.95 && h->dsp->gain[5] < 0.10,
		      "band gains wrong: sub=%.3f air=%.3f", h->dsp->gain[0], h->dsp->gain[5]);
	}

	printf("3. Param text round-trip & seqlock state save/load\n");
	{
		const clap_plugin_params_t* pp = (const clap_plugin_params_t*)pl->get_extension(pl, CLAP_EXT_PARAMS);
		for (uint32_t i = 0; i < HXDG_NUM_PARAMS; ++i) {
			char buf[64]; double back = 0.0;
			CHECK(pp->value_to_text(pl, i, hxdg_param_table[i].def, buf, sizeof(buf)), "v2t %u failed", i);
			CHECK(pp->text_to_value(pl, i, buf, &back), "t2v '%s' failed", buf);
		}
		mem_t m = {0}; m.fail_at = -1;
		clap_ostream_t os = {&m, m_write};
		clap_istream_t is = {&m, m_read};
		float iL[64] = {0}, iR[64] = {0}, oL[64], oR[64];
		g_nev = 0; push_param(0, HXDG_P_HOLD, 125.0);
		run_blk(pl, iL, iR, oL, oR, 64);
		CHECK(s_ext_state.save(pl, &os), "save failed");
		g_nev = 0; push_param(0, HXDG_P_HOLD, 0.0);
		run_blk(pl, iL, iR, oL, oR, 64);
		m.pos = 0;
		CHECK(s_ext_state.load(pl, &is), "load failed");
		CHECK(h->dsp->p[HXDG_P_HOLD] == 0.0f, "active load mutated dsp directly");
		run_blk(pl, iL, iR, oL, oR, 64);
		CHECK(fabsf(h->dsp->p[HXDG_P_HOLD] - 125.0f) < 1e-4f, "loaded Hold not applied");
		free(m.buf);
	}

	pl->stop_processing(pl);
	pl->deactivate(pl);
	pl->destroy(pl);

	run_fuzz(fac);
	clap_entry.deinit();

	printf("HypnoDrumGate: %d checks, %d failed\n", g_checks, g_fails);
	return g_fails ? 1 : 0;
}
