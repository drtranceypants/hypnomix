/*
 * HypnoJam Native macOS GUI — Lock-Free WKWebView Bridge (CLAP_EXT_GUI).
 */
#ifdef __APPLE__
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <clap/clap.h>
#include <math.h>
#include <string.h>

#define HJ_NUM_PARAMS 13

#ifndef HJ_OBJC_SUFFIX
#define HJ_OBJC_SUFFIX Default
#endif
#define HJ_CONCAT2(a, b) a##b
#define HJ_CONCAT(a, b) HJ_CONCAT2(a, b)
#define HJ_HANDLER_CLASS HJ_CONCAT(HJMsgHandler_, HJ_OBJC_SUFFIX)
#define HJ_SCHEME_CLASS  HJ_CONCAT(HJSchemeHandler_, HJ_OBJC_SUFFIX)

extern "C" {
extern float hj_gui_get_param(void *plug_data, uint32_t id);
extern void hj_gui_set_param(void *plug_data, uint32_t id, float value);
extern int hj_gui_daemon_alive(void *plug_data);
}

typedef struct hj_gui_ctx {
  void *plug_data;
  const clap_host_t *host;
  NSView *container;
  WKWebView *webview;
  NSTimer *timer;
  id handler;
  id schemeHandler;
  uint32_t width, height;
  int visible;
  float last_p[HJ_NUM_PARAMS];
  int last_alive;
  int have_last;
} hj_gui_ctx;

@interface HJ_SCHEME_CLASS : NSObject <WKURLSchemeHandler>
@property (nonatomic, retain) NSURL *rootUrl;
@end

@implementation HJ_SCHEME_CLASS
- (void)dealloc { [_rootUrl release]; [super dealloc]; }
- (void)webView:(WKWebView *)webView startURLSchemeTask:(id<WKURLSchemeTask>)task {
  (void)webView;
  NSString *path = task.request.URL.path;
  if ([path hasPrefix:@"/"]) path = [path substringFromIndex:1];
  if (path.length == 0) path = @"ui/index.html";
  NSURL *rootStd = [self.rootUrl URLByStandardizingPath];
  NSURL *fileUrl = [[rootStd URLByAppendingPathComponent:path] URLByStandardizingPath];
  NSString *rootPrefix = [[rootStd path] hasSuffix:@"/"] ? [rootStd path] : [[rootStd path] stringByAppendingString:@"/"];
  if (![[fileUrl path] hasPrefix:rootPrefix]) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:403 HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp]; [task didFinish]; return;
  }
  NSData *data = [NSData dataWithContentsOfURL:fileUrl];
  if (!data) {
    NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:404 HTTPVersion:@"HTTP/1.1" headerFields:@{}] autorelease];
    [task didReceiveResponse:resp]; [task didFinish]; return;
  }
  NSDictionary *hdrs = @{
    @"Content-Type": @"text/html; charset=utf-8",
    @"Content-Length": [NSString stringWithFormat:@"%lu", (unsigned long)data.length],
    @"Cache-Control": @"no-cache"
  };
  NSHTTPURLResponse *resp = [[[NSHTTPURLResponse alloc] initWithURL:task.request.URL statusCode:200 HTTPVersion:@"HTTP/1.1" headerFields:hdrs] autorelease];
  [task didReceiveResponse:resp];
  [task didReceiveData:data];
  [task didFinish];
}
- (void)webView:(WKWebView *)webView stopURLSchemeTask:(id<WKURLSchemeTask>)task { (void)webView; (void)task; }
@end

@interface HJ_HANDLER_CLASS : NSObject <WKScriptMessageHandler>
@property (nonatomic, assign) hj_gui_ctx *ctx;
@end

static void hj_push_state(hj_gui_ctx *ctx, int force) {
  if (!ctx || !ctx->webview || !ctx->plug_data) return;
  int alive = hj_gui_daemon_alive(ctx->plug_data);
  int changed = force || !ctx->have_last || (alive != ctx->last_alive);
  float cur[HJ_NUM_PARAMS];
  for (int i = 0; i < HJ_NUM_PARAMS; i++) {
    float v = hj_gui_get_param(ctx->plug_data, (uint32_t)i);
    if (!isfinite(v)) v = 0.0f;
    cur[i] = v;
    if (!changed && fabsf(v - ctx->last_p[i]) > 1e-4f) changed = 1;
  }
  if (!changed) return;
  memcpy(ctx->last_p, cur, sizeof cur);
  ctx->last_alive = alive;
  ctx->have_last = 1;
  NSMutableString *arr = [NSMutableString stringWithString:@"["];
  for (int i = 0; i < HJ_NUM_PARAMS; i++) [arr appendFormat:@"%s%.4f", (i ? "," : ""), cur[i]];
  [arr appendString:@"]"];
  NSString *js = [NSString stringWithFormat:@"if(window.__hjApplyState)window.__hjApplyState(%@,%s);", arr, alive ? "true" : "false"];
  [ctx->webview evaluateJavaScript:js completionHandler:nil];
}

