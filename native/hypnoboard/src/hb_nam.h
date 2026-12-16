/*
 * HypnoBoard — Iteration 3: NAM Neural Rig assets.
 *
 *   1. Neural Amp Modeler (.nam) model player: WaveNet (standard / lite / feather / nano and custom layer arrays,
 *      gated or not), LSTM and Linear architectures, run sample by sample (no block buffering, 0 samples latency).
 *   2. Cabinet impulse responses (.wav: 16/24/32-bit PCM, 32/64-bit float, mono or stereo, any sample rate):
 *      resampled to the host rate, truncated to <= HB_IR_MAX taps (~43 ms), run as a direct-form FIR (0 latency).
 *
 * THREADING
 *   main thread : hb_nam_load / hb_ir_load / hb_ir_prepare / hb_asset_free — file I/O, JSON parsing, malloc.
 *   audio thread: hb_nam_run / hb_nam_reset / hb_ir_run — no allocation, no locks, no I/O. Bounded work per sample.
 *   Assets travel to the audio thread through hb_board's atomic pending/active/retired pointers (hb_board_core.h).
 *
 * The .nam format and its weight ordering follow the open-source Neural Amp Modeler core
 * (github.com/sdatkinson/NeuralAmpModelerCore, MIT). Models run at the host sample rate; a model trained at
 * 48 kHz played at 44.1 or 96 kHz is a close approximation, as in most NAM players without resampling.
 */
#ifndef HB_NAM_H
#define HB_NAM_H

#include <stdlib.h>
#include <string.h>
#include "hb_params.h"

#define HB_IR_MAX       2048   /* max FIR taps after resampling (43 ms at 48 kHz) */
#define HB_IR_MAX_SEC   0.0427f
#define HB_ASSET_PATH   1024
#define HB_ASSET_NAME   96
#define HB_NAM_MAX_CH   64     /* widest supported WaveNet layer (channels) */
#define HB_NAM_MAX_FILE (64u * 1024u * 1024u)

enum { HB_ASSET_NAM = 0, HB_ASSET_IR = 1, HB_NUM_ASSET_KINDS = 2 };
enum { HB_NAM_WAVENET = 0, HB_NAM_LSTM, HB_NAM_LINEAR };
enum { HB_ACT_TANH = 0, HB_ACT_RELU, HB_ACT_HARDTANH, HB_ACT_SIGMOID, HB_ACT_FASTTANH, HB_ACT_LEAKY, HB_ACT_IDENTITY };

/* ============================ structures ============================ */
typedef struct {
  int dil, hl;            /* dilation, ring length (power of two) */
  float *hist;            /* [hl][ch] layer-input history (inside the model's state block) */
  float *conv_w, *conv_b; /* conv_w[(k*ch + j)*zc + o], conv_b[zc] */
  float *mix_w;           /* mix_w[c*zc + o] (condition -> z, no bias) */
  float *w11, *b11;       /* w11[j*ch + o], b11[ch] */
} hb_wn_layer;
typedef struct {
  int in, cond, head, ch, K, gated, act, nl, zc;
  float *rech_w;          /* rech_w[j*ch + o] (in -> ch, no bias) */
  float *head_w, *head_b; /* head_w[j*head + o] (ch -> head), head_b[head] or NULL */
  hb_wn_layer *L;
} hb_wn_array;
typedef struct {
  int in, H;
  float *wt;              /* transposed gate weights: wt[j*4H + g], j over [x; h] */
  float *b;               /* [4H] */
  float *xh, *c;          /* state: [in + H] (x then h), [H] (inside the state block) */
} hb_lstm_layer;

struct hb_nam_model {
  int kind;               /* HB_ASSET_NAM */
  char path[HB_ASSET_PATH], name[HB_ASSET_NAME];
  int arch;
  float model_sr;         /* trained rate (0 = unknown) */
  float loud_gain;        /* output normalization to -18 dB loudness (1 if the file has no loudness) */
  float head_scale;
  /* WaveNet */
  int na; hb_wn_array *A;
  float *v, *vn, *z, *head_acc, *head_out, *arr_out; /* scratch vectors */
  /* LSTM */
  int nlstm; hb_lstm_layer *lstm; float *lhw; float lhb; float *gates;
  /* Linear */
  int rf, lhl; float *lin_w; float lin_b; float *lin_hist;
  /* streaming state: one block so a reset is a single memcpy from the pre-warmed snapshot */
  float *state, *state0; size_t nstate;
  uint32_t t, t0;
  /* owned allocations */
  void **own; int nown, cown;
};

struct hb_ir {
  int kind;               /* HB_ASSET_IR */
  char path[HB_ASSET_PATH], name[HB_ASSET_NAME];
  float *src; int src_len; float src_sr; /* original (first 0.25 s, mono) */
  float sr; int len;                     /* prepared rate / taps (0 = not prepared yet) */
  float *rev;                            /* reversed, energy-normalized, faded taps at `sr` */
};

/* ============================ audio-thread inference ============================ */
/* NAM's fast tanh (the NAM plug-in's default for Tanh layers), max abs error ~1e-4 */
static inline float hb_nam_tanh(float x) {
  const float ax = fabsf(x), x2 = x * x;
  return x * (2.45550750702956f + 2.45550750702956f * ax + (0.893229853513558f + 0.821226666969744f * ax) * x2) /
         (2.44506634652299f + (2.44506634652299f + x2) * fabsf(x + 0.814642734961073f * x * ax));
}
static inline float hb_nam_act(int a, float x) {
  switch (a) {
    case HB_ACT_TANH:
    case HB_ACT_FASTTANH: return hb_nam_tanh(x);
    case HB_ACT_RELU:     return x > 0.0f ? x : 0.0f;
    case HB_ACT_HARDTANH: return x < -1.0f ? -1.0f : (x > 1.0f ? 1.0f : x);
    case HB_ACT_SIGMOID:  return 1.0f / (1.0f + expf(-x));
    case HB_ACT_LEAKY:    return x > 0.0f ? x : 0.01f * x;
    default:              return x;
  }
}
static inline float hb_nam_sig(float x) { return 1.0f / (1.0f + expf(-x)); }
/* y[o] += sum_j W[j*no + o] * x[j]  (axpy form: the inner loop is contiguous and vectorizes) */
static inline void hb_nam_gemv(float *y, const float *W, const float *x, int ni, int no) {
  for (int j = 0; j < ni; j++) {
    const float xj = x[j], *w = W + (size_t)j * (size_t)no;
    for (int o = 0; o < no; o++) y[o] += w[o] * xj;
  }
}

