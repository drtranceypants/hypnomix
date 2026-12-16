/*
 * HypnoBoard native macOS GUI — WKWebView bridge (see BRIDGE_CONTRACT.md).
 * Main thread only. Talks to the audio thread exclusively through the lock-free SPSC queue
 * (hb_board_post) and reads parameter / telemetry snapshots (benign races, display only).
 */
#ifdef __APPLE__
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <clap/clap.h>
#include <math.h>
#include <string.h>
#include "hb_board_core.h"
#include "hb_tuner.h"

#ifndef HB_OBJC_SUFFIX
#define HB_OBJC_SUFFIX Default
#endif
#define HB_CONCAT2(a, b) a##b
#define HB_CONCAT(a, b) HB_CONCAT2(a, b)
#define HB_HANDLER_CLASS HB_CONCAT(HBMsgHandler_, HB_OBJC_SUFFIX)
#define HB_SCHEME_CLASS  HB_CONCAT(HBSchemeHandler_, HB_OBJC_SUFFIX)

typedef struct hb_gui_ctx {
  hb_board *b;
  const clap_host_t *host;
  NSView *container;
  WKWebView *webview;
  NSTimer *timer;
  id handler;
  id schemeHandler;
  uint32_t width, height;
  int visible;
  int page_ready;
  /* change detection */
  float last_p[HB_MAX_PARAM_ID];
  uint64_t last_order;
  uint32_t last_solo, last_hold;
  int have_last;
  uint8_t gesture[HB_MAX_PARAM_ID];
  /* pending (posted, not yet drained) slot types so add/duplicate pick free slots correctly */
  int pend_type[HB_NUM_SLOTS];
  uint32_t pend_mask;
  int preset_index;
  /* tap tempo */
  double tap_last[HB_NUM_SLOTS];
  double tap_avg[HB_NUM_SLOTS];
  /* tuner */
  int tick;
  hb_tuner_result tuner;
  float tuner_buf[HB_TUNER_RING];
  /* loaded .nam / .wav IR names (change detection for the board state) */
  uint32_t last_asset_sig;
  /* v4: tuner output mute (change detection) */
  int last_tmute;
} hb_gui_ctx;

static inline float hb_safe_f(float x) { return isfinite(x) ? x : 0.0f; }

static void hb_request_flush(const clap_host_t *host) {
  if (!host || !host->get_extension) return;
  const clap_host_params_t *hp = (const clap_host_params_t *)host->get_extension(host, CLAP_EXT_PARAMS);
  if (hp && hp->request_flush) hp->request_flush(host);
}

static void hb_mark_dirty(const clap_host_t *host) {
  if (!host || !host->get_extension) return;
  const clap_host_state_t *hs = (const clap_host_state_t *)host->get_extension(host, CLAP_EXT_STATE);
  if (hs && hs->mark_dirty) hs->mark_dirty(host);
}
static uint32_t hb_asset_sig(const hb_board *b) { /* FNV-1a over every slot's asset name */
  uint32_t h = 2166136261u;
  for (int k = 0; k < HB_NUM_ASSET_KINDS; k++)
    for (int s = 0; s < HB_NUM_SLOTS; s++) {
      for (const char *c = b->ast_name[k][s]; *c; c++) { h ^= (uint8_t)*c; h *= 16777619u; }
      h ^= 0xFFu; h *= 16777619u;
    }
  return h;
}
static void hb_json_str(NSMutableString *s, const char *str) {
  /* decode UTF-8 first so non-ASCII names (engine "MicroPitch \u00b19c", file names) reach JS intact */
  NSString *ns = [NSString stringWithUTF8String:str ? str : ""];
  if (!ns) ns = @"";
  [s appendString:@"\""];
  NSUInteger len = ns.length;
  for (NSUInteger i = 0; i < len; i++) {
    unichar ch = [ns characterAtIndex:i];
    if (ch == '"' || ch == '\\') [s appendFormat:@"\\%C", ch];
    else if (ch < 0x20) [s appendFormat:@"\\u%04x", (unsigned)ch];
    else [s appendFormat:@"%C", ch];
  }
  [s appendString:@"\""];
}

/* ---------------- posting helpers ---------------- */
static void hb_post(hb_gui_ctx *ctx, int type, int slot, int a, float value, uint64_t u64) {
  hb_msg m; memset(&m, 0, sizeof m);
  m.type = type; m.slot = slot; m.a = a; m.value = value; m.u64 = u64;
  hb_board_post(ctx->b, m);
}
static void hb_post_param(hb_gui_ctx *ctx, int id, float v) {
  if (!hb_param_valid(id)) return;
  hb_post(ctx, HB_MSG_PARAM, -1, id, v, 0);
}
static int hb_queue_empty(hb_gui_ctx *ctx) {
  return __atomic_load_n(&ctx->b->q.head, __ATOMIC_ACQUIRE) == __atomic_load_n(&ctx->b->q.tail, __ATOMIC_ACQUIRE);
}
static int hb_gui_slot_type(hb_gui_ctx *ctx, int s) {
  if (ctx->pend_mask && hb_queue_empty(ctx)) ctx->pend_mask = 0;
  if (ctx->pend_mask & (1u << s)) return ctx->pend_type[s];
  return hb_desired_type(ctx->b, s);
}
static void hb_post_set_pedal(hb_gui_ctx *ctx, int s, int pedal) {
  hb_post(ctx, HB_MSG_SET_PEDAL, s, pedal, 0.0f, 0);
  ctx->pend_type[s] = pedal; ctx->pend_mask |= 1u << s;
}
static int hb_free_slot(hb_gui_ctx *ctx) {
  for (int s = 0; s < HB_NUM_SLOTS; s++) if (hb_gui_slot_type(ctx, s) == 0) return s;
  return -1;
}
/* current rows (occupied slots in processing order) */
static void hb_current_rows(hb_gui_ctx *ctx, int rows[2][HB_ROW_SLOTS], int n[2]) {
  int o[HB_NUM_SLOTS];
  hb_board_get_order(ctx->b, o);
  n[0] = n[1] = 0;
  for (int pos = 0; pos < HB_NUM_SLOTS; pos++) {
    int r = pos < HB_ROW_SLOTS ? 0 : 1;
    if (hb_gui_slot_type(ctx, o[pos]) != 0) rows[r][n[r]++] = o[pos];
  }
}
static void hb_post_rows(hb_gui_ctx *ctx, int rows[2][HB_ROW_SLOTS], const int n[2]) {
  uint8_t o[HB_NUM_SLOTS];
  unsigned used = 0; int pos[2] = {0, HB_ROW_SLOTS};
  for (int r = 0; r < 2; r++) for (int i = 0; i < n[r]; i++) { int s = rows[r][i]; if (s < 0 || s >= HB_NUM_SLOTS || (used & (1u << s))) return; used |= 1u << s; o[pos[r]++] = (uint8_t)s; }
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    if (used & (1u << s)) continue;
    int r = pos[0] < HB_ROW_SLOTS ? 0 : 1;
    if (pos[r] >= (r ? HB_NUM_SLOTS : HB_ROW_SLOTS)) return;
    used |= 1u << s; o[pos[r]++] = (uint8_t)s;
  }
  hb_post(ctx, HB_MSG_ORDER, -1, 0, 0.0f, hb_order_pack(o));
}
static void hb_row_insert(int rows[2][HB_ROW_SLOTS], int n[2], int r, int idx, int slot) {
  r = r ? 1 : 0;
  if (n[r] >= HB_ROW_SLOTS) r = 1 - r;
  if (n[r] >= HB_ROW_SLOTS) return;
  if (idx < 0 || idx > n[r]) idx = n[r];
  for (int i = n[r]; i > idx; i--) rows[r][i] = rows[r][i - 1];
  rows[r][idx] = slot; n[r]++;
}

