/*
 * HypnoBoard — DSP unit tests (LOCKED; see native/README.md).
 *
 * Covers every pedal model x every back-end engine (and every quality mode for the safety sweep):
 *   - registry integrity (ids, names, knob/engine counts, presets per pedal)
 *   - non-silent, audibly-processed wet output; stereo integrity
 *   - finite output under extreme parameter sweeps and +-10.0 input spikes, tested at the RAW
 *     pedal level (before the board's NaN guard can hide a fault) and through the board
 *   - denormal safety (no subnormal output after signal -> silence / tiny input)
 *   - parameter smoothing (no zipper/click on instant Mix jumps, for every pedal)
 *   - board + per-pedal preset loading
 *   - pedal add / remove / reorder, bypass, Bypass All, solo, parallel flow, looper
 *   - sample-rate coverage (44.1k .. 192k), NaN/Inf parameter rejection
 *   - Iteration 3: all 11 Pickup voicings (0 Direct bit-exact; 1..10 finite, distinct, level-sane; click-free
 *     5 ms mid-stream switch with a hard-switch teeth check), every Amp block x voice x 7 Speaker Cabinets
 *     (mic'd cabs roll off HF > 8 kHz vs Cab Bypass; Mic Blend 0 vs +1 audibly changes the top end), and a
 *     headroom check on every factory board preset at nominal DI and +12 dB hot pickup input
 *   - Iteration 4: loaded assets through hb_board_load_asset / hb_board_collect_assets, using files generated at
 *     run time in /tmp/hb_test_<pid>_*.{nam,wav} (synthetic WaveNet + Linear .nam, 24-bit stereo .wav IRs at 48 and
 *     44.1 kHz): non-silent, finite, distinct from the built-in engine/cab and from bypass; slot bypass and
 *     Cab Bypass bit-exact; block-size invariance with assets loaded; mid-stream load; IR re-prepared on a rate
 *     change; malformed/missing files fail with a message and leave the slot + audio untouched (bit-exact);
 *     Missing-file project reload; unload/reload/double publish/collect and a 60-cycle load stress
 *   - Iteration 5: tuner mute (5 ms click-free ramp to exact 0.0f silence off the control grid, hard-cut teeth check,
 *     YIN still reads a 110 Hz tone as A2 within +-2 cents while muted, click-free unmute that ends bit-exact),
 *     clearFile (.nam then IR cleared mid-stream: ok, names/paths cleared, assets freed, .nam (Iteration 6) and IR crossfades click-free,
 *     lands on a never-loaded board), and every factory board preset peaks <= 1.20 at nominal DI
 *   - Iteration 7: hb_board_set_expression. 0.1 vs 0.9 measurably changes cry_wah engine 1 (Classic Vocal),
 *     pitch_wham, rotary_cab and slow_gear; the glide is click-free (1.25x rule) and finite; -1.0 hands the mapped
 *     knob back to the front-panel value. Block sizes 1/17/512 vs 64 stay under -90 dB with expression held on.
 *
 * Build/run (repo root):
 *   cc -O3 -Wall -Wextra -Werror -std=c11 -I native/hypnoboard/src -I native/hypnoboard/tests \
 *      native/hypnoboard/tests/test_hb_dsp.c -o /tmp/hboard_dsp -lm && /tmp/hboard_dsp
 *
 * Never loosen a limit or swap a test signal to make a change pass: fix the DSP, or ask Nicholas.
 */
#include "hb_board_core.h"
#include "hb_test_util.h"
#include "hb_tuner.h"
#include <unistd.h> /* getpid: PID-isolated /tmp/hb_test_<pid>_* asset paths */

#define SR 48000.0f
#define SEC(x) ((int)((x) * SR))

/* Limits (locked) */
#define LIM_NONSILENT_DB   (-60.0f) /* wet output rms must exceed this (dBFS) on the guitar DI   */
#define LIM_PROCESSED_DB   (-40.0f) /* residual(out - dry) rel. dry must exceed: pedal audibly acts */
#define LIM_STEREO_BAL_DB  (12.0f)  /* |rms L - rms R| on a mono-compatible input                 */
#define LIM_PEAK_DEFAULT   (4.0f)   /* +12 dBFS ceiling at default knobs for a -6 dBFS DI         */
#define LIM_PEAK_EXTREME   (1000.0f)/* raw pedal at unity staging: no runaway under extremes + 10.0 spikes */
/* Board torture adds +24 dB input, +12 dB trim, +12 dB master on 10.0 spikes: clean linear max = 10*15.85*3.98*3.98
 * = 2512. Anything above 4x that means unbounded growth (self-oscillation without saturation). */
#define LIM_PEAK_BOARD_EXTREME (4.0f * 10.0f * 15.849f * 3.981f * 3.981f)
#define LIM_CLICK_RATIO    (1.25f)  /* transition max step <= 1.25 x max(steady-before, after) + 0.01 */

static float *A(int n) { float *p = (float *)calloc((size_t)n, sizeof(float)); if (!p) { fprintf(stderr, "oom\n"); exit(2); } return p; }

static void run_board(hb_board *b, const float *il, const float *ir, float *ol, float *orr, int n, int bs) {
  for (int o = 0; o < n; o += bs) {
    int c = (o + bs <= n) ? bs : n - o;
    hb_board_process(b, il + o, ir + o, ol + o, orr + o, (uint32_t)c);
  }
}

static hb_board *single_pedal_board(int pedal, int engine, int quality) {
  hb_board *b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, pedal);
  hb_board_set_engine(b, 0, engine);
  hb_board_set_quality(b, quality);
  hb_board_settle(b);
  return b;
}

/* ------------------------------------------------------------------ */
static void test_registry(void) {
  printf("\n[registry]\n");
  int np = hb_pedal_count();
  hbt_check(np >= 16, "pedal count %d >= 16", np);
  hbt_check(hb_pedal_get(0) == NULL, "index 0 = empty slot (NULL def)");
  int bad = 0;
  for (int i = 1; i <= np; i++) {
    const hb_pedal_def *d = hb_pedal_get(i);
    if (!d || !d->id || !d->name || !d->homage || !d->category || !d->need || !d->init || !d->process) { printf("    pedal %d incomplete def\n", i); bad++; continue; }
    if (d->nknobs < 3 || d->nknobs > HB_NUM_KNOBS) { printf("    %s nknobs=%d\n", d->id, d->nknobs); bad++; }
    if (d->nengines < 3 || d->nengines > HB_MAX_ENGINES) { printf("    %s nengines=%d\n", d->id, d->nengines); bad++; }
    for (int k = 0; k < d->nknobs; k++) if (!d->knob_names[k] || !d->knob_names[k][0] || d->knob_def[k] < 0.0f || d->knob_def[k] > 1.0f) { printf("    %s knob %d bad\n", d->id, k); bad++; }
    for (int e = 0; e < d->nengines; e++) if (!d->engine_names[e] || !d->engine_names[e][0]) { printf("    %s engine %d unnamed\n", d->id, e); bad++; }
    if (hb_pedal_find(d->id) != i) { printf("    find(%s) != %d\n", d->id, i); bad++; }
    for (int j = 1; j < i; j++) if (strcmp(hb_pedal_get(j)->id, d->id) == 0) { printf("    duplicate id %s\n", d->id); bad++; }
    if (hb_pedal_preset_count(i) < 3) { printf("    %s has %d pedal presets (<3)\n", d->id, hb_pedal_preset_count(i)); bad++; }
    if (d->need(SR) == 0 || d->need(192000.0f) < d->need(SR)) { printf("    %s need() bad\n", d->id); bad++; }
  }
  hbt_check(bad == 0, "all %d pedal defs complete: 3-5 knobs, 3-5 named engines, unique ids, >=3 presets (%d issues)", np, bad);
  hbt_check(hb_pedal_find("no_such_pedal") <= 0, "hb_pedal_find(unknown) rejects");
  hbt_check(hb_board_preset_count() >= 12, "board presets %d >= 12", hb_board_preset_count());
  int dup = 0;
  for (int i = 0; i < hb_board_preset_count(); i++) {
    if (!hb_board_presets[i].name || !hb_board_presets[i].name[0] || !hb_board_presets[i].category) dup++;
    for (int j = 0; j < i; j++) if (strcmp(hb_board_presets[i].name, hb_board_presets[j].name) == 0) dup++;
  }
  hbt_check(dup == 0, "board preset names non-empty & unique (%d issues)", dup);
}

/* ------------------------------------------------------------------ */
/* Every pedal x engine at default knobs, through the board (Live mode). */
static void test_wet_output(void) {
  printf("\n[wet output: every pedal x engine, Live mode, default knobs]\n");
  const int N = SEC(1.5);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  hbt_gen_guitar(il, ir, N, SR);
  memcpy(ir, il, (size_t)N * sizeof(float)); /* mono-compatible DI for the balance check */
  float dry_rms = hbt_rms(il, N);
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    for (int e = 0; e < d->nengines; e++) {
      hb_board *b = single_pedal_board(p, e, 0);
      if (p == HB_PEDAL_DL4000 && e == 4) { /* looper: record 0.5 s then play so the wet path is exercised */
        hb_board_loop_cmd(b, 0, HB_LCMD_REC);
        run_board(b, il, ir, ol, orr, SEC(0.5), 64);
        hb_board_loop_cmd(b, 0, HB_LCMD_PLAY);
        run_board(b, il + SEC(0.5), ir + SEC(0.5), ol + SEC(0.5), orr + SEC(0.5), N - SEC(0.5), 64);
      } else {
        run_board(b, il, ir, ol, orr, N, 64);
      }
      int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
      float rl = hbt_rms(ol, N), rr = hbt_rms(orr, N);
      float res = hbt_residual_db(il, ol, N) > hbt_residual_db(ir, orr, N) ? hbt_residual_db(il, ol, N) : hbt_residual_db(ir, orr, N);
      float pk = hbt_peak(ol, N) > hbt_peak(orr, N) ? hbt_peak(ol, N) : hbt_peak(orr, N);
      float bal = fabsf(hbt_db(rl) - hbt_db(rr));
      int ok = fin && hbt_db(rl) > LIM_NONSILENT_DB && hbt_db(rr) > LIM_NONSILENT_DB && res > LIM_PROCESSED_DB
            && bal < LIM_STEREO_BAL_DB && pk < LIM_PEAK_DEFAULT;
      hbt_check(ok, "%-15s e%d %-16s rms L/R %.1f/%.1f dBFS (dry %.1f) wet-vs-dry %.1f dB, bal %.1f dB, peak %.2f%s",
                d->id, e, d->engine_names[e], hbt_db(rl), hbt_db(rr), hbt_db(dry_rms), res, bal, pk, fin ? "" : " NON-FINITE");
      hb_board_free(b);
    }
  }
  free(il); free(ir); free(ol); free(orr);
}

/* ------------------------------------------------------------------ */
/* Raw pedal level (no board guard): extreme sweeps + 10.0 spikes, every engine, OS 1/2/4. */
static void make_torture(float *l, float *r, int n) {
  hbt_gen_guitar(l, r, n, SR);
  hbt_rng = 0xBADC0DEu;
  for (int i = 0; i < n; i++) {
    if (i % 997 == 0) { l[i] = 10.0f; r[i] = -10.0f; }
    if (i % 1499 == 0) { l[i] = -10.0f; r[i] = 10.0f; }
    if (i > n / 3 && i < n / 3 + 4800) { l[i] = (i / 24) % 2 ? 1.0f : -1.0f; r[i] = l[i]; } /* full-scale square */
    if (i > n / 2 && i < n / 2 + 4800) { l[i] = 0.9f; r[i] = -0.9f; }                       /* DC step      */
    if (i > 2 * n / 3 && i < 2 * n / 3 + 4800) { l[i] = 2.0f * hbt_noise(); r[i] = 2.0f * hbt_noise(); }
  }
}

static int raw_pedal_run(const hb_pedal_def *d, void *mem, size_t bytes, hb_pctx *c, const float *il, const float *ir,
                         int n, float *peak, int *denorm, int sweep) {
  d->init(mem, bytes, c->sr);
  float bl[HB_SUBBLOCK], br[HB_SUBBLOCK];
  int fin = 1; float pk = 0.0f; int dn = 0;
  int chunk_i = 0;
  c->dirty = 1;
  for (int o = 0; o < n; o += HB_SUBBLOCK, chunk_i++) {
    int m = (o + HB_SUBBLOCK <= n) ? HB_SUBBLOCK : n - o;
    if (sweep && (chunk_i % 50) == 0) { /* step knobs through 0, 1 and pseudo-random positions */
      int ph = (chunk_i / 50) % 4;
      for (int k = 0; k < HB_NUM_KNOBS; k++) c->k[k] = ph == 0 ? 0.0f : ph == 1 ? 1.0f : 0.5f + 0.5f * hbt_noise();
      c->voltage = ph == 0 ? 0.0f : 1.0f;
      c->spread = ph == 1 ? 1.0f : 0.0f;
      c->subdiv = (chunk_i / 50) % 6;
      c->hold = (ph == 3);
      c->dirty = 1;
    }
    memcpy(bl, il + o, (size_t)m * sizeof(float));
    memcpy(br, ir + o, (size_t)m * sizeof(float));
    d->process(mem, c, bl, br, m);
    c->dirty = 0;
    if (!hbt_all_finite(bl, m) || !hbt_all_finite(br, m)) { fin = 0; break; }
    float p1 = hbt_peak(bl, m), p2 = hbt_peak(br, m);
    if (p1 > pk) pk = p1;
    if (p2 > pk) pk = p2;
    dn += hbt_count_denormals(bl, m) + hbt_count_denormals(br, m);
  }
  *peak = pk; *denorm = dn;
  return fin;
}

static void test_raw_extremes(void) {
  printf("\n[raw pedal torture: every pedal x engine x OS 1/2/4, knob sweeps 0/1/random, +-10.0 spikes]\n");
  const int N = SEC(2.0);
  float *il = A(N), *ir = A(N);
  make_torture(il, ir, N);
  size_t cap = hb_pedal_max_need(SR);
  void *mem = malloc(cap + 64);
  const int osv[3] = {1, 2, 4};
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    int fails = 0; float worst = 0.0f; char what[160] = "";
    for (int e = 0; e < d->nengines; e++)
      for (int q = 0; q < 3; q++) {
        hb_pctx c; memset(&c, 0, sizeof c);
        c.sr = SR; c.isr = 1.0f / SR; c.engine = e; c.os = osv[q]; c.bpm = 120.0f; c.voltage = 0.5f; c.spread = 0.5f;
        for (int k = 0; k < HB_NUM_KNOBS; k++) c.k[k] = d->knob_def[k];
        c.looper = NULL; /* DL-4000 Live Looper must survive without owning the board looper */
        float pk; int dn;
        int fin = raw_pedal_run(d, mem, cap, &c, il, ir, N, &pk, &dn, 1);
        if (pk > worst) worst = pk;
        if (!fin || pk >= LIM_PEAK_EXTREME) {
          fails++;
          snprintf(what, sizeof what, "e%d os%d %s peak %.1f", e, osv[q], fin ? "runaway" : "NaN/Inf", pk);
        }
      }
    hbt_check(fails == 0, "%-15s %d engines x 3 OS: all finite, worst peak %.2f%s%s", d->id, d->nengines, worst,
              fails ? " — " : "", what);
  }
  free(mem); free(il); free(ir);
}