static inline float hb_nam_wavenet(struct hb_nam_model *m, float x) {
  const uint32_t t = m->t;
  float cond = x, *in = &cond, *head_in = NULL;
  int in_n = 1;
  for (int a = 0; a < m->na; a++) {
    hb_wn_array *A = &m->A[a];
    const int ch = A->ch, zc = A->zc, K = A->K;
    float *v = m->v, *z = m->z, *ha = m->head_acc;
    memset(v, 0, (size_t)ch * sizeof(float));
    hb_nam_gemv(v, A->rech_w, in, in_n, ch);
    if (head_in) memcpy(ha, head_in, (size_t)ch * sizeof(float)); else memset(ha, 0, (size_t)ch * sizeof(float));
    for (int l = 0; l < A->nl; l++) {
      hb_wn_layer *Ly = &A->L[l];
      const uint32_t msk = (uint32_t)Ly->hl - 1u;
      memcpy(Ly->hist + (size_t)(t & msk) * (size_t)ch, v, (size_t)ch * sizeof(float));
      memcpy(z, Ly->conv_b, (size_t)zc * sizeof(float));
      for (int k = 0; k < K; k++) {
        uint32_t back = (uint32_t)(Ly->dil * (K - 1 - k));
        const float *xin = Ly->hist + (size_t)((t - back) & msk) * (size_t)ch;
        hb_nam_gemv(z, Ly->conv_w + (size_t)k * (size_t)ch * (size_t)zc, xin, ch, zc);
      }
      hb_nam_gemv(z, Ly->mix_w, &cond, A->cond, zc);
      if (A->gated) for (int o = 0; o < ch; o++) z[o] = hb_nam_act(A->act, z[o]) * hb_nam_sig(z[o + ch]);
      else for (int o = 0; o < ch; o++) z[o] = hb_nam_act(A->act, z[o]);
      for (int o = 0; o < ch; o++) ha[o] += z[o];
      float *vn = m->vn;
      memcpy(vn, Ly->b11, (size_t)ch * sizeof(float));
      hb_nam_gemv(vn, Ly->w11, z, ch, ch);
      for (int o = 0; o < ch; o++) v[o] += vn[o];
    }
    float *ho = m->head_out;
    if (A->head_b) memcpy(ho, A->head_b, (size_t)A->head * sizeof(float)); else memset(ho, 0, (size_t)A->head * sizeof(float));
    hb_nam_gemv(ho, A->head_w, ha, ch, A->head);
    /* next array: layer input = this array's layer output, head input = this array's head output */
    memcpy(m->arr_out, v, (size_t)ch * sizeof(float));
    in = m->arr_out; in_n = ch;
    head_in = ho;
  }
  return m->head_scale * (head_in ? head_in[0] : 0.0f);
}
static inline float hb_nam_lstm(struct hb_nam_model *m, float x) {
  float in0 = x, *inp = &in0;
  hb_lstm_layer *Ly = NULL;
  for (int l = 0; l < m->nlstm; l++) {
    Ly = &m->lstm[l];
    const int H = Ly->H, G = 4 * H, nx = Ly->in + H;
    memcpy(Ly->xh, inp, (size_t)Ly->in * sizeof(float));
    float *g = m->gates;
    memcpy(g, Ly->b, (size_t)G * sizeof(float));
    hb_nam_gemv(g, Ly->wt, Ly->xh, nx, G);
    float *h = Ly->xh + Ly->in;
    for (int i = 0; i < H; i++) {
      float ig = hb_nam_sig(g[i]), fg = hb_nam_sig(g[H + i]), cg = hb_nam_tanh(g[2 * H + i]), og = hb_nam_sig(g[3 * H + i]);
      float cc = fg * Ly->c[i] + ig * cg;
      Ly->c[i] = hb_undenorm(cc);
      h[i] = hb_undenorm(og * hb_nam_tanh(cc));
    }
    inp = h;
  }
  float y = m->lhb;
  if (Ly) for (int i = 0; i < Ly->H; i++) y += m->lhw[i] * inp[i];
  return y;
}
static inline float hb_nam_linear(struct hb_nam_model *m, float x) {
  const uint32_t msk = (uint32_t)m->lhl - 1u, t = m->t;
  m->lin_hist[t & msk] = x;
  float y = m->lin_b;
  for (int k = 0; k < m->rf; k++) y += m->lin_w[k] * m->lin_hist[(t - (uint32_t)k) & msk];
  return y;
}
/* One sample through the model (audio thread). Returns the loudness-normalized output. */
static inline float hb_nam_run(struct hb_nam_model *m, float x) {
  float y;
  switch (m->arch) {
    case HB_NAM_WAVENET: y = hb_nam_wavenet(m, x); break;
    case HB_NAM_LSTM:    y = hb_nam_lstm(m, x); break;
    default:             y = hb_nam_linear(m, x); break;
  }
  m->t++;
  return y * m->loud_gain;
}
/* Back to the pre-warmed silent state (audio thread: one memcpy, no allocation). */
static inline void hb_nam_reset(struct hb_nam_model *m) {
  if (m->nstate) memcpy(m->state, m->state0, m->nstate * sizeof(float));
  m->t = m->t0;
}

