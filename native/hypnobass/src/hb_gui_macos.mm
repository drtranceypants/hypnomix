/*
 * HypnoBass v2 Native macOS GUI — Thread-Safe SPSC WKWebView Bridge with WKURLSchemeHandler.
 * Serves UI/presets/MIDI via `hypnobass://app/...` so ES modules (<script type="module">)
 * load reliably inside Ableton Live, REAPER, other Audio Unit hosts, and HypnoDAW with zero file:// CORS blocks.
 */
#ifdef __APPLE__
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <clap/clap.h>
#include <math.h>
#include <string.h>
#include "hb_synth_core.h"

#ifndef HB_OBJC_SUFFIX
#define HB_OBJC_SUFFIX Default
#endif
#define HB_CONCAT2(a, b) a##b
#define HB_CONCAT(a, b) HB_CONCAT2(a, b)
#define HB_HANDLER_CLASS HB_CONCAT(HBMsgHandler_, HB_OBJC_SUFFIX)
#define HB_SCHEME_CLASS  HB_CONCAT(HBSchemeHandler_, HB_OBJC_SUFFIX)

typedef struct hb_gui_ctx {
  hb_synth *dsp;
  NSView *container;
  WKWebView *webview;
  NSTimer *timer;
  id handler;
  id schemeHandler;
  uint32_t width, height;
  int closing;
  int eval_in_flight;
} hb_gui_ctx;

static inline int hb_ns_int(id v, int def) {
  return [v isKindOfClass:[NSNumber class]] ? [(NSNumber *)v intValue] : def;
}
static inline float hb_ns_float(id v, float def) {
  float f = [v isKindOfClass:[NSNumber class]] ? [(NSNumber *)v floatValue] : def;
  return isfinite(f) ? f : def;
}

@interface HB_SCHEME_CLASS : NSObject <WKURLSchemeHandler>
@property (nonatomic, retain) NSURL *rootUrl;
@end

@implementation HB_SCHEME_CLASS
- (void)dealloc {
  [_rootUrl release];
  [super dealloc];
}
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
  (void)webView;
  NSString *path = task.request.URL.path;
  if ([path hasPrefix:@"/"]) path = [path substringFromIndex:1];
  if (path.length == 0) path = @"ui/index.html";
  NSURL *rootStd = [self.rootUrl URLByStandardizingPath];
  NSURL *fileUrl = [[rootStd URLByAppendingPathComponent:path] URLByStandardizingPath];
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
  else if ([ext isEqualToString:@"mid"]) mime = @"audio/midi";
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

@interface HB_HANDLER_CLASS : NSObject <WKScriptMessageHandler, WKNavigationDelegate>
@property (nonatomic, assign) hb_gui_ctx *ctx;
@end

