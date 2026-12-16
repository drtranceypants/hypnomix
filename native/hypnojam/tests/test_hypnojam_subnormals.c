/*
 * HypnoJam Subnormal / Denormal & Non-Finite Immunity Test (Isolated SHM).
 * Exercises hx_hypnojam_clap.c while CONNECTED to a temporary isolated SHM segment
 * feeding float32 subnormals (1e-41f), NaN, +/-Inf, normal audio, and underruns
 * across 44.1/48/88.2/96/176.4/192 kHz, plus daemon disconnect fade-out.
 * Never touches /hypnomix_mrt3_v1.
 */
#include <assert.h>
#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

#include "hx_hypnojam_clap.c"

static uint32_t empty_in_size(const clap_input_events_t *list) { (void)list; return 0; }
static const clap_event_header_t *empty_in_get(const clap_input_events_t *list, uint32_t i) {
  (void)list; (void)i; return NULL;
}
static bool out_noop(const clap_output_events_t *list, const clap_event_header_t *ev) {
  (void)list; (void)ev; return true;
}
static const void *host_get_ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static void host_noop(const clap_host_t *h) { (void)h; }

static void assert_no_subnormal_or_nonfinite(const float *buf, uint32_t n, const char *ctx) {
  for (uint32_t i = 0; i < n; ++i) {
    int c = fpclassify(buf[i]);
    if (c == FP_SUBNORMAL || c == FP_NAN || c == FP_INFINITE) {
      fprintf(stderr, "FAIL %s sample[%u] = %.6e (fpclassify=%d)\n", ctx, i, buf[i], c);
      abort();
    }
  }
}

int main(void) {
  char shm_name[64];
  snprintf(shm_name, sizeof shm_name, "/hx_mrt3_test_%d", (int)getpid());
  shm_unlink(shm_name);

  int fd = shm_open(shm_name, O_CREAT | O_RDWR, 0600);
  assert(fd >= 0);
  assert(ftruncate(fd, (off_t)sizeof(hx_mrt3_shm_t)) == 0);
  hx_mrt3_shm_t *shm = (hx_mrt3_shm_t *)mmap(NULL, sizeof(hx_mrt3_shm_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  assert(shm != MAP_FAILED);
  hx_mrt3_shm_init_defaults(shm);
  HX_STORE_RLX(shm->daemon_state, HX_MRT3_STATE_RUNNING);
  HX_STORE_RLX(shm->daemon_heartbeat, 1u);

  assert(setenv("HYPNOMIX_MRT3_SHM", shm_name, 1) == 0);

  clap_host_t host;
  memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION;
  host.name = "SubnormTestHost";
  host.get_extension = host_get_ext;
  host.request_restart = host_noop;
  host.request_process = host_noop;
  host.request_callback = host_noop;

  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  assert(fac != NULL);
  const clap_plugin_t *plug = fac->create_plugin(fac, &host, kDesc.id);
  assert(plug != NULL);
  assert(plug->init(plug));

  hx_jam_plug_t *hp = (hx_jam_plug_t *)plug->plugin_data;
  hp->p[P_DRY_MIX] = 0.5f;
  hp->p[P_WET_MIX] = 1.0f;

  clap_input_events_t in_ev = {NULL, empty_in_size, empty_in_get};
  clap_output_events_t out_ev = {NULL, out_noop};

  const double rates[6] = {44100.0, 48000.0, 88200.0, 96000.0, 176400.0, 192000.0};
  const float sub = 1.0e-41f; /* IEEE-754 float32 subnormal */
  assert(fpclassify(sub) == FP_SUBNORMAL);

  for (int r = 0; r < 6; ++r) {
    assert(plug->activate(plug, rates[r], 64, 512));
    assert(hp->shm != NULL);

    float inL[512], inR[512], outL[512], outR[512];
    float *inPtrs[2] = {inL, inR};
    float *outPtrs[2] = {outL, outR};
    clap_audio_buffer_t inBuf = {inPtrs, NULL, 2, 0, 0};
    clap_audio_buffer_t outBuf = {outPtrs, NULL, 2, 0, 0};
    clap_process_t pr;
    memset(&pr, 0, sizeof pr);
    pr.frames_count = 512;
    pr.audio_inputs = &inBuf;
    pr.audio_inputs_count = 1;
    pr.audio_outputs = &outBuf;
    pr.audio_outputs_count = 1;
    pr.in_events = &in_ev;
    pr.out_events = &out_ev;

    /* Feed pathological SHM outputs: subnormals, NaN, +/-Inf, normal audio, then underrun decay */
    float feedL[512], feedR[512];
    for (int i = 0; i < 512; ++i) {
      inL[i] = (i % 4 == 0) ? sub : 0.0f;
      inR[i] = (i % 5 == 0) ? -sub : 0.0f;
      feedL[i] = (i == 10) ? NAN : (i == 11 ? INFINITY : (i == 12 ? -INFINITY : (i < 128 ? sub : 0.25f)));
      feedR[i] = (i < 128) ? -sub : -0.25f;
    }
    inL[20] = NAN;
    inR[21] = INFINITY;

    for (int blk = 0; blk < 20; ++blk) {
      HX_FETCH_ADD(shm->daemon_heartbeat, 1u);
      if (blk < 4) {
        hx_mrt3_ring_write(shm->out_L, shm->out_R, &shm->out_write, &shm->out_read, feedL, feedR, 512);
      }
      /* blocks 4..19 exercise underrun 0.98f decay at 44.1k/96k! */
      assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
      assert_no_subnormal_or_nonfinite(outL, 512, "connected-L");
      assert_no_subnormal_or_nonfinite(outR, 512, "connected-R");
    }

    /* Now stop daemon and run 400 blocks so wet_env decays completely toward 0.0f */
    HX_STORE_RLX(shm->daemon_state, HX_MRT3_STATE_STOPPED);
    for (int blk = 0; blk < 400; ++blk) {
      assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
      assert_no_subnormal_or_nonfinite(outL, 512, "fadeout-L");
      assert_no_subnormal_or_nonfinite(outR, 512, "fadeout-R");
    }
    assert(hp->wet_env == 0.0f);
    HX_STORE_RLX(shm->daemon_state, HX_MRT3_STATE_RUNNING);
    plug->deactivate(plug);
  }

  plug->destroy(plug);
  munmap(shm, sizeof(hx_mrt3_shm_t));
  close(fd);
  shm_unlink(shm_name);
  printf("[PASS] test_hypnojam_subnormals: ZERO subnormals/NaN/Inf across 44.1/48/88.2/96/176.4/192 kHz (connected + underrun + fadeout)\n");
  return 0;
}