/* Zero-latency direct-form FIR. hist holds 2*HB_IR_MAX floats; *pos < ir->len (both reset to 0 by pedal init). */
static inline float hb_ir_run(const struct hb_ir *ir, float *hist, int *pos, float x) {
  const int N = ir->len;
  int p = *pos;
  hist[p] = x; hist[p + N] = x;
  const float *h = hist + p + 1, *r = ir->rev;
  float a0 = 0.0f, a1 = 0.0f, a2 = 0.0f, a3 = 0.0f;
  int j = 0;
  for (; j + 4 <= N; j += 4) { a0 += r[j] * h[j]; a1 += r[j + 1] * h[j + 1]; a2 += r[j + 2] * h[j + 2]; a3 += r[j + 3] * h[j + 3]; }
  for (; j < N; j++) a0 += r[j] * h[j];
  if (++p >= N) p = 0;
  *pos = p;
  return (a0 + a1) + (a2 + a3);
}

/* ============================ main thread: helpers ============================ */
static inline void hb_asset_set_err(char *err, size_t n, const char *msg) { if (err && n) { strncpy(err, msg, n - 1); err[n - 1] = 0; } }
static inline void hb_asset_basename(const char *path, char *out, size_t n) {
  const char *s = path, *p;
  for (p = path; *p; p++) if (*p == '/' || *p == '\\') s = p + 1;
  const char *dot = strrchr(s, '.');
  size_t len = dot && dot > s ? (size_t)(dot - s) : strlen(s);
  if (len >= n) len = n - 1;
  memcpy(out, s, len); out[len] = 0;
}
static inline uint8_t *hb_asset_read_file(const char *path, size_t *len, size_t maxlen) {
  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return NULL; }
  long sz = ftell(f);
  if (sz <= 0 || (size_t)sz > maxlen) { fclose(f); return NULL; }
  rewind(f);
  uint8_t *buf = (uint8_t *)malloc((size_t)sz + 1u);
  if (!buf) { fclose(f); return NULL; }
  size_t got = fread(buf, 1, (size_t)sz, f);
  fclose(f);
  if (got != (size_t)sz) { free(buf); return NULL; }
  buf[sz] = 0;
  *len = (size_t)sz;
  return buf;
}

/* ---------------- tiny JSON DOM (strings are not unescaped; numbers parsed locale-independently) ---------------- */
enum { HBJ_NULL = 0, HBJ_BOOL, HBJ_NUM, HBJ_STR, HBJ_ARR, HBJ_OBJ };
typedef struct { int type, first, last, next, count; const char *k; int kl; const char *s; int sl; double v; } hbj_node;
typedef struct { const char *p, *e; hbj_node *n; int nn, cap, depth, err; } hbj;
static inline int hbj_new(hbj *j, int type) {
  if (j->nn >= j->cap) {
    int nc = j->cap ? j->cap * 2 : 1024;
    hbj_node *nn = (hbj_node *)realloc(j->n, (size_t)nc * sizeof(hbj_node));
    if (!nn) { j->err = 1; return -1; }
    j->n = nn; j->cap = nc;
  }
  hbj_node *x = &j->n[j->nn];
  memset(x, 0, sizeof *x);
  x->type = type; x->first = x->last = x->next = -1;
  return j->nn++;
}
static inline void hbj_ws(hbj *j) { while (j->p < j->e && (*j->p == ' ' || *j->p == '\t' || *j->p == '\n' || *j->p == '\r')) j->p++; }
static inline int hbj_str(hbj *j, const char **s, int *l) {
  if (j->p >= j->e || *j->p != '"') return 0;
  const char *b = ++j->p;
  while (j->p < j->e && *j->p != '"') { if (*j->p == '\\') j->p++; j->p++; }
  if (j->p >= j->e) return 0;
  *s = b; *l = (int)(j->p - b); j->p++;
  return 1;
}
static inline int hbj_num(hbj *j, double *out) {
  const char *p = j->p;
  int neg = 0, digits = 0, exp = 0, eneg = 0, ev = 0;
  double m = 0.0;
  if (p < j->e && (*p == '-' || *p == '+')) { neg = *p == '-'; p++; }
  while (p < j->e && *p >= '0' && *p <= '9') { if (digits < 18) m = m * 10.0 + (*p - '0'); else exp++; digits++; p++; }
  if (p < j->e && *p == '.') {
    p++;
    while (p < j->e && *p >= '0' && *p <= '9') { if (digits < 18) { m = m * 10.0 + (*p - '0'); exp--; } digits++; p++; }
  }
  if (!digits) return 0;
  if (p < j->e && (*p == 'e' || *p == 'E')) {
    p++;
    if (p < j->e && (*p == '-' || *p == '+')) { eneg = *p == '-'; p++; }
    while (p < j->e && *p >= '0' && *p <= '9') { if (ev < 1000) ev = ev * 10 + (*p - '0'); p++; }
  }
  exp += eneg ? -ev : ev;
  if (exp < -340) exp = -340;
  if (exp > 340) exp = 340;
  double v = m * pow(10.0, (double)exp);
  *out = neg ? -v : v;
  j->p = p;
  return 1;
}
static inline int hbj_val(hbj *j) {
  hbj_ws(j);
  if (j->p >= j->e || j->err) return -1;
  char c = *j->p;
  if (c == '{' || c == '[') {
    if (++j->depth > 64) { j->err = 1; return -1; }
    int obj = c == '{', me = hbj_new(j, obj ? HBJ_OBJ : HBJ_ARR);
    if (me < 0) return -1;
    j->p++; hbj_ws(j);
    if (j->p < j->e && *j->p == (obj ? '}' : ']')) { j->p++; j->depth--; return me; }
    for (;;) {
      const char *k = NULL; int kl = 0;
      if (obj) {
        hbj_ws(j);
        if (!hbj_str(j, &k, &kl)) { j->err = 1; return -1; }
        hbj_ws(j);
        if (j->p >= j->e || *j->p != ':') { j->err = 1; return -1; }
        j->p++;
      }
      int ch = hbj_val(j);
      if (ch < 0) { j->err = 1; return -1; }
      j->n[ch].k = k; j->n[ch].kl = kl;
      hbj_node *P = &j->n[me];
      if (P->last >= 0) j->n[P->last].next = ch; else P->first = ch;
      P->last = ch; P->count++;
      hbj_ws(j);
      if (j->p < j->e && *j->p == ',') { j->p++; continue; }
      if (j->p < j->e && *j->p == (obj ? '}' : ']')) { j->p++; break; }
      j->err = 1; return -1;
    }
    j->depth--;
    return me;
  }
  if (c == '"') {
    int me = hbj_new(j, HBJ_STR);
    if (me < 0) return -1;
    const char *s; int l;
    if (!hbj_str(j, &s, &l)) { j->err = 1; return -1; }
    j->n[me].s = s; j->n[me].sl = l;
    return me;
  }
  if (c == 't' && j->e - j->p >= 4 && !memcmp(j->p, "true", 4)) { int me = hbj_new(j, HBJ_BOOL); if (me >= 0) j->n[me].v = 1.0; j->p += 4; return me; }
  if (c == 'f' && j->e - j->p >= 5 && !memcmp(j->p, "false", 5)) { int me = hbj_new(j, HBJ_BOOL); j->p += 5; return me; }
  if (c == 'n' && j->e - j->p >= 4 && !memcmp(j->p, "null", 4)) { int me = hbj_new(j, HBJ_NULL); j->p += 4; return me; }
  double v;
  if (!hbj_num(j, &v)) { j->err = 1; return -1; }
  int me = hbj_new(j, HBJ_NUM);
  if (me >= 0) j->n[me].v = v;
  return me;
}
static inline int hbj_get(const hbj *j, int obj, const char *key) {
  if (obj < 0 || j->n[obj].type != HBJ_OBJ) return -1;
  int kl = (int)strlen(key);
  for (int c = j->n[obj].first; c >= 0; c = j->n[c].next)
    if (j->n[c].kl == kl && !memcmp(j->n[c].k, key, (size_t)kl)) return c;
  return -1;
}
static inline double hbj_numv(const hbj *j, int node, double def) {
  if (node < 0) return def;
  if (j->n[node].type == HBJ_NUM || j->n[node].type == HBJ_BOOL) return j->n[node].v;
  return def;
}
static inline int hbj_streq(const hbj *j, int node, const char *s) {
  if (node < 0 || j->n[node].type != HBJ_STR) return 0;
  int l = (int)strlen(s);
  return j->n[node].sl == l && !memcmp(j->n[node].s, s, (size_t)l);
}

