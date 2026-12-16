/*
 * HypnoRack CLAP GUI -> DAW Automation Event Emission Unit Test.
 * Verifies CLAP_EVENT_PARAM_GESTURE_BEGIN / CLAP_EVENT_PARAM_VALUE / CLAP_EVENT_PARAM_GESTURE_END
 * across process() and params_flush() for knob drags, atomic edits, reset, and AI apply,
 * and that a drag still open when the host deactivates (or resets) gets its GESTURE_END.
 */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#define HR_PLUGIN_MASTER 1
/* Stub Apple GUI functions so this test runs headless without AppKit/WebKit */
#ifdef __APPLE__
#undef __APPLE__
#define HR_RESTORE_APPLE 1
#endif
#include "hr_clap_plugin.c"
#ifdef HR_RESTORE_APPLE
#define __APPLE__ 1
#endif

typedef struct {
  uint16_t type;
  clap_id param_id;
  double value;
} rec_ev_t;

typedef struct {
  rec_ev_t evs[256];
  uint32_t count;
} out_buf_t;

static bool out_try_push(const clap_output_events_t *list, const clap_event_header_t *ev) {
  out_buf_t *b = (out_buf_t *)list->ctx;
  if (b->count >= 256) return false;
  rec_ev_t *r = &b->evs[b->count++];
  r->type = ev->type;
  if (ev->type == CLAP_EVENT_PARAM_VALUE) {
    const clap_event_param_value_t *pv = (const clap_event_param_value_t *)ev;
    r->param_id = pv->param_id;
    r->value = pv->value;
  } else if (ev->type == CLAP_EVENT_PARAM_GESTURE_BEGIN || ev->type == CLAP_EVENT_PARAM_GESTURE_END) {
    const clap_event_param_gesture_t *g = (const clap_event_param_gesture_t *)ev;
    r->param_id = g->param_id;
    r->value = 0.0;
  } else {
    r->param_id = CLAP_INVALID_ID;
    r->value = 0.0;
  }
  return true;
}

static uint32_t empty_in_size(const clap_input_events_t *list) { (void)list; return 0; }
static const clap_event_header_t *empty_in_get(const clap_input_events_t *list, uint32_t i) {
  (void)list; (void)i; return NULL;
}

static int flush_requests = 0;
static void hp_rescan(const clap_host_t *h, clap_param_rescan_flags f) { (void)h; (void)f; }
static void hp_clear(const clap_host_t *h, clap_id id, clap_param_clear_flags f) { (void)h; (void)id; (void)f; }
static void hp_request_flush(const clap_host_t *h) { (void)h; flush_requests++; }
static const clap_host_params_t host_params = {hp_rescan, hp_clear, hp_request_flush};
static const void *host_get_ext(const clap_host_t *h, const char *id) {
  (void)h;
  return strcmp(id, CLAP_EXT_PARAMS) == 0 ? &host_params : NULL;
}
static int count_type(const out_buf_t *b, uint16_t type, clap_id id) {
  int c = 0;
  for (uint32_t i = 0; i < b->count; i++) if (b->evs[i].type == type && b->evs[i].param_id == id) c++;
  return c;
}
static void host_noop(const clap_host_t *h) { (void)h; }

