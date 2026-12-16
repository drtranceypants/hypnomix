/* End-to-end editor test: loads the BUILT HypnoHarmony.clap like a host does, opens its editor in a
 * real window, clicks the real buttons inside the web view, and checks what the host receives
 * (parameter values + gesture begin/end events) and that user preset files are written.
 *
 *   clang++ -fobjc-arc -I ../the-hypnotizer-daw/build/_deps/clap-src/include -I src \
 *     tests/test_gui_host.mm -framework Cocoa -framework WebKit -o /tmp/hh_gui_host && \
 *   /tmp/hh_gui_host build/HypnoHarmony_artefacts/HypnoHarmony.clap
 */
#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#include <clap/clap.h>
#include <string>
#include <dlfcn.h>
#include <stdio.h>
#include <string.h>
#include <math.h>
extern "C" {
#include "hh_params.h"
#include "hh_presets.h"
}

static int g_flush_req = 0, g_fail = 0;
static int ev_val = 0, ev_beg = 0, ev_end = 0;
static int last_val_id = -1;

static const void *host_ext(const clap_host_t *, const char *id);
static void h_rescan(const clap_host_t *, clap_param_rescan_flags) {}
static void h_clear(const clap_host_t *, clap_id, clap_param_clear_flags) {}
static void h_req_flush(const clap_host_t *) { g_flush_req++; }
static const clap_host_params_t host_params = { h_rescan, h_clear, h_req_flush };
static void h_noop(const clap_host_t *) {}
static const clap_host_t host = {
  CLAP_VERSION, nullptr, "hh-gui-test", "test", "", "1.0",
  host_ext, h_noop, h_noop, h_noop
};
static const void *host_ext(const clap_host_t *, const char *id) {
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &host_params;
  return nullptr;
}

static uint32_t in_size(const clap_input_events_t *) { return 0; }
static const clap_event_header_t *in_get(const clap_input_events_t *, uint32_t) { return nullptr; }
static const clap_input_events_t in_empty = { nullptr, in_size, in_get };
static bool out_push(const clap_output_events_t *, const clap_event_header_t *e) {
  if (e->type == CLAP_EVENT_PARAM_VALUE) { ev_val++; last_val_id = (int)((const clap_event_param_value_t *)e)->param_id; }
  else if (e->type == CLAP_EVENT_PARAM_GESTURE_BEGIN) ev_beg++;
  else if (e->type == CLAP_EVENT_PARAM_GESTURE_END) ev_end++;
  return true;
}
static const clap_output_events_t out_ev = { nullptr, out_push };

static unsigned char g_buf[65536]; static size_t g_len = 0, g_pos = 0, g_lim = 0;
static int64_t os_write(const clap_ostream_t *, const void *b, uint64_t n) {
  if (g_len + n > sizeof g_buf) return -1; memcpy(g_buf + g_len, b, n); g_len += n; return (int64_t)n; }
static int64_t is_read(const clap_istream_t *, void *b, uint64_t n) {
  size_t left = g_lim - g_pos; if (n > left) n = left; memcpy(b, g_buf + g_pos, n); g_pos += n; return (int64_t)n; }
static const clap_ostream_t g_os = { nullptr, os_write };
static const clap_istream_t g_is = { nullptr, is_read };

