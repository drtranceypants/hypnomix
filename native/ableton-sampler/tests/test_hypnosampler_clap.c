/*
 * HypnoSampler C DSP + CLAP regression & adversarial fuzz tests.
 */
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#ifndef _USE_MATH_DEFINES
#define _USE_MATH_DEFINES
#endif

#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef _WIN32
#  include <direct.h>
#  define mkdir(p, m) _mkdir(p)
#  define rmdir _rmdir
#  define unlink _unlink
#else
#  include <unistd.h>
#endif

#include "hx_sampler_clap.c"

static int g_fails = 0, g_checks = 0;
#define CHECK(c, ...) do { g_checks++; if (!(c)) { g_fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* ---- Mock CLAP Host ---- */
static int g_rescans = 0, g_tail_changed = 0;
static void h_rescan(const clap_host_t* h, clap_param_rescan_flags f) { (void)h; (void)f; g_rescans++; }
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
	CLAP_VERSION_INIT, NULL, "SamplerTest", "HypnoMix", "", "1.0", h_get_ext, h_noop, h_noop, h_noop
};

/* ---- Events & Streams ---- */
#define MAXEV 256
typedef union {
	clap_event_header_t h;
	clap_event_param_value_t pv;
	clap_event_note_t n;
	clap_event_midi_t m;
	clap_event_note_expression_t ne;
} ev_u;

static ev_u g_evs[MAXEV];
static uint32_t g_nev = 0;
static uint32_t ev_size(const clap_input_events_t* l) { (void)l; return g_nev; }
static const clap_event_header_t* ev_get(const clap_input_events_t* l, uint32_t i) {
	(void)l;
	return i < g_nev ? &g_evs[i].h : NULL;
}
static const clap_input_events_t kInEvents = {NULL, ev_size, ev_get};
static bool out_push(const clap_output_events_t* l, const clap_event_header_t* e) { (void)l; (void)e; return true; }
static const clap_output_events_t kOutEvents = {NULL, out_push};

