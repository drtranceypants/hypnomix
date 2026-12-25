/*
 * hx_mrt3_shm.h — Shared-memory IPC contract between HypnoJam (CLAP/VST3/AUv2)
 * and the local hypnomix-mrt3d inference daemon (Magenta RealTime 3 / MLX).
 *
 * Strictly C11 / C++20 compatible, lock-free SPSC audio rings, zero heap allocs.
 */
#ifndef HX_MRT3_SHM_H
#define HX_MRT3_SHM_H

#include <stdint.h>
#include <string.h>

#ifdef __cplusplus
#include <atomic>
#define HX_ATOMIC(T) std::atomic<T>
#define HX_LOAD_ACQ(x) (x).load(std::memory_order_acquire)
#define HX_LOAD_RLX(x) (x).load(std::memory_order_relaxed)
#define HX_STORE_REL(x, v) (x).store((v), std::memory_order_release)
#define HX_STORE_RLX(x, v) (x).store((v), std::memory_order_relaxed)
#define HX_FETCH_ADD(x, v) (x).fetch_add((v), std::memory_order_acq_rel)
#define HX_FENCE_REL() std::atomic_thread_fence(std::memory_order_release)
/* same, on a pointer to the atomic (MSVC's C atomics reject &(*p)) */
#define HX_LOAD_ACQ_P(p) (p)->load(std::memory_order_acquire)
#define HX_LOAD_RLX_P(p) (p)->load(std::memory_order_relaxed)
#define HX_STORE_REL_P(p, v) (p)->store((v), std::memory_order_release)
#else
#include <stdatomic.h>
#define HX_ATOMIC(T) _Atomic(T)
#define HX_LOAD_ACQ(x) atomic_load_explicit(&(x), memory_order_acquire)
#define HX_LOAD_RLX(x) atomic_load_explicit(&(x), memory_order_relaxed)
#define HX_STORE_REL(x, v) atomic_store_explicit(&(x), (v), memory_order_release)
#define HX_STORE_RLX(x, v) atomic_store_explicit(&(x), (v), memory_order_relaxed)
#define HX_FETCH_ADD(x, v) atomic_fetch_add_explicit(&(x), (v), memory_order_acq_rel)
#define HX_FENCE_REL() atomic_thread_fence(memory_order_release)
#define HX_LOAD_ACQ_P(p) atomic_load_explicit((p), memory_order_acquire)
#define HX_LOAD_RLX_P(p) atomic_load_explicit((p), memory_order_relaxed)
#define HX_STORE_REL_P(p, v) atomic_store_explicit((p), (v), memory_order_release)
#endif

#define HX_MRT3_SHM_NAME    "/hypnomix_mrt3_v1"
#define HX_MRT3_MAGIC       0x48584D33u /* "HXM3" */
#define HX_MRT3_VERSION     1u
#define HX_MRT3_SAMPLE_RATE 48000
#define HX_MRT3_RING_CAP    65536u      /* power of two (~1.36s @ 48 kHz) */
#define HX_MRT3_RING_MASK   (HX_MRT3_RING_CAP - 1u)
#define HX_MRT3_PROMPT_MAX  256u

/* Daemon lifecycle state */
enum {
  HX_MRT3_STATE_STOPPED = 0,
  HX_MRT3_STATE_LOADING = 1,
  HX_MRT3_STATE_PRIMING = 2,
  HX_MRT3_STATE_RUNNING = 3,
  HX_MRT3_STATE_ERROR   = 4
};

/* Target role mapping matching MRT3 HelloA2aProcessor::target_role() */
enum {
  HX_MRT3_ROLE_AUTO        = -1,
  HX_MRT3_ROLE_BASS        = 0,
  HX_MRT3_ROLE_DRUMS       = 1,
  HX_MRT3_ROLE_OTHER       = 2,
  HX_MRT3_ROLE_BASS_DRUMS  = 3,
  HX_MRT3_ROLE_BASS_OTHER  = 4,
  HX_MRT3_ROLE_DRUMS_OTHER = 5,
  HX_MRT3_ROLE_ALL         = 6
};

static inline uint32_t hx_f32_to_u32(float f) {
  uint32_t u = 0;
  memcpy(&u, &f, sizeof(u));
  return u;
}

static inline float hx_u32_to_f32(uint32_t u) {
  float f = 0.0f;
  memcpy(&f, &u, sizeof(f));
  return f;
}

