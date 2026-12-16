/*
 * HypnoHarmony Native macOS GUI — Thread-Safe SPSC WKWebView Bridge.
 * Serves the hardware-modern HTML/CSS/Canvas UI from the plugin bundle and streams
 * 30 fps lock-free telemetry (pitch, detected chord, active MIDI keys, voice meters).
 */
#ifdef __APPLE__
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <clap/clap.h>
#include <math.h>
#include <string.h>
#include "hh_core.h"

#ifndef HH_OBJC_SUFFIX
#define HH_OBJC_SUFFIX Default
#endif
#define HH_CONCAT2(a, b) a##b
#define HH_CONCAT(a, b) HH_CONCAT2(a, b)
#define HH_HANDLER_CLASS HH_CONCAT(HHMsgHandler_, HH_OBJC_SUFFIX)
#define HH_SCHEME_CLASS  HH_CONCAT(HHSchemeHandler_, HH_OBJC_SUFFIX)

typedef struct hh_gui_ctx {
  hh_dsp *dsp;
  const clap_host_t *host;
  NSView *container;
  WKWebView *webview;
  NSTimer *timer;
  id handler;
  id schemeHandler;
  uint32_t width, height;
  int visible;
  uint8_t gui_gesture[HH_NUM_PARAMS];
  float last_p[HH_NUM_PARAMS];
  int have_last_p;
  uint32_t name_gen;    /* last dsp->ui_preset_gen pushed to the page */
} hh_gui_ctx;

static inline float hh_safe_f(float x) { return isfinite(x) ? x : 0.0f; }

static void hh_request_flush(const clap_host_t *host) {
  if (!host || !host->get_extension) return;
  const clap_host_params_t *hp = (const clap_host_params_t *)host->get_extension(host, CLAP_EXT_PARAMS);
  if (hp && hp->request_flush) hp->request_flush(host);
}

@interface HH_SCHEME_CLASS : NSObject <WKURLSchemeHandler>
@property (nonatomic, retain) NSURL *rootUrl;
@end

@implementation HH_SCHEME_CLASS
- (void)dealloc { [_rootUrl release]; [super dealloc]; }
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
  (void)webView;
  NSString *path = task.request.URL.path;
  if ([path hasPrefix:@"/"]) path = [path substringFromIndex:1];
  if (path.length == 0) path = @"ui/index.html";
  NSURL *rootStd = [self.rootUrl URLByStandardizingPath];
  NSURL *fileUrl = [[rootStd URLByAppendingPathComponent:path] URLByStandardizingPath];
  if (![[fileUrl path] hasPrefix:[rootStd path]]) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:403 HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp]; [task didFinish]; return;
  }
  NSData *data = [NSData dataWithContentsOfURL:fileUrl];
  if (!data) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:404 HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp]; [task didFinish]; return;
  }
  NSString *ext = [[fileUrl pathExtension] lowercaseString];
  NSString *mime = @"application/octet-stream";
  if ([ext isEqualToString:@"html"]) mime = @"text/html; charset=utf-8";
  else if ([ext isEqualToString:@"js"]) mime = @"application/javascript; charset=utf-8";
  else if ([ext isEqualToString:@"css"]) mime = @"text/css; charset=utf-8";
  else if ([ext isEqualToString:@"json"]) mime = @"application/json; charset=utf-8";
  else if ([ext isEqualToString:@"svg"]) mime = @"image/svg+xml";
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

@interface HH_HANDLER_CLASS : NSObject <WKScriptMessageHandler>
@property (nonatomic, assign) hh_gui_ctx *ctx;
@end

static void hh_push_full_state(hh_gui_ctx *ctx) {
  if (!ctx || !ctx->webview || !ctx->dsp) return;
  NSMutableString *arr = [NSMutableString stringWithString:@"["];
  for (int i = 0; i < HH_NUM_PARAMS; i++) {
    float v = hh_safe_f(ctx->dsp->p[i]);
    ctx->last_p[i] = v;
    [arr appendFormat:@"%s%.4f", (i ? "," : ""), v];
  }
  ctx->have_last_p = 1;
  [arr appendString:@"]"];
  NSString *js = [NSString stringWithFormat:@"if(window.__hhApplyState)window.__hhApplyState(%@);", arr];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}