static void push_note_on(uint32_t t, int16_t ch, int16_t key, double vel, int32_t nid) {
	ev_u* e = &g_evs[g_nev++]; memset(e, 0, sizeof(*e));
	e->n.header.size = sizeof(clap_event_note_t); e->n.header.time = t;
	e->n.header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->n.header.type = CLAP_EVENT_NOTE_ON;
	e->n.channel = ch; e->n.key = key; e->n.velocity = vel; e->n.note_id = nid;
}
static void push_note_off(uint32_t t, int16_t ch, int16_t key, double vel, int32_t nid) {
	ev_u* e = &g_evs[g_nev++]; memset(e, 0, sizeof(*e));
	e->n.header.size = sizeof(clap_event_note_t); e->n.header.time = t;
	e->n.header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->n.header.type = CLAP_EVENT_NOTE_OFF;
	e->n.channel = ch; e->n.key = key; e->n.velocity = vel; e->n.note_id = nid;
}
static void push_note_expr(uint32_t t, int16_t ch, int16_t key, int32_t nid, clap_note_expression eid, double val) {
	ev_u* e = &g_evs[g_nev++]; memset(e, 0, sizeof(*e));
	e->ne.header.size = sizeof(clap_event_note_expression_t); e->ne.header.time = t;
	e->ne.header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->ne.header.type = CLAP_EVENT_NOTE_EXPRESSION;
	e->ne.channel = ch; e->ne.key = key; e->ne.note_id = nid;
	e->ne.expression_id = eid; e->ne.value = val;
}
static void push_param(uint32_t t, clap_id id, double val) {
	ev_u* e = &g_evs[g_nev++]; memset(e, 0, sizeof(*e));
	e->pv.header.size = sizeof(clap_event_param_value_t); e->pv.header.time = t;
	e->pv.header.space_id = CLAP_CORE_EVENT_SPACE_ID; e->pv.header.type = CLAP_EVENT_PARAM_VALUE;
	e->pv.param_id = id; e->pv.value = val;
	e->pv.port_index = -1; e->pv.channel = -1; e->pv.key = -1; e->pv.note_id = -1;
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

static void run_blk(const clap_plugin_t* pl, float* oL, float* oR, uint32_t n) {
	float* op[2] = {oL, oR};
	clap_audio_buffer_t ob = {op, NULL, 2, 0, 0};
	clap_process_t pr;
	memset(&pr, 0, sizeof(pr));
	pr.frames_count = n;
	pr.audio_outputs = &ob;
	pr.audio_outputs_count = 1;
	pr.in_events = &kInEvents;
	pr.out_events = &kOutEvents;
	assert(pl->process(pl, &pr) == CLAP_PROCESS_CONTINUE);
	g_nev = 0;
}

static void write_test_wav_16(const char* path, double sr, uint32_t frames, double freq_hz) {
	FILE* f = fopen(path, "wb");
	assert(f != NULL);
	uint32_t data_sz = frames * 4u;
	uint32_t riff_sz = 36u + data_sz;
	uint8_t hdr[44] = {
		'R','I','F','F', (uint8_t)(riff_sz), (uint8_t)(riff_sz >> 8), (uint8_t)(riff_sz >> 16), (uint8_t)(riff_sz >> 24),
		'W','A','V','E', 'f','m','t',' ', 16,0,0,0, 1,0, 2,0,
		(uint8_t)((uint32_t)sr), (uint8_t)((uint32_t)sr >> 8), (uint8_t)((uint32_t)sr >> 16), (uint8_t)((uint32_t)sr >> 24),
		0,0,0,0, 4,0, 16,0,
		'd','a','t','a', (uint8_t)(data_sz), (uint8_t)(data_sz >> 8), (uint8_t)(data_sz >> 16), (uint8_t)(data_sz >> 24)
	};
	uint32_t br = (uint32_t)sr * 4u;
	hdr[28] = (uint8_t)br; hdr[29] = (uint8_t)(br >> 8); hdr[30] = (uint8_t)(br >> 16); hdr[31] = (uint8_t)(br >> 24);
	fwrite(hdr, 1, 44, f);
	for (uint32_t i = 0; i < frames; ++i) {
		float v = 0.7f * sinf((float)(2.0 * M_PI * freq_hz * (double)i / sr));
		int16_t sv = (int16_t)(v * 32767.0f);
		uint8_t samp[4] = {(uint8_t)(sv & 0xFF), (uint8_t)((sv >> 8) & 0xFF),
		                   (uint8_t)(sv & 0xFF), (uint8_t)((sv >> 8) & 0xFF)};
		fwrite(samp, 1, 4, f);
	}
	fclose(f);
}

static unsigned long long g_rng = 0x9E3779B97F4A7C15ull;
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
	printf("fuzzing HypnoSampler CLAP...\n");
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
					if (m.len >= 16) {
						uint32_t nanbits = 0x7FC00000u;
						memcpy(m.buf + 12, &nanbits, 4);
					}
				} else {
					m.len = good.len; m.buf = (uint8_t*)malloc((size_t)m.len + 1);
					memcpy(m.buf, good.buf, (size_t)m.len);
					m.chunk = 1 + (int)(rnd() % 3);
					if (m.len) m.fail_at = (int)(rnd() % (uint32_t)m.len);
				}
				clap_istream_t is = {&m, m_read};
				(void)st->load(pl, &is);
				free(m.buf);
				for (uint32_t k = 0; k < HX_SP_COUNT; ++k) {
					double v = NAN;
					CHECK(pp->get_value(pl, k, &v) && isfinite(v) && v >= kSpParams[k].min - 1e-5 && v <= kSpParams[k].max + 1e-5,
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

		float oL[1024], oR[1024];
		for (int it = 0; it < 40; ++it) {
			uint32_t n = blocks[rnd() % (sizeof(blocks) / sizeof(blocks[0]))];
			g_nev = 0;
			for (int k = 0; k < 8 && g_nev < MAXEV - 1; ++k) {
				uint32_t t = n ? rnd() % (n + 4) : 0;
				int kind = (int)(rnd() % 4);
				if (kind == 0) push_param(t, rnd() % (HX_SP_COUNT + 4), (double)wild() * 100.0);
				else if (kind == 1) push_note_on(t, (int16_t)((int)(rnd() % 30) - 4), (int16_t)((int)(rnd() % 300) - 50), (double)wild(), (int32_t)rnd());
				else if (kind == 2) push_note_off(t, (int16_t)(rnd() % 16), (int16_t)(rnd() % 128), (double)wild(), -1);
				else push_note_expr(t, 0, (int16_t)(36 + (rnd() % 64)), -1, CLAP_NOTE_EXPRESSION_TUNING, (double)wild() * 20.0);
			}
			for (uint32_t i = 0; i < n; ++i) oL[i] = oR[i] = 12345.0f;
			run_blk(pl, oL, oR, n);
			for (uint32_t i = 0; i < n; ++i) {
				CHECK(isfinite(oL[i]) && isfinite(oR[i]), "fuzz non-finite sample at rate %g", rates[ri]);
				CHECK(oL[i] != 12345.0f && oR[i] != 12345.0f, "fuzz unwritten output");
				CHECK(fabsf(oL[i]) < 64.0f && fabsf(oR[i]) < 64.0f, "fuzz runaway output");
			}
		}

		pl->stop_processing(pl);
		pl->deactivate(pl);
		pl->destroy(pl);
	}
}