@implementation HB_HANDLER_CLASS
- (void)userContentController:(WKUserContentController *)ucc didReceiveScriptMessage:(WKScriptMessage *)msg {
  (void)ucc;
  if (!self.ctx || !self.ctx->dsp) return;
  if (![msg.body isKindOfClass:[NSDictionary class]]) return;
  NSDictionary *d = (NSDictionary *)msg.body;
  id typeObj = d[@"type"];
  if (![typeObj isKindOfClass:[NSString class]]) return;
  NSString *type = (NSString *)typeObj;
  hb_synth *s = self.ctx->dsp;

  if ([type isEqualToString:@"getState"]) {
    NSMutableString *arr = [NSMutableString stringWithString:@"["];
    for (int i = 0; i < HB_NUM_PARAMS; i++) {
      float pv = isfinite(s->p[i]) ? s->p[i] : 0.0f;
      [arr appendFormat:@"%s%.5f", (i ? "," : ""), pv];
    }
    [arr appendString:@"]"];
    NSString *js = [NSString stringWithFormat:@"if(window.__hbApplyNativeState)window.__hbApplyNativeState(%@);", arr];
    [self.ctx->webview evaluateJavaScript:js completionHandler:nil];
    return;
  }

  hb_gui_msg gm;
  memset(&gm, 0, sizeof gm);
  if ([type isEqualToString:@"param"]) {
    gm.type = HB_MSG_PARAM; gm.a = hb_ns_int(d[@"id"], -1); gm.f1 = hb_ns_float(d[@"value"], NAN);
    /* a null / non-number value is dropped, not applied as 0 */
    if (gm.a < 0 || gm.a >= HB_NUM_PARAMS || !isfinite(gm.f1)) return;
  } else if ([type isEqualToString:@"noteOn"]) {
    gm.type = HB_MSG_NOTE_ON; gm.a = hb_ns_int(d[@"ch"], 0) & 15;
    int note = hb_ns_int(d[@"note"], 60); if (note < 0) note = 0; if (note > 127) note = 127;
    gm.b = note; gm.c = hb_ns_int(d[@"id"], -1); gm.f1 = hb_ns_float(d[@"vel"], 0.8f);
  } else if ([type isEqualToString:@"noteOff"]) {
    gm.type = HB_MSG_NOTE_OFF; gm.a = hb_ns_int(d[@"ch"], 0) & 15;
    int note = hb_ns_int(d[@"note"], 60); if (note < 0) note = 0; if (note > 127) note = 127;
    gm.b = note; gm.c = hb_ns_int(d[@"id"], -1);
  } else if ([type isEqualToString:@"mpe"]) {
    gm.type = HB_MSG_MPE; gm.a = hb_ns_int(d[@"ch"], 0) & 15;
    int note = hb_ns_int(d[@"note"], 60); if (note < 0) note = 0; if (note > 127) note = 127;
    gm.b = note; gm.c = hb_ns_int(d[@"id"], -1);
    gm.f1 = hb_ns_float(d[@"glide"], 0.0f); gm.f2 = hb_ns_float(d[@"slide"], 0.0f); gm.f3 = hb_ns_float(d[@"press"], 0.0f);
  } else if ([type isEqualToString:@"panic"]) {
    gm.type = HB_MSG_PANIC;
  } else {
    return;
  }
  hb_spsc_push(&s->gui_q, gm);
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)webView {
  if (!self.ctx || self.ctx->closing) return;
  self.ctx->eval_in_flight = 0;
  [webView reload];
}
@end

static NSURL *hb_find_ui_root(void) {
  NSBundle *b = [NSBundle bundleForClass:[HB_HANDLER_CLASS class]];
  NSURL *res = [[b resourceURL] URLByAppendingPathComponent:@"hypnobass-root"];
  if ([[NSFileManager defaultManager] fileExistsAtPath:[[res URLByAppendingPathComponent:@"ui/index.html"] path]]) {
    return res;
  }
#ifndef NDEBUG
  const char *devEnv = getenv("HYPNOBASS_DEV_ROOT"); /* debug builds only: point at native/hypnobass */
  NSURL *dev = devEnv ? [NSURL fileURLWithPath:[NSString stringWithUTF8String:devEnv]] : nil;
  if (dev && [[NSFileManager defaultManager] fileExistsAtPath:[[dev URLByAppendingPathComponent:@"ui/index.html"] path]]) {
    return dev;
  }
#endif
  return nil;
}

