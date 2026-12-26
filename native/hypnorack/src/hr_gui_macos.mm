/*
 * HypnoRack Native macOS GUI — Thread-Safe SPSC WKWebView Bridge with WKURLSchemeHandler.
 * Serves hardware wood-rack HTML/CSS/Canvas UIs directly from the plugin bundle.
 */
#ifdef __APPLE__
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <clap/clap.h>
#include <math.h>
#include <string.h>
#include "hr_plugin_select.h"

#ifndef HR_OBJC_SUFFIX
#define HR_OBJC_SUFFIX Default
#endif
#define HR_CONCAT2(a, b) a##b
#define HR_CONCAT(a, b) HR_CONCAT2(a, b)
#define HR_HANDLER_CLASS HR_CONCAT(HRMsgHandler_, HR_OBJC_SUFFIX)
#define HR_SCHEME_CLASS  HR_CONCAT(HRSchemeHandler_, HR_OBJC_SUFFIX)

typedef struct hr_gui_ctx {
  hr_dsp_t *dsp;
  const clap_host_t *host;
  NSView *container;
  WKWebView *webview;
  NSTimer *timer;
  id handler;
  id schemeHandler;
  uint32_t width, height;
  int visible;
  int closing;
  int eval_in_flight;
  uint8_t gui_gesture[HR_MAX_PARAMS];
  float last_p[HR_MAX_PARAMS];
  int have_last_p;
} hr_gui_ctx;

static inline float hr_safe_f(float x) {
  return isfinite(x) ? x : 0.0f;
}

static void hr_request_flush(const clap_host_t *host) {
  if (!host || !host->get_extension) return;
  const clap_host_params_t *hp = (const clap_host_params_t *)host->get_extension(host, CLAP_EXT_PARAMS);
  if (hp && hp->request_flush) hp->request_flush(host);
}

@interface HR_SCHEME_CLASS : NSObject <WKURLSchemeHandler>
@property (nonatomic, retain) NSURL *rootUrl;
@end

@implementation HR_SCHEME_CLASS
- (void)dealloc {
  [_rootUrl release];
  [super dealloc];
}
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
  (void)webView;
  NSString *path = task.request.URL.path;
  if ([path hasPrefix:@"/"]) path = [path substringFromIndex:1];
  if (path.length == 0) path = @HR_UI_PAGE;
  NSURL *rootStd = [self.rootUrl URLByStandardizingPath];
  NSURL *fileUrl = [[rootStd URLByAppendingPathComponent:path] URLByStandardizingPath];
  /* Prevent path traversal outside bundle UI root */
  NSString *rootPath = [rootStd path];
  NSString *rootPrefix = [rootPath hasSuffix:@"/"] ? rootPath : [rootPath stringByAppendingString:@"/"];
  NSString *filePath = [fileUrl path];
  if (![filePath isEqualToString:rootPath] && ![filePath hasPrefix:rootPrefix]) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:403 HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp];
    [task didFinish];
    return;
  }
  NSData *data = [NSData dataWithContentsOfURL:fileUrl];
  if (!data) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:404 HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp];
    [task didFinish];
    return;
  }
  NSString *ext = [[fileUrl pathExtension] lowercaseString];
  NSString *mime = @"application/octet-stream";
  if ([ext isEqualToString:@"html"]) mime = @"text/html; charset=utf-8";
  else if ([ext isEqualToString:@"js"]) mime = @"application/javascript; charset=utf-8";
  else if ([ext isEqualToString:@"css"]) mime = @"text/css; charset=utf-8";
  else if ([ext isEqualToString:@"json"]) mime = @"application/json; charset=utf-8";
  else if ([ext isEqualToString:@"svg"]) mime = @"image/svg+xml";
  else if ([ext isEqualToString:@"png"]) mime = @"image/png";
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

@interface HR_HANDLER_CLASS : NSObject <WKScriptMessageHandler, WKNavigationDelegate>
@property (nonatomic, assign) hr_gui_ctx *ctx;
@end

static void hr_push_full_state(hr_gui_ctx *ctx) {
  if (!ctx || !ctx->webview || !ctx->dsp) return;
  NSMutableString *arr = [NSMutableString stringWithString:@"["];
  for (int i = 0; i < HR_NUM_PARAMS; i++) {
    float v = hr_safe_f(ctx->dsp->p[i]);
    ctx->last_p[i] = v;
    [arr appendFormat:@"%s%.4f", (i ? "," : ""), v];
  }
  ctx->have_last_p = 1;
  [arr appendString:@"]"];
  NSString *js = [NSString stringWithFormat:@"if(window.__hrApplyState)window.__hrApplyState(%@);", arr];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}

/* The page is untrusted input: a JS null arrives as NSNull, an object as NSDictionary. Sending
 * floatValue / intValue / isEqualToString: to those throws "unrecognized selector" and takes the host down. */