static NSString *hh_json_string(id obj);
static void hh_push_preset_name(hh_gui_ctx *ctx) {
  if (!ctx || !ctx->webview || !ctx->dsp) return;
  ctx->name_gen = ctx->dsp->ui_preset_gen;
  NSString *nm = [NSString stringWithUTF8String:ctx->dsp->ui_preset];
  if (!nm) nm = @"";
  NSString *js = [NSString stringWithFormat:@"if(window.__hhPresetName)window.__hhPresetName(%@);", hh_json_string(@[nm])];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}

static void hh_push_presets(hh_gui_ctx *ctx) {
  if (!ctx || !ctx->webview) return;
  NSMutableString *json = [NSMutableString stringWithString:@"["];
  for (int i = 0; i < HH_NUM_PRESETS; i++) {
    float vals[HH_NUM_PARAMS];
    hh_apply_preset(vals, i);
    if (i) [json appendString:@","];
    [json appendFormat:@"{\"name\":\"%s\",\"category\":\"%s\",\"desc\":\"%s\",\"values\":[",
     hh_presets[i].name, hh_presets[i].category, hh_presets[i].desc];
    for (int k = 0; k < HH_NUM_PARAMS; k++) {
      [json appendFormat:@"%s%.3f", (k ? "," : ""), vals[k]];
    }
    [json appendString:@"]}"];
  }
  [json appendString:@"]"];
  NSString *js = [NSString stringWithFormat:@"if(window.__hhSetPresets)window.__hhSetPresets(%@);", json];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}


/* ---- User presets & favorites: JSON files under ~/Library/Application Support/HypnoHarmony/ ----
 * All of this runs on the main thread (WKScriptMessageHandler callbacks), never the audio thread. */