/* Same torture through the full board with Mod Shop extremes and every quality mode. */
static void test_board_extremes(void) {
  printf("\n[board torture: every pedal x engine x quality, Mod Shop extremes, +-10.0 spikes]\n");
  const int N = SEC(1.0);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  make_torture(il, ir, N);
  int total = 0, bad = 0; float worst = 0.0f; char last[160] = "";
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    for (int e = 0; e < d->nengines; e++)
      for (int q = 0; q < 3; q++) {
        hb_board *b = single_pedal_board(p, e, q);
        hb_board_set_deep(b, 0, HB_SP_TRIM, 12.0f);
        hb_board_set_deep(b, 0, HB_SP_TONE, (e & 1) ? 1.0f : -1.0f);
        hb_board_set_deep(b, 0, HB_SP_VOLTAGE, (q & 1) ? 1.0f : 0.0f);
        hb_board_set_deep(b, 0, HB_SP_SPREAD, 1.0f);
        hb_board_set_deep(b, 0, HB_SP_SUBDIV, (float)(e % 6));
        hb_board_set_deep(b, 0, HB_SP_OS, (float)(q + 1));
        for (int k = 0; k < HB_NUM_KNOBS; k++) hb_board_set_knob(b, 0, k, 1.0f);
        hb_board_set_param(b, HB_P_INPUT, 24.0f);
        hb_board_set_param(b, HB_P_LEVEL, 12.0f);
        /* automate knobs mid-stream (un-settled: exercises smoothing under torture) */
        for (int o = 0; o < N; o += 64) {
          if ((o / 64) % 40 == 20) for (int k = 0; k < HB_NUM_KNOBS; k++) hb_board_set_knob(b, 0, k, (o / 64) % 80 < 40 ? 0.0f : 1.0f);
          hb_board_process(b, il + o, ir + o, ol + o, orr + o, 64);
        }
        total++;
        float pk = hbt_peak(ol, N) > hbt_peak(orr, N) ? hbt_peak(ol, N) : hbt_peak(orr, N);
        if (pk > worst) worst = pk;
        if (!hbt_all_finite(ol, N) || !hbt_all_finite(orr, N) || pk >= LIM_PEAK_BOARD_EXTREME) {
          bad++; snprintf(last, sizeof last, "%s e%d q%d peak %.1f", d->id, e, q, pk);
        }
        hb_board_free(b);
      }
  }
  hbt_check(bad == 0, "%d pedal/engine/quality board runs finite, worst peak %.1f < %.0f (+24 dB in, +12 dB trim, +12 dB out)%s%s",
            total, worst, LIM_PEAK_BOARD_EXTREME, bad ? " — fail: " : "", last);
  free(il); free(ir); free(ol); free(orr);
}

/* ------------------------------------------------------------------ */
static void test_denormals(void) {
  printf("\n[denormal safety: signal -> silence -> 1e-30 input, every pedal x engine]\n");
  const int N1 = SEC(0.5), N2 = SEC(3.0), N = N1 + N2;
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  hbt_gen_guitar(il, ir, N1, SR);
  for (int i = N1 + SEC(1.5); i < N; i++) { il[i] = 1e-30f; ir[i] = -1e-30f; }
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    int dn_total = 0, nonfin = 0;
    double us = 0.0;
    for (int e = 0; e < d->nengines; e++) {
      hb_board *b = single_pedal_board(p, e, 0);
      double t0 = hbt_now_us();
      run_board(b, il, ir, ol, orr, N, 128);
      us += hbt_now_us() - t0;
      dn_total += hbt_count_denormals(ol, N) + hbt_count_denormals(orr, N);
      nonfin += !hbt_all_finite(ol, N) || !hbt_all_finite(orr, N);
      hb_board_free(b);
    }
    hbt_check(dn_total == 0 && nonfin == 0, "%-15s %d engines: %d subnormal output samples, %.2f ms CPU for %.1f s audio",
              d->id, d->nengines, dn_total, us / 1000.0, (double)N / SR * d->nengines);
  }
  free(il); free(ir); free(ol); free(orr);
}

/* ------------------------------------------------------------------ */
/* Instant Mix 0 -> 1 jump on every pedal must glide (one-pole smoother), not click. */
static void test_smoothing(void) {
  printf("\n[parameter smoothing: instant Mix 0->1 jump, every pedal]\n");
  const int N = SEC(0.8), T = SEC(0.4), W = SEC(0.1);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  hbt_gen_sine(il, ir, N, SR, 220.0f, 0.3f);
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    hb_board *b = single_pedal_board(p, 0, 0);
    hb_board_set_deep(b, 0, HB_SP_MIX, 0.0f);
    hb_board_settle(b);
    run_board(b, il, ir, ol, orr, T, 64);
    hb_board_set_deep(b, 0, HB_SP_MIX, 1.0f); /* instant jump, NOT settled */
    run_board(b, il + T, ir + T, ol + T, orr + T, N - T, 64);
    float before = hbt_max_jump(ol + T - W, W), trans = hbt_max_jump(ol + T - 1, W), after = hbt_max_jump(ol + N - W, W);
    float ref = before > after ? before : after;
    int ok = hbt_all_finite(ol, N) && trans <= LIM_CLICK_RATIO * ref + 0.01f;
    hbt_check(ok, "%-15s max step before %.4f, transition %.4f, after %.4f (limit %.4f)", d->id, before, trans, after,
              LIM_CLICK_RATIO * ref + 0.01f);
    hb_board_free(b);
  }
  /* zipper: instant output-level knob jumps (1 -> 0 and 0 -> 1) on gain pedals must glide per sample */
  {
    const int lv_pedal[6] = {HB_PEDAL_SCREAMER_808, HB_PEDAL_CENTAUR_GOLD, HB_PEDAL_RODENT_PRO, HB_PEDAL_WOOLLY_PI, HB_PEDAL_DYNA_SQUEEZE, HB_PEDAL_TREM_TWIN};
    const int lv_knob[6] = {2, 2, 2, 0, 2, 3};
    const int lv_eng[6] = {0, 3, 0, 0, 0, 0};
    for (int i = 0; i < 6; i++)
      for (int dir = 0; dir < 2; dir++) {
        hb_board *bz = single_pedal_board(lv_pedal[i], lv_eng[i], 0);
        hb_board_set_knob(bz, 0, lv_knob[i], dir ? 0.0f : 1.0f); hb_board_settle(bz);
        run_board(bz, il, ir, ol, orr, T, 64);
        hb_board_set_knob(bz, 0, lv_knob[i], dir ? 1.0f : 0.0f);
        run_board(bz, il + T, ir + T, ol + T, orr + T, N - T, 64);
        float before = hbt_max_jump(ol + T - W, W), trans = hbt_max_jump(ol + T - 1, W), after = hbt_max_jump(ol + N - W, W);
        float ref = before > after ? before : after;
        hbt_check(hbt_all_finite(ol, N) && trans <= LIM_CLICK_RATIO * ref + 0.01f,
                  "%-15s %s knob %s: max step before %.4f, transition %.4f, after %.4f (limit %.4f)", hb_pedal_get(lv_pedal[i])->id,
                  hb_pedal_get(lv_pedal[i])->knob_names[lv_knob[i]], dir ? "0->1" : "1->0", before, trans, after, LIM_CLICK_RATIO * ref + 0.01f);
        hb_board_free(bz);
      }
  }
  /* smoothing actually smooths: a knob change takes > 1 ms to land but < 200 ms */
  hb_board *b = single_pedal_board(HB_PEDAL_CENTAUR_GOLD, 3, 0);
  float x[64] = {0}, y[64];
  hb_board_set_knob(b, 0, 0, 0.0f); hb_board_settle(b);
  hb_board_set_knob(b, 0, 0, 1.0f);
  hb_board_process(b, x, x, y, y, 64);
  float k_after_64 = b->slot[0].ks[0];
  for (int i = 0; i < 150; i++) hb_board_process(b, x, x, y, y, 64);
  float k_after_200ms = b->slot[0].ks[0];
  hbt_check(k_after_64 > 0.0f && k_after_64 < 0.5f && fabsf(k_after_200ms - 1.0f) < 1e-3f,
            "knob smoother: %.3f after 64 samples (gliding), %.4f after 200 ms (landed)", k_after_64, k_after_200ms);
  hb_board_free(b);
  free(il); free(ir); free(ol); free(orr);
}

/* ------------------------------------------------------------------ */
static void test_presets(void) {
  printf("\n[presets: every board preset + every per-pedal preset]\n");
  const int N = SEC(1.0);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  hbt_gen_guitar(il, ir, N, SR);
  for (int i = 0; i < hb_board_preset_count(); i++) {
    const hb_board_preset *pr = &hb_board_presets[i];
    hb_board *b = hb_board_new(SR);
    hb_board_load_preset(b, i);
    hb_board_settle(b);
    int match = 1, active = 0;
    for (int s = 0; s < HB_NUM_SLOTS; s++) {
      if (hb_board_slot_pedal(b, s) != pr->slot[s].pedal) match = 0;
      if (pr->slot[s].pedal) {
        const hb_pedal_def *d = hb_pedal_get(pr->slot[s].pedal);
        if (!d || pr->slot[s].engine < 0 || pr->slot[s].engine >= d->nengines) match = 0;
        if ((int)b->p[hb_slot_pid(s, HB_SP_ENGINE)] != pr->slot[s].engine) match = 0;
        for (int k = 0; k < d->nknobs; k++) if (fabsf(b->p[hb_slot_pid(s, HB_SP_K1 + k)] - pr->slot[s].k[k]) > 1e-6f) match = 0;
        if (!pr->slot[s].bypass) active++;
      }
    }
    run_board(b, il, ir, ol, orr, N, 256);
    int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
    float r = hbt_rms(ol, N), pk = hbt_peak(ol, N);
    hbt_check(match && fin && active >= 1 && hbt_db(r) > LIM_NONSILENT_DB && pk < LIM_PEAK_DEFAULT,
              "board preset %2d %-30s [%s] %d active, rms %.1f dBFS, peak %.2f%s", i, pr->name, pr->category, active,
              hbt_db(r), pk, match ? "" : " STATE MISMATCH");
    hb_board_free(b);
  }
  int pp_total = 0, pp_bad = 0; char bad[200] = "";
  for (int p = 1; p <= hb_pedal_count(); p++) {
    for (int i = 0; i < hb_pedal_preset_count(p); i++) {
      const hb_pedal_preset *pp = hb_pedal_preset_get(p, i);
      hb_board *b = hb_board_new(SR);
      hb_board_set_slot_pedal(b, 2, p);
      hb_board_load_pedal_preset(b, 2, i);
      hb_board_settle(b);
      if (p == HB_PEDAL_DL4000 && pp->engine == 4) hb_board_loop_cmd(b, 2, HB_LCMD_REC);
      run_board(b, il, ir, ol, orr, SEC(0.5), 128);
      pp_total++;
      int ok = pp && pp->name && pp->name[0] && (int)b->p[hb_slot_pid(2, HB_SP_ENGINE)] == pp->engine
            && hbt_all_finite(ol, SEC(0.5)) && hbt_db(hbt_rms(ol, SEC(0.5))) > LIM_NONSILENT_DB
            && hbt_peak(ol, SEC(0.5)) < LIM_PEAK_DEFAULT;
      if (!ok) { pp_bad++; snprintf(bad, sizeof bad, "%s #%d %s", hb_pedal_get(p)->id, i, pp && pp->name ? pp->name : "?"); }
      hb_board_free(b);
    }
  }
  hbt_check(pp_bad == 0, "%d per-pedal presets load (engine+knobs), finite, non-silent, peak < %.0f%s%s", pp_total,
            LIM_PEAK_DEFAULT, pp_bad ? " — fail: " : "", bad);
  hb_board *b = hb_board_new(SR);
  hb_board_load_preset(b, -1); hb_board_load_preset(b, 9999);
  hb_board_load_pedal_preset(b, 0, 0); hb_board_load_pedal_preset(b, 99, 0);
  hbt_check(hb_board_slot_pedal(b, 0) == 0, "out-of-range preset indices are ignored safely");
  hb_board_free(b);
  free(il); free(ir); free(ol); free(orr);
}

/* ------------------------------------------------------------------ */
/* Iteration 3: Pickup voicing, Amp x Speaker Cabinet suite, preset headroom.                       */
/* Limits below are new (Iteration 3) and LOCKED like the rest. Measured values on v1.1.0 are noted. */
#define LIM_PICKUP_SHAPE_DB    (-20.0f) /* residual(voiced - Direct) must exceed: audible shaping (worst measured -5.5) */
#define LIM_PICKUP_DISTINCT_DB (-20.0f) /* residual between ANY two voicings must exceed (worst measured -15.5)     */
#define LIM_PICKUP_LEVEL_DB    (9.0f)   /* |rms voiced - rms Direct|: no voicing jumps the level (worst measured 3.1) */
#define LIM_PICKUP_SETTLE_DB   (-60.0f) /* after a mid-stream switch, the tail matches a board settled on the target */
#define LIM_CAB_ROLLOFF_DB     (3.0f)   /* HF > 8 kHz: every mic'd cab sits at least this far below Cab Bypass (worst 4.2) */
#define LIM_MICBLEND_HF_DB     (1.5f)   /* Mic Blend 0 -> +1: HF(>5 kHz) share moves at least this much (worst 3.67)  */
#define LIM_HOT_IN_DB          (12.0f)  /* headroom check: hot active-pickup input, +12 dB on the Input trim        */
#define LIM_PRESET_UNITY_PEAK  (1.20f)  /* Iteration 5: every factory board preset at nominal DI peaks <= 1.20 (+1.6 dBFS) */
#define LIM_HOT_EXPANSION_DB   (13.0f)  /* +12 dB in may raise the output peak by at most +13 dB (no runaway/expansion) */