static int hr_js_num(id o, double *out) {
  if (![o isKindOfClass:[NSNumber class]]) return 0;
  double v = [(NSNumber *)o doubleValue];
  if (!isfinite(v)) return 0;
  *out = v;
  return 1;
}
static int hr_js_param_id(id o) {
  double v;
  if (!hr_js_num(o, &v) || v < 0.0 || v >= (double)HR_NUM_PARAMS) return -1;
  return (int)v;
}

@implementation HR_HANDLER_CLASS
- (void)userContentController:(WKUserContentController *)ucc didReceiveScriptMessage:(WKScriptMessage *)msg {
  (void)ucc;
  if (!self.ctx || !self.ctx->dsp) return;
  if (![msg.body isKindOfClass:[NSDictionary class]]) return;
  NSDictionary *d = (NSDictionary *)msg.body;
  id type_o = d[@"type"];
  if (![type_o isKindOfClass:[NSString class]]) return;
  NSString *type = (NSString *)type_o;
  hr_dsp_t *s = self.ctx->dsp;

  if ([type isEqualToString:@"getState"]) {
    hr_push_full_state(self.ctx);
    return;
  }

  if ([type isEqualToString:@"loadPreset"]) {
    NSArray *vals = d[@"values"];
    if ([vals isKindOfClass:[NSArray class]]) {
      NSUInteger cnt = vals.count < HR_NUM_PARAMS ? vals.count : HR_NUM_PARAMS;
      for (NSUInteger i = 0; i < cnt; i++) {
        double v;
        if (!hr_js_num(vals[i], &v)) continue; /* skip null / non-number entries, keep the rest */
        hr_gui_msg pm;
        memset(&pm, 0, sizeof pm);
        pm.type = HR_MSG_PARAM;
        pm.id = (int)i;
        pm.value = hr_clampf((float)v, HR_PARAM_TABLE[i].min, HR_PARAM_TABLE[i].max);
        self.ctx->last_p[i] = hr_clampf(pm.value, HR_PARAM_TABLE[i].min, HR_PARAM_TABLE[i].max);
        hr_spsc_push(&s->gui_q, pm);
      }
      hr_request_flush(self.ctx->host);
    }
    return;
  }

  hr_gui_msg gm;
  memset(&gm, 0, sizeof gm);
  int need_flush = 0;
  if ([type isEqualToString:@"paramBegin"]) {
    gm.type = HR_MSG_PARAM_BEGIN;
    gm.id = hr_js_param_id(d[@"id"]);
    if (gm.id < 0) return;
    self.ctx->gui_gesture[gm.id] = 1;
    need_flush = 1;
  } else if ([type isEqualToString:@"paramEnd"]) {
    gm.type = HR_MSG_PARAM_END;
    gm.id = hr_js_param_id(d[@"id"]);
    if (gm.id < 0) return;
    self.ctx->gui_gesture[gm.id] = 0;
    need_flush = 1;
  } else if ([type isEqualToString:@"param"]) {
    gm.type = HR_MSG_PARAM;
    double v;
    gm.id = hr_js_param_id(d[@"id"]);
    if (gm.id < 0 || !hr_js_num(d[@"value"], &v)) return;
    gm.value = hr_clampf((float)v, HR_PARAM_TABLE[gm.id].min, HR_PARAM_TABLE[gm.id].max);
    self.ctx->last_p[gm.id] = gm.value;
    need_flush = 1;
  } else if ([type isEqualToString:@"aiStart"] || [type isEqualToString:@"aiStartQuick"]) {
    gm.type = HR_MSG_AI_START;
  } else if ([type isEqualToString:@"aiStartFull"]) {
    gm.type = HR_MSG_AI_START_FULL;
  } else if ([type isEqualToString:@"aiCancel"]) {
    gm.type = HR_MSG_AI_CANCEL;
  } else if ([type isEqualToString:@"aiApplyNow"]) {
    gm.type = HR_MSG_AI_APPLY_NOW;
    need_flush = 1;
  } else if ([type isEqualToString:@"reset"]) {
    gm.type = HR_MSG_RESET;
    need_flush = 1;
  } else {
    return;
  }
  hr_spsc_push(&s->gui_q, gm);
  if (need_flush) hr_request_flush(self.ctx->host);
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
  if (!self.ctx || self.ctx->closing) return;
  self.ctx->eval_in_flight = 0;
  [webView reload];
}
@end

static NSURL *hr_find_ui_root(void) {
  NSBundle *b = [NSBundle bundleForClass:[HR_HANDLER_CLASS class]];
  NSURL *res = [[b resourceURL] URLByAppendingPathComponent:@"hypnorack-root"];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[res URLByAppendingPathComponent:@HR_UI_PAGE] path]]) {
    return res;
  }
