/*
 * HypnoBoard — Block-Size Invariance Test (LOCKED; see native/README.md).
 *
 * The host buffer size must never change the sound. For every pedal x engine (Live mode, plus
 * HQ 2x / 4x for oversampled pedals), every full-board preset and the parallel-flow board, the
 * output rendered with host blocks of 1, 16, 64, 128, 256 and 512 samples, and with variable
 * (seeded random 1..700) host blocks, must be bit-identical to (or within -90 dB residual of) a
 * single whole-buffer render. Block -1 in the report = the variable-size run.
 * Additionally checks knob automation landing on a 512-aligned boundary.
 *
 *   cc -O3 -Wall -Wextra -Werror -std=c11 -I native/hypnoboard/src -I native/hypnoboard/tests \
 *      native/hypnoboard/tests/test_hb_blocks.c -o /tmp/hboard_blocks -lm && /tmp/hboard_blocks
 *
 * Never loosen the -90 dB limit or swap the test signal to make a change pass: fix the DSP.
 */
#include "hb_board_core.h"
#include "hb_test_util.h"

#define SR 48000.0f
#define N 24576 /* 0.512 s, multiple of 512 */
#define LIM_RESIDUAL_DB (-90.0f)

static const int kSizes[7] = {1, 16, 64, 128, 256, 512, -1}; /* -1 = variable host blocks 1..700 (seeded) */
static float in_l[N], in_r[N], ref_l[N], ref_r[N], tst_l[N], tst_r[N];

typedef void (*setup_fn)(hb_board *b, int a, int c, int d);
typedef void (*automate_fn)(hb_board *b, int pos);

static void render(setup_fn setup, int a, int c, int d, automate_fn au, int bs, float *ol, float *orr) {
  hb_board *b = hb_board_new(SR);
  setup(b, a, c, d);
  hb_board_settle(b);
  hb_board_reset(b);
  if (bs <= 0) {
    if (au) { /* whole-buffer reference still has to honour the automation point: split only there */
      hb_board_process(b, in_l, in_r, ol, orr, N / 2);
      au(b, N / 2);
      hb_board_process(b, in_l + N / 2, in_r + N / 2, ol + N / 2, orr + N / 2, N / 2);
    } else {
      hb_board_process(b, in_l, in_r, ol, orr, N);
    }
  } else {
    uint32_t rs = 0xC0FFEEu;
    for (int o = 0; o < N;) {
      int len = bs;
      if (bs < 0) { rs = rs * 1664525u + 1013904223u; len = 1 + (int)((rs >> 8) % 700u); }
      if (au && o < N / 2 && o + len > N / 2) len = N / 2 - o; /* automation lands at the same sample */
      if (o + len > N) len = N - o;
      if (au && o == N / 2) au(b, o);
      hb_board_process(b, in_l + o, in_r + o, ol + o, orr + o, (uint32_t)len);
      o += len;
    }
  }
  hb_board_free(b);
}

static float worst_residual(setup_fn setup, int a, int c, int d, automate_fn au, int *worst_bs, int *finite) {
  render(setup, a, c, d, au, 0, ref_l, ref_r);
  float worst = -301.0f; *worst_bs = 0;
  *finite = hbt_all_finite(ref_l, N) && hbt_all_finite(ref_r, N);
  for (int s = 0; s < 7; s++) {
    render(setup, a, c, d, au, kSizes[s], tst_l, tst_r);
    if (!hbt_all_finite(tst_l, N) || !hbt_all_finite(tst_r, N)) *finite = 0;
    float rl = hbt_residual_db(ref_l, tst_l, N), rr = hbt_residual_db(ref_r, tst_r, N);
    float r = rl > rr ? rl : rr;
    if (r > worst) { worst = r; *worst_bs = kSizes[s]; }
  }
  return worst;
}