static NSString *hh_support_dir(void) {
  NSArray *dirs = NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory, NSUserDomainMask, YES);
  NSString *base = dirs.count ? dirs[0] : [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support"];
  return [base stringByAppendingPathComponent:@"HypnoHarmony"];
}
static NSString *hh_user_preset_dir(void) {
  NSString *dir = [hh_support_dir() stringByAppendingPathComponent:@"Presets"];
  [[NSFileManager defaultManager] createDirectoryAtPath:dir withIntermediateDirectories:YES attributes:nil error:nil];
  return dir;
}
/* Preset name -> safe file name (no path separators, no leading dot, bounded length) */
static NSString *hh_preset_file_for_name(NSString *name) {
  if (![name isKindOfClass:[NSString class]]) return nil;
  NSString *t = [name stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
  if (t.length == 0) return nil;
  NSMutableString *safe = [NSMutableString string];
  for (NSUInteger i = 0; i < t.length && safe.length < 80; i++) {
    unichar c = [t characterAtIndex:i];
    if (c == '/' || c == '\\' || c == ':' || c < 32 || c == 127) [safe appendString:@"_"];
    else [safe appendFormat:@"%C", c];
  }
  while ([safe hasPrefix:@"."]) [safe replaceCharactersInRange:NSMakeRange(0, 1) withString:@"_"];
  if (safe.length == 0) return nil;
  return [[hh_user_preset_dir() stringByAppendingPathComponent:safe] stringByAppendingPathExtension:@"json"];
}
static NSString *hh_json_string(id obj) {
  if (!obj) return @"null";
  NSData *data = [NSJSONSerialization dataWithJSONObject:obj options:0 error:nil];
  if (!data) return @"null";
  NSString *s = [[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] autorelease];
  /* U+2028/2029 are valid JSON but end a JS statement */
  s = [s stringByReplacingOccurrencesOfString:@" " withString:@"\\u2028"];
  s = [s stringByReplacingOccurrencesOfString:@" " withString:@"\\u2029"];
  return s;
}
static void hh_push_user_presets(hh_gui_ctx *ctx, NSString *error) {
  if (!ctx || !ctx->webview) return;
  NSFileManager *fm = [NSFileManager defaultManager];
  NSString *dir = hh_user_preset_dir();
  NSMutableArray *list = [NSMutableArray array];
  NSArray *files = [[fm contentsOfDirectoryAtPath:dir error:nil] sortedArrayUsingSelector:@selector(localizedCaseInsensitiveCompare:)];
  for (NSString *f in files) {
    if (![[f pathExtension] isEqualToString:@"json"]) continue;
    NSData *data = [NSData dataWithContentsOfFile:[dir stringByAppendingPathComponent:f]];
    if (!data || data.length > 256 * 1024) continue;
    id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
    if (![obj isKindOfClass:[NSDictionary class]]) continue;
    NSDictionary *pd = (NSDictionary *)obj;
    NSArray *vals = pd[@"values"];
    if (![pd[@"name"] isKindOfClass:[NSString class]] || ![vals isKindOfClass:[NSArray class]]) continue;
    NSMutableArray *nums = [NSMutableArray arrayWithCapacity:vals.count];
    for (id v in vals) [nums addObject:([v isKindOfClass:[NSNumber class]] ? v : [NSNull null])];
    [list addObject:@{
      @"name": pd[@"name"],
      @"category": [pd[@"category"] isKindOfClass:[NSString class]] ? pd[@"category"] : @"User",
      @"desc": [pd[@"desc"] isKindOfClass:[NSString class]] ? pd[@"desc"] : @"",
      @"values": nums
    }];
  }
  NSArray *favs = @[];
  NSData *fd = [NSData dataWithContentsOfFile:[hh_support_dir() stringByAppendingPathComponent:@"favorites.json"]];
  if (fd) {
    id fo = [NSJSONSerialization JSONObjectWithData:fd options:0 error:nil];
    if ([fo isKindOfClass:[NSArray class]]) favs = fo;
  }
  NSDictionary *payload = @{ @"presets": list, @"favorites": favs, @"error": error ? error : [NSNull null] };
  NSString *js = [NSString stringWithFormat:@"if(window.__hhUserPresets)window.__hhUserPresets(%@);", hh_json_string(payload)];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}
static NSString *hh_write_user_preset(NSDictionary *d) {
  NSString *path = hh_preset_file_for_name(d[@"name"]);
  if (!path) return @"Please type a preset name.";
  NSArray *vals = d[@"values"];
  if (![vals isKindOfClass:[NSArray class]]) return @"Preset had no settings to save.";
  NSMutableArray *nums = [NSMutableArray arrayWithCapacity:HH_NUM_PARAMS];
  for (int i = 0; i < HH_NUM_PARAMS; i++) {
    float v = (i < (int)vals.count && [vals[i] isKindOfClass:[NSNumber class]]) ? [vals[i] floatValue] : hh_param_table[i].def;
    [nums addObject:@(hh_clampf(v, hh_param_table[i].min, hh_param_table[i].max))];
  }
  NSString *name = [d[@"name"] stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
  NSDictionary *obj = @{
    @"format": @"HypnoHarmony preset", @"version": @1, @"name": name,
    @"category": [d[@"category"] isKindOfClass:[NSString class]] ? d[@"category"] : @"User",
    @"desc": [d[@"desc"] isKindOfClass:[NSString class]] ? d[@"desc"] : @"",
    @"values": nums
  };
  BOOL exists = [[NSFileManager defaultManager] fileExistsAtPath:path];
  if (exists && ![d[@"overwrite"] boolValue]) return @"A preset with that name already exists.";
  NSData *data = [NSJSONSerialization dataWithJSONObject:obj options:NSJSONWritingPrettyPrinted error:nil];
  if (!data || ![data writeToFile:path atomically:YES]) return @"Could not save the preset file.";
  return nil;
}

@implementation HH_HANDLER_CLASS
- (void)userContentController:(WKUserContentController *)ucc didReceiveScriptMessage:(WKScriptMessage *)msg {
  (void)ucc;
  if (!self.ctx || !self.ctx->dsp) return;
  if (![msg.body isKindOfClass:[NSDictionary class]]) return;
  NSDictionary *d = (NSDictionary *)msg.body;
  NSString *type = d[@"type"];
  hh_dsp *s = self.ctx->dsp;

  if ([type isEqualToString:@"getState"]) {
    hh_push_presets(self.ctx);
    hh_push_full_state(self.ctx);
    hh_push_preset_name(self.ctx);
    return;
  }
  if ([type isEqualToString:@"presetName"]) {
    /* Remember which preset the editor shows, so the song reopens with the same name */
    NSString *nm = [d[@"key"] isKindOfClass:[NSString class]] ? d[@"key"] : @"";
    const char *u = nm.UTF8String;
    size_t n = u ? strlen(u) : 0, cap = sizeof s->ui_preset - 1;
    if (n > cap) { n = cap; while (n > 0 && ((unsigned char)u[n] & 0xC0) == 0x80) n--; } /* don't cut a UTF-8 character */
    if (u) memcpy(s->ui_preset, u, n);
    s->ui_preset[n] = 0;
    return;
  }
  if ([type isEqualToString:@"loadPreset"]) {
    NSArray *vals = d[@"values"];
    if ([vals isKindOfClass:[NSArray class]]) {
      NSUInteger cnt = vals.count < HH_NUM_PARAMS ? vals.count : HH_NUM_PARAMS;
      for (NSUInteger i = 0; i < cnt; i++) {
        hh_gui_msg pm = {HH_MSG_PARAM, (int)i, [vals[i] floatValue]};
        self.ctx->last_p[i] = hh_clampf(pm.value, hh_param_table[i].min, hh_param_table[i].max);
        hh_spsc_push(&s->gui_q, pm);
      }
      hh_request_flush(self.ctx->host);
    }
    return;
  }
  if ([type isEqualToString:@"setParams"]) {
    /* Bulk change (user preset, undo/redo, A/B): each value goes through the normal
     * begin -> value -> end gesture path so hosts record it as automation. */
    NSArray *ids = d[@"ids"], *vals = d[@"values"];
    if ([ids isKindOfClass:[NSArray class]] && [vals isKindOfClass:[NSArray class]]) {
      NSUInteger cnt = ids.count < vals.count ? ids.count : vals.count;
      for (NSUInteger i = 0; i < cnt; i++) {
        int id_ = [ids[i] intValue];
        if (id_ < 0 || id_ >= HH_NUM_PARAMS) continue;
        float v = hh_clampf([vals[i] floatValue], hh_param_table[id_].min, hh_param_table[id_].max);
        hh_gui_msg b = {HH_MSG_PARAM_BEGIN, id_, 0.0f};
        hh_gui_msg pm = {HH_MSG_PARAM, id_, v};
        hh_gui_msg e = {HH_MSG_PARAM_END, id_, 0.0f};
        hh_spsc_push(&s->gui_q, b);
        hh_spsc_push(&s->gui_q, pm);
        hh_spsc_push(&s->gui_q, e);
        self.ctx->last_p[id_] = v;
      }
      hh_request_flush(self.ctx->host);
    }
    return;
  }
  if ([type isEqualToString:@"listUserPresets"]) { hh_push_user_presets(self.ctx, nil); return; }
  if ([type isEqualToString:@"saveUserPreset"]) {
    hh_push_user_presets(self.ctx, hh_write_user_preset(d));
    return;
  }
  if ([type isEqualToString:@"deleteUserPreset"]) {
    NSString *path = hh_preset_file_for_name(d[@"name"]);
    NSString *err = nil;
    if (!path || ![[NSFileManager defaultManager] removeItemAtPath:path error:nil]) err = @"Could not delete that preset.";
    hh_push_user_presets(self.ctx, err);
    return;
  }
  if ([type isEqualToString:@"renameUserPreset"]) {
    NSString *from = hh_preset_file_for_name(d[@"from"]);
    NSString *to = hh_preset_file_for_name(d[@"to"]);
    NSString *err = nil;
    if (!from || !to) err = @"Please type a preset name.";
    else if (![from isEqualToString:to] && [[NSFileManager defaultManager] fileExistsAtPath:to]) err = @"A preset with that name already exists.";
    else {
      NSData *data = [NSData dataWithContentsOfFile:from];
      id obj = data ? [NSJSONSerialization JSONObjectWithData:data options:NSJSONReadingMutableContainers error:nil] : nil;
      if (![obj isKindOfClass:[NSMutableDictionary class]]) err = @"Could not read that preset.";
      else {
        NSMutableDictionary *md = (NSMutableDictionary *)obj;
        md[@"name"] = [d[@"to"] stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        md[@"overwrite"] = @YES;
        err = hh_write_user_preset(md);
        if (!err && ![from isEqualToString:to]) [[NSFileManager defaultManager] removeItemAtPath:from error:nil];
      }
    }
    hh_push_user_presets(self.ctx, err);
    return;
  }
  if ([type isEqualToString:@"saveFavorites"]) {
    NSArray *favs = d[@"list"];
    if ([favs isKindOfClass:[NSArray class]]) {
      NSMutableArray *clean = [NSMutableArray array];
      for (id f in favs) if ([f isKindOfClass:[NSString class]] && clean.count < 2000) [clean addObject:f];
      [[NSFileManager defaultManager] createDirectoryAtPath:hh_support_dir() withIntermediateDirectories:YES attributes:nil error:nil];
      NSData *data = [NSJSONSerialization dataWithJSONObject:clean options:0 error:nil];
      [data writeToFile:[hh_support_dir() stringByAppendingPathComponent:@"favorites.json"] atomically:YES];
    }
    return;
  }
  hh_gui_msg gm; memset(&gm, 0, sizeof gm);
  int need_flush = 0;
  if ([type isEqualToString:@"paramBegin"]) {
    gm.type = HH_MSG_PARAM_BEGIN; gm.id = [d[@"id"] intValue];
    if (gm.id >= 0 && gm.id < HH_NUM_PARAMS) self.ctx->gui_gesture[gm.id] = 1;
    need_flush = 1;
  } else if ([type isEqualToString:@"paramEnd"]) {
    gm.type = HH_MSG_PARAM_END; gm.id = [d[@"id"] intValue];
    if (gm.id >= 0 && gm.id < HH_NUM_PARAMS) self.ctx->gui_gesture[gm.id] = 0;
    need_flush = 1;
  } else if ([type isEqualToString:@"param"]) {
    gm.type = HH_MSG_PARAM; gm.id = [d[@"id"] intValue]; gm.value = [d[@"value"] floatValue];
    if (gm.id >= 0 && gm.id < HH_NUM_PARAMS) {
      self.ctx->last_p[gm.id] = hh_clampf(gm.value, hh_param_table[gm.id].min, hh_param_table[gm.id].max);
    }
    need_flush = 1;
  } else if ([type isEqualToString:@"reset"]) {
    gm.type = HH_MSG_RESET; need_flush = 1;
  } else if ([type isEqualToString:@"noteOn"]) {
    gm.type = HH_MSG_MIDI_NOTE_ON; gm.id = [d[@"key"] intValue]; gm.value = [d[@"vel"] floatValue];
  } else if ([type isEqualToString:@"noteOff"]) {
    gm.type = HH_MSG_MIDI_NOTE_OFF; gm.id = [d[@"key"] intValue];
  } else {
    return;
  }
  hh_spsc_push(&s->gui_q, gm);
  if (need_flush) hh_request_flush(self.ctx->host);
}
@end

static NSURL *hh_find_ui_root(void) {
  NSBundle *b = [NSBundle bundleForClass:[HH_HANDLER_CLASS class]];
  NSURL *res = [[b resourceURL] URLByAppendingPathComponent:@"hypnoharmony-root"];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[res URLByAppendingPathComponent:@"ui/index.html"] path]]) {
    return res;
  }
#ifdef HH_DEV_UI_FALLBACK
  /* Developer-only: load the UI straight from a source checkout (define HH_DEV_UI_FALLBACK="<path>") */
  NSURL *dev = [NSURL fileURLWithPath:@HH_DEV_UI_FALLBACK];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[dev URLByAppendingPathComponent:@"ui/index.html"] path]]) {
    return dev;
  }