#ifdef HR_DEV_UI_FALLBACK
  NSURL *dev = [NSURL fileURLWithPath:@HR_DEV_UI_FALLBACK];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[dev URLByAppendingPathComponent:@HR_UI_PAGE] path]]) {
    return dev;
  }
#endif
  return nil;
}

extern "C" {

static void hr_gui_teardown_views(hr_gui_ctx *g) {
  g->closing = 1;
  g->eval_in_flight = 0;
  if (g->timer) {
    [g->timer invalidate];
    [g->timer release];
    g->timer = nil;
  }
  if (g->handler) {
    ((HR_HANDLER_CLASS *)g->handler).ctx = NULL;
  }
  if (g->webview) {
    [g->webview.configuration.userContentController removeScriptMessageHandlerForName:@"hypnorack"];
    [g->webview removeFromSuperview];
    [g->webview release];
    g->webview = nil;
  }
  if (g->handler) { [g->handler release]; g->handler = nil; }
  if (g->schemeHandler) { [g->schemeHandler release]; g->schemeHandler = nil; }
  g->container = nil;
}

void *hr_gui_create(hr_dsp_t *dsp, const clap_host_t *host) {
  hr_gui_ctx *g = (hr_gui_ctx *)calloc(1, sizeof(hr_gui_ctx));
  if (!g) return NULL;
  g->dsp = dsp;
  g->host = host;
  g->width = HR_GUI_WIDTH;
  g->height = HR_GUI_HEIGHT;
  g->visible = 1;
  return g;
}

void hr_gui_set_visible(void *ptr, bool visible) {
  hr_gui_ctx *g = (hr_gui_ctx *)ptr;
  if (!g) return;
  g->visible = visible ? 1 : 0;
}

void hr_gui_destroy(void *ptr) {
  hr_gui_ctx *g = (hr_gui_ctx *)ptr;
  if (!g) return;
  if (g->dsp) {
    int ended = 0;
    for (int i = 0; i < HR_NUM_PARAMS; i++) {
      if (g->gui_gesture[i]) {
        hr_gui_msg gm = {HR_MSG_PARAM_END, i, 0.0f};
        hr_spsc_push(&g->dsp->gui_q, gm);
        g->gui_gesture[i] = 0;
        ended = 1;
      }
    }
    if (ended) hr_request_flush(g->host);
  }
  hr_gui_teardown_views(g);
  free(g);
}

void hr_gui_get_size(void *ptr, uint32_t *w, uint32_t *h) {
  hr_gui_ctx *g = (hr_gui_ctx *)ptr;
  *w = g ? g->width : HR_GUI_WIDTH;
  *h = g ? g->height : HR_GUI_HEIGHT;
}

bool hr_gui_set_size(void *ptr, uint32_t w, uint32_t h) {
  hr_gui_ctx *g = (hr_gui_ctx *)ptr;
  if (!g) return false;
  g->width = w; g->height = h;
  if (g->webview) [g->webview setFrame:NSMakeRect(0, 0, (CGFloat)w, (CGFloat)h)];
  return true;
}

bool hr_gui_set_parent(void *ptr, void *nsview_ptr) {
  hr_gui_ctx *g = (hr_gui_ctx *)ptr;
  if (!g || !nsview_ptr) return false;
  hr_gui_teardown_views(g);
  NSView *parent = (__bridge NSView *)nsview_ptr;
  g->container = parent;

  WKWebViewConfiguration *cfg = [[[WKWebViewConfiguration alloc] init] autorelease];
  NSURL *root = hr_find_ui_root();
  if (root) {
    HR_SCHEME_CLASS *sh = [[HR_SCHEME_CLASS alloc] init];
    sh.rootUrl = root;
    g->schemeHandler = sh;
    [cfg setURLSchemeHandler:sh forURLScheme:@HR_URL_SCHEME];
  }

  HR_HANDLER_CLASS *handler = [[HR_HANDLER_CLASS alloc] init];
  handler.ctx = g;
  g->handler = handler;
  [cfg.userContentController addScriptMessageHandler:handler name:@"hypnorack"];

  WKUserScript *boot = [[[WKUserScript alloc] initWithSource:@"window.__HYPNORACK_NATIVE__ = true;"
                                               injectionTime:WKUserScriptInjectionTimeAtDocumentStart
                                            forMainFrameOnly:YES] autorelease];
  [cfg.userContentController addUserScript:boot];

  WKWebView *wv = [[WKWebView alloc] initWithFrame:NSMakeRect(0, 0, (CGFloat)g->width, (CGFloat)g->height)
                                     configuration:cfg];
  [wv setAutoresizingMask:(NSViewWidthSizable | NSViewHeightSizable)];
  wv.navigationDelegate = handler;
  @try { [wv setValue:@NO forKey:@"drawsBackground"]; } @catch (NSException *ex) { (void)ex; }
  [parent addSubview:wv];
  g->webview = wv;

  if (root) {
    NSString *urlStr = [NSString stringWithFormat:@"%s://app/%s", HR_URL_SCHEME, HR_UI_PAGE];
    [wv loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:urlStr]]];
  } else {
    [wv loadHTMLString:@"<body style='background:#12100e;color:#e8c47a;font-family:sans-serif;padding:24px'><h2>HypnoRack</h2><p>UI resources missing from bundle.</p></body>" baseURL:nil];
  }

  g->closing = 0;
  g->eval_in_flight = 0;
  g->timer = [[NSTimer timerWithTimeInterval:(1.0 / 30.0) repeats:YES block:^(NSTimer * _Nonnull t) {
    (void)t;
    if (!g->visible || g->closing || g->eval_in_flight || !g->webview || !g->dsp) return;
    hr_dsp_t *s = g->dsp;
    if (s->ai_dirty) {
      s->ai_dirty = 0;
      hr_push_full_state(g);
    } else if (g->have_last_p) {
      int host_changed = 0;
      for (int i = 0; i < HR_NUM_PARAMS; i++) {
        if (!g->gui_gesture[i] && fabsf(s->p[i] - g->last_p[i]) > 1e-4f) {
          host_changed = 1;
          break;
        }
      }
      if (host_changed) hr_push_full_state(g);
    }
    NSMutableString *spec = [NSMutableString stringWithCapacity:256];
    [spec appendString:@"["];
    for (int i = 0; i < HR_SPEC_BANDS; i++) {
      [spec appendFormat:@"%s%.1f", (i ? "," : ""), hr_safe_f(s->an.band_db[i])];
    }
    [spec appendString:@"]"];

    float ai_prog = (s->an.ai_listening && s->an.ai_target_samples > 0)
                    ? hr_clampf((float)s->an.ai_samples / (float)s->an.ai_target_samples, 0.0f, 1.0f)
                    : 0.0f;
    float ai_sec = (s->an.ai_listening && s->sr > 1.0f) ? ((float)s->an.ai_samples / s->sr) : 0.0f;

    int ring_status = 0; /* the ring finder: what it is doing, and how far it is */
    float ring_prog = 0.0f;
#ifdef HR_RING_BASE
    ring_status = s->rings.find.status;
    ring_prog = hr_rf_progress(&s->rings.find);
#endif

    NSString *js = [NSString stringWithFormat:
      @"if(window.__hrTick)window.__hrTick({pkL:%.4f,pkR:%.4f,lufsM:%.1f,lufsS:%.1f,corr:%.3f,width:%.3f,grC:%.2f,grM:%.2f,grS1:%.2f,grS2:%.2f,tube:%.3f,ai:%d,aiP:%.3f,aiSec:%.1f,crest:%.1f,sib:%.2f,ring:%d,ringP:%.3f,t4:[%.1f,%.1f,%.1f,%.1f],spec:%@});",
      hr_safe_f(s->an.peak_l), hr_safe_f(s->an.peak_r),
      hr_safe_f(s->an.lufs_momentary), hr_safe_f(s->an.lufs_short),
      hr_safe_f(s->an.correlation), hr_safe_f(s->an.width),
      hr_safe_f(HR_COMP_GR(s)), hr_safe_f(HR_MAX_GR(s)),
      hr_safe_f(HR_MAX_S1_GR(s)), hr_safe_f(HR_MAX_S2_GR(s)),
      hr_safe_f(s->tube_glow),
      s->an.ai_listening, hr_safe_f(ai_prog), hr_safe_f(ai_sec),
      hr_safe_f(s->an.ai_crest_db), hr_safe_f(s->an.ai_sib_ratio),
      ring_status, hr_safe_f(ring_prog),
      hr_safe_f(s->an.tonal_4[0]), hr_safe_f(s->an.tonal_4[1]),
      hr_safe_f(s->an.tonal_4[2]), hr_safe_f(s->an.tonal_4[3]),
      spec];
    g->eval_in_flight = 1;
    HR_HANDLER_CLASS *weakBox = (HR_HANDLER_CLASS *)g->handler;
    [weakBox retain];
    [g->webview evaluateJavaScript:js completionHandler:^(id _Nullable res, NSError * _Nullable err) {
      (void)res; (void)err;
      if (weakBox.ctx && !weakBox.ctx->closing) weakBox.ctx->eval_in_flight = 0;
      [weakBox release];
    }];
  }] retain];
  [[NSRunLoop mainRunLoop] addTimer:g->timer forMode:NSRunLoopCommonModes];
  return true;
}

} /* extern "C" */
#endif
