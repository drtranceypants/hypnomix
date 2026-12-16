/*
 * HypnoBoard — Live-Mode Performance & Zero-Latency Gate (LOCKED; see native/README.md).
 *
 *  1. Zero latency: hb_board_latency_samples() == 0 in Live, HQ 2x and HQ 4x; impulse peak at
 *     sample 0 through the empty board, Bypass All and every bypassed pedal; in LIVE mode every drive /
 *     EQ-filter / dynamics / tremolo / phaser pedal responds at sample 0 (no lookahead, no buffering)
 *     at quasi-linear and driven levels; HQ 2x/4x min-phase oversampling peaks within 16 samples.
 *  2. Real-time CPU: full 12-pedal board at 48 kHz / 64-sample buffers (1333.3 us budget) must
 *     stay < 15 % of budget (median of 5 timed runs); prints exact us/block, %CPU, p99, worst.
 *     Also reports per-pedal cost, the 12-pedal board in HQ 4x, and 12 x the heaviest pedal.
 *     Bypassed-sleep check: median of 5 interleaved (bypassed, empty) measurement pairs, same limit.
 *  3. Click-free bypass toggle (every pedal), Bypass All, engine swap, pedal swap/remove, and
 *     drag-and-drop reorder: max sample-to-sample step during the change must not exceed
 *     1.25 x the larger steady-state step (+0.01). The metric is first proven to catch a hard switch.
 *
 *   cc -O3 -Wall -Wextra -Werror -std=c11 -I native/hypnoboard/src -I native/hypnoboard/tests \
 *      native/hypnoboard/tests/test_hb_latency_perf.c -o /tmp/hboard_perf -lm && /tmp/hboard_perf
 *
 * Never loosen a limit to make a change pass: fix the DSP, or ask Nicholas.
 */
#include "hb_board_core.h"
#include "hb_test_util.h"

#define SR 48000.0f
#define BLOCK 64
#define BUDGET_US (1e6 * BLOCK / SR) /* 1333.33 us */
#define LIM_CPU_PCT_LIVE12 (15.0)   /* full 12-pedal Live board, median % of real-time budget */
#define LIM_CPU_PCT_HQ4_12 (60.0)   /* same board in HQ 4x: must still run in real time with headroom */
#define LIM_CPU_PCT_HEAVY12 (60.0)  /* 12 x heaviest pedal (worst case a user can build) */

#define LIM_CLICK_RATIO (1.25f)
#define LIM_HQ_GROUP_DELAY 16       /* samples (0.33 ms): min-phase IIR oversampling filters in HQ 2x/4x */

static float *A(int n) { float *p = (float *)calloc((size_t)n, sizeof(float)); if (!p) exit(2); return p; }
static void run_board(hb_board *b, const float *il, const float *ir, float *ol, float *orr, int n, int bs) {
  for (int o = 0; o < n; o += bs) { int c = (o + bs <= n) ? bs : n - o; hb_board_process(b, il + o, ir + o, ol + o, orr + o, (uint32_t)c); }
}
static int find_preset(const char *needle) {
  for (int i = 0; i < hb_board_preset_count(); i++) if (strstr(hb_board_presets[i].name, needle)) return i;
  return -1;
}
static int active_pedals(const hb_board *b) {
  int n = 0;
  for (int s = 0; s < HB_NUM_SLOTS; s++) if (hb_board_slot_pedal(b, s) && b->p[hb_slot_pid(s, HB_SP_BYPASS)] < 0.5f) n++;
  return n;
}