/* ---------------- model memory ---------------- */
static inline float *hb_nam_falloc(struct hb_nam_model *m, size_t n) {
  if (m->nown >= m->cown) {
    int nc = m->cown ? m->cown * 2 : 64;
    void **no = (void **)realloc(m->own, (size_t)nc * sizeof(void *));
    if (!no) return NULL;
    m->own = no; m->cown = nc;
  }
  float *p = (float *)calloc(n ? n : 1, sizeof(float));
  if (p) m->own[m->nown++] = p;
  return p;
}
static inline void hb_nam_free(struct hb_nam_model *m) {
  if (!m) return;
  for (int i = 0; i < m->nown; i++) free(m->own[i]);
  free(m->own);
  free(m);
}
static inline void hb_ir_free(struct hb_ir *ir) { if (!ir) return; free(ir->src); free(ir->rev); free(ir); }
static inline void hb_asset_free(void *a) {
  if (!a) return;
  if (*(int *)a == HB_ASSET_NAM) hb_nam_free((struct hb_nam_model *)a);
  else hb_ir_free((struct hb_ir *)a);
}

static inline int hb_nam_parse_act(const hbj *j, int node) {
  if (node >= 0 && j->n[node].type == HBJ_OBJ) { /* newer files: {"type": "Tanh", ...} */
    int t = hbj_get(j, node, "type");
    if (t < 0) t = hbj_get(j, node, "name");
    node = t;
  }
  if (hbj_streq(j, node, "Tanh")) return HB_ACT_TANH;
  if (hbj_streq(j, node, "Fasttanh")) return HB_ACT_FASTTANH;
  if (hbj_streq(j, node, "ReLU")) return HB_ACT_RELU;
  if (hbj_streq(j, node, "Hardtanh")) return HB_ACT_HARDTANH;
  if (hbj_streq(j, node, "Sigmoid")) return HB_ACT_SIGMOID;
  if (hbj_streq(j, node, "LeakyReLU")) return HB_ACT_LEAKY;
  return -1;
}

/* Weight reader over the JSON "weights" array (in file order). */
typedef struct { const hbj *j; int cur; size_t left; } hb_wr;
static inline float hb_wr_next(hb_wr *w) {
  if (w->cur < 0 || !w->left) { w->left = 0; return 0.0f; }
  float v = (float)w->j->n[w->cur].v;
  w->cur = w->j->n[w->cur].next; w->left--;
  return v;
}