/* ---------------- bridge keys ---------------- */
static int hb_slot_key(NSString *k) {
  if (![k isKindOfClass:[NSString class]]) return -1;
  static const char *const keys[] = {"k0", "k1", "k2", "k3", "k4", "mix", "trim", "tone_trim", "trails", "voltage", "width", "subdiv", "os", "eq", "engine", "bypass"};
  static const int js[] = {HB_SP_K1, HB_SP_K2, HB_SP_K3, HB_SP_K4, HB_SP_K5, HB_SP_MIX, HB_SP_TRIM, HB_SP_TONE, HB_SP_TRAILS, HB_SP_VOLTAGE, HB_SP_SPREAD, HB_SP_SUBDIV, HB_SP_OS, HB_SP_TONE, HB_SP_ENGINE, HB_SP_BYPASS};
  const char *c = [k UTF8String];
  for (size_t i = 0; i < sizeof js / sizeof js[0]; i++) if (strcmp(c, keys[i]) == 0) return js[i];
  return -1;
}
static float hb_value_for(int j, id v) {
  if ([v isKindOfClass:[NSString class]]) {
    NSString *s = (NSString *)v;
    if (j == HB_SP_OS) { if ([s isEqualToString:@"auto"]) return 0; if ([s isEqualToString:@"live"]) return 1; if ([s isEqualToString:@"hq2"]) return 2; if ([s isEqualToString:@"hq4"]) return 3; }
    if (j == HB_SP_SUBDIV) {
      for (int i = 0; i < HB_NUM_SUBDIV; i++) if (strcmp([s UTF8String], hb_subdiv_names[i]) == 0) return (float)i;
      for (int i = 0; i < HB_NUM_CABS; i++) if (strcmp([s UTF8String], hb_cab_names[i]) == 0) return (float)i; /* amp Cab Model */
    }
    return [s floatValue];
  }
  if ([v respondsToSelector:@selector(floatValue)]) return [v floatValue];
  return 0.0f;
}
static int hb_int(id v, int def) { return [v respondsToSelector:@selector(intValue)] ? [v intValue] : def; }
/* pickup voicing: index 0..10 or its name ("LP PAF Humbucker") */
static int hb_pickup_from(id v) {
  if ([v isKindOfClass:[NSString class]]) {
    for (int i = 0; i < HB_NUM_PICKUPS; i++) if (strcmp([(NSString *)v UTF8String], hb_pickup_name(i)) == 0) return i;
  }
  return hb_clampi(hb_int(v, 0), 0, HB_NUM_PICKUPS - 1);
}
/* UI level convention: normalized 0..1 over the Master Level range (-24..+12 dB); optional explicit dB wins */
static float hb_level_db_from(id norm, id db) {
  const hb_param_spec *sp = &hb_global_specs[HB_P_LEVEL];
  if (db && [db respondsToSelector:@selector(floatValue)]) return [db floatValue];
  return sp->min + hb_clampf([norm floatValue], 0.0f, 1.0f) * (sp->max - sp->min);
}

/* ---------------- native -> JS ---------------- */
static void hb_eval(hb_gui_ctx *ctx, NSString *js) {
  if (ctx && ctx->webview) [ctx->webview evaluateJavaScript:js completionHandler:nil];
}
static void hb_push_catalog(hb_gui_ctx *ctx) {
  NSMutableString *j = [NSMutableString stringWithString:@"{\"version\":7,\"slots\":12,\"rowSlots\":6,\"pickups\":["];
  for (int i = 0; i < HB_NUM_PICKUPS; i++) { if (i) [j appendString:@","]; hb_json_str(j, hb_pickup_name(i)); }
  [j appendString:@"],\"cabModels\":["];
  for (int i = 0; i < HB_NUM_CABS; i++) { if (i) [j appendString:@","]; hb_json_str(j, hb_cab_names[i]); }
  [j appendString:@"],\"pedals\":["];
  for (int i = 1; i <= HB_NUM_PEDALS; i++) {
    const hb_pedal_def *d = hb_pedal_get(i);
    if (i > 1) [j appendString:@","];
    [j appendFormat:@"{\"index\":%d,\"id\":", i]; hb_json_str(j, d->id);
    [j appendString:@",\"name\":"]; hb_json_str(j, d->name);
    [j appendString:@",\"homage\":"]; hb_json_str(j, d->homage);
    [j appendString:@",\"category\":"]; hb_json_str(j, d->category);
    [j appendFormat:@",\"additive\":%s,\"usesOs\":%s,\"usesTempo\":%s,\"amp\":%s,\"cabDef\":%d,\"exprKnob\":%d,\"holdable\":%s,\"knobs\":[", d->additive ? "true" : "false", d->uses_os ? "true" : "false", d->uses_tempo ? "true" : "false", d->amp ? "true" : "false", d->amp ? d->cab_def : -1, hb_pedal_expr_knob(i), hb_pedal_holdable(i) ? "true" : "false"];
    for (int k = 0; k < d->nknobs; k++) { if (k) [j appendString:@","]; [j appendString:@"{\"name\":"]; hb_json_str(j, d->knob_names[k]); [j appendFormat:@",\"def\":%.3f}", d->knob_def[k]]; }
    [j appendString:@"],\"engines\":["];
    for (int e = 0; e < d->nengines; e++) { if (e) [j appendString:@","]; hb_json_str(j, d->engine_names[e]); }
    [j appendString:@"],\"presets\":["];
    int np = hb_pedal_preset_count(i);
    for (int pi = 0; pi < np; pi++) {
      const hb_pedal_preset *pp = hb_pedal_preset_get(i, pi);
      if (pi) [j appendString:@","];
      [j appendString:@"{\"name\":"]; hb_json_str(j, pp->name);
      [j appendFormat:@",\"engine\":%d,\"k\":[%.3f,%.3f,%.3f,%.3f,%.3f]}", pp->engine, pp->k[0], pp->k[1], pp->k[2], pp->k[3], pp->k[4]];
    }
    [j appendString:@"]}"];
  }
  [j appendString:@"],\"deep\":["];
  static const int deep_js[] = {HB_SP_MIX, HB_SP_TRIM, HB_SP_TONE, HB_SP_TRAILS, HB_SP_VOLTAGE, HB_SP_SPREAD, HB_SP_SUBDIV, HB_SP_OS};
  for (size_t k = 0; k < sizeof deep_js / sizeof deep_js[0]; k++) {
    const hb_param_spec *sp = &hb_slot_specs[deep_js[k]];
    if (k) [j appendString:@","];
    [j appendString:@"{\"key\":"]; hb_json_str(j, sp->key);
    [j appendString:@",\"name\":"]; hb_json_str(j, sp->name);
    [j appendFormat:@",\"min\":%.3f,\"max\":%.3f,\"def\":%.3f,\"stepped\":%s", sp->min, sp->max, sp->def, sp->stepped ? "true" : "false"];
    if (deep_js[k] == HB_SP_SUBDIV) {
      [j appendString:@",\"labels\":["]; for (int i = 0; i < HB_NUM_SUBDIV; i++) { if (i) [j appendString:@","]; hb_json_str(j, hb_subdiv_names[i]); } [j appendString:@"]"];
      [j appendString:@",\"ampName\":\"Cab Model\",\"ampMax\":6,\"ampLabels\":["]; for (int i = 0; i < HB_NUM_CABS; i++) { if (i) [j appendString:@","]; hb_json_str(j, hb_cab_names[i]); } [j appendString:@"]"];
    }
    if (deep_js[k] == HB_SP_TONE) [j appendString:@",\"ampName\":\"Mic Blend (ribbon - dynamic)\""];
    if (deep_js[k] == HB_SP_SPREAD) [j appendString:@",\"ampName\":\"Room Mics\""];
    if (deep_js[k] == HB_SP_VOLTAGE) [j appendString:@",\"ampName\":\"Power Sag\""];
    if (deep_js[k] == HB_SP_OS) { [j appendString:@",\"labels\":["]; for (int i = 0; i < 4; i++) { if (i) [j appendString:@","]; hb_json_str(j, hb_os_names[i]); } [j appendString:@"]"]; }
    [j appendString:@"}"];
  }
  [j appendString:@"]}"];
  hb_eval(ctx, [NSString stringWithFormat:@"if(window.__hbSetCatalog)window.__hbSetCatalog(%@);", j]);

  NSMutableString *pr = [NSMutableString stringWithString:@"{\"board\":["];
  for (int i = 0; i < HB_NUM_BOARD_PRESETS; i++) {
    const hb_board_preset *bp = &hb_board_presets[i];
    if (i) [pr appendString:@","];
    [pr appendString:@"{\"name\":"]; hb_json_str(pr, bp->name);
    [pr appendString:@",\"category\":"]; hb_json_str(pr, bp->category);
    [pr appendFormat:@",\"pickup\":%d,\"pickupName\":", bp->pickup]; hb_json_str(pr, hb_pickup_name(bp->pickup));
    [pr appendString:@",\"pedals\":["];
    int first = 1;
    for (int s = 0; s < HB_NUM_SLOTS; s++) if (bp->slot[s].pedal) { if (!first) [pr appendString:@","]; first = 0; hb_json_str(pr, hb_pedal_get(bp->slot[s].pedal)->id); }
    [pr appendString:@"]}"];
  }
  [pr appendString:@"],\"pedal\":{"];
  for (int i = 1; i <= HB_NUM_PEDALS; i++) {
    if (i > 1) [pr appendString:@","];
    hb_json_str(pr, hb_pedal_get(i)->id); [pr appendString:@":["];
    int np = hb_pedal_preset_count(i);
    for (int pi = 0; pi < np; pi++) { if (pi) [pr appendString:@","]; hb_json_str(pr, hb_pedal_preset_get(i, pi)->name); }
    [pr appendString:@"]"];
  }
  [pr appendString:@"}}"];
  hb_eval(ctx, [NSString stringWithFormat:@"if(window.__hbSetPresets)window.__hbSetPresets(%@);", pr]);
}