/* ------------------------------------------------------------------ */
static void test_latency(void) {
  printf("\n[zero latency]\n");
  hb_board *b = hb_board_new(SR);
  int lat[3];
  for (int q = 0; q < 3; q++) { hb_board_set_quality(b, q); hb_board_settle(b); lat[q] = hb_board_latency_samples(b); }
  hbt_check(lat[0] == 0 && lat[1] == 0 && lat[2] == 0, "reported latency Live/HQ2x/HQ4x = %d/%d/%d samples", lat[0], lat[1], lat[2]);
  hb_board_free(b);

  const int N = 4096;
  float *x = A(N), *yl = A(N), *yr = A(N);
  x[0] = 0.5f;
  b = hb_board_new(SR);
  run_board(b, x, x, yl, yr, N, BLOCK);
  hbt_check(hbt_argmax_abs(yl, N) == 0 && yl[0] == 0.5f && hbt_peak(yl + 1, N - 1) == 0.0f, "empty board: impulse out at sample 0, bit-exact");
  hb_board_load_preset(b, find_preset("12-Pedal") >= 0 ? find_preset("12-Pedal") : 0);
  hb_board_set_param(b, HB_P_BYPASS_ALL, 1.0f);
  hb_board_settle(b); hb_board_reset(b);
  run_board(b, x, x, yl, yr, N, BLOCK);
  hbt_check(hbt_argmax_abs(yl, N) == 0 && fabsf(yl[0] - 0.5f) < 1e-6f, "Bypass All on full board: impulse peak at sample 0 (y[0]=%.6f)", yl[0]);
  hb_board_free(b);

  int bad = 0; char what[128] = "";
  for (int p = 1; p <= hb_pedal_count(); p++) {
    b = hb_board_new(SR);
    hb_board_set_slot_pedal(b, 5, p); hb_board_set_deep(b, 5, HB_SP_TRAILS, 0.0f);
    hb_board_set_bypass(b, 5, 1); hb_board_settle(b);
    run_board(b, x, x, yl, yr, N, BLOCK);
    if (hbt_argmax_abs(yl, N) != 0 || yl[0] != 0.5f) { bad++; snprintf(what, sizeof what, "%s peak@%d", hb_pedal_get(p)->id, hbt_argmax_abs(yl, N)); }
    hb_board_free(b);
  }
  hbt_check(bad == 0, "every bypassed pedal: impulse peak at sample 0, bit-exact%s%s", bad ? " — " : "", what);

  /* Live-path pedals: drives, filters, dynamics, tremolo, phaser — respond at sample 0 (no lookahead) */
  const int live[] = {HB_PEDAL_SCREAMER_808, HB_PEDAL_CENTAUR_GOLD, HB_PEDAL_RODENT_PRO, HB_PEDAL_WOOLLY_PI,
                      HB_PEDAL_DYNA_SQUEEZE, HB_PEDAL_CRY_WAH, HB_PEDAL_TREM_TWIN, HB_PEDAL_PHASE_900};
  for (unsigned li = 0; li < sizeof live / sizeof live[0]; li++) {
    const hb_pedal_def *d = hb_pedal_get(live[li]);
    int worst_on = 0, worst_hq_pk = 0, live_pk[2] = {0, 0}; float worst_cen = 0.0f; char wl[64] = "";
    for (int e = 0; e < d->nengines; e++)
      for (int q = 0; q < 3; q++)
        for (int lv = 0; lv < 2; lv++) {
          b = hb_board_new(SR);
          hb_board_set_slot_pedal(b, 0, live[li]); hb_board_set_engine(b, 0, e); hb_board_set_quality(b, q);
          hb_board_settle(b);
          float imp[256] = {0}, iy[256], iyr[256];
          imp[0] = lv ? 0.25f : 0.01f; /* quasi-linear and driven */
          hb_board_process(b, imp, imp, iy, iyr, 256);
          float pk = hbt_peak(iy, 256);
          /* onset = first sample carrying any real response (>= 1e-6 of peak, i.e. -120 dB): a lookahead or
           * buffering delay of even 1 sample would leave y[0] exactly 0 */
          int onset = 0; while (onset < 256 && fabsf(iy[onset]) < 1e-6f * pk) onset++;
          int pki = hbt_argmax_abs(iy, 256);
          double e2 = 0.0, et = 0.0;
          for (int i = 0; i < 256; i++) { e2 += (double)iy[i] * iy[i]; et += (double)i * iy[i] * iy[i]; }
          float cen = e2 > 0.0 ? (float)(et / e2) : 0.0f;
          hb_board_free(b);
          if (q == 0 && onset > worst_on) { worst_on = onset; snprintf(wl, sizeof wl, " (e%d)", e); }
          if (q == 0) live_pk[lv] = pki;
          else if (pki - live_pk[lv] > worst_hq_pk) worst_hq_pk = pki - live_pk[lv];
          if (!lv && q == 0 && cen > worst_cen) worst_cen = cen;
        }
    hbt_check(worst_on == 0, "%-15s LIVE, %d engines x 2 levels: impulse onset at sample %d%s (energy centroid <= %.1f samples from IIR tone shaping)",
              d->id, d->nengines, worst_on, wl, worst_cen);
    hbt_check(worst_hq_pk <= LIM_HQ_GROUP_DELAY, "%-15s HQ 2x/4x: min-phase oversampling moves impulse peak by %d samples vs Live (<= %d, no buffering)",
              d->id, worst_hq_pk, LIM_HQ_GROUP_DELAY);
  }
  free(x); free(yl); free(yr);
}