extern "C" {

void *hb_gui_create(hb_synth *dsp) {
  hb_gui_ctx *g = (hb_gui_ctx *)calloc(1, sizeof(hb_gui_ctx));
  if (!g) return NULL;
  g->dsp = dsp; g->width = 1220; g->height = 740;
  return g;
}

static void hb_gui_teardown_views(hb_gui_ctx *g) {
  g->closing = 1;
  g->eval_in_flight = 0;
  if (g->timer) {
    [g->timer invalidate];
    [g->timer release];
    g->timer = nil;
  }
  if (g->handler) {
    ((HB_HANDLER_CLASS *)g->handler).ctx = NULL;
  }
  if (g->webview) {
    [g->webview.configuration.userContentController removeScriptMessageHandlerForName:@"hypnobass"];
    [g->webview removeFromSuperview];
    [g->webview release];
    g->webview = nil;
  }
  if (g->handler) { [g->handler release]; g->handler = nil; }
  if (g->schemeHandler) { [g->schemeHandler release]; g->schemeHandler = nil; }
  g->container = nil;
}

void hb_gui_destroy(void *ptr) {
  hb_gui_ctx *g = (hb_gui_ctx *)ptr;
  if (!g) return;
  hb_gui_teardown_views(g);
  free(g);
}

void hb_gui_get_size(void *ptr, uint32_t *w, uint32_t *h) {
  hb_gui_ctx *g = (hb_gui_ctx *)ptr;
  *w = g ? g->width : 1220; *h = g ? g->height : 740;
}

bool hb_gui_set_size(void *ptr, uint32_t w, uint32_t h) {
  hb_gui_ctx *g = (hb_gui_ctx *)ptr;
  if (!g) return false;
  g->width = w; g->height = h;
  if (g->webview) [g->webview setFrame:NSMakeRect(0, 0, (CGFloat)w, (CGFloat)h)];
  return true;
}

bool hb_gui_set_parent(void *ptr, void *nsview_ptr) {
  hb_gui_ctx *g = (hb_gui_ctx *)ptr;
  if (!g || !nsview_ptr) return false;
  hb_gui_teardown_views(g);
  NSView *parent = (__bridge NSView *)nsview_ptr;
  g->container = parent;

  WKWebViewConfiguration *cfg = [[[WKWebViewConfiguration alloc] init] autorelease];
  NSURL *root = hb_find_ui_root();
  if (root) {
    HB_SCHEME_CLASS *sh = [[HB_SCHEME_CLASS alloc] init];
    sh.rootUrl = root;
    g->schemeHandler = sh;
    [cfg setURLSchemeHandler:sh forURLScheme:@"hypnobass"];
  }

  HB_HANDLER_CLASS *handler = [[HB_HANDLER_CLASS alloc] init];
  handler.ctx = g;
  g->handler = handler;
  [cfg.userContentController addScriptMessageHandler:handler name:@"hypnobass"];

  WKUserScript *boot = [[[WKUserScript alloc] initWithSource:@"window.__HYPNOBASS_NATIVE__ = true;"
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
    [wv loadRequest:[NSURLRequest requestWithURL:[NSURL URLWithString:@"hypnobass://app/ui/index.html"]]];
  } else {
    [wv loadHTMLString:@"<body style='background:#080a0f;color:#00f0ff;font-family:sans-serif;padding:24px'><h2>HypnoBass v2</h2><p>UI resources missing from bundle.</p></body>" baseURL:nil];
  }

  g->closing = 0;
  g->eval_in_flight = 0;
  g->timer = [[NSTimer timerWithTimeInterval:(1.0 / 30.0) repeats:YES block:^(NSTimer * _Nonnull t) {
    (void)t;
    if (g->closing || g->eval_in_flight || !g->webview || !g->dsp) return;
    NSWindow *win = [g->webview window];
    if (win && !(win.occlusionState & NSWindowOcclusionStateVisible)) return;
    NSMutableString *sc = [NSMutableString stringWithCapacity:256];
    int sw = g->dsp->scope_w;
    for (int i = 0; i < 32; i++) {
      float v = g->dsp->scope[(sw - 128 + i * 4) & 127];
      [sc appendFormat:@"%s%.3f", (i ? "," : ""), isfinite(v) ? v : 0.0f];
    }
    NSString *js = [NSString stringWithFormat:@"if(window.__hbNativeTick)window.__hbNativeTick(%.3f,%.3f,%.3f,%d,%.3f,%.3f,[%@]);",
                    isfinite(g->dsp->peak_l) ? g->dsp->peak_l : 0.0f,
                    isfinite(g->dsp->peak_r) ? g->dsp->peak_r : 0.0f,
                    isfinite(g->dsp->drums.riser_u) ? g->dsp->drums.riser_u : 0.0f,
                    g->dsp->drums.cond_section,
                    isfinite(g->dsp->drums.cond_energy) ? g->dsp->drums.cond_energy : 0.0f,
                    isfinite(g->dsp->live_wobble) ? g->dsp->live_wobble : 0.0f,
                    sc];
    g->eval_in_flight = 1;
    HB_HANDLER_CLASS *weakBox = (HB_HANDLER_CLASS *)g->handler;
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