/* Build a WaveNet from config + weights. Returns 0 on success. */
static inline int hb_nam_build_wavenet(struct hb_nam_model *m, const hbj *j, int cfg, int wnode, char *err, size_t en) {
  int layers = hbj_get(j, cfg, "layers");
  int headn = hbj_get(j, cfg, "head");
  if (layers < 0 || j->n[layers].type != HBJ_ARR || j->n[layers].count < 1 || j->n[layers].count > 8) { hb_asset_set_err(err, en, "WaveNet: missing layer arrays"); return -1; }
  if (headn >= 0 && j->n[headn].type != HBJ_NULL) { hb_asset_set_err(err, en, "WaveNet: custom head is not supported"); return -1; }
  m->na = j->n[layers].count;
  m->A = (hb_wn_array *)calloc((size_t)m->na, sizeof(hb_wn_array));
  if (!m->A) return -1;
  m->own[m->nown++] = m->A; /* falloc reserved room: see hb_nam_load */
  size_t need_w = 1, nstate = 0;
  int maxch = 1, maxhead = 1, a = 0;
  for (int an = j->n[layers].first; an >= 0; an = j->n[an].next, a++) {
    hb_wn_array *A = &m->A[a];
    A->in = (int)hbj_numv(j, hbj_get(j, an, "input_size"), -1);
    A->cond = (int)hbj_numv(j, hbj_get(j, an, "condition_size"), -1);
    A->head = (int)hbj_numv(j, hbj_get(j, an, "head_size"), -1);
    A->ch = (int)hbj_numv(j, hbj_get(j, an, "channels"), -1);
    A->K = (int)hbj_numv(j, hbj_get(j, an, "kernel_size"), -1);
    A->gated = hbj_numv(j, hbj_get(j, an, "gated"), 0) != 0.0;
    int hb = hbj_numv(j, hbj_get(j, an, "head_bias"), 0) != 0.0;
    A->act = hb_nam_parse_act(j, hbj_get(j, an, "activation"));
    int dl = hbj_get(j, an, "dilations");
    if (A->in < 1 || A->cond != 1 || A->head < 1 || A->ch < 1 || A->ch > HB_NAM_MAX_CH || A->head > HB_NAM_MAX_CH || A->K < 1 || A->K > 16 ||
        A->act < 0 || dl < 0 || j->n[dl].type != HBJ_ARR || j->n[dl].count < 1 || j->n[dl].count > 64) {
      hb_asset_set_err(err, en, "WaveNet: unsupported layer-array settings"); return -1;
    }
    if (a == 0 && A->in != 1) { hb_asset_set_err(err, en, "WaveNet: first array must take a mono input"); return -1; }
    if (a > 0 && (A->in != m->A[a - 1].ch || A->ch != m->A[a - 1].head)) { hb_asset_set_err(err, en, "WaveNet: array sizes do not chain"); return -1; }
    A->zc = A->gated ? 2 * A->ch : A->ch;
    A->nl = j->n[dl].count;
    A->L = (hb_wn_layer *)calloc((size_t)A->nl, sizeof(hb_wn_layer));
    if (!A->L) return -1;
    if (m->nown >= m->cown) { hb_asset_set_err(err, en, "WaveNet: too many arrays"); free(A->L); A->L = NULL; return -1; }
    m->own[m->nown++] = A->L;
    int l = 0;
    for (int dn = j->n[dl].first; dn >= 0; dn = j->n[dn].next, l++) {
      int d = (int)hbj_numv(j, dn, 0);
      if (d < 1 || d > 65536) { hb_asset_set_err(err, en, "WaveNet: bad dilation"); return -1; }
      A->L[l].dil = d;
      int span = d * (A->K - 1) + 1, hl = 1;
      while (hl < span) hl <<= 1;
      A->L[l].hl = hl;
      nstate += (size_t)hl * (size_t)A->ch;
      need_w += (size_t)A->K * A->ch * A->zc + A->zc + (size_t)A->cond * A->zc + (size_t)A->ch * A->ch + A->ch;
    }
    need_w += (size_t)A->in * A->ch + (size_t)A->ch * A->head + (hb ? (size_t)A->head : 0u);
    A->head_b = hb ? (float *)1 : NULL; /* marker, allocated below */
    if (A->ch > maxch) maxch = A->ch;
    if (A->head > maxhead) maxhead = A->head;
  }
  if (j->n[wnode].count != (int)need_w) {
    char msg[160];
    snprintf(msg, sizeof msg, "WaveNet: expected %zu weights, file has %d (unsupported variant)", need_w, j->n[wnode].count);
    hb_asset_set_err(err, en, msg); return -1;
  }
  if (nstate > (size_t)16 * 1024 * 1024) { hb_asset_set_err(err, en, "WaveNet: model too large"); return -1; }
  m->v = hb_nam_falloc(m, (size_t)maxch); m->vn = hb_nam_falloc(m, (size_t)maxch);
  m->z = hb_nam_falloc(m, (size_t)maxch * 2u); m->head_acc = hb_nam_falloc(m, (size_t)maxch);
  m->head_out = hb_nam_falloc(m, (size_t)maxhead); m->arr_out = hb_nam_falloc(m, (size_t)maxch);
  m->state = hb_nam_falloc(m, nstate); m->state0 = hb_nam_falloc(m, nstate); m->nstate = nstate;
  if (!m->v || !m->vn || !m->z || !m->head_acc || !m->head_out || !m->arr_out || !m->state || !m->state0) return -1;
  hb_wr w = {j, j->n[wnode].first, (size_t)j->n[wnode].count};
  size_t so = 0;
  for (a = 0; a < m->na; a++) {
    hb_wn_array *A = &m->A[a];
    const int ch = A->ch, zc = A->zc, K = A->K;
    A->rech_w = hb_nam_falloc(m, (size_t)A->in * ch);
    if (!A->rech_w) return -1;
    for (int o = 0; o < ch; o++) for (int i = 0; i < A->in; i++) A->rech_w[i * ch + o] = hb_wr_next(&w);
    for (int l = 0; l < A->nl; l++) {
      hb_wn_layer *Ly = &A->L[l];
      Ly->hist = m->state + so; so += (size_t)Ly->hl * ch;
      Ly->conv_w = hb_nam_falloc(m, (size_t)K * ch * zc); Ly->conv_b = hb_nam_falloc(m, (size_t)zc);
      Ly->mix_w = hb_nam_falloc(m, (size_t)A->cond * zc);
      Ly->w11 = hb_nam_falloc(m, (size_t)ch * ch); Ly->b11 = hb_nam_falloc(m, (size_t)ch);
      if (!Ly->conv_w || !Ly->conv_b || !Ly->mix_w || !Ly->w11 || !Ly->b11) return -1;
      for (int o = 0; o < zc; o++) for (int i = 0; i < ch; i++) for (int k = 0; k < K; k++) Ly->conv_w[((size_t)k * ch + i) * zc + o] = hb_wr_next(&w);
      for (int o = 0; o < zc; o++) Ly->conv_b[o] = hb_wr_next(&w);
      for (int o = 0; o < zc; o++) for (int i = 0; i < A->cond; i++) Ly->mix_w[i * zc + o] = hb_wr_next(&w);
      for (int o = 0; o < ch; o++) for (int i = 0; i < ch; i++) Ly->w11[i * ch + o] = hb_wr_next(&w);
      for (int o = 0; o < ch; o++) Ly->b11[o] = hb_wr_next(&w);
    }
    A->head_w = hb_nam_falloc(m, (size_t)ch * A->head);
    if (!A->head_w) return -1;
    for (int o = 0; o < A->head; o++) for (int i = 0; i < ch; i++) A->head_w[i * A->head + o] = hb_wr_next(&w);
    if (A->head_b) {
      A->head_b = hb_nam_falloc(m, (size_t)A->head);
      if (!A->head_b) return -1;
      for (int o = 0; o < A->head; o++) A->head_b[o] = hb_wr_next(&w);
    }
  }
  m->head_scale = hb_wr_next(&w);
  return 0;
}
static inline int hb_nam_build_lstm(struct hb_nam_model *m, const hbj *j, int cfg, int wnode, char *err, size_t en) {
  int in = (int)hbj_numv(j, hbj_get(j, cfg, "input_size"), -1), H = (int)hbj_numv(j, hbj_get(j, cfg, "hidden_size"), -1);
  int nl = (int)hbj_numv(j, hbj_get(j, cfg, "num_layers"), -1);
  if (in != 1 || H < 1 || H > 128 || nl < 1 || nl > 8) { hb_asset_set_err(err, en, "LSTM: unsupported size"); return -1; }
  size_t need = 0, nstate = 0;
  for (int l = 0; l < nl; l++) {
    int li = l == 0 ? in : H;
    need += (size_t)4 * H * (li + H) + 4u * H + 2u * H;
    nstate += (size_t)(li + H) + H;
  }
  need += (size_t)H + 1u;
  if (j->n[wnode].count != (int)need) { hb_asset_set_err(err, en, "LSTM: weight count does not match the config"); return -1; }
  m->nlstm = nl;
  m->lstm = (hb_lstm_layer *)calloc((size_t)nl, sizeof(hb_lstm_layer));
  if (!m->lstm) return -1;
  m->own[m->nown++] = m->lstm;
  m->state = hb_nam_falloc(m, nstate); m->state0 = hb_nam_falloc(m, nstate); m->nstate = nstate;
  m->gates = hb_nam_falloc(m, (size_t)4 * H); m->lhw = hb_nam_falloc(m, (size_t)H);
  if (!m->state || !m->state0 || !m->gates || !m->lhw) return -1;
  hb_wr w = {j, j->n[wnode].first, (size_t)j->n[wnode].count};
  size_t so = 0;
  for (int l = 0; l < nl; l++) {
    hb_lstm_layer *Ly = &m->lstm[l];
    Ly->in = l == 0 ? in : H; Ly->H = H;
    int nx = Ly->in + H, G = 4 * H;
    Ly->xh = m->state + so; so += (size_t)nx;
    Ly->c = m->state + so; so += (size_t)H;
    Ly->wt = hb_nam_falloc(m, (size_t)G * nx); Ly->b = hb_nam_falloc(m, (size_t)G);
    if (!Ly->wt || !Ly->b) return -1;
    for (int g = 0; g < G; g++) for (int x = 0; x < nx; x++) Ly->wt[(size_t)x * G + g] = hb_wr_next(&w);
    for (int g = 0; g < G; g++) Ly->b[g] = hb_wr_next(&w);
    for (int i = 0; i < H; i++) Ly->xh[Ly->in + i] = hb_wr_next(&w); /* initial hidden */
    for (int i = 0; i < H; i++) Ly->c[i] = hb_wr_next(&w);           /* initial cell */
  }
  for (int i = 0; i < H; i++) m->lhw[i] = hb_wr_next(&w);
  m->lhb = hb_wr_next(&w);
  return 0;
}
static inline int hb_nam_build_linear(struct hb_nam_model *m, const hbj *j, int cfg, int wnode, char *err, size_t en) {
  int rf = (int)hbj_numv(j, hbj_get(j, cfg, "receptive_field"), -1);
  int bias = hbj_numv(j, hbj_get(j, cfg, "bias"), 0) != 0.0;
  if (rf < 1 || rf > 65536 || j->n[wnode].count != rf + bias) { hb_asset_set_err(err, en, "Linear: weight count does not match the config"); return -1; }
  int hl = 1; while (hl < rf) hl <<= 1;
  m->rf = rf; m->lhl = hl;
  m->lin_w = hb_nam_falloc(m, (size_t)rf);
  m->state = hb_nam_falloc(m, (size_t)hl); m->state0 = hb_nam_falloc(m, (size_t)hl); m->nstate = (size_t)hl;
  if (!m->lin_w || !m->state || !m->state0) return -1;
  m->lin_hist = m->state;
  hb_wr w = {j, j->n[wnode].first, (size_t)j->n[wnode].count};
  for (int k = 0; k < rf; k++) m->lin_w[k] = hb_wr_next(&w); /* weights[0] applies to the newest sample */
  m->lin_b = bias ? hb_wr_next(&w) : 0.0f;
  return 0;
}