/* ------------------------------------------------------------------ */
static int cmp_d(const void *a, const void *b) { double x = *(const double *)a, y = *(const double *)b; return (x > y) - (x < y); }

/* returns median us/block over `runs` runs of `blocks` blocks; fills p99/worst from the median run */
static double time_board(hb_board *b, const float *il, const float *ir, int nin, int runs, int blocks, double *p99, double *worst) {
  float ol[BLOCK], orr[BLOCK];
  double *per = (double *)malloc(sizeof(double) * (size_t)blocks);
  double med[16]; double p99s[16], wst[16];
  for (int w = 0; w < (int)(SR / BLOCK); w++) { int o = (w * BLOCK) % (nin - BLOCK); hb_board_process(b, il + o, ir + o, ol, orr, BLOCK); } /* 1 s warm-up */
  for (int r = 0; r < runs; r++) {
    double tot0 = hbt_now_us();
    for (int k = 0; k < blocks; k++) {
      int o = (k * BLOCK) % (nin - BLOCK);
      double t0 = hbt_now_us();
      hb_board_process(b, il + o, ir + o, ol, orr, BLOCK);
      per[k] = hbt_now_us() - t0;
    }
    med[r] = (hbt_now_us() - tot0) / blocks;
    qsort(per, (size_t)blocks, sizeof(double), cmp_d);
    p99s[r] = per[(int)(blocks * 0.99)];
    wst[r] = per[blocks - 1];
  }
  /* median run by mean time */
  int idx[16]; for (int r = 0; r < runs; r++) idx[r] = r;
  for (int i = 0; i < runs; i++) for (int j = i + 1; j < runs; j++) if (med[idx[j]] < med[idx[i]]) { int t = idx[i]; idx[i] = idx[j]; idx[j] = t; }
  int m = idx[runs / 2];
  *p99 = p99s[m]; *worst = wst[m];
  free(per);
  return med[m];
}

