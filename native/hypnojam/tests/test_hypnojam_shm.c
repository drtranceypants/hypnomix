/* Unit test for hx_mrt3_shm.h lock-free ring buffer & seqlock prompt transfer. */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "hx_mrt3_shm.h"

int main(void) {
  hx_mrt3_shm_t *s = (hx_mrt3_shm_t *)calloc(1, sizeof(*s));
  assert(s != NULL);
  hx_mrt3_shm_init_defaults(s);
  assert(s->magic == HX_MRT3_MAGIC);
  assert(s->version == HX_MRT3_VERSION);
  assert(HX_LOAD_RLX(s->target_role) == HX_MRT3_ROLE_BASS);
  assert(fabsf(hx_u32_to_f32(HX_LOAD_RLX(s->cfg_role_bits)) - 3.6f) < 1e-6f);

  /* Write/read wraparound test across HX_MRT3_RING_CAP boundary */
  float wL[1024], wR[1024], rL[1024], rR[1024];
  for (int iter = 0; iter < 200; ++iter) {
    for (int i = 0; i < 1024; ++i) {
      wL[i] = (float)(iter * 1024 + i) * 0.001f;
      wR[i] = -wL[i];
    }
    uint32_t nw = hx_mrt3_ring_write(s->in_L, s->in_R, &s->in_write, &s->in_read, wL, wR, 1024);
    assert(nw == 1024);
    uint32_t nr = hx_mrt3_ring_read(s->in_L, s->in_R, &s->in_write, &s->in_read, rL, rR, 1024);
    assert(nr == 1024);
    for (int i = 0; i < 1024; ++i) {
      assert(rL[i] == wL[i]);
      assert(rR[i] == wR[i]);
    }
  }

  /* Prompt transfer test */
  uint32_t seq0 = HX_LOAD_ACQ(s->prompt_seq);
  hx_mrt3_write_prompt(s, "funky slap electric bass");
  uint32_t seq1 = HX_LOAD_ACQ(s->prompt_seq);
  assert(seq1 == seq0 + 2u);
  assert((seq1 & 1u) == 0u);
  assert(strcmp(s->prompt_text, "funky slap electric bass") == 0);

  free(s);
  printf("test_hypnojam_shm: ALL PASSED\n");
  return 0;
}