int main(void) {
	assert(clap_entry.init("/tmp/HypnoSampler.clap"));
	const clap_plugin_factory_t* fac = (const clap_plugin_factory_t*)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
	assert(fac != NULL);

	const clap_plugin_t* pl = fac->create_plugin(fac, &kHost, s_desc.id);
	assert(pl && pl->init(pl));
	HxClapSampler* s = (HxClapSampler*)pl->plugin_data;

	printf("1. Built-in 64-pad kit (Notes 36..99)\n");
	CHECK(s->bank && s->bank->count == 64, "expected 64 zones, got %d", s->bank ? s->bank->count : 0);
	assert(pl->activate(pl, 48000.0, 32, 512));
	pl->start_processing(pl);

	float oL[512], oR[512];
	int silent_pads = 0;
	for (int note = 36; note <= 99; ++note) {
		pl->reset(pl);
		g_nev = 0;
		push_note_on(0, 0, (int16_t)note, 0.85, note);
		run_blk(pl, oL, oR, 512);
		double e = 0.0;
		for (int i = 0; i < 512; ++i) {
			CHECK(isfinite(oL[i]) && isfinite(oR[i]), "pad %d non-finite", note);
			e += (double)oL[i] * oL[i] + (double)oR[i] * oR[i];
		}
		if (e < 1e-6) silent_pads++;
	}
	CHECK(silent_pads == 0, "%d pads in 36..99 were silent", silent_pads);

	printf("2. Choke group behavior (Open Hat 55 choked by Closed Hat 52)\n");
	pl->reset(pl);
	g_nev = 0;
	push_param(0, HX_SP_SPACE_MIX, 0.0);
	push_param(0, HX_SP_CHOKE, 1.0);
	push_note_on(0, 0, 55, 1.0, 1001); /* open hat, choke group 2 */
	run_blk(pl, oL, oR, 512);
	int active_after_open = 0;
	for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) if (s->voices[i].active) active_after_open++;
	CHECK(active_after_open == 1, "open hat voice not active");

	g_nev = 0;
	push_note_on(0, 0, 52, 1.0, 1002); /* closed hat, choke group 2 */
	run_blk(pl, oL, oR, 512); /* 512 samples = 10.6 ms > 3 ms choke fade */
	int open_still_active = 0;
	for (int i = 0; i < HX_CORE_MAX_VOICES; ++i) {
		if (s->voices[i].active && s->voices[i].note == 55) open_still_active++;
	}
	CHECK(open_still_active == 0, "open hat was not choked by closed hat");

	printf("3. Push 3 Remote Controls & params\n");
	const clap_plugin_remote_controls_t* rc = (const clap_plugin_remote_controls_t*)pl->get_extension(pl, CLAP_EXT_REMOTE_CONTROLS);
	CHECK(rc != NULL && rc->count(pl) == 2u, "remote controls missing");
	if (rc) {
		clap_remote_controls_page_t pg;
		CHECK(rc->get(pl, 0, &pg) && pg.param_ids[0] == HX_SP_CUTOFF && pg.param_ids[7] == HX_SP_GAIN,
		      "Push 3 page 0 mapping mismatch");
	}
	const clap_plugin_params_t* pp = (const clap_plugin_params_t*)pl->get_extension(pl, CLAP_EXT_PARAMS);
	for (uint32_t i = 0; i < HX_SP_COUNT; ++i) {
		char buf[64]; double back = 0.0;
		CHECK(pp->value_to_text(pl, i, kSpParams[i].def, buf, sizeof(buf)), "value_to_text %u failed", i);
		CHECK(pp->text_to_value(pl, i, buf, &back), "text_to_value '%s' failed", buf);
	}

	printf("4. MPE Note Expression & MIDI Bend\n");
	pl->reset(pl);
	g_nev = 0;
	push_note_on(0, 1, 60, 0.9, 2001);
	push_note_expr(10, 1, 60, 2001, CLAP_NOTE_EXPRESSION_TUNING, 7.0);
	push_note_expr(10, 1, 60, 2001, CLAP_NOTE_EXPRESSION_PRESSURE, 0.75);
	push_note_expr(10, 1, 60, 2001, CLAP_NOTE_EXPRESSION_BRIGHTNESS, 0.85);
	run_blk(pl, oL, oR, 512);
	CHECK(s->voices[0].active && fabsf(s->voices[0].expr_pitch_st - 7.0f) < 1e-5f, "MPE tuning not applied");

	printf("5. External WAV + kit.json loading & state save/restore\n");
	const char* tmp_base = getenv("TMPDIR");
	if (!tmp_base || !tmp_base[0]) tmp_base = getenv("TEMP");
	if (!tmp_base || !tmp_base[0]) tmp_base = "/tmp";
	char tmp_dir[256], wav_path[384], json_path[384];
	snprintf(tmp_dir, sizeof(tmp_dir), "%s/hx_test_64pad_kit", tmp_base);
	snprintf(wav_path, sizeof(wav_path), "%s/36_kick.wav", tmp_dir);
	snprintf(json_path, sizeof(json_path), "%s/kit.json", tmp_dir);
	mkdir(tmp_dir, 0755);
	write_test_wav_16(wav_path, 48000.0, 2400, 110.0);
	FILE* jf = fopen(json_path, "wb");
	assert(jf != NULL);
	fprintf(jf, "{\"zones\": [{\"note\": 36, \"file\": \"36_kick.wav\", \"choke_group\": 1, \"gain_db\": 0.0}]}\n");
	fclose(jf);

	HxZoneBank* ext_bank = load_kit_from_path(tmp_dir);
	CHECK(ext_bank != NULL && ext_bank->count == 1 && ext_bank->zones[0].lo_key == 36, "external kit load failed");
	if (ext_bank) {
		publish_bank(s, ext_bank);
		snprintf(s->kit_path, sizeof(s->kit_path), "%s", tmp_dir);
	}
	mem_t m = {0}; m.fail_at = -1;
	clap_ostream_t os = {&m, m_write};
	clap_istream_t is = {&m, m_read};
	g_nev = 0; push_param(0, HX_SP_DRIVE, 0.42);
	run_blk(pl, oL, oR, 64);
	CHECK(s_ext_state.save(pl, &os), "state_save failed");

	g_nev = 0; push_param(0, HX_SP_DRIVE, 0.0);
	run_blk(pl, oL, oR, 64);
	CHECK(s->p[HX_SP_DRIVE] == 0.0f, "drive did not reset to 0");

	m.pos = 0;
	CHECK(s_ext_state.load(pl, &is), "state_load failed");
	CHECK(s->p[HX_SP_DRIVE] == 0.0f, "state_load mutated dsp param while active");
	double pv = 0.0;
	CHECK(pp->get_value(pl, HX_SP_DRIVE, &pv) && fabs(pv - 0.42) < 1e-5, "get_value did not reflect pending state");
	run_blk(pl, oL, oR, 64);
	CHECK(fabsf(s->p[HX_SP_DRIVE] - 0.42f) < 1e-5f, "process did not consume pending state");
	CHECK(s->bank && s->bank->count == 1, "external kit bank lost");
	free(m.buf);

	/* A kit from somebody else: absurd numbers end at the limits of the editor */
	jf = fopen(json_path, "wb");
	assert(jf != NULL);
	fprintf(jf, "{\"zones\": [{\"note\": 36, \"file\": \"36_kick.wav\", \"gain_db\": 600.0, \"tune_st\": 9000.0},"
	            " {\"note\": 37, \"file\": \"36_kick.wav\", \"gain_db\": -900.0, \"tune_cents\": -1e9}]}\n");
	fclose(jf);
	HxZoneBank* wild = load_kit_from_path(tmp_dir);
	CHECK(wild != NULL && wild->count == 2, "kit with absurd numbers did not load");
	if (wild) {
		CHECK(fabsf(wild->zones[0].gain_lin - 15.8489f) < 0.01f, "gain not limited to +24 dB: %f", wild->zones[0].gain_lin);
		CHECK(fabsf(wild->zones[1].gain_lin - 0.001f) < 1e-5f, "gain not limited to -60 dB: %f", wild->zones[1].gain_lin);
		CHECK(wild->zones[0].tune_st == 96.0f && wild->zones[1].tune_st == -96.0f, "tuning not limited");
		free_zone_bank(wild);
	}

	unlink(wav_path);
	unlink(json_path);
	rmdir(tmp_dir);

	pl->stop_processing(pl);
	pl->deactivate(pl);
	pl->destroy(pl);

	printf("6. Warm cached fallback kit instantiation (< 2 ms target)\n");
	{
		struct timespec t0, t1;
		clock_gettime(CLOCK_MONOTONIC, &t0);
		const clap_plugin_t* pl2 = fac->create_plugin(fac, &kHost, s_desc.id);
		assert(pl2 && pl2->init(pl2));
		clock_gettime(CLOCK_MONOTONIC, &t1);
		double ms = (double)(t1.tv_sec - t0.tv_sec) * 1000.0 + (double)(t1.tv_nsec - t0.tv_nsec) / 1e6;
		printf("   warm init elapsed: %.3f ms\n", ms);
		CHECK(ms < 15.0, "warm instantiation too slow: %.3f ms", ms);
		pl2->destroy(pl2);
	}

	run_fuzz(fac);
	clap_entry.deinit();

	printf("HypnoSampler: %d checks, %d failed\n", g_checks, g_fails);
	return g_fails ? 1 : 0;
}