/* Load a .nam file (main thread). Returns NULL and fills err on failure. */
static inline struct hb_nam_model *hb_nam_load(const char *path, char *err, size_t en) {
  size_t len = 0;
  uint8_t *txt = path ? hb_asset_read_file(path, &len, HB_NAM_MAX_FILE) : NULL;
  if (!txt) { hb_asset_set_err(err, en, "could not read the .nam file"); return NULL; }
  hbj j = {(const char *)txt, (const char *)txt + len, NULL, 0, 0, 0, 0};
  int root = hbj_val(&j);
  struct hb_nam_model *m = NULL;
  int ok = 0;
  if (root < 0 || j.err || j.n[root].type != HBJ_OBJ) { hb_asset_set_err(err, en, "not a valid .nam (JSON) file"); goto done; }
  {
    int arch = hbj_get(&j, root, "architecture"), cfg = hbj_get(&j, root, "config"), wn = hbj_get(&j, root, "weights");
    if (arch < 0 || cfg < 0 || wn < 0 || j.n[wn].type != HBJ_ARR || j.n[cfg].type != HBJ_OBJ) { hb_asset_set_err(err, en, ".nam file is missing architecture/config/weights"); goto done; }
    for (int c = j.n[wn].first; c >= 0; c = j.n[c].next)
      if (j.n[c].type != HBJ_NUM || !isfinite(j.n[c].v)) { hb_asset_set_err(err, en, ".nam weights are not all numbers"); goto done; }
    m = (struct hb_nam_model *)calloc(1, sizeof *m);
    if (!m) goto done;
    m->kind = HB_ASSET_NAM;
    m->own = (void **)calloc(256, sizeof(void *)); m->cown = m->own ? 256 : 0; /* room for the struct arrays */
    if (!m->own) goto done;
    int r;
    if (hbj_streq(&j, arch, "WaveNet")) { m->arch = HB_NAM_WAVENET; r = hb_nam_build_wavenet(m, &j, cfg, wn, err, en); }
    else if (hbj_streq(&j, arch, "LSTM")) { m->arch = HB_NAM_LSTM; r = hb_nam_build_lstm(m, &j, cfg, wn, err, en); }
    else if (hbj_streq(&j, arch, "Linear")) { m->arch = HB_NAM_LINEAR; r = hb_nam_build_linear(m, &j, cfg, wn, err, en); }
    else { hb_asset_set_err(err, en, "unsupported NAM architecture (WaveNet, LSTM and Linear are supported)"); goto done; }
    if (r != 0) { if (err && en && !err[0]) hb_asset_set_err(err, en, "out of memory"); goto done; }
    int md = hbj_get(&j, root, "metadata");
    double loud = hbj_numv(&j, hbj_get(&j, md, "loudness"), 1e9);
    m->loud_gain = (loud < 100.0 && loud > -120.0) ? hb_db2lin(-18.0f - (float)loud) : 1.0f;
    if (m->loud_gain > 32.0f) m->loud_gain = 32.0f;
    double msr = hbj_numv(&j, hbj_get(&j, root, "sample_rate"), 0.0);
    if (msr <= 0.0) msr = hbj_numv(&j, hbj_get(&j, md, "sample_rate"), 0.0);
    m->model_sr = (float)msr;
    strncpy(m->path, path, HB_ASSET_PATH - 1);
    int nm = hbj_get(&j, md, "name");
    if (nm >= 0 && j.n[nm].type == HBJ_STR && j.n[nm].sl > 0) {
      int l = j.n[nm].sl < HB_ASSET_NAME - 1 ? j.n[nm].sl : HB_ASSET_NAME - 1;
      memcpy(m->name, j.n[nm].s, (size_t)l); m->name[l] = 0;
    } else hb_asset_basename(path, m->name, sizeof m->name);
    /* pre-warm on silence over the receptive field, then snapshot: resets start from the settled state */
    int warm = 4096;
    if (m->arch == HB_NAM_WAVENET) { warm = 1; for (int a = 0; a < m->na; a++) for (int l = 0; l < m->A[a].nl; l++) warm += m->A[a].L[l].dil * (m->A[a].K - 1); }
    if (m->arch == HB_NAM_LINEAR) warm = m->rf;
    if (warm > 262144) warm = 262144;
    float y = 0.0f;
    for (int i = 0; i < warm; i++) y = hb_nam_run(m, 0.0f);
    if (!isfinite(y)) { hb_asset_set_err(err, en, "model output is not finite"); goto done; }
    for (int i = 0; i < 64; i++) { y = hb_nam_run(m, 0.25f * sinf(0.05f * (float)i)); if (!isfinite(y)) break; }
    if (!isfinite(y)) { hb_asset_set_err(err, en, "model output is not finite"); goto done; }
    for (int i = 0; i < warm; i++) hb_nam_run(m, 0.0f);
    if (m->nstate) memcpy(m->state0, m->state, m->nstate * sizeof(float));
    m->t0 = m->t;
    ok = 1;
  }
done:
  free(j.n);
  free(txt);
  if (!ok) { hb_nam_free(m); return NULL; }
  return m;
}