/* Share of energy above fc (4th-order Butterworth-style high-pass), relative (rel=1, dB re total) or absolute (dBFS rms). */
static float hf_db(const float *x, int n, float fc, int rel) {
  hb_bq a, c;
  memset(&a, 0, sizeof a); memset(&c, 0, sizeof c);
  hb_bq_set(&a, HB_BQ_HP, fc, 0.7071f, 0.0f, SR); hb_bq_set(&c, HB_BQ_HP, fc, 0.7071f, 0.0f, SR);
  double s = 0.0, t = 0.0;
  for (int i = 0; i < n; i++) { float y = hb_bq_run(&c, hb_bq_run(&a, x[i])); s += (double)y * y; t += (double)x[i] * x[i]; }
  if (rel) return (float)(10.0 * log10((s + 1e-30) / (t + 1e-30)));
  return (float)(10.0 * log10(s / (n > 0 ? n : 1) + 1e-30));
}

/* Board whose wet path is the pickup stage alone: one pedal at Mix 0 keeps the board engaged and passes its input. */
static hb_board *pickup_board(int pickup) {
  hb_board *b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808);
  hb_board_set_deep(b, 0, HB_SP_MIX, 0.0f);
  hb_board_set_pickup(b, pickup);
  hb_board_settle(b);
  return b;
}

static void test_pickups(void) {
  printf("\n[pickup voicing: all %d voicings, Direct bit-exact, distinct shaping, click-free 5 ms switch]\n", hb_pickup_count());
  const int N = SEC(1.0), NP = hb_pickup_count();
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  hbt_gen_guitar(il, ir, N, SR);

  int names_ok = NP == 11;
  for (int p = 0; p < NP; p++) if (!hb_pickup_name(p) || !hb_pickup_name(p)[0]) names_ok = 0;
  hbt_check(names_ok && hb_pickup_name(-1) == NULL && hb_pickup_name(NP) == NULL,
            "hb_pickup_count() = %d (expect 11), every voicing named, out-of-range names rejected", NP);

  /* Pickup 0 = Direct: identity at the stage level ... */
  hb_pickup_st st; hb_pickup_setup(&st, 0, SR);
  float dmax = 0.0f;
  for (int i = 0; i < N; i++) { float d = fabsf(hb_pickup_run(&st, 0, il[i]) - il[i]); if (d > dmax) dmax = d; }
  hbt_check(dmax == 0.0f, "Pickup 0 \"%s\": stage output bit-exact (max diff %.3g)", hb_pickup_name(0), dmax);
  /* ... and at the board level: explicit Direct == never-touched board, even after visiting another voicing */
  float *ref = A(N), *refr = A(N);
  hb_board *b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808); hb_board_settle(b);
  run_board(b, il, ir, ref, refr, N, 64); hb_board_free(b);
  b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808);
  hb_board_set_pickup(b, 7); hb_board_settle(b);
  hb_board_set_pickup(b, 0); hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hb_board_pickup(b) == 0 && hbt_max_abs_diff(ref, ol, N) == 0.0f && hbt_max_abs_diff(refr, orr, N) == 0.0f,
            "Direct after visiting \"%s\" = bit-exact vs untouched board (max diff %.3g)", hb_pickup_name(7), hbt_max_abs_diff(ref, ol, N));
  hb_board_free(b);
  /* Direct through the pickup-only board == input exactly */
  b = pickup_board(0);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hbt_max_abs_diff(il, ol, N) == 0.0f && hbt_max_abs_diff(ir, orr, N) == 0.0f,
            "Direct pickup on an engaged board passes the DI bit-exact (max diff %.3g)", hbt_max_abs_diff(il, ol, N));
  hb_board_free(b);

  /* Pickups 1..10: finite, non-silent, audibly shaped, level-sane, pairwise distinct */
  float *outs[HB_NUM_PICKUPS] = {0};
  float dry_db = hbt_db(hbt_rms(il, N));
  for (int p = 1; p < NP; p++) {
    b = pickup_board(p);
    run_board(b, il, ir, ol, orr, N, 64);
    outs[p] = A(N); memcpy(outs[p], ol, (size_t)N * sizeof(float));
    int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
    float r = hbt_db(hbt_rms(ol, N)), res = hbt_residual_db(il, ol, N), pk = hbt_peak(ol, N);
    hbt_check(fin && hb_board_pickup(b) == p && r > LIM_NONSILENT_DB && res > LIM_PICKUP_SHAPE_DB && fabsf(r - dry_db) < LIM_PICKUP_LEVEL_DB
              && pk < LIM_PEAK_DEFAULT,
              "Pickup %2d %-26s rms %.1f dBFS (Direct %.1f), shaping %.1f dB vs Direct, HF>3k share %.1f dB (Direct %.1f), peak %.2f%s",
              p, hb_pickup_name(p), r, dry_db, res, hf_db(ol, N, 3000.0f, 1), hf_db(il, N, 3000.0f, 1), pk, fin ? "" : " NON-FINITE");
    hb_board_free(b);
  }
  float worst = 1e9f; int wi = 0, wj = 0;
  for (int i = 1; i < NP; i++)
    for (int j = 1; j < i; j++) { float r = hbt_residual_db(outs[i], outs[j], N); if (r < worst) { worst = r; wi = i; wj = j; } }
  hbt_check(worst > LIM_PICKUP_DISTINCT_DB, "all %d voiced pickups pairwise distinct: closest pair %d/%d differs by %.1f dB (> %.0f dB)",
            NP - 1, wi, wj, worst, LIM_PICKUP_DISTINCT_DB);
  for (int p = 1; p < NP; p++) free(outs[p]);

  /* Mid-stream pickup switch: 5 ms fade out -> swap -> 5 ms fade in, never a hard filter switch */
  const int T = SEC(0.4), M = SEC(0.8), W = SEC(0.1);
  float *x = A(M), *y = A(M), *yr = A(M), *ya = A(M), *yb = A(M), *yh = A(M);
  hbt_gen_sine(x, NULL, M, SR, 110.0f, 0.3f);
  /* teeth: a HARD switch PAF Humbucker -> J-Bass Growl at the point of max difference must be flagged */
  b = pickup_board(4); run_board(b, x, x, ya, yr, M, 64); hb_board_free(b);
  b = pickup_board(10); run_board(b, x, x, yb, yr, M, 64); hb_board_free(b);
  int Th = T; float md = 0.0f;
  for (int i = T - 400; i < T; i++) if (fabsf(ya[i] - yb[i]) > md) { md = fabsf(ya[i] - yb[i]); Th = i; }
  for (int i = 0; i < M; i++) yh[i] = i < Th ? ya[i] : yb[i];
  {
    float before = hbt_max_jump(yh + Th - W, W), trans = hbt_max_jump(yh + Th - 1, W), after = hbt_max_jump(yh + M - W, W);
    float lim = LIM_CLICK_RATIO * (before > after ? before : after) + 0.01f;
    hbt_check(trans > lim, "pickup click metric has teeth: hard PAF->J-Bass switch IS flagged (step %.4f > limit %.4f)", trans, lim);
  }
  int nsw = 0, bad = 0, landed_bad = 0; float worst_ratio = 0.0f, worst_tail = -300.0f; char what[160] = "";
  for (int from = 0; from < NP; from++)
    for (int hop = 1; hop <= 5; hop += 4) {
      int to = (from + hop) % NP;
      b = pickup_board(from);
      for (int o = 0; o < M; o += 64) {
        if (o == T) hb_board_set_pickup(b, to); /* instant, NOT settled */
        hb_board_process(b, x + o, x + o, y + o, yr + o, 64);
      }
      int landed = b->pk_type == to && (to == 0 ? b->pk_g == 0.0f : b->pk_g == 1.0f);
      hb_board_free(b);
      b = pickup_board(to); run_board(b, x, x, ya, yr, M, 64); hb_board_free(b);
      float tail = hbt_residual_db(ya + M - W, y + M - W, W);
      float before = hbt_max_jump(y + T - W, W), trans = hbt_max_jump(y + T - 1, W), after = hbt_max_jump(y + M - W, W);
      float ref_ = before > after ? before : after;
      float lim = LIM_CLICK_RATIO * ref_ + 0.01f;
      nsw++;
      if (trans / lim > worst_ratio) worst_ratio = trans / lim;
      if (tail > worst_tail) worst_tail = tail;
      if (!hbt_all_finite(y, M) || trans > lim) { bad++; snprintf(what, sizeof what, "%d->%d step %.4f > %.4f", from, to, trans, lim); }
      if (!landed || tail > LIM_PICKUP_SETTLE_DB) { landed_bad++; snprintf(what, sizeof what, "%d->%d landed=%d tail %.1f dB", from, to, landed, tail); }
    }
  hbt_check(bad == 0, "%d mid-stream pickup switches click-free (worst step = %.2f x limit)%s%s", nsw, worst_ratio, bad ? " — " : "", bad ? what : "");
  hbt_check(landed_bad == 0, "%d switches land on the target voicing (fade done in 0.4 s, tail vs settled board worst %.1f dB < %.0f dB)%s%s",
            nsw, worst_tail, LIM_PICKUP_SETTLE_DB, landed_bad ? " — " : "", landed_bad ? what : "");
  /* the crossfade is ~5 ms per leg: mid-fade after 2.5 ms, fully swapped and faded in by ~10 ms */
  b = pickup_board(4);
  float z64[64] = {0}, o64[64], o64r[64];
  hb_board_set_pickup(b, 9);
  for (int i = 0; i < 2; i++) hb_board_process(b, z64, z64, o64, o64r, 64); /* 128 samples = 2.7 ms */
  int mid_fade = b->pk_type == 4 && b->pk_g > 0.0f && b->pk_g < 1.0f;
  for (int i = 0; i < 6; i++) hb_board_process(b, z64, z64, o64, o64r, 64);  /* 512 samples = 10.7 ms total */
  hbt_check(mid_fade && b->pk_type == 9 && b->pk_g == 1.0f && HB_FADE_MS == 5.0f,
            "pickup switch is a %.0f ms fade-out/fade-in (mid-fade at 2.7 ms: %s, landed by 10.7 ms: type %d gain %.2f)",
            HB_FADE_MS, mid_fade ? "yes" : "NO", b->pk_type, b->pk_g);
  hb_board_free(b);
  free(x); free(y); free(yr); free(ya); free(yb); free(yh);
  free(ref); free(refr); free(il); free(ir); free(ol); free(orr);
}

static void amp_render(int p, int e, int cab, float mic, const float *il, const float *ir, float *ol, float *orr, int n) {
  hb_board *b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, p);
  hb_board_set_engine(b, 0, e);
  hb_board_set_deep(b, 0, HB_SP_SUBDIV, (float)cab);
  hb_board_set_deep(b, 0, HB_SP_TONE, mic);
  hb_board_settle(b);
  run_board(b, il, ir, ol, orr, n, 64);
  hb_board_free(b);
}

static void test_amp_cabs(void) {
  printf("\n[amp + cab suite: every amp block x voice x %d Speaker Cabinets, HF cab roll-off, Mic Blend]\n", HB_NUM_CABS);
  const int N = SEC(1.0);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N), *o2 = A(N), *o2r = A(N);
  hbt_gen_guitar(il, ir, N, SR);
  memcpy(ir, il, (size_t)N * sizeof(float));
  int namps = 0, names_ok = HB_NUM_CABS == 7 && HB_CAB_BYPASS == 6;
  for (int c = 0; c < HB_NUM_CABS; c++) if (!hb_cab_names[c] || !hb_cab_names[c][0]) names_ok = 0;
  for (int p = 1; p <= hb_pedal_count(); p++) if (hb_pedal_get(p)->amp) namps++;
  hbt_check(namps >= 6 && names_ok, "%d amp blocks (amp flag), %d named Speaker Cabinets with Cab Bypass = %d", namps, HB_NUM_CABS, HB_CAB_BYPASS);

  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    if (!d->amp) continue;
    /* adding the block loads its default cab into the subdiv slot */
    hb_board *b = hb_board_new(SR);
    hb_board_set_slot_pedal(b, 3, p);
    int cab_loaded = (int)(b->p[hb_slot_pid(3, HB_SP_SUBDIV)] + 0.5f);
    hb_board_free(b);
    hbt_check(d->cab_def >= 0 && d->cab_def < HB_NUM_CABS && cab_loaded == d->cab_def,
              "%-11s loads its default cab %d \"%s\" on add (slot subdiv = %d)", d->id, d->cab_def,
              d->cab_def >= 0 && d->cab_def < HB_NUM_CABS ? hb_cab_names[d->cab_def] : "?", cab_loaded);
    /* amp x cab matrix (all voices) */
    float hf_byp[HB_MAX_ENGINES];
    for (int e = 0; e < d->nengines; e++) { amp_render(p, e, HB_CAB_BYPASS, 0.0f, il, ir, ol, orr, N); hf_byp[e] = hf_db(ol, N, 8000.0f, 0); }
    float min_roll = 1e9f; int mr_e = 0, mr_c = 0;
    float min_mic = 1e9f, min_mic_res = 1e9f; int mm_e = 0, mm_c = 0;
    for (int c = 0; c < HB_NUM_CABS; c++) {
      int bad = 0; float pk_w = 0.0f, rms_lo = 1e9f, bal_w = 0.0f; char what[120] = "";
      for (int e = 0; e < d->nengines; e++) {
        amp_render(p, e, c, 0.0f, il, ir, ol, orr, N);
        int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
        float rl = hbt_db(hbt_rms(ol, N)), rr = hbt_db(hbt_rms(orr, N));
        float pk = hbt_peak(ol, N) > hbt_peak(orr, N) ? hbt_peak(ol, N) : hbt_peak(orr, N);
        float bal = fabsf(rl - rr);
        if (pk > pk_w) pk_w = pk;
        if (rl < rms_lo) rms_lo = rl;
        if (bal > bal_w) bal_w = bal;
        if (!fin || rl <= LIM_NONSILENT_DB || rr <= LIM_NONSILENT_DB || pk >= LIM_PEAK_DEFAULT || bal >= LIM_STEREO_BAL_DB) {
          bad++; snprintf(what, sizeof what, " — e%d %s%s", e, d->engine_names[e], fin ? "" : " NON-FINITE");
        }
        if (c == HB_CAB_BYPASS) continue;
        float roll = hf_byp[e] - hf_db(ol, N, 8000.0f, 0);
        if (roll < min_roll) { min_roll = roll; mr_e = e; mr_c = c; }
        /* Mic Blend: tone_trim 0 (50/50) vs +1 (bright dynamic) */
        amp_render(p, e, c, 1.0f, il, ir, o2, o2r, N);
        float dm = fabsf(hf_db(o2, N, 5000.0f, 1) - hf_db(ol, N, 5000.0f, 1)), res = hbt_residual_db(ol, o2, N);
        if (!hbt_all_finite(o2, N)) dm = -1.0f;
        if (dm < min_mic) { min_mic = dm; mm_e = e; mm_c = c; }
        if (res < min_mic_res) min_mic_res = res;
      }
      hbt_check(bad == 0, "%-11s x cab %d %-18s %d voices: finite, quietest %.1f dBFS, worst peak %.2f, L/R bal <= %.1f dB%s",
                d->id, c, hb_cab_names[c], d->nengines, rms_lo, pk_w, bal_w, what);
    }
    hbt_check(min_roll >= LIM_CAB_ROLLOFF_DB,
              "%-11s mic'd cabs 0..5 roll off HF > 8 kHz vs Cab Bypass by >= %.1f dB (all voices; least %.1f dB: e%d cab %d %s)",
              d->id, LIM_CAB_ROLLOFF_DB, min_roll, mr_e, mr_c, hb_cab_names[mr_c]);
    hbt_check(min_mic >= LIM_MICBLEND_HF_DB && min_mic_res > LIM_PROCESSED_DB,
              "%-11s Mic Blend 0 -> +1 shifts HF (>5 kHz) share by >= %.1f dB (least %.2f dB: e%d cab %d), output residual >= %.1f dB",
              d->id, LIM_MICBLEND_HF_DB, min_mic, mm_e, mm_c, min_mic_res);
  }
  free(il); free(ir); free(ol); free(orr); free(o2); free(o2r);
}