static void hb_push_state(hb_gui_ctx *ctx) {
  hb_board *b = ctx->b;
  memcpy(ctx->last_p, b->p, sizeof ctx->last_p);
  ctx->last_order = __atomic_load_n(&b->order_desired, __ATOMIC_ACQUIRE);
  ctx->last_solo = __atomic_load_n(&b->solo_mask, __ATOMIC_RELAXED);
  ctx->last_hold = __atomic_load_n(&b->hold_mask, __ATOMIC_RELAXED);
  ctx->last_tmute = hb_board_tuner_mute(b);
  ctx->have_last = 1;
  int q = (int)(b->p[HB_P_QUALITY] + 0.5f);
  NSMutableString *j = [NSMutableString stringWithCapacity:4096];
  [j appendFormat:@"{\"preset\":%d,\"flow\":\"%s\",\"quality\":\"%s\",\"bypassAll\":%s,\"tunerMute\":%s,\"mix\":%.4f,\"level\":%.4f,\"levelDb\":%.3f,\"input\":%.3f,\"latencyMs\":0.0,\"latencySamples\":%d,\"pickup\":%d,\"rows\":[",
    ctx->preset_index, b->p[HB_P_FLOW] > 0.5f ? "parallel" : "serial", q == 2 ? "hq4" : (q == 1 ? "hq2" : "live"),
    b->p[HB_P_BYPASS_ALL] > 0.5f ? "true" : "false", ctx->last_tmute ? "true" : "false", hb_safe_f(b->p[HB_P_MIX]),
    hb_safe_f((b->p[HB_P_LEVEL] - hb_global_specs[HB_P_LEVEL].min) / (hb_global_specs[HB_P_LEVEL].max - hb_global_specs[HB_P_LEVEL].min)),
    hb_safe_f(b->p[HB_P_LEVEL]), hb_safe_f(b->p[HB_P_INPUT]),
    hb_board_latency_samples(b), hb_board_pickup(b)];
  uint8_t o[HB_NUM_SLOTS];
  if (!hb_order_unpack(ctx->last_order, o)) for (int i = 0; i < HB_NUM_SLOTS; i++) o[i] = (uint8_t)i;
  for (int r = 0; r < 2; r++) {
    if (r) [j appendString:@","];
    [j appendString:@"["];
    int first = 1;
    for (int pos = r * HB_ROW_SLOTS; pos < (r + 1) * HB_ROW_SLOTS; pos++) {
      if (hb_desired_type(b, o[pos]) == 0) continue;
      [j appendFormat:@"%s%d", first ? "" : ",", o[pos]]; first = 0;
    }
    [j appendString:@"]"];
  }
  [j appendString:@"],\"slots\":{"];
  int first = 1;
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    int t = hb_desired_type(b, s);
    if (!t) continue;
    const float *P = &b->p[hb_slot_pid(s, 0)];
    if (!first) [j appendString:@","];
    first = 0;
    [j appendFormat:@"\"%d\":{\"model\":", s]; hb_json_str(j, hb_pedal_get(t)->id);
    int os = (int)(P[HB_SP_OS] + 0.5f);
    [j appendFormat:@",\"bypass\":%s,\"solo\":%s,\"hold\":%s,\"engine\":%d,\"k\":[%.4f,%.4f,%.4f,%.4f,%.4f],"
                     "\"deep\":{\"mix\":%.4f,\"trim\":%.3f,\"tone_trim\":%.4f,\"trails\":%s,\"voltage\":%.4f,\"width\":%.4f,\"subdiv\":%d,\"os\":\"%s\"}}",
      P[HB_SP_BYPASS] > 0.5f ? "true" : "false", (ctx->last_solo >> s) & 1u ? "true" : "false", (ctx->last_hold >> s) & 1u ? "true" : "false",
      hb_desired_engine(b, s, t), hb_safe_f(P[HB_SP_K1]), hb_safe_f(P[HB_SP_K2]), hb_safe_f(P[HB_SP_K3]), hb_safe_f(P[HB_SP_K4]), hb_safe_f(P[HB_SP_K5]),
      hb_safe_f(P[HB_SP_MIX]), hb_safe_f(P[HB_SP_TRIM]), hb_safe_f(P[HB_SP_TONE]), P[HB_SP_TRAILS] > 0.5f ? "true" : "false",
      hb_safe_f(P[HB_SP_VOLTAGE]), hb_safe_f(P[HB_SP_SPREAD]), (int)(P[HB_SP_SUBDIV] + 0.5f),
      os == 3 ? "hq4" : (os == 2 ? "hq2" : (os == 1 ? "live" : "auto"))];
    /* v4: loaded file names per slot ("" = none) */
    [j deleteCharactersInRange:NSMakeRange(j.length - 1, 1)];
    [j appendString:@",\"files\":{\"nam\":"]; hb_json_str(j, b->ast_name[HB_ASSET_NAM][s]);
    [j appendString:@",\"ir\":"]; hb_json_str(j, b->ast_name[HB_ASSET_IR][s]);
    [j appendString:@"}}"];
  }
  /* v3: loaded neural models / cab IRs per slot ("" = none; "Missing: x" = saved file not found) */
  ctx->last_asset_sig = hb_asset_sig(b);
  [j appendString:@"},\"assets\":{"];
  first = 1;
  for (int s = 0; s < HB_NUM_SLOTS; s++) {
    if (!b->ast_path[HB_ASSET_NAM][s][0] && !b->ast_path[HB_ASSET_IR][s][0]) continue;
    if (!first) [j appendString:@","];
    first = 0;
    [j appendFormat:@"\"%d\":{\"nam\":", s]; hb_json_str(j, b->ast_name[HB_ASSET_NAM][s]);
    [j appendString:@",\"namPath\":"]; hb_json_str(j, b->ast_path[HB_ASSET_NAM][s]);
    [j appendString:@",\"ir\":"]; hb_json_str(j, b->ast_name[HB_ASSET_IR][s]);
    [j appendString:@",\"irPath\":"]; hb_json_str(j, b->ast_path[HB_ASSET_IR][s]);
    [j appendString:@"}"];
  }
  [j appendString:@"}}"];
  hb_eval(ctx, [NSString stringWithFormat:@"if(window.__hbSetBoardState)window.__hbSetBoardState(%@);", j]);
}