int main(void) {
  clap_host_t host;
  memset(&host, 0, sizeof host);
  host.clap_version = CLAP_VERSION;
  host.name = "TestHost";
  host.get_extension = host_get_ext;
  host.request_restart = host_noop;
  host.request_process = host_noop;
  host.request_callback = host_noop;

  const clap_plugin_factory_t *fac = (const clap_plugin_factory_t *)clap_entry.get_factory(CLAP_PLUGIN_FACTORY_ID);
  assert(fac != NULL);
  const clap_plugin_t *plug = fac->create_plugin(fac, &host, HR_PLUG_ID);
  assert(plug != NULL);
  assert(plug->init(plug));
  assert(plug->activate(plug, 48000.0, 64, 512));

  hr_plug *hp = (hr_plug *)plug->plugin_data;
  const clap_plugin_params_t *params = (const clap_plugin_params_t *)plug->get_extension(plug, CLAP_EXT_PARAMS);
  assert(params != NULL);

  clap_input_events_t in_ev = {NULL, empty_in_size, empty_in_get};
  out_buf_t ob;
  clap_output_events_t out_ev = {&ob, out_try_push};

  /* 1. Continuous knob drag in process(): BEGIN -> VALUE -> VALUE -> END */
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_BEGIN, HM_P_EQ_LOW_DB, 0.0f});
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HM_P_EQ_LOW_DB, 2.5f});
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HM_P_EQ_LOW_DB, 3.75f});
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_END, HM_P_EQ_LOW_DB, 0.0f});

  float inL[64] = {0}, inR[64] = {0}, outL[64] = {0}, outR[64] = {0};
  float *inPtrs[2] = {inL, inR};
  float *outPtrs[2] = {outL, outR};
  clap_audio_buffer_t inBuf = {inPtrs, NULL, 2, 0, 0};
  clap_audio_buffer_t outBuf = {outPtrs, NULL, 2, 0, 0};
  clap_process_t pr;
  memset(&pr, 0, sizeof pr);
  pr.frames_count = 64;
  pr.audio_inputs = &inBuf;
  pr.audio_inputs_count = 1;
  pr.audio_outputs = &outBuf;
  pr.audio_outputs_count = 1;
  pr.in_events = &in_ev;
  pr.out_events = &out_ev;

  assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
  assert(ob.count == 4);
  assert(ob.evs[0].type == CLAP_EVENT_PARAM_GESTURE_BEGIN && ob.evs[0].param_id == HM_P_EQ_LOW_DB);
  assert(ob.evs[1].type == CLAP_EVENT_PARAM_VALUE && ob.evs[1].param_id == HM_P_EQ_LOW_DB && fabs(ob.evs[1].value - 2.5) < 1e-5);
  assert(ob.evs[2].type == CLAP_EVENT_PARAM_VALUE && ob.evs[2].param_id == HM_P_EQ_LOW_DB && fabs(ob.evs[2].value - 3.75) < 1e-5);
  assert(ob.evs[3].type == CLAP_EVENT_PARAM_GESTURE_END && ob.evs[3].param_id == HM_P_EQ_LOW_DB);

  double got = 0.0;
  assert(params->get_value(plug, HM_P_EQ_LOW_DB, &got));
  assert(fabs(got - 3.75) < 1e-5);

  /* 2. Discrete/atomic GUI change (e.g. double-click / wheel / pill) via params_flush() when idle */
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HM_P_EXC_DRIVE, 999.0f}); /* clamped to 100.0 */
  params->flush(plug, &in_ev, &out_ev);
  assert(ob.count == 3);
  assert(ob.evs[0].type == CLAP_EVENT_PARAM_GESTURE_BEGIN && ob.evs[0].param_id == HM_P_EXC_DRIVE);
  assert(ob.evs[1].type == CLAP_EVENT_PARAM_VALUE && ob.evs[1].param_id == HM_P_EXC_DRIVE && fabs(ob.evs[1].value - 100.0) < 1e-5);
  assert(ob.evs[2].type == CLAP_EVENT_PARAM_GESTURE_END && ob.evs[2].param_id == HM_P_EXC_DRIVE);

  /* 3. Reset emits atomic gesture+value for changed params only */
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_RESET, 0, 0.0f});
  params->flush(plug, &in_ev, &out_ev);
  assert(ob.count == 6); /* 2 changed params (HM_P_EQ_LOW_DB & HM_P_EXC_DRIVE) * 3 events each */

  /* 4. reset() mid-drag keeps the gesture open: the GUI's paramEnd still closes it */
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_BEGIN, HM_P_EXC_DRIVE, 0.0f});
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HM_P_EXC_DRIVE, 40.0f});
  assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
  plug->reset(plug);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_END, HM_P_EXC_DRIVE, 0.0f});
  assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
  assert(count_type(&ob, CLAP_EVENT_PARAM_GESTURE_BEGIN, HM_P_EXC_DRIVE) == 1);
  assert(count_type(&ob, CLAP_EVENT_PARAM_GESTURE_END, HM_P_EXC_DRIVE) == 1);
  assert(ob.evs[ob.count - 1].type == CLAP_EVENT_PARAM_GESTURE_END);

  /* 5. Host deactivates mid-drag: the open gesture is closed on the next flush (never left latched) */
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_BEGIN, HM_P_EQ_LOW_DB, 0.0f});
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HM_P_EQ_LOW_DB, 1.5f});
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_BEGIN, HM_P_EXC_DRIVE, 0.0f});
  assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
  assert(count_type(&ob, CLAP_EVENT_PARAM_GESTURE_BEGIN, HM_P_EQ_LOW_DB) == 1);
  assert(count_type(&ob, CLAP_EVENT_PARAM_GESTURE_END, HM_P_EQ_LOW_DB) == 0);
  int req0 = flush_requests;
  plug->deactivate(plug);
  assert(flush_requests == req0 + 1); /* asked the host for params_flush() to deliver the ENDs */
  memset(&ob, 0, sizeof ob);
  params->flush(plug, NULL, NULL);    /* no output queue: nothing is lost, the close stays pending */
  params->flush(plug, &in_ev, &out_ev);
  assert(ob.count == 2);
  assert(count_type(&ob, CLAP_EVENT_PARAM_GESTURE_END, HM_P_EQ_LOW_DB) == 1);
  assert(count_type(&ob, CLAP_EVENT_PARAM_GESTURE_END, HM_P_EXC_DRIVE) == 1);
  /* the GUI's late paramEnd (mouse released while inactive) is not a second END */
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM_END, HM_P_EQ_LOW_DB, 0.0f});
  params->flush(plug, &in_ev, &out_ev);
  assert(ob.count == 0);
  /* re-activated, a still-moving knob is wrapped atomically (BEGIN/VALUE/END), never latched */
  assert(plug->activate(plug, 48000.0, 64, 512));
  memset(&ob, 0, sizeof ob);
  hr_spsc_push(&hp->dsp->gui_q, (hr_gui_msg){HR_MSG_PARAM, HM_P_EXC_DRIVE, 55.0f});
  assert(plug->process(plug, &pr) == CLAP_PROCESS_CONTINUE);
  assert(ob.count == 3 && ob.evs[0].type == CLAP_EVENT_PARAM_GESTURE_BEGIN && ob.evs[2].type == CLAP_EVENT_PARAM_GESTURE_END);
  /* deactivate with no open gesture: no flush request, nothing emitted */
  req0 = flush_requests;
  plug->deactivate(plug);
  assert(flush_requests == req0);
  memset(&ob, 0, sizeof ob);
  params->flush(plug, &in_ev, &out_ev);
  assert(ob.count == 0);

  plug->destroy(plug);
  printf("[PASS] HypnoRack CLAP GUI->DAW Automation (drag gestures, flush atomic wrap, clamp, reset, deactivate mid-drag)\n");
  return 0;
}