static void test_preset_headroom(void) {
  printf("\n[headroom: every factory board preset at nominal DI and +%.0f dB hot pickup input]\n", LIM_HOT_IN_DB);
  const int N = SEC(1.0);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N);
  hbt_gen_guitar(il, ir, N, SR);
  const float hot_ceiling = LIM_PEAK_DEFAULT * hb_db2lin(LIM_HOT_IN_DB); /* default ceiling scaled by the extra input gain */
  int bad = 0, bad_hot = 0, over0 = 0; char what[200] = "", what_hot[200] = "";
  float worst_nom = 0.0f, worst_hot = 0.0f, worst_gain = -1e9f; int wn = 0, wh = 0, wg = 0;
  for (int i = 0; i < hb_board_preset_count(); i++) {
    const hb_board_preset *pr = &hb_board_presets[i];
    float pk[2] = {0, 0}; int fin[2] = {1, 1};
    for (int hot = 0; hot < 2; hot++) {
      hb_board *b = hb_board_new(SR);
      hb_board_load_preset(b, i);
      if (hot) hb_board_set_param(b, HB_P_INPUT, LIM_HOT_IN_DB);
      hb_board_settle(b);
      int pick_ok = hb_board_pickup(b) == pr->pickup && pr->pickup >= 0 && pr->pickup < hb_pickup_count();
      run_board(b, il, ir, ol, orr, N, 256);
      fin[hot] = hbt_all_finite(ol, N) && hbt_all_finite(orr, N) && pick_ok;
      pk[hot] = hbt_peak(ol, N) > hbt_peak(orr, N) ? hbt_peak(ol, N) : hbt_peak(orr, N);
      hb_board_free(b);
    }
    float gain = hbt_db(pk[1]) - hbt_db(pk[0]);
    if (pk[0] > worst_nom) { worst_nom = pk[0]; wn = i; }
    if (pk[1] > worst_hot) { worst_hot = pk[1]; wh = i; }
    if (gain > worst_gain) { worst_gain = gain; wg = i; }
    if (pk[0] > 1.0f) over0++;
    if (!fin[0] || pk[0] >= LIM_PEAK_DEFAULT) { bad++; snprintf(what, sizeof what, " — #%d %s peak %.2f%s", i, pr->name, pk[0], fin[0] ? "" : " NON-FINITE/PICKUP"); }
    if (!fin[1] || pk[1] >= hot_ceiling || gain > LIM_HOT_EXPANSION_DB) {
      bad_hot++; snprintf(what_hot, sizeof what_hot, " — #%d %s hot peak %.2f (+%.1f dB)%s", i, pr->name, pk[1], gain, fin[1] ? "" : " NON-FINITE/PICKUP");
    }
  }
  hbt_check(bad == 0, "%d presets at nominal DI: finite, pickup voicing loaded, peak < %.0f (+12 dBFS); loudest #%d \"%s\" %.2f (%+.1f dBFS)%s",
            hb_board_preset_count(), LIM_PEAK_DEFAULT, wn, hb_board_presets[wn].name, worst_nom, hbt_db(worst_nom), what);
  hbt_check(bad_hot == 0, "%d presets at +%.0f dB hot input: finite, peak < %.1f (+%.0f dBFS); loudest #%d %.2f (%+.1f dBFS)%s",
            hb_board_preset_count(), LIM_HOT_IN_DB, hot_ceiling, hbt_db(hot_ceiling), wh, worst_hot, hbt_db(worst_hot), what_hot);
  hbt_check(worst_gain <= LIM_HOT_EXPANSION_DB, "no preset expands: +%.0f dB in raises peak by at most %+.1f dB (#%d \"%s\", limit +%.0f dB)",
            LIM_HOT_IN_DB, worst_gain, wg, hb_board_presets[wg].name, LIM_HOT_EXPANSION_DB);
  hbt_check(worst_nom <= LIM_PRESET_UNITY_PEAK, "unity-gain headroom: all %d presets peak <= %.2f (%+.1f dBFS) at nominal DI; loudest #%d \"%s\" %.3f",
            hb_board_preset_count(), LIM_PRESET_UNITY_PEAK, hbt_db(LIM_PRESET_UNITY_PEAK), wn, hb_board_presets[wn].name, worst_nom);
  printf("    info: %d of %d presets peak above 0 dBFS at nominal DI (float headroom; host trim advised)\n", over0, hb_board_preset_count());
  free(il); free(ir); free(ol); free(orr);
}

/* ------------------------------------------------------------------ */
/* Iteration 5: tuner mute. A 5 ms linear ramp on the board OUTPUT down to exact digital silence; the tuner feed
   (taken after the Input trim, before the pedals) keeps running, so YIN still reads the string while muted. */
#define LIM_TUNER_CENTS (2.0f) /* YIN on the muted board's tuner feed: a pure 110 Hz tone reads A2 within +-2 cents */
static void test_tuner_mute(void) {
  printf("\n[tuner mute: 5 ms click-free ramp to exact silence, YIN keeps tracking 110 Hz, click-free unmute]\n");
  const int N = SEC(1.2), BS = 48, W = SEC(0.1), FADE = (int)(HB_FADE_MS * 0.001f * SR + 0.5f);
  float *x = A(N), *ol = A(N), *orr = A(N), *rl = A(N), *rr = A(N), *h = A(N), tb[2048];
  hbt_gen_sine(x, NULL, N, SR, 110.0f, 0.3f);
  hb_board *rb = single_pedal_board(HB_PEDAL_CE200_CHORUS, 0, 0); /* reference: same board, never muted */
  run_board(rb, x, x, rl, rr, N, BS);
  hb_board_free(rb);
  hb_board *b = single_pedal_board(HB_PEDAL_CE200_CHORUS, 0, 0);
  int tm = -1, tu = -1, flag_on = 0, flag_off = 1, tn = 0;
  hb_tuner_result tr = hb_tuner_none();
  for (int o = 0; o < N; o += BS) { /* BS = 48 is off the 32-sample control grid, so the request lands mid-chunk */
    if (tm < 0 && o >= SEC(0.3) + 20) { hb_board_set_tuner_mute(b, 1); tm = o; flag_on = hb_board_tuner_mute(b); }
    if (tu < 0 && o >= SEC(0.8) + 20) {
      tn = hb_tuner_snapshot(&b->tel, tb, 2048); /* the last 2048 tuner samples (~85 ms), all inside the muted stretch */
      tr = hb_tuner_detect(tb, tn, b->tel.tuner_fs);
      hb_board_set_tuner_mute(b, 0); tu = o; flag_off = hb_board_tuner_mute(b);
    }
    int c = o + BS <= N ? BS : N - o;
    hb_board_process(b, x + o, x + o, ol + o, orr + o, (uint32_t)c);
  }
  hb_board_free(b);
  int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
  /* mute ramp: first attenuated sample, then the first sample of exact silence that lasts until unmute */
  int start = tm; while (start < tu && ol[start] == rl[start] && orr[start] == rr[start]) start++;
  int z = tu; while (z > tm && ol[z - 1] == 0.0f && orr[z - 1] == 0.0f) z--;
  float pre = fmaxf(hbt_max_abs_diff(ol, rl, tm), hbt_max_abs_diff(orr, rr, tm));
  float sil = fmaxf(hbt_peak(ol + z, tu - z), hbt_peak(orr + z, tu - z));
  hbt_check(fin && pre == 0.0f && start - tm <= HB_SUBBLOCK && z - start >= FADE - 2 && z - start <= FADE + 2,
            "mute engages on the next %d-sample control tick (%d samples after the request) and ramps over %d samples (%.2f ms, %d ms fade); before it bit-exact (max diff %.3g)",
            HB_SUBBLOCK, start - tm, z - start, (float)(z - start) * 1000.0f / SR, (int)HB_FADE_MS, pre);
  hbt_check(sil == 0.0f && tu - z > SEC(0.45), "muted output is exact digital silence: peak == 0.0f on both channels for %.3f s", (float)(tu - z) / SR);
  /* teeth: a HARD mute at the loudest sample near the request must be flagged by the same click metric */
  int th = tm - 400 + hbt_argmax_abs(rl + tm - 400, 400);
  for (int i = 0; i < N; i++) h[i] = i < th ? rl[i] : 0.0f;
  float before = hbt_max_jump(rl + tm - W, W);
  float lim = LIM_CLICK_RATIO * before + 0.01f, hard = hbt_max_jump(h + th - 1, W);
  hbt_check(hard > lim, "tuner-mute click metric has teeth: a hard cut IS flagged (step %.4f > limit %.4f)", hard, lim);
  float trans = fmaxf(hbt_max_jump(ol + tm - 1, W), hbt_max_jump(orr + tm - 1, W));
  hbt_check(trans <= lim, "mute ramp is click-free: max step %.4f <= %.4f (%.2f x steady before + 0.01)", trans, lim, LIM_CLICK_RATIO);
  float cents = 1200.0f * log2f(tr.hz > 0.0f ? tr.hz / 110.0f : 1e-6f);
  hbt_check(flag_on == 1 && tn == 2048 && tr.note == 9 && tr.octave == 2 && fabsf(cents) <= LIM_TUNER_CENTS && tr.conf > 0.8f,
            "while muted, YIN still tracks the 110 Hz tone: %.3f Hz = %s%d %+.2f cents (|c| <= %.0f), conf %.2f",
            tr.hz, tr.note >= 0 ? hb_note_names[tr.note] : "-", tr.octave, cents, LIM_TUNER_CENTS, tr.conf);
  /* unmute: click-free ramp back up, then bit-exact with the never-muted board */
  int u = N; while (u > tu && ol[u - 1] == rl[u - 1] && orr[u - 1] == rr[u - 1]) u--;
  float after = hbt_max_jump(rl + N - W, W), ulim = LIM_CLICK_RATIO * after + 0.01f;
  float utrans = fmaxf(hbt_max_jump(ol + tu - 1, W), hbt_max_jump(orr + tu - 1, W));
  hbt_check(flag_off == 0 && utrans <= ulim && u - tu <= HB_SUBBLOCK + FADE + 2,
            "unmute ramps back click-free (max step %.4f <= %.4f) and is bit-exact with a never-muted board %.2f ms after the request",
            utrans, ulim, (float)(u - tu) * 1000.0f / SR);
  free(x); free(ol); free(orr); free(rl); free(rr); free(h);
}