#endif
  return nil;
}

static void hh_timer_tick(hh_gui_ctx *ctx) {
  if (!ctx || !ctx->visible || !ctx->webview || !ctx->dsp) return;
  hh_dsp *d = ctx->dsp;

  /* MIDI Program Change loaded a factory preset on the audio thread: show its name */
  hh_sync_pc_name(d);
  /* A song (state) load changed the preset name */
  if (d->ui_preset_gen != ctx->name_gen) hh_push_preset_name(ctx);

  /* Push host-automated parameter changes */
  /* Skip while GUI edits are still queued for the audio thread: d->p would be stale and
   * pushing it would make the UI jump back for a frame (preset loads, undo). */
  int gui_pending = __atomic_load_n(&d->gui_q.head, __ATOMIC_ACQUIRE) != __atomic_load_n(&d->gui_q.tail, __ATOMIC_ACQUIRE);
  if (ctx->have_last_p && !gui_pending) {
    int changed = 0;
    for (int i = 0; i < HH_NUM_PARAMS; i++) {
      if (!ctx->gui_gesture[i] && fabsf(d->p[i] - ctx->last_p[i]) > 1e-4f) { changed = 1; break; }
    }
    if (changed) hh_push_full_state(ctx);
  }

  /* Push 30 fps telemetry snapshot */
  hh_telemetry t = d->tel;
  NSMutableString *held = [NSMutableString stringWithString:@"["];
  int first = 1;
  for (int k = 36; k <= 84; k++) {
    if (t.midi_held[k >> 3] & (1u << (k & 7))) {
      [held appendFormat:@"%s%d", first ? "" : ",", k];
      first = 0;
    }
  }
  [held appendString:@"]"];

  NSString *js = [NSString stringWithFormat:
    @"if(window.__hhTelemetry)window.__hhTelemetry({"
     "leadMidi:%.2f,voicing:%.2f,leadRms:%.4f,scRms:%.4f,outL:%.4f,outR:%.4f,"
     "chordRoot:%d,chordQual:%d,chordConf:%.2f,detKey:%d,detScale:%d,"
     "vRms:[%.4f,%.4f,%.4f,%.4f],vMidi:[%.2f,%.2f,%.2f,%.2f],vAct:[%d,%d,%d,%d],"
     "midiHeld:%@});",
    hh_safe_f(t.lead_midi), hh_safe_f(t.voicing), hh_safe_f(t.lead_rms), hh_safe_f(t.sc_rms),
    hh_safe_f(t.out_rms_l), hh_safe_f(t.out_rms_r),
    t.chord_root, t.chord_quality, hh_safe_f(t.chord_conf), t.detected_key, t.detected_scale,
    hh_safe_f(t.voice_rms[0]), hh_safe_f(t.voice_rms[1]), hh_safe_f(t.voice_rms[2]), hh_safe_f(t.voice_rms[3]),
    hh_safe_f(t.voice_midi[0]), hh_safe_f(t.voice_midi[1]), hh_safe_f(t.voice_midi[2]), hh_safe_f(t.voice_midi[3]),
    t.voice_active[0], t.voice_active[1], t.voice_active[2], t.voice_active[3],
    held
  ];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}