static void hb_push_telemetry(hb_gui_ctx *ctx) {
  hb_board *b = ctx->b;
  hb_telemetry *t = &b->tel;
  if ((ctx->tick % 3) == 0) { /* tuner at 20 Hz */
    int n = hb_tuner_snapshot(t, ctx->tuner_buf, 2048);
    hb_tuner_result r = n ? hb_tuner_detect(ctx->tuner_buf, n, t->tuner_fs > 0.0f ? t->tuner_fs : 24000.0f) : hb_tuner_none();
    if (r.note >= 0 && r.conf > 0.5f) ctx->tuner = r;
    else if (ctx->tuner.conf > 0.0f) { ctx->tuner.conf *= 0.6f; if (ctx->tuner.conf < 0.2f) ctx->tuner = hb_tuner_none(); }
  }
  NSMutableString *sl = [NSMutableString stringWithString:@"["];
  for (int s = 0; s < HB_NUM_SLOTS; s++) [sl appendFormat:@"%s{\"level\":%.4f,\"active\":%.3f}", s ? "," : "", hb_safe_f(t->slot_level[s]), hb_safe_f(t->slot_active[s])];
  [sl appendString:@"]"];
  static const char *const ls[4] = {"stop", "rec", "play", "dub"};
  int q = (int)(b->p[HB_P_QUALITY] + 0.5f);
  NSString *js = [NSString stringWithFormat:
    @"if(window.__hbTelemetry)window.__hbTelemetry({\"in\":[%.4f,%.4f],\"out\":[%.4f,%.4f],\"inRms\":[%.4f,%.4f],\"outRms\":[%.4f,%.4f],"
     "\"tuner\":{\"hz\":%.2f,\"note\":\"%s\",\"octave\":%d,\"cents\":%.1f,\"conf\":%.2f},"
     "\"latencyMs\":0.0,\"latencySamples\":%d,\"quality\":\"%s\",\"cpu\":%.2f,\"sr\":%.0f,\"bpm\":%.2f,\"slots\":%@,"
     "\"loop\":{\"state\":\"%s\",\"owner\":%d,\"len\":%.3f,\"pos\":%.4f},\"expr\":%.4f});",
    hb_safe_f(t->in_peak[0]), hb_safe_f(t->in_peak[1]), hb_safe_f(t->out_peak[0]), hb_safe_f(t->out_peak[1]),
    hb_safe_f(t->in_rms[0]), hb_safe_f(t->in_rms[1]), hb_safe_f(t->out_rms[0]), hb_safe_f(t->out_rms[1]),
    hb_safe_f(ctx->tuner.hz), ctx->tuner.note >= 0 ? hb_note_names[ctx->tuner.note] : "", ctx->tuner.octave, hb_safe_f(ctx->tuner.cents), hb_safe_f(ctx->tuner.conf),
    hb_board_latency_samples(b), hb_quality_names[hb_clampi(q, 0, 2)], hb_safe_f(t->cpu), b->sr, b->bpm, sl,
    ls[hb_clampi(t->loop_state, 0, 3)], t->loop_owner, hb_safe_f(t->loop_len_s), hb_safe_f(t->loop_pos), hb_safe_f(t->expr)];
  hb_eval(ctx, js);
}

/* ---------------- JS -> native ---------------- */
static void hb_apply_board_state(hb_gui_ctx *ctx, NSDictionary *st) {
  NSDictionary *slots = st[@"slots"];
  int present[HB_NUM_SLOTS] = {0};
  if ([slots isKindOfClass:[NSDictionary class]]) {
    for (NSString *key in slots) {
      int s = [key intValue];
      NSDictionary *sd = slots[key];
      if (s < 0 || s >= HB_NUM_SLOTS || ![sd isKindOfClass:[NSDictionary class]]) continue;
      int pedal = [sd[@"model"] isKindOfClass:[NSString class]] ? hb_pedal_find([sd[@"model"] UTF8String]) : 0;
      if (!pedal) continue;
      present[s] = 1;
      hb_post_set_pedal(ctx, s, pedal);
      if (sd[@"engine"]) hb_post_param(ctx, hb_slot_pid(s, HB_SP_ENGINE), hb_int(sd[@"engine"], 0));
      if (sd[@"bypass"]) hb_post_param(ctx, hb_slot_pid(s, HB_SP_BYPASS), [sd[@"bypass"] boolValue] ? 1.0f : 0.0f);
      NSArray *k = sd[@"k"];
      if ([k isKindOfClass:[NSArray class]]) for (NSUInteger i = 0; i < k.count && i < HB_NUM_KNOBS; i++) hb_post_param(ctx, hb_slot_pid(s, HB_SP_K1 + (int)i), [k[i] floatValue]);
      NSDictionary *deep = sd[@"deep"];
      if ([deep isKindOfClass:[NSDictionary class]]) for (NSString *dk in deep) { int jj = hb_slot_key(dk); if (jj >= 0) hb_post_param(ctx, hb_slot_pid(s, jj), hb_value_for(jj, deep[dk])); }
      if (sd[@"solo"]) hb_post(ctx, HB_MSG_SOLO, s, [sd[@"solo"] boolValue] ? 1 : 0, 0.0f, 0);
    }
  }
  for (int s = 0; s < HB_NUM_SLOTS; s++) if (!present[s]) hb_post_set_pedal(ctx, s, 0);
  NSArray *rows = st[@"rows"];
  if ([rows isKindOfClass:[NSArray class]] && rows.count == 2) {
    int rr[2][HB_ROW_SLOTS], n[2] = {0, 0};
    for (int r = 0; r < 2; r++) { NSArray *row = rows[r]; if (![row isKindOfClass:[NSArray class]]) continue; for (id v in row) if (n[r] < HB_ROW_SLOTS) rr[r][n[r]++] = hb_int(v, -1); }
    hb_post_rows(ctx, rr, n);
  }
  if (st[@"flow"]) hb_post_param(ctx, HB_P_FLOW, [st[@"flow"] isKindOfClass:[NSString class]] ? ([st[@"flow"] isEqualToString:@"parallel"] ? 1.0f : 0.0f) : [st[@"flow"] floatValue]);
  if (st[@"mix"]) hb_post_param(ctx, HB_P_MIX, [st[@"mix"] floatValue]);
  if (st[@"level"] || st[@"levelDb"]) hb_post_param(ctx, HB_P_LEVEL, hb_level_db_from(st[@"level"], st[@"levelDb"]));
  if (st[@"input"]) hb_post_param(ctx, HB_P_INPUT, [st[@"input"] floatValue]);
  if (st[@"bypassAll"]) hb_post_param(ctx, HB_P_BYPASS_ALL, [st[@"bypassAll"] boolValue] ? 1.0f : 0.0f);
  if (st[@"pickup"]) hb_post_param(ctx, HB_P_PICKUP, (float)hb_pickup_from(st[@"pickup"]));
  if (st[@"tunerMute"]) hb_board_set_tuner_mute(ctx->b, [st[@"tunerMute"] boolValue]);
}