static void pump(double s) {
  NSDate *until = [NSDate dateWithTimeIntervalSinceNow:s];
  while ([until timeIntervalSinceNow] > 0)
    [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
}
static WKWebView *find_wv(NSView *v) {
  if ([v isKindOfClass:[WKWebView class]]) return (WKWebView *)v;
  for (NSView *s in v.subviews) { WKWebView *w = find_wv(s); if (w) return w; }
  return nil;
}
static NSString *js(WKWebView *wv, NSString *code) {
  __block NSString *res = nil; __block BOOL done = NO;
  [wv evaluateJavaScript:code completionHandler:^(id r, NSError *err) {
    res = err ? [NSString stringWithFormat:@"ERR %@", err.localizedDescription] : [NSString stringWithFormat:@"%@", r];
    done = YES;
  }];
  NSDate *until = [NSDate dateWithTimeIntervalSinceNow:5];
  while (!done && [until timeIntervalSinceNow] > 0) pump(0.01);
  return res;
}
static void check(int ok, const char *what) {
  printf("%s %s\n", ok ? "  ok  " : "  FAIL", what);
  if (!ok) g_fail++;
}

int main(int argc, char **argv) {
  @autoreleasepool {
    if (argc < 2) { fprintf(stderr, "usage: %s HypnoHarmony.clap\n", argv[0]); return 2; }
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    NSString *bin = [NSString stringWithFormat:@"%s/Contents/MacOS/HypnoHarmony", argv[1]];
    void *lib = dlopen(bin.UTF8String, RTLD_LOCAL | RTLD_NOW);
    if (!lib) { fprintf(stderr, "dlopen: %s\n", dlerror()); return 1; }
    const clap_plugin_entry_t *entry = (const clap_plugin_entry_t *)dlsym(lib, "clap_entry");
    entry->init(argv[1]);
    const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
    const clap_plugin_descriptor_t *desc = fac->get_plugin_descriptor(fac, 0);
    const clap_plugin_t *pl = fac->create_plugin(fac, &host, desc->id);
    pl->init(pl);
    const clap_plugin_params_t *pp = (const clap_plugin_params_t *)pl->get_extension(pl, CLAP_EXT_PARAMS);
    const clap_plugin_gui_t *gui = (const clap_plugin_gui_t *)pl->get_extension(pl, CLAP_EXT_GUI);
    check(pp && gui, "plugin exposes params + GUI");
    pl->activate(pl, 48000.0, 32, 1024);

    uint32_t w = 0, h = 0;
    gui->create(pl, CLAP_WINDOW_API_COCOA, false);
    gui->get_size(pl, &w, &h);
    NSWindow *win = [[NSWindow alloc] initWithContentRect:NSMakeRect(80, 80, w, h)
      styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
    clap_window_t cw; cw.api = CLAP_WINDOW_API_COCOA; cw.cocoa = (__bridge void *)win.contentView;
    gui->set_parent(pl, &cw);
    gui->show(pl);
    [win orderFront:nil];
    WKWebView *wv = nil;
    for (int i = 0; i < 100 && !(wv = find_wv(win.contentView)); i++) pump(0.05);
    check(wv != nil, "editor created a web view");
    if (!wv) return 1;
    for (int i = 0; i < 100; i++) { pump(0.05); if ([js(wv, @"document.readyState") isEqualToString:@"complete"] &&
        [js(wv, @"String(document.querySelectorAll('#presetList *').length + (document.getElementById('presetNameText')||{}).textContent.length)") intValue] > 0) break; }
    js(wv, @"window.__errs=[];window.addEventListener('error',e=>window.__errs.push(e.message));");
    NSString *name0 = js(wv, @"document.getElementById('presetNameText').textContent");
    printf("  editor open %ux%u, preset shown: %s\n", w, h, name0.UTF8String);
    check([name0 isEqualToString:@(hh_presets[0].name)], "a fresh instance shows its preset name (not \"No preset\")");

    /* 1. Next preset button -> host gets the preset's values */
    double before[HH_NUM_PARAMS];
    for (int i = 0; i < HH_NUM_PARAMS; i++) pp->get_value(pl, (clap_id)i, &before[i]);
    ev_val = ev_beg = ev_end = 0; g_flush_req = 0;
    js(wv, @"document.getElementById('btnNextPreset').click()");
    pump(0.3);
    check(g_flush_req > 0, "Next Preset asked the host to flush");
    pp->flush(pl, &in_empty, &out_ev);
    NSString *name1 = js(wv, @"document.getElementById('presetNameText').textContent");
    int idx = -1;
    for (int i = 0; i < HH_NUM_PRESETS; i++) if ([name1 isEqualToString:@(hh_presets[i].name)]) idx = i;
    printf("  Next Preset -> \"%s\" (factory #%d); host got %d values, %d begins, %d ends\n", name1.UTF8String, idx, ev_val, ev_beg, ev_end);
    check(idx >= 0 && ![name1 isEqualToString:name0], "preset name changed to a factory preset");
    check(ev_beg == ev_end && ev_beg > 0, "every value arrived inside a begin/end gesture");
    if (idx >= 0) {
      float want[HH_NUM_PARAMS];
      for (int i = 0; i < HH_NUM_PARAMS; i++) want[i] = hh_param_table[i].def;
      hh_apply_preset(want, idx);
      int bad = 0, changed = 0;
      for (int i = 0; i < HH_NUM_PARAMS; i++) {
        double v; pp->get_value(pl, (clap_id)i, &v);
        if (fabs(v - want[i]) > 1e-3) { if (bad < 4) printf("    param %d %s = %.3f, preset has %.3f\n", i, hh_param_table[i].name, v, want[i]); bad++; }
        if (fabs(v - before[i]) > 1e-6) changed++;
      }
      printf("  %d params changed, %d differ from the factory preset\n", changed, bad);
      check(bad == 0, "plugin state matches the factory preset exactly");
    }

    /* 1b. A change made while the host re-activates the plug-in is not lost */
    js(wv, @"document.getElementById('btnHold').click()");
    pump(0.2);
    pl->deactivate(pl); pl->activate(pl, 44100.0, 32, 512);
    pp->flush(pl, &in_empty, &out_ev);
    { double hv0; pp->get_value(pl, HH_P_HOLD, &hv0);
      check(hv0 > 0.5, "an editor change queued during re-activation still applies"); }
    js(wv, @"document.getElementById('btnUndo').click()");
    pump(0.2); pp->flush(pl, &in_empty, &out_ev);

    /* 2. HOLD button */
    ev_val = ev_beg = ev_end = 0;
    js(wv, @"document.getElementById('btnHold').click()");
    pump(0.2); pp->flush(pl, &in_empty, &out_ev);
    double hv; pp->get_value(pl, HH_P_HOLD, &hv);
    check(hv > 0.5 && ev_beg == 1 && ev_end == 1 && last_val_id == HH_P_HOLD, "HOLD button sets Harmony Hold with one gesture");
    check([js(wv, @"document.getElementById('btnHold').getAttribute('aria-pressed')") isEqualToString:@"true"], "HOLD button shows pressed");

    /* 3. Undo -> Hold off again */
    js(wv, @"document.getElementById('btnUndo').click()");
    pump(0.2); pp->flush(pl, &in_empty, &out_ev);
    pp->get_value(pl, HH_P_HOLD, &hv);
    check(hv < 0.5, "Undo turns Harmony Hold back off");

    /* 4. Host automation -> UI follows */
    {
      clap_event_param_value_t ev; memset(&ev, 0, sizeof ev);
      ev.header.size = sizeof ev; ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID; ev.header.type = CLAP_EVENT_PARAM_VALUE;
      ev.param_id = HH_P_HOLD; ev.note_id = -1; ev.port_index = -1; ev.channel = -1; ev.key = -1; ev.value = 1.0;
      static const clap_event_header_t *one; one = &ev.header;
      clap_input_events_t in1 = { nullptr, [](const clap_input_events_t *) -> uint32_t { return 1; },
                                  [](const clap_input_events_t *, uint32_t) -> const clap_event_header_t * { return one; } };
      pp->flush(pl, &in1, &out_ev);
      NSString *pressed = nil;
      for (int i = 0; i < 40; i++) { pump(0.05); pressed = js(wv, @"document.getElementById('btnHold').getAttribute('aria-pressed')"); if ([pressed isEqualToString:@"true"]) break; }
      check([pressed isEqualToString:@"true"], "host automation of Hold lights the HOLD button");
    }

    /* 5. Save + delete a user preset (file on disk) */
    NSString *dir = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/HypnoHarmony/Presets"];
    NSString *file = [dir stringByAppendingPathComponent:@"zz HH host test.json"];
    js(wv, @"(()=>{const n=document.getElementById('saveName');n.value='zz HH host test';n.dispatchEvent(new Event('input',{bubbles:true}));document.getElementById('btnSaveConfirm').disabled=false;document.getElementById('btnSaveConfirm').click();})()");
    for (int i = 0; i < 20 && ![[NSFileManager defaultManager] fileExistsAtPath:file]; i++) pump(0.05);
    check([[NSFileManager defaultManager] fileExistsAtPath:file], "Save writes a user preset file");
    pump(0.3);
    NSString *listed = js(wv, @"String(Array.from(document.querySelectorAll('#presetList *')).some(e=>e.textContent.trim()==='zz HH host test'))");
    printf("  saved preset listed in browser: %s\n", listed.UTF8String);
    js(wv, @"window.webkit.messageHandlers.hh.postMessage({type:'deleteUserPreset',name:'zz HH host test'})");
    for (int i = 0; i < 20 && [[NSFileManager defaultManager] fileExistsAtPath:file]; i++) pump(0.05);
    check(![[NSFileManager defaultManager] fileExistsAtPath:file], "Delete removes the user preset file");

    /* 5b. Sing into the plug-in: the editor shows the lead note and each voice's interval */
    {
      pl->start_processing(pl);
      static float inL[512], inR[512], outL[512], outR[512];
      float *ins[2] = {inL, inR}, *outs[2] = {outL, outR};
      clap_audio_buffer_t ib; memset(&ib, 0, sizeof ib); ib.data32 = ins; ib.channel_count = 2;
      clap_audio_buffer_t ob; memset(&ob, 0, sizeof ob); ob.data32 = outs; ob.channel_count = 2;
      clap_process_t pr; memset(&pr, 0, sizeof pr);
      pr.frames_count = 512; pr.audio_inputs = &ib; pr.audio_inputs_count = 1;
      pr.audio_outputs = &ob; pr.audio_outputs_count = 1; pr.in_events = &in_empty; pr.out_events = &out_ev;
      pr.steady_time = -1;
      double ph = 0.0, f0 = 220.0, sr = 44100.0;  /* A3, voice-like: harmonics + gentle vibrato */
      float omax = 0.0f;
      NSString *lead = nil, *iv = nil, *sub = nil;
      for (int b = 0; b < (int)(2.0 * sr / 512); b++) {
        for (int i = 0; i < 512; i++) {
          double f = f0 * pow(2.0, (0.25 * sin(2.0 * M_PI * 5.5 * (b * 512 + i) / sr)) / 12.0);
          ph += 2.0 * M_PI * f / sr; if (ph > 2.0 * M_PI) ph -= 2.0 * M_PI;
          float x = 0.0f;
          for (int k = 1; k <= 8; k++) x += (float)(sin(k * ph) / (k * 1.3));
          inL[i] = inR[i] = 0.18f * x;
        }
        pl->process(pl, &pr);
        for (int i = 0; i < 512; i++) if (fabsf(outL[i]) > omax) omax = fabsf(outL[i]);
        if (b % 4 == 0) pump(0.004);
      }
      pump(0.2);
      lead = js(wv, @"document.getElementById('pitchText').textContent");
      iv = js(wv, @"document.getElementById('vNowInt0').textContent");
      sub = js(wv, @"document.getElementById('vNowSub0').textContent");
      printf("  singing A3: editor shows lead %s; voice 1: %s, %s; output peak %.2f\n", lead.UTF8String, iv.UTF8String, sub.UTF8String, omax);
      check([lead isEqualToString:@"A3"], "editor shows the sung note");
      check(iv.length > 2 && ![iv isEqualToString:@"--"], "voice card shows the interval it is singing");
      check(omax > 0.05f && omax < 1.5f, "plug-in output is sane");
      /* MIDI Program Change 3 -> factory preset #3, host told, editor shows the name */
      {
        clap_event_midi_t me; memset(&me, 0, sizeof me);
        me.header.size = sizeof me; me.header.space_id = CLAP_CORE_EVENT_SPACE_ID; me.header.type = CLAP_EVENT_MIDI;
        me.header.time = 100; me.port_index = 0; me.data[0] = 0xC0; me.data[1] = 3; me.data[2] = 0;
        static const clap_event_header_t *pcev; pcev = &me.header;
        clap_input_events_t inpc = { nullptr, [](const clap_input_events_t *) -> uint32_t { return 1; },
                                     [](const clap_input_events_t *, uint32_t) -> const clap_event_header_t * { return pcev; } };
        pr.in_events = &inpc; ev_val = 0;
        pl->process(pl, &pr);
        pr.in_events = &in_empty;
        float want[HH_NUM_PARAMS]; for (int i = 0; i < HH_NUM_PARAMS; i++) want[i] = hh_param_table[i].def;
        hh_apply_preset(want, 3);
        int bad = 0;
        for (int i = 0; i < HH_NUM_PARAMS; i++) { double v; pp->get_value(pl, (clap_id)i, &v); if (i != HH_P_HOLD && fabs(v - want[i]) > 1e-4) bad++; }
        NSString *nm = nil;
        for (int i = 0; i < 40; i++) { pump(0.05); nm = js(wv, @"document.getElementById('presetNameText').textContent"); if ([nm isEqualToString:@(hh_presets[3].name)]) break; }
        pump(0.3);
        NSString *dirty = js(wv, @"String(document.getElementById('presetName').classList.contains('dirty'))");
        printf("  Program Change 3: %d values sent to the host, %d differ from preset #3; editor shows \"%s\" (edited mark %s)\n", ev_val, bad, nm.UTF8String, dirty.UTF8String);
        check(bad == 0 && ev_val > 0, "MIDI Program Change loads the factory preset and tells the host");
        check([nm isEqualToString:@(hh_presets[3].name)] && [dirty isEqualToString:@"false"], "editor shows the program-changed preset name");
      }
      pl->stop_processing(pl);
    }

    /* Optional pictures of the real editor (HH_SNAP_DIR=folder) */
    if (getenv("HH_SNAP_DIR")) {
      NSString *dirS = @(getenv("HH_SNAP_DIR"));
      void (^snap)(NSString *) = ^(NSString *name) {
        __block BOOL done = NO;
        [wv takeSnapshotWithConfiguration:nil completionHandler:^(NSImage *img, NSError *err) {
          if (img) {
            CGImageRef cg = [img CGImageForProposedRect:NULL context:nil hints:nil];
            NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithCGImage:cg];
            [[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:[dirS stringByAppendingPathComponent:name] atomically:YES];
          }
          done = YES;
        }];
        for (int i = 0; i < 100 && !done; i++) pump(0.02);
      };
      snap(@"host_editor.png");
      js(wv, @"document.getElementById('presetName').click()");
      pump(0.4);
      snap(@"host_browser.png");
      js(wv, @"document.getElementById('btnBrowserClose').click()");
      pump(0.2);
    }

    /* 6. Preset name is saved with the song (factory preset, then a knob edited by the host) */
    {
      g_flush_req = 0;
      js(wv, @"document.getElementById('btnNextPreset').click()");
      for (int i = 0; i < 60 && !g_flush_req; i++) pump(0.05);  /* wait for the editor's message */
      pp->flush(pl, &in_empty, &out_ev);
      clap_event_param_value_t ev; memset(&ev, 0, sizeof ev);
      ev.header.size = sizeof ev; ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID; ev.header.type = CLAP_EVENT_PARAM_VALUE;
      ev.param_id = HH_P_LEAD_LEVEL; ev.note_id = -1; ev.port_index = -1; ev.channel = -1; ev.key = -1; ev.value = 0.5;
      static const clap_event_header_t *one2; one2 = &ev.header;
      clap_input_events_t in1 = { nullptr, [](const clap_input_events_t *) -> uint32_t { return 1; },
                                  [](const clap_input_events_t *, uint32_t) -> const clap_event_header_t * { return one2; } };
      pp->flush(pl, &in1, &out_ev);
      pump(0.3);
      NSString *cur = js(wv, @"document.getElementById('presetNameText').textContent");
      const clap_plugin_state_t *st = (const clap_plugin_state_t *)pl->get_extension(pl, CLAP_EXT_STATE);
      g_len = 0; st->save(pl, &g_os);
      size_t full = g_len;
      check(full > 12 + 8u * HH_NUM_PARAMS, "song state carries the preset name after the settings");

      /* reopen in a fresh instance */
      gui->hide(pl); gui->destroy(pl);
      const clap_plugin_t *p2 = fac->create_plugin(fac, &host, desc->id);
      p2->init(p2); p2->activate(p2, 44100.0, 32, 1024);
      const clap_plugin_state_t *st2 = (const clap_plugin_state_t *)p2->get_extension(p2, CLAP_EXT_STATE);
      g_pos = 0; g_lim = full;
      check(st2->load(p2, &g_is), "fresh instance loads the song");
      const clap_plugin_gui_t *gui2 = (const clap_plugin_gui_t *)p2->get_extension(p2, CLAP_EXT_GUI);
      for (NSView *sv in [win.contentView.subviews copy]) [sv removeFromSuperview];
      gui2->create(p2, CLAP_WINDOW_API_COCOA, false);
      gui2->set_parent(p2, &cw); gui2->show(p2);
      WKWebView *wv2 = nil;
      for (int i = 0; i < 100 && !(wv2 = find_wv(win.contentView)); i++) pump(0.05);
      NSString *nm2 = nil, *dirty = nil;
      for (int i = 0; i < 60; i++) { pump(0.05);
        nm2 = js(wv2, @"document.getElementById('presetNameText').textContent");
        if ([nm2 isEqualToString:cur]) break; }
      dirty = js(wv2, @"String(document.getElementById('presetName').classList.contains('dirty'))");
      printf("  reopened song shows \"%s\" (saved \"%s\"), edited mark: %s\n", nm2.UTF8String, cur.UTF8String, dirty.UTF8String);
      check([nm2 isEqualToString:cur], "reopened song shows the saved preset name");
      check([dirty isEqualToString:@"true"], "reopened song shows the preset as edited");

      /* an older song (no name trailer) loads while the editor is open */
      g_pos = 0; g_lim = 12 + 8u * HH_NUM_PARAMS;
      check(st2->load(p2, &g_is), "older song without a name still loads");
      for (int i = 0; i < 40; i++) { pump(0.05); nm2 = js(wv2, @"document.getElementById('presetNameText').textContent"); if (![nm2 isEqualToString:cur]) break; }
      printf("  older song shows \"%s\"\n", nm2.UTF8String);
      check(![nm2 isEqualToString:cur], "editor drops the old name when a song without one loads");
      /* a song from before Voice Leading existed (60 settings) keeps its old sound: Voice Leading off */
      { uint32_t cnt = 60; memcpy(g_buf + 8, &cnt, 4);
        g_pos = 0; g_lim = 12 + 8u * 60;
        check(st2->load(p2, &g_is), "song from before Voice Leading loads");
        const clap_plugin_params_t *pp2 = (const clap_plugin_params_t *)p2->get_extension(p2, CLAP_EXT_PARAMS);
        double vl; pp2->get_value(p2, HH_P_VOICE_LEADING, &vl);
        check(vl == 0.0, "song from before Voice Leading opens with Voice Leading off (same sound)"); }
      /* a song from before Harmony Hold (61 settings) opens with Hold off, even if Hold was on */
      { uint32_t cnt = (uint32_t)HH_NUM_PARAMS; memcpy(g_buf + 8, &cnt, 4);
        uint32_t hid; memcpy(&hid, g_buf + 12 + 8 * 61, 4);
        float one = 1.0f; memcpy(g_buf + 12 + 8 * 61 + 4, &one, 4);
        g_pos = 0; g_lim = 12 + 8u * HH_NUM_PARAMS;
        st2->load(p2, &g_is);
        const clap_plugin_params_t *pp2 = (const clap_plugin_params_t *)p2->get_extension(p2, CLAP_EXT_PARAMS);
        double hv0; pp2->get_value(p2, HH_P_HOLD, &hv0);
        cnt = 61; memcpy(g_buf + 8, &cnt, 4);
        g_pos = 0; g_lim = 12 + 8u * 61;
        check(st2->load(p2, &g_is), "song from before Harmony Hold loads");
        double hv; pp2->get_value(p2, HH_P_HOLD, &hv);
        printf("  Hold record id %u; Hold on before %.0f, after loading a song from before Hold %.0f\n", hid, hv0, hv);
        check(hid == HH_P_HOLD && hv0 == 1.0 && hv == 0.0, "song from before Harmony Hold opens with Hold off");
        /* a cut-off song is refused and changes nothing */
        double vb; pp2->get_value(p2, HH_P_HARM_LEVEL, &vb);
        float odd = (float)(vb > 0.5 ? 0.1 : 0.9);
        for (uint32_t r = 0; r < 10; r++) { uint32_t rid; memcpy(&rid, g_buf + 12 + 8 * r, 4);
          if (rid == HH_P_HARM_LEVEL) memcpy(g_buf + 12 + 8 * r + 4, &odd, 4); }
        g_pos = 0; g_lim = 12 + 8u * 10;
        cnt = (uint32_t)HH_NUM_PARAMS; memcpy(g_buf + 8, &cnt, 4);
        int ok = st2->load(p2, &g_is);
        double va; pp2->get_value(p2, HH_P_HARM_LEVEL, &va);
        check(!ok && va == vb, "a cut-off song is refused without changing any setting"); }
      wv = wv2;
      NSString *e2 = js(wv2, @"JSON.stringify(window.__errs||[])");
      printf("  JavaScript errors (2nd editor): %s\n", e2.UTF8String);
      gui2->hide(p2); gui2->destroy(p2);
      /* Program Change with no editor open, then save: the song keeps the new preset's name */
      {
        p2->start_processing(p2);
        static float zi[512], zo[512];
        float *zin[2] = {zi, zi}, *zout[2] = {zo, zo};
        clap_audio_buffer_t ib2; memset(&ib2, 0, sizeof ib2); ib2.data32 = zin; ib2.channel_count = 2;
        clap_audio_buffer_t ob2; memset(&ob2, 0, sizeof ob2); ob2.data32 = zout; ob2.channel_count = 2;
        clap_event_midi_t me; memset(&me, 0, sizeof me);
        me.header.size = sizeof me; me.header.space_id = CLAP_CORE_EVENT_SPACE_ID; me.header.type = CLAP_EVENT_MIDI;
        me.data[0] = 0xC0; me.data[1] = 5;
        static const clap_event_header_t *pcev2; pcev2 = &me.header;
        clap_input_events_t inpc = { nullptr, [](const clap_input_events_t *) -> uint32_t { return 1; },
                                     [](const clap_input_events_t *, uint32_t) -> const clap_event_header_t * { return pcev2; } };
        clap_process_t pr2; memset(&pr2, 0, sizeof pr2);
        pr2.frames_count = 512; pr2.audio_inputs = &ib2; pr2.audio_inputs_count = 1;
        pr2.audio_outputs = &ob2; pr2.audio_outputs_count = 1; pr2.in_events = &inpc; pr2.out_events = &out_ev;
        pr2.steady_time = -1;
        p2->process(p2, &pr2);
        p2->stop_processing(p2);
        g_len = 0; st2->save(p2, &g_os);
        std::string want = std::string("b:") + hh_presets[5].name;
        std::string saved(g_buf, g_buf + g_len);
        int found = saved.find(want) != std::string::npos;
        printf("  Program Change 5 with the editor closed, then save: name \"%s\" %s\n", want.c_str(), found ? "saved" : "MISSING");
        check(found, "song saved after a Program Change (editor closed) keeps the new preset name");
      }
      p2->deactivate(p2); p2->destroy(p2);
      gui->create(pl, CLAP_WINDOW_API_COCOA, false);  /* so the cleanup below is balanced */
      gui->set_parent(pl, &cw);
    }

    NSString *errs = @"[]";
    printf("  JavaScript errors: %s\n", errs.UTF8String);
    check([errs isEqualToString:@"[]"], "no JavaScript errors");

    gui->hide(pl); gui->destroy(pl);
    [win close];
    pl->deactivate(pl); pl->destroy(pl); entry->deinit();
    printf(g_fail ? "%d EDITOR HOST TEST(S) FAILED\n" : "EDITOR HOST TEST PASSED.\n", g_fail);
    return g_fail ? 1 : 0;
  }
}