extern "C" void *hh_gui_create(hh_dsp *dsp, const clap_host_t *host) {
  hh_gui_ctx *ctx = (hh_gui_ctx *)calloc(1, sizeof(hh_gui_ctx));
  if (!ctx) return NULL;
  ctx->dsp = dsp;
  ctx->host = host;
  ctx->width = 1080;
  ctx->height = 720;
  ctx->visible = 1;
  ctx->name_gen = dsp ? dsp->ui_preset_gen : 0;
  if (dsp) hh_sync_pc_name(dsp);

  NSRect frame = NSMakeRect(0, 0, ctx->width, ctx->height);
  ctx->container = [[NSView alloc] initWithFrame:frame];
  [ctx->container setAutoresizingMask:(NSViewWidthSizable | NSViewHeightSizable)];

  WKWebViewConfiguration *cfg = [[[WKWebViewConfiguration alloc] init] autorelease];
  HH_HANDLER_CLASS *h = [[HH_HANDLER_CLASS alloc] init];
  h.ctx = ctx;
  ctx->handler = h;
  [cfg.userContentController addScriptMessageHandler:h name:@"hh"];

  NSURL *root = hh_find_ui_root();
  if (root) {
    HH_SCHEME_CLASS *sh = [[HH_SCHEME_CLASS alloc] init];
    sh.rootUrl = root;
    ctx->schemeHandler = sh;
    [cfg setURLSchemeHandler:sh forURLScheme:@"hh-ui"];
  }

  ctx->webview = [[WKWebView alloc] initWithFrame:frame configuration:cfg];
  [ctx->webview setAutoresizingMask:(NSViewWidthSizable | NSViewHeightSizable)];
  /* Transparent background is a private KVC key; guard it so a future WebKit can't throw here */
  @try {
    [ctx->webview setValue:@NO forKey:@"drawsBackground"];
  } @catch (NSException *e) {
    (void)e;
  }
  [ctx->container addSubview:ctx->webview];

  if (root) {
    [ctx->webview loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:@"hh-ui://local/ui/index.html"]]];
  }

  ctx->timer = [[NSTimer scheduledTimerWithTimeInterval:(1.0 / 30.0) repeats:YES block:^(NSTimer *tm) {
    (void)tm;
    hh_timer_tick(ctx);
  }] retain];

  return ctx;
}