static void test_cpu(void) {
  printf("\n[real-time CPU @ 48 kHz / %d-sample buffer, budget %.2f us/block]\n", BLOCK, BUDGET_US);
  const int NIN = (int)(SR * 2.0f);
  const int RUNS = 5, BLOCKS = (int)(SR * 2.0f / BLOCK); /* 5 x 2 s of audio */
  float *il = A(NIN), *ir = A(NIN);
  hbt_gen_guitar(il, ir, NIN, SR);
  double p99, worst, us;

  int mega = find_preset("12-Pedal");
  hbt_check(mega >= 0, "full 12-pedal showcase preset present (index %d)", mega);
  if (mega < 0) mega = hb_board_preset_count() - 1;
  hb_board *b = hb_board_new(SR);
  hb_board_load_preset(b, mega); hb_board_settle(b);
  int act = active_pedals(b);
  hbt_check(act == 12, "\"%s\": %d active (non-bypassed) pedals", hb_board_presets[mega].name, act);
  us = time_board(b, il, ir, NIN, RUNS, BLOCKS, &p99, &worst);
  printf("    LIVE 12-pedal board: %.2f us/block = %.2f%% CPU (p99 %.2f us, worst %.2f us = %.1f%%)\n", us, 100.0 * us / BUDGET_US, p99, worst, 100.0 * worst / BUDGET_US);
  hbt_check(100.0 * us / BUDGET_US < LIM_CPU_PCT_LIVE12, "Live 12-pedal board %.2f us/block = %.2f%% of budget (< %.0f%%)", us, 100.0 * us / BUDGET_US, LIM_CPU_PCT_LIVE12);
  hb_board_set_quality(b, 2); hb_board_settle(b);
  us = time_board(b, il, ir, NIN, RUNS, BLOCKS, &p99, &worst);
  hbt_check(100.0 * us / BUDGET_US < LIM_CPU_PCT_HQ4_12, "HQ 4x 12-pedal board %.2f us/block = %.2f%% of budget (< %.0f%%), p99 %.2f us", us, 100.0 * us / BUDGET_US, LIM_CPU_PCT_HQ4_12, p99);
  hb_board_free(b);

  /* per-pedal cost table (worst engine), find the heaviest */
  printf("    per-pedal cost (worst engine, Live, us/block):\n");
  int heavy = 1, heavy_e = 0; double heavy_us = 0.0;
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    double wu = 0.0; int we = 0;
    for (int e = 0; e < d->nengines; e++) {
      b = hb_board_new(SR);
      hb_board_set_slot_pedal(b, 0, p); hb_board_set_engine(b, 0, e); hb_board_settle(b);
      double u = time_board(b, il, ir, NIN, 3, BLOCKS / 4, &p99, &worst);
      if (u > wu) { wu = u; we = e; }
      hb_board_free(b);
    }
    printf("      %-16s %6.2f us (e%d %s)\n", d->id, wu, we, d->engine_names[we]);
    if (wu > heavy_us) { heavy_us = wu; heavy = p; heavy_e = we; }
  }
  b = hb_board_new(SR);
  for (int s = 0; s < HB_NUM_SLOTS; s++) { hb_board_set_slot_pedal(b, s, heavy); hb_board_set_engine(b, s, heavy_e); }
  hb_board_settle(b);
  us = time_board(b, il, ir, NIN, RUNS, BLOCKS / 2, &p99, &worst);
  hbt_check(100.0 * us / BUDGET_US < LIM_CPU_PCT_HEAVY12, "worst case 12 x %s (e%d): %.2f us/block = %.2f%% of budget (< %.0f%%)",
            hb_pedal_get(heavy)->id, heavy_e, us, 100.0 * us / BUDGET_US, LIM_CPU_PCT_HEAVY12);
  hb_board_free(b);

  /* bypassed pedals must cost ~nothing (sleeping). The limit is unchanged; only the measurement is steadier:
   * SLEEP_REPS interleaved (bypassed, empty) pairs, each an unchanged time_board() median-of-RUNS, and the check
   * uses the median of each side, so one transient macOS load spike (seen at load avg 17) cannot flake it while
   * a real regression (bypassed pedals still processing) shifts every pair and still fails. */
  enum { SLEEP_REPS = 5 };
  double byp_r[SLEEP_REPS], emp_r[SLEEP_REPS];
  hb_board *bb = hb_board_new(SR);
  hb_board_load_preset(bb, mega);
  for (int s = 0; s < HB_NUM_SLOTS; s++) { hb_board_set_bypass(bb, s, 1); hb_board_set_deep(bb, s, HB_SP_TRAILS, 0.0f); }
  hb_board_settle(bb);
  b = hb_board_new(SR);
  for (int r = 0; r < SLEEP_REPS; r++) {
    byp_r[r] = time_board(bb, il, ir, NIN, RUNS, BLOCKS / 2, &p99, &worst);
    emp_r[r] = time_board(b, il, ir, NIN, RUNS, BLOCKS / 2, &p99, &worst);
  }
  hb_board_free(bb);
  hb_board_free(b);
  printf("    bypassed-sleep pairs (us/block, bypassed/empty):");
  for (int r = 0; r < SLEEP_REPS; r++) printf(" %.2f/%.2f", byp_r[r], emp_r[r]);
  printf("\n");
  qsort(byp_r, SLEEP_REPS, sizeof(double), cmp_d);
  qsort(emp_r, SLEEP_REPS, sizeof(double), cmp_d);
  double byp = byp_r[SLEEP_REPS / 2], empty = emp_r[SLEEP_REPS / 2];
  hbt_check(byp < 4.0 * empty + 2.0, "12 bypassed pedals sleep: %.2f us/block vs empty board %.2f us/block (median of %d interleaved pairs)", byp, empty, SLEEP_REPS);
  free(il); free(ir);
}

/* ------------------------------------------------------------------ */
/* click metric: transition window max step vs the larger steady-state step */
/* windows: steady-before [T-WB, T), transition [T-1, T+WT), steady-after [T+WT, T+WT+WB).
 * WB = 0.4 s covers >= 1 LFO period of every modulation pedal at default speed; WT = 0.1 s covers the
 * 5 ms fades plus deferred realization. */
#define WT ((int)(SR * 0.1f))
#define WB ((int)(SR * 0.4f))
static int click_free(const float *y, int T, int W, float *before, float *trans, float *after) {
  (void)W;
  *before = hbt_max_jump(y + T - WB, WB);
  *trans = hbt_max_jump(y + T - 1, WT + 1);
  *after = hbt_max_jump(y + T + WT, WB);
  float ref = *before > *after ? *before : *after;
  return *trans <= LIM_CLICK_RATIO * ref + 0.01f;
}