static void hb_handle_global(hb_gui_ctx *ctx, NSString *key, id v, id db) {
  if (![key isKindOfClass:[NSString class]]) return;
  if ([key isEqualToString:@"mix"]) hb_post_param(ctx, HB_P_MIX, [v floatValue]);
  else if ([key isEqualToString:@"level"]) hb_post_param(ctx, HB_P_LEVEL, hb_level_db_from(v, db));
  else if ([key isEqualToString:@"input"]) hb_post_param(ctx, HB_P_INPUT, [v floatValue]);
  else if ([key isEqualToString:@"bypassAll"]) hb_post_param(ctx, HB_P_BYPASS_ALL, [v boolValue] ? 1.0f : 0.0f);
  else if ([key isEqualToString:@"pickup"]) hb_post_param(ctx, HB_P_PICKUP, (float)hb_pickup_from(v));
  else if ([key isEqualToString:@"tunerMute"]) { hb_board_set_tuner_mute(ctx->b, [v boolValue]); hb_push_state(ctx); }
  else if ([key isEqualToString:@"expression"]) hb_board_set_expression(ctx->b, [v respondsToSelector:@selector(floatValue)] ? [v floatValue] : -1.0f);
  else if ([key isEqualToString:@"flow"]) {
    float f = [v isKindOfClass:[NSString class]] ? ([v isEqualToString:@"parallel"] ? 1.0f : 0.0f) : [v floatValue];
    hb_post_param(ctx, HB_P_FLOW, f);
  } else if ([key isEqualToString:@"quality"]) {
    float q = [v floatValue];
    if ([v isKindOfClass:[NSString class]]) q = [v isEqualToString:@"hq4"] ? 2.0f : ([v isEqualToString:@"hq2"] ? 1.0f : 0.0f);
    hb_post_param(ctx, HB_P_QUALITY, q);
  }
}

static void hb_handle_action(hb_gui_ctx *ctx, int s, NSString *action, NSDictionary *d) {
  if (s < 0 || s >= HB_NUM_SLOTS || ![action isKindOfClass:[NSString class]]) return;
  hb_board *b = ctx->b;
  int type = hb_gui_slot_type(ctx, s);
  int engine = hb_desired_engine(b, s, type);
  if ([action isEqualToString:@"tap"]) {
    double now = CFAbsoluteTimeGetCurrent(), dt = now - ctx->tap_last[s];
    ctx->tap_last[s] = now;
    if (d[@"intervalMs"]) dt = [d[@"intervalMs"] doubleValue] * 0.001; /* UI-measured interval wins */
    if (dt > 0.08 && dt < 3.0) {
      ctx->tap_avg[s] = (ctx->tap_avg[s] > 0.0 && fabs(dt - ctx->tap_avg[s]) < 0.25 * ctx->tap_avg[s]) ? 0.6 * ctx->tap_avg[s] + 0.4 * dt : dt;
      float k = hb_pedal_time_to_knob(type, engine, (float)ctx->tap_avg[s]);
      if (k >= 0.0f) hb_post_param(ctx, hb_slot_pid(s, HB_SP_K1), k);
    }
  } else if ([action isEqualToString:@"loop_rec"]) hb_post(ctx, HB_MSG_LOOP, s, HB_LCMD_REC, 0.0f, 0);
  else if ([action isEqualToString:@"loop_play"]) hb_post(ctx, HB_MSG_LOOP, s, HB_LCMD_PLAY, 0.0f, 0);
  else if ([action isEqualToString:@"loop_stop"]) hb_post(ctx, HB_MSG_LOOP, s, HB_LCMD_STOP, 0.0f, 0);
  else if ([action isEqualToString:@"loop_clear"]) hb_post(ctx, HB_MSG_LOOP, s, HB_LCMD_CLEAR, 0.0f, 0);
  else if ([action isEqualToString:@"loop_dub"]) hb_post(ctx, HB_MSG_LOOP, s, HB_LCMD_DUB, 0.0f, 0);
  else if ([action isEqualToString:@"reverse"]) {
    float k = b->p[hb_slot_pid(s, HB_SP_K3)];
    hb_post_param(ctx, hb_slot_pid(s, HB_SP_K3), k > 0.666f ? 0.0f : 1.0f);
  } else if ([action isEqualToString:@"hold"] || [action isEqualToString:@"infinite"]) {
    id v = d[@"value"] ? d[@"value"] : d[@"on"];
    int on = v ? [v boolValue] : !((__atomic_load_n(&b->hold_mask, __ATOMIC_RELAXED) >> s) & 1u);
    hb_post(ctx, HB_MSG_HOLD, s, on, 0.0f, 0);
  }
}

@interface HB_SCHEME_CLASS : NSObject <WKURLSchemeHandler>
@property (nonatomic, retain) NSURL *rootUrl;
@end
@implementation HB_SCHEME_CLASS
- (void)dealloc { [_rootUrl release]; [super dealloc]; }
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
  (void)webView;
  NSString *path = task.request.URL.path;
  if ([path hasPrefix:@"/"]) path = [path substringFromIndex:1];
  if (path.length == 0) path = @"ui/index.html";
  NSURL *rootStd = [self.rootUrl URLByStandardizingPath];
  NSURL *fileUrl = [[rootStd URLByAppendingPathComponent:path] URLByStandardizingPath];
  NSInteger code = 200;
  NSData *data = nil;
  if (![[fileUrl path] hasPrefix:[rootStd path]]) code = 403;
  else { data = [NSData dataWithContentsOfURL:fileUrl]; if (!data) code = 404; }
  if (code != 200) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:code HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp]; [task didFinish]; return;
  }
  NSString *ext = [[fileUrl pathExtension] lowercaseString];
  NSString *mime = @"application/octet-stream";
  if ([ext isEqualToString:@"html"]) mime = @"text/html; charset=utf-8";
  else if ([ext isEqualToString:@"js"] || [ext isEqualToString:@"mjs"]) mime = @"application/javascript; charset=utf-8";
  else if ([ext isEqualToString:@"css"]) mime = @"text/css; charset=utf-8";
  else if ([ext isEqualToString:@"json"]) mime = @"application/json; charset=utf-8";
  else if ([ext isEqualToString:@"svg"]) mime = @"image/svg+xml";
  else if ([ext isEqualToString:@"png"]) mime = @"image/png";
  else if ([ext isEqualToString:@"jpg"] || [ext isEqualToString:@"jpeg"]) mime = @"image/jpeg";
  else if ([ext isEqualToString:@"webp"]) mime = @"image/webp";
  else if ([ext isEqualToString:@"woff2"]) mime = @"font/woff2";
  NSDictionary *hdrs = @{
    @"Content-Type": mime,
    @"Content-Length": [NSString stringWithFormat:@"%lu", (unsigned long)data.length],
    @"Access-Control-Allow-Origin": @"*",
    @"Cache-Control": @"no-cache"
  };
  NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:200 HTTPVersion:@"HTTP/1.1" headerFields:hdrs] autorelease];
  [task didReceiveResponse:resp];
  [task didReceiveData:data];
  [task didFinish];
}
- (void)webView:(WKWebView *)webView stopURLSchemeTask:(id<WKURLSchemeTask>)task { (void)webView; (void)task; }
@end