extern "C" void hh_gui_destroy(void *ptr) {
  hh_gui_ctx *ctx = (hh_gui_ctx *)ptr;
  if (!ctx) return;
  if (ctx->timer) { [ctx->timer invalidate]; [ctx->timer release]; ctx->timer = nil; }
  if (ctx->webview) {
    [[ctx->webview configuration].userContentController removeScriptMessageHandlerForName:@"hh"];
    [ctx->webview removeFromSuperview];
    [ctx->webview release];
    ctx->webview = nil;
  }
  if (ctx->container) { [ctx->container removeFromSuperview]; [ctx->container release]; ctx->container = nil; }
  if (ctx->handler) {
    ((HH_HANDLER_CLASS *)ctx->handler).ctx = NULL; /* WebKit may still deliver a queued message; it must not see freed memory */
    [ctx->handler release];
    ctx->handler = nil;
  }
  if (ctx->schemeHandler) { [ctx->schemeHandler release]; ctx->schemeHandler = nil; }
  free(ctx);
}

extern "C" void hh_gui_get_size(void *ptr, uint32_t *w, uint32_t *h) {
  hh_gui_ctx *ctx = (hh_gui_ctx *)ptr;
  *w = ctx ? ctx->width : 1080;
  *h = ctx ? ctx->height : 720;
}

extern "C" bool hh_gui_set_size(void *ptr, uint32_t w, uint32_t h) {
  hh_gui_ctx *ctx = (hh_gui_ctx *)ptr;
  if (!ctx) return false;
  ctx->width = w; ctx->height = h;
  NSRect f = NSMakeRect(0, 0, w, h);
  if (ctx->container) [ctx->container setFrame:f];
  if (ctx->webview) [ctx->webview setFrame:f];
  return true;
}

extern "C" bool hh_gui_set_parent(void *ptr, void *nsview_ptr) {
  hh_gui_ctx *ctx = (hh_gui_ctx *)ptr;
  if (!ctx || !nsview_ptr || !ctx->container) return false;
  NSView *parent = (NSView *)nsview_ptr;
  [ctx->container setFrame:parent.bounds];
  [parent addSubview:ctx->container];
  return true;
}

extern "C" void hh_gui_set_visible(void *ptr, bool visible) {
  hh_gui_ctx *ctx = (hh_gui_ctx *)ptr;
  if (!ctx) return;
  ctx->visible = visible ? 1 : 0;
  if (ctx->container) [ctx->container setHidden:!visible];
}
#endif