/* ------------------------------------------------------------------ */
static void test_board_ops(void) {
  printf("\n[board ops: add / remove / reorder / bypass / solo / flow / looper / sample rates]\n");
  const int N = SEC(1.0);
  float *il = A(N), *ir = A(N), *ol = A(N), *orr = A(N), *o2 = A(N), *o2r = A(N);
  hbt_gen_guitar(il, ir, N, SR);

  hb_board *b = hb_board_new(SR);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hbt_max_abs_diff(il, ol, N) == 0.0f && hbt_max_abs_diff(ir, orr, N) == 0.0f, "empty board is bit-transparent (max diff %.3g)", hbt_max_abs_diff(il, ol, N));

  hb_board_set_slot_pedal(b, 3, HB_PEDAL_RODENT_PRO); hb_board_settle(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hb_board_slot_pedal(b, 3) == HB_PEDAL_RODENT_PRO && hbt_residual_db(il, ol, N) > LIM_PROCESSED_DB,
            "add pedal to slot 3 changes the sound (residual %.1f dB)", hbt_residual_db(il, ol, N));

  hb_board_set_bypass(b, 3, 1); hb_board_settle(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hbt_max_abs_diff(il, ol, N) == 0.0f, "bypassed drive = bit-exact dry path (max diff %.3g)", hbt_max_abs_diff(il, ol, N));
  hb_board_set_bypass(b, 3, 0); hb_board_settle(b);

  hb_board_set_param(b, HB_P_BYPASS_ALL, 1.0f); hb_board_settle(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hbt_max_abs_diff(il, ol, N) == 0.0f, "Bypass All = bit-exact dry path (max diff %.3g)", hbt_max_abs_diff(il, ol, N));
  hb_board_set_param(b, HB_P_BYPASS_ALL, 0.0f); hb_board_settle(b);

  hb_board_remove_pedal(b, 3); hb_board_settle(b);
  hb_board_reset(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hb_board_slot_pedal(b, 3) == 0 && hbt_max_abs_diff(il, ol, N) == 0.0f, "remove pedal returns to bit-transparent board");

  /* additive delay with trails off, bypassed => exact dry */
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_CARBON_TAPE); hb_board_set_deep(b, 0, HB_SP_TRAILS, 0.0f);
  hb_board_set_bypass(b, 0, 1); hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(hbt_max_abs_diff(il, ol, N) == 0.0f, "bypassed delay (trails off) = bit-exact dry path");
  hb_board_remove_pedal(b, 0); hb_board_settle(b);

  /* order matters: drive -> delay vs delay -> drive */
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_WOOLLY_PI);
  hb_board_set_slot_pedal(b, 1, HB_PEDAL_CARBON_TAPE);
  hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, ol, orr, N, 64);
  int okm = hb_board_move(b, 1, 0);
  int ord[HB_NUM_SLOTS]; hb_board_get_order(b, ord);
  hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, o2, o2r, N, 64);
  hbt_check(okm && ord[0] == 1 && ord[1] == 0 && hbt_residual_db(ol, o2, N) > -20.0f,
            "reorder fuzz<->delay: order [%d,%d,...], outputs differ by %.1f dB", ord[0], ord[1], hbt_residual_db(ol, o2, N));
  int okr = hb_board_move(b, 0, 11); hb_board_get_order(b, ord);
  hbt_check(okr && ord[11] == 1 && ord[0] == 0, "move pos 0 -> 11 (Row 1 -> end of Row 2) updates order");
  int dupo[HB_NUM_SLOTS] = {0, 0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}, oobo[HB_NUM_SLOTS] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12};
  int before_o[HB_NUM_SLOTS]; hb_board_get_order(b, before_o);
  int r1 = hb_board_set_order(b, dupo), r2 = hb_board_set_order(b, oobo), r3 = hb_board_move(b, -1, 3), r4 = hb_board_move(b, 0, 12);
  hb_board_get_order(b, ord);
  hbt_check(!r1 && !r2 && !r3 && !r4 && memcmp(ord, before_o, sizeof ord) == 0, "invalid orders / moves rejected, order unchanged");

  /* solo */
  hb_board_set_order(b, (int[HB_NUM_SLOTS]){0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11});
  hb_board_set_solo(b, 1, 1); hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hb_board *ref = hb_board_new(SR);
  hb_board_set_slot_pedal(ref, 1, HB_PEDAL_CARBON_TAPE); hb_board_settle(ref);
  run_board(ref, il, ir, o2, o2r, N, 64);
  hbt_check(hbt_residual_db(o2, ol, N) < -90.0f, "solo slot 1 == that pedal alone (residual %.1f dB)", hbt_residual_db(o2, ol, N));
  hb_board_free(ref);
  hb_board_set_solo(b, 1, 0);

  /* parallel flow */
  hb_board_set_slot_pedal(b, 6, HB_PEDAL_AZURE_SKY);
  hb_board_set_flow(b, 0); hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, ol, orr, N, 64);
  hb_board_set_flow(b, 1); hb_board_settle(b); hb_board_reset(b);
  run_board(b, il, ir, o2, o2r, N, 64);
  hbt_check(hbt_all_finite(o2, N) && hbt_db(hbt_rms(o2, N)) > LIM_NONSILENT_DB && hbt_residual_db(ol, o2, N) > -20.0f,
            "parallel split flow differs from serial (%.1f dB) and is non-silent", hbt_residual_db(ol, o2, N));
  hb_board_free(b);

  /* looper: record 1 s of guitar, play back over silence */
  b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 4, HB_PEDAL_DL4000); hb_board_set_engine(b, 4, 4); hb_board_settle(b);
  hb_board_loop_cmd(b, 4, HB_LCMD_REC);
  run_board(b, il, ir, ol, orr, N, 64);
  hb_board_loop_cmd(b, 4, HB_LCMD_PLAY);
  float *z = A(N);
  run_board(b, z, z, o2, o2r, N, 64);
  float loop_rms = hbt_rms(o2, N);
  hbt_check(hbt_all_finite(o2, N) && hbt_db(loop_rms) > -40.0f && b->tel.loop_owner == 4,
            "Live Looper records + plays back over silence (rms %.1f dBFS, owner slot %d, loop %.2f s)", hbt_db(loop_rms), b->tel.loop_owner, b->tel.loop_len_s);
  hb_board_loop_cmd(b, 4, HB_LCMD_CLEAR);
  run_board(b, z, z, o2, o2r, N, 64);
  hb_board_loop_cmd(b, 4, HB_LCMD_STOP);
  run_board(b, z, z, o2, o2r, N, 64);
  hbt_check(hbt_peak(o2 + N / 2, N / 2) < 1e-4f, "looper clear+stop goes silent (peak %.2g)", hbt_peak(o2 + N / 2, N / 2));
  free(z);
  hb_board_free(b);

  /* NaN / Inf parameters are rejected */
  b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808);
  hb_board_set_knob(b, 0, 0, NAN); hb_board_set_knob(b, 0, 1, INFINITY); hb_board_set_param(b, HB_P_LEVEL, -INFINITY);
  hb_board_set_param(b, HB_P_INPUT, 1e9f); hb_board_set_param(b, 99999, 1.0f); hb_board_set_param(b, -5, 1.0f);
  int pfin = 1; for (int i = 0; i < HB_MAX_PARAM_ID; i++) if (!isfinite(b->p[i])) pfin = 0;
  run_board(b, il, ir, ol, orr, N, 64);
  hbt_check(pfin && hbt_all_finite(ol, N) && b->p[HB_P_INPUT] <= 24.0f, "NaN/Inf/out-of-range params clamped, output finite");
  hb_board_free(b);

  /* sample-rate coverage with the 12-pedal showcase */
  const float srs[5] = {44100.0f, 48000.0f, 88200.0f, 96000.0f, 192000.0f};
  int mega = hb_board_preset_count() - 1;
  for (int i = 0; i < hb_board_preset_count(); i++) if (strstr(hb_board_presets[i].name, "12-Pedal")) mega = i;
  for (int s = 0; s < 5; s++) {
    int n = (int)(srs[s] * 0.75f);
    float *xl = A(n), *xr = A(n), *yl = A(n), *yr = A(n);
    hbt_gen_guitar(xl, xr, n, srs[s]);
    b = hb_board_new(srs[s]);
    hb_board_load_preset(b, mega); hb_board_settle(b);
    run_board(b, xl, xr, yl, yr, n, 512);
    hbt_check(hbt_all_finite(yl, n) && hbt_all_finite(yr, n) && hbt_db(hbt_rms(yl, n)) > LIM_NONSILENT_DB && hbt_peak(yl, n) < LIM_PEAK_DEFAULT,
              "%s @ %.1f kHz: finite, rms %.1f dBFS, peak %.2f", hb_board_presets[mega].name, srs[s] / 1000.0f, hbt_db(hbt_rms(yl, n)), hbt_peak(yl, n));
    hb_board_free(b);
    free(xl); free(xr); free(yl); free(yr);
  }
  free(il); free(ir); free(ol); free(orr); free(o2); free(o2r);
}

/* ------------------------------------------------------------------ */
/* Iteration 4: loaded .nam models + .wav cab IRs through the public board API (hb_board_load_asset /
 * hb_board_collect_assets). Every asset is generated here into /tmp/hb_test_<pid>_*.{nam,wav} and removed at the end. */
#define LIM_ASSET_BLOCK_DB (-90.0f) /* block-size invariance with assets loaded (same limit as test_hb_blocks.c) */

/* Iteration 6: every temp path carries this process's PID (/tmp/hb_test_<pid>_*), so two test runs at the same time
 * (ratchet + a manual run, two worktrees) never overwrite or delete each other's files. Built once by tp_init_paths(). */
#define TP_LEN 128
static char TP_WN[TP_LEN], TP_LIN[TP_LEN], TP_IR[TP_LEN], TP_IR441[TP_LEN], TP_MISSING[TP_LEN];
static char TP_NAME_IR[TP_LEN], TP_NAME_LIN[TP_LEN]; /* expected display names (file name without folder or extension) */
static const char *const TP_BAD_NAMES[] = {"bad_truncated.nam", "bad_garbage.nam", "bad_count.nam",
                                           "bad_arch.nam", "bad_strweights.nam", "bad_empty.nam"};
static const char *const TP_BADW_NAMES[] = {"bad_notriff.wav", "bad_8bit.wav", "bad_silent.wav", "bad_truncated.wav"};
static char TP_BAD[sizeof TP_BAD_NAMES / sizeof *TP_BAD_NAMES][TP_LEN];
static char TP_BADW[sizeof TP_BADW_NAMES / sizeof *TP_BADW_NAMES][TP_LEN];
static void tp_path(char *dst, const char *name) { snprintf(dst, TP_LEN, "/tmp/hb_test_%ld_%s", (long)getpid(), name); }
static void tp_init_paths(void) {
  tp_path(TP_WN, "wavenet.nam"); tp_path(TP_LIN, "linear.nam");
  tp_path(TP_IR, "cab24_stereo.wav"); tp_path(TP_IR441, "cab24_441.wav");
  tp_path(TP_MISSING, "does_not_exist_9f3a.nam");
  snprintf(TP_NAME_IR, TP_LEN, "hb_test_%ld_cab24_stereo", (long)getpid());
  snprintf(TP_NAME_LIN, TP_LEN, "hb_test_%ld_linear", (long)getpid());
  for (size_t i = 0; i < sizeof TP_BAD / sizeof *TP_BAD; i++) tp_path(TP_BAD[i], TP_BAD_NAMES[i]);
  for (size_t i = 0; i < sizeof TP_BADW / sizeof *TP_BADW; i++) tp_path(TP_BADW[i], TP_BADW_NAMES[i]);
}

static int write_bytes(const char *path, const void *d, size_t n) {
  FILE *f = fopen(path, "wb");
  if (!f) return -1;
  size_t w = fwrite(d, 1, n, f);
  return (fclose(f) == 0 && w == n) ? 0 : -1;
}
static float asset_w(uint32_t *st) { /* deterministic weights in [-1, 1) */
  *st = *st * 1664525u + 1013904223u;
  return (float)((int32_t)*st) * (1.0f / 2147483648.0f);
}
/* Synthetic WaveNet .nam: one layer array, 1 -> 4 channels, kernel 3, dilations 1/2/4, Tanh, head bias.
 * Weight order and count follow the NAM core (238 = 3 x 76 layer weights + 4 rechannel + 4 head + 1 bias + head_scale).
 * Passing `count_delta` != 0 writes a file whose weight count does not match its config. */
static int gen_wavenet_nam(const char *path, int count_delta) {
  FILE *f = fopen(path, "wb");
  if (!f) return -1;
  const int ch = 4, K = 3, nl = 3, zc = ch;
  int n = nl * (K * ch * zc + zc + zc + ch * ch + ch) + ch + ch + 1 + 1 + count_delta;
  fprintf(f, "{\"version\": \"0.5.4\", \"architecture\": \"WaveNet\", \"config\": {\"layers\": [{\"input_size\": 1, \"condition_size\": 1, "
             "\"head_size\": 1, \"channels\": %d, \"kernel_size\": %d, \"dilations\": [1, 2, 4], \"activation\": \"Tanh\", \"gated\": false, "
             "\"head_bias\": true}], \"head\": null, \"head_scale\": 0.5}, \"weights\": [", ch, K);
  uint32_t st = 0xC0FFEEu;
  for (int i = 0; i < n; i++) {
    float w = 0.6f * asset_w(&st);
    if (i == n - 1 && count_delta == 0) w = 0.5f; /* head_scale */
    fprintf(f, "%s%.7g", i ? ", " : "", w);
  }
  fprintf(f, "], \"sample_rate\": 48000, \"metadata\": {\"name\": \"HB Test WaveNet\", \"loudness\": -20.0}}\n");
  return fclose(f) == 0 ? 0 : -1;
}
/* Synthetic Linear .nam: a 32-tap decaying, alternating FIR + bias (a bright "cab-less" impulse). */
static int gen_linear_nam(const char *path) {
  FILE *f = fopen(path, "wb");
  if (!f) return -1;
  const int rf = 32;
  fprintf(f, "{\"version\": \"0.5.4\", \"architecture\": \"Linear\", \"config\": {\"receptive_field\": %d, \"bias\": true}, \"weights\": [", rf);
  for (int k = 0; k < rf; k++) fprintf(f, "%s%.7g", k ? ", " : "", (k & 1 ? -0.55 : 0.9) * exp(-0.18 * k));
  fprintf(f, ", 0.0]}\n");
  return fclose(f) == 0 ? 0 : -1;
}
/* RIFF/WAVE writer: PCM `bits` (8/16/24), `chans` channels, frames from a decaying filtered-noise "cab" impulse.
 * `silent` writes all zeros. Returns 0 on success. */
static int gen_wav(const char *path, uint32_t rate, int chans, int bits, int frames, int silent) {
  const int bps = bits / 8;
  size_t dlen = (size_t)frames * (size_t)chans * (size_t)bps;
  uint8_t *d = (uint8_t *)calloc(1, 44 + dlen);
  if (!d) return -1;
  #define PUT32(o, v) do { uint32_t _v = (uint32_t)(v); d[o] = (uint8_t)_v; d[(o) + 1] = (uint8_t)(_v >> 8); d[(o) + 2] = (uint8_t)(_v >> 16); d[(o) + 3] = (uint8_t)(_v >> 24); } while (0)
  #define PUT16(o, v) do { uint16_t _v = (uint16_t)(v); d[o] = (uint8_t)_v; d[(o) + 1] = (uint8_t)(_v >> 8); } while (0)
  memcpy(d, "RIFF", 4); PUT32(4, 36 + dlen); memcpy(d + 8, "WAVE", 4);
  memcpy(d + 12, "fmt ", 4); PUT32(16, 16); PUT16(20, 1); PUT16(22, chans); PUT32(24, rate);
  PUT32(28, rate * (uint32_t)chans * (uint32_t)bps); PUT16(32, chans * bps); PUT16(34, bits);
  memcpy(d + 36, "data", 4); PUT32(40, dlen);
  uint32_t st = 0xCAB1Eu;
  float lp[8] = {0};
  for (int i = 0; i < frames; i++) {
    float env = expf(-(float)i / (0.0035f * (float)rate));
    for (int c = 0; c < chans; c++) {
      lp[c] += 0.35f * (asset_w(&st) - lp[c]); /* low-passed noise: a dark, speaker-like impulse */
      float v = silent ? 0.0f : (i == 0 ? 0.9f : 2.2f * lp[c] * env) * (c ? 0.92f : 1.0f);
      v = v > 0.999f ? 0.999f : (v < -0.999f ? -0.999f : v);
      uint8_t *s = d + 44 + ((size_t)i * (size_t)chans + (size_t)c) * (size_t)bps;
      if (bits == 8) s[0] = (uint8_t)(128 + (int)lrintf(v * 127.0f));
      else if (bits == 16) { int16_t x = (int16_t)lrintf(v * 32767.0f); s[0] = (uint8_t)x; s[1] = (uint8_t)((uint16_t)x >> 8); }
      else { int32_t x = (int32_t)lrintf(v * 8388607.0f); s[0] = (uint8_t)x; s[1] = (uint8_t)((uint32_t)x >> 8); s[2] = (uint8_t)((uint32_t)x >> 16); }
    }
  }
  #undef PUT32
  #undef PUT16
  int r = write_bytes(path, d, 44 + dlen);
  free(d);
  return r;
}