static void setup_pedal(hb_board *b, int pedal, int engine, int quality) {
  hb_board_set_slot_pedal(b, 0, pedal);
  hb_board_set_engine(b, 0, engine);
  hb_board_set_quality(b, quality);
  hb_board_set_deep(b, 0, HB_SP_SPREAD, 0.8f);
}
static void setup_preset(hb_board *b, int idx, int unused1, int unused2) {
  (void)unused1; (void)unused2;
  hb_board_load_preset(b, idx);
}
static void setup_parallel(hb_board *b, int u0, int u1, int u2) {
  (void)u0; (void)u1; (void)u2;
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_SCREAMER_808);
  hb_board_set_slot_pedal(b, 1, HB_PEDAL_CE200_CHORUS);
  hb_board_set_slot_pedal(b, 6, HB_PEDAL_WOOLLY_PI);
  hb_board_set_slot_pedal(b, 7, HB_PEDAL_AZURE_SKY);
  hb_board_set_flow(b, 1);
}
static void setup_drive_delay(hb_board *b, int u0, int u1, int u2) {
  (void)u0; (void)u1; (void)u2;
  hb_board_set_slot_pedal(b, 0, HB_PEDAL_RODENT_PRO);
  hb_board_set_slot_pedal(b, 1, HB_PEDAL_PHASE_900);
  hb_board_set_slot_pedal(b, 2, HB_PEDAL_CARBON_TAPE);
}
static void automate_knobs(hb_board *b, int pos) {
  (void)pos;
  hb_board_set_knob(b, 0, 0, 0.9f);
  hb_board_set_knob(b, 1, 1, 0.1f);
  hb_board_set_knob(b, 2, 0, 0.2f);
}

int main(void) {
  printf("HypnoBoard block-size invariance (blocks 1/16/64/128/256/512/variable vs whole-buffer, limit %.0f dB)\n", LIM_RESIDUAL_DB);
  hbt_gen_guitar(in_l, in_r, N, SR);
  for (int i = 0; i < N; i += 2048) { in_l[i] += 0.6f; in_r[i] -= 0.6f; } /* transients across block edges */

  printf("\n[every pedal x engine, Live + HQ modes]\n");
  for (int p = 1; p <= hb_pedal_count(); p++) {
    const hb_pedal_def *d = hb_pedal_get(p);
    int nq = d->uses_os ? 3 : 1;
    for (int e = 0; e < d->nengines; e++)
      for (int q = 0; q < nq; q++) {
        int wbs, fin;
        float r = worst_residual(setup_pedal, p, e, q, NULL, &wbs, &fin);
        hbt_check(fin && r < LIM_RESIDUAL_DB, "%-15s e%d %-16s %-5s worst residual %7.1f dB (block %d)%s",
                  d->id, e, d->engine_names[e], hb_quality_names[q], r, wbs, fin ? "" : " NON-FINITE");
      }
  }

  printf("\n[every full-board preset]\n");
  for (int i = 0; i < hb_board_preset_count(); i++) {
    int wbs, fin;
    float r = worst_residual(setup_preset, i, 0, 0, NULL, &wbs, &fin);
    hbt_check(fin && r < LIM_RESIDUAL_DB, "preset %2d %-30s worst residual %7.1f dB (block %d)", i, hb_board_presets[i].name, r, wbs);
  }

  printf("\n[flow + automation]\n");
  {
    int wbs, fin;
    float r = worst_residual(setup_parallel, 0, 0, 0, NULL, &wbs, &fin);
    hbt_check(fin && r < LIM_RESIDUAL_DB, "parallel split flow worst residual %.1f dB (block %d)", r, wbs);
    r = worst_residual(setup_drive_delay, 0, 0, 0, automate_knobs, &wbs, &fin);
    hbt_check(fin && r < LIM_RESIDUAL_DB, "knob automation at 512-aligned sample, drive->phaser->delay: worst residual %.1f dB (block %d)", r, wbs);
  }
  return hbt_summary("HB_BLOCKS");
}