typedef void (*change_fn)(hb_board *b, int arg);
static void ch_bypass_on(hb_board *b, int s) { hb_board_set_bypass(b, s, 1); }
static void ch_bypass_off(hb_board *b, int s) { hb_board_set_bypass(b, s, 0); }
static void ch_bypass_all(hb_board *b, int on) { hb_board_set_param(b, HB_P_BYPASS_ALL, (float)on); }
static void ch_engine(hb_board *b, int e) { hb_board_set_engine(b, 0, e); }
static void ch_swap(hb_board *b, int p) { hb_board_set_slot_pedal(b, 0, p); }
static void ch_remove(hb_board *b, int s) { hb_board_remove_pedal(b, s); }
static void ch_move(hb_board *b, int ft) { hb_board_move(b, ft >> 8, ft & 255); }

static void render_change(hb_board *b, const float *x, float *y, int N, int T, change_fn f, int arg) {
  float *yr = A(N);
  for (int o = 0; o < N; o += BLOCK) {
    if (o == T && f) f(b, arg);
    hb_board_process(b, x + o, x + o, y + o, yr + o, BLOCK);
  }
  free(yr);
}

static void test_clicks(void) {
  printf("\n[click-free bypass / swap / reorder (5 ms crossfades), max-step metric]\n");
  const int T = 24000 /* 375 x 64 = 0.5 s */, N = T + WT + WB, W = WT;
  float *x = A(N), *y = A(N), *ya = A(N), *yb = A(N), *yh = A(N);
  hbt_gen_sine(x, NULL, N, SR, 110.0f, 0.3f);
  float bf, tr, af;

  /* 0. sensitivity proof: a HARD switch dry -> Centaur clean boost must be flagged by the metric */
  hb_board *b = hb_board_new(SR);
  run_board(b, x, x, ya, yh, N, BLOCK); hb_board_free(b);
  b = hb_board_new(SR);
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_CENTAUR_GOLD); hb_board_set_engine(b, 0, 3); hb_board_set_knob(b, 0, 2, 1.0f);
  hb_board_settle(b);
  run_board(b, x, x, yb, yh, N, BLOCK); hb_board_free(b);
  int Th = T; float bestd = 0.0f;
  for (int i = T - 400; i < T; i++) if (fabsf(yb[i] - ya[i]) > bestd) { bestd = fabsf(yb[i] - ya[i]); Th = i; }
  for (int i = 0; i < N; i++) yh[i] = i < Th ? ya[i] : yb[i];
  int caught = !click_free(yh, Th, W, &bf, &tr, &af);
  hbt_check(caught, "metric sensitivity: hard dry->boost switch IS flagged (step %.4f vs steady %.4f/%.4f)", tr, bf, af);

  /* 1. per-pedal bypass engage + disengage */
  int bad = 0; char what[160] = "";
  for (int p = 1; p <= hb_pedal_count(); p++) {
    for (int dir = 0; dir < 2; dir++) {
      b = hb_board_new(SR);
      hb_board_set_slot_pedal(b, 0, p);
      hb_board_set_bypass(b, 0, dir == 0 ? 1 : 0);
      hb_board_settle(b);
      render_change(b, x, y, N, T, dir == 0 ? ch_bypass_off : ch_bypass_on, 0);
      if (!click_free(y, T, W, &bf, &tr, &af) || !hbt_all_finite(y, N)) {
        bad++; snprintf(what, sizeof what, "%s %s: step %.4f vs %.4f/%.4f", hb_pedal_get(p)->id, dir ? "bypass" : "engage", tr, bf, af);
      }
      hb_board_free(b);
    }
  }
  hbt_check(bad == 0, "bypass engage/disengage click-free on all %d pedals%s%s", hb_pedal_count(), bad ? " — " : "", what);

  /* 2. Bypass All on the full board */
  int mega = find_preset("12-Pedal"); if (mega < 0) mega = 0;
  b = hb_board_new(SR); hb_board_load_preset(b, mega); hb_board_settle(b);
  render_change(b, x, y, N, T, ch_bypass_all, 1);
  int ok = click_free(y, T, W, &bf, &tr, &af);
  hbt_check(ok, "Bypass All toggle on 12-pedal board: step %.4f vs steady %.4f/%.4f", tr, bf, af);
  hb_board_free(b);

  /* 3. engine swap, pedal swap, remove */
  b = hb_board_new(SR); hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808); hb_board_settle(b);
  render_change(b, x, y, N, T, ch_engine, 3);
  hbt_check(click_free(y, T, W, &bf, &tr, &af), "engine swap Screamer JRC4558 -> MOSFET: step %.4f vs %.4f/%.4f", tr, bf, af);
  hb_board_free(b);
  b = hb_board_new(SR); hb_board_set_slot_pedal(b, 0, HB_PEDAL_CENTAUR_GOLD); hb_board_settle(b);
  render_change(b, x, y, N, T, ch_swap, HB_PEDAL_DYNA_SQUEEZE);
  hbt_check(click_free(y, T, W, &bf, &tr, &af), "pedal swap Centaur -> Dyna Squeeze: step %.4f vs %.4f/%.4f", tr, bf, af);
  hb_board_free(b);
  b = hb_board_new(SR); hb_board_set_slot_pedal(b, 0, HB_PEDAL_CENTAUR_GOLD); hb_board_set_engine(b, 0, 3); hb_board_set_knob(b, 0, 2, 1.0f); hb_board_settle(b);
  render_change(b, x, y, N, T, ch_remove, 0);
  hbt_check(click_free(y, T, W, &bf, &tr, &af), "remove boosted pedal mid-stream: step %.4f vs %.4f/%.4f", tr, bf, af);
  hb_board_free(b);

  /* 4. drag-and-drop reorder: Screamer -> Phase 900 becomes Phase 900 -> Screamer (+ cross-row move) */
  const int moves[3][2] = {{0, 1}, {0, 5}, {0, 7}};
  for (int m = 0; m < 3; m++) {
    b = hb_board_new(SR);
    hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808); hb_board_set_knob(b, 0, 0, 0.6f);
    hb_board_set_slot_pedal(b, 1, HB_PEDAL_PHASE_900);
    hb_board_set_slot_pedal(b, 7, HB_PEDAL_TREM_TWIN);
    hb_board_settle(b);
    render_change(b, x, y, N, T, ch_move, (moves[m][0] << 8) | moves[m][1]);
    int ord[HB_NUM_SLOTS]; hb_board_get_order(b, ord);
    int moved = ord[moves[m][1]] == moves[m][0];
    /* teeth: hard switch between the two settled orders at the point of max difference must be flagged */
    hb_board *ra = hb_board_new(SR), *rb = hb_board_new(SR);
    hb_board *rs[2] = {ra, rb};
    for (int k = 0; k < 2; k++) {
      hb_board_set_slot_pedal(rs[k], 0, HB_PEDAL_SCREAMER_808); hb_board_set_knob(rs[k], 0, 0, 0.6f);
      hb_board_set_slot_pedal(rs[k], 1, HB_PEDAL_PHASE_900); hb_board_set_slot_pedal(rs[k], 7, HB_PEDAL_TREM_TWIN);
      if (k) hb_board_move(rs[k], moves[m][0], moves[m][1]);
      hb_board_settle(rs[k]);
    }
    run_board(ra, x, x, ya, yh, N, BLOCK); run_board(rb, x, x, yb, yh, N, BLOCK);
    hb_board_free(ra); hb_board_free(rb);
    float md = 0.0f; int Tm = T;
    for (int i = T - 400; i < T; i++) if (fabsf(ya[i] - yb[i]) > md) { md = fabsf(ya[i] - yb[i]); Tm = i; }
    for (int i = 0; i < N; i++) yh[i] = i < Tm ? ya[i] : yb[i];
    float hb_, ht, ha;
    int teeth = !click_free(yh, Tm, W, &hb_, &ht, &ha);
    hbt_check(moved && click_free(y, T, W, &bf, &tr, &af) && teeth,
              "reorder move %d->%d click-free: step %.4f vs steady %.4f/%.4f (hard-switch would be %.4f%s)",
              moves[m][0], moves[m][1], tr, bf, af, ht, teeth ? ", caught" : " NOT CAUGHT: metric blind");
    hb_board_free(b);
  }
  free(x); free(y); free(ya); free(yb); free(yh);
}

int main(void) {
  printf("HypnoBoard Live-Mode latency, CPU & click gate (%d pedals)\n", hb_pedal_count());
  test_latency();
  test_cpu();
  test_clicks();
  return hbt_summary("HB_LATENCY_PERF");
}