/* ---- neural amp models (.nam) / cab IRs (.wav): parsed here on the main thread, swapped in lock-free ---- */
static void hb_asset_result(hb_gui_ctx *ctx, int s, int kind, int ok, const char *err) {
  NSMutableString *j = [NSMutableString stringWithCapacity:256];
  [j appendFormat:@"{\"slot\":%d,\"kind\":\"%s\",\"ok\":%s,\"name\":", s, kind == HB_ASSET_NAM ? "nam" : "ir", ok ? "true" : "false"];
  hb_json_str(j, (s >= 0 && s < HB_NUM_SLOTS) ? hb_board_asset_name(ctx->b, s, kind) : "");
  [j appendString:@",\"error\":"]; hb_json_str(j, ok ? "" : (err && err[0] ? err : "could not load the file"));
  [j appendString:@"}"];
  hb_eval(ctx, [NSString stringWithFormat:@"if(window.__hbAssetResult)window.__hbAssetResult(%@);", j]);
  /* v4: {slot, kind, name, ok} after every load / clear */
  NSMutableString *f = [NSMutableString stringWithCapacity:160];
  [f appendFormat:@"{\"slot\":%d,\"kind\":\"%s\",\"name\":", s, kind == HB_ASSET_NAM ? "nam" : "ir"];
  hb_json_str(f, (s >= 0 && s < HB_NUM_SLOTS) ? hb_board_asset_name(ctx->b, s, kind) : "");
  [f appendFormat:@",\"ok\":%s}", ok ? "true" : "false"];
  hb_eval(ctx, [NSString stringWithFormat:@"if(window.__hbFileLoaded)window.__hbFileLoaded(%@);", f]);
}
static void hb_clear_file(hb_gui_ctx *ctx, int s, int kind) {
  if (s < 0 || s >= HB_NUM_SLOTS || kind < 0) { hb_asset_result(ctx, s, kind < 0 ? HB_ASSET_NAM : kind, 0, "bad slot or kind"); return; }
  char err[256] = {0};
  int ok = hb_board_load_asset(ctx->b, s, kind, "", 0, err, sizeof err) == 0;
  hb_asset_result(ctx, s, kind, ok, err);
  hb_mark_dirty(ctx->host); hb_push_state(ctx);
}
static void hb_load_asset(hb_gui_ctx *ctx, int s, int kind, NSString *path) {
  if (s < 0 || s >= HB_NUM_SLOTS) { hb_asset_result(ctx, s, kind, 0, "bad slot"); return; }
  char err[256] = {0};
  const char *p = [path isKindOfClass:[NSString class]] ? [[path stringByExpandingTildeInPath] fileSystemRepresentation] : "";
  int ok = hb_board_load_asset(ctx->b, s, kind, p ? p : "", 0, err, sizeof err) == 0;
  hb_asset_result(ctx, s, kind, ok, err);
  if (ok) { hb_mark_dirty(ctx->host); hb_push_state(ctx); }
}
static void hb_clear_assets(hb_gui_ctx *ctx, int s, int keep_nam, int keep_ir) {
  if (s < 0 || s >= HB_NUM_SLOTS) return;
  int changed = 0;
  if (!keep_nam && ctx->b->ast_path[HB_ASSET_NAM][s][0]) { hb_board_load_asset(ctx->b, s, HB_ASSET_NAM, "", 0, NULL, 0); changed = 1; }
  if (!keep_ir && ctx->b->ast_path[HB_ASSET_IR][s][0]) { hb_board_load_asset(ctx->b, s, HB_ASSET_IR, "", 0, NULL, 0); changed = 1; }
  if (changed) hb_mark_dirty(ctx->host);
}
static void hb_pick_asset(hb_gui_ctx *ctx, int s, int kind) {
  if (s < 0 || s >= HB_NUM_SLOTS) return;
  NSOpenPanel *op = [NSOpenPanel openPanel];
  op.canChooseFiles = YES; op.canChooseDirectories = NO; op.allowsMultipleSelection = NO;
  op.message = kind == HB_ASSET_NAM ? @"Choose a NAM neural amp model (.nam)" : @"Choose a cabinet impulse response (.wav)";
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
  op.allowedFileTypes = kind == HB_ASSET_NAM ? @[@"nam"] : @[@"wav", @"wave"];
#pragma clang diagnostic pop
  const char *cur = hb_board_asset_path(ctx->b, s, kind);
  if (cur && cur[0]) op.directoryURL = [[NSURL fileURLWithPath:[NSString stringWithUTF8String:cur]] URLByDeletingLastPathComponent];
  if ([op runModal] != NSModalResponseOK || !op.URL) { hb_eval(ctx, [NSString stringWithFormat:@"if(window.__hbAssetResult)window.__hbAssetResult({\"slot\":%d,\"kind\":\"%s\",\"ok\":false,\"cancelled\":true});", s, kind == HB_ASSET_NAM ? "nam" : "ir"]); return; }
  hb_load_asset(ctx, s, kind, op.URL.path);
}
static int hb_asset_kind_from(id v) {
  if ([v isKindOfClass:[NSString class]]) return [v isEqualToString:@"ir"] ? HB_ASSET_IR : ([v isEqualToString:@"nam"] ? HB_ASSET_NAM : -1);
  return -1;
}