@implementation HJ_HANDLER_CLASS
- (void)userContentController:(WKUserContentController *)ucc didReceiveScriptMessage:(WKScriptMessage *)message {
  (void)ucc;
  hj_gui_ctx *ctx = self.ctx;
  if (!ctx || !ctx->plug_data || ![message.body isKindOfClass:[NSDictionary class]]) return;
  NSDictionary *d = (NSDictionary *)message.body;
  if ([d[@"type"] isEqualToString:@"set"]) {
    int pid = [d[@"id"] intValue];
    float val = [d[@"value"] floatValue];
    if (pid >= 0 && pid < HJ_NUM_PARAMS && isfinite(val)) {
      ctx->last_p[pid] = val;
      hj_gui_set_param(ctx->plug_data, (uint32_t)pid, val);
    }
  }
}
- (void)onTick:(NSTimer *)t {
  (void)t;
  if (self.ctx && self.ctx->visible) hj_push_state(self.ctx, 0);
}
@end

static NSURL *hj_bundle_resources_url(void) {
  NSBundle *b = [NSBundle bundleForClass:[HJ_HANDLER_CLASS class]];
  return b ? b.resourceURL : nil;
}

static void hj_gui_cleanup_views(hj_gui_ctx *ctx) {
  if (!ctx) return;
  if (ctx->timer) { [ctx->timer invalidate]; [ctx->timer release]; ctx->timer = nil; }
  if (ctx->webview) {
    [ctx->webview.configuration.userContentController removeScriptMessageHandlerForName:@"hypnojam"];
    [ctx->webview removeFromSuperview];
    [ctx->webview release];
    ctx->webview = nil;
  }
  if (ctx->container) { [ctx->container removeFromSuperview]; [ctx->container release]; ctx->container = nil; }
  if (ctx->handler) { ((HJ_HANDLER_CLASS *)ctx->handler).ctx = NULL; [ctx->handler release]; ctx->handler = nil; }
  if (ctx->schemeHandler) { [ctx->schemeHandler release]; ctx->schemeHandler = nil; }
}

extern "C" {

void *hj_gui_create_ctx(void *plug_data, const clap_host_t *host) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)calloc(1, sizeof(hj_gui_ctx));
  if (!ctx) return NULL;
  ctx->plug_data = plug_data;
  ctx->host = host;
  ctx->width = 740;
  ctx->height = 380;
  return ctx;
}

void hj_gui_destroy_ctx(void *raw) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)raw;
  if (!ctx) return;
  @autoreleasepool {
    hj_gui_cleanup_views(ctx);
  }
  free(ctx);
}

bool hj_gui_is_api_supported(const char *api, bool is_floating) {
  return !is_floating && api && strcmp(api, CLAP_WINDOW_API_COCOA) == 0;
}

bool hj_gui_get_size(void *raw, uint32_t *w, uint32_t *h) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)raw;
  if (!ctx) return false;
  if (w) *w = ctx->width;
  if (h) *h = ctx->height;
  return true;
}

bool hj_gui_set_size(void *raw, uint32_t w, uint32_t h) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)raw;
  if (!ctx) return false;
  ctx->width = w < 620 ? 620 : w;
  ctx->height = h < 320 ? 320 : h;
  @autoreleasepool {
    NSRect f = NSMakeRect(0, 0, ctx->width, ctx->height);
    if (ctx->container) [ctx->container setFrame:f];
    if (ctx->webview) [ctx->webview setFrame:f];
  }
  return true;
}

bool hj_gui_set_parent(void *raw, const clap_window_t *window) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)raw;
  if (!ctx || !window || !window->cocoa) return false;
  @autoreleasepool {
    hj_gui_cleanup_views(ctx);
    ctx->have_last = 0;
    NSView *parent = (NSView *)window->cocoa;
    NSRect frame = NSMakeRect(0, 0, ctx->width, ctx->height);
    ctx->container = [[NSView alloc] initWithFrame:frame];
    ctx->container.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;

    WKWebViewConfiguration *cfg = [[[WKWebViewConfiguration alloc] init] autorelease];
    HJ_SCHEME_CLASS *sch = [[HJ_SCHEME_CLASS alloc] init];
    sch.rootUrl = hj_bundle_resources_url();
    ctx->schemeHandler = sch;
    [cfg setURLSchemeHandler:sch forURLScheme:@"hxjam"];

    HJ_HANDLER_CLASS *hnd = [[HJ_HANDLER_CLASS alloc] init];
    hnd.ctx = ctx;
    ctx->handler = hnd;
    [cfg.userContentController addScriptMessageHandler:hnd name:@"hypnojam"];

    ctx->webview = [[WKWebView alloc] initWithFrame:frame configuration:cfg];
    ctx->webview.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    [ctx->container addSubview:ctx->webview];
    [parent addSubview:ctx->container];

    NSURL *url = [NSURL URLWithString:@"hxjam://local/ui/index.html"];
    [ctx->webview loadRequest:[NSURLRequest requestWithURL:url]];

    ctx->timer = [[NSTimer scheduledTimerWithTimeInterval:(1.0 / 10.0)
                                                   target:hnd
                                                 selector:@selector(onTick:)
                                                 userInfo:nil
                                                  repeats:YES] retain];
    ctx->visible = 1;
  }
  return true;
}

bool hj_gui_show(void *raw) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)raw;
  if (!ctx) return false;
  ctx->visible = 1;
  if (ctx->container) [ctx->container setHidden:NO];
  hj_push_state(ctx, 1);
  return true;
}

bool hj_gui_hide(void *raw) {
  hj_gui_ctx *ctx = (hj_gui_ctx *)raw;
  if (!ctx) return false;
  ctx->visible = 0;
  if (ctx->container) [ctx->container setHidden:YES];
  return true;
}

} /* extern "C" */
#endif