static hb_board *rig_board(int pedal, int cab) {
  hb_board *b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, pedal);
  if (cab >= 0) hb_board_set_deep(b, 0, HB_SP_SUBDIV, (float)cab);
  hb_board_settle(b);
  return b;
}
static int load_ok(hb_board *b, int slot, int kind, const char *path, char *err, size_t en) {
  int r = hb_board_load_asset(b, slot, kind, path, 0, err, en);
  hb_board_settle(b); /* realize: the audio side takes the pending asset (same path as a control tick) */
  return r;
}
static int assets_clean(const hb_board *b) { /* nothing pending or retired anywhere */
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int s = 0; s < HB_NUM_SLOTS; s++) if (b->ast_pend[k][s] || b->ast_ret[k][s]) return 0;
  return 1;
}

static void test_loaded_assets(void) {
  printf("\n[loaded assets: synthetic .nam (WaveNet + Linear) and 24-bit stereo .wav cab IR via hb_board_load_asset]\n");
  const int N = SEC(1.0);
  float *il = A(N), *ir = A(N), *ref = A(N), *refr = A(N), *ol = A(N), *orr = A(N), *o2 = A(N), *o2r = A(N), *dry = A(N), *dryr = A(N);
  hbt_gen_guitar(il, ir, N, SR);
  char err[256];
  tp_init_paths();

  int gen = gen_wavenet_nam(TP_WN, 0) | gen_linear_nam(TP_LIN) | gen_wav(TP_IR, 48000, 2, 24, 4096, 0) | gen_wav(TP_IR441, 44100, 2, 24, 3000, 0);
  static const char trunc_json[] = "{\"architecture\": \"WaveNet\", \"config\": {\"layers\": [{\"input_size\": 1, ";
  static const char garbage[] = "\x89PNG\r\n\x1a\n not a model at all";
  static const char bad_arch[] = "{\"architecture\": \"Transformer\", \"config\": {}, \"weights\": [0.1, 0.2]}";
  static const char str_w[] = "{\"architecture\": \"Linear\", \"config\": {\"receptive_field\": 2, \"bias\": false}, \"weights\": [0.5, \"x\"]}";
  gen |= write_bytes(TP_BAD[0], trunc_json, sizeof trunc_json - 1) | write_bytes(TP_BAD[1], garbage, sizeof garbage - 1)
       | gen_wavenet_nam(TP_BAD[2], -7) | write_bytes(TP_BAD[3], bad_arch, sizeof bad_arch - 1)
       | write_bytes(TP_BAD[4], str_w, sizeof str_w - 1) | write_bytes(TP_BAD[5], "", 0);
  static const char not_riff[] = "RIFX\0\0\0\0WAVEfmt nonsense";
  static const uint8_t trunc_wav[] = {'R', 'I', 'F', 'F', 0x24, 0, 0, 0, 'W', 'A', 'V', 'E', 'f', 'm', 't', ' ', 16, 0, 0, 0, 1, 0};
  gen |= write_bytes(TP_BADW[0], not_riff, sizeof not_riff - 1) | gen_wav(TP_BADW[1], 48000, 1, 8, 512, 0)
       | gen_wav(TP_BADW[2], 48000, 2, 24, 512, 1) | write_bytes(TP_BADW[3], trunc_wav, sizeof trunc_wav);
  remove(TP_MISSING);
  hbt_check(gen == 0, "generated %s, %s, %s (24-bit stereo 48 kHz), %s (44.1 kHz) + %d malformed files in /tmp", TP_WN, TP_LIN, TP_IR, TP_IR441,
            (int)(sizeof TP_BAD / sizeof *TP_BAD + sizeof TP_BADW / sizeof *TP_BADW));

  /* built-in engine reference (no asset) and the plain board (empty slot = bypass/dry path) */
  hb_board *b = rig_board(HB_PEDAL_NAM_RIG, -1);
  run_board(b, il, ir, ref, refr, N, 64);
  hb_board_free(b);
  b = hb_board_new(SR); hb_board_settle(b);
  run_board(b, il, ir, dry, dryr, N, 64);
  hb_board_free(b);

  /* ---- (a) .nam models ---- */
  const char *nam_paths[2] = {TP_WN, TP_LIN}, *nam_lbl[2] = {"WaveNet", "Linear"};
  float *wn_out = A(N);
  for (int m = 0; m < 2; m++) {
    b = rig_board(HB_PEDAL_NAM_RIG, -1);
    int r = hb_board_load_asset(b, 0, HB_ASSET_NAM, nam_paths[m], 0, err, sizeof err);
    int pend = b->ast_pend[HB_ASSET_NAM][0] != NULL && b->ast_act[HB_ASSET_NAM][0] == NULL;
    hb_board_settle(b);
    const struct hb_nam_model *nm = (const struct hb_nam_model *)b->ast_act[HB_ASSET_NAM][0];
    hbt_check(r == 0 && !err[0] && pend && nm && nm->arch == (m ? HB_NAM_LINEAR : HB_NAM_WAVENET) && !b->ast_pend[HB_ASSET_NAM][0]
              && strcmp(hb_board_asset_path(b, 0, HB_ASSET_NAM), nam_paths[m]) == 0,
              "%s .nam loads (r=%d%s%s), published pending then taken by the audio side, arch %d, name \"%s\"", nam_lbl[m], r,
              err[0] ? ", err: " : "", err, nm ? nm->arch : -1, hb_board_asset_name(b, 0, HB_ASSET_NAM));
    run_board(b, il, ir, ol, orr, N, 64);
    int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
    float rl = hbt_rms(ol, N), pk = fmaxf(hbt_peak(ol, N), hbt_peak(orr, N));
    float vs_eng = hbt_residual_db(ol, ref, N), vs_dry = hbt_residual_db(ol, dry, N);
    hbt_check(fin && hbt_db(rl) > LIM_NONSILENT_DB && pk < LIM_PEAK_DEFAULT && vs_eng > LIM_PROCESSED_DB && vs_dry > LIM_PROCESSED_DB,
              "%s .nam: finite, rms %.1f dBFS (> %.0f), peak %.2f (< %.1f), residual vs built-in engine %.1f dB, vs dry/bypass %.1f dB (> %.0f)%s",
              nam_lbl[m], hbt_db(rl), LIM_NONSILENT_DB, pk, LIM_PEAK_DEFAULT, vs_eng, vs_dry, LIM_PROCESSED_DB, fin ? "" : " NON-FINITE");
    if (m == 0) memcpy(wn_out, ol, (size_t)N * sizeof(float));
    else hbt_check(hbt_residual_db(ol, wn_out, N) > LIM_PROCESSED_DB, "Linear vs WaveNet .nam outputs differ (residual %.1f dB > %.0f)",
                   hbt_residual_db(ol, wn_out, N), LIM_PROCESSED_DB);
    /* the slot's bypass still bypasses a loaded model: output == the empty (dry) board */
    hb_board_set_bypass(b, 0, 1); hb_board_settle(b);
    run_board(b, il, ir, o2, o2r, N, 64);
    hbt_check(hbt_max_abs_diff(o2, dry, N) == 0.0f && hbt_max_abs_diff(o2r, dryr, N) == 0.0f,
              "%s .nam with the block bypassed == dry board, bit-exact (max diff %.3g)", nam_lbl[m], hbt_max_abs_diff(o2, dry, N));
    hb_board_free(b);
  }
  /* block-size invariance with a model + IR loaded (sample-by-sample inference, absolute control grid) */
  {
    float *bl = A(N), *blr = A(N);
    float worst = -300.0f; int wbs = 0;
    const int bss[3] = {1, 17, 512};
    hb_board *r0 = rig_board(HB_PEDAL_NAM_RIG, 0);
    load_ok(r0, 0, HB_ASSET_NAM, TP_WN, err, sizeof err); load_ok(r0, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    run_board(r0, il, ir, ol, orr, N, 64);
    hb_board_free(r0);
    for (int i = 0; i < 3; i++) {
      hb_board *bb = rig_board(HB_PEDAL_NAM_RIG, 0);
      load_ok(bb, 0, HB_ASSET_NAM, TP_WN, err, sizeof err); load_ok(bb, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
      run_board(bb, il, ir, bl, blr, N, bss[i]);
      float rd = fmaxf(hbt_residual_db(ol, bl, N), hbt_residual_db(orr, blr, N));
      if (rd > worst) { worst = rd; wbs = bss[i]; }
      hb_board_free(bb);
    }
    hbt_check(worst <= LIM_ASSET_BLOCK_DB, ".nam + IR loaded: block sizes 1/17/512 vs 64 residual <= %.0f dB (worst %.1f dB @ %d)",
              LIM_ASSET_BLOCK_DB, worst, wbs);
    free(bl); free(blr);
  }
  /* loading into a RUNNING board (no settle): the swap fade takes it within a few ms, output stays finite */
  {
    b = rig_board(HB_PEDAL_NAM_RIG, -1);
    const int pre = SEC(0.25);
    run_board(b, il, ir, ol, orr, pre, 128);
    int r = hb_board_load_asset(b, 0, HB_ASSET_NAM, TP_WN, 0, err, sizeof err);
    run_board(b, il + pre, ir + pre, ol + pre, orr + pre, SEC(0.05), 128);
    int taken = b->ast_act[HB_ASSET_NAM][0] != NULL && b->ast_pend[HB_ASSET_NAM][0] == NULL;
    run_board(b, il + pre + SEC(0.05), ir + pre + SEC(0.05), ol + pre + SEC(0.05), orr + pre + SEC(0.05), N - pre - SEC(0.05), 128);
    int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
    hbt_check(r == 0 && taken && fin, "mid-stream .nam load: taken by the audio thread within 50 ms of processing (%s), finite throughout%s",
              taken ? "active" : "STILL PENDING", fin ? "" : " NON-FINITE");
    hb_board_free(b);
  }

  /* ---- (b) .wav cab IR ---- */
  {
    const int cab0 = 0;
    hb_board *bi = rig_board(HB_PEDAL_NAM_RIG, cab0);
    run_board(bi, il, ir, ref, refr, N, 64); /* built-in mic'd cab 0, no IR */
    hb_board_free(bi);
    b = rig_board(HB_PEDAL_NAM_RIG, cab0);
    int r = load_ok(b, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    const struct hb_ir *irp = (const struct hb_ir *)b->ast_act[HB_ASSET_IR][0];
    hbt_check(r == 0 && irp && irp->sr == SR && irp->len > 0 && irp->len <= HB_IR_MAX && strcmp(hb_board_asset_name(b, 0, HB_ASSET_IR), TP_NAME_IR) == 0,
              "24-bit stereo .wav IR loads (r=%d%s%s): prepared %d taps @ %.0f Hz (<= %d), name \"%s\"", r, err[0] ? ", err: " : "", err,
              irp ? irp->len : -1, irp ? irp->sr : 0.0f, HB_IR_MAX, hb_board_asset_name(b, 0, HB_ASSET_IR));
    run_board(b, il, ir, ol, orr, N, 64);
    int fin = hbt_all_finite(ol, N) && hbt_all_finite(orr, N);
    float rl = hbt_rms(ol, N), pk = fmaxf(hbt_peak(ol, N), hbt_peak(orr, N)), vs_cab = hbt_residual_db(ol, ref, N);
    hbt_check(fin && hbt_db(rl) > LIM_NONSILENT_DB && pk < LIM_PEAK_DEFAULT && vs_cab > LIM_PROCESSED_DB,
              ".wav IR: finite, rms %.1f dBFS, peak %.2f, residual vs built-in cab %d %.1f dB (> %.0f)%s", hbt_db(rl), pk, cab0, vs_cab,
              LIM_PROCESSED_DB, fin ? "" : " NON-FINITE");
    /* Cab Bypass: IR still loaded but bypassed == a board that never had an IR, at Cab Bypass (bit-exact) */
    hb_board_set_deep(b, 0, HB_SP_SUBDIV, (float)HB_CAB_BYPASS); hb_board_settle(b);
    hb_board *nb = rig_board(HB_PEDAL_NAM_RIG, HB_CAB_BYPASS);
    float *byl = A(N), *byr = A(N);
    run_board(nb, il, ir, byl, byr, N, 64);
    hb_board_free(nb);
    hb_board *fb = rig_board(HB_PEDAL_NAM_RIG, HB_CAB_BYPASS); /* same fresh history as nb, then the IR load */
    load_ok(fb, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    run_board(fb, il, ir, o2, o2r, N, 64);
    hb_board_free(fb);
    float dbyp = fmaxf(hbt_max_abs_diff(o2, byl, N), hbt_max_abs_diff(o2r, byr, N));
    hbt_check(b->ast_act[HB_ASSET_IR][0] == irp && dbyp == 0.0f && hbt_residual_db(byl, ol, N) > LIM_PROCESSED_DB,
              "Cab Bypass with the IR still loaded == no-IR Cab Bypass, bit-exact (max diff %.3g); IR on vs Cab Bypass residual %.1f dB", dbyp,
              hbt_residual_db(byl, ol, N));
    /* switching back from Cab Bypass re-engages the IR */
    hb_board_set_deep(b, 0, HB_SP_SUBDIV, (float)cab0); hb_board_settle(b);
    run_board(b, il, ir, o2, o2r, N, 64);
    hbt_check(hbt_residual_db(o2, byl, N) > LIM_PROCESSED_DB && hbt_all_finite(o2, N),
              "Cab Bypass -> cab %d re-engages the loaded IR (residual vs bypass %.1f dB)", cab0, hbt_residual_db(o2, byl, N));
    hb_board_free(b);
    free(byl); free(byr);
    /* full neural rig: .nam + IR together, and a 44.1 kHz IR resampled to the host, re-prepared on a rate change */
    b = rig_board(HB_PEDAL_NAM_RIG, cab0);
    int r1 = load_ok(b, 0, HB_ASSET_NAM, TP_WN, err, sizeof err), r2 = load_ok(b, 0, HB_ASSET_IR, TP_IR441, err, sizeof err);
    const struct hb_ir *i441 = (const struct hb_ir *)b->ast_act[HB_ASSET_IR][0];
    int p48 = i441 && i441->src_sr == 44100.0f && i441->sr == SR && i441->len > 0;
    run_board(b, il, ir, ol, orr, N, 64);
    int fin48 = hbt_all_finite(ol, N), loud48 = hbt_db(hbt_rms(ol, N)) > LIM_NONSILENT_DB;
    int ra = hb_board_alloc(b, 96000.0f); /* host re-activates at 96 kHz: IR re-prepared, model kept */
    const struct hb_ir *i96 = (const struct hb_ir *)b->ast_act[HB_ASSET_IR][0];
    int p96 = ra == 0 && i96 == i441 && i96->sr == 96000.0f && i96->len > 0 && i96->len <= HB_IR_MAX && b->ast_act[HB_ASSET_NAM][0];
    float *x96 = A(2 * N), *x96r = A(2 * N), *y96 = A(2 * N), *y96r = A(2 * N);
    hbt_gen_guitar(x96, x96r, 2 * N, 96000.0f);
    run_board(b, x96, x96r, y96, y96r, 2 * N, 64);
    int fin96 = hbt_all_finite(y96, 2 * N) && hbt_db(hbt_rms(y96, 2 * N)) > LIM_NONSILENT_DB;
    hbt_check(r1 == 0 && r2 == 0 && p48 && fin48 && loud48 && p96 && fin96,
              ".nam + 44.1 kHz IR: resampled to %d taps @ 48 kHz, rate change to 96 kHz re-prepares %d taps; finite + non-silent at both rates",
              i441 ? (p48 ? i441->len : -1) : -1, i96 ? i96->len : -1);
    free(x96); free(x96r); free(y96); free(y96r);
    hb_board_free(b);
  }

  /* ---- (c) malformed / missing files fail gracefully, slot keeps its asset, audio untouched ---- */
  {
    hb_board *rb = rig_board(HB_PEDAL_NAM_RIG, 0); /* reference: same loads, no failed attempts */
    load_ok(rb, 0, HB_ASSET_NAM, TP_WN, err, sizeof err); load_ok(rb, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    b = rig_board(HB_PEDAL_NAM_RIG, 0);
    load_ok(b, 0, HB_ASSET_NAM, TP_WN, err, sizeof err); load_ok(b, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    const int half = N / 2;
    run_board(rb, il, ir, ref, refr, half, 64);
    run_board(b, il, ir, ol, orr, half, 64);
    void *keep_n = b->ast_act[HB_ASSET_NAM][0], *keep_i = b->ast_act[HB_ASSET_IR][0];
    int bad = 0; char what[400] = "";
    const int nb_nam = (int)(sizeof TP_BAD / sizeof *TP_BAD), nb_wav = (int)(sizeof TP_BADW / sizeof *TP_BADW);
    for (int i = 0; i < nb_nam + nb_wav + 2; i++) {
      int kind = i < nb_nam ? HB_ASSET_NAM : (i < nb_nam + nb_wav ? HB_ASSET_IR : (i == nb_nam + nb_wav ? HB_ASSET_NAM : HB_ASSET_IR));
      const char *p = i < nb_nam ? TP_BAD[i] : (i < nb_nam + nb_wav ? TP_BADW[i - nb_nam] : TP_MISSING);
      err[0] = 'x'; err[1] = 0;
      int r = hb_board_load_asset(b, 0, kind, p, 0, err, sizeof err);
      int ok = r != 0 && err[0] && strcmp(err, "x") != 0 && b->ast_pend[kind][0] == NULL && b->ast_act[HB_ASSET_NAM][0] == keep_n
               && b->ast_act[HB_ASSET_IR][0] == keep_i && strcmp(hb_board_asset_path(b, 0, kind), kind == HB_ASSET_NAM ? TP_WN : TP_IR) == 0;
      printf("    %-38s -> r=%d \"%s\"\n", p + 5, r, err);
      if (!ok) { bad++; snprintf(what, sizeof what, " — %s (r=%d, err \"%s\")", p, r, err); }
    }
    hbt_check(bad == 0, "%d malformed/missing .nam/.wav loads: each returns an error message, nothing published, slot keeps its model + IR%s",
              nb_nam + nb_wav + 2, what);
    /* bad slot / kind arguments */
    int ra = hb_board_load_asset(b, -1, HB_ASSET_NAM, TP_WN, 0, err, sizeof err), rb2 = hb_board_load_asset(b, HB_NUM_SLOTS, HB_ASSET_IR, TP_IR, 0, err, sizeof err);
    int rc = hb_board_load_asset(b, 0, HB_NUM_ASSET_KINDS, TP_WN, 0, err, sizeof err), rd = hb_board_load_asset(b, 0, -1, TP_WN, 0, NULL, 0);
    hbt_check(ra != 0 && rb2 != 0 && rc != 0 && rd != 0 && assets_clean(b), "out-of-range slot/kind rejected (slot -1, slot %d, kind %d, kind -1; NULL err ok)",
              HB_NUM_SLOTS, HB_NUM_ASSET_KINDS);
    hb_board_settle(b); hb_board_settle(rb);
    run_board(rb, il + half, ir + half, ref + half, refr + half, N - half, 64);
    run_board(b, il + half, ir + half, ol + half, orr + half, N - half, 64);
    float dm = fmaxf(hbt_max_abs_diff(ol, ref, N), hbt_max_abs_diff(orr, refr, N));
    hbt_check(dm == 0.0f && hbt_all_finite(ol, N), "audio after %d rejected loads == untouched reference board, bit-exact (max diff %.3g)",
              nb_nam + nb_wav + 6, dm);
    /* project reload with a missing file: slot cleared, path kept and shown as Missing, built-in engine plays */
    int rm = hb_board_load_asset(b, 0, HB_ASSET_NAM, TP_MISSING, 1, err, sizeof err);
    hb_board_settle(b);
    hb_board_collect_assets(b);
    const char *mn = hb_board_asset_name(b, 0, HB_ASSET_NAM);
    run_board(b, il, ir, o2, o2r, N, 64);
    hb_board *eb = rig_board(HB_PEDAL_NAM_RIG, 0);
    load_ok(eb, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    run_board(eb, il, ir, ref, refr, N, 64);
    hb_board_free(eb);
    float rmiss = hbt_residual_db(o2, ref, N);
    hbt_check(rm != 0 && b->ast_act[HB_ASSET_NAM][0] == NULL && b->ast_act[HB_ASSET_IR][0] == keep_i && strncmp(mn, "Missing: ", 9) == 0
              && strcmp(hb_board_asset_path(b, 0, HB_ASSET_NAM), TP_MISSING) == 0 && assets_clean(b) && hbt_all_finite(o2, N) && rmiss <= LIM_ASSET_BLOCK_DB,
              "missing .nam on project reload: \"%s\", path kept, model slot cleared (old model retired + collected), IR kept; plays the built-in engine (residual %.1f dB <= %.0f)",
              mn, rmiss, LIM_ASSET_BLOCK_DB);
    hb_board_free(rb);
    hb_board_free(b);
  }

  /* ---- (d) unload / reload / collect ---- */
  {
    b = rig_board(HB_PEDAL_NAM_RIG, 0);
    load_ok(b, 0, HB_ASSET_NAM, TP_WN, err, sizeof err);
    void *first = b->ast_act[HB_ASSET_NAM][0];
    int r = hb_board_load_asset(b, 0, HB_ASSET_NAM, TP_LIN, 0, err, sizeof err);
    run_board(b, il, ir, ol, orr, SEC(0.1), 128); /* audio side takes the Linear model, retires the WaveNet */
    void *second = b->ast_act[HB_ASSET_NAM][0];
    int retired = b->ast_ret[HB_ASSET_NAM][0] == first;
    hb_board_collect_assets(b);
    hbt_check(r == 0 && second && second != first && retired && assets_clean(b) && strcmp(hb_board_asset_name(b, 0, HB_ASSET_NAM), TP_NAME_LIN) == 0,
              "reload: new model taken while playing, old one retired (%s) then freed by hb_board_collect_assets (pending/retired all clear)", retired ? "yes" : "NO");
    int ru = hb_board_load_asset(b, 0, HB_ASSET_NAM, NULL, 0, err, sizeof err), ru2 = hb_board_load_asset(b, 0, HB_ASSET_IR, "", 0, err, sizeof err);
    int cleared_names = !hb_board_asset_name(b, 0, HB_ASSET_NAM)[0] && !hb_board_asset_path(b, 0, HB_ASSET_NAM)[0] && !hb_board_asset_path(b, 0, HB_ASSET_IR)[0];
    run_board(b, il, ir, ol, orr, SEC(0.1), 128);
    int gone = b->ast_act[HB_ASSET_NAM][0] == NULL && b->ast_act[HB_ASSET_IR][0] == NULL && b->ast_ret[HB_ASSET_NAM][0] == second;
    hb_board_collect_assets(b);
    hbt_check(ru == 0 && ru2 == 0 && cleared_names && gone && assets_clean(b) && hbt_all_finite(ol, SEC(0.1)),
              "unload (NULL / \"\" path): names + paths cleared, audio side drops both assets, collect frees the retired model");
    /* publishing twice before the audio side runs: the never-taken pending asset is freed, the newest wins */
    hb_board_load_asset(b, 0, HB_ASSET_NAM, TP_WN, 0, err, sizeof err);
    int r3 = hb_board_load_asset(b, 0, HB_ASSET_NAM, TP_LIN, 0, err, sizeof err);
    hb_board_settle(b);
    const struct hb_nam_model *nm = (const struct hb_nam_model *)b->ast_act[HB_ASSET_NAM][0];
    hbt_check(r3 == 0 && nm && nm->arch == HB_NAM_LINEAR && assets_clean(b), "double publish before a tick: newest model (Linear) wins, nothing left pending");
    /* stress: 60 load/unload cycles of both kinds on two slots while playing in 256-sample chunks, collecting each time */
    hb_board_set_slot_pedal(b, 2, HB_PEDAL_NAM_RIG); hb_board_settle(b);
    const char *cyc_n[3] = {TP_WN, TP_LIN, NULL}, *cyc_i[3] = {TP_IR, NULL, TP_IR441};
    int fin = 1, errs = 0, pos = 0;
    for (int c = 0; c < 60; c++) {
      int s = (c & 1) ? 2 : 0;
      if (hb_board_load_asset(b, s, HB_ASSET_NAM, cyc_n[c % 3], 0, err, sizeof err) != 0) errs++;
      if (hb_board_load_asset(b, s, HB_ASSET_IR, cyc_i[(c / 2) % 3], 0, err, sizeof err) != 0) errs++;
      if (c % 7 == 3) hb_board_load_asset(b, s, HB_ASSET_NAM, TP_BAD[c % 6], 0, err, sizeof err); /* failures mixed in */
      for (int k = 0; k < 8; k++, pos = (pos + 256) % (N - 256)) {
        run_board(b, il + pos, ir + pos, ol, orr, 256, 256);
        if (!hbt_all_finite(ol, 256) || !hbt_all_finite(orr, 256)) fin = 0;
      }
      hb_board_collect_assets(b);
    }
    hb_board_load_asset(b, 0, HB_ASSET_NAM, NULL, 0, err, sizeof err); hb_board_load_asset(b, 0, HB_ASSET_IR, NULL, 0, err, sizeof err);
    hb_board_load_asset(b, 2, HB_ASSET_NAM, NULL, 0, err, sizeof err); hb_board_load_asset(b, 2, HB_ASSET_IR, NULL, 0, err, sizeof err);
    hb_board_settle(b);
    hb_board_collect_assets(b);
    int empty = 1;
    for (int k = 0; k < HB_NUM_ASSET_KINDS; k++) for (int s = 0; s < HB_NUM_SLOTS; s++) if (b->ast_act[k][s]) empty = 0;
    hbt_check(fin && errs == 0 && empty && assets_clean(b),
              "60 load/unload cycles x 2 kinds x 2 slots while playing (+ mixed-in failures): finite, every valid load ok, all pending/active/retired clear at the end");
    hb_board_free(b); /* frees anything left (none expected) */
  }

  /* ---- (e) clearFile mid-stream (Iteration 5): the bridge's clearFile = hb_board_load_asset(slot, kind, "", ...).
     Clearing the .nam then the IR while playing crossfades back to the built-in engine + cab without a click,
     names/paths clear, the retired assets are freed, and the board then matches one that never loaded a file. ---- */
  {
    const int M = SEC(1.2), BS = 48, W = SEC(0.1), Tn = SEC(0.3), Ti = SEC(0.6);
    float *x = A(M), *y = A(M), *yr = A(M), *e = A(M), *er = A(M), *hy = A(M);
    hbt_gen_sine(x, NULL, M, SR, 110.0f, 0.3f);
    hb_board *eb = rig_board(HB_PEDAL_NAM_RIG, 0); /* never loaded a file */
    run_board(eb, x, x, e, er, M, BS);
    hb_board_free(eb);
    b = rig_board(HB_PEDAL_NAM_RIG, 0);
    int l1 = load_ok(b, 0, HB_ASSET_NAM, TP_WN, err, sizeof err), l2 = load_ok(b, 0, HB_ASSET_IR, TP_IR, err, sizeof err);
    int rn = -1, ri = -1, cleared_n = 0, cleared_i = 0;
    for (int o = 0; o < M; o += BS) {
      if (o == Tn) { rn = hb_board_load_asset(b, 0, HB_ASSET_NAM, "", 0, err, sizeof err);
                     cleared_n = !hb_board_asset_name(b, 0, HB_ASSET_NAM)[0] && !hb_board_asset_path(b, 0, HB_ASSET_NAM)[0]; }
      if (o == Ti) { ri = hb_board_load_asset(b, 0, HB_ASSET_IR, "", 0, err, sizeof err);
                     cleared_i = !hb_board_asset_name(b, 0, HB_ASSET_IR)[0] && !hb_board_asset_path(b, 0, HB_ASSET_IR)[0]; }
      int c = o + BS <= M ? BS : M - o;
      hb_board_process(b, x + o, x + o, y + o, yr + o, (uint32_t)c);
      if (o == Tn || o == Ti) hb_board_collect_assets(b); /* main thread collects after the hand-off, like the GUI timer */
    }
    hb_board_collect_assets(b);
    int none = b->ast_act[HB_ASSET_NAM][0] == NULL && b->ast_act[HB_ASSET_IR][0] == NULL && assets_clean(b);
    hbt_check(l1 == 0 && l2 == 0 && rn == 0 && ri == 0 && cleared_n && cleared_i && none,
              "clearFile .nam then IR while playing: both return ok, names + paths cleared, active slot empty, retired assets freed");
    float stp[2], lims[2];
    for (int k = 0; k < 2; k++) {
      int T = k ? Ti : Tn;
      float bf = hbt_max_jump(y + T - W, W), af = hbt_max_jump(y + T + SEC(0.2) - W, W);
      lims[k] = LIM_CLICK_RATIO * (bf > af ? bf : af) + 0.01f;
      stp[k] = fmaxf(hbt_max_jump(y + T - 1, W), hbt_max_jump(yr + T - 1, W));
    }
    /* teeth: a hard switch from the loaded rig to the built-in rig at the largest difference near Tn is flagged */
    int th = Tn - 400; float md = 0.0f;
    for (int i = Tn - 400; i < Tn; i++) if (fabsf(y[i] - e[i]) > md) { md = fabsf(y[i] - e[i]); th = i; }
    for (int i = 0; i < M; i++) hy[i] = i < th ? y[i] : e[i];
    float hbf = hbt_max_jump(y + Tn - W, W), haf = hbt_max_jump(e + Tn - W, W);
    float hlim = LIM_CLICK_RATIO * (hbf > haf ? hbf : haf) + 0.01f, hard = hbt_max_jump(hy + th - 1, W);
    hbt_check(hard > hlim, "clearFile click metric has teeth: a hard loaded->built-in switch IS flagged (step %.4f > limit %.4f)", hard, hlim);
    hbt_check(stp[1] <= lims[1] && hbt_all_finite(y, M) && hbt_all_finite(yr, M),
              "clearFile IR -> built-in cab crossfade is click-free (max step %.4f <= %.4f)", stp[1], lims[1]);
    /* Iteration 6: the cold-start transient after clearing the .nam (Iteration 5 KNOWN ISSUE: 1.58x the click limit) is
       fixed in src/, so it is now a locked click check with the same 1.25x rule and the same teeth check as above. */
    hbt_check(stp[0] <= lims[0] && hbt_all_finite(y, M) && hbt_all_finite(yr, M),
              "clearFile .nam -> built-in amp crossfade is click-free (max step %.4f <= %.4f, %.2f x)", stp[0], lims[0], stp[0] / lims[0]);
    float tail = fmaxf(hbt_residual_db(e + M - W, y + M - W, W), hbt_residual_db(er + M - W, yr + M - W, W));
    hbt_check(tail <= LIM_PICKUP_SETTLE_DB, "after clearFile the rig lands on a board that never loaded a file (tail residual %.1f dB <= %.0f dB settle limit)",
              tail, LIM_PICKUP_SETTLE_DB);
    hb_board_free(b);
    free(x); free(y); free(yr); free(e); free(er); free(hy);
  }

  remove(TP_WN); remove(TP_LIN); remove(TP_IR); remove(TP_IR441);
  for (size_t i = 0; i < sizeof TP_BAD / sizeof *TP_BAD; i++) remove(TP_BAD[i]);
  for (size_t i = 0; i < sizeof TP_BADW / sizeof *TP_BADW; i++) remove(TP_BADW[i]);
  free(il); free(ir); free(ref); free(refr); free(ol); free(orr); free(o2); free(o2r); free(dry); free(dryr); free(wn_out);
}

/* ------------------------------------------------------------------ */
/* Iteration 7: expression pedal. The mapped knob (Cry Wah Treadle, Whammy Pedal, Leslie Speed,
 * Slow Gear Attack) follows hb_board_set_expression. -1 gives the front-panel knob back.
 * Limits are the existing ones: audible difference LIM_PROCESSED_DB, click LIM_CLICK_RATIO,
 * block-size LIM_ASSET_BLOCK_DB, level LIM_NONSILENT_DB / LIM_PEAK_DEFAULT. */
static hb_board *expr_board(int pedal, int engine, int knob, float panel) {
  hb_board *b = single_pedal_board(pedal, engine, 0);
  hb_board_set_knob(b, 0, knob, panel);
  hb_board_settle(b);
  return b;
}

static void test_expression(void) {
  printf("\n[expression pedal: hb_board_set_expression on cry_wah / pitch_wham / rotary_cab / slow_gear]\n");
  const float PANEL = 0.22f; /* front-panel value, distinct from both heel and toe */
  /* Guitar picks land on a 0.5 s grid. Expression steps sit between picks so the click
   * window measures the glide, not the pick transient. */
  const int N = SEC(1.65), LEAD = N - SEC(0.40);
  const int BS_N = SEC(0.50);
  float *il = A(N), *ir = A(N), *heel = A(N), *heelr = A(N), *toe = A(N), *toer = A(N);
  float *y = A(N), *yr = A(N), *bl = A(BS_N), *blr = A(BS_N), *ref = A(BS_N), *refr = A(BS_N);
  hbt_gen_guitar(il, ir, N, SR);

  const struct { int pedal, engine, knob; const char *what; } cases[4] = {
    { HB_PEDAL_CRY_WAH, 1, 3, "cry_wah Classic Vocal" },
    { HB_PEDAL_PITCH_WHAM, 0, 0, "pitch_wham" },
    { HB_PEDAL_ROTARY_CAB, 0, 0, "rotary_cab" },
    { HB_PEDAL_SLOW_GEAR, 0, 1, "slow_gear" },
  };
  hbt_check(hb_pedal_get(HB_PEDAL_CRY_WAH) && strcmp(hb_pedal_get(HB_PEDAL_CRY_WAH)->engine_names[1], "Classic Vocal") == 0,
            "cry_wah engine 1 is Classic Vocal");

  for (int ci = 0; ci < 4; ci++) {
    int pedal = cases[ci].pedal, engine = cases[ci].engine, knob = cases[ci].knob;
    const char *what = cases[ci].what;
    hbt_check(hb_pedal_expr_knob(pedal) == knob, "%s expression knob is k%d", what, knob);

    hb_board *bh = expr_board(pedal, engine, knob, PANEL);
    hb_board_set_expression(bh, 0.1f);
    run_board(bh, il, ir, heel, heelr, N, 64);
    float ks_heel = bh->slot[0].ks[knob];
    hb_board_free(bh);
    hb_board *bt = expr_board(pedal, engine, knob, PANEL);
    hb_board_set_expression(bt, 0.9f);
    run_board(bt, il, ir, toe, toer, N, 64);
    float ks_toe = bt->slot[0].ks[knob];
    hb_board_free(bt);

    /* Compare once the knob glide has landed (~0.2 s) and, for Slow Gear, before a long
     * Attack swell has finished and both settings sit fully open. */
    const int MOD_I = SEC(0.28), MOD_N = SEC(0.55);
    int fin = hbt_all_finite(heel, N) && hbt_all_finite(heelr, N) && hbt_all_finite(toe, N) && hbt_all_finite(toer, N);
    float pk = fmaxf(fmaxf(hbt_peak(heel, N), hbt_peak(heelr, N)), fmaxf(hbt_peak(toe, N), hbt_peak(toer, N)));
    float rms = fmaxf(fmaxf(hbt_rms(heel + MOD_I, MOD_N), hbt_rms(heelr + MOD_I, MOD_N)),
                      fmaxf(hbt_rms(toe + MOD_I, MOD_N), hbt_rms(toer + MOD_I, MOD_N)));
    float rd = fmaxf(hbt_residual_db(heel + MOD_I, toe + MOD_I, MOD_N), hbt_residual_db(heelr + MOD_I, toer + MOD_I, MOD_N));
    hbt_check(fin && hbt_db(rms) > LIM_NONSILENT_DB && pk < LIM_PEAK_DEFAULT,
              "%s expression 0.1 and 0.9: finite, louder tail %.1f dBFS (> %.0f), peak %.2f (< %.1f)%s",
              what, hbt_db(rms), LIM_NONSILENT_DB, pk, LIM_PEAK_DEFAULT, fin ? "" : " NON-FINITE");
    hbt_check(rd > LIM_PROCESSED_DB && fabsf(ks_heel - 0.1f) < 1e-3f && fabsf(ks_toe - 0.9f) < 1e-3f,
              "%s expression 0.1 vs 0.9 measurably modulates (tail residual %.1f dB > %.0f, ks %.3f / %.3f)",
              what, rd, LIM_PROCESSED_DB, ks_heel, ks_toe);

    /* Live sweep: 0.1 landed, jump to 0.9 (click-free), panel move is ignored, -1 returns the panel. */
    const int T_UP = SEC(0.35), T_HOLD = SEC(0.70), T_OFF = SEC(1.20), W = SEC(0.10);
    hb_board *b = expr_board(pedal, engine, knob, PANEL);
    hb_board_set_expression(b, 0.1f);
    run_board(b, il, ir, y, yr, T_UP, 64);
    hb_board_set_expression(b, 0.9f);
    run_board(b, il + T_UP, ir + T_UP, y + T_UP, yr + T_UP, T_HOLD - T_UP, 64);
    hb_board_set_knob(b, 0, knob, 0.80f); /* front panel moves while the pedal is still held */
    run_board(b, il + T_HOLD, ir + T_HOLD, y + T_HOLD, yr + T_HOLD, T_OFF - T_HOLD, 64);
    float ks_held = b->slot[0].ks[knob];
    float saved = b->p[hb_slot_pid(0, HB_SP_K1 + knob)];
    float tel_held = hb_board_expression(b);
    hb_board_set_expression(b, -1.0f);
    run_board(b, il + T_OFF, ir + T_OFF, y + T_OFF, yr + T_OFF, N - T_OFF, 64);
    float ks_back = b->slot[0].ks[knob];
    float tel_back = hb_board_expression(b);
    int sweep_fin = hbt_all_finite(y, N) && hbt_all_finite(yr, N);
    float b1 = hbt_max_jump(y + T_UP - W, W), t1 = hbt_max_jump(y + T_UP - 1, W), a1 = hbt_max_jump(y + T_HOLD - W, W);
    float r1 = b1 > a1 ? b1 : a1, lim1 = LIM_CLICK_RATIO * r1 + 0.01f;
    float b2 = hbt_max_jump(y + T_OFF - W, W), t2 = hbt_max_jump(y + T_OFF - 1, W), a2 = hbt_max_jump(y + N - W, W);
    float r2 = b2 > a2 ? b2 : a2, lim2 = LIM_CLICK_RATIO * r2 + 0.01f;
    hbt_check(sweep_fin && t1 <= lim1, "%s expression 0.1 -> 0.9 is click-free (max step %.4f <= %.4f)%s",
              what, t1, lim1, sweep_fin ? "" : " NON-FINITE");
    hbt_check(fabsf(ks_held - 0.9f) < 1e-3f && fabsf(saved - 0.80f) < 1e-4f && fabsf(tel_held - 0.9f) < 1e-3f,
              "%s expression holds the knob at 0.9 while the front panel is 0.80 (ks %.4f, saved %.4f, expr %.4f)",
              what, ks_held, saved, tel_held);
    hbt_check(sweep_fin && t2 <= lim2, "%s expression -1 handback is click-free (max step %.4f <= %.4f)", what, t2, lim2);
    hbt_check(fabsf(ks_back - 0.80f) < 1e-3f && tel_back < 0.0f,
              "%s expression -1 hands control back to the front-panel knob (ks %.4f, want 0.800, expr %.3f)",
              what, ks_back, tel_back);
    hb_board_free(b);

    if (pedal == HB_PEDAL_CRY_WAH) {
      int th = LEAD, from, hw = SEC(0.05);
      float md = 0.0f;
      for (int i = LEAD; i < N; i++) { float d = fabsf(heel[i] - toe[i]); if (d > md) { md = d; th = i; } }
      float *hy = A(N);
      for (int i = 0; i < N; i++) hy[i] = i < th ? heel[i] : toe[i];
      from = th - 1;
      if (from < 1) from = 1;
      if (from + hw > N) from = N - hw;
      float hard = hbt_max_jump(hy + from, hw);
      float hs0 = hbt_max_jump(heel + from, hw), hs1 = hbt_max_jump(toe + from, hw);
      float href = hs0 > hs1 ? hs0 : hs1, hlim = LIM_CLICK_RATIO * href + 0.01f;
      hbt_check(hard > hlim, "cry_wah expression click metric has teeth: a hard 0.1->0.9 jump IS flagged (step %.4f > limit %.4f)",
                hard, hlim);
      free(hy);
    }

    /* Block-size invariance with expression held at 0.65 (not the front-panel 0.22). */
    {
      const int bss[3] = {1, 17, 512};
      float worst = -300.0f; int wbs = 0;
      hb_board *r0 = expr_board(pedal, engine, knob, PANEL);
      hb_board_set_expression(r0, 0.65f);
      run_board(r0, il, ir, ref, refr, BS_N, 64);
      hb_board_free(r0);
      for (int i = 0; i < 3; i++) {
        hb_board *bb = expr_board(pedal, engine, knob, PANEL);
        hb_board_set_expression(bb, 0.65f);
        run_board(bb, il, ir, bl, blr, BS_N, bss[i]);
        float rsd = fmaxf(hbt_residual_db(ref, bl, BS_N), hbt_residual_db(refr, blr, BS_N));
        if (rsd > worst) { worst = rsd; wbs = bss[i]; }
        hb_board_free(bb);
      }
      hbt_check(worst <= LIM_ASSET_BLOCK_DB, "%s expression active: block sizes 1/17/512 vs 64 residual <= %.0f dB (worst %.1f dB @ %d)",
                what, LIM_ASSET_BLOCK_DB, worst, wbs);
    }
  }

  /* A block with no expression knob keeps its front-panel value. */
  {
    hb_board *s = expr_board(HB_PEDAL_SCREAMER_808, 0, 0, PANEL);
    hb_board_set_expression(s, 0.9f);
    run_board(s, il, ir, y, yr, SEC(0.40), 64);
    hbt_check(hb_pedal_expr_knob(HB_PEDAL_SCREAMER_808) < 0 && fabsf(s->slot[0].ks[0] - PANEL) < 1e-3f
              && fabsf(hb_board_expression(s) - 0.9f) < 1e-3f,
              "expression does not move a block with no expression knob (screamer ks %.4f, expr %.3f)",
              s->slot[0].ks[0], hb_board_expression(s));
    hb_board_free(s);
  }

  free(il); free(ir); free(heel); free(heelr); free(toe); free(toer); free(y); free(yr);
  free(bl); free(blr); free(ref); free(refr);
}

int main(void) {
  printf("HypnoBoard DSP unit tests (%d pedals, %d board presets)\n", hb_pedal_count(), hb_board_preset_count());
  test_registry();
  test_wet_output();
  test_raw_extremes();
  test_board_extremes();
  test_denormals();
  test_smoothing();
  test_presets();
  test_pickups();
  test_amp_cabs();
  test_preset_headroom();
  test_tuner_mute();
  test_board_ops();
  test_loaded_assets();
  test_expression();
  return hbt_summary("HB_DSP");
}