@interface HB_HANDLER_CLASS : NSObject <WKScriptMessageHandler>
@property (nonatomic, assign) hb_gui_ctx *ctx;
@end
@implementation HB_HANDLER_CLASS
- (void)userContentController:(WKUserContentController *)ucc didReceiveScriptMessage:(WKScriptMessage *)msg {
  (void)ucc;
  hb_gui_ctx *ctx = self.ctx;
  if (!ctx || !ctx->b || ![msg.body isKindOfClass:[NSDictionary class]]) return;
  NSDictionary *d = (NSDictionary *)msg.body;
  NSString *type = d[@"type"];
  if (![type isKindOfClass:[NSString class]]) return;
  int s = d[@"slot"] ? hb_int(d[@"slot"], -1) : -1;
  int need_flush = 1;

  if ([type isEqualToString:@"ready"] || [type isEqualToString:@"getState"]) {
    ctx->page_ready = 1;
    hb_push_catalog(ctx);
    hb_push_state(ctx);
    return;
  } else if ([type isEqualToString:@"setSlotParam"] || [type isEqualToString:@"paramBegin"] || [type isEqualToString:@"paramEnd"]) {
    int j = hb_slot_key(d[@"param"]);
    if (s < 0 || s >= HB_NUM_SLOTS || j < 0) return;
    int id = hb_slot_pid(s, j);
    if ([type isEqualToString:@"paramBegin"]) { ctx->gesture[id] = 1; hb_post(ctx, HB_MSG_PARAM_BEGIN, s, id, 0.0f, 0); }
    else if ([type isEqualToString:@"paramEnd"]) { ctx->gesture[id] = 0; hb_post(ctx, HB_MSG_PARAM_END, s, id, 0.0f, 0); }
    else { float v = hb_param_clamp(id, hb_value_for(j, d[@"value"])); ctx->last_p[id] = v; hb_post_param(ctx, id, v); }
  } else if ([type isEqualToString:@"setSlotEngine"]) {
    if (s >= 0 && s < HB_NUM_SLOTS) hb_post_param(ctx, hb_slot_pid(s, HB_SP_ENGINE), hb_int(d[@"engine"], 0));
  } else if ([type isEqualToString:@"setSlotBypass"]) {
    if (s >= 0 && s < HB_NUM_SLOTS) hb_post_param(ctx, hb_slot_pid(s, HB_SP_BYPASS), [d[@"bypass"] boolValue] ? 1.0f : 0.0f);
  } else if ([type isEqualToString:@"setSlotSolo"]) {
    hb_post(ctx, HB_MSG_SOLO, s, [d[@"solo"] boolValue] ? 1 : 0, 0.0f, 0);
  } else if ([type isEqualToString:@"setPedalType"]) {
    int pedal = [d[@"model"] isKindOfClass:[NSString class]] ? hb_pedal_find([d[@"model"] UTF8String]) : 0;
    if (s >= 0 && s < HB_NUM_SLOTS && pedal) { hb_clear_assets(ctx, s, pedal == HB_PEDAL_NAM_RIG, hb_pedal_get(pedal)->amp); hb_post_set_pedal(ctx, s, pedal); }
  } else if ([type isEqualToString:@"reorderSlots"]) {
    NSArray *rows = d[@"rows"], *order = d[@"order"];
    if ([rows isKindOfClass:[NSArray class]] && rows.count == 2) {
      int rr[2][HB_ROW_SLOTS], n[2] = {0, 0};
      for (int r = 0; r < 2; r++) { NSArray *row = rows[r]; if (![row isKindOfClass:[NSArray class]]) return; for (id v in row) { if (n[r] >= HB_ROW_SLOTS) return; rr[r][n[r]++] = hb_int(v, -1); } }
      hb_post_rows(ctx, rr, n);
    } else if ([order isKindOfClass:[NSArray class]] && order.count == HB_NUM_SLOTS) {
      uint8_t o[HB_NUM_SLOTS];
      for (int i = 0; i < HB_NUM_SLOTS; i++) o[i] = (uint8_t)hb_clampi(hb_int(order[i], 0), 0, 15);
      hb_post(ctx, HB_MSG_ORDER, -1, 0, 0.0f, hb_order_pack(o));
    }
  } else if ([type isEqualToString:@"addPedal"]) {
    int pedal = [d[@"model"] isKindOfClass:[NSString class]] ? hb_pedal_find([d[@"model"] UTF8String]) : 0;
    int fs = (s >= 0 && s < HB_NUM_SLOTS && hb_gui_slot_type(ctx, s) == 0) ? s : hb_free_slot(ctx); /* honor the UI's slot id */
    if (!pedal || fs < 0) return;
    int rr[2][HB_ROW_SLOTS], n[2];
    hb_current_rows(ctx, rr, n);
    hb_post_set_pedal(ctx, fs, pedal);
    hb_row_insert(rr, n, hb_int(d[@"row"], 0), d[@"index"] ? hb_int(d[@"index"], -1) : -1, fs);
    hb_post_rows(ctx, rr, n);
  } else if ([type isEqualToString:@"removePedal"]) {
    if (s >= 0 && s < HB_NUM_SLOTS) { hb_clear_assets(ctx, s, 0, 0); hb_post_set_pedal(ctx, s, 0); }
  } else if ([type isEqualToString:@"duplicatePedal"]) {
    int t = (s >= 0 && s < HB_NUM_SLOTS) ? hb_gui_slot_type(ctx, s) : 0;
    int ns = d[@"newSlot"] ? hb_int(d[@"newSlot"], -1) : -1;
    int fs = (ns >= 0 && ns < HB_NUM_SLOTS && hb_gui_slot_type(ctx, ns) == 0) ? ns : hb_free_slot(ctx);
    if (!t || fs < 0) return;
    int rr[2][HB_ROW_SLOTS], n[2];
    hb_current_rows(ctx, rr, n);
    int row = 0, idx = -1;
    for (int r = 0; r < 2; r++) for (int i = 0; i < n[r]; i++) if (rr[r][i] == s) { row = r; idx = i + 1; }
    if (d[@"row"]) { row = hb_int(d[@"row"], row); idx = d[@"index"] ? hb_int(d[@"index"], idx) : idx; }
    hb_post_set_pedal(ctx, fs, t);
    hb_post(ctx, HB_MSG_COPY_SLOT, s, fs, 0.0f, 0);
    for (int k = 0; k < HB_NUM_ASSET_KINDS; k++) /* the copy gets its own instance of the same files */
      if (ctx->b->ast_path[k][s][0]) { char path[HB_ASSET_PATH]; memcpy(path, ctx->b->ast_path[k][s], HB_ASSET_PATH); hb_board_load_asset(ctx->b, fs, k, path, 1, NULL, 0); }
    hb_row_insert(rr, n, row, idx, fs);
    hb_post_rows(ctx, rr, n);
  } else if ([type isEqualToString:@"loadBoardPreset"]) {
    int idx = hb_int(d[@"index"], -1);
    if (idx < 0 || idx >= HB_NUM_BOARD_PRESETS) return;
    ctx->preset_index = idx;
    hb_post(ctx, HB_MSG_BOARD_PRESET, -1, idx, 0.0f, 0);
    for (int k = 0; k < HB_NUM_SLOTS; k++) { ctx->pend_type[k] = hb_board_presets[idx].slot[k].pedal; ctx->pend_mask |= 1u << k; hb_clear_assets(ctx, k, 0, 0); }
  } else if ([type isEqualToString:@"loadPedalPreset"]) {
    hb_post(ctx, HB_MSG_PEDAL_PRESET, s, hb_int(d[@"index"], -1), 0.0f, 0);
  } else if ([type isEqualToString:@"setGlobal"]) {
    hb_handle_global(ctx, d[@"key"], d[@"value"], d[@"db"]);
  } else if ([type isEqualToString:@"pedalAction"]) {
    hb_handle_action(ctx, s, d[@"action"], d);
  } else if ([type isEqualToString:@"setBoardState"]) {
    NSDictionary *st = d[@"state"];
    if ([st isKindOfClass:[NSDictionary class]]) { ctx->preset_index = -1; hb_apply_board_state(ctx, st); }
  } else if ([type isEqualToString:@"resetBoard"]) {
    hb_post(ctx, HB_MSG_RESET_BOARD, -1, 0, 0.0f, 0);
    for (int k = 0; k < HB_NUM_SLOTS; k++) { ctx->pend_type[k] = 0; ctx->pend_mask |= 1u << k; hb_clear_assets(ctx, k, 0, 0); }
  } else if ([type isEqualToString:@"loadNamFile"] || [type isEqualToString:@"loadIrFile"]) {
    hb_load_asset(ctx, s, [type isEqualToString:@"loadNamFile"] ? HB_ASSET_NAM : HB_ASSET_IR, d[@"path"]);
    need_flush = 0;
  } else if ([type isEqualToString:@"clearFile"]) {
    hb_clear_file(ctx, s, hb_asset_kind_from(d[@"kind"]));
    need_flush = 0;
  } else if ([type isEqualToString:@"pickFile"]) {
    int kind = hb_asset_kind_from(d[@"kind"]);
    if (kind >= 0) hb_pick_asset(ctx, s, kind);
    need_flush = 0;
  } else if ([type isEqualToString:@"setParamId"]) {
    hb_post_param(ctx, hb_int(d[@"id"], -1), [d[@"value"] floatValue]);
  } else {
    need_flush = 0;
  }
  if (need_flush) hb_request_flush(ctx->host);
}
@end