/* ---------------- cabinet IR (.wav) ---------------- */
static inline uint32_t hb_rd32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }
static inline uint16_t hb_rd16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
/* Resample/truncate/normalize the stored original for host rate `sr` (main thread; allocates). 0 on success. */
static inline int hb_ir_prepare(struct hb_ir *ir, float sr) {
  if (!ir || !ir->src || ir->src_len < 1 || ir->src_sr <= 0.0f || sr <= 1000.0f) return -1;
  if (ir->rev && ir->sr == sr) return 0;
  double ratio = (double)sr / (double)ir->src_sr;
  int n = (int)((double)ir->src_len * ratio);
  int cap = (int)(HB_IR_MAX_SEC * sr);
  if (cap > HB_IR_MAX) cap = HB_IR_MAX;
  if (n > cap) n = cap;
  if (n < 1) n = 1;
  float *out = (float *)calloc((size_t)n, sizeof(float));
  if (!out) return -1;
  /* windowed-sinc resampler (Hann, 16 zero crossings each side), cutoff at the lower Nyquist */
  const double PI_D = 3.14159265358979323846;
  double fc = ratio < 1.0 ? ratio : 1.0;
  const int Z = 16;
  for (int i = 0; i < n; i++) {
    double t = (double)i / ratio, acc = 0.0, half = (double)Z / fc;
    int lo = (int)floor(t - half), hi = (int)ceil(t + half);
    for (int k = lo; k <= hi; k++) {
      if (k < 0 || k >= ir->src_len) continue;
      double d = t - (double)k, x = d * fc;
      double sinc = fabs(x) < 1e-9 ? 1.0 : sin(PI_D * x) / (PI_D * x);
      double wv = fabs(d) >= half ? 0.0 : 0.5 + 0.5 * cos(PI_D * d / half);
      acc += (double)ir->src[k] * sinc * wv * fc;
    }
    out[i] = (float)acc;
  }
  /* fade out the last 15% (truncation without a click), then normalize to unit energy */
  int fl = n / 7 + 1;
  for (int i = 0; i < fl && i < n; i++) out[n - 1 - i] *= 0.5f - 0.5f * cosf(HB_PI * (float)i / (float)fl);
  double e = 0.0;
  for (int i = 0; i < n; i++) e += (double)out[i] * out[i];
  float g = e > 1e-12 ? (float)(1.0 / sqrt(e)) : 0.0f;
  float *rev = (float *)malloc((size_t)n * sizeof(float));
  if (!rev) { free(out); return -1; }
  for (int i = 0; i < n; i++) rev[i] = out[n - 1 - i] * g;
  free(out);
  free(ir->rev);
  ir->rev = rev; ir->len = n; ir->sr = sr;
  return 0;
}
/* Load a .wav impulse response (main thread). sr <= 0: keep the original only (prepared at activate). */
static inline struct hb_ir *hb_ir_load(const char *path, float sr, char *err, size_t en) {
  size_t len = 0;
  uint8_t *d = path ? hb_asset_read_file(path, &len, 32u * 1024u * 1024u) : NULL;
  if (!d) { hb_asset_set_err(err, en, "could not read the .wav file"); return NULL; }
  struct hb_ir *ir = NULL;
  if (len < 12 || memcmp(d, "RIFF", 4) || memcmp(d + 8, "WAVE", 4)) { hb_asset_set_err(err, en, "not a RIFF/WAVE file"); goto fail; }
  {
    int fmt = 0, chans = 0, bits = 0; uint32_t rate = 0;
    const uint8_t *data = NULL; size_t dlen = 0;
    size_t p = 12;
    while (p + 8 <= len) {
      uint32_t cl = hb_rd32(d + p + 4);
      const uint8_t *c = d + p + 8;
      size_t avail = len - (p + 8);
      if (!memcmp(d + p, "fmt ", 4) && cl >= 16 && avail >= 16) {
        fmt = hb_rd16(c); chans = hb_rd16(c + 2); rate = hb_rd32(c + 4); bits = hb_rd16(c + 14);
        if (fmt == 0xFFFE && cl >= 26 && avail >= 26) fmt = hb_rd16(c + 24);
      } else if (!memcmp(d + p, "data", 4)) {
        data = c; dlen = cl < avail ? cl : avail;
      }
      p += 8 + (size_t)cl + (cl & 1u);
    }
    int bps = bits / 8;
    if (!data || chans < 1 || chans > 8 || rate < 8000 || rate > 768000 ||
        !((fmt == 1 && (bits == 16 || bits == 24 || bits == 32)) || (fmt == 3 && (bits == 32 || bits == 64)))) {
      hb_asset_set_err(err, en, "unsupported .wav (use 16/24/32-bit PCM or 32/64-bit float)"); goto fail;
    }
    size_t frames = dlen / ((size_t)bps * (size_t)chans);
    size_t keep = (size_t)(0.25 * rate);
    if (frames > keep) frames = keep;
    if (frames < 1) { hb_asset_set_err(err, en, "the .wav file is empty"); goto fail; }
    ir = (struct hb_ir *)calloc(1, sizeof *ir);
    if (!ir) goto fail;
    ir->kind = HB_ASSET_IR;
    ir->src = (float *)calloc(frames, sizeof(float));
    if (!ir->src) goto fail;
    for (size_t f = 0; f < frames; f++) {
      double acc = 0.0;
      for (int ch = 0; ch < chans; ch++) {
        const uint8_t *s = data + (f * (size_t)chans + (size_t)ch) * (size_t)bps;
        double v;
        if (fmt == 3) { if (bits == 32) { float x; memcpy(&x, s, 4); v = x; } else { double x; memcpy(&x, s, 8); v = x; } }
        else if (bits == 16) v = (int16_t)hb_rd16(s) / 32768.0;
        else if (bits == 24) { int32_t x = (int32_t)((uint32_t)s[0] << 8 | (uint32_t)s[1] << 16 | (uint32_t)s[2] << 24); v = x / 2147483648.0; }
        else v = (int32_t)hb_rd32(s) / 2147483648.0;
        acc += isfinite(v) ? v : 0.0;
      }
      ir->src[f] = (float)(acc / chans);
    }
    ir->src_len = (int)frames; ir->src_sr = (float)rate;
    double e = 0.0;
    for (size_t f = 0; f < frames; f++) e += (double)ir->src[f] * ir->src[f];
    if (e < 1e-14) { hb_asset_set_err(err, en, "the impulse response is silent"); goto fail; }
    strncpy(ir->path, path, HB_ASSET_PATH - 1);
    hb_asset_basename(path, ir->name, sizeof ir->name);
    if (sr > 1000.0f && hb_ir_prepare(ir, sr) != 0) { hb_asset_set_err(err, en, "out of memory"); goto fail; }
    free(d);
    return ir;
  }
fail:
  free(d);
  hb_ir_free(ir);
  return NULL;
}

#endif /* HB_NAM_H */