typedef struct {
  /* Header */
  uint32_t magic;
  uint32_t version;
  HX_ATOMIC(int32_t)  daemon_pid;
  HX_ATOMIC(int32_t)  daemon_state;
  HX_ATOMIC(uint64_t) daemon_heartbeat; /* incremented ~25 Hz by daemon */
  HX_ATOMIC(uint64_t) plugin_heartbeat; /* incremented by active plugin */

  /* Lock-free SPSC ring: Plugin -> Daemon (48 kHz stereo input) */
  HX_ATOMIC(uint64_t) in_write;
  HX_ATOMIC(uint64_t) in_read;

  /* Lock-free SPSC ring: Daemon -> Plugin (48 kHz stereo accompaniment) */
  HX_ATOMIC(uint64_t) out_write;
  HX_ATOMIC(uint64_t) out_read;

  /* Control parameters (plugin or HTTP server -> daemon) */
  HX_ATOMIC(int32_t)  target_role;           /* -1..6 */
  HX_ATOMIC(uint32_t) cfg_role_bits;         /* float, default 3.6 */
  HX_ATOMIC(uint32_t) cfg_audio_bits;        /* float, default 0.6 */
  HX_ATOMIC(uint32_t) cfg_style_bits;        /* float, default 1.4 */
  HX_ATOMIC(uint32_t) temperature_bits;      /* float, default 1.0 */
  HX_ATOMIC(uint32_t) live_input_style_bits; /* float 0..1, default 0.0 */
  HX_ATOMIC(uint32_t) coarse_style_bits;     /* float -1..1, default 0.0 */
  HX_ATOMIC(uint32_t) fine_style_bits;       /* float -1..1, default 0.0 */
  HX_ATOMIC(uint32_t) io_offset_frames_bits; /* float -2..5, default 1.5 */
  HX_ATOMIC(int32_t)  paused;                /* 0=run, 1=pause */
  HX_ATOMIC(uint32_t) reset_seq;             /* bump to flush rings */

  /* Prompt transfer (odd seq = write in progress, even seq = stable) */
  HX_ATOMIC(uint32_t) prompt_seq;
  char prompt_text[HX_MRT3_PROMPT_MAX];

  /* Telemetry (daemon -> plugin/UI) */
  HX_ATOMIC(uint32_t) frame_ms_bits;
  HX_ATOMIC(uint32_t) busy_ms_bits;
  HX_ATOMIC(int32_t)  text_encoder_status;
  HX_ATOMIC(int32_t)  resync_events;
  HX_ATOMIC(uint64_t) frames_generated;
  char status_msg[256];

  /* Audio ring buffers (48 kHz float32 stereo) */
  float in_L[HX_MRT3_RING_CAP];
  float in_R[HX_MRT3_RING_CAP];
  float out_L[HX_MRT3_RING_CAP];
  float out_R[HX_MRT3_RING_CAP];
} hx_mrt3_shm_t;

static inline void hx_mrt3_shm_init_defaults(hx_mrt3_shm_t *s) {
  memset((void *)s, 0, sizeof(*s));
  s->magic = HX_MRT3_MAGIC;
  s->version = HX_MRT3_VERSION;
  HX_STORE_RLX(s->daemon_state, HX_MRT3_STATE_LOADING);
  HX_STORE_RLX(s->target_role, HX_MRT3_ROLE_BASS);
  HX_STORE_RLX(s->cfg_role_bits, hx_f32_to_u32(3.6f));
  HX_STORE_RLX(s->cfg_audio_bits, hx_f32_to_u32(0.6f));
  HX_STORE_RLX(s->cfg_style_bits, hx_f32_to_u32(1.4f));
  HX_STORE_RLX(s->temperature_bits, hx_f32_to_u32(1.0f));
  HX_STORE_RLX(s->live_input_style_bits, hx_f32_to_u32(0.0f));
  HX_STORE_RLX(s->coarse_style_bits, hx_f32_to_u32(0.0f));
  HX_STORE_RLX(s->fine_style_bits, hx_f32_to_u32(0.0f));
  HX_STORE_RLX(s->io_offset_frames_bits, hx_f32_to_u32(1.5f));
  HX_STORE_RLX(s->paused, 0);
  snprintf(s->prompt_text, HX_MRT3_PROMPT_MAX, "deep analog synth bass");
  HX_STORE_REL(s->prompt_seq, 2u);
}

static inline uint32_t hx_mrt3_ring_write(
    float *buf_L, float *buf_R,
    HX_ATOMIC(uint64_t) *wr_idx, HX_ATOMIC(uint64_t) *rd_idx,
    const float *src_L, const float *src_R, uint32_t count) {
  uint64_t w = HX_LOAD_RLX_P(wr_idx);
  uint64_t r = HX_LOAD_ACQ_P(rd_idx);
  if (w < r || (w - r) >= (uint64_t)HX_MRT3_RING_CAP) return 0u;
  uint64_t avail = (uint64_t)HX_MRT3_RING_CAP - (w - r);
  if (count > avail) count = (uint32_t)avail;
  for (uint32_t i = 0; i < count; ++i) {
    uint32_t pos = (uint32_t)((w + i) & HX_MRT3_RING_MASK);
    buf_L[pos] = src_L[i];
    buf_R[pos] = src_R[i];
  }
  HX_STORE_REL_P(wr_idx, w + count);
  return count;
}

static inline uint32_t hx_mrt3_ring_read(
    const float *buf_L, const float *buf_R,
    HX_ATOMIC(uint64_t) *wr_idx, HX_ATOMIC(uint64_t) *rd_idx,
    float *dst_L, float *dst_R, uint32_t count) {
  uint64_t r = HX_LOAD_RLX_P(rd_idx);
  uint64_t w = HX_LOAD_ACQ_P(wr_idx);
  if (w <= r) return 0u;
  uint64_t avail = w - r;
  if (avail > (uint64_t)HX_MRT3_RING_CAP) avail = (uint64_t)HX_MRT3_RING_CAP;
  if (count > avail) count = (uint32_t)avail;
  for (uint32_t i = 0; i < count; ++i) {
    uint32_t pos = (uint32_t)((r + i) & HX_MRT3_RING_MASK);
    dst_L[i] = buf_L[pos];
    dst_R[i] = buf_R[pos];
  }
  HX_STORE_REL_P(rd_idx, r + count);
  return count;
}

static inline void hx_mrt3_write_prompt(hx_mrt3_shm_t *s, const char *text) {
  uint32_t seq = HX_LOAD_RLX(s->prompt_seq);
  if (seq & 1u) seq++; /* recover if interrupted */
  HX_STORE_RLX(s->prompt_seq, seq + 1u);
  /* seqlock writer: the odd sequence must be visible before any prompt byte */
  HX_FENCE_REL();
  size_t len = strlen(text);
  if (len >= HX_MRT3_PROMPT_MAX) len = HX_MRT3_PROMPT_MAX - 1u;
  memcpy(s->prompt_text, text, len);
  s->prompt_text[len] = '\0';
  HX_STORE_REL(s->prompt_seq, seq + 2u);
}

#endif /* HX_MRT3_SHM_H */