static NSURL *hb_find_ui_root(void) {
  NSBundle *bn = [NSBundle bundleForClass:[HB_HANDLER_CLASS class]];
  NSURL *res = [[bn resourceURL] URLByAppendingPathComponent:@"hypnoboard-root"];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[res URLByAppendingPathComponent:@"ui/index.html"] path]]) return res;
#ifdef HB_DEV_UI_FALLBACK
  NSURL *dev = [NSURL fileURLWithPath:@HB_DEV_UI_FALLBACK];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[dev URLByAppendingPathComponent:@"ui/index.html"] path]]) return dev;
#endif
  return nil;
}

static void hb_timer_tick(hb_gui_ctx *ctx) {
  if (!ctx || !ctx->visible || !ctx->webview || !ctx->b || !ctx->page_ready) return;
  hb_board *b = ctx->b;
  ctx->tick++;
  if ((ctx->tick & 15) == 0) hb_board_collect_assets(b); /* free models / IRs the audio thread retired */
  /* host automation / preset / drained-GUI changes -> push the board state (skip ids under a GUI gesture) */
  if (ctx->have_last && (ctx->tick & 1) == 0) {
    int changed = __atomic_load_n(&b->order_desired, __ATOMIC_ACQUIRE) != ctx->last_order ||
                  __atomic_load_n(&b->solo_mask, __ATOMIC_RELAXED) != ctx->last_solo ||
                  __atomic_load_n(&b->hold_mask, __ATOMIC_RELAXED) != ctx->last_hold ||
                  hb_asset_sig(b) != ctx->last_asset_sig ||
                  hb_board_tuner_mute(b) != ctx->last_tmute;
    for (int id = 0; id < HB_MAX_PARAM_ID && !changed; id++)
      if (!ctx->gesture[id] && b->p[id] != ctx->last_p[id]) changed = 1;
    if (changed) hb_push_state(ctx);
  }
  hb_push_telemetry(ctx);
}

extern "C" void *hb_gui_create(hb_board *board, const clap_host_t *host) {
  hb_gui_ctx *ctx = (hb_gui_ctx *)calloc(1, sizeof(hb_gui_ctx));
  if (!ctx) return NULL;
  ctx->b = board;
  ctx->host = host;
  ctx->width = 1240;
  ctx->height = 460;
  ctx->visible = 1;
  ctx->preset_index = 0;

  NSRect frame = NSMakeRect(0, 0, ctx->width, ctx->height);
  ctx->container = [[NSView alloc] initWithFrame:frame];
  [ctx->container setAutoresizingMask:(NSViewWidthSizable | NSViewHeightSizable)];

  WKWebViewConfiguration *cfg = [[[WKWebViewConfiguration alloc] init] autorelease];
  HB_HANDLER_CLASS *h = [[HB_HANDLER_CLASS alloc] init];
  h.ctx = ctx;
  ctx->handler = h;
  [cfg.userContentController addScriptMessageHandler:h name:@"hb"];

  NSURL *root = hb_find_ui_root();
  if (root) {
    HB_SCHEME_CLASS *sh = [[HB_SCHEME_CLASS alloc] init];
    sh.rootUrl = root;
    ctx->schemeHandler = sh;
    [cfg setURLSchemeHandler:sh forURLScheme:@"hb-ui"];
  }
  ctx->webview = [[WKWebView alloc] initWithFrame:frame configuration:cfg];
  [ctx->webview setAutoresizingMask:(NSViewWidthSizable | NSViewHeightSizable)];
  @try { [ctx->webview setValue:@NO forKey:@"drawsBackground"]; } @catch (NSException *e) { (void)e; }
  [ctx->container addSubview:ctx->webview];
  if (root) [ctx->webview loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:@"hb-ui://local/ui/index.html"]]];

  ctx->timer = [[NSTimer scheduledTimerWithTimeInterval:(1.0 / 60.0) repeats:YES block:^(NSTimer *tm) {
    (void)tm;
    hb_timer_tick(ctx);
  }] retain];
  return ctx;
}

extern "C" void hb_gui_destroy(void *ptr) {
  hb_gui_ctx *ctx = (hb_gui_ctx *)ptr;
  if (!ctx) return;
  if (ctx->timer) { [ctx->timer invalidate]; [ctx->timer release]; ctx->timer = nil; }
  if (ctx->webview) {
    [[ctx->webview configuration].userContentController removeScriptMessageHandlerForName:@"hb"];
    [ctx->webview removeFromSuperview];
    [ctx->webview release];
    ctx->webview = nil;
  }
  if (ctx->container) { [ctx->container removeFromSuperview]; [ctx->container release]; ctx->container = nil; }
  if (ctx->handler) { ((HB_HANDLER_CLASS *)ctx->handler).ctx = NULL; [ctx->handler release]; ctx->handler = nil; }
  if (ctx->schemeHandler) { [ctx->schemeHandler release]; ctx->schemeHandler = nil; }
  free(ctx);
}

extern "C" void hb_gui_get_size(void *ptr, uint32_t *w, uint32_t *h) {
  hb_gui_ctx *ctx = (hb_gui_ctx *)ptr;
  *w = ctx ? ctx->width : 1240;
  *h = ctx ? ctx->height : 460;
}
extern "C" bool hb_gui_set_size(void *ptr, uint32_t w, uint32_t h) {
  hb_gui_ctx *ctx = (hb_gui_ctx *)ptr;
  if (!ctx) return false;
  ctx->width = w; ctx->height = h;
  NSRect f = NSMakeRect(0, 0, w, h);
  if (ctx->container) [ctx->container setFrame:f];
  if (ctx->webview) [ctx->webview setFrame:f];
  return true;
}
extern "C" bool hb_gui_set_parent(void *ptr, void *nsview_ptr) {
  hb_gui_ctx *ctx = (hb_gui_ctx *)ptr;
  if (!ctx || !nsview_ptr || !ctx->container) return false;
  NSView *parent = (NSView *)nsview_ptr;
  [ctx->container setFrame:parent.bounds];
  [parent addSubview:ctx->container];
  return true;
}
extern "C" void hb_gui_set_visible(void *ptr, bool visible) {
  hb_gui_ctx *ctx = (hb_gui_ctx *)ptr;
  if (!ctx) return;
  ctx->visible = visible ? 1 : 0;
  if (ctx->container) [ctx->container setHidden:!visible];
}
#endif
